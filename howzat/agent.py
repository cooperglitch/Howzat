"""Text-to-SQL agent: a tool loop (find_entity, run_sql) that ends when the model answers in
text. The code then assembles a typed, validated FinalAnswer whose SQL is the last query that
actually ran, so the answer can never cite SQL that was not executed.

Ablation switches let the benchmark measure what each component contributes:
  use_glossary   include the cricket semantic layer in the prompt
  use_entities   expose the find_entity tool (else the model must guess name spellings)
  n_examples     retrieved few-shot examples (0 = none)
  self_repair    allow re-running SQL after an error / empty result
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator

from . import examples as fewshot
from .config import settings
from .entities import find_entity
from .llm import DailyQuotaExceeded, chat
from .semantic import GLOSSARY, SCHEMA
from .sqlrun import connect_ro, run


@dataclass
class AgentConfig:
    use_glossary: bool = True
    use_entities: bool = True
    n_examples: int = 3
    self_repair: bool = True
    model: str | None = None


class Chart(BaseModel):
    type: str = "table"
    x: str | None = None
    y: str | None = None

    @field_validator("type")
    @classmethod
    def _known(cls, v):
        return v if v in ("bar", "line", "table", "number") else "table"


class FinalAnswer(BaseModel):
    answer: str = Field(min_length=1)
    sql: str = Field(min_length=6)
    chart: Chart
    assumptions: list[str] = Field(default_factory=list)


SYSTEM = """You are Howzat, a cricket analyst. You answer by writing SQLite SQL over a ball-by-ball
warehouse (Cricsheet: IPL, men's and women's T20Is and ODIs).

Workflow:
1. Resolve every player/team/venue mentioned with find_entity (skip if none).
2. Call run_sql with ONE query that directly answers the question (include name columns).
3. If it errors, returns 0 rows or looks implausible, fix the SQL and call run_sql again.
4. Then reply in plain text (no tool call): 1-3 sentences with the key numbers, followed by a
   final line starting with "Scope:" listing assumptions (competition, gender, filters, minimums).
Only use numbers that appear in run_sql results.

{schema}
{glossary}
{examples}"""

TOOL_SQL = {"type": "function", "function": {
    "name": "run_sql", "description": "Run one read-only SQLite SELECT; returns columns and up to 12 rows.",
    "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}}
TOOL_ENTITY = {"type": "function", "function": {
    "name": "find_entity",
    "description": "Resolve a player/team/venue mention to the exact name/id used in the data.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string"},
        "kind": {"type": "string", "enum": ["player", "team", "venue"]}},
        "required": ["name", "kind"]}}}


def chart_for(columns: list[str], rows: list[list]) -> Chart:
    """Deterministic chart choice from the result shape (no LLM needed, never invalid)."""
    if len(rows) == 1 and len(columns) <= 2:
        return Chart(type="number")
    if len(rows) < 2 or len(columns) < 2:
        return Chart(type="table")
    num = [i for i, c in enumerate(columns) if all(isinstance(r[i], (int, float)) for r in rows if r[i] is not None)]
    lab = [i for i in range(len(columns)) if i not in num]
    if not num:
        return Chart(type="table")
    x = lab[0] if lab else 0
    y = num[-1] if num[-1] != x else (num[0] if len(num) > 1 else None)
    if y is None:
        return Chart(type="table")
    xname = columns[x].lower()
    is_time = any(k in xname for k in ("season", "year", "date", "month"))
    return Chart(type="line" if is_time else "bar", x=columns[x], y=columns[y])


def split_scope(text: str) -> tuple[str, list[str]]:
    text = text.replace("**", "").replace("‑", "-")      # plain-text UI: no markdown
    m = re.search(r"(?im)^\s*scope\s*:\s*(.+)$", text)
    if not m:
        return text.strip(), []
    answer = (text[:m.start()] + text[m.end():]).strip()
    items = [s.strip(" .") for s in re.split(r";|·|\||,(?![^()]*\))", m.group(1)) if s.strip(" .")]
    return answer, items


@dataclass
class Run:
    question: str
    final: dict | None = None
    result: dict | None = None
    trace: list[dict] = field(default_factory=list)
    sql_attempts: int = 0
    sql_errors: int = 0
    llm_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    error: str | None = None


def ask(question: str, cfg: AgentConfig | None = None) -> Run:
    cfg = cfg or AgentConfig()
    t0 = time.time()
    r = Run(question)
    ex = fewshot.render(fewshot.retrieve(question, cfg.n_examples)) if cfg.n_examples else ""
    system = SYSTEM.format(schema=SCHEMA, glossary=GLOSSARY if cfg.use_glossary else "",
                           examples=f"SOLVED EXAMPLES:\n{ex}" if ex else "")
    if not cfg.use_entities:
        system = system.replace("1. Resolve every player/team/venue mentioned with find_entity (skip if none).\n", "")
    tools = [TOOL_SQL] + ([TOOL_ENTITY] if cfg.use_entities else [])
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    con = connect_ro()
    last = None          # (sql, Result) of the last query that executed successfully
    text = ""
    try:
        for _ in range(settings.max_steps):
            resp = chat(msgs, tools=tools, model=cfg.model, temperature=0.0, max_tokens=1500)
            r.llm_calls += 1
            r.tokens += getattr(resp.usage, "total_tokens", 0) or 0
            m = resp.choices[0].message
            if not m.tool_calls:
                text = (m.content or "").strip()
                if last is None and r.llm_calls < settings.max_steps:
                    msgs += [{"role": "assistant", "content": text},
                             {"role": "user", "content": "Run the SQL with run_sql first."}]
                    continue
                break
            msgs.append({"role": "assistant", "content": m.content or "",
                         "tool_calls": [tc.model_dump() for tc in m.tool_calls]})
            for tc in m.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name == "run_sql":
                    r.sql_attempts += 1
                    if r.sql_attempts > 1 and not cfg.self_repair:
                        out = {"error": "re-running SQL is disabled; answer from the previous result"}
                    else:
                        try:
                            res = run(args.get("sql", ""), con)
                            out = res.preview(12)
                            last = (args["sql"], res)
                            if not res.rows:
                                out["warning"] = "0 rows: check filters, names and spelling"
                        except Exception as e:
                            r.sql_errors += 1
                            out = {"error": f"{type(e).__name__}: {e}"}
                elif name == "find_entity" and cfg.use_entities:
                    out = find_entity(args.get("name", ""), args.get("kind", "player"))
                else:
                    out = {"error": f"unknown tool {name}"}
                r.trace.append({"tool": name, "args": args, "ok": "error" not in out})
                msgs.append({"role": "tool", "tool_call_id": tc.id,
                             "content": json.dumps(out, default=str)[:5000]})
        if last is None:
            r.error = "no SQL query executed successfully"
            return r
        sql, res = last
        rows = [list(x) for x in res.rows]
        answer, scope = split_scope(text or "Here is the result of the query.")
        fa = FinalAnswer(answer=answer or "Here is the result.", sql=sql,
                         chart=chart_for(res.columns, rows), assumptions=scope)
        r.final = fa.model_dump()
        r.result = {"columns": res.columns, "rows": rows, "truncated": res.truncated}
        return r
    except DailyQuotaExceeded as e:
        r.error = f"daily quota exceeded: {e}"
        return r
    except Exception as e:
        r.error = f"{type(e).__name__}: {e}"
        return r
    finally:
        con.close()
        r.seconds = round(time.time() - t0, 2)

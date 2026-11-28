"""Run the Howzat agent on the held-out benchmark and score execution accuracy.

    python bench/run.py --variant full              # one configuration
    python bench/run.py --variant all               # every ablation (resumable)
    python bench/run.py --variant full --limit 10   # quick smoke test

Results are appended to bench/results/<variant>.jsonl after every question, so a run that hits
an API rate limit can simply be restarted and continues where it stopped.

Scoring (execution accuracy, as in Spider/BIRD, with two documented relaxations):
  * numbers are compared after rounding to 1 decimal (134.80 == 134.8);
  * extra columns in the prediction are allowed: every gold column must match some predicted
    column (so "name + runs" answers a "who" question), but the row count must be equal.
  Row order is compared only when the question asks for an ordering.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from howzat.agent import AgentConfig, ask  # noqa: E402
from howzat.config import settings  # noqa: E402

VARIANTS = {
    "full":         AgentConfig(),
    "no_glossary":  AgentConfig(use_glossary=False),
    "no_entities":  AgentConfig(use_entities=False),
    "no_examples":  AgentConfig(n_examples=0),
    "no_repair":    AgentConfig(self_repair=False),
    "baseline":     AgentConfig(use_glossary=False, use_entities=False, n_examples=0, self_repair=False),
    "small_model":  AgentConfig(model=settings.llm_fast_model),
}
# One folder per model so results from different providers/models never mix.
RESULTS = ROOT / "bench" / "results" / settings.llm_model.split("/")[-1]


def _norm(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return round(float(v), 1)
    if isinstance(v, str):
        try:
            return round(float(v), 1)
        except ValueError:
            return v.strip().lower()
    return v


def results_match(gold_rows: list, pred_rows: list, order_matters: bool) -> bool:
    if pred_rows is None or len(gold_rows) != len(pred_rows) or not gold_rows:
        return len(gold_rows) == 0 and not pred_rows
    gcols = list(zip(*[[_norm(v) for v in r] for r in gold_rows]))
    pcols = list(zip(*[[_norm(v) for v in r] for r in pred_rows]))
    for g in gcols:
        ok = any((list(g) == list(p)) if order_matters else (Counter(g) == Counter(p)) for p in pcols)
        if not ok:
            return False
    return True


def run_variant(name: str, cfg: AgentConfig, questions: list[dict], limit: int | None) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{name}.jsonl"
    done = {json.loads(l)["id"] for l in out.read_text().splitlines() if l.strip()} if out.exists() else set()
    con = sqlite3.connect(f"file:{settings.db_path.as_posix()}?mode=ro", uri=True)
    todo = [q for q in questions if q["id"] not in done][: limit or None]
    print(f"[{name}] {len(done)} done, {len(todo)} to run")
    for q in todo:
        gold = [list(r) for r in con.execute(q["gold_sql"]).fetchall()]
        r = ask(q["question"], cfg)
        if r.error and "daily quota" in (r.error or "").lower():
            print("  daily quota used up; stopping (re-run tomorrow to resume)")
            break
        pred = (r.result or {}).get("rows")
        correct = bool(pred is not None and results_match(gold, pred, q["order_matters"]))
        rec = {"id": q["id"], "difficulty": q["difficulty"], "category": q["category"],
               "correct": correct, "error": r.error, "pred_sql": (r.final or {}).get("sql"),
               "answer": (r.final or {}).get("answer"), "pred_rows": (pred or [])[:10],
               "gold_rows": gold[:10], "sql_attempts": r.sql_attempts, "sql_errors": r.sql_errors,
               "llm_calls": r.llm_calls, "tokens": r.tokens, "seconds": r.seconds,
               "tools": [t["tool"] for t in r.trace]}
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        print(f"  {q['id']} {'OK ' if correct else 'BAD'} {r.seconds:5.1f}s {q['question'][:60]}")
        time.sleep(0.5)
    con.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="full", help=f"one of {list(VARIANTS)} or 'all'")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    qs = [json.loads(l) for l in (ROOT / "bench" / "test.jsonl").read_text().splitlines() if l.strip()]
    names = list(VARIANTS) if a.variant == "all" else [a.variant]
    for n in names:
        run_variant(n, VARIANTS[n], qs, a.limit)


if __name__ == "__main__":
    main()

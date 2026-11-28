"""Safe execution of LLM-written SQL: read-only connection, single SELECT, time and row caps."""
from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass

from .config import settings

_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|"
                        r"replace|vacuum|reindex|load_extension)\b", re.I)


class UnsafeSQL(ValueError):
    pass


def check_sql(sql: str) -> str:
    s = _COMMENT.sub(" ", sql).strip().rstrip(";").strip()
    if ";" in s:
        raise UnsafeSQL("Only a single statement is allowed.")
    if not re.match(r"^(select|with)\b", s, re.I):
        raise UnsafeSQL("Only SELECT queries (optionally starting with WITH) are allowed.")
    if _FORBIDDEN.search(s):
        raise UnsafeSQL("Query contains a forbidden keyword.")
    return s


@dataclass
class Result:
    columns: list[str]
    rows: list[tuple]
    truncated: bool
    ms: int

    def preview(self, n: int = 25) -> dict:
        return {"columns": self.columns, "rows": [list(r) for r in self.rows[:n]],
                "row_count": len(self.rows), "truncated": self.truncated or len(self.rows) > n}


def connect_ro() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{settings.db_path.as_posix()}?mode=ro", uri=True,
                          check_same_thread=False)
    con.execute("PRAGMA query_only = 1")
    return con


def run(sql: str, con: sqlite3.Connection | None = None, max_rows: int | None = None,
        timeout_s: float | None = None) -> Result:
    s = check_sql(sql)
    own = con is None
    con = con or connect_ro()
    deadline = time.time() + (timeout_s or settings.query_timeout_s)
    con.set_progress_handler(lambda: 1 if time.time() > deadline else 0, 20_000)
    t0 = time.time()
    try:
        cur = con.execute(s)
        cap = max_rows or settings.max_rows
        rows = cur.fetchmany(cap + 1)
        cols = [d[0] for d in cur.description or []]
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise TimeoutError(f"Query exceeded {timeout_s or settings.query_timeout_s:.0f}s; "
                               "add filters or aggregate earlier.") from e
        raise
    finally:
        con.set_progress_handler(None, 0)
        if own:
            con.close()
    return Result(cols, rows[:cap], len(rows) > cap, int((time.time() - t0) * 1000))

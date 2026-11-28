"""FastAPI app for Howzat: /api/ask + web UI. Rebuilds the warehouse daily from Cricsheet."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import entities
from .agent import AgentConfig, ask
from .config import settings
from .ingest import build
from .llm import LLMUnavailable
from .sqlrun import connect_ro

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("howzat.api")
STATIC = Path(__file__).resolve().parent.parent / "static"
REBUILD_HOURS = 24

app = FastAPI(title="Howzat", version="1.0",
              description="Ask cricket questions in plain English; an LLM agent writes and runs SQL.")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
state = {"building": False, "last_build": None, "error": None}

EXAMPLE_QUESTIONS = [
    "Bumrah's economy in IPL death overs vs powerplay",
    "Top 10 run-scorers in IPL 2025",
    "How many times has Rashid Khan dismissed Virat Kohli?",
    "Which venue has the highest average first-innings score in the IPL? (min 20 matches)",
    "Smriti Mandhana's runs by year in women's T20Is",
    "Who hits the most sixes per ball in IPL death overs (min 300 balls)?",
]


def _rebuild_loop():
    while True:
        if not settings.db_path.exists() or state["last_build"] is not None:
            state["building"] = True
            try:
                state["last_build"] = {"at": time.strftime("%Y-%m-%d %H:%M"), **build(force_download=True)}
                for fn in (entities._players, entities._teams, entities._venues, entities._franchises):
                    fn.cache_clear()
                state["error"] = None
            except Exception as e:
                log.exception("rebuild failed")
                state["error"] = repr(e)
            finally:
                state["building"] = False
        else:
            state["last_build"] = {"at": "existing database"}
        time.sleep(REBUILD_HOURS * 3600)


@app.on_event("startup")
def _startup():
    threading.Thread(target=_rebuild_loop, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "db_ready": settings.db_path.exists(), **state}


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    config: dict | None = None


@app.post("/api/ask")
def ask_endpoint(body: AskIn):
    if not settings.db_path.exists():
        raise HTTPException(503, "The cricket database is still being built; try again in a minute.")
    cfg = AgentConfig(**{k: v for k, v in (body.config or {}).items()
                         if k in AgentConfig.__dataclass_fields__})
    try:
        r = ask(body.question, cfg)
    except LLMUnavailable as e:
        raise HTTPException(503, str(e))
    if r.error and not r.final:
        if "quota" in r.error.lower():
            raise HTTPException(503, "this free demo has used today's AI quota; please try again later.")
        raise HTTPException(502, "I couldn't find a query that answers that. Try rephrasing, "
                                 "or name the competition (IPL, T20I, ODI).")
    return {"question": body.question, **(r.final or {}), "result": r.result,
            "trace": r.trace, "seconds": r.seconds, "sql_attempts": r.sql_attempts}


@app.get("/api/examples")
def examples():
    return {"questions": EXAMPLE_QUESTIONS}


@app.get("/api/stats")
def stats():
    if not settings.db_path.exists():
        return {"ready": False}
    con = connect_ro()
    q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
    out = {"ready": True, "matches": q("SELECT COUNT(*) FROM matches"),
           "deliveries": q("SELECT COUNT(*) FROM deliveries"),
           "players": q("SELECT COUNT(*) FROM players"),
           "latest_match": q("SELECT MAX(start_date) FROM matches")}
    con.close()
    return out

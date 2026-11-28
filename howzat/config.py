"""Runtime settings from environment variables (and an optional .env / ../secrets.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
for candidate in (ROOT / ".env", ROOT.parent / "secrets.env"):
    if candidate.exists():
        load_dotenv(candidate, override=False)


def _env(name: str, default: str) -> str:
    v = os.environ.get(name, "").strip()
    return v or default


@dataclass(frozen=True)
class Settings:
    # LLM_API_KEY (+ LLM_BASE_URL/LLM_MODEL) overrides the default Groq setup, e.g. to run the
    # benchmark on Gemini's OpenAI-compatible endpoint.
    llm_api_key: str = _env("LLM_API_KEY", _env("GROQ_API_KEY", ""))
    llm_base_url: str = _env("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    llm_model: str = _env("LLM_MODEL", "openai/gpt-oss-120b")
    llm_fast_model: str = _env("LLM_FAST_MODEL", "openai/gpt-oss-20b")
    db_path: Path = Path(_env("DB_PATH", str(ROOT / "data" / "howzat.db")))
    raw_dir: Path = Path(_env("RAW_DIR", str(ROOT / "data" / "raw")))
    embed_model: str = _env("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    max_steps: int = int(_env("MAX_STEPS", "6"))
    query_timeout_s: float = float(_env("QUERY_TIMEOUT_S", "8"))
    max_rows: int = int(_env("MAX_ROWS", "200"))


settings = Settings()

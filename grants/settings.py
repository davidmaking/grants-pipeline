"""Settings from environment variables (and a local .env file) plus YAML config."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


@dataclass(frozen=True)
class Settings:
    search_provider: str      # serper | brightdata
    fetch_provider: str       # auto | direct | brightdata
    serper_api_key: str
    brightdata_api_key: str
    serp_zone: str
    unlocker_zone: str
    llm_provider: str
    groq_model: str
    anthropic_model: str
    llm_min_interval: float
    llm_budget_usd: float      # spending cap per run (paid providers)
    db_path: Path


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    db = Path(os.getenv("GRANTS_DB", "data/grants.db"))
    if not db.is_absolute():
        db = ROOT / db
    return Settings(
        search_provider=os.getenv("SEARCH_PROVIDER", "serper").lower(),
        fetch_provider=os.getenv("FETCH_PROVIDER", "auto").lower(),
        serper_api_key=os.getenv("SERPER_API_KEY", ""),
        brightdata_api_key=os.getenv("BRIGHTDATA_API_KEY", ""),
        serp_zone=os.getenv("BRIGHTDATA_SERP_ZONE", "serp_api1"),
        unlocker_zone=os.getenv("BRIGHTDATA_UNLOCKER_ZONE", "web_unlocker1"),
        llm_provider=os.getenv("LLM_PROVIDER", "groq").lower(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5"),
        llm_min_interval=float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "6.5")),
        llm_budget_usd=float(os.getenv("LLM_BUDGET_USD", "0.50")),
        db_path=db,
    )


def load_yaml(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f)

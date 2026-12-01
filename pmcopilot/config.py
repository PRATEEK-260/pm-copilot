"""Paths and settings. Secrets come from .env, never from code."""

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
SAMPLE_DIR = DATA_DIR / "sample"
CACHE_DIR = DATA_DIR / "cache"
DB_PATH = Path(os.getenv("PMC_DB_PATH", DATA_DIR / "pmcopilot.db"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# Copy the current *stable* Flash model name from Google AI Studio and freeze it before the demo.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
# Used only when the main model keeps returning 429/503 (overloaded). Empty = no fallback.
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash")
# Tried after the fallback. Free-tier quotas are per model, so these keep the app working when one runs out.
GEMINI_EXTRA_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_EXTRA_MODELS", "gemini-3.7-flash,gemini-2.5-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-2")
CHROMA_DIR = DATA_DIR / "chroma"

# Teams Workflows webhook for status and risk alerts (optional). Posting is always a PM click.
TEAMS_WEBHOOK_URL = os.getenv("TEAMS_WEBHOOK_URL", "")

# Safe mode: replay cached LLM outputs only, never call the API.
SAFE_MODE = os.getenv("PMC_SAFE_MODE", "0") == "1"

HOURS_PER_DAY = 8

# Who the proposal and client emails come from, and the rate written into new SOWs for change requests.
PM_NAME = os.getenv("PMC_PM_NAME", "Anita Rao")
SUPPLIER = os.getenv("PMC_SUPPLIER", "Penthara Technologies")
CHANGE_RATE_USD = float(os.getenv("PMC_CHANGE_RATE_USD", "60"))

# The app's "today". Pin it for the demo (e.g. 2026-12-09, the sample meeting date) so the story is consistent
# and cached agent outputs replay; empty = the real date.
TODAY = date.fromisoformat(os.environ["PMC_TODAY"]) if os.getenv("PMC_TODAY") else date.today()

"""Shared settings for this notebook and the app (app/queries.py).

Secrets and machine-specific paths are read from .env, never written in code.
"""
import csv
import os
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _need(name: str) -> str:
    """Return a required setting from .env, or stop with a clear message."""
    value = os.getenv(name, "")
    if not value or value.startswith("change-me"):
        raise RuntimeError(f"Set {name} in {ROOT / '.env'} (see .env.example).")
    return value


# ---- Data folders -------------------------------------------------------------
RAW_DIR = Path(os.getenv("CORD19_RAW_DIR", ROOT.parent)).expanduser()                 # full Kaggle download
SAMPLE_DIR = Path(os.getenv("CORD19_SAMPLE_DIR", RAW_DIR / "cord19_sample")).expanduser()
CLEAN_DIR = ROOT / "data" / "clean"                                                   # Spark output
REPORTS_DIR = ROOT / "reports"                                                        # tables and charts
for folder in (CLEAN_DIR, REPORTS_DIR):
    folder.mkdir(parents=True, exist_ok=True)

# ---- Database connections (built from .env) -------------------------------------
PG_USER, PG_DB = os.getenv("POSTGRES_USER", "cord"), os.getenv("POSTGRES_DB", "cord19")
POSTGRES_URL = (f"postgresql+psycopg2://{quote_plus(PG_USER)}:{quote_plus(_need('POSTGRES_PASSWORD'))}"
                f"@localhost:{os.getenv('POSTGRES_PORT', '5432')}/{PG_DB}")

MONGO_URL = os.getenv("MONGO_URL") or (
    f"mongodb://{quote_plus(os.getenv('MONGO_USER', 'cord'))}:{quote_plus(_need('MONGO_PASSWORD'))}"
    f"@localhost:{os.getenv('MONGO_PORT', '27017')}/?authSource=admin")
MONGO_DB = os.getenv("MONGO_DB", "cord19")

NEO4J_URL = f"bolt://localhost:{os.getenv('NEO4J_BOLT_PORT', '7687')}"
NEO4J_AUTH = ("neo4j", _need("NEO4J_PASSWORD"))

API_URL = f"http://localhost:{os.getenv('API_PORT', '8000')}"

# ---- Pipeline settings ------------------------------------------------------------
# Co-authorship links are skipped for papers with this many authors or more:
# one 462-author consortium paper alone would create about 106,000 pairs.
MAX_AUTHORS_FOR_COAUTHOR = 50


def log_timing(step: str, seconds: float, rows: int) -> None:
    """Append one timing row to reports/timings.csv (used for the scalability projection)."""
    path = REPORTS_DIR / "timings.csv"
    new = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if new:
            writer.writerow(["step", "seconds", "rows", "logged_at"])
        writer.writerow([step, round(seconds, 2), rows, datetime.now().isoformat(timespec="seconds")])

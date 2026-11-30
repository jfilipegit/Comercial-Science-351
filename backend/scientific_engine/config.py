"""Configuração e carregamento de variáveis de ambiente (.env) sem dependências externas."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_PATH = BASE_DIR / ".env"


def load_dotenv(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


load_dotenv()

SEMANTIC_SCHOLAR_API_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
OPENALEX_API_KEY = os.environ.get("OPENALEX_API_KEY", "").strip()
OPENALEX_MAILTO = os.environ.get("OPENALEX_MAILTO", "research@science351.pt").strip()
CORE_API_KEY = os.environ.get("CORE_API_KEY", "").strip()
PATENTSVIEW_API_KEY = os.environ.get("PATENTSVIEW_API_KEY", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "auto").strip()
EPO_OPS_CONSUMER_KEY = os.environ.get("EPO_OPS_CONSUMER_KEY", "").strip()
EPO_OPS_CONSUMER_SECRET = os.environ.get("EPO_OPS_CONSUMER_SECRET", "").strip()

MIN_VIABILITY_THRESHOLD = float(os.environ.get("MIN_VIABILITY_THRESHOLD", "45.0"))
MIN_VERIFIED_SOURCES = int(os.environ.get("MIN_VERIFIED_SOURCES", "2"))
SCIENTIFIC_CACHE_TTL_DAYS = int(os.environ.get("SCIENTIFIC_CACHE_TTL_DAYS", "7"))
DB_PATH = str(BASE_DIR / "backend" / "science351_leads.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
ALLOW_SQLITE_FALLBACK = os.environ.get("ALLOW_SQLITE_FALLBACK", "true").strip().lower() not in ("0", "false", "no")

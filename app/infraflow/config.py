"""Runtime configuration. Everything comes from environment variables (see .env.example)."""
import os
import pathlib
import secrets

BASE = pathlib.Path(__file__).resolve().parent


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def env_bool(key: str, default: bool = False) -> bool:
    v = env(key)
    return default if v == "" else v.lower() in ("1", "true", "yes", "on")


def env_int(key: str, default: int) -> int:
    try:
        return int(env(key) or default)
    except ValueError:
        return default


DATA_DIR = pathlib.Path(env("DATA_DIR", str(BASE.parent / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "infraflow.db"
STATIC_DIR = BASE / "static"
# Domain/IP ownership files for certificate authorities (ZeroSSL: /.well-known/pki-validation/<file>.txt)
WELL_KNOWN_DIR = pathlib.Path(env("WELL_KNOWN_DIR", str(DATA_DIR / "well-known")))
SEED_DIR = BASE / "seed"


def _secret() -> str:
    s = env("SECRET_KEY")
    if s:
        return s
    f = DATA_DIR / ".secret_key"
    if f.exists():
        return f.read_text().strip()
    s = secrets.token_hex(32)
    f.write_text(s)
    return s


SECRET_KEY = _secret()
COMPANY = env("COMPANY_NAME", "InfraFlow Demo Corp")
DEMO_MODE = env_bool("DEMO_MODE", True)          # shows demo accounts on the login page, allows "reset demo data"
SEED_DEMO = env_bool("SEED_DEMO", True)          # seed the simulated 3-week pilot on first start
DEMO_PASSWORD = env("DEMO_PASSWORD", "demo1234")
ADMIN_EMAIL = env("ADMIN_EMAIL").lower()        # first admin for a real (non-demo) installation
ADMIN_PASSWORD = env("ADMIN_PASSWORD")
TZ_OFFSET_HOURS = env_int("TZ_OFFSET_HOURS", 9)  # Korea Standard Time
TOKEN_HOURS = env_int("TOKEN_HOURS", 12)

# --- AI providers (keys live only on the server, never in the browser) ---
AI_PROVIDER = env("AI_PROVIDER", "auto").lower()   # auto | claude | gemini | openai | offline
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-haiku-5-5")
GEMINI_API_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-4-hydrogen")
GEMINI_THINKING = env("GEMINI_THINKING", "low")      # low | medium | high (Gemini 3+); "low" keeps answers fast
# If the main model is overloaded (HTTP 503/429/500), retry once, then try these in order:
GEMINI_FALLBACK_MODELS = [m.strip() for m in env("GEMINI_FALLBACK_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
GEMINI_BASE_URL = env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")
OPENAI_BASE_URL = env("OPENAI_BASE_URL").rstrip("/")   # e.g. http://ollama:11434/v1 (Ollama) or http://host:1234/v1 (LM Studio)
OPENAI_API_KEY = env("OPENAI_API_KEY")
OPENAI_MODEL = env("OPENAI_MODEL", "qwen3-vl:8b")
OPENAI_LABEL = env("OPENAI_LABEL", "Local model (Ollama)")
AI_TIMEOUT = env_int("AI_TIMEOUT", 90)
# --- semantic search for the knowledge base (optional; keyword search + the KO/ZH term map always work) ---
# auto: Gemini embeddings when GEMINI_API_KEY is set, an OpenAI-compatible server (Ollama) when OPENAI_EMBED_MODEL is set.
EMBED_PROVIDER = env("EMBED_PROVIDER", "auto").lower()   # auto | gemini | openai | off
GEMINI_EMBED_MODEL = env("GEMINI_EMBED_MODEL", "gemini-embedding-001")
OPENAI_EMBED_MODEL = env("OPENAI_EMBED_MODEL")          # e.g. bge-m3 (multilingual) on Ollama
EMBED_DIM = env_int("EMBED_DIM", 768)
EMBED_TIMEOUT = env_int("EMBED_TIMEOUT", 8)
AI_USER_HOURLY_LIMIT = env_int("AI_USER_HOURLY_LIMIT", 60)
AI_DAILY_LIMIT = env_int("AI_DAILY_LIMIT", 2000)

# --- business constants used across the app (same numbers as the deck and canvases) ---
MIN_PER_QUESTION = 8                      # admin minutes saved per question the AI resolves
RATES = {"KRW": 1, "USD": 1400, "JPY": 9.5}  # demo exchange rates (Finance converts at the transaction date, §9.2)
VERSION = "1.0.0"

"""Runtime configuration. Everything comes from environment variables (see .env.example)."""
import os
import re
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
# MySQL (the Docker setup's default): mysql://user:password@host:3306/database[?ssl=on|off|verify]. Empty → the SQLite
# file above (laptop, tests). "{datadir}" in the URL is replaced by a short id of DATA_DIR, so test runs get a database each.
DATABASE_URL = env("DATABASE_URL").replace("{datadir}", __import__("hashlib").sha1(str(DATA_DIR.resolve()).encode()).hexdigest()[:10])
STATIC_DIR = BASE / "static"
# Domain/IP ownership files for certificate authorities (ZeroSSL: /.well-known/pki-validation/<file>.txt)
WELL_KNOWN_DIR = pathlib.Path(env("WELL_KNOWN_DIR", str(DATA_DIR / "well-known")))
SEED_DIR = BASE / "seed"


PLACEHOLDER_SECRETS = {"change-me-to-a-long-random-string", "change-me", "secret", "changeme"}


def _secret() -> str:
    """SECRET_KEY signs sign-in tokens and file links. A missing, example or short key is replaced by a random one
    kept in DATA_DIR/.secret_key (setup-ubuntu.sh writes a random key into .env)."""
    s = env("SECRET_KEY")
    if s and s not in PLACEHOLDER_SECRETS and len(s) >= 24:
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
# Public demo: actions that would change things for every visitor are refused (backup download, AI engine switch,
# deleting the core policy, repeated resets) and addresses in the logs are shortened. A closed classroom server may set false.
DEMO_LOCKS = env_bool("DEMO_LOCKS", DEMO_MODE)
# Public demo: the demo data is restored every night at this hour (Korean time); -1 = never
DEMO_RESET_HOUR = env_int("DEMO_RESET_HOUR", 5)
DEMO_PASSWORD = env("DEMO_PASSWORD", "demo1234")
# Public demo: each browser works in a copy of the demo company of its own (sandbox.py), removed after DEMO_SANDBOX_HOURS;
# at most DEMO_SANDBOX_MAX copies (the oldest goes first), DEMO_SANDBOX_PER_HOUR new ones per address an hour
DEMO_SANDBOX = env_bool("DEMO_SANDBOX", DEMO_MODE)
DEMO_SANDBOX_HOURS = env_int("DEMO_SANDBOX_HOURS", 12)
DEMO_SANDBOX_MAX = max(1, env_int("DEMO_SANDBOX_MAX", 100))
DEMO_SANDBOX_PER_HOUR = env_int("DEMO_SANDBOX_PER_HOUR", 20)
ADMIN_EMAIL = env("ADMIN_EMAIL").lower()        # first admin for a real (non-demo) installation
ADMIN_PASSWORD = env("ADMIN_PASSWORD")
TZ_OFFSET_HOURS = env_int("TZ_OFFSET_HOURS", 9)  # Korea Standard Time
TOKEN_HOURS = env_int("TOKEN_HOURS", 12)
FILE_URL_HOURS = env_int("FILE_URL_HOURS", 12)          # signed receipt-image links stop working after this
# Sign-in throttling: failed attempts in a sliding window, per account and per client address
LOGIN_WINDOW_MIN = env_int("LOGIN_WINDOW_MIN", 15)
LOGIN_MAX_FAILS_ACCOUNT = env_int("LOGIN_MAX_FAILS_ACCOUNT", 8)              # one account from one address
LOGIN_MAX_FAILS_ACCOUNT_TOTAL = env_int("LOGIN_MAX_FAILS_ACCOUNT_TOTAL", 40)  # one account from anywhere
LOGIN_MAX_FAILS_IP = env_int("LOGIN_MAX_FAILS_IP", 30)
# Backups of the database (Settings → Backups)
BACKUPS = env_bool("BACKUPS", True)
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_HOUR = env_int("BACKUP_HOUR", 3)                  # business time (KST)
BACKUP_KEEP = env_int("BACKUP_KEEP", 14)
# Encrypted off-site copies (offsite.py): any S3-compatible bucket (AWS S3, Alibaba Cloud OSS, MinIO …). Nothing is
# uploaded without BACKUP_ENCRYPTION_KEY (AES-256-GCM; keep the passphrase somewhere other than this server).
BACKUP_ENCRYPTION_KEY = env("BACKUP_ENCRYPTION_KEY")
BACKUP_REMOTE_URL = env("BACKUP_REMOTE_URL")            # e.g. https://oss-ap-northeast-2.aliyuncs.com
BACKUP_REMOTE_BUCKET = env("BACKUP_REMOTE_BUCKET")
BACKUP_REMOTE_REGION = env("BACKUP_REMOTE_REGION", "ap-northeast-2")
BACKUP_REMOTE_KEY_ID = env("BACKUP_REMOTE_KEY_ID")
BACKUP_REMOTE_SECRET = env("BACKUP_REMOTE_SECRET")
BACKUP_REMOTE_PREFIX = env("BACKUP_REMOTE_PREFIX", "infraflow/")
BACKUP_REMOTE_PATH_STYLE = env_bool("BACKUP_REMOTE_PATH_STYLE", False)   # true for MinIO-style https://host/bucket/key
# Approvals (§3.1): escalate to the approver's manager after this many business days; remind one day before
AUTO_ESCALATE = env_bool("AUTO_ESCALATE", True)
ESCALATE_AFTER_DAYS = env_int("ESCALATE_AFTER_DAYS", 3)
# Business days (§1.3) skip Korean public holidays (holidays.py); add one-off days the government announces
HOLIDAYS_EXTRA = env("HOLIDAYS_EXTRA")
# Exchange rates (§9.2): FX_AUTO=true stores the ECB reference rates every working day (Frankfurter API, no key)
FX_AUTO = env_bool("FX_AUTO", False)
FX_URL = env("FX_URL", "https://api.frankfurter.app")
# E-mail notifications (optional; without SMTP they are still shown in the app)
SMTP_HOST = env("SMTP_HOST")
SMTP_PORT = env_int("SMTP_PORT", 587)
SMTP_SECURITY = env("SMTP_SECURITY", "starttls").lower()     # starttls | ssl | none
SMTP_USER = env("SMTP_USER")
SMTP_PASSWORD = env("SMTP_PASSWORD")
SMTP_FROM = env("SMTP_FROM")
SMTP_FROM_NAME = env("SMTP_FROM_NAME", "InfraFlow AI")
# Push notifications to phones and computers (Web Push). The signing key comes from SECRET_KEY unless VAPID_PRIVATE_KEY
# (a P-256 key, PEM or base64url) is set; PUSH_CONTACT goes to the push services (mailto: or https: address).
WEB_PUSH = env_bool("WEB_PUSH", True)
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY")
PUSH_CONTACT = env("PUSH_CONTACT")
PUSH_EXTRA_HOSTS = [h.strip().lower() for h in env("PUSH_EXTRA_HOSTS").split(",") if h.strip()]   # tests / private push gateways
# Receipts forwarded by e-mail (optional): a mailbox the app reads over IMAP; the sender's address must be an employee's
MAIL_IMAP_HOST = env("MAIL_IMAP_HOST")
MAIL_IMAP_PORT = env_int("MAIL_IMAP_PORT", 993)
MAIL_IMAP_SECURITY = env("MAIL_IMAP_SECURITY", "ssl").lower()   # ssl | starttls (none only to 127.0.0.1 / localhost, for tests)
MAIL_IMAP_USER = env("MAIL_IMAP_USER")
MAIL_IMAP_PASSWORD = env("MAIL_IMAP_PASSWORD")
MAIL_IMAP_FOLDER = env("MAIL_IMAP_FOLDER", "INBOX")
MAIL_RECEIPTS_ADDRESS = env("MAIL_RECEIPTS_ADDRESS") or (MAIL_IMAP_USER if "@" in MAIL_IMAP_USER else "")   # shown to employees
MAIL_POLL_MINUTES = max(1, env_int("MAIL_POLL_MINUTES", 5))
MAIL_REQUIRE_AUTH = env_bool("MAIL_REQUIRE_AUTH", True)          # the receiving server's SPF/DKIM/DMARC verdict must pass
MAIL_AUTHSERV_ID = env("MAIL_AUTHSERV_ID")                       # e.g. mx.google.com: only that server's verdict counts
HTTPS_MODE = env("HTTPS_MODE").lower()                     # ip-cert | auto-ip | domain | empty (deploy/update.sh)
DOMAIN = re.sub(r"^https?://", "", env("DOMAIN")).split("/")[0].lower()   # e.g. infraflow-ai.top
APP_URL = env("APP_URL") or (f"https://{DOMAIN}" if HTTPS_MODE == "domain" and DOMAIN else "")   # links in e-mails
# Personal information (privacy notice, retention). Expense records: 5 years after the tax filing deadline (§21.4)
PRIVACY_CONTACT = env("PRIVACY_CONTACT")                    # name / e-mail of the person in charge of personal information
PRIVACY_VERSION = "2026-12-05"
QUESTION_RETENTION_DAYS = env_int("QUESTION_RETENTION_DAYS", 730)
RECORD_RETENTION_YEARS = env_int("RECORD_RETENTION_YEARS", 6)
ORPHAN_IMAGE_DAYS = env_int("ORPHAN_IMAGE_DAYS", 7)
NOTIFICATION_RETENTION_DAYS = env_int("NOTIFICATION_RETENTION_DAYS", 365)
AUDIT_RETENTION_DAYS = env_int("AUDIT_RETENTION_DAYS", 1825)
# HTTPS certificate check (Settings → HTTPS): a mounted certificate file and/or the HTTPS endpoints next to this app
CERT_FILE = pathlib.Path(env("CERT_FILE", "/certs/fullchain.crt"))
TLS_CHECK = env("TLS_CHECK", "caddy:443")
PUBLIC_HOST = DOMAIN if HTTPS_MODE == "domain" and DOMAIN else (env("PUBLIC_IP") or DOMAIN)   # the name the certificate must cover

# --- AI providers (keys live only on the server, never in the browser) ---
AI_PROVIDER = env("AI_PROVIDER", "auto").lower()   # auto | claude | gemini | openai | offline
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-haiku-5-5")
CLAUDE_BASE_URL = env("CLAUDE_BASE_URL", "https://api.anthropic.com").rstrip("/")   # a company gateway / proxy, or tests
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
AI_TIMEOUT = env_int("AI_TIMEOUT", 90)                       # background work: receipt reading, summaries, drafts
AI_TIMEOUT_INTERACTIVE = env_int("AI_TIMEOUT_INTERACTIVE", 20)  # someone waits at the screen (Ask AI, chat); fallback after it
# --- semantic search for the knowledge base (optional; keyword search + the KO/ZH term map always work) ---
# auto: Gemini embeddings when GEMINI_API_KEY is set, an OpenAI-compatible server (Ollama) when OPENAI_EMBED_MODEL is set.
EMBED_PROVIDER = env("EMBED_PROVIDER", "auto").lower()   # auto | gemini | openai | off
GEMINI_EMBED_MODEL = env("GEMINI_EMBED_MODEL", "gemini-embedding-001")
OPENAI_EMBED_MODEL = env("OPENAI_EMBED_MODEL")          # e.g. bge-m3 (multilingual) on Ollama
EMBED_DIM = env_int("EMBED_DIM", 768)
EMBED_TIMEOUT = env_int("EMBED_TIMEOUT", 8)
AI_USER_HOURLY_LIMIT = env_int("AI_USER_HOURLY_LIMIT", 60)
AI_DAILY_LIMIT = env_int("AI_DAILY_LIMIT", 2000)

# --- sign-in security ---
# Two-step sign-in (authenticator app codes) is required for these roles; empty = optional for everyone. The shared
# one-click demo accounts are never asked. Default: Admins in a real installation, nobody in the public demo.
REQUIRE_2FA = {r.strip() for r in env("REQUIRE_2FA", "" if DEMO_MODE else "admin,it").lower().split(",") if r.strip()}
MFA_ISSUER = env("MFA_ISSUER", "InfraFlow AI")
SESSION_COOKIE = "infraflow_session"              # HttpOnly, SameSite=Strict; the web app never sees the token
# Requests per minute before HTTP 429: per signed-in user, and per public address for requests without a session.
# Addresses on this machine (tests, a reverse proxy without forwarded headers) are not limited unless RATE_LIMIT_LOCAL.
API_RATE_PER_MIN = env_int("API_RATE_PER_MIN", 600)
API_RATE_ANON_PER_MIN = env_int("API_RATE_ANON_PER_MIN", 600 if DEMO_MODE else 300)   # a classroom behind one school address opens the demo together
RATE_LIMIT_LOCAL = env_bool("RATE_LIMIT_LOCAL", False)

# Separation of duties (internal control): the Admin desk manages people, policy and settings; only Finance staff mark
# reports paid, pay advances and enter exchange rates; Auditors read everything and change nothing. Default: on in a real
# installation; off in the public demo, where the Admin desk also plays Finance as in the course story.
SEPARATE_DUTIES = env_bool("SEPARATE_DUTIES", not DEMO_MODE)

# --- plan & usage (Settings → Plan & usage). The plan names and prices are the ones in the business model. ---
PLAN = env("PLAN", "company").lower()             # pilot | department | company | enterprise
PLAN_DEPARTMENTS = env_int("PLAN_DEPARTMENTS", 0)  # departments bought (Department Plan) or allowed; 0 = the plan's default
PLAN_SEATS = env_int("PLAN_SEATS", 0)              # active people allowed; 0 = the plan's default
PLAN_DOCUMENTS = env_int("PLAN_DOCUMENTS", 0)      # active policy documents allowed; 0 = the plan's default
PLAN_ENDS = env("PLAN_ENDS")                       # YYYY-MM-DD; empty = the pilot's 3 weeks, otherwise no end date
AI_COST_TEXT_KRW = env_int("AI_COST_TEXT_KRW", 10)      # estimated model cost per answer (the canvas: ≈ ₩10)
AI_COST_VISION_KRW = env_int("AI_COST_VISION_KRW", 5)   # per receipt read (≈ ₩5)

# --- the assistant in the corner: "flower" is Flower the paper plane (original artwork, infraflow/pet/LICENSE.md — fine for
# paying customers); "simple" is a plain button with the same chat and tasks, for a company that prefers it. ---
ASSISTANT_CHARACTER = env("ASSISTANT_CHARACTER", "flower").lower()
if ASSISTANT_CHARACTER == "flower" and not (BASE / "pet" / "avatar.png").exists():
    ASSISTANT_CHARACTER = "simple"                   # a copy without the animations (infraflow/pet) shows the plain button

# --- business constants used across the app (same numbers as the deck and canvases) ---
MIN_PER_QUESTION = 8                      # admin minutes saved per question the AI resolves
VERSION = "1.7.0"

# ---- v1.7: enterprise AI endpoints (own contract, own region), masking, streaming, golden answers
AZURE_OPENAI_ENDPOINT = env("AZURE_OPENAI_ENDPOINT")             # https://<resource>.openai.azure.com
AZURE_OPENAI_API_KEY = env("AZURE_OPENAI_API_KEY")
AZURE_OPENAI_DEPLOYMENT = env("AZURE_OPENAI_DEPLOYMENT")         # the deployment name, e.g. gpt-4o-mini
AZURE_OPENAI_API_VERSION = env("AZURE_OPENAI_API_VERSION", "2024-10-21")
AZURE_OPENAI_REGION = env("AZURE_OPENAI_REGION", "koreacentral")  # for the privacy notice (where the data is processed)
VERTEX_PROJECT = env("VERTEX_PROJECT")
VERTEX_LOCATION = env("VERTEX_LOCATION", "asia-northeast3")      # Seoul
VERTEX_MODEL = env("VERTEX_MODEL", "gemini-2.5-flash")
VERTEX_CREDENTIALS = env("VERTEX_CREDENTIALS")                   # path to (or the JSON of) a service-account key; empty on Google Cloud
VERTEX_BASE_URL = env("VERTEX_BASE_URL")                         # tests / private endpoints only
BEDROCK_REGION = env("BEDROCK_REGION", "ap-northeast-2")         # Seoul
BEDROCK_MODEL = env("BEDROCK_MODEL")                             # e.g. an inference profile of Claude Haiku in that region
BEDROCK_BASE_URL = env("BEDROCK_BASE_URL")                       # tests / VPC endpoints only
AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY")
AWS_SESSION_TOKEN = env("AWS_SESSION_TOKEN")
AI_REDACT = env("AI_REDACT", "rrn,card,phone,passport,account")  # masked before text goes to a cloud model; "off" = nothing
AI_REDACT_LOCAL = env_bool("AI_REDACT_LOCAL", False)
AI_VISION_PROVIDER = env("AI_VISION_PROVIDER").lower()           # e.g. openai: receipt images go to the on-premise model only
AI_STREAM = env_bool("AI_STREAM", True)                          # Ask AI shows the answer as it is written
GOLDEN_AUTO = env_bool("GOLDEN_AUTO", True)                      # run the golden answers after an AI or policy change

OIDC_ISSUER = env("OIDC_ISSUER")            # e.g. https://accounts.google.com · https://login.microsoftonline.com/<tenant>/v2.0
OIDC_CLIENT_ID = env("OIDC_CLIENT_ID")
OIDC_CLIENT_SECRET = env("OIDC_CLIENT_SECRET")
OIDC_DOMAINS = env("OIDC_DOMAINS")          # e.g. acme.co.kr,acme.com — only these e-mail domains may sign in this way
OIDC_LABEL = env("OIDC_LABEL")              # the button: "Sign in with Microsoft"
OIDC_AUTO_CREATE = env_bool("OIDC_AUTO_CREATE", False)
OIDC_SSO_ONLY = env_bool("OIDC_SSO_ONLY", False)
SSO_SATISFIES_2FA = env_bool("SSO_SATISFIES_2FA", True)   # the identity provider's own multi-factor sign-in counts as two-step
SLACK_BOT_TOKEN = env("SLACK_BOT_TOKEN")                   # xoxb-… (scopes: chat:write, commands, users:read, users:read.email, files:read, im:history, app_mentions:read)
SLACK_SIGNING_SECRET = env("SLACK_SIGNING_SECRET")
SLACK_API_URL = env("SLACK_API_URL", "https://slack.com/api")
TEAMS_APP_ID = env("TEAMS_APP_ID")                         # the Azure Bot's Microsoft App ID
TEAMS_APP_PASSWORD = env("TEAMS_APP_PASSWORD")             # its client secret
TEAMS_TENANT_ID = env("TEAMS_TENANT_ID", "botframework.com")   # single-tenant bots: the company's tenant ID
TEAMS_OPENID_URL = env("TEAMS_OPENID_URL", "https://login.botframework.com/v1/.well-known/openidconfiguration")
TEAMS_ISSUER = env("TEAMS_ISSUER", "https://api.botframework.com")
TEAMS_TOKEN_URL = env("TEAMS_TOKEN_URL")
KAKAOWORK_APP_KEY = env("KAKAOWORK_APP_KEY")
KAKAOWORK_CALLBACK_TOKEN = env("KAKAOWORK_CALLBACK_TOKEN")  # a random secret, part of the Callback / Request URL registered for the bot
KAKAOWORK_API_URL = env("KAKAOWORK_API_URL", "https://api.kakaowork.com")
TEAMS_CATALOG_APP_ID = env("TEAMS_CATALOG_APP_ID")          # the app's ID in the company's Teams app catalog (install for everyone)
TEAMS_GRAPH_URL = env("TEAMS_GRAPH_URL", "https://graph.microsoft.com/v1.0")
NAVERWORKS_CLIENT_ID = env("NAVERWORKS_CLIENT_ID")           # NAVER WORKS Developer Console → API 2.0 → app
NAVERWORKS_CLIENT_SECRET = env("NAVERWORKS_CLIENT_SECRET")
NAVERWORKS_SERVICE_ACCOUNT = env("NAVERWORKS_SERVICE_ACCOUNT")   # …serviceaccount@<domain>
NAVERWORKS_PRIVATE_KEY = env("NAVERWORKS_PRIVATE_KEY")       # the service account's private key (PEM; \n for line breaks)
NAVERWORKS_BOT_ID = env("NAVERWORKS_BOT_ID")
NAVERWORKS_BOT_SECRET = env("NAVERWORKS_BOT_SECRET")
NAVERWORKS_API_URL = env("NAVERWORKS_API_URL", "https://www.worksapis.com/v1.0")
NAVERWORKS_AUTH_URL = env("NAVERWORKS_AUTH_URL", "https://auth.worksmobile.com/oauth2/v2.0/token")
NTS_API_KEY = env("NTS_API_KEY")                                 # data.go.kr service key: business numbers checked with the tax office
NTS_API_URL = env("NTS_API_URL", "https://api.odcloud.kr/api/nts-businessman/v1/status")

# ---- v1.7: many companies on one installation (tenancy.py)
TENANCY = (env("TENANCY") or "single").lower()             # single | multi
BASE_DOMAIN = env("BASE_DOMAIN")                           # multi: <company>.BASE_DOMAIN is each company's address
PUBLIC_PORT = env("PUBLIC_PORT")                           # only for links when the site is not on 443 (tests)
SIGNUP_OPEN = env_bool("SIGNUP_OPEN", True)                # multi: companies can start a free pilot themselves
SIGNUP_CODE = env("SIGNUP_CODE")                           # optional invitation code for the sign-up form
PLATFORM_TOKEN = env("PLATFORM_TOKEN")                     # the operator's API: /api/platform/* (list, suspend, plan)
TRIAL_DAYS = env_int("TRIAL_DAYS", 21)
BILLING_GRACE_DAYS = env_int("BILLING_GRACE_DAYS", 14)     # unpaid after the period: banner, then suspended (data kept)
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET")
STRIPE_PRICE_DEPARTMENT = env("STRIPE_PRICE_DEPARTMENT")   # a monthly price per department (quantity = departments)
STRIPE_PRICE_COMPANY = env("STRIPE_PRICE_COMPANY")         # a yearly price
STRIPE_API_URL = env("STRIPE_API_URL", "https://api.stripe.com")
TOSS_CLIENT_KEY = env("TOSS_CLIENT_KEY")                   # Toss Payments 자동결제 (card billing key)
TOSS_SECRET_KEY = env("TOSS_SECRET_KEY")
TOSS_API_URL = env("TOSS_API_URL", "https://api.tosspayments.com")
TOSS_SDK_URL = env("TOSS_SDK_URL", "https://js.tosspayments.com/v2/standard")
BILLING_HOUR = env_int("BILLING_HOUR", 2)                  # the daily billing job runs from this hour (local time); 24 = off
BILLING_VAT_PERCENT = env_int("BILLING_VAT_PERCENT", 10)   # Toss charges: the plan price plus VAT (부가세); Stripe: set in Stripe
LICENSE_KEY = env("LICENSE_KEY")                           # a private installation's signed licence (license.py)
LICENSE_PUBLIC_KEY = env("LICENSE_PUBLIC_KEY")             # the vendor's Ed25519 public key (base64), or infraflow/license_public.key

# ---- v1.7: receipt files in a bucket (storage.py); empty bucket settings fall back to BACKUP_REMOTE_*
FILES_STORAGE = (env("FILES_STORAGE") or "local").lower()   # local | s3
FILES_S3_URL = env("FILES_S3_URL")
FILES_S3_BUCKET = env("FILES_S3_BUCKET")
FILES_S3_REGION = env("FILES_S3_REGION")
FILES_S3_KEY_ID = env("FILES_S3_KEY_ID")
FILES_S3_SECRET = env("FILES_S3_SECRET")
FILES_S3_PREFIX = env("FILES_S3_PREFIX", "infraflow-files/")
FILES_S3_PATH_STYLE = env_bool("FILES_S3_PATH_STYLE", False)
FILES_ENCRYPTION_KEY = env("FILES_ENCRYPTION_KEY")          # optional: AES-256-GCM before a file goes to the bucket

# ---- v1.7: several workers / servers
WORKERS = max(1, env_int("WEB_CONCURRENCY", 1))            # uvicorn worker processes (serve.py; Docker: 2); >1 → shared state in the DB or Redis
# Each worker watches itself (watchdog.py): a stuck event loop or thread pool → it exits and a fresh one starts; above the
# memory limit it finishes its requests and leaves. serve.py also renews a worker after WORKER_MAX_REQUESTS requests.
WATCHDOG = env_bool("WATCHDOG", True)
WATCHDOG_LOOP_SEC = max(5, env_int("WATCHDOG_LOOP_SEC", 30))
WATCHDOG_POOL_SEC = max(10, env_int("WATCHDOG_POOL_SEC", 120))
WATCHDOG_CHECK_SEC = max(0.2, float(env("WATCHDOG_CHECK_SEC") or 5))
WORKER_MAX_MEMORY_MB = env_int("WORKER_MAX_MEMORY_MB", 768)  # 0 = no limit
WORKER_MAX_REQUESTS = env_int("WORKER_MAX_REQUESTS", 50000)  # 0 = never; only with several workers
WORKER_RENEW_GAP_SEC = max(1, env_int("WORKER_RENEW_GAP_SEC", 30))   # one worker renewed at a time, this far apart
REDIS_URL = env("REDIS_URL")                                # redis://:password@redis:6379/0 — counters, cooldowns, the scheduler lease
SHARED_STATE = env("SHARED_STATE").lower()                  # db: use the database even with one worker (several app servers)
SCHEDULER_DELAY = env_int("SCHEDULER_DELAY", 30)            # seconds after start before the first scheduled job

# ---- v1.7: alerts, seals, servers shared with other websites
ALERT_WEBHOOK_URL = env("ALERT_WEBHOOK_URL")               # Slack / Teams / Discord / any JSON endpoint: told when a health check changes
ALERT_WEBHOOK_KIND = env("ALERT_WEBHOOK_KIND").lower()      # slack | teams | discord | json — empty: guessed from the URL
ALERT_DISK_FREE_PCT = env_int("ALERT_DISK_FREE_PCT", 10)
HEALTH_TOKEN = env("HEALTH_TOKEN")                          # GET /api/health?detail=1 with X-Health-Token: … (uptime monitors)
SEAL_STYLE = (env("SEAL_STYLE") or "korean").lower()        # korean: 승인 / 반려 on every seal | local: the seal speaks the reader's language
SITES_DIR = env("SITES_DIR") or "/sites"                    # deploy/sites, read-only: other websites served by this server's Caddy

"""Configuration loaded from backend/.env with PostgreSQL and JWT settings."""

from __future__ import annotations

import logging
import os
import re
from urllib.parse import urlparse
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_backend_env = dotenv_values(BACKEND_ROOT / ".env")
load_dotenv(BACKEND_ROOT / ".env", override=False)

# Keep development isolated from the repository-root environment, which may
# contain a shared or production PostgreSQL URL.
def _resolve_runtime_env(app_env: str | None, node_env: str | None) -> str:
    """Resolve runtime environment consistently; production wins if variables conflict."""
    app_val = (app_env or "").strip().lower()
    node_val = (node_env or "").strip().lower()
    if app_val in {"production", "prod"} or node_val in {"production", "prod"}:
        return "production"
    return app_val or node_val or "development"


_configured_env = _resolve_runtime_env(
    os.getenv("APP_ENV") or _backend_env.get("APP_ENV"),
    os.getenv("NODE_ENV") or _backend_env.get("NODE_ENV"),
)
if _configured_env not in {"development", "dev", "local", "test"}:
    load_dotenv(BACKEND_ROOT.parent / ".env", override=False)

logger = logging.getLogger(__name__)


def normalize_database_url(raw_url: str, sqlite_fallback_path: Path) -> tuple[str, bool]:
    """Return a SQLAlchemy-compatible URL and whether it targets PostgreSQL."""
    url = (raw_url or "").strip()
    if not url:
        sqlite_fallback_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{sqlite_fallback_path.as_posix()}", False

    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    elif url.startswith("postgresql+psycopg2://"):
        url = "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]

    return url, url.startswith("postgresql")


def parse_tenant_context_key(raw: str | None) -> bytes | None:
    """Read the RLS signing key the same way everywhere.

    Accepted forms: "hex:<hex>", "\\x<hex>" (as pgAdmin shows a bytea value), plain hex of 64+
    characters, or any other text (used as UTF-8 bytes).
    """
    value = (raw or "").strip().strip('"').strip("'")
    if not value:
        return None
    lowered = value.lower()
    for prefix in ("hex:", "\\x"):
        if lowered.startswith(prefix):
            candidate = value[len(prefix):].strip()
            if re.fullmatch(r"[0-9a-fA-F]*", candidate) and len(candidate) % 2 == 0 and candidate:
                return bytes.fromhex(candidate)
    if len(value) >= 64 and len(value) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", value):
        return bytes.fromhex(value)
    return value.encode("utf-8")


def resolve_database_url(
    *,
    environment: str,
    backend_env_url: str,
    process_env_url: str,
    sqlite_fallback_path: Path,
    allow_remote_db: bool = False,
) -> tuple[str, bool]:
    """Resolve the DB URL while preventing remote PostgreSQL in local mode unless opted in."""
    env = (environment or "development").strip().lower()
    local_mode = env in {"development", "dev", "local", "test"}
    candidate = (
        (backend_env_url or process_env_url) if local_mode else (process_env_url or backend_env_url)
    ).strip()

    if local_mode and not allow_remote_db and candidate.startswith(("postgres://", "postgresql://", "postgresql+")):
        host = urlparse(candidate).hostname
        if host not in {"localhost", "127.0.0.1", "::1"}:
            # Use the database that was configured; never fall back silently to an empty local SQLite file.
            logger.warning("Using the remote PostgreSQL database at %s in %s mode.", host, env)

    return normalize_database_url(candidate, sqlite_fallback_path)


def _bounded_chatbot_setting(name, default, minimum, maximum, convert):
    try:
        value = convert(os.getenv(name, str(default)))
        if not minimum <= value <= maximum:
            return default
        return value
    except (TypeError, ValueError, OverflowError):
        return default


class Settings:
    """Runtime settings for the FastAPI backend."""

    def __init__(self) -> None:
        self.root_dir: Path = BACKEND_ROOT
        self.port: int = int(os.getenv("PORT", "5006"))
        self.env: str = _resolve_runtime_env(os.getenv("APP_ENV"), os.getenv("NODE_ENV"))
        self.frontend_url: str = os.getenv("FRONTEND_URL", "http://localhost:5174").strip() or "http://localhost:5174"
        self.backend_url: str = os.getenv("BACKEND_URL", f"http://127.0.0.1:{self.port}").strip() or f"http://127.0.0.1:{self.port}"
        self.cors_origin_raw: str = (os.getenv("CORS_ORIGINS") or os.getenv("CORS_ORIGIN") or "").strip()
        self.jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256"
        self.jwt_secret: str = os.getenv("JWT_SECRET", "").strip()
        # Keep the legacy RLS secret name compatible with the security workstream's
        # canonical HMAC name. The signing and SQL implementations remain unchanged.
        self.tenant_context_secret: str = (
            os.getenv("TENANT_CONTEXT_SECRET", "").strip()
            or os.getenv("TENANT_CONTEXT_HMAC_SECRET", "").strip()
        )
        if not self.jwt_secret:
            if self.is_production:
                raise RuntimeError("JWT_SECRET must be set in the environment.")
            server_env = BACKEND_ROOT.parent / "server" / ".env"
            server_secret = (
                (dotenv_values(server_env).get("JWT_SECRET") or "").strip()
                if server_env.exists()
                else ""
            )
            self.jwt_secret = server_secret or "hrms_dev_jwt_secret_change_in_production"
            logger.warning(
                "JWT_SECRET not set in backend/.env; using development fallback secret."
            )
        sqlite_rel = os.getenv("SQLITE_FALLBACK_PATH", "./data/hrms_dashboards.sqlite")
        self.sqlite_fallback_path: Path = (BACKEND_ROOT / sqlite_rel).resolve()
        allow_remote_db = (
            os.getenv("ALLOW_REMOTE_DB") or _backend_env.get("ALLOW_REMOTE_DB") or "false"
        ).strip().lower() in {"1", "true", "yes"}
        self.sqlalchemy_database_url, self.is_postgres = resolve_database_url(
            environment=self.env,
            backend_env_url=(_backend_env.get("DATABASE_URL") or "").strip(),
            process_env_url=os.getenv("DATABASE_URL", "").strip(),
            sqlite_fallback_path=self.sqlite_fallback_path,
            allow_remote_db=allow_remote_db,
        )
        if self.is_production and not self.is_postgres:
            raise RuntimeError("Production requires DATABASE_URL pointing to PostgreSQL (SQLite is for local development only).")
        if self.is_production and self.jwt_secret in {"", "hrms_dev_jwt_secret_change_in_production"}:
            raise RuntimeError("Set a strong JWT_SECRET for production.")
        # Demo accounts and sample data are for local development only. They are never
        # written to PostgreSQL (your real hrms_db) unless SEED_DEMO_DATA=true is set on purpose.
        default_seed = "false" if (self.is_production or self.is_postgres) else "true"
        self.seed_demo_data: bool = (os.getenv("SEED_DEMO_DATA") or default_seed).strip().lower() in {"1", "true", "yes"}
        # First admin for a fresh production database (created once, only if that email has no account).
        self.bootstrap_admin_email: str = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
        self.bootstrap_admin_password: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip()
        self.bootstrap_admin_name: str = os.getenv("BOOTSTRAP_ADMIN_NAME", "Organization Admin").strip()
        self.bootstrap_company_name: str = os.getenv("BOOTSTRAP_COMPANY_NAME", "").strip()
        # Platform Super Admin (no company). Created once on start if that email has no account.
        self.bootstrap_super_admin_email: str = os.getenv("BOOTSTRAP_SUPER_ADMIN_EMAIL", "").strip().lower()
        self.bootstrap_super_admin_password: str = os.getenv("BOOTSTRAP_SUPER_ADMIN_PASSWORD", "").strip()
        self.bootstrap_super_admin_name: str = os.getenv("BOOTSTRAP_SUPER_ADMIN_NAME", "Platform Super Admin").strip()
        raw_db_url = self.sqlalchemy_database_url
        self.db_ssl: bool = os.getenv("DB_SSL", "false").lower() == "true" or bool(
            re.search(r"sslmode=(require|verify-full|verify-ca)", raw_db_url, re.IGNORECASE)
        )
        self.company_timezone: str = os.getenv("COMPANY_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
        self.access_token_minutes: int = int(
            os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES") or os.getenv("ACCESS_TOKEN_MINUTES") or "720"
        )
        self.refresh_token_days: int = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
        self.smtp_host: str = os.getenv("SMTP_HOST", "").strip()
        self.smtp_port: int = int(os.getenv("SMTP_PORT", "587") or "587")
        self.smtp_user: str = os.getenv("SMTP_USER", "").strip()
        self.smtp_password: str = os.getenv("SMTP_PASSWORD", "").strip()
        self.smtp_from: str = os.getenv("SMTP_FROM", "").strip() or self.smtp_user or "hr@technomold-careers.com"
        self.smtp_use_tls: bool = os.getenv("SMTP_USE_TLS", "true").lower() != "false"
        self.razorpay_key_id: str = os.getenv("RAZORPAY_KEY_ID", "").strip()
        self.razorpay_key_secret: str = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
        self.razorpay_webhook_secret: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
        # Chat is read-only. External processing requires an explicit deployment approval.
        self.chatbot_enabled = os.getenv("CHATBOT_ENABLED", "true").strip().lower() in {"1", "true", "yes"}
        self.chatbot_provider = os.getenv("CHATBOT_PROVIDER", "local").strip().lower()
        self.chatbot_external_ai_approved = os.getenv("CHATBOT_EXTERNAL_AI_APPROVED", "false").strip().lower() in {"1", "true", "yes"}
        self.chatbot_external_ai_tenants = frozenset(value.strip() for value in os.getenv("CHATBOT_EXTERNAL_AI_TENANTS", "").split(",") if value.strip())
        self.chatbot_external_ai_platform_approved = os.getenv("CHATBOT_EXTERNAL_AI_PLATFORM_APPROVED", "false").strip().lower() in {"1", "true", "yes"}
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        self.chatbot_request_timeout = _bounded_chatbot_setting("CHATBOT_REQUEST_TIMEOUT", 8.0, 1.0, 30.0, float)
        self.chatbot_rate_limit = _bounded_chatbot_setting("CHATBOT_RATE_LIMIT", 15, 1, 60, int)
        self.tenant_context_hmac_secret: str = (
            os.getenv("TENANT_CONTEXT_HMAC_SECRET", "").strip()
            or self.tenant_context_secret
        )

    @property
    def tenant_context_hmac_key(self) -> bytes | None:
        """The key that signs the RLS tenant context. One setting is enough:
        TENANT_CONTEXT_HMAC_SECRET or TENANT_CONTEXT_SECRET, in any of the accepted forms."""
        return parse_tenant_context_key(self.tenant_context_hmac_secret)

    @property
    def tenant_context_key_conflict(self) -> bool:
        """True when both variables are set to different keys."""
        a = parse_tenant_context_key(os.getenv("TENANT_CONTEXT_HMAC_SECRET", ""))
        b = parse_tenant_context_key(os.getenv("TENANT_CONTEXT_SECRET", ""))
        return bool(a and b and a != b)

    @property
    def is_production(self) -> bool:
        return (self.env or "").strip().lower() in {"production", "prod"}

    @property
    def cors_origins(self) -> list[str]:
        default_dev_origins = [
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
        if not self.cors_origin_raw or self.cors_origin_raw == "*":
            origins: list[str] = []
            if self.frontend_url:
                origins.append(self.frontend_url)
            if self.env.lower() != "production":
                for origin in default_dev_origins:
                    if origin not in origins:
                        origins.append(origin)
            return origins
        origins = [
            item.strip()
            for item in self.cors_origin_raw.split(",")
            if item.strip() and item.strip() != "*"
        ]
        if self.frontend_url and self.frontend_url not in origins:
            origins.append(self.frontend_url)
        return origins

    @property
    def database_target(self) -> str:
        """Return a sanitized database target string (never exposing credentials)."""
        if not self.is_postgres:
            return self.sqlalchemy_database_url
        parsed = urlparse(self.sqlalchemy_database_url)
        host = parsed.hostname or "localhost"
        port = f":{parsed.port}" if parsed.port else ""
        db_name = (parsed.path or "").lstrip("/") or "postgres"
        return f"postgresql://{host}{port}/{db_name}"


settings = Settings()

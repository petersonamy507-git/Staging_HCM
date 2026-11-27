from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Environment-based configuration. Real values live in backend/.env (never committed)."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "InovioHCM"
    app_env: str = "development"
    debug: bool = False

    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_name: str = "InovioHCM"
    db_user: str = ""
    db_password: str = ""
    # Full override, used by tests (sqlite) or managed deployments.
    database_url: str | None = None

    jwt_secret: str = Field(default="", description="Required outside tests; at least 32 characters.")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    remember_token_days: int = 30  # a sign-in with "Remember me" stays valid this long

    # true = a direct call to /api/v1 is refused unless it comes through the encrypted gateway (`POST /api/v1/g`, which the web app uses) or carries the developer's token.
    gateway_only: bool | None = None  # None = on in production, off otherwise; set GATEWAY_ONLY=false/true to force it

    # true = the full-access, HR and finance logins must set up two-factor sign-in (authenticator app) at their next sign-in; TWO_FACTOR_ENFORCE=false lifts the requirement (a login that turned it on still uses it).
    two_factor_enforce: bool = True
    # "all" = every login must use it (the hidden developer login excepted); "admins" = only the full-access, HR admin and finance roles, everybody else may turn it on themselves.
    two_factor_scope: str = "all"

    # The password a new login gets when its employee is on the User role and nobody typed one (kept for the start-up phase; DEFAULT_USER_PASSWORD= left empty turns it off).
    # Only this default skips the password strength rule; a password somebody chooses still has to meet it.
    default_user_password: str = "123"

    cors_origins: str = "http://localhost:5173,http://localhost:5174"

    # Capacity (found with the stress test, docs/19-stress-testing.md). Per server process; with several workers each one has its own pool.
    # A request that needs the database holds a connection, and ordinary (def) endpoints run in 40 worker threads: the pool is sized to cover them so a thread never waits for a
    # connection, and a short wait turns a pile-up into a quick error instead of a hang. Keep (pool + overflow) x workers under MySQL's max_connections (151 by default).
    db_pool_size: int = 25
    db_max_overflow: int = 25
    db_pool_timeout: int = 10
    # More requests than this at once get an immediate 503 "busy" instead of queueing without limit (0 = no limit). /health and the devices' own push are never refused.
    max_concurrent_requests: int = 80

    # Email copies of notifications; nothing is sent while SMTP_HOST is empty.
    # Minutes between reads of the biometric devices of Biometric Device Settings (0 = only when someone presses Sync Now).
    device_sync_minutes: int = 5

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    app_url: str = ""  # added to the end of each email so people can open the application

    # HR Assistant (chat popup). The key stays in backend/.env and is never sent to the browser or written to a log.
    # With no key the assistant still works on its built-in rules; AI_PROVIDER=none turns the model off even when a key is set.
    ai_provider: str = ""  # "" = openai when OPENAI_API_KEY is set, "openai", or "none"
    openai_api_key: str = ""
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible chat completions endpoint
    ai_timeout_seconds: int = 15
    app_timezone: str = "Asia/Karachi"  # "yesterday" and "next Monday" in the chat are worked out here
    chat_retention_hours: int = 24  # chats older than this are deleted
    # The browser's session cookie is marked Secure (https only) in production and whenever the request came over https. SESSION_COOKIE_SECURE=true/false forces it,
    # for example true behind a TLS proxy on a server that does not run with APP_ENV=production.
    session_cookie_secure: bool | None = None
    # Biometric devices (services/zk_device.py). DEVICE_NETWORKS: comma separated networks a device address must be in ("10.100.0.0/16,113.203.239.254/32"); empty = any
    # address that is not the server itself, link-local, multicast or reserved. DEVICE_PORTS: the ports a device may be read on.
    device_networks: str = ""
    device_ports: str = "4370"
    trust_forwarded_for: bool = False  # true behind a reverse proxy that sets X-Forwarded-For: the System Logs then show the visitor's address, not the proxy's

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        if not self.db_user:
            raise RuntimeError("DB_USER is not set. Copy backend/.env.example to backend/.env and fill it in.")
        return (
            f"mysql+pymysql://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )

    @property
    def cors_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

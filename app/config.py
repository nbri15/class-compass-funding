"""Configuration. All secrets come from environment variables; nothing secret is committed."""
import os


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "sqlite:///local_dev.db")
    # Supabase / Render give postgres:// or postgresql:// URLs; pin the psycopg2 driver.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_TIME_LIMIT = None
    MAX_CONTENT_LENGTH = 15 * 1024 * 1024  # 15 MB uploads (PDF reports)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True

    # Research / automation safety rails
    VERIFICATION_STALE_DAYS = int(os.environ.get("VERIFICATION_STALE_DAYS", "45"))
    COVERAGE_STALE_DAYS = int(os.environ.get("COVERAGE_STALE_DAYS", "60"))
    MONITOR_USER_AGENT = os.environ.get(
        "MONITOR_USER_AGENT",
        "ClassCompassFundingMonitor/0.1 (+contact: set MONITOR_CONTACT_EMAIL)",
    )
    MONITOR_MIN_SECONDS_BETWEEN_SAME_HOST = float(os.environ.get("MONITOR_MIN_SECONDS_BETWEEN_SAME_HOST", "5"))
    MONITOR_TIMEOUT_SECONDS = float(os.environ.get("MONITOR_TIMEOUT_SECONDS", "20"))
    JOB_TIMEOUT_SECONDS = int(os.environ.get("JOB_TIMEOUT_SECONDS", "300"))


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False


def get_config():
    env = os.environ.get("APP_ENV", "development")
    if env == "production":
        if os.environ.get("SECRET_KEY", "dev-only-change-me") == "dev-only-change-me":
            raise RuntimeError("SECRET_KEY must be set in production.")
        return ProductionConfig
    return Config

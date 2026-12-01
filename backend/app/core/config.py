from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from typing import List, Optional

# Resolve the backend directory (two levels up from config.py: app/core/ -> app/ -> backend/)
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
ENV_PATH = BACKEND_DIR / ".env"

INSECURE_DEFAULT_SECRETS = {
    "your_super_secret_key_change_in_production",
    "changeme",
    "secret",
}

class Settings(BaseSettings):
    PROJECT_NAME: str = "AuraFIT API"
    ENVIRONMENT: str = "development"  # development | staging | production
    MONGODB_URI: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "aurafit"
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = ""  # Optional comma-separated origins for production/staging

    # Security
    JWT_SECRET_KEY: str = "your_super_secret_key_change_in_production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    COOKIE_SECURE: Optional[bool] = None
    COOKIE_SAMESITE: str = "lax"

    # Rate Limiting & Timeouts
    AUTH_RATE_LIMIT_PER_MINUTE: int = 20
    AI_RATE_LIMIT_PER_MINUTE: int = 20
    AI_TIMEOUT_SECONDS: float = 30.0

    # AI Provider
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    model_config = SettingsConfigDict(env_file=str(ENV_PATH), extra="ignore")

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    @property
    def is_cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.is_production

    @property
    def allowed_origins(self) -> List[str]:
        if self.CORS_ORIGINS.strip():
            return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        return [self.FRONTEND_URL]

    def validate_production_settings(self) -> None:
        if not self.is_production:
            return
        if self.JWT_SECRET_KEY in INSECURE_DEFAULT_SECRETS or len(self.JWT_SECRET_KEY) < 32:
            raise RuntimeError("Invalid JWT_SECRET_KEY for production: must be at least 32 characters and non-default.")
        if "localhost" in self.MONGODB_URI or "127.0.0.1" in self.MONGODB_URI:
            raise RuntimeError("Invalid MONGODB_URI for production: cannot point to localhost.")

settings = Settings()

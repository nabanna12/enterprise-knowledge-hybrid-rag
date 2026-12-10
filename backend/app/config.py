"""Application configuration loaded from environment variables and backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Typed application settings with safe local-first defaults."""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Application
    APP_NAME: str = "Enterprise Knowledge AI"
    APP_ENV: Literal["development", "test", "production"] = "development"
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    # Security
    LOCAL_API_AUTH_TOKEN: str = Field(default="change-me-local-dev-token", min_length=8)
    SECRET_KEY: str = Field(default="change-me-secret-key", min_length=8)

    # PostgreSQL + pgvector
    POSTGRES_HOST: str = "127.0.0.1"
    POSTGRES_PORT: int = 15432
    POSTGRES_DB: str = "enterprise_knowledge_ai"
    POSTGRES_USER: str = "eka_user"
    POSTGRES_PASSWORD: str = "change-me-postgres-password"
    DATABASE_URL: str | None = None

    # Redis & Celery
    REDIS_HOST: str = "127.0.0.1"
    REDIS_PORT: int = 6380
    REDIS_URL: str | None = None
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None

    # Embeddings & Reranking
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"
    EMBEDDING_DIMENSION: int = 384
    EMBEDDING_DEVICE: str = "cpu"
    RERANKER_MODEL_NAME: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    RERANKER_DEVICE: str = "cpu"

    # Chunking defaults
    CHUNK_SIZE_TOKENS: int = 600
    CHUNK_OVERLAP_TOKENS: int = 90

    # AI Providers
    AI_MODE: Literal[
        "local_only", "cloud_only", "hybrid", "local", "cloud", "server", "auto"
    ] = "local_only"
    CLOUD_PROVIDER: Literal["groq", "remote", "openai"] = "groq"
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3.2:latest"
    OLLAMA_TIMEOUT_SECONDS: int = 120
    OLLAMA_KEEP_ALIVE: str = "5m"
    OLLAMA_NUM_CTX: int = 4096
    OLLAMA_NUM_THREAD: int = 0

    # Groq Cloud API (API key stored in Windows Credential Manager via keyring)
    GROQ_API_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "llama-3.1-8b-instant"
    GROQ_TIMEOUT_SECONDS: int = 60
    GROQ_ENABLED: bool = False

    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_CONSENT_GRANTED: bool = False
    OPENAI_TIMEOUT_SECONDS: int = 60

    # Remote FastAPI LLM Server
    REMOTE_LLM_BASE_URL: str = ""
    REMOTE_LLM_ENDPOINT_PATH: str = "/api/v1/inference/generate"
    REMOTE_LLM_HEALTH_PATH: str = "/api/v1/health"
    REMOTE_LLM_API_KEY: str = ""
    REMOTE_LLM_MODEL: str = "remote-default"
    REMOTE_LLM_TIMEOUT_SECONDS: int = 60
    REMOTE_LLM_CONSENT_GRANTED: bool = False
    REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY: str = ""
    REMOTE_LLM_ALLOW_INSECURE_HTTP: bool = False

    # Reliability, Circuit Breaker & Rate Limiting
    LLM_MAX_RETRIES: int = 1
    LLM_RETRY_BACKOFF_SECONDS: float = 0.5
    LLM_CIRCUIT_BREAKER_THRESHOLD: int = 3
    LLM_CIRCUIT_BREAKER_RESET_SECONDS: int = 60
    INFERENCE_RATE_LIMIT_PER_MINUTE: int = 60
    INFERENCE_MAX_QUERY_CHARS: int = 4000
    INFERENCE_MAX_PAYLOAD_BYTES: int = 262144

    # Document Processing & File Monitoring
    TESSERACT_CMD: str = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    MAX_FILE_SIZE_MB: int = 100
    WATCHDOG_DEBOUNCE_SECONDS: float = 2.0
    RECONCILE_INTERVAL_SECONDS: int = 300

    # Localhost CORS origins for Tauri 2 / Vite dev
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:1420",
            "http://localhost:1420",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "tauri://localhost",
            "http://tauri.localhost",
        ]
    )

    @computed_field
    @property
    def effective_database_url(self) -> str:
        """Return configured DATABASE_URL or build one from PostgreSQL fields."""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field
    @property
    def effective_redis_url(self) -> str:
        """Return configured REDIS_URL or build one from Redis host/port."""
        return self.REDIS_URL or f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    @computed_field
    @property
    def effective_celery_broker_url(self) -> str:
        """Return Celery broker URL."""
        return self.CELERY_BROKER_URL or self.effective_redis_url

    @computed_field
    @property
    def effective_celery_result_backend(self) -> str:
        """Return Celery result backend URL."""
        return self.CELERY_RESULT_BACKEND or f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/1"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

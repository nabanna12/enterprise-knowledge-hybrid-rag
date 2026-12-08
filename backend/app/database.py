"""SQLAlchemy engine, session management, and non-destructive database initialization."""

from collections.abc import Generator
import logging

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Declarative base for all SQLAlchemy ORM models."""


settings = get_settings()

engine = create_engine(
    settings.effective_database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """Yield a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_health() -> tuple[bool, bool, str | None]:
    """Verify PostgreSQL connectivity and pgvector extension presence.

    Returns (db_ok, pgvector_ok, error_message).
    """
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            ext = conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none()
        return True, ext == "vector", None
    except Exception as exc:  # pragma: no cover - integration failure path
        logger.warning("Database health check failed: %s", exc)
        return False, False, str(exc)


def ensure_pgvector_extension() -> None:
    """Ensure the pgvector extension exists without modifying existing user data."""
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


def initialize_default_records(db: Session) -> None:
    """Idempotently seed default local organization, user, and model config if absent.

    Never drops, resets, or overwrites existing records.
    """
    from app.models.operations import ModelConfig
    from app.models.organization import Organization, User

    org = db.execute(
        select(Organization).where(Organization.slug == "local-workspace")
    ).scalar_one_or_none()
    if org is None:
        org = Organization(name="Local Workspace", slug="local-workspace")
        db.add(org)
        db.flush()

    user = db.execute(
        select(User).where(User.username == "local-user")
    ).scalar_one_or_none()
    if user is None:
        user = User(
            organization_id=org.id,
            username="local-user",
            display_name="Local User",
            email="local@localhost",
            is_active=True,
        )
        db.add(user)
        db.flush()

    active_cfg = db.execute(
        select(ModelConfig).where(ModelConfig.is_active.is_(True))
    ).scalar_one_or_none()
    if active_cfg is None:
        cfg = ModelConfig(
            organization_id=org.id,
            name="Default Local Profile",
            ai_mode=settings.AI_MODE,
            embedding_model=settings.EMBEDDING_MODEL_NAME,
            embedding_dimension=settings.EMBEDDING_DIMENSION,
            reranker_model=settings.RERANKER_MODEL_NAME,
            local_llm_model=settings.OLLAMA_MODEL,
            cloud_llm_model=settings.OPENAI_MODEL,
            cloud_consent_granted=False,
            chunk_size_tokens=settings.CHUNK_SIZE_TOKENS,
            chunk_overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
            is_active=True,
        )
        db.add(cfg)

    db.commit()

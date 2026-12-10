"""Structured logging setup with basic secret redaction."""

import logging
import re
import sys

_SECRET_PATTERN = re.compile(
    r"(Bearer\s+[A-Za-z0-9\-._~+/]+=*|sk-[A-Za-z0-9\-_]{10,}|gsk_[A-Za-z0-9\-_]{10,}|postgresql\+psycopg://[^:]+:[^@]+@)",
    re.IGNORECASE,
)


class SecretRedactionFilter(logging.Filter):
    """Mask bearer tokens, API keys, and DB credentials in log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SECRET_PATTERN.sub("[REDACTED]", record.msg)
        if record.args:
            sanitized = tuple(
                _SECRET_PATTERN.sub("[REDACTED]", arg) if isinstance(arg, str) else arg
                for arg in (record.args if isinstance(record.args, tuple) else (record.args,))
            )
            record.args = sanitized
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure application root and uvicorn loggers consistently."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )
    handler.addFilter(SecretRedactionFilter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(handler)

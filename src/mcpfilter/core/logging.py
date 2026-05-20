import logging
import re
import sys

import structlog
from structlog.types import EventDict, WrappedLogger

SENSITIVE_KEYS = {"api_key", "secret", "password", "token", "key_hash", "authorization", "secret_key"}
SENSITIVE_PATTERNS = [
    re.compile(r"(sk-[a-zA-Z0-9]{20,})"),
    re.compile(r"(Bearer\s+[a-zA-Z0-9\-._~+/]+=*)"),
    re.compile(r"(postgresql\+asyncpg://[^@]+@)"),
    re.compile(r"(redis://[^@]+@)"),
]
REDACTED = "[REDACTED]"


def _redact_sensitive_strings(value: str) -> str:
    for pattern in SENSITIVE_PATTERNS:
        value = pattern.sub(REDACTED, value)
    return value


def _sanitize_value(value):
    if isinstance(value, str):
        return _redact_sensitive_strings(value)
    return value


def sanitize_log_values(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    for key in SENSITIVE_KEYS:
        if key in event_dict:
            event_dict[key] = REDACTED
    for key, value in event_dict.items():
        if isinstance(value, str) and len(value) > 100:
            event_dict[key] = _redact_sensitive_strings(value)
    if "event" in event_dict and isinstance(event_dict["event"], str):
        event_dict["event"] = _redact_sensitive_strings(event_dict["event"])
    return event_dict


def setup_logging(log_level: str = "info", production: bool = False) -> None:
    processors = [
        sanitize_log_values,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if production:
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors[0:0] = [structlog.processors.TimeStamper(fmt="%H:%M:%S")]
        processors.append(structlog.dev.ConsoleRenderer(colors=True))

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, log_level.upper()),
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)

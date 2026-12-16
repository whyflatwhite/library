import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

MASK = "***"
SENSITIVE_KEYS = re.compile(r"pass|token|secret|authorization|cookie|api[_-]?key", re.IGNORECASE)
SENSITIVE_TEXT = re.compile(
    r"(?i)\b(password|passwd|token|access_token|secret|authorization)\b(\"?\s*[:=]\s*\"?)"
    r"(?:Bearer\s+)?[^\s,;\"'}&]+"
)
BEARER_TEXT = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def redact_text(text: str) -> str:
    text = SENSITIVE_TEXT.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    return BEARER_TEXT.sub(f"Bearer {MASK}", text)


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            key: MASK if SENSITIVE_KEYS.search(str(key)) else redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        created = datetime.fromtimestamp(record.created, tz=timezone.utc)
        entry: dict[str, Any] = {
            "time": created.isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": getattr(record, "event", "log"),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
            "message": redact_text(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key in RESERVED or key in entry or key.startswith("_"):
                continue
            entry[key] = MASK if SENSITIVE_KEYS.search(key) else redact_value(value)
        entry["logger"] = record.name
        if record.exc_info:
            entry["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


class StdoutHandler(logging.StreamHandler):
    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout
        super().emit(record)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not getattr(h, "library_json", False)]
    handler = StdoutHandler()
    handler.library_json = True  # type: ignore[attr-defined]
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False

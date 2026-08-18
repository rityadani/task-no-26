from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from pythonjsonlogger import jsonlogger

from app.core.config import settings


class TantraContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.service = settings.meta.service_name
        record.service_version = settings.meta.service_version
        record.instance_id = settings.meta.instance_id
        record.env = settings.meta.env
        if not hasattr(record, "trace_id"):
            record.trace_id = getattr(record, "trace_id", "00000000000000000000000000000000")
        if not hasattr(record, "span_id"):
            record.span_id = getattr(record, "span_id", "0000000000000000")
        if not hasattr(record, "decision_id"):
            record.decision_id = getattr(record, "decision_id", None)
        if not hasattr(record, "request_id"):
            record.request_id = getattr(record, "request_id", None)
        if not hasattr(record, "principal"):
            record.principal = getattr(record, "principal", None)
        if not hasattr(record, "authority_boundary"):
            record.authority_boundary = settings.governance.authority_boundary
        return True


_RESERVED_ATTRS = {
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "thread",
    "threadName",
}


class TantraJsonFormatter(jsonlogger.JsonFormatter):
    def add_fields(self, log_record: Dict[str, Any], record: logging.LogRecord, message_dict: Dict[str, Any]) -> None:
        log_record["timestamp"] = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        log_record["level"] = record.levelname
        log_record["logger"] = record.name
        log_record["message"] = record.getMessage()
        for attr in [
            "service",
            "service_version",
            "instance_id",
            "env",
            "trace_id",
            "span_id",
            "decision_id",
            "request_id",
            "principal",
            "authority_boundary",
        ]:
            val = getattr(record, attr, None)
            if val:
                log_record[attr] = val
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        for k, v in message_dict.items():
            if k not in log_record:
                log_record[k] = v

    def format(self, record: logging.LogRecord) -> str:
        message_dict: Dict[str, Any] = {}
        if isinstance(record.msg, dict):
            message_dict = record.msg
            record.msg = ""
        if record.args and isinstance(record.args, dict):
            for k, v in record.args.items():
                if k not in _RESERVED_ATTRS:
                    message_dict[k] = v
            record.args = ()
        return super().format(record)


def setup_logging() -> logging.Logger:
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.setLevel(getattr(logging, settings.log.level.upper(), logging.INFO))

    formatter: logging.Formatter
    if settings.log.format == "json":
        formatter = TantraJsonFormatter(
            "%(timestamp)s %(level)s %(service)s %(logger)s %(message)s",
            rename_fields={},
        )
    else:
        fmt = (
            "%(asctime)s | %(levelname)-8s | %(service)s | "
            "%(logger)s | trace=%(trace_id)s | decision=%(decision_id)s | %(message)s"
        )
        formatter = logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S")

    ctx = TantraContextFilter()

    stream_handler = logging.StreamHandler(stream=sys.stdout)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(ctx)
    root.addHandler(stream_handler)

    try:
        log_path = Path(settings.log.file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=settings.log.max_bytes,
            backupCount=settings.log.backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(ctx)
        root.addHandler(file_handler)
    except Exception:
        pass

    for noisy in ("httpx", "httpcore", "urllib3", "uvicorn.access", "uvicorn.error"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, root.level))

    return logging.getLogger(settings.meta.service_name)


logger = setup_logging()


def bind_logger(**kwargs: Any) -> logging.LoggerAdapter:
    return logging.LoggerAdapter(logger, extra=kwargs)

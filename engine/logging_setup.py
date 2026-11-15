"""Logging for every process (web, workers, cron). JSON lines on Render (LOG_FORMAT=json, the default there) so the
log stream can be searched by request ID, Program or job; readable text on a laptop."""

from __future__ import annotations

import json
import logging
import os
import sys

_EXTRA = ("request_id", "path", "method", "status", "ms", "user", "program_id", "job_id", "task", "pool")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for k in _EXTRA:
            if hasattr(record, k):
                d[k] = getattr(record, k)
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d, default=str)


def setup(level: str | None = None) -> None:
    root = logging.getLogger()
    if getattr(root, "_studio_configured", False):
        return
    fmt = os.getenv("LOG_FORMAT", "json" if os.getenv("RENDER") else "text").lower()
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.handlers[:] = [h]
    root.setLevel((level or os.getenv("LOG_LEVEL", "INFO")).upper())
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)  # the studio writes its own access line with the request ID
    root._studio_configured = True

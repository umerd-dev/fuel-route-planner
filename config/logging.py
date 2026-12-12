"""Log formats: one JSON object per line (LOG_FORMAT=json) or plain text.

Only a record's message and its ``fields`` extra are written, never other
extras: Django attaches the request object to some records, which is not
JSON and repeats what the request's own log line holds.
"""

import json
import logging
from datetime import UTC, datetime


def fields_of(record: logging.LogRecord) -> dict:
    return getattr(record, "fields", {})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **fields_of(record),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


class PlainFormatter(logging.Formatter):
    """The plain format, with the fields appended as key=value."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        if fields := fields_of(record):
            line += " " + " ".join(f"{key}={value}" for key, value in fields.items())
        return line

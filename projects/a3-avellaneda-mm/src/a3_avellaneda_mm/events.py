"""Structured JSON-lines event log for auditability and replay.

Every order lifecycle event (NEW / FILL / CANCEL / REJECT / HALT) is emitted as
a single JSON object per line.  This is the on-disk audit trail a production
market maker would ship to a SIEM / replay pipeline.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


class JsonlEventLogger:
    """Append-only JSONL event sink.  Never raises on I/O failure."""

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self._fh = None
        if path:
            try:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                self._fh = open(path, "a", encoding="utf-8")
            except OSError as exc:  # pragma: no cover - disk failure path
                logger.warning("Event log disabled (%s)", exc)
                self._fh = None

    def emit(self, event: str, **fields: Any) -> None:
        record = {"event": event}
        record.update(fields)
        line = json.dumps(record, default=str, separators=(",", ":"))
        if self._fh is not None:
            try:
                self._fh.write(line + "\n")
                self._fh.flush()
            except OSError as exc:  # pragma: no cover
                logger.warning("Event log write failed (%s)", exc)
        else:
            logger.debug("EVENT %s", line)

    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            finally:
                self._fh = None
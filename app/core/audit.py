"""
Structured audit logger.

Every significant action is written to audit.log as a JSON line containing:
  ts       — ISO-8601 UTC timestamp
  action   — event type
  ip       — hashed IP (privacy-preserving)
  ...      — action-specific fields (no raw query text, no PII)

The log can be streamed to a SIEM or analyzed offline.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOG_FILE = os.getenv("AUDIT_LOG_FILE", "audit.log")

_logger = logging.getLogger("audit")
_logger.setLevel(logging.INFO)
_logger.propagate = False  # don't echo to uvicorn's console logger

_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
_handler.setFormatter(logging.Formatter("%(message)s"))
_logger.addHandler(_handler)


def log(action: str, **fields: Any) -> None:
    """Write one audit event. Never raises — logging must not crash the app."""
    try:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "action": action,
            **fields,
        }
        _logger.info(json.dumps(entry, default=str))
    except Exception:
        pass  # audit failure must never block user request


def recent(n: int = 200) -> list[dict]:
    """Return the last *n* audit events (for the /admin/audit-log endpoint)."""
    try:
        with open(_LOG_FILE, encoding="utf-8") as fh:
            lines = fh.readlines()
        events = []
        for line in lines[-n:]:
            line = line.strip()
            if line:
                events.append(json.loads(line))
        return events
    except FileNotFoundError:
        return []
    except Exception:
        return []

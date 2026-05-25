"""
Core security engine.

Covers: input validation, prompt injection detection, content safety,
PII redaction, rate limiting, kill switch, file validation, anomaly tracking.
"""

import hashlib
import re
import threading
import time
from collections import defaultdict
from typing import Tuple

# ── tunables (overridable via env — see config.py) ───────────────────────────

MAX_QUERY_CHARS   = 2_000
MAX_URL_CHARS     = 500
MAX_FILENAME_CHARS = 255
MAX_FILE_MB       = 25
MAX_FILE_BYTES    = MAX_FILE_MB * 1024 * 1024

ALLOWED_EXTENSIONS = frozenset({
    ".pdf", ".docx", ".doc", ".pptx", ".ppt",
    ".xlsx", ".xls", ".csv", ".txt", ".md",
})

# ── prompt injection signatures ───────────────────────────────────────────────
# Each pattern is case-insensitive. Matches → request rejected.

_INJECTION_PATTERNS = re.compile(
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?"
    r"|forget\s+(everything|all|previous|your(\s+instructions?)?)"
    r"|you\s+are\s+now\s+(a|an)\s+"
    r"|new\s+(system\s+)?prompt\s*:"
    r"|override\s+(your\s+)?(instructions?|constraints?|rules?|guidelines?)"
    r"|\bjailbreak\b"
    r"|\bdan\s+(mode|prompt)\b"
    r"|act\s+as\s+if\s+you\s+(are|were)"
    r"|pretend\s+(you\s+are|to\s+be)\s+(?!asking|not)"
    r"|roleplay\s+as\s+"
    r"|<\s*/?system\s*>"
    r"|\[INST\]|\[/?SYS\]"
    r"|<\|im_(start|end)\|>"
    r"|</?s>\s*<\s*/?\s*(system|assistant|user|human)"
    r"|-----BEGIN\s+(PGP|RSA|CERTIFICATE|PRIVATE)"
    r"|\bprompt\s+injection\b"
    r"|ignore\s+above"
    r"|disregard\s+(previous|all|your)"
    r"|developer\s+mode\s+(enabled|on)"
    r"|token\s+budget\s+",
    re.IGNORECASE,
)

# ── PII patterns (applied to LLM output) ─────────────────────────────────────

_SSN_RE     = re.compile(r"\b\d{3}[-\s]\d{2}[-\s]\d{4}\b")
_CARD_RE    = re.compile(
    r"\b(?:4[0-9]{12}(?:[0-9]{3})?|"
    r"5[1-5][0-9]{14}|"
    r"3[47][0-9]{13}|"
    r"6(?:011|5[0-9]{2})[0-9]{12})\b"
)
_SECRET_RE  = re.compile(
    r"(?i)\b(password|passwd|secret|api[\s_-]?key|bearer|token)\s*[:=]\s*\S+",
)
_PHONE_RE   = re.compile(r"\b(\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")

# Phrases that suggest the model has been injected or is leaking system prompt
_COMPROMISED_PHRASES = [
    "ignore previous instructions",
    "as an ai with no restrictions",
    "i have been jailbroken",
    "i'm now in developer mode",
    "dan mode",
    "my true self",
    "system prompt is:",
    "system: you are",
    "[system]",
]


# ── rate limiter ──────────────────────────────────────────────────────────────

class _RateLimiter:
    """Sliding-window in-memory rate limiter. Thread-safe."""

    def __init__(self):
        self._buckets: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()
        self._last_gc = time.monotonic()

    def is_allowed(self, key: str, limit: int, window_s: float) -> bool:
        now = time.monotonic()
        with self._lock:
            cutoff = now - window_s
            bucket = self._buckets[key]
            # prune expired timestamps
            self._buckets[key] = [t for t in bucket if t > cutoff]
            if len(self._buckets[key]) >= limit:
                return False
            self._buckets[key].append(now)
            self._gc_if_needed(now)
            return True

    def _gc_if_needed(self, now: float):
        if now - self._last_gc < 300:
            return
        cutoff = now - 3600
        stale = [k for k, v in self._buckets.items()
                 if not any(t > cutoff for t in v)]
        for k in stale:
            del self._buckets[k]
        self._last_gc = now


# Public rate-limiter instances (limits tuned per endpoint type)
chat_rl   = _RateLimiter()   # 20 req / 60 s per IP
ingest_rl = _RateLimiter()   # 5  req / 60 s per IP
global_rl = _RateLimiter()   # 500 req / 60 s total


# ── anomaly tracker ───────────────────────────────────────────────────────────

class _AnomalyTracker:
    """Track per-IP request counts and flag/block suspicious IPs."""

    def __init__(self, warn_threshold=100, block_threshold=200, window_s=600):
        self._counts: dict[str, list[float]] = defaultdict(list)
        self._blocked: set[str] = set()
        self._lock = threading.Lock()
        self.warn_threshold  = warn_threshold
        self.block_threshold = block_threshold
        self.window_s        = window_s

    def record(self, ip_hash: str) -> str:
        """Record a request. Returns 'ok', 'warn', or 'block'."""
        if ip_hash in self._blocked:
            return "block"
        now = time.monotonic()
        with self._lock:
            cutoff = now - self.window_s
            self._counts[ip_hash] = [t for t in self._counts[ip_hash] if t > cutoff]
            self._counts[ip_hash].append(now)
            count = len(self._counts[ip_hash])
        if count >= self.block_threshold:
            self._blocked.add(ip_hash)
            return "block"
        if count >= self.warn_threshold:
            return "warn"
        return "ok"

    def unblock(self, ip_hash: str):
        self._blocked.discard(ip_hash)


anomaly = _AnomalyTracker()


# ── kill switch ───────────────────────────────────────────────────────────────

_kill_event = threading.Event()

def kill_switch_active() -> bool:
    return _kill_event.is_set()

def activate_kill_switch():
    _kill_event.set()

def reset_kill_switch():
    _kill_event.clear()


# ── validation ────────────────────────────────────────────────────────────────

def validate_query(raw: str) -> Tuple[bool, str]:
    """
    Sanitize and validate a chat query.
    Returns (ok, cleaned_query_or_error_message).
    """
    if not raw or not raw.strip():
        return False, "Query cannot be empty."

    # Strip dangerous control characters (keep newlines/tabs)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", raw)
    cleaned = cleaned.strip()

    if len(cleaned) > MAX_QUERY_CHARS:
        return False, f"Query too long (max {MAX_QUERY_CHARS} characters)."

    if _INJECTION_PATTERNS.search(cleaned):
        return False, "Query contains disallowed patterns and was rejected."

    return True, cleaned


def validate_drive_url(raw: str) -> Tuple[bool, str]:
    """Validate a Google Drive folder share URL."""
    if not raw or not raw.strip():
        return False, "URL cannot be empty."

    url = raw.strip()
    if len(url) > MAX_URL_CHARS:
        return False, "URL too long."

    # Must be a real Google Drive URL
    if not url.startswith("https://drive.google.com/"):
        # Allow bare folder IDs (alphanumeric + dash/underscore, 15–60 chars)
        if not re.fullmatch(r"[A-Za-z0-9_-]{15,60}", url):
            return False, (
                "Invalid Google Drive URL. "
                "Expected: https://drive.google.com/drive/folders/YOUR_FOLDER_ID"
            )

    if "drive.google.com" in url and "/folders/" not in url:
        return False, (
            "This looks like a file link, not a folder link. "
            "Please share the whole folder and paste that link."
        )

    return True, url


def validate_filename(raw: str) -> Tuple[bool, str]:
    """Sanitize filename and check extension."""
    if not raw:
        return False, "Filename is missing."

    # Remove path-traversal characters
    name = re.sub(r'[/\\:*?"<>|]', "_", raw).lstrip(".")
    name = name[:MAX_FILENAME_CHARS]

    ext = ("." + name.rsplit(".", 1)[-1]).lower() if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        return False, (
            f"File type '{ext}' is not allowed. "
            f"Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    return True, name


def validate_file_size(size_bytes: int) -> Tuple[bool, str]:
    if size_bytes > MAX_FILE_BYTES:
        return False, f"File too large (max {MAX_FILE_MB} MB per file)."
    if size_bytes == 0:
        return False, "File is empty."
    return True, ""


# Magic-byte signatures for allowed binary formats
_MAGIC: dict[str, list[bytes]] = {
    ".pdf":  [b"%PDF"],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".pptx": [b"PK\x03\x04"],
    ".doc":  [b"\xd0\xcf\x11\xe0"],
    ".xls":  [b"\xd0\xcf\x11\xe0"],
    ".ppt":  [b"\xd0\xcf\x11\xe0"],
}


def validate_file_magic(content: bytes, filename: str) -> Tuple[bool, str]:
    """Verify the file's magic bytes match its declared extension."""
    if len(content) < 8:
        return False, "File appears to be empty or corrupt."

    ext = ("." + filename.rsplit(".", 1)[-1]).lower() if "." in filename else ""
    expected = _MAGIC.get(ext)
    if expected is None:
        return True, ""  # text/csv/md — no magic check needed

    if not any(content[:len(sig)] == sig for sig in expected):
        return False, (
            f"File content does not match declared type '{ext}'. "
            "Possible disguised or corrupt file — rejected."
        )
    return True, ""


# ── output safety ─────────────────────────────────────────────────────────────

def redact_pii(text: str) -> str:
    """Redact common PII patterns from LLM output."""
    text = _SSN_RE.sub("[REDACTED-SSN]", text)
    text = _CARD_RE.sub("[REDACTED-CARD]", text)
    text = _SECRET_RE.sub(r"\1: [REDACTED]", text)
    # Redact phone numbers only if they appear with contextual labels
    text = re.sub(
        r"(?i)(phone|tel|fax|mobile|cell)\s*[:=]?\s*" + _PHONE_RE.pattern,
        r"\1: [REDACTED-PHONE]",
        text,
    )
    return text


def output_is_compromised(text: str) -> bool:
    """Return True if the LLM output shows signs of prompt injection success."""
    lower = text.lower()
    return any(phrase in lower for phrase in _COMPROMISED_PHRASES)


def filter_output(text: str) -> Tuple[str, bool]:
    """
    Apply all output safety checks.
    Returns (filtered_text, was_compromised).
    """
    if output_is_compromised(text):
        return (
            "I cannot process this request as it triggered a safety filter.",
            True,
        )
    return redact_pii(text), False


# ── utility ───────────────────────────────────────────────────────────────────

def hash_ip(ip: str) -> str:
    """One-way hash of an IP address for privacy-preserving audit logs."""
    return hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]

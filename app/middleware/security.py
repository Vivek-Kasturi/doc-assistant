"""
Security logic applied to every request via @app.middleware("http") in main.py.

Order:
  1.  Kill-switch check        → 503 if activated
  2.  Global DoS rate limit    → 429 if > 500 req/min across all IPs
  3.  Per-IP anomaly detection → 429 / warn if IP looks abusive
  4.  Per-endpoint rate limits → 429 (chat: 20/min, ingest: 5/min)
  5.  Forward request
  6.  Security response headers
  7.  Server fingerprint removal
  8.  Audit log of every request (hashed IP, no sensitive content)

Using @app.middleware("http") (not BaseHTTPMiddleware) to avoid the known
Starlette response-body consumption bug with streaming responses.
"""

import time
import json
from starlette.requests import Request
from starlette.responses import Response
from fastapi.responses import JSONResponse

from app.core.security import (
    chat_rl, ingest_rl, global_rl,
    anomaly, kill_switch_active, hash_ip,
)
from app.core import audit

# HTTP security headers applied to every response
_SEC_HEADERS = {
    "X-Content-Type-Options":  "nosniff",
    "X-Frame-Options":          "DENY",
    "X-XSS-Protection":         "1; mode=block",
    "Referrer-Policy":           "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    ),
    "Permissions-Policy":       "geolocation=(), microphone=(), camera=()",
    "Cache-Control":            "no-store",
}

# Paths that bypass the kill switch (admin only)
_ADMIN_PATHS = {"/admin/kill-switch/reset", "/health"}


def _429(msg: str) -> JSONResponse:
    r = JSONResponse({"error": msg}, status_code=429)
    r.headers["Retry-After"] = "60"
    return r


async def security_middleware(request: Request, call_next) -> Response:
    t0      = time.perf_counter()
    ip      = (request.client.host if request.client else "unknown")
    ip_hash = hash_ip(ip)
    path    = request.url.path
    method  = request.method

    # ── 1. Kill switch ─────────────────────────────────────────────────
    if kill_switch_active() and path not in _ADMIN_PATHS:
        audit.log("blocked_kill_switch", ip=ip_hash, path=path)
        return JSONResponse(
            {"error": "Service temporarily unavailable. Contact your administrator."},
            status_code=503,
        )

    # ── 2. Global DoS rate limit ────────────────────────────────────────
    if not global_rl.is_allowed("__global__", limit=500, window_s=60):
        audit.log("rate_limit_global", ip=ip_hash, path=path)
        return _429("Server is receiving too many requests. Try again shortly.")

    # ── 3. Anomaly detection ────────────────────────────────────────────
    status = anomaly.record(ip_hash)
    if status == "block":
        audit.log("anomaly_blocked", ip=ip_hash, path=path)
        return _429("Your IP has been temporarily blocked due to unusual activity.")
    if status == "warn":
        audit.log("anomaly_warn", ip=ip_hash, path=path)

    # ── 4. Per-endpoint rate limits ─────────────────────────────────────
    if path.startswith("/api/chat"):
        if not chat_rl.is_allowed(ip_hash, limit=20, window_s=60):
            audit.log("rate_limit_chat", ip=ip_hash)
            return _429("Chat rate limit: max 20 messages per minute.")

    elif path.startswith("/api/ingest"):
        if not ingest_rl.is_allowed(ip_hash, limit=5, window_s=60):
            audit.log("rate_limit_ingest", ip=ip_hash)
            return _429("Ingest rate limit: max 5 requests per minute.")

    # ── 5. Process request ──────────────────────────────────────────────
    response = await call_next(request)

    # ── 6. Security headers ─────────────────────────────────────────────
    for k, v in _SEC_HEADERS.items():
        response.headers[k] = v

    # ── 7. Remove server fingerprinting ────────────────────────────────
    for h in ("server", "x-powered-by"):
        if h in response.headers:
            del response.headers[h]

    # ── 8. Audit log ────────────────────────────────────────────────────
    ms = round((time.perf_counter() - t0) * 1000)
    audit.log(
        "request",
        method=method,
        path=path,
        status=response.status_code,
        ms=ms,
        ip=ip_hash,
    )

    return response

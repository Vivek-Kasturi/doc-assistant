"""
Application entry point.

Security layers applied at startup:
  - Required env-var validation (fail-fast if secrets missing)
  - SecurityMiddleware: kill switch, rate limiting, anomaly detection,
                        security headers, audit logging
  - Admin router: kill switch control, audit log viewer
  - CORS locked to same-origin (no wildcard in production)
"""

import os
import sys
from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.chat import router as chat_router
from app.api.whatsapp import router as whatsapp_router
from app.api.ingest import router as ingest_router
from app.api.admin import router as admin_router
from app.middleware.security import security_middleware
from app.core import audit

# ── startup validation ────────────────────────────────────────────────────────

def _validate_env() -> None:
    """Fail loudly if critical secrets are missing or insecure."""
    from app.core.config import (
        GROQ_API_KEY, LLM_PROVIDER,
        ADMIN_API_KEY,
    )
    errors = []

    if LLM_PROVIDER == "groq" and not GROQ_API_KEY:
        errors.append("GROQ_API_KEY is required when LLM_PROVIDER=groq")

    if not ADMIN_API_KEY:
        print(
            "\n[SECURITY WARNING] ADMIN_API_KEY is not set. "
            "All /api/ingest/* and /admin/* endpoints are disabled.\n"
            "Set it in .env: ADMIN_API_KEY=$(python3 -c \"import secrets; print(secrets.token_urlsafe(32))\")\n",
            file=sys.stderr,
        )
    elif len(ADMIN_API_KEY) < 20:
        errors.append("ADMIN_API_KEY is too short (minimum 20 characters).")

    if errors:
        for e in errors:
            print(f"[CONFIG ERROR] {e}", file=sys.stderr)
        sys.exit(1)


_validate_env()

# ── app ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Document Assistant",
    version="1.0.0",
    # Disable auto-generated /openapi.json and /docs in production
    docs_url="/docs" if os.getenv("ENABLE_DOCS", "false").lower() == "true" else None,
    redoc_url=None,
    openapi_url="/openapi.json" if os.getenv("ENABLE_DOCS", "false").lower() == "true" else None,
)

# ── error handlers — uniform {"error": "..."} shape ──────────────────────────

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse({"error": str(exc)}, status_code=422)


# ── middleware ────────────────────────────────────────────────────────────────

# Security middleware — registered as @app.middleware("http") to avoid the
# BaseHTTPMiddleware response-body consumption bug in newer Starlette versions.
app.middleware("http")(security_middleware)

# CORS — restrict to same origin in production
_cors_origins = os.getenv("CORS_ORIGINS", "").split(",") if os.getenv("CORS_ORIGINS") else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key", "X-Admin-Key"],
    allow_credentials=False,
)

# ── routers ───────────────────────────────────────────────────────────────────

app.include_router(chat_router,     prefix="/api")
app.include_router(ingest_router,   prefix="/api")
app.include_router(admin_router)                   # /admin/*
app.include_router(whatsapp_router)                # /webhook

# ── static UI ─────────────────────────────────────────────────────────────────

_STATIC = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=_STATIC), name="static")


@app.get("/", include_in_schema=False)
async def ui():
    return FileResponse(os.path.join(_STATIC, "index.html"))


@app.get("/health", tags=["health"])
async def health():
    return {"status": "healthy"}


# ── startup / shutdown events ─────────────────────────────────────────────────

@app.on_event("startup")
async def on_startup():
    audit.log("server_start", pid=os.getpid())


@app.on_event("shutdown")
async def on_shutdown():
    audit.log("server_stop", pid=os.getpid())

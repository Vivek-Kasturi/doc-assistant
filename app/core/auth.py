"""
Authentication dependencies for FastAPI endpoints.

Admin key  — required for /api/ingest/* and /admin/*
Chat key   — optional; if CHAT_API_KEY is set in env, chat endpoint requires it
             (leave CHAT_API_KEY empty to allow open chat access)

Keys are passed via HTTP header:
  X-Admin-Key: <your_admin_key>
  X-API-Key:   <your_chat_key>
"""

import secrets
from fastapi import Header, HTTPException, status

from app.core import audit


def _get_admin_key() -> str:
    from app.core.config import ADMIN_API_KEY
    return ADMIN_API_KEY


def _get_chat_key() -> str:
    from app.core.config import CHAT_API_KEY
    return CHAT_API_KEY


def require_admin(x_admin_key: str = Header(default="", alias="X-Admin-Key")) -> None:
    """Dependency: raises 403 if the admin key is wrong or not configured."""
    expected = _get_admin_key()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin key not configured on this server.",
        )
    # Use constant-time comparison to prevent timing attacks
    if not secrets.compare_digest(x_admin_key, expected):
        audit.log("auth_failure", endpoint="admin")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin key.",
        )


def require_chat_auth(x_api_key: str = Header(default="", alias="X-API-Key")) -> None:
    """
    Dependency: if CHAT_API_KEY is set, require it.
    If CHAT_API_KEY is empty, access is open (suitable for internal/trusted deployments).
    """
    expected = _get_chat_key()
    if not expected:
        return  # open access
    if not secrets.compare_digest(x_api_key, expected):
        audit.log("auth_failure", endpoint="chat")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API key.",
        )

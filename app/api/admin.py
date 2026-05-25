"""
/admin/*  — administrative endpoints (require X-Admin-Key header).

Kill switch      POST /admin/kill-switch/activate   → halt all user traffic
                 POST /admin/kill-switch/reset       → restore service

Audit log        GET  /admin/audit-log?n=200         → last N events

Anomaly unblock  POST /admin/unblock?ip_hash=...     → lift IP block

Status           GET  /admin/status                  → service health summary
"""

from fastapi import APIRouter, Depends, Query

from app.core.auth import require_admin
from app.core.security import (
    activate_kill_switch, reset_kill_switch, kill_switch_active, anomaly
)
from app.core import audit

router = APIRouter(prefix="/admin", tags=["admin"])
_dep   = [Depends(require_admin)]


# ── kill switch ───────────────────────────────────────────────────────────────

@router.post("/kill-switch/activate", dependencies=_dep)
async def kill_activate():
    activate_kill_switch()
    audit.log("kill_switch_on")
    return {"status": "kill_switch_active", "message": "All user requests now return 503."}


@router.post("/kill-switch/reset", dependencies=_dep)
async def kill_reset():
    reset_kill_switch()
    audit.log("kill_switch_off")
    return {"status": "operational", "message": "Service restored."}


# ── anomaly management ────────────────────────────────────────────────────────

@router.post("/unblock", dependencies=_dep)
async def unblock(ip_hash: str = Query(..., description="16-char hashed IP to unblock")):
    anomaly.unblock(ip_hash)
    audit.log("ip_unblocked", ip_hash=ip_hash)
    return {"unblocked": ip_hash}


# ── audit log viewer ──────────────────────────────────────────────────────────

@router.get("/audit-log", dependencies=_dep)
async def get_audit_log(n: int = Query(default=200, le=1000)):
    return {"count": n, "events": audit.recent(n)}


# ── status ────────────────────────────────────────────────────────────────────

@router.get("/status", dependencies=_dep)
async def status():
    from app.core.config import LLM_PROVIDER, GROQ_MODEL, EMBED_PROVIDER, HF_EMBED_MODEL
    return {
        "kill_switch": kill_switch_active(),
        "service":     "halted" if kill_switch_active() else "operational",
        "llm_provider": LLM_PROVIDER,
        "llm_model":    GROQ_MODEL if LLM_PROVIDER == "groq" else "ollama",
        "embed":        f"{EMBED_PROVIDER}/{HF_EMBED_MODEL}",
    }

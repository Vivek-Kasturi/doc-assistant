"""
/api/ingest/*  — document ingestion endpoints.

ALL ingest endpoints require X-Admin-Key header.
Protects against unauthorised knowledge-base modification.

Security applied per upload:
  - Admin key authentication
  - Drive URL validation (whitelist google.com only)
  - Filename sanitization (path traversal blocked)
  - File size limit (25 MB default)
  - Magic-byte verification (extension vs content match)
  - Max 3 files per upload request
  - Rate limiting (handled by SecurityMiddleware — 5 req/min per IP)
"""

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel
from typing import List, Optional

from app.core.auth import require_admin
from app.core.security import (
    validate_drive_url, validate_filename,
    validate_file_size, validate_file_magic,
)
from app.core import audit
from app.rag.ingest import ingest_directory, ingest_bytes
from app.core.config import DATA_DIR

router = APIRouter(prefix="/ingest", tags=["ingest"])
_auth  = [Depends(require_admin)]


# ── local directory ───────────────────────────────────────────────────────────

@router.post("/local", dependencies=_auth)
async def ingest_local(directory: Optional[str] = None):
    """Ingest all files from the data/ folder (admin only)."""
    result = ingest_directory(directory or DATA_DIR)
    audit.log("ingest_local", files=result["files"], chunks=result["chunks"])
    return result


# ── public Google Drive (shareable link) ──────────────────────────────────────

class DriveLinkRequest(BaseModel):
    url: str


@router.post("/drive-link", dependencies=_auth)
async def ingest_drive_link(req: DriveLinkRequest):
    """
    Ingest from a publicly shared Google Drive folder.
    Folder must be set to 'Anyone with the link can view'.
    """
    ok, result = validate_drive_url(req.url)
    if not ok:
        raise HTTPException(status_code=400, detail=result)

    try:
        from app.rag.drive_public import ingest_public_drive
        data = ingest_public_drive(result)   # result is the cleaned URL
        audit.log("ingest_drive_link", files=data.get("files"), chunks=data.get("chunks"))
        return data
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ── private Google Drive (OAuth) ──────────────────────────────────────────────

@router.post("/drive", dependencies=_auth)
async def ingest_drive(folder_id: Optional[str] = None):
    """Ingest from a private Google Drive folder (requires credentials.json)."""
    try:
        from app.utils.drive import ingest_from_drive
        result = ingest_from_drive(folder_id)
        audit.log("ingest_drive_oauth", files=result.get("files"), chunks=result.get("chunks"))
        return result
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ── direct file upload ────────────────────────────────────────────────────────

@router.post("/upload", dependencies=_auth)
async def ingest_upload(files: List[UploadFile] = File(...)):
    """Upload and immediately ingest up to 3 files (admin only)."""
    if len(files) > 3:
        raise HTTPException(status_code=400, detail="Maximum 3 files per upload.")

    results = []
    total_chunks = 0

    for f in files:
        content = await f.read()
        filename = f.filename or "upload"

        # ── security checks ──────────────────────────────────────────
        ok, fname = validate_filename(filename)
        if not ok:
            results.append({"filename": filename, "status": "error", "detail": fname})
            continue

        ok, msg = validate_file_size(len(content))
        if not ok:
            results.append({"filename": fname, "status": "error", "detail": msg})
            continue

        ok, msg = validate_file_magic(content, fname)
        if not ok:
            audit.log("file_rejected_magic", filename=fname, reason=msg)
            results.append({"filename": fname, "status": "error", "detail": msg})
            continue

        try:
            chunks = ingest_bytes(content, fname)
            total_chunks += chunks
            results.append({"filename": fname, "chunks": chunks, "status": "ok"})
            audit.log("file_ingested", filename=fname, chunks=chunks, bytes=len(content))
        except Exception as exc:
            results.append({"filename": fname, "status": "error", "detail": str(exc)})

    return {
        "status": "ok",
        "files":  len([r for r in results if r["status"] == "ok"]),
        "total_chunks": total_chunks,
        "results": results,
    }

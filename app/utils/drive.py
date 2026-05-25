"""
Google Drive integration.

Authentication: OAuth 2.0 with token caching (token.json).
First run opens a browser for consent; subsequent runs reuse the saved token.

To get credentials.json:
  1. Go to console.cloud.google.com → APIs & Services → Credentials
  2. Create an OAuth 2.0 Client ID (Desktop app)
  3. Download the JSON and save it as credentials.json in the project root
  4. Enable the Google Drive API in the same project
"""

import io
import os
from typing import Optional

from app.core.config import (
    GOOGLE_CREDENTIALS_FILE,
    GOOGLE_TOKEN_FILE,
    GOOGLE_DRIVE_FOLDER_ID,
)
from app.rag.ingest import ingest_bytes

_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

# Maps Google Workspace MIME types → export format
_EXPORT = {
    "application/vnd.google-apps.document":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.google-apps.spreadsheet":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.google-apps.presentation":
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# Extension to append when exporting Google Workspace files
_EXT = {
    "application/vnd.google-apps.document": ".docx",
    "application/vnd.google-apps.spreadsheet": ".xlsx",
    "application/vnd.google-apps.presentation": ".pptx",
}


def _get_service():
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = None
    if os.path.exists(GOOGLE_TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(GOOGLE_TOKEN_FILE, _SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(GOOGLE_CREDENTIALS_FILE):
                raise RuntimeError(
                    f"Google credentials not found at '{GOOGLE_CREDENTIALS_FILE}'. "
                    "Download it from Google Cloud Console (OAuth 2.0 Desktop app)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(GOOGLE_CREDENTIALS_FILE, _SCOPES)
            creds = flow.run_local_server(port=0)
        with open(GOOGLE_TOKEN_FILE, "w") as fh:
            fh.write(creds.to_json())

    return build("drive", "v3", credentials=creds)


def _list_files(service, folder_id: Optional[str]) -> list:
    query = f"'{folder_id}' in parents and trashed=false" if folder_id else "trashed=false"
    files, page_token = [], None
    while True:
        resp = service.files().list(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType)",
            pageToken=page_token,
        ).execute()
        files.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return files


def _download(service, file_id: str, mime_type: str) -> bytes:
    from googleapiclient.http import MediaIoBaseDownload

    if mime_type in _EXPORT:
        req = service.files().export_media(fileId=file_id, mimeType=_EXPORT[mime_type])
    else:
        req = service.files().get_media(fileId=file_id)

    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = dl.next_chunk()
    return buf.getvalue()


def ingest_from_drive(folder_id: Optional[str] = None) -> dict:
    """Download and ingest all supported files from a Google Drive folder."""
    service = _get_service()
    folder_id = folder_id or GOOGLE_DRIVE_FOLDER_ID or None

    files = _list_files(service, folder_id)
    processed, errors, total_chunks = [], [], 0

    for f in files:
        name, fid, mime = f["name"], f["id"], f["mimeType"]

        # Skip unsupported Google Workspace types (Forms, Sites, etc.)
        if mime.startswith("application/vnd.google-apps.") and mime not in _EXPORT:
            continue

        filename = name + _EXT.get(mime, "") if mime in _EXT else name

        try:
            content = _download(service, fid, mime)
            chunks = ingest_bytes(content, filename)
            total_chunks += chunks
            processed.append(filename)
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    return {
        "status": "ok",
        "files": len(processed),
        "chunks": total_chunks,
        "processed": processed,
        "errors": errors,
    }

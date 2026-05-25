"""
Download files from a *publicly shared* Google Drive folder using gdown.

The folder must be set to "Anyone with the link can view" in Google Drive.
No OAuth or credentials.json needed for public folders.
"""

import re
import shutil
import tempfile
from typing import Optional

from app.rag.ingest import ingest_directory


def _extract_folder_id(url: str) -> str:
    """Pull the folder ID out of a Google Drive share URL."""
    # https://drive.google.com/drive/folders/FOLDER_ID?usp=sharing
    m = re.search(r'/folders/([a-zA-Z0-9_-]+)', url)
    if m:
        return m.group(1)
    # Maybe they pasted just the ID
    if re.match(r'^[a-zA-Z0-9_-]{15,}$', url.strip()):
        return url.strip()
    raise ValueError(
        "Could not find a Google Drive folder ID in that link.\n"
        "Expected: https://drive.google.com/drive/folders/YOUR_FOLDER_ID"
    )


def ingest_public_drive(url: str) -> dict:
    """
    Download every file in a public Drive folder and ingest into ChromaDB.

    Raises:
        ValueError  — bad URL
        RuntimeError — folder is private or download failed
    """
    try:
        import gdown
    except ImportError:
        raise RuntimeError("gdown not installed. Run: pip install gdown")

    folder_id = _extract_folder_id(url)
    tmpdir = tempfile.mkdtemp(prefix="rag_drive_")

    try:
        paths = gdown.download_folder(
            id=folder_id,
            output=tmpdir,
            quiet=True,
            use_cookies=False,
        )

        if paths is None:
            raise RuntimeError(
                "Download returned nothing. "
                "Make sure the folder is shared as 'Anyone with the link can view'."
            )

        result = ingest_directory(tmpdir)
        result["folder_id"] = folder_id
        return result

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Drive download failed: {exc}") from exc
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

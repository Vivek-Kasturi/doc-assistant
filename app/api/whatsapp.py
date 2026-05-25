"""
WhatsApp Cloud API webhook.

GET  /webhook  — Meta verification handshake
POST /webhook  — Incoming messages (text + document)

Environment vars needed:
  WHATSAPP_TOKEN            Bearer token (from Meta dashboard)
  WHATSAPP_PHONE_NUMBER_ID  Your WhatsApp Business phone number ID
  WHATSAPP_VERIFY_TOKEN     Any secret string you choose; paste it in Meta too
"""

import requests
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import PlainTextResponse

from app.core.config import (
    WHATSAPP_TOKEN,
    WHATSAPP_PHONE_NUMBER_ID,
    WHATSAPP_VERIFY_TOKEN,
)
from app.api.chat import handle_chat

router = APIRouter(tags=["whatsapp"])

_GRAPH = "https://graph.facebook.com/v19.0"


# ── verification ──────────────────────────────────────────────────────────────

@router.get("/webhook")
async def verify(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification failed")


# ── incoming messages ─────────────────────────────────────────────────────────

@router.post("/webhook")
async def receive(request: Request):
    body = await request.json()

    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                sender = msg.get("from", "")
                mtype = msg.get("type", "")

                if mtype == "text":
                    query = msg["text"]["body"]
                    response = await handle_chat(query)
                    _send(sender, response.answer, response.sources, response.search_used)

                elif mtype == "document":
                    media_id = msg.get("document", {}).get("id", "")
                    filename = msg.get("document", {}).get("filename", "document")
                    _ingest_whatsapp_media(sender, media_id, filename)

                elif mtype == "image":
                    media_id = msg.get("image", {}).get("id", "")
                    _ingest_whatsapp_media(sender, media_id, "image.jpg")

    return {"status": "ok"}


# ── helpers ───────────────────────────────────────────────────────────────────

def _send(to: str, text: str, sources: list = None, search_used: bool = False) -> None:
    """Send a WhatsApp text message. Silently skips if credentials are missing."""
    if not WHATSAPP_TOKEN or not WHATSAPP_PHONE_NUMBER_ID:
        print(f"[WARN] WhatsApp not configured — would send to {to}: {text[:80]}")
        return

    body = text
    if sources and sources != ["web_search"]:
        body += f"\n\n📚 Sources: {', '.join(sources)}"
    elif search_used:
        body += "\n\n🌐 (answered via web search)"

    # WhatsApp max message length is 4096 chars
    body = body[:4090]

    try:
        resp = requests.post(
            f"{_GRAPH}/{WHATSAPP_PHONE_NUMBER_ID}/messages",
            headers={
                "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                "Content-Type": "application/json",
            },
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"body": body},
            },
            timeout=10,
        )
        if not resp.ok:
            print(f"[ERROR] WhatsApp send failed: {resp.text}")
    except Exception as exc:
        print(f"[ERROR] WhatsApp send exception: {exc}")


def _ingest_whatsapp_media(sender: str, media_id: str, filename: str) -> None:
    """Download a WhatsApp media file and ingest it into ChromaDB."""
    if not WHATSAPP_TOKEN:
        return
    try:
        # 1. Resolve media URL
        url_resp = requests.get(
            f"{_GRAPH}/{media_id}",
            headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"},
            timeout=10,
        )
        media_url = url_resp.json().get("url", "")
        if not media_url:
            return

        # 2. Download
        content_resp = requests.get(
            media_url,
            headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"},
            timeout=30,
        )
        content = content_resp.content

        # 3. Ingest
        from app.rag.ingest import ingest_bytes

        chunks = ingest_bytes(content, filename)
        _send(sender, f"✅ File '{filename}' ingested — {chunks} chunks added to knowledge base.")
    except Exception as exc:
        print(f"[ERROR] media ingest failed: {exc}")
        _send(sender, f"❌ Could not process '{filename}': {exc}")

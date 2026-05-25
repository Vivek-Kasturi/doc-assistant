# WhatsApp RAG Agent

A fully local, **100 % free** intelligent agent that:

- Connects to **WhatsApp** via the Cloud API
- Reads **any file type** from local disk or **Google Drive** (PDF, DOCX, PPTX, XLSX, images, CSV, plain text)
- Answers questions using **Ollama** (local LLM — `qwen2.5:3b`)
- Falls back to **DuckDuckGo** internet search when the knowledge base has no answer
- Stores vectors in **ChromaDB** (local, persistent)
- Uses **nomic-embed-text** (local embeddings via Ollama)

---

## Architecture

```
WhatsApp user
    │
    ▼
POST /webhook  ──► app/api/whatsapp.py
                        │
                        ▼
                  app/api/chat.py  ──► ChromaDB (similarity search)
                        │                    │
                        │              score ≥ threshold?
                        │               Yes → use context
                        │               No  → DuckDuckGo fallback
                        │
                        ▼
                  Ollama qwen2.5:3b
                        │
                        ▼
                  Answer + sources → WhatsApp reply
```

### Ingest flow

```
Local files / Google Drive
        │
        ▼
app/rag/ingest.py
  ├── PDF      → pypdf
  ├── DOCX     → python-docx
  ├── PPTX     → python-pptx
  ├── XLSX/CSV → openpyxl / csv
  ├── Images   → pytesseract OCR
  └── Other    → unstructured fallback
        │
        ▼
RecursiveCharacterTextSplitter (1000 / 200)
        │
        ▼
OllamaEmbeddings (nomic-embed-text)
        │
        ▼
ChromaDB  (chroma_db/)
```

---

## Project structure

```
whatsapp-rag-agent/
├── app/
│   ├── __init__.py
│   ├── main.py                 ← FastAPI app, route registration
│   ├── core/
│   │   └── config.py           ← all settings (env vars)
│   ├── rag/
│   │   ├── ingest.py           ← multi-format loader + ChromaDB writer
│   │   ├── retrieval.py        ← ChromaDB search
│   │   └── search.py           ← DuckDuckGo fallback
│   ├── api/
│   │   ├── chat.py             ← /api/chat endpoint
│   │   ├── whatsapp.py         ← /webhook endpoint
│   │   └── ingest.py           ← /api/ingest/* endpoints
│   └── utils/
│       └── drive.py            ← Google Drive OAuth + download
├── data/                       ← drop files here for local ingestion
├── chroma_db/                  ← auto-created vector store
├── ingest_cli.py               ← CLI ingest runner
├── .env.example                ← copy → .env and fill values
└── requirements.txt
```

---

## Quickstart

### 1 — Prerequisites

```bash
# macOS — install Tesseract for OCR
brew install tesseract

# Pull Ollama models (already done)
ollama pull qwen2.5:3b
ollama pull nomic-embed-text
```

### 2 — Configure

```bash
cp .env.example .env
# Edit .env — Ollama defaults work out-of-the-box for local use.
# Fill WhatsApp + Google Drive keys only when you need those features.
```

### 3 — Start the server

```bash
source venv/bin/activate
uvicorn app.main:app --reload
# → http://localhost:8000
# → http://localhost:8000/docs  (interactive API docs)
```

### 4 — Ingest documents

**Option A — drop files and call the API**
```bash
cp my_report.pdf data/
curl -X POST http://localhost:8000/api/ingest/local
```

**Option B — CLI**
```bash
python ingest_cli.py --local
python ingest_cli.py --local --dir /path/to/folder
```

**Option C — upload via API**
```bash
curl -X POST http://localhost:8000/api/ingest/upload \
  -F "file=@report.pdf"
```

**Option D — Google Drive**
```bash
# Place credentials.json in project root first (see Google Drive section below)
python ingest_cli.py --drive --folder-id YOUR_FOLDER_ID
# or via API:
curl -X POST "http://localhost:8000/api/ingest/drive?folder_id=YOUR_FOLDER_ID"
```

### 5 — Ask questions

```bash
# GET
curl "http://localhost:8000/api/chat?q=What+is+the+refund+policy"

# POST
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "Summarise Q3 results", "use_web_search": false}'
```

Response format:
```json
{
  "answer": "According to the Q3 report...",
  "sources": ["q3_report.pdf"],
  "search_used": false,
  "query": "Summarise Q3 results"
}
```

---

## WhatsApp Cloud API setup

1. Go to [developers.facebook.com](https://developers.facebook.com) → Create App → Business
2. Add **WhatsApp** product
3. Under **API Setup** copy:
   - `WHATSAPP_TOKEN` (temporary or permanent token)
   - `WHATSAPP_PHONE_NUMBER_ID`
4. Set `WHATSAPP_VERIFY_TOKEN` to any secret string in `.env`
5. Expose your server publicly:
   ```bash
   # Free option: ngrok
   brew install ngrok
   ngrok http 8000
   ```
6. In Meta dashboard → **Webhook** → paste:
   - URL: `https://YOUR_NGROK_URL/webhook`
   - Verify token: same string as `WHATSAPP_VERIFY_TOKEN`
7. Subscribe to `messages` field

Now WhatsApp messages → your server → Ollama → reply.

---

## Google Drive setup

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a project → Enable **Google Drive API**
3. Credentials → **OAuth 2.0 Client ID** → Desktop app → Download JSON
4. Save as `credentials.json` in the project root
5. First run will open a browser for consent; token is cached in `token.json`

```bash
python ingest_cli.py --drive --folder-id YOUR_FOLDER_ID
```

Supported file types from Drive: Docs (→ .docx), Sheets (→ .xlsx), Slides (→ .pptx), PDF, images, CSV, plain text.

---

## Key environment variables

| Variable | Default | Description |
|---|---|---|
| `LLM_MODEL` | `qwen2.5:3b` | Ollama model for generation |
| `EMBED_MODEL` | `nomic-embed-text` | Ollama model for embeddings |
| `SIMILARITY_THRESHOLD` | `0.3` | Min score (0–1) to use a retrieved chunk |
| `TOP_K` | `5` | Chunks to retrieve per query |
| `SEARCH_FALLBACK` | `true` | Enable DuckDuckGo when KB misses |
| `WHATSAPP_VERIFY_TOKEN` | `my_verify_token_123` | Must match Meta webhook config |

---

## Deploy to cloud (free options)

### Render (free tier)
```bash
# Add a render.yaml (see Render docs)
# Set env vars in Render dashboard
# Note: free tier sleeps after 15 min inactivity
```

### Railway
```bash
railway init
railway up
# Set env vars via Railway dashboard
```

### EC2 / any VPS
```bash
# Install Ollama on the server
curl -fsSL https://ollama.ai/install.sh | sh
ollama pull qwen2.5:3b && ollama pull nomic-embed-text

# Clone repo, set up venv, configure .env
uvicorn app.main:app --host 0.0.0.0 --port 8000
# Use nginx as reverse proxy + certbot for HTTPS (required by WhatsApp)
```

---

## Free alternatives used (zero paid APIs)

| Need | Free solution used |
|---|---|
| LLM | Ollama (`qwen2.5:3b`) — runs locally |
| Embeddings | Ollama (`nomic-embed-text`) — runs locally |
| Vector store | ChromaDB — local file-based |
| Internet search | DuckDuckGo Search — no API key |
| OCR | Tesseract — open source |
| Document parsing | pypdf, python-docx, python-pptx, openpyxl — all OSS |

import os
from dotenv import load_dotenv

load_dotenv()

# ── LLM provider ──────────────────────────────────────────────────────────────
# Set LLM_PROVIDER=groq and supply GROQ_API_KEY to use the free Groq cloud API.
# Falls back to Ollama if no Groq key is set.
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL: str   = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
LLM_PROVIDER: str = os.getenv(
    "LLM_PROVIDER",
    "groq" if GROQ_API_KEY else "ollama",
)

# ── Embeddings ────────────────────────────────────────────────────────────────
# EMBED_PROVIDER=fastembed → ONNX-based (no PyTorch, ~80 MB RAM) — default for cloud
# EMBED_PROVIDER=ollama    → nomic-embed-text via local Ollama
EMBED_PROVIDER: str    = os.getenv("EMBED_PROVIDER", "fastembed")
FASTEMBED_MODEL: str   = os.getenv("FASTEMBED_MODEL", "BAAI/bge-small-en-v1.5")
HF_EMBED_MODEL: str    = os.getenv("HF_EMBED_MODEL", "all-MiniLM-L6-v2")  # kept for local compat

# ── Ollama (local fallback for LLM only) ──────────────────────────────────────
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL: str       = os.getenv("LLM_MODEL", "qwen2.5:3b")
EMBED_MODEL: str     = os.getenv("EMBED_MODEL", "nomic-embed-text")

# ── Storage ───────────────────────────────────────────────────────────────────
CHROMA_PATH: str = os.getenv("CHROMA_PATH", "chroma_db")
DATA_DIR: str    = os.getenv("DATA_DIR", "data")

# ── WhatsApp Cloud API ────────────────────────────────────────────────────────
WHATSAPP_TOKEN:           str = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID: str = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_VERIFY_TOKEN:    str = os.getenv("WHATSAPP_VERIFY_TOKEN", "my_verify_token_123")

# ── Google Drive OAuth ────────────────────────────────────────────────────────
GOOGLE_CREDENTIALS_FILE: str = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
GOOGLE_TOKEN_FILE:       str = os.getenv("GOOGLE_TOKEN_FILE", "token.json")
GOOGLE_DRIVE_FOLDER_ID:  str = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "")

# ── RAG tunables ──────────────────────────────────────────────────────────────
TOP_K:                int   = int(os.getenv("TOP_K", "5"))
SIMILARITY_THRESHOLD: float = float(os.getenv("SIMILARITY_THRESHOLD", "0.3"))
CHUNK_SIZE:           int   = int(os.getenv("CHUNK_SIZE", "1000"))
CHUNK_OVERLAP:        int   = int(os.getenv("CHUNK_OVERLAP", "200"))
SEARCH_FALLBACK:      bool  = os.getenv("SEARCH_FALLBACK", "true").lower() == "true"

# ── Security ───────────────────────────────────────────────────────────────────
# Admin key  — required for /api/ingest/* and /admin/*  (generate: python3 -c "import secrets; print(secrets.token_urlsafe(32))")
# Chat key   — optional; leave empty for open chat access
ADMIN_API_KEY: str  = os.getenv("ADMIN_API_KEY", "")
CHAT_API_KEY:  str  = os.getenv("CHAT_API_KEY", "")
AUDIT_LOG_FILE: str = os.getenv("AUDIT_LOG_FILE", "audit.log")

FROM python:3.11-slim

WORKDIR /app

# System deps: tesseract for image OCR, libgomp for sentence-transformers
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps first (cached layer unless requirements.txt changes)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the FastEmbed ONNX model so the first request doesn't stall.
# Uses ONNX Runtime (not PyTorch) — ~80 MB RAM at runtime vs ~400 MB for sentence-transformers.
RUN python3 -c "from fastembed import TextEmbedding; list(TextEmbedding('BAAI/bge-small-en-v1.5').embed(['warmup']))"

# Copy application code
COPY app/ app/

# Persistent data lives on a mounted volume at /data (set via env vars)
RUN mkdir -p /data/chroma_db /data/uploads

EXPOSE 8080

CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8080", \
     "--no-server-header", \
     "--no-date-header"]

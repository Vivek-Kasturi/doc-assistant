"""
Multi-format document ingestion pipeline.

Supported: PDF, DOCX, PPTX, XLSX, CSV, images (OCR), plain text.
Fallback: unstructured library for anything else.
"""

import os
import tempfile
from pathlib import Path
from typing import List, Optional

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

from app.core.config import (
    EMBED_PROVIDER, FASTEMBED_MODEL,
    OLLAMA_BASE_URL, EMBED_MODEL,
    CHROMA_PATH, DATA_DIR, CHUNK_SIZE, CHUNK_OVERLAP,
)


def _embeddings():
    """Return embedding model. FastEmbed (ONNX) is default — no PyTorch, low RAM."""
    if EMBED_PROVIDER == "ollama":
        from langchain_ollama import OllamaEmbeddings
        return OllamaEmbeddings(model=EMBED_MODEL, base_url=OLLAMA_BASE_URL)
    from langchain_community.embeddings import FastEmbedEmbeddings
    return FastEmbedEmbeddings(model_name=FASTEMBED_MODEL)


def _splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )


# ── per-format loaders ────────────────────────────────────────────────────────

def _load_pdf(path: str, name: str) -> List[Document]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    docs = []
    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        if text.strip():
            docs.append(Document(
                page_content=text,
                metadata={"source": name, "page": i + 1, "type": "pdf"},
            ))
    return docs


def _load_docx(path: str, name: str) -> List[Document]:
    import docx

    doc = docx.Document(path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if row_text:
                parts.append(row_text)
    text = "\n".join(parts)
    return [Document(page_content=text, metadata={"source": name, "type": "docx"})] if text.strip() else []


def _load_pptx(path: str, name: str) -> List[Document]:
    from pptx import Presentation

    prs = Presentation(path)
    docs = []
    for i, slide in enumerate(prs.slides):
        texts = [shape.text for shape in slide.shapes if hasattr(shape, "text") and shape.text.strip()]
        if texts:
            docs.append(Document(
                page_content="\n".join(texts),
                metadata={"source": name, "slide": i + 1, "type": "pptx"},
            ))
    return docs


def _load_xlsx(path: str, name: str) -> List[Document]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    docs = []
    for sheet in wb.worksheets:
        rows = [
            "\t".join(str(v) if v is not None else "" for v in row)
            for row in sheet.iter_rows(values_only=True)
        ]
        rows = [r for r in rows if r.strip()]
        if rows:
            docs.append(Document(
                page_content="\n".join(rows),
                metadata={"source": name, "sheet": sheet.title, "type": "xlsx"},
            ))
    return docs


def _load_csv(path: str, name: str) -> List[Document]:
    import csv

    with open(path, newline="", encoding="utf-8", errors="ignore") as f:
        rows = [", ".join(row) for row in csv.reader(f)]
    text = "\n".join(rows)
    return [Document(page_content=text, metadata={"source": name, "type": "csv"})] if text.strip() else []


def _load_image(path: str, name: str) -> List[Document]:
    import pytesseract
    from PIL import Image

    text = pytesseract.image_to_string(Image.open(path))
    return [Document(page_content=text, metadata={"source": name, "type": "image_ocr"})] if text.strip() else []


def _load_text(path: str, name: str) -> List[Document]:
    with open(path, encoding="utf-8", errors="ignore") as f:
        text = f.read()
    return [Document(page_content=text, metadata={"source": name, "type": "text"})] if text.strip() else []


def _load_unstructured(path: str, name: str) -> List[Document]:
    try:
        from langchain_community.document_loaders import UnstructuredFileLoader

        docs = UnstructuredFileLoader(path).load()
        for d in docs:
            d.metadata.setdefault("source", name)
        return docs
    except Exception as exc:
        print(f"[WARN] unstructured failed for {name}: {exc}")
        return _load_text(path, name)


# ── extension → loader mapping ────────────────────────────────────────────────

_LOADERS = {
    ".pdf": _load_pdf,
    ".docx": _load_docx,
    ".doc": _load_docx,
    ".pptx": _load_pptx,
    ".ppt": _load_pptx,
    ".xlsx": _load_xlsx,
    ".xls": _load_xlsx,
    ".csv": _load_csv,
    ".png": _load_image,
    ".jpg": _load_image,
    ".jpeg": _load_image,
    ".tiff": _load_image,
    ".bmp": _load_image,
    ".gif": _load_image,
    ".txt": _load_text,
    ".md": _load_text,
}


# ── public API ────────────────────────────────────────────────────────────────

def load_file(file_path: str, source_name: Optional[str] = None) -> List[Document]:
    """Detect type and load a file into Documents."""
    name = source_name or Path(file_path).name
    ext = Path(file_path).suffix.lower()
    loader = _LOADERS.get(ext, _load_unstructured)
    try:
        return loader(file_path, name)
    except Exception as exc:
        print(f"[ERROR] loading {name}: {exc}")
        return _load_unstructured(file_path, name)


def ingest_documents(docs: List[Document]) -> int:
    """Chunk → embed → store. Returns number of chunks written."""
    if not docs:
        return 0
    chunks = _splitter().split_documents(docs)
    if not chunks:
        return 0
    Chroma.from_documents(
        documents=chunks,
        embedding=_embeddings(),
        persist_directory=CHROMA_PATH,
    )
    return len(chunks)


def ingest_directory(directory: str = DATA_DIR) -> dict:
    """Ingest all files from a local directory."""
    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)

    all_docs: List[Document] = []
    processed, errors = [], []

    for fp in sorted(base.rglob("*")):
        if not fp.is_file() or fp.name.startswith("."):
            continue
        try:
            docs = load_file(str(fp), fp.name)
            if docs:
                all_docs.extend(docs)
                processed.append(fp.name)
        except Exception as exc:
            errors.append(f"{fp.name}: {exc}")

    chunks = ingest_documents(all_docs)
    return {"status": "ok", "files": len(processed), "chunks": chunks,
            "processed": processed, "errors": errors}


def ingest_bytes(content: bytes, filename: str) -> int:
    """Ingest a file supplied as raw bytes (e.g. downloaded from Drive)."""
    suffix = Path(filename).suffix or ".bin"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        return ingest_documents(load_file(tmp_path, filename))
    finally:
        os.unlink(tmp_path)

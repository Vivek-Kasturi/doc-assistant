"""
Vector-store retrieval with relevance-score gating.

Returns (docs, fallback_needed).  fallback_needed=True signals the caller
to try internet search.
"""

from typing import List, Tuple

from langchain_core.documents import Document
from langchain_chroma import Chroma

from app.core.config import (
    EMBED_PROVIDER, FASTEMBED_MODEL,
    OLLAMA_BASE_URL, EMBED_MODEL,
    CHROMA_PATH, TOP_K, SIMILARITY_THRESHOLD,
)


def _embeddings():
    if EMBED_PROVIDER == "ollama":
        from langchain_ollama import OllamaEmbeddings
        return OllamaEmbeddings(model=EMBED_MODEL, base_url=OLLAMA_BASE_URL)
    from langchain_community.embeddings import FastEmbedEmbeddings
    return FastEmbedEmbeddings(model_name=FASTEMBED_MODEL)


def _vectorstore() -> Chroma:
    return Chroma(persist_directory=CHROMA_PATH, embedding_function=_embeddings())


def search(query: str, k: int = TOP_K) -> Tuple[List[Document], bool]:
    """
    Query ChromaDB.  Returns (docs, fallback_needed).
    fallback_needed is True when the store is empty or scores are too low.
    """
    try:
        db = _vectorstore()
        results: List[Tuple[Document, float]] = db.similarity_search_with_relevance_scores(
            query, k=k
        )
    except Exception as exc:
        print(f"[WARN] vector search error: {exc}")
        return [], True

    if not results:
        return [], True

    filtered = [(doc, score) for doc, score in results if score >= SIMILARITY_THRESHOLD]
    if not filtered:
        return [], True

    return [doc for doc, _ in filtered], False


def format_context(docs: List[Document]) -> str:
    """Format a list of Documents into a numbered context block."""
    parts = []
    for i, doc in enumerate(docs, 1):
        src = doc.metadata.get("source", "unknown")
        page = doc.metadata.get("page", "")
        slide = doc.metadata.get("slide", "")
        loc = f" p.{page}" if page else (f" slide {slide}" if slide else "")
        parts.append(f"[{i}] {src}{loc}\n{doc.page_content}")
    return "\n\n---\n\n".join(parts)


def get_sources(docs: List[Document]) -> List[str]:
    seen: set = set()
    sources = []
    for doc in docs:
        src = doc.metadata.get("source", "unknown")
        if src not in seen:
            sources.append(src)
            seen.add(src)
    return sources

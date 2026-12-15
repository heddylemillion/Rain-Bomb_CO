"""Index Markdown and text guidance documents into the existing pgvector table."""

from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import RagDocument
from app.services.chatbot.rag.embeddings import embed_texts

KNOWLEDGE_DIR = Path(__file__).resolve().parents[4] / "data" / "knowledge"
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 160
SUPPORTED_SUFFIXES = frozenset({".md", ".txt"})


def chunk_text(text: str, *, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("chunk size must be positive and overlap must be smaller than size")
    normalized = " ".join(text.split())
    if not normalized:
        return []
    step = size - overlap
    chunks: list[str] = []
    for start in range(0, len(normalized), step):
        chunk = normalized[start : start + size].strip()
        if chunk:
            chunks.append(chunk)
        if start + size >= len(normalized):
            break
    return chunks


def index_knowledge(db: Session, directory: Path = KNOWLEDGE_DIR) -> int:
    """Replace indexed chunks for each source file; return the number of new chunks."""
    if not directory.is_dir():
        return 0
    files = sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )
    source_chunks = [
        (path.relative_to(directory).as_posix(), chunk)
        for path in files
        for chunk in chunk_text(path.read_text(encoding="utf-8"))
    ]
    sources = sorted({source for source, _ in source_chunks})
    indexed_sources = set(db.scalars(select(RagDocument.source).distinct()).all())
    removed_sources = indexed_sources - set(sources)
    if removed_sources:
        db.execute(delete(RagDocument).where(RagDocument.source.in_(removed_sources)))

    if not source_chunks:
        db.commit()
        return 0

    vectors = embed_texts([chunk for _, chunk in source_chunks])
    db.execute(delete(RagDocument).where(RagDocument.source.in_(sources)))
    db.add_all(
        RagDocument(source=source, chunk=chunk, embedding=vector)
        for (source, chunk), vector in zip(source_chunks, vectors, strict=True)
    )
    db.commit()
    return len(source_chunks)

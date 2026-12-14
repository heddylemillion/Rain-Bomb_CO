"""pgvector-backed retrieval from documents indexed from backend/data/knowledge."""

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import RagDocument
from app.services.chatbot.rag.embeddings import embed_texts


def search_knowledge(
    db: Session, query: str, *, now: datetime, limit: int = 4
) -> dict[str, Any]:
    """Return closest document chunks and their source/update time, or an explicit empty state."""
    document_count = db.scalar(select(func.count()).select_from(RagDocument)) or 0
    if document_count == 0:
        return {
            "status": "unavailable",
            "message": "ยังไม่มีเอกสารความรู้ในระบบ",
            "items": [],
            "checked_at": now.isoformat(),
        }

    query_vector = embed_texts([query], query=True)[0]
    distance = RagDocument.embedding.cosine_distance(query_vector).label("distance")
    rows = db.execute(
        select(RagDocument, distance).order_by(distance).limit(limit)
    ).all()
    return {
        "status": "ok",
        "items": [
            {
                "source": document.source,
                "chunk": document.chunk,
                "updated_at": document.updated_at.isoformat(),
                "similarity": 1.0 - float(distance_value),
            }
            for document, distance_value in rows
        ],
    }

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RagDocument
from app.services.chatbot.rag import indexer
from app.services.chatbot.rag.indexer import chunk_text, index_knowledge


def test_chunk_text_uses_overlap_without_losing_content() -> None:
    assert chunk_text("abcdefghij", size=6, overlap=2) == ["abcdef", "efghij"]


def test_index_knowledge_replaces_chunks_from_changed_sources(
    db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    document = tmp_path / "guide.md"
    document.write_text("ข้อมูลคำแนะนำฉบับแรก", encoding="utf-8")
    monkeypatch.setattr(indexer, "embed_texts", lambda texts: [[0.1, 0.2] for _ in texts])

    assert index_knowledge(db_session, tmp_path) == 1
    first = db_session.scalars(select(RagDocument)).all()
    assert [(row.source, row.chunk) for row in first] == [("guide.md", "ข้อมูลคำแนะนำฉบับแรก")]

    document.write_text("ข้อมูลฉบับปรับปรุง", encoding="utf-8")
    assert index_knowledge(db_session, tmp_path) == 1
    latest = db_session.scalars(select(RagDocument)).all()
    assert [(row.source, row.chunk) for row in latest] == [("guide.md", "ข้อมูลฉบับปรับปรุง")]

    document.unlink()
    assert index_knowledge(db_session, tmp_path) == 0
    assert db_session.scalars(select(RagDocument)).all() == []


def test_index_knowledge_does_not_load_model_for_missing_directory(
    db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    def fail_if_loaded(_texts: list[str]) -> list[list[float]]:
        raise AssertionError("an absent corpus must not load embeddings")

    monkeypatch.setattr(indexer, "embed_texts", fail_if_loaded)

    assert index_knowledge(db_session, tmp_path / "missing") == 0

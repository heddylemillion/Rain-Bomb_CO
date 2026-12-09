from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import BigInteger, Identity, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RagDocument(Base):
    """One chunk of a knowledge document and its embedding, for the chatbot's search."""

    __tablename__ = "rag_document"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source: Mapped[str]
    chunk: Mapped[str]
    # No dimension yet: it depends on the embedding model, which is chosen with the
    # chatbot. The similarity index is added then, once the dimension is fixed.
    embedding: Mapped[list[float]] = mapped_column(VECTOR())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

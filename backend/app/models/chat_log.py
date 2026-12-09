from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Identity, Index, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ChatLog(Base):
    """One chatbot exchange, with the tools it called and the data version it answered from."""

    __tablename__ = "chat_log"
    __table_args__ = (Index("ix_chat_log_session_id", "session_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[str]
    question: Mapped[str]
    answer: Mapped[str]
    tools_called: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    # Absent when the answer used no data, such as the emergency reply.
    data_version: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

from datetime import datetime
from typing import Literal

from sqlalchemy import BigInteger, CheckConstraint, Identity, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

ChatCategory = Literal["emergency", "normal"]


class ChatAudit(Base):
    """Minimal chatbot request metadata; never stores message or tool content."""

    __tablename__ = "chat_audit"
    __table_args__ = (
        CheckConstraint(
            "category IN ('emergency', 'normal')",
            name="category_valid",
        ),
        CheckConstraint("length(request_id) > 0", name="request_id_nonempty"),
        Index("ix_chat_audit_request_id", "request_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    request_id: Mapped[str] = mapped_column(Text)
    category: Mapped[ChatCategory] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

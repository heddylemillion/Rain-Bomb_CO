from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import ChatAudit

CHAT_AUDIT_RETENTION = timedelta(days=90)


def delete_expired_chat_audits(session: Session, *, now: datetime) -> None:
    """Delete metadata at or beyond its approved 90-day retention period."""
    cutoff = now - CHAT_AUDIT_RETENTION
    session.execute(delete(ChatAudit).where(ChatAudit.created_at <= cutoff))

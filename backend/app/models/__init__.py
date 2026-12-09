"""SQLAlchemy models. Importing this package registers every table on Base.metadata."""

from app.models.admin_user import AdminUser
from app.models.alert import Alert, AlertAck, AlertDelivery
from app.models.area import Area
from app.models.base import Base
from app.models.chat_log import ChatLog
from app.models.community_report import CommunityReport
from app.models.observation import Observation
from app.models.push_subscription import PushSubscription
from app.models.rag_document import RagDocument
from app.models.risk_score import RiskScore

__all__ = [
    "AdminUser",
    "Alert",
    "AlertAck",
    "AlertDelivery",
    "Area",
    "Base",
    "ChatLog",
    "CommunityReport",
    "Observation",
    "PushSubscription",
    "RagDocument",
    "RiskScore",
]

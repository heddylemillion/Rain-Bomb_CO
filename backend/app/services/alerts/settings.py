"""Build the alert services' settings from .env (Settings) and risk_weights.yaml (tiers)."""

from datetime import timedelta

from app.core.config import Settings
from app.services.alerts.dispatcher import DeliverySettings
from app.services.alerts.policy import PolicySettings
from app.services.risk_engine.config import RiskConfig


def policy_settings(settings: Settings, risk: RiskConfig) -> PolicySettings:
    """Thresholds come from the Risk Engine's configuration, never from code."""
    return PolicySettings(
        medium_min=risk.tiers.medium_min,
        high_min=risk.tiers.high_min,
        cooldown=timedelta(minutes=settings.alert_cooldown_minutes),
        hysteresis_points=settings.alert_hysteresis_points,
        urgent_requires_approval=settings.urgent_requires_approval,
        ack_resend=timedelta(minutes=settings.ack_resend_minutes),
        max_resends=settings.max_resends,
    )


def delivery_settings(settings: Settings, risk: RiskConfig) -> DeliverySettings:
    return DeliverySettings(
        policy=policy_settings(settings, risk),
        ttl_seconds=settings.push_ttl_seconds,
        allowed_hosts=settings.push_endpoint_host_patterns,
    )

"""Web Push delivery with pywebpush, behind a small interface the dispatcher depends on.

`PushSender.send` never raises for a push that did not go through: it answers "sent" (the
push service accepted it), "gone" (404/410: the subscription no longer exists) or
"failed" (anything else, retried later). Tests use a fake sender; this module's own tests
replace only the HTTP POST, so encryption and VAPID signing are really exercised.
"""

import logging
from dataclasses import dataclass, field
from typing import Literal, Protocol

from py_vapid import Vapid, Vapid01
from py_vapid.utils import b64urldecode, b64urlencode
from pydantic import SecretStr
from pywebpush import WebPushException, webpush

from app.core.config import Settings

logger = logging.getLogger(__name__)

Urgency = Literal["very-low", "low", "normal", "high"]
Outcome = Literal["sent", "failed", "gone"]

# How long to wait for a push service before calling the push failed.
SEND_TIMEOUT_SECONDS = 10.0
# The push service says the subscription no longer exists: delete it (CLAUDE.md section 7).
GONE_STATUSES = frozenset({404, 410})
# The placeholder in .env.example; push services may refuse it, so it is pointed out.
PLACEHOLDER_SUBJECT_DOMAIN = "example.invalid"


@dataclass(frozen=True)
class PushTarget:
    endpoint: str
    p256dh: str
    auth: str


@dataclass(frozen=True)
class PushResult:
    outcome: Outcome
    status_code: int | None = None
    # A short reason for the log (an exception name); never the endpoint, which is secret.
    detail: str | None = None


class PushSender(Protocol):
    def send(
        self, target: PushTarget, payload: str, *, urgency: Urgency, ttl: int, topic: str | None
    ) -> PushResult: ...


class VapidConfigError(ValueError):
    """VAPID_* settings that cannot be used. The message says which and why."""


@dataclass(frozen=True)
class VapidKeys:
    public_key: str
    private_key: SecretStr = field(repr=False)
    subject: str


def _point(public_numbers: object) -> bytes:
    x = int(getattr(public_numbers, "x"))  # noqa: B009 - py_vapid is untyped
    y = int(getattr(public_numbers, "y"))  # noqa: B009
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def generate_vapid_keys() -> tuple[str, str]:
    """A new (public, private) key pair, base64url without padding: the public key is the
    browser's applicationServerKey (65-byte point), the private key the 32-byte secret."""
    vapid = Vapid()
    vapid.generate_keys()
    secret = int(vapid.private_key.private_numbers().private_value).to_bytes(32, "big")
    public = _point(vapid.public_key.public_numbers())
    return str(b64urlencode(public)), str(b64urlencode(secret))


def public_key_from_private(private_key: str) -> str:
    """The public key that belongs to a private key. Raises ValueError if it is not one."""
    raw = bytes(b64urldecode(private_key.encode()))
    if len(raw) != 32:
        raise ValueError(f"expected 32 bytes, got {len(raw)}")
    vapid = Vapid.from_raw(private_key.encode())
    return str(b64urlencode(_point(vapid.public_key.public_numbers())))


def load_vapid(settings: Settings) -> VapidKeys | None:
    """The configured keys; None when neither key is set (push is off).

    Raises VapidConfigError when only one is set, a key is malformed, the two do not belong
    together (every subscription made with the public key would be refused) or the subject
    is not a mailto: or https: URL.
    """
    public = settings.vapid_public_key.strip()
    private = settings.vapid_private_key.get_secret_value().strip()
    if not public and not private:
        return None
    if not public or not private:
        raise VapidConfigError("set both VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY, or neither")
    try:
        derived = public_key_from_private(private)
    except (ValueError, TypeError):
        raise VapidConfigError(
            "VAPID_PRIVATE_KEY is not a base64url P-256 private key "
            "(make a pair with python -m app.scripts.generate_vapid)"
        ) from None
    try:
        raw_public = bytes(b64urldecode(public.encode()))
    except ValueError:
        raw_public = b""
    if len(raw_public) != 65 or raw_public[0] != 0x04:
        raise VapidConfigError("VAPID_PUBLIC_KEY is not a base64url P-256 public key")
    if derived != public.rstrip("="):
        raise VapidConfigError("VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY do not match")
    subject = settings.vapid_subject.strip()
    if not (subject.startswith("mailto:") and "@" in subject) and not subject.startswith(
        "https://"
    ):
        raise VapidConfigError("VAPID_SUBJECT must be a mailto: address or an https:// URL")
    return VapidKeys(public_key=derived, private_key=SecretStr(private), subject=subject)


class WebPushSender:
    """Sends through pywebpush, signed with the configured VAPID keys."""

    def __init__(self, keys: VapidKeys, *, timeout: float = SEND_TIMEOUT_SECONDS) -> None:
        self._vapid: Vapid01 = Vapid.from_raw(keys.private_key.get_secret_value().encode())
        self._subject = keys.subject
        self._timeout = timeout

    def send(
        self, target: PushTarget, payload: str, *, urgency: Urgency, ttl: int, topic: str | None
    ) -> PushResult:
        headers: dict[str, str] = {"Urgency": urgency}
        if topic:
            # Replaces an earlier push with the same topic still waiting for an offline phone.
            headers["Topic"] = topic
        try:
            response = webpush(
                subscription_info={
                    "endpoint": target.endpoint,
                    "keys": {"p256dh": target.p256dh, "auth": target.auth},
                },
                data=payload,
                vapid_private_key=self._vapid,
                # A new dict every time: pywebpush writes the push service's "aud" into it.
                vapid_claims={"sub": self._subject},
                content_encoding="aes128gcm",
                ttl=ttl,
                headers=headers,
                timeout=self._timeout,
            )
        except WebPushException as error:
            resp = getattr(error, "response", None)
            logger.error(
                "push failed status=%s body=%s endpoint=%s",
                getattr(resp, "status_code", None),
                getattr(resp, "text", None),
                target.endpoint[:60],
            )
            status = error.status_code
            outcome: Outcome = "gone" if status in GONE_STATUSES else "failed"
            return PushResult(outcome, status, "WebPushException")
        except Exception as error:  # network failure, unusable subscription keys, ...
            return PushResult("failed", None, type(error).__name__)
        return PushResult("sent", int(response.status_code))


def build_sender(settings: Settings) -> WebPushSender | None:
    """A sender for the configured keys, or None (logged) when push is off or misconfigured."""
    try:
        keys = load_vapid(settings)
    except VapidConfigError as error:
        logger.error("Web Push is off: %s", error)
        return None
    if keys is None:
        return None
    if keys.subject.endswith(PLACEHOLDER_SUBJECT_DOMAIN):
        logger.warning(
            "VAPID_SUBJECT is still the placeholder %s: set a real contact before testing on "
            "phones (push services may refuse it)",
            keys.subject,
        )
    return WebPushSender(keys)

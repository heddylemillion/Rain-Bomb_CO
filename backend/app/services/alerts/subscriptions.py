"""Checks on Web Push subscriptions: where the endpoint points, and the browser's keys.

The dispatcher POSTs to whatever endpoint a subscription carries, and anyone may subscribe.
So an endpoint must be a plain https URL on a known push service (PUSH_ENDPOINT_HOSTS), in
a strict format, so that no URL parser can be tricked into another host (SSRF).
"""

import base64
import binascii
import re
from collections.abc import Iterable

from py_vapid import Vapid01

MAX_ENDPOINT_LENGTH = 2048

# scheme://host[:443]/path?query - nothing else: no user info, no fragment, no IP literal in
# brackets, no backslash or white space. Push services use base64url tokens, ':' (FCM) and
# a query string (Windows).
_ENDPOINT = re.compile(
    r"^(?P<scheme>[a-z]+)://(?P<host>[a-z0-9.-]+)(?::(?P<port>[0-9]{1,5}))?"
    r"(?P<rest>[/?][A-Za-z0-9\-._~:/?=&%+,;!$'()*]*)?$",
    re.IGNORECASE,
)
_BASE64URL = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")

P256DH_BYTES = 65  # an uncompressed P-256 point: 0x04, x, y
AUTH_BYTES = 16


class InvalidSubscription(ValueError):
    """The subscription is refused; the message says why (in English, for the API)."""


def host_allowed(host: str, patterns: Iterable[str]) -> bool:
    """`host` equals a pattern, or a "*.example.com" pattern covers it (a subdomain only)."""
    host = host.lower()
    for pattern in patterns:
        pattern = pattern.lower()
        if pattern.startswith("*."):
            suffix = pattern[1:]  # ".example.com"
            if host.endswith(suffix) and len(host) > len(suffix):
                return True
        elif host == pattern:
            return True
    return False


def check_endpoint(endpoint: str, allowed_hosts: Iterable[str]) -> None:
    """Raise InvalidSubscription unless `endpoint` is an https URL on an allowed push host."""
    if not endpoint.lower().startswith("https://"):
        raise InvalidSubscription("endpoint must be an https URL")
    if len(endpoint) > MAX_ENDPOINT_LENGTH:
        raise InvalidSubscription(f"endpoint is too long (over {MAX_ENDPOINT_LENGTH} characters)")
    match = _ENDPOINT.match(endpoint)
    if match is None:
        raise InvalidSubscription("endpoint has an unexpected format")
    port = match.group("port")
    if port is not None and int(port) != 443:
        raise InvalidSubscription("endpoint must use the default https port")
    host = match.group("host")
    if not host_allowed(host, allowed_hosts):
        raise InvalidSubscription(f"push service host {host.lower()!r} is not allowed")


def endpoint_host(endpoint: str) -> str:
    """The host of an endpoint, for log lines (the full URL is a secret capability)."""
    match = _ENDPOINT.match(endpoint)
    return match.group("host").lower() if match else "(unparsable endpoint)"


def _decode(value: str, name: str, length: int) -> bytes:
    if not _BASE64URL.match(value):
        raise InvalidSubscription(f"keys.{name} must be base64url")
    try:
        raw = base64.urlsafe_b64decode(value.rstrip("=") + "=" * (-len(value.rstrip("=")) % 4))
    except (binascii.Error, ValueError):
        raise InvalidSubscription(f"keys.{name} must be base64url") from None
    if len(raw) != length:
        raise InvalidSubscription(f"keys.{name} must decode to {length} bytes, not {len(raw)}")
    return raw


def check_keys(p256dh: str, auth: str) -> None:
    """Raise InvalidSubscription unless the keys are what PushSubscription.toJSON() gives."""
    _decode(auth, "auth", AUTH_BYTES)
    raw = _decode(p256dh, "p256dh", P256DH_BYTES)
    if raw[0] != 0x04:
        raise InvalidSubscription("keys.p256dh must be an uncompressed P-256 point")
    try:
        Vapid01.from_raw_public(p256dh.rstrip("=").encode())
    except ValueError:
        raise InvalidSubscription("keys.p256dh is not a point on the P-256 curve") from None

"""Push subscriptions: only push-service endpoints (the dispatcher must never be pointed at
anything else) and well-formed browser keys."""

import base64

import pytest

from app.services.alerts.subscriptions import (
    InvalidSubscription,
    check_endpoint,
    check_keys,
    host_allowed,
)

DEFAULT_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
    "*.notify.windows.com",
)

# A real P-256 public key (uncompressed point) and a 16-byte auth secret, as browsers send
# them: base64url without padding.
P256DH = "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
AUTH = "90JfksiTGKEQ8Ew6nsQOdQ"


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/dXJlYWxseS1sb25nLXRva2Vu:APA91bH-x_y",
        "https://updates.push.services.mozilla.com/wpush/v2/gAAAAABl-x_Y=",
        "https://web.push.apple.com/QGuQyavXutnMH7KkvCGIQ7c3RFQK",
        "https://wns2-par02p.notify.windows.com/w/?token=BQYAAAD%2bAbc%3d",
        "https://FCM.googleapis.com/fcm/send/abc",  # host names are not case-sensitive
        "https://fcm.googleapis.com:443/fcm/send/abc",
    ],
)
def test_push_service_endpoints_are_accepted(endpoint: str) -> None:
    check_endpoint(endpoint, DEFAULT_HOSTS)


@pytest.mark.parametrize(
    ("endpoint", "problem"),
    [
        ("http://fcm.googleapis.com/fcm/send/abc", "https"),
        ("https://evil.example.com/push", "not allowed"),
        ("https://localhost/push", "not allowed"),
        ("https://127.0.0.1/push", "not allowed"),
        ("https://169.254.169.254/latest/meta-data", "not allowed"),
        ("https://fcm.googleapis.com.evil.example/push", "not allowed"),
        ("https://notify.windows.com/w/", "not allowed"),  # "*." needs a subdomain
        ("https://evilnotify.windows.com/w/", "not allowed"),
        ("https://fcm.googleapis.com:8443/fcm/send/abc", "port"),
        ("https://user:pw@fcm.googleapis.com/fcm/send/abc", "format"),
        ("https://fcm.googleapis.com@evil.example/push", "format"),
        ("https://fcm.googleapis.com\\@evil.example/push", "format"),
        ("https://fcm.googleapis.com/fcm send/abc", "format"),
        ("https://fcm.googleapis.com/fcm/send/abc#frag", "format"),
        ("https://[::1]/push", "format"),
        ("fcm.googleapis.com/fcm/send/abc", "https"),
        ("", "https"),
        ("https://fcm.googleapis.com/" + "a" * 2048, "long"),
    ],
)
def test_anything_else_is_refused(endpoint: str, problem: str) -> None:
    with pytest.raises(InvalidSubscription, match=problem):
        check_endpoint(endpoint, DEFAULT_HOSTS)


def test_an_empty_allowlist_refuses_every_endpoint() -> None:
    with pytest.raises(InvalidSubscription, match="not allowed"):
        check_endpoint("https://fcm.googleapis.com/fcm/send/abc", ())


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("fcm.googleapis.com", True),
        ("a.notify.windows.com", True),
        ("a.b.notify.windows.com", True),
        ("notify.windows.com", False),
        ("xnotify.windows.com", False),
        ("fcm.googleapis.com.", False),
        ("googleapis.com", False),
    ],
)
def test_host_patterns(host: str, allowed: bool) -> None:
    assert host_allowed(host, DEFAULT_HOSTS) is allowed


def test_browser_keys_are_accepted_with_or_without_padding() -> None:
    check_keys(P256DH, AUTH)
    check_keys(P256DH + "=", AUTH + "==")


@pytest.mark.parametrize(
    ("p256dh", "auth", "problem"),
    [
        (P256DH, b64url(b"x" * 15), "auth"),  # 16 bytes expected
        (P256DH, "not base64!", "auth"),
        (b64url(b"\x04" + b"\x00" * 63), AUTH, "p256dh"),  # 64 bytes, not 65
        (b64url(b"\x02" + b"\x01" * 64), AUTH, "p256dh"),  # not an uncompressed point
        (b64url(b"\x04" + b"\x01" * 64), AUTH, "p256dh"),  # not a point on P-256
        ("", AUTH, "p256dh"),
    ],
)
def test_malformed_keys_are_refused(p256dh: str, auth: str, problem: str) -> None:
    with pytest.raises(InvalidSubscription, match=problem):
        check_keys(p256dh, auth)

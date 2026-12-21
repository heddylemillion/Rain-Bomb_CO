"""The pywebpush sender and VAPID keys. pywebpush really encrypts and signs here; only the
HTTP POST is replaced, so nothing ever reaches the network."""

import base64
import json
import logging
from typing import Any

import pytest
import pywebpush
from pydantic import SecretStr
from pywebpush import WebPushException

from app.core.config import Settings
from app.services.alerts import webpush
from app.services.alerts.webpush import (
    PushTarget,
    VapidConfigError,
    VapidKeys,
    WebPushSender,
    build_sender,
    generate_vapid_keys,
    load_vapid,
    public_key_from_private,
)

P256DH = "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
AUTH = "90JfksiTGKEQ8Ew6nsQOdQ"
FCM = PushTarget(endpoint="https://fcm.googleapis.com/fcm/send/abc:APA9", p256dh=P256DH, auth=AUTH)
APPLE = PushTarget(endpoint="https://web.push.apple.com/QGuQyav", p256dh=P256DH, auth=AUTH)


def b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@pytest.fixture(autouse=True)
def _no_vapid_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.delenv(key, raising=False)


def settings(**values: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_user="u",
        postgres_password="p",  # type: ignore[arg-type]
        postgres_db="d_test",
        **values,  # type: ignore[arg-type]
    )


@pytest.fixture
def keys() -> VapidKeys:
    public, private = generate_vapid_keys()
    return VapidKeys(
        public_key=public, private_key=SecretStr(private), subject="mailto:ops@rain.test"
    )


class FakeResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.reason = "reason"
        self.text = text
        self.headers: dict[str, str] = {}


class FakePost:
    """Stands in for requests.post inside pywebpush."""

    def __init__(self, status_code: int = 201) -> None:
        self.status_code = status_code
        self.calls: list[dict[str, Any]] = []

    def __call__(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return FakeResponse(self.status_code)


@pytest.fixture
def post(monkeypatch: pytest.MonkeyPatch) -> FakePost:
    fake = FakePost()
    monkeypatch.setattr(pywebpush.requests, "post", fake)
    return fake


# --- VAPID keys -------------------------------------------------------------------------------


def test_generated_keys_are_a_matching_p256_pair() -> None:
    public, private = generate_vapid_keys()
    assert len(b64decode(public)) == 65 and b64decode(public)[0] == 0x04
    assert len(b64decode(private)) == 32
    assert "=" not in public + private  # base64url without padding, as browsers expect
    assert public_key_from_private(private) == public
    assert generate_vapid_keys() != (public, private)


def test_without_keys_push_is_simply_off() -> None:
    assert load_vapid(settings()) is None


def test_configured_keys_are_loaded(keys: VapidKeys) -> None:
    loaded = load_vapid(
        settings(
            vapid_public_key=keys.public_key,
            vapid_private_key=keys.private_key.get_secret_value(),
            vapid_subject="https://rain.test/contact",
        )
    )
    assert loaded is not None
    assert loaded.public_key == keys.public_key
    assert loaded.subject == "https://rain.test/contact"
    assert keys.private_key.get_secret_value() not in repr(loaded)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"vapid_private_key": ""}, "both"),
        ({"vapid_public_key": ""}, "both"),
        ({"vapid_private_key": "not-a-key"}, "VAPID_PRIVATE_KEY"),
        ({"vapid_public_key": "AAAA"}, "VAPID_PUBLIC_KEY"),
        ({"vapid_public_key": "other"}, "do not match"),
        ({"vapid_subject": "ops@rain.test"}, "VAPID_SUBJECT"),
        ({"vapid_subject": "http://rain.test"}, "VAPID_SUBJECT"),
    ],
)
def test_unusable_keys_are_reported(keys: VapidKeys, change: dict[str, str], problem: str) -> None:
    values = {
        "vapid_public_key": keys.public_key,
        "vapid_private_key": keys.private_key.get_secret_value(),
        "vapid_subject": "mailto:ops@rain.test",
        **change,
    }
    if values["vapid_public_key"] == "other":
        values["vapid_public_key"] = generate_vapid_keys()[0]
    with pytest.raises(VapidConfigError, match=problem):
        load_vapid(settings(**values))


def test_build_sender_is_off_without_keys_and_logs_unusable_ones(
    keys: VapidKeys, caplog: pytest.LogCaptureFixture
) -> None:
    assert build_sender(settings()) is None
    with caplog.at_level(logging.ERROR):
        assert (
            build_sender(settings(vapid_public_key=keys.public_key, vapid_private_key="x")) is None
        )
    assert "VAPID" in caplog.text
    sender = build_sender(
        settings(
            vapid_public_key=keys.public_key,
            vapid_private_key=keys.private_key.get_secret_value(),
        )
    )
    assert isinstance(sender, WebPushSender)


# --- sending ----------------------------------------------------------------------------------


def _claims(call: dict[str, Any]) -> dict[str, Any]:
    authorization = call["headers"]["Authorization"]  # "vapid t=<jwt>,k=<public key>"
    token = authorization.split("t=", 1)[1].split(",", 1)[0]
    return dict(json.loads(b64decode(token.split(".")[1])))


def test_a_push_is_encrypted_signed_and_carries_urgency_ttl_and_topic(
    keys: VapidKeys, post: FakePost
) -> None:
    result = WebPushSender(keys).send(
        FCM, '{"title": "x"}', urgency="high", ttl=3600, topic="alert-12"
    )
    assert result.outcome == "sent"
    assert result.status_code == 201
    (call,) = post.calls
    assert call["url"] == FCM.endpoint
    headers = call["headers"]
    assert headers["urgency"] == "high"
    assert headers["ttl"] == "3600"
    assert headers["topic"] == "alert-12"
    assert headers["content-encoding"] == "aes128gcm"
    assert keys.public_key in headers["Authorization"]
    assert b'"title"' not in call["data"]  # encrypted
    assert call["timeout"] == webpush.SEND_TIMEOUT_SECONDS
    claims = _claims(call)
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == "mailto:ops@rain.test"


def test_each_push_is_signed_for_its_own_push_service(keys: VapidKeys, post: FakePost) -> None:
    # pywebpush writes "aud" into the claims it is given: a shared dict would keep the first
    # service's audience and every other service would refuse the push.
    sender = WebPushSender(keys)
    sender.send(FCM, "{}", urgency="normal", ttl=60, topic=None)
    sender.send(APPLE, "{}", urgency="normal", ttl=60, topic=None)
    assert [_claims(call)["aud"] for call in post.calls] == [
        "https://fcm.googleapis.com",
        "https://web.push.apple.com",
    ]
    assert "topic" not in post.calls[0]["headers"]


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(404, "gone"), (410, "gone"), (500, "failed"), (429, "failed"), (403, "failed")],
)
def test_push_service_answers_are_classified(
    keys: VapidKeys, post: FakePost, status: int, outcome: str
) -> None:
    post.status_code = status
    result = WebPushSender(keys).send(FCM, "{}", urgency="normal", ttl=60, topic=None)
    assert result.outcome == outcome
    assert result.status_code == status


def test_a_network_failure_is_a_failed_push(
    keys: VapidKeys, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreachable(*_args: object, **_kwargs: object) -> None:
        raise pywebpush.requests.ConnectionError("no route to host")

    monkeypatch.setattr(pywebpush.requests, "post", unreachable)
    result = WebPushSender(keys).send(FCM, "{}", urgency="normal", ttl=60, topic=None)
    assert result.outcome == "failed"
    assert result.status_code is None
    assert result.detail == "ConnectionError"


def test_an_error_without_a_response_is_a_failed_push(
    keys: VapidKeys, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise WebPushException("boom")

    monkeypatch.setattr(webpush, "webpush", refuse)
    result = WebPushSender(keys).send(FCM, "{}", urgency="normal", ttl=60, topic=None)
    assert (result.outcome, result.status_code) == ("failed", None)

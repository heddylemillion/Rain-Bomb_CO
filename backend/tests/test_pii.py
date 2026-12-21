import pytest

from app.core.pii import redact_payload, redact_pii


def test_redacts_email_phone_national_id_line_id_and_account_number() -> None:
    value = (
        "mail me@example.org โทร 0812345678 หรือ +66 81 234 5678 "
        "บัตร 1101700203450 ไลน์: somchai_123 บัญชี 123456789012"
    )

    redacted = redact_pii(value)

    assert "me@example.org" not in redacted
    assert "0812345678" not in redacted
    assert "+66 81 234 5678" not in redacted
    assert "1101700203450" not in redacted
    assert "somchai_123" not in redacted
    assert "123456789012" not in redacted
    assert "[EMAIL]" in redacted
    assert "[PHONE]" in redacted
    assert "[NATIONAL_ID]" in redacted
    assert "[LINE_ID]" in redacted
    assert "[ACCOUNT_NO]" in redacted


def test_redacts_thai_digits_and_preserves_area_codes_and_emergency_numbers() -> None:
    value = "รหัสตำบล 990101 โทร ๐๘๑-๒๓๔-๕๖๗๘ ฉุกเฉิน 191, 1669, 1784"

    redacted = redact_pii(value, emergency_numbers=("191", "1669", "1784"))

    assert "990101" in redacted
    assert "๐๘๑-๒๓๔-๕๖๗๘" not in redacted
    assert "191" in redacted
    assert "1669" in redacted
    assert "1784" in redacted


def test_nested_provider_payload_redacts_text_but_preserves_protocol_ids() -> None:
    payload = {
        "type": "tool_result",
        "tool_use_id": "tool-call-1",
        "content": [{"text": "ติดต่อ 0812345678"}],
    }

    redacted = redact_payload(payload)

    assert redacted["type"] == "tool_result"
    assert redacted["tool_use_id"] == "tool-call-1"
    assert redacted["content"] == [{"text": "ติดต่อ [PHONE]"}]


@pytest.mark.xfail(reason="A LINE ID without a context word cannot be identified reliably")
def test_uncontextualized_line_id_is_not_detected() -> None:
    assert redact_pii("somchai_123") == "[LINE_ID]"

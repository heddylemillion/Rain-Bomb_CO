"""Best-effort redaction for common personal data before persistence or provider calls.

This does not reliably detect ordinary names, unlabelled LINE IDs, unusual spacing,
obfuscated values, or every country-specific phone and account format.
"""

import re
from typing import Any

_DIGITS = "0-9\u0e50-\u0e59"
_TO_ASCII = str.maketrans(
    "\u0e50\u0e51\u0e52\u0e53\u0e54\u0e55\u0e56\u0e57\u0e58\u0e59",
    "0123456789",
)
_EMAIL = re.compile(r"(?<![\w.+-])[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_LINE_ID = re.compile(
    r"(?:\bline(?:\s*id)?|ไลน์(?:ไอดี)?|ไอดีไลน์)\s*[:=]?\s*@?[A-Z0-9._-]{3,30}"
    r"|(?<![\w.+-])@[A-Z0-9._-]{3,30}",
    re.I,
)
_NAME_INTRO = re.compile(
    r"(?:ฉันชื่อ|ผมชื่อ|ดิฉันชื่อ|ชื่อของฉันคือ)\s*[\u0E00-\u0E7F]{2,20}"
    r"|my name is\s+[a-z][a-z'-]{1,30}",
    re.I,
)
_THAI_ID = re.compile(
    rf"(?<![{_DIGITS}])(?:[{_DIGITS}][ -]?){{12}}[{_DIGITS}](?![{_DIGITS}])"
)
_PHONE = re.compile(
    rf"(?<![{_DIGITS}])(?:\+?66|[0\u0e50])(?:[ -]*[{_DIGITS}]){{8,10}}(?![{_DIGITS}])"
)
_ACCOUNT_CONTEXT = re.compile(
    rf"(?:บัญชี|พร้อมเพย์|บัตร)\s*(?:เลขที่|หมายเลข)?\s*[:=]?\s*"
    rf"[{_DIGITS}][{_DIGITS} -]{{2,30}}",
    re.I,
)
_ACCOUNT = re.compile(
    rf"(?<![{_DIGITS}])(?:[{_DIGITS}][ -]?){{9,18}}[{_DIGITS}](?![{_DIGITS}])"
)
_PROTOCOL_KEYS = frozenset({"id", "name", "type", "tool_use_id"})


def _digits(value: str) -> str:
    return "".join(char for char in value.translate(_TO_ASCII) if char.isdigit())


def _is_thai_id(value: str) -> bool:
    digits = _digits(value)
    if len(digits) != 13:
        return False
    weighted_sum = sum(
        int(digit) * weight
        for digit, weight in zip(digits[:12], range(13, 1, -1), strict=True)
    )
    checksum = (11 - weighted_sum % 11) % 10
    return checksum == int(digits[-1])


def _is_thai_phone(value: str) -> bool:
    digits = _digits(value)
    if digits.startswith("66"):
        national = digits[2:]
        return (
            len(national) == 9 and national[0] in "689"
        ) or (len(national) == 8 and national.startswith("2"))
    return (len(digits) == 10 and digits.startswith(("06", "08", "09"))) or (
        len(digits) == 9 and digits.startswith("02")
    )


def _is_emergency_number(value: str, emergency_numbers: tuple[str, ...]) -> bool:
    value_digits = _digits(value)
    return any(value_digits == _digits(number) for number in emergency_numbers)


def redact_pii(value: str, emergency_numbers: tuple[str, ...] = ()) -> str:
    """Redact common email, Thai phone/ID, contextual LINE ID and long-number patterns."""
    value = _EMAIL.sub("[EMAIL]", value)
    value = _LINE_ID.sub("[LINE_ID]", value)
    value = _NAME_INTRO.sub("[NAME]", value)
    value = _THAI_ID.sub(
        lambda match: "[NATIONAL_ID]" if _is_thai_id(match.group()) else match.group(),
        value,
    )
    value = _PHONE.sub(
        lambda match: (
            match.group()
            if _is_emergency_number(match.group(), emergency_numbers)
            or not _is_thai_phone(match.group())
            else "[PHONE]"
        ),
        value,
    )
    value = _ACCOUNT_CONTEXT.sub("[ACCOUNT_NO]", value)
    return _ACCOUNT.sub("[ACCOUNT_NO]", value)


def redact_payload(value: Any, emergency_numbers: tuple[str, ...] = ()) -> Any:
    """Redact every text value in a nested provider payload, preserving protocol keys."""
    if isinstance(value, str):
        return redact_pii(value, emergency_numbers)
    if isinstance(value, list):
        return [redact_payload(item, emergency_numbers) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_payload(item, emergency_numbers) for item in value)
    if isinstance(value, dict):
        return {
            key: (
                item
                if key in _PROTOCOL_KEYS
                else redact_payload(item, emergency_numbers)
            )
            for key, item in value.items()
        }
    return value

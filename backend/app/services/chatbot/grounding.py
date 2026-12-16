"""Validate chatbot numbers and update times against tool results."""

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)
_DIGIT_TRANSLATION = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_NUMBER_PATTERN = re.compile(
    r"(?<![0-9])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
    r"(?:\.[0-9]+)?%?(?![0-9])"
)
_LIST_NUMBER_PATTERN = re.compile(r"(?m)^[ \t]*(?:[-*][ \t]+)?([0-9]+)[.)](?=[ \t])")
_TIMESTAMP_KEYS = frozenset(
    {
        "updated_at_time",
        "observed_at_time",
        "computed_at",
        "observed_at",
        "updated_at",
        "checked_at",
        "created_at",
    }
)


@dataclass(frozen=True)
class ToolFacts:
    numbers: frozenset[str]
    timestamps: tuple[str, ...]
    timestamp_to_append: str | None


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    unsupported_numbers: tuple[str, ...]
    missing_timestamp: bool
    timestamp_to_append: str | None


def _canonical_number(value: str) -> str:
    number = Decimal(value.translate(_DIGIT_TRANSLATION).replace(",", "").rstrip("%"))
    normalized = format(number.normalize(), "f")
    return normalized.rstrip("0").rstrip(".") if "." in normalized else normalized


def extract_numbers(text: str) -> frozenset[str]:
    """Extract normalized Arabic/Thai numbers, ignoring numbered-list prefixes."""
    normalized_text = text.translate(_DIGIT_TRANSLATION)
    list_spans = {match.span(1) for match in _LIST_NUMBER_PATTERN.finditer(normalized_text)}
    return frozenset(
        _canonical_number(match.group())
        for match in _NUMBER_PATTERN.finditer(normalized_text)
        if match.span() not in list_spans
    )


def collect_tool_facts(tool_results: Iterable[Mapping[str, Any]]) -> ToolFacts:
    """Collect numeric facts and timestamp strings from results recorded for this run."""
    numbers: set[str] = set()
    timestamp_candidates: list[tuple[int, str]] = []

    def visit(value: Any, key: str | None = None) -> None:
        if isinstance(value, Mapping):
            for child_key, child_value in value.items():
                visit(child_value, str(child_key))
        elif isinstance(value, (list, tuple)):
            for child_value in value:
                visit(child_value)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float, Decimal)):
            numbers.add(_canonical_number(str(value)))
        elif isinstance(value, str):
            numbers.update(extract_numbers(value))
            if key in _TIMESTAMP_KEYS and value.strip():
                priority = 0 if key.endswith("_time") else 1
                timestamp_candidates.append((priority, value.strip()))

    for result in tool_results:
        visit(result)

    timestamps = tuple(dict.fromkeys(value for _, value in timestamp_candidates))
    preferred = next(
        (value for priority, value in reversed(timestamp_candidates) if priority == 0),
        next((value for _, value in reversed(timestamp_candidates)), None),
    )
    return ToolFacts(frozenset(numbers), timestamps, preferred)


def validate_answer(
    answer: str,
    tool_facts: ToolFacts,
    allowed_numbers: Iterable[str] = (),
) -> ValidationResult:
    """Reject unsupported numbers and require a tool timestamp alongside tool numbers."""
    answer_numbers = extract_numbers(answer)
    allowed = frozenset(number for value in allowed_numbers for number in extract_numbers(value))
    unsupported = tuple(sorted(answer_numbers - tool_facts.numbers - allowed))
    grounded_numbers = answer_numbers & tool_facts.numbers
    normalized_answer = answer.translate(_DIGIT_TRANSLATION)
    has_timestamp = any(
        timestamp.translate(_DIGIT_TRANSLATION) in normalized_answer
        for timestamp in tool_facts.timestamps
    )
    missing_timestamp = bool(grounded_numbers and not has_timestamp)

    if unsupported:
        logger.warning(
            "Chatbot answer contains unsupported numeric tokens; count=%d",
            len(unsupported),
        )

    return ValidationResult(
        valid=not unsupported and not missing_timestamp,
        unsupported_numbers=unsupported,
        missing_timestamp=missing_timestamp,
        timestamp_to_append=tool_facts.timestamp_to_append,
    )

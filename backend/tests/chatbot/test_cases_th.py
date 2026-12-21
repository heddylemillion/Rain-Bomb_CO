from pathlib import Path
from typing import Any

import pytest
import yaml

from app.services.chatbot.agent import TOOLS
from app.services.chatbot.emergency import detect_emergency

CASES_PATH = Path(__file__).with_name("cases_th.yaml")
CATALOG: dict[str, Any] = yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))
CASES: list[dict[str, Any]] = CATALOG["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_thai_chat_cases_have_expected_emergency_routing(case: dict[str, Any]) -> None:
    assert detect_emergency(case["prompt"]) is case["emergency"]


def test_thai_chat_case_catalog_covers_required_topics() -> None:
    categories = {case["category"] for case in CASES}
    tool_names = {tool["name"] for tool in TOOLS}

    assert len(CASES) >= 30
    assert len({case["id"] for case in CASES}) == len(CASES)
    assert {
        "risk",
        "action",
        "emergency",
        "tool_failure",
        "stale",
        "knowledge_shelter",
        "out_of_scope",
    } <= categories
    assert all(set(case["expected_tools"]) <= tool_names for case in CASES)
    assert all(case.get("expected_behavior") for case in CASES)
    assert CATALOG["safety_policy"]["forbidden_phrases"]


@pytest.mark.parametrize("message", ["ช่วยด้วย", "ติดอยู่", "น้ำท่วมถึงคอ"])
def test_emergency_response_matches_required_phrases(message: str) -> None:
    assert detect_emergency(message)

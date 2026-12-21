"""Alert messages come only from data/seed/action_templates_th.yaml; code fills in the tambon
name, the time and the score (CLAUDE.md section 7)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.services.alerts.templates_th import (
    TEMPLATES_PATH,
    TemplateError,
    load_templates,
)

COMPUTED_AT = datetime(2026, 12, 9, 10, 7, tzinfo=UTC)  # 17:07 in Bangkok

VALID = """
review_status: draft
reviewed_by: null
simulated_prefix: "[SIM] "
alerts:
  high:
    general:
      title: "URGENT {area_name}"
      body: "score {score} at {time}"
      actions: ["move up", "follow official notices"]
  medium:
    general:
      title: "ADVANCE {area_name}"
      body: "score {score} at {time}"
      actions: ["prepare"]
test_notification:
  title: "TEST"
  body: "sent at {time}"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "templates.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_shipped_templates_load_and_are_marked_as_a_draft() -> None:
    templates = load_templates(TEMPLATES_PATH)
    # Until an expert has reviewed them (CLAUDE.md section 7, BUILD_PLAN phase 9).
    assert templates.review_status == "draft"
    for tier in ("medium", "high"):
        template = templates.alerts[tier]["general"]
        assert template.title and template.body and template.actions
    assert templates.simulated_prefix.strip()


def test_the_shipped_templates_never_order_an_evacuation() -> None:
    # Iron rule 4 applies to alerts as much as to the chatbot: point to official notices.
    text = TEMPLATES_PATH.read_text(encoding="utf-8")
    assert "อพยพ" not in text
    templates = load_templates(TEMPLATES_PATH)
    for tier in ("medium", "high"):
        template = templates.alerts[tier]["general"]
        assert any("ประกาศทางการ" in line for line in [template.body, *template.actions])


def test_an_alert_message_fills_in_only_the_name_the_time_and_the_score(tmp_path: Path) -> None:
    templates = load_templates(write(tmp_path, VALID))
    message = templates.alert_message(
        "high", area_name="Tambon X", computed_at=COMPUTED_AT, score=87
    )
    assert message.title == "URGENT Tambon X"
    assert message.body == "score 87 at 17:07"  # Bangkok time, HH:MM
    assert message.actions == ("move up", "follow official notices")


def test_the_simulated_label_is_put_in_front_of_title_and_body(tmp_path: Path) -> None:
    templates = load_templates(write(tmp_path, VALID))
    message = templates.alert_message("medium", area_name="X", computed_at=COMPUTED_AT, score=50)
    labelled = templates.labelled(message, is_simulated=True)
    assert labelled.title == "[SIM] ADVANCE X"
    assert labelled.body == "[SIM] score 50 at 17:07"
    assert templates.labelled(message, is_simulated=False) == message


def test_the_test_notification_has_its_own_text(tmp_path: Path) -> None:
    templates = load_templates(write(tmp_path, VALID))
    message = templates.test_message(sent_at=COMPUTED_AT)
    assert (message.title, message.body) == ("TEST", "sent at 17:07")


def test_an_unknown_user_type_falls_back_to_general(tmp_path: Path) -> None:
    templates = load_templates(write(tmp_path, VALID))
    general = templates.alert_message("high", area_name="X", computed_at=COMPUTED_AT, score=1)
    other = templates.alert_message(
        "high", area_name="X", computed_at=COMPUTED_AT, score=1, user_type="farmer"
    )
    assert other == general


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (("{score}", "{phone}"), "phone"),  # only name, time and score may be filled in
        (("{score}", "{score:>5}"), "format"),
        (("{score}", "{score!r}"), "format"),
        (("{score}", "{score"), "brace"),
        (("review_status: draft", "review_status: approved"), "review_status"),
        (('      actions: ["prepare"]\n', ""), None),  # actions are optional ...
    ],
)
def test_templates_with_anything_but_the_allowed_placeholders_are_refused(
    tmp_path: Path, change: tuple[str, str], problem: str | None
) -> None:
    text = VALID.replace(*change, 1)
    if problem is None:
        load_templates(write(tmp_path, text))
        return
    with pytest.raises(TemplateError, match=problem):
        load_templates(write(tmp_path, text))


def test_the_test_notification_may_only_use_the_time(tmp_path: Path) -> None:
    text = VALID.replace('body: "sent at {time}"', 'body: "{area_name}"')
    with pytest.raises(TemplateError, match="area_name"):
        load_templates(write(tmp_path, text))


def test_reviewed_templates_need_a_named_reviewer_and_timezone(tmp_path: Path) -> None:
    reviewed = VALID.replace("review_status: draft", "review_status: reviewed").replace(
        "reviewed_by: null", 'reviewed_by: "Expert"'
    )
    with pytest.raises(TemplateError, match="reviewed_at"):
        load_templates(write(tmp_path, reviewed))

    reviewed = reviewed.replace(
        "reviewed_by: \"Expert\"", 'reviewed_at: "2026-12-10T12:00:00+07:00"\nreviewed_by: "Expert"'
    )
    load_templates(write(tmp_path, reviewed))


@pytest.mark.parametrize("tier", ["medium", "high"])
def test_both_tiers_need_a_general_template(tmp_path: Path, tier: str) -> None:
    other = "high" if tier == "medium" else "medium"
    lines = VALID.split("\n")
    start = lines.index(f"  {tier}:")
    end = (
        lines.index(f"  {other}:")
        if start < lines.index(f"  {other}:")
        else lines.index("test_notification:")
    )
    text = "\n".join(lines[:start] + lines[end:])
    with pytest.raises(TemplateError, match=tier):
        load_templates(write(tmp_path, text))


def test_a_key_given_twice_is_refused(tmp_path: Path) -> None:
    text = VALID.replace('title: "TEST"', 'title: "TEST"\n  title: "AGAIN"')
    with pytest.raises(TemplateError, match="duplicate"):
        load_templates(write(tmp_path, text))


def test_a_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(TemplateError, match="cannot read"):
        load_templates(tmp_path / "nowhere.yaml")

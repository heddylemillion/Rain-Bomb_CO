"""Alert and test-notification texts from data/seed/action_templates_th.yaml.

The texts themselves live only in that file (they must be reviewed by an expert, CLAUDE.md
section 7). Code fills in nothing but the tambon name, the time and the score, and the file
is refused if it asks for anything else.
"""

import string
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.services.alerts.policy import AlertTier

# The risk configuration's loader refuses a key given twice; experts edit this file too.
from app.services.risk_engine.config import _UniqueKeyLoader

# backend/data/seed/action_templates_th.yaml, on the host and in the containers alike.
TEMPLATES_PATH = Path(__file__).resolve().parents[3] / "data" / "seed" / "action_templates_th.yaml"

# Thailand keeps UTC+7 all year (no daylight saving), so a fixed offset needs no tz database.
BANGKOK = timezone(timedelta(hours=7), "Asia/Bangkok")

ALERT_PLACEHOLDERS = frozenset({"area_name", "time", "score"})
TEST_PLACEHOLDERS = frozenset({"time"})
DEFAULT_USER_TYPE = "general"


class TemplateError(ValueError):
    """The templates file is missing, malformed or asks for something code may not fill."""


def _placeholders(text: str) -> set[str]:
    """Names of the {placeholders} in `text`; refuses format specs and conversions."""
    names: set[str] = set()
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as error:
        raise ValueError(f"unbalanced brace in {text!r}: {error}") from None
    for _literal, name, spec, conversion in parsed:
        if name is None:
            continue
        if spec or conversion:
            raise ValueError(f"{{{name}}} must not carry a format spec or conversion in {text!r}")
        names.add(name)
    return names


def _require_only(allowed: frozenset[str], *texts: str) -> None:
    for text in texts:
        unknown = _placeholders(text) - allowed
        if unknown:
            raise ValueError(
                f"placeholder(s) {', '.join(sorted(unknown))} not allowed in {text!r}; "
                f"allowed: {', '.join(sorted(allowed))}"
            )


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


Line = Annotated[str, Field(min_length=1, max_length=200)]


class Template(_Strict):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=400)
    actions: list[Line] = Field(default_factory=list, max_length=10)


class TestTemplate(_Strict):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def _only_the_time(self) -> "TestTemplate":
        _require_only(TEST_PLACEHOLDERS, self.title, self.body)
        return self


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    actions: tuple[str, ...] = ()


def local_time(moment: datetime) -> str:
    """HH:MM in Bangkok."""
    return moment.astimezone(BANGKOK).strftime("%H:%M")


class ActionTemplates(_Strict):
    review_status: Literal["draft", "reviewed"]
    reviewed_by: str | None = Field(default=None, max_length=200)
    reviewed_at: str | None = Field(default=None, max_length=40)
    simulated_prefix: str = Field(min_length=1, max_length=40)
    alerts: dict[AlertTier, dict[str, Template]]
    test_notification: TestTemplate

    @model_validator(mode="after")
    def _complete_and_safe(self) -> "ActionTemplates":
        if self.review_status == "reviewed":
            reviewer = self.reviewed_by
            timestamp = self.reviewed_at
            if not reviewer or not reviewer.strip() or not timestamp:
                raise ValueError("reviewed templates need non-empty reviewed_by and reviewed_at")
            try:
                reviewed_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            except ValueError as error:
                raise ValueError("reviewed_at must be an ISO 8601 timestamp") from error
            if reviewed_at.utcoffset() is None:
                raise ValueError("reviewed_at must include a timezone")
        if self.review_status == "draft" and (self.reviewed_by or self.reviewed_at):
            raise ValueError("draft templates must not claim expert review")
        tiers: tuple[AlertTier, ...] = ("medium", "high")
        for tier in tiers:
            if DEFAULT_USER_TYPE not in self.alerts.get(tier, {}):
                raise ValueError(f"alerts.{tier}.{DEFAULT_USER_TYPE} is required")
        for by_user in self.alerts.values():
            for template in by_user.values():
                _require_only(ALERT_PLACEHOLDERS, template.title, template.body)
                _require_only(frozenset(), *template.actions)
        _require_only(frozenset(), self.simulated_prefix)
        return self

    def alert_message(
        self,
        tier: AlertTier,
        *,
        area_name: str,
        computed_at: datetime,
        score: int,
        user_type: str = DEFAULT_USER_TYPE,
    ) -> Message:
        """The message for an alert, without the simulated label (see `labelled`)."""
        by_user = self.alerts[tier]
        template = by_user.get(user_type, by_user[DEFAULT_USER_TYPE])
        values = {"area_name": area_name, "time": local_time(computed_at), "score": str(score)}
        return Message(
            title=template.title.format(**values),
            body=template.body.format(**values),
            actions=tuple(action.format() for action in template.actions),
        )

    def actions(self, tier: AlertTier, user_type: str = DEFAULT_USER_TYPE) -> tuple[str, ...]:
        by_user = self.alerts[tier]
        template = by_user.get(user_type, by_user[DEFAULT_USER_TYPE])
        return tuple(action.format() for action in template.actions)

    def test_message(self, *, sent_at: datetime) -> Message:
        values = {"time": local_time(sent_at)}
        return Message(
            title=self.test_notification.title.format(**values),
            body=self.test_notification.body.format(**values),
        )

    def labelled(self, message: Message, *, is_simulated: bool) -> Message:
        """The message with the simulated label in front of title and body (iron rule 2)."""
        if not is_simulated:
            return message
        prefix = self.simulated_prefix.format()
        return replace(message, title=prefix + message.title, body=prefix + message.body)


def _describe(error: ValidationError, source: str) -> str:
    problems = []
    for item in error.errors():
        location = ".".join(str(part) for part in item["loc"]) or "(top level)"
        problems.append(f"{location}: {item['msg']}")
    return f"{source}: invalid action templates: " + "; ".join(problems)


def load_templates(path: Path = TEMPLATES_PATH) -> ActionTemplates:
    """Read and validate the templates file. Raises TemplateError."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise TemplateError(f"{path}: cannot read action templates: {error}") from None
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as error:
        raise TemplateError(f"{path}: {error}") from None
    if not isinstance(data, dict):
        raise TemplateError(f"{path}: expected a mapping at the top level")
    try:
        return ActionTemplates.model_validate(data)
    except ValidationError as error:
        raise TemplateError(_describe(error, str(path))) from None


@lru_cache
def get_templates() -> ActionTemplates:
    """The process-wide templates, read once. Restart the process after editing."""
    return load_templates()

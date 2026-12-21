"""Export and import expert sign-off for action_templates_th.yaml."""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from app.services.alerts.templates_th import TEMPLATES_PATH, load_templates

_FIELDS = (
    "template_id",
    "title",
    "body",
    "actions_json",
    "content_sha256",
    "review_status",
    "reviewed_by",
    "reviewed_at",
)


def _template_rows(path: Path) -> dict[str, dict[str, str]]:
    templates = load_templates(path)

    def row(
        template_id: str, title: str, body: str, actions: Iterable[str]
    ) -> dict[str, str]:
        fields = {
            "template_id": template_id,
            "title": title,
            "body": body,
            "actions_json": json.dumps(list(actions), ensure_ascii=False, separators=(",", ":")),
        }
        digest_input = json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return {
            **fields,
            "content_sha256": hashlib.sha256(digest_input).hexdigest(),
        }

    high = templates.alerts["high"]["general"]
    medium = templates.alerts["medium"]["general"]
    test = templates.test_notification
    return {
        "alerts.high.general": row(
            "alerts.high.general", high.title, high.body, high.actions
        ),
        "alerts.medium.general": row(
            "alerts.medium.general", medium.title, medium.body, medium.actions
        ),
        "test_notification": row("test_notification", test.title, test.body, ()),
    }


def export_review_csv(output_path: Path, template_path: Path = TEMPLATES_PATH) -> None:
    """Write a review sheet tied to the exact current template text."""
    rows = _template_rows(template_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=_FIELDS)
        writer.writeheader()
        for row in rows.values():
            writer.writerow(
                {
                    **row,
                    "review_status": "",
                    "reviewed_by": "",
                    "reviewed_at": "",
                }
            )


def _replace_top_level_field(content: str, key: str, value: str) -> tuple[str, int]:
    replacement = f"{key}: {value}"

    def replace(_match: re.Match[str]) -> str:
        return replacement

    return re.subn(rf"(?m)^{re.escape(key)}:.*$", replace, content, count=1)


def _review_signoff(csv_path: Path, template_path: Path) -> tuple[str, str]:
    expected = _template_rows(template_path)
    with csv_path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(_FIELDS):
            raise ValueError(f"CSV columns must be exactly: {', '.join(_FIELDS)}")
        records = list(reader)
    if len(records) != len(expected):
        raise ValueError("CSV must contain exactly one row for every template")
    seen: set[str] = set()
    signoffs: set[tuple[str, str]] = set()
    for record in records:
        if len(record) != len(_FIELDS) or any(
            not isinstance(record[field], str) for field in _FIELDS
        ):
            raise ValueError("every CSV row must include all template and review fields")
        template_id = record["template_id"]
        if template_id in seen or template_id not in expected:
            raise ValueError("CSV template IDs are missing, duplicated or unknown")
        seen.add(template_id)
        for field, value in expected[template_id].items():
            if record[field] != value:
                raise ValueError(f"{template_id} content changed since the review CSV was exported")
        if record["review_status"].strip() != "reviewed":
            raise ValueError("every row must be marked reviewed by an expert")
        reviewer = record["reviewed_by"].strip()
        reviewed_at = record["reviewed_at"].strip()
        if not reviewer or len(reviewer) > 200 or re.search(r"[\x00-\x1f]", reviewer):
            raise ValueError("reviewed_by must be a non-empty name of at most 200 characters")
        try:
            parsed_at = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("reviewed_at must be an ISO 8601 timestamp with timezone") from error
        if parsed_at.utcoffset() is None:
            raise ValueError("reviewed_at must include a timezone")
        signoffs.add((reviewer, reviewed_at))
    if seen != set(expected) or len(signoffs) != 1:
        raise ValueError("all templates must carry the same reviewer and timestamp")
    return next(iter(signoffs))


def import_review_csv(
    csv_path: Path, template_path: Path = TEMPLATES_PATH, *, apply: bool = False
) -> None:
    """Validate expert sign-off; only --apply writes certification metadata to YAML."""
    reviewer, reviewed_at = _review_signoff(csv_path, template_path)
    if not apply:
        return
    content = template_path.read_text(encoding="utf-8")
    replacements = {
        "review_status": "reviewed",
        "reviewed_by": json.dumps(reviewer, ensure_ascii=False),
        "reviewed_at": json.dumps(reviewed_at, ensure_ascii=False),
    }
    updated = content
    for key, value in replacements.items():
        updated, count = _replace_top_level_field(updated, key, value)
        if count != 1:
            raise ValueError(f"template file must contain one top-level {key} field")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=template_path.parent, delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(updated)
    try:
        os.chmod(temporary_path, template_path.stat().st_mode & 0o777)
        load_templates(temporary_path)
        os.replace(temporary_path, template_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="create a CSV for expert review")
    export.add_argument("--output", type=Path, required=True)
    import_command = commands.add_parser("import", help="validate and apply expert sign-off")
    import_command.add_argument("csv_file", type=Path)
    import_command.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            export_review_csv(args.output)
            print(f"Review CSV exported to {args.output}")
        else:
            import_review_csv(args.csv_file, apply=args.apply)
            print(
                "Expert sign-off validated and applied."
                if args.apply
                else "Expert sign-off validated; no files changed. Re-run with --apply to apply."
            )
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import csv
import shutil
from pathlib import Path

import pytest

from app.scripts.review_action_templates import export_review_csv, import_review_csv
from app.services.alerts.templates_th import load_templates


def _sign_csv(path: Path) -> None:
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    for row in rows:
        row["review_status"] = "reviewed"
        row["reviewed_by"] = "Local flood-safety expert"
        row["reviewed_at"] = "2026-12-10T12:00:00+07:00"
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_expert_signoff_requires_apply_and_changes_only_review_metadata(tmp_path: Path) -> None:
    template = tmp_path / "action_templates_th.yaml"
    shutil.copyfile(
        Path(__file__).parents[1] / "data/seed/action_templates_th.yaml", template
    )
    before = template.read_text(encoding="utf-8")
    review_csv = tmp_path / "review.csv"
    export_review_csv(review_csv, template)
    _sign_csv(review_csv)

    import_review_csv(review_csv, template)

    assert template.read_text(encoding="utf-8") == before
    import_review_csv(review_csv, template, apply=True)
    approved = load_templates(template)
    assert approved.review_status == "reviewed"
    assert approved.reviewed_by == "Local flood-safety expert"
    assert approved.reviewed_at == "2026-12-10T12:00:00+07:00"
    assert "review_status: reviewed" in template.read_text(encoding="utf-8")


def test_expert_signoff_rejects_csv_for_stale_template_text(tmp_path: Path) -> None:
    template = tmp_path / "action_templates_th.yaml"
    shutil.copyfile(
        Path(__file__).parents[1] / "data/seed/action_templates_th.yaml", template
    )
    review_csv = tmp_path / "review.csv"
    export_review_csv(review_csv, template)
    _sign_csv(review_csv)
    template.write_text(
        template.read_text(encoding="utf-8").replace("เตือนด่วน", "ข้อความเปลี่ยน"),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="changed since"):
        import_review_csv(review_csv, template, apply=True)


def test_expert_signoff_rejects_incomplete_csv_rows(tmp_path: Path) -> None:
    template = tmp_path / "action_templates_th.yaml"
    shutil.copyfile(
        Path(__file__).parents[1] / "data/seed/action_templates_th.yaml", template
    )
    review_csv = tmp_path / "review.csv"
    export_review_csv(review_csv, template)
    with review_csv.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.reader(source))
    with review_csv.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(rows[0])
        writer.writerow(rows[1][:-1])
        writer.writerows(rows[2:])

    with pytest.raises(ValueError, match="include all"):
        import_review_csv(review_csv, template, apply=True)

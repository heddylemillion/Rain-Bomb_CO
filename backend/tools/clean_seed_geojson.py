"""Clean and validate a seed GeoJSON file against data/seed/README.md and cn_table.csv.

Usage:
    python tools/clean_seed_geojson.py --dry-run
    python tools/clean_seed_geojson.py --real-ids 130801,130802 --dry-run
    python tools/clean_seed_geojson.py
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GEOJSON = BACKEND_ROOT / "data" / "seed" / "pilot_tambon.geojson"
DEFAULT_CN_TABLE = BACKEND_ROOT / "data" / "seed" / "cn_table.csv"

# Allowed feature properties from data/seed/README.md (order preserved for newly added keys).
ALLOWED_PROPERTIES: tuple[str, ...] = (
    "id",
    "name_th",
    "district_th",
    "province_th",
    "land_use",
    "soil_group",
    "elevation_pctile",
    "drain_capacity_mm_hr",
    "bank_height_m",
    "exposure",
    "tide_station_id",
    "canal_station_id",
    "is_simulated",
)
ALLOWED_PROPERTY_SET: frozenset[str] = frozenset(ALLOWED_PROPERTIES)
SOIL_GROUPS: tuple[str, ...] = ("A", "B", "C", "D")
CN_HEADER: list[str] = ["land_use", "soil_group", "cn"]


@dataclass(frozen=True)
class FeatureReport:
    """Per-feature result from cleaning and validating a GeoJSON Feature."""

    index: int
    feature_id: Any
    name_th: str
    removed_columns: list[str]
    is_simulated: bool
    simulated_note: str | None
    real_warnings: list[str]
    land_use: Any
    soil_group: Any
    cn_value: int | None
    cn_error: str | None


def load_cn_table(path: Path) -> tuple[dict[tuple[str, str], int], list[str]]:
    """Read cn_table.csv (UTF-8) and return lookup map plus sorted land_use options."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != CN_HEADER:
                raise ValueError(f"{path}: header must be {','.join(CN_HEADER)}")
            table: dict[tuple[str, str], int] = {}
            land_uses: set[str] = set()
            for line_no, row in enumerate(reader, start=2):
                land_use = (row["land_use"] or "").strip()
                soil_group = (row["soil_group"] or "").strip()
                try:
                    cn = int(row["cn"] or "")
                except ValueError:
                    cn = 0
                if not land_use or soil_group not in SOIL_GROUPS or not 0 < cn <= 100:
                    raise ValueError(
                        f"{path} line {line_no}: invalid row "
                        f"({land_use!r}, {soil_group!r}, {row['cn']!r})"
                    )
                table[(land_use, soil_group)] = cn
                land_uses.add(land_use)
    except OSError as error:
        raise ValueError(f"cannot read {path}: {error.strerror}") from error
    if not table:
        raise ValueError(f"{path}: table has no rows")
    return table, sorted(land_uses)


def parse_real_ids(raw_args: Sequence[str] | None) -> set[int]:
    """Parse comma-separated integer IDs passed via --real-ids."""
    if not raw_args:
        return set()
    real_ids: set[int] = set()
    for raw in raw_args:
        for token in raw.split(","):
            item = token.strip()
            if not item:
                continue
            try:
                real_ids.add(int(item))
            except ValueError as error:
                raise ValueError(f"invalid integer id in --real-ids: {item!r}") from error
    return real_ids


def _placeholder_warnings(props: dict[str, Any]) -> list[str]:
    """Return reasons why a feature marked as real still looks like placeholder data."""
    warnings: list[str] = []
    name_th = props.get("name_th")
    district_th = props.get("district_th")
    province_th = props.get("province_th")

    if isinstance(district_th, str) and district_th.strip().upper() == "TODO":
        warnings.append('district_th เป็น "TODO"')
    if isinstance(name_th, str) and name_th.strip().startswith("พื้นที่ทดสอบ"):
        warnings.append('name_th ขึ้นต้นด้วย "พื้นที่ทดสอบ"')
    for field_name, val in (
        ("name_th", name_th),
        ("district_th", district_th),
        ("province_th", province_th),
    ):
        if isinstance(val, str) and "สมมติ" in val:
            warnings.append(f'{field_name} มีคำว่า "สมมติ"')
    if props.get("tide_station_id") is None and props.get("canal_station_id") is None:
        warnings.append("tide_station_id และ canal_station_id เป็น null ทั้งคู่")
    return warnings


def clean_feature(
    feature: dict[str, Any],
    index: int,
    real_ids: set[int],
    cn_table: dict[tuple[str, str], int],
) -> tuple[dict[str, Any], FeatureReport]:
    """Clean one GeoJSON feature without mutating its geometry or root CRS."""
    raw_props = feature.get("properties")
    if not isinstance(raw_props, dict):
        raise ValueError(f"feature #{index}: 'properties' must be a JSON object")

    feature_id = raw_props.get("id")
    raw_name = raw_props.get("name_th")
    name_th = raw_name if isinstance(raw_name, str) and raw_name else "(ไม่มีชื่อ)"

    # Job 1: Drop any property not listed in data/seed/README.md.
    removed_columns = [key for key in raw_props if key not in ALLOWED_PROPERTY_SET]
    cleaned_props: dict[str, Any] = {
        key: value for key, value in raw_props.items() if key in ALLOWED_PROPERTY_SET
    }

    # Job 2: Enforce boolean is_simulated; only --real-ids may become False.
    is_valid_int_id = isinstance(feature_id, int) and not isinstance(feature_id, bool)
    orig_sim = raw_props.get("is_simulated")
    simulated_note: str | None = None
    real_warnings: list[str] = []

    if is_valid_int_id and feature_id in real_ids:
        real_warnings = _placeholder_warnings(cleaned_props)
        cleaned_props["is_simulated"] = False
        if orig_sim is not False:
            simulated_note = f"ตั้งเป็น false ตาม --real-ids (เดิม: {orig_sim!r})"
    else:
        cleaned_props["is_simulated"] = True
        if "is_simulated" not in raw_props:
            simulated_note = "ไม่มีฟิลด์ is_simulated -> ใส่ค่าเริ่มต้น true"
        elif not isinstance(orig_sim, bool):
            simulated_note = f"ค่าเดิมไม่ใช่ boolean ({orig_sim!r}) -> ตั้งเป็น true"
        elif orig_sim is False:
            simulated_note = "ไม่ได้ระบุใน --real-ids -> บังคับเป็น true เพื่อความปลอดภัย"

    # Job 3: Validate soil_group and (land_use, soil_group) against cn_table.csv.
    land_use = cleaned_props.get("land_use")
    soil_group = cleaned_props.get("soil_group")
    cn_value: int | None = None
    cn_error: str | None = None

    if not isinstance(soil_group, str) or soil_group not in SOIL_GROUPS:
        cn_error = (
            f"soil_group={soil_group!r} ไม่ถูกต้อง (ต้องเป็นหนึ่งใน {', '.join(SOIL_GROUPS)})"
        )
    elif not isinstance(land_use, str) or (land_use, soil_group) not in cn_table:
        cn_error = (
            f"ไม่พบคู่ (land_use={land_use!r}, soil_group={soil_group!r}) ใน cn_table.csv"
        )
    else:
        cn_value = cn_table[(land_use, soil_group)]

    cleaned_feature = dict(feature)
    cleaned_feature["properties"] = cleaned_props

    report = FeatureReport(
        index=index,
        feature_id=feature_id,
        name_th=name_th,
        removed_columns=removed_columns,
        is_simulated=cleaned_props["is_simulated"],
        simulated_note=simulated_note,
        real_warnings=real_warnings,
        land_use=land_use,
        soil_group=soil_group,
        cn_value=cn_value,
        cn_error=cn_error,
    )
    return cleaned_feature, report


def _format_table(reports: Sequence[FeatureReport]) -> str:
    """Render a compact Markdown summary table for every feature."""
    lines = [
        "| id | name_th | คอลัมน์ที่ลบ | is_simulated | ผลตรวจ cn |",
        "|---|---|---|---|---|",
    ]
    for item in reports:
        removed_str = ", ".join(item.removed_columns) if item.removed_columns else "-"
        sim_str = "true" if item.is_simulated else "false"
        if item.cn_error is None:
            cn_str = f"ผ่าน (cn={item.cn_value}: {item.land_use}/{item.soil_group})"
        else:
            cn_str = f"ไม่ผ่าน ({item.cn_error})"
        lines.append(
            f"| {item.feature_id} | {item.name_th} | {removed_str} | {sim_str} | {cn_str} |"
        )
    return "\n".join(lines)


def _render_diff(original_text: str, cleaned_text: str, label: str) -> str:
    """Build a unified diff between original and cleaned GeoJSON text."""
    if original_text == cleaned_text:
        return "(ไม่มีการเปลี่ยนแปลงในเนื้อหาไฟล์)"
    diff_lines = difflib.unified_diff(
        original_text.splitlines(keepends=True),
        cleaned_text.splitlines(keepends=True),
        fromfile=f"{label} (before)",
        tofile=f"{label} (after)",
    )
    return "".join(diff_lines)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Clean and validate pilot_tambon.geojson against data/seed/README.md "
            "and data/seed/cn_table.csv."
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_GEOJSON,
        help=f"Input GeoJSON file (default: {DEFAULT_GEOJSON})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output GeoJSON file (default: overwrite --input unless --dry-run is set)",
    )
    parser.add_argument(
        "--cn-table",
        type=Path,
        default=DEFAULT_CN_TABLE,
        help=f"Path to cn_table.csv (default: {DEFAULT_CN_TABLE})",
    )
    parser.add_argument(
        "--real-ids",
        action="append",
        default=None,
        help="Comma-separated tambon IDs allowed to have is_simulated=false (e.g. 130802,130801)",
    )
    parser.add_argument(
        "--confirm-real",
        action="store_true",
        help="Allow writing is_simulated=false even when placeholder warnings are triggered",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview summary, warnings, and diff without writing any file",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for CLI execution."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        real_ids = parse_real_ids(args.real_ids)
        cn_table, available_land_uses = load_cn_table(args.cn_table)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    input_path: Path = args.input
    output_path: Path = args.output if args.output is not None else input_path

    try:
        original_text = input_path.read_text(encoding="utf-8-sig")
        document = json.loads(original_text)
    except OSError as error:
        print(f"ERROR: cannot read {input_path}: {error.strerror}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as error:
        print(f"ERROR: {input_path} is not valid JSON: {error}", file=sys.stderr)
        return 1

    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        print(f"ERROR: {input_path} must be a GeoJSON FeatureCollection", file=sys.stderr)
        return 1
    features = document.get("features")
    if not isinstance(features, list) or not features:
        print(f"ERROR: {input_path} must contain a non-empty 'features' list", file=sys.stderr)
        return 1

    cleaned_features: list[dict[str, Any]] = []
    reports: list[FeatureReport] = []
    seen_ids: set[int] = set()

    for idx, feature in enumerate(features, start=1):
        if not isinstance(feature, dict):
            print(f"ERROR: feature #{idx} must be a JSON object", file=sys.stderr)
            return 1
        try:
            cleaned_feature, report = clean_feature(feature, idx, real_ids, cn_table)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
        cleaned_features.append(cleaned_feature)
        reports.append(report)
        if isinstance(report.feature_id, int) and not isinstance(report.feature_id, bool):
            seen_ids.add(report.feature_id)

    cleaned_doc = dict(document)
    cleaned_doc["features"] = cleaned_features
    cleaned_text = json.dumps(cleaned_doc, ensure_ascii=False, indent=2)
    if original_text.endswith("\n"):
        cleaned_text += "\n"

    # 1. Per-feature summary table
    print("=== สรุปผลการตรวจสอบราย feature ===")
    print(_format_table(reports))
    print()

    # Removed columns breakdown
    removed_any = [r for r in reports if r.removed_columns]
    if removed_any:
        print("=== คอลัมน์ส่วนเกินที่ถูกลบ ===")
        for item in removed_any:
            print(f"- id={item.feature_id} ({item.name_th}): {', '.join(item.removed_columns)}")
    else:
        print("=== คอลัมน์ส่วนเกินที่ถูกลบ ===")
        print("- ไม่มีคอลัมน์ส่วนเกิน")
    print()

    # is_simulated summary + notes/warnings
    true_ids = [f"{r.feature_id} ({r.name_th})" for r in reports if r.is_simulated]
    false_ids = [f"{r.feature_id} ({r.name_th})" for r in reports if not r.is_simulated]
    print("=== สรุปค่า is_simulated ===")
    print(f"- true  ({len(true_ids)}): {', '.join(true_ids) if true_ids else '-'}")
    print(f"- false ({len(false_ids)}): {', '.join(false_ids) if false_ids else '-'}")
    for item in reports:
        if item.simulated_note:
            print(f"  * หมายเหตุ id={item.feature_id}: {item.simulated_note}")
    print()

    unknown_real_ids = sorted(real_ids - seen_ids)
    if unknown_real_ids:
        print(
            f"WARNING: --real-ids มีรหัสที่ไม่พบในไฟล์: {', '.join(map(str, unknown_real_ids))}",
            file=sys.stderr,
        )

    placeholder_hits = [r for r in reports if r.real_warnings]
    if placeholder_hits:
        print("=== คำเตือน: feature ที่ระบุใน --real-ids ยังมีค่าที่ดูเป็นค่าชั่วคราว ===")
        for item in placeholder_hits:
            reasons = "; ".join(item.real_warnings)
            print(f"- WARNING id={item.feature_id} ({item.name_th}): {reasons}")
        print()

    # Job 3 check: stop and report if any CN check failed.
    cn_failures = [r for r in reports if r.cn_error is not None]
    if cn_failures:
        print("=== ข้อผิดพลาด: ตรวจ land_use / soil_group ไม่ผ่าน ===", file=sys.stderr)
        for item in cn_failures:
            print(
                f"- id={item.feature_id} ({item.name_th}): "
                f"land_use={item.land_use!r}, soil_group={item.soil_group!r} -> {item.cn_error}",
                file=sys.stderr,
            )
        print(
            f"ค่า land_use ที่มีใน {args.cn_table.name}: {', '.join(available_land_uses)}",
            file=sys.stderr,
        )
        print("หยุดทำงานโดยไม่เขียนไฟล์", file=sys.stderr)
        return 1

    # 2. Diff
    print("=== Diff (ไฟล์เดิม -> ไฟล์ที่ทำความสะอาดแล้ว) ===")
    print(_render_diff(original_text, cleaned_text, str(input_path)))
    print()

    if args.dry_run:
        print("[dry-run] ไม่ได้เขียนทับไฟล์ใด ๆ")
        return 0

    if placeholder_hits and not args.confirm_real:
        print(
            "ERROR: พบคำเตือนสำหรับ --real-ids กรุณายืนยันก่อนเขียนทับ "
            "(หรือส่ง --confirm-real หากตรวจสอบแล้ว)",
            file=sys.stderr,
        )
        return 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(cleaned_text, encoding="utf-8")
    print(f"เขียนไฟล์เรียบร้อยแล้ว: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKUP_SCRIPT = REPO_ROOT / "backend/scripts/backup_db.sh"
RESTORE_SCRIPT = REPO_ROOT / "backend/scripts/restore_db.sh"


def _executable(path: Path, contents: str) -> None:
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


def _fake_postgres_tools(directory: Path, marker: Path) -> None:
    (directory / "identity.txt").write_text("test-only identity", encoding="utf-8")
    _executable(
        directory / "pg_dump",
        """#!/bin/sh
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-f" ]; then
    printf 'synthetic archive fixture' > "$2"
    exit 0
  fi
  shift
done
exit 2
""",
    )
    _executable(
        directory / "pg_restore",
        f"""#!/bin/sh
if [ "$1" = "--list" ]; then
  exit 0
fi
printf 'restore invoked\\n' >> "{marker}"
exit 0
""",
    )
    _executable(
        directory / "age",
        """#!/usr/bin/env python3
import base64
import sys
from pathlib import Path

args = sys.argv[1:]
output = Path(args[args.index("--output") + 1])
source = Path(args[-1])
data = source.read_bytes()
output.write_bytes(base64.b64encode(data) if args[0] == "--encrypt" else base64.b64decode(data))
""",
    )


def _fixture_scripts(directory: Path) -> tuple[Path, Path, Path]:
    repo = directory / "project"
    scripts = repo / "backend/scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(BACKUP_SCRIPT, scripts / "backup_db.sh")
    shutil.copyfile(RESTORE_SCRIPT, scripts / "restore_db.sh")
    (repo / "docker-compose.yml").write_text("", encoding="utf-8")
    return repo, scripts / "backup_db.sh", scripts / "restore_db.sh"


def _run(script: Path, args: list[str], fake_bin: Path) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "POSTGRES_USER": "fixture",
        "POSTGRES_PASSWORD": "fixture-only",
        "POSTGRES_DB": "rainburst_fixture",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "BACKUP_AGE_RECIPIENT": "age1test-only-recipient",
        "BACKUP_AGE_IDENTITY": str(fake_bin / "identity.txt"),
    }
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=script.parents[2],
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def test_backup_emits_dump_checksum_manifest_and_restores_with_fake_tools(
    tmp_path: Path,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _, backup_script, restore_script = _fixture_scripts(tmp_path)
    restore_marker = tmp_path / "restore-called"
    _fake_postgres_tools(fake_bin, restore_marker)
    output = tmp_path / "backups"

    result = _run(
        backup_script,
        ["--mode", "local", "--out-dir", str(output), "--keep-days", "14"],
        fake_bin,
    )

    assert result.returncode == 0, result.stderr
    (dump_file,) = output.glob("*.dump.age")
    manifest_path = Path(f"{dump_file}.manifest.json")
    checksum_path = Path(f"{dump_file}.sha256")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(dump_file.read_bytes()).hexdigest()
    assert manifest["format"] == "postgresql-custom"
    assert manifest["dump_file"] == dump_file.name
    assert manifest["size_bytes"] == dump_file.stat().st_size
    assert manifest["sha256"] == digest
    assert manifest["encrypted"] is True
    assert b"synthetic archive fixture" not in dump_file.read_bytes()
    assert checksum_path.read_text(encoding="utf-8").strip() == f"{digest}  {dump_file.name}"

    restored = _run(
        restore_script,
        [str(dump_file), "--confirm", "--mode", "local"],
        fake_bin,
    )
    assert restored.returncode == 0, restored.stderr
    assert restore_marker.exists()


def test_restore_rejects_a_manifest_mismatch_before_restore(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _, _, restore_script = _fixture_scripts(tmp_path)
    marker = tmp_path / "restore-called"
    _fake_postgres_tools(fake_bin, marker)
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    dump_file = backup_dir / "fixture.dump.age"
    dump_file.write_bytes(b"synthetic archive fixture")
    digest = hashlib.sha256(dump_file.read_bytes()).hexdigest()
    Path(f"{dump_file}.sha256").write_text(
        f"{digest}  {dump_file.name}\n", encoding="utf-8"
    )
    Path(f"{dump_file}.manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "format": "postgresql-custom",
                "dump_file": dump_file.name,
                "encrypted": True,
                "size_bytes": dump_file.stat().st_size,
                "sha256": "0" * 64,
            }
        ),
        encoding="utf-8",
    )

    result = _run(
        restore_script,
        [str(dump_file), "--confirm", "--mode", "local"],
        fake_bin,
    )

    assert result.returncode != 0
    assert "manifest does not match" in result.stderr
    assert not marker.exists()

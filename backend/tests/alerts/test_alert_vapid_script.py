import io
import subprocess
import sys
from pathlib import Path

from app.scripts.generate_vapid import main
from app.services.alerts.webpush import public_key_from_private

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _values(text: str) -> dict[str, str]:
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    return dict(line.split("=", 1) for line in lines)


def test_it_prints_a_matching_pair_as_env_lines() -> None:
    out = io.StringIO()
    assert main(out) == 0
    values = _values(out.getvalue())
    assert set(values) == {"VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"}
    assert public_key_from_private(values["VAPID_PRIVATE_KEY"]) == values["VAPID_PUBLIC_KEY"]


def test_it_runs_as_a_module_and_writes_no_file(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.scripts.generate_vapid"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "", "PYTHONPATH": str(BACKEND_DIR), "HOME": str(tmp_path)},
    )
    assert result.returncode == 0, result.stderr
    assert set(_values(result.stdout)) == {"VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"}
    assert list(tmp_path.iterdir()) == []

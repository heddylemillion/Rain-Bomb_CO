import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_worker_idles_then_exits_zero_on_sigterm() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.workers.scheduler"],
        cwd=BACKEND_DIR,
        env={**os.environ, "LOG_LEVEL": "INFO"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    watchdog = threading.Timer(15, proc.kill)  # a silent worker must fail, not hang
    watchdog.start()
    try:
        assert proc.stdout is not None
        lines: list[str] = []
        for line in proc.stdout:
            lines.append(line)
            if "worker started" in line:
                time.sleep(0.5)
                assert proc.poll() is None  # it idles instead of exiting
                proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=10) == 0
        assert any("worker stopped" in line for line in lines)
        # Logged under the module's real name, not "__main__", so that settings applied
        # to the "app" logger tree reach the worker too.
        assert any("app.workers.scheduler worker started" in line for line in lines)
    finally:
        watchdog.cancel()
        proc.kill()

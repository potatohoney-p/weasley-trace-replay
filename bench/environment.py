"""Run provenance: date, commit, working-tree state, interpreter and host.

No path, user name or host name is recorded.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# The benchmark's own outputs do not make a run "dirty".
GENERATED = ("bench/RESULTS.md", "bench/results/")


def _git(*args: str) -> str | None:
    try:
        completed = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                                   timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def git_state() -> dict:
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=all")
    if commit is None or status is None:
        return {"commit": "unknown", "dirty": None, "changed_paths": []}
    changed = sorted({line[3:] for line in status.splitlines()
                      if line[3:] and not line[3:].startswith(GENERATED)})
    return {"commit": commit.strip(), "dirty": bool(changed), "changed_paths": changed}


def cpu_model() -> str:
    try:
        if sys.platform == "darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                  text=True, check=True, timeout=10).stdout.strip()
        if sys.platform.startswith("linux"):
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return platform.processor() or "unknown"


def load_average() -> list[float] | None:
    try:
        return [round(value, 2) for value in os.getloadavg()]
    except (AttributeError, OSError):
        return None


def host() -> dict:
    return {"system": platform.system(), "release": platform.release(),
            "os_version": platform.mac_ver()[0] or platform.version(), "machine": platform.machine(),
            "cpu_model": cpu_model(), "logical_cpus": os.cpu_count(),
            "python": platform.python_version(), "implementation": platform.python_implementation(),
            "python_compiler": platform.python_compiler()}


def provenance(command: str, seed: int) -> dict:
    return {"generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "command": command, "seed": seed, "git": git_state(), "host": host(),
            "load_average_at_start": load_average()}

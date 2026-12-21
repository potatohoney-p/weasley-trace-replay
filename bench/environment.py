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
    # Git writes paths as UTF-8 bytes; the locale encoding (cp1252 on Windows)
    # would misread them.
    try:
        completed = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def changed_paths(porcelain: str) -> list[str]:
    """Every path in ``git status --porcelain=v1 -z`` output.

    Entries are ``XY PATH``, separated by NUL and never quoted. A rename or copy
    (``R`` or ``C`` in XY) is followed by one more field, the original path,
    which has no XY prefix.
    """
    fields = porcelain.split("\0")
    paths = []
    index = 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if "R" in entry[:2] or "C" in entry[:2]:
            if index < len(fields) and fields[index]:
                paths.append(fields[index])
            index += 1
    return paths


def git_state() -> dict:
    """HEAD and every changed path other than the benchmark's own outputs.

    Both sides of a rename count, so moving a source file into or out of
    ``bench/results/`` makes the tree dirty.
    """
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain=v1", "-z", "--untracked-files=all")
    if commit is None or status is None:
        return {"commit": "unknown", "dirty": None, "changed_paths": []}
    changed = sorted({path for path in changed_paths(status) if not path.startswith(GENERATED)})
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

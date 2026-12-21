"""Same input, same output: repeated in-process runs and fresh CLI processes.

In-process checks replay each input several times and hash the canonical
report. Process checks run the installed-or-checkout CLI in fresh interpreters
with different ``PYTHONHASHSEED`` values (including ``random``), hash stdout
after normalizing line endings (Windows prints CRLF), and compare it with the
library's own rendering of the same report. Inputs are the bundled synthetic
examples and generated synthetic traces written to a temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from weasley_trace_replay import compare, read_events, replay

from demos.scaling import Workload, events as scaling_events

from .traces import base, jsonl

ROOT = Path(__file__).resolve().parents[1]
HASH_SEEDS = ("0", "1", "4242", "random")
IN_PROCESS_REPEATS = 5


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _report_sha(report: dict) -> str:
    return _sha(json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def _rendered(result: dict) -> str:
    """What the CLI prints for a JSON result (see weasley_trace_replay/__main__.py)."""
    return json.dumps(result, sort_keys=True, indent=2) + "\n"


def _cli(args: list[str], hash_seed: str, cwd: Path) -> tuple[int, str]:
    env = dict(os.environ, PYTHONHASHSEED=hash_seed)
    completed = subprocess.run([sys.executable, "-m", "weasley_trace_replay", *args], cwd=cwd, env=env,
                               capture_output=True, timeout=120, check=False)
    return completed.returncode, completed.stdout.decode("utf-8").replace("\r\n", "\n")


def run() -> dict:
    """Return deterministic evidence only: counts, exit codes and hashes."""
    with tempfile.TemporaryDirectory(prefix="weasley-bench-") as directory:
        temp = Path(directory)
        generated = {
            "bench-base-00.jsonl": jsonl(base(0).trace()),
            "scaling-2050-events.jsonl": jsonl(scaling_events(Workload(64))),
        }
        for name, data in generated.items():
            (temp / name).write_bytes(data)
        inputs = {
            "examples/completed.jsonl": (ROOT / "examples" / "completed.jsonl", False),
            "examples/interrupted.jsonl": (ROOT / "examples" / "interrupted.jsonl", True),
            **{f"generated/{name}": (temp / name, False) for name in generated},
        }
        in_process = []
        for label, (path, partial) in inputs.items():
            hashes = {_report_sha(replay(read_events(path), allow_partial=partial))
                      for _ in range(IN_PROCESS_REPEATS)}
            in_process.append({"input": label, "allow_partial": partial, "runs": IN_PROCESS_REPEATS,
                               "distinct_report_sha256": sorted(hashes)})

        commands = []
        for label, (path, partial) in inputs.items():
            args = ["replay", str(path)] + (["--allow-partial"] if partial else [])
            expected = _rendered(replay(read_events(path), allow_partial=partial))
            commands.append((f"replay {label}" + (" --allow-partial" if partial else ""), args, expected, 0))
        left = replay(read_events(ROOT / "examples" / "completed.jsonl"))
        right = replay(read_events(ROOT / "examples" / "drift.jsonl"))
        commands.append(("diff examples/completed.jsonl examples/drift.jsonl",
                         ["diff", str(ROOT / "examples" / "completed.jsonl"), str(ROOT / "examples" / "drift.jsonl")],
                         _rendered(compare(left, right)), 1))
        processes = []
        for label, args, expected, expected_exit in commands:
            outputs, codes = set(), []
            for hash_seed in HASH_SEEDS:
                code, stdout = _cli(args, hash_seed, ROOT)
                codes.append(code)
                outputs.add(_sha(stdout.encode("utf-8")))
            processes.append({
                "command": label, "pythonhashseed": list(HASH_SEEDS), "exit_codes": codes,
                "expected_exit_code": expected_exit,
                "distinct_stdout_sha256": sorted(outputs),
                "matches_library_rendering": outputs == {_sha(expected.encode("utf-8"))},
            })
    passed = (all(len(item["distinct_report_sha256"]) == 1 for item in in_process)
              and all(len(item["distinct_stdout_sha256"]) == 1 and item["matches_library_rendering"]
                      and set(item["exit_codes"]) == {item["expected_exit_code"]} for item in processes))
    return {"passed": passed, "in_process": in_process, "fresh_processes": processes}

"""Run one replay evaluator in several source trees and summarize the samples.

Synthetic workloads only; this is not a runtime, model or production benchmark.
Each tree is a checkout of one commit (for example made with `git worktree add`)
that contains the evaluator. The driver runs the evaluator found in each tree
(`demos.scaling` or `demos.history_storage`) in a fresh interpreter with the
tree as working directory, so each tree measures its own library code. A tree
whose commit predates the evaluator needs the evaluator file copied in; it is
then reported as dirty, with the added file listed.

Protocol: one warmup pass per tree (`--repeats 1`) is run first and discarded;
then `--passes` measured passes run, alternating the tree order (forward,
reverse, ...) so slow drift in host load does not favour one tree. Each
evaluator sample is itself a fresh worker process whose imports and fixture
construction happen before the timed region. Every evaluator output must report
`passed`, and all trees must produce the same trace and report fingerprints.

Run from the repository root, for example:

    python -m experiments.perf_compare scaling --tree before=../tree-4a9fe77 \\
        --tree current=. --passes 2 --repeats 5 --raw-dir ../perf-out/raw \\
        --output ../perf-out/summary.json

Write the outputs outside every measured tree: each comparison records the
trees' `git status` first, so files left inside a tree mark it as dirty in the
next comparison.

Tree paths are not written to the output; trees are identified by label, commit,
working-tree status and the evaluator's own source hashes.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import time

BENCHMARKS = {
    # name: (module, {column label: (group path, metric)})
    "scaling": ("demos.scaling", {
        "Replay ms": ("replay", "elapsed_ns"),
        "Verified resume ms": ("verified_resume", "elapsed_ns"),
        "Replay peak KiB": ("replay", "peak_traced_bytes"),
        "Verified resume peak KiB": ("verified_resume", "peak_traced_bytes"),
    }),
    "history_storage": ("demos.history_storage", {
        "Memory append ms": ("memory/append_time", "elapsed_ns"),
        "SQLite append ms": ("sqlite/append_time", "elapsed_ns"),
        "Memory append peak KiB": ("memory/append_allocations", "peak_traced_bytes"),
        "SQLite append peak KiB": ("sqlite/append_allocations", "peak_traced_bytes"),
        "Memory report peak KiB": ("memory/report_allocations", "peak_traced_bytes"),
        "SQLite report peak KiB": ("sqlite/report_allocations", "peak_traced_bytes"),
        "Database KiB": ("sqlite/append_time", "database_bytes"),
    }),
}


class CompareError(ValueError):
    """A tree, evaluator run or cross-tree parity check failed."""


def parse_tree(text: str) -> tuple[str, Path]:
    label, separator, path = text.partition("=")
    if not separator or not label or not path or not label.replace("-", "").isalnum():
        raise argparse.ArgumentTypeError("expected LABEL=PATH with an alphanumeric label")
    return label, Path(path)


def summarize(values: list[int | float]) -> dict:
    """Median and spread of raw samples; quartiles use the inclusive method."""
    if not values:
        raise CompareError("no samples")
    ordered = sorted(values)
    if len(ordered) > 1:
        q1, _, q3 = statistics.quantiles(ordered, n=4, method="inclusive")
    else:
        q1 = q3 = ordered[0]
    return {"n": len(ordered), "median": statistics.median(ordered), "min": ordered[0],
            "max": ordered[-1], "q1": q1, "q3": q3}


def series(output: dict) -> dict:
    """Map (events, group, metric) to raw sample lists for either evaluator."""
    found = {}
    for case in output["cases"]:
        events = case["events"]
        if "operations" in case:  # demos.scaling
            for operation, samples in case["operations"].items():
                for metric in ("elapsed_ns", "peak_traced_bytes", "retained_traced_bytes"):
                    found[(events, operation, metric)] = list(samples[metric])
        else:  # demos.history_storage
            for backend, passes in case["backends"].items():
                for measurement, result in passes.items():
                    for metric in result["samples"][0]:
                        if metric in ("elapsed_ns", "peak_traced_bytes", "retained_traced_bytes",
                                      "database_bytes", "sidecar_bytes"):
                            found[(events, f"{backend}/{measurement}", metric)] = [
                                sample[metric] for sample in result["samples"]]
    return found


def fingerprints(output: dict) -> list:
    if output.get("passed") is not True:
        raise CompareError("evaluator did not pass")
    return [(case["events"], case["trace_sha256"], case["report_sha256"]) for case in output["cases"]]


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


def host() -> dict:
    mac = platform.mac_ver()[0]
    return {"system": platform.system(), "release": platform.release(),
            "os_version": mac or platform.version(), "machine": platform.machine(),
            "cpu_model": cpu_model(), "logical_cpus": os.cpu_count(),
            "python": platform.python_version(), "implementation": platform.python_implementation(),
            "python_compiler": platform.python_compiler(), "sqlite": sqlite3.sqlite_version}


def tree_identity(path: Path) -> dict:
    def git(*args):
        return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True,
                              check=True, timeout=60).stdout
    changes = git("status", "--porcelain", "--untracked-files=all").splitlines()
    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(changes), "changes": changes}


def load_average():
    try:
        return [round(value, 2) for value in os.getloadavg()]
    except (AttributeError, OSError):
        return None


def run_evaluator(path: Path, module: str, arguments: list[str], timeout: int) -> tuple[dict, str]:
    completed = subprocess.run([sys.executable, "-m", module, *arguments], cwd=path,
                               env=dict(os.environ, PYTHONHASHSEED="0"), capture_output=True,
                               text=True, encoding="utf-8", timeout=timeout, check=False)
    if completed.returncode != 0:
        raise CompareError(f"{module} failed with exit {completed.returncode}")
    return json.loads(completed.stdout), completed.stdout


def compare(benchmark: str, trees: list[tuple[str, Path]], *, passes: int, repeats: int,
            rounds: list[int], timeout: int, raw_dir: Path | None) -> dict:
    module, _ = BENCHMARKS[benchmark]
    labels = [label for label, _ in trees]
    if len(set(labels)) != len(labels) or passes < 1 or repeats < 1 or not rounds:
        raise CompareError("invalid comparison configuration")
    common = ["--rounds", *map(str, rounds)]
    if raw_dir is not None:
        raw_dir.mkdir(parents=True, exist_ok=True)
    identities = {label: tree_identity(path) for label, path in trees}
    runs, samples, expected = [], {label: {} for label in labels}, None

    def execute(label, path, pass_name, count):
        nonlocal expected
        arguments = [*common, "--repeats", str(count)]
        load_before, started = load_average(), time.monotonic()
        output, raw = run_evaluator(path, module, arguments, timeout)
        prints = fingerprints(output)
        if expected is None:
            expected = prints
        elif prints != expected:
            raise CompareError("trees disagree on trace or report fingerprints")
        if raw_dir is not None:
            (raw_dir / f"{benchmark}-{label}-{pass_name}.json").write_text(raw, encoding="utf-8")
        runs.append({"tree": label, "pass": pass_name, "command": f"python -m {module} " + " ".join(arguments),
                     "recorded_at_utc": output["recorded_at_utc"], "wall_seconds": round(time.monotonic() - started, 1),
                     "load_average_before": load_before, "load_average_after": load_average(),
                     "output_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                     "sources": output["sources"]})
        return output

    for label, path in trees:
        execute(label, path, "warmup", 1)  # discarded: not added to the samples
    for index in range(passes):
        order = trees if index % 2 == 0 else list(reversed(trees))
        for label, path in order:
            output = execute(label, path, f"pass{index + 1}", repeats)
            for key, values in series(output).items():
                samples[label].setdefault(key, []).append(values)
    summary = {}
    for label in labels:
        rows = summary.setdefault(label, [])
        for (events, group, metric), per_pass in sorted(samples[label].items()):
            pooled = [value for values in per_pass for value in values]
            rows.append({"events": events, "group": group, "metric": metric, **summarize(pooled),
                         "pass_medians": [statistics.median(values) for values in per_pass],
                         "samples": per_pass})
    return {"comparison": f"{benchmark}-across-trees", "protocol_version": 1, "synthetic": True,
            "evaluator": module, "rounds": rounds, "repeats_per_pass": repeats, "passes": passes,
            "warmup": "one discarded pass with --repeats 1 per tree before the measured passes",
            "pass_order": "forward tree order on odd passes, reverse on even passes",
            "host": host(), "trees": {label: identities[label] for label in labels},
            "fingerprints": [dict(zip(("events", "trace_sha256", "report_sha256"), item)) for item in expected],
            "runs": runs, "summary": summary}


def markdown(result: dict) -> str:
    """One row per (events, tree): median with [min-max] over all pooled samples."""
    _, columns = BENCHMARKS[result["evaluator"].split(".")[-1]]
    lines = ["| Events | Tree | " + " | ".join(columns) + " |",
             "| ---: | --- |" + " ---: |" * len(columns)]
    index = {(label, row["events"], row["group"], row["metric"]): row
             for label, rows in result["summary"].items() for row in rows}
    for events in sorted({row["events"] for rows in result["summary"].values() for row in rows}):
        for label in result["summary"]:
            cells = []
            for group, metric in columns.values():
                row = index[(label, events, group, metric)]
                scale = 1e6 if metric == "elapsed_ns" else 1024
                low, mid, high = (row[key] / scale for key in ("min", "median", "max"))
                cells.append(f"{mid:,.3f}" if low == high else f"{mid:,.3f} [{low:,.3f}-{high:,.3f}]")
            lines.append(f"| {events:,} | {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("benchmark", choices=sorted(BENCHMARKS))
    parser.add_argument("--tree", type=parse_tree, action="append", required=True, help="LABEL=PATH")
    parser.add_argument("--passes", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=3, help="evaluator repeats per measured pass")
    parser.add_argument("--rounds", type=int, nargs="+", default=[4, 16, 64])
    parser.add_argument("--timeout", type=int, default=3600, help="seconds per evaluator run")
    parser.add_argument("--raw-dir", type=Path, help="also save each unmodified evaluator output here")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, help="write a median [min-max] table here")
    args = parser.parse_args(argv)
    try:
        result = compare(args.benchmark, args.tree, passes=args.passes, repeats=args.repeats,
                         rounds=args.rounds, timeout=args.timeout, raw_dir=args.raw_dir)
    except (CompareError, OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        print(json.dumps({"passed": False, "error": str(exc)}), file=sys.stderr)
        return 1
    result["recorded_at_utc"] = datetime.now(timezone.utc).isoformat()
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.markdown is not None:
        args.markdown.write_text(markdown(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

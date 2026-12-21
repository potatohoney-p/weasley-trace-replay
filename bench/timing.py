"""Replay latency and throughput over growing synthetic traces (machine-specific).

Workloads are the deterministic `demos.scaling` histories: 4 actors, 2 tool
calls per step, ``rounds`` concurrent rounds, ``2 + 32 * rounds`` events. Each
size is checked against the independent full-report oracle in `demos.scaling`
before timing, and every timed replay output is hashed afterwards and must equal
that oracle's report.

Operations, all in one interpreter with the trace file in the OS page cache:

- ``json_loads_baseline``: ``json.loads`` of each line of the in-memory file
  bytes, with no validation. The floor cost of reading the JSON at all.
- ``read_events``: the strict bounded reader on the trace file.
- ``replay``: validation and state reconstruction from already parsed events.
- ``read_and_replay``: file to report, as the CLI does before printing.

Protocol: ``warmup`` untimed rounds of all operations per size, then ``trials``
measured rounds. The operation order rotates every round so slow drift in host
load does not favour one operation. ``gc.collect()`` runs before each sample;
the collector stays enabled while timing. Timer: ``time.perf_counter_ns``.

After timing, one extra ``replay`` at the largest size runs under ``cProfile``
to show where the time goes. Profiling adds overhead, so only the shares of
profiled time are reported, not absolute times.
"""

from __future__ import annotations

import cProfile
import gc
import hashlib
import json
import math
from pathlib import Path
import pstats
import statistics
import tempfile
import time

from weasley_trace_replay import read_events, replay

from demos.scaling import Workload, events as scaling_events, expected_report, verify_report

from .traces import jsonl

OPERATIONS = ("json_loads_baseline", "read_events", "replay", "read_and_replay")
CHECKED = ("replay", "read_and_replay")
DEFAULT_ROUNDS = (4, 16, 64, 256, 1024)


ROOT = Path(__file__).resolve().parents[1]
HOTSPOTS = 6


class TimingError(RuntimeError):
    """A timed output disagreed with the oracle."""


def _report_sha(report: dict) -> str:
    return hashlib.sha256(json.dumps(report, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("ascii")).hexdigest()


def spread(samples_ns: list[int]) -> dict:
    """Median and spread in milliseconds; quartiles use the inclusive method."""
    ordered = sorted(samples_ns)
    if len(ordered) > 1:
        q1, _, q3 = statistics.quantiles(ordered, n=4, method="inclusive")
    else:
        q1 = q3 = ordered[0]
    median = statistics.median(ordered)
    return {"n": len(ordered), "median_ms": round(median / 1e6, 4), "q1_ms": round(q1 / 1e6, 4),
            "q3_ms": round(q3 / 1e6, 4), "min_ms": round(ordered[0] / 1e6, 4),
            "max_ms": round(ordered[-1] / 1e6, 4),
            "iqr_pct_of_median": round(100 * (q3 - q1) / median, 1) if median else None}


def slope(points: list[tuple[int, float]]) -> float | None:
    """Least-squares slope of log(time) against log(events): ~1 linear, ~2 quadratic."""
    if len(points) < 2:
        return None
    xs = [math.log(x) for x, _ in points]
    ys = [math.log(y) for _, y in points]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs), 3)


def _function_label(key: tuple) -> str:
    """pstats key without absolute paths: repo-relative file or module file name."""
    filename, line, name = key
    path = Path(filename)
    if filename.startswith("~") or filename.startswith("<"):
        return name
    try:
        shown = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        shown = path.name
    return f"{shown}:{line}({name})"


def hotspots(records: list[dict], limit: int = HOTSPOTS) -> dict:
    """Shares of profiled replay time by function (own time and cumulative)."""
    profile = cProfile.Profile()
    profile.enable()
    replay(records)
    profile.disable()
    stats = pstats.Stats(profile).stats
    total = sum(entry[2] for entry in stats.values())
    ranked = sorted(stats.items(), key=lambda item: (-item[1][2], _function_label(item[0])))[:limit]
    return {"events": len(records), "profiled_function_calls": sum(entry[1] for entry in stats.values()),
            "functions": [{"function": _function_label(key), "calls": entry[1],
                           "own_time_share": round(entry[2] / total, 3),
                           "cumulative_time_share": round(entry[3] / total, 3)}
                          for key, entry in ranked]}


def measure(rounds: tuple[int, ...] = DEFAULT_ROUNDS, *, trials: int = 10, warmup: int = 2) -> dict:
    if not rounds or trials < 1 or warmup < 0:
        raise ValueError("at least one size, one trial and a nonnegative warmup are required")
    sizes = []
    with tempfile.TemporaryDirectory(prefix="weasley-bench-") as directory:
        for count in rounds:
            workload = Workload(count)
            records = scaling_events(workload)
            expected = expected_report(workload, records)
            data = jsonl(records)
            path = Path(directory) / f"trace-{count}.jsonl"
            path.write_bytes(data)
            # Correctness gate before any timing.
            verify_report(replay(records), expected)
            verify_report(replay(read_events(path)), expected)
            wanted = _report_sha(expected)
            lines = data.splitlines()
            work = {
                "json_loads_baseline": lambda: [json.loads(line) for line in lines],
                "read_events": lambda: list(read_events(path)),
                "replay": lambda: replay(records),
                "read_and_replay": lambda: replay(read_events(path)),
            }
            for _ in range(warmup):
                for name in OPERATIONS:
                    work[name]()
            samples = {name: [] for name in OPERATIONS}
            for trial in range(trials):
                shift = trial % len(OPERATIONS)
                for name in OPERATIONS[shift:] + OPERATIONS[:shift]:
                    gc.collect()
                    started = time.perf_counter_ns()
                    output = work[name]()
                    elapsed = time.perf_counter_ns() - started
                    samples[name].append(elapsed)
                    if name in CHECKED and _report_sha(output) != wanted:
                        raise TimingError(f"{name} output differs from the oracle at {workload.event_count} events")
                    del output
            operations = {name: operation_summary(workload.event_count, samples[name]) for name in OPERATIONS}
            sizes.append({"rounds": count, "events": workload.event_count, "trace_sha256": expected["trace_sha256"],
                          "report_sha256": wanted, "outputs_checked": {name: trials for name in CHECKED},
                          "operations": operations})
    profile = hotspots(scaling_events(Workload(rounds[-1])))
    return {"workload": {"actors": 4, "calls_per_step": 2, "rounds": list(rounds)},
            "trials": trials, "warmup_rounds": warmup, "sizes": sizes, "log_log_slope": slopes(sizes),
            "replay_profile": profile}


def operation_summary(event_count: int, samples_ns: list[int]) -> dict:
    """Spread, rate and per-event cost of one operation, with its raw samples."""
    summary = spread(samples_ns)
    median_s = statistics.median(samples_ns) / 1e9
    summary["events_per_second"] = round(event_count / median_s) if median_s else None
    summary["us_per_event"] = round(median_s * 1e6 / event_count, 3)
    summary["samples_ns"] = list(samples_ns)
    return summary


def slopes(sizes: list[dict]) -> dict:
    """Log-log slope per operation over all sizes and over the two largest."""
    exponents = {}
    for name in OPERATIONS:
        points = [(size["events"], size["operations"][name]["median_ms"]) for size in sizes]
        exponents[name] = {"all_sizes": slope(points), "largest_two_sizes": slope(points[-2:])}
    return exponents


def consistent(timed: dict) -> bool:
    """Whether every stored median, quartile, rate and slope follows from the stored samples."""
    try:
        for size in timed["sizes"]:
            for name in OPERATIONS:
                entry = size["operations"][name]
                if operation_summary(size["events"], entry["samples_ns"]) != entry:
                    return False
        return slopes(timed["sizes"]) == timed["log_log_slope"]
    except (KeyError, TypeError, ValueError, ZeroDivisionError, statistics.StatisticsError):
        return False

"""Differential detection on seeded fault injections, against simple baselines.

Each method returns a verdict for a (baseline, candidate) pair:

- ``equivalent``: no difference reported;
- ``different``: a difference reported;
- ``rejected``: the input was refused as an invalid trace (only trace-replay
  validates, so only its methods can return this).

Methods:

- ``trace_replay``: ``replay(..., allow_partial=True)`` on both sides, then the
  default ``compare``. Partial mode is used so a truncated run is compared, not
  refused; it still rejects every contract or lifecycle violation.
- ``trace_replay_actor_local``: ``compare_actor_traces(..., allow_partial=True)``,
  the opt-in mode that also requires equal per-actor event sequences.
- ``byte_diff`` (baseline): the two canonical JSONL files differ at all. This is
  a naive full-text diff of the trace files.
- ``unordered_events`` (baseline): the multisets of events differ once ``seq``
  and ``run`` are removed. Order-insensitive and without validation.
- ``outcome_only`` (baseline): the terminal run status differs (missing terminal
  counts as its own value). This is a pass/fail-only regression check.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import math

from weasley_trace_replay import TraceError, compare, compare_actor_traces, replay

from .traces import BASES, SEED, Case, base, canonical, cases, jsonl

METHODS = ("trace_replay", "trace_replay_actor_local", "byte_diff", "unordered_events", "outcome_only")
BASELINES = ("byte_diff", "unordered_events", "outcome_only")
CATEGORIES = ("control", "fault", "invalid", "ignored_by_design")
Z95 = 1.959963984540054
PATHS_KEPT = 6


def trace_replay(baseline: list[dict], candidate: list[dict]) -> dict:
    try:
        result = compare(replay(baseline, allow_partial=True), replay(candidate, allow_partial=True))
    except TraceError:
        return {"verdict": "rejected", "paths": []}
    return {"verdict": "equivalent" if result["equivalent"] else "different",
            "paths": [change["path"] for change in result["changes"]]}


def trace_replay_actor_local(baseline: list[dict], candidate: list[dict]) -> dict:
    try:
        result = compare_actor_traces(baseline, candidate, allow_partial=True)
    except TraceError:
        return {"verdict": "rejected"}
    return {"verdict": "equivalent" if result["equivalent"] else "different"}


def byte_diff(baseline: list[dict], candidate: list[dict]) -> dict:
    return {"verdict": "equivalent" if jsonl(baseline) == jsonl(candidate) else "different"}


def unordered_events(baseline: list[dict], candidate: list[dict]) -> dict:
    def bag(events):
        return Counter(canonical({k: v for k, v in event.items() if k not in {"seq", "run"}}) for event in events)
    return {"verdict": "equivalent" if bag(baseline) == bag(candidate) else "different"}


def outcome_only(baseline: list[dict], candidate: list[dict]) -> dict:
    def outcome(events):
        last = events[-1] if events else {}
        return last.get("status") if last.get("type") == "run_finished" else None
    return {"verdict": "equivalent" if outcome(baseline) == outcome(candidate) else "different"}


FUNCTIONS = {"trace_replay": trace_replay, "trace_replay_actor_local": trace_replay_actor_local,
             "byte_diff": byte_diff, "unordered_events": unordered_events, "outcome_only": outcome_only}


def wilson(successes: int, total: int) -> list[float] | None:
    """Two-sided 95% Wilson score interval, rounded to 4 decimals."""
    if total == 0:
        return None
    p = successes / total
    denominator = 1 + Z95 * Z95 / total
    center = (p + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def rate(successes: int, total: int) -> dict:
    return {"k": successes, "n": total, "rate": round(successes / total, 4) if total else None,
            "ci95_wilson": wilson(successes, total)}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def evaluate(case: Case) -> dict:
    """One labelled pair: every method's verdict plus localization evidence."""
    verdicts = {name: FUNCTIONS[name](case.baseline, case.candidate) for name in METHODS}
    paths = verdicts["trace_replay"]["paths"]
    record = {
        "case": case.case_id, "category": case.category, "operator": case.operator,
        "base_index": case.base_index, "site": case.site,
        "candidate_events": len(case.candidate), "candidate_sha256": _sha(jsonl(case.candidate)),
        "verdicts": {name: verdicts[name]["verdict"] for name in METHODS},
        "expected_paths": list(case.expected_paths),
        # A truncated run changes many paths; keep the count and the first few.
        "trace_replay_changes": len(paths),
        "trace_replay_paths": paths[:PATHS_KEPT],
    }
    if case.category == "fault":
        record["localized"] = set(case.expected_paths) <= set(paths)
    return record


def summarize(records: list[dict]) -> dict:
    """Rates per method and category, plus per-operator verdict counts."""
    by_category = {category: [r for r in records if r["category"] == category] for category in CATEGORIES}
    methods = {}
    for name in METHODS:
        counts = {category: Counter(r["verdicts"][name] for r in rows) for category, rows in by_category.items()}
        controls, faults, invalid, ignored = (by_category[c] for c in CATEGORIES)
        methods[name] = {
            "verdict_counts": {category: dict(sorted(counter.items())) for category, counter in counts.items()},
            # A control reported as different (or refused) is a false alarm.
            "control_false_alarm": rate(len(controls) - counts["control"]["equivalent"], len(controls)),
            # A valid fault counts as detected only when reported as different.
            "fault_detected": rate(counts["fault"]["different"], len(faults)),
            "invalid_rejected": rate(counts["invalid"]["rejected"], len(invalid)),
            "invalid_reported_equivalent": rate(counts["invalid"]["equivalent"], len(invalid)),
            # Valid changes outside the default observation model.
            "ignored_by_design_flagged": rate(len(ignored) - counts["ignored_by_design"]["equivalent"], len(ignored)),
        }
    operators = {}
    for record in records:
        entry = operators.setdefault(record["operator"], {"category": record["category"], "n": 0,
                                                          "verdicts": {name: {} for name in METHODS}})
        entry["n"] += 1
        for name in METHODS:
            verdict = record["verdicts"][name]
            entry["verdicts"][name][verdict] = entry["verdicts"][name].get(verdict, 0) + 1
    for entry in operators.values():
        entry["verdicts"] = {name: dict(sorted(counts.items())) for name, counts in entry["verdicts"].items()}
    faults = by_category["fault"]
    return {
        "cases": {category: len(rows) for category, rows in by_category.items()},
        "methods": methods,
        "operators": operators,
        "trace_replay_localized": rate(sum(r["localized"] for r in faults), len(faults)),
    }


def run(seed: int = SEED, bases: int = BASES) -> tuple[dict, list[dict]]:
    """Evaluate every case; returns the summary and the per-case records."""
    runs = [base(index, seed) for index in range(bases)]
    records = [evaluate(case) for case in cases(seed, bases)]
    lines = "".join(canonical(record) + "\n" for record in records).encode("ascii")
    summary = summarize(records)
    summary = {"seed": seed, "bases": bases, "methods_evaluated": list(METHODS),
               "base_runs": [{"index": item.index, "seed": item.seed, "actors": len(item.sequences),
                              "events": len(item.trace()), "sha256": _sha(jsonl(item.trace()))} for item in runs],
               "cases_sha256": _sha(lines), **summary}
    return summary, records

"""Regenerate bench/RESULTS.md and bench/results/, or check them.

    python -m bench           # run everything, rewrite the result files
    python -m bench --check   # recompute the deterministic results and compare
                              # them with the committed files; write nothing

``--check`` also re-renders bench/RESULTS.md from the recomputed results and
the committed timing.json and requires the committed file to equal it, checks
that every timing statistic in timing.json follows from its stored samples, and
runs a two-size timing smoke test whose numbers are discarded.
Exit status: 0 on success, 1 when a check or gate fails.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import detection, determinism, environment, report, timing
from .traces import BASES, SEED, canonical

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "bench" / "results"
SMOKE_ROUNDS = (4, 16)


def _dump(value: dict) -> str:
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def deterministic_results() -> tuple[dict, str, dict]:
    """Differential summary, per-case JSONL text and determinism evidence."""
    first, records = detection.run(SEED, BASES)
    second, _ = detection.run(SEED, BASES)
    cases_text = "".join(canonical(record) + "\n" for record in records)
    checks = determinism.run()
    checks["differential_campaign_repeat"] = {
        "runs": 2, "distinct_cases_sha256": sorted({first["cases_sha256"], second["cases_sha256"]})}
    checks["passed"] = checks["passed"] and first == second
    return first, cases_text, checks


def command(args: argparse.Namespace) -> str:
    parts = ["python -m bench"]
    if args.trials != 10:
        parts.append(f"--trials {args.trials}")
    if args.warmup != 2:
        parts.append(f"--warmup {args.warmup}")
    if tuple(args.rounds) != timing.DEFAULT_ROUNDS:
        parts.append("--rounds " + " ".join(map(str, args.rounds)))
    return " ".join(parts)


def generate(args: argparse.Namespace, results_dir: Path = RESULTS, markdown: Path | None = None) -> int:
    meta = environment.provenance(command(args), SEED)
    summary, cases_text, checks = deterministic_results()
    timed = timing.measure(tuple(args.rounds), trials=args.trials, warmup=args.warmup)
    meta_end = dict(meta, load_average_at_end=environment.load_average())
    _write(results_dir / "differential.json", _dump({"provenance": meta_end, "results": summary}))
    _write(results_dir / "differential-cases.jsonl", cases_text)
    _write(results_dir / "determinism.json", _dump({"provenance": meta_end, "results": checks}))
    _write(results_dir / "timing.json", _dump({"provenance": meta_end, "results": timed}))
    _write(markdown or results_dir.parent / "RESULTS.md", report.render(meta_end, summary, checks, timed))
    passed = checks["passed"]
    print(json.dumps({"passed": passed, "results": "bench/RESULTS.md"}))
    return 0 if passed else 1


def _committed(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))["results"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rendered_matches(results_dir: Path, markdown: Path, summary: dict, checks: dict) -> bool:
    """Whether the committed RESULTS.md equals a fresh rendering.

    Sections 1 and 2 are rendered from the recomputed results; the header and
    section 3 from the committed timing.json, which holds the run metadata and
    the timing samples. So every number in RESULTS.md must equal a recomputed
    value or a committed JSON value. Universal newlines: a CRLF checkout of
    RESULTS.md still compares equal.
    """
    try:
        committed = markdown.read_text(encoding="utf-8")
        timed = json.loads((results_dir / "timing.json").read_text(encoding="utf-8"))
        expected = report.render(timed["provenance"], summary, checks, timed["results"])
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return False
    return committed == expected


def compare_committed(results_dir: Path, summary: dict, cases_text: str, checks: dict,
                      markdown: Path | None = None) -> dict:
    """Which committed files equal the recomputed results or follow from committed data."""
    markdown = markdown or results_dir.parent / "RESULTS.md"
    try:
        # Universal newlines: a CRLF checkout of the JSONL file still compares equal.
        committed_cases = (results_dir / "differential-cases.jsonl").read_text(encoding="utf-8")
    except OSError:
        committed_cases = None
    timed = _committed(results_dir / "timing.json")
    return {
        "differential.json": _committed(results_dir / "differential.json") == summary,
        "differential-cases.jsonl": committed_cases == cases_text,
        "determinism.json": _committed(results_dir / "determinism.json") == checks,
        "determinism_passed": checks["passed"] is True,
        "timing.json_statistics": timed is not None and timing.consistent(timed),
        "RESULTS.md": rendered_matches(results_dir, markdown, summary, checks),
    }


def check(results_dir: Path = RESULTS) -> int:
    findings = compare_committed(results_dir, *deterministic_results())
    smoke = timing.measure(SMOKE_ROUNDS, trials=2, warmup=1)
    findings["timing_smoke"] = [size["events"] for size in smoke["sizes"]] == [
        2 + 32 * rounds for rounds in SMOKE_ROUNDS]
    passed = all(findings.values())
    print(json.dumps({"passed": passed, "checks": findings}, indent=2, sort_keys=True))
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="recompute deterministic results and compare with the committed files")
    parser.add_argument("--trials", type=int, default=10, help="measured timing rounds per size (default 10)")
    parser.add_argument("--warmup", type=int, default=2, help="untimed rounds per size (default 2)")
    parser.add_argument("--rounds", type=int, nargs="+", default=list(timing.DEFAULT_ROUNDS),
                        help="scaling workload sizes; events = 2 + 32 * rounds")
    args = parser.parse_args(argv)
    if args.trials < 1 or args.warmup < 0 or any(r < 1 for r in args.rounds):
        parser.error("--trials and --rounds must be positive and --warmup nonnegative")
    return check() if args.check else generate(args)


if __name__ == "__main__":
    sys.exit(main())

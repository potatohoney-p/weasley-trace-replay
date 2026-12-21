"""Replay and compare 100 recorded tau2-bench airline episodes (recorded third-party data).

    python -m demos.tau2_airline            # print the result JSON
    python -m demos.tau2_airline --check    # recompute and compare with
                                            # experiments/tau2-airline-result.json

The episodes are trial 0 of the 50 airline tasks for two recorded agents
(gpt-4.1-2025-04-14 and o4-mini-2025-04-16), copied unmodified from
weasley-agent-bench (examples/tau2-airline/provenance.json). Each episode keeps
only the assistant's tool calls in order (name, arguments, error flag) and the
reward fields tau2-bench recorded; there is no dialogue and no tool output.

The run is deterministic and offline. It checks every episode against a
literal oracle written from the source rows (not from the adapter), replays and
resumes at every event boundary, and compares the two agents' recorded runs of
each task, both on full traces and on the write calls only (the airline tools
that change the database, as listed by tau2-bench). Recorded rewards are copied
from the source and set beside the comparison; they are never recomputed.

Limits: one agent and one step per episode, calls in sequence, so concurrency is
not exercised. Calls are aligned by position. Trial 0 only, so the two runs of a
task are two different agents, not repeats of one agent.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics
import sys

from weasley_trace_replay import compare, replay, resume, serialize_snapshot, snapshot
from weasley_trace_replay.replay import TraceError
from weasley_trace_replay.tau2 import CALLS_PROFILE, adapt_call_record, adapt_episode, read_episode

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples" / "tau2-airline" / "episodes.jsonl"
PROVENANCE = ROOT / "examples" / "tau2-airline" / "provenance.json"
RESULT = ROOT / "experiments" / "tau2-airline-result.json"
FIXTURE = ROOT / "examples" / "tau2" / "task46-trial0.json"
EPISODES_CANONICAL_SHA256 = "72dc4b48fc8fe2a75f85dd5750c513f52cde0ce49c83c2f82e7706708851c7ed"
MAX_LINE_BYTES = 65536
BASELINE, CANDIDATE = "gpt-4.1-2025-04-14", "o4-mini-2025-04-16"
# tau2-bench src/tau2/domains/airline/tools.py at 05736c2 (see provenance.json).
WRITE_TOOLS = ("book_reservation", "cancel_reservation", "send_certificate", "update_reservation_baggages",
               "update_reservation_flights", "update_reservation_passengers")
CATEGORIES = ("call_in_one_run_only", "different_tool", "same_tool_different_arguments", "different_error_flag",
              "other")


class AirlineError(ValueError):
    """The copied data, an oracle check or the committed result disagreed."""


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _sha(value) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise AirlineError("duplicate JSON key in the episode file")
        result[key] = value
    return result


def load(path: Path = DATA) -> list[dict]:
    """Read the copied episodes strictly and verify the pinned canonical digest."""
    rows = []
    with path.open("rb") as stream:
        for raw in stream:
            if len(raw) > MAX_LINE_BYTES:
                raise AirlineError("episode line exceeds the size limit")
            rows.append(json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs))
    if hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                                 allow_nan=False).encode("utf-8")).hexdigest() != EPISODES_CANONICAL_SHA256:
        raise AirlineError("episode file does not match the pinned canonical digest")
    return rows


# --- Literal oracle, written from the source row; it does not call the adapter or replay.

def oracle_events(row: dict) -> list[dict]:
    run = "tau2-" + row["simulation_id"]
    scope = {"actor": "assistant", "step": "conversation"}
    events = [{"v": 1, "seq": 0, "run": run, "type": "run_started"},
              {"v": 1, "seq": 1, "run": run, "type": "step_started", **scope}]
    for index, call in enumerate(row["tool_calls"]):
        name = f"call-{index:03d}"
        events.append({"v": 1, "seq": len(events), "run": run, "type": "tool_started", **scope,
                       "call": name, "tool": call["name"]})
        events.append({"v": 1, "seq": len(events), "run": run, "type": "tool_finished", **scope,
                       "call": name, "status": "error" if call["error"] else "ok",
                       "digest": hashlib.sha256(_canonical(call["arguments"])).hexdigest()})
    events.append({"v": 1, "seq": len(events), "run": run, "type": "step_finished", **scope, "status": "ok"})
    events.append({"v": 1, "seq": len(events), "run": run, "type": "run_finished", "status": "completed"})
    return events


def oracle_report(row: dict, boundary: int) -> dict:
    """The replay report expected after the first ``boundary`` events (1 <= boundary <= all)."""
    calls = row["tool_calls"]
    total = 4 + 2 * len(calls)
    events = oracle_events(row)[:boundary]
    digest = hashlib.sha256()
    for event in events:
        digest.update(_canonical(event) + b"\n")
    tools = {}
    for index, call in enumerate(calls):
        if boundary > 2 + 2 * index:
            entry = {"actor": "assistant", "step": "conversation", "tool": call["name"], "status": "running"}
            if boundary > 3 + 2 * index:
                entry.update(status="error" if call["error"] else "ok",
                             digest=hashlib.sha256(_canonical(call["arguments"])).hexdigest())
            tools[f"call-{index:03d}"] = entry
    step_closed = boundary >= total - 1
    steps = {"conversation": {"actor": "assistant", "status": "ok" if step_closed else "running"}} \
        if boundary >= 2 else {}
    return {
        "version": 1, "run": "tau2-" + row["simulation_id"],
        "status": "completed" if boundary == total else "running",
        "events": boundary, "trace_sha256": digest.hexdigest(),
        "steps": steps, "tools": dict(sorted(tools.items())), "checkpoints": {},
        "usage": {"input_tokens": 0, "output_tokens": 0},
        "unfinished_steps": ["conversation"] if 2 <= boundary < total - 1 else [],
        "unfinished_tools": sorted(name for name, entry in tools.items() if entry["status"] == "running"),
    }


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AirlineError(message)


def check_episode(row: dict) -> dict:
    """Adapter output equals the oracle; replay and resume agree at every boundary."""
    adapted = adapt_call_record(row)
    events = adapted["events"]
    _check(_canonical(events) == _canonical(oracle_events(row)), "adapter events differ from the oracle")
    full = replay(events)
    _check(_canonical(full) == _canonical(oracle_report(row, len(events))), "full report differs from the oracle")
    for boundary in range(1, len(events) + 1):
        prefix = events[:boundary]
        partial = replay(prefix, allow_partial=True)
        _check(_canonical(partial) == _canonical(oracle_report(row, boundary)),
               "partial report differs from the oracle")
        saved = json.loads(serialize_snapshot(snapshot(prefix)))
        _check(_canonical(resume(saved, prefix, events[boundary:])) == _canonical(full),
               "resumed report differs from full replay")
    return {"simulation_id": row["simulation_id"], "agent": row["agent"], "task_id": row["task_id"],
            "tool_calls": len(row["tool_calls"]), "error_calls": sum(call["error"] for call in row["tool_calls"]),
            "events": len(events), "boundaries_checked": len(events), "input_sha256": adapted["provenance"]["input_sha256"],
            "report_sha256": _sha(full)}


def _only_writes(row: dict) -> dict:
    return dict(row, tool_calls=[call for call in row["tool_calls"] if call["name"] in WRITE_TOOLS])


def _categorize(changes: list[dict], left: dict, right: dict) -> Counter:
    counts = Counter({name: 0 for name in CATEGORIES})
    for change in changes:
        parts = change["path"].split("/")
        if len(parts) == 3 and parts[1] == "tools":
            counts["call_in_one_run_only"] += 1
        elif len(parts) == 4 and parts[1] == "tools":
            call, field = parts[2], parts[3]
            if field == "tool":
                counts["different_tool"] += 1
            elif field == "digest":
                # A digest change under a different tool is part of that tool change.
                if left["tools"][call]["tool"] == right["tools"][call]["tool"]:
                    counts["same_tool_different_arguments"] += 1
            elif field == "status":
                counts["different_error_flag"] += 1
            else:
                counts["other"] += 1
        else:
            counts["other"] += 1
    return counts


def _first_divergence(changes: list[dict], left: dict, right: dict) -> dict | None:
    calls = sorted({change["path"].split("/")[2] for change in changes
                    if change["path"].startswith("/tools/")})
    if not calls:
        return None
    first = calls[0]
    return {"position": int(first.split("-")[1]),
            "baseline_tool": left["tools"].get(first, {}).get("tool"),
            "candidate_tool": right["tools"].get(first, {}).get("tool")}


def compare_task(baseline: dict, candidate: dict) -> dict:
    result = {"task_id": baseline["task_id"]}
    for label, transform in (("full", lambda row: row), ("writes", _only_writes)):
        left = replay(adapt_call_record(transform(baseline))["events"])
        right = replay(adapt_call_record(transform(candidate))["events"])
        outcome = compare(left, right)
        if label == "full":
            result["final_status"] = {"baseline": left["status"], "candidate": right["status"]}
        result[label] = {
            "equivalent": outcome["equivalent"],
            "baseline_calls": len(left["tools"]), "candidate_calls": len(right["tools"]),
            "changes": len(outcome["changes"]),
            "categories": dict(_categorize(outcome["changes"], left, right)),
            "first_divergence": _first_divergence(outcome["changes"], left, right),
        }
    for label, row in (("baseline", baseline), ("candidate", candidate)):
        result[f"recorded_{label}"] = {"reward": row["tau2"]["reward"], "db_match": row["tau2"]["db_match"]}
    return result


def _fixture_overlap(rows: list[dict]) -> dict:
    """The single-episode fixture is one of these 100 episodes; both adapters must agree on it."""
    episode = read_episode(FIXTURE)
    matches = [row for row in rows if row["simulation_id"] == episode["id"]]
    _check(len(matches) == 1, "the fixture episode is not in the copied excerpt exactly once")
    old = replay(adapt_episode(episode)["events"])
    new = replay(adapt_call_record(matches[0])["events"])
    (old_call,), (new_call,) = old["tools"].values(), new["tools"].values()
    same = old_call["tool"] == new_call["tool"] and old_call["status"] == new_call["status"]
    _check(same, "the two tau2 adapters disagree on the shared episode")
    return {"simulation_id": episode["id"], "task_id": episode["task_id"], "agent": matches[0]["agent"],
            "same_tool_and_status": same,
            "note": "tau2-single-call-transfer-v1 hashes the tool output; tau2-recorded-calls-v1 hashes the "
                    "arguments, so the digests differ by design"}


def run(path: Path = DATA) -> dict:
    rows = load(path)
    episodes = [check_episode(row) for row in rows]
    by_task: dict[str, dict] = {}
    for row in rows:
        _check(row["agent"] not in by_task.get(row["task_id"], {}), "duplicate episode")
        by_task.setdefault(row["task_id"], {})[row["agent"]] = row
    _check(all(set(entry) == {BASELINE, CANDIDATE} for entry in by_task.values()), "unpaired task")
    tasks = [compare_task(by_task[task][BASELINE], by_task[task][CANDIDATE])
             for task in sorted(by_task, key=lambda value: (len(value), value))]
    return {
        "format": "weasley-trace-replay/tau2-airline-result", "format_version": 1,
        "evidence": "recorded third-party data (tau2-bench airline, June 2025); single agent, one step, "
                    "sequential calls; trial 0 only",
        "adapter": CALLS_PROFILE,
        "source": {"file": "examples/tau2-airline/episodes.jsonl",
                   "episodes_canonical_sha256": EPISODES_CANONICAL_SHA256,
                   "provenance": "examples/tau2-airline/provenance.json",
                   "agents": {"baseline": BASELINE, "candidate": CANDIDATE}, "write_tools": list(WRITE_TOOLS)},
        "validation": _validation(episodes),
        "comparison": _comparison_summary(tasks),
        "fixture_overlap": _fixture_overlap(rows),
        "episodes": episodes,
        "tasks": tasks,
    }


def _validation(episodes: list[dict]) -> dict:
    return {"episodes": len(episodes), "accepted": len(episodes), "replayed_completed": len(episodes),
            "tool_calls": sum(item["tool_calls"] for item in episodes),
            "error_calls": sum(item["error_calls"] for item in episodes),
            "events": sum(item["events"] for item in episodes),
            "boundaries_checked": sum(item["boundaries_checked"] for item in episodes),
            "partial_reports_equal_oracle": sum(item["boundaries_checked"] for item in episodes),
            "resumed_reports_equal_full_replay": sum(item["boundaries_checked"] for item in episodes),
            "calls_per_episode": {"min": min(item["tool_calls"] for item in episodes),
                                  "median": statistics.median(item["tool_calls"] for item in episodes),
                                  "max": max(item["tool_calls"] for item in episodes)}}


def _comparison_summary(tasks: list[dict]) -> dict:
    def recorded(task, field):
        return task["recorded_baseline"][field], task["recorded_candidate"][field]

    full_equal = [task for task in tasks if task["full"]["equivalent"]]
    writes_equal = [task for task in tasks if task["writes"]["equivalent"]]
    writes_differ = [task for task in tasks if not task["writes"]["equivalent"]]
    db_differs = [task for task in tasks if len(set(recorded(task, "db_match"))) == 2]
    reward_equal = [task for task in tasks if len(set(recorded(task, "reward"))) == 1]
    first = [task["full"]["first_divergence"]["position"] for task in tasks if task["full"]["first_divergence"]]

    def totals(label):
        counts = Counter()
        for task in tasks:
            counts.update(task[label]["categories"])
        return {name: counts[name] for name in CATEGORIES}

    return {
        "task_pairs": len(tasks),
        "final_status_differs": sum(task["final_status"]["baseline"] != task["final_status"]["candidate"]
                                    for task in tasks),
        "full_traces": {
            "equivalent": len(full_equal), "different": len(tasks) - len(full_equal),
            "change_categories": totals("full"),
            "pairs_with_different_call_counts": sum(task["full"]["baseline_calls"] != task["full"]["candidate_calls"]
                                                    for task in tasks),
            "first_divergent_position": {"min": min(first), "median": statistics.median(first), "max": max(first),
                                         "at_position_0": first.count(0)} if first else None,
        },
        "write_calls_only": {
            "equivalent": len(writes_equal), "different": len(writes_differ),
            "change_categories": totals("writes"),
            "equivalent_with_equal_recorded_db_match": sum(len(set(recorded(t, "db_match"))) == 1
                                                           for t in writes_equal),
            "equivalent_with_equal_recorded_reward": sum(len(set(recorded(t, "reward"))) == 1 for t in writes_equal),
        },
        "recorded_db_match_differs": {
            "pairs": len(db_differs),
            "write_calls_differ": sum(not t["writes"]["equivalent"] for t in db_differs),
            "first_write_divergence_at_position_0": sum(
                t["writes"]["first_divergence"] is not None and t["writes"]["first_divergence"]["position"] == 0
                for t in db_differs),
        },
        "recorded_reward_equal": {
            "pairs": len(reward_equal),
            "full_traces_differ": sum(not t["full"]["equivalent"] for t in reward_equal),
            "write_calls_differ": sum(not t["writes"]["equivalent"] for t in reward_equal),
            "write_calls_differ_both_rewarded": sum(not t["writes"]["equivalent"]
                                                    and recorded(t, "reward") == (1.0, 1.0) for t in reward_equal),
            "write_calls_differ_both_unrewarded": sum(not t["writes"]["equivalent"]
                                                      and recorded(t, "reward") == (0.0, 0.0) for t in reward_equal),
        },
    }


def render(result: dict) -> str:
    return json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m demos.tau2_airline", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="recompute and compare with experiments/tau2-airline-result.json; write nothing")
    args = parser.parse_args(argv)
    try:
        text = render(run())
    except (AirlineError, TraceError, OSError, ValueError) as exc:
        print(json.dumps({"passed": False, "error": type(exc).__name__ + ": " + str(exc)}))
        return 1
    if not args.check:
        sys.stdout.write(text)
        return 0
    try:
        committed = RESULT.read_text(encoding="utf-8")
    except OSError:
        committed = None
    passed = committed == text
    print(json.dumps({"passed": passed, "result": "experiments/tau2-airline-result.json"}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

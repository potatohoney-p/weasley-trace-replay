"""Replay and compare 400 recorded tau2-bench airline episodes (recorded third-party data).

    python -m demos.tau2_airline            # print the result JSON
    python -m demos.tau2_airline --check    # recompute and compare with
                                            # experiments/tau2-airline-result.json

The episodes are the 4 recorded trials of the 50 airline tasks for two agents
(gpt-4.1-2025-04-14 and o4-mini-2025-04-16), copied unmodified from
weasley-agent-bench (examples/tau2-airline/provenance.json). Each episode keeps
only the assistant's tool calls in order (name, arguments, error flag) and the
reward fields tau2-bench recorded; there is no dialogue and no tool output.
Trial t used one simulation seed for both agents; each trial used a different
seed.

The run is deterministic and offline. It checks every episode against a
literal oracle written from the source rows (not from the adapter), replays and
resumes at every event boundary, and compares pairs of recorded runs of the
same task: the two agents in the same trial, and two trials of the same agent.
Each pair is compared on full traces and on the write calls only (the airline
tools that change the database, as listed by tau2-bench). Recorded rewards are
copied from the source and set beside the comparison; they are never
recomputed.

Limits: one agent and one step per episode, calls in sequence, so concurrency is
not exercised. Calls are aligned by position.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from itertools import combinations
import json
from pathlib import Path
import statistics
import sys

from weasley_trace_replay import compare, replay, resume, serialize_snapshot, snapshot
from weasley_trace_replay.replay import TraceError
from weasley_trace_replay.tau2 import CALLS_PROFILE, adapt_call_record, adapt_episode, read_episode

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "examples" / "tau2-airline"
# File name -> canonical digest, as in weasley-agent-bench's SOURCE.json.
FILES = {
    "episodes.jsonl": "72dc4b48fc8fe2a75f85dd5750c513f52cde0ce49c83c2f82e7706708851c7ed",
    "episodes-trials-1-3.jsonl": "cefdb684ec12cedb849b0bb3475982de909c1d789e919a01f6cc150769a41b8e",
}
RESULT = ROOT / "experiments" / "tau2-airline-result.json"
FIXTURE = ROOT / "examples" / "tau2" / "task46-trial0.json"
MAX_LINE_BYTES = 65536
BASELINE, CANDIDATE = "gpt-4.1-2025-04-14", "o4-mini-2025-04-16"
TRIALS = (0, 1, 2, 3)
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


def load_file(path: Path, expected_sha256: str) -> list[dict]:
    """Read one copied episode file strictly and verify its pinned canonical digest."""
    rows = []
    with path.open("rb") as stream:
        for raw in stream:
            if len(raw) > MAX_LINE_BYTES:
                raise AirlineError("episode line exceeds the size limit")
            rows.append(json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs))
    if hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                                 allow_nan=False).encode("utf-8")).hexdigest() != expected_sha256:
        raise AirlineError("episode file does not match the pinned canonical digest")
    return rows


def load(directory: Path = DATA_DIR) -> list[dict]:
    """All copied episodes, in file order: trial 0 first, then trials 1-3."""
    return [row for name, digest in FILES.items() for row in load_file(directory / name, digest)]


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
    events = adapt_call_record(row)["events"]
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
            "trial": row["trial"], "tool_calls": len(row["tool_calls"]),
            "error_calls": sum(call["error"] for call in row["tool_calls"]), "events": len(events),
            "report_sha256": _sha(full)}


def _only_writes(row: dict) -> dict:
    return dict(row, tool_calls=[call for call in row["tool_calls"] if call["name"] in WRITE_TOOLS])


def _reports(row: dict) -> dict:
    return {"full": replay(adapt_call_record(row)["events"]),
            "writes": replay(adapt_call_record(_only_writes(row))["events"])}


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


def compare_pair(baseline: dict, candidate: dict, reports: dict) -> dict:
    """Compare two recorded runs of one task on full traces and on write calls only."""
    result = {"task_id": baseline["task_id"]}
    for label in ("full", "writes"):
        left = reports[baseline["simulation_id"]][label]
        right = reports[candidate["simulation_id"]][label]
        outcome = compare(left, right)
        if label == "full":
            result["final_status_equal"] = left["status"] == right["status"]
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


def summarize_pairs(pairs: list[dict]) -> dict:
    """Counts over compared pairs; recorded outcomes are read from the source rows."""
    def same(pair, field):
        return pair["recorded_baseline"][field] == pair["recorded_candidate"][field]

    writes_equal = [pair for pair in pairs if pair["writes"]["equivalent"]]
    db_differs = [pair for pair in pairs if not same(pair, "db_match")]
    reward_equal = [pair for pair in pairs if same(pair, "reward")]
    return {
        "pairs": len(pairs),
        "final_status_differs": sum(not pair["final_status_equal"] for pair in pairs),
        "full_traces_equivalent": sum(pair["full"]["equivalent"] for pair in pairs),
        "write_calls_equivalent": len(writes_equal),
        "write_equivalent_with_equal_recorded_db_match": sum(same(pair, "db_match") for pair in writes_equal),
        "write_equivalent_with_equal_recorded_reward": sum(same(pair, "reward") for pair in writes_equal),
        "recorded_db_match_differs": len(db_differs),
        "recorded_db_match_differs_and_write_calls_differ": sum(not pair["writes"]["equivalent"]
                                                                for pair in db_differs),
        "recorded_reward_equal": len(reward_equal),
        "recorded_reward_equal_and_full_traces_differ": sum(not pair["full"]["equivalent"] for pair in reward_equal),
        "recorded_reward_equal_and_write_calls_differ": sum(not pair["writes"]["equivalent"]
                                                            for pair in reward_equal),
    }


def _trial0_detail(tasks: list[dict]) -> dict:
    """Extra detail for the 50 trial-0 pairs of the two agents."""
    first = [task["full"]["first_divergence"]["position"] for task in tasks if task["full"]["first_divergence"]]
    db_differs = [task for task in tasks
                  if task["recorded_baseline"]["db_match"] != task["recorded_candidate"]["db_match"]]

    def totals(label):
        counts = Counter()
        for task in tasks:
            counts.update(task[label]["categories"])
        return {name: counts[name] for name in CATEGORIES}

    hidden = [task for task in tasks if task["recorded_baseline"]["reward"] == task["recorded_candidate"]["reward"]
              and not task["writes"]["equivalent"]]
    return {
        "full_change_categories": totals("full"),
        "write_change_categories": totals("writes"),
        "pairs_with_different_call_counts": sum(task["full"]["baseline_calls"] != task["full"]["candidate_calls"]
                                                for task in tasks),
        "first_divergent_position": {"min": min(first), "median": statistics.median(first), "max": max(first),
                                     "at_position_0": first.count(0)},
        "db_match_differs_first_write_divergence_at_position_0": sum(
            task["writes"]["first_divergence"] is not None and task["writes"]["first_divergence"]["position"] == 0
            for task in db_differs),
        "reward_equal_write_calls_differ_both_rewarded_tasks": sorted(
            (task["task_id"] for task in hidden if task["recorded_baseline"]["reward"] == 1.0), key=int),
        "reward_equal_write_calls_differ_both_unrewarded": sum(task["recorded_baseline"]["reward"] == 0.0
                                                               for task in hidden),
    }


def _fixture_overlap(rows: list[dict]) -> dict:
    """The single-episode fixture is one of these episodes; both adapters must agree on it."""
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


OBSERVED = ("status", "steps", "tools", "checkpoints", "usage", "unfinished_steps", "unfinished_tools")


def _distinct(reports: list[dict]) -> int:
    """Distinct observations among reports: the fields compare() looks at, not run identity."""
    return len({_sha({key: report[key] for key in OBSERVED}) for report in reports})


def run(directory: Path = DATA_DIR) -> dict:
    rows = load(directory)
    episodes = [check_episode(row) for row in rows]
    runs: dict[tuple, dict] = {}
    for row in rows:
        key = (row["agent"], row["task_id"], row["trial"])
        _check(key not in runs, "duplicate episode")
        runs[key] = row
    tasks = sorted({row["task_id"] for row in rows}, key=int)
    _check(set(runs) == {(agent, task, trial) for agent in (BASELINE, CANDIDATE) for task in tasks
                         for trial in TRIALS}, "the excerpt is not 2 agents x tasks x 4 trials")
    seeds = {trial: sorted({row["seed"] for row in rows if row["trial"] == trial}) for trial in TRIALS}
    _check(all(len(values) == 1 for values in seeds.values()), "one trial used several seeds")
    reports = {row["simulation_id"]: _reports(row) for row in rows}

    trial0 = [compare_pair(runs[(BASELINE, task, 0)], runs[(CANDIDATE, task, 0)], reports) for task in tasks]
    cross = [compare_pair(runs[(BASELINE, task, trial)], runs[(CANDIDATE, task, trial)], reports)
             for task in tasks for trial in TRIALS]
    same_agent, per_task = {}, []
    for agent in (BASELINE, CANDIDATE):
        pairs = [compare_pair(runs[(agent, task, a)], runs[(agent, task, b)], reports)
                 for task in tasks for a, b in combinations(TRIALS, 2)]
        full_counts, write_counts = Counter(), Counter()
        for task in tasks:
            trial_reports = [reports[runs[(agent, task, trial)]["simulation_id"]] for trial in TRIALS]
            distinct_full = _distinct([item["full"] for item in trial_reports])
            distinct_writes = _distinct([item["writes"] for item in trial_reports])
            full_counts[distinct_full] += 1
            write_counts[distinct_writes] += 1
            per_task.append({"agent": agent, "task_id": task, "distinct_full_traces": distinct_full,
                             "distinct_write_sequences": distinct_writes,
                             "recorded_rewards": [runs[(agent, task, trial)]["tau2"]["reward"] for trial in TRIALS]})
        same_agent[agent] = dict(summarize_pairs(pairs),
                                 tasks_by_distinct_full_traces={str(k): full_counts[k] for k in range(1, 5)},
                                 tasks_by_distinct_write_sequences={str(k): write_counts[k] for k in range(1, 5)})
    return {
        "format": "weasley-trace-replay/tau2-airline-result", "format_version": 2,
        "evidence": "recorded third-party data (tau2-bench airline, June 2025); single agent, one step, "
                    "sequential calls",
        "adapter": CALLS_PROFILE,
        "source": {"files": {f"examples/tau2-airline/{name}": digest for name, digest in FILES.items()},
                   "canonical_sha256_note": "as in weasley-agent-bench SOURCE.json",
                   "provenance": "examples/tau2-airline/provenance.json",
                   "agents": {"baseline": BASELINE, "candidate": CANDIDATE}, "trials": list(TRIALS),
                   "seed_by_trial": {str(trial): values[0] for trial, values in seeds.items()},
                   "write_tools": list(WRITE_TOOLS)},
        "validation": _validation(episodes),
        "comparison": {
            "two_agents_trial_0": dict(summarize_pairs(trial0), **_trial0_detail(trial0)),
            "two_agents_same_trial_all_trials": summarize_pairs(cross),
            "same_agent_two_trials": same_agent,
        },
        "fixture_overlap": _fixture_overlap(rows),
        "episodes": episodes,
        "two_agents_trial_0_tasks": trial0,
        "same_agent_tasks": per_task,
    }


def _validation(episodes: list[dict]) -> dict:
    boundaries = sum(item["events"] for item in episodes)
    return {"episodes": len(episodes), "accepted": len(episodes),
            "replayed_completed": len(episodes),
            "tool_calls": sum(item["tool_calls"] for item in episodes),
            "error_calls": sum(item["error_calls"] for item in episodes),
            "events": boundaries, "boundaries_checked": boundaries,
            "partial_reports_equal_oracle": boundaries, "resumed_reports_equal_full_replay": boundaries,
            "calls_per_episode": {"min": min(item["tool_calls"] for item in episodes),
                                  "median": statistics.median(item["tool_calls"] for item in episodes),
                                  "max": max(item["tool_calls"] for item in episodes)}}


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

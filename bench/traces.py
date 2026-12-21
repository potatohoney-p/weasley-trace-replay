"""Seeded synthetic traces and labelled mutations for the differential benchmark.

Every trace here is synthetic. A base run has 2-4 actors with 2-4 steps each;
every step starts 1-3 tool calls, records two checkpoints and one usage event,
and receives its tool results in a seeded order. Actor-local sequences are
merged by a seeded interleaving, so cross-actor order varies between runs.

Pseudo-random choices come from SHA-256 of labelled parts instead of the
`random` module, so the same seed gives the same cases on every Python version,
operating system and hash seed.

Case categories, each derived from one base run:

- ``control``: a valid candidate with the same recorded observations (identical
  copy, a different cross-actor interleaving, or a renamed run).
- ``fault``: a valid candidate with one injected observable change (the
  expected report path of the change is recorded).
- ``invalid``: a candidate that breaks the v1 contract or the lifecycle rules,
  and so is not a valid trace at all.
- ``ignored_by_design``: a valid candidate whose change the default comparison
  does not observe by design: one actor receives two concurrent tool results in
  the opposite order, or input tokens move between two steps of one actor with
  the aggregate unchanged. The opt-in actor-local comparison sees both.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import hashlib
import json
from typing import Callable

SEED = 20261221
BASES = 12
RUN = "bench-run"


def number(*parts: object) -> int:
    """Stable pseudo-random integer: SHA-256 of the labelled parts."""
    return int.from_bytes(hashlib.sha256(":".join(map(str, parts)).encode("utf-8")).digest(), "big")


def digest(*parts: object) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode("utf-8")).hexdigest()


def canonical(event: dict) -> str:
    """The canonical one-line JSON used for trace files and baselines."""
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def jsonl(events: list[dict]) -> bytes:
    return "".join(canonical(event) + "\n" for event in events).encode("ascii")


@dataclass(frozen=True)
class Base:
    """One synthetic run: actor-local sequences (no v/seq/run) and its seed."""

    index: int
    seed: int
    sequences: dict

    @property
    def interleave_seed(self) -> int:
        return number(self.seed, "interleave")

    def trace(self) -> list[dict]:
        return interleave(self.sequences, self.interleave_seed)


def base(index: int, seed: int = SEED) -> Base:
    base_seed = number(seed, "base", index) % 2**32
    actors = 2 + number(base_seed, "actors") % 3
    steps = 2 + number(base_seed, "steps") % 3
    sequences = {}
    for actor_index in range(actors):
        actor = f"actor{actor_index}"
        events = []
        for step_index in range(steps):
            step = f"{actor}-step{step_index}"
            scope = {"actor": actor, "step": step}
            events.append(dict(type="step_started", **scope))
            calls = [f"{step}-call{c}" for c in range(1 + number(base_seed, step, "calls") % 3)]
            for call in calls:
                events.append(dict(type="tool_started", **scope, call=call,
                                   tool=f"tool{number(base_seed, call, 'tool') % 4}"))
            events.append(dict(type="checkpoint", **scope, digest=digest(base_seed, step, "checkpoint", 0)))
            events.append(dict(type="usage", **scope,
                               input_tokens=20 + number(base_seed, step, "input") % 200,
                               output_tokens=5 + number(base_seed, step, "output") % 50))
            for call in sorted(calls, key=lambda c: (number(base_seed, c, "finish"), c)):
                events.append(dict(type="tool_finished", **scope, call=call,
                                   status="error" if number(base_seed, call, "status") % 4 == 0 else "ok",
                                   digest=digest(base_seed, call, "result")))
            events.append(dict(type="checkpoint", **scope, digest=digest(base_seed, step, "checkpoint", 1)))
            # Tool errors are handled inside otherwise successful steps.
            events.append(dict(type="step_finished", **scope, status="ok"))
        sequences[actor] = events
    return Base(index, base_seed, sequences)


def interleave(sequences: dict, seed: int, *, run: str = RUN, status: str | None = "completed") -> list[dict]:
    """Merge actor-local sequences in a seeded order and number the events."""
    cursors = {actor: 0 for actor in sequences}
    merged = [{"type": "run_started"}]
    position = 0
    while True:
        available = [actor for actor in sorted(sequences) if cursors[actor] < len(sequences[actor])]
        if not available:
            break
        actor = available[number(seed, "pick", position) % len(available)]
        merged.append(sequences[actor][cursors[actor]])
        cursors[actor] += 1
        position += 1
    if status is not None:
        merged.append({"type": "run_finished", "status": status})
    return [dict(v=1, seq=index, run=run, **copy.deepcopy(event)) for index, event in enumerate(merged)]


@dataclass(frozen=True)
class Case:
    case_id: str
    category: str
    operator: str
    base_index: int
    base_seed: int
    site: int
    baseline: list
    candidate: list
    expected_paths: tuple = ()


# Each operator maps (base, site) to (candidate events, expected change paths),
# or None when the base has fewer distinct targets than the requested site.
Operator = Callable[[Base, int], "tuple[list[dict], tuple[str, ...]] | None"]


def _positions(base: Base, kind: str, where: Callable[[dict], bool] = lambda event: True) -> list[tuple]:
    return [(actor, index) for actor in sorted(base.sequences)
            for index, event in enumerate(base.sequences[actor]) if event["type"] == kind and where(event)]


def _steps(base: Base, where: Callable[[list[dict]], bool] = lambda events: True) -> list[tuple]:
    found = []
    for actor in sorted(base.sequences):
        for event in base.sequences[actor]:
            if event["type"] == "step_started":
                scoped = [e for e in base.sequences[actor] if e["step"] == event["step"]]
                if where(scoped):
                    found.append((actor, event["step"]))
    return found


def _pick(items: list[tuple], base: Base, operator: str, site: int):
    """The site-th target in a seeded ranking, so sites of one operator differ."""
    ranked = sorted(items, key=lambda item: (number(base.seed, operator, *item), item))
    return ranked[site] if site < len(ranked) else None


def _same_order(base: Base, sequences: dict, *, status: str = "completed", run: str = RUN) -> list[dict]:
    return interleave(sequences, base.interleave_seed, run=run, status=status)


def _index(events: list[dict], kind: str, **fields) -> int:
    return next(i for i, e in enumerate(events) if e["type"] == kind and all(e.get(k) == v for k, v in fields.items()))


# Controls: same recorded observations.

def identical(base: Base, site: int):
    return base.trace(), ()


def reinterleaved(base: Base, site: int):
    return interleave(base.sequences, number(base.seed, "reinterleave", site)), ()


def run_renamed(base: Base, site: int):
    return _same_order(base, base.sequences, run="bench-run-renamed"), ()


# Faults: valid traces with one observable change.

def _edit(base: Base, operator: str, site: int, kind: str, edit: Callable[[dict], tuple[str, ...]]):
    target = _pick(_positions(base, kind), base, operator, site)
    if target is None:
        return None
    sequences = copy.deepcopy(base.sequences)
    actor, index = target
    paths = edit(sequences[actor][index])
    return _same_order(base, sequences), paths


def tool_result_digest(base: Base, site: int):
    def edit(event):
        event["digest"] = digest(base.seed, "drift", event["call"])
        return (f"/tools/{event['call']}/digest",)
    return _edit(base, "tool_result_digest", site, "tool_finished", edit)


def tool_status(base: Base, site: int):
    def edit(event):
        event["status"] = "error" if event["status"] == "ok" else "ok"
        return (f"/tools/{event['call']}/status",)
    return _edit(base, "tool_status", site, "tool_finished", edit)


def tool_name(base: Base, site: int):
    def edit(event):
        event["tool"] = event["tool"] + "-v2"
        return (f"/tools/{event['call']}/tool",)
    return _edit(base, "tool_name", site, "tool_started", edit)


def checkpoint_digest(base: Base, site: int):
    def edit(event):
        event["digest"] = digest(base.seed, "drift", event["step"], site)
        return (f"/checkpoints/{event['step']}",)
    return _edit(base, "checkpoint_digest", site, "checkpoint", edit)


def usage_tokens(base: Base, site: int):
    def edit(event):
        event["input_tokens"] += 1 + number(base.seed, "usage", event["step"]) % 9
        return ("/usage/input_tokens",)
    return _edit(base, "usage_tokens", site, "usage", edit)


def checkpoint_order(base: Base, site: int):
    """Swap the two checkpoint digests of one step; the event multiset is unchanged."""
    target = _pick(_steps(base), base, "checkpoint_order", site)
    if target is None:
        return None
    actor, step = target
    sequences = copy.deepcopy(base.sequences)
    first, second = [e for e in sequences[actor] if e["type"] == "checkpoint" and e["step"] == step]
    first["digest"], second["digest"] = second["digest"], first["digest"]
    return _same_order(base, sequences), (f"/checkpoints/{step}",)


def tool_call_dropped(base: Base, site: int):
    target = _pick(_positions(base, "tool_started"), base, "tool_call_dropped", site)
    if target is None:
        return None
    actor, index = target
    sequences = copy.deepcopy(base.sequences)
    call = sequences[actor][index]["call"]
    sequences[actor] = [e for e in sequences[actor] if e.get("call") != call]
    return _same_order(base, sequences), (f"/tools/{call}",)


def tool_call_added(base: Base, site: int):
    target = _pick(_steps(base), base, "tool_call_added", site)
    if target is None:
        return None
    actor, step = target
    sequences = copy.deepcopy(base.sequences)
    events = sequences[actor]
    call = f"{step}-extra"
    scope = {"actor": actor, "step": step}
    events.insert(_index(events, "checkpoint", step=step), dict(type="tool_started", **scope, call=call, tool="tool0"))
    last_checkpoint = max(i for i, e in enumerate(events) if e["type"] == "checkpoint" and e["step"] == step)
    events.insert(last_checkpoint, dict(type="tool_finished", **scope, call=call, status="ok",
                                        digest=digest(base.seed, "extra", call)))
    return _same_order(base, sequences), (f"/tools/{call}",)


def step_failed(base: Base, site: int):
    """A step ends with an error; the run then ends failed to stay valid."""
    target = _pick(_positions(base, "step_finished"), base, "step_failed", site)
    if target is None:
        return None
    actor, index = target
    sequences = copy.deepcopy(base.sequences)
    sequences[actor][index]["status"] = "error"
    step = sequences[actor][index]["step"]
    return _same_order(base, sequences, status="failed"), ("/status", f"/steps/{step}/status")


def run_truncated(base: Base, site: int):
    """The run stops early: a valid prefix without a terminal event."""
    trace = base.trace()
    cuts = [(cut,) for cut in range(2, len(trace) - 1)]
    target = _pick(cuts, base, "run_truncated", site)
    if target is None:
        return None
    return trace[:target[0]], ("/status",)


# Invalid: contract or lifecycle violations.

def _invalid_edit(base: Base, operator: str, site: int, kind: str, edit: Callable[[list[dict], int], None]):
    target = _pick(_positions(base, kind), base, operator, site)
    if target is None:
        return None
    sequences = copy.deepcopy(base.sequences)
    actor, index = target
    edit(sequences[actor], index)
    return _same_order(base, sequences), ()


def duplicate_tool_result(base: Base, site: int):
    def edit(events, index):
        events.insert(index + 1, copy.deepcopy(events[index]))
    return _invalid_edit(base, "duplicate_tool_result", site, "tool_finished", edit)


def result_before_start(base: Base, site: int):
    """Swap a call's start and result; the event multiset is unchanged."""
    def edit(events, index):
        result = _index(events, "tool_finished", call=events[index]["call"])
        events[index], events[result] = events[result], events[index]
    return _invalid_edit(base, "result_before_start", site, "tool_started", edit)


def premature_step_finish(base: Base, site: int):
    """Move a step's end before its first tool result; the multiset is unchanged."""
    def edit(events, index):
        finished = events.pop(index)
        events.insert(_index(events, "tool_finished", step=finished["step"]), finished)
    return _invalid_edit(base, "premature_step_finish", site, "step_finished", edit)


def orphan_tool_result(base: Base, site: int):
    def edit(events, index):
        del events[index]
    return _invalid_edit(base, "orphan_tool_result", site, "tool_started", edit)


def unknown_field(base: Base, site: int):
    """A free-text field the content-free contract forbids."""
    def edit(events, index):
        events[index]["prompt"] = "synthetic prompt text"
    return _invalid_edit(base, "unknown_field", site, "tool_started", edit)


def sequence_gap(base: Base, site: int):
    """Drop one usage event without renumbering the later events."""
    trace = base.trace()
    target = _pick([(i,) for i, e in enumerate(trace) if e["type"] == "usage"], base, "sequence_gap", site)
    if target is None:
        return None
    return trace[:target[0]] + trace[target[0] + 1:], ()


def event_after_terminal(base: Base, site: int):
    trace = base.trace()
    if site:
        return None
    actor = sorted(base.sequences)[0]
    late = dict(v=1, seq=len(trace), run=RUN, type="step_started", actor=actor, step=f"{actor}-late")
    return trace + [late], ()


# Valid changes that the default comparison ignores by design.

def concurrent_result_order(base: Base, site: int):
    target = _pick(_steps(base, lambda events: sum(e["type"] == "tool_finished" for e in events) >= 2),
                   base, "concurrent_result_order", site)
    if target is None:
        return None
    actor, step = target
    sequences = copy.deepcopy(base.sequences)
    events = sequences[actor]
    first, second = [i for i, e in enumerate(events) if e["type"] == "tool_finished" and e["step"] == step][:2]
    events[first], events[second] = events[second], events[first]
    return _same_order(base, sequences), ()


def usage_shifted(base: Base, site: int):
    """Move input tokens between two steps of one actor; the total is unchanged."""
    target = _pick([(actor,) for actor in sorted(base.sequences)], base, "usage_shifted", site)
    if target is None:
        return None
    sequences = copy.deepcopy(base.sequences)
    first, second = [e for e in sequences[target[0]] if e["type"] == "usage"][:2]
    moved = 1 + number(base.seed, "usage_shifted", target[0]) % 9
    first["input_tokens"] -= moved
    second["input_tokens"] += moved
    return _same_order(base, sequences), ()


# category -> operator name -> (function, sites per base)
OPERATORS: dict[str, dict[str, tuple[Operator, int]]] = {
    "control": {
        "identical": (identical, 1),
        "reinterleaved": (reinterleaved, 2),
        "run_renamed": (run_renamed, 1),
    },
    "fault": {
        "tool_result_digest": (tool_result_digest, 3),
        "tool_status": (tool_status, 3),
        "tool_name": (tool_name, 3),
        "tool_call_dropped": (tool_call_dropped, 3),
        "tool_call_added": (tool_call_added, 3),
        "checkpoint_digest": (checkpoint_digest, 3),
        "checkpoint_order": (checkpoint_order, 3),
        "usage_tokens": (usage_tokens, 3),
        "step_failed": (step_failed, 3),
        "run_truncated": (run_truncated, 3),
    },
    "invalid": {
        "duplicate_tool_result": (duplicate_tool_result, 2),
        "orphan_tool_result": (orphan_tool_result, 2),
        "result_before_start": (result_before_start, 2),
        "premature_step_finish": (premature_step_finish, 2),
        "unknown_field": (unknown_field, 2),
        "sequence_gap": (sequence_gap, 2),
        "event_after_terminal": (event_after_terminal, 1),
    },
    "ignored_by_design": {
        "concurrent_result_order": (concurrent_result_order, 2),
        "usage_shifted": (usage_shifted, 2),
    },
}


def cases(seed: int = SEED, bases: int = BASES) -> list[Case]:
    """All labelled pairs, in a fixed order."""
    found = []
    for index in range(bases):
        run = base(index, seed)
        baseline = run.trace()
        for category, operators in OPERATORS.items():
            for name, (operator, sites) in operators.items():
                for site in range(sites):
                    produced = operator(run, site)
                    if produced is None:
                        continue
                    candidate, paths = produced
                    found.append(Case(f"b{index:02d}-{name}-{site}", category, name, index, run.seed, site,
                                      copy.deepcopy(baseline), candidate, tuple(paths)))
    return found

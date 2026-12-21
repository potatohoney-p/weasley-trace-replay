# 100 recorded tau2-bench airline episodes: replay, resume and two-agent comparison

**Evidence label: recorded third-party data.** The episodes are runs of real
models (agent and user simulator) in tau2-bench's simulated airline
environment, recorded by Sierra Research in June 2025. The customers,
reservations and airline database are simulated by tau2-bench. No model, tool
or provider was run for this experiment, and no trace was captured from a live
runtime by this project.

```sh
python -m demos.tau2_airline            # prints the result JSON
python -m demos.tau2_airline --check    # recomputes it and compares with tau2-airline-result.json
```

The run is deterministic, offline and takes under a second. CI runs the
`--check` form on Ubuntu and Windows. Output:
[`tau2-airline-result.json`](tau2-airline-result.json).

## Data

[`examples/tau2-airline/episodes.jsonl`](../examples/tau2-airline/episodes.jsonl)
is copied unmodified from
[weasley-agent-bench](https://github.com/potatohoney-p/weasley-agent-bench)
(commit `a64728b`), which extracted it from two tau2-bench result files at
upstream commit `05736c2` (MIT, Copyright (c) 2025 Sierra Research). The copy,
its pinned canonical digest, the upstream file hashes and the write-tool list
are in [`provenance.json`](../examples/tau2-airline/provenance.json); the loader
refuses the file if the digest differs.

- 100 episodes: trial 0 of each of the 50 airline tasks, for two recorded
  agents, gpt-4.1-2025-04-14 (here "baseline") and o4-mini-2025-04-16
  ("candidate"), with gpt-4.1-2025-04-14 as the user simulator in both.
- Per episode: IDs, seed, termination reason (`user_stop` in all 100), the
  assistant's tool calls in order (name, arguments, recorded error flag) and the
  reward fields tau2-bench recorded.
- Not in the data: dialogue text, tool outputs, native call IDs, token usage,
  and trials 1-3.

The tasks predate later tau2-bench task fixes; upstream keeps these results as a
historical record. Nothing here measures either model today.

## Projection: `tau2-recorded-calls-v1`

`weasley_trace_replay.tau2.adapt_call_record` turns one episode into a v1
trace: `run_started`, one `step_started` (actor `assistant`, step
`conversation`), a `tool_started`/`tool_finished` pair per recorded call in
order, `step_finished` and `run_finished completed`. Unknown fields, a terminal
other than `user_stop`, a non-boolean error flag, a tool name that is not a v1
identifier, non-object arguments and non-finite numbers are rejected before any
event is returned.

Because the source has no tool outputs and no call IDs, two fields are
derived, and the adapter's `derived` block says so:

| Trace field | Meaning in this profile |
| --- | --- |
| `call` | Position in the recorded call order: `call-000`, `call-001`, ... |
| `tool_finished.digest` | SHA-256 of the call's canonical JSON **arguments**, not of a tool result. A changed digest means changed arguments. |
| `tool_finished.status` | The recorded error flag: `true` gives `error`, `false` gives `ok` |
| `run_finished.status` | The recorded conversation boundary, not task success |

Rewards are never interpreted by the adapter; the experiment copies them from
the source rows and sets them beside the comparison.

## What is checked

1. **Every episode against a literal oracle.** For each of the 100 episodes,
   the oracle in `demos/tau2_airline.py` writes the expected events and the
   expected replay report at every event boundary directly from the source row,
   without calling the adapter or replay. The adapter's events must equal the
   oracle's, and the replay report must equal the oracle's report.
2. **Replay and verified resume at every boundary.** At each of the 1,776 event
   boundaries (100 episodes, 688 tool calls), `replay(prefix, allow_partial=True)`
   must equal the oracle, and a snapshot of the prefix, serialized and parsed
   again, must resume with the remaining events to exactly the full report.
3. **Two-agent comparison per task.** For each of the 50 tasks, the two agents'
   recorded runs are compared with `compare()`, once on the full traces and once
   on the write calls only. Write calls are the six airline tools that change
   the database in tau2-bench (`book_reservation`, `cancel_reservation`,
   `send_certificate`, `update_reservation_baggages`,
   `update_reservation_flights`, `update_reservation_passengers`). Each change
   path is classified as a call present in one run only, a different tool at the
   same position, the same tool with different arguments, or a different error
   flag; no other path occurred.

## Results

All 100 episodes were accepted and replayed to `completed`. At all 1,776
boundaries the partial replay equalled the oracle and the verified resume
equalled full replay. The single episode used earlier by the
[one-episode compatibility check](tau2-compatibility.md) (task 46, o4-mini) is
one of these 100; both adapters give it the same tool and status.

**How often do the two recorded runs of a task differ?** (50 task pairs)

| Comparison | Equivalent | Different |
| --- | --- | --- |
| Final run status only | 50 | 0 |
| Full traces (`compare`) | 2 | 48 |
| Write calls only (`compare` on the write-call projection) | 24 | 26 |

On the full traces, 39 of the 50 pairs made a different number of calls. The
first differing call position had a median of 2 (range 0-24; position 0 in 9
pairs). Across the 48 differing pairs the changes were: 136 calls present in
one run only, 102 positions with a different tool, 19 with the same tool and
different arguments, and 2 with a different error flag.

**Write calls against the outcome tau2-bench recorded.**

- In all 24 pairs whose write calls were equivalent, the two runs also had the
  same recorded database match and the same recorded reward (24 of 24).
- In all 12 pairs whose recorded database match differed, the write calls
  differed (12 of 12), and in all 12 the first write call already differed
  (position 0).
- The recorded reward was equal in 39 pairs. In 37 of them the full traces
  differed, and in 15 the write calls differed: 12 where neither run was
  rewarded and 3 where both were. In those 3 the reward hides a behavioural
  difference that the trace comparison reports:
  - task 13: gpt-4.1's only write call (`update_reservation_flights`) has the
    error flag set; o4-mini made no write call;
  - task 22: both made the same three write calls in the same order; the
    `update_reservation_baggages` arguments differ (the source rows show that
    only `payment_id` differs);
  - task 25: o4-mini's first `book_reservation` has the error flag set and
    different arguments, and it then called `book_reservation` again; gpt-4.1
    called it once.

**Reading these numbers.** The first bullet is what one should expect if the
recorded database outcome depends only on the write calls and their order, so
it is a consistency check on real recorded data rather than a discovery. The
useful output is the localisation: which call, at which position, and of which
kind, made two runs with the same or different reward differ.

## Limits

- **Single agent, one step, calls in sequence.** The projection has no
  concurrency, checkpoints or usage, so the interleaving and actor-local
  features of replay are not exercised here; they are covered only by the
  synthetic benchmark.
- **Calls are aligned by position.** One extra early call shifts every later
  position, so change counts overstate how different two runs are; the first
  differing position is the more robust signal. An alignment-based comparison is
  not implemented.
- **Trial 0 only.** The two runs of a task are two different agents, so this
  says nothing about how often one agent's repeated runs differ.
- **No tool outputs.** A changed tool result is invisible here; only names,
  arguments, error flags and order are compared.
- **Rewards are copied, not recomputed**, and the tasks are the June 2025
  versions.
- This is recorded third-party benchmark data, not a trace captured from a live
  runtime by this project.

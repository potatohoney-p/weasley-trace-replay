# 400 recorded tau2-bench airline episodes: replay, resume and run-to-run comparison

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

The run is deterministic and offline and takes a few seconds. CI runs the
`--check` form on Ubuntu and Windows. Output:
[`tau2-airline-result.json`](tau2-airline-result.json).

## Data

[`examples/tau2-airline/`](../examples/tau2-airline/provenance.json) holds two
files copied unmodified from
[weasley-agent-bench](https://github.com/potatohoney-p/weasley-agent-bench)
(`episodes.jsonl` at commit `a64728b`, `episodes-trials-1-3.jsonl` at
`7830f64`), which extracted them from two tau2-bench result files at upstream
commit `05736c2` (MIT, Copyright (c) 2025 Sierra Research). The copies, their
pinned canonical digests, the upstream file hashes and the write-tool list are
in [`provenance.json`](../examples/tau2-airline/provenance.json); the loader
refuses a file whose digest differs.

- 400 episodes: all 4 recorded trials of each of the 50 airline tasks, for two
  recorded agents, gpt-4.1-2025-04-14 (here "baseline") and o4-mini-2025-04-16
  ("candidate"), with gpt-4.1-2025-04-14 as the user simulator in both.
- Trial t used the same simulation seed for both agents; each trial used a
  different seed (626729, 373753, 361454 and 1567). So two trials of one agent
  are reruns with a different seed, not identical repeats.
- Per episode: IDs, seed, termination reason (`user_stop` in all 400), the
  assistant's tool calls in order (name, arguments, recorded error flag) and the
  reward fields tau2-bench recorded.
- Not in the data: dialogue text, tool outputs, native call IDs and token usage.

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

1. **Every episode against a literal oracle.** For each of the 400 episodes,
   the oracle in `demos/tau2_airline.py` writes the expected events and the
   expected replay report at every event boundary directly from the source row,
   without calling the adapter or replay. The adapter's events must equal the
   oracle's, and the replay report must equal the oracle's report.
2. **Replay and verified resume at every boundary.** At each of the 6,728 event
   boundaries (400 episodes, 2,564 tool calls),
   `replay(prefix, allow_partial=True)` must equal the oracle, and a snapshot of
   the prefix, serialized and parsed again, must resume with the remaining
   events to exactly the full report.
3. **Pairs of recorded runs of the same task**, compared with `compare()`:
   the two agents in the same trial (200 pairs), and every two trials of one
   agent (6 per task, 300 pairs per agent). Each pair is compared once on the
   full traces and once on the write calls only: the six airline tools that
   change the database in tau2-bench (`book_reservation`,
   `cancel_reservation`, `send_certificate`, `update_reservation_baggages`,
   `update_reservation_flights`, `update_reservation_passengers`).

## Results

All 400 episodes were accepted and replayed to `completed`. At all 6,728
boundaries the partial replay equalled the oracle and the verified resume
equalled full replay. The single episode used earlier by the
[one-episode compatibility check](tau2-compatibility.md) (task 46, o4-mini,
trial 0) is one of these 400; both adapters give it the same tool and status.

**How often do two recorded runs of the same task differ?**

| Pairs of runs of one task | Pairs | Final status differs | Full traces differ | Write calls differ |
| --- | ---: | ---: | ---: | ---: |
| The two agents, same trial | 200 | 0 | 190 | 106 |
| gpt-4.1, two of its trials | 300 | 0 | 241 | 130 |
| o4-mini, two of its trials | 300 | 0 | 272 | 129 |

Over its 4 trials of a task, gpt-4.1 (temperature 0 for agent and user
simulator, per the recorded settings in
[`provenance.json`](../examples/tau2-airline/provenance.json)) produced 4 different full traces in 26 of
the 50 tasks and the same full trace in all 4 trials in 2; its write calls were
the same in all 4 trials in 21 tasks. For o4-mini the counts are 35, 1 and 19.
The trials differ in simulation seed, so this measures rerun-to-rerun variation
of the recorded setup, not the agent alone.

**Write calls against the outcome tau2-bench recorded** (all 800 pairs):

- In all 435 pairs with equivalent write calls (170 for gpt-4.1, 171 for
  o4-mini, 94 across agents), the recorded database match was equal. The
  recorded reward was equal in 433 of them; in the other 2 (task 11, o4-mini
  trial 1 against two other runs) the database part of the reward was 1.0 on
  both sides and the reward differed in tau2-bench's communicate check, which
  depends on dialogue that the data does not contain.
- In all 190 pairs whose recorded database match differed (62, 65 and 63), the
  write calls differed.
- Equal reward does not mean equal behaviour: the write calls differed in 68 of
  the 238 gpt-4.1 trial pairs with equal reward, 66 of 236 for o4-mini, and 47
  of 140 across agents.

**Detail for the two agents in trial 0** (50 pairs; per-task records are in the
result file):

- Full traces differ in 48 pairs and write calls in 26; 39 pairs made a
  different number of calls. The first differing call position had a median of
  2 (range 0-24; position 0 in 9 pairs). Across the 48 differing pairs the
  changes were: 136 calls present in one run only, 102 positions with a
  different tool, 19 with the same tool and different arguments, and 2 with a
  different error flag; no other path occurred.
- In all 12 pairs whose recorded database match differed, the first write call
  already differed (position 0).
- In 3 pairs both runs were rewarded but the write calls differed, so the
  reward hides a difference that the comparison reports:
  - task 13: gpt-4.1's only write call (`update_reservation_flights`) has the
    error flag set; o4-mini made no write call;
  - task 22: both made the same three write calls in the same order; the
    `update_reservation_baggages` arguments differ (the source rows show that
    only `payment_id` differs);
  - task 25: o4-mini's first `book_reservation` has the error flag set and
    different arguments, and it then called `book_reservation` again; gpt-4.1
    called it once.

**Reading these numbers.** That equivalent write calls came with equal recorded
database outcomes in all 435 pairs is what one should expect if the database
outcome depends only on the write calls and their order, so it is a
consistency check of the projection on real recorded data rather than a
discovery. The useful outputs are the rates at which reruns and agents diverge,
and the localisation: which call, at which position and of which kind made two
runs with the same or different reward differ.

## Limits

- **Single agent, one step, calls in sequence.** The projection has no
  concurrency, checkpoints or usage, so the interleaving and actor-local
  features of replay are not exercised here; they are covered only by the
  synthetic benchmark.
- **Calls are aligned by position.** One extra early call shifts every later
  position, so change counts overstate how different two runs are; the first
  differing position is the more robust signal. An alignment-based comparison is
  not implemented.
- **No tool outputs.** A changed tool result is invisible here; only names,
  arguments, error flags and order are compared.
- **Trials differ in seed**, so trial-to-trial variation mixes the agent's own
  variation with that of the seeded simulation.
- **Rewards are copied, not recomputed**, and the tasks are the June 2025
  versions.
- This is recorded third-party benchmark data, not a trace captured from a live
  runtime by this project.

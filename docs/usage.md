# Usage reference

Run these commands from the root of a checkout with Python 3.11 or later. The
package has no runtime dependencies and needs no API keys or network access.
The trace contract itself is specified in [design.md](design.md); the input
adapters are described in [adapters.md](adapters.md).

## Commands and exit codes

| Command | What it does |
| --- | --- |
| `replay TRACE [--allow-partial] [--report-version 2] [--report-format jsonl]` | Validate one trace and print its report. |
| `diff BASELINE CANDIDATE [--allow-partial] [--policy FILE \| --actor-traces] [--report-version 2]` | Replay both traces and compare their observations. |
| `snapshot PREFIX [--output FILE]` | Write a verification snapshot of a valid nonempty prefix. |
| `resume SNAPSHOT PREFIX SUFFIX [--allow-partial] [--report-version 2]` | Verify the snapshot against the whole prefix, then append the suffix. |

```sh
python -m weasley_trace_replay replay examples/completed.jsonl
python -m weasley_trace_replay replay examples/interrupted.jsonl --allow-partial
python -m weasley_trace_replay diff examples/completed.jsonl examples/drift.jsonl
```

The last command intentionally exits **1** and identifies a changed tool output
digest. Exit **0** means valid replay/equivalent comparison; **2** means an invalid
or unreadable trace. Omit `--allow-partial` to reject traces without a terminal
run event. Library callers receive detailed positional `TraceError` diagnostics;
the CLI deliberately emits a content-free error code.

Optional local installation: `python -m pip install --no-deps .` provides the
`weasley-trace-replay` command. Installation may fetch the build backend;
the commands above work directly from the checkout without installation.

## What a comparison does and does not establish

Observational equivalence requires stable actor/step/call identifiers and compares
only recorded evidence. It does not prove unrecorded side effects are equivalent,
validate model reasoning, or replace a real tokenizer. Checkpoints are opaque
digests; the tool does not restore application state from them. A failed tool can
be handled inside a successful step; a failed step cannot end a completed run.

## Verified snapshots and incremental replay

```sh
python -m weasley_trace_replay snapshot examples/interrupted.jsonl --output snapshot.json
# The suffix holds only the remaining events, with their original seq (3-11).
python -m weasley_trace_replay resume snapshot.json examples/interrupted.jsonl examples/completed-suffix.jsonl
```

The resume command prints the same report as `replay examples/completed.jsonl`
(checked in `tests/test_snapshots.py`).
`snapshot` accepts any nonempty valid prefix, including completed/failed/cancelled
runs. `resume` requires a terminal result unless `--allow-partial` is supplied.
Both print JSON to stdout; malformed snapshots and traces use the same content-free
error and exit 2 as replay. A terminal snapshot accepts an empty suffix only.

`snapshot --output PATH` writes the same JSON as UTF-8 to a new file instead of
stdout. An existing PATH is never replaced (exit 2). Prefer it to shell
redirection on Windows: in Windows PowerShell 5.1, `>` re-encodes output as
UTF-16LE, which the readers reject. Trace and snapshot readers accept UTF-8 with
or without one leading byte-order mark (for example from
`Out-File -Encoding utf8`); a BOM anywhere else, or another encoding, exits 2.

```python
from weasley_trace_replay import ReplayState, read_snapshot, serialize_snapshot, snapshot

saved = snapshot(prefix_events)
serialized = serialize_snapshot(saved)  # canonical strict snapshot JSON
cursor = ReplayState.from_snapshot(saved, prefix_events)
cursor.extend(suffix_events)
report = cursor.report()                # identical to full replay
```

The convenience `resume(saved, prefix, suffix, allow_partial=False)` returns that
same report. `read_snapshot(path)` parses and validates shape, but does not verify
the recorded history. Verification requires the entire original prefix: its
version, count, canonical event digest, and every saved state field must agree
with fresh replay. The reconstructed SHA-256 context then hashes the suffix;
a saved digest is never used as a hash seed.

This is a verified replay boundary, not constant-time restart or an authenticated
checkpoint. Prefix replay still costs time; each incremental append stages only the containers it may mutate for atomic
rejection. Usage events do not traverse historical steps or tools. History still
grows without compaction; changed history maps are shallow-copied and some
transitions still scan history. This is not constant-time or bounded-state replay. Snapshots do
not restore a real agent process, replay tools, or recover opaque checkpoint data.
Anyone who can edit both prefix and snapshot can produce a new consistent pair.

## Explicit resource comparison policies

Default `compare(left, right)` and `diff` still compare recorded observations
exactly (apart from run identity/interleaving metadata, as before). Opt into a
versioned token policy only when your experiment justifies a specific tolerance:

```json
{"policy_version": 1, "usage_tolerances": {"input_tokens": 8, "output_tokens": 2}}
```

```sh
python -m weasley_trace_replay diff baseline.jsonl candidate.jsonl --policy policy.json
```

`usage_tolerances` is an explicit allowlist of the two aggregate token fields.
Each nonnegative integer is an **absolute, symmetric** tolerance: a change is
accepted iff `abs(candidate - baseline) <= tolerance`. Unlisted fields remain
exact; zero permits no difference. There are no percentages, automatic estimates,
or inferred budgets. Missing or malformed **report usage fields** are rejected,
never treated as zero. Replay has always initialized aggregate usage to zero:
by default (report v1), a valid trace with no usage events and one with explicit
0/0 usage compare the same. Opt-in report v2 distinguishes recorded usage-event
presence as described below, but does not prove measurements are complete or true.
Only these token fields can be tolerated: actor/step/call identity, outcomes,
tool result digests, checkpoints and unfinished work retain exact comparison.

The policy result separates `exact_equivalent` from policy `equivalent`, includes
all rejected `changes` and all `tolerated_changes` (with delta and configured
limit), and records `policy_sha256`. Exit 0 means acceptance under that policy,
not exact equality or semantic equivalence; exit 1 means remaining drift; exit 2
means invalid/unreadable input. Errors remain content-free. Policies are strict
JSON with duplicate/unknown fields rejected and a default 64 KiB reader limit.

Library callers use `compare_with_policy(left, right, policy)` on reports returned
by replay/resume and `read_policy(path)`. The digest hashes ASCII canonical JSON
(sorted keys, compact separators, escaped non-ASCII, no trailing newline).
Key order/whitespace do not affect it. An absent allowlist entry and an explicit
zero entry have distinct policy digests even though both enforce exactness.
This digest identifies the supplied policy, not its author or appropriateness.

The resource-policy examples are synthetic. A permissive tolerance can accept a large
usage difference; choosing it is the caller's responsibility. Acceptance does not
establish task quality, tokenizer correctness, cost, speed, real runtime behavior,
or authenticity. The API validates policy and usage, not arbitrary hand-made report
provenance or the entire report schema; use replay-produced reports.

## Recorded usage-event presence (opt-in report v2)

```sh
python -m weasley_trace_replay replay examples/interrupted.jsonl --allow-partial --report-version 2
python -m weasley_trace_replay diff examples/completed.jsonl examples/drift.jsonl --report-version 2
```

Library callers pass `report_version=2` to `replay`, `resume`, or
`ReplayState.report`. The v2 report adds `usage_observation` with sorted
`recorded_steps` and `unrecorded_steps` lists partitioning all started step IDs.
A step is recorded when at least one valid `usage` event appeared, even if both
counts were zero. A step without such an event remains unrecorded, including in
partial, cancelled, or failed traces. No token count is invented or estimated.

Comparison requires matching report versions. V2 compares this partition exactly;
resource policies cannot tolerate its changes. A zero-usage event removed from
one step is therefore visible even when aggregate usage is unchanged. The default
v1 reports and CLI output are unchanged. Both traces omitting usage still compare
equal: equivalence is not a requirement that measurements exist. Repeated usage
events on an already recorded step do not change presence (their tokens still
sum normally). Neither presence nor an empty unrecorded list proves full billing
coverage, real provider activity, correct tokenization, or authenticity.

Trace events and snapshots remain v1. Presence is not serialized into the v1
snapshot: verified-prefix resume reconstructs it by replaying the required prefix,
then updates it from the suffix. Existing snapshots remain usable. This retains
prefix replay costs and is not constant-time process recovery.

## Incremental report output

`replay --report-format jsonl` validates into temporary disk history and streams
individual v1 observations without materializing full report maps. Default JSON
output remains unchanged. Require exit 0 and the terminal completion record;
partial output is not a report. The library exposes `SQLiteReplayState.iter_report`.
See [the transport, cleanup and resource contract](incremental-report.md).
This does not stream snapshots or add real-agent performance evidence. Combining
`--report-format jsonl` with `--report-version 2` is rejected with exit 2.

## Optional actor-local trace fidelity

`diff --actor-traces` additionally requires exact recorded event sequences per
actor while ignoring global interleaving and run identity. This can detect local
call-order changes that intentionally compare equal under the default observation
oracle. It is stricter even for overlapping calls and usage segmentation, not a
causal or semantic equivalence claim. It cannot be combined with `--policy`.
It uses v1 observations; combining it with `--report-version 2` is rejected with
exit 2 rather than silently discarding the requested version.
See [the contract and synthetic examples](actor-traces.md).

## Optional SQLite history

For growing histories, the opt-in library backend
`weasley_trace_replay.sqlite_history.SQLiteReplayState` keeps exact steps, calls
and checkpoints in a new SQLite file. Appends avoid growing Python history maps;
full reports and snapshots still materialize the history. See the
[API, failure contract and resource protocol](../experiments/history-storage.md).
This does not compact history or resume a runtime process.

## Input limits

EOF without a final newline is accepted if the last JSON object is complete.
Torn JSON is rejected even in partial mode. Each input line is bounded, by default
to 65,536 bytes not counting its `\n` or `\r\n` terminator (boundary tests in
`tests/test_replay.py`), while the reconstructed step/tool maps grow with the
trace. Snapshot reads are capped at 16 MiB by default, including in the CLI;
library callers may explicitly increase `read_snapshot(max_bytes=...)`.
Bounded-state compaction remains future work.

## Installed distribution validation

CI also builds a wheel and runs `python scripts/check_installed.py dist` on every
supported OS/Python matrix entry. The checker requires exactly one wheel, creates
a temporary virtual environment, installs that artifact with `--no-index --no-deps`,
and runs the installed console entry point outside the checkout with `PYTHONPATH`
and `PYTHONHOME` removed. An isolated `python -I` import must resolve inside the new
environment; module and console replay outputs must agree. It covers synthetic
replay, exact/policy comparison, partial traces, snapshots, verified resume, and
content-free invalid-input exit codes. This validates distribution wiring, not a
real runtime, performance result, release publication, or all possible inputs.

To reproduce, build with `python -m pip wheel --no-deps --wheel-dir dist .`, then
run `python scripts/check_installed.py dist`. Building may fetch the declared
setuptools build dependency; installation and smoke cases do not fetch packages.
Use a fresh output directory (or pass one wheel path) rather than selecting an
arbitrary artifact from a directory containing multiple wheels.

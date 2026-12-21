# Replay cost before and after selective staging (`62b02b2`)

The October records of the [scaling](../scaling.md) and
[history storage](../history-storage.md) evaluators measured `replay.py` as it
was before commit `62b02b2` ("perf: stage only affected in-memory replay
containers") changed how each append stages state. This folder holds a
same-session before/after comparison, made on 2026-12-21 on one macOS host with
the evaluators unchanged. In the same session the "current" tree's first
measured pass replaced [`../scaling-result.json`](../scaling-result.json) and
[`../history-storage-result.json`](../history-storage-result.json).

All workloads are synthetic. These are not runtime, model or production
measurements.

## Source trees

Each tree was a `git worktree` of one commit. The evaluators record the
SHA-256 of each source file's newline-normalized text, which equals the SHA-256
of the git blob contents, so the measured code is identified exactly.

| Label in the summaries | Commit | `replay.py` SHA-256 | Tree state |
| --- | --- | --- | --- |
| `before` (scaling) | `4a9fe77f838a0fc7a591b84632e8eb24dac66be9` | `243d124e…` | Clean. Adds the scaling evaluator; its `replay.py` is identical to `312ef81`, the parent of `62b02b2`. |
| `after` (scaling) | `62b02b202ab5b9d1365a2057791ed7d4c819e8d6` | `2e3712ca…` | `62b02b2` alone on top of `312ef81`. The commit has no `demos/scaling.py`, so the evaluator from `4a9fe77` was copied in unchanged (`benchmark_sha256` `398157ee…` in every run); the summary lists the tree as dirty with that one added file. |
| `before` (history storage) | `38c51787c5007ac3e664c304ba6b079a6a653db1` | `243d124e…` | Clean. Head of the SQLite history branch; `sqlite_history.py`, `demos/history_storage.py` and `demos/scaling.py` are identical to the current tree. |
| `current` | `fc428936d60314a6f61c2f8027bca35181eb5de4` | `ebd2695d…` | Clean. Besides `62b02b2`, its `replay.py` also contains `2a2f356`, `c81505c`, `37ebd7d`, the integration merge `7febcc6`, `3736352` and `ba8ff25`. |

## Protocol, commands and environment

The driver is [`../perf_compare.py`](../perf_compare.py). For each evaluator it
runs one warmup pass per tree with `--repeats 1` and discards it, then two
measured passes, the second in reverse tree order. Every evaluator sample is a
fresh interpreter with `PYTHONHASHSEED=0`; imports and fixture construction
happen before the timed region, and the timed call is the first call of the
operation in that process. Per tree and cell this gives n = 10 samples for
scaling (2 passes x 5 repeats) and n = 6 for history storage (2 passes x 3
repeats). Tables show the median with the [minimum-maximum] range over those
samples; the summaries also hold quartiles, per-pass medians, every raw sample,
and per run the command, time, 1/5/15-minute load averages and the SHA-256 of
the evaluator's output.

```sh
git worktree add --detach ../tree-before 4a9fe77
git worktree add --detach ../tree-after 62b02b2
git show 4a9fe77:demos/scaling.py > ../tree-after/demos/scaling.py
git worktree add --detach ../tree-history-before 38c5178
git worktree add --detach ../tree-current fc42893
cd ../tree-current
python -m experiments.perf_compare scaling --tree before=../tree-before \
    --tree after=../tree-after --tree current=. --passes 2 --repeats 5 \
    --raw-dir ../perf-out/raw --output ../perf-out/scaling-summary.json \
    --markdown ../perf-out/scaling-table.md
python -m experiments.perf_compare history_storage --tree before=../tree-history-before \
    --tree current=. --passes 2 --repeats 3 \
    --raw-dir ../perf-out/raw --output ../perf-out/history-storage-summary.json \
    --markdown ../perf-out/history-storage-table.md
```

All outputs go to a directory outside the measured trees. The driver records
`git status` of every tree at the start of each comparison, so outputs written
inside `tree-current` by the first run would have made the second run record
that tree as dirty; both summaries record it as clean. The two summaries were
then copied into this folder. The raw outputs and Markdown tables are not
committed: the summaries hold every measured sample, and the tables below
match the Markdown tables.

The worktrees were removed afterwards. The `current` tree's first measured pass
(`scaling-current-pass1.json` and `history_storage-current-pass1.json` in the
raw directory) became the two top-level result files; their SHA-256 equals the
`output_sha256` recorded for that run in the summaries.

| Item | Value |
| --- | --- |
| Host | macOS 27.2.1 (Darwin 27.2.0), arm64, Apple M6, 12 logical CPUs |
| Python | CPython 3.12.16 (Clang 21.0.0), SQLite 3.55.0 |
| Time (UTC) | 2026-12-21, scaling 11:48-11:50, history storage 11:50-11:52 |
| Host load | Shared with other workloads; the 1-minute load average was between 3.25 and 4.11 around every measured run |

Every sample passed the evaluators' independent full-report oracle, and all
trees produced the same trace and report fingerprints for each size. These
fingerprints also equal the October records (for 2,050 events, trace
`2d70ecf6…` and report `9d87a6ed…`).

## Scaling: replay and verified resume

File: [`scaling-summary.json`](scaling-summary.json). Times in ms; peaks are
traced Python allocation in KiB, which did not vary between samples.

| Events | Tree | Replay ms | Verified resume ms | Replay peak KiB | Verified resume peak KiB |
| ---: | --- | ---: | ---: | ---: | ---: |
| 130 | before | 5.372 [4.622-6.022] | 4.813 [4.696-6.099] | 35.321 | 36.009 |
| 130 | after | 0.554 [0.536-0.651] | 0.638 [0.629-0.670] | 36.813 | 38.274 |
| 130 | current | 0.551 [0.542-0.733] | 0.646 [0.636-0.880] | 37.524 | 38.985 |
| 514 | before | 60.087 [57.822-64.945] | 60.885 [59.374-64.154] | 128.563 | 128.603 |
| 514 | after | 2.049 [2.036-2.108] | 2.360 [2.339-2.463] | 128.767 | 128.806 |
| 514 | current | 2.680 [2.070-4.176] | 2.631 [2.366-3.541] | 130.978 | 131.017 |
| 2,050 | before | 897.989 [875.480-1,012.579] | 893.869 [873.968-969.211] | 504.813 | 504.853 |
| 2,050 | after | 10.016 [9.783-12.438] | 10.875 [10.793-15.387] | 505.017 | 505.056 |
| 2,050 | current | 10.128 [9.727-13.027] | 11.482 [10.861-14.118] | 513.228 | 513.267 |

For the 2,050-event history, the median replay time was 898 ms before
`62b02b2` and 10.0 ms after it, and the sample ranges do not overlap. Before
the change every append copied the accumulated history, and each roughly
fourfold increase in events raised the median by 11-15x; after it, by 3.7-4.9x.
With 10 samples on a shared host, only the
order of magnitude of the difference is supported, not a precise speedup.
`after` and `current` overlap at every size; no difference between them is
claimed. Peak traced allocation barely changed (504.813 to 505.017 KiB for
2,050-event replay); the traced region also builds the detached final report,
which `62b02b2` does not change.

## History storage: append and report

File: [`history-storage-summary.json`](history-storage-summary.json). Here
`before` is `38c5178`. Times in ms; allocation peaks and database sizes did not
vary between samples.

| Events | Tree | Memory append ms | SQLite append ms | Memory append peak KiB | SQLite append peak KiB | Memory report peak KiB | SQLite report peak KiB | Database KiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 130 | before | 4.671 [4.575-5.061] | 22.133 [21.125-23.259] | 30.864 | 22.703 | 22.056 | 31.794 | 44.000 |
| 130 | current | 0.473 [0.461-0.476] | 22.610 [21.510-23.699] | 22.334 | 22.703 | 22.056 | 31.794 | 44.000 |
| 514 | before | 57.033 [56.802-57.630] | 89.391 [85.641-94.228] | 114.952 | 23.031 | 80.931 | 118.395 | 72.000 |
| 514 | current | 1.789 [1.780-2.128] | 93.074 [89.643-96.262] | 63.027 | 23.031 | 80.931 | 118.395 | 72.000 |
| 2,050 | before | 867.192 [852.956-959.500] | 384.360 [364.565-409.420] | 450.953 | 23.062 | 317.931 | 468.582 | 176.000 |
| 2,050 | current | 9.335 [8.845-9.843] | 411.917 [381.924-419.471] | 217.778 | 23.062 | 317.931 | 468.582 | 176.000 |

The append-only boundary isolates the staging cost. For the in-memory backend at
2,050 events, the median append time fell from 867 ms to 9.3 ms, and the traced
append peak fell from 450.953 KiB to 217.778 KiB. The SQLite backend's code is
identical in both trees: its allocation peaks and database sizes are unchanged,
and its append-time ranges overlap, so no SQLite speed change is claimed.
Report allocation peaks are identical, because report construction did not
change.

## Relation to the October records

The October records were made on Windows 11 with CPython 3.14.5 and remain in
the git history at commit `86fe8b5`. They are not comparable in absolute terms
with these: the operating system, CPU, Python version and host load all differ.
For example, the October SQLite append at 2,050 events took 22,240.653 ms
there against 384-412 ms medians here with identical SQLite backend code; the
cost of per-event durable commits depends on the operating system and storage.
Traced allocation peaks also differ slightly between the two environments
(509.200 KiB there against 504.813 KiB here for pre-`62b02b2` replay of 2,050
events).

## What this does not show

These are synthetic workloads on one shared macOS host, with 10 or 6 samples per
cell. There are no confidence intervals or significance tests. The results do
not establish bounded memory, production throughput or behaviour on other
platforms. The evaluator protocols, correctness gates and measurement boundaries
are described in [`../scaling.md`](../scaling.md) and
[`../history-storage.md`](../history-storage.md).

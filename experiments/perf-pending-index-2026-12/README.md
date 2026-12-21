# Replay cost before and after the per-step pending count (`3fc5f52`)

Before commit `3fc5f52` ("perf(replay): count running calls per step instead
of scanning"), every `step_finished` event scanned all tool calls recorded so
far to check that none of the step's calls was still running. The benchmark
profile at `7ee731f` put 62.5% of profiled replay time at 32,770 events in that
scan (16,797,696 profiled generator calls in one replay). The commit keeps a count of
running calls per step instead, outside the replay state, so snapshots, reports
and the snapshot format are unchanged.

This folder holds a same-session before/after comparison made on 2026-12-21
with the [`perf_compare`](../perf_compare.py) protocol of
[perf-refresh-2026-12](../perf-refresh-2026-12/README.md), extended to the five
sizes that `python -m bench` times. All workloads are synthetic. These are not
runtime, model or production measurements.

## Source trees

| Label | Commit | `replay.py` SHA-256 | Tree state |
| --- | --- | --- | --- |
| `before` | `5e3ff90c60292de50e3a5473f6c426456f96c9d9` | `ebd2695d…` | Clean. The parent of `3fc5f52`; its `replay.py` is the `current` tree of perf-refresh-2026-12. |
| `after` | `3fc5f52385fb67d0cff4fc189e75bbb8c2cce242` | `28d28d73…` | Clean. Only `replay.py` and a new test file differ from `before`. |

Both trees ran the same evaluator (`demos/scaling.py`, `benchmark_sha256`
`398157ee…`).

## Protocol, commands and environment

The protocol is the one described in
[perf-refresh-2026-12](../perf-refresh-2026-12/README.md#protocol-commands-and-environment):
one discarded warmup pass per tree, then two measured passes in alternating
tree order, each evaluator sample a fresh interpreter with `PYTHONHASHSEED=0`.
With `--repeats 5` that gives n = 10 samples per tree and cell.

```sh
git worktree add --detach ../tree-before 5e3ff90
git worktree add --detach ../tree-after 3fc5f52
cd ../tree-after
python -m experiments.perf_compare scaling --tree before=../tree-before \
    --tree after=. --passes 2 --repeats 5 --rounds 4 16 64 256 1024 \
    --raw-dir ../perf-out/raw --output ../perf-out/scaling-summary.json \
    --markdown ../perf-out/scaling-table.md
```

Outputs went to a directory outside both trees, and the summary records both
trees as clean. The summary was then copied into this folder unchanged; the raw
outputs and the Markdown table are not committed, because the summary holds
every sample and the table below equals the Markdown table. The worktrees were
removed afterwards.

| Item | Value |
| --- | --- |
| Host | macOS 27.2.1 (Darwin 27.2.0), arm64, Apple M6, 12 logical CPUs |
| Python | CPython 3.12.16 (Clang 21.0.0) |
| Time (UTC) | 2026-12-21, 15:59-16:02, about 2 minutes 20 seconds in all |
| Host load | Shared with other workloads; the 1-minute load average was between 1.18 and 1.29 around every run |

Every sample passed the evaluator's independent full-report oracle, and both
trees produced the same trace and report fingerprints at every size (for 2,050
events, trace `2d70ecf6…` and report `9d87a6ed…`, as in perf-refresh-2026-12).

## Results

File: [`scaling-summary.json`](scaling-summary.json). Times in ms, median
[minimum-maximum] over n = 10; peaks are traced Python allocation in KiB,
which did not vary between samples.

| Events | Tree | Replay ms | Verified resume ms | Replay peak KiB | Verified resume peak KiB |
| ---: | --- | ---: | ---: | ---: | ---: |
| 130 | before | 0.522 [0.510-0.568] | 0.609 [0.594-0.626] | 37.524 | 38.985 |
| 130 | after | 0.516 [0.512-0.530] | 0.610 [0.593-0.618] | 37.907 | 39.251 |
| 514 | before | 1.996 [1.964-2.043] | 2.317 [2.193-2.365] | 130.978 | 131.017 |
| 514 | after | 1.937 [1.913-2.101] | 2.233 [2.181-2.253] | 131.243 | 131.282 |
| 2,050 | before | 9.541 [9.281-9.603] | 10.604 [10.300-10.637] | 513.228 | 513.267 |
| 2,050 | after | 8.124 [7.954-8.266] | 9.171 [9.057-9.295] | 513.493 | 513.532 |
| 8,194 | before | 67.414 [66.216-68.368] | 71.445 [70.310-72.547] | 2,034.228 | 2,034.267 |
| 8,194 | after | 46.382 [46.109-47.566] | 50.110 [49.791-50.229] | 2,034.493 | 2,034.532 |
| 32,770 | before | 737.904 [723.982-744.416] | 762.961 [754.255-792.454] | 7,799.384 | 7,799.423 |
| 32,770 | after | 387.764 [384.249-395.777] | 408.468 [403.820-454.928] | 7,799.649 | 7,799.688 |

- At 130 and 514 events the ranges overlap; no difference is claimed there.
- From 2,050 events up the ranges do not overlap. Median replay of the
  32,770-event history went from 738 ms to 388 ms, roughly half. With 10
  samples per cell on a shared host, only that rough size of the change is
  supported, not a precise speedup.
- Log-log slope of median replay time against events, computed with
  `bench.timing.slope` from the medians in the summary: between the two largest
  sizes 1.726 before and 1.532 after; over all five sizes 1.304 and 1.188.
  For verified resume: 1.709 and 1.514 between the two largest sizes.
- The count costs about 0.3-0.4 KiB of extra peak allocation. It holds one
  entry per step that has running calls and drops an entry when it reaches
  zero, so it is bounded by the number of steps with pending calls, not by
  history length.

## What is still superlinear, and why

Replay is still superlinear after this change. The regenerated
[benchmark profile](../../bench/RESULTS.md#3-replay-timing-machine-specific)
at 32,770 events puts the largest share of profiled time, 27.8%, in
`dict.copy`: each append stages a shallow copy of the `steps` map (step
events) or the `tools` map (tool events) before the transition, so that a
rejected event leaves the committed state untouched and earlier staging views
never change (`tests/test_staging.py`). Removing those copies needs a different
atomicity design, for example running every check before any in-place
mutation; it is listed in the [roadmap](../../ROADMAP.md) rather than done here.

## What this does not show

These are synthetic workloads on one shared macOS host, with 10 samples per
cell and no confidence intervals or significance tests. The results do not
establish bounded memory, production throughput or behaviour on other
platforms. The evaluator's protocol, correctness gates and measurement
boundaries are described in [`../scaling.md`](../scaling.md).

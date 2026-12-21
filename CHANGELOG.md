# Changelog

No version has been tagged, released or published. `pyproject.toml` has said
`0.1.0` since the first commit, so everything below is unreleased work toward
that version. Commit hashes refer to this repository.

## Unreleased (0.1.0)

### 2026-12: evidence, packaging and documentation

Added

- `tau2.adapt_call_record` (profile `tau2-recorded-calls-v1`) and
  `python -m demos.tau2_airline`: 400 recorded tau2-bench airline episodes
  (recorded third-party data, copied unmodified from weasley-agent-bench, MIT;
  2 agents, 50 tasks, 4 trials) are checked against a literal oracle, replayed
  and resumed at all 6,728 event boundaries, and compared per task: the two
  agents in one trial, and two trials of one agent. `--check` compares with
  `experiments/tau2-airline-result.json` and runs in CI (`7e06dc2` for trial 0,
  extended to all 4 trials afterwards).
- `python -m bench` (also `make bench`): an offline benchmark that scores
  `diff` and `diff --actor-traces` (both with `--allow-partial`) and three
  baselines (byte diff, unordered events, final status only) on 612 seeded
  synthetic trace pairs, checks determinism across fresh processes and hash
  seeds, and times replay from 130 to 32,770 events. Results are in
  `bench/RESULTS.md` and `bench/results/`; `python -m bench --check`
  reproduces the deterministic part and runs in CI.
- `snapshot --output PATH` writes the snapshot as UTF-8 to a new file, so the
  resume example works where shell redirection re-encodes output (Windows
  PowerShell 5.1). Trace and snapshot readers accept one leading UTF-8 BOM.
- CI runs on pushes to `main`, weekly on `main` and on manual dispatch,
  measures library coverage, and runs ruff with the pyflakes and pycodestyle
  error rules.
- `experiments/perf_compare.py` measures one evaluator across several source
  trees; the scaling and history-storage records were re-measured before and
  after `62b02b2`.
- `THIRD_PARTY_NOTICES.md`, and upstream credit for the projects behind the
  two synthetic adapters' source pins.
- `docs/usage.md`, `docs/adapters.md`, `CONTRIBUTING.md`, this changelog, a
  `Makefile`, and package metadata (readme, authors, URLs, classifiers, SPDX
  license expression).
- `SECURITY.md` (reporting route, supported version, and a scope centred on
  parsing untrusted traces, snapshots and policies), and a bug report issue
  form that asks for the command, the Python version and a minimal synthetic
  trace.

Fixed

- `python -m bench --check` compared only the JSON result files, so a
  hand-edited number in `bench/RESULTS.md` passed. It now re-renders
  `RESULTS.md` from the recomputed results and the committed `timing.json`,
  requires an exact match, and recomputes every timing statistic from the
  stored samples (`e778a0f`).
- The benchmark's clean-tree flag parsed `git status --porcelain` lines, so a
  staged rename whose original path was under `bench/results/` was dropped
  whole (moving an output file into the source tree left the run marked
  clean), and non-ASCII paths were recorded in git's quoted form. It now reads
  `--porcelain=v1 -z`, counts both paths of a rename or copy, and decodes
  paths as UTF-8. The committed results came from a clean tree and are
  unchanged.
- The per-line input limit applies to line content, not to the `\n` or `\r\n`
  terminator, so a line of exactly the limit is accepted everywhere.
- The incremental-export demo hashes newline-normalized source text, so CRLF
  checkouts record the same source hashes.

Changed

- `step_finished` checks for pending calls with a per-step count of running
  calls instead of scanning every recorded call (`3fc5f52`). Snapshots,
  reports and the snapshot format are unchanged. Same-session before/after,
  n = 10 per commit on one shared macOS host: median replay of a 32,770-event
  synthetic history went from 738 ms to 388 ms, and the log-log slope between
  the two largest sizes from 1.726 to 1.532; ranges overlap at 130 and 514
  events. Replay is still superlinear because staging copies history maps
  (`experiments/perf-pending-index-2026-12/`).
- The README now leads with a demo, the benchmark results, the design and its
  limitations; detailed reference sections moved to `docs/usage.md` and
  `docs/adapters.md`.

### 2026-10-20 to 2026-10-29: initial development

Merged through pull requests #1 (`312ef81`, made public under the MIT License
on 2026-10-21) and #16 (`86fe8b5`).

Added

- Strict versioned JSONL trace contract, deterministic lifecycle replay,
  differential comparison, and the exhaustive two-actor interleaving experiment
  (`42f2aaa`).
- Seeded causal-graph campaign with independent oracles and failure reduction
  (`855cebc`).
- Verified prefix-bound replay snapshots and resume (`88a84cc`).
- Explicit absolute token tolerance policies (`90b2b9b`).
- Opt-in report v2 with recorded usage-event presence (`2a2f356`).
- Replay scaling evaluator (`4a9fe77`).
- Exact SQLite replay history (`5a03c2c`) and incremental JSONL report output
  from it (`38c5178`).
- Adapter for one pinned historical tau2-bench episode (`a784f60`).
- Synthetic Subagents (`3249671`) and Assistant (`04f199e`) lifecycle adapters.
- Installed-wheel CLI validation outside the checkout (`ce898d1`).
- Opt-in actor-local trace comparison, `diff --actor-traces` (`b4ca8e0`).

Fixed

- Malformed input paths raise a content-free trace error (`c81505c`).
- The campaign keeps its failure evidence when saving artifacts fails
  (`e87bd49`).
- Comparison evidence is detached from the compared reports (`37ebd7d`).

Performance

- Appends stage only the containers an event can change (`62b02b2`).

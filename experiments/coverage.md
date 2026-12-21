# Unit-test coverage of the library

This records two local measurements of how much of the `weasley_trace_replay`
package the unit tests execute. Coverage shows which lines and branches ran;
it does not show that their results were checked.

| Item | Windows measurement | macOS measurement |
| --- | --- | --- |
| Measured commit | `0eddd96ef8fd4db66f4d93287872fb5580e665af` (the library and tests are unchanged in the commit that adds this file) | `fc428936d60314a6f61c2f8027bca35181eb5de4` (clean checkout) |
| Date | 2026-12-21 | 2026-12-21 |
| Environment | Windows 11 (10.0.26300), CPython 3.14.5, coverage.py 7.18.0 with C extension, in a separate virtual environment | macOS 27.2.1 (arm64, Apple M6), CPython 3.12.16, coverage.py 7.18.0, in a separate virtual environment |
| Command | `python -m coverage run --branch --source=weasley_trace_replay -m unittest discover -s tests`, then `python -m coverage report -m --precision=2` | same |
| Tests | 205 run: 205 passed, 0 failed, 0 skipped | 210 run: 210 passed, 0 failed, 0 skipped |
| Statements | 996 of 1,017 executed | 996 of 1,017 executed |
| Branches | 259 of 262 taken | 259 of 262 taken |
| Combined line and branch coverage | **98.12%** | **98.12%** |

The library is identical at both commits. The five additional tests at
`fc42893` cover `experiments/perf_compare.py`, which is outside `--source`. Both
measurements report the same missed lines per file:

| File | Statements | Missed | Branches | Partial | Coverage | Missed lines |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `__init__.py` | 4 | 0 | 0 | 0 | 100.00% | |
| `__main__.py` | 90 | 3 | 24 | 1 | 96.49% | 85-86, 119 |
| `actor_traces.py` | 25 | 0 | 6 | 0 | 100.00% | |
| `assistant.py` | 92 | 0 | 12 | 0 | 100.00% | |
| `policy.py` | 43 | 0 | 12 | 0 | 100.00% | |
| `replay.py` | 299 | 1 | 114 | 1 | 99.52% | 53, 287->exit |
| `sqlite_history.py` | 206 | 13 | 42 | 1 | 94.35% | 64-69, 82-83, 95-96, 125-127, 176->exit |
| `subagents.py` | 125 | 2 | 24 | 0 | 98.66% | 24-25 |
| `tau2.py` | 133 | 2 | 28 | 0 | 98.76% | 76-77 |

Scope and limits:

- Only code running in the test process is measured. Tests that start a
  subprocess (the scaling workers and the installed-wheel check in
  `scripts/check_installed.py`) execute library code that is not counted.
- `demos/`, `experiments/` and `scripts/` are outside `--source` and are not
  included in the percentage.
- The figure is for one platform. Some branches depend on the operating system,
  so another platform can report slightly different numbers.

CI repeats the measurement in the `coverage` job of
[`.github/workflows/test.yml`](../.github/workflows/test.yml) (ubuntu-latest,
Python 3.14, the same commands) and writes the table to the job summary. No
coverage threshold fails the build. coverage.py is installed only in that CI job;
the package keeps no runtime dependencies.

## Static checks

Recorded on 2026-12-21 on macOS 27.2.1 (arm64, Apple M6) with CPython 3.12.16,
in a separate virtual environment, for the code at commit
`c06e619eb3479fad6a567ae8b36b8d4f9931e6b8`, which adds the ruff configuration and this section.

| Tool | Command | Result |
| --- | --- | --- |
| ruff 0.17.8 | `python -m ruff check .` with the `[tool.ruff.lint]` rules in [`pyproject.toml`](../pyproject.toml) (pyflakes `F`, pycodestyle `E4`/`E7`/`E9`; tests and demos may use one-line compound statements and lambdas) | passes; the `lint` CI job runs the same command |
| mypy 2.5.0 | `python -m mypy weasley_trace_replay` (default settings) | 48 errors in 6 of 9 library files, mostly optional SQLite connections (`union-attr`) and missing annotations on empty containers (`var-annotated`); not added to CI |

ruff 0.17.8 without a project configuration selects a broader default rule set
and reports 132 findings across the repository. The most frequent are style
and import-order rules (`C408`: 54, `I001`: 27) and `B023` (21 closures over
loop variables, all in demos, experiments and tests; none in the library). The
narrower selection above covers the error classes that point to defects
(undefined or unused names, syntax and statement errors) without restyling the
code. Reviewing the `B023` sites and a type-checking gate remain follow-up work.

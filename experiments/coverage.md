# Unit-test coverage of the library

This records one local measurement of how much of the `weasley_trace_replay`
package the unit tests execute. Coverage shows which lines and branches ran;
it does not show that their results were checked.

| Item | Value |
| --- | --- |
| Measured commit | `0eddd96ef8fd4db66f4d93287872fb5580e665af` (the library and tests are unchanged in the commit that adds this file) |
| Date | 2026-12-21 |
| Environment | Windows 11 (10.0.26300), CPython 3.14.5, coverage.py 7.18.0 with C extension, in a separate virtual environment |
| Command | `python -m coverage run --branch --source=weasley_trace_replay -m unittest discover -s tests`, then `python -m coverage report -m --precision=2` |
| Tests | 205 run: 205 passed, 0 failed, 0 skipped |
| Statements | 996 of 1,017 executed |
| Branches | 259 of 262 taken |
| Combined line and branch coverage | **98.12%** |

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

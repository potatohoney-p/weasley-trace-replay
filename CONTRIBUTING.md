# Contributing

Thanks for looking. This is a small offline research toolkit; changes that keep
it dependency-free, deterministic and honest about what it measures are the most
useful.

## Set up and run the checks

Python 3.11 or later; there are no runtime dependencies to install. From the
repository root:

```sh
python -m unittest discover -s tests -v   # unit tests
python -m bench --check                   # deterministic benchmark results still reproduce
python -m demos.tau2_airline --check      # recorded tau2-bench comparison still reproduces
python -m demos.causal_campaign           # seeded lifecycle campaign
python -m demos.experiment                # exhaustive two-actor experiment
```

`make test` and `make bench-check` run the first two (set `PYTHON=...` if your
interpreter is not called `python`). CI ([test.yml](.github/workflows/test.yml))
runs these on Ubuntu and Windows with Python 3.11 and 3.14, then builds a wheel
and checks the installed CLI outside the checkout (see
[docs/usage.md](docs/usage.md#installed-distribution-validation)). Separate jobs
measure coverage and lint. To lint locally as CI does:

```sh
python -m pip install ruff==0.17.8
python -m ruff check .
```

## Benchmark results

`bench/RESULTS.md` and `bench/results/` are generated; do not edit them by hand.
Sections 1 and 2 are deterministic and `python -m bench --check` must keep
reproducing them; it also requires `RESULTS.md` to equal a fresh rendering, so a
wording change in `bench/report.py` needs regenerated results too. If a change is
meant to alter them (for example a new fault operator or a comparison change),
regenerate with `python -m bench` on a clean, committed tree, commit the
regenerated files separately, and explain the change in the commit message. Timing numbers depend on the machine and its load, so
compare timing only within one session on one host.

## Trace data

- Tests, examples and benchmarks use synthetic traces, or published benchmark
  data recorded in a simulated environment (the two tau2-bench excerpts). Never
  commit prompts, tool arguments, outputs, identifiers or digests taken from a
  production or private system.
- Third-party data needs its license and provenance recorded, as
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) does for the tau2-bench
  excerpts, and is labelled as recorded third-party data wherever its results
  are reported.
- The v1 event contract in [docs/design.md](docs/design.md) is strict on
  purpose. Contract changes need a new version, tests for old and new inputs,
  and documentation, rather than relaxed validation.

## Pull requests and issues

- One topic per pull request, with tests that fail without the change.
- Commit subjects follow Conventional Commits (`fix:`, `feat:`, `docs:` ...),
  and the body explains why.
- Do not attach private or production traces to issues. A minimized synthetic
  trace that reproduces the problem is enough; the
  [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml) asks for it, with
  the command and the Python version.
- Report a suspected vulnerability as [SECURITY.md](SECURITY.md) describes,
  not in a public issue.

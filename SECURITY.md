# Security policy

## Reporting a vulnerability

Please do not put details of a suspected vulnerability in a public issue, pull
request or discussion.

1. If the repository's
   [Security tab](https://github.com/potatohoney-p/weasley-trace-replay/security)
   offers **Report a vulnerability** (GitHub private vulnerability reporting),
   use it.
2. If that option is unavailable, open an issue in
   [`potatohoney-p/weasley-trace-replay`](https://github.com/potatohoney-p/weasley-trace-replay/issues)
   titled "Security contact request" that asks for a private contact. Do not
   include any details of the vulnerability in the issue. The maintainer will
   reply there with a private channel.

In the private report, include the commit, the command or library call, the
Python version and OS, what happened, and the smallest input that reproduces
it. Build that input from synthetic data: do not send traces, snapshots,
identifiers or digests taken from a production or private system.

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x, on the default branch (`main`) | Yes |
| Anything else | No |

No version has been tagged, released or published to a package index (see
[CHANGELOG.md](CHANGELOG.md)), so fixes are made on `main`.

## Scope

Trace Replay runs offline, and its main inputs are files that someone else may
have written. The library (`weasley_trace_replay/`) opens no network
connection, starts no subprocess and loads no code from its inputs (no
`pickle` or `eval`). In scope:

- **Parsing untrusted input:** JSONL traces (`read_events`, used by every CLI
  command), snapshots (`read_snapshot`, `resume`), comparison policies
  (`read_policy`, `diff --policy`) and tau2 episodes (`tau2.read_episode`).
  For example, an input that ends in an uncaught exception instead of a
  `TraceError` (in the CLI, anything other than the content-free error and exit
  2), that gets past a documented size limit (65,536 bytes per trace line,
  16 MiB per snapshot, 65,536 bytes per policy, 262,144 bytes per tau2
  episode), or that uses CPU time or memory far out of proportion to its size.
  Replay cost itself grows faster than linearly with the number of events, as
  the README [measures](README.md#results).
- **Validation bypass:** an invalid trace accepted by `replay` or `diff`, a
  snapshot accepted although it does not match its prefix, or a rejected event
  that still changes the replay state (appends are atomic by contract; see
  [docs/design.md](docs/design.md)).
- **Content leaks:** a CLI error that echoes input content or a local path
  (the CLI prints only `{"error": "invalid_or_unreadable_trace"}`), or a report
  that contains a field the trace contract forbids.
- **File writes:** `snapshot --output` replacing an existing file, or
  `replay --report-format jsonl` writing outside the new temporary directory
  it creates for its SQLite history.

These are documented limitations, not vulnerabilities (see
[Limitations](README.md#limitations)):

- Snapshots are not authenticated. Editing a prefix and its snapshot
  consistently produces a new valid trace; resume proves consistency with the
  supplied prefix, not who wrote it.
- Memory grows with the number of events. Each line is bounded, the number of
  lines is not, and there is no compaction.
- A digest of a low-entropy value can be guessed. Content-free traces are
  minimized, not anonymized.
- `bench/`, `demos/` and `experiments/` are research scripts for the bundled
  and generated data. They are not in the installed package and are not meant
  for untrusted input; `experiments/perf_compare.py` runs code from the source
  trees it is given.

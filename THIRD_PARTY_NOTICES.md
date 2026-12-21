# Third-party notices

Weasley Trace Replay is licensed under the [MIT License](LICENSE),
`Copyright (c) 2026 potatohoney-p`. The material listed below comes from third
parties and keeps its own copyright and license.

## tau2-bench result excerpt (bundled data)

| Item | Value |
| --- | --- |
| File in this repository | [`examples/tau2/task46-trial0.json`](examples/tau2/task46-trial0.json) |
| Upstream project | [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) |
| Upstream commit | `05736c27219b769d0be507574dd3135010916644` |
| Upstream file | `data/tau2/results/final/o4-mini-2025-04-16_airline_default_gpt-4.1-2025-04-14_4trials.json` (7,599,444 bytes) |
| Copyright | `Copyright (c) 2025 Sierra Research` |
| License | MIT; the full text, byte-identical to upstream `LICENSE` at that commit, is in [`examples/tau2/LICENSE`](examples/tau2/LICENSE) |

The file is a minimized excerpt of one simulation (task 46, trial 0, seed 626729)
from that result file. It omits 23 declared fields and is otherwise unmodified.
The source URL, artifact hash, row hashes and the list of omitted fields are
recorded in [`examples/tau2/provenance.json`](examples/tau2/provenance.json);
`python -m demos.tau2_compatibility` checks the excerpt against those pinned
fingerprints. Tests, demos and `weasley_trace_replay/tau2.py` also reuse a few
short upstream protocol identifiers (a tool-call ID, the tool name
`transfer_to_human_agents` and the terminal markers such as `###TRANSFER###`) so
that the adapter can match the recorded episode. No tau2-bench source code is
included.

The excerpt is example and test data. The built wheel contains only the
`weasley_trace_replay` package (see `[tool.setuptools.packages.find]` in
[`pyproject.toml`](pyproject.toml)), so the excerpt is not shipped in it.

## tau2-bench airline trajectory excerpt (bundled data)

| Item | Value |
| --- | --- |
| Files in this repository | [`examples/tau2-airline/episodes.jsonl`](examples/tau2-airline/episodes.jsonl) and [`examples/tau2-airline/episodes-trials-1-3.jsonl`](examples/tau2-airline/episodes-trials-1-3.jsonl) |
| Copied from | [weasley-agent-bench](https://github.com/potatohoney-p/weasley-agent-bench) `bench/data/tau2-airline/`, unmodified: `episodes.jsonl` at commit `a64728bb3bcdf79d09af58c999e6de5530d2462a`, `episodes-trials-1-3.jsonl` at commit `7830f64c67fc292b66bc981a7ae7f735b7a26b42` |
| Upstream project | [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench) |
| Upstream commit | `05736c27219b769d0be507574dd3135010916644` |
| Upstream files | `data/tau2/results/final/gpt-4.1-2025-04-14_airline_default_gpt-4.1-2025-04-14_4trials.json` and `data/tau2/results/final/o4-mini-2025-04-16_airline_default_gpt-4.1-2025-04-14_4trials.json` |
| Copyright | `Copyright (c) 2025 Sierra Research` |
| License | MIT; the full text, byte-identical to upstream `LICENSE` at that commit, is in [`examples/tau2-airline/LICENSE`](examples/tau2-airline/LICENSE) |

The two files are an excerpt of those two result files made in
weasley-agent-bench: all 4 recorded trials of the 50 airline tasks for each of
the two recorded agents (trial 0 in the first file, trials 1-3 in the second),
keeping IDs, seed, termination reason, the assistant's tool calls (name,
arguments, error flag) and the recorded reward fields. Dialogue text, tool
outputs, costs, usage and timestamps were dropped there. The copies, their
pinned digests, the upstream file hashes and the write-tool list are recorded in
[`examples/tau2-airline/provenance.json`](examples/tau2-airline/provenance.json);
`python -m demos.tau2_airline` verifies the pinned digests before use.
`demos/tau2_airline.py` also lists the names of the six airline tools that
write to the database, taken from tau2-bench's
`src/tau2/domains/airline/tools.py`; no tau2-bench source code is included.
The excerpt is example and test data and is not in the built wheel.

## Referenced projects (not bundled)

Two synthetic adapters document lifecycle semantics of the owner's sibling
repositories. Both repositories are modified forks of third-party MIT projects,
and the semantics cited by the adapters were written upstream:

| Adapter documentation | Pinned repository | Upstream project | Upstream copyright and license |
| --- | --- | --- | --- |
| [docs/subagents-adapter.md](docs/subagents-adapter.md) | `potatohoney-p/weasley-subagents` @ `72901e3` | [nicobailon/pi-subagents](https://github.com/nicobailon/pi-subagents) | `Copyright (c) 2026 Nico Bailon`, MIT |
| [docs/assistant-adapter.md](docs/assistant-adapter.md) | `potatohoney-p/weasley-assistant` @ `7ebbc03` | [ShenSeanChen/waku-agent](https://github.com/ShenSeanChen/waku-agent) | `Copyright (c) 2026 Sean Chen (ShenSeanChen)`, MIT |

No code or fixtures from these projects are included in this repository. The
adapter tests use newly written synthetic records.

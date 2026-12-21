# Input adapters

Replay accepts only the versioned trace contract in [design.md](design.md).
There is no general importer or automatic sanitizer. Three narrow, opt-in
adapters convert specific inputs into that contract, each with explicit loss
and derived-field declarations. None of them captures live runtime traces.

Prompt text, tool arguments, raw results, URLs, and free-form metadata are
forbidden fields, but identifiers and hashes can still disclose information.
Review any future real trace before sharing it.

## Historical tau2 episode adapter

```sh
python -m demos.tau2_compatibility
```

This offline acceptance command maps one pinned historical June 2025 tau2
episode, checks a literal independent replay oracle, verifies every nonempty
prefix resume, and detects a counterfactual tool-output change. Native call
identity and explicit outcome are preserved; exact UTF-8 output text is hashed.
No tool or provider is executed. The narrow supported profile rejects missing,
duplicate, orphan or ambiguous calls and unsupported conversation terminals.

Use `weasley_trace_replay.tau2.adapt_episode(read_episode(path))` to obtain events,
provenance, a loss ledger and derived-field declarations. This first adapter
does not support arbitrary tau2 episodes. Completion means a supported recorded
conversation boundary, not task resolution or a verified human transfer.
Incomplete usage is omitted: replay v1's zero aggregate means **unreported** here.
Replay alone cannot detect argument-only or final-assistant-text-only changes.
See the [protocol, source verification and limitations](../experiments/tau2-compatibility.md).
The [minimized fixture and provenance](../examples/tau2/provenance.json) are attributed
to Sierra Research under the [upstream MIT license](../examples/tau2/LICENSE).

## Synthetic Subagents adapter

The opt-in `weasley_trace_replay.subagents.adapt_synthetic_subagents` library
function converts a reviewed synthetic lifecycle/message projection into replay
events, with explicit losses and derived identities. See the
[bounded input contract and source pin](subagents-adapter.md). It does not
accept arbitrary production logs or execute a runtime/provider.

The pinned source repository,
[weasley-subagents](https://github.com/potatohoney-p/weasley-subagents), is a
modified fork of [pi-subagents](https://github.com/nicobailon/pi-subagents) by
Nico Bailon (MIT). The lifecycle and message semantics the adapter follows were
written upstream; see [subagents-adapter.md](subagents-adapter.md) for the
upstream commit.

## Synthetic Assistant graph adapter

`weasley_trace_replay.assistant.adapt_synthetic_assistant` converts a reviewed,
content-minimized graph lifecycle projection into v1 events. It validates node
visits, concurrent starts, terminal paths and incomplete prefixes without guessing
tool identities or measurements. See [the source pin, input contract, loss ledger
and runnable example](assistant-adapter.md). This is not live trace capture.

The pinned source repository,
[weasley-assistant](https://github.com/potatohoney-p/weasley-assistant), is a
modified fork of [waku-agent](https://github.com/ShenSeanChen/waku-agent) by Sean
Chen (MIT). Its graph engine and observer protocol are waku-agent code; see
[assistant-adapter.md](assistant-adapter.md) for the upstream commit.

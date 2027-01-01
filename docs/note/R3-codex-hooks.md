# Codex host hook contract (R-261)

Purpose: implement project worker tool admission against Codex **rust-v0.167.0**. Use the [workflow setup and host checklist](../../tools/agent-workflow/README.md#codex-host-hooks-r-261); the [task](../../tasks/archive/closed-20261231/R3_CODEX_WORKER_TASK.md#t-codex-hooks) owns research evidence, audit, tests and limitations.

Primary sources, read raw before implementation:

- [Input/output schemas](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/schema.rs) and [event registry](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/lib.rs): typed exit-zero PreToolUse denial, Stop block and active flag.
- [Discovery](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/engine/discovery.rs), [fingerprint](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/config/src/fingerprint.rs) and [command runner](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/engine/command_runner.rs): normalized hash, SessionFlags trust source and Windows quoting contract.
- [Tool registry](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/registry.rs), [tool names](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/mod.rs), [image tool](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/ext/image-generation/src/tool.rs) and [artifact identity](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/ext/image-generation/src/artifact.rs): flattened image name and exact tool-generated path receipt, rather than assistant prose.
- [Model observation](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/events/model_request.rs) and [CLI projection](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/exec/src/event_processor_with_jsonl_output.rs): per-response observed input usage versus cumulative CLI totals; CLI projection drops image items.

Measured 2026-11-08 on 0.167.0, Windows, n=1 per form: a minimal Stop hook fires with an unquoted command line and never fires when every argument is in double quotes; Codex reports nothing. The exact cause inside Codex is not established. Unit and direct adapter tests bypass Codex, so a live turn and its receipt are the only proof.

Verification: CPU regression/property/mutation tests are labelled doubles. Upstream hook timeout/crash can fail open, hosted web has no hook, and existing interactive stdin may have no new PreToolUse. These remain explicit host/sandbox limits.

# N002: Working Decisions Introduced in Release 0.6

Created: 2026-09-11. Evidence: the latest user instructions in this conversation and the supplied v0.5 documentation. Status: documentation decisions; no runtime benchmark.

## Purpose and usage

Explain how the user's repository rules apply to this project without losing the existing correction design. Used in AGENTS.md, CLAUDE.md, configuration, model setup, scheduling, tests and delivery.

## Decisions

All repository-authored documentation, runtime instructions, ordinary comments and code are English. Conversational replies follow the current user's language. Exact input evidence and necessary multilingual fixtures are exceptions, not permission for mixed-language prose throughout the repo.

AGENTS.md and CLAUDE.md contain the same complete working rules. Duplication is deliberate so either agent entrypoint is self-contained; byte equality must be checked after changes.

The CPU-only agent environment is distinct from the user's 8GB development GPU and future H200. CPU-bounded tests are required now; real GPU smoke commands/evidence are separate. Missing hardware does not permit fake results or removing local implementation scope.

The default model root is project-local `models/`; explicit model paths override it. Invalid explicit paths fail instead of switching identity. Supported missing-model downloads occur in an authorized bootstrap/setup path and remain project-local, including caches. Gemini-hosted models do not have local weights to download.

GPU-capable work must be configurable for one/multiple GPUs. Independent tasks use dynamic workers; model sharding is a separate capability. Training strategies apply only when training is assigned, not as an excuse to add unrelated training code.

`requirements.txt` is the expected runtime dependency manifest for a new implemented Python project. An existing intentional `requirement.txt` convention may be preserved or explicitly migrated; do not create two conflicting lists. This documentation-only release contains no fabricated runtime dependency lock.

Git delivery means a real push to a confirmed authorized destination after tests and review, without Co-Authored-By trailers in new commits. No unspecified remote is created or used during documentation packaging.

## Tradeoffs and open questions

Mirrored agent files require synchronization discipline. CPU tests cannot certify model quality or GPU performance. Dynamic queues improve scheduling flexibility but cannot guarantee one edit's latency. Project-local models need disk capacity and explicit download/access handling. The exact GPU server, local editor, permissions and GitHub destination remain user/environment decisions when execution is assigned.

See [implementation notes](../../implementation-notes.md) for the revision record and [open decisions](../migration-and-open-decisions.md).

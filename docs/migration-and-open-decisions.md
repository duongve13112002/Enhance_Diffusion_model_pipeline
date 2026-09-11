# Migration and Open Decisions

## Preserved choices

Keep local Qwen3.5-2B GGUF, SAM 3 through Transformers, Gemini and local editor implementations, generative rather than asset-paste editing, semantic retrieval, missing-object support, no-op/review paths and explicit capability checks. Do not ask the user to reconfirm these selected components.

## Changes in release 0.6

All repository-authored prose, runtime instructions and example explanations are English. Original multilingual input data remains allowed. AGENTS.md and CLAUDE.md now contain synchronized full working rules. The wire schema stays at 0.5; prompt IDs advance to V06 and need regression testing.

The coding-agent environment is CPU-only by default; this does not erase the separate 8GB development-machine limit. GPU scripts must support one/multiple GPUs with dynamic queues for independent tasks. Training support rules apply only when training is assigned.

Model defaults, auxiliary files and caches are project-local, with explicit per-model overrides and supported/authorized project-local bootstrap downloads. Requirements and code are implemented later; this handoff does not fabricate runtime locks or tests.

Earlier v0.4 native SAM workers must be replaced with the real Transformers adapter and compatible snapshot, not relabeled. Never copy earlier test counts into a report for new code.

## Information to clarify when it blocks work

System RAM and OS; actual generator and output size; local editor checkpoint/runtime; approved standards/reference usage rights; cloud budget; pose/layout/global edit permissions; exact versus semantic preservation; H200 topology/concurrency and SLA; authorized GitHub remote/branch and authentication.

Use explicit configuration and open-decision tracking rather than hidden assumptions. Continue independent clear work, but ask before implementing an ambiguous dependent behavior. Record all decisions or necessary deviations in [implementation-notes.md](../implementation-notes.md).

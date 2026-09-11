# N001: Inherited API and Model Source Register

Created: 2026-09-11. Status: inherited specification evidence, pending implementation-time revalidation.

## Purpose and usage

Preserve the primary-source entrypoints used in the earlier supplied v0.5 design so the coding agent can verify real interfaces before writing adapters. Used by SAM 3 Transformers integration, Qwen GGUF serving, Gemini editing and the local editor capability gate.

## Evidence boundary

This note is based on the supplied documentation and source links in [the source register](../sources.md). The release 0.6 task translates/reorganizes documentation and adds user working rules. It did not newly browse these sources, install the model stacks, download weights or perform live inference. Earlier source-inspection statements are not automatically validation of a future pinned version.

## Questions the implementation agent must resolve

Confirm Sam3Model/Sam3Processor imports, accepted text/box arguments, returned mask/box units, postprocessing and feature-cache behavior in the exact Transformers version. Confirm the matching Qwen GGUF/projector and llama-server image/JSON interface. Confirm Google SDK/endpoint/model availability and output handling. Confirm the local server's source/reference order, mask polarity, actual execution and postprocessing.

## Decision impact

Do not hardcode unverified signatures or treat a transport field as a hard mask. Record source versions and results in focused follow-up notes, add them to the note index, and link implementation decisions to the evidence. Pin dependencies only after checks appropriate to the available environment.

## Remaining tests

CPU adapter contracts and geometry checks can run in the agent's isolated environment. Real model/capability checks need appropriate local model/server/hardware or explicit cloud permission. Missing live evidence stays not_run, not passed.

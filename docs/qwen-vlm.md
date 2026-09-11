# Local Qwen Vision Controller

The selected base model is Qwen3.5-2B, served from GGUF with the matching multimodal projector. Verify the GGUF publisher, exact filenames and revisions before setup; do not invent a `-VL` or `-Instruct` suffix. File size and parameter count do not equal total runtime memory. [S07][S08] See [sources](sources.md).

The current Sprint 2 artifact/runtime proposal and its unresolved supply-chain decisions are recorded in [N006](note/N006-qwen35-2b-gguf-service-planning.md). It is planning evidence, not download or inference evidence.

## Transport

Use the official `openai` Python client with an explicitly configured local/self-hosted `base_url`, model alias, timeout and supported structured-output settings. The SDK is transport, not a cloud requirement. A missing base_url must not fall back to the public OpenAI service. [S09][S10][S11]

The server must actually receive image data through the correct projector/template. Smoke-test the same question on images with different visual content. Valid JSON alone does not demonstrate working vision.

Non-thinking mode must use a parameter supported by the chosen serving stack. Do not invent `/think` or `/nothink` switches, and account for the inherited model-card warnings about thinking loops. Pin the actual server/template behavior and log effective settings. [S07]

## Stage boundaries

Audit receives the original prompt, source, selected candidate data and a read-only policy summary. Use [the prompt registry](../prompts/README.md). Each call gets one stage's template, minimal schema and relevant images; never send this entire repository to a 2B model.

Keep concise evidence rather than long narration. Bound output tokens, timeouts, extra calls and any watchdog. Detect truncation; never repair it by dropping requirements or checks. A schema-repair call fixes only unambiguous structural errors and shares the optional-call budget.

Query refinement, instance selection and placement refinement are optional, not an unlimited agent loop. The editor instruction is compiled deterministically from validated data; a separate prompt-writing model is not mandatory.

## Reliability

Self-reported confidence is not a calibrated probability. Preserve ambiguous, occluded, absent and too-small states. Test no-op and false-positive cases as well as successful edits. The same local VLM may audit and verify to save resources, but this is not independent corroboration.

For verification, send the frozen requirement ledger, before/after images and applicable references, not a claim that the editor succeeded. Human-reviewed task tests remain necessary for precision and semantic quality.

## Storage and placement

Model, projector and caches follow [project model storage](model-storage.md). CPU placement is a development option if RAM permits; GPU placement requires explicit resource ownership. Do not keep Qwen, SAM and the local editor resident together on 8GB by default. A client-side semaphore does not unload a separate server process. See [development resources](dev-8gb.md).

# N084: VLM verification of retrieved generation references (R3-REF-VERIFY)

Requirements: R-250 (owner), R-222, R-225, R-226, R-227, R-229, R-232, R-239, R-249 timing, R-050. Task file: [tasks/R3_REF_VERIFY_TASK.md](../../tasks/R3_REF_VERIFY_TASK.md).

## Purpose

Keyword retrieval cannot see negation or word sense: "a man without a hat" retrieves hat references, and a homonym retrieves the wrong concept. After retrieval and before the first generator call, one VLM stage checks every reference the frozen bundle would send against the original request text and the trusted ledger, and drops a conflicting or off-concept one. There is no keyword or word-list logic.

## Behaviour (code inspection plus CPU tests with labelled doubles)

| Case | Result |
|---|---|
| `mode: off` | Bundle unchanged; record `{"status": "off"}` |
| No reference to send (text-only, Gemini `forbidden` R-232, overflow to zero) | No call; `not_applicable`; no cap |
| Every verdict valid | Kept references renumbered 1..N; drops are allocation outcomes `dropped_reference_conflict` / `dropped_reference_off_concept`, **not caps** (R-225); none left means `text_only`, no cap |
| Any failure (transport, timeout, stage overrun, strict-JSON, missing/repeated/invented id, `unknown` verdict, unbound reply digest, model change, oversize or tampered image, request/ledger digest mismatch, unconfigured verifier, wrong stage result) | Fail closed: zero references, allocations `dropped_reference_unverified`, cap `reference_verification_unavailable`; job `completed_unverified` |
| Cancel or job deadline | Re-raised as cancel or deadline; no cap |

- **Placement:** heavy orchestrator stage `reference_verification` in `GenerationPipelineService._retrieve`, before artifacts are stored. The stage takes the GPU heavy slot (8 GB lease), records its timeline entry (R-249) and uses enhancement priority. Only the verified bundle is stored, so resume, enhancement, acceptance and correction reuse it (runs once per job).
- **Binding:** the optional bundle field `reference_verification` (excluded when None, so older bundle digests are unchanged) carries the template id and sha256, the request sha256 (= `original_prompt_sha256`), `ledger_sha256`, the VLM stage, the reported model, each verdict with its reason, blob sha256 and asset id, and the reply sha256s and call count. `_validate_verification` ties the record to the references sent, the drops and the cap. The orchestrator also re-derives the result from the record (`is_verification_of`).
- **Wire:** prompt contract [GENERATION_REFERENCE_VERIFY_V01](../../prompts/vlm/generation-reference-verify.md). The request text is sent verbatim as JSON data, never as an instruction. Each call carries images `R<roster index>` and a strict schema whose enum holds exactly that call's ids. Calls: `ceil(N / max_references_per_call)`, all-or-nothing.
- **Images:** the exact bytes the generator would receive, with sha256, size and media type re-checked. A reference above `max_image_pixels` or `max_image_bytes` makes the verification unavailable; references are never resampled.

## Configuration

`generation_pipeline.retrieval.reference_verification` (`config.GenerationReferenceVerificationSettings`, every field required):

- `mode`: `on` in every tracked profile, per the user's choice.
- `vlm_stage`: `verification` or `audit`.
- `timeout_seconds`: counted against `deadlines.job_seconds`.
- `max_references_per_call`: must fit the stage's per-slot context and the connection's total image bytes.
- `max_image_pixels`, `max_image_bytes`: at most `vision.max_image_bytes`.

## Verification status

- CPU tests with labelled doubles: the parser and binding properties (Hypothesis), every failure kind, orchestrator timing, heavy slot, overrun, cancel, stored bundle, R-225 drop, and config overrides and refusals.
- `not_run`: live Qwen3.5-2B verdict quality, multilingual and negation accuracy, multi-image llama.cpp behaviour at `max_references_per_call > 1` on the 8 GB server, and Windows/Ubuntu CI.
- The note number was chosen in a worktree; the PM checks for a collision.

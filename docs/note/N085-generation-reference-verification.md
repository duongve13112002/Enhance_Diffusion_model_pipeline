# N085: VLM verification of retrieved generation references (R3-REF-VERIFY)

Requirements: R-250 (owner), R-222, R-225, R-226, R-227, R-229, R-232, R-239, R-249 timing, R-050. Decisions 285c, 286. Task file: [tasks/R3_REF_VERIFY_TASK.md](../../tasks/R3_REF_VERIFY_TASK.md).

## Purpose

Keyword retrieval cannot see negation or word sense: "a man without a hat" retrieves hat references, and a homonym retrieves the wrong concept. After retrieval and before the first generator call, one VLM stage checks every reference the frozen bundle would send against the original request text and the trusted ledger, and drops a conflicting or off-concept one. There is no keyword or word-list logic.

## Behaviour (code inspection plus CPU tests with labelled doubles)

| Case | Result |
|---|---|
| `mode: off` | Bundle unchanged; record `{"status": "off"}` |
| No reference to send (text-only, Gemini `forbidden` R-232, overflow to zero) | No call; `not_applicable`; no cap |
| Every reply valid | Kept references renumbered 1..N; `drop_conflict`, `drop_off_concept` and `unknown` drop only that reference as allocation outcomes `dropped_reference_conflict` / `dropped_reference_off_concept` / `dropped_reference_unknown`, **not caps** (R-225, decision 286c); a drop is never refilled (286b); none left means `text_only`, no cap |
| Any failure (transport, timeout, stage overrun, strict-JSON, missing/repeated/invented id, unbound reply digest, model change, oversize or tampered image, request/ledger digest mismatch, unconfigured verifier, wrong stage result) | Fail closed (286a): zero references, allocations `dropped_reference_unverified`, cap `reference_verification_unavailable`; job `completed_unverified` and never a pass, a correction pass included |
| Cancel or job deadline | Re-raised as cancel or deadline; no cap |

- **Placement:** heavy orchestrator stage `reference_verification` in `GenerationPipelineService._retrieve`, before artifacts are stored. The stage takes the GPU heavy slot (8 GB lease), records its timeline entry (R-249) and uses enhancement priority. Only the verified bundle and its kept reference bytes are stored, so resume, enhancement and acceptance reuse them (runs once per job).
- **Correction:** the stored knowledge-service reply is digest-bound and cannot be trimmed, so correction reuses the frozen service bundle only when every member is a reference the verification kept (`frozen_bundle_withheld`). Otherwise the handoff carries no service reply and no reference blob, the record names `frozen_bundle_withheld` (`frozen_member_unverified`, `reference_verification_unavailable`, `frozen_bundle_unreadable` or `frozen_bundle_binding_mismatch`), and the correction runs as if the job froze no bundle; the correction adapter refuses an unkept member again (`frozen_bundle_unverified`).
- **Resume:** the verification mode is part of the configuration digest, so a job frozen under another mode ends `config_changed`. Independently, a stored bundle with references and no `verified` record under mode `on` refuses with `resume_reference_verification_missing`, and a bundle bound to another prompt or ledger with `resume_retrieval_unavailable`.
- **Binding:** the optional bundle field `reference_verification` (excluded when None, so older bundle digests are unchanged) carries the template id and sha256, the request sha256 (= `original_prompt_sha256`), `ledger_sha256` (the combined digest when caller-enhanced keywords were retrieved), the VLM stage, the reported model, each verdict with its reason, blob sha256 and asset id, and the reply sha256s (at most one per failed call) and call count. `_validate_verification` ties the record to the references sent, the drops and the cap. The orchestrator also re-derives the result from the record (`is_verification_of`).
- **Wire:** prompt contract [GENERATION_REFERENCE_VERIFY_V01 and V02](../../prompts/vlm/generation-reference-verify.md); the required profile value `template_id` selects the version and the record keeps its id and sha256. V01 dropped a correct Ha Long Bay photograph as `drop_conflict` in run 439d `req-gen-02` because it judged the reference against the whole request (the anime girl and the anime style); V02 limits the judgement to the reference's concept. The run-record `reference_verification` evidence keeps each verdict's reason (`reasons`, at most 512 characters, model text about the image; PM choice in R3-REFVERIFY-V02) so a drop can be diagnosed. The request text is sent verbatim as JSON data, never as an instruction. Each call carries images `R<roster index>` and a strict schema whose enum holds exactly that call's ids. Calls: `ceil(N / max_references_per_call)`; any failed call makes the whole verification unavailable.
- **Images:** the exact bytes the generator would receive, with sha256, size and media type re-checked. A reference above `max_image_pixels` or `max_image_bytes` makes the verification unavailable; references are never resampled. That `max_image_bytes` bounds the bytes the GENERATOR receives (an input-contract bound, kept on purpose); it is not a VLM transfer bound. The VLM wire fit (uniform downscale, [note](R3-vlm-image-transfer-limits.md)) happens later, inside the provider client, and never changes what the generator gets.

## Configuration

`generation_pipeline.retrieval.reference_verification` (`config.GenerationReferenceVerificationSettings`, every field required):

- `mode`: `on` in every tracked profile, per the user's choice.
- `template_id`: `generation_reference_verify_v01` or `generation_reference_verify_v02`, required, no default (decision 315); V02 in every committed profile and overlay, V01 only for replays. A test pins the allowed ids to the code registry (`config.py` never imports the module).
- `vlm_stage`: `verification` (the primary `vision` connection) or `audit` (the connection of the planner role).
- `timeout_seconds`: counted against `deadlines.job_seconds`.
- `max_references_per_call`: must fit the stage's per-slot context and the connection's total image bytes.
- `max_image_pixels`, `max_image_bytes`: at most the selected connection's `max_image_bytes`.
- `reply_excerpt_bytes` (decisions 449, 452; integer >= 0, no source ceiling): the byte cap of the redacted reply excerpt kept when a reply is refused; 0 keeps the code only. 512 in the base profiles; 16384 in the R3 run overlays (`overlays/route-a-generation*.example.yaml`), a measurement value to choose the cap from observed lengths.

## Why a reply was refused (decisions 449, 450, 452)

`failure` stays `vlm_reply_invalid` (hash-bound, unchanged). The run record `reference_verification` gains `reply_failure` (omitted otherwise): `schema_version` 1, a closed `code` (`reply_failure_evidence.REFERENCE_VERIFY_FAILURE_CODES`: the six generic JSON defects shared with route A, `schema_violation:<verdicts|entry|reference_id|verdict|reason|coverage>`, the provider codes of the capture wrapper and `response_unclassified`), `cap_bytes` and the excerpt with its length and sha256. The excerpt is redacted first (sent system text, sent payload, credential shapes) and cut after, on a character boundary; the bundle never holds it. Provider-neutral: a local Qwen or OpenAI-compatible reply is in hand (`reply.content`); a provider whose client discards the reply passes the capture of `route_a_reply_capture` through `ReferenceVerifierError.capture` (only text the wrapper read verbatim and found free of the configured key is kept). There is no Claude verifier route for this stage yet; the seam needs no parser change when one is added.

## Verification status

- CPU tests with labelled doubles: the parser and binding properties (Hypothesis), every failure kind, `unknown` drops, orchestrator timing, heavy slot, overrun, cancel, stored bundle, R-225 drop, correction withholding and the 286a terminal rule, resume refusals, and config overrides and refusals.
- `not_run`: live Qwen3.5-2B verdict quality, multilingual and negation accuracy, multi-image llama.cpp behaviour at `max_references_per_call > 1` on the 8 GB server, and Windows/Ubuntu CI.
- Residual: a correction whose frozen bundle was retrieved with caller-enhanced keywords fails closed with `frozen_bundle_binding_mismatch` (the correction compares the bundle's combined ledger digest with the job ledger; pre-existing, outside this task). Withholding the whole service bundle can lower correction quality when one member was dropped.

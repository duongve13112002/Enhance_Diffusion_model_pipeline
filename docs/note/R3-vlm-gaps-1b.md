# Reference verifier, model-memory confirmers and SAM concept call by provider (T-VLM-GAPS-1B, decision 555 part 1B)

Task: [R3_VLM_GAPS_1B_TASK.md](../../tasks/R3_VLM_GAPS_1B_TASK.md). Requirements R-261, R-236, R-093; decisions 309, 315, 457, 537, 555. Status: built and tested with labelled doubles; no live call, no key read, no GPU, no network. Every committed profile keeps today's behaviour (`local`, limit `null`).

## What changed

| Role | Selection (validated profile value) | Cloud arm | Per-job limit |
|---|---|---|---|
| Generation reference verifier | `generation_pipeline.retrieval.reference_verification.provider_id: local \| claude \| gemini` | `claude`: arm role `reference_verify_primary` (unchanged). `gemini`: stage `reference_verify` in `gemini_vlm`, up to `max_references_per_call` images per call. | `reference_verification.max_calls_per_job` (refills included) |
| Model-memory confirmers | `model_memory_pass.confirmers[].provider_id: local \| claude \| gemini` | `claude`: arm role `model_memory_confirm`. `gemini`: stage `model_memory`, one image per call, `model_id` equal to `gemini_vlm.model`. | `model_memory_pass.max_calls_per_job` (a Gemini confirmer's share is the limit divided by the confirmer count) |
| SAM English-concept call | `count_verification.sam.concept_provider_id: local \| claude \| gemini` | `claude`: new arm role `sam_concept` (never mixed with `count`). `gemini`: stage `sam_concept`, text only (the entity text, no image). | `count_verification.sam.concept_max_calls_per_job` |

## Why it is safe

- **Closed allowlist.** A cloud provider is accepted only when its stage (`gemini`) or arm role (`claude`) is granted in the window that books it, and a Gemini stage is listed exactly when a role uses it. The cloud policy must hold, an image-bearing role needs `send_images` with room, `claude` needs `sdk_max_retries: 0`, and the role's per-job limit must fit every limit above it (`null` fits only an unlimited one). The profile never states a limit the ledger would silently cut.
- **Attestation (decision 537).** A reference verdict and a model-memory confirmation can lift a result toward a pass, so their `claude` or `gemini` provider must be listed in `verification.attesting_providers`, as for `local`. A translation is not a verdict, so the concept call needs no listing.
- **Concept call never attests (decision 555, PM answer 5).** The cloud concept routes are built and tested with labelled doubles only. `count_verification.use: attest` is refused at load with a cloud concept provider, and `count_qualification` refuses to name a cloud translator: no qualification report can bind one in this build.
- **Cost control.** A cloud concept client counts every attempt in a per-job counter (`JobCallCounter`) independent of the provider ledger, and Gemini additionally books the role cap in the window. The job gate (`allow_cloud`, original prompt digest) is bound per job.
- **Gemini admission is task-bound.** The model-memory pool re-admits inside the sending task (`contextvars.copy_context`), so a worker thread never sends without the job's admission.
- **No new fallback.** A refused or failed cloud call is a closed record status; it never falls to another provider.

## Files

| File | Role |
|---|---|
| `src/image_correction/gemini_generation_verifiers.py` | `GeminiGenerationVerifier` for the three stages, one provider per role |
| `src/image_correction/concept_provider_clients.py` | `CloudConceptClient`, `JobCallCounter`, `cloud_concept_client_factory`, `cloud_translator_identity` |
| `src/image_correction/claude_reference_verifier.py` | accepts the memory and concept roles and the arm job mode |
| `src/image_correction/config.py` | the three validators and the new keys |

## Tests

| File | Covers |
|---|---|
| `test_vlm_gaps_1b_config.py` | override, refusal and Hypothesis closed-allowlist tests for the three validators |
| `test_vlm_gaps_1b_gemini_verifiers.py` | real verifier over the real Gemini provider and ledger with a fake SDK client |
| `test_vlm_gaps_1b_concept_clients.py` | concept client, counter, reader binding, Hypothesis law of the counter |

## Residuals

- Live effect of every new cloud arm: `not_run` (no call made).
- The concept call is not qualified: a cloud concept provider works for `qualify_only` only; a future qualification report that binds the translator is a separate task.
- A Claude `sam_concept` role needs a NEW authorizing decision for the arm window (the byte-pinned legacy windows never grant it) and the user's per-run go.

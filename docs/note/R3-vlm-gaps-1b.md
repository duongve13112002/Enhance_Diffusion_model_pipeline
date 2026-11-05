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
- **Concept call is inert for attestation until qualified (decision 555, PM answer 5, decision 564 point 5).** The cloud concept routes are built and tested with labelled doubles only. The route identity names a cloud translator (`{provider_id, model_id}`), so a `qualify_only` run can qualify it (the library runner takes a bound client; `scripts/count_verifier_qualification.py` runs `local` only, because a cloud call needs a registered qualification job: open question). `count_verification.use: attest` stays refused at load with a cloud concept provider until a qualification report binds the new translator identity.
- **Translator identity scopes (fix round 2).** `sam_translator_identity` is the sam route's translator: `{provider_id, model_id}` for a cloud concept provider (identity binds provider and model only), the local verification-VLM identity otherwise. `_translator_identity` stays local-only: the method-B `vlm` source counter reads with the local VLM whoever writes the concept, so its identity does not follow the concept provider. An `agreement` of `[sam, vlm]` with a cloud translator is `independent` (its `vlm` member is always local, so the cloud model is never its model); with the local translator it stays `shared_translation`. No profile key changes.
- **Test isolation.** The Gemini job binding is a context variable that a synchronous `admission_refusal` sets in the main test context; `tests/conftest.py::gemini_job_binding_is_test_local` (autouse) clears it after every test. Test-only: production binds per job.
- **Cost control.** A cloud concept client counts every attempt in a per-job counter (`JobCallCounter`, bounded to the 4096 most recently used jobs, safety-bound) independent of the provider ledger, and Gemini additionally books the role cap in the window. The job gate (`allow_cloud`, original prompt digest) is bound per job.
- **Gemini admission is task-bound and per verifier.** The model-memory pool re-admits inside the sending task (`contextvars.copy_context`), so a worker thread never sends without the job's admission. The admission is keyed by verifier instance, so two verifiers in one context never share it.
- **Per-job reference limit.** `reference_verification.max_calls_per_job` stops the next call (`call_cap_reached`, references unverified); a finite `claude` limit above the arm budget is refused at load (fail closed; decision 565, user: Option A). A reference image sent to Gemini is recorded in `image_transfers` like the Claude path.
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
| `test_vlm_gaps_1b_concept_composition.py` | cloud factory refusals, route and translator identity, agreement scope, source-counter identity |
| `test_vlm_gaps_1b_cloud_route.py` | cloud branches of `_member_reader`, the qualification CLI refusal and `run_sam_qualification` with a bound cloud client |
| `test_gemini_job_binding_isolation.py` | proof the conftest fixture clears the job binding |

## Residuals

- Live effect of every new cloud arm: `not_run` (no call made).
- The concept call is not qualified: a cloud concept provider can be qualified by a `qualify_only` run (route identity built), but no report exists and `use: attest` is refused until one binds the translator. The qualification CLI refuses a cloud provider until a qualification job is registered (open question for the PM; the ~10 Haiku calls of decision 564 point 5 need it).
- A Claude `sam_concept` role needs a NEW authorizing decision for the arm window (the byte-pinned legacy windows never grant it) and the user's per-run go.

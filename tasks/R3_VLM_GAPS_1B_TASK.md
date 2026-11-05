# T-VLM-GAPS-1B: provider-neutral reference verifier, model-memory confirmers and SAM concept call (decision 555 follow-up)

User words (decision 555, verbatim in `tasks/DECISIONS_INDEX.md` + archive): every VLM feature selectable across providers (memory: "Haiku is only a model name"; decision 454: Gemini, Claude and any OpenAI-compatible local server, all by admin config).

Scope (PM, 2026-11-04, from the 1A task file "PM answers ... and batch 1B"):
1. Generation reference verifier on Gemini and Claude: today `config.py` `validate_reference_verification_provider` refuses it.
2. Model-memory confirmers on Gemini and Claude (`ModelMemoryConfirmerSettings`, `validate_model_memory_confirmers`).
3. SAM English-concept call on Claude and Gemini: `validate_count_verification` pins it to the local verification VLM.

Invariants carried over: nothing attests alone (309); a verdict attests only when `verification.attesting_providers` lists that provider (537); every committed profile keeps today's `local` value; call limits in config, explicit `null` = unlimited (457); paid calls stay inside configured windows; no word lists (S27).

Base: `r3-vlm-gaps-1a` head `bcff7fa8` (1A reviewed, PASS; not yet merged into `r3-batch-20261011`).

## Step 0

Read-only pass, nothing run. Sources: `config.py:8451,10328,11486-11594,12629-12770,7547`, `reference_judge_providers.py`, `claude_reference_verifier.py`, `model_memory_pass.py:142`, `generation_pipeline_runtime.py:1688-1790`, `sam_count_route.py:150-355`, `count_route_reading.py:416-520`, `gemini_vlm_settings.py:40-90,360-432`, `vlm_provider_ids.py`.

### 0.1 What exists today (source-verified)

| Role | `local` | `claude` | `gemini` |
|---|---|---|---|
| Reference verifier | `qwen_reference_verifier` (any OpenAI-compatible server = `local`) | works: `ClaudeReferenceVerifier`, arm window, role `reference_verify_primary`, listed-gated (537) | refused by name (`config.py:11505`), no adapter |
| Model-memory confirmer | works (`vlm_stage`) | works: same class, role `model_memory_confirm` | refused at the field (`model_memory_pass.provider_refusal`: "gemini never attests") |
| SAM English concept | `ConceptClient` = verification VLM (`verification_client_context`) | none | none; `validate_count_verification` pins `verification.provider_id == local` |

So the work is: Gemini adapters for the first two; a provider choice for the third (Claude and Gemini both new). "OpenAI-compatible" is `local` (`vlm_provider_ids.py`), no new id.

### 0.2 Unknowns (ranked questions for the PM)

1. **Claude window for the concept call.** Reference and memory already use the primary Haiku arm window (60-call cap, decision 412/423). For the concept call I propose reusing the existing Claude role `count` (ledger role, trigger `primary_count_route`, window `claude.escalation.roles.count`), NOT a new role (a new role changes `_budget_hash` or needs a trigger label + decision-540 row, 1A note 2). Cost: the concept call shares the count budget. OK?
2. **Gemini model-memory = attestation.** `provider_refusal` says "gemini never attests (475)". Decision 537 supersedes: a verdict attests only when the provider is listed in `verification.attesting_providers`. I propose: Gemini confirmer allowed only with `gemini` listed (else refused at load); the pass's rule "every confirmer must say `recognised`" and the independence rule are unchanged. Confirmed?
3. **Gemini stage names and modes.** New stages `reference_verify` and `model_memory` (mode `generate`, both run only in the generation pipeline) and `sam_concept` (mode `edit`, the count route runs in correction jobs; generation acceptance only gates). Each in `GEMINI_VLM_STAGES`, `stage_limits`, `granted_roles`, so the pinned manifest must register those jobs. OK, or reuse stage `count` for the concept (one fewer stage; its limit shared)? I advise a separate stage.
4. **New required profile keys** (committed value in brackets): `reference_verification.max_calls_per_job` [`null`], `sam.concept_provider_id` + `sam.concept_max_calls_per_job` (present exactly with `concept_timeout_seconds`) [`local`, `null`]. Model memory already has `max_calls_per_job`. Missing = refused. This moves every profile with those blocks and the digest pins; acceptable?
5. **Concept call and the route identity.** `translator_sha256` is part of the qualified count identity. A non-local concept provider changes it, so a `use: attest` sam route needs a new qualification report; committed profiles stay `local` and keep today's digest. Confirm that `qualify_only` Gemini/Claude concept runs are out of scope (doubles only, no report).

### 0.3 Design per role

Shared rule: nothing attests alone (309); a verdict attests only for a provider in `verification.attesting_providers` (537). Cloud use needs `policy.allow_cloud`; no word lists (S27); one counted call, no repair, no fallback to another provider; a missing key is refused at load; `asyncio.run` per call as in 1A.

**A. Reference verifier on Gemini.** New `GeminiReferenceVerifier` (a `ReferenceVerifyCallable` returning `VerifierReply`) in a new module `gemini_generation_verifiers.py`. It reuses 1A's `reference_judge_providers` machinery (do not copy): `release_to_transport`, `ProviderRequest`/`ProviderImage`, `provider.call_id`/`complete`, `ReplyCapture`, `reservation_refused`, `admission_refusal(mode=generate)`, `identity_verified`. The 1A `_call`/`_send` become one shared `_GeminiCallCore` (moved, behaviour unchanged for the judge) used by the judge, the verifier and the confirmer, so the three roles do not diverge. Window: the profile's `gemini_vlm` (stage `reference_verify`), cap = `reference_verification.max_calls_per_job` through `role_cap`. Refusal at load: block off or `gemini_vlm` not enabled/without the stage/images/cloud policy/`gemini` unlisted (`_require_reference_provider_listed` stays). Failures map to the closed `ReferenceVerifierError` codes; the unattested path caps the job exactly as the local one. Wiring: `reference_verifier_from_settings` gains a `gemini` branch.

**B. Model-memory confirmer on Gemini.** `GeminiModelMemoryConfirmer` (same module, same core, the candidate image labelled `CANDIDATE` as the Claude one does) in a `ConfirmerHandle` with the admission rule. `ModelMemoryConfirmerSettings`: `provider_refusal` allows gemini (still refuses any other id); `vlm_stage` null for gemini; `model_id` must equal `gemini_vlm.model` (validator, as Claude's equals the escalation model). Calls count in the pass's `max_calls_per_job` AND the stage `model_memory` limit. `validate_model_memory_confirmers` gets the gemini branch (window, stage, images, `send_images`, cloud, listing).

**C. SAM English concept on Claude/Gemini.** `ConceptClient.request_validated` stays the one seam (`english_concept` unchanged: parser, copy guard, NFKC phrase check). New cloud clients (text only; no image leaves): `ClaudeConceptClient` (role `count`, controller choke point) and `GeminiConceptClient` (stage `sam_concept`), each returning a `QwenValidatedResult` with the provider's own receipt fields; `SamCountRouteReader`/qualification receive the client context chosen by `concept_provider_id` instead of `verification_client_context`. `validate_count_verification` drops the `local` pin and checks, per provider, the same list as the counters (window/stage/cloud/key). A concept is a translation, not a verdict, so it needs no attesting listing; the SAM count remains the only attesting reader and is still qualified under the identity that now includes provider and model.

### 0.4 Receipts and windows

Claude: the shared ledger (`ClaudeCallLedger`) rows under its role; sdk retries must be 0 (as today). Gemini: rows in the `gemini_vlm` ledger under the new stage, `identity_verified` required; a reply from another model is `rejected`, never used. Receipt: the reference verifier and confirmer already record their own evidence (`verification_record`, model-memory record with provider/model per confirmer); Gemini fills the same fields. The 1A `judge-execution-v1` receipt is NOT extended (it is judge-scoped). The concept call writes `SamConceptRecord` with `vlm_identity_sha256` and the provider id.

### 0.5 Failure and refusal paths

Load refuses: gemini/claude selected without enabled window/stage/images/cloud/listing/limits; non-`local` `concept_provider_id` without the matching limits; missing new key; a model id different from the window's; `max_calls_per_job` null where the window cannot hold it is allowed (`null` = unlimited, 457). Runtime: no cloud, unregistered job, budget refusal, deadline, bad JSON, wrong model, over-cap each return a closed code and leave the job unverified (reference: caps the job; memory: `completed_unverified`; concept: `sam_concept_vlm_failed`, no attestation). No local fallback.

### 0.6 Files touched

Hashed or manifest-listed (FLUX requal re-binds): `config.py`, `model_memory_pass.py`, `gemini_vlm_settings.py`, `gemini_vlm_provider.py` (stage plumbing only), `reference_judge_providers.py` (core extraction), `generation_pipeline_runtime.py`, `generation_reference_verification.py` (only if the reply type moves), `count_route_reading.py`, `count_qualification.py`, `sam_count_route.py` (client protocol only), `correction_production.py`, `count_source_counter.py` (client context). New modules enter the closure and the manifests (`qwen21_qualification`, `gemini_smoke`, `gemini_reference_smoke`, `flux2_private_http`, `images_edit_served_evidence`, `embedding_live_smoke`) as `test_evidence_hash_scopes` demands: `gemini_generation_verifiers.py`, `concept_provider_clients.py`.
Profiles that change (key added, committed value `local`/`null`): `dev.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `evaluation/r3-gen-8gb*.example.yaml`, `overlays/{model-memory-pass,route-a-generation-context}.example.yaml`; byte-frozen run overlays (`vast-arm-*`, `vast-route-a-local`) NOT edited (the loader must keep them valid; a frozen overlay without the new key conflicts with "missing key is refused", see Q4: I will check which are frozen and report). Digest pins to re-pin: `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_evidence_hash_scopes`, `test_config_key_effect` allowlist, the depth inventory.

### 0.7 Plan and finish line

1. Settings: new keys, validators, stages (`gemini_vlm_settings`), refusal tests first (tracked, attempt 1). 2. Shared Gemini call core + verifier + confirmer + wiring. 3. Concept clients + wiring in production and qualification. 4. Profiles + digest pins + docs (configs README, note, `EDITOR_VLM_RULES` pointer only if it states the pin). 5. Hypothesis tests for the three validators (closed-allowlist invariant: a provider is accepted iff window, stage, key, cloud, listing hold). 6. Test sets once through the slot, Ruff + mypy once, 3-10 mutants, Configuration audit.
## PM go (2026-11-05) and progress log

PM answers: Q1 new Claude arm role `sam_concept` (own ledger role), Q2 listing required for gemini AND claude confirmers/verifiers, Q3 separate Gemini stages `reference_verify`/`model_memory`/`sam_concept`, Q4 new required keys OK, frozen overlays never edited, Q5 cloud concept = doubles only, `use: attest` refused with cloud concept.

Frozen-overlay check (done, no STOP needed): the overlays (412/429/439/451 + `vast-*`) are partial patches deep-merged over `dev.yaml`/rendered Vast profile (`vast_flow_profile` doc). None writes `role_inference`, `sam`, `concept_*` or a full `reference_verification` block (only partial keys such as `reply_excerpt_bytes`), so the new keys live in the base profiles only and no frozen overlay is refused. No committed profile has `concept_timeout_seconds` (tests only).

Interpretation logged "PM decision pending user review": "own window" for the Claude concept role = own arm ROLE granted by name in the arm window (`granted_roles`, manifest v2) with its own per-job cap `concept_max_calls_per_job` and own ledger role; NOT a second Claude window block (that needs a new ledger/arm structure). Gemini roles get their own stage in the `gemini_vlm` window with own `stage_limits`.

Deviation from 0.3: the 1A judge code is NOT refactored (reviewed code); a small new shared Gemini call core lives in the new module instead.

Done so far (code edits only, nothing run):
- `claude_settings.py`: role `sam_concept` (ClaudeCallRole, escalation roles, arm roles, ClaudeArmRole, role_inference row). Rows added to dev, linux-h200, claude-vlm.example, evaluation/r3-gen-8gb(-correction).example.
- `gemini_vlm_settings.py`: stages `reference_verify`, `model_memory` (generate), `sam_concept` (edit) + constants.
- `config.py`: `reference_verification.max_calls_per_job` (required CallLimit); `SamCountRouteSettings.concept_provider_id` + `concept_max_calls_per_job` (present exactly with `concept_timeout_seconds`, explicit null kept in dump via model_serializer); helpers `_require_gemini_stage_listed_exactly`, `_require_gemini_window`, `_validate_sam_concept_provider`; reference/model-memory validators accept gemini (listing required; claude confirmer listing now required too).
- `model_memory_pass.provider_refusal` allows gemini (constant `CODE_GEMINI_NEVER_ATTESTS` removed, its test rewritten); `claude_reference_verifier_from_settings` checks listing for both roles; overlay `model-memory-pass.example.yaml` lists claude.

Done since (still nothing run but an import check): `generation_reference_verification` per-job cap (`call_cap_reached`); `gemini_generation_verifiers.py` (reference, memory and `sam_concept` stages; one mode per stage; listing check skipped for the concept stage because a translation is not a verdict); runtime wiring + `copy_context` in the memory pool; `claude_reference_verifier` serves role `sam_concept` (job mode `edit`, own prompt revision); new `concept_provider_clients.py` (`CloudConceptClient.bind_job` + `request_validated`, shared `JobCallCounter`, `cloud_concept_client_factory`, `cloud_translator_identity`); `SamCountRouteReader` passes `allow_cloud` and the original-prompt digest and binds a cloud client; `correction_production._member_reader` picks the client by `concept_provider_id`; `count_qualification._translator_identity` refuses a cloud concept provider (no route identity, so no qualification and no attestation); `CALL_LIMIT_KEYS` gains `concept_max_calls_per_job`; `reference_verification.max_calls_per_job: null` in dev, linux-h200, qwen-image-2-1.example, external-sglang-qwen-image-2-1.example, evaluation r3-gen-8gb(-correction).example (the two overlays with a partial block are untouched).
Tests edited so far: `test_generation_retrieval(.py/_config.py)`, `test_count_routes`, `test_sam_count_route`, `test_vlm_provider_neutral` (deletes the two new leaves first; MERGED pins still to re-pin).

Test-writing notes (2026-11-05 mid-session): `test_claude_reference_verifier.py` now has the concept-role tests (`concept_verifier`, `ask_concept`). Rigs to reuse for the Gemini tests: `tests/unit/test_vlm_gaps_1a_judge_stage.py::rig_for_prompt` (ModeRig from `test_vlm_gaps_1a_ledger_modes`, `fx.with_changes`/`fx.bound`, `FakeClient`/`response`/`write_key`/`IMAGES` from `test_gemini_vlm_provider`); construct `GeminiVlmProvider(settings, manifest, ledger, secret_loader, stage, call_prefix, model_id, client_factory)` then `GeminiGenerationVerifier(provider, stage=..., call_prefix=..., prompt_revision=..., role_cap=..., candidate_image=...)`. Concept client tests use a labelled `ConceptVerifier` double (`CloudConceptClient(provider_id, verifier, counter)`). Digest pins are computed after all edits with a `.tmp/gaps1b/` script, not by running failing tests. Run order after writing tests: import check -> one slot run per test set -> Ruff -> mypy.

TODO next: new tests (Gemini verifier/confirmer, concept clients, config refusal/override per key, Hypothesis, qualification refusal); re-pin digests (`test_vlm_provider_neutral`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_object_fit_config`, depth inventory); evidence-hash-scope manifests for the two new modules; docs (`configs/README.md`, `docs/note`); single test run via the slot, Ruff + mypy, mutants, Configuration audit rows.

Finish line: test sets in the brief pass; each role has a non-default override test and a refusal test for each missing/invalid field; committed profiles load unchanged in behaviour; no paid call; `tasks/R3_VLM_GAPS_1B_TASK.md` holds commands, mutants and audit rows.

## Configuration audit (decision 555 part 1B)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Reference verifier provider | `generation_pipeline.retrieval.reference_verification.provider_id` | exact `local`/`claude`/`gemini`; `validate_reference_verification_provider` | all six full profiles `local`; `gemini-vlm.example` stage listed when used | `test_vlm_gaps_1b_config.py::test_a_gemini_reference_verifier_loads_from_the_profile`, `..._is_refused_unless_every_gate_holds` (15 rows), `test_property_a_gemini_reference_verifier_loads_iff_every_gate_holds`; `test_reference_verifier_provider.py` | Configurable |
| Reference verifier per-job limit | `reference_verification.max_calls_per_job` (`CallLimit`) | int >= 1 or explicit null; fits window, stage and window-total (gemini); the claude limit is enforced per job, the arm ledger keeps its own cap (frozen 439 stack: null beside a finite budget); missing key refused | all six profiles `null` | `test_a_non_default_reference_call_limit_is_taken_from_the_profile`, `test_an_unlimited_reference_limit_needs_an_unlimited_window`, `test_a_claude_reference_limit_is_a_profile_value_beside_the_arm_ledger_budget`, `test_a_missing_reference_limit_key_is_refused`, zero/bool/string rows | Configurable |
| Gemini stage `reference_verify` | `gemini_vlm.stages`, `stage_limits` | listed exactly when the role is gemini; images room >= `max_references_per_call` | `gemini-vlm.example` | stage-not-granted, stage-granted-but-unused rows | Configurable |
| Model-memory Gemini confirmer | `model_memory_pass.confirmers[].provider_id: gemini`, `model_id` | window stage `model_memory`, one image, `model_id == gemini_vlm.model`, listed attester | `model-memory-pass.example` (doc) | `test_a_gemini_confirmer_loads_when_the_window_grants_its_stage`, `..._is_refused_unless_every_gate_holds` (9 rows), property test | Configurable |
| Model-memory per-job limit (Gemini share) | `model_memory_pass.max_calls_per_job` | share = limit // confirmers >= 1 and fits the window | all profiles 8 (inert while off) | `test_a_non_default_memory_limit_is_taken_from_the_profile`, `limit-below-one-call-per-confirmer` | Configurable |
| Claude confirmer listing | `verification.attesting_providers` | claude must be listed (537) | overlay lists `[local, claude]` | `test_a_claude_confirmer_must_be_listed_as_an_attester` | Configurable |
| SAM concept provider | `count_verification.sam.concept_provider_id` | exact `local`/`claude`/`gemini`; present exactly with `concept_timeout_seconds`; cloud refused under `use: attest` | `local` in the sam test blocks; tracked profiles read no SAM | claude/gemini load tests, 8+5 refusal rows, `test_a_cloud_concept_provider_is_refused_under_use_attest`, `test_the_concept_keys_belong_exactly_with_the_concept_timeout`, property test | Configurable |
| SAM concept per-job limit | `count_verification.sam.concept_max_calls_per_job` | `CallLimit`; fits arm budget / window | `null` | `test_a_non_default_concept_limit_is_taken_from_the_profile`, `test_an_unlimited_concept_limit_needs_an_unlimited_budget`, zero/bool rows | Configurable |
| Claude arm role `sam_concept` | `claude.escalation.primary_vlm_arm.granted_roles` | role granted by a NEW window; `sdk_max_retries` 0 | `role_inference` row `sam_concept` in dev, linux-h200, claude-vlm.example, r3-gen-8gb(-correction) | `role-not-granted`, `sdk-retries` rows; `test_claude_role_inference.py` | Configurable |
| Concept call prefixes and prompt revision | `claude-sam-concept`, `gemini-sam-concept`, `SAM_CONCEPT_REVISION` | ledger call-id prefix and prompt identity | n/a | `test_vlm_gaps_1b_concept_clients.py`, `test_vlm_gaps_1b_gemini_verifiers.py` | Artifact-bound (prompt revision, call-id prefixes) |
| Cloud concept translator identity | `cloud_translator_identity` -> `{provider_id, model_id}` | qualification refuses a cloud translator | n/a | `test_vlm_gaps_1b_concept_clients.py` | Safety-bound (fail closed, PM answer 5) |

Retained literals in the changed path: stage names `reference_verify`, `model_memory`, `sam_concept` and the arm role `sam_concept` (protocol-bound vocabularies); `job_mode="edit"` of the Claude concept client and the `(mode,)` unpacking of the stage mode sets (protocol-bound: the stage's allowed job modes); error `CODE_*` strings (protocol-bound); no `defect`.

## Test run 2 (focused, 80 files via the slot, `-n 2`, 1:27 h): 88 failed / 7853 passed / 2 skipped; fix list (progress note)

Run 1 (325 files) was stopped at 8% (projected 6 h) and replaced by the focused list `.tmp/gaps1b/f3.txt` (deleted at handoff). Failure groups and decisions:
- Claude refverify `fits_within` vs the arm budget REMOVED (the byte-frozen 439 stack has a null limit beside a finite budget: Q4 case, decision "PM decision pending user review": the claude reference limit is stored and enforced per job, the ledger keeps the window cap). Gemini keeps the strict fit.
- Existing tests updated: reference-verifier provider tests (gemini now has an adapter; memory role needs the listing), `test_model_memory_config` (`runtime()` lists claude), Claude role-set tests (`sam_concept` is a new arm-only role), stage vocabulary, config-key-effect allowlist rows, digest pins (`test_call_limit_null`, `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_attest_listing_paths`), evidence-hash-scope manifests (four modules), depth inventory row for `concept_provider_clients.request_validated` (added).
- Fixes after run 2 (all verified by run 4/5 below): `pins_neutral.py`/`pins_golden.py` scratch scripts computed the new digests (MERGED 8 keys, dev/linux-h200 golden and object-fit pins; only the two profiles with a generation pipeline and a Claude block moved, the seven example profiles kept theirs); `test_call_limit_null` excludes the two new leaves from its stack dumps and has a per-stack pin test; `test_auto_reference_off_golden` has `GAPS_1B_PREVIOUS` + `_drop_gaps_1b_leaves` (called from every older "previous" proof) + a new proof test; the concept reader tests use the French row `3 tasses`/`tasses` (an English-readable claim converts nothing); the Gemini limit test registers a second generate job (the ledger counts a job by id or by mode and digest); `GeminiGenerationVerifier` now also compares the provider's stage (`provider.arm.arm_role`) so a `count` provider cannot serve the `sam_concept` verifier (found by `test_a_verifier_serves_only_its_three_stages`).

## Test commands and results (T-VLM-GAPS-1B)

Interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, always `-B tools/agent-workflow/test_slot.py -- <python> -m pytest <files> -n 2 --basetemp=.tmp/gaps1b/<bt> --tb=short -rf -q` (private basetemp, no full suite in a worktree).
- Run 2 (80 files): 88 failed / 7853 passed (triaged above). Run 3 (4 pin files): 23 failed (pins and my new per-stack test, fixed). Run 4 (19 files: every previously failed file plus the four new 1B files): **1638 passed**, 0 failed (32:31). `test_vlm_provider_neutral.py` once: 174 passed. Run 5 (delta after Ruff formatting, the docstring/message edits and the `use: attest` test fix; the four 1B files, evidence-hash scopes, edit-arm verifier, reference-verifier provider, Claude reference verifier, call-limit null, config-key effect): **916 passed** (28:10).

## Open interpretations (PM decision pending user review) and `not_run`

- Own window for the Claude concept role = an own arm ROLE `sam_concept` in the one arm window (not a second Claude window block); Gemini roles each have their own stage and `stage_limits`.
- The Claude reference limit is a profile value enforced per job but not fitted to the arm budget (the byte-frozen 439 stack keeps a null limit beside a finite budget); Gemini keeps the strict fit.
- `use: attest` is refused with a cloud concept provider (PM answer 5); `count_qualification._translator_identity` refuses one too.
- `not_run`: any live effect of a cloud arm (Claude `sam_concept`, Gemini `reference_verify`/`model_memory`/`sam_concept`): paid calls are out of scope, all cloud paths are tested with labelled doubles and a fake Gemini client; no GPU or real SAM/VLM; the full suite (worktree rule; Ubuntu CI of the push is canonical); Windows plus Ubuntu CI dispatch.
- `ruff check --output-format concise` on the 41 changed `.py` files (src and tests, tracked and new): `All checks passed!`. `ruff format --check` on the same 41 files: `41 files already formatted` (after `ruff format` reformatted 3 of them; the first check found 9 E501 findings and 5 unformatted files, all fixed). `mypy` (the CI invocation, `files = ["src/image_correction"]`): `Success: no issues found in 462 source files`.
- Hypothesis (decision 130): `test_property_a_gemini_reference_verifier_loads_iff_every_gate_holds`, `test_property_a_gemini_confirmer_loads_iff_every_gate_holds`, `test_property_a_claude_concept_provider_loads_iff_every_gate_holds` (derandomized `ci` profile) and `test_the_job_counter_never_admits_more_than_the_limit` (counter invariant against an independent tally), plus the Gemini/Claude concept gate property tests.

## Mutants (scratch copy `.tmp/gaps1b/mut`, focused tests only, `-n 2`, `-x`)

| # | File and change | Result |
|---|---|---|
| M1 | `config.py` sam concept `use: attest` refusal off | KILLED (2 failed). First run SURVIVED: the test did not bind a report, so the earlier report gate refused; the test now binds `report_path`/`report_sha256` |
| M2 | `config.py` `_require_gemini_stage_listed_exactly` accepts a granted but unused stage | KILLED |
| M3 | `config.py` claude sam concept budget fit off | KILLED |
| M4 | `config.py` sam concept `policy.allow_cloud` check off | SURVIVED, equivalent: the Claude boundary (`validate_claude_boundary`) and the Gemini window validators refuse `allow_cloud: false` first for both cloud providers, so this line is defence in depth that no profile can reach alone |
| M5 | `config.py` gemini reference verifier listing check dropped | KILLED |
| M6 | `gemini_generation_verifiers.py` stage match dropped | KILLED |
| M7 | `concept_provider_clients.py` job counter reservation skipped | KILLED |
| M8 | `concept_provider_clients.py` image refusal off | KILLED |
| M9 | `concept_provider_clients.py` counter admits one extra call | KILLED |
| M10 | `count_route_reading.py` reader never binds the job to a cloud client | KILLED |
| M11 | `claude_reference_verifier.py` listing check also exempts the other roles | KILLED |

The first M7-M10 run showed `1 error` (a collection error: the scratch copy lacked `scripts/`); `scripts/` was copied and those four were re-run (table above is the valid result).

## Fix round 1 (decision 336 count 1): result, audit rows, checks, mutants

Findings fixed as bug classes (sibling probes in brackets). R-IDs R-261, R-236, R-093.

| # | Class | Fix | Test |
|---|---|---|---|
| F1 A1/B2 (P2) | per-job reference cap untested | `call_cap_reached` pinned for `local`, `claude`, `gemini` [at the cap, below it, `null`] | `test_generation_reference_verification.py::test_the_per_job_call_limit_*`, `test_a_limit_that_holds_*` |
| F2 A2 (P2) | Gemini verifier never ran through the real pool | real `ModelMemoryStage` + both factory branches (`model_memory_stage_from_settings`, `reference_verifier_from_settings`) with the real Gemini verifier, a refused job, the unlisted provider [role cap 12//2] | `test_vlm_gaps_1b_gemini_verifiers.py::test_the_memory_factory_*`, `test_the_reference_factory_*` |
| F3 A3 | Gemini reference image sent but not recorded | `ReplyCapture.image_transfers` filled by `GeminiVlmProvider.complete`, returned in `VerifierReply.image_transfers` [no image: `()`] | `test_a_reference_image_sent_to_gemini_*`, `test_a_call_without_an_image_*` |
| F4 B1 (P2) | cloud concept translator not qualifiable | `count_qualification.cloud_translator_identity` gives `{provider_id, model_id}` to `_translator_identity`/`sam_route_identity`; the production reader digests the route translator for every provider; `use: attest` still refused (report gate); CLI script refuses a cloud provider (no registered qualification job: open question) | `test_vlm_gaps_1b_concept_composition.py::test_the_route_identity_names_a_cloud_translator_*`, `test_a_cloud_translator_without_its_block_*`; the load refusal test of the first attempt |
| F5 | docs P3 | README rows, note lines, module docstrings | n/a |
| F6 | `_ADMITTED` shared by all verifiers | one `ContextVar` mapping keyed by a per-instance key (copy-on-write) [two verifiers, concurrent jobs in copied contexts] | `test_two_verifiers_admit_independently_*`, `test_concurrent_jobs_in_separate_contexts_*` |
| F7 | `JobCallCounter` unbounded | LRU table bounded by `tracked_jobs` (default `MAX_TRACKED_JOBS` 4096, safety-bound), refusal of `< 1` | `test_the_job_table_is_bounded_*`, `test_a_call_refreshes_its_job_*`, `test_a_counter_that_tracks_no_job_is_refused`, `test_a_non_default_tracked_job_bound_is_taken` |
| F8 | finite Claude reference limit above the arm budget cut silently | refused at load: "claude.escalation.budget.max_calls_per_job cannot hold reference_verification.max_calls_per_job" (PM decision pending user review) | `test_a_claude_reference_limit_is_a_profile_value_the_arm_ledger_budget_must_hold` |

Test hygiene found on the way: a synchronous `GeminiVlmProvider.admission_refusal` binds `_JOB_BINDING` in the worker's main context, which a later asyncio test copies (`test_gemini_route_a_stage` failed once in a long slice, passed alone twice). The 1B verifier test file now resets the binding after each test; the pre-existing tests that leave it set are unchanged.

### Configuration audit rows (fix round 1)

| Value | Config key | Example/profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| Reference per-job limit vs arm budget | `reference_verification.max_calls_per_job` (existing) | committed `null` in every profile | limits 1, budget-1, budget, `null` load | limit above budget, 0 | configurable (fit rule) |
| Counter table bound | `MAX_TRACKED_JOBS` / `tracked_jobs` (constructor) | default 4096 | `tracked_jobs=1` and `2` taken | `0`, `-1`, `True`, `1.5`, `None` | safety-bound (memory bound, a job that old has ended) |
| Cloud translator identity | derived from `claude.model_id` / `gemini_vlm.model` | n/a (no new key) | model change changes the digest | absent block refused | artifact-bound (names the provider and model) |
| Per-instance admission key | none (internal `itertools.count`) | n/a | two verifiers independent | unadmitted verifier refused | safety-bound |

### Tests run (focused slices through `test_slot.py`, `-n 2`, private basetemp, interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`)

| Slice | Result |
|---|---|
| four 1B files | 141 passed (final run after the last edit, 4:04) |
| `test_generation_reference_verification`, `test_model_memory_stage`, `test_reference_verifier_provider`, `test_claude_reference_verifier`, `test_sam_count_route`, `test_sam_count_attestation`, `test_count_qualification` (+ config) | 1132 passed |
| `test_vlm_gaps_1a_*`, `test_vlm_provider_neutral`, `test_count_routes`, `test_correction_production`, `test_gemini_vlm_provider/seam/route_a_stage/client_pin/edit_*`, route-A and reply-failure suites | 1775 passed, 1 failed (`test_complete_without_an_admission_in_its_task_is_refused`: stale context binding of an earlier test in the worker; passed alone twice; hygiene fixture added) |
| `test_config_key_effect`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden` | 868 passed |
| `test_evidence_hash_scopes` | passed serially in three parts (67 + 28 + 4; one run is ~20 min) |
| `test_r3_semantic_attestation` | 250 passed serially (8:23) |
| `test_agreement_count_route`, `test_claude_count_*`, `test_count_attestation`, `test_count_rescoring` | 235 passed |
| `test_count_set_generation` | passed serially in two parts (the last 19 selected tests 19 passed) |
| gemini correction route/edit preflight/reference smoke, pipeline wiring, correction adapter (`-n 2`, 665 passed before a node loss at a gpu-preflight test) | passed |
| gpu preflight entry points, model-memory pass/pipeline/config, reference pipeline, concept clients (serial) | 333 passed |
| every committed `configs/*.yaml` loaded (scratch script) | all load except `knowledge-curator-import.example.yaml` (a different loader shape, unchanged by this task) |

xdist `node down: Not properly terminated` (`OSError: Errno 22` in the worker's helper) hit five long `-n 2` slices at different tests while other agents ran heavy jobs on the machine; every test it hit passed when run alone or serially. Not a test failure; reported as environmental.

Ruff check: `All checks passed!` on 13 changed files; `ruff format --check`: `13 files already formatted` (after formatting my own new test file); mypy (CI scope, `src/image_correction`): `Success: no issues found in 462 source files`.

### Mutants (fix round 1, scratch copy, focused tests, one worker)

| # | Mutant | Result |
|---|---|---|
| M1 | `call_cap_reached` branch `if False:` (replay of review A M1) | KILLED (`..._per_job_call_limit_refuses_the_next_call_and_caps[local]`) |
| M2 | model-memory pool drops `copy_context().run` (replay of review A M2) | KILLED (`test_the_memory_factory_composes_a_gemini_confirmer_*`) |
| M3 | per-instance admission key constant | KILLED (`test_two_verifiers_admit_independently_*`) |
| M4 | Gemini provider records no `image_transfers` | KILLED (`test_a_reference_image_sent_to_gemini_*`) |
| M5 | counter never evicts (`while False:`) | KILLED (`test_the_job_table_is_bounded_*`); the first form (`pass` in the loop) hung and was not counted |
| M5b | counter does not refresh a job on reserve | first SURVIVED, then killed by the new `test_a_call_refreshes_its_job_*` |
| M6 | Claude reference limit fit check off | KILLED (`..._arm_ledger_budget_must_hold`) |
| M7 | cloud translator identity model constant | KILLED (`test_a_claude_translator_identity_names_the_claude_model`) |

### Not run and open

- `not_run`: live Claude/Gemini calls, GPU, a qualification run of the cloud concept (no registered qualification job; the CLI refuses a cloud provider, open question for the PM), a full suite (worktree rule), the Windows CI.
- PM decision pending user review: F8 (finite Claude reference limit above the arm budget is refused instead of cut), the CLI refusal of a cloud concept provider.

## AUTO PROGRESS 2026-11-05T15:32:33+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-vlm-gaps-1b):
  - `## r3-vlm-gaps-1b`
  - `M src/image_correction/concept_provider_clients.py`
  - `M src/image_correction/config.py`
  - `M src/image_correction/gemini_generation_verifiers.py`
  - `M src/image_correction/gemini_vlm_provider.py`
  - `M src/image_correction/route_a_reply_capture.py`
  - `M tests/unit/test_vlm_gaps_1b_config.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_vlm_gaps_1b_config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/concept_provider_clients.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/gemini_generation_verifiers.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/gemini_vlm_provider.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/route_a_reply_capture.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tasks/R3_VLM_GAPS_1B_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/.tmp/gaps1b/mutate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_vlm_provider_neutral.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_vlm_gaps_1b_concept_clients.py`
- last assistant text: T-VLM-GAPS-1B is done in the worktree, with nothing committed (the PM commits). - **Result:** 'local', 'claude' and 'gemini' are now a validated provider choice for the generation reference verifier, the model-memory confirmers and the SAM concept call. Each role has its own per-job limit (committed profiles keep 'local', with limits 'null'), and a missing key is refused. Details are in 'tasks/R3_VLM_GAPS_1B_TASK.md', 'docs/note/R3-vlm-gaps-1b.md' and 'configs/README.md'. - **Tests:** - Every file that failed in the earlier run, plus the four new 1B test files, passed in one slot run: 1638 pas ...

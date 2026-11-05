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

## AUTO PROGRESS 2026-11-05T10:47:08+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-vlm-gaps-1b):
  - `## r3-vlm-gaps-1b`
  - `M configs/README.md`
  - `M configs/claude-vlm.example.yaml`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/overlays/model-memory-pass.example.yaml`
  - `M configs/qwen-image-2-1.example.yaml`
  - `M docs/note/README.md`
  - `M src/image_correction/call_limits.py`
  - `M src/image_correction/claude_reference_verifier.py`
  - `M src/image_correction/claude_settings.py`
  - `M src/image_correction/config.py`
  - `... 38 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/.tmp/gaps1b/pins_neutral.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/images_edit_served_evidence.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/qwen21_qualification.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/flux2_private_http.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/src/image_correction/gemini_reference_smoke.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_edit_arm_verifier.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_call_limit_null.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/support/config_effect_allowlist.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_claude_output_cap_profiles.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1b/tests/unit/test_gemini_vlm_settings.py`
- last assistant text: Adding the four newly reachable modules to the four implementation manifests, starting with where 1A added its entries.

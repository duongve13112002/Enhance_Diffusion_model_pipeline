> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-VLM-GAPS-1B review A (attempt 1, commit 96979864, base bcff7fa8)

Reviewer: Sonnet 5.5 (effort not set by the brief). Read-only on code; no GPU, no paid/network call, `.secrets/` untouched. R-IDs: R-261, R-236, R-093.

## Step 0

Unknowns (ranked) and how each was answered:
1. Can a cloud verifier/confirmer attest without `verification.attesting_providers` listing it (runtime, not only load)? **No**: listing is checked at load (`config.py` validators) and again in the composition factories (`gemini_generation_verifiers.py`, `claude_reference_verifier.py`), each refusing every role except `sam_concept`, which never attests.
2. Is the per-job counter / role cap race-free and do null/negative/bool/str limits fail closed? Counter is lock-guarded; limits use the existing `CallLimit` type. The per-job reference cap is correct but **untested** (finding 1).
3. Does `sam_concept` leak into the byte-frozen arm windows? No: the new ledger role is additive, no role CHECK constraint exists, frozen overlays are untouched (git stat: only `model-memory-pass.example.yaml` changed under overlays; 1275 frozen-stack tests pass).
4. Do the two new modules enter every implementation manifest? Yes (four manifests; `test_evidence_hash_scopes` passes).
5. Open points: see "Implementer open points".

Finish line: findings with severity/evidence, coverage table, mutants, test results, scratch removed. Met.

## Findings (most severe first)

No P0/P1. Two P2 test gaps (each proven by a surviving mutant), one P2/P3 evidence-parity item, three P3.

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P2 (test gap) | `src/image_correction/generation_reference_verification.py:~1103` (`call_cap_reached`) | The per-job reference cap `admits(self.calls + 1, self.settings.max_calls_per_job)` is the only enforcement of the Claude reference limit (config deliberately does not fit it to the arm budget, point b) and of the Gemini `role_cap` job share. No test exercises it. | **Reproduced**: mutant M1 (`if False:` in place of the check) leaves 292 tests green (generation_reference_verification*, reference_verify_reply_failure, 1B config, reference_verifier_provider, generation_pipeline_runtime). Expected: at least one failure. Impact: a regression removing the cap would let one job spend the whole arm budget on reference verification. Fix: a test with `max_calls_per_job=1` and two images, asserting the second image makes no provider call and records `call_cap_reached`, for both Claude and Gemini verifiers. |
| 2 | P2 (test gap) | `src/image_correction/model_memory_stage.py:~198` (`contextvars.copy_context().run`), `generation_pipeline_runtime.py:~1749` (`model_memory_stage_from_settings`, Gemini branch, `share`) and `:~1837` (`reference_verifier_from_settings`, Gemini branch) | The Gemini verifier needs the caller's admission ContextVar inside the stage's worker pool; no test runs a Gemini verifier through the real `ModelMemoryStage` pool, and no test composes the two Gemini factory branches. | **Reproduced**: mutant M2 (drop `copy_context().run`) leaves 100 tests green (model_memory_stage, model_memory_pipeline, 1B gemini_verifiers). Without the copy a Gemini confirmer raises `JOB_NOT_REGISTERED` in the worker thread and every job ends `not_confirmed`, a silent loss of the feature. My probe (doubles, real stage and pool, real Gemini verifier, ledger on) confirms the shipped code works: allowed job -> `confirmed`, 1 call, ledger row `('job-1','generate','model_memory')`; `allow_cloud=False` and an edit-mode digest -> `not_confirmed`, 0 calls. Fix: promote that probe to a tracked test and add a factory-composition test for both branches. |
| 3 | P2/P3 (reasoned; PM may downgrade) | `src/image_correction/gemini_generation_verifiers.py` (`VerifierReply(content, sha256, model, call_id)`) | The Gemini adapter returns `VerifierReply` with no `image_transfers` (`ProviderReply` carries no transfer manifests), so the reference-verification job-record summary omits the transfer records for reference images sent to a third party that the Claude path records. `docs/note/R3-vlm-gaps-1b.md` says Gemini "fills the same fields". Evidence-binding parity gap for a paid third-party route. | Full-path reasoning from the adapter and the Claude verifier's `image_transfers` fill. Fix: surface the fitted-image records from the Gemini provider / `ReplyCapture` into `VerifierReply.image_transfers`, or state the gap in the note and `docs/` and add a record field saying "not recorded". |
| 4 | P3 (docs) | `docs/note/R3-vlm-gaps-1b.md:42` | Says a cloud concept provider "works for `qualify_only` only". Code refuses it too: `count_qualification._translator_identity` rejects any cloud translator, and production `_count_route_reader` composes readers only for `use: attest`, which is refused with a cloud concept provider. The cloud concept clients are unreachable from production in this build (consistent with PM answer 5, doubles-only). | Reasoned from code. Fix: reword the note. |
| 5 | P3 | `src/image_correction/concept_provider_clients.py` (`JobCallCounter._spent`) | Never evicts job ids; unbounded growth over a factory lifetime. Unreachable today (finding 4). | Reasoned. Fix: evict on job end or bound it. |
| 6 | P3 (reasoned) | `src/image_correction/gemini_generation_verifiers.py` (module-level `_ADMITTED`) | One ContextVar is shared by every `GeminiGenerationVerifier` instance (reference, memory, concept). An admission by instance X satisfies instance Y's `__call__`. No mode bypass: `_call` re-admits via Y's own `provider.admission_refusal(allow_cloud=True, mode=Y.mode)`, and `allow_cloud` is only ever True there. | Reasoned. Fix (optional): key the ContextVar per instance. |

## Coverage table

| Dimension | Result |
|---|---|
| Provider-to-role identity binding | Clean: Gemini stage names (`reference_verify`, `model_memory`, `sam_concept`) bound per role; `model_id == window.model` checked for memory; probe shows an edit-mode digest is refused. |
| Unlisted-provider bypass | Clean (load plus composition, both providers, all roles except `sam_concept`); `use: attest` refused with a cloud concept provider. |
| Negation/quantity in limits | Clean: `max_calls_per_job: CallLimit` (explicit `null` = unlimited, required key); Gemini confirmer share `max_calls_per_job // len(confirmers)` consistent with the stage's `planned` check; config tests pass. Finding 1 for the Claude per-job cap test. |
| Frozen-overlay load | Clean: overlays untouched; 1275 frozen-stack/config tests pass (run2). |
| Job-counter concurrency | Counter is lock-guarded; pool probe passes; finding 2 (test) and 5 (growth). |
| Reply schemas vs Gemini provider projection | Clean by static check: reference `minItems/minLength/maxLength` are local-only (dropped), `maxItems/enum` allowed; memory `enum`; concept `anyOf` with a null alternative. |
| Evidence binding / manifests | Four implementation lists include `claude_reference_verifier.py`, `concept_provider_clients.py`, `gemini_generation_verifiers.py`, `generation_reference_verification.py`; `test_evidence_hash_scopes` passes. Finding 3 (transfers). |
| Configuration audit | New required keys present in every committed profile and refused when missing; concept keys present exactly together with `concept_timeout_seconds` (validator plus wrap serializer). Clean. |
| Paid-call windows / per-job limits | Gemini validators check stage listed, cloud policy, image room, `fits_within` job/stage/window caps. Claude reference has no fit check (same as base; point b). |
| Lifecycle | No new long-lived resource; `asyncio.run` per Gemini call; pool uses the existing stage executor. Clean. |
| Security / secrets | No secret path touched; `.secrets/` not opened. Clean. |
| Tests and docs | Findings 1, 2, 4. `configs/README.md` and the model-memory overlay example updated. |

## Mutants (scratch copy under `.tmp/rev1b`, at most 3)

| Mutant | Change | Result |
|---|---|---|
| M1 | `generation_reference_verification.py`: per-job cap check -> `if False:` | **Survived** (292 passed) -> finding 1 |
| M2 | `model_memory_stage.py`: drop `contextvars.copy_context().run` | **Survived** (100 passed) -> finding 2 |
| M3 | `concept_provider_clients.py`: `allow_cloud=job.allow_cloud` -> `True` | **Killed** (2 failed, `test_a_job_the_provider_does_not_admit_makes_no_call`, `test_the_reader_sends_nothing_for_a_job_the_provider_does_not_admit`) |

## Test results (every command through `tools/agent-workflow/test_slot.py`, `-n 2`, project `.venv`)

- Delta set (4 new 1B files, vlm_provider_neutral, vlm_gaps_1a_*, config_key_effect, evidence_hash_scopes, json_depth, object_fit_config, call_limit_null, auto_reference_off_golden, count_routes, model_memory_{config,pass,stage}, reference_verifier_provider, claude_reference_verifier, sam_count_route, edit_arm_verifier): **2346 passed**, 1 warning (anyio typing warning, unrelated).
- Frozen-stack/config sweep (vast_flow_profile, claude_arm_config, r3_config_499, route_a_config, generation_retrieval_config, claude_output_cap_profiles, reply_excerpt_profiles, measurement_day_caps, claude_role_inference, gemini_vlm_settings, attest_listing_paths, gemini_edit_profiles, pcr2_measure, vast_kit): **1275 passed, 1 skipped**.
- Pool probe (doubles): as in finding 2.
- `--hypothesis-profile=explore` hunt: **not_run** (slot starvation: both slots were held by other worktrees for about 2.5 h; the delta set ran with the default derandomized `ci` profile, and no new grammar/parser was found in the delta that is not already covered by the 1B property tests it contains).
- `rg -l "configs/" tests` sweep: **not_run** (same reason; run2 covers the config-reading test files that name the changed profiles).
- Mutant tool note: the first mutant launch failed because the slot launcher resolved `bash` to the WSL stub; relaunched with the Git Bash path. No effect on results.

## Implementer open points

- **(a) `sam_concept` as an own role inside the one arm window:** acceptable. It matches PM answer Q1 (own ledger role) and keeps one window for the budget. No leak into frozen windows.
- **(b) Claude reference limit not fitted to the arm budget:** acceptable. The base had no fit check either and the ledger's arm cap still holds. The null limit beside a finite budget is documented but misleading; the per-job cap that actually bounds it is untested (finding 1), which is the real defect here.
- **(c) M4 (sam concept `policy.allow_cloud` check off) called equivalent:** agree, reasoned (not rerun). `validate_claude_boundary` refuses Claude with `allow_cloud: false`, and the Gemini window validator (`config.py:11380`) refuses it for Gemini, both before `_validate_sam_concept_provider` (`config.py:12912`) runs, so the check is defence in depth.

## Verdict

No P0/P1. Two P2 test gaps (findings 1, 2) are proven by surviving mutants and should be fixed in one attempt: add the per-job cap test, the Gemini-in-real-pool test and the two factory-composition tests. Finding 3 should be fixed or recorded explicitly in the note; findings 4-6 are P3.

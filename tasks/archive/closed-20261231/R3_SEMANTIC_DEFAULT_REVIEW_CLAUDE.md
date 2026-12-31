> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SEMANTIC-DEFAULT a1: Claude high-risk review (first review, single pass)

Reviewer: Claude Opus 5.5 (Claude Code), fresh; agent review under user delegation, not human review. The Sol review runs separately.
Scope: `git diff 1173d30 34f51eb` (commits 65248d3, e82c1b2, 34f51eb), worktree branch r3-semantic-default-20261009. Requirements: decisions 187 (R-058), 198b (R-027), 153b (R-028), CLAUDE.md s10; briefs in `.tmp/pm-input/`.

## Verdict: FAIL

Four blocking P2 findings (F1-F4) and two non-blocking P3 findings (F5-F6). Wrong-authorization or data-loss defects: none. The global allowlist, the request-vs-deployment global permission bound and the M6 plan binding hold. F1 lets a source default silently override the deployment's preservation choice. F2 lets an unverified automatic global result skip the decision 148 (I1) final-count pause. F3 accepts a vacuous structural inventory as "unchanged". F4 drops the original reasons when it rewrites the status.

## Findings

### F1 (P2, reproduced): deployment `policy.preservation_mode` is ignored; a source request default now decides it
- **Where:** `src/image_correction/contracts.py:83` (request `CorrectionPolicy.preservation_mode` default changed `pixel_exact` -> `semantic`); `src/image_correction/correction_runtime.py:97-119` (`CorrectionRuntimeSettings` has no preservation field) and `:1509-1536` (`_validate_request_policy` never compares preservation). No runtime consumer reads `resolved.settings.policy.preservation_mode` (the only reader is `qwen_smoke.py:548`). The audit row's override test `tests/unit/test_semantic_default.py:157-171` asserts only the loaded value, not its effect.
- **Probe:** `.tmp/review-claude/test_review_claude_probes.py::test_probe_deployment_pixel_exact_is_ignored` (copied tree, import origin asserted). The probe loads `configs/dev.yaml` with `policy.preservation_mode: pixel_exact` and builds `correction_settings_from_runtime`. It then calls `DurableCorrectionRuntime._validate_request_policy` twice: with `CorrectionPolicy.model_validate({})` and with an explicit `semantic`.
- **Observed:** admission accepts both requests and the default policy is `semantic` (`request default preservation_mode: semantic`). **Expected:** under a `pixel_exact` deployment, a request without the field runs `pixel_exact`, or the runtime refuses it. A request that asks for `semantic` must not weaken the deployment. This is the spec's open question 1, the conservative option, and the pre-mortem vector "Profile/Source Mismatch".
- **Wrong outcome:** an operator who selects `pixel_exact` (decision 187 "selectable") still gets semantic execution. Raw native candidates and global edits are then accepted without exact pixel evidence. The brief says "Source defaults never decide it silently"; here a source default decides it. The config audit row and `configs/README.md` claim a selectable profile setting, but the setting has no effect (CLAUDE.md s5 "ignored field").
- **Bug class / sibling sweep:** deployment-policy fields that are not projected into runtime admission. `allow_cloud/pose/layout/global_edit`, `placement_approval` and `require_same_size` are projected and bounded (`correction_runtime.py:1654-1659`). `preservation_mode` is the only policy field without projection. `reference_asset_paste` and `generated_region_reinsert` are fixed to `False` on both sides.
- **Minimal fix:** add `preservation_mode` to `CorrectionRuntimeSettings` and refuse a request whose mode is weaker than the deployment's (`pixel_exact` deployment with `semantic` request). Give an omitted request field the deployment value, not a source literal. If the request schema keeps a default, it must not decide execution. Add an effect test: a `pixel_exact` profile with a semantic or omitted request is refused or runs `pixel_exact`.

### F2 (P2, reproduced with one stubbed predicate; reachability reasoned): the automatic `completed_unverified` branch skips the I1 final-count pause
- **Where:** `src/image_correction/candidate_coordinator.py:699-721` runs before the R3/I1 check at `:769-775`. With `allow_unverified=True`, `_has_automatic_global_evidence` drops the all-regions-global condition at `:1201-1203`. `global_edits.approved_global_regions` skips non-global edits (`global_edits.py:75-79`), so a plan with one GL global edit plus a local content-introducing edit (ADD or unobserved entity) is admissible through human plan review and M6.
- **Probe:** `test_review_claude_probes.py::test_probe_unverified_branch_skips_final_count[unchanged|missing]`. It uses the durable registry harness from `test_semantic_default.py:485` with `CandidateCoordinator._requires_final_count` stubbed `True`, which models the stored plan's ADD obligation (`reviewed_placement.authorization_requires_final_count`).
- **Observed:** with structure `unchanged`, the job goes to `awaiting_candidate_review placement_final_count_required`. With structure `missing`, it goes to terminal `completed_unverified global_structure_evidence_missing`. **Expected:** both pause for the human final count (decision 148: "a candidate of an ADD plan never completes automatically, composite or not").
- **Wrong outcome:** a mixed global+ADD job gets weaker evidence (missing structure) and still terminates automatically. It never receives the attested final count that verified structure would have required.
- **Bug class / sibling sweep:** new terminal path ordered before existing pause invariants. Sibling checked: relation envelopes are excluded (`:1171`). Placement child jobs are not checked on this branch (`placement_for_child`); unreachable unless a child plan carries a global region (see F5). Composite final integrity is not affected (`result.composite is not None` refuses).
- **Minimal fix:** in the `COMPLETED_UNVERIFIED` branch, apply the same pauses before terminal completion (`_requires_final_count`, relation). Alternatively, keep the all-regions-global requirement when `allow_unverified=True`, so a mixed plan goes to review. Add a durable test with a real mixed GL+ADD stored plan.

### F3 (P2, reproduced): an empty structural inventory proves "unchanged" and auto-passes
- **Where:** `src/image_correction/structural_verification.py:53-80` (no non-empty condition); `src/image_correction/verification_contracts.py:153` (`objects` has no `min_length`). The property test `tests/unit/test_global_structure.py:223-258` encodes `all([]) -> allowed`.
- **Probe:** `test_probe_empty_inventory_passes` runs `comparison(objects=[])` with both completeness flags true, identity and layout `passed`, and non-blank evidence strings.
- **Observed:** `evaluate_global_structure` gives `unchanged`, and the gate gives `passed_automated_checks / all_automated_checks_passed`. **Expected (153b):** pass only when structural verification shows no lost or added object, with counts, protected identity and layout. An inventory with no rows contains no counts and cannot show any of these, so it is "inconclusive or unverifiable" and must not pass.
- **Wrong outcome:** under grammar-constrained decoding, the cheapest schema-valid verifier reply (an empty array plus `true`/`passed`) authorizes an automatic global pass. Nothing compares source and candidate objects. A lazy or small VLM (the 8 GB default is Qwen3.5-2B under `trust_all`) produces this shape easily. The task note accepts empty inventories as "object-free scenes", but no image evidence supports that claim.
- **Bug class / sibling sweep:** a vacuous-truth allowlist (quantifier over an empty set). Sibling: `protected_identity: passed` with no protected entity rows is the same vacuous form. Distinct-identity, sum-equal and count-direction siblings are covered correctly.
- **Minimal fix:** treat `objects == ()` as `UNVERIFIED` (`global_structure_inventory_empty`), or require `min_length=1`. Object-free scenes then end `completed_unverified`, which is fail-closed. Update the property oracle.

### F4 (P2, reproduced): the structural wrapper replaces earlier NEEDS_REVIEW reasons instead of adding to them
- **Where:** `src/image_correction/result_gate.py:143-154`, where `values.update(status=..., reason_codes=(verdict.reason_code,))`.
- **Probe:** `test_probe_structural_wrapper_drops_base_reasons` with `mandatory_status="unverifiable"` and with `uncertainties=(...)`.
- **Observed:** the base decision is `needs_review ('mandatory_requirement_unverifiable',)`. With structure missing, it becomes `completed_unverified ('global_structure_evidence_missing',)`, so the mandatory reason is gone. With structure unchanged, it stays `needs_review`. `visual_verification_missing` (verifier absent) is replaced the same way. **Expected:** 153b asks for "a precise reason". The decision must keep every unresolved reason, for example `('mandatory_requirement_unverifiable', 'global_structure_evidence_missing')`.
- **Wrong outcome:** in automatic mode, the terminal job and the stored final decision say only that structural evidence was missing. The requested edit's own mandatory requirement was also unverified, or the verifier never ran. Consumers such as AUTO-MODE and the user get an incomplete reason. The result is also inverted: weaker structural evidence produces a terminal status, while complete evidence produces a review pause.
- **Bug class / sibling sweep:** status overrides that discard reasons. The `CHANGED -> NOT_COMPLETED` override at `:147-150` drops base NEEDS_REVIEW reasons in the same way. Base hard failures (`NOT_COMPLETED`/`FAILED`/`UNSUPPORTED`) are retained correctly.
- **Minimal fix:** merge reasons (`base + (verdict.reason_code,)`, deduplicated) in both override branches. Add a tracked test for each base NEEDS_REVIEW reason.

### F5 (P3, reasoned, non-blocking): the new terminal state is not propagated to sibling allowlists
- `src/image_correction/wp8_contracts.py:1460-1480`: `TERMINAL_STATES` and `_STATE_OUTCOMES` lack `completed_unverified`. A WP8 live poll (`wp8_live.py:1305,2272`) would wait until its deadline and then misclassify the job. `src/image_correction/correction_jobs.py:1184` requires placement completion proof only for `COMPLETED`, so a placement child that reaches `COMPLETED_UNVERIFIED` skips it (unreachable today without a global child plan). Fix: add the state to both allowlists and require the proof for both completion states.

### F6 (P3, reproduced, non-blocking): three safety-bound conjuncts are untested
Reviewer mutants on the copied tree; focused tests were `test_semantic_default.py`, `test_global_structure.py` and `test_candidate_coordinator.py`, with an unmutated baseline of 325 passed. All three mutants **survived** (`.tmp/review-claude/mutants.json`):
- M1: delete `support.policy.preservation_mode != "semantic"` (`candidate_coordinator.py:1204`). Survived; masked today by M4/T9.
- M2: `_requires_global_structure` returns `False` on an unreadable plan (`:1057-1058`). Survived; masked by the final-count fail-closed path.
- M3: the `completed_unverified` branch ignores `route.production_eligible`/`evaluation_only` (`:703-705`). Survived. An evaluation-only route could then end terminal `completed_unverified`.
Fix: add one tracked refusal test per conjunct.

## Non-blocking notes
- **Trustworthiness of the structural signal (PM/user decision):** the verdict rests entirely on one self-reported verifier object from the same call (`verification_contracts.py:127-170`, `structural_verification.py:35-80`, `STRUCTURAL_SYSTEM_TEXT`). Under the default `trust_all`, the verifier may be the planner's model (Qwen3.5-2B on 8 GB). No measured inventory, identity or layout accuracy exists, which the implementer discloses. Hash binding (`result_gate.py:125-140`) proves which images were judged, not that the judgment is right. Consider a configured qualification flag on the structural verifier before global automatic pass is enabled. That is the R3-AUTO-MODE/PM scope.
- Prompt growth: `STRUCTURAL_SYSTEM_TEXT` and the larger schema can exceed `max_prompt_bytes`, which raises `VisualVerifierError`, which ends `completed_unverified`. That is fail-closed, but it is not measured on the dev or H200 budgets.
- A malformed `structural_comparison` invalidates the whole verifier payload, so requirement checks are lost too. The outcome is fail-closed `completed_unverified`, but diagnostics are poorer.
- `assert result.editor_result is not None` in production code (`candidate_coordinator.py:1215`) is stripped under `-O`; it is guarded earlier by `_has_bound_raw_candidate`.
- Manifest tuples insert `structural_verification.py` after `technical_verifier.py` (not alphabetical). Tests pass, so this is a nit only.
- `implementation-notes.md`: the title was renamed and a new section placed above the live log's intro paragraph; the 153b entry is appended as a bullet. PM wording fix at integration.
- Ignored local `configs/evaluation/*.local.yaml` files without both policy keys will now refuse to load. That is intended, but the PM should know before live runs.

## Coverage table

| Dimension | Checked how | Result |
|---|---|---|
| Correctness: result gate wrapper and structural evaluator | Read `result_gate.py:110-155`, `structural_verification.py`; probes | F3, F4 |
| Edge/failure paths (missing, incomplete, malformed, forged, misbound) | Read; ran `test_global_structure.py` (all pass); copy/construct revalidation reviewed | Clean except F3/F4 |
| Permission expansion: global allowlist (grammar/parser/plan/support/R8) | Read `global_edits.py`, `observation_audit.py:238-253,450-460`, `audit_plan.py:678-691`, `support_assembly.py:693-705`; dependency-chain traversal; property tests in `explore` profile | Clean; request <= deployment via A1 (`correction_runtime.py:1518-1528`) intact |
| M6 plan-bound approval | Read `reviewed_authorizations.py:510-556`; actor/bundle/config/permission refusal tests pass | Clean (recipe only; AUTO-MODE contract documented) |
| R8 durable raw-global acceptance | Read `candidate_coordinator.py:699-760,1153-1303`; durable matrix passes; probe and 3 mutants | F2, F6 |
| Automatic-mode semantics (never pass without verified structure) | Durable matrix; probes; branch ordering trace | Pass never granted without UNCHANGED, but F2 (final count) and F3 (vacuous UNCHANGED) |
| Evidence binding: structural verdict hash-bound | `StructuralVerificationRecord` in `FinalResultDecision` inside the hashed `_result_summary` (`candidate_coordinator.py:1874-1876`); R8 recomputes and compares report bytes; durable test asserts stored hashes | Clean (F4 is reason completeness) |
| Evidence-hash scope fixes (5 scopes) and no historical rebinding | Read 4 manifest tuples; ran `test_evidence_hash_scopes.py` (in 127-pass run); `git diff --stat` shows no `runs/` change | Clean |
| Configuration audit: preservation_mode | Loader, schema, runtime projection traced; probe | **F1** (ignored deployment field) |
| Configuration audit: allow_global_edit, outside_support_mode, ratio | Schema/loader validation (`config.py:4479-4485,4699-4703,6866-6889`); quoted `'off'`; refusal tests; profiles dev (3 routes) and H200 (1 route) | Clean |
| 153b thresholds | None introduced; exact equality is classed safety-bound and documented in dev/H200 comments | Acceptable; F3 concerns the equality oracle, not a threshold |
| Literal classification | Task file sections reviewed against the diff | Complete; F1 contradicts the "configurable" row for preservation |
| Trustworthiness of structural signals | Research table cross-checked against source (observation audit, SAM, pixel metrics rejected correctly) | Note above |
| Lifecycle/cleanup | Terminal state, purge-marker transaction (`correction_jobs.py:1240-1246`) and its test reviewed; no processes added | Clean; F5 siblings |
| Security/secrets | Diff has no credential paths; reviewer did not touch `.secrets/` | Clean |
| Tests: Hypothesis property and pre-mortem table | Ran properties with `--hypothesis-profile=explore` (4 passed); pre-mortem table at task lines 83-96 | Present; the "Profile/Source Mismatch" row is not exercised (F1); the property encodes F3; F6 gaps |
| Docs | README, configs/README, DATA_MODEL, verification.md, owning note, index, implementation-notes | Accurate except the configs/README selectability claim (F1) and the implementation-notes placement nit |

## Commands run (canonical `.venv` Python 3.12.10; PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH and `-o pythonpath` = worktree or copy `src`, TEMP/TMP and basetemp under `<wt>/.tmp/review-claude`; every pytest through `.tmp/pm-scripts/test_slot.py`, `-B -X faulthandler`, no faulthandler timers)
- Import origin asserted: worktree `src/image_correction/__init__.py`; probes assert copy origin.
- `pytest -n 0 tests/unit/test_global_structure.py tests/unit/test_semantic_default.py`: 129 passed in 14.63s (unit / mock_contract).
- Same two files with `--hypothesis-profile=explore -k "property or conjunct"`: 4 passed in 5.96s.
- `pytest -n 2 test_evidence_hash_scopes.py test_result_gate.py test_observation_verify.py test_visual_verifier.py test_auto_reference_off_golden.py`: 127 passed in 68.73s.
- Probes on the copied tree (`test_review_claude_probes.py`): 7 passed, each asserting the observed defect (a first run hit an import-name error in the probe itself, which was fixed).
- Mutant baseline on the copy: 325 passed. The first mutant run was invalid because the copy lacked `prompts/` (all three "killed" by an unrelated FileNotFoundError); after copying `prompts/` and `contracts/`, the rerun had all 3 survive.

## not_run
- Full suite and CI: prohibited in the worktree.
- Ruff/mypy: author ran them; no concrete suspicion.
- Author's 15 mutants and 27-file affected selection: not rerun (decision 111/120).
- Live GPU/VLM/provider/network, Linux and H200: not authorized. All judge inputs are labelled doubles.
- Real mixed GL+ADD stored-plan durable run for F2: harness cost. The probe stubs one predicate and the reachability trace is above.

## Cleanup
Removed the copied tree, basetemps and probe Hypothesis directory: 19,432,889 bytes, no reparse points. Kept `.tmp/review-claude/{mutants.json, run_mutants.py, test_review_claude_probes.py}` (about 11.6 KB, cited above). The pre-existing `<wt>/.tmp/hypothesis` (created 06:29, before this review) was left untouched. No process is left running.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3-MULTIPASS a1: independent first review (Claude Opus 5.5)

Agent review under user delegation (single pass, decision 112). Scope: `git diff 1173d30..edf4c92`, task file, brief, R-031..R-035, G-16/G-17. Reviewer did not write the change.

**Verdict: FAIL** (one P1, three P2; all reproduced or full-path reasoned).

## Findings

### F1 (P1, reproduced): multi-pass on any non-composite (default semantic) preservation route always fails

- **Where:** `src/image_correction/correction_pipeline.py:965-982` sets `composite_mask` to the cumulative diagnostic mask even when `sent is None`; `:1174-1181` then calls the technical verifier with `raw_support_mask_png=composite_mask`; `src/image_correction/correction_composition.py:149-150` raises `ValueError("a sent-canvas support mask requires the composite strategy")` for a non-composite strategy; `correction_pipeline.py:1193-1203` maps it to `FAILED technical_verifier_failed`.
- **Repro:** probe `test_probe_native_semantic_route_without_drift` = `tests.unit.test_reference_pass_execution.execute(monkeypatch, composite=False)` (clean editor double, no drift). Observed: `failed ('technical_verifier_failed',)`, 1 editor call. Expected: `passed_automated_checks` after 2 passes plus whole verification.
- **Impact:** R-034's default (semantic) preservation path never works; multi-pass is usable only on `deterministic_composite` routes. `test_original_preservation_detects_or_reconstitutes_raw_background_drift[False]` passes for the wrong reason: the crash happens before any drift is compared.
- **Fix:** pass `raw_support_mask_png` only when the strategy is composite. For native routes, give the technical verifier the cumulative mask as its diagnostic/native support mask. Add a native no-drift test that must pass and a native drift test that asserts the drift reason code.
- **Class/sweep:** a pass-only branch reused a composite-only contract. Siblings checked: the composite branch is correct (zero mismatch outside the cumulative union against the original, `:1220-1283`). Gemini routes (non-composite) take the same failing path.

### F2 (P2, reproduced): each pass prompt tells the editor to "protect" objects that later passes add

- **Where:** `src/image_correction/support_assembly.py:1619-1632` builds `requirements` from the full plan, so a later pass's requirement gets `PROTECT`. `edit_compiler.py:201-205` renders it under CONTENT TO PRESERVE, and `reference_prompt_compiler.py:660-666` renders it as keep lines.
- **Repro:** probe `test_probe_pass1_prompt_protects_later_object` (default two-object fixture). Pass-1 dispositions are `{'q1': REPAIR, 'q2': PROTECT}`. The prompt contains `- [q2] (protect, mandatory) A bowl.` and `CONTENT TO PRESERVE - Requirement [q2]: A bowl.` The bowl does not exist in the pass-1 source.
- **Impact:** the editor is told that an absent object is a mandatory, protected outcome. It may add the bowl in pass 1 without its reference. Pass-1 verification marks q2 not applicable, so that unreferenced addition passes. Pass 2 then adds a second bowl. The reviewed per-pass semantics are not what is sent.
- **Fix:** in pass mode, leave pending requirement IDs (later objects plus dependent/global checks) out of the editor request's rendered outcomes and preservation. For example, filter them in `_edit_request` from `reference_pass` + pending set. Keep them for verification as not applicable.
- **Class/sweep:** pass-scope leakage. A sibling with the same root: the whole-request verification uses the last pass's `edit_request`, so `region_scope_summary` (`visual_composition.py:619-627`) lists only the last object's regions while judging all objects. This is fail-closed but can produce false refusals. Pass-1 global count/negation checks that depend on later objects are also rendered to the editor as outcomes.

### F3 (P2, reproduced): the auto-mode `total_reference_limit` forces passes when the route cap is sufficient

- **Where:** `src/image_correction/reference_pass_execution.py:83-89` uses `min(route max, policy max, references.total_reference_limit)` in every mode. `total_reference_limit` is read only by the auto allocator (`auto_references.py:404`), so in `mode: off` it is inert for single-pass execution.
- **Repro:** probe `test_probe_off_mode_auto_limit_forces_split`: route `max_reference_images=2` (MULTIPLE), two manual references, `mode: off`, `total_reference_limit: 1`. Observed: 2 editor passes. Expected: `run_reference_passes` returns None, so one pass sends both references, which the route accepts. With `total_reference_limit: 0` (valid, `ge=0`) the planner refuses `multipass_route_has_no_reference_capacity` for a request that the single path executes.
- **Impact:** R-031 allows splitting only "when the route reference cap is too small". This adds extra editor calls and compounded edits, or refuses outright, purely because the feature is enabled.
- **Fix:** in off mode compute the cap from the route and policy only. In auto mode reuse the allocator's exact cap expression, including `ReferenceSupport.NONE` giving 0. Add tests for both modes.

### F4 (P2, reasoned + probe): `pass_timeout_seconds: 60.0` everywhere, and realistic values cannot be configured (G-17)

- **Where:** all ten profiles set `60.0` (`configs/dev.yaml:1735`, `configs/linux-h200.yaml:748`, `configs/external-sglang-qwen-image-2-1.example.yaml:640`, `configs/services/correction.example.yaml:474` and six more). `test_all_committed_profiles_explicitly_disable_every_multipass_setting` pins 60.0. The validator `config.py:5057-5070` reserves `support + 2*max_passes*pass_timeout + cleanup <= candidate_timeout`.
- **Repro:** probe `test_probe_dev_profile_cannot_hold_listener_scale_pass_timeout` on dev (candidate 1400, support 300, cleanup 20): 60 and 270 are accepted; 300 and 900 are refused ("cannot fit candidate deadline"). The author's own test refuses 400. The dev Qwen-Image route has a 900 s listener deadline and a 1080 s request timeout (`dev.yaml:331-332`); G-17 records about 30 s per step on 8 GB.
- **Impact:** setting only `enabled: true` on dev bounds every Images Edit call to at most 60 s (`openai_images_correction_route.py:470`, context deadline replaced by the pass deadline), so every Qwen-Image pass returns TIMED_OUT. No value close to the measured route time fits. The final-verification windows reuse the editor-scale `pass_timeout_seconds` for VLM calls, which over-reserves. The task classified this reservation as safety-bound, but it is a deployment choice.
- **Fix:** derive each profile's value from the selected route's measured deadline (at least the route `request_timeout_seconds`). Add a separate, validated final-verification window (VLM scale). Refuse `enabled: true` when the pass timeout is below the route's editor timeout. Raise the candidate budget in any profile meant to enable multi-pass. Update the pinned profile test.

### F5 (P3, reproduced; non-blocking): test gaps shown by surviving reviewer mutants

Three reviewer mutants ran on a copied source, using the two new test modules only (52 tests). All three **survived**:
- **M1:** delete `correction_pipeline.py:460`, the check that each whole verification's visual source must equal the original source.
- **M2:** `reference_pass_execution.py:104-111` treats unknown strength as optional. The R-032 claim that "unknown strength is conservatively mandatory" is untested.
- **M3:** `reference_pass_execution.py:154` drops the final-verification window reservation.

There is also no execution-level test for `subset_non_mandatory` omission evidence, `max_passes` refusal, `multipass_vlm_budget_unbound` or `multipass_deadline_budget_unavailable`.

### F6 (P3; non-blocking): author scratch left behind

The author left `.tmp/hypothesis/` (Hypothesis constants cache, about 184 KB, created 06:39) and an empty `.tmp/tests/`. `cleanup.json` says only `.tmp/multipass/reports` remains. Reviewer runs added constants files to the same cache, and the reviewer removed only its own.

## Non-blocking notes (not findings)

- **N1 (R-035 interpretation, for the PM/user):** per-pass and whole visual verification calls are not debited from `max_extra_vlm_calls`. All identity calls share `extra+1`. With dev `max_extra_vlm_calls: 1`, an auto-mode 2-pass job needs at least 4 identity calls and can never pass. This is fail-closed, but the intended accounting should be confirmed.
- **N2:** the task file (line 31) still calls the decision-201 choices "pending user review" (G-16) and does not state "default preservation is semantic". This is a PM wording fix.
- **N3:** a halted chain returns the intermediate (NEEDS_REVIEW) candidate with only the earlier objects and no reason code marking the chain incomplete. A review surface should label it as partial.
- **N4:** in off mode, `multipass_final_verifications` repeats the same `whole` result once per pass and persists duplicate "identity" reports.
- **N5:** settings dumps outside the identity payload (`wp8_evaluation.py:1786`, `b3_cluster_smoke.py:1221`) now carry the disabled `multipass` block in auto mode. Identity hashes are unaffected (`config.py:6370-6374`).

## Claims verified

- **Inherited golden:** `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` fails identically on a `git archive` copy of base 1173d30 and at head: index 4906, `r` vs `l`. Confirmed inherited.
- **Crash incident record:** present (task file lines 35-41). The retained reports and `commands.json` contain no `faulthandler_timeout` or `dump_traceback_later`, and `pyproject.toml` has no faulthandler option. The reviewer did not reproduce the crash (timers are forbidden). The CPython attribution stays PM evidence, as the author states.
- **199a off-mode:** the off-golden, config, and both new modules pass at head (150 tests). The identity payload drops a disabled block, and `_omit_off_references` keeps base omission.

## Coverage

| Dimension | Result | How checked |
|---|---|---|
| Correctness: pass planning, object closure, mandatory retention | clean in the planner; F3 at the cap input | read `reference_multipass.py`; Hypothesis `explore` (2000 examples) passed; probe F3 |
| Preservation vs original (R-034) | composite clean; **F1** native broken | traced pipeline/composition; probe F1; composite tests |
| Halt on unverified intermediate (R-033) | clean (N3 note) | read loop `:237-241`; author test |
| Whole-request verification | functional; F2 sibling (region scope) | traced `verify_multipass_whole`, `build_visual_verification_request` |
| Editor prompt per pass | **F2** | probe printed the compiled pass-1 prompt |
| Shared VLM budget (R-035) | as designed; N1 | read `SharedVlmCallBudget` / `identity_judge` / stage remainder |
| Cancellation, timeout, editor failure on pass k | clean | read loop and `_chain`; author tests; M3 gap (F5) |
| Revocation / rights expiry mid-chain | clean | per-pass `prepare_auto_reference_support` with full horizon; real-registry test |
| Hash chain / evidence binding | clean; F5 M1 gap | validator `:367-472`; tamper tests; M1 |
| Security / authorization | clean | placement authority resolved once, exact retargeted request check; whole-carrier binding requires same authority and material; no new paths or secrets |
| Configuration audit | **F4**; four keys required, strict and explicit in ten profiles; refusal tests present | read `config.py`, profiles, validator; probe F4 |
| Literal classification | F4 (2*max_passes is a deployment choice, not safety-bound) | task-file table vs code |
| Lifecycle / cleanup | no new processes; F6 scratch | read routes (`owned` cleanup unchanged); `.tmp` listing |
| Tests (fail without fix) | F1 wrong-reason pass; F5 three survivors | three mutants on copied source |
| Docs | deferred to acceptance (allowed); N2 | task file |
| Research evidence table | present | task file |

## Commands (all through `test_slot.py`, `.venv` Python, `-B -X faulthandler`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_BASE_URL` removed, basetemp/TEMP/TMP under `.tmp/review-multipass/`, no faulthandler timers)

- Probes `test_review_probes.py` (5): 2 passed (origin, F4 bounds), 3 failed as findings F1/F2/F3. unit/mock_contract, labelled doubles.
- New modules plus `test_auto_reference_off_golden.py` and `test_auto_reference_config.py`, `-n 2`: **150 passed in 57.10s**.
- `test_reference_multipass.py -k property --hypothesis-profile=explore`: 1 passed.
- Golden pin at base copy and at head: 1 failed each, identical failure.
- Mutants M1/M2/M3 on `.tmp/review-multipass/mut/<m>/src` (import origin asserted by a failing origin probe): 52 passed each, so all survived.
- not_run: full suite (forbidden); Ruff/mypy (no concrete suspicion; the author ran them); live GPU/provider; Linux runtime; crash reproduction (timers forbidden).

Scratch `.tmp/review-multipass/` was removed after this review. Nothing is left running.

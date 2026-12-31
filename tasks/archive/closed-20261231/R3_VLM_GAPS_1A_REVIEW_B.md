> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review B (2 of 2) of T-VLM-GAPS-1A attempt 1 (commit c40c8bd6, base 3acd1191)

Kind: review, read-only on code (this file is the only edit). R-IDs: R-261, R-236, R-259. Written 2026-11-05.

## Step 0 (before any finding)

Unknowns:
1. Whether the implementer's "green" claim reproduces on these bytes (review A ran no tests).
2. Whether the Gemini judge/count/enhancement attestation gates really consult `verification.attesting_providers` (537) and never attest alone (309).
3. Whether ledger stage scoping and the mode-set admission can be bypassed by a second code path (spoofed mode, cross-stage rows).
4. Whether the capture directory guard covers symlink/junction aliasing, not only lexical forms.
5. Which pre-mortem classes (A1-A16, B1-B12, C1-C20, D1-D11, L1-L8, H1-H7) have tracked tests.

Plan and finish line:
1. Run the named test sets through `test_slot.py` (`-n 2`, private basetemp under `.tmp/vlm-gaps-1a-review-b/`), Hypothesis `explore` on the `test_vlm_gaps_1a_*` suites.
2. Read the diff by risk: attestation + ledger + provider, receipt, enhancement, capture guard, config validators, committed profiles.
3. Up to 3 mutants on a scratch copy (riskiest lines).
4. Own verdict first, then read review A and rule on its 7 P3 findings.

Finish line: findings (P0-P3, file:line, probe, observed vs expected, impact, fix, reproduced/reasoned), pre-mortem table, clean-dimension table, test and mutant results, review A ruling; scratch removed.

## Verdict (formed before reading review A)

**Three defects that block: F1, F2 and F3 (all P2). No P0/P1.** No attestation-gate bypass found: nothing attests alone (309), the gate is `verification.attesting_providers` plus a bound qualification report (537), the `claude` judge is refused at load, every committed profile keeps `local`, new keys are required, call limits are `CallLimit` profile values (457). F1 and F2 are fail-closed or startup-time, so no wrong authorization or data loss; they are P2 because the delivered feature (F1) or the local profile on an SDK-less host (F2) does not work, and F3 because five tracked tests are red (CI red). The 380 new tests and the Hypothesis `explore` hunt (251) are green; the digest-pin suites, hash scopes, off golden, count routes and reader inventory are green.

## Findings

| # | Sev | Evidence | Where |
|---|---|---|---|
| F1 | P2 | reasoned (full path) | `candidate_coordinator.py:1831` |
| F2 | P2 | reproduced (probe) | `reference_judge_providers.py:58`, `requirement_runtime.py:103` |
| F3 | P2 | reproduced (5 red tracked tests) | `count_source_counter.py:780`, inventories, `test_vlm_gaps_1a_enhancement.py:264` |
| F4 | P3 | reasoned | tests (coverage that hid F1) |
| F5 | P3 | reasoned | `gemini_vlm_settings.py` `GEMINI_VLM_STAGE_MODE_SETS` + `reference_judge_providers.py` `role_cap=None` (review A F3, F5 confirmed, no new item) |

### F1 (P2): the Gemini count reader is handed the verifier's prompt digest, not the job's original-prompt digest

- Where: `candidate_coordinator.py:1831` `original_prompt_sha256=provenance.prompt_sha256`, with `provenance = visual.provenance` (line 1814), `visual = result.visual_report`.
- Probe (read path): `VerificationProvenance.prompt_sha256` (`verification_contracts.py:494`) is set from `call.prompt_sha256` (`visual_verifier.py:922`), and `call.prompt_sha256 = sha256(system_text + b"\x00" + user_text)` (`visual_verifier.py:1220`, `:1580`): the hash of the verifier's own prompt. The implementer's note (task file, Part A) justifies the argument with `correction_gate.py:1355`; that line compares the PLANNER replay provenance (`request.reviewed_plan.provenance`, another class) with `bundle.original_prompt_sha256`. The two are different values.
- Observed: `GeminiCountRouteReader.read` forwards the digest to `GeminiCountReader.verify_for_job` -> `GeminiVlmProvider.admission_refusal(mode="edit", original_sha256=<verifier prompt hash>)`, which looks the pair up in the pinned job manifest. The manifest holds the job's original-prompt digest, so every production read is refused `JOB_NOT_REGISTERED` (`count_route_unavailable`/budget-free refusal, no call, no row).
- Expected: the digest is `sha256` of the stored request's original prompt (what `api.py:119` and `audit_service.py:1148` compute). `stored_route_inputs` (`count_route_reading.py:192`) already loads and validates that stored request but returns only `(source, allow_cloud)`.
- Impact: route `gemini` (decision 555 Part A) can never read or attest a count in production; it fails closed (no wrong pass, no spend). Every unit test passes because no tracked test feeds a real `VerificationReport` through `_read_count_route` for `gemini` (F3). Nothing attests alone, so there is no wrong-authorization risk.
- Minimal fix: have `stored_route_inputs` also return `sha256(request.original_prompt.encode())` (or read it from the stored bundle) and pass that; add a coordinator test with a real report whose `provenance.prompt_sha256 != sha256(original_prompt)` that asserts the reader receives the original-prompt digest. The same wrong source applies to the SOURCE counter path through `run_counter_sources`/`correction_review_operator._relative_count_sources`; check it takes the digest from the bundle (`bundle.original_prompt_sha256`, correct) and not from a report.

### F2 (P2): importing `requirement_runtime` now imports the `google-genai` SDK for every profile

- Where: `requirement_runtime.py:103` (`from image_correction.reference_judge_providers import gemini_reference_judge_from_settings`) -> `reference_judge_providers.py:58` (`from image_correction.gemini_visual_transport import reservation_refused`) -> `gemini_visual_transport.py:27` (`from image_correction.gemini_vlm_provider import ...`) -> `gemini_vlm_provider.py:46-48` (`from google.genai import errors/types`, `google.genai._gaos...`).
- Probe: `probe_block.py` (meta-path finder that raises `ModuleNotFoundError` for `google.*`), run on the worktree `src` for `image_correction.config`, `count_qualification`, `reference_judge_providers`, `requirement_runtime`; result in Test results.
- Expected (repo convention, A15): the SDK is imported lazily; `google-genai` is pinned only in `requirements-editor.txt` and `docs/dependencies-and-environments.md:99` documents an absent or wrong SDK as the setup refusal `vlm_gemini_sdk_unavailable`, not an import error. `reference_judge_providers.py:70,159,486` and `requirement_runtime.py:865` already import the provider lazily and say so; line 58 defeats that. `audit_provider_clients.py:661` states the rule.
- Impact: a correction/VLM host installed without `requirements-editor.txt` (independent-service hosts, section 8) fails with `ModuleNotFoundError` at `import requirement_runtime`, reached from `correction_production`, `correction_runtime` and `generation_run`, even with every profile `local`. The only tracked import test (`test_importing_the_count_modules_does_not_import_the_gemini_sdk`, `test_vlm_gaps_1a_count.py:749`) covers the count modules, not this chain.
- Minimal fix: import `reservation_refused` lazily inside the function that uses it (or move it to a module without the SDK), and extend the no-SDK test to `requirement_runtime` and `reference_judge_providers`.

### F3 (P2): five tracked tests are red at this commit (reproduced)

Run: `named` set (`2 failed, 1380 passed`) and `configs` sweep (`4 failed, 29161 passed, 93 skipped`); logs `named.log`, `configs.log`. None of the five test files is touched by the commit, except where noted; the cause is new code that the pinned inventories and old tests do not know. CI (Ubuntu, every push) would be red.

| Test | Cause in this commit | Fix |
|---|---|---|
| `test_config_key_effect.py::test_every_validated_model_is_a_scanned_root_or_a_skipped_root` | `AutoReferenceEvidence` (validated in `auto_reference_stage`) and the new `JudgeExecutionReceipt` are validated from data and are neither `EXTRA_ROOTS` nor `SKIPPED_ROOTS` | classify both (scan `AutoReferenceEvidence.judge_receipt`/`destination`, or skip with reason) |
| `test_json_depth.py::test_closed_capability_inventory` | new unbounded `json.loads(reply.content)` at `count_source_counter.py:780` (`GeminiSourceCounter._one`), absent from `tests/fixtures/r3_depth_inventory.json`; the transport validator at `:761` already parsed the same text | reuse the validated payload or `loads_bounded`; if kept, add the inventory row with its class |
| `test_tracked_config_sweep.py::test_no_test_reads_the_configs_directory_unregistered` | the implementer's own `test_vlm_gaps_1a_enhancement.py:264` (`ROOT / "configs"` `rglob`) | use `tests.support.tracked_configs` |
| `test_generation_correction_config.py::test_after_generation_refuses_an_artifact_root_that_is_not_a_safe_run_directory[runs]` | the new capture-overlap validator now refuses (`schema_failure_capture.directory must not overlap generation_pipeline.store.artifact_root`) a profile with `artifact_root: runs` that loaded before when correction is off | decide whether a store root equal to or above `runs` must overlap-refuse; update the test or the predicate |
| `test_relative_count_method.py::test_an_unknown_method_is_refused_by_the_config[value6]` | row `source_counter: gemini` was an "unknown counter" row; `gemini` is now a known counter, so the profile is refused for the dev profile's stale `sam` block (`the sam block belongs exactly to ...`), not for `relative_count` | replace the row (a Gemini counter needs its block) |

Not caused by the commit: `test_claude_usd_budget.py::test_the_status_script_prints_amounts_only` (`0.000000` vs `1.000000`): it fixes the budget month to 2026-10 and today is 2026-11-05, and neither the test, `scripts/claude_usd_status.py` nor `claude_call_ledger` is in the diff (reasoned, no baseline run). The 4 collection errors on `tests/fixtures/precision_*_probe.py` come from my file list (`grep -l "configs/"` also lists fixtures, which are not tests), not from the commit.

### F4 (P3, coverage): the named tests that would have caught F1 are absent

No tracked test references `gemini_route_identity`, `_cloud_call_observations`, `CLOUD_CALL_ROUTES`, `gemini_count_reader_from_settings`, `GeminiVlmCallLedger.batch_capacity`, the `reader_identity` Gemini branch, `run_qualification(allow_cloud)` for gemini or `scripts/count_verifier_qualification.py::_gemini_reader`. Pre-mortem tests A7 (`test_counter_identity_digest_covers_every_reader_value`, `test_reusable_kind_is_an_exact_allowlist`), A9 (`..._entity_text_cannot_widen_the_schema`, `test_negated_entity_is_not_counted_by_a_cloud_counter`), A10 (`test_qualification_runner_cannot_skip_the_ledger`, `test_prepricing_is_advisory_reservation_decides`) and a cancel test (A12, C17) do not exist; H6 is a matrix test, not a Hypothesis property; no judge test for surrogate/depth bomb replies (C18). Mutant M3 (provider-equality check of `reader_admits` removed) survived the focused tests for the same reason. Fix: add them (small, CPU, doubles), including a coordinator test with a Claude-provider reading offered to the Gemini route.

### F5 (P3): review A F3 and F5, confirmed without new items.

## Pre-mortem classes (`covered` = tracked test by name in `tests/unit/test_vlm_gaps_1a_*`; verdicts are reasoned from names and code, not from a re-run unless Test results says so)

| Class | Verdict |
|---|---|
| L1 | covered (`two_mode_stage_provider_constructs_and_requires_explicit_mode`) |
| L2 | covered (`binding_carries_mode_and_digest_per_task`, `concurrent_generate_and_edit_jobs_never_share_a_mode`) |
| L3 | covered (`stage_mode_matrix_refuses_every_pair_outside_the_set`) |
| L4 | covered (`complete_without_admission_in_same_task_is_refused`) |
| L5 | covered in code (`GeminiVlmProvider.reservations` -> `job_calls(stage=)`) and by `reservations_counts_one_stage`; no concept-selection-level test (partial) |
| L6 | covered (`call_prefixes_are_distinct_and_in_grammar`, `same_call_id_other_stage_refused_not_free`) |
| L7 | partial: `role_cap_comes_from_the_stage_block` exists; judge and enhancement pass `role_cap=None` by design (review A F5, P3) |
| L8 | covered (`adding_a_stage_without_a_new_manifest_is_refused`) |
| A1 | covered (`only_the_exact_gemini_spelling_names_*`) |
| A2 | covered (explicit-null / non-default / block refusals) |
| A3 | partial (`cross_validators_refuse_each_inconsistent_profile`; no test named for `route: vlm` vs `verification.provider_id`) |
| A4 | covered (`cross_validators...`, `job_that_forbids_the_cloud_makes_no_call`) |
| A5 | partial (one combined attestation test, no per-direction pair) |
| A6 | partial: config-level (`never_attests_without_a_bound_report`), no coordinator test with a gemini report (F3, F1) |
| A7 | gap (F3) |
| A8 | covered (reply matrix tests) |
| A9 | gap (F3) |
| A10 | gap (F3); code reads correct (every request goes admission -> reserve) |
| A11 | covered (`never_repaired`) |
| A12 | partial (deadline yes, cancel no) |
| A13 | covered (`job_cap_refuses_..._every_later_one`, `provider_error_fails_that_target_and_the_next_still_runs`) |
| A14 | covered (`counter_inside_a_running_loop_is_refused_without_a_call`) |
| A15 | partial: count modules tested only; defect F2 |
| A16 | covered: digest-pin suites (`test_count_routes.py`, `test_object_fit_config.py`, `test_call_limit_null.py`, `test_auto_reference_off_golden.py`) pass |
| B1-B12 | covered (all named: provider refusals, exclusivity, plain-prompt fallback, recheck digest, NFD, ledger checks, lineage provider, no images, no attestation, caps, no secret in records, committed profiles) |
| C1-C9 | covered (judge_config, judge_evidence, judge_receipt, judge_adapter incl. `receipt_entry_without_a_ledger_row_is_refused_at_finish`, `unverified_model_keeps_the_reply_but_supports_no_verdict`) |
| C10, C11 | not applicable: the receipt carries digests, no judge artifact files (read in `auto_reference_judge_receipt.py`) |
| C12 | partial: `configured_identity_follows_the_profile`; no production caller re-verifies stored evidence against the profile (review A F4) |
| C13 | covered (`failed_negation_call_the_judgement_never_recorded_is_refused`, `stage_limit_also_holds_the_negation_call_in_mode_vlm`) |
| C14 | partial: no judge path attests (read); no test named for it |
| C15, C16, C19 | covered (`every_call_books_its_own_stage`, `cloud_not_allowed_makes_no_call_and_no_row`, `error_text_never_carries_...`) |
| C17 | partial (running-loop and concurrency yes, cancel no) |
| C18 | partial (non-JSON reply yes; no surrogate or depth case for judge; `test_json_depth` is global) |
| C20 | covered: `test_auto_reference_reader_inventory` passes |
| D1-D11 | covered (capture_overlap suite incl. junction and link-swap at write, both writers share one predicate, record holds reply only) |
| H1, H3, H4, H5, H7 | covered (Hypothesis in judge_config, judge_receipt, capture_overlap) |
| H2 | partial (only the source-refusal property) |
| H6 | gap as a property (matrix test only) |

## Coverage table

| Dimension | Result |
|---|---|
| Correctness | F1 (wrong digest source) |
| Edge and failure paths | clean (refusal stops later targets, budget refusal leaves no row, setup failure counted) |
| Security and secrets | clean (digests only in receipts; key shapes refused before a row) |
| Evidence binding | F1; receipt/ledger binding otherwise clean (review A F4, F6 hardening) |
| Attestation (309, 537) | clean: `reader_admits(counter, provenance, kind)` requires counter in `VERIFIER_CALL_ROUTES`, provider and model equality, kind revision; Claude and Gemini readings never serve each other |
| Paid-call windows | clean (reserve before dispatch, stage-scoped counts, job/stage/window/USD) |
| Configuration audit | clean (required keys refused when missing; committed profiles keep `local`; `claude` judge refused; limits are profile `CallLimit`s, explicit null = unlimited) |
| Lifecycle | clean apart from F2 (one `asyncio.run` per target, admission and `complete` in one task) |
| Tests and docs | F3 (red tests), F4 (coverage); the docs were not part of my runs |
| Digest pins, manifests | clean: `test_evidence_hash_scopes`, digest-pin suites and committed-profile sweeps pass; only the two inventory pins of F3 (a, b) are stale |

## Test results

All runs went through `test_slot.py` (`-n 2`, private basetemp), waited for a slot (other agents held both for about 70 minutes; no bypass), project `.venv`, `ANTHROPIC_*` unset, no network.

| Set | Result |
|---|---|
| 9 `test_vlm_gaps_1a_*` suites | `380 passed` |
| Hypothesis `--hypothesis-profile=explore` on the 4 suites that hold `@given` (capture_overlap, count, judge_config, judge_receipt) | `251 passed` |
| `named`: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_count_routes`, `test_auto_reference_reader_inventory`, `test_vlm_provider_neutral`, `test_cloud_audit_features`, `test_audit_failure_capture`, `test_claude_count_attestation` | `2 failed, 1380 passed` (F3 a, b). Digest-pin suites, hash scopes, off golden, count routes, reader inventory: green |
| configs sweep (`grep -l "configs/" tests`, 374 files, minus the 9 already run) | `4 failed, 29161 passed, 93 skipped, 4 errors` (F3 c, d, e; the claude_usd_budget date failure, not the commit; 4 errors = non-test fixture files in my list) |
| importers of the changed modules not in the sweep (142 files) | `1 failed, 7162 passed, 8 skipped` (`test_json_depth::test_closed_capability_inventory`, F3 b) |
| import probe `probe_block.py` (google.* blocked) | `config`, `count_qualification` import OK; `reference_judge_providers` and `requirement_runtime` fail `ModuleNotFoundError` (F2) |
| `test_importing_the_count_modules_does_not_import_the_gemini_sdk` | passes, but covers only the count modules |

## Mutants

On a scratch copy of the tree under `.tmp/vlm-gaps-1a-review-b/mut-*` (never the worktree), focused tests only, `-n 2`. First attempt failed at collection: several tests assert `image_correction.__file__` lies under `<root>/src`, so a bare `src` copy is refused; the scratch must be a full root (src, tests, configs, scripts, contracts, prompts, docs, pyproject.toml). Results below.

| # | Mutant (scratch root) | Focused tests | Result |
|---|---|---|---|
| M1 | `gemini_vlm_provider.py` `admission_refusal`: drop `or chosen not in self._modes` | ledger_modes, judge_adapter, count (157) | survived, judged equivalent: a single-mode stage is already held by `chosen != self._mode`, and a two-mode stage's modes equal the manifest's own modes, so `manifest.admits` refuses any other string (defence in depth, no wrong result) |
| M2 | `auto_reference_judge_receipt.py` `verify_judge_receipt`: drop the `original_prompt_sha256` binding | judge_receipt, judge_stage, judge_evidence (66) | killed by `test_receipt_spoof_matrix_refuses_a_foreign_binding[overrides2]` (`DID NOT RAISE JudgeReceiptError`) |
| M3 | `count_qualification.py` `reader_admits`: drop `same_provider(provenance.verifier_provider_id, reader[0])` | count_routes, claude_count_attestation, vlm_gaps_1a_count (319) | survived: 318 passed; the one failure (`test_a_vlm_or_claude_source_counter_attests_with_its_identity[claude]`) fails the same way without the mutant, because `copy_tracked_tree` needs a Git index that my scratch root lacks (`ProjectPathError`, rerun with `runs/`, `models/` added, same result). No test feeds a reading of the other cloud provider with the same model id into the Gemini route (F4). The model-id equality and `counter == route_kind` still hold, so the practical risk is low; the gap is real |

Mutants run: 3 of 3 (none `not_run`). Scratch roots removed with the rest of `.tmp/vlm-gaps-1a-review-b/`.

## Ruling on review A's 7 P3 findings

Formed from my own reading before I read review A; none of the seven is raised to P2 as stated.

| A.F | Ruling | Reason |
|---|---|---|
| F1 raw call ids in lineage | confirm P3 | `prompt_enhancement.py` stores `list(client.call_ids)`; the docstring says hashed. Not a secret, never an attestation input |
| F2 judge config does not require `max_images_per_call >= 2` | confirm P3 | fails closed at run time as `judge_setup_refused`; no wrong verdict |
| F3 `reference_judge` admits `generate` | confirm P3 | no caller binds `generate`; allowlist only wider |
| F4 `configured_judge_identity`, `parse_judge_receipt` have no production caller | confirm P3 | receipt is checked once at mint time plus the ledger check in `GeminiReferenceJudge.finish`; stored evidence is not re-verified later. Watch item, not a wrong result |
| F5 `role_cap=None` for judge and enhancement | confirm P3 | job cap, stage limit, window and USD guard still hold |
| F6 `finish` checks receipt entries are ledger rows, not the converse | confirm P3 | under-reporting inside the receipt only; the ledger counts every row |
| F7 coverage gap | confirm, and its consequence is F1 here | the missing coordinator/`gemini_route_identity` tests are exactly why F1 is green; M3 also survived |

Review A statements refuted by my runs: "coordinator: clean" (F1), "no SDK import at module load (tested)" (F2: only the count modules are tested), "existing tests loosened only as designed" and the digest-pin claims (F3: five tracked tests are red). Review A ran no tests, so these were `reasoned` there.

## Delta re-review (decision 112 step 4): commit d17f6e05 against c40c8bd6

**Verdict: PASS.** No P0-P2 finding. Evidence: `git diff c40c8bd6..d17f6e05` (src read in full, tests by name and the new coordinator/imports files) and the task section "Fix round 1 finished". The changed lines show no regression.

| Finding | Fixed as a class? | Evidence |
|---|---|---|
| B-F1 wrong original-prompt digest | Yes | `stored_route_inputs` now returns `sha256(request.original_prompt)`, the same computation as `gemini_count_route.original_prompt_digest`, `api.py:119` and `audit_service.py`; the coordinator passes it. `test_vlm_gaps_1a_coordinator.py` uses a manifest-checking reader: the job digest is admitted and the verifier call-text hash is refused before any call (reproduced; mutant m1 reverts the line and both tests fail) |
| B-F2 top-level SDK import | Yes | The only top-level `gemini_visual_transport` import in the new modules moved inside the `except` that needs it. My probe with every `google.*` import refused imported every non-`gemini_*` module of `image_correction`; the only failures are the modules that reach `requirement_runtime` (SDK import there before attempt 1, outside the invariant, as the new `test_vlm_gaps_1a_imports.py` says). The delta added no SDK-dependent module. The new suite also proves its probe detects an SDK-needing module |
| B-F3 five red tests | Yes | The pin files I ran (`test_object_fit_config`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`, `test_count_routes`) 445 passed; `test_call_limit_null`, `test_edit_arm_verifier`, `test_json_depth`, `test_config_key_effect` are in the 1696-pass batch. Pins moved only by the two new `null` limit leaves, which the tests exclude and pin per stack (`test_the_gemini_stage_limits_of_every_shipped_stack_are_explicitly_unlimited`); the inventory and allowlist entries are present |
| B-F4 / A-F7 coverage | Yes | New `test_vlm_gaps_1a_count_identity.py` (kind allowlist, `reader_admits` Hypothesis property, route identity, cancel) and the coordinator suite; both ran green. Source-counter reply parse is now `loads_bounded` with its inventory row, and a cancelled private `asyncio.run` is a failed record |
| A-F1 raw call ids | Yes | Lineage stores `sha256(call_id)`; test compares with the ledger `booked_call_ids`. Mutant m3 (raw ids) is killed by `test_a_verified_gemini_rewrite_is_accepted_with_gemini_lineage` |
| A-F2 judge image minimum | Yes | `validate_judge_provider` refuses `send_images` off or `max_images_per_call < JUDGE_CALL_MIN_IMAGES (2)`; tests in `test_vlm_gaps_1a_judge_config.py` pass |
| A-F3 judge admits `generate` | Yes | `GEMINI_VLM_STAGE_MODE_SETS["reference_judge"] == {edit}`; ledger-mode and adapter tests pass |
| A-F4 unused receipt helpers | Yes | `parse_judge_receipt` removed (no caller); `configured_judge_identity` is now enforced in `gemini_reference_judge_from_settings` (a mismatch raises) |
| A-F5 `role_cap=None` | Yes | Two new required `CallLimit` leaves (`vlm.enhancement.gemini_max_calls_per_job`, `correction.references.judge_max_calls_per_job`), explicit `null` in every committed profile (decision 457), passed as `role_cap`, validated against the planned call count, in `CALL_LIMIT_KEYS`; override and missing-key refusal tests pass |
| A-F6 one-way receipt check | Yes | `finish` now requires `named <= booked` and `booked <= named`. Mutant m2 (second direction off) is killed by `test_a_ledger_row_without_a_receipt_entry_is_refused_at_finish` |
| Capture guard | Yes | `runs` root itself and anything not strictly inside it is refused, lexically and after links |

**Tests (once, same bytes, through `test_slot.py`, `-n 2`, private basetemp):** batch 1 = `test_vlm_gaps_1a_*`, `test_config_key_effect`, `test_json_depth`, `test_call_limit_null`, `test_edit_arm_verifier` and the six other test files the diff touches: **1696 passed**. Batch 2 = the digest-pin suites: **445 passed**. Not run (reason): the rest of the 68-file importer sweep and the configs sweep (the author's `big2` run covers them; I ran no wider than the delta).

**Mutants (3, scratch full-root copy, focused tests):** m1 coordinator hash back to the verifier hash: killed (2 tests). m2 `finish` ledger-to-receipt direction off: killed. m3 raw call ids in the lineage: killed (the first m3 run died on `tracked_configs` returning 0 files in a scratch copy without a Git index, an environment artefact; the rerun with that one test deselected killed it on the lineage test).

**Residual (cancel before reservation):** accepted, nonblocking. Path: the cancel hits `provider.complete` before the ledger reserves, `_send` records a `failed` entry, no row exists, and `finish` refuses (`named <= booked` fails). It can only refuse, never attest or under-count; the job is being cancelled anyway, and the receipt over-reports rather than hides a call. A later change could skip the entry when no row was reserved, but that is not needed now.

**New observations (P3, no action required):** none that affect a verdict.

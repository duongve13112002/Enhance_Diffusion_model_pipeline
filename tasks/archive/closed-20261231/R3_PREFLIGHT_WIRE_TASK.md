> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREFLIGHT-WIRE: Step 0 (plan only; no code changed, no network, no paid call)

Requirement R-261. Decisions 336, 439, 440, 442 (interim A), 433, 384, 315, 130. Risk: high (the gate decides before a paid run). Worktree `.tmp/worktrees/r3-preflight-wire`, branch `r3-preflight-wire-20261022` from `9fbad358`. Not committed.

## 1. Gaps reproduced (probe `.tmp/r3-preflight-wire/probe/test_probe_gaps.py`, 11 passed = each wrong behaviour observed on `scripts/r3_e2e/preflight_check.py` at `9fbad358`)

| # | Gap | Observed | Fix (file:line) |
|---|---|---|---|
| P1 | Real local block (`VerifierJobRecord("qwen","qwen35-2b","local").as_record()`, `arm_id`/`window_decision` null) | `FAIL field_invalid {field: arm_id}` | `preflight_check.py:602-603`: strings required on `primary_cloud`, `None` required on `local` (a non-null window on `local` is a contradiction, P11) |
| P2 | `ledger_calls` unused | `calls_ok 2, ledger_calls 0` and `None` both PASS | `:656-665`: cloud needs int `ledger_calls`; `None` -> `ledger_unreadable`; `calls_ok <= ledger_calls`, and `ledger_calls <= calls_dispatched` is NOT required (the ledger is the billed truth) |
| P3 | `refusal` unused | refused job fails as `dispatched_below_candidates`; detail has no `refusal` | `:599-665`: validate `refusal` (str or absent) and put it in `detail` and first in the reason (`verifier_refused`) |
| P4 | Window not bound | `arm_id "other-arm"`, `window_decision "999"` PASS | `ProfileView` (`:210`) gains `arm_id`, `authorizing_decision`, manifest; `load_profile` (`:872`) reads `claude.escalation.primary_vlm_arm`; compare on `primary_cloud` -> `window_mismatch` |
| P5 | Profile hash not bound on the job-record path | block passes with a profile whose sha is another | job record has no run-profile sha; bind via `environment.json config_file_sha256` always (arm files already searched at `:605-611`), move the check out of the arm-file branch; a missing `environment.json` -> `verifier_identity_unrecorded` |
| P6 | `retrieval.bundle_ttl` not cited | `references_missing` detail has no `bundle_ttl` | `:526-528`: when a `dropped_bundle_ttl_insufficient` drop exists, add `bundle_ttl` to the detail after a type check (two ISO strings, expires < horizon); invalid -> `field_invalid`; absent with such a drop -> detail note `bundle_ttl: unrecorded` (no new code) |
| P7 | `calls_ok > calls_dispatched` PASS | passes | `:599-601`: `field_inconsistent` |
| P10 | `qwen` provider with `route: primary_cloud` PASS | passes | `:597`: route must match the provider class (`claude-api` <-> `primary_cloud`), else `field_inconsistent` |
| P11 | local block with a window (`arm_id x`, `999`) PASS | passes | same as P1 |
| M | Manifest membership never checked | any job runs the gate | with the arm declared in the profile, `("generate", record.original_prompt_sha256)` must be in `load_arm_job_manifest(paths, arm)` (`claude_arm_manifest.py:111`, `admits`) -> `job_not_registered` |

Gemini review of T3 (`verifier-select-gemini-review.md`): it has Findings 1-5, not G1-G6. The only one for the gate is Finding 3 (record keys); it is fixed in T3 (`as_record` has the seven keys, `generation_verifier_route.py:107-128`). Findings 1, 2, 4, 5 are T3/doc items, outside the gate. The IDs "G1-G6" I could not find in that file: I used its five findings.

## 2. Bug-class sweep (record fields written by T3, bundle TTL, W1, W2 that the gate should prove)

| Writer | Field | Proven today | Add |
|---|---|---|---|
| T3 | `provider_id/model_id` | yes (vs profile) | - |
| T3 | `route`, `calls_*`, `arm_id`, `window_decision` | shape only | P1, P4, P7, P10, P11 |
| T3 | `ledger_calls`, `refusal` | no | P2, P3 |
| T3 | `record.verifier` absent on a Claude verifier | `verifier_calls_unattributed` | keep |
| TTL | `retrieval.bundle_ttl`, `cap_reasons` (`bundle_ttl_insufficient`) | no | P6 (cite + validate); `cap_reasons` is a list of known tokens, not proven today: out of scope, listed |
| W1 | concept-pool service (no `job.json` field) | n/a | `pool_sha256` is proven through the W2 block |
| W2 | whole `record["concept_selection"]` | no | `route_a` check (section 4) |
| W2 | `retrieval.route_a` refusal | via keyword `binding_refused` | in `route_a` check |
| 412 arm | merged-VLM Haiku call (arm role `merged_vlm_primary`) count vs ledger | no (`terminal.claude_job_escalation` is not read) | listed, not added (no new record field; PM to decide) |

## 3. Evidence manifests

Searched `tasks/reports`, `configs`, `tests/fixtures`, `src`, `tools`, `tests`: **no manifest closure holds `preflight_check.py` or `tool_config.py`** (hits are only `configs/evaluation/r3-preflight.example.yaml`, its tests `test_r3_e2e_preflight.py` and `test_vlm_diagnostic_config.py`, and sweep reports). `tool_config.py` is shared with `test_e2e_label_tooling.py`, `test_r3_e2e_a2.py`, `test_r3_e2e_a3.py`: I will not edit it. What the gate imports (`config.py`, `generation_references.py`, `knowledge_*`, `references.py`) sit in the four hashed sets (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) and the embedding smoke only through `config.py`; the wire edits none of them (read-only use), so no requalification is added by it. The 439 job manifest (`configs/evaluation/haiku-arm-jobs-439-20261021.json`, sha pinned in the overlay) is read, not changed.

## 4. `route_a` check (W3), bound to the W2 draft (`r3-route-a-w2`, uncommitted)

Source of truth for the block: `ConceptSelectionJobRecord.as_record()` / `KeywordSelectionRecord.as_record()` (`generation_concept_selection.py:190-267`), outcomes `OUTCOMES` (`:103`), profile `GenerationConceptSelectionSettings` (`config.py:7908`, overlay `generation_pipeline.retrieval.concept_selection`). The check **imports** `OUTCOMES`, `EVIDENCE_CLASS`, `ROUTE_PRIMARY_CLOUD` and derives the key sets from the dataclass, and its tests build the block from the real `as_record()`; so a W2 schema change breaks the gate's tests, not its verdicts (the P1 lesson: unit tests that hand-write the block hid the null `arm_id`).

Rules (a pass needs each to be positively proven):
1. Profile off -> block absent (present = `route_a_unexpected`); profile on -> block present (`route_a_block_missing`), exact W2 key set.
2. `label`, `provider_id`, `model_id`, `arm_role`, `prompt_id`, `prompt_sha256`, `pick_relations`, `max_calls_per_job` equal the profile; `arm_id`/`window_decision` equal `primary_vlm_arm` (`window_mismatch`); `route == primary_cloud`, `qwen_2b_evidence is False`.
3. Counts: ints; `calls_ok <= calls_dispatched <= max_calls_per_job`; `calls_dispatched == Σ keyword.calls`; `ledger_calls` int and `>= Σ keyword.calls` is not enough: require `ledger_calls == calls_dispatched` unless a keyword outcome in `{claude_error, claude_timeout, ledger_refused}` (W2 docstring: dispatched may include a call the ledger may not have admitted) -> `calls_undercounted`.
4. Per keyword: `outcome in OUTCOMES` (`outcome_unknown`); `picked` -> `pick` is a `candidates[].concept_id` (`pick_outside_pool`), the unique relation in `pick_relations`, `pool_sha256`/`reply_sha256` hashes, `calls >= 1`; other outcomes -> `pick is None`.
5. Assets: every sent asset governed by the pick is in the pick's `asset_ids` (`asset_outside_pick`), see Q1.
6. Corrupted variants to FAIL (tests): pick not in pool; wrong `arm_id`; block missing with profile on; undercounted calls; asset outside the pick; unknown outcome. The good block PASSes.

## 5. Questions (ranked)

1. **W2 schema lacks the pick's assets.** The keyword row has `candidates[{wire_id,concept_id,name,score}]`, `bound_records` (record ids) and `reference_outcomes` (record id -> allocation outcome); `trim.sent` is a flat asset list. No asset id of the pick or of a bound record is in `job.json`, so rule 5 is unprovable. Proposal: W2 adds `asset_ids` to the picked candidate and `bound_assets` (record id -> asset id) to the keyword row, before it lands (a two-field change in `KeywordSelectionRecord`/`record_binding`). Otherwise the variant "asset outside the pick" cannot be built.
2. **Order.** Proposal: phase 1 now on this base (P1-P11, M, TTL; no W2 dependency); phase 2 (`route_a`) after W2 is merged or its schema frozen, in the same branch, importing the W2 constants. Alternative: wait and do one pass.
3. **Policy.** (a) Keyword outcomes other than `picked`, `picked_none`, `pick_ambiguous`, `pool_empty` FAIL the run (`route_a_keyword_failed`); (b) the manifest check applies to generation jobs only (the edit jobs' original-prompt field is not identified, edit jobs are not run under this window) and is `not_applicable` for edits with the reason named.

## 6. Plan and checkable finish line

Steps (two task-file lines each): (1) red tests for P1-P11, M, TTL from real `as_record()` outputs; (2) `ProfileView` + `load_profile` (arm, manifest, route-A profile); (3) verifier fixes; (4) TTL citation; (5) example YAML comments (T3 local block, 439 window); (6) phase 2 `route_a` check and its 7 tests; (7) self-review, audit, mutants, scratch cleanup.

Finish line: every gap above red -> green; local block with null `arm_id` PASSes and cloud block with window `999` FAILs `window_mismatch`; the 6 corrupted `route_a` variants FAIL and the good one PASSes; Hypothesis property for the block validator (any extra/missing key or non-string `arm_id` on cloud FAILs); `ruff format --check`, `ruff check`, `mypy` clean on the changed files (output quoted); 5-8 mutants (window compare, `None` rule, `ledger_calls` compare, manifest membership, TTL type check, pick-in-pool, asset-in-pick, undercount) killed or listed; focused tests only through `test_slot.py`.

## 7. Configuration impact

Gate settings stay in `PreflightConfig` (no new key needed: window/manifest/route-A values come from the loaded profile, not from source). Retained literals to classify: record key names (protocol-bound), `primary_cloud`/`local` (protocol-bound), `claude-api` (existing, protocol-bound), the allowed `None`-ness rule (protocol-bound). Audit rows per value are filled at handoff: profile arm values (override test: other arm id FAILs; refusal test: profile without arm and a cloud block FAILs `window_mismatch`).

## 8. PM answers (2026-10-22) and phase 1 result

Answers: Q1 yes (W2 adds `asset_ids` on the picked candidate and `bound_assets` on the keyword row; phase 2 binds to those two fields); Q2 two phases (phase 2 starts when the PM says W2 is frozen); Q3 yes (outcomes other than `picked`, `picked_none`, `pick_ambiguous`, `pool_empty` FAIL). **Edit jobs are not run under this window:** the manifest check maps only generation jobs (`ARM_MODES`); an edit job under a declared arm fails `manifest_mode_unsupported` unless the preflight config lists `arm_window` in `edit_not_applicable_checks` (the shipped example does).

### Phase 1 changes (no `src`, no `tool_config.py`)

| File | Change |
|---|---|
| `scripts/r3_e2e/preflight_check.py` | `ArmView` + `ProfileView.arm`; `arm_view()` (reads `claude.escalation.primary_vlm_arm` and its pinned manifest through `load_arm_job_manifest`; an unreadable or mismatching manifest is `ToolError arm_manifest_unreadable`, exit 2); `_checked_block` (P1, P7, P10, P11, refusal type, cloud window strings); `_bind_run_profile` on both identity paths (P5); `_check_cloud_block` (`verifier_refused` P3, `window_mismatch` P4, `ledger_unreadable` / `ledger_calls_mismatch` P2); `_bundle_ttl_detail` (P6); new check `arm_window` in `CHECKS` (manifest membership, `job_not_registered`, `manifest_mode_unsupported`) |
| `configs/evaluation/r3-preflight.example.yaml` | comments for the local block and the 439 window; `arm_window` in `edit_not_applicable_checks` |
| `tests/unit/test_r3_e2e_preflight.py` | `verifier_block` builds the block from the real `VerifierJobRecord.as_record()`; `make_tree(environment=)`; existing tests moved to the real shapes; 36 more test cases (173 collected, was 137) |

Decisions inside the approval: a cloud block with a refusal always FAILs; the ledger rule is `ledger_calls >= calls_ok` only (the ledger may also book a repair); a local block must have both window keys null; the cloud route is exactly the `claude-api` provider; a TTL block without the drop, a malformed block, a naive timestamp or an expiry after the horizon fail closed (`bundle_lapse`: lapse when `expires_at <= horizon`); a TTL drop without the block is recorded as `bundle_ttl: {status: unrecorded}` and is no new failure.

### Checks (this tree, uncommitted)

- Red evidence: the Step 0 probe (11 tests asserting the wrong behaviour at `9fbad358`) passed there. It now describes the old behaviour and would fail on the fixed code: stale, kept only as the cited report `.tmp/r3-preflight-wire/probe/test_probe_gaps.py` (not a test).
- `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`; `flake8`: no output; `mypy --explicit-package-bases` on the script and the test file (MYPYPATH and PYTHONPATH = worktree `src` and root): `Success: no issues found in 2 source files` (CI mypy covers `src` only).
- `test_r3_e2e_preflight.py` + `test_vlm_diagnostic_config.py` + `test_e2e_label_tooling.py`: `336 passed` (`-n 2`, through `test_slot.py`). Hypothesis `explore` profile on the oracle test: `1 passed`.
- Hypothesis: `test_a_verifier_block_passes_exactly_when_an_independent_oracle_proves_it` (400 examples, both directions) over route, provider, counts, window, ledger and refusal values.
- Mutants (`.tmp/r3-preflight-wire/mutate.py`, scratch copy, focused file, baseline M0 `173 passed`): 10 of 10 killed by a real test failure (M1 window compare, M2 local null rule, M3 ledger floor, M4 manifest mode, M5 TTL order, M6 refusal, M7 route/provider, M8 job-record profile hash, M9 ok > dispatched, M10 ledger None). A first run with an incomplete scratch (missing `tests/support`) reported errors as kills; it was discarded and rerun with a baseline.
- `not_run`: full suite and repo-wide sweeps (worktree rule; the Ubuntu CI is canonical); `main()` against a real profile with a declared arm (the ignored local profile is PM-owned; `arm_view` is tested with the real 439 manifest and a real `ClaudePrimaryVlmArm`).

### Configuration audit (phase 1)

| Value | Config / source | Validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| arm id, authorizing decision, manifest | profile `claude.escalation.primary_vlm_arm` (read, not copied) | `ClaudePrimaryVlmArm` + manifest digest pin | the 439 overlay | `test_a_cloud_block_outside_the_profiles_window_fails`, `test_arm_view_reads_the_pinned_439_manifest` | wrong digest or missing file -> `arm_manifest_unreadable`; no arm -> `window_mismatch` | configurable (profile) |
| edit jobs and the manifest | `edit_not_applicable_checks` (`arm_window`) | `Literal` of three checks | `r3-preflight.example.yaml` | `test_edit_jobs_fail_the_manifest_check_unless_configured_not_applicable` | same test (default fails closed) | configurable |
| `ARM_MODES` (`generation` -> `generate`) | source | - | - | `test_a_mode_registered_for_the_digest_only_admits_that_mode` | - | protocol-bound (`claude_arm_manifest.ARM_JOB_MODES`) |
| `TTL_OUTCOME`, `TTL_KEYS` | source | - | - | TTL tests | malformed block tests | protocol-bound (`generation_pipeline.py:3588`) |
| `CLAUDE_VERIFIER` as the cloud route | source (existing) | - | - | - | `test_a_cloud_provider_claiming_the_local_route_cannot_pass` | protocol-bound |
| ledger / refusal / window key names | source | `_checked_block` | the T3 block in the YAML comment | oracle property | broken-block cases | protocol-bound (`VerifierJobRecord.as_record`) |

No retained literal is a `defect`.

Phase 1 was committed by the PM as `0b973036`; W2 `e604ffbf` was merged onto it as `3f4c4a06` (clean). Phase 2 is section 9.

## 9. Phase 2: the `route_a` check (on `3f4c4a06`, uncommitted)

### Changes (no `src`, no `tool_config.py`)

| File | Change |
|---|---|
| `scripts/r3_e2e/preflight_check.py` | `CHECKS` gets `route_a`; `RouteAProfile` + `ProfileView.route_a` + `route_a_profile(resolved)` (reads `generation_pipeline.retrieval.concept_selection`, `None` when the pipeline or the stage is absent); `_NotApplicableError` (the check reports `status: not_applicable` with a reason); `check_route_a` and its helpers; `PreflightConfig.route_a_accepted_outcomes` (distinct, each a code of `OUTCOMES`); module docstring |
| `configs/evaluation/r3-preflight.example.yaml` | new required key `route_a_accepted_outcomes` (the Q3 policy) with comments |
| `tests/unit/test_r3_e2e_preflight_route_a.py` (new, 83 cases) | blocks built from the real `ConceptSelectionJobRecord`/`KeywordSelectionRecord.as_record()` and checked with `parse_record`; profile built from the real `GenerationConceptSelectionSettings` (tracked overlay) |
| `tests/unit/test_r3_e2e_preflight.py` | `CONFIG_TEXT` has the new key; the all-pass test expects `route_a: not_applicable` |

Reason codes (check `route_a`): `route_a_unexpected` (block present with the stage off or on an edit job), `route_a_block_missing`, `route_a_record_invalid` (schema refusal; only location and pydantic error type are listed, never the input), `route_a_stage_failed`, `route_a_refused`, `route_a_profile_mismatch` (fields named), `window_mismatch`, `route_a_keyword_failed` (outcome outside the policy), `calls_over_cap`, `ledger_unreadable`, `calls_undercounted`, `field_inconsistent` (reasons: called row without a reply, empty pool that was called, pick without the picked outcome or the reverse, pick without a pool digest), `pick_relation_mismatch`, `pick_outside_pool`, `outcome_unknown`, `asset_outside_pick`, `bound_asset_not_sent`. The pick-in-pool and unknown-outcome scans read the raw rows first, so they get their own codes instead of the schema's generic refusal.

The six PM variants, each end to end through `evaluate` with the whole run FAILing on exactly that one finding: pick not in pool -> `pick_outside_pool`; wrong `arm_id` -> `window_mismatch`; block missing, stage on -> `route_a_block_missing`; `calls_dispatched` below the rows and the ledger -> `calls_undercounted`; a bound asset outside the pick (and inside the sent bundle) -> `asset_outside_pick`; unknown outcome -> `outcome_unknown`. The good block PASSes (whole verdict PASS).

Decisions inside the approval (reasoned, not asked):
- Q3 policy is a profile value, `route_a_accepted_outcomes` (decision 315: no source constant for a user-decided policy); the shipped example holds `picked`, `picked_none`, `pick_ambiguous`, `pool_empty`.
- Route A is a generation retrieval stage: an edit job is `not_applicable` (and a block on it is `route_a_unexpected`) without a config entry; `edit_not_applicable_checks` keeps its three values.
- Calls (relaxed after the W2 review, PM message): `calls_dispatched` must be at least the rows' sum and the ledger's count, and at most the cap. Only an undercount (`calls_dispatched < max(rows, ledger_calls)`) is a defect; an over-count is legitimate by design (a duplicate call id the ledger refused, a deadline that passed before the reservation), so `calls_overcounted` was removed with its `ledger_refused` special case.
- W2 fix round (to be re-merged): it adds the closed outcomes `resumed_job` and `stage_overrun`. They are not in `route_a_accepted_outcomes`, so under the Q3 policy they FAIL the run as `route_a_keyword_failed`; this is intended. The tests do not name them yet (they are not in `OUTCOMES` on this tree); the all-outcomes test iterates `OUTCOMES`, so the re-merge covers them without an edit.
- The relation check (`pick_relation_mismatch`) applies only when a row records `relations`, derives the expected outcome from `pick_relations`, and never trusts the recorded outcome alone.
- `bound_assets` must also be in `retrieval.reference_trim.sent` (`bound_asset_not_sent`), after the pick check.

### Checks (this tree)

- `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`; `flake8`: no output; `mypy --explicit-package-bases --follow-imports=silent` (MYPYPATH and PYTHONPATH = worktree `src` and root) on the script and both test files: `Success: no issues found in 3 source files`.
- `test_r3_e2e_preflight_route_a.py` + `test_r3_e2e_preflight.py` + `test_vlm_diagnostic_config.py` (`-n 2`, through `test_slot.py`): `325 passed` (after the PM's relaxation of the call count). Hypothesis `explore` profile on the new file: `79 passed` before it (not rerun) (the oracle sets its own `max_examples=600`).
- Hypothesis: `test_route_a_passes_exactly_when_an_independent_oracle_proves_the_block` (600 examples, both directions) over outcome, pick, asset carrier, relations, calls, reply digest, bound assets, dispatched, ledger, `arm_id`, refusal, policy and sent set; `test_the_oracle_knows_a_passing_and_a_failing_case` guards the oracle itself.
- Mutants (`.tmp/r3-preflight-wire/mutate2.py`, scratch copy of `scripts`, `tests`, `configs`; both test files; baseline P0 `252 passed`): 13 of 13 killed by a real test failure, then re-run after the relaxation with P11 (overcount) replaced by P14 (ledger dropped from the undercount), P15 (`<` to `<=`) and P16 (`<` to `!=`, an over-count read as a defect), all killed; P16 first survived (no test had dispatched above both rows and ledger) and died after the case `calls_dispatched=3, ledger_calls=2` was added; baseline P0 is now `255 passed`: P1 policy ignored, P2 `assets_outside_pick` dropped, P3 undercount `max`->`min`, P4 stage `window_key` not compared (survived the first run, killed after `test_a_wrong_window_decision_and_a_profile_window_that_differs_both_fail` gained the `window_key` case), P5 absent block passes, P6 pick-in-pool scan dropped, P7 edit job runs the check, P8 unreadable ledger passes (a first pattern matched two sites and was refused; rerun with the site's context), P9 `stage_outcome` ignored, P10 bound asset need not be sent, P11 overcount ignored, P12 pick without the picked outcome, P13 refusal ignored.
- `not_run`: full suite and repo-wide sweeps (worktree rule; Ubuntu CI is canonical); `main()` against a real profile with route A on (the ignored local profile is PM-owned; `route_a_profile` is tested against the real overlay settings, `evaluate` against real `as_record()` blocks); any live run.

### Configuration audit (phase 2)

| Value | Config / source | Validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| accepted keyword outcomes | `route_a_accepted_outcomes` in `PreflightConfig` | distinct, each in `OUTCOMES` | `r3-preflight.example.yaml` | `test_the_accepted_outcomes_are_a_profile_value_and_a_policy_override_changes_the_verdict` (widened and narrowed) | `test_the_accepted_outcomes_config_is_required_and_validated` (missing, duplicate, unknown, wrong type) | configurable |
| route-A profile (label, provider, model, role, window, prompt id and digest, pick relations, call cap) | loaded profile `retrieval.concept_selection` (read, not copied) | `GenerationConceptSelectionSettings` | `configs/overlays/route-a-generation.example.yaml` | `test_the_block_must_equal_the_profile_it_ran_under` (each field), `test_a_pick_relation_decides_the_outcome_whatever_the_other_labels_are` | stage off -> `route_a_unexpected` / `not_applicable`; profile without arm -> `window_mismatch` | configurable (profile) |
| arm and window | profile `claude.escalation.primary_vlm_arm` | existing | the 439 overlay | `test_a_wrong_window_decision_and_a_profile_window_that_differs_both_fail` | same test | configurable (profile) |
| `CONCEPT_SELECTION_KEY` (`concept_selection`) | source | - | - | all route-A tests | `route_a_block_missing` | protocol-bound (`generation_pipeline.py` record key) |
| `CALLED_OUTCOMES` (`picked`, `picked_none`, `pick_ambiguous`) | source | - | - | row tests | `field_inconsistent` cases | protocol-bound (W2 outcome vocabulary: these are the outcomes of a call that returned a parsed reply) |
| `LEDGER_REFUSED`, `POOL_EMPTY`, `PICKED` rules | source (imported from the W2 schema) | - | - | `test_a_dispatched_call_without_a_ledger_row_is_legitimate` | row cases | protocol-bound |
| detail list cap (8 schema problems) | source | - | - | `test_the_invalid_record_finding_lists_locations_and_codes_only` | - | safety-bound (bounded verdict size) |

No retained literal is a `defect`.

### Handoff labels

- **Current status:** phase 2 done, uncommitted on top of `3f4c4a06`; phase 1 is `0b973036`.
- **Done:** sections 8 and 9.
- **Next (PM):** review the delta (4 files, one new, plus this task file); commit; add `route_a_accepted_outcomes` to any local copy of the preflight config (the field is required; the shipped example has it); re-merge the W2 fix round and send the short re-run; `expected_concepts` per window as before.
- **Do not repeat:** the Step 0 probes, the mutant runs, the phase 1 audit.

## 10. Fix round 1 (PM, after the Sonnet and Gemini reviews; done, uncommitted on `8df13fb3`)

Findings and fixes (code in `preflight_check.py`):
- S-F1 contract identity: `_route_a_profile_differences` also compares `parser_version` (`PARSER_VERSION` from `concept_selection_prompts`) and `pool_contract` (`CONCEPT_POOL_CONTRACT_VERSION` from `concept_pool_contracts`), imported, never copied -> `route_a_profile_mismatch`. Sweep of identity fields: every `ConceptSelectionRecord` field is now bound or typed by the schema (`evidence_class`, `qwen_2b_evidence`, `route` are `Literal`; `label`..`max_calls_per_job` and the two new ones are compared; `arm_id`/`window_decision` against the arm). Verifier block: all nine keys were already read in phase 1 and are in its oracle. Unbound by design (residual): per-row `query`, `restoration`, `bound_records`, `reference_outcomes`, `keyword_id` text (the gate has no second source for the job's keywords); duplicate `keyword_id`/`requirement_id` rows now FAIL `field_inconsistent`.
- S-F2/G-F2 relations proof: `_check_route_a_relations`. Relations-kind profile (non-empty `pick_relations`): every label in `RELATIONS` (imported), keys inside the pool, and on a called row `set(relations) == pool`, outcome derived from the labels in the pick set (picked: exactly one and it is the pick; ambiguous: two or more; none: zero). Picks-kind (empty `pick_relations`): relations must be `{}`. Else `pick_relation_mismatch` (reasons `relations_incomplete`, `relation_label_unknown`, `relations_on_a_picks_prompt`, `relation_outside_pool`).
- G-F1/S-F3 crash: raw scan accepts only a list of mappings and string concept ids; `reference_trim.sent` items must be strings (`field_invalid`); `evaluate` turns a `TypeError`/`ValueError` of a check runner into FAIL `record_unreadable` (detail: error class name only); a `ToolError` still ends the run with exit 2. Module docstring says so.
- S-F4: `calls_ok >= called rows` and `calls_ok <= ledger_calls` (`field_inconsistent`: `calls_ok_below_replies`, `calls_ok_above_ledger`).
- S-F5 (PM decision pending user review): required `route_a_min_bound_keywords` (StrictInt >= 0; example 1, tests' `CONFIG_TEXT` 0); fewer bound keywords -> `route_a_vacuous`; each row's `detail` is in the verdict.
- G-F3: `verifier_identity_unrecorded` names the file that is actually missing (arm file, then environment file).
- S-F7: stays a listed residual (`terminal.json` job-level escalation count is not used); not added.
- Test side: labels `different` -> `unrelated` (the prompt's closed `RELATIONS`); call-count cases updated; oracle rewritten (knobs: relations incl. unknown/missing label, `calls_ok`, parser and contract, reply digest, min-bound, picks-kind; mostly-good base so passes are reached).

Tests added for each finding (all in `test_r3_e2e_preflight_route_a.py`): parser/contract, relations (10 shapes), picks-kind both ways, reply digest forms (S-F6 mutant A), ambiguous with one label (S-F6 mutant C, in the relations cases), duplicate rows, 7 malformed raw shapes, non-string `sent`, structured FAIL for `TypeError`/`ValueError` and `ToolError` still raised, named missing file, vacuous floor (override, 0/1/2, `detail` surfaced), floor config refusal, call-count cases for `calls_ok`.

### Checks (this tree, uncommitted)

- `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`; `flake8`: no output; `mypy --explicit-package-bases --follow-imports=silent` on the script and both test files: `Success: no issues found in 3 source files`.
- Focused tests (`test_r3_e2e_preflight_route_a.py` + `test_r3_e2e_preflight.py` + `test_vlm_diagnostic_config.py`, `-n 2`, `test_slot.py`): `357 passed`; the same with `--hypothesis-profile=explore` once: `357 passed`.
- Hypothesis oracle (600 examples, both directions) now moves up to four knobs off a good case (so passes are reached) or draws all knobs: relations with unknown or missing labels, picks-kind profile, `calls_ok`, parser and contract, reply digest `x`, min-bound floor, outcome, pick, assets, calls, ledger, window, refusal, policy, sent set. `test_the_oracle_knows_a_passing_and_a_failing_case` checks 13 single-knob breaks and the picks-kind pass.
- Mutants on the changed lines (`.tmp/r3-preflight-wire/mutate3.py`, baseline Q0 `287 passed`): 11 of 11 killed: Q1 pool contract unbound, Q2 relations completeness, Q3 ambiguous `>= 1`, Q4 `calls_ok` above ledger, Q5 `calls_ok` below replies, Q6 vacuous floor, Q7 `TypeError`/`ValueError` not caught, Q8 reply digest only non-None, Q9 label vocabulary, Q10 picks-kind rule, Q11 wrong file named.
- `not_run`: full suite (worktree rule); `main()` against a real profile with route A on; live run.

### Configuration audit (fix round 1)

| Value | Config / source | Validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| bound-keyword floor | `route_a_min_bound_keywords` in `PreflightConfig` (PM decision pending user review) | `StrictInt >= 0` | `r3-preflight.example.yaml` (1) | `test_a_pass_that_bound_too_few_keywords_is_vacuous_and_the_floor_is_a_profile_value` | `test_the_bound_floor_config_is_required_and_validated` (missing, -1, float, string, bool, null) | configurable |
| parser version, pool contract | imported writer constants | exact match | - | `test_the_block_must_come_from_this_builds_parser_and_pool_contract` | same | artifact-bound (the build) |
| relation vocabulary | imported `RELATIONS` | membership | - | relation cases | `relation_label_unknown` | protocol-bound |
| pick set | profile `pick_relations` (read) | existing | overlay | relation and picks-kind tests | `pick_relation_mismatch` | configurable (profile) |
| `calls_ok` bounds, duplicate rows | derived from the record | - | - | call-count cases, duplicate test | `field_inconsistent` | protocol-bound |

No retained literal is a `defect`. Residual (listed, not added): S-F7 terminal escalation count; per-row `query`, `restoration`, `bound_records`, `reference_outcomes` unbound.

### Handoff labels (fix round 1)

- **Current status:** fix round 1 done, uncommitted on `8df13fb3`.
- **Done:** sections 9 and 10.
- **Next (PM):** review the delta; commit; add `route_a_min_bound_keywords` to any local preflight config (required); decide S-F5 with the user; merge the W2 fix and ask for the short re-run (`resumed_job`, `stage_overrun` are new closed outcomes that FAIL under the Q3 policy).
- **Do not repeat:** the mutant runs, the oracle design.

### Re-run after the W2 fix merge (`07c027cf`, uncommitted edits)

Focused preflight suites plus the W2 route-A schema, prompts, stage, binding, config, ledger, pipeline, retrieval and runtime suites: `717 passed` (`-n 2`). Two real breakages from the merge, both fixed in the gate's own files: the W2 stage-failure block now carries `evidence_class`, `arm_role` and `window_decision` (my test fixture lacked them; the gate itself only reads `stage_outcome`), and W2's config sweep forbids the literal `concept_selection` in any other committed YAML (my example-config comment had it; reworded). Confirmed: `resumed_job` and `stage_overrun` are in `OUTCOMES`, so the all-outcomes test (22 cases now) FAILs them as `route_a_keyword_failed`; the overlay label `experimental_claude_route_a` passes the good block; every W2 name the gate imports still resolves.

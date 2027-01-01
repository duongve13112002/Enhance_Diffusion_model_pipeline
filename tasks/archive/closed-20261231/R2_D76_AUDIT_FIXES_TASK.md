> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R2 decision-76/78 WP, attempt 1.
- **Responsible role:** Runtime implementer and CPU QA.
- **Task difficulty and assigned model:** Hard runtime work, Codex GPT-6 Sol in the main checkout.
- **Reasoning effort and reason:** High; the planner, region selection, verification, and evidence scopes interact.
- **Preloaded skills:** None.
- **Objective:** Repair Astra A01, A03, A08 and the A12 snapshot before WP8.
- **Current status:** IMPLEMENTING; no runtime changes at brief creation.
- **What was already done:** HEAD `f017e1f`; N042 and N044 inspected; V09 remains active; old editor evidence is bound to source hashes.
- **Scope and affected files:** Planner ledger/gate/configuration, observation audit/support/verification, tests, tracked planner profiles, prompt and context documentation, plan and implementation notes.
- **Expected output:** Explicit trusted-coverage verdict, safe instance selection, negative verification wording/mapping, current snapshot, tests and evidence handoff.
- **Acceptance criteria:** User examples and mutation proofs; required override and failure tests; full CPU suite and changed-file Ruff/format/mypy; complete stale-evidence list.
- **Constraints and security cautions:** No `.secrets/`, installs, network, GPU, cloud, commit, push, stash, STATUS edit or evidence rebinding. Use `.venv` and project-local TMP/TEMP before Python commands.
- **What must not be repeated:** WP13 held-out fixture or `runs/wp13/` must stay unopened. Do not treat compound planner items as semantic proof or evidence hashes as current after these edits.

### Configuration impact

The only changed operational values are `requirement_planner.min_blocking_uncovered_run_units` and `requirement_planner.max_uncovered_unit_fraction`. Their source of truth is `RequirementPlannerSettings` in `src/image_correction/config.py`; both must be required, validated, and present in every tracked profile with a planner section, including `configs/dev.yaml`, `configs/linux-h200.yaml`, and examples. The working values are 2 and 0.34, pending saved-ledger measurement. `tests/config_factories.py` and planner test doubles must expose them. A01 carries these values from configuration into ledger coverage; structural ledger status remains unchanged. A03 and A08 add no model, provider, path, device, resource, concurrency, inference, timeout, or lifecycle setting because they change authorization safety semantics and verification protocol wording only. No editor or VLM model identity changes.

### Saved-ledger threshold measurement

Policy: a contiguous uncovered run of at least 2 units or uncovered fraction above 0.34 requires review. Units use `prompt_segments.excerpt_units`. WP13 rows are the saved V09 tuning ledger. WP9 rows use saved parsed diagnostic requirements and `locate_excerpt` aligned to the same five prompt segments; non-visual declarations are not requirements under the automatic-action rule. These are diagnostic replies, not production authorization. WP10 stage summaries expose ledger SHA-256 and requirement count but not exact bound spans, so their uncovered-unit result is `not_measurable` from retained summaries. The WP13 held-out fixture and `runs/wp13/` were not opened.

| Ledger | Total units | Uncovered | Longest run | Fraction | Review? | Reason |
|---|---:|---:|---:|---:|---|---|
| WP13 V09 vi-mug | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP13 V09 json-lake | 9 | 4 | 4 | 0.444 | yes | run >= 2 |
| WP13 V09 zh-mug | 7 | 0 | 0 | 0.000 | no | below both limits |
| WP13 V09 xml-umbrella | 7 | 0 | 0 | 0.000 | no | below both limits |
| WP13 V09 tags-mug | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 canary vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 canary vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only json-lake gemini_diagnostic | 9 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only json-lake qwen_thinking_off | 9 | 2 | 2 | 0.222 | yes | run >= 2 |
| WP9 full-prompt-only json-lake qwen_thinking_on | 9 | 8 | 4 | 0.889 | yes | run >= 2 |
| WP9 full-prompt-only tags-mug gemini_diagnostic | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only tags-mug qwen_thinking_off | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only tags-mug qwen_thinking_on | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only vi-mug gemini_diagnostic | 11 | 4 | 2 | 0.364 | yes | run >= 2 |
| WP9 full-prompt-only vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-prompt-only xml-umbrella gemini_diagnostic | 7 | 5 | 4 | 0.714 | yes | run >= 2 |
| WP9 full-prompt-only xml-umbrella qwen_thinking_off | 7 | 6 | 4 | 0.857 | yes | run >= 2 |
| WP9 full-prompt-only xml-umbrella qwen_thinking_on | 7 | 5 | 4 | 0.714 | yes | run >= 2 |
| WP9 full-prompt-only zh-mug gemini_diagnostic | 7 | 2 | 1 | 0.286 | no | below both limits |
| WP9 full-prompt-only zh-mug qwen_thinking_off | 7 | 3 | 3 | 0.429 | yes | run >= 2 |
| WP9 full-prompt-only zh-mug qwen_thinking_on | 7 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed json-lake gemini_diagnostic | 9 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed json-lake qwen_thinking_off | 9 | 2 | 2 | 0.222 | yes | run >= 2 |
| WP9 full-schema-fixed json-lake qwen_thinking_on | 9 | 8 | 4 | 0.889 | yes | run >= 2 |
| WP9 full-schema-fixed tags-mug gemini_diagnostic | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed tags-mug qwen_thinking_off | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed tags-mug qwen_thinking_on | 10 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed vi-mug gemini_diagnostic | 11 | 1 | 1 | 0.091 | no | below both limits |
| WP9 full-schema-fixed vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 full-schema-fixed xml-umbrella gemini_diagnostic | 7 | 5 | 4 | 0.714 | yes | run >= 2 |
| WP9 full-schema-fixed xml-umbrella qwen_thinking_off | 7 | 6 | 4 | 0.857 | yes | run >= 2 |
| WP9 full-schema-fixed xml-umbrella qwen_thinking_on | 7 | 5 | 4 | 0.714 | yes | run >= 2 |
| WP9 full-schema-fixed zh-mug gemini_diagnostic | 7 | 4 | 1 | 0.571 | yes | fraction > 0.34 |
| WP9 full-schema-fixed zh-mug qwen_thinking_off | 7 | 3 | 3 | 0.429 | yes | run >= 2 |
| WP9 full-schema-fixed zh-mug qwen_thinking_on | 7 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-array-bounds vi-mug gemini_diagnostic | 11 | 3 | 2 | 0.273 | yes | run >= 2 |
| WP9 probe-array-bounds vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-array-bounds vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-bounds-only vi-mug gemini_diagnostic | 11 | 3 | 2 | 0.273 | yes | run >= 2 |
| WP9 probe-bounds-only vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-bounds-only vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-int-enum vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 probe-int-enum vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 schema-probe vi-mug qwen_thinking_off | 11 | 0 | 0 | 0.000 | no | below both limits |
| WP9 schema-probe vi-mug qwen_thinking_on | 11 | 0 | 0 | 0.000 | no | below both limits |

## Completion report

- **Work completed:** A01 coverage verdict and two required profile thresholds; A03 multi-candidate `all` review guard at SAM support assembly; A08 kind-bound negative verification prompt and answer map; A12 current snapshot/history and prompt registry correction. Updated the plan, configuration guide, implementation notes, 18 tracked planner profiles and 54 ignored local evaluation profiles. No `.secrets/` file was read.
- **Result and evidence:** Focused planner/gate/config/support/verification slice: 422 passed. Additional replay and gateway slice: 147 passed. Copied-source mutations under `.tmp/codex-tmp/r2-mutations-3/` killed A01, A03 and A08 independently, and each test import originated from its copied `src`. Final full suite: **4,785 passed, 28 skipped, 1 warning in 419.78 s**. Ruff check and format passed on 31 changed Python files; configured mypy passed on all 145 source files.
- **Important changes and reasons:** `LedgerStatus` retains its structural meaning while `CoverageVerdict` gates automatic action. The coverage calculation uses `prompt_segments.excerpt_units` and exact source spans; there is no language-specific list. The audit wire has no plural authorization, so a multi-candidate `selection: all` is reviewed without merging masks. Negative verification uses explicit absent/present labels and V02; the same-model independence gate was not changed. The 2026-09-28 snapshot is the sole current snapshot; older statements are dated history.
- **Problems, risks and remaining work:** Coverage thresholds are a heuristic pending user review: a short connective-heavy prompt can false-stop, and a small single-unit substantive omission can still pass. A03 explicit plural/count multi-instance automatic authorization remains unavailable until a source-bound selector is added to the audit/review contract. WP13's compound items and absent planner-wire `depends_on` remain unresolved. No GPU or cloud quality result was produced. Requalify stale evidence once after this WP and before WP12-B3/WP8. WP10 summaries lack bound spans, so their uncovered-unit thresholds cannot be measured from retained summaries.

### Commands and gates

- `pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-r2-fifth` on nine focused files: **422 passed**.
- Replay/gateway/ledger focused slice with `--basetemp=.tmp/codex-tmp/pytest-r2-failures-3`: **147 passed, 1 warning**.
- Copied-source mutation script `.tmp/codex-tmp/r2_mutations.py`: **A01 1 failure; A03 1 failure; A08 1 failure and 1 positive control pass**. Each mutant's import path was asserted inside its copied source tree.
- `.tmp/wp12b2/verify_bindings.py` on dev, r1-private, native-mask and C06: **35 bound digests OK, zero mismatches**. `.tmp/wp12b2c/check_composition.py` on those profiles: expected current-code qualification refusals for FLUX/Qwen HTTP and served Images Edit; retained SDXL listener and Qwen capacity-one listener still compose.
- WP10 manifest fields were recomputed using the SHA-256 checks in `scripts/wp10_vlm_live_requalification.py::command_manifest`: six changed implementation digests and one changed ignored profile digest; no evidence file was rebound.
- Full suite: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-r2-full-2`, with project-local `TMP` and `TEMP`: **4,785 passed, 28 skipped, 1 warning in 419.78 s (0:06:59)**. The warning is a Starlette/AnyIO deprecation in the environment; skips are platform/profile limited.
- Changed-file Ruff check: all passed. Ruff format check: **31 files already formatted**. Changed runtime/script mypy: **15 files passed**. Configured repository mypy: **145 source files passed**. A separate direct mypy call including all 31 changed Python files failed with **292 errors in 16 test/support files**; the repository's configured mypy scope is `src/image_correction`. This broader requested check remains a reported limitation, not a pass.
- Scoped `git diff --check`: passed. Windows and Linux CI, GPU live, cloud live, visual quality and performance: **not_run**.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Minimum blocking uncovered run: 2 units | `requirement_planner.min_blocking_uncovered_run_units`, `RequirementPlannerSettings` | strict integer [1,64], required in every planner profile and checked in service | All 18 tracked planner profiles; dev 2; 54 existing ignored local profiles updated | `test_language_neutral_planner_settings_are_explicit_and_validated`: missing, invalid, override 3; `test_non_default_coverage_threshold_changes_only_the_authorization_verdict` | configurable |
| Maximum uncovered fraction: 0.34 | `requirement_planner.max_uncovered_unit_fraction`, `RequirementPlannerSettings` | validated numeric value [0,1), stored as float, required in every planner profile and checked in service | All 18 tracked planner profiles; dev 0.34; 54 existing ignored local profiles updated | Same configuration test: missing, invalid, override 0.5; ledger override 0.2 | configurable |
| Complete structure may have untrusted coverage | `RequirementLedger.coverage_verdict`, derived from the two configured thresholds | separate enum; legacy omitted verdict defaults to review; correction/audit/reconciliation paths require trusted | Policy values in planner profiles | `test_substantive_omission_blocks_trusted_coverage_without_changing_structural_status`; `test_structurally_complete_untrusted_coverage_blocks_no_op` | safety-bound |
| `selection: all` with more than one SAM candidate routes to review | No new setting; reviewed region selection plus actual SAM candidate count | fails closed with `all_instances_not_authorized`; one candidate retains original mask | Existing support profile/plan contract | `test_all_selection_with_multiple_candidates_routes_to_review`; `test_all_selection_with_exactly_one_candidate_keeps_that_candidate` | safety-bound |
| Negative verification absent/present answer labels, protocol V02 | `VerificationRequirementInput.kind` from reviewed plan, `OBSERVATION_VERIFY_REVISION` | required kind binding and enumerated kind-specific answer map | Existing observation-first verification profiles | `test_no_spoon_maps_absence_to_satisfied_and_presence_to_violated` both directions; invalid `no - missing` excluded | protocol-bound |

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

### Stale evidence (no rebinding)

The composition checker refused affected HTTP and served routes; exact qualification-hash recomputation found these **10 newly stale bound artifacts**:

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json` (profile binds its companion capability JSON)
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json` (companion capability JSON)
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json` (companion capability JSON)
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json` (companion capability JSON)
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json` (companion capability JSON)

Three of the expected 13 remain **current under their actual, narrower implementation scopes**: `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json`, `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json`, and `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json`. This differs from the brief's predicted 13; the base and service scope lists contain none of the changed correction modules. No scope was expanded to manufacture staleness. The WP10 manifest `runs/wp13-vlm-requalification/evidence-manifest.json` (SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`) is stale: six implementation files and `configs/evaluation/wp10-wp13-final.local.yaml` differ.

## Handoff

- **Current status:** REVIEWING with one reported static limitation: the configured source mypy gate passes, while direct mypy over changed tests fails. Full CPU tests and mutations pass; independent PM review and GPU requalification remain. No commit or push.
- **What was already done:** Runtime and docs fixes, saved-ledger measurement, three copied-source mutation proofs, four-profile binding/composition checks, exact stale inventory and focused CPU tests.
- **What the next agent must do:** Review the changed source and the two-threshold policy, assess the deliberate A03 plural limitation, run the planned single GPU requalification before WP12-B3/WP8, and integrate status/delivery when accepted.
- **What must not be repeated:** Do not re-run the WP13 held-out fixture, read `runs/wp13/` or `.secrets/`, rebind old evidence, relabel the 3 still-current reports as stale, or count a schema-valid/HTTP/GPU qualification as semantic editing success.

## Attempt 2

### A01 saved-ledger remeasurement

Same 47 saved rows and source-bound spans as Attempt 1. Policy: `min_blocking_uncovered_run_units: 1`; `max_uncovered_unit_fraction: 0.34` unchanged. WP10 summaries remain `not_measurable` because exact spans are absent; no held-out fixture or `runs/wp13/` was opened.

| Ledger | Uncovered / total | Longest run | Previous review | New review |
|---|---:|---:|---|---|
| WP13 V09 vi-mug | 0 / 11 | 0 | no | no |
| WP13 V09 json-lake | 4 / 9 | 4 | yes | yes |
| WP13 V09 zh-mug | 0 / 7 | 0 | no | no |
| WP13 V09 xml-umbrella | 0 / 7 | 0 | no | no |
| WP13 V09 tags-mug | 0 / 10 | 0 | no | no |
| WP9 canary vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 canary vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 full-prompt-only json-lake gemini_diagnostic | 0 / 9 | 0 | no | no |
| WP9 full-prompt-only json-lake qwen_thinking_off | 2 / 9 | 2 | yes | yes |
| WP9 full-prompt-only json-lake qwen_thinking_on | 8 / 9 | 4 | yes | yes |
| WP9 full-prompt-only tags-mug gemini_diagnostic | 0 / 10 | 0 | no | no |
| WP9 full-prompt-only tags-mug qwen_thinking_off | 0 / 10 | 0 | no | no |
| WP9 full-prompt-only tags-mug qwen_thinking_on | 0 / 10 | 0 | no | no |
| WP9 full-prompt-only vi-mug gemini_diagnostic | 4 / 11 | 2 | yes | yes |
| WP9 full-prompt-only vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 full-prompt-only vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 full-prompt-only xml-umbrella gemini_diagnostic | 5 / 7 | 4 | yes | yes |
| WP9 full-prompt-only xml-umbrella qwen_thinking_off | 6 / 7 | 4 | yes | yes |
| WP9 full-prompt-only xml-umbrella qwen_thinking_on | 5 / 7 | 4 | yes | yes |
| WP9 full-prompt-only zh-mug gemini_diagnostic | 2 / 7 | 1 | no | yes |
| WP9 full-prompt-only zh-mug qwen_thinking_off | 3 / 7 | 3 | yes | yes |
| WP9 full-prompt-only zh-mug qwen_thinking_on | 0 / 7 | 0 | no | no |
| WP9 full-schema-fixed json-lake gemini_diagnostic | 0 / 9 | 0 | no | no |
| WP9 full-schema-fixed json-lake qwen_thinking_off | 2 / 9 | 2 | yes | yes |
| WP9 full-schema-fixed json-lake qwen_thinking_on | 8 / 9 | 4 | yes | yes |
| WP9 full-schema-fixed tags-mug gemini_diagnostic | 0 / 10 | 0 | no | no |
| WP9 full-schema-fixed tags-mug qwen_thinking_off | 0 / 10 | 0 | no | no |
| WP9 full-schema-fixed tags-mug qwen_thinking_on | 0 / 10 | 0 | no | no |
| WP9 full-schema-fixed vi-mug gemini_diagnostic | 1 / 11 | 1 | no | yes |
| WP9 full-schema-fixed vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 full-schema-fixed vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 full-schema-fixed xml-umbrella gemini_diagnostic | 5 / 7 | 4 | yes | yes |
| WP9 full-schema-fixed xml-umbrella qwen_thinking_off | 6 / 7 | 4 | yes | yes |
| WP9 full-schema-fixed xml-umbrella qwen_thinking_on | 5 / 7 | 4 | yes | yes |
| WP9 full-schema-fixed zh-mug gemini_diagnostic | 4 / 7 | 1 | yes | yes |
| WP9 full-schema-fixed zh-mug qwen_thinking_off | 3 / 7 | 3 | yes | yes |
| WP9 full-schema-fixed zh-mug qwen_thinking_on | 0 / 7 | 0 | no | no |
| WP9 probe-array-bounds vi-mug gemini_diagnostic | 3 / 11 | 2 | yes | yes |
| WP9 probe-array-bounds vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 probe-array-bounds vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 probe-bounds-only vi-mug gemini_diagnostic | 3 / 11 | 2 | yes | yes |
| WP9 probe-bounds-only vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 probe-bounds-only vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 probe-int-enum vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 probe-int-enum vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |
| WP9 schema-probe vi-mug qwen_thinking_off | 0 / 11 | 0 | no | no |
| WP9 schema-probe vi-mug qwen_thinking_on | 0 / 11 | 0 | no | no |

**Delta:** 2 additional ledgers route to review (2 of 47): WP9 full-prompt-only zh-mug gemini_diagnostic and WP9 full-schema-fixed vi-mug gemini_diagnostic. No row moves from review to automatic action.

### Finding status and evidence

| QA finding | Status | Evidence |
|---|---|---|
| P1 A01 single-unit omission | FIXED | `test_single_uncovered_spoon_blocks_automatic_action` requires review for `red mug, blue plate, spoon`. Punctuation-only and JSON/XML/tag wrapper tests remain trusted. A copied-source mutation that changes the blocking comparison from `>= 1` to `>= 2` fails the targeted test, with import origin inside `.tmp/codex-tmp/r2-single-unit-mutant/src`. All 18 tracked planner profiles use 1; the minimum remains validated as 1. |
| P2 imported kind tampering | FIXED | `ReviewedVisualContext` compares live and reviewed kind maps; the verification request builder repeats the check. Authorization decoding compares both maps to the embedded reviewed plan; registry validation compares them to the reviewed plan and saved review-ledger IDs/kinds. Entity-to-negative tampering is rejected by context validation, decoder, request builder and registry tests. |
| P2 durable schema versions | FIXED | New ledgers are explicit version 2 with required `coverage_verdict`; new authorizations are `reviewed-execution-authorization-v2` with required kind maps. Version-aware v1 upgrade and unknown/missing-version rejection are tested. The exact stored WP10 `reviewed_authorization-b13e90bf…blob` decoded locally as `upgraded_from_version=1` with four reviewed kind bindings. The runbook's `_verification_inputs` built all seven CPU-side inputs from that authorization and saved WP11 files. |
| P2 stale prompt registry | FIXED | The active `prompts/README.md` row is `OBSERVATION_VERIFY_V02`; V01 is explicitly historical. N026 remains historical with a dated V02 addendum and updated research index. |

### Configuration impact and audit

`requirement_planner.min_blocking_uncovered_run_units` changes from 2 to 1 in the schema-governed planner profiles. `requirement_planner.max_uncovered_unit_fraction` stays 0.34. The schema source of truth remains `RequirementPlannerSettings` in `src/image_correction/config.py`; both fields are required and validated. All 18 tracked planner profiles, including dev and Linux H200, declare them. The persisted-contract and authorization checks introduce no model, provider, path, device, resource, concurrency, quality, timeout or lifecycle setting.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Any uncovered content unit blocks auto action (1) | `requirement_planner.min_blocking_uncovered_run_units` | Required strict integer 1–64 in settings and planner service | All 18 tracked planner profiles; dev 1 | `test_language_neutral_planner_settings_are_explicit_and_validated` covers missing, invalid and override 3; single-spoon test plus copied-source mutation covers 1 | configurable |
| Maximum uncovered fraction (0.34) | `requirement_planner.max_uncovered_unit_fraction` | Required numeric [0,1), normalized to float | All tracked planner profiles; dev 0.34 | Same config test overrides 0.5 and refuses invalid; ledger override test uses 0.2 | configurable |
| Complete structure with untrusted coverage routes to review | `RequirementLedger.coverage_verdict`, derived from configured thresholds | Required in v2; v1 upgrade forces `needs_review`; gate/audit/reconciliation require trusted | Contract policy in `contracts/README.md` | v1 upgrade, missing-v2 verdict, one-unit omission and correction-gate tests | safety-bound |
| Kind map matches reviewed plan and saved ledger | Reviewed visual context, authorization codec and registry | Exact ordered `(requirement_id, kind)` equality; mismatch refused | Reviewed authorization v2 contract | Entity-to-negative context, decoder, builder and registry tampering tests | safety-bound |
| Authorization and ledger version identities | `reviewed-execution-authorization-v2`, ledger `contract_version=2` | Explicit version-aware v1 upgrade; unknown versions refused | `contracts/README.md`; saved WP10 v1 artifact | Old/new/unknown decoder tests and exact WP10 artifact decode | protocol-bound |
| Negative verification prompt revision | `OBSERVATION_VERIFY_V02` | Kind-bound answer map and revision contract | `prompts/README.md`; N026 historical V01 | Existing negative absent/present tests; active registry checked | protocol-bound |

No changed runtime literal remains unclassified. The unchanged fraction threshold remains an independent configured guard; with run minimum 1 it cannot weaken the content-unit rule.

### Version policy

**Option (a): version-aware deterministic upgrade.** A v1 ledger upgrades to v2 with `upgraded_from_version: "1"` and `coverage_verdict: needs_review`, regardless of its former structural `complete` status or any pre-versioned verdict. It cannot authorize automatic action; old ledger hashes are not rewritten or rebound. A v1 authorization upgrades only by deriving kind bindings from its embedded validated reviewed plan. Any present old kind binding must match that plan. The decoded object is marked `upgraded_from_version="1"`; the saved bytes and human approval remain unchanged. V2 authorizations require both kind maps and are checked against the embedded reviewed plan, and the registry checks the stored review ledger. Unknown versions, missing versions, and v2 ledgers missing coverage are refused. The old WP10 authorization therefore remains readable for the runbook's requalification input without fabricating approval. Its old evidence is still stale for current source, and no live requalification was run here.

### Stale evidence (no rebinding)

The 35 retained profile-to-report digests still match. Composition refuses the same 10 reports as Attempt 1 under the changed implementation scope:

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

The two Qwen base reports and one Qwen service report named in Attempt 1 remain current under their narrower scopes. The WP10 manifest `runs/wp13-vlm-requalification/evidence-manifest.json` remains stale because planner/ledger implementation bytes changed. No evidence or profile digest was rebound. GPU, cloud, visual quality and performance requalification remain `not_run`.

### Four-part handoff

- **Current status:** Attempt 2 runtime, configuration, contract, prompt-registry and CPU test fixes are implemented; final full/static gates are recorded below. User review of the PM coverage decision and independent QA remain pending. No commit, push or stash.
- **What was already done:** The single-content-unit gate, v2 contracts with marked v1 upgrade, reviewed-kind validation, tracked profiles, synthetic fixtures, copied-source mutation, A01 remeasurement and stale-evidence checks.
- **What the next agent must do:** Independently inspect the four QA fixes and version policy, then perform the planned one-GPU qualification once before WP12-B3/WP8. Keep the two extra A01 reviews visible to the PM and user.
- **What must not be repeated:** Do not reopen held-out WP13 data, reinterpret old v1 records silently, rebind historical evidence, treat old approval as a new human review, or count CPU doubles as live model quality.

### Commands, gates and limitations

- Final full CPU suite: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-attempt2-final2` with project-local `TMP` and `TEMP`: **4,790 passed, 28 skipped, 1 warning in 420.62 s (0:07:00)**. The warning is the existing Starlette/AnyIO deprecation. The earlier 10 WP9 test-double failures were corrected by replacing their synthetic connective-bearing prompt; the WP9 file then passed 63 tests. Final focused verification of the later test typing cleanup: 108 passed.
- `.tmp/codex-tmp/r2_single_unit_mutation.py` uses the `.venv` interpreter and copied `src`: single-unit mutant killed; import-origin assertion passed.
- Changed-file Ruff check: **passed**. Ruff format check: **35 files already formatted**. Configured source mypy: **145 source files passed**; direct mypy on the five changed runtime files: **passed**. Direct mypy on all 35 changed Python files, including tests outside the configured mypy scope: **298 errors in 18 test/support files**. This broader check remains red and is not reported as a pass; no runtime-source error remains.
- `git diff --check -- . ':!.secrets'`: passed. The pre-existing `.secrets/README.md` deletion is outside this task and was not inspected or modified. The exact saved WP10 `_verification_inputs` CPU probe returned seven inputs and four reviewed kind bindings. The binding checker returned 35 OK, zero mismatches; the composition checker refused the stale routes and admitted retained SDXL/Qwen capacity-one listeners.
- Windows/Linux CI, GPU live, cloud live, human quality review, performance and independent QA: **not_run**. No dependency installation, network call, model run, evidence rebind, `tasks/STATUS.md` edit, commit, push or stash occurred.

## Attempt 3

### QA2 findings and evidence

| Finding | Status | Evidence |
|---|---|---|
| P2, both visual kind maps can be tampered | FIXED | `ReviewedVisualContext.model_validate` requires a separately supplied `ReviewedPlanReplay`, checks its canonical hash/provenance and both kind maps; `build_visual_verification_request` requires and revalidates against the same plan. Production correction routes and WP10 runbook pass the authorization's plan. `test_both_kind_maps_require_external_reviewed_plan` refuses both fields changed at both entry points and refuses missing authority. Copied-source `external_kinds` mutant was killed with the import inside its copied `src`. |
| P2, upgraded ledger can be relabelled trusted | FIXED | Ledger validation enforces `upgraded_from_version != None` implies `coverage_verdict == needs_review`. Audit, observation, correction gate and reconciliation also refuse upgraded records at auto-action boundaries. Tests refuse persisted relabelling and keep reconciliation at review even for a changed observation hash and an unvalidated `model_copy` trust relabel. Copied-source `upgraded_trust` mutant was killed. |
| P2, v2 fields relabelled v1 | FIXED | The v1 authorization decoder rejects v2-only visual fields before deriving kind maps, and checks a present v1 kind map before upgrade. The v1 ledger decoder rejects `coverage_verdict`, `upgraded_from_version` and any other field absent from its v1 schema before adding review-only fields. Relabel tests and copied-source `v1_authorization_fields` and `v1_ledger_fields` mutants were killed. |
| P2, incomplete stale-evidence handoff | FIXED | Read-only inventory under `runs/corrections/`: 36 `planning_evidence-*.blob`, 15 `plan_review_bundle-*.blob`, and 15 `reviewed_authorization-*.blob`; all 15 authorizations identify v1. These 66 files are historical and usable only through the marked upgrade path; they are not current replay evidence. The saved WP10 v1 authorization `reviewed_authorization-b13e90bf…blob` still decodes; `_verification_inputs` reconstructed eight CPU-side inputs, and the strict verification builder accepted its four reviewed kinds and saved final candidate. No stored record was rewritten. |
| P3, tests use threshold 2 and synthetic WP9 sentence | FIXED | Planner and correction-gate test constructors use deployed threshold `1`; no `2` remains in those constructors. The exact original `A red fox with exactly two tails and no hat.` is retained in a separate test that proves its connective words require review. The shortened fixture remains for full-run doubles, which need trusted coverage to reach downstream audit and provider assertions. |

### Configuration impact and audit

No runtime operational setting changed in Attempt 3. The validated source of truth remains `RequirementPlannerSettings` in `src/image_correction/config.py`; tracked planner profiles use `min_blocking_uncovered_run_units: 1` and `max_uncovered_unit_fraction: 0.34`. The reviewed-plan authority, legacy schema strictness and review-only upgrade are safety/protocol contracts, with no model, provider, path, device, resource, concurrency, quality, timeout or lifecycle setting added.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Minimum blocking uncovered run (1) | `requirement_planner.min_blocking_uncovered_run_units`, `RequirementPlannerSettings` | Required strict integer 1–64; planner binds exact source units | All 18 tracked planner profiles, including dev and Linux H200 | Existing missing/invalid/override 3 setting test; single-spoon failure test; planner/gate deployed constructors now use 1 | configurable |
| Maximum uncovered fraction (0.34) | `requirement_planner.max_uncovered_unit_fraction`, `RequirementPlannerSettings` | Required numeric [0,1) | All tracked planner profiles | Existing override 0.5 and invalid-value test; ledger override 0.2 | configurable |
| Visual requirement kinds and applicability | `ReviewedVisualContext` plus required external `ReviewedPlanReplay` | Canonical plan hash/provenance and ordered plan bindings must match; absence refuses | Reviewed authorization v2 contract and correction-route plan input | Both-fields tamper at context validation and builder, missing-authority refusal, copied-source mutant | safety-bound |
| Upgraded ledger stays review-only | `RequirementLedger.upgraded_from_version` and `coverage_verdict` | Cross-field invariant plus downstream guards; status/hash cannot authorize an upgraded record | Version 2 ledger contract | Persisted trust/status/hash relabel refusal, reconciliation review and copied-source mutant | safety-bound |
| v1 legacy field set and marked upgrade | Ledger v1 schema; authorization v1 root and visual schemas | Unknown or v2-only fields refused; present v1 kinds checked before derivation | Version-aware contract in `contracts/README.md`; saved WP10 v1 authorization | V2-as-v1 negative tests, two copied-source mutants, stored WP10 upgrade probe | protocol-bound |
| WP9 original prompt and shorter downstream fixture | Test-only fixtures | Original connective-bearing text goes to review under deployed threshold | `tests/unit/test_wp9_diagnostic_script.py` | Original-prompt review test and downstream mock-run tests | test-only |

No changed runtime literal is unclassified. The reviewed-plan and v1 version strings are protocol-bound; absence of authority and upgraded auto-action refusal are safety-bound.

### Updated stale-evidence inventory (no rebinding)

- The 10 editor qualification reports listed in Attempt 2 remain stale for the changed implementation scopes. The two Qwen base reports and one Qwen service report in that section have narrower scopes and remain separate from this inventory. The WP10 manifest `runs/wp13-vlm-requalification/evidence-manifest.json` remains stale after planner/ledger and runbook edits.
- **Historical planning evidence:** all 36 `runs/corrections/**/planning_evidence-*.blob` files contain prior planning/evidence identities. They are not current replay evidence; any use must pass the marked v1 upgrade and current validation path.
- **Historical plan review bundles:** all 15 `runs/corrections/**/plan_review_bundle-*.blob` files retain old ledger hashes. They are not current replay evidence or new reviewer approvals; requalification requires the marked upgrade and a fresh review where current binding demands one.
- **Historical v1 authorizations:** all 15 `runs/corrections/**/reviewed_authorization-*.blob` files identify `reviewed-execution-authorization-v1`. They are readable only through the strict, marked v1 decoder, and cannot by themselves establish current qualification or new approval. The stored WP10 case remains readable through that path.
- No `runs/` file, profile-to-report digest or historical evidence hash was changed or rebound. GPU, cloud, quality and performance requalification remain `not_run`.

### Commands, mutation results and gates

- Focused Attempt 3 slice: **170 passed in 22.66 s** (visual context/authorization, ledger/reconciliation, planner/gate and WP9). The first run exposed the old synthetic WP9 fixture's review outcome and a test-only ID mismatch; the tests were corrected while preserving the original text in its own regression.
- `.tmp/codex-tmp/attempt3_mutations.py`: `external_kinds`, `upgraded_trust`, `v1_authorization_fields`, `v1_ledger_fields` **4/4 killed**, repeated against the final formatted source. Each mutated module import was asserted inside its own copied `src`; each targeted pytest selection reported one failure. Project-local TMP/TEMP and `.venv` were used.
- Stored WP10 `_verification_inputs` CPU probe: **8 inputs, 4 reviewed kinds, matching context/plan hash**. `build_visual_verification_request` accepted the saved final candidate and built four requirement inputs. All 15 stored authorization files were identified as v1. No live verification ran.
- Read-only bound-evidence check on four tracked profiles: **35 digests OK, 0 mismatches**. Composition refused the expected stale FLUX/Qwen HTTP and served Images Edit routes; SDXL and Qwen 2048 capacity-one listeners still composed. The composition checker exits 1 by design when a stale route is present.
- An attempted full run reached 4,576 passed/28 skipped before `test_gateway_example_caps_admit_the_real_client_worst_case` failed: its synthetic `SimpleNamespace` ledger omitted the newly checked `upgraded_from_version` field. The test double now supplies `None`; the entire `test_wp12_vlm.py` file passed **104 tests, 1 existing warning**. An earlier interrupted run showed one unreproduced Gemini-smoke failure while the read-only composition check ran concurrently; the standalone Gemini-smoke file passed 8 tests and both subsequent full runs passed that point. Its cause was not established; no timeout was widened.
- Final full CPU suite: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-attempt3-final-complete`, with project-local `TMP` and `TEMP`: **4,793 passed, 28 skipped, 1 warning in 414.87 s (0:06:54)**. The warning is the Starlette/AnyIO deprecation; skips are platform/profile limited.
- Final changed-file Ruff check: **passed**. Ruff format check: **39 files already formatted**. Configured mypy: **145 source files passed**. Scoped `git diff --check -- . ':!.secrets'`: **passed**. Windows/Linux CI, GPU live, cloud live, visual quality and performance: **not_run**.

### Four-part handoff

- **Current status:** Attempt 3 CPU work is ready for independent QA: full suite **4,793 passed/28 skipped**, Ruff/format/mypy pass, and four copied-source mutants are killed. GPU/cloud and human quality requalification remain `not_run`. No Git publication or evidence rebind.
- **What was already done:** Independent QA2's five findings were repaired, the original WP9 sentence was retained in a dedicated regression, and all 66 stored correction records were classified as historical. WP10's stored authorization remains readable via marked upgrade.
- **What the next agent must do:** Independently review the authority boundary and strict v1 decoders, then requalify stale live evidence once under the planned GPU authorization before WP12-B3/WP8. Record any current review/approval separately from historical v1 records.
- **What must not be repeated:** Do not treat context-internal fields as independent authority, reinterpret historical blobs as current replay evidence, rebind old evidence, reopen held-out WP13 data, read `.secrets/`, or claim CPU tests prove GPU/cloud/visual quality.

## Attempt 4 (Astra 1)

### Task brief

- **Task name:** R2 decision-76/78 QA3 remaining findings.
- **Responsible role:** Runtime implementer and CPU QA.
- **Task difficulty and assigned model:** Hard; GPT-6 Astra, escalation attempt 1 after Sol attempts 1-3.
- **Reasoning effort and reason:** High; separate reviewed authority from self-consistent caller data.
- **Preloaded skills:** None.
- **Objective:** Close only QA3 P2 authority binding and P3 deployed-threshold test coverage.
- **Current status:** REVIEWING; final evidence and handoff below.
- **What was already done:** Read Attempts 1-3 and QA3; traced review operator, authorization decoder/registry, Gemini, Images Edit and WP10 callers; searched all tests for the planner threshold.
- **Scope and affected files:** Visual composition authority input, its production callers and decoder construction order, targeted tests and this handoff plus plan/context/implementation documentation.
- **Expected output:** Required authority at context and builder, self-consistent alternate-plan rejection, copied-source mutation proof, deployed-threshold fixtures and full/static gates.
- **Acceptance criteria:** Both QA3 findings closed with negative and positive controls; no change to registry stored-binding enforcement or confirmed fixes.
- **Constraints and security cautions:** Main checkout; .venv only; project-local TMP/TEMP before Python; no installs, network, GPU, cloud, secrets, commit, push, stash, STATUS edits or evidence rebinding.
- **What must not be repeated:** Do not treat a caller-supplied plan/provenance/request as independent review authority; do not reopen held-out WP13 or runs/wp13/.

### Configuration impact

No runtime operational setting changes. Model, provider, path, device, resource, concurrency, inference, timeout and lifecycle settings remain unchanged. The required authority is a safety contract, supplied from the existing reviewed execution authorization or stored CorrectionReviewBundle. The source of truth for test coverage remains RequirementPlannerSettings in src/image_correction/config.py and all 18 tracked profiles: min_blocking_uncovered_run_units=1, max_uncovered_unit_fraction=0.34. Non-default threshold tests remain explicitly labelled. No new default or profile is introduced.

### Configuration audit

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Required review authority and exact plan binding | ReviewedExecutionAuthorization.support_request.reviewed_plan.provenance.plan_sha256 or stored CorrectionReviewBundle.audit_plan_sha256 | Both visual entry points require an authority; canonical caller plan hash must equal its bound hash before kinds are used. Registry durable review check is unchanged. | Existing review-operator bundle; Gemini, Images Edit and WP10 authorization | test_self_consistent_negative_plan_cannot_replace_review_authority: context/builder x authorization/bundle; test_visual_entry_points_refuse_missing_or_untyped_authority; two copied-source mutants | safety-bound |
| Context validation input shape | ReviewedVisualContext.model_validate context=(reviewed_plan, authority); from_reviewed_plan requires authority keyword | Exactly two typed inputs; no plan-only or missing-authority fallback | Existing visual factory and PipelineVisualVerifier pass authority unchanged | Missing/untyped-authority test; existing context-kind tests and registry round trip | protocol-bound |
| Authorization decode construction order | Existing v1/v2 authorization schema; no wire change | Stage decoded authorization locally, validate raw visual context against it, replace staged context before return. Strict legacy fields and upgrade markers retained. | Existing stored authorization format, operator registration | test_registry_round_trip_binds_actor_route_config_and_review includes v1/v2 round trips, relabel and tamper refusals | safety-bound |
| Deployed minimum uncovered run, 1 | requirement_planner.min_blocking_uncovered_run_units; RequirementPlannerSettings | Existing required strict integer 1-64; runtime/profile unchanged | All 18 tracked planner profiles; all deployed test constructors now 1 | test_deployed_threshold_refuses_uncovered_prompt_unit; test_deployed_diagnostic_coverage_requires_all_source_units; existing config override 3 and explicitly named non-default ledger threshold 2/3 test | configurable |
| Maximum uncovered fraction, 0.34 | requirement_planner.max_uncovered_unit_fraction; RequirementPlannerSettings | Existing required numeric [0,1); unchanged | Existing tracked profiles and deployed test constructors | Existing config override 0.5 and ledger override 0.2 tests | configurable |
| Observation/diagnostic source coverage | Test-only source excerpts | Preserve original prompts; include article in attribute/entity spans and connective words in relevant count/negative spans. Incomplete replies remain review-only. | Observation audit and VLM diagnostic synthetic fixtures | Paired covered/omitted tests; downstream audit and full-contract assertions | test-only |

No material runtime default, deployment choice, new library API or operational setting was introduced. The tuple arity 2 is protocol-bound; authority refusal messages and exact hash equality are safety-bound. Fixture literals and mutation bypasses are test-only. No runtime literal is unclassified.

### Updated stale list (no rebinding)

Read-only recomputation using `.tmp/codex-tmp/stale_inventory.py` confirms the same ten stale editor reports (served capability JSONs bind their qualification companions):

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

Still current under their narrower recorded scopes: `g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json`, `qwen-base-2048/qwen21-qualification.json` and `qwen-service-1536x1024/qwen21-service-concurrency.json`, all under `runs/r2-wp12b2f/`.

WP10 `runs/wp13-vlm-requalification/evidence-manifest.json` remains unchanged at SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`. It has **seven changed implementation digests**, not six: `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/{audit_service,config,requirement_ledger,requirement_planner,requirement_runtime,visual_composition}.py`. Its one changed profile digest is `configs/evaluation/wp10-wp13-final.local.yaml`. Recorded evidence-file hashes still match. The earlier six-file count is historical.

The Attempt 3/QA3 historical inventory remains: 36 planning-evidence, 15 review-bundle and 15 v1-authorization blobs under `runs/corrections/`; the 51 stored ledgers change identity on marked upgrade. This task does not reinterpret them as current replay evidence or new approvals. No stored artifact or evidence binding was changed. All 35 profile-to-report file digests still match (zero mismatches); that does not make stale qualification current. Logs: `.tmp/codex-tmp/astra1-stale.log` and `astra1-bindings.log`.

### Findings and completion evidence

| QA3 finding | Status | Evidence |
|---|---|---|
| P2: standalone visual builder accepts a plan outside authorization | FIXED | Required authority at ReviewedVisualContext validation/from_reviewed_plan and build_visual_verification_request; authority flows through the pipeline adapter/factory, Gemini, Images Edit, review operator and WP10. Four parametrized QA3 reproductions use a fully context-validated alternate negative-kind plan, updated plan provenance/context/request hashes, and unchanged authorization or bundle: both entry points refuse it. Missing/untyped authority is refused. The registry's stored review binding check remains unchanged. |
| P3: deployed constructors still use threshold 2 | FIXED | Whole-tree search changed nine deployed constructor occurrences across observation_audit, vlm_diagnostic, correction_runtime, gemini_flash_lite_planner and qwen_requirement_provider tests. The only remaining threshold-2 constructor is in test_non_default_coverage_threshold_changes_only_the_authorization_verdict. Observation and diagnostic fixtures now cover their original prompt units; paired tests assert incomplete coverage becomes needs_review and is refused by observation_schema. |

- **Work completed:** Only the two QA3 findings and their dependent authority plumbing, fixtures and documentation. No new configuration, model or provider behavior.
- **Important decisions:** Use the authorities production already holds, rather than introducing a new hash passed independently by the caller. A stored review bundle supplies authority during authorization creation; a decoded authorization supplies authority to visual verification. The two-phase decoder does not return the staged unchecked visual object. Kind checks remain enforced by full visual-context validation; registry durable checks are unchanged.
- **Initial test evidence:** The first focused run found five diagnostic fixture failures; covering only the final conjunction still left article/preposition units uncovered. The final fixture includes all actual source units in the corresponding attribute/count/negative excerpts. No threshold was relaxed and no runtime coverage policy changed.
- **Focused final suite:** 286 passed in 18.59s, seven files, `--basetemp=.tmp/codex-tmp/pytest-astra1-focused3`; log `.tmp/codex-tmp/astra1-focused3.log`.
- **Mutation proof:** `.tmp/codex-tmp/astra1_mutations.py`, final formatted source copied under `.tmp/codex-tmp/astra1-mutations/`. Unmodified control: **4 passed**. Authority-hash guard removed: **4 failed (DID NOT RAISE), mutant killed**. Builder revalidation removed: **2 failed (DID NOT RAISE), 2 passed, mutant killed**. Each pytest process asserted its imported visual_composition path was inside that case's copied src. Every child used the same .venv interpreter and explicit project-local TMP/TEMP. Per-case result.log retains the outputs.
- **Full-suite command:** `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-astra1-full-final`, with TMP and TEMP set to `.tmp/codex-tmp` immediately before invocation. **4801 passed, 28 skipped, 1 warning in 416.32s (0:06:56)**. Exit 0. Log: `.tmp/codex-tmp/astra1-full-final.log`. The warning is the existing Starlette/AnyIO deprecation; skips are Windows symlink/POSIX/Linux capability and profile limitations.
- **Post-full-suite static gates:** `.venv\Scripts\python.exe -m ruff check <40 changed Python files>`: all checks passed; `-m ruff format --check <same files>`: 40 files already formatted; `-m mypy` using pyproject.toml scope: no issues in 145 source files. Project-local TMP/TEMP set before each command. No broader test-source mypy claim is made.
- **Remaining limitations:** Independent QA, Linux CI, GPU/cloud live, visual quality and performance requalification are not_run. CPU tests and copied-source mutations do not establish live editing quality. The prior stale evidence remains stale. No install, external network, GPU, cloud, secrets read, STATUS edit, evidence rebind, commit, push or stash occurred.

### Four-part handoff

- **Current status:** REVIEWING; both QA3 findings FIXED with focused/full CPU, mutation and configured static gates passing. Ready for independent QA, not a live-quality release claim.
- **What was already done:** Anchored both visual entry points to required existing authority, threaded all production callers, preserved registry/legacy safety semantics, searched all deployed test constructors, corrected genuine fixture coverage, recorded explicit review regressions, killed both copied-source mutants, and recomputed the unchanged stale scopes and seven-file WP10 mismatch list.
- **What the next agent must do:** Independently review the fixed-authority alternate-plan probe, decoder construction order and deployed fixture coverage. If accepted, schedule the already planned authorized live requalification once after in-scope code is final and before WP12-B3/WP8. PM handles status and Git delivery separately.
- **What must not be repeated:** Do not substitute caller self-consistency for authority, weaken the registry's stored binding, relax deployed thresholds to make fixtures pass, count historical approvals as fresh review, rebind old evidence, reopen WP13 held-out/runs/wp13 or secrets, or claim CPU checks prove live quality. No commit, push or stash is authorized in this task.

Git delivery: main checkout, branch `main`, HEAD `f017e1f32303087788b572305efd8ea05085388f`; no commit, push or stash. Scoped `git diff --check -- . ':!.secrets'` passed. Existing user changes remain in place; `tasks/STATUS.md` has no diff.

## Attempt 5 (Astra 2)

### Task brief

- **Task name:** R2 decision-76/78 QA4 P2 registry authority boundary.
- **Responsible role:** Runtime implementer and CPU QA.
- **Task difficulty and assigned model:** Hard; GPT-6 Astra, escalation attempt 2.
- **Reasoning effort and reason:** High; durable parsing must not confer registry authority.
- **Preloaded skills:** None.
- **Objective:** Close only QA4 P2; preserve all confirmed fixes.
- **Current status:** REVIEWING; final completion evidence and handoff below.
- **What was already done:** Read all attempts and QA4, inspect visual entry points, registry, decoder, operator and durable callers.
- **Scope and affected files:** reviewed_authorizations, visual_composition, operator, editor routes, WP10, focused tests and required documentation.
- **Expected output:** Registry-produced authority, durable revalidation, QA4 regression and copied-source mutation evidence.
- **Acceptance criteria:** Both visual entry points refuse parsed/self-made authorities; registry rejects forged manifests; WP10 either resolves or stops with the exact reason; full CPU and static gates pass.
- **Constraints and security cautions:** Main checkout; .venv and project-local TMP/TEMP; no installs, network, GPU/cloud, secrets, runs edits, STATUS edits, evidence rebind, commit/push/stash.
- **What must not be repeated:** Do not turn a parsing result into authority or manufacture an approval to preserve WP10 reachability.

### Threat model (PM-pending at assignment; concurrent approval recorded below)

In-process Python callers are trusted code. Every durable or external input (files, blobs, stored jobs and network payloads) is untrusted until resolved and revalidated through the reviewed-authorization registry. The registry's persisted job/review/index binding is the authority. A parsing result is data, not authorization. The resolved type makes the trusted path evident and prevents accidental construction through normal validation; deliberate Python introspection/object forgery is outside this boundary.

### Configuration impact

None of the model/provider/path/device/resource/concurrency/inference/timeout/lifecycle settings changes. Existing correction store paths/limits and runtime config hash remain the source of truth (config.py and existing profiles). Registry resolution and exact persisted bindings are safety contracts, not optional deployment settings. No profile/default or new dependency is introduced.

### Configuration audit

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Registry-produced visual authority | `RegistryResolvedReview` in `reviewed_authorizations.py`; no optional setting | Plain immutable class; private resolver construction key; context and builder require this exact authority family before plan use | Existing operator, Gemini, Images Edit and WP10 callers | `test_registry_authority_cannot_be_constructed_by_normal_validation`; missing/untyped authority on mappings and instances; QA4 context/builder x bundle/authorization refusal; copied entry-type and builder mutants | safety-bound |
| Persisted authorization revalidation | Existing registry job/index/config/expiry plus `_validate_review_binding` | Every `_load` rechecks review digest, plan/source/prompt/config/policy/capability, ledger kinds and visual facts; manifest must equal its registered payload | Existing v1/v2 authorization registry, unchanged format | Registry round-trip test: positive resolved authority, strict legacy upgrade, alternate self-consistent manifest refusal, hash-valid indexed forgery refusal; copied registry mutant | safety-bound |
| Bundle resolution during trusted authorization creation | Existing stored review artifact digest, job and actor; registry configuration hash | Store reads enforce artifact digest; resolver checks actor/job and exact expected bundle digest before producing the binding | Review operator; test-owned registries | Real operator registration test and registry round-trip fixture; QA3 alternate-plan and QA4 raw-bundle rejection | safety-bound |
| Strict parser returns data only | Existing authorization v1/v2 schemas and private `_ParsedVisualContext` | Shared field, canonical-plan, provenance and kind validation; no resolved-authority construction in decoder; raw parse cannot satisfy visual validation | Existing durable manifests, including historical v1 WP10 | Existing v1 unknown/relabel/kind-tamper tests; decoded unmodified and alternate authorities refused by visual entry points | protocol-bound |
| WP10 registry source and current configuration | Existing `correction.store.database_path`, `artifact_root`, busy timeout, transaction/recovery/retention limits; `runtime_config_sha256(resolved)` | Existing validated profile/store factory; strict `resolve_manifest` before candidate image reads; propagate exact refusal reason | `configs/evaluation/wp10-wp13-final.local.yaml` and existing correction profiles; no values changed | Test-owned non-default registry paths/limits; `test_wp10_refuses_unregistered_manifest_before_loading_images`; saved WP10 CPU probe fails current config binding | configurable |
| Registry/error/validation constants | Named resolution sentinel, authority field names and refusal messages; no deployment default | No permission-disable flag or fallback; constructor/entry refusal and exact hash equality mandatory | Internal safety contract; no profile knob | Construction, missing authority, hash mismatch, manifest mismatch and stale-config failure cases | safety-bound |
| Test fixture and mutation values | Test-owned registries and `.tmp/astra2/` copies | Synthetic actor/job/hash/limits only; real resolver; copied imports asserted | CPU tests only | Five passing mutation controls; three killed mutants | test-only |

No operational default or new setting was added. Existing model, provider, endpoint, device/GPU, precision, memory, concurrency, batch, geometry, inference, retry/deadline and lifecycle choices are unchanged. No new external dependency is used. The installed Pydantic 2.13.5 model-validator/TypeAdapter behavior was checked locally by positive and negative CPU tests; no network research or installation occurred. The private visual parsing model does not grant authority. No changed runtime literal remains unclassified.

### Updated stale list (no rebinding)

Read-only `.tmp/codex-tmp/stale_inventory.py` recomputation confirms the same ten stale reports:

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

The two `qwen-base-1536x1024/qwen21-qualification.json`, `qwen-base-2048/qwen21-qualification.json` and the `qwen-service-1536x1024/qwen21-service-concurrency.json` report remain current only under their narrower scopes, all under `runs/r2-wp12b2f/g1-sol3-20260927-2359/`.

WP10 `runs/wp13-vlm-requalification/evidence-manifest.json` remains byte-identical at SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`. Its recorded scope still has seven implementation mismatches: `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/{audit_service,config,requirement_ledger,requirement_planner,requirement_runtime,visual_composition}.py`; one profile mismatch is `configs/evaluation/wp10-wp13-final.local.yaml`. Recorded evidence hashes still match. The scope was not expanded or rebound. Log: `.tmp/astra2/stale.log`.

Filename inventory under `runs/corrections/` reconfirms 36 planning-evidence, 15 review-bundle and 15 authorization blobs. Their historical classification from QA4/Attempts 3-4 is unchanged; they are not new approvals or current replay evidence. **Updated WP10 reachability:** historical parsing remains possible, but registry resolution now correctly stops at `stored WP10 authorization refused: authorization is stale for current configuration`. Probe: `.tmp/astra2/wp10_probe.py`, log `.tmp/astra2/wp10-probe.log`; source SQLite connection opened with `mode=ro`, backup and all DB initialization confined to `.tmp/astra2/wp10-registry-copy.sqlite3`, original artifact bytes only read. No rebind, inserted approval, configuration substitution or live inference was used to evade that refusal.

### Findings and evidence accumulated before final gates

| QA4 finding | Status | Evidence |
|---|---|---|
| P2: self-made typed authority and bare durable decoder can grant visual authority | FIXED in working-tree code, under the supplied trust boundary | Plain registry-produced authority required by context and builder; both raw authority kinds refused against an alternate plan/hash; strict decoder round trip proves the forged authorization is self-consistent; registry refuses both an unregistered/changed manifest and an indexed hash-valid payload whose plan differs from the stored review. Operator and both editor routes resolve authority; WP10 uses `resolve_manifest`. |

- **Focused validation:** 66 passed across visual, authorization, production/import, data-boundary and WP10 tests; expanded authority/WP10 slice 36 passed. The first full run exposed missed transport-test registry doubles: **30 failed, 4775 passed, 28 skipped, 2 warnings in 421.04s** (`.tmp/astra2/full-final.log`). Direct Gemini errors were missing `resolve_authority`; Images Edit wrapped the same missing method as ambiguous outcome, and a cancellation-thread warning had that same cause. Both doubles now obtain the authority through the real test-owned registry helper. The three affected route files then passed **63 tests in 24.06s** (`.tmp/astra2/route-fixtures.log`). No runtime guard, assertion or timeout was relaxed.
- **Mutation proof on final runtime source:** `.tmp/astra2/mutations_final.py`, copies under `.tmp/astra2/mutations-final/`. Control **5 passed**; removing the context authority type guard: **2 failed**; removing builder revalidation: **2 failed**; removing registry review revalidation on load: **1 failed**. All three mutants are killed by `DID NOT RAISE`, with both `visual_composition` and `reviewed_authorizations` import paths asserted inside each copied `src`. Every subprocess used `.venv`, explicit local TMP/TEMP and its own pytest basetemp. Aggregate log `.tmp/astra2/mutations-final.log`, per-case `result.log` retained. Tests never modify runtime source for mutation.
- **API verification:** The early construction test found that Pydantic can validate a dataclass without its guarded initializer. Final authority is a plain immutable class, and normal TypeAdapter validation with arbitrary types enabled requires an existing instance and refuses a dictionary. The private visual-data parser preserves all field/plan/kind checks; the public wrapping validator always checks registry authority, including validation of a context instance.
- **Concurrent workspace change:** While the full suite ran, another actor appended decisions 93-96 to `tasks/STATUS.md`; decision 94 records user approval of the trust boundary. This agent did not make, revert or amend that edit. The task was supplied as PM-pending; the concurrent PM record is distinguished from this agent independently obtaining approval.

### Final completion report and gates

- **Work completed / result:** QA4 P2 is **FIXED** in the main working tree under the supplied registry trust boundary. Raw authorization or bundle objects no longer satisfy either visual entry point; parsed manifests must resolve to a revalidated durable registry authorization. The confirmed planner/coverage/negation/legacy fixes remain in place. No new configuration is required.
- **Changed files for this attempt:** runtime `src/image_correction/{reviewed_authorizations,visual_composition,correction_review_operator,gemini_correction_route,openai_images_correction_route}.py` and `scripts/wp10_vlm_live_requalification.py`; tests `tests/registry_authority_fixtures.py` and `tests/unit/test_{visual_composition,reviewed_authorizations,wp10_requalification_script,gemini_correction_route,openai_images_correction_route}.py`; this task, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/LESSONS_LEARNED.md`, `implementation-notes.md`, `contracts/README.md`, N042 and its note index. Other working-tree changes predate this attempt or are the concurrent PM STATUS update.
- **Final full-suite command:** immediately preceded by `$env:TMP = "$PWD\.tmp\astra2"; $env:TEMP = $env:TMP`, `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/astra2/full-final2`. Exit **0**. Exact final line: **4805 passed, 28 skipped, 1 warning in 423.69s (0:07:03)**. Log `.tmp/astra2/full-final2.log`. The warning is the existing Starlette/AnyIO deprecation; the 28 skips are Windows symlink/POSIX/Linux capability and profile limitations.
- **Post-suite gates, in order:** `.venv\Scripts\python.exe -m ruff check <43 tracked changed Python files plus tests/registry_authority_fixtures.py>`: **All checks passed**; `-m ruff format --check <same 44 files>`: **44 files already formatted**; `-m mypy` with the configured `src/image_correction` scope: **Success: no issues found in 145 source files**. TMP/TEMP were set immediately before every Python command. Logs `.tmp/astra2/{ruff-final,format-final,mypy-final}.log`. No broader test-source mypy claim is made.
- **Mutation result:** **3/3 killed**, final-source control **5 passed**, exact failure counts **2/2/1**, copied module origins verified. See the mutation evidence above; final runtime file hashes match the copied control. No runtime source was edited during mutation.
- **WP10 outcome:** **Does not resolve**, correctly stopped at `stored WP10 authorization refused: authorization is stale for current configuration`. The saved manifest binds `fdeeff324552adf82d022420208fdc9c786e1222202422ff3e1ec7670c86737c`; the current profile resolves to `13f4de9a1da0a75748ca599793752a6c96effbc5bed787502ed1919457111191`. Diagnostic log `.tmp/astra2/wp10-config-mismatch.log`. No fallback, fabricated registry entry, approval or evidence rebind was introduced.
- **Self-review:** Searched every decoder and visual authority caller. The production HTTP import's remaining bare decoder call only checks preliminary route/actor/job fields before `registry.import_manifest` performs mandatory registry registration validation. All execution consumers require registry resolution. Tests contain no `model_construct` authority shortcuts; the decoder uses it only for an already strictly validated private visual-data record and returns no authority token.
- **Remaining limitations / not_run:** Independent QA after this change, Linux CI, GPU/cloud inference, live quality and performance requalification. CPU tests do not establish visual correctness or refresh stale evidence. Registry storage is the authority root; deliberate in-process Python introspection/object forgery is outside the stated threat model. No install, external network, GPU/cloud invocation, secret-content access, evidence rebinding, commit, push or stash by this agent.
- **Git delivery:** Main checkout, branch `main`, HEAD `f017e1f32303087788b572305efd8ea05085388f`; no commit/push/stash. `git diff --check -- . ':!.secrets'` passed. `tasks/STATUS.md` was not edited by this agent; the concurrent decisions 93-96 are left intact. Retained run evidence and historical bindings are unchanged.

### Four-part handoff

- **Current status:** `REVIEWING`; QA4 P2 **FIXED** with full CPU/static gates passing and all three copied-source mutants killed. WP10 is intentionally blocked by its stale configuration binding. The task arrived with a PM-pending threat model; concurrent STATUS decision 94 records approval, which this agent did not independently obtain or edit.
- **What was already done:** Split strict parsing from registry-produced authority; require the resolved type at both visual entry points; revalidate stored review bindings on registry loads; thread resolver use through operator/editor/WP10; replace authority shortcuts with test-owned resolver fixtures; add self-consistent forged-manifest and raw-authority regressions; fix the two dependent transport-test doubles; run final mutations/full suite/static gates; preserve and report the unchanged stale evidence inventory and exact WP10 refusal.
- **What the next agent must do:** Independently review the registry trust boundary, private parsing/public authority separation and the QA4 regressions. PM should reconcile the concurrent decision-94 approval record and arrange a genuinely current reviewed authorization/configuration if WP10 is to run. Schedule the planned live requalification only after all in-scope changes are final, before WP12-B3/WP8; keep unavailable live/CI checks explicitly not_run. PM owns integration and Git delivery.
- **What must not be repeated:** Do not treat a parsed or self-consistent typed object as registry authority, bypass revalidation to preserve WP10 reachability, fabricate an approval/entry, rebind old evidence, weaken the coverage or legacy gates, revisit held-out WP13/runs/wp13, read secrets, or count CPU tests as live quality. Do not edit STATUS or commit/push/stash within this assignment.
## Attempt 6 (Astra 3)

### Task brief

- **Task name:** R2 decision-76/78 QA5 stored-bundle revalidation.
- **Responsible role:** Runtime implementer, CPU QA and PM continuity in the main checkout.
- **Task difficulty and assigned model:** Hard; GPT-6 Astra, final escalation under decision 88.
- **Reasoning effort and reason:** High; persisted bytes must cross the complete validation boundary before receiving authority.
- **Preloaded skills:** None.
- **Objective:** Fix QA5 P2 under approved decision 94 without changing QA1-QA4 fixes or WP10 stale refusal.
- **Current status:** REVIEWING; QA5 P2 fixed and final CPU/static gates passed. Brief and configuration impact were recorded before runtime edits.
- **What was already done:** Read all five attempts, QA5, gate/registry/operator and production callers, relevant fixtures and project lessons.
- **Scope and affected files:** Registry bundle decoding and its context argument, operator caller, test-owned bundle fixtures and resolver regressions; task/plan/context/contracts/implementation notes.
- **Expected output:** Strict stored bundle validation, recomputed plan identity, explicit review-only refusals, regression and copied-source mutation evidence.
- **Acceptance criteria:** Both QA5 probes refused by real resolver; genuine current bundle resolves; recomputation/version/coverage mutations each fail tests; full CPU suite, Ruff check/format and configured mypy pass.
- **Constraints and security cautions:** .venv only and project-local TMP/TEMP before every Python command. No installs, network, GPU/cloud, secrets, runs edits, STATUS edits, evidence rebinding, commit/push/stash. Synthetic registries only in tests.
- **What must not be repeated:** No trust in durable declarations, no manufactured approval or production registry entry, no weakening prior guards to preserve historical reachability.

### Configuration impact

None of the model, provider, path, device, resource, concurrency, inference, timeout or lifecycle settings changes. Existing store configuration and profiles remain unchanged. Strict nested decoding, canonical hash equality, version/coverage refusal and validated ledger kinds are mandatory safety/protocol contracts. `resolve_review_bundle` will require the existing `AuditPlanValidationContext` supplied by the operator; it adds no operational default. `CorrectionReviewBundle`, `RequirementLedger` and `AuditPlan` remain the validation sources of truth. No new dependency is required.

### Finding status and evidence

| QA5 finding | Status | Evidence |
|---|---|---|
| P2: declared hashes/kinds bypass validation of the stored plan, ledger version and coverage | FIXED in the working tree; final gates below | `_stored_review_binding` explicitly validates `RequirementLedger`, `AuditPlan` with the existing request context, and `ObservationReconciliation`, then runs the unchanged `CorrectionReviewBundle` integrity validator. The canonical plan hash is computed from the validated plan and bound both to the stored declaration and the authorization replay. Kinds come from the validated ledger. `test_stored_review_qa5_negative_plan_recomputes_hash`, `test_stored_review_legacy_version_never_resolves[v1]`, upgraded/coverage refusals, complete current-bundle control, same-kind and negative-kind internally valid alternate bundles, strict nested-field and gate-integrity tests run through `resolve_authority` with a test-owned in-memory store whose digest/index match the bytes. |

The authority class and visual runtime entry points were not changed in this attempt. QA1-QA4 regressions remain in the full suite. The real review operator passes its existing trusted request context to `resolve_review_bundle`; Gemini and Images Edit still use `for_job_route`, `validate_destination_now` and `resolve_authority`; WP10 still uses `resolve_manifest` before image loading and `resolve_authority` for verification. Production HTTP import's preliminary decoder remains data-only and ends in registry registration. No caller bypass was added.

`CorrectionArtifactKind.REVIEWED_PLAN` contains a post-registration receipt (authorization ID/ETag and route/capability), not a standalone plan payload. The persisted plan documents being compared are the bundle's validated `audit_plan` and the authorization's validated replay; no receipt or evidence is invented to bootstrap resolution.

### Configuration audit

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Decode all stored review content before authority | `CorrectionReviewBundle`, `RequirementLedger`, `AuditPlan`, `ObservationReconciliation`; existing store settings unchanged | Explicit nested decoding before the unchanged gate validator; extra fields refused, ledger hash and reconciliation recomputed by gate | Existing operator bundle format; complete test-owned fixtures; no profile change | `test_stored_review_nested_models_and_bundle_are_strict` (four cases), `test_stored_review_gate_integrity_is_revalidated` (three cases), current-bundle positive control | safety-bound |
| Canonical stored plan identity | `audit_plan` canonical hash, bundle `audit_plan_sha256`, authorization replay provenance | Recompute from the validated plan; compare with stored declaration and authorization binding; never return a declared hash as authority | Existing review bundle and v1/v2 authorization formats | QA5 valid negative plan with stale declaration; internally valid alternate bundles with same/negative kinds; recomputation and authorization-binding mutants | safety-bound |
| Legacy/upgraded ledger cannot execute | `RequirementLedger.contract_version`, `upgraded_from_version` | Existing strict v1 upgrade retained; explicit upgraded/version refusal at resolver before authority | Existing v2 ledger contract; no opt-out/profile | `test_stored_review_legacy_version_never_resolves[v1/upgraded]`; version-check mutant | safety-bound |
| Review-only coverage cannot execute | `RequirementLedger.coverage_verdict` | Requires `CoverageVerdict.TRUSTED`; precise needs_review refusal and gate defense retained | Existing planner coverage settings unchanged | `test_stored_review_coverage_never_resolves`; coverage-check mutant | safety-bound |
| Requirement kinds bound to stored validated ledger | Validated `bundle.ledger.requirements` and authorization replay/visual kinds | Existing ordered equality retained, now derived from typed ledger; inconsistent ledger/plan also fails gate reconciliation | Existing ledger and visual contracts | Ledger-kind tamper with recomputed ledger hash, negative alternate bundle, existing QA4 round trip/kind-tamper checks | safety-bound |
| Request context required during pre-registration resolution | Existing `AuditPlanValidationContext`; prompt and policy hashes | Context hashes must match bundle; `AuditPlan.validate_payload` enforces the actual prompt, references and edit permissions | Operator's existing context; test fixtures pass actual global/placement policies | Existing wrong-context registration refusal, real operator tests, Gemini and Images Edit route tests | safety-bound |
| Wire field names/version and refusal diagnostics | Existing model fields and ledger version `2`; precise hash/version/coverage/context errors | No new setting, fallback, hidden default or dependency | Existing contracts, unchanged profiles | Exact diagnostic assertions in the resolver regressions; unknown nested fields refused | protocol-bound |
| Synthetic store/fixture/mutation values | Tests and `.tmp/astra3/` only | Matching test byte digests, complete typed bundles, copied-source origin assertions | No production entry or approval created | 14 stored-review controls; 3 requested mutants and extra plan-binding mutant | test-only |

No operational setting/default was changed or ignored. Retained field/version strings are protocol-bound; exact equality/refusal guards are safety-bound; test-only values never configure production. Model/provider/path/device/resource/concurrency/quality/timeout/lifecycle values and their profiles are unchanged.

### Commands, mutation evidence and limitations

- Environment: `.venv/Scripts/python.exe`, `.venv` prefix and `.venv/Lib/site-packages/pip/__init__.py` verified; `include-system-site-packages = false`. Pydantic **2.13.5** matches `requirements.txt`; installed `pydantic/main.py::model_validate` accepts `obj`/`context` and returns the validated model, as used by existing repository validators. No installation or external API was introduced. TMP and TEMP are explicitly `.tmp/astra3` immediately before each Python command; mutation children set both to their project-local mutation directory.
- Focused integration: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/unit/test_reviewed_authorizations.py tests/unit/test_visual_composition.py tests/unit/test_gemini_correction_route.py tests/unit/test_openai_images_correction_route.py tests/unit/test_wp10_requalification_script.py tests/unit/test_correction_review_operator.py tests/unit/test_correction_production.py --basetemp=.tmp/astra3/focused3`: **103 passed in 25.20s**. After adding four further parametrized integrity cases, final registry file: **16 passed in 1.05s**, `.tmp/astra3/registry-final.log`.
- Earlier focused runs found partial fixtures that were previously accepted without gate validation: one unresolved-applicability fixture and the two editor route fixtures' missing policy context. The applicability case now asserts the existing gate refusal; route fixtures pass their actual global/placement policy. No production guard, coverage setting, authority-construction rule or timeout was relaxed. First focused run: 2 failed/19 passed; second: 22 failed/63 passed with one thread warning caused by the same fixture context failure; final integration is clean.
- First full run: **3 failed, 4816 passed, 28 skipped, 1 warning in 423.89s (0:07:03)**, `.tmp/astra3/full-final.log`. All three failures were reference-geometry cases using the shared Images Edit registry fixture: their complete reference-bearing plans now correctly require reference scope in the validation context. The fixture now derives that test-only scope from its actual accepted reference evidence, and the helper validates the full context. Production runtime is unchanged. `test_openai_images_correction_route.py`, `test_openai_images_production_and_geometry.py` and `test_reviewed_authorizations.py` then passed **60 tests in 23.41s**, `.tmp/astra3/reference-fixtures.log`. The final full rerun uses fresh `.tmp/astra3/full-final2`.
- Second full run: **1 failed, 4818 passed, 28 skipped, 1 warning in 422.50s (0:07:02)**, `.tmp/astra3/full-final2.log`. The reference-geometry cases passed. The failure was the unchanged `test_capacity_one_exercise_observes_a_real_429_and_derives_evidence`, raising `a concurrent second request was not refused as overloaded`. The traceback does not establish which overload/in-flight predicate failed. Inspection found that its test wrapper releases the held request before the driver samples `thread.is_alive()`; this is a possible timing race, not a confirmed diagnosis of this run. Three isolated fresh-process reproductions passed (**1 passed in 3.43s**, **1 passed in 3.38s**, **1 passed in 3.33s**; `.tmp/astra3/capacity-repeat-{1,2,3}.log`). No runtime/test change, timeout increase, assertion weakening or skip was made for this unrelated failure. A third full run uses `.tmp/astra3/full-final3`; any final pass does not claim this intermittent failure was fixed.
- Copied-source mutation script: `.tmp/astra3/mutations.py`, final copies under `.tmp/astra3/mutations-final/`, aggregate `.tmp/astra3/mutations-final.log`. Unmodified control **14 passed**. Replacing canonical recomputation with the declaration: **1 failed**. Removing the version guard: **2 failed**. Removing the coverage guard: **1 failed**. These three mutations fail the exact diagnostic assertions: gate validation still rejects the first/third, and the independent coverage guard still rejects the second. They do **not** demonstrate authority acceptance after only one redundant guard is removed. The extra authorization-plan equality mutant uses a valid same-kind alternate bundle: **1 failed, DID NOT RAISE**, proving that binding regression detects unintended resolution. All four mutated checks are killed; each process asserts registry, gate and ledger imports originate in its own copied `src`, with `-o pythonpath=<copy>/src`. Production source was never mutated. The initial harness stopped because pytest 9 reports anchored exact-match failures as a compact AssertionError rather than the assumed regex phrase; the final fresh harness asserts the actual diagnostic and exit/summary.
- WP10 read-only probe: `.tmp/astra3/wp10_probe.py`, `.tmp/astra3/wp10-probe.log`; source SQLite opened `mode=ro`, initialization confined to `.tmp/astra3/wp10-registry-copy.sqlite3`. Exact result: **WP10 DOES NOT RESOLVE: stored WP10 authorization refused: authorization is stale for current configuration**. No production registry entry, approval, artifact or config substitution was created.
- Full/static gates are recorded in the final completion subsection below. Linux CI, GPU/cloud inference, human quality review, performance and independent QA after this attempt remain `not_run`.

### Stale list (unchanged; no rebinding)

Read-only `.tmp/codex-tmp/stale_inventory.py` recomputation is retained at `.tmp/astra3/stale.log`. The same ten editor qualification reports remain stale (served capability files bind their companion qualification reports):

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

The three reports still current under their narrower recorded scopes are `qwen-base-1536x1024/qwen21-qualification.json`, `qwen-base-2048/qwen21-qualification.json`, and `qwen-service-1536x1024/qwen21-service-concurrency.json`, all under `runs/r2-wp12b2f/g1-sol3-20260927-2359/`.

WP10 manifest `runs/wp13-vlm-requalification/evidence-manifest.json` is unchanged at SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`. Its same seven implementation mismatches are `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/{audit_service,config,requirement_ledger,requirement_planner,requirement_runtime,visual_composition}.py`; its one profile mismatch is `configs/evaluation/wp10-wp13-final.local.yaml`. No recorded evidence-file hash mismatch was found.

Filename inventory reconfirms **36 planning-evidence, 15 plan-review-bundle and 15 authorization blobs** under `runs/corrections/`. They remain historical, not new approvals or current replay evidence. This change does not broaden any recorded evidence scope or change the stale inventory. No run evidence or profile binding was rewritten.

### Final completion report and gates

- **Work completed / result:** QA5 P2 **FIXED**. Durable review bytes now cross the complete nested-model and gate validation path before authority can be created; canonical plan identity and validated ledger kinds are bound to the authorization. Version/coverage refusals are explicit. No new configuration/setup value is required. Earlier authority-construction, QA1-QA4 and WP10 refusal behavior remains enforced.
- **Final full-suite command:** immediately preceded by `$env:TMP = "$PWD\.tmp\astra3"; $env:TEMP = $env:TMP`, `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/astra3/full-final3`. Exit **0**. Exact final line: **4819 passed, 28 skipped, 1 warning in 421.55s (0:07:01)**. Log: `.tmp/astra3/full-final3.log`. The warning is the existing Starlette/AnyIO deprecation; skips are host/platform/profile limits.
- **Post-suite static gates:** Ruff check and Ruff format `--check` passed against **all 337 repository Python files**, enumerated by Git's tracked and non-ignored untracked `*.py`, `*.pyi`, `*.ipynb` paths. Configured `python -m mypy` passed: **Success: no issues found in 145 source files**. All exit codes **0**. Logs: `.tmp/astra3/{ruff-explicit-final,format-explicit-final,mypy-explicit-final}.log`. TMP/TEMP were reset before every Python invocation. The initial `ruff check .` exited 0 with a directory-access warning; `ruff format --check .` crashed during discovery with `Expected a ruff source file` (exit 101). Explicit file enumeration avoided inaccessible directory traversal and successfully checked the full repository Python scope. No formatter workaround changed source or ignored a Python file in that list.
- **Mutation result:** Requested recomputation/version/coverage mutants **3/3 killed**, with failure counts **1/2/1** and **14 passing controls**; these detect required precise diagnostics while other safety layers continue refusing. Additional authorization-plan equality mutant **killed by DID NOT RAISE**. Import origins for registry/gate/ledger were asserted in every copied-source process. Final runtime and copied control text are identical after newline normalization; the mutation script's Windows text write used CRLF while Ruff keeps the runtime file LF. No runtime changes occurred after mutation.
- **Changed files in this attempt:** `src/image_correction/reviewed_authorizations.py`, `src/image_correction/correction_review_operator.py`; `tests/registry_authority_fixtures.py`, `tests/unit/test_reviewed_authorizations.py`, `tests/unit/test_visual_composition.py`, `tests/unit/test_gemini_correction_route.py`, `tests/unit/test_openai_images_correction_route.py`; this task, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/LESSONS_LEARNED.md`, `implementation-notes.md`, `contracts/README.md`, `docs/note/N042-astra-pipeline-audit-1.md` and its index. Other main-checkout changes predate this attempt. Diagnostic logs, source copies and the read-only WP10 database backup are project-local under `.tmp/astra3/`.
- **Self-review and remaining limitations:** All registry creation/resolution callers were traced, full strict bundle validation is exercised through a real resolver, and the authority class/gate/visual runtime implementations were left unchanged. One unrelated capacity-one test failed in the second full run, passed three isolated runs and passed the final full suite without changes; its possible timing race remains unconfirmed and unfixed. Independent QA, Linux CI, GPU/cloud, visual quality and performance checks are `not_run`. No live evidence is refreshed by these CPU results.
- **Git and protected state:** Main checkout, branch `main`, HEAD `f017e1f32303087788b572305efd8ea05085388f`; no commit, push or stash. `git diff --check -- . ':!.secrets'` passed. `tasks/STATUS.md` was not edited; its recorded SHA-256 remains `e05f012b90428e813708781a9128cd81c128a6d804dd740a5d851fc3191f177b`. AGENTS.md and CLAUDE.md remain byte-identical and unchanged. No install, external network/GPU/cloud use, secret-content read, production registry/approval fabrication or historical evidence rebinding occurred.

### Four-part handoff

- **Current status:** `REVIEWING`; QA5 P2 **FIXED**, full CPU and repository Ruff/configured mypy pass. This is Astra attempt 3, the final attempt under decision 88; independent QA is still required and a failed final acceptance makes the WP `BLOCKED`.
- **What was already done:** Read all attempts/QA5; fully decoded and validated durable bundles; bound canonical plan identity and validated ledger kinds; added QA5, current-bundle and integrity regressions; repaired complete test fixtures and their actual policy/reference context; ran copied-source mutations, unchanged WP10 refusal, stale recomputation, full CPU suite and static gates; recorded failed intermediate runs and the unresolved intermittent-test limitation.
- **What the next agent must do:** Independently review strict nested decoding, bundle integrity, authority binding and exact refusal paths using the Attempt 6 evidence. Keep the unrelated capacity-one intermittent failure visible for a separately scoped diagnosis. PM handles final acceptance/STATUS and Git integration; if accepted, arrange the already planned live requalification only after all source changes are final, with genuinely current configuration and reviewed authorization for WP10.
- **What must not be repeated:** Do not trust declared hashes or typed/parsed objects as review authority, weaken gate/version/coverage/kind checks, synthesize production registry entries or approval, bypass WP10's stale refusal, rebind historical evidence, reopen held-out WP13 or secrets, relabel CPU tests as live quality, widen unrelated timeouts to hide races, edit STATUS, or commit/push/stash in this assignment. Do not claim the three diagnostic mutants demonstrate authority acceptance after a single redundant guard removal.

## Attempt 7 (Astra 4)

### Task brief

- **Task name:** R2 decision-76/78 QA6 full-field durable authorization validation.
- **Responsible role:** Runtime implementer, CPU QA and PM continuity.
- **Task difficulty and assigned model:** Hard; GPT-6 Astra, first extra attempt authorized by decision 99.
- **Reasoning effort and reason:** High; eliminate partial-field validation rather than extend an unchecked allowlist.
- **Preloaded skills:** None.
- **Objective:** Fix QA6 P2 index mismatches and P3 upgrade provenance without changing confirmed QA1-QA5 fixes.
- **Current status:** REVIEWING; brief and configuration impact preceded runtime edits, and final CPU/static gates pass below.
- **What was already done:** Read all attempts and QA6; inspect registry, store registration/read semantics, nested contracts, callers and regression fixtures. Confirm project .venv and installed Pydantic 2.13.5.
- **Scope and affected files:** Authorization codec/index validation and focused tests; task, plan, context, contracts, implementation notes and lessons.
- **Expected output:** Exhaustive field table, shared strict encode/decode validation, complete index comparison, per-field resolver mutants, two copied-source proofs, full/static gates and unchanged WP10/stale evidence.
- **Acceptance criteria:** Every field has a justified verification rule and test; both QA6 probes refuse; no regression in earlier attempts; full CPU suite then Ruff/check-format/configured mypy pass.
- **Constraints and security cautions:** Main checkout; .venv only; project-local TMP/TEMP before every Python command. No installs, external network, GPU/cloud, secrets, STATUS/runs edits, evidence rebinding or Git delivery.
- **What must not be repeated:** No hand-picked subset of index fields, coercion of durable scalar values, raw upgrade-marker assignment, production approval/entry fabrication, or bypass of WP10 stale refusal.

### Configuration impact

None of the model/provider/path/device/resource/concurrency/quality/timeout/lifecycle choices changes. Existing profiles and correction-store limits remain unchanged. Strict v1/v2 wire types, identifier/hash bounds, timestamp awareness, full durable index identity and canonical ETag verification are protocol/safety contracts. ETags must reuse the existing registration formula (SHA-256 of the version-specific authorization prefix followed by the payload SHA-256 digest), never a new formula. Existing `CorrectionAuthorizationRecord` and `ReviewedExecutionAuthorization` fields are the inventory sources; no optional validation switch or operational default will be added.

### Exhaustive durable-field table

Inventory: **12 `CorrectionAuthorizationRecord` fields, 14 `ReviewedExecutionAuthorization` fields, plus the wire-only `schema_version` discriminator**. Each row below has exactly one primary classification. `test_authorization_field_inventory_is_exhaustive` compares the test inventories and wire models to the actual dataclass fields, including the nested support/evidence/reference-image projections. Adding a field without updating the inventory fails the test. There is no index exemption.

Store evidence: `CorrectionJobStore.register_authorization` validates and writes the supplied record, including its creation time; it does not replace that time with a store clock. Its `_authorization_identity` omission of creation time affects idempotency matching, not resolution authority. Registry registration formerly computed the v2 ETag inline as `sha256(b"reviewed-authorization-v2\0" + sha256(payload).digest()).hexdigest()`. `git show HEAD:src/image_correction/reviewed_authorizations.py` confirms the historical v1 formula uses `b"reviewed-authorization-v1\0"`. `_authorization_index` now shares those exact formulas and the complete dataclass projection between registration and loading. It hashes original bytes, not upgraded/reserialized payloads. `read_artifact` verifies stored bytes against durable digest/size; resolution additionally verifies artifact ID/job/kind/digest/size. This is integrity against the durable authority root, not cryptographic authentication against a party able to rewrite every authority source.

| Durable index field | Classification | Exact comparison or verification source |
|---|---|---|
| `authorization_id` | compared | Payload `authorization_id`, via complete expected index record |
| `job_id` | compared | Payload `job_id`; existing job and payload-artifact ownership checks also remain |
| `actor_id` | compared | Payload `actor_id`; existing actor query and durable job owner checks remain |
| `service_id` | compared | Payload `service_id` |
| `capability_id` | compared | Payload `capability_id`; capability binding remains checked against support |
| `request_sha256` | compared | Payload `request_sha256`; durable job request digest also remains checked |
| `review_bundle_sha256` | compared | Payload `review_bundle_sha256`; validated stored review digest also remains checked |
| `config_sha256` | compared | Payload `config_sha256`; current registry config digest is required first |
| `payload_artifact_id` | verified against | Durable artifact inventory for the payload job: exact ID, authorization kind, owner, byte digest and size; `read_artifact` also verifies integrity |
| `etag` | recomputed and verified | Original version-specific registry formula over exact stored payload bytes; lowercase SHA-256 shape required |
| `expires_at` | compared | Payload `expires_at`; aware datetime or null, later than creation, and not expired by registry clock |
| `created_at` | compared | Payload `created_at`; aware finite datetime, prior to any expiry. The store writes this payload creation instant verbatim, so no clock exemption is needed |

Every index field has a one-field mutation through the real resolver, plus an invalid-type case. Named QA6 probes are `test_qa6_index_etag_only_probe_is_refused` and `test_qa6_index_created_at_only_probe_is_refused` (exact one-day change). Other artifact metadata has independent job/kind/size failure tests. Equivalent timezone representations compare as the same instant; this cannot alter authority or deadline ordering.

| Durable payload field | Classification | Exact comparison or verification source |
|---|---|---|
| `authorization_id` | compared | Durable index `authorization_id`; strict `RegistryId` (1-128 characters, existing registry grammar) |
| `actor_id` | compared | Durable index `actor_id` and durable job ownership; same strict identifier bound |
| `job_id` | compared | Durable index `job_id` and stored bundle request ID; same strict identifier bound |
| `request_sha256` | compared | Durable index and durable job request digest; exactly 64 lowercase hexadecimal characters |
| `review_bundle_sha256` | compared | Durable index and validated review artifact digest; same strict SHA-256 bound |
| `config_sha256` | compared | Durable index and current configured registry hash; same strict SHA-256 bound |
| `service_id` | compared | Durable index `service_id`; strict identifier bound |
| `capability_id` | compared | Durable index and support capability identity; strict identifier bound |
| `expires_at` | compared | Durable index; strict aware JSON timestamp or null; creation ordering and resolver clock enforced |
| `support_request` | compared | Exact persisted authorization in `resolve_authority`, with every serialized value covered by recomputed index ETag. Existing bundle checks additionally bind job, canonical plan, source/prompt/config/policy and capability. Strict projected wire schema covers every dataclass field; all nested plan/provenance/capability/policy/evidence/SAM models and byte markers are validated before constructing runtime objects |
| `visual_context` | compared | Exact persisted authorization and validated replay/bundle plan identity, prompt/source/config/provenance, kinds, applicability and knowledge bindings. Strict private parsing model preserves authority separation |
| `audit_context` | compared | Exact persisted authorization; prompt/policy hashes against durable bundle, followed by full context-aware plan validation. Strict nested model forbids unknown fields and coercion |
| `created_at` | compared | Durable index creation instant; strict aware JSON timestamp, valid datetime range and expiry ordering |
| `upgraded_from_version` | intentionally not compared | No independent legacy-provenance source exists for a v2 record. This metadata never grants review authority or bypasses stored current-ledger/bundle validation; `RegistryResolvedReview` contains no upgrade marker. Only literal string `"1"` or absence/null is valid (null preserves existing v2 encoding). V1 forbids the field and derives `"1"` only after strict legacy decoding. A test refreshes test-owned ETag/digest, varies the valid marker and asserts **every resolved authority slot is unchanged**; bogus/stringified numeric values refuse. The marker is still covered by ETag and exact manifest equality |

Wire-only `schema_version`: **compared** with the version selected for the recomputed ETag prefix, and restricted to the two explicit v1/v2 literals. Missing/unknown versions and version-inappropriate fields refuse. The legacy ETag control resolves a test-owned v1 authorization with the original v1 prefix; adding even a null v2 marker to v1 refuses. This does not authorize an old v1 ledger or change WP10 reachability.

### Decoder design and API evidence

Both encoding and decoding cross `_AuthorizationWire` and the same strict nested JSON-validation path. Strict JSON semantics permit actual JSON arrays for declared tuples/frozen sets and string values for declared enums, while refusing scalar coercion, wrong containers and unknown keys recursively. The codec preserves duplicate-key/nonfinite refusal and full context-aware plan/visual validation. Dataclass wire projections enumerate their source fields rather than hand-picking a subset. Bytes require exactly the existing `$correction_bytes_v1` object with a valid Base64 string. Typed runtime evidence dataclasses are constructed only after wire validation, retaining their post-init invariants. Encoding re-enters the same decoder before returning bytes and no longer normalizes a naive datetime into local time.

Locally inspected Pydantic **2.13.5** `type_adapter.py` and `config.py`; verified `model_validate_json(strict=True, extra="forbid", context=...)`, `AwareDatetime`, `BeforeValidator`, `create_model`, and nested dataclass extra-field propagation through actual CPU tests. No external documentation/network or dependency installation was used. The guarded plain `RegistryResolvedReview` class, gate/visual implementations and production callers were not changed.

### Findings and evidence

| Finding | Status | Evidence |
|---|---|---|
| QA6 P2: index mismatches resolve | FIXED | Full dataclass equality against the shared registration projection, with strict index validation and durable artifact checks; all 12 one-field mutations and 12 invalid-type cases refuse. Both named ETag/created_at probes refuse; removing the full comparison makes both fail with `DID NOT RAISE` |
| QA6 P3: raw v2 upgrade marker | FIXED | Shared strict scalar model validates marker/version/type/time/hash/ID/container fields before construction; bogus marker fails bare decode and real resolution with matching test-owned digest/ETag. Removing the strict decoder model makes its regression fail with `DID NOT RAISE` |

- Initial codec run: **15 passed, 1 failed**. The old QA4 forged-payload fixture retained the original ETag; the new guard correctly rejected it before its intended stored-plan check. Updated only that test-owned ETag to match its forged bytes, preserving the earlier exact plan-binding assertion. No production entry or approval was created.
- Initial root/nested regression run: **81 passed**. Expanded route/authority/operator/WP10 slice: **156 passed in 24.48s**. Final authorization slice after additional index-type/artifact/legacy controls: **97 passed in 1.38s** (`.tmp/astra4/focused3.log`). Preliminary configured mypy passes all 145 source files.
- Final copied-source proof: `.tmp/astra4/mutations_final.py`, logs under `.tmp/astra4/mutation-proof-final/`. Unmodified control: **98 passed**. Full-record comparison removed: **2 failed, 96 deselected**. Strict decoder envelope validation bypassed: **1 failed, 97 deselected**. Both mutants are killed by `DID NOT RAISE`, not diagnostic-only mismatch. Registry, visual, gate and ledger import origins were asserted inside each copied `src`, with explicit `-o pythonpath=<copy>/src`; original source remained unchanged. One pytest assertion-rewrite warning appears because the runner imports modules before pytest to prove origin; control exits 0.
- Final-code WP10 probe: `.tmp/astra4/wp10_probe_final.py` and `.tmp/astra4/wp10-probe-final.log`; original SQLite opened `mode=ro`, backup/initialization only in `.tmp/astra4/wp10-registry-final.sqlite3`. Exact result: **WP10 DOES NOT RESOLVE: stored WP10 authorization refused: authorization is stale for current configuration**. No config substitution or evidence rebinding.

### Configuration audit

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Full index identity | Existing `CorrectionAuthorizationRecord` and payload schema; no optional setting | Store validator plus exhaustive expected-record equality | Existing v1/v2 registry records, unchanged profiles | All 12 index field mutants; named QA6 ETag/creation probes; copied-source comparison removal | safety-bound |
| ETag version/domain and exact bytes | Existing registry v1/v2 registration semantics | Recompute original SHA-256 prefix-plus-digest formula; no new formula | Existing v1/v2 authorization protocol | V1 exact-byte ETag positive control, v2 round trip and ETag-only failure | protocol-bound |
| Durable artifact ownership and integrity | Existing correction store paths/limits; no values changed | Inventory ID/job/kind/digest/size and store read integrity | Existing correction profiles and test-owned store | Job/kind/size metadata mutants and payload artifact ID mutant | safety-bound |
| Identifier and digest bounds | Existing `RegistryId`, `Sha256Digest` contracts | Strict strings, 1-128 registry grammar and 64 lowercase hex | Existing durable protocol; no deployment profile change | Per-root invalid IDs/hashes, nested provenance hash and support ID failures | protocol-bound |
| Creation/expiry timestamps | Existing authorization fields, store validation and resolver clock | Aware datetimes, valid range, expiry after creation and not expired | Existing manifests; no new clock/default | Naive/numeric/malformed/out-of-range/expiry-order failures, offset-equivalent positive control and creation-only mismatch | safety-bound |
| Version and upgrade marker | Existing authorization v1/v2 discriminator and optional metadata | Explicit enum, v1 marker refusal, v2 string `"1"` or null/absent; no raw assignment | Existing manifests including legacy decode | QA6 bogus-marker probe; valid-marker authority-invariance cases and wrong-version null refusal; decoder mutant | protocol-bound |
| Nested payload fields and containers | Existing support/evidence/reference-image dataclasses, audit/visual/plan/provenance/capability models | Strict JSON model validation, forbidden extras, exact byte marker; runtime post-init checks retained | Existing reviewed-authorization codec, unchanged profiles | Root/nested container, enum, bool, numeric-string, unknown-key and malformed-byte failures; inventory growth guard | protocol-bound |
| Shared encode/decode gate | Existing public codec boundary | Encoder must complete the same strict validation as decoder | Existing operator/import paths | Encoder rejects invalid marker, naive creation time and uppercase hash; existing route/operator tests | safety-bound |
| Fixture/mutation paths and values | `.tmp/astra4/` and test-owned stores only | Explicit local TMP/TEMP, fresh basetemps, copied imports | CPU tests only | 98 final controls and both killed mutants | test-only |

No new operational setting, material default, dependency, profile or opt-out is introduced. Existing model/provider/endpoint/device/topology/dtype/memory/concurrency/batch/geometry/inference/retry/timeout/lifecycle values are unchanged. Field names, byte marker, version prefixes and allowed upgrade literal are protocol-bound; full equality and refusal invariants are safety-bound. No changed literal is unclassified.

### Stale list (unchanged; no rebinding)

Read-only recomputation `.tmp/astra4/stale.log` retains exactly ten stale editor qualification reports (served capability files bind their qualification companions):

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

The three reports still current under their narrower scopes are `qwen-base-1536x1024/qwen21-qualification.json`, `qwen-base-2048/qwen21-qualification.json` and `qwen-service-1536x1024/qwen21-service-concurrency.json`, all under `runs/r2-wp12b2f/g1-sol3-20260927-2359/`.

WP10 `runs/wp13-vlm-requalification/evidence-manifest.json` remains SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`, with the same seven implementation mismatches: `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/{audit_service,config,requirement_ledger,requirement_planner,requirement_runtime,visual_composition}.py`. The one profile mismatch remains `configs/evaluation/wp10-wp13-final.local.yaml`. No recorded evidence digest mismatch exists. Its profile still differs from the approved run threshold; this task did not alter the profile or evade stale refusal.

Filename inventory again returns **36 planning-evidence / 15 plan-review-bundle / 15 authorization blobs** under `runs/corrections/`. QA6's confirmed facts remain applicable because those bytes and ledger upgrade logic are unchanged: all 51 stored v1 ledgers change hash on marked upgrade, and all 15 authorizations are v1. These are historical records, not fresh approvals or current replay evidence. The read-only binding checker on dev/private/native-mask/C06 profiles returns **35 OK, zero mismatches**, logged in `.tmp/astra4/bindings.log`. Matching report-file hashes do not refresh stale implementation evidence.

### Final completion report and gates

- **Work completed / result:** QA6 P2 **FIXED** and P3 **FIXED** in the main working tree. Registration/loading share the complete index projection; all 12 index fields and every payload field have an explicit verification rule, strict shape validation and real-resolver regression. Encoding and decoding share strict scalar/nested validation. All QA1-QA5 guards and production caller boundaries remain unchanged. No new configuration/setup value is required.
- **Final focused result:** **98 passed in 1.37s** in `.tmp/astra4/focused-final.log`. Self-review restored the exact prompt/provenance digest check previously supplied by the replay importer; its regression is included. The initial full run, collected before this final check/test, passed **4900 passed, 28 skipped, 1 warning in 423.91s**; it is preliminary evidence only. A fresh full run below covers the final code and test.
- **Final full-suite command:** immediately preceded by `$env:TMP = "$PWD\.tmp\astra4"; $env:TEMP = $env:TMP`, `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/astra4/full-final2`. Exit **0**. Exact final line: **4901 passed, 28 skipped, 1 warning in 423.50s (0:07:03)**. Log: `.tmp/astra4/full-final2.log`. The warning is the existing Starlette/AnyIO deprecation; skips are host/platform/profile limits.
- **Post-suite static gates, in order:** `.venv\Scripts\python.exe -m ruff check <all repository Python files>`: **All checks passed**; `-m ruff format --check <same files>`: **337 files already formatted**; configured `-m mypy`: **Success: no issues found in 145 source files**. All exit codes **0**. Repository Python scope was Git's tracked/non-ignored untracked `*.py`, `*.pyi`, `*.ipynb` paths, deduplicated. Git enumeration emitted a directory-access warning for the protected secrets directory; no secret contents were read or included in the Python list. Static tools ran on the explicit 337-file list. Logs: `.tmp/astra4/{ruff-final,format-final,mypy-final}.log`. TMP/TEMP were reset immediately before each Python invocation.
- **Final mutation result:** **2/2 requested mutants killed by DID NOT RAISE**, with **98 passing controls**, failure counts **2/1** and verified registry/visual/gate/ledger imports from each copied source tree. `.tmp/astra4/mutations-final.log` records the summary. Final runtime file and copied control are byte-identical at SHA-256 `3464ecb448c28d3b53b531fa690f6414a7311fe15120cb18b82725f9efcea1c3`. No runtime edit followed this proof.
- **WP10 and retained evidence:** Final-code read-only probe still returns `stored WP10 authorization refused: authorization is stale for current configuration`. The exact ten stale editor reports, three narrower current reports, seven WP10 implementation mismatches, one profile mismatch, 36/15/15 historical blobs and 35 matching file bindings are unchanged. No evidence was rebound, no retained run was modified, and no production registry entry or approval was fabricated.
- **Changed files in this attempt:** `src/image_correction/reviewed_authorizations.py`, `tests/unit/test_reviewed_authorizations.py`; this task, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/LESSONS_LEARNED.md`, `implementation-notes.md`, `contracts/README.md`, `docs/note/N042-astra-pipeline-audit-1.md` and its index. All other main-checkout changes predate this attempt. Diagnostic logs, mutation sources and SQLite backups are project-local under `.tmp/astra4/`.
- **Self-review / remaining limits:** Checked both scalar and nested validation, preserved replay prompt/provenance semantics, traced every production resolver caller and verified metadata cannot widen resolved authority. Independent QA after Attempt 7, Linux CI, GPU/cloud inference, visual quality and performance remain **not_run**. The earlier unrelated capacity-one intermittent test remains an unconfirmed/unfixed historical risk; both full runs here passed without touching that test or widening any timeout. CPU results do not refresh live evidence or authenticate against a party able to rewrite the complete durable authority root.
- **Git / protected state:** Main checkout, branch `main`, HEAD `f017e1f32303087788b572305efd8ea05085388f`; no commit, push or stash. `git diff --check -- . ':!.secrets'` passes. STATUS was not edited; its initial/final SHA-256 is `9f11187273d3a602fc054d4e77c5bbb94a595f52545e17f0909a1d1f8b82aa46`. AGENTS.md and CLAUDE.md remain unchanged and byte-identical. No installs, external network, GPU/cloud or secret-content access occurred.
- **Process check:** All launched command sessions completed; no development service was launched outside the CPU tests. An optional final CIM process inventory returned `Access denied`, so no machine-wide process-cleanliness claim is made from that inspection.

### Four-part handoff

- **Current status:** `REVIEWING`; Attempt 7 (Astra 4), first of the two extra decision-99 attempts. QA6 P2/P3 **FIXED**, final full CPU/Ruff/format/configured mypy pass, both requested copied-source mutants killed. Independent acceptance is pending; this is not a live-quality release.
- **What was already done:** Read all attempts/QA6, traced store ETag/time semantics, enumerated every index/payload field, implemented shared complete-index reconstruction and strict encode/decode validation, added exhaustive field/type/nested/legacy/metadata-invariance cases and named QA6 probes, restored the old exact prompt-hash check during self-review, ran final mutation/full/static gates, confirmed unchanged WP10 refusal and stale inventory, and updated the contract/research/context/handoff documentation.
- **What the next agent must do:** Independently inspect the complete field table, shared index projection and strict nested codec; reproduce the named QA6 probes and confirm QA1-QA5 fixes remain. PM owns acceptance, STATUS and Git integration. Keep prior intermittent-test and unavailable Linux/live-quality evidence explicit. Arrange any genuine current WP10 authorization/configuration and planned live requalification only after source changes are final and separately authorized.
- **What must not be repeated:** Do not return to partial index tuples, raw/coercive payload assignments, or treat parsed objects/upgrade metadata as authority. Do not weaken existing ledger/bundle/kind/authority guards or bypass WP10 stale refusal; fabricate production entries/approvals; rebind historical evidence; reopen held-out WP13/runs/wp13 or secrets; relax unrelated timeouts; edit STATUS; or commit/push/stash within this task. Do not present CPU tests as live correction quality or this self-review as independent QA.

## Attempt 8 (Astra 5)

### Task brief

- **Task name:** R2 decision-76/78 QA7 cross-artifact authority bindings, final decision-99 attempt.
- **Responsible role:** Runtime implementer, CPU QA and continuity owner; main checkout.
- **Task difficulty and assigned model:** Hard; GPT-6 Astra, escalation 5.
- **Reasoning effort and reason:** High; inventory independent evidence before granting authority.
- **Preloaded skills:** None.
- **Objective:** Refuse inconsistent source/request/review/support/reference evidence before producing RegistryResolvedReview, retaining Attempts 1-7.
- **Current status:** REVIEWING; configuration impact preceded runtime edits; final CPU/static gates passed below.
- **What was already done:** Read prior attempts, QA7 and lessons; inspect registry/store, request submission/recovery, operator, support assembly and destination contracts.
- **Scope and affected files:** reviewed_authorizations.py, synthetic resolver fixtures/tests, this task, plan/context/contracts and implementation notes.
- **Expected output:** Cross-artifact field table, real-resolver mutants and positive control, copied-source proof, full/static gates and stale handoff.
- **Acceptance criteria:** Named QA7 probes refuse with consistent test-owned digests/index; all bound rows checked at resolution; unbound rows justified and tested; both guard-removal mutants killed; full CPU then Ruff/format/configured mypy.
- **Constraints and security cautions:** .venv only; project-local TMP/TEMP before every Python command. No installs/network/GPU/cloud/secrets, runs or STATUS edits, evidence rebinding, commit/push/stash. Only tests create synthetic approvals.
- **What must not be repeated:** Declared hashes are not byte identity; support-assembly refusal is too late for an independently available durable binding. No further attempt if this one fails: hand back BLOCKED.

### Configuration impact

No operational setting or profile changes. Existing SupportAssemblyRequest.max_image_pixels bounds header validation; the stored request declares dimensions. Existing request hashing protocol, CorrectionReviewBundle, support evidence, frozen reference bundle and registry config digest are the sources of truth. Cross-artifact equality, recomputation and fail-closed missing/ambiguous evidence are mandatory safety contracts, not configurable options. Models/providers/paths/devices/resources/concurrency/inference/timeouts/lifecycle remain unchanged. SAM response content is produced after resolution; its provenance/response/candidate checks remain mandatory before support can be authorized. No dependency or material default is added.

### Cross-artifact binding table

Scope: every field exposed by the resolved token, and every nested authorization field used to derive or exercise that token. The durable index/payload inventory from Attempt 7 is retained unchanged; its 12 field mutants and strict codec tests still run. `test_cross_artifact_inventory_covers_every_support_evidence_and_reference_field` additionally inventories all support/evidence/reference-image/candidate dataclass fields, every reference-binding field, all visual/context/provenance fields and the authorization envelope. The new tests are in `tests/unit/test_reviewed_authorization_bindings.py` unless otherwise named. All refusal probes use the real registry and a test-owned store. Artifact SHA-256/size and authorization ETag/index follow mutated bytes. Request-counterpart probes additionally refresh the submission digest in the job and authorization, so a stale outer digest cannot hide the cross-artifact defect.

The resolved token still contains exactly `actor_id`, `audit_plan_sha256`, `config_sha256`, `job_id`, `review_bundle_sha256`. It grants review-plan identity, not editor capability, SAM masks, cloud consent or successful support assembly. A complete rewrite of the durable authority root is outside decision 94's integrity boundary. Fields with no independent durable counterpart remain part of the exact registered authorization: changing a caller's object without changing that registration is always refused. The exclusions below do not exempt any Attempt 7 index or codec field.

| Field / counterpart | Binding rule before token creation | Regression evidence |
|---|---|---|
| Resolved `actor_id`; authorization owner | **compared** with durable job owner, queried actor and complete index/payload | `test_root_identity_mismatch_with_matching_index_is_refused[actor_id]`; all 12 prior index mutants |
| Resolved `job_id`; support `job_id` | **compared** with job, authorization, bundle `request_id`, stored request `request_id` and artifact ownership | Nested support job mutant; request ID mutant; prior job-index mutant |
| Resolved `audit_plan_sha256`; replay plan/provenance | **recomputed from bytes and compared**: explicitly context-validate stored plan, canonicalize and hash it; compare declaration and replay's independently canonicalized plan | QA5 negative-plan probe, same-kind/negative alternate bundle tests, nested plan-digest mutant |
| Resolved `review_bundle_sha256`; authorization bundle digest | **recomputed from bytes and compared** by store integrity read, then compared with authorization and index; full ledger/plan/reconciliation validation retained | Prior bundle-hash/index, nested gate integrity and QA5 tests; current-bundle control |
| Resolved/config/provenance/visual `config_sha256` | **compared** with current registry digest, full index and each copy | Root config mutant, nested provenance/visual config mutants, support-evidence config mutant; WP10 stale refusal |
| `request_sha256` | **recomputed from bytes and compared** using original `correction-request-v1\0` formula over exact stored request bytes, source byte digest and optional reference-bundle byte digest; compare durable job and full authorization index | Three exact-byte mutants including whitespace-only request change; root request-digest mutant |
| Support `source_bytes` | **recomputed from bytes and compared** with reviewed bundle `source_sha256`, before token construction | Named `test_qa7_swapped_valid_png_with_refreshed_digest_and_etag_is_refused`; copied guard-removal mutant |
| Stored source artifact bytes | **recomputed from bytes and compared** with request/bundle source digest and original submission hash; validate media/header | Durable source swap with refreshed submission digest; exact source-byte submission mutant |
| Support `source_image_id` | **compared** with retained bundle ID, and support-evidence ID; bundle ID independently compared with stored request ID | Named `test_qa7_stored_bundle_source_image_id_with_refreshed_digests_is_refused`; support/evidence coordinated-ID test and copied comparison-removal mutant |
| Request/bundle/replay/visual `source_sha256` | **compared** across all declarations only after source-byte recomputation | Request hash mutant, nested replay/visual source mutants, evidence source mutant |
| Source width and height | **compared**: image header read from actual bytes versus stored request `source_size.width/height`; support header checked under its pixel budget | Separate width/height mutants; max-pixel failure at 63 for 8x8 source |
| Source media type | **compared**: encoded header versus durable source artifact media type | Durable media-type mutation (PNG bytes declared JPEG) |
| Request/source/reference artifact identity, job, digest, size, cardinality | **recomputed from bytes and compared** with durable inventory, exact owner and singleton kind. Required request/source absence or duplicates refuse; reference absence has the original empty-byte hash semantics | Missing request/source, duplicate source, all three submission-byte mutants; prior authorization-artifact metadata tests |
| Original prompt text/hash in request, audit context, visual context, ledger and replay | **recomputed from bytes and compared**: SHA-256 of exact UTF-8 text; stored bundle/ledger hashes, replay provenance and visual text must agree | Request original-prompt mutant; nested audit/visual prompt/hash mutants; retained exact prompt/provenance decoder regression |
| Schema 0.6 original prompt ID | **compared** with bundle/ledger `original_prompt_id`; request model separately validates prompt evidence | `test_reference_bundle_and_prompt_id_bind_independent_durable_sources[original_prompt_id]` |
| Policy and `policy_sha256` | **recomputed from bytes and compared** using existing canonical policy hash for stored request, audit context, support and review; support evidence compared to that hash | Request and support/audit policy mutants; evidence policy-hash mutant |
| Ledger version, coverage, canonical digest and reconciliation | **recomputed from bytes and compared** through existing strict ledger/plan/reconciliation gate; legacy/upgraded and untrusted coverage still refuse | Retained QA5 legacy/coverage/gate tests and A01 regression |
| Reference bundle ID, snapshot and canonical hash | **recomputed from bytes and compared** by frozen-bundle integrity validation and schema 0.6 request identity; exact bytes also enter submission digest | Separate request bundle-ID/snapshot/hash mutants with refreshed outer digests |
| Reference bundle `ledger_id` | **compared** with the validated reviewed ledger ID | Separate valid rehashed frozen-bundle ledger-ID mutant |
| Reference bundle `ledger_sha256` | **recomputed from bytes and compared** with the complete validated ledger using existing reference-bundle canonicalization. This protocol includes planner attempts, unlike `RequirementLedger.sha256`; the two formulas are deliberately not conflated | Separate valid rehashed frozen-bundle ledger-hash mutant; genuine reference fixture resolves |
| `expires_at` and reference-rights expiry | **compared** with index/payload and resolver clock; authorization cannot outlive frozen destination expiry. A shorter authorization is restrictive. Bundle validates entry rights expiry against its own expiry | Reference expiry extension mutant; prior aware-time/index/expired tests |
| Plan reference IDs/requirement scope | **compared** with frozen destination entries, audit `reference_ids` and `reference_requirement_allowlist`; exact maps/sets, no extra right | Separate reference IDs and requirement-allowlist mutants; earlier multi-requirement scope test |
| Reference `binding_id` | **compared** with frozen destination entry and evaluated binding; duplicate keys refuse | `test_each_reference_destination_field_is_bound[binding_id]`; duplicate-binding mutant |
| Reference `requirement_id` | **compared** with frozen entry/evaluated binding and reviewed edit scope | Same table test `[requirement_id]` |
| Reference `reference_asset_id` | **compared** across frozen destination, binding, image dictionary key and image evidence; exact image key set | Binding asset mutant, image asset mutant, extra-image mutant |
| Reference `reference_version_id` | **compared** with frozen destination entry | Table test `[reference_version_id]` |
| Reference `reference_sha256` and `data` | **recomputed from bytes and compared**: actual reference image SHA-256 must equal frozen entry digest; binding declaration must also match | Binding digest mutant and different-valid-reference-PNG mutant |
| Reference `reference_role` | **compared** with frozen entry | Table test `[reference_role]` |
| Reference `binding_strength` | **compared** with frozen entry | Table test `[binding_strength]` |
| Reference `allowed_transfers` | **compared** with frozen entry | Table test `[allowed_transfers]` |
| Reference `decision` | **compared** with durable evaluated destination binding | Table test `[decision]` |
| Reference `prohibited_transfers` | **compared** with durable evaluated binding | Table test `[prohibited_transfers]` |
| Reference `reason_codes` | **compared** with durable evaluated binding | Table test `[reason_codes]` |
| Reference `matched_facts` | **compared** with durable evaluated binding | Table test `[matched_facts]` |
| Reference `conflicting_facts` | **compared** with durable evaluated binding | Table test `[conflicting_facts]` |
| Reference `unknown_facts` | **compared** with durable evaluated binding | Table test `[unknown_facts]` |
| Reference `retrieval_scores` | **compared** with durable evaluated binding | Table test `[retrieval_scores]` |
| Reference image `image_id` | **intentionally not bound** to an independent source: frozen references identify asset/version/digest, not this transport label. Asset identity and bytes remain bound; changing the label cannot authorize a different image or transfer | Nonpermission `[reference_image_id]`: transient change refuses; consistently stored label change leaves every token slot unchanged |
| Local versus cloud destination | **compared** with stored local projection during resolution; **intentionally not bound** to a cloud projection until the actual route is known. Token has no cloud permission. Current route calls `validate_destination_now` with its actual projection before support/transport; cloud cannot widen local rights | Full 15-field destination matrix; retained `test_cloud_rights_failure_stops_before_support_secret_and_ledger` |
| Support evidence `plan_sha256` | **compared** with canonical stored plan | Evidence table `[plan_sha256]` |
| Support evidence `source_image_id` | **compared** with bound support ID | Evidence table `[source_image_id]` |
| Support evidence `source_sha256` | **compared** with byte-bound source hash | Evidence table `[source_sha256]` |
| Support evidence `config_sha256` | **compared** with current authorization/registry config hash | Evidence table `[config_sha256]` |
| Support evidence `policy_sha256` | **compared** with canonical reviewed policy hash | Evidence table `[policy_sha256]` |
| Support evidence `reviewed_by` | **compared** with replay reviewer. Actor and reviewer are different roles and are not equated | Evidence table `[reviewed_by]` |
| `approved_placement_region_ids` | **compared** as an exact set against reviewed placement regions | Extra-placement mutant and missing actual placement approval; valid placement control |
| `approved_global_region_ids` | **compared** as an exact set against reviewed global regions | Extra-global mutant and missing actual global approval; valid global control |
| `accepted_candidates` region keys | **compared**: every key must be a reviewed EXISTING ONE/ROI region. Missing approval narrows support and remains a support-stage review refusal; extra/unrelated region refuses at resolution | Extra-region mutant; future-SAM `[missing_candidate]` proves no edit request |
| Candidate `candidate_id`, `sam_response_sha256` | **intentionally not bound** to a response during resolution: no SAM response artifact exists in this durable store protocol. These are the original stored human selection, not evidence that SAM has run. Support hashes the actual complete response and requires candidate-ID equality before selecting any mask; token alone cannot select it | Separate candidate-ID/response-hash mutants resolve identical token slots but both produce `NEEDS_REVIEW` with no edit request against the actual synthetic SAM response |
| `expected_sam_provenance` (backend/repository/revision/Transformers/device/dtype) | **intentionally not bound** to an absent future response. Strict schema pins backend/repository/revision/version; device/dtype are compared with the real response before mask permission. Absence also stops support | Future-SAM device, dtype and missing-provenance mutants yield review/no edit request; earlier SAM provenance/hash and A03 tests retained |
| `protected_masks`, `protected_evidence_complete` | **intentionally not bound** to a second durable mask artifact: these are reviewed support evidence in the registered payload. They are not token permissions. Actual masks must decode and constrain support; false completeness/invalid masks cannot authorize an edit | Separate future-protection mutants preserve token slots but yield review/no edit request; original exact registered manifest comparison retained |
| Support evidence `evidence_id` | **intentionally not bound** to an independent record: diagnostic identity only, no second evidence registry or matching semantic field | Nonpermission evidence-ID test preserves every token slot; transient tamper refuses |
| Support evidence/visual/provenance `reviewed`, `frozen` | **compared** with required true safety invariants in strict runtime models; false is never upgraded to approval | Visual false mutants; retained support/replay model/strict codec tests |
| Visual `plan_id`, `plan_sha256`, prompt revision, provider/model IDs | **compared** with replay provenance; canonical plan hash independently bound to review | Individual nested visual mutants; prior alternate-plan and authority tests |
| Replay planner model/evidence source when bundle has Qwen receipt | **compared** with receipt model and `qwen_live` source. Receipt request/source/prompt/plan fields remain checked by bundle gate | Valid receipt control then separate model/source mutants, including self-consistent Luna-labelled payload |
| Replay `plan_id`, `replay_id`, reviewer/provider/model/evidence-source labels without a receipt | **intentionally not bound** to invented external records. These are stored review provenance; no separate durable audit receipt exists in replay fixtures. All duplicated visual/evidence fields must agree, strict simulation identity applies, and canonical reviewed plan cannot change. Ledger extraction-attempt provider IDs describe a different stage, not the audit model | Replay-ID metadata invariance and exact registered-payload refusal; per-visual-ID and support-reviewer mutants; strict replay identity tests |
| Visual `requirement_kinds`, `reviewed_requirement_kinds` | **compared** with validated replay plan and stored validated ledger, preserving exact ordering | Separate nested kind mutants, QA3-QA6 forgeries and retained A08 mapping tests |
| Visual `inapplicable_requirement_ids` | **compared** with NOT_APPLICABLE requirements in reviewed plan | Nested applicability mutant |
| Visual `applicable_knowledge` | **compared** with APPLIED knowledge decisions in reviewed plan | Nested knowledge mutant |
| Audit `knowledge_candidate_ids`, `approved_standard_sources` | **compared** through full context-aware plan validation: exact candidate decisions, namespace/source evidence and approved-standard scope | Context metadata probes inject candidates/standards with refreshed digest/ETag and real resolver refuses |
| Audit `user_selection_sources`, `system_default_sources` | **intentionally not bound** as maps to request `user_selections`: request values are opaque JSON, not the normalized application source registry. Referenced source IDs/spans are context-validated against the immutable stored plan; extra unreferenced entries cannot change its canonical hash or support scope | Unused-source metadata variants preserve every token slot and exact plan; transient tamper refuses |
| `capability_id` | **compared** with full index/payload and support capabilities | Root capability and nested support capability mutants; prior index mutant |
| `service_id` | **compared** with full durable route index. **Intentionally not bound** to a guessed request profile or model filename: those are not service IDs. The review token contains no service permission; actual execution requires the selected configured route, exact capabilities and current destination check | Prior service-index mutant; consistent service-label test preserves token slots; transient change refuses; route identity/capability regression suite |
| Full `capabilities` (provider/model/runtime, mask/reference/canvas/concurrency evidence) | **compared** with its typed contract and capability ID at resolution. **Intentionally not bound** to a nonexistent capability snapshot in request/bundle: actual route verifies the complete capability object against its configured and qualified capability before execution. Config SHA is independently current | Retained real editor-route capability mismatch tests and strict nested capability codec; new capability-ID mutant |
| `editor_seed` | **intentionally not bound** to request/job/bundle: those schemas have no seed. Stored reviewed support is its only durable source; seed affects candidate generation, not permission. Original registration equality remains mandatory; support passes the chosen seed into the edit request | Nonpermission seed change preserves token slots and transient tamper refuses; retained support test checks non-default seed `987654321` and exact mask |
| `max_image_pixels` | **compared** with actual header dimensions as an enforced bound. **Intentionally not bound** to an unavailable settings snapshot in the hash-only registry: stored reviewed support supplies the limit, and actual route uses current settings | 63-pixel failure, non-default 128 control/invariant test; transient change refuses |
| `sam_timeout_seconds`, `deadline_monotonic` | **intentionally not bound** to wall-clock job timestamps: timeout is a bound, monotonic deadline is a different clock domain and runtime replaces it for the actual attempt. Neither grants mask/region rights | Non-default timeout/deadline controls preserve token slots, transient tamper refuses; retained support deadline/cancellation tests |
| `created_at`, `authorization_id`, `upgraded_from_version`, wire version | **compared** by unchanged exhaustive Attempt 7 index/codec (upgrade marker has no independent provenance counterpart and remains non-authoritative) | All 12 index mutants, strict marker/version/timestamp probes, all-slot marker invariance and authority non-constructibility |
| Stored request enhanced prompt, user selections, provider profile, output directory, upstream metadata | **intentionally not bound** to unrelated authority fields: none is an authoritative reviewed-plan replacement or service/seed setting. Exact original request bytes remain in submission digest; a consistently new metadata value cannot alter bound original prompt, source, policy, plan or region rights | Five metadata variants with refreshed submission/job/index digest preserve every token slot; exact-byte request hash mutant proves unrefreshed changes refuse |

The source-bytes comparison is deliberately separate from header checking: it hashes support bytes exactly once against reviewed source identity; header checking validates dimensions/type/budget. The copied-source proof therefore tests loss of the byte binding itself rather than a diagnostic changed by redundant hash guards. The source-ID proof changes support and its evidence together, leaving the stored request/review fixed; it proves the independent comparison, not an internal self-consistency check.

### Implementation and local API evidence

Only `reviewed_authorizations.py` changes runtime behavior. `_stored_review_binding` retains source ID and validated ledger identity and binds actual stored request/source/reference artifacts before either resolver creates a token. `_validate_review_binding` hashes support bytes, compares source ID and optional Qwen receipt provenance, then checks evidence, region scope, dimensions and frozen destinations. The reference encoder now handles `ReferenceImageEvidence` explicitly through its existing dataclass field projection; it still re-enters the shared strict decoder. No authority constructor, visual entry point or caller bypass changed.

Inspected the existing local `CorrectionRuntime.submit` and operator `_request_hash` for exact byte-domain hashing; `reference_bundles._digest`/`build_frozen_reference_bundle` for the complete-ledger hash (distinct from the review ledger hash excluding attempts); `image_headers` for bounded header inspection; and `bind_schema_06_request` for expiry, identities and local/cloud projections. Reused those installed project APIs. Pydantic 2.13.5 strict JSON methods and PIL-backed image-header behavior were exercised by the CPU fixtures. No external library/version/dependency or network lookup was introduced.

### Finding status and evidence so far

- QA7 P2: implemented, named probes refuse in the real resolver with refreshed test-owned artifact digests and ETags. Genuine current bundle and reference-bearing bundle controls resolve. Full/static results below determine final completion.
- First existing integration slice: 119 passed. Expanded integration slice: 265 passed in 33.19s. Final registry/cross-artifact slice: 213 passed in 2.65s (`.tmp/astra5/bindings7.log`).
- Fixture development failures were kept separate: initial 31 pass/37 fail arose from a SINGLE reference helper declaring a four-reference limit and from reserializing unchanged review JSON in token-invariance assertions. After correcting those test fixtures, the actual reference encoder gap became visible and was fixed. Later two metadata probes correctly hit existing context validation and now assert refusal through refreshed raw store bytes. No runtime guard was weakened to satisfy fixtures.
- Copied-source proof `.tmp/astra5/mutations.py`, logs `.tmp/astra5/mutation-proof/*/result.log`: unmodified control **213 passed**; removing only source-byte recomputation **1 failed, 212 deselected**; removing only source-ID comparison **1 failed, 212 deselected**. **2/2 killed by DID NOT RAISE**. Registry/visual/gate/ledger imports assert their copied origins; `-o pythonpath=<copy>/src`; original runtime source unchanged. The proof's one assertion-rewrite warning comes from importing modules before pytest to verify origin.

### Configuration audit

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Support source bytes and source ID | Existing SupportAssemblyRequest / CorrectionReviewBundle | SHA-256 actual bytes; exact reviewed ID equality | Existing manifests, no profile changes | Two named QA7 probes, coordinated source/evidence ID case, both copied mutants | safety-bound |
| Durable submission identity | Existing correction request/source/reference artifacts and job digest | Original exact-byte `correction-request-v1` formula, validated metadata and singleton artifacts | Existing correction store profiles | Three exact-byte digest mutants; refreshed request/source and missing/duplicate artifact cases | protocol-bound |
| Source geometry/media and pixel bound | Stored request source_size; SupportAssemblyRequest.max_image_pixels from correction.service.max_image_pixels | Bounded lazy header read; compare actual dimensions/media; support pixel ceiling enforced | Existing profiles; synthetic 8x8 fixture | Width/height/media mutants; 63 failure and 128 non-default control | configurable |
| Prompt/source/policy/request cross-bindings | Existing request schema 0.5/0.6 and stored bundle/ledger | Strict request model, no duplicate/nonfinite JSON, original text hash, source ID/hash, policy canonical hash, request ID equality | Existing correction request protocol | Per-request and nested context/provenance/visual mutants; root actor/request/config checks | safety-bound |
| Frozen reference bundle identity and ledger | Existing reference_bundle_v1 and schema 0.6 request | Canonical bundle identity; complete-ledger reference digest and ledger ID; no guessed hash formula | Existing frozen reference contract; positive reference store | Separate ID/snapshot/hash/ledger-ID/ledger-hash/prompt-ID mutants | protocol-bound |
| Reference destination transfer fields and exact image set | Existing BoundReferenceContext, ReferenceBinding and SupportAssemblyEvidence | All 15 fields compared; duplicate bindings/extra images refused; actual reference bytes hashed | Existing local/cloud projections; route cloud validation retained | Fifteen-field matrix, valid altered PNG, image-ID/key/extra/duplicate/scope tests and existing cloud-rights route test | safety-bound |
| Authorization/reference expiry | Existing expires_at fields and injected registry clock | Existing index/time checks plus authorization expiry cannot exceed durable destination validity | Existing manifests, no new idle/deadline default | One-hour expiry extension fails; existing non-default clock/expiry tests | safety-bound |
| Support evidence identities | Existing evidence plan/source/config/policy hashes and reviewer | Exact equality with independently validated review/provenance | Existing support evidence contract | Six one-field identity/reviewer mutants | safety-bound |
| Placement/global/candidate region scope | Existing reviewed AuditPlan regions/selection and support approval sets | Exact placement/global sets; candidate keys restricted to reviewed ONE/ROI existing regions; missing candidate never grants support | Existing reviewed region contract | Extra and missing placement/global, unrelated candidate region, future missing-candidate refusal | safety-bound |
| Qwen receipt provenance | Existing optional bundle receipt and ReviewedPlanProvenance | Receipt model/source type compared with replay; gate retains receipt request/source/prompt/plan validation | Existing live receipt protocol, no model change | Valid receipt control and model/source mutants with matching outer metadata | safety-bound |
| ReferenceImageEvidence encoding | Existing dataclass fields and bytes marker | Explicit field projection; same strict decoder validates encoded result | Existing v1/v2 authorization wire, no version change | Genuine reference manifest round trip and all reference mutants | protocol-bound |
| SAM/protection/seed/resource metadata exclusions | Existing support settings/approval data; no new values/defaults | Exact registered authorization remains required; future response and support-stage limits remain enforced | Existing profiles and support models | Eight future-evidence refusal cases; nonpermission controls including seed 987654321, timeout 60, budget 128, monotonic deadline 1; transient tamper refusal | safety-bound |
| Test-only registry identities, artifact copies, timestamps and PNGs | Tests and `.tmp/astra5/` | Synthetic stores only, fresh basetemps and copied-source origins | No production entry or approval | 213 passing registry controls, 2 killed copied-source mutants | test-only |

No model family/variant/provider/endpoint/path/device/topology/dtype/memory/concurrency/batch/inference/retry/lifecycle setting changes. No hidden setting, optional binding switch, dependency, material default or unclassified runtime literal is added. The image bound is an existing configurable value; bundle-resolution header inspection additionally uses the request's declared area to enforce exactly its geometry, not a new deployment ceiling. Wire strings and canonical hash domains are protocol-bound. Equality, subset-with-no-extra-permission and refusal checks are safety-bound. Source/reference identities are computed from bytes; no declaration is promoted into a byte-integrity claim.

### Stale list (unchanged; no rebinding)

Read-only recomputation `.tmp/astra5/stale.log` retains exactly ten stale editor qualification reports (served capability files bind their qualification companions):

1. `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json`
2. `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json`
3. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json`
4. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json`
5. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json`
6. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json`
7. `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json`
8. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json`
9. `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json`
10. `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json`

The three reports still current under their narrower scopes are `qwen-base-1536x1024/qwen21-qualification.json`, `qwen-base-2048/qwen21-qualification.json` and `qwen-service-1536x1024/qwen21-service-concurrency.json`, all under `runs/r2-wp12b2f/g1-sol3-20260927-2359/`.

WP10 `runs/wp13-vlm-requalification/evidence-manifest.json` remains SHA-256 `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`, with seven implementation mismatches: `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/{audit_service,config,requirement_ledger,requirement_planner,requirement_runtime,visual_composition}.py`. The single profile mismatch remains `configs/evaluation/wp10-wp13-final.local.yaml`. Recorded evidence hashes still match. No scope or evidence digest was rebound. QA7's approved-threshold/profile mismatch finding remains unchanged.

Filename inventory again returns **36 planning-evidence / 15 plan-review-bundle / 15 authorization blobs** under `runs/corrections/`. QA7 confirmed all 51 stored v1 ledgers change hash on marked upgrade and all 15 authorizations are v1; these bytes and upgrade logic remain unchanged here. They are historical records, not current approvals. Read-only binding verification on dev/private/native-mask/C06 returns **35 OK, zero mismatches** (`.tmp/astra5/bindings.log`).

Final-code WP10 probe `.tmp/astra5/wp10_probe.py` opens the original SQLite `mode=ro` and confines backup/initialization to `.tmp/astra5/wp10-registry-copy.sqlite3`. Exact output: **WP10 DOES NOT RESOLVE: stored WP10 authorization refused: authorization is stale for current configuration** (`.tmp/astra5/wp10-probe.log`). No config substitution, registry entry, approval or evidence rebind was used.

### Final self-review correction and proof

Self-review found that the pre-registration `resolve_review_bundle` path also creates a token. It now applies the same reviewed-plan/reference-destination scope comparison before returning authority. New real-resolver tests independently mutate source bytes, source ID and a reference-bearing plan's stored reference scope through that entry point. The shared route fixture now stores a complete schema 0.6 frozen reference bundle when its synthetic plan uses references; it does not bypass this guard. Its initial draft used a string instead of `BundleStatus.READY`, which failed three downstream geometry tests before transport; corrected the test-only enum, then the final focused slice passed **261 tests in 14.07s** (`.tmp/astra5/focused-final2.log`). No runtime guard was relaxed.

The final copied-source proof is `.tmp/astra5/mutations_final.py`, with logs under `.tmp/astra5/mutation-proof-final/`: **216 passing controls**, source-byte removal **1 failed, 215 deselected**, source-ID removal **1 failed, 215 deselected**. Both fail by **DID NOT RAISE**, and all four copied module origins are checked. This supersedes the earlier 213-control proof. The first full run passed **5016 passed, 28 skipped, 1 warning in 430.23s (0:07:10)**, but predates the final pre-registration guard and is preliminary only. The final full run uses fresh `.tmp/astra5/full-final2`; results follow below.

### Final completion report and gates

| Finding | Final status | Evidence |
|---|---|---|
| QA7 source bytes disagree with reviewed source | **FIXED** | Actual support-byte SHA-256 compared before token creation; named valid-PNG/digest/ETag probe refuses. Removing only that recomputation makes the probe fail with DID NOT RAISE |
| QA7 stored bundle source ID disagrees with authority | **FIXED** | Bundle ID retained and compared with stored request and support ID; named stored-bundle-ID probe refuses. Coordinated support/evidence-ID mutant is killed only by the independent comparison |
| Cross-artifact class beyond the two probes | **FIXED within the documented authority boundary** | Table-driven request, source, evidence, region, reference/destination, provenance/context and index mutants; real resolver with consistent test-owned outer metadata; both token paths tested. Every intentional exclusion has a reason and invariance/refusal evidence in the table |

- **Work completed / resulting behavior:** Both registry token paths bind the stored request, actual source and frozen reference scope to the validated review before returning authority. Existing authorizations additionally bind actual support bytes/ID, geometry, support evidence and region approvals, reference bytes and all destination fields, and optional audit receipt provenance. Attempt 1-7 guards are retained. The codec supports existing nonempty reference-image evidence through the same strict validation. No configuration/profile or setup value is added; missing/ambiguous/stale durable assets fail closed, without migration or rebinding.
- **Final full-suite command:** immediately preceded by `$env:TMP = "$PWD\.tmp\astra5"; $env:TEMP = $env:TMP`, `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/astra5/full-final2`. Exit **0**. Exact line: **5019 passed, 28 skipped, 1 warning in 424.15s (0:07:04)**. Log: `.tmp/astra5/full-final2.log`. Existing Starlette/AnyIO deprecation; skips are host/platform/profile limitations. This run covers the final runtime and tests; the earlier 5016-pass run is preliminary only.
- **Post-suite gates, in requested order:** `.venv\Scripts\python.exe -m ruff check <338 repository Python files>`: **All checks passed**; `-m ruff format --check <same files>`: **338 files already formatted**; configured `-m mypy`: **Success: no issues found in 145 source files**. All exit **0**. TMP/TEMP reset before each Python invocation. Scope list `.tmp/astra5/python-files.txt` uses tracked Python paths plus nonignored untracked paths under src/tests/scripts; no secret directory enumeration. Logs: `.tmp/astra5/{ruff-final,format-final,mypy-final}.log`.
- **Final mutation proof:** **2/2 killed by DID NOT RAISE**, **216 passing copied controls**, each mutant **1 failed, 215 deselected**. Final runtime and copied control SHA-256 both `7ef4476514b29f445ab3da657f8323dd8568a86dfc32b1ad6656055b39a774d5`. No runtime/test changes followed the final proof/full/static sequence. Copy origins and explicit copied pythonpath are verified; no production source was mutated for proof.
- **WP10 / evidence:** Final-code read-only probe `.tmp/astra5/wp10_probe_final.py` / `wp10-probe-final.log` still reports `stored WP10 authorization refused: authorization is stale for current configuration`; only the backup `.tmp/astra5/wp10-registry-final.sqlite3` was initialized. Exact stale list above remains ten editor reports, three narrower current reports, seven WP10 implementation and one profile mismatch, 36/15/15 historical blobs and 35 matching profile/report digests. No evidence or approval was rebound or fabricated.
- **Changed files in this attempt:** runtime `src/image_correction/reviewed_authorizations.py`; new `tests/unit/test_reviewed_authorization_bindings.py`; `tests/registry_authority_fixtures.py`, `tests/unit/test_{reviewed_authorizations,visual_composition,wp10_requalification_script,openai_images_correction_route,gemini_correction_route}.py`; this task, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/LESSONS_LEARNED.md`, `implementation-notes.md`, `contracts/README.md`, N042 and its note index. Other main-checkout changes predate this attempt. Diagnostics and copies stay under `.tmp/astra5/`.
- **Self-review / limits:** Inspected final diff against captured Attempt 7 runtime, every token constructor call, exact request/reference hashing protocols, strict decoder preservation and downstream SAM/cloud/route boundaries. No independent QA is claimed. Linux CI, GPU/cloud live, visual quality, performance and fresh independent QA remain **not_run**. Historical capacity-one intermittency remains unconfirmed/unfixed; both full runs in this attempt passed without touching that test or relaxing timeouts. The token is not proof of SAM output, cloud consent or successful image correction.
- **Git / protected state:** Main checkout, branch `main`, unchanged HEAD `f017e1f32303087788b572305efd8ea05085388f`. No commit, push or stash. STATUS SHA-256 unchanged at `9f11187273d3a602fc054d4e77c5bbb94a595f52545e17f0909a1d1f8b82aa46`; AGENTS/CLAUDE unchanged and byte-identical. No runs edit, installs, external network, GPU/cloud or secret-content access. All launched command sessions have completed; no development server was launched outside bounded CPU tests.

### Four-part handoff

- **Current status:** `REVIEWING`; Attempt 8 (Astra 5), the last user-authorized decision-99 attempt. QA7 P2 **FIXED** in the working tree; final full/static gates and both copied-source proofs pass. Independent acceptance and live requalification remain separate. If independent QA rejects this final attempt, return the WP to the user as **BLOCKED**, without starting another escalation attempt.
- **What was already done:** Read Attempts 1-7/QA7, inventoried every cross-artifact field/counterpart, implemented bindings before both token entry points, added exhaustive real-resolver mutants and explicit exclusion controls, retained the strict codec/index and A01/A03/A08/QA3-QA6 boundaries, added named QA7 probes and genuine-current controls, killed both final source-binding mutants, completed the 5019-pass full suite then repository Ruff/format/configured mypy, verified unchanged WP10 refusal and stale inventory, and updated configuration/contract/context/lessons records.
- **What the next agent must do:** Independently review the cross-artifact table and final source, both token paths, named QA7 probes, 15 reference-destination field mutations and the explicit SAM/route/metadata exclusions. Verify copied-source origin/failure evidence and full/static logs. PM owns acceptance, STATUS and eventual Git integration. Keep missing Linux/live-quality evidence explicit; arrange genuine current authorization and any separately authorized requalification only after source is final.
- **What must not be repeated:** Do not trust a declared source hash, repair only the latest field, skip the pre-registration token path, confuse reference-bundle and review-ledger hash formulas, treat future SAM data as already verified, weaken strict decode/index/coverage/legacy guards, bypass WP10 stale refusal, fabricate production approvals/entries, rebind historical evidence, reopen held-out WP13/runs/wp13 or secrets, edit STATUS/runs, relax unrelated timeouts, or commit/push/stash under this assignment. Do not represent self-review/CPU/mock tests as independent acceptance or live correction quality.

## Post-D76 GPU G1 and G2

### Task brief and Configuration impact

- **Responsible role / model:** PM, GPT-6 Sol, high effort. Main checkout at `e97c159`; CPU-only verification and configuration rebinding.
- **Objective and scope:** Verify the ten existing G1 reports, consolidate and validate staged profiles, apply the same whole-value bindings to four tracked profiles, check the WP10 startup evidence gate, update current-evidence documentation, and run CPU quality gates. No runtime source edit, GPU work, network, install, runs edit, commit, push or stash.
- **Configuration impact:** `editor.services.{flux2-klein,qwen-image}.http_evidence_path`, `http_evidence_sha256` and `http_qualification.output_directory`, plus `editor.openai_images_routes.*.capability_evidence_path` and `capability_evidence_sha256`. Schema and validation: `src/image_correction/config.py`, `flux2_private_http.py`, `qwen21_qualification.py` and `images_edit_served_evidence.py`. Profile sources: `configs/dev.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/flux2-klein-native-mask.example.yaml` and `configs/r1-c06-three-route-evaluation.example.yaml`. No model, provider, device, budget, concurrency, inference, timeout or lifecycle value changed. The three narrower Qwen base/service reports remain bound without edits.

### G1 verification

The report path column is the exact file hashed. The served rows hash `images-edit-capability.json`; each was also checked against the SHA-256 of its sibling passing `images-edit-qualification.json`. All ten passed report validation on CPU, their current implementation hash scopes matched HEAD source bytes, and their bound base/service prerequisite digests matched the report bytes. The five HTTP reports matched their route's prerequisites; the five served reports matched their listener prerequisites and exact implementation file maps. All 49 candidate PNGs matched their corresponding WP12-B2f files by SHA-256. The PM's earlier B2f visual acceptance carries over with its known limits: SDXL served mug remains white, FLUX repaints only part of the mug, and the FLUX reference candidate remains mostly white. This is not new visual quality approval.

| Fresh report path | SHA-256 | Technical verdict | Visual verdict |
|---|---|---|---|
| `runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json` | `d6d2249934cd205a48c2869b3359aab525d1d3cdb40328f0f37fe94069020775` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json` | `a6375f6adaf0893501bd87ac68adf38ce9f747f1e3d0f7976264c4eb684a6da3` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json` | `9f2cdd8dad799ee5fbbcf04abbe546cc93096c5c7e8ea5f47cc0a193a603b9ed` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json` | `dc2a3b0d0d275a23d9ae08edc9c4ab50f1c8f3ab011b13190c9e3ee50e828c39` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json` | `8661d41c85226c781705205bcc5aff5a555fcfb0c0827b6aa45a6770fb0d38b1` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json` | `283e43b8a01a3486902ef215e86415f5515e0091a404d0bcf82c64c429bfea53` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json` | `00f75da74715f4543a69783cdc69072108a3b07a2267e72efb09bbc0c060ead5` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json` | `a6ca688fe550c3aeaf87d6611f30761b7ffa0837ec4fd9252f971f011f1c7123` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json` | `32a2aaabf514ee343c84a19cf5af459d5404ee09e7ec7710514744ef04d5ffeb` | passed: true | byte-identical to B2f; B2f limits carried |
| `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` | `79292b82e569dd995103c3ca3179dceb0ee6a5fe24d3a6b29ebfe79500a6083f` | passed: true | byte-identical to B2f; B2f limits carried |

Every `runs/r2-d76-g1/20260928-093818/logs/{04..13}-*.log` records exit code 0, `timed_out: false`, GPU `0, 0 MiB, 8151 MiB` before and after, and empty compute-process lists before and after. The logs are historical GPU observations; this G2 turn used CPU only. The G1 verification command was `.venv/Scripts/python.exe .tmp/r2_d76_g2.py verify`, with project-local `TMP` and `TEMP`; exit 0.

### Consolidated composition and G2

Four create-only consolidated staged copies under `configs/evaluation/r2-d76-g2-20260928-093818-consolidated-*.local.yaml` contain the fresh bindings. `verify_bindings.py` reported **35 OK; failures 0** and `check_composition.py` reported **14 OK; 0 FAILED** (dev: four listeners and four routes; private: two listeners and one route; native-mask: one listener; C06: two listeners). Both commands exited 0. The tracked copies received exactly the same whole-value replacements; after G2, each tracked file and its staged counterpart have identical SHA-256 bytes, so there are **no remaining differences**. The three narrower Qwen reports and their paths/digests were not changed. Running both checkers again on the four tracked files gave **35 OK; failures 0** and **14 OK; 0 FAILED**, exit 0.

#### G2 replacements and Configuration audit

Each row below is one whole-value replacement, with the full old and new value. `B` means the exact report-byte digest passed `.tmp/wp12b2/verify_bindings.py` on both staged and tracked profiles. `C` means the configured route/listener and report, including hash scope and HTTP output directory, passed `.tmp/wp12b2c/check_composition.py` on both sets. The paths and digests are non-default evidence overrides. All retained literals in these changed configuration lines are **configurable**; no runtime source literal was introduced. The relevant example/profile is the file in the first column. Path containment, SHA-256 format and pair requirements are validated at profile load and evidence validation; the fresh non-default path/digest/directory values were exercised by B and C.

| File | Configuration path | Old value | New value | Validation / non-default test | Retained-literal class |
|---|---|---|---|---|---|
| `configs/dev.yaml` | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-capability.json` | `./runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_sha256` | `f96e7373b245297216a16d2b2de7df0d899650a8ae8075c300f3a63f93a52e7a` | `283e43b8a01a3486902ef215e86415f5515e0091a404d0bcf82c64c429bfea53` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-capability.json` | `./runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `83d415c6920d35fd2bad85c9020cb507b360d149cc9796361e26528456fc1e41` | `00f75da74715f4543a69783cdc69072108a3b07a2267e72efb09bbc0c060ead5` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-capability.json` | `./runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_sha256` | `1ece3c1a5d316cef645ee73b7836f1bc250ebde542268e5993505d5fce842947` | `a6ca688fe550c3aeaf87d6611f30761b7ffa0837ec4fd9252f971f011f1c7123` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-capability.json` | `./runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_sha256` | `348b3ce038b27d36b1194863001895e076585e2ec9446ab441f25fa59e819fd4` | `79292b82e569dd995103c3ca3179dceb0ee6a5fe24d3a6b29ebfe79500a6083f` | B+C | configurable |
| `configs/dev.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json` | `./runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` | `a6375f6adaf0893501bd87ac68adf38ce9f747f1e3d0f7976264c4eb684a6da3` | B+C | configurable |
| `configs/dev.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev` | `./runs/r2-d76-g1/20260928-093818/flux-http-dev` | C | configurable |
| `configs/dev.yaml` | `editor.services.qwen-image.http_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json` | `./runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json` | B+C | configurable |
| `configs/dev.yaml` | `editor.services.qwen-image.http_evidence_sha256` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` | `8661d41c85226c781705205bcc5aff5a555fcfb0c0827b6aa45a6770fb0d38b1` | B+C | configurable |
| `configs/dev.yaml` | `editor.services.qwen-image.http_qualification.output_directory` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev` | `./runs/r2-d76-g1/20260928-093818/qwen-http-dev` | C | configurable |
| `configs/r1-private-flux-evaluation.example.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-capability.json` | `./runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json` | B+C | configurable |
| `configs/r1-private-flux-evaluation.example.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `887fc43f855f8dbb64f5c4c2d26bcf1aa486ae568d033e737101e02c30f0d6f8` | `32a2aaabf514ee343c84a19cf5af459d5404ee09e7ec7710514744ef04d5ffeb` | B+C | configurable |
| `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json` | `./runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json` | B+C | configurable |
| `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` | `d6d2249934cd205a48c2869b3359aab525d1d3cdb40328f0f37fe94069020775` | B+C | configurable |
| `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference` | `./runs/r2-d76-g1/20260928-093818/flux-http-reference` | C | configurable |
| `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json` | `./runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json` | B+C | configurable |
| `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `e4f70b7d6122d47122106cc7241454823ef7cc8f9960de75293029ed19ef4f97` | `9f2cdd8dad799ee5fbbcf04abbe546cc93096c5c7e8ea5f47cc0a193a603b9ed` | B+C | configurable |
| `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask` | `./runs/r2-d76-g1/20260928-093818/flux-http-native-mask` | C | configurable |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json` | `./runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json` | B+C | configurable |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `24ffe6b93d5fa6074634dda309e19bf494c38a32b85d1236a571ef044a4a5db9` | `dc2a3b0d0d275a23d9ae08edc9c4ab50f1c8f3ab011b13190c9e3ee50e828c39` | B+C | configurable |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06` | `./runs/r2-d76-g1/20260928-093818/flux-http-c06` | C | configurable |

### WP10 startup evidence check

`configs/evaluation/wp10-reauth.local.yaml` still carries its own 14 historical editor binding values. Its original SHA-256 remained `b46f433e26d1ee37c05e419a058fd2ccb9d0480cd760d4a28eeceb8f31399a6b`; it was not edited. Directly calling the correction startup route check on that unchanged profile still refused the FLUX Images Edit route with `OpenAI Images Edit served qualification report is stale or invalid: implementation files changed since it ran`. It needs exactly the 14 `configs/dev.yaml` replacements listed above (four served path/digest pairs, two HTTP path/digest pairs and two HTTP output directories). A create-only copy at `configs/evaluation/r2-d76-g2-20260928-093818-wp10-startup-probe.local.yaml` applied just those replacements. Its `editor` section then equaled tracked dev's editor section, while the original WP10 profile's three project-local output/store paths remained. On CPU, the same `_load_route_capabilities` and `_openai_images_route_config` calls used by `correction_production_from_settings` accepted both ordered startup routes, `flux2-klein-images-edit` and `sdxl-images-edit`, with `openai_images_edit_probe_v4` evidence. This proves the editor-evidence startup gate would accept the re-bound profile; it does not claim a service was started or that the unchanged original profile now passes.

### Tests, delivery and four-part handoff

- **Full CPU suite:** with `TMP` and `TEMP` set to `./.tmp/codex-tmp`, `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/r2-d76-g2-full-20260928` exited 0. Exact result: **5019 passed, 28 skipped, 1 warning in 440.49s (0:07:20)**. Log: `.tmp/r2-d76-g2-full-20260928.log`. The skips include unavailable Windows symlink privileges and platform/profile cases; this is CPU evidence only.
- **Static gates:** with project-local `TMP` and `TEMP` before each Python command, `.venv/Scripts/python.exe -m ruff check src tests scripts` exited 0: `All checks passed!`; `.venv/Scripts/python.exe -m ruff format --check src tests scripts` exited 0: `351 files already formatted`; configured `.venv/Scripts/python.exe -m mypy` exited 0: `Success: no issues found in 145 source files`.
- **Git and protected state:** No source edit, GPU call, external network, installation, `runs/` change, original `.local.yaml` change, commit, push or stash. The pre-existing working-tree changes in `tasks/LESSONS_LEARNED.md` and `tasks/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md` were left untouched. `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md` were not edited. The four tracked profiles are byte-identical to their consolidated staged copies; documentation changes are scoped to current evidence references.

- **Current status:** G1 evidence verified and G2 tracked-profile rebind complete; CPU gates are recorded above. Visual verdict is carried from byte-identical B2f candidates, with its known limits.
- **What was already done:** Ten report hashes, implementation scopes, prerequisites, logs and 49 candidates verified; consolidated staged and tracked binding/composition checks passed; four profiles rebound; WP10 editor startup evidence dry-run accepted only after the 14 stated replacements; current-evidence documents updated.
- **What the next agent must do:** If the WP10 run is resumed, apply its 14 own evidence replacements and recheck its full prerequisites before startup. Keep GPU/live correction, visual acceptance beyond B2f, and Linux qualification separate. PM owns any later Git delivery decision.
- **What must not be repeated:** Do not regenerate or edit the immutable G1/B2f runs, alter the three narrower current reports, modify the original WP10 staged profile during this handoff, infer live correction from CPU composition, read secrets, or commit/push/stash under this assignment.

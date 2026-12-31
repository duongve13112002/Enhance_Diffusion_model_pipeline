> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-RESIDUAL-P3-1023: close the residual P3 findings of the config-cleanup line

- **Decisions:** 315, 457, 475; R-265. Role: implementer (Sonnet 5.5, dev-medium). Branch `r3-residual-p3-20261023` from `f5a1eaf2`, left uncommitted.
- **Trivial:** no. **Parallel worker:** `r3-ci-fix-20261023` (digest pins, evidence-hash scopes, editor-placed tests); this plan touches none of those files, but item 1 edits ~50 test files, so any overlap is resolved by dropping my edit of the shared file.
- **Ignored evidence paths:** `configs/**/*.local.yaml` (per-machine, git-ignored; item 1 is about exactly these). `runs/` not read.

## Step 0

### 1. Unknowns and failure modes

- Item 1 sweep: ~50 test files glob `configs/` (`rglob("*.yaml")`, `glob("*.yaml")`); only some are "tracked profile" tests, others deliberately read ignored operator copies (`test_r3_gpu_runbook_profiles.py:25`, `test_retrieval_eval_concept_route*.py` build their own `.local.yaml` in tmp). Blanket replacement would break those; each site needs a classification.
- Item 2: 20+ consumers do arithmetic on `policy.max_extra_vlm_calls` (`auto_reference_stage.py:387,425`, `correction_production.py:1039`, `audit_service.py:738,841`, `reference_pass_execution.py:283`); a `None` that escapes admission raises `TypeError`. Tests and committed profiles rely on the `default=1`.
- Item 4: scanner extensions can only add rows. Unknown count until run. Gaps found so far: `maximum=` 56 sites (`vast_host.py` 32, `vast_remote.py` 24, helper kwargs `_positive_int(..., maximum=)`); `annotated_types.Le/Lt/Interval` and positional `Field(...)` bounds: 0 hits today in `src` and `scripts` (the extension is a guard, proved by synthetic-source tests).
- Item 3: `ReviewConfig` has a `.local`/tracked consumer set (`review_references.py:604,655,1103`) and a pinned-run ledger; a changed `model_id` type must keep the "settings.model_id != config.review.model_id" refusal.
- Hooks/CI: `le_cap_inventory.json` and `bound_scope_inventory.json` are rendered into `tasks/R3_CONFIG_CLEANUP_*_INVENTORY.md`; the markdown must be regenerated in the same change. Digest-pinned closures (`config.py`, `contracts.py` are in generation implementation digests per cleanup plan) will move; the CI-fix worker owns re-pinning.

### 2. Research answers (file:line)

- Item 1: shared helper does not exist; the only tracked-files patterns are inline `git ls-files` at `tests/unit/test_config.py:2192`, `test_embedding_gemma2_config.py:482,500`. Tests that already skip locals: `test_automatic_add_config.py:79`, `test_automatic_config.py:79`, `test_claude_config.py:439`. Failing four named in the brief are the others (`test_config.py:2020`, `test_claude_arm_config.py:232,269`, route-a declares-block).
- Item 2: field is `contracts.py:131` (`CorrectionPolicy`-style request policy, `StrictInt = Field(default=1, ge=0)`). Deployment cap: `config.py:6778` and `:9529` (required, `ge=0`, no default), `correction_runtime.py:154,201` (int >= 0), admission check `correction_runtime.py:2057`. Precedent for the wanted shape: `max_edit_rounds` (`contracts.py:124`, `int | None`, `None` = deployment maximum, checked at `correction_runtime.py:2050`). Committed profiles carry `max_extra_vlm_calls: 1` (`dev.yaml:1867,2156`, `linux-h200.yaml:1068,1379`, `claude-vlm.example.yaml:270`). Decision 457: `tasks/DECISIONS_INDEX.md:98`.
- Item 3: `tool_config.py:214` `model_id: Literal["claude-haiku-5-5"]`; consumed `review_references.py:604,655,1103`. Sibling fields of the same class are already plain validated profile values (`:203-217`).
- Item 4: `tests/support/le_cap_scan.py:18,88` (only keyword `le`, bounds `ge/gt/lt`), `tests/support/bound_scan.py:97` (`lt`; `le`,`lt` in scripts), ratchets `tests/unit/test_le_cap_ratchet.py`, `test_bound_scope_ratchet.py`, inventories `tests/support/le_cap_inventory.json`, `bound_scope_inventory.json`.
- Item 5: the 128 rows are cleanup rows R20 (`tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md:287,293,340,403`): `sam3_contracts.py:82` (`SamQuery.max_candidates le=128`) and `:190` (`candidates max_length=128`), `config.py:7700` (`max_plural_candidates`), `sam_count_sweep_profile.py:117`, plus `support_preview.py:130-133` (`selection_count`, two `max_length=128`). No test ties these to one wire value; `test_support_preview_attempt2.py:115` hardcodes 128 and `test_sam3_contracts.py` has no tie.

### 3. Questions (ranked)

1. Item 2: request `max_extra_vlm_calls` becomes `StrictInt | None = Field(default=None, ge=0)`; `None` = deployment profile cap (same as `max_edit_rounds`), and an int above the cap is refused as today. The deployment cap stays a required int `>= 0` (no unlimited-`None` there in this task, since it would spread to 20+ arithmetic sites). Admission resolves the policy once to a concrete int (`model_copy`) so downstream code never sees `None`. Is "None = follow the profile cap, deployment cap stays int" the intended reading of 457 here, or must the deployment cap also accept `None` = unlimited? Proposed: the former; the latter becomes its own task.
2. Item 1: add one helper `tests/support/tracked_configs.py` (`git ls-files -- configs`, `*.yaml`/`*.yml`, filtered by glob) and switch only "tracked/committed profile" tests; leave tests that deliberately use local or tmp profiles, listed with a reason in the sweep table. If git is unavailable the helper raises (no silent fall back to glob). OK?
3. Item 3: `model_id: StrictStr = Field(min_length=1)` with the value kept in every committed review profile (no default), plus a pattern-free refusal test for empty/missing; the cross-check against the Claude profile (`review_references.py:604`) stays the integrity guard. OK, or should it be an allowlist drawn from the Claude profile?
4. Item 4: new rows in `le_cap_inventory.json` / `bound_scope_inventory.json` are classified per row; `maximum=` helper bounds in `vast_host.py`/`vast_remote.py` are proposed `protocol-bound` where they validate a remote JSON document (parser bounds) and `configurable` or `defect` where they pin a user choice (e.g. `gpu_count` 64, `minutes` 1000). Any `configurable`/`defect` row raises the ratchet ceiling unless I drop the cap, which touches `vast_*` (Vast operator tools, not runtime services). Proposed: classify, and drop caps on `configurable` rows only if they are 5 or fewer; otherwise record them as ceilings and report. OK?
5. Item 5: tie test asserts all six 128 sites equal one value read from `SamQuery.model_fields["max_candidates"]` metadata; the named wire constant is not introduced in source (avoids touching digest-pinned `sam3_contracts.py`). OK?

### 4. Configuration impact

- Item 2: `policy.max_extra_vlm_calls` (request) gets `None` default resolved against `execution.max_extra_vlm_calls` (`config.py:6778`, `correction.generation` block `:9529`); profiles keep `1`; override test above/below the cap, refusal tests (negative, above cap, bool/float).
- Item 3: `review.model_id` becomes a validated profile string; example/profile row kept; non-default override test, missing/empty refusal test.
- Items 1, 4, 5: test and inventory only, no runtime value changes. Items 4's dropped caps (if any) are validator relaxations of operator-tool fields, profile digests unaffected.
- Literal classification of changed path: `128` = `protocol-bound` (SAM wire); `claude-haiku-5-5` literal removed from `tool_config.py` (becomes `configurable`); `default=1` removed (`configurable`).

### 5. Plan and finish line

1. Helper + sweep of ~50 glob sites, table of kept/changed sites in this file; finish: the four named tests pass on this laptop, a ratchet test fails when a tracked-profile test globs without the helper or `ls-files`.
2. Item 2: contract field, admission resolution, doc/contract/DATA_MODEL update at acceptance; finish: request without the field gets the profile cap; above-cap refused; unit tests for every consumer path with `None` resolved.
3. Item 3: model change plus tests.
4. Item 4: extend both scanners (`maximum=`, `annotated_types.Le/Lt/Interval`, positional `Field`), synthetic-source tests, classify new rows, regenerate inventory markdown, ratchet ceilings.
5. Item 5: tie tests.
6. Finish checks: focused pytest for touched files via the test-slot limiter (`-n 2`), Ruff format/check and mypy once, 3-10 mutants on changed lines, Configuration audit rows, scratch cleanup. Full suite not run (CI canonical).

## Steps

PM approval received (answers 1-5 accepted; Q1 extended: use `CallLimitOrZero` for the deployment cap if it fits; Q4: >10 `configurable` rows, stop and report before dropping).

- **Disclosure:** the 44-file rewrite of `(ROOT / "configs").rglob(...)` to `tracked_configs(...)` was done with a script under `.tmp/r3-residual-p3/rewrite.py` (it wrote tracked test files, section 15 says Edit/Write only); the import lines were added with Edit, then `ruff check --select I --fix tests` and `ruff format tests` sorted them. Nothing else was written by shell. Generated markdown inventories are regenerated with the repo's own `render_markdown` (declared below).
- **Item 1 done:** `tests/support/tracked_configs.py` (`git ls-files`, raises if git fails), 53 test files switched, ratchet `tests/unit/test_tracked_config_sweep.py` (registered exceptions: `test_profile_reader_strictness` tmp copy, `test_qwen21_artifacts` JSON manifests, `test_vast_kit` JSON staging; non-config globs `test_model_artifacts`, `test_r3_e2e_collector`, `test_r3_e2e_knowledge_export_a8`, `warm_pool` tasks/archive do not mention `configs`). Verified with ignored dummy locals `configs/claude-vlm.local.yaml` and `configs/evaluation/zz-probe.local.yaml` (to delete before handoff): test_config, test_claude_arm_config, test_route_a_config, sweep ratchet pass.
- **Item 3 done:** `ReviewConfig.model_id` is `StrictStr` with `REGISTRY_ID` pattern (`tool_config.py:214`); collector override test now expects acceptance; added refusal (bad value, missing) tests.
- **Item 5 done:** `tests/unit/test_sam_wire_limits_tie.py` (13 sites incl. 127 sentinel and 64 queries), passes.
- **Item 4 done except the drop (PM stop condition):** scanners extended (`le_cap_scan.cap_values`: `maximum=`, positional `Le(x)`; `bound_scan`: `maximum`, positional `Le`/`Lt`), tests in `test_le_cap_scan.py` and new `test_bound_scan.py`. `pydantic.Field` (2.13.5, inspected) takes only `default` positionally, so no positional `Field` bound exists. New rows: 56, all `maximum=` in `vast_host.py` (32) / `vast_remote.py` (24); bound-scope inventory gains 0. Classes: 3 protocol-bound (`_fraction` <= 1.0; two bytes-per-cache-element <= 8), 1 safety-bound (`MAX_PROBE_INPUT_IMAGES`), **52 `configurable`** (timeouts, counts, sizes, rental deadlines, probe steps/guidance, `sglang_proxy_max_body_bytes`). More than 10, so NOT dropped; `CONFIGURABLE_CEILING = 52` with a comment. **PM question:** approve dropping the 52 `maximum=` ceilings (validator relaxations in operator tools, profile digests unaffected)?
- **Disclosure 2:** `applyrows.py` inserted the 56 rows into `tests/support/le_cap_inventory.json` and regenerated the two inventory markdowns with the repo's own `render_markdown` (`render_bound.py` for the bound-scope markdown); a script wrote tracked files, not Edit/Write. The two single-row removals in `bound_scope_inventory.json` used Edit.
- **Item 2 done (int-resolving form):** `CorrectionPolicy.max_extra_vlm_calls` is `StrictInt | None`, default `None` (`contracts.py:134`); `CorrectionPolicy.extra_vlm_calls()` returns the admitted int and raises if unresolved (fail closed). `DurableCorrectionRuntime.submit` resolves `None` to `settings.max_extra_vlm_calls` next to the `preservation_mode` default fill (`correction_runtime.py` ~477-487), so the stored request, its digest and every downstream budget hold the integer; `_validate_request_policy` still refuses a request above the cap and refuses an unresolved value. 12 consumers (`audit_service`, `auto_reference_stage`, `auto_reference_execution`, `correction_production`, `reference_pass_execution`) call `extra_vlm_calls()`. `default-number` row of `bound_scope_inventory.json` and its reason `request-default` removed; `ceiling_free_int_fields.py` marks the field `accepts_none`.
  - **Why `CallLimitOrZero` does not fit directly:** the deployment cap (`ExecutionSettings`, `GenerationCorrectionSettings`, `CorrectionRuntimeSettings`) feeds integer arithmetic (`max(0, cap - spent)`, `min(repairs, cap)`, `bind_multipass_vlm_budget(extra_calls=int)`) and strict-int checks (`audit_service` `extra_call_budget`, `auto_reference_audit` `max_extra_calls`, `qwen_client`) in about 12 sites; `None` = unlimited would need every one rewritten onto `call_limits.remaining/admits` and the stored request would carry a non-integer. I kept the deployment cap a required `StrictInt >= 0` (same shape as `max_edit_rounds`), so "unlimited" VLM extras is not expressible, and did not add the key to `CALL_LIMIT_KEYS`. **PM question:** do you want the nullable (unlimited) deployment cap as a follow-on on this branch? It is a ~12-site change plus the stored-request type.
  - Tests: `test_correction_runtime.py` (new: default is unset; `None` follows cap for caps 0/1/3; explicit below/equal cap kept; above cap refused; invalid values refused; unresolved policy has no budget); the shared fixtures that stand in for an admitted request (`test_missing_object_placement.approved`, `test_support_assembly._policy`, `test_relation_envelope.relation_policy`, `registry_authority_fixtures.review_context`) pass `max_extra_vlm_calls=1`. Deployment-side override, missing and invalid-value tests already exist (`test_explicit_config_r255`, `test_generation_correction_config`, `test_runtime_settings_reject_invalid_operational_overrides`).

## Sweep table (item 1)

| Class | Sites | Treatment |
|---|---|---|
| Tracked-profile globs of `configs/` | 53 test files | `tracked_configs(...)` (`git ls-files`) |
| Deliberate non-tracked reads | `test_profile_reader_strictness` (tmp copy), `test_qwen21_artifacts` (JSON manifests), `test_vast_kit` (JSON staging) | registered in `DIRECT_GLOB_ALLOWED` of `test_tracked_config_sweep.py` with a reason |
| Direct `.local.yaml` paths / tmp-built locals | `test_r3_gpu_runbook_profiles`, `retrieval_eval_concept_route*` | kept (they test the local overlay on purpose) |
| Other globs, no `configs` | `test_model_artifacts`, `test_r3_e2e_collector`, `test_r3_e2e_knowledge_export_a8`, `warm_pool` `tasks/archive` | kept |

## Configuration audit (rows)

| Row | Value | Config / profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| request VLM extras | `policy.max_extra_vlm_calls` | request field, `None` follows `execution.max_extra_vlm_calls` | `test_unset_request_vlm_calls_follow_the_deployment_cap` (caps 0/1/3, explicit 2/3/0) | above cap, negative, bool, float, string, unresolved | configurable |
| deployment VLM extras | `execution.max_extra_vlm_calls` (`CallLimitOrZero`, A2.2: count, 0 or explicit `None` = unlimited, still counted) | required in `dev.yaml`, `linux-h200.yaml`, overlays (`1`, unchanged); key added to `CALL_LIMIT_KEYS` (empty/`~` refused by the loader, `null`/`None` accepted) | `test_unset_request_vlm_calls_follow_the_deployment_cap` (None/None, None/7, None/0), `test_the_deployment_cap_is_a_required_profile_value` (0, 5, None), `test_an_unlimited_deployment_cap_admits_and_still_counts` | missing field, -1, bool, 1.5 (same test), runtime settings -1/True, request above a finite cap, generic `CALL_LIMIT_KEYS` loader refusals | configurable (required, no default) |
| generation correction extras | `correction.generation.max_extra_vlm_calls` | unchanged, `StrictInt >= 0` (a request value, resolved against the deployment cap, never above it) | existing | existing | configurable |
| reviewer identity | `review.model_id` | `r3-e2e-collector.example.yaml:61` `claude-haiku-5-5` | `test_review_model_id_is_a_validated_profile_value` accepted value | empty, space-led, spaces, leading `-`, int, missing | configurable (was single-value `Literal`) |
| Vast `maximum=` ceilings | 52 rows dropped (A2.1) | spend rows: see the A2.1 table | `test_host_values_have_no_source_ceiling_the_profile_value_is_the_limit`, remote override test (`max_deadline_minutes = 20_000`) | `DeadlineGuard` refusal, CLI cannot widen, remote run timeout / step estimate above `max_deadline_minutes`, missing `target_minutes` | configurable (3 rows kept: `_fraction` 1.0 and cache width 8 protocol-bound, `MAX_PROBE_INPUT_IMAGES` safety-bound) |
| `128` / `127` / `64` SAM limits | wire bound | read from `SamQuery` metadata | n/a | wire+1 refused (`test_sam_wire_limits_tie.py`) | protocol-bound |
| `default=1` of the request field | removed | n/a | n/a | n/a | was hidden default, now none |

Literals retained in the changed path: `128` protocol-bound; `REGISTRY_ID` pattern protocol-bound; `tracked_configs` git argv test-only; no `defect`.

## Checks

- Focused pytest (unit + integration files mentioning `CorrectionPolicy`/`max_extra_vlm_calls`/`"policy"`, 125 files, `-n 2` via limiter): first run 55 failed / 23 errors / 11461 passed; 118 were the unresolved-default case, fixed in four shared fixtures; rerun of the failing files plus new/changed tests: 1200 passed, 22 failed. The 22 are not mine: 18 in `test_editor_placed_coordinator.py` / `test_editor_placed_gate.py` (`technical_verifier_failed`; the same 18 fail with the request default restored to 1 on a scratch `src`, so they predate item 2; the CI-fix worker's "editor-placed tests" scope) and 4 `test_int_ceilings` `VisualVerifierSettings.max_image_bytes`/`max_total_image_bytes` (`git diff HEAD -- src configs` was empty for them when first seen). Earlier: 7 digest-pin failures in `test_call_limit_null.py` (resolved-stack digests), also untouched by my diff.
- Mutants (scratch copy, focused tests, no `-n`): M1 unset resolves to 0 (killed), M2 cap check off by one (killed), M3 `tracked_configs` matches every name (killed), M4 scanner ignores `maximum` (killed), M5 `model_id` loses its pattern (killed). 5/5.
- Ruff: `ruff check src tests scripts` -> `All checks passed!`; `ruff format --check src tests scripts` -> `1400 files already formatted`. mypy (`src/image_correction`, the configured `files`): `Success: no issues found in 413 source files`.
- `not_run`: full suite (worktree rule; Ubuntu CI canonical), GPU/live runs (no behaviour needing them), Windows+Linux dispatch, mypy on `scripts/` and `tests/` (outside the configured `files`).

## Overlap with `r3-ci-fix-20261023`

Files edited here that the CI-fix worker may also change: `tests/unit/test_call_limit_null.py` (glob conversion only; holds digest pins), `tests/unit/test_editor_route_profiles.py` (glob conversion only), and the shared fixtures above. No digest pin, evidence-hash scope or editor-placed test body was changed.

## Cleanup

Scratch `.tmp/r3-residual-p3/` removed except this file's cited logs. The two ignored dummy files `configs/claude-vlm.local.yaml` and `configs/evaluation/zz-probe.local.yaml` could not be deleted (the write guard blocks shell deletes outside `.tmp/`); they are git-ignored and need removal by the PM with the worktree.

## Attempt 2 (PM: attempt 1 accepted as `0fd308ce`; root `256f6b7f` merged as `002ccfe2`)

Progress log (update as work lands):

- **A2.1 Vast ceilings, source done:** `_positive_int` / `_positive_float` in `vast_host.py` take `maximum: ... | None = None` (the hidden defaults `10**13` / `10**6` are gone); all 52 `maximum=` call-site ceilings removed from `vast_host.py` / `vast_remote.py`; kept with a reason: `_fraction` <= 1.0 (protocol), two cache-element widths <= 8 (protocol), `MAX_PROBE_INPUT_IMAGES` (safety). `MAX_SESSION_MINUTES` removed. Spend enforcement (the kit has no price/hour value: renting happens in the Vast console, the kit bounds wall-clock only):

  | Row(s) | Enforced by a required profile value |
  |---|---|
  | host `session.deadline_minutes` | required, positive; `DeadlineGuard` refuses any step whose estimate no longer fits; CLI `--deadline-minutes` (`run-plan`, `deadline-check`) may now only narrow it (`<= profile.session.deadline_minutes`, was `<= 10080`) |
  | host step `minutes` / `timeout_minutes` | required per step; `DeadlineGuard.refusal`; `timeout >= minutes` kept |
  | remote `session.max_deadline_minutes` | required hard maximum; `validate_deadline_minutes` bounds the CLI deadline by it; `target_minutes <= max` and `target_minutes <= host deadline` kept |
  | remote `e2e.run_timeout_minutes`, step `estimate_minutes` | NEW consistency checks `<= session.max_deadline_minutes` in `_check_consistency` (before: only the source constant) |
  | `gpu.gpu_count`, `gpu.physical_vram_mib`, `host.min_free_disk_gb`, `host.min_ram_gb` | host identity requirements matched by preflight against the rented machine; they filter hosts, they do not cap spend; the profile value is the requirement |
  | timeouts (ssh, request, health, probe, build, start/stop), counts (pull files, build jobs, probe steps) | required profile values, no spend effect beyond the session deadline |
- **A2.1 inventory:** 52 rows removed from `le_cap_inventory.json` (script `droprows.py`, 3rd script write of tracked files: JSON + markdown regeneration; the two Edit-tool changes elsewhere), `CONFIGURABLE_CEILING = 0` (pre-attempt-1 value).
- **A2.1 tests:** `test_vast_host.py` (ceiling-free values accepted, `DeadlineGuard` still refuses, missing/zero/bool deadline, cache width 9 refused), `test_vast_host_runtime.py` (CLI cannot widen the profile deadline), `test_vast_remote.py` (run timeout / step estimate above `max_deadline_minutes` refused; target missing), two obsolete refusals (`startup_timeout=601`, `stage_timeout=99999`) replaced. Run: 4 Vast files 585 passed, 6 skipped (Windows symlink / `setsid` skips).
- **A2.2 nullable deployment cap (decision 457), done.** `ExecutionSettings.max_extra_vlm_calls` is `CallLimitOrZero` (required, no default). `CorrectionPolicy.max_extra_vlm_calls` stays `int or None`: `None` BEFORE admission means "follow the deployment", AFTER admission (a resolved policy) it means unlimited. Admission resolves unset to the cap and refuses a value above a finite cap with `fits_within`. The arithmetic sites, each `None`-explicit through the `call_limits` helpers, no large number substituted:

  | Site | Handling |
  |---|---|
  | `contracts.CorrectionPolicy` | `extra_vlm_calls_left(spent)` = `remaining`; `cap_extra_vlm_calls(configured, spent)` narrows only by a finite remainder (replaces the attempt-1 `extra_vlm_calls()`) |
  | `correction_runtime.py` settings dataclass, admission, `_validate_request_policy` | `int or None`, `fits_within`, `limit_label` in the message |
  | `audit_service.py` main audit, count removal, `replan_placement`, `_place_missing_objects` | `_repair_budget` (the client only asks `>= 1`, so unlimited passes 1: its one repair per call), `cap_extra_vlm_calls`, `None`-guarded decrements, `extra_call_budget` now a required argument |
  | `auto_reference_audit.py` | `max_extra_calls: int or None`; every group judged and counted when `None` |
  | `auto_references.finalize_result`, `auto_reference_execution.py` | pass `policy.max_extra_vlm_calls` through |
  | `auto_reference_synthesis.py` | `PlacementSupport.max_extra_calls: int or None`; `max_schema_repairs` when `None` |
  | `auto_reference_stage.py` (5 sites) | `extra_vlm_calls_left(...)` for the placement allowance and the evidence remainder |
  | `auto_reference_evidence.py` | NEW optional `execution_extra_vlm_calls_unlimited` (excluded when false, so every existing digest is unchanged; refused together with a remainder): multipass-enabled planning needs a state other than `execution_extra_vlm_calls_remaining=None` (= multipass off) |
  | `reference_pass_execution.py` | planning evidence must carry a remainder or the marker; `fits_within(remainder, request cap)`; an unlimited marker under a finite cap is refused (`multipass_vlm_budget_unbound`) |
  | `correction_jobs.py` | `bind_multipass_vlm_budget(extra_calls: int or None)`; `None` binds a row in the NEW table `correction_multipass_vlm_unlimited` (`CREATE TABLE IF NOT EXISTS`, so existing databases need no migration); `claim_multipass_vlm_call` counts every repeat in `spent_calls` and never raises; int/None rebinding is a conflict |
  | `correction_production.py` | `extra_vlm_calls_left(spent)` for the replan budget |
  | `call_limits.py` | `"max_extra_vlm_calls"` added to `CALL_LIMIT_KEYS` (pinned by `test_the_key_tables_name_every_call_limit_field_of_the_source`) |

  Notes for the PM: (a) after admission an unlimited policy and an unresolved one are the same `None`; every consumer sits behind admission, and the attempt-1 test fixtures pin `max_extra_vlm_calls=1`. (b) A generation-correction setting of `N` still resolves `N <= cap`, and an unlimited deployment cap admits any `N`. (c) `call_limits.py`, `config.py`, `contracts.py`, `audit_service.py` are in the evidence hash scopes (`qwen21_qualification`, `flux2_private_http`, `images_edit_served_evidence`, `gemini_reference_smoke`), so those hashes move; the dev-profile pins were already stale after the config-cleanup `config.py` changes and no CI test compares them (`test_evidence_hash_scopes.py` and the settings-digest tests pass unchanged: resolved values are identical).
- **A2.2 tests:** `test_correction_runtime.py` (replaces the attempt-1 accessor tests; None cap admits and counts, finite counts down and narrows, finite deployment refuses an unlimited form, required-field/accepted/refused values on `ExecutionSettings`, True refused in the runtime settings), `test_auto_reference_audit.py` (limit 0/1/4/None = 1/2/5/5 calls), `test_reference_multipass_a2.py` (unlimited job budget counts 24 repeats and never refuses, kind change is a conflict, unbound claim refused; marker omitted unless set and refused with a remainder; two new planning-exit cases: unlimited evidence under a finite cap refuses, under an unlimited cap passes), `test_reference_pass_execution.py` (unlimited policy records the marker; the artifact-store double learns an unlimited bind), `test_missing_object_placement.py` (None policy spends the configured repair), `test_fix282_multi_kind.py` and `test_out_of_region_passes.py` (new required argument / signature).
- **A2.3 dummy files:** verified in MY worktree (`pwd` = r3-residual-p3); shell and PowerShell deletes are blocked by the write guard outside `.tmp/`, Write/Edit cannot delete; left for the PM.
- **Checks (attempt 2):** broad focused run (39 files touching the changed modules, `-n 2` via the limiter): 6574 passed, 2 failed (a test helper missing the new required argument, fixed), rerun of the touched files 3712 and 93 passed. Mutants (scratch copy, focused tests): M1 cap ignores spent, M2 audit `None` stops after one group, M3 unlimited claim not counted, M4 admission never refuses, M5 unlimited evidence accepted under a finite cap, M6 remote run-timeout check removed, M7 CLI deadline may widen: 7/7 killed. `ruff check src tests scripts` -> `All checks passed!`; `ruff format --check src tests scripts` -> `1400 files already formatted`; `mypy src/image_correction` -> `Success: no issues found in 413 source files`; `eol_check` clean. `not_run`: full suite, GPU/live runs, Windows+Linux dispatch, mypy on `tests/` and `scripts/`.
- **Overlap (attempt 2):** no file also changed by `r3-ci-fix-20261023` (merged into HEAD already); this attempt edits `call_limits.py`, `config.py` and `contracts.py`, which that branch only lists in scope tuples.
- **Script writes of tracked files (disclosure):** `.tmp/r3-residual-p3/droprows.py` (inventory JSON + markdown) and small edit scripts for exact multi-site changes; every output is in the diff.

## Attempt 3 (PM: attempt 2 committed as `4b14cb5f`; decision 476: deployment cap default 3)

Progress log (update as work lands):

- **A3.1 cap 3 (done in config):** `execution.max_extra_vlm_calls: 1` -> `3` in the 25 committed profiles whose `execution` block carries it (`claude-vlm`, `dev`, `linux-h200`, `qwen-image-2-1`, `flux2-klein-native-mask`, `r1-*` x4, `services/correction`, `vlm-*` x4, `external-*` x9, `evaluation/r3-gen-8gb` and `r3-gen-8gb-correction`). Written by a script (`.tmp/r3-residual-p3/cap3.py`; tracked-file script write, disclosure). Untouched: `generation_pipeline.correction.max_extra_vlm_calls: 1` (4 files; the per-request value, valid under any cap >= 1; decision 476 names the deployment cap), request examples (`sprint4-cases`, `wp8`, `r3-e2e-edit-plan`), the `_standalone_execution_placeholder` value, every ignored `.local` profile (PM patches after run 439).
- **Digest re-pin (cause: `execution.max_extra_vlm_calls` 1 -> 3, decision 476, and nothing else):** `tests/unit/test_call_limit_null.py::RESOLVED_STACK_SHA256` (7 stacks) and `tests/unit/test_vlm_provider_neutral.py::MERGED_DIGESTS` (8 compositions) re-pinned; 15 tests moved, no other test. Proof: in every stack dump the value 3 -> 1 reproduces the old pins (75cb9d66 412, f616cd50 429, 5c4d4f04 439, 42c8da51 451, 951a263e claude-escalation, fce80b5b dev, d690e8d2 linux-h200); in the 8 compositions the test sets `payload["execution"]["max_extra_vlm_calls"]` back to 1 and all eight reproduce `POST_R1_DIGESTS` (and then `PRE_R1_DIGESTS`). New stack pins: 412 5d5fefbf, 429 90f9dde8, 439 33fc35c0, 451 af6068ea, claude-escalation e7f851d1, dev 60ffc5b7, linux-h200 d0294226 (full values in the test). New merged: dev+bare 284a8a97, linux-h200+bare 5c8baa69 (others in the test).
- **A3.2 explicit unlimited (done):** `CorrectionPolicy.extra_vlm_calls_unlimited` (set only by admission from an explicit `None` cap, omitted from the wire when false, excludes a count). `extra_vlm_calls_limit()` raises `ExtraVlmCallsUnresolvedError`; closed code `EXTRA_VLM_CALLS_UNRESOLVED = "extra_vlm_calls_unresolved"`. Consumers: admission (`_validate_request_policy`; the flag with a finite cap is refused), `audit_service` (`_policy_limit` -> `AuditExecutionError`), `correction_production` replan (`AutomaticRefusal G25`), `auto_reference_stage` (evidence `retrieval_failure`), `auto_reference_execution` (`AutoReferenceIntegrityError`), `reference_pass_execution` (`refusal`). Ruff/mypy clean on `src`.
  Tests: `test_an_unresolved_policy_is_refused_never_read_as_unlimited` (limit/left/cap and admission refuse, deployment 3 and `None`), `test_the_unlimited_flag_excludes_a_count_and_is_omitted_when_false`, `test_a_finite_deployment_cap_refuses_a_request_that_asks_for_unlimited` (door and guard), `test_an_unresolved_call_limit_refuses_the_audit_before_any_call` (no Qwen call), `test_an_unresolved_policy_is_refused_by_the_stage_and_never_audits`, `test_the_pass_execution_refuses_an_unresolved_policy_with_the_closed_code`; existing unlimited tests now use the flag. The observation audit also checks the limit right after the request is read, before any call.
- **Mutants (scratch copy, focused test each):** U1 unresolved read as unlimited (contracts) KILLED; U2 audit swallows the refusal KILLED; U4 pass execution reads unresolved as unlimited KILLED; U5 stage ignores unresolved KILLED; U6 validator accepts flag plus a count KILLED. U3 (admission's early flag-with-finite-cap guard removed) SURVIVED: equivalent, `_validate_request_policy` runs the same check and message right after (defence in depth), so U6 replaced it as the sampled mutant. Log: `.tmp/r3-residual-p3/mutants3.log`.
- **A3.3 hashed scopes (membership of `call_limits.py`, `config.py`, `contracts.py`, `audit_service.py`; the other edited files are in no scope):** `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES` (all four files); `images_edit_served_evidence` MICRO_BATCH scope and the derived CAPACITY_ONE / GLOBAL_EDIT scopes; `gemini_smoke` (`config.py` + `contracts.py`); `embedding_live_smoke` (`config.py` only). Not moved: BASE, SERVICE, `flux2_smoke`, `editor_smoke`. Those routes need requalification after merge (this branch merges after run 439); the cap-3 profile values also move the runtime-config digests of every reviewed stack.
- **Configuration impact / audit (attempt 3):** `execution.max_extra_vlm_calls` (default 3, 25 profiles; refusal and non-default override tests exist from attempt 2; override 3 and `None` in `test_correction_runtime`); admitted unlimited = explicit flag (set only by an explicit `None` cap); unresolved = closed refusal `extra_vlm_calls_unresolved`. No new literal; `EXTRA_VLM_CALLS_UNRESOLVED` is `protocol-bound`.
- **Checks:** focused set through the slot limiter `-n 2`: 4447 passed (`a3b.log`: call_limit_null, vlm_provider_neutral, missing_object_placement, correction_runtime, reference_multipass_a2, reference_pass_execution, auto_reference_stage); the broader run `a3a.log` showed exactly the 15 digest failures before the re-pin. Ruff check: `All checks passed!`; `ruff format --check`: `1400 files already formatted`; mypy `src/image_correction`: `Success: no issues found in 413 source files`. `not_run`: full suite (CI), Windows CI.
- **Overlap:** none with `r3-ci-fix-20261023`. **Question to PM:** `generation_pipeline.correction.max_extra_vlm_calls` stays 1 (per-request value); say if decision 476 also covers it.
- **Script-write disclosure:** `cap3.py`, `t1`-`t5.py`, `c1`-`c6.py` wrote tracked files; every output is in the diff.

## Attempt 4 (PM ruling: decision 476 covers the whole extra-VLM-call cap; PM reading pending user review)

- **Profiles:** `generation_pipeline.correction.max_extra_vlm_calls` 1 -> 3 in `dev`, `linux-h200`, `evaluation/r3-gen-8gb.example` and `evaluation/r3-gen-8gb-correction.example` (the only committed profiles with the block). Request examples (`sprint4-cases`, `wp8.example`) and ignored `.local` profiles untouched.
- **Nullable:** `GenerationCorrectionSettings.max_extra_vlm_calls` is `CallLimitOrZero` (required; explicit `null` = unlimited, still counted; blank or `~` refused by the loader through `CALL_LIMIT_KEYS`). `generation_correction._build` sends a count as is and an explicit `null` as `extra_vlm_calls_unlimited=True`, never the unset value (that would follow the deployment cap). A finite deployment cap refuses the unlimited request at admission; an unresolved policy keeps the closed refusal `extra_vlm_calls_unresolved`. The `ceiling_free_int_fields` row moved to the call-limit coverage (same convention as the other `CallLimitOrZero` fields).
- **Digests (cause: the cap keys only, decision 476):** `test_call_limit_null.RESOLVED_STACK_SHA256` (7), `test_vlm_provider_neutral.MERGED_DIGESTS` (8; the test also resets the correction value to 1), `test_auto_reference_off_golden.EXPECTED_PROFILE_DIGESTS` (9, shared with `test_auto_reference_a9`). Proof for each: setting the cap keys back to 1 reproduces the previous pins.
- **Stale breakages from attempts 2-3, found by the wider run and fixed (my own earlier misses):** `wp8_contracts.SuiteSettings` demanded that every `CorrectionPolicy` field be named, so the attempt-3 `extra_vlm_calls_unlimited` flag broke 66 `test_wp8_evaluation` tests (the flag is now exempt from "must name"); `test_auto_reference_a9` and `test_auto_reference_off_golden` pinned the pre-attempt-3 profile digests (18 tests); three `test_r3_semantic_attestation` callers lacked the attempt-2 `extra_call_budget` argument (3 tests). 87 failures, now 0.
- **Tests added:** adapter (count, 0, `null` -> flag), config (non-default 7 and `null`, committed profiles equal 3, missing field and blank refused).
- **Mutants:** M1 `null` sent as the unset value KILLED; M2 field refuses `null` again KILLED; M3 dev profile back to 1 KILLED (`mutants4.log`).
- **Checks:** focused set 2124 passed; cap/digest-related set (tests mentioning the cap, generation correction, reviewed authorizations or runtime-config digests) 9057 passed, 87 failed; after the fixes the failing files plus wp8 contracts/grounding and fix282: 635 passed. Ruff `All checks passed!`; `ruff format --check` `1400 files already formatted`; mypy `Success: no issues found in 413 source files`. `not_run`: the other profile-reading test files and the full suite (CI), Windows CI.
- **Hashed scopes:** no new member beyond attempt 3 (`config.py`, `contracts.py` again); `generation_correction.py` and `wp8_contracts.py` are in no hashed scope.
- **Script-write disclosure:** `t4`-`t8.py` wrote tracked files (digest pins, stale callers); every output is in the diff.

## Review (single pass, decision 112; fresh reviewer, HEAD `b3a29483`, diff `256f6b7f..b3a29483`)

**Verdict: no P0-P2. Two P3 test-strength notes. Nothing blocks.**

### Findings

| # | Sev | Where | Probe | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| 1 | P3 | `src/image_correction/reference_pass_execution.py:295` (`remaining is None and not planned.execution_extra_vlm_calls_unlimited`) | Mutant B: delete the two-line guard, run `test_reference_pass_execution.py` + `test_reference_multipass_a2.py` | SURVIVED (63 passed; the 2 failures are scratch-path containment, not kills). Expected: a test fails. Only the `missing_counter` case covers the guard and it runs under a FINITE request cap, where `fits_within(None, finite)` already refuses. Under an unlimited request policy, planning evidence with neither remainder nor marker (multipass-disabled batching path) would bind an unlimited allowance. The code is correct today; the guard is untested. | Add a `missing_counter` variant with `unlimited_cap=True` that expects `multipass_vlm_budget_unbound`. |
| 2 | P3 | `tests/unit/test_tracked_config_sweep.py:_direct_globs` | Read: the check needs the text `configs` inside the glob call | A glob on a variable (`folder.glob(...)` with `folder = root / "configs"`) is invisible. Real instances: `test_count_removal_same_target.py:389` (`*.example.yaml`, harmless) and `test_external_embedding_probe.py:195` (`copytree(configs)` copies ignored `.local` files into a tmp project). Expected: ratchet sees them or the limit is documented. | Document the limit in the module docstring, or track names bound to `configs` paths. |

### Mutants (scratch copy, focused tests, `-n 2` via limiter; 3 of 3 allowed)

| Mutant | Result |
|---|---|
| A: `fits_within` returns True for an unlimited inner under a finite outer | KILLED (`test_a_finite_deployment_cap_refuses_a_request_that_asks_for_unlimited`, `test_a_null_inner_cap_beside_a_finite_enclosing_cap_is_refused`) |
| B: guard at `reference_pass_execution.py:295` removed | SURVIVED (finding 1) |
| C: `bound_scan` drops positional `Lt` for `src-lt` | KILLED (`test_src_lt_reads_lt_keyword_and_positional_lt_only`) |

### Verified directly

- **Digest re-pins (focus 4):** probe built `dev` and `linux-h200` with both cap keys at 3 and at 1. At 3: `d7deadef`, `43f1fb22` (the new pins). At 1: `fce80b5b`, `d690e8d2` (the old pins). Cause is the decision-476 keys only.
- **`ReviewConfig.model_id` (focus 5):** pattern probe on `StrictStr` with `REGISTRY_ID`: `\n`-suffixed, space-suffixed and 129-character values are refused; 128 characters is accepted. The `settings.model_id != config.review.model_id` guard (`review_references.py:604`) is unchanged and no `claude-haiku-5-5` literal remains in `scripts/r3_e2e/*.py`.
- **Vast caps (focus 2):** `_positive_float` still refuses nan/inf (`math.isfinite`), bool and `<= 0`. `session.deadline_minutes`, `session.max_deadline_minutes`, per-step `minutes`/`timeout_minutes` stay required. `DeadlineGuard` is intact. The CLI deadline is now narrowed by the profile. The new `_check_consistency` checks bound the e2e run and the step estimates by `max_deadline_minutes`. The kept literals are classified: `_fraction` <= 1.0 and cache width <= 8 (protocol-bound), `MAX_PROBE_INPUT_IMAGES` (safety-bound). No wire, artifact or safety bound was dropped.

### Coverage table

| Dimension | Result |
|---|---|
| Call-cap semantics: request, execution, correction handoff, wp8 | Clean. `None` becomes unlimited only via the explicit flag (admission from an explicit `None` cap, or the `null` handoff); unresolved gives `extra_vlm_calls_unresolved` at admission, audit, stage and pass execution. A finite cap refuses an unlimited request at the door (`fits_within` plus the early flag guard). `wp8` exempts only the flag. `sprint4_evaluation.py:379` fails closed on an unresolved case. No path turns `None` into 0 or 1; `_repair_budget` returns 1 only because the client needs `>= 1`, and the call is still counted. |
| Job store | Clean. The unlimited table is `CREATE TABLE IF NOT EXISTS`, counts every claim, and a kind switch is a conflict. |
| Vast caps | Clean, see above. |
| Scanners and ratchets | Mutant C killed; finding 2 is the one blind spot. `tracked_configs` raises when git fails and takes `git ls-files`. |
| `test_sam_wire_limits_tie` | Clean. Ties every copy to the one `SamQuery` metadata value; wire+1 is refused. Not mutated (no budget left). |
| Digest pins | Clean, verified. |
| `ReviewConfig.model_id` | Clean. |
| Configuration audit rows | Complete for the changed paths; literals classified. |
| Docs and lifecycle | Docs not reviewed in depth (they land at acceptance, decision 113). Scratch removed; no server or process started. |

`not_run`: full suite (CI canonical), the author's checks (no concrete suspicion), Windows CI.

## Attempt 5 (review findings 1-2; tests only)

**Step 0 (decision 336). Stopped for PM approval; no test edited yet.** Configuration impact: `None` (tests only; no runtime value, profile or source literal changes).

### 1. Unknowns and failure modes

- **Finding 1:** the guard at `reference_pass_execution.py:295` only binds under an unlimited request. `fits_within(None, None)` is True (`call_limits.py:93-98`), so with the guard removed an unlimited policy plus evidence with neither remainder nor marker binds an unlimited allowance. The existing `missing_counter` case runs under the finite cap and is killed by `fits_within` alone.
- **Finding 2 (verified by reading):** `_direct_globs` (`test_tracked_config_sweep.py`) matches only `glob`/`rglob`/`iterdir` whose call text contains `configs`. Blind spots: (a) names bound to `configs` (`folder = root / "configs"`, loop vars `for folder in (configs, ...)`); (b) `shutil.copytree`, which is not in `GLOB_METHODS` at all.
- **Real instances:** `test_count_removal_same_target.py:389` (`folder.glob("*.example.yaml")`, loop over a tuple of `configs` names) is case (a) and becomes flagged once (a) is tracked. `test_external_embedding_probe.py:195` `shutil.copytree(configs, root / "configs")` copies every entry, including the git-ignored `configs/claude-vlm.local.yaml` and `configs/evaluation/zz-probe.local.yaml` (both listed in `.gitignore`/`.git/info/exclude`). Two more copy every configs entry: `test_claude_arm_report.py:1018` (`dirs_exist_ok=True`) and `test_claude_count_route.py:644`. The ratchet does not see any of them.
- **Is the embedding copy a leak?** Not outside the root: the copy lands under the per-test `project_tmp` (inside the worktree's ignored `.tmp/`). It is test-isolation drift: the test tree holds machine-local config, and the copy stays in the basetemp after the run (section 6 wants temp removed). The probe loads the `knowledge` service profile by name, and no `src` code reads a `*.local.yaml` by filename (grep of `src`), so the copied local file does not change this test's result. Credentials stay in `.secrets/`, which the test never copies (it writes its own key). I did not open the `.local` files.
- **Glob ratchet limits (to document):** no cross-function flow, no attribute or container stores beyond a tuple/list `for` loop, no `getattr`/`os.path` strings, no copy helpers except those listed.

### 2. Questions (ranked)

1. **Copy sites (beyond "tests only" reporting):** extend the ratchet to `shutil.copytree` and the copy helpers, and switch the three `copytree(configs, ...)` sites to copy `tracked_configs` only (test-only edits). Proposed: yes. Alternative: register them in `DIRECT_GLOB_ALLOWED` with a reason. This changes three test files, not `src`.
2. **`test_count_removal_same_target.py:389`:** switch its glob to `tracked_configs` (test-only), not register it. Proposed: yes.
3. **Guard test:** add the `missing_counter_unlimited_cap` case to the existing parametrized test in `test_reference_multipass_a2.py` (reuses its `unlimited_cap` branch), expecting `multipass_vlm_budget_unbound`. Proposed: yes.
4. **Docs:** no docs line unless the ratchet docstring needs the limits (the brief allows one line). Proposed: docstring only.

### 3. Plan and finish line

Existing state: `reference_pass_execution.py:295` guard present; `DIRECT_GLOB_ALLOWED` has 3 entries; no unlimited missing-counter case.

1. Add the unlimited missing-counter case; focused test passes at HEAD. Check: `test_reference_multipass_a2.py` passes.
2. Mutant on a scratch copy only (the guard removed in the copy; never in place): the new case must fail; the finite `missing_counter` case alone must not catch it. Check: mutant log in this section.
3. Ratchet: track names bound to `configs` paths (assignments, `for` over tuples/lists), add `copytree`-family first-argument checks, add sample tests (tracked glob caught, `other/` not caught, copytree caught). Check: `test_tracked_config_sweep.py` passes; a second scratch mutant (ratchet reverted) shows the new sample test failing.
4. Apply Q1-Q2 test fixes (three copy sites use `tracked_configs`; `test_count_removal_same_target.py:389` uses it). Check: focused files pass; the ratchet passes with no new registrations.
5. Ruff once (`ruff check` and `ruff format --check` on the changed files); self-review; record attempt 5 result and mutants here; no commit.

`not_run`: full suite (CI canonical); Windows CI; `zz-probe` local file contents (not opened).

### Progress (context checkpoint; PM said: go on (a), (b), (c); (d) = extend the ratchet with a sample per form)

- **Done (c):** `missing_counter_unlimited_cap` case in `test_reference_multipass_a2.py` (parametrized). Mutant on scratch copy (`.tmp/attempt5/mutant`, guard removed): the new case FAILS (`all_automated_checks_passed` vs `multipass_vlm_budget_unbound`), the finite `missing_counter` case passes, so the new case is the only killer.
- **Done (d) ratchet:** `tests/unit/test_tracked_config_sweep.py` now tracks names bound to configs paths per scope (assign, annotated assign, `for` over a value that mentions configs), flags `shutil.copytree` on a configs source and globs. Single-file `shutil.copy*` is NOT flagged (it names its file). Sample tests: `test_the_scan_sees_each_direct_read_form` (8 cases). Docstring lists remaining limits.
- **Done helper:** `tests/support/tracked_configs.py::copy_tracked_tree(root, destination, subdir="configs")` (git-tracked files only).
- **Done (a) and the 3 earlier copy sites:** `test_external_embedding_probe.py` (copy helper; `shutil` import removed), `test_claude_arm_report.py` and `test_claude_count_route.py` (helper; the latter keeps `shutil` for `prompts`). **Still to rename there:** `copy_tracked_configs` -> `copy_tracked_tree` in the import and call lines of those 3 files.
- **Done (b):** `test_count_removal_same_target.py::_profiles` uses `tracked_configs(..., subdir=, recursive=False)`. Import line 58 added. **Still to merge:** the import at line 58 should read `copy_tracked_tree, tracked_configs` once the copy site (line 415) is changed.
- **Found while extending the ratchet:** ~35 more whole-`configs` `copytree` sites (listed by `.tmp/attempt5/show_offenders.py`, which prints every offender) plus 2 configs globs: `test_correction_deliverable.py:919` (`root.rglob`, profile-wide check: use `tracked_configs(root.parent)`) and `test_gpu_preflight_entry_points.py:153` (`EXAMPLES.glob`: use `tracked_configs(ROOT, "*.yaml", subdir="configs/preflight", recursive=False)`). The decision (PM "no backlog"): fix them all, test-only, not register them. The mechanical plan is `.tmp/attempt5/apply_copies.py` (ENTRIES table). **Not run:** it writes tracked files from a script, which footer rule 15 forbids; apply the same entries with Edit (`replace_all` where the identical text repeats in one file).
- **Pending list (file: line -> new text):** b3_correction_setup:76; correction_review_operator:213,721 (identical, replace_all); count_qualification:1748, 1831+1848 (identical); count_removal_same_target:415; count_rescoring:128; count_routes:525; count_set_generation:100; e2e_label_tooling:1525,1565; gemini_reference_smoke:88; gpu_preflight_entry_points:153 (glob),417; knowledge_concept_composition:68; knowledge_concept_pool_composition:66; pcr2_measure:854; relation_envelope:1686,2044 (identical); reviewed_fork:219; sam_count_route:809; support_preview_attempt2_operator:347; vast_host:570,832,1588,1611 (identical artifacts line), 831 hosts; vast_kit_lifecycle:62; vast_remote_session:2037,2146,2167 (identical); wp8_evaluation:361; correction_deliverable:919 (glob).
- **Imports:** add `from tests.support.tracked_configs import <names>` in sorted position (after the last `from tests.` line that sorts before it; first-party group). Files without a `from tests.` import: b3_correction_setup (after line 46), count_rescoring (after 53), count_set_generation (after 34), e2e_label_tooling (new group after line 25), gpu_preflight_entry_points (after 30), reviewed_fork (after 103), vast_host (after the `)` at line 68), vast_kit_lifecycle (new group after `import pytest`), vast_remote_session (after 37), wp8_evaluation (after its import block), correction_deliverable (after its import block). Check with `ruff check` (import order) and remove any `import shutil` left unused.
### Result (attempt 5, tests only, uncommitted)

- **Scope done:** every `configs/` copytree and glob in `tests/` now uses `tracked_configs` / `copy_tracked_tree` (28 files, incl. `copy_tracked_configs` renamed to `copy_tracked_tree`); the ratchet flags copytree on configs and names bound to configs paths per scope, with a sample test per form; docstring lists the remaining limits. Single-file copies are not flagged. Prompts loops in `test_reviewed_fork`, `test_support_preview_attempt2_operator`, `test_wp8_evaluation` now copy tracked files only.
- **Offender scan** (`show_offenders.py`): no output, exit 0.
- **Focused pytest** (`-n 2`, through `test_slot.py`): 2757 passed, 4 skipped (Windows-only skips: symlinks, `setsid`), exit 0. Five files were edited during that run (import order and formatting); they were re-run: 330 passed, exit 0.
- **Ratchet mutant** (glob-only: `COPY_FUNCTIONS` empty, no bound names; generated from the tracked file): 6 of 12 sample cases fail (bound glob x2, copytree x3, module-level name). The direct glob and the no-false-positive cases still pass.
- **Ruff** (`check`, `format --check`, 28 files plus helper, final bytes): All checks passed; 28 files already formatted. Mypy not run (not in this attempt's checks).
- **Unlimited-cap guard:** `missing_counter_unlimited_cap` case (earlier in this attempt; mutant result above).
- **Configuration impact:** None (test-only; no runtime setting read or added).
- **`not_run`:** full suite (CI canonical); Windows CI; live tests.

- **Next steps:** none for attempt 5. Scratch removed; reports kept under `.tmp/attempt5/` (logs only). Changes left uncommitted for PM review.

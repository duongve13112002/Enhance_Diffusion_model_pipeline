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
| deployment VLM extras | `execution.max_extra_vlm_calls`, `correction.generation...` | required in `dev.yaml`, `linux-h200.yaml`, overlays (`1`) | `test_explicit_config_r255` (5) | `test_generation_correction_config`, runtime settings -1 | configurable (required, no default) |
| reviewer identity | `review.model_id` | `r3-e2e-collector.example.yaml:61` `claude-haiku-5-5` | `test_review_model_id_is_a_validated_profile_value` accepted value | empty, space-led, spaces, leading `-`, int, missing | configurable (was single-value `Literal`) |
| Vast `maximum=` ceilings | 52 rows | none yet | none | none | configurable, drop pending PM |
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

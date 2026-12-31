> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-BUNDLE-TTL task (A1 + A2 of `.tmp/pm-state/refpath-diag.md`; user decision 433; R-261, R-225; decisions 281, 315)

## Brief header

- **Goal:** a profile whose auto-reference bundle can expire before the deadline its horizon uses is refused at load; tracked profiles satisfy it.
- **Done check:** refusal/acceptance/override tests and the "áo tứ thân" allocation test pass; tracked-profile sweep passes; `test_evidence_hash_scopes.py` passes; ruff/mypy once clean; 3-6 mutants killed.
- **Scope:** `src/image_correction/config.py` (one validator), tracked `configs/**/*.yaml` that enable auto bundles, tests, docs (at acceptance), this file.
- **Run limit:** CPU only, no network/GPU/models, no commit. `*.local.yaml` read for keys only, never edited.
- **Trivial:** no.

## Research required before code

Answered from source (no external API): which deadline feeds each horizon; whether frozen_at is always at/after job start. Findings below under Step 0.

## Step 0

### 1. Unknowns and failure modes

- **Deadlines that feed a horizon (source-verified):**
  - Generation: `horizon = clock() + _remaining(run)` (`generation_pipeline.py:3462`), remaining is capped by `generation_pipeline.deadlines.job_seconds`.
  - Correction: `horizon = auto_reference_now() + (deadline_monotonic - monotonic())` (`auto_reference_execution.py:101`); `deadline_monotonic` is the attempt `work_deadline` = `min(correction.service.candidate_timeout_seconds, remaining job) - shutdown` (`candidate_coordinator.py:775-794`), so it is bounded by the job deadline `correction.service.job_timeout_seconds`.
  - `gemini_generator.py:346` uses the same generation horizon (rights expiry, no TTL). `concept_retrieval_service.py:360` is a catalogue rights horizon, not a bundle TTL.
- **Why the job deadline is the right bound:** a bundle is frozen inside the job (`frozen_at >= job start`), and every horizon is `<= job start + job deadline`. So `max_age_seconds >= job deadline` guarantees `expires_at > horizon` whenever rights never expire (tie only if `frozen_at == job start` to the clock tick; the profile margin covers it). The candidate timeout alone is not enough: a later candidate's `now` is far after `frozen_at`.
- **Where the check can live:** `KnowledgeAutoBundleSettings` does not see the job deadlines. `RuntimeSettings` holds `knowledge`, `generation_pipeline` and `correction`, so a `RuntimeSettings` after-validator (next to `validate_generation_retrieval_targets_own_knowledge`, `config.py:~10925`) is the resolved-settings place. A standalone knowledge-service profile or a remote client cannot be checked at load (no sibling deadline); the runtime horizon check stays as the guard (unchanged, never weakened).
- **Hash/requalification:** `config.py` is evidence-hashed. Changing it changes the code-scope hash; any recorded evidence bound to the old hash must be re-bound/requalified. I will name the exact scope after reading `test_evidence_hash_scopes.py` and `tests/unit` hash helpers, not assume it.
- **Risks:** many tracked profiles and test factories use `3600`; a new refusal can break fixtures in tests I do not own (`tests/config_factories.py`, `tests/unit/auto_reference_doubles.py`, `test_generation_retrieval_config.py`). `knowledge.bundle.max_age_seconds` (manual bundle, `reference_bundles.py:303`) is a second TTL; need to confirm whether any horizon consumes it.

### 2. Questions (ranked, with proposed answers)

1. Which deadlines does the rule cover? Proposed: `max_age_seconds >= max(generation_pipeline.deadlines.job_seconds, correction.service.job_timeout_seconds)` for the sections present, only when `knowledge.auto_bundle.enabled` and the section is in the same profile. Message names both keys and values.
2. Equality: PM changed it to strict `>` (the runtime drop is `expires_at <= horizon`, so equality is refused at load).
3. Margin for tracked profiles? Proposed: deadline + 600 s, classified `configurable` (profile value). 8 GB window and `dev.yaml`: 7800 (gen 7200, corr 4500); others raised only where they violate (to be listed after the sweep); `linux-h200.yaml` auto bundle (7200) already satisfies.
4. `knowledge.bundle.max_age_seconds` (manual bundle)? Proposed: report as swept with a verdict, not validated, unless a horizon consumes it.
5. Standalone `services/knowledge.example.yaml` has no job deadline to compare. Proposed: set its value to cover the largest consuming example, add a comment, no validator.

### 3. Plan

1. Read `test_evidence_hash_scopes.py`, `tracked_profiles.py`, factories; write the failing tests first (refusal per deadline kind, equality, above, non-default override, diag proving test with old 3600 vs adequate TTL).
2. Add the `RuntimeSettings` validator in `config.py` (one inequality, message with both keys and values).
3. Raise `max_age_seconds` in tracked profiles/examples that violate (list each), adjust factories/doubles.
4. Sweep `expires_at <=` and `max_age` uses; verdict per hit; list root-checkout `*.local.yaml` that violate (keys only) for the PM.
5. Run focused tests via `test_slot -n 2`, ruff, mypy once; 3-6 mutants on a scratch copy; clean `.tmp`.
6. Finish checks map to the done check above; docs once at acceptance (config docs, implementation-notes row).

## Configuration impact

- Operational value: `knowledge.auto_bundle.max_age_seconds` (existing key, `KnowledgeAutoBundleSettings`, range 1..31_536_000, explicit in every profile).
- New: a cross-field refusal against `generation_pipeline.deadlines.job_seconds` and `correction.service.job_timeout_seconds`. No new key, no default, no source constant.
- Profiles changed: tracked profiles/examples with auto bundle enabled that violate the rule (list in Steps).
- Evidence requalification: `config.py` code-scope hash changes (scope to be named after reading the hash tests).

## PM approval of Step 0 (change)

Strict `>`: `max_age_seconds <= deadline` is refused. Margin 600 s `configurable`. `knowledge.bundle.max_age_seconds` report only. Standalone knowledge examples: a value covering the largest consumer, comment, no validator.

## Steps

1. Validator `RuntimeSettings.validate_auto_bundle_outlives_job_deadlines` (`config.py`, after `validate_correction_references`): when `knowledge.auto_bundle.enabled`, refuse `max_age_seconds <= generation_pipeline.deadlines.job_seconds` and `<= correction.service.job_timeout_seconds` (each section only when present). Message names both keys and values.
2. Tracked profiles raised (disabled blocks too, so enabling one never meets the refusal): `dev.yaml`, `evaluation/r3-gen-8gb.example.yaml`, `evaluation/r3-gen-8gb-correction.example.yaml` 3600 -> 7800 (7200 + 600); `external-sglang-qwen-image-2-1.example.yaml` 3600 -> 4200 (3600 + 600); standalone `services/knowledge.example.yaml` and `external-knowledge.example.yaml` 3600 -> 7800 with a comment. Unchanged because already above deadline + 600: `linux-h200.yaml` (7200 vs 3600/4800), `external-vllm-omni-flux2-klein(-9b)`, `r1-*` (3600 vs 2400-3000).
3. Tests: new `tests/unit/test_auto_bundle_outlives_job.py` (12 tests); fixtures adjusted: `test_knowledge_auto_bundle_service.py::_dev_payload` (standalone service: no generation/correction sections), `test_knowledge_auto_bundle_inputs.py` (dev value 7800; override 1 -> 31_536_000), `test_auto_reference_off_golden.py` dev pin re-pinned.
4. Checks (all through `test_slot -n 2`, no `step.ps1` running): see Completion report.

## Completion report

- **Work completed:** A2 validator, A1 profile values, tests, class sweep, `*.local.yaml` list.
- **Rule and location:** `knowledge.auto_bundle.max_age_seconds > generation_pipeline.deadlines.job_seconds` and `> correction.service.job_timeout_seconds`, in `RuntimeSettings` (`config.py`), applied when `knowledge.auto_bundle.enabled`. Why the job deadline: a bundle is frozen inside the job (`frozen_at >= job start`) and every horizon is `<= job start + job deadline`; the candidate timeout alone is not enough (a later candidate's `now` is far after `frozen_at`). Strict because `expires_at == horizon` is dropped (`<=`); proved by the "frozen exactly at job start" test. Not checkable at load (the runtime check stays the guard): standalone knowledge profile, remote clients, a profile without the sibling section. The runtime horizon check is untouched.
- **Result and evidence:**
  - `test_auto_bundle_outlives_job.py`: 12 passed. Refusal at deadline-1 and equality for generation-only, correction-only and both sections; acceptance at +1; the stricter deadline decides; non-default 31_536_000 flows; disabled/standalone not constrained; tracked-profile sweep (disabled blocks included, margin >= 600); standalone examples cover the longest consumer. Diag proving test "áo tứ thân" (rights `expires_at None`, 7200 s job): TTL 3600 -> 0 sent and cap `reference_rights_expiring`; 7199 and 7200 (frozen at job start) -> 0; 7201 and 7800 -> 1 sent; frozen 1 s after start with 7200 -> 1; the correction twin has the same boundary; a denied editor right is never sent.
  - Related suites (no full suite): batch 1 (hash scopes, retrieval config, config, config-effect, profiles) 1047 passed before a fail-fast stop on the first failure below; batch 2 (auto-bundle, knowledge, generation-retrieval, hash scopes; 2371 tests) 2369 passed, 2 failed, fixed (dev digest pin, dev TTL expectation) and re-run 76 passed; batch 3 (profile/config suites, reference bundles) 923 passed, 2 skipped (symlinks unavailable on this host).
  - `ruff format --check` (src + 4 changed test files): `387 files already formatted`; `ruff check` on changed files: `All checks passed!`; `mypy` (project config, `src/image_correction`): `Success: no issues found in 383 source files`. Mypy over tests is not part of the project check and reports errors in other test modules, so it was not used as a gate.
  - Mutants (scratch copy, the new test file only, `-x`): M1 equality accepted, M2 generation deadline dropped, M3 correction deadline dropped, M4 disabled bundle checked, M5 message omits the TTL value, M6 dev TTL reverted to 3600: 6/6 KILLED.
- **Requalification caused by `config.py` (evidence scopes):** every evidence manifest is the full import closure of its root (`test_top_scope_equals_full_project_import_closure`), so each manifest listing `config.py` changes its code hash: `gemini_reference_smoke.IMPLEMENTATION_FILES` (gemini-reference), `flux2_private_http.IMPLEMENTATION_FILES` (flux-http), `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (qwen-http), `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (served), `.CAPACITY_ONE_IMPLEMENTATION_FILES` (capacity-one), `.GLOBAL_EDIT_IMPLEMENTATION_FILES` and `flux2_global_edit_qualification` (global edit), the `images_edit_qualification` / `images_edit_capacity_one_qualification` copies, `embedding_live_smoke._IMPLEMENTATION_FILES` and the `gemini_smoke` scope. Evidence bound to the previous hash of these must be rebound or requalified (no live run was repeated here). The pinned `runtime_config_sha256` of `configs/dev.yaml` also changed (9affdec1... -> 4725f785...); the other edited tracked profiles are not digest-pinned in tests.
- **Class sweep (`expires_at <=` and `max_age`):**
  - `generation_references.py:765`, `auto_references.py:427`: the defect sites; covered by A2, guard unchanged.
  - `gemini_generator.py:346`, `generation_references.py:807`, `auto_references.py:496`: entry or rights expiry vs horizon; a real rights expiry, not a TTL; no change.
  - `generation_pipeline.py:2769`, `auto_reference_stage.py:595`, `auto_reference_client.py:569`, `auto_reference_artifacts.py:301`, `reviewed_authorizations.py:1218/1361`, `reference_pipeline.py:151`: bundle expiry vs now at use; bundle age at use is below the job deadline, so TTL > deadline keeps them valid; covered by A2.
  - `reviewed_authorizations.py:1389`, `correction_jobs.py:2636`: the use-lease deadline is `min(bundle/authorization expiry, now + use_lease_ttl_seconds - margin)` (300 s in the profiles); a shorter lease is a per-dispatch cap by design, not a defect.
  - Integrity checks `knowledge_auto_bundles.py:515`, `reference_bundles.py:145/154`, `reviewed_authorizations.py:210`, `correction_jobs.py:5321`: ordering inside a record, not a TTL vs deadline; no change.
  - `knowledge.bundle.max_age_seconds` (manual bundle, `reference_bundles.py:303`, 3600 in the profiles): no horizon consumer found (horizons exist only in the auto-bundle sites above); reported, unchanged.
- **Root-checkout `*.local.yaml` violating the rule (keys read only, not edited; the PM patches).** All have `knowledge.auto_bundle.max_age_seconds: 3600`, `generation_pipeline.deadlines.job_seconds: 7200`, `correction.service.job_timeout_seconds: 4500.0`; they need a value above 7200 (proposed 7800).
  - `enabled: true` (refused after this change): `configs/evaluation/r3-gen-8gb-w4-edit-haiku-global.local.yaml`, `r3-gen-8gb-w4-edit-haiku.local.yaml`, `r3-gen-8gb-w4-edit-merged.local.yaml`, `r3-gen-8gb-w4-global-q.local.yaml`, `r3-gen-8gb-w4-haiku-verify.local.yaml`, `r3-gen-8gb-w4-haiku.local.yaml`, `r3-gen-8gb-w4-qwen.local.yaml`, `r3-w4-s6-flux2.local.yaml`.
  - `enabled: false` (same defect once enabled): `r3-gen-8gb-w4-edit.local.yaml`, `r3-gen-8gb-w4-gen.local.yaml`.
  - `r3-concept-eval-gemma2-gpu-wt2.local.yaml` has 3600 but no job deadlines (fine); the rest have no `auto_bundle` block.
- **Problems, risks and remaining work:**
  - The 8 enabled profiles above fail to load until patched, so evaluation runs using them wait for the PM patch.
  - A running knowledge service keeps freezing 3600 s bundles until restarted with the new value.
  - A combined profile whose retrieval client points at a remote service is still checked against its own local TTL (stricter than needed; kept simple, one rule).
  - Docs (configuration docs, implementation-notes row) are not updated: workflow rule 113 does that once at acceptance. `AGENTS.md`/`CLAUDE.md` unchanged.
  - Not run: full suite (worktree rule), GPU or live runs, `step.ps1`.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which deadline feeds each horizon | `generation_pipeline.py:3461-3462`, `auto_reference_execution.py:100-102`, `candidate_coordinator.py:775-794` at `0769e30f` | raw | generation: remaining job time; correction: attempt `work_deadline` <= remaining job time | source-verified |
| Where `frozen_at` sits relative to the job | `knowledge_auto_bundles.py:1096`, `generation_pipeline.py:3449-3462` | raw | the bundle is frozen in the retrieval stage, after the job start | source-verified |
| A `ValueError` in a `model_validator(mode="after")` surfaces in `ValidationError` text | existing `RuntimeSettings` validators; new tests run | raw | message is in `str(error.value)` | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Bundle lifetime vs job deadline | `knowledge.auto_bundle.max_age_seconds` vs `generation_pipeline.deadlines.job_seconds` and `correction.service.job_timeout_seconds` | `RuntimeSettings.validate_auto_bundle_outlives_job_deadlines`, strict `>`, names both keys and values | dev, r3-gen-8gb (+correction) 7800; sglang 4200; knowledge examples 7800 | override: `test_a_non_default_ttl_far_above_both_deadlines_flows_through` (31_536_000); refusal: `test_a_ttl_not_above_the_deadline_is_refused_and_one_second_above_is_accepted` (deadline-1 and equality, three section shapes) | Configurable |
| Margin 600 s | no source value; each profile holds its TTL | sweep asserts `max_age >= deadline + 600` | all tracked profiles | `test_every_tracked_profile_ttl_exceeds_its_own_deadlines_with_the_margin` | Configurable (`MARGIN_SECONDS` in the test is test-only) |
| `max_age_seconds` range 1..31_536_000 | `KnowledgeAutoBundleSettings` | unchanged | unchanged | existing `test_knowledge_auto_bundle_inputs.py` | Safety-bound (existing, untouched) |
| New source literals | none added | n/a | n/a | n/a | none |

## Handoff

- **Current status:** implemented in worktree `r3-bundle-ttl`, uncommitted; checks above are green.
- **What was already done:** validator, six profile values, 12 new tests, three fixture/pin fixes, 6/6 mutants, ruff/mypy clean, class sweep and local-profile list.
- **What the next agent must do:** the PM patches the 8 enabled (+2 disabled) `*.local.yaml` to 7800, reviews and commits, rebinds the evidence scopes named above before the next qualified run, updates docs once at acceptance, restarts any knowledge service started with 3600.
- **What must not be repeated:** the class sweep, the six mutants and the three test batches; never weaken the horizon check.

## Fix round 1 (decisions 433 A1+A2, 112, 130, 315; R-225, R-261)

Uncommitted in worktree `r3-bundle-ttl` (head `00040e99`); the PM commits. Class fixed: every field that feeds a bundle's lifetime (`expires_at = min(frozen_at + max_age_seconds, entry rights expiries)`; the service only selects entries whose rights last `min_rights_validity_seconds` past the freeze) must outlive the largest protected deadline plus a profile margin, and a bundle that still lapses at the horizon is told apart by cause.

### Findings (each re-read in source)

| Id | Verdict | Evidence | Fix |
|---|---|---|---|
| F-01 P0 | confirmed | `knowledge_auto_bundles.py:1096` (`expires_at` is the min of the age limit and the rights expiries), `:991` (selection needs rights past `evaluated_at + min_rights_validity_seconds`) | `min_rights_validity_seconds` is validated like `max_age_seconds`; tracked profiles raised (dev, r3-gen-8gb 7800; sglang 4200; correction profile and two standalone knowledge examples 12300) |
| F-02 P1 | confirmed, formula differs | `generation_pipeline.correction.mode == "after_generation"` reuses the frozen generation bundle (`validate_generation_correction_boundary` requires the `correction` block). The allocation horizon is the attempt `work_deadline` <= the correction job `deadline_at = now + job_timeout_seconds` (`correction_runtime.py:524`, `candidate_coordinator.py:774-795`); `generation_pipeline.correction.timeout_seconds` only cuts the stage (`generation_pipeline.py:4302`). The correction job starts after the generation job, so the protected deadline is `generation job_seconds + correction.service.job_timeout_seconds` (11700 s for `r3-gen-8gb-correction`, stricter than the reviewer's 10800) | chained key in the validator; `r3-gen-8gb-correction.example.yaml` 12300 for both lifetimes |
| F-03 P1 | confirmed | a remote knowledge service cannot be read at load; the runtime check reported `dropped_rights_expiring` for a TTL cause | `bundle_lapse(bundle, horizon)` (`knowledge_auto_bundles.py:1113`) separates `ttl` from `rights`; new outcome `dropped_bundle_ttl_insufficient` (generation cap `bundle_ttl_insufficient`; the correction path reports the outcome, and `bundle_ttl_insufficient` is in `CORRECTION_UNLIFTABLE_CAPS`); record `retrieval.bundle_ttl = {bundle_expires_at, horizon}`; per-asset rights expiry stays `dropped_rights_expiring`; fail closed (whole set dropped, text-only, as before) |
| F-04 P2 | confirmed | the 600 s margin lived in tests only | required `knowledge.auto_bundle.deadline_margin_seconds` (`StrictInt`, `ge=1`, no source default, no `le=`); both lifetimes must be >= protected deadline + margin; margin must be >= `correction.references.expiry_safety_margin_seconds` when references are `auto` (dispatch refuses inside that margin, `reviewed_authorizations.py:1364-1369`); 600 in all 14 tracked profiles with `knowledge.auto_bundle` |
| F-05 | done | sweep below | |
| F-06/F-07 | confirmed | | tests are labelled (A validator, B runtime-double regression guards, C property); error text names the exact outcome (`dropped_bundle_ttl_insufficient` / `dropped_rights_expiring`) |

### Class sweep (lifetime fields and consumers of a frozen bundle)

| Site | Consumer / field | Verdict |
|---|---|---|
| `generation_references.py:770` | generation allocation whole-set drop at the retrieval horizon | defect site; cause now split (`bundle_lapse`) |
| `auto_references.py:428` | correction allocation whole-set drop at the attempt horizon | defect site; same split |
| `gemini_generator.py:346`, `generation_references.py` / `auto_references.py` per-entry rights checks | entry rights vs horizon | real rights expiry, `dropped_rights_expiring`, unchanged |
| after-generation correction (`generation_pipeline.py:3507`, `correction_runtime.py:524`) | reuses the generation bundle in a later job | defect (F-02); chained deadline rule |
| standalone correction attempts (`candidate_coordinator.py:774-795`) | horizon <= correction job deadline | covered: `correction.service.job_timeout_seconds` rule |
| retries / later passes (`reference_pass_execution`) | recheck the horizon against the same frozen bundle | covered by the same deadlines; test expectation moved to the TTL cause |
| `generation_pipeline.py:2769`, `auto_reference_stage.py:595`, `auto_reference_client.py:569`, `auto_reference_artifacts.py:301`, `reviewed_authorizations.py:1218/1361`, `reference_pipeline.py` | bundle expiry vs now at use | bundle age at use is below the protected deadline, so the rule keeps them valid; no change |
| `reviewed_authorizations.py:1364-1369` | dispatch margin `expires_at - expiry_safety_margin_seconds > now` | defect class (margin smaller than the safety margin); validator rule added |
| use lease (`reviewed_authorizations.py:1389`, `correction_jobs.py:2636`) | `min(expiry, now + use_lease_ttl_seconds - margin)` | per-dispatch cap by design; no change |
| store purge (`correction_jobs.py:2856`) | purges at expiry, after the job | not a deadline consumer; no change |
| integrity checks (`knowledge_auto_bundles.py:515/1383`, `reference_bundles.py:145-156`, `reviewed_authorizations.py:210`, `correction_jobs.py:5321`) | ordering inside a record | not a TTL vs deadline; no change |
| `knowledge.bundle.max_age_seconds` (manual bundle, `reference_bundles.py:303`) | no horizon consumer | unchanged |
| remote knowledge client (`auto_reference_client.py`) | service lifetimes unknowable at load | runtime check only; now distinct failure (F-03) |

### Checks (all through `test_slot -n 2`; no `step.ps1` running; `.venv` only, `PYTHONNOUSERSITE=1`, worktree `src` on `PYTHONPATH`)

- New `test_auto_bundle_outlives_job.py`: 30 passed (validator refusal/override per rule and field, runtime-double regression guards, derandomized `ci` Hypothesis property: no (TTL, rights, margin, deadlines, mode) combination loads unless each lifetime >= largest protected deadline + margin).
- Batch A (new test, golden pins, allocation, execution, pass execution, generation references/retrieval, correction skip, hash scopes): 390 passed.
- Batch B (auto-reference suites, config/config-effect, profile suites, knowledge auto-bundle, generation pipeline config/wiring, r3 profiles, explicit config): 1 failed, 1885 passed, 38 skipped (symlinks unavailable; profile has no editor section). The failure, `test_r3_gpu_runbook_profiles.py::test_profile_c_is_e_with_generate_then_correct_and_loads`, compared the correction profile with profile E and now differs by the two lifetimes; fixed by asserting C's lifetimes are larger and comparing the rest. File re-run: 6 passed.
- Not run: full suite (worktree rule), GPU/live runs, mypy over tests (not a project gate).
- Output of `ruff format --check` (18 changed `.py` files): `18 files already formatted`; `ruff check`: `All checks passed!`; `mypy src/image_correction`: `Success: no issues found in 383 source files`. (An earlier `ruff format` reformatted 2 files; the batch results were produced before, whitespace only.)
- Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, focused tests, `-x`, 2 workers), 9/9 KILLED: M1 margin term dropped; M2 min_rights check dropped; M3 chained sum ignored; M4 dispatch safety-margin check dropped; M5 `bundle_lapse` never reports rights; M6 `bundle_lapse` always rights; M7 generation cause swapped; M8 correction cause always rights; M9 `r3-gen-8gb-correction` min_rights reverted to 7800.

### Configuration audit delta

| Operational value | Config path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Bundle margin | `knowledge.auto_bundle.deadline_margin_seconds` | required `StrictInt ge=1`, missing refused (`require_explicit_profile`), no source default or cap | 600 in all 14 tracked profiles | `test_auto_bundle_outlives_job.py` (override 1..3000 in the property; missing and `0` refused); `test_knowledge_auto_bundle_inputs.py` | configurable |
| Rights lifetime | `knowledge.auto_bundle.min_rights_validity_seconds` | `>= protected deadline + margin` | see F-01 | refusal at required-1, acceptance at required, three section shapes | configurable |
| Chained deadline | derived from `generation_pipeline.deadlines.job_seconds` + `correction.service.job_timeout_seconds` (after_generation) | the larger protected deadline decides | `r3-gen-8gb-correction` 12300 | refusal at chained-1 | configurable |
| Margin vs dispatch margin | `correction.references.expiry_safety_margin_seconds` | `deadline_margin_seconds >=` it when references are `auto` | 600 >= profile value | refusal test | configurable |
| New outcome and cap strings | `dropped_bundle_ttl_insufficient`, `bundle_ttl_insufficient`, record key `retrieval.bundle_ttl` | closed enums; `CAP_REASONS` and `CORRECTION_UNLIFTABLE_CAPS` pinned by tests | n/a | cap-list and allowlist tests | protocol-bound |

### For the PM

- **Preflight (branch `r3-run-preflight-20261021`):** add `dropped_bundle_ttl_insufficient: LOSS` to `DROP_OUTCOMES` in `scripts/r3_e2e/preflight_check.py`. The new generation cap `bundle_ttl_insufficient` and the record key `retrieval.bundle_ttl` appear in results.
- **Requalification:** `config.py` is in every evidence manifest's import closure (same list as the original round: gemini-reference, flux-http, qwen-http, served, capacity-one, global edit, the two `images_edit_*` copies, embedding live smoke, `gemini_smoke`). The changed modules `generation_references`, `auto_references`, `auto_reference_evidence`, `knowledge_auto_bundles`, `generation_pipeline`, `generation_correction_skip` are in the closures of the generation/correction manifests too. Evidence bound to the old hashes must be rebound. Pinned `runtime_config_sha256` changed for 8 profiles in `test_auto_reference_off_golden.py`: for 7 the margin key alone explains it (digest with the key removed equals the old pin); `dev.yaml` also changed `min_rights_validity_seconds` 3600 -> 7800 (old pin `4725f785...`).
- **Root-checkout `*.local.yaml` that now fail to load (read only, not edited).** All 12 files with a `knowledge.auto_bundle` block (all under `configs/evaluation/`) need `deadline_margin_seconds: 600` after `min_rights_validity_seconds`. The enabled ones also need lifetimes (the validator ignores disabled blocks):
  - Enabled, standalone generation (`job_seconds: 7200`, `correction.service.job_timeout_seconds: 4500`, no after_generation), `max_age_seconds: 7800` is already enough: `r3-gen-8gb-w4-qwen`, `r3-gen-8gb-w4-haiku`, `r3-gen-8gb-w4-haiku-verify`, `r3-w4-s6-flux2` need `min_rights_validity_seconds: 3600 -> 7800` (or higher) and the margin key.
  - Enabled with `generation_pipeline.correction.mode: after_generation` (7200 + 4500 + 600 = 12300): `r3-gen-8gb-w4-edit-merged`, `r3-gen-8gb-w4-edit-haiku`, `r3-gen-8gb-w4-edit-haiku-global`, `r3-gen-8gb-w4-global-q` need `max_age_seconds: 7800 -> 12300`, `min_rights_validity_seconds: 3600 -> 12300` and the margin key.
  - Disabled (margin key only; when enabled they need the same values as above, `r3-gen-8gb-w4-edit` is after_generation so 12300, `r3-gen-8gb-w4-gen` 7800): `r3-gen-8gb-w4-edit`, `r3-gen-8gb-w4-gen`, `r3-cosine-calib-embed`, `r3-concept-eval-gemma2-gpu-wt2` (the latter two have no job deadlines).
- **Caveats:** a remote knowledge service cannot be checked at load, so its TTL surfaces at run time as `dropped_bundle_ttl_insufficient` with the bundle's `expires_at` and the horizon in `retrieval.bundle_ttl` (distinct from a rights expiry); a running knowledge service keeps its old lifetimes until restarted. Docs (configuration docs, `implementation-notes.md`, `AGENTS.md`/`CLAUDE.md` unchanged) are deferred to acceptance (rule 113).
- **Handoff:** Current status: implemented, uncommitted, checks green. Already done: all findings, sweep, tests, 9 mutants. Next: the PM patches the 12 local profiles, adds the preflight loss, commits, requalifies. Do not repeat: the sweep, the mutants and the two test batches.

### Implementation notes (during the round)

- Findings verified in source: F-01 confirmed; F-02 confirmed, formula differs (below); F-03 confirmed; F-04 confirmed; F-05 confirmed (sweep redone); F-06/F-07 confirmed.
- F-02 horizon: the after_generation correction runs a correction job with its own deadline (`correction_runtime.py:524` `deadline_at = now + job_timeout_seconds`); the allocation horizon is the attempt `work_deadline` <= that job deadline (`candidate_coordinator.py:774-795`), NOT `generation_pipeline.correction.timeout_seconds` (that only cuts the stage, `generation_pipeline.py:4302`, and starts after selection, independent of generation deadlines). So the protected deadline = `generation job_seconds + correction.service.job_timeout_seconds` (11700 s for r3-gen-8gb-correction, stricter than the review's 10800). `validate_generation_correction_boundary` already requires the `correction` block for after_generation.
- Code done: `KnowledgeAutoBundleSettings.deadline_margin_seconds` (required, ge=1); validator rewritten (`max_age_seconds` and `min_rights_validity_seconds` >= protected deadline + margin; margin >= `correction.references.expiry_safety_margin_seconds` when references mode is auto, because dispatch checks `expires_at - margin > now`, `reviewed_authorizations.py:1367`); `bundle_lapse()` in `knowledge_auto_bundles.py`; new allocation outcome `dropped_bundle_ttl_insufficient` (cap reason `bundle_ttl_insufficient`) in `generation_references.py`, `auto_references.py`, `auto_reference_evidence.py`, the `generation_correction_skip.py` allowlist; pipeline record `retrieval.bundle_ttl` (bundle_expires_at, horizon) in `generation_pipeline.py`.
- Profiles done: margin 600 in all 14 tracked profiles with `knowledge.auto_bundle`; min_rights raised in dev/r3-gen-8gb (7800), r3-gen-8gb-correction + two standalone knowledge examples (12300), sglang (4200); r3-gen-8gb-correction max_age 12300.
- Tests edited: test_auto_bundle_outlives_job (rewritten), test_knowledge_auto_bundle_inputs, test_generation_retrieval_config, test_knowledge_auto_bundle_service, test_generation_references, test_generation_retrieval, test_auto_references, test_auto_reference_execution, test_reference_pass_execution (TTL cause expectations), test_auto_reference_off_golden (8 digest pins), test_r3_gpu_runbook_profiles (profile C vs E lifetimes).

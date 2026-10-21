# R3-RUN-PREFLIGHT task (user decision 432(2); R-261, R-225, decisions 420, 430, 236)

## Brief header

- **Goal:** read-only CLI that checks ONE finished job record and exits non-zero on FAIL, so no full run starts on a job that dropped references, discarded the enhanced prompt, or used a different verifier route than the profile.
- **Done check:** CPU tests for PASS and each FAIL code; fixture of the real 2026-10-17 shape gives `references_missing`; hand runs on `req-gen-07` and `req-gen-08` pasted below; `test_slot -n 2`, 3-6 mutants, ruff, mypy once.
- **Scope:** `scripts/r3_e2e/preflight_check.py`, `tests/unit/test_r3_e2e_preflight.py`, this file. No runner edit, no `src/` edit, no commit.
- **Run limit:** CPU only; no GPU, network, provider call or store write.
- **Trivial:** no.

## Step 0

### Findings behind the plan (source-verified in this worktree at `0769e30f`, plus the real record)

- **Record shape.** `job.json.record` holds `retrieval.reference_trim` (`sent`, `dropped[{keyword_id, reference_asset_id, outcome}]`, `limit`, `sha256`), `retrieval.status`/`references`, `prompt.lineage`, `request`, `merged_vlm`. `terminal.json` repeats `reference_trim`, `claude_job_escalation`. `calls.json` has `claude.status` and `gemini` counts.
- **req-gen-07 as recorded:** `retrieval.status=text_only`, `references=0`, `sent=[]`, `dropped` = two assets of keyword `G2`, outcome `dropped_rights_expiring`; the cap `reference_rights_expiring` is on the label. So the refs were found and then dropped by the rights-validity horizon (`generation_references.py:805-808`), not never found. The gate must name that cause.
- **Prompt:** `prompt.generator_prompt_sha256 == original_prompt_sha256`, `enhanced_prompt_sha256=null`, `lineage.enhancement_status=fallback`, `lineage.reason=candidate_ledger_structured_incomplete`, `lineage.origin=merged_vlm`. Reason strings come from `prompt_enhancement.py` (`preservation_proven` at 631/1482; `candidate_ledger_structured_incomplete` at 645/1553).
- **Verifier route is not in the per-job record.** `job.json` has only enhancer-lineage fields (`verification_calls=0`, `verification_call_budget=1`, `verification_prompt=null`), not the candidate verifier's provider/model. The arm-level `vlm-arm.json` (`roles[verification] = qwen35-2b / qwen`) and `environment.json` (`config`, `config_file_sha256`) sit one and two levels above the job directory. Profile side: `settings.verification.provider_id` (`qwen` | `claude-api`) and `.model_id` (`config.py:8575-8589`).
- **Knowledge store has no read-only opener.** `KnowledgeStore.__init__` creates directories, takes a `BEGIN IMMEDIATE` write transaction in `_initialize` (`knowledge_store.py:961-1090`) and may migrate schema versions 1-3. Reads (`get_current`, `list_current`, `read_snapshot`) are fine once opened. Opening the live store therefore can write.
- **Asset facts available through the API:** `KnowledgeRecord.lifecycle_state` (`active`), `review.state` (`approved`), `AssetPayload.asset` (`ReferenceAsset`), and the joined rights policy (`RightsPolicyPayload`, actions incl. `use_as_editor_input`, `expires_at`). The "user approved" flag is `review.reviewed_by == USER_REVIEWER` (`review_references.py`, to confirm in step 1).
- **Runner wiring:** `run_generation_e2e.py` already writes `job.json`/`terminal.json` per job under the arm directory and has a one-job-then-continue structure; calling the gate is a `subprocess`/function call after the first job and before the loop continues. Cheap (about 20 lines plus a profile flag); left as follow-up as instructed.

### 1. Unknowns and failure modes

- Opening the store writes (above). Mitigation needed or the tool is not read-only.
- Verifier identity is absent from the job record; a literal reading of (c) fails every existing job closed.
- "Concept matched for a mandatory requirement" is not stored per job beyond the trim list (`keyword_id`, asset id); the bundle itself (`bundle_sha256`) is not persisted in the job dir.
- Rights expiry is a deliberate safety drop. If the store says the asset is active, approved and editor-use-granted but expires inside the horizon, the gate still must FAIL (the run would waste), with the cause shown, because the user decides renewal, not the gate.
- Windows paths, JSON with unknown/missing fields, truncated files, `sha256` of trim not matching (use `reference_trim_problem`, `generation_references.py:1032`, to avoid a second parser).
- Old-record versions: gate must refuse any `contract` other than the ones I list.

### 2. Questions (ranked, with proposed answers)

1. **Store access.** The only existing opener writes. Proposal: open `KnowledgeStore` on a byte copy of `knowledge.db` (+`-wal`/`-shm` if present) under `<worktree>/.tmp/r3-run-preflight/`, never the live path; the live files are only read for the copy; the copy is deleted on exit. No raw SQL. Alternative (reject unless you prefer it): `sqlite3` `mode=ro` plus `KnowledgeRecord` validation, i.e. raw SQL against a table layout the repository owns.
2. **Verifier identity (check c).** Proposal: the check compares the profile (`settings.verification.provider_id/model_id`, loaded through `load_runtime_settings`) with the arm's `vlm-arm.json` role `verification` (found by walking up from the job dir to a bounded 3 levels, or `--arm-file`). A record whose job dir has no such file, or a role mismatch, FAILs `verifier_identity_unrecorded` / `verifier_route_mismatch`. "Configured but 0 calls": FAIL `verifier_not_called` when the profile enables a verifier and the job has candidates but the record shows no verification stage in `timeline` or `claude.status` `not_configured` for a `claude-api` verifier. Is arm-file sourcing acceptable, or do you want the runner to start writing the verifier identity into `job.json` first (a `src/` change, out of this scope)?
3. **Matched-concept source.** Proposal: use the trim `dropped` list plus `merged_vlm.retrieval.sent`; if `retrieval.sent > 0` but `trim.sent` is empty and `dropped` is empty, FAIL `references_unexplained`. No bundle read.
4. **Prompt allowlist.** Proposal, CLI/profile value `--allowed-prompt-reasons` default file `configs/evaluation/preflight.example.yaml`: `preservation_proven` only; and `generator_prompt == original` is PASS only when `enhancement_status` is `not_requested`/`off` (exact tokens to confirm from `prompt_enhancement.py`) or the profile has enhancement off. Everything else, including `candidate_ledger_structured_incomplete`, FAIL `prompt_unenhanced`. Confirm that the allowlist is data in a small YAML, not a source constant.
5. **Edit records.** Proposal: (a) applies where the edit record carries a `reference_trim`/references field; (b) applies where `prompt.lineage` exists; (c) applies identically. Fields absent on an edit record FAIL closed unless the check is declared `not_applicable` for that job kind in the same YAML. I will list the exact applicable checks after reading an edit `job.json` in step 1 (read-only, no runtime effect).

### 3. Plan

| Step | Work | Finish check |
|---|---|---|
| 1 | Read one edit record, `review_references.py` (user reviewer id), rights policy join; confirm tokens. | Notes in `## Steps`. |
| 2 | `preflight_check.py`: dataclass `Finding(check, code, detail)`, loader (bounded JSON, fail-closed), three checks, JSON verdict on stdout, exit 0/1 (2 for unreadable input). Store access per Q1; profile via `load_runtime_settings`. | `--help` works; ruff/mypy clean. |
| 3 | Tests with synthetic records: PASS; each code (`references_missing`, `references_unexplained`, `prompt_unenhanced`, `verifier_route_mismatch`, `verifier_identity_unrecorded`, `verifier_not_called`, `record_unreadable`, `field_missing`); fixture copied from req-gen-07 gives `references_missing`; store tests use a tiny `KnowledgeStore` built in the tmp dir. Override and refusal tests for the allowlist file. | `test_slot -n 2` green. |
| 4 | Hand runs on `req-gen-07`, `req-gen-08`; outputs pasted below. | Outputs in this file. |
| 5 | 3-6 mutants on changed lines (scratch copy), ruff format check, mypy once, cleanup `.tmp/r3-run-preflight/`. | Report. |

**Location:** `scripts/r3_e2e/preflight_check.py` sits with the other window tools (`run_generation_e2e.py`, `knowledge_export.py`), uses the same `tool_config` helpers and the `if TYPE_CHECKING or __package__` import pattern, and is runnable as a script.

**Literal classes (planned):** exit codes and reason-code strings `protocol-bound`; record keys `protocol-bound`; max JSON bytes `configurable` (CLI, default from `tool_config`'s bound if one exists, else a YAML value); prompt-reason allowlist, arm-file search depth `configurable` (YAML). No threshold in source.

## Configuration impact

- New tool settings only: preflight YAML (`allowed_prompt_reasons`, `arm_file_search_depth`, `max_record_bytes`, applicable checks per job kind), `--profile` (existing runtime profile, already validated by `load_runtime_settings`), `--knowledge-db`/`--blob-root` taken from the profile's knowledge settings. No runtime/`src/` setting changes, no model, device, GPU or provider use. Override and refusal tests per the Configuration audit below (to be filled at handoff).

## Steps (PM go received; Q1 scratch copy, Q2 arm-file route, Q3-Q5 as proposed)

1. Read an edit record: every 2026-10-17 edit `job.json` is about 450 bytes with no `record`, so no trim, no lineage, no timeline. Edit jobs: references and prompt are `not_applicable` (YAML), the verifier check runs and fails closed on the missing `record.timeline` (`field_missing`). Edit records therefore always FAIL today, which is true (`editor_mask_required`, nothing verified).
2. Wrote `scripts/r3_e2e/preflight_check.py` (checks, scratch store, CLI) and `configs/evaluation/r3-preflight.example.yaml`. Store: byte copy of `knowledge.sqlite3` (+`-wal`) into `<tool repo>/.tmp/r3-run-preflight/<mkdtemp>/`, `KnowledgeStore` opened on the copy only, copy removed in `finally`.
3. req-gen-08 showed a second failure shape (Haiku `claude_deadline_exceeded`, retrieval and enhancement skipped), so added codes `retrieval_skipped` and `prompt_enhancement_skipped`.
4. Wrote `tests/unit/test_r3_e2e_preflight.py` (49 tests): PASS, every code, the real req-gen-07 shape, config override and refusal, one Hypothesis property, a real tiny `KnowledgeStore` for the asset facts, source bytes and mtime unchanged by the scratch copy.
5. Checks: tests 49 passed (`test_slot -n 2`, 4.3 s); mutants 7/7 killed; ruff and mypy below; hand runs below.

### Reason codes (verdict `failures[].code`)

| Check | Code | Meaning |
|---|---|---|
| any | `record_unreadable` | `job.json`/`terminal.json` missing, not JSON, duplicate key, not an object, over `max_record_bytes` |
| any | `field_missing`, `field_invalid` | a field the check reads is absent or has the wrong type |
| references | `references_missing` | 0 references carried, at least one dropped asset is active, approved, user-approved and editor-use granted in the store |
| references | `references_unexplained` | retrieval sent concepts, the trim lists nothing sent and nothing dropped |
| references | `retrieval_skipped` | `record.retrieval.status == skipped` (names the reason and `merged_vlm.failure`) |
| references | `reference_trim_invalid`, `field_inconsistent`, `terminal_job_mismatch` | trim digest or shape wrong (`reference_trim_problem`), `retrieval.references` differs from `trim.sent`, `terminal.json` trim differs from `job.json` |
| references | `store_unreadable` | the scratch store could not be opened or read |
| prompt | `prompt_unenhanced` | generator prompt equals the original and the lineage is not `accepted` with an allowlisted reason |
| prompt | `prompt_binding_mismatch` | prompt hashes disagree, or a changed prompt is not the accepted enhanced prompt |
| prompt | `prompt_enhancement_skipped` | `lineage.skipped` present |
| verifier | `verifier_identity_unrecorded` | arm files missing within the search depth, or not exactly one `verification` role |
| verifier | `profile_not_the_run_profile` | sha256 of the given profile differs from `environment.json.config_file_sha256` |
| verifier | `verifier_route_mismatch` | arm-file provider/model differs from `settings.verification` |
| verifier | `verifier_not_called` | no (or zero-length) `verification` timeline stage; for `claude-api` also no counted job call |

Exit codes: 0 PASS, 1 FAIL, 2 the gate cannot run (bad config, unsafe scratch dir, unreadable profile; JSON still printed).

### Hand runs (profile `r3-gen-8gb-w4-haiku.local.yaml`, `--root` the main checkout read-only, config the example YAML; exit 1 both)

- `runs/r3-gpu4/20261017-w4/arms/haiku-gen/req-gen-07`: FAIL.
  - `references_missing`: 0 sent; both dropped `G2` assets (`asset-7775f4b6cd75a643`, `asset-b88ca3c4eb527c18`, outcome `dropped_rights_expiring`) are usable in the store (`problems: []`); the store's rights policy `expires_at` is null.
  - `prompt_unenhanced`: `enhancement_status=fallback`, `reason=candidate_ledger_structured_incomplete`, `origin=merged_vlm`.
  - `profile_not_the_run_profile`: given sha `9f0189e3...`, run sha `c24e210d...`. The profile file was last written 2026-10-18 07:51 local, after the haiku-gen job, so the comparison is correct and a historical record cannot reach the provider/model comparison. Not tested on a real record; tested by the unit tests only.
- `.../req-gen-08`: FAIL. `retrieval_skipped` (`reason=ledger_untrusted`, `merged_vlm_failure=claude_deadline_exceeded`), `prompt_enhancement_skipped` (`ledger_untrusted`), `profile_not_the_run_profile` (same hashes).
- Scratch after both runs: 0 leftover copies.

### Observations for the PM (not fixed here)

- `dropped_rights_expiring` on req-gen-07 is a whole-set drop: `generation_references.py:765` drops every allocation when `bundle.expires_at <= horizon` (the bundle's validity), while the store policy of both assets has no expiry. Reasoned from code and the store read; where `bundle.expires_at` is set was not traced.
- `terminal.json.claude_job_escalation` reads `not_configured` for req-gen-07 although Haiku was the merged VLM (`merged_vlm.route=claude`, planner `claude-api`). The verifier check does not use it for a `qwen` verifier; a `claude-api` verifier would read it.
- Follow-up T3 (verifier selection): write the verifier provider/model into `job.json` so check (c) stops depending on the arm file and the profile-file digest.
- Wiring into the runner is cheap (about 20 lines: call `preflight_check.main([...])` or `evaluate` after the first job of a window and stop on non-zero, with a `--preflight-config` option in the runner profile). Not done, as briefed.

### Mutants (scratch copy, focused file, `test_slot`, 2 workers): all KILLED

| Mutant | Result |
|---|---|
| M1 `any` to `all` for a usable dropped asset | killed |
| M2 fallback status with allowlisted reason passes | killed |
| M3 zero-length verification stage accepted (`<=` to `<`) | killed |
| M4 run-profile digest not compared | killed |
| M5 scratch copy not removed | killed |
| M6 claude zero counted calls accepted | killed |
| M7 `references_unexplained` disabled | killed |

### Checks

- `pytest tests/unit/test_r3_e2e_preflight.py -n 2` via `test_slot`: 49 passed. Full suite not run (worktree rule).
- `ruff format --check`: `2 files already formatted`. `ruff check`: `All checks passed!`.
- `mypy --explicit-package-bases` (strict, project config) on the two files: `Success: no issues found in 2 source files`. The project's mypy `files` setting covers only `src/image_correction`; scripts are not in CI mypy.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Job record schema | `runs/r3-gpu4/20261017-w4/arms/haiku-gen/req-gen-07,08/{job,terminal,calls}.json` | raw | fields listed in Step 0 | experiment (real records) |
| Trim shape and digest | `generation_references.py:985-1070` (`reference_trim_problem`) at `0769e30f` | raw | exact key set and digest check, reused unchanged | source-verified |
| Drop outcomes | `generation_references.py:76-95, 761-808` | raw | whole-set `bundle.expires_at <= horizon` drop | source-verified |
| Store has no read-only opener | `knowledge_store.py:212-291, 961-1090` | raw | constructor creates dirs, takes `BEGIN IMMEDIATE`, may migrate | source-verified |
| Asset facts | `knowledge_contracts.py` (`AssetPayload`, `AssertionPayload`, `RightsPolicyPayload`), `references.py` (`AssertionStatus`, `RightsPolicy.decision_for`, `RightsAction`) | raw | active + approved + `USER_APPROVED` assertion + `USE_AS_EDITOR_INPUT` granted | source-verified |
| Verifier settings | `config.py:8575-8589` (`VerificationSettings`) | raw | `provider_id` `qwen`/`claude-api`, `model_id` | source-verified |
| Enhancement tokens | `prompt_enhancement.py:1017, 1034` | raw | `fallback` / `accepted`; `reason` set in `result()` | source-verified |
| Arm file | `.../haiku-gen/vlm-arm.json`, `environment.json` | raw | role `verification` = `qwen`/`qwen35-2b`; `config_file_sha256` | experiment (real files) |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Prompt reasons that may leave the prompt unchanged | `allowed_prompt_reasons` in the preflight YAML (`PreflightConfig`) | required tuple of strings; field missing refused | `r3-preflight.example.yaml` (`preservation_proven`) | `test_prompt_reason_allowlist_is_a_configured_value` (empty list refuses, `operator_reason` accepts); `test_config_refusals` (missing field) | configurable |
| Whether enhancement is required | `require_enhancement` | required bool | example: `true` | `test_prompt_check_can_be_switched_off_by_configuration`; missing refused in `test_config_refusals` | configurable |
| Checks not applicable on edit records | `edit_not_applicable_checks` | `Literal["references","prompt"]` tuple; `verifier` refused | example: both | `test_edit_records_skip_only_the_declared_checks` (override to `["prompt"]` makes references run and fail closed); `test_config_refusals` (`verifier` refused) | configurable |
| Arm file names and search depth | `arm_file_name`, `environment_file_name`, `arm_file_search_depth` | name pattern `^[A-Za-z0-9._-]+$` (no separators), depth `>= 0` | example: `vlm-arm.json`, `environment.json`, 3 | `test_arm_file_search_depth_is_a_configured_value`; `test_config_refusals` (`../vlm-arm.json`) | configurable |
| Record size bound | `max_record_bytes` | int `>= 1` | example: 4194304 | `test_oversized_record_is_refused_by_the_configured_bound`; `test_config_refusals` (0) | configurable |
| Scratch directory | `scratch_dir` | `project_path(tool_root, ..., area=".tmp")` | example: `.tmp/r3-run-preflight` | `test_scratch_dir_outside_dot_tmp_is_refused_before_any_write` (`../escape`, `configs/elsewhere` exit 2) | configurable (containment is safety-bound) |
| Verifier provider/model compared | runtime profile `verification.provider_id/model_id` (existing schema, `--profile`) | `load_runtime_settings` | the run profile | `test_verifier_route_mismatch_is_named`; unreadable profile exits 2 (`main`, `ToolError("profile_unreadable")`, not separately tested: `not_run`) | configurable (existing) |
| Knowledge store location, SQLite policy and read limits | profile `knowledge.store.*` (existing) | `load_runtime_settings` | the run profile | store tests use their own limits; the live path is hand-run only | configurable (existing) |
| Check names, exit codes, record file names, stage/role names, `accepted` token, `claude-api` id, WAL suffix | source constants | n/a | n/a | n/a | protocol-bound (record file names, stage `verification`, role `verification`, `accepted`, `claude-api`, check names, WAL suffix, exit codes), safety-bound (`.tmp` scratch area) |

No retained literal is classified `defect`. No threshold or model/provider choice is in source.

## Handoff

- **Current status:** implemented, tested, hand-run; not committed. Files: `scripts/r3_e2e/preflight_check.py`, `configs/evaluation/r3-preflight.example.yaml`, `tests/unit/test_r3_e2e_preflight.py`, this file.
- **What was already done:** Step 0 approved; Q1/Q2 as the PM decided; checks and mutants above.
- **What the next agent must do:** review; at acceptance update the docs once (a `docs/note/` entry with usage, the README/`docs/` window-run steps, the `LESSONS_LEARNED` prevention line pointing to the tool); follow-up tasks: wire the gate into the runner after the first job of a window, T3 writes the verifier identity into `job.json`.
- **What must not be repeated:** opening the live `KnowledgeStore`; reading `runs/` from tests; rerunning the hand runs (outputs above).
- **Not run (`not_run`):** unreadable-profile exit-2 path (needs a broken profile; code path is a one-line `ToolError`); full test suite (worktree rule); docs update (acceptance step).

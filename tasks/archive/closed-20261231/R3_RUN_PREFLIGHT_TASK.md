> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Sonnet review (fresh reviewer, read-only on code; diff `0769e30f..2f5d1abd`; decisions 112, 130)

**Step 0 (read-only role):** unknowns: whether the gate may PASS when a premise is unknowable from the record; scope: the three checks, store safety, literals, example profile; plan: probe PASS paths with synthetic records built from the test helpers, hand-run two real records, 3 own mutants, no code edit. Finish line: findings list plus coverage table.

**Verdict: RETURN.** One P1 (unknown job kind passes two checks), four P2, four P3.

### Findings

| # | Sev | Where | Input -> observed vs expected | Impact / fix | Evidence |
|---|---|---|---|---|---|
| F1 | P1 | `preflight_check.py:355-362` `detect_kind` (default `"edit"`) with `:389` | The real req-gen-07 shape with `record.generator_route` and `terminal.deliverable_kind` absent (or renamed, probe P2c) gives `kind=edit`, `references`/`prompt` `not_applicable`, verdict **PASS** although 2 usable assets were dropped and the prompt is unenhanced. Expected: unknown kind FAIL. `--kind edit` on a generation record does the same | A renamed or missing discriminator turns off two of three checks and the gate PASSes the 2026-10-17 failure. Fix: classify a record as edit only on a positive marker (no `record.retrieval`/`record.prompt` and an edit `deliverable_kind`); any record with `retrieval` or `prompt` is generation; otherwise `kind_unknown` FAIL; refuse a `--kind` that contradicts the record | reproduced (`.tmp/r3-review/probes.py` P2, P2c; P2b shows terminal-says-edit is overridden by `generator_route`) |
| F2 | P2 | `:234` `if sent: return detail` | Trim `sent=[A]`, `dropped=[B]` with B usable in the store (rights-expiring) and `references=1`: **PASS**. Expected: a usable dropped asset of a requirement is a lost mandatory input whether or not another reference was sent | Partial retrieval passes; the drop list is only printed. Fix: run the store lookup on `dropped` also when `sent` is non-empty (the lookup is already lazy); keep FAIL on any usable asset whose outcome is not in a configured allowlist (see F4) | reproduced (P1) |
| F3 | P2 | `:413-451` `asset_facts`, `:245-257` | Asset absent from the store (`asset_not_found`), `lookup` returning nothing, or an empty or stale database copy: references check **PASS** (probe P3, P3b; empty 0-byte DB gives `asset_not_found`, `store_probe.py`). Expected: the trim was built from this store, so an unknown dropped asset is a store/record mismatch (wrong profile, torn copy) -> FAIL | Fail-open on unknown. The scratch copy (`:463-471`) copies database then WAL non-atomically; a checkpoint between the two copies (a concurrent knowledge job) yields a stale snapshot that reads as `asset_not_found` -> PASS. Fix: `asset_not_found` and `asset_not_looked_up` raise `store_inconsistent`; only a found, explicitly unusable asset passes | reproduced (P3, store probe); concurrency part reasoned |
| F4 | P2 | `:241-257` | Any usable dropped asset FAILs whatever the pipeline outcome. Deliberate drops (`dropped_cloud_destination` for a cloud generator by D4/Q3, `dropped_concept_excluded`/`unclear` for a negated concept, `dropped_reference_conflict`, `dropped_by_cap`) read as `references_missing` | False FAILs make the gate a nuisance that gets bypassed; the outcome is in the record (`generation_references.py:74-96`) but ignored. Fix: a configured list of outcomes that must FAIL (`dropped_rights_expiring`, `dropped_not_editor_input` ...) or that may drop; unknown outcome FAIL | reasoned (code path; no probe) |
| F5 | P2 | `:218`, `:236-240` | **Real record haiku-gen/req-gen-03 (user: pass)** -> FAIL `references_unexplained`: `merged_vlm.retrieval.sent=5` is the number of concepts the retrieval service returned (`merged_concept_source.py:323`), not concepts with assets; the trim lists no allocation, i.e. no asset entry reached allocation. The gate cannot tell "concepts without assets" from "assets lost without trace" | Every Haiku job with concept hits but no assets blocks the window, a false FAIL on a user-passed job (the 49 tests encode it as intended, `test_references_unexplained...`). Fix: drop `references_unexplained` or make it a reported note; the real signal is a usable dropped asset (F2/F3). If the user wants it, it needs the bundle entry count in the record (T3 follow-up) | reproduced (`run_real.py`); intent reasoned |
| F6 | P2 | `:330-332` (test `:501`) | `generation.produced == 0` -> verifier `pass` ("nothing to verify"), whole verdict PASS (probe P4) | A job with no candidate never exercised the verifier, yet the gate says the full run is safe. Fix: `produced==0` FAIL `no_candidate` (or `inconclusive`, exit 2) | reproduced (P4) |
| F7 | P2 | `:346-351` | `claude-api` verifier: `claude_job_escalation.counts.job_consumed_or_held >= 1` is the job's count of **all** `purpose='escalation'` ledger rows (`claude_call_ledger.py:1051-1054`), including the merged-VLM Haiku call, so a verifier with 0 calls passes in the Haiku primary arm | The (c) "0 calls" premise is not proven for the Claude verifier. Fix: require a verifier-specific count/ledger purpose, else FAIL `verifier_calls_unprovable` | reasoned (ledger source; not probed) |
| F8 | P3 | `:266-276` | Empty-string prompt hashes (all three equal, `accepted`, `preservation_proven`) -> PASS (P5). No hex-64 check | Malformed digests pass the binding. Fix: pattern `^[0-9a-f]{64}$` on every hash read | reproduced |
| F9 | P3 | `:221`, `:302-310` | Terminal without a `reference_trim` key is not cross-checked (P6 PASS); `terminal.json` and the arm files are bound to the job by directory only, a copied job dir under another arm picks up that arm's files (P9 PASS) | Another run's record passes if it sits in the right place; no job id/request digest compare between `job.json`, `terminal.json` and arm files. Fix: compare `job_id`/`request_sha256` of job and terminal; require `terminal.reference_trim` for generation | reproduced (P6, P9) |
| F10 | P3 | `:165`, `:483` | `read_bounded(path, 1 << 20)` / `1 << 24` are unclassified literals (not in the audit table, which says no literal is left unclassified); `yaml.safe_load` takes duplicate keys silently (last wins) | Audit table incomplete. Fix: classify them `protocol-bound` (parser limit) and reject duplicate YAML keys (or use `strict_json`-style loader) | reasoned |
| F11 | P3 | `:57-79` | `CLAUDE_VERIFIER = "claude-api"` hard-wires which provider gets the extra proof; a new Claude route falls to the timeline check only | Minor; name it in the audit as protocol-bound | reasoned |

Nonblocking: `require_enhancement: false` silently disables the prompt check (config choice, shown as a note, but not tied to the profile's enhancement setting).

### Hand probes on real records (`run_real.py`, `--root` main checkout, example config)

- `haiku-gen/req-gen-03` (user: pass), profile `r3-gen-8gb-w4-haiku.local.yaml`: exit 1, FAIL. `prompt` pass (generator == original, `accepted`, `preservation_proven`: correct). `references` FAIL `references_unexplained` (retrieval_sent 5, nothing sent or dropped): **not right**, see F5. `verifier` FAIL `profile_not_the_run_profile` (profile file changed since the run, sha `9f0189e3...` vs `c24e210d...`): right, but it means no historical haiku record can reach the provider/model comparison.
- `vlm2b-gen/req-gen-07`, profile `r3-gen-8gb-w4-qwen.local.yaml` (sha equals the run's `0e8b944c...`, so the route comparison is reached): exit 1, FAIL. `references` `retrieval_skipped` (`ledger_untrusted`, `merged_vlm_failure=plan_untrusted`), `prompt` `prompt_enhancement_skipped`, `verifier` `verifier_not_called` (`empty_verification_stage`; provider/model equal `qwen`/`qwen35-2b`; verification stage 0 s while `generation.produced=2`): **right on all three.**

### Mutants of my own (scratch copy, `test_slot -n 2`, 49 tests): 3/3 killed

| Mutant | Result |
|---|---|
| verifier compares provider only (`recorded["provider"] != configured["provider"]`) | killed: `test_verifier_route_mismatch_is_named` |
| changed prompt not bound to the enhanced hash (`or enhanced != generator` removed) | killed: `test_changed_prompt_must_be_the_accepted_enhanced_prompt` |
| `claim.withdrawn` ignored in `asset_facts` | killed: `test_asset_facts_name_every_reason_an_asset_is_not_usable[asset_not_user_approved]` |

Baseline 49 passed; ruff/mypy not rerun (no suspicion). The author's 7 mutants not replayed.

### Coverage table

| Dimension | Result |
|---|---|
| Missing/renamed fields | `_need` fails closed except the kind discriminator (F1), terminal trim (F9) |
| null vs empty | `_need_type` rejects null/bool; empty-string hashes pass (F8) |
| Edit record | edit shape fails on `record.timeline` (correct); misdetected generation passes (F1) |
| Record of another run/profile | profile digest checked; no job-id bind (F9) |
| Concept under another requirement | drop list ignores keyword/requirement and outcome (F4) |
| Asset approved, not editor-granted | `editor_use_not_granted` makes it unusable -> pass (correct per design) |
| Multiple candidates / assertions | any user-approved assertion suffices (acceptable) |
| Partial retrieval | passes (F2) |
| Unknown -> FAIL | holds for fields; fails for kind, unknown asset, produced 0 (F1, F3, F6) |
| Reason allowlist | closed exact-match set from config, requires `accepted`; clean |
| Store safety | live DB never opened (copy via `copyfile`; `load_runtime_settings` opens no store: grep); scratch below `.tmp` via `project_path`, `mkdtemp` unique per run, `finally` removal (leftover probe: none); garbage DB -> `store_unreadable`; stale snapshot (F3) |
| Literals / example profile | example loads and is complete; F10, F11 |
| Tests fail without the change | yes (new module); 3/3 own mutants killed; no test for F1, F2, F6 as FAIL |
| Not run | ruff, mypy, full suite, concurrent-writer probe |

Scratch removed; `.tmp/r3-review/{probes,run_real,store_probe}.py` kept (small).

## Fix round 1 (same implementer and worktree; decisions 112, 130, 432(2); R-261; no commit)

**Invariant (fail-closed allowlist):** a check PASSES only when every premise it relies on is positively proven from the record. Anything unknown, missing or unclassified is a FAIL with a named reason code. It is in the module docstring.

### Findings, bug class and sibling sweep

| # | Class | Fix | Siblings swept (all default-on-missing or unknown-passes branches) |
|---|---|---|---|
| F1 | A discriminator that defaults | `detect_kind` takes positive markers only. Generation: `record.retrieval`, `record.prompt` or `terminal.deliverable_kind=generation`. Edit: `job.candidate_review_mode` or `terminal.deliverable_kind=edit` (a 2026-10-17 edit job has `candidate_review_mode`, no `record`). Neither or both: `job_kind_unknown` (FAIL, no check switched off). `--kind` only asserts; a contradicting kind FAILs | `retrieval.status` was read with `.get` and any other value passed on: now `status` is required, `skipped`, `off`/`unavailable` (`retrieval_not_run`) and unknown values (`retrieval_status_unknown`) FAIL. `record.generation` was optional (`produced=None` skipped the check): now required. `terminal.reference_trim` was optional: now required. `enhanced_prompt_sha256` was `.get`: now required (null allowed). `job_id` of job and terminal compared (F9). `merged_vlm` absent defaulted to 0 concepts (F5) |
| F2 | Skipped lookup | Every loss-class dropped asset is looked up even when references were sent. Partial delivery FAILs `references_partial` with `missing_asset_ids`; none sent keeps `references_missing`. An asset that is also in `sent` (dropped for another keyword) is delivered, not missing | the early `return` on `sent` was the only branch |
| F3 | Unknown reads as unusable | `asset_not_in_store` FAIL (absent from the lookup or `asset_not_found`). Store summary: `store_empty`, `store_has_no_approved_assets`, `store_scan_incomplete` (scan hit the read limit and found none). Copy race: database, `-wal`, `-shm` copied, sources re-stat'd (size, `mtime_ns`) and copies size-checked; retried `store_copy_retries` times (config), then `store_copy_unstable`. The live file is still never opened | a missing `-wal`/`-shm` source removes a stale copy; the database itself is copied unconditionally (a missing source stays an `OSError`) |
| F4 | Unclassified outcome | Closed `DROP_OUTCOMES` table (below); outcome not in it FAILs `drop_outcome_unknown`; a test pins the table to `AllocationOutcome` | `reference_trim_problem` already refuses tokens outside `AllocationOutcome`; the table is a second, independent allowlist, so a new pipeline token FAILs until classified |
| F5 | Wrong unit | The unit is the asset. `merged_vlm.retrieval.sent` counts concepts (`merged_concept_source.py:323`); the job record holds no asset-level retrieval count (only `retrieval.references` = sent, and the trim). With no sent and no dropped asset, the gate PASSES only when the concept count is 0 and the merged retrieval status is `ok`; any other value, a non-`ok` status or no merged record FAILs `asset_count_unavailable` | `_concept_count_detail` is the only place a concept count is read |
| F6 | Vacuous pass | `produced == 0` FAILs `no_candidates` | `produced` required (F1 sweep) |
| F7 | Unattributed count | A verifier block in `job.json` (path from `job_verifier_path`, keys `provider`, `model`, `calls`) is accepted when present: route compared, `calls >= 1` required. Absent: the arm files name the route (as before); the timeline `verification` stage proves a Qwen call (attributed by stage name); a `claude-api` verifier FAILs `verifier_calls_unattributed`, because the terminal ledger count (`job_consumed_or_held`) is all escalation calls of the job and carries no role | the ledger fallback is removed: `claude_job_escalation.counts` has no per-role key, so it attributes nothing |
| F8 | Malformed digest | Every digest read (prompt hashes, `config_file_sha256`) must match `^[0-9a-f]{64}$` (`field_invalid`) | |
| F9 | Binding | `job.json` and `terminal.json` must carry the same `job_id` (`terminal_job_mismatch`, `field_missing`) and `terminal.reference_trim` is required | arm files stay bound to the job by directory only (residual) |
| F10 | Literals, YAML | The read limits are named `protocol-bound` constants; a repeated YAML key is refused (`preflight_config_unreadable`) | |
| F11 | Literal | `claude-api` named `protocol-bound` (below) | |

### Drop-outcome table (closed; `generation_references.py` at `0769e30f`; `DROP_OUTCOMES`)

`loss` FAILs unless the store proves the asset unusable (found, with a named problem); a usable one is `references_missing`/`references_partial`, an absent one `asset_not_in_store`. `deliberate` is allowed only with its recorded reason; no proof is `drop_reason_unproven`, no recorded field is `drop_reason_unrecorded`.

| Outcome | Emitted at | Class | Recorded reason the gate requires |
|---|---|---|---|
| `dropped_by_cap` | 740, 768, 851 (policy total; user "Như bước sửa", 136-138) | deliberate | `trim.limit` is an int and `len(sent) >= limit` |
| `dropped_by_keyword_limit` | 908 (extras only, 138) | deliberate | `len(sent) >= 1` (an extra is recorded only after its top was sent, 903-908) |
| `dropped_cloud_destination` | 764 (D4/Q3: a cloud generator gets no references, 15-16) | deliberate | `record.generator_route == "cloud"` (`generation_pipeline.py:3017`) |
| `dropped_reference_conflict` | 100 (verification verdict `drop_conflict`; "the check working", 139) | deliberate | `record.reference_verification.verdicts` holds at least as many `drop_conflict` as dropped assets (verdict ids are wire ids `R1..`, not asset ids, so a count) |
| `dropped_reference_off_concept` | 101 (same, 139) | deliberate | same with `drop_off_concept` |
| `dropped_concept_excluded` | 112 (negated concept) | deliberate | none recorded: `merged_vlm` keeps counts only, so `drop_reason_unrecorded` today |
| `dropped_variant_not_selected` | decision 357 (E1b): another variant of the keyword was chosen | deliberate | `record.retrieval.variants[keyword_id]` has a `reason` in `VARIANT_CHOSEN_REASONS` (`named`, `most_references`, `only_remaining`, `tie_highest_ranked`) and an int `kept >= 1` |
| `dropped_variant_ambiguous` | decision 357 (E1b): no variant could be chosen (tie under `drop_keyword`, unproven negation, all denied); the keyword sends nothing | loss | |
| `dropped_generator_reference_limit` | 738, 768, 851 (generator capability; cap reason 143) | loss | |
| `dropped_binding_conflict` | 815, 845, 912 (cap reason 144) | loss | |
| `dropped_unsafe_transfer_text` | 817 (cap 145) | loss | |
| `dropped_subject_unresolved` | 831 (cap 146) | loss | |
| `dropped_rights_expiring` | 766 (whole set, `bundle.expires_at <= horizon`, 765: the bundle-TTL bug), 808 (entry rights); cap 147 | loss | |
| `dropped_not_editor_input` | 870, 872 (cap 149) | loss | |
| `dropped_reference_unknown` | 102 (verification could not judge) | loss | |
| `dropped_reference_unverified` | 103 | loss | |
| `dropped_concept_unclear` | 113 | loss | |
| `dropped_concept_unavailable` | 114 (cap `merged_vlm_unavailable`) | loss | |
| `dropped_concept_unbound` | 115 (cap 125) | loss | |
| `dropped_concept_ambiguous` | 116 (cap 126) | loss | |

Your word `expired` is not a token of the pipeline; I mapped it to `dropped_rights_expiring` (its only expiry outcome, the bundle-TTL drop at 765/766), a loss.

**Questions the table leaves to you (conservative choice taken, reversible in `DROP_OUTCOMES`):**

1. `dropped_concept_unclear`, `dropped_reference_unknown`, `dropped_reference_unverified` are `loss` (nothing proves the reference was wrongly applied). The pipeline treats `unclear` as no cap. A deliberate reading would need a recorded per-concept verdict.
2. `dropped_binding_conflict` is a `loss`, but an extra of a different identity is a deliberate drop for the pipeline (ATK-NEG-04, 910-913); the trim cannot tell a top from an extra, so such a job FAILs `references_partial` (a possible false FAIL).
3. `dropped_concept_excluded` is deliberate but cannot pass today (no recorded reason); it needs per-concept verdicts in `job.json` (T3 follow-up).
4. `dropped_cloud_destination` is allowed on a cloud generator, although the pipeline also records it as a cap reason (148).
5. Concept count 0 with nothing dropped is accepted as "no asset" (no asset exists without a concept). Say if it must FAIL as well.

### Tests (124 passed; was 49)

- One regression per finding: F1 `test_a_generation_record_is_never_taken_for_an_edit` (+ forced kind, neither/both, terminal-only marker); F2 `test_partial_delivery_fails_and_names_the_missing_assets`; F3 `test_a_store_that_cannot_explain_a_drop_fails` and the copy-race tests (touch, grow of the database, WAL and shm; retry then success; never settles after the configured attempts); F4 `test_drop_table_covers_exactly_the_pipeline_outcomes`, every loss outcome, every deliberate proof, `test_an_outcome_outside_the_table_fails`; F5 `test_concept_count_alone_never_proves_that_no_asset_was_found`; F6 `test_no_candidate_fails_the_verifier_check`; F7 `test_claude_verifier_without_an_attributed_count_fails` (a count of 1 used to pass) and the job-record block tests; F8-F10 digest, `job_id`, terminal trim, duplicate YAML key.
- Property (`derandomized` CI profile): `test_removing_or_renaming_any_field_never_turns_a_fail_into_a_pass`. Three baselines each FAIL exactly one check (`test_every_baseline_fails_exactly_its_own_check`); every deletion or rename of any field of job, terminal, arm and environment file (300 sampled examples of the full list) leaves the verdict FAIL and that check `fail`.
- "Fails on `2f5d1abd`": the new tests cannot import against the old module (new `StoreFacts`, `StoreSummary`, `scratch_store(copy_retries=)`, `DROP_OUTCOMES`), so the evidence is the fix-reverting mutants below, one per finding.
- Commands (`test_slot`, `-n 2`, no `step.ps1` running): `pytest tests/unit/test_r3_e2e_preflight.py -n 2` 124 passed (9.8 s); `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`; `mypy --explicit-package-bases` (`MYPYPATH` = worktree `src`): `Success: no issues found in 2 source files`. Full suite: `not_run` (worktree rule).

### Mutants (scratch copy, `test_slot -n 2`, 10/10 killed)

| Mutant | Result |
|---|---|
| M1 F1 unknown kind defaults to edit | killed |
| M2 F2 sent references skip the drop evaluation | killed (2 tests) |
| M3 F3 empty store accepted | killed |
| M4 F3 copy accepted without the stability check | killed (2) |
| M5 F4 `dropped_rights_expiring` read as deliberate | killed |
| M6 F4 cap proof always true | killed (2) |
| M7 F5 concept count above zero accepted | killed |
| M8 F6 zero candidates accepted | killed |
| M9 F7 Claude verifier needs no attributed count | killed |
| M10 digest pattern not enforced | killed |

### Hand probes (`.tmp/r3-fix1/hand.py`, `--root` the main checkout read-only, example config; scratch copies left: 0)

- `haiku-gen/req-gen-03` (user: pass), profile `r3-gen-8gb-w4-haiku.local.yaml`: exit 1, kind generation. `prompt` pass. `references` FAIL **`asset_count_unavailable`** (`concepts: 5`, `reason: only_the_concept_count_is_recorded`). Why: the record has 5 concepts, an empty trim, `retrieval.references = 0`, and no asset-level retrieval count, so "no usable asset existed" is not proven; before the fix it read `references_unexplained` for the same reason (concept count read as asset count). This job needs the bundle entry count in `job.json` to pass (T3 follow-up). `verifier` FAIL `profile_not_the_run_profile` (given `a180996f...`, run `c24e210d...`: the profile file has changed again since the review).
- `vlm2b-gen/req-gen-07` and `req-gen-08`, profile `r3-gen-8gb-w4-qwen.local.yaml`: exit 1 each, kind generation. `references` FAIL `retrieval_skipped` (`ledger_untrusted`, `merged_vlm_failure=plan_untrusted`), `prompt` FAIL `prompt_enhancement_skipped`, `verifier` FAIL `profile_not_the_run_profile` (given `e8469b2e...`, run `0e8b944c...`). The qwen profile file also differs from the run's digest now (the review saw them equal), so the route comparison is not reached on these historical records.
- Extra, the only real record that reaches the store path: `haiku-gen/req-gen-07`: `references_missing` (`missing_asset_ids` both `G2` assets, `class: loss`, store `usable: true`), `prompt_unenhanced`; scratch copy removed.

### Configuration audit (delta to the table above)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Path of the verifier block in `job.json` | `job_verifier_path` (`PreflightConfig`) | non-empty tuple of strings; the block needs `provider`, `model`, int `calls` | `r3-preflight.example.yaml` (`record.verifier`; assumed T3 contract, to confirm) | `test_job_record_verifier_block_path_is_a_configured_value`; `test_config_refusals` (empty path); `test_a_malformed_verifier_block_fails_closed` | configurable |
| Store copy retries | `store_copy_retries` | int `>= 0`, bool refused | example: 2 | `test_store_copy_is_retried_until_the_sources_hold_still` (1 retry succeeds), `..._refused_without_retries` (0), `..._after_the_configured_attempts` (2 -> 3 attempts); `test_config_refusals` (-1, `True`, missing) | configurable |
| Drop-outcome classes and recorded-reason proofs | `DROP_OUTCOMES`, `DELIBERATE_PROOFS` (source table) | pinned to `AllocationOutcome` by test | n/a | `test_drop_table_covers_exactly_the_pipeline_outcomes`; per-outcome tests | protocol-bound (the pipeline's own outcome tokens); the class of each is a gate policy kept in this table so a change is reviewed (flag if you want it in the YAML) |
| Read limits `1 << 20` (YAML) and `1 << 24` (profile digest) | constants `CONFIG_READ_LIMIT`, `PROFILE_READ_LIMIT` | `read_bounded` | n/a | covered by the existing config tests | protocol-bound (parser limits) |
| `claude-api`, `cloud`, `references`/`text_only`/`off`/`unavailable`, `candidate_review_mode`, `deliverable_kind` values, verifier keys | constants | n/a | n/a | the F1, F4, F7 tests | protocol-bound (names the pipeline and runner write) |

No retained literal is classified `defect`. `require_enhancement: false` still silently disables the prompt check (a configured choice, shown as a note; not tied to the profile; nonblocking).

### Handoff (fix round 1)

- **Current status:** all of F1-F11 fixed in `scripts/r3_e2e/preflight_check.py`, `configs/evaluation/r3-preflight.example.yaml`, `tests/unit/test_r3_e2e_preflight.py`; not committed; docs untouched (acceptance step). The "Reason codes" table above is superseded by the codes named in this section (new: `job_kind_unknown`, `references_partial`, `asset_not_in_store`, `store_empty`, `store_has_no_approved_assets`, `store_scan_incomplete`, `store_copy_unstable`, `drop_outcome_unknown`, `drop_reason_unproven`, `drop_reason_unrecorded`, `asset_count_unavailable`, `no_candidates`, `verifier_calls_unattributed`, `retrieval_not_run`, `retrieval_status_unknown`; removed: `references_unexplained`).
- **What the next agent must do:** re-review the delta; answer the five questions; T3 writes `record.verifier` (`provider`, `model`, `calls`) or tells me its field path; then wire the gate and update the docs at acceptance.
- **What must not be repeated:** opening the live store; reading `runs/` from tests; rerunning the mutants and hand probes above (same bytes).
- **Not run:** full suite; the exit-2 unreadable-profile path (unchanged); a concurrent-writer probe against the live store (the race is covered with simulated source changes only).

### PM answers applied (fix round 1b; supersede the questions, the assumed T3 keys and the zero-concept rule above)

1. **Classification kept:** `dropped_concept_unclear`, `dropped_reference_unknown`, `dropped_reference_unverified`, `dropped_binding_conflict` stay `loss`; `dropped_concept_excluded` stays `drop_reason_unrecorded`. **Follow-up (open):** a per-concept verdict in `job.json` (at least which concept ids were excluded/unclear) so `dropped_concept_excluded` can be proven deliberate; a dropped extra of another identity (`dropped_binding_conflict`) cannot be told from a loss until the trim records top vs extra.
2. **`expected_concepts` (required, preflight YAML; `tuple[str, ...]`, empty list allowed, missing refused, empty/blank/duplicate ids refused).** Matched ids are the `keyword_id` of the trim's `dropped` entries. Any expected id not matched FAILs `expected_concept_unmatched` (`detail.unmatched`); a loss or store problem is reported first. An empty list keeps the earlier rule (0 concepts with `ok` retrieval and nothing dropped passes; any other concept count is `asset_count_unavailable`). **Limitation to know:** the job record holds no concept id for a SENT reference (`trim.sent` is asset ids only; `merged_vlm` keeps counts), so a smoke job whose expected concept delivered its asset FAILs `expected_concept_unmatched` until the record carries the matched concept ids (same follow-up as above: keyword ids of sent allocations in the trim or `merged_vlm`). I read "concept id" as the pipeline's `keyword_id` (`G1`, `G2`); say if it is another id.
3. **T3 contract (exactly these keys, at `job_verifier_path`, example `record.verifier`):** `provider_id`, `model_id`, `route` (`local` | `primary_cloud`, else `field_invalid`), `calls_dispatched`, `calls_ok` (non-negative ints, bool refused), `arm_id` (string), `window_decision` (present). Missing key or wrong type: `field_invalid`. `provider_id`/`model_id` must equal the profile (`verifier_route_mismatch`). `primary_cloud`: `calls_dispatched >= candidates produced` and `calls_ok >= 1`, else `verifier_not_called` (`reason` `dispatched_below_candidates` / `no_successful_call`). `local` has no counted rule in your answer, so it still needs the `verification` timeline stage with positive duration (the earlier `calls >= 1` rule is removed); a `claude-api` provider with route `local` FAILs `verifier_calls_unattributed`. Block absent: the arm-file identity and timeline as before, a `claude-api` verifier FAILs `verifier_calls_unattributed` (the terminal ledger count has no role, so it attributes nothing).

**Checks (same bytes, once):** `pytest tests/unit/test_r3_e2e_preflight.py -n 2` via `test_slot`, no `step.ps1` running: 136 passed (11.5 s; was 124). `ruff format` applied, `ruff check`: `All checks passed!`; `mypy --explicit-package-bases` (`MYPYPATH` worktree `src`): `Success: no issues found in 2 source files`. New tests: expected concepts (matched, unmatched, none dropped, sent-only, zero concepts, loss reported first, config refusals incl. duplicate/blank/non-list), the T3 block (cloud dispatch and success rules, repair with 3 dispatches, identity mismatch of provider and model, local needs the stage, cloud provider on route `local`, configured path, 9 malformed blocks).

**Mutants (scratch copy, `test_slot -n 2`, 4/4 killed):** N1 expected concept ignored when nothing dropped; N2 ignored after the drop evaluation; N3 cloud dispatch not compared with candidates (`< produced` to `< 0`); N4 cloud accepts zero successful calls (`< 1` to `< 0`).

**Configuration audit (delta):** `expected_concepts` (validated tuple, example `[]`, override tests `test_expected_concepts_are_matched_only_when_the_record_names_them`, refusals in `test_config_refusals`; configurable); the T3 key names, the two route tokens and `primary_cloud` rule are `protocol-bound` (PM contract). No literal is `defect`.

**Not run:** full suite; hand probes (same bytes of the records; only the config gained a required field, so rerunning them would add nothing; the example profile still loads, `test_repo_shipped_example_config_loads`).

## Sonnet delta re-review (fresh reviewer, read-only on code; delta `2f5d1abd..e6ed14d4`; decisions 112(4), 130, 432(2))

**Step 0 (read-only role):** unknowns: whether the Hypothesis property states the PASS-side invariant, whether the drop table is closed, whether the T3 block and `expected_concepts` rules hold. Plan: read the delta, check the table against `generation_references.py`, mutate every field of 10 PASS baselines (probe), 3 own mutants, no code edit. Finish line: finding-by-finding verdict, new findings, coverage table.

**Verdict: READY.** F1-F11 are fixed with no P0-P2 left; six new P3 (G1-G6), none lets a premise listed in the review brief go unproven on the real records or the shipped profiles.

### Previous findings

| # | Fixed? | Evidence |
|---|---|---|
| F1 | fixed | `detect_kind` (`preflight_check.py:686-706`) takes positive markers only; neither or both is `job_kind_unknown`, an unknown kind switches no check off (`evaluate` 727-730). A real generation `job_document` has no `candidate_review_mode` (`run_generation_e2e.py:676-692`), `edit_job_document` has no `record` (1148-1160), so the two markers do not collide on real records. Mutant D (kind ignores `candidate_review_mode`) killed |
| F2 | fixed | loss-class drops are looked up although `sent` is non-empty (497-527), `references_partial`; an asset also sent is not missing (485-486) |
| F3 | fixed | `asset_not_in_store`, `store_empty`, `store_has_no_approved_assets`, `store_scan_incomplete` (505, 533-541); copy bounded by `range(retries + 1)` with `retries` = `store_copy_retries` (`ge=0`, example 2, `main` passes it at 929), then `store_copy_unstable` (827-848); live file never opened |
| F4 | fixed | `DROP_OUTCOMES` has 6 deliberate + 12 loss = 18 tokens = `AllocationOutcome` (`generation_references.py:74-96`) minus `sent`; emission lines 737-741, 764-768, 808, 815, 817, 831, 845, 851, 870-872, 905-912 (and 100-103, 112-116) checked in source. `_proof_cap` is sound: `trim.limit` is `bundle.cap` = the allocator cap (`:932`, `:1026`), and `dropped_by_cap` is emitted only when `len(sent) >= cap` (`:850-851`); `limit=None` is unproven |
| F5 | fixed | unit is the asset; `_concept_count_detail` (400-422), `merged_retrieval.status == "ok"` is a real token (`merged_concept_source.py:320`); see G4 for the residual value gap |
| F6 | fixed | `no_candidates` (645-646) |
| F7 | fixed | no ledger fallback; block rules 647-664; `claude-api` without a block FAILs (679-682). See G3 |
| F8-F11 | fixed | `_need_hash`, `job_id` and terminal-trim binding, named read limits, duplicate YAML key refusal (see G5 for a cyclic alias) |

### New findings (all P3)

| # | Where | Input -> observed vs expected | Fix | Evidence |
|---|---|---|---|---|
| G1 | `test_r3_e2e_preflight.py:1484-1580` | The property starts only from the 3 FAIL baselines, mutates by delete/rename only (no null, no type change) and asserts the failing check stays failing. It is the monotonic "FAIL never becomes PASS", not "PASS only when every premise is proven": no PASS baseline, and none of the baselines reaches the T3 block, the deliberate proofs or the merged concept count. `sampled_from` draws 300 times with replacement from 372 mutations (about 55% distinct coverage per derandomized run). A finite list is a `parametrize`, not a property | Parametrize all 372 (cheap), add PASS baselines (good local, cloud block, cap, cloud destination, conflict, zero concept) with null/str/int/negative/bool/empty ops, and assert the set of fields whose mutation still PASSes equals a reviewed allowlist of unread fields | reproduced: `.tmp/r3-review2/passside.py` (10 PASS baselines x every field x 10 ops) found G2-G4; `probe2.py` printed `MUTATIONS 372` |
| G2 | `preflight_check.py:588-603` | With a job block present the arm and environment files are never read: `environment.json` with another or no `config_file_sha256`, or no arm file at all, still PASSes (probe Q4, Q4b). `profile_not_the_run_profile` (the guard the first review called right) vanishes once T3 writes the block. Both haiku and qwen profiles use the same `./data/knowledge/knowledge.sqlite3`, so no wrong verdict on today's profiles | Check the environment digest whenever the environment file exists (or require it) in block mode too | reproduced (Q4, Q4b) |
| G3 | `:593-603`, `:647-664` | Block value domain: `window_decision: null` or any value passes (Q3, "present" only); `calls_ok=9 > calls_dispatched=2` passes (Q2); `record.generation.produced=-3` passes on the cloud route (Q6); provider `qwen` with route `primary_cloud` and no verification stage passes (Q5), the route is not bound to the provider (only claude-api + local is refused) | `window_decision` non-null and non-empty (or a configured allowlist; ask PM what it holds), `calls_ok <= calls_dispatched`, `produced >= 0`, `primary_cloud` requires `CLAUDE_VERIFIER` | reproduced (Q2, Q3, Q5, Q6) |
| G4 | `:407-422` | Zero-concept proof: `merged_vlm.retrieval.sent = -1` PASSes (Q8); `merged_vlm.failure = "plan_untrusted"` with retrieval `ok` and `sent 0` PASSes (Q7). Both read "zero concepts" from a value that does not say so | `concepts == 0` exactly and `merged.failure is None` | reproduced (Q7, Q8); the failure/status co-occurrence is reasoned |
| G5 | `:304-312` `_repeats_a_key` | A self-referential alias (`allowed_prompt_reasons: &x [*x]`) raises `RecursionError`, not `ToolError`; `main` dies with a traceback and exit 1, which reads as FAIL, not "gate cannot run" (2). Operator-owned file | catch `RecursionError` (or refuse any alias node) and raise `preflight_config_unreadable` | reproduced (`probe3.py`) |
| G6 | `:846` and `:275-285` | Mutant A (drop the copied-size equality) and B (`_find_path` ignores a non-mapping parent) both survive 136 tests. A: `before == after` already implies the copy was made from stable sources, so the clause is dead or untested. B: unreachable with the shipped `record.verifier` path (parent already validated), reachable with a deeper configured path | delete the clause or give it a test; add a test for a configured path through a string | reproduced (mutants A, B) |

Nonblocking: the sent-only and the known-limitation paths are as documented; `dropped_generator_reference_limit` as `loss` can false-FAIL a job with more references than the generator accepts (PM-accepted classification).

### Mutants of my own (scratch copy, `test_slot -n 2`, focused file)

| Mutant | Result |
|---|---|
| A copied-size check removed | SURVIVED (G6) |
| B `_find_path` non-mapping parent returns "absent" | SURVIVED (G6) |
| C concept count above zero accepted (`concepts > 0 and False`) | killed: `test_concept_count_alone_never_proves_that_no_asset_was_found` |
| D `candidate_review_mode` ignored by `detect_kind` | killed: `test_edit_records_skip_only_the_declared_checks` |

Under the two survivors the file ran `136 passed`; the unmutated file was not run separately; ruff, mypy and the author's 14 mutants not rerun (no suspicion).

### Coverage table

| Dimension | Result |
|---|---|
| Field removal / rename on PASS baselines | no premise field survives (kind markers, trim, hashes, `job_id`, terminal trim, store facts, verifier identity, timeline stage); survivors are unread fields only (`state`, `generation.requested`, `lineage.origin`, `timeline.0`, `claude_job_escalation`, `deliverable_kind`) plus G2 |
| null / type change on PASS baselines | G3, G4 value gaps; every other typed read refuses (`_need_type` rejects bool) |
| Drop-outcome table closed | yes, 18 of 18, sources cited above |
| `expected_concepts` | required, `[]` allowed, blank, duplicate, non-list refused; unmatched FAILs after loss/store problems; matched only from `dropped` keyword ids (known limitation) |
| T3 block keys | all 7 required, types and route checked, ids equal to the profile; G2, G3 |
| Store-copy retry | bounded by configured `store_copy_retries`, refused after; live DB never opened; concurrent-writer probe `not_run` |
| Hypothesis property | G1 |
| Edit path | an edit job still FAILs the verifier on missing `record` (unchanged) |
| Config / literals | example loads, `expected_concepts` and retries validated; G5 |
| Not run | ruff, mypy, full suite, author mutants, concurrent-writer probe |

Scratch removed; kept (small): `.tmp/r3-review2/{passside.py,probe2.py,probe3.py,mutate.py,passside.out}`.

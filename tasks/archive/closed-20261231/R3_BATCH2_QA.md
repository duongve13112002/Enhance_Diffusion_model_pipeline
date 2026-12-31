> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Batch 2 QA (merge test, decision 437)

Worktree `.tmp/worktrees/r3-batch2-merge`, branch `r3-batch2-merge-20261022`, head `d2d5cc97`, merged onto `r3-batch-20261011` `0025fd45`: R3-GEN-VERIFIER-SELECT (T3), R3-VN-ALIASES-IMPORT (alias), R3-VLM-PROFILE-REVAL (reval), R3-VAST-EMBED-RENDER (vast). No GPU, network or paid call. **Verdict: RETURN.** The suite shows 2 real red tests and 1 lint failure, all from the alias and T3 branches alone (none needs two branches), plus 1 load flake. **No edit was made to the tree**; the only new file is this note. F4 (22 vast tests) is green.

## Commands and summary lines

Env: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = worktree `src` (import origin asserted), `TEMP`/`TMP`/`--basetemp` under `.tmp/r3-batch2-qa/`, every pytest through `test_slot.py`. The helper `run_part.ps1` (scratch, deleted with the rest) runs one part.

- Golden pins: `pytest tests/unit/test_auto_reference_off_golden.py`: `11 passed in 8.35s`. No merged setting changed a profile digest, so **no pin was recomputed**.
- Full suite as CI splits it: `scripts/ci_test_shard.py --total 3` (greedy by size, 251/252/252 files, covers all of `tests`), three `-n 2` parts in parallel with `-m "not serial_lifecycle" -rfE --tb=short`, then the serial phase:
  - p1: `1 failed, 17504 passed, 76 skipped, 2 warnings in 3872.03s (1:04:32)` (`test_json_depth.py::test_closed_capability_inventory`)
  - p2: `15299 passed, 32 skipped, 3 warnings in 2891.47s (0:48:11)`
  - p3: `2 failed, 18353 passed, 34 skipped, 4 warnings in 3449.01s (0:57:29)` (`test_count_routes.py::...[claude]`, `test_text_encoding_guard.py::test_no_bare_text_read_or_write_in_the_project`)
  - serial (`-m serial_lifecycle tests`, one worker): `710 passed, 45 skipped, 51300 deselected, 1 warning in 111.57s (0:01:51)`
  - Totals: 3 failed, 51866 passed, 187 skipped. The SAM3 timing flake did not occur. The vast tests are green (inside p3: `test_vast_host.py`, `test_vast_host_runtime.py`).
- Rerun of `tests/unit/test_count_routes.py` alone: `144 passed in 15.29s`.
- `ruff check --no-cache` on the 31 changed `.py` files: `All checks passed!`; `ruff format --check --no-cache`: `31 files already formatted`.
- `flake8` (CI runs `flake8 src tests`, `cpu-ci.yml:108`) on the same files: `tests/unit/test_generation_verifier_select.py:741:101: E501 line too long (111 > 100 characters)`.
- `mypy` (project config, `MYPYPATH=src`) on the 16 changed `src` files: `Success: no issues found in 16 source files`.
- Probes (scratch, `not_run` as tracked tests): `probe_verifier_block.py`, `probe_role_roundtrip.py`, `scopes_probe.py`, `inv_diff.py`, and a scratch-copy sweep (below).

## Fixes

None. Every failure is caused by one branch alone, so by the brief none is an integration fix. The three auto-merged files (`config.py`, `generation_pipeline.py`, `tests/support/config_effect_allowlist.py`) cause no failure: `test_config_key_effect.py` and the T3/reval tests are green.

## Findings

| # | Sev | Where | Evidence | Cause and minimal fix |
|---|---|---|---|---|
| 1 | P2 (red CI) | `tests/unit/test_json_depth.py:412` `test_closed_capability_inventory` | `inv_diff.py`: 6 parse sites in source are missing from `tests/fixtures/r3_depth_inventory.json`: `knowledge_concept_labels.py:load_label_inputs` (`ConceptLabelApproval.model_validate_json(approval_bytes)`), and in `knowledge_store_backup.py` `_without_labels` (`json.loads`), `verify_label_change` (`json.loads`), `_check_one` ordinals 1 and 2 (`json.loads`) and 1 (`KnowledgeRecord.model_validate_json`), all `bounded: false`. The alias branch alone adds them. | Alias branch. Add the 6 classified rows to the fixture (class, reason, upstream, byte_cap as the file requires), or bound the parses with `loads_bounded`/`validate_json_bounded`. |
| 2 | P2 (red CI) | `tests/unit/test_knowledge_concept_labels_cli.py:414` | `test_no_bare_text_read_or_write_in_the_project`: `name encoding='utf-8' for: ...:414 write_text()`. The guard (R3-CIFIX2 `08e8f077`) is an ancestor of the alias branch. | Alias branch. `table.write_text(..., encoding="utf-8")`. |
| 3 | P2 (CI lint) | `tests/unit/test_generation_verifier_select.py:741` | flake8 E501, 111 > 100. | T3 branch. Wrap the line (batch 1 had the same fix). |
| 4 | P3 | `test_count_routes.py::test_a_vlm_or_claude_source_counter_attests_with_its_identity[claude]` | `shutil.Error ... configs/sam-declare-p3-<hash>.yaml ... [WinError 2]` while the test copied `configs/`: another test of a parallel part wrote a temp profile into the shared `configs/` meanwhile. Passes alone (144 passed). | Artifact of running three parts in one tree (CI shards use separate checkouts). Not a defect of a branch. |
| 5 | P2 (gap, not a failure) | `scripts/r3_e2e/preflight_check.py:594` | `probe_verifier_block.py`: the **local** block T3 really writes (`VerifierJobRecord.as_record()`, `arm_id: null`) gives `FAIL field_invalid arm_id`. See PREFLIGHT-WIRE 1. | Wire task. |
| 6 | P3 | `ledger_calls`, `refusal` of the cloud block are ignored by the preflight | Probe: cloud block with `calls_ok: 2, ledger_calls: 0` PASSes. See PREFLIGHT-WIRE 2 to 5. | Wire task. |

No P0 or P1. F4 of batch 1 is green.

## Cross-branch QA

1. **T3 keys against the preflight (`preflight_check.py`).** The batch 1 gate was written to the T3 contract: `VERIFIER_KEYS` (the seven keys) equal `VerifierJobRecord.as_record()` keys, `job_verifier_path` is `record.verifier` (`generation_pipeline.py:3385` writes `run.record["verifier"]`), and the extra keys `ledger_calls`/`refusal` are tolerated (subset test, line 592). The cloud block passes; the local block does not (gap 1). The 439 manifest (`configs/evaluation/haiku-arm-jobs-439-20261021.json`, 27 jobs, pinned by sha in the overlay) is **not read** by the preflight. Gaps for R3-PREFLIGHT-WIRE are listed below.
2. **`claude_verifier_beside_primary_arm` and the vlm-reval JSON round trip.** No interaction. The refusal is an `after` model validator (`config.py:9741`) on `claude_role` and `primary_vlm_arm.declared` (`authorizing_decision is not None`), both of which survive a JSON dump. The reval change (`_is_unset_section`, `config.py:10110`) lives in `restrict_standalone_sections`, which only acts on standalone `service_profile` documents; the arm profile is a full profile. Probe `probe_role_roundtrip.py` (dev + arm overlay + the tracked verifier overlay, enabled pipeline): JSON round trip equals the settings (`True`) and `role_settings` for `verification`, `planner`, `prompt_enhancer` all succeed, for both the Claude verifier and the local verifier profile; the profile with both Claude routes is refused with the code. (`merged_vlm` is not a role name: `unknown VLM role`, a probe typo, not a defect.)
3. **`*.csv text eol=lf`.** `.gitattributes` is byte-identical between `0025fd45` and `HEAD` (the rule was already on the base). `git ls-files --eol '*.csv'` lists 8 tracked CSVs, all `i/lf w/lf attr/text eol=lf`; worktree bytes equal index bytes, and `vn-concept-labels-v1.csv` sha256 `a653f534...ce8a` equals the pin in `approval-v1.json`. The rule matches only `*.csv`, so no other tracked file changes bytes or hash. (103 tracked files are `i/lf w/crlf` in this checkout: `.log .diff .ts .tsx .ps1 .xml .html .patch ...`, under `* text=auto`; pre-existing, none a CSV.)
4. **Vast embedding fields against the profile sweeps.** The new fields (`derived_profile.embedding_gpu_id`, `embedding_port`) live in `configs/vast/*.json`, which no YAML sweep reads. The rendered output is the ignored `configs/evaluation/vast-<gpu>-embedding.local.yaml`, which exists only on a Vast host, but a `.local.yaml` in a tree is swept (the batch 1 F5 lesson). Probe on a scratch copy (`src tests configs ... scripts tasks evaluation-data`, files rendered with the real renderer for both hosts, 59 sweep test files): with only the two embedding files, the sweeps (`test_concept_wiring_config`, `test_verifier_select`, `test_token_limit_config`, `test_vlm_diagnostic_config`, `test_claude_arm_config`, ...) all pass; the only failures left were copy artifacts (missing requirement files, docs, `.gitattributes`; `7 failed, 8675 passed`; the same tests pass in the real tree). The dev-derived `vast-<gpu>.local.yaml` (existing before this batch) does trip `test_concept_wiring_config` (15 != 13 profiles) and `test_verifier_select` (`qwen38-27b`) when present in a worktree, so never render on a worktree that runs the suite. No collision by the embedding profile.
5. **Evidence closures with files changed by two or more branches.** Only `src/image_correction/config.py` is changed by two branches (T3 and reval). `scopes_probe.py` finds the hash scopes that hold it: `embedding_live_smoke._IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (the four big ones have 294 files and also hold T3's `claude_call_ledger.py`, `claude_client.py`, `claude_escalation.py`, `claude_settings.py`, `claude_visual_transport.py`) and the `names` list of `gemini_smoke.py:842`. The alias files and `vast_host.py` are in no scope. `test_evidence_hash_scopes.py` is green (closures equal), and the golden pins hold.

## Requalification list (list only, nothing requalified)

- One later requalification for the six scopes above (all contain `config.py`; the four 294-file scopes also T3's five Claude files). Anything pinned to a source hash of these (Gemini reference, FLUX private HTTP, Qwen-Image HTTP, served/capacity-one evidence, embedding live smoke, Gemini smoke) is stale as soon as batch 2 lands.
- Profile pins: golden pins unchanged. The new overlay `claude-haiku-primary-verifier.example.yaml` pins the 439 manifest sha `10f1d5c1...2981` (a swept test checks it); the 412 manifest and arm overlay are unchanged.
- The route-A pre-registrations (batch 1 note) are untouched by this batch.

## R3-PREFLIGHT-WIRE items

1. **Local block fails.** `preflight_check.py:602` `_need_type(block, str, "arm_id")` refuses `arm_id: null`, which T3 writes on the local route (and `window_decision: null`, accepted by `_need` at 603). Every Qwen-verified generation job.json fails `field_invalid record.verifier.arm_id`. The unit tests use `arm_id: "haiku-gen"` for the local route (`tests/unit/test_r3_e2e_preflight.py:786`), so they hide it. Fix: accept `None` for both keys on `route == local`, require them strings on `primary_cloud`; test with the real `as_record()` output.
2. **`ledger_calls` unused.** The billed truth (the arm ledger's per-job count) is not compared with `calls_ok`/`calls_dispatched`; a block with `calls_ok: 2, ledger_calls: 0` PASSes. Add: on `primary_cloud`, `ledger_calls` must be an int >= `calls_ok` (or fail `ledger_unreadable` when null).
3. **`refusal` unused.** A refused job (`claude_cloud_not_allowed`, `arm_job_not_registered`) fails only through `calls_ok < 1`, with reason `no_successful_call`; surface the recorded code in the finding.
4. **Window and manifest not checked.** `arm_id` and `window_decision` are recorded but not compared with the profile (`claude.escalation.primary_vlm_arm.authorizing_decision` `439`, `arm_id`), and the job's original image is not checked against the 439 manifest (`job_manifest_path`/sha). Add both comparisons from the loaded `ProfileView`.
5. **Profile hash not bound on the job-record path.** The arm-file path checks `environment.json config_file_sha256` against the profile (`profile_not_the_run_profile`); the job-record path returns before that, so a block from another profile passes if provider and model match.
6. **Pairing.** `r3-preflight.example.yaml` documents the block; add the T3 `local` block and the 439 window to its comment once 1 to 4 land.

## Fix round (PM order after the RETURN): findings 1 to 3, uncommitted

Findings 4 to 6 and the preflight items above are not part of this round (4 is a flake; 5 and 6 go to R3-PREFLIGHT-WIRE and stay listed).

| Finding | File:line | Change |
|---|---|---|
| 1 | `src/image_correction/knowledge_concept_labels.py:330` | The six sites were **not** bounded: none used the depth-bounded loaders (the approval file is sha-pinned and byte-bounded by `read_bounded_project_file`, but not depth-bounded). `ConceptLabelApproval.model_validate_json` became `validate_json_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)`; `JsonDepthError`/`JsonEncodingError` map to `ConceptLabelError("approval_invalid", ...)`. |
| 1 | `src/image_correction/knowledge_store_backup.py:273` (`verify_label_change`) | The manifest was `json.loads(read_text())` with no size or depth bound. Now `loads_bounded(read_bounded_project_file(..., max_bytes=_MANIFEST_MAX_BYTES, ...), max_depth=MAX_STORED_JSON_DEPTH)`; `ProjectArtifactSizeError` joins the caught errors (the refusal stays `backup_unreadable`). `_MANIFEST_MAX_BYTES = 4 MiB` is a new source constant (line 55), classified safety-bound: the manifest holds counts, digests and the blob report, a few KiB, and a larger file is not one this module wrote. |
| 1 | `knowledge_store_backup.py:372` (`_check_one`) | The two `json.loads(record_json)` and `KnowledgeRecord.model_validate_json` calls became `loads_bounded` / `validate_json_bounded` with `MAX_STORED_JSON_DEPTH`; a too deep or non-UTF-8 stored record is returned as a problem line, not an exception. |
| 1 | `knowledge_store_backup.py:245` (`_without_labels`) | `json.loads(json.dumps(payload))` was an in-memory deep copy, not a parse of input; replaced by `copy.deepcopy`, which removes the parse site. |
| 1 | `tests/fixtures/r3_depth_inventory.json` | 5 rows added (pure insertion, +50 lines): the 5 now-bounded sites, class `BOUNDED`, the reason text of the neighbouring `knowledge_import.py` rows. The 6th old site no longer exists. `test_closed_capability_inventory` also checks `max_depth=` in each BOUNDED `call`. |
| 1 | tests | `test_knowledge_concept_labels.py::test_an_approval_nested_beyond_the_json_depth_bound_is_refused` (pinned approval 70 deep, `approval_invalid`, detail `too deep`); `test_knowledge_concept_labels_cli.py::test_verify_refuses_a_manifest_beyond_the_json_bounds` (two ids: nested 70 deep; 4 MiB + 1 byte; both `EXIT_REFUSED`) and `test_a_stored_record_nested_beyond_the_bound_is_a_problem_not_a_crash`. |
| 2 | `tests/unit/test_knowledge_concept_labels_cli.py:414` | `write_text(..., encoding="utf-8")`. Sweep: an AST scan of every `read_text`/`write_text`/`open` call (multi-line too, binary modes excluded) in the 31 changed `.py` files found no other bare call; the 8 hits it printed are not text IO (`Image.open`, `os.open`, `opener.open`) or pass the encoding positionally (`read_text("utf-8")`, accepted by the guard). |
| 3 | `tests/unit/test_generation_verifier_select.py:741` | The `GenerationCountGate(... verifier_may_attest="no")  # type: ignore[arg-type]` call split over lines with the ignore on the argument line (ruff format keeps it). `flake8` on all 31 files the batch changed (`git diff --name-only --diff-filter=AM 0025fd45 -- '*.py'`): only that hit before; now no output. |

Checks (run once on these bytes):
- `test_slot.py -- pytest -n 2` on `test_json_depth.py`, `test_text_encoding_guard.py`, `test_knowledge_concept_labels.py`, `test_knowledge_concept_labels_cli.py`, `test_generation_verifier_select.py`: `386 passed, 1 warning in 99.64s (0:01:39)`. (There is no `test_knowledge_store_backup*.py`; the backup code is covered by the CLI file.)
- `ruff check --no-cache` on the 31 changed files: `All checks passed!`; `ruff format --check --no-cache`: `31 files already formatted`; `flake8`: no output; `mypy` (project config, `MYPYPATH=src`) on the 16 changed `src` files: `Success: no issues found in 16 source files`.
- Mutants: `not_run` (the new tests are the regression: the depth test asserts the `too deep` detail, which only the bounded loader produces). The full suite was not rerun by order.
- Remaining after this round: the `test_count_routes` flake (finding 4) and the preflight gaps.

Changed files in this round: the two `src` files, the inventory fixture and the three test files above, and this note. Config impact: none (`_MANIFEST_MAX_BYTES` is a safety-bound parser limit, not a deployment choice).

## Cleanup

Scratch files (`probe-copy`, basetemps, per-part temp dirs, mypy cache) deleted. `.tmp/r3-batch2-qa/` keeps the five logs (`p1.log` to `p3.log`, `serial.log`, exit files), the shard lists and the probe scripts; delete after the PM has read this note. No server, worker or background command is left running. `git status --short` shows only this note (untracked).

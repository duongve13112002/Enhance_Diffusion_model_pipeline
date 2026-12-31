> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX2: red CI run 38711146913 (decision 259; R-254)

Owner: implementer (fill Step 0 below, then stop for the PM).

## Input

- CI run 38711146913 on `5636291f` (Windows + Ubuntu, 2 shards each): 37 / 27 / 35 / 27 failed, 65 distinct test ids.
- Failure ids: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-state/ci-38711146913-failed-ids.txt`; full failed log: `.../.tmp/pm-state/ci-38711146913-failed.log` (read-only, use Grep).
- Branch `r3-ci-fix2-20261015` from batch head `57b8f71d`.

## Step 0 (draft in progress; progress note for context compaction)

Local reproduction (Windows, canonical `.venv`, Python 3.12.10): the 65 ids plus `test_text_encoding_guard` ran once through the limiter (`.tmp/r3-ci-fix2/run1.txt`): 59 failed, 5 passed, 2 skipped. Passing locally: `test_qwen_service` (Ubuntu-only failure), `test_r3_e2e_a4` x2 (Ubuntu-only, CI Python 3.12.15 vs local 3.12.10), `test_r3_sqlite_merge` (Windows-only in CI), `test_r3_precision_a2_fix1` (skipped locally: needs integrated source+venv in the same root).

### Classification (id count in brackets; root cause verified in source)

| # | Group | Ids | Root cause (evidence) | Verdict | Planned fix |
|---|---|---|---|---|---|
| G1 | Removed `ExecutionSettings.gpu_count` / `strategy` | `test_qwen_warm_pool` (9), `test_fix282_bounds::...edit_rounds` (1) | `388e2acf` (CONFIG-EFFECT Batches 1-3) removed the restating keys (`gpu_count`=len(gpu_ids), single-valued `strategy`) and the extra-forbidden refusal is tested in `test_config_effect_gates.py:367` | stale tests | Drop `"gpu_count": 2` (2 places) from `test_qwen_warm_pool.py`; drop the `del data["execution"]["strategy"]` step and assert the key is absent |
| G2 | GPU preflight gate (`--preflight-profile` required; `enforce_preflight` first) | `test_claude_count_route` (6), `test_sam_count_route` (1), `test_sam_count_sweep` (1), `test_image_generation` (2), `test_image_generation_fix_round` (2) | `e8c8d7eb`/`fe7fe9dc` (R3-GPU-PREFLIGHT) added the required argparse flag and the gate in `scripts/count_verifier_qualification.py`, `sam_count_dump.py`, `qwen21_generation_smoke.py` | stale tests | Same pattern as the already repaired tests (`tests/unit/gpu_preflight_support.py`): `preflight_gate_passes(monkeypatch, script)` and `--preflight-profile DOUBLE_PROFILE`; args doubles gain `preflight_profile=DOUBLE_PROFILE`. Labelled double, never live evidence |
| G3 | Generator registry model vs. full pipeline block | `test_r3_e2e_generator` (15) | `4bb59255` (E2E collector a7+a8) built `pipeline_for` with a deny list `("retrieval","enhancement")`; `f55961f0`/`80630c3f` put `deadlines`, `store`, `admission`, `roster_style`, `acceptance` into `configs/qwen-image-2-1.example.yaml`; the registry model is `extra=forbid` | stale test (two branches merged) | Select the block by `GenerationPipelineSettings.model_fields` instead of a deny list (self-maintaining) |
| G4 | Preflight/collector YAML swept as runtime profiles | `test_missing_object_placement` (12), `test_vlm_diagnostic_config` (1) | `configs/preflight/*.example.yaml` (10, schema `gpu-preflight-profile/1`) and `configs/evaluation/r3-e2e-collector.example.yaml` are tool documents, not `RuntimeSettings`. **The brief's idea (add `policy.preservation_mode` to the preflight examples) is wrong**: those schemas forbid extra keys and the key is not theirs | stale sweeps | Skip tool documents by declared `schema:` (as `test_vlm_diagnostic_config` already does for `gpu-preflight-profile/1`, `f8bd14ec`) in both placement sweeps; skip the collector example in the vlm sweep by name (like `r3-gen-8gb-correction-client`). No example profile is changed |
| G5 | Qwen OS binding | `test_qwen_service::test_managed_vlm_publishes_the_lease_protocol_under_its_own_label` (1, Ubuntu) | dev.yaml `vision.runtime_os=windows`; siblings monkeypatch `platform.system` to `Windows` (`test_qwen_service.py:436,508,546`) | stale test | Same named patch (the behaviour under test is OS-neutral lease publishing) |
| G6 | Typed capacity shape | `test_b3_response_boundary::test_typed_shapes_equal...` (1) | `EditorServiceConfig.warm` (decision 320, `feecc8b9`/`7092159d`) is a policy and `editor_capacity_wire` drops it on purpose (`editor_service.py:1234`) | stale test | Compare against `fields(EditorServiceConfig) - {"warm"}` with that reason; the served `capacity` document is unchanged |
| G7 | FLUX reference ceiling | `test_flux2_multireference::test_reference_mode_requires_exact_route_and_validated_profile` (1) | `1e8bff52` made the FLUX.2 Klein ceiling 4 (artifact-bound, N086 E2, "BFL documents 4"; `config.py:344`, `:2775`); the test still expects 4 refused (the R2 value 3). Probe (`.tmp/r3-ci-fix2/probe_flux.py`): only `reference_hard_limit: 4` no longer raises; 5, `ignore`, 0 pixels, frame bytes and disabled-evaluation all still raise | stale test | Refuse 5 (`exceeds ... input ceiling`) and assert 4 is accepted; cite `1e8bff52` |
| G8 | New nvidia-smi reader module | `test_powershell_path_transport::test_native_tool_sweep...` (1) | `e8c8d7eb` `gpu_preflight.py` runs `nvidia-smi --format=csv` with fixed argv, `text=True`, no `input` (`gpu_preflight.py:187-194`): the same output-only ASCII reader class as `qwen_smoke.py` | stale test | Add `gpu_preflight.py` to the reviewed set with that reason |
| G9 | Text encoding guard | `test_text_encoding_guard` (1; the log line was elided) | 120 bare `read_text()`/`write_text()` calls in 12 test files (`.tmp/r3-ci-fix2/list_bare.py`): `test_e2e_label_tooling` 3, `test_r3_e2e_a2` 5, `_a3` 27, `_a3_followup` 1, `_add_review` 22, `_collector` 11, `_collector_a7` 11, `_generator` 4, `_yield` 23, `_yield_a2` 6, `_yield_a4` 1, `_yield_a5` 6 | defect in tests | Add `encoding="utf-8"` at every site (Q1: tooling) |
| G10 | Untracked prompt file | `test_r3_e2e_add_review::test_configured_sixty_prompt_label_join` (1) | reads `.tmp/pm-input/E2E_PROMPTS.json` through `prompt_set.file` of the collector example | test depends on ignored local state | Tracked synthetic 60-prompt fixture built in the test, hash/count bound by overriding `prompt_set` (Q2) |
| G11 | Language data root in a fresh process | `test_e2e_label_tooling::test_generator_cli_overrides_and_refusals` (1) | The subprocess runs `generate_label_page.py`; `KnowledgeExportConfig` calls `transfer_text_is_safe`, which needs `configure_language_data_root` (`language_tables.py:396`); pytest's `conftest.py:44` configures it, a fresh CLI process never does. The five `scripts/r3_e2e` tools that call `tool_config.load_config` have the same gap | **code defect** (tools) plus test fixture | `load_config` configures the root when none is set (`configure_language_data_root_if_present(root)` guarded by `language_data_root_configured()`, never overrides a configured root); the test's tmp root gets the two tracked `configs/languages/*.json` files; regression test in a fresh process (Q3) |
| G12 | Parser-version dependence of the markup refusal | `test_r3_e2e_a4` (2, Ubuntu) | `collect_references._parse` refuses only when `html.parser` raises `AssertionError` (`collect_references.py:148`, "CPython 3.12 `_markupbase`"). CI Python is 3.12.15, local 3.12.10: the newer parser accepts `<![foo[ x ]]>` as a bogus comment, so the description is admitted (1 image) and `Artist` is rejected for `missing_attribution` instead. Not verifiable locally (no 3.12.15); reasoned from the CI symptom | **code defect** (policy rested on a stdlib quirk) | Version-independent fail-closed rule: refuse any marked-section opener `<![` as `unparseable_markup` before parsing; regression test that does not depend on the parser's behaviour |
| G13 | Direct `sqlite3` in new scripts | `test_sqlite_driver::test_driver_import_chokepoint` (1) | `scripts/r3_e2e/review_references.py:9,274` and `scripts/r3_a0/planner_only.py:23,53` open the Claude ledger read-only through `sqlite3.connect(...?mode=ro, uri=True)`; the chokepoint allows only `sqlite_driver.py` and `correction_jobs.py` | **code defect** (scripts bypass the chokepoint) | Add one read-only helper beside the ledger code using `SqliteDriver(settings.claude.sqlite_policy()).connect(..., uri=True)`; both scripts call it; no exceptions-list entry. Regression: the existing sweep plus a helper test (Q4) |
| G14 | Child launcher origin | `test_process_origin::test_every_project_child_launcher_pins_the_child_origin` (1) | `scripts/r3_a0/edit_capacity.py:179-198` `flux_stage` spawns `-m image_correction` with `subprocess.Popen(command, cwd=root, ...)` and no environment, so the child may import another origin | **code defect** | Pass `env={**os.environ, **child_origin_environment()}` (the pinning builder the sweep names); the sweep is the regression test |
| G15a | Hypothesis health check | `test_quantity_caps_grammar::test_a_tens_second_ordinal_in_words_is_never_counted` (1) | `st.integers(2, COUNT_GRAMMAR_MAX).filter(duration_ambiguous)` keeps about 12% of draws (`n % 100 in 22..92 step 10`), so `filter_too_much` fires on 3.12.15/CI | test defect | `st.sampled_from([n for n in range(2, COUNT_GRAMMAR_MAX + 1) if duration_ambiguous(n)])`; same domain, health check not suppressed |
| G15b | Editor worker launch key | `test_sprint4_failure_contracts::test_worker_generation_success_and_oom...` (1) | `editor_worker.py:208-225` now requires `"persistent"` in the launch (policy-choices work, `e47c82bd`/`feecc8b9`; `test_editor_worker.py:172` carries it); the test launch dict lacks it, `_run_generation` returns 1 | stale test | Add `"persistent": False` |
| G15c | Same key in the precision probe | `test_r3_precision_a2_fix1[editor_worker-*]` (2; skipped locally, needs the integrated source+venv in one root) | `tests/fixtures/precision_entrypoint_probe.py` (editor_worker launch near line 228-242) lacks `"persistent"` -> "invalid trusted editor worker launch" | stale fixture | Add `"persistent": False`; verified by reading, `not_run` locally with the reason |
| G15d | Windows-only cancellation timing | `test_r3_sqlite_merge::test_cancel_during_reference_worker_revokes_and_drains` (1, Windows shard 2) | CI: 31.6 s, `DID NOT RAISE CancelledError`; locally the file passes (8 passed, this test about 4 s). Likely the 30 s wait bound was exhausted on the runner and the `finally` `pytest.raises` masked the first error. **Not reproduced; root cause unverified** | unknown | No change proposed until Q5 is answered |

Open questions, ranked (proposed answer first):

1. **Q1 (G9 tooling)**: may a throwaway codemod under `.tmp/` write `encoding="utf-8"` into the 12 tracked test files (120 sites, AST-located, then reviewed by `git diff`)? Proposed: yes; otherwise 120 manual Edits.
2. **Q3 (G11)**: `scripts/r3_e2e/tool_config.load_config` configures the language data root from the project root only when none is configured (never overrides)? Proposed: yes.
3. **Q4 (G13)**: read-only ledger helper in `src` over `SqliteDriver`, not an exceptions-list entry? Proposed: yes.
4. **Q2 (G10)**: synthetic in-test 60-prompt fixture (count and sha256 overridden), the real `E2E_PROMPTS.json` is not copied into the repo? Proposed: yes.
5. **Q5 (G15d + G12)**: G15d: the failure is not reproduced; proposed: leave the test unchanged, record "not reproduced" and let the next CI run decide (a blind timeout bump would be a weakened assertion). G12: accept the unverified fail-closed `<![` refusal (3.12.15 not available locally)? Proposed: yes, with a parser-independent regression test.

## Result (all groups built; PM approved Step 0 with Q1-Q5 yes)

| Group | Fix (files under `tests/unit` unless named) | Status |
| --- | --- | --- |
| G1 | `test_qwen_warm_pool` drops `gpu_count`; `test_fix282_bounds` asserts the removed `strategy` key is absent (`388e2acf`) | fixed |
| G2 | preflight profile + gate double in `test_claude_count_route`, `test_sam_count_route`, `test_sam_count_sweep`, `test_image_generation`, `test_image_generation_fix_round` | fixed |
| G3 | `test_r3_e2e_generator`: `REGISTRY_FIELDS` from `GenerationPipelineSettings.model_fields` | fixed |
| G4 | `test_missing_object_placement` skips tool documents by declared schema (`TOOL_SCHEMAS`); `test_vlm_diagnostic_config` skips the collector example | fixed |
| G5 | `test_qwen_service` pins `platform.system` to Windows for the lease label | fixed |
| G6 | `test_b3_response_boundary`: capacity shape excludes `warm` (served under lifecycle residency) and the lifecycle shape ignores `residency`, as the driver's own check does (second layer found by the local run) | fixed |
| G7 | `test_flux2_multireference`: ceiling 4 accepted, 5 refused (artifact-bound, `1e8bff52`) | fixed |
| G8 | `test_powershell_path_transport` expected text-mode readers | fixed |
| G9 | AST codemod added `encoding="utf-8"` at 120 sites in 12 test files; reviewed by `git diff --stat` and sampled hunks; script deleted; `ruff format` re-wrapped the lengthened lines | fixed |
| G10 | `test_r3_e2e_add_review`: synthetic in-test 60-row prompt set (real `E2E_PROMPTS.json` not copied) | fixed |
| G11 | `scripts/r3_e2e/tool_config.load_config` configures the language root only when none is configured; fresh-process regression test + never-replaces test | fixed |
| G12 | `collect_references._parse` refuses `<![`; parser-independent test (feed monkeypatched) | fixed, **reasoned-not-reproduced** (CI is Python 3.12.15, local 3.12.10) |
| G13 | `claude_call_ledger.read_ledger_state_counts` (read-only, `SqliteDriver`, profile policy and `busy_timeout_ms`); `review_references` and `planner_only` use it, no `sqlite3` import; new direct test in `test_claude_call_ledger` | fixed |
| G14 | `scripts/r3_a0/edit_capacity.flux_stage` pins the child with `child_origin_environment()`; fake-Popen test | fixed |
| G15a-c | Hypothesis sampling of duration-ambiguous counts; `"persistent": False` in the editor worker launch dicts | fixed; G15c `not_run` locally (needs integrated source + venv in one root, skipped by the test itself) |
| G15d | `test_r3_sqlite_merge::test_cancel_during_reference_worker_revokes_and_drains` | unchanged, **not reproduced**; the next CI run decides |

## Checks (each run once on the final bytes unless noted)

- Combined pytest, 65 failing ids + touched test files, `-n 2`, via the test-slot limiter: **6378 passed, 3 skipped, 1 failed** (the failure was the G6 `residency` second layer, fixed afterwards; `test_b3_response_boundary.py` then 160 passed). Skips: symlink permission (`test_r3_e2e_yield`), 2x G15c. Late edits (new ledger test, G6 line) were covered by a second run of six files: 488 passed.
- `ruff check src tests scripts tools`: `All checks passed!`. `ruff format --check src tests scripts tools`: `1 file would be reformatted, 1024 files already formatted`; the one file is `tools/agent-workflow/tests/test_tool_guard.py`, not in my diff (pre-existing). `ruff check` / `format --check` on the changed files: clean.
- `flake8 src tests`: rc 0, no output.
- `mypy --platform win32` and `--platform linux` (project config, `src/image_correction`, as CI): `Success: no issues found in 300 source files` for both. Changed `scripts/` are outside the mypy scope (38 pre-existing strict errors there when passed explicitly), so not claimed.
- `eol_check.py` on all changed files: clean.
- Mutants (scratch copy, focused tests, `-n 0`), all killed: M1 `load_config` always replaces the root (`never_replaces`); M2 `<![` refusal removed (3 params); M3 ledger opened `mode=rwc` (first **survived**; added `test_state_counts_are_read_through_a_read_only_qualified_connection`, then killed); M4 `flux_stage` without `env`; M5 absent ledger no longer `{}` (2 tests). A `-n 2` scratch run imported the canonical source through the editable `.pth`, so those results were discarded and rerun with forward-slash `pythonpath`.
- One slip, corrected: an unscoped `ruff format` rewrote 74 unrelated files; each was restored byte-for-byte from `HEAD` with `git show` (read-only git), and `git diff --name-only` is back to the 38 intended files.

## Configuration impact

Mostly tests, plus four small tool/src changes. No new user or deployment choice: `load_config` reuses the language root the project already names; `read_ledger_state_counts` takes the profile's own ledger settings (sqlite policy, `busy_timeout_ms`); `flux_stage` takes the already-defined child-origin pins. No profile key is added, removed or defaulted, so no example profile changes (decision 315).

## Configuration audit

| Row | Value | Class | Config source | Override test | Refusal test |
| --- | --- | --- | --- | --- | --- |
| Ledger read policy/timeout | `settings.sqlite_policy()`, `busy_timeout_ms / 1000` | configurable | `ClaudeLedgerSettings` (committed profiles) | `test_state_counts_...` uses the profile block | existing ledger-settings refusal tests (unchanged) |
| Ledger open mode `mode=ro` | read-only | safety-bound (a read must never create or mutate a ledger) | n/a | `test_state_counts_...` spy asserts the URI and a refused write | M3 killed |
| Missing ledger file | `{}` | protocol-bound (absent = nothing spent) | n/a | same test, plus collector `budget_remaining` | M5 killed |
| `<![` refusal in `_parse` | literal opener | safety-bound (fail-closed on marked sections whatever the parser does) | n/a | 3-case parametrised test | M2 killed |
| Language root in `load_config` | project root | configurable (the tool's own `root` argument) | existing argument | fresh-process test | `never_replaces` test (M1 killed) |
| Child pins in `flux_stage` | `child_origin_environment()` | safety-bound (decision on child-origin pinning) | n/a | fake-Popen test | M4 killed |
| FLUX.2 Klein reference ceiling 4 | 4 | artifact-bound (`1e8bff52`, N086 E2) | profile `reference_hard_limit` | accepts 4 | refuses 5 |
| `encoding="utf-8"` (120 sites) | utf-8 | test-only | n/a | `test_text_encoding_guard` passes | the guard itself |
| Synthetic 60-prompt set | 60 rows | test-only | in-test | n/a | n/a |
| Fresh-process probe timeout | 60 s | test-only | n/a | n/a | n/a |

No `defect` literal remains in the changed paths.

## Handoff

- **Current status:** all groups built and checked as above; uncommitted in the worktree; no git writes by me. Open risks: G12 (reasoned only), G15c (CI-only), G15d (not reproduced).
- **What was already done:** G1-G15c fixes, the extra G6 layer, the new ledger test, formatting, lint, mypy, mutants, scratch cleanup.
- **What the next agent must do:** review the delta, commit, push, rerun the CI (Ubuntu) once; judge G12, G15c and G15d from that run only.
- **What must not be repeated:** the local full suite, the codemod, ad hoc `ruff format` without an explicit file list, `-n 2` mutant runs from a nested copy, and any assertion weakening or skip for G15d.

## AUTO PROGRESS 2026-10-15T17:55:12+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-ci-fix2):
  - `## r3-ci-fix2-20261015`
  - `M scripts/r3_a0/edit_capacity.py`
  - `M scripts/r3_a0/planner_only.py`
  - `M scripts/r3_e2e/collect_references.py`
  - `M scripts/r3_e2e/review_references.py`
  - `M scripts/r3_e2e/tool_config.py`
  - `M src/image_correction/claude_call_ledger.py`
  - `M tasks/R3_CI_FIX2_TASK.md`
  - `M tests/fixtures/precision_entrypoint_probe.py`
  - `M tests/unit/test_b3_response_boundary.py`
  - `M tests/unit/test_claude_count_route.py`
  - `M tests/unit/test_e2e_label_tooling.py`
  - `M tests/unit/test_fix282_bounds.py`
  - `M tests/unit/test_flux2_multireference.py`
  - `M tests/unit/test_image_generation.py`
  - `... 23 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_r3_a0_scripts.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_r3_e2e_collector.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tasks/R3_CI_FIX2_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/src/image_correction/claude_call_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/.tmp/r3-ci-fix2/g11d.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/.tmp/r3-ci-fix2/codemod_encoding.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_b3_response_boundary.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_claude_count_route.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_qwen_warm_pool.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ci-fix2/tests/unit/test_fix282_bounds.py`
- last assistant text: Add a regression test with a fake Popen (labelled double, no process started).

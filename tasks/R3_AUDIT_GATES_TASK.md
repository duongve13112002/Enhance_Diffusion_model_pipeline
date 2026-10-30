# T-AUDIT-GATES: mechanical gates for the standing rules the PM forgot (R-261, R-028)

Source: audits `.tmp/audit-gates/audit-1030-asks.md` and `audit-1030-reqs.md` (2026-10-30); rules S03, S06, S08, S23, S25 of `tasks/USER_STANDING_RULES.md` (decisions 299e, 315, 439, 457, 503). Worktree `.tmp/worktrees/r3-audit-gates`, branch `r3-audit-gates-20261030`, base `751d1f36`.

## Brief header (decision 336)

- **Goal:** four gates, each refusing mechanically (no model call) what the user's standing rules forbid, each with tests.
- **Done check:** per gate in Step 0 plan (finish lines F1-F4); `ruff format --check`, `ruff check`, `mypy` clean on changed files; the named test sets pass.
- **Scope:** `scripts/r3_e2e/preflight_check.py`, new `scripts/r3_e2e/previous_job_gate.py` and `scripts/r3_e2e/pm_verdict.py`, `scripts/r3_e2e/run_generation_e2e.py` and `run_followup_edits.py` (call site only), `tools/agent-workflow/hooks/question_guard.py`, `hooks/guard_config.py`, `guard_config.json`, `tests/support/` (one scanner + one inventory), new tests, example configs under `configs/evaluation/`, `scripts/r3_e2e/README.md`, `tools/agent-workflow/README.md`, `tasks/USER_STANDING_RULES.md` check column (S03, S06, S08, S23, S25 only, at acceptance). **No `src/` change planned.**
- **Run limit:** CPU only; no GPU, no network, no paid call, no Git write, no `.secrets/`.
- **Trivial:** no.

## Task brief

- **Task name:** T-AUDIT-GATES
- **Responsible role:** developer (implementer), PM reads Step 0
- **Task difficulty and assigned model:** medium-high; Sonnet 5.5 (Claude Code), high-risk class: authorization/evidence binding, so two reviewers and a pre-mortem (decision 130)
- **Reasoning effort and reason:** high (build with P2+ risk, decision 513)
- **Preloaded skills:** config-audit
- **Current status:** built and verified in the worktree, uncommitted; see Completion report and Handoff.
- **What was already done:** research below (read-only), Step 0, the PM rulings, the four gates.
- **Expected output:** see header.
- **Constraints and security cautions:** `ANTHROPIC_BASE_URL` unset (variable removed, never set empty); hooks stay fail-open on crash (existing policy) but the new checks fail closed on a bad input they understand; the verdict gate reads, never writes, job records; no `le=`/`maximum=` in new `scripts/` code (the `scripts-cap` ratchet scans it).
- **What must not be repeated:** the 2026-10-29 gen-vn-02 smoke (references 0, no verdict on disk); the 07:59 re-offer of an answered option; any hard-coded decision/window table in `src/`.
- **Ignored evidence paths:** `runs/r3-smoke517-gen2/smoke517-gen2/gen-vn-02/job.json` (main checkout only, shape read: `record.retrieval = {status: skipped, reason: ledger_untrusted}`); `.tmp/pm-state/board/questions/*.json` (27 answered/open question mirrors, main checkout). Tests use synthetic copies of both shapes, never these files.

### Research required before code (answers = Research evidence)

| Question | Source (path, base `751d1f36`) | Class | Finding |
|---|---|---|---|
| Where does the references check live and what does it read? | `scripts/r3_e2e/preflight_check.py:831-991` (`check_references`), `:1921-1980` (`evaluate`), `:2217` (`main`) | source-verified | Post-run, one job dir: reads `job.json`+`terminal.json`, profile, scratch store copy. `status: skipped` already FAILs `retrieval_skipped`. **Hole:** status `references|text_only` with `sent == []`, no drops and `expected_concepts: []` PASSES when the merged record shows 0 concepts (`:928-934`, `_concept_count_detail` `:644-666`). The check never asks whether the profile has references on, and has no list of allowed zero-reference reasons. |
| What does `list_zero_reference_jobs.py` classify? | `scripts/r3_e2e/list_zero_reference_jobs.py:99-157` | source-verified | Read-only; per job `cause` in `retrieval_skipped / no_reference_sent / has_references`, latest attempt per case, `rerun_cases`. Reusable as a run-level classifier (`summarize`). |
| How does the smoke driver reach a gate? | `scripts/r3_e2e/run_generation_e2e.py:2111-2140` (`_preflight_refusal`, called first in `main` at `:2190`), same pattern in `run_followup_edits.py`; `enforce_preflight` in `src/image_correction/gpu_preflight.py:947` | source-verified | One pre-run hook before any service start; the preflight profile (`gpu-preflight-profile/1`) is `src`-validated, so a new field there needs a `src` change (digest pins). A script-level gate called from `_preflight_refusal` avoids that. |
| What is "references enabled"? | `src/image_correction/config.py:8555-8590` (`GenerationRetrievalSettings.mode: off|auto`), `preflight_check.load_profile:2101` | source-verified | `resolved.settings.generation_pipeline.retrieval.mode == "auto"`; `ProfileView` gets one more field. |
| What does `question_guard` read and how does it fail? | `tools/agent-workflow/hooks/question_guard.py:51-125`, `guard_config.py:228`, `guard_config.json:67`, `tests/test_question_guard.py` | source-verified | PreToolUse on `ArtifactData`; checks `data.verified` of a `questions` write; mode `off|warn|block` (committed `warn`, decision 509); any crash exits 0. It is stateless: no memory of answered questions. |
| Where are answered questions on disk? | `.tmp/pm-state/board/questions/*.json` (27 files; keys `answer, status, options, ref, order, title`; `options` are strings or `{label, description}`) | source-verified (listing + one file) | A local mirror exists and is PM-maintained, so "already answered" can be read mechanically. Completeness of the mirror is an assumption. |
| What do `run_approval_gate.py` and `pm_invariants.py` give? | `tools/agent-workflow/run_approval_gate.py` (profile diff vs approval manifest, exit 0/1/2); `hooks/pm_invariants.py` (supervisor, CI watcher, unread results; values in `pm_invariants_config.json`) | source-verified | Neither covers references, per-job verdicts or option history. Pattern reused: manifest under `.tmp/pm-state`, exit 0/1/2, config JSON with refused-if-missing validation. |
| What scan machinery exists for gate 3? | `tests/unit/test_le_cap_ratchet.py`, `tests/support/le_cap_scan.py`, `bound_scan.py`, `bound_scope_inventory.json` | source-verified | AST scan + committed inventory + "new row fails / stale row fails" ratchet. Reuse the shape. `LEGACY_ARM_GRANTS` is still in `src/image_correction/claude_settings.py:172` (decision 530 not merged in this base). |

## Step 0

### 1. Unknowns and failure modes

- U1 Gate 1 "plan pre-declared reason": the pre-registered plan JSON (`r3-vast-generation-plan.json`) has no reference field; adding one moves a pre-registered artifact. Proposed: the declaration lives in the preflight YAML per window (like `expected_concepts`, "the PM sets this per window"), not in the plan.
- U2 Gate 2 scope: S08 says "each GPU test: one job, STOP". Inside one batch run (30+ jobs) there is no per-job stop. Proposed: the gate runs between runs (run ids under the same `output_root`), see Q1.
- U3 Gate 4 matching noise: options like "A", "B", "Ok" or "1A 2A 3A" would collide in every question. Needs a configured minimum normalized length and a rule for compound labels, else the gate blocks all questions (the worst failure: PM stops asking, S01 broken the other way).
- U4 Gate 4 mirror completeness: the hook can only compare with `.tmp/pm-state/board/questions`. An absent or unreadable mirror must not silently pass the "answered" check.
- U5 Gate 3 noise and 530 race: the scan will list many provider-name uses in adapter wiring; `LEGACY_ARM_GRANTS` exists at the base and is removed by 530. Allowlist entries must expire when the code goes (stale-entry failure), not rot.
- U6 Verdict honesty: a file cannot prove the PM looked at the original. The record binds hashes and an explicit `opened_original: true` statement; it is a forcing function, not proof of viewing. Say so in the docs.
- U7 Callers: making `--verdict-gate` a required argument of two drivers breaks any kit script that calls them (Vast kit, `.tmp` chain scripts); grep and update every tracked caller, report ignored ones.
- Failure modes by class (decision 130): Unicode/spelling (option text with NFKC/accents/case/whitespace: normalize, test); negation/quantity (not applicable: no language rules, S27); identity/binding (verdict bound to `job_id` + deliverable sha256 + input sha256, a verdict file copied from another job is refused); concurrency (gate is read-only; the verdict writer uses atomic replace); protocol/platform (paths `/`-normalised, no links followed, Windows+Linux); failures (malformed/oversized JSON, missing file, duplicate keys: fail closed with a named code).

### 2. Questions for the user (ranked; each with a proposed answer)

1. **Does the per-image PM verdict (S08) gate the L40S round too, or only smoke/single-job tests?** Proposed: both, but between runs: a new run under an `output_root` is refused until every job of the earlier runs there has a verdict; inside one batch run nothing stops. The user-judged R-261 set stays the user's.
2. **May a question deliberately reopen a settled point?** Proposed: yes, only when the question names `reopens: [<question id>]` and its evidence quotes the user's words asking to reopen; otherwise a repeated option is refused (S03).

(Everything else is PM-decidable and listed under "Decisions taken", not asked: U1, U3, U6.)

### 3. Plan (what exists / missing / steps / finish lines)

Exists: post-run per-job preflight, run-level zero-reference lister, pre-run driver hook, stateless question guard with `warn` mode, ratchet scan precedents. Missing: reference-enabled awareness, allowed-reason list, verdict record and pre-run check, option-history and citation checks, grant/provider scan.

**G1 (S25) zero references.**
- `preflight_check.py`: `ProfileView.retrieval_mode` (from `generation_pipeline.retrieval.mode`; `None` when no block). New required `PreflightConfig.zero_reference_allowed_reasons: tuple[StrictStr, ...]` (explicit empty = none; distinct, non-empty entries).
- `check_references`: when `retrieval_mode == "auto"` and the job ends with 0 sent references (the `not drops and not sent` path, and a trim whose every item is dropped), derive the record's reason (`no_concept_matched` when the merged record shows 0 concepts; the `retrieval.reason` text for other stage reasons; anything not derivable = `reason_unrecorded`) and FAIL `references_zero` unless the reason is in `zero_reference_allowed_reasons`. `skipped` keeps FAILing `retrieval_skipped` unconditionally (decisions 531/532: an untrusted ledger must still retrieve; it is never an allowed reason). `retrieval_mode` `off` or `None` keeps today's behaviour.
- Run-level: new `previous_job_gate.py` (G2) calls `list_zero_reference_jobs.summarize` on each earlier run and refuses a latest attempt whose `cause != has_references` unless its reason is allowed by the same list.
- Finish line F1: a synthetic job shaped like gen-vn-02 (`retrieval {status: skipped, reason: ledger_untrusted}`, references 0) and a retrieved-with-0 job on an `auto` profile both FAIL (`retrieval_skipped`, `references_zero`); the same job with its reason in the list passes; an empty list refuses it; a config missing the field is refused; `off` profile unchanged. Both new codes appear in the verdict JSON.

**G2 (S08) verdict on disk.**
- Record `pm-verdict.json` beside `job.json` of each job (`runs/<run>/<run id>/<case>/pm-verdict.json`), written only by `pm_verdict.py record --job-dir D --verdict V --reason TEXT --opened-original` (PM tool; atomic replace). Fields: `schema` `pm-verdict/1`, `job_id`, `case_id`, `deliverable_sha256` (computed by the tool from `deliverable.*`), `input_sha256` (edit: source image hash from the job record; generation: `original_prompt_sha256`), `verdict` (one of the configured `allowed_verdicts`), `reason` (non-empty), `opened_original` (must be `true`), `decided_at`, `written_by` (`pm`).
- `previous_job_gate.py check --project-root R --plan P --config C`: finds every `job.json` under the plan's `output_root` outside the run about to start (no links followed, bounded count/size), requires a valid, hash-bound verdict for each, plus G1's run-level zero-reference check. Called first in `_preflight_refusal` of `run_generation_e2e.py` and `run_followup_edits.py` (new required `--verdict-gate CONFIG`; a missing argument or config is refused). Exit codes 0 pass, 1 refused, 2 cannot run.
- Config `configs/evaluation/r3-verdict-gate.example.yaml`: `required` (bool), `verdict_file_name`, `allowed_verdicts`, `max_record_bytes`, `max_jobs`, `zero_reference_allowed_reasons`; every field required. `required: false` is recorded in the run summary as `verdict_gate: not_required` (visible, never silent).
- Finish line F2: tmp tree with job A (no verdict) then a plan for run B: refused `verdict_missing`; with a verdict for another job id, a tampered deliverable hash, `opened_original: false`, an unknown verdict, a duplicate-key or oversize file: each refused with its own code; with a valid verdict: pass; no earlier jobs: pass; `required: false`: pass with the visible marker. Both drivers refuse before any service start (test on `_preflight_refusal` with doubles labelled as such).

**G3 (S23, 315, 457) source scan.**
- `tests/support/literal_table_scan.py` (AST) + `tests/support/literal_table_inventory.json` + `tests/unit/test_src_no_literal_tables.py`. Rows: (a) a dict / `MappingProxyType` / set / tuple-of-tuples literal at module or class level whose string keys match a decision/window id pattern, or whose name matches grant/window/decision words; (b) a provider or model name (string constant, or the `PROVIDER_*` constants) compared or used as a branch key inside function bodies, outside modules declared as adapter wiring. Every inventory row has `reason` and `class` (`protocol-bound` / `artifact-bound` / `safety-bound` / `defect-pending:<task>`), with the patterns and adapter-module list in the committed inventory (not in the scanner).
- Ratchet: a new row fails; a stale row fails (so removing `LEGACY_ARM_GRANTS` in 530 forces its entry out); an entry without a reason fails. At the base `LEGACY_ARM_GRANTS` is `defect-pending:T-LEGACY-GRANTS-DATA(530)`.
- Finish line F3: scanner unit tests on synthetic sources (grant table found; provider branch in logic found; adapter module skipped; reason missing; stale entry; new row); the ratchet passes on the base with the measured inventory; planting `{"601": (...)}` in a scratch copy of `src` fails it.

**G4 (S03/S06) question gate.**
- `question_guard.py` new checks on a `questions` write with options, in addition to `verified`: (i) `data.checked_against` (name configurable) is a non-empty list of strings that together name at least one decision id (pattern from config) and one standing rule id (`Sxx`, pattern from config), and every named id exists in `tasks/DECISIONS_INDEX.md` + `tasks/archive/DECISIONS_INDEX-*.md` / `tasks/USER_STANDING_RULES.md` (files from config; a cited id that does not exist is refused); (ii) no option text equals, after normalisation (NFKC, casefold, accents kept, punctuation and whitespace collapsed), an option of a question in the answered mirror (`answered_dir`, status `answered`) other than the question's own id; options shorter than `min_option_chars` normalised characters are exempt; a question with `reopens: [<id>]` naming an answered id whose evidence quotes user words is exempt for that id only (Q2).
- `guard_config.py`/`guard_config.json`: new required keys `checked_against_field`, `decision_pattern`, `rule_pattern`, `decision_files`, `rules_file`, `answered_dir`, `answered_status`, `reopens_field`, `min_option_chars`; a missing key refused by the existing `_section` validation. The committed `mode` stays the user's choice (`warn`, decision 509); the new rules obey it. Mirror missing/unreadable while the rule needs it: reported by name (`block` mode refuses, `warn` mode warns), not silently passed.
- Finish line F4: the 07:59 case (synthetic answered mirror holding the 06:49 "option B" text; a new question re-offering "smoke first" with the same text) is refused in `block` mode; a question without `checked_against`, with a citation of an id not in the files, with only decisions and no rule, passes none of them; short labels and the question's own earlier text pass; `reopens` with and without user-words evidence; Unicode/whitespace/case variants of an answered option match; mode `warn`/`off` behave as today; crash still exits 0.

**Order and checks.** G1 -> G2 (shares the lister and the list) -> G4 -> G3 (last: its inventory reflects the final tree). Per step: two task-file lines. Tests through `test_slot.py`, at most 2 workers, basetemp under `.tmp/audit-gates-run/`. Hypothesis property tests (decision 130) for the normaliser/matcher (idempotent, case/space-invariant, never matches below `min_option_chars`) and for the verdict-record parser (any mutation of a bound field is refused). Mutants (3-10, changed lines only) on a scratch copy.

**Test sets (named).**
- `tools/agent-workflow/tests/`: whole directory (every file imports `guard_config`/hooks: `test_question_guard`, `test_guard_config`, `test_guard_settings`, `test_hook_robustness`, `test_tool_guard`, `test_session_context`, `test_standing_rules`, `test_run_approval_gate`, rest).
- Preflight importers: `tests/unit/test_r3_e2e_preflight.py`, `test_r3_list_zero_reference_jobs.py`, `test_r3_batch4_interplay.py`, `test_profile_reader_strictness.py`, `test_b3_wire_ownership.py`, `test_generation_output_size_pipeline.py`, plus the tests that import `run_generation_e2e` / `run_followup_edits` (grep at build time, named in the task file).
- Configs sweep: `rg -l "configs/" tests` (the preflight example YAML and a new example YAML change).
- `test_bound_scope_ratchet` and `test_le_cap_ratchet` (the `scripts-cap` kind scans `scripts/`): run, because new scripts are added. `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the digest-pin suites: `not_run` unless `src/` or a profile changes (none planned); will be re-decided and reported at handoff.
- New: `test_r3_previous_job_gate.py`, `test_r3_pm_verdict.py`, `test_src_no_literal_tables.py`, `test_literal_table_scan.py`, additions to `test_r3_e2e_preflight.py` and `test_question_guard.py`.

### Configuration impact (all values in validated config; no source constant for a user choice)

| Value | Schema | Profile / example | Source literals kept |
|---|---|---|---|
| zero-reference allowed reasons (G1) | `PreflightConfig.zero_reference_allowed_reasons` (required) | `configs/evaluation/r3-preflight.example.yaml` (committed value proposed: `[no_concept_matched]`, the one reason the record can prove; PM confirms at approval, D1) | reason codes the record already writes: protocol-bound |
| verdict gate: required, file name, allowed verdicts, size/job bounds (G2) | new tool-config model in `previous_job_gate.py` (strict, all required, duplicate keys refused) | new `configs/evaluation/r3-verdict-gate.example.yaml` | `pm-verdict/1` schema id, `job.json`/`deliverable` names: protocol-bound; read-size and job-count limits are config values |
| question guard patterns, files, dirs, thresholds (G4) | `guard_config.py` `question_guard` section | `tools/agent-workflow/guard_config.json` | tool name `ArtifactData`, ops `set/update`: protocol-bound |
| grant/provider scan patterns, adapter modules, reasons (G3) | inventory JSON validated by the test | `tests/support/literal_table_inventory.json` | test-only |

Model, endpoint, device, GPU, worker, timeout, cache and lifecycle settings: not touched (no runtime service, no model load, no process started). Verdict gate has no lifecycle beyond a short-lived CPU process.

### Decisions taken (PM may overrule at approval)

- D1 (U1) the zero-reference declaration lives in the preflight/verdict-gate YAML per window, not in the pre-registered plan. D2 (U3) `min_option_chars` and the compound-label rule are config values; start at 12 normalised characters (a proposal, validated `>= 1`). D3 (U6) the verdict tool refuses `--opened-original` absence; docs say it binds hashes, it does not prove viewing. D4 `required: false` is allowed in config only if the run summary prints `not_required`. D5 new codes: `references_zero`, `verdict_missing`, `verdict_invalid`, `verdict_binding_mismatch`, `question_checked_against_missing`, `question_citation_unknown`, `question_option_repeats_answer`.

### PM rulings on Step 0 (2026-10-30; PM decisions pending the user's review)

1. Q1 yes: G2 applies between runs, including the L40S round; inside one batch run nothing stops (decision 508).
2. Q2 yes: a question may reopen a settled point only with `reopens: [<id>]` and the user's verbatim words in its evidence.
3. D1-D5 accepted. `question_guard` keeps the committed print-only mode (decision 503); G1 and G2 refuse (they guard GPU runs).
4. `--verdict-gate` is a required argument of both drivers; every committed caller is updated in this task; callers not visible are listed `not_run` with a path pattern. No hidden default.
5. G3: when 530 removes `LEGACY_ARM_GRANTS`, its allowlist row must fail as stale (tested with a synthetic tree).

Design refinement found while mapping callers (recorded, not a new question): smoke runs of S08 use one `output_root` per run (`runs/r3-smoke517-gen`, `-gen2`, `-src`), so "earlier runs under the plan's `output_root`" would not have caught gen -> gen2. The gate therefore scans `scan_roots` (config, project-relative dirs under `runs/`) plus the plan's own `output_root`, minus the run about to start. A scan root that does not exist is listed `absent` in the report and passes (a rental host has no laptop smoke runs); each Vast arm/flow has its own `output_root`, so the unattended batch is not stopped by its own earlier flows.

Callers found (grep over tracked files): drivers `scripts/r3_e2e/run_generation_e2e.py`, `run_followup_edits.py` (own `main`); kit steps in `configs/vast/l40s-host.json` and `configs/vast/rtx5090-host.json` (10 steps each: `flow-generation`, `flow-edit`, `flow-generate-edit`, `flow-followups`, `arm-qwen-image-10`, `arm-sdxl-10`, `arm-flux-ref-1..4`); `configs/vast/l40s-remote.json:94` (script name only); tests asserting driver argv: `tests/unit/test_vast_host.py`, `test_vast_remote_session.py`, `test_r3_e2e_generation_driver.py`, `test_r3_followup_edits.py`, `test_method_comparison.py`, `test_gpu_preflight_entry_points.py`; docs: `scripts/r3_e2e/README.md`, `docs/gpu-execution.md`, `configs/README.md`, `tasks/R3_GPU_BATCH_RUNBOOK.md` and the smoke task text (commands). Ignored callers not visible: `.tmp/**/chain-*.ps1`, `.tmp/pm-scripts/*`, `runs/**` launch scripts (`not_run`).

## Steps

(helper: `.tmp/audit-gates-run/rt.sh <name> <pytest args>` runs pytest through test_slot with the private basetemp)

- G1 step 1: `list_zero_reference_jobs.py` gets `zero_reference_reason` (+ `zero_reason` row field, `KNOWN_ZERO_REASONS`); `preflight_check.py` gets required `zero_reference_allowed_reasons`, `ProfileView.retrieval_mode`, a `check_references` wrapper raising `references_zero`; example YAML + tests added in `test_r3_e2e_preflight.py` and `test_r3_list_zero_reference_jobs.py`. `test_r3_e2e_preflight*.py` + lister: 362 passed before the lister tests were added.
- Ignored caller not visible: `configs/evaluation/r3-preflight-439.local.yaml` (main checkout, Git-ignored) lacks the new required field and is refused until the PM adds it (`not_run`).
- G2 design fixes (from reading terminal/job shapes): verdict binds `terminal.json` `deliverable_file`+`deliverable_sha256` (file bytes re-hashed), `job.json` `record.original_prompt_sha256`, and for a job without generation markers (`retrieval`/`prompt` in the record, i.e. an edit) a mandatory `original_input_sha256` of the file the PM opened. Run-level zero-reference rule uses the upcoming profile's `retrieval.mode` (`auto`) as "references enabled".

- G2 done: `scripts/r3_e2e/previous_job_gate.py` (+ `pm_verdict.py`, `configs/evaluation/r3-verdict-gate.example.yaml`); both drivers take the required `--verdict-gate`; 20 kit steps updated (10 in `l40s-host.json`, 10 in `rtx5090-host.json`, gate file first in `requires_files`); argv tests updated (`test_vast_host`, `test_r3_followup_edits`, `test_r3_e2e_generation_driver`, `_http`, `_edit_driver`, `test_r3_vast_job_sets`); new `tests/unit/test_r3_previous_job_gate.py` (83 passed). Driver maps a gate `ValueError` to `verdict_gate_unusable`. Kit/driver/preflight/vast set: 949 passed, 4 skipped; G1+G2 set 332 passed.
- G4 done: `question_guard.py` (checked-against line, answered-mirror repeat check, `reopens`), 13 new required `question_guard` keys in `guard_config.json`/`guard_config.py`; `tools/agent-workflow/tests`: 2505 passed, 2 skipped, 1 flake (`test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` fails under xdist, passes alone; file untouched). Committed mode stays `warn` (decision 503).
- G3 in progress: `tests/support/literal_table_scan.py` + `literal_table_inventory.json` (16 rows; 1 `defect-pending` = `LEGACY_ARM_GRANTS`); tests `tests/unit/test_src_no_literal_tables.py`, `tests/unit/test_literal_table_scan.py` next. Then lint, focused run, mutants, docs (README of scripts/r3_e2e, agent-workflow doc, implementation-notes), audit rows.

## Completion report

- **Work completed:** G1 (S25), G2 (S08), G3 (S23) and G4 (S03/S06) built with tests, all four PM rulings applied; no `src/` change, no Git write, no GPU, network or paid call.
- **Result and evidence (each check run once on the final bytes, private basetemp, `-n 2`):**
  - Ruff `check` and `format --check` clean on `src tests scripts` and, with its own `ruff.toml`, `tools/agent-workflow`. mypy (`files = src/image_correction`, unchanged) clean for `--platform win32` and `linux` (447 files). flake8 `src tests` clean; `scripts` and `tools` are outside the flake8 gate (970 older E501 findings there, none gated; ruff is their gate).
  - Tests: gate, drivers, kit, preflight, lister, ratchets and `tools/agent-workflow/tests`: 3,491 passed, 6 skipped (symlink privilege / Linux-only), 1 failed = `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` (wall-clock dependent under xdist, passes alone, file untouched). Importers, ratchets and pin-adjacent suites: 516 passed, 1 failed = `test_profile_reader_strictness::test_no_profile_reader_uses_a_plain_safe_load` (my new `load_strict_yaml_mapping`; fixed by naming it with its reason in `NON_PROFILE_SAFE_LOADS`, re-run 250 passed with the preflight tests). Config/kit sweep: 629 passed, 1 skipped.
  - Mutants (scratch copy under `.tmp/audit-gates-run/mut`, focused tests only): 8 of 8 killed: M1 G1 never refuses; M2 G1 admits a record with no reason (first SURVIVED: the core always fails a skipped retrieval first, so added `test_s25_the_wrapper_refuses_a_record_that_names_no_reason_even_if_the_core_passed`, then killed); M3 G2 `opened_original` unchecked; M4 G2 deliverable bytes not compared; M5 G3 stale row ignored; M6 G4 reopen without user words; M7 G4 decision-or-rule suffices; M8 G4 unknown ids accepted.
  - `not_run`: the four digest-pin suites (no `src/` or profile change, so no pin can move); the full suite (worktree rule, the Ubuntu CI of the push is canonical); Windows+Ubuntu dispatch; live GPU/paid use of the drivers; the ignored callers listed below.
- **Important changes and reasons:** G1 `preflight_check.py` (`references_zero`, required `zero_reference_allowed_reasons`, `ProfileView.retrieval_mode`) and `list_zero_reference_jobs.py` (`zero_reason`). G2 new `previous_job_gate.py`, `pm_verdict.py`, `r3-verdict-gate.example.yaml`; required `--verdict-gate` in `run_generation_e2e.py` and `run_followup_edits.py`; 20 kit steps in `configs/vast/{l40s,rtx5090}-host.json` updated; `tool_config.load_strict_yaml_mapping`. G3 `tests/support/literal_table_scan.py`, `literal_table_inventory.json` (16 rows), two test files. G4 `question_guard.py`, `guard_config.py`, `guard_config.json`, `test_question_guard.py`. Docs once: `scripts/r3_e2e/README.md`, `tools/agent-workflow/README.md`, `configs/README.md`, `docs/agent-workflow.md` (kept under its 6,000-character budget; condensed text archived verbatim in `tasks/archive/agent-workflow-md-condensed-20261030.md`), `tasks/R3_GPU_BATCH_RUNBOOK.md` (commands), `implementation-notes.md`.
- **Problems, risks and remaining work:**
  - A verdict file binds hashes and records the PM's statement `opened_original`; it cannot prove the PM looked.
  - G3 is syntactic: a table built from non-literal keys is invisible. `LEGACY_ARM_GRANTS` stays the one `defect-pending` row until decision 530 deletes it (its row then fails as stale and the ceiling falls to 0).
  - `question_guard` stays `warn` (decision 503): G4 prints, it does not refuse, until the user changes the mode.
  - Callers not visible from Git, `not_run` and each needs `--verdict-gate` or the new field before its next use: `.tmp/**/chain-*.ps1`, `.tmp/pm-scripts/*`, `runs/**` launch scripts, `configs/evaluation/r3-preflight-439.local.yaml` (main checkout, ignored, lacks `zero_reference_allowed_reasons`).
  - `tasks/USER_STANDING_RULES.md` check column (S03, S06, S08, S23, S25) is left to the PM at acceptance.
  - Two reviewers and a pre-mortem are required by the risk class (decision 130) and were not run by this implementer.

### Configuration audit

Literal classes: `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, `defect`. All rows: no model, device, endpoint, worker, deadline, cache, temp or lifecycle value is touched (no runtime service); CPU-only short-lived processes.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Zero-reference allowed reasons (G1) | `PreflightConfig.zero_reference_allowed_reasons` (required) | known, distinct codes; missing refused | `configs/evaluation/r3-preflight.example.yaml` (`[no_concept_matched]`) | `test_s25_the_gen_vn_02_record_is_refused_whatever_reasons_are_allowed`, `test_s25_zero_references_with_retrieval_on_need_an_allowed_reason` (override); `test_s25_zero_reference_reasons_are_a_required_known_list` (refusal) | reason codes the record writes: protocol-bound |
| Retrieval on/off for the S25 rule (G1) | the loaded runtime profile `generation_pipeline.retrieval.mode` (`ProfileView.retrieval_mode`) | the profile's own validation; `off` or undeclared leaves the check unchanged | committed profiles | same tests (`off` profile passes, `auto` refuses) | `"auto"`: protocol-bound (config enum) |
| Verdict gate `required`, `verdict_file_name`, `allowed_verdicts`, `scan_roots`, `max_record_bytes`, `max_deliverable_bytes`, `max_jobs`, `zero_reference_allowed_reasons` (G2) | `VerdictGateConfig` in `previous_job_gate.py`, loaded by strict YAML (all fields required, repeated keys refused) | pydantic strict; roots below `runs/`; budgets positive | `configs/evaluation/r3-verdict-gate.example.yaml` | `test_a_non_default_config_changes_the_outcome`, `test_required_false_starts_the_run_and_says_so`, `test_an_oversized_record_or_image_is_refused_not_cut`, `test_more_jobs_than_the_budget_is_refused_not_cut` (override); `test_a_missing_field_is_refused`, `test_an_invalid_value_is_refused`, `test_a_duplicate_key_or_an_unreadable_file_is_refused`, `test_a_scan_root_outside_runs_is_refused` (refusal) | `pm-verdict/1`, `job.json`/`terminal.json` names, exact key set, writer id: protocol-bound |
| `--verdict-gate` path of both drivers | required argparse argument (no default) | file under `configs/`, must exist and load | 20 kit steps in `l40s-host.json` and `rtx5090-host.json`, runbook commands | `test_the_driver_hook_refuses_with_the_closed_code_and_the_first_finding`, argv tests in `test_vast_host`, `test_r3_followup_edits`, `test_r3_e2e_generation_driver`; `test_the_driver_hook_refuses_a_gate_file_outside_configs_or_missing` (refusal) | none |
| Question guard: `checked_against_field`, id patterns, id files, `answered_dir`, `status_field`, `answered_status`, `reopens_field`, `reopen_evidence_pattern`, `min_option_chars`, `mode` (G4) | `guard_config.py` `question_guard` section (13 new required keys) | regex compile, non-empty lists, `min_option_chars >= 1`, mode block/warn/off | `tools/agent-workflow/guard_config.json` (mode `warn`, decision 503) | `test_the_checked_against_field_name_is_configuration`, `test_the_min_option_chars_value_is_configuration`, `test_the_answered_status_value_is_configuration`, `test_mode_warn_and_off`, `test_override_collection_and_field` (override); `test_every_question_guard_field_is_required`, `test_invalid_question_guard_config_is_refused`, `test_missing_question_guard_section_is_refused` (refusal) | tool name `ArtifactData`, ops `set/update`: protocol-bound |
| Literal-table scan patterns and reviewed rows (G3) | `tests/support/literal_table_inventory.json` (`patterns`, `rows`, `defect_pending_ceiling`) | row key unique, class/action pair allowed, reason >= 60 characters and unique, owner only on `defect-pending` | the same file | `test_literal_table_scan.py` (planted `"601"` table fails, `LEGACY_ARM_GRANTS` row stale on a synthetic tree); `test_rows_are_complete_and_their_reasons_are_real`, `test_defect_pending_rows_only_fall` (refusal) | test-only; one `defect-pending` row (`LEGACY_ARM_GRANTS`, decision 530) |
| Retained literals in the changed path | n/a | n/a | n/a | `MIN_MODULES = 300` (test-only coverage guard); `INPUT_AREAS`, `EVIDENCE_AREA` (safety-bound containment under `data/`, `runs/`); `EXIT_*` codes (protocol-bound); no `le=`/`maximum=` added to `scripts/` | as listed; none `defect` |

## Handoff

- **Current status:** G1-G4 built, linted, tested, mutated (8 of 8 killed) and documented in this worktree; uncommitted, awaiting the two reviewers and the PM.
- **What was already done:** Step 0, the PM rulings, the four gates with tests, lint (ruff, mypy win32+linux, flake8 `src tests`), the focused runs and mutants above, docs once, scratch cleanup.
- **What the next agent must do:** review the delta (high-risk class: authorization and evidence binding, two reviewers); the PM merges, adds the check column of S03/S06/S08/S23/S25, passes `--verdict-gate` in the ignored callers, adds `zero_reference_allowed_reasons` to the local 439 preflight config, and lets the Ubuntu CI of the push run the full suite.
- **What must not be repeated:** the research reading, the lint and focused runs on these bytes, the 8 mutants; do not edit `src/` (530 owns `LEGACY_ARM_GRANTS`); do not add `le=`/`maximum=` to `scripts/`.

## AUTO PROGRESS 2026-10-30T08:55:39+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-gates):
  - `## r3-audit-gates-20261030`
  - `M configs/evaluation/r3-preflight.example.yaml`
  - `M configs/vast/l40s-host.json`
  - `M configs/vast/rtx5090-host.json`
  - `M scripts/r3_e2e/list_zero_reference_jobs.py`
  - `M scripts/r3_e2e/preflight_check.py`
  - `M scripts/r3_e2e/run_followup_edits.py`
  - `M scripts/r3_e2e/run_generation_e2e.py`
  - `M scripts/r3_e2e/tool_config.py`
  - `M tests/unit/test_r3_e2e_edit_driver.py`
  - `M tests/unit/test_r3_e2e_generation_driver.py`
  - `M tests/unit/test_r3_e2e_generation_http.py`
  - `M tests/unit/test_r3_e2e_preflight.py`
  - `M tests/unit/test_r3_followup_edits.py`
  - `M tests/unit/test_r3_list_zero_reference_jobs.py`
  - `... 15 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tests/unit/test_src_no_literal_tables.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tests/support/literal_table_scan.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/scripts/r3_e2e/pm_verdict.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/scripts/r3_e2e/preflight_check.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/scripts/r3_e2e/previous_job_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tools/agent-workflow/tests/test_question_guard.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tools/agent-workflow/hooks/question_guard.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tests/unit/test_literal_table_scan.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tasks/R3_AUDIT_GATES_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-audit-gates/tests/support/literal_table_inventory.json`
- last assistant text: Import blocks need isort ordering (ruff sorts constants, classes, then functions).

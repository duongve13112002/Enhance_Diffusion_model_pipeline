> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D6: Deterministic-Composite Configuration Rules

Source: [R2 capability audit](R2_CAPABILITY_AUDIT_REPORT.md) item D6. User decision 105 item 4 (2026-10-01) asks for a tracked task. Plan R2 position: after missing-object placement (C2), before the P8 Astra audit. This position is a PM proposal.

## Task brief

- **Task name:** D6, settle the two PM-only deterministic-composite rules.
- **Responsible role:** PM. The user decides the rules. An implementer is needed only if the user picks option B below.
- **Task difficulty and assigned model:** a decision, with no model needed. If option B is chosen, the task is medium and goes to tier 2 (GPT-6.1 Sol first).
- **Reasoning effort and reason:** assigned when option B is chosen.
- **Preloaded skills:** `config-audit` and `handoff-report` when an implementer is assigned.
- **Objective:** turn the two refusals below from "PM decision pending user review" into either approved rules or evidence-backed behaviour.
  1. Configuration loading refuses `correction.review.mode: automatic` while any ordered route uses `deterministic_composite` (`implementation-notes.md` P3-2).
  2. Configuration loading refuses an `ordered_service_ids` list whose routes use different preservation strategies (`implementation-notes.md` P3-4; `docs/editors.md`).
- **Current status:** see "User decision 114" below. Before that decision: both refusals are implemented and tested as fail-closed safety rules, but the user never approved them.
- **What was already done:** the capability audit classified both as weak D items. They restrict configuration but do not hide a capability that the evidence supports.
- **Options for the user:**
  - **A. Approve as rules (PM recommendation).** No code change. Record the user decision in STATUS, and drop the "pending user review" wording in `implementation-notes.md` and `docs/editors.md`.
  - **B. Lift the automatic-review refusal.** First bind reviewable composite evidence (source, mask, raw and final hashes, plus the zero-outside-mask check) into the automatic review input. Then add tests for both the accepted and the refused case. The mixed-strategy rule stays unless the user also lifts it.
- **Scope and affected files (option B only):**
  - `src/image_correction/config.py` (review and route validation);
  - the review input assembly;
  - `configs/*.yaml` examples;
  - `docs/editors.md` and `implementation-notes.md`;
  - focused tests.
- **Expected output:** the recorded user decision. For option B, a reviewed candidate as well.
- **Acceptance criteria:**
  - No rule remains labelled "pending user review".
  - For option B, automatic review of a composite route uses bound composite evidence, and a route without that evidence still refuses.
- **Constraints and security cautions:**
  - Never treat a composite as proof that the editor preserved pixels.
  - Do not weaken the zero-mismatch-outside-mask verification.
- **What must not be repeated:** the capability audit itself.

### Configuration impact

Option A: none. Wording only; the validated `correction.review.mode` and `correction.candidate_policy.ordered_service_ids` semantics are unchanged.

Option B changes how `correction.review.mode` is validated for composite routes. That needs a new example profile and a non-default override test.

## User decision 114 (2026-10-02) and assignment

- **Automatic-review refusal:** option B, user-confirmed. Bind composite evidence into automatic acceptance, and lift the configuration refusal only because that runtime gate exists.
- **Mixed-strategy rule:** approved as a rule, user-confirmed. One preservation strategy per `ordered_service_ids`. Only the "PM decision pending user review" wording changes; the code is unchanged.
- **Order:** P4a → D6 → D7 → P4b. `config.py` and `deterministic_composite.py` are inside the served-evidence hash scopes, so D6 must merge before the P4b GPU requalification.

### Assignment

- **Host and model:** Codex CLI, `gpt-6.1-sol`, tier 2 attempt 1 (Sol first by default).
- **Difficulty:** medium to moderately hard. **Risk:** high (evidence binding, automatic acceptance).
- **Reasoning effort:** high, because a wrong gate silently completes a job without human review.
- **Skills:** `config-audit` and `handoff-report` (named in the prompt; Codex has no preload).
- **Review:** a fresh Sol 6.1 and an Opus 5.5 (high-risk rule for Sol work).
- **Base:** main after the P4a merge (`c0b8b96`).

### Required behaviour

1. **Configuration.** `CorrectionSettings.validate_preservation_routes` no longer refuses `review.mode: automatic` with a `deterministic_composite` route. The mixed-strategy refusal and the `production_eligible` refusal (`config.py`, service-level check) stay.
2. **Runtime gate.** In `candidate_coordinator.py`, automatic acceptance of a result whose route uses `deterministic_composite` additionally requires all of the following. Otherwise the job goes to `AWAITING_CANDIDATE_REVIEW` with a new fixed reason code (for example `composite_evidence_unbound`), never `COMPLETED`.
   - `result.composite` is present, its provenance `outcome` is `composited`, and `_has_bound_raw_candidate(result)` holds (source, support mask, raw candidate and final hashes bound to the persisted artifacts).
   - The zero-decoded-pixel mismatch outside the mask was verified for this result. Use the existing composite verification record; do not recompute a weaker check, and do not treat a missing record as a pass.
   - The technical report and the automated checks that produced `PASSED_AUTOMATED_CHECKS` evaluated the composite final (its `final_sha256`), not the raw candidate.
   - The persisted candidate/job record binds the composite provenance, so a later reader can tell that the accepted image is a composite.
   - A `no_op` composite (empty mask) keeps its existing pause behaviour.
3. **Native routes.** Automatic acceptance of `native_only` routes is unchanged.
4. **Never** describe the composite as editor preservation evidence, in code, logs, reason codes or docs.

### Acceptance criteria

- A composite route under `automatic` review completes automatically only with bound, verified composite evidence. Each missing or mismatched element in item 2 routes to review: tracked tests cover each one separately.
- The previous refusal test is replaced by an accepted-load test, and the mixed-strategy and non-production refusals are still tested.
- An example profile (or a documented override in an existing example) shows `automatic` review with a composite route, and a non-default override test loads it.
- No new Python module (hash-scope invariant); `tests/unit/test_evidence_hash_scopes.py` stays green.
- `implementation-notes.md` P3-2 and P3-4 and `docs/editors.md` drop the "pending user review" wording and cite user decision 114.

### Configuration impact

- `correction.review.mode` (`config.py`, `CorrectionReviewSettings` and `CorrectionSettings.validate_preservation_routes`): the value `automatic` becomes valid with `deterministic_composite` routes. Profiles: `configs/dev.yaml` is **not** changed (frozen for P4b); use an example under `configs/` or an override test.
- `correction.candidate_policy.ordered_service_ids` with mixed strategies: unchanged, still refused.
- No new setting. The new reason code is protocol-bound.

## Handoff

- **Current status:** `IMPLEMENTING`, assigned to Sol 6.1 tier 2 attempt 1.
- **What was already done:** the audit, the existing fail-closed implementation and the user decision.
- **What the next agent must do:** implement the required behaviour above in a worktree from `c0b8b96`.
- **What must not be repeated:** re-auditing the rules; reopening the mixed-strategy decision.


## Attempt 1

### Task brief

- **Task name:** R2 D6, bind composite evidence into automatic review.
- **Responsible role:** implementer; Codex CLI; assigned GPT-6.1 Sol, tier 2 attempt 1, effort high.
- **Objective:** implement user decision 114 exactly, leaving the candidate uncommitted.
- **Scope:** configuration validation, coordinator route/evidence binding, explicit existing
  measured provenance, focused tests, example comments and requested docs. No new Python module.
- **Base and branch:** `b35d2ab`, `codex/d6-composite-20261002` (the user assignment supersedes
  the earlier `c0b8b96` task planning base).
- **Skills applied:** [.claude/skills/config-audit/SKILL.md](../.claude/skills/config-audit/SKILL.md)
  and [.claude/skills/handoff-report/SKILL.md](../.claude/skills/handoff-report/SKILL.md).
- **Constraints:** CPU-only, canonical read-only venv, no installs/network/provider/GPU,
  no credentials, runs, knowledge modules, frontend, full suite, commit or push.
- **Acceptance criteria:** final-bound verified composite and durable provenance required;
  individual missing/mismatched elements pause with `composite_evidence_unbound`; native,
  mixed-strategy, non-production and no-op rules retained.

### Configuration impact

Copied the agent task template to `.tmp/d6/task-brief.md` and completed Configuration impact
before runtime edits. Existing `CorrectionReviewSettings.mode` and
`CorrectionSettings.validate_preservation_routes` in `config.py` now permit `automatic`
with composite routes. Existing `correction.preservation.<service_id>.strategy` is explicitly
bound to CandidateRoute with no default. `configs/services/correction.example.yaml` documents
the non-default mode override; frozen `configs/dev.yaml` is unchanged. No setting is added.
Model/provider/path/device/resource/concurrency/inference/timeout/lifecycle values are
unchanged: this modifies acceptance of already-produced evidence, not execution parameters.
Mixed strategies and non-production automatic routes remain refused. The fixed reason is
protocol-bound; evidence presence/binding and zero decoded mismatch are safety-bound.

### Completion report

**Work completed:** lifted only the automatic/composite refusal; explicitly bound configured
route strategy; required existing measured provenance and zero-outside technical metrics,
final-bound technical/independent visual/final-decision evidence, immutable candidate summary
and same-job source/mask/raw/final artifacts before automatic completion. The primitive now
writes its measured zero counts explicitly instead of relying on schema defaults. Missing
records/defaulted measurements, mismatches and persistence errors pause for candidate review.
The raw candidate stays retained and no claim of editor preservation is made. Updated P3-2,
P3-4, editors documentation and the standalone correction example once.

**Result and evidence:** CPU unit/mock_contract evidence only; synthetic rasters and explicit
editor/SAM/visual-verifier doubles. Final selected population: 694 tests. The original focused
run had 690 passed and two failures; the corrected coordinator/hash-scope rerun had 168 passed,
including two newly added absence cases. Unchanged passing results are reused; all selected
tests have passing evidence and no focused failure remains. The first failure was a fixture
expecting ValueError for a TypeError; the second copied config bytes before the formatter
changed them mid-run. Source stayed frozen throughout the corrected hash-scope and mutant runs.
No new library API or dependency; canonical environment/origins asserted. Python 3.12.10,
Pydantic 2.13.5, Pillow 12.3.0, pytest 9.1.1, flake8 7.3.0, Ruff 0.16.7, mypy 2.3.1.

All Python commands use `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`,
`PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and
TMP/TEMP/TMPDIR plus mypy/Ruff caches under `.tmp/d6`. No pytest parallel workers.
The helper `.tmp/d6/run.ps1` provided these environment settings during execution (removed
as scratch at handoff). Exact check arguments and retained reports:

| Check arguments after the interpreter | Result | Report |
|---|---|---|
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6/pytest-focused tests/unit/test_config.py tests/unit/test_config_preservation.py tests/unit/test_config_r1_edges.py tests/unit/test_candidate_coordinator.py tests/unit/test_composite_pipeline.py tests/unit/test_deterministic_composite.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_correction_jobs_api.py tests/unit/test_correction_runtime.py tests/unit/test_openai_images_correction_route.py tests/unit/test_openai_images_production_and_geometry.py -q` | 690 passed; 2 failures repaired below | `.tmp/d6/focused.log` |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6/pytest-delta tests/unit/test_candidate_coordinator.py tests/unit/test_evidence_hash_scopes.py -q` | 168 passed; both failures resolved | `.tmp/d6/delta.log` |
| `-m flake8 src tests` | passed, exit 0 | `.tmp/d6/flake8.log` |
| `-m ruff check src tests scripts` | passed | `.tmp/d6/ruff-check.log` |
| `-m ruff format --check src tests scripts` | 383 files formatted | `.tmp/d6/ruff-format.log` |
| `-m mypy --platform win32` | no issues, 154 source files | `.tmp/d6/mypy-win32.log` |
| `-m mypy --platform linux` | no issues, 154 source files; static platform check only | `.tmp/d6/mypy-linux.log` |
| Scoped `git diff --check -- src tests tasks docs/editors.md configs/services/correction.example.yaml implementation-notes.md` | passed | self-review |
| Canonical venv/user-site and module import-origin assertions | passed | `.tmp/d6/environment.log` |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Automatic composite mode allowed | `correction.review.mode`; CorrectionReviewSettings / CorrectionSettings | Existing mode enum; service-level eligibility check retained | `configs/services/correction.example.yaml` documented `automatic` override | `test_automatic_review_loads_for_composite_routes`, `test_automatic_composite_example_override_reaches_configured_route` | configurable |
| Exact route strategy reaches coordinator; no hidden default | `correction.preservation.<service_id>.strategy`; CorrectionPreservationSettings | Required typed CandidateRoute strategy, explicit runtime mapping | same example `deterministic_composite` entry | example override test; callback validation test; `strategy_mismatch`, `route_native`, `native_labels_with_composite` cases | configurable; enum spellings protocol-bound |
| Missing provenance / non-composited outcome cannot accept | No user override: automatic safety gate | Composite record required; outcome must be composited | same example override | `composite_missing`, `composite_provenance_missing`, `outcome_no_op`, `raw_technical_missing` cases | safety-bound; schema field/outcome names protocol-bound |
| Explicit existing measured outside/core/band record; zero decoded mismatches | No user override: existing CompositeProvenance and technical report | All measured fields explicitly set; each mismatch count zero; no editor claim | existing composite settings unchanged | pipeline explicit-record assertion; each `*_record_missing`, `*_nonzero`, `editor_claim` case | safety-bound zero; record field names protocol-bound |
| Retained raw/source/candidate identities bound | Existing replay/provenance schemas; no setting | `_has_bound_raw_candidate`, route capability, final decision identity | same example | `source_hash`, `raw_hash`, `raw_provenance_missing`, `raw_provenance_hash`, `raw_bytes`, `decision_raw` | safety-bound; schema names protocol-bound |
| Technical final identity and existing zero-outside/support measurement required | Existing technical report; configured strategy unchanged | Final SHA, source SHA, support count, zero outside, passed complete checks | existing technical profile unchanged | `technical_missing`, `technical_raw`, `technical_source`, `technical_metrics_missing`, `technical_outside_missing`, `technical_outside_nonzero`, `technical_support_mismatch`, `technical_checks_missing`, `technical_check_failed` | safety-bound zero/completeness; status/check IDs protocol-bound |
| Automated visual/decision checks evaluate final | Existing verification / result-gate schemas; no setting | Independent final/source-bound visual report; passed independent final decision; RESULT_GATE stage | same example | `visual_missing`, `visual_raw`, `visual_source`, `visual_not_independent`, `decision_missing`, `decision_raw`, `decision_not_passed`, `decision_not_independent`, `stage_mismatch` | safety-bound binding; enum/status names protocol-bound |
| Persisted candidate/job binds exact composite provenance and reports | Existing job store configuration unchanged | One matching candidate; eligibility/reviewable metadata; hash-bound FINAL_REPORT equals expected summary | same example | `persisted_candidate_missing`, `persisted_ordinal_mismatch`, `persisted_record_not_reviewable`, `persisted_provenance_missing`, `persisted_provenance_wrong`, `persisted_technical_raw`, `persisted_visual_raw`, `persisted_report_missing`, `persisted_report_corrupt` | safety-bound cardinality 1/binding; artifact kind/summary keys protocol-bound |
| Same-job source/mask/raw/final/optional reviewed-mask artifacts hash-bound | Existing artifact root/source-of-truth unchanged | Artifact IDs, kinds, metadata hashes and read bytes; unique source; reviewed-mask link when present | same example; existing dilation override | `mask_hash`, `final_hash`, `mask_bytes`, `final_bytes`, each `persisted_*_missing` / `*_unlinked`; valid dilation 0/1 cases | safety-bound; artifact kinds/summary keys protocol-bound |
| Every evidence/persistence failure pauses with fixed reason | `correction.review.mode: automatic`; no new option | AWAITING_CANDIDATE_REVIEW before completion; typed persistence failures mapped | same example | individual absence/mismatch cases including missing provenance/raw technical and corrupt/missing persisted report | protocol-bound `composite_evidence_unbound` / state; safety-bound refusal |
| Native acceptance, non-production and mixed-strategy refusals, no-op pause retained | Existing review/eligibility/order/strategy settings | Existing rules remain | frozen dev unchanged | native `test_automatic_review_completes_only_eligible_passed_candidate`; `test_ordered_routes_must_share_one_strategy`; `test_automatic_review_still_refuses_non_production` for native/composite; `test_automatic_composite_empty_mask_keeps_no_op_pause` | configurable existing values; unchanged safety/protocol rules |

No unclassified retained runtime literal or material default. Model identity, device, resource,
geometry, inference, deadline, retries, cache/output and lifecycle choices are unchanged.
Test-only corrupt bytes, digests, counts, fixture IDs and synthetic limits are test-only.

### Targeted copied-source mutants

Tracked inputs only were copied under `.tmp/d6/mutant-copy`; every run used
`-m pytest -p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<unique .tmp/d6 path> -q`
with the copied `test_d6_origin.py::test_import_origin` and only the target below.
That assertion checked coordinator, config and primitive import paths. Baseline: 9 passed.
Every mutant produced exactly one intended test failure and one passing origin assertion;
no import/setup failure counted as a kill. Exact argv/results: `.tmp/d6/mutants.json`.

| Changed-line mutant | Focused target | Result |
|---|---|---|
| gate-bypass | missing composite | killed |
| omitted-measurement-pass | missing explicit outside record | killed |
| outside-mismatch-pass | nonzero decoded outside mismatch | killed |
| visual-raw-pass | visual report on raw | killed |
| source-artifact-unbound | missing persisted source | killed |
| persisted-provenance-unbound | missing persisted provenance | killed |
| measured-record-omitted | pipeline explicit measured-record assertion | killed |
| configured-strategy-ignored | non-default automatic example / configured strategy mapping | killed |

### Self-review

| Dimension | Evidence and conclusion |
|---|---|
| Correctness and every acceptance criterion | Required gate checked before COMPLETED; each evidence absence/mismatch has a tracked case; valid plain/dilated composites and native acceptance pass. |
| Edges / failure paths | Omitted schema defaults, no-op, route mismatch, missing reports, raw-bound checks, persistence exceptions/corruption tested. No weaker pixel check is recomputed. |
| Security / secrets / authorization | Opaque credentials untouched; source/mask/raw/final hashes, same-job artifact kinds and immutable summary checked; route/capability identities bound. |
| Evidence integrity | Full persisted provenance/automated reports equality plus actual artifact byte hashes; explicit primitive measurements and final technical zero count required. No editor preservation claim. |
| Configuration | Each changed behavior audited above; explicit required route strategy; example override exercised; dev frozen; no settings or defaults added. |
| Lifecycle / concurrency / cleanup | Scheduler, cleanup ownership and budgets unchanged; focused coordinator/caller lifecycle and overlap tests passed. No development services started. Scratch cleanup recorded below. |
| API / types / platform | Existing Pydantic model_fields_set/model_dump and store APIs inspected in source/environment; all caller constructors updated. Both mypy platforms pass; Linux execution remains not_run. |
| Tests / mutations / docs / scope | Focused regressions and eight changed-line mutants; hash-scope test green; no new module; only allowed scoped files changed. Requested docs/decision wording updated once. |

**Important changes and reasons:** an explicit route strategy is required because result metadata
alone could omit/mislabel a composite; schema defaults alone cannot count as measured evidence.
Hash-checking persisted artifacts uses the existing store; it does not substitute a weaker pixel
check or claim a new live qualification. Persistence failure can leave partial artifacts or no
candidate row; the job stays paused and store recovery remains outside this task. Automatic
completion still requires production eligibility. No new library/dependency/runtime policy.

**Problems, risks and remaining work:** no unresolved implementation or focused-check failure.
This is ready for independent CPU/source review, not release or live acceptance. Shared source
hash scopes become stale; preserve existing evidence and requalify under PM authorization.

**not_run:** full suite (forbidden), installs/network/GPU/provider/cloud calls (forbidden),
Linux runtime/CI and image-quality/performance/live qualification (unavailable/out of scope),
independent fresh Sol/Opus review (next assignment), commit/push (forbidden). Earlier mutants
and reviewer runners: not_run, unchanged targets / not part of this attempt.

### Handoff

- **Current status:** REVIEWING; local implementer work complete, uncommitted.
- **What was already done:** decision 114 implemented, configuration audit, docs, focused
  regression/delta checks, eight targeted mutants, static checks and self-review complete.
- **What the next agent must do:** verify `.tmp/d6/candidate-manifest.json`, perform the
  assigned fresh Sol and Opus independent review; PM integrates D6 before D7/P4b and
  requalifies affected served evidence under separate authorization.
- **What must not be repeated:** capability audit, mixed-strategy decision, full suite in this
  worktree, broad mutant replays, provider/GPU calls, old evidence rebinding, credential access,
  or commit/push by this implementer. Reuse hash-verified unchanged passing checks.
- **Lessons learned:** freeze source formatting before hash-scope tests copy bytes; a source
  edit during such a run invalidates its equality assertion. Fixed fixture expectations do
  not require repeating unchanged passing files.


### Cleanup outcome

Attempted both a containment-checked bulk scratch deletion and deletion of explicitly named
`.tmp/d6/mutant-copy`, `.tmp/d6/mypy`, `.tmp/d6/ruff` and `.tmp/d6/os-temp` trees.
Automatic approval review rejected both commands with `blocked by policy`; neither deletion
ran. Reclaimed **0 bytes**. Retained owned scratch: **234,821,952 bytes
(223.94 MiB)** in 479 paths, listed exactly in
`.tmp/d6/cleanup.json`. This includes the copied tree, basetemps, mypy/Ruff caches, OS-temp
redirect, helper scripts and test-owned `.tmp/tests/<id>` fixtures. Only metadata was inventoried;
no credentials or private runtime evidence was inspected. All test/mypy/mutant child processes
exited; no development server/worker was started. PM must remove the inventoried scratch under
its authorized cleanup process; do not bypass the approval rejection. Small cited reports and
the candidate manifest remain available. This cleanup limitation does not establish release
acceptance; independent review remains pending.

## Attempt 2

### Task brief and Configuration impact

Implementer: Codex CLI, assigned `gpt-6.1-sol`, high effort, tier 2 attempt 2
(second Sol attempt), branch `codex/d6-composite-20261002`, base `b35d2ab`.
One PM-triaged P2 list from both independent reviews, read with their probe steps.
Applied `.claude/skills/config-audit/SKILL.md` and `handoff-report/SKILL.md`.
Copied `tasks/AGENT_TASK_TEMPLATE.md` to `.tmp/d6a2/task-brief.md` and completed
Configuration impact before runtime edits. Detailed plan: `IMPLEMENTATION_PLAN.md`.

No execution setting changes: model family/variant/task/format, provider, endpoints,
paths, device/GPU topology, dtype, RAM/VRAM, concurrency/batch, image geometry,
inference, retries/deadlines, cache/temp/output and lifecycle are unchanged.
`CorrectionReviewSettings.mode` and `CorrectionPreservationSettings.strategy` in
`config.py` still supply the same validated values; the existing
`configs/services/correction.example.yaml` automatic override applies. `configs/dev.yaml`
is unchanged. Only acceptance/persistence safety semantics and durable
`CompositeProvenance` evidence semantics change; no new user setting or module.

### Completion report

**Result:** PM-triaged fixes implemented; REVIEWING, pending two fresh delta reviews.
CPU unit/mock_contract and synthetic replay evidence only. No editor-preservation claim.

| Finding | Change and reason | Tracked regression |
|---|---|---|
| OPUS-F1 | Composite persistence exceptions now settle directly in terminal NEEDS_REVIEW / composite_evidence_unbound (PM-authorized alternative). The post-persist failure gate pauses only with exactly one reviewable record for the ordinal. Native exception behavior unchanged. Corrected contradictory editors/P3-2/Attempt-1 doc wording. | test_automatic_composite_store_failure_is_terminal, both record and composite-artifact failures; existing persisted_candidate_missing / persisted_record_not_reviewable / persisted_ordinal_mismatch; new persisted_candidate_duplicate; every paused negative asserts one reviewable record |
| SOL-F1 | Extracted the existing durable hash checks into _has_durable_composite_integrity, shared by automation and human ACCEPT. Every mandatory report/source/raw/final/mask/optional reviewed-mask artifact must be stored and hash-match its provenance. ACCEPT raises fixed composite_evidence_unbound without state/ETag change; REJECT remains available. Quality is independent. | test_review_accept_requires_durable_composite_integrity: missing/altered bytes for every bound artifact plus the exact absent-source probe; test_review_can_accept_intact_composite_without_automated_visual_checks for every review mode, current and legacy measurements |
| SOL-F2 | Omitted outside/core/band counts now remain None through JSON serialization/reconstruction. Fresh decoded verification explicitly emits decoded_composite_verification_v1; automation requires the identity and measured zeros. Legacy serialized zeros cannot acquire the identity by default. | test_serialized_omitted_measurements_never_authorize_replay: each count, all counts, missing identity/legacy zeros, and positive measured replay; real PipelineReplayRecord / _replay_hit; primitive/pipeline tests |
| Remaining Sol later-route probe | Converted the independent REJECT/resume probe into tracked coverage. | test_resumed_later_composite_route_rechecks_durable_evidence |

### Checks and exact commands

Canonical read-only interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
Every Python command sets `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/TMPDIR to `.tmp/d6a2/os-temp`.
Ruff and mypy caches are under `.tmp/d6a2`. Venv/pip/user-site/application origin
assertions passed (`environment.log`; Pydantic 2.13.5). One pytest process at a time,
no `-n`. Arguments below follow that interpreter.

| Command / arguments | Actual result | Report under .tmp/d6a2 |
|---|---|---|
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6a2/pytest-focused-20261002 tests/unit/test_candidate_coordinator.py tests/unit/test_deterministic_composite.py tests/unit/test_composite_pipeline.py tests/unit/test_evidence_hash_scopes.py -q` | 277 passed, 7 expected-state failures; 101.80s. All new integrity/replay cases passed. | focused.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6a2/pytest-correction-20261002 tests/unit/test_candidate_coordinator.py -k 'missing_or_mismatched and (mask_hash or raw_hash or final_hash or raw_bytes or final_bytes or mask_bytes or persisted_report_corrupt)' -q` | 7 passed; expectations corrected for faults that prevent record persistence | correction.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6a2/pytest-cardinality-20261002 tests/unit/test_candidate_coordinator.py -k 'missing_or_mismatched and persisted_candidate_duplicate' -q` | 1 passed, new cardinality case | cardinality.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6a2/pytest-pause-assertions-20261002 tests/unit/test_candidate_coordinator.py -k 'missing_or_mismatched and not persisted_candidate_duplicate' -q` | 58 passed after adding record/cardinality assertions to the changed test body | pause-assertions.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/d6a2/pytest-human-quality-20261002 tests/unit/test_candidate_coordinator.py -k test_review_can_accept_intact_composite_without_automated_visual_checks -q` | 6 passed after extending the positive test to legacy measurement absence | human-quality.log |
| `-m flake8 src tests` | exit 0 | flake8-final.log |
| `-m ruff check src tests scripts` | passed | ruff-check-final.log |
| `-m ruff format --check src tests scripts` | 383 files already formatted | ruff-format-final.log |
| `-m mypy --platform win32 --cache-dir .tmp/d6a2/mypy-win32` | no issues, 154 source files | mypy-win32.log |
| `-m mypy --platform linux --cache-dir .tmp/d6a2/mypy-linux` | no issues, 154 source files; static platform check only | mypy-linux.log |
| Scoped `git diff --check`; dev profile diff; scoped untracked source/config/test/doc query | passed; dev unchanged; no new Python module or extra candidate files | self-review |

Final selected population: **288 tracked tests have passing evidence** (284 original,
one duplicate-record case and three extra legacy human-quality cases). No focused
failure remains. Unchanged passing files/results are reused; the four-file suite was
not rerun. First expectation failures reflected the new terminal persistence rule,
including synthetic corrupt hashes/bytes and the store's report-read validation.
Static checks ran initially and on the changed test delta; final lint/format checks
were required after new cardinality/legacy assertions changed test bytes. No repeated
mypy or unchanged hash-scope suite. Existing native, mixed-strategy, non-production and
empty-mask semantics are unchanged; Attempt 1's hash-verified unchanged config/caller
coverage is retained, not rerun.

### Configuration audit delta

| Operational value or behavior | Configuration/source of truth | Validation | Example/profile | Override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Persistence exception settles terminal, not a review pause | Existing correction.review.mode; CandidateCoordinator failure path | Only composite automation intercepts; native re-raises | Existing correction.example.yaml automatic override | test_automatic_composite_store_failure_is_terminal, record/artifact; corrupt-byte/hash negative cases | protocol-bound NEEDS_REVIEW/composite_evidence_unbound |
| Exactly one reviewable stored record per ordinal before pause | Existing CandidateAttemptRecord; no user override | Cardinality and reviewable flag | Same example; no profile change | missing/duplicate/ordinal/unreviewable cases and new assertions on every negative pause | safety-bound cardinality 1 / reviewability |
| Shared durable integrity at automatic and human completion | Existing artifact store and CompositeProvenance; no setting added | Same-job/kind metadata and actual SHA-256 bytes, report/provenance binding, unique source, all mandatory artifacts, optional reviewed mask | Same example, dilation fixture 1 | test_review_accept_requires_durable_composite_integrity; existing persisted artifacts/report/provenance cases | safety-bound hashing/cardinality; protocol-bound artifact/schema names |
| Human quality may resolve automated visual absence and legacy measurements | Existing correction.review.mode; no new option | Artifact integrity remains mandatory; refusal leaves job and ETag unchanged; REJECT available | Same example | test_review_can_accept_intact_composite_without_automated_visual_checks: non-default ALWAYS_REVIEW/POLICY_SELECTABLE/AUTOMATIC, legacy/current; reject after refusal | safety-bound acceptance separation; protocol-bound decision/state/code |
| Outside measurement absence survives durable round trip | CompositeProvenance.outside_mismatch_pixels; no user override | Literal[0] or None, default None, explicit primitive measurement | Same example; no execution change | serialized replay[outside_mismatch_pixels], [all_measurements]; fresh primitive tests | safety-bound zero/absence |
| Core measurement absence survives durable round trip | CompositeProvenance.core_mismatch_pixels | Literal[0] or None, default None | Same example | serialized replay[core_mismatch_pixels], [all_measurements] | safety-bound zero/absence |
| Band measurement absence survives durable round trip | CompositeProvenance.band_out_of_range_pixels | Literal[0] or None, default None | Same example | serialized replay[band_out_of_range_pixels], [all_measurements] | safety-bound zero/absence |
| Durable measured-verification identity is explicit, not a successful default | CompositeProvenance.verification_schema / COMPOSITE_VERIFICATION_SCHEMA | Nullable exact Literal; emitted only after real decoded verification; automation requires exact identity plus all zeros | Same example | serialized replay[verification_schema], [legacy_zeros], [none]; pipeline identity assertion | protocol-bound decoded_composite_verification_v1; safety-bound absence/refusal |
| Automatic exact-summary binding retained while sharing integrity | CandidateCoordinator expected_result; no user setting | Immutable report equals expected full result summary before automation | Same example | persisted_technical_raw/persisted_visual_raw/provenance mismatch; summary-equality mutant | safety-bound equality; protocol-bound summary keys |

No ignored setting, hidden material operational default or unclassified literal. None
is absence of evidence, never a pass. Test rasters, paths, fixture limits, corrupt bytes,
field strings and synthetic counters are test-only. Root provenance schema remains
compatible; legacy records lack the new explicit identity and cannot auto-complete.
A human can accept intact legacy artifacts without fabricating that measured identity.

### Targeted mutants

Eight sequential changed-line mutants, tracked inputs only in `.tmp/d6a2/mutant-copy`.
Exact replacements, targets, commands and results: `mutants.json`; baseline and each
log are retained. Baseline **9 passed**. Each mutant: **1 intended assertion failure,
1 passing import-origin assertion**, exit 1, no setup/import error. Origin asserts
coordinator, primitive and pipeline below copy/src. Every command uses the canonical
interpreter, copied CWD, `-c <copy>/pyproject.toml`, `-p no:cacheprovider`,
`-o pythonpath=<copy>/src`, unique `.tmp/d6a2/pytest-mutant-<id>` basetemp, no `-n`,
only the target test and `test_d6a2_origin.py`. No candidate mutation.

| Mutant | Target and focused test | Result |
|---|---|---|
| persistence-pause | Exception NEEDS_REVIEW -> AWAITING_CANDIDATE_REVIEW; store failure[record] | killed |
| unreviewable-pause | Cardinality/reviewability -> True; persisted_record_not_reviewable | killed |
| review-accept-bypass | Omit reviewer integrity guard; unbound_source-missing | killed |
| source-artifact-unbound-replay | Attempt 1 source-binding mutant, moved shared helper; persisted_source_missing | killed |
| summary-equality-replay | Adapt Attempt 1 summary-binding mutant to changed optional expected_result comparison; persisted_technical_raw | killed |
| outside-default-zero | Nullable outside default -> zero; serialized outside omission | killed |
| identity-gate-bypass | Remove new durable identity guard (replaces Attempt 1 omitted-measurement predicate); serialized legacy zeros | killed |
| primitive-identity-omitted | Remove new explicit primitive identity; local composite pipeline assertion | killed |

Attempt 1 remaining mutants: **not_run**, unchanged targets. The old omitted-measurement
predicate no longer exists; its risk is tested by the new identity and nullable-default
mutants. The old primitive measured-count lines are unchanged in this attempt, so
its whole runner/count-omission mutant was not replayed. Reviewers' Opus store-failure
probe and Sol probe-source.py (including later route) are **not_run, superseded** by the
tracked regressions above. Their copied trees remain previous-review evidence.

### Single-pass self-review

| Dimension | Checked evidence and conclusion |
|---|---|
| Correctness / acceptance | Every PM finding and required rule mapped to tracked tests; terminal non-reviewable failures; shared integrity before both completion boundaries; human quality independent; explicit serialized measurement identity |
| Edge / failure / replay / resume | Both store failure sites, absent/duplicate/wrong ordinal records, each corrupt/missing artifact incl. reviewed mask/report, each omitted count and legacy identity, positive real replay, REJECT/resume, stale ETag behavior unchanged |
| Evidence binding | Actual stored bytes and immutable report SHA compared with provenance; full expected summary still required for automation; raw retained separately; no pixel-verification weakening, rebinding or editor claim |
| Security / authorization / secrets | Same-job artifact kinds and route authorization unchanged; fixed data-free refusal; only synthetic test artifacts; no real credential content or runs evidence accessed/modified |
| Configuration | Every delta audit row has failure/override coverage; mode/strategy/profile settings unchanged; nullable evidence absence is not a user operational default; constants classified |
| Lifecycle / concurrency / cleanup | Existing route cleanup before persistence, cancellation/backpressure/ETag machinery retained; no new resource or worker; every test/static/mutant process exited, no server started; owned scratch cleanup recorded below |
| Platform / dependencies / APIs | Canonical isolated environment asserted; Pydantic None/dump/validate behavior exercised directly; existing stdlib/store APIs only; win32/linux mypy pass; Linux execution not_run |
| Tests / mutation / scope | 288 tracked cases have passing evidence; 8 valid targeted kills; hash scopes pass; no new module/dev change; no full suite or parallel pytest |
| Docs / delivery | Corrected contradictory persistence wording, explicit identity and human integrity semantics; audit/task/status/plan/handoff and chained manifest; no commit/push; two fresh delta reviews pending |

### not_run and Handoff

**not_run:** superseded reviewer probes; unchanged Attempt 1 mutants and whole runner;
unchanged config/caller regression files; full suite; installs/network/GPU/providers/cloud;
Linux execution/CI; live quality/performance/served requalification; fresh independent
Sol/Opus delta review; commit/push. No approval or evidence rebinding is implied.

**Current status:** REVIEWING; implementer fixes and CPU/static evidence complete, local
candidate uncommitted. Independent acceptance remains pending.

**What was already done:** all three triaged findings fixed; both reviewers' probes
converted; audit/self-review complete; chained `.tmp/d6a2/candidate-manifest.json` and
short `.tmp/d6a2-final.md` prepared. A persistence failure uses the PM's direct terminal
fixed-code option, without extending native semantics.

**What the next agent must do:** verify the chain and hashes, review only these fixes and
changed-line regressions (fresh Sol and Opus), then PM handles integration and any separately
authorized requalification after D6/D7 hash-scope changes. Resolve the cleanup inventory.

**What must not be repeated:** capability audit/mixed-strategy decision; full suite here;
superseded probes; broad/unchanged mutant replays; passed checks for identical bytes;
provider/GPU calls, secret inspection, evidence rebinding or implementer Git publication.

**Lessons:** assertions for synthetic corruption must identify whether persistence created
a reviewable record before expecting a pause. Durable verification uses an explicit identity
and nullable absence, rather than model_fields_set after serialization. PM may record these
at acceptance; no repeated implementation failure required a new repository lesson entry.

### Cleanup outcome

One containment-checked PowerShell deletion request for the exact inventory in
`.tmp/d6a2/cleanup.json` was rejected before execution by automatic approval review:
`blocked by policy`. No deletion ran; no retry or alternative deletion mechanism.
Reclaimed **0 bytes**. **390,081,058 bytes (372.01 MiB)** remain in **205 owned paths**:
`.tmp/d6a2/mutant-copy`, win32/linux mypy caches, Ruff cache, redirected OS temp,
temporary helper scripts and test-owned `.tmp/tests/<id>` fixtures created after this
attempt started. Exact paths and individual sizes are in `cleanup.json`. Earlier
attempt/review scratch and evidence were excluded. All Python/check/mutant subprocesses
exited; no server or resident worker was started. Small reports, task brief and manifest
are retained for review. PM must clean the inventoried scratch through its authorized
process; do not bypass this rejection. The manifest does not certify release acceptance.

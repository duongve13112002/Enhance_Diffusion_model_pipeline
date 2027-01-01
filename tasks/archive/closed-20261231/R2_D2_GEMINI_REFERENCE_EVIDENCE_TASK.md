> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D2: Gemini reference-influence evidence before advertising references

## Task brief

- **Task name:** R2-D2 Gemini reference evidence.
- **Responsible role:** AI Engineer (code) and PM (live run).
- **Task difficulty and assigned model:** moderately hard. Tier 2, Codex GPT-6.1 Sol (`gpt-6.1-sol`) for the CPU implementation. The PM then runs the live calls, because only project Python run by the PM may load the real Gemini key (the Codex sandbox denies `.secrets`).
- **Reasoning effort and reason:** high. The change decides what an editor capability may advertise, which is evidence binding.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** close audit item D2 ([R2_CAPABILITY_AUDIT_REPORT.md](R2_CAPABILITY_AUDIT_REPORT.md)). `gemini_editor_capabilities_from_settings` (`gemini_editor.py`) advertises `reference_support=multiple` and `max_reference_images` from settings alone. N018 records that no earlier provider call used an extra reference. Byte forwarding proves transport, not influence. A route may advertise only the reference count bound by a current, hash-verified reference-influence report.
- **Current status:** D1 lifted the schema ceiling to 13 (commit `72b4a5f`, [R2_D1_D4_PM_TASK.md](R2_D1_D4_PM_TASK.md)); profiles stay at 4.
- **What was already done:** the Gemini live qualification and diagnostic machinery (`gemini_smoke.py`, including optional A/B cases and the concurrency-evidence binding pattern `gemini_concurrency_evidence_path/_sha256`). FLUX did a comparable private reference trial (`flux2_reference_smoke.py`, N018).
- **Scope and affected files:**
  - Code: `gemini_smoke.py` (or a new focused module), `gemini_editor.py`, `config.py` (route evidence fields), `correction_production.py` (evidence verification beside the concurrency report), tests, `docs/editors.md`, N018 and `configs/README.md`.
  - Capability rule: without a bound report, Gemini advertises `ReferenceSupport.NONE` and 0 references. With one, it advertises the exercised count, never more than the configured value.
  - Live matrix, at most **6 calls** in total, canonical-ledger-enforced, no automatic retry. Attempt 3 (current) replaces the Attempt 2 A/B design, whose joint change of all slots could not attribute any one slot:
    - One baseline call with four ordered, role-distinct, test-owned synthetic references whose colours derive from a per-run nonce (Attempt 4); each ordered slot controls a distinct quadrant.
    - Then one intervention call per slot that replaces only that slot's reference (its nonce-derived intervention colour) and holds the source, instruction and the other three references fixed.
    - That is 5 calls; keep 1 in reserve for a diagnostic, used only with a recorded reason. The first failed comparison ends the run.
  - Automatic metric: a deterministic, documented measure that the output follows the varied reference (for example a color or pattern statistic inside the edit region), plus the source/reference/output hashes. Label visual review as agent-reviewed.
- **Expected output:**
  - A report schema bound by SHA-256 and by model, runtime and request identity.
  - A CLI the PM can run, with `--max-calls` capped at 6 and an explicit cloud allowance flag.
  - Capability gating, profile fields, CPU tests and docs.
- **Acceptance criteria:**
  - CPU tests use test doubles labelled as such. They cover four cases:
    - no report gives no references;
    - a valid report gives the exercised count;
    - a tampered, stale or other-model report is refused;
    - a configured value below the exercised count wins.
  - The ledger refuses a seventh call.
  - Existing Gemini, C06 and correction suites pass with any intentionally changed expectations listed.
  - No live call runs inside the default test suite.
- **Constraints and security cautions:** the implementer makes no provider calls and never touches `.secrets`. Use synthetic test-owned images only, never private user images. All outputs stay under `runs/` or `.tmp/` inside the project. Do not commit, push, stash or merge.
- **What must not be repeated:** do not re-derive the 14-image limit (D1 settled it); do not call reference transport "influence".

### Configuration impact

- New route evidence fields beside the concurrency evidence (for example `gemini_reference_evidence_path` and `gemini_reference_evidence_sha256` on the Gemini route in `config.py`). They are validated, null in every profile until the PM binds a real report, and covered by override and failure tests.
- The live CLI's call cap (default and maximum 6) and its output directory: validated arguments or settings, project-local.
- `editor.gemini.max_reference_images` is unchanged (profiles keep 4).

Pre-edit inventory (the brief uses `AGENT_TASK_TEMPLATE.md`'s task, audit and handoff structure):

- `EditorServiceSelectionSettings`: paired `gemini_reference_evidence_path` / `gemini_reference_evidence_sha256`; only Gemini routes may bind them, reports resolve under `runs/`. `configs/r1-c06-three-route-evaluation.example.yaml` is the only checked-in route declaring Gemini concurrency evidence and declares both new fields null. Other profiles with Gemini editor settings but no Gemini route gain no route or operational default.
- `GeminiReferenceOptions` (focused module CLI): strict `max_calls` 5..6 (default 6; Attempt 3), explicit output under `runs/` and the validated canonical planner ledger under `runs/` or `.tmp/`, explicit `allow_cloud`, and validated palette-distance / minimum color-fraction / A/B margin thresholds. Defaults are documented CLI defaults, recorded in evidence and override/failure-tested. Optional diagnostics require a case and nonblank recorded reason, at most one (Attempt 3) and within the configured cap; explicit `diagnostic_only` permits later reserve calls against the same durable ledger and cannot qualify a route.
- `GeminiCallLedger`: separate opt-in `reference_evidence_limit` 1..6; the existing five-call image-edit role stays unchanged. `GeminiEditorAdapter` receives an explicit evaluation role and enforces one transport attempt for it.
- Model/provider/endpoint/device/dtype/RAM/VRAM/concurrency/output resolution/inference/timeout/lifecycle choices use existing `editor.gemini` configuration without alteration. Qualification requires the existing configured reference ceiling to permit the four-reference matrix and the existing `correction.cloud_budget.max_safe_transport_attempts` setting to be one. No GPU, acquisition, dependency or credential-storage change.

### Attempt 2 Configuration impact (before runtime edits)

The existing task follows `AGENT_TASK_TEMPLATE.md`; its brief and Configuration impact remain applicable. Additional affected values: canonical ledger path, planner/image-edit limits and SQLite busy timeout from `RequirementPlannerSettings` and `GeminiEditorSettings` in `config.py` (dev/C06 and all target route profiles); no alternate CLI ledger authority. Fixed D2 binding/witness filenames are safety-bound create-only accounting invariants under project `.tmp`, with explicit provisioning and no recovery/reset in ordinary execution. Report v2 carries ledger identity/path and mask transport (instruction-only fixture); per-slot fixture geometry/colours are artifact-bound. CLI tolerance and margin remain configurable within fixture-derived safety bounds, validated on production/loading. Existing route path/hash, call ceiling, output path, diagnostics, one-attempt requirement, provider/model/request identity, lifecycle and resource settings retain their audit rows. No GPU, model loading, dependency, endpoint or transport implementation change is planned. Tests will own isolated project roots and ledgers; canonical ledger and secret files remain untouched.

### Attempt 3 Configuration impact (before runtime edits)

Host and assignment: Claude Code, Claude Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-high`, tier 2 attempt 3 as assigned by the PM, difficulty moderately hard with evidence-binding risk, effort high because the change decides what an editor capability may advertise. Skills: `config-audit`, `handoff-report`. Inputs: the Attempt 2 re-reviews `.tmp/review/D2_A2_REVIEW_SOL61.md` and `.tmp/review/D2_A2_REVIEW_OPUS.md`, user decision 106 (six calls, no retry) and the PM's P2-2 decision below.

The Attempt 2 Configuration impact stays valid. Changed or added operational values and their sources of truth:

- `GeminiReferenceOptions` in `gemini_reference_smoke.py` (CLI): `max_calls` strictly 5..6 (default 6), at most one diagnostic (`--diagnostic CASE REASON`, case `baseline` or `slot-1` to `slot-4`), unchanged `--allow-cloud`, `--output`, `--color-distance`, `--minimum-fraction`, `--minimum-ab-margin` with the fixture-derived bounds also enforced when the loader reparses options. No new YAML key; route evidence fields and the canonical ledger path are unchanged.
- Report schema 3 / fixture `gemini-reference-slot-interventions-v3` / metric `rgb-palette-fraction-v3`: artifact-bound identity, `slot_comparisons` and `witness_sha256` fields. `exercised_reference_count` is 0 or 4.
- `GeminiEditorAdapter.preflight` (new public method) and the existing `pre_dispatch_validate` hook: no setting; local admission checks only.
- Accounting namespace `.tmp/gemini-reference-evidence-v2/` keeps its fixed safety-bound name. Provisioning now refuses a missing canonical ledger and creates the namespace atomically; the loader checks only portable facts (ledger path, instance ID, call count, witness digests) and the file identity applies only to the execution path.
- No GPU, model, dependency, endpoint, transport, resource, timeout or lifecycle setting changes. All profiles keep `max_reference_images: 4` and the one-attempt requirement for D2 runs.

### Attempt 4 Configuration impact (before runtime edits)

Host and assignment: Claude Code, Claude Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-high`, tier 2 attempt 4 (the last Sonnet attempt; the next tier is Opus) as assigned by the PM, difficulty moderately hard with evidence-binding risk, effort high because the change decides what an editor capability may advertise. Skills: `config-audit`, `handoff-report`. Inputs: the Attempt 3 reviews `.tmp/review/D2_A3_REVIEW_SOL61.md` (NOT READY: P1-A, P1-B, P2-C) and `.tmp/review/D2_A3_REVIEW_OPUS.md` (READY with P3-A to P3-D and a tolerance advisory), the PM adjudication that every source-touching item lands before the freeze, and user decision 106 (six calls, no retry).

The Attempt 2 and Attempt 3 Configuration impacts stay valid. Changed or added operational values and their sources of truth:

- Per-run nonce and palette: no setting. `_fresh_nonce()` draws 16 random bytes per run (a test seam, never a user choice), `derive_palette(nonce)` is a deterministic SHA-256 ordering of the eight vetted colours, and report schema 4 carries `nonce`, `palette_baseline` and `palette_intervention`, which the loader re-derives. Fixture `gemini-reference-slot-interventions-v4` and metric `rgb-palette-fraction-v4` are artifact-bound identities.
- Palette geometry: the eight RGB-cube corners at levels 25 and 230 and the gray source replace the fixed A/B swatches. `MAX_COLOR_DISTANCE` is now 0.2 and `MIN_AB_MARGIN` 0.2 (half the 0.4 minimum separation), both derived from the vetted set and enforced at the producer and the loader. CLI defaults (`--color-distance 0.08`, `--minimum-fraction 0.6`, `--minimum-ab-margin 0.4`) are unchanged and still override-tested.
- Per-call ledger facts: each reported call carries `logical_call_sha256`, `sequence_number`, `ledger_state` and `attempt_count`; the loader requires the exact ledger row; the witness file carries the same facts. No new configuration key.
- Ledger path wire form: reports and `binding.json` use a validated project-relative POSIX path; no setting.
- `GeminiEditorAdapter.preflight_client` (new public method) and a probe file in the accounting namespace: zero-cost local checks, no setting.
- No GPU, model, dependency, endpoint, transport, resource, timeout or lifecycle setting changes. Route evidence fields, the canonical ledger path and `max_reference_images: 4` are unchanged. The hardcoded 140-module `IMPLEMENTATION_FILES` closure is unchanged because no new project import was added (`os.urandom` is used instead of the stdlib `secrets` module to avoid confusion with `image_correction/secrets.py`).

### Attempt 5 Configuration impact

Host and assignment: Claude Code, Claude Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3 attempt 1 of 3 (D2 Attempt 5), narrow fix at high effort because the task is high risk (evidence binding and a paid-call budget). Skills: `config-audit`, `handoff-report` (`gpu-live-run` was preloaded by the host but no GPU or live work is in scope). Inputs: `.tmp/review/D2_A4_REVIEW_SOL61.md` (NOT READY on N1 to N3, all P3) and `.tmp/review/D2_A4_REVIEW_OPUS.md` (READY with P3-1 to P3-4).

The Attempt 2 to 4 Configuration impacts stay valid. Changed or added operational values:

- Lock owner-record read bound `_LOCK_RECORD_LIMIT` (256, read at most 257 bytes through a stream): safety-bound parser limit; no setting.
- Accounting probe cleanup: one bounded extra removal attempt of the run's own probe file and a precise retained-path refusal; no setting.
- Report schema 5 field `image_codecs` (Pillow, zlib, zlib-ng, JPEG codec and libjpeg-turbo identities): recorded provenance, protocol-bound field names, values observed at run time; no setting.
- CLI `--host-check` (configurable mode, refused with any other option) and its artifact-bound fixture constants `HOST_CHECK_REVISION`, `_HOST_CHECK_NONCE`, `_HOST_CHECK_CASE`, `_HOST_CHECK_NOISE` 48, `_HOST_CHECK_JPEG_QUALITY` 75 and `_HOST_CHECK_DISTANCE` 0.08 (the documented CLI default).
- No YAML key, profile, GPU, model, dependency, endpoint, transport, resource, timeout or lifecycle change. Route evidence fields, the canonical ledger path, the six-call ceiling and `max_reference_images: 4` are unchanged.

### Attempt 6 Configuration impact

Host and assignment: Claude Code, Claude Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3 attempt 2 of 3 (D2 Attempt 6), a narrow pre-freeze fix of four P3 findings from the two READY reviews of Attempt 5 (Opus P3-1 and P3-2, Sol 6.1 P3-A and P3-B). The effort stays high because the task is high risk (evidence binding and a paid-call budget). Skills: `config-audit`, `handoff-report`.

The Attempt 2 to 5 Configuration impacts stay valid. Changed operational behaviour:

- The report's `image_codecs` provenance is now built and validated once in the zero-cost preflight, after request admission and before the client preflight, the probe file, reservations and witnesses. It runs inside the invocation lock, which is released on refusal. That same object is reported. An invalid identity refuses with a precise message and no durable state. This is a safety-bound ordering with no setting. (Corrected in Attempt 7: the ledger had already been opened at that point, and opening it commits a generation token.)
- The loader's `_codec_drift_note` can no longer raise. If the local identity cannot be built, it appends a fixed "unavailable" note and keeps the precise refusal and its type. This is protocol-bound wording with no setting.
- Docstring, runbook and N018 wording only: the one-in-1680 figure applies to the whole ordered four-colour baseline (a single quadrant is one in eight), and an identical host-check fingerprint is a prerequisite sample that can detect decoder differences. It is not proof of codec equivalence.
- No YAML key, profile, schema field, CLI option, fixture constant, model, endpoint, resource, timeout or lifecycle change. The host-check comparable data and constants are unchanged.

### Attempt 7 Configuration impact

Host and assignment: Claude Code, Claude Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3 attempt 3 of 3 (D2 Attempt 7, final). This is a narrow pre-freeze fix of Sol 6.1 A6 N1 and Opus A6 P3-1 and P3-2, decided by the PM under user decision 108. The effort stays high because the task is high risk (evidence binding, a paid-call budget, durable accounting). Skills: `config-audit` and `handoff-report`; `gpu-live-run` was preloaded but no GPU or live work is in scope.

The Attempt 2 to 6 Configuration impacts stay valid. Changed operational behaviour, all with no setting:

- **Ordering (safety-bound).** Every zero-cost check now runs before `GeminiCallLedger` is opened: key load, request admission, codec identity, implementation and configuration hashes, client construction and the probe file. Restart and diagnostic-budget checks use the read-only `_binding` snapshot. After opening, a reference-count mismatch with that snapshot refuses before any reservation.
- **New ledger-free base class `GeminiEditorPreflight` in `gemini_editor.py` (protocol-bound code structure).** It holds the adapter's existing admission and client-construction methods verbatim; `GeminiEditorAdapter` inherits them. Behaviour and error order are unchanged.
- **Report provenance taken in the preflight (safety-bound).** `implementation_sha256` and `config_sha256` are computed once in the preflight and reused.
- **Post-spend failure record (protocol-bound field names).** Failures in the call loop, the report build or the report write leave a best-effort `failure.json` with `ledger_used_before`, `ledger_used`, `witnessed_dispatch_numbers`, `completed_case_ids` and a `reason` (`reference_execution_failed` or `report_construction_failed`).
- **Unchanged.** No YAML key, profile, schema field, CLI option, fixture constant, model, endpoint, resource, timeout, lifecycle, ledger semantics or ledger schema changed. The host-check inputs are unchanged.

## Attempt 7 completion report

Attempt 7 fixes exactly Sol A6 N1, Opus A6 P3-1 and Opus A6 P3-2. Every Attempt 1 to 6 fix is intact. The implementation hash changes, which is expected because no live call has been spent. No live reference influence or release acceptance is claimed.

### Change per finding

1. **Sol A6 N1: codec preflight followed a durable ledger write.**
   - In `src/image_correction/gemini_reference_smoke.py`, `_run_reference_qualification` no longer calls `_new_ledger()` up front. It reads `instance_id, used_before = _binding(resolved)`, which validates the binding and reads the ledger through `sqlite3` `mode=ro`. The restart and diagnostic-budget checks use those values.
   - The key load, request admission (`GeminiEditorPreflight.preflight` for every scheduled request), codec identity, implementation and configuration hashes, client preflight and probe file all run next.
   - Only then is `_open_ledger(resolved, instance_id)` called, followed by construction of `GeminiEditorAdapter`. If `ledger.used(REFERENCE_EVIDENCE)` differs from the snapshot, the run refuses with "reference ledger changed during preflight; no reservation, witness or dispatch occurred; return to the user".
   - In `src/image_correction/gemini_editor.py`, the five ledger-free methods (`_new_client`, `preflight_client`, `preflight`, `_admission_rejection`, `_validate_request`) moved byte-for-byte into the new base class `GeminiEditorPreflight`. Its constructor holds the settings type check, the loader and the client factory. `GeminiEditorAdapter(GeminiEditorPreflight)` keeps its constructor checks in the same order and calls `super().__init__` after `limit_for`. The patch script `.tmp/a7_patch_editor.py` asserts that the moved block matches exactly and contains no ledger, role or semaphore access.
   - Every refusal that says "no accounting state was written" is now true, including the ledger's metadata and commit tokens.
   - New tracked tests:
     - `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation|runtime]`: a read-only before/after snapshot of `gemini_call_ledger_meta`, `gemini_call_ledger_commit_tokens` and `gemini_call_reservations` must be equal. A sensitivity control shows that the real run does change it.
     - `test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[credential|request|codec|implementation|configuration|client|probe]`.
     - `test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation`.
     - `test_ledger_free_preflight_is_the_adapters_own_admission_and_client_check`.
   - Sol's repro `test_own_codec_failure_preserves_durable_ledger` now passes with `(2, 2, 0)` before and after.
2. **Opus A6 P3-1: report work ran after the spend, outside the failure handler.**
   - `implementation_sha256 = _implementation_hash()` and `config_sha256 = _config_hash(resolved)` are computed in the zero-cost preflight. Any failure refuses with "reference implementation or configuration hash preflight failed; no accounting state was written". The report reuses those values.
   - The report build, `ledger.used` and the report write sit in `try/except BaseException`. That handler, like the call-loop handler, awaits `_record_spent_failure(...)` and re-raises. `_record_spent_failure` reads the ledger and witness numbers defensively and writes `failure.json` under `suppress(Exception)`, so it never replaces the original error. There is no retry and no reopening.
   - New tracked tests:
     - `test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[call-loop|report-computation|report-write|report-and-record-write]` checks:
       - the exact `failure.json`;
       - the dispatch, witness and ledger-reservation counts (2 or 5);
       - that a failed record write keeps the original error;
       - that a restart is refused with "already contains attempted evidence".
     - `test_report_binds_the_implementation_hash_taken_in_preflight`: a test-only `Path.read_bytes` wrapper changes every bound source's bytes after the first dispatch. The report still carries the preflight hash, no bound source is read after the dispatch, and each hash function runs exactly once, before the first dispatch.
3. **Opus A6 P3-2: no tracked non-`ValueError` case.** `failing_version("runtime")` raises `RuntimeError` from `features.version`. It parametrizes the codec preflight test and `test_drift_note_failure_keeps_the_precise_refusal[validation|runtime × png-encoder|jpeg-decoder]`. The tests kill `opus6-codec-preflight-narrow-except`, `sol-a6-preflight-catches-valueerror-only` and `sol-a6-drift-catches-valueerror-only`.

Records:
- this section;
- the corrected Attempt 6 impact text and audit rows (codec ordering and refusal text);
- `docs/editors.md` (preflight paragraph), N018 and its index row;
- `implementation-notes.md`;
- a new `tasks/LESSONS_LEARNED.md` entry (opening a ledger can be a durable write; audit every statement in the post-spend window).

`tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md` are left to the PM.

### Commands and results

The environment is the same as in Attempts 5 and 6, and the import origin was asserted as the worktree `src`. All results are CPU unit, mock_contract or mutation evidence.

| Command | Result |
|---|---|
| Focused eleven files (the Attempt 5 command) with `--basetemp=.tmp/a5-tmp/pytest-focused-a7` | **522 passed, 1 skipped** (Windows directory symlinks), 233.11 s. Log: `.tmp/review/pytest-focused-a7.log` |
| `ruff format --check` and `ruff check` on the 12 manifest Python files | Formatted; all checks passed |
| `& $py -m mypy --platform win32 src` | Success: no issues found in 151 source files |
| `& $py .tmp/review/a7_mutants.py --parallel 4` | 65 run: **60 killed**, 2 equivalent survivors (v12, o7, unchanged), 3 invalid anchors, each re-expressed and killed. Log: `.tmp/review/a7-mutants.log` |
| Sol's probes, as Sol ran them: `pytest -p sol_a6_guard .tmp/review/test_sol_a6_codec.py` | **7 passed**, including the durable-ledger repro `(2, 2, 0)` → `(2, 2, 0)`; guard hits `[]`. Log: `.tmp/review/a7-sol-probes.log` |
| Opus's probes, from a fresh hash-verified copy of the current tests (`.tmp/review/a7_opus_probe_suite.py`, guard `a6_opus_guard`) | **2 passed, 1 failed as intended.** `test_probe_post_spend_report_work_leaves_no_failure_record` documented the A6 defect: it injects an `_implementation_hash` `OSError` and expects it after five calls. It is now refused in the preflight with zero spend ("reference implementation or configuration hash preflight failed"). Guard hits `[]`. Log: `.tmp/review/a7-opus-probes.log` |
| `& $py -m image_correction.gemini_reference_smoke --host-check` | Exit 0, 0 provider calls. `comparison_sha256` `eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798`, unchanged. The JSON is identical to Attempt 6; saved as `.tmp/review/a7-host-check-win32.json` |
| Scoped `git diff --check` over the 24 manifest paths; AGENTS/CLAUDE hash equality | See the final checks in the handoff |

### Mutant table (Attempt 7 run; all against tracked tests)

| Group | Mutants | Result |
|---|---|---|
| A4 reviewer (v1 to v12, Sol own) | 11 | 9 killed; v12 equivalent; **v8 anchor invalid** (it names `adapter.preflight`), re-expressed as `v8-preflight-first-request-only-a7` on `checks.preflight` and killed by `test_preflight_admits_every_scheduled_request_and_not_only_the_first` |
| Opus A4 own (o1 to o7) | 7 | 6 killed; o7 equivalent |
| Sol A4 lock (verbatim plus 4 re-expressions) | 5 | 4 killed; verbatim anchor invalid, as in A5 and A6 |
| A5 own | 9 | 8 killed; `a5-codec-identity-not-recorded` invalid, re-expressed (A6) and killed |
| Opus A5 own | 7 | 7 killed |
| A6 own, plus the re-expression | 5 | 5 killed |
| v8 re-expression | 1 | killed |
| **Opus A6 own** (after-client, after-output, narrow-except, drift-guard-silent, matrix-only) | 5 | **5 killed**. `narrow-except` is killed by `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[runtime]` |
| **Sol A6 own** (preflight `ValueError` only, drift `ValueError` only, cloned identity) | 3 | **3 killed**, by `[runtime]`, `test_drift_note_failure_keeps_the_precise_refusal[runtime-png-encoder]` and `[validation]` |
| **A7 ordering:** ledger opened before preflight (A6 order), before the codec check, before the probe; snapshot recheck dropped; snapshot reports zero | 5 | **5 killed**: `[validation]` twice, `[probe]`, `test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation`, `test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify` |
| **A7 post-spend:** report re-hashes the implementation, re-hashes the configuration, hash preflight error escapes, report failure not recorded, loop failure not recorded, record unguarded, record omits the ledger count | 7 | **7 killed**: `test_report_binds_the_implementation_hash_taken_in_preflight` twice, `[implementation]`, `[report-computation]`, `[call-loop]`, `[report-and-record-write]`, `[call-loop]` |

### not_run

- the full suite (prohibited here);
- Linux, CI, and the host check on the Linux H200 host;
- the A4 implementer's 81-mutant replay;
- any provider, cloud, GPU or model inference, and live reference influence;
- visual or human review, quality and performance;
- integration with `main`, stale-evidence requalification and Git delivery.

No provider call, internet, install, GPU work, canonical-ledger or canonical-root `.tmp` access, or credential access took place. All processes I started have exited.

### Attempt 7 Configuration audit

All named tests passed in the focused command above.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Every zero-cost check runs before the ledger is opened | `_run_reference_qualification`: `_binding` snapshot, then key, admission, codec, hashes, client, probe, then `_open_ledger` | Each refusal leaves ledger metadata, commit tokens and reservations byte-for-byte unchanged | Runbook (`docs/editors.md` preflight paragraph) | `test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[7 kinds]`; `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation, runtime]` (read-only snapshot plus sensitivity control) | safety-bound |
| Restart and diagnostic checks on the read-only snapshot; recheck after opening | `_binding` (`mode=ro`); `ledger.used(...) != used_before` refusal | A mismatch refuses before any reservation, witness or dispatch | Runbook | `test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation`; `test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify`; the existing restart tests | safety-bound |
| Ledger-free adapter preflight | `gemini_editor.GeminiEditorPreflight` (base of `GeminiEditorAdapter`) | The same function objects as the adapter; no ledger and no `edit` | n/a (code structure) | `test_ledger_free_preflight_is_the_adapters_own_admission_and_client_check`; `test_preflight_admits_every_scheduled_request_and_not_only_the_first`; the `test_gemini_editor.py` suite | protocol-bound |
| Implementation and configuration hashes taken once in the preflight | `implementation_sha256`, `config_sha256` locals reused by the report | A failure refuses with zero spend; the report binds the preflight values | Report | `test_report_binds_the_implementation_hash_taken_in_preflight` (bound bytes changed after the first dispatch); `test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[implementation, configuration]` | safety-bound |
| Post-spend failure record | `_record_spent_failure` in the call-loop and report handlers; `failure.json` fields `ledger_used_before`, `ledger_used`, `witnessed_dispatch_numbers`, `completed_case_ids`, `reason` | **Correction in Attempt 8 (Sol N2/N3):** this A7 guarantee was false for cancellation/BaseException and outer unlink failures. Ordinary paths alone were tested. Superseded by the Attempt 8 failure-path rows; no retry and restart refusal remain. | Runbook | `test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[call-loop, report-computation, report-write, report-and-record-write]` | protocol-bound |
| **Correction in Attempt 8 (Sol N1), former Q:206:** preflight refusal texts now say "no accounting rows or tokens were written"; SQL mode=ro can create WAL/SHM sidecars. The ledger-changed refusal remains unchanged. | `gemini_reference_smoke.py` | Raised `from None` (hash), plain (recheck) | n/a | the hash and recheck tests above | protocol-bound |
| Non-`ValueError` codec failures (test adequacy) | Existing `except Exception` in the codec preflight and the drift note | `RuntimeError` covered | n/a | `[runtime]` cases of the codec and drift-note tests | test-only |
| Corrected A6 rows (codec ordering "no durable state", refusal text) | Superseded by the first row above | n/a | n/a | n/a | defect (fixed) |

No new deployment model, endpoint, device/GPU, dtype, inference, resource, timeout or lifecycle default, YAML key, CLI option, ledger semantic or schema change was introduced. All new literals are refusal messages or `failure.json` field names and reasons (protocol-bound). No retained runtime literal is unclassified.

## Attempt 7 handoff

**Current status:** REVIEWING. The final tier-3 fix (Sol A6 N1, Opus A6 P3-1 and P3-2) is complete and refrozen. A fresh independent review and PM integration remain pending. The six-call allowance is unspent. If this attempt fails review, D2 goes to tier 4.

**What was already done:**
- every zero-cost check runs before the ledger is opened, with read-only restart checks and a recheck after opening;
- the new ledger-free `GeminiEditorPreflight` base class;
- the implementation and configuration hashes are taken in the preflight and reused;
- post-spend failure records for the call loop and the report;
- eight new or extended tracked tests (17 new cases);
- the focused suite (522 passed / 1 skip), Ruff and mypy;
- 65 mutants (60 killed, v12 and o7 equivalent, 3 invalid anchors re-expressed and killed), including every Opus and Sol A6 mutant;
- both reviewers' probe files;
- one host check, identical to Attempt 6;
- docs, N018 and its index, implementation notes and lessons.

The Attempt 6 manifest is preserved as `.tmp/review/candidate-manifest.attempt6.json`, and `.tmp/review/candidate-manifest.json` is refrozen for Attempt 7. Branch `codex/d2-gemini-refs-20261001`, base `0cd0099`. No commit, push, stash or merge took place.

**What the next agent must do:**
- **Reviewers:**
  - Verify the refrozen hashes and review the Attempt 7 delta: the ordering in `_run_reference_qualification`, the `GeminiEditorPreflight` extraction (a verbatim move), the preflight hashes, `_record_spent_failure` and the tests.
  - `gemini_editor.py` is now also in the delta. It is in the `gemini_smoke.py` scope, whose reports were already stale.
- **PM:**
  - Integrate with `main`, then run the full suite and CI.
  - Run `--host-check` on every qualifying or loading host, including Linux H200, and confirm an identical `comparison_sha256`.
  - Then provision and spend at most six calls, with no retry.
  - Record the ledger instance ID and update `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md`.

**What must not be repeated:**
- Do not treat opening `GeminiCallLedger` as read-only, or equate zero reservations with zero durable writes.
- Do not put any refusal claiming "no accounting state was written" after the ledger is opened.
- Do not compute report provenance after the spend.
- Do not leave a post-spend statement outside a failure-record handler.
- Do not count a reviewer probe as a tracked test.
- The Attempt 5 and 6 rules still apply.

## Attempt 6 completion report

Attempt 6 fixes exactly the four P3 findings from the READY reviews of Attempt 5 (Opus 5.5 and Sol 6.1). Every Attempt 1 to 5 fix is intact. The implementation hash changes, which is expected because no live call has been spent. No live reference influence or release acceptance is claimed.

### Change per finding

1. **Opus P3-1: codec identity built after the paid calls.**
   - `_run_reference_qualification` now builds `codecs = _image_codec_identity()` once, right after the all-request admission preflight and before `preflight_client`, the probe file, reservations and witnesses. The report uses `image_codecs=codecs`.
   - Any failure refuses with "reference image codec identity preflight failed; no accounting state was written" (`from None`).
   - `_codec_drift_note` wraps the local identity build in `try/except Exception` and appends " (this host's image codec identity is unavailable; compare --host-check output)", so it can never replace or retype the precise refusal it decorates.
   - New tests:
     - `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend`. A 65-character zlib version refuses with 0 dispatches, 0 clients, 0 reservations, 0 witnesses, no output and only `binding.json` in the namespace. A rerun then passes with 5 calls, builds the identity exactly once and reports that same object.
     - `test_drift_note_failure_keeps_the_precise_refusal[png-encoder|jpeg-decoder]`. With an invalid local identity, the refusal is exactly `GeminiReferenceError` "request identity changed" or "reference metric changed", plus the "unavailable" note.
2. **Opus P3-2: two audit claims without a killing test.**
   - `test_exclusive_create_probe_collision_never_removes_the_existing_file` pins `uuid.uuid4` and pre-creates a foreign `preflight-<uuid>.probe`. The run refuses as not writable, the foreign bytes are unchanged, and there are 0 dispatches, 0 reservations and 0 witnesses, with no lock and no output. It kills `opus5-probe-collision-cleaned`.
   - `test_missing_null_or_incomplete_codec_provenance_is_refused` refuses a missing, `null`, `{}`, incomplete or empty-Pillow `image_codecs`, and a `schema_version` of `5`, `"5 "` or `"05"`. The unchanged payload still loads. It kills `opus5-schema-codecs-optional`.
   - Both are named in the Attempt 5 audit rows for the probe and for schema 5.
3. **Sol P3-A: scope of "one in 1680".** The `derive_palette` docstring now says that the entire ordered four-colour baseline is a one-in-1680 guess (8P4), that a single quadrant's baseline colour alone is one in eight, and that every slot must pass. No other file used the figure.
4. **Sol P3-B: host-check wording.** The `_host_check_candidate` and `host_check` docstrings, `docs/editors.md` and N018 now say that the noisy JPEG can detect a decoder difference and that an identical fingerprint is a prerequisite sample, not proof of codec equivalence for every live candidate. The loader still refuses (fail closed). The N018 index row says the same.

Records: this report, N018 and its index row, `docs/editors.md`, `implementation-notes.md`, and a new `tasks/LESSONS_LEARNED.md` entry (build report provenance before spend; every audited defensive branch needs a tracked killing test). `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md` are left to the PM.

### Commands and results

The environment is the same as for Attempt 5:
- TMP under `.tmp/a5-tmp`; mypy and Ruff caches under `.tmp/mypy-a5` and `.tmp/ruff-a5`.
- The import origin was asserted as the worktree `src`.

All results are CPU unit, mock_contract or mutation evidence.

| Command | Result |
|---|---|
| Focused command of Attempt 5 (same eleven files) with `--basetemp=.tmp/a5-tmp/pytest-focused-a6` | **505 passed, 1 skipped** (Windows directory symlinks unavailable) in 222.58 s. Log: `.tmp/review/pytest-focused-a6.log` |
| `ruff format --check` and `ruff check --output-format concise` on the 12 manifest Python files | 12 files already formatted; all checks passed |
| `& $py -m mypy --platform win32 src` | Success: no issues found in 151 source files |
| `& $py .tmp/review/a6_mutants.py --parallel 4` | 44 run: **40 killed**, 2 equivalent survivors (v12, o7, unchanged), 2 invalid A5 anchors (re-expressed and killed). Log: `.tmp/review/a6-mutants.log` |
| `& $py -m image_correction.gemini_reference_smoke --host-check` | Exit 0, 0 provider calls. `comparison_sha256` `eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798`, unchanged. The JSON is identical to `.tmp/review/a5-host-check-win32.json`; saved as `.tmp/review/a6-host-check-win32.json` |
| Scoped `git diff --check` over the 24 manifest paths; AGENTS/CLAUDE hash equality | Clean (only the known CRLF working-copy notices); equal |

The comparison is unchanged because Attempt 6 touched no host-check input. The edits in that path are docstrings only, and the fixture constants, the swatch and source generators and the metric are byte-identical.

### Mutant table (Attempt 6 additions; the A5 rows above were rerun with the same results unless noted)

| Mutant | Lineage | Result | First failing test |
|---|---|---|---|
| a5-codec-identity-not-recorded | A5 own | Invalid (its `image_codecs=_image_codec_identity()` anchor became `image_codecs=codecs`) | re-expressed below |
| a6-codec-identity-not-recorded | the above, re-expressed | Killed | `test_report_records_image_codec_identity_as_provenance_not_a_gate` |
| sol-own-remove-lock-read-slice | Sol A4 N1 verbatim | Invalid (as in A5) | the four A5 re-expressions are still killed |
| **opus5-probe-collision-cleaned** | Opus A5 P3-2 | **Killed** | `test_exclusive_create_probe_collision_never_removes_the_existing_file` |
| opus5-codec-drift-accepts-metric-change | Opus A5 own | Killed | `test_codec_drift_refusal_names_a_differing_image_codec_identity[True-jpeg-decoder]` |
| **opus5-schema-codecs-optional** | Opus A5 P3-2 | **Killed** | `test_missing_null_or_incomplete_codec_provenance_is_refused` |
| opus5-lock-oversize-deletes-lock | Opus A5 own | Killed | `test_oversized_lock_record_is_read_bounded_and_never_a_live_owner` |
| opus5-probe-retry-removes-binding | Opus A5 own | Killed | `test_unwritable_accounting_directory_is_refused_before_any_state` |
| opus5-host-check-prefix-only | Opus A5 own | Killed | `test_host_check_refuses_any_other_option[extra0]` |
| opus5-drift-note-compares-pillow-only | Opus A5 own | Killed | `test_codec_drift_refusal_names_a_differing_image_codec_identity[True-png-encoder]` |
| a6-codec-identity-built-after-spend | Opus A5 P3-1 (A5 ordering restored) | Killed | `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend` |
| a6-report-rebuilds-codec-identity | Opus A5 P3-1 (not the same object) | Killed | same |
| a6-codec-preflight-error-escapes-untyped | Opus A5 P3-1 | Killed | same |
| a6-drift-note-unguarded | Opus A5 P3-1 | Killed | `test_drift_note_failure_keeps_the_precise_refusal[png-encoder]` |

Opus's seven mutants ran against this worktree's tracked tests, not against the reviewer suite copy. That is why both P3-2 mutants now die without a probe file.

### not_run

- the full suite (prohibited here);
- Linux, CI, and the host check on the Linux H200 host;
- Opus's reviewer probe file and suite copy (superseded by the tracked tests above);
- the implementer's 81-mutant A4 replay;
- any provider, cloud, GPU or model inference, and live reference influence;
- visual or human review, quality and performance;
- integration with `main`, stale-evidence requalification and Git delivery.

No provider call, internet, install, GPU work, canonical-ledger or canonical-root `.tmp` access, or credential access took place. All processes I started have exited. Pytest processes from other sessions (`.tmp/pm-full-d5`, `.tmp/bt-a4-rb`) were left alone.

### Attempt 6 Configuration audit

All named tests passed in the focused command above.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Codec identity built in the zero-cost preflight and reported as the same object | `_run_reference_qualification`, after request admission and before the client preflight, probe, reservations and witnesses | Any failure refuses with a precise message and no durable state; the report reuses the validated object | Runbook (`docs/editors.md`, ordering unchanged for the PM) | `test_invalid_codec_identity_is_refused_in_preflight_without_any_spend` (non-default 65-character zlib version; zero spend; identity built once and reported as the same object) | safety-bound. **Corrected in Attempt 7 (Sol A6 N1, Opus A6 P3-2):** "no durable state" was false, because `_new_ledger()` had already committed a generation token; and only a `ValueError` trigger was tested. Superseded by the Attempt 7 ordering rows. |
| Codec preflight refusal text | "reference image codec identity preflight failed; no accounting state was written" | Raised `from None` | n/a | same test (matches "codec identity preflight") | protocol-bound. **Corrected in Attempt 7:** the claim became true only once the ledger opening moved after all preflights. |
| Drift-note guard | `_codec_drift_note` catches a local identity failure | The precise refusal keeps its message and `GeminiReferenceError` type and gains a fixed "unavailable" note | Runbook | `test_drift_note_failure_keeps_the_precise_refusal[png-encoder, jpeg-decoder]` | protocol-bound |
| Probe collision never removed (A5 clause, newly enforced) | `FileExistsError` branch of the probe step | The foreign file is untouched; zero spend | Runbook | `test_exclusive_create_probe_collision_never_removes_the_existing_file` | safety-bound |
| Complete `image_codecs` required (A5 clause, newly enforced) | Strict `GeminiReferenceReport.image_codecs`, `schema_version: Literal["5"]` | Missing, null, empty, incomplete or empty-Pillow refused; non-string or padded version refused | Report | `test_missing_null_or_incomplete_codec_provenance_is_refused` | protocol-bound |
| Wording: one in 1680 and the host-check sample | Docstrings, `docs/editors.md`, N018 | n/a (documentation) | Runbook | n/a | n/a (no runtime value) |

No new deployment model, endpoint, device/GPU, dtype, inference, resource, timeout, lifecycle default, YAML key or CLI option was introduced. The "unavailable" note and the refusal message are protocol-bound. No retained runtime literal is unclassified.

## Attempt 6 handoff

**Current status:** REVIEWING. The author fix of Opus P3-1 and P3-2 and Sol P3-A and P3-B is complete and the candidate is refrozen. Fresh independent review and PM integration remain pending. The six-call allowance is unspent.

**What was already done:**
- the codec identity is built and validated in the zero-cost preflight and reported as the same object;
- the drift-note guard;
- four new tracked tests (five cases);
- the scoped wording for one in 1680 and the host check, in the docstrings, runbook, N018 and its index;
- the focused suite (505 passed / 1 skip), Ruff and mypy;
- 44 mutants, of which 40 were killed. All seven Opus A5 mutants and five new A6 mutants were killed. v12 and o7 are equivalent, and two invalid A5 anchors were re-expressed and killed;
- one host check, byte-identical to Attempt 5;
- implementation notes and lessons.

The Attempt 5 manifest is preserved as `.tmp/review/candidate-manifest.attempt5.json`, and `.tmp/review/candidate-manifest.json` is refrozen for Attempt 6. Branch `codex/d2-gemini-refs-20261001`, base `0cd0099`. No commit, push, stash or merge took place.

**What the next agent must do:**
- **Reviewers:** verify the refrozen hashes and review only the Attempt 6 delta (preflight ordering, the drift-note guard, the four tests and the wording).
- **PM:**
  - Integrate with `main`, then run the full suite and CI.
  - Run `--host-check` on every host that will qualify or load the evidence, including the Linux H200 host, and confirm an identical `comparison_sha256` before provisioning and before any live call.
  - Follow the runbook for at most six calls.
  - Record the ledger instance ID and update `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md`.

**What must not be repeated:**
- Do not build report fields after the paid calls.
- Do not let a refusal decorator raise.
- Do not write an audit clause without a tracked test that kills its mutant; a reviewer's probe file does not count.
- Do not present a sampled fingerprint as proof of codec equivalence, or a whole-baseline probability as a per-slot one.
- The Attempt 5 rules still apply: no fixture-aware defeat claim, no equivalence claim without an admission analysis, no slicing after a full read, no automatic deletion of locks, witnesses, the binding or ledger state, no budget reset, re-provisioning or automatic retry, no spend before the cross-host check, no rebinding of schema 2 to 4 reports, and no full suite, credential access or Git publication in this worktree.

## Attempt 5 completion report

Attempt 5 fixes only the P3 findings of the two Attempt 4 reviews. It is ready for fresh independent review. Every Attempt 1 to 4 fix is intact. The implementation hash changes, which is expected because no live call has been spent. No live reference influence or release acceptance is claimed.

### Change per finding

1. **Lock read bound (Sol N1 = Opus P3-2).**
   - `_held_lock_message` now opens the record and reads at most `_LOCK_RECORD_LIMIT + 1` (257) bytes.
   - A longer record is refused as "owner record is unreadable: it is oversized (more than 256 bytes), so it never names a live owner". Nothing is ever deleted.
   - New test `test_oversized_lock_record_is_read_bounded_and_never_a_live_owner` writes this live process's pid record at 256, 257, 4,108 and 1,000,013 bytes. It spies on every stream read and forbids `Path.read_bytes`, then asserts that at most 257 bytes are read, gives the diagnosis for each size (a live owner only at 256), and checks the full `_invocation_lock` refusal and that the lock still exists.
   - Sol's verbatim mutant anchor (the A4 `read_bytes()[:256]` line) no longer exists, so that script reports INVALID. Four re-expressions of the same defect are killed: the A4 slice-after-full-read restored, Sol's unsliced full read, an unbounded `stream.read()` and a dropped size check.
2. **Probe cleanup (Sol N2 = Opus P3-3).**
   - When creation succeeds and removal fails, the harness makes one bounded extra removal attempt of that exact uuid-named probe file.
   - If that also fails, the refusal names `.tmp/gemini-reference-evidence-v2/preflight-<uuid>.probe` and states that no reservation, witness or dispatch occurred.
   - An exclusive-create collision never removes the existing file. Locks, witnesses, the binding and the ledger are never removed.
   - New test `test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend[1|always]`. In both cases: zero dispatches, reservations and witnesses, no output, binding kept, no lock. With one failure the probe is removed. With persistent failure, the same file sees exactly two removal attempts and its path is named. A rerun then passes, and the retained probe is untouched.
   - Audit row 188 is corrected.
3. **Preflight coverage (Sol N3).** The v8 equivalence claim is withdrawn and row 111 is corrected.
   - New test `test_preflight_admits_every_scheduled_request_and_not_only_the_first` uses the reviewer's settings: `max_image_bytes=1000`, and a budget equal to the baseline's encoded total. That total is 3812 on this host and is derived from the encoded matrix, so the premise holds under another encoder build.
   - The test checks through the adapter's own `preflight` that the baseline is admitted and a later request is refused with `gemini_input_budget_exceeded`.
   - It requires 0 dispatches, 0 ledger rows, 0 reservations, no output and only `binding.json` in the namespace.
   - It kills v8.
4. **Wording (Opus P3-1).**
   - The module docstring, the `derive_palette` docstring, N018 line 5, `docs/editors.md` and the test docstring now state the real guarantee: per-slot dependence on the uploaded reference content under a fixture-blind provider.
   - They also state that a fixture-aware byte table over the eight public swatch encodings is equivalent to decoding, passes, and is not defeated.
5. **Cross-host encoder determinism (Opus P3-4).**
   - Report schema 5 adds `image_codecs`, recorded as provenance: Pillow version plus the zlib, zlib-ng, JPEG codec and libjpeg-turbo versions that Pillow exposes. Schema 4 reports are refused.
   - The loader does not gate on version strings, because byte-equal regeneration and exact metrics are the real requirement. When a request-identity (PNG regeneration) or metric (JPEG decoding) check fails, the refusal names any differing identity and points to `--host-check`.
   - New CPU-only CLI mode: `python -m image_correction.gemini_reference_smoke --host-check`. It refuses any other option, needs no configuration or credential, writes nothing and makes no provider call.
   - It prints the source and eight swatch PNG digests and one fixed noisy JPEG. For that JPEG it prints the digest, the decoded-RGB digest, and the `slot-1` fractions at distance 0.08 with a fixed nonce. It also prints the codec identities and `comparison_sha256`.
   - `docs/editors.md` makes an identical `comparison_sha256` on every host a prerequisite before provisioning and the live calls.
   - New tests:
     - `test_report_records_image_codec_identity_as_provenance_not_a_gate`;
     - `test_codec_drift_refusal_names_a_differing_image_codec_identity` (4 cases);
     - `test_host_check_prints_a_zero_cost_cross_host_fingerprint`;
     - `test_host_check_refuses_any_other_option` (4 cases);
     - `test_cli_without_host_check_still_requires_a_config`;
     - the `schema_version-4` case of `test_other_model_stale_and_inconsistent_reports_are_refused`.

Records: N018 and its index row, `docs/editors.md`, `implementation-notes.md`, a new `tasks/LESSONS_LEARNED.md` entry (audit rows must describe enforced behaviour; equivalence claims need an admission analysis), this report, and the corrected A4 rows 111, 188 and 189. `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md` are left to the PM.

### Commands and results

Environment: PowerShell from the worktree.
- The canonical `.venv` interpreter, with `PYTHONPATH` set to the worktree `src`.
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `HF_HUB_OFFLINE=1`.
- TMP, TEMP and TMPDIR under `.tmp/a5-tmp`; `MYPY_CACHE_DIR` under `.tmp/mypy-a5`; `RUFF_CACHE_DIR` under `.tmp/ruff-a5`.
- The `image_correction` import origin was asserted as the worktree `src`. Mutant children assert their copied origin through a pytest plugin.

Versions: Python 3.12.10, Pillow 12.3.0, google-genai 2.23.0.

All results below are CPU unit, mock_contract or mutation evidence.

| Command | Result |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_smoke.py tests/unit/test_gemini_call_ledger.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_gemini_correction_route.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_qwen21_qualification.py tests/unit/test_editor_route_profiles.py tests/unit/test_correction_production.py tests/unit/test_noncomposable_profiles.py --basetemp=.tmp/a5-tmp/pytest-focused-1 -q --tb=short` | **500 passed, 1 skipped** (Windows directory symlinks unavailable) in 285.69 s. Log: `.tmp/review/pytest-focused-a5-dev.log` |
| `& $py -m ruff format` / `ruff check --output-format concise` on the changed Python files | Both files formatted; all checks passed. The final all-manifest check is in the last row |
| `& $py -m mypy --platform win32 src` | Success: no issues found in 151 source files |
| `& $py .tmp/review/a5_mutants.py --parallel 4` | 32 run: **29 killed**, 2 equivalent survivors (v12, o7), 1 invalid (Sol's verbatim lock anchor). Table below; log `.tmp/review/a5-mutants.log` |
| `& $py .tmp/review/a5_sol61_new_checks_replay.py` (Sol A4 checks, fresh namespace) | Oversized 4,110-byte lock: `read_bytes` is no longer used, the message is "unreadable ... oversized", `classified_unreadable: true`. Persistent probe-unlink failure: the error names the retained probe; 0 dispatches, 0 reference rows. Wire, palette and JPEG checks unchanged |
| `& $py .tmp/review/a5_sol61_admission_probe_replay.py` (Sol admission probe, fresh namespace) | Control: preflight refused, 0 dispatches / 0 rows. v8 source copy: 1 dispatch / 1 row. The tracked test now kills this |
| `& $py -m image_correction.gemini_reference_smoke --host-check` | Exit 0; output below; saved as `.tmp/review/a5-host-check-win32.json` |

### Mutant table

Copied-source mutants under `.tmp/review/a5-mutants/<id>`, run with `-x`. The reviewer groups use the reviewers' original test selections.

| Mutant | Lineage | Result | First failing test |
|---|---|---|---|
| v1-validator-drops-comparison-check | Opus RR | Killed | `test_per_slot_comparisons_witnesses_and_attribution_are_bound[comparison-flag]` |
| v1b-n5-plus-v1 | Opus RR | Killed | same |
| v2-loader-drops-ledger-path | Opus RR | Killed | `test_report_naming_another_ledger_path_is_refused_with_the_same_instance_and_rows` |
| v3-loader-drops-witness-digest | Opus RR | Killed | `test_portable_check_needs_the_instance_and_count_but_not_the_namespace` |
| v4-witness-number-off-by-one | Opus RR | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| v6-attribution-ignores-source-instruction | Opus RR | Killed | `test_attribution_needs_the_same_source_instruction_and_exactly_the_own_reference` |
| **v8-preflight-first-request-only** | Opus RR / Sol N3 | **Killed (new)** | `test_preflight_admits_every_scheduled_request_and_not_only_the_first` |
| v10-binding-ignores-instance | Opus RR | Killed | `test_binding_refuses_each_tampered_field[ledger_instance_id-...]` |
| v12-restart-ignores-witnesses | Opus RR | Survived, equivalent | `_binding`'s witness guard fires first; accepted by both A4 reviewers |
| sol-premature-provision-namespace | Sol own | Killed | `test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance` |
| sol-release-lock-before-work | Sol own | Killed | `test_concurrent_invocation_is_refused_without_an_extra_dispatch` |
| o1 to o6 | Opus A4 own | Killed (6/6) | palette, ledger-row and client-preflight tests, as in the Opus review |
| o7-witness-accepts-unclaimed-reservation | Opus A4 own | Survived, equivalent | The hook runs only after the transport claim (Opus) |
| sol-own-remove-lock-read-slice | Sol N1, verbatim | Invalid | Its A4 anchor line no longer exists; re-expressed below |
| **a5-lock-restore-a4-slice-after-full-read** | Sol N1 / Opus P3-2 | **Killed** | `test_oversized_lock_record_is_read_bounded_and_never_a_live_owner` |
| **a5-lock-full-read-without-slice** | Sol N1 mutant form | **Killed** | same |
| a5-lock-unbounded-stream-read | Sol N1 | Killed | same |
| a5-lock-oversize-check-dropped | Sol N1 | Killed | same |
| a5-probe-cleanup-skipped | Sol N2 / Opus P3-3 | Killed | `test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend[1]` |
| a5-probe-retained-path-not-named | Sol N2 / Opus P3-3 | Killed | `...[always]` |
| a5-schema-accepts-4 | schema bump | Killed | `test_other_model_stale_and_inconsistent_reports_are_refused[schema_version-4]` |
| a5-codec-identity-not-recorded | Opus P3-4 | Killed | `test_report_records_image_codec_identity_as_provenance_not_a_gate` |
| a5-codec-drift-never-named | Opus P3-4 | Killed | `test_codec_drift_refusal_names_a_differing_image_codec_identity[True-png-encoder]` |
| a5-codec-identity-is-a-gate | Opus P3-4 (over-strict) | Killed | `test_report_records_image_codec_identity_as_provenance_not_a_gate` |
| a5-host-check-drops-a-swatch | Opus P3-4 | Killed | `test_host_check_prints_a_zero_cost_cross_host_fingerprint` |
| a5-host-check-without-noise | Opus P3-4 | Killed | same (the fractions must lie strictly between 0 and 1) |
| a5-host-check-accepts-other-options | Opus P3-4 | Killed | `test_host_check_refuses_any_other_option[extra0]` |

The implementer's 81-mutant `a4_mutants.py` was not rerun (`not_run`). The focused suite covers the behaviour it protected, and its probe anchors (`p3a-probe-*`) moved. The A4 Opus small-checks script was not rerun; its 1,000,013-byte case is now part of the tracked lock test.

### Host-check output (Windows development host, CPU only, no provider call)

```text
comparison_sha256: eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798
image_codecs: pillow 12.3.0, zlib 1.3.1.zlib-ng, zlib_ng 2.3.3, jpeg 8.0, libjpeg_turbo 3.1.4.1; platform win32
source_png_sha256: dfba931f1dbfafcbd25f62818e3732dd3c8bb93e585608b027ea76fd08bf9bc0
swatch_png_sha256:
  25,25,25    12ff260ab1158972dc563404e0f38476df838c84cf56d054fa8341fa34b215fc
  25,25,230   9ddb422271d1f4f68a2909eb7bd0db0f883cc655b1094807af65bff15cb912ab
  25,230,25   365284c7d94deaa49b2a78c24604192d3c859c144815c17b135c5081e76d7b5c
  25,230,230  c6bfc9878dcd109b9667e78fd74e803e75421fea1ce3b02259a726f6c8de5247
  230,25,25   c5d4979c09738c384688ce4cdbda0d335ab4ec43bd4175d49ca287011e4b9a6b
  230,25,230  58a4b40aa81e8236716ac2a3cf2d5cffebbe0f97645a48cb7218a530033d7a6c
  230,230,25  f3b39187af9c939e0a4c87465ef1917f2e3ef9fe87da1aeaa5a2fe0fb9d34226
  230,230,230 80523c6a4b520e7dd2ef6d867c085f49c9437081ff023edfc99aa7d6786196f2
jpeg_probe (nonce 0*32, case slot-1, distance 0.08):
  jpeg_sha256 002c3bbeb8040b5a490090c7260eb36636347777e2e51ac0338e743e44a04730
  decoded_rgb_sha256 f0feaeef91de33f9ec84485aa0dd862b4768209d859514d351f99ee0c1426146
  expected_fractions [0.73503120256367, 0.7411030527913645, 0.7151290268173385, 0.7397537527407657]
  counterfactual_fractions [0.0, 0.0, 0.0, 0.0]
```

The first two swatch digests match the prefixes recorded independently by the Opus A4 small checks. Two runs gave the same `comparison_sha256`.

### not_run

- the full suite (prohibited here; ignored artifacts are absent);
- Linux, CI, and the host check on the Linux H200 host;
- the implementer's 81-mutant replay;
- any provider, cloud, GPU or model inference, and live reference influence;
- visual or human review, quality and performance;
- integration with `main`, stale-evidence requalification and Git delivery.

No provider call, internet, install, GPU work, canonical-ledger or canonical-root `.tmp` access, or credential access took place. All processes I started have exited. Python processes running `.tmp/a3-opus-a2/run_mutants.py`, which another session started at 16:54, were left alone.

### Attempt 5 Configuration audit

All named tests passed in the focused command above.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Lock owner-record read bound | `_LOCK_RECORD_LIMIT` (256); `_held_lock_message` reads at most 257 bytes from a stream | A longer record is refused as unreadable/oversized and never names a live owner; no automatic removal | Runbook (`docs/editors.md`) | `test_oversized_lock_record_is_read_bounded_and_never_a_live_owner` (256/257/4,108/1,000,013 bytes; read spy); `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned` | safety-bound |
| Accounting probe cleanup and retained-path refusal | `preflight-<uuid>.probe` under the fixed namespace; one bounded extra removal attempt | Write failure, removal failure or retained file all refuse with zero reservations, witnesses and dispatches; a retained file is named by project-relative path; an exclusive-create collision is never removed; locks, witnesses, binding and ledger are never removed | Runbook | `test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend[1, always]`; `test_unwritable_accounting_directory_is_refused_before_any_state`; the collision claim is enforced since Attempt 6 by `test_exclusive_create_probe_collision_never_removes_the_existing_file` (kills `opus5-probe-collision-cleaned`) | safety-bound |
| All-request admission preflight (behaviour unchanged; coverage added) | Existing `editor.gemini.max_image_bytes` / `max_total_image_bytes` through `GeminiEditorAdapter.preflight` | Every scheduled request is admitted before durable state | Existing profiles; non-default 1000 / derived 3812 in the test | `test_preflight_admits_every_scheduled_request_and_not_only_the_first`; `test_refused_request_preflight_leaves_the_allowance_usable` | configurable |
| Report schema 5 and `image_codecs` | Strict `GeminiReferenceReport`, `ImageCodecIdentity` | `Literal["5"]`; extra or missing fields refused; values recorded at run time; provenance, not a gate | Runbook/report | `test_report_records_image_codec_identity_as_provenance_not_a_gate`; `test_other_model_stale_and_inconsistent_reports_are_refused[schema_version-4]`; the missing-field claim is enforced since Attempt 6 by `test_missing_null_or_incomplete_codec_provenance_is_refused` (kills `opus5-schema-codecs-optional`) | protocol-bound |
| Codec-drift refusal note | `_codec_drift_note` on the request-identity and metric refusals | Names both identities only when they differ | Runbook | `test_codec_drift_refusal_names_a_differing_image_codec_identity` (png-encoder / jpeg-decoder × same / differing identity) | protocol-bound |
| Host-check mode | CLI `--host-check` | Refused with any other option; no configuration, credential, file write or provider call; `--config` still required otherwise | Runbook prerequisite command | `test_host_check_prints_a_zero_cost_cross_host_fingerprint`; `test_host_check_refuses_any_other_option`; `test_cli_without_host_check_still_requires_a_config` | configurable |
| Host-check fixture | `HOST_CHECK_REVISION`, `_HOST_CHECK_NONCE` (32 zeros), `_HOST_CHECK_CASE` slot-1, `_HOST_CHECK_NOISE` 48, `_HOST_CHECK_JPEG_QUALITY` 75, `_HOST_CHECK_DISTANCE` 0.08 (the documented CLI default) | Deterministic; fractions must lie strictly in (0, 1) so the probe is sensitive | Runbook | `test_host_check_prints_a_zero_cost_cross_host_fingerprint` (kills the zero-noise and dropped-swatch mutants) | artifact-bound |
| Corrected A4 row 188 (probe "never remains") | Superseded by the probe row above | n/a | n/a | n/a | defect (fixed) |
| Corrected A4 row 189 (lock "first 256 bytes") | Superseded by the lock row above | n/a | n/a | n/a | defect (fixed) |
| Corrected A4 row 111 (v8 "equivalent") | Claim withdrawn; v8 now killed | n/a | n/a | the admission row's test | defect (fixed) |

No new deployment model, endpoint, device/GPU, dtype, inference, resource, timeout or lifecycle default and no new YAML key was introduced. The refusal messages and the JSON field names are protocol-bound, and `version()` returning `None` for an unknown Pillow feature name is protocol-bound behaviour. No retained runtime literal is unclassified.

## Attempt 5 handoff

**Current status:** REVIEWING. Author repair of Sol N1 to N3 and Opus P3-1 to P3-4 is complete. Fresh independent review (Sol 6.1 cross-family plus a fresh Opus 5.5 for high risk) and PM integration remain pending. The six-call allowance is unspent.

**What was already done:**
- the bounded lock read, probe cleanup and retained-path refusal;
- the later-request-only admission regression that kills v8;
- the corrected guarantee wording;
- report schema 5 with recorded `image_codecs` and drift-naming refusals;
- the zero-cost `--host-check`, run once on Windows;
- the focused suite (500 passed / 1 skip), Ruff and mypy;
- 32 mutants, of which 29 were killed (v12 and o7 equivalent, the Sol verbatim anchor invalid but re-expressed and killed);
- replays of Sol's A4 checks and admission probe;
- updated docs, N018 and its index, implementation notes and lessons.

The Attempt 4 manifest is preserved as `.tmp/review/candidate-manifest.attempt4.json`, and the candidate is refrozen in `.tmp/review/candidate-manifest.json`. Branch `codex/d2-gemini-refs-20261001`, base `0cd0099`. No commit, push, stash or merge took place.

**What the next agent must do:**
- **Reviewers:** verify the refrozen hashes, then review the five fixes and the new schema/host-check surface.
- **PM, before the live run:**
  - Integrate with `main`, then run the full suite and CI.
  - Run `--host-check` on every host that will qualify or load the evidence, including the Linux H200 host, and confirm an identical `comparison_sha256` before provisioning and before any live call.
  - Then follow the runbook for provisioning and at most six calls.
  - Record the ledger instance ID and update `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md`.

**What must not be repeated:**
- Do not claim that the evidence defeats a fixture-aware byte table or a provider that holds the nonce.
- Do not call a mutant equivalent without an admission analysis.
- Do not write an audit row that no test enforces.
- Do not bound reads by slicing after a full read.
- Do not auto-delete locks, witnesses, the binding or ledger state.
- Do not reset or re-provision the budget, and do not retry automatically.
- Do not spend calls before the cross-host check.
- Do not rebind schema 2, 3 or 4 reports.
- Do not run the full suite in this worktree, inspect credentials or publish to Git.

## Attempt 4 completion report

Attempt 4 is implemented and ready for fresh independent review. The requested focused CPU checks pass; no live reference-influence or release acceptance is claimed. All source-touching items from the Attempt 3 reviews landed before the freeze, so the manifest was refrozen once.

Changes per finding:

- **Sol P1-A, qualification was not content-blind.** The fixed A/B colours were guessable from the fixture. Each run now draws a fresh nonce; a SHA-256 ordering of eight vetted colours (the RGB-cube corners at levels 25 and 230, at least 205 RGB units apart and about 102 per channel from the gray source) assigns every quadrant a baseline colour and a different intervention colour. The report binds the nonce and both palettes, and the loader re-derives them, regenerates the requests and recomputes the metric with them. The old red/orange pair was only 80 units apart; the tolerance cap rises from about 0.0906 to 0.2 (Opus advisory). New tests: the palette is a pure nonce function over the vetted set with no stable colour per slot, the minimum separation, boundary tests for the tolerance cap and margin floor, every vetted colour matching only its own slot at the largest tolerance, content-blind ordinal, length and hash proxies (a simulation over 40 nonces and the full harness) that cannot qualify, and equal-pixel/different-encoding controls (a pixel decoder follows re-encoded references, a byte-keyed oracle loses its table). The threat model is stated in N018 and `docs/editors.md`: a stateless provider with no knowledge of the fixture, two-state evidence per slot, independent calls (`store=False`), and a provider that holds the nonce is outside the model (probe P1b documents this).
- **Sol P1-B and Opus P3-B, a forged ledger instance passed.** The witness and the report now bind per-call facts: the nonce-bearing logical-call digest (the ledger's own digest of the request ID), the 1-based sequence, the ledger state and the attempt count. The loader requires, for every reported call, the exact reservation row in the existing ledger (no inode or OS file identity, so project copies and identical restores stay valid), on top of the instance ID and a minimum count. The witness is written only after the harness has seen that exact row in the `dispatch_started` state. Witness files, when present, add only rollback detection and a digest check and carry no provenance; the wording is corrected in `docs/editors.md`, N018 and `implementation-notes.md`, and the test comment is corrected. New tests cover forged rows (foreign IDs, swapped IDs, wrong state, wrong attempt count) with and without the witness namespace, unchanged-report transplants onto a forged same-instance ledger with and without the namespace, other roles in the canonical ledger, and a report-model self-consistency check that holds even with fresh witness digests. Wholesale forgery by an administrator who rebuilds the exact rows is out of scope and is documented; a tracked test records it as the boundary.
- **Sol P2-C, the ledger path was platform-specific.** Reports and `binding.json` use a validated project-relative POSIX path. A Windows spelling is accepted and normalized; absolute, drive-qualified, UNC, alternate-stream, traversal, empty, NUL and oversize forms are refused. Tests cover both spellings in the report and in the binding.
- **Opus P3-A, a zero-cost failure inside the claim window locked the allowance.** Preflight now also constructs and closes one client exactly as the call path builds it (`GeminiEditorAdapter.preflight_client`, no network) and creates and removes a probe file in the accounting namespace, all before any durable state. Documented residual: a failure in the remaining claim window (a SQLite error on the shared ledger between a reservation and the witness) still consumes the allowance and returns to the user. Tests cover client construction failure, cleanup failure and an unwritable namespace, each followed by a successful run.
- **Opus P3-C, two guards were untested.** Tracked tests now kill Opus v2 (the loader compares the report's ledger path) and v10 (the execution-path `_binding` compares the saved instance ID, and also the path and file identity), with direct and run-level tests.
- **Opus P3-D, the influence claim omitted its assumptions.** `docs/editors.md` and N018 now state what a passing matrix shows (two-state, per-slot dependence consistent with following the colour) and its assumptions (independent calls, a provider without fixture knowledge, and no claim about richer reference transfer).
- **Opus audit gap.** The 256-byte lock-record read bound is classified safety-bound in source and in the audit below. The residual that the loader compares recomputed colour fractions exactly across hosts (a different Pillow or libjpeg build could refuse the report, failing closed) is documented in N018.

Compatibility preserved: canonical ledger only (no `--ledger`), separate create-only provisioning, exclusive lock, the hardcoded 140-module `IMPLEMENTATION_FILES` closure (unchanged, its drift test passes), mask-profile binding, fixture-derived thresholds, the `max_safe_transport_attempts=1` refusal, every earlier killed mutant, D1's 14-image protocol-bound ceiling and D4's rights gate scoped to direct callers (compatible with main `4c2a6d6`).

Environment: every command ran from this worktree with the canonical `.venv` interpreter, worktree `PYTHONPATH`, disabled user-site and bytecode, project-local TMP/TEMP/TMPDIR/pip/mypy/Ruff caches and `HF_HUB_OFFLINE=1`. The package import origin was asserted to be the worktree (also in every child process). Tested versions as before (Python 3.12.10, google-genai 2.23.0, Pillow 12.3.0, Pydantic 2.13.5, pytest 9.1.1, Ruff 0.16.7, mypy 2.3.1). Bash was unusable in this host (ENAMETOOLONG), so PowerShell ran everything.

Final focused command (unchanged selection):

```powershell
& $py -m pytest -p no:cacheprovider tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_smoke.py tests/unit/test_gemini_call_ledger.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_gemini_correction_route.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_qwen21_qualification.py tests/unit/test_editor_route_profiles.py tests/unit/test_correction_production.py --basetemp=.tmp/a4-tmp/pytest-focused-freeze2 -q --tb=short
```

| Command / evidence | Actual result |
|---|---|
| Focused command above; `.tmp/review/pytest-focused-a4-final.log` | **482 passed, 1 skipped**, 187.67 s; Windows directory symlinks unavailable |
| `tests/unit/test_gemini_reference_smoke.py` alone | 167 tests (93 in Attempt 3) |
| `& $py -m ruff check src tests --output-format concise` | Passed; `.tmp/review/ruff-check-a4.log` |
| `& $py -m ruff format --check src tests` | Passed, 361 files; `.tmp/review/ruff-format-a4.log` |
| `& $py -m mypy --platform win32 src` | Passed, 151 source files; `.tmp/review/mypy-a4.log` |
| `& $py .tmp/review/a4_mutants.py --parallel 4` | 81 mutants: the 46 carried Attempt 3 mutants (n12 re-expressed as `p1b-loader-requires-file-identity`) plus 35 new. 79 killed, 2 equivalent by construction (n5, n6, unchanged reasoning). One new mutant (`p1b-loader-skips-report-call-identity`) first survived, a tracked test was added and the rerun killed it. Logs `.tmp/review/a4-mutants-part*-stdout.log` |
| `& $py .tmp/review/a4_reviewer_mutants.py` | Opus v1, v1b, v2, v3, v4, v10 and Sol's two own mutants killed; v6 first survived and was killed after a new direct attribution test; **v8 and v12 survive and are equivalent by construction** (all five fixture requests share the admission properties, and `_binding`'s witness guard fires before the restart guard), as Opus concluded for Attempt 3. Log `.tmp/review/a4-reviewer-mutants-stdout.log`. **Corrected in Attempt 5:** the v8 equivalence claim is withdrawn. The five requests differ in encoded size (3812, 3813, 3812, 3812 and 3813 bytes on the Windows host), so a first-request-only preflight reserves and dispatches the baseline when only a later request exceeds `max_total_image_bytes`; Attempt 5 adds the tracked regression that kills v8 |
| `& $py .tmp/review/a4_probes.py` | All probes behaved as designed; table below; `.tmp/review/a4-probes.log` |
| Scoped Git diff check, `AGENTS.md`/`CLAUDE.md` equality and candidate manifest verification | Scoped `git diff --check` clean apart from CRLF working-copy warnings; the two rule files are byte-identical; manifest verified after the refreeze |

`a4_mutants.py`, `a4_reviewer_mutants.py` and `a4_probes.py` run on project copies only (output namespaces `.tmp/review/a4-mutants/`, `a4-reviewer-mutants/`, `a4-probes/`), assert the child import origin and never touch the canonical root. The reviewers' originals and result directories are preserved. `a3_mutants.py` is carried inside `a4_mutants.py`: a literal rerun would report only n12 as INVALID, because its anchor moved.

New mutants (copied-source, `-x`, tests `test_gemini_reference_smoke.py`, `test_gemini_call_ledger.py` and `test_gemini_editor.py`; the first failing test is shown):

| Mutant (id) | Lineage | Result | Killing test |
|---|---|---|---|
| `p1a-loader-skips-palette-derivation` | A4 P1-A | Killed | `test_nonce_palette_and_call_identity_are_bound_in_the_report[palette-baseline]` |
| `p1a-margin-too-low` | A4 P1-A / Opus advisory | Killed | `test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation` |
| `p1a-matrix-ignores-nonce` | A4 P1-A | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `p1a-metric-ignores-nonce` | A4 P1-A | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `p1a-nonce-constant` | A4 P1-A | Killed | `test_each_run_draws_a_fresh_32_hex_nonce` |
| `p1a-palette-ignores-nonce` | A4 P1-A | Killed | `test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation` |
| `p1a-palette-too-close` | A4 P1-A | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `p1a-request-id-without-nonce` | A4 P1-A | Killed | `test_no_report_means_no_references_and_slots_are_separately_attributable` |
| `p1a-run-nonce-constant` | A4 P1-A | Killed | `test_a_slot_that_does_not_follow_its_reference_ends_the_run_and_grants_nothing[0]` |
| `p1a-tolerance-too-wide` | A4 P1-A / Opus advisory | Killed | `test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation` |
| `p1b-call-state-assumed-completed` | A4 P1-B | Killed | `test_transport_failure_stops_without_retry_and_does_not_qualify` |
| `p1b-hook-skips-ledger-check` | A4 P1-B | Killed | `test_dispatch_is_refused_when_the_ledger_row_does_not_match_the_call` |
| `p1b-loader-requires-file-identity` | A3 P2-2 (moved) | Killed | `test_tampered_report_input_candidate_request_and_metric_are_refused` |
| `p1b-loader-skips-report-call-identity` | A4 P1-B | Killed (rerun after new test) | `test_report_call_ledger_identity_must_be_self_consistent_even_with_fresh_witnesses[logical-digest]` |
| `p1b-loader-skips-row-membership` | A4 P1-B | Killed | `test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[foreign-ids-True]` |
| `p1b-row-ignores-attempts` | A4 P1-B | Killed | `test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[attempts-True]` |
| `p1b-row-ignores-logical-digest` | A4 P1-B | Killed | `test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[foreign-ids-True]` |
| `p1b-row-ignores-state` | A4 P1-B | Killed | `test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[state-True]` |
| `p1b-rows-ignore-role` | A4 P1-B | Killed | `test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance` |
| `p1b-witness-omits-logical` | A4 P1-B | Killed | `test_report_binds_each_call_to_its_exact_ledger_row_and_witness` |
| `p1b-witness-omits-nonce` | A4 P1-B | Killed | `test_report_binds_each_call_to_its_exact_ledger_row_and_witness` |
| `p2c-binding-skips-normalization` | A4 P2-C | Killed | `test_report_and_binding_ledger_path_spelling_is_platform_neutral` |
| `p2c-report-skips-normalization` | A4 P2-C | Killed | `test_report_and_binding_ledger_path_spelling_is_platform_neutral` |
| `p2c-wire-allows-colon` | A4 P2-C | Killed | `test_ledger_path_traversal_absolute_drive_and_oversize_forms_are_refused[a/b:stream]` |
| `p2c-wire-allows-traversal` | A4 P2-C | Killed | `test_ledger_path_traversal_absolute_drive_and_oversize_forms_are_refused[../x]` |
| `p2c-wire-keeps-backslash` | A4 P2-C | Killed | `test_windows_and_posix_ledger_path_spellings_are_equivalent[.tmp\\a\\l.sqlite3-.tmp/a/l.sqlite3]` |
| `p2c-wire-path-native` | A4 P2-C | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `p3a-client-preflight-skipped` | A4 P3-A | Killed | `test_cleanup_failure_retains_raw_candidate_and_never_qualifies` |
| `p3a-preflight-client-no-secret` | A4 P3-A | Killed | `test_preflight_client_builds_the_edit_client_and_closes_it_without_spending` |
| `p3a-preflight-client-not-closed` | A4 P3-A | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `p3a-probe-left-behind` | A4 P3-A | Killed | `test_transport_failure_stops_without_retry_and_does_not_qualify` |
| `p3a-probe-skipped` | A4 P3-A | Killed | `test_unwritable_accounting_directory_is_refused_before_any_state` |
| `p3c-v10-binding-instance-unchecked` | Opus v10 | Killed | `test_binding_refuses_each_tampered_field[ledger_instance_id-00000000000000000000000000000000]` |
| `p3c-v10b-binding-path-unchecked` | Opus v10 | Killed | `test_binding_refuses_each_tampered_field[ledger_path-.tmp/other-ledger.sqlite3]` |
| `p3c-v2-loader-ledger-path-unchecked` | Opus v2 | Killed | `test_report_naming_another_ledger_path_is_refused_with_the_same_instance_and_rows` |

Probe table (`a4_probes.py`, one run, labelled doubles, project copies under `.tmp/review/a4-probes/`, real client patched to raise):

| Probe | Lineage | Actual result |
|---|---|---|
| P1a change-detector that knows the fixture structure but not this run's nonce (stale palette) | Sol P1-A | Failed closed after one dispatch, `passed` false, exercised 0, loader refused it |
| P7 hash-keyed proxy against a stale palette | Opus X1 | Same: one dispatch, failed, loader refused |
| P1b the same change-detector holding this run's nonce | Sol P1-A, outside the threat model | Passed with four references and the loader accepted it. This is the documented boundary: a provider holding the nonce is not a stateless, fixture-blind provider |
| P2 fresh ledger with the report's instance ID and five unrelated reservations | Sol P1-B | Original loads (4); the forged ledger is refused ("not recorded in the ledger") |
| P2b the same forgery with the exact nonce-bearing reservations | Sol P1-B, out of scope | Accepted: wholesale forgery by someone who rebuilds the exact rows is the documented trust boundary |
| P3 witness write failure after reservation | Sol / Opus X4b | Zero dispatches, one reservation, no witness; the restart is refused. Documented residual of the claim window |
| P4 passing report from another ledger relabelled with the canonical instance ID, plain | Opus X3 | Refused ("not recorded in the ledger"); a zero-spend control is moot because the rows must now match |
| P4 the same with the canonical nonce, palette, logical digests and witness digests spliced in | Opus X3 | Refused ("witness differs from the report"; the candidates were painted for another palette) |
| P5 client construction failure | Opus X4a | Now refused before any state: zero reservations, only `binding.json` in the namespace, and the retry with a working client ran all five calls |
| P6 ledger-path spellings | Sol portability | POSIX and Windows spellings both load (4); traversal and absolute forms are refused as schema errors |

### Attempt 4 Configuration audit

All named tests passed in the final focused command. Rows cover every operational value changed or added in Attempt 4; the Attempt 3 rows for unchanged values (call cap, diagnostics, exercised count, credential and request preflight, restart rule, provisioning, lock messages, schema strictness) remain valid with their tests. The Attempt 3 rows for the fixture colours, the margin/tolerance bounds, the report schema and the portable loader are superseded by the rows below.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Per-run nonce | Drawn per run by `_fresh_nonce` (test seam); recorded as report `nonce` | 32 lowercase hex; the loader re-derives the palette from it | Runbook | `test_each_run_draws_a_fresh_32_hex_nonce`; `test_palette_derivation_refuses_an_invalid_nonce`; non-default nonces in `test_matrix_depends_on_the_nonce_but_not_the_source` and `test_a_consistent_nonce_swap_is_refused_by_the_ledger_or_the_metric` | safety-bound |
| Vetted palette, gray source, geometry | `VETTED_PALETTE` (levels 25 and 230), `_GRAY`, `_SIZE` 256; fixture v4, metric v4 | Regenerated bytes; loader recomputes the metric | Runbook | `test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation`; `test_every_vetted_colour_matches_only_its_own_slot_at_the_largest_tolerance`; `test_consistent_metric_forgery_is_refused_by_recomputation` | artifact-bound |
| Tolerance cap and margin floor | `MAX_COLOR_DISTANCE` and `MIN_AB_MARGIN` (both 0.2, half the 0.4 minimum separation); `--color-distance`, `--minimum-ab-margin` | Strict options at producer and loader; floor is a conservative fixture-scaled bound | Defaults 0.08 and 0.4 unchanged | `test_option_bounds_are_the_exact_fixture_scaled_limits`; `test_loader_refuses_operator_weakened_thresholds`; `test_nondefault_color_distance_changes_the_observed_fraction`; the 0.05/0.7/0.6 override in `test_output_ledger_and_cloud_failure_gates_precede_provider` | safety-bound |
| Request ID and plan hash carry the nonce | `_request_id`, `build_reference_matrix(resolved, nonce)` | Loader regenerates requests from the report nonce | Runbook | `test_no_report_means_no_references_and_slots_are_separately_attributable`; `test_matrix_depends_on_the_nonce_but_not_the_source` | artifact-bound |
| Report schema 4 fields `nonce`, `palette_*`, per-call `logical_call_sha256`, `sequence_number`, `ledger_state`, `attempt_count` | Strict report model | Palette re-derived; per-call identity self-consistent; completed implies settled and one attempt | Runbook/report | `test_nonce_palette_and_call_identity_are_bound_in_the_report`; `test_report_call_ledger_identity_must_be_self_consistent_even_with_fresh_witnesses`; `test_other_model_stale_and_inconsistent_reports_are_refused[schema_version-2]` | protocol-bound |
| Exact per-call ledger rows | Loader `_verify_portable_accounting`; `_ledger_rows` (read-only, per role) | Every reported call needs its reservation row (digest, sequence, state, attempts) under the reported instance with at least the reported count | Runbook | `test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count`; `test_unchanged_report_transplanted_onto_a_forged_ledger_is_refused`; `test_other_roles_in_the_canonical_ledger_do_not_disturb_reference_accounting`; `test_wholesale_ledger_forgery_with_the_exact_rows_is_the_documented_trust_boundary` | safety-bound |
| Witness content and pre-dispatch ledger check | Fixed namespace `call-N.json`; `_witness_payload`; the hook checks the row in the `dispatch_started` state with one attempt | Written only if the row matches; digest bound in the report | Runbook | `test_report_binds_each_call_to_its_exact_ledger_row_and_witness`; `test_dispatch_is_refused_when_the_ledger_row_does_not_match_the_call`; `test_each_witness_follows_its_reservation_and_precedes_dispatch` | safety-bound; state name and attempt literal are protocol-bound |
| Ledger path wire form | `_normalize_wire_path`, `_wire_ledger_path`; report `ledger_path`, `binding.json` | Project-relative POSIX; Windows spelling normalized; absolute, drive, UNC, stream, traversal, empty, NUL and over 512 characters refused | Runbook | `test_windows_and_posix_ledger_path_spellings_are_equivalent`; `test_ledger_path_traversal_absolute_drive_and_oversize_forms_are_refused`; `test_report_and_binding_ledger_path_spelling_is_platform_neutral`; `test_report_naming_another_ledger_path_is_refused_with_the_same_instance_and_rows` | protocol-bound; the 512 limit is safety-bound |
| Execution-path binding fields | `binding.json` path, instance ID, file identity | Each compared on every run | Runbook | `test_binding_refuses_each_tampered_field`; `test_run_refuses_a_binding_that_names_another_instance` | safety-bound |
| Client preflight | `GeminiEditorAdapter.preflight_client`; runs before any durable state | Constructs one client with the production options and closes it; no network | Existing adapter profiles | `test_unusable_client_leaves_the_allowance_usable`; `test_preflight_client_builds_the_edit_client_and_closes_it_without_spending`; `test_preflight_client_failures_are_raised_without_a_reservation` | safety-bound |
| Accounting-namespace probe file | `preflight-<uuid>.probe`, created and removed under the fixed namespace | Write failure refuses before any state. **Corrected in Attempt 5:** "the file never remains" was false (a removal failure after creation retained it); superseded by the Attempt 5 probe row | Runbook | `test_unwritable_accounting_directory_is_refused_before_any_state`; the `*.probe` assertion in `test_report_binds_each_call_to_its_exact_ledger_row_and_witness` | safety-bound |
| Lock owner-record read bound | `_held_lock_message`, first 256 bytes | A larger or malformed record is treated as unreadable. **Corrected in Attempt 5:** false as implemented (`read_bytes()[:256]` read the whole file and a padded valid record named a live owner); superseded by the Attempt 5 lock row | Runbook | `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned` | safety-bound (parser limit; previously unclassified) |
| Corrected Attempt 3 rows | Superseded: fixture/metric v3, schema 3 and the witness-digest portable loader | Replaced by the v4/schema 4 rows above; schema 3 reports are refused | n/a | `test_other_model_stale_and_inconsistent_reports_are_refused` | defect (fixed) |

No new deployment model, endpoint, device/GPU, dtype, inference, resource or lifecycle default was introduced. Error messages, enums, SQL schema/URI modes, hash formatting, report identity labels and Windows API constants are protocol-bound; the fixed accounting namespace and the admission, parser and threshold limits are safety-bound; the vetted colours, geometry, ROI and metric constants are artifact-bound. Synthetic response doubles are test-only. No retained runtime literal is unclassified.

**not_run:** full suite (explicitly prohibited because ignored artifacts are absent), Linux/CI, cloud/GPU/CPU model inference, live influence, visual/human review, quality/performance, qualification refresh, fresh independent Attempt 4 reviews and Git delivery. No provider calls, internet, installs, GPU work, canonical project ledger access or credential-content access occurred. All started command/test children completed; no service or worker was left running.

## Attempt 4 handoff

**Current status:** REVIEWING. Author repair is complete for every Attempt 3 finding (Sol P1-A, P1-B, P2-C and Opus P3-A to P3-D plus the tolerance advisory); fresh independent same/cross-family acceptance and PM integration remain pending. PM decision P2-2 (portable loader) still awaits the user's review. This was the last Sonnet attempt of tier 2; per the ladder a further failure goes to Opus.

**What was already done:** the per-run nonce palette (v4), per-call ledger-row binding in the report, witness and loader, platform-neutral ledger path, client and probe-file preflight, tracked tests that kill the Opus v2 and v10 mutants, the corrected claims and wording, the focused/static checks above and replays of the adapted reviewer mutants and probes. The candidate is refrozen in `.tmp/review/candidate-manifest.json` (Attempt 2 and Attempt 3 manifests preserved as `candidate-manifest.attempt2.json` and `candidate-manifest.attempt3.json`). Branch `codex/d2-gemini-refs-20261001`, base `0cd0099f296e0119cf1ae40ef6b4d9c085bf2f4c`; no commit, push, stash or merge.

**What the next agent must do:** verify the frozen hashes and obtain fresh independent reviews (Sol 6.1 cross-family plus a fresh Opus 5.5 for high risk); PM integrates with `4c2a6d6`, resolves canonical full-suite prerequisites and runs full/CI gates. Freeze all source before the separately authorized first provisioning and at most six live calls; record the printed ledger instance ID in `tasks/STATUS.md`, count D2 spending inside R2's 50-call allocation, record agent visual review, bind only the proven count and profile, and requalify stale evidence. Consider passing `--color-distance` above the 0.08 default (the cap is now 0.2; every wrong swatch and gray stay at least 0.4 away) because a miss ends D2 with no renewal; the choice is recorded in the report. Renewal after any later scoped commit needs a new budget decision.

**What must not be repeated:** no fixed or guessable palette, no loader that trusts the instance ID and count alone, no witness without its ledger facts, no platform-specific path in reports, no alternate or reset ledger, no ledger creation by provisioning, no automatic retry or spending after the first failed comparison, no four-slot claim from a joint change of the slots, no host file identity in the loader, no durable state before the zero-cost key, request, client and namespace checks, no soft-guide promotion from instruction-only evidence, no weak operator thresholds, no stale report rebinding, no transport/CPU-as-influence claim, no claim that the matrix defeats a provider that holds the nonce or rebuilds the exact ledger rows, no credential inspection, no full-suite run in this worktree and no Git publication. Crashed provisioning or accounting returns to the user; never delete locks or witnesses to recover budget.

## Attempt 3 completion report (superseded by Attempt 4 where noted)

Attempt 3 is implemented and ready for fresh independent review. The requested focused CPU checks pass; no live reference-influence or release acceptance is claimed. The Attempt 2 claim that a passing matrix proved four ordered references is **withdrawn**: its A/B inputs changed all four slots together, so a correlated proxy could pass.

**PM decision recorded (2026-10-01, conservative and reversible, pending user review):** the loader checks only portable facts (ledger instance ID, recorded call count, witnesses or their digests); operating-system file identity is compared only on the execution path. Consequently a byte-identical project copy or a backup restored with the same instance ID still loads evidence but cannot continue spending calls. Almost any later commit to a hashed scope module stales the report, and renewal needs a new budget decision. The user may revisit this.

Changes per finding:

- **P1 (Sol), correlated inputs gave false four-slot qualification.** The A/B pairs are replaced by one baseline call (four ordered references, colours A) plus one intervention per slot that replaces only that slot's reference with colour B (5 calls, 1 reserve, 6 total). `SlotComparison` per slot passes only if (a) its own quadrant follows the new reference, (b) its quadrant loses the baseline colour relative to the baseline call and (c) every other quadrant keeps the baseline colour. Fixture/metric v3 and report schema 3 bind the per-slot comparisons and the loader re-derives both fractions and comparisons from retained candidate bytes. Tolerance is capped at half and margin floored at the full minimum swatch/gray separation, enforced in strict options parsing at producer and consumer. The run stops at the first failed comparison. `exercised_reference_count` is 0 or 4. New correlated-proxy doubles that ignore slot 1, 2, 3 and 4 all fail. Overstated claims were corrected in N018, `docs/editors.md`, the README files and this audit.
- **P2-1 (Opus), a zero-cost failure locked D2 permanently.** The key file is loaded and every scheduled request passes the new `GeminiEditorAdapter.preflight` before any durable state exists. Each call's witness is written inside the adapter's `pre_dispatch_validate` hook (after reservation and transport claim, before dispatch). A matrix restart needs zero reservations and zero witnesses. A failed key load or refused request leaves the allowance usable.
- **P2-2 (PM decision), host-bound loader.** See the decision above. Tests cover a byte-identical project copy and a same-instance backup/restore (both load; neither can continue spending), a different instance ID and a lower count (both refused), and partial rollback below a witness.
- **P3-1, provisioning created a ledger.** It refuses when the canonical ledger is missing and never creates one; it prints the ledger instance ID, which the PM records in `tasks/STATUS.md`.
- **P3-2, provisioning was not atomic.** It validates everything first (one-attempt profile, existing regular ledger, zero reference spend, role limits) and creates the namespace with a staging directory plus rename; a refusal or failure leaves no partial state.
- **P3-3, tests, lock message, comment.** New tracked tests kill the Opus mutants a4, a5, a6 and a7 equivalents. Mutant a8 targeted the earlier `matrix already started` marker, which no longer exists: the restart guard is now the zero-reservation/zero-witness rule, killed by the m3 and restart tests. The stale-lock message distinguishes a concurrent run (owner pid alive), a stale lock after a crash (owner gone) and an unprovisioned namespace, and never cleans automatically. The margin-derivation comment now states that the floor is a conservative fixture-scaled bound, not a pixel-statistics quantity.

Compatibility preserved: canonical ledger only (no `--ledger`), separate create-only provisioning, exclusive lock, the hardcoded 140-module `IMPLEMENTATION_FILES` closure with its independent drift test, mask-profile binding, fixture-derived thresholds, the `max_safe_transport_attempts=1` refusal, every earlier killed mutant, D1's 14-image protocol-bound ceiling and D4's rights gate scoped to direct callers (compatible with main `4c2a6d6`).

Environment: every command ran from this worktree with the canonical `.venv` interpreter, worktree `PYTHONPATH`, disabled user-site and bytecode, project-local TMP/TEMP/TMPDIR/pip/mypy/Ruff caches and `HF_HUB_OFFLINE=1`. The package import origin was asserted to be the worktree. Tested versions as in Attempt 2 (Python 3.12.10, google-genai 2.23.0, Pillow 12.3.0, Pydantic 2.13.5, pytest 9.1.1, Ruff 0.16.7, mypy 2.3.1). Bash was unusable in this host (ENAMETOOLONG), so PowerShell ran everything.

Final focused command:

```powershell
& $py -m pytest -p no:cacheprovider tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_smoke.py tests/unit/test_gemini_call_ledger.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_gemini_correction_route.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_qwen21_qualification.py tests/unit/test_editor_route_profiles.py tests/unit/test_correction_production.py --basetemp=.tmp/a3-tmp/pytest-focused-freeze -q --tb=short
```

| Command / evidence | Actual result |
|---|---|
| Focused command above; `.tmp/review/pytest-focused-a3-final.log` | **404 passed, 1 skipped**, 137.04 s; Windows directory symlinks unavailable |
| `& $py -m pytest tests/unit/test_gemini_reference_smoke.py` (during development) | 93 passed |
| `& $py -m ruff check src tests --output-format concise` | Passed; `.tmp/review/ruff-check-a3.log` |
| `& $py -m ruff format --check src tests` | Passed, 361 files; `.tmp/review/ruff-format-a3.log` |
| `& $py -m mypy --platform win32 src` | Passed, 151 source files; `.tmp/review/mypy-a3.log` |
| `& $py .tmp/review/a3_mutants.py` | 47 mutants run, 45 killed, 2 equivalent by construction (n5, n6); table below; logs `.tmp/review/a3-mutants-final.log` |
| `& $py .tmp/review/a3_probes.py` | All probes refused or accepted as designed; table below; `.tmp/review/a3-probes.log` |
| Scoped Git diff check, `AGENTS.md`/`CLAUDE.md` equality and candidate manifest verification | Scoped `git diff --check` clean apart from CRLF working-copy warnings; `AGENTS.md` and `CLAUDE.md` byte-identical; manifest verified after refreeze |

`a3_mutants.py` and `a3_probes.py` are adapted copies (new output namespaces `.tmp/review/a3-mutants/` and `.tmp/review/a3-probes/`) that map every Sol and Opus Attempt 2 mutant and probe onto the Attempt 3 API and add the new per-slot and accounting mutants. They run on project copies only, with child import origins asserted; the reviewers' originals and result directories are preserved. The legacy A2 probes cannot run unchanged (their options and old case identifiers are refused by strict parsing), which the probe table notes.

Mutant table (copied-source mutants, `-x`, tests `test_gemini_reference_smoke.py`, `test_gemini_call_ledger.py` and `test_gemini_editor.py`; child import origin asserted):

| Mutant (id) | Lineage | Result | Killing test |
|---|---|---|---|
| `sol-skip-reservation` | Sol bypass | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `sol-sdk-retry` | Sol sentinel | Killed | `test_request_order_config_raw_output_and_client_cleanup` |
| `m1-wrong-role` | Opus m1 | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `m2-drop-cap-check` | Opus m2 | Killed | `test_ledger_refuses_seventh_call_and_preserves_other_role_caps` |
| `m3-allow-restart` | Opus m3 | Killed | `test_output_ledger_and_cloud_failure_gates_precede_provider` |
| `m4-cap-seven` | Opus m4 | Killed | `test_ledger_refuses_seventh_call_and_preserves_other_role_caps` |
| `m5-adapter-allows-retry-role` | Opus m5 | Killed | `test_transport_failure_stops_without_retry_and_does_not_qualify` |
| `m6-harness-allows-retry-profile` | Opus m6 | Killed | `test_three_attempt_profile_is_refused_before_ledger_output_or_key_access` |
| `m7-stale-implementation` | Opus m7 / Sol stale | Killed | `test_other_model_stale_and_inconsistent_reports_are_refused[implementation_sha256-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa]` |
| `m8-stale-config` | Opus m8 | Killed | `test_other_model_stale_and_inconsistent_reports_are_refused[config_sha256-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa]` |
| `m12b-drop-slot-margin` | Opus m12 (per-slot) | Killed | `test_margin_alone_rejects_otherwise_matching_pair` |
| `m17-accept-diagnostic-only` | Opus m17 | Killed | `test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify` |
| `a4-provision-ignores-spent-role` | Opus a4 | Killed | `test_reprovisioning_after_losing_only_the_namespace_is_refused_when_spent` |
| `n1-own-quadrant-not-required` | A3 P1 | Killed | `test_each_condition_of_a_slot_comparison_is_independently_enforced` |
| `n6-loader-allows-partial-slots` | A3 P1 loader | Survived (equivalent, see below) | `none: unreachable guard` |
| `n11-key-preflight-skipped` | A3 P2-1 | Killed | `test_failed_credential_preflight_leaves_the_allowance_usable` |
| `n16-provision-retry-profile-allowed` | A3 P3-1/2 | Killed | `test_provisioning_refuses_a_retrying_profile_before_creating_anything` |
| `m9-skip-report-digest` | Opus m9 | Killed | `test_tampered_report_input_candidate_request_and_metric_are_refused` |
| `m13-settings-only-advertisement` | Opus m13 | Killed | `test_no_report_means_no_references_and_slots_are_separately_attributable` |
| `m18-no-sdk-version-check` | Opus m18 | Killed | `test_installed_sdk_drift_is_refused` |
| `a5-binding-ignores-witnesses` | Opus a5 (execution guard) | Killed | `test_partial_rollback_below_a_witness_is_refused_by_run_and_loader` |
| `n2-baseline-loss-not-required` | A3 P1 | Killed | `test_each_condition_of_a_slot_comparison_is_independently_enforced` |
| `n7-attribution-check-dropped` | A3 P1 model | Killed | `test_per_slot_comparisons_witnesses_and_attribution_are_bound[attribution]` |
| `n12-loader-requires-file-identity` | A3 P2-2 | Killed | `test_tampered_report_input_candidate_request_and_metric_are_refused` |
| `n17-stale-lock-reported-as-concurrent` | A3 P3-3 | Killed | `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned` |
| `m10-accept-mock-evidence` | Opus m10 | Killed | `test_mock_evidence_is_labelled_and_cannot_qualify` |
| `m14-no-configured-cap` | Opus m14 | Killed | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` |
| `a1-lock-not-exclusive` | Opus a1 | Killed | `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned` |
| `a5b-loader-ignores-witness-reset` | Opus a5 (loader) | Killed | `test_partial_rollback_below_a_witness_is_refused_by_run_and_loader` |
| `n3-other-quadrants-fraction-not-required` | A3 P1 (ignore other slots) | Killed | `test_each_condition_of_a_slot_comparison_is_independently_enforced` |
| `n8-continue-after-failed-comparison` | A3 fail closed | Killed | `test_diagnostic_requires_the_completed_matrix` |
| `n13-loader-ignores-instance-id` | A3 P2-2 | Killed | `test_loader_refuses_a_different_instance_id_with_a_sufficient_count` |
| `n18-lock-message-ignores-pid` | A3 P3-3 | Killed | `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned` |
| `m11-transport-as-influence` | Opus m11 / Sol transport | Killed | `test_a_slot_that_does_not_follow_its_reference_ends_the_run_and_grants_nothing[3]` |
| `m15-skip-raw-hash` | Opus m15 | Killed | `test_same_length_candidate_swap_is_refused_even_when_metrics_are_identical` |
| `a2-lock-never-released` | Opus a2 | Killed | `test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify` |
| `a6-snapshot-may-create-ledger` | Opus a6 | Killed | `test_snapshot_never_creates_or_writes_a_ledger` |
| `n4-other-quadrants-margin-not-required` | A3 P1 (ignore other slots) | Killed | `test_each_condition_of_a_slot_comparison_is_independently_enforced` |
| `n9-witness-not-written-in-hook` | A3 P2-1 | Killed | `test_transport_failure_stops_without_retry_and_does_not_qualify` |
| `n14-loader-ignores-count` | A3 P2-2 | Killed | `test_loader_refuses_a_lower_count_with_the_same_instance_id` |
| `m12-drop-baseline-margin` | Opus m12 | Killed | `test_each_condition_of_a_slot_comparison_is_independently_enforced` |
| `m16-skip-metric-recompute` | Opus m16 | Killed | `test_consistent_metric_forgery_is_refused_by_recomputation` |
| `a3-provision-reuses-namespace` | Opus a3 (staging+rename form) | Killed | `test_provisioning_is_explicit_create_only_and_never_a_reset` |
| `a7-binding-ignores-file-identity` | Opus a7 | Killed | `test_byte_identical_copy_still_loads_but_cannot_continue_spending` |
| `n5-loader-trusts-report-comparisons` | A3 P1 loader | Survived (equivalent, see below) | `none: unreachable guard` |
| `n10-request-preflight-skipped` | A3 P2-1 | Killed | `test_refused_request_preflight_leaves_the_allowance_usable` |
| `n15-provision-staging-not-cleaned` | A3 P3-2 | Killed | `test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance` |

Notes. Mutants m12, n13, n14 and n16 initially survived; Attempt 3 added tracked tests (baseline margin alone, a different instance ID with a sufficient count, a lower count with the same instance ID and the namespace absent, and a retrying-profile provisioning refusal) and the rerun killed all four. Opus a8 targeted the removed `reference matrix already started` marker; the restart guard is now the zero-reservation/zero-witness rule, killed by m3 and `test_restart_needs_zero_reservations_and_zero_witnesses`, so no a8 equivalent exists. Opus a7 maps to `a7-binding-ignores-file-identity`. Two mutants are **equivalent by construction**: `n5` (loader trusts the report's per-slot comparisons) and `n6` (loader accepts a partial exercised claim). The report model validator already re-derives the comparisons and the exercised count from the report's own call fractions, and the loader separately recomputes those fractions from the retained candidate bytes and refuses any difference (killed by m16), so the loader's explicit comparison guard can never fire on its own. It is retained as defense in depth, not as an independent check; no further test is possible without bypassing the earlier guards.


Probe table (`a3_probes.py`, one run, labelled doubles, project copies under `.tmp/review/a3-probes/`, real client patched to raise):

| Probe | Lineage | Actual result |
|---|---|---|
| S1 correlated proxy ignoring slot 1, 2, 3 and 4 | Sol P1 | Each run failed closed at the first intervention (two dispatches), `passed` false, exercised 0, per-slot comparison failed, loader refused the relabelled report as unsuccessful |
| O1 full deletion (namespace and ledger) then reprovision | Opus P1 | Refused: the canonical R2 ledger is missing, nothing created (ledger and namespace absent); five total dispatches; the earlier report is refused as ledger missing |
| O1b namespace-only deletion with a spent ledger | Opus | Reprovisioning refused (role already spent); no partial namespace or staging directory left; the earlier report still loads (portable loader, PM decision) |
| O2 failed key load | Opus P2-1 | Refused before any state: zero dispatches, zero reservations, namespace holds only `binding.json`; the retry with a key then ran the matrix (five dispatches in total) |
| O3 provisioning with a profile limit below spent edits | Opus P3-2 | Refused by the ledger; no partial namespace or staging directory left; provisioning succeeded after fixing the profile and printed an instance ID |
| O4 hard crash after reservation, claim and witness | Opus / Sol crash lock | Child exit 7; namespace holds binding, `call-1.json` and the lock; the next run was refused with the stale-lock message naming the dead pid and requiring user recovery |
| O5 byte-identical project copy and same-instance backup/restore | Opus P2-2 | The evidence loads and route discovery grants four after both; a run on the copy and on the restored ledger is refused (file identity differs), so neither can continue spending |
| Legacy A2 probes (`d2_probes_sol61_a2_legacy.py`, `opus_probes_a2_legacy.py`) | A2 replays | Not rerun: they pass the removed `ledger_path` option and the old tolerance 0.2, which strict options parsing refuses before any dispatch (unchanged from Attempt 2); `a3_probes.py` replaces them |


### Attempt 3 Configuration audit

All named tests passed in the final focused command. Rows below cover every operational value changed or added in Attempt 3; the Attempt 2 rows for unchanged values (report path/digest, project root, ceiling, cloud allowance, output directory, ledger path, busy timeout, other role caps, one attempt, tolerance, fraction, SDK/model identity, parser bounds, provider image ceiling) remain valid and keep their tests, with the corrections noted in the last two rows.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| CLI call cap | `--max-calls` / options | Strict 5..6 (4 and 7 refused), remaining durable count wins | Runbook/default six | `test_output_ledger_and_cloud_failure_gates_precede_provider` (5); `test_invalid_operational_choices_fail` (4, 7, bool) | configurable |
| Diagnostic | `--diagnostic CASE REASON`, `--diagnostic-only` | Case in `baseline`, `slot-1`..`slot-4`; nonblank bounded reason; at most one; needs the completed matrix | Runbook reserve command | `test_matrix_plus_one_recorded_diagnostic_is_six_calls_and_closes_clients`; `test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify`; `test_diagnostic_requires_the_completed_matrix` | configurable |
| Margin floor and tolerance cap | `--minimum-ab-margin`, `--color-distance`; `MIN_AB_MARGIN`, `MAX_COLOR_DISTANCE` | Margin >= full minimum separation (about 0.18113), tolerance <= half (about 0.09056); reparsed by the loader; margin floor is a conservative fixture-scaled bound | Defaults 0.4 and 0.08 | `test_loader_refuses_operator_weakened_thresholds`; `test_margin_alone_rejects_otherwise_matching_pair`; `test_nondefault_color_distance_changes_the_observed_fraction`; 0.05/0.7/0.6 override in `test_output_ledger_and_cloud_failure_gates_precede_provider` | safety-bound |
| Baseline plus per-slot intervention matrix | Fixed case list `baseline`, `slot-1`..`slot-4`; `SlotComparison` | Each comparison needs own-quadrant follow, loss of baseline colour and unchanged other quadrants; attribution check that each intervention differs from baseline in exactly its slot | Runbook five-call matrix | `test_correlated_proxy_ignoring_one_slot_cannot_qualify_any_count`; `test_each_condition_of_a_slot_comparison_is_independently_enforced`; `test_a_slot_that_does_not_follow_its_reference_ends_the_run_and_grants_nothing`; `test_per_slot_comparisons_witnesses_and_attribution_are_bound` | safety-bound |
| Exercised count 0 or 4 | `exercised_reference_count`, capability gate | Only a fully passing five-call matrix grants four; min with the configured ceiling | Checked-in bindings null | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` (0/1/2/9 ceilings); `test_no_report_means_no_references_and_slots_are_separately_attributable` | safety-bound |
| Fixture v3 colours, geometry, ROI and metric | `gemini-reference-slot-interventions-v3`, `rgb-palette-fraction-v3` | Regenerated bytes; metric recomputed by the loader | Runbook 256-square palette | `test_consistent_metric_forgery_is_refused_by_recomputation`; `test_tampered_report_input_candidate_request_and_metric_are_refused` | artifact-bound |
| Report schema 3, `witness_sha256`, `slot_comparisons` | Strict report model | Extra fields, duplicates, nonfinite values, unknown identities refused; witness digests and comparisons re-derived | Runbook/report | `test_duplicate_or_nonfinite_report_json_is_refused`; `test_other_model_stale_and_inconsistent_reports_are_refused`; `test_per_slot_comparisons_witnesses_and_attribution_are_bound` | protocol-bound |
| Credential preflight | `editor.gemini.secret_path` (existing); runs before any durable state | Key must load through `SecretLoader`; refusal writes nothing | Dev/C06 existing key path | `test_failed_credential_preflight_leaves_the_allowance_usable` | safety-bound |
| Request admission preflight | `GeminiEditorAdapter.preflight`; existing adapter settings | Every scheduled request passes local admission before durable state | Existing adapter profiles | `test_refused_request_preflight_leaves_the_allowance_usable`; `test_preflight_reports_local_refusals_without_key_ledger_or_dispatch` | safety-bound |
| Witness in the dispatch hook; zero/zero restart | Fixed namespace `call-N.json`; `pre_dispatch_validate` | Witness written after reservation and claim, before dispatch; restart needs zero reservations and zero witnesses | Runbook | `test_each_witness_follows_its_reservation_and_precedes_dispatch`; `test_restart_needs_zero_reservations_and_zero_witnesses` | safety-bound |
| Portable loader accounting | Report `ledger_path`, `ledger_instance_id`, `ledger_used_after`, `witness_sha256` | Instance ID equal, count >= reported, witnesses not above the ledger count and matching digests when present; no file-identity check | Runbook | `test_byte_identical_copy_still_loads_but_cannot_continue_spending`; `test_backup_and_restore_with_the_same_instance_id_still_loads`; `test_portable_check_needs_the_instance_and_count_but_not_the_namespace`; `test_partial_rollback_below_a_witness_is_refused_by_run_and_loader` | safety-bound |
| Execution-path file identity | Provisioned `binding.json` | Same file, instance and path; never reset below a witness | Runbook | `test_restart_refuses_switched_deleted_replaced_or_reset_ledger` | safety-bound |
| Provisioning refuses a missing ledger, is atomic, prints the instance ID | CLI `--provision-ledger`; fixed namespace | Everything validated first; staging plus rename; refuses missing/spent ledger and wrong profile | Runbook no-cloud step | `test_provisioning_a_missing_ledger_is_refused_and_creates_nothing`; `test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance`; `test_cli_provisioning_prints_the_instance_id_and_never_creates_a_ledger`; `test_missing_provisioning_never_creates_ledger_or_output`; `test_reprovisioning_after_losing_only_the_namespace_is_refused_when_spent` | safety-bound |
| Lock situation messages | Fixed `invocation.lock` with owner pid | Concurrent / stale after crash / unreadable / unprovisioned; never auto-cleans | Runbook | `test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned`; `test_process_liveness_probe_distinguishes_a_running_and_an_exited_process`; `test_concurrent_invocation_is_refused_without_an_extra_dispatch` | safety-bound; Windows probe access/exit constants are protocol-bound |
| Corrected Attempt 2 row: per-slot claim | Supersedes "Zero/proven count and each slot" | Withdrawn: A/B pairs could not attribute a slot | n/a | Replaced by the per-slot rows above | defect (fixed) |
| Corrected Attempt 2 row: fixture/metric v2 | Supersedes `gemini-reference-quadrants-v2`, `rgb-palette-fraction-v2` | Replaced by v3; schema 2 reports are refused | n/a | `test_other_model_stale_and_inconsistent_reports_are_refused` | artifact-bound |

No new deployment model, endpoint, device/GPU, dtype, inference, resource or lifecycle default was introduced. Error messages, enums, SQL schema/URI modes, hash formatting, report identity labels and Windows API constants are protocol-bound; the fixed accounting namespace and the admission, parser and threshold limits are safety-bound; fixture colours, geometry, ROI and metric constants are artifact-bound. Synthetic response doubles are test-only. No retained runtime literal is unclassified.

**not_run:** full suite (explicitly prohibited because ignored artifacts are absent), Linux/CI, cloud/GPU/CPU model inference, live influence, visual/human review, quality/performance, qualification refresh, fresh independent Attempt 3 reviews and Git delivery. No provider calls, internet, installs, GPU work, canonical project ledger access or credential-content access occurred. All started command/test children completed; no service or worker was left running.

## Attempt 3 handoff

**Current status:** REVIEWING. Author repair is complete for the Attempt 2 re-review findings; fresh independent same/cross-family acceptance and PM integration remain pending. PM decision P2-2 (portable loader) awaits the user's review.

**What was already done:** the per-slot intervention redesign (v3), zero-cost preflight ordering, witness-in-hook, portable loader with an execution-only file-identity guard, atomic provisioning that refuses a missing ledger, truthful lock messages, tracked kill tests for the Opus mutants, corrected documentation and claims, the focused/static checks above and replays of the adapted reviewer mutants and probes. The candidate is refrozen in `.tmp/review/candidate-manifest.json` (Attempt 2 manifest preserved as `candidate-manifest.attempt2.json`). Branch `codex/d2-gemini-refs-20261001`, base `0cd0099f296e0119cf1ae40ef6b4d9c085bf2f4c`; no commit, push, stash or merge.

**What the next agent must do:** verify the frozen hashes and obtain fresh independent reviews (Sol 6.1 cross-family plus a fresh Opus 5.5 for high risk); PM integrates with `4c2a6d6`, resolves canonical full-suite prerequisites and runs full/CI gates. Freeze all source before the separately authorized first provisioning and at most six live calls; record the printed ledger instance ID in `tasks/STATUS.md`, count D2 spending inside R2's 50-call allocation, record agent visual review, bind only the proven count and profile, and requalify stale evidence. Renewal after any later scoped commit needs a new budget decision.

**What must not be repeated:** no alternate or reset ledger, no ledger creation by provisioning, no automatic retry or spending after the first failed comparison, no four-slot claim from a joint change of the slots, no host file identity in the loader, no durable state before the zero-cost key and request checks, no soft-guide promotion from instruction-only evidence, no weak operator thresholds, no stale report rebinding, no transport/CPU-as-influence claim, no credential inspection, no full-suite run in this worktree and no Git publication. Crashed provisioning or accounting returns to the user; never delete locks or witnesses to recover budget.

## Attempt 2 completion report (superseded by Attempt 3; its four-slot claim is withdrawn)

Historical record. Attempt 2 was implemented for fresh independent review, and its re-reviews returned the defects fixed in Attempt 3 above. In particular its claims that the A/B matrix proved four ordered references and that a single passing pair could qualify one reference are withdrawn: the A/B inputs changed all slots together.

- **P1 budget:** removed the free ledger option. D2 uses `requirement_planner.gemini_call_ledger_path` and the `REFERENCE_EVIDENCE` role, counted in the R2 ledger. Separate create-only provisioning binds path, instance and file identity; immutable call witnesses and exclusive invocation ownership refuse restart resets, alternate paths, deletion, replacement and concurrent runs. Ordinary execution never provisions or repairs. Reports bind path/instance; the read-only loader verifies identity and at least the reported call count. Six total calls remain the hard ceiling.
- **P1 slots:** fixture/metric/report v2 vary every ordered slot between A and B. Expected and counterfactual fractions are recorded per quadrant; every claimed slot must pass. Independent ignored-slot, duplicate-first and reversed-order doubles fail the four-slot gate. A passing single pair may qualify only one reference when the four-slot pair fails.
- **P1 scope:** D2 hashes its exact 140-module project-import closure, including `commit_identity.py`, `resources.py` and `paths.py`. Independent inventory equality, missing/spurious mutations and each omitted ledger dependency are tested. Sol's changed rollback guard now stales the report.
- **P2 profile/thresholds:** reports bind `mask_transport: none`; the capability factory and production route grant zero to soft-guide routes. Tolerance is at most half the minimum gray/palette and palette/palette separation (0.0905647481); margin is at least that separation (0.1811294962). Producer and consumer parse these bounds. The default tolerance is 0.08, fraction 0.6 and margin 0.4. A margin-only failure kills m12.
- **P3:** same-length raw substitution kills m15; three-attempt refusal before accounting/output/key access kills m6. Runbook states that early failure, non-square output and a failed first pair return to the user without further calls. It requires staged/target adapter settings to match except key path and reference ceiling. Runtime fixture geometry/colours are artifact-bound. The first pair now stops on metric failure. An additional installed-SDK drift regression kills the initial m18 survivor.
- **Docs/compatibility:** updated editor/config/README/N018/index, plan/status/context/notes/lessons and this audit. D1's 14-image classification is protocol-bound; D4's open rights gate is scoped to direct `project_editor_v1` callers, compatible with reviewed main `4c2a6d6`. Attempt 1 reference reports are obsolete. Earlier Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service reports remain stale. D2 alone does not change narrower SDXL/FLUX base/service scopes. Preserve old bytes; never rebind them.

All commands ran from this worktree with the supplied absolute canonical `.venv` interpreter, worktree `PYTHONPATH`, disabled user-site/bytecode, project-local TMP/TEMP/TMPDIR/mypy/Ruff caches and `HF_HUB_OFFLINE=1`. Interpreter, pip and application origins were asserted. Tested versions: Python 3.12.10, SQLite 3.49.1, google-genai 2.23.0, Pillow 12.3.0, Pydantic 2.13.5, pytest 9.1.1, Ruff 0.16.7 and mypy 2.3.1. New SQLite URI/lifecycle and profile timeout paths were exercised on test-owned stores; existing SDK/Pillow paths were exercised through labelled doubles and synthetic rasters.

Final focused command:

```powershell
& $py -m pytest -p no:cacheprovider tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_smoke.py tests/unit/test_gemini_call_ledger.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_gemini_correction_route.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_qwen21_qualification.py tests/unit/test_editor_route_profiles.py tests/unit/test_correction_production.py --basetemp=.tmp/a2-tmp/pytest-focused-freeze -q --tb=short
```

| Command / evidence | Actual result |
|---|---|
| Focused command above; `.tmp/review/pytest-focused-a2-final.log` | **367 passed, 1 skipped**, 121.40 s; Windows directory symlinks unavailable |
| D2 and scope suites, `--basetemp=.tmp/a2-tmp/pytest-sdk-scope-ledger` | **110 passed**, 83.70 s |
| `& $py -m ruff check src tests --output-format concise` | Passed; `.tmp/review/ruff-check-a2.log` |
| `& $py -m ruff format --check src tests` | Passed, 361 files; `.tmp/review/ruff-format-a2.log` |
| `& $py -m mypy --platform win32 src` | Passed, 151 source files; `.tmp/review/mypy-a2.log` |
| `& $py .tmp/review/d2_mutants_sol61_a2.py` | Control 4 passed; all four mutants killed; copied child origins asserted |
| `& $py .tmp/review/opus_mutants_a2.py` | 17 killed; m18 initially survived |
| `& $py .tmp/review/opus_mutants_a2_sdk.py` | m18 killed after SDK-drift test; final 18/18 killed, no survivors |
| `& $py .tmp/review/d2_probes_sol61_a2_legacy.py` and `opus_probes_a2_legacy.py` | Both exit 1: strict options reject free `ledger_path` and old tolerance 0.2; zero dispatches |
| `& $py .tmp/review/d2_scope_probe_sol61_a2.py` | Exit 0: copied origin asserted, `SOURCE_HASH_UNCHANGED False`, stale-report refusal |
| Scoped Git diff check, rule-file equality and candidate manifest verification | Passed; 24 files refrozen with SHA-256 |

Reviewer originals and their old result directories are preserved. Initial rerun copies change only output namespaces. The scope replay uses fresh current-schema test-owned evidence and an explicit refusal expectation. SDK supplemental rerun selects the original m18 mutation. Logs are under `.tmp/review/`; these adaptations are ignored validation artifacts. Legacy probes' early schema refusal does not claim their later statements ran; tracked current-API tests exercise every deeper finding.

| Probe / mutant | Result / killing evidence |
|---|---|
| Sol reservation bypass | Killed: six-call ledger/transport binding and adapter accounting |
| Sol SDK retry sentinel | Killed: adapter request/order/cleanup contract |
| Sol stale implementation | Killed: stale implementation report refusal |
| Sol transport-as-influence | Killed: ignored-reference metric refusal |
| Opus m1 wrong role | Killed: reference-role count |
| Opus m2 cap bypass; m4 cap seven | Killed: seventh-call refusal |
| Opus m3 ledger reuse | Killed: restart refusal |
| Opus m5 adapter retries | Killed: one-attempt adapter refusal |
| Opus m6 harness retries | Killed: refusal before ledger/output/key access |
| Opus m7 implementation; m8 settings; m9 report digest | Killed: stale/tampered report refusal |
| Opus m10 mock promotion; m11 transport influence | Killed: mock refusal / independently passing pair rule |
| Opus m12 margin removal | Killed: margin-only negative control |
| Opus m13 settings advertisement; m14 ignored ceiling | Killed: zero-evidence / lower configured cap |
| Opus m15 raw hash removal | Killed: equal-length/equal-pixel raw substitution |
| Opus m16 metric recompute; m17 diagnostics promotion | Killed: metric drift / diagnostic-only refusal |
| Opus m18 SDK version | Initially survived; supplemental SDK-drift test kills it |
| Both legacy budget probes | Refused at strict options before dispatch |
| Sol omitted-import scope probe | Changed rollback guard refused as stale |
| Current-API budget/slot/profile/threshold probes | Passed in tracked D2 tests, including deletion/replacement/reset/concurrent/exhausted budget and each ignored slot |

### Configuration audit

All named tests passed in the final focused command:

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Report path | `editor.services.<route>.gemini_reference_evidence_path` | Paired, Gemini-only, under `runs/` | C06 null; runbook binding | `test_bound_route_fields_and_production_gate` | configurable |
| Report digest | `editor.services.<route>.gemini_reference_evidence_sha256` | Exact lowercase SHA-256 | C06 null | `test_bound_route_fields_and_production_gate` | configurable |
| Project root | CLI `--project-root` | Validated loader/containment | Runbook current checkout | `test_cli_project_root_rejects_missing_root_before_provider` | configurable |
| Configured reference ceiling | `editor.gemini.max_reference_images` | 0..13; min(configured, proven) | Profiles four | `test_valid_report_gives_exercised_count_and_lower_configured_limit_wins` (0/1/2/9) | configurable |
| CLI call cap | `--max-calls` / options | Strict 4..6, remaining count wins | Runbook/default six | `test_output_ledger_and_cloud_failure_gates_precede_provider`; `test_invalid_operational_choices_fail` | configurable |
| Cloud allowance | `--allow-cloud` / options | Strict, required before execution | Runbook explicit flag | `test_cli_requires_allowance_and_refuses_seven_before_settings_load` | configurable |
| Output directory | `--output` / options | New, under `runs/`, outside ledger | Runbook matrix/diagnostics | `test_output_ledger_and_cloud_failure_gates_precede_provider` | configurable |
| Canonical ledger path | `requirement_planner.gemini_call_ledger_path` | No CLI override; fixed provisioning binding | Dev/C06; staged target unchanged | `test_restart_refuses_switched_deleted_replaced_or_reset_ledger` | configurable |
| Ledger busy timeout | `requirement_planner.gemini_ledger_busy_timeout_ms` | Existing strict 1..60000; passed to read/write connections | Dev/C06 existing settings | `test_canonical_ledger_limits_and_busy_timeout_follow_profile` (77 ms) | configurable |
| Other R2 role caps | `editor.gemini.max_calls_per_run`; `requirement_planner.gemini_planner_logical_call_limit` | Existing validated bounds; respected on same store | Dev/C06 | `test_canonical_ledger_limits_and_busy_timeout_follow_profile` (3/7) | configurable |
| Six total D2 calls / role | Decision 106; `GEMINI_REFERENCE_EVIDENCE_CALL_LIMIT` | Global harness namespace, hard six, same R2 store | All D2 modes | `test_ledger_refuses_seventh_call_and_preserves_other_role_caps`; `test_reserved_diagnostics_use_same_ledger_after_matrix_and_cannot_qualify` | safety-bound |
| Explicit provisioning / fixed namespace | CLI `--provision-ledger`; `.tmp/gemini-reference-evidence-v2/` | Separate, create-only; never implicit | Runbook no-cloud provisioning | `test_provisioning_is_explicit_create_only_and_never_a_reset`; `test_missing_provisioning_never_creates_ledger_or_output` | safety-bound |
| Instance, file identity, call witnesses, existing-only open | Provisioned binding; report ledger path/instance | Reject replacement, missing/reset store; loader count >= report | Schema 2/runbook | `test_restart_refuses_switched_deleted_replaced_or_reset_ledger` | safety-bound |
| Exclusive invocation / crash lock | Fixed accounting namespace | Exclusive creation; own lock cleanup; crash returns to user | Runbook recovery restriction | `test_concurrent_invocation_is_refused_without_an_extra_dispatch` | safety-bound |
| One attempt | `correction.cloud_budget.max_safe_transport_attempts` | Required 1 before ledger/output/key | C06/staged target 1 | `test_three_attempt_profile_is_refused_before_ledger_output_or_key_access`; `test_transport_failure_stops_without_retry_and_does_not_qualify` | safety-bound |
| RGB tolerance | CLI/options `color_distance` | >0, <=0.0905647481 | Default/runbook 0.08 | `test_nondefault_color_distance_changes_the_observed_fraction` (0.05/0.08); `test_loader_refuses_operator_weakened_thresholds` | configurable |
| Required fraction | CLI/options `minimum_fraction` | >0.5, <=1 | Default/runbook 0.6 | `test_output_ledger_and_cloud_failure_gates_precede_provider` (0.7); `test_invalid_operational_choices_fail` | configurable |
| A/B margin | CLI/options `minimum_ab_margin` | >=0.1811294962, <=1 | Default/runbook 0.4 | `test_margin_alone_rejects_otherwise_matching_pair`; `test_loader_refuses_operator_weakened_thresholds`; 0.6 override | configurable |
| Fixture-derived threshold bounds | `MAX_COLOR_DISTANCE`, `MIN_AB_MARGIN` | Computed from swatches/gray; reparsed by loader | Versioned fixture/metric v2 | `test_loader_refuses_operator_weakened_thresholds` | safety-bound |
| Diagnostics / reasons | CLI/options `diagnostic_only`, `diagnostics` | Known case, bounded nonblank reason, at most two, no capability | Runbook reserve commands | `test_six_calls_require_recorded_diagnostic_reasons_and_close_clients`; `test_reserved_diagnostics_use_same_ledger_after_matrix_and_cannot_qualify` | configurable |
| Zero/proven count and each slot | Capability gate / report | Both pairs, every claimed slot; one if only single proven | Checked-in bindings null | `test_every_claimed_slot_requires_its_own_counterfactual`; `test_only_passing_exercised_pair_grants_its_count`; `test_no_report_means_no_references` | safety-bound |
| Exercised mask profile | Existing `editor.services.<route>.gemini_mask_transport`; report `mask_transport` | Only matching profile receives references | Harness none; C06 instruction-only | `test_mask_profile_is_bound_in_discovery_and_production`; `test_bound_route_fields_and_production_gate` soft-route override | safety-bound |
| Fixture geometry, colours, quadrant/ROI and RGB metric | `gemini-reference-quadrants-v2`, `rgb-palette-fraction-v2` | Regenerated bytes; all slots changed; metric recomputed | Runbook 256-square palette/ROI | `test_no_report_means_no_references`; `test_every_claimed_slot_requires_its_own_counterfactual`; metric tamper test | artifact-bound |
| Schema/IDs/fixed filenames/digest lengths | Strict report/call models, schema 2; ledger schema 4 | Extra fields, duplicates, nonfinite/unknown identities refused | Runbook/report | `test_duplicate_or_nonfinite_report_json_is_refused`; `test_other_model_stale_and_inconsistent_reports_are_refused` | protocol-bound |
| Model/runtime/SDK/import inventory | Existing pinned Gemini identity; `IMPLEMENTATION_FILES` | Exact current model/runtime/version, 140-file closure | Existing profiles; independent scope inventory | `test_installed_sdk_drift_is_refused`; `test_top_scope_equals_full_project_import_closure`; `test_d2_inventory_rejects_each_missing_ledger_dependency` | artifact-bound |
| Existing adapter content settings / resource/deadline choices | Existing `editor.gemini` mapper/profile | Content hash excludes only key path/reference ceiling | Staged target equals route | `test_settings_staleness_is_refused`; existing editor override contracts | configurable |
| Parser/byte/pixel bounds | `_MAX_REPORT_BYTES`; existing adapter limits | Bounded read/decode; square minimum | Existing profiles, 1 MiB parser | `test_tampered_report_input_candidate_request_and_metric_are_refused`; editor byte/pixel tests | safety-bound |
| Cleanup, early stop, raw retention | Existing adapter lifecycle; harness pair gate | Cold clients close; first failure/pair stops; no postprocessing | Runbook early-return rule | `test_ignored_references_cannot_pass_color_metric`; `test_cleanup_failure_retains_raw_candidate_and_never_qualifies`; `test_same_length_candidate_swap_is_refused_even_when_metrics_are_identical` | safety-bound |
| Provider total image ceiling | Existing `GEMINI_FLASH_LITE_MAX_INPUT_IMAGES` | SOURCE/guide/references <=14; unchanged behavior | D1 profiles/rules | `test_reference_ceiling_follows_the_documented_input_image_limit`; `test_source_guide_and_references_share_the_input_image_limit` | protocol-bound |

No new deployment model, endpoint, device/GPU, dtype, inference, resource or lifecycle default was introduced. Error messages, enums, SQL schema/URI modes, hash formatting and report identity labels are protocol-bound; fixed accounting ownership/namespace and parser/admission limits are safety-bound; fixture colour/geometry/ROI and metric constants are artifact-bound. Synthetic response doubles are test-only. No retained runtime literal is unclassified.

**not_run:** full suite (explicitly prohibited because ignored artifacts are absent), Linux/CI, cloud/GPU/CPU model inference, live influence, visual/human review, quality/performance, qualification refresh, fresh independent Attempt 2 reviews and Git delivery. No provider calls, internet, installs, GPU work, canonical project ledger access or credential-content access occurred. All started command/test children completed; no service or worker was left running.

## Attempt 2 handoff (historical)

**Current status:** REVIEWING — author repair complete; fresh same/cross-family acceptance and PM integration remain pending.

**What was already done:** all requested P1/P2/P3 repairs, focused/static checks, 22 killed reviewer mutants, refused legacy budget probes, fresh stale-scope proof, documentation and row-by-row audit. The 24-file candidate is refrozen in `.tmp/review/candidate-manifest.json`; Attempt 1 manifest is preserved separately. Branch `codex/d2-gemini-refs-20261001`, HEAD/base `0cd0099f296e0119cf1ae40ef6b4d9c085bf2f4c`; no commit, push, stash or merge.

**What the next agent must do:** verify frozen hashes and obtain fresh independent reviews; PM integrates with `4c2a6d6`, resolves canonical full-suite prerequisites and runs full/CI gates. Freeze all source before separately authorized first provisioning and at most six live calls, reconcile D2 spending in R2's 50-call allocation, record agent visual review, bind only proven count/profile and requalify stale evidence. No unresolved author-known P1/P2 remains; live semantics and release acceptance are untested.

**What must not be repeated:** no alternate/reset ledger, automatic retry or spending after early failure; no four-slot claim from unchanged slots, soft-guide promotion from instruction-only evidence, weak operator thresholds, stale report rebinding, transport/CPU-as-influence claim, credential inspection, full-suite run in this worktree or Git publication. Crashed provisioning/accounting requires returning to the user; never silently delete locks or witnesses to recover budget.

## Attempt 8 task brief

- **Task name:** D2 Attempt 8, narrow primary-failure preservation.
- **Responsible role:** tier-4 implementer for Claude PM.
- **Task difficulty and assigned model:** Codex, gpt-6-astra, hard (narrow).
- **Reasoning effort and reason:** high; evidence binding and a paid Gemini budget.
- **Preloaded skills:** repository config-audit and handoff-report read explicitly.
- **Objective:** fix Sol N2/N3 and N1 wording; implement small Opus P3-2 loader refusal.
- **Current status:** IMPLEMENTING.
- **What was already done:** verified all 24 Attempt 7 hashes and preserved its manifest.
- **Scope and affected files:** D2 harness/tests, editors runbook, N018/index, task/plan/status/context/lessons and implementation notes. Shared gemini_smoke.py stays unchanged.
- **Expected output:** tracked regressions, bounded validation, refrozen manifest and handoff.
- **Acceptance criteria:** primary identity preserved under secondary BaseException, owned read drained, null unavailable counts, attempted record write, retained lock on unlink failure, exact SQLite sidecar contract; prescribed checks and mutant results.
- **Constraints and security cautions:** no provider, network, installs, GPU, canonical ledger/root temporary storage or real credentials; two pytest processes maximum; no Git mutation; remove owned temporary trees.
- **What must not be repeated:** masking primary failures, claiming SQL read-only means no filesystem writes, budget recovery/reset/retry or stale evidence rebinding.

### Attempt 8 Configuration impact (before runtime edits)

No model/provider/endpoint, device/GPU/dtype, resource/concurrency/batch, geometry/inference/seed, retry/deadline, cache/output setting, profile, CLI, ledger schema or budget changes. Existing validated GeminiReferenceOptions output_directory and resolved project paths remain authoritative; existing profiles are unchanged. Exception teardown is safety-bound: wait for owned count work, contain secondary BaseException, attempt failure.json, retain the primary exception. A secondary cancellation is explicitly chained to that primary; the task cancellation request is never cleared (no uncancel), although a task ending with a non-cancellation primary is faulted rather than Task.cancelled(). Lock cleanup is single-attempt; a secondary unlink failure is noted on the primary and the lock is retained; without a primary it propagates. D2 loader refusal for a sibling failure.json is safety-bound. Filenames, field names, stage labels and diagnostics are protocol-bound. No new user-controlled operational literal is introduced. Opus P3-3 re-binding after open is deferred as a residual outside this narrow fix.

## Attempt 8 completion report

### Change per item

- **Sol N2:** `_record_spent_failure` owns and drains a shielded count task with `wait_non_abandonable_task` from `resources.py`. It contains secondary `BaseException` during count/witness reads and record writes. Unavailable reads serialize as null; every read failure still reaches the write attempt. Both call-loop and report handlers re-raise the exact primary exception. Secondary cancellation is explicitly chained to it, without `uncancel` or replacing the primary. `Task.cancelling()` retains delivered requests; an ordinary primary faults the task rather than producing `Task.cancelled()`. Tests exercise repeated cancellation during a real thread-backed ledger read, ordinary/BaseException/cancellation failures at all three stages, and failed writes.
- **Sol N3:** outer lock unlink is single-attempt. A cleanup error during an active primary adds a note naming the retained invocation.lock and user-directed recovery, then the primary propagates. Without a primary the cleanup error propagates. Tests cover both paths, primary cancellation, retained failure.json, exactly one unlink attempt and restart refusal with no extra dispatch.
- **Sol N1 / Opus P3-1:** comment, refusal texts and runbook now promise no accounting rows or tokens were written; SQLite mode=ro may create WAL/SHM sidecars. A tracked real-SQLite test checks initially absent sidecars, their appearance, unchanged main bytes and unchanged metadata/tokens/reservations. No immutable=1.
- **Opus P3-2:** the D2 loader refuses a report directory containing failure.json. A test writes a complete report then injects an fsync/close-like failure, retains both artifacts and verifies refusal. Shared gemini_smoke.py is unchanged.
- **Residual Opus P3-3:** no re-binding after the wider preflight window. Replacement with an identical-instance/count copy remains outside the stated administrator trust boundary; no new assurance is claimed.

### Commands and results

Environment is `.tmp/review/a8_env.ps1`: canonical `.venv` read-only; worktree source; no user site/bytecode; offline model flags; TMP/TEMP/TMPDIR=.tmp/a8-tmp and MYPY_CACHE_DIR=.tmp/mypy-a8. `a8_edit.py` first asserted interpreter and application origin, all 24 A7 hashes, AGENTS/CLAUDE byte identity and the A7 manifest digest before preserving it. No dependency or external-library API was introduced; Python 3.12 asyncio Task/shield/cancellation uses the existing tested resources.py helper and SQLite uses the installed implementation.

The eleven-file suite runs byte-verified copies of tracked tests to keep all fixture outputs disposable. `a8_guard.py` checks source origins, blocks non-loopback network, all `.secrets` filesystem access and canonical-root temporary storage, and permits writes only in the owned review/a8-tmp areas. Copied-source mutants assert each child import origin through the same guard. All tests are CPU unit/mock contracts, not model inference.

| Command | Result / evidence |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_gemini_reference_smoke.py -k 'failure_recorder or invocation_unlink or read_only_snapshot_can or loader_refuses_completed' --basetemp=.tmp/a8-tmp/pytest-new-fixed -q --tb=short` | 15 passed, 205 deselected; a8-new-tests.log |
| `& .tmp/review/a8_focused.ps1` | 537 passed, 1 Windows symlink skip, 271.99 s; a8-focused.log; forbidden_hits=[] |
| `& $py -m ruff check @files --no-cache --output-format concise` | All checks passed on the 12 manifest Python files; a8-ruff-check-final.log |
| `& $py -m ruff format --check @files --no-cache` | 12 already formatted; a8-ruff-format-final.log |
| `& $py -m mypy --platform win32 src` | Passed, 151 source files; a8-mypy-final.log |
| `& $py .tmp/review/a8_mutants.py a7 --parallel 2` | 65 entries: 46 killed, 2 documented equivalents survived, 17 old anchors invalid; all 17 re-expressed and killed (a8-a7-replay.log, a8-anchor-mutants.log) |
| `& $py .tmp/review/a8_mutants.py a8 --parallel 2` | 13/13 killed; unmodified control 15 passed; a8-new-mutants.log and a8-a8-mutant-logs/a8-control.log |
| `& $py -m image_correction.gemini_reference_smoke --host-check` once | provider_calls=0; comparison_sha256=eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798; a8-host-check-win32.json |

The focused script selects test_gemini_reference_smoke, test_gemini_editor, test_gemini_smoke, test_gemini_call_ledger, test_evidence_hash_scopes, test_gemini_correction_route, test_images_edit_served_evidence, test_qwen21_qualification, test_editor_route_profiles, test_correction_production and test_noncomposable_profiles. Exact invocation: `& $py -m pytest -p no:cacheprovider -p a8_guard -o "pythonpath=$wt/src" @nodes --basetemp=.tmp/review/a8-focused-bt -q --tb=short`, where @nodes names those eleven files under `.tmp/review/a8-suite/tests/unit/`.

The A7 runner is imported and its unchanged main executes all original groups with argv `--parallel 2`; only run_one and output destinations are wrapped to preserve earlier A7 logs and isolate test roots. The initial new-test run was 14 passed/1 failed because it incorrectly required the same CancelledError object across asyncio.shield; the corrected test verifies cancellation type and retained task requests. The first guarded suite launch stopped before collection because its inherited guard excluded a8-tmp; the guard was corrected for that exact authorized path. Initial Ruff findings (import order, long messages, regex and accidental temporary CRLF conversion) were corrected; final runtime/test line endings are LF as required by the existing profile and A7 Ruff evidence. Formatting after the focused run did not change behavior. Logs retain failures rather than counting them as passes.

### Attempt 8 Configuration audit

| Operational value or behavior | Configuration path / source of truth | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Owned count read drains before failure-record return, including repeated cancellation | Existing resources.wait_non_abandonable_task; D2 recorder | Real thread remains owned until released; no abandoned task | docs/editors.md D2 semantics; no new setting | test_failure_recorder_drains_count_on_repeated_cancellation | safety-bound |
| Primary exception identity and secondary cancellation chaining in both post-spend handlers | D2 loop/report exception handlers | Exact primary re-raised; CancelledError chained; no uncancel | Runbook; no new setting | test_failure_recorder_drains_count_on_repeated_cancellation; test_failure_recorder_secondary_failures_keep_primary; existing call-loop/report failure parametrization | safety-bound |
| Null unavailable ledger count and witness list; still attempt record write | D2 _record_spent_failure | Ordinary and BaseException read failures serialized as null | Existing failure.json protocol | test_failure_recorder_secondary_failures_keep_primary[count,witness] across ordinary/base/cancel | safety-bound |
| Failure-record filename and fields/reasons; False and null encodings | Existing failure.json, test/passed/ledger_used_before/ledger_used/witnessed_dispatch_numbers/completed_case_ids/reason | Existing payload retained; record-write failure cannot replace primary | Existing D2 report directory from validated output_directory | test_failure_recorder_secondary_failures_keep_primary[write]; existing exact-payload test | protocol-bound |
| Single-attempt lock teardown; active primary preserved, no-primary cleanup surfaced | D2 _invocation_lock; existing invocation.lock | Retained lock; no retry/reset/recovery; restart refused | Runbook recovery instruction | test_invocation_unlink_failure_preserves_primary_or_surfaces[True,False]; test_invocation_unlink_failure_preserves_primary_cancellation | safety-bound |
| Lock cleanup note and recovery label, exception type name | BaseException.add_note; retained invocation.lock diagnostic | Note present on exact primary; no raw secondary message logged | Runbook | same lock tests assert retained-lock note | protocol-bound |
| SQL read-only snapshot keeps rows/tokens; may create WAL/SHM sidecars | Existing SQLite mode=ro in _binding; unchanged busy timeout/profile | Main bytes and accounting rows unchanged; sidecars observable | Runbook/N018; existing profiles unchanged | test_read_only_snapshot_can_create_sidecars_without_accounting_writes; existing seven-kind preflight refusal row snapshot | safety-bound |
| Refusal text says no accounting rows or tokens were written | Existing D2 preflight messages | Corrected exact claim; no file-write-free assertion | Runbook/N018 | existing codec and seven-kind preflight refusal tests with corrected message | protocol-bound |
| D2 report refused if failure.json coexists | load_gemini_reference_evidence; resolved existing runs path | Refusal before evidence promotion | Runbook, no new setting | test_loader_refuses_completed_report_with_failure_record | safety-bound |
| Coexisting-artifact refusal text and failure.json filename | D2 loader diagnostic | Exact refusal reason | Runbook | same loader test | protocol-bound |
| Synthetic failure kinds/stages, thread guard 10 seconds, two cancels, five spent mock calls, null expectations | Tracked tests only | Events control ordering; finite thread guard; no provider | Test doubles only | 15 new passing cases | test-only |

No new configurable or artifact-bound operational value was introduced; none is an unclassified defect. Existing output path, provider/model/profile, concurrency, timeout and budget validators are unchanged. All added runtime strings are the listed diagnostics, existing protocol keys or docstrings; Control-flow None sentinels for primary/cancellation ownership are safety-bound; serialized unavailable accounting nulls and passed=False are protocol-bound. A7 Q:205 and Q:206 retain explicit correction notes rather than retroactive success claims.

### not_run and limitations

Full suite, broad historical replays beyond the requested A7 set, Linux/CI/H200, providers/cloud/paid calls, GPU/model inference, internet/install, live reference influence, visual/human acceptance, quality/performance, integration and evidence requalification, fresh independent Attempt 8 reviews, commit/push/stash/merge: **not_run**. The six-call allowance is unspent by this work; the canonical ledger was not inspected. A host fingerprint is a prerequisite sample, not universal codec equivalence. This source change stales prior D2 evidence; no rebinding. Shared gemini_smoke.py and AGENTS/CLAUDE are unchanged.

### Attempt 8 handoff

**Current status:** REVIEWING; implementation and scoped validation complete, pending independent Attempt 8 review and PM integration.

**What was already done:** narrow N2/N3/N1/P3-2 implementation, tracked regressions, corrected A7 audit and docs, eleven-file CPU suite/static checks and unchanged host comparison. All 76 non-equivalent original/adapted/new mutation checks killed; two historical equivalents explicitly retained. The preserved Attempt 7 manifest is unchanged. The new freeze lists all 24 candidate paths and every Attempt 8 changed path.

**What the next agent must do:** PM verifies the new freeze, obtains fresh independent review and dispositions P3-3; integration/CI and separately authorized live qualification remain separate gates. Keep the six-call budget closed until then.

**What must not be repeated:** no primary-error masking, cancellation clearing, immutable live-ledger reads, automatic lock recovery/retry/reset, canonical storage/credential access, provider calls, stale-evidence rebinding, excess pytest parallelism or Git delivery from this worktree.

Cleanup and freeze: Owned a8-tmp, mypy-a8, a8-suite, a8-focused-bt and a8-a7/a8/anchors-mutant-copies are deleted by a8_cleanup.ps1 before handoff, including their nested basetemps and .tmp/tests. Only small logs/scripts remain. The large initial formatter diff is removed; its findings remain recorded. Exact deletion verification is a8-cleanup.log. candidate-manifest.json is refrozen after cleanup; no listed file is under a deleted directory. Branch codex/d2-gemini-refs-20261001, HEAD/base 0cd0099f296e0119cf1ae40ef6b4d9c085bf2f4c; no commit, push, stash or merge.

### Attempt 8 mutant table

| Mutant | Actual result |
|---|---|
| `[reviewer] v1-validator-drops-comparison-check` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_per_slot_comparisons_witnesses_and_attribution_are_bound[comparison-flag]'] |
| `[reviewer] v1b-n5-plus-v1` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_per_slot_comparisons_witnesses_and_attribution_are_bound[comparison-flag]'] |
| `[reviewer] v2-loader-drops-ledger-path` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_report_naming_another_ledger_path_is_refused_with_the_same_instance_and_rows'] |
| `[reviewer] v3-loader-drops-witness-digest` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_portable_check_needs_the_instance_and_count_but_not_the_namespace'] |
| `[reviewer] v4-witness-number-off-by-one` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_valid_report_gives_exercised_count_and_lower_configured_limit_wins'] |
| `[reviewer] v6-attribution-ignores-source-instruction` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_attribution_needs_the_same_source_instruction_and_exactly_the_own_reference'] |
| `[reviewer] v8-preflight-first-request-only` | INVALID anchors=[0] |
| `[reviewer] v10-binding-ignores-instance` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_binding_refuses_each_tampered_field[ledger_instance_id-00000000000000000000000000000000]'] |
| `[reviewer] v12-restart-ignores-witnesses` | SURVIVED; [] |
| `[reviewer] sol-premature-provision-namespace` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance'] |
| `[reviewer] sol-release-lock-before-work` | INVALID anchors=[0] |
| `[opus-own] o1-intervention-order-not-nonce-derived` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation'] |
| `[opus-own] o2-palette-entropy-one-hex-digit` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation'] |
| `[opus-own] o3-loader-row-membership-ignores-sequence` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[swapped-ids-True]'] |
| `[opus-own] o4-loader-checks-baseline-row-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count[swapped-ids-True]'] |
| `[opus-own] o5-preflight-client-without-http-options` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_valid_report_gives_exercised_count_and_lower_configured_limit_wins'] |
| `[opus-own] o6-client-preflight-failure-swallowed` | INVALID anchors=[0] |
| `[opus-own] o7-witness-accepts-unclaimed-reservation` | SURVIVED; [] |
| `[sol-lock] sol-own-remove-lock-read-slice` | INVALID anchors=[0] |
| `[sol-lock] a5-lock-restore-a4-slice-after-full-read` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[sol-lock] a5-lock-full-read-without-slice` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[sol-lock] a5-lock-unbounded-stream-read` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[sol-lock] a5-lock-oversize-check-dropped` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[a5] a5-probe-cleanup-skipped` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend[1]'] |
| `[a5] a5-probe-retained-path-not-named` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend[always]'] |
| `[a5] a5-schema-accepts-4` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_other_model_stale_and_inconsistent_reports_are_refused[schema_version-4]'] |
| `[a5] a5-codec-identity-not-recorded` | INVALID anchors=[0] |
| `[a5] a5-codec-drift-never-named` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_codec_drift_refusal_names_a_differing_image_codec_identity[True-png-encoder]'] |
| `[a5] a5-codec-identity-is-a-gate` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_report_records_image_codec_identity_as_provenance_not_a_gate'] |
| `[a5] a5-host-check-drops-a-swatch` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_host_check_prints_a_zero_cost_cross_host_fingerprint'] |
| `[a5] a5-host-check-without-noise` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_host_check_prints_a_zero_cost_cross_host_fingerprint'] |
| `[a5] a5-host-check-accepts-other-options` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_host_check_refuses_any_other_option[extra0]'] |
| `[opus5-own] opus5-probe-collision-cleaned` | INVALID anchors=[0] |
| `[opus5-own] opus5-codec-drift-accepts-metric-change` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_codec_drift_refusal_names_a_differing_image_codec_identity[True-jpeg-decoder]'] |
| `[opus5-own] opus5-schema-codecs-optional` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_missing_null_or_incomplete_codec_provenance_is_refused'] |
| `[opus5-own] opus5-lock-oversize-deletes-lock` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[opus5-own] opus5-probe-retry-removes-binding` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_unwritable_accounting_directory_is_refused_before_any_state'] |
| `[opus5-own] opus5-host-check-prefix-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_host_check_refuses_any_other_option[extra0]'] |
| `[opus5-own] opus5-drift-note-compares-pillow-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_codec_drift_refusal_names_a_differing_image_codec_identity[True-png-encoder]'] |
| `[a6] a6-codec-identity-built-after-spend` | INVALID anchors=[0] |
| `[a6] a6-report-rebuilds-codec-identity` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation]'] |
| `[a6] a6-codec-preflight-error-escapes-untyped` | INVALID anchors=[0] |
| `[a6] a6-drift-note-unguarded` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_drift_note_failure_keeps_the_precise_refusal[validation-png-encoder]'] |
| `[a6] a6-codec-identity-not-recorded` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_report_records_image_codec_identity_as_provenance_not_a_gate'] |
| `[v8-a7] v8-preflight-first-request-only-a7` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_preflight_admits_every_scheduled_request_and_not_only_the_first'] |
| `[opus6] opus6-codec-preflight-after-client` | INVALID anchors=[0] |
| `[opus6] opus6-codec-preflight-after-output` | INVALID anchors=[0] |
| `[opus6] opus6-codec-preflight-narrow-except` | INVALID anchors=[0] |
| `[opus6] opus6-drift-guard-silent` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_drift_note_failure_keeps_the_precise_refusal[validation-png-encoder]'] |
| `[opus6] opus6-codec-preflight-matrix-only` | INVALID anchors=[0] |
| `[sol6] sol-a6-preflight-catches-valueerror-only` | INVALID anchors=[0] |
| `[sol6] sol-a6-drift-catches-valueerror-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_drift_note_failure_keeps_the_precise_refusal[runtime-png-encoder]'] |
| `[sol6] sol-a6-report-clones-preflight-identity` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation]'] |
| `[a7] a7-ledger-opened-before-preflight` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation]'] |
| `[a7] a7-ledger-opened-before-codec` | INVALID anchors=[0] |
| `[a7] a7-ledger-opened-before-probe` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[probe]'] |
| `[a7] a7-snapshot-recheck-dropped` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation'] |
| `[a7] a7-restart-snapshot-reports-zero` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify'] |
| `[a7] a7-report-rehashes-implementation` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_report_binds_the_implementation_hash_taken_in_preflight'] |
| `[a7] a7-report-rehashes-config` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_report_binds_the_implementation_hash_taken_in_preflight'] |
| `[a7] a7-hash-preflight-error-escapes` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[implementation]'] |
| `[a7] a7-report-failure-not-recorded` | INVALID anchors=[0] |
| `[a7] a7-loop-failure-not-recorded` | INVALID anchors=[0] |
| `[a7] a7-failure-record-unguarded` | INVALID anchors=[0] |
| `[a7] a7-failure-record-omits-ledger-count` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[call-loop]'] |
| `[anchors] v8-preflight-first-request-only-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_preflight_admits_every_scheduled_request_and_not_only_the_first'] |
| `[anchors] sol-release-lock-before-work-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_concurrent_invocation_is_refused_without_an_extra_dispatch'] |
| `[anchors] o6-client-preflight-failure-swallowed-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[client]'] |
| `[anchors] sol-own-remove-lock-read-slice-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_oversized_lock_record_is_read_bounded_and_never_a_live_owner'] |
| `[anchors] a5-codec-identity-not-recorded-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation]'] |
| `[anchors] opus5-probe-collision-cleaned-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_exclusive_create_probe_collision_never_removes_the_existing_file'] |
| `[anchors] a6-codec-identity-built-after-spend-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] a6-codec-preflight-error-escapes-untyped-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] opus6-codec-preflight-after-client-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invalid_codec_identity_is_refused_in_preflight_without_any_spend[validation]'] |
| `[anchors] opus6-codec-preflight-after-output-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] opus6-codec-preflight-narrow-except-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] opus6-codec-preflight-matrix-only-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] sol-a6-preflight-catches-valueerror-only-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] a7-ledger-opened-before-codec-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched[codec]'] |
| `[anchors] a7-report-failure-not-recorded-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[report-computation]'] |
| `[anchors] a7-loop-failure-not-recorded-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[call-loop]'] |
| `[anchors] a7-failure-record-unguarded-a8-anchor` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[report-and-record-write]'] |
| `[control] a8-control` | SURVIVED; [] |
| `[a8] a8-count-exception-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_secondary_failures_keep_primary[base-count]'] |
| `[a8] a8-witness-exception-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_secondary_failures_keep_primary[base-witness]'] |
| `[a8] a8-write-exception-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_secondary_failures_keep_primary[base-write]'] |
| `[a8] a8-report-drop-reraise` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_secondary_failures_keep_primary[ordinary-count]'] |
| `[a8] a8-loop-drop-reraise` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart[call-loop]'] |
| `[a8] a8-cancellation-chain-dropped` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_drains_count_on_repeated_cancellation'] |
| `[a8] a8-owned-read-abandoned` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_failure_recorder_drains_count_on_repeated_cancellation'] |
| `[a8] a8-unconditional-unlink` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invocation_unlink_failure_preserves_primary_or_surfaces[True]'] |
| `[a8] a8-lock-catches-exception-only` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invocation_unlink_failure_preserves_primary_cancellation'] |
| `[a8] a8-lock-cleanup-silenced` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invocation_unlink_failure_preserves_primary_or_surfaces[False]'] |
| `[a8] a8-lock-note-dropped` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_invocation_unlink_failure_preserves_primary_or_surfaces[True]'] |
| `[a8] a8-loader-failure-ignored` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_loader_refuses_completed_report_with_failure_record'] |
| `[a8] a8-immutable-snapshot` | KILLED; ['FAILED tests/unit/test_gemini_reference_smoke.py::test_read_only_snapshot_can_create_sidecars_without_accounting_writes'] |

The two survivors are the previously documented equivalents: v12 removes a restart witness check already enforced by _binding; o7 permits an unclaimed reservation in the hook although that hook only runs after the transport claim. Neither introduces reachable admitted behavior. All 17 original invalid anchors were separately re-expressed against current code and killed with tracked guard-specific tests (`a8_mutants.py anchors --parallel 2`); invalid anchors themselves are not counted as kills. The control's SURVIVED label means the unmodified candidate passed all 15 new cases. The new 13 mutants cover narrow Exception catches in count/witness/write, missing loop/report re-raises, lost cancellation chaining, abandoned owned work, unconditional unlink, Exception-only lock capture, silent no-primary cleanup, missing lock note, ignored failure marker and immutable SQLite reads. All child source-origin/isolation guards passed. Per-mutant logs remain in the three a8-*-mutant-logs directories; disposable copies are deleted.

## Two-reference experiment revision (user decision 114 item 5, 2026-10-02)

### Task brief

- **Task name:** R2-D2 two-reference experiment revision (CPU only).
- **Responsible role:** AI Engineer (code); the PM runs the live calls afterwards.
- **Host, model and tier:** Codex CLI, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2 attempt 1. Difficulty moderately hard. Effort high, because the change touches evidence binding and decides what a cloud call may claim. Reviews: a fresh GPT-6.1 Sol and a fresh Opus 5.5 (high-risk: evidence binding). Skills: `config-audit`, `handoff-report`.
- **Objective:** let the PM spend at most 2 more Gemini calls on the experiment the user chose after N051: a diagonal two-reference baseline, then one pre-registered intervention. The current runner cannot do this: it refuses a matrix restart and only allows one diagnostic after a completed five-call matrix.
- **Context:** N051 found a spatial-assignment failure at four references (ref 1 correct, refs 2 and 3 one quadrant late, top-right untouched, ref 4 absent). The adapter and fixture are not at fault. The four-reference baseline is never repeated.
- **Required behaviour:**
  1. A new pre-registered experiment mode in the existing `gemini_reference_smoke.py` (no new module). Two references in the diagonal quadrants: reference 1 controls top-left, reference 2 controls bottom-right. The top-right and bottom-left quadrants must stay source gray.
  2. Exactly two cases, in this order: `baseline`, then `slot-2` (replaces only reference 2 with its nonce-derived intervention colour; source, instruction and reference 1 fixed). PM decision: slot 2 is pre-registered because N051 showed reference 1 already lands correctly, so the open question is the second binding.
  3. A hard cap of 2 calls for this mode, counted on the canonical durable ledger with no automatic retry. A failed baseline stops the run (the intervention is not sent). Its own create-only accounting namespace, so the earlier four-reference binding and witnesses stay untouched and are never reset.
  4. New fixture and metric identities (for example `gemini-reference-diagonal-two-v1`) and a report schema version that the four-reference loader cannot confuse with a qualification matrix. The metric checks each controlled quadrant for its reference colour, and each uncontrolled quadrant for source gray, with the existing palette-distance and fraction thresholds.
  5. **Capability (PM decision, conservative, pending user review):** the two-call experiment never qualifies a route. `load_gemini_reference_evidence` and every route binding refuse it, and Gemini keeps `reference_support=none` / 0 references. The report states `qualifies_route: false` and the experiment's pass or fail. Whether a pass may later lead to a three-reference step or a two-reference capability is the user's decision.
  6. Reuse the existing zero-cost preflight, codec identity, implementation/config hashing, invocation lock, witness and post-spend failure recording. Do not weaken any existing four-reference check.
- **Out of scope:** any live call; changing `editor.gemini.max_reference_images` or any profile; the adapter's label wording; `thinking_level`; new modules.
- **Acceptance criteria:** CPU tests with labelled test doubles cover: the two-case order; the cap (a third call is refused); a failed baseline stops before the intervention; the uncontrolled quadrants are checked; the experiment report is refused as qualification evidence and as a route binding; the four-reference namespace and witnesses are untouched; the existing D2 tests still pass. 3-8 targeted copied-source mutants on the changed lines are killed.

### Configuration impact (before runtime edits)

- `GeminiReferenceOptions` / CLI: a new explicit experiment selector (for example `--experiment diagonal-two`) with its own `max_calls` bound 1..2 (default 2); existing `--allow-cloud`, `--output`, `--color-distance`, `--minimum-fraction` and their bounds apply unchanged. Diagnostics are not available in this mode. Each value is validated and override- or failure-tested.
- New create-only accounting namespace under `.tmp/` with a fixed safety-bound name; provisioning stays explicit.
- Fixture, metric and schema identities are artifact-bound constants.
- No YAML key, profile, route-evidence field, model, endpoint, transport, timeout, resource or lifecycle change. `max_reference_images` stays 4 in every profile; the canonical ledger path is unchanged.

## Attempt 1 (two-reference experiment)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R2-D2 diagonal-two experiment revision.
- **Responsible role:** implementer; Codex CLI, GPT-6.1 Sol, tier 2 attempt 1, high effort for evidence binding.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** baseline then slot-2, at most two canonical-ledger calls, never route qualification.
- **Current status:** IMPLEMENTING.
- **What was already done:** specification and N051 inspected; canonical read-only venv and worktree import origin confirmed.
- **Scope and affected files:** existing reference smoke module and tests, evidence-scope checks, task/plan/status/context, editor docs and N051/index.
- **Expected output:** uncommitted reviewed CPU candidate, manifest and durable handoff.
- **Acceptance criteria:** all six required behaviours and CPU acceptance criteria in the final specification above.
- **Constraints and security cautions:** no network/client/provider, secrets inspection, live evidence access, profiles, new Python module, commit/push or full suite.
- **What must not be repeated:** four-reference baseline, broad mutation replays, parallel pytest, prior live provisioning.

### Configuration impact (completed before runtime edits)

`GeminiReferenceOptions` gains explicit `experiment=diagonal-two`; absent selector preserves the four-reference path. CLI defaults the selected experiment to two calls; schema enforces 1..2 versus the original 5..6. Existing cloud/output/distance/fraction/margin validations are retained and tested in experiment mode. Diagnostics are forbidden. A separate fixed safety-bound `.tmp/gemini-reference-diagonal-two-v1` namespace is explicitly provisioned against the unchanged canonical ledger identity, historical count and rows. New fixture/metric/schema identities are artifact-bound. Model/provider/endpoint/device/resources/concurrency/transport/timeout/lifecycle settings, YAML profiles and `max_reference_images` are unchanged because this is a bounded diagnostic over the existing adapter.

### Implementation plan

1. Extend options, fixture and quadrant metric within the existing module; preserve byte-identical four-reference requests.
2. Add a distinct non-qualifying experiment report and two-reference call validation; reject the selector in qualification schemas.
3. Extend create-only provisioning/binding to capture the historical ledger offset and rows in the experiment namespace; use existing lock, zero-cost preflight, witnesses and failure recording.
4. Add isolated labelled-double tests for order, one-call override, third-call/restart refusal, baseline/gray failure, route refusal, namespace integrity and pre/post-spend failures.
5. Search cross-file consumers, run bounded serial focused tests, static checks and 3-8 focused copied-source mutants with import-origin assertions.
6. Self-review every criterion and configuration row; update docs once, freeze manifest, remove owned scratch, hand off for independent review and PM-only live execution.

### Completion report

**Work completed:** diagonal-two selection, two-reference fixture, gray-preservation metric,
separate schema 6 experiment report, offset/history-bound create-only accounting and
canonical-ledger grant, and isolated no-network regressions in the existing smoke module
and test file. No new runtime module or library API/dependency was introduced. The
existing SDK adapter/preflight contracts were inspected and reused without modification.
README, editor documentation and N051/index now state that the experiment never qualifies
a route. Plan/status/context and implementation notes preserve continuation state.

**Result and evidence:** READY for independent CPU/source review; not live or release
acceptance. All 344 existing focused cases passed in the combined run. One new test used
the wrong witness hash convention; the assertion was corrected to canonical JSON and all
37 experiment/self-review cases passed in the delta run. Final collection confirms 381
unique cases across the five selected files. Initial development runs are retained
truthfully: new-tests.log 15 failed/14 passed (8-pixel inherited double fixture),
new-tests-2.log 10 failed/19 passed (equal-nonce request-ID collision), new-tests-3.log
2 failed/27 passed (double lifecycle/API assertion mistakes). These are superseded by
focused-1.log plus delta-1.log, not counted as final passing evidence.

**Important changes and reasons:** the experiment request prefix is distinct even at an
equal nonce. Full four-slot nonce palettes remain provenance, but only the first two are
uploaded. Gray is expected in uncontrolled ROIs; vetted non-gray colors are their
counterfactuals. A durable create-once ledger marker prevents lost namespace files from
renewing budget. Publication failure after marker commit deliberately blocks automatic
reprovisioning; PM reconciliation is required. This availability tradeoff is covered by
a regression and the runbook. Normal four-reference provisioning is unchanged.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Explicit experiment selector; omission preserves matrix | `GeminiReferenceOptions.experiment`; CLI `--experiment` | Literal diagonal-two or None; qualification schema rejects selector | Runbook below; no YAML key | `test_diagonal_invalid_options`; `test_diagonal_fixture_is_preregistered_and_four_reference_bytes_are_unchanged` | configurable |
| Call cap 1..2, default 2; matrix still 5..6 | options/CLI `max_calls` | Strict integer, conditional validator; loop cap and durable restart refusal | Runbook `--max-calls 2` | `test_diagonal_cap_override_restart_and_lost_namespace_cannot_spend_third_call` (1); `test_diagonal_invalid_options` (0/3/bool); `test_diagonal_two_completed_cap_refuses_third_call` | configurable |
| Explicit cloud allowance | options/CLI `allow_cloud` | Must be true before runtime/credentials | Runbook `--allow-cloud`; provisioning separate | `test_diagonal_zero_cost_failures_leave_ledger_and_witnesses_untouched[cloud]` | configurable |
| Create-only output and project containment | options/CLI `output_directory` | Existing validated project-local runs path; new output only | Runbook `runs/d2-reference/diagonal-two`; isolated roots in tests | `test_diagonal_zero_cost_failures_leave_ledger_and_witnesses_untouched[output]`; existing output collision tests | configurable |
| Color tolerance | options/CLI `color_distance` | >0 and <= existing fixture-derived cap; all four ROIs | Runbook 0.08 | `test_diagonal_metric_nondefault_distance_and_fraction` (0.05); invalid options | configurable |
| Minimum expected fraction | options/CLI `minimum_fraction` | >0.5, <=1, finite | Runbook 0.6 | `test_diagonal_metric_nondefault_distance_and_fraction` (0.8); invalid options | configurable |
| Counterfactual margin | options/CLI `minimum_ab_margin` | Existing fixture-derived floor, <=1, finite | Runbook 0.4 | `test_diagonal_intervention_compares_bottom_right_and_requires_margin` (0.6); invalid options | configurable |
| Diagnostics unavailable | options `diagnostics`, `diagnostic_only` | Empty/false only in experiment | Runbook has no diagnostic flags | `test_diagonal_invalid_options` | configurable |
| Explicit provisioning, fixed new namespace and staging | CLI `--provision-ledger`; `_EXPERIMENT_DIRECTORY` | Separate no-cloud step; create-only; never reset old namespace | `.tmp/gemini-reference-diagonal-two-v1` | `test_diagonal_cli_provisioning_selects_the_separate_namespace`; missing/publication failure test; cap/restart tests | safety-bound |
| Canonical ledger grant and history/count/file identity | Existing `requirement_planner.gemini_call_ledger_path`; `gemini_reference_experiments` | Existing store only; INSERT once; canonical binding digest; offset <=4 leaves two of six | Existing profile unchanged; PM verifies identity/count | `test_diagonal_provisioned_identity_refuses_drift_without_spending`; lost-namespace test; order/isolation test | safety-bound |
| Ledger schema/table/column names, read/write URI modes | Existing SQL protocol; grant helper | Parameterized SQL; rw only in explicit provisioning, ro during execution | Same canonical store, timeout unchanged | Provisioning and drift tests; zero-cost failure tests | protocol-bound |
| Two ordered cases; source and reference 1 fixed | `EXPERIMENT_CASE_IDS`, fixture builder | baseline then slot-2; exact source/instruction/other-reference hashes | Registered fixture, not a user setting | `test_diagonal_two_order_binding_and_namespace_isolation`; fixture test | artifact-bound |
| Diagonal geometry, gray, preservation text and full palette provenance | `_DIAGONAL_QUADRANTS`; existing `_GRAY`/nonce palette | TL/BR controlled, TR/BL gray, four metric fractions; existing distance/fraction/margin gates | New fixed fixture | Every-quadrant failure test; fixture test; metric override test | artifact-bound |
| New fixture/metric/schema/request prefix and call/reference lengths | Named experiment constants, schema Literals | Schema 6; two refs/calls; separate request IDs; nonce-derived palette | Fixture diagonal-two-v1, metric diagonal-gray-v1 | Order/binding test; route/refusal test; fixture test | artifact-bound |
| Never qualify; exercised count always 0 | Experiment report `qualifies_route`, `exercised_reference_count`; qualification report/options guard | Literal false/0; loader and production route reject schema | No route/profile bindings changed | `test_diagonal_report_cannot_qualify_or_bind_any_gemini_route`; declaration mutant | safety-bound |
| Stop after failure; no automatic retry; cleanup and raw retention | Existing adapter/profile; shared execution/failure recorder | Zero transport retries; every scheduled request preflighted; lock released; spend retained | Existing one-attempt PM profile; raw JPEGs retained | Baseline failure, zero-cost and post-spend tests; existing cancellation suite | safety-bound |
| Hash/codec provenance and report field labels/statuses | Existing implementation/config hash and codec identity functions | Frozen in zero-cost preflight; strict schemas/manifests/witnesses | Same SDK 2.23.0; mock_contract label in CPU tests | Order/binding and codec/client failure tests; existing provenance regressions | protocol-bound |
| Test RGB paints, fake errors, altered JSON and fixtures | Tests only | Isolated project roots and labelled provider/credential doubles; real client denied | Test-owned fixtures only | All 37 new cases, import-origin guard | test-only |

No changed model/provider/endpoint/device/resource/concurrency/deadline/lifecycle setting
needs a new profile: the selected experiment reuses the existing configured adapter.
No ignored field, material hidden default, unclassified literal or defect remains in the
changed path. New SQL strings, JSON labels, result-status diagnostics and None sentinels
are protocol-bound; bounds/stop/ownership gates are safety-bound; fixed geometry,
fixture identities and two-case lengths are artifact-bound. The CLI default values are
explicit validated configurable choices. `IMPLEMENTATION_FILES` and every scope's
membership are unchanged. The sole changed hashed runtime member is
`gemini_reference_smoke.py`, affecting **gemini-reference, flux-http, qwen-http, served
micro-batch, capacity-one**. No scope expectation or evidence hash was rebound. See
`.tmp/d2x/hash-scopes.json` and the passing scope tests.

### Commands and results

All Python used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`
read-only, with `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/TMPDIR `<worktree>\.tmp\d2x\os-temp`.
Interpreter/pip origins and application import origin were verified. No install, network,
GPU or real client occurred. Commands below abbreviate that exact interpreter as `$py`.

| Check | Exact command after environment setup | Result and evidence |
|---|---|---|
| Focused unit/mock-contract | `& $py -m pytest tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_reference_cancellation.py tests/unit/test_gemini_editor.py tests/unit/test_correction_production.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d2x/pytest-focused-1 -q` | 372 passed, 1 new test assertion failed; `.tmp/d2x/focused-1.log`; all 344 existing cases passed |
| Corrected/new delta | `& $py -m pytest tests/unit/test_gemini_reference_smoke.py -k 'diagonal or d2x' -p no:cacheprovider --basetemp=.tmp/d2x/pytest-delta-1 -q` | 37 passed, 220 deselected; `.tmp/d2x/delta-1.log` |
| Final collection (no execution) | Same five files, `--collect-only -p no:cacheprovider --basetemp=.tmp/d2x/collect-final -q` | 381 unique cases; `.tmp/d2x/collection.log` |
| Flake8 | `& $py -m flake8 src tests` | exit 0; `.tmp/d2x/flake8.log` |
| Ruff | `& $py -m ruff check src tests scripts` | exit 0; `.tmp/d2x/ruff.log` |
| Format | `& $py -m ruff format --check src tests scripts` | exit 0, 383 files formatted; `.tmp/d2x/format.log` |
| Mypy Windows | `& $py -m mypy --platform win32 --cache-dir .tmp/d2x/mypy-win32` | exit 0, 154 source files; `.tmp/d2x/mypy-win32.log` |
| Mypy Linux | `& $py -m mypy --platform linux --cache-dir .tmp/d2x/mypy-linux` | exit 0, 154 source files; `.tmp/d2x/mypy-linux.log` |
| Scope/hash inspection | Task-owned hash script; base bytes via scoped `git show 8ea46e2:src/image_correction/gemini_reference_smoke.py` | Five affected scopes; no membership changes; `.tmp/d2x/hash-scopes.json` |

Cross-file selection search before checks:
`rg -n 'gemini_reference_smoke|GeminiReferenceOptions|GeminiReferenceReport|ReferenceCall|_binding_directory|_slot_comparisons|ordered_reference_sha256|slot_color_fractions|provision_reference_ledger|load_gemini_reference_evidence' tests --glob '*.py' --files-with-matches`.
Direct consumers are the smoke, cancellation and evidence-scope files; Gemini editor and
correction-production files were included as requested. The broader schema_version search
was narrowed to reference-specific consumers because unrelated service schemas did not
change. No `-n`/xdist, full suite or simultaneous pytest process was used.

### Targeted mutants

Command per copied tree (one at a time):
`& $py -m pytest -p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<copy>/.tmp/d2x/basetemp -q --tb=short tests/unit/test_gemini_reference_smoke.py::test_d2x_import_origin tests/unit/test_gemini_reference_smoke.py::<target>`.
Each child had `PYTHONPATH=<copy>/src`, `D2X_EXPECTED_SOURCE=<copy>/src`, disabled user
site/bytecode, and temp paths inside its copied tree. The tracked origin assertion passed
for all seven. No historical mutant runner was replayed. Logs and exact target names:
`.tmp/d2x/mutant-logs/results.json`; each mutant also has its own log.

| Mutant | Changed line/behavior | Focused target | Result |
|---|---|---|---|
| order | Reverse registered cases | order/binding/isolation | KILLED; order assertion |
| cap | Admit max_calls 3 | invalid options | KILLED; expected validation absent |
| baseline-stop | Continue experiment after failed baseline | every-quadrant baseline failures | KILLED; forbidden continuation reached report guard |
| gray-top-right | Score non-gray in top-right | baseline failure quadrant 1 | KILLED; wrong gray accepted |
| qualification-declaration | Allow qualifies_route true | report/route refusal | KILLED; expected schema rejection absent |
| renew-grant | INSERT OR REPLACE renews marker | one-call override/lost namespace | KILLED; reprovisioning wrongly succeeds |
| ignore-grant-binding | Skip durable grant comparison | grant drift | KILLED; corrupted grant admitted |

### Single-pass self-review

| Dimension / acceptance criterion | Evidence and conclusion |
|---|---|
| Correctness/order/input/output | Fixture and binding tests; exactly two bytes-backed references, TL/BR labels, unchanged source/instruction/ref 1, only slot 2 changes |
| Gray/threshold/attribution | Four-quadrant failure tests plus non-default tolerance/fraction/margin; shared prefix/comparison guards stop at first failure |
| Budget/restart/identity | Two-case loop cap, canonical role cap, offset/history/file/grant checks, lock, lost-namespace tests; no third dispatch/retry |
| Qualification and routes | Distinct strict schema plus options guard, literal false/0, loader and each configured Gemini route rejected; ceiling/profile unchanged |
| Four-reference regression | All existing smoke, cancellation, editor, production and scope cases passed; original request text and fixture bytes preserved |
| Security/secrets/storage | No credential contents or live runs inspected; test-owned roots/ledgers/doubles only; paths contained and create-only; no real client |
| Preflight/failures/lifecycle | Zero-cost snapshots unchanged on refusal, charged transport/report failure, raw outputs retained, clients/locks closed; existing cancellation cases pass |
| Configuration/literals/dependencies | Every row above tested/classified; no new external API or dependency; both mypy platforms pass |
| Evidence closure | No new import/module; exact closure checks pass; five stale hash scopes explicitly listed; no rebinding |
| Docs/delivery | N051/index/editor docs state never-qualification; runbook and manifest/handoff supplied; no commit/push |

### not_run

- Cloud live/provider/credential/GPU/visual-quality/performance/E2E: forbidden or reserved
  for the PM; CPU doubles prove contract behavior only.
- Independent fresh Sol 6.1 and Opus 5.5 review: PM's next step; self-review is not an
  independent review and no extra agents were spawned.
- Linux execution/CI and canonical integration full suite: PM integration only; Linux
  mypy is static checking, not Linux runtime evidence.
- Historical mutants, broad mutation replays, unrelated test suites: unchanged targets,
  superseded probes and laptop heat budget; not gaps.
- Commit/push: explicitly forbidden; branch `codex/d2x-20261002`, HEAD/base remains
  `8ea46e2ebd76fe346687508e5ce65e9da3965a09`.

### Exact PM live runbook (not executed)

1. Obtain the two independent reviews, integrate and freeze source. Verify the manifest
   and current hash scopes; do not reuse old scoped evidence as current qualification.
2. Inspect the opaque staged profile's non-secret settings. It must select the intended
   model/runtime (`gemini-3.1-flash-lite-image`, google-genai 2.23.0), the canonical R2
   ledger path/instance and target adapter settings; transport attempts exactly 1. Keep
   configured reference ceilings unchanged (4). Count all prior/ambiguous reservations,
   including the original failed baseline, and require room for two more within D2's
   six total and R2's 50 total. Verify the user allowance still covers these two calls.
3. Ensure the new experiment namespace/output are absent and no concurrent ledger
   spender is active. Preserve the existing four-reference binding/witnesses. Confirm
   codec determinism with the separate zero-cost `--host-check`. The PM records existing
   ledger count/instance and checks it again after provisioning, without opening keys.
4. From the canonical project root, set its source explicitly, disable user-site/shared
   bytecode writes, redirect TMP/TEMP/TMPDIR under that root, and use its explicit venv:

```powershell
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
New-Item -ItemType Directory -Force .tmp/d2x-live/os-temp | Out-Null
$env:TMP = "$PWD\.tmp\d2x-live\os-temp"
$env:TEMP = $env:TMP
$env:TMPDIR = $env:TMP
& $py -m image_correction.gemini_reference_smoke --host-check
& $py -m image_correction.gemini_reference_smoke --config configs/evaluation/d2-reference.local.yaml --project-root . --experiment diagonal-two --provision-ledger
& $py -m image_correction.gemini_reference_smoke --config configs/evaluation/d2-reference.local.yaml --project-root . --experiment diagonal-two --output runs/d2-reference/diagonal-two --max-calls 2 --color-distance 0.08 --minimum-fraction 0.6 --minimum-ab-margin 0.4 --allow-cloud
```

Provisioning must succeed and report the expected instance before the spending command
is run. Stop on any failure; the commands are separate, not an unconditional script.
If baseline fails, the runner spends only that call. Never repeat it. If namespace
publication fails after grant commit, stop for PM reconciliation; do not delete the
marker, namespace or any ledger/witness to recover allowance. Afterwards reconcile exact
rows/witnesses, spending and retained raw/report/failure files, record agent visual review
separately, and keep `reference_support=none`/0. Do not bind this report or authorize a
third call/three-reference follow-up; those require the user's later decision.

### Handoff

**Current status:** REVIEWING; CPU/source candidate complete, independent reviews pending.
**What was already done:** final 37 new cases and all 344 existing focused cases passed;
static checks pass on both mypy platforms; 7/7 copied-source mutants killed; docs/audit
and five hash-scope impacts recorded. Candidate remains uncommitted.
**What the next agent must do:** verify `.tmp/d2x/candidate-manifest.json`, perform fresh
Sol 6.1 and Opus 5.5 reviews, then PM integration/source freeze and budget checks before
explicit provisioning and at most two live calls. Report live/visual conclusions separately.
**What must not be repeated:** four-reference baseline, old provisioning/reset/rebinding,
provider calls by implementers/reviewers, historical mutation runners, worktree full suite,
parallel pytest, credential inspection, or automatic retry after any charged failure.

### Final verification and cleanup

A bounded offline comparison loaded the base fixture code from scoped
`git show 8ea46e2:src/image_correction/gemini_reference_smoke.py` into an in-memory module
and compared all five original/current requests (including binary source/reference PNGs)
and compiled instruction hashes. They are exactly equal. Initial JSON-mode serialization
cannot represent the raw PNG payloads; Python-mode comparison corrected that probe without
changing runtime code. Evidence: `.tmp/d2x/four-reference-bytes.json`.

Owned pytest roots (including isolated fake ledgers), mutation copies, mypy/Ruff caches,
OS-temp redirects and scratch helper scripts were deleted. Reclaimed about 535 MiB;
no deletion failure or retained scratch. Small cited logs/reports, candidate manifest and
final handoff remain. Exact accounting: `.tmp/d2x/cleanup.json`. All owned subprocesses
finished; no server, GPU job or worker was started. Final scoped diff/manifest checks
record no model, credential, profile, AGENTS/CLAUDE, dependency, commit or push change.
## Attempt 2: close F1-F3 (2026-10-02)

### Task brief
- Role/model: implementer, Codex CLI, GPT-6.1 Sol, medium effort, easy tier 2 attempt 2.
- Skills: repository config-audit and handoff-report.
- Objective: three tracked regression tests and the two PM wording fixes only.
- Status: IMPLEMENTING; both first reviews READY, three Opus P3 test gaps.
- Constraints: serial CPU doubles only; no provider/network, secrets, live runs, installs,
  GPU, broad status, commit or push. Preserve the uncommitted Attempt 1 candidate.

### Configuration impact
None for deployment settings: model/provider/endpoints, paths, devices, dtype/resources,
concurrency, inference, deadlines/retries and lifecycle remain unchanged. The sole runtime
edit selects the existing experiment test identity in failure.json from the already
selected binding directory (protocol-bound); GeminiReferenceOptions.experiment remains
the source of truth and profiles do not change. Tests use synthetic isolated roots.
Template: tasks/AGENT_TASK_TEMPLATE.md, copied to .tmp/d2x2/task-template.md.

### Implementation plan
1. Extend only the test double to corrupt uncontrolled quadrants on call 2. Add F1's
   charged unwitnessed first call/fresh-nonce refusal, F2's BR baseline counterfactual,
   and F3's two uncontrolled-quadrant cases; check the corrected failure label.
2. Select the experiment failure label using its binding directory; copy environment
   setup lines from this task's PM runbook into docs/editors.md. No other behavior changes.
3. Run the two requested tracked files once, changed-file lint/format and both mypy
   platforms. Run exactly one copied-source mutant per finding, serially, with both
   PYTHONPATH and pytest pythonpath selecting the copy and an import-origin assertion.
4. Self-review the delta and configuration audit; chain the base-8ea46e2 manifest, retain
   small logs, delete owned scratch, and hand off for a fresh delta review and PM integration.
Risks: fixed nonce could mask F1; editable imports could mask mutants. Explicit fresh
nonce and import-origin assertions prevent these. Live/visual evidence remains not_run.

### Completion report
Work completed: three tracked tests (four cases because F3 covers TR and BL), a call-2-only
corruption option in the no-network double, the experiment failure test label and the
missing runbook environment lines. Runtime behavior outside that label is unchanged.
F1 restores the writer before rerun, explicitly changes the nonce, asserts zero dispatch,
no witnesses, count 2 and unchanged full ledger state on refusal. F2 paints baseline[1]
and checks BR counterfactual=1. F3 checks successful baseline, failed report and slot
comparison on a call-2-only gray violation. Existing report-write failure checks the label.

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Experiment failure record test identity | Existing GeminiReferenceOptions.experiment and selected binding directory; no new setting | Fixed experiment namespace chooses existing report test id | docs/editors.md diagonal-two runbook; no profile change | test_diagonal_post_spend_failure_retains_accounting_without_retry[report]; existing four-reference failure tests assert original label | protocol-bound |

All new test colours, nonce, call numbers, fake failure and assertions are test-only.
The binding-directory constant is existing artifact-bound identity; JSON test ids are
protocol-bound. No deployment default or configurable value changed. Existing Attempt 1
configuration audit remains applicable. Environment lines merely document established
project-local execution policy; they do not change runtime configuration.

### Commands and results
Exact interpreter `$py`: D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe,
read-only. Interpreter/pip and worktree application origins verified. All runs set
PYTHONPATH=<worktree>/src, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1,
TMP=TEMP=TMPDIR=<worktree>/.tmp/d2x2/os-temp; Ruff cache under .tmp/d2x2/ruff-cache.
No pytest concurrency or -n; every basetemp unique. No installs.

| Check | Command after environment setup | Result / evidence |
|---|---|---|
| Unit/mock_contract, once | `& $py -m pytest tests/unit/test_gemini_reference_smoke.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d2x2/bt-tracked -q` | 314 passed, 198.18s; .tmp/d2x2/tracked.log |
| Flake8 | `& $py -m flake8 src/image_correction/gemini_reference_smoke.py tests/unit/test_gemini_reference_smoke.py` | exit 0; .tmp/d2x2/flake8.log |
| Ruff | `& $py -m ruff check src/image_correction/gemini_reference_smoke.py tests/unit/test_gemini_reference_smoke.py` | passed; .tmp/d2x2/ruff.log |
| Format | `& $py -m ruff format --check src/image_correction/gemini_reference_smoke.py tests/unit/test_gemini_reference_smoke.py` | 2 files formatted; .tmp/d2x2/format.log |
| Mypy Windows | `& $py -m mypy --platform win32 --cache-dir .tmp/d2x2/mypy-win32` | 154 source files, passed; .tmp/d2x2/mypy-win32.log |
| Mypy Linux | `& $py -m mypy --platform linux --cache-dir .tmp/d2x2/mypy-linux` | 154 source files, passed; .tmp/d2x2/mypy-linux.log |
| Scoped diff | `git diff --check -- <the eleven manifest paths>` | exit 0; no whitespace defects |

### Targeted mutants (one per finding)
Copies included src/tests/configs/prompts and pyproject.toml, excluding bytecode. Each run
set PYTHONPATH=<copy>/src and D2X_EXPECTED_SOURCE=<copy>/src and ran:
`& $py -m pytest -p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<unique .tmp/d2x2/bt-F*> tests/unit/test_gemini_reference_smoke.py -k 'test_d2x_import_origin or <target>' -v`
Exact argv and results: .tmp/d2x2/mutants.json. Serial, no earlier runner replay.

| Finding | Mutation | Target tracked test | Result / intended failure |
|---|---|---|---|
| F1 | Remove used_before != saved[ledger_used_before], retain witness guard | test_diagonal_unwitnessed_charge_refuses_fresh_nonce_restart | KILLED: DID NOT RAISE already-attempted refusal; origin passed; .tmp/d2x2/F1-offset.log |
| F2 | Replace other=(other[0],other[2],other[3],other[1]) with identity tuple | test_diagonal_slot_two_bottom_right_counterfactual_uses_baseline_colour | KILLED: counterfactual BR 0.0 != 1.0; origin passed; .tmp/d2x2/F2-counterfactual.log |
| F3 | Narrow others to _DIAGONAL_QUADRANTS in experiment mode | test_diagonal_intervention_checks_uncontrolled_gray_quadrants | KILLED twice: corrupted call 2 report incorrectly passed for TR/BL; origin passed; .tmp/d2x2/F3-gray.log |

### Self-review and not_run
Self-review covered PM acceptance criteria, correct mutant targets/import origins,
full-state spending refusal, fresh nonce, baseline versus intervention scope, gray and
counterfactual assertions, protocol-label-only runtime diff, config audit, docs,
containment/lifecycle and preservation of earlier candidate files. All five untouched
candidate files matched the previous manifest. No new dependency, API or import.
No recurring implementation error or new lesson. Both first reviews were read; this is
self-review, not a fresh independent delta review. Source label change stales the same
five evidence hash scopes recorded in Attempt 1; no existing evidence was rebound.

not_run: provider/network/cloud/GPU/live/visual/E2E/performance; real secrets or runs;
Linux runtime/CI, full suite and PM integration; independent fresh delta review;
commit/push (forbidden); earlier author/reviewer mutants and probes (superseded or
unchanged targets, not gaps). No ledger recovery, grant reset or qualification performed.

### Handoff
**Current status:** REVIEWING; scoped Attempt 2 complete, fresh delta review pending.
**What was already done:** 314 tests, all requested static checks and 3/3 targeted
mutants passed; two wording fixes and audit complete. Branch codex/d2x-20261002,
HEAD/base 8ea46e2ebd76fe346687508e5ce65e9da3965a09, uncommitted; no push attempted.
**What the next agent must do:** verify the chained .tmp/d2x2/candidate-manifest.json,
review only this delta, then PM integration/CI/source freeze and the previously approved
budget/provisioning steps before at most two live calls. Live/visual conclusions separate.
**What must not be repeated:** old probes/mutation runners, worktree full suite,
four-reference baseline, provider calls by implementer/reviewer, concurrent pytest,
ledger/namespace resets, rebinding, secret inspection, automatic charged-failure retry.

### Cleanup limitation
All owned test/static/mutant processes exited; no server, persistent worker or GPU task
started. Recursive deletion was attempted only after resolving every target and checking
containment within .tmp/d2x2. Automatic approval review rejected that action with
`blocked by policy`; approval escalation is unavailable. No deletion executed and no
alternative deletion mechanism was attempted. Reclaimed: 0 bytes. Retained scratch:
535,359,182 logical bytes (510.56 MiB), detailed in .tmp/d2x2/cleanup.json.
The complete retained list under .tmp/d2x2 is: bt-tracked, bt-F1-offset,
bt-F2-counterfactual, bt-F3-gray, copies, mypy-win32, mypy-linux, ruff-cache, os-temp,
mutants.py, task-template.md. These contain only copied source, isolated synthetic test
roots/dummy fixtures and tool caches. PM must remove those exact owned paths after
confirming no task uses them; keep cited logs/reports and the chained manifest.

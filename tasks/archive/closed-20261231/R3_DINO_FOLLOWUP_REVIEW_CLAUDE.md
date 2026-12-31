> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DINO-SERVICE follow-up review (Claude Opus 5.5, agent review under user delegation)

Delta: `git diff 6b0749c f711518` (Sol follow-up). Brief: `.tmp/codex-prompts/r3-dino-service-followup-sol.md`. Findings source: `tasks/R3_DINO_SERVICE_FIX1_REVIEW_CLAUDE.md`.

**Verdict: PASS.** F1, R1, RM1 and RM2 are fixed. No blocking finding. One new P3 (non-blocking): the DINO loader drops the precise refusal reason.

## Per-item status

| Item | Status | Evidence |
|---|---|---|
| F1 shared diagnostics imports `dino_server` | FIXED | The lazy import is removed. `dino_diagnostics.py` is a separate entry, and no non-DINO module imports it (grep). The shared CLI rejects `dino-serve` (tracked test). `select_listener` still returns `dino.api`. `preflight_credentials` and `load_inbound_security` are unchanged and run for DINO through `run_with_diagnostics(settings_loader=...)`. |
| R1 `config.py` imports `dino_identity` | FIXED | `config.py` has no `dino_*` import at any level, including conditional and type-only imports. AST probe: `validate_contract`, `activation_bytes` and `admission_ram_bytes` in `dino_settings.DinoSettings` are byte-identical in AST to the 6b0749c `config.DinoSettings` methods. The 43 field definitions are AST-identical. |
| F1/R1 invariant | HOLDS | Own probe (static AST closure using the test's `_closure`, which covers module, function and `-m` entry levels, plus a fresh-interpreter `sys.modules` check) covers all 23 evidence-relevant roots. These are every module that declares `IMPLEMENTATION_FILES`, `_implementation_sha256` or `profile_sha256`, plus `cli`, `__main__`, `config`, `owned_service_diagnostics` and `__init__`. Result: 0 `dino_*` modules reached, statically or at runtime. No manifest lists a DINO file. The manifest-defining files are unchanged since `eee5738`. |
| No lost validation | HOLDS | Every rule runs at DINO load time: `load_dino_service_settings` re-validates the subtype and is used by `dino_server.main`, `dino_smoke.main` and `dino_diagnostics`. `require_dino_service_settings` refuses a structural DTO. `DinoService.__init__` re-validates any DTO against the subtype (reviewer mutant MA). A round-trip check found no `exclude_if` or serializer in the DINO subtree, so `model_dump` then `model_validate` is lossless. Error precision regressed: see N1 below. |
| RM1/RM2 | FIXED | `test_activation_refusal_discriminates_budget_and_processor_geometry` has 8 rows. On CUDA, RAM is above the estimate and VRAM is below it. The rows also include processor mode. The author's mutants M1 and M2 are killed (sampled from receipts, not rerun). The two audit rows now cite this test. |
| Listener security / secrets | CLEAN | The DINO diagnostic uses the shared `ProjectPaths(...).resolve(log, {"runs"})`, listener selection, credential preflight and inbound TLS/key loading. Nothing is printed except events. No `.secrets` access. |
| Correction profile hashes (N1) | UNCHANGED | `git diff 6b0749c f711518 -- configs/` and `git diff eee5738 f711518 -- configs/dev.yaml configs/linux-h200.yaml` are both empty. `test_auto_reference_off_golden.py`: 11 passed. |
| Weakened, deleted or bypassed tests | NONE | The test diff has import moves only. `test_profiles_load` and the wp12 profile test now use the owned loader. The diagnostic launcher test is retargeted to `dino_diagnostics`, and its `cli.main` fail guard is kept. The hash-scope test only adds the invariant and a child import-origin assertion. |

## New findings

### N1 P3 (reproduced, non-blocking): the owned DINO loader suppresses the precise refusal reason

- **Where:** `src/image_correction/dino_settings.py:175-176`: `except ValueError: raise ConfigurationError("DINO service configuration did not pass validation") from None`.
- **Steps:** Copy `configs/services/dino.example.yaml` to `<tmp>/configs/dino.yaml` with `rgb_mean: [0.4851, 0.456, 0.406]`. Call `load_dino_service_settings(path, tmp)`, then format the exception with `traceback.format_exception`.
- **Observed:** The message is generic. `__cause__` is None and `__suppress_context__` is True. The default traceback does not contain "normalization must match". `dino_server.main` and `dino_smoke.main` give the operator only this line. Calling `DinoSettings.model_validate` directly does carry the reason.
- **Expected:** Behaviour as before the move (reasoned). At 6b0749c, `load_runtime_settings` (`config.py:6821-6822`) raised `ConfigurationError(...) from error`, so the traceback showed the `ValidationError` with the specific DINO rule. The shared loader still chains for every other service.
- **Impact:** The profile is still refused, so the check fails closed. However, the operator cannot tell which of about 25 rules refused it.
- **Minimal fix:** `except ValueError as error: raise ConfigurationError(...) from error`, the same as the shared loader. Alternatively, append the pydantic error `msg` values without `input` values.
- **Bug class:** error-context loss at a re-wrapped validation boundary.
- **Sibling sweep:** `require_dino_service_settings` (precise message, not wrapped), the `DinoService.__init__` direct path (raw `ValidationError`, precise) and `run_with_diagnostics` (emits a phase event by design). There are no other DINO wrappers.

## Non-blocking notes

- The new invariant test seeds from TOP_SCOPES and BOUND_SCOPES only. Modules reachable only from `__main__`, `wp8_live`, `wp8_live_runtime`, `wp8_evaluation` or `flux2_reference_smoke` fall outside it. These bind profile bytes, not source scopes, and the probe shows them DINO-free today.
- The previously hash-bound service and capacity reports are stale, because the bytes of `config.py` and `owned_service_diagnostics.py` changed (the author disclosed this). Requalification is a PM item, not a defect.

## Coverage

| Dimension | Result | How |
|---|---|---|
| F1/R1 invariant, evidence binding | Holds | Hash-scope test file (65 green); own static and runtime import probe over 23 roots; manifest file diff since eee5738 |
| Moved validation equivalence | Holds | AST comparison of methods and fields against 6b0749c; round-trip serializer check; mutants MA and MC |
| Error and failure paths | N1 (P3) | Error-chain probe |
| Configuration audit | Complete | Follow-up audit delta rows read; no new settings; profiles byte-identical; literals classified (entry kind protocol-bound) |
| Security, secrets, listener | Clean | Code read of `run_with_diagnostics`, `select_listener` and `preflight_credentials`; loopback test file green |
| Lifecycle/cleanup | Clean | No servers started; author cleanup report read; reviewer scratch removed |
| Tests adequacy | Adequate | RM1/RM2 rows read; 3 reviewer mutants killed |
| Docs | Consistent | N065 points to the new entry; no doc references `owned_service_diagnostics dino-serve` |

## Tests, probes and mutants run

| Command / probe | Class | Result |
|---|---|---|
| `test_slot.py -- python -X faulthandler -m pytest -n 2` on test_dino_followup, test_dino_fix_round, test_dino_service, test_dino_artifacts_backend, test_evidence_hash_scopes, test_wp12_service_profiles and test_loopback_test_security (3 live-socket tests deselected) | unit / mock_contract | 411 passed, 1 skipped (WinError 1314 symlink privilege) |
| Same limiter, test_b3_cluster_smoke + test_b3_acl `-k "diagnostic or preflight or run_with or startup or credential_failure or failure_events"` | unit | 34 passed |
| test_auto_reference_off_golden.py | unit | 11 passed |
| Import probe (static AST closure plus fresh-interpreter `sys.modules`, 23 roots) | probe | 0 DINO modules reached; 0 DINO manifest entries |
| AST equivalence and error-chain probe | probe | Methods and fields identical; N1 reproduced |
| MA: `dino_service.py` imports the structural `config.DinoSettings` | mutant | killed (6 rows of `test_owned_loader_refuses_semantics_before_service_admission`) |
| MB: function-level `dino_identity` import in `embedding_live_smoke._implementation_sha256` | mutant | killed (16 hash-scope failures) |
| MC: `_validate_gpu_sharing` call disabled in `dino_settings.validate_contract` | mutant | killed (`test_config_refusals[gpu_sharing-value41]`) |

**not_run:** the full suite (policy). Ruff and mypy (no concrete suspicion; the author's receipts are green). The author's mutants M1-M7 (sampled from receipts). GPU, live sockets and network (prohibited). The 3 deselected live-socket loopback tests. Linux.

Scratch `.tmp/review-claude-fu/` (53 MB, no links) was removed. No processes were left running. No commit was made.

## Handoff

- **Current status:** REVIEWING complete. PASS for the bounded follow-up; one P3 (N1) for PM triage.
- **What was already done:** every item was verified with tests, probes and 3 killed mutants. The invariant holds across all evidence-relevant roots. Profile bytes are unchanged.
- **What the next agent must do:** the PM triages N1: a one-line `from error` fix, or record it as a residual. The PM then integrates the delta and schedules source requalification of the stale bound reports.
- **What must not be repeated:** the full-scope import probe and the AST equivalence check on these bytes, and author mutants M1-M7.

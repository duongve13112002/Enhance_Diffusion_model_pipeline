> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INTEGRATION residuals a1: independent review (Claude Opus 5.5, opus-qa-high)

Agent review under user delegation, not a human review. Scope: commit `f0068a2` against `6a246ac`, branch `r3-integration-20261008`. Read-only. I did not read the parallel Sol review.

## Verdict: PASS

- No P0-P2 finding.
- One P3 test-adequacy finding (R-1) on a changed line. It does not block.
- One P3 residual in unchanged code (X-1).
- Requirements checked:
  - **198d / R-095:** the Claude ledger now goes through the configured `SqliteDriver` chokepoint.
  - **202j / R-170:** the re-pin changes only attributed fields, and a recorded `qwen-local` authorization is refused, never remapped.
  - **A3:** a user cancellation of an in-flight child now ends `cancelled/cancellation_acknowledged`. A real parent revocation, purge or rights expiry still refuses the child.

## Findings

### R-1. P3 (non-blocking): the interrupt branch of the new child-revocation condition is untested (reproduced, reviewer mutant MR1 survived)

- **Location:** `src/image_correction/correction_jobs.py:1998`.
- **Bug class:** test adequacy on a changed fail-closed branch, in the identity/binding and outcome-labelling family (A3 F1).
- **Exact step:**
  - Copied tree `<scratch>/mr1`.
  - Replace `if interrupt is not None or consumer_job_id in (None, job_id):` with `if consumer_job_id in (None, job_id):`.
  - Run `tests/unit/test_a3_synthesized_placement.py`, `test_auto_reference_revocation.py`, `test_auto_reference_use_guard.py` and `test_auto_reference_authority.py` (`-n 2`, through the slot limiter).
- **Observed:** `166 passed in 2805.90s`. The mutant survived.
- **Expected:** at least one test fails when an interrupt (`CancelledError`, `KeyboardInterrupt` or `SystemExit`) leaves a placement child's use and the post-error check refuses. Without the durable record, the child keeps a non-revoked state.
- **Impact:** the handoff and the code comment claim "interrupts still need durable refusal", but no test proves it. A regression would go unnoticed.
- **Reachability (reasoned, low):** I traced the full path.
  - The lease wraps the editor call in the pipeline thread (`correction_pipeline.py:653,928`).
  - Gemini and OpenAI routes catch `CancelledError` inside `asyncio.run` and return a cancelled result (`gemini_correction_route.py:406`, `openai_images_correction_route.py:633`).
  - So an interrupt reaches the lease only through `KeyboardInterrupt`/`SystemExit` or an editor that leaks `CancelledError`.
- **Sibling probed:** owner path (`consumer_job_id is None` only), mutant MR3. Killed: 3 failures in `test_auto_reference_authority.py::test_every_exception_exit_rechecks_and_releases[*-True]`. The owner branch is covered.
- **Minimal fix:** one test, parametrized over `asyncio.CancelledError` and `KeyboardInterrupt`. Use the `inherited` fixture, raise the interrupt from the child consumer after a real parent revocation, and assert all of:
  - the interrupt propagates;
  - the child is `FAILED/auto_reference_authority_revoked`;
  - the parent is unchanged.
- **Non-blocking design note on the same branch:** if a user cancels a child and an interrupt also escapes, the child is still labelled revoked (the F1 class on the interrupt sibling). The comment accepts this because the coordinator does not run its ordered outcome on interrupts. This is a reasonable fail-closed choice; it is noted for the PM.

### X-1. Residual, P3, unchanged code: a non-string `service_profile` raises a raw `TypeError` instead of `ConfigurationError` (reproduced)

- **Location:** `src/image_correction/config.py:7099`.
- **Cause:** `service_profile in {"sam3", "correction"}` with a list value.
- **Probe:** `<scratch>/yaml_probe.py`. It writes `configs/bomb.yaml` with `service_profile: *l24` (a list) and calls `load_runtime_settings`.
- **Observed:** `refused TypeError unhashable type: 'list'`.
- **Expected:** `ConfigurationError`.
- **Impact:** fail-closed (nothing loads). Callers that catch only `ConfigurationError` see an unexpected exception type.
- **Minimal fix:** require `service_profile` to be `None` or `str` before the membership test.
- **Disposition:** not in this delta, so it is a residual or a separate task. It does not fail this attempt.

## Non-blocking notes

- **N1. Re-pin approval scope.** The 202j approval was given against the drift snapshot with first mismatch at byte 4906 (the two provider IDs only). The current re-pin also adds the five SAM TF32 provenance fields from PREC (first mismatch now 3049).
  - My field diff (`<scratch>/pin_diff.py`) confirms exactly 7 leaf changes: 5 TF32 additions under `support_request.expected_sam_provenance.tf32` and 2 `planner_provider_id` changes from `qwen-local` to `qwen-requirement-planner`. Nothing else changed. The new pin is canonical sorted compact JSON with a trailing LF.
  - `git log -S` confirms `d937a46` and `8b053a6` for the TF32 fields and `29305d0` for the provider IDs.
  - The PM should confirm that the user approval covers the TF32 portion.
- **N2. Inventory label.** The `dino_smoke.py::run_smoke` `json.loads` row is classified `LIBRARY-INTERNAL`, but it is a project-owned call. Its reason text honestly states "no JSON depth guard" and cites the 1,048,576-byte cap (`dino_artifacts.py:19,47-50`). The class seems chosen because it is the only one that admits an unbounded call with a `byte_cap`. Consider a dedicated residual class.
- **N3. Alias fan-out (suspicion, not reproduced on the product path).** The depth/cycle guard does not bound expanded size.
  - With the real loader, `str(ValidationError)` on a 24-level, 2-way alias fan-out took 2.56 s in pydantic. Scaling suggests exponential repr.
  - `load_runtime_settings` with the same fan-out injected into `configs/dev.yaml` refused in 0.09 s at 24 levels and in 0.08 s at 40 levels, with a generic `ConfigurationError`. The error is not stringified, so it is not reachable there.
  - Risk exists only if a future caller stringifies the validation error.
- **N4. Evidence invalidation.** `claude_call_ledger.py`, `config.py` and `correction_jobs.py` are inside hashed implementation scopes (for example `flux2_private_http.py:351`, `qwen21_qualification.py:460`), and the dev/H200 runtime config digests changed. The handoff already assigns requalification to the PM.
- **N5. `SqliteSetupError` is not mapped to `ClaudeLedgerError`.** `SqliteDriver.connect` raises `SqliteSetupError` if the engine identity changes after qualification, and `_transaction` (`claude_call_ledger.py:141`) does not convert it. This matches the Gemini ledger (`gemini_call_ledger.py:365`) and fails closed.
- **N6. Docs timing.** Docs and notes are updated in attempt a1. This is acceptable if a1 is accepted (decision 113).

## Coverage table

| Dimension | What I checked and how | Result |
|---|---|---|
| Research evidence table | Present in the task file at 1269-1278 and 1323-1331. I spot-checked the citations against source. | Clean |
| R1 correctness (driver chokepoint) | Read the diffs of `claude_call_ledger.py`, `claude_settings.py`, `claude_vlm_smoke.py` and `sqlite_driver.py:48-212`, and compared them with `gemini_call_ledger.py:114`. Swept `src/` and `scripts/` for direct `sqlite3` users: only `correction_jobs.py` remains, which is allowed. `test_driver_import_chokepoint` passes. | Clean |
| R1 budget hash and history | `_budget_hash` excludes the 3 policy fields. `test_driver_switch_preserves_pre_selection_budget_hash_and_history` passes. The author's M2 killed a hash reset. | Clean |
| Configuration audit | All three profiles with a `claude:` block (dev, linux-h200, claude-vlm.example) declare the policy. Validation is a `Literal` plus `SqlitePolicy` in `limits_fit`. Override and refusal rows exist in `test_claude_config.py` OVERRIDES, plus a missing-key refusal test. The leaf-coverage test passes. The literals `MAX_CONFIG_DEPTH=64` and timeout 0 are safety-bound; the /1000 conversion is protocol-bound. The profile attribution script proves that only the 9 new leaves changed. | Clean |
| R2 evidence binding | Field diff probe described in N1. The old bytes are kept verbatim as the legacy fixture (`legacy == old pin: True`). The protected exact-byte test is unchanged and passes. | Clean (N1) |
| R2 `qwen-local` refusal | Read the test and `resolve_manifest` (`reviewed_authorizations.py:988-1000`). The allowlist is exact (`verification_contracts.py:235,256`). Reviewer mutant **MR2** remaps `qwen-local` to `qwen-requirement-planner` inside `resolve_manifest`: **killed** (`DID NOT RAISE ReviewedAuthorizationError`, 1 failed, 112 passed). | Clean |
| A3 F1 fix | Traced coordinator ordering (`candidate_coordinator.py:604-656`) and pipeline `_revoked` (`correction_pipeline.py:929,1862`). The new tests cover cancel with editor ok and with editor failure, and parent revoked, purged and rights expired during a failing child call. All pass. | Clean (R-1) |
| N1 / MX2 parent lease | `test_child_use_holds_parent_lease_against_job_ended_drain` asserts that the parent lease is held during the child use and that the drain cannot complete. The author's MX2 was killed. | Clean |
| YAML safety | PyYAML 6.0.3 source: `loader.py:31-38`, `constructor.py:160-170` (per-class registry copy), `431-480` (safe tags only, `construct_undefined` for the rest), and `composer.py:29-135` (`compose_node` recursion; anchors registered before children, so self-alias cycles exist). The subclass adds no constructor (test asserts registry equality and no multi-constructor). The byte cap is read before decode (`config.py:7079-7083`). The physical depth guard (`compose_node`) and the memoized graph walk (`get_single_node`) both run before construction. I hand-traced the walk's DAG and cycle logic: the `active` set equals the DFS ancestors, so there are no false cycles. Boundary tests exist (63 accepted, 64 refused through aliases; 1..66 property). | Clean (N3) |
| Parser inventory | Inventory diff: two config rows plus six DINO rows. Claims verified (`dino_artifacts.py:14,19,47-50,121,199,254`; `dino_server.py:49,266`). `SAFE_MEMBERS` lists the three passive names individually; the unsafe-name test passes. | Clean (N2) |
| Pytest timer guard | pytest 9.1.1 `_pytest/faulthandler.py`: the timer is armed only in `pytest_runtest_protocol`, using the same `float(getini(...) or 0.0)` conversion as the guard. The guard uses no timer. Repo sweep: no `dump_traceback_later` or `faulthandler_timeout` user. Probe: with `-p no:faulthandler`, collection still succeeds (4 collected), so the guard does not break plugin-disabled runs. | Clean |
| Lifecycle and cleanup | The driver probe connection is closed and `connect` closes on identity failure. Smoke uses `closing()` with a read-only URI. | Clean |
| Secrets | None touched. My first copy attempt (robocopy) was stopped before reaching `.secrets`; `Test-Path` on the copy confirmed no `.secrets` was copied, and the partial copy was deleted after a reparse-point check. | Clean |
| Tests | Delta files, run once, as described in the Commands section. | 389 passed |
| Docs | Diffs of `configs/README`, N065, N070, the notes index, `implementation-notes.md` and LESSONS. They are consistent with the code. | Clean (N6) |
| Mutants (3) | MR1 survived (R-1); MR2 killed; MR3 killed. | See findings |

## Commands (reviewer runs)

- **Environment:** canonical `.venv` Python 3.12.10.
  - `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`.
  - `PYTHONPATH` and `-o pythonpath` point at the tree under test. The `image_correction` import origin was asserted before each run.
  - `-s -B -X faulthandler`, with no timer.
  - Every pytest run and probe went through `.tmp/pm-scripts/test_slot.py`.
  - Runner script: `<scratch>/run.ps1`. Scratch is `.tmp/review-claude-residuals/`.
- **Delta tests:** `test_a3_synthesized_placement.py`, `test_reviewed_authorizations.py`, `test_claude_call_ledger.py`, `test_claude_config.py`, `test_claude_ledger_smoke.py`, `test_pytest_safety.py`, `test_residual_yaml.py`, `test_sqlite_driver.py` and `test_auto_reference_off_golden.py`, run with `-n 2`. **389 passed, 1 warning in 407.00s.** Unit and labelled CPU doubles only.
- **Probe:** `--collect-only -p no:faulthandler tests/unit/test_pytest_safety.py` gave 4 collected.
- **Mutants:**
  - MR1: 166 passed (survived).
  - MR2: 1 failed, 112 passed (killed).
  - MR3: 3 failed, 163 passed in 5390 s (killed).
  - An earlier MR1 run was invalid (basetemp outside the copied root made storage containment fail, 64 failures). It was discarded and rerun.
- **YAML probes:** `yaml_probe.py` and `yaml_probe2.py`, results in X-1 and N3. `pin_diff.py`, results in N1.

## not_run

- The 16 native-root editor-process nodes and the 8 native precision nodes are forbidden by the brief; the PM runs them at freeze.
- The full suite and CI are out of reviewer scope.
- Ruff and mypy were not rerun because I had no concrete suspicion. The author's outputs are in `tasks/reports/r3-residuals-a1/`.
- The Hypothesis `explore` profile was not run on `test_yaml_container_depth_boundary_property`: the strategy domain is the 66 integers 1..66, so exploration adds no inputs beyond the boundary cases already exercised.
- The author's mutants and broad selections were not replayed (decision 110).
- No GPU, provider, network or live run.

## Cleanup

My copied trees (`mr1`, `mr2`, `mr3`), basetemps, caches, temp directories and probe roots were removed; reparse points were checked first and none were followed. Only the small probe and runner scripts cited above remain under `.tmp/review-claude-residuals/`. No process was left running.

# R3-POLICY-CHOICES review (Claude)

Reviewer `opus-policy-choices-rev` (opus-qa-high, Claude Opus 5.5, effort high). Scope: `git diff e5bb675a feecc8b9`
(149 files) plus merge `024a8c2f` against batch `e3f804c1` (17 conflicts, result_gate ordering fix, gpu_lease
marker race fix). R-257; decisions 314(3), 315, 319-322, 329, 333(3), 334(2). Single pass (decision 112).

**Verdict: RETURN** (F1 and F2 are P2 configuration-gate failures with a concrete wrong result; F3-F5 nonblocking).

## Findings

### F1 - P2 - hidden default / decision 315 - `policy.allow_partial_result`

- **Where:** `src/image_correction/config.py:5435` (`allow_partial_result: StrictBool = False`); the before-validator
  `require_explicit_preservation_permissions` (`config.py:5444-5450`) requires only `preservation_mode` and `allow_global_edit`.
- **Reproduction:** `grep -rln allow_partial_result configs` lists only `configs/evaluation/sprint4-cases.yaml` and
  `configs/evaluation/wp8.example.yaml`. None of the committed runtime profiles with a `policy:` block declares it. A profile
  without the key loads.
- **Observed vs expected:** the key is silently default-filled. The task audit (`tasks/R3_POLICY_CHOICES_TASK.md:420`,
  "all false in committed profiles") and decision 315 ("today's value goes into every committed profile and a missing field is refused")
  require it to be declared explicitly. The fail-closed value hides the drift but does not excuse it. CLAUDE.md treats a hidden
  default on a pass-policy choice, plus a false audit row, as a task failure.
- **Minimal fix:** add `allow_partial_result` to the required-key tuple in the before-validator, write
  `allow_partial_result: false` in every committed profile's `policy:` block, add a missing-key refusal test and repin the goldens
  (justified by the same key).

### F2 - P2 - ignored setting - execution warm pool

- **Where:** `config.py:5470-5530` (`ExecutionSettings.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool /
  gpu_sharing`, all required and validated); `resources.py:742` `residency_from_execution`.
- **Reproduction:** `grep -rn "residency_from_execution\|execution\.warm_pool\|execution\.resource_residency\|ResourceManager("
  src` finds only the definition in `resources.py`. No production code builds a `ResourceManager` or reads these keys.
  Its only caller is `tests/unit/test_warm_resources.py:412-419`.
- **Observed vs expected:** a profile with `execution.resource_residency: warm_pool` and an approved `warm_pool` block (accepted
  under `host_lease` since Slice 11) loads and validates, then has no runtime effect. Nothing stays warm, no budget is enforced and
  no lease is published under `EXECUTION_LEASE_LABEL`. The user's approved choice is silently ignored, which is an "ignored setting"
  under the CLAUDE.md gate. The audit (`TASK.md:396-400`) says the profile drives the manager, but nothing wires it.
- **Minimal fix:** either wire `residency_from_execution(settings.execution, paths)` into the production owner of the execution
  `ResourceManager`, with a test that a warm profile changes runtime behaviour, or refuse `execution.resource_residency: warm_pool`
  at load with a named "execution warm pool not wired" error and record it as unsupported.

### F3 - P3 - concurrency/protocol - waiter marker create-then-lock window

- **Where:** `gpu_lease.py` `_marker_enter`: the marker file is created, then locked.
- **Scenario (reasoned):** on Linux, a holder's `waiting_peers` scans between create and lock. Its test-lock succeeds, so it
  treats the marker as stale and unlinks it. The waiter still holds an fd on the unlinked inode. The holder no longer sees a
  contention waiter, so it releases only at its idle deadline instead of yielding. The waiter can hit its lease timeout. On Windows,
  `msvcrt` locking on an open handle blocks the unlink, so the window is Linux-only.
- **Fix:** create under a temp name, lock, then `os.replace` to the marker name; or have the holder skip markers younger than one poll.

### F4 - P3 - lifecycle - warm slot orphaned when another slot turns unhealthy

- **Where:** `sam3_service.py:573-583` (`_arm_warm` sets `_warm[slot]` at :654; the `finally` re-appends only `if not
  self._unhealthy`) and `_evict` :721. Mirrored in `editor_service.py`.
- **Scenario (reasoned, multi-slot):** slot A arms warm. Slot B's release fails and sets `_unhealthy` before A's `finally` runs.
  A is in `_warm` but never back in `_available_slots`, so `_evict` returns early forever. Past the deadline the monitor appends it
  to `due` on every loop with `timeout = 0.0`, which busy-spins. A's worker and GPU lease are held until `close()`, so peers starve on
  that GPU.
- **Fix:** in the `finally`, if unhealthy and `self._warm.get(slot)` is this arming, pop it and release; or let `_evict` release a
  warm slot that is not available while `_unhealthy`.
- **Test gap (mutant M3 survived):** dropping `or slot not in self._available_slots` at `sam3_service.py:721` passes all 41
  `test_sam3_warm_pool.py` tests. No test drives the arm-to-re-append window. Under the mutant, an eviction there raises
  `ValueError` on `.remove` and fails the monitor.

### F5 - P3 notes (nonblocking)

- `RequirementPlannerSettings.enabled: Literal[True] = True` remains a single-value Literal. The design said StrictBool; this is a
  decision 315 drift, but there is no wrong result today.
- The SAM and editor warm monitors are `daemon=False`. A host that never calls `close()` hangs at interpreter exit. Shutdown paths
  call it today.
- `protocol-<label>` files are never removed, so a decommissioned peer stays "protocol-ready" for `missing_protocol`. This is
  fail-open only for the readiness check; contention still needs a live marker.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Permissions: no default-fill, request within profile, gen→edit off | clean | `GenerationCorrectionPermissions` all required, pose needs layout; `validate_generation_permissions_within_deployment`; request bounded in `correction_runtime`; all false in profiles |
| Confused deputy (request widening deployment, generation widening policy) | clean | request ≤ deployment and permission ≤ policy both checked; `generation_correction` passes the settings, not the request |
| Partial result: automatic only, labelled, never passed, unverifiable never passes | clean (F1 config) | `validate_partial_result_needs_automatic_review`; `partial_result_record` trusted-verifier gate; `CorrectionPartialResult.passed: Literal[False]`; M1, M2 killed |
| Optional-check policy / result_gate ordering (merge fix) | clean | `BLOCK_OPTIONAL_CHECKS`, advisory reason sets, coordinator re-gate |
| SAM warm pool: budgets, host_lease allow, contention, cleanup | clean except F4 | unload before lease release in `_evict`; error/cancel unload in `finally`; `close` stops the monitor |
| Editor warm pool SDXL-only, qualification off | clean except F4 mirror | `editor_process.persistent`, `editor_capacity_wire` |
| Execution warm pool | **F2** | validated, never consumed |
| ResourceManager delayed stop (timers, generation, async close) | clean in unit scope | `test_warm_resources*.py` |
| gpu-lease/2: VLM/embedding labels, protocol publish, marker atomicity fix | clean except F3 | `_marker_enter/_exit` under `_state`; `peer_lease_labels` from the host service set |
| transport_retries default 0, `max_safe_transport_attempts` retired | clean | 8 profiles at 0; key refused; `max_attempts_per_call == 1+retries` |
| Gemini ledger worst case and Claude ledger after merge | clean | `_units_used` counts reservation + extra attempts; Claude files identical to the batch |
| Gemini approved models | clean | approved ∩ reviewed ∩ kind; output resolution checked |
| Planner chain matches old switches | clean (F5 Literal) | `PLANNER_CHAIN_COMBINATIONS`, `validate_planner_chain` |
| Decision 315: new keys required, no clamps, override tests | **F1**; rest clean | new keys required except `allow_partial_result` |
| Golden repins | justified | `test_auto_reference_off_golden.py` comment names the keys and prior digests |
| Merge `024a8c2f`: count settings moved to `count_verification` | clean | count keys only under `count_verification`; coordinator keeps the `gemini_editor` retries mapping |
| Secrets / security | clean | no credentials touched; `.secrets/` not opened |
| Docs | missing (expected at acceptance) | see below |

## Docs missing (write once at acceptance)

`docs/gpu-execution.md` (warm pool, gpu-lease/2, VLM/embedding labels, contention release); `docs/verification.md` (partial
result, optional-check policy); `configs/README.md` (`allow_partial_result`, permissions, transport_retries, planner chain,
warm keys); `docs/editors.md` (SDXL-only warm editor); notes N067/N068/N088; README tables; the R-257 row in `tasks/REQUIREMENTS.md`.

## Checks run

- Import origin asserted: `<worktree>/src/image_correction/__init__.py`.
- Focused tests via `test_slot.py`, `-n 2`, 13 branch test files: **355 passed, 1 skipped** (Linux mount-table test, `not_run`
  locally).
- Hypothesis `--hypothesis-profile=explore` on the 9 property-test files: **229 passed**.
- Mutants on a scratch copy (`.tmp/rev/`, focused tests only):
  - M1 `automatic_review.py:732` (dropped `trusted is True`): killed by `test_partial_result.py`.
  - M2 `config.py:8075` (disabled the automatic-review requirement): killed.
  - M3 `sam3_service.py:721` (dropped the available-slot guard): **survived** (see F4).

## not_run

- Live GPU warm pool, gpu-lease/2 across processes, Linux flock race (F3): no GPU and no Linux host.
- Full suite and CI: worktree rule; Ubuntu CI is canonical.
- `ruff format --check`, ruff and mypy: author/PM-owned; I had no concrete suspicion.
- Batch failures named in the brief (precision a2, reader inventory, b3 setup, dino): out of scope.

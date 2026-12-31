> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PRECFIX a1: precision owner bound to the owned process tree

PM-implemented (Claude Opus 5.5, PM). Requirement: R3-READY-8GB live FLUX requalification (decision 237a).

## Defect

- R3-PREC a2 (41fe018) made the FLUX and SDXL qualification parents require `precision_owner.process_id == Popen.pid`.
- On Windows the venv `python.exe` is a launcher, so the interpreter that writes the marker runs under another PID. Probe `.tmp/pm-scripts/venv_pid_probe.py`: Popen PID 68208, interpreter PID 49212.
- Live effect: GPU attempt 2 (`runs/r3-ready-8gb/flux-base`, log `.tmp/pm-state/gen8gb-smoke-2.log`) finished the full case on the GPU. The parent then refused the result with `Flux2QualificationError`.

## Fix and invariant

- Invariant (allowlist, fail closed): accept the marker only when its PID is an exact `int` in the set of process IDs the parent itself observed in its owned tree while the child ran. That set is the Popen PID plus every Windows job-object member or Linux process-group member seen on each poll.
- A PID that was never observed is refused, even one that joined the tree later or after exit.
- Changes:
  - `resources.precision_owner_in_tree`
  - `flux2_smoke.SubprocessFlux2QualificationRunner._run_generation` now records the IDs it already polls.
  - `editor_smoke.SubprocessQualificationRunner.run` now polls the job or process-group IDs too.
- `validate_precision_owner` (closed marker) and the in-child `resources.py` `os.getpid()` check are unchanged.

## Configuration impact

None. No setting is added or changed. The binding is a safety invariant, not a deployment choice.

## Configuration audit

| Value | Class | Test |
|---|---|---|
| owned-tree PID membership | safety-bound | `tests/unit/test_precision_owner_tree.py` |
| Error texts "outside the child tree" | protocol-bound (message) | same |

## Checks

| Check | Result |
|---|---|
| `tests/unit/test_precision_owner_tree.py` | 22 passed. Covers win32 and linux branches, both runners, launcher PID accepted, foreign PID refused, child exiting before first poll, and non-int PIDs. |
| Delta set: `test_flux2_smoke`, `test_editor_smoke`, `test_r3_precision_a2_fix1`, `test_json_depth` | 304 passed, 2 failed. Both failures reproduce on INT 058def8 without this change (see residuals). |
| Ruff format and check, mypy on 4 files | clean |
| Targeted mutants (`.tmp/pm-scripts/precfix_mutants.py`) | 5 of 5 killed |
| Live GPU requalification | `not_run` here. It is the next READY-8GB step after merge. |

## Residuals: pre-existing on INT, not caused by this change

- `test_json_depth.py::test_closed_capability_inventory`: the inventory drifted. The extra rows are `automatic_review.read_ranking` and `wp8_live._validate_preview_receipt`.
- `test_r3_precision_a2_fix1.py::test_unowned_library_loader_refuses_before_transformers_import[qwen_embedding_backend]`: depends on test order. It fails when `test_flux2_smoke` and `test_editor_smoke` share the xdist worker (transformers is already imported), and passes alone.

## Handoff

- **Current status:** implemented and committed on `r3-precfix-20261010`, awaiting two reviews (high risk: process lifecycle and evidence binding).
- **What was already done:** fix, tests, mutants, lint and type checks.
- **What the next agent must do:** review the delta only, then the PM merges into INT and reruns the FLUX live requalification.
- **What must not be repeated:** the delta suite and the mutants. Rerun them only on concrete suspicion.

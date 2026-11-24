# STATUS rows archived verbatim (2026-11-23, decision 263 budget)

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| Residual P3 | 516, 518-523 | F3/F4 in [R3_R259_TASK.md](R3_R259_TASK.md) (closed waves: [archive](archive/STATUS_R3_2026-10-30.md)). WAVE-QA-1030B PASS: no test runs `concepts_unbound` with a trusted ledger inside `runtime.plan` (mutant M2 at `generation_pipeline_runtime.py` ~541 survived; adjacent `elif` predates); `scripts/r3_e2e` is outside the mypy scope and the `previous_job_gate` import's `type: ignore[no-redef]` misses `import-not-found`. | |
| Decisions-index archive (263) | 165, 263 | `r3-idxarch`: 18 closed rows moved verbatim; a mechanical cut was REJECTED (P1, 48/59 rows lost meaning) and redone by hand (29 condensed, all keep their rule). Live 51,983 / 35,000: budget question to the user | `.tmp/worktrees/r3-afix-c34/.tmp/idxarch/R3_INDEX_ARCHIVE_TASK.md` |
| Demo-2 fixes, T-AUDIT-NEUTRAL | 547-555; R-261 | Merged; open P3 and next steps verbatim in [archive](archive/STATUS-condensed-20261108.md) | |

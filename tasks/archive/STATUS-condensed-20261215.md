# Implementation Status Condensed Archive (2026-12-15)

Verbatim rows archived from `tasks/STATUS.md` when updating to pushed HEAD `13409530` and the 2026-12-15 laptop round results (decisions 165, 263).

## Superseded CI snapshot (from `tasks/STATUS.md` line 8)

- **CI** Repo stays private outside CI (`ci_wait_private.ps1`, dec. 270); batch fixes (277), loop to green (259). Latest run `47953565403` (`f2141c24`): 170 -> 18 failures (`cifix8` queued). Known flakes: `test_add_dom_export_executes_offline`, `test_cancel_during_reference_worker_revokes_and_drains` (Windows), `test_vast_host_runtime` (Ubuntu). ([Prior CI note](archive/STATUS-condensed-20261208.md#original-prior-ci-state-note-2026-11--early-2026-12))

## Superseded 2026-12-14 batch-pending row (from `tasks/STATUS.md` line 64)

- **2026-12-14 batch fixes (`3177289d`, decisions 970-973; R-261):** `A13 Visthaw` (`4906430f`), `A13 Planfix` (`6d21e0fa`), `Q2b` (`4e99038b`, `subject_is_safe` Unicode `Nd` digits resolving `refsauto` `subject_unsupported`), `A13 Addfix` (`478effdb`), and `A12 DilationScope` (`3177289d`, `mask_dilation_scope: all|remove_only`); `cipins` refresh & post-fix laptop reruns pending.

## Additional superseded PM decisions archived verbatim (2026-12-12..13)

- **2026-12-13 decision 956 (PM decision pending user review):** 2nd `obj-01` planner grant on laptop round (`b1426ba2`).
- 2026-12-12: PM built edplan (coverage-failure capture, uncovered spans, repair feedback quoting them, V42 sentence for v16 edit jobs) without a separate user go, as the RCA-backed fix the decision-951 edit round needed; planner `normal_success_rate` rose (4/6 first-try). Reversible: revert 07d9b2e4.


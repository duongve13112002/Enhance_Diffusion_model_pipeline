> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 fixture merge review — Sol

2026-10-08. **Verdict: PASS**, within decision 170b and the Windows CPU scope below.

Fresh, single-pass reviewer; requested assignment: GPT-6.1 Sol, high effort. Reviewed merge `8043f3ab596c6a1c5da42aec719be29e0ab17881`, parents `40beecef30b9e22f14d185a50ede3c2f866fdfe9` and `6f8aa3d7759b22dd26708110cf043b5a8d208a5a`, on `r3-integration-20261008`. No implementation edits, commit, push, delegation, installation, GPU/model/provider/network calls or credential-directory access. This report is the only retained reviewer addition.

## Findings and parent intent

**No blocking P0–P2 findings or actionable P3 findings.** No claim of native POSIX acceptance.

- First-parent delta contains only four test files: `conftest.py`, new `fixture_cleanup.py`, `registry_authority_fixtures.py`, new `unit/test_fixture_cleanup.py`. Existing first-parent tests, including operator, handle ownership and placement, are unchanged. No assertion, skip condition or test was removed from those tests.
- Against the fixture parent, `registry_authority_fixtures.py` and `unit/test_fixture_cleanup.py` are byte-identical. Its tracker, identity-based removal, callback order, setup-error cleanup, tuple/context-manager/close compatibility and normal-exit fallback survive. Its conftest changes are the RESID imports/helpers, scope delegation and strict retry; the cleanup module changes only its threat-model docstring.
- RESID intent survives: `_remove_project_tmp` retains its original strict `shutil.rmtree` behavior and idempotence. `_project_tmp_scope` and `project_tmp` now allocate exclusively through the recorded owner. Both intentional SQLite/lease leaks passed their assertions that teardown raises `PermissionError` with **WinError 32**, the tree remains while the handle is live, and removal succeeds after release. The two owner warnings are expected, not swallowed leak evidence.
- The fixture parent's warn/refuse semantics remain in `OwnedFixtureDirectory` and registry cleanup. `project_tmp` deliberately becomes stricter when deletion leaves its tree; this preserves RESID's failure meaning. Ordinary pass, body failure, read-only tree, setup-error and atexit coverage passed.

## Safety and sibling sweep

Reviewed `tests/conftest.py:225–257`, especially the new fallback at lines 241–257, through both platform branches of `OwnedFixtureDirectory.cleanup()`.

The retry runs only after owner cleanup leaves the named root present and `samestat` matches its recorded identity plus every ancestor identity. A completed plain-root replacement fails the root comparison; an ancestor replacement or junction/symlink redirection fails an ancestor comparison. Missing ancestors raise before deletion. No pathname alone is promoted to ownership by this fallback. `_remove_project_tmp` remains an unchanged low-level helper used directly only by the two RESID test modules for their own allocated scratch.

Within 170b's exclusion of concurrent same-user renames inside `.tmp/tests`, no path to deletion outside the owned tree was found. Installed CPython 3.12.10's Windows `rmtree` walk classifies existing symlinks and junctions as non-traversed entries and does not chmod files; its POSIX path uses descriptor-based deletion. Thus a surviving descendant link does not make the retry traverse its target, and a read-only shared hard link fails rather than receiving permission repair. The retry provides weaker race protection than the pinned owner adapter: check-then-delete races remain outside the stated accepted scope, not repaired by this merge.

Sibling coverage inspected/executed: root/`.tmp`/`tests` redirects; plain/root replacements; nested/shared/outside/missing-root path authority; descendant junctions; read-only files/directories and shared hard links; pin identity/rename/release; Windows case aliases; generated paths; all four registry setup stages; nested equal trackers; generator closure; child pytest failure/setup errors; atexit; both deliberate live-handle kinds. Seven native symlink cases skipped for WinError 1314. The new scope retry's ownership-refusal branch has code-path review, rather than a dedicated tracked scope-level replacement test; existing replacement tests target the owner directly.

## Coverage table

| Dimension | Evidence / result |
|---|---|
| Merge correctness and both parent intents | Combined merge diff, first-parent tests diff, fixture-parent conftest and scoped second-parent diff; preserved as detailed above |
| Coverage/meaning preservation | Existing first-parent tests unchanged; new fixture tests unchanged from fixture parent; intentional strictness reconciles parent semantics |
| Ownership, containment, evidence binding | Exclusive allocation, recorded dev/ino, ancestor checks and fail-before-retry path inspected; ownership regressions passed |
| Platform/protocol and API use | Installed Python 3.12.10 source plus inherited Win32 research; Windows exercised, POSIX source-only |
| Failure paths and lifecycle | Pass/body failure/setup failures/close/tracker/atexit/child pytest tests passed; intentional handle refusal retained |
| Security and secrets | No credential inspection or production authority changes; no network calls; loopback tests excluded |
| Leaks and cleanup | `.tmp/tests` empty before and after; reviewer scratch removed after workers exited |
| Configuration/literals | Test-only scope; row-by-row audit below; no runtime schema/profile/dependency delta |
| Documentation and research | Threat model stated in module docstring; inherited research/audit present; limits remain explicit |
| Regression tests | 490 passed + corrected origin assertion 1 passed; 7 privilege skips; exclusions below |
| Quality/performance and release | No inference or performance claim; no release actions authorized or performed |

## Research evidence

| Question | Source/version | Read | Finding / evidence class |
|---|---|---|---|
| Does fallback traverse static links/junctions or repair shared files? | Installed CPython 3.12.10 `Lib/shutil.py`, `rmtree`/`_rmtree_unsafe`, and `Lib/os.py`, `_walk` | Raw local source | Windows walk uses `_walk_symlinks_as_files`, excludes `entry.is_junction()`, unlinks files without chmod; POSIX fd branch present. Source-verified; native POSIX not_run. |
| Are pinned Windows deletion and permission guards justified? | `TEST_FIXTURE_CLEANUP_TASK.md`, Research evidence / Configuration audit; Win32 CreateFileW and SetFileInformationByHandle sources recorded there | Existing research summary; project adapter raw | Reused prior API research; no online re-fetch. Native pin/junction/read-only/handle regressions passed in this review. Documented inherited evidence plus current experiment. |
| Are setup exceptions and finalizer order covered? | Installed pytest 9.1.1 `_pytest/fixtures.py:994–1020`; registry helper; tracked lifecycle tests | Raw local source and tests | Yield finalizer added after first successful `next`; explicit setup exception cleanup required and retained. Source-verified plus current experiment. |
| What protection is accepted? | User assignment; `fixture_cleanup.py:1–5`; task's R2-F1/R2-F2 record | Raw | Concurrent same-user renames inside `.tmp/tests` during tests excluded by 170b. Accepted scope, not evidence that races were fixed. |

## Configuration audit

**Configuration impact: None at runtime.** Only test helpers/tests changed; model/provider/device/resources/inference/network/schema/profile/dependency settings are unchanged. Examples/profiles and production override tests are inapplicable. Relevant test behaviors and retained literals are audited individually:

| Value/behavior | Configuration path; validation | Example/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|
| `.tmp/tests`, direct-child ownership, recorded root/ancestors | N/A; absolute/no-`..`, no redirect, exclusive allocation, dev/ino comparison | N/A | F1 generated/shared/nested/outside/redirect/replacement cases | safety-bound |
| New strict retry after warning | N/A; remaining tree + root/all-ancestor identities before original strict remover | N/A | Operator success/failure/idempotence; SQLite and lease WinError 32; refusal branch reasoned | safety-bound |
| Filesystem link/shared-inode permission rules | N/A; lstat/reparse guards, nlink=1 for Windows file chmod, fd-bound POSIX directories | N/A | Native junction/read-only/shared-hard-link cases; symlinks skipped explicitly | safety-bound |
| Win32 flags/disposition, OS error tokens | N/A; named API constants and native error behavior | N/A | Pin identity/rename/release and deliberate handle refusals | protocol-bound |
| Tracker/register/setup-exception/tuple/close/atexit behavior | N/A; allocation registered before store setup; cleanup identity and finally | N/A | Four setup stages, nested equal lists, child pytest, normal-exit tests | test-only |
| Digest/name slicing, UUIDs, synthetic store/payload limits, 30/60-second child bounds, 30 examples, worker count | N/A; bounded labelled test artifacts | N/A | Unchanged fixture-parent regression file and affected caller tests | test-only |

## Commands and results

Interpreter: canonical read-only `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python 3.12.10, pip 25.0.1, pytest 9.1.1, xdist 3.8.0. Import assertion confirmed `image_correction.__file__` belongs to this worktree's `src`. Children in the fixture regressions independently assert selected import origin.

Inspection included `git show --cc 8043f3a -- tests/conftest.py tests/fixture_cleanup.py`, `git diff 40beece 8043f3a -- tests`, `git show 8043f3a^2:tests/conftest.py`, scoped second-parent diff, and `git diff --check 40beece 8043f3a -- tests` (passed). Importers found with `rg -n -i 'conftest|registry_authority_fixtures' tests --glob '*.py'`.

Top-level test environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; `TEMP` and `TMP=<worktree>/.tmp/review-fixture-merge/temp`; `HYPOTHESIS_STORAGE_DIRECTORY=<worktree>/.tmp/review-fixture-merge/hypothesis`. The required fixture module's own child tests override TEMP/TMP, child basetemp/cache and Hypothesis storage into their owned `project_tmp` trees below `.tmp/tests`; this existing test behavior was not modified, and those trees were removed by fixture teardown. No dependency writes/installations.

Executed once with the canonical interpreter:

```text
python -m pytest
  tests/unit/test_fixture_cleanup.py tests/unit/test_correction_review_operator.py
  tests/unit/test_r3_handle_ownership.py tests/unit/test_reviewed_placement.py
  tests/unit/test_ci_failure_invariants.py tests/unit/test_gemini_correction_route.py
  tests/unit/test_openai_images_correction_route.py tests/unit/test_relation_envelope.py
  tests/unit/test_reviewed_authorizations.py tests/unit/test_reviewed_authorization_bindings.py
  tests/unit/test_visual_composition.py tests/unit/test_wp10_requalification_script.py
  -n 2 --basetemp=<worktree>/.tmp/review-fixture-merge/pytest
  -o cache_dir=<worktree>/.tmp/review-fixture-merge/pytest-cache
  -o pythonpath=<worktree>\src -k "not (<excluded names below joined with or>)" -q
```

Result: **490 passed, 7 skipped, 1 failed, 2 expected warnings in 46.63 s**, exit 1. Reviewer invocation defect: pytest's ini parser consumed backslashes in the absolute `pythonpath` override, corrupting the expected path in `test_relation_import_origin_is_the_selected_source_tree`; actual import origin remained correct. No project defect was inferred.

Reran only that failed node with `-n 2 --basetemp=<worktree>/.tmp/review-fixture-merge/pytest-origin -o cache_dir=<same cache> -o pythonpath=<worktree-forward-slashes>/src -q`: **1 passed in 3.71 s**, exit 0. Final selected coverage: **491 passed, 7 skipped** across the initial run and this one-node correction; the full selection was not repeated.

## not_run and cleanup

- Nine network-mock functions in `test_openai_images_correction_route.py` excluded by exact `-k` names: `test_verified_candidate_awaits_review_and_seed_reaches_the_server`, `test_flux_character_cap_refuses_before_images_edit_transport`, `test_max_resolution_sends_a_downscaled_canvas_through_the_real_executor`, `test_a_downscaling_route_sends_only_the_planned_downscale`, `test_source_reuse_candidate_is_rejected_and_routes_are_exhausted`, `test_every_http_error_class_ends_the_job_for_review_without_retry`, `test_timeout_truncated_and_oversized_responses_end_for_review`, `test_cancel_during_a_slow_request_cancels_the_job_and_releases_ownership`, `test_candidate_deadline_cancels_the_request_and_times_the_job_out`. They start real loopback sockets and conflict with the no-network constraint, despite using dummy credentials.
- Seven symlink cases skipped because native creation privilege is unavailable. Native junctions executed; skips are not link qualification.
- Full suite, CI, native POSIX, GPU/model/provider/cloud, quality and performance runs: not_run by scope/platform. No additional tests, mutants or explore-profile replay: only the authorized selected tests ran; unchanged author/reviewer mutant evidence was not replayed. Concurrent rename residuals R2-F1/R2-F2 remain excluded, not reclassified as fixed.
- Before and after the selected runs, immediate entries of `<worktree>/.tmp/tests` were `[]`: no new entries. All pytest workers/children finished before scratch cleanup. Containment and every scratch entry's non-link identity were checked before per-entry deletion; no junction/link was traversed. Removed **1,027 files, 307 directories, 13,611,705 file bytes**; reviewer scratch absent. No pre-existing scratch or shared `.tmp/tests` container was deleted. Console results are preserved here; scratch logs were removed.

## Handoff

- **Current status:** PASS in Windows CPU scope at merge `8043f3a`; no blocking merge findings. Reviewed tracked files unchanged; only this report added.
- **What was already done:** Both-parent comparison, single-pass class/dimension review, permitted importer tests, corrected one command-path assertion, before/after leak check and scratch cleanup.
- **What the next agent must do:** PM may accept this merge under 170b; retain native POSIX/symlink/network coverage limits for the authorized integration/CI stage.
- **What must not be repeated:** Full-suite worktree runs, already-passing selected tests without a delta, original backslash ini override, out-of-scope rename-race redesign, WinError 5 suppression, credential inspection, commit or push from this assignment.

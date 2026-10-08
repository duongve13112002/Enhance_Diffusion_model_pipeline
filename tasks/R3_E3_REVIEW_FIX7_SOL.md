# R3-E3 fix 7 independent Sol delta re-review

**VERDICT: FAIL.** Six merged repair items are fixed. Item 5 restores identity-checked private-tree removal, but the new unconditional removal deletes scratch after child/descendant closure fails. This is one reproduced P2 regression in changed code (G5). The authorized suite passes; it does not cover this failed-reap schedule. No P0/P1 or unchanged-code review miss is asserted.

Assignment: fresh GPT-6.1 Sol review, high effort, round 2 / final review round of this attempt chain. Reviewed `a1a2222..f608ad7`; actual HEAD `f608ad7ebe7201f2e4268eafa61a644acac1db08`, branch `r3-a2-digest-v2-20261007`, Windows, Python 3.12.10 x64, 2026-10-08. The parallel fix-7 Claude review was not read or coordinated. Both prior fix-6 reviews and the PM-merged fix-7 brief were read. No existing tracked file, index, commit or push was changed. This new report is the requested deliverable.

## Scope, plan and gates

Decision 112.5: only the sixteen delta paths, seven merged items, changed-line regressions and their relevant callers. Plan executed: inspect ownership and original fault schedules; replay pre-release close interruption; simulate the retaining adapter against shared tests; check Linux-target typing; verify the four scope additions against actual import closure/digest code; inspect and probe restored scratch identity, containment and lifecycle; run the eight authorized modules and at most three mutants; record configuration/literal audit and attempt only reviewer-owned cleanup. Existing runtime/configuration/central documentation was not edited.

**Configuration impact:** review only. No schema/profile/dependency/model/provider/device/budget/timeout value is introduced. Runtime delta affects native handle lifecycle, cleanup capability preflight, retained diagnostics, private scratch finalization and source-evidence scope. Existing `ComparisonConfig` and embedding service schemas/profiles remain authority, including `source_root`, `output_parent`, `cache_parent`, `temp_parent`, backend profiles/interpreters and `manifest_binding.path/sha256`. The mandatory task-template configuration/research fields are covered below. The implementation handoff contains both required tables.

**Research required before code:** no implementation authorized. Reuse the task's Win32/Python primary-source evidence; inspect installed-version calls, ownership state, B3 remover, exception control and AST/subprocess closure. No upstream refresh/network request was authorized or made.

## Research evidence

| Question | Source/version, raw or summary | Finding | Evidence class |
|---|---|---|---|
| Win32 ABI, sharing, identity and close | Fix-6/fix-7 primary-source tables in `tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md`; Microsoft CreateFileW/GetFileInformationByHandleEx/FILE_ID_INFO/SetFileInformationByHandle/CloseHandle summaries; raw adapter at f608ad7 | Existing pointer-width HANDLE, explicit DWORD/BOOL, full identity and reparse/share rules remain. Exceptional close cannot establish release or safe numeric retry. | Reused documented evidence; raw source; current native experiment |
| Python boundary and finalizer semantics | Python 3.12.10 installed environment; raw ctypes/importlib/msvcrt access and `sys.exception()` use; author `reports/python-api.txt` evidence described in handoff | Dynamic import resolves the Windows-only module; borrowed descriptor handle remains an integer. Active exception capture preserves the exception reaching the new finalizer. Linux typeshed boundary is tested separately. | Source-verified; CPU experiment; no upstream refresh |
| POSIX policy | PM-merged instruction and fix-7 brief; raw RetainingFileOwner/parent/variant/shared-test helper | Missing ownership-bound delete support means preflight refusal before staging/compute; defensive transactions retain/report aliases. | User decision; source-verified; retaining-adapter experiment |
| B3 ownership/threat model | Decision 170b in fix-7 brief; unchanged `b3_cluster_smoke.py:750-832`; changed E3 finalizer | Identity/link checks protect registered run-private trees under the stated rename exclusion. They do not establish child closure. The restored call has no such gate. | Source-verified; native filesystem and labelled lifecycle experiments |
| Evidence import/hash closure | Raw five entry roots, `config.py:56`, embedding artifact imports, scope constants/hash functions and `test_evidence_hash_scopes.py` at f608ad7 | All five scopes reach tracked_inputs; cleanup adapter is unreachable. Adding the missing dependency changes digests. | Source-verified; AST traversal and real digest experiment |

The documented Win32/Python claims above reuse repository evidence; they are not claimed as newly fetched upstream documentation or live inference qualification.

## Per-item disposition

| PM item | Disposition | Evidence |
|---|---|---|
| 1. G3 keeper/delete handles lost on closure-before-release failure | **Fixed.** | `e3_file_cleanup.py:133-181,199-232`: owned/released/uncertain records and strong `RETAINED_OWNERS`; exception evidence survives staging. Original twelve native schedules replayed: manifest/profile x published/partial/keeper x normal/original KeyboardInterrupt. Native FILE_ID_INFO proves the selected pre-release handle remains live, and the persistent owner/uncertain role record retains it. Other owners close; calling owner.close again does not retry it. Tests also cover 24 native before/after schedules and 72 labelled OSError/KeyboardInterrupt/CancelledError boundary schedules. |
| 2. G4/F1 unsupported POSIX preflight and platform-aware shared contracts | **Fixed.** | Parent preflight at script:1366; variant preflight at :1046 before verify/staging/scratch/resource/compute. Direct preflight tests prohibit those operations and check failure reason. Retaining factory simulation over fix5, tracked-inputs, comparison and child shared tests: **304 passed**. Shared staging helper checks retained bytes/paths/reasons and first-body-error identity; no blanket skip of shared fault coverage. Normal Windows eight-module run: 591 passed. |
| 3. F2 mypy --platform linux | **Fixed.** | `e3_file_cleanup.py:49-50,73-96` uses explicit Any at Windows-only ctypes/msvcrt boundaries and integer return. Independent original targeted `mypy --platform linux ... e3_file_cleanup.py`: success, one source file. Author dual-platform delta evidence was inspected; broader static checks were not redundantly rerun. |
| 4. tracked_inputs omitted from evidence scopes | **Fixed.** | Four additions at flux2_private_http:293, gemini_reference_smoke:212, images_edit_served_evidence:294, qwen21_qualification:373. Exact full import/subprocess closure tests pass for all five resulting scopes; independent closure/digest probe confirms reachability and changed hashes. Detailed assessment below. |
| 5. Restore B3 private scratch removal with identity checks under decision 170b | **NOT FIXED overall: normal/identity paths repaired, new G5 lifecycle regression.** | Normal variant cases remove registered TLS/cache/temp scratch and preserve profile/evidence lifetime. Three independent run/cache/temp identity substitutions and an inserted native junction refuse before removing any tree. But changed script:1322 also removes all three trees after failed reap; four labelled schedules reproduce G5. Containment details below. |
| 6. Two surviving mutants | **Fixed.** | Independently remove capture's keeper-vs-descriptor comparison and set OPEN_REPARSE_POINT=0: each new tracked control fails on its intended assertion, no setup/import failure. Third reviewer mutant drops persistent registry insertion and is also killed. All copied-source origins asserted. |
| 7. Ignore generated local JSON and partial files | **Fixed.** | `.gitignore:20-23` admits only generated `r3-e3-*.local.json` plus exactly 32 lowercase hex UUID partials for local JSON/YAML; existing local YAML rule remains. Four git check-ignore cases pass; ordinary inputs, unrelated partials and malformed UUID partials remain visible. Actual parent/profile generated naming matches the rules. |

## Findings

### G5 — P2 — Private scratch deleted while descendant ownership remains unresolved

**Class:** lifecycle / cleanup authorization after failed process closure. **Changed location:** `scripts/r3_e3_compare_embeddings.py:1317-1322` (unconditional restored `owned.remove()` after the resource-finalizer try/except). Relevant caller: :1151-1152; unchanged native process reaper: :484-515, especially :507-508. **Reproduced**, with real Windows tree creation/removal and labelled process/HTTP/GPU doubles; no actual child service, GPU, model, provider or network call.

**Steps:**

1. Use the existing `test_live_variant_request_failure_reaps_and_preserves_evidence` harness as an allowed reviewer probe, retaining its production run_variant/profile/configuration/scratch code and dependency doubles. Put `b'labelled running child scratch'` (30 bytes) in each registered run, cache and temp tree.
2. Request fails; the reaper raises `RuntimeError('owned descendants remain')` before returning closure evidence. Repeat with PermissionError and KeyboardInterrupt at the same boundary. All three schedules preserve the reaching reaper exception and delete the scratch nonetheless.
3. For the fourth schedule, call the actual unchanged `reap_tree` through its wrapper. Labelled parent.wait returns; labelled psutil.wait_procs reports the same descendant alive before and after kill. This traverses the actual `if remaining: raise RuntimeError('owned descendants remain')` branch. GPU/port doubles remain baseline/free: an idle descendant need not own a listening port or VRAM.
4. Observe finalizer execution and the filesystem. Replay the first three schedules using only the script from base `a1a2222` as a control, keeping current package imports. Base retains the trees; the oracle asserting the new wrongful deletion fails in all three controls.

**Observed:** current events are `doctor, http-close, reap, [kill-descendant], scratch-remove`. All registered `.tmp/b3-*`, `.cache/e3/b3-*` and `.tmp/e3/<variant>` trees disappear; cleanup.json says `scratch_removed_bytes: 90`, `port_free: true`, `vram_returned: true`, with no `scratch_retained`. No successful reaper completion/descendant-closure record was obtained. The actual-reaper probe directly reaches the remaining-descendant branch. Base cleanup.json instead says zero removed bytes and three retained tree paths; the run still exists. Probe output is archived in `reap-siblings.txt`, `reap-real-path.txt`, `reap-base.txt`, with full small probe/harness sources in `probe-sources.txt`.

**Expected:** retain every scratch tree that an unresolved owned child/descendant may still use. Successful identity/link preflight authorizes removal of the intended tree, but cannot authorize removal before its users stop. The project rule explicitly forbids deleting a tree used by a running task. Port/VRAM return is separate evidence and cannot prove process closure. Still attempt unrelated safe finalizers and write truthful retained-scratch diagnostics.

**Root cause / sibling sweep:** `cleanup.update(reap_tree(...))` records evidence only after successful return. The new finalizer calls the remover regardless of whether that return occurred; `cleanup.get('exit_code', 0)` also supplies no closure proof when the reaper raised. Capturing a resource-finalizer error then proceeding to removal has the same missing gate even when resource checks themselves fail. `OwnedScratch.remove()` checks tree identities/links, not active E3 child ownership; this E3 caller does not register the process in its child_owners fields. Three reaper exception classes and the actual remaining-descendant path were exercised; successful/failed request, timeout, interrupt, child-exit, setup/doctor and scratch-before/after schedules are covered by the tracked suite. Concurrent namespace swaps are unnecessary for this reproduction, so decision 170b does not exclude it.

**Minimal fix:** track affirmative completion of owned child/descendant shutdown independently of resource checks. After a start, remove dependent scratch only when that closure is established; otherwise retain/report it. Scratch acquired before any child starts remains removable. Preserve the reaching primary error and deterministic secondary aggregation; do not turn a failed reaper into success based on free port/baseline VRAM. Add focused remaining-descendant and interrupted/failed-reaper regression tests that assert byte-identical scratch survives, plus the no-child and successfully-reaped removal controls. The restored call is new destructive behavior: this is a delta regression, not an unchanged P2 review miss. The pre-existing request-vs-reaper exception selection in owned_process is not counted as a new finding.

## Four evidence-scope additions

| Declaration | Exact closure result | Short real dependency path |
|---|---|---|
| gemini_reference_smoke.IMPLEMENTATION_FILES | 159 unique files, exact equality | gemini_reference_smoke -> config -> tracked_inputs |
| flux2_private_http.IMPLEMENTATION_FILES | 159 unique files, exact equality | flux2_private_http -> config -> tracked_inputs |
| qwen21_qualification.HTTP_IMPLEMENTATION_FILES | 159 unique files, exact equality | qwen21_qualification -> config -> tracked_inputs |
| images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES | 161 unique files, exact equality | images_edit_qualification -> config -> tracked_inputs |
| Derived CAPACITY_ONE_IMPLEMENTATION_FILES | 162 unique files, exact equality | images_edit_capacity_one_qualification -> config -> tracked_inputs |

Embedding artifact modules also import tracked_inputs. Traversal includes conditional/function/literal dynamic imports and project subprocess entries, independently seeded from entry roots plus package initialization. `e3_file_cleanup.py` is not reachable from any of these five roots and should not be added to them; E3 directly imports it and its unchanged source_hashes inventory already covers every package .py file.

The independent scope probe runs each actual production digest function with the current declaration and with only tracked_inputs removed: all five hashes differ (`scopes.json`). Thus these additions change future evidence hashes, including capacity-one through its derived scope. The changed declaration files themselves also participate in code binding. Existing evidence hashed against older scopes/code must be treated as historical/stale and requalified as required; no historical report was rewritten or rebound here. No runs inventory or live requalification was performed. The changed lazy-CLI severity assertion matches actual function-local correction_production imports; full AST closure still follows those imports, so the test change grants no hashing exemption.

## Restored B3 containment and identity

The remover is restricted by the E3 caller to three exclusively registered, identity-recorded trees: random `.tmp/b3-<timestamp>-<nonce>` for TLS/dummy tokens/leases; configured `.tmp/<temp_parent>/<variant>`; and configured `.cache/<cache_parent>/<same random b3 name>`. It is **not literally all under .tmp**: the run-private cache subtree is under `.cache`, consistent with the existing configuration and fix-7 brief. It does not remove the .tmp/.cache parents, shared configs/evaluation names, source, models or retained runs evidence.

`ComparisonConfig.resolve_paths()` confines temp_parent to .tmp and cache_parent to .cache. `OwnedScratch.add_tree()` refuses pre-existing trees and records st_dev/st_ino; `assert_run()` validates the random direct-.tmp run identity; remove preflights every registered tree/descendant for links and identity before any rmtree. Independent substitution of each run/cache/temp tree and native junction insertion preserve foreign bytes and other owned trees. Concurrent same-user namespace replacement during the run remains excluded by decision 170b; no stronger race guarantee is claimed. These containment/identity checks pass. G5 is the separate active-user lifecycle failure.

## Coverage

| Dimension | Evidence | Result / limit |
|---|---|---|
| Seven merged classes / changed lines | All sixteen delta paths, prior reports, author handoff and scoped consumers | Six fixed; item 5 blocked by G5 |
| Native handle release uncertainty | Original 12 native schedules; tracked 24 native + 72 double boundary schedules | Persistent owner and metadata, no blind retry, other owners attempted, first interrupt preserved |
| Acquisition/identity/share/reparse/nesting | Authorized fix5/fix6/fix7 tests; capture/flag/registry mutants | No changed-line deletion or metadata regression found |
| POSIX setup and shared entry/failure contracts | Retaining factory simulation of four shared modules; direct preflight/defensive retention tests | 304 passed; actual Linux/CI not_run |
| Portable typing | Targeted original Linux mypy command; author delta results | F2 fixed; no Linux runtime claim |
| Evidence binding | 63 authorized scope tests, raw import/hash code, five-scope closure/digest probe | Exact equality; future hashes change; no rebinding |
| Private scratch identity/link/containment | Normal variant suite; run/cache/temp replacement + native junction probes | Checks pass; active-child deletion G5 |
| Finalizer failures | Tracked scratch-before/after/request+scratch cases; four failed-reap schedules and base control | Reaching primary is retained by new finalizer; missing child-closure gate G5 |
| Config/literals/security | Audit below; root/source/env gates; exact generated-name rules | No new deployment default/substitution/dependency; no credential inspection |
| Model/provider/device/concurrency/metrics semantics | Existing comparison and child CPU contracts within authorized set | No changed choice/algorithm; no live qualification |
| Scope / source / Git isolation | Per-process origin checks, copied mutant origins, initial/final Git checks | Canonical venv read-only; worktree source; no tracked edits/commit/push |

## Row-by-row configuration audit

| Operational value / behavior | Configuration/source and validation | Example/profile | Override or failure evidence | Literal class / disposition |
|---|---|---|---|---|
| Family/variant/task/format | Existing ComparisonConfig.backends/embedding schemas, unchanged | E3 + both embedding service examples | Existing binding/profile/overlay tests in authorized modules | configurable; no delta setting |
| Approved artifact identity | Existing manifests/hash binding, unchanged | Same profiles/manifests | Tracked-input/bootstrap binding controls | artifact-bound; no substitution |
| Provider/endpoints/ports/model paths | Existing backend/service profiles, root/endpoint admission unchanged | Same profiles | Existing overlay/custom-path tests | configurable; unchanged |
| Device IDs/dtype/RAM/VRAM | Existing embedding schema and comparison resource bounds | Same profiles | Existing CPU-reference/overlay/configuration tests | configurable; unchanged |
| Workers/concurrency/batch | Existing worker_count/microbatch/comparison limits | Same profiles | Existing latency/overlay/capacity controls | configurable; unchanged |
| Geometry/steps/guidance/strength/seed/token budget | Existing embedding/calibration values; editor geometry N/A | Same profiles | Existing calibration/configuration tests | configurable; no delta inference choice |
| Retry/deadline/poll/sample/resource bounds | Existing ComparisonConfig validation | E3 example/non-default fixture config | Timeout/latency/lifecycle controls | configurable; unchanged |
| Source/output/cache/temp/interpreter and staged paths | Existing ComparisonConfig.resolve_paths + manifest_binding.path/sha256 + staged_input admission | E3 example, service examples and custom test roots | Escape/link/dirty-input/frozen-byte/overlay controls | configurable; containment passes |
| Handle owned/uncertain/released state, empty/None ownership sentinels | OwnedHandle, _close_handle, keeper liveness guard | Automatic Windows adapter | Native/double before/after schedules and later-removal refusal | safety-bound; fixed |
| Persistent uncertain-owner retention / no numeric retry | RETAINED_OWNERS/_retain/_close_handle | Same adapter | Original native replay; M3 killed | safety-bound; fixed |
| Handle roles and fixed metadata keys/reasons | append_cleanup_errors/failure_reason/staged_input | failure.json | Role/path/state/order assertions, root-relative normalization | protocol-bound; fixed |
| Automatic removal-support capability | FileOwner.supports_removal/require_removal_support | Parent + standalone variant | Preflight forbidden-operation tests; retaining simulation | safety-bound; fixed |
| Unsupported diagnostic strings | CleanupUnsupportedError/failure_reason | Preflight/staging failure evidence | Exact headline + retained byte/path controls | protocol-bound; fixed |
| Dynamic Win32 ctypes/msvcrt lookup and integer boundary | NativeWindowsApi; external ABI unchanged | Windows adapter | Native suite and Linux mypy | protocol-bound; fixed |
| Win32 flags, widths, classes, full ID and missing-code allowlist | Existing named protocol constants/ctypes structures | Windows adapter | Native controls, exact flag assertion, M1/M2 | protocol-bound; preserved |
| Private registered-tree identity/link/exclusive creation | OwnedScratch + configured cache/temp parents | E3 loopback scratch | Normal teardown, three foreign-identity probes, native junction | safety-bound; identity passes |
| Scratch removal after dependent child closure | Newly restored run_variant owned.remove() | Same profile | Four failed-reap probes + base control | safety-bound intended invariant; **implementation FAIL G5** |
| scratch_removed_bytes/scratch_retained/failure reason | cleanup.json fields | Same profile | Tracked normal/before/after controls; G5 evidence | protocol-bound; counts truthful, lifecycle unsafe G5 |
| Active exception capture and ordered finalizer errors | run_variant sys.exception/append_cleanup_errors | Same profile | Request/interrupt/request+scratch controls | safety-bound; no new first-primary replacement found |
| Evidence scope filenames / derived capacity-one scope | Four declarations; exact AST/subprocess closure | Existing evidence schemas | 63 scope tests + five digest comparisons | protocol-bound; fixed |
| Generated local JSON/UUID partial grammar | .gitignore | Generated configs/evaluation names | Four check-ignore controls | protocol-bound; fixed |
| Fixture flags/bytes/identities/hooks/messages/synthetic process state | Labelled test/probe/mutant code only | No deployment profile | Authorized tests and archived probe sources | test-only |

All retained changed-path literal families are classified above. No hidden material operational default or ignored new configuration field was found. G5 is a missing safety/lifecycle gate; making it configurable would not repair it.

## Commands and results

Let `WT=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2`, `PY=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `R=WT/.tmp/review-e3fix7/sol`. Every command used PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=WT/src (forward slashes), TEMP/TMP=R/temp, local Hypothesis storage, CUDA_VISIBLE_DEVICES=-1. Every pytest run passed `-o pythonpath=WT/src`, local cache_dir and an R-contained unique basetemp; the retaining plugin added its local directory to pytest's pythonpath solely to load the plugin. No xdist run exceeded two workers. Mutants replaced PYTHONPATH and -o pythonpath with their copied src and asserted both package/adapter origins.

| Command / selection | Result | Small evidence under R/reports |
|---|---|---|
| Canonical Python import/site/pip origin assertion | Python 3.12.10; user site disabled; package from WT/src; interpreter/pip from canonical .venv | Interpreter/origin output recorded in review; each test worker also asserts source |
| `PY -m pytest tests/unit/test_e3_fix7.py tests/unit/test_e3_fix6.py tests/unit/test_e3_fix5.py tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_evidence_hash_scopes.py -o pythonpath=WT/src -o cache_dir=R/cache -n 2 --basetemp=R/selection -q --tb=short` | **591 passed**, 54.63 s | selection.txt |
| `PY -m pytest R/test_probes.py ... --basetemp=R/probes -q --tb=short` (original pre-release close schedules, new ownership assertions) | **12 passed**, 2.17 s | probes.txt; probe-sources.txt |
| `PY -m pytest tests/unit/test_e3_fix5.py tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py -p retaining_plugin -o pythonpath="WT/src R" ... --basetemp=R/retaining -q --tb=short` | **304 passed**, 8.24 s | retaining.txt; probe-sources.txt |
| `PY -m mypy --platform linux --cache-dir R/mypy-linux src/image_correction/e3_file_cleanup.py` | **Success**, one source file; only unused unrelated override note | mypy-linux.txt |
| `PY -m pytest R/test_failed_reap.py ... --basetemp=R/reap-siblings -q -s --tb=short` (three direct reaper faults) | **3 wrongful-deletion reproductions**, 2.49 s; each deletes 90 bytes | reap-siblings.txt |
| Same probe against `git show a1a2222:scripts/r3_e3_compare_embeddings.py` via E3_RUNNER_PATH, first three schedules | **3 expected oracle failures**: base retains trees, no new deletion | reap-base.txt; base cleanup.json inspected |
| `PY -m pytest R/test_failed_reap.py -k actual_reaper ... --basetemp=R/reap-real-path -q -s --tb=short` | **1 wrongful-deletion reproduction**, 2.40 s; actual remaining-descendant branch | reap-real-path.txt |
| `PY -m pytest R/test_scratch.py ... --basetemp=R/scratch -q --tb=short` | **4 passed**, 2.01 s; three identity replacements + native junction | scratch.txt |
| `PY R/scope_probe.py` | Exact five closures, real hash sensitivity, cleanup unreachable | scopes.json; probe-sources.txt |
| `PY R/run_mutants.py` (three one-line mutations, one focused tracked test each) | **3 killed**, each one intended assertion failure | mutants.json; M1-capture.txt, M2-reparse.txt, M3-drop-registry.txt |
| `git status --short`, `git branch --show-current`, `git rev-parse HEAD`, `git diff --check` | Initial clean at supplied HEAD/branch; no existing tracked modification | Final status below |

The failed-reap tests assert the observed defect, so their pass counts mean successful reproduction, not acceptance. The historical oracle failures are intended controls. Several reviewer harness setup errors were corrected before the final reproductions (standalone tests import path, scratch source indentation, missing future annotations); those setup attempts are not behavioral evidence or mutant kills.

Author evidence sampled: both previous round-1 findings; fix-7 historical/regression report (89 failures/one control at older runtime); capture/reparse mutant logs; retaining simulation summary and Linux delta mypy result. Unchanged broad historical fault suites/mutants were not replayed beyond the explicitly requested schedules and three focused review mutants.

## not_run

Actual Ubuntu/Linux execution and CI; full repository suite; live E3/service runs; GPU/model/provider/network/paid calls; quality/performance/VRAM acceptance; ReFS/FAT/SMB; upstream documentation refresh; real OS CloseHandle failure (fault boundaries are labelled injections around real handles). No secret directory was opened, searched, read, copied, hashed or staged. No installs or canonical environment writes. Additional author lint/win32/broad mypy and old mutants were not redundantly replayed. No independent parallel fix-7 reviewer result was consulted.

## Scratch and Git disposition

Only this review's `R` was inventoried; other review/implementer roots were not cleanup targets. Metadata traversal stops at protected names and links before inspecting contents. No links found. Twenty-three eligible top-level targets total **20,516,011 visible bytes**. Eight test-root targets were excluded because they contain 533 protected-name directories (including test-owned runs/.venv/.secrets shapes); protected contents were not inspected. Their visible unprotected metadata total is 2,437,363 bytes. Small cited reports and probe source archive are retained intentionally.

One native PowerShell deletion request verified every resolved absolute target remains below R and rejects reparse targets, then used Remove-Item -LiteralPath. **Automatic approval review rejected that action before process creation as “blocked by policy”. Zero bytes reclaimed; all scratch remains.** No retry, escalation, alternate deletion or policy bypass. Inventory is `R/reports/cleanup-inventory.json`. All test/static/mutant processes launched by this review have completed; no service/model process was launched. Native probe handles were manually released only where the injection itself proves CloseHandle was never called; uncertain production handles were never blindly retried.

Final Git state: branch `r3-a2-digest-v2-20261007`, HEAD `f608ad7ebe7201f2e4268eafa61a644acac1db08`. No existing tracked file or index changes; only new untracked `tasks/R3_E3_REVIEW_FIX7_SOL.md` is intended. No commit or push.

## Handoff

- **Current status:** REVIEWING complete; **FAIL**, one new P2 changed-line lifecycle regression G5. Round 2 is the last review of this attempt chain; no further fix/review is authorized by this report.
- **What was already done:** seven-item delta assessment, 591-test allowed suite, original twelve native close schedules, 304 shared retaining tests, Linux-target mypy, four scratch identity/link probes, four failed-reap reproductions/base control, exact five-scope/digest verification and three killed mutants; full configuration/literal audit and owned-scratch inventory.
- **What the next agent must do:** PM applies the final-round decision policy: redesign the scratch-removal lifecycle with affirmative child/descendant closure as a new attempt, or triage only with concrete evidence that the remaining issue is fail-closed. Current G5 deletes still-owned scratch and is not accepted as fail-closed. Preserve historical evidence; run actual Ubuntu/CI and separately authorized live qualification at integration. Remove eligible reviewer scratch only when policy permits.
- **What must not be repeated:** unconditional deletion after failed reaping; equating port/VRAM return with process closure; blind uncertain-handle retries; shared-name pathname removal; weakening identity/share/reparse or import closure; rebinding old hashes; extra broad tests/mutants/review rounds; changing tracked files/central docs here; commit/push/live/GPU/provider/network/secret access; cleanup-policy bypass or deleting another reviewer's scratch.

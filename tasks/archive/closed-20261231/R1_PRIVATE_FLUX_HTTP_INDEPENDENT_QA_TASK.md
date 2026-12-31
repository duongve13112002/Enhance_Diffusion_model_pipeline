> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Private FLUX HTTP Gate: Independent QA

> [!IMPORTANT]
> Begin only after the HTTP-gate owner hands off a final CPU/static diff. No CPU report or in-process service report qualifies actual GPU/HTTP behavior; live inference remains PM-scheduled separately.

## Task brief

- **Task name:** R1-Private-FLUX-HTTP independent report/runner/admission review.
- **Responsible role:** Independent QA / AI Engineer; not the HTTP-gate implementation owner.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; a third immutable evidence gate controls real model execution, process ownership and truthful concurrency claims.
- **Objective:** Adversarially review the fix for the [private FLUX correction-admission P2](R1_PRIVATE_FLUX_INDEPENDENT_QA_TASK.md) before a real RTX qualification.
- **Current status:** The original three findings below are historical. The 2026-09-23 bounded recheck found the Windows cleanup and bounded-read defects closed at CPU/source level; Linux live qualification now fails closed before GPU work, while cross-session live containment remains unsupported. No HTTP GPU live result exists.
- **What was already done:** The private service remains evaluation-only and can start using two exact component reports. The new correction-only third-report gate and runner are being implemented; Gemini edits are independent.
- **Scope and affected files:** Read owner brief, final diff, new HTTP report/runner, config/schema, CLI, `editor_service.py`, `managed_service_server.py`, `correction_production.py`, editor client, process ownership helpers, examples and focused tests/audit. Run bounded CPU repros if needed; no runtime/config edits.
- **Expected output:** Concrete P0-P2 findings with reproducible source paths/tests or bounded no-finding report, followed by four-part handoff. Separate code/CPU correctness from missing Windows/RTX live evidence.
- **Acceptance criteria:** Check service startup with null third report versus correction rejection; exact report route/service/endpoint/package/component-hash/implementation/config binding without self-reference; project-local path, same-open read, symlink and swap protection; two independent HTTP caller intervals plus observed compatible two-item batch; no capacity=2 or HTTP 200 shortcut; invalid capability refusal before compute; source/mask/prompt/raw-output hashes; truthful CPU/live report type; finite start/readiness/request/teardown bounds; owned process-tree/RAM/VRAM cleanup after success, error, timeout and cancel; no ignored configured field; no FLUX production or `pixel_exact` claim.
- **Constraints and security cautions:** No `.secrets`, model weights, GPU/model process, cloud call, download or private image inspection. Use `.venv` and project-local temp/cache for a CPU test. Do not alter owner files; report high-risk findings to PM before live work.
- **What must not be repeated:** Historical FLUX reports, prior C06 paid/model runs, Qwen embedding v9, generic full CI or independent Gemini QA unless a changed path requires it.

### Configuration impact

None: read-only independent QA. Review the owner's row-by-row `Configuration audit` for the private HTTP evidence path/hash, qualification output/readiness/teardown profile, inherited editor/model/resource/concurrency/inference/deadline/storage settings and every override/failure test. Missing/ignored values are QA findings, not QA-side edits.

## Completion report

- **Work completed:** Reviewed the owner handoff and the HTTP runner/report/validator, config, service-info, process ownership, client, artifact-reader and focused tests. Independently ran `tests/unit/test_flux2_private_http.py` in the project `.venv` with project-local temp: **31 passed in 1.73s**. Ran two bounded test-owned CPU reproductions below; no actual GPU, model, cloud, secret or private image was used.
- **Result and evidence:** Three concrete findings below. The correction path requires the third report while `editor-serve` can launch with only the two component reports; this correctly permits live qualification without admitting a durable candidate. The strict report model rejects CPU-only, one/sequential caller, split batch, foreign route/capability/model, missing raw candidate and false cleanup claims. The runner requests two actual multipart HTTP calls and checks a server-observed two-item batch, wrong-capability admission unchanged, raw hashes, source/config content digests and evaluation-only/pixel-exact restrictions. These CPU/source findings do not qualify physical execution.
- **Important changes and reasons:** Only this independent QA brief was updated; runtime/configuration/test source was not edited.
- **Problems, risks and remaining work:** Findings below block any live FLUX qualification until corrected. Fresh base/in-process/HTTP Windows/RTX reports, product image quality and Linux/H200/physical multi-GPU certification remain unrun.

### P1: Windows Job assignment failure can leave the new server child alive

`run_private_flux_http_qualification()` in `src/image_correction/flux2_private_http.py` assigns `process = subprocess.Popen(...)` before `job.assign(process.pid)`. If assignment raises, its `finally` invokes `_stop_owned(process, job, ...)` with a Job that does not own the child. `_stop_owned()` calls only `job.terminate()` and `process.wait()` twice on that branch; it never directly terminates or kills the unassigned process. A test-owned fake unassigned Job/process reproduced `job_terminate, wait, job_terminate, wait` followed by `TimeoutExpired` while the fake process remained alive. This is a startup failure path that may leak the newly started service process, violating the project's unload rule.

Expected: track successful assignment explicitly. On any assignment failure, directly terminate/kill/reap the specific child PID with bounded escalation; close the Job/log even if cleanup raises, and fail the report. Add a CPU test injecting `WindowsJob.assign()` failure after `Popen` and assert the child is reaped, including a second cleanup failure path. Do not attempt a live model run before this is fixed.

### P1: Linux compute child is absent from the runner's RAM and teardown inventory

`_owned_ids()` and `_owned_tree_gone()` in `src/image_correction/flux2_private_http.py` enumerate `linux_process_group_ids(server_pid)`. That helper in `sam3_process_ownership.py` includes only processes in the server's process group/session. During a real edit, `EditorProcessAdapter._start()` in `editor_process.py` launches the compute worker with `start_new_session=True` on Linux, creating a different group/session. Consequently `_sample_owned()` sums server-group RSS but omits the model worker's RSS, and `_owned_tree_gone()` can declare the tree gone after the server exits without observing the detached compute worker. The worker's parent-death policy is a separate protection; it does not make this report's RAM sample or explicit tree verification complete. The report could claim compliance with the configured 16 GiB process-tree budget without measuring the large model process.

Expected: inventory descendants/owned compute generations across session boundaries with stable PID/start identity, or use an OS containment mechanism that can enumerate the entire owned tree. Fail closed on partial enumeration, then sample aggregate RSS and verify every tracked child exited. Add an Ubuntu CPU test with a dummy server that starts a child in a new session; verify its RSS contributes to the budget and that teardown detects a deliberately lingering child. Physical Linux/H200 evidence remains `not_run`.

### P2: readiness service-info buffers an unbounded body before checking 4 MiB

`_service_info()` uses `httpx.Client.get()` and only afterward tests `len(response.content) > 4 * 1024 * 1024`. HTTPX has already buffered the entire response before the check. The first readiness probe happens before the runner verifies that the loopback port belongs to its owned server PID, so an unrelated process on that port can send an arbitrarily large body. A test-owned `httpx.MockTransport` stream yielded 6,291,456 bytes; `_service_info()` consumed all 6 MiB before raising its 4 MiB-bound error. This is a concrete RAM/bounded-input defect, independent of whether the real service emits small JSON today.

Expected: stream the response and stop reading at the configured protocol limit plus one byte, including chunked/unknown-length bodies. Preserve the exact capability and owned-PID checks after bounded parsing. Add a mock-transport test that counts yielded chunks and proves the reader stops by 4 MiB + one bounded chunk, plus timeout/non-200 paths.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No QA-side runtime value changes | Not applicable: read-only QA | Owner row-by-row audit inspected; three release-blocking gaps above | Three FLUX example profiles inspected | 31 focused tests pass; two independent CPU reproductions and one Linux source-path proof require owner regressions | Not applicable |

## Handoff

- **Current status:** Independent QA complete with P1 Windows unassigned-child leak, P1 Linux detached-worker accounting and P2 unbounded readiness-body findings; HTTP live qualification remains blocked.
- **What was already done:** Reviewed route/report/runner and config evidence, reran 31 focused CPU tests, reproduced Windows cleanup and HTTP buffering gaps, and documented the Linux source path. The original correction-admission P2 is closed in code by the third-report gate.
- **What the next agent must do:** Owner fixes the three findings with targeted Windows/Linux/mocked HTTP regressions and updates its configuration audit; PM independently reviews and reruns cross-platform CPU/CI before scheduling the fresh Windows/RTX component and HTTP live sequence.
- **What must not be repeated:** No model/GPU/cloud/secret work, old component report as HTTP proof, fake live report, production/pixel-exact promotion or generic full-suite repetition during the focused fix.

## 2026-09-23 independent recheck after owner remediation

**Scope and result.** Inspected the owner fix brief, changed runner/ownership source and focused regressions. Ran `tests/unit/test_flux2_private_http.py` using the project `.venv` and project-local `TEMP`/`TMP`/`TMPDIR`: **36 passed, 3 Linux-only skipped in 1.87s** on Windows. Also launched one test-owned, sleeping Python child, made its first `terminate()` raise, called the direct Windows fallback, and confirmed the real child was killed and reaped within a 2-second budget; the `finally` block independently reaped it if the assertion failed. No model, GPU, cloud, credential or private image was accessed. This is CPU/source QA, not an HTTP live qualification.

- **Original Windows P1 — closed at CPU/source level.** `run_private_flux_http_qualification()` records successful Job assignment separately and passes `None` to `_stop_owned()` on assignment failure (`src/image_correction/flux2_private_http.py:531,568-570,631-653`). `_stop_unassigned_windows_child()` escalates from bounded terminate/wait to kill/wait (`:1047-1062`). The focused test checks assignment failure and first cleanup failure, Job/log close, failure artifact and absence of a passing report (`tests/unit/test_flux2_private_http.py:1333-1374,1476-1497`). The independent real-child CPU check additionally confirmed the kill escalation reaped a child after an injected terminate error. A kernel-level kill/reap failure would still cause qualification failure, not a passing report; physical model process-tree teardown remains a live gate.
- **Original readiness P2 — closed at CPU/source level.** `_service_info()` now streams an identity-encoded raw response and checks the 4 MiB bound after each at-most-64 KiB chunk, before JSON parsing (`src/image_correction/flux2_private_http.py:823-839`). The unknown-length `httpx.SyncByteStream` regression verifies that a 100-chunk response stops by chunk 65 and checks timeout propagation (`tests/unit/test_flux2_private_http.py:981-1016`). This bounds payload accumulation to at most 4 MiB plus one chunk rather than buffering the entire response.
- **Original Linux P1 — false certification path closed, live capability still unsupported.** The added `LinuxDescendantTracker` diagnoses stable PID/starttime descendants across sessions and fails on incomplete scans or PID reuse (`src/image_correction/sam3_process_ownership.py:20-94`). A Linux-only dummy process test checks a `start_new_session=True` child contributes to RSS, triggers the RAM-budget check, and prevents a clean-tree result while it lingers (`tests/unit/test_flux2_private_http.py:654-727`). This test was **skipped on Windows**, so its Ubuntu execution remains pending. More importantly, the actual live qualification entry point rejects Linux before GPU sampling or child launch because a tracker cannot guarantee containment across an unobserved fork/reparent race (`src/image_correction/flux2_private_http.py:439-455`; Linux-only regression `tests/unit/test_flux2_private_http.py:730-756`). Therefore the previous undercounting/false-pass path cannot issue a Linux live report, but Linux/H200 qualification is **not implemented or certified**.

**Remaining P0–P2 in this bounded recheck:** none confirmed. This does not pass the private FLUX HTTP release gate: fresh Windows/RTX base, in-process and actual two-HTTP-caller reports, observed compatible batch, raw-image review, process-tree/RAM/VRAM return, and Ubuntu CPU CI are still separate evidence. The component or in-process report must not be presented as HTTP proof. Linux live HTTP qualification remains explicitly unsupported until real containment is implemented and tested.

### Recheck configuration impact and audit

Configuration impact: **None for this read-only QA recheck.** No runtime/config values were added or changed by QA. The owner audit in `tasks/R1_PRIVATE_FLUX_HTTP_QA_FIX_TASK.md` classifies the retained 4 MiB/64 KiB wire limits as protocol bounds and keeps qualification timeout, output, model, resource and concurrency values in validated profiles. This recheck verified the changed values are exercised by the focused failure tests; it does not independently certify an unrun GPU profile.

| Operational value or behavior | Validated configuration path | Validation and example/profile | Override or failure evidence | Retained-literal class |
|---|---|---|---|---|
| No QA-side runtime value changes | Not applicable: independent read-only QA | Owner audit and existing FLUX profiles reviewed | 36 focused tests, real child cleanup check, streamed-body regression; Linux-only tests pending Ubuntu | Not applicable |

### Recheck handoff

- **Current status:** Three original QA defects no longer permit the previously identified false pass; Windows cleanup/readiness have focused CPU evidence, Linux live HTTP remains fail-closed and unsupported. No GPU/live HTTP report exists.
- **What was already done:** Source/test recheck, 36-pass Windows focused suite, independent real-child cleanup escalation, and precise separation of Linux diagnostic test from actual containment.
- **What the next agent must do:** PM obtains Ubuntu CPU results, then schedules the fresh bounded Windows/RTX component and two-real-HTTP-caller qualification and reviews owned-tree/resource/quality evidence; Linux cross-session containment needs separate implementation before Linux live qualification.
- **What must not be repeated:** Do not reuse a component/in-process report as HTTP evidence, claim the skipped Linux dummy test passed locally, launch live models before PM scheduling, or promote private FLUX to production or `pixel_exact` support.

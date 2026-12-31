> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 7 fix: independent Sol delta review, round 2

**Result: FAIL.** F1 and F2 pass their previously reported individual schedules but remain unfixed as classes. Five close/admission schedules and two cross-process purge schedules release the exact automatic reference after the relevant lifetime or durable authority change. A new P2 timeout-result regression changes explicit-input behavior relative to `aeadc07`. F3 and N1 are fixed within their assigned scope.

Reviewed branch `r3-a3-20261007`, delta `aeadc07..71feac4`, candidate `71feac4fb567ec354c66a7f8515b0409ccb92dcd`, implemented by Claude Fable 5.1. Assigned independent reviewer: GPT-6.1 Sol, high effort; this reviewer did not implement the change. This is the last delta review of this attempt chain, not another exhaustive review of unchanged code. No runtime, test, profile, commit or push changes were made by this reviewer.

Read the PM round-1 triage, fix brief, invariant, research, audit, sibling sweeps, mutants and base controls; read the complete original Sol findings and reproduction cores; traced all seven changed runtime modules and their changed tests/callers. During review HEAD advanced to `61f5faae7a7bdb07ee64a1d676c01e524d94020c`, adding only `tasks/R3_A3_REVIEW_A7FIX_GEMINI.md`. Its contents were not read. `git diff --quiet 71feac4 -- src tests configs` succeeds: the reviewed runtime/tests/profiles remain the candidate bytes.

Evidence class: Windows CPU unit/contract tests, synthetic references, labelled transport/socket doubles, and real offline SDK/SQLite/file-lock execution. No live inference, provider, network, visual quality or release qualification.

## Original findings: class-level disposition

| Finding | Fixed as a class? | Replay and sibling evidence |
|---|---|---|
| F1: synchronous cancellation and close admission | **No** | Tracked pre-owner-resumption cancellation passes for ephemeral work, admitted thread and async Images; visual cancel/close and both Images close phases pass. The five-consumer in-flight close sweep passes. However registration after the revocation snapshot remains live: visual `__call__`, visual `complete_inline`, sync Images and sync/async Qwen all send the exact automatic material in reviewer probes. See FIX-F1. |
| F2: final checks atomic with revocation/purge | **No** | Four original sync consumer × cancel/purge schedules pass with the expected new ordering: the issuer waits for the critical section; handoff precedes revocation, so one send is within the declared boundary. The 12 event/phase pins and explore property pass. A different process commits the real owner purge marker during the final clock check, before handoff, yet sync Images and Qwen send. See FIX-F2. |
| F3: sync scope lock without total-duration bound | **Yes, for the accepted repair** | The original offline real OpenAI/HTTPX/HTTPCore receive probe still spans more than four configured read timeouts, but an independent thread now acquires `AUTHORITY_LOCK` during those reads. Scope exit returns while transport is in flight; handed buffers remain intact and are cleared on invocation return. No lock is retained through network I/O. This does not establish an aggregate sync SDK timeout, which the PM explicitly stopped requiring as the repair. |
| N1: encoder-export inventory mutant | **Yes** | One copied-source reviewer mutant appends the original typed `unsafe_export(recipe): return _encode(recipe)`. The new producer inventory rejects it at `test_auto_reference_reader_inventory.py:363`. The package-wide alias/reference, accessor, buffer, task and redirected-transport negative controls pass. Original gate/door counters alone remain insufficient, but the new combined inventory catches the original bypass. |

## Findings

### FIX-F1 — P1 — close revokes a snapshot, then admits fresh automatic operations

**Locations:** `src/image_correction/admitted_threads.py:93`, `:110`; `src/image_correction/visual_composition.py:297`, `:355`, `:376`; `src/image_correction/openai_images_editor.py:1465`, `:1501`; `src/image_correction/qwen_client.py:602`, `:738`, `:939`, `:964`.

**Reproduced. Bug class:** consumer lifetime versus operation-registration race; close does not irreversibly close automatic admission. This is a remaining sibling of round-1 F1 in the changed registration/close paths.

**Steps:** use `prepared_at(tmp_path)` and genuine dispatch authority, real consumers and labelled transports. For both visual entry points, pause at entry to `OperationGroup.operation`, after the visual closed-state check but before registration. A helper thread calls the real `visual.close()` and joins; `_closed` is true and close has returned. Resume the original group registration and real consumer. For sync Images, pause close immediately after the real `revoke_all()` returns, before setting `_sync_closed`. Start an edit; its group registration and closed-state check succeed. Pause its preflight, let close set `_sync_closed` and start draining, then resume preflight. Probe both Qwen clients by closing between public-call entry and group registration. No token, lease, byte carrier or authority state is forged.

**Observed versus expected:** both visual paths return a successful `{}` response and their transports observe the exact automatic URL after close returned. Sync Images returns `completed`, makes one transport call and observes the exact reference bytes after close begins its drain. Both Qwen variants also observe the exact automatic URL after close returns. Expected: admissions that register after the consumer's close linearization are already revoked or refused; no automatic material reaches transport.

**Why it matters:** `revoke_all()` only visits the current `_live` set. `operation()` can immediately create a fresh live admission afterward. The two calls are individually locked, but the group has no irreversible closing state. The existing tests register the operation first, so they cannot detect this class member. Parent chaining and the final release gate faithfully accept the new live token; the gate is not the missing guard.

**Minimal fix:** close automatic admission irreversibly under `AUTHORITY_LOCK`, ordered atomically with registration. Later automatic operations must inherit a dead admission or refuse. Preserve explicit-input behavior, and keep consumer locks outside the authority critical section with a consistent lock order. Add the registration-boundary schedules, not only an in-flight snapshot test.

**Sibling sweep:** reproduced visual async call, visual synchronous identity call, sync Images, sync Qwen and async Qwen. Already-registered cancellation/close cases pass in all tracked variants. Async Images performs registration and its closed-state transition on one event loop without an intervening await, so this particular cross-thread registration schedule is not asserted for that adapter. Gemini has per-call clients and no consumer `close()` method; its admission and retries pass the focused tests. The Qwen variants lack a public closed-state guard already on the base; that unchanged API limitation is not a new independent blocker here. Their new group-based close repair still fails the assigned F1 class.

### FIX-F2 — P1 — a process-local authority lock cannot order another process's durable purge

**Locations:** `src/image_correction/auto_reference_access.py:175`, `:334`, `:343`; `src/image_correction/correction_jobs.py:1911`, `:1920`, `:1960`; `src/image_correction/admitted_threads.py:28`.

**Reproduced. Bug class:** final-check/handoff versus durable revocation race across the supported store process boundary; remaining round-1 F2 sibling in the changed synchronization protocol.

**Steps:** run real sync Qwen and sync Images separately under genuine dispatch. The same injectable registry clock used by the original reproduction pauses only when called directly from `_check_release`, after the admission and durable-rights checks. At that point launch one bounded project-Python child process against the same synthetic job store. The child asserts its worktree import origin, constructs the real `CorrectionJobStore` with the test-owned store's validated limits/paths, loads the job and calls the real `_revoke_owned_auto_references`. It catches the expected active-use `AutoReferencePurgeError`, verifies durable purge state is no longer `none`, prints a fixed completion marker and exits. Only then does the parent clock return its valid time, allowing handoff and transport to proceed. The child is joined by `subprocess.run(timeout=30)`; no network or credentials are involved.

**Observed versus expected:** both cases print `purged [True], sent [True]`; the observed URL/bytes equal the automatic blob exactly. The real marker commit and child exit occur before the parent leaves its final check or sets `handed = True`. Dispatch's subsequent authority check refuses the return, but the transport has already received the material. Expected: a durable revocation committed before handoff refuses the handoff.

**Why it matters:** each process has its own `threading.RLock`. The store explicitly supports cross-process use/purge through descriptor locks, but purge deliberately writes its started marker before trying the long-lived use lease. That marker can therefore commit while another process is inside its release critical section. Wrapping both code paths in their separate `AUTHORITY_LOCK` objects closes the thread race only. No recall of a copy already handed over is involved in this reproduction.

**Minimal fix:** use a process-shared authority protocol to order durable marker commits and final release commits, separate from the long-lived use lease. Keep admission nonblocking/bounded, establish one lock order, and do not retain this authority lock through transport I/O. Another unprotected snapshot check cannot fix this class.

**Sibling sweep:** both real sync consumer paths reproduced; same-process cancel/purge, parent revoke, group close and scope/lease end schedules pass. The shared gate gives async Images, Gemini, async Qwen and visual/identity callers the same cross-process exposure, source-reasoned rather than extra provider calls. Both purge started-marker paths use only the process-local lock; public purge was exercised. Round 1 did not instantiate this cross-process schedule; it is a sibling of its accepted check/use finding, not an unrelated unchanged-code finding or an added attempt.

### FIX-F3 — P2 — a completed backing task can be reported timed out while its result-copy callback waits

**Locations:** `src/image_correction/admitted_threads.py:170`, `:184`, `:267`; consumer `src/image_correction/openai_images_editor.py:1024`.

**Reproduced against candidate and compared with `aeadc07`. Bug class:** timeout/completion linearization checks the proxy result instead of the completed backing task; explicit-input compatibility regression.

**Steps:** first `admit_task()` an immediately returning coroutine and await `wait(0)` or `wait(1e-9)`. Both report false despite the backing operation completing and its copied result becoming available in the following loop turn. Then use the real async Images adapter with ordinary explicit inputs and `request_timeout_seconds=0.02`. The labelled transport awaits a future. A normal `loop.call_later(0.005, callback)` callback sets that future's result, then blocks the loop for 0.04 seconds to select a delayed-tick schedule. On the next turn, the transport task completes before the due timeout callback runs, but `AdmittedTask._copy_result` is queued for the following turn. Run that exact consumer probe against the archived `aeadc07/src`, with the import-origin assertion and identical test fixtures.

**Observed versus expected:** candidate: one successful transport invocation followed by `timed_out / openai_images_timeout_ambiguous`; base: `completed`, no reason codes, one call. A direct `asyncio.wait` control also classifies the completed task as done. Expected: preserve the base's completed-task classification for explicit inputs; do not treat a queued copy callback as a still-running transport. The extra very-small-positive-deadline adapter probe reproduces the same base/candidate difference.

**Why it matters:** `expire()` handles a settled `_result` whose `settle` callback is delayed, but misses a settled `_task` whose `_copy_result` callback is delayed. It permanently records false and revokes the admission. The consumer trusts that boolean, detaches/cancels a transport that already completed, and reports an ambiguous timeout. This can trigger unnecessary review/retry accounting and loses a usable result. The loop delay is a labelled scheduling device, not a provider or hardware call.

**Minimal fix:** classify completion using the owned backing operation as well as the proxy, and preserve the base's final done-state semantics when the owner resumes. Revoke synchronously only if the backing operation is actually pending at expiry. Keep cancellation-suppressing live tasks owned until they really finish.

**Sibling sweep:** immediate task at zero and positive tiny timeout; real explicit Images adapter at tiny positive timeout and at 0.02 seconds; archived-base controls at both adapter deadlines. Normal completion, genuinely slow transport, overload, cancellation-suppressing transport ownership and cancelled preflight draining pass existing unit tests. Thread-result copying has a similar intermediate proxy state, but no extra thread-backed false-timeout finding is claimed without a separate reproduction.

## Coverage, configuration and research

| Dimension / changed path | Evidence and result |
|---|---|
| `admitted_threads.py` | Admission state/parent chain, synchronous waiter cancellation, worker termination and task ownership tests pass. Registration close state fails FIX-F1; backing-task deadline classification fails FIX-F3. |
| `auto_reference_access.py` | Encode-before-check, whole-plan refusal/cleanup, no transport under lock, before/after commit ordering and handed ownership tests pass. Cross-process marker ordering fails FIX-F2. |
| `correction_jobs.py` | Lease registration/discard and same-process markers ordered; descriptor lease remains nonblocking. Real child-process purge marks before parent handoff: FIX-F2. No lease or marker fabrication. |
| Images sync/async consumers | Own unit tests, full consumer-lifetime module and automatic preflight/transport cancellation cases pass. New sync close-registration race and explicit deadline classification fail. |
| Qwen sync/async consumers | Own unit tests, registered-operation close sweep and offline real SDK receive test pass. Fresh registration after close and cross-process purge fail. |
| Gemini | Own unit tests, automatic release/cancellation/retries and per-call client/ledger cleanup pass. No new Gemini-specific failure found. |
| Visual composition | Own unit tests and old late-worker cancel/close probes pass. Both public registration boundaries fail FIX-F1. |
| Lock-order inversion / deadlock | `_Scope.lock` was removed. Consumer condition/close/visual locks are not held while acquiring `AUTHORITY_LOCK` in the changed paths; `revoke_all` releases it before consumer locks/drain. Store's descriptor lease acquisition is nonblocking and occurs outside the authority critical section; gate freshness checks do not reacquire that lease. No intrinsic lock cycle reproduced or source-established. Process-safety failure is separately proven. |
| In-flight ownership after scope exit / purge | Handed transport plans contain eager bytes/strings, not deferred carrier readers. Tracked scope-exit test returns while the transport is paused, then verifies intact buffers and cleanup on return. Purge can remove durable files after scope exit; that does not remove the already-handed in-memory bytes. A new carrier release after exit refuses. No later native read of released/purged storage from an already-handed transport was found. |
| Worker/task lifecycle | Worker termination and cancelled preflight/parser ownership tests pass; stubborn task retains the Images capacity slot until exit and close waits. Reviewer helper threads and child processes joined; no test-owned server started. No claim that sync SDK per-read timeouts provide an aggregate total-duration bound. |
| Three Images tests raised to `WAIT` | These test cancellation/close ordering, not deadline enforcement; generous guard budgets are appropriate. They still fail the author's recorded base controls. Genuine short-deadline tests pass, but miss FIX-F3's task-done/proxy-pending schedule. Thus the larger bounds do not prove deadline correctness and the new boundary regression must be covered. |
| Explicit / off mode | All off golden/config pins pass; delta changes no profile bytes. Explicit gate inputs preserve identity/lifetime and normal consumer tests pass. Exact compatibility is nevertheless **not satisfied**, demonstrated by FIX-F3 against `aeadc07`. |
| Inventory / attack table | Original encoder-export mutant killed; 12 new inventory controls pass. Attack-table tests verify mapping existence, not all mapped behavior; no broader coverage claim made. |
| Explore property | Ran `--hypothesis-profile=explore` on the linearization and release-gate modules. Decorators cap them at 30 and 40 examples respectively; explore does not override those caps. Properties/pins pass but do not generate registration-before-close or separate-process marker schedules. |
| Unchanged code / residual discipline | No unrelated unchanged-code P0/P1 finding added. Qwen's pre-existing lack of a closed API guard and sync SDK aggregate-timeout limitation are residual context. Reflection/private-state forgery and recall of already-handed copies remain excluded. No 6b implementation or evidence rebinding. |

**Configuration impact of review:** none; report and isolated test harnesses only. Candidate adds no user setting, schema/profile default or dependency. Its lifecycle guarantees still fail the audit rows below.

| Operational value / behavior | Configuration path / validation / profile | Override or failure evidence | Literal class / disposition |
|---|---|---|---|
| Global authority lock, final checks/commit | No user configuration; automatic authority invariant | Same-process race/property passes; external-process marker probe fails | safety-bound; **fails FIX-F2** |
| Admission states, parent and group close | No user configuration; irreversible lifetime invariant | Task cancel and registered close pass; late registration sweep fails | safety-bound; **fails FIX-F1** |
| Images transport wait | Existing `request_timeout_seconds`; strict positive finite validation and unchanged profiles | Existing 1.25 override and 0.02 genuine-expiry tests pass; explicit 0.02 base comparison fails | configurable; **fails FIX-F3** |
| Qwen read timeout | Existing `timeout_seconds`; unchanged schema/profile | Real offline 0.02/0.01 socket timings establish per-read semantics and unlocked I/O | configurable; no new total-bound claim |
| Worker ownership and diagnostic name | Existing `max_workers=1`, `admitted-cpu-work`; no profile/resource-capacity change | Worker termination and cancelled preflight ownership tests pass | safety-bound ownership constant; protocol-bound diagnostic name |
| Transport buffers, encodings and handoff | Existing bytes/base64/URL wire shapes; no setting | Scope exit/invocation ownership, whole-plan cleanup and consumer tests pass | protocol-bound encodings; safety-bound ownership |
| Reviewer waits/timers/mutant source | Scratch only; `WAIT=30`, 0.02/0.005/0.04 timing schedule, 0 and 1e-9 helper waits | Exact results and base controls recorded below | test-only |

No changed model family/variant/task/format/provider/path/endpoint/device/dtype/RAM/VRAM/worker capacity/batch/geometry/steps/guidance/strength/seed/retry/cache/temp/output deployment value was found. Unchanged configuration categories are not silently removed from the inventory; the delta has no new values in them.

| Research question | Primary source / version | Read | Finding / evidence class |
|---|---|---|---|
| Cancellation propagation | Installed Python 3.12.10 `Lib/asyncio/tasks.py:241` plus tracked cancellation probes | raw | `Task.cancel` calls the current future waiter's `cancel` synchronously; verified cancellation fix, source-verified/experiment. |
| Timeout classification and loop ordering | Installed Python 3.12.10 `tasks.py:521` (`_wait`) and `base_events.py:1968` (`_run_once`) | raw | Base wait computes done states after resumption; callbacks queued during a batch run next turn. Candidate adds an extra result-copy turn; reproduced FIX-F3, source-verified/experiment. |
| Lock lifetime and request materialization | Candidate task research table at lines 1600 onward; changed gate and native consumer source at `71feac4`; real SDK socket test | existing source evidence plus raw candidate | Eager in-memory plan survives transport invocation; no lock held during receive loop. openai 3.13.0, httpx 0.28.1, httpcore 1.0.9; source-verified/experiment. |
| Store process boundary | `correction_jobs.py` descriptor-use lease and both changed markers, real owner purge helper, bounded project-Python child | raw | File lease is cross-process; module `RLock` is process-local. A real external marker commit precedes handoff, source-verified/experiment. |
| Inventory producers/aliases | Changed reader inventory at `71feac4`, original N1 core | raw | Whole-package producer references catch the original public encoder exporter; copied-source mutant killed, experiment. |

## Test commands and accounting

Let `W = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S = W/.tmp/review-a7fix-sol`, `P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Canonical environment remained read-only. Verified Python 3.12.10, pip 25.0.1, pytest 9.1.1, Hypothesis 6.168.3, openai 3.13.0, httpx 0.28.1 and httpcore 1.0.9; user site disabled.

Final launcher sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src`, `TEMP=TMP=S/temp`, project-local Hypothesis storage and `CUDA_VISIBLE_DEVICES=-1`. Every final pytest invocation uses `-o pythonpath=W/src` with forward slashes, `-p review_origin -p no:cacheprovider`, a distinct `--basetemp S/<run>` and at most `-n 2`. The scratch runner loads the plugin/test-helper paths through `sys.path`, leaving `PYTHONPATH` exactly the source path. An autouse pytest fixture asserts the exact `image_correction/__init__.py` origin. Base/mutant runs substitute their selected copied `src` in both settings and assert it. The purge child independently asserts its import origin.

Focused command: `P S/run_pytest.py -n 2 -p review_origin -p no:cacheprovider -o pythonpath=W/src --basetemp=S/exact-env --hypothesis-profile=explore tests/unit/test_auto_reference_linearization.py tests/unit/test_auto_reference_release_gate.py tests/unit/test_auto_reference_reader_inventory.py tests/unit/test_auto_reference_atk_table.py tests/unit/test_auto_reference_consumer_lifetime.py tests/unit/test_openai_images_editor.py tests/unit/test_gemini_editor.py tests/unit/test_qwen_client.py tests/unit/test_visual_composition.py tests/unit/test_auto_reference_off_golden.py tests/unit/test_auto_reference_config.py`.

| Run | Selection / result |
|---|---|
| Focused suites, final exact environment | **540 passed in 241.44 s**; all 11 modules above, including all requested modules and relevant consumer tests. |
| Initial focused run | Same 540 tests passed in 242.73 s. Initial `PYTHONPATH` also included the reviewer plugin directory; although every test's source assertion passed, repeated once to meet the user's exact environment setting and redirect all fixture-owned roots. Counts are not added as unique coverage. |
| Initial delta probes | Five expected assertions failed in 12.16 s: visual 2, sync Images 1, immediate task timer 2. |
| Qwen close siblings | Two expected assertions failed in 8.85 s. |
| Cross-process owner purge | Two expected assertions failed in 12.01 s. |
| Strengthened exact-material observations | Six expected assertions failed plus one reviewer observation error in 22.90 s: the sync Images observer read an already-cleared transport list after invocation. Corrected only that observer to compare bytes inside invocation, as the gate intentionally clears owned lists afterward; its focused corrected result is one expected finding assertion failure in 6.24 s (`exact_bytes [True]`). Exact-material visual/Qwen/purge observations remain reproduced. |
| Explicit tiny deadline / archived base | Candidate one expected assertion failure in 5.48 s; `aeadc07/src` one pass in 8.45 s, same real adapter probe. |
| Explicit ordinary 0.02 deadline / archived base | Candidate one expected assertion failure in 5.09 s; `aeadc07/src` one pass in 5.04 s, same delayed-tick probe. An earlier ordinary-deadline synchronous-completion control passed; it did not select the pending-copy-callback schedule. |
| Original N1 reviewer mutant | One exact appended typed exporter in copied source; `test_every_producer_reference_is_inventoried` fails in 5.53 s: **mutant killed**. This is the required replay of N1, not a broad author-mutant replay. One reviewer mutant total. |

Scratch probe commands use the same launcher with `-n 0 -s` and selectors `test_visual_close_between_check_and_registration`, `test_sync_images_close_between_revocation_and_closed_flag`, `test_qwen_close_before_new_operation_registration`, `test_external_process_purge_inside_final_check`, `test_admitted_task_settled_before_due_timer`, and `test_explicit_images_same_tick_completion_at_ordinary_deadline`. Full probe source and runner/plugin are preserved in the appendix for replay after scratch cleanup. Collection-only harness corrections (missing project test-helper import paths, and one malformed reviewer PowerShell assignment) were corrected before execution and are not product findings.

**not_run:** lint/format/mypy/author mutants (no concrete suspicion justifies replay); full suite; Linux and hosted CI; GPU/model/provider/network calls; live editing, visual quality and performance; indefinite-response or intentional deadlock runs; 6b durable-rights changes; ATK-PRO-05 reflection/private-state forgery (out of scope by the assignment) and recall of already-handed SDK/remote copies. Additional reviewer mutants not needed after the original N1 control and direct defect reproductions.

## Cleanup and handoff

All review-owned pytest sessions and bounded child invocations settled before cleanup. Reproduction sources and cleanup measurements are retained below; no `runs/` tree or inherited reviewer scratch is a deletion target.

- **Current status:** REVIEW COMPLETE / FAIL. Two P1 authority classes remain and one P2 changed-line compatibility defect is reproduced. This last review does not authorize another repair attempt or release.
- **What was already done:** all requested and relevant consumer suites; explore properties and original tracked reproduction schedules; exact-material close-registration and cross-process purge sweeps; explicit-input archived-base comparisons; one killed inventory mutant; source/audit/lock/ownership review. Runtime remains unchanged.
- **What the next agent must do:** PM triage and apply decision 130's final-round disposition. The current candidate cannot be accepted because wrong-authority releases remain. Return the attempt chain as blocked/redesign according to the existing brief; retain these class-level schedules and base-comparison evidence for the next decision.
- **What must not be repeated:** another acceptance review round in this chain, unrelated unchanged-code hunting, author mutant/lint/full-suite replay, process-local locking presented as cross-process ordering, snapshot-only close fixes, provider/GPU/quality claims, credential inspection, deletion of inherited/runs trees, commit or push by this reviewer.


## Reproduction appendix

Restore these files under `W/.tmp/review-a7fix-sol`. Use `python.ps1 run_pytest.py` with the selections above. Base and mutant launchers change only `REVIEW_SOURCE` and `-o pythonpath` to their copied `src`. Probes deliberately assert the required behavior and fail on the candidate; they are review evidence, not tracked production tests.

### python.ps1

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:REVIEW_SOURCE = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src'
$env:PYTHONPATH = $env:REVIEW_SOURCE
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/.tmp/review-a7fix-sol/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = $env:TEMP + '/hypothesis'
$env:CUDA_VISIBLE_DEVICES = '-1'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$reviewPython = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
& $reviewPython @args
exit $LASTEXITCODE
```

### run_pytest.py

```python
import sys
from pathlib import Path
workspace = Path(__file__).resolve().parents[2]
sys.path.insert(1, str(workspace))
sys.path.insert(2, str(workspace / 'tests' / 'unit'))
import pytest
raise SystemExit(pytest.main(sys.argv[1:]))
```

### review_origin.py

```python
import os
from pathlib import Path
import pytest
import image_correction
@pytest.fixture(autouse=True)
def verify_import_origin():
    expected = Path(os.environ['REVIEW_SOURCE']) / 'image_correction' / '__init__.py'
    assert Path(image_correction.__file__).resolve() == expected.resolve()

@pytest.hookimpl(tryfirst=True)
def pytest_fixture_setup(fixturedef, request):
    if fixturedef.argname == 'project_tmp':
        from uuid import uuid4
        path = Path(__file__).resolve().parent / 'fixture-root' / '.tmp' / 'tests' / uuid4().hex
        path.mkdir(parents=True)
        fixturedef.cached_result = (path, fixturedef.cache_key(request), None)
        return path

def pytest_configure(config):
    import tests.registry_authority_fixtures as fixtures
    from uuid import uuid4
    original = fixtures.review_registry
    def owned_registry(root, *args, **kwargs):
        local = Path(__file__).resolve().parent / 'registry-roots' / uuid4().hex
        local.mkdir(parents=True)
        return original(local, *args, **kwargs)
    fixtures.review_registry = owned_registry

def pytest_collection_modifyitems(config, items):
    import hashlib, json
    if config.option.collectonly:
        path = Path(__file__).resolve().parent / 'collected-node-digests.json'
        path.write_text(json.dumps(sorted({hashlib.sha256(item.nodeid.encode('utf-8')).hexdigest()[:12] for item in items})), encoding='utf-8')
```

### test_delta_probes.py

```python
import asyncio
import threading
from contextlib import contextmanager
import pytest
from image_correction import admitted_threads as admitted
from image_correction.visual_composition import QwenVisualVerifierTransport
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from tests.unit import test_qwen_client as qwen
from tests.unit import test_openai_images_editor as images
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit.test_auto_reference_linearization import visual_call, identity_kwargs, carries, data_url
WAIT = 30

@pytest.mark.parametrize('entry', ['visual-call', 'visual-inline'])
def test_visual_close_between_check_and_registration(tmp_path, monkeypatch, entry):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    sent = []
    class Transport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(carries(kwargs['messages'], data_url(stored.built.blobs[first_image(prepared).blob.sha256])))
            return qwen._response('{}')
    with qwen.QwenClient(project_root=tmp_path, config=qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local'), transport=Transport()) as client:
        visual = QwenVisualVerifierTransport(client_context=lambda: client, expected_model_id='qwen-local')
        original = admitted.OperationGroup.operation
        @contextmanager
        def interleave(group):
            if group is visual._operations:
                closer = threading.Thread(target=visual.close)
                closer.start(); closer.join(WAIT)
                assert not closer.is_alive() and visual._closed
            with original(group) as admission:
                yield admission
        monkeypatch.setattr(admitted.OperationGroup, 'operation', interleave)
        def consume():
            if entry == 'visual-call':
                return asyncio.run(visual(visual_call(image)))
            kwargs = identity_kwargs(prepared)
            kwargs.pop('stage')
            return visual.complete_inline(**kwargs)
        result = prepared.use.dispatch(consume)
    print('VISUAL_REGISTER_AFTER_CLOSE', entry, 'sent', sent, 'result', result)
    assert sent == [], 'automatic transport invoked after close returned before admission registered'


def test_sync_images_close_between_revocation_and_closed_flag(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    revoked, finish_close, preflight, resume = (threading.Event() for _ in range(4))
    sent = []
    class Transport(images.FakeSyncTransport):
        def edit_image(self, **kwargs):
            sent.append(kwargs['images'][1][1] == stored.built.blobs[image.blob.sha256])
            return super().edit_image(**kwargs)
    transport = Transport()
    config = images.config()
    adapter = OpenAIImagesEditorAdapter(config, lambda: 'dummy', transport=transport, prompt_token_counter=images.counter_for(config))
    original_revoke = admitted.OperationGroup.revoke_all
    def pause_revoke(group):
        original_revoke(group)
        if group is adapter._sync_operations:
            revoked.set()
            assert finish_close.wait(WAIT)
    monkeypatch.setattr(admitted.OperationGroup, 'revoke_all', pause_revoke)
    original_prepare = adapter._prepare_request
    def pause_prepare(*args):
        preflight.set()
        assert resume.wait(WAIT)
        return original_prepare(*args)
    monkeypatch.setattr(adapter, '_prepare_request', pause_prepare)
    closer = threading.Thread(target=adapter.close)
    closer.start()
    assert revoked.wait(WAIT)
    def coordinate():
        assert preflight.wait(WAIT)
        finish_close.set()
        with adapter._sync_condition:
            adapter._sync_condition.wait_for(lambda: adapter._sync_closed, timeout=.1)
        assert adapter._sync_closed
        resume.set()
    coordinator = threading.Thread(target=coordinate)
    coordinator.start()
    request = with_reference(images.edit_request(), image)
    try:
        result = prepared.use.dispatch(lambda: adapter.edit(request, images.route_instruction(request, config)))
    finally:
        finish_close.set(); resume.set()
        coordinator.join(WAIT); closer.join(WAIT)
    print('IMAGES_ADMITTED_AFTER_CLOSE_REVOKE', len(transport.calls), result.status, 'exact_bytes', sent)
    assert not coordinator.is_alive() and not closer.is_alive()
    assert transport.calls == [], 'late admitted automatic operation escaped the close revocation'

@pytest.mark.parametrize('timeout', [0, 1e-9])
@pytest.mark.asyncio
async def test_admitted_task_settled_before_due_timer(timeout):
    async def instant():
        return 'finished'
    work = admitted.admit_task(instant())
    done = await work.wait(timeout)
    await asyncio.sleep(0)
    print('TASK_TIMER_RACE', timeout, done, work.done(), work.result())
    assert done, 'completed task reported timed out because wrapper copy callback was still queued'

@pytest.mark.asyncio
async def test_explicit_images_completed_task_matches_asyncio_wait_base():
    import time
    class ImmediateCpuTransport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            self.calls.append(kwargs)
            time.sleep(.04)
            return images.provider_response()
    # Base uses asyncio.wait on the transport task; pin that result with identical work.
    async def same_completion():
        time.sleep(.04)
        return 'finished'
    task = asyncio.create_task(same_completion())
    base_done, _ = await asyncio.wait((task,), timeout=.02)
    assert task in base_done
    transport = ImmediateCpuTransport()
    config = images.config(request_timeout_seconds=1e-9)
    adapter = images.adapter(transport, settings=config)
    request = images.edit_request()
    try:
        result = await adapter.edit(request, images.route_instruction(request, config))
    finally:
        await adapter.close()
    print('EXPLICIT_IMAGES_TIMER', result.status, result.reason_codes, 'calls', len(transport.calls), 'base_done', task in base_done)
    assert result.status.value == 'completed', 'explicit completed response regressed from asyncio.wait semantics'


@pytest.mark.asyncio
async def test_explicit_images_same_tick_completion_at_ordinary_deadline():
    import time
    async def response_on_delayed_loop_tick():
        loop = asyncio.get_running_loop()
        response = loop.create_future()
        def make_ready_then_delay_loop():
            response.set_result(images.provider_response())
            time.sleep(.04)
        loop.call_later(.005, make_ready_then_delay_loop)
        return await response
    class Transport(images.FakeTransport):
        async def edit_image(self, **kwargs):
            self.calls.append(kwargs)
            return await response_on_delayed_loop_tick()
    task = asyncio.create_task(response_on_delayed_loop_tick())
    base_done, _ = await asyncio.wait((task,), timeout=.02)
    assert task in base_done
    transport = Transport()
    config = images.config(request_timeout_seconds=.02)
    adapter = images.adapter(transport, settings=config)
    request = images.edit_request()
    try:
        result = await adapter.edit(request, images.route_instruction(request, config))
    finally:
        await adapter.close()
    print('ORDINARY_DEADLINE_COMPLETION', result.status, result.reason_codes, 'calls', len(transport.calls), 'base_done', task in base_done)
    assert result.status.value == 'completed', 'completed transport task lost to its pending wrapper callback'

@pytest.mark.parametrize('consumer', ['qwen-sync', 'qwen-async'])
def test_qwen_close_before_new_operation_registration(tmp_path, monkeypatch, consumer):
    stored, _, prepared = prepared_at(tmp_path)
    sent = []
    class SyncTransport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(carries(kwargs['messages'], data_url(stored.built.blobs[first_image(prepared).blob.sha256])))
            return qwen._response('{}')
    class AsyncTransport(qwen.AsyncFakeTransport):
        async def create_completion(self, **kwargs):
            sent.append(carries(kwargs['messages'], data_url(stored.built.blobs[first_image(prepared).blob.sha256])))
            return qwen._response('{}')
    config = qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local')
    client = qwen.QwenClient(project_root=tmp_path, config=config, transport=SyncTransport()) if consumer == 'qwen-sync' else qwen.AsyncQwenClient(project_root=tmp_path, config=config, transport=AsyncTransport())
    original = admitted.OperationGroup.operation
    @contextmanager
    def interleave(group):
        if group is client._operations:
            closer = threading.Thread(target=client.close if consumer == 'qwen-sync' else lambda: asyncio.run(client.close()))
            closer.start(); closer.join(WAIT)
            assert not closer.is_alive()
        with original(group) as admission:
            yield admission
    monkeypatch.setattr(admitted.OperationGroup, 'operation', interleave)
    def consume():
        if consumer == 'qwen-sync':
            return client.request_inline_completion(**identity_kwargs(prepared))
        return asyncio.run(client.request_inline_completion(**identity_kwargs(prepared), timeout_seconds=30))
    result = prepared.use.dispatch(consume)
    print('QWEN_REGISTER_AFTER_CLOSE', consumer, 'sent', sent, result.content)
    assert sent == [], 'automatic transport invoked after close returned before registration'

@pytest.mark.parametrize('consumer', ['qwen-sync', 'images-sync'])
def test_external_process_purge_inside_final_check(tmp_path, monkeypatch, consumer):
    import inspect
    import json
    import subprocess
    import sys
    import os
    from pathlib import Path
    from contextlib import suppress
    from image_correction.correction_jobs import AutoReferenceRevokedError
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    sent, purged = [], []
    original_now = stored.registry.auto_reference_now
    child = '''
import json,sys,os
from pathlib import Path
import image_correction
assert Path(image_correction.__file__).resolve().is_relative_to(Path(os.environ['PYTHONPATH']).resolve())
from image_correction.correction_jobs import CorrectionJobStore, CorrectionStoreLimits, AutoReferencePurgeError
from image_correction.correction_jobs_api import _revoke_owned_auto_references
store=CorrectionJobStore(sys.argv[1],sys.argv[2],sys.argv[3],CorrectionStoreLimits.model_validate_json(sys.argv[4]))
job=store.get_job('job-1')
try:
    _revoke_owned_auto_references(store,job.job_id,job.actor_id,job.etag)
except AutoReferencePurgeError:
    pass
assert store.auto_reference_purge_state('job-1') != 'none'
print('PURGE_COMMITTED_BEFORE_HANDOFF')
'''
    def clock():
        if inspect.currentframe().f_back.f_code.co_name == '_check_release' and not purged:
            store = stored.store
            run = subprocess.run([sys.executable, '-B', '-c', child, str(store._project_root), str(store._database_path), str(store._artifact_root), store._limits.model_dump_json()], check=True, capture_output=True, text=True, timeout=WAIT)
            assert run.stdout.strip() == 'PURGE_COMMITTED_BEFORE_HANDOFF'
            purged.append(True)
        return original_now()
    monkeypatch.setattr(stored.registry, 'auto_reference_now', clock)
    if consumer == 'qwen-sync':
        class Transport(qwen.FakeTransport):
            def create_completion(self, **kwargs):
                sent.append(carries(kwargs['messages'], data_url(stored.built.blobs[first_image(prepared).blob.sha256])))
                return qwen._response('{}')
        def consume():
            with qwen.QwenClient(project_root=tmp_path, config=qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local'), transport=Transport()) as client:
                return client.request_inline_completion(**identity_kwargs(prepared))
    else:
        class Transport(images.FakeSyncTransport):
            def edit_image(self, **kwargs):
                sent.append(kwargs['images'][1][1] == stored.built.blobs[image.blob.sha256])
                return super().edit_image(**kwargs)
        config = images.config()
        adapter = OpenAIImagesEditorAdapter(config, lambda: 'dummy', transport=Transport(), prompt_token_counter=images.counter_for(config))
        request = with_reference(images.edit_request(), image)
        def consume():
            with adapter:
                return adapter.edit(request, images.route_instruction(request, config))
    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    print('EXTERNAL_PURGE_FINAL_CHECK', consumer, 'purged', purged, 'sent', sent)
    assert purged == [True]
    assert sent == [], 'different process committed durable revocation before handoff, but gate sent'
```

### make_control.py

```python
from pathlib import Path
import subprocess,tarfile,io
root = Path.cwd() / '.tmp/review-a7fix-sol/base'
root.mkdir(parents=True, exist_ok=True)
raw = subprocess.run(['git','archive','aeadc07','src'], check=True, capture_output=True).stdout
with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
    for item in archive.getmembers():
        assert not item.issym() and not item.islnk()
        assert (root/item.name).resolve().is_relative_to(root.resolve())
    archive.extractall(root, filter='data')
```

### make_mutant.py

```python
from pathlib import Path
import shutil
root=Path.cwd()
target=root/'.tmp/review-a7fix-sol/mutant/src'
shutil.copytree(root/'src',target)
path=target/'image_correction/auto_reference_access.py'
data=path.read_text(encoding='utf-8')
assert data.count('def _encode(value: ReferenceWireValue)') == 1
path.write_text(data+'\n\ndef unsafe_export(recipe: ReferenceWireValue) -> bytes | str:\n    return _encode(recipe)\n',encoding='utf-8')
```


## Cleanup receipt and final state

Removed the isolated `.tmp/review-a7fix-sol` tree and 78 initial shared `.tmp/tests` subdirectories whose selected test-node digest, fresh UUID and creation time identify this review: **92,659,319 bytes**, 4,895 files, 2,072 directories. Every absolute target was checked inside this worktree, and a non-following scan found zero reparse points/links/junctions before deletion. The shared `.tmp/tests` parent and all inherited trees were preserved.

29 additional shared test directories created during the initial run lack a node-digest ownership receipt; they were conservatively left untouched (the fixture creates random `visual-registry-*` names). They are outside the isolated review scratch. No deletion of `runs/`, models, canonical `.venv`, real credentials, ledgers or another reviewer tree. Final harness redirects such fixture roots into the owned scratch.

Candidate runtime/tests/configs unchanged; only `tasks/R3_A3_REVIEW_A7FIX_SOL.md` is the reviewer deliverable. No commit or push. The observed concurrent HEAD advance adds only the separate Gemini report.

VERDICT: FAIL

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 7: independent Sol review, round 1

**Result: FAIL.** The single release gate invariant is disproved by two reproduced P1 defect classes. A P2 lifecycle bound defect and a P3 structural-inventory limitation are also recorded. This is an exhaustive first review of the redesign, covering Windows CPU contracts, real project consumers and labelled transport/socket doubles. It is not live inference, provider, visual-quality or release qualification.

Reviewed branch `r3-a3-20261007`, candidate delta `6804428..f0533817b66590d6cc54a80766af336a3afbf161`, implemented by Claude Fable 5.1. The assigned reviewer did not implement the candidate. Read the PM round-2 triage, attempt-7 brief and handoff/research/audit/attack table, the prior Sol R2-F1/R2-F2 cores and the Gemini pre-mortem; traced the complete runtime delta and relevant callers. During this review HEAD advanced to `7f05af0682d0955197b20a52449b5c5282127a8e`, adding only `tasks/R3_A3_REVIEW_A7_GEMINI.md`. That review's contents were not read. `git diff f053381 -- src tests configs` remains empty: the reviewed runtime, tests and profiles did not change.

The delta actually contains **24 runtime Python modules**, including the new admission module and the removed helper body. The module coverage table below includes all of them, including every module named in the assignment.

## Findings

### A7-SOL-F1 — P1 — cancellation and close do not synchronously end the operation's release admission

**Locations:** `src/image_correction/admitted_threads.py:139` (shielded await), `:116` (direct work cancellation); `src/image_correction/openai_images_editor.py:916`, `:973`, `:990`; sibling `src/image_correction/visual_composition.py:296`, `:374`. **Reproduced.** **Defect class:** operation lifetime/admission ownership; cancellation and close are not connected to all admissions that can release automatic material.

**Steps:** use `prepared_at(tmp_path)`, `first_image(prepared)` and genuine registered authority. Pause an admitted worker on an `Event` before its release. Create a task awaiting that work (also exercise `run_admitted_thread` and the real async Images Edit adapter's `_prepare_request`). Once the worker enters, call `task.cancel()`, release the worker and allow it to finish **before the cancelled owner task resumes**. Then await the cancelled task and close the adapter inside dispatch. The event wait holds the owner loop only to select this legal cross-thread schedule; the worker and release code are real.

**Observed:** all three probes report `observed == [True]`, `refused == []` after `Task.cancel()` returned. The approved raw bytes passed the gate. The real visual transport plus real sync `QwenClient` also reports `sent == [True]`: the exact automatic data URL reached its labelled transport after task cancellation, before the owner's cancellation handler ran. **Expected:** the cancelled operation's admission is already revoked and no automatic material is observed or sent.

**Close sibling:** pause real async Images Edit preflight, start `adapter.close()`, yield once and verify `_closed is True` while close is draining. Resume preflight without separately cancelling edit. The adapter makes **one transport call** and subsequently closes successfully. The real visual transport similarly sends the exact automatic URL after `visual.close()` returned. **Expected:** close ends automatic release admission before drain; no new automatic transport invocation occurs. These are exactly the close-without-cancel cases missing from the handoff's ATK-CON-06 mapping.

**Why:** `Task.cancel()` cancels the ordinary shield waiter, not `AdmittedWork.cancel()`. Token revocation in `_await` happens only when the owner resumes. Moving it from a done callback into `except BaseException` reduces the interval but does not make cancellation synchronous. Separately, adapter close sets `_closed` and waits for idle; it never revokes worker tokens or supplies a live-operation close check to the gate. Visual close has the same omission. Completing a preflight closes only that preflight token; the later Images Edit transport task runs on the dispatch thread with no token.

**Minimal fix:** make cancellation of the actual awaited waiter synchronously revoke the operation token, while retaining ownership of the underlying worker; bind release admission to the complete automatic consumer operation, including its transport phase, and synchronously revoke that admission on close before draining. Preserve existing graceful completion for explicit inputs. Add the pre-owner-resumption and close-without-cancel regressions for both Images Edit and visual Qwen. Handle the synchronization defect in F2 as part of the same repair.

**Sibling sweep:** three task/worker variants and both real visual lifetime variants reproduced; real async Images Edit close reproduced. Direct `AdmittedWork.cancel()` revokes immediately (tracked regression passes), distinguishing the root cause. Raw unowned `asyncio.to_thread` refuses automatic access; copied finished/revoked contexts, distinct submissions, parent revocation, unowned worker access and scope-exit refusal pass the focused matrix. Sync Images and sync Qwen worker cancellation are separately exercised in F2. Gemini cancellation propagates and its clients/ledger settle; no independent Gemini close-state defect is asserted because it has per-call client ownership rather than these adapter close methods.

### A7-SOL-F2 — P1 — the final check is not atomic with cancellation or purge marking

**Locations:** `src/image_correction/auto_reference_access.py:184`, `:189`, `:339`, `:354`; `src/image_correction/admitted_threads.py:43`, `:49`; purge sibling `src/image_correction/correction_jobs.py:1908`. **Reproduced.** **Defect class:** check/use race across independently synchronized authority states.

**Steps:** run each real sync consumer (Images Edit, Qwen) in `submit_ephemeral_cpu_work` inside genuine dispatch. Use the registry's injectable clock to pause only when called directly by `_check_release`, after the admission and purge checks have completed. While paused, either (a) call `work.cancel()` and verify `work.admission.live() is False`, or (b) call the real owner-revocation helper `revoke(stored)`, observe the expected active-use `AutoReferencePurgeError` and verify that the durable purge state is no longer `none`. Resume the clock with its still-valid time and let the consumer drain/close.

**Observed:** all four combinations invoke the labelled transport with the automatic reference: `sent == [True]` for cancel/Images, cancel/Qwen, purge/Images and purge/Qwen. Cancellation or purge marking completed **before** the final clock check returned and before invocation. Purge's dispatch-exit refusal does not undo the send. **Expected:** no new transport invocation once that authority is revoked before the handoff.

**Why:** `scope.lock` protects scope exit and release containers. It does not synchronize `OperationAdmission.revoke()` or the store's durable purge marker. `OperationAdmission.live()` drops its separate lock before the gate proceeds, and the purge snapshot is also checked before the final clock call. Thus the checks are sequential snapshots, not one atomic authorization decision. The existing race test observes a completed `_check_release`, not the actual transport call, and its barrier does not force revocation between these checks.

**Minimal fix:** establish one release/revocation linearization protocol shared by operation cancellation/close and purge marking, with a defined handoff point for the complete plan. A check followed by another check still permits this class of race unless the mutations and handoff are ordered together. Include parent-token revocation and the durable purge generation. Preserve nonblocking lease admission and the declared boundary for copies already handed over before revocation.

**Sibling sweep:** both real sync consumers and both revocation sources reproduced. Parent tokens use the same unlocked `live()` snapshot, and all three async consumer families use the same `_check_release`, so the check-window consequence is source-reasoned for them; no extra provider call is required to establish it. Scope exit itself uses the same scope lock and is correctly ordered. Lease binding, first/cached resolution refusal, deadline equality, encoded whole-plan expiry and lease cleanup pass their tracked tests. No private-state forgery, fake lease insertion or clock rollback was used.

### A7-SOL-F3 — P2 — the sync scope lock has no total transport-duration bound

**Locations:** `src/image_correction/auto_reference_access.py:338`, `:354`; real consumer `src/image_correction/qwen_client.py:757`; sync transport `:493`, `:507`; sibling `src/image_correction/openai_images_editor.py:780`, `:1515`. **Finite overrun reproduced; indefinite extension reasoned from installed source.** **Defect class:** resource lifetime and timeout semantics; inactivity timeout mistaken for total invocation deadline.

**Steps:** use the real sync `QwenClient`, real `_OfficialOpenAITransport.create_completion`, OpenAI SDK and HTTPX/HTTPCore HTTP/1.1 parser. Replace only the network boundary with a test-owned HTTPX transport backed by `SyncStream` over a socket double; no socket, connection or network call is opened. The double returns a valid chunked JSON response, twelve whitespace chunks plus the completion, one receive every 0.01 seconds. Configure `timeout_seconds = 0.02`. On first receive, an independent thread attempts `scope.lock.acquire(blocking=False)`.

**Observed:** a successful `{}` completion after **1.156 seconds**; specifically **15 socket receives span 0.141 seconds**, exceeding the configured timeout while each receive remains within it. The other thread cannot acquire the scope lock (`[False]`). This refined measurement isolates response reads from first-call SDK/CPU setup. **Expected:** the claimed transport-duration bound must bound lock retention/dispatch exit; the operation must terminate or be interrupted at its total deadline.

**Why:** the sync gate holds `scope.lock` throughout the complete response call. Installed `httpcore/_sync/http11.py:196-220` repeatedly receives events using the same per-read timeout; `_backends/sync.py:124-129` resets the socket timeout for each receive. A server can continue delivering chunks within that inactivity timeout indefinitely. The sync OpenAI transports supply SDK timeout values, not an outer aggregate deadline. The async Images Edit adapter has an outer `asyncio.wait` bound; the sync worker used by visual Qwen does not inherit that protection. Cancellation of the visual awaiter revokes admission but cannot interrupt an already admitted synchronous response; dispatch exit then blocks on the scope lock. Purge cannot drain its use lease meanwhile.

**Minimal fix:** make lock retention/handoff ownership compatible with a supported, interruptible total-duration bound. Enforce the existing configured deadline across response consumption, or use an owned execution boundary that can be stopped and drained within its lifecycle budget. Rechecking rights after the response, or resetting an inactivity timeout, does not supply a duration bound. Do not release/clear still-owned buffers while a transport is reading them. Record the effective bound in the configuration audit; introduce a new setting only through the brief's stop-and-report process if existing budgets cannot express it.

**Sibling sweep:** Qwen real SDK path reproduced offline; sync Images Edit uses the same SDK/HTTP timeout semantics and scope-lock pattern, source-reasoned. Identity and visual sync Qwen inherit this bound. Async gate releases its lock before awaiting; async Images Edit has its own outer wait. No intrinsic lock-order cycle in the shipped transports was established, so an unconditional deadlock is **not** claimed. Unbounded lock retention/dispatch exit is established by the extendable receive loop. The socket double and SDK/client were closed and no endless stream was run.

### A7-SOL-N1 — P3 — the structural inventory can accept an ordinary encoder-export bypass

**Locations:** `tests/unit/test_auto_reference_reader_inventory.py:55`, `:108`, `:153`; relevant encoder `src/image_correction/auto_reference_access.py:280`. **Reproduced with one copied-source reviewer mutant.** **Defect class:** secondary structural proof/maintenance coverage.

**Steps:** first add an ordinary AST helper calling `_encode(recipe)` to the in-memory package trees. All door/gate/seam counters still equal their expected inventories. Then copy `src` under the reviewer scratch and append exactly one typed public helper to copied `auto_reference_access.py`: `unsafe_export(recipe: ReferenceWireValue) -> bytes | str: return _encode(recipe)`. Run the full focused inventory module against that copy, asserting its import origin. In a separate observation test invoke this helper inside genuine dispatch while real base64 encoding advances the injected clock to the lease deadline.

**Observed:** all **18 inventory tests pass**, while the observation test captures the complete expired URL outside dispatch (19 passing tests in the mutation run; **mutant survives the inventory**). No alias, reflection or private-state modification is needed. **Expected:** adding a byte/encoding-return path outside the release functions changes the structural allowlist and fails its regression test.

**Minimal fix:** inventory every raw/encoded producer and its consumers/returns, including `_encode` and the resolved-plan helper, and resolve ordinary imported/local aliases. Add negative controls for an added typed public helper and a redirected existing transport, rather than only added calls to recognized gate names. Keep the declared reflection boundary explicit.

**Sibling sweep:** direct `_encode` call, a normal imported encoder helper, and the typed accessor addition are missed. Recognized `_read`, gate, recipe and thread names are counted, and their tracked add/remove controls pass. The original maintenance reader inventory and metadata-only publication/purge checks remain correct. **This is a regression-proof limitation, not a claim that `unsafe_export` exists in the candidate.** The current native consumer call sites were independently traced; F1/F2, not this P3 mutant, fail the attempt.

## Coverage and compatibility

| Dimension | Evidence and result |
|---|---|
| Original R2-F1 | Its cancellation-then-owner-resumption/close regression passes. Direct work cancel, late scope-exit reads and unowned `to_thread` refusal pass. F1 finds the earlier cancellation interval and close-only sibling; visual real Qwen also reproduces it. |
| Original R2-F2 | Real base64/data-URL crossing-deadline regressions, real Gemini adapter and sync/async Qwen consumers pass. Encoding precedes the final check and no expired complete plan is invoked in those schedules. F2 is a different atomicity gap during the check itself. |
| Complete plan / retries | Multi-field refusal clears partial containers. Gemini reconstructs input blocks and calls the gate per retry; SDK internal retries are disabled (`max_retries=0`, Google retry policy). Split identity calls each gate independently. No native retry reusing an already released plan was found. |
| SDK lazy serialization / streaming | Project consumers supply eager bytes/strings and ordinary dict/list/tuple containers; no automatic reader/generator is handed over. OpenAI HTTPX multipart does yield chunks later, but its automatic file payload is already plain bytes, not a deferred accessor. Async SDK serialization after invocation lies within the stated already-handed-over-copy boundary; no later access-layer read was found. Async Images/Qwen project transport bodies begin upon awaiting their coroutine, outside the lock: the gate proves awaitable handoff, not atomic network send. F3 concerns retained sync lock duration. |
| Admission identity and reuse | New token per ephemeral submission, closed/revoked copied contexts, parent chaining, nested dispatch refusal, foreign job/store/issuer, exact carrier/use types and restart reconstruction tests pass. Ephemeral executors are not a reusable ambient authority pool; retained tokens stay closed/revoked. In-flight revocation snapshot fails F2. |
| Failure/refusal routing | Real five-consumer passthrough tests pass. Images/Gemini cleanup `finally` blocks run; visual/identity refusals propagate to their dispatch/pipeline catch; the pipeline produces a revoked outcome and publication refuses invalid evidence. No additional crash, permanent lease leak or skipped cleanup from `is_release_refusal` was established. Our lifetime probes close consumers and leave zero leases. |
| T3 / T5 | Focused exception matrices, exact types, interrupt-versus-revocation precedence and lease-release-failure regression pass. Release cleanup preserves `KeyboardInterrupt`, `SystemExit`, `CancelledError`; no new swallowing found. |
| F2 carrier redaction | Five preparation families, transitive public/error/Pydantic/repr/DEBUG input tests and retained-container cleanup pass. Carriers/recipes retain descriptor/provenance, not bytes. No native error/log/repr export found. |
| N1 / N2 retained contracts | Maintenance decoding, both publication branches, purge integrity and metadata-only outputs pass. Early-stop diagnostics identify stages/reasons; changed use-guard interleaving tests pass. New inventory proof limitation is separately N1 above. |
| Off mode | All **12 byte pins** (nine profile digests, three gate/result bytes), the known SGLang configuration refusal and the **ten off profiles** with synthesis flags false pass. No schema/profile change in this delta. Explicit multipart tuple identity and explicit payload lifetime regressions pass. |
| 6b frozen boundary | No durable rights-row schema or pending-obligation publication/reconciliation sequence implemented or contradicted by this delta. Existing derived-kind, late-write, purge-discovery and authorization tests pass; 6b implementation and acceptance remain `not_run`. |
| Secrets / environment / evidence | No real credential inspection, GPU/model/provider/network call or install. Canonical venv used read-only; parent/pytest workers and existing child-origin regressions assert the selected worktree source. Four manifest scopes add the new admission module; scope tests pass. Candidate runtime/tests/profiles remain unchanged. |
| Performance / lifecycle | Real thread termination and lease cleanup controls pass. No GPU throughput/quality claim. The new sync lock's total-duration claim fails F3. Scratch ownership and cleanup are recorded below. |

### Every runtime delta module

| Modules | Purpose, consumer effect and explicit/off assessment |
|---|---|
| `auto_reference_access`, `admitted_threads` | Accessor-free carriers, complete-plan encoding/release, per-worker tokens, scope cleanup. Central defects F1/F2/F3; explicit plans bypass automatic scope and preserve object identity. |
| `openai_images_editor`, `gemini_editor`, `qwen_client` | Three recipe builders/five sync/async gate calls; byte counts come from verified descriptors for automatic inputs; refusals re-raise. Explicit measurements/encodings unchanged. Native paths traced and real-adapter doubles exercised. |
| `auto_references`, `visual_verifier`, `visual_composition` | Identity `judged_item` retains carrier, visual attachments retain carrier, visual worker uses admitted seam. Budget/header/hash checks retained; explicit inputs retain bytes. Visual lifetime sibling reproduced F1. |
| `reference_downscale`, `composite_transport` | Automatic Lanczos/bicubic derivation moves into access-layer computation and returns bound provenance; explicit decode/resize/descriptor path remains equivalent. No byte-returning automatic request object or hidden reference paste introduced. |
| `editor_client`, `editor_service`, `editor_worker_protocol` | Existing byte-only HTTP/body-budget/worker serialization paths now call `explicit_bytes`: automatic carrier refuses; explicit inputs return the same bytes. No alternate automatic export from these paths; propagation is intentionally fail closed. |
| `editor_process`, `local_editor` | Worker batch validation returns `LocalEditorError("unsupported", ...)` for automatic carriers; in-process decode rejects them. No implicit local transport release added. Explicit batch/decode behavior unchanged; unsupported automatic routes are not qualified by this review. |
| `openai_embeddings`, `openai_transport_safety` | Submission helper relocated into `admitted_threads`; embedding input/response awaiters use the new owned awaitable and detached-operation protocol. Embeddings carry text, not automatic images. Success-shaped text/output semantics unchanged; cancellation ownership shares F1 machinery but does not itself leak reference bytes. |
| `reviewed_authorizations` | Uses renamed `dispatch_scope` around the existing bound lease; fresh registry/bundle/allocation validation remains. No weakened durable authority binding or off-mode schema. |
| `flux2_private_http`, `gemini_reference_smoke` | Explicit reference output/evidence writes refuse automatic carriers via `explicit_bytes`; new admission module enters manifest scope. Explicit writes/evidence bytes unchanged; historical evidence not rebound. |
| `qwen21_qualification`, `images_edit_served_evidence` | Manifest-scope additions only; qualification computation/interface unchanged. Evidence becomes stale as intended after source changes. No qualification/provider run performed. |

## Research evidence and row-by-row configuration audit

**Configuration impact of this review: None.** No runtime, schema, profile, example or tracked-test edit. Review-only harnesses use test-owned paths/dummy values and are removed. The implementer's research table was reused and checked against project/installed primary source; no internet research or network action was needed or authorized.

| Question | Primary source/version | Read | Finding / evidence class |
|---|---|---|---|
| Cancellation timing | Python 3.12.10 installed `Lib/asyncio/tasks.py:210-245`, `futures.py:146-169`, project `admitted_threads` | raw + controlled experiments | `Task.cancel` cancels its waiter synchronously; shield-owner handler resumes later. The handler is not a synchronous token hook / source-verified, experiment. |
| Gate/close/refusal lifetime | Candidate `6804428..f053381`, real Images/Gemini/Qwen/visual callers and registry/store/pipeline | raw + controlled experiments | Whole-plan encoding fixed; lifecycle and revocation linearization incomplete / source-verified, experiment. |
| SDK wire/log/retry behavior | Installed OpenAI and Google SDK source; reused attempt-6a-fix research; HTTPX multipart `FileField.render_data` and Google `_gaos/utils/logger.py` | raw/reused | Bytes, base64 and URL shapes; retries disabled; Google construction-time body-debug guard preserved / source-verified. |
| Sync timeout meaning | Installed HTTPX/HTTPCore HTTP/1.1 receive loop and `SyncStream.read`; real sync SDK path with socket double | raw + offline CPU experiment | Per-I/O timeout does not bound total call or sync lock lifetime / source-verified, experiment. |
| Inventory and property | Candidate AST inventory and Hypothesis property/settings | raw + one copied-source mutant + explore run | Ordinary encoder export is uncounted; explore profile still has property's explicit 40-example cap / source-verified, experiment. |

| Operational value/behavior | Configuration path/source | Validation/profile | Override/failure evidence | Literal class and result |
|---|---|---|---|---|
| Lease TTL and expiry margin / exact deadline | `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds`; registry clock | Existing validated strict finite fields/cross-checks; ten profiles unchanged | Nondefault TTL/margin, deadline -1 us and equality tests | Configurable values; safety-bound comparison; passes original deadline schedules. |
| Dispatch-thread or live-token allowlist | `_admitted`, `OperationAdmission.live` | Existing scope/lease/issuer binding; no user setting | Worker/copy/reuse controls; F1/F2 probes | Safety-bound; incomplete operation lifetime/atomicity. |
| Synchronous cancellation / close | `AdmittedWork.cancel`, `_await`, consumer close | No setting; required lifecycle invariant | Direct work-cancel passes; six cancellation/close observations in F1 | Safety-bound; **fails F1**. |
| Purge-current snapshot and final handoff | `_check_release`, durable purge generation | Fresh registry/use validation and store lease | Owner purge + active lease controls; four F2 observations | Safety-bound; **fails F2**, including ordinary token cancellation. |
| One worker per ephemeral operation | Existing submission lifecycle, `max_workers=1` | Owned executor/done callback; no new profile default | Worker termination, ownership and late-context controls | Safety-bound ownership constant, unchanged capacity intent; passes normal termination. |
| Sync lock through transport | Scope lock; existing Qwen/editor timeout settings | Claimed bound relies on SDK timeout | Offline real SDK receives + cross-thread lock observation | Safety-bound lock choice; **defect in claimed duration guarantee, F3**. |
| Wire encodings / multipart tuples | SDK protocols; `_ENCODINGS`, `_encode` | Eager bytes/base64/URL, complete plan | Real adapters, R2-F2, tuple/cleanup/retry controls | Protocol-bound; native wire shapes pass. |
| Refusal texts / redaction | Fixed messages, opaque carriers | No bytes or payload identifiers in refusal text | Repr/DEBUG/Pydantic/error-chain controls | Protocol-bound messages; safety-bound redaction; passes. |
| Refusal passthrough | `is_release_refusal`, consumer/pipeline catches | Exact `AutoReferenceRevokedError` family | Five consumers, interrupts, lease/purge cleanup | Safety-bound; no additional routing/cleanup defect found. |
| Image/total budgets, retries, deadlines | Existing editor/Qwen/Gemini validated settings | Profiles unchanged; automatic descriptor counts reverified before release | Focused budget/config/retry tests; F3 timeout limit separately reported | Configurable, unchanged; timeout semantics limitation F3. |
| Manifest identities / transform digests | Four implementation scope tuples, bound blob/transform identity | Scope and descriptor/geometry verification | Scope/binding/downscale/composite tests | Artifact-bound hashes; protocol-bound scope names; passes. |
| Race/property/hang bounds and mutant | Tests only: WAIT 30, 30 rounds, 40 examples, focused timeouts | No deployment effect | Focused + explore + reviewer observations | Test-only; property is bounded, not exhaustive concurrency proof. |

No new model/provider/path/device/dtype/RAM/VRAM/worker/batch/geometry/inference/retry/cache/temp/output user default or ignored profile field was found. Retained constants are accounted for above. The audit cannot mark its sync-duration or synchronous-cancel rows satisfied. A Windows minimum-margin proposal remains a PM decision, not an implemented/user-approved requirement; no new bound was silently introduced.

## Commands, accounting and not_run

Use `P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `W = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S = W/.tmp/review-a7-sol`. Every invocation used `P -B`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src` (mutant: copied src), forward-slash `-o pythonpath=<same source>`, `-p no:cacheprovider`, the review import-origin plugin and `--basetemp S/<run>`. TEMP/TMP/TMPDIR and Hypothesis storage were under S; CUDA was hidden with `-1`. Canonical interpreter/pip versions were checked, without installation. The complete launcher/plugin/probe sources are preserved below so deleting scratch does not delete the reproductions.

| Run | Exact selection / settings | Actual result |
|---|---|---|
| Focused 21 modules | Sorted `tests/unit/test_auto_ref*.py` (20 files) plus `test_evidence_hash_scopes.py`, `-n 2`, S/focused | **1,020 passed, 2 review-harness failures**, 626.83 s. Both failures were fixture root derivation, not candidate behavior. |
| Corrected fixture cases + probes/explore | S/test_probes.py; `release_gate::test_release_interleavings_property --hypothesis-profile=explore`; `artifacts::test_revocation_route_authenticates_owner_and_purges`; `stage::test_runtime_persists_the_exact_bundle_and_blobs_before_the_evidence`; `-n 0`, S/probes, `-s` | **8 expected finding assertions failed, 5 passed**, 79.10 s. Both formerly blocked focused tests pass: **all 1,022 focused tests have now passed**. Eight failures reproduce F1/F2; two own positive observations establish timeout/inventory behavior; property passes with its explicit 40-example cap. No repeated-run sum is called unique coverage. |
| Visual siblings / isolated socket-duration measurement | S/test_visual_siblings.py plus `test_probes.py::test_sync_sdk_read_timeout_is_not_a_total_call_bound`, `-n 0`, S/siblings, `-s` | **2 expected finding assertions failed, 1 passed**, 10.45 s. Exact automatic URL observed after visual cancellation/close; socket span and held lock confirmed. Timeout probe repeated only to isolate receive duration and observe lock ownership. |
| One reviewer mutant | Copied src under S/mutant/src; added typed `_encode` exporter; full `test_auto_reference_reader_inventory.py` plus S/test_mutant_observation.py; `-n 0`, S/mutant-inventory | **19 passed**, 33.97 s: 18 inventory tests accept the mutant, while one observation proves its expired export. This is a **surviving inventory mutant**, not qualified runtime behavior. No author's mutants replayed. |
| Git/source boundary | `git diff f053381 --name-only -- src tests configs`; `git diff --name-only f053381..HEAD`; final status/check | No runtime/test/profile difference. Other review only appeared as a separate committed Markdown file. No commit/push by this reviewer. |

Harness correction: `composed_runtime(project_tmp)` derives the root with `project_tmp.parents[2]`. The initial reviewer redirection to S/fixture-tmp/id broke that convention and correctly triggered ledger containment refusal. The plugin now uses S/fixture-root/.tmp/tests/id. Only those two cases were rerun; no product path validation was changed. A separate native `python -c` metadata command lost its double quotes in PowerShell; version capture was moved into the local report script. Neither harness error is product evidence.

**not_run:** lint/format/flake8/mypy (author's checks reused; no concrete static suspicion); author's mutants and unchanged old negative-control archives; full suite; Linux/CI; GPU/model/live/provider/network/visual quality; GPU/resource performance; 6b durable-rights/publication implementation; indefinite response or intentionally hanging deadlock tests; reflection/private-state forgery and recall of already-handed-over SDK/remote copies. No network call, real credential access, installation, commit or push was performed.

## Durable reproduction sources

The following review-owned harnesses ran under S. They use project-owned test fixtures and labelled CPU doubles. Restore them under S and run the launcher with the selectors above to replay. The probe assertions intentionally fail on the reviewed candidate when a prohibited observation occurs. The structural mutant source is separate from candidate source. Fixture redirection owns all newly created roots; it does not delete inherited `.tmp/tests` directories.

Installed versions captured without runtime/provider imports: `{"google-genai": "2.23.0", "httpcore": "1.0.9", "httpx": "0.28.1", "hypothesis": "6.168.3", "openai": "3.13.0", "pip": "25.0.1", "pydantic": "2.13.5", "pytest": "9.1.1", "pytest-xdist": "3.8.0"}`. Python 3.12.10, Windows.

### run.py

```python
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
scratch = Path(__file__).resolve().parent
source = Path(os.environ.get('REVIEW_SOURCE', str(root / 'src'))).as_posix()
for name in ('TMP', 'TEMP', 'TMPDIR'):
    os.environ[name] = str(scratch / 'tmp')
(scratch / 'tmp').mkdir(parents=True, exist_ok=True)
os.environ.update(PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=source,
                  CUDA_VISIBLE_DEVICES='-1', HYPOTHESIS_STORAGE_DIRECTORY=str(scratch / 'hypothesis'))
sys.path[:0] = [source, str(root), str(scratch), str(root / 'tests' / 'unit')]
import image_correction
assert Path(image_correction.__file__).resolve().is_relative_to(Path(source))
import importlib.metadata as metadata
import pytest
print('Environment:', sys.executable, sys.version.split()[0], 'pip', metadata.version('pip'), flush=True)
args = sys.argv[1:]
if not args:
    args = [str(p) for p in sorted((root / 'tests' / 'unit').glob('test_auto_ref*.py'))]
    args += [str(root / 'tests/unit/test_evidence_hash_scopes.py')]
raise SystemExit(pytest.main(['-o', 'pythonpath=' + source, '-p', 'review_origin', '-p', 'no:cacheprovider',
                             '--basetemp', str(scratch / os.environ.get('REVIEW_RUN', 'focused')), '-n',
                             os.environ.get('REVIEW_WORKERS', '2'), '-q', '--tb=short', *args]))
```

### review_origin.py

```python
import os
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent

@pytest.fixture(autouse=True)
def review_import_origin():
    import image_correction
    assert Path(image_correction.__file__).resolve().is_relative_to(Path(os.environ['PYTHONPATH']).resolve())

@pytest.hookimpl(tryfirst=True)
def pytest_fixture_setup(fixturedef, request):
    if fixturedef.argname == 'project_tmp':
        from uuid import uuid4
        path = ROOT / 'fixture-root' / '.tmp' / 'tests' / uuid4().hex
        path.mkdir(parents=True)
        fixturedef.cached_result = (path, fixturedef.cache_key(request), None)
        return path

def pytest_configure(config):
    import tests.registry_authority_fixtures as fixtures
    original = fixtures.review_registry
    def owned_registry(root, *args, **kwargs):
        from uuid import uuid4
        local = ROOT / 'registry-roots' / uuid4().hex
        local.mkdir(parents=True)
        return original(local, *args, **kwargs)
    fixtures.review_registry = owned_registry
```

### test_probes.py

```python
import asyncio
import ast
import inspect
from contextlib import suppress
from threading import Event

import pytest
import image_correction.auto_reference_access as access
from image_correction.admitted_threads import submit_ephemeral_cpu_work
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.openai_images_editor import OpenAIImagesEditorAdapter
from tests.unit import test_openai_images_editor as images
from tests.unit import test_qwen_client as qwen
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image, gate_read
from tests.unit.test_auto_reference_consumer_lifetime import with_reference
from tests.unit import test_auto_reference_reader_inventory as inventory

WAIT = 30

@pytest.mark.parametrize('seam', ['ephemeral', 'admitted-thread', 'images-async'])
def test_task_cancel_before_owner_resumes(tmp_path, monkeypatch, seam):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, resume, finished = Event(), Event(), Event()
    observed, refused = [], []
    transport = images.FakeTransport()
    adapter = images.adapter(transport, settings=images.config())
    original = adapter._prepare_request
    def worker(*args):
        entered.set()
        assert resume.wait(WAIT)
        try:
            observed.append(gate_read(image) == stored.built.blobs[image.blob.sha256])
        except AutoReferenceRevokedError:
            refused.append(True)
        finally:
            finished.set()
        if args:
            return original(*args)
    async def consume():
        if seam == 'images-async':
            monkeypatch.setattr(adapter, '_prepare_request', worker)
            request = with_reference(images.edit_request(), image)
            task = asyncio.create_task(adapter.edit(request, images.route_instruction(request, images.config())))
        else:
            async def operation():
                if seam == 'ephemeral':
                    return await submit_ephemeral_cpu_work(worker)
                from image_correction.admitted_threads import run_admitted_thread
                return await run_admitted_thread(worker)
            task = asyncio.create_task(operation())
        assert await asyncio.to_thread(entered.wait, WAIT)
        try:
            assert task.cancel()
            resume.set()
            # Hold the owner loop at this legal scheduling boundary; let its worker run.
            assert finished.wait(WAIT)
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            resume.set()
            await adapter.close()
    prepared.use.dispatch(lambda: asyncio.run(consume()))
    print('TASK_CANCEL', seam, 'observed', observed, 'refused', refused)
    assert observed == [], 'reference released after Task.cancel returned, before owner resumed'

@pytest.mark.parametrize('consumer', ['images-sync', 'qwen-sync'])
@pytest.mark.parametrize('event', ['cancel', 'purge'])
def test_revocation_inside_last_check(tmp_path, monkeypatch, consumer, event):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, resume, finished = Event(), Event(), Event()
    sent = []
    original_now = stored.registry.auto_reference_now
    def clock():
        if inspect.currentframe().f_back.f_code.co_name == '_check_release':
            entered.set()
            assert resume.wait(WAIT)
        return original_now()
    monkeypatch.setattr(stored.registry, 'auto_reference_now', clock)
    if consumer == 'images-sync':
        class Transport:
            def edit_image(self, **kwargs):
                sent.append(kwargs['images'][1][1] == stored.built.blobs[image.blob.sha256])
                return transport.result
            def close(self):
                pass
        transport = images.FakeTransport()
        config = images.config()
        adapter = OpenAIImagesEditorAdapter(config, lambda: 'dummy-key', transport=Transport(), prompt_token_counter=images.counter_for(config))
        request = with_reference(images.edit_request(), image)
        def worker():
            try:
                return adapter.edit(request, images.route_instruction(request, config))
            finally:
                adapter.close()
                finished.set()
    else:
        class Transport(qwen.FakeTransport):
            def create_completion(self, **kwargs):
                sent.append(True)
                return qwen._response('{}')
        def worker():
            try:
                with qwen.QwenClient(project_root=tmp_path, config=qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local'), transport=Transport([])) as client:
                    return client.request_inline_completion(system_text='system', user_text='user', images=(prepared.identity_items[0].judged_item().reference,), owner_run_id='probe', stage='verify', response_schema={})
            finally:
                finished.set()
    async def consume():
        work = submit_ephemeral_cpu_work(worker)
        try:
            assert await asyncio.to_thread(entered.wait, WAIT)
            if event == 'cancel':
                work.cancel()
                assert not work.admission.live()
            else:
                from image_correction.correction_jobs import AutoReferencePurgeError
                from tests.unit.test_auto_reference_revocation import revoke
                with pytest.raises(AutoReferencePurgeError):
                    revoke(stored)
                assert stored.store.auto_reference_purge_state('job-1') != 'none'
            resume.set()
            assert await asyncio.to_thread(finished.wait, WAIT)
            with suppress(asyncio.CancelledError, AutoReferenceRevokedError):
                await work
        finally:
            resume.set()
    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(lambda: asyncio.run(consume()))
    print('CHECK_REVOCATION', consumer, event, 'sent', sent)
    assert sent == [], 'transport invoked after synchronous operation revocation during gate checks'

def test_inventory_accepts_direct_encoder_export():
    trees = inventory.package_trees()
    trees['new_consumer.py'] = ast.parse('from image_correction.auto_reference_access import _encode\ndef send(recipe, transport):\n    return transport(_encode(recipe))\n')
    assert inventory.call_sites(trees) == inventory.EXPECTED
    assert inventory.gate_sites(trees) == inventory.GATE_EXPECTED
    assert inventory.thread_seams(trees) == inventory.EXPECTED_SEAMS

def test_close_during_real_images_preflight(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    entered, resume = Event(), Event()
    transport = images.FakeTransport()
    adapter = images.adapter(transport, settings=images.config())
    original = adapter._prepare_request
    def preflight(*args):
        entered.set()
        assert resume.wait(WAIT)
        return original(*args)
    monkeypatch.setattr(adapter, '_prepare_request', preflight)
    async def consume():
        request = with_reference(images.edit_request(), image)
        active = asyncio.create_task(adapter.edit(request, images.route_instruction(request, images.config())))
        assert await asyncio.to_thread(entered.wait, WAIT)
        closing = asyncio.create_task(adapter.close())
        await asyncio.sleep(0)
        assert adapter._closed and not closing.done()
        resume.set()
        try:
            with suppress(AutoReferenceRevokedError):
                await active
        finally:
            await closing
    prepared.use.dispatch(lambda: asyncio.run(consume()))
    print('CLOSE_IMAGES', 'sent', len(transport.calls), 'closed', transport.closed, 'leases', len(stored.store._auto_reference_leases))
    assert transport.calls == [], 'automatic transport invoked after adapter close began'

def test_sync_sdk_read_timeout_is_not_a_total_call_bound(tmp_path):
    import json
    import time
    import httpcore
    import httpx
    import openai
    from httpcore._sync.http11 import HTTP11Connection
    from httpcore._backends.sync import SyncStream
    from image_correction.qwen_client import _OfficialOpenAITransport
    stored, _, prepared = prepared_at(tmp_path)
    configured_timeout = 0.02
    per_recv_delay = 0.01
    payload = json.dumps(qwen._response('{}')).encode()
    # This is an entirely test-owned socket double: no socket or connection is opened.
    class Socket:
        def __init__(self):
            def chunk(data):
                return f'{len(data):x}\r\n'.encode() + data + b'\r\n'
            self.parts = iter([b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n', *[chunk(b' ') for _ in range(12)], chunk(payload), b'0\r\n\r\n'])
            self.timeouts = []
            self.receive_times = []
            self.lock_observations = []
        def settimeout(self, value):
            self.timeouts.append(value)
        def recv(self, count):
            import threading
            self.receive_times.append(time.monotonic())
            if not self.lock_observations:
                lock = access._SCOPE.get().lock
                def check_lock():
                    acquired = lock.acquire(blocking=False)
                    self.lock_observations.append(acquired)
                    if acquired:
                        lock.release()
                thread = threading.Thread(target=check_lock)
                thread.start()
                thread.join(WAIT)
            time.sleep(per_recv_delay)
            return next(self.parts)
        def send(self, data):
            return len(data)
        def close(self):
            pass
    sock = Socket()
    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            connection = HTTP11Connection(httpcore.Origin(scheme=b'http', host=b'127.0.0.1', port=8080), SyncStream(sock))
            core_request = httpcore.Request(method=request.method, url=str(request.url), headers=request.headers.raw, content=request.stream, extensions=request.extensions)
            response = connection.handle_request(core_request)
            class Body(httpx.SyncByteStream):
                def __iter__(self):
                    yield from response.iter_stream()
                def close(self):
                    response.close()
            return httpx.Response(response.status, headers=response.headers, stream=Body())
    config = qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local', timeout_seconds=configured_timeout)
    transport = _OfficialOpenAITransport.__new__(_OfficialOpenAITransport)
    transport._config = config
    transport._client = openai.OpenAI(api_key='test-owned-dummy', base_url=config.base_url, max_retries=0, timeout=configured_timeout, http_client=httpx.Client(transport=OfflineTransport(), timeout=configured_timeout))
    def consume():
        started = time.monotonic()
        with qwen.QwenClient(project_root=tmp_path, config=config, transport=transport) as client:
            result = client.request_inline_completion(system_text='system', user_text='user', images=(prepared.identity_items[0].judged_item().reference,), owner_run_id='timeout-probe', stage='verify', response_schema={})
        return time.monotonic() - started, result.content
    elapsed, content = prepared.use.dispatch(consume)
    print('SYNC_TIMEOUT', elapsed, 'configured', configured_timeout, 'read_timeout_count', len(sock.timeouts), 'content', content)
    assert elapsed > 4 * configured_timeout and content == '{}'
    assert configured_timeout in sock.timeouts
    receive_span = sock.receive_times[-1] - sock.receive_times[0]
    print('SYNC_SOCKET_SPAN', receive_span, 'receives', len(sock.receive_times), 'scope_lock_acquired_by_other_thread', sock.lock_observations)
    assert receive_span > 4 * configured_timeout and sock.lock_observations == [False]
```

### test_visual_siblings.py

```python
import asyncio
import base64
from contextlib import contextmanager, suppress
from threading import Event
import pytest
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.visual_composition import QwenVisualVerifierTransport
from image_correction.visual_verifier import VisualVerifierCall, _attachment
from tests.unit import test_qwen_client as qwen
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image

WAIT = 30

@pytest.mark.parametrize('event', ['cancel-before-resume', 'close'])
def test_visual_late_worker_invokes_real_qwen_after_lifetime_ended(tmp_path, event):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    url = 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
    entered, resume, finished = Event(), Event(), Event()
    sent = []
    class Transport(qwen.FakeTransport):
        def create_completion(self, **kwargs):
            sent.append(any(block.get('image_url', {}).get('url') == url for block in kwargs['messages'][1]['content']))
            return qwen._response('{}')
    def consume():
        with qwen.QwenClient(project_root=tmp_path, config=qwen.QwenClientConfig(base_url='http://127.0.0.1:8080/v1', expected_model='qwen-local'), transport=Transport()) as client:
            @contextmanager
            def client_context():
                entered.set()
                assert resume.wait(WAIT)
                try:
                    yield client
                finally:
                    finished.set()
            visual = QwenVisualVerifierTransport(client_context=client_context, expected_model_id='qwen-local')
            call = VisualVerifierCall(request_id='test-visual', evidence_source='qwen_live', model_id='qwen-local', system_text='system', user_text='user', prompt_sha256='a' * 64, image_manifest_sha256='b' * 64, images=(_attachment(0, 'REFERENCE:test', image),), response_schema={})
            async def run():
                task = asyncio.create_task(visual(call))
                assert await asyncio.to_thread(entered.wait, WAIT)
                try:
                    if event == 'cancel-before-resume':
                        task.cancel()
                        resume.set()
                        assert finished.wait(WAIT)
                        with pytest.raises(asyncio.CancelledError):
                            await task
                    else:
                        visual.close()
                        assert visual._closed
                        resume.set()
                        with suppress(AutoReferenceRevokedError):
                            await task
                finally:
                    resume.set()
                    visual.close()
            asyncio.run(run())
    prepared.use.dispatch(consume)
    print('VISUAL_LIFETIME', event, 'sent', sent, 'leases', len(stored.store._auto_reference_leases))
    assert sent == [], 'real visual Qwen invocation released reference after cancellation or close'
```

### make_mutant.py

```python
from pathlib import Path
import shutil
root = Path(__file__).resolve().parents[2]
target = Path(__file__).resolve().parent / 'mutant' / 'src'
shutil.copytree(root / 'src', target)
path = target / 'image_correction' / 'auto_reference_access.py'
data = path.read_text(encoding='utf-8')
assert data.count('def _encode(value: ReferenceWireValue)') == 1
data += '\n\ndef unsafe_export(recipe: ReferenceWireValue) -> bytes | str:\n    return _encode(recipe)\n'
path.write_text(data, encoding='utf-8', newline='\n')
print('M1: one added typed accessor in copied auto_reference_access.py; no tracked source changed')
```

### test_mutant_observation.py

```python
import base64
from contextlib import suppress
import image_correction.auto_reference_access as access
from image_correction.correction_jobs import AutoReferenceRevokedError
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image

def test_new_typed_accessor_can_export_an_expired_encoding(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    raw = stored.built.blobs[image.blob.sha256]
    seen = []
    original = base64.b64encode
    def cross_deadline(data):
        deadline = access._SCOPE.get().lease.deadline
        stored.registry._now = lambda: deadline
        return original(data)
    monkeypatch.setattr(base64, 'b64encode', cross_deadline)
    with suppress(AutoReferenceRevokedError):
        prepared.use.dispatch(lambda: seen.append(access.unsafe_export(access.ReferenceWireValue(image, 'url'))))
    assert seen == ['data:image/png;base64,' + original(raw).decode('ascii')]
    print('M1: complete expired URL observed outside dispatch; inventory still accepts source')
```

## Cleanup and handoff

Removed only `.tmp/review-a7-sol` after all pytest/worker/client invocations finished: **88,155,862 bytes**, 5,038 files, 1,873 subdirectories; zero links/junctions found by a non-following containment scan. The root is absent. No service was started; all owned tests/SDK/socket doubles were drained/closed. Only this review Markdown remains untracked. No `runs/`, models, canonical venv, real credentials, inherited temporary roots or another reviewer tree was deleted. Exact test/probe sources and results remain in this report.

- **Current status:** REVIEW COMPLETE / FAIL. F1 and F2 reproduce new automatic releases after the applicable operation/authority ended; F3 invalidates the sync lock-duration guarantee.
- **What was already done:** exhaustive runtime/caller/audit/attack review; all 1,022 focused tests passed after correcting two reviewer-only fixture-layout errors; explore property; ten failing reviewer observations across lifecycle/check races; real offline SDK timeout/lock measurement; one surviving structural-inventory mutant; exact reproduction sources preserved here. Candidate runtime unchanged.
- **What the next agent must do:** PM triages both independent reviews into class-level fixes. Repair synchronous operation cancellation/close, release/revocation linearization and bounded sync lifecycle; add the missing schedules before another acceptance claim. Strengthen inventory proof without treating it as runtime authority. Keep 6b obligations frozen and separate.
- **What must not be repeated:** full suite here, replay of unchanged author mutants, per-instance fixes without these sibling schedules, premature provider/GPU/quality claims, secret inspection, deletion of inherited/other-agent/runs trees, commit or push by this reviewer.

VERDICT: FAIL

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 6a fix: independent Sol delta review, round 2

**Result: FAIL.** Reviewed `f098781..017bb24`, branch `r3-a3-20261007`, as the assigned fresh GPT-6.1 Sol reviewer at high effort. The reviewer did not implement the candidate. This is the second and final review round of this chain, scoped to Windows CPU/source/store contracts and labelled transport doubles.

The original round-1 reproductions now pass their regressions, but the F1 and F3 class sweeps reproduce two blocking outcomes on changed paths: reading in a cancelled worker before dispatch finishes draining, and sending an encoded reference after the lease deadline. F2, N1 and N2 are fixed. No reflection-forgery claim or provider/visual/release qualification is made.

Read the PM triage, fix brief, new handoff and round-1 Sol F1-F3/N1/N2; reused the implementer's research/audit and inspected the complete runtime/test delta and its callers. All **46 supplied source/test/profile hashes match**, checked before tests and again afterwards. During review HEAD advanced to `9d362e0bed381140fb4beae507aecbba07aac37e`, adding only the other review's Markdown file. That file's contents were not read; candidate runtime/test/profile bytes remained unchanged.

## Disposition of every triaged item

| Item | Fixed or not fixed | Reproduction and class-sweep evidence |
|---|---|---|
| F1, executor context | **Not fixed as a class; original availability reproduction fixed** | Real async and sync Images Edit adapters complete and deliver the exact admitted reference bytes. Both ephemeral and `to_thread` workers refuse after scope exit, including cancellation followed by exit. However, R2-F1 below reproduces automatic reads after cancellation while owned cleanup still holds dispatch open. |
| F2, consumer carrier lifetime/redaction | **Fixed** | Five real preparation paths: `_PreparedEdit`, visual attachment, identity `JudgedItem`, Gemini blocks and Qwen messages. Complete reference bytes/base64 absent from repr, DEBUG logs, `ValidationError.errors()` formatting and its transitive public dataclass/container input, inside dispatch and after exit. Retained accessors refuse after exit; materialized caches are cleared. Real sync/async Images Edit, identity sync/async Qwen, visual Qwen and Gemini transport boundaries exercised. |
| F3, post-resolution deadline | **Not fixed as a class; original first/cached reproductions fixed** | Genuine resolution advanced to the lease deadline; cached and first locator paths leave the outside-dispatch observation empty. Scope and lease invalidation variants also refuse. New `ReferenceWireValue` base64/data-URL return paths lack a post-encoding check: R2-F2 returns encoded data and invokes a real Gemini adapter's labelled transport at the expired deadline. |
| N1, maintenance inventory | **Fixed** | Exact secondary inventory includes normal artifact decoding, both publication checks and purge integrity reads. Existing/new publication and purge exercise integrity checks and return metadata/creation flags/counts without payload bytes. Handoff explicitly classifies the non-exporting maintenance exception; integrity safeguards remain. |
| N2, property observability | **Fixed** | Early-stop diagnostic regression includes status/stage/reasons, entered stages, requested boundary and final class. The changed interleaving property passes under `--hypothesis-profile=explore`; its explicit bound remains 24 examples. Round-1 `FlakyFailure` remains recorded with cause unestablished; this run does not erase or explain it. |

## Blocking findings

### R3-A6A-R2-SOL-F1 — P1 — copied worker admission survives cancellation during owned draining

**Changed location:** `src/image_correction/openai_transport_safety.py:53`. **Consumer path:** `src/image_correction/openai_images_editor.py:974`, `:916`; production cleanup `src/image_correction/openai_images_correction_route.py:615`. **Bug class:** cancellation/lifecycle authority, operation lifetime shorter than dispatch lifetime. **Reproduced.**

**Steps:** run the scratch selector `test_real_async_editor_worker_reads_after_cancel_during_close` using the command below. Create genuine registered authority with `prepared_at(tmp_path)`, use `first_image(prepared)`, insert that locator into `test_openai_images_editor.edit_request()`, and instantiate the real async adapter with `FakeTransport`. Wrap the genuine `_prepare_request` with event gates: enter the CPU worker, pause before accessing the reference, and retain its outcome externally. Inside dispatch create `adapter.edit(...)` as an asyncio task, wait for the worker's entry, cancel and await the edit task, then release the worker and `await adapter.close()` in `finally`, before dispatch exits.

**Observed:** the edit task raises `CancelledError`, but the worker's subsequent `image.data` equals the approved blob (`observed == [True]`). It then runs genuine preparation. No transport call occurs, the adapter closes, the worker terminates and dispatch finally propagates cancellation. **Expected:** cancellation must invalidate that operation's inherited read admission before its owned worker is drained; outside observation must remain empty. Closing/draining inside a consumer is the production route's existing lifecycle, not an artificial resurrection after scope exit.

**Why it matters:** `copy_context().run` shares the dispatch `_Scope`; cancellation never invalidates it. `_Scope.active` changes only at dispatch exit. A cancelled request can therefore continue obtaining automatic-reference bytes while its owner correctly waits for cleanup. The tracked worker matrix releases its worker only after dispatch exit, so it proves exit refusal and misses this interval.

**Minimal fix:** give copied operations cancellation-aware admission (or invalidate the applicable admission immediately on cancellation), and make every automatic accessor reject it before draining; preserve bounded worker ownership, lease release, interrupt precedence and explicit-input behavior. Add a real-adapter cancellation-plus-close regression with outside observations; do not require skipping cleanup or serialize bytes before submission.

**Sibling sweep:** direct cancellation of both the wrapped ephemeral future and an `asyncio.to_thread` task, followed by draining inside dispatch, also returns the blob (`[True]` for each). The real changed Images Edit seam is executed above. Normal and cancelled late reads after scope exit pass the tracked four-case matrix. Response parsing reaches the same executor but consumes candidate output, not an automatic locator. Visual verification uses `to_thread`; API runner/resource/Qwen pool seams were traced. The already-existing `to_thread` cancellation window is logged as a **P1 round-1 review miss in unchanged code**; the blocking delta finding independently rests on newly propagated Images Edit admission. Lifecycle/watch/sampler/native IO threads do not receive execution automatic locators through these consumer routes; service wire copies and earlier planning retrieval are distinct boundaries.

### R3-A6A-R2-SOL-F2 — P1 — encoded wire values and transport invocation outlive the last deadline check

**Changed locations:** `src/image_correction/auto_reference_access.py:208`, `:212`, `:259`; executed consumer `src/image_correction/gemini_editor.py:362`. **Sibling callers:** `src/image_correction/qwen_client.py:736`, `:946`, `:1000`. **Bug class:** time-of-check versus encoded return/transport dispatch. **Reproduced** for both encodings and the real Gemini adapter; Qwen consumer consequence source-reasoned.

**Steps:** run `test_encoded_return_after_deadline_is_observed[base64]`, `[url]`, and `test_real_gemini_invokes_transport_after_encoding_expires`. Use genuine registered authority and the registry's injected aware clock. Wrap the real `base64.b64encode`: perform actual encoding, then move the clock to the current lease deadline before returning the genuine encoded result. For the two direct wire probes start at deadline minus one microsecond, resolve a real `ReferenceWireValue(materialize(image), encoding)`, and append its result to an observation list outside dispatch. For the real adapter probe advance only when encoding the exact automatic blob; use the real Gemini editor and compiler, a test-owned call ledger and a labelled `FakeInteractions` subclass that records whether its input contains the correct reference at an expired clock.

**Observed:** both direct outside lists contain the complete reference encoding, although dispatch later raises `AutoReferenceRevokedError`. The real Gemini transport is invoked with that reference and `clock >= lease.deadline`: `sent == [(True, True)]`. Clients close successfully. **Expected:** no encoded return or new transport invocation once encoding finishes at/beyond the admitting deadline; the outside observations and transport-call list remain empty.

**Why it matters:** the repaired `MaterializedReferenceImage.data` finishes its final check before encoding starts. Encoding and URL construction are new operations between that check and the wire return. `transport_payload` yields the resolved payload without rechecking it, so this is a real new send after expiry, not a copy already handed to an SDK, an SDK that ignored cancellation, or merely an exit-time error. The synthetic clock advance models elapsed CPU work just as the accepted round-1 delayed-resolution reproduction did.

**Minimal fix:** revalidate authority/scope/lease/deadline after encoding and immediately before returning a wire value; also validate the complete materialized transport plan immediately before yielding/invoking, so an earlier value cannot age out while later fields are resolved. Preserve container cleanup and exception precedence. Cover base64 and data-URL encodings plus real consumer invocation with observations outside dispatch.

**Sibling sweep:** raw `MaterializedReferenceImage.data`, the first `AutomaticReferenceImage.data`, and both visual/inline `.data` accessors funnel through the repaired post-resolution check; their tracked deadline/scope/lease matrix passes. The raw `bytes` wire branch performs no encoding after that accessor. Base64 and URL branches both reproduce the return gap. Gemini's real call reproduces the send. Sync/async Qwen and visual/identity Qwen converge on the same URL recipe and unchecked `transport_payload` yield, so the same delayed encoding reaches their calls by source inspection. Store automatic reads retain their entry/return deadline checks; transform materialization registers/checks scope before returning an opaque object and the public byte accessor rechecks current authority. No unchanged-code blocker is needed for this finding.

## Research evidence and configuration audit

**Configuration impact of this review: None** — no runtime/configuration/profile/tracked-test edit. The temporary plugin and probes were review-owned harness files and are removed after evidence capture. The fix's research table was read first and reused; installed source and local experiments were used without external documentation/network calls.

| Question | Primary source/version | Read | Finding / evidence class |
|---|---|---|---|
| Admission, carrier and deadline repair | Project delta `f098781..017bb24`, accepted triage, round-1 review, fix handoff; 46 matching hashes | raw | Original reproductions fixed; two sibling gaps reproduced / source-verified + experiment |
| Worker cancellation and ownership | Python 3.12.10; project submit/adapter/route/visual/API/resources/Qwen pool paths; reused installed Python research | raw/reused | Copied scope ends at dispatch exit, not cancelled operation end / source-verified + experiment |
| Validation/logging input | Installed Pydantic 2.13.5 and actual preparation objects | local tests | Opaque preparation and scoped attachments redact transitive inputs / experiment |
| SDK encodings and logging | openai 3.13.0 `_base_client.py`; google-genai 2.23.0 `_gaos/utils/logger.py`, SDK logger selection; reused wire API research | raw/reused | OpenAI body logging omitted; Google ambient body-debug guard implemented/tested; encoding still needs final deadline validation / source-verified + experiment |
| Property exploration | Hypothesis 6.168.3, project conftest and changed use-guard property | raw/run | Explore profile used; explicit 24-example bound overrides profile's 2,000 maximum / source-verified + experiment |

| Changed value/contract | Configuration/source | Validation/profile | Override/failure evidence | Literal class / assessment |
|---|---|---|---|---|
| CPU submission context/owned worker | Existing executor lifecycle; no added user setting | Per-submission copied context; existing worker count/cleanup | Real adapter success, four late-worker controls; R2-F1 cancellation probe | safety-bound; cancellation lifetime incomplete |
| Lease TTL/margin and final return | `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds`; registry clock | Required finite strict values and cross-field checks; existing 300.0/1.0 profiles | Existing one-door non-default TTL/margin and invalid-value tests; first/cached resolution matrix | configurable/safety-bound; accessor fixed, encoded boundary fails R2-F2 |
| Opaque inputs/cache cleanup | Access helper, multipart, visual, inline/identity/Gemini/Qwen carriers | Immutability/redacted representation; exit clears cache | Five preparation families plus retained-input/error tests and post-exit refusal | safety-bound; passes |
| Wire types/order/encoding | Existing multipart tuples, bytes/base64/data URLs | Real sync/async adapter and Qwen/Gemini call shapes | Explicit tuple regression and automatic ordered-byte transport controls | protocol-bound; shape passes, final expiry fails |
| Transport-container cleanup | Internal owned invocation containers | Success/error/cancel `finally`; explicit-input identity retained | Tracked real transport matrices and five exact-exception reviewer probes | safety-bound; passes; SDK/remote copies remain declared non-recall boundary |
| Google ambient body-debug refusal | Existing third-party `GOOGLE_GENAI_DEBUG` | Admission/claim/dispatch guards; no logger mutation | Three changed real-adapter refusal controls | safety-bound; passes |
| Image and total budgets | Existing editor/Qwen validated config | Descriptor/actual byte-count checks; no new default | Touched consumer budget/geometry suites | configurable; passes |
| Maintenance call-site counts/non-export | Secondary reader inventory, unchanged store safeguards | Both publication branches, decoding and purge inventoried | Inventory add/remove controls and metadata-only regression | test-only; N1 fixed |
| Property diagnostics/hang guards | Tests only | Early result fields; event handshakes, 30-second test hang guard | N2 early-result regression and explore run | test-only; N2 fixed |

No model/provider/path/device/dtype/resource/geometry/inference/retry/cache/output profile change or hidden material default was introduced by this delta. Digest identities remain artifact-bound. Literal classification is present; the two safety-bound behavioral defects above block acceptance despite the audit table being complete.

## Coverage

| Dimension | Evidence and limit |
|---|---|
| Exact original F1 replay | Real async Images Edit reaches labelled transport with the admitted ordered reference; sync preparation/carrier control also passes |
| Exact original F2 replay | Retained `_PreparedEdit`, visual, identity, Gemini and Qwen carriers: no full bytes in repr/DEBUG/errors input; access refused after exit |
| Exact original F3 replay | First/cached genuine fresh-resolution clock crossing plus scope/lease invalidation; outside observation remains empty |
| Every reachable executor/thread seam | Changed ephemeral submission, route asyncio tasks/run, visual `to_thread`, API/resources/Qwen pool `to_thread`; read-after-cancel gap reproduced; read-after-exit controls pass. Watch/process/sampler/service and embedding workers classified as not execution-locator readers |
| Every downstream carrier | Images Edit multipart plan, visual call/conversion, deferred identity/JudgedItem/InlineImageAttachment, Qwen messages, Gemini blocks/retries; explicit source/mask byte contract retained |
| Every automatic byte-return/encoding path | Store door, materializer/transforms, first/cached/accessor wrappers, raw wire branch, base64 and URL recipes, full transport payload yield; R2-F2 on encoded boundary |
| Cancellation and cleanup | Workers/adapters terminate; expired/copied scope exit rejects; cancellation-before-scope-exit fails R2-F1; exact RuntimeError/CancelledError/KeyboardInterrupt/SystemExit/BaseException survive container cleanup |
| T3 precedence/T5 types | Authority exception/interrupt/release-failure matrix and exact missing-authority type test pass |
| Off-mode compatibility | 12 frozen pins (nine profile digests plus three gate bytes), 11 golden tests, known SGLang refusal; configuration sweep preserves ten off profiles and both synthesis flags false |
| Frozen 6b interfaces | No delta in store/registry/artifact publication modules or profiles; rights outcomes/pending publication obligations/reconciliation remain explicitly deferred. Neither blocker requires implementing those deferred features |
| Config/literals/research | Complete reused tables, no configuration delta; behavioral exceptions explicitly reported above |
| Evidence/security/scope | 46/46 hashes match before/after; no runtime/tracked-test modification, credential inspection, install, provider, network or GPU call; no other review contents read |

## Commands and results

`P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `W = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S = W/.tmp/review-a6a-r2-sol`. Every subprocess used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src` with forward slashes, TEMP/TMP/TMPDIR and Hypothesis/tool caches under S, `CUDA_VISIBLE_DEVICES=-1`. Canonical interpreter and pip origins were verified and remained read-only: Python 3.12.10, pip 25.0.1, pytest 9.1.1, Pydantic 2.13.5, Hypothesis 6.168.3, openai 3.13.0, google-genai 2.23.0.

Actual pytest shape:

```text
P -B -m pytest -q -n 2 <selectors> -o pythonpath=W/src
  -p no:cacheprovider -p tests.r3_a6a_r2_origin
  --basetemp=S/pytest-<label> --tb=short --junitxml=S/<label>.xml
```

Temporary plugin asserted `image_correction` origin inside parent/worker pytest, redirected `project_tmp` below S and journaled the exact legacy registry roots at creation. The retained fresh-interpreter authority regression asserts its child origin too. Scratch-only collection required registering the project Hypothesis profiles and adding its test helper directory to pytest's import path; source PYTHONPATH and `-o pythonpath` remained W/src.

| Run | Exact selectors | Result |
|---|---|---|
| Focused, 19 touched modules | `tests/unit/test_<name>.py`: `auto_reference_consumer_lifetime`, `auto_reference_execution`, `auto_reference_use_guard`, `auto_reference_one_door`, `auto_reference_authority`, `auto_reference_reader_inventory`, `auto_reference_atk_table`, `auto_reference_off_golden`, `auto_reference_config`, `auto_references`, `gemini_editor`, `openai_images_editor`, `qwen_client`, `visual_verifier`, `visual_composition`, `gemini_correction_route`, `openai_images_correction_route`, `composite_transforms`, `reference_downscale` | **733 passed**, 485.83 s; exit 0; no skipped/failed tests |
| Changed property hunt | `tests/unit/test_auto_reference_use_guard.py::test_revocation_interleavings_never_dispatch_revoked_bytes`, `--hypothesis-profile=explore` | **1 passed**, 111.05 s; 24 randomized examples; exit 0 |
| Independent probes | `S/test_review_probes.py`, `--hypothesis-profile=explore` | **11 passed**, 19.39 s; six observation-proving bug cases and five exact-exception controls; exit 0 |
| Initial scratch probe setup | Same scratch module before its conftest/profile registration repair | Exit 3 before collection: `Profile 'explore' is not registered`; no runtime evidence counted; initial error preserved here |
| Source integrity and Git | Verify all 46 supplied hashes; `git diff --check`; inspect `017bb24..HEAD` filenames only | Passed; other actor added one review document only |

Passing observation-proving probes deliberately assert the prohibited outcome. They **prove defects**, not acceptance. Counts: 733 tracked tests plus 11 distinct scratch cases; the explore execution repeats one tracked property and is not added to unique coverage. No lint/mypy or author-mutant rerun. Read the author's eight mutation targets/results as author evidence; they do not cover encoding-after-check or draining-before-scope-exit. Own mutants: **0**, because direct real-consumer reproductions already establish both blockers; no redundant mutation replay was needed.

### Reproduction cores retained after scratch cleanup

Use the existing `prepared_at`, `first_image`, adapter/compiler helpers and environment above. These abbreviated cores specify the exact synchronization/clock observation; the findings above give the complete real adapter setup.

```python
# R2-F1, real Images Edit: retain genuine preparation, gate its worker.
real_prepare = adapter._prepare_request
def delayed_prepare(*args):
    entered.set()
    assert release.wait(30)
    with suppress(AutoReferenceRevokedError):
        observed.append(image.data == stored.built.blobs[image.blob.sha256])
    return real_prepare(*args)
adapter._prepare_request = delayed_prepare
async def consume():
    task = asyncio.create_task(adapter.edit(request, instruction))
    assert await asyncio.to_thread(entered.wait, 30)
    task.cancel()
    try:
        await task
    finally:
        release.set()
        await adapter.close()
with pytest.raises(asyncio.CancelledError):
    prepared.use.dispatch(lambda: asyncio.run(consume()))
assert observed == [True]  # Prohibited read happened before scope exit.
assert not transport.calls

# R2-F2, genuine encoding with the injected clock crossing only the lease TTL.
clock = [stored.registry.auto_reference_now()]
stored.registry._now = lambda: clock[0]
real_encode = base64.b64encode
def consume():
    value = access.ReferenceWireValue(access.materialize(image), encoding)
    scope = access._SCOPE.get()
    clock[0] = scope.lease.deadline - timedelta(microseconds=1)
    def delayed(data):
        result = real_encode(data)
        clock[0] = scope.lease.deadline
        return result
    with monkeypatch.context() as patch:
        patch.setattr(access.base64, 'b64encode', delayed)
        observed.append(value._resolve())
with pytest.raises(AutoReferenceRevokedError):
    prepared.use.dispatch(consume)
assert len(observed) == 1  # Full genuine base64 or data URL returned after expiry.
```

Real Gemini sibling: use `with_reference(gemini.edit_request(), image)`, `gemini.adapter(Transport(gemini.interaction()), ledger=GeminiCallLedger(tmp_path, tmp_path / '.tmp/ledger.sqlite3'))`, and the real compiler/editor. The same encoding wrapper advances the clock only when `data == stored.built.blobs[image.blob.sha256]`. Inside `Transport.create`, record `(clock[0] >= access._SCOPE.get().lease.deadline, any(block.get('data') == real_encode(raw).decode('ascii') for block in kwargs['input']))`, then call the real fixture superclass. Execute inside `prepared.use.dispatch(lambda: asyncio.run(adapter.edit(request, compile_gemini_instruction(request))))` with an expected exit-time `AutoReferenceRevokedError`. Outside dispatch, **`sent == [(True, True)]`**, and every fake client is closed. No provider or secret loader outside the labelled fixtures is used.

## not_run

Full suite, untouched 6a suites, lint/format/flake8/mypy (no concrete suspicion requiring a rerun), author/historical mutants, own mutants beyond the zero needed for these direct reproductions, Linux/CI, GPU/models/providers/network/documentation calls, installs/downloads, live qualification, visual quality/performance, historical qualification rebinding, 6b implementation, commit and push. Original untracked round-1 probes that now have tracked fix regressions were superseded by those regressions. No `.secrets` inspection or canonical environment mutation occurred.

## Handoff

- **Current status:** REVIEW COMPLETE / FAIL for the 6a fix milestone, with two reproduced P1 class gaps. This final review round cannot accept remaining wrong-lifetime authorization/send behavior as a fail-closed residual.
- **What was already done:** read/replayed the accepted triage and round-1 cases, verified all fix hashes, reviewed changed paths/callers and all requested class sweeps, ran 733 focused tests, the explore property and 11 independent observations/exception probes, reviewed configuration/research/literals and frozen interfaces, and recorded exact outcomes.
- **What the next agent must do:** PM triages both reproduced classes and decides the new design/attempt under the two-round rule. Close cancellation admission before owned draining and validate encoded/full transport payloads at their final return/send boundary. Preserve F2/N1/N2, T3/T5 and off-mode contracts. Keep the frozen 6b durable rights/publication work separate, and perform combined review/qualification later.
- **What must not be repeated:** broad suite/static/unchanged mutant/research reruns, secret inspection, evidence rebinding, provider/GPU work, deleting unrelated scratch, treating exit-time refusal as prevention of an already-observed read/send, or promoting labelled CPU doubles to release/visual acceptance.

## Cleanup and final Git state

Removed all **53** exact journaled legacy registry roots outside S, the temporary pytest plugin, probe/runner/log/XML files and the unprotected owned scratch: **64,078,245 bytes**, 3,503 files and 1,411 directories reclaimed. Absolute workspace containment was verified first; no links/junctions were traversed. The first cleanup preflight stopped at a protected directory name before deleting anything; the conservative cleanup then excluded protected names rather than overriding the policy.

**Left:** 37 synthetic test `runs/` trees and their ancestor directories under `S/fixtures/.tmp/tests/`. The explicit no-delete rule for `runs/` was retained; their contents were not inspected during cleanup and their size was not measured. S therefore remains with only those protected fixture trees/ancestors. No temporary plugin remains. Inherited unjournaled author roots, real run evidence and sibling reviewer scratch were untouched.

All invoked Python/pytest workers, authority restart child, adapters and fake clients finished/closed; no Python test process remained at final process inspection, and no server was started. Final 46/46 hashes still match and `git diff --check` passes. Final branch/HEAD: **`r3-a3-20261007` / `9d362e0bed381140fb4beae507aecbba07aac37e`**; the later commit is the other review document only. This reviewer adds only **`tasks/R3_A3_REVIEW_A6A_R2_SOL.md`**, untracked at handoff, with no commit or push and no tracked runtime/test/configuration changes.

VERDICT: FAIL

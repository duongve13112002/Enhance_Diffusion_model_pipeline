> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 6a independent Sol review

Reviewed `93a53d4..db52283`, branch `r3-a3-20261007`, Windows CPU, as the assigned fresh GPT-6.1 Sol reviewer at high effort. This reviewer did not implement the candidate. One exhaustive pass against the PM's trusted-but-fallible-code threat model; no reflection-forgery blocker, external documentation calls, runtime/configuration/tracked-test edits, commit or push.

**Result: FAIL.** Durable mint/read resolution and locator carriers repair the attempt-5 F1/F2 reproductions. Three blocking classes remain: the real async Images Edit worker loses admission, transport preparation recreates unscoped byte carriers, and the opaque cached accessor can return bytes after its deadline. All three were reproduced with real project code, synthetic images and labelled transport doubles.

During this review another actor advanced HEAD to `5ae03f6`, adding only `tasks/R3_A3_REVIEW_A6A_GEMINI.md`. Its contents were not read. The reviewed runtime/test/profile bytes still match all 42 supplied evidence hashes.

## Findings

### R3-A6A-SOL-F1 — P1 — real Images Edit CPU preparation loses the dispatch context

**Locations:** `src/image_correction/auto_reference_access.py:144`; `src/image_correction/openai_images_editor.py:957`; `src/image_correction/openai_transport_safety.py:52`; production caller `src/image_correction/openai_images_correction_route.py:607`. **Bug class:** execution-context propagation / implemented consumer integration. **Reproduced.**

1. Use `prepared_at(tmp_path)` for genuine registered authority and allocation. Put its first admitted `AutomaticReferenceImage` into the otherwise valid `test_openai_images_editor.edit_request()` fixture, preserving the fixture's reference binding. Build `config()`, `route_instruction(request, config)`, and the real `adapter(FakeTransport(), settings=config)`.
2. Inside `prepared.use.dispatch(consumer)`, call the real adapter's `_prepare_request(request, instruction)` directly. It succeeds and its reference multipart bytes equal the admitted blob. This isolates the execution context; it is not a claim that this fixture qualifies a production destination.
3. In that same dispatch call `asyncio.run(adapter.edit(request, instruction))`, then close the adapter. **Observed:** `FAILED / ('openai_images_input_invalid',)`; zero fake transport calls. Independently, `await submit_ephemeral_cpu_work(lambda: image.data)` raises `AutoReferenceRevokedError("automatic reference read requires a live dispatch")`, while reading the same locator on the admitting thread succeeds.
4. **Expected:** real asynchronous input preparation inherits the admitted context and can consume approved locators while its lease is live. Cancellation/exit must still invalidate that context.

**Why it matters:** the production Images Edit route uses this async adapter. Its plain `ThreadPoolExecutor.submit` starts with an empty ContextVar context, so automatic references fail before transport even with valid durable authority. The new asyncio-only regression does not exercise this worker boundary. This is fail-closed availability, not an authorization bypass.

**Minimal fix:** propagate a captured context through the owned CPU submission seam, preserving the existing bounded executor lifecycle and invalidated shared scope. Add a real-adapter automatic-reference test and a worker cancellation/late-read refusal test; do not serialize automatic bytes before submitting the worker to bypass the door.

**Sibling sweep:** `asyncio.run`, tasks and `asyncio.to_thread` inherit context; the tracked async-scope test passes. The sync Images Edit preparation succeeds in the admitting context. Production `_run_call` reaches the affected async method. Explicit `ImagePayload` adapter tests pass because they require no dispatch context. The response-parsing submission uses the same seam but was not identified as an automatic-reference reader. No provider was invoked.

### R3-A6A-SOL-F2 — P1 — real transport preparation recreates byte-bearing carriers outside the opaque accessor

**Locations:** `src/image_correction/openai_images_editor.py:156`, `:1210`, `:1219`, `:1769`; siblings `src/image_correction/visual_verifier.py:232`, `:670`; `src/image_correction/auto_references.py:347`; `src/image_correction/gemini_editor.py:529`. **Bug class:** materialized carrier lifetime / transitive redaction. **Reproduced** for the Images Edit preparation object and visual attachment; identity/Gemini siblings source-reasoned.

1. Use the same genuine allocation and real synchronous preparation control as F1. Retain the returned `_PreparedEdit` in a list inside the admitted consumer.
2. At DEBUG, log `logger.debug("prepared=%r", plan)`. Pass that plan to `TypeAdapter(int).validate_python(plan)` and log the resulting `ValidationError.errors()`.
3. **Observed:** the complete synthetic automatic-reference `repr(bytes)` appears in the plan's repr, the DEBUG log and the error-list repr. After dispatch ends and the store's live-lease set is empty, `retained_plan.images[1][1]` still returns the exact reference blob. No object forgery, private field extraction or reflection is needed: `images` is the preparation object's normal field.
4. By comparison, the newly introduced `MaterializedReferenceImage` is immutable and redacted, and its accessor refuses after exit. The real visual `_attachment(..., image)` creates another frozen **dataclass** with an unconditional byte field; `ValidationError.errors()[0]['input'].data` contains its reference bytes even though its repr is redacted.
5. **Expected:** automatic-reference preparation and consumer-input carriers retain locators or an opaque, redacted, scope-bound input. Reference bytes remain inaccessible after admission ends and are absent from repr/log/error formatting.

**Why it matters:** the redesign protects one intermediate object, then immediately unwraps it into ordinary byte tuples and dataclasses. `_PreparedEdit` is a real adapter preparation carrier; the async future and transport preparation retain it. Thus the required no-carried-bytes/lifetime invariant is false. Logging was injected by the reviewer to exercise the required DEBUG probe; no existing production log of the plan is claimed.

**Minimal fix:** keep automatic preparation metadata separate from a scope-bound opaque materialization, with fixed redacted representations and validation inputs. Construct the SDK's necessary raw byte arguments only at the admitted transport invocation. Cover the actual editor/visual/identity consumer inputs and retained preparation results, not just `materialize(image)`. A dataclass with `repr=False` alone does not close serialization/error expansion.

**Sibling sweep:** source request, support, prepared allocation, work item and transform carriers now use locators and resist `model_dump`, `vars`, variadic extraction and ordinary model copies. The gap is downstream materialization: Images Edit multipart tuples are reproduced; visual byte dataclasses are reproduced; deferred identity items materialize to `JudgedItem`/inline byte attachments, and Gemini creates base64 strings in ordinary dictionaries. Those last two are reasoned siblings, not additional executed provider tests. PNG error JSON may fail UTF-8 encoding; this is not reported as successful JSON exfiltration. Full-byte DEBUG repr and `errors()` leakage are reproduced. Already-transmitted remote bytes remain the declared non-recall limit; the retained local pre-transport carrier is a different case.

### R3-A6A-SOL-F3 — P1 — cached materialized access can return after lease expiry during fresh resolution

**Location:** `src/image_correction/auto_reference_access.py:109`–`:113`. **Bug class:** deadline revalidation / time-of-check versus byte return. **Reproduced.**

1. Use the real registered fixture and its injectable registry clock. Inside dispatch, retain `value = materialize(image)` and the current lease. Keep bundle and authorization expiry later than the lease TTL.
2. Set the clock to `lease.deadline - timedelta(microseconds=1)`. Wrap the real `registry.resolve`: perform its genuine durable resolution, then advance the injected clock to `lease.deadline` before returning its genuine result. This models time elapsing during resolution, not forged authority.
3. Append `value.data` to an external observation list. **Observed:** the exact approved reference bytes are appended while the clock is at the expired deadline. Dispatch subsequently raises `AutoReferenceRevokedError`, but the observation list still contains the bytes.
4. **Expected:** no byte return when the fresh recheck finishes at or beyond the lease deadline. Exit-time refusal cannot repair an expired read that already returned bytes.

**Why it matters:** `MaterializedReferenceImage.data` checks TTL before `use.require_current()` and returns cached bytes immediately afterwards. That fresh grant check caps bundle/authorization rights, but does not recheck this dispatch's shorter TTL. The store read method has entry **and return** deadline checks; the cached accessor does not. This directly contradicts the deadline part of the 6a invariant.

**Minimal fix:** recheck the admitting scope/lease and deadline after fresh durable resolution, immediately before returning `_data`; keep the precheck. Add a regression with a retained observation outside dispatch so exit refusal cannot mask an already-returned byte value.

**Sibling sweep:** the actual store read rejects an expired full-tuple lease at entry and after its file read. Cached materialized reuse after exit also refuses. Cached reads correctly re-resolve configuration (verified by a negative control and the own mutant below). Bundle/authorization expiry reached during resolution is checked by the grant path; the reproduced gap is the shorter dispatch deadline. Initial `AutomaticReferenceImage.data` also finishes through this accessor, so its final fresh resolution shares the same last-return window; that sibling is reasoned. TTL/margin overrides do not close this ordering gap.

## Non-blocking observations and limits

### N1 — P3 — maintenance integrity reads need an explicit invariant classification

**Locations:** `src/image_correction/correction_jobs.py:1342`, `:1371`, `:1991`; `tests/unit/test_auto_reference_reader_inventory.py:15`. **Class:** invariant wording / secondary read inventory. **Source-reasoned.** Trace artifact publication and purge: they call `_read_stable_artifact`, which returns bytes for integrity checks outside consumer dispatch. The secondary allowlist covers the automatic-image export door and `_read_artifact_record`, but does not inventory these raw maintenance reads. These non-exporting integrity checks are required by existing publication/deletion safeguards; no unauthorized consumer export through them was reproduced. Literal “no bytes are read from the store” is therefore stronger than the implementation's consumer-export guarantee. Classify the maintenance exception and its non-export contract explicitly, or redesign those checks accordingly; never remove integrity checks just to satisfy a scan. Publication and purge are the sibling sweep. This note does not reopen A5-F3/F4 or change 6b's frozen interfaces.

### N2 — P3 — wider interleaving property had an unreproduced failure

**Location:** `tests/unit/test_auto_reference_use_guard.py:391`, assertion at `:270`. **Class:** property reliability / incomplete observation. **Observed once**, not a reproducible runtime finding. The explore run selected ADD / owner / composite / `('after', 'technical')`; its recorder had entered only `preflight, plan`, so `recorder.revoked` was false. Hypothesis raised `FlakyFailure` because its own replay passed. The isolated explore rerun passed all 24 configured examples. Cause is unestablished; parallel CPU contention is an inference, not a finding. Preserve the initial failure and enrich the assertion with the early pipeline result before attributing a rights violation. The deterministic sweep and full focused run passed. This is not evidence of bytes consumed after revocation.

Reflection/private-state forgery remains outside the stated threat model. The copy/pickle/scalar/foreign-store cases are still tested as ordinary API misuse. Already-sent remote/subprocess bytes cannot be recalled. Planning-time retrieval/audit is the declared earlier phase; this review does not reinterpret it as authorized execution.

## Research evidence and configuration audit

Configuration impact of **this review: None** — no runtime, configuration or tracked-test change. The implementer's research table was checked first and reused; only local primary source and installed library behavior were examined.

| Question | Primary source/version | Read | Finding / evidence class |
|---|---|---|---|
| Authority, binding, carriers and failure behavior | Reviewed project delta `93a53d4..db52283`, attempt-5 report, 6a brief/handoff and 42 matching hashes | raw | F1/F2 old attacks now refuse; new consumer/lifetime/deadline classes above / source-verified + experiment |
| Worker execution/context | Project `openai_transport_safety.py`, real adapter and `asyncio` on Python 3.12.10 | raw + local probe | Raw executor submission does not carry the active reference ContextVar / source-verified + experiment |
| Error/input formatting | Installed Pydantic 2.13.5; real preparation and visual attachment, synthetic PNG | local probe + reused 6a research | Opaque input is redacted, downstream byte carrier is not / experiment |
| Stateful exploration | Hypothesis 6.168.3, local conftest and state-machine settings | raw + run | Explicit per-test bounds override the profile; reviewer widened the machine through a scratch plugin / source-verified + experiment |

| Audited value/contract | Configuration/source | Validation and profile | Override/failure evidence | Class / result |
|---|---|---|---|---|
| Expiry safety margin | `correction.references.expiry_safety_margin_seconds` | Required finite strict float >= 0, < TTL; 1.0 in ten profiles | One-door overrides 2.0/0.1 and invalid negative/NaN/equal-TTL cases passed | configurable; schema/profile pass |
| Lease TTL | `correction.references.use_lease_ttl_seconds` | Required finite strict float > margin, <= 86,400; 300.0 in ten profiles | Overrides 17.0/0.5, zero/infinity/cross-field failures passed | configurable; F3 remains behavioral failure |
| Clock and deadline | Registry-injected aware clock, fresh resolution; store mints clock/resolver internally | One source; minimum rights/TTL deadline with margin | Durable authorization cap, read deadline, stale config, source-conflict tests passed; F3 independently reproduced | safety-bound; incomplete final accessor check |
| Binding, allocation and transforms | Exact live lease tuple, registered allocation, digest recipes | All tuple fields, no generic image export, original/intermediate/final digests | One-door and transform suites passed | safety/artifact-bound; F1/F2 consumer integration remains |
| Other deployments/resources | Unchanged model/provider/device/dtype/workers/geometry/retry/cache/output/lifecycle settings | Inherited audit; no new source default introduced by 6a | Selected existing config/consumer suites passed | no configuration delta |
| Retained literal classification | Implementer table at task lines 1074–1092 | Configurable, safety-, artifact-, protocol-bound and test-only rows present | Values and changed path inspected; no new unclassified deployment literal found | audit present; redaction/lifetime claim fails F2 |

## Coverage

| Dimension | Review result and limit |
|---|---|
| Attempt-5 F1 replay | Unregistered, expired, actor/route/config-drift claims, fresh stale issuer and carried validated-byte replacement refuse; no consumer calls |
| Store full tuple and fresh resolution | Every tuple field, copied/dead/foreign lease, registry current state, generic read/path refusal pass; consumer identity is exact object identity |
| Reference-only long-lived inputs | Request, support, allocation, work, verification reference and composite/cap transform carriers pass; downstream preparation/input gap F2 |
| Transform origin and digest | Bicubic composite then Lanczos cap recreated inside dispatch; forged recipe and later revocation refuse; no transformed byte cache on locator |
| Frozen input/redaction | Opaque materialized object passes repr/immutability/error tests; actual preparation/transport carriers fail F2 |
| Expiry and clock | Schema/profile/non-default overrides pass; cached final-return ordering fails F3 |
| T3/T5 | CancelledError, KeyboardInterrupt, SystemExit precedence, BaseException checks, release failures and exact missing-authority exception tests pass |
| Purge/409/concurrency | Descriptor lease prevents completed drain during use; 409/retry and cross-store tests pass; publication/expiry obligations remain 6b |
| Secondary AST gate | Exact image-door/helper call sites and added-alias/removal self-tests pass; no open-language taint completeness claim; maintenance note N1 |
| Off mode | 12 unchanged byte pins in 11 tests pass; all ten profiles stay off and both synthesis flags remain false |
| Large deletions | 1,421-line reader manifest and obsolete taint analyzer/tests removed; no runtime module removed; no remaining source/test import of that manifest/analyzer; runtime revocation, identity, API and transform contracts retained and run |
| Deferred 6b | A5-F3/F4/R1 explicitly open in attack table; no rights-outcome schema, pending-obligation/publication order or reconciliation-interface contradiction found |
| Evidence integrity | All 42 runtime/test/profile hashes match `R3_A3_A6A_EVIDENCE.json`; author results remain author evidence, never counted as reviewer executions |

## Commands, results and mutation evidence

`P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `W` is this worktree; `S = W/.tmp/review-a6a-sol`. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, source-only `PYTHONPATH`, TEMP/TMP/TMPDIR and tool caches below S. Canonical Python/pip remained read-only. Verified versions: Python 3.12.10, pip 25.0.1, pytest 9.1.1, Pydantic 2.13.5, Hypothesis 6.168.3.

All pytest runs: `P -B`, `-o pythonpath=<selected absolute src>`, `-p no:cacheprovider`, scratch import-origin plugin, contained basetemp; source origin asserted in parent/worker and a fresh child. Copied-source mutant uses both PYTHONPATH and pytest source override. The plugin redirects `project_tmp` into S while preserving its `.tmp/tests/<case>` shape.

| Run / actual selectors and flags | Result |
|---|---|
| Exact 40 selectors in supplied evidence `affected_command`; `-q -n 2 --basetemp=S/pytest-focused --tb=short` | **1727 passed, 1 skipped**, 672.01 s; Windows directory links unavailable |
| Scratch reviewer probes plus `test_auto_reference_off_golden.py`, `-n 0 --basetemp=S/pytest-probes` | **14 passed**, 15.12 s: three reviewer probes plus repeated 11 off-mode tests; repeated pins not added to unique coverage |
| Added deadline-boundary probe, `-n 0`, isolated | **1 passed**, 6.63 s; passing assertion proves the prohibited byte return in F3 |
| `--hypothesis-profile=explore`: `one_door::TestReferenceAuthorityMachine`, `authority::test_only_minted_same_job_same_store_sources_dispatch`, `use_guard::test_revocation_interleavings_never_dispatch_revoked_bytes`, `-n 0` | **2 passed, 1 FlakyFailure**, 119.03 s; state machine widened to **40 randomized examples x up to 25 steps**, database disabled; existing properties retain explicit 20/24-example bounds |
| Isolated explore recheck: interleaving property plus strengthened real transport-carrier probe | **2 passed**, 104.00 s; preserves initial flaky result, does not relabel it clean |
| Own cached-input config control, then one copied-source mutant S1 | Control **1 passed**, 6.37 s; S1 **assertion-killed**, 1 failed in 6.30 s |
| `git diff --check`, final evidence-hash verification | Passed; only this report added by reviewer |

**Own mutant S1 (one unique mutant, no author-mutant rerun):** remove `scope.use.require_current()` only from `MaterializedReferenceImage.data`. The focused probe materializes once, changes the issuer configuration, attempts the cached accessor and checks the returned-observation list **outside** dispatch. Baseline returns no bytes; mutant returns the blob and fails that final assertion. Initial reviewer probe used an inner `pytest.raises`; exit-time revocation masked its missing-raise assertion, so the same mutant initially survived. The probe was corrected to the external observation, controlled and killed. This is recorded as a repaired reviewer-test weakness, not a candidate-source fix or a second mutant. Author mutation evidence was sampled by reading scripts/results; M1's initial survival and strengthened exact-F1 kill are disclosed in supplied evidence.

Five distinct reviewer probes exercised the two real consumer paths, worker-context control, cached TTL boundary and cached configuration control. Observation-proving tests intentionally pass when they reproduce the bug; they are not acceptance tests. No failing import/collector attempt is counted as runtime evidence: an initial nonexistent tracked selector and a scratch-runner missing-root import were corrected. An initial error-string probe wrongly expected the full bytes in Pydantic's truncated `str(error)`; corrected full `errors()` observation and retained-carrier checks passed.

### Minimal reproduction core

Use the genuine `prepared_at` / `first_image` helpers and the shared environment above. F1/F2 use the real adapter fixture helpers, no credentials loaded or transport/network calls:

```python
stored, _, prepared = prepared_at(tmp_path)
image = first_image(prepared)
original = edit_request()
request = original.model_copy(update={"references": (
    original.references[0].model_copy(update={"image": image}),
)})
selected = config()
transport = FakeTransport()
real = adapter(transport, settings=selected)
instruction = route_instruction(request, selected)
retained = []

def consume():
    plan = real._prepare_request(request, instruction)
    assert not isinstance(plan, str)
    retained.append(plan)
    assert repr(image.data) in repr(plan)
    try:
        TypeAdapter(int).validate_python(plan)
    except ValidationError as error:
        assert repr(image.data) in repr(error.errors())
    async def run():
        result = await real.edit(request, instruction)
        await real.close()
        return result
    result = asyncio.run(run())
    assert result.reason_codes == ("openai_images_input_invalid",)
    assert not transport.calls

prepared.use.dispatch(consume)
assert not stored.store._auto_reference_leases
assert retained[0].images[1][1] == stored.built.blobs[image.blob.sha256]
```

F3 uses genuine resolution while the injected clock crosses only the lease deadline:

```python
clock = [stored.registry.auto_reference_now()]
stored.registry._now = lambda: clock[0]
observed = []
def consume():
    value = materialize(image)
    lease = _SCOPE.get().lease
    clock[0] = lease.deadline - timedelta(microseconds=1)
    resolve = stored.registry.resolve
    def delayed(*args, **kwargs):
        result = resolve(*args, **kwargs)
        clock[0] = lease.deadline
        return result
    with monkeypatch.context() as patch:
        patch.setattr(stored.registry, "resolve", delayed)
        observed.append(value.data)
with pytest.raises(AutoReferenceRevokedError):
    prepared.use.dispatch(consume)
assert observed == [stored.built.blobs[image.blob.sha256]]
```

## not_run

Full suite; lint, format and mypy (no suspicion requiring their rerun); author/historical mutants; more than one own unique mutant; Linux/CI; GPU, models, provider/network/documentation calls; installs/downloads; live qualification; visual quality/performance; historical evidence requalification; implementation of A5-F3/F4/R1 or 6b; commit and push. No `.secrets` content/path traversal or canonical environment mutation occurred.

## Handoff

- **Current status:** REVIEW COMPLETE / FAIL for the 6a milestone; Windows CPU/source/store/labelled-contract evidence, not release acceptance.
- **What was already done:** threat model, research/audit, attempt-5 reproductions and supplied hashes checked; delta/callers/deletions reviewed; all declared focused suites, state/property hunt, real consumer probes and one targeted mutant completed; findings grouped and sibling-swept; no other review contents read.
- **What the next agent must do:** PM deduplicates reviews and triages F1–F3 as 6a classes. Preserve source-bound authority, propagate admitted context safely, retain opaque consumer preparation and guard the final byte return. Keep A5-F3/F4/R1 assigned to the frozen 6b rights/publication redesign, then perform combined review/qualification.
- **What must not be repeated:** broad taint-analyzer resurrection, unchanged research/mutants/full-suite/static reruns without a concrete reason, evidence rebinding, secret inspection, provider/GPU work or treating this milestone as release/visual acceptance. Do not weaken deletion-integrity checks to hide N1 or count exit refusal as prevention of a byte return already observed.

## Cleanup and final Git state

Removed only the validated `.tmp/review-a6a-sol` tree and **24** synthetic `visual-registry-*` fixture roots created during the focused run (03:13:14–03:13:23 local, under `.tmp/tests`; selected by exact names and run interval). The legacy helper ignores the fixture override; those roots were inventoried before deletion. Reclaimed **114,267,617 bytes**, 5,156 files and 2,276 directories. No links/junctions or credential directories were traversed. Owned paths left: **0**. All invoked Python/pytest workers, restart children and adapters completed/closed; no server was started. Older sibling scratch/evidence was left untouched. All **42** supplied candidate hashes reverified. Actual final branch/HEAD: **r3-a3-20261007 / 5ae03f6**; later commit is the other review's documentation only. This reviewer adds only `tasks/R3_A3_REVIEW_A6A_SOL.md`, with no commit or push.

VERDICT: FAIL

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES S1 review (Sonnet 5.5, single pass, decision 112)

Scope: worktree `r3-svcres-s1`, `git diff 23a8bbd8 e1a9f627` (96 paths), brief `Batch 5: S1 Step 0` and `S1 report`, S1 row of `docs/note/R3-service-scaling-design.md`, pre-mortem classes 8, 11, 13, 17. Read-only except this file. Approved decisions (413) taken as given.

**Verdict: RETURN.** One reproduced P1 (knowledge capacity counter goes negative after a timed-out signal request; `/ready` then fails permanently). No authorization defect found. Everything else is P3.

## Findings

### F1 - P1 - class 13 (local in-flight accounting) / lifecycle - `reproduced`

- **Where:** `src/image_correction/knowledge_api.py` `_KnowledgeBoundaryMiddleware.__call__` (the `except TimeoutError` branch sets `release_capacity = False` and spawns `_drain_timed_out_request`) and `_drain_timed_out_request` (its `finally: await self._release_capacity()` is unconditional). The S1 change made signal requests uncounted (`counted = not is_signal_request(scope)`, `release_capacity = counted`) but did not give the drain path the same guard.
- **Input:** `GET /health` (or `GET /ready`) that runs longer than `request_timeout_seconds`, e.g. a store probe stuck on a busy SQLite file.
- **Observed:** probe `.tmp/s1-review/probe_knowledge_timeout.py` (middleware over a slow app, `_KnowledgeSignals`, `SignalFront`): `GET /health (times out) -> [504]`, then `count = -1`, then `ready_response -> 503 service_failed`. Sibling: a timed-out counted `POST` returns the count to `0` (correct).
- **Expected:** an uncounted request never releases a slot; count stays 0 and `/ready` stays 200.
- **Impact:** `requests_active = -1` fails `CapacitySnapshot` (`requests_active` is `ge=0`), so `/ready` answers 503 `service_failed` for the rest of the process life; a healthy replica is pulled by its balancer until restart. Each further occurrence also lets one more request past the admission cap (`count >= max` compares against a count that is too low). Before S1 the signal route was counted, so the release was symmetric: this is a regression of the change.
- **Minimal fix:** pass `counted` to `_drain_timed_out_request` and release only when counted (or do not spawn the draining release for an uncounted request), plus a tracked test: timed-out `GET /health` leaves `count == 0` and `/ready` 200. No existing test covers it (811 pass).
- **Sibling forms probed:** DINO `DinoBoundary`, embedding `_EmbeddingBoundaryMiddleware` and OCR `OcrBoundary` release in a `finally` under `if counted` / `-= counted` (symmetric, timeout included); SAM 3, editor and VLM count only inside handlers; correction counts in the dispatcher. Only knowledge has the separate drain-release path.

### F2 - P3 - class 11 test gap - `reproduced` (mutant)

Mutant M3 (`SignalPolicy.public_paths` always returns `{"/health", "/ready"}`) is killed by `test_service_signal_front`, `test_knowledge_signals` and `test_correction_signals`, but **survives** in `test_dino_service.py`, `test_embedding_server.py` and `test_ocr_server.py`: their 401 checks use `wrap_inbound_app(... )` with the default public set (`test_ocr_server.py:386-392`, `test_dino_service.py:845`), not the composed `compose_dino` / `compose_ocr` / `compose_managed_embedding_service` wiring. The source is correct (read: `dino_server.py` compose, `ocr_server.py:373-379`, `embedding_server.py` compose all pass `signals.policy.public_paths`), so this is not a defect, but a regression in that one argument would open `/ready` (with its capacity block) without any test failing. VLM compose (`vlm_gateway.py`, same argument) was not in the mutant run (`not_run`). Fix: one `ready` 401 assertion per composed app.

### F3 - P3 - class 17 - `reasoned`

With `signals.ready_public: true` the `/ready` body is `{"ready": false}` with no `reason`, and `RetryAfterMiddleware._advised` takes the reason from the body (`service_signal_front.py` lines ~388-391), so the public 503 from a `starting`/`draining` replica carries no `Retry-After`, while the contract says transient not-ready reasons do. Only balancer-facing probes are affected, and balancers rarely read the header. Fix: advise a 503 `{"ready": false}` document, or document the gap.

### F4 - P3 - class 17 - `reasoned`

`TRANSIENT_503_CODES` includes all `READY_REASONS`, so `service_failed`, `service_closed` and `cleanup_failed` (a stranded GPU lease or failed backend cleanup, where only a restart helps) carry `Retry-After: 5` on `/ready`, while `/health` on the same replica (`gpu_lease_stranded`) and the module comment/contract text ("a fault that needs a restart carries none") say no advice. Harmless for a health-driven balancer, wrong for a client that retries on `Retry-After`. Fix: take `service_failed`, `cleanup_failed` (and `service_closed`) out of the advised set, or reword the contract. Also `health_failure` returns the raw `failed`/`closed` state words where `/ready` uses `service_failed`/`service_closed` (cosmetic).

### F5 - P3 - class 11 - `reasoned`

`KnowledgeServiceIdentityMiddleware` (`knowledge_service_identity.py:130-137`) lets a service-principal key reach only `PUBLIC_HEALTH_PATHS` and its allowlisted routes, so `/ready` with a principal key is 403 (stricter than the curator key; not a leak), and with `ready_public: true` an anonymous poll gets 200 while a poll carrying a principal key gets 403. The S3 client of knowledge must read readiness with the curator key. Record for S3; no change needed for S1.

### F6 - P3 - class 13 - `reasoned`

`_EditorSignals.requests_active` reads `endpoint_admission` only (`editor_service.py` ~2018). The capacity-one mask-free global-edit projection has its own `global_admission` (acquired inside the endpoint admission, ~2306). On an editor whose global projection is capacity one but whose endpoint cap is larger, `/ready` reports `requests_free > 0` while a global edit would get 429. No effect on a capacity-one editor (cap 1 equals both). Fix: document, or fold the global admission into `requests_free` when it exists.

### F7 - P3 - admission residual - `reasoned` (documented by the implementer)

The VLM gateway keeps `limit_concurrency = max_open_connections` (Step 0 Q2 default, stated in `docs/deployment.md`). At that count `/ready` and `/health` are answered by uvicorn's plain-text 503 with no `Retry-After` and no JSON body, so a client sees "unknown" rather than "saturated". Accepted residual; the other seven services drop it as decided.

### F8 - P3 - `ledger_view` - `reasoned`

`GpuLeaseManager.ledger_view` (`gpu_lease.py` ~463) calls `(directory / LEDGER_NAME).is_file()` outside its `try`, so a `PermissionError` on the lease directory surfaces as a 500 from the keyed service-info instead of the fixed `unavailable` code; `snapshot_ledger` itself still does `mkdir(parents=True, exist_ok=True)`, so a ledger removed between the `is_file()` check and the call (TOCTOU) would be recreated. Both need a hostile or racing host operator; fix by moving `is_file()` into the `try` and passing a flag that forbids `mkdir`.

## Review questions answered

1. **Authorization (class 11): clean.**
   - Public paths are exactly `/health`, plus `/ready` only under `ready_public` (`SignalPolicy.public_paths`; `InboundKeyMiddleware` matches exact `scope["path"]` and `GET`/`HEAD`).
   - Probe `probe_sam3.py` (SAM 3, in-handler auth, both `ready_public` values): `/ready`, `/metrics`, `/v1/service-info` are 401 for none/wrong/`Bearer`-form headers and 200 only with the raw key; `/ready/`, `/metrics/`, `/health/` are 307 redirects with no body, `//ready`, `/READY`, `/Ready`, `/%2Fready`, `/V1/service-info`, `//health` are 404, `/ready%2F` is 307; HEAD/OPTIONS/POST on every path are 405 (no auth bypass, no data). `/health?x` is the public route by design. The only 200 without a key is `/health` (and `/ready` under `ready_public`, body `{"ready":true}` only).
   - Editor uses the same `authorize` callback (tests `test_editor_service.py:795`); middleware-keyed services (DINO, embedding, OCR, VLM, knowledge, correction) share the same exact-match middleware. `/health` bodies carry only fixed `reason` codes, no capacity.
   - `ready_public: true` is refused when `service_profile is None` (`RuntimeSettings.validate_public_readiness_scope`); the 48 committed profiles all carry `false` (diff: 48 identical `+signals:` blocks, nothing else changed in `configs/`); a refusal test and a tracked-profile sweep exist.
2. **Admission without `limit_concurrency`: clean.**
   - Every cap refuses request cap+1 with 429/503 plus `Retry-After` in the per-service wiring tests, the capacity-one editor included (811 pass).
   - `is_signal_request` is exact path and `GET`/`HEAD` only, so no real work route can sit behind a signal prefix. Mutant M1 (trailing slash counted as a signal) is killed.
   - Sockets: read in installed uvicorn 0.52.4 `h11_impl.py`: the keep-alive timer is armed only in `on_response_complete` (line 331), and `limit_concurrency` only swaps the app for a 503 responder when a request arrives (lines 224-229); it never closed connections, so it never bounded silent pre-request sockets either. Excess requests are refused before the body is read (editor `edit`/Images Edit/Generations and SAM 3 `segment` acquire admission before the multipart read; boundary middlewares for the other four). Residual bound is the OS descriptor limit, unchanged in kind; not a new resource risk.
3. **States (class 8): clean.** `starting`, `draining`, `failed`, `closed` map to 503 with the fixed reasons; `serving` with a stranded resource is `cleanup_failed`; `saturated` never 503. Correction's 503s: its own routes return only `auto_reference_revocation_state_unknown` (a string code, state unknown, no advice is right) and `/health` (restart), while `/ready` 503 carries `Retry-After`. The stated residual is acceptable.
4. **`snapshot_ledger` in service-info:** runs through `asyncio.to_thread`; a concurrent call gets `busy` (non-blocking OS lock on a second handle, same on Windows and flock); writes only when it pruned a dead holder (existing `_commit`); the `is_file()` guard prevents directory creation in the normal path (F8 for the race); output keeps `label` and `need_bytes`, no tokens or paths; fixed codes `not_budgeted`, `not_initialised`, `unavailable`, `busy`. `/ready` and `/health` never call it (tests). Linux flock row is `not_run` (the one skip).
5. **Configuration:** three required `signals.*` keys, `StrictInt ge=0` with no ceiling, loader refusal, override and refusal tests present; `server_workers` is `Literal[1]` already, the new validator only names the reason (truthful). No clamp found.
6. **Evidence:**
   - Nine golden digests: the 9 YAML diffs add only the `signals` block and the pre-change prefixes in the comment match the entry order (f492e35f, 436add65, e2cc7800, 0e0ccfa1, 9f52bb94, 79a31162, dbcca42c, d988bb46, 070334d9). The reason matches the diff. I did not recompute the old digests (`not_run`).
   - `test_evidence_hash_scopes.py`: 93 passed (once, 222 s), so the closure of the touched manifests is consistent; the stale-scope list in the report matches the touched files.
   - `contracts/README.md`, `docs/deployment.md`, `docs/editors.md`, `docs/r1-service-cli-artifacts.md` match the code, with the F3/F4 wording gaps above.
7. **Tests and cleanup:** servers in the touched tests are in-process ASGI transports or runners with doubles (no sockets left). No process of mine is left running; the only python processes tied to this worktree are the worker harness's own `cli_worker.py` pair, which I did not touch.

## Evidence

| Check | Result |
|---|---|
| New and changed test files (17 files) through `test_slot`, `-n 2`, `--rootdir` worktree | `811 passed, 1 skipped, 2 warnings in 55.55s` (skip: Linux `flock` row, `not_run`). A first attempt that also passed the worktree path as a collection argument started the whole suite; I stopped it after ~1 minute and used none of its output. |
| `test_evidence_hash_scopes.py` | `93 passed` |
| Probe SAM 3 auth matrix (4 methods x 17 paths x 4 header sets x 2 `ready_public`) | no unexpected 200 |
| Probe knowledge timeout | F1 reproduced |
| M1 trailing slash counted as signal | killed (`test_anything_else_is_a_counted_request[GET-/ready/]`) |
| M2 in-handler key check removed from `/ready` | killed (SAM 3 signals test, editor signals tests cap 1 and 2) |
| M3 `public_paths` always includes `/ready` | killed by front, knowledge, correction tests; **survived** in DINO, embedding, OCR test files (F2) |
| Mutant scratch | `.tmp/s1-review/mut` (copy of `src tests prompts configs contracts scripts tasks`), `PYTHONPATH` and pytest `pythonpath` set to the scratch `src`; the failures prove the mutated code ran. I did not print `image_correction.__file__` under pytest for the mutant runs. |
| ruff / mypy | `not_run` (no concrete suspicion) |

## Coverage

| Dimension | Status |
|---|---|
| Authorization, 8 services (path variants, methods, key forms) | clean; SAM 3 probed live, the others by shared exact-match middleware read and per-service tests; test gap F2; F5 note |
| Admission / cap+1 / signals outside the cap | clean |
| Unbounded sockets after dropping `limit_concurrency` | clean, reasoned from uvicorn source (VLM keeps it, F7) |
| States and `Retry-After` allowlists | F3, F4 (P3) |
| Local in-flight accounting (class 13) | **F1 (P1)**, F6 (P3) |
| `snapshot_ledger` / `ledger_view` | F8 (P3), otherwise clean |
| Configuration (section 5) | clean |
| Golden digests, hash scopes | clean |
| Docs vs code | clean except F3/F4 wording |
| Tests, lifecycle, cleanup | clean (F1 and F2 are missing tests) |

## Handoff

Current status: review done, verdict RETURN on F1 only; F2-F8 are non-blocking. What the next agent must do: fix F1 in `knowledge_api.py` with a tracked test (timed-out signal request leaves count 0 and `/ready` 200) and a mutant on the guard; optionally F2-F4 in the same attempt; delta re-review of those lines only. What must not be repeated: the 811-test run, the hash-scope run, the SAM 3 matrix, M1-M3 (unless the touched bytes change).

## Delta review (Sonnet)

Sonnet 5.5, single pass (decision 112(4)), read-only except this section. Scope: `git diff a8e61a63 b3a08efc`, the knowledge/DINO/embedding/VLM/editor/signal-front/`gpu_lease` source lines, the new accounting test, the docs. **Verdict: READY.** No P0-P2. One P3 sibling of the F1 class (embedding and knowledge outer cancel) is reproduced but not reachable by a new request in production; four more P3 notes.

### Per-finding status

| Finding | Status | Evidence |
|---|---|---|
| F1 P1 | **fixed, for the class** | The drain takes `release=counted` (`knowledge_api.py:564,590,612`), `release_capacity = False` and the drain exist before the first await (`559-566`), `_release_capacity` is synchronous (`645-649`). The same class was swept: DINO/embedding releases are synchronous (`dino_server.py:213-215`, `embedding_server.py:275-277`); VLM `active += 1` sits directly before `try` (`vlm_gateway.py:333`). New test file run on the **old** sources (scratch, `git show a8e61a63:` of knowledge/dino/embedding): `9 failed, 31 passed`, incl. the Hypothesis property `[knowledge]`; green on the new bytes |
| F2 P3 | fixed | composed-app `/ready` tests in the DINO, embedding, OCR files (in the 651-test run); `public_paths` mutant was killed in the implementer's run, not re-run by me |
| F3 P3 | fixed | `service_signal_front.py:342-353`: the handler sets `Retry-After` when `reason in ADVISED_READY_REASONS`; the middleware no longer reads a ready reason (`_advised`, `396-405`); `reason None` and `service_failed` get none |
| F4 P3 | fixed | `ADVISED_READY_REASONS = {service_starting, service_draining}` (`service_signal_front.py:72-79`); `TRANSIENT_503_CODES` built from it |
| F5 P3 | documented | `contracts/README.md` Auth bullet (key classes, principal key 403 on knowledge) |
| F6 P3 | fixed, one nit (N3) | `editor_service.py:1836-1875`: `requests_free` is 0 while the global slot is taken; the capacity-one editor is unchanged |
| F7 P3 | documented | `contracts/README.md` Admission, `docs/deployment.md` |
| F8 P3 | fixed | `gpu_lease.py:463-532`: `is_file()` inside the `try`; `_read_ledger_without_writing` opens the mutex without `O_CREAT`, non-blocking lock, no write; verified below |
| Gemini P3-1 | documented and tested | peek bound note in contracts/notes; `/ready` bodies bounded by a test. Gemini P3-2 stays the PM's patch |

### Sweep table: `file:line` claims checked (all eight services)

All acquire/release lines match the source, with one drift: knowledge's normal `finally` release is at `knowledge_api.py:587-588`, not `585-586` (the line numbers moved by two; no code consequence). Confirmed by reading: knowledge `527,548 / 559-573 / 590-615`; DINO `183-189 / 209-215` (cancel branch `_stop_owned`, then `finally`); embedding `249-255 / 274-277`; OCR `167-171 / 184-188` (cancel branch `_stop_owned`); SAM 3 endpoint `1134 / 1209` plus the inner admission `307-326` (held while the worker thread submits, so a cancelled handler cannot free the thread's slot); editor `2129/2163`, `2296/2327-2329/2366-2368`, `2415/2467` (no await between `acquire` and `try`; `global_held` set right after the global acquire); VLM `333 / 359-360`; correction `646` (load is `len(_tasks)`), added `868` with no await after `create_task`, popped in `owned()` `finally` `841-844`; the only `cancel()` of those tasks is `close()` (`722-731`), so a cancel before first step cannot strand an entry on a live service. Editor `510-554, 580-614, 653-691` (late-completion release owned by the scheduler) were not re-read beyond the acquire/release lines (`not_run`).

### Residual verdict: the embedding outer-cancel form

**It is a sibling of the F1 class** (a release tied to the middleware coroutine, not to the work it guarded), and it is wider than the report says: **knowledge has it too.** Probe `.tmp/s1-drev/test_probe_cancel.py` (production boundaries, scripted inner app, cap 2, two admitted requests, one client cancelled, then one more request): `dino: count=1 running=1`, `ocr: count=1 running=1` (both stop the work in an explicit `CancelledError` branch), **`embedding: count=1 running=2`, `knowledge: count=1 running=2`**; after the extra request `running = 3` against a cap of 2. Each outer cancel lets one more unit of work past the cap. Reproduced.

**Severity: P3, non-blocking** (no concrete wrong outcome on a live service):

- The only producer of an outer cancel at these boundaries is uvicorn's graceful-shutdown timeout (`uvicorn/server.py:296-298`: `t.cancel(...)` on the running request tasks). That runs after `server.close()` and `connection.shutdown()` (`server.py:272-280`), so no new request can be admitted afterwards. Keep-alive, client disconnect and timeouts do not cancel the app task (`h11_impl.py`: only the keep-alive timer is cancelled); the middlewares above the boundary (`RetryAfterMiddleware`, `InboundKeyMiddleware`) contain no `wait_for`/cancel (grep).
- The orphan in embedding is a waiter on `ManagedEmbeddingService` (its own queue, limits and `close()` drain); knowledge's task is tracked in `_requests` and cancelled by `_shutdown_owned_requests` at lifespan shutdown. So GPU or model work is bounded by the service's own limits, not by this count.
- It does matter for an in-process harness or a future wrapper that cancels the app call while the process lives (the probe): there the cap is exceeded and the signal says `requests_free` > 0.
- Other services, same form: VLM (handler cancel: `finally` frees the slot, `cancel` event is set only on `TimeoutError`, `vlm_gateway.py:346-348`, so the upstream thread runs on) and SAM 3 (inner admission holds, bounded). Same shutdown-only reachability.

Minimal fix (post-S1, not blocking): in embedding and knowledge add `except asyncio.CancelledError:` that cancels and drains the work task (as DINO/OCR do with `_stop_owned`) before re-raising, and extend the property so the scripted app counts running work and asserts `running <= CAP`; that assertion is red today for embedding and knowledge on a `cancel` action. Record it as a follow-up in the PM's list.

### New findings (all P3, none blocks)

- **N1 - P3 - class 13, `reproduced`:** the residual above (embedding, knowledge; VLM by `reasoned`).
- **N2 - P3 - test gap, `reproduced`:** `test_service_admission_accounting.py` drives the production middlewares (real classes, scripted inner app, real tiny deadlines; settings are `SimpleNamespace`/`_api_settings` doubles) and fails on the old code (9 failures), but it asserts only `0 <= count <= CAP` and `count == 0` at the end. It cannot see "count freed while the work still runs" (N1). Fix: count running work in `Script.app`.
- **N3 - P3 - `reasoned`:** editor `_EditorSignals.counters` (`editor_service.py:1860-1873`) reports `requests_active = limit - max(free, 0)`. While the global slot is taken and the endpoint cap is above 1, `requests_active` shows `limit` although one request runs, and `requests_free` is 0 although a masked edit would be admitted. The contract documents the `requests_free` part only. A conservative, safe overstatement; add one sentence on `requests_active` or leave.
- **N4 - P3 - style:** `gpu_lease.py:522` calls the private `gpu_ledger._holder_alive`. Correct and read-only (see below); a public reader in S0 later, as the implementer noted.
- **N5 - P3 - doc nit:** `contracts/README.md` Retry-After bullet lost a separator ("except `resource_limited` (...) to a `503`...").

### Regression checks

- **Public paths, keyed `/ready`:** unchanged lines only add the `reason` return and the handler header; the composed-app tests (DINO, embedding, OCR) pass in the 651-test run. **`Retry-After`:** only `service_starting`, `service_draining` (handler) and the 429/transient-503 allowlists (middleware); `_advised` without the document branch returns `False` for an unparsable or error-less 503 (same as before), and a 429 is advised as before.
- **`ledger_view` (`gpu_lease.py:463-532`):** creates and writes nothing. Missing directory or ledger file: `is_file()` false, `not_initialised`, no `mkdir`; a mutex file removed after the check: `os.open` without `O_CREAT` raises `FileNotFoundError`, an `OSError`, so `unavailable`; `PermissionError` on the check is inside the `try`. The mutex is taken non-blocking (`None` becomes the fixed busy code) and released in `finally` before `os.close`. `read_ledger` is read-only; dead holders are dropped from the in-memory records only. A holder file missing from disk raises `LedgerError`, so `unavailable`.
- **`gpu_ledger._holder_alive` (`gpu_ledger.py:335-358`):** correct to call. It opens the holder file with `create=False` (`_open`, same flags as the mutex open here), takes a non-blocking lock (held means alive), and unlocks and closes immediately; no write. Its only side effect is a transient lock on the holder file of a **dead** holder, under the ledger mutex, exactly what `_prune` does. Mutant B (always keep dead holders) was killed by two `test_gpu_ledger.py` tests.
- **Docs vs code:** `contracts/README.md`, `docs/deployment.md`, `implementation-notes.md` match the code (transient set, `ADVISED_READY_REASONS`, sync releases, ledger view, VLM plain-text 503, principal-key 403), except N3 and N5.

### Evidence

| Check | Result |
|---|---|
| 11 changed or new test files through `test_slot`, `-n 2`, worktree `src` first (origin asserted), `ANTHROPIC_*` unset | `651 passed, 1 skipped` (the Linux `flock` row, `not_run`) |
| New accounting file on the **pre-fix** knowledge/DINO/embedding sources (scratch) | `9 failed, 31 passed` (property `[knowledge]` among the failures) |
| Hypothesis hunt, scratch file importing the production `_drive`, `max_examples=120`, `derandomize=False`, no deadline, 4 services, `-n 2` | `4 passed`. The `explore` profile is registered in `tests/conftest.py`; the committed test sets its own `max_examples=25` (the profile does not widen it), so the hunt used its own settings |
| Probe outer cancel, 4 services | N1 reproduced (embedding, knowledge) |
| Mutant A: drop `release_capacity = False` in the knowledge timeout branch (double release) | killed (5 failures in the accounting file) |
| Mutant B: `_read_ledger_without_writing` keeps dead holders | killed (`test_ledger_view_reports_the_reservations_without_tokens_or_paths`, `test_ledger_view_writes_nothing_when_it_drops_a_dead_holder`) |
| Mutant C: DINO `finally` decrements for signal requests too | killed (5 failures, `[dino]`) |
| Scratch | `.tmp/s1-drev/mut` (copy of `src tests prompts configs contracts scripts tasks`); `image_correction.__file__` printed under the scratch tree before each mutant run; mutants run on the scratch copy only |
| ruff, mypy, hash-scope and golden runs | `not_run` (no concrete suspicion; the implementer's runs stand) |

### Coverage

| Dimension | Status |
|---|---|
| Each listed finding fixed or documented | clean |
| F1 class sweep, eight services (release, timeout, cancel, exception) | clean for the counter; N1/N2 residual (P3) |
| Hypothesis property drives production, fails on old code | clean (N2 gap) |
| Authorization, public paths, `/ready` keying | clean (unchanged lines; composed-app tests pass) |
| `Retry-After` scope | clean |
| `ledger_view` read-only | clean |
| Editor `requests_free` | clean (N3) |
| Docs vs code | clean (N5) |

### Handoff

Current status: delta review done, **READY**; no file other than this section was edited; scratch `.tmp/s1-drev/` (mutant copy, two probe files, basetemp) is **not deleted**: the delete command was denied by the harness, so the PM removes it; nothing is left running. For the PM: follow-up for the embedding/knowledge (and VLM) outer-cancel form (N1/N2), not a blocker for S1; the 8 ignored local profiles and Ubuntu CI stay the PM's. What must not be repeated: the 651-test run, mutants A-C, the old-source comparison, the hunt (unless the touched bytes change).

## Delta review 2 (Sonnet)

Sonnet 5.5, single pass (decisions 112(4), 130; last round of the chain), read-only except this section. Scope: `git diff 167ae7c4 16d3d7f4` (embedding, knowledge, VLM gateway, the accounting and VLM tests, the docs). **Verdict: READY.** No P0-P2; no concrete wrong outcome found. Four P3 notes (three test-sensitivity gaps proved by mutants, one reasoned bound).

### Per-item status

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Embedding and knowledge: outer cancel holds the slot until the work stops | **clean** | Embedding `_stop_owned` (`embedding_server.py:280-292`): `task.cancel()`, bounded wait, then `while not task.done(): suppress(CancelledError): await shield(task)`; the `finally` decrement (`276-278`) runs only after the task is done, on every exit (a task exception propagates out of `_stop_owned`, but the task is done by then). Knowledge (`knowledge_api.py:586-591`): `task.cancel()`, `_drain_task_nonabandoning` (survives repeated cancels, `163-179`), re-raise, then the `finally`. Past `cleanup_timeout_seconds` the slot stays taken (stubborn double, `test_a_cancelled_caller_keeps_the_slot_until_its_work_has_stopped`), same as DINO and OCR. |
| 1a | Any path where the slot is never returned | **none found** | The count is taken with no await before the `try` (embedding `255-259`, knowledge `548-552`); the only way not to return it is a work task that never ends. Embedding's `_serve` and knowledge's `_serve` are cancellable at every await (a cancelled `to_thread` await returns at once), so the task ends; a task that really ignores cancel keeps the slot by design (the stubborn row). A task cancelled from inside (knowledge `_shutdown_owned_requests`) makes the shield raise `CancelledError` in the handler: the new branch finds the task done, drains nothing, re-raises, releases once (same outcome as before the change). |
| 1b | Shutdown with S2's drain | **clean, reasoned** | S2 (`POST /v1/drain`) is not in this tree. Knowledge shutdown (`_shutdown_owned_requests`) cancels the tracked tasks and drains them; the handler's drain waits on the same task, neither waits on the other, so no cycle. Embedding has no tracked set; uvicorn's cancel reaches the handler, which cancels and waits for its own task. A drain that waits for `count == 0` now waits for the real work, which is the point; it ends when the work stops. A stubborn task blocks shutdown in DINO, OCR, knowledge (already) and embedding (new); it is the stated rule and not reachable with cancellable awaits. |
| 2 | VLM gateway hand-off | **clean**, one P3 bound (N4) | See the proof below. |
| 3 | Property | **clean** | `_in_bounds` (`test_service_admission_accounting.py:165-169`) asserts `running <= count <= CAP` on the real middlewares; `Script.app` counts `/work` only; the gates open in a `finally` (`196-199`) and in the cancel test (`324-325`), so a failed bound cannot hang the loop. `explore` hunt: committed file under `--hypothesis-profile=explore` plus a scratch copy of `_drive` at `max_examples=400`, `derandomize=False`, no deadline, four services: **52 passed** in 367 s. The committed test pins `max_examples=25`, so the `explore` profile does not widen it (N2). |
| 4 | Editor `requests_active` | **clean** | `CapacitySnapshot` rejects `requests_free != max(0, limit - requests_active)` (`service_signals.py:84-85`), so the derived value is forced. The sentence in `contracts/README.md` is true: `/v1/service-info` returns the top-level `active_endpoint_requests: endpoint_admission.active` (`editor_service.py:2077`, not in this diff). The `signals.capacity` block there carries the derived value. |
| 5 | Regression in changed lines, docs | **clean** | 166 tests pass. `embedding_server.py` timeout branch now waits for the task through the same helper (a stubborn embedding task delays the 504, as DINO does). N5 separator restored (`contracts/README.md:44`). The `implementation-notes.md` and `contracts/README.md` sentences match the code. |

### VLM gateway proof (`vlm_gateway.py:326-387`)

- **Release exactly once, every ending.** `release_now` is set `False` only in the one branch that registers `return_slot` (`358-364`: `cancel.set()`, `release_now = False`, `add_done_callback`, `raise`; no await, nothing that can raise between the three). Success, 400, 413, `ServiceBusyError`, lease conflict, stranded, `QwenServiceError`, `httpx.HTTPError`: `release_now` stays `True`, the `finally` decrements once, the callback is never registered. Cancel or the `asyncio.timeout` 504: the shield raises `CancelledError`, the callback owns the single decrement, the `finally` skips it. A cancel before `forwarding` exists (body read, validation): `release_now` is `True`, the `finally` releases. The callback decrements first and then retrieves the exception (`worker.exception()` cannot raise on a done, non-cancelled future), so an exception inside it cannot skip the release and no "never retrieved" log appears. If `forwarding` is already done at registration, the loop calls the callback on the next iteration (once).
- **Probe (reproduced).** Cap 1, handler cancelled while the thread is held, then the thread ends in `ok`, `QwenServiceError`, `RuntimeError`: `requests_active` is 1 while held, a second request gets `429`, and it returns to 0 once (never negative) in all three; 150 random cancel-versus-completion races end at 0 with no drift (`.tmp/s1-drev2/test_vlm_probe.py`, 4 passed).
- **The thread ends: bound.** Streaming is refused (`vlm_gateway.py:467-481`), so the reply is one body. The thread runs `pool.lease(deadline, cancel_event)` (start bounded by `deadline` and the cancel event, `qwen_service.py:470-533`; the resident path waits at most to `deadline`, `422-438`), then `post_to_replica` with `httpx.Timeout(remaining)` where `remaining = deadline - clock()` (`vlm_gateway.py:402-408`; `Timeout(x)` sets connect, read, write and pool to `x`, checked on httpx 0.28.1). The deadline is `clock() + settings.request_timeout_seconds` taken at admission, so the gateway profile key `request_timeout_seconds` (720 s in `configs/services/vlm-b3.example.yaml:144`) bounds the call; a silent or hung replica ends at about that deadline. After it, the last lease exit may stop the server inside the thread (`lease` `finally`, `_stop_locked(deadline=shutdown_deadline)`), bounded by `2 * shutdown_timeout_seconds` (`maximum_stop_seconds`). A cancelled caller therefore holds the slot for the real remaining work (the GPU is busy; that is the intent) and for no longer than the deadline plus the stop window.
- **Hung upstream rated.** A replica that dribbles bytes (a byte per read window, up to `max_response_bytes`) is not bounded by a total deadline (the read timeout is per read; `iter_bytes` has no deadline check). With streaming refused and llama.cpp writing a non-streaming body at once, I found no producer: P3 (N4), no concrete wrong outcome.

### Findings (all P3, none blocks)

- **N1 - P3 - test gap, `reproduced` (mutant A).** Bug class: release-on-every-ending test coverage. `vlm_gateway.py:336-340`: mutant "`return_slot` decrements only when the worker did not fail" (`if worker.cancelled() or worker.exception() is None: active -= 1`) **survives** all 166 committed tests (the committed cancel test ends the thread with success only). It is killed by my probe (`[error]`, `[exception]`). Impact: a future edit could leak the slot after a cancelled caller and a failing upstream, undetected. Minimal fix: parametrize `test_a_cancelled_caller_does_not_free_the_slot_of_a_running_upstream_call` over a thread that returns, raises `QwenServiceError`, raises another exception.
- **N2 - P3 - test sensitivity, `reproduced` (mutant B).** `embedding_server.py:263-264`: mutant "timeout branch only `task.cancel()`, no wait" **survives** the committed accounting file (48 passed): the deterministic tests cancel the caller, not the deadline, for `stubborn`, and the property's `max_examples=25` (derandomized) never draws `start stubborn` plus `tick`. A 400-example hunt kills it (`AssertionError: (1, 0)`, running 1, count 0). Impact: the second-cancel-frees-early claim in the report has no deterministic test. Minimal fix: add the `stubborn` row to `test_every_ending_of_a_request_returns_the_count_to_zero` or a deadline variant of the cancel test, asserting `(count, running) == (1, 1)` after the 504 and `(0, 0)` after the gate opens.
- **N3 - P3 - test gap, `reproduced` (mutant C).** `knowledge_api.py:586-591`: mutant `return` instead of `raise` (swallows the caller's cancel) **survives** the accounting and knowledge API tests (140 passed). The code is right; nothing asserts that the cancel is re-raised. Minimal fix: in the cancel test assert the client task was cancelled (`client.cancelled()` or the `CancelledError` from the middleware) for both services.
- **N4 - P3 - bound, `reasoned`.** `vlm_gateway.py:189,405-408`: the upstream timeout is per phase, not a total deadline (see above). Not reachable with the current gateway; optional hardening is a deadline check in the `iter_bytes` loop.
- **Doc nit (not a finding).** `contracts/README.md` could name `active_endpoint_requests` as the real editor count, and the Admission bullet could say that a VLM `requests_active` can read 1 after a `504` until the upstream thread ends (today only in `implementation-notes.md` and the task report).

### Evidence

| Check | Result |
|---|---|
| Changed test files (`test_service_admission_accounting.py`, `test_wp12_vlm.py`) through `test_slot`, `-n 2`, worktree `src` first (origin printed under the worktree), `ANTHROPIC_*` empty | `166 passed` |
| `--hypothesis-profile=explore` hunt (scratch `_drive`, 400 examples, 4 services, plus the committed file) | `52 passed`, 367 s |
| Probe: VLM cancel then ok/error/exception, cap-1 refusal, 150 random cancel-vs-completion races | `4 passed` (first run failed on my own probe: cap 2 let the second request run the raising thread; fixed to cap 1) |
| Mutants on the scratch copy `.tmp/s1-drev2/mut` (`image_correction.__file__` printed under it before the runs) | A survives committed tests (killed by probe); B survives committed tests (killed by 400-example hunt); C survives. Three of three survive the committed tests: N1-N3 |
| ruff, mypy, full suite, Linux, GPU, a real socket, uvicorn shutdown | `not_run` (no concrete suspicion; the implementer's runs stand; CI is canonical) |

### Coverage

| Dimension | Status |
|---|---|
| Correctness, embedding and knowledge release | clean |
| Failure, cancel and exception paths (VLM callback) | clean, proved and probed |
| Lifecycle, shutdown and drain | clean (reasoned; S2 absent) |
| Property on the real middlewares, no hang | clean (N2 sensitivity) |
| Editor `requests_active` doc | clean |
| Security, secrets, authorization | clean (no changed line touches them) |
| Configuration audit | clean (no new literal; `request_timeout_seconds` and `cleanup_timeout_seconds` are profile values) |
| Tests | P3 gaps N1-N3 |
| Docs vs code | clean (doc nit) |

### Handoff

- **Current status:** delta review 2 done, **READY**; no file other than this section was edited; the scratch `.tmp/s1-drev2/` is removed at the end of this pass (see the final reply); nothing is left running.
- **For the PM:** N1-N3 are optional hardening of three tests (about ten lines), not blockers; N4 is a post-S1 note. Ubuntu CI and the local profiles stay the PM's.
- **What must not be repeated:** the 166-test run, the 52-test hunt, the three mutants, unless the bytes change.

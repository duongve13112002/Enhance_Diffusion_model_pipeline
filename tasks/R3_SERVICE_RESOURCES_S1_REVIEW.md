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

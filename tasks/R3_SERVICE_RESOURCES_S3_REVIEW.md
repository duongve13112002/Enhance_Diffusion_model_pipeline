# R3-SERVICE-RESOURCES S3 review (Sonnet 5.5, single pass, decision 112)

Scope: `git diff 11705e32 f9f9b8e1` in worktree `r3-svcres-s3` (merge commit `f9f9b8e1`). Decisions 112, 130, 315, 371, 373, 413, 416(4); R-254, R-255, R-261. Read-only; no Git write, network, GPU, paid call or install. Step 0: read-only role, so this header replaces it: unknowns none blocking, plan = read the dispatch core and the five clients, run the changed tests once, one Hypothesis hunt, three mutants, merge and profile checks.

## Verdict: READY (no P0-P2). Eleven P3 findings, three of them worth fixing at integration (F1, F2, F3).

No wrong outcome was found in the re-send, job-pinning, dispatch-choice or merge paths. The code behaves as the contract says; what is missing is mostly test and document coverage around it.

## Evidence

| Check | Result |
|---|---|
| Changed and new test files plus `test_evidence_hash_scopes`, `test_openai_embeddings`, `test_qwen_client`, `test_sam3_client` (28 files, once, `test_slot`, `-n 2`, `ANTHROPIC_*` cleared, `PYTHONPATH` = worktree `src`, basetemp under `.tmp/s3-review/pt`) | `1781 passed, 6 skipped in 275.96s`; skips: 3 directory-symlink/short-name host limits (WinError 1314), 2 Linux-only process-group tests (`test_vast_host_runtime`) |
| `--hypothesis-profile=explore` on the dispatch property | passes, but see F7: the decorator's own `max_examples=250` overrides the profile, so `explore` is the same size as `ci` |
| Larger hunt: the same property body, 40 000 examples, random seed (`.tmp/s3-review/hunt.py`) | **fails** on the property's own oracle (F7); with the oracle corrected, 40 000 examples pass: the code is right, the oracle is wrong |
| Mutants (scratch copy `.tmp/s3-review/mut`, `image_correction.__file__` checked under the scratch tree) | M-C `_allowed` lone-endpoint guard weakened (`others or slots`): **killed**, by the Hypothesis property only (F6). M-B SAM 3 `_is_connect_failure` always `True` (a lost reply counted as never sent): **survived**, 259 passed over the dispatch, SAM 3, generation and DINO files and 120 passed over every other SAM 3 test (F2). M-A generation job client default outcome `ambiguous` -> `not_sent`: **killed** (`test_a_refusal_after_an_attempt_of_unknown_outcome_is_not_a_proof`) |
| Probes (no network; `.tmp/s3-review/sam_probe.py`, `classify_probe.py`) | SAM 3 client over a scripted transport behaves correctly: read timeout, 2 endpoints, non-idempotent -> 1 send then `transport_failed`; idempotent -> A then B; connect error -> A then B; 503 + `Retry-After` -> A then B; 502 -> surfaced, no re-send; one endpoint, idempotent -> same endpoint once. SDK classifier: see F8 |
| Merge | `merge_check.py`: every line either side added relative to the base is in the merge, except superseded S3 lines (the DINO "lone endpoint is not retried" text and test, nine old golden pins and their comment); every line the batch removed is still removed. 48 committed non-overlay profiles load; the 38 that fail are partial overlays/fragments (`policy.preservation_mode is required`) and the pre-existing `wp8.example.yaml` legacy-generation refusal, none of them touched by S3 |
| Lint/type | not rerun (author ran once on the merged bytes; no concrete suspicion) |

## Answers to the brief's questions

1. **`_allowed` restoration.** `resend_other_endpoint` is returned by `next_attempt` only for `pure_compute` with `idempotent: true` after an ambiguous attempt (`service_dispatch.py:83-90`; `idempotent` is refused for any other class in `next_attempt` and in `check_dispatch_block`). `paid` and a non-idempotent `pure_compute` end at `stop_unknown_outcome`; `job_submission` returns `resend_same_endpoint`. So the lone-endpoint branch (`client_dispatch.py:299`) is unreachable for a paid, job or non-idempotent call. Gemini and Claude have no pool and are not in the diff. Probe and mutant M-C confirm it. **The residual cap** (two consecutive 502/504 end the call) is not a regression for the committed 8 GB and H200 profiles: every committed profile has `dino: null` (`dev.yaml:2083`, `linux-h200.yaml`), the only committed `idempotent: true` is the external embedding example (`max_endpoint_attempts: 1`). The cap *is* a source constant on a retry count (`next_attempt`, `ambiguous > 1`, S0, not S3) and conflicts with decision 315 in letter: a DINO profile with `max_endpoint_attempts: 4` and `idempotent: true` makes two attempts after two 504s (F9).
2. **Job binding.** Only the generation job client carries jobs, and it accepts exactly one endpoint (`max_endpoints=1`, `generation_http_client.py:236-243`), so poll, download and cancel go to the accepting service by construction; the `Idempotency-Key` header is built once before the loop. The pool's `pin` API is not called by any production code (F5).
3. **Dispatch choice.** Lazy readings, per-endpoint probe clocks, one probe in flight, ttl release of an abandoned probe, waits capped at one poll and at the deadline, `ready_public` through keyed service-info, identity before any send: all hold in the code and in `test_client_dispatch` (36) and `test_sdk_dispatch` (30). Findings F4, F7, F10 below.
4. **Evidence binding (class 27).** Single-endpoint sections refuse two entries (`check_dispatch_block(max_endpoints=1)`: job client; managed vision/segmentation) and the editor routes and the Images Generations client refuse `endpoints` and `dispatch` by name. Multi-endpoint VLM, SAM 3, DINO and embedding keep planner/embedding evidence on `endpoints[0]` (F10). **The stale-scope list is incomplete** (F3).
5. **Merge.** Clean (see Evidence). `test_auto_reference_off_golden` and `test_evidence_hash_scopes` pass on the merged bytes.
6. **Configuration audit.** All seven `dispatch` keys are required with no default, no `le=`, no single-value `Literal` (`ReadingsMode` and `DispatchPolicy` have two values); override and refusal tests exist per key (`test_endpoint_settings`, 132 tests pass); `max_attempts` is refused by name in the DINO and job-client settings. `base_url` is accepted as an input alias (refused beside `endpoints`), as the report states.
7. **Docs.** F1. The ignored-local-profile list in the report (3 files) was not independently re-verified; `.local.yaml` files are ignored and I did not open them.

## Findings

### F1 (P3, docs contradict code) `contracts/README.md:49`, `configs/dev.yaml:2072-2076`, `configs/linux-h200.yaml:1589-1593`
- Contract text: "an idempotent `pure_compute` call moves once, to another endpoint, so a one-entry list never re-sends a lost reply". The merged `_allowed` (`client_dispatch.py:294-299`) and its tests do the opposite: a lone endpoint takes the one re-send. The merge round restored the code but not this sentence (CLAUDE.md section 13, lean delivery: no document may contradict the code).
- The DINO comment in both profiles tells the operator to set `base_url` and `max_attempts`; the loader now wants `endpoints` plus `dispatch` and refuses `max_attempts` by name.
- Fix: change the contract sentence to "moves once, to another endpoint, or back to a lone endpoint"; rewrite the two comments to `endpoints`/`dispatch`. Evidence: `reproduced` (text versus `test_a_lone_endpoint_takes_the_one_idempotent_re_send_itself`).

### F2 (P3, test gap on the re-send class; bug class 2) `sam3_client.py:376-438`, `_probe` `:440`
- The SAM 3 client's dispatch loop (about 250 changed lines: outcome classification, 429/503 refusal handling, probes, multi-endpoint choice) has no client-level test. `tests/unit/test_sam3_client.py` never sets `endpoints` or `dispatch`; the only SAM 3 dispatch coverage is `sam3_identity_of` in `test_endpoint_identity.py`. Mutant M-B (`_is_connect_failure` returns `True`, so a read timeout counts as "never sent" and a non-idempotent segmentation request would be re-sent) **survives** 259 tests over the dispatch, SAM 3, generation and DINO files and 120 over every other SAM 3 test.
- Observed vs expected: the production code is right (probe above); nothing would catch a regression.
- Fix: promote `.tmp/s3-review/sam_probe.py` to `tests/unit/test_sam3_client.py` (the six scenarios are 40 lines with a scripted transport), plus one probe test (`/ready` 401 -> unknown; mismatching service-info -> never sent to). Evidence: `reproduced` (mutant).

### F3 (P3, evidence binding, class 27) the requalify list in the S3 report
- The report names five top scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`). Two more implementation hashes list `config.py` (changed by S3) and are stale too: `gemini_smoke._implementation_sha256` (`gemini_smoke.py:850`) and `embedding_live_smoke._IMPLEMENTATION_FILES` (`embedding_live_smoke.py:47`, which also lists `knowledge_runtime.py`, changed by S3). Recorded Gemini editor smoke and `embedding-live-smoke-v3` evidence are therefore bound to old bytes. A runtime hash check refuses them (fail-closed), so no wrong pass; the PM's requalification plan would miss them.
- Fix: add both to the list. `reproduced` (grep `"config.py"` over `src`: six files; the report covers four plus the two shared scopes).

### F4 (P3, lifecycle; bug class concurrency/cancel) `dino_identity_client.py:234`, `generation_http_client.py:779`
- `step()` has already reserved the slot (`in_flight += 1`, `sent_since_reading += 1`) when the loop does `await self._sleep(pause)` for the backoff, before the `try`. A `CancelledError` in that sleep leaves `in_flight` incremented for the life of the pool (no `finish`). Effect today: the `-in_flight` tie-break of the least-loaded key and the `probes` filter (`in_flight == 0`) of `choose_endpoint` see a permanently busy endpoint; correctness of send/stop is unaffected.
- Fix: move the backoff sleep above `run.step()`'s reservation or wrap the sleep in the same `try/finally` that calls `run.finish`. `reasoned` (full path: `_reserve` at `client_dispatch.py:370`, no `finish` on cancel).

### F5 (P3, dead feature) `client_dispatch.py:208,282,256`
- `EndpointPool.run(..., pin=)` is called by no production code; only tests pin. In a polling pool a pinned run with one allowed slot goes through `_direct` (`:256`), which skips the identity probe, so a pinned endpoint with a mismatching identity would be sent to unverified. Unreachable today (the job client has one endpoint and `readings: none`); a trap for the first multi-endpoint job client.
- Fix: route a pinned run through `_multi` verification or delete the parameter until the evidence re-binding task. `reasoned`.

### F6 (P3, test quality) re-send guard only killed by the property
- Mutant M-C (`others or slots`) is killed only by the Hypothesis property; no example test names "two endpoints, the other excluded for identity, idempotent ambiguous: stop, no re-send to the ambiguous endpoint". Add the 8-line example. `reproduced` (mutant run: only `test_property_no_run_breaks_a_dispatch_invariant` fails).

### F7 (P3, property quality; decision 130) `tests/unit/test_client_dispatch.py:593,679`
- `@settings(deadline=None, max_examples=250)` fixes the size, so `--hypothesis-profile=explore` hunts nothing more than `ci` (explore ran in 0.76 s). With the real hunt (40 000 examples) the oracle `assert len(later) <= 1` fails on `idempotent pure_compute, 1 endpoint, attempts 3, outcomes [ambiguous, not_sent]`: the second send proved nothing (`not_sent`), so a third is correct. The code is right; the oracle should count only `ambiguous`/`completed` later sends (my corrected run passed 40 000 examples). A hunting reviewer would see a false failure.
- Fix: drop `max_examples` from the decorator (let the profile decide) and count only sends that may have reached the service. `reproduced`.
- Related: the Step 0 plan promised a brute-force least-loaded property and a per-client paid check; the property uses `policy="ordered"` only, so the largest-free-share choice is covered by one example (`:280`) and by S0's tests of `choose_endpoint`.

### F8 (P3, classification) `sdk_dispatch.py:57-62`
- `isinstance(error, (APITimeoutError, TimeoutError))` precedes the `APIConnectionError` cause check, so an `APITimeoutError` caused by `httpx.ConnectTimeout` is `ambiguous`, while SAM 3 and DINO (and the dead `ConnectTimeout` branch two lines below) treat it as `not_sent`. `reproduced` (`classify_probe.py`: `APITimeoutError <- ConnectTimeout -> ('ambiguous', None)`). Safe direction (no re-send), but a black-holed VLM replica makes the first call fail instead of moving to the other endpoint, and the two clients disagree. Fix: test the cause first.

### F9 (P3, decision 315, PM decision) `service_dispatch.py:85`
- `ambiguous > 1` -> `stop_unknown_outcome` is a source constant that caps a retry count the profile owns. For an idempotent call the "may have run too" rationale does not hold. Not S3's code; S3 only exposes it (DINO `max_endpoint_attempts: 4` effectively 2 for 502/504). If the PM wants the profile value to rule, it is a separate S0 change covering every idempotent client (candidate key `dispatch.max_ambiguous_resends`). Not blocking: no committed profile enables DINO.

### F10 (P3, evidence binding; reasoned) baseline and evidence name different endpoints
- Planner evidence (`requirement_runtime.py:793`) and embedding service-info evidence (`openai_embeddings.py:639`) name `endpoints[0]`, but the identity baseline is the *first identified* endpoint (`client_dispatch.py:492`, D3). If `endpoints[0]` is down at first contact and endpoint 1 is identified first, the baseline is endpoint 1's; endpoint 0 is then excluded for the pool's life when it returns with the identity its evidence names. The per-response checks (embedding identity header, VLM `expected_model`) fail closed, so no wrong result, but the pool serves from the endpoint the evidence does not describe. Also identity is read at first contact and after a failure only, not on every `/ready` refresh as design-note Q5 sketched; the report does not claim otherwise. Fix: anchor the baseline to `endpoints[0]` (wait for it) or record the baseline endpoint in the evidence.

### F11 (P3, hygiene) other
- `SyncSdkDispatcher._probe`/`Sam3` probe client creation (`sdk_dispatch.py:161-164`) is unlocked: two threads can each build an `httpx.Client` and one is never closed.
- Scope: the editor routes refuse `endpoints` and `dispatch` and keep `base_url` (D1, flagged by the author); 416(4) says they "accept exactly one endpoint". The effect is the same (one URL, no dispatch), but they get no `Retry-After` or retry-class handling; confirm D1 is what the PM approved.
- Step 0's "paid clients' existing tests extended" row and design-note section 10's S3 acceptance ("Gemini/Claude/third-party tests extended") were not done; the paid rule is tested at pool level only (`test_a_paid_call_is_never_re_sent_after_an_ambiguous_attempt`). Gemini and Claude are not pooled, so there is nothing to extend, but the note's acceptance wording is now untrue.
- `Sam3ExternalClientConfig` without `dispatch` builds a pool with literal 1.0/1/`ordered` values that are never consulted (one endpoint, one attempt, no readings); classified `test-only`/tool path, profile-driven callers always pass the block.

## Sibling forms probed

- Re-send: Gemini/Claude (no pool, not in diff); editor `POST /edit` and third-party Images Edit (no pool, unchanged, one attempt); VLM sync/async and embedding sync/async (same dispatcher, one classifier); SAM 3 (probe above); DINO and generation (code read, tests green, mutant M-A); cancel race (finally/`finish` ambiguous, F4); 502/504 versus 429/503 per client.
- Job binding: submit/poll/download/cancel share `_exchange` and one pool of one endpoint; restart re-reads settings.
- Dispatch: cooling, saturated, stale, unreadable, public body-less `/ready`, probe vanished (ttl release), probe credential failure (slot blocked for one ttl at worst).
- Config: alias/both/neither, empty list, duplicate canonical URL, managed vs external, `readings: none` with two entries, `transport_retries` with two entries, removed `max_attempts`.

## Coverage table

| Dimension | Result |
|---|---|
| Re-send safety (paid, job, non-idempotent, 502/504, reset, cancel) | clean in code; F2, F6, F8 on tests and classification |
| Job binding | clean (single endpoint by construction); F5 |
| Dispatch choice and waits | clean; F4, F7 |
| Evidence binding / class 27 | single-endpoint refusals clean; F3, F10 |
| Merge (8 conflicts, 18 auto-merged files, profiles) | clean |
| Configuration audit (315) | clean in S3; F9 outside S3 |
| Lifecycle / cleanup | F4, F11 |
| Security / secrets | clean: probes carry the section key, bodies capped at 64 KiB and depth-bounded, redirects off; `.secrets/` not touched |
| Tests | F2, F6, F7 |
| Docs | F1, F3, F11 |

## Cleanup

Scratch `.tmp/s3-review/` (probes, scratch mutant tree, basetemp) deleted with `Remove-Item -LiteralPath` after the reparse-point check; this file is the only artifact. No process left running.

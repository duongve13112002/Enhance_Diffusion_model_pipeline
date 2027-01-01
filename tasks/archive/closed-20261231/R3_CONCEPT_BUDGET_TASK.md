> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CONCEPT-BUDGET: concept-source call inside the planning budget; H200 warm-up path

## Brief header (decision 336)

- **Goal:** the concept-source call has one enforced, validated deadline that the profile validator sums with the merged stage; a cold model load that outlives a request keeps loading in the pool's own lifecycle, so the warm pool warms.
- **Done check:** see "Finish line" at the end of Step 0.
- **Scope:** `src/image_correction/{merged_concept_source,concept_model_pool,concept_pool_loaders,concept_retrieval_stack,concept_retrieval_service}.py`, the wiring that builds the source (`generation_pipeline_runtime.py`, `requirement_runtime.py`), new overlays under `configs/overlays/`, tests, `tasks/R3_CONCEPT_WIRING_TASK.md` (wording and P3-1 record), `docs/note/R3-concept-wiring.md`, `configs/README.md`. Not `merged_vlm_service.py`, the escalation hooks or `claude_*` (M4).
- **Run limit:** CPU and doubles only; no GPU, network, download, paid call or full suite.
- **Trivial:** no.

## Task brief

- **Task name:** R3-CONCEPT-BUDGET (R-258, R-261; decisions 315, 336, 386, 387, 388/399, 411, 130).
- **Responsible role:** implementer (Step 0 now; code after the PM's GO).
- **Assigned model:** Sonnet 5.5 (`claude-sonnet-5-5`).
- **Current status:** Step 0 written; no runtime edit made.
- **What was already done:** nothing changed in `src`, `tests` or `configs`. Read: the call sites, the stage arithmetic, the concept client, source, service, route and pool, the resource manager, both committed profiles and the three overlays.
- **What must not be repeated:** no GPU, network, download, paid call or full suite; no change to the merged-VLM escalation (M4); no re-opening of decisions 403, 406, 407 or 411.
- **Ignored evidence paths:** None. Every claim below is from tracked files at `7c67dca4`.

### Research required before code

1. Does cancelling a `ConceptModelPool` caller cancel the member load? (`resources.py`, `concept_model_pool.py`.) Answered below.
2. Does `AsyncResourceManager` support a second caller waiting for a load another task started? Answered below.
3. Which deadline bounds the lease and the load of a detached load? Answered below.
4. Python 3.12 `asyncio.timeout`, `asyncio.wait`, `asyncio.shield` semantics (a cancelled waiter does not cancel a task it only waits on). Check against the installed interpreter before the first code change.

### Configuration impact

| Value | Schema and profile source | Change |
|---|---|---|
| `merged_vlm.concepts.retrieval_seconds` | `MergedConceptClientSettings`; committed `concepts: null`; overlay `merged-concepts*.example.yaml` | No new key. Now enforced as the deadline of the whole source call, not only of the HTTP exchange. |
| `knowledge.concept_retrieval.retrieval_seconds` | `KnowledgeConceptRetrievalSettings`; overlay `concept-retrieval*.example.yaml` | No new key. Now also covers the wait for a service slot. |
| Owned model-load bound | member profiles' `load_timeout_seconds` (restorer, reranker: 300.0) and `gpu_sharing.lease_timeout_seconds` (60.0) | No new key (Q2). |
| `concept_model_pool.warm_on_start` | pool profile | Only if the PM answers Q1 yes. |
| H200 values 20.0 / 19.0 | today comments in the 8 GB overlays | Move into two tracked H200 overlay files (Q5), so a test validates them. |

## Step 0

### Facts read (code, not assumption)

| # | Fact | Where |
|---|---|---|
| 1 | The concept call is awaited before `MergedVlmService.run`, whose `asyncio.timeout(stage_seconds)` starts inside `run`. Generation and edit both do this. | `merged_vlm_generation.py:153`, `merged_vlm_edit.py:293`, `merged_vlm_service.py:608` |
| 2 | The validator already sums a separate sub-budget: `concepts.retrieval_seconds + stage_seconds(cleanup)` against `generation_pipeline.deadlines.planning_seconds`; `retrieval_seconds + edit_stage_seconds(cleanup)` against `correction.service.planning_timeout_seconds`. It returns early when `mode` is off, so **no committed profile ever reaches the sum**. | `config.py:10439-10459` |
| 3 | Only the HTTP client enforces `retrieval_seconds` (`asyncio.timeout` around connect, request and body). The source's own steps (the client factory reads the key and CA bundle; `rehydrate` validates the reply) run outside it. | `concept_retrieval_client.py:110`, `merged_concept_source.py:187-192` |
| 4 | If the planning deadline is exceeded, the generation job **fails** (`planning_timeout`, "nothing can be generated"), it is not capped. So an unbounded concept call would turn a degraded retrieval into a failed job. | `generation_pipeline.py:3031-3043` |
| 5 | The service's `retrieval_seconds` starts after the slot is won: the wait for `max_concurrent_requests` slots (and the queue of `max_queue_requests`) is outside it. | `concept_retrieval_service.py:299-306`, `:318` |
| 6 | Models load inside the request. `ConceptModelPool.use` calls `AsyncResourceManager.acquire`, which runs `_start` in the caller's task; a cancelled `_start` stops the resource and re-raises. So the service's timeout cancels the load. | `concept_model_pool.py:532-549`, `resources.py:714-785` |
| 7 | `acquire` already lets a second caller wait for a `STARTING` record (`await settled.wait()`), and `acquire_running` serves a resident member without waiting. | `resources.py:731-733`, `:747` |
| 8 | A load is bounded: `asyncio.wait_for(factory, load_timeout_seconds)` per member (300.0 in both member profiles) and the host lease wait is bounded by `lease_timeout_seconds` (60.0, `gpu_lease.py:507-513`). | `concept_pool_loaders.py:135-147`, `configs/services/concept-models.*.yaml` |
| 9 | Warm residency (idle grace 900.0, budgets, peer yield) lives in `release()` and `_idle_stop`; `aclose` waits for records in `STARTING`/`STOPPING` to settle, so it would wait out a load of up to 300 s. | `resources.py:839-875`, `:936-957` |
| 10 | The service's catalogue build is already an owned background task (`_kick`, bounded by `catalogue_build_seconds`, cancelled by `close`). It is the precedent for (b). | `concept_retrieval_service.py:358-362`, `:455-471` |
| 11 | The embedder is not a pool member (external `embed-serve`, decision 364(3)); its cold start is that service's lifecycle and out of scope. The pool has restorer and reranker loaders only. | `concept_pool_loaders.py:9-14` |
| 12 | `knowledge.api.request_timeout_seconds` is 60.0 in `linux-h200.yaml` and `dev.yaml`; the 8 GB overlay raises it to 180.0 so its 150.0 fits. | `config.py:5864`, `configs/overlays/concept-retrieval.example.yaml:18` |

### Unknowns and failure modes

1. **The F5 finding is half-resolved by design.** The sum exists (fact 2), but nothing proves it for a profile that turns the merge on, and nothing enforces it at the seam (fact 3). Failure if left: a slow factory or reply check eats planning time (fact 4).
2. **D2 cold load is a real defect, not wording** (fact 6): any cold load over the service cap aborts, so the H200 pool never warms and every job loses its concepts.
3. **A detached load can leak:** a task nobody awaits, a reservation never released, a lease held after shutdown, an unretrieved exception, or the 8 GB board holding a heavy model for a request that left (decision 383).
4. **Warm-up needs sequential requests:** restorer then reranker are first needed one after the other, so detaching alone warms the pool in two cold requests, not one.
5. **Head-of-line blocking:** requests whose client left after 20 s still hold or wait for service slots (fact 5).
6. **Hidden:** the blocking-import cost of a cold factory (lessons: about 100 s of cold import) could ignore asyncio timeouts if the factory does not yield; not changed here, listed for the GPU round.

### (a) Budget: a separate sub-budget, summed and enforced

**Decision (reversible): keep the concept call as its own sub-budget that the validator sums with the stage; enforce it at the source; do not move it inside the stage.**

Reasons: a shared bound needs `MergedVlmService.run` to take the already-spent share, an API change that collides with M4's escalation spend (M3a F5 said so); and under a shared bound a slow retrieval would squeeze the 25.0 s cleanup reserve out of the stage. The sum is the simpler contract: each part has its own cap, the validator adds them.

Changes:

- `KnowledgeConceptSource.__init__` takes `deadline_seconds` (the wiring passes `merged_vlm.concepts.retrieval_seconds`); `concepts()` runs its whole body, factory and reply check included, under `asyncio.timeout(deadline_seconds)`; a timeout returns no concepts with the existing closed code `knowledge_timeout`. A missing, non-finite or non-positive value is refused at construction. The merged steps and `merged_vlm_service.py` are untouched.
- The service's `retrieve` puts the slot wait inside `retrieval_seconds` (one `asyncio.timeout` around acquire and answer). A queued request whose caller has gone returns `retrieval_timeout` instead of running late. `_waiting`/`_running` counters stay exact on every exit.
- A test loads each tracked overlay on each committed profile and asserts the validator's verdict and the exact slack (below). This closes fact 2.

| Profile (tracked file) | Caller `retrieval_seconds` | Stage (local x timeout + escalation + cleanup) | Generation: sum vs `planning_seconds` | Edit: sum vs `planning_timeout_seconds` | Service `retrieval_seconds` vs `knowledge.api.request_timeout_seconds` |
|---|---|---|---|---|---|
| H200 `linux-h200.yaml` + new H200 overlay | 20.0 | 1 x 6.0 + 9.0 + 25.0 = 40.0 | 60.0 <= 120 (slack 60.0) | 60.0 <= 600 (slack 540.0); with `structured_then_vlm` 20.0 + 40.0 + 15.0 + 25.0 = 100.0 <= 600 | 19.0 < 60.0 |
| 8 GB `dev.yaml` + existing overlay | 150.0 | 1 x 60.0 + 30.0 + 25.0 = 115.0 | 265.0 <= 300 (slack 35.0) | 265.0 <= 720 (slack 455.0) | 150.0 < 180.0 (overlay raises the API deadline from 60.0) |
| 8 GB overlay on the H200 profile | 150.0 | 40.0 | 190.0 > 120: **refused** | 190.0 <= 600 | n/a (refusal is by design) |

The numbers are worst-case failure deadlines. The service is 1.0 s below the caller so its closed answer arrives first. No number changes in this task (unmeasured, section (d)).

### (b) Warm-up path

**Rule:** in a `warm_pool` profile (H200) a model load is owned by the pool, not by the request that triggered it. The request that cannot wait gets no concepts and the closed code `retrieval_timeout`; the load finishes; later requests use the warm member. In an `unload_when_idle` profile (8 GB) nothing changes: the load stays with its request and is cancelled with it (decision 383, one heavy model at a time; a detached load there would load a model for nobody and unload it at once).

Mechanism (`concept_model_pool.py` only, plus one port call):

- `_loads: dict[str, asyncio.Task]`, one task per member (single flight). `_lease` in warm mode: `acquire_running` first; else `_admit`; then start the owned task if none is running and wait for it with `asyncio.wait({task})` (a cancelled waiter does not cancel the task), then `manager.acquire(name)` (a resident member returns at once; if a peer evicted it meanwhile it is loaded again under this caller's own deadline).
- The owned task takes its own budget reservation and ends by `acquire` then `release` of a lease, so the existing `release` logic arms the 900 s idle stop, or unloads at once if a peer waits for the GPU. Its done-callback releases the reservation and retrieves the exception (no "never retrieved" log).
- `warm(names)` public, non-blocking: starts the owned tasks. The stack calls it at the top of `run` through an optional `ModelLender.prefetch(restorer=..., reranker=...)` (restorer only when `needs_restorer and restoration_eligible(text)`), so a cold start loads both members at the same time (unknown 4). `PoolModelLender.prefetch` is a no-op on a non-warm pool.
- **Bound:** the owned task cannot outlive lease wait (60.0) + member `load_timeout_seconds` (300.0) + teardown on failure (`teardown_seconds` 10.0). A hung loader double is cut by the loader's own `wait_for`.
- **Failure:** a failed load leaves the member `STOPPED` (the manager's cleanup), releases the reservation and the lease, and re-raises to current waiters, which answer `restorer_failed`/`reranker_failed`. No background retry; the next request starts one new load (single flight caps the rate at one load per member at a time).
- **Cancellation:** a waiter that times out or is cancelled leaves; the task runs on. Request cancellation never leaks a reservation or a lease (the task owns them).
- **Idle unload:** unchanged (`idle_grace_seconds` 900.0, `warm_pool` budgets, peer yield in `release`).
- **Shutdown:** `ConceptModelPool` gets a `_closed` flag (new `use`/`warm` refused with `ConceptModelPoolError`); `aclose` cancels the owned tasks and awaits them (their cancellation runs the manager's shielded stop and settles the record), then `manager.aclose()`. `ConceptRetrievalService.close` already calls it. No task survives `aclose`.
- **Concurrency:** one load per member in flight; the other member loads in parallel (existing two-phase admission); a resident member is never queued behind a load; waiters are bounded by their own deadlines (`asyncio.wait` is inside the request's `asyncio.timeout`, and `_admit` keeps `load_wait_seconds`).

**Startup warm-up (Q1): not recommended now.** After the owned load it only helps the first request after a deploy; the 900 s idle unload brings the cold request back after any quiet period, which startup warm-up does not prevent. It would also reverse the reviewed "zero startup model loading" behaviour of the knowledge service and take the shared H200 at boot. If the PM wants it: key `concept_model_pool.warm_on_start` (`StrictBool`, required in both pool profiles, false in the 8 GB profile and refused with `unload_when_idle`), and `ConceptRetrievalService.start()` calls `warm(...)` without awaiting it. It reuses the same primitive, so it can be added later without redesign.

### (c) D1, wording and the record

- **D1:** one new test in `tests/unit/test_concept_catalog.py`: three assets, one admitted by a policy expiring at `T+5h`, one by a source-evidence policy expiring at `T+1h`, one by a policy with no expiry; assert `rights_horizon == T+1h`, then replace the earliest by `T+7h` and assert `T+5h`. Mutant `min` to `max` in `concept_catalog.py:248` must fail it (run it).
- **D2 wording** (`tasks/R3_CONCEPT_WIRING_TASK.md` deadline table lines 459-466, `configs/overlays/*.example.yaml` comments, `configs/README.md`, `docs/note/R3-concept-wiring.md`): replace "the planning phase alone can never exceed the hard limit" with "the sum of the two caps (20.0 + 40.0 = 60.0 s) equals the 60 s hard limit with zero margin and exceeds the 40 s target; the limit is a measured gate, not a cap-enforced one". Replace the cold-load statement by the new rule: a cold load over the cap no longer aborts in a warm pool; that request gets no concepts and is capped, never a pass.
- **P3-1 record:** in `tasks/R3_CONCEPT_WIRING_TASK.md` semantic composition decision 2 (line 605), replace the closure explanation and the sentence "I did not establish why the concept side alone did not need it" with: the closure grew at `7e352767` (C2+C3), when `knowledge_server` began importing `concept_retrieval_service`, `concept_model_pool` and `concept_pool_loaders`, reached from `cli`; the concept head `8a879475` already had a closure of 271 modules against 258 declared (17 missing) and its own runs did not execute `test_evidence_hash_scopes`; the merge did not cause it. The merge commit message `0ef24054` is history and stays; the correction is recorded here and in the task file only. Documentation only.

### (d) GPU-round measurement plan: retrieval latency, cold and warm

Nothing is measured now (no GPU). The plan is for the GPU round; thresholds are PM decisions after the numbers exist, not set here.

| Item | Method |
|---|---|
| Hosts | 8 GB (reported, not gated) and H200 (gated against R-261 T8: full flow <= 40 s target, 60 s hard limit). Separate runs, never mixed. |
| Prompts | the pre-registered requirement-experiment set (R-261), at least one prompt per window class (plain, flagged, whole, restored), plus one restorer-eligible Vietnamese prompt with missing diacritics. Same prompts both hosts. |
| Cold sample | restart the knowledge service and the pool (fresh process), wait until the catalogue is `usable`, send one request with a long client cap so the load finishes inside it; then record the same prompt with the **production** cap to show the closed `retrieval_timeout` and the load finishing in the background (H200). 8 GB: every request is cold by design. |
| Warm sample | after the cold sample, N sequential requests (N >= 30 so a p95 exists), then K concurrent requests up to `max_concurrent_requests`, and one request after `idle_grace_seconds` + margin to record the idle-unload re-cold. |
| Evidence fields per request | `host`, `profile` file sha256, `pool` residency, `phase` (cold, warm, post-idle), `prompt_id`, caller wall seconds, service `seconds` (`RetrievalSummary.seconds`), status/failure code, `catalogue` revision, per-member `load_seconds` (from the loader double-timing in the harness), `embed_seconds` (embed-serve, reported apart), `rerank_seconds`, `restore_seconds`, queue wait, GPU memory before and after, member state from `pool.snapshot()`, `events` (evictions). |
| Derived | p50, p95, p99 and max per phase and host; retrieval share = `retrieval_p95 / 40 s` on H200; cold-load seconds per member; first-warm-request count (expected 1 with prefetch; 2 without). |
| Decision rule (PM) | the caller and service caps and the 40 s split are set from these p95 values by the PM; this task changes no number. |
| Preconditions | `gpu-live-run` skill, GPU lease preflight, teardown and the cleanup of every process the harness starts. |

### Per-profile values (decision 315)

No committed profile changes. New tracked example files only: `configs/overlays/merged-concepts.h200.example.yaml` (caller `retrieval_seconds` 20.0) and `configs/overlays/concept-retrieval.h200.example.yaml` (service 19.0, pool profile `concept-models.h200.example.yaml`), both marked unmeasured proposals. New source parameter `KnowledgeConceptSource(deadline_seconds=...)` has no default (a profile value). Override and refusal tests: the source refuses a missing, zero, negative, NaN, infinite or boolean deadline and a non-numeric one; a non-default deadline cuts a slow double at that value; the service cuts a queued request at `retrieval_seconds`; the validator refuses each overlay on each profile exactly as the table says.

### Input to result examples

| Input | Result |
|---|---|
| H200, warm pool, first request after restart, restorer and reranker cold (each loads in about 40 s, caps 20.0/19.0) | request 1: no concepts, `retrieval_timeout` after 19.0 s, job capped (never a pass); both loads continue in parallel; request 2 at 45 s: warm, concepts returned |
| H200, load fails (missing artifact) | waiters get `reranker_failed`, the member is `STOPPED`, no lease held; the next request starts one new load |
| H200, service closes during a load | the owned task is cancelled and awaited, the record settles `STOPPED`, the lease is released, `aclose` returns |
| H200, 900 s idle, then a request | member unloaded at 900 s; the request is cold again (same as the first row) |
| 8 GB, any request | load stays with the request; a timeout cancels it and releases the lease; nothing loads for a departed caller |
| Two queued requests, client gone after 20.0 s, service cap 19.0 | each returns `retrieval_timeout` at 19.0 s including its queue wait; no slot is held past the cap |
| Source `deadline_seconds` 0.2 and a client double that sleeps | `concepts()` returns no concepts with `knowledge_timeout` at about 0.2 s; the step proceeds to the merged call |
| 8 GB overlay on the H200 profile | refused at load (190.0 > 120) |

### Pre-mortem request (decision 130)

Ask a fresh other-family reviewer (Gemini first, per decision 377) to catalogue before code, for lifecycle, concurrency, deadline and fail-closed classes: a waiter cancelled between `asyncio.wait` and `manager.acquire`; a task cancelled while `_admit` holds `_admission`; shutdown during `_make_room`; a loader that ignores cancellation; the owned task outliving `ConceptRetrievalService.close`; reservation counting with two waiters and one owned task; a peer GPU request arriving mid-load; a failed load storm from many requests; exceptions swallowed in the done-callback; `prefetch` on a pool that is closing; the source deadline racing with a client that has already read the reply; cancellation versus `TimeoutError` confusion in `asyncio.timeout`. The fail-closed invariant to state in tests: **no code path turns a missing, late or failed retrieval into concepts, and no path leaves a model, task, reservation or lease alive after `aclose`.** Attempt-1 tracked tests cover the catalogue; Hypothesis is not needed (no grammar or parser), but a state-machine style test of the pool (random cancel/timeout/close interleavings against a gated loader double, invariants: no live task after `aclose`, reservations zero, states settled) is planned.

### Questions (at most 5, ranked)

1. **Startup warm-up for the H200 profile?** Proposed answer: no, for the reasons in (b). Impact if yes: one required pool key and a startup load.
2. **Detach the load only in `warm_pool` profiles; keep cancel-with-request on 8 GB?** Proposed: yes (decision 383). No new load-bound key: the bound is the member `load_timeout_seconds` plus the lease timeout. If you want a pool-level key (`concept_model_pool.owned_load_seconds`), it adds one required key to both pool profiles and two tests.
3. **Enforce the sub-budget in `KnowledgeConceptSource` (new `deadline_seconds`)** rather than add a property to `MergedVlmService`? Proposed: the source, so M4's file is not touched.
4. **Count the service's queue wait inside `knowledge.concept_retrieval.retrieval_seconds`?** It changes a reviewed behaviour of the service (today the cap starts after the slot is won). Proposed: yes; the caller's cap already includes the wait, so the service cannot answer in time otherwise.
5. **Track two H200 overlay files with the 20.0 / 19.0 proposals** so a test can prove the arithmetic on real files? Proposed: yes, marked unmeasured; no committed profile changes.

Decided without a question (reversible, listed for the record): no wire change, so the closed reason of a request that outlived its deadline stays `retrieval_timeout` (a new `models_loading` code would change the versioned `concept-retrieval-v1` vocabulary; cold versus slow is told apart by the GPU-round fields above).

### Plan and finish line

Steps (two task-file lines each, after GO):

1. D1 test, mutant `min` to `max` (fails), then wording and P3-1 record fixes.
2. `KnowledgeConceptSource.deadline_seconds` plus wiring plus tests.
3. Service: queue wait inside the cap plus tests.
4. Pool: owned loads, `warm`, closed flag, `aclose`, plus tests with a gated loader double; stack `prefetch`; lender port.
5. H200 overlays, overlay-on-profile arithmetic test, docs (`configs/README.md`, note, implementation notes).
6. Checks, 3 to 8 mutants, `## Report` with the Configuration audit and the four labels.

**Finish line (all checkable without the user):**

- The new D1 test fails on the `max` mutant and passes on `min`.
- Tests prove, with doubles and CPU only: the source cuts at `deadline_seconds`; the service cuts a queued request at `retrieval_seconds`; on a warm pool a request that times out during a cold load leaves the member loading, a later request is served warm and the load count is one; on a non-warm pool a timeout cancels the load; a failed load leaves no lease; `aclose` leaves no task, reservation or lease; the validator's verdict and slack on each overlay and profile match the table.
- `ruff check`, `ruff format --check`, `flake8` and `mypy` clean once on win32 and once on linux; `test_slot` runs of the changed and new tests green (not the full suite); `test_evidence_hash_scopes` green if a scoped module changed (no new import module expected).
- No file outside Scope changed; `merged_vlm_service.py` and `claude_*` untouched; the scratch directory removed; nothing left running.

## Research evidence (filled before the first code change)

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Cancelled caller cancels the load | `resources.py:762-785`, `concept_model_pool.py:532-549` | raw | `_start` runs in the caller's task; cancellation stops the resource and re-raises | source-verified |
| A second caller can wait for a load | `resources.py:714-745` | raw | `acquire` waits on `settled` for a `STARTING` record | source-verified |
| Load and lease are bounded | `concept_pool_loaders.py:135-147`, `gpu_lease.py:507-513` | raw | `wait_for(load_timeout_seconds)`, lease wait limited by `policy.timeout_seconds` | source-verified |
| `asyncio.wait`/`shield`/`timeout` semantics | Python 3.12 docs and the installed interpreter | to do | to be confirmed with a probe before code | assumption until probed |

## PM GO (2026-10-17) and progress log

PM accepted Q1-Q5 as proposed (PM decisions pending user review). Q1 adds: plan (d) reports the cold first request and warm requests separately, the GPU-round protocol sends one labelled warm-up request before the measured set, and the capped cold request after each 900 s idle unload is a known cost of decision 388. Gemini pre-mortem catalogue: `.tmp/agy-work/concept-budget-pm/REVIEW.md` (mapped below once the tests exist).

**Fail-closed invariant (first):** no code path turns a missing, late or failed retrieval into concepts, and no path leaves a model, task, reservation or lease alive after `aclose`.

**asyncio probe (project interpreter 3.12.10, `.tmp/r3-concept-budget/probe_asyncio.py`):** `asyncio.wait({task})` cancelled or wrapped in `asyncio.timeout` leaves the task running (done, not cancelled); awaiting the task directly under `asyncio.timeout` cancels it; a failed task nobody reads logs "Task exception was never retrieved", a done-callback that calls `exception()` prevents it; an outer cancel of a task inside `asyncio.timeout` propagates `CancelledError` (not `TimeoutError`).

**Progress:**

1. D1 test added (`test_concept_catalog.py`); mutant `min`->`max` killed.
2. `KnowledgeConceptSource(deadline_seconds=...)` (required, validated), whole call under `asyncio.timeout_at`, late reply dropped; wired in `requirement_runtime.py`; tests in `test_merged_concept_source.py` (63 pass).
3. Service: slot wait inside `retrieval_seconds` (`concept_retrieval_service.py`); two tests added (38 pass).
4. Pool: `_OwnedLoad`, `warm`, `_closed`, `aclose` cancels loads; the load's lease passes to the first waiter (so a contended warm pool still serves the request that triggered the load); stack `_prefetch`; `PoolModelLender.prefetch`. Old tests `test_a_load_that_does_not_complete_releases_its_reservation[cancelled|failed]` rewritten for the new rule; new file `tests/unit/test_concept_pool_owned_load.py` (15 pass). Existing pool tests 103 pass.
5. Stack/lender prefetch tests, service-level cold-pool test, two H200 overlays + committed-sum tests (`test_concept_wiring_config.py`), assembly test of the source deadline, D2 wording and P3-1 record (`R3_CONCEPT_WIRING_TASK.md`), docs (`docs/note/R3-concept-wiring.md`, `docs/note/README.md`, `configs/README.md`, overlay comments, `implementation-notes.md`) all done.
6. Checks, mutants, pre-mortem mapping and report: below.

## Pre-mortem mapping (Gemini catalogue, `.tmp/agy-work/concept-budget-pm/REVIEW.md`)

Gemini agreed with Q1-Q5; no disagreement to record. Adopted from it: the `_loads` dict, `asyncio.wait` for waiters, `teardown_seconds`-bounded `aclose`. File names: `own` = `test_concept_pool_owned_load.py`, `pool` = `test_concept_model_pool.py`, `svc` = `test_concept_retrieval_service.py`, `src` = `test_merged_concept_source.py`, `wire` = `test_concept_wiring_config.py`.

| ID | Status | Where |
|---|---|---|
| A1 single flight | covered | `own::test_a1_ten_simultaneous_callers_share_one_load`; mutant `pool-no-single-flight` killed |
| A2 waiter leaves, load continues | covered | `own::test_a2_...`; `svc::test_a_cold_warm_pool_fails_the_first_request_closed_and_serves_the_next` |
| A3, A4, A10 cancel anywhere in `_lease` / `_admit`, reservation count | covered | `own::test_a3_a10_any_interleaving...` (Hypothesis; asserts reservations 0, no live task, states settled); `_admit` uses `async with`, so cancellation frees `_admission` |
| A5 close during load | covered | `own::test_a5_...`; mutant `pool-close-keeps-loads` killed (hangs the stubborn-load tests, so by timeout) |
| A6 close during `_make_room` | covered | `own::test_a6_...` |
| A7 loader ignores cancellation | covered | `own::test_a7_...`: `aclose` raises `ConceptModelPoolError` after `teardown_seconds`, lease kept, `_closed` reopened so a retry works |
| A8 failure storm | covered | `own::test_a8_...`: one load, one error per waiter, no new storm |
| A9 idle unload racing a lease | not newly tested | manager behaviour unchanged here; existing `test_warm_resources*.py` idle tests; the pool takes the lease before the idle policy runs (hand-over) |
| A11 peer GPU contention mid-load | covered | `own::test_the_first_waiter_is_served_even_while_a_peer_waits_for_the_gpu`, `own::test_a_prefetch_that_nobody_waits_for_unloads_at_once_when_a_peer_waits` |
| A12 prefetch on a closed pool | covered | `own::test_a5_...` (closed pool refuses `use`/`warm`) |
| A13 service close | covered | `svc::test_close_*`, cold-pool test (pool `aclose` runs in `close`) |
| A14 unretrieved exception | covered | `own::test_a14_...`; every test in `own` runs with a loop exception handler that fails on any logged error, and asserts no leftover task |
| A15 lease on load failure | covered | `own::test_a8_...`, `pool::test_a_load_that_does_not_complete_releases_its_reservation[failed]`, `[cancelled]`; `_load` finally releases an unclaimed lease |
| B1 timeout vs cancel | covered | `src::test_cancelling_the_caller_is_a_cancellation_not_a_deadline`, `svc::test_cancelling_a_queued_retrieval_frees_its_place_and_leaks_nothing` |
| B2 no raw shield | covered by design | tasks in `_loads`, waiters use `asyncio.wait`; probe in the progress log |
| B3 one failed prefetch | covered | `own::test_b3_...` (no TaskGroup; independent tasks) |
| B4 Proactor, F1, F2 | partly | tests ran on the Windows Proactor loop here; Linux pytest is `not_run` (CI); no path or signal code added |
| C1 queue wait in the cap | covered | `svc::test_the_wait_for_a_slot_counts_inside_the_retrieval_deadline`; mutant `svc-wait-outside-deadline` killed |
| C2 clock | covered | `loop.time()` / `asyncio.timeout_at`; no wall clock |
| C3 ladder 19 < 20 < 60 | covered | `wire::test_the_h200_knowledge_overlay_sits_one_second_below_the_caller_and_loads_the_warm_pool` |
| C4 60 s sum | covered | `wire::test_the_h200_sum_equals_the_hard_limit_and_exceeds_the_target_by_design`, `wire::test_the_committed_sum_of_retrieval_and_stage_fits_both_planning_deadlines` (parametrized) |
| C5 deadline vs reply | covered | `src::test_a_slow_reply_check_after_the_exchange_is_late_not_concepts`, `test_a_slow_client_factory_is_inside_the_deadline`; mutant `src-late-check` killed |
| D1-D3 never concepts / no fallback / identity | pre-existing tests unchanged; the new late and timeout paths return `_none(...)` (`src` tests assert empty concepts) |
| E1-E3 required key, override, overlay refusal | covered | `src::test_the_source_refuses_...`, Hypothesis refusals, `test_a_non_default_deadline_cuts_...`; `wire::test_the_8gb_caller_overlay_is_refused_on_the_h200_profile`, `test_the_h200_caller_overlay_fits_to_the_second_and_one_more_is_refused` |

## Report

**Result.** All six steps done; the PM commits. Fail-closed invariant held by the tests above.

**Behaviour.** (1) `KnowledgeConceptSource(deadline_seconds=...)`, required, bounds the whole call (client, rehydration, checks); a reply that finishes after the deadline is dropped with closed code `knowledge_timeout`. (2) The concept service counts slot wait inside `retrieval_seconds`. (3) In a `warm_pool` profile the pool owns each cold load (single flight); a request that times out leaves the load running and the next request is served warm; the lease passes to the first waiter; `aclose` cancels loads and raises if one will not stop. The 8 GB on-demand pool keeps the load with its request (decision 383). (4) The stack prefetches the restorer (only if `needs_restorer and restoration_eligible`) and the reranker once the mention plan is accepted. (5) The validator sums `merged_vlm.concepts.retrieval_seconds` with the stage budget; two new H200 example overlays (20.0 / 19.0, unmeasured proposals). H200: 20.0 + 40.0 = 60.0 s, equal to the hard limit with zero margin and above the 40 s target; this is a measured gate, not cap-enforced. 8 GB: 150.0 + 115 = 265 of 300 and of 720; the 8 GB overlay on H200 is refused (190 > 120). D1 test, D2 wording, P3-1 record done (`R3_CONCEPT_WIRING_TASK.md`).

**Commands and results (project `.venv`, `test_slot`, `-n` <= 2).**

| Check | Result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| `ruff format --check src tests scripts` | `1202 files already formatted` |
| `flake8` on changed files | clean (2 E501 fixed earlier) |
| `mypy --platform win32` | `Success: no issues found in 365 source files` |
| `mypy --platform linux` | `Success: no issues found in 365 source files` |
| combined run of all changed and new tests + `test_evidence_hash_scopes` | 627 passed, 2 warnings (132 s) |
| `test_merged_concept_source.py` alone | 63 passed |

**Mutants (changed lines only, focused tests, scratch copies):**

| Mutant | Verdict |
|---|---|
| D1 `min` -> `max` in `rights_horizon` | killed (new D1 test) |
| `src-late-check` (drop the post-deadline check) | killed (1 failed, 57 passed) |
| `src-deadline-unbounded` (`deadline + 1000`) | killed (1 failed, 59 passed) |
| `svc-slot-leak` (no slot release) | killed (2 failed) |
| `svc-wait-outside-deadline` (cap + 3 s) | killed (1 failed, 35 passed); the first try (+1000 s) hung the tests, not counted |
| `pool-no-handover` | killed (1 failed, 3 passed) |
| `pool-no-single-flight` | first try (only the early fast path removed) SURVIVED: equivalent, the post-admission check still gives single flight; second try (both checks removed) killed (1 failed, 6 passed) |
| `pool-reservation-leak` | killed (1 failed, 26 passed) |
| `pool-close-keeps-loads` | killed by hang: tests did not finish within 150 s (stubborn-load tests wait on the uncancelled load); no assertion verdict |
| `stack-no-reranker-prefetch` | killed (1 failed, 15 passed) |

**Measurement plan (d), with the PM's Q1 additions.** Cold first request and warm requests reported separately; one labelled warm-up request before the measured set; after each 900 s idle unload the capped cold request is a known cost of decision 388. Table in Step 0 (d) stands; no number is set here.

**Input to result (checked by tests):** see the Step 0 examples; the cold-pool row (request 1 `retrieval_timeout`, request 2 warm, load count 1) is `svc::test_a_cold_warm_pool_fails_the_first_request_closed_and_serves_the_next`; the 0.2/0.25 s source cut is `src::test_a_non_default_deadline_cuts_a_slow_exchange_at_that_value`; the 8 GB overlay refusal is `wire::test_the_8gb_caller_overlay_is_refused_on_the_h200_profile`.

### Configuration audit

| Item | Class | Validated config | Example / profile | Non-default override test | Refusal test |
|---|---|---|---|---|---|
| `KnowledgeConceptSource(deadline_seconds)` | configurable | required keyword, bool / non-number TypeError, non-finite or <= 0 ValueError; no default | wired from `merged_vlm.concepts.retrieval_seconds` (`requirement_runtime.py`); `merged-concepts.example.yaml` 150.0, `merged-concepts.h200.example.yaml` 20.0 | `src::test_a_non_default_deadline_cuts_...`; `merged_vlm_assembly` equality test | `src::test_the_source_refuses_a_missing_or_invalid_deadline`, Hypothesis refusals |
| Caller sub-budget summed with stage budget | configurable | `validate_merged_vlm` (existing code, now on real files) | both merged-concepts overlays | `wire` exact-fit 80.0 / 80.5 test | `wire` 8 GB overlay on H200, 80.5 refusal |
| `knowledge.concept_retrieval.retrieval_seconds` (now includes queue wait) | configurable | existing key | `concept-retrieval.example.yaml` (8 GB), `concept-retrieval.h200.example.yaml` 19.0 | `svc` queue-wait test | existing service settings refusal tests |
| Owned-load bound | configurable, no new key | member `load_timeout_seconds` 300.0 + `gpu_sharing.lease_timeout_seconds` 60.0 + `teardown_seconds` 10.0 (existing keys) | `concept-models.h200.example.yaml` | `own::test_a7_...` (small `teardown_seconds`) | existing pool settings refusals |
| Warm vs on-demand load ownership | configurable | existing `warm_pool` profile choice, not a new key | H200 pool profile warm, 8 GB not | `own` warm tests | `own::test_an_on_demand_pool_keeps_...`, `test_the_committed_8gb_profile_is_not_a_warm_pool` |
| Prefetch | configurable | follows the same pool and `needs_restorer` settings; none for refused prompts | n/a | `test_concept_retrieval_stack.py` prefetch tests | loaderless / unknown member refused (`own`) |
| `DEADLINE_EXCEEDED = "knowledge_timeout"` | protocol-bound | existing closed code vocabulary (equals the client's timeout code) | n/a | `src::test_the_deadline_code_is_the_clients_own_timeout_code` | n/a |
| `PoolEvent.kind` `"load_failed"` | protocol-bound | internal event vocabulary | n/a | `own::test_a8_...` | n/a |
| Test-only literals (deadlines 5.0, 0.25, gated doubles) | test-only | n/a | n/a | n/a | n/a |

No literal classified `defect`. No committed profile value changed.

**Open issues.** The 60 s sum has zero margin and the 40 s target is exceeded by design until the GPU round measures retrieval p95 (PM decision). Closed reason of a request outliving its deadline stays `retrieval_timeout` (no `models_loading` code). `pool-close-keeps-loads` is killed by hang rather than by an assertion. Gemini's A9 idle race has no new test.

**`not_run`:** full suite (worktree rule); Linux pytest (CI Ubuntu); Hypothesis `explore` profile; any GPU or H200 measurement, live model load, network or paid call (no hardware or authorization).

**Files changed:** the 25 entries of `git status` (src: `concept_model_pool`, `concept_pool_loaders`, `concept_retrieval_service`, `concept_retrieval_stack`, `merged_concept_source`, `requirement_runtime`; tests: 9 changed + `test_concept_pool_owned_load.py` new; configs: 2 changed overlays, 2 new H200 overlays, `configs/README.md`; docs: `R3_CONCEPT_WIRING_TASK.md`, `R3-concept-wiring.md`, `docs/note/README.md`, `implementation-notes.md`, this file). `merged_vlm_service.py` and `claude_*` untouched. Git: nothing staged or committed (PM commits).

## Handoff

- **Current status:** implementation, docs and checks done; waiting for PM review and commit.
- **What was already done:** steps 1-6, pre-mortem mapping, mutants, checks above.
- **What the next agent must do:** review the delta; run the Ubuntu CI on push; in the GPU round measure retrieval cold and warm (plan (d)) so the PM can set the caps.
- **What must not be repeated:** the Step 0 fact reading; the separate summed sub-budget decision; the mutant runs on unchanged code; the `+1000` and early-fast-path-only mutant forms (hang / equivalent).

## Review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), single pass (decision 112), diff `7c67dca4..a77170dc`, read-only on the worktree; probes and mutants ran on a scratch copy under `.tmp/r3-review-sonnet/`, removed afterwards. Python 3.12.10 on the Windows Proactor loop; Linux `not_run`. No GPU, network or paid call.

**Verdict: READY.** No P0-P2 defect. Six P3 findings, none blocking. Gemini reviews separately.

### Findings (most severe first)

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P3 | `tests/unit/test_concept_pool_owned_load.py:74-92` (`run_checked`), tests A5, A6, A7 | A regression in the close path hangs the test instead of failing it. Probe: mutant `m1` drops `self._closed or` in `_owned_load` (`concept_model_pool.py`, post-admission check); `test_a6_...` then never ends (killed at the 40 s timeout, whole file 150 s) while the unmutated file passes 15 tests in 14.4 s. The same shape as the reported `pool-close-keeps-loads` (killed by hang only). Impact: a lifecycle regression stalls the CI job to its global limit with no assertion text. Minimal fix: make `run_checked` run `await asyncio.wait_for(scenario(), 30.0)` (one line), and wrap the `pool.aclose()` calls of A5/A6/A7 the same way; then both mutants fail with `TimeoutError`. | reproduced |
| 2 | P3 | `concept_model_pool.py:802-825` (`aclose`, stuck branch) | When a loader ignores cancellation, `aclose` raises before `manager.aclose()`, so a different member that is already resident stays loaded and leased, and `_closed` stays True. Probe (reranker resident and idle, restorer loader stuck, `teardown_seconds=0.1`): after the raise the snapshot is `{'restorer': ('starting', 0), 'reranker': ('running', 0)}` and `pool._closed` is True; a second `aclose()` after the loader ends stops both and balances the leases. Observed vs expected: the report (A7 row) says `_closed` reopened so a retry works; the code reopens it only when `manager.aclose()` fails, and a retry works without reopening. Impact: after a failed shutdown the process keeps the resident member's VRAM until the caller retries; it fails loudly, never silently. Minimal fix: correct the report wording, and optionally stop idle resident members (`manager.stop_idle`) before raising. | reproduced |
| 3 | P3 | `concept_model_pool.py` `_load_done` (`self._events.append(PoolEvent("load_failed", ...))`) and `_events` | `events` has no bound. Every failed load appends one entry, and a persistent failure (missing artifact) retried by each request grows it for the life of the process. Probe: 5 failing requests gave 5 loads and 5 events. Eviction events already behaved this way, but a failure storm now feeds it. Minimal fix: keep a bounded deque with a classified retention constant. | reproduced |
| 4 | P3 | `concept_model_pool.py:572-596` (`_lease`) | A caller that joins a load whose task is in its final release step, when that release unloads the member at once (a peer waits for the GPU, or the budget does not let it stay), gets `ConceptModelPoolError("was unloaded before it was used")`, so its request answers `restorer_failed` / `reranker_failed` instead of reloading. Deliberate (the comment says it does not take the GPU from the peer) and closed, but the window is a transient failure under contention; I could not hit it with the doubles (waiters woken in one loop pass take their lease before the first holder's release task runs). No fix needed; record it in the GPU round if contended failures show up. | reasoned (path: `_load` finally releases, `release()` sets STOPPING under contention, a new `_owned_load` call returns the not-yet-done task, `acquire_running` returns None) |
| 5 | P3 | `implementation-notes.md:3566` and `tasks/R3_CONCEPT_WIRING_TASK.md:85` | The older R3-CONCEPT-WIRING entry still says "A deadline shorter than a cold model load aborts the load, so the pool would never warm" with no superseded mark, and the old deadline row still gives H200 30.0 while the overlays and the new text use 20.0 / 19.0. The new entry at the end of the file and the line-463 mark correct it, but a reader of the old entry gets the wrong rule. Minimal fix: add "(superseded by R3-CONCEPT-BUDGET)" to the old sentence. | reproduced (grep) |
| 6 | P3 | `configs/linux-h200.yaml` (planning deadlines), `config.py:10439-10459` | Nothing enforces the R-261 60 s hard limit or the 40 s target. The validator proves `20.0 + 40.0 <= 120` and `<= 600`, so a planning phase may legally take 120 s without a `planning_timeout`. The task, the overlays, the config README and `wire::test_the_h200_sum_equals_the_hard_limit...` all say so honestly (a measured gate). Recorded so the PM does not read the 60.0 sum as a cap on the full flow. Not a defect of this change. | reasoned |

### The questions in the brief

- **A9 (idle unload racing an in-flight load or a lease): not a defect.** `_idle_stop` re-checks state, leases and generation under `_lock`; `acquire_running` and `acquire` cancel the idle task and take the lease under the same lock; an idle task never runs against a `STARTING` record. Probe: idle grace 0.03 s, one request at each of nine offsets (0 to 0.04 s) around expiry, 0 errors, 5 loads, final states stopped and leases balanced. A test is optional.
- **Zero margin, H200 20.0 + 40.0 = 60.0 s.** Measured, not enforced (finding 6). The caps do bound the planning phase's worst case at 60.0 s: the source cuts at 20.0 (the client's own 20.0 is the same instant; both give `knowledge_timeout`), the merged stage cuts at 40.0.
- **Single-flight, racing first load, cancelled waiter.** Correct. Waiters use `asyncio.wait` on the task and the `loaded` future, so a timeout or cancel never cancels the load; `waiters` is counted atomically with the `_owned_load` return (no await between); the load re-evaluates `waiters` after each wake, so a waiter that arrives while another leaves is not orphaned; a task cancelled before its first step still runs `_load_done`, which frees the reservation.
- **Reservation counts.** One reservation per owned task, freed once in `_load_done` (unconditional `_unreserve` is right when a finished task is replaced before its callback runs: the counts are per request, not per name). The duplicate branch in `_owned_load` frees its own.
- **Load failure.** One error per waiter with `__cause__`, member `STOPPED`, no lease, no background retry; the next request starts one load.
- **`aclose` during a load.** Cancels and awaits the tasks inside `teardown_seconds`, then the manager; a `use` blocked in `_admit` is refused afterwards by the `_closed` re-check (mutant `m1` shows the test notices it, by hang: finding 1). A stuck loader: finding 2.
- **8 GB pool.** `_lease` returns `manager.acquire` in the caller's task and `warm` returns early, so the load still dies with its request. One behaviour change to note: after `aclose` the pool refuses `use` for good (`_closed`), which the old pool did not; the only production caller closes the pool at shutdown.
- **Source deadline.** Covers factory, credential read, exchange and `rehydrate`; sync work cannot be interrupted, so the late check after the `async with` drops a reply that finished late (mutant `src-late-check` killed in the worker's run). `CancelledError` is not turned into a deadline (`_retrieve` re-raises it).
- **Service deadline.** The queue wait is inside the cap; `_waiting` and `_running` are restored by `finally` on timeout and cancel; the inner `except TimeoutError` in `_answer` is now only reachable by a stack-level timeout and still correct. Mutant `m4` (outer catch removed) killed.
- **Fail closed.** Every new timeout, load-failure and closed-pool path ends in `_none(...)`, a `failed(...)` code or a `StackFailureError`; `_prefetch` swallows only non-cancellation exceptions, and the `use` that follows raises them to its own caller. No route or model fallback was added.
- **Do the tests fail on the old code?** The new file needs `warm`, `_loads` and `_closed`, which do not exist on the old pool; the rewritten old test now asserts the reservation stays after a cancelled caller, which the old code could not satisfy. The service cold-pool test asserts a load count of one.
- **Pre-mortem mapping.** All items A1-A15, B1-B3, C1-C5, D1-D3, E1-E3 are mapped; A9 has no test and needs none.
- **Configuration audit.** `deadline_seconds` has no default, is validated (bool, non-number, non-finite, non-positive), is wired from `merged_vlm.concepts.retrieval_seconds` (the only construction site in `src`), and both overlays hold the values the tests assert (20.0 / 19.0 / 150.0). No literal hidden; `DEADLINE_EXCEEDED` and the event kind are protocol-bound.

### Coverage

| Dimension | Result |
|---|---|
| Lifecycle (owned task, close, leases, reservations) | clean except findings 2 and 4 |
| Concurrency (single flight, cancel interleavings, Hypothesis `explore` on A3/A10 and the source tests: 64 passed) | clean |
| Deadlines (source, service, nested timeouts, clock) | clean |
| Fail closed / no fallback | clean |
| Tests | finding 1 |
| Configuration (decision 315, overlays) | clean |
| Docs | finding 5 |
| Security / secrets | clean (no credential read added; the factory call is inside the deadline) |
| Platform | Windows Proactor only; Linux `not_run` (CI) |

### Checks run

| Check | Result |
|---|---|
| `test_concept_pool_owned_load.py` (scratch copy, unmutated) | 15 passed in 14.4 s |
| Hypothesis `explore`: A3/A10 and `test_merged_concept_source.py` | 64 passed |
| Probes in `test_probe_review.py` (scratch) | 3 passed; output cited in findings 2, 3 and A9 |
| `m1` drop `self._closed or` in `_owned_load` | killed by hang only (finding 1) |
| `m2` skip the unclaimed-lease release in `_load` | killed (`test_a2_...`, lease count 1 vs 0) |
| `m3` prefetch the restorer without `needs_restorer` | killed (`test_a_prompt_without_a_restorer_lever_never_prefetches_the_restorer`) |
| `m4` service outer `except TimeoutError` removed | killed (`test_the_deadline_stops_a_slow_stage_and_releases_the_pool`) |
| Not run | full suite, Linux pytest, ruff/mypy (the author ran them once), GPU, network |

Scratch removed; no process left running.

## P3 fix round: Step 0 (decision 336; no edit made yet)

Requirements R-261; decisions 112, 130, 315, 388. Scope: `concept_model_pool.py`, `tests/unit/test_concept_pool_owned_load.py`, docs (`implementation-notes.md`, `tasks/R3_CONCEPT_WIRING_TASK.md`, this file, `docs/note/R3-concept-wiring.md` if it states the 60 s rule). Not `merged_vlm_service.py`, not `claude_*`.

### Bug classes and sibling sweep (planned)

| Item | Class | Sibling forms to sweep |
|---|---|---|
| 1 hang-only tests | unbounded await in a lifecycle test: a regression hangs instead of asserting | every `await` of `aclose()`, `use`, `warm`, `wait()`, `Event.wait` in `test_concept_pool_owned_load.py` and the pool tests in `test_concept_model_pool.py`, `test_concept_retrieval_service.py` (close tests) |
| 2 stuck `aclose` | partial teardown on the failure branch | `_closed` handling, resident members, leases, second `aclose` |
| 3 unbounded `events` | unbounded growth of a process-lifetime list | `_events` (load_failed, evicted, eviction_failed); any other append-only list on the pool |
| 4 contended reload | transient fail-closed window | `_lease` `lease is None` branch only |
| 5 A9 | missing direct test | idle expiry vs `use` at offsets around the grace |
| 6 stale docs | superseded rule without a mark | grep "never warm", "30.0" across `implementation-notes.md`, `tasks/`, `docs/note/` |

### Facts read

- `ConceptModelPool.aclose` (`concept_model_pool.py:802-825`) sets `_closed`, cancels owned loads, waits `teardown_seconds`, **raises before `manager.aclose()`** when a task is stuck. The `_closed = False` reopen only follows a failed `manager.aclose()`. The docstring says "by name"; the message has no name (Sonnet 2, Gemini 3 confirmed).
- `AsyncResourceManager.aclose` (`resources.py:936-975`) loops `await settled.wait()` **until no record is `STARTING` or `STOPPING`, with no timeout**. A stuck loader keeps its member `STARTING`, so calling `manager.aclose()` as brief item 2 asks would hang forever. This is the main risk of item 2.
- `_events` is a plain list (`:442`) appended at `:656`, `:788`, `:794`; `events` returns a tuple copy (`:716`).
- `_lease` raises "was unloaded before it was used" at `:593-594` when the joined load's release step unloaded the member.

### Unknowns and failure modes

1. Item 2 cannot simply call `manager.aclose()`: see fact 2. It needs a design that releases the non-stuck members without waiting for the stuck one.
2. A bounded `wait_for` that is too small makes slow CI machines fail; 30 s is the brief's ceiling.
3. A ring buffer drops the oldest events; a test asserting an old event must expect that.
4. A retry in item 4 could take the GPU back from a peer that asked for it (decision 383, A11) and could not be reproduced with the doubles (Sonnet: reasoned only).

### Questions (ranked, each with a proposed answer)

1. **Item 2 design.** Proposed: on a stuck load, still stop every member that is not mid-transition (idle residents through the existing `stop_idle`; leased residents need a narrow new manager method that force-stops without waiting for `STARTING` records), drop their leases, leave only the stuck member `STARTING` with its lease, keep `_closed = True`, and raise one `ConceptModelPoolError` naming the stuck member(s). A second `aclose()` after the loader ends finishes the rest (idempotent). This adds one method to `resources.py` (outside the brief's file list) only if `stop_idle` cannot reach leased residents. OK?
2. **Item 3 bound.** Proposed: `collections.deque(maxlen=N)` with `N = 256`, classified `safety-bound` (memory bound of an in-process diagnostic log, not a deployment choice), documented in the `events` docstring. Alternative: a profile key. OK as a constant?
3. **Item 4.** Proposed: no reload; document as a fail-closed residual (a reload contradicts "do not take the GPU from the peer" and cannot be tested on the doubles; the request ends with its closed code and the next request starts one load). OK?
4. Item 1 timeouts: proposed 20 s per scenario and 10 s per `aclose()` (both <= 30 s).
5. Item 2 tests need a stuck loader plus a second resident member; the existing doubles suffice, no new fixture file.

### Plan and finish line

1. Item 1: bound every scenario and every `aclose`; run mutants `m1` and `pool-close-keeps-loads` on a scratch copy; both must fail by assertion within the bound.
2. Item 2: implement per Q1; tests: resident reranker + stuck restorer, `aclose` raises naming `restorer`, reranker `stopped`, leases balanced, `_closed` True, second `aclose` after the loader ends is idempotent and clean.
3. Item 3: deque + test (N+k failures keep the last N, in order).
4. Item 4: comment in `_lease` and a doc note (Q3).
5. Item 5: `test_a9_...` with idle grace and requests at offsets around expiry (the Sonnet probe), asserting zero errors and balanced leases.
6. Item 6: add "(superseded by R3-CONCEPT-BUDGET, see ...)" at `implementation-notes.md:3566` and `tasks/R3_CONCEPT_WIRING_TASK.md:85`; state plainly in the docs that the 60 s limit is a measured gate (item 7).
7. Checks once: `test_slot` focused tests (`-n` <= 2), ruff check and format, flake8, mypy win32 and linux, mutants on the fixed lines (each with a timeout).

Finish line: items 1-7 each show a fix or a documented residual; the mutants are killed by assertion; checks clean; `## P3 fix round report` written with the sweep, `not_run` and the configuration audit delta (expected: one `safety-bound` literal N; no profile key).

## P3 fix round report

PM GO received (Q1-Q4 as proposed). Requirements R-261; decisions 112, 130, 315, 383, 388. Nothing staged or committed (PM commits). `merged_vlm_service.py` and `claude_*` untouched.

### Items: fix, test, sweep

| # | Fix | Test | Sweep (sibling forms) |
|---|---|---|---|
| 1 hang-only tests | `run_checked` runs `asyncio.wait_for(scenario(), 20.0)`; every `pool.aclose()` goes through `close(pool)` = `wait_for(..., 10.0)`; the stubborn-loader tests release their hold in `finally`, so a failing assertion cannot hang `asyncio.run`'s teardown | whole `test_concept_pool_owned_load.py` | Class: unbounded await in a lifecycle test. Swept the other tests this branch added: `test_concept_retrieval_service.py` `run_with` now bounds the body (30 s) and `service.close()` (10 s), which covers its 3 new gated tests. Not touched (before this branch, not new): the older gated tests in `test_concept_model_pool.py`; `test_concept_retrieval_stack.py` prefetch tests use no gate or `aclose` await |
| 2 stuck `aclose` | `ConceptModelPool.aclose` on a stuck load calls the new `AsyncResourceManager.close_settled()`, then raises one error naming the stuck member(s); `_closed` stays True; a second `aclose` after the loader ended finishes the rest and is idempotent. `resources.py`: `aclose` and `close_settled` share `_close(wait_for_transitions=...)`; `aclose` keeps its behaviour (waits for transitions); `close_settled` skips records in `STARTING`/`STOPPING`, stops all others (also leased ones) and returns the names left. One method serves idle and leased members, so `stop_idle` is not needed. Docstring corrected. The earlier report claim "`_closed` is reopened" was wrong: it is reopened only when a member fails to close | `test_a_stuck_load_does_not_keep_another_resident_member_loaded[idle/leased-resident]` (reranker stopped, restorer `starting` with its host lease, error names `'restorer'` only, closed pool refuses `warm`, second and third `close` clean, leases balanced); `test_a7_...` asserts the name; `test_resources.py::test_close_settled_stops_the_rest_without_waiting_for_a_start_in_flight` | Class: partial teardown on a failure branch. Other early raises in `aclose`: none (only the stuck branch); manager errors in the stuck branch are chained into the same error; the manager's `aclose` callers are unchanged (66 + 379 focused tests pass) |
| PM add: lease holder | `use` raises `ConceptModelPoolError("... closed while it was in use")` when its member was stopped under the lease. The check runs before the release (releasing the last lease unloads an on-demand member, so a check after it would fail every normal on-demand use; mutant `use-guard-after-release` shows the existing test notices) | `test_a_request_under_a_lease_that_aclose_stops_fails_closed`, and the leased-resident case above | This is the one behaviour change in `use`; it fires only when `aclose` stopped the member under a lease. Callers of `close_settled`: only `aclose`'s stuck branch |
| 3 `events` | `deque(maxlen=_EVENT_LOG_LIMIT)`, `_EVENT_LOG_LIMIT = 256`, `safety-bound` (comment + docstring) | `test_a_failure_storm_keeps_only_the_newest_events` (261 failures keep the newest 256 in order) | All three append sites go through the one deque; no other append-only list on the pool (`_used`, `_reserved`, `_loads` are keyed by the 3 member names) |
| 4 contended reload | No reload; documented as a fail-closed residual with the decision-383 reason (comment in `_lease`, `docs/note/R3-concept-wiring.md` point 7). A reload would take the GPU back from the peer that asked for it, and no profile value bounds a retry | none (the window cannot be hit with the doubles; reasoned only) | Only the `lease is None` branch of `_lease` |
| 5 A9 | direct test | `test_a9_a_request_around_the_idle_expiry_is_served_and_leaks_nothing` (8 offsets 0 to 0.2 s around a 0.03 s grace: served, 1 or 2 loads, `close` count equals loads, leases balanced; offset 0 means 1 load, 0.2 means 2) | idle expiry only |
| 6 stale docs | "superseded by R3-CONCEPT-BUDGET" with link at `implementation-notes.md:3566` and `tasks/R3_CONCEPT_WIRING_TASK.md:85` and (sibling) `:536` | n/a | grep "never warm" and "30.0" over `docs/note`, `implementation-notes.md`, `tasks`, `configs/README.md`: no other live claim |
| 7 60 s limit | stated plainly: not enforced by any cap, a measured gate | n/a | `configs/README.md` already said so; added to `docs/note/R3-concept-wiring.md` point 7 and `implementation-notes.md` |

### Checks (run once, project `.venv`, `test_slot`, `-n` <= 2, Python 3.12, Windows)

| Check | Result |
|---|---|
| focused: `test_concept_pool_owned_load`, `test_concept_model_pool`, `test_resources`, `test_resource_admission`, `test_resource_envelope`, `test_concept_retrieval_service`, `test_concept_retrieval_stack`, `test_concept_pool_loaders` | `379 passed, 2 skipped` (the 2 skips: this OS refused a symlink, `WinError 1314`) |
| `test_warm_resources*.py` (the other `AsyncResourceManager` users) | `66 passed` |
| `ruff check` on the 5 changed py files | `All checks passed!` (one import-order fix applied) |
| `ruff format --check` on the 5 files | `5 already formatted` (after one `ruff format` rewrite) |
| `flake8` on the 5 files | no output (clean) |
| `mypy --platform win32` / `--platform linux` (config: `src/image_correction`) | `Success: no issues found in 365 source files` (both) |

### Mutants (scratch copy, focused tests, `-x`, 240 s timeout each)

| Mutant | Verdict |
|---|---|
| `m1` drop `self._closed or` in `_owned_load` | killed: `test_a6_...` fails within the bound (1 failed, 8 passed, 31 s; before: hang to the 150 s limit) |
| `pool-close-keeps-loads` (drop `task.cancel()` in `aclose`) | killed: `test_a5_...` (1 failed, 7 passed, 22 s) |
| `stuck-skips-close-settled` | killed: `...[idle-resident]` |
| `stuck-message-without-names` | killed: `test_a7_...` |
| `close-settled-waits` (`wait_for_transitions=True`) | killed: `test_a7_...` (bounded timeout) |
| `close-settled-stops-transitioning` (drop the `continue`) | killed: `test_close_settled_...` |
| `events-unbounded` (`deque()`) | killed: `test_a_failure_storm_...` |
| `use-guard-removed` | killed: `...[leased-resident]` |
| `use-guard-after-release` | killed: `test_on_demand_members_load_on_use_and_unload_on_return` |

Both original hang mutants (`m1`, `pool-close-keeps-loads`) now fail within the bound (31 s and 22 s for the file under `-x`) instead of hanging. The runner kept only the `FAILED` line, so the exception text was not captured; the bound is the only wait that can end those two scenarios, so it is `TimeoutError` by construction (reasoned, not read from output). No process was left running.

### Configuration audit delta

| Item | Class | Config | Example / profile | Override test | Refusal test |
|---|---|---|---|---|---|
| `_EVENT_LOG_LIMIT = 256` | `safety-bound` (memory bound of an in-process diagnostic log; no decision reads an old entry) | none | n/a | `test_a_failure_storm_...` | n/a |
| Test bounds 20 s / 10 s / 30 s | `test-only` | n/a | n/a | n/a | n/a |
| `close_settled` (new manager method) | no value | n/a | n/a | `test_close_settled_...` | n/a |

No profile key, default or committed value changed; no literal classified `defect`.

### Residuals and `not_run`

- **Residual (fail-closed, decision 383):** a joiner of a load that unloads under GPU contention gets `restorer_failed` / `reranker_failed` once; the next request starts one load. To check in the GPU round if contended failures appear.
- **Residual:** `aclose` with a stuck loader leaves that member `STARTING` with its host lease until the loader ends (by design: it is not released to a peer); the caller sees the named error and can call `aclose` again.
- **Informational:** the 60 s limit is a measured gate, not cap-enforced (item 7).
- `not_run`: full suite (worktree rule), Linux pytest (CI Ubuntu), Hypothesis `explore` profile, GPU/H200/network/paid calls (not authorized). The older gated tests in `test_concept_model_pool.py` were not bounded (outside this branch's new tests).
- Scratch `.tmp/p3fix`, `.tmp/tests`, `.tmp/hypothesis` removed; no process left running.

### Handoff

- **Current status:** items 1-7 done, checks and mutants done; waiting for PM review and commit.
- **What was already done:** all of the above; files changed: `src/image_correction/{concept_model_pool,resources}.py`, `tests/unit/{test_concept_pool_owned_load,test_resources,test_concept_retrieval_service}.py`, `docs/note/R3-concept-wiring.md`, `implementation-notes.md`, `tasks/R3_CONCEPT_WIRING_TASK.md`, this file.
- **What the next agent must do:** review the delta only (the `_close` refactor in `resources.py`, the stuck branch in `aclose`, the `use` guard); run the Ubuntu CI on push.
- **What must not be repeated:** the mutant runs above; the `use`-guard-after-release form (breaks on-demand pools).

## P3 fix round delta review (Sonnet)

Reviewer: Sonnet 5.5 (`claude-sonnet-5-5`), single pass (decision 112 step 4), delta `b7d74853..e2963f13`, read-only on the worktree; probes and mutants ran on a scratch copy under `.tmp/r3-delta-sonnet/`, removed afterwards. Python 3.12 on the Windows Proactor loop; Linux `not_run`. No GPU, network or paid call.

**Verdict: READY.** No P0-P2 defect and no regression in the changed lines. Two P3 notes, none blocking.

### Findings

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P3 | `concept_model_pool.py:817-848` (`aclose` docstring and stuck branch) | The docstring says a member that fails to close "reopens the pool". The stuck branch does not: if `close_settled()` raises, the error is chained into the `ConceptModelPoolError` and `_closed` stays True (only the `manager.aclose()` branch resets it). A retry `aclose()` still works, because `aclose` does not require an open pool, so the effect is only that the pool refuses `use` after a failed stuck close, which is the safer side. Minimal fix: reword the docstring to name the non-stuck path, or reopen consistently. | reasoned (path read: the stuck branch raises without `_closed = False`) |
| 2 | P3 | `concept_model_pool.py:559-568` (`use` guard) | The guard tests identity (`_backends.get(name) is not backend`). If `aclose` stops a leased member and the backend's own `aclose()` fails, `stopper` keeps `_backends[name]`, so the guard passes and the body's result is returned although `aclose` raised. The caller of `aclose` still gets the error and `_closed` reopens. Narrow (a failing backend close under a live lease during shutdown); no fix needed. | reasoned |

### The questions in the brief

- **Do existing callers of `AsyncResourceManager.aclose` change?** No. `aclose` is `_close(wait_for_transitions=True)`. With the flag True, `not busy or not wait_for_transitions` equals the old `not any(... in _TRANSITIONS)`, the new `continue` never fires (no record is in a transition at that point) and the extra return value is dropped. `src` has one other manager user, `ConceptModelPool` (grep `AsyncResourceManager`). Unmutated focused runs: `test_warm_resources.py`, `_transitions`, `_shared_gpu`, `test_concept_retrieval_service/stack`, `test_concept_pool_loaders`: 145 passed; `test_concept_pool_owned_load`, `test_resources`, `test_concept_model_pool`: 151 passed, 2 skipped (this OS refused a symlink, `WinError 1314`).
- **Can `close_settled` stop a member that is mid-transition?** No. Records in `STARTING` or `STOPPING` are skipped under `_lock`; the others are marked `STOPPING` in the same critical section. Probe: a member whose stop is in flight plus two concurrent `close_settled()` calls: both return `('a',)`, the stop runs once (`start, stop-begin, stop-end`), final `STOPPED`. A second caller sees `STOPPING` and skips, so a record is never stopped twice.
- **Can a lease be released twice or leaked?** The host GPU lease is dropped only by `_drop_gpu_lease`, which requires every record `STOPPED`. Probe with a warm `AsyncResourceManager` and a counting `SharedGpu`: one member running, one `STARTING`: after `close_settled()` the host lease count is 1 (kept); after the start finishes and a second `close_settled()` it is 0 with `released == [1]`; a third `close_settled()` and `aclose()` release nothing more. A failing stop raises `ResourceLifecycleError`, leaves `STOP_FAILED`, and the retry `close_settled()` stops it (2 attempts), as `aclose` does. At pool level the member lease (`_held`) is popped in `stopper` and released once; a holder's later `lease.release()` finds `leases == 0` and state `STOPPED` and returns, so no double release. A holder that releases while the stop is still `STOPPING` gets `ResourceLifecycleError("no active lease")` in `finally`; that is the behaviour `aclose` already had, not new, and it fails closed.
- **Use-after-close guard order.** Correct for both pools. On-demand: releasing the last lease runs `stop` and deletes the backend, so a check after the release would fail every normal use; the guard runs before it (the author's mutant `use-guard-after-release` is killed by `test_on_demand_members_load_on_use_and_unload_on_return`; not repeated). Warm: the release arms the idle timer and the backend stays, so the guard passes unless `aclose` stopped it. There is no await between `_lease` returning and `backend = self._backends[name]`, so the lookup cannot raise `KeyError`. A body that raises or is cancelled skips the guard and `finally` releases, so no lease is kept.
- **Bounded tests.** Real: `run_checked` wraps the scenario in `wait_for(..., 20.0)`, every `aclose` goes through `close()` = `wait_for(..., 10.0)`, and `run_with` in the service test uses 30 s and 10 s. The stubborn-loader tests release their hold in `finally`, so a timed-out scenario cannot hang `asyncio.run`'s teardown. The author's hang mutants `m1` and `pool-close-keeps-loads` now fail within the bound (author's run, not repeated).
- **`deque(maxlen=256)`.** Right classification (`safety-bound`: memory bound of an in-process diagnostic log; no code reads an old entry). All three appends (`load_failed`, `eviction_failed`, `evicted`) use the one deque; `events` copies it to a tuple and nothing slices or indexes `_events`. No profile key is needed.
- **Docs.** The stale "never warm" sentence at `implementation-notes.md:3566`, and the 30.0 rows at `tasks/R3_CONCEPT_WIRING_TASK.md:85` and `:536`, now carry a "superseded by R3-CONCEPT-BUDGET" mark with a link (grep).

### Checks and mutants (scratch copy, `test_slot`, `-n 2`, `-x`, 240 s timeout each)

| Mutant on `resources.py` | Focused tests | Verdict |
|---|---|---|
| `ret`: `close_settled` returns `()` instead of the busy names | `test_resources`, `test_concept_pool_owned_load`, `test_warm_resources*` | killed: `test_close_settled_stops_the_rest_without_waiting_for_a_start_in_flight` (1 failed, 31 passed) |
| `flip`: `if not busy or wait_for_transitions` (aclose stops waiting, `close_settled` waits) | same | killed: the same test (1 failed, 96 passed) |
| `lease0`: drop `record.leases = 0` | same | killed: the same test and `test_a_stuck_load_does_not_keep_another_resident_member_loaded[leased-resident]` (2 failed) |

Probes (`probe_mgr.py`, scratch): stopping member skipped and never stopped twice; host lease kept while a member is `STARTING` and released exactly once; a failed stop is retried. All as expected. `not_run`: full suite, Linux pytest (CI), Hypothesis `explore`, ruff/mypy (the author ran them once), GPU, network. Scratch and the test temp directories I created are removed; no process left running.

### Coverage

| Dimension | Result |
|---|---|
| `close_settled` / `_close` (transitions, leases, host lease, other callers) | clean |
| Pool `aclose` stuck branch | clean except finding 1 (wording) |
| `use` guard order, on-demand and warm | clean except finding 2 (narrow) |
| Bounded tests, A9, deque, docs marks | clean |
| Configuration (one `safety-bound` literal, no key) | clean |

READY

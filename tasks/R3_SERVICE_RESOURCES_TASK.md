# R3-SERVICE-RESOURCES (decisions 364, 366, 371, 315; R-254, R-255, R-261)

Reusable resources block (B0-B5, `docs/note/R3-service-resources-audit.md`) and scaling contract (S0-S6, `docs/note/R3-service-scaling-design.md`). Brief: `.tmp/pm-state/briefs/service-resources.full.md` (PM main checkout). Pre-mortem: `.tmp/pm-state/svcres-pm-g.md`.

## Brief header

- **Goal:** B0 + S0 in attempt 1 (types, pure admission and dispatch-choice functions, retry-class enum, Hypothesis properties; no behaviour change), then the merged batch order below, one batch per approval.
- **Done check:** per-batch finish lines (Plan, table below).
- **Scope (attempt 1):** new `src/image_correction/resource_settings.py`, `resource_admission.py`, `service_signals.py`, `service_dispatch.py`; new tests under `tests/unit/`; this task file. No existing module, profile or document changes.
- **Run limit:** CPU only; no GPU, model loads, network, installs or paid calls (brief).
- **Trivial:** no (high risk: GPU/process lifecycle, concurrency, architecture; two fresh reviewers).
- **Role/model:** implementer, Opus (`claude-opus-5-5`); no git writes.

## Step 0

Recall run first (`recall.py build`, searches "resources", "366", "371", "lease"): decisions 364, 366 and 371 rows read; settled points are not re-asked.

### 1. Unknowns and failure modes

| # | Unknown / failure mode | Handling |
|---|---|---|
| U1 | `resource_settings.py` already exists on the unmerged OCR branch (`r3-ocr-readers` `4db16e03`, 148 lines, option B). A diverging copy here makes an add/add conflict and two truths. | Q1. Default: add it byte-identical here; every new rule goes into new modules. |
| U2 | Reserve accounting for co-resident members: pre-mortem class 21 writes `sum(budget) + max(reserve)`; audit refusal 4 says "budgets plus reserve". Each process has its own CUDA context, so `max` under-counts. | Q3. Default: `sum(budget_k + reserve_k) <= total` per GPU. |
| U3 | Pre-mortem class 23 sets the allocator fraction to `(budget - reserve) / total`; decision 366(3) defines the budget as allocator-level and the reserve as separate. | Settled by 366(3): fraction = `budget / total`; admission needs `free >= budget + reserve`. Pre-mortem formula rejected (recorded, not asked). |
| U4 | Pre-mortem class 5 cleans stale holders by PID probe (`os.kill(pid, 0)` / `OpenProcess`): PID reuse can make a dead holder look alive or a new process look like the old holder. | B2 design: a ledger entry is valid only while its holder keeps an OS lock on a per-holder file (released by the OS at process death); liveness = "can I take that lock", never a PID probe. Research R2. |
| U5 | uvicorn SIGTERM order. | Answered (R1): listeners close before lifespan shutdown, so SIGTERM-only drain can never show `/ready` 503 `draining`. Drain trigger stays an open user question (brief); S2 waits. |
| U6 | Retry class could be a profile value (scaling note S3 "per-call `retry_class`"): a profile could relabel a paid call as pure compute and re-send it. | Q2. Default: class fixed in code per route (safety-bound); the profile may only mark a pure-compute call `idempotent`. |
| U7 | `lifecycle.unload: warm` in the block versus the merged warm-pool approval (`WarmPoolSettings.approval_decision`, decisions 275, 320; config Batches 1-5): two approvals or none. | Q5. Default: `warm` is valid only together with the service's approved `warm_pool` block. |
| U8 | Capacity wire shape: OCR emits 14 core keys plus OCR-only keys (`images_per_request_limit`, `batch_images_limit`, `batches_in_flight`); S0 adds `unit`, `replica_id`, `retry_after_seconds`, `cold_start_seconds_last`, `cold_starts_total`. | PM decision pending: core + S0 keys required in `service-signals/1`; service-specific extra keys allowed and ignored by the client parser; inconsistent readings (e.g. `requests_free != max(0, limit - active)`, `accepting` with `state != serving`) are refused and treated as `unknown`. OCR adopts the S0 keys in S1. |
| U9 | Mixed `time_shared` and `budgeted` members on one GPU. | Q4. |
| U10 | More source ceilings than finding 9: `lease_timeout_seconds le=3_600` (`config.py:635`, `gpu_lease.py:142`), `_MAX_GPU_INDEX = 99` (`gpu_lease.py:47`, bound by the marker regex `\d{1,2}`), `MAX_HOST_SERVICE_MEMBERS = 32`, `context_size` / `server_gpu_layers` source defaults (`config.py:1121,1149`); outside scope: `max_attempts le=5` (`config.py:6516,6926`, `generation_http_client.py:154`), `handoff_max_attempts le=100` (`config.py:5695`, `correction_jobs.py:292`). | PM decision pending: B0 classifies all in the audit; each `defect` is removed in the batch that migrates its owner (B1, B2, B3), since removal changes behaviour; out-of-scope ones are reported, not changed. |
| U11 | Resource keys change `config_sha256`, so evidence bound to touched profiles goes stale (pre-mortem class 29). | From B1 on: list affected hash scopes and requalification needs per batch; never claim old evidence. |
| U12 | Platform: Windows `msvcrt.locking` vs Linux `flock`, Windows console events (class 18), network filesystems (class 12). | B2/S2/S4 research rows R2, R7; tests patch every platform branch or carry a labelled skip paired with a host test. |
| U13 | Hypothesis properties can be weak (tautological against the implementation). | Properties state the invariant from the spec, using an independent brute-force oracle (per-GPU recomputation), not the function under test. |

### 2. Questions (ranked by impact; none of the brief's five open questions)

1. **Shared module with the OCR branch.** Add `resource_settings.py` here byte-identical to `r3-ocr-readers` `4db16e03` (git merges identical add/add cleanly) and put all new rules (host profile, admission, signals, dispatch) in new modules? Which branch merges first? *Proposed:* yes, byte-identical; OCR may merge in either order; any later change to the shape goes through the branch merged first.
2. **Retry class ownership.** Fixed in code per route (paid/irreversible are safety-bound; a profile cannot downgrade them), with the profile only able to mark a pure-compute call `idempotent`? *Proposed:* yes; the scaling note's "per-call `retry_class`" key becomes `idempotent: bool` on pure-compute calls only.
3. **Co-resident reserve accounting.** Per GPU, `sum over members of (budget_k + reserve_k) <= vram_total` (one CUDA context per process), not `sum(budget) + max(reserve)`? *Proposed:* per-member sum.
4. **Mixed sharing on one GPU.** May `time_shared` and `budgeted` members claim the same GPU? *Proposed:* yes: the GPU is used either by one `time_shared` holder alone or by the `budgeted` group; static check `max(max(time_shared budget+reserve), sum(budgeted budget+reserve)) <= total`; `exclusive` stays sole claimant; the B2 ledger enforces the alternation at runtime.
5. **Warm lifecycle binding.** `lifecycle.unload: warm` valid only with the service's approved `warm_pool` block, and `idle_timeout_seconds` taken from the block (no second approval flag as the pre-mortem's `warm_pool_approved`)? *Proposed:* yes; refusal when either side is missing.

### 3. Plan

**What exists:** `gpu-lease/2` exclusive per-GPU OS lock (`gpu_lease.py`), `GpuSharingSettings` `dedicated|host_lease` (`config.py:624`), host set `0.1` with kinds `sam3|editor|vlm|embedding` (`host_service_set.py:35-219`), DINO allocator cap and release proof, warm-pool approval, OCR `ocr-v1` signal front and `resource_settings.py` (unmerged branch). **Missing:** host GPU totals, byte admission, `budgeted`, signal contract outside OCR, endpoint dispatch, retry classes, store interfaces.

**Merged batch order** (B = resources audit section 5, S = scaling note section 10):

| # | Batch | Content | Risk | Waits on | Finish line (checkable) |
|---|---|---|---|---|---|
| 1 | **B0 + S0** (attempt 1) | `resource_settings.py` (Q1); `resource_admission.py`: `HostResourceProfile` (`gpus [{id, vram_total_bytes}]`, `lease_directory`, `lease_timeout_seconds`, members with kinds incl. `dino`, `reranker`, `ocr`, `correction`), pure `admit_static(host, claims)` (refusals 2-4, 7), `admit_free(budget, reserve, free)`, `allocator_fraction(budget, total)`, `check_warm_binding`; ceiling classification of U10. `service_signals.py`: `SERVICE_SIGNALS_PROTOCOL = "service-signals/1"`, `ServiceState`, `CapacitySnapshot` (U8 invariants), `HealthBody`, `ReadyBody`, `Replication` (`replicable`, `store` name) + pure `check_replicas(replication, max_replicas)`; `SERVICE_STARTING` code. `service_dispatch.py`: `RetryClass` (`pure_compute`, `job_submission`, `paid`), `AttemptOutcome` (`not_sent`, `refused_before_start`, `ambiguous`, `completed`), pure `next_attempt(...)`, `choose_endpoint(...)`, `parse_retry_after(...)`. | Low-medium | approval | `ruff format --check`, `ruff check`, `flake8`, `mypy` clean on new files; new unit + Hypothesis tests pass under `ci` profile and one `explore` run; no existing module imports the new ones (`rg` proves zero behaviour change); targeted mutants (3-10) killed; AST scan: no `le=`/numeric ceiling on any resource/scaling field. |
| 2 | **S4** | Store Protocols (`JobStore`, `IdempotencyStore`, `KnowledgeStore`, `BudgetLedger`, `GpuLedger`) over current code; `replicable` declared per service; `scaling.max_replicas` required in every committed profile; exclusive instance lock (local filesystem only, network types refused via `require_local_lease_directory`) before `recover_interrupted`. | Medium-high (classes 1, 3) | B0/S0 | `max_replicas: 2` refused naming the store for correction, generation, knowledge, Gemini/Claude ledgers; second process against the same SQLite refused (subprocess test, both platforms); existing store tests unchanged. |
| 3 | **B1** | DINO and embedding onto `resources`; standalone `embedding` section; knowledge in-process embedding test-only (364(3)); `knowledge.embedding` keys and example profiles migrated together; B1 ceilings removed. | Medium | 2 | Override + refusal test per new key; old keys refused (no fallback); DINO release-proof tests green; broad delta set (lessons digest) green. |
| 4 | **B2** | `gpu-lease/3` ledger: budget admission under the lock, `budgeted` enabled (lift the `resource_settings` refusal), host kinds `dino`, `reranker`, `ocr`; holder-lock liveness (U4); `lease_timeout_seconds` ceiling removed. | **High** | 3 | Multi-process tests: co-resident fit admitted, overflow refused, killed holder reclaimed without PID probe, Windows and Linux branches; network filesystem refusal for every listed type; two fresh reviewers. |
| 5 | **S1** | `/health`, keyed `/ready`, capacity block, `replicable`, `Retry-After`, signal routes outside the cap in DINO, embedding, SAM 3, editor, VLM gateway, correction, knowledge. | Medium | 2; **user answer `ready_public`** | Per service: saturated -> `/ready` 200 with `saturated`; draining/failed/closed -> 503; signal path not counted under a saturated cap; 429/503 carry `Retry-After`; `contracts/README.md` updated. |
| 6 | **B3** | SAM 3, VLM, editors onto the block; editor GB floats -> bytes (WeeLLM mapping bit-compatible, R5); `allocator_fraction` in SAM/SDXL children; VLM sizing check, `cap: none`/`watcher`; B3 ceilings removed. Read `tasks/EDITOR_VLM_RULES.md` first. | Medium-high | 4 | WeeLLM argument equality test old vs new profile; allocator fraction set before load (double); heavy models refuse non-`exclusive`. |
| 7 | **S2** | Drain: `begin_drain` everywhere, deadline, release proof on deadline. | High (classes 6, 7, 18) | 5; **user answer drain trigger** | In-flight finishes after drain; new request 503 + `Retry-After`; deadline cancellation runs cleanup; Windows event path tested or `not_run` with reason. |
| 8 | **S3** | Client `endpoints[]` + `dispatch` + retry classes in VLM, DINO, embedding, SAM, editor, generation clients; `base_url` alias refused when both set; endpoint identity agreement (class 16). **Obligation (PM, fix round 3):** `dispatch.capacity_poll_seconds` (the `choose_endpoint` argument, F2) in every committed profile, with a refusal test (missing or invalid value refused). | Medium-high (classes 2, 9, 13-17, 27) | 5 | Labelled-double endpoints: least-loaded choice, stale handling, paid never re-sent, job submission pinned, all-saturated waits within deadline. |
| 9 | **B4** | Reranker and OCR on the block (OCR via its branch); separate Paddle venv. | Low-medium | 4; OCR merge | Profiles validate; GPU live `not_run` without hardware. |
| 10 | **S5** | `BackendAdapter` `llama_cpp`/`vllm`/`sglang`, inline-only media, identity declared, unsupported parameters refused. | High (classes 4, 10, 28) | 6, 5; **user answer run mode** | Fixture tests (labelled doubles); remote/`file://` media refused with no forward; live qualification `not_run`. |
| 11 | **B5** | Generalised `VramWatcher` (`cap: watcher`, refused on Windows, 366(4)); 8 GB and H200 admission/release smoke. | **High** (live) | 6 | GPU smoke per `gpu-live-run` skill or `not_run`; Windows refusal test. |
| 12 | **S6** | Cold-start fields, harness, `service_demand_waiting`, `min_replicas`, idle period. | Medium | 5, 7; **user answer `min_replicas`** | Measured `cold_start_seconds_last` per service and hardware, or `not_run`. Container rule (`runtime: container`) also waits on its user answer. |

**Pre-mortem Tier 1-2: fail-closed invariant and tracked tests** (attempt 1 of the named batch; `A1` = this attempt):

| Class | Fail-closed invariant (allowlist form) | Batch | Tracked tests |
|---|---|---|---|
| 1 Unfenced recovery | A store is opened only by the process holding its instance lock; `max_replicas > 1` is refused unless the service's code declares `replicable` and no local store; refusal names the store. | A1 (`check_replicas`), S4 | `test_check_replicas_refuses_stateful_above_one` (+ property over all declarations), `test_job_store_recovery_requires_instance_lock` |
| 2 Paid re-send | `next_attempt` returns `resend` for `paid` only on `not_sent` or `refused_before_start`; every other outcome is `stop_ambiguous`; no endpoint switch changes this. | A1, S3 | `test_paid_never_resends_after_ambiguous` (Hypothesis over outcome sequences and endpoint counts), `test_paid_dispatch_does_not_try_second_endpoint` (S3) |
| 3 Cross-host lock | Instance lock directory must pass `require_local_lease_directory`; unknown or network filesystem refuses startup. Cross-host sharing of one local disk cannot be detected and is documented as unsupported. | S4 | `test_instance_lock_refuses_second_process`, `test_instance_lock_refuses_network_filesystem` (all listed types) |
| 4 SSRF / file read | Only `data:image/<allowed>;base64,` URLs are forwarded; every other scheme is refused before any backend call. | S5 | `test_attach_refuses_remote_and_file_media`, `test_attach_forwards_only_valid_data_uri` |
| 5 Lease leak | A ledger entry counts only while its holder lock is held; reclaim by lock probe, never PID; `/health` 503 on a stranded lease (existing). | B2 | `test_ledger_reclaims_entry_of_killed_holder`, `test_ledger_keeps_entry_of_live_holder` |
| 6 SIGTERM socket inversion | Readiness flips to `draining` only through a path that runs while listeners are open (R1). | S2 | `test_drain_ready_503_while_listener_open`, `test_drain_refuses_new_with_retry_after` |
| 7 Deadline cancel race | On deadline, cooperative cancel then unconditional close with release proof; a missing proof marks `failed`, never `closed`. | S2 | `test_drain_deadline_runs_cleanup_and_proof` |
| 8 Thundering herd | `starting` state: `/health` 200, `/ready` 503 `service_starting` + `Retry-After`; the client classifies it `refused_before_start` and waits within its own deadline without consuming an endpoint attempt. | A1 (state, code, `next_attempt`), S1, S3 | `test_service_starting_is_wait_not_failure`, `test_ready_starting_returns_503` (S1) |
| 9 Idempotency blindness | `job_submission` may re-send only to the same endpoint (store-bound); a different endpoint is never chosen for it. | A1, S3 | `test_job_submission_resend_pinned_to_endpoint` (property) |
| 10 Phantom identity | Attach mode serves only after `/v1/models` lists the configured alias; service-info says `identity: declared`; backend version and artifact pin enter the identity digest. | S5 | `test_attach_refuses_missing_alias`, `test_attach_identity_declared` |
| 11 Readiness leak | Public paths are exactly `{"/health"}` (body has no capacity); `/ready`, `/v1/service-info`, `/metrics` keyed; `ready_public` seam left closed until answered. | A1 (`HealthBody` has no capacity field), S1 | `test_health_body_carries_no_capacity`, `test_ready_requires_service_key` (S1) |
| 12 Network-FS locks | Lease, ledger and instance-lock directories refuse every network/cluster filesystem and unreadable mount tables. | B2, S4 | `test_lease_directory_refuses_each_network_type` |

Tier 3-4 also covered in A1 (cheap, pure): 13 local in-flight subtracts from `requests_free` and a 429/503 invalidates the reading; 14 all saturated -> wait for the smallest `Retry-After` within the deadline, then `deadline_exceeded`; 15 an endpoint leaving cooldown without a fresh reading is capped at one in-flight; 17 `Retry-After` delay-seconds only, malformed or negative -> `cooldown_seconds`, clamped to the remaining deadline (no new source ceiling); 21 aggregate admission; 22 AST scan; 24 strict integer bytes (float, bool, `"6GB"` refused); 26 every key required. Pre-mortem divergences recorded: class 23 formula (U3), class 21 `max(reserve)` (Q3), class 5 PID probe (U4), class 17 `max_retry_after_seconds` key (deadline clamp instead), class 25 approval flag (Q5).

**Attempt-1 steps (after approval):** (1) environment and import-origin assertion; R3/R4 probes in a scratch script under `.tmp/r3-service-resources/`; (2) `resource_settings.py` copy + hash check; (3) `resource_admission.py` + tests; (4) `service_signals.py` + tests (OCR wire fixture, labelled); (5) `service_dispatch.py` + tests; (6) Hypothesis properties with brute-force oracles; (7) lint/type, mutants on a scratch copy, self-review, audit rows, cleanup.

## Task brief

- **Current status:** attempt 1 (B0 + S0) done; see Completion report.
- **What was already done:** recall; audit and scaling notes, pre-mortem, OCR `resource_settings.py`/`ocr_service.py:85-127`/`ocr_server.py:46,224-266,339`, `host_service_set.py`, `gpu_lease.py:45-189`, `config.py:620-709` read; R1 answered.
- **Expected output:** brief header above.
- **Constraints:** footer rules; OCR worktree read-only; PM-owned files untouched.
- **What must not be repeated:** the five open user questions; decisions 366 and 371 answers.
- **Ignored evidence paths:** None (no ignored evidence used; `.tmp/pm-state/svcres-pm-g.md` is a PM input, read-only).

### Research required before code

| # | Question | Batch | Status |
|---|---|---|---|
| R1 | uvicorn 0.52.4 SIGTERM/lifespan order | S2 (design input now) | **Answered (source-verified):** `uvicorn/server.py:36-41` handles SIGINT, SIGTERM, Windows SIGBREAK; `handle_exit` (342-347) sets `should_exit`; `shutdown` (272-302) closes listeners and connections, waits for tasks (`timeout_graceful_shutdown`, default `None`, `config.py:231,279`), then `lifespan.shutdown()`. |
| R2 | `msvcrt.locking` / `fcntl.flock`: release on process death, inheritance, NFS behaviour | B2, S4 | **Answered (B2 Step 0: docs + Windows experiment)**, see "B2 research evidence". |
| R3 | pydantic 2.13.5 (core 2.46.5): `StrictInt` refuses `bool`; `StrictFloat` accepts `int`?; `Mapping[int, int]` key coercion; frozen model with mapping field | A1 | **Answered (experiment, scratch probe):** StrictInt refuses `bool`/`float`; StrictFloat accepts `int` (600 -> 600.0); lax `Mapping[int,int]` coerces `True`/`1.0` to 1 (OCR's `type(x) is int` before-validator required); frozen model with a mapping field is unhashable; JSON dump stringifies int keys, reload gives ints. |
| R4 | `Retry-After` grammar (RFC 9110 section 10.2.3: HTTP-date or delay-seconds) | A1 | **Answered (code inspection; RFC not re-read, network barred):** repo precedent `scripts/r3_e2e/collect_references.py:2260` (delay-seconds or IMF-fixdate, 128-char bound). `parse_retry_after` takes ASCII delay-seconds only; HTTP-date -> `None` -> profile `cooldown_seconds` (documented narrowing; our services send delay-seconds). |
| R5 | WeeLLM `vram_budget_gb` unit (10^9 vs 2^30) and its use | B3 | Open; WeeLLM 0.1.0 `weebasepipeline.py:289-371` (N039). |
| R6 | Installed torch `set_per_process_memory_fraction` semantics and version | B3 | Open; audit marks version unchecked. |
| R7 | Windows per-process VRAM via `nvidia-smi`; Windows console control events in Python | B5, S2 | **Answered (B2 Step 0, docs)**, see "B2 research evidence"; no B2 code depends on it. |
| R8 | Pinned vLLM/SGLang versions, `/health` status codes | S5 | Open (scaling note section 12 gaps). |
| R9 | OCR `ocr-v1` capacity keys | A1 | **Answered (CI):** `ocr_service.py:104-127`, `ocr_server.py:224-266` at `4db16e03`. |
| R10 | Hypothesis 6.168.3 profiles in `tests/conftest.py` (`ci` derandomized, `explore`) | A1 | **Answered (code inspection):** `tests/conftest.py` `ci` derandomized, no database, `deadline=None`; `explore` 2000 examples. |

### Configuration impact

- **Attempt 1 (B0 + S0): no runtime configuration change.** Reason: new modules define types and pure functions only; no profile, loader, service or client imports them (checked by `rg` at handoff). Retained literals in new code: enum and wire names (`service-signals/1`, states, retry classes, outcomes, `service_starting`) = `protocol-bound`; no numeric ceilings; byte quantities strict integers.
- **Future profile keys (required, no source default, override + refusal test each, introduced by the named batch):** `resources.{device, gpu_ids, workers_per_gpu, gpu_vram_budget_bytes, gpu_reserve_bytes, ram_budget_bytes, cpu_threads, share, cap, lifecycle.{unload, idle_timeout_seconds, release_proof}}` (B1, B3, B4); host profile `gpus[].{id, vram_total_bytes}`, `lease_directory`, `lease_timeout_seconds`, members (B2); `scaling.max_replicas` (S4); `signals.retry_after_seconds`, `signals.metrics_enabled`, `signals.ready_public` (S1, last waits); `scaling.drain_deadline_seconds` (S2); `endpoints[]`, `dispatch.{policy, capacity_poll_seconds, capacity_ttl_seconds, cooldown_seconds, max_endpoint_attempts}`, per-call `idempotent` (S3, Q2); `backend.*` (S5); `scaling.{min_replicas, idle_period_seconds}` (S6). Removed/replaced: `gpu_sharing.*`, `weellm_vram_*_gb`, `minimum_device_vram_gb`, legacy device-id strings (B1-B3), each refused when present.

## Steps

PM approval (attempt 1 = B0 + S0): Q1-Q5 accepted as proposed; U3, U4, U8, U10 accepted; R1 goes into the report.

1. Env: project `.venv` 3.12, `image_correction` origin = worktree `src`. R3 probe (`.tmp/r3-service-resources/probe_pydantic.py`): StrictInt refuses bool/float; StrictFloat accepts int; lax `Mapping[int,int]` coerces `True`/`1.0` to 1 (so the OCR `type(...) is int` before-validator is required); frozen model with mapping is unhashable. R4: repo precedent `scripts/r3_e2e/collect_references.py:2260` (RFC 9110 delay-seconds, 128-char bound); network barred, RFC not re-read. R10: conftest `ci` derandomized, `explore` 2000.
   Scanners checked: config-effect scan covers only profile-reachable models; JSON inventory flags JSON parsers only (new modules parse none).
2. `resource_settings.py` written byte-identical: sha256 `c6de73c8...a9d148` equals `r3-ocr-readers` working file and `4db16e03`.
3. `resource_admission.py`: `HostResourceProfile` (`host-resources/1`), `GpuBudgetClaim`, `admit_static`, `admit_free`, `allocator_fraction`, `check_warm_binding`. Per-worker meaning (fix round 1 F2, PM accepted; one wording with the audit note and `resource_admission.py`): `gpu_vram_budget_bytes` and `gpu_reserve_bytes` are per worker process; a member needs `workers_per_gpu * (budget + reserve)` on each of its GPUs.
4. `service_signals.py`: `service-signals/1`, `CapacitySnapshot` (U8 invariants, extra keys ignored), `HealthBody` (no capacity), `ready_body`/`parse_ready_reading` (untrusted -> `None`), `Replication` + `check_replicas`.
   Deviation: the planned `ReadyBody` model is the pair `ready_body()` / `parse_ready_reading()` (the body is `ready` + the capacity block).
5. `service_dispatch.py`: `next_attempt` (retry classes, Q2), `parse_retry_after`, `cooldown_end`, `EndpointState`, `choose_endpoint`.
   Naming: the plan's `stop_ambiguous` is `stop_unknown_outcome`.
6. Tests: `tests/unit/test_resource_admission.py`, `test_service_signals.py`, `test_service_dispatch.py`. Seven Hypothesis properties, each with an independent oracle (residency-scenario admission, arithmetic capacity, brute-force choice with cross-multiplied load, invariant table for `next_attempt`, round trips).
   Hypothesis found two dispatch defects, both now fixed with regression tests:
   - (a) a reading exactly `ttl` old counted as fresh, giving `retry_at == now` (a busy re-evaluation); freshness is now `[read_at, read_at + ttl)`;
   - (b) a cooling endpoint's reading expiry counted as a wake-up before its cooldown ended; each endpoint now contributes only its next change.
7. Scanner gate: `test_config_key_effect.py` needs every unreachable module reviewed and every validated model classified.
   Added `REVIEWED_UNREACHABLE` rows for the four modules and `service_signals.CapacitySnapshot` to `_RECORD_CLASSES` (`tests/support/config_effect_allowlist.py`).
   **Merge note:** once the OCR branch merges, `resource_settings` is reachable; drop its row (the gate fails until then, by design).

## Completion report

**Result.** B0 + S0 are written as four new pure modules that nothing imports (`resource_settings.py` byte-identical to OCR `4db16e03`, sha256 `c6de73c8...a9d148`, re-checked at handoff), plus three test files and one allowlist edit. Behaviour change: none. `rg "resource_admission|service_signals|service_dispatch|resource_settings" src scripts` finds only the four modules themselves and the unrelated string `wp8_live_io.py:36 RESOURCE_ADMISSION = "resource_admission"`.

**Checks (worktree `.venv` python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH`/`-o pythonpath` = worktree `src`, via `test_slot.py`):**

| Check | Result |
|---|---|
| `ruff format --check` (8 changed files) | `8 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `flake8` (7 new files) | rc 0 |
| `mypy --config-file pyproject.toml` (4 new modules) | `Success: no issues found in 4 source files` |
| `test_b3_best_effort.py::test_source_origin` + 3 new files, `ci` | 183 passed (before dispatch fix b); `test_service_dispatch.py` after fix b: 55 passed |
| `--hypothesis-profile=explore`, 7 properties | 7 passed; dispatch properties re-explored after fix b: 3 passed |
| Scanner tests (`test_config_effect_scan`, `test_config_key_effect`, `test_json_depth`, `test_json_inventory_indirection`), `-n 2` | 404 passed, 2 failed (unreviewed new modules, unclassified `CapacitySnapshot`); after the allowlist rows, `test_config_key_effect.py` 24 passed |

**Mutants** (scratch copy of `src` + `tests`, focused test file each, script `.tmp/r3-service-resources/mutants.py`, deleted at cleanup): 12 of 12 killed.
- M1 reserve not per worker; M2 budgeted `>=`; M3 exclusive tolerates one co-tenant; M4 fraction `budget/(total-reserve)`;
- M5 ready/status mismatch trusted; M6 saturated not cross-checked;
- M7 paid resends after ambiguous; M8 local in-flight not subtracted; M9 probe with one in flight; M10 non-ASCII digits accepted;
- M11 closed freshness window; M12 cooling expiry counted as a wake-up.

M7-M10 were replayed after fix b. `resource_settings.py` was not mutated: it is a byte copy owned by the OCR branch, and its tests live there.

**Tier 1-2 and A1 classes covered (planned test name -> actual):**
- 1 -> `test_max_replicas_above_one_refused_for_local_store_service`, `test_replication_declaration_must_name_its_stores`
- 2 -> `test_paid_route_never_resends_after_ambiguous_attempt`, property `test_next_attempt_invariants`
- 8 -> `test_service_starting_is_a_wait_not_a_failure` and `test_service_starting_reading_is_known_and_not_ready`. A starting 503 sets a cooldown from `Retry-After` and records no attempt outcome. S3 must keep it that way.
- 9 -> `test_job_submission_resends_only_to_the_same_endpoint`, property
- 11 -> `test_signal_paths_split_public_liveness_from_keyed_capacity`, `test_health_body_refuses_capacity_keys_and_binds_reason_to_status`
- 13/14/15/17 -> the dispatch tests
- 21 -> `test_host_service_set_refuses_aggregate_budget_exceeding_gpu_total`, `test_reserve_counts_per_member_not_max`, admission oracle and monotonicity properties
- 22 -> `test_no_numeric_ceiling_in_new_resource_and_signal_modules`
- 24/26 -> strict-integer and missing-key parametrised tests
- U8 -> OCR-shaped wire fixture (labelled) accepted with the S0 keys and refused without each one

**Configuration audit (attempt 1).** No runtime configuration change: no profile, loader, service or client reads the new types.

| Audit row | Status |
|---|---|
| Model family/variant/task/format; provider/path/endpoint | N/A: no model or endpoint touched; dispatch takes endpoints as arguments (S3 adds `endpoints[]`, `dispatch.*`). |
| Device topology / dtype / RAM / VRAM | Shape only (`resources` block, host profile in bytes); profile binding B1-B4. Refusal and override tests exist for the shape (strict ints, missing keys, H200 120 GiB budget admitted). |
| Workers / concurrency / batch | `workers_per_gpu` charged per worker in admission; no runtime. |
| Retries / deadlines | `next_attempt`, `choose_endpoint(deadline)`, `cooldown_end`: arguments only, future keys S3. |
| Cache / temp / output paths | `lease_directory` must be `.tmp/<x>` (containment); not used yet (B2). |
| Lifecycle | `check_warm_binding` (Q5); no process started. |

**Retained literals in new code:**
- `host-resources/1`, `service-signals/1`, `service_starting`, every `Literal` vocabulary, the signal path sets and HTTP 200/503 -> `protocol-bound`.
- `_REPLICA_ID` length 64 -> `protocol-bound` (wire identifier).
- `_RETRY_AFTER_MAX_CHARS = 128` -> `protocol-bound` (parser bound, same as the reference collector).
- `.tmp/` lease prefix and `configs/*.yaml` member path -> `safety-bound` (project-root containment, section 6).
- `ge=0/1` lower bounds -> `protocol-bound` (counts, bytes).
- Per-route retry class (Q2) -> `safety-bound`; bound to routes in S3.
- `GIB`, `NOW`, `TTL` and the illustrative H200 total in tests -> `test-only`.
- No numeric ceiling anywhere (AST test).

**Ceiling classification (U10; removal in the owner's batch, nothing changed now):**
- `GpuSharingSettings.lease_timeout_seconds le=3_600` (`config.py:635`, `gpu_lease.py:142`): `defect`, B2.
- `_MAX_GPU_INDEX = 99` (`gpu_lease.py:47`): `protocol-bound` to the `gpu-lease/2` marker `\d{1,2}`; `gpu-lease/3` (B2) defines its own bound.
- `MAX_HOST_SERVICE_MEMBERS = 32` (`host_service_set.py`): `protocol-bound` (host-set document parser bound). The new host profile has no member cap yet; its loader (B2) adds a parser bound.
- `weellm_vram_budget_gb le=64` (`config.py:2241`, finding 9), `weellm_vram_reserve_gb le=16`, `minimum_device_vram_gb le=128`: `defect`, B3 (replaced by bytes and host totals).
- `MAX_QWEN_GPU_DEVICES = 16` (`config.py:156`): `defect`, B3.
- `context_size` default 16384 / `le=262144` and `server_gpu_layers` default 99 / `le=1000` (`config.py:1121,1149`): `defect` (material source defaults); B3 reviews whether the bounds are artifact-bound.
- Out of scope, reported only: `max_attempts le=5` (`config.py:6516,6926`, `generation_http_client.py:154`) and `handoff_max_attempts le=100` (`config.py:5695`, `correction_jobs.py:292`): `defect` under decision 315.

**Evidence for the user's drain question (R1, U5).** uvicorn 0.52.4 handles SIGINT, SIGTERM and Windows SIGBREAK (`server.py:36-41`); `handle_exit` (342-347) sets `should_exit`. `shutdown` (272-302) first closes listeners and connections, then waits for tasks (`timeout_graceful_shutdown`, default `None`, `config.py:231,279`), and only then runs `lifespan.shutdown()`. So a drain driven only by SIGTERM can never serve `/ready` 503 `draining`: the listener is already closed. Any visible drain needs a trigger that runs while listeners are open (endpoint, file or control event). That choice is the open user question; S2 waits for it.

**Deviations and pending PM decisions:**
- (1) Reserve charged once per worker process (`workers_per_gpu x reserve`). This is conservative.
- (2) `HostServiceKind` omits the planned `correction` kind: correction holds no GPU (CPU block, no claim). Add it if a GPU member ever needs it.
- (3) Class 17: `Retry-After` advice is never shortened; the choice reports `deadline_exceeded` instead of clamping.
- (4) HTTP-date `Retry-After` falls back to the cooldown.

**not_run:**
- Full suite: worktree rule; Ubuntu CI is canonical.
- GPU/live: none in scope.
- Research R2, R5-R8: owned by later batches.
- RFC 9110 primary read: network barred; repo precedent used.
- Platform-specific tests: N/A (pure code).
- `resource_settings` mutants: OCR-owned file.
- The pydantic probe script: deleted after its results were recorded in step 1.

## Handoff

- **Current status:** attempt 1 (B0 + S0) complete, nothing integrated or committed; no process left running; scratch removed.
- **What was already done:** steps 1-7, checks, 12 mutants, audit and ceiling classification above.
- **What the next agent must do:** PM review of attempt 1 and of the pending decisions (1)-(4); then S4 per the plan (Q answers stand). At integration, if OCR merged first, drop the `resource_settings` `REVIEWED_UNREACHABLE` row; docs (contracts README, configuration docs) are updated once at acceptance per decision 113.
- **What must not be repeated:** Step 0 reading; R1, R3, R4, R9, R10; the attempt-1 lint, test, explore and mutant runs on these bytes.

## Batch 2: S4 (approved 2026-10-15; B0+S0 committed `c0cc78f5`, decisions (1)-(4) accepted)

PM scope: store Protocols over current code; `replicable` declared in code; `scaling.max_replicas` required in every committed profile; exclusive instance lock before `recover_interrupted`; network filesystems refused. Pre-mortem classes 1, 3 and 12 become tests. Coordination:
- `r3-request-v2` owns `generation_jobs*.py`, `generation_pipeline.py` and `generation_resume.py`: minimal edits there (lock and Protocol seams only).
- `r3-concept-retrieval` owns knowledge/retrieval: `KnowledgeStore` stays a thin Protocol.

Deliverable: the list of ignored local profiles that need `scaling.max_replicas`, for the PM patch. Stop after S4.

### S4 findings (inspection)

- Runtime profiles = `RuntimeSettings` YAML (`schema_version 0.5`; `service_profile` null = full single host, or `sam3|editor|vlm|knowledge|embedding|correction|dino`, `config.py:7149`). Committed set:
  - `configs/dev.yaml`, `linux-h200.yaml`
  - `services/*.example.yaml` (20)
  - `external-*.example.yaml`, `vlm-*.example.yaml`, `claude-vlm`, `qwen-image-2-1`, `flux2-klein-native-mask`, `r1-*`
  - `evaluation/r3-gen-8gb*.example.yaml` (not `-client`)
  - Not runtime profiles: overlays (partial), host set, preflight, evaluation data.
- Stores and recovery:
  - `CorrectionJobStore`: built in `correction_runtime.py:2003`; recovered in `correction_jobs_api.py:483` `recover()`.
  - `GenerationJobStore`: built in `generation_pipeline_runtime.py:1181`; recovered in `generation_pipeline.py:1250` `start()`.
  - `KnowledgeStore`: `knowledge_server.py:172`, `knowledge_curator_cli.py:141`.
  - `ClaudeCallLedger` / `GeminiCallLedger`: several callers. One host may share the file (DB lock), so they get no instance lock; only the `max_replicas` refusal.

### S4 progress (implementer)

Done:
- `config.py`:
  - `ScalingSettings(max_replicas: StrictInt ge=1)`.
  - `RuntimeSettings.scaling`: the in-memory default is `max_replicas=1`, same pattern as `vlm_diagnostic`/`service_profile`; the loader refuses a YAML profile that omits `scaling.max_replicas`.
  - `RuntimeSettings.replication()` is declared by the process kind:
    - full/correction or a generation pipeline: JobStore + IdempotencyStore;
    - knowledge kind, or a full profile with knowledge enabled: KnowledgeStore;
    - full/correction with Claude enabled, a Gemini editor, a requirement planner or an enabled Gemini generator: BudgetLedger.
  - The `validate_replicas_against_local_stores` validator calls `check_replicas`.
- All 41 committed runtime profiles carry `scaling: {max_replicas: 1}` right after `service_profile`. A probe loaded all 41 OK:
  - stateless: sam3, editor, vlm, embedding, dino;
  - stateful: correction, knowledge, every full profile.
- `store_interfaces.py`: thin runtime-checkable Protocols (`JobStore`, `IdempotencyStore`, `KnowledgeStore`, `BudgetLedger`, `GpuLedger`), with a TYPE_CHECKING conformance block checked by mypy.
- `store_instance.py`:
  - Process-scoped, reference-counted OS lock on `<db>.instance.lock`; `weakref.finalize` releases it at garbage collection.
  - Store directory locality check: Linux uses mountinfo (gpu_lease network-FS set, fail closed); Windows refuses UNC paths and allows only drive types {2,3,6}; other platforms are refused.
  - `ServiceInstanceConflictError`, `StoreLocalityError`.
- Seams:
  - `DurableCorrectionDispatcher.recover()` takes the lock first; `_close_owned` releases it in a `finally` after the drain.
  - `GenerationPipelineService.start()` takes it first; `aclose()` releases it at the end. The lock is held until process exit if the close fails.
- Decision (5), PM review: `scaling` stays in `runtime_settings_identity_payload`, so every runtime profile's `config_sha256` changes (U11).

- Found while testing: `STANDALONE_COMMON_SECTIONS` gains `scaling` (a standalone profile with a non-default bound was refused as "unrelated sections"; B3 overlays now carry it too).
- Allowlist: `scaling` and `ScalingSettings.max_replicas` are `validation-gate` rows; `store_interfaces` is a `REVIEWED_UNREACHABLE` row; the `service_signals` row is removed (config imports it now).

### S4 completion report

**Result.** Delivered: stateful profiles refuse `max_replicas > 1` and name their local stores; stateless kinds accept any bound >= 1. Correction and generation take the per-host instance lock before `recover_interrupted`, so a second process is refused before it can fail live jobs. Stores on network, cluster or unverifiable filesystems are refused before a lock file is created.

**Checks** (worktree `src`, via `test_slot`, origin check first):

| Check | Result |
|---|---|
| `test_store_instance.py` | 71 passed, 1 skipped (replaced-file case: Windows cannot replace an open file; runs on Linux CI) |
| 46 focused files (correction/generation/automatic/config/profiles/gpu_lease/B0-S0/b3/reviewed authorizations), `-n 2` | 2581 passed, 3 skipped, 3 failed. 2 were S4 allowlist gaps, fixed: key-effect + scan + store tests then 135 passed. 1 is pre-existing: `test_vlm_diagnostic_config.py::test_every_tracked_runtime_profile_declares_the_key` fails on the untouched `configs/evaluation/r3-e2e-collector.example.yaml` (last changed `939cb5a0`). |
| `ruff format --check` (7 files) | `7 files already formatted` |
| `ruff check` | `All checks passed!` |
| `flake8` (new files) | rc 0 |
| `mypy` (project config, `src`) | `Success: no issues found in 306 source files` |

**Mutants** (scratch copy, focused test each): 10 of 10 killed.
- M1 loader omission check removed; M2 correction drops BudgetLedger; M3 validator ignores the bound; M4 `scaling` not a standalone section;
- M5 lock failure tolerated; M6 first release unlocks all holders; M7 only `nfs` refused; M8 CD-ROM counted local;
- M9 correction recovers without the lock; M10 generation never releases.

**Configuration audit (S4).**

| Row | Status |
|---|---|
| `scaling.max_replicas` | Validated `StrictInt ge=1`, no ceiling. Every one of the 41 committed profiles declares 1. Override test: 3 accepted on five stateless kinds. Refusals: missing, null, `{}` or a list (loader); 0, -1, bool, str, float, extra key (model); >1 on a stateful kind (names the stores). |
| Replicability | Declared per process kind in `RuntimeSettings.replication()`, tested by component toggles. Not a profile value, because it is a fact about the code. |
| Store locality / lock path | `<db>.instance.lock` next to the configured database; no new path key; containment unchanged. |
| Lifecycle | Lock taken at start or recover, released at close (`finally`) or on garbage collection; the OS drops it when the process exits. Tested by a killed holder and by the reference count. |
| Model / device / workers / retries | N/A (unchanged). |

**Literals:**
- `INSTANCE_LOCK_SUFFIX`, `_LOCAL_DRIVE_TYPES` {2,3,6} and `_WINDOWS_MAX_PATH` 260: `protocol-bound`.
- In-memory default `ScalingSettings(max_replicas=1)`: `configurable`. The loader refuses its omission (same as `vlm_diagnostic`).
- `ge=1`: `protocol-bound`.

**U11 hash scopes (decision (5), PM review).** `scaling` is part of `runtime_settings_identity_payload`, so every runtime profile's `config_sha256` changes. Affected:
- reviewed authorizations and placement proposals (re-mint needed; the pinned fixtures in `test_reviewed_authorizations.py` still pass);
- generation job `config_sha256` (in-flight jobs fail `config_changed` on restart);
- r1 manifests, embedding live-smoke evidence, and YAML byte hashes.

**Ignored local profiles needing `scaling: {max_replicas: 1}`** (PM patch): 151 files in the main checkout, listed in `.tmp/r3-service-resources/ignored-profiles-needing-scaling.txt`:
- `configs/claude-vlm.local.yaml`;
- 150 `configs/evaluation/*.local.yaml`, including 4 `b3-*` service files and 2 `r3-concept-eval-*` embedding files;
- 4 OCR-kind files (`r3-ocr-o4-*`). The OCR branch's committed profiles and its `ocr` kind also need `scaling`, plus a `replication()` decision at merge (stateless expected).

**Residuals and not_run:**
- Not built:
  - knowledge has the refusal but no instance lock (it has no recovery);
  - ledgers have the refusal only (sharing a host is allowed by the DB lock);
  - the owner token is planned only;
  - `max_replicas > 1` has no launcher consumer yet (`validation-gate`).
- Linux mountinfo and flock subprocess paths run on Ubuntu CI only (`not_run` locally); the full suite is not run (worktree rule).
- Docs (configuration docs, scaling note, contracts README) are deferred to acceptance (decision 113).

Next: the PM fix round F1-F6 (B0+S0 Gemini review) as a separate delta.

## Fix round 1 (Gemini review of `c0cc78f5`, `.tmp/pm-state/svcres-b0-rev-g.md`; one round, decision 112)

**Result:** all six findings fixed in one round, as a delta on top of S4.

| # | Bug class / root cause | Fix | Sibling sweep |
|---|---|---|---|
| F1 P1 | **False give-up.** `deadline_exceeded` came only from clock-driven changes. An endpoint whose in-flight request may complete at any moment was ignored. | `_usable_from(endpoint)` gives the earliest time it can be chosen, assuming its in-flight requests complete: `max(now, cooldown_until)`, or the reading's expiry if a fresh reading does not admit then. `deadline_exceeded` holds iff the minimum of these is >= the deadline (exclusive). This is exact both ways: a cooling endpoint whose fresh refusal outlives the cooldown no longer gives false hope either. | All four `DispatchChoice` returns: a chosen candidate or probe gives `False`. `now >= deadline` gives `True` (the deadline is exclusive). Both no-endpoint returns now use `_usable_from`. |
| F2 P1 | **Unit mismatch across functions.** Admission charged one budget per member, but every worker process got a full `budget / total` fraction. | **Choice (PM review item):** `gpu_vram_budget_bytes` and `gpu_reserve_bytes` apply to each worker process. `need_bytes = workers_per_gpu * (budget + reserve)`, `allocator_fraction` is per process, and `admit_free` is checked at each worker start. Stated in the `ResourceSettings` and module docstrings and in the design note (`docs/note/R3-service-resources-audit.md`, the YAML block, refusals 3 and 10, the `cap` obligations, host admission, Q3). This is conservative for in-process multi-worker services: it may refuse a set that fits, never admit one that cannot. Rejected alternative: per service on that GPU (`allocator_fraction` would need `/ workers` and could not bound one process). | The three byte functions share one definition; a property ties them together. `claim_from_resources` copies per-worker values unchanged. No other caller in the tree (grep). |
| F3 P2 | **Derived flag from the wrong rule.** `queue_free == 0` was true by construction for an unqueued service. | `saturated == (requests_free == 0 or (queue_limit > 0 and queue_free == 0))`. | OCR producer `ocr_service.py:113` (read-only branch) uses the old formula, but its `max_queue_depth >= 1`, so the two agree there. Flag at merge. `_load_key` uses `queue_free` only as a tie-break. |
| F4 P2 | **Unchecked Literal in a plain dataclass.** | `GpuBudgetClaim` refuses an unknown `share`. | `Replication` had the same class: it now refuses a non-bool `replicable` and unknown store names. `EndpointState`: no Literal. `next_attempt` and `choose_endpoint` already check theirs. |
| F5 P2 | **Undocumented wait contract.** | `DispatchChoice` documents three cases. If no endpoint is returned and the deadline is not exceeded, then `now < retry_at <= deadline`: wait until then or until an in-flight completion, then choose again. This is never None and never zero, so there is no busy loop. | n/a |
| F6 P3 | **Oracles copied the implementation.** | The dispatch property uses an independent oracle with varied deadlines (10 offsets). Brute-force choice is checked at every eligibility or freshness flip before the deadline, with in-flight work completed. `deadline_exceeded` is asserted. The signals oracle states "takes one more" from raw counters. The admission oracle expands each worker process. New property: static admission, `admit_free` and `allocator_fraction` agree. | n/a |

**Checks** (run on the final bytes, through `test_slot`; origin check first):
- `test_{resource_admission,service_dispatch,service_signals,store_instance,config_key_effect}.py` (`-n 2`): 290 passed, 1 skipped (Windows replaced-file case).
- The two test files edited after mutants (`test_service_dispatch.py`, `test_service_signals.py`): 117 passed.
- `--hypothesis-profile=explore` on the 6 changed properties: 6 passed.
- `ruff format --check`: `7 files already formatted`. `ruff check`: `All checks passed!`. `flake8`: rc 0.
- `mypy` on the 4 changed `src` modules: no errors. Tests are outside the project's mypy `files`; I fixed the two errors in new test lines, and the other test hints predate this change.

**Mutants** (scratch copy, focused tests): 10 of 10 killed.
- F1-a: the fresh-refusal branch removed.
- F1-b: `< deadline` changed to `<=`. It survived the first run (no deterministic boundary case). I added boundary asserts; the replay killed it.
- F1-c: the original `if in_time` restored.
- F1-d: cooldown ignored.
- F5: `default=None`.
- F3: the old saturated rule.
- F2-a: the old `budget + workers * reserve`.
- F2-b: `admit_free` drops the reserve.
- F4: the share check removed.
- F4 sibling: the `Replication` check removed.

**Configuration audit delta:**
- No new keys.
- `gpu_vram_budget_bytes` and `gpu_reserve_bytes` change meaning to per worker process. No committed profile carries a `resources` block yet (B1), so no values change.
- New literals: none.

**For the PM:**
- (a) Review the F2 meaning choice.
- (b) The new `ResourceSettings` docstring breaks byte identity with the OCR branch's copy of `resource_settings.py` (`4db16e03`). Reconcile at merge: take this version.
- (c) OCR `saturated` formula (F3 row).

**not_run:**
- Full suite (worktree rule).
- Earlier S4 mutants (targets unchanged).
- Docs beyond the design note (deferred to acceptance, decision 113).

### Fix round 2 (S4 reviews)

Brief: PM fix round B0+S0+S4 (Opus `tasks/R3_SERVICE_RESOURCES_S4_REVIEW.md` F1-F10, Gemini `.tmp/pm-state/svcres-s4-rev-g.md` P1/P2), new implementer; Step 0 of the task stands (approved), this round follows the brief's deduplicated list. Stop after it.

**Result:** all findings fixed in one attempt. Each regression test below fails on `b19684c3`, shown by the mutant that restores the old line, or by the old signature.

| # | Bug class / root cause | Fix | Sibling sweep | Regression test (`tests/unit/...`) |
|---|---|---|---|---|
| F1 P2 | **Cached capability outlives its revocation.** The seams checked `self._instance is None`, and a released hold is still present. | `ensure_store_instance(hold, path)` re-takes the lock unless `hold.held`. `held` = finalizer alive **and** key in the registry. Used at the only two `recover_interrupted` callers in `src`/`scripts` (generation `start`, correction `recover`), every time. | (1) Correction `close()` returned its cached close task, so a hold re-taken after a close was never released. It now releases after the drain on every call. (2) `_REGISTRY_LOCK` was a plain `Lock`; a GC-run finalizer re-enters `_release` on the same thread (deadlock). Now an `RLock`, and the share is counted before anything allocates. Generation `aclose` re-runs fully each call (already releases). | `test_store_instance.py`: `test_a_restarted_generation_service_is_refused_...`, `test_a_restarted_correction_dispatcher_is_refused_...` (covers sibling 1), `test_ensure_store_instance_keeps_a_valid_hold_...`, `test_a_collection_inside_the_registry_lock_cannot_deadlock` |
| F2 P2 | **Earliest-usable time ignored the next poll.** A fresh refusal counted until its expiry. | `_usable_from`: a fresh refusal holds until `read_at + min(capacity_poll_seconds, ttl)`. New required argument `choose_endpoint(capacity_poll_seconds=...)`, validated positive and finite. The `DispatchChoice` wake-up list adds "a new `/ready` reading arrives". | All refusal kinds: saturated, not ready, slots used by local sends (parametrized). A poll longer than the TTL is capped at expiry. The oracle models an admitting reading from `read_at + POLL` and checks that instant. | `test_service_dispatch.py`: `test_a_fresh_refusal_can_be_replaced_at_the_next_poll` (Opus input: 100.5 / 103 / ttl 6 / poll 2), `..._holds_until_its_poll_or_expiry`, oracle property |
| F3 P2 | **Denylist where an allowlist was required.** | `_LOCAL_LINUX_FILESYSTEMS` (safety-bound) = btrfs, ext2, ext3, ext4, f2fs, overlay, tmpfs, xfs, zfs. Source: proc_pid_mountinfo(5) `type[.subtype]`, i.e. the `file_system_type.name` each driver registers. Every other type is refused by name. | `fuseblk` excluded (fail closed). Case-variant and suffixed names are refused. The allowlist shares no type with `_NETWORK_FILESYSTEMS` (tested). | `test_a_store_on_any_type_outside_the_local_allowlist_is_refused` (rclone, s3fs, juicefs, ceph-fuse, gcsfuse, sshfs, fuse, fuseblk, virtiofs, 9p, vboxsf, lustre, unknown, `EXT4`, `ext4.x`), `test_every_allowlisted_local_type_is_admitted` |
| F4 P2 | **Static admission and the free-memory check counted different residents.** Idle `allocator_zero` members keep CUDA contexts. | `GpuBudgetClaim.idle_residency` (`none`, `context`, `model`; required and validated). `claim_from_resources` derives it: warm = model, `allocator_zero` = context, `process_exit` = none. Each `time_shared` phase and the `budgeted` phase include the other members' idle bytes. **Premise reasoned, GPU round to measure** (context size per process). | The budgeted phase has the same class (fixed). An unknown residency is refused like an unknown share. A warm member is charged its full need while idle (conservative). | `test_time_shared_admission_counts_idle_members_cuda_contexts` (Opus input 8 GiB, 7+1 / 6+1), `test_budgeted_phase_counts_idle_time_shared_contexts`, `test_idle_residency_follows_lifecycle_...`, new agreement property with `admit_free`, oracle with idle residents |
| F5 P3 | Schema stricter than the design note. | `HealthBody`: `service`/`protocol_version` optional on 503, required on 200; `reason` iff unavailable; `wire()` omits absent keys. | n/a | `test_health_body_accepts_the_design_note_bodies` |
| F6 P3 | **Unbounded re-send of a possibly-run call.** | `next_attempt`: idempotent `pure_compute` after one ambiguous attempt gives `resend_other_endpoint`; two ambiguous attempts give `stop_unknown_outcome`. `not_sent`/`refused_before_start` do not use up the re-send. | The invariants property adds: at most one ambiguous for any re-send; `resend_other_endpoint` only for idempotent `pure_compute`; never `resend_any_endpoint` after ambiguity. | `test_idempotent_pure_compute_resends_a_possibly_run_call_at_most_once`, property |
| F7 P3 | Three wordings of one rule. | One wording ("per worker process; a member needs `workers_per_gpu * (budget + reserve)`") in the task file step 3, the audit note and the `resource_admission.py` docstring. | n/a | n/a (docs) |
| F8 P3 | **Release left to GC on a failed start; asymmetric close policy.** | Both lifespans close the service when startup fails. Generation `aclose` releases in `finally` after the drain, like correction. | Both services checked. | `test_a_failed_generation_startup_releases_the_lock`, `test_a_failed_correction_startup_releases_the_lock`, `test_a_failed_stage_close_still_releases_the_generation_lock` |
| F9 P3 | Mutant R1 had no killer. | n/a | n/a | `test_the_lock_is_taken_again_after_the_last_release_in_one_process` |
| F10 P3 | **Wrong base for the fraction.** PyTorch multiplies by the device's own total: torch 2.14.0 `torch/cuda/memory.py` "Allowed memory equals total_memory * fraction". | `allocator_fraction(..., *, device_total_bytes: int \| None)`: the device total where known, else the profile total. Validated; budget plus reserve must fit the base. Docstring states it. | Audit note `cap` obligations updated. | `test_allocator_fraction_uses_the_device_total_where_known` |
| Gemini P1 (P3) | Symlinked database path locked beside the link. | `hold_store_instance` resolves the full database path; the lock goes beside the target. Hard links cannot be detected (docstring). | Directory symlinks were already resolved. | `test_the_lock_sits_next_to_the_resolved_database_path` (real symlink, or a `resolve` double on WinError 1314) |
| Gemini P2 A (P3) | The prefix was stripped before the Win32 call. | `\\?\` kept for `GetVolumePathNameW`; separators normalised. | n/a | `test_windows_store_volume_must_be_local` (sees the prefix), real >260-char path lookup in `test_the_real_windows_volume_...` |
| Gemini P2 B | Refuted; pinned. | n/a | `//?/UNC/...` and `\\.\UNC\...` too. | `test_windows_network_share_is_refused_without_a_volume_lookup` (`\\?\UNC/server/share`) |

**Checks** (final bytes, through `test_slot`; origin check: `image_correction` from the worktree `src`, Python 3.12.10):
- 4 changed test files (`-n 2`): 318 passed, 1 skipped (Windows replaced-file case). After later test-only edits, `test_service_dispatch.py` and `test_store_instance.py` passed again: 173 passed, 1 skipped.
- Seam files `test_automatic_recovery_and_stops`, `test_correction_jobs_api`, `test_generation_{jobs_api,http_client,pipeline,pipeline_failures,pipeline_runtime,pipeline_wiring,resume_pipeline}`, `test_r3_e2e_generation_http`: 472 passed.
- `--hypothesis-profile=explore` on the 6 changed properties: 6 passed.
- `ruff format --check`: `11 files already formatted`. `ruff check`: `All checks passed!`. `flake8`: rc 0.
- `mypy --platform win32` and `--platform linux`: no errors in the 7 changed `src` modules. In the changed tests, the only errors are `import-not-found` for the bare `test_correction_runtime` / `test_generation_jobs_api` imports (the same convention as `test_correction_jobs_api.py`; tests are outside mypy `files`). I fixed the three older `Literal` hints in `test_service_dispatch.py`.

**Mutants** (scratch copy, focused tests, sequential): 10 of 10 killed.
- M1: `ensure` trusts a present hold.
- M2: the denylist.
- M3: refusal held until expiry.
- M4: a second possibly-run re-send.
- M5: a phase without idle residents.
- M6: the profile-total base.
- M7: the correction lifespan without close.
- M8: generation releases only on a clean close.
- M9: the second correction close keeps its hold.
- M10: prefix stripped.
- Not run: `RLock` to `Lock`. It would hang the worker, and its test is guarded by a join timeout.

**Configuration audit delta:**
- New argument `choose_endpoint(capacity_poll_seconds)`. This is the future `dispatch.capacity_poll_seconds` profile key (scaling note; wired in S3). Required, no default, positive finite.
- `idle_residency` is derived from `lifecycle`, not a key.
- `allocator_fraction(device_total_bytes)` is runtime-read (`get_device_properties`), not a key.
- Literals: `_LOCAL_LINUX_FILESYSTEMS` is safety-bound (cited above); `"service-signals/1"` in `HealthBody` is protocol-bound.

**PM decisions pending:**
- (a) A warm member is charged its full need while idle.
- (b) `fuseblk` (ntfs-3g, exfat-fuse) is refused; overlay and tmpfs are admitted.
- (c) The `HealthBody.wire()` producer helper.
- (d) Correction `close()` releases a hold re-taken after an earlier close (sibling fix).

**not_run:**
- Linux-only paths: real mountinfo and `flock` (Ubuntu CI).
- GPU measurement of the idle context size (F4 premise).
- Full suite (worktree rule).
- Earlier mutants (their targets are unchanged).

### Fix round 3 (delta review)

Brief: PM fix round 3 of the cap (decision 336) on the delta review `tasks/R3_SERVICE_RESOURCES_S4_DELTA_REVIEW.md` (RETURN, N1 P2; N2, N3 P3). The PM verifies the delta itself.

**Result:** N1, N2 and N3 are fixed.
- PM decision (d) of round 2 is withdrawn: the round-2 `close()` release caused N1.
- The S3 obligation for `capacity_poll_seconds` is recorded in the S3 row of the step-3 plan. No code changed for it.

| # | Bug class / root cause | Fix | Sibling sweep | Regression test (`tests/unit/test_store_instance.py`) |
|---|---|---|---|---|
| N1 P2 | **Capability released by a stale completion signal.** The lock's lifetime followed the cached first close task. A closed dispatcher still recovered and started tasks. | The correction dispatcher is single-use. `_require_open_locked()` refuses with `CorrectionRuntimeAdmissionError("correction dispatcher is closing")` once `_closing` is set or `_close_task` exists. It is checked under `_lock` before `ensure_store_instance` in `recover()`. `close()` is the single cached drain again; the round-2 `finally` release is removed. | Every entry that writes the store or starts a task now calls the same check: `_submit`, `authorize_candidates` and `review_candidate` REJECT (through `_require_capacity_locked`); `review_candidate` ACCEPT; `cancel`, which would start an interrupt task outside the drain. The pending-successor start already checked `_closing`. A `_close_task` covers a recovery queued on `_lock` ahead of the drain. Generation, same sequence: the restart recovers under the re-taken lock but starts no runner. `_closing` stays set, so submit is refused, and the interrupted job is not resumed because it is still in `_runs`. The second `aclose` releases with 0 live runners (confirmed by a test; no source change). | `test_a_recovery_after_close_starts_no_job_and_the_lock_never_outlives_one` (the reviewer's sequence; fails on `28440724`, mutant M9); `test_a_recovery_queued_ahead_of_the_close_drain_is_refused`; `test_a_closed_correction_dispatcher_refuses_every_store_write_and_task_start` (cancel, accept, reject, authorize); `test_a_closed_correction_dispatcher_never_recovers_or_locks_again` (replaces round 2's `test_a_restarted_correction_dispatcher_is_refused_...`); `test_a_restarted_generation_service_releases_the_lock_only_after_its_runners` |
| N2 P3 | The ordering that makes the `RLock` safe had no test. | No source change. | n/a | `test_a_collection_while_a_new_share_is_taken_keeps_the_lock`: automatic GC is disabled, and the dropped hold sits in a reference cycle. The patched `__init__` collects first (the reviewer's probe; kills R1 as M6). |
| N3 P3 | **A reused hold skipped the replaced-file check** that every new share makes. | `StoreInstanceHold` keeps its `lock_path`. `ensure_store_instance` reuses a hold only through `_reusable()`. `_reusable()` checks, under the registry lock: the hold is still held, and `gpu_lease._same_file(descriptor, lock_path)`; a replaced file raises `ServiceInstanceConflictError("... replaced")`. | Reuse still requires this hold's own share, not merely a registered key (M8). | `test_a_kept_hold_on_a_replaced_lock_file_is_refused` (a real replacement; Linux CI, skipped on Windows); `test_a_kept_hold_is_checked_against_its_lock_file` (a `_same_file` double, all platforms); `test_a_released_hold_is_not_reused_while_another_holder_keeps_the_lock` |

**Checks** (final bytes, through `test_slot`; origin is `image_correction` from the worktree `src`):
- Run once, `-n 2`: `test_store_instance.py` plus the correction seam files that recover or close a dispatcher (`test_correction_jobs_api`, `test_automatic_{mint,dispatch,p3_lifecycle,recovery_and_stops}`, `test_correction_in_process_submit`, `test_relation_envelope`). Result: 456 passed, 2 skipped (the Windows replaced-file cases).
- `ruff format --check`: `3 files already formatted`.
- `ruff check`: `All checks passed!`.
- `flake8`: rc 0.
- `mypy --platform win32` and `--platform linux`: no errors in the two changed `src` modules. The test file has only the two existing bare-import `import-not-found` notices.

**Mutants** (scratch copy, focused tests, sequential; `.tmp/r3-service-resources/mutants-round3.txt`): 9 of 9 killed.
- M1: `recover` without the open check.
- M2: the check ignores a requested close.
- M3: `cancel` without the check.
- M4: ACCEPT review without the check.
- M5: the capacity check without it.
- M6: the share is counted after allocation (reviewer R1).
- M7: reuse skips `_same_file`.
- M8: reuse needs only a registered key.
- M9: the whole `28440724` `correction_jobs_api.py`.

**Configuration audit delta:** none. No key, default or literal was added. The new error message is protocol text.

**not_run:**
- The real replaced-file test (Linux CI).
- The full suite (worktree rule).
- Round-2 mutants (their targets are unchanged, except M9 of round 2, whose line is removed).
- Hypothesis: no grammar or parser changed.

## Batch 3: B1 (brief 2026-10-15, Sonnet 5.5; Step 0 of the task stands; user words 373: "OK nha nhưng cần check kỹ nha")

Scope: DINO and embedding onto `resources`; standalone `embedding` section; knowledge in-process embedding test-only (364(3)); `knowledge.embedding` keys + example profiles migrated together; B1 ceilings removed; old keys refused by name. Stop after B1.

### B1 findings (inspection, worktree head `a0b43de8`)

- Old resource keys to replace:
  - DINO (`config.py:4964` `DinoSettings`): `device_ids` ("cpu"/"cuda:N" strings), `worker_count`, `cpu_threads`, `max_ram_bytes`, `max_vram_bytes_per_worker` (one value for all GPUs), `gpu_sharing`. Semantics in `dino_settings.py` (device/worker/CPU/VRAM rules, `admission_ram_bytes`, `activation_bytes` vs budget), `dino_backend.py:195-290,357-420` (lease via `GpuLeaseManager(GpuLeasePolicy("host_lease",...))`, allocator fraction `budget/total`, mem_get_info check, peak check, allocated==0 release proof), `dino_capacity.py`, `dino_service.py`, `dino_smoke.py`, `dino_artifacts.py:42`.
  - Embedding (`config.py:4573` `KnowledgeEmbeddingSettings`, managed branch): `device_ids` ("CUDAn"/"cuda:n"), `worker_count`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `unload_when_idle` (must be true), `idle_timeout_seconds` (all committed profiles 0.0), `gpu_sharing`; no `cpu_threads` today. Runtime model `managed_embeddings.py:84-135` `ManagedEmbeddingSettings` (device_ids unique, `worker_count == len(device_ids)`, `le=64/600/60` ceilings); backends `qwen_embedding_backend.py:568-612` (`_admit_resources`, `_max_memory`), `embedding_gemma2_backend.py`; assembly `knowledge_runtime.py:139-215`; service `embedding_server.py:530-655` (`compose/serve_managed_embedding_service` read the whole `knowledge` block through `assemble_knowledge_runtime_settings`); `knowledge_server.py:182-189,315-321` hosts it in process; `gpu_lease.py:800` `leased_embedding_backend_factory`; `host_service_set.py:126`.
- `config.py` sites touched by the embedding move: `STANDALONE_SECTIONS["embedding"] = {"knowledge"}` (7186), `validate_standalone_roles` (8990-8997), loopback listener (8493-8496), `_gpu_sharing_settings` (9080), ports (9333-9337), key-file owners (9387-9415), managed GPU sections (9722), component paths (10272-10293), credentials (10576-10596), `KnowledgeSettings.validate_cross_component_limits` (5262-5348). Others: `cli.py:663,1735`, `owned_service_diagnostics.py:172`, `b3_cluster_smoke.py:1119,1268,1344`, `wp8_evaluation.py:846`, `embedding_live_smoke.py`, `managed_service_server.py:156,194,635`.
- All 20 committed full profiles and the 4 embedding service examples use `provider: managed_local` with `idle_timeout_seconds: 0.0`; `knowledge.example.yaml` and `external-knowledge.example.yaml` use `openai_embeddings`. DINO examples: `configs/services/dino{,-h200,-dev-8gb}.example.yaml`.
- Structural limits:
  - DINO and embedding run exactly one worker per device slot. The lease is one exclusive OS lock per GPU index and the allocator baseline (`memory_allocated == 0`) is per device, so two workers on one GPU would deadlock or fail the baseline.
  - `worker_count == len(device_ids)` is enforced in both runtimes.
  - The embedding release proof today is lease release only (audit table), not `allocator_zero`.

### B1 design decisions (conservative, reversible; PM decision pending user review)

1. **Lease location block.** `lease_directory`, `lease_timeout_seconds`, `host_service_set` are not part of `resources` (host profile = B2). Until B2 they live in a new block `gpu_lease` (same three keys, same names), required for `device: cuda`, null for `cpu`. `gpu_sharing.mode` is replaced by `resources.share` (`exclusive` = dedicated, `time_shared` = host_lease). A derived read-only view `gpu_sharing` (a `GpuSharingSettings`) keeps `gpu_lease.py`, `host_service_set.py` and `managed_service_server.py` unchanged. B2 deletes the block.
2. **`workers_per_gpu`.** Capability of DINO and embedding: exactly 1 (one worker per device; reasons above); other values refused by name. Admission still charges `workers_per_gpu x (budget + reserve)`; the 1/2-worker and boundary tests run on `claim_from_resources` / `admit_static` for each service's claim plus a 2-worker `ResourceSettings` copy (shared function), and the service refusal of 2 is tested.
3. **Lifecycle.** DINO: `on_drain` + `allocator_zero`. Embedding: `on_drain` only; `warm` refused (no approved warm-pool block; Q5); the old `idle_timeout_seconds` > 0 is no longer expressible (all profiles use 0.0). Embedding `release_proof`: see progress.
4. **Standalone `embedding` section** replaces the whole `knowledge` block in `service_profile: embedding` profiles; `knowledge.embedding` keeps the external client binding, plus the managed provider as a test-only path (knowledge-serve refuses `managed_local` unless a test seam allows it).
5. **Ceilings removed with the moved keys:** `worker_count le=64`, `device_ids max_length=64`, `cpu_threads le=128`, `idle_timeout_seconds le=600`; classification of the rest in the audit below.

### B1 Configuration impact

Required keys (no source default; override + refusal test each): `dino.resources.*`, `embedding.resources.*` (all `ResourceSettings` keys), `gpu_lease.{lease_directory, lease_timeout_seconds, host_service_set}` (cuda only); embedding standalone section keys. Removed and refused by name (no fallback): `dino.{device_ids, worker_count, cpu_threads, max_ram_bytes, max_vram_bytes_per_worker, gpu_sharing}`, `knowledge.embedding.{device_ids, worker_count, max_ram_bytes, max_vram_bytes_per_worker, unload_when_idle, idle_timeout_seconds, gpu_sharing}`. Hash scopes made stale (U11): listed in the B1 report.

### B1 progress (implementer)

(entries added below as steps finish)

- Step 1 done: `config.py` gains `GpuLeaseSettings`, `gpu_sharing_view`, `validate_resource_lease`, `refuse_removed_resource_keys`; `DinoSettings` moved to `resources` + `gpu_lease` (derived read-only `device_ids`, `worker_count`, `cpu_threads`, `max_ram_bytes`, `gpu_sharing`, `vram_budget_bytes(device)`); `dino_settings.py` capability tables; `dino_backend.py` uses `allocator_fraction`/`admit_free` with per-GPU budgets; 3 DINO example profiles migrated.
- PM decision pending user review: `GpuSharingSettings` (`le=3600`) and `GpuLeasePolicy` (`<= 3600`) are shared with unmigrated services and gpu-lease/2 (U10, B2), so they stay untouched; the new `gpu_lease.lease_timeout_seconds` key has no ceiling of its own, but the derived gpu-lease/2 view still refuses > 3600 s (`protocol-bound` until B2).
- Step 2 done (DINO tests): new `tests/support/resource_profiles.py` (`resource_block`, `lease_block`, `gpu_resource_overrides`); `test_dino_service.py`, `test_dino_artifacts_backend.py`, `test_dino_fix_round.py`, `test_dino_followup.py` migrated (225+157 tests green); new `tests/unit/test_dino_resources.py` (per-GPU fraction, free >= budget+reserve at equality/one byte under, budget+reserve vs device total at equality/one byte over); `test_dino_service.py` gained capability refusals, lease/cpu refusals and the old-key-by-name test.
- Process note (disclose in report): steps 1-2 edited tracked files through python scripts under `.tmp/` (CRLF slip fixed with `eol_check --fix`); from here on tracked files change only through Edit/Write.
- Embedding plan (next): `ManagedEmbeddingSettings` takes `resources: ResourceSettings` + `gpu_lease` (derived `device_ids`, `worker_count`, `max_ram_bytes`, per-device `vram_budget_bytes(device)`); `KnowledgeEmbeddingSettings` managed branch gets `resources`/`gpu_lease` and refuses the old keys by name; standalone `embedding` section (`EmbeddingServiceSettings` + `api`), `STANDALONE_SECTIONS["embedding"]={"embedding"}`; `embed-serve` assembles from it; knowledge-serve refuses `managed_local`; embedding capability: `cap none` (HF `max_memory` placement + sizing check, no allocator cap), `allocator_zero` proof implemented in backend close; `cpu_threads` made effective via `torch.set_num_threads`.
- PM decision pending user review: DINO CPU block takes `release_proof: process_exit` (no GPU memory to prove, claim is inert); `gpu_reserve_bytes` in the DINO examples is 1 GiB (audit example), so a worker needs `budget + 1 GiB` free (366), one more GiB than before.

- Step 3 done (embedding src, no tests run yet): `embedding_resources.py` (capability tables cuda `none/exclusive|time_shared/on_drain/allocator_zero`, cpu `none/exclusive/on_drain/process_exit`; `allocator_is_zero`, `embedding_vram_budget_bytes`, workers==1); `ManagedEmbeddingSettings` takes `resources` (derived `device_ids`, `worker_count`, `max_ram_bytes`, `idle_timeout_seconds`, `vram_budget_bytes(device)`; ceilings `idle_ram_tolerance le 1GiB` and `resource_probe_timeout le 60` removed); both backends admit `budget+reserve` free (`admit_free`), size `max_memory` per device, call `torch.set_num_threads(resources.cpu_threads)`, and their close now fails `managed_embedding_cleanup_failed` unless `memory_allocated == 0` (`allocator_zero`); `KnowledgeEmbeddingSettings` swaps 7 keys for `resources` + `gpu_lease` (old keys refused by name; derived `device_ids`/`worker_count`/`max_ram_bytes`/`gpu_sharing`/`cuda_device_indices`); new `EmbeddingServiceSettings{engine, api}` + `RuntimeSettings.embedding` + `STANDALONE_SECTIONS["embedding"]={"embedding"}`, loopback listener, ports, key owners, GPU sections, component paths (`embedding_snapshot/cache/temp`), `served_embedding_binding()`; `knowledge_runtime.build_managed_embedding_settings` / `assemble_embedding_service_settings`; `embedding_server` assembles from the section; `knowledge-serve` refuses `managed_local` unless a test injects `managed_embedding_backend_factory` (`IN_PROCESS_EMBEDDING_REFUSAL`); `gpu_lease`, `host_service_set`, `cli`, `owned_service_diagnostics`, `b3_cluster_smoke` follow the new section.
- PM decision pending user review: the knowledge in-process refusal keeps `knowledge.embedding.provider: managed_local` loadable (profiles, tests) but `knowledge-serve` raises for it unless a test factory is injected; the 11 full profiles that still describe a managed knowledge embedding are therefore not servable by knowledge-serve until the PM splits them into an `embedding` profile plus an external binding. Knowledge cross-component image-limit checks (embedding image bounds vs knowledge import limits) no longer apply to the standalone service (it has no import limits).
- Profiles done: the 4 `configs/services/embedding*.example.yaml` are standalone `embedding:` sections (gemma2 is `time_shared`, lease timeout 30.0, budget 3 GiB; the rest `exclusive`, budget 6 GiB, reserve 1 GiB, `gpu_lease` host set); 10 full profiles with `managed_local` knowledge embedding (dev, linux-h200, 3 external-*, 4 r1-*, 2 evaluation/r3-gen-8gb*) carry `resources` (time_shared, gpu 0, 6 GiB + 1 GiB reserve, on_drain, allocator_zero) + `gpu_lease` (timeout 30.0); `knowledge.example` and `external-knowledge` carry `resources: null`, `gpu_lease: null`. All tracked profiles load (`load_runtime_settings` / `load_service_settings`); the case and rubric YAMLs that fail on `policy.preservation_mode` and `wp8.example` (legacy root generation) are not profiles and fail the same way without B1.
- PM decision pending user review: embedding capability tables accept `unload: warm` (cuda and cpu) as well as `on_drain`, because the scheduler already honours a nonzero idle timeout and tests exercise it; committed profiles use `on_drain` (idle null). `ManagedEmbeddingSettings` now runs the full `validate_embedding_resources` (capabilities, not only workers==1). The old cpu-with-VRAM-budget `managed_embedding_vram_invalid` code is gone (a cpu block cannot carry budgets), so its two test cases were dropped.
- Tests done so far: `test_managed_embeddings` (28 pass), `test_qwen_embedding_backend` (new: allocator_zero close failures x4, budget+reserve boundary x5, per-device budget/max_memory, cpu_threads effect), `test_qwen_embedding_artifacts` builder; helper `embedding_resource_block` in `tests/support/resource_profiles.py`.
- Test work still open (progress at ~170K ctx): `test_embedding_gemma2_config.py` must move from `knowledge.embedding` payloads to `embedding.engine`/`api` (use `assemble_embedding_service_settings`; keep external-binding tests on KNOWLEDGE_EXAMPLE; add resources override/refusal rows, old-key-by-name refusal, in-process refusal built from dev.yaml); then `test_embedding_gemma2_backend/_runtime/_artifacts`, `test_embedding_server*`, `test_embedding_live_smoke`, `test_wp12_service_profiles`, `test_gpu_lease`, `test_knowledge_server`, `test_knowledge_runtime`, `tests/config_factories.py`, host-set/b3 tests; new `test_embedding_resources.py` (override + refusal per key) and shared admission test (1/2 workers, fits-only-with-1, mixed share, equality/one-byte-over) for DINO + embedding; config-effect allowlist; docs; mutants; audit; U11; local-profile list.
- Embedding tests migrated and green: `test_embedding_gemma2_config` (120), `_backend` (61, new allocator-zero rows), `_artifacts`, `test_qwen_embedding_artifacts`, `test_embedding_server` (21), `_server_gemma2`, `_legacy_wire` (golden digests unchanged), `_live_smoke` (11). New shared `tests/support/embedding_service_profile.py` builds a standalone `embedding` payload from the dev engine. Src: `embedding_live_smoke` and `cli` (`_embedding_bootstrap`, live-smoke precision init) now assemble from the `embedding` section. The old "listener port shares one bind with another listener" row is gone (a standalone section has no second listener). `test_embedding_gemma2_runtime` skips in the main venv (needs transformers 5.19.0), migrated but `not_run`.
- Progress at ~171K ctx (second segment): ran `test_wp12_service_profiles`, `test_gpu_lease`, `test_knowledge_server`, `test_knowledge_runtime`, `test_b3_cluster_smoke`, `test_b3_tls_qualifier`, `test_multi_owner_cleanup` once: 55 failures, all stale test shapes (b3 smoke reads `raw["knowledge"]["embedding"]`/`device_ids`/`gpu_sharing`/`knowledge.embedding_service` instead of `raw["embedding"]["engine"|"api"]`, `resources`, `gpu_lease`). b3 smoke tests are being migrated (helper `_move_embedding_to_gpu` re-keys the per-GPU budget when a test moves the engine); src `b3_cluster_smoke` already follows the section. Still open after b3: `test_wp12_service_profiles[embedding]`, `test_knowledge_server` (4), `test_knowledge_runtime` (1), `test_b3_tls_qualifier` (2 mutation-kill rows), then the new tests (`test_embedding_resources.py`, shared admission file), config-effect allowlist, lints/mypy, mutants, docs, audit, U11, local profiles.
- Progress (third segment, ~175K ctx): stale tests migrated and green: `test_wp12_service_profiles`, `test_knowledge_runtime` (64), `test_knowledge_server` (15; every dev.yaml composition injects the never-loading `_never_loaded` factory; `serve_curator_service` gained the same test-only `managed_embedding_backend_factory` kwarg, the refusal still fires without it, new refusal test), `test_config_r1_edges` (98), `test_config_effect_gates`, `test_config_key_effect` (24; allowlist: `resource_admission`/`resource_settings` left REVIEWED_UNREACHABLE, 3 gpu_sharing DERIVATIONS added, `KnowledgeEmbeddingSettings.unload_when_idle` row replaced by `KnowledgeSettings.embedding_service` known-defect row + findings-note row). Earlier ran (green): config*, gpu_lease*, multi_owner_cleanup, resource_*, managed_*.
- PM decision pending user review: `knowledge.embedding_service` (listener block inside `knowledge`) is now read by no served path (embed-serve reads the standalone `embedding.api`); kept in the 12 full profiles because it still carries the cross-component validators; listed as `known-defect:R3-CONFIG-EFFECT-FOLLOWUP`; PM decides whether B3 deletes it with the profile split.
- New test files written, not yet run: `tests/unit/test_embedding_resources.py` (override + refusal per key, old keys by name, EmbeddingServiceSettings validators, helpers), `tests/unit/test_service_resource_admission.py` (decision 373: 1/2/3 workers, fits-only-with-1, mixed shares incl. direct budgeted claims, equality/one byte over, admit_free, DINO + embedding claims and 2-worker refusal).
- Fourth segment: the two new files pass (93 tests after fixing two wrong expectations in my own test: a message regex and `gpu_ids` must be ascending). Broad delta set found stale shapes, now fixed: `test_embedding_role_header` (standalone payload/resolved helpers), `test_knowledge_auto_bundle_service` (injected never-loading factory), two profile-count floors lowered (`test_knowledge_auto_bundle_inputs` 14 -> 13, `test_knowledge_text_projection` 15 -> 11) because the 4 standalone embedding examples no longer carry a `knowledge` section, `test_b3_best_effort` (lifecycle instead of `idle_timeout_seconds`), and `test_evidence_hash_scopes` (see the manifest entry below).
- Evidence manifests: `config.py` now imports `embedding_resources`, `resource_settings`, `resource_admission` (and through them `service_signals`, `store_instance`), so the import closure of every top scope grew by those 5 modules. Added to `IMPLEMENTATION_FILES` of `flux2_private_http`, `gemini_reference_smoke`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` and `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (capacity-one and global-edit derive from it). This changes `implementation_sha256` of those reports (U11 list).
- Pre-existing, not B1: `test_b3_response_boundary::test_typed_shapes_equal_the_services_own_dataclasses_and_snapshots` fails because `EditorServiceConfig` has a `warm` field that `images_edit_qualification._INFO_CAPACITY_SPEC` lacks; neither file is changed by B1 (`git diff` empty for both), so it comes from the base commit (warm-pool batch). Reported, not fixed here.
- Final broad run (fifth segment; chunks of at most 2 workers, per-chunk basetemp because a shared basetemp collides on Windows `rm_rf`): dino/embedding/knowledge chunk 100% with no failure; `test_b3_*`, `wp12`, `evidence_hash_scopes`, `json_depth`, `r3_gen_8gb`, `auto_reference_*`, `verifier_select`, `vlm_selection*`, `config*`, `gpu_lease*`, `multi_owner_cleanup` failed only on (a) the pre-existing `test_b3_response_boundary` row and (b) the nine pinned profile digests of `test_auto_reference_off_golden`, re-pinned with that test's own procedure (header comment lists the nine old prefixes; gate-byte pins unchanged and green). `image_generation*`/`generation*`/`cli` chunk: `test_cli` had four stale tests (embedding-bootstrap/live-smoke read dev.yaml, which has no `embedding` section; knowledge-serve now refuses the in-process embedding before the trusted-gateway check) — fixed: they use `configs/services/embedding.example.yaml` (download variant hands resolved settings to the CLI loader), the gateway test injects the never-loading factory, and a new test pins the in-process refusal (`knowledge_service_setup`); `test_cli` 31 pass. Four `test_smoke_*` rows (`test_image_generation`, `test_image_generation_fix_round`) fail with `AttributeError: preflight_profile` in `scripts/qwen21_generation_smoke.py:44`; neither the script nor the tests are changed by B1 (`git diff a0b43de8` empty), so they are pre-existing at the base commit (decision 337 preflight); reported, not fixed.
- Final lint on the 54 changed `.py` files: `ruff check` -> `All checks passed!`; `ruff format --check` -> `54 files already formatted`; `flake8` -> no output; `mypy --platform win32 src` and `--platform linux src` -> `Success: no issues found in 307 source files`; `eol_check` -> `clean`. `test_slot.py` printed one `PermissionError` on slot-lock unlink after a run (Windows file race in the slot tool; the run itself had completed).

### B1 Configuration audit

Rows apply to `dino.resources` and `embedding.engine.resources` unless stated. Each row has an override test and a refusal test; DINO rows live in `test_dino_service.py` (`test_override_all_operational_settings`, `test_config_refusals`, capability and old-key refusals) and `test_dino_resources.py`; embedding rows in `test_embedding_resources.py`; admission in `test_service_resource_admission.py`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Device kind | `resources.device` | `cuda` or `cpu`; cpu forbids ids/budgets/reserve/lease | all DINO and embedding examples, 10 full profiles (cuda; the cpu form is covered by the tests only) | `test_a_cpu_block_has_one_cpu_slot_and_no_lease` / `test_an_invalid_resource_value_is_refused[device]`, `test_a_cpu_block_cannot_take_a_gpu_share_or_an_allocator_proof` | configurable |
| GPU ids (topology) | `resources.gpu_ids` | unique ascending non-negative ints, keys equal budget keys | same | `test_device_slots_follow_the_gpu_ids`, `test_devices_budgets_and_ram_reach_the_runtime_settings` / refusal rows `gpu_ids` | configurable |
| Workers per GPU | `resources.workers_per_gpu` | positive int, no ceiling; the service accepts exactly 1 | all examples (1) | admission charge x1/x2/x3 in `test_service_resource_admission` / `test_embedding_refuses_a_second_worker_per_gpu`, `test_dino_refuses_a_second_worker_per_gpu` | safety-bound (one OS lock and one allocator baseline per GPU; PM decision pending) |
| VRAM budget per GPU | `resources.gpu_vram_budget_bytes` | positive int per listed GPU | examples (embedding 6 GiB, gemma2 3 GiB; DINO 6 GiB, H200 two GPUs 64 GiB each) | reaches `vram_budget_bytes(device)`; boundary rows in `test_dino_resources`, `test_qwen_embedding_backend` / refusal rows `gpu_vram_budget_bytes` | configurable |
| VRAM reserve | `resources.gpu_reserve_bytes` | non-negative int, no ceiling | examples (1 GiB) | free >= budget + reserve at equality and one byte under (DINO, Qwen, Gemma backends, `admit_free` test) / refusal `gpu_reserve_bytes` | configurable |
| RAM budget | `resources.ram_budget_bytes` | positive int | examples (8 GiB) | reaches `max_ram_bytes` / refusal `ram_budget_bytes` | configurable |
| CPU threads | `resources.cpu_threads` | positive int; the `le=128` ceiling is gone | examples (2-4) | `test_cpu_threads_has_no_source_ceiling` (4096), `test_cpu_threads_from_resources_reach_the_runtime` in `test_qwen_embedding_backend` / refusal `cpu_threads` | configurable |
| Share mode | `resources.share` | `exclusive`, `time_shared`; `budgeted` refused until B2 | examples | lease mapping tests / refusals `share` | configurable |
| Cap | `resources.cap` | DINO cuda `allocator_fraction`; embedding `none` | examples | per-GPU fraction test / refusal `cap` | configurable |
| Unload and idle | `resources.lifecycle.unload`, `idle_timeout_seconds` | on_drain needs null; warm needs a positive value (DINO model); the `le=600` ceiling is gone; the embedding tables admit `on_drain` only (fix round 1 F1: `warm` refused, no warm-pool block) | examples (on_drain) | no source idle ceiling: the 7200 s row of the warm refusal test must fail with the warm message, not an idle bound; `test_on_drain_unloads_as_soon_as_the_queue_drains` / refusal rows incl. `test_a_warm_lifecycle_is_refused_until_a_warm_pool_block_exists`, `test_a_cpu_warm_lifecycle_is_refused_too`, `test_the_runtime_settings_refuse_a_warm_lifecycle_on_their_own` | configurable (embedding `warm`: refused) |
| Release proof | `resources.lifecycle.release_proof` | cuda `allocator_zero`; cpu `process_exit` | examples | `test_the_allocator_zero_proof_fails_closed`, backend close tests (x4 failures) / refusal `release_proof` | safety-bound proof, value chosen per capability table |
| Lease placement | `gpu_lease.{lease_directory, lease_timeout_seconds, host_service_set}` | cuda requires it, cpu forbids it, directory under `.tmp/`, exclusive needs host set + null timeout, time_shared needs finite timeout < deadline | examples | `test_the_lease_placement_reaches_the_gpu_sharing_view`, `test_exclusive_share_maps_to_a_dedicated_lease` / `test_an_invalid_lease_is_refused`, `test_each_missing_lease_key_is_refused`, `test_a_cpu_block_cannot_configure_a_lease` | configurable (stopgap; B2 deletes the block) |
| Standalone `embedding` section | `embedding.{engine, api}` | managed engine, enabled listener, admission <= scheduler concurrency, deadline >= inference deadline, body carries one max image | 4 `configs/services/embedding*.example.yaml` | `test_the_example_profiles_load_as_the_embedding_service_kind`, `test_the_service_kind_loader_accepts_the_example` / the 5 validator refusals, foreign section, missing section | configurable |
| Removed keys | embedding `device_ids, gpu_sharing, idle_timeout_seconds, max_ram_bytes, max_vram_bytes_per_worker, unload_when_idle, worker_count`; DINO list | refused by name with the replacement | none | n/a / `test_a_removed_key_is_refused_by_name_without_fallback` (7 rows), DINO old-key test, `test_config_r1_edges` | n/a (no fallback) |
| Knowledge in-process embedding | `knowledge-serve` / `serve_curator_service` | refuses a managed engine unless a test injects `managed_embedding_backend_factory` | `knowledge.example.yaml` (external) | `test_knowledge_serve_refuses_an_in_process_managed_embedding`, injected-factory compositions in `test_knowledge_server` | safety-bound (decision 364(3)) |
| Ceilings removed | `worker_count le=64`, `device_ids max_length=64`, `cpu_threads le=128`, `idle_timeout_seconds le=600`, `idle_ram_tolerance_bytes le 1 GiB`, `resource_probe_timeout_seconds le=60` | none left | n/a | no-ceiling tests above | removed |

Retained literals in the changed path:
- `GpuSharingSettings lease_timeout_seconds le=3600` (`config.py:638`) and `GpuLeasePolicy <= 3600`: **defect (B2 removes)**, as U10 lists (fix round 1 relabel; it was `protocol-bound`). They stay in B1 only because gpu-lease/2 and unmigrated services share them; the derived view therefore still refuses a `gpu_lease.lease_timeout_seconds` above 3600 s until B2.
- DINO `DinoSettings` ceilings (`config.py:5097-5128`; fix round 1 F3; no behaviour change in B1, each listed with its owner):

| Field | Ceiling | Class | Reason |
|---|---|---|---|
| `dimensions` | `le=1536` | artifact-bound | DINOv2/v3 hidden sizes top out at giant (1536); `dimensions` must equal the checkpoint's embedding width |
| `norm_epsilon` | `le=0.01` | safety-bound | an epsilon above 0.01 changes the L2-normalised vector materially (numerical-guard range) |
| `max_image_pixels` | `le=67_108_864` | safety-bound | decompression-bomb guard on decoded size (8192 x 8192) |
| `max_image_bytes` | `le=268_435_456` | safety-bound | request-body parser limit (256 MiB) |
| `max_patch_tokens` | `le=65_536` | safety-bound | bound on the patch-token tensor returned for `output_format: patch_tokens` |
| `max_batch_size` | `le=64` | defect | batch size is a deployment choice (memory and latency trade); owner: the batch that migrates DINO non-resource keys (not B1: the key is not in decision 364's list); PM decides |
| `batch_window_seconds` | `le=1.0` | defect | micro-batch wait is a deployment choice; same owner |
| `max_queue_depth` | `le=4096` | defect | backpressure depth is a deployment choice; same owner |
| `max_images_per_request` | `le=64` | defect | per-request admission is a deployment choice; same owner |
| `request_timeout_seconds` | `le=3600` | defect | deadline is a deployment choice; same owner |
| `close_timeout_seconds` | `le=3600` | defect | deadline is a deployment choice; same owner |

  The six `defect` rows have no endorsed ceiling today (the `le=` bounds are the only reason a committed profile cannot exceed them); every committed profile value is far below the bound, so no committed profile is affected. PM decision pending user review: remove them in the DINO follow-up batch with override + refusal tests.
- `ManagedEmbeddingSettings max_length_tokens le=32768`: **artifact-bound** (model context length).
- `workers_per_gpu == 1`, `allocated == 0`: **safety-bound** (above).
- **defect (residual, outside the B1 key list; PM decides the batch):** `ManagedEmbeddingSettings` / `KnowledgeEmbeddingSettings` keep `dimensions le MAX_EMBEDDING_DIMENSIONS`, `instruction max_length 4096`, `max_batch_inputs le 2048`, `max_concurrent_requests le 1024`, `max_queue_requests le 4096`, `max_input_characters le 16777216`, `max_total_characters le 67108864`, `request_timeout_seconds le 3600`, `close_timeout_seconds le 3600`, `backend_close_timeout_seconds le 600`, `batch_window_seconds le 1.0`.
- **defect:** `knowledge.embedding_service` (listener block inside `knowledge`) is read by no served path any more (allowlist `known-defect` row + findings note).
- **test-only:** literals in the new tests (GiB sizes, 4096 threads, 7200 s idle).

### B1 mutants (decision 110; textual mutants on a scratch copy of `src` under `.tmp/b1/mut`, focused tests, 2 workers, `-x`)

| # | Mutant | Result (first failing test) |
|---|---|---|
| M1 | `embedding_resources.validate_embedding_workers`: `!= 1` -> `!= 2` | killed (`test_embedding_resources`) |
| M2 | `allocator_is_zero`: `allocated == 0` -> `>= 0` | killed (`test_close_fails_closed_unless_allocator_returns_to_zero`) |
| M3 | `allocator_is_zero`: missing probe returns True | killed (`test_a_runtime_without_an_allocator_probe_proves_nothing`) |
| M4 | Qwen backend admission: reserve -> 0 | killed (`test_vram_admission_charges_budget_plus_reserve_at_the_exact_boundary`) |
| M5 | Gemma backend admission: reserve -> 0 | killed (`test_admission_uses_the_per_modality_weight_bytes_before_any_load`) |
| M6 | `compose_curator_service` in-process refusal condition inverted | killed (`test_composition_serves_same_origin_config_without_loading_models`) |
| M7 | `EmbeddingServiceSettings` listener-enabled check inverted | killed (`test_embedding_resources`) |
| M8 | embedding removed-key refusal call removed | killed (`test_a_removed_key_is_refused_by_name_without_fallback`) |
| M9 | DINO backend free-memory admission: reserve -> 0 | killed (`test_free_memory_must_cover_budget_plus_reserve_exactly`) |
| M10 | `GpuBudgetClaim.need_bytes`: `workers x budget + reserve` (reserve not per worker) | killed (`test_need_is_workers_times_budget_plus_reserve[3]`) |

Survivors: none. Not mutated (`not_run`): lease-view mapping, `cpu_threads` application, CPU capability rows (covered by tests, no mutant budget).

### B1 stale hash scopes (U11) and requalification

No old evidence is claimed for any of these; each needs a fresh run on the merged head.
- Profile `config_sha256` / YAML byte hashes of the 20 changed committed profiles (12 full profiles: dev, linux-h200, external-knowledge, 3 external-*, 4 r1-*, 2 evaluation/r3-gen-8gb*; service examples: 3 DINO, 4 embedding, `knowledge.example`): every authorization, placement proposal and generation job `config_hash` bound to one of them.
- `implementation_sha256` of the `flux-http`, `qwen-http`, `served`, `capacity-one`, `global-edit` and `gemini-reference` qualification reports (manifests gained 5 modules; `config.py`, `cli.py`, `gpu_lease.py`, `host_service_set.py`, `knowledge_runtime.py`, `managed_embeddings.py`, `owned_service_diagnostics.py` also changed).
- DINO identity (`X-Dino-Identity`, full settings dump) and the DINO release-proof / drift evidence bound to `dino_backend.py`, `dino_settings.py`, `config.py`.
- Embedding live-smoke evidence (`embedding_live_smoke.py`, backend files, run identity) and any `ManagedEmbeddingSettings`-derived run identity; B3 cluster smoke and host-service-set reports (`b3_cluster_smoke.py`, `host_service_set.py`, lease view).
- r1 manifests built from `config.py` (`r1_cli_manifests.py` closure).
- The nine `runtime_config_sha256` pins of `test_auto_reference_off_golden` were already stale at base `a0b43de8` (fix round 1 F2; the reviewer recomputed them there): S4 `b19684c3` added the required `scaling` block to every committed profile, and the pins were not refreshed. B1 re-pinned all nine to the head digests, so the re-pin absorbs S4's change as well as B1's. 8-hex prefixes, pin at base -> real base digest -> head pin: dev `223b23d1` -> `12a572eb` -> `439970f5`; linux-h200 `193d2861` -> `4a1dd215` -> `c55633fb`; correction.example `047f4d09` -> `12a8bd9a` -> `12a8bd9a` (B1 did not move it; S4 did); klein-9b `08450b40` -> `0b36f8c9` -> `eac59c8f`; klein `659e1e1a` -> `3031c7f2` -> `8ca56aa1`; r1-c06 `8c447ff6` -> `4218adb0` -> `42e42a08`; r1-gemini `e4d169d3` -> `1f4493ad` -> `bc791bd6`; r1-private `d7ab44dc` -> `7bebeeda` -> `273986a4`; r1-white-mug `4c831e6a` -> `bc928ae8` -> `7743abe1`. Stale scope of S4's `scaling` effect: any authorization or digest bound to the nine profiles between S4 and B1. Any reviewed authorization bound to an old digest is stale.
- Requalification needed: managed Qwen3/Gemma embedding on GPU (allocator-zero close, `budget + reserve` admission, `max_memory` per device, `cpu_threads`), DINO on GPU (allocator fraction from a per-GPU budget), `embedding-serve` standalone start, knowledge -> external embedding binding, B3 cluster. All `not_run` here (CPU-only, no GPU, no network).

### B1 ignored local profiles for the PM patch

- 137 ignored `configs/evaluation/*.local.yaml` files carry a managed `knowledge.embedding` (`provider: managed_local`). Each needs `resources` + `gpu_lease` in place of `device_ids, worker_count, max_ram_bytes, max_vram_bytes_per_worker, unload_when_idle, idle_timeout_seconds, gpu_sharing` (committed form: `time_shared`, GPU 0, 6 GiB budget, 1 GiB reserve, 8 GiB RAM, `on_drain`, `allocator_zero`, lease timeout 30.0).
- `configs/evaluation/b3-final-embedding.local.yaml` is the standalone embedding service profile of the B3 cluster; it must become an `embedding:` section (`engine` + `api`) like `configs/services/embedding.example.yaml`.
- No ignored profile carries a root `dino:` block; `configs/claude-vlm.local.yaml` is unaffected.

### B1 fix round 1 report (decision 336 round 1 of 3; review `tasks/R3_SERVICE_RESOURCES_B1_REVIEW.md`; PM scope F1-F3, F4/F5 stay pending)

Research evidence: none new (no external API touched; `check_warm_binding` / capability tables read in this repo).

**Current status:** F1-F3 done and checked; F4/F5 untouched (PM decisions pending).

**F1 (warm refused).** `EMBEDDING_CUDA_CAPABILITIES` and `EMBEDDING_CPU_CAPABILITIES` (`embedding_resources.py:22,28`) admit `on_drain` only; a profile with `unload: warm` fails with "does not support unload=warm". Sweep: the other table (`dino_settings.py`) was already `on_drain` only; `check_warm_binding` has no caller in `src`, so no other service table admits `warm`. The scheduler idle-wait branch of `managed_embeddings.py` stays but only tests reach it, by swapping resources in with `model_copy` (test-only, documented in `test_managed_embeddings.settings()`). Tests: warm override rows became refusal rows (`test_embedding_gemma2_config`, `test_embedding_resources`: CUDA exclusive/time_shared x two idle values, CPU, runtime DTO alone, `idle_timeout_seconds == 0` for every validated profile); the warm rows in `test_b3_cluster_smoke` and `test_b3_best_effort` were removed. Docs: `configs/README.md`, `implementation-notes.md`.

**F2 (digests).** Real base digests at `a0b43de8` recorded (comment above `EXPECTED_PROFILE_DIGESTS` in `test_auto_reference_off_golden.py`, U11 bullet in "B1 stale hash scopes"). S4 `b19684c3` (`scaling`) made the nine pins stale; B1's re-pin absorbed that; `correction.example` moved with S4, not B1. Stale scope listed: any authorization or digest bound to the nine profiles between S4 and B1.

**F3 (ceilings).** DINO table added to "Retained literals": `dimensions` artifact-bound; `norm_epsilon`, `max_image_pixels`, `max_image_bytes`, `max_patch_tokens` safety-bound; `max_batch_size`, `batch_window_seconds`, `max_queue_depth`, `max_images_per_request`, `request_timeout_seconds`, `close_timeout_seconds` `defect` (not removed: not in decision 364's key list, no behaviour change in B1, PM decision pending user review on the follow-up batch). The `GpuSharingSettings` / `GpuLeasePolicy` `le=3600` is relabelled `defect (B2 removes)` here and in `implementation-notes.md`, matching U10.

**Found while testing (new, fixed):** three `test_wp12_service_boundary` tests (`test_knowledge_key_maps_to_the_configured_gateway_actor`, `test_knowledge_and_embedding_fail_closed_without_their_key_file`, `test_embedding_requires_its_key_and_keeps_health_public`) were broken by B1 itself (they built the embedding service from `dev.yaml`, which no longer has it, and composed the curator with a managed embedding). Fixed: the knowledge half uses `dev.yaml` plus the decision-364(3) injected never-load factory; the embedding half uses `configs/services/embedding.example.yaml` on a plain loopback listener (the example's `exclusive` share maps to the `dedicated` lease). The B1 review and the B1 broad set missed them; no production code changed for this.

**Checks (once, on the final bytes; per-chunk basetemp, 2 workers, through the slot limiter):**
- Chunk a (`test_embedding_resources`, `test_managed_embeddings`, `test_embedding_gemma2_config`, `test_b3_cluster_smoke`, `test_b3_best_effort`, `test_auto_reference_off_golden`): 648 passed, 2 skipped (POSIX-only probes).
- Chunk b (`test_service_resource_admission`, `test_dino_resources`/`_service`/`_fix_round`/`_followup`, `test_wp12_service_profiles`, `test_config_r1_edges`, `test_embedding_server`, `test_embedding_live_smoke`, `test_cli`, `test_knowledge_server`, `test_embedding_combined_binding`, `test_config_effect_gates`, `test_qwen_embedding_backend`, `test_embedding_gemma2_backend`): 624 passed.
- Chunk c ran with 4 failures: three `test_wp12_service_boundary` tests (fixed above) and `test_config.py::test_every_tracked_planner_profile_declares_the_language_neutral_settings`, which passed alone and in the rerun of `test_wp12_service_boundary` + `test_config` (231 passed); it failed once under parallel chunks, cause not found, treat as a possible flake.
- Chunk f (`test_b3_correction_setup`, `test_embedding_role_header`, `test_embedding_server_legacy_wire`, `test_external_openai_services`, `test_embedding_inputs`, `test_embedding_families`, `test_embedding_gemma2_runtime`, `test_dino_artifacts_backend`, `test_dino_identity_client`): 317 passed, 1 skipped.
- After adding `test_the_runtime_settings_refuse_a_warm_lifecycle_on_their_own`: `test_embedding_resources` 78 passed.
- Lint (final bytes, 9 changed py files): `ruff check`: "All checks passed!"; `ruff format --check`: "9 files already formatted"; `flake8`: no output; `mypy --platform win32 src` and `--platform linux src`: "Success: no issues found in 307 source files" (both); `eol_check`: "clean".

**Mutants (decision 110, scratch copy of `src`, focused `test_embedding_resources` + `test_embedding_gemma2_config`, `-x`):**

| # | Mutant | Result |
|---|---|---|
| FM1 | CUDA table re-admits `warm` | killed (`test_a_warm_lifecycle_is_refused_until_a_warm_pool_block_exists[exclusive-5.0]`) |
| FM2 | CPU table re-admits `warm` | killed (`test_a_cpu_warm_lifecycle_is_refused_too`) |
| FM3 | `ManagedEmbeddingSettings.model_post_init` drops `validate_embedding_resources` | first run SURVIVED (197 passed): the refusal was only tested through the profile loader; added `test_the_runtime_settings_refuse_a_warm_lifecycle_on_their_own`; rerun killed |
| FM4 | `check_capabilities` accepts `warm` for every table | killed (`test_a_warm_lifecycle_is_refused_until_a_warm_pool_block_exists[exclusive-5.0]`) |

**Configuration audit:** F1 removes an accepted value (`warm`) from the capability tables: Unload and idle row of the B1 audit now reads "embedding: `on_drain`; `warm` refused (no approved warm-pool block)", with refusal tests above; override test for a non-default idle remains for DINO-free scheduler paths via the test-only swap. No new key, no new literal; literal classes as in the F3 table.

**not_run:** GPU and live embedding/DINO runs; Windows+Linux CI dispatch; full suite (worktree rule); mutants outside the warm refusal; `test_wp12_service_boundary` POSIX-only branches; any recheck of the one `test_config` flake beyond the two passing runs.

**What must not be repeated:** the B1 mutants M1-M10 and the 9-file lint above on unchanged bytes.

**What the next agent must do:** re-review only the F1 refusal, the F2 comment/U11 lines, the F3 rows and the three repaired `test_wp12_service_boundary` tests. PM decisions pending user review: F4 (`workers_per_gpu == 1` class), F5 (CPU DINO `process_exit`), DINO and embedding deployment ceilings (follow-up batch), `knowledge.embedding_service`.

**Git:** no commits, no Git writes; working tree changes are the 12 files listed by `git status` (11 earlier plus `tests/unit/test_wp12_service_boundary.py`).

## Batch sync (brief 2026-10-15, Sonnet 5.5; merge `r3-batch-20261011` `03dbe611` into this branch `0ac8bb29`; decisions 315, 366, 373; R-254, R-255, R-261)

### Step 0 (decision 336; no edit, merge or test run yet)

**Recon (read-only):** merge base `081f339b`; the batch touches 219 files, the branch 119; 21 files overlap: `configs/{README.md,dev.yaml,linux-h200.yaml,qwen-image-2-1.example.yaml,external-sglang-qwen-image-2-1.example.yaml,evaluation/r3-gen-8gb*.example.yaml}`, `docs/note/{R3-config-effect-findings,R3-service-resources-audit}.md`, `implementation-notes.md`, `src/image_correction/{config,resource_settings,flux2_private_http,gemini_reference_smoke,generation_jobs_api,generation_pipeline,images_edit_served_evidence,qwen21_qualification}.py`, `tests/support/config_effect_allowlist.py`, `tests/unit/{test_config_effect_gates,test_wp12_service_profiles}.py`. Batch-only OCR set: `src/image_correction/ocr_*.py`, `configs/services/ocr-*.example.yaml` (7 files), `configs/preflight/r3_ocr_readers_live.example.yaml`, 17 `tests/unit/test_ocr_*.py`.

1. **Unknowns and failure modes**
   - More than the three named conflicts (config.py, resource_settings.py, implementation-notes.md): the other 18 overlap files may conflict textually, or merge cleanly yet disagree semantically (for example a `dev.yaml` or `linux-h200.yaml` scaling block next to batch edits).
   - `ocr_settings.py` may carry its own resource or lease fields that do not map 1:1 to `ResourceSettings` / `scaling` (S4); then migration needs a decision (report as finding, no redesign).
   - Evidence-hash scope manifests and `config_effect_allowlist.py` may need updating for the new import closure; a wrong regeneration would hide a real change.
   - Ignored `*.local.yaml` profiles fail tests and are user files; I list them by file and missing key and do not edit them.
   - Windows: limiter, basetemp under `<worktree>/.tmp/sync/`, mypy for win32 and linux.
   - Rule conflict: the footer forbids Git writes, but the brief names `git merge` and my own commits; the brief governs for merge and commit only, no push, no other `.git` edits.
2. **Questions (ranked, each with a proposed answer)**
   - Q1. If an OCR profile needs a value the branch schema requires but the batch never declared (for example `scaling.max_replicas`), may I take today's committed value of the sibling profile of the same host class (8 GB dev, H200)? Proposed: yes, each value cited in an audit row; a value with no clear sibling source is listed as a finding and the profile stays refused.
   - Q2. If OCR admission differs from decision 373 (`workers_per_gpu x (budget + reserve)`) and that makes OCR tests fail, is "report only" still right? Proposed: yes; those tests are listed as real failures blocked by the finding, OCR logic stays unedited.
   - Q3. Evidence-hash manifests: update only entries whose closure changed because of the merge. Proposed: yes.
3. **Plan**
   - S1 `git merge r3-batch-20261011`; resolve per brief (config.py both `ocr` and `embedding`; resource_settings.py B1 docstring; implementation-notes.md both entries); inspect the other 18 overlap files; commit the merge. Check: clean `git status`, no conflict markers (Grep `^<<<<<<<`).
   - S2 Run the failing set once; classify each failure as OCR profile/schema, local profile or other.
   - S3 Migrate the batch profiles (`configs/services/ocr-*.example.yaml`, `configs/preflight/r3_ocr_readers_live.example.yaml`, any other batch example) to `scaling` (+ `resources` / `gpu_lease` where OCR settings use them); values from committed profiles only; no source default. Check: each profile loads, missing-field refusal tests stay green.
   - S4 Compare OCR `ResourceSettings` use with decision 373; findings only.
   - S5 Update evidence-hash scope manifests if `test_evidence_hash_scopes.py` shows closure drift.
   - S6 One final run through the limiter (`-n 2`): `test_ocr_*.py`, `test_knowledge_auto_bundle_inputs.py`, `test_store_instance.py`, `test_wp12_service_profiles.py`, `test_evidence_hash_scopes.py`, `test_config_effect_scan.py`, `test_config_effect_gates.py`, `test_config.py`, the B1 changed tests. Done check: real failures 0; local-profile failures listed with file and missing key.
   - S7 ruff, ruff format --check, flake8, mypy (win32, linux) once; fill this section (merge commit, migrated files, test numbers, local-profile list, findings, one audit row per migrated key with value source and test); commit own work; delete `.tmp/sync/`.
   - **Configuration impact:** profile migration only; no source default, no new knob, no schema change.
   - **Research required before code:** None, because this is a merge and profile migration of a project-owned schema (reads `config.py` scaling/resources validators and `ocr_settings.py`; no external API).

Plan approved by the PM (Q1-Q3 yes; `git merge` by the PM with `--no-ff --no-commit`, no Git write by the worker).

### Result (uncommitted on top of the uncommitted merge; the PM commits twice)

**Commit 1, merge conflict resolution only (3 files, by Edit):**

| File | Resolution |
| --- | --- |
| `src/image_correction/config.py` | both fields kept: `embedding` (B1) then `ocr` (batch) in `RuntimeSettings` |
| `src/image_correction/resource_settings.py` | B1 docstring kept (per worker process: `workers_per_gpu * (budget + reserve)`); the rest of the add/add file was identical in both parents |
| `implementation-notes.md` | both entries kept (B1, then R3-REQUEST-V2 and R3-NAME-IDENTITY), markers removed |

The other 18 overlap files merged without conflict. No marker is left (Grep `^<<<<<<<|^>>>>>>>` over `*.py/md/yaml/json`: none).

**Commit 2, migration (11 files):**

| File | Change |
| --- | --- |
| `configs/services/ocr.example.yaml`, `ocr-paddle-cpu`, `ocr-paddle-dev-8gb`, `ocr-paddle-h200`, `ocr-surya-dev-8gb`, `ocr-surya-h200`, `ocr-vlm-8gb` (`.example.yaml`) | `scaling: {max_replicas: 1}` after `service_profile: ocr` |
| `src/image_correction/{images_edit_served_evidence,qwen21_qualification,flux2_private_http,gemini_reference_smoke}.py` | manifest listed `resource_settings.py` twice (OCR-reader block and B1 block); the OCR-block entry removed. Closure unchanged: probe over the 5 top scopes gave missing `[]`, extra `[]` before and after |
| `tests/unit/test_auto_reference_off_golden.py` | re-pinned `configs/dev.yaml` `439970f5...` -> `ea095636...` and `configs/linux-h200.yaml` `c55633fb...` -> `a4b71c54...` |

No source default, no schema change, no OCR logic edit. The OCR profiles need no `resources` or `gpu_lease` change: they already carry `ocr.resources` (the batch's own `ResourceSettings` shape, same fields) and `ocr.gpu_sharing`.

**Configuration audit (migrated keys):**

| Key | Value | Value source | Validated config | Override test | Refusal test |
| --- | --- | --- | --- | --- | --- |
| `scaling.max_replicas` in the 7 OCR profiles | 1 | PM Q1: committed standalone-service value (dino, embedding, sam3, vlm, editor profiles all 1) | `ScalingSettings` in `config.py` (S4, unchanged) | `test_store_instance.py::test_a_stateless_service_accepts_a_non_default_replica_count` (3 replicas, existing; covers the shared validator, not an OCR-specific case) | `ConfigurationError: configuration must declare scaling.max_replicas explicitly` (observed on the 7 profiles before the edit, `run1.log`); `test_store_instance.py::test_every_tracked_runtime_profile_declares_one_replica` now sweeps them |
| Golden digests dev, H200 | recomputed | the test's own `runtime_config_sha256` over the merged profile (union of batch `output_geometry`, `name_numerals` and branch `scaling`, `resources`) | n/a (pin) | n/a | `test_off_mode_profile_digests_include_explicit_verifier_trust` |
| Manifest entry `resource_settings.py` | one entry per scope | import closure | n/a | n/a | `test_top_scope_equals_full_project_import_closure` (duplicate check `len(files) == len(set(files))`) |

Literals changed: none beyond the above. Retained literal `1`: `configurable` (profile value).

**Tests (run once on the final bytes through the limiter, `-n 2`):**

| Run | Result |
| --- | --- |
| before migration (`run1`, 17 requested files + 8 listed) | 53 failed, 1197 passed, 5 skipped: 23 missing `scaling` (OCR profiles through settings, server, live round, vlm reader, store_instance, wp12 profiles, config effect gates, config), 30 evidence-scope (the missing `scaling` in the OCR profiles, then, once that was fixed, the duplicate manifest entry) |
| final (`final`): `test_ocr_*.py`, `knowledge_auto_bundle_inputs`, `store_instance`, `wp12_service_profiles`, `evidence_hash_scopes`, `config_effect_scan`, `config_effect_gates`, `config` and the B1-changed test files (`git diff 081f339b HEAD -- tests/unit`, spelled out) | 3024 passed, 11 skipped, **2 failed** (`test_auto_reference_off_golden` dev and H200 digests, merge union; re-pinned, then 11 passed in 4.35 s) |
| lint | `ruff check` all passed; `ruff format --check` "7 files already formatted"; `flake8` no output; `mypy --platform win32` and `--platform linux`: "Success: no issues found in 326 source files" |

Real failures remaining: 0. Mutants: `not_run` (profile data and duplicate-entry removal; each covered by an existing fail-closed test that failed before the edit). Not run: full suite (CI canonical), GPU, live OCR.

**Ignored local profiles (user files, not edited; none exist in this worktree, so no test here read them).** Probe `.tmp/sync/local_probe.py` loaded the 167 `*.local.yaml` files of the main checkout with the merged schema and printed only the first refusal of each: 0 load. 27 miss `scaling.max_replicas` (needs `scaling: {max_replicas: 1}`): `claude-vlm`, `b3-be-editor-sdxl`, `b3-final-editor-sdxl`, `b3-final-embedding`, `r3-concept-cards-runtime-8gb`, `r3-concept-eval-gemma2-cpu`, `r3-concept-eval-qwen3-cpu`, `r3-count-agreement-run`, `r3-count-claude-run`, `r3-count-sam-run`, `r3-count-vlm-run`, `r3-e2e-knowledge-profile`, `r3-gen-8gb-e2e-correction`, `r3-gen-8gb-e2e-gemini.g3`, `r3-gen-8gb-e2e-gemini`, `r3-gen-8gb-e2e-reference`, `r3-gen-8gb-e2e`, `r3-gen-8gb`, `r3-ocr-o4-paddle-ocr`, `r3-ocr-o4-paddle-spotting`, `r3-ocr-o4-qwen`, `r3-ocr-o4-surya`, `r3-ocr-o4-vlm`, `zz-2bdec-v1-think`, `-v2-cap768`, `-v3-reppen`, `-v4-temp` (all `.local.yaml`). The other 140 stop earlier on pre-existing refusals unrelated to this merge (123 legacy `requirement_planner.qwen_provider`, 14 `policy.preservation_mode`, 2 legacy root `generation`, 1 `vision` role descriptors) and may also miss `scaling` behind them (first error only). Per decision 366 migration also needs the B1 keys for DINO/embedding local profiles and the R3-NAME-IDENTITY keys (`retrieval.name_numerals`, `acceptance.identity_without_reference`, `acceptance.quoted_identity_exempt`).

**Findings (report only, nothing redesigned):**

- **F-S1 (P2, `reasoned` from code): OCR charges a different GPU budget than decision 373.**
  - `ocr_settings.py:295` `worker_vram_cap_bytes` = `gpu_vram_budget_bytes[gpu] // workers_per_gpu` (the budget is a per-GPU total split across workers), and `ocr_worker_core.py:121-123` admits a worker on `free >= cap + reserve`.
  - Decision 373 and `claim_from_resources` (`resource_admission.py:167`) read `gpu_vram_budget_bytes` as per worker process: `workers_per_gpu x (budget + reserve)`. Same key, two meanings.
  - Impact: `ocr-surya-h200` has `workers_per_gpu: 2`, budget 40 GiB, reserve 4 GiB. OCR caps each worker at 20 GiB (2 x 20 = 40 GiB in total); a 373 claim is 2 x (40 + 4) = 88 GiB. Wiring OCR into the shared ledger would over-claim by 2x on that profile, or mis-cap its workers, until one reading is chosen. (`ocr-paddle-h200` not read for this figure.)
  - Pinned by `test_ocr_settings.py:230-233`. No OCR test fails; no test covers the 373 formula for OCR.
  - Minimal fix, a PM decision: either OCR switches to per-worker budget (cap = budget, admission `workers_per_gpu x (budget + reserve)`, H200 values halved or doubled in the profile) or the 373 reading is amended for OCR.
- **F-S2 (P3): OCR keeps the old `gpu_sharing` key** (`ocr.gpu_sharing`, `GpuSharingSettings`, e.g. `ocr-surya-h200.example.yaml:48`), not the B1 `gpu_lease` block with `gpu_sharing_view`; its `le=3600` lease timeout ceiling is the same B2-removal item as for the other unmigrated services.
- **F-S3 (P3): the H200 OCR profiles say "replicas add capacity" but commit `max_replicas: 1`** (PM Q1 value). A stateless OCR service accepts more via the shared validator; raising it is a profile edit.
- **F-S4 (info): OCR worker admission is per process at load (`mem_get_info`), not through `admit_free` / `claim_from_resources`.** The shared admission functions have no OCR caller.
- Docs: `implementation-notes.md` has no OCR-sync entry; the PM adds it at integration (Docs once, decision 113).

Scratch `.tmp/sync/` deleted after the report (logs summarised above).

## Batch 4: B2 (brief 2026-10-15, Opus 5.5; head `b9ce5c14`; decisions 315, 364, 366, 371, 373; R-254, R-255, R-261)

Scope: `gpu-lease/3` ledger with budget admission under a lock; `budgeted` enabled; host kinds `dino`, `reranker`, `ocr`; holder-lock liveness (U4); every network or cluster filesystem refused for lease, ledger and instance-lock directories; `le=3600` lease ceiling removed. PM sync items: F-S1 to F-S4 and the six DINO `defect` ceilings. Stop after B2.

### B2 Step 0 (decision 336; no source edit yet)

Recall run first (build; searches "gpu-lease ledger", "budgeted sharing", "PID probe liveness", "network filesystem lease"): nothing settled beyond 366, 371, 373, Q1-Q5, U3, U4 and the B1/sync rows.

**Findings (inspection):**
- `gpu-lease/2` (`gpu_lease.py`): one exclusive lock per GPU on `gpu-<i>.lock`. `GpuLeasePolicy` and `GpuSharingSettings` keep `<= 3600` (`gpu_lease.py:142`, `config.py:639`). Lease-directory locality is checked on Linux only, against a **denylist** (`require_local_lease_directory`, `gpu_lease.py:680`). There is no Windows check. Instance locks already use the S4 allowlist plus the Windows drive type (`store_instance.py:179-244`).
- Lease users: DINO (`dino_backend.py:245`, sync acquire per device), embedding (`LeasedBackendFactory`), OCR front (`ocr_supervisor.py:536`, one lease for all slots, Linux guardian inherits the descriptors), and SAM 3 / editor / VLM / execution through the legacy `gpu_sharing` blocks (move in B3).
- The host set file is schema `0.1` (`host_service_set.py`): kinds `sam3|editor|vlm|embedding`, with no GPU totals. The B0 `HostResourceProfile` (`host-resources/1`, with `gpus`) has no caller.
- No reranker code exists (`rg reranker src`: only the B0 vocabulary).
- **F-S1:** OCR splits one budget across workers (`ocr_settings.py:293` `budget // workers_per_gpu`). Only the two H200 profiles have `workers_per_gpu: 2` (budget 40 GiB, reserve 4 GiB). Today each H200 worker gets 20 GiB plus 4 GiB.
- **F-S4:** the OCR worker (`ocr_worker_core.py:110-133`) runs in the reader venv and imports neither `image_correction` nor pydantic (its docstring), so it cannot call `admit_free` / `allocator_fraction` directly.
- **F-S3:** the H200 OCR headers say "replicas add capacity", but `max_replicas: 1` is committed and the share is `time_shared`. A second replica on the same GPU would only wait on the same lease.
- The six DINO ceilings (`config.py` `DinoSettings`) are already required fields with no default. Only their `le=` bounds are defects.

**B2 research evidence (R2, R7; primary sources and one experiment):**

| Question | Answer | Source |
|---|---|---|
| Shared lock on Windows | `msvcrt` has none: "`LK_NBRLCK` Same as `_LK_NBLCK`". `LockFileEx` without `LOCKFILE_EXCLUSIVE_LOCK` "requests a shared lock". "Exclusive locks cannot overlap an existing locked region ... Shared locks can overlap a locked region provided locks held on that region are shared locks." | MS `_locking` docs; CPython 3.12 `msvcrt` docs; MS `LockFileEx` docs |
| Interplay with existing `msvcrt.locking` peers | **Experiment** (`.tmp/b2/probe_locks.py`, Windows 11, Python 3.12.10, process pairs on byte 0). A shared lock held by `LockFileEx` refuses `msvcrt` `LK_NBLCK` (errno 13) and a `LockFileEx` exclusive lock (winerror 33). It admits another shared lock. Any exclusive lock refuses every other mode. Two shared locks on two handles in one process work, and a third handle's `LK_NBLCK` is then refused. | probe output, recorded here; probe deleted |
| Release on death (Windows) | "If a process terminates with a portion of a file locked ... the locks are unlocked by the operating system. However, the time it takes ... depends upon available system resources." Measured: an exclusive lock was granted 0.015 s after `kill` (2 tries). A probe may therefore briefly see a dead holder as alive, which errs on the safe side. | MS `LockFileEx`; probe |
| Per handle; inheritance (Windows) | "If the file handle is inherited by a process created by the locking process, the child process is not granted access to the locked region. If the locking process opens the file a second time, it cannot access the specified region through this second handle." Python descriptors are non-inheritable by default. | MS `LockFileEx`; CPython `os` "Inheritance of File Descriptors" |
| Linux `flock` | Shared: "More than one process may hold a shared lock"; `LOCK_NB` gives `EWOULDBLOCK`. Locks follow the open file description ("fork(2) or dup(2) refer to the same lock"; "preserved across an execve(2)"). Separate `open()` calls "are treated independently" and may be denied by the caller's own lock. "Converting a lock ... is not guaranteed to be atomic" (we never convert). | `flock(2)` (man7); CPython `fcntl` docs (OSError, `EACCES`/`EAGAIN`) |
| Network filesystems | NFS emulates `flock` "as fcntl(2) byte-range locks on the entire file", or as "local" with the local mount option. CIFS: "Up to Linux 5.4, flock() is not propagated over SMB". So the only safe rule is an allowlist of local types. | `flock(2)` |
| Atomic ledger write | `os.replace`: "If successful, the renaming will be an atomic operation". | CPython `os` docs |
| R7: Windows per-process VRAM | `nvidia-smi` per-process GPU memory is "Not available on Windows when running in WDDM mode because Windows KMD manages all the memory". This confirms that the 366(4) watcher stays refused on Windows (B5). | NVIDIA `nvidia-smi` docs |
| R7: Windows console events | `signal.signal` accepts only `SIGABRT, SIGFPE, SIGILL, SIGINT, SIGSEGV, SIGTERM, SIGBREAK`. `CTRL_C_EVENT`/`CTRL_BREAK_EVENT` "can only be used with os.kill()" toward processes "which share a common console window". Any other `os.kill` value is `TerminateProcess`. `GenerateConsoleCtrlEvent`: CTRL+C "cannot be limited to a specific process group"; CTRL+BREAK goes to a `CREATE_NEW_PROCESS_GROUP` group. Input for S2 only. | CPython `signal`, `os` docs; MS `GenerateConsoleCtrlEvent` |

**Ledger format (`gpu-lease/3`; `GPU_LEASE_PROTOCOL` bumped, so warm holders treat `gpu-lease/2` peers as missing protocol and fail closed).** All files live in the lease directory:

| File | Role |
|---|---|
| `gpu-<i>.lock` | Phase lock, unchanged path. An **exclusive** OS lock is a `time_shared` or `exclusive` holder (the `gpu-lease/2` primitive, so B3-pending services interoperate). A **shared** lock is a `budgeted` member (Windows `LockFileEx` shared, Linux `flock LOCK_SH`). Q4 alternation is thus enforced by the OS. |
| `ledger.lock` | Ledger mutex. Exclusive, held only for one admission or release, polled non-blocking within the caller's lease deadline. |
| `ledger.json` | `{"protocol": "gpu-lease/3", "gpus": {"<i>": {"vram_total_bytes": N, "capacity_bytes": N, "entries": [{"holder": "<32 hex>", "label": "<lease label>", "need_bytes": N}]}}}`. Written to a temp file, then `os.replace`. Holds no PID. Has a parser size bound. |
| `holder-<32 hex>.lock` | Liveness of one entry. The holder keeps an exclusive lock on it for the entry's lifetime. The Linux guardian inherits it together with the phase descriptors (`inheritable_descriptors`). |

- **Budgeted admission (under `ledger.lock`):**
  1. Parse the ledger. A missing ledger means empty. Malformed content, an unknown protocol or an oversized file is refused and never reset.
  2. Prune each entry and each orphan `holder-*` file whose lock this prober **can** take, i.e. the OS released it. A lock error other than "held" counts the holder as live.
  3. Check the recorded total and capacity against the caller's. A mismatch is refused.
  4. Check `sum(live need) + need <= capacity_bytes` on every requested GPU. `capacity = total - idle bytes of the members outside the budgeted group`, from static admission.
  5. Take the shared lock on every requested GPU, non-blocking and all-or-nothing.
  6. Create and lock the holder file (`_same_file` check).
  7. Write the ledger.

  Any failure undoes every step in reverse. A refusal polls until the configured lease timeout (`budgeted` requires a finite timeout, like `host_lease`).
- **Release:** remove the own entry under the mutex, then drop the shared lock, then unlock and unlink the holder file.

**Fail-closed invariant (allowlist form):** a `budgeted` lease is granted only if all of the following hold under the ledger mutex:
- the ledger parses as `gpu-lease/3` within its bound;
- each requested GPU's recorded total and capacity equal the host-declared ones;
- every counted entry's holder lock is held;
- live needs plus the new need are at most the capacity;
- the caller holds a shared phase lock on every requested GPU and an exclusive lock on its own holder file.

Every other state refuses. An entry leaves the ledger only when its own holder releases it, or when a prober takes its holder lock. Never by PID, age or clock. Lease, ledger and instance-lock directories pass only the allowlist locality check: Linux local types (S4 `_LOCAL_LINUX_FILESYSTEMS`) and Windows non-UNC drive types {2, 3, 6}. Any other platform is refused. The check moves to one shared module used by `gpu_lease` and `store_instance`.

**Questions (ranked; defaults are taken if unanswered, logged as PM decision pending user review):**
1. **GPU totals.** Should `configs/hosts/*.yaml` move to `host-resources/1` (B0 `HostResourceProfile`, with its unused `lease_timeout_seconds` dropped because the timeout stays per service in `gpu_lease`), with `gpus` required, schema `0.1` refused by name, and a runtime refusal when a host total exceeds the device's `total_memory`? The committed `gpu-host.example.yaml` needs a real total. *Proposed:* yes. May I read `nvidia-smi --query-gpu=index,memory.total --format=csv,noheader,nounits` once? It is read-only and creates no CUDA context. Otherwise the PM supplies the value.
2. **Budgeted preconditions.** *Proposed:* `budgeted` requires an enforced cap (`allocator_fraction` or `library_budget`; `watcher` comes in B5) and a host file. It is refused on a GPU that a member without a `resources` block also claims (SAM 3, editor and VLM until B3). DINO and OCR capability tables gain `budgeted`. Embedding (`cap: none`) stays `exclusive|time_shared`.
3. **`reranker` kind.** No reranker service exists. *Proposed:* the kind joins the host vocabulary, and a reranker member is refused by name ("no reranker service until B4"). No stub claim.
4. **F-S4 shape.** *Proposed:*
   - the OCR front takes its ledger claim via `claim_from_resources` and derives the per-worker cap with the shared functions;
   - the worker keeps its stdlib check, pinned by a Hypothesis parity property against `admit_free` and `allocator_fraction(device_total_bytes=total)`;
   - the `ocr-worker-1` wire does not change.
5. **F-S3.** *Proposed:* fix the text, not the value. The new text: "one replica; a second replica on this GPU waits for the time-shared lease, so replicas add capacity only on other GPUs or hosts (raise `scaling.max_replicas` by profile edit)".

**Migration list:**
- `resource_settings.py`: lift the `budgeted` refusal (CPU stays `exclusive`).
- `config.py`:
  - `gpu_sharing_view` maps `budgeted`; `GpuSharingSettings`/`GpuLeasePolicy` gain mode `budgeted` (reachable only through `resources`) and lose `le=3600`;
  - `OcrSettings.gpu_sharing` becomes `gpu_lease`, and the old key is refused by name (F-S2);
  - the six DINO `le=` bounds are removed (`ge`/`gt` kept).
- New `local_filesystem.py`: the allowlist locality check shared by `gpu_lease` and `store_instance`.
- `gpu_lease.py`: `gpu-lease/3`, the shared-lock primitive, ledger, holder locks, budgeted acquire/release (sync and async), inherited holder descriptor.
- `host_service_set.py`: `host-resources/1`, kinds `dino`/`reranker`/`ocr`, `admit_static` over the resource-block members, capacity per GPU.
- `resource_admission.py`: parser bounds on the host profile.
- `dino_settings.py`, `ocr_settings.py`: `budgeted` added to their capability tables (Q2). OCR per-worker budget (F-S1).
- `ocr_supervisor.py`: per-worker cap, ledger claim.
- Profiles (each value cited in the audit):
  - `ocr-paddle-h200` and `ocr-surya-h200`: `gpu_vram_budget_bytes` 42949672960 becomes **21474836480** (today's `budget // workers_per_gpu`). The reserve stays 4294967296. Need = 2 x 24 GiB = 48 GiB;
  - the 7 OCR profiles: `gpu_sharing` becomes `gpu_lease` (same three values);
  - `configs/hosts/gpu-host.example.yaml`: `host-resources/1` plus `gpus` (Q1).
- Ignored local profiles needing the patch (list for the PM): `r3-ocr-o4-*` and any `configs/hosts/*.local.yaml`.
- Docs at acceptance: the audit note, `configs/README.md`, `implementation-notes.md`.

**Multi-process test plan (Windows locally, Linux on Ubuntu CI):**
- **Holder helper:** `tests/support/ledger_holder.py`, started as `[sys.executable, "-I", "-X", "faulthandler", ...]` with `PYTHONPATH` set to the worktree `src`. It acquires, prints one JSON ready line and waits on stdin.
- **Cleanup:** the fixture records every `Popen` and runs kill plus `wait(timeout)` in `finally`. Reads use a reader thread with a join timeout (pytest-timeout is not installed). `faulthandler_timeout` is never used.
- **Cases:**
  - co-resident fit admitted;
  - overflow by one byte refused (and admitted at equality);
  - killed holder reclaimed within a bounded poll;
  - live holder kept;
  - budgeted blocks `time_shared` and `exclusive` holders, and vice versa, including a raw `msvcrt.locking` / `flock LOCK_EX` peer (the old primitive);
  - a holder crash between the holder lock and the ledger write leaves an orphan, which is pruned;
  - multi-GPU all-or-nothing;
  - corrupt or foreign-protocol ledger refused;
  - total mismatch refused.
- **Platform branches:** the Linux `flock` path runs for real only on CI (`not_run` locally, labelled). The dispatch for both platforms is covered on each OS with lock-function doubles.
- **No PID probe:** an AST test proves that `gpu_lease` and `local_filesystem` never call `os.kill`, `OpenProcess` or `psutil`.
- **Property test:** Hypothesis over acquire, release and kill sequences, using real file locks in one process (a kill is modelled as closing descriptors). Invariant: live needs never exceed capacity, and admission agrees with a brute-force oracle.
- **Network filesystems:** `test_lease_directory_refuses_each_network_type`, parametrised over every network and FUSE type, unknown types, a malformed mountinfo, UNC paths, a remote drive type and another platform. It covers the lease, ledger and instance-lock directories.

**Finish line (checkable):**
- The multi-process tests above pass on Windows (local run, quoted counts). Linux rows are `not_run` locally and reported for the CI dispatch.
- The `le=3600` ceiling is gone. A test proves 7200 s is accepted and 0, negative, inf and missing are refused.
- The six DINO bounds are gone, each with an override test above the old bound and a refusal test.
- OCR uses `gpu_lease`, and the old `gpu_sharing` key is refused by name. Both H200 profiles carry the per-worker budget, and their `need_bytes` equals today's effective use (test). The F-S3 text is fixed.
- Every committed profile loads, and the golden digests are re-pinned with old and new prefixes (U11 list).
- `ruff format --check`, `ruff check`, `flake8`, `mypy --platform win32` and `--platform linux` are clean.
- 5 to 10 targeted mutants are killed.
- The audit rows and literal classes are filled in.
- Two fresh reviewers (high risk).

**Configuration impact:** new required keys are the host file `gpus[].{id, vram_total_bytes}` (Q1) and `ocr.gpu_lease.*`. Removed and refused by name: `ocr.gpu_sharing` and host schema `0.1`. Changed meaning: OCR budget is now per worker (F-S1). Removed ceilings: lease timeout and the six DINO bounds.

New literals:
- ledger parser bound, `gpu-lease/3` and file names: `protocol-bound`;
- local-type allowlist: `safety-bound`;
- `_MAX_GPU_INDEX = 99`: `protocol-bound` (marker and ledger key grammar `\d{1,2}`).

### B2 progress (implementer)

PM approval of Step 0 (2026-10-15; PM decisions pending user review): Q1-Q5 as proposed. For Q1, the 8 GB total comes from one `nvidia-smi` read; the H200 total comes from the NVIDIA datasheet, labelled `unmeasured`. F-S1: 20 GiB per worker.

1. GPU totals.
   - `nvidia-smi --query-gpu=index,memory.total --format=csv` printed `index, memory.total [MiB]` / `0, 8151 MiB`, so the total is 8151 x 1048576 = **8546942976** bytes. This was the only GPU command run.
   - The NVIDIA H200 page (https://www.nvidia.com/en-us/data-center/h200/), specifications table: H200 SXM and NVL "GPU Memory" "141GB". Read as decimal, this is **141000000000** bytes (`unmeasured`; the runtime refuses a host total above the device's `total_memory`).
   - Host files: `gpu-host.example.yaml` (4-GPU server template, H200 value, unmeasured) and a new `dev-8gb.example.yaml` (GPU 0, measured; members DINO and the OCR 8 GB examples, which point back to it).
2. New modules, written (not yet run or tested):
   - `os_file_locks.py`: exclusive is unchanged (`msvcrt` / `flock`); shared is Windows `LockFileEx` via ctypes, Linux `LOCK_SH`.
   - `local_filesystem.py`: the allowlist moved from `store_instance`. `store_instance.require_local_store_directory` now wraps it, and `StoreLocalityError` subclasses `LocalFilesystemError`.
   - `gpu_ledger.py`: `GPU_LEASE_PROTOCOL = "gpu-lease/3"`, `GpuCapacity`, `BudgetedClaim`, `try_admit`, `release_hold`, `read_ledger`, `snapshot_ledger`.
   - **Design deviation (recorded):** release writes no ledger. Dropping the holder lock makes the entry dead, and the next admission prunes it; only pruning unlinks holder files. A missing holder file for a live entry raises `LedgerError` (operator recovery).
   - A Windows `PermissionError` on `os.replace` counts as "not now" (poll).
3. `gpu_lease.py`, in progress:
   - done: protocol and constants from `gpu_ledger`; `GpuLeasePolicy` gains `budgeted` and `budget`, and the timeout check is positive and finite with no `3600` ceiling; `GpuLedgerError`; the `_lock_file` / `_same_file` / `_unlock_file` wrappers; `GpuLease` hold-aware (`inheritable_descriptors` includes the holder descriptor; `release` calls `release_hold`); `_validated` checks the claim GPUs; `_try` dispatches to `_try_budgeted`.
   - **Next:** write `_try_budgeted` (`LedgerError` becomes `GpuLedgerError`); make `_limit` / `_raise_if_exhausted` treat budgeted like host_lease; replace `require_local_lease_directory` (all platforms) and delete the mountinfo helpers; add `budget=` to `gpu_lease_manager_from_settings`.
   - **Then:** config (`le` removal, `budgeted` in `GpuSharingSettings` and the view, `budgeted` preconditions: enforced cap and host file), `resource_settings` lift, `host_service_set` `host-resources/1`, DINO/OCR wiring (`compose_dino` partial factory with the claim; OCR `build_backend`), the OCR F-S1/F-S2/F-S4 work, profiles, DINO ceilings, then the tests.
4. Done (source, untested):
   - `gpu_lease` finished: `_try_budgeted`; `require_local_lease_directory` runs the allowlist on every platform; the mountinfo helpers moved to `local_filesystem`; `gpu_lease_manager_from_settings(budget=)`.
   - `config.py`:
     - `GpuSharingSettings` gains mode `budgeted` (needs a host file); the lease timeout has no `le`;
     - `BUDGETED_ENFORCED_CAPS` is `{allocator_fraction, library_budget}`;
     - the view maps `budgeted`; `_validate_gpu_sharing(allow_budgeted=False)` refuses `budgeted` in legacy blocks;
     - the six DINO `le` bounds are removed;
     - `OcrSettings` swaps `gpu_sharing` for `gpu_lease` and gets a `gpu_sharing` view; the old key is refused by name via `OCR_REMOVED_RESOURCE_KEYS`.
   - `resource_settings`: the `budgeted` refusal is lifted.
   - `dino_settings` and `ocr_settings` capability tables gain `budgeted`. OCR uses `validate_resource_lease`; `worker_vram_cap_bytes` is the per-worker budget (F-S1).
   - `resource_admission`: `HostResourceProfile` drops `lease_timeout_seconds` and gains parser bounds (`MAX_HOST_SERVICE_MEMBERS` 32, path 512, service id 128, GPU id <= 99, `gpus` and `members` non-empty). New `budgeted_capacity()`.
   - `host_service_set` rewritten for `host-resources/1`:
     - `0.1` is refused by name; `HostServiceSet`/`HostServiceMember`/`GpuServiceKind` remain as aliases;
     - kinds `dino`/`ocr` claim through `resources`; `reranker` is refused by name;
     - `_check_gpus` refuses undeclared GPUs, dedicated conflicts, and `budgeted` beside a member without `resources`, then runs `admit_static`;
     - `budgeted_lease_claim()` returns the `BudgetedClaim`.
   - `ocr_supervisor.check_worker_device` re-runs `admit_free`/`allocator_fraction` on the worker's report and refuses a host total above the device total.
   - **Next:**
     - DINO backend lease built through `gpu_lease_manager_from_settings` with the claim (`compose_dino` gets the claim from `budgeted_lease_claim` when budgeted; it needs `credential_context`). The DINO backend must also refuse a host total above the device total.
     - OCR `build_backend` passes the claim; the DINO and OCR serve paths validate the host set.
     - Profiles: OCR `gpu_lease`, H200 budgets 20 GiB, F-S3 text, the host files.
     - Then tests, lint and mypy (watch the `member.kind` Literal narrowing in `host_service_set`).
5. Done 2026-10-16 (wiring, profiles, migration):
   - DINO: `TransformersDinoBackend`/`load_dino_backend(lease_budget=)`; the lease uses `gpu_lease_manager_from_settings(label="dino", budget=)` (share decides the mode, locality is checked), and a host total above `total_memory` is `resource_unavailable`. `compose_dino` calls `budgeted_lease_claim(credential_context, "dino")` (this also validates the host set) and refuses budgeted without a context.
   - OCR `build_backend`: `budgeted_lease_claim(resolved, "ocr")`, label `ocr`. New labels `DINO_LEASE_LABEL`, `OCR_LEASE_LABEL`.
   - **Decision:** the published marker protocol stays `gpu-lease/2` (`gpu_lease.GPU_LEASE_PROTOCOL`), because the marker protocol is unchanged and old peers interoperate via the exclusive phase lock. The ledger document has its own `gpu_ledger.LEDGER_PROTOCOL = "gpu-lease/3"`.
   - **Decision:** the host-model field caps (members 32, path 512, id 128) were dropped. Decision 315's AST guard (`test_resource_admission`) forbids them, and the 64 KiB loader bound already bounds the document. GPU id <= 99 stays as a validator check, protocol-bound (lease file grammar).
   - A budgeted `GpuLeaseManager` checks lease directory locality at construction (defence in depth for the ledger).
   - `ocr_worker_core.device_admits` is the worker's pure rule (F-S4 parity target); `_REPLACE_MAY_BE_REFUSED` makes the Windows replace branch testable.
   - Profiles: 7 OCR profiles use `gpu_lease`; the H200 budgets are 21474836480 with the F-S3 header text; the dev-8gb DINO and OCR profiles point at the new `configs/hosts/dev-8gb.example.yaml`; `gpu-host.example.yaml` is `host-resources/1` (4 x 141000000000, unmeasured). Probe: all 10 DINO/OCR profiles load, and both host sets validate for every member.
   - Evidence manifests (4 files) gain `gpu_ledger.py`, `local_filesystem.py`, `os_file_locks.py`.
   - Tests migrated: `test_gpu_lease` (locality on every platform), `test_store_instance` (wrapper only), warm/qwen/sam3 host fixtures moved to `host-resources/1`, `test_wp12_service_boundary` (0.1 refused by name), `test_resource_admission` (host refusals, `budgeted_capacity` unit and property), `test_dino_service` (budgeted with host, composition validates the host set, six uncapped fields: above-old-bound accepted, refusals, required), `test_ocr_settings` (per-worker F-S1, H200 need 48 GiB, old key refused by name, 7200 s accepted), `test_ocr_resource_settings`, `test_ocr_supervisor` (the double has a policy; the fake worker reports CUDA facts), `test_wp12_service_profiles` (no ceiling: 3600.5 and 7200 accepted; inf, nan, 0, negative and missing refused).
   - New: `tests/unit/test_local_filesystem.py` (166 passed, 1 Linux skip), `tests/support/ledger_holder.py`.
   - **Pre-existing, not B2:** `test_h200_profile.py` has 9 failures because `knowledge.embedding` no longer accepts `device_ids`/`worker_count` (the B1 resources move). Reasoned: this diff does not touch that path.
6. Done 2026-10-16 (tests, all green on Windows):
   - `test_gpu_ledger.py`: 57 passed, 1 Linux skip (the inherit test; paired with the in-process `inheritable_descriptors` test). It covers claim and policy refusals, no ceiling, co-residence, equality, one byte over, the capacity bound, release without a write, all-or-nothing, budgeted versus exclusive and dedicated, the busy mutex, total mismatch, a missing holder file, orphans, 17 corrupt ledgers, no PID, the Windows replace branch on both values, the AST no-PID guard, a Hypothesis oracle, and 3 real-process tests (killed holder reclaimed, peers, mismatch). No leftover processes (checked with `Win32_Process`).
   - **Fix found by a test:** `host_service_set` loaded DINO and OCR members with the structural loader, so a profile its own service refuses could add claims. `_load_member` now uses `load_dino_service_settings` / `load_ocr_service_settings`.
   - `test_host_service_set_b2.py` (13), `test_ocr_device_admission.py` (parity property plus front check), supervisor end-to-end re-decision (5 cases), `test_dino_resources` (budgeted ledger entry, host total +1 refused, claim exactly for budgeted, compose without context refused).
   - **Next:** ruff, flake8, mypy (win32 and linux) on everything changed; one batch rerun of all touched test files; mutants on a scratch copy; docs (`configs/README.md`, `docs/gpu-execution.md`, `docs/deployment.md`, `implementation-notes.md`, audit note); audit rows and literal classes; golden digests (U11) if any test pins them; delete `.tmp/b2`.
7. Done 2026-10-16 (checks, fixes from the batch, mutants, docs):
   - **Evidence-scope fix:** the progress-6 `_load_member` imported `dino_settings`, so the 5 qualified evidence scopes reached `dino_settings` and `dino_identity`. `test_qualified_scopes_do_not_import_any_dino_module` and the closure tests (25 failures) caught it. The DINO claim rules moved onto the shared `config.DinoSettings` shape: `validate_resources` covers one worker per slot, the `DINO_CUDA_CAPABILITIES`/`DINO_CPU_CAPABILITIES` tables and `validate_resource_lease`. `dino_settings.DinoSettings` keeps the service-only checks, and `_load_member` loads DINO structurally (OCR still through `load_ocr_service_settings`; `ocr_settings` was already in the scopes). An explicit `reranker` guard narrows the kind for mypy.
   - **Config-effect allowlist:**
     - new `Derivation` rows for `OcrSettings.gpu_sharing` and `HostResourceProfile.vram_totals`;
     - `EXTRA_ROOTS` and the schema-pinned row moved from `HostServiceSet` (now an alias) to `resource_admission.HostResourceProfile`;
     - two stale validation-gate rows were removed (`ResourceSettings.ram_budget_bytes`, `ResourceLifecycle.idle_timeout_seconds`; the scanner reports both effective at runtime);
     - the `gpu_sharing_view` reason no longer says "B2 deletes it".
   - **`test_vlm_diagnostic_config`:** the new `configs/hosts/dev-8gb.example.yaml` is not a runtime profile. The sweep now skips the `hosts/` directory, replacing the `gpu-host.example.yaml` name entry.
   - **Mutant harness defect (my tooling, fixed):** with `-c <worktree>/pyproject.toml`, pytest resolves `pythonpath = ["src"]` against the ini directory, so the first run imported the unmutated worktree. The fixed run adds `-o pythonpath=<scratch>/src` and an origin-control mutant M0, which must be killed. Only the fixed run counts.
   - Docs (accepted-state wording; review pending): `configs/README.md`, `docs/gpu-execution.md` (new "Budgeted co-residency" block), `docs/deployment.md` section 5/7, `docs/note/R3-service-resources-audit.md` and its index line, `implementation-notes.md`.

### B2 checks (Windows 11, project `.venv`, test_slot, `-n 2`)

| Check | Result |
|---|---|
| `ruff format --check` (39 changed and new `.py` files) | first run `4 files would be reformatted, 35 files already formatted`; fixed by hand; final `39 files already formatted`, and `4 files already formatted` for the 4 edited after |
| `ruff check` | first run `Found 12 errors.` (I001 x4, C420 x3, RUF043 x3, E501 x2); fixed; final `All checks passed!` |
| `flake8` | first run 2 x E501; final exit 0 |
| `mypy` (project scope `src/image_correction`, strict) `--platform win32` and `--platform linux` | both `Success: no issues found in 329 source files` (after the `host_service_set` Literal fix). Tests are outside the project mypy scope (`files = ["src/image_correction"]`); passing them explicitly reports 171 errors, mostly in unchanged imported test modules, and was not pursued |
| Batch 1: every touched test file (62 files) | `30 failed, 3759 passed, 54 skipped`. Failures: 9 `test_h200_profile` (pre-existing B1, below), 20 evidence-scope, 5 config-key-effect (fixed above) |
| Rerun of the fixed areas (config-effect, evidence scopes, DINO, host set, wp12 boundary, resource admission, ledger, locality) | `984 passed, 2 skipped` |
| Config, wp12, b3, evidence files | `1124 passed, 33 skipped` |
| Other tests that reference lease or host config (27 files) | `1 failed, 1810 passed` (`test_vlm_diagnostic_config`, fixed above) |
| Config sweeps over `configs/**/*.yaml` (19 files, including the fixed one) | `5656 passed, 1 skipped` |
| Golden digests `test_auto_reference_off_golden.py` | `11 passed`: no runtime profile changed, nothing re-pinned |
| Profile probe (scratch script under `.tmp/b2`, deleted after the run) | all 25 `configs/services/*.yaml` load through their owned loaders; the dev-8gb DINO/Surya/Paddle profiles validate the host set (3 claims each); both host files load; `failures 0` |
| Leftover processes (`Win32_Process`, command line containing the worktree) | none besides the agent and its shell |

**Pre-existing, not B2:** `test_h200_profile.py` has 9 failures. `knowledge.embedding` refuses `device_ids`/`worker_count` (B1 moved them to `resources`), and the test fixtures still write them. Reasoned: B2 changes no knowledge-embedding path; owner: B1 follow-up or PM.

### B2 mutants (decision 110; scratch copy of src/tests/prompts/configs/contracts/scripts/tasks under `.tmp/b2/mut`, focused tests, `-x`, 2 workers)

| Id | Mutation | Focused tests | Result |
|---|---|---|---|
| M0 | origin control: `raise ImportError` in `ocr_supervisor` | `test_ocr_device_admission` | killed (harness imports the scratch copy) |
| M1 | ledger fit `>` to `>=` | `test_gpu_ledger` | killed |
| M2 | prune keeps dead, drops live | `test_gpu_ledger` | killed |
| M3 | total/capacity mismatch check removed | `test_gpu_ledger` | killed |
| M4 | `_REPLACE_MAY_BE_REFUSED = False` | `test_gpu_ledger` | survived, then **killed** by new `test_only_windows_reads_a_refused_replace_as_not_now` (on Linux the mutant equals the original) |
| M5 | worker `free >=` to `>` | `test_ocr_device_admission`, `test_ocr_worker_core` | killed |
| M6 | front host total `>` to `>=` | `test_ocr_device_admission` | killed |
| M7 | capacity share filter inverted | `test_resource_admission`, `test_host_service_set_b2` | killed |
| M8 | DINO host total `>` to `>=` | `test_dino_resources` | killed |
| M9 | OCR member loaded structurally only | `test_host_service_set_b2` | survived, then **killed** by new `test_an_ocr_member_its_own_service_would_refuse_fails_the_set` |
| M10 | DINO shape one-worker rule removed | `test_host_service_set_b2`, `test_dino_service` | killed |
| M11 | budgeted manager locality check removed | `test_local_filesystem` | killed |

### B2 Configuration audit

Each row lists its override (non-default) test and its refusal test.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Share mode `budgeted` | `<section>.resources.share` (DINO, OCR) | needs an enforced cap (`BUDGETED_ENFORCED_CAPS`) and `gpu_lease.host_service_set`; CPU stays `exclusive`; embedding table excludes it | none commits `budgeted` (8 GB stays `time_shared`, Q1 default) | `test_budgeted_share_loads_with_a_host_profile_and_maps_to_the_ledger_mode`, `test_a_budgeted_member_gets_its_need_and_the_gpu_capacity` / `test_a_budgeted_profile_without_a_host_file_is_refused`, OCR refusal row `share budgeted + host null`, `test_the_ledger_claim_is_required_exactly_for_a_budgeted_profile` | configurable |
| Lease timeout | `gpu_lease.lease_timeout_seconds`, `gpu_sharing.lease_timeout_seconds` | finite, > 0, below the deadline; no ceiling | all CUDA profiles | `test_lease_timeout_has_no_source_ceiling` (OCR 7200), wp12 3600.5/7200, `test_lease_timeout_has_no_ceiling` / 0, -1, inf, nan, missing rows (`test_lease_timeout_refusals`, OCR and wp12 refusals) | configurable |
| Host GPU totals | `configs/hosts/*.yaml` `gpus[].{id, vram_total_bytes}` | `host-resources/1`; positive ints; id 0-99 unique; runtime refuses total > device | `dev-8gb.example.yaml` (8546942976 measured), `gpu-host.example.yaml` (4 x 141000000000 unmeasured) | `test_the_committed_dev_host_validates_for_every_member`, resource-admission override (id 99, 40 members) / `test_members_that_do_not_fit_the_declared_total_are_refused`, `test_a_member_on_an_undeclared_gpu_is_refused`, id 100 and empty-list rows, fictional-total rows in `test_dino_resources` and `test_ocr_device_admission` | configurable |
| Host schema | `schema_version` | `host-resources/1`; `0.1` refused by name | both host files | load tests / `test_the_0_1_schema_is_refused_by_name`, wp12 boundary row | protocol-bound |
| Host member kinds | `members[].kind` | adds `dino`, `ocr`; `reranker` refused until B4 | dev-8gb (dino, ocr x2) | dev host test / `test_a_reranker_member_is_refused_by_name_until_b4` | configurable (`reranker`: refused) |
| Budgeted co-tenancy | host set | budgeted refused beside a member without `resources` (SAM 3, editor, VLM) | n/a | time_shared accepted in the same test / `test_a_budgeted_member_beside_a_member_without_resources_is_refused` | safety-bound (no byte budget to admit) |
| Ledger capacity | derived: host total minus idle bytes outside the group | `budgeted_capacity` | n/a | `test_idle_residency_outside_the_group_reduces_the_capacity`, `test_budgeted_capacity_*` / `test_two_budgeted_members_must_fit_together`, idle >= total refusal | derived from configurable values |
| Lock directory locality | `gpu_lease.lease_directory`, host `lease_directory`, store directory | allowlist on every platform | `./.tmp/gpu-leases` | `test_every_allowlisted_linux_type_is_admitted`, real Windows test / remote-type, UNC, drive-type, unknown-platform rows, `test_a_budgeted_profile_refuses_a_remote_ledger_before_any_file_exists` | safety-bound |
| OCR per-worker budget (F-S1) | `ocr.resources.gpu_vram_budget_bytes` | per worker; need `workers_per_gpu x (budget + reserve)` | H200 21474836480 x 2 + 4 GiB reserve each | `test_h200_per_worker_budget_keeps_the_pre_b2_effective_use` (arithmetic only: 48 GiB need; no static admission evidence, because the H200 OCR profiles carry `host_service_set: null` and `gpu-host.example.yaml` lists no `dino`/`ocr` member, so `admit_static` never ran on them) / existing budget refusals | configurable |
| OCR lease block (F-S2) | `ocr.gpu_lease.*` | as DINO; old `ocr.gpu_sharing` refused by name | 7 OCR profiles | `test_lease_timeout_has_no_source_ceiling` / `test_the_pre_b2_gpu_sharing_key_is_refused_by_name` (7 profiles), lease refusal rows | configurable |
| OCR worker device check (F-S4) | derived from `resources` | front re-decides with `allocator_fraction`/`admit_free`; worker copy pinned by property | n/a | `test_the_worker_rule_equals_the_shared_functions`, `test_the_front_re_decides_each_cuda_worker_with_the_shared_rule` / `test_an_inadmissible_device_is_refused`, malformed-report rows | safety-bound |
| DINO deployment bounds | `dino.max_batch_size`, `batch_window_seconds`, `max_queue_depth`, `max_images_per_request`, `request_timeout_seconds`, `close_timeout_seconds` | required; `ge`/`gt` kept; non-finite refused; no `le` | DINO examples | `test_dino_bounds_above_the_removed_ceilings_are_accepted` / `test_dino_bounds_refuse_invalid_values`, `test_dino_bounds_are_required` | configurable |
| Holder liveness | none (protocol) | holder lock only, no PID | n/a | `test_processes_co_reside_overflow_waits_and_a_killed_holder_is_reclaimed` / `test_no_lock_module_probes_process_ids` | protocol-bound |

**Retained literals in the changed path:**
- `LEDGER_PROTOCOL "gpu-lease/3"`, `LEDGER_NAME`, `LEDGER_LOCK_NAME`, the holder file grammar and `LABEL_PATTERN`: protocol-bound (ledger wire and file names).
- `LEDGER_MAX_BYTES 1 MiB`: protocol-bound (parser bound; larger refused, never truncated).
- `MAX_GPU_INDEX 99` and the `HostGpu` id <= 99 check: protocol-bound (`gpu-<i>` grammar `\d{1,2}`).
- `_REPLACE_MAY_BE_REFUSED`: protocol-bound (Windows sharing-violation semantics).
- `BUDGETED_ENFORCED_CAPS`, the DINO/OCR capability tables, `LOCAL_LINUX_FILESYSTEMS`, `LOCAL_DRIVE_TYPES`: safety-bound.
- `DINO_LEASE_LABEL`, `OCR_LEASE_LABEL`: protocol-bound (lease label vocabulary).
- `fake_total_bytes`/`fake_free_bytes` default `1 << 40` in `fake_ocr_worker` and the GiB sizes in tests: test-only.
- Host totals 8546942976 and 141000000000: configurable profile values (the second is unmeasured).
- No `defect` remains in the B2 key list.

### B2 stale hash scopes (U11)

- **Evidence manifests:** `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification` gained `gpu_ledger.py`, `local_filesystem.py` and `os_file_locks.py`. Their scope hashes changed, and `config.py`, `host_service_set.py`, `resource_admission.py`, `gpu_lease.py`, `store_instance.py`, `resource_settings.py` and `ocr_settings.py` bytes changed too (all listed in the four manifests; review F5). `dino_settings.py`, `dino_backend.py`, `dino_server.py`, `ocr_supervisor.py`, `ocr_server.py` and `ocr_worker_core.py` are in none of them.
- **Service profiles:** the eight changed profiles have a new `config_sha256`: `dino-dev-8gb` and all 7 OCR profiles.
- **Host files:** both host files changed.
- **Runtime golden digests:** unchanged.
- **Requalification:** any evidence bound to these scopes or profiles needs it; none is claimed.

### B2 handoff

- **Current status:** the B2 finish line is met on Windows, uncommitted; awaiting two fresh reviewers. Linux `flock` rows are `not_run` locally (Ubuntu CI). No GPU run.
- **What was already done:** progress 1-7 and the checks, mutants, audit and U11 sections above. Docs are updated.
- **What the next agent must do:**
  - review the high-risk surface: `gpu_ledger.py`, `os_file_locks.py`, `local_filesystem.py`, the `gpu_lease` budgeted path, `host_service_set`/`resource_admission`, the DINO/OCR wiring and the `config.DinoSettings` validator move;
  - the PM then dispatches Ubuntu CI.
- **What must not be repeated:** the batch runs above (record them `not_run`, superseded), and the first mutant run (invalid harness).
- **Risk for the PM:** any earlier mutant run that used `-c <worktree>/pyproject.toml` with a scratch `src` imported the worktree, not the mutant. Only path-loaded and subprocess tests would have seen the mutation, so such a run may overstate kills. An origin-control mutant detects this. Candidate lesson for `tasks/LESSONS_LEARNED.md` (PM's call).
- **PM decisions pending user review:** the H200 total is the datasheet figure; `reranker` is refused until B4; the marker protocol stays `gpu-lease/2`; host-file caps were removed; release writes nothing; the `test_h200_profile` B1 fixture failures.

## B2 fix round 1 report (Sonnet 5.5 implementer; head `6a46b630`; decisions 112, 130, 336; R-254, R-261)

**Plan (Step 0, `trivial`, findings given):** (1) `_prune` returns the dead holder files instead of deleting them; `_commit` deletes them only after a successful write. (2) All four callers use `_commit`. (3) The `except BaseException` and refused-write paths delete the new holder file only when the ledger on disk does not list it. (4) Tests: one per path, a Hypothesis property, the F2 test. (5) Docs F3-F6, mutants, lints.

**Change (`src/image_correction/gpu_ledger.py`):**
- `_prune` -> `_Pruned(changed, dead_files)`. Orphan files that no ledger lists are still unlinked at once, after the lock proof.
- `_commit(directory, records, pruned, *, force)` writes when `force or pruned.changed`, and only then unlinks `dead_files`. A refused write returns `False` and leaves them.
- Callers: capacity refusal, phase-lock busy, new admission (`force=True`) and `snapshot_ledger` all go through `_commit`.
- `_discard_unlisted_holder` replaces the two unconditional unlinks in `_admit_locked`. It reads the ledger and unlinks the holder file only if no entry lists it; an unreadable ledger proves nothing, so the file stays.
- **Sibling "interrupt between `os.replace` and `return hold`":** fixed, not just documented. The committed entry keeps its file, the lock is released, and the next admission prunes it by lock proof. If the ledger cannot be read, the file also stays and the lock proof cleans it later. Residual: a leftover orphan file until the next admission; no lockout.

**Tests** (`tests/unit/test_gpu_ledger.py`, 11 new):
- the reviewer's scenario;
- one test each for capacity refusal, busy phase lock, `snapshot_ledger`, interrupt after write, interrupt before write, unreadable ledger;
- the F2 test: `EBADF` from the holder probe keeps the entry live, `try_admit` returns `None` and `acquire` times out;
- Hypothesis `test_every_ledger_entry_keeps_its_holder_file_whatever_replace_is_refused`: admit, release, kill, snapshot with a refused replace. After each step every ledger entry has its holder file; at the end the full GPU is admitted, so there is no lockout.

**Docs:** `docs/gpu-execution.md` names `snapshot_ledger` as the operator's read-only recovery view (F3, not wired) and adds the exclusive-waiter fairness sentence (F4) and the commit-ordering rule. U11 list completed (F5). The H200 OCR audit row now says arithmetic only (F6). Module docstring of `gpu_ledger.py` states the ordering.

**Checks (each once):**
- `test_gpu_ledger.py`, `test_gpu_lease.py`, `test_evidence_hash_scopes.py` via `test_slot`, `-n 2`, worktree `src` (origin printed under the worktree): 189 passed, 2 skipped (Linux-only rows, `not_run` locally).
- `ruff check`: clean. `ruff format --check`: `2 files already formatted`. `flake8`: clean. `mypy` (repository config, `--platform win32` and `--platform linux`): `Success: no issues found in 329 source files` each.
- Mutants on a scratch copy (`PYTHONPATH` and `-o pythonpath` set to the scratch `src`; `test_zz_origin` asserting the scratch origin passed):
  - M1 unlink dead files before the write: killed.
  - M2 discard the holder file even when listed: killed.
  - M3 capacity refusal no longer commits: killed.
  - M4 busy phase lock no longer commits: killed.
  - M5 unexpected lock error counts the holder dead (reviewer's mutant A): killed.
  - M6 snapshot ignores a refused commit: killed.
  - The property test alone kills M1.
- `not_run`: Hypothesis `explore` profile, Linux `flock` rows (Ubuntu CI), re-running the B2 batch and its 11 mutants (superseded by the review), any GPU run.

**Configuration audit:** no new key, default or literal. `_REPLACE_MAY_BE_REFUSED` stays protocol-bound; `_Pruned`/`_commit` carry no deployment choice. Test-only literals (`GIB`, 6-byte capacities in the property): `test-only`.

**Handoff:** Current status: F1-F6 fixed, uncommitted. Next agent: re-review only `_prune`, `_commit`, `_discard_unlisted_holder`, the `_admit_locked` and `snapshot_ledger` call sites and the new tests. Do not repeat: the checks above. Open (PM): wiring `snapshot_ledger` into service-info.

## B2 fix round 2 report (Sonnet 5.5 implementer; decisions 112, 336; R-254; Step 0 `trivial`)

**Defect (review miss, bug class: unbounded reader of a shared file):** `read_ledger` called `json.loads` directly. Fixed in `src/image_correction/gpu_ledger.py`: `loads_bounded(raw.decode('utf-8'), max_depth=LEDGER_MAX_JSON_DEPTH, parse_constant=_refuse_constant)` (absolute `image_correction.json_depth` import, the form the reader inventory resolves; a relative import was reported `json_depth.loads_bounded`, `bounded: false`). `LEDGER_MAX_JSON_DEPTH = 5` (root, gpus, record, entries, entry) sits next to `LEDGER_MAX_BYTES`, `protocol-bound`, exported. `JsonDepthError` subclasses `ValueError` (`src/image_correction/json_depth.py:27`), so the existing `except (UnicodeError, ValueError, TypeError)` already raises `LedgerError` (cause kept); no new `except`.

**Inventory:** BOUNDED row `gpu_ledger.py` / `read_ledger` added in sorted position (between `generation_resume.py` and `gpu_preflight_profile.py`).

**Tests** (`tests/unit/test_gpu_ledger.py`): `test_a_ledger_nested_deeper_than_the_schema_is_refused_before_parsing` (3 cases: schema-shaped depth 7, 100000-deep recursion bomb, literal depth 6) asserts `LedgerError` caused by `JsonDepthError` from `read_ledger`, `try_admit` raising `LedgerError`, `GpuLeaseManager.acquire` raising `GpuLedgerError`, and the ledger bytes left untouched. `test_a_ledger_at_the_schema_depth_is_read` pins depth 5 as accepted.

**Sweep (`json.loads`, `json.load`, `yaml.*load`) over `local_filesystem.py`, `os_file_locks.py`, `host_service_set.py`, `resource_admission.py`:** only `host_service_set.py:149` `yaml.safe_load` (config file under `configs/hosts`, size-capped by `MAX_HOST_SERVICE_SET_BYTES`), already inventoried `YAML-separate`. No other reader.

**Checks (once):**
- `test_json_depth.py`, `test_gpu_ledger.py`, `test_gpu_lease.py`, `test_evidence_hash_scopes.py` through `test_slot`: 341 passed, 2 skipped (Linux-only, `not_run` locally), **1 failed: `test_closed_capability_inventory`**. A probe diff shows `expected-only: []` (my row matches) and one `actual-only` row: `knowledge_name_match.py` / `concept_name_keys` (`loads_bounded(evidence_document, ...)`). That row is not in this branch's fixture; main added it in `070579bc` (R3-CI-FIX3), so it arrives with the PM's merge. Not added here, to avoid a duplicate row on merge. The test is therefore not green on this branch alone; it should be green after merge.
- After the final test edit, only the 21 ledger tests (`-k "nested_deeper or schema_depth or corrupt_or_foreign"`) were re-run (pass); the four-file run was not repeated.
- `ruff check`: All checks passed. `ruff format --check`: "2 files already formatted". `flake8`: exit 0 (both on `gpu_ledger.py` and `test_gpu_ledger.py`). `mypy --platform win32` and `--platform linux` on `gpu_ledger.py`: "Success: no issues found in 1 source file" (CI runs mypy on the configured source tree; running it on the test file reports existing errors on unchanged lines such as `signal.SIGKILL` on win32, not touched here).
- Mutants (scratch copy `.tmp/b2-fix2/mut*`, `image_correction.__file__` asserted under it): M1 ceiling 5→6 survived the first test version (case built from the constant); the case was pinned to a literal depth of 6 and M1 is now killed (1 failed). M2 `loads_bounded` replaced by plain `json.loads`: killed (3 failed).

**Configuration audit:** no new deployment choice. `LEDGER_MAX_JSON_DEPTH`: `protocol-bound` (gpu-lease/3 schema depth). Test literals (6, 100000): `test-only`.

**Handoff:** Current status: fix applied, uncommitted. Next agent: merge `main` and confirm `test_closed_capability_inventory` is green. Do not repeat: the checks above. Scratch `.tmp/b2-fix2/` deleted.

## AUTO PROGRESS 2026-10-16T00:17:33+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources):
  - `## r3-service-resources-20261015`
  - `M configs/hosts/gpu-host.example.yaml`
  - `M configs/services/dino-dev-8gb.example.yaml`
  - `M configs/services/ocr-paddle-cpu.example.yaml`
  - `M configs/services/ocr-paddle-dev-8gb.example.yaml`
  - `M configs/services/ocr-paddle-h200.example.yaml`
  - `M configs/services/ocr-surya-dev-8gb.example.yaml`
  - `M configs/services/ocr-surya-h200.example.yaml`
  - `M configs/services/ocr-vlm-8gb.example.yaml`
  - `M configs/services/ocr.example.yaml`
  - `M src/image_correction/config.py`
  - `M src/image_correction/dino_backend.py`
  - `M src/image_correction/dino_server.py`
  - `M src/image_correction/dino_settings.py`
  - `M src/image_correction/flux2_private_http.py`
  - `... 36 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tasks/R3_SERVICE_RESOURCES_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_dino_resources.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_ocr_device_admission.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_ocr_supervisor.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_host_service_set_b2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/src/image_correction/host_service_set.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_gpu_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/support/ledger_holder.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/src/image_correction/gpu_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-service-resources/tests/unit/test_local_filesystem.py`
- last assistant text: Now the lint and type checks on everything changed:

## Batch 6: B3 Step 0

Brief 2026-10-17, Opus 5.5, worktree `r3-svcres-b3`, head `23a8bbd8`. Decisions 315, 364, 366, 371, 373; R-254, R-255, R-261. High risk: GPU and process lifecycle, editor and VLM loading. No source edit yet. Recall was run (build plus 5 searches); no B3 point is settled beyond 366, 373, Q1-Q5, U3 and the B1/B2 rows.

### B3 research evidence (primary sources, read-only)

| # | Question | Answer | Source |
|---|---|---|---|
| R5 | WeeLLM `vram_budget_gb` unit and use | **GiB (2^30).** `from_pretrained` pops `vram_budget_gb`/`ram_budget_gb` (`weebasepipeline.py:356-372`) and stores them as `BaseTransformerStreamer._global_*_budget_gb`. The streamer multiplies by `1024 ** 3` (`base_transformer_streamer.py:176, 236, 609, 663`; the VAE does the same at `autoencoder_kl_minimax_h3.py:337`). The project uses GiB too (`resource_envelope.GIB_BYTES = 1 << 30`, `gib_to_bytes`). Today's call path: `budget_gb` -> envelope `gib_to_bytes`, clamped to `int(total * maximum_vram_fraction)` -> `effective_bytes / GIB_BYTES` (`editor_service.py:1670`) -> child passes `vram_budget_gb - vram_reserve_gb` to WeeLLM (`flux2_editor.py:962`, `qwen21_editor.py:1556`). | WeeLLM 0.1.0 in `.venv` (installed source) |
| R6 | torch `set_per_process_memory_fraction` | torch **2.14.0+cu130**. The fraction must be a `float` in [0, 1]. The call runs `_lazy_init()` (CUDA context) and limits the caching allocator to `total_memory * fraction`. `get_per_process_memory_fraction` exists, so a test can read the order back. | `.venv/.../torch/cuda/memory.py:174-214` |
| R11 | Qwen3.5-2B maximum context, to classify `context_size le=262_144` | Open. Read the pinned GGUF metadata or the model card (official docs only). Until then the bound stays `defect` (U10). | to do in attempt 1 |
| M | Measured peaks (8 GB, board use including the CUDA context) | SAM 3: 2,994 MiB (`docs/sam3-transformers.md:59`). SDXL FP16 with offload, two-item batch: 7,254 MiB of 8,151 MiB (`docs/editors.md:22`). FLUX.2 Klein, budget 6.0/1.0: 6,110 MiB (`N032:24`). Qwen-Image d4: 7,754 MiB (`N033:50`). VLM: 2,328-2,350 MiB, measured at context 16,384 and stale for 28,672 (`docs/dev-8gb.md:15`). No torch allocator peak exists for SAM 3, SDXL or the VLM, and there is no H200 figure. | repository evidence |

### 1. Unknowns and failure modes

| # | Unknown or failure mode | Handling |
|---|---|---|
| V1 | "Heavy models refuse any sharing other than `exclusive`" conflicts with the 8 GB full profiles. `dev.yaml`, `r3-gen-8gb*`, `r1-*`, `flux2-klein-native-mask`, `qwen-image-2-1` and `linux-h200` run FLUX.2 and Qwen-Image on GPU 0 under `host_lease` (= `time_shared`) beside SAM 3, the VLM and SDXL. A full profile refuses `dedicated` (`config.py:9819-9825`), and `exclusive` never waits. Read literally, the rule makes FLUX and Qwen-Image unservable on 8 GB. | **Q1** |
| V2 | No committed profile has a byte budget for SAM 3, SDXL or the VLM. SDXL's envelope `effective_device` is only `minimum_device_vram_gb` (1 GiB), and nothing consumes it. An allocator cap chosen too low is a new OOM, which is a behaviour change. | **Q2**; the values are labelled unmeasured and requalified in the GPU round |
| V3 | Editor budget semantics. Old `weellm_vram_budget_gb` includes the reserve: WeeLLM streams within `budget - reserve`, and admission needs `free >= budget`. Under 366(3) the budget sits at allocator level with a separate reserve. | **Q3**: new budget = old budget - old reserve |
| V4 | The envelope clamps declared budgets silently (`maximum_*_fraction`, recorded only as `ResourceAdjustment`), and `minimum_*_gb` duplicate the host-total refusal. Neither is a 366 concept. | **Q3**: remove and refuse by name |
| V5 | SDXL RAM: today it has no child RSS cap (`max_process_rss_bytes=None`, `editor_service.py:1818-1822`). A required `ram_budget_bytes` must have an effect, or it becomes an ignored setting. | **Q3**: admission only (available host RAM >= budget); the RSS cap stays WeeLLM-only |
| V6 | VLM sizing check. llama.cpp has no hard cap (audit 3), WDDM has no per-process VRAM (R7), and the watcher is B5. Accepting `cap: watcher` now would be a setting with no effect. | **Q4** |
| V7 | Residency has two truths: `resource_residency`/`idle_grace_seconds`/`allow_warm_pool` (SAM 3, editor) versus `resources.lifecycle`. The execution warm pool keeps VLM replicas resident through `execution.gpu_sharing == vision.gpu_sharing` (`config.py:9852`). No committed profile enables a warm pool. | **Q5** |
| V8 | Child processes. The SAM 3 worker launch JSON has a fixed key set (`sam3_worker.py:62-74`), and the model loads in `TransformersSam3RuntimeLoader.__call__` (`from_pretrained` then `.to`, `sam3_adapter.py:161-171`). SDXL loads in `local_editor._load` (`AutoPipelineForInpainting.from_pretrained` then `.to` or offload, `local_editor.py:520-547`). Both take injectable torch and loader seams, so an ordering double is possible. | The fraction and `admit_free` run inside the loader, after `_lazy_init` and before the first `from_pretrained` (the snapshot `verify` step stays first) |
| V9 | Evidence shapes carry the GB floats: `ManagedListenerBudget` (`openai_images_editor.py:198-247`, inside capability evidence), the generation-evidence key list (`managed_service_server.py:607-614`), `edit_evidence_projection`, and the SAM 3 launch keys. | Shapes move to bytes; old evidence is stale (U11 list), never reinterpreted |
| V10 | The VLM topology moves from `placement`/`server_device`/`server_gpu_devices` (`CUDAn`) to `resources.device`/`gpu_ids`, and the adapter translates to `--device CUDAn`. For a sharded process, the per-GPU budget is that process's share on each GPU (`workers_per_gpu: 1`). The sharding knobs (`server_strategy`, `split_mode`, `tensor_split`, `main_gpu`) stay VLM keys. | Plan step 4; 8 files read the old keys (`config`, `qwen_service`, `host_service_set`, `gpu_preflight`, `reviewed_placement`, `count_qualification`, `qwen_smoke`, `b3_cluster_smoke`) |
| V11 | Windows versus Linux: process launch differs (SAM 3 uses a Windows job object), and `nvidia-smi` free memory is read the same way on both. | Unit tests patch both branches. Live runs are `not_run` |
| V12 | Scope size: 32 committed profiles (U11 list) plus the host file, and 4 section types. | Two internal commit points for the PM: (a) SAM 3 + editors, (b) VLM. Both stay in one batch and one review |

### 2. Questions (ranked by impact; each has a conservative default, logged as PM decision pending user review)

1. **Heavy-model share (V1).** May FLUX.2 and Qwen-Image take `exclusive` **or** `time_shared` (whole GPU while resident; the lease serialises them, as in the audit's 1x8 GB example), with only `budgeted` refused? The literal rule (exclusive only) would make every 8 GB full profile unable to serve them. *Proposed:* yes, `{exclusive, time_shared}`; `budgeted` is refused by name for heavy models.
2. **Budget values with no source today (V2).** *Proposed, all labelled unmeasured until the GPU round:*
   - 8 GB, SAM 3: budget 3 GiB (3221225472), covering the 2,994 MiB board peak.
   - 8 GB, SDXL: budget = board total - reserve = 8546942976 - 1073741824 = **7473201152**. The cap then fails only a run that would overflow the board anyway.
   - 8 GB, VLM (`cap: none`): budget 3 GiB.
   - All three: reserve 1 GiB; RAM is today's value, or 8 GiB where the service has none.
   - H200 and `gpu-host.example` members: the same SAM 3 / SDXL / VLM values (they fit 141e9).
   - Is a measured re-pin in the GPU round acceptable instead of a measurement first?
3. **Editor mapping (V3-V5).**
   - New `gpu_vram_budget_bytes` = (old `weellm_vram_budget_gb` - `weellm_vram_reserve_gb`) x 2^30; `gpu_reserve_bytes` = old reserve x 2^30. WeeLLM then receives exactly `budget_bytes / 2^30`, and free-memory admission is unchanged, so the result is bit-compatible.
   - `maximum_ram_fraction`, `maximum_vram_fraction`, `minimum_device_vram_gb` and `minimum_host_ram_gb` are removed and refused by name. A budget that does not fit is refused, never clamped.
   - SDXL `ram_budget_bytes` = today's effective host budget (`minimum_host_ram_gb` 4 GiB), enforced as admission only.
   - *Proposed:* yes to all three.
4. **VLM sizing check (V6).** Is this the right definition?
   - The table allows `cap: none` only; `watcher` is refused by name until B5.
   - Static: budget + reserve <= the device total (host total where declared).
   - At each replica start, under the lease: `nvidia-smi` free >= budget + reserve on every replica GPU (`discover_resource_inventory`), else `resource_limited`.
   - After readiness: the board-use delta per GPU must be <= budget + reserve, else the replica is stopped and the start fails `vlm_budget_exceeded`.
   - `budgeted` stays refused (`none` is not an enforced cap, B2).
   - *Proposed:* yes.
5. **Residency (V7).** Should the SAM 3 and editor `resource_residency`/`idle_grace_seconds`/`allow_warm_pool` be replaced by `resources.lifecycle` (`warm` + `idle_timeout_seconds`) plus the existing `warm_pool` block through `check_warm_binding`, with the old keys refused by name? `execution` stays unmigrated (outside B3), and `vision.resources.lifecycle.unload` must equal `warm` exactly when `execution.allow_warm_pool`. *Proposed:* yes (one truth). WeeLLM tables admit `on_drain` only, as today.

### 3. Key migration table (committed profiles; "all 8 GB" = the full profiles and service examples listed under U11)

| Section | Old key(s) | New key | Value per committed profile (cited source) |
|---|---|---|---|
| `segmentation`, `vision`, `editor.local`, `editor.local_services.*` | `device` / `placement` | `resources.device` | unchanged: `cuda` everywhere managed (read-only raw-YAML probe of `configs/**` excluding `hosts/`, `artifacts/` and `*.local.yaml`; the probe was deleted, and the values are restated in this table) |
| same | `gpu_ids` / `server_device` + `server_gpu_devices` (`CUDAn`) | `resources.gpu_ids` | `[0]`; `vlm.example`/`vlm-b3` `[2]`; `editor-sdxl.example`/`-b3` `[1]` (same probe) |
| same | `gpu_count`, `max_gpu_workers`, `max_cpu_workers` (cuda: 1) | `resources.workers_per_gpu` | `1` (all profiles: one child per slot, `max_gpu_workers == len(gpu_ids)`) |
| same | `worker_cpu_threads` | `resources.cpu_threads` | SAM 3 `1`; editors `2`; H200 SDXL `4`, H200 FLUX `8`. VLM: Q2 (no key today; propose `4`, which must reach `llama-server --threads`, or the key would be ignored; attempt 1 checks the current launch arguments) |
| FLUX.2, Qwen-Image | `weellm_vram_budget_gb`, `weellm_vram_reserve_gb` | `resources.gpu_vram_budget_bytes {gpu: (b - r) x 2^30}`, `resources.gpu_reserve_bytes` | 8 GB 6.0/1.0 -> `5368709120` / `1073741824`; `linux-h200` FLUX 64.0/4.0 -> `64424509440` / `4294967296` (Q3) |
| FLUX.2, Qwen-Image | `weellm_ram_budget_gb` | `resources.ram_budget_bytes` | 16.0 -> `17179869184`; `r3-gen-8gb*` FLUX 8.0 -> `8589934592` (decision 239); H200 64.0 -> `68719476736` |
| SDXL, SAM 3, VLM | (none) | `resources.gpu_vram_budget_bytes`, `gpu_reserve_bytes`, `ram_budget_bytes` | Q2 values; SDXL RAM `4294967296` (today's `minimum_host_ram_gb` 4.0, its effective envelope budget) |
| editors | `minimum_host_ram_gb`, `minimum_device_vram_gb`, `maximum_ram_fraction`, `maximum_vram_fraction` | removed, refused by name | today 4.0 / 1.0 / 0.85 / 0.85 (H200 FLUX 64.0 / 80.0) |
| editors | `resource_probe_timeout_seconds` | kept (probe deadline, not a resource) | 5.0 |
| all four | `gpu_sharing.{mode, lease_directory, lease_timeout_seconds, host_service_set}` | `resources.share` + `gpu_lease.{lease_directory, lease_timeout_seconds, host_service_set}` | `host_lease` -> `time_shared` (SAM 3/VLM 60.0, editors 120.0); `dedicated` -> `exclusive` + `gpu-host.example.yaml` (`sam3*`, `vlm*`, `editor-sdxl*` services) |
| all four | (none) | `resources.cap` | SAM 3, SDXL `allocator_fraction`; FLUX.2, Qwen-Image `library_budget`; VLM `none` |
| SAM 3, editors | `resource_residency`, `idle_grace_seconds`, `allow_warm_pool` | `resources.lifecycle.{unload, idle_timeout_seconds}` (Q5) | `unload_when_idle`/0/false -> `on_drain`/null everywhere |
| all four | (none) | `resources.lifecycle.release_proof` | `process_exit` (every worker is a child process or `llama-server`) |
| external sections | every key above | absent (`resources: null`, `gpu_lease: null`) | `external-*`, `services/correction.example` |

Removed keys are refused by name with their replacement (B1 `refuse_removed_resource_keys`); there is no fallback. The ignored `*.local.yaml` profiles are listed for the PM patch at handoff (read-only probe of the main checkout).

### 4. Fail-closed invariant (allowlist form)

A SAM 3, VLM or editor worker touches a GPU only when all of these hold:
- its own section's `resources` + `gpu_lease` block validates against that service's capability table:
  - SAM 3 and SDXL: cap `allocator_fraction`; share `exclusive|time_shared|budgeted`; unload `on_drain|warm` (warm only with `warm_pool`); proof `process_exit`;
  - FLUX.2 and Qwen-Image: cap `library_budget`; share per Q1; unload `on_drain`; proof `process_exit`;
  - VLM: cap `none`; share `exclusive|time_shared`; unload `on_drain`, or `warm` only with the execution pool; proof `process_exit`;
  - CPU: cap `none`, share `exclusive`;
- no removed key is present;
- `budget + reserve <= device total`;
- `free >= budget + reserve`, checked after the lease and before load;
- SAM 3 and SDXL: the child has called `set_per_process_memory_fraction(allocator_fraction(budget, reserve, total, device_total_bytes=total))` before the first `from_pretrained`;
- WeeLLM: the call receives exactly `budget_bytes / 2**30` VRAM and `per_worker_ram_bytes / 2**30` RAM;
- VLM: the replica passed the free-memory check, and its post-ready board delta is <= budget + reserve.

Every other state refuses with a named code before any weight is placed; a budget is never clamped, substituted or defaulted.

### 5. Tracked tests (attempt 1; pre-mortem classes 5, 7, 21, 22, 23, 24, 25, 26, 29)

- **Bit-compatibility:** `test_weellm_arguments_equal_before_and_after_migration[<profile>/<route>]`, one row per committed FLUX/Qwen route (16 routes: dev 3, r3-gen-8gb 3, r3-gen-8gb-correction 3, flux2-klein-native-mask 2, qwen-image-2-1 2, linux-h200 1, r1-c06 1, r1-private-flux 1). It computes the old argument from the pre-B3 profile values, which are frozen in a test-only fixture with their source line, through the old formula: clamp at fraction 0.85, `effective/GIB - reserve`, RAM `per_worker/GIB`. It computes the new one from the migrated profile and asserts `==` on the float bits (`float.hex`) under the 8 GB (8546942976) and H200 (141e9) totals.
- **Allocator order (SAM 3 / SDXL):** `test_sam3_loader_sets_the_allocator_fraction_before_from_pretrained` and `test_sdxl_loader_sets_the_allocator_fraction_before_from_pretrained`. A recording torch/loader double asserts the call order `_lazy_init`-equivalent -> `get_device_properties` -> `mem_get_info` -> `set_per_process_memory_fraction(budget/total)` -> `from_pretrained`. Each also has a refusal row: free one byte under -> `resource_unavailable` and no `from_pretrained`; a host total above the device total is refused.
- **Child payload:** `test_sam3_worker_launch_carries_budget_and_reserve_bytes` (strict ints, unknown or missing key refused).
- **Heavy share:** `test_heavy_models_refuse_budgeted` (+ `time_shared`, per Q1), parametrised FLUX/Qwen x share.
- **VLM:** `test_vlm_refuses_watcher_until_b5`, `test_vlm_replica_start_needs_free_budget_plus_reserve`, `test_vlm_replica_stopped_when_board_delta_exceeds_budget`, `test_vlm_device_flag_from_gpu_ids` (replicated and sharded).
- **Per key:** override (non-default) and refusal (missing, invalid, float, bool, `"6GB"`) for every new key in each of the 4 sections; `test_removed_b3_keys_refused_by_name` (each old key, each section).
- **Ceilings:** `test_no_b3_source_ceiling` (AST scan of the changed models and child configs). Above-old-bound overrides: FLUX budget 120 GiB, RAM 1 TiB, 17+ VLM GPUs.
- **Host set:** `test_host_set_admits_sam3_editor_vlm_claims` (fit at equality, one byte over refused, exclusive conflict), `test_budgeted_beside_sam3_now_admitted_by_bytes`.
- **Residency:** `test_warm_lifecycle_needs_warm_pool` (SAM 3, SDXL), `test_weellm_refuses_warm`, `test_vision_warm_iff_execution_pool`.
- **Hypothesis properties:** byte <-> GiB round trip for every byte value that came from a former GB float (exactness); and old-versus-new envelope agreement whenever the clamp is inactive, against an independent oracle.
- **Migrated existing suites** (shape only): SAM 3, editor, VLM, host set, wp12, b3 cluster, config sweeps, golden digests (re-pinned with old -> new prefixes).

### 6. Evidence hash scopes made stale (U11)

None of this evidence is claimed after the change; each item needs requalification.
- `config_sha256` and YAML hashes of every migrated profile: `dev`, `linux-h200`, `evaluation/r3-gen-8gb{,-correction}`, `claude-vlm`, `external-{editor,embeddings,knowledge,openai-images,qwen,sam3,sglang-qwen-image-2-1,vllm-omni-flux2-klein,vllm-omni-flux2-klein-9b}`, `flux2-klein-native-mask`, `qwen-image-2-1`, `r1-{c06,gemini,private-flux,white-mug}`, `vlm-{llamacpp,sglang,vllm}`, `services/{sam3,vlm,editor-sdxl}{,-b3,-b3-single-gpu}`. Plus every authorization, placement proposal and job `config_hash` bound to them, and the 9 golden pins.
- `implementation_sha256` of the `flux-http`, `qwen-http`, `served`, `capacity-one`, `global-edit` and `gemini-reference` scopes: `config.py`, `editor_service.py`, `resource_envelope.py`, `flux2_editor.py`, `qwen21_editor.py`, `local_editor.py`, `openai_images_editor.py` and `managed_service_server.py` change.
- Shapes that change:
  - editor `edit_evidence_projection` bytes, i.e. every listener and Images Edit served evidence;
  - the generation-evidence key list;
  - `ManagedListenerBudget` inside FLUX/Qwen capability evidence (the files under each `capability_evidence_path` must be regenerated);
  - the SAM 3 launch payload and provenance;
  - VLM identity and settings digests that include topology keys;
  - B3 cluster and host-set reports; r1 manifests (`r1_cli_manifests` closure).

### 7. GPU parts that stay `not_run` on CPU

- The real allocator cap in SAM 3 and SDXL: an OOM at the cap, and no OOM at the Q2 values.
- WeeLLM streaming under the migrated bytes.
- VLM free-memory and board-delta checks against a real `llama-server` on 8 GB and H200.
- `nvidia-smi` on Linux/H200.
- 8 GB and H200 requalification of every stale evidence item above.
- Ubuntu CI and the Windows+Ubuntu dispatch (the PM runs them).

### 8. Plan (after approval; two task-file lines per step)

1. Env + import-origin check. R11 (Qwen3.5-2B context) from official docs or GGUF metadata.
2. `config.py`: `resources` + `gpu_lease` in `SegmentationSettings`, `VisionSettings`, `LocalEditorSettings`. Derived read-only views (`gpu_ids`, `max_gpu_workers`, `gpu_sharing`, `device`) keep callers stable, as in B1. Per-service capability tables go in shape modules that keep the evidence scopes free of service imports. Removed keys are refused by name. B3 ceilings are removed and classified.
3. Editor envelope in bytes, without clamps, at the WeeLLM boundary. The child-config ceilings go; `ManagedListenerBudget` moves to bytes; the evidence key list is updated.
4. SAM 3 and SDXL children: budget/reserve fields; fraction plus `admit_free` in the loaders before `from_pretrained`.
5. VLM: `--device` from `gpu_ids`; sizing check in the replica start; watcher refusal.
6. `host_service_set`: sam3/editor/vlm claims carry `resources`; `admit_static` covers them.
7. Migrate the 32 profiles and the `gpu-host.example` members; re-pin the golden digests.
8. Tests (section 5), lint and mypy (win32 + linux), 5-10 mutants on a scratch copy, the audit, U11, the local-profile list, cleanup of `.tmp/b3`.

### 9. Finish line (checkable)

- Every committed profile loads with the new keys. Every removed key is refused by name (test).
- The WeeLLM equality test is green for all 16 FLUX/Qwen routes.
- The SAM 3 and SDXL ordering tests are green.
- The heavy `budgeted` refusal test is green.
- The VLM sizing and watcher tests are green.
- Each new key has an override test and a refusal test.
- The AST scan finds no B3 ceiling; each retained literal is classified.
- `ruff format --check`, `ruff check`, `flake8` and `mypy --platform win32/linux` are clean.
- 5-10 targeted mutants are killed, including an origin-control mutant.
- The golden digests are re-pinned with old -> new prefixes.
- The U11 list, the audit rows and the ignored-local-profile list are written.
- No process is left running, and `.tmp/b3` is deleted.
- Two fresh reviewers (high risk).

**Configuration impact:**
- New required keys: `resources.*` and `gpu_lease.*` in 4 section types.
- Removed and refused by name:
  - `gpu_sharing`, `placement`, `server_device`, `server_gpu_devices`;
  - `gpu_count`, `max_gpu_workers`, `max_cpu_workers`, `worker_cpu_threads`;
  - `weellm_{vram_budget,vram_reserve,ram_budget}_gb`, `minimum_{host_ram,device_vram}_gb`, `maximum_{ram,vram}_fraction`;
  - per Q5: `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`.
- Changed meaning (Q3): the editor budget excludes the reserve.
- New behaviour:
  - allocator caps in the SAM 3 and SDXL children;
  - VLM sizing check;
  - heavy `budgeted` refused;
  - silent clamps removed.

**PM decisions pending user review (defaults taken if unanswered):** Q1-Q5 as proposed; the two internal commit points (V12); `execution` stays legacy.

### B3 PM approval (2026-10-17; each item is a PM decision pending user review)

- **Q1 accepted:** heavy models (FLUX.2, Qwen-Image) take `exclusive|time_shared` and refuse `budgeted`.
- **Q2 accepted, with a hard constraint: no configuration that runs today may be refused.**
  - Budgets come from recorded VRAM evidence (`runs/`, `docs/note/`), cited. Only where none exists does the proposal apply, marked `unmeasured`.
  - The SDXL proposal (7473201152 + 1 GiB = the whole board) would always fail the before-start free check. The mapping must give a check identical to today's, proven by a test with the 8 GB numbers.
  - The 8 GB working set (FLUX.2, SAM 3, Qwen3.5-2B GGUF + mmproj, one heavy model at a time) must stay admitted.
- **Q3 accepted:** removed clamps and floors are refused by name; SDXL RAM is checked at admission only; the missing SDXL child memory cap is a residual.
- **Q4 accepted:** before the post-ready stop can act, the VLM budget must cover the real footprint at the committed `context_size` (cited), or be set high and marked `unmeasured`. A false stop is worse than a loose budget.
- **Q5 accepted:** lifecycle semantics unchanged (warm-pool approval rule; on-demand load and unload). Requires a behaviour-equality test.
- **R11:** read `context_length` from the pinned GGUF header if cheap; otherwise leave the bound and list it as open.
- **Checks:** run once (changed tests plus the inventory set), the WeeLLM equality test for every committed profile, ruff/format/flake8/mypy (win32, linux), 3-10 mutants. The report goes in `## Batch 6: B3 report`.

### B3 progress (implementer)

**Design fixed before code (PM decisions pending user review; the next agent after a compaction continues from here):**
- **Evidence for budgets** (8 GB, board use with baseline about 0-14 MiB; no allocator peak exists for SAM 3, SDXL or VLM):
  - VLM at the committed 28,672 context: 2,350 MiB (`docs/note/R3-phase-a0-measurements.md:74`, 2026-10-15; the context change `2c2ed68c` is 2026-10-13). `runs/wp13-vlm-requalification/wp13-final/summary.json` `peak_board_gpu_used_mib` 2340.
  - SAM 3: 2,994 MiB (`docs/sam3-transformers.md:59`).
  - SDXL with offload: 7,254-7,256 MiB of 8,151 (`docs/editors.md:22`, `tasks/R2_FINAL_GPU_PHASE_B_TASK.md:204`).
  - Idle board 0-14 MiB (`tasks/R1_C06_V07_QWEN_FIRST_LIVE_TASK.md:25`, phase E "0 MiB at both families' start").
- **Values (the free check is `free >= budget + reserve`, before this worker's own CUDA context):**
  - **SDXL 8 GB:** budget 7 GiB = 7516192768, reserve 0. The free check needs 7,168 MiB, and recorded runs reached 7,254 MiB from a <= 14 MiB baseline, so they had >= 7,240 MiB free. The allocator cap of 7 GiB is >= allocator peak whenever the CUDA context is >= 88 MiB (reasoned; allocator peak `unmeasured`).
  - **SAM 3 8 GB:** budget 3 GiB (>= the 2,994 MiB board peak, which includes the context), reserve 1 GiB.
  - **VLM 8 GB:** budget 3 GiB (>= 2,350 MiB), reserve 1 GiB. The post-ready stop triggers only above 4,096 MiB (1.74x the measured footprint).
  - **H200:** same values (unmeasured); SDXL on `linux-h200` has offload off, so its budget is 16 GiB (unmeasured).
  - **FLUX/Qwen:** budget = (old budget - old reserve) GiB, reserve = old reserve. The WeeLLM argument is `budget_bytes / 2**30`, and the parent free check `free >= budget + reserve` equals today's `free >= old budget`.
- **Where checks run:**
  - The editor parent keeps the nvidia-smi envelope (bytes, no clamp): host available >= `ram_budget_bytes`; per GPU, total >= budget + reserve and free >= budget + reserve.
  - Editors require one uniform per-GPU budget (the envelope admits one budget for all slots; refusal named; capability).
  - SDXL child: after `validate_device_dtype` and before the loader, `set_per_process_memory_fraction(allocator_fraction(budget, reserve, total, device_total_bytes=total), gpu)`. No second free check in the child: its own context already took memory.
  - SAM 3 child (`TransformersSam3RuntimeLoader.__call__`, before `from_pretrained`): fraction, then `mem_get_info` free >= budget (after its own context, so the reserve is already spent; there is no parent probe for SAM).
  - VLM parent (`QwenServerSupervisor` start, after the lease): nvidia-smi free >= budget + reserve per replica GPU; after readiness, board-used delta <= budget + reserve, else stop and fail `vlm_budget_exceeded`.
  - VLM needs a probe timeout: new `vision.resource_probe_timeout_seconds` (5.0, the editors' committed value) for managed CUDA.
  - VLM `cpu_threads` maps to `llama-server --threads` (new launch argument; value 4 unmeasured), so the key is effective.
- **Capability tables:**
  - SAM 3 and SDXL: cap `allocator_fraction`, share `exclusive|time_shared`. `budgeted` is refused in B3 because the SAM/editor lease paths do not pass a ledger claim (B2 `budget=`); refused by name.
  - FLUX and Qwen-Image: `library_budget`, `exclusive|time_shared` (`budgeted` refused as heavy).
  - VLM: `none`, `exclusive|time_shared` (`watcher` refused until B5).
  - Unload: `on_drain|warm` for SAM 3 and SDXL (warm only with `warm_pool`), `on_drain` for WeeLLM, VLM `warm` exactly when `execution.allow_warm_pool`.
  - Proof `process_exit` everywhere. CPU: `none`/`exclusive`.
- **Shape:** `resources` + `gpu_lease` fields replace the old keys.
  - Read-only properties keep the old names for callers: `device`, `gpu_ids`, `gpu_count`, `max_gpu_workers`, `max_cpu_workers`, `worker_cpu_threads`, `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`, `gpu_sharing`, VLM `placement`/`replica_device_groups`.
  - Removed keys are refused by name.
  - Child configs (`Flux2BackendConfig`, `Qwen21BackendConfig`, `ManagedListenerBudget`) carry bytes, with the `<= 64`/`<= 512`/`<= 16` ceilings removed. The floors (streaming >= 1 GiB, RAM >= 4 GiB) are kept, identical to today's.
- **R11 answered (2026-10-17, header bytes only):** a 10,943,081-byte metadata read of the pinned `models/qwen35-2b/Qwen3.5-2B-UD-Q2_K_XL.gguf` (GGUF v3, 46 keys) gives `qwen35.context_length` 262144 and `qwen35.block_count` 24.
  - `context_size le=262_144` (`VisionSettings`, `QwenServerConfig`) equals the trained context of the pinned artifact, so it is classified `artifact-bound` and retained.
  - Residual: when a second VLM artifact is pinned, derive the bound from its header.
  - `server_gpu_layers le=1000` and `main_gpu le=255` are not B3 resource keys: unchanged, listed as open `defect` candidates for a later token or VLM task.
- **Source edits done so far** (attempt 1, uncommitted; nothing has been run yet):
  - `config.py`:
    - `SegmentationSettings`, `VisionSettings` and `LocalEditorSettings` carry `resources` + `gpu_lease` (+ VLM `resource_probe_timeout_seconds`).
    - Read-only views keep the old names: `device`, `gpu_ids`, `gpu_count`, `max_*_workers`, `worker_cpu_threads`, `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`, `gpu_sharing`, VLM `placement`, `server_device`, `server_gpu_devices`; editor `vram_budget_bytes` (uniform).
    - Removed keys are refused by name: `SEGMENTATION_`, `VISION_` and `EDITOR_REMOVED_RESOURCE_KEYS`.
    - Capability tables: `SAM3_CUDA_`, `SDXL_CUDA_`, `WEELLM_CUDA_`, `VLM_CUDA_` and `CPU_PROCESS_CAPABILITIES`. The heavy-model `budgeted` refusal is named; VLM `watcher` is refused (B5).
    - VLM lifecycle `warm` iff `execution.allow_warm_pool`, with `idle_timeout_seconds == execution.idle_grace_seconds`.
    - Removed: `MAX_QWEN_GPU_DEVICES`, the `CUDAn` regex, `server_gpu_layers le=1000`, the `weellm_*`/`minimum_*`/`maximum_*` fields, `resource_probe_timeout_seconds le=60`.
    - WeeLLM floors kept: budget >= 1 GiB, reserve > 0, RAM >= 4 GiB.
  - `resource_envelope.py`:
    - `evaluate_resource_envelope(inventory, selected_device_ids, worker_ram_budget_bytes, device_vram_budget_bytes, device_vram_reserve_bytes, host_worker_count)`: no clamps, refuse-only.
    - Removed: `ResourceAdjustment*`, `gib_to_bytes`, `_normalize_fraction` and the 60 s probe cap.
    - The evidence shape lost `adjustments`.
  - Child configs (`Flux2BackendConfig`, `Qwen21BackendConfig`) carry `vram_budget_bytes` (excluding the reserve; None on CPU), `vram_reserve_bytes` and `ram_budget_bytes`.
    - Checked by `resources.validate_weellm_budget_bytes`; WeeLLM receives `resources.weellm_budget_gb(bytes)`.
    - `weellm_ram_cache_fits(paths, ram_budget_bytes)`; `editor_safetensors._materialization_budget_bytes` works in bytes.
  - `SdxlBackendConfig` and `Sam3AdapterConfig` gain `vram_budget_bytes`/`vram_reserve_bytes`:
    - `LocalSdxlInpaintBackend._cap_allocator` sets the fraction before the loader;
    - `sam3_adapter.cap_worker_allocator` sets the fraction, then `admit_free`, before `from_pretrained`.
  - `editor_service`: the envelope comes from the bytes; the registry checks that envelope equals settings and passes bytes to the child configs.
  - GB consumers migrated to bytes: `flux2_smoke`, `flux2_reference_smoke`, `flux2_private_http`, `flux2_service_concurrency_smoke`, `images_edit_qualification`, `qwen21_qualification` (config-hash keys renamed to `*_bytes`), `managed_service_server` digest list (`resources`, `gpu_lease`), `openai_images_editor.ManagedListenerBudget` (bytes, floors only).
  - `owned_service_events`: reasons `resource_limited`, `vlm_budget_exceeded`.
  - `qwen_service`: `QwenServerConfig.cpu_threads` -> `--threads`; `gpu_layers` without ceiling; `QwenReplicaSizing` (`admit` before spawn, `verify` after readiness; `QwenSizingError` -> startup reason, process stopped, lease released); `qwen_replica_sizing`; pool takes `inventory_probe`.
  - VLM readers: `b3_cluster_smoke` reads `resources.gpu_ids` and writes `resources.share` + `gpu_lease` for all GPU services; `VisionSettings.server_gpu_devices`/`server_device` return `None` off CUDA (the removed fields' values, so `count_qualification.ROUTE_VISION_FIELDS` fingerprints keep their values); `host_service_set` sam3/editor/vlm claims carry `resources` (admit_static covers them); `gpu_preflight`/`sam3_service` read the views (unchanged).
  - SAM 3 RAM effect: `Sam3AdapterConfig.ram_budget_bytes` (required int) and `admit_worker_ram` (available host RAM >= budget before `from_pretrained`, both devices; `out_of_memory`, probe failure `setup_required`). Value 4 GiB covers the 3,768,426,496-byte peak child RSS (`docs/note/N007...:86`, `docs/sam3-transformers.md:57`). `sam3_process` cpu_threads `<= 256` ceiling removed.
  - Profiles: generator `.tmp/b3/migrate.py` (expected bytes under `.tmp/b3/expected/`, `verify` mode) and `.tmp/b3/check_expected.py` (all 33 expected files pass `RuntimeSettings.model_validate`). Applied and byte-verified so far: `services/{sam3,vlm,editor-sdxl}{,-b3,-b3-single-gpu}`, `services/correction`, `claude-vlm`, `external-{embeddings,knowledge,openai-images,qwen,sam3,sglang-qwen-image-2-1,vllm-omni-flux2-klein,vllm-omni-flux2-klein-9b,editor}`, `vlm-{llamacpp,sglang,vllm}`, `r1-{white-mug,gemini-planner}`.
  - Lesson: an Edit with an empty `new_string` also removed the following newline; always keep an anchor line.
- **Still to do (in order):**
  - Profiles: DONE (33 byte-verified; all tracked runtime profiles load; generator fix: the decision-239 RAM comment sits on `ram_budget_bytes`). `qwen_replica_sizing` with `()` checked (RAM only).
  - Test migration (in progress; discovery run of 97 files: 678 failed, `.tmp/b3/pytest-d1.log`, summarized by `.tmp/b3/tblines.py`). Done: `config_factories` SAM block, `test_resource_envelope` (refuse-only), `test_config` (topology via `_vision_on_gpus`, removed-key refusals, CPU via `gpu_resource_overrides`), `test_flux2_editor`/`_generation`/`_a2`, `test_qwen21_editor`, Sam3AdapterConfig constructions, `test_local_editor.backend_config` SDXL defaults, `test_r3_precision_fix1` (allocator double + fraction-before-load ordering for SDXL and SAM), new SAM RAM/allocator tests in `test_sam3_adapter`.
  - Source fixes found by tests: `sam_count_dump.adapter_configs` took the route's CUDA budgets for a CPU/other-GPU sweep (now per device from `segmentation.resources`, refused when missing); `TransformersSam3RuntimeLoader(host_probe=...)` injectable.
  - Also done since: editor_safetensors/r3_precision/r3_stage_fix/precision probe/owner-tree doubles (rule: bytes = (old budget - old reserve) GiB), `test_editor_service_failure_contracts` (non-default 5.5/1.5/12 GiB, exact bytes, one-byte-short refusal), `test_editor_resource_admission` (resource patches), `test_external_openai_services` (ManagedListenerBudget bytes, GB record refused), `test_flux2_smoke` (`_flux_resources`, view fields).
  - Done after compaction: `test_flux2_service_concurrency_smoke` (RAM is per worker: two workers of 8 GiB), `test_flux2_reference_smoke`, `test_flux2_private_http`, `test_images_edit_{mock_contracts,served_evidence,qualification}`, `test_image_generation_followup` (digest field list = model fields), `test_qwen21_routes` (non-default bytes reach the child), `test_qwen21_qualification`, `test_r3_gen_8gb_profile`, `test_weellm_runtime_pin`, `test_b3_tls_qualifier`, `test_sam_count_dump`, `test_private_flux_evaluation`, `test_explicit_config_r255`, `test_h200_profile` (`_select_resource_gpus`), `test_qwen_service` CPU placement (+ `--threads`), `test_warm_pool_config` and `test_editor_warm_config` rewritten for `resources.lifecycle`.
  - Bug class swept (vacuous `model_copy(update=...)` on a removed key, now a property): found and fixed in `test_images_edit_qualification` (`device="cpu"`), `test_images_edit_served_evidence` (`gpu_sharing=None`; the lease-free CUDA listener is unrepresentable, now a refusal test), `test_private_flux_evaluation`; `test_concept_pool_loaders` is not B3.
  - Guard gap fixed: `test_warm_pool_config.warm_profile_problems` only recognised `resource_residency: warm_pool`; it now also guards `resources.lifecycle.unload: warm` (+ tests, incl. the unparseable form).
  - Allowlist: the editor/segmentation `allow_warm_pool` exemptions removed (now views).
  - New `tests/unit/test_b3_service_resources.py`: WeeLLM old-vs-new `float.hex` equality for the 16 committed listeners (table from `git show HEAD:configs/...`, completeness-checked), exact-GiB property, 8 GB working set admitted on the recorded 7,240 MiB free (one byte less refused), SDXL 7 GiB, H200 fit, capability refusals (budgeted, watcher, caps, proof), removed keys by name (all three maps), missing blocks, invalid bytes, no ceilings, SAM/VLM/SDXL overrides reaching consumers, VLM sizing admit/verify/supervisor order, count-dump per-device budgets.
  - `test_config` segmentation refusal params were vacuous (partial payloads); now full managed payload + positive control; `cpu_threads 65` accepted (ceiling gone).
  - Ignored local profiles (read-only probe `.tmp/b3/local_profiles.py` of the main checkout): only `configs/claude-vlm.local.yaml` `segmentation` has removed keys (device cuda, gpu_ids [0], workers 1/1, threads 1, unload_when_idle, grace 0, no warm pool, host_lease 60 s); the other 21 have no B3 section.
  - d2 run (`.tmp/b3/pytest-d2.log`): 103 failed / 6378 passed. Fixed since: `test_qwen_warm_pool` (`vision.resources` lifecycle bound to the pool, `gpu_lease`, `_ample_inventory` double for the `cap: none` sizing, three new lifecycle-coupling refusals). Remaining files: editor smoke/concurrency smoke (SDXL budget defaults), b3_cluster_smoke, support_preview*, h200 (971, 914), editor/sam3 warm pool, wp12*, flux2_generation, runtime_pins, qwen_service (2), count_qualification:1499, singles.
  - d3/d4/d5 (23 failing files): all green after fixes. Source fixes found: `editor_smoke._backend_config` passed no SDXL budgets (live SDXL qualification would fail on GPU); VLM device check compared ascending `resources.gpu_ids` to the host-order `execution.gpu_ids` (now set equality; Q2); `VisionSettings` `devices or ()` (mypy). Key-effect allowlist: 3 `gpu_sharing` derivations added, `replica_device_groups` removed. Inventory set + new file green (i2). Checks done: format/ruff/flake8 clean, mypy win32+linux `Success: no issues found in 367 source files`. Mutants M0-M10: all killed (M7 after the new per-GPU budget test). Docs done: configs/README, deployment, gpu-execution, N012/N027/N039/N067, scaling design, note index, implementation-notes B3 entry.
  - Remaining: profile-sweep files not in list1 (`list8.txt`), the `## Batch 6: B3 report`, final `ruff format --check`, cleanup `.tmp/b3`.
  - Earlier next step (done): rerun the d2 failures (list3), fix, `list2.txt` (new file + inventory set), checks, mutants, docs (B2 did docs in-attempt: `configs/README.md`, `docs/editors.md` 6, `docs/deployment.md`, notes N012/N027/N039/N052/N067, `R3-service-resources-audit`, `R3-service-scaling-design`, `implementation-notes.md`), report.
  - Tests (migrate existing + new per Step 0 section 5); checks; report.
- **Profiles:** a generator under `.tmp/b3/` computes the exact Edit operations (`replace_all` only where every occurrence is a target) and the expected file bytes. The edits are applied with Edit, then compared byte for byte.

## Batch 6: B3 report

**Result.** SAM 3, the VLM and the editors (SDXL, FLUX.2, Qwen-Image) read the shared `resources` + `gpu_lease` blocks. All 33 committed profiles with these sections are migrated, and every removed key is refused by name. Editor budgets are integer bytes, and WeeLLM receives bit-identical arguments for all 16 committed listeners. SAM 3 and SDXL cap their allocators before the model loads. The VLM has a sizing check with `cap: none`; `watcher` is refused (B5). The B3 ceilings are gone. Windows CPU only, uncommitted; the PM commits.

### B3 checks (Windows 11, project `.venv`, test_slot, `-n 2`, each run once on its bytes)

| Check | Result |
|---|---|
| Discovery runs over the 97 touched or B3-reading files (`d1`, `d2`) | `d2`: 103 failed, 6378 passed, 31 skipped. All were migration fallout or the source defects below |
| Rerun of the 23 failing files (`d3` -> `d5`) | `d4` 3 failed, 2001 passed, 4 skipped; then the last 3 files `934 passed` |
| New file plus inventory set (`test_b3_service_resources`, `test_auto_reference_reader_inventory`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_json_inventory_indirection`, `test_sqlite_driver`) | first run: 5 failed (3 key-effect rows, 2 new-test fixtures); after the fixes, the 2 affected files `113 passed`; new file after the M7 test `89 passed` |
| Doc-reading and vision config files (`test_service_signals`, `test_editor_route_profiles`, `test_config`, `test_wp12_vlm`, `test_editor_smoke`, `test_wp12c_docker_compose`) | `451 passed` |
| Profile sweeps not in the discovery list (31 files over `configs/**/*.yaml`, golden digests, SAM sweep) | `9 failed, 5465 passed, 37 skipped`: the 9 golden pins only; re-pinned, then `test_auto_reference_off_golden` green |
| WeeLLM old-vs-new equality, every committed profile | `test_weellm_receives_bit_identical_budgets_after_the_byte_migration` (16 rows, `float.hex`) and `test_the_equality_table_covers_every_committed_weellm_listener`: green |
| `ruff format --check` (83 changed or new `.py`) | first run `10 files would be reformatted, 72 files already formatted`; diffs applied by hand with Edit; final `83 files already formatted` |
| `ruff check` | first run `Found 12 errors.` (E501 x11, RUF043 x1); final `All checks passed!` |
| `flake8` | first run 11 x E501; final exit 0 |
| `mypy --platform win32` / `--platform linux` (project scope) | first run 3 `arg-type` errors (`len` of an Optional in `VisionSettings`); final `Success: no issues found in 367 source files` on both |
| Leftover processes (`Win32_Process`, command line with the worktree) | none besides the tool's own shell |

**Source defects found by the tests and fixed (bug-class sweeps recorded):**
- `editor_smoke._backend_config` built the SDXL child config without the B3 budgets, so the live SDXL qualification would have failed on a GPU. Sweep: every `SdxlBackendConfig`/`Sam3AdapterConfig`/`Flux2BackendConfig`/`Qwen21BackendConfig` construction in `src` and `scripts`. The others pass the budgets or deserialize a full payload.
- The VLM device check compared ascending `resources.gpu_ids` with the host-order `execution.gpu_ids`, so a host list `[1, 0]` that runs today was refused (Q2). It now compares the sets. Found by the Hypothesis test in `test_h200_profile`.
- `VisionSettings` called `len()` on the Optional device view (`devices or ()`). A CPU `sharded` VLM now gets the named refusal instead of a `TypeError`.
- Test bug class: vacuous `model_copy(update=...)` on a removed key, which is now a property. Fixed in `test_count_qualification` (device drift now moves `resources`), on top of the earlier three. Sweep: grep of every removed-key override in `tests/`; the remaining hits are `execution`, concept-pool or ResourceManager keys (not B3).

### B3 mutants (decision 110; scratch copy of src/tests/prompts/configs/contracts/scripts/tasks/docs under `.tmp/b3/mut`, `-o pythonpath=<scratch>/src`, focused tests, `-x`, 2 workers)

| Id | Mutation | Focused tests | Result |
|---|---|---|---|
| M0 | origin control: `raise ImportError` in `resource_envelope` | `test_b3_service_resources` | killed (the scratch copy is what is imported) |
| M1 | `weellm_budget_gb` divides by 1e9 | new file | killed |
| M2 | `weellm_budget_gb` floor-divides | new file, `test_flux2_editor`, `test_qwen21_editor` | killed |
| M3 | envelope device need drops the reserve | new file, `test_resource_envelope` | killed |
| M4 | host RAM need not multiplied by the worker count | `test_resource_envelope`, `test_flux2_service_concurrency_smoke` | killed |
| M5 | VLM admit ignores the reserve | new file | killed |
| M6 | VLM post-ready check gets 1 GiB of slack | new file | killed |
| M7 | count dump takes the first dump GPU's budget for every GPU | new file, `test_sam_count_dump` | survived, then **killed** by the new two-budget assertion in `test_the_count_dump_takes_each_device_budget_from_segmentation_resources` |
| M8 | VLM idle-timeout equality check disabled | `test_qwen_warm_pool` | killed |
| M9 | SDXL allocator cap call removed | `test_r3_precision_fix1`, `test_local_editor` | killed |
| M10 | VLM device check back to order equality | `test_h200_profile` | killed |

### B3 Configuration audit

Each row lists its override (non-default) test and its refusal test. Section abbreviations: S = `segmentation`, V = `vision`, E = `editor.local` / `editor.local_services.*`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Device and GPU selection | S/V/E `resources.device`, `resources.gpu_ids` | B1 `ResourceSettings` (unique ascending ids; budget keys equal ids); subset of `execution.gpu_ids`; the VLM equals that set | `[0]`; `vlm*` `[2]`; `editor-sdxl*` `[1]` | `test_every_managed_section_follows_an_explicit_multi_gpu_selection`, `test_editor_service_gpus_must_be_a_subset_of_the_host_gpus` (Hypothesis), `test_a_report_of_another_vlm_device_is_refused` / `test_a_missing_resources_or_lease_block_is_refused`, the `outside execution.gpu_ids` rows | configurable |
| Workers | `resources.workers_per_gpu` | `worker_count = max(len(gpu_ids), 1) x workers_per_gpu`; editors need one per GPU (WeeLLM) and concurrency >= workers | `1` | CPU `workers_per_gpu: 2` in `test_cpu_float32_selection_reaches_pipeline_device`; `test_two_flux_workers_each_receive_the_per_worker_host_budget` / "one worker for every selected GPU" row | configurable |
| Per-GPU VRAM budget | `resources.gpu_vram_budget_bytes` | strict int > 0, no ceiling; WeeLLM >= 1 GiB (floor kept from pre-B3); editors uniform across GPUs | SAM 3 / VLM 3 GiB, SDXL 7 GiB (8 GB) / 16 GiB (H200 no offload), FLUX/Qwen (old b - r) GiB | `test_non_default_{sam3,vlm,sdxl}_resources_reach_*`, `test_budgets_above_the_removed_ceilings_are_accepted` (1<<50) / `test_an_invalid_byte_budget_is_refused` (0, float, wrong keys, WeeLLM floor) | configurable |
| GPU reserve | `resources.gpu_reserve_bytes` | int >= 0; WeeLLM > 0 | 1 GiB (SDXL 0) | same override tests / `gpu_reserve_bytes 0` WeeLLM row | configurable |
| Host RAM budget | `resources.ram_budget_bytes` | int > 0 per worker; WeeLLM >= 4 GiB; admission `available >= budget x workers` | SAM 3 4 GiB, VLM 4 GiB, SDXL 4 GiB, FLUX 16 GiB (r3-gen 8 GiB) | SAM `admit_worker_ram` tests, `test_two_flux_workers_*`, SDXL `per_worker_host_ram_bytes` / `ram_budget_bytes 0`, `1.5`, WeeLLM `(4<<30)-1` rows | configurable |
| CPU threads | `resources.cpu_threads` | int >= 1, no ceiling (old SAM `<= 256` removed) | SAM 1, editors 2 (H200 4/8), VLM 4 | VLM CPU `--threads 3` (`test_qwen_service`), SDXL `cpu_threads 3`, `test_segmentation_worker_threads_have_no_source_ceiling` (65) / B1 `cpu_threads` refusals | configurable |
| Share mode | `resources.share` | capability tables: SAM 3/SDXL/FLUX/Qwen/VLM `exclusive|time_shared`; CPU `exclusive`; `budgeted` refused (heavy, Q1; SAM/SDXL: no ledger claim in their lease path) | `time_shared`; `exclusive` in `services/*` | `test_full_profile_cannot_use_dedicated_gpu_sharing` (exclusive), `test_a_budgeted_member_beside_sam3_admits_the_sam3_bytes` / `test_a_resource_choice_the_service_cannot_honour_is_refused` (budgeted rows) | configurable |
| Cap kind | `resources.cap` | SAM 3/SDXL `allocator_fraction`, WeeLLM `library_budget`, VLM `none`; `watcher` refused until B5 | as listed | ordering tests (`test_r3_precision_fix1`, `test_sam3_adapter`) / cap refusal rows incl. `watcher` | configurable (table safety-bound) |
| Lifecycle | `resources.lifecycle.{unload, idle_timeout_seconds, release_proof}` | SAM 3/SDXL `on_drain|warm` (warm needs `warm_pool`), WeeLLM `on_drain`, VLM `warm` iff `execution.allow_warm_pool` with equal grace; proof `process_exit` | `on_drain`/null/`process_exit` | `test_warm_pool_config`, `test_editor_warm_config`, `test_sam3_warm_pool`, `test_editor_warm_pool`, `test_qwen_warm_pool` (warm 45/600/0.2 s) / pre-B3 keys refused, WeeLLM warm refused, the three VLM coupling rows, `release_proof` row | configurable |
| GPU lease | S/V/E `gpu_lease.{lease_directory, lease_timeout_seconds, host_service_set}` | B1 `GpuLeaseSettings`; required for CUDA; below the deadline; dedicated needs a host set and a null timeout | `./.tmp/gpu-leases`, 60 s (SAM/VLM), 120 s (editors) | wp12 `12.5` s + other directory, b3-cluster wait map / missing (`requires an explicit gpu_lease block`), 3600 s, external lease rows | configurable |
| VLM probe deadline | `vision.resource_probe_timeout_seconds` | > 0, required for managed CUDA; no ceiling (editor `le=60` removed) | 5.0 | `test_non_default_vlm_resources_reach_the_replica_sizing` / missing-key row | configurable |
| VLM sizing | derived from `vision.resources` | admit before spawn (`free >= budget + reserve`, host RAM); post-ready delta <= budget + reserve, else stop + `vlm_budget_exceeded` | n/a | `test_the_vlm_sizing_check_admits_exactly_budget_plus_reserve` / `..._refuses_a_replica_above_its_budget`, `test_the_supervisor_sizes_before_spawn_and_after_readiness` | safety-bound |
| Allocator fraction | derived (`allocator_fraction(budget, reserve, total)`) | set before `from_pretrained`; SAM 3 also child free and RAM checks | n/a | SDXL and SAM ordering tests / one-byte-short and non-empty-allocator rows | safety-bound |
| WeeLLM arguments | derived `resources.weellm_budget_gb(bytes)` | exact GiB float | 16 listeners (15 bit-identical to the old run; H200 FLUX is a new admission) | equality test + `test_the_weellm_gib_float_is_exact_for_every_byte_budget` (Hypothesis) / M1, M2 | artifact-bound (WeeLLM 0.1.0 multiplies by 1024**3) |
| Editor envelope | `resource_envelope.evaluate_resource_envelope` | refuse-only, no clamp; pre-B3 `adjustments` evidence refused | n/a | `test_the_8gb_working_set_stays_admitted_on_the_recorded_free_vram` (7,240 MiB; one byte less refused), `test_the_sdxl_8gb_free_check_is_the_measured_seven_gib`, `test_the_h200_profile_fits_its_board` / `test_pre_b3_envelope_evidence_with_adjustments_is_refused` | safety-bound |
| Count-dump budgets | derived from `segmentation.resources` per dump GPU | GPU without a budget refused | sweep example GPU 0 | two-budget assertion (M7) / `no GPU budget for the dump GPUs [1]` | configurable |
| Removed keys | S `device`, `gpu_ids`, `max_gpu_workers`, `max_cpu_workers`, `worker_cpu_threads`, `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`, `gpu_sharing`; V `placement`, `server_device`, `server_gpu_devices`, `gpu_sharing`; E the S keys plus `gpu_count`, `weellm_{vram_budget,vram_reserve,ram_budget}_gb`, `minimum_{host_ram,device_vram}_gb`, `maximum_{ram,vram}_fraction` | refused by name with the replacement | none | n/a / `test_every_removed_resource_key_is_refused_by_name` (every key, every section) | protocol-bound (schema) |

**Retained literals in the changed path:**
- `_WEELLM_BUDGET_UNIT_BYTES = 1 << 30`: artifact-bound (WeeLLM 0.1.0 multiplies by `1024 ** 3`, research R5).
- `VisionSettings.context_size le=262_144` (`QwenServerConfig` too): artifact-bound (pinned GGUF `qwen35.context_length` 262144, R11).
- WeeLLM floors (VRAM budget >= 1 GiB, reserve > 0, RAM >= 4 GiB): safety-bound, unchanged from the pre-B3 child checks. Residual: re-derive them from WeeLLM source when a second WeeLLM version is pinned.
- `MAX_GPU_DEVICE_COUNT 64`, `MAX_CAPACITY_BYTES`: protocol-bound (inventory parser bounds, pre-existing).
- Capability tables (`SAM3_CUDA_`, `SDXL_CUDA_`, `WEELLM_CUDA_`, `VLM_CUDA_`, `CPU_PROCESS_CAPABILITIES`) and the removed-key maps: safety-bound and protocol-bound respectively.
- `server_main_gpu le=255`: not a B3 key; unchanged; open `defect` candidate (llama.cpp main-GPU index bound) for a later VLM task.
- The GiB sizes, the 7,240 MiB free value and the 8546942976 board in tests: test-only, cited.
- No `defect` remains in the B3 key list.

### B3 behaviour changes (each a PM decision pending user review)

- The 85% clamps are gone: a budget is admitted exactly or refused. The H200 FLUX listener (60 GiB + 4 GiB on 141e9) is now admitted at its declared value. It is a new admission, not a preserved one: the old envelope refused it (`minimum_device_vram_gb: 80.0` above the requested 64.0), so only 15 of the 16 WeeLLM listeners are bit-identical (fix round 1, F3).
- `ram_budget_bytes` is per worker; the host needs budget x worker count.
- SDXL's 8 GB free check is 7 GiB (reserve 0). Recorded runs had >= 7,240 MiB free.
- SAM 3 RAM admission (4 GiB available) is new, and so is the child free-VRAM check after the cap.
- The VLM is launched with `--threads <resources.cpu_threads>` (4 committed, unmeasured), and its sizing check is new.
- The managed VLM devices must equal the set of `execution.gpu_ids`. The order of the host list no longer matters; replicas run in ascending GPU order.
- A SAM count dump takes each GPU's budget from `segmentation.resources` and refuses a GPU that has none. Pre-B3, a dump could run on GPUs the route profile did not list. The committed sweep example (GPU 0 dump, GPU 0 route) is unaffected.
- With SAM 3 on `resources`, the host-set "budgeted beside a member without a resources block" refusal can no longer be reached by a CUDA member; SAM 3 is admitted by its bytes instead. The branch stays as a defensive check.

### B3 stale hash scopes (U11)

None of this evidence is claimed after the change; each item needs requalification.
- **Profiles:** `config_sha256` of all 33 migrated profiles (Step 0 section 6 list), plus every authorization, placement proposal and job `config_hash` bound to them. All 9 golden pins were re-pinned (old -> new prefixes in `test_auto_reference_off_golden.py`).
- **Implementation digests:** the `flux-http`, `qwen-http`, `served`, `capacity-one`, `global-edit` and `gemini-reference` scopes. Changed bytes: `config.py`, `editor_service.py`, `editor_smoke.py`, `editor_safetensors.py`, `resource_envelope.py`, `resources.py`, `flux2_editor.py`, `flux2_smoke.py`, `flux2_private_http.py`, `flux2_reference_smoke.py`, `flux2_service_concurrency_smoke.py`, `qwen21_editor.py`, `qwen21_qualification.py`, `images_edit_qualification.py`, `local_editor.py`, `openai_images_editor.py`, `managed_service_server.py`, `owned_service_events.py`, `qwen_service.py`, `sam3_adapter.py`, `sam3_process.py`, `sam_count_dump.py`, `host_service_set.py`, `b3_cluster_smoke.py`. `test_evidence_hash_scopes` is green (no scope gained an unlisted import).
- **SDXL qualification and concurrency (fix round 1, F5):** `editor_smoke._implementation_sha256` covers `editor_smoke.py`, `local_editor.py`, `resources.py` and `editor_contracts.py`, and `_config_sha256` covers `asdict(SdxlBackendConfig)`, which gained `vram_budget_bytes` and `vram_reserve_bytes`. The bound SDXL reports (`runs/r3-gpu/.../sdxl-base`, `.../sdxl-service`, `dev.yaml` report hash `531ee342…`) are stale and fail closed at startup ("SDXL capability evidence is stale for this configuration"); requalify them in the GPU round.
- **Shapes:**
  - `ManagedListenerBudget` (bytes; GB records refused), so every FLUX/Qwen capability-evidence file must be regenerated;
  - the resource-envelope evidence (no `adjustments`);
  - `qwen21_qualification` config-hash keys (`*_bytes`);
  - the managed-service digest field list (`resources`, `gpu_lease`);
  - the SAM 3 launch payload (budget, reserve, RAM);
  - VLM settings digests (`resources`, `gpu_lease`, `resource_probe_timeout_seconds`);
  - B3 cluster and host-set reports.

### Ignored local profiles: exact patch keys for the PM

Read-only probe of the main checkout's 22 `*.local.yaml`. Only `configs/claude-vlm.local.yaml` needs a patch, in its `segmentation` section; the other 21 have no B3 section.
- **Remove:** `device`, `gpu_ids`, `max_gpu_workers`, `max_cpu_workers`, `worker_cpu_threads`, `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`, `gpu_sharing`.
- **Add** (its current values; budgets as in `configs/claude-vlm.example.yaml`):

```yaml
  resources:
    device: cuda
    gpu_ids: [0]
    workers_per_gpu: 1
    gpu_vram_budget_bytes: {0: 3221225472}
    gpu_reserve_bytes: 1073741824
    ram_budget_bytes: 4294967296
    cpu_threads: 1
    share: time_shared
    cap: allocator_fraction
    lifecycle: {unload: on_drain, idle_timeout_seconds: null, release_proof: process_exit}
  gpu_lease: {lease_directory: ./.tmp/gpu-leases, lease_timeout_seconds: 60.0, host_service_set: null}
```

### B3 `not_run`

- Every GPU part: the real allocator caps (an OOM at the cap, none at the committed values), WeeLLM streaming under the migrated bytes, and the VLM free-memory and board-delta checks against a real `llama-server`. 8 GB and H200 (reason: no GPU in scope for this task).
- `nvidia-smi` on Linux and H200, and the Linux `flock` paths. Ubuntu CI is canonical and the PM dispatches it.
- The full suite (worktree rule; CI is canonical).
- Requalification of every stale evidence item above (needs the GPU round).
- Superseded runs, not to be repeated: `d1` to `d4`, `i1` and `s1` (their fixed files were rerun green).

### B3 handoff

- **Current status:** the B3 finish line is met on Windows CPU, uncommitted. It awaits two fresh reviewers (high risk: GPU and process lifecycle, editor and VLM loading), then Ubuntu CI.
- **What was already done:**
  - source, profiles, tests, docs (configs/README, editors, deployment, gpu-execution, N012/N027/N039/N067, scaling design, note index, implementation-notes);
  - checks, mutants, audit, U11 and the local-profile list above;
  - `.tmp/b3` deleted at handoff (decision 109), so the logs, generators and probes cited in the progress notes no longer exist; their results are restated here.
- **What the next agent must do:**
  - review `config.py` (resource views, capability tables, VLM coupling), `resource_envelope.py`, the WeeLLM mapping (`resources.py`, `flux2_editor.py`, `qwen21_editor.py`), the SAM 3/SDXL allocator caps, `QwenReplicaSizing`, and `sam_count_dump.adapter_configs`;
  - the PM applies the `claude-vlm.local.yaml` patch and dispatches CI.
- **What must not be repeated:** the superseded runs listed under `not_run`, and the first mutant pass (M7 is now killed).
- **Residuals:**
  - SDXL child memory cap (Q3);
  - WeeLLM floor provenance;
  - `server_main_gpu le=255`;
  - the host-set "member without resources" branch is now defensive only;
  - the VLM threads value 4 and every `unmeasured` budget need GPU-round measurement.

## Batch 6: B3 fix round 1 report (Sonnet 5.5 implementer; decisions 112, 130, 315, 336; R-254, R-261)

Input: `tasks/R3_SERVICE_RESOURCES_B3_REVIEW.md` (Gemini and Sonnet findings F1-F6). Uncommitted on head `b9f81091`; no Git write.

| ID | Sev | Fixed | How |
|---|---|---|---|
| F1 | P2 | yes | `QwenReplicaSizing._inventory` wraps `ResourceProbeError` into `QwenSizingError("resource_limited")`; `admit()` and `verify()` both use it, so the child is still stopped and the telemetry reason is no longer `vlm_budget_exceeded` for a probe failure. No new startup reason (vocabulary unchanged). |
| F1 sweep | P2 class | yes | Error-type sweep of every B3 admission or probe path. **VLM:** fixed (above). **SAM 3** `cap_worker_allocator`: its CUDA queries (`memory_allocated`, `get_device_properties`, `set_per_process_memory_fraction`, `mem_get_info`) ran in the loader, outside the inference error mapping, so a `RuntimeError` escaped raw; now `Sam3AdapterError("setup_required")` with no driver text (RAM probe failure was already typed). **SDXL** `_cap_allocator`: already mapped to `LocalEditorError` (`setup_required` through the loader's `except Exception`, `resource_limited` for a non-empty allocator or a budget above the device); pinned by a new test. **Count dump:** a budget-less GPU is `DumpRunError` (tested); CUDA failures reach it as `Sam3AdapterError` through the same loader, so no extra path. |
| F2 | P2 | yes | Labelled `cuda_allocator_double` (`tests/support/precision.py`: `memory_allocated`, `get_device_properties`, `set_per_process_memory_fraction`, recorded fractions). Used in `test_local_editor.py` (four doubles) and, found by running the touched files outside the review's list, in `test_r3a1_prompt_settings.py`, `test_images_edit_transport.py` and `test_editor_step_telemetry.py` (same missing method: 6 more red tests). `test_sprint4_failure_contracts.py` built a CUDA launch payload without `vram_budget_bytes`/`vram_reserve_bytes` (1 more red test). The SDXL cap now has a passing assertion: fraction `7/8` on device 0 before the pipeline loads. |
| F3 | P3 | yes | Truthful wording: 15 of 16 listeners bit-identical; H200 FLUX is a new admission (old envelope refused it), unmeasured. `implementation-notes.md` B3 entry, `configs/README.md` editors bullet, this file's behaviour-change list and WeeLLM audit row. |
| F4 | P3 | yes | `docs/editors.md` (managed construction paragraph) and `configs/README.md` (managed editor paragraph) now describe refuse-only admission: RAM budget x workers, per-GPU budget + reserve, no minimums, fractions or clamp. |
| F5 | P3 | yes | SDXL qualification and concurrency evidence added to "B3 stale hash scopes (U11)" (bound `dev.yaml` report hash `531ee342…`; `editor_smoke`, `local_editor`, `resources`, `SdxlBackendConfig` changed), and to `implementation-notes.md`. Requalify in the GPU round. |
| F6 | P3 | yes | The 72 MiB margin (7 GiB vs the recorded 7,240 MiB free) is labelled in the five profile comments that carry the SDXL budget (`dev.yaml` and four `r1-*.example.yaml`; value unchanged), `configs/README.md` and `implementation-notes.md`. |

New tests (red first, then green): `test_a_failing_resource_probe_is_a_sizing_error_and_stops_the_child[1,2]` (6 red before the code fix across this and the SAM 3 test; the SDXL pin passed before and after, as the code was already typed), `test_a_cuda_failure_while_capping_the_allocator_is_a_setup_error` (4 params), `test_sdxl_allocator_cap_failures_are_typed_editor_errors`, plus the fraction assertion.

**Checks (run once on the final bytes, `test_slot`, `-n 2`, `ANTHROPIC_*` cleared):**
- changed and touched test files (24 files, first run): 1408 passed, 2 skipped, 7 failed (all the doubles above, fixed); rerun of the failed files plus the changed ones: 373 passed; sibling editor, SAM 3, host-set and WeeLLM files (21 files): 972 passed, 27 skipped (worktree `.venv` skips); `test_sam3_adapter` and `test_b3_service_resources` once more after the whitespace-only reformat: 148 passed.
- `ruff check`, `ruff format --check`, `flake8` on the 10 changed files: clean (after reformatting three long lines; the first pass flagged E501 and format on those three). `mypy` win32 and linux (full project, 367 files): no issues.
- Mutants (scratch copy `.tmp/b3-fix1/mut`, focused tests): M1 `_inventory` catches the wrong type, M2 `verify` bypasses the wrapper, M3 and M4 SAM 3 CUDA wrappers catch the wrong type, M5 SDXL cap call removed, M6 SDXL non-empty allocator accepted: 6 of 6 killed.

**Configuration audit:** unchanged by this round. No new key, default or literal; the three exception mappings reuse existing reasons and codes (`resource_limited`, `setup_required`). Literal classes unchanged.

**`not_run`:** every GPU part (real `nvidia-smi` failure, real CUDA error, live `llama-server`), Linux and the full suite (CI is canonical), Hypothesis `explore` (no grammar changed), requalification of the stale SDXL evidence.

**Handoff:** Current status: all six findings fixed, uncommitted; the PM commits. Done: code, tests, docs, checks above. Next agent: re-review only the F1 wrapper (`qwen_service.py` `_inventory`), the SAM 3 cap wrapper, the shared double and the four test files that use it, and the doc paragraphs. Do not repeat: the 24-file and 21-file runs on the same bytes. Scratch `.tmp/b3-fix1` is deleted.

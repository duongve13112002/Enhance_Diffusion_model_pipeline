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
| R2 | `msvcrt.locking` / `fcntl.flock`: release on process death, inheritance, NFS behaviour | B2, S4 | Open; existing use `gpu_lease.py:147-189` (byte-0 `LK_NBLCK`, `LOCK_EX|LOCK_NB`). Sources: CPython 3.12 `msvcrt` and `fcntl` docs, Microsoft `LockFileEx`/`_locking` docs, Linux `flock(2)`. |
| R3 | pydantic 2.13.5 (core 2.46.5): `StrictInt` refuses `bool`; `StrictFloat` accepts `int`?; `Mapping[int, int]` key coercion; frozen model with mapping field | A1 | **Answered (experiment, scratch probe):** StrictInt refuses `bool`/`float`; StrictFloat accepts `int` (600 -> 600.0); lax `Mapping[int,int]` coerces `True`/`1.0` to 1 (OCR's `type(x) is int` before-validator required); frozen model with a mapping field is unhashable; JSON dump stringifies int keys, reload gives ints. |
| R4 | `Retry-After` grammar (RFC 9110 section 10.2.3: HTTP-date or delay-seconds) | A1 | **Answered (code inspection; RFC not re-read, network barred):** repo precedent `scripts/r3_e2e/collect_references.py:2260` (delay-seconds or IMF-fixdate, 128-char bound). `parse_retry_after` takes ASCII delay-seconds only; HTTP-date -> `None` -> profile `cooldown_seconds` (documented narrowing; our services send delay-seconds). |
| R5 | WeeLLM `vram_budget_gb` unit (10^9 vs 2^30) and its use | B3 | Open; WeeLLM 0.1.0 `weebasepipeline.py:289-371` (N039). |
| R6 | Installed torch `set_per_process_memory_fraction` semantics and version | B3 | Open; audit marks version unchecked. |
| R7 | Windows per-process VRAM via `nvidia-smi`; Windows console control events in Python | B5, S2 | Open. |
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

## AUTO PROGRESS 2026-10-15T22:13:31+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources):
  - `## r3-service-resources-20261015`
  - `M configs/README.md`
  - `M src/image_correction/embedding_resources.py`
  - `M src/image_correction/managed_embeddings.py`
  - `M tasks/R3_SERVICE_RESOURCES_TASK.md`
  - `M tests/unit/test_b3_best_effort.py`
  - `M tests/unit/test_b3_cluster_smoke.py`
  - `M tests/unit/test_embedding_gemma2_config.py`
  - `M tests/unit/test_embedding_resources.py`
  - `M tests/unit/test_managed_embeddings.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\configs\README.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_managed_embeddings.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_embedding_resources.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_embedding_gemma2_config.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tasks\R3_SERVICE_RESOURCES_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_b3_best_effort.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_b3_cluster_smoke.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\src\image_correction\managed_embeddings.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\src\image_correction\embedding_resources.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-service-resources\tests\unit\test_cli.py`
- last assistant text: Fixing the docs: 'configs/README.md' line 237 and the B1 notes in 'implementation-notes.md' (line 3469).

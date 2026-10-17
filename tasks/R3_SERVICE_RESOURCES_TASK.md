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

## Batch 5: S1 Step 0

Sonnet 5.5 implementer, worktree `r3-svcres-s1`, head `23a8bbd8`; decisions 315, 364, 371, 373 (`/ready` keyed, `signals.ready_public` required, drain is S2), 336; R-254, R-255, R-261. Medium risk (protocol, readiness). Nothing in `src/`, `tests/`, `configs/` or `contracts/` is changed yet; read-only inspection only. Recall (`recall.py`) found no earlier answer for `ready_public`, `limit_concurrency` or `Retry-After` beyond the design note and N037.

### 1. Unknowns and ranked questions (defaults apply if the PM does not answer)

| # | Question | Evidence | Default |
|---|---|---|---|
| Q1 | Where does the live capacity block sit in `/v1/service-info`? Editor, SAM 3, VLM and embedding already use the key `capacity` for static limits; the editor's is pinned by exact-schema qualification and hashed evidence. | `editor_service.py:2004`, `images_edit_qualification.py:1266,2177,2244`, `flux2_private_http.py:1170,1198`, `images_edit_served_evidence.py:1187`, `qwen21_qualification.py:2151` | New key `signals` on every in-scope service: `{protocol: "service-signals/1", replicable, local_stores, capacity: {...}}`. Existing `capacity` keys stay byte-identical. OCR keeps its top-level `capacity` and `replicable` (shipped `ocr-v1`) and gains `signals` with the same block. |
| Q2 | Listener `limit_concurrency` counts open connections, so a service at its cap answers `/ready` with uvicorn's plain-text 503 and the acceptance row "saturated -> `/ready` answers" cannot hold. DINO, embedding, knowledge and correction pass cap + 1; SAM 3 and the editor cap + 1 (capacity-one editor cap + 2); VLM passes its operator value `max_open_connections`. | N037 (uvicorn 0.52.4 `h11_impl.py:224-229` swaps the app for a 503 responder); `ocr_server.py:364-365`; `managed_service_server.py:51-59,481`; `vlm_gateway.py:622-626` | Drop `limit_concurrency` for DINO, embedding, knowledge, correction, SAM 3 and the editor (OCR precedent; the app-level admission still bounds work). Keep VLM's configured `max_open_connections` and document that pollers count against it. Cost: edits `LISTENER_RESERVED_SLOTS` and the capacity-one editor qualification wording (`images_edit_capacity_one_qualification.py:20`), 14 test mentions in 8 files. |
| Q3 | Include OCR? It is already a served process with the front, but its `capacity()` lacks `unit`, `replica_id`, `retry_after_seconds`, `cold_start_*`, so `parse_ready_reading` returns unknown for it (S0 fixture `test_ocr_shaped_block_without_an_s0_key_is_refused`) and S3 could not dispatch to it. | `ocr_service.py:128-154`, `tests/unit/test_service_signals.py:33-70` | Yes: OCR adopts the same shared front (S0 keys, `Retry-After`, `/metrics`, `signals`), no behaviour change otherwise. |
| Q4 | Enforcing "`ready_public: true` only in a profile written for a load balancer". No profile field marks that. | decision 373 | Loader accepts `true` only when `service_profile` is a standalone kind (not null), every committed profile is `false` (tracked-profile sweep test). `/ready` then answers exactly `{"ready": bool}`; capacity stays in keyed `service-info`. Consequence for S3: a body-less `/ready` is unknown to `parse_ready_reading`, so an S3 client of such an endpoint reads `signals.capacity` from `service-info`. |
| Q5 | Compatibility of existing routes and words. Correction serves `/health/live` (public) and the older `create_correction_app` has `/health/ready`; `wp8_contracts.ServeCommand.readiness_path`, `b3_cluster_smoke.py:1879` and tests read them. `/health` bodies say `alive`, `live`, `degraded`, `unhealthy`, `ok`; 28 matches in 19 files pin them. | `wp8_contracts.py:236-238`, `correction_production.py:146` | Keep every existing route and `/health` word (the HTTP status is the contract, scaling note section 2). Add `/health` (public) and `/ready` (keyed) beside `/health/live` on correction. Change only the status: `/health` 503 where it is a static 200 today and the service is failed or closed. Moving readers to the new routes is a later batch. |

Other unknowns (no question, assumption stated):
- **Prometheus text format:** no primary source is in the repo and `prometheus_client` is not installed. I will use `text/plain; version=0.0.4; charset=utf-8` with `# TYPE <name> gauge` lines and label it `assumption` (documented in my knowledge, not verified offline; no network allowed).
- **`loading` flag:** exposed by DINO/OCR service state only. Where a service has no loading flag the block reports `loading: false` and the contract says "not tracked".
- **`unit`:** I read it as the unit of `queue_*` and `slots_*` (`requests_*` are always requests): DINO and OCR `images`, others `requests`; for correction one unit is one job.
- **`cold_start_*`:** S6 measures; S1 reports `cold_start_seconds_last: null`, `cold_starts_total: 0` (valid per the S0 invariant), labelled unmeasured in the contract.
- **`retry_after_seconds` committed value:** none was given by the user. I propose `5` in every committed profile (PM decision pending user review); `metrics_enabled: false`, `ready_public: false` everywhere.
- **`starting` has no HTTP-observable producer today:** uvicorn runs `lifespan.startup()` (`server.py:107`) before it creates the listening socket (`server.py:145`), so correction's `dispatcher.recover()` and every `load()` in a lifespan finish before any request. Same ordering fact, read in the installed uvicorn 0.52.4 (documented source). `starting` and `draining` therefore exist in the front and are tested with a labelled double source; no S1 service produces them (S2 `begin_drain`, S5 always-resident backends).
- **No key configured:** a loopback dev profile without `inbound_api_key_file` serves `/ready` and capacity unauthenticated, as it already serves `service-info`. Existing posture, noted in the contract, not changed.

### 2. Served processes and inventory

Every `run_listener` caller: `correction_production.py:1433`, `dino_server.py:419`, `embedding_server.py:629`, `knowledge_server.py:496`, `managed_service_server.py:472` (SAM 3 and editor), `ocr_server.py:357`, `vlm_gateway.py:615`. **Not adopted, with reason:**
- `api.py` (`app = create_app()`, Sprint 1 contract discovery, no listener, `/health/live` and `/health/ready` read `ServiceInfo`);
- `correction_api.py::create_correction_app` (no listener caller outside tests);
- `generation_jobs_api.py` (a router mounted into the correction app by `generation_entry.mount_generation_pipeline`; one process, covered by correction); there is no separate generation process (Images Generations is a route of the editor service, `editor_service.py:2300,2325`);
- `qwen_service.py` llama-server children (third-party loopback `/health`, behind the gateway).

| Service | Routes today | Cap / admission (where signals sit) | Origin of `starting` / `draining` / `failed` / `closed` | Auth path |
|---|---|---|---|---|
| DINO `dino_server.py` | `/health` (public; 503 on `cleanup_error_code` or `closed`, body `ok`/`unavailable`), keyed `/v1/service-info` | `DinoBoundary` counts every path including `/health` (503 `service_busy`); `DinoService.embed` own check (`requests`, `outstanding` vs `max_queue_depth`); `limit_concurrency` cap + 1 | `closed` = `snapshot()["closed"]`; `failed` = `_fault` (`cleanup_failed`); none for `starting`/`draining` | `wrap_inbound_app(bearer=True)`, public `{"/health"}` |
| Embedding `embedding_server.py` | `/health` (public; 503 `gpu_lease_stranded` / `backend_cleanup_failed`; words `alive`/`unhealthy`), keyed `service-info` with static `capacity` | `_EmbeddingBoundaryMiddleware` counts every path (503 `service_busy`); service queue `max_queue_requests`; `limit_concurrency` cap + 1; `server_workers` configurable (see risk) | `closed` = `snapshot().closed`; `failed` = `cleanup_error_code` or `healthy()` false (stranded lease) | bearer, public `{"/health"}` |
| SAM 3 `sam3_service.py` | `/health` (static `alive`), `service-info` keyed in the handler | `_RequestAdmission` in `/v1/segment` only (signals already outside); scheduler `max_queue_size`; listener cap + 1 | `closed` = `service.closed`; `failed` = `lifecycle_snapshot()["healthy"]` false (`_unhealthy`, `restart_required`, unhealthy worker) | `bearer=False`, raw header compared inside each handler (`authorize`) |
| Editor `editor_service.py` | `/health` static, keyed `service-info`, `/v1/step-telemetry`, `/v1/edit`, Images Edit, Generations | `_EndpointAdmission` plus a second capacity-one admission for mask-free global edit (`:1977`); listener cap + 1 or + 2 | as SAM 3 (`closed`, `_unhealthy`, `restart_required`) | raw header in handler; Images Edit and Generations use the `Bearer` form (`authorize(bearer=True)`) |
| VLM gateway `vlm_gateway.py` | `/health` static, keyed `/v1/models`, `service-info` (static `capacity`, `active_requests`, `replicas`) | `active >= max_concurrent_requests` inside the chat handler only; `limit_concurrency = max_open_connections` | `closed` = `pool.closed`; `failed` = a supervisor with `_stop_failed` (`QwenLeaseStrandedError`, needs an accessor); replicas start on demand | bearer, public `{"/health"}` |
| Correction `correction_production.py` + `correction_jobs_api.py` (+ generation extension) | public `/health/live`; keyed jobs API; generation `SERVICE_INFO_PATH` | `_OwnedRequestOperations` and dispatcher `_capacity` -> 429 `correction_admission_full`; listener cap + queue + 1 | draining-like = dispatcher/operations `_closing`; `failed` = a refused `recover()` ends the process in the lifespan; `starting` = `recover()` (unobservable) | bearer + gateway actor, public `{"/health/live"}` |
| Knowledge `knowledge_api.py`, `knowledge_server.py` | `/health` (public; `alive`/`degraded`/`unhealthy`, `sqlite` identity), keyed API | `_KnowledgeBoundaryMiddleware` counts every path (503 `service_busy`, 503 `service_shutting_down` from `_shutting_down`); listener cap + 1 | `shutting_down` = draining; `failed` = `health_reason()` / `SqliteSetupError` | bearer + `GatewayKeyActorAuthorizer`, public `{"/health"}` |
| OCR `ocr_server.py` (Q3) | `/health`, `/ready`, `service-info` | `OcrBoundary` with `SIGNAL_PATHS`; no `limit_concurrency` | `OcrService.state` (`failed` > `closed` > `draining` > `serving`) | bearer |

### 3. Design (one shared front, no per-service copies)

- **`service_signal_front.py`** (new, small): `SignalSource` Protocol (`state`, `fault_code`, `stranded`, `capacity_fields()` returning raw counts, `health_reason()`); builds the block through `CapacitySnapshot` (so an invalid block is a 503 with a fixed code, never a malformed 200); `register_signal_routes(app, source, signals, authorize)` for `/health`-status, `/ready`, `/metrics` (only when `metrics_enabled`); `with_retry_after(app, seconds)` pure-ASGI wrapper placed outside the boundary middlewares; `metrics_text(block)`; `signals_info(...)` for `service-info`. Each service supplies only a small adapter that reads its own counters.
- **`Retry-After`:** emitted on every 429 and on a 503 whose single-object JSON error code is in a fixed allowlist of transient codes (`service_busy`, `service_starting`, `service_shutting_down`, `store_capacity_exhausted`, `gpu_lease_conflict`, ...; final list taken from the codes grepped in the eight files). Value = the profile integer, plain decimal. No 2xx/4xx, no permanent 503 (`generation_disabled`, `unsupported_runtime`, `gpu_lease_stranded`), no body echo. The 503 body is peeked only when it is one message of at most 4096 bytes.
- **Outside the cap:** DINO, embedding and knowledge boundary middlewares skip counting for `GET`/`HEAD` on the exact paths of `SIGNAL_PATHS` (no prefix, no case folding, no trailing slash); SAM 3, the editor and VLM already count only inside their handlers.
- **`snapshot_ledger` in service-info (the queued item):** it takes the ledger mutex without blocking (`None` when busy), `mkdir`s the lease directory, creates `ledger.lock`, and rewrites `ledger.json` when it pruned a dead holder, so it is not read-only. Safe call, in `GpuLeaseManager.ledger_view()` (new, `budgeted` mode only, else `null`): (1) only from `/v1/service-info`, never `/ready` or `/health` (pollers); (2) off the event loop (`asyncio.to_thread`); (3) the directory must already exist (`is_dir()`), otherwise `{"state": "not_initialised"}` and nothing is created; (4) `None` -> `{"state": "busy"}`, `LedgerError` -> `{"state": "unavailable"}` (fixed codes, no message); (5) the output keeps per-GPU `vram_total_bytes`, `capacity_bytes`, entries' `label` and `need_bytes`, and omits holder tokens and paths; (6) the write happens only when a dead holder was pruned (existing `_commit` rule), so steady state is a read under the mutex. Budgeted-capable services in scope: embedding and DINO (DINO builds its manager inside `dino_backend.py:251`, so its view takes the directory from the validated lease settings, to be confirmed in code).
- **`replicable`:** `RuntimeSettings.replication()` (S4); correction and knowledge report `false` with their store names, the rest `true`.
- **Config:** root block `signals: {retry_after_seconds, metrics_enabled, ready_public}` in `RuntimeSettings`, required in every YAML profile exactly like S4's `scaling` (`config.py:11649`), added to `STANDALONE_COMMON_SECTIONS`, no default in a loaded profile (in-memory default only for test factories), `extra="forbid"`, strict types, `retry_after_seconds >= 0` with no upper bound (decision 315).

### 4. Fail-closed invariant (allowlist form)

1. Signal paths are exactly `{"/health", "/ready", "/v1/service-info", "/metrics"}`; `/health` is the only public path; `/ready` is public only when `signals.ready_public` is true (standalone profile); `/v1/service-info` and `/metrics` are always keyed; every other path keeps today's rules.
2. `/ready` answers 200 only when the source state is `serving`, `stranded` is false, no fault is set and the capacity block validates. Every other result, including an exception while reading counters, is 503 with a fixed `reason` in `{service_starting, service_draining, service_closed, service_failed, cleanup_failed}`. `saturated` alone never turns it into 503.
3. `/health` is 503 only for `failed`, `closed` or a stranded/cleanup fault; never for load, saturation, an unloaded model or `draining`.
4. A request is uncounted by the cap only when it is `GET`/`HEAD` on an exact signal path.
5. `Retry-After` appears only on 429 and allowlisted-code 503, is a non-negative decimal integer equal to the profile value, and never on anything else.
6. With `ready_public: true` the `/ready` body keys are exactly `{"ready"}`; the capacity block is never reachable without the key.
7. `ledger_view` never creates a directory, never raises into the route, and never lists a holder token or path.

### 5. Tracked tests (classes 8, 11, 13, 17 and the rest)

New `tests/unit/test_service_signal_front.py` (the shared contract, run against a labelled double source and a parametrised harness over each real app built with fake backends) and per-service additions:

| Class | Tests |
|---|---|
| 8 thundering herd | `test_ready_starting_returns_503` (double source `starting`: `/health` 200, `/ready` 503 `service_starting`, `Retry-After`), `test_service_starting_is_wait_not_failure` (the 503 body parses through `parse_ready_reading` as a not-ready reading and `next_attempt` classes it `refused_before_start`, using the S0 functions), `test_starting_never_reported_ready` (Hypothesis over states: 200 iff `serving` and no fault) |
| 11 readiness leak | `test_health_body_carries_no_capacity` (per service: key set within the service's own allowlist, no capacity key, in every state), `test_ready_requires_service_key` (no/wrong/duplicate `Authorization` -> 401 on `/ready`, `/metrics`, `service-info`, per auth path: bearer, raw-header, editor bearer variant), `test_ready_public_body_has_only_ready` (override), `test_metrics_always_keyed` (even with `ready_public`), `test_signal_path_confusion_is_counted_and_unrouted` (`/ready/`, `//ready`, `/READY`, `/ready?x`, `POST /ready`) |
| 13 local in-flight | `test_capacity_counts_requests_already_admitted_by_the_boundary` (requests_free subtracts boundary-admitted but not yet running requests, per service; OCR's `max(service, boundary)` rule), `test_capacity_block_validates_through_CapacitySnapshot` (property: any counters the adapters can produce validate) |
| 17 Retry-After | `test_retry_after_is_the_profile_integer` (override 17), `test_retry_after_only_on_429_and_allowlisted_503` (permanent 503 codes and 2xx/4xx carry none), `test_retry_after_roundtrips_parse_retry_after`, `test_retry_after_on_boundary_generated_errors` (errors sent by the boundary middlewares, not just handlers), config refusal for negative, float, bool, string, missing |
| outside the cap | per service: `test_saturated_service_still_answers_ready` (200, `saturated: true`), `test_signal_routes_do_not_consume_the_cap` (cap full, N signal polls, a request slot is still free after release), `test_draining_failed_closed_return_503` (source doubles) |
| config | `signals` override and refusal per key (`retry_after_seconds`, `metrics_enabled`, `ready_public`), loader refuses omission, tracked-profile sweep (`ready_public` false, key set exact, 48 profiles), `ready_public: true` refused on a full profile, `config_effect_allowlist` rows, `STANDALONE_*` sections |
| ledger view | `test_service_info_ledger_view_never_creates_the_directory`, `..._busy_mutex`, `..._corrupt_ledger_is_a_fixed_code`, `..._prunes_dead_holder_once`, `..._omits_holder_tokens`, `..._runs_off_the_event_loop`; not called from `/ready` or `/health` (spy) |
| contract | `contracts/README.md` paragraph asserted by a doc test only if one exists for `ocr-v1`; OCR S0 keys present (`test_ocr_ready_parses_as_a_ready_reading`) |
| listeners | runner tests updated for the `limit_concurrency` decision (Q2): 14 mentions, 8 files |

Hypothesis (`ci` profile derandomized, one `explore` run): state -> status mapping, path-exactness of `SIGNAL_PATHS`, `Retry-After` allowlist. Mutants (3-10, scratch copy, changed lines only): `/ready` 200 when `draining`; signal path counted; `Retry-After` on any 503; public set includes `/v1/service-info`; capacity `requests_active` ignores the boundary count; ledger view creates the directory; `ready_public` ignored.

### 6. Profile migration

- **Committed (48 files with `service_profile`, each gains `signals:` with `5`, `false`, `false`):** `dev`, `linux-h200`, `claude-vlm.example`, `external-{editor,embeddings,knowledge,openai-images,qwen,sam3,sglang-qwen-image-2-1,vllm-omni-flux2-klein-9b,vllm-omni-flux2-klein}.example`, `flux2-klein-native-mask.example`, `qwen-image-2-1.example`, `r1-{c06-three-route-evaluation,gemini-planner-e2e,private-flux-evaluation,white-mug-e2e}.example`, `vlm-{llamacpp,sglang,vllm}.example`, `evaluation/r3-gen-8gb{,-correction}.example`, and 25 under `services/` (correction, dino x3, editor-sdxl x3, embedding x4 (incl. gemma2), knowledge, ocr x7, sam3 x3, vlm x3).
- **Ignored local profiles for the PM patch (main checkout, read-only count):** 22 `*.local.yaml`; the 8 that declare `service_profile` need `signals:`: `configs/claude-vlm.local.yaml`; `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml` (also still lacks S4's `scaling`), `r3-concept-eval-gemma2-gpu-wt2`, `r3-ocr-o4-paddle-ocr`, `r3-ocr-o4-paddle-spotting`, `r3-ocr-o4-surya`, `r3-ocr-o4-vlm`. The other 14 declare no `service_profile`; the loader already refuses them. (The 151-file list of the S4 report no longer exists in the main checkout, so I count what is there.)
- Test doubles: `tests/config_factories.py`, resolved-profile doubles, `tests/support/tracked_profiles.py` if it lists root keys.

### 7. Evidence hash scopes staled (U11)

- **Profile `config_sha256` and YAML bytes of all 48 committed profiles** (the root `signals` block is part of `runtime_settings_identity_payload` like `scaling`): reviewed authorizations and placement proposals, generation job `config_sha256` (in-flight jobs fail `config_changed`), r1 manifests, embedding live-smoke evidence, the nine pins of `test_auto_reference_off_golden` (re-pinned with old and new 8-hex prefixes). DINO `identity_sha256` hashes `DinoSettings` only, so a root block does not move it (to be confirmed by the existing DINO identity test).
- **Implementation hashes** through touched files that sit in the manifests: `editor_service.py` and `correction_production.py` (`HTTP_REQUIRED`; flux-http, qwen-http, served, capacity-one, global-edit, gemini-reference reports), `config.py`, `correction_jobs_api.py`, `sam3_service.py`, `vlm_gateway.py`, `embedding_server.py`, `knowledge_api.py`, `knowledge_server.py`, `dino_server.py`, `managed_service_server.py`, `gpu_lease.py`, and the new `service_signal_front.py` (every entry-root closure that imports a touched server gains it). The exact list will be computed from `test_evidence_hash_scopes.py` and each touched file at the end, not claimed now. No old evidence is reused.

### 8. Configuration impact (template)

New required keys `signals.retry_after_seconds`, `signals.metrics_enabled`, `signals.ready_public` (no source default, no clamp). Removed behaviour: the `limit_concurrency` derived values (Q2, pending). No other key. Literals to classify at handoff: signal path set and `Retry-After` header name `protocol-bound`; transient 503 code allowlist `protocol-bound`; metric names `protocol-bound`; 4096-byte body peek bound `protocol-bound`; `replica_id` pattern (S0) `protocol-bound`; `unit` per service `artifact-bound` (code); committed `5` / `false` / `false` `configurable`; test literals `test-only`.

### 9. Research evidence

| Question | Source | Label |
|---|---|---|
| Order of lifespan startup versus socket creation | installed uvicorn 0.52.4 `server.py:107,145` | documented source, read |
| `limit_concurrency` swaps the app for a 503 responder | N037 line 60 (uvicorn `h11_impl.py:224-229`) | documented, existing note |
| Auth path of each service | files listed in section 2 | code inspection |
| `snapshot_ledger` behaviour | `gpu_ledger.py:513-533`, B2 fix-round reports | code inspection |
| Prometheus exposition syntax and content type | none offline | **assumption** (no network) |
| Starlette/FastAPI response-header and middleware semantics | installed starlette 1.6.0, fastapi 0.141.1 | to be read at implementation (`not_run` now) |

### 10. Finish line (checkable)

1. All five questions answered or defaults accepted; Step 0 plan read by the PM.
2. Each of the eight services: `/health` (status rules of section 4), keyed `/ready`, `signals` block in `service-info`, `Retry-After`, signal paths uncounted; the tests of section 5 pass (focused files only, `-n 2`, through `test_slot`).
3. 48 committed profiles carry `signals`; sweep test and loader refusal green; golden digests re-pinned with the old/new prefixes recorded.
4. `contracts/README.md` has a `service-signals/1` paragraph (routes, auth, bodies, `reason` codes, `Retry-After`, `ready_public`, `metrics`, the unmeasured cold-start fields); `configs/README.md`, `docs/deployment.md` (if it names health), implementation notes, audit note updated once.
5. `ruff check`, `ruff format --check`, `flake8`, `mypy` (win32 and linux) clean on changed files; Hypothesis `explore` once; 3-10 mutants killed; AST scan finds no new numeric ceiling.
6. Configuration audit rows and literal classes; U11 list from the test; ignored-profile list; scratch `.tmp/s1/` deleted; no process left running; no Git writes.
7. `not_run` stated: Linux rows, GPU, any real network or paid call, Prometheus format verification.

Risk to watch: `embedding_server.server_workers` is a profile value; with more than one uvicorn worker each process holds its own counters, so `/ready` would describe one worker. I will read `api.server_workers` and refuse or document (finding in the completion report, not a question yet).

**Handoff (Step 0):** Current status: plan written, nothing edited. Next agent (me, after approval): shared front, config block and loader rule first, then OCR/DINO/embedding, SAM 3/editor/VLM, correction/knowledge, ledger view, profiles, docs. Do not repeat: the inspection above. Waiting for PM on Q1-Q5.

### S1 PM decisions (2026-10-17, pending user review) and progress log

PM approved Step 0 ("GO"): Q1-Q5 defaults accepted as PM decisions pending user review (Q1 `signals` service-info key; Q2 drop derived `limit_concurrency`, keep VLM `max_open_connections`; Q3 OCR adopts the front; Q4 `ready_public` only in a standalone profile; Q5 keep existing routes and `/health` words, add `/health` and `/ready` on correction). `retry_after_seconds: 5` accepted. Additions: (1) per-service test that the in-app cap refuses the (cap+1)th request with `Retry-After` while `/ready` and `/health` answer, capacity-one editor stays one, requalify-in-the-window list; (2) `server_workers`: every committed profile uses 1 (grep: `Literal[1]` already in `ManagedEmbeddingApiSettings`/`KnowledgeApiSettings`) -> refused with a named reason, refusal test; (3) override + refusal tests for `retry_after_seconds`; (4) `starting` stays a labelled double with the reason in the contract; (5) list ignored-profile keys, do not edit them.

Note on addition 1: DINO, embedding, knowledge and OCR already refuse at the cap with 503 `service_busy`; SAM 3, editor, VLM and correction with 429. The existing wire statuses are kept (changing a documented status is a breaking change nobody asked for); tests assert the real status plus `Retry-After`.

Progress (steps, two lines each):
1. Done: `config.py` `SignalsSettings`, `RuntimeSettings.signals` (+ `ready_public` needs a standalone profile), loader requirement, `STANDALONE_COMMON_SECTIONS`, named `server_workers` refusal (`_refuse_multiple_listener_workers`).
2. Done: `service_signal_front.py` (SignalPolicy/Counters/Front, `install_signal_routes`, `RetryAfterMiddleware`, `with_signal_front`, `ActiveRequests`, `is_signal_request`); `managed_embeddings.ManagedEmbeddingLifecycle.active_batches`; embedding boundary middleware counts only non-signal requests (`ActiveRequests`).
3. Wired (source only, no test run yet): embedding, DINO, OCR, SAM 3, editor, VLM gateway, knowledge (`knowledge_api.py` `_KnowledgeSignals`, `ActiveRequests.closing`), correction (`DurableCorrectionDispatcher.counters()`, `/health` + keyed `/ready` + `/v1/service-info` beside `/health/live`). `limit_concurrency` dropped everywhere except the VLM gateway. `CapacityUnit` has only `requests`/`images`, so correction jobs report unit `requests`.
4. Done: `GpuLeaseManager.ledger_view()` (embedding service-info only, via `asyncio.to_thread`; DINO builds its manager lazily per worker inside the backend, so it has no ledger view), `signals:` block in all 48 committed profiles (verified 48 `signals:` = 48 `scaling:`).
5. Done (tests): `tests/support/signal_doubles.py` (settings double); existing tests updated (managed_service_server, wp12_service_boundary, dino_service, correction_production, embedding_server, knowledge_server, ocr_server, capacity-one qualification: reserved-slot test replaced by an idle-connection test and a "no reserved slots" test; `/health` public + `/ready` keyed in the correction boundary test); fixtures: `r3_depth_inventory.json` row for `service_signal_front._transient` (now `loads_bounded`); `service_signal_front.py` added to 4 manifests (served, qwen-http, flux-http, gemini-reference; capacity-one follows served); `SignalPolicy.from_settings`/`SignalContext.from_runtime` now typed so the config-effect scan sees the reads. New tests: `test_service_signal_front.py` (75 pass), `test_signals_config.py` (47 pass), embedding wiring tests appended to `test_embedding_server.py` (not yet run).
6a. Wiring tests written and passing (before the last edits): embedding, DINO, OCR, SAM 3, editor (cap 2 and capacity-one), front. Design change during testing: `Retry-After` on a 429 is skipped only for `PERMANENT_429_CODES` = {`resource_limited`} (the editor marks every error `retryable: false`, so that flag cannot decide); the middleware now holds both 429 and 503. Still to write: VLM, knowledge, correction wiring tests; ledger_view tests.
6. Next (remaining): wiring tests for VLM, knowledge, correction (in-app cap, signals outside the cap, Retry-After, `/ready` 503 on closed/failed); ledger_view tests; rerun inventory set + config-effect + hash-scope; `test_auto_reference_off_golden` re-pin (9 digests); docs (`contracts/README.md`, `configs/README.md`, implementation-notes); lint/mypy; mutants; report; delete `.tmp/s1`.

## Batch 5: S1 report

Sonnet 5.5 implementer, worktree `r3-svcres-s1`, uncommitted (the PM commits); decisions 315, 364, 371, 373, 336; R-254, R-255, R-261. Q1-Q5 and `retry_after_seconds: 5` are PM decisions pending user review (see the S1 PM decisions block above).

### S1 result

- All eight served processes (DINO, embedding, SAM 3, editor, VLM gateway, correction, knowledge, OCR) carry public `/health`, keyed `/ready`, the `signals` block in service-info (knowledge: through `/ready` only, it has no service-info), `replicable` (correction and knowledge `false`) and `Retry-After`, through the shared `service_signal_front.py`. Signal requests are never counted against a cap. Wire: `contracts/README.md` (`service-signals/1`).
- Design changes found while testing: (a) `Retry-After` on a 429 is skipped only for `PERMANENT_429_CODES` = {`resource_limited`} (the editor marks every error `retryable: false`, so that flag cannot decide); (b) the 503 body peek uses `loads_bounded`, so `r3_depth_inventory.json` has a new BOUNDED row (`service_signal_front.py::_document`) and the front uses absolute imports (the inventory resolves relative imports to an unbounded origin); (c) correction error bodies are `{"error": "<code>"}` (a string), so a correction 503 never matches the code allowlist and is not advised; its 429 `correction_admission_full` is.
- `limit_concurrency` is removed from DINO, embedding, SAM 3, editor, knowledge and correction; the VLM gateway keeps `max_open_connections` (pollers count against it, documented in `docs/deployment.md`). The capacity-one reserved-slot constants and tests are gone; a test pins that idle connections do not consume a capacity-one admission.
- `GpuLeaseManager.ledger_view()` feeds the embedding service-info `gpu_ledger` (off the event loop). DINO builds its manager lazily per worker inside the backend, so it has no ledger view (documented).
- Docs once: `contracts/README.md`, `configs/README.md`, `docs/deployment.md`, `docs/editors.md`, `docs/r1-service-cli-artifacts.md`, `docs/note/R3-service-scaling-design.md`, `implementation-notes.md`. `AGENTS.md`/`CLAUDE.md` unchanged.

### S1 checks (Windows 11, project `.venv`, `PYTHONNOUSERSITE=1`, worktree `src` first on the path, via `test_slot`, `-n 2`; each on its final bytes unless stated)

| Check | Result |
|---|---|
| New and changed tests plus the wired suites (front, signals config, knowledge/correction signals, VLM, embedding, DINO, OCR, SAM 3, editor, capacity-one qualification, managed service server, service boundary, correction production, knowledge server, gpu ledger, hash scopes, depth) | `1042 passed, 1 skipped` (the skip is the Linux `flock` row, `not_run` locally) |
| Inventory set (`reader_inventory`, `json_inventory_indirection`, `json_depth`, `evidence_hash_scopes`, `sqlite_driver`, `config_key_effect*`) | first run `614 passed, 1 failed` (`test_closed_capability_inventory`: relative-import origin, fixed as above), then `json_depth`, `indirection`, `config_key_effect`, `reader_inventory` rerun: `400 passed` |
| Profile sweeps (every test that globs the committed YAML, 30 files) plus `test_auto_reference_off_golden` | `6898 passed, 37 skipped` (after the re-pin; the skips are existing, e.g. no editor section, symlinks) |
| Golden re-pin | nine pins re-pinned, old and new 8-hex prefixes in the test comment: dev `f492e35f` -> `c3dbe72f`, linux-h200 `436add65` -> `d48d210a`, correction.example `e2cc7800` -> `cb81d9be`, klein-9b `0e0ccfa1` -> `2d7cbbb1`, klein `9f52bb94` -> `d66b6aef`, r1-c06 `79a31162` -> `f7ece757`, r1-gemini `dbcca42c` -> `c914810d`, r1-private `d988bb46` -> `d785c844`, r1-white-mug `070334d9` -> `0bc129c1` (each moved by the `signals` block alone) |
| Hypothesis `explore` once on `test_service_signal_front.py` | `77 passed` |
| `ruff check`, `ruff format --check`, `flake8` on the 39 changed `.py` files | `All checks passed!`, `39 files already formatted`, no output |
| `mypy --platform win32 src` and `--platform linux src` | `Success: no issues found in 368 source files` (both) |
| AST/grep scan for a new numeric ceiling | none (`retry_after_seconds` is `Field(ge=0)`, no `le`) |

### S1 mutants (decision 110; textual, scratch copy of `src` under `.tmp/s1/mut`, `image_correction.__file__` asserted under the scratch tree before each run, focused tests, `-x`, 2 workers) - 9 of 9 killed

| # | Mutant | Killed by |
|---|---|---|
| M1 | `/ready` stays 200 when `draining` | `test_ready_status_is_200_exactly_for_a_serving_replica_without_a_stranded_resource` |
| M2 | signal request counted (`is_signal_request` always false) | `test_get_and_head_on_an_exact_signal_path_are_not_counted[/health]` |
| M3 | `Retry-After` on any 503 | `test_a_503_that_needs_a_restart_or_is_unparsable_gets_no_advice` |
| M4 | public set includes `/v1/service-info` | `test_ready_public_answers_a_body_with_only_the_boolean_and_no_key` |
| M5 | capacity ignores the boundary count | `test_the_larger_of_the_two_counts_is_reported` |
| M6 | `ledger_view` creates the directory | `test_ledger_view_never_creates_the_directory_or_the_ledger` |
| M7 | `ready_public` ignored | `test_public_ready_answers_only_the_boolean` (knowledge) and one more |
| M8 | a `closed` service keeps `/health` 200 | `test_gateway_closed_pool_is_not_ready_and_not_healthy` and one more |
| M9 | permanent 429 also advised | `test_a_429_with_a_permanent_code_gets_no_advice` |

### S1 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| `Retry-After` seconds | `signals.retry_after_seconds` | `StrictInt`, `ge=0`, no ceiling, required | `5` in all 48 profiles | `test_a_non_default_retry_after_reaches_the_policy_and_the_capacity_block`, `test_zero_is_an_accepted_retry_after`, `test_a_429_always_carries_the_profile_value`, VLM 7, correction 11, knowledge 9 / `test_an_invalid_signals_block_is_refused` (negative, float, bool, string), `test_the_loader_refuses_a_profile_that_does_not_declare_every_signal_value`, `test_the_retry_after_middleware_refuses_a_bad_value` | configurable |
| `/metrics` route | `signals.metrics_enabled` | `StrictBool`, required | `false` in all 48 | `test_metrics_enabled_override_reaches_the_policy`, `test_metrics_is_absent_unless_enabled_and_then_exposes_gauges_only` / non-bool and missing rows (same tests as above) | configurable |
| Public `/ready` | `signals.ready_public` | `StrictBool`, required; true only in a standalone service profile | `false` in all 48 | `test_ready_public_in_a_standalone_profile_opens_exactly_health_and_ready`, `test_ready_public_answers_a_body_with_only_the_boolean_and_no_key`, knowledge, correction, VLM public-ready tests / `test_ready_public_is_refused_in_a_full_single_host_profile`, `test_no_committed_profile_opens_the_ready_route_to_the_public`, missing and non-bool rows | configurable |
| One listener process per service | `embedding.api.server_workers`, `knowledge.api.server_workers` (others fixed in source) | refused with a named reason when not 1 | all profiles use 1 | `test_one_server_worker_is_accepted` / `test_more_than_one_server_worker_is_refused_with_the_named_reason` | safety-bound |
| Request caps (unchanged keys) | `max_concurrent_requests`, `max_concurrent_jobs`, `max_queue_jobs`, SAM 3/editor/DINO/OCR existing keys | existing validation | existing | per-service cap tests: embedding cap 2, DINO, OCR, SAM 3, editor (cap 2 and capacity-one), VLM, knowledge, correction (each refuses the next request with `Retry-After` while `/ready` and `/health` answer) / existing refusal tests | configurable (no new key) |
| VLM connection guard | `vision.service.max_open_connections` | existing, must exceed admission | existing | `test_gateway_returns_429_below_the_guard_and_503_at_it` / `test_vision_gateway_connection_guard_must_exceed_admission` | configurable (kept; the only remaining `limit_concurrency`) |
| Derived `limit_concurrency` | none (removed) | n/a | n/a | `test_the_managed_listener_no_longer_reserves_or_passes_a_uvicorn_connection_limit`, `test_idle_connections_do_not_consume_the_one_admission_of_a_capacity_one_endpoint`, `test_correction_production`/`test_knowledge_server` listener-argument tests / n/a | removed |
| `replicable`, `local_stores` | derived from `RuntimeSettings.replication()` | S4/S0 validation | n/a | `test_the_info_block_names_the_protocol_and_the_replication`, knowledge and correction info tests / `Replication` refusal rows (S0) | derived from configurable values |
| Cold-start fields | none | `null` and `0` (unmeasured) | n/a | `test_a_serving_replica_answers_ready_with_a_capacity_block_the_shared_parser_accepts` / S0 invariant | protocol-bound (measured in S6) |

**Retained literals in the changed path:**
- `SIGNAL_PATHS`, `PUBLIC_SIGNAL_PATHS`, the `Retry-After` header name, `READY_REASONS`, `TRANSIENT_503_CODES`, `PERMANENT_429_CODES`, the metric names and the Prometheus content type: protocol-bound (the content type and text format are an unmeasured assumption, no network).
- `RETRY_AFTER_PEEK_BYTES = 4096` and the `MAX_REQUEST_JSON_DEPTH` bound on the body peek: protocol-bound (parser bound; larger or deeper bodies pass through unadvised).
- `unit` per service (`requests`, `images` for DINO and OCR): artifact-bound.
- Gpu ledger view output fields (`vram_total_bytes`, `capacity_bytes`, `reserved_bytes`, `free_bytes`, holders by `label` and `need_bytes`) and its fixed `error` codes: safety-bound (no holder token, path or OS text).
- `replica_id` pattern (S0), `secrets.token_hex(8)`: protocol-bound.
- Test thresholds and dummy keys: test-only. No `defect` remains.

### S1 stale hash scopes (U11)

- **Profile `config_sha256` and YAML bytes of all 48 committed profiles** (root `signals` block): reviewed authorizations and placement proposals, generation job `config_sha256` (in-flight jobs fail `config_changed`), r1 manifests, embedding live-smoke evidence; the nine golden pins above. DINO `identity_sha256` hashes `DinoSettings` only and did not move (existing DINO identity test passes).
- **Implementation scopes:** the four manifests `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification` (served and capacity-one evidence follow `images_edit_served_evidence`) list `config.py`, `correction_jobs_api.py`, `correction_production.py`, `editor_service.py`, `embedding_server.py`, `gpu_lease.py`, `knowledge_api.py`, `knowledge_server.py`, `managed_embeddings.py`, `managed_service_server.py`, `qwen_service.py`, `sam3_service.py` and `vlm_gateway.py`, all edited, and they gained the new `service_signal_front.py`; their own sources changed too. `images_edit_capacity_one_qualification.py` (docstring, no reserved slots) sits in the served-evidence manifest. `dino_server.py` and `ocr_server.py` are in none of them.
- **Requalify-in-the-window list (capacity-one editor and its siblings):** (1) the capacity-one Qwen-Image-2048 route `qwen-image-2048-editor` (port 8103) in `configs/dev.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml` and `r3-gen-8gb-correction.example.yaml` (`capability_evidence_path` under `runs/r3-gpu/20261011-200332/`): its base qualification report and the capacity-one served probe, because the listener no longer reserves uvicorn slots and the 429 now comes from the application at any connection count; (2) the FLUX private HTTP, Qwen HTTP, served Images Edit and Gemini reference reports of the four manifests; (3) the embedding live smoke. No old evidence is reused or claimed.

### S1 ignored local profiles for the PM patch (not edited)

Add `signals: {retry_after_seconds: 5, metrics_enabled: false, ready_public: false}` (and for the first wt profile also `scaling: {max_replicas: 1}`) to the 8 ignored profiles that declare `service_profile`: `configs/claude-vlm.local.yaml`; `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml` (needs `scaling` too), `r3-concept-eval-gemma2-gpu-wt2.local.yaml`, `r3-ocr-o4-paddle-ocr.local.yaml`, `r3-ocr-o4-paddle-spotting.local.yaml`, `r3-ocr-o4-surya.local.yaml`, `r3-ocr-o4-vlm.local.yaml`. The other 14 `*.local.yaml` declare no `service_profile` and the loader already refuses them.

### S1 not_run

Linux rows (`flock` inheritance, symlink rows); any GPU, H200, live network, paid call or real load balancer; the full suite (CI is canonical); a Prometheus scraper against `/metrics` (format is an assumption); an HTTP-observable `starting` (none exists, labelled double only); the `explore`-profile Hypothesis beyond one run; live editor/embedding smoke for the requalify list.

### S1 handoff

- **Current status:** finish line met on Windows, uncommitted; awaiting review. Scratch `.tmp/s1/` and `.tmp/hypothesis` deleted, no process left running, no Git writes.
- **What was already done:** all of the above; docs updated once.
- **What the next agent must do:** review the medium-risk surface: `service_signal_front.py` (readiness and `Retry-After` allowlists), the six `limit_concurrency` removals and their admission tests, `config.py` (`SignalsSettings`, `ready_public` scope, `server_workers` refusal), `GpuLeaseManager.ledger_view`; the PM patches the 8 ignored profiles and dispatches Ubuntu CI; S2 (drain), S3 (client reading `signals.capacity` for `ready_public` endpoints) and S6 (cold starts) follow.
- **What must not be repeated:** the inventory, sweep, golden and mutant runs above (record `not_run`, superseded, unless the bytes change); the first sed-in-argument mutant attempt (blocked by the guard; sed expressions now live in files).
- **PM decisions pending user review:** Q1-Q5 defaults; `retry_after_seconds: 5`; correction 503 bodies carry no advice (string error codes); `ready_public` readers must use `signals.capacity`.

## Batch 7: S2 Step 0

Opus 5.5 implementer, worktree `r3-svcres-s2`, branch `r3-svcres-s2-20261017` on S1 `e1a9f627` (unmerged, under review); decisions 315, 371, 373 (drain trigger = SIGTERM + keyed `POST /v1/drain`), 413, 336; R-254, R-255, R-261. High risk (process lifecycle; classes 6, 7, 18). Read-only inspection so far; no edit in `src/`, `tests/`, `configs/`, `contracts/`; no probe run. Recall (`recall.py` "drain", "drain_deadline", "SIGTERM", "graceful shutdown"): only the design note, 371/373 rows and N065 (DINO detach); nothing settles the questions below.

### 1. Research evidence (installed source: uvicorn 0.52.4, starlette 1.6.0, fastapi 0.141.1, anyio 4.15.1, h11 0.16.0; httptools and uvloop not installed, so `auto` = h11 + asyncio)

| # | Question | Answer | Source | Label |
|---|---|---|---|---|
| D1 | Which signals uvicorn catches | `HANDLED_SIGNALS` = SIGINT, SIGTERM, plus SIGBREAK on win32 (`server.py:36-41`); installed with `signal.signal` in `capture_signals`, only when `serve` runs on the main thread (`:323-335`) | uvicorn source | read |
| D2 | What the handler does | `handle_exit` appends the signal to `_captured_signals` and sets `should_exit`; a second SIGINT sets `force_exit` (`:342-347`). `main_loop` polls `on_tick` every 0.1 s and returns once `should_exit` (`:233-270`) | uvicorn source | read |
| D3 | SIGTERM order (closes the note's section 6 caveat) | `shutdown` (`:272-302`): (1) `server.close()` stops accepting, (2) `connection.shutdown()` closes idle keep-alive connections and sets `keep_alive=False` on busy ones (`h11_impl.py:341-350`), (3) waits for connections and tasks, bounded by `timeout_graceful_shutdown` (default `None` = unbounded, `config.py:231,279`), then cancels the tasks, (4) `lifespan.shutdown()` only `if not self.force_exit`. **So with stock uvicorn, `/ready` is never observable as `draining` after SIGTERM: the listener closes before any app code runs.** The caveat is confirmed, not refuted. | uvicorn source | read |
| D4 | Second Ctrl+C | `force_exit` skips the wait and **skips `lifespan.shutdown()`**: no unload, no release proof (class 7/18 hazard in stock uvicorn) | `server.py:301-302,344-345` | read |
| D5 | Exit status after a signal | after `serve` returns, `capture_signals` restores the old handlers and re-raises every captured signal (`:336-340`); with the default handler the process dies by that signal (Linux 143-style; Windows CRT default "terminates the calling program with exit code 3"). A failed lifespan shutdown only logs "Application shutdown failed" (`lifespan/on.py:72-74`); `Server` ignores it. **So today a failed cleanup at stop is invisible in the exit status.** | uvicorn source; MS CRT `signal` | read / documented |
| D6 | `uvicorn.run` customisation | `main.py:611` builds `Server(config=config)` itself; no server-class argument. A draining server needs the project runner to build `uvicorn.Config` + a `Server` subclass (every runner already injects `run_server`, default `uvicorn.run`, through `owned_service_events.run_listener`) | uvicorn source; repo | read |
| D7 | Where Python handlers run | "always executed in the main Python thread", set a flag that runs "at the next bytecode instruction"; Windows `signal.signal` accepts only SIGABRT, SIGFPE, SIGILL, SIGINT, SIGSEGV, SIGTERM, SIGBREAK | CPython 3.12 `signal` docs | documented |
| D8 | Windows: SIGTERM | "The SIGILL and SIGTERM signals aren't generated under Windows"; `os.kill(pid, SIGTERM)` and `Popen.terminate()` are `TerminateProcess` (R7 row of B2): no handler runs, so no drain is possible on that path | MS CRT `signal`; CPython `os.kill` | documented |
| D9 | Windows: console events | CTRL_C (-> SIGINT) and CTRL_BREAK (-> SIGBREAK) have "no timeout"; CTRL_BREAK can target a `CREATE_NEW_PROCESS_GROUP` group sharing the console, CTRL_C cannot be limited to one group. CTRL_CLOSE: 5000 ms (`SPI_GETHUNGAPPTIMEOUT`), then the system terminates the process; LOGOFF/SHUTDOWN reach only services (5 s / 20 s). The handler runs "in a new thread". Whether the UCRT maps CTRL_CLOSE to SIGBREAK is **not documented** on the pages read (assumption, not relied on). | MS `HandlerRoutine`, `GenerateConsoleCtrlEvent`; CPython `signal` | documented / assumption |
| D10 | Existing hard-kill release | B2: OS releases lease locks at process death; SAM 3 children sit in a Job object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`sam3_process_ownership.py:235-239`); Linux ownership in `linux_process_ownership.py`. Editor, OCR and llama-server children: to be confirmed per service at implementation | repo, B2 report | code inspection |

### 2. Per-service inventory (shutdown path today, all on S1 `e1a9f627`)

| Service (runner) | Lifespan shutdown | Existing drain-like state | Close bound (profile) | Release proof available | Idempotent close |
|---|---|---|---|---|---|
| DINO (`dino_server.py:257`, `uvicorn.run` `:479`) | `await service.close()` | none | `dino.close_timeout_seconds`; `server_graceful_shutdown_seconds` | allocator `memory_allocated == 0` after unload (`dino_backend.py:472-484`), `cleanup_error_code` | yes (cached `_closing` task, `dino_service.py:330`) |
| Embedding (`embedding_server.py:356`) | `await service.close()` | none (`_closed` in the lifecycle) | `close_timeout_seconds` (`config.py:4718`), `backend_close_timeout_seconds` | lease release after unload; `healthy()` false on a stranded lease (`gpu_lease.py:791`) | to verify (lock + `queue.join`) |
| OCR (`ocr_server.py:241`) | `service.begin_drain()` then `close()` | `begin_drain` exists (`ocr_service.py:169`), state `draining` | `worker_close_timeout_seconds` < `server_graceful_shutdown_seconds` | `StopEvidence` (`ocr_supervisor.py:455`), `stranded_processes` | yes (cached task) |
| SAM 3 (`sam3_service.py:1047`, managed runner) | `run_in_threadpool(service.close)` | none | `close(timeout_seconds=...)`, `graceful_shutdown_seconds` | worker residency `release_proof`, child exit (Job object) | to verify |
| Editor (`editor_service.py:1998`, managed runner) | same as SAM 3 | none | same | same (`editor_service.py:1105`) | to verify |
| VLM gateway (`vlm_gateway.py:259`) | `to_thread(pool.stop)` | none; `stop()` **raises** while a request lease is active (`qwen_service.py:834-837`) | `vision.service.graceful_shutdown_seconds`, `shutdown_timeout_seconds` | supervisors stopped + `gpu-lease/2` declaration retracted; error if a replica cannot stop | to verify |
| Knowledge (`knowledge_api.py:614-640,789`) | boundary sets `_shutting_down`, **cancels** owned requests, then closes concept and production services | `_shutting_down` -> 503 `service_shutting_down` (only inside lifespan shutdown, i.e. after the listener closed) | `server_graceful_shutdown_seconds` | no GPU in a standalone profile (364(3)): owned tasks ended | yes |
| Correction (`correction_jobs_api.py:963`, `correction_production.py:1408`) | retention task, `operations.close()`, `dispatcher.close()`: **cancels** running jobs, waits `shutdown_timeout_seconds`, releases the S4 instance lock | `_closing` (dispatcher, operations) | `graceful_shutdown_seconds` | no GPU in a standalone profile (366(5)); owned tasks ended + instance lock released | yes (cached task) |

Common gaps: no service can be drained while its listener is open; nothing waits for in-flight work before cancelling (knowledge and correction cancel at once); a failed close is not visible in `/health` (listener already closed) nor in the exit status (D5); the second Ctrl+C skips close entirely (D4).

### 3. Design (proposal)

- **`service_drain.py`** (new, shared): `DrainController` per process with states `serving -> draining -> closing -> closed | failed`; `begin_drain(trigger)` idempotent (`sigterm`, `sigint`, `sigbreak`, `http`); `run(deadline)`: wait until the service reports no owned work (`requests_active == 0 and queue_depth == 0` from the S1 `SignalSource`, plus a service hook for background work such as correction jobs), or the deadline; then **cooperative cancel** (service hook), then **unconditional `close()`** and the service's **release-proof predicate**; `closed` only when close returned and the predicate holds, otherwise `failed` with a fixed code (`drain_close_failed`, `drain_proof_missing`, `drain_close_timeout`). The source maps `draining`/`closing` to S1 `draining`, so `/ready` is 503 `service_draining`, `/health` stays 200 until `closed`/`failed`.
- **`DrainingServer(uvicorn.Server)`** built by one project runner (D6) for every listener: `handle_exit` (first signal) starts the drain instead of `should_exit`, and **does not record the signal for re-raise**; `on_tick` returns `True` only after the controller reached `closed`/`failed`, so the listener stays open through steps 1-4 of the note's drain order. A second signal moves the drain to its deadline path at once (cancel, close, proof); `force_exit` is never set, so close always runs (fixes D4). After `run()` the runner exits 0 for `closed` and a fixed non-zero code for `failed` (fixes D5). The lifespan `finally` still calls `close()` (idempotent) for the non-signal exit paths.
- **`POST /v1/drain`** (keyed through each service's existing auth path): 202 `{"state": ..., "deadline_seconds": N}`, idempotent; exempt from the request cap like the S1 signal paths (exact method + path), so a saturated service can still be drained (class 20). Then the same controller path; process exit per Q1.
- **Refusal during drain:** every request the service counts under its cap gets 503 `service_draining` + `Retry-After` (already in `TRANSIENT_503_CODES`). Correction answers errors as `{"error": "<code>"}` strings (S1 report (c)), so its drain refusal needs advice either by a dict-shaped body for this code or by letting `RetryAfterMiddleware` accept a string code from the same allowlist (I propose the latter: still allowlist-only).
- **Windows (class 18):** supported graceful triggers are `POST /v1/drain` (primary) and CTRL_BREAK to a `CREATE_NEW_PROCESS_GROUP` child (SIGBREAK, no timeout, D9); CTRL_C reaches SIGINT the same way but cannot be targeted. `TerminateProcess`/`os.kill(pid, SIGTERM)` and CTRL_CLOSE/LOGOFF/SHUTDOWN are documented as **no drain**: release then rests on OS process exit (Job objects, OS-released lease locks, D10), never on a claimed proof. **Divergence from the pre-mortem's class 18 invariant** (`SetConsoleCtrlHandler` with synchronous cleanup): a handler thread racing the event loop for a 5 s window cannot guarantee unload of a diffusion child and would add a second, unsynchronised close path; see Q4.
- **Uvicorn coupling:** `handle_exit`, `on_tick`, `should_exit`, `force_exit`, `servers`, `HANDLED_SIGNALS` are relied on; a contract test pins their presence and behaviour against the installed uvicorn, so an upgrade fails a test instead of silently restoring the inversion.

### 4. Questions (at most 5, ranked; defaults apply if unanswered)

1. **Does `POST /v1/drain` end the process?** Default: yes. After `closed` (or `failed`) the listener closes and the process exits exactly as after SIGTERM, so one path serves the Kubernetes pre-stop hook, ECS and Windows. Alternative: the process stays up as `closed` (`/health` 503) until a signal arrives, which risks a liveness restart loop.
2. **What does the drain refuse in correction and knowledge?** Default: only work-creating requests (correction job submission and selection actions, knowledge write or import routes, every request counted under the cap) get 503 `service_draining`; `GET` job-status and read routes stay served until close, because clients poll their own jobs. At the deadline, running correction jobs are cancelled and settled by the existing `recover_interrupted` on restart (no new job semantics).
3. **Committed `scaling.drain_deadline_seconds`.** Type `StrictInt`, `ge=0` (0 = cancel at once), no upper bound (decision 315), required in all 48 profiles. Default value: `30` everywhere. It must be smaller than the orchestrator stop timeout minus the close bounds, and the ECS and Kubernetes defaults are 30 s. H200 editor and correction requests can run 40-60 s (R-261), so `30` cancels a slow one. Alternative: `60` for editor, correction and the full single-host profiles, `30` elsewhere.
4. **Windows console handler (class 18).** Default: no `SetConsoleCtrlHandler`. Windows drain = `POST /v1/drain` or CTRL_BREAK; CTRL_CLOSE and TerminateProcess are documented as ungraceful and rely on OS release. Alternative: the pre-mortem's native handler (more code, but it cannot finish a model unload within 5 s).
5. **Source ceilings met on the changed path.** `graceful_shutdown_seconds` and `server_graceful_shutdown_seconds` carry `le=600` (`config.py:902,1116,4984,5108,5492,6209`), and `close_timeout_seconds` carries `le=3_600` (`:4718`). Default: classify them `defect` and remove them in S2, because S2 touches these shutdown keys. Each removal gets an over-old-ceiling override test. Alternative: report them and leave them unchanged.

Other unknowns (no question; resolved in code, recorded):
- whether the SAM 3, editor, embedding and VLM closes are idempotent. A second call must be safe, because the lifespan calls `close()` again; the fix goes in the shared controller (a single cached close task), not per service.
- the VLM `pool.stop()` raises while a lease is active. The drain therefore waits for leases, or the cancel hook ends them first.
- whether the full single-host profile's in-process managed services (`generation_pipeline_runtime.py:1030`) are closed by the correction close. This will be confirmed and listed.
- whether the editor, OCR-reader and llama-server children die with their parent on Windows (D10).

### 5. Fail-closed invariant (allowlist form)

1. `/ready` is 200 only in `serving` (S1). Once `begin_drain` ran, the process never returns to `serving`.
2. While the drain runs, the listener stays open. The server's `should_exit` is set only after the controller reached `closed` or `failed`.
3. During a drain, the only requests admitted are:
   - signal requests;
   - `POST /v1/drain`;
   - the read routes of Q2.
   Every other request gets 503 `service_draining` with `Retry-After`.
4. Work admitted before the drain may finish until `drain_deadline_seconds`. After that, cancel, close and proof run unconditionally. A later signal only moves this earlier; nothing skips it.
5. `closed` requires both a close that returned and the service's release-proof predicate. Every other outcome is `failed` with a fixed code, gives `/health` 503 and a non-zero exit. A missing proof is never `closed`.
6. Hard-kill paths (`TerminateProcess`, SIGKILL, CTRL_CLOSE) never report a drain. Their release is the OS's and is documented as such.

### 6. Tracked tests (attempt 1; real uvicorn `DrainingServer` on loopback port 0 in the test's event loop unless stated; hangs bounded by `asyncio.wait_for`/subprocess timeouts, no `faulthandler_timeout`)

| Class | Test |
|---|---|
| 6 | `test_drain_ready_503_while_listener_open` (`handle_exit(SIGTERM)` called as the handler would: `/ready` 503 `service_draining` over a new TCP connection while a held request is in flight); `test_drain_refuses_new_with_retry_after` (new work 503 + profile `Retry-After`; `/health` 200); `test_in_flight_request_finishes_after_drain` (held request completes 200, then the listener closes); `test_post_drain_is_keyed_idempotent_and_outside_the_cap` (no/wrong key 401, saturated cap still 202, second call 202); per-service wiring row for all eight (refusal code + `Retry-After`, correction string-code case, Q2 read routes) |
| 7 | `test_drain_deadline_runs_cleanup_and_proof` (stuck request: cancel hook, then close, then proof, all in order, at the deadline); `test_missing_proof_marks_failed_never_closed` (proof false, close raises, close times out: `failed`, `/health` 503, non-zero runner exit); `test_second_signal_expedites_but_never_skips_close` (D4 regression); `test_close_runs_once_when_lifespan_also_closes`; Hypothesis over event orders (request end, deadline, second signal, HTTP drain) with an oracle state table: `closed` iff close succeeded and proof holds |
| 18 | `test_sigbreak_and_sigint_start_the_drain` (handler path, both platforms); `test_windows_ctrl_break_drains_a_child_process` (Windows subprocess with `CREATE_NEW_PROCESS_GROUP`, `os.kill(pid, CTRL_BREAK_EVENT)`, asserts `/ready` 503 then exit 0; labelled skip with reason when the runner has no console, then `not_run`); `test_linux_sigterm_drains_a_child_process` (Linux subprocess, real SIGTERM; skipped on Windows, CI Ubuntu runs it); `test_terminate_process_is_documented_as_no_drain` (contract text, not behaviour) |
| uvicorn contract | `test_installed_uvicorn_keeps_the_drain_hooks` (attributes and `HANDLED_SIGNALS` of D1-D4; fails on a behaviour change) |
| config | `scaling.drain_deadline_seconds` override (non-default value reaches the controller) and refusal (missing, negative, float, bool, string); loader refuses omission; 48-profile sweep; Q5 ceiling rows if accepted |

Mutants (3-10, changed lines): `should_exit` set at the first signal; `closed` without the proof; the deadline skips the cancel; `POST /v1/drain` counted under the cap; a second signal sets `force_exit`; the drain refusal without `Retry-After`; a drained service returns to `serving`.

### 7. Profile migration and stale hash scopes (U11)

- **Committed:** the same 48 files that carry `scaling:` (S1 list) gain `scaling.drain_deadline_seconds` (Q3 value). Test doubles: `tests/config_factories.py`, `ScalingSettings` in-memory default for factories only, `tests/support/signal_doubles.py`.
- **Ignored local profiles (PM patch, not edited):** the same 8 as S1 (`claude-vlm.local.yaml`, 2 gemma2 wt, 4 OCR o4), each needs the key.
- **Stale:**
  - profile `config_sha256`/YAML bytes of all 48 profiles: reviewed authorizations, placement proposals, in-flight generation jobs (`config_changed`), r1 manifests, embedding live smoke, and the 9 `test_auto_reference_off_golden` pins (re-pinned with the old and new prefixes);
  - implementation manifests `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` (and capacity-one), `qwen21_qualification`, through every touched server and runner plus the new `service_drain.py`.
  - The exact list will come from `test_evidence_hash_scopes.py` at the end. No old evidence is reused. DINO `identity_sha256` should not move (`DinoSettings` only; the existing test confirms).

### 8. Configuration impact

New required `scaling.drain_deadline_seconds` (no source default in a loaded profile, no ceiling). Unchanged existing bounds: `graceful_shutdown_seconds`, `server_graceful_shutdown_seconds`, `close_timeout_seconds`, `shutdown_timeout_seconds` (Q5 decides their ceilings). Literals to classify:
- drain states, trigger names, failure codes, `/v1/drain` path, 202 body keys: `protocol-bound`;
- runner exit codes: `protocol-bound`;
- the uvicorn hook names: `artifact-bound` (installed 0.52.4, pinned by the contract test);
- test literals: `test-only`.

### 9. Finish line (checkable)

1. Q1-Q5 answered or defaults accepted; the PM has read the plan.
2. All eight listeners run through the one `DrainingServer` runner. SIGTERM, SIGINT, SIGBREAK and `POST /v1/drain` reach `begin_drain`; the section 6 tests pass (focused files, `-n 2`, `test_slot`).
3. The note's section 6 caveat is replaced by D3 and the S2 behaviour.
4. `contracts/README.md` (`/v1/drain`, drain states and codes, exit status), `configs/README.md`, `docs/deployment.md` (stop timeout chain, Windows triggers), implementation notes: updated once.
5. All 48 profiles carry the key; sweep, golden re-pin and hash-scope tests are green.
6. Quality gates:
   - `ruff check`, `ruff format --check`, `flake8` and `mypy` (win32 and linux) are clean on the changed files;
   - Hypothesis `explore` is run once;
   - 3-10 mutants are killed;
   - the AST scan finds no new ceiling.
7. Handoff contents:
   - Configuration audit rows and the U11 list;
   - the Windows CTRL_BREAK test result, or `not_run` with its reason, and the Linux SIGTERM row `not_run` locally (Ubuntu CI);
   - `.tmp/s2/` deleted, no process left running, no Git writes.

**Handoff (Step 0):**
- **Current status:** plan written; nothing in the source changed yet.
- **Next agent:** me, after approval. Order: controller and runner, then config, then the services (OCR, DINO, embedding, SAM 3/editor, VLM, knowledge, correction), then tests, profiles and docs.
- **Do not repeat:** the uvicorn reading of D1-D6.
- **Waiting:** for the PM on Q1-Q5.

### S2 PM decisions (2026-10-17, GO; all pending user review) and progress log

- Q1 accepted: `POST /v1/drain` ends the process after the drain (same path as SIGTERM).
- Q2 accepted: correction and knowledge refuse only work-creating requests during a drain; job-status and result reads stay served until the listener closes.
- Q3 changed: `scaling.drain_deadline_seconds` per service profile, at least the service's own longest request or job-step timeout (value cited per profile); load-time refusal when shorter (override + refusal test); correction jobs still running at the deadline end through the interrupted-job path (`recover_interrupted`), never `passed` (tested).
- Q4 accepted: no Windows console handler; reason documented.
- Q5 accepted: remove `le=600` / `le=3_600` on the shutdown keys touched, test each.
- uvicorn D4 (second Ctrl+C skips close) and D5 (failed cleanup invisible in exit status): fix in `DrainingServer` with a test each, or residual with reason.

Progress (two lines per step):

1. Inspection done (runners, lifespans, closes, correction dispatcher cancel path, knowledge routes, VLM chat). Design fixed (implementation detail of section 3):
   - `service_drain.py`: `DrainController` (states serving/draining/closing/closed/failed; `request(trigger)` signal-safe, plain attributes; `ensure_running()`; `close_once()` cached close + proof; failure codes `drain_close_failed`, `drain_proof_missing`); `DrainHooks(close, release_proof=None)`; generic proof over the raw `SignalCounters` (state `closed`, no fault, not stranded, not loaded, no busy slot), custom proof for SAM 3/editor (`cleanup_verified`), knowledge and correction; idle = gate in-flight 0 and counters `requests_active`/`queue_depth`/`slots_busy` 0.
   - `DrainGate` ASGI (inside `RetryAfterMiddleware`, outside the service boundaries): 503 `service_draining` (+ `Retry-After`) for every counted request once draining; correction and knowledge admit `GET`/`HEAD` (Q2); in-flight tasks tracked and cancelled at the deadline (503 `drain_cancelled` if no response started); correction keeps its string error shape (`RetryAfterMiddleware` now advises an allowlisted string code).
   - `POST /v1/drain` (202) in `install_signal_routes`; `is_signal_request` also matches `POST /v1/drain`, so boundaries never count or refuse it.
   - `SignalContext.drain` built in `from_runtime` from `scaling.drain_deadline_seconds` (refused when `None`); `SignalFront` overlays the controller state on the source state.
   - `DrainingServer(uvicorn.Server)` + `serve_listener` (replaces `uvicorn.run` as the default runner via `draining_runner(context.drain)`): first signal starts the drain, later signals expedite, `force_exit` never set, no re-raise of the signal, exit status `DRAIN_FAILED_EXIT_STATUS` when `failed`.
   - VLM chat sets its `cancel` event on `CancelledError`; VLM close waits for leases up to the gateway request timeout before `pool.stop`.
2. Config done: `ScalingSettings.drain_deadline_seconds: StrictInt | None` (`ge=0`, no ceiling; `None` only in memory), loader refusal (missing or null), `RuntimeSettings.drain_floor()` + validator (refusal names the key); Q5 ceilings being removed at `config.py:902,1116,4718,4984,5108,5492,6209`.
   Next: Q5 edits, `service_drain.py`, front changes, eight services, profiles, tests.
3. Done: Q5 ceilings removed (7 keys); `service_drain.py` written (controller, hooks, generic `counters_busy`/`counters_released`, `DrainingServer`, `serve_listener`, `draining_runner` refusing lazily without a drain); front: `SignalContext.drain`, `SignalFront.counters()` overlay, `POST /v1/drain`, `DrainGate`, `with_signal_front(..., drain=hooks)` (required keyword), `close_service(front, close)` for lifespans, string error code advised.
   Services wired so far: DINO (`serve` builds the context, `/health` adds `front.health_failure()`), OCR (`compose_ocr(signals=)`), embedding (`ManagedEmbeddingComposition.drain`, `run_server=None` default), knowledge app (`close_services`, proof `active.count == 0`, reads admitted). Remaining: `knowledge_server.serve_curator_service` runner (composition needs `drain`), VLM gateway (+ CancelledError sets `cancel`, close waits for leases), SAM 3 + editor (+ `managed_service_server` runner, `authorized`), correction (`correction_jobs_api` + `correction_production` runner, string error shape, reads admitted, custom proof), profiles (48, value >= `drain_floor`), signal_doubles `scaling`, tests, docs.
4. Done: all eight listeners wired. Knowledge server (`CuratorServiceComposition.drain`); VLM (`stop_when_released` waits for returned leases up to `request_timeout_seconds`, `CancelledError` sets `cancel`); SAM 3 and editor (`key_matches` scope check as `authorized`, proof = generic + worker `cleanup_verified`; `ManagedServiceComposition.drain`, `_run_composition(run_server=None)`); correction (`close()` = retention, operations, dispatcher; proof `dispatcher.released and operations.released`; reads admitted; string shape; `app.state.correction_drain` for the production runner; `SignalPolicy` for public paths, so no second controller). `drain_cancelled` added to `TRANSIENT_503_CODES`. No `uvicorn.run` default left in `src`.
   Next: profiles, test support, tests, docs, checks.
5. Done: 48 profiles carry `scaling.drain_deadline_seconds` = `drain_floor()` with the floor key cited in a comment (`external-sam3`: 0, no served timeout); all 48 load. `signal_doubles.signal_settings(drain_deadline_seconds=None)`; `test_store_instance` sweep and the S1 string-advice test updated. New: `tests/unit/test_service_drain.py`, `tests/support/drain_child.py`; correction drain tests in `test_correction_signals.py`.
   Fixes found by the tests: (a) drain-time reads were waited for (polling could hold a drain to its deadline): reads are now tracked, not waited for, cancelled before the close, refused once `closing`; (b) a repeated `POST /v1/drain` expedited the drain: HTTP is now idempotent, only a later signal expedites; (c) the deadline counted from the drain task's first step: now from the first request; (d) `_run` no longer regresses a lifespan-closed state to `closing`.
   Finding for the report: a drain-cancelled correction job is settled in process (planning: `needs_review`; automatic candidate: `failed`/`candidate_outcome_ambiguous`), so `recover_interrupted` is only the hard-stop path (tested elsewhere). PM Q3 premise "end through recover_interrupted" is stricter in practice.
   Next: rerun drain tests, per-service wiring tests (dino, ocr, embedding, knowledge, vlm, sam3, editor), config_effect allowlist row, inventory set, lint/type, mutants, docs, report.
6. Done: `test_service_drain.py` (64 tests incl. live Windows CTRL_BREAK child: passed) and the correction tests pass. Per-service drain tests added and passing (439 tests in the seven service files): OCR, DINO, embedding (`compose_managed_embedding_service().drain` = profile value), knowledge (reads served, writes refused), VLM (deadline cancel sets `cancel`, close waits for lease, `_CancelSeeingPool` double unloads on stop), SAM 3 and editor (drain keyed; unkeyed work gets 401, not the drain state). Helper `tests/support/drain_checks.py`; `embedding_service_profile` gains `scaling=` (a test raising `request_timeout_seconds` to 70 is now refused without `drain_deadline_seconds: 70`, by design).
   Next: ruff/format/flake8/mypy on the 29 changed .py files; one batch run of the ~110 test files that load a committed profile and touch served timeouts + inventory set + `test_config_key_effect`; mutants; docs; report.

## Batch 7: S2 report

Opus 5.5 implementer, worktree `r3-svcres-s2` on S1 `e1a9f627`, uncommitted (the PM commits); decisions 315, 336, 371, 373; R-254, R-255, R-261. Q1-Q5 and every committed deadline value are PM decisions pending user review.

### S2 result

- **One drain for every listener.** New `service_drain.py`: `DrainController` (serving -> draining -> closing -> closed | failed), `DrainHooks`, `DrainingServer(uvicorn.Server)`, `serve_listener`, `draining_runner`. All eight services (DINO, embedding, SAM 3, editor, VLM gateway, correction, knowledge, OCR) run through it; no `uvicorn.run` default remains in `src`. SIGTERM, SIGINT, SIGBREAK and keyed `POST /v1/drain` (202, idempotent, outside the cap, ends the process: Q1) start the same drain. The listener stays open: `/ready` 503 `service_draining`, new work 503 `service_draining` + `Retry-After` (correction in its string shape), in-flight work finishes until `scaling.drain_deadline_seconds` (from the first trigger), then is cancelled (503 `drain_cancelled`), then one cached close plus a release proof.
- **D4 fixed:** `force_exit` is never set; a second signal only expedites (`test_a_second_ctrl_c_expedites_but_never_skips_the_close`, real `DrainingServer`). **D5 fixed:** a failed close or missing proof exits `4` (`test_a_failed_close_ends_the_listener_with_the_drain_failure_status`; `test_a_proven_drain_ends_the_listener_normally` exits normally).
- **Q2:** correction and knowledge serve `GET`/`HEAD` during a drain; these reads are tracked, never waited for, cancelled before the close. Residual: correction `cancel`/`revoke` POSTs are refused while draining (work-changing).
- **Q3:** `scaling.drain_deadline_seconds` is required in all 48 profiles, each with a comment citing the served key it covers (`RuntimeSettings.drain_floor`: VLM, SAM 3, local editor, embedding, DINO, OCR, knowledge request timeouts; correction request + step timeouts). A shorter value is refused at load, naming the key. **Finding:** a correction job cancelled at the deadline is settled *in process*: planning gives `needs_review`, an automatic candidate gives `failed`/`candidate_outcome_ambiguous`, a job holding a stored candidate gives `completed_unverified` (decision 384; added in S2 fix round 1) and a cancelled one is imageless `cancelled`, never `passed` (tested). `recover_interrupted` stays the hard-stop (SIGKILL) path. The PM brief's "ends through `recover_interrupted`" is therefore stricter in practice; the outcome stays fail-closed.
- **Q4:** no console-close handler (`CTRL_CLOSE` allows about 5 s); documented in `contracts/README.md`, `docs/deployment.md`, module docstring. **Q5:** seven `le=600`/`le=3_600` ceilings removed (scan of the `src` diff: 7 removed, 0 added).
- **Also changed:** `drain_cancelled` added to `TRANSIENT_503_CODES`; string error codes are advised (S1 report (c) closed). The VLM chat handler sets `cancel` on `CancelledError`; the VLM close waits for returned leases (bounded by `vision.service.request_timeout_seconds`) before `pool.stop`. SAM 3 and the editor pass unkeyed work through to their 401 (`authorized` hook). `service_drain.py` is added to the four evidence manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`). The stale `config.RuntimeSettings.scaling` validation-gate row is removed from `config_effect_allowlist.py` (now runtime-effective).
- **Test fixtures that raise a served timeout above the profile deadline** now raise the deadline with it (S2 by design): `test_correction_runtime`, `test_b3_cluster_smoke` (2), `test_config_r1_edges`, `test_qwen21_routes` (2), `test_wp8_evaluation` (`single_route` Qwen 1800 s), `embedding_service_profile(scaling=)`.
- **Docs, once:** `contracts/README.md` (Drain bullet, `Retry-After` list), `configs/README.md` (explicit-settings row), `docs/deployment.md` (stopping a service; ECS Fargate `stopTimeout` maximum 120 s, documented by AWS, is below the 1400 s correction deadline), `docs/note/R3-service-scaling-design.md` (section 6 caveat closed), `implementation-notes.md`. `AGENTS.md`/`CLAUDE.md` unchanged.

### S2 checks (Windows 11, project `.venv`, `PYTHONNOUSERSITE=1`, worktree `src` asserted first, `test_slot`, `-n 2`, `ANTHROPIC_*` cleared)

| Check | Result |
|---|---|
| `ruff check`, `ruff format --check`, `flake8` on the 40 changed `.py` files (final bytes) | `All checks passed!`, `40 files already formatted`, no output |
| `mypy --platform win32` / `--platform linux` (project scope `src/image_correction`, final bytes) | `Success: no issues found in 369 source files` (both) |
| Targeted batch: 142 files (every test file that sets a served timeout (122), the inventory set, `test_config*`, the brief's suites, all changed tests) | `47 failed, 13553 passed, 52 skipped` (34:53). Failures: 9 golden pins (re-pinned), 18 hash-scope closure rows (`service_drain.py` missing from four manifests; fixed), 1 stale allowlist row (fixed), 19 floor refusals in fixtures raising a served timeout (fixtures fixed as above) |
| Rerun of the 14 affected files on the fixed bytes (hash scopes, the four manifest modules' tests, `images_edit_qualification`, `qwen21_capacity_one`, golden, `config_key_effect`, the six fixture files) | `1269 passed, 5 skipped` (7:26) |
| Earlier focused runs (superseded by the batch, same files) | drain + correction 64 passed / 1 skipped; seven service files 439 passed; live Windows `CTRL_BREAK` child test passed |
| Hypothesis `explore` once on `test_service_drain.py` | `57 passed, 1 skipped` (the Linux SIGTERM row) |
| Golden re-pin (old -> new 8-hex) | dev `c3dbe72f` -> `91de1688`, linux-h200 `d48d210a` -> `24148fca`, correction.example `cb81d9be` -> `c672bd2a`, klein-9b `2d7cbbb1` -> `28dd988a`, klein `d66b6aef` -> `62217522`, r1-c06 `f7ece757` -> `81daee11`, r1-gemini `c914810d` -> `1890482a`, r1-private `d785c844` -> `b241c848`, r1-white-mug `0bc129c1` -> `bf542a9c` (each by the key alone; computed with the test's own `runtime_config_sha256(load_runtime_settings(...))`) |

### S2 mutants (decision 110; textual, scratch copy under `.tmp/s2/mut`, baseline `154 passed, 1 skipped` first, focused `test_service_drain.py` + `test_service_signal_front.py` (+ correction/knowledge signals for M4, M6), `-x`, 2 workers) - 10 of 10 killed

| # | Mutant | Result |
|---|---|---|
| M1 | `should_exit` set at the first signal | killed (1 failed) |
| M2 | second signal sets `force_exit` (D4) | killed |
| M3 | `closed` without the proof | killed (2 failed) |
| M4 | the deadline skips the cancel | killed (2 failed) |
| M5 | `POST /v1/drain` repeat expedites | killed (2 failed) |
| M6 | drain-time reads are waited for | killed |
| M7 | a draining service reads as serving (overlay) | killed |
| M8 | `POST /v1/drain` counted under the cap | killed |
| M9 | drain refusal without `Retry-After` (gate outside the middleware) | killed |
| M10 | failed close exits 0 (D5) | killed |

The killing test names were not captured (`-x`, summary tail only); each mutant failed against a passing baseline.

### S2 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Drain deadline | `scaling.drain_deadline_seconds` | `StrictInt`, `ge=0`, no ceiling; loader refuses missing or `null`; refused when below `drain_floor()` (named key) | all 48 profiles, value = the cited floor (120 / 1400 / 900 / 300 / 1800 / 600 / 605 / 65 / 180 / 420 / 720; `external-sam3` 0) | `test_a_non_default_deadline_reaches_the_listener_drain` (1400, 2000), embedding `test_non_default_server_values_reach_runner` (70), `test_every_profile_declares_a_deadline_covering_its_cited_floor` / `test_an_invalid_deadline_value_is_refused` (-1, 1.5, True, "600"), `test_the_loader_refuses_a_profile_without_a_drain_deadline` (missing, null), `test_a_deadline_shorter_than_the_served_timeout_is_refused_naming_it` (8 services), `test_the_controller_refuses_an_invalid_deadline` | configurable |
| Shutdown bounds (Q5) | `segmentation.service`, `vision.service` `graceful_shutdown_seconds`; `embedding.api`, `dino.api`, `knowledge.api` `server_graceful_shutdown_seconds`; `correction.service.graceful_shutdown_seconds`; `knowledge.embedding.close_timeout_seconds` | lower bounds kept, ceilings removed | unchanged values | `test_a_shutdown_key_accepts_a_value_above_the_removed_ceiling` (7 rows: above the old ceiling accepted, below the lower bound refused) | configurable |
| `Retry-After` on drain refusals | `signals.retry_after_seconds` (S1) | S1 | `5` | per-service `assert_draining_refusal` rows (all eight), string shape `test_correction_shaped_refusals_use_the_string_error` / S1 refusal rows | configurable (existing) |
| VLM close wait for leases | `vision.service.request_timeout_seconds` (existing) | existing | existing | VLM deadline-cancel and close tests / existing | configurable (existing) |
| Reads served while draining (correction, knowledge) | `DrainHooks.reads_admitted` per service | fixed by service API (Q2) | n/a | correction and knowledge reads-during-drain tests / M6 | protocol-bound (service semantics decided by the PM, not a deployment choice) |
| Release proof | `counters_released` or the service proof (`cleanup_verified`, dispatcher/operations `released`) | `closed` only with a proof | n/a | `test_a_failed_close_or_missing_proof_is_failed_never_closed`, `test_an_unreadable_source_never_proves_a_release` / M3 | safety-bound |
| Windows console close | none (Q4) | n/a | n/a | `test_windows_ctrl_break_drains_a_child_listener` (passed) | safety-bound (documented: not graceful) |

**Retained literals in the changed path:** `DRAIN_PATH`, `DRAINING_CODE`, `DRAIN_CANCELLED_CODE`, `drain_close_failed`, `drain_proof_missing`, drain states, trigger names, the 202 body keys: protocol-bound. `DRAIN_FAILED_EXIT_STATUS = 4`: protocol-bound (0 = proven drain, 3 = uvicorn `STARTUP_FAILURE`). `_POLL_SECONDS = 0.05` and `_LEASE_RELEASE_POLL_SECONDS = 0.05`: protocol-bound (re-read cadence; bound no deadline, every wait is bounded by a profile value). uvicorn hook names (`handle_exit`, `on_tick`, `should_exit`, `force_exit`): artifact-bound (0.52.4, pinned by `test_installed_uvicorn_keeps_the_hooks_the_drain_relies_on`). Test deadlines, ports, hold times: test-only. No `defect`.

### S2 stale hash scopes (U11)

- **Profile `config_sha256`/YAML bytes of all 48 committed profiles** (`scaling.drain_deadline_seconds`): reviewed authorizations and placement proposals, in-flight generation jobs (`config_changed`), r1 manifests, embedding live-smoke evidence, the nine golden pins above.
- **Implementation scopes:** the four manifests above (and the capacity-one scope that extends `served`) now hash `service_drain.py`, and their already-listed `config.py`, `correction_jobs_api.py`, `correction_production.py`, `editor_service.py`, `embedding_server.py`, `knowledge_api.py`, `knowledge_server.py`, `managed_service_server.py`, `sam3_service.py`, `service_signal_front.py`, `vlm_gateway.py` changed. `dino_server.py` and `ocr_server.py` are in none. No old evidence is reused; the S1 requalify list stands, now including the drain path.

### S2 ignored local profiles for the PM patch (not edited)

The same 8 as S1 (`configs/claude-vlm.local.yaml`; `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml`, `r3-concept-eval-gemma2-gpu-wt2.local.yaml`, `r3-ocr-o4-paddle-ocr.local.yaml`, `r3-ocr-o4-paddle-spotting.local.yaml`, `r3-ocr-o4-surya.local.yaml`, `r3-ocr-o4-vlm.local.yaml`) each need `scaling.drain_deadline_seconds` >= their longest served timeout (the load refusal names the key and the floor).

### S2 not_run

- `test_linux_sigterm_drains_a_child_listener`: skipped on Windows ("Windows never generates SIGTERM"); Ubuntu CI runs it.
- Live Kubernetes/ECS stop chains; any GPU, H200, model unload with a real VRAM proof; the full suite (CI is canonical); paid calls.
- Killing-test names per mutant (summary only).

### S2 handoff

- **Current status:** finish line met on Windows, uncommitted; awaiting review (high risk: process lifecycle, two reviewers). `.tmp/s2/` and the test byproducts under `.tmp/` deleted (`.tmp/pm-state` kept); `runs/editor-worker-logs/` (editor-worker test logs written by the batch, 07:16) left for the PM because `runs/` is never deleted by agents; no process left running, no Git writes.
- **What was already done:** everything above; docs updated once.
- **What the next agent must do:** review `service_drain.py`, `DrainGate`/`POST /v1/drain` in `service_signal_front.py`, `drain_floor` + validator in `config.py`, the eight service wirings (correction in-process settlement, VLM lease wait, SAM 3/editor `authorized`); the PM patches the 8 ignored profiles, dispatches Ubuntu CI (Linux SIGTERM row) and records the PM decisions.
- **What must not be repeated:** the batch, mutants, lint and mypy runs on these bytes (record `not_run`, superseded); the uvicorn reading of D1-D6.
- **PM decisions pending user review:** Q1-Q5; the 48 deadline values; correction in-process settlement instead of `recover_interrupted`; `cancel`/`revoke` refused while draining; ECS Fargate 120 s `stopTimeout` limit vs. 1400 s correction deadline.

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

## Batch 5: S1 fix round 1 Step 0

Sonnet 5.5 fresh implementer, worktree `r3-svcres-s1` (head `a8e61a63`); decisions 112, 130, 336, 413; R-254, R-261. Inputs read: `R3_SERVICE_RESOURCES_S1_REVIEW.md` (F1 P1, F2-F8 P3), the Gemini review (P3-1, P3-2), `## Batch 5: S1 report`, `knowledge_api.py:493-645`. No file other than this one is edited before approval.

### 1. Unknowns and failure modes

- **Bug class (named):** local in-flight accounting is not paired with acquisition. A path releases a slot it never took (F1), releases twice, or takes one and never releases. Root cause in knowledge: `release_capacity = counted` guards the normal `finally`, but the timeout branch spawns `_drain_timed_out_request`, whose `finally` calls `_release_capacity()` with no `counted` input. Sibling forms to sweep in all eight services: timeout, cancel (caller cancelled during `wait_for(shield)`), exception in the handler, shutdown drain, client disconnect, and the early-refusal returns before `+= 1`.
- **Sweep so far (read only, not yet proven):** DINO, embedding and OCR release in a `finally` under `counted` (looks symmetric); knowledge is the one with a separate drain release; SAM 3 and editor use `_RequestAdmission`/`_EndpointAdmission` (`__enter__`/`__exit__` style at `sam3_service.py:83-88`, `editor_service.py:211-216`); VLM counts in handlers (`merged_vlm_service.py` 683-694, 851-936); correction counts in the dispatcher. Not yet read in depth: the VLM and correction release paths, and whether a cancel between acquire and `try` can leak in any of them.
- **Hypothesis property:** a model over request sequences (signal or work, then finish, timeout, cancel, error) asserting `0 <= requests_active <= cap` after every step and `== 0` at the end. Risk: async timing makes a Hypothesis test flaky or slow. Mitigation: drive the knowledge middleware with a scripted ASGI app (events, no sleeps) and tiny timeouts (`request_timeout_seconds`, `cleanup_timeout_seconds`) from the test settings; derandomized `ci` profile; bounded `max_examples`; one explore run.
- **F3/F4:** `RetryAfterMiddleware._advised` reads the reason from the body, and the public `/ready` 503 body is `{"ready": false}` (no reason), so it cannot tell a transient state from `failed`/`closed`/`stranded`. Fix options: (a) add the reason to the public 503 body (it is a fixed code, no capacity, but it widens the public body, which a test and the contract pin as exactly the boolean), or (b) keep the body and advise from a header-free signal: the readiness handler sets the advice itself on the response it builds (the handler knows the state), and the middleware only covers 429 and non-signal 503s. I propose (b): the public body stays `{"ready": false}` and the handler sets `Retry-After` only for `starting`, `draining` and saturation refusals. Hooks/CI that read the files: `test_evidence_hash_scopes` (touched sources move manifests that list them; only already-listed files move), the depth inventory (`service_signal_front.py::_document` row), the golden pins (no config change here, so none move).
- **F4 and the allowlist:** `TRANSIENT_503_CODES` includes all `READY_REASONS`. Narrowing it to `service_starting`, `service_draining` (plus the saturation codes `service_busy`, `service_shutting_down` already used by boundaries) changes `/ready` 503 advice for `service_failed`, `service_closed`, `cleanup_failed` from `Retry-After: 5` to none. The existing test `test_a_503_that_needs_a_restart_or_is_unparsable_gets_no_advice` and the contract text must agree.
- **F7:** VLM `limit_concurrency` stays. A cheap and safe fix is unlikely (uvicorn answers before the app runs; removing the guard is the decided S1 default Q2). Plan: document only, in `contracts/README.md` and `docs/deployment.md`.
- **F8:** `ledger_view` is called via `asyncio.to_thread`. `is_file()` on a `PermissionError` path: move into the `try` and map `OSError` to the fixed `unavailable` code. TOCTOU: `snapshot_ledger` runs `mkdir(parents=True, exist_ok=True)` and may create the ledger. I need to read `gpu_ledger.snapshot_ledger` to see whether a no-create flag is cheap; if it needs a signature change in `gpu_ledger.py` (an S0 module with its own manifests), that widens the hash-scope impact, so the fallback is: pass `create=False` only if the parameter already exists, otherwise open the existing file read-only and treat `FileNotFoundError` as `not_initialised`.
- **Gemini P3-1:** a 503 body over 4096 bytes passes unadvised. The service's own 503 bodies are small and bounded (fixed codes), so I will document that the peek bound only matters for foreign bodies and add a test that every service-built 503 body is below `RETRY_AFTER_PEEK_BYTES`. Gemini P3-2 (8 ignored local profiles) is the PM's patch, not mine.
- **Environment:** `ANTHROPIC_*` variables may break Claude route tests ("SDK environment overrides"); I clear them in the test process only. Nothing started needs stopping (in-process ASGI only).

### 2. Questions (ranked; each has a proposed answer, work stays blocked only on Q1)

1. **F3/F4 mechanism: (b) handler-set `Retry-After`, public body unchanged.** The alternative (a) puts a reason into the public body, which changes a pinned public shape. Proposed answer: (b). If the PM prefers (a), say so.
2. **F6: fold `global_admission` into the editor's `/ready` `requests_free`** (read it when it exists) instead of documenting only. Proposed answer: fold, because the brief says "must reflect"; the capacity-one editor is unchanged (cap 1 equals both).
3. **F8 TOCTOU: allowed to touch `gpu_ledger.py`** (S0 module) for a no-create read mode, or keep the change inside `gpu_lease.py`? Proposed answer: keep it inside `gpu_lease.py` (read-only open, `FileNotFoundError` becomes `not_initialised`), no `gpu_ledger.py` edit.
4. **F1 token:** tie release to acquisition by returning a small acquisition token (a `bool`/slot handle) from the admission step in knowledge, and give the drain task that token. Proposed answer: pass `counted` into `_drain_timed_out_request` (the minimal form) and also assert in the property test that no path releases without the token. A shared helper across services is out of scope (no behaviour change beyond the findings).
5. **Property test home:** one new file `tests/unit/test_service_admission_accounting.py` for the Hypothesis model (knowledge, DINO, embedding, OCR middlewares), plus a per-service regression test in each existing service test file where a timeout/cancel path exists (SAM 3, editor, VLM, correction have no uvicorn-level timeout path; their regression is the sweep read plus an exception-path test). Proposed answer: yes.

### 3. Plan (steps; finish checks mapped to the brief's done check)

1. **Sweep first (read-only):** read the release paths of the eight services, write the matrix (path x release guard) in the report, and reproduce F1 as a failing test before the fix.
2. **F1:** fix knowledge drain release by `counted`; add the regression test (timed-out `GET /health` leaves count 0 and `/ready` 200; timed-out counted `POST` leaves 0; cancel and error rows) plus the same rows for DINO, embedding and OCR; fix any further sibling the sweep proves. Add the Hypothesis property over sequences.
3. **F2:** one `GET /ready` 401 (no key) assertion per composed app in the DINO, embedding and OCR test files via `compose_*`; mutant: `public_paths` always includes `/ready` must fail there.
4. **F3/F4/P3-1:** advice by handler for transient states only; narrow the transient set; test small bounded service 503 bodies; update `contracts/README.md` (transient vs restart-needed table).
5. **F5, F7, P3-1 docs:** `contracts/README.md` (accepted key classes for `/ready`; knowledge principal key gets 403, S3 clients use the service key; VLM uvicorn plain-text 503; peek bound); `docs/deployment.md` if the VLM note needs a line.
6. **F6:** editor `/ready` `requests_free` honours `global_admission`; test with an endpoint cap above the global capacity.
7. **F8:** `ledger_view` guard and no-create read; tests (PermissionError becomes the fixed code; removed ledger is not recreated).
8. **Checks once:** `test_slot` on changed and new tests plus the inventory set (`test_auto_reference_reader_inventory`, `test_json_inventory_indirection`, `test_json_depth`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_config_key_effect*`); `ruff check`, `ruff format --check`, `flake8`; `mypy --platform win32 src` and `--platform linux src`; 3-6 mutants on a scratch copy under `.tmp/s1-fix1/` (drop the `counted` guard in the drain; handler advice for `failed`; `public_paths` includes `/ready`; global admission ignored; `is_file()` outside the `try`; ledger recreated). Then write `## Batch 5: S1 fix round 1 report` here, with the sweep matrix, the Configuration audit (no new key: `Configuration impact: None`, because the fixes change accounting, advice and docs, not any user or deployment value), `not_run` and the four handoff labels; delete `.tmp/s1-fix1/`.
9. **Configuration impact:** None (no new operational value; `retry_after_seconds` and all caps stay profile values; the narrowed transient set is a protocol-bound literal, not a deployment choice).

Finish line: all eight findings plus Gemini P3-1 fixed or documented as the brief says; the property test and per-service regression tests pass; the inventory set, lint and both mypy platforms are clean; the mutants are killed. Awaiting PM approval of this plan (answers to Q1-Q3 especially) before any source edit.

## Batch 5: S1 fix round 1 report

Sonnet 5.5 fresh implementer, worktree `r3-svcres-s1` (head `a8e61a63`), uncommitted (the PM commits); decisions 112, 130, 336, 413; R-254, R-261. PM approved Q1-Q5 of the Step 0 above. Findings: `R3_SERVICE_RESOURCES_S1_REVIEW.md` F1-F8 and Gemini P3-1/P3-2 (P3-2, the eight ignored local profiles, stays the PM's patch).

### Result

All eight findings and Gemini P3-1 are fixed or documented as briefed. **Bug class (F1):** a local in-flight count whose release is not tied to its acquisition (release without acquire, double release, early release, acquire without release). Sweep of all eight services below; two more members of the class were proven and fixed beside F1 (a failed 504 send freeing the knowledge slot early; a cancellable lock wait in the `finally` of three boundaries), plus one hardening (VLM).

| Finding | Fix | Evidence |
|---|---|---|
| F1 P1 | knowledge `_drain_timed_out_request(task, *, release)` releases only when `counted`; the drain is created (owning the slot) before the first await, then the 504 is sent; `_release_capacity` is synchronous (`knowledge_api.py:559-573,588-615,645-649`) | `test_service_admission_accounting.py` (new): Hypothesis model + examples for knowledge, embedding, DINO, OCR; red before the fix (9 failures incl. count -1), green after |
| class siblings | DINO `dino_server.py:213-215` and embedding `embedding_server.py:275-277`: synchronous decrement (a second cancel while waiting for the admission lock skipped it, count stuck at 1); VLM `vlm_gateway.py:330-336`: `active += 1` directly before `try` (a failing `clock` leaked a slot) | `test_a_second_cancellation_cannot_skip_the_release[dino/embedding/knowledge]` (red before), `test_gateway_admission_is_not_taken_before_the_deadline_is_computed` |
| F2 P3 | composed-app `/ready` tests: no key 401 / `ready_public` 200 `{"ready":true}`, `/v1/service-info` 401, `/health` 200 | `test_the_composed_{dino,embedding,ocr}_app_opens_ready_only_when_its_profile_says_so`; mutant M3 killed |
| F3 P3 | the `/ready` handler sets `Retry-After` itself for `service_starting` and `service_draining` (`ADVISED_READY_REASONS`), so the public `{"ready":false}` body carries it; the middleware no longer reads a ready reason | `test_only_a_transient_not_ready_state_advises_waiting_even_on_the_public_route` |
| F4 P3 | `TRANSIENT_503_CODES` uses `ADVISED_READY_REASONS`; `service_failed`, `service_closed`, `cleanup_failed` (and a stranded resource, an unreadable source) carry none. Five service tests that asserted advice on a closed/failed `/ready` now assert none | `test_only_the_transient_ready_reasons_advise_waiting`; M4 killed |
| F5 P3 | `contracts/README.md` Auth bullet: key classes; a knowledge service-principal key gets 403 on `/ready` (`knowledge_service_identity.py:130-138`), S3 reads readiness with the service key | doc only |
| F6 P3 | `_EditorSignals` takes `global_admission`; `requests_free` is 0 while the global projection's own slot is taken (`editor_service.py:1836-1875`) | `test_ready_counts_the_taken_global_slot_against_the_free_requests` (real FLUX double, limit 2, global 1); M5 killed |
| F7 P3 | documented: uvicorn's plain-text 503 on `/ready` and `/health` at `max_open_connections` means unknown, not saturated; no code change (removing the guard is the decided Q2 default) | `contracts/README.md` Admission, `docs/deployment.md` |
| F8 P3 | `ledger_view`: `is_file()` inside the `try` (OSError -> `unavailable`); new `_read_ledger_without_writing` opens the mutex without `O_CREAT`, non-blocking lock, `read_ledger`, drops dead holders in memory, writes nothing (`gpu_lease.py:463-540`); `gpu_ledger.py` untouched | 3 new tests (PermissionError, directory/ledger removed after the check, dead holder writes nothing); M6 killed |
| Gemini P3-1 | documented (contracts, notes) and tested: every service-built `/ready` answer is under half of `RETRY_AFTER_PEEK_BYTES`; the service's other 503 bodies are fixed small documents | `test_a_ready_answer_of_every_state_is_far_below_the_body_peek_limit` |

### Sweep: admission, release, timeout, cancel and exception paths (read, then proven by the tests named)

| Service | Acquire | Release | Timeout / cancel / exception | Verdict |
|---|---|---|---|---|
| Knowledge | `knowledge_api.py:527,548` (counted only, under `_active_lock`); `create_task` and `try` follow with no await | normal/error/cancel `finally` `585-586` (`release_capacity = counted`); timeout `559-573` + `588-615` drain owns it (`release=counted`) | timeout: 504 after the drain exists; send failure keeps the slot; caller cancel: `finally` releases once (shielded task keeps running, pre-existing) | symmetric after fix (F1 was here) |
| DINO | `dino_server.py:183-189` | `212-215` sync `finally` under `counted` | timeout `_stop_owned` then 504; cancel `209-211` stops task, `finally` releases | symmetric; lock wait removed |
| Embedding | `embedding_server.py:249-255` | `274-277` sync `finally` under `counted` | timeout cancels and awaits the task; no `CancelledError` branch (outer cancel leaves the shielded task running while the slot is freed: pre-existing, not S1; recorded) | count symmetric |
| OCR | `ocr_server.py:167-171` (synchronous, no lock) | `187-188` `finally` `-= counted` | timeout/cancel via `_stop_owned` | symmetric |
| SAM 3 | `sam3_service.py:1134` then `try` at 1136 | `1209` `finally`; inner `service.segment` `307-326` | 422/500/504/429 paths all leave through the `finally` | symmetric (`test_sam3_admission_is_returned_by_every_ending_of_a_segment_request`) |
| Editor | `editor_service.py:2129,2296,2415`, global `2327` (then `global_held = True`, no await between) | `2163`, `2366-2368`, `2467`; inner `edit/generate` `510-554`, `580-614`, `653-691` (late-completion release owned by the scheduler) | refusal, invalid, 401, deadline, success all through `finally`; global released only when held | symmetric (`test_editor_admission_is_returned_by_a_refusal_a_failure_and_a_success`, flux global tests) |
| VLM gateway | `vlm_gateway.py:333` directly before `try` (was before two statements) | `360` `finally` | timeout 504, upstream fault 503, bad body 400 | symmetric (`test_gateway_admission_is_returned_by_every_ending_of_a_chat_request`) |
| Correction | none: load is `len(self._tasks)` (`correction_jobs_api.py:646`), added `868`, removed in `owned()` `finally` `842-844`; capacity checks `895-898` are reads | n/a (derived, cannot drift) | entry removal skipped only when `close()` cancels the task, after which the service is draining | symmetric by construction (`test_a_failed_job_returns_its_admission_and_the_next_one_is_admitted`) |

The merged-VLM planner counters (`merged_vlm_service.py` 667-699, 848-938) are in-process planner state, not a served listener count, and are paired in `try/finally` (read, not changed).

### Checks (Windows 11, project `.venv`, `PYTHONNOUSERSITE=1`, worktree `src` first on the path, via `test_slot`; `ANTHROPIC_*` cleared in the test process; each on the final bytes)

| Check | Result |
|---|---|
| Changed and wired tests (new accounting file, correction signals, DINO, editor, embedding, flux global admission, gpu ledger, gpu lease, OCR, SAM 3, signal front, VLM, knowledge signals/api, signals config, managed service server, correction production, knowledge server), `-n 2` | `938 passed, 2 skipped` (the Linux `flock` rows) |
| Inventory set (`reader_inventory`, `json_inventory_indirection`, `json_depth`, `evidence_hash_scopes`, `auto_reference_off_golden`, `config_key_effect*`) | `504 passed` |
| `ruff check` / `ruff format --check` / `flake8` on the 18 changed `.py` files | `All checks passed!` / `18 files already formatted` / no output |
| `mypy --platform win32 src` and `--platform linux src` | `Success: no issues found in 368 source files` (both) |
| `eol_check.py` | `clean` (my first scripted rewrite had produced CRLF; fixed with `--fix` before the checks) |
| Red before green | the new accounting tests ran on the unfixed code first (after the harness settings were valid): 9 failed (knowledge count -1 and stuck at 1, dino/embedding stuck at 1), 31 passed |

### Mutants (decision 110; textual, scratch copy `.tmp/s1-fix1/mut`, `image_correction.__file__` asserted under it before each run, focused tests, 8 of 8 killed)

| # | Mutant | Killed by |
|---|---|---|
| M1 | knowledge drain releases unconditionally | the property test `[knowledge]` |
| M2 | DINO release waits on the lock again | `test_a_second_cancellation_cannot_skip_the_release[dino]` |
| M3 | `public_paths` always opens `/ready` | the three composed-app tests (DINO `[False]`) |
| M4 | `/ready` handler advises every not-ready state | `test_only_a_transient_not_ready_state_advises_waiting_even_on_the_public_route` |
| M5 | editor ignores the taken global slot | `test_ready_counts_the_taken_global_slot_against_the_free_requests` |
| M6 | `ledger_view` back to `snapshot_ledger` | `test_ledger_view_does_not_recreate_what_is_removed_after_the_existence_check[directory]` |
| M7 | VLM count taken before the deadline | `test_gateway_admission_is_not_taken_before_the_deadline_is_computed` |
| M8 | knowledge sends the 504 before the drain owns the slot | `test_a_failed_504_send_keeps_the_slot_until_the_request_is_drained` |

### Configuration audit

`Configuration impact: None` (accounting, advice words, a read path and docs; no user or deployment value). No new key; `signals.*` and every cap stay profile values. Rows: `signals.retry_after_seconds` still drives every header (the handler uses `front.policy.retry_after_seconds`; override tests `test_only_a_transient_not_ready_state_advises_waiting_even_on_the_public_route` (7), correction (11)); refusal rows unchanged (`test_an_invalid_signals_block_is_refused`).

Retained literals in the changed path: `ADVISED_READY_REASONS`, `TRANSIENT_503_CODES`, `RETRY_AFTER_PEEK_BYTES`: protocol-bound. Test deadlines (0.1 s / 0.04 s), caps and keys: test-only. The `_read_ledger_without_writing` open flags: safety-bound (no create, no follow). No `defect`.

### Hash scopes

Touched sources already in the S1 stale list (`knowledge_api`, `editor_service`, `embedding_server`, `gpu_lease`, `vlm_gateway`, `service_signal_front`); `dino_server.py` is in no manifest. No profile or golden digest moved (`test_auto_reference_off_golden` and `test_evidence_hash_scopes` pass).

### not_run

Full suite (CI is canonical), Linux rows, GPU/H200/network/paid calls, the `explore` Hypothesis profile (the accounting test sets its own `max_examples=25`, so the profile does not widen it), a real socket or load balancer. Embedding's missing `CancelledError` branch (the work task outlives an outer cancel while its slot is freed) is pre-existing S1-independent behaviour and was not changed.

### Handoff

- **Current status:** all briefed fixes done and verified on Windows, uncommitted; scratch `.tmp/s1-fix1/` deleted, no process left running, no Git writes.
- **What was already done:** the items above; docs once (`contracts/README.md`, `docs/deployment.md`, `implementation-notes.md`).
- **What the next agent must do:** delta review of the changed lines only (`knowledge_api.py` timeout branch and drain, the three synchronous releases, `service_signal_front.py` ready handler and sets, `editor_service.py` `_EditorSignals`, `gpu_lease.py` `_read_ledger_without_writing`); the PM patches the 8 ignored profiles and dispatches Ubuntu CI.
- **What must not be repeated:** the 938/504 test runs, the inventory set and the eight mutants (unless the bytes change). Open for the PM: the embedding `CancelledError` residual above; `_read_ledger_without_writing` calls `gpu_ledger._holder_alive` (a private helper; `gpu_ledger.py` was not to be edited), a candidate for a public reader in S0 later.

## Batch 5: S1 fix round 2 report

**Step 0: `trivial`** (PM fixed the plan; no stop). Sonnet 5.5 fresh implementer, worktree `r3-svcres-s1` (head `167ae7c4`), uncommitted (the PM commits); decisions 112, 130, 336, 413; R-254, R-261. Inputs: this file's round 1 report, Sonnet delta (`R3_SERVICE_RESOURCES_S1_REVIEW.md`), Gemini delta D1/D2 (`.tmp/pm-state/svcres-s1-gemini-delta-review.md`). F1-F8 untouched.

### Result

**Bug class (F1 family, class 13):** a slot is released while the work it guarded keeps running. Here: the work task is `asyncio.shield`ed, so cancelling only the caller (disconnect, wrapper, graceful shutdown) skipped the stop and the `finally` freed the slot.

| Item | Fix | Evidence |
|---|---|---|
| D1 embedding | new `_stop_owned(task)`: cancel, wait up to `cleanup_timeout_seconds`, then keep waiting (never abandoned: past the deadline the slot stays taken, as DINO's `_stop_owned`/`await_owned` and OCR do); used by the new `except asyncio.CancelledError` branch (re-raises) and by the timeout branch, whose second cancel could also free the slot early (`embedding_server.py:263-295`) | red before, green after |
| D2 knowledge | `except asyncio.CancelledError`: `task.cancel()`, `_drain_task_nonabandoning(task)` (survives repeated cancels, same helper the timeout drain uses), re-raise (`knowledge_api.py:586-591`) | red before, green after |
| VLM gateway (same form, found by the sweep) | the upstream thread cannot be interrupted: on a cancel or timeout the handler sets `cancel`, stops releasing in its `finally` and hands the slot to `forwarding.add_done_callback(return_slot)`; the handler does not wait for the thread (`vlm_gateway.py:326-375`). Behaviour change: after a 504 the slot is held until the thread ends (the real upstream call is bounded by the same deadline) | `test_a_cancelled_caller_does_not_free_the_slot_of_a_running_upstream_call` (new), `test_gateway_admission_is_returned_by_every_ending_of_a_chat_request` (the 504 row now sees 1, then 0 after the thread ends) |
| Property | `Script.app` counts running work (`/work` only); `_in_bounds` asserts `running <= count` and `running <= CAP` after every step; new mode `stubborn` (ignores cancel until its gate opens); gates are opened in a `finally` so a failed bound cannot hang the loop; new test `test_a_cancelled_caller_keeps_the_slot_until_its_work_has_stopped` over the four services x `hang`/`stubborn` | red before: property `[embedding]`, `[knowledge]` and the new test for both fail on `HEAD` sources |
| N3 editor | **not changed as briefed, PM decision pending user review.** `CapacitySnapshot` (`service_signals.py:84,90`) enforces `requests_free == max(0, limit - requests_active)` and `saturated` from it, so a real `requests_active` with only `requests_free` at 0 needs a wire-contract change (`service-signals/1`, read by `service_dispatch.py`). Conservative choice: keep the derived value and document it in `contracts/README.md` (one sentence: `requests_active` reads as the limit while the global slot is taken; the real endpoint count stays in `/v1/service-info`). The existing test `(2, 0)` stays correct | doc only |
| N5 doc | separator restored in the Retry-After bullet (`contracts/README.md:44`) | doc only |

### Sweep (outer-cancel path, every service)

| Service | Outer cancel while the work runs | Verdict |
|---|---|---|
| Knowledge | fixed (D2) | holds the slot until the task stops |
| Embedding | fixed (D1) | same |
| DINO | `except CancelledError` -> `_stop_owned` -> `await_owned`, then `finally` (`dino_server.py:209-211`) | already held |
| OCR | `_stop_owned` on `TimeoutError` and `CancelledError` (`ocr_server.py:174-185`) | already held |
| SAM 3 | the handler awaits the work directly; no shield, admission released in `finally` after the inner call ends | n/a |
| Editor | admission context released in `finally`; the late-completion release is owned by the scheduler (round 1 sweep) | unchanged |
| VLM gateway | fixed (thread hand-off) | holds the slot until the thread ends |
| Correction | load is `len(self._tasks)`; the entry leaves in `owned()`'s `finally` | cannot drift |

### Checks (Windows 11, project `.venv`, worktree `src` first on the path, via `test_slot`, `-n 2`, `ANTHROPIC_*` cleared; each on the final bytes)

| Check | Result |
|---|---|
| Changed tests plus related (accounting, VLM, embedding x3, knowledge api/signals, managed embeddings, DINO service, OCR server, correction signals, FLUX global admission) and the inventory set (`reader_inventory`, `json_inventory_indirection`, `json_depth`, `evidence_hash_scopes`, `auto_reference_off_golden`, `config_key_effect`) | `1141 passed` (no hashed-module digest moved: `test_evidence_hash_scopes` passes, no re-record) |
| Accounting file after the last format edit | `48 passed` |
| `ruff check` / `ruff format --check` / `flake8` on the 5 changed `.py` files | `All checks passed!` / `5 files already formatted` / no output |
| `mypy --platform win32 src` and `--platform linux src` | `Success: no issues found in 368 source files` (both) |
| `eol_check.py` | `clean` |
| Red before green | `HEAD` embedding/knowledge/VLM sources, new tests: 8 failed, 158 passed |

### Mutants (decision 110; scratch copy `.tmp/s1-fix2/mut`, `image_correction.__file__` asserted under it, accounting + VLM files, 5 of 5 killed)

| # | Mutant | Killed by |
|---|---|---|
| M1 | embedding cancel branch does not stop the work | cancel test `[hang/stubborn-embedding]`, property `[embedding]` |
| M2 | knowledge cancel branch does not drain | cancel test `[stubborn-knowledge]` |
| M3 | embedding `_stop_owned` abandons a stubborn task after the deadline | cancel test `[stubborn-embedding]`, property `[embedding]` |
| M4 | VLM hands off the slot but never returns it | both VLM tests |
| M5 | VLM hands off and also releases in `finally` (double release) | both VLM tests |

### Configuration audit

`Configuration impact: None` (accounting and docs; no user or deployment value, no new key). `cleanup_timeout_seconds` and `request_timeout_seconds` stay profile values used as before; the new code reads them, it adds no literal. Retained literals in the changed path: none new (test deadlines 0.1 s/0.04 s: test-only). No `defect`.

### not_run

Full suite (CI is canonical), Linux rows, GPU/H200/network/paid calls, a real socket, uvicorn graceful shutdown end to end (the cancel is driven in-process), the `explore` Hypothesis profile. A first run of the pre-fix copy hung because a stubborn double outlived a failed assertion; I stopped it by recorded PID tree and made the doubles open their gates in a `finally`.

### Handoff

- **Current status:** all briefed items done and verified on Windows, uncommitted; `.tmp/s1-fix2/` deleted, no process left running, no Git writes.
- **What was already done:** the table above; docs once (`contracts/README.md`, `implementation-notes.md`).
- **What the next agent must do:** delta review of the changed lines only (`embedding_server.py` `_stop_owned` and cancel branch, `knowledge_api.py` cancel branch, `vlm_gateway.py` hand-off); the PM answers the editor `requests_active` question (wire change or the documented derived value) and dispatches Ubuntu CI.
- **What must not be repeated:** the 1141-test run and the five mutants, unless the bytes change.

## Batch 7: S2 fix round 1 report

Sonnet 5.5 implementer, fresh session; worktree `r3-svcres-s2` at `2386bcb5` plus the untracked review `tasks/R3_SERVICE_RESOURCES_S2_REVIEW.md` (kept); decisions 112, 130, 315, 384, 415; R-254, R-261; Step 0 `trivial`. Reviews: Sonnet (RETURN, F1-F6) and Gemini (RETURN, F1-F4). Uncommitted; no Git write.

### Findings

| # | Sev | Class | Fixed how |
|---|---|---|---|
| F1 | P2 | trigger ordering | `DrainController.request` (`service_drain.py`) expedites only when an operator signal (`sigterm`/`sigint`/`sigbreak`) follows an earlier operator signal (new `_signalled` flag, `_OPERATOR_TRIGGERS`); the HTTP hook never counts as the earlier one and `trigger` keeps naming the first request. `server` then a signal keeps the deadline (not an operator signal; the second signal expedites). Tests: 10 ordered scenarios, a real-service `http` -> `sigterm` wait test, and the Hypothesis scenario now draws `first` from `sigterm`/`http` with an oracle that tracks the earlier signal. |
| F2 | P2 | admission by method | `DrainHooks.admitted_while_draining: Callable[[Scope], bool] \| None`; `DrainGate` admits it only while `draining` (never `closing`), only on `is True`, a raising predicate admits nothing, and a stop request is tracked as work (waited for), unlike a read. Correction names `_stops_work` (`POST /v1/correction/jobs/<id>/cancel` and `.../automatic-references/revoke`, full match). Pin at `test_correction_signals.py` replaced: cancel and revoke answer their normal result while draining; submit, `plan-review`, `candidate-review`, `support-preview` and `reviewed-authorizations` stay `503 service_draining` with `Retry-After`; knowledge `/retrieval` and `/imports/validate` refusal asserted in `test_knowledge_signals.py`. |
| F3 | P2 | deadline floor | `drain_floor()` uses `end_to_end_deadline_seconds` (cold worker start plus inference) for `segmentation` and every `editor.local*` route, keys named `segmentation.end_to_end_deadline_seconds` / `<editor key>.end_to_end_deadline_seconds`. The VLM gateway's `request_timeout_seconds` already must cover replica startup plus inference (`_validate_gateway`), embedding, DINO, OCR, knowledge and correction have no worker-start term. 17 profiles raised (comment names the covered key): `sam3`, `claude-vlm`, `external-editor/-embeddings/-knowledge/-openai-images/-qwen`, `vlm-llamacpp/-sglang/-vllm` 120 -> 300; `sam3-b3`, `sam3-b3-single-gpu` 420 -> 600; `editor-sdxl`, `editor-sdxl-b3`, `editor-sdxl-b3-single-gpu`, `flux2-klein-native-mask` 300 -> 480; `qwen-image-2-1` 600 -> 780. Refusal parametrisation names the new keys (sam3 299, sam3-b3 599, editor-sdxl 479 refused: all above the old inference-only floor). |
| F4 | P3 | test gap | `test_a_cancel_after_the_response_started_is_not_answered_twice` (real drain, ASGI app that sent its start): `CancelledError` propagates, one `http.response.start` only. Mutant killed. |
| F5 | P3 | test gap | `test_a_cancelled_caller_is_still_cancelled_once_its_work_has_stopped`, parametrised over every boundary builder (knowledge, embedding, DINO...): the caller task ends cancelled and the slot is released. Mutant killed. |
| F6 | P3 | hygiene | `test_editor_process.py` autouse fixture redirects only `runs/editor-worker-logs` into the per-test `project_tmp` directory (the fixture needs the real root's `.venv`, so a temp `project_root` is not possible: the adapter requires `project_root/.venv`). `released` docstring in `correction_jobs_api.py` corrected (decision 384 settlements). `contracts/README.md` and the S2 report list `completed_unverified` (stored candidate) and imageless `cancelled`; `configs/README.md` floor wording updated. Gemini F4: `request()` sets `_state = "draining"`, `_run` moves `serving`/`draining` to `closing`; no behaviour change (full suite of the drain files green). |

### PM decision on F2 (conservative, pending user review)

Admit only what stops or withdraws work: correction `cancel` and `automatic-references/revoke`. Knowledge `/retrieval` and `/imports/validate` and correction `candidate-review`/`plan-review` stay refused (they run models or can resume work). **Verified, not a finding:** the correction knowledge client (`auto_reference_client.py:342`, `_RETRYABLE_STATUSES = {429, 502, 503, 504}`) retries every `503`, including `service_draining`, inside `max_attempts` and `total_deadline_seconds`; it sleeps its own `retry_backoff_seconds` and does not read `Retry-After`. The retry test now uses the real draining body and header (`test_auto_reference_client.py`). The allowlist was not widened.

### Checks (each once, same bytes)

- 6 files (`test_service_drain`, `test_correction_signals`, `test_knowledge_signals`, `test_auto_reference_client`, `test_service_admission_accounting`, `test_service_signal_front`): 288 passed, 1 failed (my own new "waited for" test; the drain closed before the stop request arrived; test fixed), 1 skipped. Then 19 files (the above changed ones plus `test_editor_process`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_config`, `test_config_r1_edges`, `test_signals_config`, `test_sam3_service`, `test_editor_service`, `test_wp12_vlm`, `test_dino_service`, `test_ocr_server`, `test_store_instance`, `test_embedding_server`, `test_correction_jobs_api`, `test_config_effect_gates`, `test_concept_wiring_config`, `test_loopback_composition_security`, `test_flux_global_listener_admission`): **1612 passed, 23 skipped, 0 failed** (292 s, `-n 2`, `test_slot`, basetemp under `.tmp/s2-fix1/`, `ANTHROPIC_*` cleared). Skips: Linux SIGTERM child, 17 `test_editor_process` tests that need the root `.venv` (absent in a worktree), two Windows open-file store tests, three symlink/short-name host limits.
- `ruff check`: All checks passed. `ruff format --check`: `10 files already formatted`. `flake8` on the same 10 files: no output. `mypy` (project config, `src/image_correction`) `--platform win32` and `--platform linux`: `Success: no issues found in 372 source files` each.
- **Goldens:** none re-pinned. The nine `EXPECTED_PROFILE_DIGESTS` profiles (dev, linux-h200, correction.example, external-vllm-omni-flux2-klein and its 9b sibling, r1-c06-three-route-evaluation, r1-gemini-planner-e2e, r1-private-flux-evaluation, r1-white-mug-e2e) already met the new floor, and none of the 17 raised profiles is a pinned one; `test_auto_reference_off_golden.py` and `test_evidence_hash_scopes.py` pass on the new bytes.

### Mutants (scratch copy `.tmp/s2-fix1/mut`, origin verified under the scratch tree; focused tests, baseline 12 passed)

| # | Mutant | Result |
|---|---|---|
| M1 | any later signal expedites (F1) | killed |
| M2 | the HTTP hook counts as the earlier operator signal (F1) | killed |
| M3 | stop requests admitted in `closing` (F2) | killed |
| M4 | allowlist truthiness instead of `is True` (F2) | killed |
| M5 | correction allowlist also admits `plan-review` (F2) | killed |
| M6 | SAM 3 floor back to `request_deadline_seconds` (F3) | killed |
| M7 | `DrainGate` answers after the response started (F4) | killed |
| M8 | knowledge cancel `raise` -> `return` (F5) | killed |
| M9 | a stop request tracked as a read (never waited for) | killed |

### Configuration audit

| Row | Value | Config / profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `scaling.drain_deadline_seconds` floor | now the end-to-end deadline for SAM 3 and editors | 17 committed profiles raised, comment names the key | `test_a_non_default_deadline_reaches_the_listener_drain`, `test_every_profile_declares_a_deadline_covering_its_cited_floor` | `test_a_deadline_shorter_than_the_served_timeout_is_refused_naming_it` (sam3, sam3-b3, editor-sdxl added) | configurable |
| drain admission allowlist (cancel, revoke) | route set | not a deployment choice | `test_a_work_stopping_request_is_admitted_only_while_draining`, `test_correction_signals` | siblings and `closing` refused (same tests), `test_an_allowlist_that_does_not_say_true_admits_nothing` | `_STOP_WORK_ROUTE` is protocol-bound (the wire paths of the job API) |
| `_signalled`, `_OPERATOR_TRIGGERS` | trigger names | none | the ordered scenarios | n/a | protocol-bound |

### not_run

Full suite and Ubuntu CI (decision 111); the Linux SIGTERM child test and the 17 root-`.venv` editor process tests (no `.venv` in a worktree: the F6 redirect only ran under the non-skipped tests of that file, which spawn nothing; the spawning tests need the canonical checkout or CI); Linux-only `test_linux_process_ownership.py` (still writes `runs/editor-worker-logs/worker-a3-test-owned-log-collision.log` at line 1600 and unlinks it in `finally`; its other `FixtureProcess` users were not changed because their log path is asserted and I cannot run them here); GPU, network, paid calls.

### For the PM

- `runs/editor-worker-logs/` in this worktree holds 24 `worker-*.log` files written 07:16-08:57 on 2026-10-17 by earlier reviewer sessions (ignored by Git, untouched; the count stayed 24 across my runs). Delete at your discretion.
- `server` then a signal keeps the deadline (a second signal expedites); say so if an operator signal after a uvicorn-initiated stop should expedite at once.

### Handoff

- **Current status:** all briefed items done and verified on Windows, uncommitted; `.tmp/s2-fix1/` deleted, no process left running, no Git writes.
- **What was already done:** the findings table above; docs once (`contracts/README.md`, `configs/README.md`, this file's S2 report line).
- **What the next agent must do:** delta review of `DrainController.request`, `DrainGate._admitted_while_draining`, `drain_floor()`, `_stops_work`, and the 17 profile values.
- **What must not be repeated:** the 1612-test run and the nine mutants, unless the bytes change.

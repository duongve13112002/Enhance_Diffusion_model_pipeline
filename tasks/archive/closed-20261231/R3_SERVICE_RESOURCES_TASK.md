> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Batch 9: B4 Step 0 (brief 2026-10-17, Sonnet 5.5; head `e3a8a804`; decisions 315, 371, 373, 411, 413; R-254, R-255, R-261; no source edit yet)

Recall run (`recall.py build`; searches "reranker B4", "restorer validator-only", "paddle venv"): no settled answer to the questions below. Read: plan row 9, audit sections 3-5, `R3-ocr-readers.md`, follow-up rows 442-455, B1 report, `host_service_set.py`, `resource_settings.py`, `reranker.py`, `diacritics_restoration.py`, `concept_pool_loaders.py`, `concept_model_pool.py`, `ocr_settings.py`, committed reranker/restorer/pool/host/OCR profiles. Process note: one early read-only `ls` ran after a `cd` to the main checkout root; it wrote nothing, and the shell is back in the worktree.

### 1. Findings that shape the plan (code inspection, `[CI]`)

- **OCR is already on the block.** B2 moved it: `ocr.resources` + `ocr.gpu_lease`, `OCR_CAPABILITIES` (`ocr_settings.py:30`), host kind `ocr` loaded by `load_ocr_service_settings`, 8 GB budgets from O4 (peak 2.5 GiB; 5 GiB + 1 GiB reserve), H200 budgets stated as starting values. The worker already refuses a build without CUDA or a missing GPU index (`ocr_worker_core.py:127`). Residual OCR work is documentation and a pinning test, not new keys (Q4).
- **The Paddle reader is torch-based.** `requirements-ocr-paddle.txt` pins `torch==2.14.0`, `transformers==5.19.0` (PaddleOCR-VL through `AutoModelForImageTextToText`); there is no `paddlepaddle` package. Audit section 3's Paddle row (`paddlepaddle-gpu`, CC >= 7.0, CUDA >= 11.8) is a planning-time reading that the O4 round superseded (torch 2.14.0+cu130, CC 12.0 measured). A directory listing shows `.venv-ocr-paddle` and `.venv-ocr-surya` in the canonical root (contents not opened). So no venv, wheel or download is needed; nothing is created or installed.
- **Reranker and restorer claims live in four ad-hoc keys** each (`device_ids`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `gpu_sharing`) plus the pool's `footprint` figures and the pool's own `gpu_sharing`. The pool charges members by footprint and checks only `host GPU total` (`concept_model_pool._check_host`); neither member is a host-set member, and `HostServiceKind` has `reranker` but no restorer. The reranker is refused by name in three places (`host_service_set.py:125,228,288`). Today a pool plus DINO/OCR on one 8 GB board is never admitted together: the restorer and reranker bytes are invisible to `admit_static`.
- **Validator-only keys, measured by grep (the detector run in step 6 confirms each):**

| Key | Readers outside validators | Evidence |
|---|---|---|
| `RerankerServiceSettings.unload_when_idle`, `idle_timeout_seconds` | none | `reranker.py:230-231`, validator `:293`; pool owns residency |
| `RerankerServiceSettings.api` (`RerankerApi`, `RerankerTls`) | only the cross-check `RerankerProfile.agree` (`:377`) | no served reranker exists; `concept_pool_loaders.py` docstring |
| `RerankerClientSettings` (all 15 keys) and `RerankerClient` | tests, and `reranker.py` itself; `scripts/retrieval_eval/rerank_pool.py` loads the profile and does not build a client | `rerank_pool.py:807-813`; grep of `src`, `scripts`, `tests` |
| `RerankerServiceSettings.max_concurrent_requests`, `max_queue_requests` (**not in the brief**) | none found (`concept_retrieval_service.py:268,295` read another settings class) | grep |
| Restorer half | `device_ids`, `max_*_bytes`, `gpu_sharing`, `cache_path`, `temp_path`, `attention_implementation`, `resource_probe_timeout_seconds`, `max_batch_prompts`, `max_prompt_characters`, `request_timeout_seconds` are read (`diacritics_restorer_backend.py`, `knowledge_server.py:351,429`); no `api`, no idle keys | grep; `allow_download` is validator-forced `False` (single-value pin, a different class; reported, not changed) |

### 2. Unknowns and failure modes

| # | Unknown / failure mode | Handling |
|---|---|---|
| U1 | The pool takes the lease per member (`on_demand`) or once for the pool (`warm_pool`); `admit_static` models one holder per member. A pool member modelled as an independent `time_shared` member is correct on demand; in a warm pool the members are co-resident under one lease. | Q2: members declare `time_shared` only; warm co-residency stays the pool's `warm_pool` approval (decisions 388, 399), unchanged. |
| U2 | Derived `gpu_sharing` view must keep `lease_terms` equality (`mode`, `lease_directory`) with the pool, or `load_pool_profiles` refuses every committed pair. | Same view as B1 (`gpu_sharing_view`); a test loads the two committed pool profiles. |
| U3 | Reserve now enters backend admission (`free >= budget + reserve`, B1 `admit_free`), one reserve more than today. | Reserve 1 GiB per member (audit example, unmeasured, labelled). Pool footprints must stay >= the member caps (`_check_members`), so `_member_caps` reads the `resources` budget. |
| U4 | Budgets: no `runs/` evidence for reranker or restorer VRAM (`runs/` holds `concept-b6b`, `concept-d-exp`, `r3-ocr-readers`; I have not opened the first two). | Keep the committed figures (restorer 2 GiB, reranker 3 GiB VRAM; 4 and 6 GiB RAM) as `unmeasured` starting values with their source named in the profile comment; I look for a peak figure in `concept-*` once, and use it only if it names the model and device. |
| U5 | Detector: the two skipped rows (`config_effect_allowlist.py:263-274`) hide every key. | Move both classes to `EXTRA_ROOTS` if the tracker can follow `load_pool_profiles` -> `PoolProfiles`; otherwise keep the skipped row with a corrected reason and add per-key reader tests. Remove or rewrite the rows either way. |
| U6 | Hash scopes: three example profiles, host files and `config.py`-adjacent modules change `implementation_sha256` of the evidence manifests that include `reranker.py`/`diacritics_restoration.py`/`host_service_set.py`. | `test_evidence_hash_scopes` and `test_auto_reference_off_golden` run once; re-pin with attribution comments; list stale scopes in the report (U11). |
| U7 | Sibling bug classes (decision 130): units (bytes), reserve per worker, `workers_per_gpu` > 1 (the backends load one model per device), old key accepted next to the new one, `gpu_ids` vs `device_id` mismatch (`cuda:N` string in the pool vs integer id), CPU block with a lease, `warm` unload accepted without the pool approval. | Fail-closed allowlist: a member's `resources.gpu_ids` must equal `{pool.gpu_index}`; capability table refuses everything else; one test per class. |

### 3. Questions (ranked; the default applies and is logged "PM decision pending user review" if unanswered)

1. **Host vocabulary: add `restorer`?** The restorer has no host kind, so its bytes would stay invisible to peers (same hidden claim as today). *Default:* add `restorer` to `HostServiceKind` (additive; every B2 host file and test is unchanged), lift the three reranker refusals, and load each member with its own loader (`load_reranker_profile`, `load_restorer_profile`). The two `dev-8gb` and `gpu-host` example host files gain both members only if the claims fit (checked by `admit_static` in a test); otherwise the files stay as they are and a separate test host file proves the admission.
2. **Capabilities of the two members.** *Default:* `cap: none` (the backends size by HF `max_memory` and a free-memory check, with no allocator cap: to be confirmed in `qwen_reranker_backend.py`/`diacritics_restorer_backend.py` before code), `share: time_shared` only (`budgeted` needs an enforced cap and the in-process pool does not hold ledger entries; `exclusive` is `dedicated`, which the pool refuses), `unload: on_drain` only (`warm` stays the pool's own approved `warm_pool`), `workers_per_gpu: 1`, cuda `release_proof: allocator_zero` with the B1 embedding close check added to both backends (fail closed unless `memory_allocated == 0`), cpu `process_exit`. If you prefer no backend close change, the alternative is `release_proof` limited to what the backends prove today, and I report the gap.
3. **Validator-only keys.** *Default:* **remove and refuse by name**: reranker `unload_when_idle`, `idle_timeout_seconds` (replaced by `resources.lifecycle`), `api`, the whole `client` block, and (after the detector confirms) `max_concurrent_requests` and `max_queue_requests`. `RerankerClient`, `RerankerApi`, `RerankerTls`, `RerankerClientSettings` and the request/auth helpers have no non-test caller, so they go with the keys (tests migrate). A served `rerank-v1` route is not in decision 411 or the plan; if you still plan one, say so and I keep the client under a "kept for a real served route" row, with a test that builds it from a profile. The `RerankerIdentity` digest and `RERANK_PROTOCOL_VERSION` stay (they bind scores).
4. **OCR scope.** *Default:* no new OCR keys. B4 corrects audit section 3 and `R3-ocr-readers.md` (Paddle reader is torch-based, venvs exist, constraints are the venv's torch build and the worker's CUDA check), and adds a test that every committed OCR profile passes `OCR_CAPABILITIES` plus the host admission with the new members present. A `cuda_build` or `min_compute_capability` profile key would be a literal the worker cannot enforce portably, so it is not added.
5. **Committed-profile budgets on the 8 GB host.** With DINO, two OCR readers and the two new members on GPU 0 (`time_shared`), each alone must fit the 8 546 942 976-byte total beside the others' idle residency. *Default:* restorer 2 GiB + 1 GiB reserve and reranker 3 GiB + 1 GiB reserve (both `allocator_zero`, so each keeps one reserve while idle); if `admit_static` refuses the combined host file, I keep the host file unchanged and prove the admission in a test with a labelled fixture instead of shrinking a budget.

### 4. Plan and checkable finish line

| Step | Work | Checkable result |
|---|---|---|
| 1 | Environment and import-origin assertion; read `qwen_reranker_backend.py` close/admission and `diacritics_restorer_backend.py` (cap, allocator) to confirm Q2. | `image_correction` imports from the worktree `src`. |
| 2 | `reranker.py`, `diacritics_restoration.py`: `resources` + `gpu_lease` replace the four resource keys (B1 pattern: derived `device_ids`, `max_ram_bytes`, `gpu_sharing`, `vram_budget_bytes`), capability tables, removed keys refused by name; reranker drops `unload_when_idle`, `idle_timeout_seconds`, `api`, `client`, unread limits per Q3. | Each new key has an override and a refusal test; each removed key has a by-name refusal test; no `le=` clamp added. |
| 3 | Backends: `admit_free(budget, reserve, free)`, per-device `max_memory` from `resources`, `allocator_zero` close check (Q2). `concept_model_pool._member_caps` reads `resources`; `concept_pool_loaders` keeps the device and lease checks with the derived views. | Boundary tests at equality and one byte under for budget + reserve; both committed pool profiles load. |
| 4 | `host_service_set.py` / `resource_admission.py`: `restorer` kind, reranker refusals lifted, member loaders, `_check_gpus` over the new claims. | `test_a_reranker_member_is_refused_by_name_until_b4` replaced by: member admitted, overflow refused (one byte over), `budgeted` refused for both, a missing `resources` block refused, exclusive co-claim refused. |
| 5 | Profiles: `reranker.example.yaml`, `diacritics-restorer.example.yaml` (and host files per Q5); docs: `docs/gpu-execution.md`, audit note section 3 and 5, `R3-ocr-readers.md`, `contracts/README.md` only if a contract text mentions the reranker `api`. | All committed profiles load; docs state `not_run` for GPU. |
| 6 | Detector (U5): `EXTRA_ROOTS` or corrected rows; every flagged key classified exactly once; `_RECORD`-style rows that no longer hold removed. Re-pin golden digests and hash scopes with attribution comments. | `test_config_key_effect*` green; stale-scope list written. |
| 7 | Checks once (test_slot, `-n 2`, `ANTHROPIC_*` cleared): changed tests + `test_auto_reference_reader_inventory`, `test_json_inventory_indirection`, `test_json_depth`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_config_key_effect*`, `test_r1_cli_manifests`; ruff, format, flake8, mypy win32 and linux; 3-8 mutants on a scratch copy (reserve dropped from admission, `restorer` kind removed, allocator-zero check inverted, by-name refusal removed, `time_shared`-only capability widened). | Quoted outputs; unrun items `not_run` with reason. |
| 8 | `## Batch 9: B4 report` with the Configuration audit rows and the local-profile list (keys to drop and add). Scratch under `.tmp/b4/` deleted. | Report present; `.tmp/b4/` removed. |

**Finish line:** both profiles load with `resources`/`gpu_lease`; a host file listing `reranker` and `restorer` members is admitted when it fits and refused one byte over; the pool still loads the two committed pool profiles; every validator-only key is removed-and-refused or has a proved reader; the detector, inventory and golden tests are green (or the failures are named and pre-existing); lint and types clean; GPU live rows `not_run`.

### Configuration impact (before any edit)

New required keys: `reranker.service.resources.*`, `reranker.service.gpu_lease` (cuda only), `diacritics_restorer.resources.*`, `diacritics_restorer.gpu_lease`. Removed and refused by name (no fallback): reranker/restorer `device_ids`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `gpu_sharing`; reranker `unload_when_idle`, `idle_timeout_seconds`, `api`, `client` (Q3 default). New host-file member kind `restorer` (additive). Ignored local profiles: the two member profiles are committed examples only; if any ignored local profile carries a `reranker:` or `diacritics_restorer:` block it must drop the removed keys and add `resources`/`gpu_lease`; the list is in the report.

**Stop for PM** (decision 336): no source, profile, test or doc has been changed except this section.

### B4 progress (after GO; PM answers 1-5 accepted as defaults; implementer Sonnet 5.5)

PM answers: Q1 add `restorer` kind; Q2 `cap none`/`time_shared`/`on_drain`/allocator proof, confirm backends first and record the proof case; Q3 remove `unload_when_idle`, `idle_timeout_seconds`, `api`, whole `client` (+ `max_concurrent_requests`, `max_queue_requests` if the detector confirms), grep `scripts/` and `tools/` first; Q4 no OCR keys; Q5 use measured values / `runs/` evidence, name sources, reserve unmeasured, never shrink a budget, labelled fixture if `admit_static` refuses the combined 8 GB file.

Findings and decisions so far (src edits done, no test run yet):
- **Process note:** two more read-only commands began with `cd` to the main root (a `head`/`grep` of canonical `runs/` evidence); no write. From now on every command starts in the worktree.
- **Backends confirmed:** neither `qwen_reranker_backend.py` nor `diacritics_restorer_backend.py` sets `set_per_process_memory_fraction`; both size by HF `max_memory` plus a free-memory check, so `cap: none` is truthful. Their close calls `empty_cache` and the cublas-workspace clear and checks no allocator figure.
- **Proof case (recorded, deviation from the literal PM wording):** a per-backend `allocator_zero` close check would be false in the warm pool (H200 `concept-models.h200.example.yaml`: restorer and reranker stay resident together and are evicted one by one, so `memory_allocated` is non-zero while the peer lives and the check would strand a lease on a healthy eviction). New proof kind `allocator_zero_on_drain` (`resource_settings.ResourceReleaseProof`): `ConceptModelPool._prove_allocator_zero` probes `memory_allocated(index) == 0` after the last model has closed and no load is reserved (a failed or non-integer answer keeps the lease; the check repeats on a retry). Production probe `concept_pool_loaders.cuda_allocated_bytes` is wired in `knowledge_server` only for the real Transformers factories (injected test factories load nothing). The CPU block uses the same kind vacuously. `claim_from_resources` treats the new kind as `idle: context`, like `allocator_zero`.
- **Client users:** grep of `scripts/`, `tools/`, `src`, `docs`, `contracts`, `configs`, `deploy`: only `scripts/retrieval_eval/rerank_pool.py:807` imports `load_reranker_profile` (profile only). No live user of `RerankerClient`; it is deleted with `RerankerClientSettings`, `RerankerApi`, `RerankerTls`, `RerankerHostLease`, `RerankerError`, `RerankScore/Result`, the wire constants (except `RERANK_PROTOCOL_VERSION`, which stays in the identity digest so fitted thresholds keep their digest) and `parse_rerank_response`. `tests/fixtures/r3_depth_inventory.json:2458` (client answer body) must lose its row.
- **Budget sources (Q5):** the member caps in the committed profiles (restorer 2 GiB VRAM / 4 GiB RAM, reranker 3 GiB / 6 GiB) are kept unchanged, as are the pool footprints (the pool comment says the footprints equal the caps; they are not measurements, contrary to the PM brief's reading). Measured peaks exist in canonical `runs/`: reranker Qwen3-Reranker-0.6B float16 on the 8 GB board, `runs/concept-d-exp/d27-report.json` `peak_vram_reserved_bytes` 1 839 202 304 (pair tokens max 434, pool profile dev-8gb); restorer vit5 float32, `runs/concept-b6b/rs26-fit.out` `peak_vram_reserved_bytes` 950 009 856 (592 model calls). Both are below their kept caps. Reserve 1 GiB each is unmeasured (audit example). `cpu_threads` 1 each = the pool footprint value (a pool value; not applied per member, `torch.set_num_threads` is process-wide).
- **Shape:** new `pool_member_resources.py` (capability tables, `MEMBER_REMOVED_RESOURCE_KEYS`, device/budget helpers). `RerankerServiceSettings` / `RestorerSettings` take `resources` + `gpu_lease`, derived `device_ids`, `max_ram_bytes`, `gpu_sharing`, `vram_budget_bytes(device)`; lease wait must be shorter than `load_timeout_seconds` (the lease is awaited while the pool loads). `RerankerProfile` keeps `service` only and refuses `client` by name. Both backends admit with `admit_free(budget, reserve, free)` and cap `max_memory` per device from the block.
- **Host:** `HostServiceKind` gains `restorer`; `host_service_set._member_claims` is the shared claim loop (service members unchanged: same errors, same host-ref check); pool members read their own profile through `_pool_member_claim` and name no host file (their example profiles are shared by the 8 GB and H200 pools). `validate_pool_host_members` (called from `concept_model_pool._check_host`): a host listing neither member declares no pool claim; listing one requires both under this pool's profiles; then `admit_static` runs over the whole set. `validate_host_service_set(..., 'reranker'|'restorer')` is refused (they are never a serving process).
- Open (superseded by the next entry): profiles and host files, tests, allowlist/EXTRA_ROOTS, depth fixture row, docs, hash scopes, golden digests, lint/type, mutants, report.

**Progress checkpoint 2 (context ~360K; pick up here after a compaction):**
- Runner: `bash .tmp/b4/run_tests.sh <tests>` (test_slot, `-n 2`, ANTHROPIC_* cleared, basetemp under `.tmp/b4/`). Probe scripts in `.tmp/b4/` (`import_check.py`, `probe_admission.py`). Commands always `cd` into the worktree first.
- Done (src): `resource_settings` (proof kind), `resource_admission` (kind `restorer`, idle mapping), new `pool_member_resources.py`, `reranker.py` rewritten (profile only), `diacritics_restoration.py`, both backends (`admit_free`, per-device `max_memory`), `concept_model_pool.py` (`_member_caps` via `_resource_caps`, `allocator_probe` + `_prove_allocator_zero` in the stopper, `validate_pool_host_members` call in `_check_host`), `concept_pool_loaders.py` (`cuda_allocated_bytes`), `knowledge_server.py` (probe wired for real factories only), `host_service_set.py` (`POOL_MEMBER_KINDS`, `_member_claims`, `_load_member_claim`, `_pool_member_claim`, `validate_pool_host_members`). Import check: no cycle; import origin is the worktree.
- Done (profiles): `configs/services/reranker.example.yaml`, `configs/services/diacritics-restorer.example.yaml` (resources + gpu_lease, comments name the measured peaks; host files untouched per PM answer 1).
- Done (tests): `tests/support/pool_member_profiles.py` (`to_cpu`, `set_vram_budget`, `set_ram_budget`); `test_diacritics_restoration`, `test_qwen_reranker_backend`, `test_concept_model_pool` (`_own_caps`) migrated; `test_reranker.py` rewritten as profile-only (client tests deleted with the client). 269 tests across those files + `test_concept_pool_loaders` + `test_concept_pool_owned_load` pass.
- **Finding (Q5):** `probe_admission.py` shows the committed 8 GB host with DINO + two OCR readers + reranker + restorer is **refused** by `admit_static` ("dino ... holding it plus the idle members' resident bytes exceed its total": DINO 7 GiB holding + the pool members' two idle contexts + others exceed 7.96 GiB). The pool-only host (reranker + restorer) is admitted. Per PM answer 5 the committed host files stay unchanged and the pool members are not added to them; admission is proven with labelled fixtures.
- Still to do: new test file `tests/unit/test_pool_member_resources.py` (shape per key for both members: committed values, override, missing key, invalid value, removed keys, no ceiling; host admission: pool-only host exact boundary 5 GiB / one byte under, refused combined 8 GB set, partial/other-profile/lease-dir/undeclared-GPU refusals, member via a service host, `restorer` kind, proof-kind idle residency; pool proof: probe zero/nonzero/None/bool, only after last close, retry repeats the check, lease kept on failure); replace `test_a_reranker_member_is_refused_by_name_until_b4` in `test_host_service_set_b2.py`; remove the client row from `tests/fixtures/r3_depth_inventory.json:2458`; update allowlist rows (RerankerProfile/RestorerSettings -> EXTRA_ROOTS if the tracker can follow, else corrected skip rows) and look at `test_config_key_effect*`; run inventory/hash-scope/golden/manifests tests; docs (`docs/gpu-execution.md`, audit note section 3 and B4 row, `R3-ocr-readers.md`, `configs/README.md:546`, contracts only if they mention the client); lint/format/flake8/mypy win32+linux; 3-8 mutants on a scratch copy; Configuration audit report; cleanup `.tmp/b4`.

**Progress checkpoint 3 (context ~300K; pick up here after a compaction):**
- Done since checkpoint 2: `tests/unit/test_pool_member_resources.py` (shape per key for both members, removed keys by name, CPU form, host admission incl. exact 5 GiB boundary, partial/duplicate/other-profile/lease-dir/undeclared-GPU refusals, OCR beside the pool members, pool proof with labelled doubles incl. a warm two-member overlap); `test_host_service_set_b2` reranker-refusal test replaced by two pool-member tests; `r3_depth_inventory.json` lost the two client rows; `config_effect_allowlist.py`: `RerankerProfile` and `RestorerSettings` moved from `SKIPPED_ROOTS` to `EXTRA_ROOTS`, PINS rows for both `family` keys (snapshot checks now compare the family: `qwen_reranker_artifacts.py`, `diacritics_restoration.py`), one validation-gate row (`RestorerSettings.allow_download`, new test `test_a_restorer_that_downloads_is_refused`), two DERIVATIONS (`gpu_sharing` of both members); `pool_member_resources.py` added to the four evidence manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`); `test_retrieval_eval_cli.py` helpers migrated (CPU form, `gpu_lease`, two-GPU rows now refused at profile load with ValueError "one device"); docs updated (configs/README, gpu-execution, audit note incl. the superseded Paddle row, R3-ocr-readers, R3-concept-wiring, notes README, implementation-notes B4 section, follow-up task Q5 status).
- Checks run (Windows, venv, test_slot -n 2, ANTHROPIC_* cleared): broad run 1 (38 files incl. hash scopes, golden, key-effect, depth, inventory, r1 manifests): `102 failed, 2112 passed, 1 skipped`, all 102 in `test_retrieval_eval_cli.py` (helpers on the old shape, fixed); rerun of cli + new + reranker + host-set + restorer files: `481 passed`. `ruff check` all passed; `ruff format --check`: `25 files already formatted`; `flake8` exit 0; `mypy --platform win32` and `--platform linux` on `src/image_correction`: `Success: no issues found in 371 source files`; `eol_check` clean; new files have no CR.
- Running: mutants (`.tmp/b4/run_mutants.sh`, log `.tmp/b4/mutants.log`, scratch copy `.tmp/b4/mut`): M0 origin control, M1 reserve dropped from reranker admission, M3 proof kind not mapped to an idle context, M4 allocator check inverted, M5/M6 pool guard halves dropped, M8 removed-key refusal disabled, M9 pool host `_check_gpus` skipped, M10 allocator reading type check dropped.
- Still to do (superseded by the report below): read mutant results (add a test for any survivor), list stale hash scopes (changed sources inside the four manifests), final targeted rerun if anything changes, write `## Batch 9: B4 report` (Configuration audit rows, `not_run`, local-profile key list, PM decisions pending), delete `.tmp/b4`, final reply (~10 lines).

## Batch 9: B4 report (Sonnet 5.5 implementer; head `e3a8a804`, work uncommitted in the worktree; decisions 315, 371, 373, 411, 413; R-254, R-255, R-261)

**Result.** The reranker and the diacritics restorer, in-process members of the knowledge host's `ConceptModelPool` (decision 411), are on the shared `resources` + `gpu_lease` blocks (`pool_member_resources.py`). Their old keys are refused by name. A host file can list both; `validate_pool_host_members` admits them against the board with `admit_static`, and the pool checks its own host set at start. OCR needed no new key (B2 moved it); it is pinned by a test. Every validator-only key of the two members is classified once. The committed 8 GB host files still list no pool member because the combined set does not fit (below). No GPU run.

**Changed files (35 tracked + 3 new).** Source: `resource_settings` (proof kind), `resource_admission` (kind `restorer`, idle mapping), new `pool_member_resources`, `reranker` (profile only, client deleted), `diacritics_restoration`, `qwen_reranker_backend` / `diacritics_restorer_backend` (`admit_free`, per-device `max_memory`), `qwen_reranker_artifacts` (family pin), `concept_model_pool` (allocator proof, pool host check), `concept_pool_loaders` (`cuda_allocated_bytes`), `knowledge_server` (probe for real factories), `host_service_set`, and the four evidence manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`). Profiles: `reranker.example.yaml`, `diacritics-restorer.example.yaml`. Tests: new `test_pool_member_resources.py`, `tests/support/pool_member_profiles.py`; changed `test_reranker` (rewritten, client tests deleted with the client), `test_diacritics_restoration`, `test_qwen_reranker_backend`, `test_concept_model_pool`, `test_host_service_set_b2`, `test_retrieval_eval_cli`, `test_knowledge_concept_composition`, `config_effect_allowlist.py`, `r3_depth_inventory.json`. Docs: `configs/README.md`, `docs/gpu-execution.md`, audit note, `R3-ocr-readers.md`, `R3-concept-wiring.md`, `docs/note/README.md`, `implementation-notes.md`, the follow-up task's Q5 status line.

### B4 checks (Windows 11, project `.venv`, test_slot, `-n 2`, `ANTHROPIC_*` cleared, `PYTHONNOUSERSITE=1`)

| Check | Result |
|---|---|
| Broad run 1 (38 files: every changed test + `test_auto_reference_reader_inventory`, `test_json_inventory_indirection`, `test_json_depth`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_config_key_effect`, `test_r1_cli_manifests` + neighbours) | `102 failed, 2112 passed, 1 skipped`; all 102 in `test_retrieval_eval_cli.py` (its helpers wrote the old shape). Fixed. Before it, the first targeted runs found: 16 evidence-scope failures (`pool_member_resources.py` missing from the manifests), 1 depth-inventory failure (two client rows), 2 detector failures (below). All fixed and rerun green. |
| cli + new + reranker + host-set + restorer files | `481 passed` |
| Final targeted rerun (pool, host set, pool loaders, owned load, reranker, restorer, reranker backend, key-effect, depth, inventory indirection, knowledge server, resource admission) | `952 passed, 2 warnings` |
| Hash scopes, golden digests, reader inventory, r1 manifests, non-runtime profiles (final run 4) | `161 passed in 273.01s` |
| New composition test (probe only for real factories) | `7 passed, 1 warning` (the whole file; the warning is a Starlette deprecation) |
| `ruff check` (same 26 files, final run) | `All checks passed!` (first run: 11 findings, fixed: E501 x7, RUF022, SIM300, RUF043) |
| `ruff format --check` (all 26 changed or new Python files, final run after the last edit) | `26 files already formatted` (first run: `3 files would be reformatted`; fixed) |
| `flake8` | exit 0 |
| `mypy` strict `src/image_correction` `--platform win32` and `--platform linux` | both `Success: no issues found in 371 source files` (first run: 1 error, `load_service_settings` got the new pool kinds; fixed with an explicit refusal branch) |
| `eol_check.py` on every tracked changed file | `clean`; the three new files contain no CR |

### B4 mutants (decision 110; scratch copy `.tmp/b4/mut` of src/tests/prompts/configs/contracts/scripts/tasks plus `pyproject.toml`; focused tests, `-x`, 2 workers)

| Id | Mutation | Focused tests | Result |
|---|---|---|---|
| M0 | origin control: `raise ImportError` appended to `pool_member_resources` | `test_pool_member_resources` | killed (collection error, so the harness imports the scratch copy) |
| M1 | reranker admission drops the reserve (`0` for `gpu_reserve_bytes`) | `test_qwen_reranker_backend` | survived, then **killed** by new `test_the_vram_admission_needs_the_budget_plus_the_profile_reserve_free` (equality and one byte under, committed and 3 GiB reserve); the restorer twin is killed by its own copy |
| M3 | `allocator_zero_on_drain` no longer maps to an idle context | pool-member and resource-admission tests | killed (exact 5 GiB boundary) |
| M4 | allocator check inverted (`!= 0` to `== 0`) | `test_pool_member_resources` | killed |
| M5 | pool guard drops "a model is still loaded" | same | killed (probe count in the two-member warm test) |
| M6 | pool guard drops "a load is reserved" | pool-member and pool tests | survived, then **killed** by new `test_no_proof_runs_while_a_peer_is_loading` (restorer idle-stopped while the reranker's load is gated). My first draft of that test (eviction by `max_resident_workers`) failed on the real code, because the eviction runs before the reservation; it was rewritten and then verified against both the real code (pass) and the mutant (fail) |
| M8 | removed-key refusal disabled for the restorer | pool-member and restorer tests | killed |
| M9 | pool host admission skips `_check_gpus` | `test_pool_member_resources` | killed |
| M10 | allocator reading accepts a non-int | `test_pool_member_resources` | killed |

### B4 Configuration audit

Each row names its override (non-default) test and its refusal test. "both" is the reranker and the restorer, parametrized in `test_pool_member_resources.py` (PMR) unless another file is named.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Device and GPU id | `resources.device`, `resources.gpu_ids` | `cuda` with exactly one id, or `cpu` with none; the id must match the pool's device | both: cuda, GPU 0; CPU form via `to_cpu` | PMR `test_another_gpu_is_a_profile_value`, `test_the_cpu_form_takes_no_gpu_values_and_keeps_its_budgets` / rows `two GPUs`, `unknown device`, `budget for another GPU`, `test_a_cpu_block_refuses_a_lease_a_gpu_share_and_an_unsupported_proof`; cli tests `one device` (reranker, restorer) | configurable |
| Workers per GPU | `resources.workers_per_gpu` | must be 1 (the pool loads one model per device) | both: 1 | n/a (single allowed value) / rows `two workers`, `zero workers` | protocol-bound (pool design; not a deployment choice) |
| VRAM budget per GPU | `resources.gpu_vram_budget_bytes` | positive, keys equal `gpu_ids`, no ceiling | reranker 3 GiB, restorer 2 GiB (the member caps they always carried; measured peaks 1 839 202 304 and 950 009 856 bytes in comments) | PMR `test_resource_values_are_deployment_choices_with_no_source_ceiling` (10^13), backend `..._needs_the_budget_plus_the_profile_reserve_free` (both files) / rows `zero budget`, missing key | configurable |
| Reserve | `resources.gpu_reserve_bytes` | integer >= 0 | both: 1 GiB (unmeasured, labelled) | same tests (10^12; reserve 3 GiB in admission) / row `negative reserve`, missing key | configurable |
| RAM budget, CPU threads | `resources.ram_budget_bytes`, `resources.cpu_threads` | positive integers; the pool refuses a footprint below them | reranker 6 GiB, restorer 4 GiB; threads 1 | PMR override (10^15 RAM, 4096 threads); `test_the_cpu_form...` / rows `zero RAM`, `zero threads`, `float RAM`; `test_concept_model_pool` member-cap tests | configurable (`cpu_threads` is only the pool's cap check; torch threads are process-wide) |
| Share | `resources.share` | cuda `time_shared` only (`exclusive` is the `dedicated` mode the pool refuses; `budgeted` needs an enforced cap and a ledger entry the pool lacks); cpu `exclusive` | both: `time_shared` | n/a (single allowed value) / rows `exclusive share`, `budgeted share`, CPU `time_shared` | safety-bound (capability table) |
| Cap kind | `resources.cap` | `none` only (neither backend sets an allocator cap; placement is HF `max_memory` plus a free-memory check) | both: `none` | n/a / rows for the three other caps | safety-bound (truthfulness) |
| Unload and proof | `resources.lifecycle.*` | `on_drain`, idle `null`, release proof `allocator_zero_on_drain` only | both | n/a / rows `warm unload`, `process exit proof`, `per-service allocator proof`, missing lifecycle keys | safety-bound (the pool owns residency; warm stays the pool's approved `warm_pool`) |
| Lease placement | `gpu_lease.lease_directory`, `.lease_timeout_seconds`, `.host_service_set` | timeout finite, > 0, shorter than `load_timeout_seconds`; none on a CPU block; required on cuda | both: `./.tmp/gpu-leases`, 60.0, `null` (the pool's own host reference is authoritative) | PMR override (other directory, 299.0 s) / `test_a_lease_timeout_at_or_over_the_load_deadline_is_refused` (300, 301, 0, nan), missing keys, `test_a_gpu_member_without_a_lease_block_is_refused`, CPU lease row | configurable |
| Removed keys | `device_ids`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `gpu_sharing` (both); `unload_when_idle`, `idle_timeout_seconds`, `api`, `client`, `max_concurrent_requests`, `max_queue_requests` (reranker) | refused by name, with where the value moved | n/a | n/a / PMR `test_a_pre_resources_key_is_refused_by_name`, `test_the_renamed_keys_say_where_they_moved`, `test_reranker.py` removed-keys rows and `test_the_client_block_is_refused_by_name` | n/a (removed) |
| Host kinds | host `members[].kind` `reranker`, `restorer` | in-process pool members: both or neither, under the pool's profiles; never a serving process | committed host files list none | PMR `test_a_pool_only_host_admits_exactly_its_largest_phase...`, `test_a_serving_member_of_a_host_set_sees_the_pool_claims` / partial, other profile, duplicate kind, `test_a_pool_member_is_never_a_serving_process_of_a_host_set`, missing profile file | protocol-bound (vocabulary) |
| Host admission | host `gpus[].vram_total_bytes` against the member claims | `admit_static`: budget + reserve per phase plus the peer's idle context | pool-only host: admitted at exactly 5 GiB | PMR `test_a_budget_edit_moves_the_admission_boundary` / 5 GiB - 1 refused; `test_the_committed_8gb_set_beside_both_pool_members_is_refused_for_bytes`; undeclared GPU; lease-directory mismatches | configurable (profile and host values) |
| Backend admission | derived from `resources` | free memory >= budget + reserve (`admit_free`), `max_memory` per device | n/a | boundary tests in `test_qwen_reranker_backend` and `test_diacritics_restoration` / one byte under refused (`reranker_vram_unavailable`, `restorer_vram_unavailable`) | configurable (derived) |
| Release proof | pool-level, derived | allocator read after the last close and no load reserved; anything but integer 0 keeps the lease; a retry repeats it; no probe, no claim | wired for real factories only | PMR proof tests (zero passes), `test_the_proof_waits_for_the_last_loaded_member`, `test_knowledge_concept_composition.py::test_only_real_member_factories_get_the_allocator_probe` / nonzero, `None`, bool, float, str, negative, probe error, no peer waiting, CPU pool | safety-bound |
| Model family of the pinned snapshot | `identity.family` (both) | single-value Literal, compared in the snapshot check | both | existing identity tests / `test_a_profile_off_the_pinned_identity_is_refused` | artifact-bound (PINS rows, decision 315) |
| Restorer download | `allow_download` | refused when true (one pinned, verified snapshot; no runtime download) | `false` | n/a / `test_a_restorer_that_downloads_is_refused` (validation-gate row) | safety-bound |
| Reranker download | `allow_download` | effective: a CPU profile may download; the GPU example is `false` | `false` | `test_a_cpu_downloading_profile_is_accepted` / `{"allow_download": True}` with a manifest | configurable |
| OCR | `ocr.resources`, `ocr.gpu_lease` (B2) | `OCR_CAPABILITIES` and host admission | 7 OCR profiles, unchanged | PMR `test_each_committed_ocr_profile_passes_its_table_and_the_set_beside_the_pool` (Surya, Paddle) / `test_ocr_settings.py` capability rows | configurable (no key added) |

**Retained literals in the changed path.** `RERANK_PROTOCOL_VERSION "rerank-v1"`: protocol-bound (score marker in the identity digest, so fitted thresholds keep their digest; pinned by `test_the_score_protocol_marker_stays_in_the_identity_digest`). `_REPOSITORY`, `_REVISION`, `_SHA256`, `_CUDA_DEVICE` patterns and `_MAX_PROFILE_BYTES`: protocol-bound. `POOL_MEMBER_*_CAPABILITIES`: safety-bound (rows above). `QWEN3_RERANKER_FAMILY`, `RESTORER_FAMILY`, model, revision and manifest constants: artifact-bound. `POOL_MEMBER_KINDS`: protocol-bound. GiB sizes in tests: test-only. No `defect` remains in the changed path.

**Detector (U5).** `RerankerProfile` and `RestorerSettings` moved from `SKIPPED_ROOTS` to `EXTRA_ROOTS`. The detector flagged five keys; each is classified once: the two `family` Literals (PINS, artifact-bound; the snapshot checks now compare them), `RestorerSettings.allow_download` (validation-gate row with its refusal test), and `gpu_lease` of both (two DERIVATIONS for the `gpu_sharing` views that `host_service_set` reads). `max_concurrent_requests` and `max_queue_requests` were confirmed unread and removed. No `_RECORD` row named these classes, so none needed removing. `test_config_key_effect` is green.

**Stale hash scopes (U11).** All 16 changed source modules sit inside the five top evidence scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`), so each of their scope hashes changed and any evidence bound to them needs requalification (none is claimed). `qwen-base` and `qwen-service` changed only through `qwen21_qualification.py` (its manifest list). The two member profiles have a new `config_sha256`. Host files and runtime golden digests are unchanged: `test_auto_reference_off_golden` needed no re-pin.

**Ignored local profiles (I opened no ignored file, `.secrets/` or local profile).** A local profile that carries a `reranker:` or `diacritics_restorer:` block must drop `device_ids`, `max_ram_bytes`, `max_vram_bytes_per_worker` and `gpu_sharing` (both), and for the reranker also `unload_when_idle`, `idle_timeout_seconds`, `api`, the top-level `reranker.client`, `max_concurrent_requests` and `max_queue_requests`. It must add `resources` (`device`, `gpu_ids`, `workers_per_gpu`, `gpu_vram_budget_bytes`, `gpu_reserve_bytes`, `ram_budget_bytes`, `cpu_threads`, `share`, `cap`, `lifecycle` with `unload`, `idle_timeout_seconds`, `release_proof`) and `gpu_lease` (`lease_directory`, `lease_timeout_seconds` shorter than `load_timeout_seconds`, `host_service_set`; `null` on a CPU block). A local host file that should admit the pool's members lists both under the pool's profiles.

**Findings for the PM.**
1. **Combined 8 GB set is refused for bytes.** DINO (6 + 1 GiB) plus the two idle CUDA contexts of the pool members is 9 GiB against the 7.96 GiB board (`probe_admission.py`, `test_the_committed_8gb_set_beside_both_pool_members_is_refused_for_bytes`). Per your answer 5 the committed host files stay unchanged and the budgets were not shrunk. The pool alone fits (5 GiB). A deployment that runs DINO and the pool on one 8 GB board must lower a budget or add the members to its host file after a decision.
2. **The brief's literal `allocator_zero` was not implemented** (a per-backend check would strand a lease in a healthy warm-pool eviction); pool-level `allocator_zero_on_drain` instead (see the proof case above). The new kind is also a `ResourceReleaseProof` value any later service could use.
3. **The pool footprints are not measurements.** The pool profile's comment says they equal the member caps. I kept the caps and put the measured peaks (from canonical `runs/`) in the profile comments; the reserve (1 GiB) is unmeasured.
4. **Unreachable checks left in place.** `scripts/retrieval_eval/rerank_pool.py:815` and `restore_prompts.py:172` (`len(device_ids) != 1`) can no longer fire, because the profile refuses two GPU ids first. Out of scope, so untouched (P3).
5. **Residual, B5 / GPU round.** The H200 warm pool's 12 GiB residency is checked against the GPU total but not summed with peers in host admission. The `allocator_zero_on_drain` probe is only exercised through labelled doubles; `torch.cuda.memory_allocated` was never called on a GPU.
6. **Paddle.** The reader runs on Transformers 5.19.0 and torch 2.14.0+cu130; the audit note's `paddlepaddle-gpu` row was a planning-time reading and is marked superseded. No venv, wheel or download was created; the existing `.venv-ocr-paddle` was only listed.

**`not_run`.** Any GPU or H200 run, the real allocator probe, a live Paddle/Surya round, Linux (Ubuntu CI), the full suite, and the 8 GB combined-set live admission.

**PM decisions pending user review.** The pool-level proof kind `allocator_zero_on_drain`; `family` pinned as artifact-bound (a tautological compare beside the Literal, kept so the pin has a reader); `RestorerSettings.allow_download` kept as a validation gate (always false); the host files left unchanged; `lease_timeout_seconds < load_timeout_seconds` as a member rule; `host_service_set: null` in the member profiles.

**Process disclosures.** Five read-only commands began with `cd` to the main checkout root early in the task (no write). Read-only listings of the canonical root (`.venv-ocr-paddle` package names and `pyvenv.cfg`, `models/ocr`, `.cache`) were issued from the worktree. Four tool-guard blocks (inline interpreter, run-time `cp` target, `PYTHONPATH=$(pwd)`, a `<` redirection) stopped commands before they ran. The first draft of `test_no_proof_runs_while_a_peer_is_loading` was wrong and was rewritten (see M6). Scratch under `.tmp/b4/` is deleted at the end.

### B4 handoff

- **Current status:** B4 finish line met on Windows, uncommitted, awaiting review; GPU and Linux rows `not_run`.
- **What was already done:** everything above; docs updated once.
- **What the next agent must do:** review the high-risk surface (`concept_model_pool._prove_allocator_zero` and the stop path, `host_service_set.validate_pool_host_members`, the removed `RerankerClient`); the PM runs the Ubuntu CI and decides the combined 8 GB host question.
- **What must not be repeated:** the batch runs above (record them `not_run`, superseded) and the mutant runs unless the target changed.

## Batch 9: B4 fix round 1 report (Sonnet 5.5 implementer; head `8338bc6c`, work uncommitted; decisions 112, 130, 315, 336, 411, 414; R-254, R-261; Step 0 `trivial`)

Input: `tasks/R3_SERVICE_RESOURCES_B4_REVIEW.md` (Sonnet, RETURN: F1-F7) and Gemini's review (READY, P3 1-3). The full deduplicated list is fixed in this one attempt. Every P2 has a test that failed first: red baseline = `HEAD` sources in a scratch copy with the new tests on top. No GPU, network, paid call, install or Git write.

### Findings

| Id | Sev | Fix | Test |
|---|---|---|---|
| F1 | P2 | `peer_lease_labels` maps the host kinds `reranker`/`restorer` to the one label the pool publishes (`CONCEPT_POOL_LEASE_LABEL`, moved to `gpu_lease.py` beside the other protocol labels), then subtracts the caller's own label. The pool has no peer from its members; sam3, editor and the execution manager see one peer, `concept-models`, not two labels nobody publishes | `test_pool_members_listed_by_a_host_are_not_lease_peers`, `test_a_warm_pool_stays_warm_on_a_host_that_lists_its_members` (real file lease; the pool stays `running` after a use) |
| F2 | P2 | On demand, `_starter` keeps its lease in `_held` from acquisition and no longer releases it in an `except`; the manager's cleanup `stop` after a failed, timed-out or cancelled start probes first and releases only on integer 0. `_prove_allocator_zero` ignores the stopping member's own reservation (other members' reservations still skip the probe), and an on-demand member that never took its lease is not probed. A non-zero, non-int, `False`, `True`, `None`, string, negative or raising probe keeps the lease; the retry (next use or `aclose`) repeats the probe | on demand: `test_a_failed_on_demand_load_keeps_the_lease_until_the_allocator_reads_zero` (6 answers x error/timeout), `..._that_left_nothing_releases_the_lease`, `test_a_cancelled_on_demand_load_keeps_the_lease_while_bytes_remain`, `test_a_lease_that_was_never_taken_is_not_probed_or_blamed`; warm: `test_a_failed_warm_load_keeps_the_host_lease_until_the_allocator_reads_zero` (6 answers), `..._that_left_nothing_releases_the_host_lease`, `..._beside_a_peer_that_is_loading_is_not_probed`; property `test_property_the_host_lease_goes_back_only_on_an_integer_zero_after_a_failed_load` |
| F3 | P2 | **One source of truth: the pool's `gpu_sharing`** takes the lease for every member. A member's `gpu_lease.host_service_set` must be `null` (refused by name, saying the host file is the pool's `gpu_sharing.host_service_set`; `validate_pool_member_host_set`), and its `lease_directory`/`lease_timeout_seconds` must equal the pool's: `load_pool_profiles` and `rerank_pool.py` share one `lease_terms` (mode, directory, timeout) and refuse a difference naming both. Removal of the member keys was rejected: `restore_prompts.py` takes the restorer's own lease from `settings.gpu_sharing` (no pool there), so its timeout is effective on that path, and one member profile serves both the 8 GB and the H200 pool | `test_a_member_host_service_set_is_refused_with_where_the_value_lives` (both members), `test_a_member_lease_timeout_other_than_the_pools_is_refused_naming_both` (59.0, 61.0), the existing directory-mismatch tests |
| F4 | P3 | Explicit, not unblocked: on demand a member whose stop failed keeps the lease (fail-closed), so its peer is refused at once by name (`_refuse_stranded_peer`) instead of waiting out the lease timeout anonymously; the stranded member is reaped, and its proof repeated, by its own next use or `aclose`. Unblocking the peer was rejected because the stranded member's bytes are unproven. A warm pool already names the blocker through admission | `test_a_member_stranded_by_an_unproven_release_blocks_its_peer_by_name` |
| F5 | P3 | `False` added to the parametrized probe answers (the code was right; the test gap let the review's mutant M3 survive) | `test_an_allocator_that_is_not_an_integer_zero_keeps_the_lease[False]`; mutant M2 below |
| F6 | P3 | `configs/README.md` lines 313-314 reworded: pool members carry `host_service_set: null`; the proof reads "before the lease is handed back", not "every release" | docs |
| F7 / G2 | P3 | **Labelled residual, no fix:** the H200 warm 12 GiB residency is checked against the GPU total but not summed with peers in host admission (the H200 has the margin, the 8 GB board lists no member). Recorded in `implementation-notes.md` | n/a |
| G1 | P3 | Removed the two unreachable `len(device_ids) != 1` checks (`rerank_pool.py`, `restore_prompts.py`): the member profile refuses two GPU ids and a CUDA block has one, so `device_ids[0]` is the only device. A one-line comment says so; no test referenced the messages | n/a |
| G3 | P3 | **Kept, no change:** `identity.family != QWEN3_RERANKER_FAMILY` (and the restorer twin) is the artifact pin's reader beside the model, revision and manifest compares in one chain, and the config-effect detector registers it (`config_effect_allowlist.py`, row `qwen_reranker_artifacts.py|verify_qwen3_reranker_snapshot`). Already a PM decision pending review | n/a |

**Residuals, labelled.** (1) H200 warm 12 GiB not summed with peers (F7). (2) A warm peer whose load is reserved but whose record is not yet `STARTING` makes the stopping member skip its probe for a few event-loop steps, so the manager can drop the lease unproven in that window; closing it needs an async state check in the stopper (not done: nothing is allocated in that window, so no concrete wrong result). (3) In a warm pool a start whose shared-lease wait itself fails settles `STOPPED` without a probe (this member loaded nothing). (4) The real `torch.cuda.memory_allocated` probe is still `not_run`.

### Class sweep (decision 130)

- **F1, host-file vocabulary versus lease-protocol labels.** Every reader of `host.members`/`HostMember` in `src` (grep): `peer_lease_labels` (fixed once; its callers are the pool, `editor_service`, `sam3_service` and the execution manager in `resources.py`, all fixed through it), `_member_claims`, `_load_member_claim`, `validate_pool_host_members` (all already branch on `POOL_MEMBER_KINDS`), `_member_claim` (refuses pool kinds as a serving process), `_label` (a ledger label, not a lease protocol label). No other reader assumes a serving process.
- **F2, release without proof.** Every site that gives a GPU lease back in the pool: `_starter` except (removed), `_stopper` (proof first, release last), the manager's `_drop_gpu_lease` (only after a stop settled `STOPPED`, which in the pool means the proof passed; the exception is residual 3), `_close` (reaps `STOP_FAILED` through the stopper). `AsyncResourceLease.release` in `use`/`_load` returns the manager lease, not the GPU. Paths now tested: clean stop, failed close, failed load, timeout, cancellation, eviction (existing `_make_room` stop), reap on retry, probe error, every non-int form.
- **F3, a key that governs nothing on the path it names.** Member lease keys: `lease_directory` (compared with the pool's and the host file's: effective), `lease_timeout_seconds` (effective alone in the standalone harness, equal to the pool's everywhere else), `host_service_set` (nothing reads it: must be `null`). The other member keys were classified in the B4 audit and are unchanged.

### Checks (Windows 11, project `.venv`, `test_slot`, `ANTHROPIC_*` cleared, `PYTHONNOUSERSITE=1`, once each)

| Check | Result |
|---|---|
| Red baseline (`HEAD` sources, new tests) | `29 failed, 155 passed, 1 warning, 1 error`; 11 tests red: `test_a_cancelled_on_demand_load_keeps_the_lease_while_bytes_remain`, `test_a_failed_on_demand_load_keeps_the_lease_until_the_allocator_reads_zero`, `test_a_failed_warm_load_keeps_the_host_lease_until_the_allocator_reads_zero`, `test_a_failed_warm_load_that_left_nothing_releases_the_host_lease`, `test_a_lease_that_was_never_taken_is_not_probed_or_blamed`, `test_a_member_host_service_set_is_refused_with_where_the_value_lives`, `test_a_member_lease_timeout_other_than_the_pools_is_refused_naming_both`, `test_a_member_stranded_by_an_unproven_release_blocks_its_peer_by_name`, `test_a_warm_pool_stays_warm_on_a_host_that_lists_its_members`, `test_pool_members_listed_by_a_host_are_not_lease_peers`, the property test. The `False` row passes on `HEAD` (test gap only) |
| `test_pool_member_resources.py` (final) | `171 passed`; both new files together were `183 passed` before the property test was added |
| Neighbours (pool, owned load, host set b2, reranker, restorer, retrieval eval cli, editor and SAM warm pools, shared-GPU warm resources, gpu lease, resource admission, concept wiring, knowledge composition, reranker backend) | `977 passed, 1 skipped, 2 warnings` |
| Config effect, key effect, off golden, concept stack parity, non-runtime profiles, served evidence, h200 profile, embedding resources, ocr settings | `530 passed` |
| Reader inventory, evidence hash scopes, r1 manifests, json inventory indirection | `337 passed` (no re-pin: scope hashes are computed, and `gpu_lease.py` and `host_service_set.py` were already inside the stale scopes) |
| `--hypothesis-profile=explore` (pool, restorer, owned load, resource admission) | `321 passed`; the new property alone under `explore`: `1 passed` |
| `ruff check` (11 changed Python files) | `All checks passed!` (first run: E501 x2 and I001 in `host_service_set.py`; fixed) |
| `ruff format --check` | `11 files already formatted` (first run reformatted one test file) |
| `flake8` | exit 0 (first run: two E501; fixed) |
| `mypy` strict `src/image_correction`, `--platform win32` and `--platform linux` | both `Success: no issues found in 371 source files` |
| `eol_check.py` | `clean` (my first edit script wrote CRLF into `reranker.py` and `diacritics_restoration.py`; fixed with `--fix`) |

### Mutants (decision 110; scratch copy `.tmp/b4-fix1/mut`, import origin checked under the scratch `src`; the two focused test files, `-x`)

| Id | Mutation | Result |
|---|---|---|
| M1 | own reservation counts again (`if self._reserved`) | killed (`test_a_failed_warm_load_keeps_the_host_lease...[123456]`) |
| M2 | `type(allocated) is not int` to `not isinstance(allocated, int)` (the review's M3) | killed (`[False]`) |
| M3 | probe even without a taken lease (guard removed) | killed (`..._never_taken_is_not_probed_or_blamed`) |
| M4 | starter releases its lease in an `except` before the proof (the F2 defect) | killed (`..._failed_on_demand_load_keeps_the_lease...[error-123456]`) |
| M5 | pool kinds stay raw peer labels (the F1 defect) | killed (`..._are_not_lease_peers`) |
| M6 | stranded-peer refusal never fires | killed (`..._stranded_by_an_unproven_release...`) |
| M7 | `lease_terms` drops the timeout | killed (`..._lease_timeout_other_than_the_pools...[59.0]`) |
| M8 | member host-set rule inverted | killed (first by the committed-profile test, because of `-x`; the dedicated refusal test is red on `HEAD` too) |

### Configuration audit: rows changed

| Row | Before | After |
|---|---|---|
| Lease placement (`gpu_lease.*`) | timeout shorter than the load deadline; `host_service_set` `null` by convention; the pool's own `gpu_sharing` set the wait, so the member timeout was validated only | `lease_directory` and `lease_timeout_seconds` must **equal the pool's `gpu_sharing`** (`load_pool_profiles`, `rerank_pool.py`; the refusal names both values; test rows `59.0`, `61.0`, directory); `host_service_set` **must be `null`** (the refusal says where the value lives; both members). Override test: the PMR override (other directory, 299.0 s) is still a valid member profile, and the pool-side equality is the second half. Class: configurable (one value, two profiles that must agree); effective alone only in `restore_prompts.py` |
| Release proof | after the last close, no load reserved | before every lease release: after the last close **and after a failed, timed-out or cancelled load**; own reservation excluded; a member without a taken lease is not probed. Tests as in F2. Class: safety-bound |
| Host kinds / peer labels | `reranker`, `restorer` listed as raw peer kinds | resolved to `concept-models` for every reader (peer-label tests). Class: protocol-bound (vocabulary) |
| New behaviour: stranded member | silent lease timeout for the peer | peer refused by name; reaped on the stranded member's next use or `aclose`. Class: safety-bound |
| Retained literal | `CONCEPT_POOL_LEASE_LABEL "concept-models"` in `concept_model_pool.py` | moved to `gpu_lease.py` (protocol-bound, a lease marker label), re-exported by `concept_model_pool` |

No `defect` literal remains in the changed path.

### Changed files (this round)

Source: `concept_model_pool.py`, `gpu_lease.py`, `host_service_set.py`, `pool_member_resources.py`, `reranker.py`, `diacritics_restoration.py`, `concept_pool_loaders.py`, `scripts/retrieval_eval/rerank_pool.py`, `scripts/retrieval_eval/restore_prompts.py`. Tests: `test_pool_member_resources.py`, `test_concept_pool_loaders.py`. Docs: `configs/README.md` (lines 313-314), `docs/gpu-execution.md` (pool-member bullet), `implementation-notes.md` (B4 section), this report. `tasks/R3_SERVICE_RESOURCES_B4_REVIEW.md` is the untracked reviewer file, kept unchanged.

### `not_run`

GPU, H200, a real `torch.cuda.memory_allocated` probe, Linux (Ubuntu CI), the full suite, any network or paid call. The earlier batch runs on unchanged bytes were not repeated (superseded by the delta runs above).

**Process disclosures.** Two commands were blocked by the tool guard before they ran (an inline `python -` and a shell append to this file); I used Grep/Read and the Edit tool instead. Scratch under `.tmp/b4-fix1/` is deleted at the end. No `.secrets/`, ignored profile or canonical-root file was opened.

### B4 fix round 1 handoff

- **Current status:** F1-F7 and Gemini 1-3 addressed; uncommitted in the worktree; re-review the delta only.
- **What was already done:** everything above; docs updated once.
- **What the next agent must do:** review the delta (`concept_model_pool._starter/_stopper/_prove_allocator_zero/_refuse_stranded_peer`, `host_service_set.peer_lease_labels`, `concept_pool_loaders.lease_terms`); the PM runs the Ubuntu CI and decides the pending items (member lease timeout equal to the pool's, residual 2).
- **What must not be repeated:** the broad runs above on unchanged bytes, and the mutant runs unless the target changed.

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

## Batch 11: S5 Step 0

Brief 2026-10-17, Sonnet 5.5, worktree `r3-svcres-s5`, branch `r3-svcres-s5-20261017`, base `1daf3097` (S2 and S3 not merged here; this batch touches neither the drain code nor client dispatch). Decisions 315, 371, 373, 407-410, 413; R-254, R-255, R-261. High risk (protocol, identity, lifecycle). **No source, profile, test or doc has been changed except this section.** Recall: `build` plus two searches ("attach mode vLLM SGLang gateway backend", "Qwen3.8-27B-FP8 identity registry"); only the design note rows (sections 8, 10, 11 Q4) matched, nothing newer is settled. Read: design note sections 1-2, 8, 10-12; N038, N079; decisions 407, 408 (409 only as an omitted line); `vlm_gateway.py`, `vlm_runtime.py`, `qwen_service.py` (class map), `vlm_selection.py` (descriptor), `config.py` `VisionSettings` / `VisionServiceSettings`; the 23 committed `vision:` blocks (read-only probe `.tmp/s5/vision_profiles.py`, to be deleted). Process note: one read-only `cd` to the main checkout root happened while locating the pinned research clones (`.cache/research/vllm-src`, `git show` only); nothing was written there and the shell is back in the worktree. The `.venv` is the canonical one in the main checkout (the worktree has none, per PLATFORM_GPU_RULES).

### 1. Findings that shape the plan (code inspection, `[CI]`)

- **Most of the planned `backend.*` keys already exist under other names.** `vision.runtime` (`llama_cpp|vllm|sglang`) is the kind and selects the N030 request-field adapter (`vlm_runtime.py:326-357`); `runtime_release` + `runtime_revision` are the version pin, validated against `SUPPORTED_RUNTIME_PINS` (vLLM `v0.30.0`/`ced6857a...`, SGLang `v0.5.20`/`94602c9c...`, `vlm_runtime.py:42-46`, `config.py:1453-1456`); `server_parallel_slots` is the concurrent sequences, `context_size` the context tokens, `weight_quantization` / `quantization_variant` the quantization. Genuinely new: `parallelism`, `max_queue_requests`, `image_limit_per_prompt`, `media_fetch`, and the whole attach mode. Q1.
- **The gateway is llama.cpp-only by construction.** `_validate_gateway` refuses anything but `managed_local` (`config.py:1682`), `managed_local` refuses any runtime but llama.cpp (`:1474`), `create_vlm_gateway_app` takes a `QwenSupervisorPool`, `_forward` uses `pool.lease`, `_GatewaySignals` reads `pool.supervisors`/`replica.stranded`/`.loaded` (`vlm_gateway.py:208-237,392-410`). Today `vllm`/`sglang` profiles exist only as `external` clients that call a server directly (`configs/vlm-vllm.example.yaml`, `vlm-sglang.example.yaml`) with the Qwen3.5-2B safetensors identity (`validate_weight_identity`, `config.py:1359-1385`).
- **Inline-only images are already enforced for every backend** by the gateway request validator (`_inline_image_bytes`: `data:image/(png|jpeg|webp);base64` full match, magic bytes, pixel bound; `vlm_gateway.py:75,520-553`). S5 makes the policy a profile value, adds an attach-time check and per-backend tests.
- **The gateway forwards a non-200 upstream body verbatim** (`Response(content=payload, status_code=status)`, `vlm_gateway.py:387`). For llama.cpp on loopback that stays (unchanged behaviour); for an attached vLLM/SGLang, an error body can echo prompt text, so it must be replaced by a fixed code (bug class "error-body echo", section 6).
- **`SignalCounters` already has `starting` and `failed` with `fault_code`** (S1, `service_signal_front.py:26-68,129`), so readiness mapping needs no contract change; `queue_limit/queue_depth` are 0 for the gateway today (`vlm_gateway.py:230`).
- **`vlm_selection` qualifies only `(gguf, llama_cpp)`** (`VlmProviderDescriptor.require_supported`, `vlm_selection.py:128-143`); kind and runtime revision are already in `VlmProviderDescriptor.digest`. So the llama.cpp digest does not move, and an attached backend stays `unqualified_model_runtime_format_quantization` for planner binding until a live qualification exists (`not_run` here). The gateway can still serve it; nothing may claim it as qualified.
- **The Vast plan's model has no registry entry.** Decision 408 serves `Qwen/Qwen3.8-27B-FP8` on SGLang/vLLM, but `validate_weight_identity` pins the safetensors identity to the Qwen3.5-2B repository (`config.py:1380-1384`) and `APPROVED_VLM_GGUF_IDENTITIES` holds only GGUF entries. Q3.

### 2. Research evidence (primary sources, fetched 2026-10-17 with the summarising page fetcher unless "source")

| # | Question | Source (URL) | Version / date | Finding used | Label |
|---|---|---|---|---|---|
| R1 | Current releases against our pins | `https://api.github.com/repos/vllm-project/vllm/releases/latest`, `.../sgl-project/sglang/releases/latest` | vLLM `v0.31.0` (2026-10-05); SGLang `v0.5.21` (2026-10-02) | Our researched pins are one release behind (`v0.30.0`, `v0.5.20`). N079 already serves SGLang `0.5.21` for diffusion only. Pins stay unless the PM orders a bump (Q4). | D |
| R2 | vLLM routes | `https://docs.vllm.ai/en/latest/serving/online_serving/` | page date 2026-10-14, no version | `/health` "Health check", `/version` "Version information", `/ping`, `/metrics`, `/v1/models`, `/v1/chat/completions`. The page states no status codes, key coverage or image forms. | D |
| R3 | vLLM `/health` semantics | `https://raw.githubusercontent.com/vllm-project/vllm/v0.30.0/vllm/entrypoints/serve/instrumentator/health.py`; route location also confirmed in the pinned clone `.cache/research/vllm-src` (`ced6857a`) | v0.30.0 | 200 with an empty body when the engine check passes (and when there is no engine client); 503 only on `EngineDeadError`; any other exception is not handled there. So 200 does not prove the model is the declared one. | D (source) |
| R4 | vLLM `/v1/models` | pinned clone `vllm/entrypoints/openai/models/api_router.py` | v0.30.0 | Returns `OpenAIServingModels.show_available_models().model_dump()` with status 200. The card fields (`id`, `root`, `max_model_len`) are **not read yet**. | D (source), fields A |
| R5 | vLLM image forms | `https://docs.vllm.ai/en/latest/features/multimodal_inputs/`; `https://raw.githubusercontent.com/vllm-project/vllm/v0.30.0/vllm/multimodal/media/connector.py` | page 2026-10; source v0.30.0 | `image_url` parts, several per message; `--limit-mm-per-prompt.image N`; remote fetch timeout `VLLM_IMAGE_FETCH_TIMEOUT` 5 s; `--allowed-media-domains` (http(s) only), `VLLM_MEDIA_URL_ALLOW_REDIRECTS=0`. Source: `load_from_url` takes `data:` (base64 only; other encodings `NotImplementedError`), http(s), and `file` (needs `--allowed-local-media-path`, contained after `resolve()`), anything else `ValueError`. `image_url.detail` unsupported is carried from the design note (fetched 2026-10-15, not re-read). | D / source |
| R6 | vLLM server args | `https://docs.vllm.ai/en/latest/cli/serve/` (first 100000 of 128328 characters) | no version | `--served-model-name` (default: the model), `--max-num-queued-reqs` / `--max-num-queued-tokens` -> HTTP 503 "so the client can retry on another instance", `--max-num-seqs`, `--limit-mm-per-prompt` (the page lists `{}` and also says "Defaults to 999 for each modality": unreconciled), `--max-model-len`, `--quantization`, `--api-key` covers only `/v1`, `/v2`, `/inference`, `--allowed-local-media-path` default empty, `--enable-sleep-mode` default False. | D |
| R7 | vLLM metrics | `https://docs.vllm.ai/en/latest/design/metrics/` | no version | `/metrics`, prefix `vllm:`; `vllm:num_requests_running` (Gauge), `vllm:kv_cache_usage_perc` (Gauge, 0-1), `vllm:admission_rejections_total` (Counter, "by reason"). The waiting gauge appears only as "(also, `_swapped` and `_waiting`)": the exact name `vllm:num_requests_waiting` is the design note's reading (2026-10-15), not confirmed today. | D, waiting name A |
| R8 | SGLang `/health`, `/v1/models`, `/server_info` | `https://raw.githubusercontent.com/sgl-project/sglang/v0.5.21/python/sglang/srt/entrypoints/http_server.py` (first 100000 of 110230 characters) | v0.5.21 (not our pin) | `/health` and `/health_generate` share one handler: 503 while gracefully exiting; 503 while `ServerStatus.Starting`; 200 without generating for `/health` when the generation switch is off; otherwise it sends a **one-token generation** with a 20 s default timeout and answers 503 (marking `UnHealthy`) on timeout. `/v1/models`: 200, `id` and `root` = served model name, `max_model_len` = context length. `/model_info`: `model_path`, `served_model_name`, `weight_version`, `architectures`, `has_image_understanding`. `/server_info`: resolved server args, `launch_command`, `"version": __version__`. `/metrics` is attached by a middleware when enabled (route not in the portion read). | D (source) |
| R9 | SGLang native API doc | `https://docs.sglang.io/basic_usage/native_api.html` | no version | `/health`, `/health_generate`, `/get_model_info`, `/server_info` exist; no status codes or `/v1/models` on the page (R8 covers them from source). | D |
| R10 | SGLang image forms | `https://docs.sglang.io/basic_usage/openai_api_vision.html`; `.../sglang/v0.5.21/python/sglang/srt/utils/common.py` (first 100000 of 169817) | v0.5.21 | Doc: `image_url` with an https URL, several images allowed; base64 and local paths not on the page. Source `load_image`: http(s), `file://`, a local path ending in an image extension, `data:` base64, and **any other string decoded as bare base64**; remote downloads go through `download_remote_media` (domain allowlist, redirect limit, 64 MiB cap). So SGLang would read a path or a bare string if the gateway ever forwarded one; the gateway forwards only `data:image/...;base64,` bodies. | D / source |
| R11 | SGLang metrics | `https://docs.sglang.io/references/production_metrics.html` | no version | `--enable-metrics` (default False), `http://<host>:30000/metrics`; gauges `sglang:num_running_reqs`, `sglang:num_queue_reqs`, `sglang:token_usage`. | D |
| R12 | SGLang server args | `https://docs.sglang.io/advanced_features/server_arguments.html` (first 100000 of 306139) | no version | `--served-model-name` (default None: the model path is the name), `--max-running-requests` (None), `--max-queued-requests` (None), `--context-length`, `--quantization`, `--api-key`, `--tp-size` 1, `--mem-fraction-static`, `--enable-metrics` False. `--limit-mm-data-per-request` and `--allowed-local-media-path` were not found in the portion read. | D, gap |
| R13 | Prometheus text format | `https://prometheus.io/docs/instrumenting/exposition_formats/` | text format 0.0.4 | `name{label="v",...} value [timestamp]`; `# HELP`/`# TYPE` comment lines; value any Go `ParseFloat` including `NaN`, `+Inf`; label values escape `\\`, `\"`, `\n`. The parser must reject non-finite and negative counts rather than pass them on. | D |
| R14 | llama.cpp `llama-server` | carried from the design note section 8 and N038 (not re-fetched) | b10883 (`91f6a6cf`) | `/health` 503 "Loading model" then 200; the existing supervised probe (`_default_readiness_probe`) stays as is. `/slots` is not read by the repo and S5 does not add it (unchanged behaviour). | D (carried), CI |
| R15 | Not read; labelled assumption until attempt 1 reads it from the pinned clones (`.cache/research/vllm-src`, `sglang-src`, `git show` only) | - | - | vLLM `/version` body shape (`{"version": ...}` assumed); vLLM model-card fields; whether SGLang `/v1/models` and `/server_info` sit behind `--api-key`; whether vLLM/SGLang accept `response_format` `json_schema` (the gateway forwards it today for llama.cpp); behaviour at v0.5.20 against the v0.5.21 source read above. Anything still unread fails closed (refusal), never a guessed accept. | assumption |

### 3. Unknowns and failure modes

| # | Unknown / failure mode | Handling |
|---|---|---|
| U1 | Key namespace overlap (section 1). | **Q1** |
| U2 | An attached backend is not `managed_local` (no artifacts, no supervisor) and not `external` (it needs the gateway and server sizing). The mode matrix in `validate_deployment_and_artifacts` assumes two values. | **Q2** |
| U3 | Model identity for decision 408 (`Qwen3.8-27B-FP8`). | **Q3** |
| U4 | Version pins one release behind (R1). | **Q4** |
| U5 | `/health` is not an identity proof: vLLM 200 means "engine alive" (R3); SGLang `/health` may cost a generation (R8). | Readiness = health 200 **and** `/v1/models` lists exactly the alias **and** the reported version equals the declared release when the backend reports one. A poll never runs faster than a profile `readiness_poll_interval_seconds`, each probe is bounded by `readiness_probe_timeout_seconds` (both exist); a backend that cannot report a version is `identity: declared` in service-info and the version check is `not_applicable`, never "matched". |
| U6 | Backend swap between polls (a different model or version behind the same URL): a TOCTOU window equal to the poll interval. | Every poll re-verifies identity; every 200 chat response must echo `model` equal to the alias (else fixed 502 `backend_identity_mismatch`, body dropped); a poll mismatch flips `/ready` to 503 `failed` with fault code `backend_identity_mismatch` until a later poll matches again (no silent serve while mismatched). The window is documented, not claimed closed. |
| U7 | Capacity probe (`/metrics`): off by default on SGLang, unauthenticated on vLLM, text parsing hazards (R13). | Metrics only enrich the `service-signals/1` capacity block (`queue_depth`, `slots_busy`); readiness never depends on them; an unreachable, unparsable or stale (older than `dispatch`-style TTL, a profile value) scrape degrades to the gateway's own counts and is reported as `capacity_source: local`, never as "ready" or "not saturated". |
| U8 | Backend error and refusal bodies (vLLM 503 queue limit, 4xx validation echo). | For attached kinds: non-200 -> fixed code (429/503 -> 503 `upstream_unavailable` with `Retry-After`; vLLM cannot be told apart from an engine fault, so no `overloaded` guess), body discarded; llama.cpp passthrough unchanged. |
| U9 | `response_format` / structured output support per backend is unread (R15). | The adapter keeps an explicit capability set per kind; an undocumented capability is refused with `unsupported_field` before forwarding. If attempt 1 finds `json_schema` documented for neither, the attached profile declares `structured_output: json_object` or refuses at load. |
| U10 | Lifecycle: an attached pool owns no process. `lifespan` calls `pool.stop`; the readiness poller is a new background task. | The attached pool has no stop-the-backend path (no process object exists to stop; asserted by test); the poller is created in the lifespan and cancelled and awaited at shutdown; two app lifecycles in one process leave no task or thread. Drain stays S2. |
| U11 | `validate_host_service_set(resolved, "vlm")` and the B3 `resources`/`gpu_lease` admission assume a managed VLM. An attached backend holds a GPU the lease cannot see. | Attached profile: `resources: null`, `gpu_lease: null` (like `external`); the operator owns placement and the service-info says `gpu_lease: operator_owned`. How `host_service_set` treats a null block is read in attempt 1; if it refuses, the attached profile is excluded from host sets by an explicit named rule, never by a silent skip. |
| U12 | Platform: vLLM/SGLang are Linux/container servers (R2, design note). The adapter is HTTP only. | Contracts and parsers are platform-neutral; tests run on Windows with recorded fixtures (labelled doubles). No live evidence. |
| U13 | Gateway cap: `max_concurrent_requests <= replicas x sequences` (`config.py:1692`) with `replicas` = data-parallel engines behind one URL. | `backend.parallelism.data` is the declared `replicas` for attached kinds; the llama.cpp value must equal `len(replica_device_groups())` (cross-check). |
| U14 | Request fields: vLLM wire fields differ (`max_completion_tokens`, `thinking_token_budget`), SGLang has no thinking budget and rejects `top_k` 0. | Already enforced by `VlmRuntimeAdapter`; S5 adds a per-kind golden of the gateway-allowed field set and a test that a field of another kind is `unsupported_field`. |

### 4. Questions (ranked; each default applies and is logged "PM decision pending user review" if unanswered)

1. **Namespace (U1).** Do you want one `vision.backend` block with all nine brief keys, moving `server_parallel_slots`, `context_size`, `runtime_release`/`runtime_revision` and `weight_quantization` into it (old names refused by name, about 23 profiles plus `count_qualification`, `qwen_smoke`, `vast_host`, `vlm_selection`, `cli` and their tests migrated), or the smaller change? *Default (B):* the existing keys stay the home of kind (`runtime`), version pin (`runtime_release`+`runtime_revision`), sequences (`server_parallel_slots`), context (`context_size`) and quantization (`weight_quantization`/`quantization_variant`); a new required block `vision.backend` holds only `parallelism {tensor,pipeline,data}`, `max_queue_requests`, `image_limit_per_prompt` and `media_fetch` (null block for `external`). One truth per fact, no alias, smaller blast radius while S2 and S3 merge; the brief's `backend.kind` etc. are documented as pointers in `configs/README.md`. Option A is a pure rename and can follow later.
2. **Attach mode shape (U2, U11).** *Default:* new `deployment_mode: attached` (kinds `vllm` and `sglang` only; `managed_local` stays llama.cpp only), the gateway fronts a backend the operator started, no artifacts, no supervisor, `resources: null`, `gpu_lease: null`, backend URL **loopback only** (a non-loopback or HTTPS backend with its own key is not in S5), `identity: declared` in service-info. The existing `external` client profiles keep calling a server directly, unchanged.
3. **Model identity for the Vast round (U3).** *Default:* S5 adds no registry entry. The committed attached examples declare the existing Qwen3.5-2B safetensors identity (as the external examples do). The Vast brief adds the `Qwen3.8-27B-FP8` identity (repository, revision, hashes from the Hub API, `artifact-bound`) and relaxes `validate_weight_identity` for it; the adapter itself is identity-agnostic and checks only alias, kind and version.
4. **Version pins (U4).** *Default:* keep `v0.30.0` and `v0.5.20` (N030 researched their request fields); a backend that reports another version is refused. Moving to `v0.31.0`/`v0.5.21` needs the N030-style field research and an addition to `SUPPORTED_RUNTIME_PINS` (artifact-bound), as its own task.
5. **`media_fetch` (decision 315 against a safety invariant).** *Default:* required profile key; the only accepted value is `inline_only`, classified `safety-bound` (vLLM names local media access a security risk, R6; SGLang reads paths and bare strings, R10); any other value is refused by name. Remote fetch stays unimplemented, not hidden as a choice.

### 5. Fail-closed invariant (allowlist form)

An attached backend receives a request only when **all** hold: the profile validated (kind in `{vllm, sglang}` and equal to `runtime`; `(release, revision)` in `SUPPORTED_RUNTIME_PINS`; `media_fetch` is `inline_only`; backend URL is loopback; `data` x `tensor` x `pipeline` sized so the gateway cap fits; every `backend` key stated); the latest readiness reading is fresh and says health 200, `/v1/models` lists exactly the alias (exact string equality, no normalisation), and the reported version, when the backend reports one, equals the declared release; the request passed `validate_gateway_request` with the kind's own field allowlist and only inline `data:image` parts; and the response is accepted only for status 200, a JSON object whose `model` equals the alias. Every other state ends in a named refusal with a fixed code and no echoed backend body. There is no fallback to another backend kind, replica, model or URL, and a failed capacity probe never produces "ready".

### 6. Bug-class catalogue and tracked tests (pre-mortem classes; attempt 1 writes the tests first)

| Class | Cases | Tracked tests (`tests/unit/test_vlm_backend_*.py`) |
|---|---|---|
| Protocol / platform | health 200/503/302/non-JSON; `/v1/models` empty, many ids, duplicate ids, alias lookalike (Unicode, case, trailing space), oversized body; Prometheus text with labels, escapes, duplicate series, missing gauge, `NaN`, `+Inf`, negative or fractional count, comment injection, very long line; vLLM vs SGLang gauge names; redirects never followed; response and metrics bodies bounded; `file://`, `http(s)://`, bare base64, `DATA:`, `data:...;charset`, SVG, GIF, `image_url.detail`, extra keys never reach the backend; fields of another kind refused; error body of a 4xx/5xx never echoed (attached) | recorded-fixture adapter tests per kind (fixtures labelled doubles, with source URL and version in the file header), `test_media_forms_refused_for_every_kind`, `test_other_kind_fields_unsupported`, `test_backend_error_body_is_not_echoed`, `test_llama_cpp_passthrough_is_unchanged` |
| Identity / binding | kind != runtime; pin outside `SUPPORTED_RUNTIME_PINS`; alias missing or second model listed; reported version differs; backend swapped between polls; response `model` echo differs; two kinds with the same alias and different digests; llama.cpp descriptor digest unchanged (golden) | `test_attach_refuses_alias_or_version_mismatch`, `test_swap_between_polls_flips_ready`, `test_response_model_echo_checked`, `test_descriptor_digest_binds_kind_and_pin`, `test_llama_cpp_digest_unchanged` |
| Concurrency / lifecycle | admission above `data x sequences`; cancellation releases the slot; two overlapping requests on one attached pool both run (no serialisation) up to the cap and the next gets 429; poller started and cancelled with the app, two lifecycles leave no task or thread; `pool.stop` never touches the backend; poll in flight at shutdown; stale capacity reading expires; `starting` before the first good poll (`/ready` 503 `service_starting` + `Retry-After`) | `test_attached_pool_overlaps_requests`, `test_poller_lifecycle_leaves_no_task`, `test_stop_does_not_reach_the_backend`, `test_capacity_reading_expires_to_local`, `test_ready_is_503_until_first_good_poll` |
| Failures | connection refused, timeout, slow health beyond the probe timeout, truncated JSON, partial read, response too large, metrics unreachable while health is fine (ready, `capacity_source: local`), backend 429/503 mapped to the fixed code, gateway deadline during a backend call | `test_backend_down_is_503_not_ready`, `test_metrics_failure_never_changes_readiness`, `test_truncated_and_oversized_responses_are_502` |
| Configuration (decision 315) | each new key: non-default override and refusal (missing, bool, float, string, zero, negative); no `le=` clamp; mode matrix (`attached` with artifacts, with `resources`, with a remote URL, kind llama.cpp, `managed_local` with kind vllm) | `test_backend_key_override[...]`, `test_backend_key_refused[...]`, `test_attached_mode_matrix`, `test_every_committed_profile_declares_backend` |
| Property tests (decision 130, `hypothesis`, `ci` profile derandomised; reviewers use `--hypothesis-profile=explore`) | (1) `parse_prometheus_gauges(text, names)` returns only finite, non-negative values for the requested names or raises `BackendProtocolError`, never another exception, and round-trips generated valid exposition text; (2) `parse_models(bytes, alias)` over arbitrary bytes and JSON is `True` only for a list holding exactly one entry whose `id == alias`; (3) `accept_response(status, bytes, alias)` is success only for 200 + JSON object + `model == alias`; (4) any image URL not matching the inline form is refused for every kind | `test_prometheus_parser_property`, `test_models_parser_property`, `test_response_acceptance_property`, `test_non_inline_image_property` |

### 7. Plan and design sketch

New module `vlm_backend.py`: `BackendAdapter` Protocol (kind, `forward_url`, field/capability allowlist, `readiness(transport)`, `capacity(transport)`, `accept_response`); `LlamaCppAdapter` wraps the existing `QwenSupervisorPool` with no behaviour change; `VllmAdapter` and `SglangAdapter`; an injectable `BackendTransport` (bounded httpx GET with `trust_env=False`, no redirects) so fixtures replace the network; `AttachedBackendPool` with the pool surface the gateway already uses (`lease`, `stop`, `supervisors`, `busy_replicas`, `closed`) so `create_vlm_gateway_app` keeps one code path; the gateway gains the response-acceptance seam and the `starting`/`failed` mapping. `config.py`: `VisionBackendSettings`, `deployment_mode: attached`, validators per Q1-Q5. `vlm_selection.py`: unchanged qualification (attached stays unqualified). Not touched: `qwen_client.py` dispatch (S3), drain code (S2), `qwen_service.py` supervised start.

| Step | Work | Checkable result |
|---|---|---|
| 1 | Environment and import-origin assertion; read R15 items from the pinned clones; write the fixture files with source headers. | Fixture headers cite URL, version, fetch date. |
| 2 | Tests first for the catalogue (they fail for the right reason). | Named tests exist and fail before code. |
| 3 | `vlm_backend.py` (parsers, adapters, transport, pool). | Property tests and fixture tests green. |
| 4 | `config.py` block, mode matrix, migration of all committed profiles (list below), new attached examples. | All profiles load; override and refusal tests green. |
| 5 | Gateway wiring (pool type, response acceptance, signals mapping, service-info `backend` block with `identity: declared`), `cli`/`serve_vlm_gateway` pool factory. | Gateway tests for both pool kinds green; llama.cpp tests untouched and green. |
| 6 | Hash scopes and golden re-pins; checks once (ruff, format, flake8, mypy win32 and linux, changed tests through the test slot with `-n 2`); 3-8 mutants on a scratch copy (drop the alias check, drop the version check, echo the error body, widen `media_fetch`, serve before first poll, poller not cancelled, accept NaN gauge). | Quoted outputs; unrun items `not_run` with reason. |
| 7 | Docs once (section 9 list), audit rows, `## Batch 11: S5 report`, delete `.tmp/s5/`. | Report present; scratch removed. |

**Per-profile migration list** (23 `vision:` profiles, probe above): `backend: null` for the five `external` profiles (`external-qwen`, `services/correction`, `vlm-llamacpp`, `vlm-vllm`, `vlm-sglang`); a llama.cpp `backend` block (`parallelism` equal to the replica groups, `max_queue_requests: null`, `image_limit_per_prompt` equal to the gateway cap, `media_fetch: inline_only`) for the 18 `managed_local` profiles (`dev`, `linux-h200`, `external-editor`, `external-sam3`, `external-sglang-qwen-image-2-1`, `external-vllm-omni-flux2-klein`, `-9b`, `flux2-klein-native-mask`, `qwen-image-2-1`, `r1-c06`, `r1-gemini-planner-e2e`, `r1-private-flux`, `r1-white-mug-e2e`, `evaluation/r3-gen-8gb`, `r3-gen-8gb-correction`, `services/vlm`, `vlm-b3`, `vlm-b3-single-gpu`); two new attached examples (`configs/services/vlm-attached-vllm.example.yaml`, `...-sglang.example.yaml`). Also the derived Vast profile generator (`vast_host.py profile`) and `configs/hosts/*.example.yaml` only if the host-set rule of U11 needs it; ignored `*.local.yaml` profiles are listed for the PM patch at handoff.

**Stale hash scopes (U11, expected):** `config_sha256` and YAML bytes of all 23 profiles; the nine pins in `test_auto_reference_off_golden.py` that load a `vision:` block (dev and H200 at least; the test recomputes, old and new 8-hex prefixes recorded); implementation hashes through `config.py`, `vlm_gateway.py` and the new `vlm_backend.py` in every manifest whose closure imports them (the exact list is computed by `test_evidence_hash_scopes.py` at the end, not claimed now); no evidence is reused. `VlmProviderDescriptor.digest` for llama.cpp: unchanged (golden test).

**Docs at acceptance only:** `configs/README.md` (key table and the brief-key pointers), `docs/deployment.md`, `docs/qwen-vlm.md`, `contracts/README.md` (service-info `backend` block, fault code `backend_identity_mismatch`, `capacity_source`), `implementation-notes.md`, a new research note under `docs/note/` with its index entry (R1-R15), `tasks/EDITOR_VLM_RULES.md` only if the VLM rule text changes.

### 8. Configuration impact (before any edit)

New required keys: `vision.backend` (null for `external`) with `parallelism.{tensor,pipeline,data}`, `max_queue_requests`, `image_limit_per_prompt`, `media_fetch`; new `deployment_mode: attached`. No source clamp (`le=`) on any of them; no hidden default. Removed keys: none under Q1 default B (Option A would remove four). Literals to classify at handoff: signal and route paths `protocol-bound`; Prometheus metric names and the `/v1/models`, `/health`, `/metrics` paths `protocol-bound`; `inline_only` as the sole `media_fetch` value `safety-bound` (Q5); parser size bounds for backend bodies `protocol-bound`; `SUPPORTED_RUNTIME_PINS` entries `artifact-bound`; poll interval, probe timeout, capacity TTL `configurable` (existing keys, plus one TTL key to add if none fits, `configurable`); test literals `test-only`. Any retained deployment constant in the changed path is a `defect`.

### 9. Finish line (checkable)

Both attached examples and all 23 committed profiles load; each new key has an override and a refusal test; an attached gateway with a recorded vLLM fixture and a recorded SGLang fixture serves a chat request, returns the fixed codes for every failure in section 6, reports `starting`/`serving`/`failed` correctly in `/ready`, and never serves on an alias, kind or version mismatch; two overlapping requests run concurrently up to the declared cap; llama.cpp gateway tests and digest are unchanged; the four Hypothesis properties pass in the `ci` profile; ruff, flake8 and mypy (win32 and linux) are clean; mutants are reported; live vLLM/SGLang vision qualification, multi-GPU data parallelism and any Linux execution are `not_run` with the reason "no Linux GPU host here".

**Stop for PM** (decision 336): awaiting answers to Q1-Q5 (defaults apply if unanswered) and the instruction to start.

## Batch 11: S5 report

Sonnet 5.5 implementer, worktree `r3-svcres-s5`, branch `r3-svcres-s5-20261017`, head `3958c49c` (S2 drain merged) plus the uncommitted changes below; decisions 315, 371, 373, 407-410, 413; R-254, R-255, R-261. High risk (protocol, identity, lifecycle). Step 0 approved; PM answers Q1-Q5 applied (pending user review, logged by the PM in STATUS). No Git write was made. Client dispatch (S3) and drain code (S2) are untouched.

### Result

`vision.deployment_mode: attached` fronts an operator-started vLLM v0.30.0 or SGLang v0.5.20 on loopback with the existing gateway. The gateway starts, stops and sizes nothing; it polls `/health`, `/v1/models` (exactly the alias), the version route (`/version` or `/server_info`) and an optional `/metrics`, and serves only on a fresh, ready reading. Readiness and capacity map into `service-signals/1`; an unready or swapped backend is state `starting` (never `failed`). Images stay inline-only. Identity is `declared`, never verified at the weight level. **Live vLLM and SGLang qualification is `not_run`** (no Linux GPU host here); every backend body in the tests is a double reconstructed from the pinned sources, not recorded traffic. llama.cpp keeps its supervised path unchanged.

### What changed

| Area | Change |
|---|---|
| `vlm_backend.py` (new) | Parsers (`require_listed_alias`, `parse_reported_version`, `release_matches`, `parse_prometheus_gauges`), bounded no-proxy no-redirect transport, `AttachedBackend` poller (thread, `poll_once` never raises), `AttachedBackendPool` (gateway pool surface, capacity, signals mapping, `backend` block), `LlamaCppAdapter` (passthrough) and `AttachedAdapter` (fixed codes, alias echo), `attached_spec` / `attached_pool` factories |
| `vlm_gateway.py` | `GatewayPool` union, `adapter` seam (`finish`), `BackendNotReadyError` -> 503, poller start in the lifespan, `backend` block in service-info, `serve_vlm_gateway` accepts `attached` (factory seam), inline-only rule comment classified |
| `config.py` | `deployment_mode: attached`, `VisionBackendSettings` / `VisionParallelism`, `ATTACHED_VLM_CAPABILITIES`, `_validate_attached` / `_validate_attached_gateway`, `server_parallel_slots` `le=16` clamp removed (managed keeps 2..16 in its validator), only a `service_profile: vlm` profile may own an attached backend, messages say "external or attached" |
| `resource_settings.py`, `resource_admission.py` | `unload: resident` and `release_proof: none` (valid exactly together); a resident member claims idle residency `model` |
| `vlm_selection.py` | `endpoint_mode` accepts `attached` (reads as `configured_external_expectation`); qualification unchanged, so an attached backend is still `unqualified_model_runtime_format_quantization` for planner binding |
| Profiles | all 23 committed `vision:` profiles state `backend: null`; new `configs/services/vlm-attached-vllm.example.yaml`, `vlm-attached-sglang.example.yaml` and host files `configs/hosts/gpu-host-attached-vlm.example.yaml`, `gpu-host-attached-vlm-sglang.example.yaml` (declared values, unmeasured) |
| Evidence manifests | `vlm_backend.py` added to the four implementation-hash manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) |
| Tests | `test_vlm_backend_config.py` (112), `test_vlm_backend_protocol.py` (228), `test_vlm_backend_gateway.py` (206), `tests/support/vlm_backend_doubles.py`; effect-scan rows in `config_effect_allowlist.py`; nine golden pins re-pinned; three existing assertions updated |
| Docs (once) | `docs/note/R3-s5-backend-protocols.md` + index, `configs/README.md`, `docs/deployment.md`, `docs/qwen-vlm.md`, `contracts/README.md`, `implementation-notes.md` |

### Findings (self-review, fixed in this attempt)

| # | Sev | Class | Finding | Fix |
|---|---|---|---|---|
| F1 | P2 | binding | A full profile (`service_profile: null`) with an attached vision validated, but no in-process client exists for it; the pipeline branches on `deployment_mode == "external"` and would have fallen through to the managed path. | `RuntimeSettings.validate_standalone_roles` refuses an attached backend outside a `vlm` service profile (`protocol-bound`); test `test_a_full_profile_cannot_own_an_attached_vision_backend`. This also closes the central-client-guard item: no pipeline path can reach an attached vision. |
| F2 | P3 | wrong message | Attached profiles hit "external vision deployment cannot claim local artifacts / set launch defaults / claim local topology". | Messages say "external or attached"; matrix tests assert the exact text. |
| F3 | P3 | registry | Four evidence manifests did not list `vlm_backend.py`, so their closure test failed. | Added to all four; `test_evidence_hash_scopes.py` green. |
| F4 | P3 | lint | `BackendResponseRefused` broke N818; E501, format and a non-breaking hyphen in a test literal. | Renamed `BackendResponseRefusedError`; `ruff format`; escape in the literal. |
| F5 | P3 | hygiene | New files written by the editor tool had CRLF. | Converted to LF; `eol_check.py` clean. |

Residual (not fixed, named): (a) `service_starting` on a chat carries `Retry-After` (it is in `ADVISED_READY_REASONS`), `backend_identity_mismatch`, `upstream_rejected` and `invalid_upstream_response` do not; S3's endpoint-list dispatch must classify the two new codes (`service_starting` retry later, `backend_identity_mismatch` try another endpoint). (b) The declared bytes of the resident member are unmeasured and never compared with the real board. (c) `identity: declared`: a backend that serves other weights under the right alias and version is not detected. (d) vLLM `/health` stays 200 while the engine is alive, not proof of the model; SGLang `/health` may cost a generation (20 s default), hence the long probe timeout. (e) The poll thread is a daemon with a bounded join; a poller still alive after `freshness_seconds` at stop raises `AttachedPoolError` from `stop()` (tested with a gated probe); how the S2 close reports that error was not exercised end to end. (f) `/ready` with `ready_public: true` stays `{"ready":bool}`; the `backend` block (kind, versions, reason) is behind the service key.

### Configuration audit

Configuration impact (Step 0): new required block `vision.backend` and mode `attached`, no clamp, no hidden default. Removed key: none (the `le=16` clamp on `server_parallel_slots` is gone, the managed 2..16 rule moved into its validator).

| Row | Value | Config key / source | Override test | Refusal test | Example / profile | Result |
|---|---|---|---|---|---|---|
| model family / variant / format | Qwen3.5-2B safetensors identity (no new identity, Q3) | `vision.artifact_*`, `required_weight_format`, `vlm.providers.*` | existing identity tests | `test_the_attached_mode_matrix_refuses_what_the_gateway_cannot_own` (artifacts) | both attached examples | pass |
| backend kind | `vllm` / `sglang` | `vision.runtime` | `test_the_attached_examples_load_with_the_declared_identity[vllm,sglang]` | matrix row `runtime=llama_cpp` | examples | pass |
| version pin | `v0.30.0` / `v0.5.20` | `runtime_release`, `runtime_revision` | poller tests with `+build` label | matrix rows other release / revision; poller mismatch | examples | pass |
| endpoint | loopback `http://127.0.0.1:8000/v1` | `vision.base_url` | root-url test | matrix rows remote host, https | examples | pass |
| parallelism | tensor 1, pipeline 1, data 1 | `vision.backend.parallelism.*` | `test_parallelism_override_multiplies_to_the_declared_gpus`, `test_parallelism_data_raises_the_admitted_sequences` | mismatch product, each degree 0 / -1 / float / str / bool / null, missing | examples | pass |
| sequences | 8 | `server_parallel_slots` | pool-capacity tests | gateway cap above data x slots | examples | pass |
| context | 28672 | `context_size` | existing | matrix `context_size=None`, output budget above context | examples | pass |
| quantization | `fp8` (declared) | `weight_quantization` | existing | existing identity refusals | examples | pass |
| queue limit | 16 / null | `vision.backend.max_queue_requests` | `test_queue_limit_override_is_accepted` (null, 1, 4, 1024) | 0, -1, float, str, bool, missing | examples (16) | pass |
| image limit | 66 | `vision.backend.image_limit_per_prompt` | `test_image_limit_override_must_cover_the_gateway_image_count` | below gateway count, 0, -1, float, str, null, bool | examples | pass |
| backend block by mode | `null` or block | `vision.backend` | `test_every_committed_profile_states_the_backend_key` | attached without block, managed / external with a block, missing key | all 23 profiles + examples | pass |
| devices / VRAM / RAM | cuda, GPU 0, 41e9 + 2e9 reserve, 16 GiB, 4 threads (declared, unmeasured) | `vision.resources.*` | `test_a_host_too_small_for_the_resident_claim_refuses_the_member` (45e9 fits, 40e9 refused) | cpu, `time_shared`, `budgeted`, cap, workers 2 | examples + host files | pass (values unmeasured) |
| lifecycle | `resident` / `none` | `resources.lifecycle` | host-set admission of both examples | pairing table (8 rows), other capability tables refuse `resident` | examples | pass |
| lease / host set | no lease taken; host admits | `vision.gpu_lease` | `test_the_attached_examples_are_admitted_as_resident_members_of_their_host` | timeout set | examples | pass |
| readiness | poll 2 s / 10 s, probe 5 s / 25 s | `readiness_poll_interval_seconds`, `readiness_probe_timeout_seconds` | freshness-window test | matrix rows null | examples | pass |
| gateway limits | cap 8, images 66, deadline 300 s | `vision.service.*` | gateway tests | port collision, cap, deadline | examples | pass |
| media | inline `data:image` only | none (`safety-bound`) | `test_an_inline_image_is_accepted_for_every_backend_kind` | 24 non-inline forms x 3 kinds + property | - | pass |
| request fields | per-kind allowlist | `vlm_runtime.py` adapter table | - | other-kind fields and 20 undocumented fields refused for every kind | - | pass |
| retries / cache / temp / output paths / workers | none added; the gateway scope dirs are the existing `managed_runtime_environment` | existing | - | - | - | n/a (reason: no new retry, path or worker) |

### Literal classification (changed path)

| Literal | Class | Reason |
|---|---|---|
| `/health`, `/version`, `/server_info`, `/v1/models`, `/metrics`, gauge names (`vllm:num_requests_*`, `sglang:num_*_reqs`) | `protocol-bound` | pinned server routes |
| `PROBE_BODY_BYTES` 4 MiB, `_MAX_VERSION_CHARACTERS` 64, `_MAX_GAUGE_COUNT` 2**53 | `protocol-bound` | parser bounds on a foreign body; 2**53 is where floats stop being exact |
| `PROBES_PER_CYCLE` 4 | `protocol-bound` | probes issued by one cycle; scales the configurable timeout into the freshness window |
| reason / code strings (`backend_*`, `service_starting`, `upstream_*`, `invalid_upstream_response`) | `protocol-bound` | wire codes |
| `data:image/(png|jpeg|webp);base64` | `safety-bound` | SSRF: vLLM fetches http(s) and `file` media, SGLang http(s), `file://`, paths and bare base64; no profile key (PM answer 5) |
| attached capability table (`exclusive`, `none`, `resident`, `none`) | `safety-bound` | the gateway owns no process, memory or lease, so no other sharing or release claim is honest |
| attached forbidden launch keys (`image_*_tokens`, timeouts, `server_gpu_layers`, ...) | `protocol-bound` | llama-server launch settings with no meaning for an operator-started server |
| attached only in a `vlm` service profile | `protocol-bound` | no in-process client exists |
| `SUPPORTED_RUNTIME_PINS` entries | `artifact-bound` | unchanged |
| managed `server_parallel_slots` 2..16 | `protocol-bound` | the supervised `llama-server` wire limit, moved from a schema clamp into the managed validator |
| thread name `vlm-backend-poller`, `identity: "declared"`, `gpu: "operator_owned"` | `protocol-bound` | service-info vocabulary |
| poll interval, probe timeout, queue limit, image limit, parallelism, capacity | `configurable` | profile values |
| test literals (ports, aliases, bodies) | `test-only` | doubles |
| defects | none | - |

### Checks (each once on the final bytes unless stated)

| Check | Result |
|---|---|
| Targeted tests through the limiter, `-n 2`, 34 files (config, VLM, identity, planner binding, token limit, vast host, effect gates / scan / key-effect, selection, resources, admission, B3, host set, runtime, drain, signals, golden pins, hash scopes, the three new files, count qualification, qwen smoke, cli, gpu preflight, requirement runtime, warm resources) | `1 failed, 3210 passed, 4 skipped in 304.42s`. The one failure, `test_config.py::test_qwen_inference_profile_overrides_and_fail_closed_boundaries`, was my own wording change ("server launch defaults" dropped "server"); fixed, then `test_config.py`, `test_vlm_backend_config.py`, `test_wp12_service_profiles.py`, `test_config_effect_scan.py`, `test_config_key_effect.py`: `416 passed in 54.62s`. The 4 skips are Windows symlink / SIGTERM limits |
| Earlier on intermediate bytes (superseded, not repeated) | existing-test fallout run (two assertions updated), hash-scope run after adding `vlm_backend.py` to four manifests (93 passed), golden re-pin (11 passed), effect scan rows (123 passed) |
| `ruff check` (18 changed files) | `All checks passed!` |
| `ruff format --check` (same files) | `18 files already formatted` (the last full run); after the final one-message edit, `config.py` and `test_vlm_backend_config.py`: `2 files already formatted` |
| `flake8` (same files) | no output, exit 0 |
| `mypy --platform win32` and `--platform linux` (374 source files) | `Success: no issues found in 374 source files` (both) |
| `eol_check.py` | `eol_check: clean`; the nine new untracked files were converted to LF by hand |
| Hypothesis | `ci` profile (derandomised) only; properties: alias listing, release match, Prometheus gauges (two), answer acceptance, inline-only media gate |
| Not run | full suite, Ubuntu CI, Hypothesis `explore`, any live server |

An abandoned wider run (157 test files, about 3,300+ tests) was stopped at 4% because it would not finish in a useful time; its processes were stopped by PID and nothing from it is claimed.

### Mutants (scratch copy `.tmp/s5/mut`, focused tests, `-n 2`; all 12 killed)

| # | Mutant | Result |
|---|---|---|
| M1 | drop the alias check in `_probe` | killed (2 failed) |
| M2 | drop the version check | killed (2 failed) |
| M3 | return the backend error body instead of the fixed 502 | killed (1 failed) |
| M4 | serve (state `serving`) without a reading | killed (2 failed) |
| M5 | `AttachedBackendPool.stop` no longer stops the poller | killed (1 failed) |
| M6 | accept a negative gauge | killed (1 failed) |
| M7 | drop the `resident`/`none` pairing | killed (1 failed) |
| M8 | widen the attached capability table to `time_shared` | killed (1 failed) |
| M9 | ignore `parallelism.data` in the pool capacity | killed (1 failed) |
| M10 | trust a stale reading | killed (1 failed) |
| M11 | closed pool reports the backend's load | killed (1 failed) |
| M12 | accept any version with the declared prefix | killed (1 failed) |

Baseline in the scratch copy: 546 passed (the three new files). Mutants never replace tracked tests; the harness is deleted with `.tmp/s5/`.

### Stale hash scopes and re-pins (expected)

`config_sha256` of all 23 profiles (the key `vision.backend` is added; stripping it from the identity payload reproduces the old nine golden digests, checked for dev, linux-h200 and r1-white-mug); the nine golden pins in `test_auto_reference_off_golden.py` re-pinned (old -> new 8-hex: dev 7668ff21 -> 4f3b7760, linux-h200 64848bfa -> fc09a893, correction 8581539f -> 25216c9e, klein-9b 4421a474 -> eacf5e02, klein add737a0 -> 668b44bf, r1-c06 a367600f -> 5ba48a0a, r1-gemini 6d88df18 -> 269c1c2c, r1-private 2dc21d20 -> f7ee772e, r1-white-mug 45c05f56 -> 95826669); the implementation hashes through `config.py`, `vlm_gateway.py`, `vlm_backend.py`, `vlm_selection.py`, `resource_settings.py`, `resource_admission.py` (manifests list `vlm_backend.py` now); the llama.cpp `connection_sha256` of a role call identity moves with the new key, the `VlmProviderDescriptor.digest` of the llama.cpp descriptor does not (only the `endpoint_mode` annotation was widened; the dump is identical). No earlier evidence is reused. Ignored `*.local.yaml` profiles need `backend: null` added by the PM patch (not visible to this worktree).

### `not_run`

| Item | Reason |
|---|---|
| live vLLM v0.30.0 / SGLang v0.5.20 start, `/version`, `/server_info`, `/metrics`, image chat, `json_schema` enforcement | no Linux GPU host; bodies are reconstructed doubles |
| multi-GPU tensor / pipeline / data parallelism, `--max-num-queued-reqs`, `--limit-mm-per-prompt.image` | same |
| the 8 GB / H200 sizing of the declared budgets | unmeasured |
| full suite, Ubuntu CI, Windows+Ubuntu dispatch | worktrees never run the full suite (workflow rule 111) |
| non-loopback attached backend (HTTPS plus backend key) | later task (PM answer 2) |
| FP8 27B identity | Vast brief (PM answer 3) |
| Hypothesis `explore` profile | reviewers' hunt; the `ci` profile ran |

### Handoff

- **Current status:** S5 implemented, self-reviewed, uncommitted in the worktree; checks above; scratch `.tmp/s5/` deleted.
- **What was already done:** Step 0 (approved), research closed from the pinned clones, all code, 23 profiles + 2 examples + 2 host files, tests, docs, mutants.
- **What the next agent must do:** review the delta; S3 should classify the new chat codes; the Vast brief adds the FP8 identity and measures the real budgets; a Linux GPU round qualifies both servers (checklist in `docs/qwen-vlm.md`).
- **What must not be repeated:** the pinned-source reads (recorded in `docs/note/R3-s5-backend-protocols.md`), the mutant set, the profile migration.

## Batch 10: S3 Step 0

Sonnet 5.5 implementer, worktree `r3-svcres-s3`, base `243939cd`; decisions 315, 371, 373, 413, 336; R-254, R-255, R-261. Read-only inspection only: nothing in `src/`, `tests/`, `configs/`, `contracts/` or `docs/` is changed; scratch `.tmp/s3/` (two tiny AST/YAML listers) is deleted at handoff. Not found in the repo: the text of pre-mortem class 27 (classes 13-17 are in the Tier 3-4 paragraph above, class 16 is named in the brief). I treat 27 as "an endpoint list that outgrows its evidence binding" (see Q1) and ask the PM to correct me.

### 1. Unknowns and ranked questions (the default applies if the PM does not answer)

| # | Question | Evidence | Default |
|---|---|---|---|
| Q1 | **Evidence-bound URLs.** Editor `local`, `local_services`, `services`, `openai_images_routes` and the generation `client` bind one URL into capability and qualification evidence and into listener planning (`images_edit_qualification.py:582-589,791-851`, `config.py:4030-4165,9217,10141-10214`, `external_openai_services.py:251-260`). A second endpoint there needs per-endpoint requalification (decision 13). May `endpoints[]` hold more than one entry in those sections now? | code inspection | **No.** Shape, `dispatch`, retry class, deadline wait and `Retry-After` apply to every in-scope section, but the loader refuses a second entry in the evidence-bound sections (editor, generation, third-party Images Edit) with a named reason. Multi-entry is allowed for VLM, SAM 3, DINO and embedding (stateless, no URL-bound evidence). The pool and the job pinning are still tested with 2 labelled-double endpoints at pool level. Lifting the refusal = a later batch with the requalification list. |
| Q2 | **Which attempts counter wins.** DINO and generation have `max_attempts` (same-endpoint retries, `le=5` on generation, `generation_http_client.py:189`); the plan adds `dispatch.max_endpoint_attempts`. Two counters would multiply. | `dino_identity_client.py:187`, `config.py` `GenerationDinoClientSettings`, 20 profile lines `max_attempts: 4` | `dispatch.max_endpoint_attempts` is the single total (all endpoints, same endpoint included); `max_attempts` is removed in the same change from DINO and generation (no fallback, 48 profiles migrated, the `le=5` ceiling goes with it, decision 315). `transport_retries` (VLM, embedding SDK retries) is `0` in every committed profile already (grep: 39+24+23 lines `0`, 15 `null`); with 2+ endpoints a non-zero value is refused (the SDK would retry a 429 on the same endpoint before dispatch could move). |
| Q3 | **Endpoints without `service-signals/1`.** `external-qwen/vllm/sglang` examples point at plain OpenAI-compatible servers with no `/ready`. `choose_endpoint` caps an unread endpoint at one in flight, which would throttle them to 1. | `service_dispatch.py:214-216` | New required key `dispatch.readings: service_signals \| none`. `none` = exactly one endpoint, no polling (today's behaviour, the retry class and `Retry-After` still apply). `service_signals` = the endpoint serves `/ready`; 2+ endpoints need it. A `/ready` that answers 401/403/404 or an unparsable body is `unknown`, never "ready". |
| Q4 | **Credentials and TLS per entry.** The design example puts `service_key_file` and `ca_file` on each entry; today they are section keys (`service_api_key_file`, `tls_ca_bundle_file`, `allow_remote_endpoint`), checked pairwise with the URL (`config.py:10182-10214`). | design note section 5, `config.py` | Entries are `{url}` only; key, CA bundle and remote approval stay section-level and apply to every entry (replicas of one service share its principal key). Per-entry credentials = later, on request. Smaller diff and no key/URL cross-binding to rework. |
| Q5 | **Identity agreement (class 16) source.** Each service names itself differently: VLM `/v1/models`, embedding and editor `service-info`, DINO `identity_sha256` in the embeddings reply, generation `ServiceIdentity.config_sha256` (`generation_http_client.py:272`). | code inspection | Per service, a small pure `identity_of(service_info) -> str` in code (artifact-bound fields only: model, family, contract, digest, never `replica_id` or load numbers). The first contact with each endpoint reads service-info (keyed) once; entries whose identity differs from the first entry's are refused before any request (`endpoint_identity_mismatch`), and a later change on a refreshed reading marks the endpoint failed with a cooldown (never used again until it agrees). A `ready_public` endpoint is read through `signals.capacity` of service-info. |

Other unknowns (assumption stated, no question):
- **No background poller.** Readings are refreshed lazily by the caller that needs a decision, at most once per `capacity_poll_seconds` per endpoint, one refresh in flight shared by concurrent callers (class 13). No thread or task is started by the pool, so there is nothing to stop at handoff and no lifecycle to leak. Assumption: the sync clients (SAM 3, editor) tolerate one extra short `/ready` GET inside their deadline.
- **One endpoint.** With a one-entry list and `readings: none` the pool never reads `/ready`. With `readings: service_signals` and one entry it reads it (Retry-After wait and `starting` wait inside the deadline); it never refuses for lack of a fresh reading.
- **Paid and third-party.** Gemini and Claude have no `base_url` list (SDK vendor URLs, no dispatch); they get `retry_class = paid` only through the shared decision function and the existing ledger rules. Third-party Images Edit keeps `transport_retries: 0` forced and a one-entry list.
- **Idempotent marker.** Per Q2 of batch 1 (settled): the class is fixed in code per route; `dispatch.idempotent` (required bool) can only be `true` on a pure-compute section (`next_attempt` already refuses otherwise). Proposed committed values: DINO `true` (deterministic embedding, its retry-after-lost-reply is today's behaviour), embedding `true`, SAM 3 `false`, VLM chat `false`, editor `false`. PM decision pending user review, because `false` makes a lost reply `unknown_outcome` where DINO retried before; I keep DINO's behaviour with `true`.
- **Time source.** Pool takes an injected monotonic clock (as `DinoIdentityClient` does), no wall clock.

### 2. Research evidence (code inspection; nothing run)

| Client (constructor, callers) | Transport and retry today | Class (code-fixed) | Paid / non-idempotent |
|---|---|---|---|
| VLM `QwenClientConfig` (`qwen_client.py:222`, built by `qwen_client_config_from_settings` `:1313`; sync `QwenClient`, async `AsyncQwenClient`; callers: correction composition, `requirement_runtime.py:791`, `ocr_vlm_reader.py`, `sprint4_evaluation.py`) | OpenAI SDK, one client per URL, `max_retries=transport_retries` (0 committed), per-call timeout; repair call is a second request | pure_compute, `idempotent: false` (sampled output) | not paid; the Claude escalation and count routes are separate paid clients |
| SAM 3 `Sam3ExternalClientConfig` (`sam3_client.py:64`, `correction_production.py` 1 caller) | `httpx.Client`, multipart `POST /segment`, no retries, redirects off | pure_compute | no |
| Editor `EditorExternalClientConfig` (`editor_client.py:106`, `flux2_private_http.py`, `editor_client_config_from_settings :466`) | multipart `POST /edit`, "no retries or fallback" | pure_compute (local editor); third-party Images Edit is `paid` | third-party yes |
| DINO `DinoIdentityClient` (`dino_identity_client.py:105`, `generation_pipeline_runtime.py` 2 callers) | own loop `max_attempts`, backoff, retries `{429,502,503,504}` and transport errors including lost replies, deadline min(total, caller) | pure_compute, `idempotent: true` (proposed) | no |
| Embedding `OpenAIEmbeddingConfig` (`openai_embeddings.py:65`, `knowledge_runtime.py` 1 caller; sync + async clients) | SDK `max_retries=transport_retries`; `service-info` probe at `/service-info` (`:459`) | pure_compute | no |
| Generation `HttpGenerationService` (`generation_http_client.py:460`, settings `:167`) | own loop: submit with `Idempotency-Key` (`:594`), polls, downloads; retries 429/502/503/504 and transport errors; `unknown` flag after a lost attempt, later 4xx not trusted (`:722-762`) | job_submission (submit); poll and download are reads pinned to the accepting endpoint | submit is non-idempotent without the key |
| Image generation / reference generation clients (`image_generation_client.py:41`, `reference_generation.py:508,927`) | not yet read in detail | to read at attempt 1 | to read |
| Knowledge, concept retrieval, auto-reference, OCR-VLM, reranker clients | `base_url` section keys; knowledge is not in the brief | out of S3 scope; reported, not changed | n/a |

Config models owning `base_url` (all `FrozenConfigModel`, `ast` list): `VisionSettings :1169`, `SegmentationSettings :1663`, `LocalEditorSettings :2254`, `OpenAIImagesEditorSettings :3359`, `EditorServiceSelectionSettings :3770`, `KnowledgeEmbeddingSettings :4693` (optional URL), `OcrVlmSettings :5317`, `CorrectionReferenceKnowledgeSettings :7040`, `GenerationDinoClientSettings :7473`, `MergedConceptClientSettings :8591`, plus `GenerationHttpClientSettings` (`generation_http_client.py:167`) and `GenerationClientSettings` (`image_generation_client.py:41`). 43 committed YAML files carry `base_url` (dev 26 locations, linux-h200 17). About 100 reads of `.base_url` in `config.py` (TLS pairing, listener claims, key bindings, loopback checks, port conflicts) and about 150 outside it must move to the entry list.

### 3. Per-client inventory

| Client section | Today | New keys | Migration |
|---|---|---|---|
| `vision` | `base_url`, `transport_retries`, `service_api_key_file`, `tls_ca_bundle_file` | `endpoints: [{url}]`, `dispatch: {policy, readings, idempotent, capacity_poll_seconds, capacity_ttl_seconds, cooldown_seconds, max_endpoint_attempts}` | `base_url` -> one entry (all committed profiles); `base_url` kept only as the documented alias and refused when `endpoints` is also set; absent both = refused |
| `segmentation` (SAM 3) | `base_url` | same | same |
| `knowledge.embedding` | `base_url` (optional, `managed_local` has none) | same, present only with `provider: openai_embeddings` | refusal when `managed_local` carries `endpoints` |
| `generation_pipeline...dino` client | `base_url`, `max_attempts`, `retry_backoff_seconds` | same; `max_attempts` removed (Q2); `retry_backoff_seconds` stays (wait between attempts, bounded by the deadline) | as above |
| editor `local`, `local_services.*`, `services.*`, `openai_images_routes.*` | `base_url` | same, one entry only (Q1) | as above; server-side listener planning reads the single entry |
| generation `client` (`generation_pipeline.generators.*.client`) | `base_url`, `max_attempts`, `request_deadline_seconds` | same, one entry (Q1) | as above |

`dispatch` is one shared pydantic model (`extra="forbid"`, strict types, no `le=`, positive finite floats, `max_endpoint_attempts >= 1`). Today's committed values go in every profile; the proposed first values are the illustrative ones of the design note (`least_loaded`, 2, 6, 10, 2) except DINO and generation `max_endpoint_attempts: 4` (= today's `max_attempts`, no behaviour change). `capacity_poll_seconds` is required wherever `dispatch` is, with an override and a refusal test (missing, zero, negative, NaN, bool, string, greater than `capacity_ttl_seconds`). Profile counts: the 43 `base_url` files plus ignored local profiles (listed for the PM at handoff, not edited).

### 4. Design

- New `client_dispatch.py`: `EndpointPool` (thread-safe; injected clock) over the existing pure `choose_endpoint`, `next_attempt`, `parse_retry_after`, `cooldown_end`, `parse_ready_reading`. API split so sync and async clients share one core: `pool.choose(deadline) -> DispatchChoice`, `pool.refresh_due(now) -> names`, `pool.record_reading(name, status, body, now)`, `pool.begin(name)` / `pool.finish(name, outcome, retry_after)`, `pool.pin(job_id, name)` / `pool.pinned(job_id)`. The clients own I/O and sleeping (`time.sleep` or `asyncio.sleep`, always `min(retry_at, deadline)`), so the pool starts nothing.
- Endpoint identity check (Q5) and the `ready_public` read through service-info `signals.capacity` live in a small `endpoint_identity.py` (pure parsers, fixture-tested).
- Clients keep their own error taxonomy; only the attempt loop changes. Outcome mapping per client (single table in the pool docs): connect failure or refused before the request line = `not_sent`; 429 and 503 with a parsed body before the response started = `refused_before_start`; timeout or reset after the request was written = `ambiguous`; 2xx = `completed`; 4xx other than 429 = not a dispatch event (surfaced).

### 5. Fail-closed invariant (allowlist form)

1. A request goes to an endpoint only when `choose` returned that name for this attempt; the pool never exposes a "next URL" by index.
2. A second attempt exists only when `next_attempt` returned `resend_*` for the recorded outcome list; every other value ends the call (`stop_unknown_outcome` -> `unknown_outcome`, `stop_exhausted`, deadline).
3. `paid`: after `ambiguous`, no further attempt on any endpoint; a paid call is never given `idempotent: true`.
4. A job id is polled, downloaded and cancelled only at the endpoint recorded by `pool.pin` at acceptance; no `choose` for a pinned job; a lost submit reply is re-sent only to the same endpoint with the same `Idempotency-Key`.
5. The loop never waits past the caller's deadline: every sleep is `min(retry_at, deadline) - now > 0`, and `deadline_exceeded` ends it.
6. An endpoint with a mismatching identity, an unparsable or unauthorised `/ready`, or a 4xx other than 429 on a probe is never "ready"; unknown readings are used only as the one-in-flight probe.
7. With `readings: none` or one entry, no cross-endpoint decision exists.

### 6. Tracked tests (labelled doubles; no network)

| Class | Tests |
|---|---|
| 2 paid re-send | `test_paid_dispatch_does_not_try_second_endpoint` per paid client (Gemini, Claude escalation and count, third-party Images Edit: existing tests extended), Hypothesis `test_paid_never_resends_after_ambiguous_over_endpoint_counts` (outcome sequences x endpoint counts x idempotent flag; oracle = a hand-written table, not `next_attempt`) |
| 9 / job pinning | `test_job_submission_resend_pinned_to_endpoint` (property over endpoints and outcomes), `test_poll_and_download_use_the_accepting_endpoint_only`, `Idempotency-Key` unchanged on the re-send |
| 13 local in-flight | `test_concurrent_callers_share_one_refresh`, `test_sent_since_reading_subtracts_before_next_choice` |
| 14 all saturated | `test_all_saturated_waits_for_smallest_retry_after_within_deadline`, `test_all_saturated_past_deadline_is_deadline_exceeded` (injected clock; the sleep recorder sees only `min(retry_at, deadline)`) |
| 15 cooldown slow start | `test_endpoint_after_cooldown_is_probed_with_one_in_flight` |
| 16 identity | `test_mismatched_identity_endpoint_is_refused_before_any_request` (VLM, embedding, SAM 3, DINO), `test_identity_ignores_replica_id_and_load` |
| 17 Retry-After | `test_retry_after_clamped_to_remaining_deadline`, malformed / negative / HTTP-date -> `cooldown_seconds` |
| 27 (as read) | `test_second_entry_refused_in_evidence_bound_sections` (Q1) |
| least-loaded, stale | `test_least_loaded_prefers_largest_free_share`, `test_stale_reading_is_used_only_as_a_probe`, `test_ready_public_endpoint_is_read_through_service_info_signals`, `test_knowledge_ready_uses_the_service_key` |
| Hypothesis (dispatch choice) | `test_choice_never_names_a_cooling_non_admitting_or_stale_endpoint_when_a_fresh_admitting_one_exists`, `test_least_loaded_choice_matches_a_brute_force_maximum`, `test_every_wait_is_bounded_by_the_deadline`; `ci` profile derandomised, one `explore` run |
| config | per client: `endpoints` override and refusal (empty, duplicate canonical URL, unknown key, both `base_url` and `endpoints`, neither), `dispatch` override and refusal per key, `capacity_poll_seconds` row, `readings: none` with 2 entries refused, `transport_retries > 0` with 2 entries refused, `idempotent: true` refused on job and paid sections; tracked-profile sweep (all committed profiles carry the keys, no `base_url`), `config_effect_allowlist` rows |
| regression | existing client tests (`test_qwen_client`, `test_sam3_client`, `test_editor_client`, `test_dino_identity_client`, `test_openai_embeddings`, `test_generation_http_client`) pass with a one-entry list unchanged apart from fixture shape |

### 7. Stale hash scopes (U11) and golden re-pins

Expected, to be computed from `test_evidence_hash_scopes.py` at the end: `config_sha256` and YAML bytes of all committed profiles with a client section (about 43), hence the nine `test_auto_reference_off_golden` pins, r1 manifests, generation job `config_sha256`; implementation hashes of the manifests that list `config.py`, `qwen_client.py`, `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`, `gemini_reference_smoke.py`, plus the new modules in every entry-root closure that imports them; `tests/fixtures/r3_depth_inventory.json` for any new JSON read; `config_effect_allowlist.py`. No old evidence is reused; the requalify list is reported at handoff.

### 8. Configuration impact (template)

New required keys per client section: `endpoints[].url`, `dispatch.policy`, `dispatch.readings`, `dispatch.idempotent`, `dispatch.capacity_poll_seconds`, `dispatch.capacity_ttl_seconds`, `dispatch.cooldown_seconds`, `dispatch.max_endpoint_attempts`. Removed: `base_url` (alias refused when both set), `max_attempts` on DINO and generation, the `le=5` ceiling. Literals to classify at handoff: retry class per route `safety-bound`; the six outcome names, `service-signals/1` paths, `Retry-After` header name `protocol-bound`; `Retry-After` text bound 128 `protocol-bound`; committed values `configurable`; test values `test-only`.

### 9. Finish line (checkable)

1. Q1-Q5 answered or defaults accepted; this plan read by the PM.
2. `client_dispatch.py` and `endpoint_identity.py` with the tests of section 6 green (focused files, `-n 2`, through `test_slot`); the six client suites unchanged apart from fixtures.
3. Every committed profile (about 43) carries `endpoints` and `dispatch`; no `base_url` is left in a client section; sweep, loader refusal and golden re-pin green with old and new 8-hex prefixes recorded.
4. Acceptance: labelled-double endpoints show least-loaded choice, stale handling, a paid request never re-sent, a submitted job pinned, all-saturated wait bounded by the deadline; `ready_public` read through service-info; knowledge `/ready` with the service key.
5. `ruff check`, `ruff format --check`, `flake8`, `mypy` (win32 and linux) clean on changed files; Hypothesis `explore` once; 3-10 mutants killed; AST scan: no `le=` or numeric ceiling on `dispatch` / `endpoints`; U11 list from the test.
6. Docs once: `contracts/README.md` (client-side rules), `configs/README.md`, `docs/note/R3-service-scaling-design.md` section 5 status, `implementation-notes.md`.
7. `not_run` stated: Linux rows, any real network, paid or GPU call, live multi-replica run.

**Handoff (Step 0):** Current status: plan written, nothing edited. Next (after approval): `dispatch` and `endpoints` models plus loader rules, then `client_dispatch.py`, then the clients one at a time (SAM 3, editor, DINO, embedding, VLM, generation), then the 43 profiles, goldens, docs. Do not repeat: the inventory above. Waiting for the PM on Q1-Q5.

### S3 PM GO and progress log (PM decisions pending user review)

PM approved Q1-Q5 as proposed (class 27 = "endpoint list outgrowing its evidence binding"; lazy readings, no poller). Build in one attempt.

Decisions taken while building (conservative, reversible; to be repeated in the report):
- **D1 scope narrowing (flag to PM).** The editor family (`LocalEditorSettings`, `OpenAIImagesEditorSettings`, `EditorServiceSelectionSettings`) and the Images Generations `GenerationClientSettings` bind their `base_url` into hashed evidence (`edit_evidence_projection`, `deployment()`, listener planning). Reshaping them would change recorded evidence and need 112+ profile edits. They keep `base_url`, take no `dispatch`, and a profile that writes `endpoints` or `dispatch` there is refused by name (`refuse_endpoint_list`); their clients keep one attempt to one endpoint. Multi-endpoint editor/generation needs the named evidence re-binding task. In-scope sections that get `endpoints`+`dispatch`: `vision`, `segmentation`, `knowledge.embedding`, `GenerationDinoClientSettings`, `GenerationHttpClientSettings` (the job client: exactly one endpoint).
- **D2** single-endpoint pools never poll (polling only with 2+ endpoints and `readings: service_signals`).
- **D3** identity baseline = the first identified endpoint in list order (sticky); a later endpoint that differs is excluded for the pool's life.
- **D4** `base_url` is an input alias mapped to `endpoints` by a `before` validator and a read-only property for single-endpoint code; the property raises on 2+ endpoints so a missed reader fails loud.
- **D5** profile edits are done with the Edit tool (no shell writes outside `.tmp`).

Done so far: `client_dispatch.py` (EndpointPool, DispatchRun), `endpoint_settings.py` (EndpointEntry, DispatchSettings, alias, refusals, `build_pool`), `config.py` sections Vision/Segmentation/KnowledgeEmbedding/DINO + readers (ports, key bindings, loopback), `generation_http_client.py` settings. Next: generation `_exchange` loop, DINO loop, SAM 3, embedding, VLM clients; `endpoint_identity.py`; profile migration (vision 23, segmentation 27, knowledge.embedding 13, client config 1); tests; goldens; docs; checks; mutants; report.

Progress update 4 (checkpoint): docs written once (contracts/README client-side bullet, configs/README row, design-note s5 status, implementation-notes S3 section); golden nine pins re-pinned (old/new prefixes in the test); `test_endpoint_identity.py` (10) green; fixed fixtures/tests (config_factories `managed_segmentation_settings` dispatch, test_config_effect_gates `_client_gate`, test_warm_pool_config, test_config_r1_edges). Narrow config suites green (228 + 571). NEXT: background regression over `.tmp/s3/files3.txt` (union of dependent test files) with `--tb=line`, triage failures; hash-scope/depth-inventory/config_effect_allowlist tests; ruff/format/flake8/mypy; Hypothesis explore; mutants; report; cleanup `.tmp/s3` (digests.py, sweep.py, probe_sections.py, imports.py are scratch).

Progress update 3 (context checkpoint): ALL client code wired (generation job client, DINO, SAM 3, VLM via `sdk_dispatch.py` Sync/AsyncSdkDispatcher + `_DispatchingTransport`, embedding likewise, knowledge_runtime, `.base_url` readers in vlm_selection/requirement_runtime/wp8_evaluation/wp8_live). All committed profiles migrated by Edit (vision 23, segmentation 27, knowledge.embedding managed `endpoints: []`/`dispatch: null`, external 2, job-client example). `client_dispatch.finish`: default cooldown applies only when the pool polls (2+ endpoints with readings) or a server Retry-After exists (single-endpoint callers keep their own backoff). Behaviour change to report: DINO single-endpoint 502/504 is ambiguous and no longer retried (idempotent pure_compute re-sends only to ANOTHER endpoint, `next_attempt`). New tests green: tests/unit/test_client_dispatch.py (34, incl. Hypothesis), test_endpoint_settings.py (131), test_sdk_dispatch.py (30); fixtures updated: tests/config_factories.py (`endpoint_dispatch_payload`, DINO shorthand), test_generation_http_client.py, test_dino_identity_client.py. Existing client suites (qwen, sam3, dino, embeddings, generation_http, editor_client) pass. IN PROGRESS: wide regression run `.tmp/s3/run2.txt` (273 files, -v, background). TODO: fix failures from run2, goldens re-pin (`test_auto_reference_off_golden`), hash scopes/depth inventory/config_effect_allowlist, endpoint_identity unit tests, docs once (contracts/README, configs/README, docs/note/R3-service-scaling-design.md s5, implementation-notes.md), ruff/format/flake8/mypy win32+linux, Hypothesis explore once, 5-10 mutants on scratch copy, report `## Batch 10: S3 report`, cleanup `.tmp/s3`.

Progress update 2: done also `generation_http_client.py` `_exchange` loop (job_submission, 1 endpoint), `dino_identity_client.py` loop, `sam3_client.py` (get/probe/dispatch), `endpoint_identity.py`, `correction_production._sam_client`. In progress: VLM (`qwen_client.py` `_DispatchingTransport` / `_AsyncDispatchingTransport` added; config field and constructor wiring pending), then embedding. Nothing has been run yet (imports, tests, lint unverified). Still to do: profile migration, tests, goldens, docs, checks, mutants, report.

## Batch 10: S3 report

Sonnet 5.5 implementer, worktree `r3-svcres-s3` (base `243939cd`), uncommitted, one attempt; decisions 315, 371, 373, 413, 336; R-254, R-255, R-261. PM answers Q1-Q5 and lazy readings applied as approved (PM decisions pending user review). No Git writes, no network, GPU or paid call, `.secrets/` untouched.

### Result

Five client sections now take `endpoints: [{url}]` plus a required `dispatch` block and choose an endpoint per call through one shared pool; every retry follows `next_attempt`.

| Section | Shape | Retry class | Several endpoints |
|---|---|---|---|
| `vision` (VLM chat, sync and async SDK) | `endpoints`, `dispatch` | pure_compute | yes |
| `segmentation` (SAM 3) | same | pure_compute | yes |
| `knowledge.embedding` (`openai_embeddings`; `managed_local` carries `endpoints: []`, `dispatch: null`) | same | pure_compute | yes |
| generation DINO client | same, `max_attempts` removed | pure_compute, `idempotent: true` committed | yes |
| generation job client (`GenerationHttpClientSettings`) | same | job_submission | **exactly one** (a job is pinned to the service that accepted it) |
| editor `local`, `local_services`, `services`, `openai_images_routes`, Images Generations `client` | unchanged `base_url` | n/a | refused by name (`endpoints` or `dispatch` written there) |

New modules: `client_dispatch.py` (pool and run state machine; `send|probe|wait|stop`, no thread, no poller), `endpoint_settings.py`, `endpoint_identity.py`, `sdk_dispatch.py`. PM answers as built:
- **Q1** evidence-bound sections refuse the list by name. **Named limitation:** multi-endpoint editor or generation needs an evidence re-binding task first (their URL is inside hashed capability and listener evidence).
- **Q2** `dispatch.max_endpoint_attempts` is the single total; `max_attempts` and its `le=5` are gone and refused by name. Non-zero `transport_retries` with 2+ endpoints is refused at load. A paid or non-idempotent request is never re-sent to another endpoint (`stop_unknown_outcome`).
- **Q3** required `dispatch.readings: service_signals | none`; `none` means one endpoint and no polling.
- **Q4** entries are `{url}`; key, CA bundle and remote approval stay section-level.
- **Q5** per-service pure identity (`dino|embedding|sam3|vlm_identity_of`: sha256 of artifact fields, never `replica_id` or load); a mismatching endpoint is excluded before any request. The first identified endpoint is the sticky baseline.
- **Lazy readings:** refreshed by the caller that needs a choice, at most once per `dispatch.capacity_poll_seconds`; staleness is a profile value.
- **Class 27** is not in the repo; I used "an endpoint list outgrowing its evidence binding" (Q1 refusals and their tests). Please correct if it meant something else.
- **Dict-level helper** `set_section_url` (endpoint_settings) so profile-deriving tools (`b3_cluster_smoke`, `vast_remote`/`vast_host` text templates) write the shape a section already uses.

Behaviour changes to know about: DINO re-sends once after a 502/504 or a lost reply (restored in the merge round: to another endpoint, or to the lone endpoint), and a second consecutive ambiguous answer ends the call (see "Merge with the batch"). A server `Retry-After` is honoured on a lone endpoint; the profile default cooldown applies only when the pool polls. Dispatch attempts and SDK retries multiply on one endpoint if `transport_retries > 0` (allowed with one endpoint, committed value is 0).

### Checks (Windows 11, project `.venv`, via `test_slot`, `-n 2`, worktree `src` first on `PYTHONPATH` for subprocess tests; each on the final bytes unless stated)

| Check | Result |
|---|---|
| New suites: `test_client_dispatch` (36, incl. Hypothesis property `ci` and `explore` x2), `test_endpoint_settings` (132), `test_sdk_dispatch` (30), `test_endpoint_identity` (10) | green |
| Final batch (all changed test files plus evidence hash scopes, config key effect, JSON depth, B3 cluster/best-effort/TLS/setup, Vast, golden, qwen/sam3/embedding/editor clients) | `2950 passed, 11 skipped, 2 errors`; the 2 errors (`test_b3_correction_setup` fixture `KeyError: 'base_url'`) were fixed and that file re-run: `493 passed` with four neighbouring files |
| Wide regression before triage (390 dependent files, no `PYTHONPATH`) | `480 failed, 26688 passed, 111 skipped, 4 errors`; every failure triaged below, fixed, and its file re-run green |
| `ruff check`, `ruff format --check`, `flake8` on the 50 changed `.py` | `All checks passed!` / `50 files already formatted` / no output |
| `mypy --platform win32` and `--platform linux` (project config, all `src`) | `Success: no issues found in 375 source files` (both) |
| `eol_check.py` | `clean` |
| AST scan, `dispatch` and `endpoints` | only lower bounds (`gt=0.0`, `ge=1`); no `le=`, no numeric ceiling, no single-value `Literal` on a deployment choice |

Triage of the 480 (root cause, not instance): (a) tests and tools that set `base_url` on a dumped vision/segmentation/embedding payload (alias refused beside `endpoints`): `_profile` helpers, loopback, B3, Vast, WP8, VLM-selection, support-preview, WP12 tests, `b3_cluster_smoke.client()`, `vast_remote` (`- url` template line), `vast_host` port pattern; (b) tests reaching into the SDK client of the old transport (`_transport._client`) now via `_inner`; (c) `model_copy(update={"base_url": ...})` on typed settings, which the read-only property silently ignored (`DID NOT RAISE`) now `endpoints=[EndpointEntry(...)]`; (d) removed `max_attempts` ceiling cases and one no-op `replace`; (e) tracked inventories: `config_effect_allowlist` (two stale rows removed, `endpoints` and `dispatch` rows added, `service_dispatch` no longer unreachable), `r3_depth_inventory.json` (one `loads_bounded` row for `probe_body`), four implementation-file manifests (five modules each); (f) three subprocess tests that only pass with the worktree `src` on the path (environment, not a defect).

Hypothesis `explore` found one failure on its first run: the property's own model kept a reading the pool had just dropped after a non-`completed` outcome. The pool was right; the test model now drops it too. Two further `explore` runs and one `ci` run pass.

### Mutants (decision 110; scratch copy `.tmp/s3/mut`, focused tests, 1 worker)

| # | Mutant | Result |
|---|---|---|
| M1 | cooldown on `polling and advice` instead of `or` | killed |
| M2 | identity compare inverted | killed |
| M3 | idempotent re-send keeps the ambiguous endpoint | killed |
| M4 | refusal also drops the verified identity | survived, then killed by `test_a_refusal_keeps_the_verified_identity_but_a_failed_connect_drops_it` |
| M5 | re-send goes to any endpoint (`resend_same` ignored) | killed |
| M6 | 503 not a refusal | killed |
| M7 | 504 not ambiguous | killed |
| M8 | failed connect classified ambiguous | killed |
| M9 | identity ignores the service name | killed |
| M10 | deadline stop reason swapped | survived, then killed by `test_the_stop_reason_after_the_deadline_depends_on_whether_a_request_may_have_run` |
| M11 | `in_flight` may go negative | equivalent: `finish` raises unless exactly one attempt is open, so the clamp is unreachable; not killable |

### Configuration audit

| Item | Keys | Validated config | Profile value (all committed profiles) | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| vision, segmentation, knowledge.embedding, DINO client, job client | `endpoints[].url` | `EndpointEntry`, canonical-URL uniqueness, scheme and loopback rules unchanged | `- url:` | `test_endpoint_settings` (per section, several URLs where allowed) | empty, duplicate, unknown key, `base_url` beside `endpoints`, neither, 2 entries in the job client | configurable |
| same | `dispatch.policy` | `least_loaded \| ordered` | `least_loaded` | per section | unknown value | configurable |
| same | `dispatch.readings` | `service_signals \| none` | `none` (one endpoint) | `service_signals` with 2 endpoints | `none` with 2 endpoints | configurable |
| same | `dispatch.idempotent` | bool, pure_compute only | DINO `true`, others `false` | `true` on a pure_compute section | `true` on job/paid class | configurable (class itself `safety-bound`) |
| same | `dispatch.capacity_poll_seconds`, `capacity_ttl_seconds`, `cooldown_seconds` | positive finite floats, poll not above ttl | 5.0, 15.0, 10.0 | per key | zero, negative, NaN, bool, string, poll above ttl | configurable |
| same | `dispatch.max_endpoint_attempts` | int, `ge=1`, no ceiling | 1 (DINO and job client keep today's totals) | non-default per section; 9 accepted | zero, bool, float; removed `max_attempts` refused by name | configurable |
| vision, embedding | `transport_retries` | unchanged | 0 | unchanged | non-zero with 2+ endpoints | configurable |
| editor routes, Images Generations client | `endpoints`, `dispatch` | `refuse_endpoint_list` | absent | n/a | named refusal per section | n/a |
| tracked profiles | all of the above | loader | 36 YAML files migrated by Edit; sweep test over committed profiles | sweep | missing key refused (`require_explicit_profile`) | configurable |

Retained literals in the changed path: retry class per route `safety-bound`; outcome names, `/ready`, `/v1/service-info`, `Retry-After` header, status sets {429, 503} (refused) and {502, 504} (ambiguous) `protocol-bound`; `PROBE_BODY_MAX_BYTES` 65536 and the `Retry-After` text bound `safety-bound`; `MAX_ENDPOINT_URL_CHARS` 2048 `protocol-bound`; service names in `endpoint_identity` (`dino-v1`, `managed-embedding`, `sam3-segmentation`, `qwen-vlm-gateway`) `protocol-bound`; test deadlines and fake clocks `test-only`. No `defect`.

### Stale hash scopes (U11) and golden re-pins

- `config_sha256` and YAML bytes of the 36 migrated profiles (so every generation job `config_sha256` and r1 manifest bound to them); `test_auto_reference_off_golden` nine pins re-pinned (old and new 8-hex prefixes are in the test comment).
- Implementation hashes of the five top scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`, hence `GLOBAL_EDIT`): they hash `config.py`, `qwen_client.py`, `sam3_client.py`, `openai_embeddings.py`, `knowledge_runtime.py` and now the five new modules (`client_dispatch`, `endpoint_identity`, `endpoint_settings`, `sdk_dispatch`, `service_dispatch`). **Requalify list:** every recorded qualification or served-evidence report bound to those scopes (Images Edit capacity-one and micro-batch, Qwen HTTP, FLUX HTTP, Gemini reference smoke). No old evidence is reused.
- `tests/fixtures/r3_depth_inventory.json` (one row), `tests/support/config_effect_allowlist.py` (rows above).
- **Ignored local profiles needing migration (listed, not edited; for the PM patch):** `configs/claude-vlm.local.yaml` (segmentation `base_url` at line 25), `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml` and `...-wt2.local.yaml` (managed `knowledge.embedding`: `base_url:` becomes `endpoints: []` and `dispatch: null`). `r3-ocr-o4-vlm.local.yaml` carries an OCR-VLM `base_url` that is out of scope.

### not_run

Full suite (Ubuntu CI is canonical); Linux rows (mypy linux ran, tests did not); any live multi-replica run, real socket against two servers, GPU, H200, paid or Haiku call; `explore` beyond three runs; mutants beyond the 11 above; the ignored local profiles (not edited).

### Named limitations

1. Editor and Images Generations stay on one endpoint with no dispatch until an evidence re-binding task exists (Q1).
2. The job client accepts exactly one endpoint; poll, download and cancel go to the accepting service by construction.
3. A single-endpoint pool never polls; the sticky baseline means the first identified endpoint decides identity for the pool's life.
4. Embedding capability evidence stays bound to the first endpoint.
5. DINO takes one re-send after 502/504 or a lost reply, not repeated ones (`next_attempt` caps ambiguous re-sends at one).
6. SDK retries compound with dispatch attempts when one endpoint has `transport_retries > 0`.
7. Class 27 was read as in Result; nothing else is claimed for it.

### Handoff

- **Current status:** S3 built and verified on Windows, uncommitted in the worktree; `.tmp/s3` and `.tmp/pytest` removed, no process left running, no Git writes.
- **What was already done:** everything above; docs once (`contracts/README.md`, `configs/README.md`, `docs/note/R3-service-scaling-design.md` section 5, `implementation-notes.md`).
- **What the next agent must do:** review the delta (`client_dispatch.py` state machine, `sdk_dispatch.py` classification, the config validators, the migrated profiles); the PM migrates the three ignored local profiles, dispatches Ubuntu CI, decides on the requalify list and on the evidence re-binding task for editor/generation.
- **What must not be repeated:** the 390-file regression, the 11 mutants and the `explore` runs, unless the bytes of the dispatch, identity or settings modules change.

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

## Batch 12: S6 Step 0 (brief 2026-10-17, Sonnet 5.5; head `aa01ac56`; decisions 315, 364, 371, 373, 383, 386, 412; R-254, R-255, R-261; no source edit yet)

Recall run (`recall.py build`; search "cold start scale to zero min_replicas"): only the design note rows (section 7, 10 S6, 11 Q3); no settled answer to the questions below. Read: design note sections 1, 2, 6, 7, 9-11; N028; S2 review N1/N2; S1/S2 code in this tree (`service_signals.py`, `service_signal_front.py`, `service_drain.py`, `config.py` `ScalingSettings`, loader gate); S3 (`client_dispatch.py`, `service_dispatch.py`) and S5 (`vlm_backend.py`) in their worktrees through Read/Grep. Process notes: one early command moved the shell cwd to `.tmp/worktrees` (read-only, no write; back in the worktree); a `git -C ../r3-svcres-s3` was denied by the guard, not retried (S3/S5 read with Read/Grep instead). S3 is mid-merge (`configs/README.md` shows `UU`), so S3 line numbers below can move.

### 1. Findings that shape the plan (`[CI]` = code inspection, `[E]` = existing evidence)

- **The wire field already exists and is hard-wired to "never measured".** `SignalFront.capacity()` sets `cold_start_seconds_last=None, cold_starts_total=0` (`service_signal_front.py:279-280`); `CapacitySnapshot` enforces "set exactly after a cold start" (`service_signals.py:98-102`); `/metrics` already prints `service_cold_start_seconds` when set (`:361`). S6 supplies the recorder; the capacity block does not change shape. Hardware and phase labels have no field yet [CI].
- **What each service can report today** [CI/E]:

| Service | Existing timing | Gap |
|---|---|---|
| SAM 3 | worker spawn-to-ready `last_startup_seconds`, ready-to-result `last_inference_seconds` (`sam3_process.py:528`; N028; `runs/count-verifier/count-verifier-r3/sam3-smoke-20261014/sam3-live-smoke.json`: worker startup 8.1-10.9 s, warm file cache, 8 GB RTX 5070) | not published in signals; no first-request total |
| Editors (SDXL, FLUX.2, Qwen-Image) | same, `editor_process.py:896`; `runs/r2-final/20261004-191554` Qwen-Image startup 10.5-12.6 s | same |
| VLM gateway + llama-server | `vlm_load_seconds` and lease wait via the `STARTUP_TIMING` sink, per request (`qwen_service.py:667-693`) | no first-request total; an attached S5 backend (vLLM/SGLang) is not our process, so its start is not ours to time |
| Embedding, DINO | none (no monotonic reads in `embedding_*`, `dino_*`) | load time not recorded |
| OCR (`ocr-v1`) | worker start bounded by `worker_start_timeout_seconds` (S2 note), no figure kept | not recorded |
| Knowledge, correction | no weights of their own (knowledge may host pool members lazily) | `loaded` is always true, so they never have a cold start to report |

- **N028 is the only whole-service cold figure** (first request 12.5 s; one 100 s outlier from a cold OS file cache plus on-access scanning; the harness cannot flush the cache, it needs admin rights) [E]. A cold-cache sample therefore must be labelled, not averaged away.
- **No profile classification exists.** `ScalingSettings` has `max_replicas` and `drain_deadline_seconds` (`config.py:8727-8743`); the loader requires both explicitly (`config.py:11919-11928`). `runtime_settings_identity_payload` is the whole `model_dump` (`config.py:11107`), so any new key changes the profile hash of all 48 profiles (as in S2) [CI].
- **Demand hook (S3):** `DispatchRun.step()` returns `wait` through `_wait_until` when no endpoint is usable or all are cooling down (`client_dispatch.py:243-330`); that is the one place "a caller is waiting for service X" is true [CI, S3 worktree].
- **Detector:** `max_replicas` passes the config-effect detector as a validation-gate row (`tests/support/config_effect_allowlist.py:1507-1515`). The new keys need a runtime reader or the same kind of row; publishing them in `/v1/service-info` is a reader only if the detector counts it (checked in step 1) [CI].
- **S2 gaps are as stated:** N1 `_stops_work` (`correction_jobs_api.py:1678-1690`, `fullmatch`) and N2 `DrainController._run` (`service_drain.py:276`) [CI/review].

### 2. Research evidence

| Question | Source | Version / date | Finding used | Label |
|---|---|---|---|---|
| Which clock can time a phase across threads of one process? | Python `time.monotonic` doc; existing use `ready_at[0] - spawned_at` (`sam3_process.py:528`) | project 3.12 | Durations only; values are meaningless across processes | D/CI |
| Existing cold figures | N028; `runs/` files above | 2026-09-24; 2026-10-04; 2026-10-14 | 8-13 s worker start on a warm cache; 100 s outlier cold | E |
| Can the harness flush the OS file cache? | N028 finding 2 | 2026-09-24 | No (admin tools); cache state is recorded as `unknown` | E |
| Scale-to-zero versus R-261 | design note section 7, Q3 | 2026-10-15 | Latency-gated keeps `min_replicas >= 1`; zero only for batch/evaluation until S6 measures | P (design) |
| What the drain gives the harness as a stop and release proof | S2 report; `service_drain.py` | 2026-10-17 | `POST /v1/drain` ends the process; exit 0 = proven drain, exit 4 = failed close | CI |
| Installed library behaviour | none new | n/a | No new external API is used (stdlib `subprocess`, `time`, `httpx` already pinned and used by the smoke drivers) | n/a |

### 3. Unknowns and questions (ranked; the default applies and is logged "PM decision pending user review" if unanswered)

1. **How is a profile classified, and which committed profiles are `batch`?** Default: a required key `scaling.workload_class` with the closed values `latency_gated` and `batch` (`batch` covers evaluation); no inference from a file or service name. All 48 committed profiles get `latency_gated` and `min_replicas: 1`; none is `batch`. `batch` with `min_replicas: 0` is proven by in-memory fixtures and one test profile, not by a committed example, because no committed profile is decided to be batch. Say so if some `configs/evaluation/*` profile should be `batch`.
2. **What does the service itself publish, and what only the harness?** Default: the service publishes what it can time on its own monotonic clock: `cold_start_seconds_last` (admission of the first request of a cold period to its first 2xx), plus in the keyed `/v1/service-info` `signals.cold_start` block `weights_load_seconds` (null when not timed), `profile_sha256`, `replica_id`, `basis: first_admitted_request`. Process start (spawn to `/health` 200), total (spawn to first 2xx), hardware (GPU name, VRAM, driver, OS) and file-cache state (`unknown`) come from the harness report, which binds them to the service-published `profile_sha256` and `replica_id`. The service cannot see its own process creation, so it never claims it.
3. **How many cycles per measurement, and what about a cold file cache?** Default: 3 cycles per service per profile (start, one labelled first request, drain, release proof), each reported separately (no mean over the cycles); cycle 1 is also labelled `operator_asserted_after_reboot` only when the operator passes the flag. The harness never claims a cold cache itself.
4. **Idle period value for the 48 profiles.** `idle_period_seconds` only acts when `min_replicas < max_replicas` (a scaler may stop a replica after that idle time); with `min_replicas == max_replicas == 1` it has no effect. Default: required `StrictInt`, `ge=0`, no ceiling; `0` refused when `min_replicas == 0` (a zero idle period would stop the replica between two requests); committed value 300 in all 48 profiles with a comment "no effect while min_replicas == max_replicas". The 300 is a PM-pending value, not a measurement.
5. **Which services does the 8 GB round cover, and in what order?** Default: DINO, SAM 3, embedding, VLM (Qwen3.5-2B GGUF, llama.cpp), SDXL editor, FLUX.2 editor, then OCR; one heavy model at a time with the harness refusing a second start while any earlier child or GPU memory above baseline remains; no Qwen-Image (decision 280); knowledge, correction and an attached vLLM/SGLang backend are recorded `not_applicable` (no own cold start) rather than measured.

### 4. Fail-closed invariant (allowlist form)

A cold-start value leaves a service only when **all** hold: a cold period was opened by a request admitted on a work route while `loaded` and `loading` were both false; that same request ends with a 2xx; both stamps come from the service's own `time.monotonic()`; the value is bound to that process's `replica_id` and `profile_sha256`. Anything else publishes `null` and leaves the count unchanged: a failed, cancelled, timed-out, refused or draining opener; a joiner (a second request in the same period never records); a signal or drain route; an attached backend; a service with no load of its own. Never `0`, a default, an estimate or a value from another replica, profile or process. A report counts as evidence only when the harness saw the whole cycle (spawn, `/health` 200, `/ready` 200, labelled request 2xx, drain with exit 0 and the release proof, and no child or device allocation left) and the service-published `profile_sha256` equals the one the harness computed from the same file. The scaling gate: `scaling.workload_class`, `min_replicas`, `idle_period_seconds` are required in every profile; `latency_gated` with `min_replicas < 1` is refused at load naming the three keys; `min_replicas <= max_replicas`; `min_replicas: 0` needs `idle_period_seconds >= 1`; nothing unlocks scale-to-zero automatically from a measurement.

### 5. Bug-class catalogue and tracked tests (decision 130; attempt-1 tests)

| Class | Failure | Tracked test |
|---|---|---|
| Concurrency | two first requests race; the joiner records its shorter time; opener and joiner both write | recorder: only the opener's success records; joiner never; concurrent threads produce one record; count equals completed colds |
| Concurrency | a cold period left open by a cancelled opener hides the next real cold start | abort closes the period; the next cold request opens a new one |
| Lifecycle | state after unload: a second cold period after the model unloaded must record again; a stale first value must not survive a profile or replica change | unload then request records a new value and bumps the count; a new process reads `null` |
| Lifecycle | draining or closing service records a "cold start" from a request it then cancels | drain-time and closing requests never open a period |
| Identity | a service-info block with another `profile_sha256` or `replica_id` accepted by the harness | harness refuses a mismatch, a missing field and a changed `replica_id` between two reads |
| Identity | attached backend or always-resident service reports a figure | `null` with reason `not_owned` / `no_load`; never `0` |
| Failures | first request fails (4xx, 5xx, timeout), then a later one succeeds while loaded | no record; later request is not cold |
| Failures | NaN, negative, boolean, string or infinite seconds | model and recorder refuse; published value passes `CapacitySnapshot` |
| Failures | harness child dies before `/health`, `/health` never 200, `/ready` 503 forever, request 5xx, drain exit non-zero, port busy | each ends the cycle `failed` with a fixed reason, kills only the child it started (recorded PID), proves nothing was left, and is never reported as a measurement |
| Failures | scaling gate: missing key, `null`, `-1`, `True`, `"1"`, float, `latency_gated` with 0, `min > max`, `batch` with 0 and idle 0 | loader refusals naming the keys; non-default overrides accepted (`batch` + 0 + 60, `latency_gated` + 2 with `max_replicas` 2 on a replicable service) |
| Demand | gauge drift: a run that stops, raises or is garbage-collected while waiting leaves the count up | counter decrements on every exit path (finish, stop, exception, `close`); never negative; property below |
| Demand | unbounded labels | a closed set of service kinds; an unknown kind is refused, not added |
| Platform | harness stop path differs on Windows (`CTRL_BREAK`) and Linux (`SIGTERM`) | the harness stops through keyed `POST /v1/drain` first (platform-neutral), then the owned-process teardown; Windows and Linux paths each tested with a labelled double; the live path is `not_run` here |
| Platform | a path outside the root | report and scratch paths validated inside the root (existing helper), refusal test |
| Secrets | a key or full request body in a report | report carries hashes and counts only; a test scans the report for the dummy key |

**Hypothesis properties** (new parsers and validators): (a) the recorder against a random interleaving of `admit(cold|warm)`, `ok`, `fail`, `cancel`, `unload`: the count equals the number of cold openers that succeeded, the value is `None` iff the count is 0, and no value ever comes from a joiner or a failed opener; (b) the demand gauge against a random sequence of run steps (`wait`, `send`, `finish`, `stop`, `raise`): the gauge equals the number of runs open in a waiting state and is never negative; (c) the scaling validator over `(class, min, max, idle)` draws, including bools and floats: accepted exactly when the stated rules hold; (d) the harness report parser accepts a report only if every bound field matches and refuses any single-field mutation.

### 6. Plan and checkable finish line

| Step | Work | Checkable result |
|---|---|---|
| 1 | Environment, import-origin assertion; PM has merged S3 and S5 (re-read `client_dispatch.py` `_wait_until`, `vlm_backend.AttachedBackendPool`); settle the detector question for the new keys; find the real FLUX.2 `--service-id` | notes in this file; `image_correction` imports from this worktree |
| 2 | `scaling` keys: `workload_class`, `min_replicas`, `idle_period_seconds` in `ScalingSettings` (+ cross-field validator, loader gate); migrate all 48 profiles with a comment per file; docs of the keys | loader refusals and overrides per section 5; no `le=` clamp added |
| 3 | `ColdStartRecorder` (new `service_cold_start.py`), fed by the shared boundary for the eight services; `SignalCounters` gets the optional weights-load figure; `SignalFront.capacity()` and `info_block()` read the recorder; SAM 3, editors, VLM (owned llama.cpp), OCR hand over their existing worker-ready timing; embedding and DINO get a timing around their loader | recorder tests and property (a); per-service wiring tests: first request records, second does not, unload then request records again |
| 4 | `DemandGauge` (closed service kinds) fed by the S3 dispatcher; published on the keyed `/metrics` and `service-info` of the process that owns the client (correction), as `service_demand_waiting{service}` | gauge tests and property (b) |
| 5 | Measurement harness `service_cold_start.py` CLI part (module name settled in step 1) `python -B -m image_correction.service_cold_start`: starts the real `*-serve` command from the profile in an owned process, polls `/health` then `/ready`, sends one labelled first request through the service's own client route with a project-local dummy-free fixture, reads `service-info`, drains through `POST /v1/drain`, checks exit 0 and the release proof, writes a create-exclusive report; refuses a second start while a child or allocation remains | CPU tests with labelled doubles (process, clock, HTTP) cover scheduling, recording, every refusal row of section 5 and property (d); live run `not_run` |
| 6 | N1 and N2 tests: `_stops_work` over the 22 method/path variants of `probe_stops.py` plus malformed scopes (kills `.match`); `_run` test asserting `drain.state == "closing"` right after the deadline cancel and before the close hook (kills `== "serving"`) | the two S2 mutants B and C killed on a scratch copy |
| 7 | Docs once: `contracts/README.md` (`signals.cold_start`, `service_demand_waiting`, scaling keys), `configs/README.md`, `docs/gpu-execution.md` (harness), design note rows (sections 2, 6, 10, 11 Q3), `tests/CPU_GPU_TEST_PLAN.md`, `implementation-notes.md`; evidence manifests; goldens | docs and pins consistent |
| 8 | Checks once (test_slot, `-n 2`, `ANTHROPIC_*` cleared): changed tests plus `test_service_drain`, `test_service_signal_front`, the eight `test_*_signals`, `test_config*`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_config_key_effect*`, `test_r1_cli_manifests`; ruff, format, flake8, mypy win32 and linux; 3-10 mutants on a scratch copy (opener-only rule dropped, failed opener records, joiner records, unload not reopening, mismatch accepted by the harness, `latency_gated` gate inverted, gauge not decremented on exception) | quoted outputs; unrun items `not_run` with reason |
| 9 | `## Batch 12: S6 report` with the Configuration audit rows, `not_run`, local-profile key list; `.tmp/s6/` deleted | report present; no process left |

**Finish line:** all 48 committed profiles load with the three keys and the gate refuses every row in section 5; the eight services publish `null` before any cold start and a bound value after exactly one successful cold opener; the demand gauge is exact and bounded; the harness refuses every incomplete or mismatched cycle in CPU tests; S2 mutants B and C are killed; detector, hash-scope and golden tests are green; lint and types are clean; GPU rows are `not_run` with the reason "agent environment is CPU-only; the 8 GB run is the PM's in the decision-412 window".

### 7. Migration, stale scopes, goldens

- **Profile migration:** all 48 committed profiles (the 49th file, `overlays/concept-retrieval.example.yaml`, is an overlay; checked by the S2 probe): `scaling.workload_class: latency_gated`, `min_replicas: 1`, `idle_period_seconds: 300` (Q1, Q4 defaults); `external-*` profiles too (they carry `scaling` already). The S3 merge touches the same files; I migrate on top of the merged bytes. Ignored local profiles (the same 8 as S1/S2: `configs/claude-vlm.local.yaml`; `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml`, `r3-concept-eval-gemma2-gpu-wt2.local.yaml`, `r3-ocr-o4-paddle-ocr.local.yaml`, `r3-ocr-o4-paddle-spotting.local.yaml`, `r3-ocr-o4-surya.local.yaml`, `r3-ocr-o4-vlm.local.yaml`) need the three keys; listed in the report for the PM patch, not edited.
- **Stale hash scopes (expected):** the profile `config_sha256` of every committed profile (reviewed authorizations, placement proposals, in-flight jobs `config_changed`, r1 manifests, embedding live-smoke evidence); the four manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) gain `service_cold_start.py` if the served closure imports it, and their listed `config.py`, `service_signal_front.py`, `service_signals.py`, `sam3_service.py`, `editor_service.py`, `vlm_gateway.py`, `embedding_server.py`, `dino_server.py` (if listed), `knowledge_*`, `correction_jobs_api.py` change again. The harness module is not in a served closure unless the front imports it; kept separate on purpose. No old evidence is reused.
- **Golden re-pins:** the nine S2 pins change by the three keys alone: dev, linux-h200, correction.example, klein-9b, klein, r1-c06, r1-gemini, r1-private, r1-white-mug; computed with the test's own `runtime_config_sha256(load_runtime_settings(...))`, old and new 8-hex quoted in the report.

### 8. Exact 8 GB commands (for the PM, decision-412 window; none run here)

Preconditions: user's laptop (RTX 5070 Laptop 8 GB), project `.venv`, models already under `models/`, `allow_download` false in every profile, no other GPU job, `nvidia-smi` idle baseline recorded by the harness, antivirus unchanged. One command at a time, wait for exit, check `runs/r3-svcres-s6/` report and that no `llama-server`, worker or listener remains before the next. Shape (module name and flags final after step 5; `--help` checked then):

```text
python -B -m image_correction.service_cold_start --project-root . --config configs/services/dino-dev-8gb.example.yaml --service dino --cycles 3 --output runs/r3-svcres-s6/dino-dev-8gb.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/services/sam3.example.yaml --service sam3 --cycles 3 --output runs/r3-svcres-s6/sam3.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/services/embedding-gemma2.example.yaml --service embedding --cycles 3 --output runs/r3-svcres-s6/embedding-gemma2.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/services/vlm.example.yaml --service vlm --cycles 3 --output runs/r3-svcres-s6/vlm-qwen35-2b.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/services/editor-sdxl.example.yaml --service editor --service-id <sdxl service id> --cycles 3 --output runs/r3-svcres-s6/editor-sdxl.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/flux2-klein-native-mask.example.yaml --service editor --service-id <flux2 service id> --cycles 3 --output runs/r3-svcres-s6/editor-flux2.json --confirm-live
python -B -m image_correction.service_cold_start --project-root . --config configs/services/ocr-paddle-dev-8gb.example.yaml --service ocr --cycles 3 --output runs/r3-svcres-s6/ocr-paddle-dev-8gb.json --confirm-live
```

The two `<service id>` values and the `configs/services/embedding-*.yaml` choice (the 8 GB embedding profile) are read from the profiles in step 1 and written into the report. After a reboot, run the first command of a service with `--after-reboot` to label a cold-cache sample; skip it otherwise. The H200 round is the same commands with the H200 profiles and is a separate PM run.

### Configuration impact (before any edit)

New required keys in every profile: `scaling.workload_class` (`latency_gated|batch`), `scaling.min_replicas` (`StrictInt`, `ge=0`, no ceiling), `scaling.idle_period_seconds` (`StrictInt`, `ge=0`, no ceiling); no fallback for a missing value; no inference from a name. New harness flags (`--cycles`, `--service`, `--service-id`, `--after-reboot`, `--output`, `--confirm-live`) are command-line values, not profile defaults; timeouts for the harness come from the profile's existing `startup`/`request` deadlines (no new hidden default). No new key for the recorder or the demand gauge (both are measurements; the gauge is published under the existing `signals.metrics_enabled`). Ignored local profiles: the 8 listed above.

**Stop for PM** (decision 336): no source, profile, test or doc has been changed except this section; no process was started; nothing under `.tmp/s6/` exists.

### S6 PM decisions (GO 2026-10-17; decision 418: user approved on one condition, every choice stays a user-selectable option)

Decision 418 consequence: `workload_class` (`latency_gated|batch`), `min_replicas` (0 allowed for `batch`) and `idle_period_seconds` are profile values, each with a non-default override test (for example `batch` + `min_replicas: 0` + a positive idle period loads and is honoured) and a refusal test; `configs/README.md` says how a user picks each value. These tests belong to step 2 (held for the S3/S5 merge).

1. `scaling.workload_class` required, closed `latency_gated|batch`; all 48 committed profiles `latency_gated`, `min_replicas: 1`; no committed `batch` profile (the `configs/evaluation/*` profiles measure R-261 latency). **Semantics:** `min_replicas` counts running service processes (fronts), never resident model weights; weights still load on demand and unload when the owned queue drains (CLAUDE.md section 8), so a model-level cold start can follow every idle period; a warm model needs its own user-approved warm-pool profile (decisions 388, 399); `min_replicas >= 1` keeps no model loaded, and no test or doc may imply it does.
2. The service publishes only what it times on its own monotonic clock; the harness binds process start, total, hardware and cache state to the published `profile_sha256` and `replica_id`.
3. 3 cycles, each reported separately, no mean; cold-cache label only with `--after-reboot`; plus a required CLI value `--pause-seconds` between cycles (no hidden default; the PM passes it).
4. `idle_period_seconds` 300 in all 48 profiles, labelled "unmeasured; no effect while min_replicas == max_replicas"; a validation-gate row in the config-effect detector like `max_replicas`; reuse an existing key if one states the same fact.
5. 8 GB order DINO, SAM 3, embedding, VLM (Qwen3.5-2B GGUF), SDXL, FLUX.2, OCR; knowledge, correction and the attached backend `not_applicable`; no Qwen-Image on the laptop (280); every model run on the GPU (383).
**S6 checkpoint 1 (context ~300K; pick up here after a compaction).** Runner: `bash .tmp/s6/run_tests.sh <tests>` (test_slot, `-n 2`, ANTHROPIC_* unset, basetemp `.tmp/s6/bt`); regression set: `bash .tmp/s6/regress.sh`; env helper `.tmp/s6/env.sh`; every command starts with `cd` into the worktree.
- **Done (step 3, recorder):** new `src/image_correction/service_cold_start.py` (`ColdStartRecorder`, `LoadReading`, `combine_loads`, `profile_identity_sha256`; opener-only, 2xx + counted load, monotonic, disabled without profile digest). `service_signal_front.py`: `SignalCounters.load`, `SignalContext.profile_sha256` (only for a real `RuntimeSettings`; doubles read null), `SignalFront.cold_start` fills `cold_start_seconds_last/cold_starts_total` in capacity and a keyed `cold_start` block in `info_block()`, `ColdStartGate` ASGI middleware installed innermost by `with_signal_front`. Load tallies: SAM 3 (`sam3_process.startups_total`, `Sam3ManagedService.load_reading`), editor (same in `editor_process`/`editor_service`; kept out of the snapshot because `images_edit_qualification` matches worker keys exactly), VLM (`QwenServerSupervisor.startups_total/last_load_seconds`, `QwenSupervisorPool.load_reading`, spawn-to-ready on the real clock), embedding (`managed_embeddings`), DINO (`dino_service._load_slot`), OCR (`ocr_service._load`). Knowledge and correction pass `load=None` (always resident, `no_load`); an attached S5 backend must do the same after the merge.
- **Tests:** `tests/unit/test_service_cold_start.py` (76: recorder rules, Hypothesis property, gate on ASGI apps) and `tests/unit/test_service_cold_start_wiring.py` (DINO, embedding, OCR, VLM supervisor/pool); `startups_total` assertions added to `test_sam3_process.py` (ran, passed) and `test_editor_process.py` (needs the root `.venv`: `not_run` here). Regression set (signals, drain, front, SAM, editor, VLM, OCR, DINO, embedding, qwen_service, b3 resources): `1097 passed, 18 skipped`.
- **Still to do for part 1:** (a) one test that `SignalContext.from_runtime` binds the digest for a real `RuntimeSettings` and reads null for a double; (b) step 5 harness (`src/image_correction/cold_start_harness.py`, CLI `python -B -m image_correction.cold_start_harness`; the 8 GB commands in the Step 0 section use this module name, not `service_cold_start`); (c) step 6 N1/N2 tests; (d) lint/format/mypy once, mutants on a scratch copy; (e) docs once only at acceptance (contracts/README `signals.cold_start`); (f) `### S6 progress (part 1)` report; delete `.tmp/s6/`.
- **Order:** steps 3 (recorder), 5 (harness), 6 (N1/N2) first; steps 2 (48-profile migration) and 4 (demand gauge) wait until the PM reports S3 and S5 merged into this branch. `### S6 progress (part 1)` after 3, 5 and 6, then stop.

### S6 progress (part 1) (2026-10-17, Sonnet 5.5; steps 3, 5, 6 done; steps 2 and 4 held for the S3/S5 merge; no Git write)

**Result.** Recorder and wiring for the eight services (step 3), the measurement harness (step 5) and the N1/N2 tests (step 6) are in the worktree, uncommitted. Not started, by instruction: step 2 (scaling keys, 48 profiles, detector row, goldens, hash scopes) and step 4 (`service_demand_waiting`).

**Harness (`src/image_correction/cold_start_harness.py`).** CLI `python -B -m image_correction.cold_start_harness`. Per cycle: start the real serve command (`dino_server`, `ocr_server`, `sam3-serve`, `vlm-serve`, `embedding-serve`, `editor-serve --service-id`) in an owned process (Windows Job / Linux owned process, the B3 spawn helpers), poll `/health` then keyed `/ready`, read `service-info`, send one probe request, read `service-info` again, drain through keyed `POST /v1/drain`, then require exit 0, an empty process tree and the GPU back within `--gpu-tolerance-mib`. A cycle is `measured` only if the published `profile_sha256` equals the digest the harness computes from the same profile (same loader as the service), `replica_id` is unchanged, `cold_starts_total` went 0 to 1, and the service's figure is not longer than the harness's own view of the request (+0.1 s clock slack, protocol-bound). Anything else is `failed` with a fixed reason, carries no figure, kills only the child it started and ends the run. No mean, median or minimum; cache state is `unknown` (the harness cannot flush the OS cache) or `operator_asserted_after_reboot` for cycle 1 with `--after-reboot`. Report: create-exclusive, under `runs/`, hashes only (probe sha256, profile sha256; no key, no body).
- **Probe (decision for the PM, resolves the sam3/editor builder question):** the first request is a project-local probe file `{label, path, content_type, body_file}`; the body is a prepared file (JSON, or a multipart body with its boundary in `content_type`), so SAM 3 and the editors need no per-kind builder in code. The body is hashed into the report. The probe is not a quality test. The PM prepares one probe per service from existing smoke fixtures; paths `/health`, `/ready`, `/v1/drain`, `/v1/service-info`, `/metrics` are refused.
- **8 GB command shape** (replaces the Step 0 module name; all values are required flags, none has a default; `--confirm-live` is required or nothing starts; HTTPS profiles also need `--ca-bundle`):

```text
python -B -m image_correction.cold_start_harness --project-root . --config configs/services/dino-dev-8gb.example.yaml --service dino --probe runs/r3-svcres-s6/probes/dino.json --cycles 3 --pause-seconds <cool-down> --startup-timeout-seconds <s> --request-timeout-seconds <s> --drain-timeout-seconds <s> --gpu-tolerance-mib <MiB> --output runs/r3-svcres-s6/dino-dev-8gb.json --confirm-live
```
The same for `sam3`, `embedding`, `vlm`, `editor --service-id sdxl-editor` (SDXL profile `editor-sdxl.example.yaml`), FLUX.2 (service id read from its profile), `ocr`. Only the editor `--service-id`, the probe and the timeouts differ.

**Checks (run once, on the final bytes; worktree `.venv` is absent, canonical `.venv` with `PYTHONPATH` = worktree `src`, `image_correction` origin asserted).**
- New: `tests/unit/test_cold_start_harness.py` 85 passed (21 refusal rows, cycle report, operator values, every committed example profile loads and yields a loopback listener for dino/ocr/sam3/vlm/embedding/editor, probe refusals, create-exclusive report, Hypothesis property (d)).
- Regression (`regress.sh`: signals, drain, front, SAM, editor, VLM gateway, OCR, DINO, embedding, qwen_service, b3 resources, cold-start): `1129 passed, 18 skipped`. Skips: editor-process tests that need the root `.venv` interpreter (`not_run` here, including the new `startups_total` assertions) and the Windows-never-SIGTERM drain test.
- `ruff check`: `All checks passed!`; `ruff format --check`: `382 files already formatted`; flake8: no output; mypy win32 and linux: `Success: no issues found in 375 source files`. (`ruff check --fix --select I001,F401` and `ruff format` were run on my own new files and on the import blocks of five touched files, nothing else.)
- Mutants on a scratch copy (import origin asserted under the scratch tree), focused tests only: A joiner may record, B failed opener records, C load count not required, D warm service opens, E harness accepts another profile (survived at first: the post-request check covered it; added `test_a_service_of_another_profile_or_already_cold_measured_gets_no_first_request`, now killed), F harness skips the consistency check, G harness ignores GPU, H harness ignores `replica_id` change, S2-B (`.match`), S2-C (`== "serving"`): all killed.

**Configuration audit (part 1 rows).**

| Item | Model/provider/path | Device/workers | Value source | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| Cold-start figure | from the running service's own load | each service's own | measured, never configured | n/a (measurement) | recorder refusals (non-2xx, joiner, no load count, no digest, NaN/negative/bool) | measurement |
| `_CLOCK_SLACK_SECONDS` 0.1 | harness consistency check | - | source constant | - | `longer_than_request` row | protocol-bound (two monotonic clocks tick-level agreement) |
| `_POLL_SECONDS` 0.05 | health/ready/drain polling | - | source constant | - | bounds no deadline | protocol-bound |
| `_MAX_PROBE_BYTES` 8 MiB, `_MAX_INFO_BYTES` 256 KiB | probe and service-info read | - | source constant | - | not covered by a test (the limits are enforced in code; a `None` body fails `info_invalid`) | protocol-bound (parser limits) |
| `--cycles --pause-seconds --startup/request/drain-timeout-seconds --gpu-tolerance-mib` | harness run | - | required CLI flags, no default | settings test (`cycles=3`, `pause 0`) | 13 invalid values + every flag missing exits 2 | configurable |
| `--after-reboot`, `--confirm-live`, `--ca-bundle`, `--service-id` | harness run | - | CLI | cache-label test | missing confirm exits 2 (tested); HTTPS without `--ca-bundle` is refused in `main` (not covered by a test) | configurable |
| Spawn `startup/shutdown/kill` seconds 30/30/10 inside `SystemRuntime` | owned-process helpers | - | source constants in the live-only runtime | - | `not_run` (live only) | **defect candidate for the PM**: should come from `--drain-timeout-seconds`/a flag before the live run; I kept them because the live path cannot be exercised here |

**Not run (reason).** Live harness on any service and any GPU round (CPU-only agent; the 8 GB run is the PM's). `SystemRuntime` (real spawn, httpx, `nvidia-smi`) is untested here; `_JobChild`/`_LinuxChild` are thin adapters over the B3 helpers. Linux paths: `not_run` locally, covered by mypy linux only. Editor-process tests (root `.venv` interpreter). Docs (`contracts/README.md` `signals.cold_start`, design note rows, `docs/gpu-execution.md`, evidence manifests for `service_cold_start.py`, `implementation-notes.md`) are deferred to acceptance. The attached S5 backend must pass `load=None` after the merge.

**PM decisions pending (new).** (1) The probe-file design above instead of per-kind request builders in code. (2) The `SystemRuntime` spawn timeouts (30/30/10 s) are fixed in code; if you want them as flags, say so before the live run. (3) The harness reads the receiver key with `SecretLoader` inside the harness process (authorized project-Python runtime use; never printed, never in the report).

**Cleanup.** `.tmp/s6/` deleted at handoff; no process started by me remains.

### S6 progress (part 1b) (2026-10-17, Sonnet 5.5; PM rulings on part 1 applied; steps 2 and 4 still held; no Git write)

**Decision 418.** Cited in `### S6 PM decisions`; the scaling override tests and `configs/README.md` wording belong to step 2 (held), nothing was done for them in 1b.

**Probes.** New `src/image_correction/cold_start_probe.py` replaces the body-file probe of part 1. A probe is one project-local JSON file with `"synthetic": true`; every image is generated here from a closed set (`uniform_png`, `text_png`, `alpha_mask_png`), so a probe can carry no private or user image, no credential and no downloaded file. Placeholders `@image:NAME` (PNG data URI) and `@sha256:NAME` keep the SAM 3 metadata digest tied to the generated bytes; multipart bodies use a boundary derived from the part bytes (reproducible). Containment is checked through `ProjectPaths` after resolving links (an outside path, `..` and a link out are refused); signal, drain and metrics routes are refused. The report binds `probe.file_sha256` (the probe file) and `probe.body_sha256` (the built request body). Seven probes in `tests/fixtures/cold_start_probes/`: `dino`, `sam3`, `embedding-gemma2`, `vlm`, `ocr-paddle`, `editor-sdxl`, `editor-flux2`. `tests/unit/test_cold_start_probe.py` parses each with the service's own request code against the profile it targets: `DinoRequest` plus model and pixel limits (all 3 DINO profiles), `EmbeddingHttpRequest` plus the engine model (gemma2 profile), `parse_ocr_request` plus the OCR model and request cap (paddle 8 GB and H200 profiles), `validate_gateway_request` with `gateway_request_policy` (VLM profile), `_read_multipart_request` + `_parse_request_metadata` + `_validate_wire_image` (SAM 3 profile, timeout within its end-to-end deadline), `read_images_edit_upload` plus model id, extension fields, mask encoding, geometry and size multiple (SDXL and FLUX.2 profiles). Text-only probes for the embedding and VLM kinds (a first text request loads the model; no image is needed).

**Owned-process deadlines (decision 315).** The 30/30/10 s constants are gone. `owned_bounds()`: shutdown = the profile's own `scaling.drain_deadline_seconds` plus the listener's graceful-shutdown seconds (a profile without a positive value is refused); startup = the operator's `--startup-timeout-seconds`; kill = new required `--kill-timeout-seconds` (the profile has no kill deadline); the Windows job cleanup deadline = shutdown + kill. The 5 s wait after a kill uses `--kill-timeout-seconds`; the `nvidia-smi` timeouts use `--request-timeout-seconds`. The report path is validated, and an existing report refused, before any service starts; a payload that cannot be serialized leaves no half-written file.

**Checks, once on the final bytes.** `test_cold_start_harness.py`, `test_cold_start_probe.py`, `test_service_cold_start.py`, `test_service_cold_start_wiring.py`: `250 passed, 1 skipped` (the skip is the link-out-of-root test, which needs a symlink privilege on Windows; `not_run`, the containment helper itself is `ProjectPaths`). Refusal tests: missing `--kill-timeout-seconds` exits 2 (with every other required flag), invalid kill/startup/request/drain values refused (`0`, negative, `nan`, `inf`, bool), `OwnedBounds` refuses non-positive or non-finite values, profiles with a missing or zero drain deadline or graceful-shutdown value refused, and the Windows and Linux launch helpers are driven with labelled doubles to prove each derived value reaches the helper. The key-in-report test now also scans the written file. Hypothesis: generated-image geometry property, and a mutated-probe property (built or refused, never another exception). `ruff check`: `All checks passed!`; `ruff format --check`: `380 files already formatted`; flake8: no output; mypy win32 and linux: `Success: no issues found in 376 source files`. Mutants on a scratch copy (import origin asserted under the scratch tree, focused tests): T1 shutdown drops the graceful term, T2 startup constant, T3 kill constant, T4 Windows cleanup without kill, T5 kill wait constant, T6 Linux startup constant, P1 file hash replaced by body hash, P2 reserved path allowed, P3 `synthetic` not required: all 9 killed (T5 only by the source-scan test `test_no_deadline_is_hard_coded_in_the_live_runtime`).

**Configuration audit (1b rows).**

| Item | Value source | Override test | Refusal test | Class |
|---|---|---|---|---|
| Shutdown deadline of the owned process | profile `scaling.drain_deadline_seconds` + listener graceful seconds | derivation test over the 6 committed profiles | missing/zero drain, zero graceful | configurable (profile) |
| Startup deadline | `--startup-timeout-seconds` (required) | `startup_timeout_seconds=111` reaches `OwnedBounds`; the Linux helper receives the derived value (double) | missing flag, invalid values | configurable (flag) |
| Kill deadline and post-kill wait | `--kill-timeout-seconds` (required) | `kill_timeout_seconds=7` reaches `OwnedBounds`; both helpers receive the derived value (doubles) | missing flag, 0/neg/nan/inf/bool | configurable (flag) |
| `nvidia-smi` query timeout | `--request-timeout-seconds` | `SystemRuntime` takes it as a constructor value | same flag refusals | configurable (flag) |
| Probe content, route, model, sizes, seed, strength | probe file (data) | seven committed probes | malformed/unsafe probe table | configurable (data), `test-only` fixtures |
| `_CREATE_NO_WINDOW` 0x08000000 | Windows API flag, the only value the owned launch accepts | - | helper refuses other flags | protocol-bound |
| Generator limits (side 8192, 16 Mpx, 16 parts, 256 KiB document) | source | - | over-limit refusals | protocol-bound (parser limits) |
| Generated-image fill (grey, white for text) | source | - | - | test-only fixture content, no deployment meaning |
| Probe request fields I chose (`max_tokens` 8, seed 1, strength 0.75, SAM `timeout_seconds` 300, OCR text) | probe file | parsed against each profile | out-of-range refused by the service parsers in the tests | configurable (data); the PM may edit a probe |

**Not run (reason).** Live harness and `SystemRuntime` (real spawn, httpx, `nvidia-smi`): CPU-only agent. The symlink containment test (privilege). Editor-process tests that need the root `.venv` interpreter (from part 1). Linux execution (mypy only). Whether FLUX.2 and the SDXL editor accept the probe in a live service also needs their capability evidence files present; the probe only proves the request parses.

**Open for the PM.** (1) `editor-flux2.json` uses `FLUX2_MODEL_ID` of the 4B Klein build (`flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m`); the 9B profile would need its own model id. (2) The embedding probe is for the gemma2 profile; the Qwen3-Embedding profile needs the model `Qwen/Qwen3-Embedding-0.6B` in a second probe if it is measured. (3) The 8 GB command shape in part 1 gains `--kill-timeout-seconds <s>` and `--probe tests/fixtures/cold_start_probes/<kind>.json`.

**Cleanup.** `.tmp/s6b/` deleted at handoff; no process started by me remains.

### S5 fix round 1

Sonnet 5.5 implementer, fresh session, head `be49e9f8`, decisions 112, 130, 315, 336 (round 1 of 3), 416(5); R-254, R-255. High risk (release proof, lifecycle). No Git write.

**Step 0 (findings given by the PM brief, so the plan is the brief; as in B2 fix round 1):** no blocking unknown. Plan: (1) F1: the attached pool reports `loaded=True` (declared resident `model`, as `claim_from_resources`), so the generic `counters_released` never proves a release; the drain ends `failed` / `drain_proof_missing` / exit 4 ("no release proof"), `service_drain.py` untouched; class sweep of every `counters_released` / `closed` / exit-code consumer and every fronting service. (2) F2: one log line per mismatch episode from the poll thread, a fixed `/ready` reason `backend_identity_mismatch` (not advised) and a keyed `/metrics` gauge. (3) F3: drop `le=10` / `le=60`. (4) F4: `checked_at` at cycle start plus a total per-probe deadline from `readiness_probe_timeout_seconds`. (5) F5: `stop()` stops the poller in a `finally`. Finish line: changed tests green through the slot, ruff / format / flake8 / mypy (win32, linux) clean, 3-6 mutants killed.

**Research evidence:** none new (no external API touched; `DrainController`, `counters_released`, the signal front and the httpx streaming loop read in this repo and the installed `.venv`).

**Result:** F1-F5 fixed in one attempt, uncommitted, no Git write.

| # | Class | Fix | Sibling sweep |
|---|---|---|---|
| F1 (P2) | vacuous release proof | `AttachedBackendPool.signal_counters` and `AttachedEndpoint` report `loaded=True` (declared resident `model`, as `claim_from_resources`). The generic `counters_released` therefore never holds, and an attached drain ended `failed` / `drain_proof_missing` / exit status 4 after a clean stop (superseded by the PM's second turn: now `stopped_resident`, exit status 5, see "Second turn"; pool closed, poller joined, backend untouched); never `closed`. `service_drain.py` untouched (the existing `loaded` clause of the generic proof is the mechanism). `test_vlm_backend_gateway.py` line 519 now asserts `failed` + `DRAIN_PROOF_MISSING`; new: idle drain over `http` and `sigterm` x both kinds never ends `closed`, `/health` 503 `drain_proof_missing`, `counters_released` is false for every (kind, closed, polled, mismatched) combination | See below |
| F2 (P3) | operator-invisible permanent fault | Poll thread logs one WARNING per mismatch reason and episode (kind, fixed code, declared alias and release; no body, no URL). A fresh identity/version mismatch makes the counters `starting` + `fault_code=backend_identity_mismatch`. The signal front maps that code (`STARTING_FAULT_REASONS`, a new fixed member of `READY_REASONS`, not in `ADVISED_READY_REASONS`) to the keyed `/ready` reason with no `Retry-After` (the public body stays `{"ready":false}`, also without it), and adds `service_ready_fault{service,reason} 1` to the keyed `/metrics` only while it holds. Contract allowance: `READY_REASONS` is the documented fixed set; the one new code is added to it, `contracts/README.md` and `test_only_the_transient_ready_reasons_advise_waiting` updated. No new profile key (no threshold added) | An unlisted fault string, `failed`, `closed`, `draining`, and `serving` states never change the reason or emit the gauge (tests) |
| F3 (P3) | source ceiling on user timeouts | `le=10` and `le=60` removed from `readiness_poll_interval_seconds` / `readiness_probe_timeout_seconds` (`config.py:1314-1319`); `gt=0` floor kept; `allow_inf_nan=False` added so removing the ceiling does not admit infinity. Overrides 11.0 / 120.0 for both attached examples, 300.0 for the managed `vlm.example.yaml`; refusals 0, negative, inf, nan, string, bool | Residual below |
| F4 (P3) | probe bounds | `checked_at` is the cycle start (`poll_once` takes `started`, passed to `_probe` / `_unready`). Each probe has a total deadline equal to `probe_timeout_seconds`: `get_from_backend` checks after the headers and after every body chunk (a slow-drip body ends in `httpx.ReadTimeout`; an operation already in flight still ends within its own httpx timeout), and the poller's `_get` re-checks around any transport (so a double or a different transport is bounded too); an overdue probe reads `backend_unreachable`, an overdue metrics scrape only drops the counts. **Consequence (decision for the PM, stated because the brief did not):** a start-stamped reading must outlive one full cycle plus the poll gap plus the next cycle before its successor is stored, so `freshness_seconds` is now `poll + 2 x 4 x probe_timeout` (was `poll + 4 x probe_timeout` with an end stamp). Without it a healthy but slow backend (probes near the timeout) would flap to `starting`. Docs, the two example comments and the window test updated; no profile value changed | - |
| F5 (P3) | stop order | `AttachedBackendPool.stop()` stops the poller in a `finally` even when it raises for held leases (a poller that will not stop replaces the lease error; both are `AttachedPoolError`) | Other `stop` paths: `serve_vlm_gateway` closes only an unclosed pool; managed `QwenSupervisorPool.stop` untouched |

**Class sweep (F1, "closed is not a release").** (a) `counters_released` consumers: `DrainController._close` (default proof of the VLM gateway, DINO, embedding, OCR: each reports `loaded` from its own worker or reader residency, so unchanged) and the editor and SAM 3 proofs (`counters_released(...) and ...`, `loaded=service.model_resident`, owned models, unchanged). (b) `closed` consumers: `overlay`, `health_failure`, `_STATE_REASON`, `close_service`: none treats `closed` as "VRAM free" except the drain proof above. (c) Drain exit code: `serve_listener` exits 4 for `failed`; this worktree has no S6 reader (it will read exit 0 as a release, which an attached gateway can no longer produce). (d) Other services whose counters could say `loaded=False` while something they front stays resident: grep of every `SignalCounters(` in `src` finds one hard-coded `loaded=False`, the one fixed here; correction (`loaded=True`, own proof) and knowledge (`loaded=True`, proof `active.count == 0`, documented as a service with no model of its own: its embedding is an independent service with its own host admission and release proof, decision 364(3)); the llama.cpp gateway reads `any(replica.loaded)` from supervised processes it stops itself; `external` vision profiles run no gateway. (e) `AttachedEndpoint.loaded` defaulted to `False` too: fixed with the pool.

**Open (for the PM):** (1) an attached drain now ends `failed` / exit 4 on every clean shutdown, because the drain has only the two outcomes "proven release" and "failed". If a supervisor must tell "stopped cleanly, nothing to release" from "close failed", that needs a third outcome (a `DrainHooks` field and a new exit status) in `service_drain.py` (S2); I did not add it (brief: minimal, consumer sweep only). (2) Sibling source ceilings on user timeouts in the same `VisionSettings` block, outside the briefed F3 and untouched: `request_timeout_seconds le=3_600`, `startup_timeout_seconds le=600`, `shutdown_timeout_seconds le=600` (`config.py:1311-1313`): `defect` class under decision 315 for managed llama.cpp, a separate removal task. (3) The `freshness_seconds` change under F4 above.

**Checks (each once on the final bytes unless stated):**

| Check | Result |
|---|---|
| Import origin (`PYTHONPATH` = worktree `src`, `ANTHROPIC_*` cleared) | `...\.tmp\worktrees\r3-svcres-s5\src\image_correction\__init__.py`; scratch copy asserted the same for the mutants |
| Touched and neighbouring tests through the slot, `-n 2`, 16 files (VLM config / protocol / gateway, signal front, drain, signals, wp12 VLM and service profiles, hash scopes, effect scan / gates / key effect, qwen service, config, OCR and embedding servers) | `1528 passed, 1 skipped` (the skip: Windows never generates SIGTERM, S2 D7) |
| Final re-run after the docs, example-comment and docstring edits (config, protocol, gateway, signal front, wp12 profiles, golden pins, hash scopes, effect scan) | `892 passed` |
| `ruff check` / `ruff format --check` / `flake8` (7 changed source and test files) | `All checks passed!` / `7 files already formatted` / exit 0; the docstring-only edit afterwards: same three clean on `service_signal_front.py` |
| `mypy --platform win32` and `--platform linux` | `Success: no issues found in 374 source files` (both) |
| `eol_check.py` | `eol_check: clean` |

**Mutants** (scratch copy `.tmp/s5-fix1/mut`, import origin asserted, focused files, `-n 2`): 11 of 11 killed. M1 `loaded=False` again; M2 mismatch without fault code; M3 `/ready` keeps `service_starting`; M4 mismatch added to `ADVISED_READY_REASONS`; M5 log on every poll; M6 reading stamped at the cycle end; M7 no total deadline in the poller; M8 no total deadline in the real transport; M9 `stop()` skips the poller when leases are held; M10 `le=60` restored; M11 poll interval accepts infinity.

**Configuration audit rows changed:** readiness poll interval and probe timeout (row "readiness"): override test `test_a_readiness_timeout_above_the_old_ceiling_is_a_profile_choice` (11.0 / 120.0, both examples) plus the managed profile at 300.0, refusal tests `test_a_readiness_timeout_must_stay_a_finite_positive_float` and the existing `None` matrix rows; the freshness window derives from them (`test_a_reading_expires_after_one_poll_gap_plus_two_probe_cycles`). Lifecycle row: `loaded: true`, drain outcome `failed` / `drain_proof_missing` (tests above). No new key, no profile byte of any committed profile changed except comments in the two attached examples (not pinned by a golden or manifest: the golden and hash-scope tests are green), so no re-pin. Literal classification of the changed path: `BACKEND_MISMATCH_CODE` / `STARTING_FAULT_REASONS` `protocol-bound` (wire code); `PROBES_PER_CYCLE` and the factor 2 in the window `protocol-bound` (probes issued per cycle, cycles a reading must outlive); no `defect` left in the briefed path (residual (2) above is outside it).

**`not_run`:** full suite (decision 111; Ubuntu CI is canonical), Hypothesis `explore`, any live vLLM or SGLang server, Linux execution of the drain exit status (only the state and `/health` are asserted on Windows; `serve_listener` exit 4 was not re-run because `service_drain.py` is untouched), OCR / DINO / embedding drain tests beyond the green files listed. (First turn; the `service_drain.py` statement is superseded below.)

#### Second turn (PM answers to the three decisions; same attempt, fix round 1 of 3)

**Contract change on the merged S2 batch (stated for the record):** `service_drain.py` (S2, merged) gains a third drain outcome and one exit status. Provenance in S2 terms: S2 exit table was `0` (proven drain), `3` (uvicorn `STARTUP_FAILURE`), `4` (`DRAIN_FAILED_EXIT_STATUS`, close failed or proof missing); S2 retained-literals row classed those `protocol-bound`. New: `DrainState` member `stopped_resident`, `DRAIN_STOPPED_RESIDENT_EXIT_STATUS = 5` (`protocol-bound`, next free status), `DrainHooks.resident: bool = False`, `counters_stopped_resident`, `SignalCounters.release_proof_none: bool = False` (signal front, default false so no other service changes), `serve_listener` exits 5. Minimal: the existing outcomes, codes, hooks and exit 4 are unchanged.

| # | Decision | Done |
|---|---|---|
| 1 | Freshness `poll + 2 x 4 x probe_timeout` | Accepted by the PM; nothing to change |
| 2 | Third outcome | A clean stop of an attached gateway ends `stopped_resident`, exit 5: reachable only when **both** the hook declares `resident` (set by `create_vlm_gateway_app` only for `AttachedBackendPool`) **and** the counters declare `release_proof_none` (the attached pool does), and the counters are closed, fault-free, not stranded, no busy slot (same terms as the generic proof minus the loaded model). `counters_released` is now always false for `release_proof_none`, so a managed service whose counters claim `none` ends `failed` / `drain_proof_missing` / exit 4 and can never reach it or `closed`; a resident hook with counters that do not claim `none` gets no special treatment (ordinary `closed` or `failed`); `bind` refuses `resident` together with a custom `release_proof`. A failed close (including `AttachedBackendPool.stop` raising) still ends `failed` / `drain_close_failed` / exit 4. `/health` 503 `closed`, `/ready` 503 `service_closed` (overlay maps it to `closed`) |
| 3 | Ceilings, same class as F3 | `le=3_600` / `le=600` / `le=600` removed from `VisionSettings.request_timeout_seconds` / `startup_timeout_seconds` / `shutdown_timeout_seconds` (`config.py:1312-1314`), `gt=0` floor kept, `allow_inf_nan=False` added; override tests above the old ceilings (startup 700 and shutdown 700 on the managed `vlm.example.yaml` with the gateway cross-field values raised; request timeout 4000 passes the field and is refused only by the gateway cross-field rule because of residual (a) below) and refusal tests (0, negative, inf, nan, string, bool) |

**Consumers of the drain state and exit status (swept; all treat the new outcome as "not a release"):** `DrainController.overlay` (maps to `closed` counters), `SignalFront.health_failure` and `ready_reading` (`closed` reasons), `DrainGate` (`refusing` is any state but `serving`), the `POST /v1/drain` body (reports the state string), `serve_listener` (exit 5), `counters_released` and the editor and SAM 3 proofs built on it (false for `release_proof_none`; both services leave the flag false), the four evidence modules that only hash `service_drain.py` into their implementation manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`; hash-scope test green, no pinned value moved), the runners (`draining_runner` users) and `tests/support`. In this worktree there is no S6 harness and no script or supervisor reading the exit code; S6 must treat only `0` as a proven release. Tests: `test_a_clean_resident_stop_is_stopped_resident_not_closed_and_not_failed`, `test_only_a_resident_hook_with_none_counters_and_no_work_left_stops_resident` (7 rows incl. the managed-claims-none refusal and the hook-alone case), `test_a_failed_close_of_a_resident_service_is_failed_never_stopped_resident`, `test_a_resident_service_supplies_no_release_proof`, `test_release_proof_none_can_never_be_a_release_and_only_a_clean_stop_is_resident`, `test_the_exit_statuses_are_distinct_and_the_resident_stop_is_not_a_release`, three real-listener exit tests in `test_service_drain.py` (5, 4, 4); in `test_vlm_backend_gateway.py` the attached drain tests (idle drain over `http` and `sigterm` x both kinds, drain with a cancelled chat, `/health` + `/ready` readings, real listener exit 5, failed close still `failed`).

**Residual `le=` ceilings in `config.py` (listed, not changed; decision 315, same class):** 88 lines on timeout, interval, deadline or `_ms` fields and about 199 more on limit, size, count, token or worker fields. Timeouts by line: (a) `VisionServiceSettings.request_timeout_seconds` 1128 `le=3_600` (the vision timeout cannot exceed it through the gateway cross-field rule), `keep_alive_timeout_seconds` 902, 1116, 5294, 5412, 5797, 6446 `le=300`; `server_failure_cooldown_seconds` 1334 `le=60`; editor/SAM route `batch_window_milliseconds`, `request_deadline_seconds`, `worker_startup/shutdown/kill` 1921-1927 and 2665-2671; `request_timeout_seconds` 2249, 4758, 4900, 6717, 8278 `le=600` and 3741, 5034, 5291, 5794, 6457, 8467 `le=3_600`; 4061-4063; `cleanup_timeout_seconds` 4759, 5292, 5410, 5795, 6465; `*busy_timeout_ms` 4770, 4899, 4983, 6540, 8592 `le=60_000`; 5045-5046, 5226, 5244, 5271, 5804, 5938-5939; correction `job/planning/reference/support/candidate_timeout_seconds` 6460-6464; 6542, 6545, 6579, 6836; Claude/Gemini `connect/read/total_deadline/retry_backoff` 7372-7377 and 7802-7806; `pass_timeout_seconds` 7440, 7618; 7454, 7522, 7670, 7874; `*_seconds` 8542-8547, 8593-8594, 8627, 8715, 8786. Limits and sizes: for example `max_concurrent_requests le=1_024`, `max_request_bytes`/`max_response_bytes` and `max_image_bytes` families (1306-1308, 1128 neighbours), `image_min/max_tokens le=16_384` (1309-1310), `max_images_per_request le=1_024`. Several are real parser or wire bounds; none was classified here. Run `grep -nE "\ble=" src/image_correction/config.py` for the full list; one task per block with a per-field classification is the way to close the class.

**Checks (second turn, each once on the final bytes):** targeted tests through the slot, `-n 2`: 24 files before the last small edits (VLM config / protocol / gateway, drain, signal front and signals, auto-reference client, correction / knowledge / DINO / editor / embedding / OCR / SAM 3 signals and drain wiring, store instance, wp12 VLM and profiles, hash scopes, golden pins, effect scan / gates / key effect, config, qwen service): `1960 passed, 3 skipped, 1 failed`; the one failure (the drain-with-cancelled-chat gateway test) was my first definition of "no work left" (it counted the gateway's request counter, which lags the cancel), fixed to the generic proof's terms (no busy slot); final re-run on the final bytes (config, protocol, gateway, drain, signal front, hash scopes, wp12 VLM, SAM 3 service, editor service): `1074 passed, 1 skipped` (the skip: Windows never generates SIGTERM, S2 D7). `ruff check`: `All checks passed!`; `ruff format --check` on the 10 touched files after one `ruff format` of the gateway test: `10 files already formatted`; `flake8`: exit 0; `mypy --platform win32` and `--platform linux`: `Success: no issues found in 374 source files` (both). Mutants (scratch copy, import origin asserted, focused files, `-n 2`): 6 of 6 killed. N1 resident hook not required, N2 `release_proof_none` no longer blocks `counters_released`, N3 listener exits 0 for the new outcome, N4 a fault no longer blocks the resident stop, N5 the attached gateway does not declare itself resident, N6 request-timeout ceiling restored.

**Configuration audit rows changed (second turn):** vision `request_timeout_seconds`, `startup_timeout_seconds`, `shutdown_timeout_seconds`: override and refusal tests above, no profile value changed (committed profiles stay at 120 / 180 / 10 s, so no golden re-pin; golden and effect-scan tests green); lifecycle row: drain outcome `stopped_resident` (exit 5). Literals: `DRAIN_STOPPED_RESIDENT_EXIT_STATUS = 5` `protocol-bound`; the state name `stopped_resident` `protocol-bound`; no `defect` in the briefed path (residual list above is outside it).

**`not_run` (second turn):** full suite, Hypothesis `explore`, Linux SIGTERM and Linux exit-status run of the new outcome (the exit 5 is asserted through the real uvicorn `DrainingServer` listener on Windows via `POST`-free `request("sigterm")`), live vLLM or SGLang, an S6 reader (absent here).

### Merge with the batch (11705e32) (S3 report, Batch 10)

`git merge --no-commit r3-batch-20261011` was run by the PM's merge job (S3 `78f625ca` plus S1, S2, B3, B4, CI-FIX15). Resolved with Edit; **the guard refused `git add`, so every resolved file is unstaged and the PM stages them.** No marker is left (Grep `^(<<<<<<<|=======|>>>>>>>)` over `src`, `tests`, `configs`, `contracts`, `docs`, `*.md`, `tasks/R3_*`: none).

### Conflicts and resolution (8)

| File | Conflict | Resolution |
|---|---|---|
| `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` | S3 added five modules to the implementation-file manifest where S2 added `service_drain.py` | both kept: the five S3 modules, then `service_drain.py`; `test_evidence_hash_scopes` (import-closure equality) passes, so B3, B4 and S2 added no other module the scopes miss |
| `configs/README.md` | S3 `endpoints`/`dispatch` row vs S2 `drain_deadline_seconds` row | both rows kept |
| `implementation-notes.md` | S3 and S2 sections | both kept (S3 bullet on DINO retry updated, below) |
| `tasks/R3_SERVICE_RESOURCES_TASK.md` | S3 Step 0/report vs S2 fix-round-1 report | both kept, markers removed |
| `tests/unit/test_auto_reference_off_golden.py` | nine pins, S3 vs batch | see Golden pins |

Semantic check of the 18 auto-merged overlap files (`config.py`, `correction_production.py`, `b3_cluster_smoke.py`, `contracts/README.md`, `config_factories.py`, `r3_depth_inventory.json`, `config_effect_allowlist.py`, the profile files and tests): all 36 S3 profiles and the batch's B3 `resources`/`gpu_lease`, S2 `scaling.drain_deadline_seconds` and B4 pool-member keys load together (the nine golden profiles load; every touched profile is exercised by the test run below). The batch added no profile file, so none needed the S3 keys; my profiles already carry the batch keys. The pre-B3 residency keys stay refused by name (B3 tests pass beside my `endpoints` validators). S2's drain floor reads served request and job-step timeouts, which S3 does not change, so no floor moved. B4 and CI-FIX15 (`recover()`, `SecretLoader`) do not read `base_url` or `max_attempts` (grep over the batch's new modules and tests: no hit). `GenerationAutoReferenceClientSettings` keeps `max_attempts` with `le=5` (auto-reference client, outside the S3 scope in the Step 0 inventory; reported, not changed).

### Golden pins (`test_auto_reference_off_golden.py`)

Recomputed from the merged settings with the test's own procedure (`runtime_config_sha256(load_runtime_settings(profile, ROOT))`, script `.tmp/s3m/digests.py`, deleted). New prefixes in entry order: dev `743ea0a0`, linux-h200 `75328334`, correction.example `f2069e17`, klein-9b `bd6d215d`, klein `f93cf24f`, r1-c06 `2eaf47a4`, r1-gemini `108ca591`, r1-private `b629117f`, r1-white-mug `40bcb9dc`. The attribution comment keeps the earlier chain and names the batch-only pins (7668ff21, 64848bfa, 8581539f, 4421a474, add737a0, a367600f, 6d88df18, 2dc21d20, 45c05f56) and the S3-only pins before this merge (e25901a3, 9e80c0f1, 2bad392d, 423c8e3d, 1f926f0d, a08c0c70, f41358a7, 44df88c6, 8830a72c).

### DINO on one endpoint: existing contract, regression, restored

- **Was it an existing contract?** Yes. Before S3 the DINO client retried transport errors and 429/502/503/504 up to `max_attempts` (module docstring of `dino_identity_client.py` and `_RETRYABLE_STATUSES = {429, 502, 503, 504}` at `243939cd`), and `test_dino_identity_client.py::test_retryable_statuses_are_retried_within_max_attempts` pinned all four statuses on one endpoint. The S3 build changed that test to "502/504 not retried on a lone endpoint" (my own re-pin, not a requirement).
- **Regression?** Yes, for every profile with a single DINO endpoint (8 GB and H200 alike): a 502/504 or a lost reply on a deterministic, unpaid read ended the metric as unavailable instead of being retried.
- **Fix, inside the S3 retry classes.** `client_dispatch.DispatchRun._allowed`: when `next_attempt` says `resend_other_endpoint` and the pool has exactly one endpoint, the re-send goes back to it. Only `pure_compute` + `idempotent: true` reaches that decision, so paid, job-submission and non-idempotent calls are unchanged (still `unknown_outcome`). Tests: `test_a_lone_endpoint_takes_the_one_idempotent_re_send_itself` (re-send once, a second ambiguous attempt ends, non-idempotent not re-sent), `test_a_gateway_answer_is_ambiguous_and_a_lone_endpoint_is_retried_once` (502 and 504, both ending and recovering), and the Hypothesis property now allows the same URL only for a one-endpoint pool.
- **Residual difference, stated for the reviewer.** `next_attempt` (S0, batch) caps ambiguous re-sends at one ("the one idempotent re-send may have run too"). So two consecutive 502/504 now end the call, where before up to `max_attempts` (4 in the DINO profiles) were allowed. 429, 503 and failed connects still retry up to `dispatch.max_endpoint_attempts`. Restoring unlimited ambiguous retries for DINO would need a change to the S0 rule (all idempotent clients), which I did not make; the PM decides whether that is wanted. The metric stays report-only, so the worst case is an unavailable metric, never a changed verdict.

### Checks (Windows 11, project `.venv`, via `test_slot`, `-n 2`, worktree `src` on `PYTHONPATH`; on the final merged bytes)

| Check | Result |
|---|---|
| Changed and touched test files: the 93 test files that differ from `78f625ca` plus S3's changed tests plus the inventory, golden, B3, Vast, config and WP8 files (116 files) | `8868 passed, 65 skipped` in 1275 s; no failure. The known worktree artifact (3 `test_b3_cluster_smoke.py`, 2 `test_r3_precision.py` child tests) passes with the worktree `src` on the path. A first launch was killed by the 10-minute background default and re-run with a longer limit; only the second run counts |
| `ruff check` / `ruff format --check` / `flake8` on the 156 changed `.py` | `All checks passed!` / `156 files already formatted` / no output |
| `mypy --platform win32` and `--platform linux` (project config) | `Success: no issues found in 377 source files` (both) |
| Mutants / `explore` | not re-run; one changed line (`_allowed`) is covered by the new tests (reasoned: reverting it fails `test_a_lone_endpoint_takes_the_one_idempotent_re_send_itself`), not mutation-run |

not_run: full suite (CI is canonical), Linux test rows, GPU, network, paid calls. `.tmp/s3m` and the test base temp are removed; no process is left running. Git: the merge is uncommitted; `git add` was refused, so nothing is staged by me.

### S3 polish round 1 Step 0 (brief 2026-10-17, Sonnet 5.5; head `96226b0c`; fix round 1 of 3; decisions 112, 130, 315, 336, 416(4); R-254, R-255; no source edit yet)

Inspected so far (read only): both reviews, `service_dispatch.next_attempt`, grep of the sleep/classification sites. Nothing run.

#### 1. Unknowns and failure modes

- **F9 reach.** Line 85 (`pure_compute and ambiguous > 1`) is reachable only for `pure_compute` + `idempotent: true` (paid and non-idempotent already stop at line 83-84), so removing it cannot touch paid, job or non-idempotent calls; `next_attempt`'s own tests and the Hypothesis oracle (`len(later) <= 1`, F7) encode the cap and must change together. Unknown: with 2+ endpoints, `DispatchRun._allowed` still excludes every endpoint whose attempt was ambiguous (`client_dispatch.py:295`), so an idempotent call stops once every replica answered ambiguously, whatever `max_endpoint_attempts` says (Q1).
- **F4 class.** Four dispatch loops await between `run.step()` (which reserves `in_flight`) and the `try/finally` that calls `finish`: backoff `_sleep(pause)` in `dino_identity_client.py:234` and `generation_http_client.py:779`; SAM 3 and the SDK sync/async dispatchers need the same check (probe awaits, `wait` sleeps, the send itself). Failure mode: `CancelledError` (or any exception) at an await after the reservation leaves `in_flight` incremented for the pool's life. I will enumerate every await between a reserving `step()` and `finish` in the five clients before choosing the shape (one helper or per-loop `try`).
- **F8 reasoning to verify, not assume.** My expectation: `httpx.ConnectTimeout` is raised only by httpcore before any request byte is written (TCP connect, proxy CONNECT, TLS handshake), so it is `not_sent`; the SDK's `APITimeoutError` carries the httpx error as `__cause__`. I will read the installed `httpcore`/`httpx`/`openai` (and `anthropic` if the VLM path uses it) source for the exact mapping, incl. the TLS-handshake case, and record it in Research evidence before editing. If any path can raise `ConnectTimeout` after a write, the classification stays `ambiguous` there.
- **Hash and byte readers.** Editing comments in `configs/dev.yaml` and `linux-h200.yaml` changes YAML bytes; the goldens pin the parsed-settings hash (comments should not move it) but any other raw-byte reader would. I will check for a raw-byte reader before touching them, and re-pin only if a pin moves.
- **Hash scopes (F3).** Changed modules this round (`service_dispatch`, `client_dispatch`, `sdk_dispatch`, `sam3_client`, `dino_identity_client`, `generation_http_client`) are already in the five S3 top scopes; the completeness list must come from grepping every implementation-file list and import closure (`test_evidence_hash_scopes`), not from the review's two names.
- **F7.** The 40 000-example `explore` run is slow (minutes); one run, bounded timeout, no `faulthandler` timers.
- **Rule conflicts.** `tasks/R3_SERVICE_RESOURCES_TASK.md` named limitation 5 and `implementation-notes.md` (DINO bullet) say "one re-send"; they become false with F9. I correct the live statements (`implementation-notes.md`, contract, design note) and add a correction line here instead of rewriting the old S3 report.

#### 2. Questions (ranked; the default applies and is logged "PM decision pending user review" if unanswered)

1. **F9 with 2+ endpoints.** After removing the cap, a single endpoint retries up to `max_endpoint_attempts`; with 2+ endpoints an idempotent call still never returns to an endpoint whose attempt was ambiguous, so it stops when every replica was ambiguous once. *Default:* keep that (narrow change, matches the brief's "that class only"; no committed profile has 2+ endpoints with `idempotent: true`), and state it in the contract as the stated bound. The alternative (prefer fresh endpoints, then go back to any, so the profile total rules everywhere) is a one-line change in `_allowed`; say so if wanted.
2. **F8 outcome if verified.** `ConnectTimeout` becomes `not_sent` in the SDK dispatcher (it is already `not_sent` in SAM 3 and DINO); a black-holed replica then moves the call to the next endpoint. *Default:* yes, only after the source reading above holds.
3. **F5 pinned run.** *Default:* route a pinned run through the same identity verification (cheap if `_direct` can take the baseline check); if it needs a redesign, record it as residual. The pin has no production caller.
4. **F10 baseline versus `endpoints[0]`.** *Default:* residual, documented (anchoring the baseline to `endpoints[0]` means waiting on a down replica, a behaviour change outside this round), unless a one-line evidence note is enough.
5. **Gemini 4.** *Default:* an explicit `raise`-style check, not `assert` (asserts vanish under `-O`), unless the surrounding loop already uses `assert`; I will match the loop's style.

#### 3. Plan (after approval; two task-file lines per step) and finish line

| Step | Work | Finish check |
|---|---|---|
| 1 | Research evidence: httpcore/httpx/openai ConnectTimeout mapping; `Configuration impact` (no new key; `dispatch.max_endpoint_attempts` now also bounds idempotent ambiguous re-sends) | table rows with installed versions |
| 2 | F9: drop `ambiguous > 1`; classify remaining class rules `safety-bound` in comments; tests: DINO-style lone endpoint retries to `max_endpoint_attempts` on 502/504 and lost replies, non-default total, paid and job calls unchanged, direct `_allowed` guard example (F6, two endpoints, other excluded for identity, ambiguous idempotent: stop), `next_attempt` table | focused files green; mutants on the guard killed by the example, not only the property |
| 3 | F7: property reads the profile `max_examples`; oracle counts only sends that may have reached the service | `ci` and one 40 000-example `explore` run pass |
| 4 | F4: every await between a reserving `step()` and `finish` releases on cancel, in all five dispatch loops; one test per loop kind (cancel in backoff sleep, wait sleep, probe) | `in_flight == 0` after cancel in each |
| 5 | F8: one shared classification of `ConnectTimeout` across SDK dispatcher, SAM 3, DINO; test per client | tests green |
| 6 | F2: client-level SAM 3 dispatch tests (read timeout, 2 endpoints, non-idempotent, idempotent, connect error, 503 + `Retry-After`, 502, lone endpoint; probe 401 and identity mismatch) | mutant M-B (connect check always true) killed |
| 7 | F1/F11-doc/F3: `contracts/README.md`, DINO comments in the two profiles, design-note S3 acceptance row, `implementation-notes.md`, any sibling found by grepping `base_url`, `max_attempts`, "one-entry", "lone endpoint is not retried"; complete stale-scope list (grep of every implementation-file list and `config.py`/changed-module hashing) | grep shows no contradicting line; list in the report |
| 8 | Cheap items: F5, F11 probe-client lock, Gemini 4 (F10 as per Q4) | each fixed or listed as residual with reason |
| 9 | Checks once on final bytes: touched test files via `test_slot` (worktree `src` on the path, `ANTHROPIC_*` cleared), ruff check/format, flake8, mypy win32 and linux, 4-8 mutants on a scratch copy with the import origin verified; re-pin goldens only if a pin moves; report `### S3 polish round 1` | all green; `not_run` listed |

**Configuration impact (before any edit):** no new key and no new default. `dispatch.max_endpoint_attempts` (existing, `ge=1`, no ceiling) now alone bounds ambiguous re-sends of an idempotent `pure_compute` call on one endpoint; the source cap is removed. Remaining class rules in `next_attempt` stay source-side as `safety-bound` (paid and non-idempotent never re-sent after an ambiguous attempt; a job submission re-sends to the same endpoint with the same key); outcome names, status sets and probe limits stay `protocol-bound` or `safety-bound` as classified in the S3 report. Audit rows touched: `dispatch.max_endpoint_attempts` (non-default override: a DINO-style call with 4 attempts makes 4 sends on 502/504; refusal rows unchanged) and `dispatch.idempotent`.

**Limits kept:** no Git writes, no network, GPU or paid call, `.secrets/` untouched; probes under `.tmp/s3-fix1/`, deleted at the end.

### S3 polish round 1 (Sonnet 5.5; PM "go" 2026-10-17 with Q1 changed; head `96226b0c`, work uncommitted; decisions 112, 130, 315, 336; R-254, R-255)

PM answers applied (each pending user review): **Q1** the profile total `dispatch.max_endpoint_attempts` bounds an idempotent `pure_compute` call's ambiguous re-sends with one or many endpoints, each re-send preferring an endpoint not yet ambiguous for the call and going back to one only when every endpoint was; Q2-Q5 defaults. No Git write, no network, GPU or paid call, `.secrets/` untouched. **Correction to the S3 report above:** its named limitation 5 ("DINO takes one re-send ... `next_attempt` caps ambiguous re-sends at one") and the "Residual difference" paragraph of the merge section are superseded by this round; the live statements are fixed in `contracts/README.md`, the design note, `implementation-notes.md` and the DINO docstring.

#### Steps

1. Research: httpcore/httpx/openai source read for `ConnectTimeout` (table below). `Configuration impact`: no new key; `dispatch.max_endpoint_attempts` now alone bounds idempotent ambiguous re-sends.
2. F9: removed `ambiguous > 1` in `service_dispatch.next_attempt`; `_allowed` is now `others or slots`; the two remaining class rules are commented `safety-bound`. Tests rewritten and added at `next_attempt`, pool, DINO, SAM 3 and SDK level.
3. F7: the property reads the profile size; the oracle checks the preference for untried endpoints at every send instead of `len(later) <= 1`.
4. F4: new `DispatchRun.abandon` (release a reservation, no outcome) and `abandon_probe`; DINO and generation call them when the backoff sleep or a probe is cancelled.
5. F8: one `client_dispatch.connect_failed` used by the SDK classifier, SAM 3 and DINO.
6. F2: new `tests/unit/test_sam3_client_dispatch.py` (12 tests, scripted transport, fake clock).
7. F1/F3/F11-doc: contract, two profile comments, design note (section 5 row and S3 acceptance row), `implementation-notes.md`, DINO docstring and comment; stale-scope list completed (below).
8. F5, F11 lock, Gemini 4 done; F10 residual (Q4).
9. Checks, 12 mutants, cleanup.

#### Findings fixed

| Finding | Fix | Evidence |
|---|---|---|
| F9 / Gemini 1 (PM) | cap removed; one rule for one or many endpoints; paid and non-idempotent stop at the first ambiguous attempt; job submission unchanged | `test_idempotent_pure_compute_resends_a_possibly_run_call_up_to_the_profile_total`, `test_a_call_that_is_not_idempotent_stops_at_its_first_ambiguous_attempt`, `test_an_idempotent_call_prefers_an_untried_endpoint_then_the_profile_total_rules`, `test_a_lone_endpoint_retries_an_idempotent_call_up_to_the_profile_total`, `test_a_large_profile_total_never_re_sends_a_paid_call_and_pins_a_job`; DINO 502/504 and lost replies (`ReadTimeout`, `ReadError`, `WriteTimeout`) retry to 4 and end at 4 |
| F6 | direct guard examples (excluded replica never sent to, lone usable endpoint retried to the total, large total with paid/job) | `test_an_idempotent_call_with_a_lone_usable_endpoint_retries_it_up_to_the_total`; M2, M3 killed by examples first, not by the property |
| F1 / Gemini 2-3 | contract sentence, DINO comments in `dev.yaml` and `linux-h200.yaml`, design note rows, notes bullet, DINO docstring | grep sweep below |
| F2 | client-level SAM 3 dispatch tests | M4 (connect check always true) killed by `test_a_lost_reply_is_never_re_sent_when_the_call_is_not_idempotent` |
| F3 | stale-scope list completed | below |
| F4 | class: every await between a reserving `step()` and `finish`, and every probe await | below |
| F8 | `connect_failed` | below |
| F7 | decorator no longer sets `max_examples`; oracle fixed | `explore` ran 2000 examples (Hypothesis statistics); 40 000 random examples passed on the dispatch property (61 s) and `test_next_attempt_invariants` (22 s) |
| F5 | `_pinned`: a pinned run on a polling pool probes identity first, then sends whatever the reading says (a poll or cancel must still reach the job's service) | `test_a_pinned_run_verifies_the_identity_of_its_endpoint_before_any_send`; M9 killed |
| F11 (lock) | `SyncSdkDispatcher._probe_client` creation under a lock (async needs none: no await between check and creation) | reasoned; the SAM 3 client owns its transport |
| Gemini 4 | `assert step.kind == "send" and step.url is not None` in the generation exchange (the loop already uses `assert`) | style-matched |
| F11 (docs) | design-note S3 acceptance row now says what was built (no pooled Gemini/Claude/third-party loop to extend; editor routes refuse the list) | text |

#### Class sweep (decision 130)

- **F9, re-send bounds:** every `next_attempt` consumer (`DispatchRun._stop_reason`, `_allowed`, the pool constructor's validation call) read; clients route through one pool; no other source constant caps a retry count on this path (`grep ambiguous`, `grep max_attempts` over the five clients and the pool). Sibling forms: paid (stop), job (same endpoint, same key), non-idempotent (stop), refusals (429/503 unchanged), failed connect (unchanged).
- **F4, cancel and exception between reservation and finish:** `step()` reserves only on `send`; sites with an await or a raising call between a `send` step and the `try/finally` that calls `finish`: DINO and generation backoff sleep (fixed with `abandon`); the `remaining <= 0` path already calls `finish(..., "not_sent")`; SDK sync/async and SAM 3 have nothing between `step()` and the `try` (read: `sdk_dispatch.py` call loops, `sam3_client._post_with_dispatch`). Probe steps set `probing` in `step()`; an awaited probe cancelled before `probe_done` left it for one ttl, now `abandon_probe` frees it in the SDK sync/async dispatchers, DINO and SAM 3 (BaseException handlers, re-raise). A cancel during the send itself stays `ambiguous` by design (the body may be written), asserted by `test_async_invoke_cancelled_mid_send_records_an_ambiguous_attempt`.
- **F8, connect-class classification:** DINO catches httpx errors directly, SAM 3 reads `__cause__`, the SDK wraps. One helper now handles all three shapes. The generation job client still treats every httpx error as ambiguous (job_submission re-sends to the same endpoint with the same key either way; only a later definite 4xx is not treated as a proof): residual, safe direction.

#### Research evidence (F8)

| Question | Source | Finding | Class |
|---|---|---|---|
| Can `httpx.ConnectTimeout` follow a written request byte? | httpcore 1.0.9 `_async/connection.py:78` (`_connect(request)` runs before `AsyncHTTP11Connection` exists, `:94`), `:105-156` (`_connect`: `connect_tcp` `:124`, `start_tls` `:156`); `_backends/anyio.py:62` (`start_tls`), `:109` (`connect_tcp`), `:134` (`connect_unix_socket`) map `TimeoutError` to `ConnectTimeout`; `_backends/sync.py:151,203,232` the same for `socket.timeout`; body-write timeouts are `WriteTimeout` (`anyio.py:44`, `sync.py:88,134`) | `ConnectTimeout` is raised only while the connection opens (TCP, unix socket, TLS handshake), before the HTTP layer writes the request; TLS can send a ClientHello but never request headers or body. `trust_env=False` in our clients (no proxy CONNECT) | source-verified |
| httpx mapping | httpx 0.28.1 `_transports/default.py:79` (`httpcore.ConnectTimeout: ConnectTimeout`), `:81` `WriteTimeout` | one-to-one | source-verified |
| SDK wrapping | openai 3.13.0 `_base_client.py:1094`, `:1717` (`raise APITimeoutError(request=request) from err`), `:1111`, `:1734` (`APIConnectionError ... from err`) | the httpx error is `__cause__`; `APITimeoutError` covers connect and read timeouts, so the cause must be read first | source-verified |

#### Checks (Windows 11, project `.venv`, `PYTHONNOUSERSITE=1`, worktree `src` first on the path and `image_correction.__file__` asserted, `test_slot`, `-n 2`, `ANTHROPIC_*` cleared; once on the final bytes)

| Check | Result |
|---|---|
| 18 changed and touched test files (dispatch, service dispatch, SDK dispatch, new SAM 3 dispatch, SAM 3, DINO, generation HTTP client, golden, config-effect gates/scan/key effect, embedding live smoke, endpoint identity/settings, evidence hash scopes, Gemini smoke, OpenAI embeddings, Qwen client) | `922 passed in 208.99s` |
| `ruff format --check` on the 12 changed `.py` | `12 files already formatted` (a first `ruff format` reformatted 4; one E501 in `test_sdk_dispatch.py` fixed by hand) |
| `ruff check` / `flake8` | `All checks passed!` / exit 0, no output |
| `mypy --platform win32` and `--platform linux` (project config, all `src`) | `Success: no issues found in 377 source files` (both) |
| `eol_check.py` on the 17 changed tracked files | `clean` |
| Hypothesis | `explore` 2000 examples honoured; 40 000-example random-seed run of both properties passed (`.tmp/s3-fix1/hunt.py`, deleted) |
| Golden pins | `test_auto_reference_off_golden` passes: the two profile edits are comments, the pins hash the parsed settings, nothing re-pinned |

#### Mutants (decision 110; scratch copy `.tmp/s3-fix1/mut` of src/tests/prompts/configs/contracts/scripts, `image_correction.__file__` asserted under it; six dispatch test files, `-x`, 2 workers) - 12 of 12 killed

| # | Mutant | Killed by |
|---|---|---|
| M1 | cap on ambiguous re-sends restored | `test_idempotent_pure_compute_resends_..._up_to_the_profile_total`, pool test |
| M2 | no fall-back to a tried endpoint | pool and SAM 3 lone-endpoint tests |
| M3 | fall-back only for a lone endpoint (the old merge rule) | pool and SDK many-attempt tests |
| M4 | `connect_failed` always true (Sonnet M-B) | SDK classifier case, SAM 3 lost-reply test |
| M5 | connect timeout not a failed connect | SDK classifier case, SAM 3 connect-failure test |
| M6 | SDK classifier tests the timeout before the cause | classifier case `APITimeoutError <- ConnectTimeout` |
| M7 | DINO cancelled pause keeps the reservation | `test_a_cancelled_backoff_pause_releases_the_endpoint_slot` (DINO) |
| M8 | generation cancelled pause keeps the reservation | same test name in the generation file |
| M9 | pinned run skips the identity probe | `test_a_pinned_run_verifies_the_identity_of_its_endpoint_before_any_send` |
| M10 | `abandon` leaves `in_flight` | `test_an_abandoned_attempt_releases_its_slot_and_records_no_outcome` |
| M11 | paid class may be re-sent | `test_a_call_that_is_not_idempotent_stops_...`, paid pool test |
| M12 | async probe cancel keeps `probing` | `test_an_async_cancelled_probe_frees_the_probe_slot` |

#### Configuration audit: rows changed

| Value | Config path / validation | Profile value | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| ambiguous re-sends of an idempotent call | `dispatch.max_endpoint_attempts` (`StrictInt`, `ge=1`, no ceiling; unchanged) | DINO and job client keep today's totals; no profile needed a value change | DINO 502/504 and lost replies retry to 4 and end at 4 (`max_attempts=4`); SDK/SAM 3/pool tests with totals 3, 4, 5; `next_attempt` totals 2, 4, 9 | `test_endpoint_settings` zero, bool, float, removed `max_attempts` (unchanged, passes) | configurable |
| class rules in `next_attempt` | none (code) | n/a | n/a | `next_attempt` refuses `idempotent` for paid/job (existing parametrised refusals) | `safety-bound`: paid and non-idempotent calls never repeat work that may have run; job submission goes back only to its endpoint with its key |
| `connect_failed` cases | none (code) | n/a | n/a | n/a | `protocol-bound`: httpx/httpcore exception classes (source cited above) |
| `Sam3ExternalClientConfig` with no `dispatch` builds a pool with literal 1.0/1/`ordered` | tool or direct-construction path only; profile-driven callers always pass the block | n/a | n/a | n/a | `test-only` (never consulted: one endpoint, one attempt, no readings); residual from review F11 |

No retained literal in the changed path is a `defect`.

#### Stale hash scopes (U11), completed (F3)

Computed by `.tmp/s3-fix1/scopes.py` (imports every implementation-file tuple and reads the literal names of the function-body lists; deleted) against the S3 changed modules plus this round's (`client_dispatch`, `service_dispatch`, `sdk_dispatch`, `sam3_client`, `dino_identity_client`, `generation_http_client`):

- **The five top scopes of the S3 report** (hence `GLOBAL_EDIT`): `flux2_private_http`, `gemini_reference_smoke`, `served` (`MICRO_BATCH`, `CAPACITY_ONE`, `GLOBAL_EDIT`), `qwen21.HTTP`. Their lists contain `config.py`, `qwen_client`, `sam3_client`, `openai_embeddings`, `knowledge_runtime`, `vlm_selection`, `requirement_runtime`, `correction_production`, `image_generation_client` and the six dispatch modules, so this round's edits to `client_dispatch`, `service_dispatch`, `sdk_dispatch` and `sam3_client` change their hashes again.
- **Missed in the S3 report, now listed:** `gemini_smoke._implementation_sha256` (`config.py`); `embedding_live_smoke._IMPLEMENTATION_FILES` (`config.py`, `knowledge_runtime.py`); `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`, `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`, `qwen21_qualification.BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES` (each lists `image_generation_client.py`, changed by S3 for the by-name refusal).
- **No hit:** `editor_smoke`, `flux2_smoke`, `reviewed_placement` (checked), `flux2_reference_smoke` (own file only).
- Requalify list = every recorded report bound to a scope above (Images Edit capacity-one and micro-batch, Qwen HTTP and Qwen base/service, FLUX HTTP and FLUX service concurrency, Gemini reference smoke, Gemini editor smoke, editor concurrency smoke, `embedding-live-smoke-v3`) plus every artifact that binds the YAML bytes or `config_sha256` of the 36 profiles. Runtime hash checks refuse stale reports (fail-closed); no old evidence is reused.

#### Residual (not fixed, with reason)

- **F10** (baseline = first identified endpoint, evidence names `endpoints[0]`): Q4 default, residual. Per-response checks (embedding identity header, VLM `expected_model`) stay fail-closed, so no wrong result; fix would be to anchor the baseline to `endpoints[0]` (waits on a down replica) or record the baseline endpoint in the evidence.
- **Found by the F9 sweep, not changed (outside this round, not a retry count):** `GenerationHttpClientSettings` (`generation_http_client.py:200-205`) still carries source ceilings `le=` on `connect_timeout_seconds` (120), `read_timeout_seconds` (600), `request_deadline_seconds` (3600), `retry_backoff_seconds` (60), `max_receipt_bytes` and `max_image_bytes` (268 435 456). They predate S3 (job-client settings are not new in S3) and are unclassified in the S3 audit; decision 315 reads "timeout ... never capped by `le=`", so the PM should classify each as `protocol-bound` (with a reason) or schedule their removal. The sweep over the other five clients and `endpoint_settings.py` found no `le=` and no remaining `max_attempts` use except the by-name refusal.
- Generation job client treats a connect error as `ambiguous` (above); safe direction.
- Identity is read at first contact and after a failure, not on every `/ready` refresh (design-note Q5 sketch); unchanged from the S3 report.
- Ignored local profiles (`configs/claude-vlm.local.yaml`, the two `r3-concept-eval-gemma2-gpu-wt*.local.yaml`) still need the PM patch listed in the S3 report; not touched.

#### not_run

Full suite (Ubuntu CI canonical); Linux test rows; any live multi-replica, GPU, H200, network or paid run; a second `explore` run at a different seed; the 390-file regression of the S3 round (no change outside the dispatch, client and doc files named above).

#### Changed files

`src/image_correction/{service_dispatch,client_dispatch,sdk_dispatch,sam3_client,dino_identity_client,generation_http_client}.py`; tests `test_service_dispatch`, `test_client_dispatch`, `test_sdk_dispatch`, `test_dino_identity_client`, `test_generation_http_client` and new `test_sam3_client_dispatch.py`; `contracts/README.md`, `configs/dev.yaml` and `configs/linux-h200.yaml` (comments only), `docs/note/R3-service-scaling-design.md`, `implementation-notes.md`, this file.

#### Handoff

- **Current status:** S3 polish round 1 built and verified on Windows, uncommitted; scratch `.tmp/s3-fix1` removed, no process left running, no Git writes.
- **What was already done:** everything above; docs updated once.
- **What the next agent must do:** review the delta (the `_allowed` rule, `abandon`/`abandon_probe`, `_pinned`, `connect_failed` and the two cancel sites); the PM commits, migrates the three ignored profiles, dispatches Ubuntu CI and decides the requalify list.
- **What must not be repeated:** the 922-test run, the 12 mutants and the 40 000-example hunt, unless the bytes of the files listed under "Changed files" change.

### S3 fix round 2 (Sonnet 5.5; fix round 2 of 3, decisions 112, 130, 315, 336; R-254, R-255; work uncommitted on top of polish round 1)

**Step 0:** the brief fixes the scope (D1-D4 from `## Delta review (polish round 1)`) and the finish line (focused tests, lint, mutants B2/B3 plus own D1 mutants); no open question, so I built without stopping. **Configuration impact:** none (no key, default or literal added; `connect_failed` classes are `protocol-bound` transport classes). No Git write, network, GPU or paid call; `.secrets/` untouched.

| Finding | Fix | Evidence |
|---|---|---|
| D1 (P2) | `client_dispatch.connect_failed` accepts the `httpx` and `httpx2` `ConnectError`/`ConnectTimeout` (directly or as `__cause__`); `test_sdk_dispatch` builds every failure with the real `openai` client over a scripted transport | probe `s3-fix2/probe_sdk.py`: real sync and async SDK clients, both families, `ConnectError`/`ConnectTimeout` -> `not_sent`; `ReadTimeout`, `WriteTimeout`, `PoolTimeout`, `ReadError`, `RemoteProtocolError` -> `ambiguous`; C1-C5 killed |
| D2 (P3) | default-suite tests `test_an_idempotent_re_send_waits_for_an_untried_endpoint_instead_of_going_back` (A saturated, B ambiguous once: sends `[B]`, never re-sent to B, ends `unknown_outcome`), `..._goes_to_the_untried_endpoint_once_it_has_room`, `..._goes_back_to_a_tried_endpoint_only_after_all_were_tried`; `drive` gained `after_send`; the duplicate `len(sends) <= attempts` assert removed | B2 killed by the first |
| D3 (P3) | `test_a_cancelled_probe_frees_the_probe_slot_without_judging_the_endpoint` in the SAM 3 and DINO files (no `probing`, no cooldown, `in_flight == 0`) | B3 and B3b killed |
| D4 (P3) | `contracts/README.md`, `implementation-notes.md` and the design note section 5 row now say: VLM, embedding, SAM 3 and DINO clients classify a connect error or connect timeout `not_sent`; the generation job client keeps every transport error `ambiguous`; pool, write and read timeouts and resets stay `ambiguous` | grep: no remaining "always `not_sent`" or "every client" |

**Correction to the polish-round-1 research row "SDK wrapping":** the wrapped error is an `httpx2` class, not an `httpx` one; the mutants M4-M6 of that round proved the helper, not the SDK.

#### Research evidence (D1; installed source, nothing run beyond the probe)

| Question | Source | Finding | Class |
|---|---|---|---|
| Which classes does the OpenAI SDK raise? | openai 3.13.0 `_base_client.py:37` (`import httpx2`), `_exceptions.py:6`, `_base_client.py:863` (`_DefaultHttpxClient(httpx2.Client)`); `:1081-1094` and `:1717` (`except timeout_exceptions()` -> `APITimeoutError ... from err`), `:1098-1111` and `:1721-1734` (`except Exception` -> `APIConnectionError ... from err`) | the SDK wraps whatever the transport raises; with its own client that is `httpx2` | source-verified + probe |
| Does it accept a legacy `httpx` client? | `_httpx2.py:97-99` (`timeout_exceptions()` adds `httpx.TimeoutException` when `httpx` is in `sys.modules`), `_base_client.py:603` (legacy-client branch) | yes; a legacy client's errors reach `__cause__` as `httpx` classes (probe: `APIConnectionError`/`APITimeoutError` with an `httpx` cause) | source-verified + probe |
| Are `httpx` and `httpx2` classes related? | `httpx2` 2.12.0 `_exceptions.py:151,198` define their own `ConnectTimeout`, `ConnectError`; reviewer's probe `httpx is httpx2` false | no shared base | source-verified |
| Can `httpx2` raise a connect class after a request byte? | httpx2 `_transports/default.py:76-81` (maps `httpcore2.ConnectTimeout`/`ConnectError` one to one); httpcore2 2.12.0 `_async/connection.py:74` (`_connect` runs before `AsyncHTTP11Connection` exists, `:87`), `:98-140` (`connect_tcp` `:117`, `start_tls` `:140`); `_backends/anyio.py:57-67` (`start_tls`), `:100-113` (`connect_tcp`), `:127-138` (unix), `sync.py:144-152,184-200,214-227`, `trio.py` the same; grep: no other `raise ConnectError`/`ConnectTimeout` site in httpx2, httpcore2, openai or anthropic. `http11.py:209` comment mentions "ConnectError" but the code raises `RemoteProtocolError` | connect classes appear only while the connection opens; write/read timeouts are `WriteTimeout`/`ReadTimeout` | source-verified |
| Anthropic? | anthropic 1.12.1 `_base_client.py:39` imports `httpx2` | it is reached only through `claude_client` (own transport, not behind `connect_failed`); `connect_failed` callers are `sdk_dispatch`, `sam3_client`, `dino_identity_client` (grep) | source-verified |

#### Class sweep (decision 130, sibling library family)

- **src:** every `httpx.<Error>` test in `src` read; the ones on an SDK error path are only `connect_failed`. Other sites catch errors of their own `httpx` clients (SAM 3 and DINO transports, probes, `ocr_vlm_reader`, `vlm_gateway`, qualification and smoke readers) or test SDK classes (`APITimeoutError`, `APIStatusError`); `claude_client` already uses `httpx2`. The probe clients in `sdk_dispatch` are our own `httpx` clients (caught as `httpx.HTTPError`), correct.
- **tests:** `test_sdk_dispatch` was the only file building SDK causes from `httpx`; `status_error`, `connect_failure`, `lost_reply` now come from the real SDK (also status errors, whose response is an `httpx2.Response`). The `replicas` fixture replaced `httpx.Client` with a lambda, which breaks the SDK's `isinstance(client, httpx.Client)`; it now subclasses. Other tests assert SDK classes only.
- **Not classified `not_sent` (safe direction):** `PoolTimeout`, `ProxyError` (`trust_env=False`), `WriteError`: all `ambiguous`; pinned by the parametrized tests.

#### Checks (Windows 11, project `.venv`, `PYTHONNOUSERSITE=1`, worktree `src` on `PYTHONPATH` and `-o pythonpath`, `image_correction.__file__` asserted under the worktree, `test_slot`, `-n 2`, no `ANTHROPIC_*` in the environment; once on the final bytes)

| Check | Result |
|---|---|
| 4 changed test files + `test_service_dispatch`, `test_evidence_hash_scopes`, `test_generation_http_client`, `test_sam3_client`, `test_qwen_client`, `test_openai_embeddings` | `652 passed in 158.50s` (the four changed files alone: `205 passed in 13.85s`) |
| `ruff format --check` (5 changed `.py`) | `5 files already formatted` |
| `ruff check` / `flake8` | `All checks passed!` / exit 0, no output |
| `mypy --platform win32` / `--platform linux` (project config) | `Success: no issues found in 377 source files` (both) |
| `eol_check.py` on the 8 changed files | `eol_check: clean` |

#### Mutants (decision 110; scratch copy `.tmp/s3-fix2/mut`, origin asserted under it, the four focused files, `-x`, 2 workers; baseline `205 passed`) - 8 of 8 killed

| # | Mutant | Killed by |
|---|---|---|
| B2 | `others or slots` -> `slots` | `test_an_idempotent_re_send_waits_for_an_untried_endpoint_instead_of_going_back` |
| B3 | SAM 3 `_probe` without `abandon_probe` | SAM 3 `test_a_cancelled_probe_frees_...` |
| B3b | DINO `_probe` without `abandon_probe` | DINO `test_a_cancelled_probe_frees_...` |
| C1 | `connect_failed` tests `httpx` classes only (the pre-fix code) | `test_only_a_connect_error_..._failed_to_connect[...httpx2]`, SDK real-client `ConnectError` case |
| C2 | a direct `httpx2` error is not accepted as the cause | the `httpx2` direct case |
| C3 | `httpx2` classes only | the `httpx` cases (also SAM 3/DINO) |
| C4 | `httpx2.ConnectTimeout` dropped | `ConnectTimeout-httpx2` case, `test_a_connect_timeout_moves_on_even_when_the_call_is_not_idempotent` |
| C5 | every `httpx2` timeout counts as a failed connect | `ReadTimeout-False-httpx2` and the SDK `ReadTimeout` case |

#### Configuration audit: rows changed

None: no new or changed key, default or source constant. The retained literal in the changed path, the `connect_failed` class tuple, is `protocol-bound` (transport exception classes; the rule that only the connect classes prove "not sent" is `safety-bound`).

#### Changed files

`src/image_correction/client_dispatch.py`; tests `test_sdk_dispatch`, `test_client_dispatch`, `test_sam3_client_dispatch`, `test_dino_identity_client`; docs `contracts/README.md`, `implementation-notes.md`, `docs/note/R3-service-scaling-design.md`, this file. The module hash scopes need no change (`client_dispatch` was already in the S3 scopes; `test_evidence_hash_scopes` passed).

#### not_run

Full suite (Ubuntu CI canonical); Linux test rows; a second `explore` Hypothesis run (the D2 scenario is now an example test); any live, GPU, network or paid run; a real socket refusal (the transports are scripted).

#### Handoff

- **Current status:** D1-D4 fixed and verified on Windows, uncommitted; scratch `.tmp/s3-fix2` removed, nothing left running, no Git writes.
- **What was already done:** everything above; docs corrected once.
- **What the next agent must do:** re-review the delta (`connect_failed`, the rewritten SDK test helpers, the three new pool tests, the two cancelled-probe tests, the three doc sentences); the PM commits.
- **What must not be repeated:** the 652-test run and the 8 mutants, unless the bytes of the files under "Changed files" change.

### S5 integration with S3 (Sonnet 5.5; decisions 112, 130, 315, 416(4-5); R-254, R-255; work uncommitted and unstaged on top of the PM's `git merge --no-commit r3-batch-20261011`)

**Step 0 (deviation, stated):** the PM brief is the plan (named conflicts, named integration, two named P3s, named evidence), so I built without stopping for approval, as in B2 and S5 fix round 1; the footer asks for Step 0 unless the brief says `trivial`, which it does not. **Another deviation:** one tracked source edit (the P3-2 / `_FAULT_REASONS` block in `vlm_backend.py`) was applied by a script under `.tmp/s5-int/` instead of the Edit tool (footer rule 15); the text was asserted exact-once and every later edit went through Edit. No Git write, network, GPU or paid call; `.secrets/` untouched.

#### Conflicts (3) and profiles

| File | Resolution |
|---|---|
| `src/image_correction/config.py` (`VisionSettings`) | both kept: `deployment_mode` has S5's `attached`; `endpoints` / `dispatch` are S3's; `base_url` is only S3's read-only property (S5's field and default are gone). **Decision (pending user review):** `max_endpoints` is 1 for `managed_local` and `attached` (a gateway is one process), none for `external` |
| `tasks/R3_SERVICE_RESOURCES_TASK.md` | both appended sections kept (Batch 11 S5 and Batch 10 S3 reports, S5 fix round 1, the S3 merge / polish / fix-round-2 sections), no marker left |
| `tests/unit/test_auto_reference_off_golden.py` | nine pins recomputed from the merged settings with the test's own procedure (`runtime_config_sha256(load_runtime_settings(profile, ROOT))`, script deleted): dev `46e2ef89`, linux-h200 `cf9aaf80`, correction `feb70d7b`, klein-9b `c06ad55f`, klein `ee14c0d9`, r1-c06 `0d275998`, r1-gemini `d74eb060`, r1-private `afb6db58`, r1-white-mug `1617b7ce`; attribution comment names the S2-chain pins and the batch-with-S3 pins (743ea0a0, 75328334, f2069e17, bd6d215d, f93cf24f, 2eaf47a4, 108ca591, b629117f, 40bcb9dc) |
| auto-merged profiles | a key sweep over `configs/**/*.yaml` found 25 profiles with a `vision:` block; 23 carried both `backend` and `endpoints`/`dispatch`; the two S5 attached examples (`vlm-attached-vllm`, `-sglang`) still had `base_url` and no `dispatch` (they were written before S3) and were refused at load. Fixed with the S3 shape (`endpoints: [{url}]`, `dispatch` as `vlm.example.yaml`: `least_loaded`, `none`, not idempotent, 5 / 15 / 10 s, 1 attempt); re-sweep: `25 profiles 0 bad`. The three ignored local profiles stay the PM patch of the S3 report |

#### Integration with S3 dispatch (the S5 report's "For S3" item)

| Code (wire) | Client reading before | Now |
|---|---|---|
| `service_starting` (503 + `Retry-After`) | already `refused_before_start` with the advice | unchanged by code, locked by tests through the real gateway: the pool waits at least the advice (7 s), never past the call's deadline (3 s deadline: one attempt, clock stops at the deadline, backend never reached), and a second attempt succeeds once the gateway is ready. Same for `upstream_unavailable` |
| `backend_identity_mismatch`, 503 (before any work, no `Retry-After`) | `refused_before_start`, a lone endpoint was re-sent up to the profile total, a pooled one after the default cooldown | `refused_before_start` **and** `DispatchRun.finish(..., exclude_for_call=True)`: the endpoint is excluded for the rest of the call; a lone endpoint stops with the gateway's own error after one send and no wait; a pooled call moves to another endpoint |
| `backend_identity_mismatch`, 502 (on a backend answer) | `ambiguous`; an idempotent call could return to the same endpoint | `ambiguous` **and** excluded for the call: an idempotent call goes to another endpoint, a call that is not idempotent stops (work may have run), a lone endpoint is never re-sent |
| `invalid_upstream_response` 502 (control) | `ambiguous` | unchanged: an idempotent lone endpoint still retries to the profile total |
| drain outcome `stopped_resident` (exit 5) | no client reads it | still none: grep of `src`, `scripts`, `tools` finds no consumer of a drain exit status or of `closed` as a release. Tests through the real pool show the gateway reads `closed`, `loaded: true`, not accepting, is never sent to, and a lone one answers 503 `service_draining` with `Retry-After`. S6 must treat only exit status 0 as a release (contract and deployment doc say so) |

Code: `client_dispatch.DispatchRun.finish(..., *, exclude_for_call=False)` with `_excluded_urls` (per call, not per pool; `_allowed` filters it, so it also stops a pinned run and a `resend_same_endpoint` class; `excluded_for_call` lists it); `sdk_dispatch.is_backend_mismatch` (502/503 `APIStatusError` whose parsed body has `code == backend_identity_mismatch`; both dispatchers pass it); `BACKEND_MISMATCH_CODE` moved from `service_signal_front.py` to `service_signals.py` (a client must not import a server module; `vlm_backend` and the front import it from there). Known limit: openai 3.13.0 puts `body["error"]` (or the document itself when it has no `error` key) into `error.body`, so a top-level `{"code": "backend_identity_mismatch"}` reads like the gateway shape; harmless for the gateway's own answers.

#### S5 delta P3s

- **P3-1.** `vlm_runtime.attached_freshness_seconds(poll, probe)` (`poll + 2 x ATTACHED_PROBES_PER_CYCLE x probe`, the constant moved from `vlm_backend.PROBES_PER_CYCLE`, both the spec and the profile read it); `VisionSettings._validate_attached` refuses a pair whose window is not finite (probe 1e308: 8 x 1e308 is `inf`). Sibling form found by the sweep: a finite window above `threading.TIMEOUT_MAX` raised `OverflowError` in `Thread.join` (in `stop`) and `Event.wait` (in the poller), now capped there (`protocol-bound`, a platform limit; the user's value is unchanged). The wait-limit cap is a runtime guard, not a new refusal (it would make profile validity depend on the OS).
- **P3-2.** One rule, in `vlm_backend.py` (above `_FAULT_REASONS`) and the docs: an HTTP 200 whose body the pinned protocol refuses (another alias, another or unreadable release, an unreadable model list, an oversize body, i.e. identity, version and protocol reasons) is a configuration fault, operator-visible exactly like the F2 mismatch (fixed fault code, no `Retry-After`, `service_ready_fault`, one WARNING per episode, `backend.reason` names which); a non-200 status or a transport failure on any route is transient (`backend_unhealthy`, chat code `upstream_unavailable` with `Retry-After`, no fault code, no log). So a single non-200 from the version route reads `backend_unhealthy` (was `backend_version_mismatch`), and a permanently malformed models route is a fault (was a silent `backend_protocol_error`). Sibling forms probed: oversize body, non-JSON body and a truncated body on the version route (fault, as the models route); `/health`, models and metrics non-200 (transient, unchanged); the catch-all in `poll_once` keeps `backend_protocol_error` and is now a fault too (a parser or transport surprise outside HTTP errors). **Residual:** a route that permanently answers non-200 stays transient and shows only in the keyed `backend.reason`; telling it from a long outage needs a threshold, which would be a new profile value and is not added.

#### Configuration impact and audit

Impact: no new key and no new default. Changed validators: `vision.endpoints` for `attached` (one entry, like managed), `vision.readiness_*` (derived window finite). Two example profiles gained the S3 keys (not golden-pinned; golden and effect tests green).

| Row | Value | Config key | Override test | Refusal test | Profile | Result |
|---|---|---|---|---|---|---|
| attached endpoint list | exactly 1 | `vision.endpoints` | both attached examples load with one entry (`test_the_attached_examples_load_with_the_declared_identity`) | two entries refused ("accepts 1 endpoint", matrix row); non-loopback and loopback-HTTPS rows now set through `endpoints` | both attached examples | pass |
| attached dispatch block | S3 keys required | `vision.dispatch` | S3 `test_endpoint_settings` (per section) | missing block refused at load (`require_explicit_profile`; the examples failed before the fix) | both attached examples, 25-profile key sweep | pass |
| readiness window | finite | `readiness_poll_interval_seconds`, `readiness_probe_timeout_seconds` | `test_a_huge_but_finite_freshness_window_is_a_profile_choice` (probe 1e300), 11.0 / 120.0 existing | `test_a_readiness_pair_whose_freshness_window_is_not_finite_is_refused` (4 pairs x 2 kinds), existing inf / nan / 0 rows | examples | pass |
| poller wait / join | capped at the platform wait limit | none (code) | `test_a_finite_but_huge_wait_does_not_overflow_the_platform_wait_limit` (3 pairs) | n/a | n/a | pass |
| classification | fault vs transient | none (code) | `test_only_a_200_answer_the_protocol_refuses_carries_the_fixed_fault_code` (9 rows x 2 kinds), gateway test with the `protocol` fault, version-route 404 transient test | n/a | n/a | pass |

Retained literals in the changed path: `ATTACHED_PROBES_PER_CYCLE` 4 `protocol-bound`; the factor 2 in the window `protocol-bound`; `_MISMATCH_STATUSES` {502, 503} `protocol-bound` (the gateway's statuses for the code); `BACKEND_MISMATCH_CODE` `protocol-bound`; `threading.TIMEOUT_MAX` cap `protocol-bound` (platform); the rule that a mismatch excludes the endpoint for the call `safety-bound`; test ports and hosts `test-only`. No `defect` in the briefed path.

#### Checks (Windows 11, project `.venv`, worktree `src` on `PYTHONPATH` and `-o pythonpath`, import origin asserted, `ANTHROPIC_*` cleared, `test_slot`, `-n 2`)

| Check | Result |
|---|---|
| 30 changed and touched files (the new `test_vlm_backend_dispatch`, VLM backend config / protocol / gateway, client / SDK / service dispatch, service signals / front / drain, endpoint settings / identity, SAM 3 dispatch, `test_auto_reference_off_golden`, `test_image_generation_fix_round`, `test_r3_gpu_runbook_profiles`, `test_wp12_service_profiles`, `test_wp12_vlm`, `test_config_r1_edges`, `test_evidence_hash_scopes`, `test_b3_tls_qualifier`, `test_config`, config effect gates / scan / key effect, `test_qwen_service`, VLM runtime / selection, signals config, B3 cluster smoke) | first run `7 failed, 2672 passed, 3 skipped in 542.33s`; the 7 were stale expectations of my own changes, fixed: two protocol-class rows of the old rule, two config rows that set `base_url` beside `endpoints` (the S3 alias is refused), my own wrong expectation that a `paid` call may go to another endpoint after `not_sent` (it re-sends to the same endpoint only), and the SDK top-level `code` shape (limit above) |
| the five changed test files re-run on the final bytes (`test_vlm_backend_dispatch`, `_config`, `_protocol`, `test_client_dispatch`, `test_sdk_dispatch`) | `609 passed in 10.81s`; Hypothesis `explore` profile on the dispatch property (now with per-call exclusions): `1 passed` |
| `ruff check` / `ruff format --check` / `flake8` (14 changed `.py`) | `All checks passed!` / `14 files already formatted` / exit 0 |
| `mypy --platform win32` and `--platform linux` (project config) | `Success: no issues found in 378 source files` (both) |
| `eol_check.py` (21 changed files) | `eol_check: clean`; marker grep over `src tests configs contracts docs` and both task files: none |

**Mutants** (scratch copy `.tmp/s5-int/mut` of `src tests prompts configs contracts scripts tasks`, origin asserted under it, six focused files, baseline `840 passed`, `-x -n 2`): 7 of 7 killed. M1 `_MISMATCH_STATUSES` without 502; M2 sync dispatcher never excludes; M3 `_allowed` ignores `_excluded_urls`; M4 a non-200 version route reads `backend_version_mismatch` again; M5 `backend_protocol_error` not a fault; M6 finite-window check disabled; M7 join not capped at `TIMEOUT_MAX`. Not mutated: the async dispatcher's own `exclude_for_call` line (covered by `test_the_async_dispatcher_excludes_the_endpoint_the_same_way`, not mutation-run).

**Stale hash scopes:** `config.py`, `client_dispatch.py`, `sdk_dispatch.py`, `vlm_backend.py`, `vlm_runtime.py`, `service_signals.py`, `service_signal_front.py` changed again, so the S3 and S5 requalify lists stand (the five top scopes plus the extras listed in the S3 polish round); `test_evidence_hash_scopes` (import-closure equality) passes. The nine golden pins above and the YAML bytes of the two attached examples are the only pinned values that moved.

**`not_run`:** full suite and Ubuntu CI (workflow rule 111); Linux test rows; live vLLM / SGLang, GPU, network or paid call; a real socket (the gateway is reached through in-process transports, the backend behind it is a scripted double reconstructed from the pinned sources); the ignored local profiles; an S6 reader of the drain exit status (absent).

**Changed files:** `src/image_correction/{client_dispatch,sdk_dispatch,service_signals,service_signal_front,vlm_backend,vlm_runtime,config}.py`; `configs/services/vlm-attached-{vllm,sglang}.example.yaml`; tests `test_vlm_backend_dispatch` (new), `test_client_dispatch`, `test_sdk_dispatch`, `test_vlm_backend_{config,protocol,gateway}`, `test_auto_reference_off_golden`; docs `contracts/README.md`, `docs/deployment.md`, `docs/note/R3-s5-backend-protocols.md`, `implementation-notes.md`, this file. Nothing is staged by me; `config.py` and the two other conflict files stay `UU` until the PM stages them. Scratch `.tmp/s5-int/` removed; nothing left running.

#### Handoff

- **Current status:** merge conflicts resolved, S5 integrated with S3 dispatch, P3-1 and P3-2 fixed, all checks above green; uncommitted, unstaged.
- **What was already done:** everything above; docs updated once.
- **What the next agent must do:** the PM stages (`config.py`, the task file and the golden test are the conflicted ones) and commits the merge; dispatch Ubuntu CI; decide the per-call vs per-pool exclusion (below) and the two attached-gateway decisions (one endpoint, protocol error as a fault); review the delta (`exclude_for_call`, `is_backend_mismatch`, `_FAULT_REASONS`, the window check) if wanted.
- **What must not be repeated:** the 2,682-test run and the 7 mutants, unless the bytes of the files under "Changed files" change.
- **Decisions pending user review (PM may change):** (1) the exclusion is per call, not per pool (the pool cools an unready endpoint through its `/ready` poll); (2) an attached gateway takes exactly one endpoint; (3) `backend_protocol_error` joins the operator-visible faults (the chat and `/ready` code stays `backend_identity_mismatch`, `backend.reason` names the cause).

### S6 build (steps 2 and 4) (2026-10-17, Sonnet 5.5; decisions 315, 371, 373, 418; R-254, R-255, R-261; work uncommitted and unstaged on top of the PM's merge)

**Result.** Steps 2 and 4 are built and CPU-tested; nothing is staged by me.

- **Conflicts.** `service_signal_front.py` (`SignalCounters` keeps S6's `load` and S5's `release_proof_none`) and this file (S6 sections, then S5 fix round 1) resolved by keeping both sides; the auto-merged profiles were all checked. The attached S5 backend counters (`vlm_backend.py:679`) pass no `load` and set `release_proof_none=True`, so an attached gateway's cold start stays `null` (unmeasured), as intended.
- **Step 2 (decision 418).** `ScalingSettings.workload_class|min_replicas|idle_period_seconds` with `validate_scale_to_zero_choice` (together-or-none in memory; `latency_gated` needs `min_replicas >= 1` naming the three keys; `min_replicas <= max_replicas`; `min_replicas: 0` needs `idle_period_seconds >= 1`; strict ints, no ceiling), a loader gate that refuses a missing or `null` key, a detector row, and all 50 committed profiles (the 27 under `configs/services/` incl. both S5 attached profiles, the rest under `configs/` and `configs/evaluation/`) at `latency_gated` / 1 / 300 with the unmeasured label. The two attached profiles say the backend is resident and external and `min_replicas` counts the gateway only; `configs/README.md` says so too and tells a user how to pick each value. The overlay `configs/overlays/concept-retrieval.example.yaml` is a fragment and untouched. The host files `configs/hosts/*.example.yaml` (incl. `gpu-host-attached-vlm*.example.yaml`) have **no `scaling` block** (they list member profiles), so there was nothing to add; recorded in `configs/README.md`.
- **Step 4.** `service_demand.py` (`DemandGauge`, closed set `sam3|vlm|embedding|dino|generation`, `PROCESS_DEMAND`), `EndpointPool(service=, demand=)`, `DispatchRun` registers on a `probe`/`wait` step and leaves on `send`, `stop`, `abandon_probe`, `close`, a raising step, or its deadline; the two SDK dispatchers, the SAM 3, DINO and generation clients call `run.close()` when a pause is cancelled; every production pool names its service; `SignalFront(demand=)` exports `service_demand_waiting{service="<target>"}` and `signals.demand_waiting`, and only `correction_jobs_api.py` passes the gauge.
- **Harness.** Exit 0 is the only release; exit 5 raises reason `stopped_resident` and the report cycle becomes `{status: "stopped_resident", reason: "stopped_resident"}` with no timings, `complete: false`, run ends; other non-zero codes stay `exit_status_nonzero`. (As built, an attached gateway never reached this branch: zero counted cold starts raised `measurement_missing` before the drain. Corrected in `### S6 fix round 1`, F2: a service that counted none is drained, not killed, and its exit is read.)
- **Fallout fixed.** Nine golden pins recomputed with the test's own procedure (`runtime_config_sha256(load_runtime_settings(profile))`; old/new in the attribution comment at `test_auto_reference_off_golden.py`: dev 46e2ef89 -> 9affdec1, linux-h200 cf9aaf80 -> fc07dad8, correction feb70d7b -> 51ca0193, klein-9b c06ad55f -> bf12d906, klein ee14c0d9 -> d09bf156, r1-c06 0d275998 -> f53e032f, r1-gemini d74eb060 -> a1709e0d, r1-private afb6db58 -> bda3fdcd, r1-white-mug 1617b7ce -> eaaecfbb); `service_cold_start.py` and `service_demand.py` added to the four top evidence manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`); the harness service-info read and the probe-file read moved to `loads_bounded` (two BOUNDED rows in `tests/fixtures/r3_depth_inventory.json`, no open parser); `test_store_instance.py` pins the new `scaling` key set.

**Checks (Windows 11, project `.venv`, `PYTHONPATH` = worktree `src` with the import origin asserted, `ANTHROPIC_*` cleared, via `test_slot`, `-n 2`).**

| Run | Result |
|---|---|
| First run of the named profile-reading set (`test_auto_reference_off_golden`, `test_image_generation_fix_round`, `test_r3_gpu_runbook_profiles`, `test_r3_precision_a2_fix1`, `test_wp12_service_profiles`, `test_config_r1_edges`, `test_evidence_hash_scopes`, `test_b3_tls_qualifier`, `test_json_depth`, config-effect detector tests, `test_signals_config`) | 790 passed, 28 failed (9 golden pins, 18 evidence scopes, 1 depth inventory): the fallout fixed above |
| `test_evidence_hash_scopes` after the manifests | 93 passed |
| All touched tests once (dispatch, clients, signal front, drain, cold start, harness, probes, S5 backend, golden, depth, detector, profiles, new files; 30 files) | 2,414 passed, 4 skipped (Windows or privilege), 1 failed: `test_store_instance` pinned the old `scaling` key set |
| After that fix and removing a redundant `_end_demand` call from `abandon` (a waiting run holds no open send) | `test_service_demand`, `test_store_instance`, `test_client_dispatch`, `test_sdk_dispatch`: 229 passed, 2 skipped |
| Ruff check / `ruff format --check` / flake8 on the 24 changed files | `All checks passed!` / `24 files already formatted` / clean |
| mypy (project gate, `src/image_correction`) win32 and linux | `Success: no issues found in 382 source files` on both |

Mutants (9, scratch copy `.tmp/s6/mut`, `PYTHONPATH` = the copy, import origin asserted, focused tests, an unmutated control passed 34 tests first; an earlier batch whose control failed on a missing test support file was discarded): A `min_replicas < 1` -> `< 0` KILLED; B zero replicas with `idle < 1` -> `< 0` KILLED; C `min > max` -> `> max + 1` KILLED; D a `probe` step not counted KILLED (after adding `test_a_call_still_probing_for_an_endpoint_counts_as_waiting`); E prune `>=` -> `>` KILLED; F exit 5 not recognised KILLED; G `stopped_resident` status -> `failed` KILLED; H `close()` a no-op KILLED; I front ignores the gauge KILLED. Nine of nine killed.

**Configuration audit.**

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Workload class | `scaling.workload_class` | `Literal["latency_gated","batch"]`; loader refuses a missing or `null` key; all three keys together in memory | all 50 profiles `latency_gated` | `test_a_batch_profile_with_zero_replicas_and_an_idle_period_loads_and_is_honoured`, `test_the_loader_honours_a_batch_profile_written_to_yaml` / `test_an_invalid_or_inconsistent_value_is_refused[burst]`, `test_the_loader_refuses_a_profile_missing_a_key` | configurable |
| Minimum replicas (processes, never weights) | `scaling.min_replicas` | `StrictInt >= 0`; `latency_gated` needs `>= 1`; `<= max_replicas` | all 50 profiles `1` | `test_each_choice_is_selectable_without_a_source_ceiling`, `test_a_replicable_profile_accepts_two_latency_gated_replicas` / `test_a_latency_gated_profile_with_zero_replicas_is_refused_naming_the_keys`, `-1`, `True`, `"1"`, `1.0`, `min > max`, missing, `null` | configurable |
| Idle period | `scaling.idle_period_seconds` | `StrictInt >= 0`; `min_replicas: 0` needs `>= 1`; no ceiling | all 50 profiles `300` (unmeasured, inert while `min == max`) | `idle_period_seconds` 45, 90, 2,592,000 in the override tests / `-1`, `True`, `"300"`, `1.5`, `0` with zero replicas, missing, `null`; Hypothesis `test_property_a_scaling_block_loads_only_when_consistent` | configurable |
| Attached VLM `min_replicas` meaning | comment in `vlm-attached-vllm|sglang.example.yaml`, `configs/README.md`, `ScalingSettings` docstring | n/a (semantics) | both attached profiles | `test_an_attached_vlm_profile_says_min_replicas_counts_the_gateway_only` | n/a |
| Demand-gauge service names | `DemandService` (fix round 1, F5: `sam3-segmentation|qwen-vlm-gateway|managed-embedding|dino|local-editor`, the targets' own front labels; built as `sam3|vlm|embedding|dino|generation`) | closed set; unknown name refused when the pool is built | every production pool names one | `test_the_service_set_is_closed_and_a_typo_is_refused`; no user value | protocol-bound (label values) |
| Which process exports the gauge | `SignalContext.front(demand=)` | explicit argument; default exports nothing | `correction_jobs_api.py` only | `test_only_the_correction_process_passes_the_process_gauge`, `test_a_front_without_a_gauge_exports_no_demand`, `test_metrics_and_service_info_export_the_waiting_demand_by_target_service` | safety-bound (a service exports only what it owns) |
| Waiting-call lifetime | the call's own deadline | registration pruned at the deadline; computed, never negative | n/a | `test_a_call_whose_caller_vanished_is_dropped_at_its_deadline`, Hypothesis `test_property_the_count_equals_the_live_registrations_and_is_never_negative` | safety-bound |
| Harness exit mapping | `DRAIN_STOPPED_RESIDENT_EXIT_STATUS` (5), `0` | only 0 releases; 5 -> `stopped_resident`; others fail | n/a | `test_an_attached_gateways_stopped_resident_exit_is_no_release_and_no_sample`, `test_the_report_names_stopped_resident_and_never_a_measured_cold_start` / `test_every_other_nonzero_exit_stays_a_plain_failure` | protocol-bound (S2 exit codes) |
| Retained parser limits in the changed path | `_MAX_INFO_BYTES` 262,144; `MAX_PROBE_DOCUMENT_BYTES` 262,144; `MAX_REQUEST_JSON_DEPTH` | refused above the limit; depth-bounded decode | n/a | harness and probe refusal tests (part 1/1b); depth inventory test | protocol-bound (parser) |
| Defects | none found | | | | none |

**`not_run`:** full suite and Ubuntu CI (workflow rule 111); Linux test rows; the real `SystemRuntime` (process, HTTP, `nvidia-smi`) and every live cold-start or scale-to-zero run on the 8 GB profile and the H200; any GPU, network or paid call; mypy of the `tests/` tree (not part of the project gate; it reports 6 errors, 3 in the older `tests/config_factories.py` and 3 in `test_cold_start_harness.py` lines 252, 651, 652 from part 1b, none from this build).

**Ignored local profiles that still lack the three keys (not edited, the PM or user adds them):** `configs/claude-vlm.local.yaml`; `configs/evaluation/r3-concept-eval-gemma2-gpu-wt.local.yaml`, `...-wt2.local.yaml`, `r3-ocr-o4-paddle-ocr.local.yaml`, `r3-ocr-o4-paddle-spotting.local.yaml`, `r3-ocr-o4-surya.local.yaml`, `r3-ocr-o4-vlm.local.yaml` (they live in the canonical checkout, not in this worktree). Add under `scaling:` the same three lines as `configs/dev.yaml`.

**Changed files:** `src/image_correction/{config,service_demand (new),client_dispatch,endpoint_settings,sdk_dispatch,sam3_client,dino_identity_client,generation_http_client,openai_embeddings,qwen_client,service_signal_front,correction_jobs_api,cold_start_harness,cold_start_probe,flux2_private_http,gemini_reference_smoke,images_edit_served_evidence,qwen21_qualification}.py`; the 50 profiles; tests `test_scaling_scale_to_zero_choice` (new), `test_service_demand` (new), `test_cold_start_harness`, `test_auto_reference_off_golden`, `test_store_instance`, `support/config_effect_allowlist.py`, `fixtures/r3_depth_inventory.json`; docs `configs/README.md`, `contracts/README.md`, `docs/gpu-execution.md`, `docs/note/R3-service-scaling-design.md`, `tests/CPU_GPU_TEST_PLAN.md`, `implementation-notes.md`, this file. `service_signal_front.py` and this file stay `UU` until the PM stages them; scratch `.tmp/s6/` removed; nothing left running.

#### Handoff

- **Current status:** merge conflicts resolved, steps 2 and 4 built, the harness treats only exit 0 as a release, all checks above green; uncommitted, unstaged.
- **What was already done:** parts 1 and 1b (recorder, wiring, harness, probes, owned deadlines) plus this build; docs updated once.
- **What the next agent must do:** the PM stages the two `UU` files and commits; dispatch Ubuntu CI; add the three keys to the ignored local profiles above; the live 8 GB and H200 harness runs stay for a GPU round; review the delta if wanted (`service_demand.py`, `DispatchRun._note_demand`, `validate_scale_to_zero_choice`, the exit-5 branch).
- **What must not be repeated:** the 2,414-test run and the 9 mutants, unless the files under "Changed files" change.
- **Decisions pending user review (PM may change):** (1) the gauge label is the target service (fix round 1: spelled like the target's own front label, `service="sam3-segmentation"`), not the publishing process like the other gauges; (2) the five-name closed set covers the pooled clients only (editor routes and Images Generations keep `base_url`, no pool); (3) one process-wide gauge, exported only where a composition passes it (correction); (4) `min_replicas: 0` needs `idle_period_seconds >= 1` and `latency_gated` is refused at zero in the model validator, not only by the loader; (5) a `stopped_resident` cycle ends the run (an attached gateway always exits 5); (6) the host files carry no scaling keys.

### S6 fix round 1

Sonnet 5.5 implementer, fresh session, head `e8d5bbe7` (S6 `bef377e2` plus the review commit), work uncommitted, no Git write. Decisions 112, 130, 315, 336 (round 1 of 3), 418; R-254, R-255. Reviews: Sonnet `tasks/R3_SERVICE_RESOURCES_S6_REVIEW.md` (F1, F2 P2; F3-F5 P3), Gemini `.tmp/agy-work/svcres-s6-rev/REVIEW.md` (1 P2; 2-4 P3).

**Step 0 (the PM brief lists every finding, so the plan is the brief, as in S5 fix round 1):** no blocking unknown. Plan: fix the whole deduplicated list in one attempt, each as a bug class with a recorded sweep; finish line: changed tests, the four named suites and the touched client suites green through `test_slot`; ruff, format, flake8, mypy win32 and linux clean; both surviving mutants dead plus own mutants; scratch deleted.

**Research evidence.**

| Question | Source | Finding used | Label |
|---|---|---|---|
| Which HTTP libraries exist here and is a transport timeout a `TimeoutError`? | installed `.venv`: `httpx` 0.28.1 (`requirements.txt:8`), `httpx2` 2.12.0 (installed with `openai==3.13.0`, `requirements.txt:18`; comment `client_dispatch.py:80`); probe run in this session | `issubclass(httpx.TimeoutException, TimeoutError)` is `False`; the MRO is `TimeoutException > TransportError > RequestError > HTTPError > Exception`; `httpx2.TimeoutException` exists and shares no class with `httpx`'s | experiment |
| Which one does the harness use? | `cold_start_harness.py` `SystemRuntime._client` (`import httpx`) | `httpx`; `httpx2` is the openai/Claude stack, classified defensively because the `Runtime` protocol is substitutable | code inspection |
| What closes a Windows or Linux owned child? | `sam3_process_ownership.py:339` (`WindowsJob.close`, closes the job handle; `KILL_ON_JOB_CLOSE`), `:465` (`WindowsOwnedProcess.close`: terminates a running tree, reaps, closes the process handle); `linux_process_ownership.py:739` (`LinuxOwnedProcess.close`: refuses before verified reaping, closes pipes and the control socket) | `_JobChild.close` closes the process then the job (both attempted); `_LinuxChild.close` closes the owner | code inspection |
| What does an attached gateway publish? | `vlm_backend.py:679-691` (no `load`, `release_proof_none=True`); `service_cold_start.py` `ColdStartRecorder.open` (`load is None` returns no ticket) | zero counted cold starts and a `null` figure, which is what the new double reproduces | code inspection |

**Result: all P2 and P3 items fixed in one attempt.**

| # | Class | Fix | Sibling sweep |
|---|---|---|---|
| Sonnet F1 (P2) | production wiring and release-on-cancel untested | New `tests/unit/test_service_demand_clients.py` (9 tests): a parametrized test builds each of the five production clients through its public constructor (SAM 3 with and without a dispatch block, DINO, Images Generations, embedding, VLM) with a recorder on `EndpointPool.__init__` and asserts the pool's `_service` and that it feeds `PROCESS_DEMAND`; one cancelled-pause test each for SAM 3 (sync), DINO and generation (async) asserting the count is 1 during the pause and 0 after, so `run.close()` must run. M1 and M2 re-run: both killed (below) | all five `run.step()` callers in `src` (SAM 3, DINO, generation, `SyncSdkDispatcher`, `AsyncSdkDispatcher`) close their run on a cancelled pause and each is now tested; all six `service=` sites (grep) are in the parametrized test |
| Sonnet F2 (P2) | dead branch for its only producer | **Choice: option (a).** A service that counted zero cold starts is still drained through the keyed route, never killed, and its exit is read: 5 -> `stopped_resident`, 4 or other -> `exit_status_nonzero`, a leftover tree -> `child_not_reaped`, 0 -> `measurement_missing`. More than one counted stays `measurement_missing` before the drain. Why (a) not (b): the Step 0 ruling "an attached backend is `not_applicable`" is kept in the report as a status that says why (no timings, run ends), and the S5 rule "exit 5 is no release" is exercised on its real producer instead of a dead branch; (b) would have left the harness unable to say anything about an attached profile and deleted the branch. Tests: `ATTACHED = {total_after: 0, service_seconds: None}` (the real attached counters) in the two exit-5 tests plus four new rows (drained and not killed, exit 4, tree left, two counted). Docs corrected: `docs/gpu-execution.md` (harness paragraph), `contracts/README.md`, `implementation-notes.md` (Harness exit 5), `tests/CPU_GPU_TEST_PLAN.md`, and the S6-build "Harness" line above | every exit-code consumer in `run_cycle` (0, 4, 5, other), `measurement_missing` raisers (two counted vs zero) and the double: the old test double used `total_after=1`, a count an attached gateway cannot publish |
| Gemini 1 (P2) | transport timeout is not `TimeoutError` | `is_request_timeout(error)` accepts `TimeoutError`, `httpx.TimeoutException` and `httpx2.TimeoutException` (all four subclasses tested per family: read, connect, write, pool); used for the first request (`request_timeout`) and for the drain POST (`drain_timeout`, was `drain_refused`). `SystemRuntime.post` stays untranslated (a translation would lose the class and the cause) | grep of the harness and the probe module: the only `except TimeoutError` was `run_cycle`'s; `_reach` and `_info` catch `Exception` by design (a timed-out poll retries until the startup budget; a timed-out info read is `info_invalid`); `_end`'s `child.wait` raises `subprocess.TimeoutExpired`/owner errors, caught as `Exception`. A source-scan test pins that no bare `except TimeoutError` returns |
| Sonnet F3 (P3) | an unfinished cycle discards the finished ones | `run_harness` keeps finished cycles on `HarnessError` (as before), on any other `Exception` (`unexpected_error`) and on `KeyboardInterrupt` (`interrupted`, report field `interrupted: true`, also when the interrupt hits the pause between cycles); `main` still writes the report and returns 130 for an interrupt. `_end` no longer lets an owner error (latched Linux owner) replace the cycle's reason | every call in `run_cycle` that can raise outside `HarnessError`: spawn (typed), the two `gpu_used_mib` calls (now typed or `unexpected_error`), `child.close` (swallowed in `_release`, see Open) |
| Sonnet F4 (P3) | the byte bound only applied after buffering | Real bound: `SystemRuntime.get` streams (`client.stream`, `iter_bytes`) and stops at the first chunk that passes `_MAX_INFO_BYTES`; the inventory row reason and `call` text updated; test: a 1,000-chunk body is cut after at most 6 pulls | the probe-file read uses `ProjectPaths` + a size cap before reading (part 1b), not a network read; no other network read in the harness |
| Sonnet F5 (P3) | gauge label spelled differently from the targets' own | Convention: **the label is the target service, spelled like that target's own front label**: `sam3-segmentation`, `qwen-vlm-gateway`, `managed-embedding`, `dino`, `local-editor` (Images Generations calls an image service, whose front is `local-editor`; `sam3`/`vlm`/`embedding`/`generation` are refused as unknown). Documented in `contracts/README.md`, `docs/gpu-execution.md`, `implementation-notes.md`, the S6-build lines. Test `test_each_demand_label_is_the_label_its_target_service_publishes` pins the tuple to `endpoint_identity`'s constants and to `signals.front("<label>"` in the five publishing modules | every consumer of the old names: the five pool call sites, `test_service_demand.py` (rewritten with constants), the contract, the two notes; nothing else read the old values (grep) |
| Gemini 2 (P3) | tool output parsed outside its guard | `gpu_used_mib` parses inside its own guard: blank lines skipped; any line that is not `index, MiB` (a driver warning, `[N/A]`, 1 or 3 fields, non-ASCII) becomes the typed refusal `HarnessError("gpu_unreadable")` (new fixed reason), not `None`: an unreadable GPU must not silently downgrade `gpu_returned` to "unproven" when `nvidia-smi` is present (a missing or stuck `nvidia-smi` is still `None`, tested). Gemini proposed returning `None`; I chose the refusal because the brief asks for the typed refusal and a present-but-garbled tool is an anomaly, not an absent GPU | `hardware()` already catches `ValueError` (report-only); no other subprocess parse in the harness or probe |
| Gemini 3 (P3) | ownership handles leak across cycles | `Child` gains `close()`; `_JobChild.close` closes the process then the job (both attempted even if the first raises), `_LinuxChild.close` closes the owner; `run_cycle` calls it in a `finally` on every exit path (measured, each refusal, kill path, interrupt); a close error never changes the verdict (swallowed in `_release`, see Open) | `_spawn_windows` already closed the job on a failed spawn; `_spawn_linux` raises before any handle exists |
| Gemini 4 (P3) | test used an unexported symbol | `IMAGES_EDIT_PATH` imported from `image_correction.images_edit_endpoint` | grep of the test file for other `harness.<name>` uses: only `harness.main`, `harness._listener_block`, `harness._JobChild/_LinuxChild` (private adapters, the existing pattern for the spawn tests), `harness.subprocess` (monkeypatch target), `harness.__file__` |

**Checks** (Windows 11, project `.venv`, `PYTHONPATH` = worktree `src`, import origin asserted, `ANTHROPIC_*` cleared, `test_slot`, `-n 2`).

| Run | Result |
|---|---|
| Changed and named files in one run: `test_cold_start_harness`, `test_cold_start_probe`, `test_service_demand`, `test_service_demand_clients`, `test_json_depth`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`, `test_sam3_client`, `test_sam3_client_dispatch`, `test_dino_identity_client`, `test_generation_http_client`, `test_openai_embeddings`, `test_qwen_client`, `test_sdk_dispatch`, `test_client_dispatch`, `test_correction_signals`, `test_r3_e2e_generation_http` | 1156 passed, 1 skipped (the directory-link privilege test), 1 failed: `test_json_depth::test_closed_capability_inventory` pinned the old `call` text of the harness read |
| After updating that one inventory row: `test_json_depth` | 149 passed (the other 17 files were not re-run: no code or test changed after their run) |
| `ruff check src tests` / `ruff format --check src tests` / flake8 on the 10 changed Python files | `All checks passed!` / `1198 files already formatted` / no output |
| mypy (project gate) win32 / linux | `Success: no issues found in 382 source files` / same |

**Mutants** (scratch copy `.tmp/s6-fix1/mut`, import origin asserted under the copy, control 184 passed, focused tests; an earlier pass was discarded because `bash` from Python resolved to a different shell and ran nothing, so the exit-1 "kills" were void). Eight of eight killed, each for the intended tests:

| Mutant | Killed by |
|---|---|
| M1 (Sonnet's): `run.close()` -> `pass` in SAM 3, DINO, generation | the three cancelled-pause tests |
| M2 (Sonnet's): all five production `service=` arguments deleted | 6 wiring cases and 3 cancel tests |
| M3: `httpx2.TimeoutException` dropped from the classifier | 4 `httpx2` timeout cases |
| M4: zero counted cold starts raise `measurement_missing` before the drain (the old behaviour) | the exit-5 and zero-count tests (5) |
| M5: `_release(child)` removed | 11 close tests (every exit path, multi-cycle, interrupt) |
| M6: `except KeyboardInterrupt` -> another class | the interrupt test |
| M7: unparseable `nvidia-smi` line skipped instead of refused | 6 unparseable-output cases |
| M8: byte bound multiplied by 1,000 | the streamed-bound test |

**Configuration audit (fix-round rows).** No new profile key or flag; no deployment choice added.

| Item | Value source | Override / refusal test | Class |
|---|---|---|---|
| Demand-gauge label values | the targets' own front labels (`DemandService`) | unknown and pre-fix names refused (`test_the_service_set_is_closed_and_a_typo_is_refused`); label equals the publisher (`test_each_demand_label_is_...`) | protocol-bound (label values) |
| Interrupted exit status 130 | conventional shell status of an interrupted process | `test_an_interrupt_keeps_the_finished_cycles_...` (report) | protocol-bound |
| New fixed reasons `gpu_unreadable`, `unexpected_error`, `interrupted` | reason codes of the report | the cases above | protocol-bound |
| `_MAX_INFO_BYTES` 262,144 | unchanged; now enforced while streaming | `test_the_service_info_read_stops_at_the_byte_bound_...` | protocol-bound (parser limit) |
| Timeout classes | library classes, no value | `TRANSPORT_TIMEOUTS` x probe and drain | protocol-bound |
| Defects | none found | | none |

**Open (for the PM).**
1. `_release` swallows a close error so it cannot replace a cycle's verdict; the handle is then released by `KILL_ON_JOB_CLOSE`, the Linux guardian, or process exit. If you want a failed close to be reported (a `child_not_closed` reason or a report field), say so; it is a small addition.
2. A managed service that counts zero cold starts after a 2xx probe now ends through a drain (not a kill) and reads `measurement_missing`; before it was killed. This is a behaviour change of the F2 fix, stated because the brief did not.
3. The label rename changes the exported values (`sam3` -> `sam3-segmentation`, ...). Nothing in this repository consumes the old values and no orchestrator ships here (grep); an external scraper written against the old names would need the new ones.
4. Editor routes still have no pool, so an editor scaled to zero still gets no demand signal (pending decision 2 of the S6 build, unchanged). `local-editor` is the label the Images Generations pool reports against.

**`not_run` (reason).** Full suite and Ubuntu CI (workflow rule 111); the real `SystemRuntime` spawn, `nvidia-smi` and live HTTP (CPU-only agent; the new tests drive `SystemRuntime.get/post/gpu_used_mib` with `httpx.MockTransport` and a patched `subprocess.run`, labelled doubles); the real Windows/Linux `close()` of an owned process (doubles only; code read at the cited lines); every Linux test row; any live cold start.

**Handoff.** *Current status:* all review findings fixed, checks green, uncommitted. *Already done:* everything above. *Next agent / PM:* review the delta (`cold_start_harness.py` `run_cycle`/`_measure`/`run_harness`/`SystemRuntime.get/gpu_used_mib`, `service_demand.py`, `tests/unit/test_service_demand_clients.py`), commit, dispatch CI. *Must not be repeated:* the 18-file run and the eight mutants unless the files above change.

**Cleanup.** `.tmp/s6-fix1/` deleted at handoff; no process started by me remains.

### S6 polish

Sonnet 5.5 implementer, head `2d6d9fc2`, uncommitted, no Git write. Decisions 112, 336; R-254, R-255. Scope: delta-review D1 and D2 only (D3 accepted, unchanged). Brief-listed, so the brief is the plan.

| # | Fix | Why this one | Sweep |
|---|---|---|---|
| D1 (P3) | `SystemRuntime.get` sends `Accept-Encoding: identity` (a caller's own coding header is replaced) and returns `(status, None)` before reading one body byte if `Content-Encoding` is anything but `identity` (case-insensitive) | Repo convention for bounded reads (`wp8_live_io.py:196-200`, `concept_retrieval_client.py:107,133`, `generation_http_client.py:715`): the service-info answer is never compressed, so refusing costs nothing and the byte bound then counts decoded bytes; counting decoded bytes would still decode each chunk whole first | The only streamed read S6 added is `get` (grep of `iter_bytes`/`.stream(`/`.content` in the S6 modules: one hit). Older `iter_bytes` readers outside S6 (`sam3_client`, `vlm_*`, `editor_client`, ...) are untouched. Depth-inventory reason in `tests/fixtures/r3_depth_inventory.json` corrected; no doc states the old wording |
| D2a (P3) | New `main` tests: an interrupt in a cycle and one in the hardware query each give exit 130 plus a partial report file with `interrupted: true`; a clean run gives 0 | The `return 130` block and the report write before it were untested | `run_main_with` replaces profile, probe, runtime with labelled doubles; real `main` flag parsing, root checks and `write_report` run |
| D2b (P3) | `runtime.hardware()` moved inside the interrupt guard; an interrupt there leaves `hardware: {}` and keeps every finished cycle | Report was lost only at that last call (probe over 442 points in the review) | `test_an_interrupt_during_the_hardware_query_...` (`run_harness`) and the `main` case |

**Checks** (Windows 11, project `.venv`, `PYTHONPATH` = worktree `src`, import origin asserted, `ANTHROPIC_*` cleared, `test_slot`, `-n 2`).

| Run | Result |
|---|---|
| `test_cold_start_harness`, `test_json_depth` once | 314 passed, 1 warning (starlette deprecation) |
| After one line-wrap in the test file (format only): control in the mutant copy, same file | 165 passed |
| `ruff check src tests` / `ruff format --check src tests` / flake8 on the 2 changed Python files | `All checks passed!` / `1198 files already formatted` / no output |
| mypy (project gate) win32 / linux | `Success: no issues found in 382 source files` / same |

**Mutants** (scratch copy, import origin asserted under the copy, control 165 passed). Two of two killed:

| Mutant | Killed by |
|---|---|
| M1: content-encoding refusal in `get` replaced by `if False:` | 5 gzip/deflate/br/mixed-case cases (`..._refused_before_one_body_byte_is_read`) |
| M2: `hardware()` moved back after the guard | `test_an_interrupt_during_the_hardware_query_...` (the interrupt escapes and crashes the xdist worker) |

**Configuration audit.** No new profile key, flag or deployment choice. `identity` is the wire value of the protocol (protocol-bound); `_MAX_INFO_BYTES` is unchanged (protocol-bound parser limit). No defect.

**`not_run`.** Full suite and Ubuntu CI (rule 111); the real `SystemRuntime` HTTP (the tests use `httpx.MockTransport`, a labelled double); Linux rows; the other 16 suites of the fix round (no code they cover changed).

**Handoff.** *Status:* D1 and D2 done, checks green, uncommitted (`cold_start_harness.py`, `test_cold_start_harness.py`, `r3_depth_inventory.json`, this file). *Next:* PM verifies and commits. *Not to repeat:* the two mutants. **Cleanup:** `.tmp/s6-polish/` deleted; nothing left running.

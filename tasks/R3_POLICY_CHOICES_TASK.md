# R3-POLICY-CHOICES: policy choices fixed in source become configurable (N088 G5; phase 1: design)

## Task brief

- **Task name:** R3-POLICY-CHOICES (decisions 314(3), 315, 316(3); new requirement R-257: "policy choices are profile values at today's settings"; CLAUDE.md section 5 rule "Configurable, never clamped in source").
- **Phase:** 1 = DESIGN ONLY (no `src` code). Phase 2 implements after a Gemini pre-mortem and PM approval.
- **Responsible role:** designer `opus-policy-choices` (Claude Opus 5.5, effort high). High-risk parts: GPU/process lifecycle (warm pool), authorization (pass policy), architecture (planner chain, placement).
- **Objective (user's words):** "3 làm theo đề xuất của bạn nha" accepting the PM proposal: make (a) placements per audit, (c) the optional-unresolved-check policy, (d) the planner chain order, (e) the escalation model and (g) the budget-route backend set configurable with TODAY's values; (b) allow a warm pool but OFF by default (CLAUDE.md section 8: explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout); (f) Claude zero retries stay fixed. Plus 316(3): "cho chỉnh model nha default là haiku tương tự gemini là 3.1 flash lite nha" - the Gemini model is configurable (default Gemini 3.1 Flash Lite) in this task; the Claude model of the count route is done in R3-COUNT-ROUTES (coordinate: one shared approved-identity/price-table mechanism if possible; read that task's design in `.tmp/worktrees/r3-count-routes/tasks/R3_COUNT_ROUTES_TASK.md`, read-only).
- **Evidence to read first:** `docs/note/N088-hardcoded-choices-audit.md` (G5) and `tasks/archive/hardcode-audit-20261014/report-A.md` #5, `report-B.md` #11, #12, #16, #17, #19, #20, #21, #25, #26, #28, #29. Re-verify each file:line.
- **Design questions:**
  1. (a) `max_placements_per_audit` (`config.py:~6700`, `observation_audit.py:1231`, "safety invariant I1: no pairwise proof that two texts name different objects"): what would a value > 1 require (pairwise distinctness proof)? If not implementable now, the honest design is: the field stays, values > 1 are refused with a named "capability not implemented" error (not a disguised safety clamp), documented; or design the proof. Recommend.
  2. (b) warm pool for SAM 3 and execution (`allow_warm_pool: Literal[False]`, `idle_grace_seconds: Literal[0]`, `resource_residency`): config shape (budgets RAM/VRAM/CPU, idle timeout, approval marker), lifecycle (load, idle unload, failure/cancel/test teardown), VRAM release proof, 8 GB laptop one-heavy-model rule, interaction with the GPU lease. Default off.
  3. (c) `result_gate.py` optional unresolved check -> NEEDS_REVIEW: config `optional_check_policy: block | advisory` (default block); what "advisory" must still refuse (mandatory violations, untrusted evidence never pass).
  4. (d) planner chain (`RequirementPlannerSettings`, `config.py:~4053`, `enabled: Literal[True]`, Qwen-first, one Gemini fallback, Claude roles excluded by validator ~7440): a configurable ordered chain with today's order; budgets per member; refusal rules for cloud members (decision 236 labels).
  5. (e) escalation model + Gemini editor/planner model (`model: Literal["gemini-3.1-flash-lite-image"]`, `output_resolution`), approved identities + price table validation.
  6. (g) budget-route backend set `{"flux2_klein_native_mask","qwen_image_2_1"}` (`correction_production.py:1421-1483`, `candidate_coordinator.py:2555`): a route/backend registry or configured set with capability checks; placement-job fallback rule.
  7. Also: `CorrectionCloudBudgetSettings` items are in R3-DAY-CEILING (do not duplicate); generation widening permissions (report B #29) - list as out of scope unless trivial.
  8. Fail-closed invariants, test plan (CPU doubles; warm-pool lifecycle tests with a fake GPU allocator), migration of profiles, docs, and which items are high-risk.
- **Expected output:** a "Design" section in this file (decisions with reasons and file:line evidence, config schema sketch, invariants, tests, open questions for the user), at most about 300 lines. No code.
- **Constraints:** read-only except this file; no tests, GPU, network or paid calls; never `.secrets`; no git writes.

### Research required before code

1. Transformers/torch VRAM release semantics for an idle-unloaded SAM 3 model (installed versions; reuse `docs/gpu-execution.md` and existing notes).
2. Gemini 3.1 Flash Lite model ids the project already pins (code + notes); no network needed.

### Configuration impact

Design phase: none in code; the design lists every new/changed setting.

## Design

Designer `opus-policy-choices`, **revision 2** (2026-10-14): decisions 319 and 320 plus the Gemini pre-mortem (`tasks/R3_POLICY_CHOICES_PREMORTEM.md`, a8b97b89) folded into revision 1 (9ea4ede8). Paths are under `src/image_correction/` at `e759112b`. Labels: **code** = code inspection, **doc** = primary document or installed library source, **assumption** = verify in phase 2. Phase 2 starts only after R3-EXPLICIT-CONFIG merges (it edits `SegmentationSettings`/`ExecutionSettings`).

### User decisions (verbatim)

- **319** (`tasks/DECISIONS_INDEX.md:57`, main checkout): "R3-POLICY-CHOICES design questions (N088 G5), user answers "1. Ok nha nhưng default cho edit nhiều nha", "2. ok nha", "3. ... thêm vào như 1 optional nha", "4. ... nên implement thêm nha", "5. Tạm thui nha dùng haiku là chính nha", "6. ... có optional nha mặc định bật và flow từ generation sang editting thì default là tắt nha", "7. Có config cho cái này nha", follow-ups "1) ... nên optional", "2) test rùi cho call max là 5 lần nha", "3) có nha", "Dọn ổ đĩa thì thui nha": (1) `max_placements_per_audit` stays a profile value; values > 1 refused as not implemented for the closed grammar; several objects per edit stay the default through automatic ADD `count_reading: vlm_reading` in every profile; (2) warm pool refused with `host_lease` (shared 8 GB GPU); (3) `optional_check_policy: block | advisory` added, default block; whether an optional VIOLATED check is also advisory is a separate option, default block; (4) a Gemini primary planner member is implemented; live test at most 5 Gemini planner calls; (5) no Gemini USD table now, approval list only, Haiku stays the main cloud model; (6) generation-correction widening permissions (pose, layout, global edit, partial results) become optional settings, default off in the generation-to-editing flow (meaning of "mặc định bật" pending user confirmation); (7) Gemini and Claude transport retries configurable, default 0, every retry counted in the budget; no further disk cleanup."
- **320** (amends 319; PM message): user "count_reading nên option cho sam hoặc ko vertify nha", "option warm_pool này là cò optional chặn với ko chặn nha", "gemini tui cho ban call max 5 lần để test nha", "Câu hỏi thì tui chọn a nha". Meaning (PM): widening permissions default ON for normal editing and OFF in generation-to-editing; warm pool on a shared GPU becomes an option `refuse | allow`, default refuse, `allow` needs lease-contention release; Gemini primary live test at most 5 calls; 320(4) answer (a): `count_reading` stays unchanged; the decision-313 post-edit count route must also cover automatic ADD, wired by R3-COUNT-ROUTES (dependency only, not designed here).

### 0. Summary

| Item | Design (revision 2) | Risk |
|---|---|---|
| (a) placements | field stays (today 1), wire-bound type, > 1 refused as "not implemented"; multi-object default = `vlm_reading` everywhere (319(1)) | low |
| (b) warm pool | off by default; SAM, local editor (Q-P2 yes), execution; per-batch memory proof, slot state machine; shared GPU `refuse \| allow` with lease-contention yield (320) | **high** |
| (c) optional checks | two options: `optional_check_policy` (unverifiable), `optional_violation_policy` (violated), both default `block` | **high** |
| (d) planner chain | ordered `chain`; Gemini primary implemented (319(4)); attempts = ledger attempts incl. repairs | **high** |
| (e) models | consume `claude.approved_model_ids` (R3-COUNT-ROUTES, Q-P1 yes); Gemini approval list + reviewed table; no Gemini USD table (319(5)) | high |
| (f)+(Q-U7) retries | counted project-level retries, default 0, each a durable ledger claim before dispatch; SDK-internal retries stay 0 (rebuttal, section 6) | **high** |
| (g) backends | adapter registry, named refusal for unknown/absent backend; no profile field | medium |
| (h) widening permissions | generation flow `permissions` block default off; correction profiles default on (320) | **high** |

### 1. (a) Placements per audit

- **Evidence (code):** I1 at `observation_audit.py:1222-1231, 3726-3737`; `config.py:6732` (`ge=1, le=1`), worst case `config.py:7813-7822`; `vlm_reading` ignores the field, bounded by protocol `MAX_PLAN_KINDS = 64` (`observation_audit.py:1255, 3718-3725`).
- **Decision (319(1)):** type `StrictInt, ge=1, le=MAX_PLACEMENT_GROUPS` (wire-bound, 8); validator refuses > 1: "not implemented: the closed grammar has no pairwise distinctness proof (invariant I1); multi-kind ADD uses automatic_add count_reading vlm_reading". A proof needs lexical semantics (lexicon = keyword core, forbidden by CLAUDE.md section 10) or a model judgement (= `vlm_reading`). Runtime check `:3736` stays.
- **Multi-object default:** every committed profile with automatic ADD already states `count_reading: vlm_reading`, `multi_kind_mode: one_pass` (`configs/dev.yaml:2127-2130`, `linux-h200.yaml:1094-1097`, `services/correction.example.yaml:475-478`, both `evaluation/r3-gen-8gb*.example.yaml`). New sweep test: every committed profile with `correction.review.mode: automatic` declares `automatic_add` with those two values (`closed_grammar` stays a valid user option).
- **Profile without automatic ADD** (`automatic_add: null`, `config.py:5560-5563`; or review mode not `automatic`, `:5571`): ADD stays terminal (G02): the job goes to review and a human places objects through F4, one kind per audit (I1); several kinds need several F4 audits. Doctor states this.

### 2. (b) Warm pool

**Evidence:** pins `config.py:1479-1499, 2111-2113, 2181-2189, 5155-5167`; `resources.py:124-132, 270-278`; SAM unloads after every batch (`sam3_service.py:467-469`), slot popped under `_lifecycle_lock` (`:437-442`), lease released only after unload (`:556-573`); managed unload stops the child (`sam3_process.py:525-535`); `torch.cuda.empty_cache` frees only unoccupied cache (torch 2.14.0+cu130 `torch/cuda/memory.py:217-227`, doc); lease = OS file lock dropped at process exit, all-or-nothing polling (`gpu_lease.py:1-16, 118-150, 243-258`); idle timeout 600 s (decision 275).

**Schema** (same in `segmentation`, `editor.local[*]`, `execution`):

```yaml
resource_residency: unload_when_idle   # | warm_pool
idle_grace_seconds: 0                  # 0 iff unload_when_idle; finite > 0 iff warm_pool (decision 275: 600)
allow_warm_pool: false                 # must equal (resource_residency == warm_pool)
warm_pool: null                        # required key; block iff warm_pool
#  approval_decision: "275"            # ^[0-9]{3}[a-z]?$, must exist in DECISIONS_INDEX (tracked-profile test)
#  profile_label: "h200-warm"
#  max_resident_workers: 1             # 1..max_gpu_workers (max_cpu_workers on CPU)
#  ram_budget_bytes: 8589934592        # per resident worker process
#  vram_budget_bytes: 6442450944       # per worker per GPU; null only for device cpu
#  cpu_threads_budget: 2               # >= worker_cpu_threads
#  shared_gpu_residency: refuse        # refuse | allow; allow only with gpu_sharing.mode host_lease (320)
#  contention_poll_seconds: 1.0        # required iff allow
```

**Validators (named):** triple/block consistency (ATK-QUANT-04); `idle_grace_seconds` finite > 0, budgets > 0, no source ceiling (ATK-QUANT-03, decision 315); `external` refused; in-process adapter refused (`warm_pool_requires_process_worker`, ATK-LIFECYCLE-07); `host_lease` with `refuse` refused (`warm_pool_shared_gpu_refused`, 319(2)); `allow` without `host_lease` refused (meaningless key); `contention_poll_seconds + worker_shutdown_seconds + worker_kill_seconds < gpu_sharing.lease_timeout_seconds`.

**Slot state machine (FLAW-02 adopted):** `COLD -> LOADING -> BUSY -> WARM_IDLE(deadline, generation) -> UNLOADING -> COLD`, every transition under `_lifecycle_lock`. A WARM_IDLE slot sits in `_available_slots`; `_process_batch` pops it and sets BUSY (bumping `generation`) under the lock; the monitor moves WARM_IDLE -> UNLOADING only under the lock, only if the slot is still in `_available_slots`, the deadline passed and `generation` is unchanged, and removes it from `_available_slots` atomically; otherwise it aborts. Unload runs outside the lock through `_release_adapter` (unload, process-exit proof, then lease release).

**Lifecycle rules:** load on demand; WARM_IDLE only after a fully clean batch within budget; immediate unload on adapter error, wrong response count, validation failure, timeout, cancellation, deadline, unhealthy, close, test teardown (`_unload_all` ignores warmth). The monitor waits on a `threading.Event` (close sets it, so close never waits an idle period, ATK-FAIL-04); a monitor exception marks the service unhealthy and unloads all (ATK-FAIL-02). Real SIGINT reaches `close()` through the server's existing shutdown path; tests drive `close()` (no OS signals on Windows CI).

**Memory proof (FLAW-01 adopted):** the child reports RSS, `torch.cuda.memory_reserved()` and `torch.cuda.mem_get_info()` in its `ready` frame AND in every batch response frame (worker protocol version bump); the parent compares the post-batch report with the budgets before arming WARM_IDLE; over budget or a missing/failed report (ATK-PLAT-02: Windows `GetProcessMemoryInfo`, Linux `/proc/self/statm`, branch by OS) = unload now, `residency: warm_refused_budget` in `lifecycle_snapshot()`, logs and doctor. Mid-batch OOM is an adapter error (immediate unload). API availability in torch 2.14.0 and the per-OS calls are assumptions to verify.

**VRAM release proof:** only child-process exit (job object / waitpid) followed by lease release; `empty_cache` is never proof.

**Lease contention (`shared_gpu_residency: allow`, FLAW-05 + 320):**
1. Lease protocol `gpu-lease/2`: every waiter (warm-capable or not) holds, while inside `acquire`, an OS-locked marker `<lease_directory>/gpu-<i>.want-<label>-<pid>` with the same lock primitives (`gpu_lease.py:118-150`); it deletes the marker after acquiring or timing out. A dead waiter's lock is dropped by the OS, so the holder test-locks a marker: lockable = stale, deleted, ignored.
2. A warm holder's monitor polls markers every `contention_poll_seconds`; a live marker of another label on one of its GPUs sets its WARM_IDLE deadline to now (normal unload path). A BUSY slot never yields mid-batch; at batch end it does not re-arm warmth while a live marker exists.
3. Peers that do not write markers would starve: each service writes `<lease_directory>/protocol-<label>` = `gpu-lease/2` at start; a holder with `allow` keeps warmth only while every service of its declared host set has published it, else behaves as `unload_when_idle` and reports `warm_refused_peer_protocol` (assumption: phase 2 checks what `gpu_sharing.host_service_set`, `config.py:603`, enumerates).
4. After yielding, the holder is an ordinary waiter (writes its own marker); no holder waits while holding (unchanged all-or-nothing rule).

**`ResourceManager` (execution):** at zero leases arm a delayed stop; `acquire` cancels it under the lock and the stop callback re-checks `leases == 0` under the lock (ATK-LIFECYCLE-08); async `close()` is shielded and stops every resource even when cancelled (ATK-LIFECYCLE-09).

**Digests (ATK-BIND-05 adapted):** evidence-bound projections (`config.py:2643-2645`, `managed_service_server.py:599-601`) append warm-pool fields only when `warm_pool` is non-null, so today's evidence digests stay byte-identical (test); whole-profile hashes change with the new required key like every R3-EXPLICIT-CONFIG addition (assumption: same treatment as that task).

**Committed profiles:** all stay `unload_when_idle / 0 / false / null`.

### 3. (c) Optional checks (319(3))

- **Evidence (code):** `result_gate.py:315-335`; production freezes every item `mandatory=True` (`support_assembly.py:488-493, 1937`; `candidate_coordinator.py:2189`; ledger `requirement_ledger.py:266`), generation verifies only mandatory items (`visual_verifier.py:358-359`): no production result changes today; optional items come from evaluation cases (`evaluation_cases.py:99`) and future sources.
- **Settings** (`correction.review`, required, today `block`): `optional_check_policy: block | advisory` (optional requirement or preservation UNVERIFIABLE) and `optional_violation_policy: block | advisory` (optional requirement VIOLATED or optional preservation FAILED). `optional_violation_policy: advisory` with `optional_check_policy: block` is refused (`optional_policy_inconsistent`: a check that failed cannot weigh less than one that could not be read). FLAW-04 is the default; advisory for violations exists only as the user's opt-in (319(3)).

| Condition (everything else clean) | block / block | advisory / block | advisory / advisory |
|---|---|---|---|
| optional UNVERIFIABLE | review `optional_check_unresolved` | pass (advisory) | pass (advisory) |
| optional VIOLATED / preservation FAILED | review `optional_check_unresolved` | review `optional_requirement_violated` | pass (advisory) |
| mandatory VIOLATED/FAILED, blocking issue | NOT_COMPLETED | same | same |
| mandatory UNVERIFIABLE, verifier uncertainty, uncertain issue, any disagreement (incl. on an optional check, decision 242), untrusted verifier | review | same | same |
| execution failed/unsupported, pixel-exact evidence missing, technical not passed, visual report missing, coverage/schema problem, provenance mismatch | as today | same | same |

- **Pass record (O2):** reasons `("mandatory_checks_passed", "optional_checks_advisory")` plus the unresolved ids, never `all_automated_checks_passed`. Consumers: ranking filters on that code (`candidate_coordinator.py:988-1051`) and re-gates (`:1553, 2166-2168, 2291`); phase 2 ranks an advisory pass below a full pass and lists every `PASSED_AUTOMATED_CHECKS` reader (`correction_pipeline.py:2587`). `generation_acceptance.py:354-357` requires pass <=> `(PASS_REASON,)`; the policies are correction-only, so that invariant stays (test). Pre-mortem ATK-AUTH-04 cites `auto_references.qualify_candidate()`, which does not exist (`auto_references.py:725` only builds NEEDS_REVIEW); its invariant is adopted anyway.
- **Invariant:** the optional flag comes only from the trusted frozen registry; a verifier reply cannot change it (`_coverage_problem`, `result_gate.py:263-265`, ATK-AUTH-05).

### 4. (d) Planner chain and Gemini primary (319(4))

- **Evidence (code):** `enabled: Literal[True]` (`config.py:4056`); order implicit in `requirement_runtime.py:265-320`; exclusions `config.py:7430-7452`, `claude_settings.py:107-110`; service flow `requirement_planner.py:670-917` (window escalation before local `:674-714`, local normal/repair `:725-770`, local retry only for kind QWEN `:772-805`, escalation + one repair `:811-887` (decision 296b), fallback `:890-917`); evidence cap `PLANNER_ATTEMPT_PROTOCOL_LIMIT = 4` (`contracts.py:29-33`); every profile has `max_attempts: 4` (e.g. `configs/dev.yaml:1400`).
- **Schema:**

```yaml
requirement_planner:
  enabled: true            # StrictBool; false refused while correction, automatic ADD or generation planning needs a ledger
  max_attempts: 4          # unchanged; >= the chain's planned attempts, <= PLANNER_ATTEMPT_PROTOCOL_LIMIT
  chain:                   # ordered, 1..2 members (protocol-bound: one primary, one fallback)
    - member: local_vlm    # vlm.roles.planner
      attempts: 2          # normal + one retry (today), 1..2
    - member: gemini       # only where gemini_fallback.enabled was true
  gemini:                  # replaces gemini_fallback (model, sampling, format, tokens unchanged)
    repair_attempts: 0     # 0..1; one strict repair of a readable but untrusted Gemini reply
    transport_retries: 0   # section 6
```

- **Attempts (FLAW-03 adopted):** an attempt is one planner ledger attempt record (one logical provider call). `local_vlm` = `attempts`; `claude` primary = 1 + `planner_primary.repair_attempts`; `claude_escalation` = 1 + `escalation.repair_attempts`; `gemini` = 1 + `gemini.repair_attempts`. Load refuses `sum > max_attempts` (no member or repair may be silently unreachable). Transport retries are not planner attempts (section 6).
- **Allowed chains:** today's reachable set: `[local_vlm]`, `[local_vlm, gemini]`, `[local_vlm, claude]`, `[local_vlm, claude_escalation]`, `[claude]`, `[claude, gemini]` (ATK-ARCH-03 adapted: rev 1 "one cloud member" would have refused today's legal `[claude, gemini]`); new: `[gemini]`, `[gemini, local_vlm]`. Refused by name: duplicates; `claude_escalation` not directly after `local_vlm` (decision 236); any cloud member without `policy.allow_cloud`; `claude*` without `claude.enabled`, role/escalation switch and approved+priced model; other combinations (`chain_combination_unsupported`). Legacy switches (`gemini_fallback.enabled`, `claude.roles.planner_*.enabled`) refused by name (ATK-ARCH-05); per-provider blocks required iff their member is in the chain.
- **What Gemini primary needs (research, code):**
  1. Adapters refuse every attempt but FALLBACK (`gemini_flash_lite_planner.py:312-313`; `gemini_requirement_provider.py` `complete()`): add a construction-time `position: primary | fallback`; primary accepts NORMAL and (if configured) REPAIR, fallback stays FALLBACK only; a mismatch raises.
  2. Ledger reservation key `"{request_id}:requirement-planner-fallback"` becomes `"{request_id}:requirement-planner-{position}-{attempt}"`; each attempt reserves one PLANNER logical call (`gemini_planner_logical_call_limit`) before dispatch.
  3. `RequirementPlannerService(qwen=...)` is renamed `primary=`; the Claude-only primary repair (`_primary_repair_due`, `requirement_planner.py:624-641`) generalizes to any cloud primary; the local retry branch stays kind QWEN.
  4. Cloud boundary per request: a cloud primary runs only when `invocation.allow_cloud`; otherwise `[gemini, local_vlm]` goes straight to local (diagnostic `cloud_primary_skipped`, no attempt record) and `[gemini]` ends NEEDS_REVIEW `planner_cloud_not_permitted`. Fallback to local after Gemini uses today's `_FALLBACK_TRIGGER_OUTCOMES`.
  5. Labels/evidence: attempt records keep provider kind, model id, extraction method; job record label `cloud_planner_primary`; doctor warns that every job sends the prompt (and SOURCE when `include_source_image`) to Google.
  6. Budgets: `correction.cloud_budget.max_planner_logical_calls` is `1` (`correction_runtime.py:190`; R3-DAY-CEILING owns it): cross-validator requires it >= Gemini attempts per job.
  7. Trust: the same `_trusted` coverage rule as any ledger; schema validity never passes.
  8. Live test (319(4), 320): run-only profile, chain `[gemini]`, `gemini_planner_logical_call_limit: 5`, `repair_attempts: 0`, `transport_retries: 0`, fresh ledger under `.tmp/`; the ledger refuses a 6th dispatch before sending.
- **Migration:** a one-off script derives each profile's chain from its switches; test: same provider sequence on doubles before and after for every committed profile (ATK-ARCH-01).

### 5. (e) Model identities

- Claude: consume `claude.approved_model_ids` + price row (R3-COUNT-ROUTES design `:140, 203`; Q-P1 yes). `ClaudeEscalationSettings.model_id` -> `str` under that rule; `claude_settings.py:419-420` keeps equality with `claude.model_id`. Haiku stays the main cloud model (319(5)).
- Gemini (unchanged from rev 1): source table `GEMINI_REVIEWED_MODELS` (artifact-bound: id -> kind text/image, revision, google-genai 2.23.0, `supported_output_resolutions` image `{1024}`, max input images 14); profile `gemini.approved_models`; `editor.gemini.model`, planner `gemini.model`, `vlm_diagnostic.model`, generation Gemini model -> `str`, valid iff approved AND reviewed AND kind matches; `output_resolution` valid iff in the model's set. No USD table (319(5)); budgets are call ledgers. A changed model needs fresh capability evidence (`correction_production.py:1400-1405`, ATK-BIND-04).

### 6. Retries (319(7)) - counted, default 0

- **Evidence (doc, installed source):** anthropic 1.12.1 retries inside one SDK call on `x-should-retry`, 408, 409, 429, >= 500 (`anthropic/_base_client.py:863-893`) and on any `APIConnectionError`/`APITimeoutError` (`:898-920`), default 2 (`_constants.py:10`); these attempts are invisible to the project ledger and a timeout retry re-sends after unknown receipt. Project code pins `max_retries=0` (`claude_client.py:290-306`) and google-genai `HttpRetryOptions(attempts=1)` (`gemini_flash_lite_planner.py:412-421`; editor `gemini_editor.py:74, 172`). Gemini already has a counted mechanism: one reservation, `claim_transport_attempt` per dispatch, retry only after a durably recorded RATE_LIMITED response, ambiguous dispatch never retried (`gemini_call_ledger.py:288-310`, `gemini_requirement_provider.py:80-104`), sized by `correction.cloud_budget.max_safe_transport_attempts` (`config.py:5795`).
- **Rebuttal (SDK level):** SDK-internal retries cannot be counted before dispatch and retry ambiguous timeouts (double charge; `docs/gpu-execution.md:33`). So the SDK settings stay 0 as wire constants (safety-bound); `sdk_max_retries` is refused by name with a message naming the replacement (Q-U8).
- **Configurable, counted retries:** Claude `max_attempts_per_call: StrictInt ge=1` (1 = 0 retries, profiles 1); Gemini `transport_retries: StrictInt ge=0` per role (editor, planner, diagnostic `max_attempts_per_call`), profiles 0. They replace `max_safe_transport_attempts` (refused by name; R3-DAY-CEILING owns that block, Q-P3). The ledger's `1..3` bound (`gemini_call_ledger.py:304`) becomes `1 + configured retries`.
- **Counting:** every attempt is a durable claim before dispatch. Claude: each retry is a new `ClaudeCallLedger` reservation (`claude_call_ledger.py:292-616`, call id `<base>.r<n>`) charged to job, day, error and USD counters; budget exhausted = no retry, outcome unverified/review. Gemini: each claimed transport attempt also consumes one unit of the role's call limit, so the user's limit bounds paid dispatches.
- **Eligibility:** retry only after an explicit provider response recorded as retry-safe (Gemini RATE_LIMITED; Claude 429 or 529 with a response); never after a timeout, connection loss, other 5xx or ambiguous dispatch; backoff = `retry-after` within the call deadline. Evidence records attempt index, outcome and ledger ids.

### 7. (g) Backend registry (unchanged from rev 1)

`EDITOR_BACKEND_ADAPTERS` registry replaces `correction_production.py:1414-1496` dispatch; unknown or absent backend -> `editor_backend_adapter_missing` (fixes the hidden `getattr(..., "sdxl_inpainting")` at `:1414` and the SDXL catch-all at `:1471`, ATK-PLAT-03). Which backends run stays `candidate_policy` (`config.py:5601-5640`). `placement_fallback` is already configurable (`config.py:5372-5377`); F4 child placement keeps its approved route (safety-bound).

### 8. (h) Widening permissions (319(6), 320(a))

- **Evidence (code):** request `CorrectionPolicy` (`contracts.py:78-98`; `allow_partial_result: Literal[False]` "never delivered as success" `:95-97`); deployment `PolicySettings` (`config.py:5115-5133`); request <= deployment (`correction_runtime.py:1981-1991`); the generation handoff sets no permission (`generation_correction.py:211-217`; docstring `config.py:7140-7141`).
- **Settings:** `generation_pipeline.correction.permissions: {pose_change, layout_change, global_edit, partial_result}` required, all `false` in every profile (generation-to-editing default off); load refuses a true value whose deployment `policy.allow_*` is false. Correction profiles (normal editing): deployment `policy.allow_pose_change`, `allow_layout_change`, `allow_global_edit` and new `allow_partial_result` set `true`, plus `policy.default_request_permissions` (same four keys, each <= deployment) applied when a request omits a field; the request fields become `StrictBool | None` (None = deployment default) and the job records `permission_source: request | deployment_default` (precedent `preservation_mode_source`, `correction_pipeline.py:375-377`). Stored requests carry explicit values, so their hashes stay (assumption, test).
- **What each enables / what still decides the pass:**

| Permission | Enables | Gates that still decide (unverifiable never passes) |
|---|---|---|
| `pose_change` (requires `layout_change`) | `RESHAPE_POSE` edits (`audit_plan.py:764-770`) | placement support for the future footprint (`:766-770`) and trusted placement approval (`:771-786`); relation envelope needs pose+layout (`support_assembly.py:1285-1287`); mandatory pose requirement and identity preservation checked by the verifier |
| `layout_change` | `INTERACTION`, `RELATION`, `RESHAPE_POSE` (`audit_plan.py:787-797`) | relation envelope bound (`RELATION_ENVELOPE_FRACTION_CEILING`); preservation outside the envelope; relation requirement verified |
| `global_edit` | `GLOBAL` operation with global regions only (`audit_plan.py:798-805`) | `approved_global_regions` (`:810-813`); deployment permission (`candidate_coordinator.py:2107, 2133-2134`); affirmative global-structure check (`result_gate.py:152-213`) |
| `partial_result` | the best non-passing candidate is delivered as an artifact with `partial_result_delivered`, satisfied/missing ids | status stays NOT_COMPLETED or NEEDS_REVIEW (no new status, never PASSED); R3-E2E counts it not passed; `contracts.py:95-97` comment stays true |

- **Profiles that change (default on):** `configs/dev.yaml`, `linux-h200.yaml` (pose/layout today absent = source default false), `services/correction.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `external-vllm-omni-flux2-klein{,-9b}.example.yaml`, `evaluation/r3-gen-8gb{,-correction}.example.yaml`; recommended **unchanged** (frozen evaluation evidence): `r1-c06-three-route-evaluation`, `r1-private-flux-evaluation`, `r1-white-mug-e2e`, `r1-gemini-planner-e2e` (Q-P4). Impact: `config_sha256` changes, so reviewed jobs bound by `ReviewedExecutionRegistry` (`correction_production.py:303-305`) under the old digest are not resumable (expected); route/count qualification reports bind route identities, not policy (assumption; phase-2 test reloads every bound report).

### 9. Out of scope / coordination

R3-DAY-CEILING: `CorrectionCloudBudgetSettings` (`max_planner_logical_calls`, `max_safe_transport_attempts`), Gemini call ceilings. R3-EXPLICIT-CONFIG: explicit-profile gates (merge first). R3-COUNT-ROUTES: `claude.approved_model_ids`, count route for automatic ADD (320(4)).

### 10. Pre-mortem disposition

| Item | Disposition |
|---|---|
| FLAW-01 startup-only memory check | adopted: per-batch report (section 2) |
| FLAW-02 monitor vs acquisition | adopted: state machine + generation counter |
| FLAW-03 repair under-budget | adopted: attempts include repairs; `sum <= max_attempts` |
| FLAW-04 advisory passes VIOLATED | adopted as default; violation advisory only via the second option (319(3)) |
| FLAW-05 contention eviction | adopted: lease protocol `gpu-lease/2` (320) |
| ATK-ARCH-02 Gemini primary unsupported | superseded by 319(4): now implemented, `[gemini]` allowed |
| ATK-ARCH-03 multiple cloud members | adapted: `[claude, gemini]` is legal today; explicit allowlist instead |
| ATK-AUTH-04 | invariant adopted; cited `qualify_candidate()` does not exist |
| ATK-BIND-05 digests | adapted: projections unchanged at null; whole-profile hash changes accepted |
| ATK-FAIL-04 SIGINT | adapted: `close()`-driven test; signals via the server shutdown path |
| Catalogue count | claims 39 attacks and ATK-BIND-06; the file has 38 headings and no BIND-06 (nothing lost) |

### 11. Fail-closed invariants

I1 no closed-grammar plan with > 1 group passes. W1 no warm worker survives error/timeout/cancel/close/teardown; W2 no warm holder keeps a shared lease against a live waiter or without `allow`; W3 release = process exit + lease release; W4 every budget or report failure is visible and cold. O1 advisory never passes a mandatory, untrusted, uncertain or disagreeing result; O2 an advisory pass never carries `all_automated_checks_passed`. P1 no cloud planner call without allow_cloud (deployment and request), label, approved model and ledger reservation; P2 the chain is the only order source. R1 no paid dispatch without a prior durable claim; R2 no retry after an ambiguous outcome. M1 approved ∩ reviewed ∩ kind; M2 changed model never reuses evidence. B1 no unknown/absent backend reaches a route. G1 no generation-flow permission above deployment; G2 a partial result is never a pass.

### 12. Attempt-1 tests (pre-mortem catalogue -> tracked tests; CPU, labelled doubles)

1. Lifecycle (fake adapter factory, fake clock, fake lease, no torch): the pre-mortem's `test_sam3_warm_pool_idle_unload_race_with_new_batch`, `..._monitor_thread_terminates_on_close`, `..._unloads_immediately_on_error_or_cancel`, `test_warm_pool_worker_refused_warmth_on_budget_overrun`, `test_warm_pool_worker_unloads_if_post_batch_memory_exceeds_budget`, `test_in_process_adapter_refuses_warm_pool`, `test_resource_manager_delayed_stop_cancelled_by_acquire`, `test_async_resource_manager_close_stops_resources_on_cancel`, `test_monitor_thread_failure_marks_service_unhealthy_and_unloads`, `test_worker_startup_timeout_kills_process_and_releases_lease`, `test_platform_memory_query_fail_closed`, `test_platform_process_cleanup_semantics`, close-driven variant of `test_sigint_breaks_idle_sleep_and_reaps_children`; new: contention yield (two lease managers in one process, `gpu_lease.py:6-8`), stale marker ignored, BUSY no mid-batch yield, old-protocol peer -> cold.
2. Config: `test_config_refuses_warm_pool_with_host_lease` (under `refuse`), `test_warm_pool_keys_consistency`, `test_warm_pool_numeric_bounds`, `test_config_digest_stability_at_default_warm_pool_settings`, approval-decision lookup, non-default overrides of every new field.
3. Result gate: `test_result_gate_advisory_policy_never_bypasses_mandatory_failure`, `..._retains_verifier_disagreement`, `..._blocks_untrusted_verifier`, `test_result_gate_ignores_model_emitted_mandatory_flag`, `test_result_gate_missing_reports_fail_closed`, `test_advisory_pass_emits_distinct_reason_codes...` (against the real ranking consumer), full matrix of section 3, inconsistent-policy refusal; Hypothesis property: each policy pair differs from `block/block` only on optional-only review reasons.
4. Planner: `test_planner_chain_executes_strictly_in_configured_order`, `test_config_refuses_claude_escalation_in_invalid_slot`, `test_config_refuses_cloud_chain_member_without_allow_cloud`, `test_config_refuses_legacy_planner_switches_by_name`, `test_config_validates_chain_attempts_sum_against_max_attempts` (incl. escalation repair), `test_planner_exhaustion_returns_needs_review_structured_ledger`, duplicate refusal, `[claude, gemini]` accepted; Gemini primary: NORMAL accepted at primary and refused at fallback position, reservation keys, request without cloud -> local or review, repair call reserved, 6th call refused by the ledger.
5. Models: `test_gemini_model_id_must_be_both_approved_and_reviewed`, `test_gemini_model_kind_mismatch_refused`, `test_gemini_editor_output_resolution_validated_against_model`, `test_model_change_invalidates_stale_capability_evidence`.
6. Retries: SDK settings stay 0 on the built clients; retry after recorded 429/RATE_LIMITED consumes a new claim/unit; no retry after timeout or connection loss; budget exhausted -> no dispatch.
7. Placement: `test_max_placements_per_audit_above_1_refused_with_capability_error`, `test_runtime_observation_audit_refuses_multiple_placement_groups`, automatic-ADD profile sweep.
8. Backends: `test_unknown_backend_refuses_without_sdxl_fallback`, absent backend refusal, dispatch unchanged.
9. Permissions: each permission gate (pose needs layout, envelope, global regions), generation flag above deployment refused, request default fill + `permission_source`, partial result never PASSED, stored request hash unchanged.
10. Mutants (decision 110, about 10): monitor generation check, disarm on pop, post-batch budget compare, contention yield, advisory reason removal, violation policy split, chain attempt sum, Gemini position check, retry eligibility, generation permission ceiling.
11. GPU smoke (opt-in, `tests/CPU_GPU_TEST_PLAN.md`): warm SAM VRAM before load / warm / after idle unload; `not_run` without GPU.

### 13. Migration and docs

Profiles: `warm_pool: null`; `optional_check_policy: block`, `optional_violation_policy: block`; `chain` + `gemini` block (legacy switches removed); `gemini.approved_models`; `transport_retries: 0` / `max_attempts_per_call: 1`; generation `permissions` all false; correction profiles per section 8. Docs once at acceptance: `docs/gpu-execution.md` (warm pool, lease protocol 2), `configs/README.md`, `docs/verification.md`, N067 7.1, N068 S9/P10, N088 G5, README tables; R-257 row (PM).

### 14. Literal audit preview

| Literal | Class | Reason |
|---|---|---|
| `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` | safety-bound | I1 false-pass prevention, capability message |
| `MAX_PLACEMENT_GROUPS`, `MAX_PLAN_KINDS`, `PLANNER_ATTEMPT_PROTOCOL_LIMIT`, chain length 2, `gpu-lease/2` | protocol-bound | wire/evidence/lock protocol |
| SDK `max_retries=0`, `HttpRetryOptions(attempts=1)` | safety-bound | SDK retries are uncountable and retry ambiguous timeouts |
| `GEMINI_REVIEWED_MODELS`, `EDITOR_BACKEND_ADAPTERS` | artifact-/protocol-bound | reviewed adapter identities |
| every other value in sections 1-8 | configurable | profile values at today's numbers |

### 15. Open questions

- **Q-U8 (user):** SDK-internal retries stay 0 (they retry timeouts invisibly, risk double charge); the configurable retries are the counted project-level ones (section 6). Accept? (recommended)
- **Q-U9 (user):** "default on" for normal editing = deployment permission on AND omitted request fields default on (`default_request_permissions`), section 8. Or only the deployment permission on, requests still opt in?
- **Q-P3 (PM):** R3-DAY-CEILING retires `max_safe_transport_attempts` in favour of per-role `transport_retries` and allows `max_planner_logical_calls >= 2` for a Gemini primary with repair.
- **Q-P4 (PM):** keep the four `r1-*` evaluation profiles unchanged (frozen evidence)?

### 16. Research evidence

| Question | Source | Finding | Label |
|---|---|---|---|
| `empty_cache` | torch 2.14.0+cu130 `torch/cuda/memory.py:217-229` | frees unoccupied cache only | doc |
| CUDA context after unload | - | persists until process exit | assumption |
| Anthropic SDK retries | anthropic 1.12.1 `_base_client.py:863-920, 1155-1192`, `_constants.py:10` | retries 408/409/429/5xx, connection and timeout errors, default 2 | doc |
| google-genai retries | `gemini_flash_lite_planner.py:412-421` comment (google-genai 2.23.0 `retry_args`) | `attempts=1` = no retry | code (secondhand doc) |
| Gemini counted attempts | `gemini_call_ledger.py:288-310`, `gemini_requirement_provider.py:27-104` | per-dispatch durable claim, RATE_LIMITED only | code |
| Gemini primary blockers | `gemini_flash_lite_planner.py:312-313`, `requirement_planner.py:378-400, 624-641, 772-781` | FALLBACK-only adapters, Claude-only primary repair | code |
| Lease semantics | `gpu_lease.py:1-16, 118-150, 243-258` | OS lock dropped at exit; conflicts across opens in one process | code |
| Flash Lite Image 1K only | R3-EXPLICIT-CONFIG research Q1 (Google doc) | 1K only | secondary |
| RSS / CUDA memory APIs | - | per-OS calls, `memory_reserved`, `mem_get_info` | assumption |

Handoff: design revision 2, design only. Current status: decisions 319 and 320 and all pre-mortem flaws folded in. Done: sections 0-16. Next agent: PM review (high-risk sections 2, 3, 4, 6, 8), answers to Q-U8/Q-U9 and Q-P3/Q-P4, then phase 2 after R3-EXPLICIT-CONFIG merges. Do not repeat: the file:line verification (rev 1 and here). `not_run`: all tests (design phase).

### PM resolutions (revision 2, 2026-10-14; user away)

- **Q-U8 (PM decision pending user review):** accept the rebuttal. SDK built-in retries stay 0 (installed anthropic 1.12.1 retries invisibly to the ledger, which can double-charge); the user's "Có config cho cái này nha" is met by counted, ledger-recorded retries that are configurable (default 0).
- **Q-U9 (PM decision pending user review):** "default on" switches on the deployment permission only; a request that leaves a permission out does not get it filled in (no widening by omission; CLAUDE.md section 10).
- **Q-P3:** this task's phase 2 owns retiring `max_safe_transport_attempts` and the per-job planner call allowance for a Gemini primary with repair, after R3-DAY-CEILING merges (no scope added to R3-DAY-CEILING's review).
- **Q-P4:** keep the four `r1-*` evaluation profiles frozen (evidence digests).

- **Decision 321 (user, supersedes the Q-U8/Q-U9 PM defaults):** Q-U8: `sdk_max_retries` becomes configurable too (default 0); a value above 0 makes the ledger reserve the worst case (1 + retries calls) per logical call before sending, so invisible SDK retries can never over-spend; design this in phase 2. Q-U9 confirmed: the profile permits a widening permission, the request must still ask for it. 8 editing profile digest changes accepted.

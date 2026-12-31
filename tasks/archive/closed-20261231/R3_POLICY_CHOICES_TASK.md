> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Phase 2 implementation log (attempt 1, `sonnet-policy-choices`)

Scratch: `.tmp/policy/` (runner `t.sh`, `addkeys.py`); delete before handoff. Slices follow the design order; each is tested before the next.

### Slice 1 (a) - DONE
- `config.py`: `PLACEMENT_GROUPS_IMPLEMENTED = 1` (safety-bound I1), `PLACEMENT_GROUPS_WIRE_BOUND = 8` (protocol-bound); `max_placements_per_audit: ge=1, le=8` and validator `placement_groups_are_implemented` refuses > 1 as "not implemented". Comment in `observation_audit.py` updated.
- Tests: `test_fix282_bounds.py` (capability error, wire bound, Hypothesis, constants equal), `test_automatic_add_config.py` (sweep: every automatic-review profile uses `vlm_reading` + `one_pass`).

### Slice 2 (c) - DONE
- `result_gate.py`: `OptionalCheckPolicy(unverifiable, violated)`, `BLOCK_OPTIONAL_CHECKS` (safety-bound fail-closed default for constructors), required `ResultGateInput.optional_policy`, `FULL_PASS_REASONS` / `ADVISORY_PASS_REASONS` / `OPTIONAL_VIOLATED_REASON`, `FinalResultDecision.advisory_check_ids` (omitted when empty; validator: pass = exactly full or advisory reasons).
- `config.py`: required `correction.review.optional_check_policy` / `optional_violation_policy` (+ `optional_policy_inconsistent` refusal); all 12 profiles (incl. r1-*, keys only) state `block`/`block`.
- Plumbing: `CorrectionPipeline(optional_policy=)`, `ReviewedCorrectionComposer(optional_policy=)`, `optional_check_policy_from(settings)` used by the Gemini and OpenAI-Images routes. Coordinator re-gate stays all-mandatory/block (an advisory pass never re-gates equal: fail closed, documented in code).
- Tests: `tests/unit/test_optional_check_policy.py` (57), existing gate tests updated.
- Golden digests of 9 profiles change (repin at the end).

### Slice 3 (g) - DONE
- `correction_production.py`: `_load_route_capabilities` dispatches through `EDITOR_BACKEND_ADAPTERS` (sdxl_inpainting, flux2_klein_native_mask, qwen_image_2_1, external); an unknown or absent `backend` refuses with `editor_backend_adapter_missing` (no SDXL fallback); post-load identity/capacity checks unchanged.
- Tests: `test_correction_production.py` (unknown/absent backend, registry coverage, per-backend routing); route tests patch `optional_check_policy_from` where their settings double is not a `RuntimeSettings`.

### Slice 4 (f) Gemini counted retries - DONE; (e) Gemini identities - NEXT
- **Dependency finding (PM decision pending user review):** R3-COUNT-ROUTES (`.tmp/worktrees/r3-count-routes`, 47f7e451, unmerged) already implements `claude.approved_model_ids`, `claude.sdk_max_retries: StrictInt >= 0` with `ClaudeUsdCall.attempts = 1 + retries` and ledger worst-case reservation (`claude_settings.py:387-498`, `claude_call_ledger.py`). It is NOT duplicated here (guaranteed merge conflicts). Claude `max_attempts_per_call` stays `Literal[1]` (decision 321 made `sdk_max_retries` the Claude retry knob). So the Claude half of (e) and of retries is DELIVERED BY R3-COUNT-ROUTES; the PM merges it; remaining Claude work here: none.
- Done in src: `gemini_call_ledger.py` (paid-dispatch UNITS = reservations + extra claimed attempts; reserve/reserve_batch/claim retry refuse with `GeminiBudgetExhaustedError` when over the role limit; claim bound no longer 1..3); `config.py` (`GeminiEditorSettings.transport_retries`, `GeminiPlannerFallbackSettings.transport_retries`, `VlmDiagnosticSettings.transport_retries` + `max_attempts_per_call == 1 + retries`, all StrictInt >= 0; `CorrectionCloudBudgetSettings.max_safe_transport_attempts` RETIRED and refused by name); `gemini_editor.py`, `candidate_coordinator.py`, `gemini_correction_route.py`, `requirement_runtime.py`, `gemini_requirement_provider.py`, probes (derive `1 + transport_retries`), `vlm_diagnostic.py` (`_claim_rate_limit_retry` loop after a recorded 429). 12 profiles: `max_safe_transport_attempts` line removed (today 3 in 8 profiles, 1 in 2; all profiles state `transport_retries: 0`: PM to confirm "default 0" (319(7)) over the old 3).
- Tests: existing suites repaired and green (ledger, editor, generator, reference_smoke, correction_route, candidate_coordinator, requirement_provider, vlm_diagnostic[_config], config_r1_edges); new `tests/unit/test_gemini_counted_retries.py` (unit per retry, role-limit refusal without dispatch, no retry after timeout, per-call bound, Hypothesis units<=limit, retired key refused) and 6 diagnostic retry tests in `test_vlm_diagnostic.py` (429 then ok, bound, zero retries, 500/504/timeout never retried, paid cap blocks retry). Digest goldens (`test_auto_reference_*`) repinned at the end. Slice 4 retries: DONE.
- Remaining: model identities (Gemini approved ∩ reviewed), then slices (h), (d), (b), goldens repin, lint/mypy/mutants, handoff.

### Slice 5 (e) Gemini identities - DONE (code + tests); Slice 6 (h) permissions - IN PROGRESS
- (e): new leaf `gemini_models.py` (`GEMINI_REVIEWED_MODELS`, `require_reviewed_gemini_model`, `require_output_resolution`); top-level `gemini.approved_models` (`GeminiSettings`, optional field like `claude`, standalone optional section for correction+editor); `editor.gemini.model`/`output_resolution`, planner `gemini_fallback.model`, `vlm_diagnostic.model`, generator `model` are validated `str`/`int` (reviewed+kind at block level; approved at `RuntimeSettings.validate_gemini_model_identities`); adapters (`gemini_editor`, `gemini_flash_lite_planner`, `gemini_generator`) check reviewed+kind; smoke evidence loaders compare `report.model_id` with the configured model (M2); generator `max_transport_attempts` source cap `le=3` lifted to the ledger storage bound (decision 315). 23 profiles got `gemini.approved_models` (the models each declares). Tests: `test_gemini_model_identities.py` (10), `test_gemini_smoke.py::test_model_change_invalidates_stale_capability_evidence`. Smoke/probe modules keep `GEMINI_FLASH_LITE_*_MODEL` constants (artifact-bound: they exercise that exact model).
- (h) so far: `GenerationCorrectionPermissions` (`pose_change/layout_change/global_edit/partial_result`, all required, pose needs layout, partial_result true refused "not implemented") as `generation_pipeline.correction.permissions`; deployment `PolicySettings.allow_partial_result` (default false, true refused by name: partial delivery is NOT implemented, PM decision pending); `RuntimeSettings.validate_generation_permissions_within_deployment` (G1); `generation_correction.py` passes the three flags into `CorrectionPolicy`; profiles: `permissions` all false in dev/linux-h200/r3-gen-8gb{,-correction}; deployment `policy.allow_pose_change/layout/global` true in dev, linux-h200, correction.example, external-sglang, external-vllm-omni-flux2-klein{,-9b}, r3-gen-8gb{,-correction}. NOT done: no default-filling of omitted request fields (321(3): the request must ask; `default_request_permissions` of rev 2 is dropped by 321(3)); tests for the above (config factories need `permissions`), partial-result delivery (not built; refused).
- (h) tests: `test_generation_correction_config.py`, `test_generation_correction_adapter.py::test_the_request_asks_only_for_the_permissions_the_profile_states`, factories carry `permissions`. Slice 5 and 6 (config/plumbing): DONE.

### Slice 7 (d) Planner chain and Gemini primary - DONE (PM decision pending user review on the form)
- Done: `requirement_planner.chain` (required, 1..2 members `local_vlm{attempts 1..2}` | `gemini` | `claude` | `claude_escalation`; allowlist `PLANNER_CHAIN_COMBINATIONS` = the six reachable orders + `[gemini]`, `[gemini, local_vlm]`; duplicates and other orders refused `chain_combination_unsupported`); `gemini_fallback.repair_attempts` (0..1, implemented for a Gemini primary only, refused elsewhere by name); `RuntimeSettings.validate_planner_chain` (chain equals the order the Claude switches give, Gemini-first excludes every Claude planner switch, cloud member needs `policy.allow_cloud`, attempts sum incl. Gemini/Claude/escalation repairs <= `max_attempts`, `correction.cloud_budget.max_planner_logical_calls` >= Gemini calls). Service: `qwen=` renamed `primary=`, new required `local_attempts` (1..2, retry branch), repair generalised to a Claude or Gemini primary, `_plan_gemini_first` (cloud boundary per request: no allow_cloud -> straight to the local member, or review `planner_cloud_not_permitted` with no attempt record; local member after Gemini only for `_FALLBACK_TRIGGER_OUTCOMES`). Adapters: required `position: primary | fallback` on `GeminiFlashLitePlannerProvider` / `GeminiLedgerPlannerProvider`; primary accepts NORMAL and REPAIR, fallback FALLBACK only; reservation key unchanged for fallback, `{request}:requirement-planner-primary-{attempt}` for primary (one PLANNER logical call per attempt). Runtime builds primary/fallback from the chain. 20 profiles carry `chain` and `gemini_fallback.repair_attempts: 0`; the Claude escalation overlay carries the chain.
- **Deviation (PM decision pending user review):** the legacy switches (`gemini_fallback.enabled`, `claude.roles.planner_*`, `claude.escalation.roles.planner`) are NOT refused by name. Refusing them would rewrite `claude_settings.py`, which R3-COUNT-ROUTES (unmerged) edits, and rename `gemini_fallback` in ~100 files. They stay as role-permission switches and the chain must agree with them (load refuses a disagreement, so the chain is the only order source in effect). The `gemini_fallback` key is not renamed to `gemini`. Also no `cloud_primary_skipped` diagnostic on a successful local run (it would change a complete ledger's content); the attempt list shows no Gemini attempt.
- Tests: `tests/unit/test_planner_chain.py` (24, incl. Hypothesis allowlist property); existing planner/Claude suites updated for `primary=`, `local_attempts`, `position=`, and chain edits where tests flip Claude switches; the 2 stale `test_generation_correction_adapter` planner tests are repaired. Live Gemini-primary test (<= 5 calls) NOT run (needs the user's key and approval).


### Slice 8 (b) Warm pool - IN PROGRESS
- **Scope cut, SUPERSEDED by Slice 10 (PM rejected it):** this slice built the SAM warm pool; Slice 10 adds the `ResourceManager` delayed stop with an execution warm choice and the VLM/embedding lease publication. `editor.local` still has no residency implementation and keeps its unload-only invariant (PM decision pending user review: no warm editor was requested).
- **Finding:** `Sam3ProcessAdapter` today is one child per micro-batch (child exits after its result), so a warm worker needs a persistent-child mode (worker protocol bump `sam3-worker-2`: `ready` and `result` frames carry a memory `report`; child loops on `run` frames until stdin EOF; parent keeps the process after a clean batch; `unload()` kills it as before).
- B1 DONE: `WarmPoolSettings`, `SegmentationSettings.{resource_residency,idle_grace_seconds,allow_warm_pool,warm_pool}` all required (the three residency keys are no longer optional invariants); validators `_validate_warm_residency`, `SegmentationSettings._validate_warm_pool` (messages `warm_pool_shared_gpu_refused`, ...); 27 profile files carry `warm_pool: null` (11 profiles got the four keys added); `tests/unit/test_warm_pool_config.py` (39 pass). `shared_gpu_residency: allow` requires `host_lease`; peers/protocol check at runtime (below).
- B4 DONE: `gpu_lease.py` protocol `gpu-lease/2` (waiter markers `gpu-<i>.want-<label>-<pid>`, `waiting_peers`, `publish_protocol`, `missing_protocol`, `GpuLeasePolicy.label`); `tests/unit/test_gpu_lease_protocol.py` (15 pass); existing lease tests green.
- B5 DONE: `sam3_worker.py` persistent loop (launch key `persistent`; `ready`, `report`, then `result`+`report` per batch until stdin EOF; protocol version unchanged, a new `report` frame kind), `sam3_worker_protocol.py` (`WorkerResidencyReport`, `parse_report`, `read_frame_or_eof`), `process_memory.py` (fail-closed RSS/CUDA facts), `Sam3ProcessConfig.persistent`, `Sam3ProcessAdapter` resident-child reuse, `residency_report()`, `releases_memory_by_process_exit`; tests `test_sam3_worker.py`, `test_sam3_process.py` (real fixture child: reuse, crash, hang, unmeasured), `test_process_memory.py`. 76+22 pass.
- B3 DONE: `sam3_service.py` `Sam3WarmPolicy` + `Sam3ServiceConfig.warm`, `_WarmSlot` entries (identity + generation) under `_lifecycle_lock`, monitor thread (Event wake, idle deadline + contention poll, non-daemon, joined by `close`), `_arm_warm`/`_warm_refusal` (release proof, own report vs RAM/VRAM/CPU/pool budgets, shared-GPU `allow` needs peer protocol + no waiter), `_evict` (process exit, then lease release), failed/cancelled batch unloads at once, monitor failure -> unhealthy + unload, `lifecycle_snapshot()['residency']`; wiring (`sam3_service_config_from_settings`, factory `persistent`, `managed_service_server` labels `sam3`/`editor` + `publish_protocol`); `tests/unit/test_sam3_warm_pool.py` (41 pass). Unknown peer set (no `host_service_set`) is a runtime refusal (`warm_refused_peer_protocol`), not a config error.
- REMAINDER of (b) was closed in Slice 10 (B2 `ResourceManager` delayed stop, VLM/embedding `gpu-lease/2`); no live GPU warm run (`not_run`).

### Slice 9 Fallout triage and final checks - DONE

- Fixed (test-side): `test_verifier_select` (`agree_planner_chain`), `test_requirement_runtime`, `test_claude_config`, `test_token_limit_config` (overlays carry only `chain`; a cap of 1 is "unreachable" with two local attempts), `test_planner_contract_v3` (message), `test_sqlite_driver` (overlay), `test_r3_gen_8gb_profile` (chain), `test_semantic_default` (dev already allows pose change), `test_missing_object_placement` (">1" is now a named "is not implemented" refusal; the schema `le` is the wire bound 8), `test_openai_images_production_and_geometry` (`optional_policy`), `test_config` (planner fallback needs the matching chain), `tests/fixtures/r3_depth_inventory.json` (`sam3_worker_protocol._read_body`). Source: `gemini_reference_smoke.load_gemini_reference_evidence` compares `model_id` after the SDK/implementation/config checks (SDK drift still reports "stale").
- Digest goldens (9 pins in `test_auto_reference_off_golden.py`) repinned with `repin_golden.py`; the four `r1-*` profiles change only by the new required keys.
- Pre-existing at HEAD (full HEAD copy run, same failures; NOT caused by this change): `test_dino_service::test_absent_block_preserves_old_serialization`, `test_b3_cluster_smoke::..._uses_schema_default[worker_startup_timeout_seconds]`, `test_b3_tls_qualifier[flux2-klein-images-edit-external_listener]`, `test_b3_correction_setup` (2 errors), `test_r3_precision_fix1::..omission..`, `test_r3_precision_a2_followup` (5), `test_relative_count_method::test_the_coordinator_default_is_the_safe_method`, `test_json_depth::test_closed_capability_inventory` (two `language_tables.py` rows).
- Broad run (208 files plus all changed/new test files, `-n 2`): 59 failed / 17935 passed / 46 skipped / 2 errors before the fixes above. Every one of the 59 + 2 is fixed (re-run green per file) or in the pre-existing list. Not re-run as one broad run after the fixes. `ruff format/check` and `flake8` clean; `mypy --platform win32` and `linux`: 285 files clean (each once). Profile sweep: the same 7 non-profile files fail legitimately.
- Mutants (scratch copy, focused tests): M1 placement gate +1, M2 chain attempt sum +1, M3 generation permission ceiling off, M4 Gemini ledger unit limit +1, M5 advisory ids dropped, M6 Gemini adapter position check off, M7 warm RAM budget x2, M8 warm contention check off, M9 `_evict` identity check off, M10 release-proof check off: 10/10 KILLED. M6 survived first (the adapter's own position check had no test); `test_the_adapter_refuses_an_attempt_its_position_does_not_issue` was added and then killed it.

### Configuration impact

Every setting below is a validated profile value at today's number, required explicitly (a missing field is refused) and present in all committed profiles (the r1-* profiles only gain required keys, values unchanged).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Placements per audit (a) | `placement_planning.max_placements_per_audit` | `ge=1, le=8`; >1 refused "not implemented" | all placement profiles: 1 | `test_fix282_bounds.py`, `test_missing_object_placement.py` (+ Hypothesis) | `PLACEMENT_GROUPS_IMPLEMENTED=1` safety-bound (I1); `PLACEMENT_GROUPS_WIRE_BOUND=8` protocol-bound |
| Warm pool residency (b) | `segmentation.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool{budgets, idle timeout, shared_gpu_residency}` | required; RAM/VRAM/CPU/pool budgets; `allow` only with `gpu_sharing.mode: host_lease` | 27 profile files: `warm_pool: null` (pool off) | `test_warm_pool_config.py` (39), `test_sam3_warm_pool.py` (41), `test_gpu_lease_protocol.py` (15), `test_sam3_process.py`, `test_sam3_worker.py` | `gpu-lease/2`, `sam3-worker-1` frames protocol-bound; the editor warm choice is refused (Slice 10 built the execution one) |
| Optional-check pass policy (c) | `correction.review.optional_check_policy / optional_violation_policy` | `block` or `advisory`; violation advisory needs check advisory | 12 profiles: block/block | `test_optional_check_policy.py` (57) | `BLOCK_OPTIONAL_CHECKS` constructor default safety-bound |
| Planner chain (d) | `requirement_planner.chain`, `gemini_fallback.repair_attempts` | 1..2 members, allowlist, agrees with Claude switches, cloud needs `allow_cloud`, attempts sum <= `max_attempts` | 20 profiles | `test_planner_chain.py` (24 + Hypothesis), `test_requirement_runtime.py` | `PLANNER_CHAIN_COMBINATIONS`, chain length 2 protocol-bound |
| Gemini model identities (e) | `gemini.approved_models`, `editor.gemini.model/output_resolution`, `gemini_fallback.model`, `vlm_diagnostic.model`, generator `model` | reviewed AND approved; evidence `model_id` must match | 23 profiles | `test_gemini_model_identities.py`, `test_gemini_smoke.py` | `GEMINI_REVIEWED_MODELS` artifact-bound |
| Counted retries (f) | `editor.gemini / gemini_fallback / vlm_diagnostic .transport_retries`, `max_attempts_per_call == 1+retries`; `max_safe_transport_attempts` retired | `StrictInt >= 0`, ledger units | all profiles 0 | `test_gemini_counted_retries.py`, `test_vlm_diagnostic.py` | SDK `max_retries=0`, `HttpRetryOptions(attempts=1)` safety-bound |
| Backend registry (g) | route `backend` resolved through `EDITOR_BACKEND_ADAPTERS` | unknown or absent refused `editor_backend_adapter_missing` | route profiles | `test_correction_production.py` | adapter table protocol-bound |
| Widening permissions (h) | `generation_pipeline.correction.permissions.*`, `policy.allow_partial_result` | within the deployment ceiling; partial result accepted (Slice 10) only with `review.mode: automatic`; the request must still ask | dev, h200, r3-gen-8gb: all false | `test_generation_correction_config.py`, `test_generation_correction_adapter.py` | none retained |

### Literal classification (changed path)

- configurable: every row above.
- protocol-bound: `PLACEMENT_GROUPS_WIRE_BOUND`, `PLANNER_CHAIN_COMBINATIONS`, `gpu-lease/2`, `sam3-worker-1`, report frame fields.
- artifact-bound: `GEMINI_REVIEWED_MODELS`, smoke `GEMINI_FLASH_LITE_*_MODEL`.
- safety-bound: `PLACEMENT_GROUPS_IMPLEMENTED`, `BLOCK_OPTIONAL_CHECKS`, SDK retries 0.
- test-only: fixtures and doubles. defect: none known.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| `empty_cache` does not release a CUDA context | torch 2.14.0 `torch/cuda/memory.py:217-229` | raw | frees unoccupied cache only; process exit is the release proof used | documented |
| RSS / CUDA facts | Linux `/proc/self/statm`, Windows `GetProcessMemoryInfo`, `torch.cuda.memory_reserved`, `mem_get_info` | code + unit tests with doubles | fail closed on any unreadable value | source-verified (no live GPU run) |
| Anthropic SDK retries | anthropic 1.12.1 `_base_client.py` | raw | retries invisibly to the ledger, so stay 0 here; the Claude knob is R3-COUNT-ROUTES | documented |
| google-genai retries | `gemini_flash_lite_planner.py:412-421` (2.23.0) | raw | `attempts=1` means no SDK retry | source-verified |
| Lease semantics | `gpu_lease.py` | raw | the OS lock is dropped at process exit | source-verified |

### Ignored `*.local.yaml` keys that become required

`correction.review.optional_check_policy` / `optional_violation_policy`; `requirement_planner.chain` and `gemini_fallback.repair_attempts`; `transport_retries` on `editor.gemini`, `gemini_fallback`, `vlm_diagnostic` (`max_attempts_per_call == 1+retries`); top-level `gemini.approved_models`; `generation_pipeline.correction.permissions`; segmentation `resource_residency`, `idle_grace_seconds`, `allow_warm_pool`, `warm_pool`. Removed and now refused: `correction.cloud_budget.max_safe_transport_attempts`. Implementation hashes changed, so served/Gemini evidence reports must be regenerated.

### Handoff

- **Current status:** slices (a)-(h) and Slice 10 (partial result, warm pool beyond SAM) implemented and tested; docs NOT updated (acceptance only). Live Gemini-primary test (<= 5 calls) and any live GPU warm run: `not_run`.
- **What was already done:** slices 1-9 above; lint and mypy once; 10 mutants killed.
- **What the next agent must do:** PM review of the "PM decision pending user review" items (Claude retries/model ids left to R3-COUNT-ROUTES; 8 profiles at `transport_retries: 0` instead of the old 3; no default-filling of request permissions; legacy planner switches kept and agreeing with the chain; partial result and warm pool now built, see Slice 10); merge R3-COUNT-ROUTES; update docs once (configs/README.md, docs/editors.md, docs/gpu-execution.md, docs/verification.md, N067/N068/N088); run the Ubuntu CI; run the user-approved live Gemini-primary test; B2 and the VLM/embedding `gpu-lease/2` publishing were built in Slice 10.
- **What must not be repeated:** triage of the pre-existing HEAD failures listed in Slice 9; the mutant set; the design verification.

## Slice 10 (PM follow-up: 321(3) partial result, 320 warm pool beyond SAM) - DONE (attempt 1, same worktree)

PM rejected both scope cuts (decision 298d: every approved feature before the GPU round). Not committed.

**1. Partial result (321(3)).** Deployment `policy.allow_partial_result` (StrictBool, needs `correction.review.mode: automatic`,
`RuntimeSettings.validate_partial_result_needs_automatic_review`) and `generation_pipeline.correction.permissions.partial_result`
(bounded by the policy) accept true; `CorrectionRuntimeSettings.allow_partial_result` refuses a request ask the deployment
did not open ("partial result permission exceeds"). `automatic_review.settle_automatic_exit` writes `partial_result` into the
AUTOMATIC_DISPOSITION record only when the stored request asked (`partial_result_requested`): `label` `partial`
(trusted verifier, at least one verified requirement) or `nothing_verified`, `verified_requirement_ids`, every
`unmet_requirement_ids` and `unmet_preservation_ids`, `passed` constant false; the job ends `completed_unverified` and
`write_disposition` refuses a partial record on a pass or a non-`completed_unverified` job. Status API `partial_result`
(absent otherwise); generation record `correction.partial_result`. Not permitted: refusal at submit. Tests:
`tests/unit/test_partial_result.py` (permitted+requested, permitted+not requested, not permitted, untrusted verifier,
never-pass, Hypothesis partition invariant, status response). PM decision pending user review: delivery rides the
automatic review mode only; only the status response (not the submit/cancel replies) carries the label.

**2. Warm pool beyond SAM (320).**
- `gpu_lease.py`: labels `VLM_LEASE_LABEL = "vlm"`, `EMBEDDING_LEASE_LABEL = "embedding"` (the host-service-set member
  kinds, so a SAM warm policy's `peer_labels` match); `leased_embedding_backend_factory` and
  `qwen_service.managed_qwen_supervisor_pool` build their manager under that label and `publish_protocol()` (`gpu-lease/2`)
  when `gpu_sharing` is set. A warm SAM with `shared_gpu_residency: allow` beside a VLM and an embedding service of its
  `host_service_set` now finds `protocol-vlm` and `protocol-embedding` and may stay resident (otherwise
  `warm_refused_peer_protocol`).
- `resources.py`: `ResourceFootprint`, `WarmBudgets` (max resident, RAM, VRAM or none, CPU threads), `ResourceManager` and
  `AsyncResourceManager` take `allow_warm_pool`, `idle_grace_seconds` and `budgets`; a warm pool needs a positive grace and
  budgets (and only then); each resource declares its footprint; at zero leases a resource that fits the budgets beside every
  running resource stays loaded and is stopped by a timer (thread timer / asyncio task, generation-checked) after the grace;
  an acquire inside the grace cancels the stop; over budget stops at once; a failed idle stop is `STOP_FAILED` (logged), refuses
  new leases, and `close`/`aclose` stops it again; close cancels timers and stops exactly once; a failed start is cleaned up.
  `residency_from_execution(execution)` builds the manager arguments from the profile.
- `config.ExecutionSettings`: `resource_residency` (`unload_when_idle | warm_pool`), `idle_grace_seconds`, `allow_warm_pool`
  and optional `warm_pool` (the SAM `WarmPoolSettings` block: approval decision, label, budgets) validated by
  `_validate_warm_residency`; SUPERSEDED by Slice 11: `allow` under `host_lease` with contention
  release is now accepted, the keys are required, and the goldens were repinned. No committed profile enables a warm pool; the
  non-default example is `tests/unit/test_warm_resources.py::_execution`.
- Tests: `test_warm_resources.py` (27: refusals, footprint, Hypothesis budget invariant, sync/async idle stop, reacquire
  cancels the stop, over budget, close once, failed idle stop, failed start, cancelled holder, profile to manager, config
  refusals); `test_gpu_lease.py` (embedding label and protocol), `test_qwen_service.py` (VLM protocol), `test_resources.py`
  unchanged refusals still pass.

**Checks (once, on the final bytes).** ruff format/check and flake8 on the 97 changed `.py` files clean (14 changed files were
reformatted); mypy win32 and linux 285 files clean. Focused regression 893 passed, 1 skipped (Linux mount table, `not_run`
locally): partial_result, warm_resources, resources, config, warm_pool_config, auto_reference_off_golden,
evidence_hash_scopes, automatic_mode, correction_runtime, fix282_policy, generation_correction_{config,adapter,stage},
wp8_evaluation, gpu_lease{,_protocol}, qwen_service, sam3_service, managed_service_server. No new evidence-manifest entry
(no new src module). Mutants (in-place, restored, focused tests): M1 resident cap `>=`, M2 grace/budget coupling dropped,
M3 late stop not invalidated, M4 async ignores the budget, M5 embedding keeps the default label, M6 VLM does not publish,
M7 resident cap lost in the profile factory, M8 execution allows a shared-GPU pool: 8/8 KILLED. Not run: live GPU warm run,
Ubuntu CI.

**Configuration audit rows (Slice 10).**

| Item | Setting | Validation | Profile | Override test | Literal class |
|---|---|---|---|---|---|
| Partial result | `policy.allow_partial_result`, `generation_pipeline.correction.permissions.partial_result`, request `policy.allow_partial_result` | needs automatic review; permission within the policy; request within the deployment | `allow_partial_result` is a required key (Slice 13 F1; committed false) | `test_partial_result.py`, `test_generation_correction_config.py` | `PARTIAL_RESULT_*` labels and schema `protocol-bound`; `passed` false `safety-bound` |
| Execution warm pool | `execution.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool{budgets}` | triple/block consistency, finite positive budgets, no source ceiling (`refuse`-only superseded by Slice 11) | off in every profile (keys required since Slice 11) | `test_warm_resources.py` (`_execution`, `residency_from_execution`) | defaults `safety-bound` (off) |
| Lease labels | `vlm`, `embedding` | `_LABEL_PATTERN` | n/a | `test_gpu_lease.py`, `test_qwen_service.py` | `protocol-bound` (host-service-set kinds) |

**Handoff.** Current status: items 1 and 2 implemented and tested; docs not updated (acceptance only: `docs/gpu-execution.md`
residency and lease-label text, `configs/README.md` execution keys, `docs/verification.md` partial result). What the next agent
must do: PM review of the "PM decision pending user review" items; update docs once; run the Ubuntu CI; no live GPU warm run
or Windows+Ubuntu dispatch yet. What must not be repeated: the focused regression and mutants above on these bytes.

## Slice 11 (PM round 2: required execution keys, execution `allow` with contention release, editor warm option) - DONE (attempt 1, same worktree)

PM accepted the partial-result scope. Three items fixed in one attempt; committed locally in the worktree (no push). Supersedes the
Slice 10 statements "keys stay optional" and "`refuse` only" for the execution block.

**Item 1: required keys (decision 315).** `ExecutionSettings.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool` and the
new `gpu_sharing` are required (only `strategy` is omittable); `LocalEditorSettings.warm_pool` is required too (editor
`resource_residency / idle_grace_seconds / allow_warm_pool` were already required, now typed `unload_when_idle | warm_pool`, int|float, bool).
Today's off values are in the 24 committed profiles (`unload_when_idle`, `0`, `false`, `null`, `null`; editor `warm_pool: null` in
`editor.local` and every `local_services` entry, also the external listeners). A missing key is refused:
`test_explicit_config_r255.py` (execution keys parametrised, strategy-only omittable, committed profiles declare off),
`test_editor_warm_config.py::test_a_missing_editor_residency_key_is_refused` and `::test_a_missing_service_entry_key_is_refused`.
Goldens repinned twice in this attempt (nine pins in item 1; the six profiles with an editor block again for `warm_pool`).

**Item 2: execution `allow` with contention release (320(2)).** `resources.py` `SharedGpu` / `SharedGpuLeases` on both managers: one host
lease is held for the configured GPUs while any pooled resource is loaded; at release the pool stays warm only if `peers_ready()` (every
peer speaks `gpu-lease/2`) and no peer waits; an idle poll (`contention_poll_seconds`) stops the resources when a peer waits (stop first,
then release the lease), a probe error yields the GPU, close releases after the stop. `gpu_lease.py` `EXECUTION_LEASE_LABEL`,
`ExecutionGpuLeases`; `host_service_set.py` `peer_lease_labels` (SAM delegates). Config: `allow` needs `gpu_sharing: host_lease` with a
host service set and poll + teardown < lease timeout; `refuse` under `host_lease`, `allow` without it and sharing without a pool are
refused. Tests: `test_warm_resources_shared_gpu.py` (contention release sync and async, refusal without `host_lease`, unknown peers),
`test_warm_resources.py`, `test_warm_pool_config.py`.

**Item 3: editor warm option (SDXL inpainting only).** Config: `LocalEditorSettings.warm_pool` + `_validate_editor_warm_pool` (shared
`_validate_worker_warm_pool` with segmentation: GPU needs a VRAM budget, pool <= workers, CPU budget >= worker threads, `host_lease`
needs `allow`, `allow` needs `host_lease`, poll + teardown < lease timeout). Child: `editor_worker.py` launch key `persistent`
(strict bool, SDXL only) and a serve loop that writes a measured residency `report` frame after each result and exits on EOF;
`editor_worker_protocol.py` `read_frame_or_eof / report_frame / parse_report`; `editor_process.py` `EditorProcessConfig.persistent`,
`_reusable_child / _keep_resident / residency_report / releases_memory_by_process_exit` (a resident child is reused only if alive and
proven; any failure, missing report or stop kills it). Service: `editor_service.py` `EditorWarmPolicy`, `_WarmSlot`, `_arm_warm`
(only after a fully validated batch; budgets, process-exit proof, peer protocol, no waiter), idle/contention monitor, `_evict`
(unload, then release the lease), `close` stops the monitor, `lifecycle_snapshot["residency"]`; the qualification service never warms.
Evidence projections include `warm_pool` (`managed_service_server.py`, `editor_concurrency_smoke.py`). Related parity fix:
`wp8_live_io` receipt parser accepts the Slice 10 `partial_result` key (a test-parity gap from Slice 10).

**Fallout found by the wide run (87 files, 4379 passed first time) and fixed.** The editor service-info `capacity` and
`lifecycle` are strict qualification wire shapes: the new `EditorServiceConfig.warm` and `lifecycle.residency` broke 44 tests
(`images_edit_qualification`, capacity-one, `b3_tls_qualifier`, `reference_generation`). Fix: `editor_service.editor_capacity_wire`
(capacity without the warm policy; used by the service, `images_edit_served_evidence` and the test fixture) and
`images_edit_qualification._check_residency` (optional `lifecycle.residency`, shape validated, never copied into evidence).
`editor_worker` keeps the original diagnostic message and gives a persistent launch its own refusal message. Tests:
`test_editor_warm_pool.py::test_the_service_info_capacity_wire_omits_the_warm_policy`,
`::test_the_qualifier_refuses_a_malformed_lifecycle_residency`, `::test_the_qualifier_accepts_the_served_lifecycle_residency`.

**Failures present at the branch base, not touched** (read, not run at HEAD: the failing code and tests are unchanged by this diff, so
`reasoned`, not `reproduced`): `test_relative_count_method.py::test_the_coordinator_default_is_the_safe_method` (field already
required at HEAD), `test_r3_precision_fix1.py::test_precision_identity_omission_refuses_at_construction` and
`test_b3_cluster_smoke.py::...sam_budget_uses_schema_default[worker_startup_timeout_seconds]` (segmentation "must declare every
setting explicitly" at HEAD), `test_b3_correction_setup.py` 2 errors (language data root not configured), and
`test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[flux2-klein-images-edit-external_listener]`
(`flux_reference_ceiling` is required for a FLUX listener and absent from the test's external fixture).

**Technical limit, reported with evidence (not a silent cut).** FLUX.2 and Qwen-Image editors cannot stay warm: their compute cores are
single-use and raise `lifecycle_reuse_unsupported` on a second inference (`flux2_editor.py:448-453`, `qwen21_editor.py:535,678,806`,
`flux2_image_backend.py:320`, `_inference_consumed`); `SdxlDiffusersBackend` caches its pipeline and has no such flag. Config refuses
`warm_pool` for them with "editor warm pool is supported for the SDXL inpainting backend only" (tests
`test_a_single_use_compute_core_refuses_a_warm_pool`, `EditorProcessConfig` and the worker refuse `persistent` for them as well). Making
them reusable is a separate compute-core change. PM decision pending user review: SDXL-only editor warm pool; the warm monitor logic
is duplicated from `sam3_service.py` (a shared base is a possible follow-up).

**Checks (once, on the final bytes).** `ruff format` + `ruff check --fix` + `flake8` on the 113 changed `.py` files clean; mypy
win32 and linux 285 files clean. Focused tests: `test_editor_warm_pool.py` 45, `test_editor_warm_config.py` 21,
`test_editor_process.py` 30 (the real-process tests need the project-root `.venv`: run against a temporary scratch venv layout that was
removed afterwards), `test_editor_worker.py` 22, `test_warm_resources*.py`, `test_explicit_config_r255.py`, `test_config.py`,
`test_warm_pool_config.py`, `test_auto_reference_off_golden.py`, `test_wp8_*` (193 + live_io 124), plus the wide run: 87 files, 4379 passed first time, then the 44 service-info failures fixed and the affected files re-run green (qualification, capacity-one, served evidence, tls qualifier, generation fix round, reference generation).
Mutants (in-place, restored, focused tests, 14/14 KILLED; the last two cover the service-info fix): editor `_evict` order (release before unload), warm after a failed batch, no
contention refusal, held lease re-acquired, dead resident child reused, pool larger than workers, `allow` without lease, shared GPU
without `allow`, editor warm for Qwen; execution `peers_ready` dropped, contention release dropped, lease dropped early; capacity wire keeps `warm`, residency mode unchecked.
Not run: a live SDXL warm run on a GPU (the worker serve loop is covered at the protocol/launch level and, in the parent, by a real
child process fixture; the loop with a real SDXL pipeline is `not_run`), Ubuntu CI, the Windows+Ubuntu dispatch.

**Configuration audit rows (Slice 11).**

| Operational value | Validated configuration path | Validation | Profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| Execution residency, idle grace, warm flag, pool, GPU sharing | `execution.*` | required keys, triple/block consistency, `allow` iff `host_lease` | all 24 committed profiles: off / null | `test_explicit_config_r255.py`, `test_warm_pool_config.py`, `test_warm_resources.py` | configurable |
| Execution contention poll, shared-GPU choice | `execution.warm_pool.contention_poll_seconds / shared_gpu_residency` | poll > 0, poll + teardown < lease timeout | null | `test_warm_resources_shared_gpu.py` | configurable |
| Execution lease label `execution` | `EXECUTION_LEASE_LABEL` | `_LABEL_PATTERN` | n/a | `test_gpu_lease.py`, `test_warm_resources_shared_gpu.py` | protocol-bound |
| Editor residency, idle grace, flag, pool | `editor.local[*]`, `editor.local_services.*` | required `warm_pool`, SDXL only, budgets, `host_lease` rule | all committed editors: off / null | `test_editor_warm_config.py` | configurable |
| Editor service warm policy (grace, budgets, shared-GPU choice, peers) | `EditorServiceConfig.warm` from the profile | positive finite values, pool <= workers | built only for a warm profile | `test_editor_warm_pool.py` (validation, wiring, sum of reports) | configurable |
| Editor persistent child | launch key `persistent` | strict bool, SDXL only, never with generation or diagnostic | false | `test_editor_worker.py`, `test_editor_process.py` | protocol-bound |
| Editor lease label `editor` | `EDITOR_LEASE_LABEL` | host-service-set member kind | n/a | `test_editor_warm_pool.py::test_the_editor_peer_labels_come_from_the_other_members_of_the_host_service_set` | protocol-bound |
| Residency report frame / measurement | `report_frame`, `_measure_residency` | strict wire fields; a child that cannot measure reports none and is never kept | n/a | `test_editor_worker.py` | protocol-bound |
| `partial_result` receipt key (live harness) | `wp8_live_io._RECEIPT_OPTIONAL_OBJECTS` | object with `passed` false | n/a | `test_wp8_live_io.py::test_parity_constants_equal_the_server_code` | protocol-bound |

**Ignored `*.local.yaml` keys that become required (not edited; 141 of 150 files in `configs/` and `configs/evaluation/`).** Add, with
today's value: `execution.warm_pool: null`, `execution.gpu_sharing: null` (the other three execution keys already exist);
`segmentation.warm_pool: null` (Slice 10); `editor.local.warm_pool: null` and `editor.local_services.<id>.warm_pool: null` for every listed
service (`sdxl`, `flux2-klein`, `qwen-image`, `qwen-image-2048`). Counts by missing set: 1 file lacks only the execution + segmentation keys,
2 only the SDXL editor keys, 4 only segmentation + FLUX editor keys, and 134 lack execution, segmentation and the editor keys of the services they declare. Regenerate
the per-file list from the profile: a run of `load_runtime_settings` on each local file names the missing key.

**Handoff.** Current status: items 1-3 implemented, tested and committed locally; docs touched only where they contradicted the code
(`configs/README.md` execution/segmentation/residency text); `docs/gpu-execution.md` and `docs/verification.md` still need their
acceptance update. What the next agent must do: PM review of the "PM decision pending user review" items; update the remaining docs once;
fix the local profiles listed above; run the Ubuntu CI and the Windows+Ubuntu dispatch; a live SDXL warm run. What must not be repeated:
the mutants, lint and focused tests above on these bytes.

## Slice 12 (merge of r3-batch-20261011 e3f804c1, R3-COUNT-ROUTES 37f84502, into r3-policy-choices-20261014)

`git merge --no-commit`; 17 conflicts resolved. Rule: both branches' keys stay; the count settings that R-256 moved to the top-level
`count_verification` block (`automatic_count_pass`, `count_verifier_qualification`, `relative_count_method`) are taken from the batch
branch and are no longer `correction.review` keys; this branch's `optional_check_policy` / `optional_violation_policy` stay in
`correction.review`.
- `config.py`: batch comment kept, the two optional policy fields appended. `candidate_coordinator.py`: `gemini_editor` (retries) and the
  batch `count_verification` mapping both kept. `sam3_service.py` / `test_sam3_worker.py`: imports and tests of both sides.
- 11 profiles: only the two policy lines remain from this side (count keys come from `count_verification`); `correction.example.yaml` keeps
  the policy comment. A sweep loads every committed profile; the nine that do not load are overlays and case files (no runtime profile)
  that need not load as one.
- Goldens: `EXPECTED_PROFILE_DIGESTS` has nine profiles; all nine pins were recomputed with the test's own procedure from the merged
  settings (`.tmp/repin.py`, deleted) and attributed in a comment.
- Merge fallout fixed on this side: `result_gate.FinalResultDecision` checks "unverified editor-placed never passes" before the
  reason-set check (error order only); `gpu_lease._marker_enter/_marker_exit` are atomic under the state lock (two waiters of one label
  raced and left a `gpu-0.want-editor-<pid>` marker; new test
  `test_concurrent_marker_entries_of_one_label_share_one_locked_marker` failed 3/3 on the old code).
- Checks once on the merged bytes: ruff format/check and flake8 on 105 changed `.py` clean; mypy win32 and linux 290 files clean; focused
  run via `test_slot.py -n 2` over 111 files (config, coordinator, count, warm, gpu-lease, service-info/qualification, golden, sam3,
  precision): 6574 passed, 11 skipped, 52 failed, 1 error. After the two fixes above the failures in own code (editor_placed_gate 1,
  gpu_lease_protocol 1 + 1 teardown error) pass; the rest also fail on a clean e3f804c1 copy (below).

**Failures that also fail on a clean e3f804c1 copy** (`git archive e3f804c1` into `.tmp/clean`, project `.venv`, `-n 0`; the copy is deleted):

| Node id | Clean e3f804c1 |
|---|---|
| `test_r3_precision_fix1.py::test_precision_identity_omission_refuses_at_construction` | fails (reproduced) |
| `test_b3_cluster_smoke.py::test_b3_omitted_optional_correction_sam_budget_uses_schema_default[worker_startup_timeout_seconds]` | fails (reproduced) |
| `test_b3_correction_setup.py::test_all_six_overlay_loaders_and_real_compositions` | errors (reproduced) |
| `test_b3_correction_setup.py::test_binding_mismatch_still_refuses_before_store` | errors (reproduced) |
| `test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[flux2-klein-images-edit-external_listener]` | fails (reproduced) |
| `test_relative_count_method.py::test_the_coordinator_default_is_the_safe_method` | test absent on e3f804c1 (removed with the R-256 move) and in the merge |

Also failing on a clean e3f804c1 copy (found by the wide run, not caused by this branch): `test_auto_reference_reader_inventory.py` 13
(`count_route_reading.py` `read/_read` is not in `INVENTORY_EXPECTED`), `test_r3_precision_a2_fix1.py` 30 and
`test_r3_precision_a2_followup.py` 5 (real-entrypoint startup tests).

## Slice 13 (PM review result: F1-F4, P3 notes) - DONE (starting from 024a8c2f)

Review files: `tasks/R3_POLICY_CHOICES_REVIEW_CLAUDE.md` (RETURN, F1/F2 P2) and `..._GEMINI.md` (ACCEPT).

- **F1 DONE.** `policy.allow_partial_result` is required: `PolicySettings` field has no default, both required-key checks
  (`PolicySettings` before-validator and the loader pre-check, `config.py`) name it, `RuntimeSettings.policy` default object passes
  `False` (omitted-block default, pre-existing). 24 committed profiles carry `allow_partial_result: false` (overlays are
  fragments, untouched). Tests: `test_semantic_default.py` (`test_missing_policy_key_is_refused`,
  `test_policy_schema_requires_explicit_keys`), `test_vlm_diagnostic_config.py`. Ignored local profiles that need the key (not
  edited): the 135 files `configs/*.local.yaml` and `configs/evaluation/*.local.yaml` that have a top-level `policy:` block and no
  `allow_partial_result` (list: `grep -L allow_partial_result` over the files that match `^policy:`); add
  `allow_partial_result: false` under `policy:`.
- **F2 DONE.** Execution warm pool is wired into the real execution path: `qwen_service.managed_qwen_supervisor_pool` builds a
  `ResourceManager(**residency_from_execution(execution, paths))` when `execution.allow_warm_pool`, registers each managed Qwen
  replica (`qwen-replica-<i>`, footprint from the new `vision.warm_footprint`) and `QwenServerSupervisor.lease` goes through it
  (`_resident_lease`, `resident_start`, `resident_stop`); `QwenSupervisorPool.stop` closes the manager. New config:
  `WarmFootprintSettings`, `VisionSettings.warm_footprint` (optional key like `weight_quantization`; null = pool off), and
  `RuntimeSettings.validate_execution_warm_pool_consumer` (pool needs a managed_local vision, a footprint, equal
  `execution.gpu_sharing` and `vision.gpu_sharing`, VRAM set iff budget set, footprint within budgets; footprint without pool
  refused). With a pool the replicas take no lease of their own (the pool holds the one `execution` lease and contention-releases).
  Limitation (PM decision pending user review): the manager lock serialises replica start-up while a pool is on.
  Tests: `tests/unit/test_qwen_warm_pool.py` (13).
- **F3 DONE.** `gpu_lease._open_locked_marker`: create, lock, then verify the name still reaches the locked file (`_same_file`), same sequence on both platforms; up to `_MARKER_ATTEMPTS` (8) tries with `_MARKER_RETRY_SECONDS` (0.01) pauses (protocol-bound), then the waiter stays unannounced. Tests in `test_gpu_lease_protocol.py` (re-create after an unlinked name, holder probe between create and lock, bounded tries).
- **F4 DONE.** `sam3_service._evict` and `editor_service._evict` return a bool: a due entry whose slot is still owned by a finishing healthy batch returns False (deferred, no list corruption); an unhealthy service never re-offers the slot, so the monitor unloads it itself (eviction reason `stranded`) and the lease is released; the monitor retries a deferred entry after `_EVICT_RETRY_SECONDS` (0.05, protocol-bound hand-off window), not a spin. Tests in `test_sam3_warm_pool.py` and `test_editor_warm_pool.py` (deferral, stranded unload, bounded attempts, daemon thread). Mutant M3 (guard dropped) KILLED.
- **P3 notes DONE.** Planner `enabled: Literal[True]` classified schema-bound (a profile chooses planning by carrying or omitting the whole `requirement_planner` block; `enabled: false` would be a second contradictory switch), comment in `config.py`, refusal test `test_a_planner_block_cannot_declare_itself_disabled`. Warm monitors are daemon threads (close still joins them). `protocol-<label>` files are retracted on stop: `GpuLeaseManager.retract_protocol` (only a file holding the current protocol), called by `ResourceManager.close/aclose` through `SharedGpu.on_close`, by `serve_sam3_service`/`serve_editor_service` (`finally`), `QwenSupervisorPool.stop` (unpooled VLM label), `serve_managed_embedding_service` and `serve_curator_service` (`declaration` on the compositions). Tests: `test_managed_service_server.py`, `test_warm_resources_shared_gpu.py` (sync+async), `test_qwen_warm_pool.py`, `test_knowledge_server.py`.
- **Checks DONE.** ruff format, ruff check, flake8 on the 19 changed `.py` files clean; mypy win32+linux 290 files clean. Focused regression 902 passed, 1 skipped (Linux mount table, `not_run` locally) over config, explicit_config_r255, partial_result, warm_resources*, qwen_service, qwen_smoke, wp12 vlm, vlm_gateway, generation_correction*, auto_reference_off_golden, semantic_default, vlm_diagnostic_config, gpu_lease*, host_service_set*; plus the touched files (managed_service_server, embedding_server, knowledge_server, qwen_warm_pool, sam3/editor warm pools, planner_chain) green. Golden: the nine profile digests are UNCHANGED (the field already existed and serialized as false; `vision.warm_footprint` is excluded when null); no repin. Mutants (in place, restored, focused tests): M1 identity verify dropped, M2 `allow_partial_result` default restored, M3 deferred-eviction guard dropped, M4 `pool.stop` skips the residency close, M5 `close` skips the protocol retract, M6 footprint above the CPU budget accepted: 6/6 KILLED.
- **Docs DONE (once).** `docs/gpu-execution.md` (warm pool section), `docs/verification.md` (optional checks, partial result), `configs/README.md` (retries, execution pool and footprint, `allow_partial_result`), `docs/editors.md` (SDXL-only warm editor), notes N067/N068/N088 plus their index cells, `tasks/REQUIREMENTS.md` R-257, `implementation-notes.md`. README.md and docs/README.md only link; no row needed.

### Slice 13 Configuration impact

`policy.allow_partial_result` (required, committed false), `vision.warm_footprint` (optional key, null while the pool is off), the execution warm pool wiring (existing `execution.*` keys now consumed), the planner `enabled` marker (classified), the lease marker and monitor constants.

### Slice 13 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Partial-result permission | `policy.allow_partial_result` | `StrictBool`, no default, loader pre-check and before-validator name it | 24 committed profiles: `false` | `test_semantic_default.py::test_missing_policy_key_is_refused`, `::test_policy_schema_requires_explicit_keys` | configurable |
| Per-replica warm footprint | `vision.warm_footprint{ram_bytes, vram_bytes, cpu_threads}` | required with a pool on a managed_local vision, refused with the pool off, within pool budgets, VRAM set iff budget set | pool off in every committed profile (key absent) | `test_qwen_warm_pool.py::test_an_unusable_execution_warm_pool_is_refused_at_load`, `::test_a_warm_pool_without_a_managed_vlm_is_refused_at_load`, `::test_the_pool_vram_budget_decides_whether_a_drained_replica_stays`, `::test_the_pool_cpu_budget_decides_whether_a_drained_replica_stays` | configurable |
| Execution warm pool behaviour | `execution.resource_residency / idle_grace_seconds / allow_warm_pool / warm_pool` | existing block validation plus the consumer validator | `warm_pool: null` | `test_qwen_warm_pool.py::test_a_warm_execution_profile_keeps_the_vlm_loaded_for_the_idle_grace`, `::test_an_unload_profile_stops_the_vlm_at_the_last_lease`, `::test_closing_the_pool_stops_a_warm_replica_and_cancels_the_timer` | configurable |
| Waiter marker retries | `_MARKER_ATTEMPTS`, `_MARKER_RETRY_SECONDS` in `gpu_lease.py` | fixed small bound on a create/lock/verify race | none (not a deployment choice) | `test_gpu_lease_protocol.py` (re-create after unlink, bounded tries) | protocol-bound |
| Monitor retry pause | `_EVICT_RETRY_SECONDS` in `sam3_service.py`, `editor_service.py` | hand-off window of a finishing batch, not a latency or cost choice | none | `test_sam3_warm_pool.py`, `test_editor_warm_pool.py` (deferral, stranded unload, bounded attempts) | protocol-bound |
| Planner `enabled` | `requirement_planner.enabled: Literal[True]` | presence marker; planning is chosen by carrying or omitting the block | planner blocks carry `true` | `test_planner_chain.py::test_a_planner_block_cannot_declare_itself_disabled` | schema-bound (protocol-bound) |
| Protocol file retraction | none (lifecycle) | only a file holding the current protocol is removed | n/a | `test_gpu_lease_protocol.py`, `test_managed_service_server.py`, `test_warm_resources_shared_gpu.py`, `test_knowledge_server.py` | safety-bound |

Check commands (once each): `ruff format --check`, `ruff check`, `flake8` on the 19 changed `.py` files; `mypy --platform win32` and `--platform linux`; focused `pytest` via the worktree runner (902 passed, 1 skipped). Mutants M1-M6: 6/6 killed. Golden `runtime_config_sha256` digests unchanged, no repin.

### Slice 13 ignored local profiles

Add `allow_partial_result: false` under `policy:` in every ignored `configs/*.local.yaml` and `configs/evaluation/*.local.yaml` that has a top-level `policy:` block (135 files; list with `grep -L allow_partial_result` over the files matching `^policy:`). Not edited here. A local profile that sets `execution.allow_warm_pool: true` also needs `vision.warm_footprint`.

### Slice 13 handoff

- **Current status:** F1-F4 and the P3 notes fixed, docs updated, staged, not committed.
- **What was already done:** code, tests, lint, mypy, mutants, docs (above).
- **What the next agent must do:** PM review of the pending decisions (execution start-up serialisation; declared, not measured, footprint; planner marker kept); commit; run the Ubuntu CI; add `allow_partial_result: false` to the ignored local profiles; live GPU warm run, `gpu-lease/2` across real processes and the Linux flock race stay `not_run`.
- **What must not be repeated:** the full suite in the worktree; the focused regression and mutants (recorded above); the doc pass.

## Slice 14 (delta re-review N1 P1, N2 P2: warm-pool lifecycle; opus-policy-warm-fix) - DONE, staged-ready, not committed

- **Result.** N1: every pooled stop (idle, close, contention release, eviction, start-failure cleanup) uses the configured `vision.shutdown_timeout_seconds` per terminate/kill phase via `QwenServerSupervisor.resident_stop`; the request `shutdown_deadline` bounds only the request's own stop. A failed stop settles `stop_failed`, keeps the host lease (the unreaped child may hold VRAM: safety-bound), and the next `acquire` or `close` retries the reap and releases the lease on success; a failed retry raises `ResourceLifecycleError` naming the retained lease. N2: `ResourceManager`/`AsyncResourceManager` decide under the lock and run every start/stop outside it (`STARTING`/`STOPPING` transitions plus a settle condition/event); each caller passes its own start callable (`partial(supervisor.start, deadline, cancel_event)`) and waits bounded by its own deadline and cancel (`ResourceWaitError` mapped to the existing `startup_cancelled` / readiness-deadline errors); the host-lease wait runs under a separate gate with the caller's deadline (`SharedGpuLeases.acquire(deadline=)`, `ExecutionGpuLeases.acquire(deadline=)`). Removed `_start_request`, `_stop_deadline`, `resident_start`.
- **Sweep.** SAM 3/editor `_evict`, `_monitor_failed` use no request deadline (clean); every `ResourceManager` stop path (release, `_idle_expired`, `close`, start-failure cleanup, reap retry) goes through `_finish_stop`; async mirror likewise (`aclose` re-raises a deferred cancellation).
- **Configuration impact.** No new setting. Existing required `vision.shutdown_timeout_seconds` (no default; `require_explicit_profile` refuses its absence) now bounds every pooled stop; existing `vision.readiness_poll_interval_seconds` sets the waiter's cancel poll.
- **Checks (once each, on the final bytes).** `ruff format --check` on 7 changed `.py`: `7 files already formatted`; `ruff check`: `All checks passed!`; flake8: rc 0; mypy `--platform win32` and `--platform linux` on the 3 changed src files: `Success: no issues found in 3 source files`. Focused (test_slot, `-n 2`): resources, warm_resources, warm_resources_shared_gpu, warm_resources_transitions (new), qwen_warm_pool, qwen_service, warm_pool_config, qwen_requirement_provider, gpu_lease_protocol, integration foundation_flow: **214 passed**. Old-code proof (HEAD copy + new qwen tests): 4 failed, 1 error (both N1 idle tests, the N2 cancel test, warm-during-start); MA and takeover tests pass on old code by design.
- **Mutants (scratch copy, focused tests; run before the layout-only `ruff format`): 6/6 KILLED.** M1 failed stop settles STOPPED (3 failed); M2 STOP_FAILED terminal on acquire (1); M3 waiter ignores cancel (2); M4 start under the manager lock (4); M5 close skips the transition wait (1); M6 `resident_stop` with a zero budget (2 failed, 1 error). Reviewer mutant MA (pool stop skips the manager close) is covered by `test_stopping_a_shared_pool_releases_its_host_lease_and_withdraws_its_label`.
- **not_run.** Live GPU warm pool and real llama-server reap (no GPU, brief); Linux flock race (Windows host); full suite (worktree rule; Ubuntu CI is canonical); `recall.py` not run. The host-lease wait observes the caller's deadline but not its cancel (`GpuLeaseManager` has no cancel hook); bounded by the deadline.

### Slice 14 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Pooled stop budget (idle, close, contention, eviction, start cleanup) | `vision.shutdown_timeout_seconds` | positive finite, required in every vision block, managed config refuses null | every committed vision profile | `test_qwen_warm_pool.py::test_a_non_default_shutdown_budget_bounds_every_pooled_stop`, `::test_a_warm_pool_needs_an_explicit_shutdown_budget`, `::test_an_idle_stop_after_the_request_deadline_uses_the_configured_budget` | configurable |
| Waiter bounds | caller deadline/cancel; poll `vision.readiness_poll_interval_seconds` | `_validate_wait`: finite deadline, cancel iff poll, poll > 0 | existing profiles | `test_warm_resources_transitions.py::test_each_caller_starts_with_its_own_arguments_and_waits_within_its_own_bounds`, `test_qwen_warm_pool.py::test_a_waiting_lease_is_bounded_by_its_own_cancel_signal_not_the_starters` | configurable |
| Host-lease wait deadline | caller deadline into `SharedGpuLeases.acquire` / `ExecutionGpuLeases.acquire` | gate acquire and lease acquire both bounded | n/a | `test_warm_resources_transitions.py::test_the_host_lease_wait_is_bounded_by_the_callers_deadline` | configurable (caller value) |
| Failed stop keeps the host lease until a reap retry succeeds | none (lifecycle) | `stop_failed` retried on next acquire and close | n/a | `test_warm_resources_transitions.py::test_a_failed_idle_stop_keeps_the_host_lease_and_the_next_lease_reaps_it`, `test_qwen_warm_pool.py::test_a_shared_idle_stop_after_the_request_deadline_releases_the_host_lease` | safety-bound |
| Pool stop releases the host lease and retracts `protocol-execution` | none (lifecycle) | `close` waits for transitions, stops outside the lock | n/a | `test_qwen_warm_pool.py::test_stopping_a_shared_pool_releases_its_host_lease_and_withdraws_its_label`, `test_warm_resources_transitions.py::test_close_waits_for_a_start_in_flight_then_stops_it`, `::test_stress_transitions_never_overlap_and_close_releases_everything` | safety-bound |
| `ResourceWaitError.reason` values `"deadline"`, `"cancelled"` | none | internal wire between manager and supervisor | n/a | the two waiter tests above | protocol-bound |

Retained literals in the changed path: the two wait reasons (protocol-bound), `_TRANSITIONS` set (protocol-bound, state machine). Test literals (seeds 0-5, `0.2` s grace, `30` s grace, `5` s waits) are test-only. No defect literals.

- **Current status:** N1 and N2 fixed across the bug class; docs (`docs/gpu-execution.md`) updated; changes in the worktree, not committed (PM commits).
- **What was already done:** implementation, new `test_warm_resources_transitions.py` (9 tests, stress over 6 seeds), 8 supervisor tests in `test_qwen_warm_pool.py`, lint/mypy/focused tests, 6 mutants, old-code proof, scratch cleaned.
- **What the next agent must do:** delta re-review (two reviewers: lifecycle/concurrency); PM decisions pending user review: (1) a failed stop keeps the host lease rather than releasing it (the brief's "or" branch chosen for VRAM safety); (2) the existing `vision.shutdown_timeout_seconds` is reused as the pooled stop budget instead of a new field; (3) `AsyncResourceManager` refactored for parity; commit; Ubuntu CI.
- **What must not be repeated:** the old-code proof, the 6 mutants and lint/mypy on these bytes.

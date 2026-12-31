> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Analysis: GEN-GEMINI-PIPELINE-WIRING (R3 Task)

- **Role:** Independent Pre-Mortem Analyst (Gemini, effort high, decision 130).
- **Target task:** `GEN-GEMINI-PIPELINE-WIRING`: wire the existing cloud Gemini generator into the generation pipeline (User Decision 250a, user words: *"Nối ngay"*), replacing the current refusal `generation_pipeline_gemini_unsupported`.
- **Target quality bar:** Leading-product generation quality, fully automatic mode, zero false passes (User decisions 185, 186, 191, 192, 222, 250a).
- **Risk classification:** High risk (cloud provider calls, image copyright and reference rights, call budget exhaustion, automatic acceptance without human gates, no false passes).
- **Execution bounds:** Single-session, read-only inspection of named files inside this workspace; no network/web tools; no subagents; no execution of test commands; no reference to specific secret file paths (decision 107, `.secrets` privacy rule).
- **Primary sources verified:**
  - `notes/DECISIONS_INDEX.md` (rows 227, 236, 246, 247, 248, 250)
  - `notes/REQUIREMENTS.md` (rows R-221, R-222, R-223, R-232, R-233, R-243)
  - `notes/N078-generation-pipeline-design.md` (sections 0–14)
  - `notes/R3_GEN_GEMINI_TASK.md` (attempts 1 & 2 completion reports, audit rows, F1–F3 fixes)
  - `src/image_correction/generation_pipeline.py`
  - `src/image_correction/generation_pipeline_runtime.py`
  - `src/image_correction/generation_jobs.py`
  - `src/image_correction/generation_registry.py`
  - `src/image_correction/generation_entry.py`
  - `src/image_correction/gemini_generator.py`
  - `src/image_correction/reference_generation.py`
  - `src/image_correction/generation_acceptance.py`
  - `src/image_correction/config.py` (generation_pipeline, policy, and secret loader blocks)
  - `tests/unit/test_generation_pipeline.py`, `tests/unit/test_generation_pipeline_runtime.py`, `tests/unit/test_generation_registry.py`, `tests/unit/test_gemini_generator.py`, `tests/unit/test_generation_jobs.py`, `tests/unit/test_generation_acceptance.py`
- **Denied paths:** None. All inspected files were successfully accessed within the workspace.

---

## 1. Current Refusal Points and Local GPU Assumptions

### 1.1 Current Refusal Points

The pipeline currently refuses an enabled Gemini generator at multiple defense layers:

1. **Registry Model-Level Hard Refusal:**
   - **Location:** `src/image_correction/generation_registry.py:43` and `244–248`.
   - **Code:**
     ```python
     if (
         self.enabled
         and isinstance(generator, GeminiGeneratorSettings)
         and generator.enabled
     ):
         raise ValueError(
             f"{GEMINI_PIPELINE_UNSUPPORTED}: generator {name} is an enabled Gemini "
             "generator and the job pipeline cannot drive it yet "
             "(follow-up R3-GEN-GEMINI-PIPELINE-WIRING); disable it or the pipeline"
         )
     ```
   - **Effect:** Configuration loading rejects any profile that has both `generation_pipeline.enabled: true` and an enabled `kind: gemini` generator with `GEMINI_PIPELINE_UNSUPPORTED = "generation_pipeline_gemini_unsupported"`.

2. **Stage Runtime Binding Refusal:**
   - **Location:** `src/image_correction/generation_pipeline_runtime.py:201–206`.
   - **Code:**
     ```python
     generator = self._settings.generators[generator_id]
     client = generator.client if isinstance(generator, GeneratorSettings) else None
     if client is None:
         raise StageFailureError("generator_unavailable")
     ```
   - **Effect:** Even if the registry validation is bypassed, `ProductionGenerationStages._binding` expects an instance of `GeneratorSettings` containing a `.client` (`GenerationClientSettings`). A `GeminiGeneratorSettings` instance has no `.client`, causing `client is None` and raising `StageFailureError("generator_unavailable")`.

3. **Stage Client Construction Refusal:**
   - **Location:** `src/image_correction/generation_pipeline_runtime.py:558–560`.
   - **Code:**
     ```python
     generator = pipeline.generators[generator_id]
     if not isinstance(generator, GeneratorSettings):
         raise StageFailureError("generator_unavailable")
     ```
   - **Effect:** `clients(generator_id)` in `build_production_stages` refuses any generator that is not `GeneratorSettings`. Furthermore, `AsyncImageGenerationClient.from_resolved(resolved, generator_id=...)` explicitly rejects a Gemini entry with `generator_kind_mismatch` (`image_generation_client.py:215`, tested in `test_gemini_generator.py:314`).

4. **Reference Generation Client Refusal:**
   - **Location:** `src/image_correction/reference_generation.py:540–544`.
   - **Effect:** `ReferenceGenerationClient.from_resolved` looks for `client.reference_generation` on `GeneratorSettings`. Calling it on a Gemini generator raises `GenerationError("generator_kind_mismatch")` (tested in `test_gemini_generator.py:351`).

---

### 1.2 Places Where the Pipeline Assumes a Local GPU Generator

The pipeline orchestrator (`generation_pipeline.py`) and runtime (`generation_pipeline_runtime.py`) were designed under the assumption of local self-hosted diffusion models (FLUX.2 Klein, Qwen-Image-2.1, SDXL). The following architectural assumptions conflict with a cloud Gemini generator:

1. **Heavy Stage Leases and Concurrency Starvation:**
   - **Source:** `src/image_correction/generation_pipeline.py:1110–1115` and `1523`.
   - **Conflict:** In `_stage(run, "generation", ..., heavy=True)`, the generation stage acquires `self._heavy = asyncio.Semaphore(settings.admission.max_concurrent_heavy_stages)`. On an 8 GB profile, `max_concurrent_heavy_stages = 1` (Decision 247). This lock exists to prevent co-residency of heavy local GPU models (VLM vs Diffusion).
   - **Hazard:** Gemini generation is an outbound network HTTP call to Google GAOS/Gemini API, requiring zero local VRAM or GPU compute. Holding `self._heavy` during Gemini generation starves local stages (planning, enhancing, verifier observations) across all concurrent jobs for up to `request_timeout_seconds` (up to 180 s).
   - **Inversion:** Gemini requires enforcement of its own concurrency ceiling (`max_concurrent_requests: 1..6`, `gemini_generator.py:185`), not the host-local GPU lease.

2. **Per-Call `max_n` Chunking and Diffusers Batching:**
   - **Source:** `src/image_correction/generation_pipeline.py:1475` and `src/image_correction/generation_registry.py:288–314`.
   - **Conflict:** `plan_generation_calls(settings, n, seed)` takes `GenerationSettings` (which defines Diffusers worker batch ceiling `max_n <= 8`) and splits `n` into multiple sequential chunks of `call.n` with consecutive integer seeds `call.seed = seed + offset`.
   - **Hazard:** Gemini has no Diffusers worker batching and no integer random seed in its wire protocol (`response_format={"type": "image", "image_size": ..., "mime_type": ...}`). Instead, `GeminiGenerator.generate(prompt, job_id=..., n=n, references=...)` handles all `n` candidates concurrently through `asyncio.gather` bounded by its own semaphore, reserving all `n` calls atomically via `reserve_batch`. Passing Gemini to `plan_generation_calls` crashes with `AttributeError` because `GeminiGeneratorSettings` lacks `seed_minimum()`, `max_seed`, and `max_n`.

3. **Candidate Seed and Image Digest Matching:**
   - **Source:** `src/image_correction/generation_pipeline.py:1496–1519`.
   - **Conflict:** `_generate` loops over chunks, expecting `chunk.seeds` of length `call.n` matching `first_seed + index`. It binds each stored candidate as `_Stored(index, seed, digest, data)`.
   - **Hazard:** Gemini produces unseeded candidates. The pipeline must generate synthetic deterministic tracking seeds (e.g. `(submission.seed or 0) + index`) so downstream ranking (`verdict_summary`) and database artifacts remain strictly ordered without breaking the strict `strict=True` zip in `_generate`.

4. **Micro-Batching and Request Compatibility:**
   - **Source:** `src/image_correction/image_generation.py:292` (`compatibility_key`).
   - **Conflict:** Local generators share condition lists across requests with matching prompts or resolutions.
   - **Hazard:** Cloud Gemini requests cannot be merged across jobs. Each request is a standalone billable transaction with an explicit idempotency reservation in the Gemini SQLite ledger (`gemini-generation:<job_id>:<i>`).

5. **Interruption Policy and Resume (Decision 246 vs `gemini_call_already_attempted`):**
   - **Source:** `src/image_correction/generation_jobs.py:158` (`IMPLEMENTED_INTERRUPTION_POLICIES = frozenset({"fail"})`), `notes/DECISIONS_INDEX.md:262` (Decision 246), and `src/image_correction/gemini_generator.py:368`.
   - **Conflict:** Decision 246 requires that if a job crashes after producing part of `n` candidates, resuming the job keeps the already produced candidates whose bindings re-verify and generates only the rest.
   - **Hazard:** In `GeminiGenerator.generate`, reservations are created for keys `gemini-generation:{job_id}:{index}` for `index in range(n)`. If a resumed job resubmits the same `job_id`, `reserve_batch` detects existing keys in SQLite and raises `GeminiCallAlreadyReservedError` ("gemini_call_already_attempted"), failing the request! The pipeline wiring must ensure that if a job is resumed or retried, it only reserves slots for remaining candidate indices, or uses a distinct run attempt scope while preserving total budget accounting.

6. **Hardcoded Retrieval Route (`cloud_route=False`):**
   - **Source:** `src/image_correction/generation_pipeline_runtime.py:307–311`.
   - **Code:**
     ```python
     # Safety-bound: every registered generator is a self-hosted ``openai_images``
     # endpoint; no registry kind sends a reference to a cloud provider.
     cloud_route=False,
     ```
   - **Hazard:** The runtime hardcodes `cloud_route=False` when calling `retrieve_generation_references`. This safety invariant prevents accidental cloud data leaks for local generators. However, if Gemini is selected, calling retrieval with `cloud_route=False` prevents the retrieval service from evaluating cloud transfer rights (`AutoBundleRights.may_send_to_cloud`), or worse, assumes local-only consumption.

7. **Prompt Enhancer Family and Roster Style:**
   - **Source:** `src/image_correction/generation_pipeline_runtime.py:211–215` and `337–339`.
   - **Conflict:** The runtime only maps `FAMILY_FLUX2` and `FAMILY_QWEN_IMAGE`. It selects roster styles `roster_style.flux2` or `roster_style.qwen_image`.
   - **Hazard:** Gemini has no defined roster style in `GenerationRosterStyleSettings` (`config.py:6344–6361`). Sending `<image1>` or `image 1` tokens to Gemini without accompanying input images causes `GeminiGeneratorError("gemini_prompt_references_mismatch")` (`gemini_generator.py:345–346`).

8. **Reference Representation Discrepancy:**
   - **Source:** `src/image_correction/generation_pipeline_runtime.py:403` vs `src/image_correction/gemini_generator.py:120–142, 311`.
   - **Conflict:** `ProductionGenerationStages.generate_call` passes `references: Sequence[bytes]`. Local Diffusers backends only consume raw decoded PIL/byte buffers.
   - **Hazard:** `GeminiGenerator.generate` requires `Sequence[GeminiReference]`, where each reference carries `reference_id`, `data`, `media_type`, `sha256`, and the frozen `rights: AutoBundleRights`. Passing raw bytes to `GeminiGenerator` strips the rights metadata, making it impossible for `_rights_live` (`gemini_generator.py:426–430`) to re-verify rights before dispatch.

---

## 2. Hook Points for a Gemini Generator Kind (with file:line)

Wiring the Gemini generator requires surgical changes at the following hook points:

| # | Component / Function | File:Line | Change Description |
|---|---|---|---|
| **H1** | `GenerationPipelineSettings.registry_is_consistent` | `src/image_correction/generation_registry.py:239–248` | Remove the `raise ValueError(f"{GEMINI_PIPELINE_UNSUPPORTED}...")` guard. Allow an enabled `kind: gemini` generator when `generation_pipeline.enabled: true`, delegating cloud boundary checks to `validate_gemini_generator_boundary`. |
| **H2** | `ProductionGenerationStages._binding` | `src/image_correction/generation_pipeline_runtime.py:201–227` | Add a branch for `isinstance(generator, GeminiGeneratorSettings)`. Create a `_Binding` or specialized `_GeminiBinding` that provides: `family="gemini"`, `identity=generator.identity`, `reference_limit=(generator.max_reference_images if generator.cloud_references == "rights_checked" else 0)`, `candidate_max_pixels=generator.max_output_pixels`, and appropriate roster style. |
| **H3** | `ProductionGenerationStages.limits` | `src/image_correction/generation_pipeline_runtime.py:228–235` | Return `GeneratorLimits` populated from `GeminiGeneratorSettings` (`identity`, `max_output_pixels`, and effective `reference_limit`). When `cloud_references == "forbidden"`, `reference_limit` must be 0. |
| **H4** | `ProductionGenerationStages.plan_calls` | `src/image_correction/generation_pipeline_runtime.py:237–239` | Branch on generator kind: for Gemini, return a single `GenerationCall(seed=submission.seed or 0, n=n)` (or partition by `max_calls_per_job` if `n > max_calls_per_job`), bypassing `plan_generation_calls(GenerationSettings)`. |
| **H5** | `ProductionGenerationStages.retrieve` | `src/image_correction/generation_pipeline_runtime.py:307–311` | Set `cloud_route=(binding.family == "gemini")`. When `cloud_route=True` and `cloud_references == "forbidden"`, ensure retrieval outcomes that match references result in the orchestrator capping the job with `cloud_references_forbidden` (Decision 227b, R-232). |
| **H6** | `ProductionGenerationStages.prepare_prompt` | `src/image_correction/generation_pipeline_runtime.py:320–396` | For Gemini: invoke `gemini_generator.partition_references` on offered references. If any references were withheld or if mode is `forbidden`, set `send = False` and add `cloud_references_forbidden` to `cap_reasons`. Never append image roster tags if references are not sent (preventing `gemini_prompt_references_mismatch`). |
| **H7** | `ProductionGenerationStages.generate_call` | `src/image_correction/generation_pipeline_runtime.py:398–426` | Branch on generator kind: dispatch to `GeminiGenerator.generate` using an injected/resolved client. Construct `GeminiReference` instances using the bundle's `AutoBundleRights` and stored artifact bytes. Convert delivery to `GeneratedChunk` with synthetic consecutive seeds and `cloud` evidence lineage preserved. |
| **H8** | `build_production_stages -> clients` | `src/image_correction/generation_pipeline_runtime.py:554–568` | Do not raise `StageFailureError("generator_unavailable")` for `GeminiGeneratorSettings`. Instead, construct or provide access to `GeminiGenerator.from_resolved(resolved, generator_id=generator_id)`. |
| **H9** | `GenerationPipelineService._stage` & `_generate` | `src/image_correction/generation_pipeline.py:1110–1115` & `1523` | Conditionally bypass `heavy=True` on `_stage(run, "generation", ...)` when the generator is cloud-hosted (`GeminiGeneratorSettings`). Gemini calls must not hold the local GPU `_heavy` semaphore. |
| **H10** | `GenerationPipelineService._execute` Evidence Binding | `src/image_correction/generation_pipeline.py:1283–1295` & `1539` | When generating with Gemini, capture `delivery["cloud"]` (provider response IDs, offered/sent/withheld reference hashes, rights policy IDs) into `run.record["generation"]["cloud"]` and `run.record["licence"]`. |
| **H11** | `_terminal_for_verdict` / Acceptance Cap Check | `src/image_correction/generation_pipeline.py:441–476` | Retain invariant: any job where references were matched by retrieval but withheld from Gemini carries `cloud_references_forbidden` in `job_caps`, guaranteeing it maps to `completed_unverified` and never `completed`. |

---

## 3. The Fail-Closed Allowlist Invariant for Gemini Wiring

To guarantee zero false passes, strict budget compliance, and complete legal protection of image rights, the wiring must satisfy the following **single, atomic, fail-closed allowlist invariant**:

> ### Invariant Statement (Atomic Rule)
> A generation job using a Gemini generator may transition to `completed` **if and only if** all of the following conditions are simultaneously verified by the single-writer terminal evaluator (`_terminal_for_verdict`):
>
> 1. **Explicit Cloud Policy Authorization:**
>    - `RuntimeSettings.policy.allow_cloud` is strictly `True` at configuration load, runtime initialization, and job execution.
>    - The generator entry in `generation_pipeline.generators` is explicitly `enabled: True`.
>    - `loopback_test_security` is `None` (test security profiles never make cloud calls).
>    - The caller submission has `allow_cloud: True`.
>
> 2. **Durable, Atomically Reserved Call Budget:**
>    - All `n` candidate slots are reserved in one atomic SQLite `reserve_batch` transaction in the generator's dedicated call ledger before any network request is initiated.
>    - `n <= max_calls_per_job` and `ledger.used(GENERATION) + n <= max_calls_total` (and rolling 24-hour day-share limit).
>    - An exhausted budget immediately halts the job with `cloud_budget_exhausted`. **No fallback to another generator or local model is ever permitted.**
>    - If any single candidate call fails, all in-flight and unstarted calls for that job are immediately aborted; reserved slots remain counted and cannot be refunded.
>
> 3. **Fail-Closed Reference Rights and Mandatory Text-Only Capping:**
>    - Default reference policy is strictly `cloud_references: "forbidden"`. No reference bytes or descriptors ever leave the host.
>    - Optional mode `cloud_references: "rights_checked"` permits sending a reference **only if** its frozen `AutoBundleRights` explicitly grants both `SEND_TO_CLOUD` and `USE_AS_EDITOR_INPUT`, satisfies `require_cloud_retention`, and has `expires_at > now + request_timeout_seconds`.
>    - Rights are re-verified (`_rights_live`) immediately before each HTTP transport attempt and 429 retry. Any expired right aborts the request with `gemini_reference_rights_expired`.
>    - **Zero False-Pass Capping Rule (Decision 227b, R-232):** If retrieval matched keywords in the knowledge store, but references were not sent to Gemini (due to `cloud_references: "forbidden"`, missing rights, byte limits, or logging safety), the request proceeds text-only, but the orchestrator **must** register `cloud_references_forbidden` (or `references_not_sent`) in the job's cap set. A capped job **cannot** have an empty cap set, making `completed` mathematically unreachable in `_terminal_for_verdict` and forcing the terminal state to `completed_unverified`.
>
> 4. **Immutable Provider Identity and Evidence Lineage:**
>    - The generator identity is immutably bound as `provider_id: "gemini"`, `model: "gemini-3.1-flash-lite-image"`, `model_revision: "gemini-3.1-flash-lite-image-hosted"`, and `runtime_revision: GEMINI_RUNTIME_REVISION`.
>    - The job record must record all Google provider response IDs and an exact egress log of every offered reference (SHA-256, rights policy ID, version ID, payload hash, and sent/withheld status).
>
> 5. **Single-Writer Terminal Gate:**
>    - `GenerationJobState.COMPLETED` is written solely by `_terminal_for_verdict`. It requires:
>      - Selected candidate verdict tier is strictly `PASSED_AUTOMATED_CHECKS` against the **original** prompt's trusted ledger.
>      - `facts.job_caps == frozenset()` (zero cap reasons recorded across all stages).
>      - Exact hash matches across `job_id`, `ledger_sha256`, `original_prompt_sha256`, `references_sha256`, and stored candidate image SHA-256.
>    - Any unexpected exception, transport fault, quota block, or schema mismatch maps strictly to an allowlisted non-pass state (`completed_unverified`, `needs_review`, `not_completed`, `failed`, or `timed_out`).

---

## 4. Comprehensive Attack Catalogue

The attack catalogue is partitioned into eight bug classes. Every row specifies a concrete adversarial or boundary input, the required fail-closed outcome, and a suggested tracked test.

### 4.1 Class 1: Identity and Binding (IB)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **IB-01** | Spoofed provider response: Gemini mock or proxy returns delivery dict with `identity={"provider_id": "openai", "model": "flux2-klein"}`. | `_generate` detects `dict(chunk.identity) != expected` and aborts with `StageFailureError("generator_identity_mismatch")`. Job ends `failed`. | `test_ib01_gemini_provider_identity_mismatch_fails_closed` |
| **IB-02** | Unexpected model return: Gemini returns an unapproved model revision (e.g. `gemini-2.0-flash` or `gemini-1.5-pro`). | `gemini_generator.py` rejects unapproved model with `GeminiGeneratorError("gemini_model_unsupported")`. Job ends `failed`. | `test_ib02_gemini_unsupported_model_revision_refused` |
| **IB-03** | Silent fallback attempt: Gemini call raises HTTP 500 or budget exhaustion; orchestrator attempts to silently retry using `flux2-klein` or `qwen-image-2.1`. | Forbidden by invariant. Orchestrator records `generator_failed` or `cloud_budget_exhausted`. Generator spy confirms zero calls to local generators. | `test_ib03_gemini_failure_never_falls_back_to_local_generators` |
| **IB-04** | Candidate byte digest tampering: returned JPEG payload bytes do not match reported `image_sha256s`. | `_generate` computes `hashlib.sha256(data).hexdigest() != claimed` and raises `StageFailureError("candidate_digest_mismatch")`. Job ends `failed`. | `test_ib04_gemini_candidate_digest_tamper_fails_closed` |
| **IB-05** | Missing or null provider response ID: Interaction response has `response_id = None` or empty string. | `_safe_provider_response_id` records None or rejects. Evidence lineage preserves absence without crashing; if schema requires receipt, fails closed. | `test_ib05_gemini_missing_provider_response_id_handled_safely` |
| **IB-06** | Verification against modified enhanced prompt ledger: candidate verified against ledger produced from an enhanced rewrite rather than original prompt. | `GenerationPipelineService._execute` enforces `plan.ledger.enhanced_prompt_id is None`. If violated, raises `StageFailureError("ledger_binding_mismatch")`. | `test_ib06_gemini_candidate_verified_against_original_ledger_only` |

---

### 4.2 Class 2: Budget and Quota (BQ)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **BQ-01** | Per-job budget overflow: submission requests `n = 5`, but profile configures `max_calls_per_job = 4`. | Rejected at admission or in generator before any call with `cloud_budget_exhausted` (or `n_exceeds_profile_limit`). Zero calls dispatched. | `test_bq01_n_exceeding_max_calls_per_job_refused_before_call` |
| **BQ-02** | Total budget exhaustion: ledger currently has 19 calls used against `max_calls_total = 20`; request asks for `n = 2`. | `gemini_generator.py` checks `used + n > limit` and `reserve_batch` raises `GeminiBudgetExhaustedError`. Request refused with `cloud_budget_exhausted`. Zero API calls dispatched. | `test_bq02_total_budget_exhaustion_refuses_before_call` |
| **BQ-03** | Mid-request budget exhaustion race: two jobs A and B both request `n = 2` when exactly 2 slots remain in SQLite ledger. | SQLite `BEGIN IMMEDIATE` in `reserve_batch` guarantees exactly one job wins all 2 slots; the second job fails with `cloud_budget_exhausted`. Total calls never exceed ceiling. | `test_bq03_concurrent_jobs_racing_budget_atomic_reservation` |
| **BQ-04** | Job ID replay / reservation collision: resubmitting request with identical `job_id` and `n = 2`. | `reserve_batch` detects existing reservation keys `gemini-generation:{job_id}:{index}` and raises `GeminiCallAlreadyReservedError`. Refused with `gemini_call_already_attempted`. | `test_bq04_resubmitted_job_id_refused_as_already_attempted` |
| **BQ-05** | Ledger ceiling lowered below durable usage: configuration sets `max_calls_total = 10` while ledger already has 15 settled calls. | `GeminiCallLedger.__init__` raises `GeminiBudgetExhaustedError`; `from_resolved` maps to `gemini_ledger_budget_below_usage`. Service startup or job admission fails closed. | `test_bq05_lowered_ceiling_below_usage_fails_closed` |
| **BQ-06** | Accounting of reserved slots on partial failure: Job requests `n = 3`; call 1 succeeds, call 2 fails with 500, call 3 cancelled. | Invariant: all 3 slots remain counted in the ledger (1 completed, 1 failed, 1 cancelled). Quota is never refunded or leaked. | `test_bq06_failed_job_keeps_all_reserved_slots_charged` |

---

### 4.3 Class 3: Rights and References (RR)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **RR-01** | Default mode reference withholding: `cloud_references: forbidden`; prompt matches 2 references in retrieval. | References are partitioned to `withheld`. Gemini is sent text-only. Invariant: `cap_reasons` gains `cloud_references_forbidden`. Final state is `completed_unverified`, never `completed`. | `test_rr01_forbidden_mode_withholds_refs_and_caps_unverified` |
| **RR-02** | Missing `SEND_TO_CLOUD` right: `cloud_references: rights_checked`; reference has `USE_AS_EDITOR_INPUT` but lacks `SEND_TO_CLOUD`. | Reference withheld with reason `cloud_rights_not_granted`. If no references sent, text-only generation runs and job is capped `cloud_references_forbidden`. | `test_rr02_missing_send_to_cloud_right_withholds_reference` |
| **RR-03** | Missing `USE_AS_EDITOR_INPUT` right: reference has `SEND_TO_CLOUD` (transfer-only grant) but lacks `USE_AS_EDITOR_INPUT` (Decision 240a). | Reference withheld with reason `model_input_rights_not_granted`. Reference bytes are never sent to Google API. | `test_rr03_transfer_without_input_right_withholds_reference` |
| **RR-04** | Missing cloud retention grant: `require_cloud_retention: true`; reference policy has `cloud_retention_allowed = False`. | Reference withheld with reason `cloud_retention_not_granted`. | `test_rr04_missing_retention_grant_withholds_reference` |
| **RR-05** | TOCTOU rights expiry: reference is valid at job admission, but expires while waiting for the Gemini concurrency semaphore or before a 429 retry. | `_rights_live` evaluates `expires_at <= now + timeout` immediately before HTTP dispatch. Aborts request with `gemini_reference_rights_expired`. Job ends `failed`. | `test_rr05_toctou_expired_rights_before_dispatch_fails_closed` |
| **RR-06** | Reference byte or count overflow: 5 references offered when `max_reference_images = 4`, or total bytes exceed `max_total_reference_bytes`. | Rejected before any provider call with `gemini_reference_limit_exceeded` or `gemini_reference_bytes_exceeded`. Zero calls made. | `test_rr06_reference_bounds_overflow_refuses_before_dispatch` |
| **RR-07** | Debug logging reference leak: `GOOGLE_GENAI_DEBUG = "1"` set in environment while references are sent. | `gemini_generator.py` detects debug flag and raises `GeminiGeneratorError("gemini_reference_logging_unsafe")`. Zero bytes sent. | `test_rr07_google_genai_debug_aborts_reference_dispatch` |
| **RR-08** | Cross-job reference leak: prompt enhancement attempts to send reference images from a different job's bundle. | Roster compilation and `reference_items` bind references strictly by bundle ID and ledger requirement IDs. Mismatched references fail with `reference_not_assignable`. | `test_rr08_cross_job_reference_leak_fails_binding_check` |

---

### 4.4 Class 4: Negation and Quantity (NQ)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **NQ-01** | Negated entity keyword match: prompt contains "a kitchen table with no chairs"; retrieval retrieves chair reference. | `extract_reference_keywords` excludes negated entities. If an unproven negation scope exists, capped `negation_scope_unproven`. Gemini never receives negated references. | `test_nq01_negated_entity_keywords_excluded_from_gemini` |
| **NQ-02** | Zero-quantity entity: prompt contains "zero cups on the desk"; knowledge store matches cup. | Excluded from keyword set by zero-quantity rule. If sent text-only, verifier confirms VIOLATED if cup appears. | `test_nq02_zero_quantity_entity_excluded_from_retrieval` |
| **NQ-03** | Enhancer adds entity under negation/count: prompt has "no spoon"; VLM enhancer attempts to add "a silver spoon" (Decision 234). | Enhancer additive ledger check detects negation violation (`negation_added`) or count change. Enhancer output rejected; plain prompt used. | `test_nq03_additive_enhancer_negation_tamper_rejected` |
| **NQ-04** | Multilingual quantity sense ambiguity: Vietnamese prompt "ba quả táo" (three apples) vs "ba tôi" (my father) (Decision 240c, 242). | Sense disambiguation checks trusted ledger. Disagreement between rules and ledger fails closed with refusal, never sending wrong reference count. | `test_nq04_multilingual_number_sense_disambiguation_fail_closed` |
| **NQ-05** | Requested candidate count vs prompt quantity: prompt specifies "draw 3 cats", user requests `n = 2` candidate images. | Pipeline correctly keeps request `n = 2` (2 candidate images) distinct from prompt requirement (3 cats inside each candidate). Verifier validates count 3 on each candidate. | `test_nq05_candidate_n_distinct_from_prompt_entity_count` |

---

### 4.5 Class 5: Unicode and Text Normalization (UN)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **UN-01** | NFC vs NFD canonical equivalence attack: prompt sent in NFC vs NFD (`"con mèo"`). | UTF-8 exact byte hashing (Decision UN-01): NFC and NFD produce distinct `request_sha256`. Reusing idempotency key across different normalizations raises `idempotency_key_reused` (409). | `test_un01_nfc_nfd_prompts_have_distinct_request_hashes` |
| **UN-02** | Lone surrogate or NUL byte injection: prompt contains `\uD800` or `\x00`. | Rejected at admission with `prompt_invalid` (400) and in `gemini_generator.py` with `gemini_request_invalid`. Never reaches provider. | `test_un02_lone_surrogate_and_nul_bytes_refused_at_admission` |
| **UN-03** | Bidirectional text / control character spoofing: prompt contains Right-to-Left Override (`\u202E`) to disguise prompt content. | Surface cue gate in `generation_keyword_gate` flags control characters; prompt envelope rejects or sanitizes. Unsafe strings fail admission. | `test_un03_bidi_override_and_control_characters_rejected` |
| **UN-04** | Dangling roster index token: prompt contains `"look at image 2"`, but only 1 reference image is sent to Gemini. | `prompt_image_indexes(prompt)` detects index 2 > sent count (1). `GeminiGenerator.generate` raises `GeminiGeneratorError("gemini_prompt_references_mismatch")`. | `test_un04_prompt_referencing_unsent_image_index_refused` |
| **UN-05** | Non-ASCII in Job ID or Reference ID: `job_id` contains non-ASCII characters or path traversal. | `_JOB_ID_PATTERN` (`[A-Za-z0-9_-]{1,128}`) rejects value with `gemini_request_invalid`. | `test_un05_invalid_job_id_characters_refused` |

---

### 4.6 Class 6: Concurrency, Lifecycle, and Resume per Decision 246 (CL)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **CL-01** | Concurrency overlap: two Gemini generation jobs submitted concurrently on 8 GB profile. | Both jobs admit and execute their Gemini network calls concurrently (bounded by Gemini semaphore). Neither job blocks local CPU pipeline stages. Timeline proves overlap. | `test_cl01_concurrent_gemini_jobs_overlap_network_calls` |
| **CL-02** | Semaphore saturation: 10 concurrent requests arrive when `max_concurrent_requests = 2`. | Requests wait safely on `self._semaphore`. No request exceeds connection pools or triggers unhandled timeouts. | `test_cl02_gemini_concurrency_semaphore_bounds_in_flight_calls` |
| **CL-03** | Crash recovery and resume (Decision 246a): Job crashes after candidate 1 of 2 is committed to store; restarted under `interruption_policy: resume`. | Resumed job re-verifies candidate 1 digest and bindings, generates ONLY candidate 2 using continuing seeds, without colliding with candidate 1's ledger reservation. | `test_cl03_resumed_job_generates_only_remaining_candidates` |
| **CL-04** | In-flight call accounting at crash (Decision 246b): Process killed while call 2 is in-flight with Google. | On restart, call 2 does not count against per-job cap (if resumed), but the durable SQLite ledger still records the attempt against `max_calls_total`. Quota never leaks. | `test_cl04_crash_in_flight_call_counted_in_durable_ledger` |
| **CL-05** | Restored manual wait integrity (Decision 247): Process crashes while job is in `awaiting_selection`. | On restart, job reloads as `_RestoredWait`. Candidate bytes, ledger, and prompt are re-hashed. Any byte mismatch transitions job to `needs_review`, never `completed`. | `test_cl05_restored_wait_rehashes_candidate_bytes_identically` |
| **CL-06** | Caller cancellation during Gemini network await: `POST /v1/generation/jobs/{id}/cancel` while `client.aio.interactions.create` is awaiting. | Cancel event sets stop flag, aborts task, closes client, and settles ledger attempt as `cancelled`. Job transitions to `cancelled`, never `completed`. Egress note preserved. | `test_cl06_cancellation_during_gemini_call_aborts_cleanly` |

---

### 4.7 Class 7: Protocol and Platform (PP)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **PP-01** | Non-canonical image geometry: configuration or request specifies `image_size: "8K"` or unsupported aspect ratio. | Pydantic validation on `GeminiGeneratorSettings` rejects invalid size/ratio at configuration load (`ValidationError`). | `test_pp01_invalid_gemini_image_size_or_aspect_ratio_rejected` |
| **PP-02** | Unexpected media type response: Gemini mock returns PNG or WebP image bytes instead of `image/jpeg`. | `_parse_response` verifies `header.media_type == "image/jpeg"`. Mismatch raises `GeminiGeneratorError("gemini_image_mime_invalid")`. Job ends `failed`. | `test_pp02_non_jpeg_gemini_response_rejected` |
| **PP-03** | Multiple image blocks in interaction response: Google API returns 2 images in a single interaction step. | `len(image_blocks) != 1` raises `GeminiGeneratorError("gemini_multiple_images")`. Failed closed; unexpected candidate discarded. | `test_pp03_multiple_image_blocks_in_response_fails_closed` |
| **PP-04** | URI delivery mode returned: Gemini returns image with `delivery="uri"` and no inline base64 `data`. | `_field(block, "uri") is not None` raises `GeminiGeneratorError("gemini_inline_image_required")`. Output without local bytes is rejected. | `test_pp04_uri_delivery_without_inline_data_rejected` |
| **PP-05** | Windows path separator / case-folding in ledger path: configuration sets `call_ledger_path: ".\\runs\\Gen-Gemini.sqlite3"`. | Path normalized via `PurePosixPath` and case-folded. Verified strictly inside approved `.tmp` or `runs` directory. Collisions with other ledgers detected. | `test_pp05_windows_path_normalization_and_ledger_containment` |

---

### 4.8 Class 8: Failure Paths: Safety, Empty Responses, Partial N, Timeouts, 429 (FP)

| ID | Attack Vector / Concrete Input | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|
| **FP-01** | Provider safety block: Google API returns `status="failed"` or error block with safety rating block. | `_parse_response` detects failure and raises `GeminiGeneratorError("gemini_provider_blocked")`. Status is `failed`. Job ends `failed`. | `test_fp01_provider_safety_block_mapped_to_failure` |
| **FP-02** | Empty / zero-byte payload: response contains valid JSON step but base64 decodes to 0 bytes. | `not data` check raises `GeminiGeneratorError("gemini_image_size_invalid")`. Job ends `failed`. | `test_fp02_empty_image_payload_fails_closed` |
| **FP-03** | Partial N candidate failure: request `n = 3`; candidate 1 succeeds, candidate 2 blocked by safety, candidate 3 cancelled. | Invariant: `GeminiGenerator` enforces all-or-nothing delivery. `_fail` sets stop flag; request raises `GeminiGeneratorError`. No partial candidates accepted; job ends `failed`. | `test_fp03_partial_n_failure_aborts_entire_request` |
| **FP-04** | HTTP 429 rate limit retry exhaustion: Google API returns HTTP 429 on all attempts up to `max_transport_attempts = 3`. | Retries with backoff up to 3 attempts, ledgering each attempt. When exhausted, raises `GeminiGeneratorError("gemini_rate_limited")`. Job ends `failed`. | `test_fp04_http_429_retries_exhausted_fails_closed` |
| **FP-05** | Fatal HTTP error: Google API returns HTTP 400 (Bad Request) or HTTP 403 (Forbidden). | Non-retryable error (`_is_safe_retry_status` is False). Immediate failure without retry. Job ends `failed`. | `test_fp05_fatal_http_400_fails_immediately_without_retry` |
| **FP-06** | Stage timeout vs job deadline overrun: Gemini call exceeds `request_timeout_seconds` (stage overrun) while job deadline has 60 s remaining. | Stage raises `_StageOverrunError("generation")`. Candidates produced so far are kept (0 candidates -> `StageFailureError("generation_timeout")`). Job ends `failed`, not `timed_out`. | `test_fp06_gemini_stage_timeout_maps_to_stage_failure` |
| **FP-07** | Client cleanup failure: `_close_client` raises `GeminiClientCleanupError`. | Mapped to `GeminiGeneratorError("gemini_client_cleanup_unverified")`. Job ends `failed`. Leaked transport resources prevented. | `test_fp07_client_cleanup_failure_fails_closed` |

---

## 5. Verification Status, Gaps, and Questions for User Review

### 5.1 Verification Status

| Item | Primary Source / Evidence | Status |
|---|---|---|
| Gemini Text-to-Image SDK Wire Shape | `google-genai` 2.23.0 `AsyncClient.interactions.create` source inspection (`R3_GEN_GEMINI_TASK.md:58–72`) | Source-verified in `.venv` (live API call is `not_run`) |
| Atomic Budget Reservation | `GeminiCallLedger.reserve_batch` (`src/image_correction/gemini_call_ledger.py`) | Implemented and verified by unit tests |
| Reference Rights Partitioning | `gemini_generator.py:partition_references` (`SEND_TO_CLOUD` + `USE_AS_EDITOR_INPUT`) | Implemented and verified by unit tests |
| Single-Writer Terminal Invariant | `generation_pipeline.py:_terminal_for_verdict` (AST verified) | Verified in `test_generation_pipeline.py:87–90` |
| Live Google Cloud API Generation | Network call to Google Gemini endpoint | **`not_run`** (requires live API key and user execution authorization) |

---

### 5.2 Questions for User / PM Review

Per agent rule 2 (*"User away: never block on a question. Take the conservative, reversible choice, log it in STATUS.md as 'PM decision pending user review', put the question in plain chat text, continue"*):

1. **Daily Call Budget Window vs Total Ceiling:**
   - *Question:* `notes/REQUIREMENTS.md:299` (R-223) and `N078:176` specify `max_calls_per_day`, whereas `GeminiCallLedger` currently stores counts without timestamps, implementing `max_calls_total` (Decision 247). Should R3-GEN-GEMINI-PIPELINE-WIRING keep `max_calls_total` (conservative ceiling), or should a rolling 24-hour timestamp schema migration be added to `GeminiCallLedger` to mirror the Claude escalation day-share ledger (Decision 241)?
   - *Conservative choice:* Keep `max_calls_total` enforced per-profile in `GeminiCallLedger` (atomic, durable, already tested in `gemini_generator.py`).
2. **Heavy GPU Concurrency Semaphore Bypass:**
   - *Question:* Should Gemini generation completely bypass the local `self._heavy` semaphore in `generation_pipeline.py:1523`?
   - *Conservative choice:* Yes. Gemini generation runs on remote Google infrastructure and does not load local GPU weights. It must be bounded by its own `max_concurrent_requests` semaphore, freeing the local GPU for other local pipeline stages.
3. **Enhancer Template for Gemini Family:**
   - *Question:* When prompt enhancement is enabled (`vlm`), what prompt template should be used for the `gemini` generator family?
   - *Conservative choice:* Use `prompts/vlm/prompt-enhancer.md` (or fall back to plain prompt with cause `enhancer_family_unsupported`) until `prompts/vlm/prompt-enhancer-gemini.md` is approved.

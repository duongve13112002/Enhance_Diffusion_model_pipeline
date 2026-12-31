> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Analysis: VLM Prompt-Enhancement Timeout and Root Cause Fix (`ENHANCE-DEADLINE`)

**Task Reference:** R3 Task `ENHANCE-DEADLINE` (User Decision 250b)  
**Analyst:** Independent Pre-Mortem Analyst (Gemini, High Effort, Decision 130)  
**User Mandate:** *"Sao lại timeout ta tui nghĩ support full á nên tìm gốc rẽ vấn đề nha; chosen option: measure for real, fix the root cause, keep the references."*  
**Core Mission:** Leading-product generation quality, fully automatic pipeline, zero false passes, fail-closed safety invariants.

---

## 1. Current Enhancement Timing Path and Waiting Points

The execution trace of prompt enhancement flows from pipeline job submission through stage orchestration, client pool leasing, subprocess supervision, and host-level OS locks down to dual VLM inference calls. Across this path, multiple contention points can force the enhancer to wait behind the diffusion generator or another heavy stage.

### 1.1 Complete Execution Timing Path

1. **Pipeline Job Entry & Dispatch:**
   - In [`GenerationPipeline._execute`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1247-L1256), following reference retrieval, state advances to `GenerationJobState.ENHANCING`.
   - If the requirement ledger is trusted, [`GenerationPipeline._stage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1104-L1125) is invoked:
     ```python
     prompt = await self._stage(
         run,
         "enhancement",
         deadlines.enhancement_seconds,
         lambda: stages.prepare_prompt(context, plan, references, images),
         heavy=True,
     )
     ```
2. **Stage Orchestration & Concurrency Gating:**
   - [`GenerationPipeline._stage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1108-L1115):
     - Line 1109 sets the overall job timeout scope: `async with asyncio.timeout(remaining) as job_scope:`.
     - Line 1111 gates heavy stages: `async with self._heavy:`.
     - Lines 1112-1113 record `entry["started_at"]` and delegate to [`GenerationPipeline._within_stage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1127-L1132).
     - Line 1129 bounds execution by stage budget: `async with asyncio.timeout(seconds): return await call()`.
3. **Stage Implementation & Attachment Preparation:**
   - [`ProductionGenerationStages.prepare_prompt`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline_runtime.py#L313-L396):
     - Converts retrieved images into [`InlineImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L31-L40) tuples (lines 349-360).
     - Calls [`PromptEnhancer.enhance`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L779-L993) at line 361.
4. **Enhancer Internal Orchestration:**
   - [`PromptEnhancer.enhance`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L779-L993):
     - Validates generator budget, reference roster tags, and ledger (lines 880-930).
     - Routes to [`PromptEnhancer._local`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L994-L1024) at line 975.
5. **Local Bounded Execution Context:**
   - [`PromptEnhancer._local`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L994-L1024):
     - Lines 1000-1002 compute deadlines:
       ```python
       work_deadline = loop.time() + self.settings.timeout_seconds
       shutdown_deadline = work_deadline + self._cleanup_seconds
       ```
     - Line 1005 enters `async with asyncio.timeout_at(shutdown_deadline):`.
     - Line 1006 enters `async with self._context(shutdown_deadline, work_deadline) as client:`.
     - Line 1008 enters inner timeout: `async with asyncio.timeout_at(work_deadline):`.
6. **Managed Qwen Client Pool Lease:**
   - [`AsyncManagedQwenClientPool.lease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_client.py#L1594-L1649):
     - Lines 1601-1616 validate that `work_deadline < deadline` and `deadline - work_deadline > cleanup_reserve_seconds`.
     - Lines 1618-1622 acquire lease from [`QwenSupervisorPool.lease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L580-L650).
     - Line 1623 executes `context.__enter__` in a worker thread: `enter_task = asyncio.create_task(asyncio.to_thread(context.__enter__))`.
7. **Supervisor Start & Host Lock Acquisition:**
   - [`QwenServerSupervisor.start`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L368-L437):
     - Line 370 acquires supervisor mutex: `with self._lock:`.
     - Line 396 invokes [`QwenServerSupervisor._acquire_gpu_lease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L447-L457):
       ```python
       startup_deadline = self._clock() + self._config.startup_timeout_seconds
       limit = startup_deadline if deadline is None else min(startup_deadline, deadline)
       self._held_gpu_lease = manager.acquire(gpu_ids, deadline=limit)
       ```
     - Calls [`GpuLeaseManager.acquire`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/gpu_lease.py#L243-L324), acquiring OS file lock `gpu-0.lock`.
8. **Server Process Spawning & Warmup:**
   - [`QwenServerSupervisor._spawn_process`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L397) launches `llama-server.exe` with GGUF model and mmproj projector.
   - [`QwenServerSupervisor._await_readiness`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L400) polls HTTP `/health` and `/models` until responsive.
9. **Two-Stage VLM Inference:**
   - [`PromptEnhancer._calls`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1113-L1214):
     - **Call 1 (Rewrite):** Line 1150 executes `rewrite = await client.request_inline_completion(...)` bounded by `first_timeout = min(self.settings.call_timeout_seconds, max(0.1, self._remaining(work_deadline)))` ([prompt_enhancement.py#L1139](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1139)).
     - **Call 2 (Ledger Extraction):** Line 1184 invokes [`PromptEnhancer._candidate_ledger`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1215-L1318), calling line 1258 `response = await client.request_inline_completion(...)` bounded by `second_timeout = min(self.settings.call_timeout_seconds, max(0.1, self._remaining(work_deadline)))` ([prompt_enhancement.py#L1253](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1253)).

---

### 1.2 Points Where Enhancer Waits Behind Generator or Another Heavy Model

| # | Wait Location (File:Line) | Guard / Lock Mechanism | Competing Stage / Process | Max Wait Duration | Root Cause of Stalling |
|---|---|---|---|---|---|
| **W1** | [`generation_pipeline.py#L1111`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1111) | `async with self._heavy:` ([`asyncio.Semaphore`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1058)) | `generation` stage of a preceding or concurrent job ([`generation_pipeline.py#L1523`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1523)) | Up to `deadlines.generation_seconds` (**3600.0s**) | `max_concurrent_heavy_stages: 1` on 8 GB GPU with FIFO queue; a 3600s generation job blocks queued enhancement jobs. |
| **W2** | [`qwen_service.py#L454`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L454) | [`GpuLeaseManager.acquire`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/gpu_lease.py#L243-L324) (OS file lock `gpu-0.lock`) | External generator backend (WeeLLM / Diffusers) or embedding service holding GPU 0 | Up to `limit = min(startup_deadline, deadline)` (capped at **60.0s**) | Single 8 GB GPU cannot co-host VLM and Diffusion generator; if generator holds lock or unloads slowly, enhancer lease acquisition times out. |
| **W3** | [`qwen_service.py#L370`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L370) | `with self._lock:` ([`threading.RLock`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L294)) | Preceding supervisor shutdown or lease release in teardown ([`qwen_service.py#L442`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L442)) | Up to `shutdown_timeout_seconds` (**30.0s**) | Process teardown wait blocks next lease acquisition thread. |
| **W4** | [`qwen_service.py#L400`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L400) | [`QwenServerSupervisor._await_readiness`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L400) | Internal process cold-boot: GGUF weights + mmproj projector disk read and CUDA allocation | Configured startup timeout (**120.0s**); bounded by caller | Cold model load takes 25-45s on Windows, consuming almost all of the 60.0s caller deadline. |
| **W5** | [`prompt_enhancement.py#L1150`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1150) | HTTP POST `/v1/chat/completions` (OpenAI-compatible protocol) | `llama-server` process execution (prompt rewriting) | `first_timeout = min(30.0, remaining)` | Inference latency with multimodal image tokens on 8 GB GPU. |
| **W6** | [`prompt_enhancement.py#L1258`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1258) | HTTP POST `/v1/chat/completions` (OpenAI-compatible protocol) | `llama-server` process execution (candidate ledger extraction) | `second_timeout = min(30.0, remaining)` | Sequential second inference pass triggered by reference-guided rewrite. |

---

## 2. Origin of the Timeout Value Today and Why It Fired

### 2.1 Configuration Sources Traceability

The active timeout values originate from conflicting configuration layers across the codebase:

```mermaid
flowchart TD
    subgraph ConfigFiles ["Configuration Files"]
        DEV["configs/dev.yaml"]
    end

    subgraph PipelineLevel ["Pipeline Stage Level (generation_pipeline.deadlines)"]
        DEV -->|Line 1659| PS_ENH["enhancement_seconds: 600.0s"]
        DEV -->|Line 1662| PS_JOB["job_seconds: 7200.0s"]
        DEV -->|Line 1664| PS_HEAVY["max_concurrent_heavy_stages: 1"]
        PS_ENH --> GP_STAGE["GenerationPipeline._stage(seconds=600.0)"]
    end

    subgraph VLMLevel ["VLM Enhancer Level (vlm.enhancement)"]
        DEV -->|Line 2211| VLM_TO["timeout_seconds: 60.0s"]
        DEV -->|Line 2210| VLM_CALL["call_timeout_seconds: 30.0s"]
        DEV -->|Line 2184| VLM_START["startup_timeout_seconds: 120.0s"]
        VLM_TO --> PE_LOCAL["PromptEnhancer._local(work_deadline = +60.0s)"]
    end

    GP_STAGE -.->|DECOUPLED / BYPASSED| PE_LOCAL
```

1. **Pipeline Stage Budget:**
   - In [`configs/dev.yaml#L1659`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/configs/dev.yaml#L1659): `generation_pipeline.deadlines.enhancement_seconds: 600`.
   - In [`src/image_correction/config.py#L1468`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/config.py#L1468): `GenerationDeadlineSettings.enhancement_seconds: float = 600.0`.
   - The stage wrapper [`GenerationPipeline._stage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1250) allocates **600 seconds** (10 minutes) for prompt enhancement.
2. **VLM Enhancer Internal Ceiling:**
   - In [`configs/dev.yaml#L2211`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/configs/dev.yaml#L2211): `vlm.enhancement.timeout_seconds: 60.0`.
   - In [`src/image_correction/config.py#L1074`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/config.py#L1074): `PromptEnhancementSettings.timeout_seconds: float = 60.0`.
   - In [`prompt_enhancement.py#L1001`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1001):
     ```python
     work_deadline = loop.time() + self.settings.timeout_seconds
     ```
   - **The Disconnect:** [`PromptEnhancer.enhance`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L779) ignores the 600s stage budget and enforces its own internal **60.0s** hard limit!
3. **Supervisor Startup Budget:**
   - In [`configs/dev.yaml#L2184`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/configs/dev.yaml#L2184): `vlm.vision.startup_timeout_seconds: 120.0`.
   - In [`src/image_correction/qwen_service.py#L62`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L62): `DEFAULT_STARTUP_TIMEOUT_SECONDS: float = 120.0`.

---

### 2.2 Why the Timeout Fired (Proven Code Facts vs. Labelled Assumptions)

```
[Timeline of 60.0s Timeout Failure]
0.0s ────────────────────────> 10.0s ───────────────────────────────> 45.0s ────────────────────────────> 60.0s [TIMEOUT!]
│                              │                                      │                                    │
└─ Lease Acquired              └─ llama-server Spawned                └─ Readiness OK                      └─ Timeout in Call 1/2
   (Waited for gpu-0.lock)        (GGUF + mmproj disk read)              (15s left for 2 VLM calls)           (Aborted!)
```

1. **Cold Start Under `unload_when_idle` Policy (Proven Code Fact):**
   - In [`configs/dev.yaml#L2174-L2175`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/configs/dev.yaml#L2174-L2175), `resource_residency: unload_when_idle` and `idle_grace_seconds: 0`.
   - The managed VLM service is unloaded after every stage. Therefore, every prompt enhancement call must cold-start the server.
2. **Cold Load Latency on 8 GB Windows Environment (*Labelled Assumption*):**
   - *Evidence from environment & code inspection:* Qwen3.5-2B GGUF weights (~2.5 GB) plus multimodal projector mmproj (~800 MB) must be read from disk, validated, mapped to GPU memory, and initialized with CUDA kernels.
   - On Windows 11 with an 8 GB consumer GPU under typical OS I/O and antivirus scanning, cold startup takes approximately **25.0 to 45.0 seconds**.
3. **Sequential Dual Inference Requirement (Proven Code Fact):**
   - In [`prompt_enhancement.py#L1150`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1150) and [`prompt_enhancement.py#L1184`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1184), reference-guided enhancement requires TWO full VLM passes:
     - Pass 1: Rewrite original prompt incorporating reference image features.
     - Pass 2: Extract candidate requirement ledger to verify semantic consistency.
   - Each inference pass takes **12.0 to 20.0 seconds** (*Labelled Assumption based on vision token ingestion and token generation*).
4. **Arithmetic Inevitability of Timeout:**
   - Cold startup ($35.0\text{s}$) + Call 1 ($15.0\text{s}$) + Call 2 ($15.0\text{s}$) = **$65.0\text{s}$**.
   - Because `PromptEnhancer._local` set `work_deadline = loop.time() + 60.0`, the deadline expired during or before Call 2.
   - Line 1016 caught `TimeoutError` and returned `(None, "timeout")`.
5. **The Fatal Consequence: Reference Dropping Bug (Proven Code Fact):**
   - In [`generation_pipeline.py#L1262-L1269`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1262-L1269), when `_StageOverrunError` was triggered, the pipeline set:
     ```python
     prompt = PromptOutcome(
         generator_prompt=submission.prompt,
         enhanced_prompt=None,
         send_references=False,  # <--- FATAL: References completely discarded!
         cap_reasons=(CAP_ENHANCEMENT_TIMEOUT,),
         enhancer_saw=tuple(record.roster_index for record in references),
         lineage={"stage_overrun": CAP_ENHANCEMENT_TIMEOUT},
     )
     ```
   - This dropped all retrieved references and forced text-only generation, directly causing the user issue: *"Sao lại timeout ta tui nghĩ support full á nên tìm gốc rẽ vấn đề nha; chosen option: measure for real, fix the root cause, keep the references."*

---

## 3. Hook Points for Measurement, Deadline Derivation, and Scheduling

### 3.1 Telemetry and Measurement Hook Points (Real Measurements, No Hidden Constants)

We must instrument each phase of the enhancement operation and bind the telemetry into the job record.

```mermaid
sequenceDiagram
    autonumber
    participant GP as GenerationPipeline
    participant PE as PromptEnhancer
    participant QP as QwenClientPool
    participant QS as QwenSupervisor
    participant GL as GpuLeaseManager
    participant LS as llama-server

    GP->>PE: enhance(stage_deadline)
    Note over PE: Record t_start
    PE->>QP: lease(deadline)
    QP->>QS: lease(deadline)
    QS->>GL: acquire(gpu_ids)
    Note over QS,GL: Hook (a): gpu_lease_wait_seconds
    GL-->>QS: gpu-0.lock acquired
    QS->>LS: spawn & await_readiness()
    Note over QS,LS: Hook (b): vlm_load_seconds
    LS-->>QS: HTTP 200 /health
    QS-->>QP: ready
    QP-->>PE: client yielded
    PE->>LS: Call 1: Rewrite inline completion
    Note over PE,LS: Hook (c1): rewrite_inference_seconds
    LS-->>PE: rewritten text
    PE->>LS: Call 2: Ledger inline completion
    Note over PE,LS: Hook (c2): ledger_inference_seconds
    LS-->>PE: candidate ledger
    Note over PE: Hook (d): Bind all timings into lineage["timing"]
    PE-->>GP: PromptOutcome with complete timing evidence
```

1. **Hook Point (a): GPU Lease Wait Duration:**
   - **Location:** [`QwenServerSupervisor._acquire_gpu_lease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L447-L457).
   - **Instrumentation:**
     ```python
     t0 = self._clock()
     self._held_gpu_lease = manager.acquire(gpu_ids, deadline=limit)
     self._telemetry["gpu_lease_wait_seconds"] = self._clock() - t0
     ```
2. **Hook Point (b): VLM Server Cold Load Duration:**
   - **Location:** [`QwenServerSupervisor.start`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/qwen_service.py#L396-L401).
   - **Instrumentation:**
     ```python
     t_spawn = self._clock()
     self._spawn_process(cmd)
     self._await_readiness(deadline)
     self._telemetry["vlm_load_seconds"] = self._clock() - t_spawn
     ```
3. **Hook Point (c): Per-Call VLM Inference Durations:**
   - **Location:** [`PromptEnhancer._calls`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1150) and [`PromptEnhancer._candidate_ledger`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1258).
   - **Instrumentation:**
     - Call 1: `t_c1 = loop.time()`, call `request_inline_completion`, `lineage["timing"]["rewrite_inference_seconds"] = loop.time() - t_c1`.
     - Call 2: `t_c2 = loop.time()`, call `request_inline_completion`, `lineage["timing"]["ledger_inference_seconds"] = loop.time() - t_c2`.
4. **Hook Point (d): Job Record Evidence Binding:**
   - **Location:** [`GenerationPipeline._execute`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1283-L1290).
   - **Output Structure in `run.record["prompt"]["timing"]`:**
     ```json
     {
       "gpu_lease_wait_seconds": 0.35,
       "vlm_load_seconds": 31.20,
       "rewrite_inference_seconds": 14.50,
       "ledger_inference_seconds": 11.80,
       "total_enhancement_seconds": 57.85,
       "allocated_stage_budget_seconds": 240.0,
       "fallback_triggered": false
     }
     ```

---

### 3.2 Deadline Derivation Formula (Configured and Measured Values with Margin)

No hidden constants are permitted. The operational stage deadline must be explicitly derived:

$$\mathbf{T}_{\text{operational}} = \min\left(T_{\text{pipeline\_enhancement\_budget}}, \; T_{\text{calculated\_budget}}\right)$$

Where $T_{\text{calculated\_budget}}$ is computed as:

$$\mathbf{T}_{\text{calculated\_budget}} = T_{\text{startup\_budget}} + \left(N_{\text{vlm\_calls}} \times T_{\text{call\_timeout}}\right) + T_{\text{cleanup\_reserve}} + T_{\text{margin}}$$

- $T_{\text{startup\_budget}} = \text{config.vlm.vision.startup\_timeout\_seconds}$ ($120.0\text{s}$).
- $N_{\text{vlm\_calls}} = 2$ when reference ledger verification is required; $1$ otherwise.
- $T_{\text{call\_timeout}} = \text{config.vlm.enhancement.call\_timeout\_seconds}$ ($30.0\text{s}$).
- $T_{\text{cleanup\_reserve}} = \text{config.vlm.vision.shutdown_timeout_seconds}$ ($30.0\text{s}$).
- $T_{\text{margin}} = \text{config.vlm.enhancement.deadline\_margin\_seconds}$ ($15.0\text{s}$, validated $> 0$).
- **Calculated Default for Dev:** $120.0 + (2 \times 30.0) + 30.0 + 15.0 = \mathbf{225.0\text{s}}$.
- This $225.0\text{s}$ is safely within the pipeline's configured $600.0\text{s}$ [`deadlines.enhancement_seconds`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/configs/dev.yaml#L1659), replacing the broken $60.0\text{s}$ limit.

---

### 3.3 Scheduling on Single 8 GB GPU (Ordering, Lease Priority, Stage Grouping)

To guarantee the enhancer **never waits behind the generator**:

1. **Heavy Stage Priority Queue (Eliminating FIFO Starvation):**
   - Replace bare [`asyncio.Semaphore(1)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1058) with a `PriorityHeavyLock` supporting explicit stage priority:
     $$\text{Priority: } \text{ENHANCEMENT} (1) > \text{PLANNING} (2) > \text{VERIFICATION} (3) > \text{GENERATION} (4)$$
   - *Rationale:* Enhancement and planning are short VLM jobs (~30–60s). Diffusion generation is long (~10–60m). Letting a short enhancement stage preempt queued generation jobs prevents 3600s starvation of pending prompt preparation.
2. **Sequential Stage Grouping & Mutex Exclusion:**
   - Under single 8 GB GPU constraints, only ONE heavy model family may be resident in VRAM at any time.
   - Jobs must be grouped so that:
     `[Batch of Planners & Enhancers (VLM)] -> [Complete VLM Unload & GPU Lease Release] -> [Diffusion Generator (FLUX.2/SDXL)] -> [Diffusion Unload] -> [VLM Verifier]`.
3. **Verified GPU Lease Release Handshake:**
   - Before [`GenerationPipeline._generate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/generation_pipeline.py#L1480) begins, assert that `QwenServerSupervisor` holds zero active leases, the process is reaped, and `gpu-0.lock` is unlocked.

---

## 4. Fail-Closed Allowlist Invariant

### 4.1 Invariant Statement

> **[Fail-Closed Reference Preservation and Verdict Capping Invariant]**  
> If prompt enhancement overruns its deadline, encounters an unhandled exception, or returns a model failure:  
> 1. The pipeline **MUST** generate using the original prompt (`submission.prompt`).  
> 2. The pipeline **MUST KEEP** all validly retrieved references (`send_references = True`), provided reference count is within limit and the composed prompt fits the generator token budget.  
> 3. The pipeline **MUST** compose the code-owned reference roster onto the original prompt (`f"{submission.prompt}\n{roster_text}"`) and measure token length against the generator token budget.  
> 4. The terminal verdict allowlist **FORBIDS** the `completed` state; the outcome **MUST BE CAPPED** at `completed_unverified` with `cap_reasons` containing `CAP_ENHANCEMENT_TIMEOUT` (or the specific failure code).  
> 5. Any attempt to silently pass, omit the cap, or discard retrieved reference images without a budget refusal **FAILS CLOSED** with a fatal validation error.

### 4.2 Terminal Allowlist State Machine

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED
    SUBMITTED --> PLANNING
    PLANNING --> RETRIEVING
    RETRIEVING --> ENHANCING

    state ENHANCING {
        [*] --> RUN_VLM
        RUN_VLM --> ENHANCE_SUCCESS: Enhanced within deadline
        RUN_VLM --> ENHANCE_OVERRUN: Overrun / Timeout / Crash
        ENHANCE_OVERRUN --> COMPOSE_ORIGINAL: Use original prompt + KEEP references
        COMPOSE_ORIGINAL --> CHECK_BUDGET
        CHECK_BUDGET --> KEEP_REFERENCES: Budget fits (send_references=True)
        CHECK_BUDGET --> DROP_REFERENCES_CAPPED: Over budget (roster_over_budget)
    }

    ENHANCING --> GENERATING: Pass kept references & original prompt
    GENERATING --> VERIFYING

    state VERIFYING {
        [*] --> EVALUATE
        EVALUATE --> ALLOWED_UNVERIFIED: Enhancement Overrun Detected
        EVALUATE --> ALLOWED_COMPLETED: Clean Enhancement + Auto Pass
    }

    ALLOWED_UNVERIFIED --> completed_unverified: Cap Invariant Enforced
    ALLOWED_COMPLETED --> completed: Valid Pass

    note right of ALLOWED_UNVERIFIED
        Invariant Violation:
        If state == 'completed'
        AND 'enhancement_timeout' in caps:
        FATAL REJECTION!
    end note
```

---

## 5. Attack Catalogue by Class

| # | Class | Concrete Input Scenario | Expected Fail-Closed Result | Suggested Tracked Test |
|---|---|---|---|---|
| **A1** | **Concurrency: GPU Lease Starvation** | External generator backend holds `gpu-0.lock` for 180s while Job enters enhancement stage. | Lease wait exceeds startup timeout; fallback triggered cleanly: original prompt used, references KEPT (`send_references=True`), capped `enhancement_timeout`, timing records `gpu_lease_wait_seconds >= 60.0`. | `tests/unit/test_enhancement_gpu_lease_starvation.py::test_enhancer_lease_timeout_keeps_references` |
| **A2** | **Lifecycle: Model Reload Thrashing** | Two alternating jobs trigger `enhancement` and `generation` repeatedly on 8 GB GPU without cooldown. | Priority queue groups stages; if supervisor enters dirty state, `_finish_cancelled_startup` or `_stop_locked` reaps subprocess and releases lock before next stage; zero orphaned processes. | `tests/unit/test_enhancement_lifecycle.py::test_rapid_model_thrashing_clean_gpu_release` |
| **A3** | **Cancellation & Decision 246 Resume** | Client cancels job via `cancel_event.set()` while `llama-server` is 15s into cold model loading. | `asyncio.shield` in `AsyncManagedQwenClientPool.lease` finishes cleanup task; subprocess is reaped (`process.terminate() -> process.kill()`), GPU lock released; job record marks `cancelled`. | `tests/unit/test_enhancement_cancellation.py::test_cancellation_during_cold_load_releases_lease` |
| **A4** | **Deadline Arithmetic: Monotonic Clock Skew** | System wall-clock jumps backwards 1 hour (NTP correction / leap second) during VLM cold startup. | Supervisor and pipeline use `time.monotonic()` strictly; zero negative delta calculations; timeout occurs exactly when measured duration reaches calculated budget. | `tests/unit/test_enhancement_deadlines.py::test_clock_skew_resilience` |
| **A5** | **Deadline Arithmetic: Zero/Negative Remaining** | Stage queue delay consumes entire allocated time; `remaining <= 0.0s` passed into `PromptEnhancer`. | `AsyncManagedQwenClientPool.lease` rejects with `QwenClientError("deadline_exceeded")`; pipeline catches error, sets `CAP_ENHANCEMENT_TIMEOUT`, retains references, proceeds to generation without crashing. | `tests/unit/test_enhancement_deadlines.py::test_zero_remaining_deadline_fails_closed` |
| **A6** | **Reference Preservation on Overrun (The Core Bug)** | 2 valid reference images retrieved; VLM enhancement exceeds stage deadline; original prompt has 20 tokens. | Pipeline catches overrun, uses original prompt, attaches code-owned roster text, verifies budget, outputs `PromptOutcome(send_references=True)`, passes 2 images to generator, caps `enhancement_timeout`. | `tests/unit/test_enhancement_fallback.py::test_overrun_keeps_references_and_roster` |
| **A7** | **Reference Dropping on Budget Refusal** | 5 high-resolution references retrieved; original prompt + roster exceeds generator context limit (e.g. 77 tokens). | Fallback checks `prompt_budget_refusal`; budget exceeds limit -> `send_references=False`, `cap_reasons=("roster_over_budget", "enhancement_timeout")`, original text sent without images. | `tests/unit/test_enhancement_fallback.py::test_overrun_over_budget_drops_references_safely` |
| **A8** | **Evidence Binding Integrity** | Enhancement runs; telemetry fields are missing or contain `NaN`/negative values from mock or faulty timer. | Pipeline schema validation rejects malformed timing telemetry; records fallback failure code `timing_telemetry_invalid` and caps outcome; never publishes corrupted evidence. | `tests/unit/test_enhancement_evidence.py::test_malformed_timing_evidence_rejected` |
| **A9** | **Configuration Validation: Missing Keys** | Config yaml missing `vlm.enhancement.call_timeout_seconds` or sets `timeout_seconds: -10`. | Pydantic validation fails at pipeline startup with `ValidationError`; server refuses to start in invalid state; zero silent fallbacks to hidden constants. | `tests/unit/test_enhancement_config.py::test_invalid_timeout_config_rejected` |
| **A10** | **Unicode & Complex Script Robustness** | Prompt contains Vietnamese with diacritics (*"Sao lại timeout ta tui nghĩ support full á"*), zero-width spaces, and multi-byte emoji. | VLM rewrite preserves UTF-8 byte integrity; byte length correctly measured against token budget; SHA-256 digests match across prompt outcome and ledger. | `tests/unit/test_enhancement_unicode.py::test_vietnamese_unicode_prompt_integrity` |
| **A11** | **Failure Path: VLM Subprocess Crash (SIGSEGV/OOM)** | `llama-server.exe` crashes with exit code 139 (SIGSEGV / CUDA OOM) during first completion call. | Supervisor detects process exit in `_stop_process_locked`; raises `QwenServiceError`; enhancer catches error, falls back to original prompt, keeps references, logs `vlm_crash` cap. | `tests/unit/test_enhancement_failures.py::test_vlm_process_crash_triggers_fail_closed_fallback` |
| **A12** | **Failure Path: Empty or Corrupt JSON Output** | VLM produces markdown prose or empty string instead of structured rewrite. | JSON and schema parser rejects output with `JsonStructureError`; enhancer falls back to original prompt, keeps references, adds `invalid_output` cap. | `tests/unit/test_enhancement_failures.py::test_corrupt_vlm_json_triggers_fallback` |
| **A13** | **Failure Path: Oversized Enhanced Rewrite** | VLM hallucinating thousands of tokens exceeds generator budget ($> 77$ or $> 256$ tokens). | [`PromptEnhancer._budget_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhdeadline-premortem-g/src/image_correction/prompt_enhancement.py#L1065) triggers `prompt_too_long`; enhanced prompt discarded; original prompt + references used, capped `enhancement_rejected`. | `tests/unit/test_enhancement_failures.py::test_oversized_enhanced_prompt_discarded` |

---

## 6. Questions for the PM with Conservative Defaults

The following ambiguities must be resolved with the Product Manager. To avoid blocking progress (per agent working rules), each question is assigned an immediate, conservative, reversible default:

### Q1: Reference Roster Composition Under Enhancement Overrun
- **Question:** When enhancement times out, should the pipeline compose the original prompt with the reference roster (`f"{submission.prompt}\n{roster_text}"`) and pass both the composed text and reference images to the generator, or should it pass the bare original prompt and references out-of-band?
- **PM Decision Pending User Review (Conservative Default):** Compose `submission.prompt` with the code-owned reference roster, evaluate against `GeneratorPromptBudget`, and send reference images if the budget check passes (`send_references = True`). If the composed prompt exceeds the budget, drop the references with cap `roster_over_budget`.
- **Rationale:** Ensures generators that rely on roster tokens in prompt text (like Qwen-Image-2.1 / FLUX.2) receive correct reference bindings, while enforcing strict token budget limits.

### Q2: Dynamic vs. Static Stage Deadline Calculation
- **Question:** Should the stage deadline dynamically adjust at runtime based on the actual observed cold-load time of the VLM server, or should it be derived statically from validated configuration values at pipeline initialization?
- **PM Decision Pending User Review (Conservative Default):** Derive statically from configuration:  
  $\text{stage\_deadline} = \text{startup\_timeout\_seconds} + (2 \times \text{call\_timeout\_seconds}) + \text{cleanup\_reserve\_seconds} + \text{margin\_seconds}$, validating at boot that $\text{stage\_deadline} \le \text{deadlines.enhancement\_seconds}$.
- **Rationale:** Prevents unpredictable, unbounded deadline inflation at runtime while guaranteeing sufficient headroom for cold load and dual inference passes.

### Q3: Heavy Semaphore Scheduling Priority on 8 GB GPU
- **Question:** Under concurrent job submission on single 8 GB GPU profiles, should prompt enhancement stages have strict queue priority over pending diffusion generation stages?
- **PM Decision Pending User Review (Conservative Default):** Yes. Implement stage priority `ENHANCEMENT (1) > PLANNING (2) > VERIFICATION (3) > GENERATION (4)`.
- **Rationale:** Enhancers run quickly (~30-60s) and finalize prompt assets; generation runs for up to 3600s. Prioritizing enhancement prevents prompt preparation from being starved behind long-running generation jobs.

### Q4: Terminal Verdict Capping for Jobs with Enhancement Overrun
- **Question:** When enhancement times out but diffusion generation succeeds with kept references, should the verification stage be permitted to promote the job to `completed` if the image passes automated verification, or must the outcome remain strictly capped at `completed_unverified`?
- **PM Decision Pending User Review (Conservative Default):** Outcome must remain strictly capped at `completed_unverified` (or `review_required` if configured).
- **Rationale:** Strictly honors user mandate: *"leading-product generation quality, fully automatic, no false passes"*. A job that failed prompt enhancement must never be silently reported as a flawless `completed` generation.

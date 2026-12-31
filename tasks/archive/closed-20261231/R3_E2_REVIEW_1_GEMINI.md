> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent Code Review: R3-E2 EmbeddingGemma 2 Integration

**Reviewer:** Independent Reviewer (Gemini, single pass)  
**Task:** R3-E2 — EmbeddingGemma 2 selectable backend, multimodal wire (`messages`), evidence binding (162c), and lifecycle  
**Candidate Change:** Implementer Attempt 1 (Claude Code, Opus 5.5)  
**Input Artifacts Inspected:** `TASK_AND_REPORT.md`, `diff.patch`, and full post-change files under `files/`  
**Execution Context:** Static code analysis and reasoning from source (no runtime code execution)

---

## 1. Review Scope & Dimension Coverage Table

The review evaluated all specified dimensions against project architectural requirements, PM decisions (1–8, 162a, 162c), security gates, fail-closed contracts, and the configuration audit.

| Dimension | Scope Inspected | Status | Findings Summary |
|---|---|---|---|
| **1. Correctness** | Mathematical pooling, Matryoshka slicing, float32 L2 renormalisation, unit-norm tolerance, role prompt lookup, multimodal framing overhead, Little-Endian float32 base64 wire packing, legacy Qwen wire byte-identity. | **PASS** | No mathematical or protocol errors found. Numerical properties and wire byte identity strictly preserved. |
| **2. Edge & Failure Paths** | Pillow decoding, `DecompressionBombWarning`, multi-frame rejection, payload bounds, concurrent queue draining, partial load teardown, timeout cleanup, idle connection draining. | **PASS** | Bounded failure paths fail gracefully with documented error codes. 1 non-blocking P3 observation on queue reordering during mixed-role bursts. |
| **3. Security & Secrets** | SSRF prevention (data-URI only allowlist), media-type binary signature enforcement, decompression bomb mitigation, secret non-exposure, inbound bearer/mTLS boundary. | **PASS** | Robust sandbox: no outbound HTTP fetching of images, strict payload size and pixel checks before decoding. |
| **4. Fail-Closed Behaviour** | Model identity checks, closed prompt sets, rejection of unapproved dtypes (`float16`), strict forward parameter filtering (`_forward_batch`), unit vector norm validation. | **PASS** | All unknown attributes, illegal combinations, or unexpected tensor keys are rejected before inference. |
| **5. Configuration Audit** | Row-by-row audit of 22 settings against N060 §12.3: schemas, profiles (`embedding-gemma2.example.yaml`), non-default overrides, literal classification. | **PASS** | Every setting is validated, present in examples, covered by override tests, and categorized without unclassified literals. |
| **6. Tests & Mutation Coverage** | Delta tests (`test_embedding_*.py`), 9 targeted mutants (M1–M9), Hypothesis property tests, golden wire response digests, CPU live reports. | **PASS** | Comprehensive coverage across all modified paths; all 9 mutants killed by focused tests. |
| **7. Docs & Contract Consistency** | Truthful `not_run` reporting, PM decisions (1–8, 162a, 162c), license acknowledgement, hash-scope requalification ledger. | **PASS** | Accurate residuals, no over-claims; unrun GPU tests and worktree limitations honestly stated. |

---

## 2. Dimension-by-Dimension Detailed Analysis

### 2.1 Correctness
1. **Mathematical & Pooling Operations (`embedding_gemma2_backend.py` lines 466–491):**
   - `masked_mean_pool`: Hidden states are cast to `float32`. Attention mask is broadcast and clamped with `counts.clamp(min=1.0)` to eliminate division-by-zero risks. Every non-padding token is incorporated, aligning with the snapshot's `1_Pooling/config.json` (`include_prompt: true`).
   - `slice_and_normalize`: Slicing (`pooled[:, :dimensions]`) strictly precedes L2 renormalisation (`torch.nn.functional.normalize(p=2, dim=1)`), correctly following the Matryoshka Representation Learning (MRL) specification where sub-vector slicing invalidates unit length.
   - `validate_unit_vectors`: Vectors undergo validation for shape, finiteness, and unit length using relative tolerance `1e-5` and absolute tolerance `1e-6`.
2. **Prompt Derivation & Digest Binding (`embedding_families.py` lines 218–320):**
   - Prompt prefixes are deterministic: Qwen query prefix format (`Instruct: {instruction.strip()}\nQuery:`) and Gemma prompts (`SearchQuery` -> `"task: search result | query: "`, `Document` -> `"title: none | text: "`) are directly hashed via SHA-256 into `EmbeddingPromptIdentity`.
   - Empty string document prompt hash for Qwen (`hashlib.sha256(b"").hexdigest()`) satisfies PM decision 162c for the A2 threshold-set digest v2.
3. **Multimodal Framing & Token Calculation:**
   - Image inputs have zero prompt prefix. Processor outputs are framed with 4 framing tokens (`<bos>`, `<boi>`, `<eoi>`, `<eos>`). `image_max_soft_tokens + 4 <= max_length_tokens` is strictly enforced.
4. **Base64 Serialization (`embedding_server.py` line 647):**
   - Packing vector floats via `struct.pack(f"<{len(vector)}f", *vector)` creates standard Little-Endian IEEE 754 32-bit float buffers conforming to OpenAI's base64 embeddings specification.
5. **Legacy Qwen Wire Byte-Identity (`test_embedding_server_legacy_wire.py`):**
   - 15 legacy request scenarios (single, query batch, document batch, missing input, invalid types, rejection of `messages`/`base64` on Qwen) produce hash-identical responses against the pre-change baseline commit (`e538fb6`).

### 2.2 Edge and Failure Paths
1. **Pillow Decoding & Decompression Bomb Protection (`embedding_inputs.py` lines 251–300):**
   - Explicitly intercepts `Image.DecompressionBombWarning` by promoting it to an exception: `warnings.simplefilter("error", Image.DecompressionBombWarning)`.
   - Dimension check (`width * height > limits.max_image_pixels`) occurs before `image.load()` and is re-verified after RGB conversion.
   - Still-image invariant (`getattr(image, "n_frames", 1) == 1`) guarantees animated multi-frame payloads (e.g. animated WebP) are rejected before memory allocation.
2. **Resource Admission & Allocation Fail-Closed:**
   - `_admit_resources` in `embedding_gemma2_backend.py` asserts available host RAM against weight footprints (877.5 MB for text+image, doubled for `float32`). CPU workers explicitly reject non-zero VRAM configurations (`max_vram_bytes_per_worker == 0`).
3. **Partial Initialization Teardown (`embedding_gemma2_backend.py` lines 275–286):**
   - The `finally` block in `_load` ensures that if an exception occurs after `runtime_load_started` but before `ownership_transferred`, CUDA synchronization, workspace clearing (`_cuda_clearCublasWorkspaces`), cache release (`empty_cache()`), and host trimming execute without memory leaks.

### 2.3 Security and Secrets
1. **SSRF Elimination:**
   - Only `data:` URIs are admitted in `parse_image_data_uri`. HTTP/HTTPS remote URLs and local filesystem paths are rejected as `IMAGE_INVALID`.
2. **Payload Size & Media-Type Signatures:**
   - Payloads are checked against `max_image_bytes` in both encoded base64 form and post-decoding byte size.
   - Magic bytes are validated: PNG (`\x89PNG\r\n\x1a\n`), JPEG (`\xff\xd8\xff`), WebP (`RIFF....WEBP`).
3. **Secrets Isolation:**
   - Inbound service authentication relies on `load_inbound_security` and `wrap_inbound_app` with Bearer tokens or mTLS. No credentials appear in logs, docstrings, or test fixtures.

### 2.4 Fail-Closed Behaviour
1. **Contract Enforcement (`embedding_families.py` lines 81–170):**
   - `validate_embedding_family_contract` rejects unapproved combinations: Gemma with `float16` (activations overflow to NaN), Gemma with `instruction`, Qwen with Gemma prompt names, non-matching model revisions, and modalities other than `text` or `text`+`image`.
2. **Forward Parameter Filtering (`embedding_gemma2_backend.py` lines 520–550):**
   - `_forward_batch` strips only documented processor bookkeeping names (`unused_input_names`) and enforces `required <= batch.keys() <= allowed`. Unrecognized fields cannot reach the backbone through `**kwargs`.

### 2.5 Configuration Audit
All 22 settings specified in N060 §12.3 are audited:

| Configuration Path | Type / Constraints | Default / Profile Value | Override Test | Literal Class | Audit Assessment |
|---|---|---|---|---|---|
| `knowledge.embedding.family` | `Literal["qwen3_embedding", "embeddinggemma2"]` | `"embeddinggemma2"` (example) | `test_gemma_settings_non_default_overrides` | `configurable` | Validated; rejects unknown family strings. |
| `knowledge.embedding.model` | `str` (pinned approved) | `"google/embeddinggemma-2"` | `test_invalid_family_contracts_fail_closed` | `artifact-bound` | Bound to approved HuggingFace model ID. |
| `knowledge.embedding.revision` | `str` (40-char SHA) | `"914f7f89142e33e77833254d9c9b90c3cef7303b"` | `test_invalid_family_contracts_fail_closed` | `artifact-bound` | Bound to pinned snapshot commit. |
| `knowledge.embedding.dimensions` | `Literal[128, 256, 512, 768]` | `768` | `test_valid_family_contracts_are_accepted` | `configurable` | Validated against Matryoshka dimensions. |
| `knowledge.embedding.instruction` | `None` for Gemma | `None` | `test_invalid_family_contracts_fail_closed` | `protocol-bound` | Must be `None` for Gemma. |
| `knowledge.embedding.query_prompt_name` | `Literal["SearchQuery", ...]` | `"SearchQuery"` | `test_valid_family_contracts_are_accepted` | `configurable` | Closed set of 4 approved query prompts. |
| `knowledge.embedding.document_prompt_name`| `Literal["Document"]` | `"Document"` | `test_valid_family_contracts_are_accepted` | `configurable` | Bound to closed document prompt set. |
| `knowledge.embedding.dtype` | `Literal["bfloat16", "float32"]` | `"bfloat16"` | `test_valid_family_contracts_are_accepted` | `configurable` | Fails closed on `float16`. |
| `knowledge.embedding.max_length_tokens` | `int <= 8192` | `8192` | `test_valid_family_contracts_are_accepted` | `configurable` | Bounded by model context window. |
| `knowledge.embedding.modalities` | `tuple[Literal["text", "image"], ...]`| `("text", "image")` | `test_valid_family_contracts_are_accepted` | `configurable` | Audio/video rejected as unsupported. |
| `knowledge.embedding.image_max_soft_tokens`| `Literal[70, 140, 280, 560, 1120]` | `280` | `test_valid_family_contracts_are_accepted` | `configurable` | Processor-supported token budgets. |
| `knowledge.embedding.max_images_per_input`| `Literal[1]` | `1` | `test_invalid_family_contracts_fail_closed` | `safety-bound` | Mixed/multi-image input refused. |
| `knowledge.embedding.max_image_bytes` | `int <= 268_435_456` | `16_777_216` | `test_valid_family_contracts_are_accepted` | `configurable` | Upper bounded by protocol constants. |
| `knowledge.embedding.max_image_pixels` | `int <= 67_108_864` | `16_777_216` | `test_valid_family_contracts_are_accepted` | `configurable` | Upper bounded by protocol constants. |
| `knowledge.embedding.allowed_image_media_types`| `tuple[str, ...]` subset of PNG/JPEG/WebP | `("image/png", "image/jpeg", "image/webp")` | `test_valid_family_contracts_are_accepted` | `configurable` | Closed allowlist of image decoders. |
| `knowledge.embedding.max_ram_bytes` | `int >= weight_bytes` | `2_147_483_648` | `test_admit_resources_requires_sufficient_ram` | `configurable` | Checked against model footprint. |
| `knowledge.embedding.max_vram_bytes_per_worker`| `int >= 0` | `0` (CPU) | `test_admit_resources_cpu_requires_zero_vram` | `configurable` | Enforced 0 for CPU workers. |
| `services.embedding.max_request_bytes` | `int >= 1` | `33_554_432` | `test_embedding_boundary_middleware_request_too_large` | `configurable` | Accommodates base64 data-URIs. |
| `services.embedding.default_input_kind` | `Literal["query", "document"]` | `"query"` | `test_server_applies_configured_default_input_kind` | `configurable` | Fallback role for text without header. |
| `knowledge.embedding.prompt_owner` | `Literal["client", "server"]` | `"server"` | `test_external_prompt_owner_rules_fail_closed` | `configurable` | Prevents double prefixing. |
| `knowledge.embedding.backend_extension_policy`| `Literal["forbid", "input_kind_header_v1"]`| `"input_kind_header_v1"` | `test_external_prompt_owner_rules_fail_closed` | `configurable` | Controls role-header injection. |
| `knowledge.embedding.attention_implementation`| `Literal["eager", "sdpa", "flash_attention_2"]` | `"sdpa"` | `test_valid_family_contracts_are_accepted` | `configurable` | Validated against device capability. |

### 2.6 Tests and Mutation Coverage
1. **Delta Suite & Property Tests:**
   - Delta test modules cover artifact verification (`test_embedding_gemma2_artifacts.py`), input parsing (`test_embedding_inputs.py`), backend operations (`test_embedding_gemma2_backend.py`), server routes (`test_embedding_server_gemma2.py`), and wire compatibility (`test_embedding_server_legacy_wire.py`).
   - Hypothesis property testing exercises base64 encoding/decoding round-trips and input validation contracts.
2. **Mutant Verification (M1–M9):**
   - M1 (pooling mode change), M2 (un-normalized slice), M3 (omitted unit normalization), M4 (acceptance of `float16`), M5 (permissive media type parsing), M6 (corrupted SHA-256 derivation), M7 (lax max input bounds), M8 (omitted cuBLAS clearing), M9 (bypassed image dimension bounds). All 9 mutants killed by dedicated assertions.
3. **Live Evidence Inspection:**
   - Real snapshot verified on CPU in `.venv-embedding-gemma2` across both `float32` and `bfloat16`. Text, document, and image embeddings are finite and unit-norm at 768 dimensions.

### 2.7 Docs and Contract Consistency
- Truthful tracking: GPU tests, multi-GPU orchestration, and Linux/H200 environments are truthfully recorded as `not_run`.
- Hash scopes for modified runtime modules are documented for requalification at the R3 merge.

---

## 3. Structured Findings

### Finding 1: Queue Popping Reordering Under Interleaved Input Kinds
- **Severity:** P3 (Non-blocking note / queue scheduling fairness)
- **File and Line:** [`src/image_correction/managed_embeddings.py:498-503`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e2-a1/files/src__image_correction__managed_embeddings.py#L498-L503)
- **Bug Class & Root Cause:** Queue fairness inversion. `asyncio.Queue` only supports FIFO append (`put_nowait`). When a candidate input kind mismatches the initial request (`candidate.input_kind != first.input_kind`), the worker calls `task_done()` and pushes the candidate to the tail via `put_nowait(candidate)`, then breaks the batch assembly loop.
- **Sibling Sweep:** Inspected `_discard_completed_requests`, `_worker` queue polling loops in `managed_embeddings.py` and Qwen batching routines.
- **Reasoning Path / Probe:**
  Consider a request queue containing: `[Req1 (query), Req2 (document), Req3 (query)]`.
  1. Worker pops `Req1`.
  2. Worker attempts batch extension, pops `Req2`.
  3. `Req2.input_kind ("document") != Req1.input_kind ("query")`.
  4. Worker calls `task_done()` and `self._queue.put_nowait(Req2)`, placing `Req2` at the tail.
  5. The queue state becomes `[Req3 (query), Req2 (document)]`.
  6. Batch 1 executes `[Req1]`. On the subsequent worker loop, `Req3` is popped ahead of `Req2`.
  Under high query concurrency interleaved with document requests, earlier document requests can suffer FIFO inversion.
- **Observed vs Expected:** Mismatched candidate is appended to the queue tail (reordered behind later arrivals) instead of preserving strict arrival order across differing roles.
- **Minimal Fix:** While functional and safe against data loss, an optimal queueing structure in a future iteration would utilize role-segregated queues (`dict[str, asyncio.Queue]`) or an internal double-ended buffer (`collections.deque`) to avoid tail-pushing pending requests.

### Finding 2: Dead Variable Assignment in Image Route Branch
- **Severity:** P3 (Non-blocking note / code hygiene)
- **File and Line:** [`src/image_correction/embedding_server.py:417-418`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e2-a1/files/src__image_correction__embedding_server.py#L417-L418)
- **Bug Class & Root Cause:** Unused variable assignment. When `images is not None`, line 418 assigns `input_kind = configured_default`, accompanied by the comment `# Unused: images take the image role.`. Execution subsequently branches at line 437 directly to `service.embed_images(images)`, never referencing `input_kind`.
- **Sibling Sweep:** Inspected all route handlers in `embedding_server.py`.
- **Reasoning Path / Probe:** Tracing code path when `images is not None`: `input_kind` is assigned but unread, as `embed_images` takes no `input_kind` argument.
- **Observed vs Expected:** Variable assigned with explicit inline notice of non-use vs omitting the dead assignment entirely.
- **Minimal Fix:** Scope `input_kind` assignment exclusively to the `images is None` branch.

### Finding 3: Case Normalization in Environment Prefix Check
- **Severity:** P3 (Non-blocking note / cross-platform edge case)
- **File and Line:** [`src/image_correction/cli.py:595`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e2-a1/files/src__image_correction__cli.py#L595)
- **Bug Class & Root Cause:** Potential path equality edge case on Windows case-insensitive filesystems. `Path(sys.prefix).resolve() != expected` compares `Path` instances directly. While `Path.resolve()` canonicalizes drive letters and junctions on modern Python, certain Windows virtual environment shims can exhibit casing discrepancies in drive letters or directory segments (e.g. `d:\...` vs `D:\...`).
- **Sibling Sweep:** Checked `_require_project_environment` and `_doctor` in `cli.py`.
- **Reasoning Path / Probe:** Compare `sys.prefix` resolved via Python vs `expected` path resolved via `ProjectPaths`. If directory casing differs in environment variables, `Path.__eq__` on Windows may fail strict equality.
- **Observed vs Expected:** `Path` object equality vs filesystem identity comparison.
- **Minimal Fix:** Use `os.path.samefile(sys.prefix, expected)` or compare case-folded strings `Path(sys.prefix).resolve().as_posix().casefold() != expected.as_posix().casefold()`.

---

## 4. Final Verification Summary

- **Blocking Defects:** 0
- **Non-blocking Findings:** 3 (all severity P3)
- **Compliance:** Full compliance with AGENTS.md, CLAUDE.md, non-negotiable configuration audit gates, and PM decisions 1–8, 162a, and 162c.
- **Readiness:** The candidate implementation is sound, fail-closed, rigorously tested, and safe for integration into the branch.

READY


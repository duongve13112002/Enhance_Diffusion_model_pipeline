> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Pre-Mortem Attack Catalogue: R3-QCS (Qwen Condition Size Policy & Evidence Binding)

This pre-mortem attack catalogue is authored under **AGENTS.md decision 130** prior to Phase 2 runtime implementation. It analyses the Phase 1 design documented in `TASK_AND_REPORT.md` (and `files/tasks__R3_QWEN_CONDITION_SIZE_TASK.md`), the PM decisions (P-164a through P-164d), and the affected source files in `files/` (`qwen21_editor.py`, `qwen_prompt_contract.py`, `qwen_prompt_tokens.py`, `qwen21_qualification.py`, `editor_service.py`).

---

## 1. Attack Catalogue by Class

---

### Class 1: Identity and Binding

#### `ATK-BIND-01`
- **Class**: Identity and binding
- **Concrete input or sequence**:
  1. An operator submits two edit requests on identical source images ($1536 \times 1024$), but Request 1 uses `condition_size_policy: "runtime_default"` (configured resolution 1024, expected condition $1248 \times 832$) and Request 2 uses `condition_size_policy: "match_output"` (effective resolution 1248, expected condition $1536 \times 1024$).
  2. The sizing plan digest is calculated by a naive helper that hashes only `(source_width, source_height, requested_output_width, requested_output_height)`.
- **Wrong result a naive implementation would produce**:
  Both plans produce an identical sizing plan digest. Request 2's evidence or cache entry reuses Request 1's digest, causing evidence validation or audit verification to treat a `runtime_default` run as valid proof for `match_output`.
- **Fail-closed invariant**:
  The sizing plan digest must be an immutable canonical JSON SHA-256 over all material fields: `condition_size_policy`, `configured_condition_resolution`, `effective_condition_resolution`, `source_size`, ordered `condition_input_sizes`, ordered `expected_condition_sizes`, and `requested_output_size`. Any divergence in policy or effective geometry must strictly produce a different digest.
- **Test that should prove it**:
  `test_sizing_plan_digest_differs_across_policies_with_same_input_size`: Construct sizing plans for $1536 \times 1024$ under `runtime_default` and `match_output`; assert `plan_a.digest != plan_b.digest`.

---

#### `ATK-BIND-02`
- **Class**: Identity and binding
- **Concrete input or sequence**:
  A configuration file or runtime override sets `editor.local.qwen_image.condition_size_policy: "match_output"`, but leaves `editor.local.qwen_prompt_contract.condition_size_policy: "runtime_default"` (or route settings specify `match_output` while a listener copy specifies `runtime_default`).
- **Wrong result a naive implementation would produce**:
  The preflight prompt token counter (`QwenPromptCounter.check`) runs against `QwenPromptContract` with `runtime_default` (using static resolution 1024, calculating 78 condition frames), while the GPU worker backend executes with `match_output` (effective resolution 1248, producing 96 condition frames). A request near the RoPE 8192 boundary passes admission preflight but causes an out-of-bounds error during GPU execution.
- **Fail-closed invariant**:
  Configuration validation must enforce strict equality across all backend, route, listener, and prompt contract copies of `condition_size_policy`. Any cross-binding disagreement must raise a fatal configuration validation error at initialization before any child process or server is launched.
- **Test that should prove it**:
  `test_cross_binding_policy_disagreement_fails_config_validation`: Instantiate settings where `qwen_image.condition_size_policy != qwen_prompt_contract.condition_size_policy`; assert `ValidationError` / `ConfigError` is raised before worker creation.

---

#### `ATK-BIND-03`
- **Class**: Identity and binding
- **Concrete input or sequence**:
  An operator runs qualification for a route configured with `condition_size_policy: "match_output"`. Instead of executing live `match_output` inference, historical qualification evidence generated under `condition_size_policy: "runtime_default"` is supplied to `qwen21_qualification.py`.
- **Wrong result a naive implementation would produce**:
  The qualification runner checks that model weights, tokenizer manifests, and pipeline output formats match, but fails to check that the evidence record's `condition_size_policy` matches the route's configured policy. The route is advertised as qualified for `match_output` using unverified `runtime_default` evidence.
- **Fail-closed invariant**:
  Qualification evidence must bind `condition_size_policy` into the capability identity, the base configuration digest (`asdict(backend)`), and the evidence report. Evidence recorded under one policy cannot qualify a route configured with a different policy.
- **Test that should prove it**:
  `test_stale_policy_evidence_fails_qualification_for_different_policy`: Supply valid `runtime_default` qualification evidence to `verify_qwen21_qualification` configured with `match_output`; assert it raises `Qwen21QualificationError("Qwen evidence policy mismatch")`.

---

#### `ATK-BIND-04`
- **Class**: Identity and binding
- **Concrete input or sequence**:
  The observation schema is updated to version v2 (adding `condition_vlm_sizes`, `condition_vae_sizes`, and `effective_condition_resolution`). An older test suite or external caller sends an unversioned or v1 evidence record lacking these fields.
- **Wrong result a naive implementation would produce**:
  The validator uses `.get("condition_vlm_sizes", expected_condition_sizes)` or defaults missing fields to `None`, silently promoting unobserved runs to qualified status.
- **Fail-closed invariant**:
  The geometry observation record must require an exact, monotonically versioned observation revision identifier. Any record missing required observation fields or specifying an obsolete revision must fail validation closed; expected preflight dimensions must never impersonate runtime observations.
- **Test that should prove it**:
  `test_unversioned_or_missing_observation_evidence_fails_validation`: Validate an evidence record where `condition_vlm_sizes` is missing or the observation revision does not match the pinned revision; assert `Qwen21QualificationError` is raised.

---

### Class 2: Geometry and Arithmetic

#### `ATK-GEOM-01`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Source image dimensions are $1536 \times 1024$. The continuous ideal scalar is $\sqrt{1536 \times 1024} = 1254.129\dots$. Both integer scalar 1254 (unaligned) and integer scalar 1248 (32-aligned) satisfy `calculate_dimensions(r, 1536, 1024) == (1536, 1024)`.
- **Wrong result a naive implementation would produce**:
  A naive scalar search searches all integers in $[256, 2048]$ and picks 1254 because $|1254 - 1254.129| = 0.129 < |1248 - 1254.129| = 6.129$. The backend passes `output_resolution=1254` to Diffusers and `QwenPromptContract`. `QwenPromptContract` validation fails (`self.condition_resolution % 32 != 0`) or downstream Diffusers alignment logic behaves unpredictably.
- **Fail-closed invariant**:
  The candidate scalar pool for `match_output` must be strictly restricted to 32-aligned integers: `range(256, 2049, 32)`. Any scalar not divisible by 32 must be excluded before distance evaluation.
- **Test that should prove it**:
  `test_match_output_scalar_search_strictly_32_aligned`: For input $(1536, 1024)$, assert the selected scalar is exactly 1248, and assert `selected_scalar % 32 == 0`.

---

#### `ATK-GEOM-02`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Source image dimensions are $256 \times 448$ (or $320 \times 576$), which are valid 32-aligned dimensions within `[source_min_side, source_max_side]`. However, no 32-aligned scalar in `range(256, 2049, 32)` satisfies `condition_dimensions(r, 256, 448) == (256, 448)` (scalar 320 yields $(256, 416)$ and scalar 352 yields $(256, 480)$).
- **Wrong result a naive implementation would produce**:
  A naive implementation falls back to the nearest scalar (e.g. 352), causing Diffusers to resize the condition to $256 \times 480$ while requesting output at $256 \times 448$. This silently reintroduces condition-output displacement and defeats the fundamental purpose of `match_output`.
- **Fail-closed invariant**:
  If no scalar in `range(256, 2049, 32)` yields exact equality `(condition_w == source_w and condition_h == source_h)`, the backend must immediately refuse the request with `LocalEditorError("no_exact_condition_scalar")` before model initialization. No approximate fallback is permitted.
- **Test that should prove it**:
  `test_match_output_refuses_when_no_exact_scalar_exists`: Submit a $256 \times 448$ image under `match_output`; assert `LocalEditorError` is raised with code `no_exact_condition_scalar`.

---

#### `ATK-GEOM-03`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Two candidate 32-aligned scalars $r_1$ and $r_2$ both yield exact condition dimensions $(W, H)$ and have equal absolute distance $|r - \sqrt{W \cdot H}|$.
- **Wrong result a naive implementation would produce**:
  A naive implementation uses Python's `min()` with floating-point distance comparisons or an unordered `set`, leading to non-deterministic scalar selection across platforms, Python versions, or runs.
- **Fail-closed invariant**:
  Ties must be broken deterministically by selecting the strictly smaller scalar: `min(candidates, key=lambda r: (abs(r - target_area_sqrt), r))`.
- **Test that should prove it**:
  `test_scalar_search_tie_breaks_to_lower_scalar`: In a synthetic test fixture with two exact candidate scalars having identical distance to the target square root, assert the lower scalar is selected deterministically.

---

#### `ATK-GEOM-04`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Extreme aspect ratio inputs: portrait $256 \times 2048$ ($1:8$), landscape $2048 \times 256$ ($8:1$), and square $1024 \times 1024$ ($1:1$).
- **Wrong result a naive implementation would produce**:
  In portrait orientation where $W < H$, naive aspect ratio formulas using integer division or assuming $W \ge H$ produce inverted dimensions, zero-division, or select scalars that fail Diffusers VAE latent constraints.
- **Fail-closed invariant**:
  The scalar search and condition dimension calculation must be symmetric with respect to orientation ($W/H$ and $H/W$), operating without arithmetic overflow or floor-zero truncation for all dimensions in $[256, 2048]$.
- **Test that should prove it**:
  `test_exact_scalar_search_portrait_landscape_square_symmetry`: Verify scalar selection and condition equality for $(1024, 1024)$, $(256, 2048)$, and $(2048, 256)$, asserting identical behavior under transposition.

---

#### `ATK-GEOM-05`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Source image is $1536 \times 1024$ (effective scalar under `match_output` is 1248). Reference image 1 is $2048 \times 256$ (aspect ratio $8:1$). Under `match_output`, the reference condition dimension is computed at `resolution = 1248`:
  $$\text{target\_width} = \sqrt{1248^2 \times 8} \approx 3529.8 \implies 3520 \text{ pixels}$$
- **Wrong result a naive implementation would produce**:
  The backend calculates effective scalar 1248 for the source, but fails to check the scaled dimensions of the references against `source_max_side` (2048). Diffusers resizes Reference 1 to $3520 \times 440$, causing VAE encoding OOM or exceeding GPU VRAM limits.
- **Fail-closed invariant**:
  Every condition image (source and all ordered references) must be verified after scaling by the effective resolution. If any condition image has width or height exceeding `source_max_side` (2048) or pixel area exceeding `source_max_pixels`, the request must be refused with `LocalEditorError("reference_geometry_exceeded")` before compute.
- **Test that should prove it**:
  `test_match_output_rejects_reference_exceeding_max_side_after_scaling`: Submit source $1536 \times 1024$ with reference $2048 \times 256$ under `match_output`; assert `LocalEditorError("reference_geometry_exceeded")` is raised before model load.

---

#### `ATK-GEOM-06`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  Source image is $1536 \times 1024$ with a prompt containing 7900 text tokens. Under `runtime_default` (resolution 1024), condition frames $= \max(1248//16, 832//16) = 78$, giving total frames $= 7900 + 78 = 7978 \le 8192$. Under `match_output` (effective resolution 1248), condition frames $= \max(1536//16, 1024//16) = 96$, giving total frames $= 7900 + 96 = 7996$. If references are present, frames expand further and exceed 8192.
- **Wrong result a naive implementation would produce**:
  `QwenPromptCounter.check` computes RoPE position budgets using `self.contract.condition_resolution` (static 1024). The preflight check passes. During GPU inference, `QwenImage21Rope` exceeds its 8192 position limit table, crashing the transient worker with an unhandled CUDA RuntimeError.
- **Fail-closed invariant**:
  RoPE position budget computation in `prompt_position_budget` must use the request's `effective_condition_resolution`. If `text_tokens + condition_frames >= _ROPE_POSITION_LIMIT` (8192), preflight must refuse the request with `QwenPromptError("prompt_too_long")`.
- **Test that should prove it**:
  `test_prompt_preflight_uses_effective_resolution_for_rope_budget`: Construct a request whose prompt fits under 1024 resolution but exceeds 8192 positions under effective resolution 1248; assert `QwenPromptError("prompt_too_long")` is raised during preflight.

---

#### `ATK-GEOM-07`
- **Class**: Geometry and arithmetic
- **Concrete input or sequence**:
  A request includes 3 reference images whose raw dimensions total $2.8 \times 10^6$ pixels (below `max_total_reference_pixels = 3.0 \times 10^6$). Under `match_output` with effective scalar 1536, the scaled reference condition dimensions total $3.4 \times 10^6$ pixels.
- **Wrong result a naive implementation would produce**:
  The backend checks `sum(ref.width * ref.height)` on raw inputs only (`qwen21_editor.py:450`), ignoring the post-scaling area of references. The worker exhausts allocated VRAM during VAE preprocessing.
- **Fail-closed invariant**:
  Total reference pixel bounds must be enforced both on raw input images and on the expected condition dimensions computed from the effective resolution.
- **Test that should prove it**:
  `test_match_output_enforces_scaled_reference_pixel_budget`: Submit references that expand beyond `max_total_reference_pixels` after effective area scaling; assert `LocalEditorError("reference_pixel_budget_exceeded")` is raised before compute.

---

### Class 3: Protocol and Platform

#### `ATK-PROTO-01`
- **Class**: Protocol and platform
- **Concrete input or sequence**:
  A client calls the managed `/v1/images/edits` endpoint with a route configured for `condition_size_policy: "match_condition"` (Arm B) on a $1536 \times 1024$ source image. The model produces a $1248 \times 832$ image.
- **Wrong result a naive implementation would produce**:
  The endpoint returns the $1248 \times 832$ image in the OpenAI JSON response, violating the OpenAI Images Edit contract which requires output dimensions to match input source dimensions; OR the server silently upsamples/composites the image back to $1536 \times 1024$, violating the project's pixel integrity rule.
- **Fail-closed invariant**:
  Per PM decision P-164a, production Qwen routes and `/v1/images/edits` must refuse `match_condition` with `LocalEditorError("condition_output_size_mismatch")` before model load whenever the condition size differs from the source size. Arm B is strictly diagnostic and forbidden in production endpoints.
- **Test that should prove it**:
  `test_images_edit_endpoint_refuses_match_condition`: POST to `/v1/images/edits` targeting a route configured with `match_condition`; assert HTTP 400 with error code `condition_output_size_mismatch`.

---

#### `ATK-PROTO-02`
- **Class**: Protocol and platform
- **Concrete input or sequence**:
  A proxy or modified external provider returns an OpenAI Images Edit response containing an altered or fabricated `x_qwen_geometry_record` extension header/field where `observed_condition_vlm_sizes` claims $(1536, 1024)$ but the actual image was generated from $(1248, 832)$.
- **Wrong result a naive implementation would produce**:
  The client deserializes the extension and blindly accepts it as verified evidence without checking the bound `plan_digest` or cryptographic image hash.
- **Fail-closed invariant**:
  Any received geometry extension must parse strictly against a frozen schema and must be cryptographically verified against the local request's `sizing_plan_digest` and decoded candidate image dimensions before being accepted into evidence records.
- **Test that should prove it**:
  `test_response_extension_plan_digest_mismatch_rejected`: Feed a client response with mismatched `x_qwen_geometry_record.plan_digest`; assert protocol validation fails with `ProtocolError("geometry_record_digest_mismatch")`.

---

#### `ATK-PROTO-03`
- **Class**: Protocol and platform
- **Concrete input or sequence**:
  An operator configures `editor.openai_images_routes.sglang.qwen_image.condition_size_policy: "match_output"` or calls an external vLLM-Omni endpoint with `match_output`.
- **Wrong result a naive implementation would produce**:
  The adapter sends HTTP requests with `size="1536x1024"` to SGLang/vLLM-Omni assuming the external runtime will match condition sizes. SGLang applies unverified internal resizing, producing displaced outputs without verified observation hooks.
- **Fail-closed invariant**:
  Per PM decision P-164d, external SGLang and vLLM-Omni routes must refuse any condition size policy other than `runtime_default` with `LocalEditorError("condition_size_policy_unqualified")` without dispatching network calls.
- **Test that should prove it**:
  `test_external_routes_refuse_condition_size_policy`: Invoke an SGLang route with `condition_size_policy="match_output"`; assert immediate refusal with code `condition_size_policy_unqualified` and zero outbound HTTP requests.

---

#### `ATK-PROTO-04`
- **Class**: Protocol and platform
- **Concrete input or sequence**:
  A comparison script or evidence generator runs on Windows where paths use backslashes (`\`), while the evidence verifier runs on Linux where paths use forward slashes (`/`).
- **Wrong result a naive implementation would produce**:
  `_base_config_sha256` or the sizing plan digest serializes file paths with Windows backslashes (`models\\qwen...`), producing different digests on Windows and Linux and breaking cross-platform evidence validation.
- **Fail-closed invariant**:
  All path representations in base config digests, manifests, and sizing plans must be normalized via `.as_posix()` relative to the project root. Digests must be platform-invariant.
- **Test that should prove it**:
  `test_config_and_plan_digests_platform_invariant`: Generate digests using Windows Path and POSIX Path objects; assert identical SHA-256 digests.

---

#### `ATK-PROTO-05`
- **Class**: Protocol and platform
- **Concrete input or sequence**:
  On Windows, the comparison script executes Arm A in a transient child process. Arm A completes, but Windows asynchronous process termination leaves the Python child process or CUDA driver context lingering while Arm B launches.
- **Wrong result a naive implementation would produce**:
  Arm B starts while Arm A still holds GPU memory or port handles, causing Arm B to fail with CUDA out-of-memory or port collision, or distorting Arm B's memory RSS measurements.
- **Fail-closed invariant**:
  Child process teardown must use synchronous process waiting (`proc.wait(timeout=...)`), verify process exit, and assert baseline GPU memory recovery before launching subsequent child processes. If teardown times out or fails, Arm B must be aborted and marked `not_run`.
- **Test that should prove it**:
  `test_comparison_script_aborts_arm_b_if_arm_a_teardown_fails`: Simulate a stuck child process after Arm A; assert child termination is enforced, Arm B is not executed, and Arm B is recorded as `not_run`.

---

### Class 4: Concurrency and Lifecycle

#### `ATK-CONC-01`
- **Class**: Concurrency and lifecycle
- **Concrete input or sequence**:
  Two concurrent edit requests arrive for the exact same source image ($1536 \times 1024$), but Request 1 is configured with `condition_size_policy: "runtime_default"` and Request 2 with `condition_size_policy: "match_output"`.
- **Wrong result a naive implementation would produce**:
  `BackendCompatibilityKey` (in `qwen21_editor.py:391`) checks only backend ID, capability ID, width, height, mask transport, prompt revision, and image hashes. It does NOT include `condition_size_policy` or `effective_condition_resolution`. The batch scheduler groups both requests into a single batch, executing both under one `output_resolution`, silently corrupting the sizing semantics of one request.
- **Fail-closed invariant**:
  `BackendCompatibilityKey` must include `condition_size_policy` and `effective_condition_resolution` (or the complete sizing plan digest). Requests with differing sizing policies or effective resolutions must never share a batch.
- **Test that should prove it**:
  `test_batch_compatibility_key_isolates_different_sizing_policies`: Construct two `EditRequest` items identical except for `condition_size_policy`; assert `compatibility_key(req1) != compatibility_key(req2)` and batch grouping rejects combining them.

---

#### `ATK-CONC-02`
- **Class**: Concurrency and lifecycle
- **Concrete input or sequence**:
  During pipeline execution under `match_output`, observer hooks are attached to `pipeline.encode_prompt` and `pipeline.prepare_latents`. During `encode_prompt`, an OutOfMemoryError, client timeout, or task cancellation occurs.
- **Wrong result a naive implementation would produce**:
  The exception bypasses unhooking logic. The observer hooks remain monkeypatched on the pipeline instance. If the process is reused or runs a subsequent request, the dangling observer accumulates state, causes memory leaks, or double-records observations.
- **Fail-closed invariant**:
  Observers must be registered via a dedicated context manager whose `__exit__` executes in a `finally` block, unconditionally restoring original method references regardless of success, exception, or cancellation.
- **Test that should prove it**:
  `test_observers_unconditionally_restored_on_exception`: Raise an exception inside the observed pipeline block; assert `pipeline.encode_prompt` and `pipeline.prepare_latents` are restored to their original functions.

---

#### `ATK-CONC-03`
- **Class**: Concurrency and lifecycle
- **Concrete input or sequence**:
  An operator runs `scripts/qwen21_condition_size_compare.py`. A developer implements the script by running Arm A and Arm B within the same long-running Python process, reusing the loaded Diffusers pipeline instance.
- **Wrong result a naive implementation would produce**:
  Residual KV-caches, fragmented CUDA memory pools, and mutated pipeline state from Arm A contaminate Arm B. Peak VRAM sampling reflects cumulative usage rather than isolated arm consumption.
- **Fail-closed invariant**:
  Arm A and Arm B must each run in completely isolated transient child processes (`EditorProcess`), tearing down the process and validating GPU memory baseline before the next arm begins. The parent runner process must never initialize PyTorch CUDA.
- **Test that should prove it**:
  `test_comparison_script_runs_separate_subprocesses`: Verify via process monitoring that Arm A and Arm B execute in distinct PID processes with complete termination between them.

---

#### `ATK-CONC-04`
- **Class**: Concurrency and lifecycle
- **Concrete input or sequence**:
  A multi-threaded worker handles concurrent requests. A naive implementation stores the per-request `effective_condition_resolution` or active `sizing_plan` on a mutable field of `self` (the backend instance).
- **Wrong result a naive implementation would produce**:
  A race condition occurs where Request 2 overwrites `self._effective_resolution` while Request 1 is preparing `kwargs` for Diffusers, causing Request 1 to execute with Request 2's resolution.
- **Fail-closed invariant**:
  The backend instance must remain stateless and immutable with respect to request geometry. All sizing plan data and effective resolutions must be passed explicitly as call arguments (`kwargs`) or thread-local contexts.
- **Test that should prove it**:
  `test_concurrent_requests_do_not_mutate_backend_state`: Concurrently execute two mock requests with different effective resolutions on the same backend instance; assert each call receives its own isolated resolution kwargs.

---

### Class 5: Failure Paths

#### `ATK-FAIL-01`
- **Class**: Failure paths
- **Concrete input or sequence**:
  An edit request specifies `condition_size_policy: "match_output"` on an image of size $320 \times 576$. No 32-aligned scalar in `[256, 2048]` yields exact dimensions $(320, 576)$.
- **Wrong result a naive implementation would produce**:
  The backend attempts to proceed, crashes deep inside Diffusers during latent preparation, or emits an unstructured `IndexError` / `KeyError`.
- **Fail-closed invariant**:
  Scalar resolution search must fail fast before model weights or GPU latents are allocated, raising a structured, typed `LocalEditorError("no_exact_condition_scalar", ...)` with full geometric context.
- **Test that should prove it**:
  `test_no_exact_scalar_fails_before_model_allocation`: Provide a $320 \times 576$ image; assert `LocalEditorError` with code `no_exact_condition_scalar` is raised without initializing pipeline weights.

---

#### `ATK-FAIL-02`
- **Class**: Failure paths
- **Concrete input or sequence**:
  Under `match_output`, the sizing plan predicts condition dimensions $(1536, 1024)$. At runtime, an upstream bug in Diffusers or WeeLLM image preprocessing silently crops or resizes the condition to $(1248, 832)$ before encoding.
- **Wrong result a naive implementation would produce**:
  The pipeline completes inference and returns the generated image. The observation mismatch is logged as an informational warning, and the image is accepted into production storage.
- **Fail-closed invariant**:
  Observed dimensions captured at `encode_prompt` and `prepare_latents` must be asserted against the sizing plan's `expected_condition_sizes`. Any discrepancy must immediately abort execution and raise `LocalEditorError("observed_condition_mismatch")`. No candidate image may be returned or stored.
- **Test that should prove it**:
  `test_observed_condition_mismatch_aborts_and_discards_output`: Mock the pipeline observer to return mismatched dimensions; assert `LocalEditorError("observed_condition_mismatch")` is raised and no output file is written.

---

#### `ATK-FAIL-03`
- **Class**: Failure paths
- **Concrete input or sequence**:
  A mock backend, a corrupted pipeline class, or an external provider endpoint completes an edit call, but the observation hooks were never triggered (e.g. `observed_condition_vlm_sizes` is empty).
- **Wrong result a naive implementation would produce**:
  The report serializer falls back to copying `expected_condition_sizes` into the observation record, recording synthetic data as verified observations.
- **Fail-closed invariant**:
  An evidence record must strictly distinguish expected from observed geometry. If runtime observations are missing, report generation and qualification verification must fail closed with `Qwen21QualificationError("missing_geometry_observations")`.
- **Test that should prove it**:
  `test_missing_runtime_observations_fails_report_verification`: Submit an evidence record where `observed_condition_vlm_sizes` is empty; assert `verify_qwen21_qualification` rejects it with `missing_geometry_observations`.

---

#### `ATK-FAIL-04`
- **Class**: Failure paths
- **Concrete input or sequence**:
  An operator runs Arm B of the comparison script, producing a raw $1248 \times 832$ PNG for a $1536 \times 1024$ source. A developer attempts to pipe this output into standard production evaluation or automated quality benchmark scripts.
- **Wrong result a naive implementation would produce**:
  The benchmark script evaluates the $1248 \times 832$ image against the $1536 \times 1024$ source by resizing it or applying zero-padding, producing misleading preservation and displacement metrics.
- **Fail-closed invariant**:
  Arm B outputs must be explicitly flagged with `diagnostic_only: true` in metadata, and production preservation scoring tools must reject outputs whose dimensions do not match the source size with `ValueError("cannot_evaluate_preservation_on_mismatched_diagnostic_output")`.
- **Test that should prove it**:
  `test_preservation_evaluator_rejects_diagnostic_b_output`: Pass an Arm B diagnostic result to standard preservation evaluation; assert it raises an error refusing to compute scores on mismatched geometry.

---

### Class 6: Configuration

#### `ATK-CFG-01`
- **Class**: Configuration
- **Concrete input or sequence**:
  Profile A omits `condition_size_policy`. Profile B explicitly sets `condition_size_policy: "runtime_default"`.
- **Wrong result a naive implementation would produce**:
  Profile A deserializes to `None` or produces a different `_base_config_sha256` hash than Profile B, breaking configuration reproducibility and causing qualification cache misses.
- **Fail-closed invariant**:
  Omission of `condition_size_policy` must default to `"runtime_default"`. Both explicit `"runtime_default"` and omitted field must produce byte-identical serialized dataclasses and identical configuration digests.
- **Test that should prove it**:
  `test_condition_size_policy_omission_parity`: Compare serialized dictionary and SHA-256 digest of `Qwen21BackendConfig` with omitted vs explicit `"runtime_default"`; assert exact equality.

---

#### `ATK-CFG-02`
- **Class**: Configuration
- **Concrete input or sequence**:
  A configuration file contains `condition_size_policy: "MATCH_OUTPUT"`, `"match-output"`, `123`, `true`, or `"custom_policy"`.
- **Wrong result a naive implementation would produce**:
  A naive parser case-folds or coerces values, or ignores unknown values, silently falling back to `"runtime_default"`.
- **Fail-closed invariant**:
  `condition_size_policy` must be typed as `Literal["runtime_default", "match_output", "match_condition"]` with strict validation (`extra="forbid"`, `strict=True`). Any invalid type, case variation, or unrecognized string must raise a Pydantic `ValidationError` at config load time.
- **Test that should prove it**:
  `test_invalid_condition_size_policy_rejected`: Provide invalid values (`"MATCH_OUTPUT"`, `"match-output"`, `None`, `123`); assert `ValidationError` is raised for each.

---

#### `ATK-CFG-03`
- **Class**: Configuration
- **Concrete input or sequence**:
  A user attempts to specify `condition_size_policy: "match_output"` inside an SDXL, FLUX, or Gemini route profile (e.g. `editor.local.flux2.condition_size_policy: "match_output"`).
- **Wrong result a naive implementation would produce**:
  Non-Qwen schemas ignore the extra field, leaving the operator with the false belief that FLUX or SDXL is operating under `match_output`.
- **Fail-closed invariant**:
  All non-Qwen route configuration models must forbid extra fields (`extra="forbid"`). Supplying `condition_size_policy` to a non-Qwen route must fail validation immediately.
- **Test that should prove it**:
  `test_non_qwen_routes_forbid_condition_size_policy`: Add `condition_size_policy` to `Flux2RouteSettings` and `SDXLRouteSettings`; assert `ValidationError` is raised.

---

#### `ATK-CFG-04`
- **Class**: Configuration
- **Concrete input or sequence**:
  A configuration sets `condition_size_policy: "match_condition"` and `condition_resolution: 1000` (which is not a multiple of 32) or `condition_resolution: 128` (below the 256 minimum).
- **Wrong result a naive implementation would produce**:
  The parser accepts the invalid `condition_resolution`, causing downstream calculation to generate unaligned or invalid condition sizes under Arm B.
- **Fail-closed invariant**:
  `condition_resolution` validation ($256 \le r \le 2048$ and $r \pmod{32} == 0$) must remain strictly enforced across all policies, including `match_condition`.
- **Test that should prove it**:
  `test_invalid_condition_resolution_fails_under_all_policies`: Set `condition_resolution=1000` under `match_condition`; assert `ValidationError` is raised.

---

## 2. The 4 Most Important Invariants

1. **Exact-Match Scalar or Fail-Closed (`ATK-GEOM-01`, `ATK-GEOM-02`, `ATK-FAIL-01`)**
   Under `match_output`, the scalar must be strictly selected from 32-aligned integers in $[256, 2048]$ such that `calculate_dimensions(scalar, W, H) == (W, H)` exactly. If no scalar satisfies exact equality, the backend must fail closed before model initialization with `LocalEditorError("no_exact_condition_scalar")`. No approximate fallback is ever permitted.

2. **Immutable Plan Digest Binding (`ATK-BIND-01`, `ATK-BIND-02`, `ATK-CONC-01`)**
   One immutable sizing plan binds policy, configured resolution, effective resolution, ordered input geometry, expected condition geometry, and requested output size. This plan drives preflight token counting, admission, batch compatibility keys, and observation verification. Any divergence between planned and observed geometry must abort execution immediately.

3. **Strict Separation of Diagnostic B from Production (`ATK-PROTO-01`, `ATK-FAIL-04`)**
   Arm B (`match_condition`) is strictly a diagnostic tool. Production routes and `/v1/images/edits` endpoints must refuse `match_condition` with `condition_output_size_mismatch` before model load whenever condition dimensions differ from source dimensions. Diagnostic B outputs must never be silently resized, composited, or scored for pixel preservation.

4. **Dynamic Effective Resolution in Prompt & RoPE Preflight (`ATK-GEOM-06`, `ATK-BIND-02`)**
   Preflight token and RoPE frame counting must be evaluated using the request's dynamic `effective_condition_resolution`, not a static contract resolution. Requests that exceed the 8192 RoPE position limit under the effective resolution must be rejected at preflight before GPU admission.

---

## 3. Design Flaws in the Proposal

### Flaw 1: Static `QwenPromptContract` vs. Request-Dynamic Effective Resolution
- **Severity**: **P1 (High)**
- **Reasoning**:
  The proposal states:
  > *"Add `condition_size_policy: Literal["runtime_default", "match_output", "match_condition"]` to `QwenImageRouteSettings`... Carry it in `Qwen21BackendConfig` and `QwenPromptContract`... Compute actual prompt/RoPE budgets from effective condition sizes..."*
  
  In current source (`qwen_prompt_contract.py:30-58`), `QwenPromptContract` is a frozen Pydantic model instantiated at service startup with a static `condition_resolution: StrictInt`. In `qwen_prompt_tokens.py:145-152`, `QwenPromptCounter.check()` reads `self.contract.condition_resolution`.
  
  Under `match_output`, the effective resolution is **request-dependent** (derived from the source image dimensions, e.g. 1248 for $1536 \times 1024$, 1440 for $1920 \times 1088$). A static contract cannot carry a single effective resolution. If `QwenPromptCounter` continues to evaluate budgets using `self.contract.condition_resolution` (1024), preflight will count frames at 1024 (78 frames) while the model executes at 1248 (96 frames). Prompts near the 8192 RoPE boundary will pass admission preflight but crash during GPU execution.
- **Recommended Remedy**:
  Update `QwenPromptCounter.check()` to accept an explicit `effective_resolution: int` (or the immutable `SizingPlan`), and derive condition frames from that effective resolution rather than `self.contract.condition_resolution`.

---

### Flaw 2: Unbounded Reference Condition Geometry Under `match_output`
- **Severity**: **P1 (High)**
- **Reasoning**:
  The proposal specifies:
  > *"Choose the 32-aligned scalar in existing 256–2048 range nearest `sqrt(output_width*output_height)` among scalars whose pinned calculation equals the source/output dimensions exactly... Other references retain their aspect ratios at that area."*
  
  When an effective scalar is chosen for a large source image (e.g. 1248 or 1536), applying that scalar's area to a reference image with an asymmetric aspect ratio (e.g. $2048 \times 256$, aspect ratio $8:1$) causes the reference condition dimensions to blow up:
  $$\text{target\_width} = \sqrt{1248^2 \times 8} \approx 3520 \text{ pixels}$$
  $3520$ exceeds `source_max_side` (2048). `qwen21_editor.py:447-452` checks bounds on raw reference inputs, but **does not check bounds on scaled reference conditions**. Passing a 3520-pixel reference to Diffusers vision/VAE encoders will cause OutOfMemory errors or unhandled framework exceptions.
- **Recommended Remedy**:
  The sizing plan must validate every condition image (source and references) post-scaling against `source_max_side` and `source_max_pixels`. If any reference condition exceeds bounds, raise `LocalEditorError("reference_geometry_exceeded")` before model initialization.

---

### Flaw 3: Contradiction Between PM Decision P-164b and Qualification Hash Scopes
- **Severity**: **P1 (High)**
- **Reasoning**:
  PM Decision P-164b mandates:
  > *"P-164b: `runtime_default` must keep today's request, prompt and evidence bytes; only the new policies carry the new geometry record."*
  
  However, Phase 2 modifies `Qwen21BackendConfig` by adding `condition_size_policy`. In `qwen21_qualification.py:2372`, `_base_config_sha256(backend, process)` hashes `asdict(backend)`. Adding a new field to `Qwen21BackendConfig` changes this digest. Furthermore, editing `qwen21_editor.py` and `qwen_prompt_contract.py` changes the SHA-256 hashes of `BASE_IMPLEMENTATION_FILES`.
  
  Existing historical qualification evidence records for `runtime_default` bind today's base config digest and today's implementation hashes. If code is modified in Phase 2 while existing evidence bytes are kept unchanged, running `verify_qwen21_qualification` on the historical evidence will fail closed due to digest mismatches.
- **Recommended Remedy**:
  Either:
  1. Have `_base_config_sha256` exclude `condition_size_policy` when it equals `"runtime_default"` (or maintain backward compatibility in digest calculation); or
  2. Acknowledge that the R3 batch merge will require generating fresh baseline qualification evidence alongside the WeeLLM bump and A1 v7 revisions.

---

### Flaw 4: `BackendCompatibilityKey` Omitted from Implementation Delta
- **Severity**: **P2 (Medium)**
- **Reasoning**:
  In `qwen21_editor.py:386-405`, `compatibility_key()` constructs a `BackendCompatibilityKey` (defined in `local_editor.py`). It does not incorporate `condition_size_policy` or `effective_condition_resolution`.
  The proposal mentions in prose (*"Include policy/effective geometry in batch compatibility"*), but `local_editor.py` is absent from the scope of affected files, and no specific schema update is proposed for `BackendCompatibilityKey`. Without updating `compatibility_key`, concurrent or batched requests with identical input images but different sizing policies would be grouped together and executed under a single resolution.
- **Recommended Remedy**:
  Explicitly include `local_editor.py` in the Phase 2 file delta and add `condition_size_policy` and `effective_condition_resolution` to `BackendCompatibilityKey`.

---

### Flaw 5: Undocumented Rejection Surface for 32-Aligned Rectangular Inputs
- **Severity**: **P2 (Medium)**
- **Reasoning**:
  Due to the discrete rounding behavior of `condition_dimensions`, out of all 32-aligned rectangular dimensions in $[256, 1536]$, at least 98 valid pairs (such as $256 \times 448$, $320 \times 576$, and $448 \times 768$) have **no** 32-aligned scalar in $[256, 2048]$ that produces an exact match.
  While refusing with `no_exact_condition_scalar` is correct and fail-closed, the proposal does not document this limitation. Operators attempting to use `match_output` on valid 32-aligned images will encounter unexpected rejections.
- **Recommended Remedy**:
  Document the exact-scalar constraint in operator guides and provide a lightweight preflight lookup utility so operators can verify whether a target aspect ratio is representable under `match_output` before submitting runs.


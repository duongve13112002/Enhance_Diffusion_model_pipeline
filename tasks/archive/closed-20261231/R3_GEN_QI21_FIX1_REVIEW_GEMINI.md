> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Independent Cross-Family Delta Re-Review: R3-GEN-QI21 Fix Round 1

## Executive Summary

- **Review Target:** R3-GEN-QI21 attempt 1, fix round 1 by Codex Sol.
- **Scope:** Delta on 22 files against `FIX_BRIEF.md`, `PRIOR_REVIEW_CLAUDE.md`, and `PRIOR_REVIEW_GEMINI.md`.
- **Operating Constraints:** Work only within this workspace; run no commands; never look for credentials; cite pinned versions for all library API / field assertions.
- **Verdict:** **PASS**
- **New Findings Count:** **0** (0 P0, 0 P1, 0 P2, 0 P3).

---

## Per-Finding Status Table

| Finding ID | Prior Sev | Issue Summary | Status | Source Evidence (file:line) | Test Evidence (file:line) | Bug Class Closed? |
|---|---|---|---|---|---|---|
| **C-F1** | P1 | Mutual evidence hash cycle between Edit base config and Generation listener digest | **FIXED** | `src/qwen21_qualification.py:2528-2529`, `src/managed_service_server.py:293,517-598` | `tests/unit/test_image_generation_fix_round.py:1144-1160,1542-1597` | **Yes**: Generation settings are excluded from Edit `_base_config_sha256`, and Edit evidence / policy fields are excluded from `generation_listener_digest`. Five-state digest equality verified; consistent evidence pair constructed and verified. Mutants M1, M2 killed. |
| **G-1** | P1 | Client SDK error decoding reads root `code` instead of nested `{"error": ...}`, masking server errors into 502 | **FIXED** | `src/image_generation_client.py:558-562`, `src/openai_images_editor.py:1919-1921` | `tests/unit/test_image_generation_fix_round.py:1162-1192,1923-1938` | **Yes**: Client extracts `error_body.get("error", error_body)` accommodating both nested OpenAI envelopes and SDK-unwrapped dicts; swept across both Generation client and `openai_images_editor.py:_server_error_code`. Mutant M7 killed. |
| **G-2** | P1 | Pipeline VAE decodes 4 channels (RGBA), but `generate_batch` rejected non-RGB modes with generic `invalid_output` | **FIXED** | `src/qwen21_editor.py:569-573`, `src/editor_worker.py:275`, `src/image_generation_client.py:594` | `tests/unit/test_image_generation_fix_round.py:1194-1224,1902-1921` | **Yes**: Pinned VAE RGBA output is explicitly composited over white via `flatten_rgba_over_white` before format encoding (matching Edit convention); unsupported modes (e.g. L, CMYK) raise explicit `output_mode_unsupported` (502). Mutant M8 killed. |
| **C-F2** | P2 | Synchronous `implementation_digest()` and `served_runtime_identity()` re-computation on every request stalled event loop | **FIXED** | `src/editor_service.py:1372-1376,1570-1575,1612-1617`, `src/image_generation.py:299-321`, `src/image_generation_client.py:364-366,415-422` | `tests/unit/test_image_generation_fix_round.py:1422-1540,1989-2070` | **Yes**: AST source closure digest and served runtime identity are computed and bound once at app and client construction. Per-request checks verify only bounded evidence bytes (1 MiB ceiling) off the event loop (`run_in_threadpool` / `to_thread`). Loop heartbeat gap verified <80 ms during concurrent requests; total client deadline bounds evidence I/O through output hashing. Mutants M3, M4 killed. |
| **C-F3** | P2 | Server qualified-field allowlist and client receipt binding had surviving mutants (R1, R2); handoff mapping gaps for ATK-PRO-03 / ATK-EVI-01 | **FIXED** | `tests/unit/test_image_generation_fix_round.py:1350-1420`, `tasks/R3_GEN_QI21_TASK.md:806-817` | `tests/unit/test_image_generation_fix_round.py:1350-1420` | **Yes**: `test_qualified_server_refuses_each_unqualified_requested_field` kills R1 (M5) across 4 omitted requested fields. `test_managed_client_rejects_each_mismatched_receipt` kills R2 (M6) across 4 receipt fields in both qualified and qualification modes. Handoff attack table updated. |
| **G-3** | P2 | Unconditional requirement of all 5 extension fields in `extension_map` blocked external SGLang and vLLM-Omni profiles | **FIXED** | `src/image_generation_client.py:42-45,348-353,431-445,466`, `configs/external-sglang-qwen-image-2-1.example.yaml:31`, `configs/linux-h200.yaml:43` | `tests/unit/test_image_generation_fix_round.py:1600-1690,1940-1958` | **Yes**: Explicit `generation.server_fixed_fields` models parameters fixed by daemon configuration (disjoint from `extension_map`). Overrides of fixed values refuse. Inactive unmapped fields (e.g. default null negative prompt) do not block external calls. Mutant M9 killed. |
| **G-4** | P2 | Pre-mortem attacks ATK-RES-01 (8 GB geometry bound) and ATK-SEC-02 (credential redaction in logs) lacked named unit tests | **FIXED** | `tests/unit/test_image_generation_fix_round.py:1692-1724,1830-1850,1852-1900`, `tasks/R3_GEN_QI21_TASK.md:812,820` | `tests/unit/test_image_generation_fix_round.py:1692-1724,1830-1850` | **Yes**: Named test `test_8gb_admission_rejects_2048_resolution` verifies geometry envelope rejection before compute for ATK-RES-01. Named test `test_logger_redacts_auth_header` (and `test_worker_generation_failure_redacts_positive_and_negative_prompts`) verifies credential and prompt sanitization for ATK-SEC-02. Both tracked in handoff. |
| **P3: C-F4** | P3 | Disabled generation block permitted float32 precision for Qwen Edit | **FIXED** | `src/config.py:2460-2466`, `src/qwen21_editor.py:230-235` | `tests/unit/test_image_generation.py:1023-1031`, `tests/unit/test_image_generation_fix_round.py:1226-1239` | **Yes**: Disabled generation mode is treated identically to absent generation mode; float32 Edit is rejected when generation is disabled or absent. |
| **P3: C-F5** | P3 | Smoke script consecutive sample seed collision with n>1; missing httpx2 recording; non-GenerationError exceptions omitted failure marker | **FIXED** | `scripts/qwen21_generation_smoke.py:24-28,47-50,139,149-156` | `tests/unit/test_image_generation_fix_round.py:1241-1295,1960-1971,1973-1986` | **Yes**: Seeds advance by `sample * config.request.n`; `_package_version` safely captures `httpx2` and `httpx`; all execution exceptions write a `smoke_failed` marker to `environment-and-results.json` without leaking prompt text. Count ceiling 1..8 enforced. |
| **P3: C-F6** | P3 | Client `max_concurrent_requests` and `max_candidate_bytes` lacked override-effect tests; unclassified literals | **FIXED** | `tasks/R3_GEN_QI21_TASK.md:798,879-881` | `tests/unit/test_image_generation_fix_round.py:1726-1759,1761-1786` | **Yes**: Override-effect tests verify 429 `overloaded` at concurrency limit and byte boundary decoding refusal at candidate limit. Retained literals classified in handoff audit. |
| **P3: Opus notes** | P3 | Worker generation diagnostics failed to redact prompt text; double-cancel on held condition could leak client active count | **FIXED** | `src/editor_worker.py:252-268`, `src/image_generation_client.py:408-411,425` | `tests/unit/test_image_generation_fix_round.py:1788-1817,1852-1900` | **Yes**: Worker failure diagnostics redact positive and negative prompts via existing replacement formatter, and refuse Edit diagnostics on generation requests. Client counter release in `finally` is synchronous and await-free; idle state signaled via `asyncio.Event`. Mutant M10 killed. |
| **P3: Gemini G-5** | P3 | Smoke script metadata inspection fragility for `httpx` vs `httpx2` | **FIXED** | `scripts/qwen21_generation_smoke.py:24-28` | `tests/unit/test_image_generation_fix_round.py:1241-1295,1973-1986` | **Yes**: `_package_version` catches `PackageNotFoundError` returning `"unrecorded"` instead of raising. |
| **P3: Gemini G-6** | P3 | Runtime settings permitted managed WeeLLM client in profiles lacking a managed Qwen listener | **FIXED** | `src/config.py:5440-5442` | `tests/unit/test_image_generation_fix_round.py:1819-1828` | **Yes**: `RuntimeSettings.validate_managed_generation_binding()` explicitly raises `ValueError` if `editor.local` is defined but no compatible managed Qwen listener exists. |
| **P3: C-F7** | P3 | Documentation contradictions (N072, README, comments) | **FIXED** | `docs/note/N072-qwen21-images-generations.md`, `configs/README.md`, `tasks/R3_GEN_QI21_TASK.md:917` | N/A (documentation) | **Yes**: Note N072 and `configs/README.md` updated for RGBA flattening, server-fixed fields, and cached evidence behavior. Residual wording cleanup tracked for PM integration as instructed in FIX_BRIEF. |

---

## Shared Editor Regression Analysis

All changed lines in shared editor files used by editing routes were inspected:

1. **`src/image_correction/config.py`**:
   - `LocalEditorSettings.precision` validator (`lines 2460-2466`): Float32 exemption now requires `images_generations is not None and images_generations.mode != "disabled" and self.dtype == "float32"`. When generation is disabled or absent, CUDA Qwen Edit is strictly constrained to `bfloat16`. No regression on Edit route precision invariants.
   - `RuntimeSettings.validate_managed_generation_binding` (`lines 5440-5442`): Only fires when `generation.runtime == "managed_weellm"` and `editor.local` is set. Standard Edit configurations without managed generation are unaffected.

2. **`src/image_correction/qwen21_editor.py`**:
   - `Qwen21BackendConfig.__post_init__` (`lines 226-237`): Rejects `float32` if generation settings are absent or disabled, matching the schema validation.
   - `generate_batch` (`lines 564-573`): Applies `flatten_rgba_over_white` to convert RGBA VAE output to RGB over white background. This is identical to the existing, established Edit route convention at `line 699` (`tuple(flatten_rgba_over_white(image) for image in images)`). Text-to-image output handling is now fully aligned with instruction-and-reference editing.

3. **`src/image_correction/qwen21_qualification.py`**:
   - `_base_config_sha256` (`lines 2528-2529`): Excludes `generation_settings_json` from the payload dictionary via `.pop("generation_settings_json")`. This ensures that changing generation settings (absent, disabled, qualification, or qualified with differing hashes) has zero impact on the Edit base qualification hash, breaking the cyclic dependency.

4. **`src/image_correction/managed_service_server.py`**:
   - `generation_listener_digest` (`lines 517-598`): Scoped strictly to `generation_deployment["listener_sha256"]`. Excludes Edit-only evidence (`capability_evidence_sha256`, `concurrency_evidence_sha256`) and Edit condition settings, while binding all shared hardware, loader, and resource parameters. Edit service serving remains completely unaffected.

5. **`src/image_correction/editor_worker.py`**:
   - `_run_generation` (`lines 252-268`): Prompt text collection for outer diagnostic redaction occurs only inside `if generation_request:` (`kind == "run_generation"`). Edit payloads (`generation_request == False`) do not enter this branch and remain unchanged.

6. **`src/image_correction/openai_images_editor.py`**:
   - `_server_error_code` (`lines 1918-1925`): Accommodates nested `{"error": {"code": ...}}`, flat dicts `{"code": ...}`, and fallback `error.code`. This is strictly backward-compatible with existing SDK error shapes and eliminates false negative error extractions.

---

## Library API Assertions & Pinned Version Citations

All API and field claims are verified against the pinned dependency revisions:

1. **PyTorch (pinned: `2.14.0`)**:
   - Device and precision handling (`bfloat16`, `float32`) matches CUDA capability checks.
2. **Transformers (pinned: `5.17.0`)**:
   - Unused in this text-to-image delta (Qwen-Image-2.1 uses Diffusers `QwenImage21Pipeline` directly).
3. **Diffusers (pinned commit: `e0118ade2f60234c41bacf40330a7e2f61108849`)**:
   - `models/autoencoders/autoencoder_kl_qwenimage21.py:1137,1173`: Default `out_channels=4`.
   - `pipelines/qwenimage21/pipeline_qwenimage21.py:842` and `image_processor.py:128-149`: Pipeline VAE decoding preserves 4 channels, producing PIL images with `image.mode == "RGBA"`.
   - `pipeline_qwenimage21.py:211-217,505-533`: Unified underlying pipeline accepts `image=None` for pure text-to-image generation, true CFG scale, negative prompt, geometry, steps, and generators.
4. **OpenAI Python SDK (pinned: `3.13.0`)**:
   - `_exceptions.py:69-76` & `_client.py:1617`: `APIStatusError` contains parsed JSON on `error.body`. Error handling safely unwraps nested `error.body.get("error", error.body)`.
   - `resources/images.py:983-1045`: `Images.generate` parameters and `extra_body` support verified.
5. **Pydantic (pinned: `2.13.5`)**:
   - `main.py:393-425,990-1009`: `model_copy(deep=True)` creates a deep copy preserving immutable private configuration snapshots.

---

## New Findings

**None.** No P0, P1, P2, or P3 findings exist in the fix delta.

---

## Conclusion

The fix-round delta completely resolves all blocking and non-blocking issues identified in the initial Claude Opus and Gemini reviews:
- The cyclic evidence dependency (C-F1) is cleanly decoupled in both directions.
- Client error unwrapping (G-1) correctly extracts OpenAI error envelopes without masking status codes.
- RGBA VAE outputs (G-2) are safely flattened over white in alignment with the established Edit route convention.
- Event loop stalling (C-F2) is resolved by one-time construction caching and off-loop bounded file verification.
- Test coverage gaps (C-F3, G-4, P3 items) are closed with killing unit tests for all relevant mutants and pre-mortem attacks.
- External runtime flexibility (G-3) is supported via explicit, qualification-bound `server_fixed_fields`.

**Final Re-Review Verdict: PASS**

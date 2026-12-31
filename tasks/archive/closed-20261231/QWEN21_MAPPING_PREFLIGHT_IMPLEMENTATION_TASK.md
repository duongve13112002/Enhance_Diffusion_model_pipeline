> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Qwen-Image-2.1 Component Mapping Preflight

## Task brief

- **Task name:** Q21-COMPONENT-MAPPING.
- **Responsible role:** AI Engineer; PM owns shared integration and Git delivery.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol, as dispatched by the PM.
- **Reasoning effort and reason:** High; three different tensor layouts and ConvRot quantization require complete, fail-closed metadata checks.
- **Objective:** Prove exact pinned header-level transformer, encoder and VAE mapping without loading weights or registering an editor.
- **Current status:** `TESTING`; pure header mapping is implemented and bounded pinned-header comparison passed. No large weights or GPU inference have run.
- **What was already done:** The 18 official non-weight files are locally verified. Bounded range reads of the pinned community and official tensor headers showed 297 transformer, 750 encoder-base and 238 VAE tensors; the encoder has 254 int8 ConvRot layers.
- **Scope and affected files:** New isolated Qwen mapping/preflight code, focused tests, N020 research note and this handoff. Do not edit shared editor, configuration, service, dependency or status files.
- **Expected output:** Deterministic name and shape normalization, complete expected-header comparison, explicit rejection of unknown quantization and absent ConvRot handling, and source-qualified go/no-go findings.
- **Acceptance criteria:** Reject missing/extra/duplicate keys, shape and dtype mismatches, unexpected GGUF types, incomplete companion closure and unsupported ConvRot. Test non-default injected contracts and failure paths. Never call the metadata proof a loader, dequantization or image-quality pass.
- **Constraints and security cautions:** Project `.venv`, project-local test temporary directory, bounded remote-header inspection only. No weights, GPU, secret reads, global caches, install, remote editor or paid provider calls.
- **What must not be repeated:** Existing official metadata acquisition, FLUX/Gemini work, or earlier Qwen VLM/embedding evidence.

### Configuration impact

No service/backend operational configuration changes. The new pure preflight accepts caller-supplied tensor headers and immutable approved artifact identity/counts, so it neither chooses a model path, provider, device, GPU, dtype, memory budget, concurrency, image geometry, sampling setting, timeout, cache, output location nor lifecycle policy. Those remain gated in `QWEN21_EDITOR_TASK.md`. Mapping rules and approved GGUF quantization types are artifact/protocol-bound, and strict rejection is a safety invariant. Non-default injected headers and invalid contracts will be tested. No runtime profile or schema field is added.

## Detailed implementation plan

1. Add isolated tensor-name mappers for the pinned community encoder and Wan-style VAE. Keep the remap explicit and reject unknown names and aliases.
2. Normalize VAE temporal-kernel-1 metadata only where the official 2D target shape requires it. Compare all names, shapes and dtypes against supplied pinned official headers.
3. Compare GGUF transformer names/shapes and allowed qtypes against the official transformer header. Recognize 254 ConvRot markers as a blocker until an inverse-rotation loader is implemented and payload-tested.
4. Run focused project-venv tests under a dedicated project-local base temp, then publish bounded-source evidence and remaining loader gates in N020.

## Completion report

- **Work completed:** Added the isolated pure metadata mapper and CPU tests; compared the selected GGUF and both companion headers against all pinned official component headers with bounded HTTP Range reads. Created N020 to record source, header and loader boundaries. No shared editor or configuration file changed.
- **Result and evidence:** Exact 297/297 transformer names/shapes, 750/750 normalized encoder names/shapes and 238/238 mapped VAE names/shapes. The community encoder has 254 I8/F32-scale/U8-marker groups, while the official counterpart is BF16; three sampled marker payloads specify ConvRot. The community VAE is entirely BF16 while the official VAE is entirely F32; 76 temporal-kernel-1 shapes require a squeeze. The mapper's six pinned header fingerprints passed the bounded source probe. Focused synthetic tests: 15 passed; Ruff and strict mypy passed.
- **Important changes and reasons:** Header mapping is kept separate from loading because the pinned WeeLLM text streamer does not inverse-rotate ConvRot, its VAE loader does not apply the Wan-to-Diffusers mapping, and no payload or live result exists. `loader_compatible` remains false and the explicit loader assertion fails closed.
- **Problems, risks and remaining work:** Do not acquire the 14.63 GB set for immediate WeeLLM inference. Implement and qualify every ConvRot marker, payload conversion, VAE placement and pinned compatible dependency set first. Full-file hashes, 8 GB fit, multi-reference service and full correction workflow remain untested.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Official/community component identities and canonical header digests | `qwen21_component_mapping._APPROVED_HEADER_SHA256`; sources pinned in `qwen21_artifacts.py` | SHA-256 of sorted name/shape/dtype triples; mismatch rejects | N020 and `configs/qwen21-package.example.json` | Non-default synthetic injected headers pass only with test-owned fingerprints; unmodified synthetic header is rejected | Artifact-bound |
| Transformer 297 keys, Q4_K/Q6_K/BF16 types and 165/64/68 counts | `_TRANSFORMER_COUNT`, `_GGUF_TYPES`, source code | Exact names/shapes, type allowlist and counts | N020; no service profile activated | Synthetic alternate shape, missing tensor and unknown type rejected | Artifact-bound / protocol-bound |
| Encoder 750 bases and 254 scale/marker pairs | `_TEXT_ENCODER_COUNT`, `_QUANTIZED_TEXT_COUNT`, encoder prefix mapper | Exact normalized names/shapes; I8 weights require F32 row scales and U8 markers | N020; no service profile activated | Synthetic complete contract and wrong scale-shape rejection | Artifact-bound / protocol-bound |
| VAE 238 keys, BF16 community/F32 official and 76 temporal squeezes | `_VAE_COUNT`, VAE structural mapper and squeeze rule | Exact names/shapes; dtype and squeeze count checked | N020; no service profile activated | Synthetic complete contract and non-unit temporal-kernel rejection | Artifact-bound / protocol-bound |
| Runtime admission while ConvRot is unimplemented | `ComponentMappingEvidence.loader_compatible` and `require_loader_compatibility` | Always false / raises `unsupported_quantization` in this metadata-only slice | N020; no service route registered | Failure assertion in focused test | Safety-bound |

## Handoff

- **Current status:** `TESTING`; header mapping and focused CPU checks pass, loader readiness remains blocked.
- **What was already done:** Six pinned-header fingerprints, 297/750/238 structural mapping, explicit quantization/dtype observations, a pure fail-closed preflight and N020 are in the worktree. No large weights, GPU or service run.
- **What the next agent must do:** Review the mapper and task audit, index N020, implement and test a correct ConvRot payload path and VAE placement under a new Configuration impact brief, then coordinate full-file acquisition and live qualification with PM.
- **What must not be repeated:** Do not reacquire the 18 official metadata files, re-probe unchanged public headers without a drift reason, or promote metadata closure into a live-load or multi-reference claim.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Qwen-Image-2.1 Pinned Package and CPU Preflight

## Task brief

- **Task name:** Q21-PACKAGE-CLOSURE.
- **Responsible role:** AI Engineer/Developer; PM owns shared editor integration and Git delivery.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol, as dispatched for the Qwen package slice.
- **Reasoning effort and reason:** `high` explicitly selected at dispatch because artifact identity, GGUF tensor mapping, companion format and dependency closure have high uncertainty.
- **Objective:** Build a project-local, pinned Qwen-Image-2.1 Q4_K_M component package and executable fail-closed CPU preflight before any GPU inference.
- **Current status:** `TESTING`; the metadata package and CPU header checks are implemented, but the selected community companion key convention still fails the direct-loader gate. The current editor does not advertise Qwen-Image-2.1.
- **What was already done:** Official base `b3179ad355be050328e483a9dfdd9e60cd62adfa`, community component revision `9413f0d899d055df39504a93561ca4671d11e3b6`, and WeeLLM `d833211e8f307282db2147dc2c9a92bf4363bf5b` were selected in N016. Community weights total 14,630,866,032 bytes. Installed Diffusers 0.40.0 lacks Qwen-Image-2.1 classes and the installed WeeLLM is an older commit.
- **Scope and affected files:** New Qwen-specific artifact/preflight module, exact allowlist manifests under `configs/`, focused tests, this task brief and Qwen research note. Do not change shared editor runtime, active FLUX profiles or common dependency pins during concurrent FLUX qualification.
- **Expected output:** Verified project-local metadata and component identities; bounded GGUF and safetensors header inspection; complete expected-key/shape/companion closure or a precise unsupported result; acquisition only through pinned sources and existing local-first policy.
- **Acceptance criteria:** No model identity inferred from filename. Fail on missing, stale, hash/size-mismatched, extra, escaped or incompatible artifacts before GPU work. Tests cover non-default local paths, network disabled, corrupt headers, duplicate tensors, mismatched shapes and cross-platform path behavior. Report actual local artifact hash evidence separately from upstream metadata.
- **Constraints and security cautions:** Project `.venv` and local caches/temp only. No secrets read, GPU, cloud call, system package installation, unpinned dependency update, full official weight duplication or production claim. Coordinate before a multi-gigabyte acquisition.
- **What must not be repeated:** The Qwen 3.5 VLM/embedding and FLUX qualification, prior N016 research without new evidence, or a service-only result presented as full correction flow.

### Configuration impact

- Artifact-bound approved source identities: official and community repository IDs, immutable revisions, selected filenames, byte lengths and SHA-256 values belong in a pinned Qwen-specific package allowlist. They are not user-tunable model substitutions.
- User-controlled local package, metadata/cache, staging and temporary paths use `ProjectPaths.resolve` and existing `ArtifactBootstrapper` policy. All paths must remain beneath the project root; no system/home fallback.
- Acquisition uses the existing explicit `DownloadPolicy` (`allow_network`, `download_missing`, authentication, deadlines and project-local cache/temp). Offline verification never contacts upstream. The package task adds no implicit network behavior.
- Family/variant/task/format/quantization and companion closure are explicit Qwen package identity. Unproven combinations fail before compute. No device, GPU, precision, RAM/VRAM, worker, concurrency, image geometry, sampling, service endpoint or lifecycle behavior changes in this slice; those fields remain in the later managed editor task and profiles.
- Header byte limits and parser depth/count caps are bounded safety/protocol invariants, documented and failure-tested. Any prospective operational timeout or size budget is configured rather than embedded.

## Completion report

- **Work completed:** Added a Qwen-specific pinned package manifest builder, strict project-local profile, official metadata bootstrap, offline component verification, bounded safetensors/GGUF header inspectors, complete exact tensor comparison and direct text-encoder name coverage check. Acquired only the 18 pinned official non-weight files into the ignored project-local model directory. Updated indexed N016 with fresh primary-source and header evidence.
- **Result and evidence:** Pinned official metadata was downloaded and then reverified offline: 18 files, 15,996,016 bytes, manifest SHA-256 `c6abd8954c582b2ac3bbb893c71dc37fbd8d9686dc5eed675d14ffe6b763e949`. This is local hash evidence for metadata only. Bounded HTTP Range reads returned 206 for the selected remote companion headers; the 9.35 GB encoder has 1,258 stored tensor names versus 750 official indexed names (352 exact overlaps), while community and official VAE headers each have 238 names with zero exact overlaps. The pinned WeeLLM text streamer and safetensors seeker do not demonstrate the required ComfyUI name remap. No large weight or GPU/model process was started.
- **Important changes and reasons:** The example profile keeps network acquisition disabled by default; actual metadata acquisition required an explicit non-default network/download override. The helper for community components verifies local hashes only and never initiates large acquisition. Separate header and tensor-comparison routines do not advertise runtime readiness. This avoids promoting a format label or partial key count into a capability.
- **Problems, risks and remaining work:** The selected int8 encoder and BF16 VAE require a source-verified, complete name/shape/dtype conversion and dequantization contract before the 14,630,866,032-byte set is worth acquiring. Installed Diffusers/WeeLLM are still not the selected Qwen21-capable pair. Complete transformer mapping, 8 GB RAM/VRAM behavior, true concurrency, service transport and full durable correction flow remain untested. Windows test symlink creation is unavailable here, so the Qwen-specific escape test skips; existing cross-platform path tests exercise symlink containment where supported.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Official/community repository, revision, filename, size and SHA-256 | `qwen21_artifacts.py` immutable approved manifest tuples | `ArtifactManifest` plus complete size/hash verification; no model substitution | N016 and `configs/qwen21-package.example.json` | Manifest identity unit test; 18-file local acquisition and offline reverify; synthetic hash-tamper failure | Artifact-bound |
| Official metadata destination | `official_destination` | `ProjectPaths.resolve`, distinct project-local model directory | `configs/qwen21-package.example.json` | Non-default `models/override/official` and traversal/symlink tests | Configurable |
| Transformer, encoder and VAE destinations | `transformer_destination`, `text_encoder_destination`, `vae_destination` | `ProjectPaths.resolve`, no parent/child overlap; local verified components only | `configs/qwen21-package.example.json` | Non-default transformer path, overlap/traversal tests; absent component offline failure | Configurable |
| Network and missing-file acquisition | `allow_network`, `download_missing` | Both explicit booleans; download requires network; bootstrap disabled by default | `configs/qwen21-package.example.json` | Offline missing failure and invalid download/network combination; actual metadata download used true/true | Configurable |
| Download authentication | `authentication`, `token_path` | Anonymous or project-local direct `.secrets` child; existing `SecretLoader` handles contents at runtime only | `configs/qwen21-package.example.json` | Malformed token path and anonymous/token mismatch failures | Configurable |
| Profile, tensor-header, tensor-count and rank bounds | `MAX_QWEN21_PROFILE_BYTES`, `MAX_SAFETENSORS_HEADER_BYTES`, `MAX_TENSOR_ENTRIES`, `MAX_GGUF_METADATA_ENTRIES`, `MAX_TENSOR_RANK`, `MAX_TENSOR_DIMENSION` | Bounded parser; no payload tensor allocation | Qwen package task and N016 | Oversized safetensors header, malformed metadata, duplicate names and GGUF count attack tests; profile schema failure | Safety-bound |
| Exact tensor names, shapes, dtypes and approved safetensors dtypes | `assess_direct_text_encoder_names`, `compare_exact_tensors`, `_SAFETENSORS_DTYPE_BYTES` | Full key set comparison; missing/extra/shape/dtype mismatch fail, unknown dtype rejected | Qwen package task and N016 | Synthetic direct-name, integrity, shape/dtype and unknown-dtype failures | Protocol-bound / artifact-bound |

Focused validation: `.venv/Scripts/python.exe -m pytest tests/unit/test_qwen21_artifacts.py tests/unit/test_model_artifacts.py tests/unit/test_editor_model_packages.py -q` => 85 passed, 1 symlink-host skip. Ruff check/format, Flake8 and strict mypy of the changed source passed. Full Python/Ubuntu CI and live Qwen inference were not run for this isolated slice; PM owns integration testing.

## Handoff

- **Current status:** `TESTING` package/preflight slice; official metadata is locally verified, but the selected community companion set is not loader-compatible under present evidence.
- **What was already done:** Exact official and community allowlists, local metadata hashes, strict project-local profile, bounded local tensor readers and direct text-name gate are implemented; N016 records the remote header mismatch. No community weights/GPU/secret/cloud call was used.
- **What the next agent must do:** Find and verify an architecture-specific encoder/VAE mapping against every expected key, shape and dtype, including int8 scale semantics; pin a Qwen-capable Diffusers/WeeLLM set without breaking FLUX, then acquire the three exact files and run the local package preflight before service integration and full-flow testing. Independent QA should review this package slice first.
- **What must not be repeated:** Do not redownload official metadata, infer compatibility from a GGUF filename or equal VAE tensor count, acquire all 14.63 GB before proving the companion conversion, claim 10-input/8GB/concurrency/full-flow readiness, or treat a direct-name mismatch as a model-family failure.

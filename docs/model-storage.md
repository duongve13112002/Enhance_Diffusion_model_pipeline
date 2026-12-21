# Project-Local Model and Cache Storage

## Default layout

All local model artifacts default to the project, not the user's home-directory cache:

```text
<project_root>/models/
  qwen35-2b/
  llama.cpp/
  sam3/
  embedding/
  editors/
    sdxl-inpaint-<revision>/
<project_root>/.cache/
  models/
  downloads/
  runtime/
<project_root>/.tmp/
<project_root>/wheelhouse/
<project_root>/build/
```

These are documented defaults, not machine-specific absolute paths. Qwen and llama.cpp currently use `models/qwen35-2b/` and `models/llama.cpp/<os>-<architecture>-<accelerator>-<release>/`. Allow configurable paths only when they remain under the project root. Distinguish the logical project root from the current working directory; launching from another directory must not relocate model files accidentally.

The root `models/README.md` documents this policy. Model/runtime files are ignored and are never bundled in Git.

## Resolution algorithm

1. Resolve the project root using validated configuration or a documented project-root discovery rule.
2. If the user configured a path for a particular model, resolve it against the documented project base, normalize it and verify that its real target remains under the project root after symlink/junction resolution. Validate required files, version and compatibility. If it escapes the root or is otherwise invalid, fail clearly; do not silently fall back to a different model.
3. Without a per-model override, use that model's documented directory under the configured project model root.
4. If a complete compatible artifact set is already present, use it locally.
5. If it is missing, check whether the adapter implements downloading for that model and whether the configured download policy permits it. Check network permission, license/gating, authentication and available storage. If all conditions hold, download into the resolved project model directory and project-local temporary/cache paths.
6. If download is unsupported, disabled, denied, or cannot produce a complete compatible set, stop with actionable instructions identifying the missing model/files. Do not populate global caches, select another model, or fake inference.

A default missing-model download is a setup/bootstrap operation with explicit policy, not an unannounced network side effect in a unit test. A user can enable bootstrap downloading in configuration. Normal inference consumes validated local artifacts and should use the backend's offline/local-only controls.

## Artifact sets

Qwen GGUF requires its correct multimodal projector and relevant metadata. The selected pair is pinned by repository revision, exact filename, size and SHA-256. Windows llama.cpp release archives additionally pin every promoted executable/library member. Linux source builds verify the release tag's commit and write a hash manifest next to the promoted executable. SAM 3 Transformers requires its compatible snapshot configuration, processor/tokenizer and weights; a lone native checkpoint is not automatically valid. The embedding model and local editor may each require additional tokenizers, encoders or VAEs.

The approved first local editor is the exact 18-file SDXL Inpainting 0.1 FP16 Diffusers closure under `models/editors/sdxl-inpaint-<revision>/`. It excludes duplicate FP32 weights and example images. The manifest pins every file, a 40-character repository revision and the roughly 6.94 GB selected total. Normal inference is offline-only after verification.

The offline SHA-256 memo binds the resolved path, expected digest and size, device, inode, size, modification time and change time. Only settled files at least two seconds old are eligible for reuse. The entry, marker and directory checks still run. Windows change time records creation, so the registered multipart and native runtime checks always hash every byte there. For other Windows files a same-size rewrite with a restored modification time can evade the process memo. Explicit fresh verification bypasses the memo.

During setup, reuse a compatible installation or adopt exact unmarked bytes with a create-only manifest. Recheck custody after taking the lock and before promotion. Preserve a conflicting marker or nonempty destination and stop. Only the pre-R3-PREC marker of the same manifest (every field but `weights_variant`) is replaced, after every file is hashed again. A failed promotion restores the empty destination it removed. Use the [Qwen4 measurement procedure](note/R3-vast-round-plan.md#l40s-measurement-inputs-decisions-706-and-835) for its split artifacts.

Sprint 5 also defines one exact FLUX.2 Klein private-evaluation bundle: the pinned Black Forest Labs component allowlist, an Unsloth Q4_K_M transformer GGUF and an Unsloth Qwen3-4B Q5_K_M text-encoder GGUF. Each of the three destinations is independently configurable below the project root and independently pinned by manifest identity, file size and SHA-256. Bootstrap downloads only those allowlists; it never clones either complete multi-quantization repository. This bundle does not become production-ready merely because it verifies or loads.

The implemented Qwen, SAM, SDXL and FLUX bootstraps all follow the local-first rule. They relocate only manifest destinations, never artifact identity. Exact local files are adopted and marked atomically; missing files may download only under the explicit network/download/credential/license gates; non-empty invalid destinations fail closed. Normal runtimes remain offline-only.

OCR readers (R3-OCR-READERS) store weights under `models/ocr/`: `surya-0.17.1/text_detection/2025_05_07`, `surya-0.17.1/text_recognition/2025_09_23` and `paddleocr-vl-1.6-<revision>`. Size and hash are verified before every worker start; the OCR cache is `.cache/ocr` and its temp tree `.tmp/ocr`. The `vlm` reader has no weights here.

A Gemini-hosted model is accessed by configured remote model ID and has no local checkpoint download. Do not invent a local Gemini model folder or confuse it with the local editor requirement.

## Caches and implementation safeguards

Configure download, cache, temporary, wheel and build locations explicitly for the libraries actually used, including subprocesses and build-isolation environments. Verify supported environment variables and cache arguments in the selected versions. No hidden fallback to a home-directory cache or operating-system temporary directory is acceptable.

Use atomic/staged downloads and integrity/completeness checks. Never expose partially downloaded files as a ready model. Protect concurrent bootstrap operations with a per-artifact lock; independent workers must not race to overwrite the same model. Capture repository/revision, artifact hashes when feasible, acquisition status and actual paths.

The bootstrap lock (`InterProcessArtifactLock` in `model_artifacts.py`) is a lock file whose owner refreshes its mtime every heartbeat interval (a third of the stale age, clamped to 10 ms to 1 s). A waiter removes the file once its mtime is `stale_lock_seconds` old. The owner counts the lock as lost when the file names another owner or is gone, or when no refresh has succeeded for the stale age minus one interval. It then stops before promotion, and it removes the shared download cache only while it still provably holds the lock, whatever error stopped it. `stale_lock_seconds` must be at least 0.03 s, so that refresh budget is always positive. Clock assumption: a waiter compares the file mtime with wall-clock time, while the owner measures its budget with a monotonic clock. Owner and waiters must therefore share one host clock, or a filesystem whose mtimes follow it. A large wall-clock step, or a network filesystem with a skewed clock, can make a live lock look stale.

**Configuration of the bootstrap stale age (R2 WP12-A1).** The managed artifact bootstraps driven by `cli.py` take the stale age from `model_setup.bootstrap_stale_lock_seconds` (1 to 86,400 s; every tracked profile with `model_setup` keeps the former source value, 3,600 s). It is no longer a hidden source default. A profile whose `model_setup` is `null`, such as the knowledge and correction service examples, refuses acquisition. The lock wait is configured too: `model_setup.bootstrap_lock_timeout_seconds` (above 0, at most 86,400 s; every tracked profile keeps the former source value, 30 s) reaches `ArtifactBootstrapper.lock_timeout_seconds` for SAM 3, SDXL, FLUX.2, Qwen-Image and Qwen3 embedding acquisitions. A bootstrapper without a configured wait refuses acquisition instead of using a default. The poll interval (`lock_poll_seconds`) stays a protocol-bound source constant: it only sets how often a waiter re-checks the lock file, not how long it waits (QA P3-9).

**GPU lease files.** These are the files under `gpu_sharing.lease_directory`, which must be under `.tmp/`. They are empty lock targets named `gpu-<index>.lock`. They hold no data, and the lease is the OS lock on them, not the file itself. A leftover file after a crash is harmless. They are created with mode `0600`, so services that share a lease directory run as one OS user; containerized services mount the same host directory at `<project_root>/.tmp/gpu-leases` (see [GPU execution](gpu-execution.md#sharing-gpus-between-independent-services-r2-wp12-a1)).

**Outbound CA bundles (R2 WP12-A1 QA P1-1).** A `tls_ca_bundle_file` is public trust material, not a credential. It is a project-relative `.pem` or `.crt` file outside `.secrets/`, at most 4 MiB, for example `./tls/internal-ca.pem`. It is operator-supplied and never downloaded. `.gitignore` already excludes `*.pem`; an operator who uses a `.crt` bundle that names private infrastructure must keep it out of Git.

External model/cache/build/temp/output paths are invalid for client-side or project-managed artifacts even when explicitly supplied. A project-managed separate process is not an exception. An explicitly configured compatible external service owns its remote infrastructure independently; the client exchanges bounded bytes/identities, does not resolve the service's paths and does not claim its remote artifacts as project-owned. Do not follow untrusted model-generated URLs. Protect credentials and respect gated access.

## Git and tests

Weights, caches, private inputs and credentials are excluded from Git. Do not disable the ignore rules simply to make a test or push easier.

CPU tests must cover default resolution from another working directory, valid overrides, invalid overrides, incomplete checkpoints, download-disabled errors, supported mocked bootstrap, unsupported download, permissions, interrupted download and concurrency. Mocked downloading verifies control flow, not access to real model weights. Live download tests require separate permission and bounded disk/network use.

## D3 safetensors package storage (2026-10-01 candidate)

`editor.local.safetensors_package` uses project-relative models paths and a configs path for the separately reviewed ArtifactManifest. Its canonical SHA-256 is explicit. The manifest destination is the companion root and includes every chosen file with exact size/hash; a matching `.artifact-manifest.json` marker is required. Repository/revision remain the pinned official family identity, and companion bytes must match the existing approved official metadata manifest. Do not invent provenance for a third-party checkpoint: a differently sourced artifact still requires its own reviewed identity and adapter rather than claiming the official revision.

A complete snapshot follows the standard component subdirectories and safetensors shard indexes. A component layout selects a transformer safetensors file within the same declared closure; companion text-encoder/VAE weights remain complete Diffusers components. Byte parsing establishes format before suffix validation; renaming GGUF or a mislabelled safetensors shard is refused. Extra/unselected checkpoint files are refused, as are symlinks/junctions and remote model code. The loader writes no converted checkpoint and never downloads missing files. Missing layouts are setup failures, and live loading is not_run under decision 106.

Attempt 2 does not advertise Qwen ComfyUI components: their official provenance at `Qwen/Qwen-Image-2.1@b3179ad355be050328e483a9dfdd9e60cd62adfa` is unverified. The Qwen single-file selection accepts only the official Diffusers convention and still requires a separately reviewed exact official-source manifest; its configured digest cannot authorize misattributed community files. No new artifact manifest or download was created. The Klein tie-aware closure accepts canonical-only text weights, or alias-present weights whose stored alias payload is byte-identical to the canonical tensor (a differing alias is refused as `tied_alias_value_mismatch`, never replaced), using validated config and pinned library declarations; it always requires the canonical tensor. Official weight files pinned in the approved companion manifests are size/hash verified in the safetensors package as well: the FLUX VAE, and for Qwen the official F32 VAE (`QWEN21_VAE_MANIFEST_*`); a different, renamed or sharded Qwen VAE is refused until P4. An alias payload containing NaN is refused as `tied_alias_nan_payload`, because the pinned loader would not tie it. The official Klein text-encoder index is absent locally and was not read. Worker loader implementation is distinct from served qualification: current tooling cannot qualify these identities and startup returns `qualification_required` until P4 adds support. Historical reports/authorizations remain unchanged and stale as inventoried in the D3 report.

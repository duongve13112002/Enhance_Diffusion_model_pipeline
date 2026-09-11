# N006: Qwen3.5-2B GGUF Service Selection and Validation

Status: implemented and Windows/RTX 5070 smoke-tested; extended planner-quality gate failed; Linux/H200 live validation pending. Owner: project PM. Created: 2026-09-11. Updated and accessed: 2026-09-12. Supersedes no earlier note.

## Question and purpose

Which model artifacts, runtime boundary and validation gates should Sprint 2 use for a project-local Qwen3.5-2B vision service?

This note supports the Sprint 2 implementation, `docs/qwen-vlm.md`, artifact bootstrap, OpenAI-compatible client, Windows release runtime, Linux source-build path and GPU smoke tests. Evidence categories below distinguish source inspection, local artifact verification and live execution.

## Inspected sources

- The [official Qwen3.5-2B model card](https://huggingface.co/Qwen/Qwen3.5-2B) identifies the post-trained model as image-text-to-text and demonstrates multimodal Chat Completions requests. It also states that Qwen3.5 does not use the earlier `/think` and `/nothink` soft switch and warns that the 2B model may enter thinking loops in thinking mode.
- The [official Qwen3.5 collection](https://huggingface.co/collections/Qwen/qwen35) contains the Qwen-published 2B model, but the inspected collection does not contain a Qwen-published 2B GGUF repository. The model page links to external quantizations.
- The [official llama.cpp multimodal documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) documents `llama-server` multimodal input through the OpenAI-compatible `/chat/completions` API, local `-m` plus `--mmproj` loading, and optional projector CPU placement through `--no-mmproj-offload`.
- The [official OpenAI Python library](https://github.com/openai/openai-python) supports an explicit custom `base_url`, bounded timeout/retry configuration and image-bearing requests. The project must require the local base URL so an omitted setting cannot fall back to a public endpoint.
- The third-party [Unsloth Qwen3.5-2B GGUF repository](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) contains non-MTP 2-bit candidates and matching projector files. Historical repository evidence identifies `Qwen3.5-2B-UD-Q2_K_XL.gguf` at 966,533,376 bytes with SHA-256 `dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb`, and `mmproj-F16.gguf` at approximately 668 MB with SHA-256 `7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7`. These are third-party conversion artifacts, not Qwen-published binaries.
- The [official llama.cpp build guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md) documents CMake builds and `-DGGML_CUDA=ON`. Official b10883 assets provide Windows CUDA archives but no equivalent Linux CUDA archive, so the Linux path builds the pinned source commit inside project-owned cache/build directories.
- Official llama.cpp issue [#25717](https://github.com/ggml-org/llama.cpp/issues/25717) reports CUDA illegal-memory failures for Qwen3.5 multimodal processing and identifies M-RoPE image-position handling as a working hypothesis. Issue [#19980](https://github.com/ggml-org/llama.cpp/issues/19980) separately records projector memory-accounting risk and `--no-mmproj-offload` as a workaround.

## Findings

1. The user approved the third-party GGUF direction. The selected files are pinned to Hugging Face revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`; local sizes and SHA-256 values match the manifest. The public repository was downloaded anonymously, so the configured Hugging Face token was not read.
2. `UD-Q2_K_XL` is the preferred 2-bit candidate for initial evaluation because it is the largest of the inspected non-MTP 2-bit variants and therefore the least aggressive option within the user's 2-bit constraint. This is a quality hypothesis, not benchmark evidence. `UD-IQ2_M` and `UD-IQ2_XXS` remain smaller alternatives.
3. `mmproj-F16.gguf` is the preferred initial projector candidate for the 8 GB Windows profile. Its lower storage/memory footprint than F32 and broad GPU compatibility are useful, but correctness must be proven by image-dependent tests against the exact paired revision.
4. The verified runtime is official llama.cpp b10883 at commit `91f6a6cf361385700bbe15981f0f39909df77498`. Windows uses hash-pinned CUDA 13.3 archives. Linux builds the same commit locally with static project libraries, CUDA enabled, network-gated source acquisition and project-local CMake outputs.
5. Normal inference should load only already-validated local artifacts. A separate explicit bootstrap command may download to a staging directory, verify every expected file, atomically promote the complete set and write a manifest. The public Unsloth repository should be downloaded anonymously unless authentication is actually required; the presence of the user's Hugging Face token does not justify reading it.
6. Sprint 2 should implement the audit stage and one bounded structural-repair path first. Verification of edited candidates belongs with later end-to-end/editor work, although the transport should be reusable.
7. A JSON-shaped response is insufficient. The delivered live gate sends the same schema/question to materially different image-generated fox/car fixtures and requires distinct correct subjects. A separate minimal V06 no-op audit must validate through the application AuditPlan validator.
8. On the RTX 5070, fully offloading both the model and projector failed once while reasoning/template behavior was still automatic. CPU model plus GPU projector, partial model offload plus GPU projector, and full 25/25 model layers plus GPU projector all passed with `--reasoning off --reasoning-budget 0`. The final profile therefore keeps the projector on GPU and locks non-thinking behavior; CPU projector remains a slower fallback, not the selected default.

## Implemented decision

Use the non-MTP `unsloth/Qwen3.5-2B-GGUF` `UD-Q2_K_XL` candidate with `mmproj-F16.gguf`, both from one immutable revision, behind pinned official llama.cpp b10883. The Windows 8 GB profile uses one worker, 25 GPU layers, a GPU projector, 1,024 image tokens and server-level reasoning disabled. The supervisor starts per owned task and terminates immediately afterward. External Qwen services use the same OpenAI-shaped protocol through explicit HTTPS plus an opaque service credential; they do not claim local artifact ownership.

## Actual local evidence

- Host: Windows 11, Python 3.12.10 project `.venv`, NVIDIA GeForce RTX 5070 Laptop GPU with 8,151 MiB reported board memory, driver 616.92.
- Qwen files: 966,533,376-byte model and 668,227,264-byte projector; both SHA-256 verified. Current model-manifest digest: `a4be67612cb7298a86537c524b1be9b068bc95a5f028fe4362afbb1a5a25b125`.
- Runtime: b10883 reports build commit `91f6a6cf3`; Windows runtime-manifest digest: `18c9cc36cd97937da8336b24dcf7d6699eccf7a3ff448d9997bd39a914897f99`.
- Final image-dependence smoke: fox and car both identified correctly; startup 2.094 seconds; inference 3.281 and 0.703 seconds; sampled peak process working set 1,813,696,512 bytes; sampled peak total board use 2,328 MiB.
- Final AuditPlan smoke: `A fox.` produced one validated satisfied requirement and `unchanged`; sampled peak process working set 1,760,858,112 bytes; sampled peak total board use 2,328 MiB. This rerun used the final prompt hashes: `VLM_BASE_V06` `b2370e4ce40b2b713eb6862cb0a620d3b4d862ef3a3524e340a99b82c72d984e` and `AUDIT_PLAN_V06` `416176ed00591c5661a76e4b2d58b26f46ef7cf8f6c46878f8909e2ccf5469f0`.
- Both final runs reported `service_stopped=true`; observed board use returned from the project process level to 0 MiB and no `llama-server` remained. Generated fixtures, raw responses and detailed evidence are ignored under `runs/`.
- Extended semantic evaluation did not meet the production audit bar. The model omitted a negative requirement, collapsed a multi-obligation relation/scene prompt into one entity requirement, emitted unjustified full-frame entity boxes and looped until truncation while incorrectly dismissing a missing car. Fail-closed transport/lifecycle behavior worked, but schema validity alone could not detect omitted obligations.

## Remaining validation

- Authenticated Actions run `34629159276` established that Windows passed every workflow step while Ubuntu failed strict mypy at direct Windows-only `ctypes.windll` access. The capability-checked fix shipped in `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79`; follow-up run `34629947969` passed every Windows and Ubuntu step. This CPU CI result remains separate from Linux/H200 live inference evidence.
- Build and smoke the pinned Linux CUDA runtime on the actual H200 host. Do not extrapolate the Windows measurements.
- Add a trusted frozen requirement ledger from an upstream or separately evaluated text-understanding stage so audit coverage can be checked deterministically. Alternatively, evaluate a higher 2B quantization against the fixed matrix before changing architecture. Do not silently substitute either approach.
- Continue human-reviewed coverage for multilingual and ambiguous prompts after the omission problem is addressed.
- Retain the GPU-projector regression test when changing llama.cpp, CUDA, driver, projector or prompt-template behavior.

## Closed user decisions and remaining verification

- Approved: third-party Unsloth non-MTP `UD-Q2_K_XL` plus same-revision F16 projector.
- Approved: prefer a pinned project-local official llama.cpp CUDA prebuilt, with a project-local source build only if compatibility requires it.
- Approved: controlled model/runtime download and bounded RTX 5070 live smoke are in Sprint 2.
- Verified on Windows/RTX 5070: immutable artifacts, b10883 runtime, multimodal transport, JSON-schema output, minimal AuditPlan, sampled 8 GB fit and deterministic process teardown.
- Failed/pending: the current 2-bit model is not accepted as the sole production requirement planner; ledger architecture or a higher-quantization evaluation needs user approval.
- Pending: Linux/H200 live build/inference and broader task-quality evidence after the planner decision.

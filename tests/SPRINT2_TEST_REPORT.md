# Sprint 2 Qwen Vision Audit Test Report

Date: 2026-09-12. State: Windows implementation/basic live gates passed; extended semantic planner gate failed; Linux/H200 live validation pending.

## Scope delivered

- Strict context-bound AuditPlan models and application validation.
- Deterministic V06 audit/schema-repair prompt rendering.
- Pinned OpenAI-compatible multimodal client for managed-local or explicit external HTTPS services.
- Immutable Qwen/projector and native runtime manifests, atomic project-local acquisition and offline verification.
- Official b10883 Windows CUDA release path and pinned Windows/Linux source-build support.
- Owned llama.cpp start/readiness/stop lifecycle with zero idle grace.
- Private raw-response artifacts and redacted public failures.
- Bounded image-dependence and full AuditPlan live-smoke commands.

## Environment and artifact evidence

- Host: Windows 11, Python 3.12.10 in `<project_root>/.venv` with user site disabled.
- GPU: NVIDIA GeForce RTX 5070 Laptop GPU; 8,151 MiB reported board memory; driver 616.92; compute capability 12.0.
- Qwen: `unsloth/Qwen3.5-2B-GGUF` revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`.
- Model: `Qwen3.5-2B-UD-Q2_K_XL.gguf`, 966,533,376 bytes, SHA-256 `dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb`.
- Projector: `mmproj-F16.gguf`, 668,227,264 bytes, SHA-256 `7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7`.
- Current Qwen manifest digest: `a4be67612cb7298a86537c524b1be9b068bc95a5f028fe4362afbb1a5a25b125`.
- llama.cpp: official b10883, commit `91f6a6cf361385700bbe15981f0f39909df77498`, Windows CUDA 13.3 bundle; runtime manifest digest `18c9cc36cd97937da8336b24dcf7d6699eccf7a3ff448d9997bd39a914897f99`.
- Runtime dependencies added in the isolated environment: `openai==3.13.0`, `huggingface-hub==1.31.0`, `httpx==0.28.1`. `pip check` passed.
- The public Hugging Face repository was acquired anonymously. No Hugging Face or Gemini credential value was read. Gemini was not called.

## CPU unit and integration result

Command:

```text
.venv/Scripts/python.exe -m pytest -q --cov=image_correction --cov-report=term-missing
```

Result after the Linux CI portability hotfix: 306 passed, 2 platform skips, 85.03% branch-aware coverage. The skips are Windows symlink creation and POSIX permission-mode behavior. CPU tests cover platform/path rejection, exact immutable manifests/directories, download locks/staging/integrity, scoped Hub caches with Xet disabled, source-build command construction/tree cleanup, OpenAI transport, external endpoint security, image order/hash/budgets, enhanced-prompt authority, reference scope, schema repair, AuditPlan invariants, raw-response ownership/redaction, authoritative CPU/GPU placement, readiness, retryable stop ownership and fail-closed Windows RSS probing when the platform loader is unavailable.

Additional passed checks: Ruff check/format, strict mypy across all 22 source modules, Flake8, compileall, `pip check`, AGENTS.md/CLAUDE.md byte equality, offline artifact verification and offline wheel-resolution dry run. The Windows wheelhouse contains 49 files for the 49-package environment snapshot.

## Live image-dependence gate

Fixtures were created with the built-in image-generation tool: one red fox in a meadow and one blue compact car on a road. They are ignored under `runs/` and are not shipped as repository data.

Final command used the managed Windows profile, the same prompt/schema and both images. Result:

- Expected/observed subjects: `fox`, then `car`.
- Startup: 2.094 seconds.
- Inference: 3.281 seconds, then 0.703 seconds.
- Sampled peak process working set: 1,813,696,512 bytes.
- Sampled peak total board use: 2,328 MiB.
- After teardown: observed board use 0 MiB; `service_stopped=true`; no `llama-server` remained.

This proves image-bearing transport/projector use for the two fixtures. It is not a broad visual-quality benchmark.

## Live AuditPlan gate

Input prompt: `A fox.` with the generated fox image. Result:

- One satisfied entity requirement with a trusted `original_prompt` source span.
- Recommendation: `unchanged`.
- No edits, regions, questions or retrieval requests.
- Sampled peak process working set: 1,760,858,112 bytes.
- Sampled peak total board use: 2,328 MiB.
- After teardown: observed board use 0 MiB; `service_stopped=true`; one private raw response retained.

The rerun used the final tracked prompt content. Its recorded prompt provenance is `VLM_BASE_V06` SHA-256 `b2370e4ce40b2b713eb6862cb0a620d3b4d862ef3a3524e340a99b82c72d984e` and `AUDIT_PLAN_V06` SHA-256 `416176ed00591c5661a76e4b2d58b26f46ef7cf8f6c46878f8909e2ccf5469f0`.

This proves one real response can pass the full application validator. It does not certify complex counts, relations, negation, missing objects, multilingual prompts or ambiguity handling.

## CUDA regression investigation

An early full-GPU run failed while processing an image with `cudaStreamSynchronize` / `CUDA error: unknown error`. The server was stopped and no process remained. The test matrix then showed:

| Model placement | Projector placement | Reasoning | Result |
|---|---|---|---|
| CPU | GPU | off | passed |
| 16 GPU layers | GPU | off | passed |
| 24 GPU layers | GPU | off | passed |
| full 25/25 GPU layers | GPU | off, budget 0 | passed |
| full GPU | CPU | off | passed, materially slower |

The final selected profile uses full GPU model/projector placement and enforces `--reasoning off --reasoning-budget 0`. The failure is consistent with open upstream Qwen3.5 M-RoPE/image-position CUDA reports, but this project does not claim a formally proven upstream root cause. Keep the live gate when changing model, projector, prompt ordering, llama.cpp, CUDA or driver.

## Cross-platform status

- Shared code, contracts, path rules, endpoint format, process lifecycle and tests support Windows and Linux.
- Windows uses a platform/hash-pinned official release archive.
- Linux uses a pinned, network-gated project-local source build with system Git/CMake/CUDA treated as prerequisites.
- Authenticated inspection of GitHub Actions run `34629159276` superseded the earlier `not_observed` status. Windows passed every install, static, test, compile and synchronization step. Ubuntu passed installation, Flake8 and Ruff, then failed strict mypy because Linux ctypes stubs do not expose direct `ctypes.windll` access; later steps were skipped.
- The portability hotfix now performs a capability-checked Windows loader lookup and has a regression test for the unavailable-loader path. It was delivered in commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79`. Post-fix Actions run `34629947969` passed: Ubuntu completed every step in 48 seconds and Windows completed every step in 1 minute 9 seconds. The remaining Node 20 deprecation annotation comes from the commit-pinned checkout/setup actions and did not affect the result.
- Linux source compilation and H200 live inference are `not_run`; no Windows result is extrapolated to them.

## Extended semantic quality findings

Additional generated-fox evaluations were run after the basic gates:

- `Exactly one fox.` initially produced an invalid status/observation pairing. After the prompt contract was clarified, it validated and correctly used `kind=count`, but still emitted an unjustified full-frame entity box.
- `A fox with no car.` initially used an invalid `not_applicable` observation. After clarification, a later valid plan omitted the negative car requirement entirely and therefore passed structural validation without full semantic coverage.
- `A red fox standing in a green meadow.` collapsed entity, color, action/relation and scene obligations into one `entity` requirement despite coverage text mentioning them.
- `A fox beside a blue car.` omitted the missing car/relation, claimed no edit was needed and repeated that claim until the response hit the output limit. The client correctly returned `truncated_response`, retained the raw artifact and stopped the service.

These are model-quality failures, not transport failures. They show that the 2B 2-bit VLM cannot currently be the sole source of a production requirement ledger. Structure/policy validators cannot detect a semantically omitted obligation when no trusted ledger exists to compare against.

Recommended next decision: keep this small model as a bounded visual observer, but provide a frozen requirement ledger from a separately evaluated text-understanding stage/upstream contract before visual audit. As a lower-cost alternative experiment, evaluate a higher Qwen3.5-2B quantization against the same fixed matrix before changing architecture. Either option requires user approval; no model is silently substituted.

SAM 3, embeddings, Gemini, the local editor and end-to-end correction remain outside Sprint 2. External Qwen configuration is contract-tested but was not called against a real remote deployment. No paid/cloud request occurred.

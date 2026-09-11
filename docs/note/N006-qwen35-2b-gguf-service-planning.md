# N006: Qwen3.5-2B GGUF Service Planning

Status: current planning evidence; artifact/runtime choice awaits user approval and live validation. Owner: project PM. Created and accessed: 2026-09-11. Supersedes no earlier note.

## Question and purpose

Which model artifacts, runtime boundary and validation gates should Sprint 2 use for a project-local Qwen3.5-2B vision service?

This note supports the proposed Sprint 2 plan, `docs/qwen-vlm.md`, model bootstrap, the OpenAI-compatible client and future GPU smoke tests. It is not evidence that a GGUF, projector or llama.cpp build has been downloaded or executed.

## Inspected sources

- The [official Qwen3.5-2B model card](https://huggingface.co/Qwen/Qwen3.5-2B) identifies the post-trained model as image-text-to-text and demonstrates multimodal Chat Completions requests. It also states that Qwen3.5 does not use the earlier `/think` and `/nothink` soft switch and warns that the 2B model may enter thinking loops in thinking mode.
- The [official Qwen3.5 collection](https://huggingface.co/collections/Qwen/qwen35) contains the Qwen-published 2B model, but the inspected collection does not contain a Qwen-published 2B GGUF repository. The model page links to external quantizations.
- The [official llama.cpp multimodal documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) documents `llama-server` multimodal input through the OpenAI-compatible `/chat/completions` API, local `-m` plus `--mmproj` loading, and optional projector CPU placement through `--no-mmproj-offload`.
- The [official OpenAI Python library](https://github.com/openai/openai-python) supports an explicit custom `base_url`, bounded timeout/retry configuration and image-bearing requests. The project must require the local base URL so an omitted setting cannot fall back to a public endpoint.
- The third-party [Unsloth Qwen3.5-2B GGUF repository](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) contains non-MTP 2-bit candidates and matching projector files. Historical repository evidence identifies `Qwen3.5-2B-UD-Q2_K_XL.gguf` at 966,533,376 bytes with SHA-256 `dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb`, and `mmproj-F16.gguf` at approximately 668 MB with SHA-256 `7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7`. These are third-party conversion artifacts, not Qwen-published binaries.

## Findings

1. The requested model identity is valid and multimodal, but the GGUF supply-chain decision is unresolved. Using a third-party quantization requires explicit publisher acceptance, immutable repository revision, exact filenames, remote metadata, local SHA-256 verification and license/provenance recording.
2. `UD-Q2_K_XL` is the preferred 2-bit candidate for initial evaluation because it is the largest of the inspected non-MTP 2-bit variants and therefore the least aggressive option within the user's 2-bit constraint. This is a quality hypothesis, not benchmark evidence. `UD-IQ2_M` and `UD-IQ2_XXS` remain smaller alternatives.
3. `mmproj-F16.gguf` is the preferred initial projector candidate for the 8 GB Windows profile. Its lower storage/memory footprint than F32 and broad GPU compatibility are useful, but correctness must be proven by image-dependent tests against the exact paired revision.
4. llama.cpp is the best-fit initial service runtime for the required GGUF plus projector topology. Use a pinned official project-local binary bundle or project-local source build. Do not use WinGet/global installation, `-hf` implicit caching, `main`, `latest` or an unverified nightly in production configuration.
5. Normal inference should load only already-validated local artifacts. A separate explicit bootstrap command may download to a staging directory, verify every expected file, atomically promote the complete set and write a manifest. The public Unsloth repository should be downloaded anonymously unless authentication is actually required; the presence of the user's Hugging Face token does not justify reading it.
6. Sprint 2 should implement the audit stage and one bounded structural-repair path first. Verification of edited candidates belongs with later end-to-end/editor work, although the transport should be reusable.
7. A JSON-shaped response is insufficient. Live acceptance must prove image dependence by sending the same question to materially different images, reject text-only or mismatched-projector behavior, detect truncation/thinking loops and validate semantic cases including no-op, negation, count, relation, missing object and ambiguity.

## Proposed decision

Use the non-MTP `unsloth/Qwen3.5-2B-GGUF` `UD-Q2_K_XL` candidate with `mmproj-F16.gguf`, both from one immutable revision, behind a pinned project-local official llama.cpp CUDA build. Treat this as a proposal until the user accepts the third-party publisher and live-download scope. Preserve a CPU placement option for diagnostics; use one GPU worker on the RTX 5070 profile and stop the server immediately when the owned queue becomes idle.

## Required implementation-time validation

- Resolve an immutable Hugging Face revision and verify current file metadata before download; recompute SHA-256 locally before promotion.
- Inspect the selected llama.cpp build's actual `llama-server --help`, multimodal behavior, chat template, JSON-schema support, device flags and shutdown behavior. Pin the tested build and checksums.
- Inspect and pin the installed `openai` and `huggingface_hub` versions and the exact methods/arguments used. Do not rely on a moving documentation branch as an API pin.
- Measure peak RAM/VRAM, startup/shutdown time, prompt/image token use and output termination on the user's actual 8 GB GPU. No H200 extrapolation is permitted.
- Retain raw responses as private run artifacts, produce redacted diagnostics, and never expose prompts, images, paths or credentials through public service-info/errors.

## Open decisions

- User approval of the third-party Unsloth GGUF/projector publisher versus project-local conversion from official Qwen weights.
- User approval of a pinned project-local llama.cpp prebuilt CUDA bundle versus a project-local source build.
- Whether Sprint 2 includes the controlled model/runtime download and live RTX 5070 smoke, or stops at a complete adapter plus user-run smoke command.

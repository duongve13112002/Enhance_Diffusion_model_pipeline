# N015: Qwen3 Embedding Managed Backend Contract

Status: adapter and offline contract implemented; real model/GPU inference and Vietnamese retrieval qualification remain pending. Owner: Sprint 6 AI engineering. Created and accessed: 2026-09-19. Supersedes no earlier note.

## Question and purpose

What exact local artifact and Transformers behavior can implement the approved managed `Qwen/Qwen3-Embedding-0.6B` service without network access, remote code, hidden cache use or ambiguous pooling?

## Sources and inspected evidence

- The [official model card at the approved revision](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/blob/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/README.md) requires Transformers 4.51.0 or newer, describes left-padded tokenization, last-token pooling, L2 normalization, query-side detailed instructions and user-selected dimensions from 32 through 1,024. Its exact detailed-query form is `Instruct: {task_description}\nQuery:{query}`. The example uses an explicit token limit; that limit therefore belongs in deployment configuration rather than a hidden adapter default.
- The [official immutable repository tree](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3) was inspected through the Hugging Face tree and pinned resolve endpoints. The checked-in artifact manifest records the exact eleven runtime/documentation files, sizes and SHA-256 digests. No model file was downloaded during implementation; the model and tokenizer LFS digests came from the official immutable tree metadata, while the small Git-managed files were hashed from pinned resolve responses.
- The [official Transformers loading API](https://huggingface.co/docs/transformers/main_classes/model) documents local-directory loading, `local_files_only`, dtype, device maps and memory maps. Installed API inspection in the project `.venv` found Transformers 5.17.0, Accelerate 1.15.0, Safetensors 0.8.0 and PyTorch 2.14.0+cu130. Those versions were already present; this task installed nothing.

## Decisions

- Verification precedes optional-library import. The complete local snapshot must match the pinned repository, revision, allowlist, sizes, hashes and project-local provenance marker. Missing, extra, symlinked or modified content fails closed.
- The adapter always sets `local_files_only=True`, `trust_remote_code=False`, `use_safetensors=True`, project-local cache/offload paths and an explicit configured attention implementation, dtype and device.
- Query text uses the official detailed instruction envelope. Pooling selects the final non-padding token, truncates the first configured Matryoshka dimensions and then performs L2 normalization. Applying the query instruction to document indexing is not implied by this adapter; call-site role separation remains part of the knowledge-service integration and quality benchmark.
- Host RAM and selected-device VRAM are probed before optional runtime import. The configured budget must be currently available and at least large enough for the weight representation. This is admission evidence, not a claim that every configured batch/sequence shape has been live-profiled.
- The backend is created lazily by the existing worker scheduler and drops model/tokenizer ownership when the queue drains. CUDA synchronization and allocator-cache release are best-effort cleanup after owned references are removed; physical release still requires a bounded live test.

## Validation and limitations

CPU tests inject fake model/tokenizer loaders and use bounded tensor fixtures. They prove exact load arguments, instruction formatting, last-token pooling, Matryoshka truncation, normalization, resource failure paths and idempotent close without model, network, GPU or secret access. They do not establish semantic quality, peak RAM/VRAM, physical multi-GPU behavior, CUDA release or Windows/Linux live inference. Those remain explicit Sprint 6/Sprint 7 gates.

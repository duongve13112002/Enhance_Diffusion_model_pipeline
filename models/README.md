# Model Artifacts

This directory is the default model root for the future implementation. It contains no weights in this handoff.

Use project-local subdirectories for Qwen GGUF and projector, SAM 3 Transformers, embedding models and the local editor's components. Explicit per-model configuration can point elsewhere. Without an override, download supported missing models here only when setup policy and permissions allow it; otherwise report an actionable error.

Do not commit checkpoints, tokenizers bundled with restricted/private models, caches or credentials. Record sources and revisions in metadata, not by committing multi-gigabyte binaries. Follow [the full storage policy](../docs/model-storage.md).

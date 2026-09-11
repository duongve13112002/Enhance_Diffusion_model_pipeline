# Model Artifacts

This directory is the default model/runtime root. Only this policy file is tracked; local weights, native binaries and provenance markers remain ignored.

Sprint 2 uses `qwen35-2b/` for the selected GGUF/projector and `llama.cpp/<os>-<architecture>-<accelerator>-<release>/` for the native server. Later services use project-local subdirectories for SAM 3 Transformers, embeddings and local-editor components. An explicit path is valid only when it still resolves inside this repository. Download/build missing artifacts only through the gated Python bootstrap; normal inference never downloads.

Do not commit checkpoints, tokenizers bundled with restricted/private models, caches or credentials. Record sources and revisions in metadata, not by committing multi-gigabyte binaries. Follow [the full storage policy](../docs/model-storage.md).

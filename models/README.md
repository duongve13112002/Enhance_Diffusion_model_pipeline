# Model Artifacts

This directory is the default model/runtime root. Only this policy file is tracked; local weights, native binaries and provenance markers remain ignored.

Sprint 2 uses `qwen35-2b/` for the selected GGUF/projector and `llama.cpp/<os>-<architecture>-<accelerator>-<release>/` for the native server. Sprint 3 uses `sam3/` for the exact Transformers snapshot. Sprint 4 uses `editors/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e/` for the verified local inpainting snapshot. Future embeddings or editor backends receive their own project-local subdirectories. An explicit path is valid only when it still resolves inside this repository. Download/build missing artifacts only through the gated Python bootstrap; normal inference never downloads.

Do not commit checkpoints, tokenizers bundled with restricted/private models, caches or credentials. Record sources and revisions in metadata, not by committing multi-gigabyte binaries. Follow [the full storage policy](../docs/model-storage.md).

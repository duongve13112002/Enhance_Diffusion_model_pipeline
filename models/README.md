# Model Artifacts

This directory is the default model/runtime root. Only this policy file is tracked; local weights, native binaries and provenance markers remain ignored.

Sprint 2 uses `qwen35-2b/` for the selected GGUF/projector and `llama.cpp/<os>-<architecture>-<accelerator>-<release>/` for the native server. Sprint 3 uses `sam3/` for the exact Transformers snapshot. Sprint 4 uses `editors/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e/` for the verified local inpainting snapshot. Sprint 5 uses `editors/flux2-klein-native-mask/` for its exact component allowlist, Q4_K_M transformer and Qwen3-4B Q5_K_M text encoder. Future embeddings or editor backends receive their own project-local subdirectories.

Each self-hosted model destination is configurable only within this repository. Bootstrap checks the configured location first and validates the exact pinned source, revision, names, sizes and hashes. It may adopt an exact unmarked set or download a missing set only through explicit policy; it never overwrites invalid non-empty content or selects a different model. Normal inference remains offline. External services use endpoints and do not share this filesystem.

Do not commit checkpoints, tokenizers bundled with restricted/private models, caches or credentials. Record sources and revisions in metadata, not by committing multi-gigabyte binaries. Follow [the full storage policy](../docs/model-storage.md).

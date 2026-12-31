> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Precision entrypoint sweep

| Entrypoint | Status | Evidence |
|---|---|---|
| src/image_correction/editor_worker.py:118::_run_generation | owned through Edit startup or generation delegation | Edit startup precedes registry/backend; generation dispatch calls _run_text_generation |
| src/image_correction/editor_worker.py:370::_run_text_generation | fixed: owned editor_worker startup before backend | Existing validated config.backend.allow_tf32; false/true startup, before-constructor refusal tested |
| src/image_correction/qwen21_editor.py:507::generate_batch | fixed: owned operation scope | Entrypoint is editor_worker; loader gate refuses unowned libraries; scoped pipeline restores on success/failure |
| src/image_correction/managed_service_server.py:175::serve_editor_service | owned: editor_server startup before model-class preflight/adapter | GEN uses this selected listener; compute runs in independently owned editor_worker |
| src/image_correction/editor_concurrency_smoke.py:330::run_sdxl_editor_service_concurrency_smoke | owned: editor_qualification | Startup before model-class preflight; independent EditorProcessAdapter children |
| src/image_correction/flux2_service_concurrency_smoke.py:200::run_flux2_service_concurrency_qualification | owned: flux2_qualification | Startup before model-class preflight; independent EditorProcessAdapter children |
| src/image_correction/embedding_server.py:604::serve_managed_embedding_service | owned: embedding_server | SQLite/knowledge paths; topology gate and startup before ManagedEmbeddingService |
| src/image_correction/knowledge_server.py:282::serve_curator_service | owned: knowledge_server | SQLite/knowledge paths; topology gate and startup before curator embedding adapters |
| scripts/qwen21_generation_smoke.py:31::run | not applicable: HTTP client only | AsyncImageGenerationClient; package metadata, Pillow, SDK; no Torch import/adapter; server owns compute |
| scripts/claude_vlm_smoke.py:218::main | not applicable: Claude SDK/HTTP and SQLite only | Claude runtime/client/visual transport use Pillow and SDK; resources thread helpers never initialize/import Torch |
| scripts/r3_e2e/generate_label_page.py:1426::main | not applicable: static HTML/Pillow | stdlib and Pillow imports; no Torch imports/dynamic imports/backend |
| scripts/r3_e2e/unblind_e2e_results.py:843::main | not applicable: offline CSV/JSON/statistics | stdlib imports only; no Torch imports/dynamic imports/backend |
| scripts/wp9_gemini_diagnostic.py:896::main | not applicable: Gemini HTTP diagnostic | SDK/cloud route; SQLite admission thread uses no Torch; no local model adapter |
| src/image_correction/flux2_private_http.py:846::run_flux_http_qualification | not applicable in parent: HTTP transport | Selected listener owns startup; parent takes explicit HTTP evidence; no Torch import |
| src/image_correction/wp8_live_process.py:776::production_context | not applicable in parent: network composition | Correction routes use HTTP clients; local Qwen is a separately owned llama.cpp subprocess, no in-process Torch |
| src/image_correction/qwen21_qualification.py:1070::run_qwen21_live_qualification | owned before model-class/adapter construction | Direct initialize_owned_torch_precision call in this entrypoint |
| src/image_correction/qwen21_qualification.py:1099::run_qwen21_service_concurrency_qualification | owned before model-class/adapter construction | Direct initialize_owned_torch_precision call in this entrypoint |
| src/image_correction/qwen21_qualification.py:1124::run_qwen21_http_qualification | owned before model-class/adapter construction | Direct initialize_owned_torch_precision call in this entrypoint |

Supporting modules (not standalone compute roots): `image_generation.py`/client are bounded schemas/HTTP/IPC; Claude planner/audit/verifier are SDK requests; SQLite driver/stores and `qwen_client.py` use SQLite/owned threads/llama.cpp subprocesses, with no in-process Torch import. Label scripts use no model adapter. Library Qwen entry rejects missing process ownership instead of implicitly initializing an arbitrary caller.

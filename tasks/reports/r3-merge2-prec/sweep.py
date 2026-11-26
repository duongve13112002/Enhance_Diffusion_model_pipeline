"""Closed inventory of already-merged execution roots and the precision startup they reach."""
import ast
from pathlib import Path

from evidence import ROOT, REPORT, dump

entries = [
    ('src/image_correction/editor_worker.py', '_run_generation', 'owned through Edit startup or generation delegation', 'Edit startup precedes registry/backend; generation dispatch calls _run_text_generation'),
    ('src/image_correction/editor_worker.py', '_run_text_generation', 'fixed: owned editor_worker startup before backend', 'Existing validated config.backend.allow_tf32; false/true startup, before-constructor refusal tested'),
    ('src/image_correction/qwen21_editor.py', 'generate_batch', 'fixed: owned operation scope', 'Entrypoint is editor_worker; loader gate refuses unowned libraries; scoped pipeline restores on success/failure'),
    ('src/image_correction/managed_service_server.py', 'serve_editor_service', 'owned: editor_server startup before model-class preflight/adapter', 'GEN uses this selected listener; compute runs in independently owned editor_worker'),
    ('src/image_correction/editor_concurrency_smoke.py', 'run_sdxl_editor_service_concurrency_smoke', 'owned: editor_qualification', 'Startup before model-class preflight; independent EditorProcessAdapter children'),
    ('src/image_correction/flux2_service_concurrency_smoke.py', 'run_flux2_service_concurrency_qualification', 'owned: flux2_qualification', 'Startup before model-class preflight; independent EditorProcessAdapter children'),
    ('src/image_correction/embedding_server.py', 'serve_managed_embedding_service', 'owned: embedding_server', 'SQLite/knowledge paths; topology gate and startup before ManagedEmbeddingService'),
    ('src/image_correction/knowledge_server.py', 'serve_curator_service', 'owned: knowledge_server', 'SQLite/knowledge paths; topology gate and startup before curator embedding adapters'),
    ('scripts/qwen21_generation_smoke.py', 'run', 'not applicable: HTTP client only', 'AsyncImageGenerationClient; package metadata, Pillow, SDK; no Torch import/adapter; server owns compute'),
    ('scripts/claude_vlm_smoke.py', 'main', 'not applicable: Claude SDK/HTTP and SQLite only', 'Claude runtime/client/visual transport use Pillow and SDK; resources thread helpers never initialize/import Torch'),
    ('scripts/r3_e2e/generate_label_page.py', 'main', 'not applicable: static HTML/Pillow', 'stdlib and Pillow imports; no Torch imports/dynamic imports/backend'),
    ('scripts/r3_e2e/unblind_e2e_results.py', 'main', 'not applicable: offline CSV/JSON/statistics', 'stdlib imports only; no Torch imports/dynamic imports/backend'),
    ('scripts/wp9_gemini_diagnostic.py', 'main', 'not applicable: Gemini HTTP diagnostic', 'SDK/cloud route; SQLite admission thread uses no Torch; no local model adapter'),
    ('src/image_correction/flux2_private_http.py', 'run_flux_http_qualification', 'not applicable in parent: HTTP transport', 'Selected listener owns startup; parent takes explicit HTTP evidence; no Torch import'),
    ('src/image_correction/wp8_live_process.py', 'production_context', 'not applicable in parent: network composition', 'Correction routes use HTTP clients; local Qwen is a separately owned llama.cpp subprocess, no in-process Torch'),
]
rows = []
for relative, name, status, evidence in entries:
    source = (ROOT / relative).read_text(encoding="utf-8")
    tree = ast.parse(source)
    nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if not nodes:
        raise AssertionError((relative, name))
    imports = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) and ('torch' in ast.unparse(n))]
    if status.startswith('not applicable'):
        assert not imports, (relative, imports)
        assert not any(s in source for s in ('import_module("torch"', "import_module('torch'", '__import__("torch"'))
    rows.append(dict(file=relative, line=nodes[0].lineno, function=name, status=status, evidence=evidence))

# The exact qualification entrypoint names are recorded from the installed merged source.
for relative in ['src/image_correction/qwen21_qualification.py', 'src/image_correction/managed_service_server.py']:
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'initialize_owned_torch_precision' for n in ast.walk(node)):
            if not any(row['file'] == relative and row['function'] == node.name for row in rows):
                rows.append(dict(file=relative, line=node.lineno, function=node.name, status='owned before model-class/adapter construction', evidence='Direct initialize_owned_torch_precision call in this entrypoint'))
dump(REPORT / 'entrypoint-sweep.json', rows)
lines = ['# Precision entrypoint sweep', '', '| Entrypoint | Status | Evidence |', '|---|---|---|']
for row in rows:
    lines.append(f"| {row['file']}:{row['line']}::{row['function']} | {row['status']} | {row['evidence']} |")
lines += ['', 'Supporting modules (not standalone compute roots): `image_generation.py`/client are bounded schemas/HTTP/IPC; Claude planner/audit/verifier are SDK requests; SQLite driver/stores and `qwen_client.py` use SQLite/owned threads/llama.cpp subprocesses, with no in-process Torch import. Label scripts use no model adapter. Library Qwen entry rejects missing process ownership instead of implicitly initializing an arbitrary caller.', '']
(REPORT / 'entrypoint-sweep.md').write_text('\n'.join(lines), encoding='utf-8', newline='\n')

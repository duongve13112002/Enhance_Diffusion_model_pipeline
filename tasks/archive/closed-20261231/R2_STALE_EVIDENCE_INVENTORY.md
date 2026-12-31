> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 stale-evidence inventory before P4 (2026-10-02)

- **Role:** PM. Direct PM work: read-only checks, no delegation.
- **State:** `DONE`. This feeds P4 GPU qualification.
- **Base:** main `0417ab4`. It includes D1/D4, D3, D5, the B3 TLS qualifier, the planner binding and the CA block.

## Method

Both checks ran on the canonical `.venv`, CPU only, with:
- project-local `TMP` under `.tmp/pm-stale`;
- offline Hugging Face settings;
- no GPU, provider or network call.

The two checks:
1. **Digest check.** `.tmp/wp12b2/verify_bindings.py` over all 101 YAML files under `configs/`. It recomputes every `*_evidence_path` / `*_evidence_sha256` pair.
2. **Composition check.** `.tmp/wp12b2c/check_composition.py`, run per profile over every non-evidence YAML under `configs/`. It loads each managed editor listener and each Images Edit route through the production loaders, which check source hash scopes, configuration digests and runtime identity.

## Result

**Digest check: every bound file is byte-identical to its recorded digest.**
- The only failures are 2 `MISSING` entries. `configs/external-knowledge.example.yaml` and `configs/services/knowledge.example.yaml` point to `configs/evidence/external-knowledge-embedding.example.json`, which does not exist. Both are example profiles: they make no capability claim, and nothing loads them in the default suite.
- Residual P3: either add the example evidence file or set the example path to `null`.

**Composition check: no editor listener or Images Edit route composes.**
- There are 71 failures across 28 profiles, and nothing passed.
- The reports themselves are intact. They no longer match the current source hash scopes and configuration digests, because the wide hash scopes (decision 89) cover the modules changed by the R2 merges listed above, for example `outbound_tls.py`, which `flux2_private_http.py`, `qwen21_qualification.py` and `images_edit_served_evidence.py` import.

Failure classes:

| Count | Error | Meaning |
|---|---|---|
| 24 | `FluxRouteError: FLUX qualification evidence is invalid` | FLUX base, service or route binding no longer matches |
| 19 | `EditorServiceConcurrencyError: service concurrency evidence is stale` | SDXL service concurrency report |
| 12 | `ExternalServiceConfigurationError: served qualification report is stale or invalid` | Images Edit served reports: the implementation file list or repository identity differs from the current scope |
| 10 | `ExternalServiceConfigurationError: capability evidence is invalid / could not be loaded` | Images Edit route capability evidence |
| 5 | `Qwen21QualificationError` / `Qwen21CapacityOneError` | Qwen base report (stale or invalid), and capacity-one base evidence |
| 1 | `ManagedServiceServerError: editor capability evidence is invalid` | SDXL base capability (`configs/services/editor-sdxl.example.yaml`) |

There were also 4 load errors. These files are not runtime profiles, so the error is expected:
- `configs/evaluation/sprint4-cases.yaml`
- `configs/evaluation/wp9-canary-cases.local.yaml`
- `configs/evaluation/wp9-diagnostic-cases.yaml`
- `configs/hosts/gpu-host.example.yaml`

## Evidence P4 must regenerate (the `configs/dev.yaml` bindings)

| Editor | Report bound today | Kind |
|---|---|---|
| SDXL | `runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json` | base capability |
| SDXL | `runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` | service concurrency |
| SDXL | `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json` | Images Edit route |
| FLUX.2 Klein | `runs/r2-wp12b2/flux-base-dev/flux2-qualification.json` | base capability |
| FLUX.2 Klein | `runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json` | service concurrency |
| FLUX.2 Klein | `runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json` | private HTTP |
| FLUX.2 Klein | `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json` | Images Edit route |
| Qwen-Image-2.1 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` | base capability |
| Qwen-Image-2.1 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` | service concurrency |
| Qwen-Image-2.1 | `runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json` | private HTTP |
| Qwen-Image-2.1 | `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json` | Images Edit route |
| Qwen-Image-2.1 2048 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` | capacity-one base |
| Qwen-Image-2.1 2048 | `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` | Images Edit route |

How to handle these files:
- They remain historical evidence, and nothing under `runs/` is modified or deleted.
- P4 writes new reports to new run directories, then rebinds the profiles.
- The `configs/evaluation/*.local.yaml` replay profiles bind the same historical runs. They stay historical replay records unless P4 decides to refresh them; that decision belongs to the P4 plan.

Bindings outside this inventory:
- **Gemini:** `configs/dev.yaml` binds no Gemini evidence (`capability_evidence_path: null`), so nothing is stale.
- **VLM (Qwen3.5-2B) and SAM 3:** the WP10 requalification (P5) regenerates them. The composition script does not cover them, so their status is `not_run` here.
- **Embedding:** `configs/dev.yaml` binds no embedding evidence (`null`).

## not_run

- Live loading, GPU and provider calls.
- Linux composition.
- VLM, SAM and WP10 evidence validation (P5).
- Per-report diff of which hash-scope file changed. The loaders report only the class, and P4 regenerates every report anyway.

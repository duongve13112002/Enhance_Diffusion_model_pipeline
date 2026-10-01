# R2 D3: Diffusers snapshot and single-file safetensors editor loading

## Task brief

- **Task name:** R2-D3 editor loader layouts.
- **Responsible role:** AI Engineer.
- **Task difficulty and assigned model:** moderately hard. Tier 2, Codex GPT-6.1 Sol (`gpt-6.1-sol`), launched through the Codex desktop app CLI 0.159.2. Sonnet 5.5 (`sonnet-implementer-high`) is the second tier-2 model if Sol uses its two attempts.
- **Reasoning effort and reason:** high. The change touches evidence-bound model identity and checkpoint closure, where a silent misload breaks qualified routes.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** close audit item D3 (`tasks/R2_CAPABILITY_AUDIT_REPORT.md`). AGENTS.md section 10 and the user-confirmed requirement in N011 say self-hosted editor loading must accept a complete Diffusers repository/snapshot layout and an architecture-specific single-file component layout (supported safetensors and GGUF). Today `src/image_correction/editor_model_packages.py` registers runtime adapters only for the FLUX.2 Klein 4B GGUF component bundle (`flux2_klein_gguf_descriptor`, line 534) and the Qwen-Image-2.1 component package. `schema_only_editor_model_packages()` (line 649) refuses every other layout.
- **Current status:** the audit, user decisions 105 and 106 (`tasks/STATUS.md`).
- **What was already done:** the GGUF component path for FLUX.2 Klein 4B and the Qwen-Image-2.1 component mapping (`qwen21_component_mapping.py`) exist and are qualified. N011, N039 and N030 record the loader research.
- **Scope and affected files:** `editor_model_packages.py`, `flux2_artifacts.py`, `flux2_editor.py`, `qwen21_component_mapping.py`, `qwen21_editor.py`, the related config models in `config.py`, example profiles in `configs/`, tests, `docs/editors.md`, `docs/model-storage.md`, N011 and the note index. Inspect callers first; keep the change within the implemented identities:
  - FLUX.2 Klein 4B (the implemented variant), image edit task: the Diffusers snapshot layout (`model_index.json` plus component subfolders with safetensors) and the single-file safetensors transformer with its companion configuration, tokenizer, text encoder, VAE and scheduler closure.
  - Qwen-Image-2.1, the implemented edit task: the same two layouts.
  - Other FLUX.2 variants and other Qwen tasks stay truthful `unsupported` descriptors.
- **Approach (user decision 106):** download nothing. Build on the loaders the pinned libraries already support (for example Diffusers `from_pretrained` for snapshots and `from_single_file` at component level). Verify every function and argument in the pinned `.venv` source and record the evidence. Do not use a pipeline-level GGUF load. The served path must actually load the new layout: confirm how the WeeLLM listener (pinned runtime `weellm:de0fa799329d24448fbdad65fcea57eaa6d653ba`) and the Diffusers path consume the model. If a layout cannot be loaded by the pinned runtime, implement it through the pinned Diffusers loaders inside the editor service, behind the same descriptor and preflight; never relabel or convert a checkpoint.
- **Expected output:** registered descriptors and adapters for the layouts above; preflight that checks the companion closure, the original key convention, the exact remapped tensor names and shapes, and complete required-key coverage before any compute; precise refusal codes for incomplete or mismatched packages; documentation and an implementation-notes entry.
- **Acceptance criteria:**
  - Tiny synthetic safetensors fixtures (headers plus small tensors written by the tests under the worktree `.tmp`) cover, for each family and layout: a complete package passes preflight; a missing companion, a wrong key convention, a shape mismatch, a missing required key, an extra unknown key, and a mislabelled extension each refuse with their exact code.
  - File extension or filename alone never decides the format.
  - Existing GGUF-component behavior, its hashes and its evidence binding are unchanged (run the existing FLUX and Qwen package tests).
  - Live loading of a layout absent from `models/` is reported `not_run`, never claimed.
  - Ruff, mypy and the focused suites pass. Run the canonical full suite once at the end.
- **Constraints and security cautions:** no installs, downloads, network, GPU, model or provider calls. Never touch `.secrets`. All temporary files stay under the worktree `.tmp`. Windows and Linux path handling must stay platform-neutral. Do not commit, push, stash or merge.
- **What must not be repeated:** do not re-run the capability audit; do not reopen the GGUF component design; do not infer a model from a filename.

### Configuration impact

- `editor.local` package settings in `config.py`: new layout and format selections for the FLUX.2 Klein and Qwen-Image-2.1 bindings (layout, per-component paths, expected identities). Each must be validated, appear in a commented example profile, and have a non-default override and a failure test.
- Profiles: `configs/dev.yaml` keeps its current GGUF/component selections unchanged; add commented examples (or a new example profile) for the snapshot and single-file layouts.
- No device, concurrency, timeout or lifecycle defaults change.

## Completion report

(Filled by the implementer.)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

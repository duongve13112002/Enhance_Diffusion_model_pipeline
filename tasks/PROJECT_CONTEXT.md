# Project Context Snapshot

Authoritative compact snapshot, rewritten 2026-10-09 (documentation release 0.23). Active requirements: [REQUIREMENTS.md](REQUIREMENTS.md); plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Closed history: [archive/PROJECT_CONTEXT_THROUGH_R2.md](archive/PROJECT_CONTEXT_THROUGH_R2.md). Day-to-day detail: [STATUS.md](STATUS.md); decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); dispatch rules: [PM_POLICY.md](PM_POLICY.md); rules: [../CLAUDE.md](../CLAUDE.md).

## Objective and scope

- **Product:** generation (Qwen-Image-2.1 and FLUX.2 with equal capabilities, decisions 185, 188a, 202g; FLUX.2 Klein is the single model type for large 8 GB runs, 202e) plus correction of the generated image against the original prompt (objects, attributes, counts, identity, relations, events, global context, negation). Architecture: [../docs/architecture.md](../docs/architecture.md).
- **Quality target (185, 186):** product level (Seedream, GPT Image, Gemini are the quality bar, not a baseline), judged by the approved quality acceptance protocol on R3-E2E; dev 8 GB first, H200 qualified separately; a shortfall needs a written proof, never a pass to finish.
- **Services (each on its own host, versioned network protocols):** correction orchestration; VLM (selectable by config, Qwen3.5-2B GGUF default on 8 GB; Claude Haiku 5.5 as an optional cloud provider, decision 189); SAM 3 (Transformers); one image service per model serving both Images Generations and Images Edit (188a; FLUX.2 for editing, Qwen-Image-2.1, SDXL, Gemini); knowledge and embedding (Qwen3-Embedding-0.6B default, EmbeddingGemma 2 selectable); DINO service (190d). H200 VLM is selectable among several models (204).
- **Hardware:** Windows dev with one 8 GB GPU (RTX 5070 Laptop); later Linux H200. Agents default to CPU.

## State: R3 `IMPLEMENTING` and `REVIEWING` (user away since 2026-10-09 07:30)

- R1 and R2 closed. Merged into `r3-integration-20261008`: R3-P, A1, A2, A3, E1-E3, STORE-1, WeeLLM bump, PREC (`c5c0fd6`), DINO (`6a246ac`).
- Open items, owners and order: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) "Open items"; day-to-day state and pending PM decisions: [STATUS.md](STATUS.md).
- While the user is away (decisions 203, 205): no CI-triggering push or dispatch; reviewed 300-image reference download and Haiku check of about 50 allowed; 8 GB FLUX.2 GPU qualification in small batches allowed after review.

## Verified facts that drive the queue (N068)

- `result_gate.py:206-219` + `verification_contracts.py:256-267`: same planner and verifier provider/model gives NEEDS_REVIEW `visual_evidence_not_independent`; Qwen-only can never pass automatically.
- `correction_runtime.py:1124-1129`: every edit job waits at AWAITING_PLAN_REVIEW `reviewed_replay_required`, no config switch.
- `support_assembly.py:499-509`: `pixel_exact` refuses global edits on every route.
- `config.py:5080-5083`: `review.mode automatic` is refused only with non-production routes (`configs/README.md:157` is stale).
- Research: N066 (no reliable automatic "nothing changed" check), N067 (feature matrix), N068 (blocking gates), N064 (no engine serves DINO; own family in the managed-embedding service).

## Assets

- DINOv2 `models/n4/dinov2-{small,base,large,giant}`; DINOv3 `models/n4/dinov3-{vits16,vits16plus,vitb16,vitl16}` (LVD-1689M, sha256-verified manifests, tool `.tmp/pm-scripts/dinov3_download.py`).
- Hugging Face token: `model_setup.hf_token_file` in `configs/dev.yaml` (under `.secrets/`, never opened by agents).

## Environment and process facts

- Interpreter: project `.venv`; worktrees reuse it read-only with `pytest -o pythonpath=<tree>/src` and the import-origin check; Gemma uses `.venv-embedding-gemma2`.
- CI: Ubuntu per code push (90 min), Windows plus Ubuntu by manual dispatch; local gate `flake8`, `ruff check`, `ruff format --check`, `mypy`.
- Agents: Codex Sol via the codex companion (the PM commits, Codex cannot write `.git`); Gemini via `agy-runner`; Claude agents via `.claude/agents/`. Every brief ends with [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md). Pytest at most 2 workers; one heavy GPU job at a time with about 5 min cool-down.
- Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers or Codex app data; never open `.secrets/`.

## Next-agent essentials

- **Do not repeat:** the N=3 Qwen 1536 reference chain on 8 GB; rebinding kept failure directories; re-evaluating R3-P thresholds on the used held-out set; the full suite in a worktree; asking the user for answers already given (check DECISIONS_INDEX first).
- **Settled 202c (supersedes 191a):** production verifier stays Qwen; Haiku 5.5 is for evaluation only (at most 60 successful calls); Claude key file `.secrets/claude.api-key` (never opened by agents); end state fully automatic with false passes minimised.
- Evidence produced before a code or dependency change is stale for the changed path.

# Project Context Snapshot

Authoritative compact snapshot, rewritten 2026-10-08 (documentation release 0.23). Closed history: [archive/PROJECT_CONTEXT_THROUGH_R2.md](archive/PROJECT_CONTEXT_THROUGH_R2.md). Day-to-day detail: [STATUS.md](STATUS.md); decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); dispatch rules: [PM_POLICY.md](PM_POLICY.md); rules: [../CLAUDE.md](../CLAUDE.md).

## Objective and scope

- **Product:** generation (Qwen-Image-2.1 text-to-image, decision 185) plus correction of the generated image against the original prompt (objects, attributes, counts, identity, relations, events, global context, negation). Architecture: [../docs/architecture.md](../docs/architecture.md).
- **Quality target (185, 186):** product level (Seedream, GPT Image, Gemini are the quality bar, not a baseline), judged by the approved quality acceptance protocol on R3-E2E; dev 8 GB first, H200 qualified separately; a shortfall needs a written proof, never a pass to finish.
- **Services (each on its own host, versioned network protocols):** correction orchestration; VLM (selectable by config, Qwen3.5-2B GGUF default on 8 GB; Claude Haiku 5.5 as an optional cloud provider, decision 189); SAM 3 (Transformers); one image service per model serving both Images Generations and Images Edit (188a; FLUX.2 for editing, Qwen-Image-2.1, SDXL, Gemini); knowledge and embedding (Qwen3-Embedding-0.6B default, EmbeddingGemma 2 selectable); DINO service (190d, queued).
- **Hardware:** Windows dev with one 8 GB GPU (RTX 5070 Laptop); later Linux H200. Agents default to CPU.

## State: R3 `IMPLEMENTING` and `REVIEWING`

- R1 and R2 closed (CI green 2026-10-07). R3 branches merge into `r3-integration-20261008`; accepted there: A1, DV2, fixture cleanup (`4d3bee1`), A3 merge (`eee5738`, merge reviews: Claude FAIL F1 P2, Sol PASS with N1/N2 P3; fix a1 running).
- Accepted on branches, waiting for the batch: R2-P8FIX `4bc3f0e`, STORE-1 `0dea745`, QPREF `13b15a1`, QCS phase 2 `17bb08c`, E3 (fix 10 `18adb66`), N4 precision `bdd5637`, SQLite driver part 1 (`b4351d3`, `46dba32`), WeeLLM bump phase 1.
- Running (Sol): SQLite merge plus native crash diagnosis (`r3-sqlite-p2`); R3-PREC fix round 1 (`r3-prec`, decision 179 precision settings); A3 fix a1 with the parent-bound reference authority (190c).
- After the batch: local full suite at code freeze, WeeLLM phase 2, GPU requalification (QCS A/B folded in), one push, CI on Windows and Ubuntu.

## Queued work (order is the PM's proposal)

| Task | Source | Notes |
|---|---|---|
| R3-DINO-SERVICE | 181, 188b, 190d | DINO as a production service: family v2/v3 and variant by config, every DINOv2 field applies to v3, concurrency and micro-batching, all 8 variants vs user labels, v2 vs v3 report; 36 labels (3 bad) cannot rank, needs the 184b label round |
| R3-SEMANTIC-DEFAULT | 187, N068 | `semantic` default; remove global-edit blockers (`allow_global_edit`, `whole_image`, global region approval) by config |
| R3-AUTO-MODE | 190a, 192 | no plan or candidate review, on/off by config, default off until R3-E2E false passes at most 5%; unverifiable result returned as best candidate labelled unverified; high-risk, pre-mortem then two reviewers |
| R3-VERIFIER-SELECT | 190b, 191a | verifier selectable by config; measure Qwen self-verification vs labels, switch to Haiku 5.5 if short |
| R3-VLM-SELECT + prompt enhancement | 185, 186 | pre-mortem `.tmp/pm-state/vlm-select-enhance-premortem-gemini-20261008.md` |
| GEN-QI21 | 185, 188a | add Images Generations to the Qwen-Image service; pre-mortem `gen-qi21-premortem-gemini-20261008.md` |
| R3-CLAUDE-PROVIDER | 189, 193 | like Gemini; model id by config; key `.secrets/claude.api-key`; N069 research first; at most 60 successful PM calls |
| R3-E2E | 182, 185 | 50 prompts in `.tmp/pm-input/r3-e2e/`; collector pre-mortem, label page spec `e2e-label-page-spec-gemini-20261008.md` |
| R3-PRES-REPORT + label round | 184 | per-route off/report/gate; about 30 bad labels per route |
| VLM comparison | 184c, 189 | Qwen vs Gemini (at most 40 successful calls) vs Haiku on R3-E2E |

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
- **Settled 191:** verifier = measure Qwen self-check then switch to Haiku by config; Claude key file `.secrets/claude.api-key` (never opened by agents); end state fully automatic with false passes minimised.
- Evidence produced before a code or dependency change is stale for the changed path.

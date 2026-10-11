# Project Context Snapshot

Authoritative compact snapshot, rewritten 2026-10-11 (documentation release 0.25, decision 263). Active requirements: [REQUIREMENTS.md](REQUIREMENTS.md); plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Closed history: [archive/PROJECT_CONTEXT-to-20261011.md](archive/PROJECT_CONTEXT-to-20261011.md), [archive/PROJECT_CONTEXT_THROUGH_R2.md](archive/PROJECT_CONTEXT_THROUGH_R2.md). Day-to-day detail: [STATUS.md](STATUS.md); decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); dispatch rules: [PM_POLICY.md](PM_POLICY.md); rules: [../CLAUDE.md](../CLAUDE.md).

## Objective and scope

- **Product:** generation (Qwen-Image-2.1 and FLUX.2 with equal capabilities, decisions 185, 188a, 202g; FLUX.2 Klein is the single model type for large 8 GB runs, 202e) plus correction of the generated image against the original prompt (objects, attributes, counts, identity, relations, events, global context, negation). Architecture: [../docs/architecture.md](../docs/architecture.md).
- **Quality target (185, 186):** product level (Seedream, GPT Image, Gemini are the quality bar, not a baseline), judged by the approved quality acceptance protocol on R3-E2E; dev 8 GB first, H200 qualified separately; a shortfall needs a written proof, never a pass to finish.
- **Services (each on its own host, versioned network protocols):** correction orchestration; VLM (selectable by config, Qwen3.5-2B GGUF default on 8 GB; Claude Haiku 5.5 as an optional cloud provider, decision 189); SAM 3 (Transformers); one image service per model serving both Images Generations and Images Edit (188a; FLUX.2 for editing, Qwen-Image-2.1, SDXL, Gemini); knowledge and embedding (Qwen3-Embedding-0.6B default, EmbeddingGemma 2 selectable); DINO service (190d). H200 VLM is selectable among several models (204).
- **Hardware:** Windows dev with one 8 GB GPU (RTX 5070 Laptop); later Linux H200. Agents default to CPU.

## State: R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11)

- R1 and R2 closed. R3 code is frozen on batch branch `r3-batch-20261011`; main is release 0.23 docs (untouched since 2026-10-07). Merge rule (decision 260): batch -> main + push is pre-approved once branch CI is green and the GPU batch is done; anything that starts GitHub Actions needs the user's go-ahead (258); approved CI loops fix -> push -> redispatch until green (259). R3 code reaches main once (166).
- User is present. Mode: Sonnet-first with Claude Code CLI workers (213, 232, 233).
- **Live now:** CI run 2 (38124699782, in progress; run 1 cancelled on timeouts); `sonnet-gpubatch2` (e2e arm A rerun, Gemini smoke, SDXL rows 1-3); `sonnet-kimport` (knowledge import as drafts only; Opus review before merge); planner-contract design by `sonnet-plancontract` (result unread, design-only until the user approves).
- **Done since freeze:** LINTFIX, GPU batch run 1 (FLUX, Qwen-2048, embedding requalified; SDXL, Qwen 1536 HTTP and Qwen refs/base not), REQUAL-DIAG, PLANNER-DIAG (2B planner does not decompose long prompts; jobs end unverified, never pass), CIFIX (34 local failures; CI-only block `not_run: needs CI log`), HAIKU-PLANNER-DIAG (10 calls; no trusted ledger on first reply), e2e run 2 user judgement (user: all 11 images pass; the system marked them unverified, so planner and verification are the gap). Details: [STATUS.md](STATUS.md).
- **Decisions 258-263:** CI go-ahead and merge pre-approval (258-260), planner/Haiku/Vast answers (261, 262: Vast option (b) via SSH tunnel), CI limits 120/90 min (261), character budgets for live documents and PM hooks (263, extends 165).
- **Not run:** 16 native-root and 8 native precision nodes (before the R3 merge); reference e2e arm B (needs curator approvals of at least one image each of Basenji, hoopoe, Nyckelharpa (decision 257)); correction-on e2e (needs the HTTP adapter, R-165).
- **Plan step-3 items neither done nor deferred (plan audit 2026-10-11):** R3-ADD-REVIEW-PAGE (R-163), R3-PRES-REPORT (R-059, R-060), R3-H200-PROFILE CPU part (R-030, R-111, R-132, R-134, R-167, R-169), R3-AUTO-ADD (R-193..R-195; 215, 216). All four: not started, PM decision pending user review: do or defer.
- **Proposals, not decisions:** planner contract option (a) (prompt/template change); Vast tunnel exception to CLAUDE.md section 8 (HTTPS and service keys on non-loopback hops). Consolidated pending list: [STATUS.md](STATUS.md).
- IMPLEMENTATION_PLAN and the REQUIREMENTS status column are stale (R-164, R-165 delivered); PM-owned, to be refreshed.

## Assets

- DINOv2 `models/n4/dinov2-{small,base,large,giant}`; DINOv3 `models/n4/dinov3-{vits16,vits16plus,vitb16,vitl16}` (LVD-1689M, sha256-verified manifests, tool `.tmp/pm-scripts/dinov3_download.py`).
- Hugging Face token: `model_setup.hf_token_file` in `configs/dev.yaml` (under `.secrets/`, never opened by agents).

## Environment and process facts

- Interpreter: project `.venv`; worktrees reuse it read-only with `pytest -o pythonpath=<tree>/src` and the import-origin check; Gemma uses `.venv-embedding-gemma2`.
- CI: Ubuntu per code push (120 min), Windows plus Ubuntu by manual dispatch (90 min); local gate `flake8`, `ruff check`, `ruff format --check`, `mypy`.
- Agents: Claude Code CLI workers (Sonnet-first; the PM commits, workers never write `.git`); dispatch rules in [PM_POLICY.md](PM_POLICY.md). Every brief ends with [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md). Pytest at most 2 workers; one heavy GPU job at a time with about 5 min cool-down.
- Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers; never open `.secrets/`.

## Next-agent essentials

- **Do not repeat:** the N=3 Qwen 1536 reference chain on 8 GB; rebinding kept failure directories; re-evaluating R3-P thresholds on the used held-out set; the full suite in a worktree; asking the user for answers already given (check DECISIONS_INDEX first).
- **Settled 202c (supersedes 191a):** production verifier stays Qwen; Haiku 5.5 is for evaluation only (at most 60 successful calls); Claude key file `.secrets/claude.api-key` (never opened by agents); end state fully automatic with false passes minimised.
- Evidence produced before a code or dependency change is stale for the changed path.

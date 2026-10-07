# Project Context Snapshot

Authoritative compact snapshot, rewritten 2026-10-07 (documentation release 0.22). Closed history (the R1 and R2 era snapshots, up to 2026-10-04) is archived verbatim in [archive/PROJECT_CONTEXT_THROUGH_R2.md](archive/PROJECT_CONTEXT_THROUGH_R2.md). Day-to-day detail: [STATUS.md](STATUS.md); decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); PM dispatch rules: [PM_POLICY.md](PM_POLICY.md); rules: [../CLAUDE.md](../CLAUDE.md).

## Objective and scope

- **Product:** an image-correction phase that takes an already generated image plus its original prompt and corrects prompt violations (objects, attributes, counts, identity, relations, events, global context, negation) without changing the existing prompt-enhancement and generation pipeline. Architecture: [../docs/architecture.md](../docs/architecture.md).
- **Services (each deployable on its own host, versioned network protocols only):** correction orchestration; VLM (Qwen3.5-2B GGUF through the `openai` client; managed-local loopback or external HTTPS); SAM 3 (Transformers `Sam3Model`); editors (Gemini cloud, SDXL inpainting, FLUX.2 Klein, Qwen-Image-2.1 through an OpenAI-compatible Images Edit endpoint); knowledge and embedding (Qwen3-Embedding-0.6B default).
- **Hardware and platforms:** development on Windows with one 8 GB GPU; later Linux H200 server. Windows and Linux both supported; agents default to CPU.
- **Governing process:** CLAUDE.md = AGENTS.md (release 0.22), tier ladder in PM_POLICY.md, single-pass review, bug-class discipline, research gate, config-audit gate.

## State: R3 in progress (state `IMPLEMENTING` and `REVIEWING`)

- **R1 and R2 are closed.** R2 delivered: editor runtime pins and requalification (SDXL, SAM 3, FLUX.2 Klein as the default managed route first in dev, Qwen-Image-2.1 through WeeLLM `de0fa799`), external Images Edit routes in the durable correction pipeline, `deterministic_composite`, independently deployable services and Docker examples, language-neutral planner and reviewed-ledger admission, missing-object placement (C2/C2R/N1), reviewed placement execution (F4), WP8 end-to-end evaluation, B3 cluster smoke (recorded as not qualified on a single 8 GB GPU), CI hardening. CI green on 2026-10-07 (Windows run 37551919831; Ubuntu run 37556172005 attempt 2). Evidence is bound by hash scopes; any change to a hash-scoped source file stales evidence and forces requalification.
- **R2 leftovers (2026-10-08):** P8 audit done (Astra); its F1/F2 code fixes (R2-P8FIX, `4bc3f0e`) are accepted and merge with the R3 batch because they stale 8 served-route bindings (PM decision pending user review); F3-F4 fixed in docs, F5 (`.gitignore`) ships with the R3 batch push. R2 is closed; private close-out artifact https://claude.ai/artifact/JrLAnrj4aUEvVCP8FqjsAR.
- **R3 work packages** (each on its own worktree branch, merged as one R3 batch after R2 closes and all branches are reviewed; GPU requalification once after the merge):

| WP | Purpose | State |
|---|---|---|
| R3-P (`r3-bounded-drift-20261006`) | Optional pixel-exact preservation: `bounded_drift` check, per-route real-data calibration (decision 159b) | Attempt 3 done; waits for the user's relabelling (labels must judge preservation outside the mask) |
| A1 (`r3-auto-retrieval`) | Reference-aware prompt compiler (Qwen indexed, FLUX compact v2, Gemini, SDXL) | Accepted with residuals |
| A2 (`r3-retrieval-a2`) | Automatic bundle route `POST /knowledge-v1/auto-bundles` | Accepted with residuals; digest v2 reopened (decision 162c) |
| A3 (`r3-a3-20261007`) | Orchestration of automatic retrieval, `references.mode: off` in every tracked profile until A4/A5 | Attempt 5 FAIL (round 2); redesign chain: 6a by Astra running (bytes by reference, one lease-bound store door), 6b next; decisions 161e, 162b apply |
| A4/A5 | Threshold calibration and live qualification of references | Not started |
| E1-E3 (`r3-embedding-gemma2-20261007`) | EmbeddingGemma 2 as a selectable backend in `.venv-embedding-gemma2`, compare with Qwen embedding | E1, E2 accepted; E2 merged into `r3-a2-digest-v2` (DV2+E2 accepted `4ce6bf8`); E3 GPU comparison running there |
| QCS (`r3-qwen-condition-size-20261007`) | Qwen condition-size policy A (`match_output`), sizing plan, A/B diagnostic | Phase 2 accepted after attempt 3 (`17bb08c`); one-image A/B GPU run waits for the user |
| QPREF (`r3-qpref-20261008`) | Dev prefers Qwen, then FLUX, SDXL; 3 rounds; 1400 s / 4500 s budgets (decision 169a) | Accepted `13b15a1` |
| Fixture cleanup (`test-fixture-cleanup-20261007`) | Test fixtures delete their `.tmp/tests` trees | Round 2 Sol FAIL (concurrent-rename races); PM proposes accept with a threat model (pending user) |
| R3-STORE-1 (`r3-store-publish-race-20261007`) | `publish_no_clobber` fix for the `add_artifact` race | Accepted `0dea745` with residuals |
| R2-P8FIX (`r2-p8fix-20261007`) | P8 audit F1/F2: timeout bound, operator-child cleanup, scheduler restart refusal | Accepted `4bc3f0e`; merges and requalifies with the R3 batch |
| WeeLLM bump (`r3-weellm-bump-20261006`) | Pin `f9330d1`, `triton`/`triton-windows` | Phase 1 accepted; phase 2 (install + GPU requalification) merges together with phase 1 |
| R3 semantic / C07 / depth / residual tasks | See `tasks/R3_*` task files | Per STATUS |

## Decisions that govern R3 (full text: DECISIONS_INDEX.md and STATUS)

- 153: pixel-exact preservation optional; B (bounded_drift) first, then A; global edits may auto-pass if the VLM confirms the target and structure is unchanged. 154: FLUX.2 Klein route also `native_only`; SDXL keeps composite unless calibration says otherwise. 156: mixed strategies allowed per route.
- 155-157: automatic retrieval from the prompt; per-keyword top-k only above the threshold; the editing prompt names references by image index; no match means no reference edit, not mentioned; unstated facets unconstrained; reference limit is per deployment (about 10 on a server, 2 on the 8 GB dev GPU).
- 158: WeeLLM bump in R3; triton-windows install approved. 159: Ubuntu job limit 90 min; NumPy in the runtime manifest; all earlier pending PM decisions approved. 160: EmbeddingGemma 2 selectable, Qwen stays default, the user decides any switch after the comparison. 161: R3-P waits for the user's labels; two GPU batches allowed while away; R3 merge, push and CI allowed after R2 closes; purge reference-image bytes at job end or rights revoke. 162: Gemma policy acknowledged; ADD synthesis behind a flag, tested before deciding; A2 digest v2 now.
- 163 (2026-10-07): Codex quota reset, With-Codex mode back; Claude-scarce rules until 21:00; Astra does the P8 audit and A3 attempt 2; the user's R3-P labels were overall quality, so the label page is fixed and the user relabels; `requirements.lock` unchanged; docs condensed by Sonnet with a cross-family equivalence review.

## Environment and process facts

- Interpreter: project `.venv` (Windows `.venv\Scripts\python.exe`); worktrees reuse it read-only and run `pytest -o pythonpath=<tree>/src` with the import-origin check first. Gemma embedding work uses the separate `.venv-embedding-gemma2` (not staged on main).
- CI: Ubuntu per code push (90 min), Windows plus Ubuntu by manual dispatch; local gate before any push: `flake8 src tests`, `ruff check src tests scripts`, `ruff format --check src tests scripts`, `mypy` on both platforms. Pushes of code are held until the R3 batch.
- Agents: Codex (Luna, Sol 6.1, Astra) via `codex exec`; Gemini via the restricted `agy-runner` account; Claude agents via `.claude/agents/*.md`. At most 4 agents at once, pytest at most 2 workers, one heavy GPU job at a time with about 5 min cool-down.
- Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers, Codex app data (`~/.codex`, codex-runtimes); never open `.secrets/`.

## Risks, residuals and next-agent essentials

- Open residuals and operator actions at the R3 merge are listed in the "Current state" block of [STATUS.md](STATUS.md).
- **Do not repeat:** the N=3 Qwen 1536 reference chain on the 8 GB GPU; rebinding kept failure directories; re-evaluating R3-P thresholds `2dcad4b8...` on the used held-out set; running the full suite in a worktree; reading `.secrets/`; asking the user blocking questions while they are away.
- **Next agent:** read STATUS "Current state", the relevant task file under `tasks/`, then PM_POLICY.md when dispatching. Evidence produced before a code or dependency change is stale for the changed path.

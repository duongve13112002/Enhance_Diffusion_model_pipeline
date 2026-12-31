> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Capability-restriction audit, consolidated (2026-10-01)

Requested by the user: find every step marked `unsupported`, disabled or restricted without real justification. Two read-only auditors ran with split scopes, under the brief `.tmp/audit/CAPABILITY_AUDIT_BRIEF.md`:

- **Codex GPT-6 Sol** (`gpt-6-sol`, effort high): code and configuration. Raw report: `.tmp/audit/sol-code-audit.md`.
- **Claude Sonnet 5.5** (general-purpose agent): decisions, documents and handoffs. Raw report: `.tmp/audit/claude-docs-audit.md`.

Both reports are agent findings. The PM re-checked every D item against the code (section "PM verification"). No code or configuration has changed; the remedies below are proposals awaiting the user's decision.

Classes: **A** true external limit, **B** user-approved, **C** fail-closed with a tracked lift, **D** no upstream basis, no user decision and no tracked task, or contradicting section 10 or a decision.

## D items (unjustified or violating)

| # | Restriction | Where | Why it is D | Proposed remedy |
|---|---|---|---|---|
| D1 | Gemini extra references hard-capped at 4 by schema (`le=4`) and profiles | `config.py:1491`; `gemini_editor.py:82`; `configs/dev.yaml:396` | No decision or note selects 4. Google documents up to 14 input images for `gemini-3.1-flash-lite-image` (N018 cites the same). The ceiling is also a hardcoded bound on a user-controlled value. | Derive the schema ceiling from the documented total (14 minus SOURCE and an optional guide), keep the profile value explicit, and add override and over-limit tests. |
| D2 | Gemini advertises `reference_support=multiple` from settings alone | `gemini_editor.py:673` (bytes are sent at `:428`) | N018 says earlier provider calls used no extra references. No reference-influence evidence gate exists, unlike the OpenAI Images routes (`openai_images_editor.py:334`). | Advertise only the count bound by a reference-influence report, within the Gemini call budget. |
| D3 | Editor loading supports only two exact component packages (FLUX.2 Klein 4B GGUF and Qwen-Image-2.1). Diffusers snapshots, single-file safetensors, other FLUX.2 variants and other Qwen tasks are schema-only `unsupported` | `editor_model_packages.py:534,649-710` | Section 10 and the user-confirmed requirement in N011 require both layouts across the implemented FLUX.2 and Qwen Image adapters. There is no upstream blocker (Diffusers documents `from_single_file` and component-level GGUF) and no tracked task. | A tracked task to add snapshot and single-file safetensors adapters for the implemented identities, each with closure, key-map and coverage evidence. |
| D4 | "Reference-rights gate is open", so correction refuses reference-enabled FLUX and Qwen routes | `correction_production.py:763-767,785-789`; `docs/editors.md:16,48`; `implementation-notes.md`; `configs/README.md:28` | A PM-text gate with no user decision. The refusing branches are dead: correction admits only `openai_images_edit` and `gemini_interactions` (`correction_production.py:112`), never `project_editor_v1`. Decisions 69, 71 and 72 send references to FLUX through correction. The real per-reference rights check is in `support_assembly.py:699-701`. | Remove the dead branches and stale text, and state that `support_assembly` owns the rights check. |
| D5 | Linux `http_gpu_live` qualification of FLUX and Qwen "fails closed"; `configs/linux-h200.yaml` orders only SDXL and sets `qwen_image: null` | `docs/editors.md:366`; `linux-h200.yaml:265,621` | The engineering reason is real: on Linux, polling cannot prove ownership of a child that reparents across sessions. But it came from agent QA, not a user decision, and no task implements OS containment. The production target (H200, Linux) therefore cannot run the user's preferred editors (decision 45). | Keep the guard. Add a tracked task for Linux containment (cgroup v2 or `pidfd`-based ownership) or trusted worker telemetry, then qualify on the H200. Until then, report Linux live as `not_run`, not "by design". |
| D6 (weak) | Automatic review refused when a route uses `deterministic_composite`; mixed strategies refused in one ordered list | `implementation-notes.md:1213,1215`; `docs/editors.md:497` | PM safety proposals labelled "pending user review", never decided. | A user decision: approve as rules, or schedule binding composite review evidence. |
| D7 (weak) | Knowledge API asset-region and conflict mutation return 501 | `configs/dev.yaml:1254-1255`; `docs/knowledge-platform.md:5` | The plan promises them (`IMPLEMENTATION_PLAN.md:1079`); no contract, task or decision defers them. | A schema task, or a decision removing them from the plan. |

## Weak C items (justified gate, but no task or a stretched basis)

| # | Restriction | Basis and gap | Proposed lift |
|---|---|---|---|
| C1 | Qwen-Image-2.1 correction routes use `max_reference_images: 0` (`configs/dev.yaml:316,369`) | Not a model limit: the model card states up to 10 references, the pinned Diffusers pipeline takes an ordered list, and the listener allows 9 (`config.py:210`). Decision 73 covered the WP8 comparison only; the P3 handoff widened it to all correction. The user's 2026-10-01 answer enables references after a qualification that counts reference prompt positions, but no task exists. | Write the qualification task. PM proposal: fold it into P4, which already requalifies Qwen on the GPU. |
| C2 | Missing objects stop at review; `PLACEMENT_REFINE_V06` is a prompt with no runtime code (`observation_audit.py:559-577`) | Decision 77 deferred it until after WP8, but nothing is scheduled. Section 10 requires host-region or placement logic. Downstream placement support exists (`support_assembly.py:549-580`). | Schedule the decision-77 task after WP8. |
| C3 | Planner cannot carry `depends_on`; attribute-entity binding is span-based only (`requirement_ledger.py:711-722`) | Open PM question with three options (N044); unanswered and unowned. | A user choice, then a task. |
| C4 | vLLM-Omni has "no Qwen-Image-2.1 pipeline" (N030) | Contradicted: `recipes.vllm.ai/Qwen/Qwen-Image-2.1` describes a vLLM-Omni `QwenImage21Pipeline` with up to 4 references. The registry check on `main` agrees with N030. Neither auditor read raw source. | Re-check against raw upstream source; add an example if the recipe holds. |
| C5 | SGLang Qwen example is noncomposable (`qwen_prompt_contract: null`, 0 references) | Honest placeholder for an unreleased runtime; no live probe task. | A live SGLang endpoint probe when an endpoint exists. |
| C6 | Qwen remains outside dev `ordered_service_ids` | Decision 1's trigger (WP11) was met on 2026-09-25; the reorder now waits on WP8 ranking (decisions 20, 36), but the text still says "pending confirmation". | Update the text; reorder after WP8. |
| C7 | Dev FLUX Images Edit route has 0 references while the private evaluation route has 3; Gemini falls back to one-request capacity without a bound concurrency report | Evidence-bound route selections, not model limits. | Qualify a reference-capable production FLUX route; bind a Gemini concurrency report. |

## Legitimate restrictions (A or B)

- Qwen-Image-2.1 has no mask or strength in the pinned Diffusers pipeline (A, verified). The model card mentions "separate masks" as an input image, which could be studied as a new capability.
- SDXL accepts no references (B, user choice recorded in N018).
- Qwen 2048 listener is capacity-one (B, decision 56). Gemini routes are evaluation-only (B, decision 13).
- FLUX and Qwen CPU offload refused (A by source inspection, N039, not re-verified).
- FLUX and Qwen served evidence is stale after P3 (C, lifted by P4 requalification).
- No `xfail` marker encodes a capability restriction.

## Stale text to fix

`docs/editors.md:134` (digests "still all zeros"); the old `pixel_exact` "unsupported" sentences (N008, N010, `USER_RULES_TRACEABILITY.md`), superseded by decision 19; the "inherited WP8 restriction" wording in N047 and the P3 handoff; section 10 "generation separate" (pending decision 103's plan approval).

## PM verification

The PM read each D item's code directly: `config.py:1491` (`le=4`), `correction_production.py:112` (correction protocols) and `:763-789` (dead branches), `editor_model_packages.py:699-709` (schema-only `unsupported_descriptor`), `docs/editors.md:366` and `linux-h200.yaml:265,621`. The upstream figures (Gemini 14, Qwen 10, the vLLM recipe) come from page summaries fetched by the agents, not raw files.

## User decisions and resulting order

The user decided the remedies in decisions 105 and 106 (`tasks/STATUS.md`). The resulting Plan R2 order is below. Placing the planner binding and the D6/D7 tasks is a PM proposal; the user fixed the other positions.

1. Finish P3: integrate B3.
2. D1 Gemini ceiling, D4 dead-branch and stale-text cleanup, D2 Gemini reference-influence evidence (at most 6 calls).
3. D3 loader layouts on the supported Diffusers loaders (synthetic fixtures, no downloads), and D5 Linux containment (Windows-testable parts tested; Linux live `not_run`).
4. TLS-aware B3 qualifier, then stale inventory.
5. Planner binding contract extension (PM proposal: before WP10, so WP10 uses it).
6. P4 combined GPU qualification, including the Qwen reference qualification.
7. P5 WP10, P6 B3 smoke, P7 WP8.
8. Missing-object placement planning (C2), then the D6 and D7 tasks (PM proposal), then the P8 Astra audit.

## Handoff

**Current status:** audit complete, agent-reviewed and PM-verified for the D items. No changes made; remedies await the user's decision.

**What was already done:** code and configuration audit (Sol) and documents audit (Sonnet), consolidated here.

**What the next agent must do:** after the user decides, implement the approved remedies as separate tracked tasks under the configuration gate, and re-check the vLLM-Omni Qwen recipe against raw source.

**What must not be repeated:** do not re-run either audit; do not treat the reference-rights gate or "Linux unsupported by design" as user decisions; do not lift any capability without its qualification evidence.

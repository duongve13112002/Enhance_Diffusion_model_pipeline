# R2 P7: WP8 harness implementation (code only, no GPU)

## Task brief

- **Task name:** R2-P7 WP8 harness.
- **Responsible role:** Developer / AI Engineer.
- **Task difficulty and assigned model:** hard and high-risk (it changes the reviewed-plan registration and trusted reference forwarding in evidence-hashed shared code, W2). Tier 3 start. Claude Code, Opus 5.5 (`claude-opus-5-5`), definition `.claude/agents/opus-implementer-xhigh.md`, attempt 1 of 4.
- **Reasoning effort and reason:** xhigh, because a mistake in the operator packet or the reference forwarding can silently stale qualified routes or grant authority the review did not give.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Reviews:** a fresh Sol 6.1 and a fresh Opus 5.5 (high-risk: authorization and evidence binding).
- **Objective:** implement the accepted WP8 plan, `tasks/R2_P7_WP8_PLAN.md` (attempt 2, delta review READY: `WP8_PLAN_REVIEW2_SOL61.md`), work items W1-W6 of its section 11, so the PM can run WP8 live in the final GPU batch (decision 122: code first, GPU once at the end).
- **Current status:** the plan is accepted. No WP8 code exists. C2 missing-object placement (V08) is in a separate worktree (`.tmp/worktrees/c2-20261002`, tier-4 attempt under delta review); it is not merged.
- **What was already done:** the WP8 plan, its two reviews, the B3/WP8 prerequisite inventory (`tasks/R2_B3_WP8_PREREQUISITES.md`) and the accepted A01/A03/A08 decision-76/78 fixes.
- **User decisions that bind this task:** 125 (WP8 excludes Qwen-Image-2.1 this time; `qwen_mode: defer_stale`; Qwen rows `not_run`; later inclusion by configuration only), 126 (kept-host exemption: only the anchor host, relation on/in, IoU >= 0.9, still counted toward occlusion; every other kept item zero overlap), 127 (the final batch may run unattended; if C2 ends BLOCKED, WP8 still runs with C02/C05 recorded `review` or `unsupported` and `approved_scope` never enabled). Plus the decisions cited in the plan (30, 37, 46, 49, 53, 66, 69, 71, 72, 73, 77, 79, 90, 121, 122, 124b).
- **Scope and affected files:** exactly the plan's section 11 table (W1-W6), section 5 (phases, interfaces, the mandatory trusted integration packet, calls and fairness, the dilation stratum), section 6 (manifest and failure handling), section 7 (C2 gate), section 8 (rubric and scoring), section 9 (gallery), section 10 (resources and watchdog), and the evidence closures listed in section 11.
- **C2 dependency:** implement W1-W3, W5 and W6 first. For W4, implement the C2-BLOCKED branch fully and code the accepted-C2 branch against the V08 interfaces visible read-only in `.tmp/worktrees/c2-20261002` (`placement_planning`, `PLACEMENT_REFINE_V08`, `scene_objects`). The PM merges an accepted C2 into main and then into this branch, and messages you when that happens; then finish the accepted-C2 tests. If C2 ends BLOCKED, the BLOCKED branch is the delivered behaviour.
- **Expected output:** the modules, script entry point, evaluation profile and rubric examples, fixture change (decision 71: C01 and C13 `send_to_editor: true`, C08 stays false), tests, evidence-scope updates, and the completion record in this file.
- **Acceptance criteria:** every focused acceptance test in the plan's section 11 table; the plan's section 13 runtime acceptance list as far as CPU work can prove it; up to 10 targeted copied-tree mutants from the plan's target families (at most 2 workers, focused tests only, import origin asserted); ruff, ruff format --check, flake8 and mypy (`--platform win32` and `--platform linux`) clean on the changed files once on the final candidate; the evidence-scope tests and the delta evidence-checker/composition tests pass; the frozen manifest at `<worktree>/.tmp/wp8h/reports/candidate-manifest.json` as `{"base", "branch", "entries": {path: sha256}}`.
- **Constraints and security cautions:**
  - No GPU, models, network, providers, Gemini or installs; no private image bytes; tiny synthetic fixtures only.
  - Never open the project `.secrets/`; credentials stay opaque paths; no hashing of credentials.
  - Never edit SQLite rows or inject a success-shaped review bundle; new state transitions are typed and create-only through the store/runtime API.
  - Do not relabel historical evidence or rebind stale reports. Derive evidence-closure changes from the changed-file intersections.
  - Never run the full suite in the worktree; serial focused tests; at most 2 pytest workers for mutants.
  - No commit or push. Delete your scratch under `.tmp/` before handoff, keeping only cited reports; never recurse through junctions. Stop every process you start.
- **What must not be repeated:** the WP8 plan and its reviews; the prerequisite inventory; Qwen editor execution or requalification; reference-audit activation; feathering in place of the 2/4-px dilation; broad host exemptions; `approved_scope` with C2 BLOCKED; the accepted C2 fixes.

### Configuration impact

The full inventory is the plan's section 12 table and its "explicit evaluation-profile proposals" paragraph; it is part of this brief. Summary of the settings and their sources of truth:

- **New `WP8Settings`** (strict, required fields, no material source defaults) in `src/image_correction/wp8_contracts.py`, with the example `configs/evaluation/wp8.example.yaml` and the rubric `configs/evaluation/wp8-rubric.yaml`: case set and variants, `qwen_mode`, routes and their runtime/reference profiles, run root and output names, scratch root, `max_resident_heavy_models`, RAM admission, cool-down, resource wait and poll, progress poll, cancel-release deadline and tolerances, seeds, `quality_generations_per_row`, generation invocation ceilings (48, or 44 with C2 BLOCKED) and per-phase caps, VLM logical sheet, generation watchdog (900 s, 3x slowdown), dilation baseline, widths, subset cap, defect minimum and order, feather 0, rubric thresholds, scorer identities, PM sample fraction and seed, manifest/row/score/report byte limits, `max_rows`, review text limit, asset formats and private delivery mode.
- **Existing runtime profiles** stay the source of truth for model/provider/runtime identities, endpoints/TLS/keys, paths and stores, GPU topology and leases, geometry and canvas, inference settings, deadlines, placement settings, preservation and composite settings, and thinking settings (`config.load_runtime_settings`). The harness reads them; it does not duplicate them as overrides.
- **Fixture:** `configs/evaluation/sprint4-cases.yaml` C01 and C13 `send_to_editor: true`.
- Every new field gets an example value and a consumed non-default override or a precise failure test. The completion record expands the grouped rows into one row per operational value, with the literal class.

## Completion report

(to be written by the implementer)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

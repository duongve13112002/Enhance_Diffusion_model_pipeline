# R3-DOCS-LEAN3 rules map (generated)

Every sentence of the pre-edit CLAUDE.md, AGENT_BRIEF_FOOTER.md and PM_POLICY.md (git HEAD `4ed49102`) mapped by script to the closest sentence in the live or moved files. Class: `verbatim` (sentence kept as-is), `condensed` (similarity >= 0.6, reworded), `manual` (similarity < 0.6: reviewed by hand, the "note" column says where the rule lives or why it was dropped). Full pre-edit text: `CLAUDE-to-20261012.md`, `AGENT_BRIEF_FOOTER-to-20261012.md`, `PM_POLICY-to-20261012.md` in this directory.

| # | before (file, sentence start) | class | after (file) | match | note |
|---|---|---|---|---|---|
| 1 | CLAUDE.md: Agent Working Rules and Project Mission | verbatim | CLAUDE.md | 1.00 |  |
| 2 | CLAUDE.md: Documentation release: 0.26. | condensed | CLAUDE.md | 0.96 |  |
| 3 | CLAUDE.md: Updated: 2026-10-11. | condensed | CLAUDE.md | 0.95 |  |
| 4 | CLAUDE.md: AGENTS.md and CLAUDE.md are complete, byte-identical copies (neither points to the other); update an | condensed | CLAUDE.md | 0.86 |  |
| 5 | CLAUDE.md: Apply parent-workspace instructions, reconciling, never overwriting another repository's rules. | verbatim | CLAUDE.md | 1.00 |  |
| 6 | CLAUDE.md: Keep sections 1-13 numbered. | verbatim | CLAUDE.md | 1.00 |  |
| 7 | CLAUDE.md: Provenance: [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); | verbatim | CLAUDE.md | 1.00 |  |
| 8 | CLAUDE.md: “(decision N)” names a rule's source. | verbatim | CLAUDE.md | 1.00 |  |
| 9 | CLAUDE.md: Non-negotiable gates | verbatim | CLAUDE.md | 1.00 |  |
| 10 | CLAUDE.md: [!IMPORTANT] | verbatim | CLAUDE.md | 1.00 |  |
| 11 | CLAUDE.md: **Before any runtime edit:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) into  | verbatim | CLAUDE.md | 1.00 |  |
| 12 | CLAUDE.md: **Before completion:** give the row-by-row `Configuration audit` and its tests. | verbatim | CLAUDE.md | 1.00 |  |
| 13 | CLAUDE.md: A missing row, ignored setting, hidden material default or unclassified literal fails the task; it i | verbatim | CLAUDE.md | 1.00 |  |
| 14 | CLAUDE.md: 1. | verbatim | CLAUDE.md | 1.00 |  |
| 15 | CLAUDE.md: Language | verbatim | CLAUDE.md | 1.00 |  |
| 16 | CLAUDE.md: With the user: the conversation's language. | verbatim | CLAUDE.md | 1.00 |  |
| 17 | CLAUDE.md: Everything else is English: documents, notes, code, identifiers, comments, docstrings, configuration | verbatim | CLAUDE.md | 1.00 |  |
| 18 | CLAUDE.md: Other languages only where the task needs them (user prompt, multilingual fixture, exact quotation,  | verbatim | CLAUDE.md | 1.00 |  |
| 19 | CLAUDE.md: 2. | verbatim | CLAUDE.md | 1.00 |  |
| 20 | CLAUDE.md: Understand before changing | verbatim | CLAUDE.md | 1.00 |  |
| 21 | CLAUDE.md: Analyse behaviour, inputs/outputs, constraints, acceptance criteria, risks and missing information f | verbatim | CLAUDE.md | 1.00 |  |
| 22 | CLAUDE.md: Ask before implementing behaviour that depends on ambiguity; never silently guess product semantics, | condensed | CLAUDE.md | 0.89 |  |
| 23 | CLAUDE.md: While waiting, do only independent, clear work. | manual | AGENT_TASK_TEMPLATE.md | 0.47 | CLAUDE.md section 2 ambiguity bullet: '...; meanwhile do only independent, clear work.' |
| 24 | CLAUDE.md: **User away: never block on a question** (no blocking ask tool). | verbatim | CLAUDE.md | 1.00 |  |
| 25 | CLAUDE.md: Take the conservative reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user re | verbatim | CLAUDE.md | 1.00 |  |
| 26 | CLAUDE.md: Research official docs, model cards, library source, papers; distinguish documented behaviour, code  | verbatim | CLAUDE.md | 1.00 |  |
| 27 | CLAUDE.md: Record findings in [docs/note/](docs/note/README.md) and update its index (purpose, usage, verificat | verbatim | CLAUDE.md | 1.00 |  |
| 28 | CLAUDE.md: 3. | verbatim | CLAUDE.md | 1.00 |  |
| 29 | CLAUDE.md: Inspect, then plan | verbatim | CLAUDE.md | 1.00 |  |
| 30 | CLAUDE.md: Before changing, read relevant code, callers, tests, configuration, manifests and docs. | verbatim | CLAUDE.md | 1.00 |  |
| 31 | CLAUDE.md: Never invent modules or claim to have read missing files; in documentation-only repositories, name t | verbatim | CLAUDE.md | 1.00 |  |
| 32 | CLAUDE.md: Detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); keep [tasks/STATUS.md | condensed | CLAUDE.md | 0.94 |  |
| 33 | CLAUDE.md: **Research gate** (decision, 2026-10-06): every brief has `Research required before code` (questions | condensed | CLAUDE.md | 0.80 |  |
| 34 | CLAUDE.md: Reuse existing notes. | verbatim | CLAUDE.md | 1.00 |  |
| 35 | CLAUDE.md: A missing table fails the handoff. | verbatim | CLAUDE.md | 1.00 |  |
| 36 | CLAUDE.md: Verify every external function or class in the selected version (existence, arguments, return types, | condensed | CLAUDE.md | 0.77 |  |
| 37 | CLAUDE.md: Never invent parameters, copy incompatible examples or label an untested configuration tested. | verbatim | CLAUDE.md | 1.00 |  |
| 38 | CLAUDE.md: 4. | verbatim | CLAUDE.md | 1.00 |  |
| 39 | CLAUDE.md: Python environment and platforms | verbatim | CLAUDE.md | 1.00 |  |
| 40 | CLAUDE.md: Use the project `.venv` (confirm interpreter and pip); install only there via `python -m pip`. | verbatim | CLAUDE.md | 1.00 |  |
| 41 | CLAUDE.md: Never use system/global Python, user-site or another project's packages. | verbatim | CLAUDE.md | 1.00 |  |
| 42 | CLAUDE.md: If the environment cannot be created, report the blocker. | verbatim | CLAUDE.md | 1.00 |  |
| 43 | CLAUDE.md: **Before touching worktrees, builds, CI, temp cleanup or GPU services/scaling/training, read [tasks/ | verbatim | CLAUDE.md | 1.00 |  |
| 44 | CLAUDE.md: **Worktrees** reuse the canonical `.venv` read-only, own source/temp/caches, disable user-site and d | condensed | CLAUDE.md | 0.88 |  |
| 45 | CLAUDE.md: **Builds:** caches, temp trees, wheelhouses and compiled outputs stay under the project root; verify | condensed | CLAUDE.md | 0.70 |  |
| 46 | CLAUDE.md: Keep CPU and GPU dependency profiles separate; record tested versions and driver details; never fabr | verbatim | CLAUDE.md | 1.00 |  |
| 47 | CLAUDE.md: **Windows and Linux are supported.** Keep contracts/protocols platform-neutral; adapt venv executabl | verbatim | CLAUDE.md | 1.00 |  |
| 48 | CLAUDE.md: Shared logic embeds no OS-specific separators, shell syntax, suffixes, signals or temp behaviour. | verbatim | CLAUDE.md | 1.00 |  |
| 49 | CLAUDE.md: Native artifacts/locks vary by OS, architecture and accelerator; manifests identify the platform and | condensed | CLAUDE.md | 0.95 |  |
| 50 | CLAUDE.md: **CI:** Ubuntu on every code push/PR (decisions 159, 261); | verbatim | CLAUDE.md | 1.00 |  |
| 51 | CLAUDE.md: Windows plus Ubuntu by manual dispatch at feature completion and before release (decision 118); | verbatim | CLAUDE.md | 1.00 |  |
| 52 | CLAUDE.md: OS- or hardware-specific live tests are reported separately, `not_run` where unavailable. | verbatim | CLAUDE.md | 1.00 |  |
| 53 | CLAUDE.md: Limits and detail: [tasks/PLATFORM_GPU_RULES.md](tasks/PLATFORM_GPU_RULES.md). | manual | CLAUDE.md | 0.43 | CLAUDE.md section 4 heading bullet links tasks/PLATFORM_GPU_RULES.md; the CI bullet keeps the decisions and the section 8 scaling bullet repeats the pointer |
| 54 | CLAUDE.md: 5. | verbatim | CLAUDE.md | 1.00 |  |
| 55 | CLAUDE.md: Complete, configurable behaviour | verbatim | CLAUDE.md | 1.00 |  |
| 56 | CLAUDE.md: Readable typed Python, explicit contracts, validated inputs, useful errors, bounded retries, structu | verbatim | CLAUDE.md | 1.00 |  |
| 57 | CLAUDE.md: **No hardcoded deployment/user choices.** Validated, documented configuration covers models, provide | verbatim | CLAUDE.md | 1.00 |  |
| 58 | CLAUDE.md: Stable protocol constants, safety invariants and documented defaults are allowed; never hardcode sec | condensed | CLAUDE.md | 0.72 |  |
| 59 | CLAUDE.md: **Configuration audit gate.** For every new or changed service or backend, inventory: model family/v | verbatim | CLAUDE.md | 1.00 |  |
| 60 | CLAUDE.md: Each user value needs validated config, an example/profile and a non-default override test. | verbatim | CLAUDE.md | 1.00 |  |
| 61 | CLAUDE.md: Material cost/resource/quality/deployment defaults live in config, not hidden source defaults. | verbatim | CLAUDE.md | 1.00 |  |
| 62 | CLAUDE.md: **Allowed literals:** named wire or schema constants, immutable approved artifact identity, bounded  | verbatim | CLAUDE.md | 1.00 |  |
| 63 | CLAUDE.md: Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently | verbatim | CLAUDE.md | 1.00 |  |
| 64 | CLAUDE.md: Before handoff classify every retained literal in the changed path as exactly one of `configurable`, | verbatim | CLAUDE.md | 1.00 |  |
| 65 | CLAUDE.md: **Blocking evidence:** the gate's Configuration impact (`None` needs a concrete reason) and Configur | condensed | CLAUDE.md | 0.67 |  |
| 66 | CLAUDE.md: A failed row returns the task. | verbatim | CLAUDE.md | 1.00 |  |
| 67 | CLAUDE.md: The PM copies impact to dependent assignments and records open findings in `tasks/STATUS.md`. | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 68 | CLAUDE.md: **No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behaviour; miss | verbatim | CLAUDE.md | 1.00 |  |
| 69 | CLAUDE.md: Report missing information, unsupported capabilities and unfinished work truthfully. | verbatim | CLAUDE.md | 1.00 |  |
| 70 | CLAUDE.md: Test doubles only in labelled tests. | verbatim | CLAUDE.md | 1.00 |  |
| 71 | CLAUDE.md: Comments: concise English on intent, constraints, tradeoffs; no decorative separators; keep legal no | verbatim | CLAUDE.md | 1.00 |  |
| 72 | CLAUDE.md: Self-review correctness, API use, edge cases, configuration, security, tests and docs before handoff | condensed | CLAUDE.md | 0.78 |  |
| 73 | CLAUDE.md: 6. | verbatim | CLAUDE.md | 1.00 |  |
| 74 | CLAUDE.md: Artifacts, storage and secrets | verbatim | CLAUDE.md | 1.00 |  |
| 75 | CLAUDE.md: **Everything stays under `<project_root>`:** checkpoints, GGUF files, projectors, tokenizers, proces | verbatim | CLAUDE.md | 1.00 |  |
| 76 | CLAUDE.md: Use `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output directories;  | verbatim | CLAUDE.md | 1.00 |  |
| 77 | CLAUDE.md: Configurable paths are valid only inside the root: validate containment after normalizing and resolv | verbatim | CLAUDE.md | 1.00 |  |
| 78 | CLAUDE.md: Configure every library and subprocess so it cannot populate global caches or temp directories. | verbatim | CLAUDE.md | 1.00 |  |
| 79 | CLAUDE.md: **Model artifacts:** self-hosted services use configured local artifacts first, verifying repository | verbatim | CLAUDE.md | 1.00 |  |
| 80 | CLAUDE.md: Acquire only from the pinned source when download/network/credential/license/storage policy permits, | condensed | CLAUDE.md | 0.89 |  |
| 81 | CLAUDE.md: Fail with a setup error; never substitute model/source/quantization/path/cache. | condensed | CLAUDE.md | 0.81 |  |
| 82 | CLAUDE.md: External services use only versioned network protocols/endpoints, never shared filesystems. | manual | PM_POLICY.md | 0.41 | CLAUDE.md section 8 'Independent deployment': 'services reach each other only through versioned network protocols'; 'No shared filesystem' kept in the same bullet |
| 83 | CLAUDE.md: Hosted Gemini has no checkpoint; keep request artifacts in-project. | condensed | CLAUDE.md | 0.98 |  |
| 84 | CLAUDE.md: Inspect, never install/modify, drivers and external runtimes. | verbatim | CLAUDE.md | 1.00 |  |
| 85 | CLAUDE.md: Keep weights, caches, temp files, credentials, private images out of Git ([docs/model-storage.md](do | condensed | CLAUDE.md | 0.97 |  |
| 86 | CLAUDE.md: **Delete temp files as soon as done** (decision 109): agents remove its own `.tmp/` trees before han | condensed | CLAUDE.md | 0.87 |  |
| 87 | CLAUDE.md: **Secrets:** credentials live only in ignored `.secrets/`. | verbatim | CLAUDE.md | 1.00 |  |
| 88 | CLAUDE.md: Agents/shell/review tools never inspect or expose them; this does not prohibit authorized project-Py | condensed | CLAUDE.md | 0.83 |  |
| 89 | CLAUDE.md: Only project Python loads a credential at runtime, passing it straight to the SDK without logging, p | verbatim | CLAUDE.md | 1.00 |  |
| 90 | CLAUDE.md: Tests use owned dummies; loopback smoke uses generated dummies, never relocated/real credentials ([. | verbatim | CLAUDE.md | 1.00 |  |
| 91 | CLAUDE.md: 7. | verbatim | CLAUDE.md | 1.00 |  |
| 92 | CLAUDE.md: Testing | verbatim | CLAUDE.md | 1.00 |  |
| 93 | CLAUDE.md: Test all behaviour. | verbatim | CLAUDE.md | 1.00 |  |
| 94 | CLAUDE.md: Treat the agent environment as CPU-only unless hardware is detected and authorized (apart from the u | condensed | CLAUDE.md | 0.97 |  |
| 95 | CLAUDE.md: Default suite: bounded CPU unit/contract/configuration/geometry/state/failure tests, tiny synthetic  | condensed | CLAUDE.md | 0.70 |  |
| 96 | CLAUDE.md: Never report doubles as live inference; no large downloads, heavy inference, long training or paid c | manual | CLAUDE.md | 0.59 | CLAUDE.md section 7 default suite bullet: 'labelled doubles (never reported as live inference); no large downloads, heavy inference, long training or paid calls' |
| 97 | CLAUDE.md: **Targeted mutation testing** (decision 110): implementer mutates only changed lines and fixed findi | condensed | CLAUDE.md | 0.82 |  |
| 98 | CLAUDE.md: Reviewer samples results and adds at most 3 on the riskiest code. | manual | PLATFORM_GPU_RULES.md | 0.43 | CLAUDE.md section 7 targeted mutation bullet: 'the reviewer samples and adds at most 3 on the riskiest code' |
| 99 | CLAUDE.md: Each mutant runs focused tests only, at most 2 workers; unused replays are `not_run` with reason. | verbatim | CLAUDE.md | 1.00 |  |
| 100 | CLAUDE.md: Mutants never replace tracked regression tests. | verbatim | CLAUDE.md | 1.00 |  |
| 101 | CLAUDE.md: If training is in scope, add a tiny CPU smoke-training test of the real loop; never add training jus | verbatim | CLAUDE.md | 1.00 |  |
| 102 | CLAUDE.md: **GPU smoke scripts:** documented scripts run real implementations on the user's server, write metad | condensed | CLAUDE.md | 0.90 |  |
| 103 | CLAUDE.md: 8. | verbatim | CLAUDE.md | 1.00 |  |
| 104 | CLAUDE.md: GPU, concurrency and service design | verbatim | CLAUDE.md | 1.00 |  |
| 105 | CLAUDE.md: Every GPU-capable script supports one or many GPUs without source edits where the workload admits it | condensed | CLAUDE.md | 0.99 |  |
| 106 | CLAUDE.md: Independent work (preprocessing, embedding, caching, cross-image segmentation, batch inference) uses | condensed | CLAUDE.md | 0.99 |  |
| 107 | CLAUDE.md: Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not guarantee l | verbatim | CLAUDE.md | 1.00 |  |
| 108 | CLAUDE.md: **Every service accepts concurrent requests and shows non-sequential execution** (safe overlap, dyna | verbatim | CLAUDE.md | 1.00 |  |
| 109 | CLAUDE.md: One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to per-devic | verbatim | CLAUDE.md | 1.00 |  |
| 110 | CLAUDE.md: Stay within validated memory, deadlines and backpressure; never create incompatible heavy-model resi | condensed | CLAUDE.md | 0.94 |  |
| 111 | CLAUDE.md: If a backend cannot overlap or batch, report real capacity or `unsupported`, never silent serializat | condensed | CLAUDE.md | 0.95 |  |
| 112 | CLAUDE.md: Test concurrency separately from acceptance. | verbatim | CLAUDE.md | 1.00 |  |
| 113 | CLAUDE.md: **Independent deployment:** each service (correction, VLM, SAM, editor, knowledge, embedding) has it | verbatim | CLAUDE.md | 1.00 |  |
| 114 | CLAUDE.md: Non-loopback hops use HTTPS and receiver-checked service keys (an SSH tunnel to loopback-bound servi | verbatim | CLAUDE.md | 1.00 |  |
| 115 | CLAUDE.md: No shared filesystem and no dependency on another service's process; | verbatim | CLAUDE.md | 1.00 |  |
| 116 | CLAUDE.md: GPU-sharing services coordinate only through an explicitly configured host-local GPU lease. | verbatim | CLAUDE.md | 1.00 |  |
| 117 | CLAUDE.md: **Scaling self-hosted GPU services** from 1 to many GPUs: use every selected compatible GPU, shard o | condensed | PLATFORM_GPU_RULES.md | 0.77 |  |
| 118 | CLAUDE.md: Training, when in scope, uses DDP or FSDP plus DeepSpeed or equivalent sharding when state does not  | condensed | PLATFORM_GPU_RULES.md | 0.80 |  |
| 119 | CLAUDE.md: The 8 GB profile uses the same scheduler with one worker; | verbatim | CLAUDE.md | 1.00 |  |
| 120 | CLAUDE.md: CPU smoke tests exercise scheduling without claiming multi-GPU execution ([docs/gpu-execution.md](do | verbatim | CLAUDE.md | 1.00 |  |
| 121 | CLAUDE.md: **Lifecycle:** load or start on demand; unload or stop as soon as the owned queue drains (after succ | verbatim | CLAUDE.md | 1.00 |  |
| 122 | CLAUDE.md: Release handles, shared/pinned memory, pools and device allocations through the supported lifecycle  | verbatim | CLAUDE.md | 1.00 |  |
| 123 | CLAUDE.md: Agents stop every server, worker and subprocess they start before handoff. | verbatim | CLAUDE.md | 1.00 |  |
| 124 | CLAUDE.md: A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle time | verbatim | CLAUDE.md | 1.00 |  |
| 125 | CLAUDE.md: 9. | verbatim | CLAUDE.md | 1.00 |  |
| 126 | CLAUDE.md: Documentation and decisions | verbatim | CLAUDE.md | 1.00 |  |
| 127 | CLAUDE.md: Update affected docs with every implementation change: README, AGENTS.md/CLAUDE.md, design/setup doc | condensed | CLAUDE.md | 0.98 |  |
| 128 | CLAUDE.md: Maintain `requirements.txt` (if code intentionally uses `requirement.txt`, keep or explicitly migrat | condensed | CLAUDE.md | 0.76 |  |
| 129 | CLAUDE.md: The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, SAM or edit | verbatim | CLAUDE.md | 1.00 |  |
| 130 | CLAUDE.md: Record decisions continuously in [implementation-notes.md](implementation-notes.md): unspecified dec | verbatim | CLAUDE.md | 1.00 |  |
| 131 | CLAUDE.md: Never present a proposal as approved or an unrun test as evidence. | verbatim | CLAUDE.md | 1.00 |  |
| 132 | CLAUDE.md: `tasks/STATUS.md` and test reports keep completed, blocked, failed, skipped and not-run work distinc | verbatim | CLAUDE.md | 1.00 |  |
| 133 | CLAUDE.md: Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) (digest first) before a task; when a mista | verbatim | CLAUDE.md | 1.00 |  |
| 134 | CLAUDE.md: **Token economy (user rule, decision 165, 2026-10-07).** Keep rules files, PM memory, docs, task fil | manual | CLAUDE.md | 0.44 | CLAUDE.md section 9 Token economy bullet (lead sentence, shortened list of file kinds) |
| 135 | CLAUDE.md: State each fact once, in its owning file, and link elsewhere; no repetition, narrative or history in | manual | CLAUDE.md | 0.50 | Same bullet: 'state each fact once, in its owning file, and link elsewhere; no repetition, narrative or history in live files' |
| 136 | CLAUDE.md: Closed history goes verbatim to [tasks/archive/](tasks/archive/), provenance to [tasks/DECISIONS_IND | manual | CLAUDE.md | 0.56 | Same bullet: 'closed history goes verbatim to tasks/archive/, provenance to tasks/DECISIONS_INDEX.md' |
| 137 | CLAUDE.md: Prefer short bullets and tables; no filler. | manual | PM_POLICY.md | 0.44 | Same bullet: 'short bullets and tables, no filler' |
| 138 | CLAUDE.md: **Live-size budgets are in characters** per document in [tools/agent-workflow/doc_budgets.json](tool | condensed | CLAUDE.md | 0.87 |  |
| 139 | CLAUDE.md: Condensing never drops a rule or needed detail; moved content is archived verbatim. | condensed | CLAUDE.md | 0.72 |  |
| 140 | CLAUDE.md: 10. | verbatim | CLAUDE.md | 1.00 |  |
| 141 | CLAUDE.md: Project-specific correction requirements | verbatim | CLAUDE.md | 1.00 |  |
| 142 | CLAUDE.md: **Scope:** implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md] | verbatim | CLAUDE.md | 1.00 |  |
| 143 | CLAUDE.md: FLUX.2 matches Qwen-Image-2.1 (text-to-image, mask, reference, global edit). | verbatim | CLAUDE.md | 1.00 |  |
| 144 | CLAUDE.md: Requirements: [tasks/REQUIREMENTS.md](tasks/REQUIREMENTS.md); cite R-IDs in every brief, plan and re | verbatim | CLAUDE.md | 1.00 |  |
| 145 | CLAUDE.md: Optional prompt enhancement by the configured VLM (decision 186): generation uses the enhanced promp | condensed | CLAUDE.md | 0.95 |  |
| 146 | CLAUDE.md: **Quality target (decisions 185, 186, 191):** generation/editing must reach leading-product quality  | condensed | CLAUDE.md | 0.99 |  |
| 147 | CLAUDE.md: End state is fully automatic without per-job review and minimizes false passes: unverifiable results | verbatim | CLAUDE.md | 1.00 |  |
| 148 | CLAUDE.md: Prove shortfalls in writing (evidence, model/hardware/pipeline cause); never relax gates or pass to  | verbatim | CLAUDE.md | 1.00 |  |
| 149 | CLAUDE.md: **VLM:** selectable by validated configuration (decision 185); | verbatim | CLAUDE.md | 1.00 |  |
| 150 | CLAUDE.md: Qwen3.5-2B GGUF with projector is the 8 GB default via the `openai` library at the configured self-h | condensed | CLAUDE.md | 0.83 |  |
| 151 | CLAUDE.md: The only cloud VLM path is the labelled, budgeted Claude Haiku 5.5 escalation (decision 236). | verbatim | CLAUDE.md | 1.00 |  |
| 152 | CLAUDE.md: **SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original r | verbatim | CLAUDE.md | 1.00 |  |
| 153 | CLAUDE.md: **Editors:** implement Gemini editing and a real local editing adapter with explicit capability diff | condensed | CLAUDE.md | 0.94 |  |
| 154 | CLAUDE.md: Local editing sits behind a versioned, provider-neutral service and capability interface; orchestrat | verbatim | CLAUDE.md | 1.00 |  |
| 155 | CLAUDE.md: FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, reference an | verbatim | CLAUDE.md | 1.00 |  |
| 156 | CLAUDE.md: **Before changing editor, VLM, Qwen-Image or stronger-model-simulation code, read [tasks/EDITOR_VLM_ | condensed | CLAUDE.md | 0.79 |  |
| 157 | CLAUDE.md: **Qwen-Image-2.1** is a separately deployable OpenAI-compatible Images Edit service; no assumption t | manual | EDITOR_VLM_RULES.md | 0.55 | Headline kept in CLAUDE.md section 10 (Before changing editor, VLM, Qwen-Image... bullet); full text moved verbatim to tasks/EDITOR_VLM_RULES.md line 5 (Qwen-Image-2.1) |
| 158 | CLAUDE.md: **Editor model loading** uses explicitly selected project-local artifacts; validate family, variant, | manual | EDITOR_VLM_RULES.md | 0.42 | Headline kept in CLAUDE.md section 10 bullet 'model loading'; full text moved verbatim to tasks/EDITOR_VLM_RULES.md line 6 (Editor model loading) |
| 159 | CLAUDE.md: **Stronger-model simulation** (user-authorized evaluation only): Qwen3.5-2B goes first per Sprint 4  | manual | EDITOR_VLM_RULES.md | 0.46 | Headline kept in CLAUDE.md section 10 bullet 'simulation'; full text moved verbatim to tasks/EDITOR_VLM_RULES.md line 7 (Stronger-model simulation) |
| 160 | CLAUDE.md: **Semantics:** handle objects, attributes, counts, identity, relations, events, global context and n | verbatim | CLAUDE.md | 1.00 |  |
| 161 | CLAUDE.md: Do not build the core around clothing slots or exact keyword matching; reference examples are not un | verbatim | CLAUDE.md | 1.00 |  |
| 162 | CLAUDE.md: Missing objects need host-region or placement logic (SAM cannot segment an absent object). | verbatim | CLAUDE.md | 1.00 |  |
| 163 | CLAUDE.md: **Pixel integrity:** never paste reference assets, hide generated-region reinsertion or copy source  | verbatim | CLAUDE.md | 1.00 |  |
| 164 | CLAUDE.md: User-selected `deterministic_composite` is a narrow visible exception: retain the raw candidate, com | verbatim | CLAUDE.md | 1.00 |  |
| 165 | CLAUDE.md: Gemini mask guides are soft, not certified hard masks. | verbatim | CLAUDE.md | 1.00 |  |
| 166 | CLAUDE.md: **Boundaries:** respect backend capability limits and reject unsupported strict requirements. | verbatim | CLAUDE.md | 1.00 |  |
| 167 | CLAUDE.md: Never silently substitute models, drop mandatory references/requirements, expand edit permissions or | verbatim | CLAUDE.md | 1.00 |  |
| 168 | CLAUDE.md: Scope is inference and correction, not mandatory fine-tuning. | verbatim | CLAUDE.md | 1.00 |  |
| 169 | CLAUDE.md: Keep the no-op, review, unsupported and failure paths. | verbatim | CLAUDE.md | 1.00 |  |
| 170 | CLAUDE.md: Schema validity never proves correctness. | verbatim | CLAUDE.md | 1.00 |  |
| 171 | CLAUDE.md: 11. | verbatim | CLAUDE.md | 1.00 |  |
| 172 | CLAUDE.md: Commit and push | verbatim | CLAUDE.md | 1.00 |  |
| 173 | CLAUDE.md: Before committing (after implementation, tests, self-review, docs): inspect the diff, confirm no sec | verbatim | CLAUDE.md | 1.00 |  |
| 174 | CLAUDE.md: Never guess the remote, create a public repository, change visibility (except decision 270: public o | verbatim | CLAUDE.md | 1.00 |  |
| 175 | CLAUDE.md: If destination, credentials or permission is missing, ask, record the blocker and finish local work  | condensed | CLAUDE.md | 0.94 |  |
| 176 | CLAUDE.md: A docs-only request does not authorize publishing to an unspecified repository. | verbatim | CLAUDE.md | 1.00 |  |
| 177 | CLAUDE.md: Commit messages are English with no `Co-Authored-By:` trailer and no automatic agent or provider att | verbatim | CLAUDE.md | 1.00 |  |
| 178 | CLAUDE.md: 12. | verbatim | CLAUDE.md | 1.00 |  |
| 179 | CLAUDE.md: Start and finish | verbatim | CLAUDE.md | 1.00 |  |
| 180 | CLAUDE.md: **Start:** read this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/READ | condensed | CLAUDE.md | 0.96 |  |
| 181 | CLAUDE.md: **Finish** with a scoped report: behaviour, actual commands and tests, setup needs, changed files, o | verbatim | CLAUDE.md | 1.00 |  |
| 182 | CLAUDE.md: System and workspace instructions stay authoritative over these rules. | verbatim | CLAUDE.md | 1.00 |  |
| 183 | CLAUDE.md: 13. | verbatim | CLAUDE.md | 1.00 |  |
| 184 | CLAUDE.md: Project management and multi-agent policy | verbatim | CLAUDE.md | 1.00 |  |
| 185 | CLAUDE.md: Dispatch details (models, tiers, review routing, `agy`, Claude-scarce mode, effort, skills) are in [ | manual | PM_POLICY.md | 0.55 | CLAUDE.md section 13 intro: dispatch details in tasks/PM_POLICY.md; 'the PM reads it at session start' now in PM_POLICY.md line 3 and in the section 13 PM_WORKFLOW_RULES pointer |
| 186 | CLAUDE.md: Follow its tier/attempt budgets (never skip a tier) and review rules (fresh reviewers never weaker t | condensed | CLAUDE.md | 0.78 |  |
| 187 | CLAUDE.md: End every brief with [tasks/AGENT_BRIEF_FOOTER.md](tasks/AGENT_BRIEF_FOOTER.md) (decision 183). | verbatim | CLAUDE.md | 1.00 |  |
| 188 | CLAUDE.md: Default: Claude Code CLI workers by difficulty (decisions 232, 233; | manual | PM_POLICY.md | 0.57 | Dropped from CLAUDE.md as a duplicate; lives in tasks/PM_POLICY.md ('Codex ended (209)' tier note and 'Claude Code CLI workers (decision 232...)' section) |
| 189 | CLAUDE.md: Codex ended, 209). | condensed | PM_POLICY.md | 0.72 |  |
| 190 | CLAUDE.md: Role and state | verbatim | CLAUDE.md | 1.00 |  |
| 191 | CLAUDE.md: Primary agent is PM of the AI team and keeps continuity: update [tasks/PROJECT_CONTEXT.md](tasks/PRO | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 192 | CLAUDE.md: **States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEA | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 193 | CLAUDE.md: **Assignments** specify name/role, objective/context, scope/output, acceptance, constraints/security | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 194 | CLAUDE.md: Don't make agents reread history. | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 195 | CLAUDE.md: Never claim a model or effort not explicitly set; report an unavailable or lowered model, effort or  | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 196 | CLAUDE.md: **Completed tasks** report what was done, the result, important changes, reasons, problems and risks | condensed | CLAUDE.md | 0.91 |  |
| 197 | CLAUDE.md: **Every handoff** has **Current status**, **What was already done**, **What the next agent must do** | verbatim | CLAUDE.md | 1.00 |  |
| 198 | CLAUDE.md: Keep secrets, private images and needless payloads out of snapshots and handoffs; distinguish user r | verbatim | CLAUDE.md | 1.00 |  |
| 199 | CLAUDE.md: **Delegate economically:** PM handles small low-risk work; delegate only when complexity, independen | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 200 | CLAUDE.md: Direct PM work meets the same standards. | verbatim | PM_WORKFLOW_RULES.md | 1.00 |  |
| 201 | CLAUDE.md: Workflow rules (decisions 111, 112, 113, 120, 124, 130) | verbatim | CLAUDE.md | 1.00 |  |
| 202 | CLAUDE.md: Bind every implementer, reviewer and the PM. | verbatim | CLAUDE.md | 1.00 |  |
| 203 | CLAUDE.md: **No redundant verification (111, 120, 124):** run each check once on the same bytes unless a repeat | verbatim | CLAUDE.md | 1.00 |  |
| 204 | CLAUDE.md: After frozen-manifest verification, reviewers test the delta and their probes only. | verbatim | CLAUDE.md | 1.00 |  |
| 205 | CLAUDE.md: Author and PM each run Ruff/mypy once; a reviewer reruns only on concrete suspicion. | verbatim | CLAUDE.md | 1.00 |  |
| 206 | CLAUDE.md: Never rerun a probe promoted to a test; record it `not_run`, superseded. | verbatim | CLAUDE.md | 1.00 |  |
| 207 | CLAUDE.md: The PM runs GitHub Actions unasked but rarely, batching fixes (277); the Ubuntu CI of a push is the  | manual | archive/PM_POLICY-to-20261012.md (Codex ladder) | 0.41 | CLAUDE.md section 13 'No redundant verification': 'Worktrees never run the full suite; the Ubuntu CI of a push is the canonical one (the PM runs Actions unasked but rarely, batching fixes, 277)' |
| 208 | CLAUDE.md: PM-only integration procedure: [tasks/PM_WORKFLOW_RULES.md](tasks/PM_WORKFLOW_RULES.md). | manual | PM_WORKFLOW_RULES.md | 0.59 | CLAUDE.md section 13 role/state pointer: integration procedure -> tasks/PM_WORKFLOW_RULES.md |
| 209 | CLAUDE.md: **Single-pass review (112):** (1) the first review covers correctness, edge and failure paths, secur | condensed | CLAUDE.md | 0.93 |  |
| 210 | CLAUDE.md: (2) Prove findings with severity, file:line, exact command/input/probe, observed vs expected, impact | condensed | CLAUDE.md | 0.96 |  |
| 211 | CLAUDE.md: (3) Only real P0-P2 defects block, and only when the reviewer names the concrete wrong result; | verbatim | CLAUDE.md | 1.00 |  |
| 212 | CLAUDE.md: P3 never fails an attempt. | verbatim | CLAUDE.md | 1.00 |  |
| 213 | CLAUDE.md: The implementer fixes the full deduplicated list in one attempt (PM procedure: tasks/PM_WORKFLOW_RUL | condensed | CLAUDE.md | 0.75 |  |
| 214 | CLAUDE.md: (4) Re-review only the delta: each listed finding fixed, no regression in the changed lines. | verbatim | CLAUDE.md | 1.00 |  |
| 215 | CLAUDE.md: An unchanged-code miss from first review fails only if P0/P1 (record as review miss); otherwise resi | condensed | CLAUDE.md | 0.97 |  |
| 216 | CLAUDE.md: Misses never count against the implementer or consume an attempt unless it fails for another reason. | condensed | CLAUDE.md | 0.75 |  |
| 217 | CLAUDE.md: **Bug-class discipline (130):** high-risk work gets a pre-mortem before code: a fresh other-family a | verbatim | CLAUDE.md | 1.00 |  |
| 218 | CLAUDE.md: Findings name bug class/root cause and sibling forms probed; the implementer fixes the class and rec | verbatim | CLAUDE.md | 1.00 |  |
| 219 | CLAUDE.md: Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`h | verbatim | CLAUDE.md | 1.00 |  |
| 220 | CLAUDE.md: At most two review rounds per attempt chain; remaining issues are accepted only if proven fail-close | manual | PM_WORKFLOW_RULES.md | 0.54 | CLAUDE.md keeps 'At most two review rounds per attempt chain'; the residual-acceptance clause lives in tasks/PM_WORKFLOW_RULES.md line 9 (Bug-class discipline) |
| 221 | CLAUDE.md: Wrong-authorization/data-loss defects always block. | verbatim | CLAUDE.md | 1.00 |  |
| 222 | CLAUDE.md: **Lean delivery (113):** the implementer self-reviews its diff against every dimension, acceptance c | manual | CLAUDE.md | 0.59 | CLAUDE.md section 13 Lean delivery: 'the implementer self-reviews its diff (section 5)', where section 5 lists the dimensions (self-review bullet) |
| 223 | CLAUDE.md: **Docs once, at acceptance:** intermediate attempts record changes only in their task file; the acce | condensed | CLAUDE.md | 0.78 |  |
| 224 | CLAUDE.md: Code comments stay correct in every attempt; no attempt leaves a document that contradicts the code. | verbatim | CLAUDE.md | 1.00 |  |
| 225 | CLAUDE.md: **One-page handoffs** give result, checks, audit summary, `not_run` and four labels; the task file h | verbatim | CLAUDE.md | 1.00 |  |
| 226 | CLAUDE.md: **Implementation starts only after an explicit user command.** Requested discovery, research and doc | verbatim | CLAUDE.md | 1.00 |  |
| 227 | AGENT_BRIEF_FOOTER.md: Agent brief footer (append verbatim to every brief; decision 183) | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 228 | AGENT_BRIEF_FOOTER.md: Breaking a rule fails the handoff. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 229 | AGENT_BRIEF_FOOTER.md: **Environment:** project `.venv` only; | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 230 | AGENT_BRIEF_FOOTER.md: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 231 | AGENT_BRIEF_FOOTER.md: `PYTHONPATH` and `pytest -o pythonpath` = worktree `src` (forward slashes); assert `image_correction | condensed | AGENT_BRIEF_FOOTER.md | 0.96 |  |
| 232 | AGENT_BRIEF_FOOTER.md: No installs, GPU, model loading, downloads, provider or network calls unless the brief allows. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 233 | AGENT_BRIEF_FOOTER.md: **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (t | condensed | AGENT_BRIEF_FOOTER.md | 0.98 |  |
| 234 | AGENT_BRIEF_FOOTER.md: **No assumptions.** Verify library behaviour, defaults and file claims against installed source or a | condensed | AGENT_BRIEF_FOOTER.md | 0.98 |  |
| 235 | AGENT_BRIEF_FOOTER.md: Ambiguous semantics, permissions or model identity: stop, ask. | condensed | AGENT_BRIEF_FOOTER.md | 0.93 |  |
| 236 | AGENT_BRIEF_FOOTER.md: **Report truthfully:** quote exact `ruff format --check` output; list unrun tests/mutants as `not_ru | condensed | AGENT_BRIEF_FOOTER.md | 0.94 |  |
| 237 | AGENT_BRIEF_FOOTER.md: **Mutants and probes** run on a scratch copy, never in place; copy only `src`, `tests`, `prompts`, ` | condensed | AGENT_BRIEF_FOOTER.md | 0.93 |  |
| 238 | AGENT_BRIEF_FOOTER.md: **Faulthandler:** in subprocess/multi-process tests use only `-X faulthandler` / `faulthandler.enabl | condensed | AGENT_BRIEF_FOOTER.md | 0.92 |  |
| 239 | AGENT_BRIEF_FOOTER.md: **Never** use pytest `faulthandler_timeout`, `faulthandler.dump_traceback_later` or any repeating fa | condensed | AGENT_BRIEF_FOOTER.md | 0.88 |  |
| 240 | AGENT_BRIEF_FOOTER.md: Bound hangs with test timeouts; diagnose and report a crash or hang, never retry it away. | condensed | AGENT_BRIEF_FOOTER.md | 0.89 |  |
| 241 | AGENT_BRIEF_FOOTER.md: **Leave nothing running:** stop every server, worker, runner and background command you started. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 242 | AGENT_BRIEF_FOOTER.md: **Clean up** scratch before handoff, keeping small cited reports; never recurse through links/juncti | condensed | AGENT_BRIEF_FOOTER.md | 0.91 |  |
| 243 | AGENT_BRIEF_FOOTER.md: **Configuration:** no hardcoded deployment/user choice; each new or changed setting is validated, in | condensed | AGENT_BRIEF_FOOTER.md | 0.98 |  |
| 244 | AGENT_BRIEF_FOOTER.md: **Test slots (dec. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 245 | AGENT_BRIEF_FOOTER.md: 197):** run every pytest, mutant or probe command through the limiter (absolute paths): `D:/Project_ | condensed | AGENT_BRIEF_FOOTER.md | 0.95 |  |
| 246 | AGENT_BRIEF_FOOTER.md: It allows 4 test commands at once (2 in a GPU job); never bypass it. | condensed | AGENT_BRIEF_FOOTER.md | 0.98 |  |
| 247 | AGENT_BRIEF_FOOTER.md: Codex sandboxes cannot write the lock directory: Codex agents run tests directly, singly, `-n` at mo | manual | CLAUDE.md | 0.38 | Dropped: Codex ended (decision 209), so the Codex sandbox lock-directory sentence has no live reader; old text verbatim in tasks/archive/AGENT_BRIEF_FOOTER-to-20261012.md |
| 248 | AGENT_BRIEF_FOOTER.md: **Economy (dec. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 249 | AGENT_BRIEF_FOOTER.md: 244):** final reply at most about 10 short lines (result, checks, open questions; details in task fi | condensed | AGENT_BRIEF_FOOTER.md | 0.97 |  |
| 250 | AGENT_BRIEF_FOOTER.md: **Process safety:** stop only processes you started, by recorded PID, never by name or command line. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 251 | AGENT_BRIEF_FOOTER.md: **Hooks:** `[ctx-nudge]`: write a short handoff note in your task file soon; | condensed | AGENT_BRIEF_FOOTER.md | 0.91 |  |
| 252 | AGENT_BRIEF_FOOTER.md: `[loop-warning]`: change approach. | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 253 | AGENT_BRIEF_FOOTER.md: **Triggers:** before editor/VLM work read `tasks/EDITOR_VLM_RULES.md`; before worktree, build, CI, c | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 254 | AGENT_BRIEF_FOOTER.md: One-line Gemini form (no double quotes): | verbatim | AGENT_BRIEF_FOOTER.md | 1.00 |  |
| 255 | AGENT_BRIEF_FOOTER.md: Rules: work and read only inside your workspace; no subagents, file explorers or web, URL or network | condensed | AGENT_BRIEF_FOOTER.md | 0.94 |  |
| 256 | PM_POLICY.md: PM Dispatch Policy (models, ladder, review routing, Gemini, Claude-scarce mode) | verbatim | PM_POLICY.md | 1.00 |  |
| 257 | PM_POLICY.md: Release 0.24, 2026-10-11 (budget: `tools/agent-workflow/doc_budgets.json`, decision 263). | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 258 | PM_POLICY.md: Companion of `CLAUDE.md`/`AGENTS.md` section 13; the PM reads it at session start and per assignment | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 259 | PM_POLICY.md: Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). | verbatim | PM_POLICY.md | 1.00 |  |
| 260 | PM_POLICY.md: Old text: [archive/PM_POLICY-to-20261011b.md](archive/PM_POLICY-to-20261011b.md). | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 261 | PM_POLICY.md: Models and the implementation ladder (decisions 101, 128, 134) | verbatim | PM_POLICY.md | 1.00 |  |
| 262 | PM_POLICY.md: \| Family \| Models \| | verbatim | PM_POLICY.md | 1.00 |  |
| 263 | PM_POLICY.md: \| Claude \| Haiku 5.5 (`claude-haiku-5-5`, agent `haiku-implementer-medium`; decision 171), Sonnet 5. | verbatim | PM_POLICY.md | 1.00 |  |
| 264 | PM_POLICY.md: \| Codex \| GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astra`) \| | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 265 | PM_POLICY.md: \| Gemini (Antigravity `agy`) \| Gemini 3.8 Flash high (`gemini-3.8-flash-high`) \| | verbatim | PM_POLICY.md | 1.00 |  |
| 266 | PM_POLICY.md: \| Tier \| Starting difficulty \| With Codex (ended, 209) \| Claude only \| | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 267 | PM_POLICY.md: \| 1 \| Easy or medium \| Luna, Gemini or Haiku 5.5 (171), at most 2 attempts in total \| Not used; star | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 268 | PM_POLICY.md: \| 2 \| Medium or moderately hard, or tier 1 failed \| Sol 6.1 first, then Gemini (not high-risk) or So | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 269 | PM_POLICY.md: 168) \| Sonnet 5.5, at most 3 attempts \| | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 270 | PM_POLICY.md: \| 3 \| Hard, or tier 2 failed \| Opus 5.5, at most 4 attempts \| Opus 5.5, at most 4 attempts \| | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 271 | PM_POLICY.md: \| 4 \| Only after tier 3 failed (costly) \| Astra, at most 3 attempts, and Fable, at most 2 (128) \| Fa | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 272 | PM_POLICY.md: "Claude only" applies: Codex ended (209); implementers by difficulty per 233. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 273 | PM_POLICY.md: Escalate only after the attempt budget is used or a blocker is recorded; difficulty alone never skip | verbatim | PM_POLICY.md | 1.00 |  |
| 274 | PM_POLICY.md: After tier 4 the task is `BLOCKED` and returns to the user. | verbatim | PM_POLICY.md | 1.00 |  |
| 275 | PM_POLICY.md: Spent attempts count. | verbatim | PM_POLICY.md | 1.00 |  |
| 276 | PM_POLICY.md: **Who goes first:** tier 2 starts with Sol 6.1 (usage balance; the Codex sandbox denies `.secrets`), | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 277 | PM_POLICY.md: Gemini (134) shares the Luna slot in tier 1 and may take the Sol slot in tier 2, only on work that i | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 278 | PM_POLICY.md: Haiku 5.5 (171) shares the tier-1 slot: implementation only, never high-risk, never a reviewer. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 279 | PM_POLICY.md: The PM alternates Gemini with Luna or Sol for usage balance. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 280 | PM_POLICY.md: Tier 4: Astra first for code, web or execution work, Fable for reasoning or design; the first uses i | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 281 | PM_POLICY.md: **Effort and skills:** the lowest effort that can credibly meet the gate, raised on evidence. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 282 | PM_POLICY.md: Each Claude Code task uses a checked-in `.claude/agents/*.md` definition fixing `model` ID, `effort` | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 283 | PM_POLICY.md: Preload `config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-report` for e | verbatim | PM_POLICY.md | 1.00 |  |
| 284 | PM_POLICY.md: Web fetches may summarize: quote upstream source only from a raw file read. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 285 | PM_POLICY.md: Historical records keep the model names that ran; earlier GPT-5.6 and GPT-6 Luna evaluation artifact | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 286 | PM_POLICY.md: Model or effort preference never replaces economical delegation, decomposition, verification or revi | verbatim | PM_POLICY.md | 1.00 |  |
| 287 | PM_POLICY.md: Claude Code CLI workers (decision 232, 2026-10-10; how every Claude task runs) | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 288 | PM_POLICY.md: User words: "giờ dùng hoàn toàn claude code CIL nha"; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 289 | PM_POLICY.md: "set theo độ khó của task nha linh hoạt giữa các mức effort ko fix cứng". | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 290 | PM_POLICY.md: **Mechanism:** every Claude implementer, reviewer, scout or checker is a persistent background Claud | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 291 | PM_POLICY.md: The PM talks to a worker turn by turn; the Agent tool is not used for Claude workers. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 292 | PM_POLICY.md: **Locked by the launcher:** no Agent, Task or Workflow tools; no MCP servers; deny rules for `.secre | verbatim | PM_POLICY.md | 1.00 |  |
| 293 | PM_POLICY.md: Never `--dangerously-skip-permissions` or `bypassPermissions`. | verbatim | PM_POLICY.md | 1.00 |  |
| 294 | PM_POLICY.md: **Effort by difficulty, per task, changeable per turn:** `low` scouts, checkers, docs-only edits; | verbatim | PM_POLICY.md | 1.00 |  |
| 295 | PM_POLICY.md: `medium` pattern-following implementation and ordinary reviews; | verbatim | PM_POLICY.md | 1.00 |  |
| 296 | PM_POLICY.md: `high` high-risk work and reviews; | verbatim | PM_POLICY.md | 1.00 |  |
| 297 | PM_POLICY.md: `xhigh` redesign after a failed attempt, a recurring bug class, or tier-3 Opus work; | verbatim | PM_POLICY.md | 1.00 |  |
| 298 | PM_POLICY.md: `max` tier-4 only. | verbatim | PM_POLICY.md | 1.00 |  |
| 299 | PM_POLICY.md: **Cache reuse (1-hour prompt cache; data in CLAUDE_CLI_SUBAGENTS.md section 3):** a resumed turn is  | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 300 | PM_POLICY.md: Send an idle worker its next message within the hour (fix rounds, delta re-reviews, follow-ups, the  | verbatim | PM_POLICY.md | 1.00 |  |
| 301 | PM_POLICY.md: An implementer session never reviews its own change; reviewer sessions stay separate. | verbatim | PM_POLICY.md | 1.00 |  |
| 302 | PM_POLICY.md: Retire a session when the next task is unrelated or after 60 idle minutes, never mid-task to save co | verbatim | PM_POLICY.md | 1.00 |  |
| 303 | PM_POLICY.md: Workers auto-compact near 200K after a nudge at about 170K (251; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 304 | PM_POLICY.md: 150K trial per 252). | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 305 | PM_POLICY.md: **Slots:** at most 4 busy CLI workers plus 1 Gemini job (233); a limit, not a target (user rule, sai | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 306 | PM_POLICY.md: Economy and quality outrank throughput. | verbatim | PM_POLICY.md | 1.00 |  |
| 307 | PM_POLICY.md: **Implementer by difficulty (233, supersedes the Sonnet-first rule of 213 for new tasks):** easy or  | verbatim | PM_POLICY.md | 1.00 |  |
| 308 | PM_POLICY.md: Opus failing repeatedly (attempt budget or recurring bug class) Fable 5.1. | verbatim | PM_POLICY.md | 1.00 |  |
| 309 | PM_POLICY.md: Fable is also the PM's advisor, one consultation per hard decision. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 310 | PM_POLICY.md: Gemini (agy) may implement or review where it fits. | verbatim | PM_POLICY.md | 1.00 |  |
| 311 | PM_POLICY.md: A reviewer is never weaker than the implementer; | verbatim | PM_POLICY.md | 1.00 |  |
| 312 | PM_POLICY.md: Haiku never reviews. | verbatim | PM_POLICY.md | 1.00 |  |
| 313 | PM_POLICY.md: **Edge-case scout before every implementation:** see the hazard pipeline below (Haiku at `low` effor | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 314 | PM_POLICY.md: **Keep reusable caches:** keep CLI sessions, agy conversations and workspaces until the task chain i | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 315 | PM_POLICY.md: **agy context and cache:** continue an agy conversation only within about 20 minutes and under 400K  | verbatim | PM_POLICY.md | 1.00 |  |
| 316 | PM_POLICY.md: Measurements: CLAUDE_CLI_SUBAGENTS.md section 3. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 317 | PM_POLICY.md: The supervisor is armed with `-MaxMinutes 50` or less so the PM's cache never lapses during long job | verbatim | PM_POLICY.md | 1.00 |  |
| 318 | PM_POLICY.md: **Tools:** the normal subagent set plus read-only Context7, Hugging Face and Claude Docs connectors; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 319 | PM_POLICY.md: Workflow tools and guard hooks (decision 249, 2026-10-10) | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 320 | PM_POLICY.md: Tooling in `tools/agent-workflow/`: [README](../tools/agent-workflow/README.md) (usage, flags, rollb | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 321 | PM_POLICY.md: [CLAUDE_CLI_SUBAGENTS.md](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) (CLI subagents, cache, us | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 322 | PM_POLICY.md: `cli_worker.py start` enables the hooks by default (`--process-guard on`, `--ctx-nudge 120000,150000 | verbatim | PM_POLICY.md | 1.00 |  |
| 323 | PM_POLICY.md: `off` needs a recorded reason. | verbatim | PM_POLICY.md | 1.00 |  |
| 324 | PM_POLICY.md: A guard is a safety net, not a sandbox. | verbatim | PM_POLICY.md | 1.00 |  |
| 325 | PM_POLICY.md: Compare workflow changes with `workflow_metrics.py` (baseline: the last 10 workers before the guard) | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 326 | PM_POLICY.md: `--mcp minimal` is opt-in. | verbatim | PM_POLICY.md | 1.00 |  |
| 327 | PM_POLICY.md: Sonnet-first mode (decision 213, 2026-10-09) | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 328 | PM_POLICY.md: The PM front-loads hazards so cheaper models are reliable. | verbatim | PM_POLICY.md | 1.00 |  |
| 329 | PM_POLICY.md: Slots and implementer choice: CLI-worker section (232, 233); | verbatim | PM_POLICY.md | 1.00 |  |
| 330 | PM_POLICY.md: Opus 5.5 earlier on a P0/P1 finding or a bug class recurring in attempt 2. | verbatim | PM_POLICY.md | 1.00 |  |
| 331 | PM_POLICY.md: **Hazard pipeline per task:** (1) a Haiku scout (or Gemini) writes a facts-only hazard map (callers, | verbatim | PM_POLICY.md | 1.00 |  |
| 332 | PM_POLICY.md: (2) the PM writes the brief with a "Hazards" section from the map and the Gemini pre-mortem, one bug | verbatim | PM_POLICY.md | 1.00 |  |
| 333 | PM_POLICY.md: (3) Sonnet implements and self-checks; | verbatim | PM_POLICY.md | 1.00 |  |
| 334 | PM_POLICY.md: (4) a Haiku checker runs `.tmp/pm-scripts/haiku-checker-template.md` (audit rows, literal classes, f | verbatim | PM_POLICY.md | 1.00 |  |
| 335 | PM_POLICY.md: **Reviews:** high-risk work gets a fresh `sonnet-qa-high` plus Gemini; | verbatim | PM_POLICY.md | 1.00 |  |
| 336 | PM_POLICY.md: Opus 5.5 (`opus-qa-high`) only when the two disagree on a P0-P2, on a P0/P1, and once on the R3 batc | verbatim | PM_POLICY.md | 1.00 |  |
| 337 | PM_POLICY.md: Ordinary work: one fresh reviewer (Gemini or `sonnet-qa-high`). | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 338 | PM_POLICY.md: Re-reviews are delta-only. | verbatim | PM_POLICY.md | 1.00 |  |
| 339 | PM_POLICY.md: Independent review routing, quota and PM economy | verbatim | PM_POLICY.md | 1.00 |  |
| 340 | PM_POLICY.md: Superseded modes and review tables: [archive/PM_POLICY-superseded-modes-to-20261011.md](archive/PM_P | verbatim | PM_POLICY.md | 1.00 |  |
| 341 | PM_POLICY.md: Fresh agents that did not write a change review it; a reviewer is never weaker than the implementer  | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 342 | PM_POLICY.md: High-risk means security, evidence binding, authorization, GPU or process lifecycle, architecture. | verbatim | PM_POLICY.md | 1.00 |  |
| 343 | PM_POLICY.md: Two reviewers only for high-risk work (first review, P0-P2 fixes, final integration candidate); othe | verbatim | PM_POLICY.md | 1.00 |  |
| 344 | PM_POLICY.md: Astra or Fable review only when truly necessary on a critical change. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 345 | PM_POLICY.md: **Quota:** before large batches check Codex (`rate_limits` in the newest rollout) and Gemini (job st | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 346 | PM_POLICY.md: On every wake check the Claude plan (`get_usage`) and pace workers and effort to it. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 347 | PM_POLICY.md: **Reviewer out of quota (243):** one fresh Claude reviewer (never weaker than the implementer) suffi | verbatim | PM_POLICY.md | 1.00 |  |
| 348 | PM_POLICY.md: When quota returns, run the Gemini or Codex review as a supplementary check; a finding it proves bec | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 349 | PM_POLICY.md: **PM economy:** the supervisor script does mechanical work (results, logs, scratch cleanup); the PM  | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 350 | PM_POLICY.md: Sol drafts the deduplicated triage list and the PM approves it. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 351 | PM_POLICY.md: Gemini through Antigravity `agy` (decisions 133, 134) | verbatim | PM_POLICY.md | 1.00 |  |
| 352 | PM_POLICY.md: Gemini writes pre-mortem attack catalogues and adds a high-risk review (133); it implements easy and | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 353 | PM_POLICY.md: Default `gemini-3.8-flash-high`. | verbatim | PM_POLICY.md | 1.00 |  |
| 354 | PM_POLICY.md: **Implementation runs only as the restricted Windows account `agy-runner`** (user-owned; no `.secret | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 355 | PM_POLICY.md: The PM writes `.tmp/agy-jobs/job.json` and a prompt file, starts the `AgyRunner` scheduled task; | verbatim | PM_POLICY.md | 1.00 |  |
| 356 | PM_POLICY.md: Gemini works in `.tmp/agy-work/<workspace>` and results land in `.tmp/agy-work/_results/`. | verbatim | PM_POLICY.md | 1.00 |  |
| 357 | PM_POLICY.md: The PM never handles or changes the account and copies a result into a worktree only after the requi | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 358 | PM_POLICY.md: See [N053](../docs/note/N053-agy-runner-restricted-account.md) and `scripts/agy-runner/`. | verbatim | PM_POLICY.md | 1.00 |  |
| 359 | PM_POLICY.md: **Review-only runs under the user account:** `agy -p` headless with `--output-format json`, a `--pri | verbatim | PM_POLICY.md | 1.00 |  |
| 360 | PM_POLICY.md: **Never pass `--dangerously-skip-permissions`** (even with `--sandbox` it wrote and read outside the | verbatim | PM_POLICY.md | 1.00 |  |
| 361 | PM_POLICY.md: **Workspace:** a PM-built `.tmp/` snapshot of the brief, diff and relevant files, never `.secrets/`; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 362 | PM_POLICY.md: **Concurrency (197, 233):** worker slots: see Slots above (233; the 8-agent cap of 197 is looser); a | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 363 | PM_POLICY.md: Claude-scarce mode (decision 135; while the user reports low Claude quota) | verbatim | PM_POLICY.md | 1.00 |  |
| 364 | PM_POLICY.md: No Claude implementation; | verbatim | PM_POLICY.md | 1.00 |  |
| 365 | PM_POLICY.md: Claude usage is reserved for the PM, subagents only if truly necessary. | verbatim | PM_POLICY.md | 1.00 |  |
| 366 | PM_POLICY.md: Ordinary: Gemini reviews Codex work, Sol 6.1 reviews Gemini work. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 367 | PM_POLICY.md: High-risk: fresh Sol 6.1 plus Gemini, Opus 5.5 once on the final integration candidate. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 368 | PM_POLICY.md: A task bound for a Claude rung moves to the next Codex rung; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 369 | PM_POLICY.md: Fable stays unused. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 370 | PM_POLICY.md: When the PM's quota runs low it writes a full resume point in `tasks/STATUS.md` and stops, never han | verbatim | PM_POLICY.md | 1.00 |  |
| 371 | PM_POLICY.md: Running Claude agents finish their current task. | verbatim | PM_POLICY.md | 1.00 |  |
| 372 | PM_POLICY.md: Ends when the user says the quota has reset. | verbatim | PM_POLICY.md | 1.00 |  |
| 373 | PM_POLICY.md: Advisory consultation | verbatim | PM_POLICY.md | 1.00 |  |
| 374 | PM_POLICY.md: Once per hard-to-reverse high-impact decision (architecture, security, evidence, contract break), an | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 375 | PM_POLICY.md: The answer is advisory, never a user decision. | verbatim | PM_POLICY.md | 1.00 |  |
| 376 | PM_POLICY.md: Self-checks against recurring violations (decision 183, 2026-10-08) | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 377 | PM_POLICY.md: Apply to every turn and brief; lesson entry 2026-10-08 in [LESSONS_LEARNED.md](LESSONS_LEARNED.md). | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 378 | PM_POLICY.md: PM, before every user-facing reply: | verbatim | PM_POLICY.md | 1.00 |  |
| 379 | PM_POLICY.md: **Verify, never assume.** Before telling the user something is missing, pending or theirs to do, che | verbatim | PM_POLICY.md | 1.00 |  |
| 380 | PM_POLICY.md: Mark unverified statements as assumptions. | verbatim | PM_POLICY.md | 1.00 |  |
| 381 | PM_POLICY.md: **End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when unchanged | verbatim | PM_POLICY.md | 1.00 |  |
| 382 | PM_POLICY.md: **No unbounded background commands:** background shells run only commands with their own bound; | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 383 | PM_POLICY.md: Codex `cancel` and `status` run in the foreground with a short timeout. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 384 | PM_POLICY.md: On every wake, list background shells and orphan agent processes and stop what has no owner. | verbatim | PM_POLICY.md | 1.00 |  |
| 385 | PM_POLICY.md: **A native crash, error dialog or hang is a finding:** identify the process from its command line, k | verbatim | PM_POLICY.md | 1.00 |  |
| 386 | PM_POLICY.md: **Read results, not summaries:** accept a claim only after reading the handoff and `git status` and  | verbatim | PM_POLICY.md | 1.00 |  |
| 387 | PM_POLICY.md: **Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder says. | verbatim | PM_POLICY.md | 1.00 |  |
| 388 | PM_POLICY.md: **Requirements register (2026-10-09, after the PM narrowed decision 188a):** before every brief, spe | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 389 | PM_POLICY.md: Never narrow, defer or make optional a requirement on PM initiative; qualification may delay adverti | verbatim | PM_POLICY.md | 1.00 |  |
| 390 | PM_POLICY.md: Every new user decision updates the register in the same change set as DECISIONS_INDEX. | verbatim | PM_POLICY.md | 1.00 |  |
| 391 | PM_POLICY.md: Correct narrowing in agent specs and pre-mortems in the brief; conflicting decisions go to the user. | verbatim | PM_POLICY.md | 1.00 |  |
| 392 | PM_POLICY.md: Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); a brief w | verbatim | PM_POLICY.md | 1.00 |  |
| 393 | PM_POLICY.md: Gemini prompts are one line, no double quotes (agy), ending with the footer's one-line form. | verbatim | archive/PM_POLICY-to-20261012.md (Codex ladder) | 1.00 |  |
| 394 | PM_POLICY.md: Agents never run `set-pin` or approve knowledge records (decision 267): [docs/agent-workflow.md](../ | verbatim | PM_POLICY.md | 1.00 |  |

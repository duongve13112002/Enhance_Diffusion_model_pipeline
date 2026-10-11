# R3-DOCS-LEAN2 rules map (generated)

Every sentence of the pre-edit CLAUDE.md, AGENT_BRIEF_FOOTER.md and PM_POLICY.md (git HEAD) mapped by script to the closest sentence in the live or moved files. Class: `verbatim` (sentence kept as-is), `condensed` (similarity >= 0.6, reworded), `manual` (similarity < 0.6: reviewed by hand, see the exceptions list in [R3_DOCS_LEAN2_TASK.md](../R3_DOCS_LEAN2_TASK.md)). Full pre-edit text: the `*-to-2026101*` files in this directory.

| # | before (file, sentence start) | class | after (file) | match |
|---|---|---|---|---|
| 1 | CLAUDE.md: # Agent Working Rules and Project Mission | verbatim | CLAUDE.md | 1.0 |
| 2 | CLAUDE.md: Documentation release: | verbatim | CLAUDE.md | 1.0 |
| 3 | CLAUDE.md: AGENTS.md and CLAUDE.md are complete, byte-identical copies (neither points to the other); | verbatim | CLAUDE.md | 1.0 |
| 4 | CLAUDE.md: Apply parent-workspace instructions, reconciling and never overwriting another repository' | condensed | CLAUDE.md | 0.97 |
| 5 | CLAUDE.md: Keep sections 1-13 numbered. | verbatim | CLAUDE.md | 1.0 |
| 6 | CLAUDE.md: Decision provenance is in [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); | condensed | CLAUDE.md | 0.8 |
| 7 | CLAUDE.md: “(decision N)” identifies a rule's source. | condensed | CLAUDE.md | 0.89 |
| 8 | CLAUDE.md: ## Non-negotiable gates | verbatim | CLAUDE.md | 1.0 |
| 9 | CLAUDE.md: Before any runtime edit:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.m | verbatim | CLAUDE.md | 1.0 |
| 10 | CLAUDE.md: Before completion:** give the row-by-row `Configuration audit` and its tests. | verbatim | CLAUDE.md | 1.0 |
| 11 | CLAUDE.md: A missing row, ignored setting, hidden material default or unclassified literal fails the  | verbatim | CLAUDE.md | 1.0 |
| 12 | CLAUDE.md: With the user: the conversation's language. | verbatim | CLAUDE.md | 1.0 |
| 13 | CLAUDE.md: Everything else is English: documents, notes, code, identifiers, comments, docstrings, con | verbatim | CLAUDE.md | 1.0 |
| 14 | CLAUDE.md: Other languages only where the task needs them (user prompt, multilingual fixture, exact q | condensed | CLAUDE.md | 0.93 |
| 15 | CLAUDE.md: Understand before changing | verbatim | CLAUDE.md | 1.0 |
| 16 | CLAUDE.md: Analyse behaviour, inputs/outputs, constraints, acceptance criteria, risks and missing inf | condensed | CLAUDE.md | 0.91 |
| 17 | CLAUDE.md: Ask before implementing behaviour that depends on ambiguity; never silently guess product  | verbatim | CLAUDE.md | 1.0 |
| 18 | CLAUDE.md: While waiting, do only independent, clear work. | verbatim | CLAUDE.md | 1.0 |
| 19 | CLAUDE.md: User away: never block on a question** (no blocking ask tool). | verbatim | CLAUDE.md | 1.0 |
| 20 | CLAUDE.md: Take the conservative, reversible choice, log it in `tasks/STATUS.md` as "PM decision pend | condensed | CLAUDE.md | 0.94 |
| 21 | CLAUDE.md: Research official docs, model cards, library source and papers; distinguish documented beh | condensed | CLAUDE.md | 0.96 |
| 22 | CLAUDE.md: Record findings in [docs/note/](docs/note/README.md) and update its index (purpose, usage, | condensed | CLAUDE.md | 0.95 |
| 23 | CLAUDE.md: Inspect, then plan | verbatim | CLAUDE.md | 1.0 |
| 24 | CLAUDE.md: Before changing, read relevant code, callers, tests, configuration, manifests and docs. | verbatim | CLAUDE.md | 1.0 |
| 25 | CLAUDE.md: Never invent modules or claim to have read missing files; in documentation-only repositori | condensed | CLAUDE.md | 0.62 |
| 26 | CLAUDE.md: Detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md) (modules, in | condensed | CLAUDE.md | 0.76 |
| 27 | CLAUDE.md: Research gate** (decision, 2026-10-06): every brief has `Research required before code` (q | verbatim | CLAUDE.md | 1.0 |
| 28 | CLAUDE.md: Reuse existing notes. | verbatim | CLAUDE.md | 1.0 |
| 29 | CLAUDE.md: A missing table fails the handoff; reviewers check it first. | condensed | CLAUDE.md | 0.72 |
| 30 | CLAUDE.md: Verify every external function or class in the selected version (existence, arguments, ret | condensed | CLAUDE.md | 0.98 |
| 31 | CLAUDE.md: Never invent parameters, copy incompatible examples, or label an untested configuration as | condensed | CLAUDE.md | 0.98 |
| 32 | CLAUDE.md: Python environment and platforms | verbatim | CLAUDE.md | 1.0 |
| 33 | CLAUDE.md: Use the project `.venv` (confirm interpreter and pip); install only there via `python -m p | verbatim | CLAUDE.md | 1.0 |
| 34 | CLAUDE.md: Never use system/global Python, user-site or another project's packages. | verbatim | CLAUDE.md | 1.0 |
| 35 | CLAUDE.md: If the environment cannot be created, report the blocker. | verbatim | CLAUDE.md | 1.0 |
| 36 | CLAUDE.md: Worktrees** reuse the canonical `.venv` read-only and own source, temp files and caches. | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 37 | CLAUDE.md: Disable user-site packages and dependency bytecode; assert `image_correction` import origi | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 38 | CLAUDE.md: Only the PM coordinates approved dependency changes; resolve proven conflicts in an approv | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 39 | CLAUDE.md: Builds:** keep downloads/build caches, temp trees, isolation environments, wheelhouses, wh | manual | CLAUDE.md | 0.59 |
| 40 | CLAUDE.md: First configure and verify package-manager, build-tool and subprocess cache/temp/output se | condensed | PLATFORM_GPU_RULES.md | 0.63 |
| 41 | CLAUDE.md: Keep CPU and GPU dependency profiles separate; record tested versions and driver details;  | verbatim | CLAUDE.md | 1.0 |
| 42 | CLAUDE.md: Windows and Linux are supported.** Keep contracts/protocols platform-neutral; adapt venv e | condensed | CLAUDE.md | 0.96 |
| 43 | CLAUDE.md: Shared logic must not embed OS-specific separators, shell syntax, suffixes, signals or tem | condensed | CLAUDE.md | 0.93 |
| 44 | CLAUDE.md: Native artifacts/locks may vary by OS, architecture and accelerator; manifests identify th | condensed | CLAUDE.md | 0.98 |
| 45 | CLAUDE.md: CI:** Ubuntu on every code push and pull request (limit 120 min, decisions 159, 261); | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 46 | CLAUDE.md: Windows plus Ubuntu by manual dispatch when a feature completes and before a release (deci | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 47 | CLAUDE.md: Report OS- or hardware-specific live tests separately; mark them `not_run` on unavailable  | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 48 | CLAUDE.md: Complete, configurable behaviour | verbatim | CLAUDE.md | 1.0 |
| 49 | CLAUDE.md: Production quality means readable typed Python, explicit contracts, validated inputs, usef | condensed | CLAUDE.md | 0.9 |
| 50 | CLAUDE.md: No hardcoded deployment/user choices.** Validated, documented configuration covers models, | verbatim | CLAUDE.md | 1.0 |
| 51 | CLAUDE.md: Stable protocol constants, explicit safety invariants and documented defaults are allowed; | condensed | CLAUDE.md | 0.97 |
| 52 | CLAUDE.md: Configuration audit gate.** For every new or changed service or backend, inventory: model  | verbatim | CLAUDE.md | 1.0 |
| 53 | CLAUDE.md: Each user value needs validated config, an example/profile and a non-default override test | verbatim | CLAUDE.md | 1.0 |
| 54 | CLAUDE.md: Material cost/resource/quality/deployment defaults belong in config, not hidden source def | condensed | CLAUDE.md | 0.96 |
| 55 | CLAUDE.md: Allowed literals:** named wire or schema constants, immutable approved artifact identity,  | verbatim | CLAUDE.md | 1.0 |
| 56 | CLAUDE.md: Never disguise a deployment choice as a safety invariant, infer a model from a filename, o | verbatim | CLAUDE.md | 1.0 |
| 57 | CLAUDE.md: Before handoff classify every retained literal in the changed path as exactly one of `conf | verbatim | CLAUDE.md | 1.0 |
| 58 | CLAUDE.md: Blocking evidence:** the gate's Configuration impact (`None` needs a concrete reason) and  | verbatim | CLAUDE.md | 1.0 |
| 59 | CLAUDE.md: A failed row returns the task. | verbatim | CLAUDE.md | 1.0 |
| 60 | CLAUDE.md: PM copies impact to dependent assignments and records open findings in `tasks/STATUS.md`. | verbatim | CLAUDE.md | 1.0 |
| 61 | CLAUDE.md: No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behavio | verbatim | CLAUDE.md | 1.0 |
| 62 | CLAUDE.md: Report missing information, unsupported capabilities and unfinished work truthfully. | verbatim | CLAUDE.md | 1.0 |
| 63 | CLAUDE.md: Test doubles only in labelled tests. | verbatim | CLAUDE.md | 1.0 |
| 64 | CLAUDE.md: Comments: concise English on intent, constraints, tradeoffs; no decorative separators; kee | condensed | CLAUDE.md | 0.86 |
| 65 | CLAUDE.md: Self-review correctness, API use, edge cases, configuration, security, tests and docs befo | verbatim | CLAUDE.md | 1.0 |
| 66 | CLAUDE.md: Artifacts, storage and secrets | verbatim | CLAUDE.md | 1.0 |
| 67 | CLAUDE.md: Everything stays under `<project_root>`:** checkpoints, GGUF files, projectors, tokenizers | verbatim | CLAUDE.md | 1.0 |
| 68 | CLAUDE.md: Use `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output dir | verbatim | CLAUDE.md | 1.0 |
| 69 | CLAUDE.md: Configurable paths are valid only inside the root: validate containment after normalizing  | verbatim | CLAUDE.md | 1.0 |
| 70 | CLAUDE.md: Configure every library and subprocess so it cannot populate global caches or temp directo | verbatim | CLAUDE.md | 1.0 |
| 71 | CLAUDE.md: Model artifacts:** self-hosted services use configured local artifacts first, verifying re | verbatim | CLAUDE.md | 1.0 |
| 72 | CLAUDE.md: Acquire only from the pinned source when download/network/credential/license/storage polic | verbatim | CLAUDE.md | 1.0 |
| 73 | CLAUDE.md: Fail with setup error; never substitute model/source/quantization/path/cache. | condensed | CLAUDE.md | 0.99 |
| 74 | CLAUDE.md: External services use only versioned network protocols/endpoints, never shared filesystems | verbatim | CLAUDE.md | 1.0 |
| 75 | CLAUDE.md: Hosted Gemini has no checkpoint; keep request artifacts in-project. | verbatim | CLAUDE.md | 1.0 |
| 76 | CLAUDE.md: Inspect, never install/modify, drivers and external runtimes. | verbatim | CLAUDE.md | 1.0 |
| 77 | CLAUDE.md: Keep weights, caches, temp files, credentials and private images out of Git ([docs/model-s | condensed | CLAUDE.md | 0.98 |
| 78 | CLAUDE.md: Delete temp files as soon as done** (decision 109). | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 79 | CLAUDE.md: Before handoff each agent removes its own `.tmp/` trees (pytest basetemps, mutant and copi | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 80 | CLAUDE.md: After an integration is pushed and CI is green, the PM removes the integrated worktree and | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 81 | CLAUDE.md: Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers or a tree a runni | condensed | PLATFORM_GPU_RULES.md | 0.93 |
| 82 | CLAUDE.md: Report space reclaimed and anything left. | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 83 | CLAUDE.md: Secrets:** credentials live only in ignored `.secrets/`. | verbatim | CLAUDE.md | 1.0 |
| 84 | CLAUDE.md: Agents/shell/review tools never inspect or expose them; this does not prohibit authorized  | verbatim | CLAUDE.md | 1.0 |
| 85 | CLAUDE.md: Only project Python loads a credential at runtime, passing it straight to the SDK without  | verbatim | CLAUDE.md | 1.0 |
| 86 | CLAUDE.md: Tests use owned dummies; loopback smoke uses generated dummies, never relocated/real crede | verbatim | CLAUDE.md | 1.0 |
| 87 | CLAUDE.md: Test all implemented behaviour. | condensed | CLAUDE.md | 0.76 |
| 88 | CLAUDE.md: Default to CPU: treat the agent environment as CPU-only unless hardware is detected and au | condensed | CLAUDE.md | 0.91 |
| 89 | CLAUDE.md: Default suite: bounded CPU unit/contract/configuration/geometry/state/failure tests, tiny  | condensed | CLAUDE.md | 0.71 |
| 90 | CLAUDE.md: Targeted mutation testing** (decision 110): implementer mutates only changed lines and fix | condensed | CLAUDE.md | 0.99 |
| 91 | CLAUDE.md: Reviewer samples results and adds at most 3 on riskiest code. | condensed | CLAUDE.md | 0.97 |
| 92 | CLAUDE.md: Each mutant runs focused tests only, no broad replay, at most 2 workers; unused replays ar | condensed | CLAUDE.md | 0.92 |
| 93 | CLAUDE.md: Mutants never replace tracked regression tests. | verbatim | CLAUDE.md | 1.0 |
| 94 | CLAUDE.md: If training is in scope, add a tiny CPU smoke-training test of the real loop; never add tr | verbatim | CLAUDE.md | 1.0 |
| 95 | CLAUDE.md: GPU smoke scripts:** documented simple scripts use real selected implementations on user's | condensed | PLATFORM_GPU_RULES.md | 0.99 |
| 96 | CLAUDE.md: Distinguish unit, mock/contract, replay, CPU/GPU/cloud live, quality review and performanc | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 97 | CLAUDE.md: Compilation or HTTP 200 does not prove a correct edit ([tests/CPU_GPU_TEST_PLAN.md](tests/ | condensed | PLATFORM_GPU_RULES.md | 0.99 |
| 98 | CLAUDE.md: GPU, concurrency and service design | verbatim | CLAUDE.md | 1.0 |
| 99 | CLAUDE.md: Every GPU-capable script supports one or many GPUs without source edits where the workload | verbatim | CLAUDE.md | 1.0 |
| 100 | CLAUDE.md: Independent work (preprocessing, embedding, caching, cross-image segmentation, batch infer | verbatim | CLAUDE.md | 1.0 |
| 101 | CLAUDE.md: Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not g | verbatim | CLAUDE.md | 1.0 |
| 102 | CLAUDE.md: Every service accepts concurrent requests and shows non-sequential execution** (safe overl | condensed | CLAUDE.md | 0.98 |
| 103 | CLAUDE.md: One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to | verbatim | CLAUDE.md | 1.0 |
| 104 | CLAUDE.md: Stay within validated memory, deadlines and backpressure, never create incompatible heavy- | condensed | CLAUDE.md | 0.66 |
| 105 | CLAUDE.md: Test concurrency separately from acceptance. | verbatim | CLAUDE.md | 1.0 |
| 106 | CLAUDE.md: Independent deployment:** each service (correction, VLM, SAM, editor, knowledge, embedding | verbatim | CLAUDE.md | 1.0 |
| 107 | CLAUDE.md: Non-loopback hops use HTTPS and receiver-checked service keys. | verbatim | CLAUDE.md | 1.0 |
| 108 | CLAUDE.md: No shared filesystem and no dependency on another service's process; | verbatim | CLAUDE.md | 1.0 |
| 109 | CLAUDE.md: GPU-sharing services coordinate only through an explicitly configured host-local GPU lease | verbatim | CLAUDE.md | 1.0 |
| 110 | CLAUDE.md: Scaling self-hosted GPU services** (VLM, segmentation, embedding, editing) from 1 to many  | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 111 | CLAUDE.md: A design and test requirement, not a claim that multi-GPU inference was measured. | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 112 | CLAUDE.md: Training, when in scope, uses DDP or FSDP plus DeepSpeed or equivalent sharding when state | condensed | PLATFORM_GPU_RULES.md | 0.91 |
| 113 | CLAUDE.md: Large-model inference uses supported sharding or offload, or reports a clear limit. | verbatim | PLATFORM_GPU_RULES.md | 1.0 |
| 114 | CLAUDE.md: The 8 GB profile uses the same scheduler with one worker; | verbatim | CLAUDE.md | 1.0 |
| 115 | CLAUDE.md: CPU smoke tests exercise scheduling logic without claiming multi-GPU execution ([docs/gpu- | condensed | CLAUDE.md | 0.98 |
| 116 | CLAUDE.md: Lifecycle:** load or start on demand; unload or stop as soon as the owned queue drains (af | verbatim | CLAUDE.md | 1.0 |
| 117 | CLAUDE.md: Release handles, shared and pinned memory, pools and device allocations through the suppor | condensed | CLAUDE.md | 0.98 |
| 118 | CLAUDE.md: Agents stop every server, worker and subprocess they start before handoff. | verbatim | CLAUDE.md | 1.0 |
| 119 | CLAUDE.md: A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an | verbatim | CLAUDE.md | 1.0 |
| 120 | CLAUDE.md: Documentation and decisions | verbatim | CLAUDE.md | 1.0 |
| 121 | CLAUDE.md: Update affected docs with implementation changes: | condensed | CLAUDE.md | 0.93 |
| 122 | CLAUDE.md: README, AGENTS.md/CLAUDE.md, design/setup docs, prompt contracts, examples, dependency man | verbatim | CLAUDE.md | 1.0 |
| 123 | CLAUDE.md: Maintain `requirements.txt` (if code intentionally uses `requirement.txt`, keep or explici | condensed | CLAUDE.md | 0.95 |
| 124 | CLAUDE.md: The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, S | verbatim | CLAUDE.md | 1.0 |
| 125 | CLAUDE.md: Record decisions continuously in [implementation-notes.md](implementation-notes.md): unspe | verbatim | CLAUDE.md | 1.0 |
| 126 | CLAUDE.md: Never describe a proposal as approved or an unrun test as evidence. | condensed | CLAUDE.md | 0.93 |
| 127 | CLAUDE.md: `tasks/STATUS.md` and test reports keep completed, blocked, failed, skipped and not-run wo | verbatim | CLAUDE.md | 1.0 |
| 128 | CLAUDE.md: Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) (digest first) before a task; wh | condensed | CLAUDE.md | 0.99 |
| 129 | CLAUDE.md: Token economy (user rule, decision 165, 2026-10-07).** Every agent keeps CLAUDE.md/AGENTS. | condensed | CLAUDE.md | 0.87 |
| 130 | CLAUDE.md: State each fact once, in the file that owns it, and link to it elsewhere. | manual | CLAUDE.md | 0.56 |
| 131 | CLAUDE.md: No repetition, narrative or history in live files; closed history goes verbatim to [tasks/ | condensed | CLAUDE.md | 0.84 |
| 132 | CLAUDE.md: Prefer short bullets and tables; no filler or decorative text. | condensed | CLAUDE.md | 0.82 |
| 133 | CLAUDE.md: Live-size budgets are in characters** per document in [tools/agent-workflow/doc_budgets.js | condensed | CLAUDE.md | 0.69 |
| 134 | CLAUDE.md: An edit that would exceed a budget condenses or archives verbatim in the same change set. | manual | LESSONS_LEARNED.md | 0.42 |
| 135 | CLAUDE.md: Condensing never drops a rule or still-needed detail; moved content is archived verbatim. | condensed | CLAUDE.md | 0.97 |
| 136 | CLAUDE.md: Project-specific correction requirements | verbatim | CLAUDE.md | 1.0 |
| 137 | CLAUDE.md: Scope:** implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_ | verbatim | CLAUDE.md | 1.0 |
| 138 | CLAUDE.md: FLUX.2 has the same capabilities as Qwen-Image-2.1 (text-to-image, mask, reference and glo | condensed | CLAUDE.md | 0.83 |
| 139 | CLAUDE.md: Active requirements: | condensed | CLAUDE.md | 0.79 |
| 140 | CLAUDE.md: [tasks/REQUIREMENTS.md](tasks/REQUIREMENTS.md), cite its R-IDs in every brief, plan and re | condensed | CLAUDE.md | 0.97 |
| 141 | CLAUDE.md: Optional prompt enhancement by the configured VLM (decision 186): generation uses the enha | verbatim | CLAUDE.md | 1.0 |
| 142 | CLAUDE.md: Quality target (decisions 185, 186, 191):** generation/editing must reach leading-product  | verbatim | CLAUDE.md | 1.0 |
| 143 | CLAUDE.md: End state is fully automatic without per-job review and minimizes false passes: unverifiab | verbatim | CLAUDE.md | 1.0 |
| 144 | CLAUDE.md: Prove shortfalls in writing (evidence and model/hardware/pipeline cause); never relax gate | condensed | CLAUDE.md | 0.98 |
| 145 | CLAUDE.md: VLM:** selectable by validated configuration (family, model, artifacts; decision 185); | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 146 | CLAUDE.md: Qwen3.5-2B GGUF with its multimodal projector is the 8 GB default; called through the `ope | condensed | EDITOR_VLM_RULES.md | 0.99 |
| 147 | CLAUDE.md: Managed-local mode owns a loopback service; an external microservice needs an explicit HTT | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 148 | CLAUDE.md: Never assume localhost or claim ownership of remote artifacts. | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 149 | CLAUDE.md: The only cloud VLM path is the explicit Claude Haiku 5.5 escalation (decision 236): per ro | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 150 | CLAUDE.md: SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the or | verbatim | CLAUDE.md | 1.0 |
| 151 | CLAUDE.md: Editors:** implement Gemini editing and a real local editing adapter with explicit capabil | verbatim | CLAUDE.md | 1.0 |
| 152 | CLAUDE.md: Local editing sits behind a versioned, provider-neutral service and capability interface a | condensed | CLAUDE.md | 0.98 |
| 153 | CLAUDE.md: FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, re | verbatim | CLAUDE.md | 1.0 |
| 154 | CLAUDE.md: Qwen-Image-2.1** is a separately deployable service behind a configured OpenAI-compatible  | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 155 | CLAUDE.md: Upload the source and every ordered reference as real image bytes, bind exact provider, ru | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 156 | CLAUDE.md: Editor model loading** accepts explicitly selected project-local artifacts: complete Diffu | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 157 | CLAUDE.md: Validate family, variant, task, quantization and format separately. | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 158 | CLAUDE.md: Before compute verify companion config; tokenizer/text-encoder/VAE/scheduler closure; key  | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 159 | CLAUDE.md: Advertise only implemented, qualified combinations; otherwise precise unsupported/setup re | condensed | EDITOR_VLM_RULES.md | 0.95 |
| 160 | CLAUDE.md: Never reinterpret, convert, relabel or substitute checkpoints; never pipeline-load GGUF wh | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 161 | CLAUDE.md: Stronger-model simulation:** in user-authorized evaluation, Codex GPT-6 Luna or Claude Opu | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 162 | CLAUDE.md: Label output as replay with simulator identity, never deployable service/fake endpoint; pr | condensed | EDITOR_VLM_RULES.md | 0.99 |
| 163 | CLAUDE.md: Qwen3.5-2B remains first for each Sprint 4 case (one call plus at most one bounded schema  | condensed | EDITOR_VLM_RULES.md | 0.98 |
| 164 | CLAUDE.md: Retain Qwen failure evidence; no transparent fallback. | verbatim | EDITOR_VLM_RULES.md | 1.0 |
| 165 | CLAUDE.md: Semantics:** handle objects, attributes, counts, identity, relations, events, global conte | verbatim | CLAUDE.md | 1.0 |
| 166 | CLAUDE.md: Do not build the core around clothing slots or exact keyword matching; reference examples  | verbatim | CLAUDE.md | 1.0 |
| 167 | CLAUDE.md: Missing objects need host-region or placement logic (SAM cannot segment an absent object). | verbatim | CLAUDE.md | 1.0 |
| 168 | CLAUDE.md: Pixel integrity:** never paste reference assets, hide generated-region reinsertion or copy | verbatim | CLAUDE.md | 1.0 |
| 169 | CLAUDE.md: User-selected `deterministic_composite` is a narrow visible exception: retain raw candidat | condensed | CLAUDE.md | 0.98 |
| 170 | CLAUDE.md: Gemini mask guides are soft, not certified hard masks. | verbatim | CLAUDE.md | 1.0 |
| 171 | CLAUDE.md: Boundaries:** respect backend capability limits and reject unsupported strict requirements | verbatim | CLAUDE.md | 1.0 |
| 172 | CLAUDE.md: Never silently substitute models, drop mandatory references or requirements, expand edit p | condensed | CLAUDE.md | 0.98 |
| 173 | CLAUDE.md: Scope is inference and correction, not mandatory fine-tuning. | verbatim | CLAUDE.md | 1.0 |
| 174 | CLAUDE.md: Keep the no-op, review, unsupported and failure paths. | verbatim | CLAUDE.md | 1.0 |
| 175 | CLAUDE.md: Schema validity never proves correctness. | verbatim | CLAUDE.md | 1.0 |
| 176 | CLAUDE.md: Commit and push | verbatim | CLAUDE.md | 1.0 |
| 177 | CLAUDE.md: Before committing: after implementation, tests, self-review and docs, inspect the diff and | manual | CLAUDE.md | 0.5 |
| 178 | CLAUDE.md: Never guess the remote, create a public repository, change visibility, force-push, rewrite | verbatim | CLAUDE.md | 1.0 |
| 179 | CLAUDE.md: If destination, credentials or permission is missing, ask, record the blocker and finish l | verbatim | CLAUDE.md | 1.0 |
| 180 | CLAUDE.md: A docs-only request does not authorize publishing to an unspecified repository. | verbatim | CLAUDE.md | 1.0 |
| 181 | CLAUDE.md: Commit messages are English with no `Co-Authored-By:` trailer and no automatic agent or pr | verbatim | CLAUDE.md | 1.0 |
| 182 | CLAUDE.md: Start and finish | verbatim | CLAUDE.md | 1.0 |
| 183 | CLAUDE.md: Start:** read this file, [README.md](README.md), [docs/README.md](docs/README.md), [contra | condensed | CLAUDE.md | 0.95 |
| 184 | CLAUDE.md: Finish** with a scoped report: behaviour implemented, actual commands and tests, setup nee | condensed | CLAUDE.md | 0.94 |
| 185 | CLAUDE.md: System and workspace instructions stay authoritative over these rules. | verbatim | CLAUDE.md | 1.0 |
| 186 | CLAUDE.md: Project management and multi-agent policy | verbatim | CLAUDE.md | 1.0 |
| 187 | CLAUDE.md: Dispatch details (models, tiers, review routing, `agy`, Claude-scarce mode, consultation,  | condensed | CLAUDE.md | 0.84 |
| 188 | CLAUDE.md: PM reads it at session start and before assignments. | condensed | PM_POLICY.md | 0.62 |
| 189 | CLAUDE.md: Follow its tier/attempt budgets (never skip a tier) and review rules (fresh reviewers neve | verbatim | CLAUDE.md | 1.0 |
| 190 | CLAUDE.md: End every brief with [tasks/AGENT_BRIEF_FOOTER.md](tasks/AGENT_BRIEF_FOOTER.md) (decision  | verbatim | CLAUDE.md | 1.0 |
| 191 | CLAUDE.md: Sonnet-first with Claude Code CLI workers (decisions 213, 232, 233); superseded modes are  | condensed | CLAUDE.md | 0.81 |
| 192 | CLAUDE.md: ### Role and state | verbatim | CLAUDE.md | 1.0 |
| 193 | CLAUDE.md: Primary agent is PM of the production AI team (Developer, QA, BA, AI Engineer, DevOps) and | condensed | CLAUDE.md | 0.87 |
| 194 | CLAUDE.md: States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY  | verbatim | CLAUDE.md | 1.0 |
| 195 | CLAUDE.md: Assignments** specify name/role, objective/context, scope/output, acceptance, constraints/ | verbatim | CLAUDE.md | 1.0 |
| 196 | CLAUDE.md: Do not make a new agent reread the whole history. | condensed | CLAUDE.md | 0.85 |
| 197 | CLAUDE.md: Never claim a model or effort that was not explicitly set; report an unavailable or lowere | condensed | CLAUDE.md | 0.96 |
| 198 | CLAUDE.md: Completed tasks** report what was done, the result, important changes, reasons, problems a | verbatim | CLAUDE.md | 1.0 |
| 199 | CLAUDE.md: Every handoff** has **Current status**, **What was already done**, **What the next agent m | verbatim | CLAUDE.md | 1.0 |
| 200 | CLAUDE.md: Keep secrets, private images and unneeded payloads out of snapshots and handoffs; distingu | verbatim | CLAUDE.md | 1.0 |
| 201 | CLAUDE.md: Delegate economically:** PM handles small low-risk work; delegate only when complexity, in | verbatim | CLAUDE.md | 1.0 |
| 202 | CLAUDE.md: Direct PM work meets the same test, review and record standards. | condensed | CLAUDE.md | 0.77 |
| 203 | CLAUDE.md: ### No redundant verification (decisions 111, 120, 124) | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 204 | CLAUDE.md: Run each check once on the same bytes unless a repeat can find something new. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 205 | CLAUDE.md: After frozen-manifest verification, reviewers test the delta and their probes only. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 206 | CLAUDE.md: Author and PM each run Ruff/mypy once; reviewer reruns only on concrete suspicion. | condensed | PM_WORKFLOW_RULES.md | 0.99 |
| 207 | CLAUDE.md: Do not rerun a probe promoted to a test; record it `not_run`, superseded. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 208 | CLAUDE.md: PM fixes wording/docs/claim findings at integration or records a residual without spending | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 209 | CLAUDE.md: P3 code fixes get one fresh, preferably cross-family reviewer. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 210 | CLAUDE.md: The Ubuntu CI run of a push is the canonical full suite.** The PM runs only lint, mypy and | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 211 | CLAUDE.md: Pushes that start no workflow (docs-only, non-main branches) are free; anything that start | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 212 | CLAUDE.md: R3 code reaches main once, at the R3 batch merge (decisions 166, 260); until then the PM i | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 213 | CLAUDE.md: Worktrees never run the full suite. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 214 | CLAUDE.md: ### Single-pass review (decision 112) | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 215 | CLAUDE.md: First review covers correctness, edge and failure paths, security/secrets, evidence bindin | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 216 | CLAUDE.md: Prove findings with severity/file:line, exact command/input/probe, observed vs expected, i | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 217 | CLAUDE.md: Suspicions, style and nits are nonblocking. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 218 | CLAUDE.md: Only real P0-P2 defects block, and only when the reviewer names the concrete wrong result; | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 219 | CLAUDE.md: P3 never fails an attempt. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 220 | CLAUDE.md: PM deduplicates both reviews, rejects unproven/style-only issues and sets severity before  | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 221 | CLAUDE.md: Re-review only the delta: each listed finding fixed, no regression in the changed lines. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 222 | CLAUDE.md: An unchanged-code miss from first review fails only if P0/P1 (record as review miss); othe | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 223 | CLAUDE.md: Misses do not count against implementer or consume an attempt unless the attempt fails for | condensed | PM_WORKFLOW_RULES.md | 0.98 |
| 224 | CLAUDE.md: ### Bug-class discipline (decision 130) | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 225 | CLAUDE.md: High-risk pre-mortem:** before code, a fresh other-family agent catalogs attack classes (U | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 226 | CLAUDE.md: Implementer states a fail-closed allowlist invariant and turns the catalogue into attempt- | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 227 | CLAUDE.md: Findings name bug class/root cause and sibling forms probed; implementer fixes the class a | condensed | PM_WORKFLOW_RULES.md | 0.98 |
| 228 | CLAUDE.md: Instance-only fixes fail self-review. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 229 | CLAUDE.md: Grammars, parsers, binding and validation logic get Hypothesis property tests of their inv | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 230 | CLAUDE.md: At most two review rounds per attempt chain. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 231 | CLAUDE.md: PM then accepts only with remaining issues proven fail-closed (review, refusal or unsuppor | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 232 | CLAUDE.md: Wrong-authorization/data-loss defects always block. | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 233 | CLAUDE.md: ### Lean delivery (decision 113) | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 234 | CLAUDE.md: Implementer self-reviews its diff against every dimension, acceptance criterion and audit  | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 235 | CLAUDE.md: Docs once, at acceptance:** intermediate attempts record changes only in their task file;  | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 236 | CLAUDE.md: Code comments stay correct in every attempt; no attempt leaves a document that contradicts | verbatim | PM_WORKFLOW_RULES.md | 1.0 |
| 237 | CLAUDE.md: One-page handoffs** give result, checks, audit summary, `not_run` and four labels; task fi | condensed | PM_WORKFLOW_RULES.md | 0.99 |
| 238 | CLAUDE.md: Implementation starts only after an explicit user command.** Requested discovery, research | verbatim | CLAUDE.md | 1.0 |
| 239 | AGENT_BRIEF_FOOTER.md: # Agent brief footer (append verbatim to every brief; decision 183) | verbatim | AGENT_BRIEF_FOOTER.md | 1.0 |
| 240 | AGENT_BRIEF_FOOTER.md: Rules that agents most often break. | manual | LESSONS_LEARNED.md | 0.46 |
| 241 | AGENT_BRIEF_FOOTER.md: Breaking one fails the handoff. | condensed | AGENT_BRIEF_FOOTER.md | 0.89 |
| 242 | AGENT_BRIEF_FOOTER.md: Environment:** project `.venv` only; | verbatim | AGENT_BRIEF_FOOTER.md | 1.0 |
| 243 | AGENT_BRIEF_FOOTER.md: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; | verbatim | AGENT_BRIEF_FOOTER.md | 1.0 |
| 244 | AGENT_BRIEF_FOOTER.md: `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; a | manual | AGENT_BRIEF_FOOTER.md | 0.56 |
| 245 | AGENT_BRIEF_FOOTER.md: No installs, GPU, model loading, downloads, provider or network calls unless the brief all | condensed | AGENT_BRIEF_FOOTER.md | 0.97 |
| 246 | AGENT_BRIEF_FOOTER.md: Never** open, list, search, copy or print `.secrets/`; never run Git commands that write ` | manual | CLAUDE.md | 0.38 |
| 247 | AGENT_BRIEF_FOOTER.md: Do not assume.** Verify every library behaviour, default and file claim against installed  | condensed | AGENT_BRIEF_FOOTER.md | 0.85 |
| 248 | AGENT_BRIEF_FOOTER.md: If the brief is ambiguous about product semantics, permissions or model identity, stop and | condensed | AGENT_BRIEF_FOOTER.md | 0.61 |
| 249 | AGENT_BRIEF_FOOTER.md: Report truthfully:** quote the exact output of `ruff format --check`; list every test and  | condensed | AGENT_BRIEF_FOOTER.md | 0.77 |
| 250 | AGENT_BRIEF_FOOTER.md: Mutants and probes** run on a copied source tree under your scratch directory, never in pl | manual | AGENT_BRIEF_FOOTER.md | 0.52 |
| 251 | AGENT_BRIEF_FOOTER.md: Copy only an explicit allowlist of directories (`src`, `tests`, `prompts`, `configs`, `con | manual | AGENT_BRIEF_FOOTER.md | 0.44 |
| 252 | AGENT_BRIEF_FOOTER.md: Subprocess and multi-process tests** enable `faulthandler` only as `-X faulthandler` / `fa | condensed | AGENT_BRIEF_FOOTER.md | 0.77 |
| 253 | AGENT_BRIEF_FOOTER.md: Never** use pytest `faulthandler_timeout`, `faulthandler.dump_traceback_later` or any repe | condensed | AGENT_BRIEF_FOOTER.md | 0.69 |
| 254 | AGENT_BRIEF_FOOTER.md: Bound hangs with the tests' own timeouts instead. | manual | AGENT_BRIEF_FOOTER.md | 0.51 |
| 255 | AGENT_BRIEF_FOOTER.md: A worker crash, access violation or hang is a finding to diagnose and report, never ignore | manual | AGENT_BRIEF_FOOTER.md | 0.53 |
| 256 | AGENT_BRIEF_FOOTER.md: Leave nothing running:** stop every server, worker, test runner and background command you | condensed | AGENT_BRIEF_FOOTER.md | 0.8 |
| 257 | AGENT_BRIEF_FOOTER.md: Clean up** your own scratch before the handoff, keeping only small reports the handoff cit | condensed | AGENT_BRIEF_FOOTER.md | 0.8 |
| 258 | AGENT_BRIEF_FOOTER.md: Configuration:** no hardcoded deployment or user choice; every new or changed setting is v | condensed | AGENT_BRIEF_FOOTER.md | 0.89 |
| 259 | AGENT_BRIEF_FOOTER.md: Test concurrency (decision 197):** run every pytest, mutant or probe test command through  | condensed | AGENT_BRIEF_FOOTER.md | 0.67 |
| 260 | AGENT_BRIEF_FOOTER.md: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project | condensed | AGENT_BRIEF_FOOTER.md | 0.92 |
| 261 | AGENT_BRIEF_FOOTER.md: It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run | condensed | AGENT_BRIEF_FOOTER.md | 0.68 |
| 262 | AGENT_BRIEF_FOOTER.md: Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tes | manual | CLAUDE.md | 0.35 |
| 263 | AGENT_BRIEF_FOOTER.md: Economy (decision 244):** the final reply is at most about 10 short lines (result, checks, | condensed | AGENT_BRIEF_FOOTER.md | 0.65 |
| 264 | AGENT_BRIEF_FOOTER.md: Keep tool output small: | manual | CLAUDE.md | 0.39 |
| 265 | AGENT_BRIEF_FOOTER.md: `pytest -q`, tail or grep long logs, read files by the needed range, never paste whole fil | manual | PM_WORKFLOW_RULES.md | 0.41 |
| 266 | AGENT_BRIEF_FOOTER.md: Process safety:** stop only processes you started, by the PID you recorded; never kill by  | condensed | AGENT_BRIEF_FOOTER.md | 0.68 |
| 267 | AGENT_BRIEF_FOOTER.md: Guard hooks:** the process-guard hook blocks stops by name or pattern (rule 12); a `[ctx-n | manual | AGENT_BRIEF_FOOTER.md | 0.52 |
| 268 | AGENT_BRIEF_FOOTER.md: One-line form for Gemini prompts (agy accepts one line without double quotes): | condensed | AGENT_BRIEF_FOOTER.md | 0.63 |
| 269 | AGENT_BRIEF_FOOTER.md: Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or | condensed | AGENT_BRIEF_FOOTER.md | 0.77 |
| 270 | PM_POLICY.md: # PM Dispatch Policy (models, ladder, review routing, Gemini, Claude-light and Claude-scar | condensed | PM_POLICY.md | 0.9 |
| 271 | PM_POLICY.md: Release 0.23, 2026-10-11 (character budget in `tools/agent-workflow/doc_budgets.json`, dec | condensed | PM_POLICY.md | 0.7 |
| 272 | PM_POLICY.md: Normative companion of `CLAUDE.md`/`AGENTS.md` section 13; both files point here. | condensed | PM_POLICY.md | 0.66 |
| 273 | PM_POLICY.md: These rules were section 13 subsections in release 0.21 and moved here unchanged in substa | manual | CLAUDE.md | 0.39 |
| 274 | PM_POLICY.md: The PM reads this file at session start and before every assignment. | condensed | PM_POLICY.md | 0.6 |
| 275 | PM_POLICY.md: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). | verbatim | PM_POLICY.md | 1.0 |
| 276 | PM_POLICY.md: ## Models and the implementation ladder (decisions 101, 128, 134) | verbatim | PM_POLICY.md | 1.0 |
| 277 | PM_POLICY.md: / Family / Models / | verbatim | PM_POLICY.md | 1.0 |
| 278 | PM_POLICY.md: / Claude / Haiku 5.5 (`claude-haiku-5-5`, verified 2026-10-08 from the Claude Platform mod | condensed | PM_POLICY.md | 0.87 |
| 279 | PM_POLICY.md: / Codex / GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astr | verbatim | PM_POLICY.md | 1.0 |
| 280 | PM_POLICY.md: / Gemini (Antigravity `agy`) / Gemini 3.8 Flash high (`gemini-3.8-flash-high`) / | verbatim | PM_POLICY.md | 1.0 |
| 281 | PM_POLICY.md: / Tier / Starting difficulty / With Codex (default) / Claude only / | verbatim | PM_POLICY.md | 1.0 |
| 282 | PM_POLICY.md: / 1 / Easy or medium / Luna, Gemini or Haiku 5.5 (decision 171), at most 2 attempts in tot | condensed | PM_POLICY.md | 0.96 |
| 283 | PM_POLICY.md: / 2 / Medium or moderately hard, or tier 1 failed / Sol 6.1 first, then Gemini (work that  | condensed | PM_POLICY.md | 0.84 |
| 284 | PM_POLICY.md: / 3 / Hard, or tier 2 failed / Opus 5.5, at most 4 attempts / Opus 5.5, at most 4 attempts | verbatim | PM_POLICY.md | 1.0 |
| 285 | PM_POLICY.md: / 4 / Only after tier 3 failed (costly) / Astra, at most 3 attempts, and Fable, at most 2  | condensed | PM_POLICY.md | 0.93 |
| 286 | PM_POLICY.md: "With Codex" is the default; "Claude only" applies when Codex is unavailable. | verbatim | PM_POLICY.md | 1.0 |
| 287 | PM_POLICY.md: Escalate only after the attempt budget is used or a concrete blocker is recorded; difficul | condensed | PM_POLICY.md | 0.96 |
| 288 | PM_POLICY.md: After tier 4 the task is `BLOCKED` and returns to the user. | verbatim | PM_POLICY.md | 1.0 |
| 289 | PM_POLICY.md: Who goes first:** tier 2, Sol 6.1 by default (it balances usage and the Codex sandbox deni | condensed | PM_POLICY.md | 0.87 |
| 290 | PM_POLICY.md: Gemini (decision 134) shares the Luna slot in tier 1 and may take the Sol 6.1 slot in tier | condensed | PM_POLICY.md | 0.94 |
| 291 | PM_POLICY.md: Haiku 5.5 (decision 171) also shares the tier-1 slot, implementation only, never high-risk | manual | PM_POLICY.md | 0.47 |
| 292 | PM_POLICY.md: Astra first for code, web or execution work, Fable for reasoning or design; the first mode | condensed | PM_POLICY.md | 0.9 |
| 293 | PM_POLICY.md: Both hosts have web, shell, file, browser and subagent tools. | manual | PM_POLICY.md | 0.41 |
| 294 | PM_POLICY.md: Claude web fetches may summarize, so quote exact upstream source only from a raw file read | condensed | PM_POLICY.md | 0.89 |
| 295 | PM_POLICY.md: Effort and skills:** the lowest effort that can credibly meet the gate, raised when eviden | condensed | PM_POLICY.md | 0.9 |
| 296 | PM_POLICY.md: On Claude Code each delegated task uses a checked-in `.claude/agents/*.md` definition whos | condensed | PM_POLICY.md | 0.81 |
| 297 | PM_POLICY.md: Preload `config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-rep | condensed | PM_POLICY.md | 0.96 |
| 298 | PM_POLICY.md: Attempts already spent count toward the matching tier. | manual | DECISIONS_INDEX.md | 0.43 |
| 299 | PM_POLICY.md: Historical records keep the model names that actually ran (for example GPT-6 Sol, `gpt-6-s | condensed | PM_POLICY.md | 0.84 |
| 300 | PM_POLICY.md: Model or effort preference never replaces economical delegation, decomposition, verificati | manual | CLAUDE.md | 0.4 |
| 301 | PM_POLICY.md: ## Claude Code CLI workers (decision 232, 2026-10-10; how every Claude task runs) | verbatim | PM_POLICY.md | 1.0 |
| 302 | PM_POLICY.md: The user's words: "giờ dùng hoàn toàn claude code CIL nha"; "bạn sẽ tương tác trực tiếp gi | condensed | PM_POLICY.md | 0.69 |
| 303 | PM_POLICY.md: Mechanism:** every Claude implementer, reviewer, scout or checker is a persistent Claude C | condensed | PM_POLICY.md | 0.93 |
| 304 | PM_POLICY.md: The PM talks to a worker turn by turn as the user talks to the PM. | condensed | PM_POLICY.md | 0.68 |
| 305 | PM_POLICY.md: The Agent tool is no longer used for Claude workers. | condensed | PM_POLICY.md | 0.66 |
| 306 | PM_POLICY.md: Locked by the launcher:** a tool allowlist without Agent, Task or Workflow (no subagents); | condensed | PM_POLICY.md | 0.88 |
| 307 | PM_POLICY.md: Never `--dangerously-skip-permissions` or `bypassPermissions`. | verbatim | PM_POLICY.md | 1.0 |
| 308 | PM_POLICY.md: Effort by difficulty, chosen per task and changeable per turn: | condensed | PM_POLICY.md | 0.67 |
| 309 | PM_POLICY.md: / Effort / Use / | manual | PM_POLICY.md | 0.51 |
| 310 | PM_POLICY.md: / `low` / Scouts, mechanical checkers, docs-only edits. / | manual | PM_POLICY.md | 0.52 |
| 311 | PM_POLICY.md: / `medium` / Ordinary implementation that follows an existing pattern; ordinary reviews. / | condensed | PM_POLICY.md | 0.6 |
| 312 | PM_POLICY.md: / `high` / High-risk implementation and high-risk reviews (security, evidence binding, lif | condensed | PM_POLICY.md | 0.65 |
| 313 | PM_POLICY.md: / `xhigh` / A redesign after a failed attempt, a recurring bug class, or tier-3 Opus work. | condensed | PM_POLICY.md | 0.94 |
| 314 | PM_POLICY.md: / `max` / Tier-4 escalation only. / | condensed | PM_POLICY.md | 0.65 |
| 315 | PM_POLICY.md: Cache reuse (measured 2026-10-10, CLI 2.1.296):** the CLI writes a 1-hour prompt cache. | manual | DECISIONS_INDEX.md | 0.42 |
| 316 | PM_POLICY.md: A resumed turn read 16.9K cached tokens and wrote 0.6K; a new session rewrote about 13.6K. | manual | PM_POLICY.md | 0.39 |
| 317 | PM_POLICY.md: The PM sends an idle worker its next message within the hour: fix rounds, delta re-reviews | manual | PM_WORKFLOW_RULES.md | 0.37 |
| 318 | PM_POLICY.md: An implementer session never reviews its own change; reviewer sessions stay separate from  | condensed | PM_POLICY.md | 0.75 |
| 319 | PM_POLICY.md: Retire a session when the next task is unrelated or after 60 idle minutes (the cache is go | condensed | PM_POLICY.md | 0.91 |
| 320 | PM_POLICY.md: Workers auto-compact near 200K after a checkpoint nudge at about 170K (decision 251; a 150 | condensed | PM_POLICY.md | 0.69 |
| 321 | PM_POLICY.md: No keep-alive pings unless a known task follows within the hour. | verbatim | PM_POLICY.md | 1.0 |
| 322 | PM_POLICY.md: Slots:** at most 4 busy CLI workers plus 1 Gemini job (decision 233); test slots are uncha | manual | PM_POLICY.md | 0.46 |
| 323 | PM_POLICY.md: A limit, not a target (user rule, 2026-10-10, said twice): start a parallel task only when | condensed | PM_POLICY.md | 0.76 |
| 324 | PM_POLICY.md: Usage economy and production quality outrank throughput. | condensed | PM_POLICY.md | 0.82 |
| 325 | PM_POLICY.md: Tiers by difficulty (decision 233, supersedes the Sonnet-first rule of decision 213 for ne | manual | PM_POLICY.md | 0.59 |
| 326 | PM_POLICY.md: / Task / Implementer / | manual | PM_POLICY.md | 0.59 |
| 327 | PM_POLICY.md: / Easy or medium / Haiku 5.5 / | manual | PM_POLICY.md | 0.42 |
| 328 | PM_POLICY.md: / Moderately hard / Sonnet 5.5 / | manual | PM_POLICY.md | 0.42 |
| 329 | PM_POLICY.md: / Hard or high-risk / Opus 5.5 / | manual | PM_POLICY.md | 0.44 |
| 330 | PM_POLICY.md: / Opus fails repeatedly (its attempt budget or a recurring bug class) / Fable 5.1 / | condensed | PM_POLICY.md | 0.89 |
| 331 | PM_POLICY.md: Fable is also the PM's advisor: one consultation per hard decision. | condensed | PM_POLICY.md | 0.99 |
| 332 | PM_POLICY.md: Gemini (agy) may implement or review where it fits. | verbatim | PM_POLICY.md | 1.0 |
| 333 | PM_POLICY.md: A reviewer is never weaker than the implementer. | condensed | PM_POLICY.md | 0.98 |
| 334 | PM_POLICY.md: Haiku never reviews. | verbatim | PM_POLICY.md | 1.0 |
| 335 | PM_POLICY.md: Edge-case scout before every implementation:** a small worker writes a facts-only list of  | manual | PM_POLICY.md | 0.44 |
| 336 | PM_POLICY.md: Haiku CLI at `low` effort does this, or Gemini. | manual | PM_POLICY.md | 0.43 |
| 337 | PM_POLICY.md: High-risk work still gets the Gemini pre-mortem. | manual | PM_POLICY.md | 0.52 |
| 338 | PM_POLICY.md: Do not delete what a cache can reuse:** keep CLI sessions, agy conversations and their wor | condensed | PM_POLICY.md | 0.63 |
| 339 | PM_POLICY.md: Continue them with `cli_worker.py send` and `gemini-launch.ps1 -Conversation <id>`. | manual | CLAUDE.md | 0.41 |
| 340 | PM_POLICY.md: agy context and cache (measured 2026-10-10, conversation f2426b65): | manual | PM_POLICY.md | 0.42 |
| 341 | PM_POLICY.md: `usage` in the result JSON is cumulative. | manual | DECISIONS_INDEX.md | 0.44 |
| 342 | PM_POLICY.md: The real per-turn context is Δ`input_tokens` plus Δ`cache_read_tokens` between two consecu | manual | CLAUDE.md | 0.35 |
| 343 | PM_POLICY.md: Cache: a follow-up about 2 minutes later was 96% cached. | manual | DECISIONS_INDEX.md | 0.39 |
| 344 | PM_POLICY.md: One about 24 minutes later read nothing from cache. | manual | CLAUDE.md | 0.5 |
| 345 | PM_POLICY.md: Print-mode `/compact` does not shrink the context. agy answers it with a summary, and the  | manual | PM_WORKFLOW_RULES.md | 0.36 |
| 346 | PM_POLICY.md: Continue a conversation only within about 20 minutes and while its per-turn context is und | condensed | PM_POLICY.md | 0.63 |
| 347 | PM_POLICY.md: Otherwise ask it for a short handoff summary, save the summary in the workspace, and start | manual | PM_WORKFLOW_RULES.md | 0.42 |
| 348 | PM_POLICY.md: PM stays active within the hour:** the supervisor is always armed with `-MaxMinutes 50` or | condensed | PM_POLICY.md | 0.77 |
| 349 | PM_POLICY.md: Tools:** workers have the normal subagent tool set: file, shell, web, Monitor, NotebookEdi | manual | CLAUDE.md | 0.35 |
| 350 | PM_POLICY.md: Orchestration, scheduling, cross-session, publishing and worktree tools are withheld, as a | manual | CLAUDE.md | 0.4 |
| 351 | PM_POLICY.md: The full set costs about 44K context tokens per session, cached; it was about 17K with onl | manual | CLAUDE.md | 0.41 |
| 352 | PM_POLICY.md: ## Workflow tools and guard hooks (decision 249, 2026-10-10) | verbatim | PM_POLICY.md | 1.0 |
| 353 | PM_POLICY.md: The PM tooling is tracked in `tools/agent-workflow/` (worker launcher, process-guard and c | manual | PM_POLICY.md | 0.38 |
| 354 | PM_POLICY.md: Usage, flags, rollback, the evaluation method and limits are in [tools/agent-workflow/READ | manual | DECISIONS_INDEX.md | 0.39 |
| 355 | PM_POLICY.md: Do not restate them here. | manual | AGENT_BRIEF_FOOTER.md | 0.47 |
| 356 | PM_POLICY.md: Workers started through `cli_worker.py start` get the hooks by default (`--process-guard o | condensed | PM_POLICY.md | 0.74 |
| 357 | PM_POLICY.md: A guard is a safety net, not a sandbox. | verbatim | PM_POLICY.md | 1.0 |
| 358 | PM_POLICY.md: Compare workflow changes with `workflow_metrics.py` (baseline: the last 10 completed worke | condensed | PM_POLICY.md | 0.95 |
| 359 | PM_POLICY.md: `--mcp minimal` is opt-in per worker and costs the allowlisted research connectors. | manual | PM_POLICY.md | 0.48 |
| 360 | PM_POLICY.md: ## Sonnet-first mode (decision 213, 2026-10-09; current default) | condensed | PM_POLICY.md | 0.85 |
| 361 | PM_POLICY.md: Refines decision 209. | manual | DECISIONS_INDEX.md | 0.53 |
| 362 | PM_POLICY.md: Why:** Sonnet and Haiku cost less quota, so more agents can run at once; | manual | PM_POLICY.md | 0.43 |
| 363 | PM_POLICY.md: Opus is kept for escalation. | manual | PM_POLICY.md | 0.5 |
| 364 | PM_POLICY.md: The PM makes Sonnet reliable by front-loading the hazards. | manual | CLAUDE.md | 0.46 |
| 365 | PM_POLICY.md: Slots:** at most 4 Sonnet agents plus short Haiku helpers, and 1 Gemini job (test slots un | manual | PM_POLICY.md | 0.5 |
| 366 | PM_POLICY.md: 4, or 2 during GPU jobs). | manual | PM_POLICY.md | 0.43 |
| 367 | PM_POLICY.md: Opus agents already running finish and count toward the 4. | manual | CLAUDE.md | 0.44 |
| 368 | PM_POLICY.md: Implementation:** Sonnet 5.5 first for every task, high-risk included, at most 2 attempts; | manual | PM_POLICY.md | 0.54 |
| 369 | PM_POLICY.md: Tier 4 Fable unchanged. | manual | PM_POLICY.md | 0.52 |
| 370 | PM_POLICY.md: Hazard pipeline per task:** (1) a Haiku scout writes a facts-only hazard map (callers, evi | manual | PM_POLICY.md | 0.37 |
| 371 | PM_POLICY.md: (2) the PM writes the brief with a "Hazards" section built from the map and the Gemini pre | condensed | PM_POLICY.md | 0.87 |
| 372 | PM_POLICY.md: (3) Sonnet implements and self-checks; | verbatim | PM_POLICY.md | 1.0 |
| 373 | PM_POLICY.md: (4) a Haiku checker runs the mechanical checklist `.tmp/pm-scripts/haiku-checker-template. | condensed | PM_POLICY.md | 0.81 |
| 374 | PM_POLICY.md: The Haiku checker is not a reviewer (decision 171). | manual | PM_POLICY.md | 0.56 |
| 375 | PM_POLICY.md: Reviews:** high-risk work gets a fresh `sonnet-qa-high` plus Gemini; | verbatim | PM_POLICY.md | 1.0 |
| 376 | PM_POLICY.md: Opus 5.5 (`opus-qa-high`) only when the two disagree on a P0-P2, when a P0/P1 is found, an | condensed | PM_POLICY.md | 0.95 |
| 377 | PM_POLICY.md: Ordinary work gets one fresh reviewer (Gemini, or `sonnet-qa-high`). | condensed | PM_POLICY.md | 0.95 |
| 378 | PM_POLICY.md: Delta-only re-reviews unchanged. | manual | PM_WORKFLOW_RULES.md | 0.49 |
| 379 | PM_POLICY.md: ## Independent review routing, quota and PM economy | verbatim | PM_POLICY.md | 1.0 |
| 380 | PM_POLICY.md: Superseded dispatch modes (Claude+Gemini, Claude-minimal, Claude-light) and the per-implem | manual | PM_POLICY.md | 0.51 |
| 381 | PM_POLICY.md: Every delegated change is reviewed by fresh agents that did not write it; a reviewer is ne | condensed | PM_POLICY.md | 0.8 |
| 382 | PM_POLICY.md: High-risk work means security, evidence binding, authorization, GPU or process lifecycle,  | condensed | PM_POLICY.md | 0.98 |
| 383 | PM_POLICY.md: Two reviewers only for high-risk work (its first review, P0-P2 fixes and final integration | condensed | PM_POLICY.md | 0.9 |
| 384 | PM_POLICY.md: Use Astra or Fable as a reviewer only when truly necessary on a critical change. | condensed | PM_POLICY.md | 0.93 |
| 385 | PM_POLICY.md: Quota:** check Codex (`rate_limits` in the newest rollout) and Gemini (job stderr) before  | condensed | PM_POLICY.md | 0.85 |
| 386 | PM_POLICY.md: Check the Claude plan (5-hour and weekly percent, `get_usage`) on every wake and pace work | condensed | PM_POLICY.md | 0.69 |
| 387 | PM_POLICY.md: Reviewer out of quota (decision 243):** when Gemini or Codex is out of quota, one fresh Cl | condensed | PM_POLICY.md | 0.76 |
| 388 | PM_POLICY.md: When quota returns, start the Gemini or Codex review as a supplementary check on already-a | condensed | PM_POLICY.md | 0.88 |
| 389 | PM_POLICY.md: PM economy:** the supervisor script does mechanical work (saving results, logs, scratch cl | manual | PM_POLICY.md | 0.51 |
| 390 | PM_POLICY.md: Sol drafts the deduplicated triage list from two reviews and the PM approves it; lean turn | condensed | PM_POLICY.md | 0.7 |
| 391 | PM_POLICY.md: ## Gemini through Antigravity `agy` (decisions 133, 134) | verbatim | PM_POLICY.md | 1.0 |
| 392 | PM_POLICY.md: Gemini writes pre-mortem attack catalogues and adds a review for high-risk work (133); it  | condensed | PM_POLICY.md | 0.94 |
| 393 | PM_POLICY.md: Default model `gemini-3.8-flash-high`. | condensed | PM_POLICY.md | 0.91 |
| 394 | PM_POLICY.md: Implementation runs only as the restricted Windows account `agy-runner`** (user-owned setu | condensed | PM_POLICY.md | 0.76 |
| 395 | PM_POLICY.md: The PM writes `.tmp/agy-jobs/job.json` and a prompt file there (`agy-runner` can only read | condensed | PM_POLICY.md | 0.61 |
| 396 | PM_POLICY.md: Gemini edits and runs tests in `.tmp/agy-work/<workspace>` and results land in `.tmp/agy-w | condensed | PM_POLICY.md | 0.89 |
| 397 | PM_POLICY.md: The PM never handles the account password and never changes the account (the user owns set | condensed | PM_POLICY.md | 0.74 |
| 398 | PM_POLICY.md: See [N053](../docs/note/N053-agy-runner-restricted-account.md) and `scripts/agy-runner/`. | verbatim | PM_POLICY.md | 1.0 |
| 399 | PM_POLICY.md: Review-only runs under the user account:** `agy -p` headless with `--output-format json`,  | condensed | PM_POLICY.md | 0.92 |
| 400 | PM_POLICY.md: Never pass `--dangerously-skip-permissions`** (even with `--sandbox` it let the agent writ | condensed | PM_POLICY.md | 0.93 |
| 401 | PM_POLICY.md: Workspace:** a PM-built snapshot under `.tmp/` with only the brief, diff and relevant file | manual | PM_POLICY.md | 0.59 |
| 402 | PM_POLICY.md: Gemini returns findings in its JSON response and the PM saves them. | manual | PM_WORKFLOW_RULES.md | 0.42 |
| 403 | PM_POLICY.md: After each run the PM checks for leftover `agy` processes and reports any it cannot stop ( | manual | PM_WORKFLOW_RULES.md | 0.45 |
| 404 | PM_POLICY.md: Concurrency (decisions 146, 167, 168):** at most 4 agents at once (at most 1 Claude subage | condensed | PM_POLICY.md | 0.69 |
| 405 | PM_POLICY.md: ## Claude-scarce mode (decision 135; applies while the user reports low Claude quota) | condensed | PM_POLICY.md | 0.95 |
| 406 | PM_POLICY.md: Stricter than the archived Claude-light mode: no Claude implementation at all. | manual | PM_POLICY.md | 0.47 |
| 407 | PM_POLICY.md: Claude subagents run only when truly necessary; | condensed | PM_POLICY.md | 0.64 |
| 408 | PM_POLICY.md: Claude usage is reserved for the PM. | condensed | PM_POLICY.md | 0.67 |
| 409 | PM_POLICY.md: Reviews: ordinary work, Gemini reviews Codex work and Sol 6.1 reviews Gemini work; high-ri | condensed | PM_POLICY.md | 0.6 |
| 410 | PM_POLICY.md: Implementation by Codex and Gemini: a task that would go to a Claude rung moves to the nex | condensed | PM_POLICY.md | 0.63 |
| 411 | PM_POLICY.md: C2R Attempt 6 went to Astra); | manual | PM_POLICY.md | 0.44 |
| 412 | PM_POLICY.md: Fable stays unused; running Claude agents finish their current task. | manual | PM_POLICY.md | 0.48 |
| 413 | PM_POLICY.md: When the PM's own quota runs low it writes a full resume point in `tasks/STATUS.md` and st | condensed | PM_POLICY.md | 0.99 |
| 414 | PM_POLICY.md: The mode ends when the user says the quota has reset. | condensed | PM_POLICY.md | 0.91 |
| 415 | PM_POLICY.md: ## Advisory consultation | verbatim | PM_POLICY.md | 1.0 |
| 416 | PM_POLICY.md: The PM may consult Astra (when the question needs code reading or web search) or Fable (re | manual | LESSONS_LEARNED.md | 0.36 |
| 417 | PM_POLICY.md: The answer is advisory, never a user decision. | verbatim | PM_POLICY.md | 1.0 |
| 418 | PM_POLICY.md: ## Self-checks against recurring violations (decision 183, 2026-10-08) | verbatim | PM_POLICY.md | 1.0 |
| 419 | PM_POLICY.md: The user reported that the PM and agents repeatedly forget rules and assume instead of che | manual | PM_POLICY.md | 0.47 |
| 420 | PM_POLICY.md: These checks apply to every turn and every brief; lesson entry 2026-10-08 in [LESSONS_LEAR | condensed | PM_POLICY.md | 0.91 |
| 421 | PM_POLICY.md: PM, before every user-facing reply: | verbatim | PM_POLICY.md | 1.0 |
| 422 | PM_POLICY.md: Verify, never assume.** Before telling the user something is missing, pending or theirs to | condensed | PM_POLICY.md | 0.77 |
| 423 | PM_POLICY.md: Unverified statements are marked as assumptions. | condensed | PM_POLICY.md | 0.82 |
| 424 | PM_POLICY.md: End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when u | verbatim | PM_POLICY.md | 1.0 |
| 425 | PM_POLICY.md: No unbounded background commands.** Background shells only run commands with their own bou | manual | PM_POLICY.md | 0.53 |
| 426 | PM_POLICY.md: Codex `cancel` and `status` run in the foreground with a short timeout. | verbatim | PM_POLICY.md | 1.0 |
| 427 | PM_POLICY.md: On every wake, list running background shells and orphan agent processes and stop what has | condensed | PM_POLICY.md | 0.96 |
| 428 | PM_POLICY.md: A native crash, error dialog or hang is a finding:** identify the process from its command | condensed | PM_POLICY.md | 0.9 |
| 429 | PM_POLICY.md: Read results, not summaries:** an agent's claim is accepted only after the PM reads its ha | condensed | PM_POLICY.md | 0.8 |
| 430 | PM_POLICY.md: Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder say | verbatim | PM_POLICY.md | 1.0 |
| 431 | PM_POLICY.md: Requirements register (2026-10-09, after the PM narrowed decision 188a):** before every br | condensed | PM_POLICY.md | 0.96 |
| 432 | PM_POLICY.md: Never narrow, defer or make optional a requirement on PM initiative; qualification may del | verbatim | PM_POLICY.md | 1.0 |
| 433 | PM_POLICY.md: Every new user decision updates the register in the same change set as DECISIONS_INDEX. | verbatim | PM_POLICY.md | 1.0 |
| 434 | PM_POLICY.md: Agent specs and pre-mortems are checked against the register before use; their narrowing i | manual | CLAUDE.md | 0.43 |
| 435 | PM_POLICY.md: Conflicting decisions go to the user. | verbatim | PM_POLICY.md | 1.0 |
| 436 | PM_POLICY.md: Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); | verbatim | PM_POLICY.md | 1.0 |
| 437 | PM_POLICY.md: Gemini prompts must be one line without double quotes (agy), so they end with the one-line | condensed | PM_POLICY.md | 0.73 |

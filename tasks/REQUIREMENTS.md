# Requirements Register (active)

Built 2026-10-09 by an independent requirements audit; decisions through 278. Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md) (row = decision number). Gaps and user questions: [REQUIREMENTS_GAP_AUDIT_2026-10-09.md](REQUIREMENTS_GAP_AUDIT_2026-10-09.md). The PM checks this register before every brief and updates a row when its status changes.

- Status values: `met` (evidence path), `in-progress` (task), `planned` (task), `missing` (no task), `superseded (N)`.
- `INT` = the R3 integration line (batch branch `r3-batch-20261011`; originally `.tmp/worktrees/r3-integration`); `main` carries no R3 code. Evidence cells cite config key paths, not line numbers. "s10" = CLAUDE.md section 10. Rxx = invariant in [docs/architecture.md](../docs/architecture.md#invariants).
- `met` means implemented and accepted in its stated scope (CPU/contract unless the evidence says live). It never means quality-qualified.

## Capability parity matrix (decisions 185, 188a, 200b)

| Capability | Qwen-Image-2.1 | FLUX.2 | Gemini (cloud) | SDXL |
|---|---|---|---|---|
| Text-to-image (Images Generations) | met (CPU): GEN-QI21 merged; `generators.qwen-image-2.1.client.request.mode: disabled`; live qualification `not_run` | met (CPU): FLUX2-GEN a2 merged; `generators.flux2-klein` `request.mode: disabled`; live `not_run` | required, optional by config (R-223); GEN-GEMINI merged | not decided (Q-07) |
| Mask (local) edit | met (CPU): `native_only` (`correction.preservation`); mask-less model, region in words; live requalification pending | met, native mask (Klein inpaint), `native_only`; GPU run 1 requalified | soft region guide only (s10) | met, native mask; `deterministic_composite`; GPU run 1 not requalified (artifact marker) |
| Reference edit (ordered refs) | met, 2 refs on dev (edit route `max_reference_images: 2`); GPU run 1 not requalified | missing: dev route refs 0; `reference_generation.enabled: false`; no task (R-029) | capability advertised 0 until evidence | unsupported (0) |
| Global / instruction edit | met (CPU): `policy.allow_global_edit: true`, `preservation_mode: semantic`; live requalification pending | met (CPU): same policy; `flux_global_edit.mode: disabled` on dev | not qualified | judged bad for relight (169) |
| Served endpoints | Images Edit + Images Generations (code); both unqualified | Images Edit + Images Generations (code); both unqualified | n/a (cloud SDK) | Images Edit only |
| 8 GB qualification | Edit: R2 qualified, requalify at R3 batch; Generation: pending | Edit: R2 qualified; Generation/global/refs: none | n/a | Edit: qualified |
| H200 qualification | in-progress: route `qwen-image-2.1-images-edit` added, `production_qualification: none` | in-progress: route `flux2-klein-4b-images-edit` added, unqualified; variant per Q-08 | n/a | placeholder, not qualified (`sdxl-images-edit`, zero digest) |
| Multi-pass references (199b) | in-progress R3-A3-MULTIPASS (backend-neutral) | same | same | same |

## Generation

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-001 | Generation is in scope: Qwen-Image-2.1 text-to-image. | 185 | met (CPU): `generation_pipeline`, `generators.qwen-image-2.1`; live qualification `not_run` | GEN-QI21 qualification |
| R-002 | Each image model is one service exposing both OpenAI-compatible Images Generations and Images Edit. | 188a | met (CPU): Qwen and FLUX generators (`generators.*`), client `request.mode: disabled`; live pending | GEN-QI21, R3-FLUX2-GEN |
| R-003 | FLUX.2 has the same capabilities as Qwen-Image-2.1: text-to-image, mask edit, reference edit, global edit; required scope, not optional. | 200b | met (CPU): FLUX2-GEN a2 merged; live generation `not_run` | R3-FLUX2-GEN |
| R-004 | A capability is advertised only after qualification of that exact endpoint and identity. | 13, 200b, s10 | met for existing edit routes | each route task |
| R-005 | Generation configuration can select among several generation backends (Qwen, FLUX.2) by validated configuration. | 188a, 200b (derived) | met: `generation_pipeline` and `generators` blocks (GEN-CONFIG) | - |
| R-006 | Optional prompt enhancement by the configured VLM; generation uses the enhanced prompt when present, else the plain prompt. **Narrowed** (audit 2026-10-09): the VLM must also see the retrieved references (R-219, R-226). | 186 | met (CPU): enhancer wired (`generation_pipeline.enhancement`); live `not_run` | R3-ENHANCE-WIRING |
| R-007 | The correction ledger comes from the original prompt; enhanced additions are never mandatory requirements. | 187 | met in planner (`requirement_planner.py`, `contracts.py`); strict repair per 276 (PLANNER-CONTRACT) | - |
| R-008 | A generate-then-correct product flow exists (generated image corrected against the original prompt). | 185, s10 scope (derived) | met (CPU): `generation_pipeline.correction` (GEN-CORRECT); live `not_run` | - |
| R-009 | Generators of evaluation images stay backend-neutral; R3-E2E images come from the FLUX.2 Klein Generations path (one model type on 8 GB). | 200a, 202e | in-progress: collector references approved 2026-10-11; FLUX delta merged; E2E live `not_run` | R3-E2E collector, R3-FLUX2-GEN |

## Editing

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-020 | Gemini editing adapter and a real local editing adapter with truthful, separate capabilities. | original README, R14, s10 | met (R1/R2) | - |
| R-021 | Local editing sits behind a versioned provider-neutral service; correction reaches local editors only through `/v1/images/edits`. | 7, 9, s10 | met ([architecture](../docs/architecture.md#scope-and-authority) line 82) | - |
| R-022 | Editing targets FLUX.2. | 185 | met for Klein mask edit (`correction.preservation`); live: GPU run 1 FLUX images-edit (profile D), later batch code needs requalification | - |
| R-023 | Dev (8 GB) uses FLUX.2 Klein first for generation and local edit and runs one model type in large tests; Qwen-Image-2.1 stays implemented and selectable; H200 needs Qwen and FLUX routes with live evidence. | 169a superseded on dev by 202e | met on dev (`correction.candidate_policy.ordered_service_ids`); in-progress H200 (unqualified, SDXL-only order) | R3-H200-PROFILE |
| R-024 | Qwen and FLUX.2 Klein routes use `native_only`; SDXL keeps `deterministic_composite`. | 153a, 154, 203a | met (CPU): FLUX and Qwen `native_only`, SDXL `deterministic_composite` (`correction.preservation`); live requalification pending | - |
| R-025 | Mixed preservation strategies are allowed in one ordered chain. | 156 | met (CPU): per-service strategies in `correction.preservation` | - |
| R-026 | `deterministic_composite` is a narrow visible exception (raw kept, inside approved mask only, hashes bound, zero mismatch outside). | 16, 19, s10 | met | - |
| R-027 | `policy.allow_global_edit: true` in dev and H200 profiles; source default false; key required. | 198b | met (CPU): `policy.allow_global_edit: true`; live requalification pending | - |
| R-028 | An approved global edit may auto-pass only when the verifier confirms the target and structural metrics (edge agreement, largest changed component) show no lost or added object; colour metrics exempt. | 153b | in-progress: semantic mode merged; auto-pass rule not traced to code | R3-SEMANTIC-DEFAULT (must add) |
| R-029 | FLUX.2 Klein references qualified (2-3 at 1024) on dev. | 157 | missing: dev FLUX route `max_reference_images` 0, `reference_generation.enabled: false` | none (G-07) |
| R-030 | Reference limits about 2 on dev and about 10 on a server. | 156, 207c | met (CPU) dev; H200 target 10 (R-180): `generation_pipeline.retrieval.total_reference_limit: 10`, routes unqualified | H200 task (G-01) |
| R-031 | Optional multi-pass reference editing: split by added object, previous output is next source, preservation against the original, verification per pass plus final, bounded, default off. | 199b | met (CPU): MULTIPASS accepted | R3-A3-MULTIPASS |
| R-032 | Object whose references exceed one pass: default refuse with precise reason; alternative subsets only non-mandatory references. | 199c | met (CPU): MULTIPASS accepted | R3-A3-MULTIPASS |
| R-033 | An unverified intermediate pass halts the chain. | 201(i) | met (CPU): MULTIPASS accepted | R3-A3-MULTIPASS |
| R-034 | Multi-pass default preservation is semantic; the outside-mask composite rule (pixels outside the union of per-pass masks from the original, zero mismatch) applies only when `deterministic_composite` is selected. | 201(ii) | met (CPU): MULTIPASS accepted | R3-A3-MULTIPASS |
| R-035 | All passes share one job-level extra-VLM-call budget. | 201(iii) | met (CPU): MULTIPASS accepted | R3-A3-MULTIPASS |
| R-036 | Editor artifacts: explicit project-local identity (family, variant, task, quantization, format) validated; no substitution. | s10 | met (R2) | - |
| R-037 | FLUX.2 Klein 4B and 9B are explicit identities; a 9B production route needs the licence acknowledgement. | 12, 13a | met in contracts; H200 variant undecided | Q-08 |
| R-038 | Pixel integrity: no reference paste, no hidden reinsertion or source copy. | R06, s10 | met | - |

## Correction semantics and retrieval

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-050 | Objects, attributes, counts, identity, relations, events, global context and negation; no clothing-slot or keyword core. | R01-R03, s10 | met in design; quality unmeasured; optional VLM negation judgement `negation_judgement` (R3-ADD-OPTIONS, CPU); live `not_run`; R3-COUNT-FIX (CPU): typed count observation, unknown never passes; R3-COUNT-REMOVE (CPU): automatic surplus removal of k VLM-selected instances; R3-COUNT-READING (CPU): 13-language count-claim grammar, T2 passes only on a typed M - k equal to the stored SAM count; live `not_run` | R3-E2E |
| R-051 | Missing objects use host-region or placement logic; placement grants insertion only with permission. | s10, 123, 137, 138 | met (F4, C2) | - |
| R-052 | A valid image yields a no-op without an editor call. | R10 | met | - |
| R-053 | An unresolved mandatory requirement prevents acceptance; unknown never becomes pass. | R09, original acceptance 13 | met | - |
| R-054 | Mandatory references and requirements are never dropped silently. | R20, s10, 199a | met (A3) | - |
| R-055 | Automatic reference retrieval from the prompt (top-k above threshold, image-index naming), also in current correction. | 155 | met (A1-A3 accepted, STATUS) | - |
| R-056 | A reference dropped by the route cap refuses the ADD; rights expiring within the horizon refuse it. | 199a | met | - |
| R-057 | Threshold calibration, live qualification, ADD synthesis on/off and `on_vlm_mismatch` versus `always` comparison. | 156, plan A4/A5 | missing from active queue ([IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) line 21 only) | none (G-06) |
| R-058 | Default `policy.preservation_mode: semantic`; `pixel_exact` selectable. | 187 | met (CPU): `policy.preservation_mode: semantic`; live requalification pending | - |
| R-059 | Per-route preservation `off`/`report`/`gate` (default off, gate only after calibration) plus a label round of about 30 bad rows per route. | 184, 191c | met (CPU): PRES-REPORT (`30d60eaf`); choices provisional per 273 | R3-PRES-REPORT |
| R-060 | Perception-oriented preservation metric redesign, pre-registered, then a small bad-case label round. | 169b | met (CPU): PRES-REPORT (`30d60eaf`) | R3-PRES-REPORT |
| R-061 | SAM 3 through Transformers `Sam3Model`/`Sam3Processor`. | R13, s10 | met | - |
| R-062 | Claude audit and verification refuse noncanonical EXIF orientation. | 194d | met (Claude provider) | - |

## Automatic mode and verification

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-070 | Fully automatic mode (no plan or candidate review), on/off by validated configuration. | 190a | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-071 | Automatic mode is ON by default in committed profiles now, before R3-E2E. | 199d, 202a (C1 resolved) | met (CPU): `correction.review.mode: automatic` | R3-AUTO-MODE |
| R-072 | An unverifiable result returns the best candidate as `completed_unverified` with reasons, never passed; the job never waits for a reviewer. | 192, 199d | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-073 | ADD without a qualified automatic count verifier returns `completed_unverified`, unless `count_verification.enforcement` explicitly relaxes generation or editor-placed ADD to `verifier_status` (decision 317(1); default required; correction F4 final counts always require it). | 194c, 317(1) | met (CPU): AUTO-MODE accepted; R3-COUNT-FIX (CPU): opt-in F4 attestation (I1-I3; since R-256 `count_verification.use: attest`) implemented; no profile sets it until the count-verifier qualification (R3-COUNT-VERIFIER-QUAL merged, CPU: gate enforced at load, settings and attestation; live run `not_run`; gate 308b/309: run-wide >= 60 distinct images, <= 1 false attestation); R3-COUNT-REMOVE: `review.automatic_count_removal` (enabled in the dev, H200 and example profiles; live `not_run`) | R3-AUTO-MODE |
| R-074 | Every human gate that can block a job (placement, plural approval, route authorization, SAM review, protected-evidence attestation, relation envelope, global evidence) has a defined automatic-mode outcome. | 186 (N068 focus), 191d, 192 | in-progress: placement, global, protected evidence automatic (`correction.review.automatic_*`); other gates not traced | R3-AUTO-MODE (must add) |
| R-075 | False-pass rate at most 5% on R3-E2E (auto-passed results the user labels not usable). | 192, 195 | in-progress: e2e arm A 0 of 5 completed (`planner_identity_missing`, GPU run 1); R3-COUNT-FIX (CPU): count families need a new false-pass measurement under V04/V05/GEN V02; `not_run` | R3-E2E |
| R-076 | Keep the Qwen self-check verifier only if the one-sided 95% Clopper-Pearson upper bound of the false-pass rate is at most 5% (k=0 needs N >= 59); else switch to Haiku by committed configuration (not a per-job cascade). | 191a, 198a | met (CPU): VERIFIER-SELECT a2 (`7686879e`); R3-COUNT-FIX (CPU): count evidence under V04/V05/GEN V02 is not yet qualified; `not_run` | R3-VERIFIER-SELECT |
| R-077 | Verifier independence setting `trust_all` / `model` / `provider`, `trust_all` default; evidence records the planner-verifier relation. | 196 | met (`config.py` config validation) | - |
| R-078 | DINO is a production service; family and variant selectable; DINOv3 compared with DINOv2. | 190d, 191d | met; merged into the R3 integration line (`6a246acc`) | R3 batch merge |
| R-079 | DINO standalone service profiles; `max_batch_size: 1` only with 2 or more effective workers. | 198c | met; merged into the R3 integration line (`6a246acc`) | R3 batch merge |

## VLM and cloud providers

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-090 | VLM selectable by validated configuration (family, model, artifacts); Qwen3.5-2B GGUF default on 8 GB. | 185, s10 | met (CPU): VLM-SELECT merged | R3-VLM-SELECT |
| R-091 | VLM via the `openai` library at the configured endpoint; managed loopback or explicit HTTPS external; no public fallback. | s10 | met | - |
| R-092 | Claude provider implemented like Gemini; model is a validated value (Haiku 5.5 default), per-model capabilities verified or refused. | 193 | met (Claude provider accepted, STATUS) | - |
| R-093 | Haiku roles: planner, audit, verification, prompt enhancement, R3-E2E VLM comparison, draft rater (never replaces the human label). | 189 | partial: audit role refused (`claude_audit.py` `claude-audit-unsupported`) | none for audit (G-09) |
| R-094 | Haiku spend: the user's monthly credit (USD 100 for 2026-10, shared by dev and Vast; every Claude call priced, evaluation included, 301b), paced to the month end, saving preferred; per-call caps 25/day per key (15 + 10) and 3 per job (replaces the 60-call evaluation cap). | 189, 202c, 296, 297 | met (CPU): call caps in R3-HAIKU-ESCALATION; monthly USD guard with even daily pacing in R3-HAIKU-USD-BUDGET (a3, Opus + Gemini ACCEPT); every Claude request priced in R3-USD-ALL-CALLS (301b, Opus ACCEPT; residual P3: legacy rows without timestamps over-count in every month); live spend checked in the GPU round | PM |
| R-095 | Claude call ledger through the configured SQLite driver chokepoint. | 198d | met (CPU): `claude_call_ledger.py` used by `claude_client.py`; SQLite chokepoint not re-traced | Claude provider follow-up |
| R-096 | Qwen versus Gemini planner comparison on R3-E2E with at most 40 successful Gemini calls. | 184 | planned | R3-E2E |
| R-097 | Stronger-model simulation only as labelled replay after the Qwen attempt. | s10 | met | - |

## Evaluation and quality

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-110 | Generation and editing reach leading-product quality (Nano Banana/Gemini, GPT Image, Seedream as the bar, not a head-to-head baseline) on pre-registered user-judged R3-E2E criteria. | 185, 191d, s10 | in-progress: e2e run 2 user judgement recorded; protocol live pending | R3-E2E + protocol |
| R-111 | Met first on the 8 GB dev profile, then qualified separately on H200. | 186 | in-progress (8 GB); planned (H200: routes added, unqualified) | R3-H200-PROFILE |
| R-112 | Targets: end-to-end usable >= 80%, generation usable 70%, requirement satisfaction 85%, repair 70%, preservation 85%, no-op 90%; observed rate over 50 prompts. | 186 (PM reading, pending confirmation) | planned; protocol file untracked | Q-09 |
| R-113 | A shortfall needs a written proof with cause (model, hardware, pipeline); never a relaxed gate. | 185, s10 | planned | R3-E2E report |
| R-114 | R3-E2E set: 40-60 prompts covering every violation class; 100-300 CC0/CC-BY/CC-BY-SA references from official APIs with a licence manifest; no scraped, identifiable-person, logo or LAION images; data under ignored `data/private/r3-e2e/`. | 182 (generator superseded by 185/200a) | in-progress | R3-E2E collector |
| R-115 | Downloaded references stay quarantined until a hash-bound review (Haiku batches within budget, else the user). | 200c | in-progress (collector answer 1) | R3-E2E collector |
| R-116 | Evidence classes stay distinct (unit, contract, replay, CPU/GPU/cloud live, quality, performance). | R18, s7 | met | - |
| R-117 | Every model precision is a validated configuration value; bfloat16 preferred where supported. | 179 | met (R3-PREC accepted) | - |
| R-118 | Performance (latency, memory) and H200 SLA are measured separately from quality. | original acceptance (Quality and performance; Completion levels) | missing: no R3 task | none (G-01) |

## Services and platform

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-130 | Each service deploys independently from its own profile; versioned network protocols; HTTPS and receiver-checked keys off loopback. | s8, R23 | met (R2 WP12) | - |
| R-131 | Every service accepts concurrent requests with non-sequential execution or reports real capacity. | s8 | partial: `max_concurrent_requests: 2` on services; measured overlap `not_run` | GEN-QI21 qualification |
| R-132 | 1-to-many GPU dispatch without source edits; never ignore a configured GPU. | s8, R24 | met in design; multi-GPU live `not_run` | H200 task |
| R-133 | Unload or stop as soon as the owned queue drains. | s8, R22 | met | - |
| R-134 | H200 profile carries qualified Qwen-Image-2.1 and FLUX.2 routes for generation and editing, plus the H200 VLM. | 169a, 185, 186, 188a | in-progress: H200 routes added, `production_qualification: none` | R3-H200-PROFILE |
| R-135 | Windows and Linux supported; platform artifacts never mixed. | s4, R21 | met; Linux live `not_run` | - |
| R-136 | All artifacts, caches and temp files under the project root. | s6 | met | - |

## Process

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-150 | `tasks/IMPLEMENTATION_PLAN.md` holds the detailed current plan. | s3 | met 2026-10-09: R3 table rebuilt from this register ([IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md)); update it with every decision | PM |
| R-151 | User decisions, PM proposals and agent findings stay distinct; a proposal never becomes a requirement without the user. | s13 | partial (G-13, G-15) | PM |
| R-152 | R3 code is pushed once at the R3 batch merge, then CI once. | 166, 175b | superseded (277) | PM |
| R-153 | Every brief ends with the agent brief footer. | 183 | met | - |
| R-154 | Lean live files and size budgets. | 165 | met | - |
| R-155 | At most 8 agents; at most 4 test commands (2 during GPU jobs). | 197 | met by limiter; agent slots per 233; Codex exception void since 209 | PM |
| R-156 | High-risk reviews use a Claude second reviewer (Opus, Sonnet) instead of Gemini. | 176c | missing: not verified, no evidence found | PM |

## Decision 202 (2026-10-09, user answers to the gap audit)

| Id | Requirement | Decision | Status | Owner |
|---|---|---|---|---|
| R-160 | Automatic mode ON by default in committed profiles now; unverifiable results return `completed_unverified`, never passed. | 202a (199d over 192/196) | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-161 | R3-E2E has 60 prompts so the 198a criterion (k=0 needs N >= 59 auto-passed) is attainable. | 202b | in-progress: collector built; e2e run 2 judged | R3-E2E collector |
| R-162 | Haiku's 60 calls are for evaluation only; the production verifier stays Qwen; the 198a bound is reported honestly. | 202c | met (CPU): VERIFIER-SELECT a2 | R3-VERIFIER-SELECT |
| R-163 | Missing-object (ADD) cases in automatic mode end `completed_unverified`; the user verifies them on a simple HTML review page. | 202d | met (CPU): `correction.review.automatic_add.review_page_enabled` (ADD-REVIEW-PAGE `1db6c8ba`) | R3-ADD-REVIEW-PAGE |
| R-164 | On the 8 GB machine large runs use one image model type, FLUX.2 Klein (lighter, less heat): E2E generation and dev editing order FLUX.2 first; Qwen-Image-2.1 stays implemented and selectable. | 202e (supersedes 200a, 169a on dev), 224d | met (CPU): `ordered_service_ids` FLUX first, `default_generator: flux2-klein` (R164 `058def84`) | R3-GEN-CONFIG |
| R-165 | Generate-then-correct is one product request (generation then automatic correction); separate Generations and correction APIs remain. | 202f | met (CPU): GEN-CORRECT; correction-on e2e `not_run` | R3-GEN-CORRECT-FLOW (G-05) |
| R-166 | Decision 188a parity applies to Qwen-Image-2.1 and FLUX.2 only (not SDXL or Gemini). | 202g | met (scope) | - |
| R-167 | H200 supports FLUX.2 Klein 4B and 9B selected by configuration; a 9B download or production route still needs the 13a licence acknowledgement. | 202h | in-progress: H200 profile a2 (`c868781e`) merged; live `not_run` | R3-H200-PROFILE (G-01) |
| R-168 | Quality protocol (186) confirmed: user-judged against Nano Banana, GPT Image, Seedream; 8 GB first, H200 separately; hash and track it before labelling. | 202i | planned | PM (G-14) |
| R-169 | H200 VLM is not fixed: several VLM families/models selectable by validated configuration; Qwen3.5-27B BF16 is one candidate; the committed H200 value comes from qualification evidence. | 202i, 204 | in-progress: H200 profile a2 merged; unqualified | R3-H200-PROFILE |
| R-170 | PM pending items approved: prompt enhancement off by default, plain fallback, 512 tokens / 30 s; Claude audit role unsupported; stop after 20 API errors (Gemini, Haiku); R2 authorization re-pin; Codex test-limiter exception with PM scheduling; collector parameters. | 202j | met (decisions) | PM |
| R-171 | Timing of `native_only` for Qwen/FLUX. | pending | superseded (203): R-172 | - |

## Decision 203 (2026-10-09)

| Id | Requirement | Decision | Status | Owner |
|---|---|---|---|---|
| R-172 | Qwen-Image-2.1 and FLUX.2 Klein routes use `native_only` now; outside-support drift is measured and recorded in report mode until 184 calibration; composite stays selectable; SDXL keeps composite; mixed route strategies allowed (156). | 203a (resolves R-024, R-171) | met (CPU): NATIVE-ONLY merged; live requalification pending | R3-NATIVE-ONLY |
| R-173 | GitHub Actions: CI-triggering pushes and workflow dispatch only while the user is present; docs-only pushes allowed. | 203b | met (policy) | PM |
| R-174 | E2E reference download while away: after independent review, at most 300 open-licence images, at most 600 MB, official APIs, quarantined, Haiku batch review within budget, flagged images to the user. | 203c | met: references downloaded and approved 2026-10-11 | R3-E2E collector |
| R-175 | 8 GB GPU qualification of FLUX.2 while away after review: small batches, one model, cool-down, stop on error/OOM, test slots 2. | 203d | in-progress: FLUX2-GEN merged; 8 GB live qualification `not_run` | R3-FLUX2-GEN |
| R-176 | Download the full reference set (up to 300); Haiku validates about 50 only (usage economy); the rest stay quarantined for the user's later review; hard cases are selected to test the pipeline; R3-E2E has 60 prompts (confirmed). | 205 | met: references downloaded and approved 2026-10-11 | R3-E2E collector |
| R-177 | Qwen-Image-2.1 licence (Qwen Research License, non-commercial) accepted for this project. | 206 | met (decision) | - |

## Decision 207 (2026-10-09, user briefly back)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-178 | Use the newest WeeLLM: `f9330d1` is upstream `main` HEAD (checked 2026-10-09); the PM installs it into `.venv` (decision 158 phase 2) at a point where no agent test run is in progress, before 8 GB GPU qualification. | 207a, 158 | planned | PM |
| R-179 | PM decisions approved: multipass required per-pass and final verification calls are normal calls, only extra calls draw on the job-level budget; FLUX global edit has its own guidance bound to global evidence; collector accepts CC0, CC-BY, CC-BY-SA only (no PDM-1.0), Wikimedia first; ADD page shows source and candidate side by side, `cannot_judge` excluded from false-pass counts. | 207b | met (CPU): MULTIPASS, FLUX2-GEN a2, collector merged | R3-A3-MULTIPASS, R3-FLUX2-GEN, collector |
| R-180 | H200 reference limit 10: the user reports testing it; profile value 10, still bound to live qualification evidence of each runtime before advertising. | 207c (refines R-030) | in-progress: H200 profile a2; Qwen3.8-27B selectable, routes unqualified | R3-H200-PROFILE |
| R-181 | The 60-prompt R3-E2E set (sha256 `470faa905aee3439e17acc24e26e26c85f53b67da5755afa6e270329e5f5eb6d`) is approved by the user. | 207d | met (decision) | R3-E2E collector |

## Decision 208 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-182 | The profile `policy.preservation_mode` is the default for a request that omits it; an explicit request value decides, in either direction; it never relaxes any other gate or permission. | 208 | met (CPU): semantic default merged | R3-SEMANTIC-DEFAULT |

## Decision 210 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-183 | The 202j R2 authorization fixture re-pin covers the two `planner_provider_id` renames and the five TF32 provenance fields, each attributed to its commit (`8b053a6`, `d937a46`); a recorded `qwen-local` authorization is still refused, never remapped. | 210a | met (residuals a1) | R3-INTEGRATION |
| R-184 | Prompt enhancement (186): `mode: off` in committed profiles (R-188); on failure use the plain prompt and record the cause; its own call budget (default 1, no repair); legacy keys refused with a migration message; an enhanced prompt is used only when existing validators prove the original requirements are preserved, with no extra model call; `draft_rater` out of scope. | 210b | met (CPU): VLM-SELECT a2 | R3-VLM-SELECT |
| R-185 | Collector acquisition: Commons admitted only when `License`, `LicenseShortName` and `LicenseUrl` agree on one allowlisted licence and version, with consistent `UsageTerms`/`AttributionRequired`/`Copyrighted`, empty `Restrictions` and no multi-licence sign; Openverse `license` and `license_version` (and `license_url` when present) agree; serial requests at 1 request/s; honour 429/503 and `Retry-After`, stop a source after repeated throttles and record an incomplete concept; raw rights stored per image; quarantine unchanged. | 210c | in-progress: e2e run 2 judged; arm B and correction-on `not_run` | R3-E2E |
| R-186 | Semantic F4: the gate is mode-free and returns `needs_review` with every reason for each unproven cell; in automatic mode an unproven global edit becomes `completed_unverified` (never passed) only after the mandatory pauses and only on production-eligible routes; technical `needs_review` stays nonterminal; automatic ADD handling belongs to R3-AUTO-MODE. | 210d | met (CPU): semantic default merged | R3-SEMANTIC-DEFAULT |

## Decision 211 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-187 | Amends R-184: prompt enhancement may make one extra VLM verification call that extracts a requirement ledger from the enhanced prompt with the existing ledger contract; the enhanced prompt is used only when that ledger is trusted and matches the original ledger on every requirement (objects, counts, attributes, identity, relations, negation, global context; raw spans excluded); any mismatch, invalid output, timeout or budget exhaustion falls back to the plain prompt with the cause recorded. Rewrite plus verification draw on the enhancement budget, with no repair call; enhancement stays `enabled: false` in committed profiles; verifiers keep judging against the original prompt's ledger. | 211 | met (CPU): `generation_pipeline.enhancement.ledger_check: additive`, wired; R3-COUNT-FIX (CPU): count reseed uses the plain ledger text; no change to enhancement | R3-VLM-SELECT |

## Decision 212 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-188 | Prompt enhancement mode is a validated configuration value: `off`, `caller_supplied` or `vlm`; committed profiles keep it off. The configuration chooses; a request cannot change the mode, and a request that sends an enhanced prompt when the mode is not `caller_supplied` is refused with a precise reason (never silently ignored). In `vlm` mode R-187 applies. In `caller_supplied` mode the request carries the plain prompt and the enhanced prompt; by default the enhanced prompt is trusted as is, and a configuration option (default: trust) can require the R-187 ledger-match verification instead. Evidence records the mode, the origin and both prompt hashes; verifiers always judge against the plain prompt's ledger. | 212 | met (CPU): `enhancement.mode` off | caller_supplied | vlm | caller_or_vlm, wired; R3-COUNT-FIX (CPU): no change to enhancement mode | R3-VLM-SELECT |

## Decision 214 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-189 | In automatic mode the runtime issues the per-job route authorization itself through the validated record path (actor automatic), only for configured production-eligible routes and their declared capabilities, expiring no later than the job deadline and bound to job, plan, source and configuration hashes; it never covers what an operator could not grant under the same policy and never mints relation, plural, placement, final-count or protected-evidence attestations. | 214 (D-A1) | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-190 | In automatic mode a human gate that fires before any candidate exists ends in an existing terminal non-success state with a gate-specific reason code; never `completed_unverified`, never passed, never waiting. | 214 (D-A2) | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-191 | The canonical Qwen VLM model id is `qwen35-2b` (wire alias, manifest destination, stored evidence), from one identity source for every consumer; stored `qwen35-2b` evidence stays valid. | 214 (D-V1) | met (CPU): VLM-SELECT a2 | R3-VLM-SELECT |

## Decision 215 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-192 | Committed automatic profiles declare `correction.review.automatic_protected_evidence: deployment_attests_no_masks`: the deployment owner declares once in configuration what the reviewer attests today (no protected masks); the declaration and its configuration hash are recorded in every automatic job's evidence; `refuse` stays available and fails closed. | 215 (Q1, D-A3) | met (CPU): AUTO-MODE accepted | R3-AUTO-MODE |
| R-193 | In automatic mode an ADD (missing-object) case does not end FAILED for want of a human placement decision: the system selects a placement from a bounded VLM proposal inside the approved host region and permissions, runs the edit and ends `completed_unverified` with reasons, never passed; the selection is recorded as automatic (actor, proposal, hashes), never as a human attestation; an empty or invalid proposal ends in a terminal non-success state (R-190). Implements R-163 and narrows R-189's "never mints placement" to human attestations. | 215 (Q2) | met (CPU): `correction.review.automatic_add` (AUTO-ADD `1db6c8ba`); limits provisional per 273; fallback-route re-plan `placement_fallback` (R3-ADD-OPTIONS, CPU); optional editor-placed ADD `placement_mode: editor_placed` on mask-free routes, `unverified` default, `visual` option (R3-ADD-EDITOR-PLACED, CPU; no mask-free FLUX.2 route qualified yet); live `not_run` | R3-AUTO-ADD |

## Decision 216 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-194 | Automatic ADD also supports un-hosted (open-background) placements: the proposal is bounded by the plan's approved edit region, the image bounds, validated geometry limits (area, aspect) and zero protected-mask overlap; outcome as R-193. | 216 | met (CPU): `automatic_add` area and aspect limits (AUTO-ADD) | R3-AUTO-ADD |
| R-195 | Automatic ADD supports counted, plural and ordinal requests ("add 3 apples", "add a second mug"): the VLM proposes exactly the requested number of non-overlapping placements, each validated as R-193/R-194, with no product limit on the count (decision 278): the count grammar reads 1 to 999 in digits and words, and only feasibility (area, aspect, non-overlap, protected regions) or a named protocol bound of the VLM reply (64 boxes, reason `automatic_add_reply_bounds`) can refuse it; a wrong number of proposals ends terminal (R-190); the result is `completed_unverified` (final count unverified), never passed; recorded as automatic selections, never as a plural attestation. | 216 | met (CPU): AUTO-ADD, amended by 278 (no product quantity cap); R3-COUNT-FIX (CPU): count observation and F4 for ADD; REMOVE-k split into R3-COUNT-REMOVE | R3-AUTO-ADD |

## Decision 217 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-196 | A fresh Linux GPU host (Vast.ai RTX 5090 sm_120 or L40S sm_89, about 4 hours) is prepared by scripts alone: preflight, project-local environment and caches, every dev artifact at its pinned revision with sha256, Linux runtimes; the time is spent qualifying every dev GPU service (VLM, SAM 3, FLUX.2 Klein, Qwen-Image-2.1, SDXL), one heavy model at a time, then the R3-E2E generation pass; results are labelled as that GPU, never 8 GB evidence. | 217 | in-progress: VAST-READY (`545ffbc4`) and VAST-B kit (`61c0ab7f`) merged; live run `not_run` | R3-VAST-READY |
| R-197 | SGLang (Diffusion) and vLLM (vLLM-Omni) are deployed properly on that host: separate project-local environments, pinned versions verified for the GPU and model, loopback service with a generated key, version and launch identity recorded, clean stop with VRAM release, qualified through the project's qualification path before any profile advertises them; an unsupported combination is reported, never substituted. | 217 | in-progress: Vast kit merged; live run `not_run` | R3-VAST-READY |
| R-198 | Only the Hugging Face token is placed on the rented host (in its project .secrets/); steps that need Gemini or Anthropic keys are `not_run` there. | 217 | met (CPU): Vast kit merged; live run `not_run` | R3-VAST-READY |
| R-199 | The reference collector's Wikimedia/Openverse User-Agent contact is the email the user supplied in decision 217 (kept in the ignored local collector configuration). | 217 | met: collection done | R3-E2E |
| R-200 | R-187 ledger comparison stays strict (any requirement text difference falls back to the plain prompt) until R3-E2E evidence justifies loosening it. | 217 | met (CPU): VLM-SELECT | R3-VLM-SELECT |

## Decision 218 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-201 | The Vast host profile selects Qwen3.8-27B GGUF 2-bit (unsloth/Qwen3.8-27B-GGUF, pinned commit and sha256, with its mmproj) as the VLM through the existing VLM selection configuration with its own canonical model id; the committed dev profile keeps Qwen3.5-2B. User-confirmed: UD-Q2_K_XL weights (9.83 GB) with mmproj-F16. A llama.cpp release that supports the architecture is required; otherwise unsupported, never substituted. | 218 | in-progress: Qwen3.8-27B selectable by config; live `not_run` | R3-VAST-READY |
| R-202 | The Vast host is an NVIDIA L40S (48 GB, user-confirmed); its profile fits within a validated hard 45 GB VRAM budget (VLM weights, projector, KV cache at the configured context, plus any co-resident image service); on a card with less memory the budget is capped by the physical card minus headroom. | 218 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |

## Decision 219 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-203 | The reference collector stores scaled renditions from the official source API (Commons `iiurlwidth`/`iiurlheight`) with a validated, configured long side (user value 1536 px), binding the original's API hash and the rendition's sha256; the 55 full-size originals of the first run may be deleted and re-collected within the same 600 MB / 300-image limit. | 219 | met: 216 renditions stored (decisions 228, 230) | R3-COLLECTOR-YIELD |
| R-204 | The collector licence rule may accept a candidate whose rights fields name the same single allowlisted licence and version after normalisation (different spellings of one licence); genuinely different licences, restrictions or unverifiable rights stay refused; an independent review passes before any download. | 219 | met: collector a7 to a9 reviewed | R3-COLLECTOR-YIELD |
| R-205 | Automatic mode at the job deadline: a hard refusal ends `FAILED`; a deliverable candidate ends `completed_unverified` (never passed), not `TIMED_OUT`. | 219 | met (CPU): AUTO-MODE a2 | R3-AUTO-MODE |
| R-206 | The original prompt's requirement ledger is produced once per request by the requirement planner (shared with verification) and is not charged to the R-187 enhancement call budget. | 219 | met (CPU): ENHANCE-WIRING merged | R3-ENHANCE-WIRING |

## Decision 220 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-207 | A Commons file dual-licensed GFDL plus an allowlisted CC licence is accepted under the CC branch only when the CC licence is explicitly offered as an alternative; both licences are recorded in the manifest. | 220 | met: collector a7 to a9 reviewed | R3-COLLECTOR-YIELD |
| R-208 | Jurisdiction ports of an allowlisted CC licence and version (for example CC BY-SA 3.0 DE) are accepted for internal evaluation; the port is recorded in the manifest. | 220 | met: collector a7 to a9 reviewed | R3-COLLECTOR-YIELD |
| R-209 | A `Permission` field holding only standard boilerplate pointing to the licence section ("See below", "see license section") or a Wikimedia VRT ticket confirmation is accepted when every licence field still names one allowlisted licence; any other `Permission` text and any `DeletionReason` stay refused. | 220 | met: collector a7 to a9 reviewed | R3-COLLECTOR-YIELD |

## Decision 221 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-210 | The Vast host session is planned for about 6 hours (setup, qualification of every dev GPU service including SGLang and vLLM, then the R3-E2E pass), with a cut order for overruns. | 221 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |
| R-211 | The Vast run plan includes an SDXL inpainting GPU smoke (pinned `sdxl-inpaint` manifest). | 221 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |
| R-212 | FLUX.2 Klein 9B (gated, non-commercial) stays out of the Vast inventory; FLUX.2 Klein 4B only. | 221 | met (CPU): Vast kit merged | R3-VAST-READY |

## Decision 222 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-213 | The Vast host uses the same model versions and formats as the dev machine: GGUF for Qwen-Image-2.1, FLUX.2 and the Qwen3.8 VLM; bf16 for the embedding model and SAM 3. | 222 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |
| R-214 | For SGLang and vLLM-Omni, research from primary sources whether each runtime loads GGUF weights for Qwen-Image-2.1 and FLUX.2 Klein; use GGUF where supported; where not, document it and choose the smallest supported, documented format or quantization (for example online FP8) that fits the 45 GB cap, never an unpinned or relabelled checkpoint. | 222 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |
| R-215 | Qwen-Image-2.1 on vLLM-Omni may use the unmerged pull request vllm-project/vllm-omni#7759 pinned to an exact commit (with the vLLM version its recipe names), labelled unreleased and dev-only. | 222 | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY |

## Decision 223 (2026-10-09)

| ID | Requirement | Source | Status | Owner |
|---|---|---|---|---|
| R-216 | The Vast host is rented only after the editing pipeline, the generation pipeline (R-219, with generate-then-correct R-165) and reference retrieval are code-complete, reviewed, and pass a live run of about 5 R3-E2E prompts on the 8 GB dev GPU. | 223a | in-progress: batch merging; live 8 GB run of about 5 prompts `not_run` | PM, R3-VAST-READY |
| R-217 | Qwen-Image-2.1-Turbo (`DogukanUrker/Qwen-Image-2.1-Turbo-GGUF`, file `qwen-image-2.1-turbo-Q4_K.gguf`, 4,050,916,384 bytes, base `Qwen/Qwen-Image-2.1-Turbo`, 8-step distilled, cfg 1.0, its own sigma schedule) is an optional, separately validated variant: the dev machine keeps the current Q4_K_M; the Vast host uses Turbo for speed. Download only after research confirms the runtime loads its key layout and schedule with compatible companions (text encoder, VAE), pinned to an exact revision and sha256; if unsupported, report it and never substitute another file. | 223b, 223c | in-progress: Vast kit merged; live `not_run` | R3-VAST-READY (research) |
| R-218 | Decision-198 verdict counts false passes per automatic pass (user choice A); the report also shows the per-prompt rate. | 223d | met (CPU): VERIFIER-SELECT a2; R3-COUNT-FIX (CPU): count-family false-pass rows need requalification (V04/V05/GEN V02); `not_run` | R3-VERIFIER-SELECT |
| R-219 | Generation pipeline (restates decision 155 for generation; previously implemented only in correction): the user prompt is queried against the reference database for the top-k keywords, each keyword yields its top-m reference images above threshold; when prompt enhancement is on, the configured VLM receives the prompt plus the retrieved references and writes the enhanced prompt (R-187/R-188 checks apply); the image model then generates from the enhanced prompt (else the plain prompt) plus the retrieved references through its reference-conditioned path; with no reference above threshold it generates from text alone as usual. k, m and thresholds are validated configuration; references are named by image index. | 223e (155, 186) | met (CPU): `generation_pipeline.retrieval` (GEN-RETRIEVAL); committed `mode: "off"` | R3-GEN-RETRIEVAL |

## Decision 224 (2026-10-09, after the pipeline requirements audit)

User words are quoted from the transcripts cited in [PIPELINE_REQUIREMENTS_AUDIT_2026-10-09.md](PIPELINE_REQUIREMENTS_AUDIT_2026-10-09.md); 224a-224f are the answers of 2026-10-09 to the audit questions.

| ID | Requirement | User words | Source | Status | Owner |
|---|---|---|---|---|---|
| R-220 | A generation request may name its generator (Qwen-Image-2.1, FLUX.2, Gemini when enabled), else the profile default; a failure is never rerouted to another generator. | "Đúng rùi nha default bạn dùng con qwen image 2.1 nha cho cả generator và edititng nha" (2026-10-01) | 2026-10-01 answers, R-005 | met (CPU): `generation_pipeline.default_generator`, `generators.*` (GEN-CONFIG) | R3-GEN-CONFIG |
| R-221 | Several images per request: `n` defaults to 2 in profiles; no fixed product maximum in code; each profile sets a technical limit from VRAM, deadline and queue capacity, and a request above it is refused with a precise reason; automatic best-of-n ranking returns the best first with the ranked candidates, plus a manual selection option. | "nếu dc bạn sinh nhiều ảnh mỗi request nếu dc nha"; "Không có tối đa nha chỉ có mặc dịnh là 2 nha" (2026-10-01); "Mặc định 2, giới hạn theo máy trong config" (224f) | 2026-10-01, 224f | in-progress: `n.default: 2`, dev `n.max: 4` (R-233); ranking not traced | R3-GEN-CONFIG, R3-GEN-CORRECT |
| R-222 | Generation acceptance is automatic: VLM verification against the original prompt and the references plus an automatic identity metric; never a pass when unverifiable. | "còn độ đo này tui muốn bạn làm auto nha" (2026-10-01) | 2026-10-01, 185 | met (CPU): GEN-CORRECT | R3-GEN-CORRECT |
| R-223 | Gemini is an optional cloud generator selected by configuration, only under `policy.allow_cloud`, within the approved Gemini call budget. | "7. Có nha" (2026-10-01); "Có, tùy chọn qua cấu hình" (224c) | 2026-10-01, 224c (corrects 202g) | met (CPU): GEN-GEMINI merged | R3-GEN-GEMINI |
| R-224 | Ideogram 4.5: adapter interface design note only until weights exist. | "8. Đúng rùi nha" (2026-10-01) | 2026-10-01 | missing (low priority) | design note |
| R-225 | Generation reference cap overflow follows correction: at least one image per keyword by score first, then extras; when not every keyword fits, the lowest-scoring keywords are dropped with the reason recorded and generation still runs. | "Như bước sửa: ≥1 ảnh/keyword theo điểm" (224a) | 224a (resolves 2026-10-01 #6 vs 156) | met (CPU): GEN-RETRIEVAL | R3-GEN-RETRIEVAL |
| R-226 | Generation enhancement with references: the VLM receives the prompt and the reference images and may add non-mandatory details from the references; mandatory requirements still come from the original prompt's ledger; a rewrite is rejected (plain prompt used, cause recorded) only when it drops, changes or negates an original requirement (objects, counts, attributes, identity, relations, negation, global context); final verification judges against the original prompt. Amends R-187/R-200 for generation. | "có thể nhờ con VLM từ những bức ảnh reference + prompt để tạo ra final prompt cho từng model nha" (2026-10-01); "lấy prompt + reference để VLM nó edit ok hơn" (2026-10-09); "Cho thêm chi tiết không bắt buộc" (224b) | 2026-10-01, 223e, 224b | met (CPU): `prompt_enhancement.py` passes `images=tuple(references)` to the rewrite call | R3-ENHANCE-WIRING |
| R-227 | Retrieval keyword source is a configuration option, default the original prompt; the option may add keywords from a caller-supplied enhanced prompt (non-mandatory, ranked after original keywords). | "truy vấn thêm đối tượng nếu có từ prompt/enhance prompt" (2026-10-01); "optional nha default prompt gốc" (224e) | 2026-10-01, 224e | met (CPU): GEN-RETRIEVAL | R3-GEN-RETRIEVAL |
| R-228 | On the 8 GB machine the R3-E2E images are generated with FLUX.2 Klein (less heat); Qwen-Image-2.1 stays selectable and is the main generator on servers. | "Dùng qwen image 2.1 chính nha" (2026-10-08 23:10); "FLUX.2 Klein trên 8 GB" (224d) | 224d (confirms R-164, R-009) | in-progress: dev `default_generator: flux2-klein`; E2E live pending | R3-E2E |
| R-229 | Generation when the retrieval service is unavailable (not 'no match'): generate text-only, record `retrieval_unavailable`, and cap the outcome at unverified/NEEDS_REVIEW, as in correction; never reported as a pass. | "Tui ok với solution này nha" (2026-10-09, approving the PM proposal) | 225 | met (CPU): GEN-RETRIEVAL | R3-GEN-RETRIEVAL |
| R-230 | Collector licence allowlist: CC0-1.0 and CC BY / CC BY-SA versions 2.0, 2.5, 3.0 and 4.0 (with allowlisted jurisdiction ports); public domain marks stay excluded (R-179); NC/ND never. | "Tất cả luôn nha" (2026-10-09, answering whether to accept CC BY/BY-SA 2.0, 2.5, 3.0) | 226 | met: collector a9 reviewed | R3-COLLECTOR-YIELD a3 |
| R-231 | Enhancement mode `caller_or_vlm` (selected by config; existing modes stay): a caller-supplied enhanced prompt is used when present, otherwise the VLM enhances from the original prompt plus the reference images. Amends R-188 for this mode only. | "Thêm chế độ caller_or_vlm" (227a, 2026-10-09); "với enhance prompt lấy từ enhance prompt input (nếu có) còn ko lấy prompt + reference để VLM nó edit ok hơn" | 227a | met (CPU): ENHANCE-WIRING | R3-ENHANCE-WIRING |
| R-232 | Cloud Gemini generator: matched references are NOT sent by default (text-only; a job with matched keywords is capped unverified); an optional config mode sends rights-checked references. | "Mặc định không gửi, có option bật" (227b) | 227b | met (CPU): GEN-GEMINI | R3-GEN-GEMINI |
| R-233 | Generation defaults: correction runs after generation only when the result did not pass (`correct_when: not_passed`); committed profiles keep the generation pipeline and retrieval disabled until the live run qualifies them; dev `n.max` is provisionally 4, re-measured on the live GPU run. | "Đồng ý cả 3" (227c) | 227c | met (CPU): `generation_pipeline.correction.correct_when: not_passed`, `enabled: false`, `n.max: 4` | R3-GEN-CONFIG, R3-GEN-CORRECT |
| R-234 | Reference set: the 234 admitted references from live metadata run c are accepted; no further yield round. Condition: every concept that needs references keeps at least one admitted reference after download. | Tui (quote truncated in source) | 228 | met: references accepted 2026-10-11 | R3-E2E collector |
| R-235 | FLUX.2 Klein reference-image limit is configurable (validated, in profiles, override and refusal tests); provisional default 4 until a primary source or live measurement sets it. | Cứ (quote truncated in source) | 229 | met (CPU): FLUX `max_reference_images` validated config (4); `flux_reference_ceiling` 1..4 default 3 (R3-ADD-OPTIONS); a higher limit needs a live report, `not_run` | R3-GEN-RETRIEVAL |
| R-236 | Claude Haiku 5.5 escalation VLM (cloud, explicit): when the local VLM (Qwen3.5-2B on 8 GB, Qwen3.8-27B on Vast/H200) fails, the request escalates to Claude Haiku 5.5 for all four roles (planner, prompt enhancement, verification, correction audit), each with its own switch. Triggers: (a) per request after the bounded local attempt (one call plus one schema repair) still fails on response, schema, untrusted ledger or unverifiable verification; (b) a configured failure-rate window routes later jobs to Claude. Haiku 5.5 only. Budget: at most 3 Claude calls per job and at most 25 per day per API key, split 15 for the 8 GB host and 10 for the H200 (decisions 294, 296a; the user raises it when a reason is given); failure-rate window: switch later jobs to Claude when the local VLM fails in at least 50% of the last 10 jobs, returning to the local VLM after those 10 jobs (all three values configurable); calls that return no response are not counted against the call cap, API errors keep the stop-after-N limit. Planner escalation with one strict repair is on by default in the 8 GB generation profiles (decision 296d; a request may set `allow_cloud` false); the H200 profile and `dev.yaml` keep it off. Every escalated result is labelled and keeps the local failure evidence; never silent. | "1, Cả 4 nha 2. cả 2 nha 3. haiku 5.5 thui nha 4. 3 tối đa 20 nha (ko tính haiku fall fail ko trả respone ...) 5. Đúng rùi nha" | 236, 294, 296 | met (CPU): CLAUDE-ESCALATION (`101b3d14`); R3-HAIKU-ESCALATION (a3, Opus + Gemini ACCEPT): planner default-allow on 8 GB, 8192 output, cause attribution; live run in the GPU round | R3-CLAUDE-ESCALATION |
| R-237 | Test order: qualify on the 8 GB machine first, then Vast; keep local live tests few. The first live generation run uses the local Qwen VLM only (no Claude escalation) to measure local failures. | "test trên máy 8GB ok trước thì đẩy lên vast nha với mấy local test ít lại thui"; "qwen trước nha" | 236 | planned: 8 GB live run, then Vast | PM, R-216 live run |
| R-238 | Licence duties in generated-result provenance are conditional: a result records the licence and attribution or ShareAlike duty of a reference only when a reference carrying that duty was actually used; references without duties (the user's own images, which will dominate the store) add nothing; no generic licence metadata on every output. Reference rights stay exactly `index_text` and `use_as_editor_input` for CC BY, CC BY-SA and CC0. | "Ghi chú nha nhưng database của tui sẽ dùng chủ yếu ành của tui nên sẽ khác ý để metadat hơi kỳ á"; rights: "Đồng ý" | 240 | in-progress: GEN-PIPELINE and collector merged; provenance rule not traced | GEN-PIPELINE, COLLECTOR |
| R-239 | Number-word sense disambiguation in the generation keyword gate, every language (`ba`, `năm`, `hai`, `Henry VIII`, `top hat` and similar over-blocks): the sense comes from the trusted VLM requirement ledger (no extra VLM call); deterministic rules only cross-check unambiguous count or index forms; disagreement, an untrusted ledger or an unknown sense refuses (fail-closed); pre-mortem first. | "Làm ngay"; "sao bạn ko dùng vlm phân loại nhỉ tại nếu kiểu bộ lọc tui thấy rule base á"; "Câu 3 ok nha" | 240, 242 | met (CPU): R239 and R239-HARDEN | VOCAB follow-up |
| R-240 | Verification escalation merge: per check, the stricter verdict wins; Claude fills only checks the local verifier could not verify; a local FAIL with a Claude PASS is a disagreement that never passes and is recorded as evidence; during test and e2e runs the PM opens and reviews every disagreement and records which verifier was right; relaxing the rule needs a new user decision. | "nếu bất đồng thì bạn mở ra thử và review á"; chose "Không pass + PM tự xem" | 242 | met (CPU): CLAUDE-ESCALATION a2 | CLAUDE-ESCALATION a2 |
| R-241 | Generation job interruption policy is configurable: `fail` (default; an interrupted job becomes a terminal non-pass on restart) or `resume` (continue from the last durable stage with every binding re-checked; never reuses stale evidence or leases). | "Cho 2 optional trong config cái này nha nhưng default là ghi thất bại nha" | 245, 246 | met (CPU): `generation_pipeline.store.interruption_policy`, `max_resumes_per_job` (GEN-RESUME) | GEN-PIPELINE (fail), GEN-RESUME (resume; decision 246 details) |
| R-242 | The user's own reference images are user-owned: no licence duties, usable by the local pipeline, sent to a cloud provider only when the user enables it for that image; downloaded references keep their licence duties frozen at job start. | "Nếu ảnh của tui thì sao tui thấy concern à ảnh bạn tải chỉ là tui muốn test pipeline thui á" | 247 | planned: postponed, wiki references kept for now (decision after 247) | USER-OWNED-REFS (verify, then fix if needed) |
| R-243 | Claude verification escalation (decision 236) also applies to generation, with the shared per-job cap, day share and disagreement rules. | "Nối vào sinh ảnh" | 247 | met (CPU): GEN-VERIFY-ESC | GEN-PIPELINE follow-up |
| R-244 | Tag-style prompts go through the VLM planner like any prompt so they can pass automatically (no planner-less shortcut). | "Cho qua VLM planner" | 247 | met (CPU): GEN-PIPELINE | GEN-PIPELINE follow-up |
| R-245 | The generator prompt length budget uses the selected generator's real tokenizer from its local model snapshot (no byte-count proxy) before the 8 GB e2e run. | "Cần tokenizer thật ngay" | 247 | met (CPU): GEN-TOKENIZER (`ef6a189e`) | GEN-TOKENIZER |

## Decisions 276-278 (2026-10-11)

| ID | Requirement | User words | Source | Status | Owner |
|---|---|---|---|---|---|
| R-246 | Planner repair is strict: a repaired ledger is trusted only if every non-entity item (attribute, count, negative, relation, identity) of the first resolved reply keeps its kind and span; otherwise `needs_review`. | "Tui thấy ok với quyết định đó nha" | 276 | met (CPU): PLANNER-CONTRACT (`12e52988`); live requalification pending; R3-COUNT-FIX (CPU): planner contract unchanged; count numbers read by the application | R3-PLANNER-CONTRACT |
| R-247 | The PM runs GitHub Actions when needed without asking, but rarely; the repository is public only during a run and private again when no run is in progress (270). | "bây giờ nào bạn chạy thì cứ chuyển repo sang public và xong thì chuyển về private ... khuyến khích check github action ít thui tại tốn time" | 277 | met: PM process | PM |
| R-248 | No product cap on any user-requested quantity (objects, placements, images, ordinals); a request may end unsupported or unverified only for a named capability, feasibility or protocol limit, never a silent policy cap. Paid-call budgets come from other decisions (189, 236). | "ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok" | 278 | met (CPU): QUANTITY-CAPS (`e003e160`); live requalification pending; R3-COUNT-FIX (CPU): no quantity cap added; counts above 999 are unreadable, hence unverifiable | R3-QUANTITY-CAPS |
| R-249 | Latency: each image of the editing flow and of the generation flow completes end to end in under 40 s at p95 with models already loaded, on the normal path where the first edit or generation passes (extra edit rounds are reported, not bound); binding on the H200, first measured on an L40S profile and reported separately; stage timings are measured before any optimization. | "sợ thực tế toàn pipeline tui cần dưới 40s á"; "Trên H200 nha ... cho mỗi ảnh từ đầu đến cuối nha"; "A"; "Dùng p95 nha" | 283b, 284, 285 | planned: stage timings in the FLUX-only GPU round; L40S profile and optimization tasks to plan; R3-COUNT-FIX (CPU): optional count-reseed rounds are outside the normal-path latency and unmeasured | PM, R3-LATENCY (to plan) |
| R-250 | Generation reference retrieval has an optional VLM verification of the retrieved references against the original request (for example a reference showing an object the request negates is dropped), selectable by validated configuration, on by default. | "nên thêm nhưng có optional là chọn nha"; "Default bật nha" | 284, 285c | planned | R3-REF-VERIFY |
| R-251 | Every model's output-token (max new tokens) limit and the planner attempt cap are validated configuration; output limits default to 8192, attempts to 4; a context window that cannot hold the limit fails validation, never a silent clamp. | "có cho set max_new_token của tất cả model qua config ko nhỉ ... với số lần thử tối đa là 4 tui ok nhưng có config"; "đặt tất cả là 8192 nha" | 298a, 299a | met (CPU): R3-TOKEN-CONFIG (Opus ACCEPT); managed VLM context 28672, 8 GB VRAM measured in the GPU round | GPU round |
| R-252 | Edit batching: one editor request carries at most a configured number of plan edits (per editor, default 5); more edits run as chained passes with the fewest passes and balanced sizes (6 -> 3+3), coupled edits in one pass, per-pass and final whole verification; default for all editors and every kind of user-requested edit (add, remove, change, replace, attribute, style), not only ADD or REMOVE; a counted removal is one edit and shares a pass with other edits (302b); several counted removals per plan run automatically, and a multi-pass count result passes on a correct whole-verification count (303); two change-form removals of one target merge into one removal of k1 + k2, and overlapping removals run without refusal, decided by the count and keep checks (306), also within one removal (307). | "A tui nghĩ gộp nha"; "B tui nghĩ làm luôn nha ko từ chối"; "Có config nha max là nhiều request edit default 5 nha nếu quá thì lấy ảnh edit lần 1 edit lần 2 (ví dụ user request 6 mà max là 5 chia ra thành 3 3 nha ...)"; "Ok hết nha" | 301d, 302b, 303, 306, 307 | met (CPU): R3-EDIT-BATCHING + R3-MERGE-EDITBATCH (Opus + Gemini ACCEPT); pass timing calibration in the GPU round | R3-EDIT-BATCHING |
| R-253 | Measured methods: relative count forms run method B (independent SAM source count cross-checks the verifier, default) or A (unverified) by config; every job records per-stage timings; an e2e report compares method variants on one prompt set (p50/p95 latency, pass, unverified, false-pass rates); a stored SAM source count is reused; the same selectable-method frame covers the other speed-versus-certainty trade-off points. | "cả 2 nha nhưng default là B nha ... biết có kịp target ko á với từng method á"; "1. ok làm cả 3 nha 2. tui nghĩ làm chung nha để biết số liệu á" | 304, 305 | met (CPU): R3-METHOD-METRICS `f5fbf94b` (Opus + Gemini ACCEPT); B active only with `count_verification.use: attest` (R-256) after the GPU-round count-verifier qualification; edit prompt set awaits user registration | R3-METHOD-METRICS |
| R-254 | Paid-call budgets and their ceilings are validated configuration, not source constants (user decisions 312c, 314(1), 322): `claude.escalation.budget.max_calls_per_key_per_day` (every committed profile sets 25), `max_calls_per_day` (this host share, cannot exceed it), `max_calls_per_job` (3), the Claude ledger role limits (`max_successful_calls` 60, `max_api_errors` 20, `escalation_window_seconds` 86400), the Gemini per-role limits (`editor.gemini.max_calls_per_run` 5, `requirement_planner.gemini_planner_logical_call_limit`, `gemini_reference_evidence_logical_call_limit` 6, `vlm_diagnostic.max_paid_calls` 25), `correction.cloud_budget.max_planner_logical_calls` and `max_editor_logical_calls` (1 in every committed profile), the count-reseed rounds/size/draws and the WP8 generation deadline and slowdown factor are required profile fields with no default and no hidden source clamp (committed numbers unchanged); the only source bound on a Gemini limit is the SQLite 64-bit storage range; the USD guard is unchanged. Claude `sdk_max_retries` 0, `max_attempts_per_call` 1 and `retry_ambiguous_outcomes` false stay fixed (no hidden paid calls). The cloud logical-call counts are editable, but the planner fallback and each cloud editor route consume one reserved logical call, so a count above 1 is refused by name (`CloudLogicalCallCapabilityError`) at every builder of a cloud planner or editor (correction runtime and coordinator settings, both routes, `requirement_audit_runtime_from_settings`, `gemini_adapter_settings_from_runtime`, both Gemini probes) until a route really reserves and sends N calls (capability-bound; PM decision pending user review). | "làm config giới hạn ngày luôn"; "tui nghĩ hằng số này dc config thì ok nha nhưng 25 thì ok" | 296a, 312c, 314, 322 | met (CPU): R3-DAY-CEILING (review pending) | R3-DAY-CEILING |
| R-255 | Material settings are declared in every committed profile: no hidden source default for a deployment, resource or quality choice (segmentation and execution runtime, ADD placement keys, FLUX reference ceiling, adapter and client limits, restore resample, host-match IoU, relation envelope ceiling, keyword-gate windows, language tables, llama source-build deadline); a missing key is refused and today's value is written into each profile. Disabling a language only makes a check stricter: a disabled numeral language is still read but leaves the count unverified, the gate has no language switch, and the language tables are root-relative, contained, digest-verified and bound into the evidence implementation hashes. | "về vấn đề count này tui thấy bạn lại hard config rùi đấy ... list ra nha"; "1 ok 2 ok 3 làm theo đề xuất của bạn nha" | 314 | implemented (CPU): R3-EXPLICIT-CONFIG, awaiting review; ignored local profiles need the new keys | R3-EXPLICIT-CONFIG |
| R-256 | The count verifier is a configured route (`vlm`, `claude`, `sam`, `agreement` or `none`) (one `count_verification` block for generation and correction); a route attests a count only with its own bound, passing qualification report of that route kind and identity, only for claims whose language set the report read (317(2)); `none` skips count checks and every COUNT requirement ends `completed_unverified`; requiring the route in generation and editor-placed ADD is optional, default required (317(1)); method A stays selectable and method B's SOURCE counter is selectable, never the route's own counter (317(3)); the automatic ADD flow (boxes and editor_placed) goes through the route (320(4)). | "cái option validate đếm này cũng config nên tui nghĩ ko nên đặt quá cứng"; "Ok nha thêm optional là ko đếm cũng ok á"; "1. optional nha tui nghĩ bắt buộc default nhưng cần thực nghiệm mới biết dc"; "2 ok nha"; "3. Tương tự câu 1 nha cho optional mà cái này dùng dc cà vlm nữa mà nhỉ" | 313, 316, 317, 318, 320(4) | partially met (CPU): R3-COUNT-ROUTES slice 1 (block, refusal of the old keys, report /2 with /1 read as vlm, language scope, generation and ADD enforcement; `vlm` attests); slice 2 (claude, sam, agreement readers and runners, Claude ledger role, VLM English concept for SAM) not started; live qualification `not_run` | R3-COUNT-ROUTES |
| R-257 | Policy choices are validated configuration (user decisions 315, 319-321, 329): optional requirement and preservation checks are `block` or `advisory` (default `block`); the planner chain is an ordered list of one primary and at most one fallback, a Gemini primary included; Gemini and Claude transport retries are counted, default 0; widening permissions (pose, layout, global edit, partial result) are required deployment keys, off in the generation-to-editing flow; `policy.allow_partial_result` is required with no source default and a partial result is delivered only as `completed_unverified`, never a pass; a warm pool is an explicit `warm_pool` block for SAM 3, the SDXL editor and the execution pool over the managed Qwen replicas, off in every committed profile, with lease protocol `gpu-lease/2` and contention release on a shared GPU; the Gemini and Claude model lists are approved lists and the editor backend is a registry. | User wording is kept verbatim in the decisions index rows 315, 319, 320, 321, 329 | 315, 319, 320, 321, 329 | implemented (CPU): R3-POLICY-CHOICES (review attempt 2 fixed F1-F4); live GPU warm run, `gpu-lease/2` across real processes and the Linux flock race `not_run`; ignored local profiles need `policy.allow_partial_result` and the other new required keys | R3-POLICY-CHOICES |

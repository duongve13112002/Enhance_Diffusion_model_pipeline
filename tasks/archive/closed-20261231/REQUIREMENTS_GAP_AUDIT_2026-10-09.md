> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Requirements Gap Audit 2026-10-09

Independent read-only audit (Claude Opus 5.5) of decisions 1-201 against the plan, PM state, briefs, specs and the R3 integration code. Register: [REQUIREMENTS.md](REQUIREMENTS.md). Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md).

- Evidence classes: **U** = user decision text (DECISIONS_INDEX row or archived wording); **P** = PM proposal or PM-written file; **A** = agent finding or agent-written spec; **C** = code or configuration inspection. Nothing was executed; no test was run.
- `INT` = `.tmp/worktrees/r3-integration` at `1173d30` (merge in progress, unpushed). `main` = `0858dae`. `PMS` = `.tmp/pm-state/`. `BR` = `.tmp/codex-prompts/`.
- Severity: P0 wrong product behaviour shipped; P1 requirement missing from the plan; P2 narrowed or deferred without approval; P3 wording.
- Counts: **P0 0, P1 7, P2 8, P3 8** (23 gaps), 10 decision conflicts, 12 user questions. P0 is 0 because no R3 code has been pushed since decision 153.

## Gaps

### P1: requirement missing from the plan

| Gap | Req | Decision text (U) | What was done instead | Correction |
|---|---|---|---|---|
| G-01 | R-134, R-111, R-023 | 169a "H200 needs a Qwen route and live evidence first"; 186 "then qualified on H200 separately"; 185 "editing targets FLUX.2" | INT `configs/linux-h200.yaml:694` orders only `[sdxl-images-edit]`, and SDXL there is not qualified (`:357-359`). Generation is a `vllm_omni` placeholder at `example.invalid` (`:847`). Claude is disabled (`:802-845`). No queue, plan or PROJECT_CONTEXT row owns an H200 profile task (C, P). | New task R3-H200-PROFILE: Qwen-Image-2.1 and FLUX.2 generation and edit routes, the H200 VLM (Q-11), reference cap (R-030), qualification runbook and performance/SLA measurement (R-118). Needs Q-08 and Q-11 first. |
| G-02 | R-150 | CLAUDE.md s3: "Detailed plan in tasks/IMPLEMENTATION_PLAN.md ... keep tasks/STATUS.md current" | `tasks/IMPLEMENTATION_PLAN.md:13` "Approved by user decisions 153-162". The R3 table (`:15-25`) has none of 163-201 (generation, FLUX parity, automatic mode, verifier, VLM select, Claude, DINO, PREC, E2E, semantic default, multi-pass, quarantine, H200). This is how 188a was forgotten: briefs were built from STATUS lines, not from a complete plan (P). | Rewrite the R3 plan table from this register, one row per task, citing R-IDs. The PM memory `requirements-register.md` rule already requires checking the register before every brief. |
| G-03 | R-028 | 153b (`archive/STATUS_THROUGH_R2.md:3908-3933`): "An approved global edit may pass automatically when the visual verifier confirms the target and the structural metrics (edge agreement, largest changed component) show no lost or added object; colour metrics are exempt." | `PMS/semantic-default-spec-gemini-20261008.md:16` R8 "Accepts raw candidates without composite evidence in semantic mode when visual checks pass", with no structural condition anywhere in the spec (grep: no `structural`/`edge`/`component`). `BR/r3-semantic-default-sol.md:13` implements "exactly per spec section 1.1 (... R8)" and quotes 187/195/198b but not 153b. The task is running now (A, P). | Send the R3-SEMANTIC-DEFAULT implementer an answer that adds the 153b structural gate (edge agreement, largest changed component; colour exempt) as a mandatory automatic-pass condition for global candidates, with metric thresholds as validated configuration. Thresholds stay uncalibrated, so the result is `completed_unverified` until they are calibrated (184). |
| G-04 | R-074 | 192 "the job does not wait for a reviewer"; 191d "fully automatic"; 186 "focus on gates that can block a job (N068)" | `PMS/auto-mode-spec-gemini-20261008.md` section 4 (`:34-38`) mints authority only for placement (requires `approved_scope`) and global regions. `:23` sends the relation envelope and ADD to `AWAITING_CANDIDATE_REVIEW`; only ADD is remapped (`:92`). The other N068 human gates have no automatic-mode outcome: plural approval M10, route authorization M15, `sam_review_required` M9, protected attestation, candidate review R7 and plan review P13. In automatic mode these jobs either wait or have undefined behaviour (A). | Add to the R3-AUTO-MODE brief a closed table: every N068 human gate maps to an automatic outcome. The outcome is either automatic authority bound to the plan hash, or `completed_unverified`/`needs_review` with a reason. A gate with no row refuses. Q-10 decides whether placement authority may be minted automatically. |
| G-05 | R-008 | 185 "Generation joins the scope"; s10 scope; PROJECT_CONTEXT line 7 "generation ... plus correction of the generated image" | In INT, the Images Generations client is used only by `generation` services, scripts and qualification. No correction or orchestration code calls it. The R3-E2E collector generates images in a separate script (C). | Ask Q-06 (product entry point: one request that generates then corrects, or two calls). Then add task R3-GEN-CORRECT-FLOW. |
| G-06 | R-057 | 156 "a comparison flow evaluates both" (`on_vlm_mismatch` versus `always`) | `tasks/IMPLEMENTATION_PLAN.md:21` lists A4/A5 (calibration, live qualification, ADD on/off, trigger comparison). They are absent from `PMS/queue.md` and the PROJECT_CONTEXT queue (`tasks/PROJECT_CONTEXT.md:21-32`) (P). | Re-add A4/A5 to the queue after the R3 batch merge and requalification, with R3-E2E as the data set. |
| G-07 | R-029 | 157 "qualify FLUX Klein references (2-3 at 1024) on dev" | INT `configs/dev.yaml:270` has `max_reference_images: 0` on the FLUX route. No task owns 157. `BR/r3-flux2-gen-research-luna.md:6` omitted reference edit; `BR/r3-flux2-parity-matrix-luna.md:6` restores it, but only as research (P). | Put FLUX reference qualification (2-3 refs at 1024 on dev) in R3-FLUX2-GEN acceptance. Until then the route keeps 0 and the capability stays unadvertised. |

### P2: narrowed or deferred without approval

| Gap | Req | Decision text (U) | What was done instead | Correction |
|---|---|---|---|---|
| G-08 | R-003, R-005 | 200b "including text-to-image, mask edit, reference edit and global edit; this is required scope, not optional" | `tasks/STATUS.md:170` "R3-FLUX2-GEN (FLUX.2 text-to-image plus global editing ...)" drops reference edit. N073 (`.tmp/worktrees/r3-flux2-gen/docs/note/N073-flux2-generation-and-global-edit.md:64`) recommends "Advertise only T2I first; keep global edit unavailable". The generation config is one model only (INT `configs/dev.yaml:1792-1847`), so a second generation backend cannot be configured. `PMS/queue.md:172` puts implementation "after integration merges". The parity brief (`BR/r3-flux2-parity-matrix-luna.md:6`) corrects scope for research only (P, A). | R3-FLUX2-GEN acceptance: all four capabilities, keyed generation services selected by validated configuration (R-005), and qualification only gating advertisement. Correct the wording in STATUS:170 and N073:64. |
| G-09 | R-093 | 189 "a config-selectable cloud VLM provider (planner, audit, verification ...)" | INT `src/image_correction/claude_audit.py:88-89` raises "Claude audit is unsupported until a provider-neutral audit receipt exists"; `:122` refuses references. `tasks/STATUS.md:135` records a PM decision pending; no task exists (C, P). | User question (Q-12), or a task that adds a provider-neutral audit receipt. |
| G-10 | R-024, R-025 | 154 "FLUX.2 Klein route becomes native_only; SDXL keeps composite"; 156 "Mixed preservation strategies are allowed in one ordered chain" | INT `src/image_correction/config.py:5153` raises "ordered correction routes must share one preservation strategy". All dev routes are composite (INT `configs/dev.yaml:1669-1714`; stale comment at `:1669-1670`). The PM interim decision "not applied without a validated check" is at `archive/STATUS_R3_EARLY.md:167`; it was blanket-approved by 159d, but 187 (semantic default) changed the premise (C, P). | Q-05. If yes: a task to allow mixed strategies and switch Qwen and FLUX to `native_only`, with preservation in `report` mode (184). |
| G-11 | R-071 | 199d "automatic mode default ON in committed profiles (supersedes the PM default-off reading of 190a)" | `tasks/PROJECT_CONTEXT.md:25` "default off until R3-E2E false passes at most 5%". `PMS/verifier-select-spec-gemini-20261009.md:97` "auto-mode default stays off (decision 190a, pending)". INT `configs/dev.yaml:1631` `policy_selectable` (P). | Fix both texts to 199d (pending Q-01). Make the R3-AUTO-MODE acceptance include `review.mode: automatic` in committed profiles. |
| G-12 | R-027 | 198b "`policy.allow_global_edit: true` in the dev and H200 profiles" | `PMS/auto-mode-spec-gemini-20261008.md:9` profiles keep `allow_global_edit` false; there is no PM correction in that spec (the semantic spec corrects it at `:95`) (A). | Add a PM-correction line to the auto-mode spec, or state in the brief that 198b overrides `:9`. |
| G-13 | R-001, R-003 | 185, 188a, 200b | Rule and context files encode the narrowed reading. `CLAUDE.md:96` says "Qwen-Image-2.1 text-to-image; editing targets FLUX.2". `CLAUDE.md:101` gives Qwen only an "Images Edit endpoint". `tasks/PROJECT_CONTEXT.md:7,9` says "FLUX.2 for editing". `docs/architecture.md:33` says "The user already has prompt enhancement and diffusion generation in an upstream service. Add correction without replacing that upstream system". `docs/note/N067-feature-configuration-matrix.md:102` matches. Every agent loads CLAUDE.md, so the narrowed reading spreads (P). | Docs-only fix: CLAUDE.md/AGENTS.md s10 states one service per model with Generations and Edit, and FLUX.2 = Qwen parity; then update PROJECT_CONTEXT, the architecture scope and N067 row 3.28. |
| G-14 | R-110-R-112 | 186 "met first on the 8 GB dev profile, then qualified on H200"; 169a Qwen first for local edits; 186 protocol "approved (PM reading ...)" | `PMS/quality-acceptance-protocol-gemini-20261008.md:4` "Deployment target: H200". `:5` and `:54` describe editing via FLUX.2 inpainting. Open question 4 at `:101` (FLUX vs Qwen first) is unresolved. The protocol is still untracked, although 186 approved it as the pre-registered criteria (A). | Correct lines 4, 5 and 54. Move it into a tracked document with a hash before any R3-E2E label is collected (pre-registration). Confirm Q-09. |
| G-15 | R-151 | 185 "R3-E2E images are generated with Qwen-Image-2.1" | `BR/r3-e2e-collector-sol.md:8` said "FLUX.2 Klein through the project's existing local editor/service path". It was corrected by `BR/r3-e2e-collector-sol-answer1.md:3` only after the user restated it (200a). This is a recurrence of the G-02 mechanism (P). | Covered by G-02 and the register check. Add a lesson in LESSONS_LEARNED: "brief built from STATUS lines, decision forgotten". |

### P3: wording, provenance, minor

| Gap | Req | Finding | Correction |
|---|---|---|---|
| G-16 | R-033-R-035 | `BR/r3-a3-multipass-sol.md:14` still calls the three multi-pass choices "pending user review". Decision 201 approved them. Item (ii) must also say that the default preservation is semantic (P). | Send an answer to the running task: 201 approved; record it in the task file. |
| G-17 | R-031 | `PMS/multipass-premortem-gemini-20261009.md:67` proposes `pass_timeout_seconds` default 60.0. Qwen-Image on 8 GB runs about 30 s per step (`archive/STATUS_THROUGH_R2.md:844`), so 60 s would fail almost every pass. `BR/r3-a3-multipass-sol.md:11-13` already requires explicit profile values that fit the deadline (A). | Reviewer check: profile value derived from the route's measured step time, not 60. |
| G-18 | R-006 | `PMS/vlm-select-spec-gemini-20261008.md:28`: enhancement routing names only Qwen-Image-2.1 generation (A). | Make it backend-neutral (FLUX.2 generation too). |
| G-19 | - | DECISIONS_INDEX rows 153-158 link `archive/STATUS_R3_EARLY.md`, but their full text is at `archive/STATUS_THROUGH_R2.md:3908-3933` (P). | Fixed 2026-10-09: rows 153-157 now link `archive/STATUS_THROUGH_R2.md`; 158 is in `STATUS_R3_EARLY.md`. |
| G-20 | - | Note numbers collide: N070 and N072 each exist twice (`r3-research-notes` vs `r3-integration` worktrees) (C). | Renumber at the R3 batch merge. |
| G-21 | R-030 | H200 `total_reference_limit: 4` (INT `configs/linux-h200.yaml:733`) versus "about 10 on a server" (156) (C). | Set it in R3-H200-PROFILE (G-01) after qualification. |
| G-22 | R-155 | Footer rule 10 lets Codex bypass `test_slot.py`, with the limit kept by PM scheduling. 197 says "Enforced by test_slot.py". The bypass is a PM decision pending (P). | Include in Q-12. |
| G-23 | R-114 | 182 allows 40-60 prompts; 192 fixes "the R3-E2E 50 prompts" (U). Not a defect, but it constrains C3. | See Q-03. |

## Decision conflicts for the user

| Id | Conflict (U text) | Effect | Question |
|---|---|---|---|
| C1 | 192 and 196 "automatic mode becomes the default only after R3-E2E meets [the 5% target]" vs 199d "automatic mode default ON in committed profiles" | The committed default before R3-E2E is undefined. | Q-01 |
| C2 | 169a "prefer Qwen-Image-2.1 for local edits now" vs 185 "editing targets FLUX.2" | Route order and the protocol's FLUX-centred wording (G-14). | Q-02 |
| C3 | 198a "k=0 needs N >= 59" vs 192/186 "50 prompts". N counts auto-passed results, which is at most 50. | The Qwen self-check can never satisfy 198a, so the switch to Haiku is predetermined. | Q-03 |
| C4 | 189 "at most 60 successful calls" vs uses: planner, verification, enhancement, E2E comparison, draft rater, 200c reference review, and the production verifier after a 198a switch | 50 prompts x (verification + retries + multi-pass) exceeds 60. A Haiku verifier cannot run R3-E2E, let alone production. | Q-04 |
| C5 | 191d/199d fully automatic vs 148/180a (no placement call under `approved_scope`; ADD under `review_required`) and 194c | Missing-object cases (C05-class) can never complete as passed in automatic mode. | Q-10 |
| C6 | 153a/154/156 (`native_only` for Qwen/FLUX, mixed chains) vs interim deferral (`archive/STATUS_R3_EARLY.md:167`) and 184 (gate only after calibration) | Composite still conceals editor drift on Qwen/FLUX. | Q-05 |
| C7 | 188a "one image service per model" vs SDXL (inpainting only) and Gemini (cloud, edit only) | Unclear whether parity applies to SDXL and Gemini. | Q-07 |
| C8 | 12/13a (Klein 9B non-commercial needs acknowledgement) vs N072 recommending 9B for H200 | H200 FLUX.2 variant undecided. | Q-08 |
| C9 | 186 protocol "approved (PM reading of '3. Ok', pending confirmation)" | Pre-registration is not final. | Q-09 |
| C10 | 185 "measured on the H200 target deployment" vs 186 "met first on the 8 GB dev profile" | 186 is later and is read as refining 185; the protocol still says H200 (G-14). | Covered by Q-09 |

## Questions for the user

| Id | Question | Conservative default until answered |
|---|---|---|
| Q-01 | Should committed profiles ship `review.mode: automatic` before R3-E2E meets the 5% target (199d), or only after (192/196)? | 199d is the later decision: ON, with `completed_unverified` never reported as passed. |
| Q-02 | For local edits, does the dev order stay Qwen first (169a), with FLUX.2 as the parity target (185/200b)? | Keep Qwen first. |
| Q-03 | Must 198a be attainable? Options: enlarge R3-E2E to 60 prompts (182 allows it), pool rounds, or accept that the switch to Haiku is automatic. | Report the bound honestly; no switch decision before the data. |
| Q-04 | How are the 60 Haiku calls split, and is Haiku allowed as the production verifier beyond that budget? | Evaluation only; production verifier stays Qwen. |
| Q-05 | Switch Qwen and FLUX to `native_only` and allow mixed chains now, or wait for 184 calibration? | Wait; keep composite. |
| Q-06 | Product entry point: one request that generates then corrects, or separate generation and correction calls? | Separate calls, plus an orchestrated flow task. |
| Q-07 | Does 188a apply to SDXL (generation endpoint) and to Gemini (cloud generation adapter)? | No; Qwen and FLUX.2 only. |
| Q-08 | H200 FLUX.2 variant: Klein 9B KV (non-commercial, 13a acknowledgement) or Klein 4B? | 4B until acknowledged. |
| Q-09 | Confirm the quality protocol targets and the 8 GB-first reading. | Treat as approved, but hash and track it before labelling. |
| Q-10 | In automatic mode, may placement (ADD) authority be minted automatically as for global edits (195 item 3), or does ADD always end `completed_unverified`? | `completed_unverified` (194c). |
| Q-11 | H200 VLM: Qwen3.5-27B BF16 (PM pending, `tasks/STATUS.md:126`)? | Pending; no H200 VLM route. |
| Q-12 | Pending PM decisions: (a) prompt enhancement defaults (off, plain fallback, own budget, 512 tokens / 30 s); (b) Claude audit role unsupported; (c) 20-error bounds for Gemini and Haiku; (d) R2 authorization re-pin; (e) Codex test-limiter exception; (f) collector parameters. | As recorded in STATUS. |

## Deviation from original requirements

Original sources (commit `7b238cf`, 2026-09-11): `README.md`, `docs/architecture.md`, `tests/ACCEPTANCE.md`, `docs/editors.md`. "Changed by" separates user decisions (U) from PM- or agent-originated changes (P/A).

| Original requirement (source) | Current state | Class | Changed by |
|---|---|---|---|
| Correction phase after an existing generation pipeline; do not replace it (README:15, ARCH:7) | Generation in scope (185, 188a, 200) | superseded | U 185 (stale text: G-13) |
| Inputs: original prompt + generated image (+ selections, policy) (ARCH:7) | Kept; optional non-authoritative enhanced prompt added | kept | U 186/187 |
| Qwen3.5-2B GGUF + projector via OpenAI client (README:19) | 8 GB default; VLM selectable | kept, widened | U 185 |
| SAM 3 via Transformers (README:20) | Kept | kept | - |
| Gemini editing + a separate real local editor (README:21, ARCH:28 "Gemini OR local") | Ordered routes: Qwen, FLUX.2, SDXL, Gemini | kept, widened | U 1, 6, 9, 169a |
| Semantic retrieval; binding vs identity vs illustrative (README:22) | Knowledge service plus automatic retrieval A1-A3 | kept, widened | U 155 |
| Scope incl. landscapes, actions, interactions, missing objects, whole-scene conditions (README:24) | Whole-scene edits refused in INT (`pixel_exact`, `allow_global_edit: false`, `configs/dev.yaml:1549-1551`) | deferred | P/R2 `pixel_exact` design (no numbered user decision found); being reversed by U 153/187/198b |
| C06 "Authorized broad lighting edit with semantic structural preservation" (ACC:35) | Blocked as above; 153b structural condition dropped in spec (G-03) | deferred, at risk of distortion | A spec + P brief |
| C05 empty yard, three children, proposed layout (ACC:34) | One ADD group per audit (`docs/architecture.md:68`); `review_required` on H200; automatic mode ends `completed_unverified` | narrowed | U 123, 148, 180a, 194c |
| ACC 6: placement proposals need permission (ACC:12) | F4 reviewed placement | kept | U 137/138 |
| ACC 9: global changes need global permission (ACC:15) | `allow_global_edit` + plan-hash M6 approval | kept | U 198b |
| ACC 13: unknown cannot become pass (ACC:19) | `completed_unverified`, never passed | kept | U 192/199d |
| R06: no hidden compositing (ARCH:46) | Visible `deterministic_composite` exception | narrowed | U 16, 19 |
| R07: planner mask not a hard constraint (ARCH:47) | Kept | kept | - |
| R17: a small VLM is not an independent certificate (ARCH:57) | `trust_all` default trusts self-verification; relation recorded; 198a measures it | relaxed | U 196 |
| R20: no silent reduction of requirements/references/resolution (ARCH:60) | Kept (refuse on cap; no silent downscale) | kept | U 59, 66, 199a/c |
| Placement refinement shares the extra-call budget (ARCH:35) | Placement has its own one-call allowance; repairs share the budget | narrowed | U 123 |
| One editor path per provider; "two large local editor models are not mandatory"; repeated editing needs measured benefit and explicit approval (ARCH:79) | Three local editors; optional multi-pass | superseded | U 1, 2, 46, 185, 199b |
| One coordinated editing round by default (ARCH:81) | Kept (multi-pass default off) | kept | U 199b |
| Quality metrics incl. regression of correct content, false edits on no-op, latency, memory (ACC:57) | Quality targets in 186; no latency or memory target; no R3 performance task | narrowed | P (no task; G-01 correction) |
| Completion levels: functional / task-quality / H200 SLA (ACC:69) | Functional met; task-quality planned (R3-E2E); H200 SLA no task | deferred | P |
| Single-GPU/Multi-GPU smoke scripts (README:70) | Design met; multi-GPU live `not_run` | kept (unproven live) | - |
| "Do not ... silently change capability requirements" (README:70) | Violated in plan text for FLUX parity (G-08) and 153b (G-03); caught before shipping | distorted (plan level) | P/A |
| Open: actual generator and output resolution (README:111) | Qwen-Image-2.1; 1024 evidence boundary, 2048 native (28, 50) | resolved | U 28, 50, 185 |

PM- or agent-originated narrowing still live: G-03 (153b dropped, A+P), G-04 (gates unmapped, A), G-08 (FLUX parity narrowed, P), G-09 (Claude audit refused, P pending), G-11 (auto default off, P), G-12 (`allow_global_edit` false, A), G-14 (protocol H200/FLUX, A), performance/SLA dropped (P). User-approved changes are labelled U in the table.

## Final target reachability

Target (185, 186, 191d, 200b): leading-product quality on pre-registered, user-judged R3-E2E criteria, first on 8 GB and then on H200; fully automatic; minimal false passes; unverifiable never passes; FLUX.2 at parity with Qwen-Image-2.1.

### Evidence today

| Item | Evidence | Class |
|---|---|---|
| Editing quality, 8 GB | WP8: 0/11 SDXL and 3/11 Qwen-Image-2.1 emitted images visually acceptable; FLUX.2 Klein the only accepted candidates in `wp8-final-e` (`docs/architecture.md:5`). N3 labels: Qwen 5/5 good, SDXL local 18/18 good but global relight bad, FLUX 2/10 bad (169). | GPU live, small samples; no rate with a confidence bound |
| Generation quality | None. GEN-QI21 GPU qualification pending; `request.mode: disabled` (INT `configs/dev.yaml:1811`). | missing |
| R3-E2E | Collector running on offline fixtures only (`tasks/STATUS.md:169`); no images, labels or pre-registered hash. | missing |
| Automatic mode / verifier | Not implemented. No live Claude Haiku call has been made (`tasks/STATUS.md:174`). Qwen self-verification is unmeasured against labels. | missing |
| Preservation metric | "drift metric cannot separate" good from bad (169); redesign planned (169b, 184). | negative evidence |
| H200 | No profile routes, no hardware runs (INT `configs/linux-h200.yaml:694,847`). | missing |
| 8 GB speed | Qwen-Image 1024x1024 at about 30 s per step for one request. A two-request batch at 2048 thrashed at 213-1,215 s per step (`archive/STATUS_THROUGH_R2.md:844,1268`). Qwen C01/C10 timed out at the 300 s support deadline (`docs/architecture.md:5`). | GPU live |
| FLUX.2 parity | Mask edit only; generation, global edit and references not implemented. | C |

### Main risks (cause)

1. **Model, 8 GB:** generation runs Qwen-Image-2.1 Q4_K_M with an int8 text encoder (INT `configs/dev.yaml:1799`). FLUX.2 runs Klein 4B, a distilled small model. Reaching the Seedream/GPT Image/Gemini bar on 8 GB with these quantized or small models is an **assumption with no supporting evidence**. The only evidence (FLUX 2/10 bad, Qwen 3/11 acceptable in WP8) points the other way. Expected outcome: a written shortfall proof (185) on 8 GB, not a pass.
2. **Hardware, 8 GB:** at about 30 s per step and 40 steps (INT `configs/dev.yaml:1813`), one generation takes about 20 minutes (arithmetic, assuming linear steps). Generate, correct, retry and multi-pass then take hours per job across 50 prompts, one heavy model at a time with cool-downs (`PMS/r3-batch-runbook-gemini-20261008.md:46`). The concurrency requirement (s8) is effectively one active request.
3. **Verifier:** the self-check uses Qwen3.5-2B (R17 warns about this). 198a cannot be satisfied with 50 prompts (C3), so the switch to Haiku is predetermined. Haiku has 60 calls (C4) and is disabled on H200, so no qualified automatic verifier exists for production on either target. "Fully automatic with minimal false passes" therefore reduces to "most results `completed_unverified`". That is honest, but it does not meet the end state.
4. **Pipeline:** human gates without an automatic outcome (G-04) and ADD placement under review (C5) block whole violation classes from automatic completion. Preservation metrics are uncalibrated (169), so global and semantic-mode passes depend on gates that do not exist yet (G-03). There is no generate-then-correct flow (G-05).
5. **H200:** no task, routes, VLM choice or hardware access evidence (G-01). The H200 half of the target is unplanned.
6. **Process:** a stale plan (G-02) has already caused two user-caught regressions (188a, 185 collector). Further drift is likely without the register check.

### Would the current plan reach the target if executed?

**No, not as written.** Executing every queued task would deliver:
- semantic default and global edits (without the 153b gate unless G-03 is fixed);
- automatic mode with incomplete gate mapping;
- verifier and VLM selection;
- multi-pass;
- FLUX.2 parity research and later implementation;
- an R3-E2E set and labels.

That is enough to **measure** 8 GB quality and produce the 185 shortfall proof. It would not:
- reach a demonstrated false-pass bound (C3, C4);
- complete missing-object classes automatically (G-04, C5);
- qualify anything on H200 (G-01);
- deliver a generate-then-correct product flow (G-05);
- calibrate preservation gates (184 runs after the merge, with no acceptance link to the target).

The minimum additions are G-01, G-03, G-04, G-05, G-06 and G-07, a statistically attainable false-pass criterion (Q-03), and a verifier budget decision (Q-04). Even with all of them, leading-product parity on 8 GB is unlikely on present evidence. H200 with BF16 Qwen-Image-2.1, a larger FLUX.2 variant and a stronger VLM is the only plausible route to the quality bar, and it is currently unplanned. This is an assessment, not a measurement.

## Non-blocking notes

- N-01: main checkout has an untracked runtime file `src/image_correction/dino_settings.py` (git status). It belongs in a worktree.
- N-02: SDXL keeps its fp16 weight variant (artifact-bound, INT `tasks/R3_PREC_TASK.md:34,72,75`), while compute dtype is configurable. This is consistent with 179 ("where supported").
- N-03: `PMS/multipass-premortem-gemini-20261009.md:68` proposed a per-feature `automatic_mode` key; the brief correctly drops it (`BR/r3-a3-multipass-sol.md:12`).
- N-04: 176c ("high-risk reviews use a Claude second reviewer ... instead of Gemini"). Gemini review briefs dated after it exist for high-risk tasks: `BR/gemini-claude-provider-review.md`, `BR/gemini-gen-qi21-review.md`, `BR/gemini-dino-review.md`. This is inferred from file names only; the PM should confirm whether a Claude reviewer was also used.

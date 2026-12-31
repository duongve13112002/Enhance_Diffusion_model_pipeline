> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-REQ-REFRESH: requirements status refresh (doc audit F16)

Agent: sonnet-reqrefresh. Branch `r3-reqrefresh-20261012` from `e7c92c65`. Configuration impact: None (documentation only). Requirements: all of [REQUIREMENTS.md](REQUIREMENTS.md).

## Result

- Re-derived Status (and Owner where it changed) for 115 rows plus the capability parity matrix; header now "decisions through 278"; `INT file:line` citations replaced by config key paths and the `1173d30` caveat removed from the legend. Size 50,290 to 54,187 chars (+7.7%).
- Requirement text was not reworded. Repaired three damaged rows (shape only): R-198 (stray newline split `not_run`), R-234 and R-235 (truncated after the Requirement cell at `Tui` / `Cứ`; Source quote lost since original commit `e0b99dae`, now marked "quote truncated in source"; Source, Status, Owner completed from decisions 228 and 229).
- Evidence basis: `tasks/STATUS.md` Done table and archive, `DECISIONS_INDEX.md` (latest 278), `R3_GPU_BATCH_TASK.md`, `R3_H200_PROFILE_TASK.md`, `configs/dev.yaml`, `configs/linux-h200.yaml`, `git log` merge subjects, and spot code checks (`prompt_enhancement.py` reference images, `claude_audit.py`, `claude_client.py`). "met (CPU)" = merged and accepted, CPU/contract evidence only; live requalification pending where batch code changed the path.

## Changed rows

| ID | Old status | New status |
|---|---|---|
| R-001 | in-progress: INT generation block `configs/dev.yaml:1792-18… | met (CPU): `generation_pipeline`, `generators.qwen-image-2.1`; live qualification `not_ru… |
| R-002 | in-progress (Qwen); planned (FLUX.2) | met (CPU): Qwen and FLUX generators (`generators.*`), client `request.mode: disabled`; li… |
| R-003 | planned | met (CPU): FLUX2-GEN a2 merged; live generation `not_run` |
| R-005 | missing: single-model `generation:` block (INT `configs/dev… | met: `generation_pipeline` and `generators` blocks (GEN-CONFIG) |
| R-006 | narrowed; see R-219, R-226 | met (CPU): enhancer wired (`generation_pipeline.enhancement`); live `not_run` |
| R-007 | met in planner (INT `src/image_correction/requirement_plann… | met in planner (`requirement_planner.py`, `contracts.py`); strict repair per 276 (PLANNER… |
| R-008 | missing: generation client used only by services/scripts in… | met (CPU): `generation_pipeline.correction` (GEN-CORRECT); live `not_run` |
| R-009 | in-progress: collector a1 `e45313c` targets the Qwen profil… | in-progress: collector references approved 2026-10-11; FLUX delta merged; E2E live `not_r… |
| R-022 | met for Klein mask edit (INT `configs/dev.yaml:232`); see R… | met for Klein mask edit (`correction.preservation`); live: GPU run 1 FLUX images-edit (pr… |
| R-023 | missing: dev order is Qwen first (INT `configs/dev.yaml:163… | met on dev (`correction.candidate_policy.ordered_service_ids`); in-progress H200 (unquali… |
| R-024 | planned: all three composite today (INT `configs/dev.yaml:1… | met (CPU): FLUX and Qwen `native_only`, SDXL `deterministic_composite` (`correction.prese… |
| R-025 | missing: refused in INT `src/image_correction/config.py` (G… | met (CPU): per-service strategies in `correction.preservation` |
| R-027 | in-progress (INT `configs/dev.yaml:1549` still false) | met (CPU): `policy.allow_global_edit: true`; live requalification pending |
| R-028 | missing from spec and brief (G-03) | in-progress: semantic mode merged; auto-pass rule not traced to code |
| R-029 | missing: dev refs 0 (INT `configs/dev.yaml:270`) | missing: dev FLUX route `max_reference_images` 0, `reference_generation.enabled: false` |
| R-030 | met dev; H200 target 10 (R-180), profile total 4 (INT `conf… | met (CPU) dev; H200 target 10 (R-180): `generation_pipeline.retrieval.total_reference_lim… |
| R-031 | in-progress | met (CPU): MULTIPASS accepted |
| R-032 | in-progress | met (CPU): MULTIPASS accepted |
| R-033 | in-progress (brief `.tmp/codex-prompts/r3-a3-multipass-sol.… | met (CPU): MULTIPASS accepted |
| R-034 | in-progress | met (CPU): MULTIPASS accepted |
| R-035 | in-progress | met (CPU): MULTIPASS accepted |
| R-058 | in-progress (INT `configs/dev.yaml:1551` still `pixel_exact… | met (CPU): `policy.preservation_mode: semantic`; live requalification pending |
| R-059 | planned | met (CPU): PRES-REPORT (`30d60eaf`); choices provisional per 273 |
| R-060 | planned | met (CPU): PRES-REPORT (`30d60eaf`) |
| R-070 | planned | met (CPU): AUTO-MODE accepted |
| R-071 | planned; INT `configs/dev.yaml:1631` `policy_selectable` | met (CPU): `correction.review.mode: automatic` |
| R-072 | planned | met (CPU): AUTO-MODE accepted |
| R-073 | planned | met (CPU): AUTO-MODE accepted |
| R-074 | missing: spec maps only placement and global (G-04) | in-progress: placement, global, protected evidence automatic (`correction.review.automati… |
| R-075 | planned | in-progress: e2e arm A 0 of 5 completed (`planner_identity_missing`, GPU run 1) |
| R-076 | planned | met (CPU): VERIFIER-SELECT a2 (`7686879e`) |
| R-077 | met (INT `src/image_correction/config.py:5514`) | met (`config.py` config validation) |
| R-090 | planned | met (CPU): VLM-SELECT merged |
| R-093 | partial: audit role refused (INT `src/image_correction/clau… | partial: audit role refused (`claude_audit.py` `claude-audit-unsupported`) |
| R-095 | not re-verified by this audit | met (CPU): `claude_call_ledger.py` used by `claude_client.py`; SQLite chokepoint not re-t… |
| R-110 | planned | in-progress: e2e run 2 user judgement recorded; protocol live pending |
| R-111 | planned (8 GB); missing (H200 task) | in-progress (8 GB); planned (H200: routes added, unqualified) |
| R-131 | partial: generation `max_concurrent_requests: 2` (INT `conf… | partial: `max_concurrent_requests: 2` on services; measured overlap `not_run` |
| R-134 | missing (INT `configs/linux-h200.yaml:694,847`) | in-progress: H200 routes added, `production_qualification: none` |
| R-156 | not verified by this audit (note N-04 in the gap audit) | missing: not verified, no evidence found |
| R-160 | planned | met (CPU): AUTO-MODE accepted |
| R-161 | planned | in-progress: collector built; e2e run 2 judged |
| R-162 | planned | met (CPU): VERIFIER-SELECT a2 |
| R-163 | missing | met (CPU): `correction.review.automatic_add.review_page_enabled` (ADD-REVIEW-PAGE `1db6c8… |
| R-164 | contradicted: dev edit order Qwen first (INT `configs/dev.y… | met (CPU): `ordered_service_ids` FLUX first, `default_generator: flux2-klein` (R164 `058d… |
| R-165 | missing | met (CPU): GEN-CORRECT; correction-on e2e `not_run` |
| R-167 | missing | in-progress: H200 profile a2 (`c868781e`) merged; live `not_run` |
| R-169 | missing (candidate research N078 running) | in-progress: H200 profile a2 merged; unqualified |
| R-172 | planned | met (CPU): NATIVE-ONLY merged; live requalification pending |
| R-174 | planned | met: references downloaded and approved 2026-10-11 |
| R-175 | planned | in-progress: FLUX2-GEN merged; 8 GB live qualification `not_run` |
| R-176 | planned | met: references downloaded and approved 2026-10-11 |
| R-179 | in-progress (multipass a2, FLUX2-GEN a2, collector a2) | met (CPU): MULTIPASS, FLUX2-GEN a2, collector merged |
| R-180 | planned | in-progress: H200 profile a2; Qwen3.8-27B selectable, routes unqualified |
| R-182 | in-progress (semantic a2) | met (CPU): semantic default merged |
| R-183 | done (residuals a1) | met (residuals a1) |
| R-184 | done (VLM-SELECT a2, integration `958cde2`) | met (CPU): VLM-SELECT a2 |
| R-185 | in review (a3) | in-progress: e2e run 2 judged; arm B and correction-on `not_run` |
| R-186 | in review (semantic a2) | met (CPU): semantic default merged |
| R-187 | in-progress (check implemented in a2; no production caller … | met (CPU): `generation_pipeline.enhancement.ledger_check: additive`, wired |
| R-188 | in-progress (modes implemented in a2; `vlm` and verified `c… | met (CPU): `enhancement.mode` off / caller_supplied / vlm / caller_or_vlm, wired |
| R-189 | in-progress | met (CPU): AUTO-MODE accepted |
| R-190 | in-progress | met (CPU): AUTO-MODE accepted |
| R-191 | done (VLM-SELECT a2) | met (CPU): VLM-SELECT a2 |
| R-192 | in-progress | met (CPU): AUTO-MODE accepted |
| R-193 | open | met (CPU): `correction.review.automatic_add` (AUTO-ADD `1db6c8ba`); limits provisional pe… |
| R-194 | open | met (CPU): `automatic_add` area and aspect limits (AUTO-ADD) |
| R-195 | open | met (CPU): AUTO-ADD, amended by 278 (no product quantity cap) |
| R-196 | in progress | in-progress: VAST-READY (`545ffbc4`) and VAST-B kit (`61c0ab7f`) merged; live run `not_ru… |
| R-197 | in progress | in-progress: Vast kit merged; live run `not_run` |
| R-198 | open | met (CPU): Vast kit merged; live run `not_run` |
| R-199 | done (collection started) | met: collection done |
| R-200 | done (confirmed) | met (CPU): VLM-SELECT |
| R-201 | in progress | in-progress: Qwen3.8-27B selectable by config; live `not_run` |
| R-202 | in progress | in-progress: Vast kit merged; live `not_run` |
| R-203 | open | met: 216 renditions stored (decisions 228, 230) |
| R-204 | open | met: collector a7 to a9 reviewed |
| R-205 | done (AUTO-MODE a2) | met (CPU): AUTO-MODE a2 |
| R-206 | open | met (CPU): ENHANCE-WIRING merged |
| R-207 | open | met: collector a7 to a9 reviewed |
| R-208 | open | met: collector a7 to a9 reviewed |
| R-209 | open | met: collector a7 to a9 reviewed |
| R-210 | open | in-progress: Vast kit merged; live `not_run` |
| R-211 | open | in-progress: Vast kit merged; live `not_run` |
| R-212 | done | met (CPU): Vast kit merged |
| R-213 | open | in-progress: Vast kit merged; live `not_run` |
| R-214 | open | in-progress: Vast kit merged; live `not_run` |
| R-215 | open | in-progress: Vast kit merged; live `not_run` |
| R-216 | open | in-progress: batch merging; live 8 GB run of about 5 prompts `not_run` |
| R-217 | open | in-progress: Vast kit merged; live `not_run` |
| R-218 | in-progress (VERIFIER-SELECT a2) | met (CPU): VERIFIER-SELECT a2 |
| R-219 | missing | met (CPU): `generation_pipeline.retrieval` (GEN-RETRIEVAL); committed `mode: "off"` |
| R-220 | missing | met (CPU): `generation_pipeline.default_generator`, `generators.*` (GEN-CONFIG) |
| R-221 | contradicted: `n: 1`, `max_n: 2` (INT `configs/dev.yaml:188… | in-progress: `n.default: 2`, dev `n.max: 4` (R-233); ranking not traced |
| R-222 | missing | met (CPU): GEN-CORRECT |
| R-223 | missing | met (CPU): GEN-GEMINI merged |
| R-225 | missing | met (CPU): GEN-RETRIEVAL |
| R-226 | missing (enhancer sends `images=()`, `prompt_enhancement.py… | met (CPU): `prompt_enhancement.py` passes `images=tuple(references)` to the rewrite call |
| R-227 | missing | met (CPU): GEN-RETRIEVAL |
| R-228 | planned | in-progress: dev `default_generator: flux2-klein`; E2E live pending |
| R-229 | missing | met (CPU): GEN-RETRIEVAL |
| R-230 | planned | met: collector a9 reviewed |
| R-231 | planned | met (CPU): ENHANCE-WIRING |
| R-232 | planned | met (CPU): GEN-GEMINI |
| R-233 | planned | met (CPU): `generation_pipeline.correction.correct_when: not_passed`, `enabled: false`, `… |
| R-236 | planned | met (CPU): CLAUDE-ESCALATION (`101b3d14`); `claude.enabled: false` |
| R-237 | planned | planned: 8 GB live run, then Vast |
| R-238 | planned | in-progress: GEN-PIPELINE and collector merged; provenance rule not traced |
| R-239 | planned | met (CPU): R239 and R239-HARDEN |
| R-240 | planned | met (CPU): CLAUDE-ESCALATION a2 |
| R-241 | planned | met (CPU): `generation_pipeline.store.interruption_policy`, `max_resumes_per_job` (GEN-RE… |
| R-242 | planned | planned: postponed, wiki references kept for now (decision after 247) |
| R-243 | planned | met (CPU): GEN-VERIFY-ESC |
| R-244 | planned | met (CPU): GEN-PIPELINE |
| R-245 | planned | met (CPU): GEN-TOKENIZER (`ef6a189e`) |

Matrix cells refreshed: text-to-image (Qwen, FLUX), mask edit, reference edit, global edit, H200 qualification.

## Proposed for the PM (requirement text not changed)

1. New R-ID or amendment for decision 278 (no product cap on user quantities; replaces the count cap of 273 and ordinal cap N1). R-195 is already amended; R-193 and R-221 (`n.max: 4`) still read against it. Propose a new row, source 278.
2. Decision 277 (Actions run without asking) is process: propose amending R-152 (CI once at batch merge) rather than a new row. R-152 is left `planned`.
3. Decision 276 (strict planner repair plus ordinals): no row covers it; R-007 status cites it. Propose a new row or an R-007 amendment.
4. R-221 "no fixed product maximum in code" versus dev `n.max: 4` and schema `le=8`: R-233 already makes 4 provisional. Confirm that no change is needed.
5. R-171 "pending" is resolved by R-172; propose marking it `superseded (203)`.
6. R-234 and R-235 lost their Source quotes (truncated since `e0b99dae`); recover the quotes from the transcripts if wanted.
7. R-224 row has the date in the decision column; cosmetic.
8. R-216 requires a live 8 GB run before renting Vast; the Vast kit is already merged. Confirm the order is still enforced by the PM.
9. R-242 is postponed by the user (wiki references kept); consider `superseded` or an explicit "postponed" legend value.

PM resolution (2026-10-12): 1-3 added as R-246 (276), R-247 (277), R-248 (278), and R-152 set `superseded (277)`. 4: no change; `le=8` is the per-call worker batch limit, and the product `n` is split across calls (`generation_registry.py`). 5: R-171 set `superseded (203)`. 6: the quotes are not in the decision archive; left as marked. 7 and 9: no change. 8: the PM keeps the order (live 8 GB run before Vast).

## Rows not verified (left unchanged unless listed above)

- Rows already `met` with a pure R1/R2 reference (R-020, R-021, R-026, R-036, R-038, R-050..R-056, R-061, R-062, R-091, R-092, R-097, R-116, R-117, R-130, R-132, R-133, R-135, R-136, R-153..R-155, R-166, R-170, R-173, R-177, R-181): not re-derived, no later change found.
- R-028, R-074, R-221, R-238: set `in-progress` because the code path was not traced; verify against code.
- R-156 (Claude second reviewer): no evidence found; marked `missing`. R-095 SQLite chokepoint not re-traced.
- R-057, R-112, R-118, R-151, R-168, R-037, R-094, R-096, R-113..R-115, R-178, R-181, R-224: no new evidence; unchanged.
- R-201 (Qwen3.8-27B GGUF 2-bit on Vast) and R-213/R-214: statuses rest on task reports, not on a code trace of the pinned hashes.

## not_run

No tests, linters, network calls or model calls (documentation-only brief). No live GPU or Vast run was repeated; every live claim is copied from existing task reports.

## Handoff

- **Current status:** `tasks/REQUIREMENTS.md` and this file edited in the worktree, uncommitted (no git writes allowed). `.tmp/reqrefresh/` scratch removed.
- **What was already done:** statuses re-derived as above; header, legend, matrix, three damaged rows repaired.
- **What the next agent must do:** review the diff (`git diff tasks/REQUIREMENTS.md`), decide the Proposed items, commit at the batch merge, and update the Status of rows when the live runs happen (GPU requalification window, Vast run, arm B, correction-on e2e).
- **What must not be repeated:** do not re-derive unchanged R1/R2 `met` rows; do not reintroduce line-number citations; do not reword requirement text without a user decision.

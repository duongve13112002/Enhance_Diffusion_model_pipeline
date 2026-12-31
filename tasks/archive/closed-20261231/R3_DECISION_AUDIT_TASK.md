> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DECISION-AUDIT (read-only audit)

Agent `opus-decaudit` (Claude Opus 5.5, effort high). Worktree `r3-decaudit`, detached at `4965b2a3`. Scope: decision 278 compliance (main), decisions 248-278 against code/configs/docs, the curator status claim, and Images Edit `n` semantics. Read-only: no product file edited, no test/probe/mutant run, no GPU/network/provider call, `.secrets/` and the curator CLI untouched.

Decision 278 (user, 2026-10-11): "ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok" (there should be no limit: the user wants however many they like; if the system blocks it, that is really not OK). Test applied: if splitting, batching, queueing or chunking could serve the request within hardware and deadline, a refusal is a product cap and violates 278. Related: R-221 "no fixed product maximum in code; each profile sets a technical limit from VRAM, deadline and queue capacity" (user: "Không có tối đa nha chỉ có mặc dịnh là 2 nha"; 224f "Mặc định 2, giới hạn theo máy trong config").

## Findings

All evidence is `reasoned` (full code path read at `4965b2a3`); nothing was reproduced by running code.

| id | sev | decision / R-ID | file:line | observed vs expected | user-facing example | verdict | minimal fix |
|---|---|---|---|---|---|---|---|
| D1 (Q3) | P1 | 278; R-221, R-233 | `src/image_correction/generation_registry.py:411-412` (`resolve_count`), `configs/dev.yaml:1649` (`n.max: 4`), `configs/linux-h200.yaml:1164` (8), `generation_registry.py:46` `PRODUCT_N_SANITY_BOUND = 64` | Observed: n > `n.max` is refused with 400 `n_exceeds_profile_limit` before planning, although `plan_generation_calls` (`generation_registry.py:424-449`) already splits any n into per-call batches of `max_n` with consecutive seeds. `n.max` is a static number, not derived from VRAM, deadline or queue (R-221). Expected: serve n by splitting; refuse only when the measured per-image time cannot fit the generation deadline (3600 s on dev) or the queue is full. | "Generate 6 images of a red fox" on dev: 400, although 3 calls of 2 would finish within the deadline. On H200, n=9 is refused. | violates 278 | Remove the static `n > n.max` refusal (or make `n.max` an optional operator safety knob, off by default); let the deadline and queue backpressure be the named refusal (`deadline_infeasible`, `queue_full`). Keep the protocol bound 64 only if named as a wire/schema bound, or remove it. |
| D2 (Q1) | P1 | 278; R-195 | `src/image_correction/observation_audit.py:3050-3056` (`_placement_groups`), `:849` `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1`, `src/image_correction/config.py:6146` `max_placements_per_audit Field(ge=1, le=1)` | Observed: more than one object kind in automatic ADD makes every eligible ADD item terminal (`placement_limit_exceeded` / `target_ambiguous`). The config key accepts only 1, so it is configurability in name only. Expected: invariant I1 (one placement group per audit) can hold per round while one job runs sequential ADD rounds, one kind each, with a fresh observation between rounds. | "Add a mug and a plate to the table": the whole ADD fails; the user must send two jobs. | violates 278 (I1 is a real per-audit invariant, but it does not force a per-job refusal) | Queue one ADD round per kind inside the job (each re-observed, each counted against the existing edit-round and deadline budgets); refuse only when those budgets are exhausted. Remove `le=1` or delete the key. Needs a user decision on extra rounds and cost (UQ2). |
| D3 (Q4) | P2 | 278; OpenAI Images Edit | `src/image_correction/images_edit_endpoint.py:372-381`, detail `:555-559` | Observed: any `n` other than 1 returns `n_unsupported` ("this edit service returns 1 image per call"). The openai 3.13.0 SDK in `.venv` (`openai/types/image_edit_params.py:76-77`) documents `n` as "The number of images to generate. Must be between 1 and 10." Expected: serve n edits by looping (seed+i) or by the generation split path. | An OpenAI-SDK client sends `images.edit(..., n=3)`: 400; with the official API it gets 3 images. | violates 278 | Loop n single-image edits (seed+i) inside the request, bounded by the deadline; return `data` with n items. |
| D4 (Q2) | P2 | 278; R-195 (amended by 278) | `src/image_correction/observation_audit.py:2887-2892` (`reply_room`), `:3593-3605` (`to_add > MAX_ADDED_INSTANCES`), `:863` `MAX_REPLY_BOXES = 64` | Observed: one VLM placement reply may carry at most 64 boxes; `to_add > 64` or `visible_count > 64` is `automatic_add_reply_bounds`. Expected: a reply-size limit is a protocol bound of one call, not of the request; chunked placement calls (pass earlier boxes as existing) could serve more until the real area limit (min area 0.002 gives about 500) stops it. | "Add 100 cups to the shelf": refused, although the scene could hold them. | violates 278 | Chunk placement: request at most 64 boxes per VLM call, feed accepted boxes back as existing, repeat until `to_add` is met or the area/feasibility check refuses. |
| D5 | P2 | 278 | `src/image_correction/support_assembly.py:883-886`, `src/image_correction/support_preview.py:524-526`, `configs/dev.yaml:1919` and `configs/linux-h200.yaml:1006` (`max_plural_candidates: 8`), `config.py:5447` (`le=128`) | Observed: a plural target with more than 8 SAM candidates is UNSUPPORTED `plural_candidate_limit_exceeded`. SAM's protocol ceiling is 128 (`docs/note/R2-plural-support-preview.md:15`). The phase-1 cap audit (`tasks/R3_QUANTITY_CAPS_TASK.md`) missed this cap: it searched for `max_instances` only. | "Make all the cups red" with 9 cups in the photo: refused. | violates 278 | Raise the profile values to the measured VRAM/latency limit (up to the 128 protocol bound), or batch candidates through SAM in chunks; name the remaining refusal as the SAM protocol bound. |
| D6 | P3 | 278 | `src/image_correction/observation_audit.py:867-868` `MAX_KEEP_ITEMS = MAX_FORBIDDEN_ITEMS = 16` → `placement_context_limit_exceeded` (`:3060-3070`) | Observed: a fixed count of keep/forbidden items ends ADD. Expected: the limit follows the real VLM context budget (bytes/tokens), not a hidden item count. | A long prompt with 17 "do not touch X" clauses plus one ADD: the ADD fails. | violates 278 (minor) | Bound by serialized prompt size against the configured VLM context; otherwise chunk. |
| D7 | P3 | 278; R-030 | `src/image_correction/contracts.py:88` (`max_reference_images default=8`), `:213-214` | Observed: a request without an explicit policy refuses a 9th explicit reference even on a route that supports 10 (Qwen-Image-2.1 card, decision 274). Expected: the default follows the route capability. | 9 reference images to Qwen-Image-2.1: ValueError, although the route accepts 10. | violates 278 (hidden default) | Default to the route's qualified capability; keep the per-route `reference_limit_exceeded` (`images_edit_endpoint.py:388-398`) as the named refusal. |
| D8 | P3 | 273 (provisional) | `configs/dev.yaml:1985-1994` (automatic_add area/aspect), `docs/note/R3-auto-add.md` Configuration section | Observed: area 0.002-0.25 and aspect 0.25-4 are presented as settled values with no "provisional until Vast measurement (273)" mark. Expected: 273 says "tạm ok ... khi nào chạy trên vastAI check lại xem rùi mới chốt". | A later agent treats 0.25 as final; "add a large rug" stays refused without re-measurement. | doc risk | Add a one-line "provisional (decision 273), re-measure on Vast" comment in the configs and the note. |
| D9 | P3 | status integrity; R-174, R-176, R-234 | `tasks/STATUS.md:67`, `tasks/REQUIREMENTS.md` (R-174/R-176 "met: references downloaded and approved 2026-10-11") | Observed: the claim "24 groups approved; Basenji 3, hoopoe 2, Nyckelharpa 2; the other 15 not selected" first appears in PM commit `4b5db471` (doc-audit resolution); 3+2+2+15 = 22, not 24; no user quote in `DECISIONS_INDEX.md`; commit `28db4dd4` says "curator approvals recorded" but changes only wording. Records imported before F2 (`db574d4e`) defaulted to `user_approved`. The canonical draft `tasks/R3_GPU_BATCH2_TASK.md` both says the groups are "approved ... through `decide`" and that the user still must run `set-pin`/`decide`, although the PIN was already set (`b1f22a28`). Expected: an approval claim cites a primary record (curator decision log or user quote). | Arm B would run against an index whose approved set nobody verified; a pre-F2 import could appear approved without a user decision. | unverified claim; needs user confirmation | Mark R-174/R-176 "approval unverified" until the user confirms (UQ6); have the user re-check the 3 required groups with `decide` after F2. The agent did not open the curator store. |

## Coverage

| area | item | file:line | result |
|---|---|---|---|
| 278 | Count grammar 1..999 | `observation_audit.py:861-862` | compliant: named protocol bound; feasibility (min area 0.002, about 500 boxes) refuses earlier |
| 278 | Gemini `max_calls_per_job` (3) refusing n > 3 | `generation_pipeline_runtime.py:359-373`, `configs/dev.yaml:2194` | compliant: user cost budget (247, 257), named `cloud_budget_exhausted` |
| 278 | Direct generator Images Generations n > per-call `max_n` | `image_generation.py:223, 450-466` | needs user decision (UQ4): per-worker endpoint, mirrors `MAX_BATCH_ITEMS = 8`; product path splits |
| 278 | Request `max_edit_rounds` above deployment | `correction_runtime.py:1846-1849`; dev 1 (`:1696`), 3 (`:1909`) | needs user decision (UQ3): cost budget vs product cap |
| 278 | Config `le=100` / `le=64` / `le=32` on deployment keys | `config.py:6561-6562, 6376`; `contracts.py:87-90` | compliant: parser sanity bounds on operator config, not user quantities |
| 278 | Route reference cap | `images_edit_endpoint.py:388-398` | compliant: model capability (card 10), qualified per 274 |
| 278 | `max_resumes_per_job` 0-10, default 2 | `config.py:6476`, dev/H200 | compliant: matches 255 |
| 278 | Total-count semantics ("add 3 apples" with 2 visible adds 1) | `observation_audit.py:3593` | needs user decision (UQ5) |
| 278 | Unquantified plural ("add apples") terminal | `docs/note/R3-auto-add.md` | needs user decision (UQ5) |
| 278 | English-only ADD grammar ("thêm những quả táo" refused) | `docs/note/R3-auto-add.md` | needs user decision (UQ7) |
| 278 | AUTO-ADD max area 0.25 / aspect | `configs/dev.yaml:1985-1994` | provisional per 273 (D8); value question UQ8 |
| 247 | Heavy stages 1 dev/8 GB, 4 elsewhere | configs | clean |
| 250b | VLM load / GPU-wait telemetry | `prompt_enhancement.py:1121` (`gpu_lease_wait_seconds`) | partly present; full load/run split not traced, `not_run` |
| 253(3) | Gemini takes no heavy-GPU slot | `generation_pipeline.py:425`, `generation_pipeline_runtime.py:22` | clean |
| 255 | Resume budget | `config.py:6476` | clean |
| 261(3), 269 | CI 120/90 min, 2 shards per OS | `.github/workflows/cpu-ci.yml:34-52` | clean |
| 262, 265, 274 | Anthropic/Gemini keys never go to Vast; loopback tunnel; key-checking proxy | `vast_remote.py:256`, `:1063`; `vast_host.py:76, 3553-3564` | clean |
| 274 | At most one diffusion service resident; 45 GB cap | `vast_remote.py:76-78`; `configs/vast/l40s-host.json:65` | clean |
| 274 | SAM 3 and embedding allowed resident on Vast | `configs/vast/l40s-remote.json` lists them `unsupported` | gap, not a violation: the kit has no hold script for them; record as residual |
| 274 | Qwen reference cap qualified at 2/4/10 | `configs/vast/l40s-host.json:295` (2 references only) | 4 and 10 not in the kit: `not_run` |
| 275 | Idle 600 s, session 360/480 min | `configs/vast/l40s-remote.json` | clean |
| 276(a) | Strict repair held to the first reply for every provider | `requirement_planner.py:1019-1030, 1075-1141` | clean |
| 276(b) | Ordinal ADD implemented | `observation_audit.py:861, 939-943` | clean (code present; tests not run here) |
| 277 | Stale 258 "go-ahead" wording | `docs/`, `tasks/PLATFORM_GPU_RULES.md`, `PM_POLICY.md`, `PM_WORKFLOW_RULES.md`, `README.md` | clean (no match) |
| 268 | Lazy torchvision | `src/image_correction` | clean (no top-level import) |
| R-165 | Correction-on generation | `REQUIREMENTS.md:153`, `STATUS.md:20` | labelled honestly: "met (CPU)", e2e `not_run`; the HTTP driver is missing (`run_generation_e2e.py` refuses `after_generation`) |
| Q4 | Images Edit `n` semantics | `.venv/.../openai/types/image_edit_params.py:76-77`, `image_generate_params.py:52-56` (openai 3.13.0) | confirmed: number of output images, 1-10 (dall-e-3 generation: only 1) |

## Arm B still needs

1. User confirmation of the approved set (at least one group each of Basenji, hoopoe and Nyckelharpa; R-234), with a re-check of records imported before F2 `db574d4e`.
2. A `generation_retrieval` key file created by the user (a direct child of `.secrets/`).
3. The retrieval/knowledge block in profile B (`configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml`).
4. The index build and activation by the curator.

## Open user decisions

- UQ1: When someone asks for more images than one batch holds (for example 6 on the 8 GB machine), should the system split the job and run it longer, refusing only when it can't finish before the deadline?
- UQ2: For "add a mug and a plate", should one job add each kind in a separate round (more time and model calls) instead of refusing?
- UQ3: Is the per-deployment edit-round limit a cost budget you want to keep, or should a request be allowed to ask for more rounds?
- UQ4: Should the internal per-GPU generator endpoint also split large `n` itself, or is splitting in the product pipeline enough?
- UQ5: Does "add 3 apples" mean 3 apples in total or 3 more? And for "add apples" with no number, should the system pick a number or ask?
- UQ6: Did you really approve 24 reference groups on 2026-10-11 (which ones), or does that still need doing?
- UQ7: Should automatic ADD understand Vietnamese and other languages, not only English?
- UQ8: Should "add a large rug" (more than a quarter of the image) be allowed once the Vast run has measured it?

## not_run

- No pytest, Hypothesis, mutant or probe was run (read-only audit). Every finding is `reasoned`.
- Curator store and `knowledge_curator_cli.py` were not inspected (forbidden); the approval state is unverified.
- 250b full telemetry fields and the 274 4/10-reference qualification steps were not traced to completion.
- Canonical root: only `tasks/R3_GPU_BATCH2_TASK.md` was read; nothing was touched.

## Handoff

- **Current status:** audit complete; 5 decision-278 violations (D1-D5), 3 P3 items (D6-D8) and 1 unverified status claim (D9); 8 user questions.
- **What was already done:** read decisions 248-278 and the archived 224/227/247/250/253/257/261/262; traced every user-quantity refusal in generation, edit, AUTO-ADD, SAM plural support and the references path; checked Vast, CI, planner and docs against 262-277; checked the curator claim against git history.
- **What the next agent must do:** the PM puts UQ1-UQ8 to the user; after the answers, an implementer fixes D1-D5 (split/chunk/loop paths named above, with override and failure tests), marks 273 values provisional (D8), and changes R-174/R-176 to "unverified" until the user confirms (D9).
- **What must not be repeated:** the 278 cap sweep (this table plus `tasks/R3_QUANTITY_CAPS_TASK.md` cover it; only `max_plural_candidates` was new); Images Edit `n` semantics research (confirmed from the installed SDK).

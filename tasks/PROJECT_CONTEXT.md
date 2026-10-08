# Project Context Snapshot

## 2026-10-08 N4 precision selection

- **Objective/state:** REVIEWING decision 179 N4 precision implementation; branch `r3-bounded-drift-20261006`, unchanged base/HEAD b395f68. No commit or push.
- **Completed:** validated required canonical dtype/TF32, bfloat16 GPU defaults, explicit CLI/PM overrides, conservative dtype-aware admission, native-BF16 refusal, both TF32 flags applied/verified/restored, precision-bound v3 continuation and labelled outputs. Warm-up v1 operations retained. 341 CPU tests, five focused mutant kills and requested static checks pass.
- **Affected files/evidence:** 21 exact commit paths, row-by-row audit, pre-mortem dispositions, checks and updated single-variant/dtype command in [task handoff](R3_BOUNDED_DRIFT_TASK.md#n4-precision-selection); selected-version research [N065](../docs/note/N065-n4-selectable-precision.md). Small evidence bundle `.tmp/calibration/n4prec-evidence/`.
- **Cleanup:** automatic approval review rejected native PowerShell removal of the verified owned `.tmp/n4prec/` tree as blocked by policy. Zero bytes reclaimed; 230,619,241 logical bytes remain for PM cleanup. No workaround attempted.
- **Risks/next agent:** fresh PM independent review, one user-identity commit, then isolated GPU reruns and strict release/process-exit verification. Admission is conservative, not measured peak fit. GPU/quality/performance/Linux/CI and precision equivalence not_run.
- **Must not repeat:** historical PM float16 results remain float16 exploratory evidence; no evidence relabelling, fallback, profile rewrite, v2-to-v3 rebinding, baseline relaxation, unchanged mutant replay, live command before reviewed commit, or secrets access.

## 2026-10-07 R3-P preservation label-page v3

- **Objective/state:** REVIEWING the high-risk page fix; branch `r3-bounded-drift-20261006`, base `2811e7a`. Original 36-item labels are quality-review evidence only and permanently excluded from preservation calibration.
- **Completed:** recorded request text/provenance, approved-mask outlines on source/output, absolute-difference toggle, one scope-specific question, v3 storage isolation, question-aware export and bounded preview decoding. All 36 image identities retained; 33 local and 3 global; no evidence writes or calibration.
- **Affected files:** offline realdata module/CLI/tests, N057/index, task audit and continuity records. Package: this worktree's `.tmp/r3p-labels-v3/`; canonical images are linked read-only.
- **Risks/next agent:** fresh independent high-risk review, real browser QA (no browser available here), obtain new preservation labels, then N3 ingestion with exact CSV/manifest/image/request/question binding and separate global scoring. No threshold adoption or profile flip.
- **Do not repeat:** never migrate/import old labels as preservation labels; do not regenerate WP8 evidence or rerun diagnosis/calibration/unchanged mutants. Full validation and artifact hashes live in the task handoff.
- **Execution blockers:** canonical Git metadata denies `index.lock`, leaving ten intended files unstaged/uncommitted. Approval policy rejects owned scratch deletion; `.tmp/r3p-label-fix/` remains (81655600 bytes, zero reparse points). PM must clean that exact tree and stage/commit; package and pre-existing temp/evidence remain intact.

## 2026-10-04 F4 code accepted in CPU scope; final Opus pending

- **Objective/state:** REVIEWING final integration. F4 Attempt 1 accepted under decisions 137/138 after Sol 6.1 READY and Gemini READY; single final Opus review pending. Worktree `f4-20261003` stays at `6283edd`, with no commit or push by this docs task.
- **Completed:** exact hash-bound accept/reject proposal, registry-only authority, one W2 child/dispatch, C2/N1 and all-negative revalidation; PM fix explicitly refuses F4 packets in the WP8 parser and keeps a disabled profile roundtrip. Decision 113 acceptance documentation updated once. See [the durable acceptance/audit](R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance).
- **Affected docs:** architecture, upstream operator instructions, configuration reference, N042 historical audit/index, implementation notes, lesson, task acceptance and plan/status/snapshot. Prompt protocol and AGENTS/CLAUDE rules unchanged.
- **Risks/assumptions:** human acceptance grants permission, not semantic or visual truth. Hypernym/synonym negation (138b), wrong visual counts, permanent placement-graph retention, inherited typing debt and prior blocked scratch cleanup remain explicit residuals. H200 settings are recommendations, not measurements.
- **Next agent:** final Opus review, PM integration/freeze, fresh qualification of all seven changed top scopes in the final GPU batch, then CI/release decisions. GPU live, Linux live, CI and quality/performance are `not_run`. Do not rebind historical evidence, waive C2/N1 failures, replay spent claims, add another approval mechanism or repeat unchanged tests/mutants.

## 2026-10-03 N1 integrated; WP8 attempt 2 running; F4 plan accepted

- **N1 (decision 137a):** merged into main as `11f80c6`; the final Opus review returned READY.
  - Placement modifiers are certified only for the head-independent `coherent`, `intact` and `lakeside`. Every other modifier on a missing object goes to human review.
- **WP8 harness:** round 1 found 7 P2 findings, all accepted. Astra runs attempt 2 in `wp8h-20261003`; this is a PM decision pending user review, under decision 135. Round 2 (Sol 6.1 plus Gemini) is the last; then one Opus final review.
- **F4 (decision 137b/c):** the plan `tasks/R2_F4_REVIEWED_PLACEMENT_PLAN.md` in `f4-20261003` is accepted (Sol READY). Code starts after the WP8 merge, through the WP8 W2 reviewed-plan fork; the reviewer may only accept or reject the exact proposal.
- **Then:** code freeze with the local full suite, the final GPU batch, one push and one CI run.

## 2026-10-03 C2R integrated

C2R (Astra Attempt 6) is merged into main after Sol 6.1 and Gemini returned READY and the one final Opus 5.5 integration review returned READY. The residuals are in [the task acceptance section](R2_C2R_RESIDUALS_TASK.md#acceptance); N1-residual is a PM decision pending user review, and Sol F4 needs a user decision after R2. Remaining R2 work: the WP8 harness (Opus implementation running, then Sol 6.1 plus Gemini review), code freeze, the final GPU batch, then one push and one CI run.

## 2026-10-03 START HERE: code phase before the final GPU batch (paused for a machine restart)

- **State:** IMPLEMENTING and REVIEWING. Main is local only; **do not push**. Decision 124 holds code pushes until the end of Plan R2, then one push and one Windows plus Ubuntu CI run. Docs-only pushes are allowed, but main now holds unpushed code commits, so any push triggers CI.
- **Main HEAD:** `4d709ed`, local.
  - Since the last push it contains the R-F1 merge (`890e7ad`), the P3 residual bundle merge (`40b5696`), the briefs, the STATUS records and the condensed AGENTS.md and CLAUDE.md (`4d709ed`).
- **New user decisions:** 125 (WP8 excludes Qwen this time) and 126 (C2 kept-host exemption approved). CA F2 was already approved by decision 115.
- **Rule:** while the user is away, never block on a question; decide conservatively, log it, and continue.

### Work in flight (worktrees under `.tmp/worktrees/`)

1. **C2 missing-object placement** (`c2-20261002`, base `2601c54`, uncommitted; manifest `.tmp/c2/reports/candidate-manifest.json`, 43 entries).
   - Opus 5.5 implementer, tier 3. All **4 of 4 attempts are used**.
   - Attempt 4 delta reviews: **both FAIL**, each on one narrow lexical bypass of the count parser.
     - Sol `C2A4_REVIEW_SOL61.md`: "< exactly 3 cats" gives 3; the parser checks only the token directly before the number.
     - Opus `C2A4_REVIEW_OPUS55.md`: "doesn't have two cups", "cannot", "nor", "neither" and "nobody" give 2.
   - Everything else is confirmed fixed across Attempts 1-4: relations, kept host, occlusion, negation, keep boxes, host contact on the SAM mask, the V08 scene objects, the profile round trip, and the deadline validator.
   - **Next:** tier 4 escalation, one attempt (Astra first, because this is code). Fix list:
     - (a) validate the **entire** quantity prefix: every token before the cardinal must come from the closed lead list; any other token, including a separated symbol, gives `placement_count_unestablished`;
     - (b) refuse `n't`/`n’t` contractions, `cannot`, `nor`, `neither`, `nobody` and `nothing`;
     - (c) add billion and trillion (P3);
     - (d) a tracked test pinning the exact noun-phrase rule for outside COUNT requirements (Opus N5);
     - tracked cases for every probe.

     Then a delta re-review by Sol 6.1 and Opus 5.5.
   - **PM wording fixes at integration:** the docstring at `observation_audit.py:9` still says V07; Attempt 1 F4 in `docs/architecture.md:39`; Opus N4 on the count sentence.
   - **Before the live C05 run,** the add proposal must say "children" ("child" does not bind).
   - Main moved since the C2 base (R-F1 and P3 touched other modules), so the PM merges and resolves.
2. **P6 B3 launcher** (`b3l-20261003`, base `5083f0c`).
   - Sol 6.1 implementer, tier 2 attempt 1, resumed after the PM ruling: device check by bounded active-lease observation, with `not_observed` never counted as a pass, and no `service-info` contract change.
   - **Status at restart (2026-10-03 06:15):** the Sol process was still running and is **killed by the restart**. No handoff `final2.md` exists.
     - It had reached its late gates: mypy win32 and linux at 05:53-05:56, a "pytest-final" run at 06:09 and a "port-delta" run at 06:11.
     - Uncommitted work in the worktree:
       - new files: `src/image_correction/b3_cluster_smoke.py`, `tests/unit/test_b3_cluster_smoke.py`, `scripts/b3-launcher.example.json` and `scripts/b3_launcher_mutations.py`;
       - edited files: `README.md`, `docs/deployment.md`, `implementation-notes.md`, `scripts/README.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/STATUS.md` and the task file, whose "Attempt 1 (resumed)" section has a pending Completion report.
     - The worktree's `STATUS.md` and `PROJECT_CONTEXT.md` edits must not overwrite main's copies; the PM merges those by hand.
   - **Resume:** start a new Sol 6.1 `codex exec` in the same worktree. Tell it to continue from its existing uncommitted changes:
     - re-run only the focused tests, the mutants and the lint/mypy gates it had not finished;
     - write the Completion report, Configuration audit and handoff to `.tmp/b3l/final2.md`;
     - refreeze `.tmp/b3l/reports/candidate-manifest.json`;
     - delete its scratch (`.tmp/b3l/pytest-*`, `mypy-*`, `env`).

     It is the same attempt 1, because the interruption was external. Then the two reviews (fresh Sol 6.1 and Opus 5.5).
   - Reviews: a fresh Sol 6.1 and Opus 5.5 (high-risk lifecycle).
3. **P7 WP8 plan** (`wp8p-20261003`; the plan is `tasks/R2_P7_WP8_PLAN.md`).
   - The fresh Sol review (decision 90) is **FAIL** (`.tmp/review/WP8_PLAN_REVIEW_SOL61.md`).
     - F1: the 2/4-px mask-dilation experiment (decision 37 area) was replaced by feathering; restore the dilation runs.
     - F2: audit references do not reach the SOURCE-only observation audit; keep reference comparisons in the reviewed-plan lane (decision 77).
   - Apply option B (decision 125) everywhere, using the edit map in the review.
   - **Next:** plan attempt 2 by Sol 6.1, then a delta review, then the WP8 harness implementation (code before GPU).

### After the code phase

1. Merge C2, B3 and the WP8 harness into main.
2. Run lint, mypy and the local full suite once (`.tmp/pm-scripts/full_suite.ps1`, about 48 min).
3. Final GPU batch, one heavy job at a time, about 5 min of cool-down, and at least about 17.5 GB of free RAM:
   - requalify the SDXL service (plain CLI), SDXL served, FLUX service, FLUX HTTP and FLUX served reports, then rebind `configs/dev.yaml`;
   - D2, at most 2 Gemini calls (runbook `R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md:1315-1353`);
   - WP10: a fresh job, review registration, `stages` and `manifest`; rebuild `wp10-reauth.local.yaml` from the current `dev.yaml`;
   - B3 live;
   - WP8 with SDXL and FLUX only, including the C2 V08 grounding check; set `approved_scope` in dev only if it passes (decision 124b).

   The 6 Qwen reports stay stale.
4. One push, then one Windows plus Ubuntu dispatch, read once.
5. The P8 Astra audit.
6. The final Vietnamese report (artifact plus chat).

### Cleanup pending

- **rf1 and p3b:** remove these worktrees after CI is green, archiving the cited reviews under `.tmp/pm-archive/`.
- **Ignored `configs/evaluation/*.local.yaml`:** profiles reused in the GPU batch need `placement_planning: null`, because the key is now required.
## 2026-10-02 START HERE: P4b live requalification integrated on main

- **State:** TESTING, then delivery.
  - The full suite runs once on main with the P4b commit, then one push.
  - After that, the Windows + Ubuntu CI dispatch (decision 118: P4b is a completed feature).
  - The user is away; PM decisions are logged in [STATUS.md](STATUS.md) as pending user review.
- **Done since the previous snapshot:**
  - The pre-P4b residuals were pushed, and CI is green on Windows and Ubuntu.
  - Decision 118 CI schedule: Ubuntu runs per push with xdist `-n 2` plus a serial lifecycle phase, and coverage is measured on Ubuntu only.
  - Decision 117 cleanup.
- **P4b:**
  - All 13 dev editor reports were requalified live under `runs/r2-p4b/20261002-075438/` and rebound in `configs/dev.yaml`.
  - The Qwen dev references stepped down to N = 2: the N = 3 reference edit peaked at 6,308 MiB, and its HTTP run failed resource admission.
  - The SDXL service report comes from an observe-only wrapper run. This is a PM decision pending user review: the plain CLI loses a harness deadline-accounting race (residual R-F1).
  - Reviews: Opus 5.5 READY; Sol 6.1 FAIL on the audit record only. The PM fixed the record, docs and claims.
- **Next, in order:**
  1. Push, then the CI dispatch.
  2. D2 live: at most 2 Gemini calls, using the runbook in `R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md`.
  3. P5 WP10; P6 B3 smoke; P7 WP8 E2E; missing-object placement; P8 Astra audit; final Vietnamese report.
- **Open residuals:**
  - R-F1 (P2, harness and scheduler; see `tasks/R2_P4B_LIVE_REQUAL_TASK.md`). It stales the dependent service, HTTP and served reports, so it lands with the next requalification batch.
  - D7b pending-tuple loss on asset switch, and the conflict-create key reset.
  - SAM exact-budget test; UNC and CA F2.
  - Opus RESID3 notes.
  - Hash-scope test caching (task chip).
- **Must not be repeated:**
  - the N = 3 Qwen 1536 chain on the 8 GB GPU;
  - an SDXL service rerun until it passes;
  - rebinding the kept failure directories;
  - the P4b reviews and probes.
## 2026-10-02 START HERE: pre-P4b residuals, D2 revision and the Windows ACL fix integrated on main

- **State:** TESTING. The canonical full suite runs on main at merge `883beda`, then one batched push and one CI read follow. The user is away; the PM continues Plan R2 with conservative, reversible decisions logged in [STATUS.md](STATUS.md).
- **Done:**
  - P4a; D6; D7a and D7b (pushed at `9bd5c24`).
  - Windows secret ACL probe timeout of 30 s, safety-bound, which fixed the Windows CI flake.
  - D2 two-reference experiment revision, which never qualifies a route.
  - Pre-P4b residuals:
    - candidate ACCEPT derives composite obligations from the persisted report;
    - a changed route refuses with `candidate_review_route_mismatch`;
    - a legacy native report is accepted only with a null composite;
    - the pre-review budget check skips runtime-refused routes, and programming errors propagate to the generic runtime recovery.
  - Operator test hygiene: the test no longer leaves a run under `runs/operator-tests/`.
  - Each item passed two independent reviews. The final PM P2 fix was reviewed READY by a fresh Sol 6.1 and a fresh Opus 5.5.
- **Decisions in force:** 109-116, including D2 slot 2 non-qualifying, residuals fixed before P4b, and P4b GPU runs allowed while the user is away (one heavy job at a time, about 5 minutes of cool-down). Code pushes are batched; docs-only pushes skip CI.
- **Next, in order:**
  1. Full suite, push and one CI read.
  2. Remove the p4a, d6, d7a, d7b, d2x and resid worktrees after green CI, and report the GiB reclaimed.
  3. P4b GPU requalification (13 reports). Served evidence is stale because hash-scoped files changed.
  4. D2 live: at most 2 Gemini calls, using the runbook in `R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md`.
  5. P5 WP10; P6 B3 smoke; P7 WP8 E2E; missing-object placement; P8 Astra audit; final Vietnamese report.
- **Pending user decision:** whether to delete 280 leftover synthetic test directories in `runs/operator-tests/` (about 0.31 MiB). The PM recommends deleting them.
- **Open residuals:**
  - D7b pending-tuple loss on asset switch, and the conflict-create key not reset after a definitive refusal;
  - SAM exact-budget test (P3); UNC and CA F2;
  - Opus RESID3 notes: the budget refusal code can mask a non-budget refusal (behaviour unchanged from base); an `rmtree` failure in the operator test can mask the original failure.
- **Must not be repeated:** reviews, mutants and focused suites already run on these bytes; the full suite before a new integration.

## R2 planner binding Attempt 1 candidate (2026-10-01)

- **Objective/state:** decision 106.3 explicit entity bindings, REVIEWING after final focused acceptance; fresh PM-assigned reviews pending. Worktree `planner-binding-20261001`, branch `codex/planner-binding-20261001`, base `dd75b06`; no Git delivery.
- **Completed:** payload v3 / wire v4, same-segment reply indexes, precise validation and conservative source/inference refusals; optional durable version/agreement evidence; prompt V11; Gemini projection; WP13 producer/scorer support; tracked standalone oracle, legacy-fixture and failure tests. Operator settings and frozen gold are unchanged.
- **Evidence:** final focused selection: 662 passed/1 unavailable-converter skip; Ruff/format and win32 mypy passed. Final mutation run killed 41/41 after isolated negative controls replaced masked tests. Baseline import origins and seven runtime/script byte hashes match the final candidate. Full suite, real tokenizer/grammar, GPU/providers, quality/performance and independent reviews are not_run. See `R2_PLANNER_BINDING_TASK.md` for the audit/stale inventory and `.tmp/review/candidate-manifest.json` for the freeze.
- **Risks/next-agent essentials:** same-segment entity bindings only; v3 missing bindings fail scoring where expressible. WP9/WP10 and FLUX/Qwen HTTP, served and capacity-one scopes include changed source bytes and must be requalified in P5. Preserve old evidence and authorization bindings. PM obtains fresh Sol and Opus reviews, integrates, and runs the canonical suite. No score gain or visual acceptance is claimed.

## 2026-10-01 D3 Attempt 1 worktree candidate

- **State:** D3 BLOCKED for release; offline implementation frozen for independent review, unmerged and uncommitted. This entry is scoped to codex/d3-loaders-20261001 at b677008, not a claim of PM integration or Plan R2 completion.
- **Objective/result:** Klein 4B distilled/native-mask and Qwen-Image-2.1/reference-edit now have explicit safetensors snapshot and single-transformer component adapters, with official-companion/manifest/header/meta-key-shape proof and private worker selection. Their descriptors are not_live_qualified. Existing GGUF artifact identities and dev profile selections remain unchanged.
- **Evidence:** focused suites 374 passed/6 skipped; D3 74 passed; source-scope suite 47 passed; Ruff check/format and mypy (151 modules) pass. Single full run: 5313 passed, 64 failed, 45 skipped, 14 errors, 3 warnings; worktree-local venv/processor prerequisites missing. No baseline suite rerun or inferred Linux/GPU result.
- **Affected files:** full path/hash list in `.tmp/review/candidate-manifest.json`; audit/commands/limitations in R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md. Includes the pre-existing D5 brief delta, which this implementer preserved without editing. New source is editor_safetensors.py; source hash scopes now include it, so old qualification requires stale inventory/requalification.
- **Next-agent essentials:** PM obtain fresh same-family/cross-family review under section 13, resolve shared-venv test assumptions without duplicating/installing, integrate only accepted work, then prepare separately authorized manifests and live GPU/Images Edit/concurrency/quality evidence for the new identities. Preserve all old report bytes. No download/network/GPU/provider/secret/Git permission expanded.

## R2 D5 Attempt 2 candidate (2026-10-01)

- **Objective/state:** REVIEWING source candidate / BLOCKED for native Windows
  launcher acceptance and Linux CPU CI; two Attempt 1 reviews were NOT READY.
  Worktree branch codex/d5-linux-containment-20261001, unchanged HEAD b677008.
- **Completed:** retained failed-launch handles, half-close/terminal proof, owner
  persistence after errors/absolute escalation window, bounded reason diagnostics,
  total stop/startup deadlines, fd/pipe and telemetry fixes, negative guard tests,
  nested Linux CI case and FLUX/Qwen runner override tests. Windows Job branches
  remain unchanged in behavior. No new setting; row-by-row audit in D5 task.
- **Evidence:** requested four-file focused selection retains the known absent
  .venv native test failure; Linux process cases remain not_run locally. Final
  exact counts/commands, mutation table and hashes are in the task/manifest.
- **Risks:** D-state ancestors can retain an unverified guardian indefinitely.
  Source/mock checks do not prove Linux syscall behavior. Known concrete stale
  report/authorization paths are in STATUS; complete registry census is not_run.
- **Next:** PM fresh Sol/Opus re-review, approved native launcher and Ubuntu CPU
  CI, then separately authorized fresh live evidence; never rebind old evidence.
  Other process-group Linux paths are outside D5. Full suite was not repeated.
- **Boundary:** no installs, network, GPU/provider calls or Git delivery. Initial
  PM D3 edits remain untouched and are labelled separately in the freeze.

## 2026-10-01 D2 Attempt 4 isolated candidate (CPU implementation)

- **Objective/state:** REVIEWING in `codex/d2-gemini-refs-20261001`, base `0cd0099`; the Attempt 3 reviews (Sol 6.1 NOT READY, Opus 5.5 READY with P3s) repaired by Sonnet 5.5 (tier 2 attempt 4, its last). Fresh independent reviews, PM integration with `4c2a6d6` and live qualification remain pending.
- **Completed:** per-run nonce derives which of eight vetted colours each slot carries (report schema 4, loader re-derives, tolerance cap 0.2); the report, witness and loader bind each call's exact ledger row so a forged same-instance ledger is refused; ledger paths are project-relative POSIX; preflight also builds and closes a client and probes the accounting namespace; tracked tests kill Opus v2 and v10; the influence claim states its assumptions (two-state per slot, independent calls, a provider without fixture knowledge). The Attempt 2 four-slot claim stays withdrawn.
- **Validation:** focused selection 482 passed/one Windows symlink skip; Ruff check/format 361 files and Windows mypy 151 source files passed; 79 of 81 adapted Sol/Opus and new Attempt 4 mutants killed (n5, n6 equivalent by construction; Opus v8, v12 equivalent). Full suite/CI/live/quality are not_run.
- **Decision pending user review:** PM decision 2026-10-01 (conservative, reversible) that the loader is portable and file identity is execution-only. Out of scope and documented: wholesale ledger forgery by an administrator and a provider that holds the nonce. Nearly any later commit to a scoped module stales the report; renewal needs a new budget decision.
- **Next-agent essentials:** verify the refrozen `.tmp/review/candidate-manifest.json` and the [Attempt 4 completion/audit](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md), obtain fresh reviews, integrate compatible D1/D4 changes, reconcile full-suite prerequisites, freeze source, run the separate provisioning (record the printed ledger instance ID in STATUS) and only then the six-call PM runbook, considering `--color-distance` above 0.08 (cap 0.2). D2 spending counts in R2's 50 calls.
- **Risk:** Attempt 1 to 3 reference reports are obsolete; Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service reports are stale. Preserve bytes; no rebinding. The loader compares recomputed JPEG colour fractions exactly, so another Pillow/libjpeg build could refuse the report (fail closed). Instruction-only evidence does not qualify soft-guide routes. Colour influence does not establish identity, preservation or E2E/visual acceptance.

## 2026-10-01 D2 Attempt 3 isolated candidate (superseded by Attempt 4)

- **Objective/state:** REVIEWING in `codex/d2-gemini-refs-20261001`, base `0cd0099`; both Attempt 2 re-reviews repaired by Sonnet 5.5 (tier 2 attempt 3). Fresh independent reviews, PM integration with `4c2a6d6` and live qualification remain pending.
- **Completed:** baseline plus one single-slot intervention per reference (five calls, one reserved, six total); a slot passes only if its own quadrant follows the new reference, loses the baseline colour and every other quadrant keeps it; report schema 3 with loader-re-derived per-slot comparisons; exercised count 0 or 4; key/request preflight before durable state and witnesses in the adapter hook; portable loader (instance ID, count, witness digests) with file identity only on the execution path; atomic provisioning that refuses a missing ledger and prints the instance ID. The Attempt 2 four-slot claim is withdrawn.
- **Validation:** focused selection 404 passed/one Windows symlink skip; Ruff check/format 361 files and Windows mypy 151 source files passed; 45 of 47 adapted Sol/Opus and new Attempt 3 mutants killed (two redundant loader guards are equivalent by construction). Full suite/CI/live/quality are not_run.
- **Decision pending user review:** PM decision 2026-10-01 (conservative, reversible) that the loader is portable and file identity is execution-only. Nearly any later commit to a scoped module stales the report; renewal needs a new budget decision.
- **Next-agent essentials:** verify the refrozen `.tmp/review/candidate-manifest.json` and the [Attempt 3 completion/audit](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md), obtain fresh reviews, integrate compatible D1/D4 changes, reconcile full-suite prerequisites, freeze source, run the separate provisioning (record the printed ledger instance ID in STATUS) and only then the six-call PM runbook. D2 spending counts in R2's 50 calls.
- **Risk:** Attempt 1 and 2 reference reports are obsolete; Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service reports are stale. Preserve bytes; no rebinding. Instruction-only evidence does not qualify soft-guide routes. Colour influence does not establish identity, preservation or E2E/visual acceptance.

## 2026-10-01 D2 Attempt 2 isolated candidate (superseded by Attempt 3)

- **Objective/state:** REVIEWING in `codex/d2-gemini-refs-20261001`, base `0cd0099`; both Attempt 1 NOT READY reviews repaired. Fresh independent same/cross-family reviews, PM integration with `4c2a6d6` and live qualification remain pending.
- **Completed:** canonical R2 ledger accounting with explicit first provisioning, instance/file identity, durable call witnesses and concurrent-run refusal; report v2 binds path/instance/count and instruction-only profile. Every claimed reference changes A/B and must pass its own quadrant metric. Fixture-derived tolerance/margin bounds are consumer-enforced. Exact D2 import closure contains 140 modules.
- **Validation:** final requested selection 367 passed/one Windows symlink skip; D2/scope 110 passed; Ruff check/format 361 files and Windows mypy 151 source files passed. Sol four mutants and all Opus 18 killed (m18 needed a supplemental SDK-drift test). Both legacy budget probes refused before dispatch; fresh copied-source rollback mutation refused as stale. Full suite/CI/live/quality are not_run in Attempt 2. No provider, canonical ledger, credential-content, dependency, GPU or Git-delivery action.
- **Next-agent essentials:** verify the 24-file `.tmp/review/candidate-manifest.json` and [completion/audit](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md), obtain fresh reviews, integrate compatible D1/D4 changes, reconcile full-suite prerequisites, freeze source and only then authorize the [six-call PM runbook](../docs/editors.md#d2-reference-influence-gate-and-pm-command). Preserve ledger/accounting/evidence; D2 spending counts in R2's 50 calls.
- **Risk:** Attempt 1 reference reports obsolete; Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service reports stale. Preserve bytes; no rebinding. Instruction-only evidence does not qualify soft-guide routes. Colour influence does not establish identity, preservation or E2E/visual acceptance.

## 2026-10-01 policy update (read with the checkpoint below)

- **Routing:** the multi-agent policy changed (STATUS decision 101; AGENTS.md/CLAUDE.md section 13).
  - Models: Sonnet 5.5 (`claude-sonnet-5-5`) and GPT-6.1 Sol (`gpt-6.1-sol`) replace Sonnet 5 and GPT-6 Sol.
  - Ladder: Luna ×2 → Sol/Sonnet ×4 (2 + 2) → Opus ×3 → Astra/Fable ×2 (1 + 1) → `BLOCKED`.
  - Review: fresh, never weaker than the implementer, cross-family plus same-family for Codex work.
  - Advisory: Astra or Fable only for high-impact decisions.
- **In-flight work:** B3 security QA and Qwen integration follow the new policy; spent attempts still count.
- **CI:** GitHub Actions works again (decision 102), so CI and the Linux suite results must be reported for real.
- **Pending at the next session start:** verify that the new `sonnet-qa-high` and `fable-advisor-high` agent definitions load, and that pinned full model IDs are accepted.

## 2026-09-29 START HERE — latest authoritative checkpoint

- Read [HANDOFF_20260929_P3_CHECKPOINT.md](HANDOFF_20260929_P3_CHECKPOINT.md) first. It supersedes older active-state statements below and contains worktree locations, report hashes, exact next steps and non-repeat rules.
- **State:** R2 `IMPLEMENTING`, P3 `REVIEWING`. FLUX is integrated/pushed and its canonical suite passed. Qwen independent QA is now READY for CPU/source integration; B3 author is finished but independent security QA has not started. Neither runtime candidate is merged into main.
- **Next:** freeze B3 and dispatch independent security QA; PM integrate accepted Qwen, then accepted B3 and run combined canonical gates. Resolve TLS-aware B3 qualification and complete stale-evidence inventory before P4 GPU qualification, then WP10/B3/WP8.
- **Limits:** no new GPU/image E2E pass, no new paid call or real-key use. Qwen correction references remain unqualified; CI is `not_run` due to quota. All current agents completed; preserve their uncommitted worktrees. This user-requested checkpoint is documentation-only.

## 2026-09-28 user started the continuation plan

- **Active independent Qwen QA:** Author froze 40 files at base `490978c`; PM matched all author/copy SHA-256 values and started fresh Sol/high in the prepared QA worktree. See `.tmp/pm-continuation/qwen-p3-candidate.json` and `R2_QWEN21_PREFLIGHT_QA_TASK.md`. Author's final targeted evidence is 245 passed/1 skip, 8 mutation/composition tests (six mutants killed), 143 post-edit FLUX regressions and mypy/Ruff clean. Main runtime is not merged; independent review and combined canonical gates remain. QA explicitly checks early authorization and whether reference handling is a legitimate capability limit rather than a hidden restriction.

- **P3 checkpoint (not acceptance):** Qwen author reports 191 affected tests passed, one Windows symlink skip, and 47 import-closure tests passed; mutation/audit and independent QA remain. PM prepared `codex/qwen21-preflight-qa` in `.tmp/worktrees/qwen21-preflight-qa-20260928`, base `490978c`, but has not applied/frozen the author candidate or started QA. Its 25 tokenizer/metadata files (31,878,248 bytes) match canonical files; no weights/environment were copied. Shared interpreter/source/temp origins were verified. B3 author is separately testing all service credential/TLS paths. These are author checkpoints, not integrated or live evidence.
- **Rules delivered:** `444aa4a` is pushed to `origin/main`; AGENTS.md/CLAUDE.md match at SHA-256 `55f2725bf2a13ae8f7d3a9953bca7f2f3ea0a4fced955582d6158a878deb640a`. They explicitly require compatible worktrees to reuse the canonical read-only `.venv` and permit opaque Python runtime key use. PM/implementers corrected late discovery of checked-in `config-audit` and `handoff-report`; do not retroactively claim they were preloaded.

- **Latest P3 decision:** User selected explicit loopback-only B3 temporary credentials with independent security QA; real credentials may still be loaded/used by project Python without agent inspection. GPT-6 Sol/high implements [the bounded task](R2_B3_LOOPBACK_SECURITY_TASK.md) in `codex/b3-loopback-security`, `.tmp/worktrees/b3-loopback-security-20260928`, base `c552c5a`. No real secrets, GPU or cloud in this task. PM reconciles shared configuration/composition files after separate reviews; Qwen and B3 must both clear source gates before P4.

- **Active P3:** GPT-6 Sol/high is implementing the approved Qwen preflight in `.tmp/worktrees/qwen21-preflight-20260928`, branch `codex/qwen21-preflight`, base `490978c170a146ec1d374744c8fa7145a095c3b6` (planning docs atop delivered FLUX). Main is PM-owned. Shared read-only `.venv` imports were verified; only 18 approved Qwen metadata/processor files and seven FLUX tokenizer files were copied, no weights or network. Independent QA and canonical full verification follow the frozen candidate; no GPU until source freeze.

- **Completed P3 inventory:** GPT-6 Luna/medium delivered [B3/WP8 prerequisites](R2_B3_WP8_PREREQUISITES.md) from `codex/b3-wp8-prerequisites` at `58925cd`; PM verified the credential/hash issue and obtained the choice above. WP8 still needs its editor-comparison harness and approved C01/C13 reference variants; its existing evaluator covers planning, not image comparison. Accepted Decision 76/78 fixes stay closed.

- **Delivered P2:** `ec1e31c08841fbed0fccd9d377f4ced824669415` committed on `main` and pushed successfully to the confirmed GitHub `origin/main`. Subsequent planning/assignment documents were pushed through `58925cd0aed2860c27078170ab137cf3664c84c6`. CI remains unavailable, not passed. Qwen implementation is now active as described above.

- **State:** `IMPLEMENTING` R2; the user explicitly authorized execution of `R2_PM_WORKTREE_DELIVERY_PLAN.md` in order. The older paused entries below are historical.
- **Completed:** P1 independent QA and P2 local gates/Git delivery. Accepted FLUX source plus PM's reviewed no-mask test: **5,055 passed, 28 skipped, one upstream deprecation warning; coverage 87.64%**. Repo Ruff/format/Flake8/mypy and synchronized-rule checks pass. See [PM integration report](R2_PM_FLUX_INTEGRATION_REPORT.md). No GPU or paid call in this continuation.
- **Environment (latest user choice):** Reuse the canonical project `.venv` read-only; do not create more duplicate environments or acquire packages. Every worktree still owns source/temp/cache, sets explicit `PYTHONPATH`, disables user packages/dependency bytecode writes and asserts import origin. PM verified that the shared interpreter imports `correction_production` from Attempt 3's source and uses its temp directory; pinned tokenizers/Gemini SDK are available. Earlier missing-wheel blocks are superseded by this user-approved environment choice, not by network permission. The two initially created worktree `.venv` directories are unused but retained: the cleanup command was rejected by tool policy before execution; do not bypass that refusal.
- **Decisions:** Qwen-Image early-token checks join this batch before combined requalification; Codex PM may review another agent's WP10 packet after independent QA. Actions quota remains exhausted, so CI is `not_run`.
- **Next:** Freeze and independently review the Qwen candidate, resolve the B3/WP8 prerequisite inventory, then integrate and run canonical full gates. All prior live qualification stays stale; do not start GPU until P3 source changes are accepted. Do not repeat completed FLUX research/tests merely because historical entries below describe earlier checkpoints.

## 2026-09-28 continuation planning under Codex PM

- **Current task:** User requested a plan with PM-owned design/acceptance and agents in separate worktrees, integrated by the PM. Read [R2_PM_WORKTREE_DELIVERY_PLAN.md](R2_PM_WORKTREE_DELIVERY_PLAN.md) for execution mechanics. No runtime edit, worktree launch or GPU run is authorized by this planning-only entry.
- **Confirmed:** Actions quota is exhausted; report local Windows gates separately and Ubuntu CI as `not_run`. Preserve main's uncommitted FLUX Attempt 2; QA2 must see those bytes, not only `efc7026`.
- **Confirmed choices:** Include Qwen-Image pre-authorization token checks before combined qualification. Codex PM may review/register a packet prepared by another agent after independent QA, truthfully naming the agent reviewer; this supersedes the prior Claude-or-user-only reviewer restriction. The packet author cannot self-approve.
- **Next after approval:** PM baseline manifest and isolated QA2; reviewed baseline commit; scoped worktrees and independently reviewed merges; finish hash-affecting changes before one combined GPU qualification. Do not restart historical V07 work or reuse stale evidence.

## 2026-09-28 START HERE (authoritative over every older section below)

- **Paused by the user (2026-09-28, about 14:45 Asia/Saigon).** The current state, the ordered next steps with ready Codex prompts, the open user decisions and what must not be repeated are in [HANDOFF_20260928_USER_REVIEW.md](HANDOFF_20260928_USER_REVIEW.md). That file supersedes the "Next, in order" list below. Continue only after the user says so.

- **State:** `IMPLEMENTING` R2.
- **Decision-76/78 WP accepted:** A01, A03, A08 and the registry trust boundary (decisions 93-94) passed after Attempt 8 (Astra 5), the last attempt granted by decision 99.
  - QA8 was READY with no findings (`.tmp/codex-reviews/d76-qa8.txt`).
  - PM full suite: 5019 passed, 28 skipped; ruff, format and mypy are clean.
  - The attempt history, field and cross-artifact tables, and handoffs are in [R2_D76_AUDIT_FIXES_TASK.md](R2_D76_AUDIT_FIXES_TASK.md).
  - A capacity-one test failed once and has not recurred. It stays visible as a possible timing race.
- **Stale after decision 76:**
  - 10 editor qualification reports;
  - the WP10 manifest (7 implementation and 1 profile mismatch);
  - 36/15/15 historical correction blobs.
  - The stored WP10 authorization correctly refuses as stale, because its local profile keeps the historical threshold 2. Under decision 98, an agent re-reviews a fresh tags-mug job under a threshold-1 profile.
- **Decisions 95 and 97:** the WP13 Gemini replay (N045) shows mostly a Qwen model limit, plus a residual contract limit. No live Gemini arm is run.
- **Done:**
  - Decision 62: commit `c757b98`.
  - WP13: phases A, B and C. No planner candidate qualified on tuning (V09, C, X and D all scored 0/5 effective), so V09 stays. The held-out set is unused. See N044 and STATUS.
  - WP10 `gpu_live` manifest `3e09fcbd…` covered the stage calls at its recorded source revision; the current decision-76/78 edits intentionally stale its implementation hashes. VLM concurrency smokes are not yet bound to current sources.
  - WP12-B2f: CPU guards, wide evidence scopes (decision 89), and 13 bound GPU artifacts under `runs/r2-wp12b2f/`. Current source edits stale 10 qualification reports; two Qwen base reports and one Qwen service report remain current under their narrower scopes. All 35 checked profile bindings still match retained artifacts. One GPU re-run of the affected routes is planned after this WP and before WP12-B3/WP8.
- **Working mode (decisions 85, 88, 90-92):**
  - Codex does all implementation, GPU runs and QA. A fresh read-only Sol thread reviews high-risk work.
  - Default escalation per task: Sol x3, then Astra x3, then `BLOCKED`. Decision 99 granted two extra Astra attempts for decision-76/78; both were used.
  - Every Codex job gets a background waiter.
  - The PM verifies, commits and pushes (CI is not_run until the Actions quota resets).
  - Gemini: at most 50 calls for R2 in total, 25 of them still unused.
- **Next, in order:**
  1. WP10 re-authorization (decision 98):
     - Codex prepares a fresh tags-mug job and a review packet (`.tmp/codex-prompts/wp10-reauth-packet.md`).
     - The PM reviews it and registers it with an agent `reviewer_id`.
     - One GPU session then re-runs the WP10 stages, the 10 stale editor reports and the VLM concurrency smokes, followed by rebinding and QA.
  2. WP12-B3.
  3. WP8: Codex writes the plan, Sol reviews it, then the PM starts (decision 90). Carry the known quality limits: the SDXL served mug stays white, FLUX repaints only partly, and planner items are compound with no verified attribute binding.
  4. Astra audit 2.
  5. The final Vietnamese report, including the pending PM decisions from `.tmp/pm_pending_status_updates.md`.

## History (2026-09-27 and earlier; superseded)

The sections below preserve earlier decisions and evidence. Their active-task, licensing, release, and quality statements are historical; use the 2026-09-28 snapshot and tasks/STATUS.md for current state.

### 2026-09-27 snapshot (superseded by the 2026-09-28 section above)

- **State:** `IMPLEMENTING` R2.
- **Done/current:** WP12-B2, B2b and B2c (commits `4985ae7`, `357c045`, `e9ff47f`), and WP12-B2d with B2e. QA3 rejected B2f Attempt 3's allowlist for a class-creation-hook P1. **PM decision pending user review:** Attempt 4 (Astra 2, final decision-87 escalation) retires all definitions-only exemptions and requires full entry-root closure equality. P1 **FIXED**, CPU acceptance complete; `REVIEWING` pending independent QA. Only tests and B2f docs changed. Four ordered scope lists/digests remain identical (134/134/136/137 files), preserving the exact **13-report** stale inventory and GPU ordering. All 16 historical exclusions stay hashed; 8/8 copied-manifest mutations are rejected. Focused: **47 passed in 44.80s**. Full suite: **4766 passed, 28 skipped, 1 warning in 420.49s (0:07:00)**. Ruff/format/mypy and scoped diff checks pass. The task's Attempt 4 contains the audit and handoff. Obsolete ignored mutation cleanup was blocked by automatic approval review; artifacts remain labelled historical. No runtime/evidence/WP13 edits, install, network, GPU, commit, push or stash occurred. Independent QA and live qualification remain separate gates.
- **Working mode (decisions 75, 81):**
  - Codex GPT-6 Sol writes code; a fresh Sol thread reviews read-only; the PM verifies and commits.
  - Opus QA only for high-risk work. GPU runs are done by an Opus agent, or by Codex under decision 80.
  - GPT-6 Astra is used rarely, for pipeline-level audits (N042 now, and again after WP8).
  - Codex writes in `.tmp/worktrees/` while another writer uses the main checkout.
- **Next, in order:**
  1. Finish decision 62: the Codex patch in `.tmp/worktrees/d62-flaky` still has its editor and SAM child tests to run from the main checkout.
  2. WP13 (planner prompt, decisions 52, 57 and 67; N042 A06), together with WP12-B2f (the B2e review follow-ups) and the editor evidence re-run.
  3. The decision-76/78 WP: A01, A03, A08, and the A12 cleanup of this file.
  4. WP12-B3.
  5. WP8 (decisions 46, 49, 69, 71-73, 77, 79).
  6. Astra audit 2.
  7. The final report.
- **Stale:** the VLM manifest `af347642…` (WP13), plus the **13** WP12-B2f reports listed in `R2_WP12_B2F_TASK.md` Attempt 3. Requalify the two Qwen base geometries and Qwen service before Qwen HTTP/served evidence. SDXL and FLUX base/service are not newly invalidated by Attempt 3. Old evidence bytes and profile bindings remain unchanged.

### 2026-09-25: R2 implementation in progress (historical)

- **State:** `IMPLEMENTING`. The user started all of R2 on 2026-09-25 and does not monitor progress.
- **Done:**
  - WP0 baseline (commit `91f4471`).
  - WP7/WP10 runtime research in N030 with a PM addendum (commit `cdaae56`).
  - WP3 and WP4 briefs written.
- **WP1 done** (runtime pins, N031; QA approved with fixes, applied by the PM).
  - SDXL, SAM and FLUX evidence is stale until WP2 and WP3.
  - The FLUX `time_in` bridge fails closed on WeeLLM `df785ea5`. WP3 must re-derive the key map, and the WP3 brief is updated.
  - `QwenImage21Pipeline` has no `mask_image`, and the WP4 brief is updated.
- **WP2 done:** SDXL and SAM 3 have fresh `gpu_live` evidence on the new stack. Profiles are rebound; linux-h200 has a fail-closed placeholder.
- **WP3 done:** FLUX.2 Klein is the default managed route, first in dev profiles, with fresh evidence. The QA blocker (Gemini reference results rejected) is fixed, and four hardening items move to WP5.
- **WP3 E2E defect fixed:** there is now an editor preflight and worker diagnostics. FLUX cannot edit 1536x1024 yet (hard 1 MP ceiling), and SDXL still fails tags-mug.
- **WP5 done:**
  - Worker startup deadlines, an evidence-bound FLUX geometry of 1536x1024 (N032), and the WP3 QA hardening.
  - QA approved with fixes, applied by the PM.
  - Deferred to the next FLUX re-qualification: the job-budget load rule and FLUX HTTP diagnostics.
- **PM durable E2E with FLUX:**
  - tags-mug was rejected for VAE-round-trip drift outside the support region; WP11 addresses this.
  - C06 was a good edit, but the Qwen 2B verifier gave a false failure; this is evidence for WP8.
- **WP4 done:**
  - The Qwen-Image-2.1 WeeLLM route (N033) edits end to end on the 8 GB GPU: about 193 s inference and 3.8 GB VRAM for 1024x1024.
  - It is instruction/reference editing only; there is no native mask.
  - QA approved after fixes.
  - Qwen is out of the dev production order until WP11 (PM decision pending user confirmation).
  - Open items: P2-A batch-window race, P3-A, P3-B and P3-8 (see `tasks/STATUS.md`).
- **Prompt-audit diff applied** (`5e1ad73`). The Linux-only Qwen acquisition test failure is fixed (`a2dee54`, CI green).
- **WP6 done:** capability table in `docs/editors.md`, switching recipe in `configs/README.md`, and a route/backend contract test over every tracked profile.
- **Flaky-test task done** ([task file](R2_FLAKY_TIMING_TESTS_TASK.md), Opus QA APPROVE):
  - The Linux coordinator flake was a real read-then-compare generation race. It is fixed in `correction_jobs.py`, `gemini_call_ledger.py` and `knowledge_store.py`, each with a deterministic test.
  - The Windows FLUX 422 flake is a clock-rounding defect in evidence-hashed `editor_service.py`. It is pinned by a strict xfail; the clamp lands at the start of WP12 (user decision).
- **User decisions on 2026-09-25** (`tasks/STATUS.md` items 1-10, [N034](../docs/note/N034-external-images-edit-data-boundary.md)):
  - Qwen stays out of the dev production order until WP11.
  - FLUX keeps `production_eligible: true` and `max_edit_rounds: 2`.
  - The P2-B, P2-A, P3-8 and P3-A fixes, plus the FLUX 3-reference 1536x1024 qualification, run in WP12.
  - `openai_images_edit` routes declare `data_boundary: self_hosted | third_party`.
  - WP7 adds a real correction executor for `openai_images_edit` and is re-rated hard (Opus).
  - WP12 adds `/v1/images/edits` to `editor-serve` for SDXL, FLUX and Qwen, and correction then uses only that endpoint.
  - Images Edit routes use a per-route extension allowlist (for example `seed`) and per-route mask encoding.
- **Evidence consequence (PM decision):** WP7 edits hashed `config.py`, `correction_production.py` and `candidate_coordinator.py`. FLUX HTTP and Qwen evidence goes stale until the single WP12 re-qualification pass, so the dev FLUX route cannot serve in between.
- **WP7 done** ([task file](R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md), Opus QA APPROVE after three rounds):
  - `openai_images_edit` is a real durable-correction route with a required `data_boundary`.
  - `third_party` is evaluation-only.
  - Self-hosted production needs live-endpoint evidence.
  - Other features: the `seed` allowlist, per-route mask encoding, geometry preflight, and FLUX.2 Klein 4B/9B variants (9B needs a license acknowledgement).
  - There are example profiles for vLLM-Omni and SGLang, and live runs are `not_run`.
  - Five FLUX and Qwen HTTP reports are stale until WP12.
- **User decisions** are in `tasks/STATUS.md` items 1-15 and 13a (9B may be production-eligible; the project is mainly R&D but targets production quality).
- **WP11 done** ([PX-01 task](PIXEL_EXACT_TASK.md), [N035](../docs/note/N035-deterministic-composite-real-raster-review.md); Opus QA APPROVE after fixes):
  - `deterministic_composite` is the per-route strategy for all local dev routes.
  - Outside the mask the final is exact: 0 mismatch on 12 real finals. The raw candidate and the stored mask are retained, and hashes are bound.
  - `inner_feather_px` is 0 (PM visual review).
  - Refused inputs: 16-bit PNGs, ambiguous or mismatched colour chunks, and mixed-strategy route lists. `automatic` review cannot be combined with composite routes.
  - The new `correction.preservation` block changes the settings hash, so older reviewed authorizations are stale (fail closed).
  - Qwen 1536x1024 qualification is planned in WP12.
- **User decisions 16-23** (`tasks/STATUS.md`): the away-mode policy, composite defaults, reordering routes after WP8, thinking off until measured, the final report as a private artifact, and fixing P3-B, P3-C and P3-1 in WP12.
- **WP10 done** ([task](R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md); Opus QA APPROVE after fixes):
  - `vision.runtime llama_cpp|vllm|sglang`, with a documented-field adapter.
  - Per-stage overrides; thinking stays off in dev.
  - Reasoning evidence is configurable (`fail`, 7 days, 10,000 records).
  - Managed llama.cpp is re-qualified live. vLLM and SGLang are `not_run`.
- **WP12 started:** the [WP12 master brief](R2_WP12_INDEPENDENT_SERVICES_TASK.md) runs phases 0, A0, A1, A2, B, C and D.
  - WP12-0 audit: done ([N036](../docs/note/N036-wp12-service-independence-audit.md)).
  - WP12-A0 done: lock heartbeat, event-loop store I/O, per-commit tokens, colour pre-check with `candidate_color_metadata`, and thread-safe cancel (Opus QA APPROVE after fixes).
  - WP12-A1 done:
    - standalone service profiles, inbound keys, TLS modes and outbound CA trust;
    - the `vlm-serve` gateway;
    - GPU `dedicated` and `host_lease`;
    - admission and health.
    - Opus QA with security review: three rounds.
  - User decisions 24-38 (2026-09-26) are recorded in `tasks/STATUS.md`:
    - smoke TLS material in `.secrets/`;
    - sRGB compatibility;
    - production VLM evidence `warn_and_continue`;
    - Qwen-Image qualified at 2048x2048 first;
    - a pinned safetensors identity plus FP8 (vision tower BF16) for vLLM and SGLang;
    - `mask_dilation_px`;
    - CPU offload on OOM;
    - `max_resolution` with bicubic resize-back;
    - the WP8 ranking and thinking thresholds;
    - Docker bases.
  - WP12-A2 done (Opus QA APPROVE after one fix round):
    - every editor listener serves `POST /v1/images/edits`;
    - correction reaches local editors only through `editor.openai_images_routes` and refuses `project_editor_v1` routes;
    - `mask_dilation_px`, `max_resolution` (bicubic restore), `weight_quantization`, and vLLM/SGLang safetensors identities;
    - FLUX prompts over 512 tokens are refused, never truncated;
    - offload is WeeLLM's per-route RAM/VRAM budgets; Diffusers offload is refused.
    - Every editor, service and HTTP evidence set is stale until WP12-B.
  - User decisions 39-41 (2026-09-26): WeeLLM pin bump to `de0fa799329d` before WP12-B, a Vietnamese final report, and `host_lease` on the H200.
  - A2 hardening done (`b2b640e`).
  - WeeLLM pin bump done (`de0fa799329d`), with a load-time rule for `weellm:` labels.
  - WP12-C done (static): Dockerfiles, compose and a validation test.
  - WP12-D done (docs): `docs/deployment.md`.
  - WP12-B is split into B1 (SAM 3/VLM/SDXL), B2 (FLUX/Qwen) and B3 (cluster smoke). It was unblocked once the other project released the GPU; the PM never stops another project's process (decision 44).
  - WP12-B1 done: live SAM 3, VLM and SDXL, plus the served `/v1/images/edits` driver (SDXL only).
    - The SDXL window is 100 ms.
    - Known gaps: no Linux served runner; round candidates are not locality-checked.
  - WP9-A done (`9d9b787`). WP9 live:
    - The canary with `provider_json_schema` got HTTP 400.
    - The full `prompt_only` run was 30/30 valid across Qwen off/on and Gemini.
    - User decision 47: capture Google's error, then bisect. Three probes showed that Gemini rejects `minItems`/`maxItems`, although they are documented; integer `enum` is fine.
    - Fix: array bounds are local-only. The ceiling goes from 15 to 22 in `config.py`, so the VLM re-qualification re-runs, and then the Gemini schema arm re-runs (at most 10 calls).
  - Bash is broken in this session since the desktop-app update, so agents use PowerShell. Agent definitions that preload `code-review` or `security-review` fail to start; run them as general-purpose agents that follow the definition.
  - WP12-B2 done (2026-09-27, QA PASS WITH FIXES):
    - FLUX.2 Klein is qualified at 1536x1024.
    - Qwen-Image-2.1 is qualified at 1536x1024 with a batch of two. 2048x2048 passed single-request only; a batch of two at that size thrashes.
    - SDXL served was re-run.
    - Windows: FLUX 100 ms, Qwen 500 ms.
    - The FLUX three-reference route is BLOCKED (622 tokens against the 512 limit).
    - User decisions 53-58.
- **Next:**
  1. WP12-B2b: FLUX reference instruction compaction (decision 54), the reference downscale setting (decision 55), the Qwen 2048x2048 single-request listener (decision 56), and re-qualification of what they stale.
  2. The planner prompt task WP13 (decisions 52 and 57, brief in `.tmp/planner_prompt_brief.md` until committed), then the VLM re-qualification. All `config.py` edits land before it.
  3. WP12-B3, WP8 (decisions 46 and 49-51), and the final report.
  - WP9 is done: the schema fix was live-verified at 10 of 10, and the ledger is at 25 of 25.
- **Order:** WP1 → WP2 → (WP3, WP5) → WP4 → WP6 → WP7 → (WP10, WP11) → WP12 → WP9 → WP8. Run in sequence (one `.venv`, one 8 GB GPU).
- **New user requirement (decisions 20-23):**
  - Every service (correction, VLM, SAM 3, each editor, knowledge/embedding) runs on its own across clusters.
  - Every non-loopback hop uses HTTPS and a key that the receiving service checks, with TLS in the service or at a declared proxy.
  - GPU sharing is `dedicated` or a host-local `host_lease`.
  - Each service handles concurrent multi-request load and has measured evidence.
  - Dockerfiles and a compose example ship; the local image build is `not_run`.
  - This is WP12. CLAUDE.md section 8 now states the rule.
- **Key facts for later packages:**
  - Qwen-Image-2.1 external serving exists only on unreleased SGLang `main` (≥ `f9c2791460b3`): ordered references, no mask.
  - The FLUX.2 Klein external route needs vLLM-Omni `v0.30.0rc1` (at most four images).
  - Read `tasks/LESSONS_LEARNED.md` before each task.

### 2026-09-25 Approved R2 plan snapshot (authoritative over older "Next" text below)

- **State:** `PLANNING` complete; implementation not started. It begins only on the user's explicit command.
- **Plan:** [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), work packages WP0-WP11, order WP0 → WP1 → WP2 → (WP3, WP5) → WP4 → WP6 → WP7 → (WP10, WP11) → WP9 → WP8.
  - Pin WeeLLM and Diffusers, then re-qualify.
  - Make FLUX.2 Klein the default editor.
  - Add a Qwen-Image-2.1 WeeLLM backend.
  - Add configurable worker startup deadlines for SAM 3 and every managed editor worker (option A).
  - Write the backend switching recipe and add server-runtime examples with test-only vLLM-Omni/SGLang mocks.
  - Add provider-aware VLM settings for llama.cpp, vLLM and SGLang, with test-only vLLM/SGLang mocks.
  - Add the transparent `deterministic_composite` strategy (WP11, PX-01) before the comparison.
  - Run the Gemini diagnostic of the VLM weakness.
  - Run the three-editor full-flow comparison with an HTML gallery.
- **2026-09-25 user decisions:** no real vLLM/SGLang endpoint yet, so mocks live only in tests (`mock_contract`, live `not_run`); startup deadlines cover editor workers with per-route configuration; WP11 before WP8; delegation on Claude Code uses Sonnet 5 (easy/medium), Opus 5.5 (hard) and Fable 5.1 (only after a recorded Opus blocker), with effort and skills fixed by `.claude/agents/*.md` and project skills `config-audit`, `gpu-live-run`, `handoff-report` in `.claude/skills/`; CLAUDE.md/AGENTS.md stay byte-identical with a host-specific policy; each passing work package is pushed to `origin/main`.
- **Research to read first:** [N026](../docs/note/N026-language-neutral-planner-observation-audit.md), [N027](../docs/note/N027-configurable-editor-backends-flux-default.md), [N028](../docs/note/N028-sam3-cold-start-deadline.md), [N029](../docs/note/N029-vlm-multilingual-weakness-and-runtime-settings.md).
- **User decisions:** listed in the R2 task brief. They include: WeeLLM is accepted as MIT; the Qwen Research License is acceptable for research; switching is config plus restart; SAM option A; three local editors only for WP8, starting from fixture images; a Gemini diagnostic approved in principle with the call cap confirmed before running.
- **Latest code:** `9c95c71` (CI green). Later commits change documentation only.


### 2026-09-24 language-neutral redesign and first live post-review E2E (historical)

- **Objective/state:** One genuinely reviewed, accepted C06 edit. Sprint 5/6 remain `TESTING`. The planner, audit, review registration, SAM 3, SDXL, technical and visual verification now run end to end through the durable service, but no candidate has been accepted: both live SDXL candidates were correctly rejected.
- **Done (Claude PM/implementer by user delegation; agent reviews are under user delegation, not human review):** replaced the English keyword coverage gate and model-computed offsets with application-owned segmentation and planner wire v3 (`segment → excerpt → kind`, segment enum, segment character-class excerpts); observation-first audit and verification assembled by the application; owner-bound audit artifact IDs; SAM detector-box consumer fix; redacted failure-detail reason codes; SDXL native prompt projection with a tokenizer limit check and freshly regenerated SDXL capability and concurrency evidence. New explicit settings: `requirement_planner.include_source_image`, `max_atomic_excerpt_units`, `audit_protocol` and `vision.verification_protocol`. Windows 2,673/17 at 85.26% plus all static gates. See [N026](../docs/note/N026-language-neutral-planner-observation-audit.md) and [the handoff](R1_LANGUAGE_NEUTRAL_PLANNER_AUDIT_TASK.md).
- **Approved plan (2026-09-24):** User decisions on 2026-09-24: plan approved; WeeLLM accepted as MIT; Qwen-Image-2.1 download and the Qwen Research License accepted for this research project (code stays production quality; revisit before commercial use); switching is config plus restart; SAM option A, a separate worker startup deadline. Follow [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md) from WP0; WP9 is the Gemini diagnostic, WP10 the provider-aware VLM settings, WP8 the user-required three-editor full-flow comparison with a per-model HTML gallery; it supersedes item (1) and (3) below.
- **Next:** (1) with explicit user permission, qualify an instruction-capable editor route (Gemini editing, or a future Qwen-Image-Edit/FLUX adapter) for global relighting and local recoloring; (2) start the queued pixel-exact `deterministic_composite`/`native_only` task so SDXL's VAE round trip cannot fail outside-mask preservation; (3) decide the SAM cold-start deadline; (4) run Linux CI; (5) broaden multilingual planner/audit evaluation.
- **Do not repeat:** prompt-only or sampling-only C06 retries; English lexical gates; asking the 2B model for offsets, IDs, geometry or complete plans/reports; treating SDXL whole-image inpainting as a relighting editor; reusing SDXL evidence produced for an older adapter implementation.

### 2026-09-24 V07 latest result (supersedes earlier active rerun text)

- **Objective/state:** Genuine reviewed full Qwen-first C06 edit still absent; Sprint 5/6 `TESTING`, zero candidate. User asked PM to investigate project integration, not assume Qwen2-bit incapacity.
- **Done:** V07 dependency wording passed independent QA, 162 focused tests and Windows 2,649/17 at 85.21% plus static. Exact C06 V07 cloud-denied job stopped before editor: Qwen normal/repair both `schema_failure/payload_validation`, fixed `requirements.item/source_offset_pair`; no Gemini, audit, review or candidate. Store/ledger `ok`, Gemini planner 12/12/image 4/5, ports free/GPU baseline14 MiB.
- **Active:** Sol/high read-only design for pair-safe `source_start`/`source_end` wire representation versus strict local validator, including pinned C++ grammar and 8,192-token slot constraints. No more prompt-only live retries. A runtime solution needs new Configuration impact, offline QA and one bounded live qualification before C06.
- **Risks/handoff:** Do not infer V07's general dependency success from one changed failure code; no edited E2E or naturalness result. Preserve real failed jobs; do not loosen provenance, manually freeze a plan or spend Gemini. Keep Linux/H200, Qwen Image/FLUX, pixel_exact and Sprint 6 corpus gates separately open.

### 2026-09-24 latest C06 V06 result and V07 corrective slice

- **Objective/state:** One genuine full Qwen-first C06 edit with reviewed raw candidate remains the goal. Sprint 5/6 `TESTING`, zero candidates. User asked PM to investigate project-side Qwen/Gemini integration instead of assuming 2-bit model failure.
- **Done:** Explicit Qwen response-format mode, two-branch wire schema and independent QA; Windows 2,648 pass/17 skip at 85.21% plus static. Actual pinned b10883 server logged effective two-branch grammar and returned a locally valid synthetic payload; it and GPU were released. Exact registered C06 V06 cloud-denied durable job returned `needs_review/planning_requires_review` after Qwen normal+repair both hit fixed local `self_dependency`; no Gemini, editor or candidate.
- **Active:** PM added a versioned V07 dependency-index instruction under [scoped Configuration impact](R1_QWEN_DEPENDENCY_PROMPT_CONTRACT_TASK.md); focused tests pass and independent QA/final full gate remain. `depends_on_indices` semantics were not in V06 prompt; do not blame model from that mismatch. If V07 is accepted, run at most one separately labelled same-case full request after preflight; preserve failed evidence.
- **Risks/handoff:** Dynamic self-index exclusion remains a local validator, not a grammar property. A valid planner still needs accurate image audit, real review authorization, SDXL candidate and automated/human verification. Gemini planner 12/12 and image-edit 4/5; no paid calls. Keep Linux CI, FLUX/Qwen Image, pixel_exact and corpus gates distinct; no Sprint DONE/push from these checks alone.

### 2026-09-24 active wire-contract repair (supersedes earlier next-task text)

- **Objective/state:** Full Qwen-first C06 edit, reviewed raw candidate and verification; Sprint 5/6 remain `TESTING`, zero C06 candidates. User asked PM to investigate independently and rejected model-blame inference.
- **Done:** Exact pinned schema converter/source were acquired only under ignored project-local `.cache/research/`; offline grammar shows the old wire permits empty reasons. PM repaired the ignored `vision.structured_output` claim into real `json_schema`/`json_object` modes, migrated 10 tracked + 2 local evaluation profiles, blocked silent repair downgrade, and passed 176 focused tests plus independent QA. No model/GPU/cloud call in this repair.
- **Active:** Sol/high is implementing the versioned two-branch planner wire schema from N025, with Qwen prompt/wire identity and Gemini compatibility tests. PM will review, run final Windows/static gates and independently qualify pinned server grammar on synthetic data before any new C06 request. Final-tree full suite and live E2E remain pending.
- **Decisions/risks/handoff:** Keep Pydantic semantic validators strict. The old local `incomplete_without_reason` classification does not prove Qwen violated the transmitted schema. The new projection is not yet runtime code or live capability evidence; its grammar nearly doubles in bytes and must fit the existing per-slot context without changing model/output budgets. No automatic JSON-object/cloud fallback. Gemini planner 12/12 and image-edit 4/5 remain unchanged. Do not push or mark Sprint 5/6 DONE from offline tests.

### 2026-09-24 current corrective finding (historical)

- **Objective/state:** Achieve one genuinely reviewed C06 edit; Sprint 5/6 remain `TESTING`, zero candidate. The user says their Qwen3.5-2B 2-bit can follow schemas in llama.cpp and challenged attributing local validation failures to model incapacity.
- **Evidence/decision:** Exact V04 C06 normal+repair produced fixed `root/incomplete_without_reason`. The Pydantic-generated schema sent to llama.cpp permits `coverage_complete=false` with empty `unresolved_reasons`, but the local after-validator rejects it. This is a project wire-vs-local contract gap; it does not prove Qwen violated the schema. The `vision.structured_output: capability_checked` profile field appears unused at runtime. The planned V05 service was stopped **before any request** pending a read-only independent wire/schema audit; no V05 live result, paid call, candidate or edit exists.
- **Done/active:** V04 safe item/root diagnostics, prompt V05 wording, independent QA and Windows 2,620-pass/17-skip/85.19%-coverage gate passed. Sol/high is auditing installed SDK wire, pinned llama.cpp behavior and other non-projected validator predicates; PM is reviewing contract consistency. No runtime edit in this audit. Owned services/ports/GPU were released.
- **Risks/handoff:** Do not blame GGUF quantization from these results, claim formal schema enforcement without an effective grammar test, or rerun C06/prompt tuning blindly. Repair the false capability claim and align wire/prompt/local validation through a scoped task with Configuration impact and tests; preserve fail-closed semantic checks. Gemini planner 12/12 and image-edit 4/5 unchanged. User may supply a successful sanitized llama.cpp request for comparison.

### 2026-09-24 active next tasks (supersedes older assignment text)

- **Latest C06 result (supersedes older live outcome bullets):** A separately labelled local job with 5,120 output tokens and Qwen's official VL sampling still failed normal and repair at fixed `unresolved_reasons.item` / `field_invalid`; zero trusted requirements/candidates and no editor. The prior 5,120-only job had the same schema gate; both avoided length finish. No paid call, ledger/store `ok`, planner 12/12, image-edit 4/5, owned ports/GPU idle. Stop arbitrary hyperparameter search. Next: privacy-safe contract diagnosis and a user-qualified stronger Qwen/provider decision, while keeping Qwen first and the full reviewed edit gate open. [Exact task](R1_QWEN_OFFICIAL_VL_SAMPLING_C06_LIVE_TASK.md).
- **Newest live outcome:** One fresh exact C06 Qwen-first job under an ignored validated 5,120-output-token profile avoided the prior length finish but failed both normal and one repair at `unresolved_reasons.item` / `field_invalid`; terminal `needs_review/planning_requires_review`, zero trusted requirements/candidates, no paid call/editor/review. Store/ledger `ok`, planner 12/12 and image-edit 4/5 unchanged, owned service/ports/GPU idle. Final-tree Windows 2,603/17 and 85.16% coverage plus static gates passed. This is a negative E2E attempt; do not infer the 2-bit model is accurate or that a larger cap solves planning. [Live task](R1_QWEN_5120_C06_LIVE_TASK.md).
- **Latest milestone (supersedes the earlier configuration-finding bullet):** Sol/high implemented explicit profile-level Qwen sampling/reasoning and removed hidden direct `VisionSettings` defaults; active Qwen planner/correction requires vision, no-Qwen profiles retain `vision=None`. Luna/high independently closed two initial P2 findings, then found a legacy Sprint 4 missing-vision `AttributeError`; PM changed that entry to use the fail-closed `require_vision()` guard and added an 8-pass failure regression. Sol 343 focused/adjacent and full-source mypy/Ruff passed; PM full Windows coverage suite is running. No model/GPU/paid call, no C06 rerun, and no E2E pass yet. User decision on per-request override scope remains pending. [Task/audit](R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md).
- **New user concern / current task:** VLM inference configurability is not complete. `vision.max_output_tokens` is already profile-configurable and forwarded (R1 4,096); `vision.thinking` is hard-locked false, managed reasoning/budget hardcoded off/zero, and sync/async request temperature hardcoded zero. The user is being asked whether profile-level settings or per-request overrides are required. A scoped [configuration-impact task](R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md) and plan/status entry exist; no runtime edit or paid call yet. Preserve explicit non-thinking R1 behavior until a tested alternative exists.
- **New live evidence:** A fresh `allow_cloud=false` C06 correction job after fixed-code QA stopped before audit: Qwen normal and reevaluation both returned `truncated_response`; no Gemini/editor/candidate. Ledger/store integrity and teardown passed, budgets unchanged (planner 12/12, image-edit 4/5). Do not infer that raising tokens alone fixes planner or visual audit. [Exact live handoff](R1_QWEN_TAXONOMY_C06_LIVE_TASK.md).
- **Current status:** Sprint 5/6 `TESTING`, no full edited E2E pass. Planner Gemini 12/12 exhausted; image-edit 4/5. Owned services idle.
- **Done:** Exact C06 live attempt: Gemini-origin complete 5-binding ledger, Qwen audit invalid. PM read-only projection found 4/5 audit requirements, 4 global ID collisions and false `twilight_lighting=satisfied`/`unchanged` with prompt-echo evidence on daytime SOURCE. Strict guards stopped candidate dispatch.
- **Completed assignments:** GPT-6 Sol/high added fixed redacted Qwen planner failure taxonomy with configuration audit; GPT-6 Luna/medium independently confirmed visual/no-op and ID/coverage failures read-only. PM review and full Windows 2,594-pass/17-skip/85.14%-coverage plus static gates passed; old live ledger identity remains valid. PM owns a bounded future Qwen-only run and integration. Detailed plan/task briefs are linked in `tasks/IMPLEMENTATION_PLAN.md`.
- **Decision/risk:** The approved R1 plan calls for Gemini fallback to provide both ledger and `AuditPlan`, but runtime currently uses it only for ledger and then requires Qwen audit. User was asked whether a separately bounded paid Gemini Flash-Lite audit fallback (max one call) is authorized; no such call until explicit reply. Qwen 2-bit may be semantically inadequate, so do not treat syntax repair as visual correctness. No manual plan, ID rewrite or old-job promotion.

### 2026-09-24 latest C06 handoff (authoritative over older checkpoints below)

- **Objective/state:** One full Qwen-first C06 edit with reviewed authorization, raw SDXL candidate, automated checks and human naturalness review. Sprint 5/6 `TESTING`; no edited candidate exists for this attempt.
- **Latest evidence:** After the tag fix, independent QA and full Windows 2,582-pass/17-skip/85.14%-coverage gate, one fresh real correction job ran. Qwen normal/reevaluation returned `response_failure`; Gemini planner slot twelve produced a complete five-requirement ledger and the live tag coverage gate passed. Qwen audit then failed before review bundle. Trusted validation of its retained JSON identified a global ID collision across audit object classes. Read-only semantic inspection additionally found false `twilight_lighting=satisfied`/`unchanged` against a visibly daytime SOURCE; ID repair alone is not viable. Exact job outcome: `needs_review/planning_requires_review`, zero candidates.
- **Budgets/resources:** Real ledger integrity `ok`, Gemini planner **12/12** exhausted, image-edit **4/5**; store integrity `ok`. Owned service/Qwen stopped, project ports free, no project GPU process. Source/prompt remain the registered C06 pair; no old job was promoted.
- **Next/risk:** Offline diagnose Qwen planner response failures and audit ID collision; do not relax ID uniqueness, rewrite raw output, use a manual plan or call Gemini again without fresh authorization. A Qwen-only bounded full retry would require QA/preflight and still cannot count as pass unless review/editor/verification/human gates complete. Linux CI and later Sprint 6/7 gates remain open. [Live handoff](R1_GEMINI12_C06_FULL_QWEN_FIRST_TASK.md).

### 2026-09-24 latest C06 handoff (supersedes older budget/status text below)

- **Objective/state:** Honest full Qwen-first C06 planning → reviewed authorization → SDXL candidate → automated verification → human naturalness review. Sprint 5/6 `TESTING`; no candidate has passed.
- **Latest live evidence:** Slot-eleven R1 `prompt_only` full job eliminated Gemini HTTP 400. Qwen normal/repair failed schema; Gemini fallback returned a locally parsed five-requirement payload but `incomplete_coverage`. Job stopped `needs_review/planning_requires_review`, with no bundle/SAM/editor/candidate. Store/ledger integrity `ok`; processes/ports/GPU released.
- **Root local blocker:** C06 wire-0.5 untyped comma-separated tags are inferred `natural_language`; current semantic cue parser treats `twilight_lighting` as event and rejects the retained attribute span. Deterministic replay of saved bindings returns false. Raw Gemini response was not retained, so do not infer its original coverage flag or reclassify the old job.
- **User decision/accounting:** User chose auto-detection of clear untyped tag lists in 0.5 and authorized at most one additional paid Flash-Lite planner call **after** repair/QA, cumulative twelve. Real ledger currently planner 11 used, image-edit 4/5; code/profile cap-twelve work is underway, not a spent call. Same ledger only, no retry or image-role reassignment.
- **Active assignments/next:** GPT-6 Sol/high repairs format-aware tag coverage with hard negatives; GPT-6 Luna/medium implements cap twelve. PM obtains independent QA/full Windows/static/coverage, exact preflight and then one new full Qwen-first job. No manual-plan shortcut or old-plan promotion. Linux CI and full edit-quality gates remain open.

### 2026-09-24 current handoff (supersedes older ledger checkpoints below)

- **Objective/state:** Obtain one honest full Qwen-first C06 edit through planner, reviewed authorization, SDXL, automated verification and human review. Sprint 5/6 remain `TESTING`, not `DONE`.
- **Latest live result:** The V03 full correction-service C06 rerun stopped `needs_review/planning_requires_review`: Qwen normal `response_failure`, one reevaluation `payload_validation` at `unresolved_reasons.item` / `field_invalid`; no plan bundle, SAM, editor or candidate. The source/prompt match remains registered and unmodified. Owned compute/GPU was released.
- **Cloud decision/accounting:** Gemini planner has ten charged logical calls: eight full HTTP 400, one text-only success and one C06 image+text-only success. User approved cumulative eleven planner calls this sprint; image-edit remains four used/five authorized. Slot ten returned `generated` after one physical attempt, proving key/model image transport, not planner correctness. Postflight ledger integrity `ok`; no reset/fork/bypass. Exact rejected field on historical full requests remains unknown.
- **Active work:** Eleven-call R1 budget and slot-ten probe passed independent QA; PM's full Windows 2,532/17-skips, 85.14% coverage and static gates passed. GPT-6 Sol is implementing an explicit R1 prompt-only full planner mode that omits provider schema/MIME while retaining full prompt/image and strict local validation; independent QA/full gates precede a fresh full Qwen-first slot-eleven job. No Qwen 4-bit download or manually authored plan shortcut.
- **Must not repeat:** Text-only slot-eight probe, blind full Gemini HTTP 400 request, downstream-only E2E claim, raw secret/provider-body capture, image-edit budget reassignment, or production-capability claims for private FLUX/Qwen Image 2.1. Retain actual QA and Linux/live gates as open.

Updated: 2026-09-23. Owner: project PM. Project state: Sprint 5 `TESTING`; Sprint 6 `TESTING`; R1 pre-reference CPU baseline `DONE`; FLUX private reference quality/service integration `TESTING`; Qwen-Image-2.1 package preflight `TESTING` with service integration pending; pixel-exact `PLANNING`.

Latest privacy/live state: raw Qwen planner capture was rejected by independent QA for Windows DACL/path-swap P1 and crash/cross-process P2; **it was never run live and its code/config/profile fields were removed**. The retained classifier operates in memory only and persists fixed `json_structure`/`payload_validation` labels plus bounded allowlisted field locations, not raw text. Focused 165 pass, independent re-review no scoped P0–P2, full Windows 2,501/17 skips at 85.12% coverage and full static/rules gates pass. Ubuntu CI remains not_run for this uncommitted tree. One dev-only Qwen C06 job then ran with exact registered source/prompt and `allow_cloud=false` after pinned project-local GGUF/projector/runtime verification: normal and repair both failed `payload_validation` at `requirements.item`, same response hash, terminal `needs_review/planning_requires_review`, zero candidate. No Gemini/SAM/editor call, no raw capture, and all owned process/GPU resources were released. Sprint 5/6 remain `TESTING`; do not claim Linux qualification or full editor E2E.

Newest live state: all **nine** authorized Gemini Flash-Lite planner logical calls are now consumed; image-edit stays **4/5**. The final C06 rerun used its registered prompt and source (not a new case), Qwen normal/repair first, then one Gemini fallback after the audited JSON-schema wire change. It stopped `needs_review/planning_requires_review`: Qwen schema failed twice, Gemini HTTP 400 with safe classifiers unavailable. No review bundle, SAM/editor candidate or edited image exists. Ledger integrity `ok`, slot nine one physical attempt, owned services/ports/GPU stopped. The minimal slot-eight success proves only text-only key/model access; exact full-request rejection remains unknown. **Do not call Gemini planner again or reset the ledger without explicit new user authorization.** Continue offline diagnosis and independent local-flow work. Sprint 5/6 remain `TESTING`, Ubuntu CI current diff not run.

Independent post-run QA confirmed the C06 job's event/artifact chain, Qwen normal/repair then one Gemini fallback, no candidate/review bundle, slot-nine one physical attempt, image budget unchanged, free ports and GPU at 0 MiB. Active next slice is `tasks/R1_QWEN_PLANNER_SCHEMA_DIAG_TASK.md`: Sol/high read-only inspection of failed Qwen response handling; do not infer raw content from hashes or run another cloud call.

Historical Qwen read-only diagnosis found nonempty stop-finished text with identical hashes but no retained validation class. The subsequent proposed private capture/replay was rejected by privacy QA and removed before live use; the later safe classifier-only C06 run above identifies Pydantic payload validation without retaining raw text. No Gemini planner allowance remains.

Historical rejected slice: the Qwen private capture CPU handoff once had 163 focused passes/one Windows symlink skip, but PM/QA held live capture because Windows inherited DACL and a concurrent directory path swap could expose raw output. Expiry denied access without physical deletion. The writer/config were subsequently **removed** under the classifier-only P1 task above; do not resurrect or describe that rejected slice as active.

Latest controlled diagnostic: the user reserved planner slot eight for a minimal text-only Gemini 3.1 Flash-Lite generation probe and slot nine for a later Qwen-first pipeline job. An atomic expected-sequence guard protects the reserved ninth slot even under a competing reservation. Full Windows deterministic checks passed 2,476/17 skips at 85.12% branch-aware coverage and independent QA found no remaining scoped P0–P2. The real one-attempt slot-eight probe **generated** text through the configured key/model without image or response schema; postflight ledger integrity is `ok`, planner **8/9 used** (7 failed full requests + 1 completed minimal), image **4/5 used**. There is no edited candidate and no full planner compatibility proof. Hold slot nine for evidence-based Qwen-first E2E only; continue offline request-shape diagnosis. Owned services/GPU remain stopped. Sprint 5/6 remain `TESTING` and Ubuntu CI is not run for this uncommitted tree.

Active next slice: GPT-6 Sol/high is implementing only the offline provider-facing JSON-schema projection under `tasks/R1_GEMINI_JSON_SCHEMA_COMPAT_TASK.md`. Official docs support the new field and the pinned SDK forwards it raw, but the current schema has unsupported keywords; the exact HTTP 400 cause is not identified. PM owns independent QA/full gates and will keep slot nine unused until that evidence is reviewed. Do not repeat the successful minimal probe or read credentials for this task.

Latest Sprint 5 decision: the user approved three additional Gemini Flash-Lite **planner** logical calls for this sprint, cumulative nine; Gemini image-edit remains four used/five authorized. One supervised matched-source A/B job has now used slot 7: Qwen schema failed twice, Gemini returned HTTP 400, and the job stopped before a reviewed plan/SAM/editor. The real ledger is **7 failed/9 authorized**, image **4 completed/5**; one physical attempt was used, with integrity preserved. The offline REST-Schema projection did not clear the live rejection, and the fixed-vocabulary structured field diagnostic returned `unavailable`; exact server cause is still unknown. All owned processes/ports/GPU returned to idle/0 MiB. Only the explicit R1 planner evaluation profile is set to nine; other profiles and default remain six. Full Windows 2,458/17 skips/85.14% coverage and static gates plus scoped independent QA passed; Ubuntu CI for the uncommitted diff is not run. Hold slots 8–9 pending safer diagnostic evidence. Two new test-owned generated previews met their actual prompts, so no genuine edit-miss case was selected. Sprint 5/6 and Qwen/pixel-exact release gates remain open.

Post-slot-seven P1: QA reproduced that inactive six-limit profiles could not construct the shared ledger with seven valid prior calls. The narrow runtime fix now opens bounded inactive history only when `gemini_fallback.enabled` is false, retains the six-call reservation and transport-claim cap, rejects active under-limit history and >nine tampering, and leaves the image role at five. Focused 53/one skip and independent re-review pass; the final full gate is recorded below. A real-ledger dev seam opened with limit six/history seven. Full `configs/dev.yaml` service startup is separately blocked by stale SDXL qualification evidence, not ledger accounting. No new Gemini call was made for this fix.

Latest deterministic gate: after source stability, full Windows Python suite passed **2,468/17 skips with 85.15% branch-aware coverage**, plus Ruff/Flake8/strict mypy 113 sources, compileall, pip check, synchronized AGENTS/CLAUDE and diff check. This supersedes an intervening 84.91% coverage failure from a run overlapping source edits; that failed run remains reported in STATUS. Independent GPT-6 Luna privacy QA approved the bounded message classifier but it has no real-provider proof. Planner remains seven failed/nine authorized and image four completed/five; hold slots eight/nine pending evidence. Ubuntu CI and full edit-quality E2E remain open.

This is the compact continuity record for agents. Update it after every completed task or milestone. It does not replace requirements, research notes, plans or test evidence.

### Current objective

Build a production correction stage after an existing prompt-enhancement and image-generation service. The correction stage audits the generated image against the original request, resolves applicable references, plans minimal changes, edits through Gemini or a validated local backend and verifies correctness, naturalness and preservation.

The active Sprint 6 objective is a production-oriented knowledge/reference platform: immutable source/provenance/rights records, managed and external embedding service modes, requirement-level hybrid retrieval, frozen reference bundles, a versioned knowledge API, a React curator SPA and a controlled 400-record pilot spanning Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and diverse foods. The user expanded the earlier two-domain proposal; source rights and human review still gate activation.

### Latest checkpoint (supersedes historical handoffs below)

- Immediate priority: one genuine new durable correction E2E, not another component-only smoke. Two matched prompt/generated blue-handle mug cases ran Qwen-first and safely stopped at planning; a separate white-handle source with a distinct blue-handle correction target is labelled a constructed mismatch diagnostic, pending the user's preference. The executable CLI is `python -m image_correction`. The trusted operator-review CLI is implemented and independently QA-checked against fabricated Qwen provenance, but cannot create a plan or support evidence when the real planner has safely stopped.
- The first matched case stopped after two Qwen3.5-2B attempts because production dispatched opaque prompt formats. A Sol agent fixed conservative schema-0.5 format classification and schema-0.6 declared-format binding; independent QA also caught and closed duplicate JSON-key elision. A second labelled matched case then stopped `needs_review/planning_requires_review` after two genuine Qwen attempts with `unstructured_prompt_requires_planner` and `trusted_ledger_incomplete`, not the opaque-parser defect. Neither run produced a bundle, SAM call or editor candidate. Both services stopped and GPU returned to 0 MiB. Full Windows Python/static gates after the fix: 2,434 passed/17 skipped/85.13% coverage.
- The request-level cloud-consent P1 was fixed, tested (168 adjacent tests) and independently reviewed; PM's full Windows suite passed 2,442/17 skips/85.14% coverage. A distinct one-attempt Flash-Lite **planner** profile orders only local SDXL. One real matched-image job ran Qwen normal/repair and exactly one Gemini fallback, but stopped at `needs_review`: the fallback reported generic `provider_failure`, with no bundle or editor candidate. The real durable ledger now has planner **4 failed/6 allowed**, image **4 completed/5 allowed**; one physical attempt was claimed. The service, Qwen process, port and GPU all returned to idle/zero. A project-Python `models.get` metadata read confirmed key/model visibility without another inference reservation, and offline SDK schema serialization passed; the generateContent failure's cause is still unknown. Redacted HTTP-status/network/local diagnostic logging is implemented and CPU-tested; do not blindly retry or infer a successful edit.
- A second supervised diagnostic job, not an automatic retry, also ran Qwen first and received Gemini HTTP 400. The shared ledger is now planner **5 failed/6 allowed**, image **4 completed/5 allowed**; no editor candidate or full E2E. All service/Qwen processes stopped, ports freed and GPU returned to 0 MiB. Google's official Gemini 3 guidance shows `candidate_count` unsupported and recommends model-default temperature. PM removed the hardcoded candidate count/0.0 temperature and added required nullable sampling temperature to all ten planner YAML profiles. The real pinned-SDK mock transport verifies omission and a nondefault 0.8 override; 153 focused tests, independent scoped QA (no P0-P2), full Windows 2,443/17 skips/85.14%, full static/compile/pip/rule/diff gates pass. Historical HTTP 400 exact body is intentionally unavailable, so this is a likely request fix, **not live proof**. One authorized planner slot remains; wait for the user's test-case preference before spending it on a labelled real edit diagnostic.
- The user chose only true matching generation-prompt/image pairs; the constructed white-handle/blue-target case is not an E2E input. Four extra built-in image-generation previews visibly satisfied their respective prompts, so no fabricated upstream miss was selected. The final authorized planner slot was used on the previously frozen simple matched blue-handle pair under a new request ID. Qwen normal and one repair failed schema; Gemini still returned HTTP **400** after the source-backed request correction. The job stopped `needs_review`, with no bundle/SAM/editor candidate. The real ledger is now planner **6 failed/6 allowed**, image **4 completed/5 allowed**; all three added planner slots are consumed, one physical attempt each. All project services/children stopped, ports free and GPU 0 MiB. The prior hypothesis that unsupported candidate count alone caused the 400 is disproven as sufficient; exact rejection detail is unknown because raw API errors were not retained. Do not call Gemini planner again without user authorization or label this an edit E2E pass. Offline diagnosis, a genuinely prompt-matched source with visible generation miss, Qwen Image 2.1 package/service and corpus gates remain.
- The corrected Windows Job helper is integrated at all six SAM/editor/FLUX launch sites. Independent QA found one SDXL qualification cleanup P2, now fixed with a fault test. The last full Windows aggregate passed 2,414 tests/17 skips/85.06% branch-aware coverage before the later SDXL identity fix and operator CLI; full final aggregate and Ubuntu CI remain open. Fresh FLUX base/service/HTTP hashes are stale; no reference-bearing HTTP or full correction quality pass exists.
- The exact real Gemini ledger was backed up project-locally and migrated from v1 to v3 with integrity and identical planner 3 failed/image 4 completed role/state/count/sequence aggregates. The cumulative planner ceiling is 6 and image cap remains 5, with zero new provider calls. The old Phase A-only bullets below are historical. Do not reset or replace the ledger; before any paid call verify continuity.
- N020's bounded pinned-header mapping closes structural name/shape comparison (transformer 297, normalized encoder 750, VAE 238), but 254 int8 ConvRot encoder dequantizations, BF16-versus-F32 VAE placement, full payload, 8 GB loading and OpenAI-compatible Qwen-Image-2.1 service remain unimplemented/unqualified. The 14.63 GB weights are not downloaded; package deadline P2 remains open. The user clarified that both managed WeeLLM and external SGLang/vLLM Qwen routes must use OpenAI-compatible Images Edit, with separately probed capabilities.
- A new test-owned 1536x1024 white-mug image yielded real SDXL five-case base qualification and a separate two-caller overlapping service report; both unloaded and board VRAM returned to 0 MiB. Correction composition exposed an existing model-ID mismatch (`sdxl-inpaint-1.0` configured versus actual `sdxl-inpaint-0.1`), now corrected in validator/production guard/five profiles with 121 focused tests and explicit old-alias rejection. The separate semantic SDXL-only E2E profile, exact report hashes, route capability load and full composition construction pass. This proves reachability, not a completed correction edit or naturalness.

- A new [genuine-flow runbook audit](R1_E2E_RUNBOOK_AUDIT.md) traces the durable submission, planner, trusted review authorization, editor, verification and human-review boundaries. C06's original three permitted Gemini fallback-planner calls were exhausted and it has no valid frozen reviewed plan; the remaining one of five image-edit calls is not planner capacity. A separate test-owned automatic case needs real Qwen-first planning or a separately valid human-reviewed frozen plan for downstream-only testing. No paid call has been made in this resumed task.
- The user subsequently approved **three additional** Gemini Flash-Lite planner logical calls, raising the cumulative authorized planner ceiling from 3 to 6; the separate five-image-edit ceiling is unchanged at four used. This decision does not spend a call. [Read-only ledger preflight](GEMINI_PLANNER_CEILING_EXPANSION_TASK.md) found schema v1 with planner failed sequences 1–3 and image completed sequences 1–4; no IDs/payloads were emitted or real DB write made. Code/profile expansion and test-owned migration are now assigned, while real-ledger migration and any paid fallback wait for independent QA. Preserve Qwen-first ordering, at most one repair and one fallback per case, and no automatic retry.
- The cumulative-six code/profile slice passed independent QA, but PM's first stable full Windows suite **failed one** five-process legacy-ledger cold-start migration test (`OperationalError: database is locked`); 2,385 tests passed/17 skipped and branch coverage reached 85.01%. The owner traced immediate SQLITE_BUSY to the pre-transaction `PRAGMA journal_mode=WAL` and added a retry limited strictly by the existing configured busy deadline. It passed 25/25 five-process repeats, 165 focused tests/one skip and independent bounded QA; a new integrated suite is still required. The real v1 ledger remains untouched and no Gemini call occurred.
- The [Qwen-Image-2.1 package slice](QWEN21_PACKAGE_CLOSURE_TASK.md) acquired and offline reverified 18 pinned official metadata files (15,996,016 bytes) under the project root. Community component header inspection found 1,258 text-encoder tensors versus 750 indexed official keys (352 exact names) and zero exact VAE key names despite 238 tensors on each side. This is an exact loader/remap blocker, not proof of irreparable incompatibility. No 14.63 GB weights, GPU or Qwen editor capability were acquired or run. Independent package QA and a bounded mapping investigation are active; the full Qwen service/workflow gate remains open.
- Independent package QA found a P2: the Qwen acquisition profile lacks explicit HEAD/read-idle/whole-operation and lock deadlines, and the current Hub/bootstrap defaults do not enforce a configurable total deadline. [The read-only deadline brief](QWEN21_DOWNLOAD_DEADLINE_TASK.md) identifies pinned Hub 1.31.0 behavior and proposes a child-owned wall deadline plus exact lock recovery; shared implementation waits until current FLUX evidence is complete. [The mapping brief](QWEN21_MAPPING_GATE_TASK.md) found a possible encoder prefix normalization but unresolved `convrot`/`comfy_quant` semantics, VAE remap and full GGUF tensor closure. These are code-inspection findings, not loaded-model evidence.
- The fresh FLUX HTTP v4 report recorded two overlapping n=0 callers in one real batch and complete observed GPU/process teardown, but independent QA found a P1 process-ownership race: six Windows SAM/editor/FLUX launchers run the venv proxy before Job assignment, so a descendant can execute before ownership is secured. A no-model probe observed that timing, without an orphan in that one run. QA also found a P2 missing explicit empty-reference provenance assertion; PM fixed it with a valid-reference tamper regression (60 adjacent tests/three expected skips and touched static/type checks pass), making v4's HTTP implementation digest stale. Further GPU reference trials are paused; a reusable atomic Windows launch helper and failure-path tests must precede renewed qualification. The v4 run is factual historical evidence, not a clean release gate.
- The first [shared atomic helper](WIN_JOB_ATOMIC_LAUNCH_TASK.md) passed 2,368 Windows tests/17 expected skips at 85.13% branch coverage and no-model real descendant Job membership, but independent Sol QA returned it for exception-unsafe cleanup, unchecked handles and a same-Job spawn race. The owner fixed those paths and three follow-up interruption/handle regressions; 65 focused owner tests and 46 independent no-model tests passed. Two Sol agents are now integrating the frozen helper into disjoint SAM/editor and FLUX call sites, each with its own configuration audit. No GPU rerun or full integrated gate has passed yet.
- `main` commit `cbed79a` passed Windows/Ubuntu Python and both frontend jobs in Actions `35833645485`; this is the accepted deterministic **pre-reference** R1 baseline. A transient seven-process Gemini ledger error did not recur under diagnostic CI; no speculative runtime accounting change was made.
- The FLUX.2 Klein ordered-reference CPU slice was pushed as `197ddc2` and remains in live-evidence review. Normal FLUX/C06/SDXL still support zero extra references. An explicit private loopback experiment carries ordered editor request schema `0.2` references through the exact native-mask `image_reference` call with hard 3/soft 1/warning policy, one reference caller per worker, resource bounds and byte-free ordered provenance. The source-inclusive four-image ceiling is provisional, not a measured maximum.
- The prior CPU slice passed 336 focused tests and PM's full Windows suite (2,295 tests/16 expected skips/85.078467% branch-aware coverage), full static/rule checks, and all four Windows/Ubuntu Python/frontend jobs in [Actions run `35835548978`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35835548978). That CI predates the separate live probe; a fresh aggregate/CI gate for the probe is pending.
- Every historical private FLUX base/service/HTTP report became stale after this code/config change. A new ignored, test-owned [private GPU trial](R1_FLUX_MULTIREFERENCE_LIVE_TASK.md) passed raw 1/2-extra-reference generation with a neutral shared prompt: A changed lighting only, B changed the cabin roof only, A+B combined them. The source/probe/backend/profile/output hashes bind the report. Peak board use was 4,330 MiB and process-tree RSS 15,457,935,360 bytes; each child exited and GPU returned to 0 MiB. A+B introduced new foreground boulders and altered shore detail, failing preservation/naturalness. The old base/service/HTTP gates still need fresh evidence, three extras are untested, and private evaluation stays outside durable correction routing. Direct private callers are operator-trusted; server-verified unexpired `USE_AS_EDITOR_INPUT` bundle authorization remains a production blocker.
- The first full Windows CPU run after adding the live probe passed 2,304 tests/16 expected skips but failed the unchanged 85% branch-aware coverage gate at 84.52%. New probe failure/teardown branches need meaningful CPU tests before commit/CI. This is a test-coverage release blocker, not a functional-test pass for the new diff.
- Twenty-two focused probe tests now cover child failure/unload, tampered inputs, Job ownership, CPU-doubled parent report and resource admission. The next aggregate reached 2,316 passes/16 skips but exact coverage remained 84.991843%; a separate older concurrent artifact-bootstrap test exposed a genuine Windows extended-drive path alias false escape. PM's [narrow path fix](R1_PM_WINDOWS_EXTENDED_PATH_TASK.md) compares only equivalent `\\?\D:\...`/`D:\...` drive spellings after real resolution while retaining device/UNC/foreign-drive rejection; focused tests and 40 concurrent repeats pass. Final aggregate/CI and Git delivery are pending.
- The final Windows aggregate with PM's path/CLI regression tests passed 2,320 tests/16 expected skips/85.056283% branch-aware coverage; full Ruff/format, Flake8, strict mypy (109 source files), compileall, pip check, rule synchronization and diff check passed. Commit `11c98a8` was pushed to `main`, and [Actions run `35840657909`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35840657909) passed all four Windows/Ubuntu Python/frontend jobs. The probe/path delivery is complete; the combined-candidate quality failure and production/service gates are unchanged.
- Qwen-Image-2.1 remains at package preflight only, and `pixel_exact` remains planning only; Qwen's weight components are not acquired and the installed Diffusers lacks its classes. The mandatory Qwen full-workflow live test remains a future gate. Sprint 5/C06 naturalness and Sprint 6 400-record curator activation also remain open; do not infer completion from CPU/CI.
- Next: run narrower-mask preservation trials and refresh private base/service/HTTP evidence before claiming a usable service capability. Three extras and Linux GPU live remain untested. Qwen-Image-2.1 full-flow and `pixel_exact` work remain queued; do not repeat source audit, use the prompt-confounded first trial, or use old mask-only reports as reference proof. Keep all artifacts/credentials project-local and opaque.

### Historical handoffs (superseded where the latest checkpoint differs)

- The user explicitly resumed implementation on 2026-09-23 and requested real pipeline end-to-end testing. Deterministic R1 Python/frontend gates are green; repair the audited editor-route reachability gap before real-image C06 qualification or the separately queued Qwen-Image-2.1 and `pixel_exact` runtime work. PM owns integration and evidence review.
- New agent assignments use GPT-6 Luna for easy/medium work and GPT-6 Sol for hard work, with reasoning effort chosen and justified per task. GPT-6 Astra requires a documented unsuccessful Sol attempt on the specific task. The PM still handles small low-risk updates directly; historical GPT-5.6 outputs and already-running agents without an explicit effort override are not relabelled. See the current implementation plan and synchronized agent rules.
- The user approved a Qwen-Image-2.1 `Q4_K_M` evaluation route and managed WeeLLM microservice, with compatible external SGLang Diffusion/vLLM-Omni profiles. N016 and the implementation plan bind the proposed revisions/files, one-source-plus-nine-reference maximum, private non-commercial license boundary, concurrency/lifecycle gates and the two-strategy `pixel_exact` work. Runtime execution is authorized but waits for the shared R1 editor/HTTP handoff and its own pre-edit configuration brief; it does not wait for corpus completion or C06 human approval.
- The user explicitly added a real Qwen-Image-2.1 **full-workflow test** gate on 2026-09-23. Beyond model/service smokes, the route must take mandatory original prompt plus generated image through Qwen-first planning, reviewed references/rights and SAM support, durable authorization, actual Qwen edit, raw candidate, automated technical/visual checks and human naturalness review, including edge/concurrency/teardown cases. The [Qwen task](QWEN21_EDITOR_TASK.md) and plan carry this requirement.
- The [Qwen preflight](QWEN21_PREFLIGHT_TASK.md) is complete without acquisition: public component metadata matches the prior pinned 14,630,866,032-byte set, but installed Diffusers 0.40.0 lacks Qwen-Image-2.1 classes, WeeLLM is on an older revision, companion encoder/VAE closure is unproven and managed editor wire transport currently drops references. Source/API findings and a full-flow matrix are in updated N016. Runtime and live quality remain not_started.
- GPT-6 Luna/medium completed a bounded [managed reference-byte wire design](QWEN21_WIRE_DESIGN_TASK.md) in parallel with R1 HTTP CPU closeout. It confirms that current managed transport rejects/omits reference bytes despite ordered references in `EditRequest`; its separate transport-v2 proposal is not a shipped capability. The user clarified that `n` is per-request under validated route limits and every advertised diffusion-service/API reference capability must be real, never accept-and-ignore. Native SDXL inpainting may remain unsupported for `n>0`; FLUX.2 Klein's exact path received a separate pinned-source audit and still needs adapter/live work. Qwen acquisition/runtime/full-flow remain not_started.
- The user confirmed per-route hard/soft reference limits: `n` beyond the evidenced hard maximum always returns `unsupported`; between soft and hard, `strict` returns `unsupported` and `warning` warns but executes with all `n` unchanged. GPT-6 Luna/medium completed [primary-source and local-adapter research](EDITOR_REFERENCE_LIMIT_RESEARCH_TASK.md), indexed as N018: no route has live-qualified `n>0`; managed SDXL/FLUX currently reject extras, Qwen remains unimplemented, Gemini's four configured extras are not live-qualified, and external limits depend on exact runtime. Model documentation, project adapter behavior and live qualification remain separate.
- [Exact FLUX.2 Klein source audit](FLUX2_KLEIN_MULTIREF_SOURCE_AUDIT_TASK.md) found pinned installed Diffusers/WeeLLM can accept list-valued `image_reference` with source and native mask in one call, but `flux2_editor.py` currently omits/rejects it; live-tested extra-reference count stays zero and exact hard count is unknown. BFL's up-to-four family statement does not establish four extras. Native SDXL remains unsupported for extras by user choice. After HTTP safety/QA/CI, implement/CPU-review the genuine FLUX reference adapter before refreshing live native-mask/in-process/HTTP reports, so code hashes need only one live refresh cycle.
- Independent [private FLUX HTTP QA](R1_PRIVATE_FLUX_HTTP_INDEPENDENT_QA_TASK.md) found P1 Windows unassigned-child leak, P1 Linux new-session compute-child omission from RSS/teardown and P2 unbounded readiness-body buffering. [Scoped owner fixes](R1_PRIVATE_FLUX_HTTP_QA_FIX_TASK.md) and independent Windows/CPU recheck now pass; Linux live HTTP qualification fails closed before model/GPU setup pending robust containment, and Ubuntu dummy-child CI has not run. PM's fresh Windows suite passed 2,274/16 expected skips at exact 85.059775% branch coverage with static/rules checks green. Current slice is uncommitted/unpushed; no fresh GPU/HTTP report or C06 rerun exists.
- Work stopped at the user's explicit 2026-09-20 request and resumed on 2026-09-23. R1 deterministic commits `a903ce3`, `0840443` and `988533e` were pushed to `main`; route remediation remains uncommitted and incomplete.
- Named local/external routing and candidate progression plus PM's configuration/deadline fixes were pushed in `f5082d3` and `14b4532`. [Actions run `35808703939`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35808703939) passed Windows/Ubuntu Python and both curator frontend jobs; it certifies only the deterministic baseline before the current private FLUX/Gemini edits.
- Managed Qwen3-Embedding-0.6B live qualification is complete, current and independently validated at ignored path `runs/sprint6-qwen-embedding-live/qualification-v9/embedding-live-smoke-v3.json`. Do not rerun it unless one of the implementation-hash files or its effective configuration changes.
- Runtime owners closed earlier knowledge/correction/evidence publication races and lifecycle/SQLite lineage defects. The [candidate-progression](R1_CANDIDATE_PROGRESS_TASK.md) and [named local/external route](R1_LOCAL_EDITOR_ROUTES_TASK.md) slices passed independent GPT-6 Sol/high [QA](R1_ROUTE_INTEGRATION_QA_TASK.md), and PM fixed its two P2 config findings plus the subsequently exposed request-deadline race. Commits `f5082d3` and `14b4532` were pushed; [Actions run `35808703939`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35808703939) passed all four jobs: Windows Python 2,222/one skip/85.08%, Ubuntu Python 2,218/five skips/85.06%, and both curator frontend jobs. This closes deterministic cross-platform baseline only. GPT-6 Sol/high is implementing the [private FLUX evaluation-only service](R1_PRIVATE_FLUX_EVAL_TASK.md) in CPU scope. GPT-6 Luna/medium completed the [400-record source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) read-only: the current local corpus is zero, and official-source candidates have not been downloaded, imported or activated. The PM has asked whether 400 counts curator-facing reference items or all typed graph nodes; no category allocation should be fabricated before that decision. The local route still rejects private FLUX, legacy SDXL qualification is stale after `max_prompt_characters` joined its config hash, and Gemini remains queued. Do not claim R1/Sprint 5 done or begin Qwen runtime acquisition yet. Real-image/corpus quality gates are separate.
- The private FLUX CPU slice is locally complete: 2,219 Windows tests passed with 13 expected skips and exact 85.1005000961723% branch coverage; static and separate coverage gates passed. Its historic two-caller report is stale and intentionally prevents startup until fresh native-mask and service evidence is generated. A separate two-HTTP-caller live gate is still missing. A different GPT-6 Sol/high agent is implementing the [Gemini evaluation route](R1_GEMINI_ROUTE_TASK.md) under its own configuration impact. Neither task authorizes a paid call, model/GPU run or production FLUX claim. The legacy SDXL qualification is also stale after `max_prompt_characters` joined its config hash. Do not claim R1/Sprint 5 done or begin Qwen runtime acquisition yet; real-image/corpus quality gates remain separate.
- Independent GPT-6 Sol/high [private FLUX QA](R1_PRIVATE_FLUX_INDEPENDENT_QA_TASK.md) found one P2: after two fresh component reports, durable correction can execute private FLUX before the new HTTP path has passed its required two-caller live gate. The service itself must remain startable for qualification, but correction admission must require a distinct current HTTP report. PM prepared the [HTTP-gate task](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md), queued behind Gemini shared-file edits. This is a blocking functional/evidence defect, not merely a missing test result.
- GPT-6 Luna/medium completed the [400-record source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) read-only: the current local corpus is zero, and official-source candidates have not been downloaded, imported or activated. On 2026-09-23 the user confirmed that **400 counts curator-facing catalog reference items**, not supporting typed graph nodes, and asked the team to collect them from internet sources. PM owns collection and provenance/rights screening; the user will review draft candidates before activation. Do not invent a category quota or infer image-reuse permission from public pages.
- The bounded [catalog pilot](S6_CATALOG_ACQUISITION_PILOT_TASK.md) produced 53 URL/selector-bound draft rows in ignored local storage: 10 uniform, 33 place/landmark and 10 food/foodway; one place is flagged as a possible duplicate. None is imported or active, and no source page/image was downloaded. The import contract requires a local source asset, so lawful capture and rights/currentness review remain blockers. Indexed note N017 records these limits; do not count drafts toward active-corpus coverage.
- Independent [pilot source QA](S6_CATALOG_PILOT_INDEPENDENT_QA_TASK.md) sampled 20 rows, then [follow-up QA](S6_CATALOG_REMAINING_SOURCE_QA_TASK.md) checked the other 33 against primary sources. PM corrected six police Article 6 selectors and the immediate parents/selectors of Tháp Rùa and Cầu Thê Húc; the unnamed islet remains `excluded_candidate`. Mechanical reparse shows 52 provisional catalog items, one excluded, all draft/needs_review and cloud-denied. Six Thăng Long relics have local-site support but UNESCO-property boundary membership is unresolved. Hold scale-up/import until currentness, geography, rights, curator decisions and lawful local source-asset linkage are reviewed.
- The [Gemini evaluation route](R1_GEMINI_ROUTE_TASK.md) has a CPU handoff with 218 focused tests and static checks passing; no paid call, secret or GPU was used. Its three-route profile is intentionally inert while SDXL/FLUX qualification is stale. Independent [Gemini QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) is active. The private FLUX owner has begun the [HTTP qualification and correction-admission P2 fix](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md) after Gemini stopped shared-file edits, limited to CPU implementation until PM reviews a bounded live plan.
- Independent [Gemini QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) then found P1 cloud-rights expiry before actual send and P2 concurrency-report second-read substitution plus masked double SDK-close failure. The original Sol/high owner is closing them in the [Gemini QA-fix task](R1_GEMINI_QA_FIX_TASK.md), restricted away from FLUX-owned shared lines until coordination. No real Gemini call is justified yet. The FLUX HTTP gate remains in CPU implementation, and C06/R1/Sprint 5 stay `TESTING`.
- The original Sol/high Gemini owner completed the [QA-fix slice](R1_GEMINI_QA_FIX_TASK.md): 234 focused CPU tests and scoped static checks pass for pre-dispatch rights, final concurrency digest and both SDK close paths. Independent QA recheck is active; the full-source mypy/integration gate waits for ongoing FLUX HTTP edits. No paid call or model/GPU use; C06/R1/Sprint 5 remain `TESTING`.
- The FLUX HTTP-gate owner's first Windows aggregate passed 2,244 tests/13 expected skips but exact branch coverage was 84.37017272854936%, below 85%; the separate coverage gate exited nonzero. More meaningful CPU runner failure/transport/teardown tests are in progress. No live GPU/model run or third report exists yet; independent HTTP QA remains queued.
- Independent GPT-6 Sol/high [Gemini QA recheck](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) closed all three findings at CPU/source level with 59 focused tests plus a separate sync-close negative. No new P0-P2 was confirmed in those paths. Full-source mypy, aggregate/CI, stale local editor evidence and real C06 quality remain open; the last approved paid call has not been spent.
- Earlier P1 same-job dispatcher handoff and P2 knowledge event-loop blocking defects were repaired and passed the final deterministic Windows/Linux CI. The newly found editor-route defect is a separate release blocker; prior green tests did not exercise the approved three-route composition.
- Frontend typecheck, lint, 42 Vitest tests, build and five Playwright mocked-route workflows pass in the resumed Windows local gate. Playwright's Node installer stalled while extracting official build 1161; the archive was manually extracted under `frontend/.cache` and E2E used explicit `PLAYWRIGHT_EXECUTABLE_PATH` to the project-local binary. PM follow-up adds two automated tests rejecting empty/missing/outside executable overrides; default startup without the override remains setup-incomplete. No system Chrome or live Python/API/model flow was used. The pnpm wrapper fix in `frontend/scripts/pnpm-local.mjs` remains under the final audit.
- Remaining R1 gates are: exact SDXL -> private FLUX -> evaluation-only Gemini reachability with truthful capability/rights/cost/provenance semantics; row-by-row configuration audit; new regression/concurrency/lifecycle tests; fresh cross-platform CI; real C06 local candidate and human naturalness review. Sprint 6 additionally needs 400 source-bound records, curator activation and retrieval-quality evidence. Five local Playwright mocked workflows pass through an explicit project-local binary; the default Windows browser installer remains a setup limitation.

### Confirmed context

- Mandatory upstream inputs: `original_prompt` and generated image.
- Optional upstream input: `enhanced_prompt`; it may help retrieval but cannot add mandatory requirements.
- Prompt representations may include natural language, tags, JSON, XML or other caption forms.
- Preservation is user-selectable and includes `pixel_exact`; strict support requires backend evidence.
- Dev target: Windows 11, 32 GB RAM, one RTX 5070 with 8 GB VRAM.
- Deployment target described so far: one H200 GPU.
- The entire project must support both Windows and Linux. Shared contracts remain OS-neutral; runtime artifacts/configuration and live evidence are platform-specific.
- Qwen target: pinned Qwen3.5-2B `UD-Q2_K_XL` GGUF and same-revision F16 projector behind official llama.cpp b10883.
- VLM, SAM, embedding and editor are separate provider-neutral service boundaries. Each may be project-managed or an explicitly configured compatible external deployment.
- Every client-side and project-managed environment, model, cache, temporary tree, wheel/build artifact and output remains under the project root. External infrastructure stays externally owned and is accessed only through the versioned protocol.
- Sprint 4 local editor decision: SDXL Inpainting 0.1 is the initial backend, delivered as a concurrent provider-neutral managed/external service. Orchestration must allow future Qwen Image Edit and FLUX.2 adapters without contract changes.
- Sprint 4 and the approved Sprint 5 plan are explicitly authorized. A later sprint still requires an explicit user command.
- The PM handles simple, bounded, low-risk work directly. Agent delegation is used only when specialization, independent QA or meaningful parallel execution justifies its context and usage cost.
- Sprint 1, Foundation and Contracts, is implemented and CPU-tested.
- Hugging Face and Gemini credentials use separate ignored files under `.secrets/`; agents never inspect their contents. Only the authorized Python bootstrap loads the Hugging Face token while acquiring a gated snapshot, and only the Gemini adapter loads the Gemini key for an approved cloud call.
- The user later supplied the billed Gemini credential and authorized a deliberately limited Sprint 4 live check. Cloud remains policy-gated per request; the file's presence never authorizes retries or unrelated calls.
- The user reconfirmed that the Gemini key is associated with paid usage. Sprint 4's generic failures cannot be attributed to free-tier availability.
- For Sprint 5, the user approved five logical Gemini image-edit calls, retained Qwen3.5-2B as the main VLM and permitted at most three sparse `gemini-3.1-flash-lite` fallback-planner calls through the same Gemini credential and crash-safe provider ledger.
- Future GPT-6 Luna simulations may provide answer-key-blind development/evaluation replay only after the bounded Qwen sequence; prior GPT-5.6 Luna replay retains its recorded identity. No Luna simulation is a production backend or project service.
- The user selected the storage-first FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile and requires FLUX.2 Klein native-mask as the Sprint 5 primary local editor direction. SDXL remains an optional explicit editor-service backend, never a silent fallback.
- The user additionally selected Qwen-Image-2.1 Q4_K_M as a private evaluation editor. The development deployment is a separate WeeLLM-backed microservice using the same provider-neutral network boundary as SGLang Diffusion/vLLM-Omni. Official model evidence limits one request to ten total condition images, so the correction route is one mandatory source plus at most nine additional references, further reduced by exact runtime evidence and configured byte/pixel budgets.
- The user selected exactly 400 source-bound pilot knowledge records spanning police, army and navy uniform variants, landmarks in Hanoi and elsewhere, and varied food types. No per-category quota was approved; report category counts and review states transparently rather than inventing balance or activating unreviewed records.
- The user requires self-hosted editor loading to accept complete Diffusers snapshots or explicit Hugging Face/ComfyUI-style safetensors/GGUF components. The registry/preflight design must cover supported FLUX.2 and Qwen Image family adapters, with family, variant, task and format validated independently.
- Every self-hosted service uses a configurable project-local model path first, verifies exact pinned identity there, and downloads into that destination only under explicit setup policy. Invalid local content or failed acquisition produces a setup error without substitution. External services use endpoints/protocols and never assume shared paths.
- Project-owned models, workers, servers and CPU/RAM/VRAM allocations must unload or stop when no task is runnable or in flight. Warm residency is disabled unless the user explicitly approves a bounded profile.
- Runtime tasks are blocked from release without a `Configuration impact` brief and `Configuration audit` handoff. Every changed operational value must be present in validated schema, an explicit example/profile and a non-default override or failure test; retained literals require an allowed classification.
- Managed editor resource-envelope profile defaults are approved at 1 GiB physical VRAM, 4 GiB physical RAM and an 85% detected-capacity ceiling, all configurable. Host capacity or a requested budget below its configured minimum fails before model load; only an above-ceiling request may clamp downward with structured evidence.
- External OpenAI-compatible services use task-specific protocols: Chat Completions for VLM, Embeddings for embedding models and Images Edit for diffusion editing. External endpoints own their model/resource lifecycle and must prove requested capabilities rather than relying on a successful response alone.

### Completed work

- Repository inspection confirmed a documentation-only starting point with no application package, runtime dependencies or model artifacts.
- Project-local environment/artifact rules were synchronized in AGENTS.md and CLAUDE.md and delivered in commit `2d800b3601c4e44045b6d3ed63b5514689417225` on `main`.
- Reference knowledge, retrieval/QA and service-runtime research completed; see N003 and N004 in `docs/note/`.
- Sprint 1 scope, acceptance criteria, secret policy and stop-on-idle lifecycle are recorded in the implementation plan.
- Python package 0.1.0 implements wire/config/prompt/reference/service contracts, project paths, opaque secrets, resource ownership, job state/queue, ASGI validation/discovery and CLI diagnostics.
- Isolated dependency environment/lock/wheelhouse and the 145-pass CPU suite are documented in N005 and the Sprint 1 test report.
- Sprint 2 implements strict AuditPlan validation, V06 runtime rendering, local/external OpenAI-compatible Qwen transport, immutable artifact bootstrap, Windows release runtime, Linux source build, owned server lifecycle and live-smoke commands.
- Windows/RTX 5070 live gates passed for two-image dependence and a minimal validated no-op AuditPlan. Both runs stopped the service and returned observed board use to zero; see N006 and the Sprint 2 report.
- Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`. CI was initially `not_observed`; authenticated inspection now shows its Windows matrix job passed and Ubuntu failed strict mypy at the Windows RSS probe. The bounded fix is locally complete and awaiting its own push/rerun.
- The Linux CI hotfix and final status were delivered through `5e29a6892290acbbcf789b22245709b93e5fb8c8`; Actions run `34630223498` passed every Windows and Ubuntu step.
- Sprint 3 SAM 3 research is recorded in N007. The shared `.venv` contains the verified Windows CUDA stack; the exact Transformers snapshot is present and hash-verified under `models/`; no credential content was exposed.
- Sprint 3 implementation commit `10952a4310d4c4971da66f6fe1e9d52598cecf6f` was pushed normally. Actions run `34689874418` used the Node 24 actions and installed the CPU Torch profile, then both jobs stopped at strict mypy because the clean profile omits optional Transformers; Ubuntu also exposed Windows-only stub assumptions. The narrow fix was subsequently delivered in `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25`.
- Cross-platform typing commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25` was pushed normally. Actions run `34690562687` passed mypy on Windows and Ubuntu, then failed two test-only seams: Windows returned 422 in a recovery request using a 0.05-second fixture deadline, while Ubuntu could not monkeypatch a nonexistent Windows-only attribute without `raising=False`. The bounded fix was subsequently delivered in `ce576bf9484c18397e85b8cda1055f7b6c371300`.
- CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally. Actions run `34691018333` passed every Windows and Ubuntu install, lint, format, mypy, CPU/coverage, compile and synchronized-rule step. Node 24 and NumPy warning checks were clean.

### Historical work state

- Sprint 6 component implementation is integrated and has moved from `IMPLEMENTING` to `TESTING`. Immutable knowledge/store/import, managed and external embedding boundaries, hybrid retrieval/index projection, frozen bundles, schema 0.6 binding, `knowledge-v1`, the store-backed curator service and the React curator SPA are present. Public index/retrieval/bundle, asset-region and conflict mutation flags remain disabled until their durable adapters and data gates are satisfied.
- The managed embedding backend verifies the exact Qwen3-Embedding-0.6B snapshot, separates query/document instruction semantics, uses last-token pooling plus Matryoshka truncation/L2 normalization and runs behind lazy per-device workers with bounded micro-batching and unload-on-idle. Current Windows/RTX 5070 live evidence binds the exact implementation hash and passes a two-request microbatch, four bounded multilingual/multi-format semantic pairs, GPU activity, driver/runtime recording and measured RAM/VRAM release. It does not certify corpus-level Vietnamese retrieval quality, Linux/H200 or physical multi-GPU.
- The knowledge index reads one immutable store snapshot, admits only active and curator-approved records with explicit indexing rights, constructs complete source/provenance/applicability/transfer joins, embeds corpus text in document mode and atomically activates an FTS5/exact-cosine snapshot. Similarity never overrides deterministic conflicts.
- The R1 development profile now composes a concrete knowledge production service and exposes index/retrieval/bundle routes in addition to store, record/version, rights/review, graph, import and audit workflows. Missing active curated records or a qualified activated index still fail closed; route wiring is not corpus/quality evidence. The standalone frontend static public-config example remains conservatively disabled for those routes, while the actual gateway must serve the backend's same-origin runtime config. No browser secret or build-time API endpoint is accepted.
- C06 closure is complete as negative evidence. SDXL preserved canvas but failed semantic/naturalness preservation; Gemini preserved the scene more naturally but failed the required canvas. Qwen plus repair failed schema and the final planner fallback failed provider transport. Planner usage is 3/3 and image-edit usage is 4/5; every model/client/process/GPU allocation was released. Sprint 5 remains `TESTING`.
- The user-approved 400-record, multi-domain pilot has not been fabricated. No record is production-active, and the retrieval benchmark plus external endpoint live evidence remain open Sprint 6 gates. The exact managed checkpoint's bounded Windows live gate is complete but is not a substitute for those gates.
- Final local Sprint 6 verification passes 1,784 Python tests/seven platform skips at 85.10% coverage, repository static/type/package checks, 40 Vitest tests, the production frontend build and five mocked-route Playwright workflows. Independent final review found no remaining P0/P1/P2 after prompt embedding deadlines and physical worker ownership were repaired. After rejecting one false-green run and repairing one sleep-based test race with a deterministic barrier, commit `bd4c966ac23c8339ecf50867eda05540df599d73` passed all four Windows/Ubuntu Python and Node 24 jobs in Actions run `35457184807`. Code/CI delivery is complete; corpus, retrieval-quality and live-provider evidence remain the active Sprint 6 tasks.
- Sprint 5 core implementation is in `TESTING`. The FLUX backend defect is corrected; private native-mask/microbatch and independent service-request evidence pass; multi-format package preflight and the configuration audit are complete. The reviewed real end-to-end acceptance criterion remains active.
- Independent review closed the S5-11 semantic-atomization, S5-12 Qwen deadline/cancellation, S5-13 resource-envelope and S5-14 external-protocol findings. Systematic S5-15 adversarial QA found no remaining P0-P2 runtime defect in the reviewed CPU surface.
- Exact Google GenAI 2.23.0 inspection found that the Interactions NextGen `APIError` is not the public `google.genai.errors.APIError` caught by the adapter. The historical status was lost to the generic handler. The installed retry bridge also maps `attempts=1` to one retry, so prior zero-retry evidence is insufficient. No cloud request or secret inspection occurred during this diagnosis.
- The trusted ledger/Qwen-first planner/Flash-Lite fallback/reconciliation/pre-editor gate are implemented. One crash-safe SQLite ledger enforces distinct five-image-edit and three-planner ceilings.
- Qwen, SAM, SDXL and FLUX now accept configurable destinations below the project root, verify or adopt exact local allowlists first and acquire only under explicit setup policy. External profiles remain endpoint-only.
- The pinned FLUX artifacts and private WeeLLM dependencies are project-local and offline-verified. Native-mask/backend microbatch and independent service-request live evidence pass privately; normal service capability remains disabled by missing upstream license text and unresolved preservation quality.
- Sprint 1, Sprint 2 and Sprint 3 are delivered. Sprint 3 contracts, masks/edit support, provider-neutral managed/external SAM service, bounded upload admission/deadlines, bounded whole-query responses, lazy shared ingress validation, ASGI interoperability, Qwen concurrency, transient compute-process isolation, Windows live gates and Windows/Ubuntu CI pass.
- Sprint 4 dual-editor, verification and executable correction code is implemented and independently reviewed. Exact editor dependencies resolve in the shared `.venv`; the 18-file, 6,941,218,469-byte SDXL snapshot is verified under `models/editors/`.
- The user expanded Sprint 4 to detailed C01-C14 full-flow evaluation and authorized one GPT-5.6 Luna Codex subagent to simulate VLM audit/verification when Qwen is ineffective. Luna artifacts are non-production reviewed/replay evidence, not a deployed service.
- Qwen remains the first VLM for every evaluation case. Luna is used only after the initial Qwen call plus at most one bounded repair/re-evaluation still fails response, validation or mandatory expectation coverage; failed Qwen attempts remain visible evidence.
- Every self-hosted GPU service must scale from one to multiple configured GPUs. Independent requests use a dynamic per-device worker pool plus compatible micro-batching; coupled edits stay intact, oversized models require real supported sharding/offload, and all device workers unload on queue drain. Current single-GPU evidence never certifies the future multi-GPU deployment.
- Windows SDXL qualification and service-concurrency reports pass exact runtime, native-mask/source-canvas behavior, a two-request service micro-batch and transient child/GPU teardown. Visible face changes prevent a naturalness or pixel-exact claim.
- Qwen-first C01-C14 produced no full semantic-ledger pass. Luna v3/v4 each validated structurally, but only safe-stop C08 and C09 plans passed PM review; no edit plan was frozen. Production composition returned no-op/review without an editor call.
- Sprint 5 Gemini diagnostic plus concurrent A/B produced three real candidates with one transport attempt each and closed clients. Geometry changed and tiny badge text was imperfect, so the evidence is useful but does not qualify same-size, text fidelity or `pixel_exact`. Two image calls remain.
- A live structured-ledger Qwen audit returned contradictory repetitive output and truncated; the gate retained the complete ledger and returned review before SAM/editor work. The Qwen server stopped and GPU memory returned to zero.
- Initial FLUX probes failed with black/NaN output. Exact inspection found pinned WeeLLM mapped two FLUX.2 timestep matrices to a FLUX.1 runtime name, leaving the required Diffusers parameters on `meta`. The version-bound bridge now requires exact 169-key coverage. The final explicit-prompt 512x512 private run completed coherent full/partial/empty cases and one true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets. It sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS, reaped every child and returned board use to zero. A separate private live service run admitted and completed two overlapping callers in one batch and again returned board use to zero. Pixel-exact preservation remains unproven; no production capability was minted.
- No model service or GPU allocation is currently running. Observed project board memory and owned heavy-process count returned to zero after every live run.
- Current local release evidence passes 1,530 tests with four expected Windows platform skips and 85.09% branch-aware coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. S5-16 stabilized a separate 10 ms Windows test margin and pinned Linux CI to Ubuntu 24.04. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed every enforced step in Actions run `35445799752`: Windows 1,533 tests/one skip at 85.05%, Ubuntu 24.04 1,529 tests/five skips at 85.02%, with no migration annotation.
- Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962` is pushed. First Actions run `34705053989` passed install/lint/mypy on both operating systems, then exposed test-only clean-host assumptions. Local remediation removes ignored fixture dependence, gives the normal child fixture bounded cold-start slack and creates the correct platform virtualenv layout; 32 focused tests pass before rerun.
- Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made the complete Ubuntu job green in run `34705507553`. Windows passed install/lint/mypy and 1,019 tests, with only an isolated import-safety subprocess timing out at its ten-second test bound. The local follow-up raises only that harness bound to 30 seconds; production deadlines remain unchanged.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` passed 1,020 Windows tests at 85.01% and 1,016 Ubuntu tests, but Ubuntu's report was 84.95%. The action appeared green because pytest-cov lacked an explicit CLI failure threshold. The local hotfix adds meaningful cross-candidate/final-decision/error/identity tests and explicit `--cov-fail-under=85`; a fresh enforced matrix must pass before `DONE`.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` passed every step in Actions run `34706328867`. The explicit threshold accepted Windows at 85.08% with 1,022 passes/one skip and Ubuntu at 85.02% with 1,018 passes/five skips. Install, Flake8, Ruff, strict mypy, compileall and rule synchronization also passed.

### Confirmed decisions and research direction

- Confirmed: every pipeline stage may call a project-managed or arbitrary explicitly configured compatible external service. Self-deployment and localhost are optional, not required. The invariant is a shared versioned wire/capability/concurrency contract with no shared-path assumption or silent provider fallback; client-side artifacts remain project-local and remote infrastructure is not claimed as project-owned.
- Confirmed: services and all project-managed artifacts stay inside the project root; `pixel_exact` is an explicit user-selectable policy.
- Confirmed: Windows and Linux are both first-class project targets across every sprint, with CPU CI on both and no cross-platform evidence inference.
- Confirmed: Qwen services may be managed locally or called on another backend through the same explicit OpenAI-compatible contract. External mode requires HTTPS and a service credential and cannot claim locally owned artifacts.
- Proposed: use typed graph relationships plus applicability facets; do not use one generic parent/child tree.
- Proposed: separate `binding_standard`, `identity_reference`, component evidence, `context_reference`, illustration, negative, verification-only and placement-guide roles.
- Proposed: semantic retrieval proposes candidates; deterministic applicability, provenance and rights gates decide eligibility.
- Proposed: default-deny transfer so a reference exposes only approved properties to an editor.
- Proposed: do not standardize all services on vLLM. Current baseline direction is llama.cpp for Qwen GGUF, Transformers for SAM 3, evaluated TEI/vLLM for embeddings and an evaluated dedicated editor runtime.
- Confirmed for Sprint 3: gated `facebook/sam3` Transformers safetensors at immutable revision `3c879f39826c281e95690f02c7821c4de09afae7`, shared `.venv`, 1008-pixel eager SDPA, BF16 Windows GPU execution, configurable job-scoped vision-feature reuse and transient compute-process ownership.

### Open risks and decisions

- Linux/H200 llama.cpp source build and live inference are not yet run; the current Windows result cannot certify them.
- Qwen extended quality failed the production planner gate: the 2-bit model omitted negation/missing-object obligations, collapsed multi-obligation prompts and looped to truncation. A trusted requirement-ledger stage or higher-quantization evaluation requires user decision; no silent substitution is allowed.
- The managed embedding candidate is pinned to `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`; its bounded Windows GPU qualification passed, while corpus-level Vietnamese retrieval quality, external-provider interoperability and target-server evidence remain unqualified.
- The knowledge contracts, curator workflow and rights/provenance enforcement exist. The authoritative 400-record, multi-domain reviewed corpus and labelled retrieval evaluation set do not yet exist.
- Strict `pixel_exact` may be unsupported by generative editor candidates.
- Production concurrency/performance on one H200 still requires target-host measurements; the Windows 8 GB profile is measured.
- Resolved Sprint 3 P0: rejected logical in-process unload was replaced by transient supervised compute children; Windows live evidence proves exit/reaping and resource return. Linux/H200 live proof remains separate.
- Python cannot reliably zeroize immutable secret strings; minimize lifetime and prevent persistence/logging rather than claiming guaranteed memory erasure.
- The `facebook/sam3` repository remains manually gated for future clean-host acquisition; the user accepted access and the current exact snapshot is verified locally.
- SAM's Windows BF16 profile fits the 8 GB development GPU in the tested matrix, but this bounded result does not establish production capacity or Linux/H200 performance.
- External SAM HTTPS multipart/JSON transport is approved and contract-tested; no live remote endpoint has been called.
- Sprint 4 resolved gates: SDXL service baseline, project-local acquisition/RTX test, expanded Luna-assisted full-flow scope, Gemini Flash Lite default and the six-call paid ceiling are approved. Flash Image remains disabled without separate permission.
- Sprint 4 open evidence carried forward: successful Gemini image output, autonomous planner coverage, Linux/H200 and physical multi-GPU live runs. The enforced Windows/Ubuntu CPU CI gate is complete.
- Sprint 5 product decisions are resolved. The audited FLUX native-inpaint path and exact GGUF compatibility bridge pass private backend and independent service-request qualification, and the typed multi-format FLUX.2/Qwen Image registry/preflight is implemented with only the exact Klein package adapter enabled. Preservation limits and WeeLLM's missing repository license text remain release risks.
- Current Sprint 5 release blockers are concrete: no reviewed real edit has passed the final gate; Qwen3.5-2B audit quality remains insufficient on the live structured case; WeeLLM licensing is unresolved; Linux/H200 and physical multi-GPU live tests are not run.
- S5-13 resource-envelope and S5-14 OpenAI-compatible embedding/editor transports are implemented, configuration-audited and independently CPU-reviewed. Managed CUDA visibility remapping fails closed until explicit physical/logical identity mapping exists. No remote provider was called, so compatibility and external resource ownership remain unclaimed.

### Relevant files

- `docs/note/N003-reference-knowledge-architecture.md`
- `docs/note/N004-service-runtime-and-quality-gates.md`
- `docs/note/N005-sprint1-dependency-verification.md`
- `docs/note/N006-qwen35-2b-gguf-service-planning.md`
- `docs/note/N007-sprint3-sam3-transformers-planning.md`
- `docs/note/N008-sprint4-editor-and-correction-planning.md`
- `docs/note/N009-sprint5-recovery-planning.md`
- `docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md`
- `docs/note/N014-sprint6-knowledge-and-embedding-sources.md`
- `docs/note/N015-qwen3-embedding-managed-backend.md`
- `docs/note/N016-qwen-image-2-1-weellm-service-planning.md`
- `tasks/QWEN21_EDITOR_TASK.md`
- `tasks/PIXEL_EXACT_TASK.md`
- `tasks/REAL_FLOW_E2E_TASK.md`
- `tasks/R1_KNOWLEDGE_COVERAGE_TASK.md`
- `tasks/R1_FINAL_REVIEW_TASK.md`
- `tasks/R1_KNOWLEDGE_EVENT_LOOP_TASK.md`
- `tests/SPRINT2_TEST_REPORT.md`
- `tests/SPRINT3_TEST_REPORT.md`
- `tests/SPRINT4_TEST_REPORT.md`
- `tests/SPRINT5_TEST_REPORT.md`
- `tests/SPRINT6_TEST_REPORT.md`
- `src/image_correction/`
- `tests/SPRINT1_TEST_REPORT.md`
- `docs/architecture.md`
- `docs/retrieval.md`
- `contracts/DATA_MODEL.md`
- `tasks/IMPLEMENTATION_PLAN.md`
- `tasks/STATUS.md`
- `tasks/SPRINT5_CONFIGURATION_AUDIT.md`
- `tasks/SPRINT6_CONFIGURATION_AUDIT.md`
- `docs/knowledge-platform.md`
- `frontend/`
- `implementation-notes.md`

### Historical task

Close the resumed R1 production-reachability remediation. Then implement the separately reviewed Qwen-Image-2.1/WeeLLM and `pixel_exact` additions without mixing them into the R1 baseline. Sprint 5 and Sprint 6 remain `TESTING` until their original acceptance gates pass.

### Handoff note

- **Current status:** Sprint 1-4 are delivered. Sprint 5 and Sprint 6 are `TESTING`; R1 has resumed in `TESTING`; Qwen-Image-2.1 and `pixel_exact` additions are approved and queued in `PLANNING`.
- **What was already done:** Component adapters, knowledge contracts/store/index/bundles, correction gates and negative C06 evidence exist. The reachability audit identified missing production composition, durable jobs/candidate coordination, service commands, concrete knowledge injection and ignored/duplicated configuration.
- **What the next agent must do:** Close R1's Python/coverage/configuration and frontend E2E gates; PM reviews and delivers that baseline, then issues Qwen/pixel-exact configuration-impact briefs before runtime edits or acquisition.
- **What must not be repeated:** Do not inspect secrets, start/download Qwen-Image-2.1 early, claim 15 references, spend cloud calls before gates are ready, rerun completed stages after review rejection, claim mocks as live evidence, activate unreviewed corpus records, or mark either sprint complete from component-only success.
### R2 WP13 phase A Attempt 2 snapshot (2026-09-27)

- **Objective/state:** Fix independent QA findings before the GPU prompt comparison; state `REVIEWING` locally after 114 focused CPU tests and Ruff/diff checks. V09 stays active; C/X remain ignored, unapplied patch artifacts.
- **Completed:** All 12 held-out cases were annotated once with exact spans, segment indexes and semantic bindings; frozen SHA `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`. Five WP9 tuning cases have separate trusted gold. Scorer checks spans/bindings and honest unscorable outcomes. Qwen-only managed runner, fresh-profile gate, WP10 source binding and executable runbook are implemented. C/X each passed 81 CPU planner tests and were reversed.
- **Open risk:** Some semantic bindings cannot be represented by ledger `depends_on` (which derives only same-segment contained entities); the scorer reports these as unscorable and does not award gold coverage. Live Qwen quality, GPU lifecycle and downstream WP10/WP12 evidence remain `not_run`.
- **Next-agent essentials:** Read `tasks/R2_WP13_PLANNER_TASK.md` Attempt 2 and the runbook; transfer ignored patches, verify their SHA values and the frozen fixture digest, then follow tuning -> one selected held-out winner/V09 -> WP10 -> WP12-B2f. Never revise the held-out fixture or run Gemini.

## R2 D3 Attempt 2 authoritative snapshot (2026-10-01)

- Objective/state: repair both independent Attempt 1 NOT READY reviews; REVIEWING, CPU/source candidate only. No release or served qualification claim.
- Completed: canonical tied text serialization and unique storage; real tiny pinned per-layout serialization tests; independent RAM/VRAM/reserve tests; all four missing guards; explicit listener/factory qualification_required; restored GGUF gates; official-only Diffusers Qwen component selection; discarded Qwen logits and precise unsupported dtype; documented private wire names and parent preflight cost.
- Evidence: D3/evidence-scope/managed-server 165 passed; 18-file regression 569 passed, 10 skipped, 6 known missing-worktree-.venv failures; profile/config selection 394 passed, 11 skipped; Ruff check/format clean and win32 mypy clean for 151 source files. Fifteen Opus and five Sol mutants killed with asserted import origins. No live load, downloads, providers, GPU, Linux/CI, full-suite repeat or Git delivery.
- Risks/next-agent essentials: read R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md Attempt 2, its corrected configuration audit, scope/report inventory and candidate-manifest.json. New identities are worker-only until P4 adds qualification tooling. Currently qualified GGUF routes and affected SDXL/served evidence refuse startup until requalified; preserve historical reports/authorizations and never rebind. PM must obtain fresh same-family Sol and cross-family Opus review, resolve the six environment-specific test contracts in the canonical checkout and perform separately authorized P4 qualification.

## R2 D3 Attempt 3 authoritative snapshot (2026-10-01)

- Objective/state: close the Sol re-review P1 and the Opus/Sol P3 items; REVIEWING, CPU/source candidate only. No release or served qualification claim.
- Completed: stored-alias payload equality before shared-storage admission (new `tied_alias_value_mismatch`), enforced official FLUX VAE hash, route-factory `qualification_required` guard on all three evidence-reading factories, identity-check and head-ordering tests, corrected literal classes and A3 audit.
- Evidence: 241 passed (D3, scopes, managed server, private FLUX); 18-file regression 602 passed, 10 skipped, 6 known missing-worktree-.venv failures; Ruff/format and win32 mypy clean; 39/39 mutants killed. Candidate manifest refrozen at 29 entries.
- Risks/next-agent essentials: read R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md Attempt 3 and its configuration audit. New identities stay worker-only until P4; stale evidence scopes are unchanged and must never be rebound. Extra preflight reads (about 0.78 GB per side for an official stored-alias Klein package) are unmeasured. PM must obtain fresh same-family Sol and cross-family Opus reviews and resolve the six environment-specific test contracts.

## R2 D3 Attempt 4 authoritative snapshot (2026-10-01)

- Objective/state: close the Sol re-review of Attempt 3 (NaN alias undercount, unused Qwen F32 VAE pin); REVIEWING, CPU/source candidate only. No release or served qualification claim.
- Completed: `tied_alias_nan_payload` refusal with a streamed BF16/F16/F32 NaN scan and chunk-boundary carry; Qwen official F32 VAE size and SHA-256 enforced; tests, new mutants and an updated audit.
- Risks/next-agent essentials: read R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md Attempt 4. If this fails review the ladder goes to Opus. New identities stay worker-only until P4; stale evidence scopes are unchanged. The extra NaN read (about 0.78 GB) and VAE hash (1.35 GB) are unmeasured. Six environment-specific test failures remain.

## D2 Attempt 8 handoff (2026-10-01)

- **Objective/state:** narrow primary-failure repair for Claude PM; REVIEWING pending fresh independent review, not live/release acceptance.
- **Completed:** Sol N2 owns/drains failure count work, contains secondary BaseException and explicitly chains cancellation to the exact primary; Sol N3 preserves primary on unlink failure and notes the retained lock; N1 wording/tests distinguish SQL rows/tokens from WAL/SHM sidecars; optional P3-2 D2 loader refuses failure.json coexistence. Shared gemini_smoke.py, ledger code/schema and AGENTS/CLAUDE are unchanged.
- **Evidence:** 537 passed/1 Windows symlink skip; manifest-file Ruff and 151-source win32 mypy passed; 65 A7 entries resolve to 46 killed, 2 known equivalents and 17 adapted/killed anchors; 13 new mutants killed and control 15 passed. One zero-provider host check keeps eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798.
- **Files/context:** task R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md contains correction notes on A7 Q:205/Q:206, the full audit, exact commands, mutation table and handoff; editors runbook/N018/index/implementation notes/lessons updated. Attempt 7 manifest preserved, Attempt 8 candidate refrozen; owned temporary copies/basetemps/caches removed, small evidence logs retained.
- **Risks/next:** Opus P3-3 re-binding after open remains deferred. Primary ordinary error plus cancellation ends the task faulted with a chained CancelledError and retained cancelling count, not Task.cancelled(). PM must verify freeze, obtain independent review, integrate and run separately authorized CI/live gates. Six-call allowance unspent by this task; no canonical ledger or real secrets touched, no network/GPU/install/Git delivery. Do not recover locks/reset budgets/retry automatically or rebind stale reports.

## 2026-10-01 B3 TLS qualifier Attempt 4 snapshot

State: REVIEWING. Attempt 4 (Claude Sonnet 5.5, last tier-2 attempt) replaced the Attempt 3 logging
guard that Sol 6.1 rejected: both qualifier HTTP clients run over a response-boundary transport,
`service-info` is persisted only as a typed allowlisted projection, and no process-wide logging
state is changed. Keyed runs refuse while httpcore DEBUG tracing would log the raw head (reversible
PM choice). Hash formulas and schemas are unchanged; evidence-mode, CA-set, outcome-allowlist, `::1`
and tamper work from Attempt 3 stays accepted. Next-agent essentials: verify the manifest
(`.tmp/review/candidate-manifest.json`; the Attempt 3 one is `candidate-manifest-a3.json`), obtain
fresh Sol and Opus review of the delta, integrate, run the canonical full suite, then requalify
stale evidence. Do not police library logging again, repair the environment, read secrets or widen
capacity-one policy. P3-A2-3 is still an open user decision.

## 2026-10-01 B3 TLS qualifier Attempt 3 snapshot (logging design superseded by Attempt 4)

State: REVIEWING. Attempt 3 (Claude Sonnet 5.5) fixed both Sol 6.1 P1 findings (reflected
credential in logs; normal profile accepting B3 evidence), the valid repeated CA refusal and
the Opus P3 items, without evidence rebinding or hash-formula changes. The B3 qualifier marks
its evidence with `loopback_test_security_schema`; consumers refuse the other mode from that
digest-bound evidence. Next-agent essentials: verify the refrozen manifest, obtain fresh Sol and
Opus review of the delta, integrate, run the canonical full suite, then requalify stale served,
FLUX HTTP, Qwen HTTP and dependent registry evidence. Do not repair the worktree environment,
read real secrets or widen capacity-one policy. P3-A2-3 is still an open user decision.

## 2026-10-01 B3 TLS qualifier candidate (isolated implementer)

State: REVIEWING, Attempt 2 remediation after independent Sol and Opus NOT READY reviews.
PM chose wiring B3 correction consumer validation (agent-reviewed, conservative choice).
Unknown SDK errors are redacted, all declared B3 Images Edit routes consume sibling TLS
reports through correction composition, and CA/IPv6/TLS regression gaps are addressed.
The nine focused suites pass (616 passed, one Windows symlink-privilege skip); src/tests
Ruff/format and 150-file win32 mypy pass. All 25 normal formula/scope definitions remain
identical. Reviewers' 16 copied-source mutants are killed with passing controls; additional
remediation mutants and unchanged defect-probe outcomes are recorded in the task report.
See R2_B3_TLS_QUALIFIER_TASK.md for the current audit/results; the Attempt 1 record below
is historical. PM owns fresh independent review, integration and canonical full-suite
acceptance. No environment repair, full-suite run, evidence rebinding or Git delivery here.

### B3 TLS qualifier Attempt 1 final handoff (historical, superseded by Attempt 2)

State: BLOCKED, not READY TO RELEASE. The candidate implements the authorized qualifier
and fingerprint identities and passes 267 focused tests, nine corrective cases, Ruff
source/test lint/format and 150-file mypy. One full suite completed: 5276 passed, 64 failed,
14 errors, 45 skipped; existing root-venv and Qwen processor prerequisites are unavailable
in this isolated worktree. See the exact failure grouping and environment conflict in
R2_B3_TLS_QUALIFIER_TASK.md. The user forbids environment duplication/installation and
launcher policy changes are outside the brief, so do not hide or retry these prerequisites.
PM owns prerequisite resolution, full-suite acceptance, fresh independent security QA,
integration and requalification. Verify .tmp/review/candidate-manifest.json against base
87b5ee5 before dependent review. Current branch remains codex/b3-tls-qualifier-20261001;
no commit/push/stash/merge, no real keys, no model/GPU/provider/internet calls. Historical
normal formats/bytes remain preserved; changed source makes bound evidence stale.

## R2-D2 diagonal-two candidate (2026-10-02)
REVIEWING: uncommitted CPU implementation in codex/d2x-20261002, base 8ea46e2. Decision 114's baseline then slot-2 uses schema 6 and a separate canonical-ledger-bound create-once namespace/grant; never route qualification. No live calls, profiles or live evidence changed. See tasks/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md Attempt 1 and .tmp/d2x-final.md. Next: independent fresh Sol 6.1 and Opus 5.5 reviews, PM integration/source freeze, then separate provisioning and at most two authorized live calls. Never repeat the four-reference baseline or reset accounting.

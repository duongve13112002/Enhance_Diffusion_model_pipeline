# Implementation Status archive: R2 close and R3 start (2026-10-06 to 2026-10-07 midday)

> Archive of `tasks/STATUS.md` (documentation condense, 2026-10-07). Content below is moved verbatim from the original lines 3944-4163 of release 0.21. Relative links keep their original spelling (relative to `tasks/`) and are not rewritten. The live file is [../STATUS.md](../STATUS.md).

## User decision 158 and the R2 requalification close (2026-10-06, PM)

- **User decision 158** was answered before the user left.
  - R2 closes and pushes on the current WeeLLM pin `de0fa799`.
  - R3 bumps WeeLLM to upstream main HEAD `f9330d1` (2026-10-01). It is 17 commits ahead and 0 behind (`gh api compare`). The bump runs on its own worktree branch.
  - Installing `triton-windows` into the project `.venv` is approved, because WeeLLM now declares `triton-windows` on win32 and `triton` on linux. Pin its version and run `pip check`.
  - After the bump, the FLUX Klein and Qwen-Image-2.1 GPU requalification runs in the R3 batch requalification.
  - Upstream changes that touch our routes:
    - the Qwen2.5-VL edit encoder no longer offloads its visual tower (a VRAM risk on 8 GB);
    - buffer eviction to meta is removed;
    - the VAE-decode defrag resets the streamer's resident flag;
    - pre-Ampere GPUs disable flash SDP;
    - LoRA support with an automatic `hf_hub_download`;
    - new GGUF keymaps, including `qwen_image`.
- **CI fix 2 requalification: PASS.**
  - The chain completed at 14:27Z. All 7 stale reports were regenerated under `runs/r2-final/20261006-122105/` (steps 03, 06, 07, 10, 11, 11b, 13), every one with exit 0.
  - The PM reran both checkers: `check_evidence_composition.py` and `verify_evidence_bindings.py` exit 0 on `configs/dev.yaml`.
  - The PM reran 10 dev-profile evidence test files:
    - 579 passed and 1 skipped.
    - `test_images_edit_qualification.py` had 13 setup errors and 1 failure, because the requal agent's teardown deleted the shared `.tmp/cifix2-requal` basetemp during the PM run. Rerun with its own basetemp, it gave 112 passed.
  - flake8, ruff check, ruff format and mypy are clean.
  - Commit `6e1ccc7` was pushed (`de33caf..6e1ccc7`).
  - CI dispatch 37479964155 (Windows plus Ubuntu) is running. Push run 37479964298 was cancelled by the CI concurrency group.
- **R3 launches.** A2 (knowledge auto-retrieval, Opus xhigh) started on `r3-retrieval-a2-20261006` at `94a221a`, which holds the pre-mortem and the brief.
  - The brief drops `min_fused_score`: N059 shows a fused-score threshold cannot separate matches.
  - It binds `record_text_form` into `threshold_set_digest`.
  - N059 is written and is uncommitted in the A1 worktree; it will be committed when A1 hands off.
- **PM decision pending user review.** A knowledge-service outage in automatic mode gives a text-only correction with `references_unavailable` recorded. It never blocks and never fakes a match. This is consistent with decision 156.

## CI run 37479964155 (`6e1ccc7`, Windows plus Ubuntu): FAILED, test-only fix (2026-10-06, PM)

- **Windows:** 6 failed, 12871 passed and 57 skipped in 55 min. The CI fix 2 ACL failures are gone. The 6 failures were load-sensitive test-only wait bounds; see `tasks/LESSONS_LEARNED.md`.
- **Ubuntu:** cancelled at the 60 minute job limit at 98 % with no failure. Its progress was about 1.5 times slower than run 37446467035 (94 % at 35 min against 22 min), with the same slow-test set.
- **PM fix (test-only).** The hang bounds are named constants:
  - `_HANG_BOUND_SECONDS = 30.0` in `test_sam3_asgi_service.py`, 4 sites; the latency assertion `elapsed < 0.3` stays, as the behaviour under test;
  - `_HANDSHAKE_SECONDS = 120.0` in `test_b3_wire_ownership.py`;
  - explicit 60 s and 120 s candidate timeouts in the `test_reviewed_placement.py` composition.
- **Checks.** 168 passed across the 3 files and 3 importers of the edited helper (`-n 2`). No assertion changed, so mutants are `not_run` (literal-only change to test bounds).
- **Next.** Redispatch CI once. Decision 115 keeps the 60 minute job limit, so an Ubuntu timeout on a slow runner is recorded rather than worked around by raising the limit.

## R3 WeeLLM bump phase 1 accepted (2026-10-06, PM)

- **Branch.** `r3-weellm-bump-20261006` is at `3bded69`.
  - Opus implementer `e2e93c8`: 23 files, every pin and label site moved to `f9330d1edf9c93424ba156b278245f153abd6cf7`, plus `triton-windows==3.8.0.post29` on win32 and `triton==3.8.0` on linux.
  - Fresh Opus review: READY WITH FIXES, no P0-P2.
  - PM fixes for F1-F3 are in `3bded69`.
  - The phase-2 helper scripts are archived in `.tmp/pm-archive/r3-weellm-bump/handoff/`.
- **Correction to the decision-158 entry above.** The Qwen2.5-VL visual-offload change does not reach our routes: the Qwen-Image-2.1 model index names `Qwen3VLForConditionalGeneration`. There is no VRAM risk from it.
- **The R3 GPU batch after phase 2 must also requalify:**
  - SDXL service concurrency (its scope includes `qwen_prompt_contract.py`);
  - every served Images Edit route, including SDXL.

  FLUX and Qwen-Image-2.1 are requalified as planned.
- **Before the GPU batch:** add `triton` and `triton-windows` to `SERVED_RUNTIME_DISTRIBUTIONS`.
- **Merge constraint.** Phase 1 must merge together with the phase-2 install. In between, FLUX and Qwen workers on `main` refuse the installed `de0fa799` build.

## CI run 37489438993 (`d8bfba4`, Windows plus Ubuntu): FAILED (2026-10-07, PM)

- **Windows:** 3 failed, 12874 passed and 57 skipped in 45 min.
  - The 6 earlier load flakes are fixed.
  - The new failures are in `test_b3_best_effort.py::test_both_policies_preserve_lifecycle_and_observation`, 3 parametrizations, each reporting `failed` instead of `boundary_observed` or `incomplete`. Run 37446467035 hit the same class in `test_b3_cluster_smoke.py`.
  - The shared B3 harness fixture uses millisecond wall-clock bounds while its runtime double runs real threads.
- **Ubuntu:** cancelled again at the 60 minute job limit, at 97 %.
  - Progress was about 1.75 times slower than run 37446467035 (36.5 min in total) uniformly across every segment.
  - The runner image (`ubuntu24/20260927.320`) and the installed packages are identical to that run. The slowdown is the runner hardware, not a test.
- **CI fix 3:** a Sonnet 5.5 agent is fixing the B3 harness flake class on branch `r2-ci-fix3-20261007` (base `63e3cf6`), test-only. The PM integrates it on main, then dispatches CI once.
- **PM decision pending user review (decision 115 keeps 60 minutes).**
  - The PM did not raise `timeout-minutes`.
  - If the next run's Ubuntu leg again exceeds 60 minutes on a slow runner, CI cannot go green without a user decision. The options are:
    - **(A)** raise only the Ubuntu job limit to 90 minutes;
    - **(B)** keep 60 minutes and retry (about 100 billed minutes per attempt);
    - **(C)** profile and shorten the slowest Ubuntu tests first.
  - Until then, P8 and the R2 final report wait for a green run.
- **Agents.** R3-P, A1 and A2 were cut off by the Claude session limit at about 19:20Z on 10-06. They were resumed on 10-07 from their transcripts.

## R3-A2 attempt 1 handed off (2026-10-07, PM)

- **Attempt.** Opus 5.5 attempt 1 is committed on branch `r3-retrieval-a2` as `d70918e`: 32 files, 180 new CPU tests (1 symlink test skipped on this host), 11 of 11 targeted mutants killed, lint and mypy clean.
- **Route.** `POST /knowledge-v1/auto-bundles` plus the bundle and blob read routes, under the scoped `correction_retrieval` principal. Disabled in all 14 profiles.
- **Review.** High-risk, Claude-only mode: two fresh reviewers at least as strong as Opus 5.5. Reviewer 1 (opus-qa-high) started. Reviewer 2 starts when an agent slot frees (cap of 4 agents).
- **Hash scope.** 8 evidence-hashed modules changed. FLUX.2 private HTTP, Gemini reference smoke, Images Edit served and Qwen-Image 2.1 evidence must be requalified or rebound at the R3 batch merge.
- **Follow-up task (not yet opened).** The existing curator `/knowledge-v1/bundles` routes serialize set-valued fields in hash-seed order. Digests are unaffected; the bytes are not canonical across processes.

## R3-P attempt 1 stopped at calibration (2026-10-07, PM)

- **Committed.** Opus 5.5 attempt 1 is committed on `r3-bounded-drift-20261006` as `8926998`, including the pre-mortem file that its test reads. It contains the bounded-drift check, its settings and gate wiring, the calibration tooling and N057.
- **Not adopted.** No profile selects `bounded_drift`, and no thresholds were adopted.
- **Calibration run 2.** The local (35/35 and 23/23) and global (20/20 and 20/20) checks separate. Seam detection found 13 of 15 defects. No protected recolour test was visible enough to count.
- **PM decision pending user review: N057 option 1.**
  - Run one more pre-registered calibration attempt, with a stronger seam check and a visible protected recolour, as R3-P attempt 2 (Opus 5.5, tier 3).
  - No learned metric is added.
  - This is reversible: no profile changes until a run separates.
  - Attempt 2 starts when an agent slot frees.
- **Further PM decisions pending user review:**
  - **NumPy.** It is not in the runtime manifest. Phase A stays blocked until the user approves adding it; until then `bounded_drift` fails closed.
  - **Semantic mode.** Semantic mode now caps at NEEDS_REVIEW (triage 8). The target mode for the 7 example profiles and 2 evaluation case files that use semantic is decided in phase A.
  - **WP8 harness.** `wp8_evaluation.py:990-995` requires a composite, which blocks a Qwen `native_only` rerun. It is fixed in phase A.
  - **Deployment mode.** Whether the deployment mode should be a floor for the request mode is not reachable today. It is recorded as an R3 residual.
- **Note numbers.** N057 (bounded drift), N058 and N059 (retrieval) do not collide across branches.

## R3-A1 attempt 1 handed off (2026-10-07, PM)

- **Commits.** Opus 5.5 attempt 1 is committed on the `r3-auto-retrieval` branch as `a159acb`. N059 has its own commit, `4a78bf5`.
- **Change.** A deterministic reference-aware prompt compiler with Qwen indexed, FLUX compact v2, Gemini "IMAGE n OF T" and SDXL listener adapters. Qwen evidence moves to v7, and the FLUX reference projection to v2.
- **Checks (CPU only):**
  - static checks clean;
  - 172 compiler tests;
  - delta batches: 8,109 + 1,377 + 48 passed;
  - 10 of 10 mutants killed.
  - The 17 `ProjectPathError` failures come only from the worktree having no `.venv`; they fail identically at `b442c24`.
- **Review.** It touches evidence binding, so it is reviewed to the high-risk standard by one fresh opus-qa-high reviewer (Claude-only mode, single reviewer). The review has started.
- **PM check of the cleanup report.** The agent deleted 16 tokenizer and processor copies under `models/editors` inside its worktree. The worktree `models/` is a plain directory holding only `README.md`, not a junction. The canonical `models/editors` artifacts are intact.
- **Open items:**
  - P1-P10 are PM decisions pending user review (see the task file).
  - At the R3 merge, all Qwen evidence must be requalified as v7 and all FLUX reference evidence as v2.
  - The user's ignored local file `configs/evaluation/wp8-flux2-reference.local.yaml` needs the v2 projection (P10).

## R3-A2 attempt 1 returned; attempt 2 started (2026-10-07, PM)

- **Reviews.** Both reviewers returned attempt 1 (RETURN). The shared P1: rights and transfer-policy records are used from the index snapshot, not the current store. A curator who revokes the cloud right still has the reference reach a cloud editor until the index is rebuilt. The same gap exists in the curator `/bundles` freeze, which uses the same helper.
- **Triage.** T1-T7, recorded in the A2 task file as commit `b941157`:
  - T1: the P1 above.
  - T2: a P2, script classification that refuses valid Japanese and Latin keywords.
  - T3-T7: P3s on invisible characters, the query cap, non-finite cosine, a test gap, and the deadline and lifecycle.
- **PM decisions pending user review:**
  - **D2:** the idempotency key includes the destination, and replaying an expired bundle returns 410.
  - **D7:** byte and pixel limits drop only that candidate, while integrity faults fail the request with 409.
  - **Facets and applicability:** revisions stay tolerated (residual T1-r).
- **Attempt 2.** Opus 5.5, tier 3, attempt 2 of 4, is running.

## R3-A1 accepted with residuals (2026-10-07, PM)

- **Review.** One fresh opus-qa-high reviewer gave ACCEPT WITH RESIDUALS: no P0-P2, six P3s. The triage is in the A1 task file at commit `6be0760` on `r3-auto-retrieval`.
- **Fixes at integration:**
  - F2: a coordinator test for `editor_prompt`.
  - F4: a separate reason code for compiler refusals.
  - F2 and F4 together get one fresh reviewer.
  - The PM fixes the F3 wording and the F6 literal rows.
- **Residuals.** F1 and F1b: the plan-text index guard is a denylist. They are revisited with A3, and raised in severity if plan text can arrive unreviewed.
- **Operator action at the R3 merge (F5).** Twelve ignored local Qwen profiles `configs/evaluation/*.local.yaml` still use `edit_instruction_v06`; they must be updated or they refuse to load.

## R3-P attempt 2: synthetic separation, held-out failure; BLOCKED on the user (2026-10-07, PM)

- **Attempt 2.** Opus 5.5 attempt 2 is committed on `r3-bounded-drift-20261006`. It adds:
  - a CIEDE2000 seam tone term (`seam_tone_step`, report schema `bounded-drift-v2`);
  - a visible protected recolour, YIQ Q+16 tint with ΔE00 of at least 5 including neutrals;
  - dual seam geometries.
- **Run 3 separated on every scope:**
  - local 35/35 and 23/23;
  - global 20/20 and 20/20;
  - protected 9/9;
  - seam 30/30 and 18/18.
- **Held-out WP8 evaluation (run once).** The thresholds `2dcad4b8…` were frozen before any held-out candidate was opened. Only 4 of 16 labels agree: all 4 bads were refused, and all 12 goods were refused too (fail-closed).
  - Qwen native raws are displaced by 2 px.
  - Accepted FLUX composites show tone steps of 15.6-22.1.
  - Real global relights reach edge SSIM of only 0.51-0.80.
  - Noise floor: Qwen 0/5, FLUX 4/10, SDXL 5/9.
  - The synthetic known-goods do not model real editor output. No thresholds were adopted, and no profile selects `bounded_drift`.
- **State: BLOCKED, needs the user's choice among the N057 options.**
  - **(1) Real-data calibration per route.** The PM diagnoses the Qwen 2 px displacement first (CPU only). The user then labels a real set per route, and the sets are pre-registered.
  - **(2) Keep `pixel_exact`.** The seam check becomes only a review signal on composite routes.
  - **(3) A learned metric.**
- **PM interim while the user is away.** Current behaviour is unchanged: the deployed routes keep their existing preservation modes. The bounded-drift code stays unselected on its branch. Decision 154 (FLUX and Qwen `native_only`) is not applied without a validated check. The thresholds `2dcad4b8…` must never be re-evaluated on the held-out set, which is no longer unseen.

## CI fix 3 integrated and pushed (2026-10-07, PM)

- **Change (test-only).** `r2-ci-fix3-20261007` was merged into main as `9667122`. It contains Sonnet 5.5's `ed132b6` and the PM review fix `3f5feb3`. The B3 harness holds every wall-clock bound at a guard of 30-120 s and lowers only the bound under test.
- **Teardown latency.** The bound is half the blocked request's duration.
- **Review.** One fresh sonnet-qa-high reviewer returned F1 (P2): the latency tests no longer caught a launcher that waits behind the blocked request. The PM fixed F1, R1, R2 and R7. The reviewer then accepted the delta: mutants A, B and D were killed, each with an unchanged control.
- **Local checks:**
  - both B3 modules: 410 passed, 2 skipped (idle, `-n 2`);
  - the implementer's 24-burner comparison: base 4-5 failures per run, fixed 68/68 in 3 runs;
  - CI-scoped flake8, ruff check and ruff format: clean;
  - mypy: 172 files clean.
- **CI.** Push, then one `workflow_dispatch` run (Windows plus Ubuntu). Decision 115's 60-minute limit is unchanged. Options A, B and C, recorded earlier, are pending user review.

## R3-A2 accepted with residuals (2026-10-07, PM)

- **Attempt 2.** Opus 5.5 attempt 2 is committed on `r3-retrieval-a2` as `26e06b5`.
  - It fixes T1-T7, D2 and D7 by class.
  - One shared `_authorization_current` now gates the auto freeze, the curator `/bundles` freeze and the blob route.
  - Script families come from the Unicode Script and Script_Extensions properties, through a committed table generated by a script. Nothing under `src/` depends on `regex` at runtime.
- **Re-review.** Both delta re-reviewers passed it with no P0-P2. The triage is commit `6c22e84`.
- **Fixes at integration (one fresh reviewer):**
  - a tracked test for an open conflict on rights or transfer records, at both freezes;
  - folding the U+115F and U+1160 Hangul fillers.
- **A3 acceptance criterion.** Orchestration must refuse to send a local bundle's blobs to a cloud editor.
- **Residuals:**
  - T1-r: applicability, publisher, source and provenance are not rechecked.
  - T1-b: assertions and conflicts are not rechecked on the blob route; bounded by `max_age_seconds`.
  - Metadata stays readable after a revoke; the blob bytes are refused.
  - A stale record blocks the whole freeze.
  - Shared blobs are judged by the first entry.
  - A crash can leave an orphan bundle file.
  - "5µm" and Latin plus CJK are refused.
- **PM decisions pending user review:** D2, D7, and the T1-r tolerance for facet and applicability revisions.

## R3-A3 started (2026-10-07, PM)

- **Base.** Worktree `.tmp/worktrees/r3-a3`, branch `r3-a3-20261007`. Commit `ebce2bb` merges A2 (`6c22e84`), A1 (`6be0760`) and main (`b224098`); the merge was clean. On the merged base, the PM ran the hash-scope, compiler, auto-bundle and config tests: 515 passed. The brief is `6eb159b`.
- **Attempt 1.** Opus 5.5 attempt 1 (opus-implementer-high, tier 3) is running.
- **PM decisions pending user review, recorded in the brief:**
  - `correction.references.mode: off` in every tracked profile until the A4 calibration and A5 qualification.
  - A knowledge outage or integrity failure never blocks text-only correction. The affected keywords are recorded as `retrieval_unavailable`, and the job result is capped at NEEDS_REVIEW.
  - In automatic mode, reference clauses come only from compiler templates and curator-approved display names. Plan text that names an image refuses that keyword's reference edit. This closes A1 residuals F1 and F1b on the automatic path.
- **Near miss (no damage).** A chained PowerShell command continued after a failed `git worktree add` and ran `git merge --no-commit` in the main checkout. The PM aborted it at once: no commit was made, and main was clean at `b224098`. From now on, every chained worktree command checks `$LASTEXITCODE` and the current directory before any git write.

## CI run 37528867756 (`94cdafb`, Windows plus Ubuntu): Windows green, Ubuntu timed out again (2026-10-07, PM)

- **Windows: success.** 12,878 passed and 57 skipped in 52 min 28 s. The serial lifecycle step passed 628, with 18 skipped. Lint, mypy and every other step passed. The CI fix 3 flake class did not recur.
- **Ubuntu: cancelled at the 60-minute job limit.**
  - The run was at 97 % when the test step was cancelled, with 0 failures and 0 errors reported up to then. The `serial_lifecycle` step and the 85 % coverage gate did not run.
  - This is the second consecutive Ubuntu timeout at 97 % (runs 37489438993 and 37528867756). Run 37446467035 finished in 36.5 min on a faster runner.
  - No single test dominates: the slowest Ubuntu tests take 30-64 s each, out of about 13,000. The cause is the 2-core private runner's speed plus coverage tracing, which runs on Ubuntu only (decision 118).
- **Blocked on the user (decision 115 keeps 60 minutes).** The PM did not raise the limit and does not redispatch, so no quota is spent on a likely repeat. The options are unchanged:
  - **(A)** raise only the Ubuntu job limit, for example to 75-90 minutes. **This is the PM recommendation.**
  - **(B)** keep 60 minutes and retry (about 100 billed minutes each, with no guarantee).
  - **(C)** trim the slowest Hypothesis and copied-source tests. Even then, the estimated wall-clock gain is only 2-4 minutes, which is not enough on its own.
- **Waiting on a green run:** P8, the R2 final report and the R2 artifact.



## Moved from live STATUS on 2026-10-07 20:20 (superseded resume points)

## RESUME POINT (2026-10-07, PM stopped: Claude usage limit)

- **R3-A3.** Attempt 1 is committed on `r3-a3-20261007` (see `git log`): 8 new modules, `mode: off` everywhere, 1235 delta tests passed, lint and mypy clean, 8 of 12 mutants killed and 4 explained as unkillable.
- **Next for A3.** Two fresh reviewers at least as strong as Opus 5.5 (high-risk). Then PM triage of decisions D1-D20 (pending user review).
- **Pre-existing finding from A3, needs an owner (likely the A1 profile follow-up).** At `ebce2bb`, `configs/external-sglang-qwen-image-2-1.example.yaml` fails to load with "Qwen Images Edit route requires its explicit prompt contract".
- **Waiting on the user:**
  - CI timeout options A, B or C (decision 115);
  - R3-P N057 option 1, 2 or 3;
  - the NumPy runtime manifest;
  - all logged PM decisions.
- **Local main commits not pushed.** Pushing triggers an Ubuntu run that times out.
- **Integration fixes still to do:**
  - A1: F2, F4, the F3 wording and the F6 literal rows.
  - A2: the RR1-1 test and the RR2-F1 Hangul fillers.
- **After a green CI:** P8 (Fable), the R2 final report, the artifact, and the R3 batch merge plus requalification.
- **Running agents:** none.


## PM resume point (2026-10-07, usage limit reached)

- **R2.** CI is closed: Windows green in run 37551919831, Ubuntu green in run 37556172005 attempt 2. The docs-only merge is pushed (`ffb759b`).
  - **Running:** the P8 audit, Fable 5.1 via `opus-qa-high` with the model overridden to fable, in worktree `.tmp/worktrees/r2-p8-audit`.
  - **Next:** save its report as `tasks/R2_P8_FABLE_AUDIT_REPORT.md`, triage it, then the R2 artifact (load artifact-design first), then the final Vietnamese report.
- **R3-E2 attempt 1 done:** `339e4a7` on `r3-embedding-gemma2-20261007`, with all acceptance criteria met.
  - **Next:** two fresh opus-qa-high reviewers, because the work is high-risk. Then E3, the GPU comparison from `.venv-embedding-gemma2` with `PYTHONPATH` set to the branch `src`. Then the A2 digest v2 task, using the `/v1/service-info` 0.2 fields listed in the E2 task file.
  - **At the R3 merge:** add the 11 new embedding keys to the 120 ignored `configs/evaluation/*.local.yaml` files, and do not stage `.venv-embedding-gemma2/` on `main`.
- **Running:**
  - A3 attempt 2 (Opus, worktree `r3-a3`; the decision 162b ADD flag was sent);
  - R3-STORE-1 (Opus, worktree `r3-store-race`).
- **Waiting for the user:** R3-P labels in `.tmp/r3p-labels/index.html`.
- **Deferred cleanup:** about 23 merged R2 worktrees (about 2.6 GB). Some hold sandbox-locked directories, which need the user's elevated takeown (decision 117). `wp8h` holds `runs/`. Archive the cited reports first.
- **Resume-point addendum: R3-STORE-1 attempt 1 is done.** It is `7225d4d` on `r3-store-publish-race-20261007`.
  - The new `publish_no_clobber` helper (`os.link` on Linux, `os.rename` on Windows) is used in `add_artifact`. The audit writer, a sibling with the same race, was fixed too.
  - 11 of 11 mutants were killed. Five scope digests change.
  - **Next:** two fresh high-risk reviewers. At the R3 merge, resolve the overlaps with `r3-a3`, `r3-depth` and `r3-semantic` (residual R4), and decide residual R1 (the `model_artifacts` marker lock).

## PM update (2026-10-07, afternoon): platform split while Claude is at about 6% until 21:00

- User report: Claude weekly quota at about 6% (resets 21:00 Asia/Ho_Chi_Minh); Codex quota reset, so the "Claude only" substitutions of 2026-10-06 end and the default "With Codex" mode returns. The user asked for fuller use of Codex and Gemini.
- PM decision pending user review (P-163a): Claude-scarce rules of decision 135 apply until 21:00. Claude is reserved for the PM; Codex and Gemini implement and review.
- The 12:20 rate-limit interruptions of A3 attempt 2 (Opus) and P8 (Fable) do not count as failed attempts.
- Launched:
  - Gemini 3.8 Flash high (agy-runner chain, sequential): A2 digest v2 pre-mortem, then E2 attempt 1 review, then STORE-1 attempt 1 review.
  - GPT-6.1 Sol: E2 attempt 1 review (task-muy1dd8a-kpdrpj); STORE-1 attempt 1 review (task-muy1deiw-gikr7n).
  - GPT-6 Astra: A3 attempt 2, continuing the interrupted Opus draft (task-muy1dflr-63y0xy). PM decision pending user review (P-163b): this follows the C2R precedent of decision 135 (next Codex rung instead of Opus).
- Next, as slots free up: Sol implements A2 digest v2 from the pre-mortem; Sol implements the R3-P N3 ingestion checks (needed before scoring, independent of the labels); Gemini reviews the non-high-risk deltas.
- Waiting for the user: P8 auditor (Fable after 21:00 per decision 152, or Astra now); R3-P labels; the three earlier R3-P questions.
- After 21:00: Opus final-candidate reviews only, and P8 if the user keeps Fable.

## Archived 2026-10-08 21:00: superseded "Current state" block (verbatim)

## Current state (2026-10-08 00:40)

- **Plan phase:** R2 code and CI are closed (Windows run 37551919831, Ubuntu run 37556172005). R2-P8FIX is accepted on its branch and merges with the R3 batch (entry "R2 close-out 2026-10-08" below); R2 closes when the final report and artifact are done. R3 work runs on worktree branches and merges as one R3 batch after every branch is reviewed (decisions 146, 161d). Code pushes are held to that batch; docs-only pushes are allowed. Main = docs condense (release 0.22, decision 165 token economy).
- **Mode:** "With Codex" (decision 163). Claude-scarce (decision 135) until the 21:00 Claude reset. User away since about 19:50: conservative choices are logged as "PM decision pending user review". No Codex fast mode (user, 2026-10-07).
- **Branches and state:**

| Branch (worktree) | Task | State |
|---|---|---|
| `r2-p8fix-20261007` (r2-p8fix) | P8 audit F1/F2 fixes | accepted `4bc3f0e` (attempt 5 Gemini, Sol, Opus READY; PM F1 fix Gemini READY); merges in the R3 batch (stales 8 served routes) |
| `r3-a3-20261007` (r3-a3) | A3 orchestration, high-risk | attempt 2 `7921bc6`: Gemini READY, Sol FAIL (P1 revoked prepared refs stay executable, P2 expiry cleanup off without references block); attempt 3 Astra running |
| `r3-store-publish-race-20261007` | STORE-1 | accepted `0dea745` (residuals STORE-P3-1 staging leak, STORE-P3-2 stale handoff hashes, R1 marker lock) |
| `r3-embedding-gemma2-20261007` | E2 | Gemini READY, Sol FAIL (P2 role-header capability not bound to probe evidence, P3 builder identity); attempt 2 Opus after 21:00 |
| `r3-a2-digest-v2-20261007` | A2 digest v2 (A2+E2 merge `95d2961`, DV2 `597bec4`) | Sol review READY; Gemini review queued |
| `r3-bounded-drift-20261006` | R3-P label page v3 | Accepted (Sol + Gemini); user labels returned 2026-10-07 (`.tmp/r3p-labels-v3/returned/labels-filled-preservation-v3-20261007.csv`, the 36 N4 rows) |
| `r3-qwen-condition-size-20261007` | QCS (decision 164) | Sol phase 1 research/design running; then Gemini pre-mortem, Sol implementation, one-image A/B GPU run, user review |
| `test-fixture-cleanup-20261007` | `project_tmp` fixture cleanup (root cause of the 5.5 GB `.tmp/tests`) | Gemini attempt 2 queued; then a Sol review |
| `r3-retrieval-a2`, `r3-auto-retrieval`, `r3-weellm-bump-20261006` | A2, A1, WeeLLM bump | accepted with residuals / phase 1 done; merge in the R3 batch |

- **User decisions 2026-10-07 (provenance in DECISIONS_INDEX):** 163 P8 by Astra, A3 to Astra, label CSV = overall-quality evidence only (sha256 a0a82fbb…, 18 good/9 bad/9 unsure), relabel after the page fix, `requirements.lock` unchanged, docs condense with a cross-family review, npm and gemma pip caches deleted, never delete Codex app data; 164 Qwen condition size configurable (default unchanged), one-image A/B; 165 token economy.
- **P8 audit (Astra) triage:** F1 (3600 s envelope bound) and F2 (operator child not stopped) go to R2-P8FIX; F3 (report says 3 Gemini calls, records show 25 WP9 + 3 D2 = 28) is a PM wording fix in the R2 final report.
- **Next:** after 21:00 Opus E2 attempt 2 and Opus final-candidate reviews; then E3 GPU comparison, A3 synthesis on/off measurement, R3 batch merge (expect STATUS/PROJECT_CONTEXT conflicts with `r3-a3`), GPU requalification, push and CI. Codex CLI 0.160.1 update when no Codex job runs; agy `C:\Tools` copy needs the user's admin rerun of setup.ps1.
- **Residuals carried into R3:**
  - A1: F1/F1b plan-text index guard is a denylist; F5 twelve ignored local Qwen profiles still use `edit_instruction_v06`; F2/F4/F3/F6 integration fixes pending.
  - A2: T1-r, T1-b, metadata readable after revoke, stale record blocks the freeze, shared blobs judged by the first entry, orphan bundle file after crash, "5um" and Latin plus CJK refused; RR1-1 test and RR2-F1 Hangul fillers pending.
  - STORE-1 overlaps `r3-a3`, `r3-depth`, `r3-semantic` (R4); CI-fix-4 P3 (`test_b3_cluster_smoke.py:1625-1630`).
  - `configs/external-sglang-qwen-image-2-1.example.yaml` fails to load (explicit prompt contract required); owner: A1 profile follow-up.
  - R2 residuals are in the archive.
- **Operator actions at the R3 merge:** merge `r2-p8fix-20261007` and apply P8 F5 (`*.local.yaml` in `.gitignore`); add the 11 embedding keys to the 120 ignored `configs/evaluation/*.local.yaml`; never stage `.venv-embedding-gemma2/`; requalify Qwen evidence as v7 and FLUX reference evidence as v2; add `triton` and `triton-windows` to `SERVED_RUNTIME_DISTRIBUTIONS` and requalify SDXL concurrency and every served Images Edit route.
- **Cleanup:** `.tmp/tests` purge done (about 5.5 GB); C: npm cache 3.34 GB and gemma pip cache 2.00 GB deleted. Deferred: about 23 merged R2 worktrees (about 6 GB with R2 worktrees) after R2 closes; Codex-sandbox-owned pytest dirs need the user's elevated takeown (decision 117).


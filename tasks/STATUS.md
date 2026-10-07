# Implementation Status

Live status. Closed history is archived verbatim (documentation release 0.22, 2026-10-07):
[archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md) (everything up to the R2 requalification close, including every numbered user decision 1-157 and the R2 task chronicle) and [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md) (R2 close and R3 start, 2026-10-06 to 2026-10-07 midday). Decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Live snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Append new entries below the "Current state" block, newest last.

## Current state (2026-10-07 evening; condensed summary, details in the sections below and in the archives)

- **Plan phase:** R2 is closed. CI is green (Windows run 37551919831; Ubuntu run 37556172005 attempt 2). R3 work runs on worktree branches and merges as one R3 batch after R2 closes and every branch is reviewed (decisions 146, 161d). Main is at `450e2b3` plus this docs branch. Code pushes stay held to the R3 batch; docs-only pushes are allowed.
- **Mode (decision 163, 2026-10-07):** "With Codex" mode is back (Codex quota reset). Claude-scarce rules (decision 135) apply until the Claude reset at 21:00 Asia/Ho_Chi_Minh; Claude is reserved for the PM, Opus only for final high-risk candidates.
- **Open R3 branches and owners:**
  - `r3-a3-20261007` (A3 orchestration, high-risk): attempt 2 by Astra, continuing the interrupted Opus draft (PM decision pending user review P-163b); includes decision 161e (purge reference bytes) and 162b (ADD synthesis behind a flag, default false).
  - `r3-store-publish-race-20261007` (R3-STORE-1, `7225d4d`): attempt 1 done, 11/11 mutants killed; two fresh reviews running (Sol, Gemini).
  - `r3-embedding-gemma2-20261007` (E1 done, E2 attempt 1 `339e4a7`): reviews running (Sol, Gemini); then E3 (GPU comparison from `.venv-embedding-gemma2`), then A2 digest v2.
  - `r3-bounded-drift-20261006` (R3-P attempt 3, `409492c`, label fix `2811e7a`): waits for the user's relabelling (see below).
  - `r3-retrieval-a2` (A2 accepted with residuals, `26e06b5`/`6c22e84`; digest v2 reopened by decision 162c), `r3-auto-retrieval` (A1 accepted with residuals, `6be0760`), `r3-weellm-bump-20261006` (phase 1 `3bded69`; phase 2 install plus GPU requalification must run together with the merge).
  - `docs-condense-20261007` (this documentation condense, Sonnet 5.5, cross-family equivalence review pending).
- **Pending reviews and tasks:** E2 attempt 1 (Sol + Gemini); STORE-1 attempt 1 (Sol + Gemini); A3 attempt 2 (two fresh reviewers after Astra); A2 digest v2 (Gemini pre-mortem, then Sol implementation, high-risk, two reviewers); R3-P N3 ingestion checks (Sol) before scoring; R2 P8 audit by Astra (decision 163, replaces Fable); R2 final report and artifact after P8; docs-condense equivalence review (another model family).
- **Pending user items:** (1) R3-P relabelling: the labels the user gave were overall quality, not preservation outside the mask, so the label page `.tmp/r3p-labels/index.html` is being fixed and the user relabels (decision 163); (2) R3-P questions (a) Qwen condition size versus output size and (b) pre-registered test bar (at least 7 of 10 labelled-good items per route) remain PM-default pending; (c) `requirements.lock` stays unchanged (decision 163). All earlier "PM decision pending user review" items up to 2026-10-07 were approved (decision 159d); new ones since are marked in the sections below (P-163a, P-163b, E1 open questions, A3 triage).
- **Residuals carried into R3 (from archived sections, still open):**
  - A1: F1/F1b plan-text index guard is a denylist (revisit with A3); F5 twelve ignored local Qwen profiles `configs/evaluation/*.local.yaml` still use `edit_instruction_v06` and must be updated at the R3 merge; F2/F4/F3/F6 integration fixes (coordinator test, reason code, wording, literal rows) not yet applied.
  - A2: T1-r (applicability, publisher, source, provenance not rechecked), T1-b (assertions and conflicts not rechecked on the blob route, bounded by `max_age_seconds`), metadata readable after revoke, stale record blocks the whole freeze, shared blobs judged by the first entry, orphan bundle file after crash, "5um" and Latin plus CJK refused; integration fixes RR1-1 test and RR2-F1 Hangul fillers not yet applied.
  - R3-STORE-1 merge overlaps with `r3-a3`, `r3-depth`, `r3-semantic` (residual R4); residual R1 (the `model_artifacts` marker lock); CI-fix-4 P3 (`finally` block at `test_b3_cluster_smoke.py:1625-1630` skips stopping the child when `close()` raises).
  - Config example `configs/external-sglang-qwen-image-2-1.example.yaml` fails to load (explicit prompt contract required); needs an owner (likely the A1 profile follow-up).
  - R2 residuals (hypernym/synonym negation 138b, visual-count truth, permanent placement job-graph retention, inherited typing debt, B3 not qualified on one GPU) are recorded in the archive.
- **Operator actions at the R3 merge:** add the 11 embedding keys to the 120 ignored `configs/evaluation/*.local.yaml` files; do not stage `.venv-embedding-gemma2/` on `main`; at the R3 merge all Qwen evidence requalifies as v7 and all FLUX reference evidence as v2; before the GPU batch add `triton` and `triton-windows` to `SERVED_RUNTIME_DISTRIBUTIONS` and requalify SDXL service concurrency and every served Images Edit route.
- **Deferred cleanup:** about 23 merged R2 worktrees (about 2.6 GB); some hold sandbox-locked directories that need the user's elevated takeown (decision 117); `wp8h` holds `runs/`; archive cited reports first. Never delete Codex app data (`~/.codex`, codex-runtimes). The `C:` npm download cache and the gemma pip cache were cleared (decision 163).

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

## User decision 159 (2026-10-07)

The user returned and answered the pending questions:

- **159a, CI.** Raise only the Ubuntu job limit to 90 minutes; Windows keeps 60. This supersedes decision 115 for Ubuntu. `cpu-ci.yml` now uses `timeout-minutes: ${{ matrix.os == 'ubuntu-24.04' && 90 || 60 }}`.
- **159b, R3-P.** N057 option 1: real-data calibration per route.
  - First, the PM diagnoses the Qwen 2 px displacement on the stored raws (CPU only).
  - Then the user labels a small real set per route, and the sets are pre-registered before any run.
- **159c, NumPy.** Add NumPy to the runtime manifest, pinned to the version already in `.venv`. Nothing is installed. This is done on the R3-P branch before phase A.
- **159d, PM decisions.** Every PM decision logged as "pending user review" is approved, including:
  - A2 D2 and D7;
  - the A3 brief decisions (`mode: off`, outage capped at NEEDS_REVIEW, the prompt-safety allowlist);
  - A1 P1-P10;
  - R3-P option 1;
  - CI fix 3;
  - the earlier R2 items.

  The A3 implementer's D1-D20 are still under review; the PM triages them with the A3 reviews.
- **Next.** Push `main` with the workflow change and dispatch CI once. In parallel:
  - two opus-qa-high reviewers are reviewing A3 attempt 1 (`8cfd721`);
  - a CPU diagnosis of the Qwen displacement runs for R3-P.

## User decision 160 (2026-10-07): EmbeddingGemma 2 as a second embedding backend

- **Request.** Integrate `google/embeddinggemma-2` into the embedding service branch, with an OpenAI-compatible wire that behaves like SGLang and vLLM, then compare it with the existing Qwen embedding. The model is 740M, Apache-2.0, not gated, and produces a shared 768d MRL space for text, image, video and audio. It runs in bf16 or fp32 only; fp16 gives NaN. It needs `transformers` 5.18.0.dev0 and `sentence-transformers`, while `.venv` has 5.17.0 and no sentence-transformers.
- **Answers:**
  - **160a, environment.** A separate project-local venv for the embedding service (`.venv-embedding-gemma2`). The main `.venv` is untouched. Versions are pinned, and caches and temp stay in the project.
  - **160b, download.** Download `google/embeddinggemma-2` (about 1.5 GB) into `models/embeddings/`, pinned to a revision and hash-verified.
  - **160c, modalities.** Text and image only; the audio encoder is not loaded. Video and audio return an explicit `unsupported`.
  - **160d, rollout.** A selectable backend; `Qwen/Qwen3-Embedding-0.6B` stays the default. The comparison measures:
    - text→text retrieval on the labelled synthetic knowledge set (recall@k, MRR, score separation for the threshold);
    - text→image retrieval (Gemma only);
    - latency and VRAM on the 8 GB GPU.

    The user decides on any default switch after reading the report.
- **Plan:**
  - **E1.** Research note N060 (Sonnet 5.5): the model, the transformers and sentence-transformers versions, the vLLM and SGLang multimodal `/v1/embeddings` wire format, and the fit with our server.
  - **E2.** Backend plus venv implementation, with review.
  - **E3.** The live comparison on the GPU.
  - The work runs on a new worktree branch, `r3-embedding-gemma2-20261007`, merged in the R3 batch.

## User decision 161 (2026-10-07): answers before the user left

The user is away again. They answered five questions before leaving:

- **161a, R3-P labels.** R3-P waits for the user's own labels; the PM never labels. The labelling package is prepared by R3-P attempt 3.
- **161b, transformers 5.18.** If `transformers` 5.18 is not on PyPI, it may be installed from a pinned Git commit, into `.venv-embedding-gemma2` only.
- **161c, GPU while away.** Two GPU batches are allowed, one heavy model at a time with about 5 min cool-down:
  - the EmbeddingGemma 2 versus Qwen embedding comparison (E3);
  - the R3 requalification batch, which covers WeeLLM `f9330d1` plus the triton-windows install (decision 158) and the requalification of FLUX, Qwen, SDXL and the served routes.
- **161d, R3 merge.** The R3 batch may be merged into `main`, pushed and run through CI while the user is away, but only after R2 is closed and every branch is reviewed. No force-push. If CI fails, the PM fixes or reverts on `main` before any other push.
- **161e, A3 reference-image retention (A3 review 2, N5).** Purge the bytes of automatic reference images from the correction job store when the job ends or the image's rights expire or are revoked, whichever comes first. Keep the hash, the record id and the metadata as evidence. A reload after a purge fails closed and never reuses the purged image.

## R3-A3 attempt 1: PM triage of both reviews

Review 1 returned the attempt (RETURN) and review 2 failed it (FAIL). The files are `tasks/R3_A3_REVIEW_1.md` and `tasks/R3_A3_REVIEW_2.md` on `r3-a3-20261007`. The merged and deduplicated list is below.

| Id | Sev | Source | Class | Decision |
|---|---|---|---|---|
| T1 | P2 | R1-F1 | AC7: limit L1 (no plan synthesis) means a present-wrong `mismatch` never becomes an edit. | Fix. Decision 156 says the default `on_vlm_mismatch` edits when the VLM judges a mismatch, so L1 is not an accepted scope cut. |
| T2 | P2 | R1-F2 | AC2: limit L2 (`facets=()`) means a wrong record above the threshold is audited only against itself. | Fix. Decision 157 rejects a stated contradiction, so stated facets must flow into the request, the audit and the identity judgement. |
| T3 | P3 | R2-F1, R1-F4 | Image naming in editor-bound text is detected by a denylist. | Fix as a class. The PM rates it P3 because of the A1 precedent (F1/F1b) and because the identity judgement caps a wrong edit at NEEDS_REVIEW. |
| T4 | P3 | R1-F3 | Negation cues in languages outside the lexicon still yield keywords. | Fix as a class. |
| T5 | P3 | R2-F2 | Cancellation waits for the whole read timeout. | Fix. |
| T6 | P3 | R2-F3, R1-F5 | The D17 wiring is untested, and a schema 0.6 curator `reference_bundle` does not count as explicit. | Fix. |
| T7 | P3 | R1-F6 | No test forges a keyword bound to a REMOVE edit. | Fix. |
| T8 | P3 | R1-F7 | The off-mode tests compare head with head, not with base bytes. | Fix. |
| T9 | P3 | R2-F4 | Audit and identity replies are stored as digests only. | Fix: keep the raw replies as job artifacts. |
| T10 | P3 | R2-F5 | Port 0 is accepted, and one literal class differs between the table and the code. | Fix. |
| T11 | - | R2-N5 | Reference image retention. | Implement decision 161e. |
| W1 | wording | R1, R2 | The D7, D8 and L4 claims are false. | Correct them in the task file. |

**PM decision pending user review (A3-T1/T2 scope).** Attempt 2 synthesizes a REPLACE or ATTRIBUTE edit for a present-wrong `mismatch`, through the same gate and permission checks as planner edits. An `absent` keyword without a planned ADD reuses the existing reviewed placement path if one applies; otherwise it stays capped at NEEDS_REVIEW and is recorded as a residual. Facets come only from trusted ATTRIBUTE dependents in the ledger.

**Next.** Attempt 2 runs on Opus tier 3 (attempt 2 of 4, `opus-implementer-xhigh`). Two fresh opus-qa-high reviewers then re-review only the delta.

## R3-E1 done, R3-E2 started (2026-10-07)

- **E1.** Research note N060 is committed on `r3-embedding-gemma2-20261007` (`e538fb6`).
  - The model pin is `914f7f89142e33e77833254d9c9b90c3cef7303b`: 14 files, 1,525,808,822 bytes.
  - The first release of `transformers` that ships the model is 5.19.0 on PyPI, so the Git pin that decision 161b allowed is not needed.
  - Neither vLLM v0.31.0 nor SGLang v0.5.21 serves this model, so our server is the only implementation. It adopts vLLM's `messages` grammar with `text` and `image_url` parts, plus `encoding_format: base64`.
- **PM decisions on the N060 open questions (PM decision pending user review):**
  - Our server applies the Gemma prompts by role.
  - E3 is a comparison only; no image index is built.
  - Mixed text plus image input is `unsupported`.
  - Gemma records use `title: none | text:`, plus one titled arm.
  - A2 is not reopened. The auto-bundle path refuses any family other than Qwen until a digest v2 exists, and that work starts only if the user switches the default.
  - The Gemma Prohibited Use Policy acknowledgement is recorded as pending the user's acknowledgement.
  - The Gemma profile gets a larger `max_request_bytes`.
- **Question for the user (not blocking).** Do you acknowledge the Gemma Prohibited Use Policy (https://ai.google.dev/gemma/prohibited_use_policy) for this project's use of EmbeddingGemma 2?
- **E2.** Implementation runs on Opus 5.5 (`opus-implementer-xhigh`, tier 3, attempt 1) under the brief `tasks/R3_E2_EMBEDDINGGEMMA2_TASK.md`. It covers the venv install, the pinned download, hash verification and CPU load checks; there is no GPU work.
## User decision 162 (2026-10-07)

The user returned briefly and answered:

- **162a.** The user acknowledges the Gemma Prohibited Use Policy for this project's use of EmbeddingGemma 2. This closes the E1 license question.
- **162b, A3 absent objects.** Implement and test automatic ADD synthesis for an `absent` keyword before deciding on it.
  - A3 attempt 2 adds it behind a validated flag that every tracked profile keeps `false`. It uses the existing placement logic and caps at NEEDS_REVIEW when no approved host region exists.
  - Present-wrong REPLACE or ATTRIBUTE synthesis gets its own flag.
  - A5 or a live evaluation compares ADD synthesis on and off, and then the user decides.
- **162c, A2 digest v2 now.** Reopen A2 for the threshold-set digest v2: the N060 section 7 fields (query and document prompt hashes, template id, family, dtype, max length, modality) and a version bump.
  - E2 exposes these values in `/v1/service-info` and implements no A2 refusal.
  - The A2 digest v2 task (high-risk, Opus tier 3, two reviewers) starts after the E2 handoff fixes the field names.
  - A Gemma index still needs its own threshold calibration.

## R3-P attempt 3 done (2026-10-07)

- **Commit.** `409492c` on `r3-bounded-drift-20261006`. It contains:
  - the CPU diagnosis of the Qwen displacement;
  - the NumPy pin, moved into `requirements.txt` (decision 159c);
  - a labelling package of 36 items with its pre-registration.
- **One fresh opus-qa-high reviewer** is reviewing the delta.
- **For the user: labelling (decision 161a).**
  - Open `.tmp/r3p-labels/index.html`. Mark each item good, bad or unsure, judging only the preservation outside the white mask; for the 3 global items, ignore the lighting change.
  - Export `labels-filled.csv` and give it to the PM.
  - All 36 items are calibration-only. There are only 5 Qwen items and 3 global items, so a balanced test split needs a new GPU batch.
- **Qwen displacement.**
  - The raws shift left by 0.4-3.3 px and are scaled by 0.998-0.999. FLUX and SDXL raws show no shift.
  - Removing the shift lowers the far-field change by only about 30%, so Qwen also regenerates texture away from the edit.
  - The only cause on the adapter side is that the condition size (1248x832) differs from the output size (1536x1024).
- **Questions for the user (not blocking; PM decision pending user review):**
  - (a) Should the Qwen condition size match the output size, or should a mismatch be refused? This means about 1.5 times the condition tokens at 1536x1024 and 4 times at 2048 px. It changes the evidence-hashed `qwen21_editor.py` and needs a GPU requalification. **PM default:** no change until the user decides.
  - (b) Is the pre-registered test bar right: at least 7 of 10 labelled-good items pass per route? **PM default:** pending.
  - (c) `requirements.lock` is a historical snapshot, so it is not hand-edited. **PM default:** leave it unchanged.

## CI run 37551919831 and CI fix 4; R3-P review 3 (2026-10-07)

- **CI 37551919831** (dispatch on `d3d361d`): **Windows green** (28m43s). **Ubuntu failed** on one serial_lifecycle test.
  - Main pass: 12754 passed, 181 skipped; coverage 88.35%.
  - The failing test is `test_b3_cluster_smoke.py::test_native_owned_process_reaped_without_foreign_signals[linux]`. It read an empty marker file: the child's `write_text` creates the file before writing it, and the test waited only for the file to exist.
- **CI fix 4** (`4509d00`, local, not pushed). The test now waits for the marker text. The sibling harness in `test_linux_process_ownership.py::test_linux_caller_death_guardian_reaps_double_fork` now retries the parse, as `_wait_marker` already did. One fresh opus-qa-high reviewer is checking it. After acceptance the PM pushes, and that push runs Ubuntu CI.
- **R3-P review 3 returned the attempt on F1 (P2).** Saved browser labels were keyed only by `item_id`, so a later package could inherit them.
  - The PM fixed it in `cd07505`: labels are bound to the package (the CSV sha256) and to each output digest, and the export carries a `package_id` column. The PM also fixed F2-F4: the wording, the literal classes and the escape test.
  - The package in `.tmp/r3p-labels` was rebuilt. `index.html` is now `af431ab3…`; the CSV and manifest bytes are unchanged.
  - The user has not labelled yet, so the earlier announcement still points to the right file. A delta re-review is running.

- **CI fix 4 accepted** by one fresh opus-qa-high reviewer. The root cause was confirmed by mutants, and the sibling sweep of `tests/` found nothing else.
  - Residual P3, recorded for R3: the `finally` block at `test_b3_cluster_smoke.py:1625-1630` skips stopping the child when `close()` raises.
  - Pushing `main` now, and the push runs Ubuntu CI.

- **R3-P label fix accepted with residuals** after a delta re-review (`2811e7a`). The user can label `.tmp/r3p-labels/index.html`, the package with CSV `f4160565…`.
  - Ingesting the labels must first check the `package_id`, the non-label columns and the image digests (N3).
  - The P3 residuals R2, N1, N2 and N4 are recorded in the task file.
- **R2 close-out docs** run in worktree `r2-closeout-docs-20261007` (Sonnet 5.5, `sonnet-implementer-high`). They finish the report draft and apply the release-claim inventory to the README and docs. P8 (Fable 5.1) follows after Ubuntu CI run 37556172005.

## CI run 37556172005 (push `4dda173`): Ubuntu failed on a second, different intermittent test (2026-10-07)

- **Main pass:** 1 failed, 12753 passed, 181 skipped. Because the main pass failed, the serial_lifecycle step did not run, so CI fix 4 is not yet proven on Linux.
- **Failing test:** `test_support_preview_operator.py::test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton` raised `CorrectionJobStoreError` (`artifact integrity validation failed`) at `correction_jobs.py:1263`.
- **Root cause (PM, reasoned from the code).** `CorrectionJobStore.add_artifact` checks `target.exists()` and then calls `os.replace(staging, target)`, which is not atomic as a pair. Two concurrent writers of the same content-addressed blob can both see it as absent and both replace it. The first writer's post-publish read then finds the second writer's inode, the `samestat` check fails, and the call raises.
  - It fails closed: no wrong bytes are accepted. But the concurrent singleton contract fails intermittently.
  - This is a real defect, not a test bug. It passed in the three earlier Ubuntu runs.
- **PM decision pending user review.** `correction_jobs.py` is in the evidence hash scopes, and changing it in R2 would invalidate the bound R2 evidence.
  - The fix (a no-clobber publish via `os.link`, or accepting an identical-digest winner as existing) goes into R3 as task **R3-STORE-1**. It is requalified with the R3 batch, which already reruns the affected scopes.
  - The failed Ubuntu job is rerun once (attempt 2) to confirm the rest of the suite, including CI fix 4's serial_lifecycle tests. This test is not weakened.

- **CI run 37556172005, attempt 2 (Ubuntu, `4dda173`): green.**
  - Main pass: 12754 passed, 181 skipped. serial_lifecycle: 633 passed, 13 skipped, which proves CI fix 4 on Linux. Coverage 88.36%.
  - **R2 CI is closed:** Windows green in run 37551919831, and Ubuntu green in run 37556172005 attempt 2. The intermittent `add_artifact` race is tracked as R3-STORE-1 (Opus tier 3, attempt 1, worktree `r3-store-publish-race-20261007`).
- **Next:** push the docs-only merge, then the P8 audit by Fable 5.1 (decision 152) at the pushed head.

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

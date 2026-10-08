# Implementation Status

Live status. Closed history is archived verbatim (documentation release 0.22, 2026-10-07):
[archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md) (everything up to the R2 requalification close, including every numbered user decision 1-157 and the R2 task chronicle) and [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md) (R2 close and R3 start, 2026-10-06 to 2026-10-07 midday). Decision provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Live snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Append new entries below the "Current state" block, newest last.

## Current state (2026-10-08 21:00)

- **Plan phase:** R3 work merges into `r3-integration-20261008` (worktree `.tmp/worktrees/r3-integration`); code pushes are held for the R3 batch, docs-only pushes allowed. Main = release 0.23 docs (CLAUDE.md about 32K characters, over budget: condense at the next docs pass). Earlier block archived in [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md).
- **Mode:** Claude-minimal (decision 172); user present; rules self-checks (decision 183).
- **Running (Codex Sol):** SQLite merge plus native crash diagnosis (`r3-sqlite-p2`); R3-PREC fix round 1 (`r3-prec`); A3 merge fix a1 with the parent-bound reference authority (decision 190c, `r3-integration`).
- **Queued:** R3-DINO-SERVICE (190d), R3-SEMANTIC-DEFAULT (187, N068 blockers), R3-AUTO-MODE (190a, pre-mortem first), R3-VERIFIER-SELECT (190b), R3-VLM-SELECT plus prompt enhancement (185/186, pre-mortem ready), GEN-QI21 Generations endpoint (188a, pre-mortem ready), Haiku provider (189), R3-E2E collector, generator and label page (182, spec ready), preservation report mode and label round (184), Qwen/Gemini/Haiku comparison, research notes (stronger VLM, FLUX.2 H200 variant, Qwen-Image T2I serving), doc fixes (`configs/README.md:157` stale; U2 asset-region flags), SAM must-declare validator (N067 k).
- **Then:** local full suite at code freeze, WeeLLM phase 2 and GPU requalification, push and CI.
- **User actions open:** Claude key file name under `.secrets/`; confirm decision 190b reading; later label rounds (184b, E2E).
- **Cleanup pending:** 7 sandbox-locked dirs in `r3-integration/.tmp/review-a3merge-sol/` need a future takeown.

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


## User decision 166 (2026-10-07 21:10, user back)

- Approved: P-164a..d (QCS; P-164b clarified after the Gemini pre-mortem: default keeps request and prompt bytes, evidence requalifies at the R3 batch merge), R3 code pushed once at the R3 batch merge (CLAUDE.md section 13), P-163a and P-163b. The user relabels R3-P at `.tmp/r3p-labels-v3/index.html` later and sends the CSV; the PM continues meanwhile. The user runs `.tmp/pm-scripts/takeown-locked.ps1` elevated (1,240 sandbox-locked scratch roots); the PM deletes afterwards.
- Since 20:10: docs condense merged and pushed (`3b2122e`); label page v3 accepted (Sol + Gemini); DV2 accepted (Sol + Gemini); A1 integration fixes `2bd53bf` (review pending); A3 attempt 3 `9c4a19b` (Sol review running); P8FIX attempt 2 FAIL in round 2 -> attempt 3 redesign (Sol running); E2 attempt 2 Opus running (launched about 20:57, a few minutes before the Claude reset); fixture cleanup Gemini attempts 1-2 FAIL (P1 junction deletion) -> Sol tier 2 queued; QCS pre-mortem (Gemini) `e2bf1c4`: 2 P1 design flaws (unbounded reference condition geometry under A; P-164b vs hash scopes) and 2 P2 go into the phase 2 brief.

## User decision 168 (2026-10-07, about 23:40, user briefly back)

- Claude-light mode is the default (tasks/PM_POLICY.md): Codex and Gemini carry implementation and review, at most 1 Claude subagent, Gemini counts as a required reviewer, Opus reviews high-risk work once on the final integration candidate; tier 2 second model is Gemini (not high-risk) or Sonnet (high-risk). Codex weekly quota 29% used (resets 2026-10-14 18:37, no 5-hour window); no Gemini limit error so far.
- Approved the R2-P8FIX fail-closed start design (a thread-start failure keeps ownership; service refuses work until restart).
- Since 22:00: P8FIX attempts 4 (`9893587`, Sol FAIL A4-S1/A4-S2) and 5 (Sonnet, done, uncommitted) ; A3 attempt 4 `a7ce78e` (Opus READY, Gemini READY, Sol pending); E2 PM fixes `2e79424`, `e8c5672` (Opus READY, Sol pending); N3 `e4e6406` no route qualifies, labels 33 good / 3 bad (Gemini READY, Sol + Opus pending); R2 report Gemini count corrected `dfebd3e`.

## User decision 169 (2026-10-07, about 23:55)

- N3 conclusion accepted: no route adopts drift thresholds; pipeline unchanged (composite keeps pixels by construction, other routes reviewed).
- (a) **Prefer Qwen for local edits now.** New task R3-QPREF: put `qwen-image-images-edit` first in `configs/dev.yaml` `correction.candidate_policy.ordered_service_ids` (then FLUX, SDXL), with its technical-verification and preservation entries, `max_edit_rounds` >= 3, tests and the config audit; update `docs/editors.md` and `configs/README.md` (stale route names). Runs after QCS is accepted (same Qwen config). H200: add a Qwen route when its live evidence exists. Claude-light routing: Sol implements, Gemini reviews.
- (b) **Preservation metric redesign** (R3-P N4): perceptual metrics, new pre-registration, then a small label round focused on bad cases; Sol drafts the pre-registration, Gemini reviews, then the user approves before any labels.

## R2 close-out 2026-10-08 (user away; PM decisions pending user review)

- **R2-P8FIX accepted** on `r2-p8fix-20261007` (`4bc3f0e`): attempt 5 Gemini, Sol and the final Opus review READY; Opus P3 F1 (work admitted and health true after a worker start failure) fixed by the PM in `06e3d2b`, Gemini READY. Residuals N1-N7 in `tasks/R2_P8FIX_TASK.md`.
- **PM decision pending user review: P8FIX merges with the R3 batch, not into R2 `main`.** Evidence: a trial merge on main passed flake8, ruff, format and mypy (win32 and linux), `verify_evidence_bindings` failures 0, but `check_evidence_composition configs/dev.yaml` failed 8 Images Edit routes ("implementation files changed since it ran: concurrency.py, correction_api.py, editor_service.py, sam3_service.py"). Pushing would leave the R2 dev profile failing closed until a GPU requalification, which the R3 batch runs anyway. Same reasoning as R3-STORE-1. The local trial merge was undone (never pushed).
- **N3 Sol review not relaunched** (job died after a cancel): PM decision pending user review; N3 is fail-closed, superseded by N4 (decision 169b), and Gemini returned READY.
- **P8 audit F4 fixed by the PM** (current status in `docs/deployment.md` and `docs/note/README.md`; report draft push count and CI rows). **F5** (`.gitignore`: replace `configs/evaluation/*.local.yaml` with `*.local.yaml`) is applied at the R3 batch push, since a `.gitignore` change starts a full CI run. The P8 audit and P8FIX records are copied to `main` as docs. `tasks/R2_FINAL_REPORT_DRAFT.md` now records the P8 result, Ubuntu run 37556172005 attempt 2 green and the P8FIX residuals.
- **R2 close-out artifact published** (private): https://claude.ai/artifact/JrLAnrj4aUEvVCP8FqjsAR. Composition check on `main` after undoing the trial merge: failures 0. **R2 is closed**; remaining: cleanup after the R3 batch.

## R3 progress 2026-10-08 (user away; PM decisions pending user review)

- **Accepted (CPU/source scope, held for the R3 batch):** DV2+E2 merge (`4ce6bf8`, Gemini + Sol READY; P3 wording fixed by the PM); R3-QPREF (`13b15a1`, Gemini READY); R3-QCS phase 2 after attempt 3 (`17bb08c`, Gemini + Sol READY on the delta). The final Opus review had withdrawn the earlier QCS acceptance (F1 P1 strict sizing models rejected their JSON wire form; F2 P2 10 tests red; review misses of rounds 1-2).
- **PM decision pending user review (QCS A/B):** the one-image A/B GPU run is not in the 161c list of GPU batches allowed while away; it waits for the user or is folded into the R3 requalification batch with approval.
- **R3-A3:** attempt 5 FAIL in review round 2 of the attempt-4 chain (Sol F1 P1: unregistered expired authorization minted; carried reference bytes replaceable; F2-F4 P2). Redesign as a new chain after one advisor consultation (Fable 5.1; the user's stated preference is Astra first for advisors, not followed this time): attempt 6a (bytes by reference, one store door under a fully bound lease, fresh resolution) runs on Astra (tier 4, 2 of 3); 6b (publication and rights lifecycle) follows. **PM decision pending user review:** threat model "in-process code trusted but fallible" (bugs, stale data, clocks, crashes, cancellation, concurrency; deliberate reflection-style forgery by trusted code is a non-blocking note).
- **R3-E3 running** (decision 161c GPU batch): Sol measures Qwen embedding versus EmbeddingGemma 2 (text→text recall/MRR/score separation, text→image for Gemma, latency, VRAM) on branch `r3-a2-digest-v2`; the user decides any default switch. The Gemma Prohibited Use Policy was acknowledged by the user (decision 162). **PM decision pending user review:** A4 has not built the labelled set, so E3 authors the text-only N059 section 9.2 synthetic set (48 records, 296 queries) as labelled synthetic evaluation data reusable by A4 (N060 section 10); text→image is `not_run` (no rendered references); the report states the same-agent authoring bias.
- **R3-P N4 pre-registration** draft running (Sol); Gemini reviews; the user approves before labels (decision 169b).
- **PM decision pending user review (R3-QPREF):** Sol stopped at the evidence gate. The PM answered that worktrees never hold `runs/` evidence and the R3 batch requalifies anyway, and that R3-T merges with the batch. Budgets set to `candidate_timeout_seconds: 1400`, `job_timeout_seconds: 4500` (3 rounds, Qwen first on 8 GB; worst-case job about 75 min).
- **PM decision pending user review (fixture cleanup):** review round 2 (Sol) found two concurrent-rename races (P1 class: check-then-use identity). The PM proposes to accept with a stated threat model (concurrent same-user renames inside `.tmp/tests` out of scope, as in CPython `TemporaryDirectory` and pytest `tmp_path`); the alternative redesign refuses automatic deletion and brings back the 5.5 GB leak. Held for the R3 batch either way.
- **R3 batch dry-run done** (Sol, disposable clone; report `.tmp/r3-batch-dryrun/R3_BATCH_DRYRUN_REPORT.md`): 13 accepted baselines merged; NOT READY. Blockers: A2 conflicts with R3-D bounded parsing in `knowledge_api/production/store` (DV2 held behind it); fixture cleanup conflicts with R3-RESID's legacy cleanup API (`test_correction_review_operator.py:64` imports the removed helper); 16 focused-test failures (I1 placement fixture missing `relation_envelope_mode`, I2 stale WP8 terminal-stop expectation, I3 installed WeeLLM `de0fa799` versus required `f9330d1`: environment prerequisite for the requalification batch); I4 ruff on the operator's own unions. The batch changes 102 hash-scoped source files (all 14 evidence scopes stale).
- **R3 integration branch** `r3-integration-20261008` (worktree `.tmp/worktrees/r3-integration`): A1 and DV2 merged and **accepted** (`8cd3299`).
  - Attempt 1 (Sol): DV2 x depth merge plus I1b placement fixtures, QCS fixture contract and the candidate no-masking rule. Gemini READY.
  - Attempt 2 (Sol): 22 Windows teardown errors fixed at their test owners. Fresh Sol and Gemini both READY.
  - **PM decision pending user review:** the A1 merge conflicted with R3-RESID item 4. R3-RESID governs: a compiler or input refusal is never masked by another route's budget refusal, including in the candidate helper.
  - Test-file strict mypy debt (130 diagnostics) is outside the configured `src` gate.
  - The batch waits for A3 and the fixture-cleanup decision. Brief: `tasks/R3_INTEGRATION_TASK.md` on that branch.
- **R3-A3:** the 6a fix chain ended FAIL after review round 2. Sol reproduced two P1 wrong-authorization classes:
  - R2-F1: a cancelled worker reads automatic bytes while its owner drains it.
  - R2-F2: base64 or data-URL encoding and the Gemini transport run after the last deadline check.

  Gemini returned READY in both rounds, which is logged as a review miss.

  **PM decision pending user review:** redesign as attempt 7 under a single-release-gate invariant (operation admission, scope, lease and deadline checked in one critical section immediately before the transport call, over the whole plan). It goes to Fable 5.1, tier 4, attempt 1 of 2, because Astra has used 3 of 3. A Gemini pre-mortem is done (`6804428`). Brief at `e8208fb`.
- **R3-E3:**
  - Fix 1 (profile staging) and fix 2 (a duplicate uvicorn `proxy_headers` keyword killed every child; sanitized `failure.json` records added) are accepted.
  - Live run 3 (`runs/r3-e3/20261007T220850.338011Z`): both Qwen variants completed. The EmbeddingGemma 2 child failed with `ModuleNotFoundError`, because `image_correction.cli` imports the Gemini planner (`google.genai`, which is only in the editor profile). So the documented `embedding-serve` entry cannot start in `.venv-embedding-gemma2`, which is an E2 deployment defect.
  - Fix 3 (Sol) is running: entry imports limited to each service's dependency profile, with an import-blocker regression and a sweep of every service entry; nothing installed.
- **R3-A3 attempt 7 round 1:**
  - Sol FAIL: A7-SOL-F1 P1 cancel or close does not stop release before drain; F2 P1 final checks not atomic with revocation or purge; F3 P2 the sync lock has no total-duration bound; N1 P3 inventory can be fooled.
  - Gemini READY again (third miss on A3). On A3, Gemini cannot accept without a passing Sol review.
  - Triage and brief: `aeadc07`. Fable's attempt 7 fix is the last tier-4 attempt.
  - On failure, decision 170c applies: a joint research round, not BLOCKED.
- **R3-E3:** fix 3 accepted (Gemini READY `6a79df8`). Residual P3: the CLI blocker helper hardcodes `.tmp/e3fix3`, plus one import-style note. Live run 4 was started by the PM.
- **R3-P N4:** revision 2 accepted by Gemini (`0e83fa6`). Decision 170a picks option (b), an archive-only CPU pilot. Next: freeze the 36-row set, then CPU scoring; no held-out claim.
- **Decision 170 (2026-10-08):** see [DECISIONS_INDEX](DECISIONS_INDEX.md).
  - (a) N4 option (b).
  - (b) Fixture cleanup accepted with its threat model, and test scratch must not leak.
  - (c) A3 stays in R3; if attempt 7 fix fails, Astra, Fable and the PM run a joint design research round.
  - (d) WeeLLM install and GPU requalification run after A3 is settled.
- **Decision 171 (2026-10-08):** Haiku 5.5 joins tier 1, for implementation only. Done after the restart: model ID `claude-haiku-5-5` verified from the Claude Platform docs; agent `.claude/agents/haiku-implementer-medium.md` added. Rules: [PM_POLICY](PM_POLICY.md).
- **Decision 172 (2026-10-08):** Claude-minimal mode is the default (Codex carries most work, Gemini always busy, Claude only when truly needed). Rules: [PM_POLICY](PM_POLICY.md).
- **Decision 173 (2026-10-08):** N4 pilot may use DINOv2-S/14 weights (pinned, hash-verified, under `models/`) and `pytorch-msssim==1.0.0`. The package is installed in `.venv` (`--no-deps`, `pip check` clean). The weights are acquired by the PM once Sol's pinned acquisition plan is ready. **Decision 174:** also compare DINOv2 base, large and giant on the 8 GB GPU, one model at a time with cool-down; exploratory only.
- **Decision 175 (2026-10-08, user away):** GPU runs allowed while away (DINOv2 x4, E3 rerun, R3 requalification with WeeLLM `f9330d1`, QCS A/B folded in); push R3 code and run CI when the batch is complete; all earlier "PM decision pending user review" items in this file are approved; if A3 fails Sol round 2, run the 170c research round and implement without waiting.
- **Resume point (PM restart requested 2026-10-08; restart done):** the user asked for no new agent launches until the restart. Still running at the request:
  - Fable attempt 7 fix `71feac4`: Gemini delta READY (`61f5faa`), **Sol round 2 FAIL** (`0f52e0c`): FIX-F1 P1 close versus new registration, FIX-F2 P1 cross-process purge versus the process-local lock, FIX-F3 P2 completed task reported as timed out; F3 and N1 of round 1 fixed. The chain is closed. **Decision 170c/175d research round running:** Astra research (`tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md`), Fable advisory done; the PM attempt-8 design brief (B-bracket variant of C5) is committed on `r3-a3` (`f30d94d`). **PM decisions pending user review (A3 a8, D1-D8 in the brief):** authority guaranteed at the handoff commit, not at SDK entry; nonblocking SQLite reservation with a distinct `handoff_busy` refusal; store schema 8 with stop-all-processes migration; a SQLite build with the WAL-reset fix ([N061](../docs/note/README.md), on `r3-a3`) is a release-qualification gate, not a runtime refusal; backing-terminal wins over a timer. Next: Sol + Gemini design review, Gemini pre-mortem, Astra implementation.
  - E3 live run 4 (`runs/r3-e3/20261007T232913.889558Z`) **failed**: both Qwen variants finished; the Gemma child stopped at `embedding_artifact_setup`. Cleanup, port and VRAM were correct. PM CPU diagnosis: the tracked manifest `configs/artifacts/embeddinggemma-2-914f7f8….json` exists only on the R3 branches (R3-E2, 339e4a7). The run uses the main checkout as the project root, so the manifest load fails (`ProjectPathError`); the model snapshot is intact. Next: E3 fix 4 makes the harness stage the branch's tracked manifests into the run root and report the precise setup cause; `_embedding_bootstrap` hiding the cause is a P3. Then a rerun, a review, and the merge into `r3-integration`.

  Then, in order:
  1. N4 option (b) on `r3-bounded-drift`.
  2. Merge fixture cleanup into the integration branch, adding a leak check.
  3. Merge A3 once accepted.
  4. Run the local full suite at code freeze.
  5. WeeLLM phase 2 and GPU requalification (including QCS A/B only if the user approves).
  6. Push and CI.
- **Decision 176 (2026-10-08, user briefly back):** A3 a8 boundary D1 approved; pysqlite3 wheels may be downloaded for inspection only; high-risk second reviewer is Claude (Opus or Sonnet) instead of Gemini ([PM_POLICY](PM_POLICY.md)); takeown by the user later.
- **Decision 177:** libraries may be installed (wheels and caches in the project, install only into `.venv`). `pysqlite3==0.6.1` (SQLite 3.53.4, WAL-reset fixed) is installed from `wheelhouse/pysqlite3/`; wiring it into the correction store is a queued task after A3 a8. The user runs `.tmp/pm-scripts/takeown-locked.ps1` later.
- **Locked scratch:** the user ran `takeown-locked.ps1` (2026-10-08); the PM deleted all 17 listed roots (about 1.3 GB, none locked) with `.tmp/pm-scripts/clean-locked.ps1`.
- **R3 progress (2026-10-08):** fixture merge accepted (Sol PASS, `r3-integration` `4d3bee1`). E3 fix 5: Sol FAIL (G1 P1 cleanup stat-then-unlink deletes a foreign replacement; G2 P3), Gemini PASS (missed G1); new attempt E3 fix 6 (Sol) with an ownership-bound deletion invariant. A3 a8 implementation (Astra) running. Gemini pre-mortem for the SQLite driver task running.
- **N4 GPU (decision 174/175a):** small run `failed_release` (32 MiB allocator residue after close; GPU back to 0 MiB after process exit). Remaining variants stopped per protocol; Sol fixes the release path (no loosening of the check), then the PM reruns the four variants one at a time. **PM decision pending user review:** two aborted pre-inference attempt markers (wrong HEAD, missing closure file) were archived, not deleted, under `r3-n4-gpu/.tmp/calibration/aborted-preinference/` so the same freeze could run; no inference had started.
- **E3 live run 5** (`runs/r3-e3/20261008T055115.137589Z`, fix 8): the four GPU variants (Qwen fp16 x2, Gemma bf16 x2) completed with clean closure; the CPU float32 Gemma reference failed with an HTTP error on its first `/v1/embeddings` request (status code not recorded: P3 evidence gap). Sol diagnosis running; then the reference moves to GPU (decision 178a).
- **N4 GPU base** (after the variants tooling, `b395f68`): warm-up completed, VRAM after equals before, post-exit no process memory PASS. Large, then giant, next.
- **Decision 178 (2026-10-08, user present):** (a) the EmbeddingGemma-2 float32 reference for the bf16 drift measurement runs on the GPU with TF32 disabled instead of the CPU; (b) the four pending PM decisions are approved: archived N4 pre-inference markers; E3 POSIX live cleanup refused at preflight (Windows-only handle-bound deletion); N4 F1 same-user hostile startup code as a residual with `python -I` and git-blob hardening; A3 bounded handoff-reservation retry before transport, capped by the deadline.
- **Decision 179 (2026-10-08):** every model precision is a validated, user-selectable setting (no hardcoded dtype), bfloat16 the preferred default where model and hardware support it; research which other precisions and formats each model supports and whether DINO can run as a separate service (VLM- or SGLang-style). Running: Gemini read-only dtype inventory (`dtype-inventory-g`), Sonnet research note N064. **PM decisions pending user review:** the N4 large and giant runs continue in float16 as exploratory data (the tooling allows float16 or float32 only); bfloat16 reruns follow once N4 precision is selectable. The Qwen3 embedding profile default (float16) stays until N064 and the inventory are reviewed, because switching it changes the E3 baseline.
- **N064 done** (`62ed7f5`): no off-the-shelf engine serves DINO (vLLM, SGLang, TEI, Infinity: unsupported; Triton, Ray Serve, LitServe need our code; TorchServe archived). Proposal: a `dino` image-only family in the managed-embedding service, per-family validated dtype (float16 refused for EmbeddingGemma 2). Laptop GPU: RTX 5070 Laptop, compute capability 12.0 (FP8-capable hardware, not qualified). **PM decisions pending user review:** DINO precision default is bfloat16 (user preference) with float32 kept selectable and the bf16/fp16-vs-fp32 drift measured in N4; no DINOv3 download (gated custom licence) until the user approves; the `dino` service family is a proposal, not scheduled.
- **R3-A3 accepted (2026-10-08):** attempt 9 (`91f1b88`) plus fix round 1 (`bc13096`); final reviews Sol PASS and Opus PASS on `r3-a3` `557667e`. Residuals: one unreadable marker aborts the whole retention sweep; no repair tooling for a permanently corrupt earlier marker. Merge into `r3-integration` running (12 source conflicts).
- **PM decisions pending user review (2026-10-08 evening):** (1) the A3 off-mode golden is re-pinned to digests computed by the integration parent `4d3bee1` (invariant: automatic-reference code does not change the off-mode identity relative to its merge base); (2) SQLite driver attempt 2: a revocation that completes from another thread after the final synchronous admission of a Gemini dispatch may be followed by that one invocation; treated as inside the decision-176a boundary (authority at the handoff commit, no egress-owner design), documented and pinned by a test, not redesigned.
- **E3 live run 6 measured** (`runs/r3-e3/20261008T084754.079726Z`, fix 9 `7bf7d52` accepted: Sol PASS, Opus PASS with four P3): five GPU variants, clean closure, VRAM back to 0 MiB; text→image `not_run` (no rendered references). Gemma bf16 versus GPU fp32 reference (TF32 off) max cosine drift 0.0032 (JSON) and 0.0029 (prose). Qwen fp16 minus Gemma bf16: MRR −0.052 / −0.077, recall@1 −0.057 / −0.094 (JSON / prose): Gemma better on every reported metric. Cost: Gemma bf16 peak allocated 1.06 GB versus Qwen 1.44 GB; single-request batch latency mean 4.55 s versus 2.88 s (Gemma slower on this harness). Default switch is the user's decision. Open P3 round: reference TF32 override test, reference precision and Gemma-arm evidence tests, variant name for a TF32-enabled reference, two error codes outside the allowlist, stale N060 line 245.
- **R3 progress (2026-10-08 evening):** SQLite driver part 1 accepted (attempt 2 `b4351d3` + P3 follow-up `46dba32`, Sonnet PASS; part 2 `correction_jobs.py` wiring waits for the A3 merge; Gemini pre-mortem ready). R3-E3 accepted (fix 10 `18adb66`, Sonnet PASS: 348 report cells match run 6). Note for the default-embedding decision: every fitted threshold (both families, both forms) is `weak_separation` with confirmation failed; Gemma wins on ranking only, on the same-agent synthetic set. R3-PREC attempt 1 (Sol, decision 179) running on `r3-prec-20261008` from `4d3bee1`. N4 bfloat16 small and base: exit 0, TF32 off read back, VRAM returned.
- **N4 bfloat16 GPU runs done** (decision 179, runner `n4-bf16-runs.ps1`, commit `0c81c13`, TF32 off read back): small, base, large and giant each exit 0, `diagnostics_only` (36 rows, qualifying fit `insufficient_sample`, nothing selected or promoted), allocator and device free memory back to baseline, no cleanup failures, post-exit no process memory. Peak allocated: 106 MB, 266 MB, 712 MB, 2.41 GB. Reports archived under `.tmp/pm-archive/n4-bf16-run1/`; the 268 MB metrics files stay in the run worktrees until the N4 archive decision.
- **Decision 180 (2026-10-08, user back):** see [DECISIONS_INDEX](DECISIONS_INDEX.md); the 2026-10-08 evening pending PM decisions (golden re-pin, SQLite dispatch residual) and the Qwen embedding fp16 default are approved; QCS A/B joins the R3 GPU batch. A3 merge review: Opus FAIL F1 P2 (ADD synthesis can never succeed: placement call forbidden under `approved_scope` by 148, ADD unauthorizable without `review_required` attestation): redesign per 180a; Sol review pending. R3-PREC: Opus FAIL F1 P2 (knowledge expected embedding identity omits `allow_tf32`), F2 P2 (SDXL `none` variant records no weight cast); Sol review pending. SQLite merge onto A3: native access violations in pytest workers inside `sqlite3` `execute` during A3 two-process peer-purge tests (`correction_jobs.py` `_validate_open_database`); Sol diagnosing, treated as a finding.
- **Decision 181 (2026-10-08):** the DINO family (DINOv2 or DINOv3) and its variant are user-selectable settings (N4 now, any later DINO service); DINOv3 stays refused with a precise setup error until the user grants the gated licence and supplies the token file under `.secrets/`. Queued task R3-DINO-SELECT (after the current Codex load). **User actions open:** DINOv3 token file when the licence is granted (takeown done).
- **Decision 182 (2026-10-08):** R3-E2E evaluation set (see [DECISIONS_INDEX](DECISIONS_INDEX.md)). Steps: Gemini drafts the prompt set; a Codex task writes the licence-aware reference collector (official APIs, manifest with URL, licence, author, sha256) and the generation script; the PM runs downloads and one GPU generation batch; a label page follows; the e2e run waits for the R3 batch.
- **Decision 183 (2026-10-08):** fewer rule violations. PM self-checks in [PM_POLICY](PM_POLICY.md); every brief ends with [AGENT_BRIEF_FOOTER](AGENT_BRIEF_FOOTER.md); lesson entry in [LESSONS_LEARNED](LESSONS_LEARNED.md). The python.exe crash dialog was a native `sqlite3` access violation in xdist workers (SQLite merge run); Sol is diagnosing it as a finding.
- **N066 (2026-10-08, not yet reviewed):** automatic exterior-preservation research. Certifying "nothing changed" is not realistic for full-regeneration editors; proposed per-route `off` (default) / `report` / `gate` modes with an alignment-normalised tiled residual first; `gate` only after at least 30 bad labels per route. Secondary-source hypothesis: Qwen-Image 2.1 shifts up to about 8 px from reference resizing, likely confounding N3/N4. User answer: decision 184.
- **Decision 184 (2026-10-08):** (a) R3-PRES-REPORT task after the R3 batch merge: per-route preservation mode `off` (default) / `report` / `gate`, check 1 of N066 (alignment-normalised tiled residual); `gate` refused until calibrated. (b) Preservation label round: about 30 bad rows per route (real failures plus synthetic exterior perturbations), thresholds pre-registered. (c) Qwen versus Gemini planner comparison on the R3-E2E set: at most 40 successful Gemini calls; API error responses do not count. PM bound (pending user review): retries follow the existing bounded retry policy and the run stops and reports if 20 error responses accumulate. 40 calls cover 40 of the 50 prompts (all 10 reference prompts included).
- **Decision 185 (2026-10-08):** quality target at product level on H200 (see [DECISIONS_INDEX](DECISIONS_INDEX.md)); CLAUDE.md/AGENTS.md release 0.23 updates section 10 (still about 32K characters, over the 30K budget: condense at the next documentation pass). Queued: research notes for (a) stronger VLM candidates on H200, (b) Qwen-Image-2.1 text-to-image serving, (c) FLUX.2 editing variant for H200 (Klein 4B, Klein 9B or larger; licence); then tasks R3-VLM-SELECT, GEN-QI21, and the acceptance criteria proposal for the user. PM decisions pending user review: prompt enhancement stays out of scope; R3-E2E collector answers to the Gemini pre-mortem questions (`.tmp/pm-state/r3-e2e-collector-premortem-gemini-20261008.md`): 10-20 references per concept, anonymous Openverse access with conservative pacing, originals kept (50 MiB cap) plus derived copies at most 1 MP, people-depicting concepts (e2e-045, e2e-046) pass a user triage page before use; the pre-mortem's NC/ND denylist is only a second layer behind the licence allowlist.
- **Decision 186 (2026-10-08):** dev 8 GB first, H200 qualified separately; optional VLM prompt enhancement (prompt enhancement no longer out of scope); quality protocol draft approved (`.tmp/pm-state/quality-acceptance-protocol-gemini-20261008.md`, to be moved into a tracked document with the E2E task). The correction requirement ledger is built from the original prompt (user-confirmed, decision 187). Verified finding (code, not run): with the default `policy.preservation_mode: pixel_exact`, a GLOBAL edit (time of day, weather, season, style) is refused as `pixel_exact_unsupported` on every route (`support_assembly.py:501-509`), because a composite delivers exact outside pixels only for local edits; this blocks the R3-E2E global-context class. Gate inventory N068 commissioned.
- **Decision 187 (2026-10-08):** default `policy.preservation_mode: semantic` (`pixel_exact` selectable). Queued task R3-SEMANTIC-DEFAULT on the R3 integration line after N068 traces the global-edit path (remaining blockers such as `allow_global_edit` and global evidence approval); profile and source default change, tests, and requalification at the R3 batch.
- **Decision 188 (2026-10-08):** one image service per model serves both Generations and Edit (GEN-QI21 becomes "add Images Generations to the Qwen-Image-2.1 service"); DINOv3 ViT-S/16, S+/16, B/16, L/16 (LVD-1689M, 1.76 GB) downloaded by `.tmp/pm-scripts/dinov3_download.py` into `models/n4/dinov3-*` with sha256-verified manifests; Claude API key: Haiku 5.5 only, purpose and budget pending. Pre-mortems saved in `.tmp/pm-state/`: GEN-QI21 (19 attacks), VLM-SELECT and prompt enhancement (24 attacks), R3-E2E collector (25 attacks). PM decisions pending user review: prompt enhancement default off until R3-E2E shows it helps; an enhancement failure falls back to the plain prompt with the fallback recorded in the job evidence; the enhancement call has its own budget, separate from `max_extra_vlm_calls`.
- **Decision 189 (2026-10-08):** Claude Haiku 5.5 roles and 60-call budget (see [DECISIONS_INDEX](DECISIONS_INDEX.md)); PM bound pending review: stop and report after 20 accumulated API error responses. Key file name pending from the user. DINOv3 download done (4 variants, all sha256 verified against Hugging Face LFS metadata; log `.tmp/pm-state/dinov3-download.log`).
- **N068 (2026-10-08, PM spot-checked):** blocking-gate inventory. Verified: `result_gate.py:206-219` returns NEEDS_REVIEW `visual_evidence_not_independent` whenever verifier and planner share provider and model (`verification_contracts.py:256-267`), so a Qwen-only deployment can never pass automated checks. Global edits need `allow_global_edit` (request and deployment) and reviewer-approved global regions besides decision 187. A3 fix a1 (Sol) stopped on a product question: may a synthesized ADD child reuse the parent's automatic references (new parent-bound reference authority) or run text-only? Asked the user.
- **Decision 190 (2026-10-08):** automatic mode on or off by config (PM default off, pending); verifier = Qwen self-check, then Haiku if not good enough (PM reading measure-then-switch, cascade alternative; pending user); A3 ADD child uses parent references via a parent-bound authority (sent to Sol, A3 fix a1); DINO production service, config-selectable family and variant, concurrency, all 8 variants vs labels, v2 vs v3 (36 labels with 3 bad are too few to rank; needs the decision-184b label round). Queued: R3-AUTO-MODE (pre-mortem first), R3-VERIFIER-SELECT, R3-DINO-SERVICE.
- **Decision 191 (2026-10-08):** verifier reading A (measure, then switch to Haiku by config); Claude key file `.secrets/claude.api-key`; label round later; end-state target fully automatic, false passes minimised, product-level quality for both pipelines (CLAUDE.md section 10); DINOv3 vs DINOv2 comparison kept in R3-DINO-SERVICE.
- **Decision 192 (2026-10-08):** automatic mode returns the best candidate labelled unverified when verification fails after retries (never "passed"); false-pass target at most 5% on R3-E2E; automatic becomes default only after that target is met. Feeds R3-AUTO-MODE and the quality protocol.
- **Decision 193 (2026-10-08):** Claude provider like Gemini, model selectable by config. Research note N069 (Sonnet researcher) running; implementation task R3-CLAUDE-PROVIDER (Sol) queued after a Codex slot frees. PM registry bug fixed (PowerShell 5.1 `ConvertFrom-Json` wraps an array as one object; flatten before append).
- **N069 (2026-10-08, Sonnet researcher, not yet reviewed):** Claude provider research ([N069](../docs/note/N069-claude-api-provider.md)). PM installed `anthropic==1.12.1` in `.venv` (dry run: only `anthropic` and `docstring_parser 0.18.0` new; `pip check` clean; pin goes into the cloud provider requirements in R3-CLAUDE-PROVIDER). **PM decisions pending user review (N069 section 6):** (1) every HTTP 200 counts toward the 60-call budget (refusal, `max_tokens`, schema-invalid included), timeouts count as ambiguous; (2) one attempt per call (`sdk_max_retries: 0`); (3) independence requires a different provider (two Claude models are not independent; stricter than today's exact pair rule, per the Gemini pre-mortem `.tmp/pm-state/claude-provider-premortem-gemini-20261008.md`); (4) prompt enhancement gets its own VLM stage role in R3-VLM-SELECT; (5) committed hash-bound capability snapshot, live Models API check only in the smoke; (6) adaptive thinking with the model default effort, both configurable; (7) sibling Claude ledger (no edit to evidence-bound Gemini ledger); (8) pin beside `google-genai` in the cloud profile, Linux lock `not_run` until CI; (9) production option, off by default, needs `allow_cloud`, advertised only after a qualified live smoke.
- **Automatic-mode pre-mortem (Gemini, `.tmp/pm-state/auto-mode-premortem-gemini-20261008.md`, 9 attacks, gate allocation table).** **PM decisions pending user review:** (1) new terminal state `completed_unverified` (never confused with a pass); (2) self-verified (Qwen-on-Qwen) results are never `passed_automated_checks`, they return `completed_unverified`; (3) best candidate on retry exhaustion = most satisfied mandatory checks, tie-break smallest outside-support drift, then earliest; (4) automatic placement only under `policy.placement_approval: approved_scope` with verified host contact, global edits only with `allow_global_edit`; (5) the 5% false-pass target uses the observed rate on the 50 prompts (approved protocol, decision 186), with the one-sided 95% Clopper-Pearson upper bound reported beside it (with 0 of 50 it is 5.8%).
- **Semantic-default pre-mortem (Gemini, `.tmp/pm-state/semantic-default-premortem-gemini-20261008.md`; Gemini failed to read the N066-N068 copies in its workspace, PM verified they were present).** **PM decisions pending user review:** (1) global edits run automatically only for requirements that are global by nature (style, lighting, weather, time of day, global context); local requirements never use `whole_image`; request permission never exceeds the deployment flag; (2) the outside-support change ratio on native full-regeneration routes becomes per-route configuration under the decision-184 off/report/gate mode; (3) in automatic mode a registry-recorded automatic authority bound to the plan hash mints global region approval, recorded as automatic, never as human approval; (4) on 8 GB the independent verifier is Claude Haiku when `allow_cloud` is on, otherwise results are `completed_unverified`; (5) `policy.preservation_mode` becomes required in every profile (omission fails with a precise error, tracked profiles set `semantic` explicitly), so no old profile silently switches mode.
- **R3-SQLITE-P2 (2026-10-08):** Sol merge resolution `b658a46` (2925 passed, 2 inherited residuals); reviews `4e8c303`: Claude PASS (F1 P3 cancel waits out handoff backoff, F2 P3 untested async final guard), Sol FAIL (F1 P2 inherited Qwen startup ownership lost on repeated cancellation, `qwen_client.py` unchanged since `59f5541`; F2 historical native crashes unresolved). PM triage: fix round 1 (Sol) covers Sol F1, Claude F1/F2, the fixture drift and notes N1-N3; native crashes stay an open residual for release qualification (the Claude reviewer crashed CPython 3.12.10 with a repeating faulthandler watchdog alone; no repeating watchdog in suites).
- **R3-PREC fix round 1 (2026-10-08):** committed `8b053a6` on `r3-prec` (eight review classes; 175 focused tests, 10 mutants killed; lint and mypy clean). 30 unchanged SAM child-process tests were blocked by the worktree environment (no worktree `.venv` for the child interpreter; list retained) and stay `not_run` until the integration run. Delta reviews queued (Sol, Opus). **R3-CLAUDE-PROVIDER** attempt 1 (Sol) started on `r3-claude-provider-20261008` from `eee5738`. **R3-E2E label tooling** committed `c8382e6` on `r3-e2e-label-20261008` (Gemini attempt 2, PM fixed the Clopper-Pearson test expectations with an independent mpmath check, 13 tests, lint clean); Sonnet review running.
- **R3-E2E label tooling review (Sonnet, `230e799`): FAIL**, 8 P2 (duplicate rows, edit scope not taken from prompts, zero denominators reported as PASS, no-op inferred from ratings, hardcoded page version, HTML/script injection via attribution text, hotkeys ignore modifiers, reference case without references); blinding and statistics verified clean. Gemini used tier-1 attempts 1-2, so attempt 3 goes to Sol (queued). **DINOv3 source research** (Gemini, PM-verified AutoModel mapping and token order) saved; Gemini now drafts the DINO service design spec. Opus delta review of R3-PREC fix round 1 running.
- **R3-CLAUDE-PROVIDER independence scope (2026-10-08, PM decision pending user review):** Sol found that the provider-level independence rule flips an existing test (Qwen planner plus a different Qwen model was independent). PM chose the fail-closed option: the rule applies to every provider (two Qwen, two Claude or two Gemini models are not independent), consistent with the automatic-mode and semantic-default decisions; provider identity must be an explicit validated field, never a model-name prefix. Sol lists every changed outcome and stale evidence scope; `runs/` evidence is not edited. Alternative left to the user: limit the rule to Claude.
- **R3-PREC fix round 1 delta reviews (2026-10-08):** Opus delta review PASS (`c3a20e1`, `tasks/R3_PREC_REVIEW2_CLAUDE.md`): all 8 findings fixed as classes; 3 P3 (raw `TypeError` for an unhashable merged key `config.py:331`; untested non-precision duplicate-key rejection `config.py:314`; N065 overstates exact restoration). The 30 SAM child-process failures are environment-only (worktree has no `.venv`; child imports main-checkout source); run them once on the integrated tree. Sol delta review queued for the next Codex slot. Side finding closed by PM: `configs/external-sglang-qwen-image-2-1.example.yaml` fails validation by design (`qwen_prompt_contract: null`, intentionally non-composable until an SGLang prompt contract is qualified; covered by `tests/unit/test_noncomposable_profiles.py`).
- **R3-SQLITE-P2 fix round 1 (2026-10-08, Sol, `51d524d`):** all six triaged items fixed (Qwen startup ownership, admitted retry cancellation, Gemini inventory adds access/admission modules, fixture drift, notes); 30 regressions, 8 mutants killed; 45-file selection 5732 passed, 5 skipped, 1 failed (sqlite_driver dynamic-import inventory mismatch, reproduced on original HEAD; owner being classified). Stale evidence scopes listed in the handoff. Opus delta review running; Sol F2 (native crashes) stays an open residual.
- **2026-10-08 evening (user away) summary:** R3-PREC: Opus delta PASS, Sol delta FAIL (R2-S1 inherited precision state not restored; R2-S2 CPU MKLDNN policy not in evidence) -> attempt 2 redesign by Sol against a stated restore-exactly invariant. R3-SQLITE-P2: fix round 1 (`51d524d`) Opus delta PASS (`99b0997`); PM follow-up `0a0718f` (Gemini base inventory now hashes every module-level import of the editor and harness, lazy imports reviewed by test; depth scanner proves `import_module(name)` only when every binding is a safe constant; P3 F2 stale-scope list and note wording go in at integration). Gemini CLAUDE.md condense rejected (no traceability). Specs saved under `.tmp/pm-state/`: DINO service, auto mode (PM-corrected ranking), semantic default (unreviewed).
- **R3-CLAUDE-PROVIDER EXIF (PM decision pending user review):** Claude audit and verification roles refuse noncanonical EXIF orientation (no rotation of spatial evidence); the planner may normalize for prompt context with the normalization recorded.
- **Decision 194 (2026-10-08, user):** independence configurable with `model` scope now (two different models trusted; supersedes the PM provider-level choice, Sol redirected as `task-muzpujfj-k5hxzu`); DINOv3 research/internal use; automatic-mode ADD without qualified count verifier -> `completed_unverified`; Claude audit/verification refuse noncanonical EXIF. These close the matching "PM decision pending user review" items (independence, EXIF, auto-mode Q3, DINO licence).
- **Decision 195 (2026-10-08, user):** every pending PM decision for N069, the semantic default and automatic mode is approved (independence per 194a). No PM decisions remain pending for these tasks. Speed-up: Codex temporarily runs 4 slots.
- **Decision 196 (2026-10-08, user):** independence default `trust_all` (same-model self-check trusted), options `model` and `provider`; the relation is always recorded in evidence. Sol redirected (`task-muzq0krv-47c24y`). Auto-mode spec section 5 and tests SD9/A3 follow 196.
- **Decision 197 (2026-10-08, user):** up to 8 agents; up to 4 concurrent test commands (2 during GPU jobs) via the test-slot limiter. Launched: R3-DINO-SERVICE a1 (Sol), research notes N070-N072 (Luna), R3-SAM-DECLARE a1 (Luna, N067 k). Agents launched before the limiter (A3, PREC a2, Claude provider, label a3) do not use it; the PM counts them against the 4.
- **R3-A3 merge fix a1 (2026-10-08, Sol, `415b9b7` on r3-integration):** F4 proposal redesign (synthesized ADD stays review_required, decision 148 kept) plus parent-bound reference authority (190c); 10/10 mutants killed; 7,711 passed, 23 failed (15 environment-only editor-process nodes without a worktree `.venv`; 8 inherited on unchanged HEAD: 7 support-deadline fixture variants, 1 configuration-factory budget fixture). Opus delta review running. Locked empty basetemp dirs remain under `r3-integration/.tmp/a3fix1` (need takeown); ~190 MB scratch reclaimed.
- **2026-10-08 23:25:** label tooling a3 (`5502a1e`, Sol, 8/8 mutants) in Gemini static delta review; VLM-SELECT spec saved (`.tmp/pm-state/vlm-select-spec-gemini-20261008.md`). PM decisions pending user review from it: prompt enhancement off in all profiles; on enhancement failure fall back to the plain prompt and record it; H200 VLM candidate Qwen3.5-27B BF16 (N070 rank 1, to be measured); enhancement bounds 512 tokens and 30 s, configurable. Test-runner limit enforced by scheduling (Codex sandbox cannot use the lock dir).
- **R3-E2E label tooling accepted (2026-10-08):** attempt 3 (`5502a1e`, Sol) fixed F1-F8; Gemini static delta review PASS (`9d1021b`, 3 non-blocking notes). Stays on its branch until the R3 batch merge. CLAUDE.md condense (Luna, 29,439 characters, `ffc43b6` on `r3-claude-md-condense-20261008`) is in Gemini equivalence review before merging to main.

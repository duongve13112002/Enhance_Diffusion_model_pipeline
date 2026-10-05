# R2 final report draft (skeleton, decision 146 handoff preparation)

Prepared 2026-10-05 against main `981bd53` (local; `origin/main` is `05aa1d8`). The PM writes the Vietnamese chat report from this skeleton after `wp8-final-e`, the push and CI. Facts below come from `git log`, `tasks/STATUS.md`, the task files and the on-disk `runs/` directory names at that commit. Every result that does not exist yet is `PENDING: <what produces it>`. Nothing here is a measurement made by the drafting agent.

## 1. Delivery state

| Item | State |
|---|---|
| Main HEAD at drafting | `981bd53` (local, unpushed) |
| `origin/main` | `05aa1d8` (the push of the R2 code and evidence is PENDING: PM push after `wp8-final-e`) |
| Uncommitted at drafting | `configs/dev.yaml` rebinding from the post-codec requalification, still in flight |
| Final commit hash of R2 | PENDING: PM merge and commit after `wp8-final-e` and the requalification rebinding |
| Local full suite (code freeze) | PENDING: `.tmp/pm-scripts/full_suite.ps1` result at the final commit (an earlier full run on `84bd13d` was 7071 passed, 47 skipped, 88.21% coverage; it is not evidence for the final commit) |
| Windows plus Ubuntu CI | PENDING: one dispatch after the push, read once (decisions 118, 124, 141c) |
| P8 Astra audit | PENDING: `tasks/R2_P8_ASTRA_AUDIT_TASK.md` run after CI is green |
| Private comparison artifact | PENDING: see section 8 |

## 2. Work packages: what is merged, and on which commit

Commits are the merge or integration commits on local main. "Not located" means the drafting agent did not find a commit by subject search; the PM fills it from `tasks/IMPLEMENTATION_PLAN.md` or `implementation-notes.md`.

| Work package | Merged on main | Commit | Live status |
|---|---|---|---|
| WP0 baseline | yes | `91f4471` | n/a |
| WP1 dependency migration (Diffusers pin, runtime stack) | yes | not located | superseded by later requalifications |
| WP2 SDXL and SAM 3 requalification | yes | `b30ba65` | stale after later source changes; requalified in the final batches |
| WP3 FLUX.2 Klein default route | yes | `9423bb5` | requalified in the final batches |
| WP4 Qwen-Image-2.1 backend | yes | `cfca8a0` | requalified in the final batches |
| WP5 worker startup deadlines, FLUX at 1536x1024 | yes | `1b214b1` | requalified in the final batches |
| WP6 capability table | yes | not located | table in `docs/editors.md` needs the claim updates in section 7 |
| WP7 external OpenAI Images Edit routes | yes | `b5c934e` | CPU/contract only unless a served route report is cited |
| WP8 matched-editor harness (P7) | yes | `9ba5d14` (merge), docs `33b68e8` | PENDING: `wp8-final-e` report and verdict |
| WP9 Gemini VLM diagnostic arm | yes | `9d9b787`, ceiling `66f46bc` | cloud live, diagnostic only |
| WP10 VLM runtime settings and live requalification | yes (settings `9f68930`) | `9f68930`; live record `4683630` | GPU live: job `r2-wp10-final-20261004-1650-c`, outcome `not_completed` (truthful rejection); manifest `runs/wp10-final3/evidence-manifest.json` |
| WP11 deterministic composite | yes | not located | GPU live earlier under `runs/r2-wp11-live/` |
| WP12 independent services (A0-A2, B1-B2f, C) | yes | `448590e` (plan), `a5c4bb4` (deployment guide), `f017e1f` (last B2f rebind) | superseded by P4b and the final requalification |
| WP13 planner comparison tooling | yes | `736c179`, `14db151` | live phases B and C recorded earlier |
| D1/D4 Gemini ceiling and dead-branch cleanup | yes | `3533e93` | CPU |
| D2 Gemini reference-influence evidence | yes | `24a9da3`, two-reference revision `7aad9da` | cloud live: 3 of 6 D2 calls used; report `runs/d2-reference/diagonal-two/gemini-reference-influence.json` is not bound and `reference_support` stays 0 |
| D3 editor safetensors layouts | yes | `ca24b94` | CPU/synthetic fixtures; live loading of an absent layout `not_run` |
| D5 Linux containment | yes | `4a6b8b3` | Linux live `not_run` |
| D6 composite rules | yes | `386024b` | CPU |
| D7a/D7b knowledge mutations and SPA | yes | `1d33f58`, `fc1e3e8` | CPU and browser E2E (copied-source) |
| Planner attribute-to-entity bindings | yes | `1e739e3` (code `3510eb4`); live fix `3e97678` (branch `c2427de`) | WP10 planned successfully after the fix |
| B3 TLS qualifier and CA block | yes | `c5d3ad0`, `b9cef6a` | CPU |
| P4a qualification tooling | yes | `c0b8b96` | CPU |
| P4b live requalification | yes | `84bd13d` (pushed earlier, CI green) | superseded by the final-batch rebinding |
| R-F1 deadline accounting | yes | `890e7ad` | CPU |
| P3 residual bundle | yes | `40b5696` | CPU |
| P6 B3 launcher | yes | `a9729ce` | B3 live failed once on the correction child; fix `e5937a5` merged; PENDING: final B3 live rerun |
| C2 missing-object placement and C2R residuals | yes | `c817263`, `e5d7119` | CPU; V08 grounding live check is part of WP8 (PENDING) |
| N1 placement modifiers | yes | `11f80c6` | CPU |
| F4 reviewed placement decisions | yes | `eb2c0e4` | CPU; live flows `not_run` |
| B3 ACL and qualifier-child key fixes | yes | `b089714`, `3c20b22` | CPU; fresh B3 live PENDING |
| WP8 watchdog telemetry, SAM service ownership | yes | `f7d87a7`, `56bc795` | live proof inside WP8 runs |
| Plural support preview (decision 142 A+C) | yes | `70fee65` | live proof: `wp8-final-d` support-preview, 26 of 26 rows |
| Ledger-level stronger-model simulation (decision 142) | yes | `4073166` | replay evidence only; see N054 |
| Plural decision codec fix | yes | `bb68894` | `wp8-final-d` execute smoke, 12 rows |
| Post-codec requalification | PENDING: `tasks/R2_CODEC_REQUAL_TASK.md` Attempt 1 and PM rebinding commit | PENDING | in flight under `runs/r2-final/20261005-140016/` (SDXL served, FLUX HTTP and FLUX served had finished; Qwen HTTP was running when this draft was written) |
| `wp8-final-e` full comparison | PENDING: WP8 operator run from `prepare` | PENDING | PENDING: report, candidate review, scores, delivery gate |

## 3. Evidence roots

All paths are under the ignored `runs/`. Nothing below may be rebound or rewritten.

| Root | Content | Status |
|---|---|---|
| `runs/r2-final/20261003-191432/` | SDXL and FLUX base and service reports, first final batch | still bound for `sdxl-base`, `sdxl-service`, `flux-base`, `flux-service` in `configs/dev.yaml` |
| `runs/r2-final/20261004-000830/` | phase A partial requalification | superseded |
| `runs/r2-final/20261004-191554/` | phase B3 requalification of 9 reports | superseded |
| `runs/r2-final/20261005-071500/` | single GPU requalification batch (Qwen 1536 chain, Qwen 2048, new `qwen-image-base-images-edit` route, FLUX/SDXL served) | bound for the Qwen reports |
| `runs/r2-final/20261005-140016/` | post-codec requalification (SDXL served, FLUX HTTP, FLUX served, Qwen HTTP) | in flight; PENDING: `chain-status.txt` final line and PM checker reruns |
| `runs/r2-final-b/`, `runs/r2-final-b2/`, `runs/r2-final-b3/` | phase B, B2 diagnostics and B3 live diagnostics | historical; B3 live failed once (correction child) |
| `runs/wp10-final/`, `wp10-final2/`, `wp10-final3/`, `wp10-final-pl/`, `wp10-reauth/` | WP10 attempts; `wp10-final3` is the completed run | `wp10-final3/evidence-manifest.json` (`c30f9e9f...`, 42 files) |
| `runs/d2-reference/diagonal-two/` | D2 two-reference Gemini experiment | not bound |
| `runs/r2-editor-comparison/wp8-final/` | abandoned (422, ceilings) | kept as evidence |
| `runs/r2-editor-comparison/wp8-final-b/` | abandoned (parent deadline too short) | kept as evidence |
| `runs/r2-editor-comparison/wp8-final-c/` | preliminary; stopped after SDXL execute (decision 142) | superseded, kept |
| `runs/r2-editor-comparison/wp8-final-d/` | prepare, plan, fork, support-preview, 12-row execute smoke | superseded by `wp8-final-e`, candidates not filed |
| `runs/r2-editor-comparison/wp8-final-e/` | the full comparison | PENDING: does not exist yet |
| `runs/r2-final-wp8/` or other final report root | WP8 `report` and `comparison.html` | PENDING: path chosen by the WP8 operator |

## 4. Open residuals (recorded, none hidden)

From `tasks/STATUS.md` and task acceptance sections at the base commit. Severity is as recorded there.

- **Semantics:** hypernym/synonym negation (decision 138b, design in the R3 semantic branch); visual-count truth; C13 `cap-version` falls outside the structure-name allowlist so a reviewed C13 ledger is removal-only (decision 144).
- **Ledger simulation:** obfuscated negation spellings are not detected; over-refusals accepted by decision 145 (malformed or OPAQUE structured prompts, XML with comments, CDATA, processing instructions or DOCTYPE, unbound `kind`).
- **Placement:** permanent placement job-graph retention; C07 gets no interaction envelope (two `one` regions); C04 refuses at `envelope_area_fraction_exceeded` 0.4285 against the 0.4 bound.
- **WP8 and planner quality:** Qwen3.5-2B planner failed trusted-ledger coverage on 7 parents (C01, C03, C07, C10, C12, json-lake, zh-mug), covered by reviewed Opus 5.5 simulated ledgers labelled replay evidence; verifier false negatives on preserved global requirements (WP10); SDXL failed the small recolor edit in WP10.
- **Evidence and harness:** D1 decision 145: the WP8-id Qwen refs-0 report is bound only in the ignored WP8 local profile; `fork_expectation` offers simulation to untrusted-ledger parents (fail-closed); the evidence worker depends on slot order (R-1 P3); SAM 256 px preview overlay is small (plural N1); opaque B3 setup-refusal log reason; `LESSONS_LEARNED` fixture-cleanup item (b3key T6 reverted).
- **Earlier residuals:** R-F1 is fixed; D7b pending-tuple loss on asset switch and conflict-create key reset; SAM exact-budget test; UNC and CA F2; Opus RESID3 notes; hash-scope test caching task chip; `dice`/`cacti` compound plurals (resolved by C2R G3, verify in `R2_C2R_RESIDUALS_TASK.md#acceptance`).
- **Environment:** ACL-locked Codex scratch directories under several `.tmp/worktrees/*` need the user's elevated takeown (decision 117); a partial list is in STATUS.
- **Not run:** Linux live, multi-GPU, real multi-host, container build and start (decision 23), H200 measurements, Qwen N = 3 at 1536 on 8 GB (failed admission, do not repeat), `qwen-image-2048` WP8 rows.
- PENDING: new residuals from `wp8-final-e` and the P8 audit.

## 5. User decisions 101 to 146 that shaped scope

Source: `tasks/STATUS.md` at the base commit and the PM memory index. The drafting agent read the text of the decisions marked "read"; the others are marked "index" (taken from the PM memory index) or "not read" and must be checked by the PM before quoting.

| Decision | Date | Effect on scope | Basis |
|---|---|---|---|
| 101 | 10-01 | Multi-agent routing, review and advisory policy (AGENTS.md section 13) | read |
| 102-104 | 10-01 | Not read by the drafting agent; 103 concerns the plan for the generation-separation section | not read |
| 105 | 10-01 | Audit remedies: D1/D4 before P4, Qwen reference qualification folded into P4, D3 and D5 inside R2, D6/D7 tasks | read |
| 106 | 10-01 | D3 loaders offline only, D2 at most 6 Gemini calls, planner binding contract, C2 after WP8 | read |
| 107 | 10-01 | Block cross-run CA, D2 live on Windows first, approved deletions | index |
| 108 | 10-01 | User away; PM decides, log as pending review | read |
| 109 | 10-01 | Delete `.tmp` as soon as work is done | read |
| 110 | 10-01 | Targeted mutation testing | read |
| 111 | 10-01 | No redundant verification | read |
| 112 | 10-01 | Single-pass review | read |
| 113 | 10-01 | Answers before a long absence; lean delivery | read (title only) |
| 114 | 10-02 | P4 budget A, D6 B plus mixed-strategy refusal, D7 implement, order P4a, D6, D7, P4b | index |
| 115 | 10-02 | D7 refuse loser, N1 rules, CI 60 min, CA F2 and strict ledger approved | index |
| 116 | 10-02 | D2 slot 2 non-qualifying, residuals before P4b, P4b GPU while away | index |
| 117 | 10-02 | Operator-test leftovers deleted; elevated takeown for locked `.tmp` | read |
| 118 | 10-02 | CI Ubuntu per push, Windows plus Ubuntu by dispatch, xdist `-n 2` | read |
| 119 | 10-02 | Fix R-F1 now | read |
| 120 | 10-02 | One cross-family reviewer unless high-risk | read |
| 121 | 10-02 | GPU only for key reports | read |
| 122 | 10-02 | Code first, GPU once at the end | read |
| 123, 124b | 10-02 | C2 placement semantics | read |
| 124 | 10-02 | Hold code pushes; one push and one CI run | read |
| 125 | 10-03 | WP8 excludes Qwen (superseded by 131) | read |
| 126 | 10-03 | C2 kept-host exemption | read |
| 127 | 10-03 | Final GPU batch and push allowed while away | read |
| 128 | 10-03 | Tier-4 budget Astra 3, Fable 2 | read |
| 129 | 10-03 | C2 residuals best effort | read |
| 130 | 10-03 | Bug-class discipline | read |
| 131 | 10-03 | Qwen-Image-2.1 at the end of the final batch | read |
| 132 | 10-03 | Escalation limits; PM may publish WP8 as a private artifact | read (partial) |
| 133, 134 | 10-03 | Gemini via `agy`: reviewer, then implementer for easy and medium work | read |
| 135 | 10-03 | Claude-scarce mode (ended by 140) | read |
| 136 | 10-03 | Before going away; (a) not needed | read (partial) |
| 137 | 10-03 | N1 before GPU; F4 via WP8 reviewed-plan fork | read |
| 138 | 10-03 | Keep Astra; hypernym negation residual; QA never FAILs on trivial bugs | read |
| 139 | 10-04 | Fix planner binding and B3 ACL; `job_timeout_seconds` ceiling stays 86,400 (139c revised) | read |
| 140 | 10-04 | Claude quota reset; normal ladder | read |
| 141 | 10-04 | PM reviews WP8 gates; Qwen in WP8; push, CI, P8 and private artifact allowed while away | read |
| 142 | 10-05 | Evaluation-only profiles; ledger-level simulation; plural support A plus C; Qwen 0-reference requalification; WP8 rerun | read |
| 143 | 10-05 | Per-segment negation taint; escalation; Gemini replaces blocked Sol reviewer; structure-name allowlist | read |
| 144 | 10-05 | Widened structure-name allowlist; C13 residual accepted | read |
| 145 | 10-05 | Over-refusals accepted; D1 stands | read |
| 146 | 10-05 | Parallel branches per task; CPU branches merge after the R2 push and green CI as one R3 batch | read |

## 6. Results the final step must insert (all PENDING)

| Result | Produced by |
|---|---|
| Post-codec requalification table (report, SHA-256, wall time, peak VRAM, peak RSS) | PENDING: `tasks/R2_CODEC_REQUAL_TASK.md` Attempt 1 |
| `check_evidence_composition` and `verify_evidence_bindings` exit codes on the final `configs/dev.yaml` | PENDING: PM rerun after rebinding |
| Final B3 live outcome (six services, teardown) | PENDING: B3 rerun on the merged correction fix |
| `wp8-final-e` accounting, scoring, lifecycle and delivery gates | PENDING: WP8 `report`, PM sample scoring |
| Per-case candidate verdicts for SDXL, FLUX and Qwen-Image (14 cases plus plural rows) | PENDING: `wp8-final-e` candidate review |
| V08 grounding check result and the `approved_scope` decision for dev | PENDING: `wp8-final-e` (set only if it passes, decision 124b) |
| Qwen-Image WP8 rows | PENDING: include-mode run after the SDXL and FLUX families are sealed (decision 141b) |
| Local full-suite result at the final commit | PENDING: PM full suite |
| CI run id and conclusion on Windows and Ubuntu | PENDING: PM dispatch |
| Astra audit verdict and findings | PENDING: P8 run |
| Gemini calls used (R2 total against the cap of 50) | PENDING: ledger read by project Python, never by opening `.secrets/` |
| GiB reclaimed and cleanup leftovers | PENDING: PM cleanup after CI is green |

## 7. Release-claim inventory (README and docs, checked at `981bd53`)

Each row is a sentence that states or implies an R2 result. "Evidence" is what the committed record shows now. The proposed wording has a `PENDING` slot wherever a number or verdict is not known yet. The PM applies these after `wp8-final-e`; this task does not edit README or `docs/`.

| # | File:line | Current claim | Evidence now | Update trigger | Proposed wording |
|---|---|---|---|---|---|
| 1 | `README.md:3` | Plural targets use a pre-debit SAM preview; "live editor quality remains a separate acceptance gate". | True at the time. Live preview ran in `wp8-final-d` (26 of 26 rows). | `wp8-final-e` report | Append: "Live support-preview ran on 26 rows in `wp8-final-d`; the `wp8-final-e` quality verdict is PENDING: WP8 report." |
| 2 | `README.md:5` | Decision 142 ledger replacement: "the affected phase A requalification remains pending". | Stale: 9 reports regenerated (`20261005-071500`); post-codec batch in `20261005-140016`. | Post-codec requalification finishes and is rebound | "Phase A requalification passed in `runs/r2-final/20261005-071500/` and `runs/r2-final/20261005-140016/` (both checkers exit PENDING: PM rerun)." |
| 3 | `README.md:7` | B3 launcher: "live execution and independent review remain PM-owned." | B3 live failed once (correction child `owned_child_setup_refused`); fix `e5937a5` merged. | Final B3 live rerun | "B3 live: PENDING: final rerun result. The first live run failed on the correction child extension fields (fixed in `e5937a5`); teardown was proven." |
| 4 | `README.md:9` | WP8: "CPU/source acceptance is pending final Opus review; all live phases are `not_run`." | Stale twice: the WP8 code was merged (`9ba5d14`) and live phases ran in `wp8-final-c` and `wp8-final-d`. | `wp8-final-e` | "WP8 is accepted in CPU/source scope and ran live in `wp8-final-e` (PENDING: verdict, accounting, scoring, lifecycle and delivery gates). Earlier runs `wp8-final`, `-b`, `-c`, `-d` are preliminary and kept as evidence." |
| 5 | `README.md:11` | Planner V11 bindings: "live planner quality and affected evidence require P5 requalification." | WP10 requalified live (`runs/wp10-final3/`); planner fix `3e97678`. | Now (no new run needed) | "Live planner requalification ran in WP10 (`runs/wp10-final3/`, manifest `c30f9e9f...`); the candidate outcome was `not_completed` and the verifier showed false negatives on preserved global requirements." |
| 6 | `docs/architecture.md:5` | WP8 harness: "Attempt 3 is accepted ... pending the single final Opus review. GPU live ... are `not_run`." | WP8 merged `9ba5d14`; live runs exist. | `wp8-final-e` | Replace the pending and `not_run` sentences with the same wording as row 4, plus "private publication: PENDING: PM artifact publication". |
| 7 | `docs/architecture.md:19` | F4: "accepted in CPU/source scope ... pending the single final Opus review." | STATUS: F4 merged `eb2c0e4` after Sol READY, Gemini READY and the final Opus READY. | Now | "F4 was merged as `eb2c0e4` after Sol 6.1, Gemini and the single final Opus 5.5 review all returned READY; live flows remain `not_run`." |
| 8 | `docs/editors.md:3` | WP8: "accepted in CPU/source scope pending final Opus review; every live phase is `not_run`." | Same as row 6. | `wp8-final-e` | Same wording as row 4 (keep the sentences on dilation and recovered rows). |
| 9 | `docs/editors.md:255` | WP12-B2 SDXL re-run is "now bound in `configs/dev.yaml`" under `runs/r2-wp12b2/`. | `configs/dev.yaml` binds `runs/r2-final/...` (lines 227, 579, 581). | Post-codec rebinding committed | Change to "was bound until the R2 final requalification; current bindings are under `runs/r2-final/` (see the evidence table in the R2 final report)." |
| 10 | `docs/editors.md:480` | The "WP12-B2f G1 base report remains bound in `configs/dev.yaml`". | Qwen 2048 base is bound to `runs/r2-final/20261005-071500/qwen-base-2048/` (dev.yaml:1019). | Now | "The Qwen 2048 base report is bound to `runs/r2-final/20261005-071500/qwen-base-2048/`; the WP12-B2f G1 report is historical." |
| 11 | `docs/editors.md:484-485` | Table rows labelled "(WP12-B2f G1, bound)" and "(post-D76 G1, bound)". | dev.yaml:447 and 1019 bind other reports. | Now | Relabel both "(historical)" and add current rows pointing at the `runs/r2-final/` reports with SHA-256 PENDING: PM from the checker. |
| 12 | `docs/gpu-execution.md:132` | "Each CLI live phase ... is `not_run` live in this acceptance." | Live phases ran in `wp8-final-c` and `wp8-final-d`. | `wp8-final-e` | "`plan`, `fork`, `support-preview` and `execute` ran live in `wp8-final-d` (smoke) and `wp8-final-e` (PENDING: phase list and teardown receipts). `candidate-review` ran in PENDING: `wp8-final-e`." |
| 13 | `tests/CPU_GPU_TEST_PLAN.md:17` | "Every command below is `not_run` against a live WP8 run in this documentation acceptance." | Same as row 12. | `wp8-final-e` | Replace with the actual run list; keep the sentence that CPU/source acceptance does not establish quality or CI. |
| 14 | `tests/CPU_GPU_TEST_PLAN.md:35` | Example run root `runs/r2-editor-comparison/wp8-final`. | That root was abandoned (422 ceilings). | `wp8-final-e` | Use `wp8-final-e` (or a placeholder `<new-run-id>`) in the example. |
| 15 | `tests/CPU_GPU_TEST_PLAN.md:84` | "No publication means delivery `not_run`." and "runtime tests were not rerun for this docs-only ..." | Publication has not happened. | Private artifact published | Add: "Delivery: PENDING: PM private publication of the packet; recorded only after the exact packet is verified." |

Checked and not changing: `README.md:42-45` (D5 Linux live `not_run` remains true), `docs/upstream-integration.md:27` (correctly says `wp8-final-c` must not be rewritten), `docs/deployment.md` container `not_run` lines (decision 23 unchanged), `docs/gpu-execution.md:5` and `:13` (describe the preview contract, not a result).

Count: 15 rows. Rows 5 and 7 can be applied now; rows 2 and 9 to 11 after the rebinding commit; rows 1, 3, 4, 6, 8, 12 to 15 after `wp8-final-e`, the B3 rerun and publication.

Not checked: other `docs/note/*.md` and `tasks/*.md` records (history, not release claims) and `docs/editors.md` figures from earlier runs that are labelled historical or superseded.

## 8. Private artifact plan (decision 141c)

Decision 141c lets the PM publish the WP8 comparison as a private artifact. Proposed contents, all text or derived reports:

- this R2 final report (English skeleton filled) and `comparison.html` from the WP8 `report` command;
- the WP8 report JSON and the packet manifest that the CLI rechecks;
- evidence manifests: `runs/wp10-final3/evidence-manifest.json`, the `check_evidence_composition` and `verify_evidence_bindings` outputs, the candidate manifests the WP8 CLI writes;
- the requalification table (report path, SHA-256, wall time, peak VRAM, peak RSS) and the CI run summary;
- the Astra audit report once it exists;
- per-case verdict tables and the labelled stronger-model simulation lineage (Opus 5.5 `stronger_model_simulation`, replay evidence).

It must not contain secrets or anything from `.secrets/`, model weights or caches, request payloads with keys, or private source images, unless the user approves. Candidate images derive from the WP8 fixture sources; whether those fixtures count as private is an open question below. No file is placed in the artifact by the drafting agent.

### Open questions (recorded, not asked)

1. Are the WP8 fixture source images and the generated candidates private images, or may a comparison page embed downsized candidates? Default proposal: tables and hashes only, no images, until the user approves.
2. Should the artifact include the Opus 5.5 simulated ledgers and decision packets verbatim (they contain prompt text) or only their hashes and lineage?
3. Which commit hash is quoted as "R2": the push commit, or a docs-only commit after CI?
4. Should Qwen-Image WP8 rows run in `wp8-final-e` (decision 141b says yes) if the post-codec requalification leaves any Qwen report stale?
5. Does the user want the Vietnamese chat report to list all 146 decisions or only those shaping scope (this draft lists all with effect)?
6. Decisions 102 to 104 were not read by the drafting agent; the PM should confirm their effect before quoting them.
7. Locked scratch directories need the user's elevated takeown before the final cleanup report can claim zero leftovers.

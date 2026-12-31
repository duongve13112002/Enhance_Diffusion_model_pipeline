> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 final report draft (decision 146 handoff preparation, closed out 2026-10-07)

Prepared 2026-10-05 against main `981bd53` (local; `origin/main` was `05aa1d8`). The PM writes the Vietnamese chat report from this record after P8 and the Ubuntu CI result. Facts below come from `git log`, `tasks/STATUS.md`, the task files, the on-disk `runs/` directory names and, where marked, hashes recomputed while writing. Every result that does not exist yet is `PENDING: <what produces it>`. Nothing here is a measurement made by a drafting agent.

PM update 2026-10-06 (after the CI failure on `06830a2`, the harness and CI fixes, the post-merge requalification, `wp8-final-q` and the B3 best-effort merge): rows that changed are marked "(updated 10-06)".

Close-out update 2026-10-07 (documentation implementer, Claude Code, Sonnet 5.5, on branch `r2-closeout-docs-20261007`, base `4dda173`): rows that changed are marked "(updated 10-07)". This update fills the delivery state, the CI history through run 37551919831, the B3 single-GPU outcome and decision 152, the decisions through 162 (R3-only decisions are tagged R3), the residuals and the release-claim inventory. It touches no code, configuration, `runs/` or rules file. R3 work is listed separately in section 9 and is not part of R2.

## 1. Delivery state

| Item | State |
|---|---|
| Main HEAD at first drafting | `981bd53` (local, unpushed) |
| Pushed head (updated 10-07) | `4dda173` equals `origin/main` (the local remote-tracking ref, read 2026-10-07). The main checkout's local `main` is ahead at `1c091f9`; those commits come after this task's base and were not read. |
| First R2 push | `05aa1d8..06830a2` pushed to `origin/main` on 2026-10-06 (162 commits by `git rev-list --count 05aa1d8..06830a2`, P8 audit F4; the push-time record said 161; outgoing diff checked: no `.secrets/`, `models/`, `runs/`, `.tmp/` path, weight or image file, no blob over 1 MB). CI run `37387858647` on `06830a2`: FAILED (section 6). |
| Second R2 push (updated 10-07) | `06830a2..de33caf`, 47 commits (outgoing diff checked as above). CI run `37446467035` (Windows plus Ubuntu): FAILED. |
| Third R2 push (updated 10-07) | `de33caf..6e1ccc7`, 13 commits (CI fix 2 and its requalification rebinding). The push run `37479964298` was cancelled by the CI concurrency group; dispatch `37479964155` on `6e1ccc7`: FAILED. |
| Later pushes (updated 10-07) | CI covered `d8bfba4`, `94cdafb`, `d3d361d` and `4dda173`. `tasks/STATUS.md` records the commit of each CI run but not every push boundary, so none is claimed here. `origin/main` is `4dda173`. |
| Final commit of the R2 code (updated 10-07) | `4509d00` (CI fix 4, tests only). Since the rebinding commit `6e1ccc7`, `git diff --stat 6e1ccc7 4dda173 -- src scripts configs contracts prompts` is empty (checked by this task), so the evidence bindings made at `6e1ccc7` were not staled. The only later non-record changes are six test files and `.github/workflows/cpu-ci.yml` (Ubuntu job limit, `d3d361d`). `4dda173` is the pushed head; `4509d00..4dda173` changes only `tasks/STATUS.md` and `tasks/LESSONS_LEARNED.md`. Which hash the Vietnamese report quotes as "R2" remains the PM's choice (open question 3); this record recommends `4509d00` as the last R2 code commit before P8 and `4dda173` as the head the Ubuntu run covers. (updated 10-08) The P8 audit ran at the later docs-only head `ffb759b`; the R2-P8FIX code fixes come after it (section 1, P8 audit row). |
| Local full suite (code freeze) | On `65d748a`: 13067 passed, 49 skipped, 3 failed, coverage 88.66% (gate 85), 55 min, one worker. Two failures were stale test expectations behind decisions 139 and 142, fixed test-only in `06830a2` (164 affected tests pass); one was a timing-sensitive B3 test double that passed in isolation (residual R3-T1, later fixed test-only by CI fix 3, see section 4). See `tasks/STATUS.md` "R2 code freeze". |
| Windows plus Ubuntu CI (updated 10-08) | Windows is green on run `37528867756` (`94cdafb`) and run `37551919831` (`d3d361d`, dispatch). Ubuntu is green on run `37556172005` attempt 2 (`4dda173`): main pass 12754 passed, 181 skipped; serial_lifecycle 633 passed, 13 skipped; coverage 88.36%. Attempt 1 failed one intermittent `add_artifact` publication race (fail-closed), tracked as R3-STORE-1 (`tasks/STATUS.md`). |
| P8 audit (updated 10-08) | Done by Astra (user decision 163 superseded the Fable assignment of decision 152) at `ffb759b`: `tasks/R2_P8_ASTRA_AUDIT_REPORT.md`, verdict NOT READY with F1-F2 (P2 code), F3 (P2 report wording) and F4-F5 (P3). F1 and F2 were fixed in R2-P8FIX (`tasks/R2_P8FIX_TASK.md`; attempt 5 READY from Gemini, Sol 6.1 and the final Opus 5.5 review; the PM fixed the Opus P3 F1 and Gemini reviewed it READY). The fix is accepted on branch `r2-p8fix-20261007` (`4bc3f0e`) but not on `main`: a trial merge (2026-10-08) passed lint and mypy on both platforms, and `check_evidence_composition` then failed 8 Images Edit routes of `configs/dev.yaml` with "implementation files changed since it ran: concurrency.py, correction_api.py, editor_service.py, sam3_service.py". Merging would stale the bound R2 evidence, so the branch merges with the R3 batch, which requalifies those scopes (PM decision pending user review, same reasoning as R3-STORE-1). F3 was fixed in `dfebd3e`; F4 by the PM at the R2 close-out (this report, `docs/deployment.md`, `docs/note/README.md`); F5 (a repository-wide `*.local.yaml` ignore rule) is applied with the R3 batch push, because a `.gitignore` change starts a full CI run (no tracked `*.local.yaml` exists, `git ls-files`, 2026-10-08). All 14 dev-profile bindings and both WP8 freezes and packets matched their recorded hashes at `ffb759b`. |
| Private comparison artifacts | `wp8-final-e` report v001: https://claude.ai/artifact/KDXwv5bfdmvDY5jV8gZfRz (receipt `fd53ddce…`). (updated 10-06) `wp8-final-q` report v001: https://claude.ai/artifact/5UBgrjGXr42GmwN8F3aVLG (receipt `5b1909d2…`). Both receipt hashes were recomputed from the files on 2026-10-07 and match. (updated 10-08) The R2 close-out artifact (decision 147): https://claude.ai/artifact/JrLAnrj4aUEvVCP8FqjsAR (private; built by `.tmp/pm-scripts/build_r2_artifact.py` from this report and the WP8 review packets; it links the two WP8 packets for the candidate images and carries the 14 simulated-ledger packets verbatim). |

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
| WP6 capability table | yes | not located | table in `docs/editors.md`; its claim updates are applied (section 7) |
| WP7 external OpenAI Images Edit routes | yes | `b5c934e` | CPU/contract only unless a served route report is cited |
| WP8 matched-editor harness (P7) | yes | `9ba5d14` (merge), docs `33b68e8` | GPU live in `wp8-final-e`: report v001, scoring complete, run accounting and lifecycle incomplete. (updated 10-07) Reduced Qwen rerun `wp8-final-q`: report v001, scoring and lifecycle complete, run accounting incomplete (section 6) |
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
| P6 B3 launcher (updated 10-07) | yes | `a9729ce` | B3 live failed three times and is not qualified on one 8 GB GPU (decision 152b): first on the correction child (fixed in `e5937a5`, proven live), then at the probe stage (`probe_refused`, VLM model load refused), then in the `best_effort` single-GPU run (`boundary_refused`); section 6 |
| C2 missing-object placement and C2R residuals | yes | `c817263`, `e5d7119` | CPU; the live grounding gate in `wp8-final-e` returned `c2_grounding_gate_not_passed` and closed the C02 and C05 placement rows, so `approved_scope` stays unchanged in dev (decision 124b) |
| N1 placement modifiers | yes | `11f80c6` | CPU |
| F4 reviewed placement decisions | yes | `eb2c0e4` | CPU; live flows `not_run` |
| B3 ACL and qualifier-child key fixes | yes | `b089714`, `3c20b22` | proven live in the final B3 rerun (all six services passed the keyed TLS boundary checks) |
| WP8 watchdog telemetry, SAM service ownership | yes | `f7d87a7`, `56bc795` | live proof inside WP8 runs |
| Plural support preview (decision 142 A+C) | yes | `70fee65` | live proof: `wp8-final-d` support-preview, 26 of 26 rows |
| Ledger-level stronger-model simulation (decision 142) | yes | `4073166` | replay evidence only; see N054 |
| Plural decision codec fix | yes | `bb68894` | `wp8-final-d` execute smoke, 12 rows |
| Post-codec requalification | yes | `4f1d763` (rebinding) | GPU live PASS: 8 stale reports regenerated under `runs/r2-final/20261005-140016/`, both checkers exit 0 (`tasks/R2_CODEC_REQUAL_TASK.md`); no dev binding to this root remains (section 3) |
| `wp8-final-e` full comparison | yes (records) | `c4beeec`, `41be2db`, `4f3b618`, `f398d2b`, `6fe6b52` | GPU live: report v001 delivered privately; see section 6 |
| CI fix 1 (PowerShell module path, platform doubles, decoder depth) | yes | `d20499e` (branch `44b6489`) | CPU; fixed the run `37387858647` failures it targeted; further CI fixes followed (rows below) |
| WP8 harness fix (decision 149) | yes | `61eecac` (attempt 3 `9100411`) | CPU; Sol round-3 F1/F2 fixed by the B3 best-effort task |
| Post-merge requalification | yes | `tasks/R2_HARNESS_REQUAL_TASK.md`; test fix `041eaba` | GPU live PASS: 8 reports under `runs/r2-final/20261006-031449/`, both checkers exit 0; the seven reports it bound were staled again by CI fix 2 |
| `wp8-final-q` reduced Qwen rerun (decision 150) | yes (records) | `543c0e9`, `3499c58` | GPU live: sealed, scored, report v001 delivered privately; see section 6 |
| B3 `lease_budget_policy: best_effort` (decision 150) (updated 10-07) | yes | `72dcfbe` (branch `642e982`) | CPU; single-GPU live rerun done: FAILED `boundary_refused`, B3 not qualified on one 8 GB GPU (section 6) |
| CI fix 2: code-page-independent ACL path transport, DACL-only restriction, SID spelling binding, CI gate headings, gated B3 sampling double (updated 10-07) | yes | `9a4e30e` (branch commits `bbcc99d`, `442452f`) | CPU; Sonnet 5.5 implementer, two attempts; Opus 5.5 and Sonnet 5.5 both READY on the delta; the Windows ACL failures of run `37446467035` did not recur in run `37479964155` |
| CI fix 2 requalification (updated 10-07) | yes | `6e1ccc7` (rebinding) | GPU live PASS: 7 stale reports regenerated under `runs/r2-final/20261006-122105/`, both checkers exit 0, 549 of 549 targeted tests pass (`tasks/R2_CIFIX2_REQUAL_TASK.md`) |
| Test-only hang bounds (updated 10-07) | yes | `d8bfba4` | CPU; named bound constants for load-sensitive waits in three test files; no assertion changed |
| CI fix 3: B3 harness wall-clock bounds held at guard values (updated 10-07) | yes | `9667122` (branch commits `ed132b6`, `3f5feb3`) | CPU, test-only; one fresh sonnet-qa-high reviewer accepted the delta after the PM fixed F1, R1, R2 and R7 |
| Ubuntu CI job limit 90 minutes (decision 159a) (updated 10-07) | yes | `d3d361d` | CI configuration (`.github/workflows/cpu-ci.yml`); Windows keeps 60 |
| CI fix 4: wait for the complete marker text in two Linux lifecycle tests (updated 10-07) | yes | `4509d00` | CPU, test-only; accepted by one fresh opus-qa-high reviewer; proven on Ubuntu by run `37556172005` attempt 2 (serial_lifecycle 633 passed) |
| R2-P8FIX: P8 audit F1/F2 (updated 10-08) | no: accepted on `r2-p8fix-20261007` (`4bc3f0e`), merges with the R3 batch | `4bc3f0e` | CPU; it stales 8 served Images Edit bindings of `configs/dev.yaml`, requalified in the R3 batch (section 1) |

## 3. Evidence roots

All paths are under the ignored `runs/`. Nothing below may be rebound or rewritten.

| Root | Content | Status |
|---|---|---|
| `runs/r2-final/20261003-191432/` | SDXL and FLUX base and service reports, first final batch | still bound for `sdxl-base`, `sdxl-service`, `flux-base`, `flux-service` in `configs/dev.yaml` |
| `runs/r2-final/20261004-000830/` | phase A partial requalification | superseded |
| `runs/r2-final/20261004-191554/` | phase B3 requalification of 9 reports | superseded |
| `runs/r2-final/20261005-071500/` | single GPU requalification batch (Qwen 1536 chain, Qwen 2048, new `qwen-image-base-images-edit` route, FLUX/SDXL served) | (updated 10-07) still bound in `configs/dev.yaml` for the Qwen 1536 base and service reports and the Qwen 2048 base report; its served routes were replaced by later roots |
| `runs/r2-final/20261005-140016/` | post-codec requalification (8 reports: SDXL served, FLUX HTTP and served, Qwen HTTP, refs-2, refs-0 base, WP8-id refs-0, 2048) | (updated 10-07) superseded: `configs/dev.yaml` at `4dda173` binds no report under this root |
| `runs/r2-final-b/`, `runs/r2-final-b2/`, `runs/r2-final-b3/` | phase B, B2 diagnostics and B3 live diagnostics | historical; B3 live failed once (correction child) |
| `runs/r2-final-b3r/20261005T220556Z/` and `runs/b3-20261005t220639-a75514dcc1a3ddf4/` | final B3 live rerun (service and HTTP qualification reports, VLM and correction logs) | failed `probe_refused`; report `.tmp/b3l/reports/final-b3r-live-20261005T220556Z.json` (`c74f268b…`, recomputed 2026-10-07); hashes in `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Part 3 |
| `runs/r2-final-b3be/20261006T093724Z/` and `runs/r2-final-b3be/20261006T094054Z/` (updated 10-07) | B3 best-effort single-GPU runs: the first failed `unexpected_exception` before any service started (stale SDXL evidence in the tracked example); the second is the corrected run, `boundary_refused` | historical; reports under the ignored `.tmp/b3-best-effort/reports/`: `b3be-live-20261006T093724Z.json` (`7c2429fd…`) and `b3be-live2-20261006T094054Z.json` (`c6fcd7ad…`), both recomputed 2026-10-07 and matching the task file; these `.tmp` files are not under `runs/`, so a PM cleanup must archive them first (`tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Parts 4 and 4b) |
| `runs/wp10-final/`, `wp10-final2/`, `wp10-final3/`, `wp10-final-pl/`, `wp10-reauth/` | WP10 attempts; `wp10-final3` is the completed run | `wp10-final3/evidence-manifest.json` (`c30f9e9f...`, recomputed 2026-10-07 and matching; the 42-file count was not recomputed) |
| `runs/d2-reference/diagonal-two/` | D2 two-reference Gemini experiment | not bound |
| `runs/r2-editor-comparison/wp8-final/` | abandoned (422, ceilings) | kept as evidence |
| `runs/r2-editor-comparison/wp8-final-b/` | abandoned (parent deadline too short) | kept as evidence |
| `runs/r2-editor-comparison/wp8-final-c/` | preliminary; stopped after SDXL execute (decision 142) | superseded, kept |
| `runs/r2-editor-comparison/wp8-final-d/` | prepare, plan, fork, support-preview, 12-row execute smoke | superseded by `wp8-final-e`, candidates not filed |
| `runs/r2-editor-comparison/wp8-final-e/` | the full comparison: sealed manifest `0db450d0…`, 130 rows, 25 generation debits, scores (57) and adjudications (2), `reports/v001/` (`report.json`, `comparison.html`, `artifact-packet/`, `delivery-receipt.json` `fd53ddce…`) | the R2 WP8 result; manifest and receipt hashes recomputed 2026-10-07 and matching |
| `runs/wp8-inputs/` | primary score imports (`…-base.json` `ee8ce042…`, `…-qwen.json` `024a6b8a…`) and the PM sample scores and adjudications; (updated 10-06) `wp8-final-q-primary-scores.json` `25717db1…`, `wp8-final-q-pm-scores-and-adjudications.json` `ff0cf023…` (both recomputed 2026-10-07 and matching) | input records for `wp8-final-e` and `wp8-final-q` |
| `runs/r2-final/20261006-031449/` (updated 10-06) | post-merge requalification, 8 reports (7 stale after the CI and harness fixes, plus the WP8-id Qwen refs-0 report) | (updated 10-07) the seven were staled again by CI fix 2 and replaced; no `configs/dev.yaml` binding to this root remains. The WP8-id refs-0 report (`qwen-wp8-images-edit`) is the one the `wp8-final-q` Qwen admission cites (`tasks/R2_QWEN_RERUN_TASK.md`); per decision 145 D1 it belongs to the ignored WP8 profiles, not to `configs/dev.yaml` (the contents of the ignored profiles were not read) |
| `runs/r2-final/20261006-122105/` (updated 10-07) | CI fix 2 requalification, 7 reports: SDXL served, FLUX HTTP and served, Qwen HTTP, Qwen refs-2 served, Qwen refs-0 base served, Qwen 2048 served; SHA-256 table in `tasks/R2_CIFIX2_REQUAL_TASK.md` (FLUX HTTP `d8a3a1de…` and SDXL served `298cfd33…` recomputed 2026-10-07 and matching) | bound in `configs/dev.yaml` (16 evidence lines); both checkers exit 0 (PM rerun, 2026-10-06) |
| `runs/r2-editor-comparison/wp8-final-q/` (updated 10-06) | reduced Qwen rerun: manifest `70d6e937…` (recomputed 2026-10-07), 39 rows, 13 generation debits, 22 emitted images, `reports/v001/` (receipt `5b1909d2…`) | the R2 Qwen-Image WP8 result; `wp8-final-e` stays the base result |

## 4. Open residuals (recorded, none hidden)

From `tasks/STATUS.md` and task acceptance sections. Severity is as recorded there. Residuals that belong only to R3 work are in section 9.

- **Semantics:** hypernym/synonym negation (decision 138b, design in the R3 semantic branch); visual-count truth; C13 `cap-version` falls outside the structure-name allowlist so a reviewed C13 ledger is removal-only (decision 144).
- **Ledger simulation:** obfuscated negation spellings are not detected; over-refusals accepted by decision 145 (malformed or OPAQUE structured prompts, XML with comments, CDATA, processing instructions or DOCTYPE, unbound `kind`).
- **Placement:** permanent placement job-graph retention; C07 gets no interaction envelope (two `one` regions); C04 refuses at `envelope_area_fraction_exceeded` 0.4285 against the 0.4 bound.
- **WP8 and planner quality:** Qwen3.5-2B planner failed trusted-ledger coverage on 7 parents (C01, C03, C07, C10, C12, json-lake, zh-mug), covered by reviewed Opus 5.5 simulated ledgers labelled replay evidence; verifier false negatives on preserved global requirements (WP10); SDXL failed the small recolor edit in WP10.
- **Evidence and harness:** D1 decision 145: the WP8-id Qwen refs-0 report is bound only in the ignored WP8 local profile; `fork_expectation` offers simulation to untrusted-ledger parents (fail-closed); the evidence worker depends on slot order (R-1 P3); SAM 256 px preview overlay is small (plural N1); opaque B3 setup-refusal log reason; `LESSONS_LEARNED` fixture-cleanup item (b3key T6 reverted).
- **Earlier residuals:** R-F1 is fixed; D7b pending-tuple loss on asset switch and conflict-create key reset; SAM exact-budget test; UNC and CA F2; Opus RESID3 notes; hash-scope test caching task chip; `dice`/`cacti` compound plurals (resolved by C2R G3, verify in `R2_C2R_RESIDUALS_TASK.md#acceptance`).
- **Environment:** ACL-locked Codex scratch directories under several `.tmp/worktrees/*` need the user's elevated takeown (decision 117); a partial list is in STATUS.
- **Not run:** Linux live, multi-GPU, real multi-host, container build and start (decision 23), H200 measurements, Qwen N = 3 at 1536 on 8 GB (failed admission, do not repeat), `qwen-image-2048` WP8 rows.
- **From `wp8-final-e` (R3 batch):** a row-level server refusal (HTTP 422 `prompt_too_long`) is classified as `watchdog_triggered telemetry_unavailable` and stops the phase; an HTTP 409 at candidate review stops the phase; the release check fails with an empty board when host available memory drops 1.13 GB for 60 s; a first-row stop leaves the step baseline `calibrating`, so a resume closes the family; the Qwen job-level deadline has no slack for about 283 s of generation on 8 GB; `select-dilation` ran before scoring and froze an empty selection (dilation `not_run`). (updated 10-07) The harness fix of decision 149 (`61eecac`) changed the family-stop handling, the terminal missing-baseline sealing and the pre-debit deadline check, and the `wp8-final-q` release check stayed clean. Durable editor input refusals (such as `prompt_too_long`) now settle only their own row, and a 422 `candidate_review_invalid` settles a row only after a store re-read, on the unmerged R3 branch `r3-wp8-resid-20261006` (R3-W, residuals N6-N8); the cause of the HTTP 409 recorded for C06 in `wp8-final-e` stays unexplained.
- **From the final B3 rerun:** VLM model load refused with six services on one 8 GB GPU (reasoned; no per-service VRAM trace); the redacted `probe_refused` hides which probe failed (N5: add a per-probe sub-reason).
- **From the code freeze (updated 10-07):** R3-T1, the B3 test double `test_probe_setting_override_applied` was timing-sensitive under full-suite load (5-250 ms fixture deadlines). It failed again on the Windows leg of run `37446467035` and the B3 harness flake class on run `37489438993`; CI fix 3 (`9667122`) holds those bounds at guard values. Windows was green on runs `37528867756` and `37551919831`. This is fixed in test code; it is not a source change.
- **Corrected Qwen deadline root cause (updated 10-06):** the `wp8-final-e` "job-level deadline" diagnosis was wrong. The Images Edit and Gemini routes put the 300 s support deadline on the whole correction pipeline, so Qwen C01 and C10 timed out at `result_gate` after about 306-311 s although the candidate budget was 1620 s (RCA `.tmp/wp8-operator/qwen-timeout-rca.md`). Fixed in R3-T on `r3-deadline-20261006` (accepted at `a5aa8d0`; merges in the R3 batch, with a requalification of the Images Edit scopes). Until then `wp8-final-q` keeps `run_accounting: false` because C01 and C10 stop at `candidate_outcome_not_retry_safe`, which the R3-T change adds to the report allowlist.
- **From `wp8-final-q` (updated 10-06):** `deterministic_composite` clips Qwen's whole-frame regeneration at the support rectangle (C01, C07, C12), so only C10 final stays acceptable after composite (PM analysis, reasoned). The user's response is the R3 preservation redesign (decision 153), not an R2 change.
- **From the CI fix (updated 10-06):** request admission has no depth bound matching the stored-JSON bound (fails closed); the native PowerShell child updates `StartupProfileData-NonInteractive`; depth guards for the remaining parsers are in R3-D (accepted on its branch; residual R3-D-G1: reflective parser acquisition escapes the static inventory gate).
- **From CI fix 2 (updated 10-07):** that the GitHub runner account is RID 500 is reasoned (the Windows job now prints `whoami /user`; that log line was not read for this record). Windows has been green on two later runs.
- **From the B3 rerun setup (updated 10-06):** the tracked `configs/services/editor-sdxl-b3-single-gpu.example.yaml` binds stale SDXL base evidence, and the launcher dry run does not check evidence currency, so the first live attempt failed with `unexpected_exception` before any service started (operator setup). Moved to R3 by decision 152b.
- **From the B3 best-effort live run (updated 10-06; decision 152b, 10-06):** a generic transport exception maps to the top-level `boundary_refused` (`b3_cluster_smoke.py:1564-1566`), which hides that the VLM never loaded (reasoned); the editor-0 `service_http_refused` cause is unresolved; the report has lease-timeout counters but no wait or hold durations; a completed single-GPU job needs a longer `service_lease_timeout_seconds.vlm` (30 s now) or fewer co-resident services. Decision 152b moves these four to R3.
- **From CI fix 4 (updated 10-07):** P3 residual, recorded for R3: the `finally` block at `tests/unit/test_b3_cluster_smoke.py:1625-1630` skips stopping the child when `close()` raises (the reviewer's wording; in the file, `process.close()` runs before `job.close()` and `owned.remove()` in the same block). The Ubuntu serial lifecycle step is also the slowest CI leg, and the Ubuntu runner speed varied between runs (about 36.5 minutes on run `37446467035`, over 60 minutes on three later runs); decision 159a raised only the Ubuntu job limit to 90 minutes.
- **From the P8 audit and R2-P8FIX (updated 10-08):** the `add_artifact` publication race (R3-STORE-1). R2-P8FIX residuals: after a native worker `Thread.start()` failure the scheduler and the SAM and editor services refuse all work and report unhealthy until a process restart (user-approved fail-closed design, decision 168), and a later `close()` reports the unstarted worker unverified; `sam3_process.py` and `editor_process.py` `_io_thread` start paths, the `errors[0]` aggregators and the `owned_services` Ctrl-C wrapping are unchanged; Opus notes N1-N7 in `tasks/R2_P8FIX_TASK.md` (N3: `SystemExit` or `KeyboardInterrupt` inside a scheduler worker ends that worker silently). `service_stop_timeout_seconds` is one budget for the whole close session, not per worker. Native OS-signal, process and GPU lifecycle of the fix are `not_run` (CPU doubles only).

## 5. User decisions 101 to 162 that shaped scope

Source: `tasks/STATUS.md` and the PM memory index. Rows 101 to 146 are as first drafted (the drafting agent read the text of the decisions marked "read"; the others are marked "index" or "not read" and must be checked by the PM before quoting). Rows 147 to 162 were read in `tasks/STATUS.md` at `4dda173` for this update. A row tagged **R3** concerns R3 work only and is not an R2 result; rows 158, 159 and 161 carry both an R2 and an R3 part. User decisions, PM decisions pending user review and evidence stay distinct: decision 152c and 159d approve the earlier PM decisions listed in those entries; no PM decision after 162 is recorded as approved here.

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
| 115 | 10-02 | D7 refuse loser, N1 rules, CI 60 min, CA F2 and strict ledger approved (the 60-minute Ubuntu limit was superseded by decision 159a) | index |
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
| 147, 148 | 10-05 | R2 artifact contains images and verbatim simulated ledgers; C07 relation envelope and semantic count/negation design choices | read |
| 149 | 10-06 | All pending PM decisions approved; reopen R2 to fix the Qwen WP8 harness and B3, rerun both, then push, CI, P8, R3 last | read |
| 150 | 10-06 | Reduced Qwen rerun; B3 `best_effort` lease policy and Sol F1/F2 fixed in R2; B3 live rerun on one GPU | read |
| 151 | 10-06 | User away; finish R2; parallel R3 work on worktree branches (merge in the R3 batch) | read |
| 152 | 10-06 | (a) P8 audit runs now with Fable 5.1 instead of Astra, because Codex is unavailable until 2026-10-10 (an Astra audit may still run later); (b) B3 live is recorded as not qualified on one 8 GB GPU, and the B3 residuals (dry-run evidence-currency check, opaque `boundary_refused`, editor-0 refusal cause, lease wait and hold durations) go to R3; (c) all PM decisions pending review up to then are approved (seal `wp8-final-q` as is; accept R3-D after round 3 with residual R3-D-G1; the R3-T scope expansion to `support_assembly.py`; Claude-only mode while Codex is unavailable; fix real CI defects and requalify rather than skip tests; no further B3 live run in R2) | read |
| 153 | 10-06 | **R3 only.** Preservation redesign: a deterministic `bounded_drift` check first, then a new `preservation_mode` default with Qwen on `native_only`; explicit evidence classes; an approved global edit may pass automatically; starts now on its own branch | read |
| 154 | 10-06 | **R3 only.** The FLUX.2 Klein Images Edit route also becomes `native_only` under R3-P; SDXL keeps `deterministic_composite` unless calibration says otherwise | read |
| 155 | 10-06 | **R3 only.** Automatic in-request retrieval from the prompt (per-keyword top-k above a threshold, caps, references named by image index); research and design before code | read |
| 156 | 10-06 | **R3 only.** Mixed preservation strategies in one chain; a keyword with no match drops only its reference part; trigger `on_vlm_mismatch` by default; reference limit set per deployment | read |
| 157 | 10-06 | **R3 only.** Auto-retrieval design approved: unstated facets unconstrained, identity judged by the VLM first, qualify FLUX references on dev, A1 starts now | read |
| 158 | 10-06 | **R2 part:** R2 closes and pushes on the current WeeLLM pin `de0fa799`. **R3 part:** WeeLLM bump to upstream `f9330d1` on its own branch and approval to install `triton-windows` into `.venv`, then a FLUX and Qwen requalification in the R3 batch | read |
| 159 | 10-07 | **R2 part:** (a) the Ubuntu CI job limit rises to 90 minutes, Windows keeps 60 (supersedes decision 115 for Ubuntu); (d) every PM decision logged as pending review is approved, except the A3 implementer's D1-D20. **R3 part:** (b) R3-P option 1, real-data calibration per route; (c) NumPy added to the runtime manifest at the version already in `.venv` | read |
| 160 | 10-07 | **R3 only.** EmbeddingGemma 2 as a selectable second embedding backend in a separate project-local venv; Qwen embedding stays the default; comparison first, then the user decides | read |
| 161 | 10-07 | **R3 only** (with one ordering rule for R2): R3-P labels come from the user, the PM never labels; `transformers` from a pinned Git commit allowed if 5.18 is not on PyPI; two GPU batches allowed while away (the EmbeddingGemma comparison and the R3 requalification); the R3 batch may merge and push only after R2 is closed and every branch is reviewed; A3 reference-image bytes are purged when a job ends or rights are revoked | read |
| 162 | 10-07 | **R3 only.** The user acknowledges the Gemma Prohibited Use Policy; A3 implements automatic ADD synthesis for an absent keyword behind a validated flag kept `false` in every tracked profile; A2 gets the threshold-set digest v2 | read |

## 6. Results

| Result | Value and source |
|---|---|
| Post-codec requalification | PASS, 8 reports regenerated under `runs/r2-final/20261005-140016/` (table with SHA-256, wall time, peak board MiB and peak RSS in `tasks/R2_CODEC_REQUAL_TASK.md`, "Result"). Peak board MiB ranged 5172-7254; board 0 MiB after every run. Superseded for the dev bindings by the later requalifications below. |
| Evidence checkers on the final `configs/dev.yaml` (updated 10-07) | PM rerun after the CI fix 2 requalification (2026-10-06): `verify_evidence_bindings` and `check_evidence_composition` both exit 0, failures 0, on `configs/dev.yaml`. The PM also ran both after the B3 best-effort merge (`72dcfbe`, failures 0). `git diff --stat 6e1ccc7 4dda173 -- src scripts configs contracts prompts` is empty, so no later commit changed a hashed input. The checkers were not rerun at `4dda173` by this task (not_run: no source, script or configuration change since the last PM run). |
| CI fix 2 requalification (updated 10-07) | PASS on `1f84781`: seven stale reports regenerated under `runs/r2-final/20261006-122105/` (SDXL served 405.5 s, FLUX HTTP 137.0 s, FLUX served 473.1 s, Qwen HTTP 942.0 s, Qwen refs-2 served 1674.6 s, Qwen refs-0 served 1271.0 s, Qwen 2048 served 686.8 s); all exit 0, board 0 MiB after every run, peak board 5148-7254 MiB, peak RSS 2.7-9.7 GB; 549 of 549 targeted tests pass; `configs/dev.yaml` diff 16 lines, all evidence paths, digests and two HTTP output directories (`tasks/R2_CIFIX2_REQUAL_TASK.md`). The PM later reran 10 dev-profile evidence test files: 579 passed, 1 skipped; one file's setup errors came from the requalification agent's teardown deleting a shared basetemp during the PM run and passed on rerun with its own basetemp (112 passed). |
| Final B3 live outcome (first rerun) | FAILED, `probe_refused`, exit 3, 537 s. All six services started and passed the keyed TLS boundary checks; SDXL service concurrency and Images Edit qualification passed; no job ran. Teardown proven (children reaped, ports free, VRAM 0 MiB, scratch removed). `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Part 3. |
| B3 single-GPU outcome and decision 152b (updated 10-07) | The `best_effort` single-GPU live run FAILED `boundary_refused`, exit 3, 592.5 s (report `c6fcd7ad…`); details in the best-effort row below. **Decision 152b (10-06, user): B3 live is recorded as not qualified on one 8 GB GPU; the dry-run evidence-currency check, the opaque `boundary_refused`, the editor-0 refusal cause and the lease wait and hold durations are R3 residuals.** Decision 150's single rerun is spent; no further B3 live run in R2. A completed single-GPU job would need a longer `service_lease_timeout_seconds.vlm` or fewer co-resident services (a user choice). |
| `wp8-final-e` gates | Report v001: `scoring: true`, `run_accounting: false` (9 thinking-arm planner-only rows at `plan_ready` without per-stage measurements; 6 Qwen rows), `lifecycle: false` (Qwen `resource_release_unverified` phase stop), `comparison_complete: false` (recomputed from `report.json` 2026-10-07; its `delivery` gate reads `false` in the JSON, and delivery is evidenced by the receipt file). `validate`: 130 rows, 25 generation debits. Emitted images: SDXL 19, FLUX 21, Qwen 2. Delivery recorded (receipt `fd53ddce…`). |
| Candidate verdicts (PM gate, decision 141) | FLUX accepted: C10, tags-mug, vi-mug, xml-umbrella, zh-mug. FLUX rejected: C01 and C12 (about 16 rays, not eight), C03 (mountains not reflected), C06 (global edit, no certifiable composite), C07 (relation unmet), json-lake (winter unmet). Every SDXL row rejected. Qwen: C01 generated and stays a review-state candidate; C03, C06, C07, C10, C12 `step_baseline_missing`; C04 `decision_absent`. Table: `tasks/R2_FINAL_GPU_PHASE_E_TASK.md`. |
| Scoring | Primary Codex Sol 6.1 (`wp8-primary-sol`), 42 of 42 images: 11 visually acceptable, all FLUX. PM sample (`wp8-pm-opus`) 15 images: agreement on 13; the 2 json-lake FLUX images adjudicated not acceptable. |
| Grounding check and `approved_scope` | `ground` exit 0, `c2_grounding_gate_not_passed`; C02 and C05 placement rows closed; `approved_scope` unchanged in dev (decision 124b). |
| Qwen-Image WP8 rows | (updated 10-06) `wp8-final-e`: partial, one candidate (C01). Rerun as `wp8-final-q` (decision 150): sealed manifest `70d6e937…`, 39 rows, 13 debits; Qwen produced 6 raw and 5 final images (C04 `decision_absent`; C06 has no final for either family). PM candidate review rejected Qwen C03, C06, C07, C12; C01 and C10 are `timed_out` candidates (corrected root cause, section 4). |
| `wp8-final-q` scoring (updated 10-06) | Primary Sol 6.1, 22 of 22 images: visually acceptable SDXL 0 of 11, Qwen 3 of 11 (C06 raw, C07 raw, C10 final). PM sample 11 images: visual acceptance agrees on all 11; 3 C07 verdict-level disagreements adjudicated, all not acceptable. Report v001: `scoring: true`, `lifecycle: true`, `run_accounting: false` (C01, C10), `comparison_complete: false` (flags recomputed from `report.json` 2026-10-07; blocking text "2 rows are unprocessed"); release check clean. Delivered privately (receipt `5b1909d2…`). |
| Final B3 live (best_effort, single GPU) (updated 10-06) | FAILED, `boundary_refused`, exit 3, 592.5 s (report `c6fcd7ad…`). All six services started; SDXL concurrency and Images Edit qualification passed; key, TLS, plaintext-refusal and wrong-key checks passed for all six; idle lease passed for the four GPU services. Proven: the VLM's model load was refused after its 30 s GPU lease wait (`descendant_reason_gpu_lease_timeout`, counter 0 to 1), job-0 `incomplete`/`lease_wait_timed_out`, job-1 cancelled, no job completed; editor-0 probe `service_http_refused` (cause unresolved, logs redacted). Teardown proven (six children reaped, ports free, VRAM 0 MiB). The earlier attempt failed `unexpected_exception` in 49 s before any service started because the tracked single-GPU SDXL example binds stale evidence (operator setup; report `7c2429fd…`). B3 live stays not qualified on one 8 GB GPU; no further run in R2 (decision 152b). `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Part 4b. |
| Local full suite at freeze | 13067 passed, 49 skipped, 3 failed (2 stale expectations fixed test-only, 1 timing-sensitive double), 88.66% coverage. |
| CI on Windows and Ubuntu (updated 10-07) | See the CI runs table below. |
| P8 audit (updated 10-08) | Astra at `ffb759b`; findings and their fixes in section 1. |
| Gemini calls in R2 (cap 50) | (corrected 10-07, P8 audit F3) 28 live calls: 25 WP9 diagnostic-arm calls plus 3 D2 calls (1 on 2026-10-02, 2 in the final batch; "D2 used 3 of 6"), within the cap of 50. The earlier draft counted only D2 because it read `tasks/STATUS.md`, not the run records. WP13 was replay only (0 calls); WP8 used no Gemini call. |
| GiB reclaimed and cleanup leftovers | PENDING: PM cleanup after CI is green and the R3 merge. Known leftovers: ACL-locked scratch directories (section 4), the R3 worktrees (section 9), the archived or ignored `.tmp` reports cited above. |

### CI runs on `origin/main` (updated 10-07)

All figures are from `tasks/STATUS.md`; no CI log was read for this record.

| Run | Commit and trigger | Windows | Ubuntu | Cause and fix |
|---|---|---|---|---|
| `37387858647` | `06830a2` (first push) | FAILED: 221 failed, 12201 passed, 51 skipped | FAILED: 11 failed, 12305 passed, 157 skipped | The native PowerShell 5.1 ACL probe inherited the step's PowerShell 7 `PSModulePath` (Windows); Windows-only doubles and one platform-dependent nesting refusal (Ubuntu). Fixed by CI fix 1, `d20499e`. |
| `37446467035` | `de33caf` (second push) | FAILED: 6 failed, 12718 passed | FAILED at the step "Verify synchronized implementation gates" (`cpu-ci.yml:142`); tests passed (12606 plus 633), coverage 88.35% | Gate step asserted AGENTS.md headings from before release 0.20; Windows real-ACL failures (path code page and SID spelling, reasoned or hypothesised in STATUS) and the timing-sensitive B3 double. Fixed by CI fix 2, `9a4e30e`, and the `6e1ccc7` requalification. |
| `37479964155` | `6e1ccc7` (dispatch; push run `37479964298` cancelled by the concurrency group) | FAILED: 6 failed, 12871 passed, 57 skipped, 55 min | cancelled at the 60-minute job limit at 98%, no failure | Load-sensitive wait bounds in three test files. Fixed test-only in `d8bfba4`. |
| `37489438993` | `d8bfba4` | FAILED: 3 failed, 12874 passed, 57 skipped, 45 min (`test_b3_best_effort.py::test_both_policies_preserve_lifecycle_and_observation`) | cancelled at the 60-minute limit at 97% | The shared B3 harness fixture used millisecond wall-clock bounds with real threads. Fixed by CI fix 3, `9667122`. |
| `37528867756` | `94cdafb` | green: 12,878 passed, 57 skipped, 52 min 28 s | cancelled at the 60-minute limit at 97%, 0 failures reported before the cancel | Runner speed (about 1.75 times slower than run `37446467035`), not one test. Decision 159a (user): Ubuntu limit 90 minutes (`d3d361d`). |
| `37551919831` | `d3d361d` (dispatch) | green (28 min 43 s) | FAILED: main pass 12754 passed, 181 skipped, coverage 88.35%; one `serial_lifecycle` test failed (`test_b3_cluster_smoke.py::test_native_owned_process_reaped_without_foreign_signals[linux]`) | The test waited for the marker file to exist and read it empty before the child wrote the text. Fixed by CI fix 4, `4509d00`. |
| `37556172005` | `4dda173` (push; Ubuntu only) | not triggered by a push (decision 118) | attempt 1 FAILED: 1 failed, 12753 passed (`test_support_preview_operator.py::test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton`); attempt 2 green: 12754 passed, 181 skipped, serial_lifecycle 633 passed, coverage 88.36% | `add_artifact` check-then-replace race between two writers of one content-addressed blob (fails closed). Not fixed in R2 because `correction_jobs.py` is hash-scoped; R3-STORE-1. |

## 7. Release-claim inventory (README and docs, rechecked 2026-10-07 at `4dda173`)

Each row is a sentence that states or implies an R2 result. "Evidence" is what the committed record shows now. Rows 1 to 15 are the original inventory; rows 16 to 18 were found while rechecking. The "Applied and checked" column records the 2026-10-06 application (`6fe6b52`, `65d748a`) and the 2026-10-07 recheck with the changed lines. Line numbers are in the files of this close-out commit. Nothing below claims the Ubuntu CI result or the P8 result.

| # | File:line | Current claim (at the original inventory) | Evidence then | Update trigger | Original proposed wording (superseded: its PENDING slots were resolved as the next table records) |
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
| 16 | `docs/gpu-execution.md:13` (new) | "Windows GPU, H200/Linux GPU, quality and performance remain `not_run` in this implementation lane." | Stale as an R2 result: the Windows GPU preview ran live in `wp8-final-d` and `wp8-final-e` (26 rows each). The 2026-10-06 inventory had listed this line as describing a contract only. | Now | Split into the lane's historical `not_run` and the later live runs. |
| 17 | `tests/CPU_GPU_TEST_PLAN.md:38, 53, 62, 72` (new) | Four sentences still say the live phases, the score and seal commands and the Qwen admission commands are `not_run` live or `not_run` on a live run. | All of them except `import-baseline` ran in `wp8-final-e` and `wp8-final-q` (task records `R2_FINAL_GPU_PHASE_E_TASK.md` and `R2_QWEN_RERUN_TASK.md`). | Now | Replace each with the run list and the dilation caveat. |
| 18 | `README.md:13` (observation) | "Documentation release 0.15 ... Runtime prompt revision V06. Updated 2026-09-19." | `AGENTS.md` and `CLAUDE.md` are release 0.21. The README line is older than the R2 sentences above it. | PM decides the release label | Not changed here: the documentation release number and the prompt revision label are PM-owned and were not in the inventory. |

### Applied and checked (updated 10-07)

Every row was rechecked against the files at `4dda173` before editing. "Result" is what this close-out commit changed; line numbers are in the post-edit files.

| # | Result |
|---|---|
| 1 | Already applied on 2026-10-06 (`6fe6b52`): `README.md:3` says live support-preview ran on 26 rows in `wp8-final-d` and `wp8-final-e`. Rechecked: matches the run records. No change. |
| 2 | Changed `README.md:5`. The stale "remains pending" sentence had been replaced earlier; the sentence still cited only the 10-05 batches. It now states that the seven FLUX, Qwen HTTP and served reports were requalified under `runs/r2-final/20261006-031449/` (eight reports) and again under `runs/r2-final/20261006-122105/` (seven reports), that the current `configs/dev.yaml` binds the second set with both checkers at exit 0 (PM rerun, 2026-10-06), and that no commit since `6e1ccc7` changed `src`, `scripts` or `configs`. |
| 3 | Changed `README.md:7`. The 2026-10-06 text (`65d748a`) covered only the first rerun. It now covers both single-GPU live runs (`probe_refused`, then the `best_effort` run `boundary_refused`), the proven teardown, and decision 152b (not qualified on one 8 GB GPU, residuals to R3). |
| 4 | Changed `README.md:9`. The earlier text covered `wp8-final-e` only. It now says Qwen is partial in `wp8-final-e` and adds the `wp8-final-q` outcome: scoring and lifecycle complete, run accounting not (C01 and C10 stop at `candidate_outcome_not_retry_safe`), `comparison_complete` false, primary scorer 0 of 11 SDXL and 3 of 11 Qwen images visually acceptable, second private artifact, fix on the unmerged R3 branch. |
| 5 | Already applied. `README.md:11` states the WP10 result. Rechecked: `runs/wp10-final3/evidence-manifest.json` hashes to `c30f9e9f…`. No change. |
| 6 | Changed `docs/architecture.md:5` with the same `wp8-final-q` sentences as row 4. Rows 6 and 8 keep the "private publication" wording as "delivered as a private artifact" (receipt `fd53ddce…`). |
| 7 | Already applied. `docs/architecture.md:19` says F4 merged as `eb2c0e4` after three READY reviews and live flows `not_run`. Rechecked against `tasks/STATUS.md`. No change. |
| 8 | Changed `docs/editors.md:3` with the same `wp8-final-q` sentences. |
| 9 | Already applied. `docs/editors.md:255` says "bound until the R2 final requalification; current bindings are under `runs/r2-final/`". Rechecked against `configs/dev.yaml`. No change. |
| 10 | Changed `docs/editors.md:480`. The sentence named the post-codec served report; `configs/dev.yaml:447` now binds `runs/r2-final/20261006-122105/qwen-2048-images-edit/images-edit-capability.json`. The base report binding (`dev.yaml:1019`) was already correct. |
| 11 | Changed `docs/editors.md:484-485`. The two historical relabels were already in place; two current rows were added (Qwen 2048 base `15f45a1e…` and served `bb52e4fe…`, both recomputed from the files and equal to the digests bound at `configs/dev.yaml:1020` and `:448`; the served row carries the 686.8 s, 5,294 MiB and 4.8 GB figures from the requalification record). |
| 12 | Changed `docs/gpu-execution.md:132`. The `wp8-final-e` sentence stands; added that `wp8-final-q` repeated the live phases for SDXL and Qwen-Image-2.1 with a clean release check and two timed-out Qwen rows (root cause corrected; fix on the unmerged R3 branch). |
| 13 | Changed `tests/CPU_GPU_TEST_PLAN.md:17`. The `wp8-final-e` sentence stands; added `wp8-final-q`, and that `import-baseline` was run in neither (no task record uses it; the example profile's policy is `first_generation_calibrates`). |
| 14 | Already applied. `tests/CPU_GPU_TEST_PLAN.md:35` uses `<new-run-id>`. No change. |
| 15 | Changed `tests/CPU_GPU_TEST_PLAN.md:84`: added the `wp8-final-q` private publication and receipt. The sentence "runtime tests were not rerun for this docs-only update" stays true: this close-out reran no test. Delivery of the R2 report artifact itself stays `PENDING`. |
| 16 | New. Changed `docs/gpu-execution.md:13`: the lane's `not_run` is kept as history, and the Windows GPU preview runs are recorded. |
| 17 | New. Changed `tests/CPU_GPU_TEST_PLAN.md:38, 53, 62, 72`. Line 38 now names the runs in which the five live phases ran. Line 53 lists `import-scores`, `select-dilation` and `seal-families` as run, `import-baseline` as not run, and records the empty dilation selection in both runs. Line 62 lists the Qwen admission and phases as run in both runs. Line 72 lists `seal`, `validate`, `import-scores`, `select-pm-sample`, `report` and `record-delivery` as run. |
| 18 | New, not changed (PM-owned label). |

Checked and not changing: `README.md:42-46` (D5 Linux live `not_run` remains true), `docs/upstream-integration.md:27` (correctly says `wp8-final-c` must not be rewritten), `docs/deployment.md` container `not_run` lines (decision 23 unchanged) and its B3 section (`docs/deployment.md:552-563`, which keeps GPU live and independent review as separate gates, and its report-field text, which describes CPU controls), `docs/gpu-execution.md:5` (describes the preview contract, not a result).

Count: 18 rows. Rows 1, 5, 7, 9 and 14 needed no change at this recheck; rows 2, 3, 4, 6, 8, 10 to 13, 15 to 17 were changed; row 18 is an observation.

Not checked: other `docs/note/*.md` and `tasks/*.md` records (history, not release claims), `scripts/README.md`, and `docs/editors.md` figures from earlier runs that are labelled historical or superseded. Not claimed anywhere in this inventory: the Ubuntu CI conclusion for run `37556172005` and the P8 result.

## 8. Private artifact plan (decision 141c)

Decision 141c lets the PM publish the WP8 comparison as a private artifact. Proposed contents, all text or derived reports:

- this R2 final report (English record filled) and `comparison.html` from the WP8 `report` command;
- the WP8 report JSON and the packet manifest that the CLI rechecks;
- evidence manifests: `runs/wp10-final3/evidence-manifest.json`, the `check_evidence_composition` and `verify_evidence_bindings` outputs, the candidate manifests the WP8 CLI writes;
- the requalification tables (report path, SHA-256, wall time, peak VRAM, peak RSS: `tasks/R2_CODEC_REQUAL_TASK.md`, `tasks/R2_HARNESS_REQUAL_TASK.md`, `tasks/R2_CIFIX2_REQUAL_TASK.md`) and the CI run summary (section 6);
- the P8 audit report once it exists (Fable 5.1, decision 152);
- per-case verdict tables and the labelled stronger-model simulation lineage (Opus 5.5 `stronger_model_simulation`, replay evidence).

It must not contain secrets or anything from `.secrets/`, model weights or caches, request payloads with keys, or private source images, unless the user approves. No file is placed in the artifact by the drafting agents. The WP8 packets for `wp8-final-e` and `wp8-final-q` are already published (section 1).

### Open questions (recorded, not asked)

Questions 1 and 2 were answered by user decision 147 (2026-10-05): the artifact contains the candidate images, the tables and hashes, and the simulated ledgers verbatim.

1. (Answered, decision 147.) Are the WP8 fixture source images and the generated candidates private images, or may a comparison page embed downsized candidates?
2. (Answered, decision 147.) Should the artifact include the Opus 5.5 simulated ledgers and decision packets verbatim?
3. Which commit hash is quoted as "R2": the last code commit `4509d00`, the pushed head `4dda173`, or a docs-only commit after P8? PM decides; see section 1.
4. (Answered by decisions 149 and 150 and by the run.) Qwen-Image WP8 rows ran in `wp8-final-e` (partial) and again in the reduced `wp8-final-q`.
5. Does the user want the Vietnamese chat report to list all 162 decisions or only those shaping scope (this record lists all with effect, and tags the R3-only ones)?
6. Decisions 102 to 104 were not read by the drafting agent; the PM should confirm their effect before quoting them.
7. Locked scratch directories need the user's elevated takeown before the final cleanup report can claim zero leftovers (decision 117).

## 9. R3 work in flight (not part of R2)

Listed so that R2 facts stay separate from R3. R3 branches merge only after R2 is closed and every branch is reviewed (decision 161d). Branch tips were read from `git for-each-ref` in this worktree's repository on 2026-10-07; the state column is from `tasks/STATUS.md` and may lag the tips.

| Branch | Topic | State per `tasks/STATUS.md` |
|---|---|---|
| `r3-resid-20261005` (`a3c4847`) | residual bundle | accepted for the R3 batch (Sonnet READY, PM F1 fix) |
| `r3-c07-20261005` (`b557f49`) | C07 relation interaction envelope | accepted after 4 attempts |
| `r3-semantic-20261005` (`d48185e`) | semantic residuals (invariants I1-I3) | accepted after 3 attempts |
| `r3-depth-20261006` (`58f4c01`) | R3-D depth policy | accepted after round 3 with residual R3-D-G1 |
| `r3-deadline-20261006` (`a5aa8d0`) | R3-T pipeline deadline fix and report allowlist | accepted (acceptance `a5aa8d0`; fix `5bf6376`); requalification of the Images Edit scopes at the merge |
| `r3-wp8-resid-20261006` (`7c1cccb`) | R3-W WP8 harness residuals | accepted with residuals N6-N8 |
| `r3-weellm-bump-20261006` (`3bded69`) | WeeLLM bump to `f9330d1` (phase 1) | phase 1 accepted; must merge with the phase-2 install; FLUX, Qwen, SDXL service and served routes requalify in the R3 batch |
| `r3-bounded-drift-20261006` (`2811e7a`) | R3-P preservation redesign (decision 153) | blocked on the user's labels (decisions 159b, 161a); no profile selects `bounded_drift` |
| `r3-auto-retrieval-20261006` (`6be0760`) | A1 prompt compiler | accepted with residuals |
| `r3-retrieval-a2-20261006` (`6c22e84`) | A2 knowledge auto-retrieval | accepted with residuals; digest v2 reopened by decision 162c |
| `r3-a3-20261007` (`2896e4b`) | A3 orchestration | attempt 1 returned; attempt 2 in progress |
| `r3-embedding-gemma2-20261007` (`e538fb6`) | EmbeddingGemma 2 backend (decision 160) | E1 done; E2 in progress |

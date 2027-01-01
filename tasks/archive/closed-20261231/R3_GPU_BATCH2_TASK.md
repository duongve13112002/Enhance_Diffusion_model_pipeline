> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-BATCH-2 (sonnet-gpubatch2): 8 GB requalification window and e2e

Branch `r3-batch-20261011`; no git writes. Requirements R-003, R-009, R-075, R-110, R-161, R-165, R-175, R-185, R-216, R-237. Times local (UTC+7) unless marked. Scratch: `.tmp/r3-gpu2/` (probe `stale_probe.py`, `composition-D-before.txt`).

## Progress note (written at ctx-nudge)

- Preconditions OK 2026-10-12: import origin = canonical `src`; `served_runtime_identity()` names WeeLLM `f9330d1edf9c`; GPU 0 MiB, only baseline `ChatGPT.exe` (PID 5312) listed; free RAM 17.36 GB (below the 17.5 GB gate at that moment; `step.ps1` waits).
- `verify_evidence_bindings` on D before: `failures 0` (digests match files; staleness is a different check).
- `check_evidence_composition` on D before (`.tmp/r3-gpu2/composition-D-before.txt`): 9 failures: sdxl listener (service stale), flux2-klein listener, qwen-image, qwen-image-2048, and all 5 images-edit routes.

## Stale inventory (probe `.tmp/r3-gpu2/stale_probe.py`: current import-closure hash vs report hash)

| Report (bound in D) | Report hash | Current hash | State |
|---|---|---|---|
| sdxl-base (`runs/r3-gpu/20261011-073448`) | 531ee34210d4 | 531ee34210d4 | FRESH (no rerun) |
| sdxl-service (service scope) | 3c3ee701a6cf | a9a8f9061b85 | STALE |
| sdxl-images-edit | scope list lacks AUTO-ADD modules (`automatic_add_review_page.py`, `automatic_placement.py`, `preservation_calibration.py`, `preservation_metric.py`) | | STALE |
| flux-base-d / flux-base (E) (`20261011-025305`) | 8e72327fb367 | 8e72327fb367 | FRESH (E-vs-D config digest checked by composition) |
| flux-service-d (service scope) | ccf6f4cd48e9 | 2eb272199357 | STALE |
| flux-http | f76045dc0286 | 21c239133be1 | STALE |
| flux-images-edit | scope list (as above) | | STALE |
| qwen-base-1536 / qwen-base-2048 | 74b6df4ca281 | 4dd222d6157b | STALE |
| qwen-service-1536 | 00260f69a06d | b3bd74d4af5d | STALE |
| qwen-http (still R2 evidence), qwen-images-edit, qwen-base-images-edit (R2) | not requalified in run 1 | | STALE / never rebound |
| qwen-2048-images-edit | scope list (as above) | | STALE |
| embedding live smoke (unbound) | 21803f5c2de1 | 1035bb3a4dba | STALE (evidence only) |

## Findings so far

- Gemini generation ledger `.tmp/gemini-generation-call-ledger-r3batch.sqlite3` (read-only): 1 `generation` call, `completed`; 4 remain of 5. (`.tmp/gemini-call-ledger.sqlite3` holds other roles: image_edit 4, planner 4+8 failed, reference_evidence 3; not generation.)
- Knowledge API: `POST /index/builds` and `.../activate` need only `_require_actor(principal)` (any trusted-gateway curator identity); service principal is refused (403). Whether operator may build is determined by the authorizer; details below.

## Arm B and correction-on classification (from code, before any GPU step)

- **Arm B: `not_run`, curator step needed.** `POST /index/builds` and `.../activate` accept any trusted curator identity (`_require_actor`), and the dev loopback authorizer mints `local-curator` for loopback clients, so the HTTP calls themselves are not PIN-gated. But (a) the 24 approved reference groups exist only as curator decisions recorded through `knowledge_curator_cli.py decide`, which an agent never runs, (b) profile B needs a `generation_retrieval` principal whose `api_key_file` is a direct child of `.secrets/` (not created, never opened by me), and (c) acting as the curator for build/activation would be the agent exercising curator authority. The user must: run the PIN-gated `set-pin`/`decide` import/review steps for the 24 groups, create the `generation_retrieval` key file, then build and activate the index (`Idempotency-Key`; `If-Match` = `etag` from `GET /index/status`). Profile B was regenerated (`configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml`) but lacks the retrieval/knowledge block.
- **Correction-on e2e (R-165): `not_run`.** Routes exist only on `correction-serve` (`/v1/generation/jobs`); `run_generation_e2e.py` refuses `correction.mode: after_generation` (`correction_not_wired`, `scripts/r3_e2e/README.md:147`). Missing: an HTTP driver/client for the generation-jobs service, a verified 8 GB profile with the `correction` service block and `provider_profile_id`, and SAM 3 + VLM + FLUX residency sequencing (runbook section 8, D2: "correction HTTP adapter").
- **Profiles regenerated** from the tracked example at head `915a74ff` (E and B, exact-once flips). E sha256 before bindings `0acd24f4...`. Old E copy: `.tmp/r3-gpu2/old-profiles/` (scratch).

## Progress note 2 (live chain, stamp `20261011-200332`; evidence `runs/r3-gpu/20261011-200332/`, logs `logs/<step>.log|.samples`, status `chain-status.txt`)

- Tools: `runs/r3-gpu/20261011-200332/tools/{step.ps1,step-q.ps1,gb2.ps1}`. `step-q.ps1` = step.ps1 with RAM gate 19000 MiB (Qwen child admission needs ~18.3 GiB free; budget not lowered). `gb2.ps1 -Family sdxl|flux|flux-e|qwen [-From NN]`.
- Profiles regenerated at head `915a74ff`; E flux-base bound to run-1 E report `025305/flux-base` (fresh by hash, no GPU rerun). CPU preflight before GPU: doctor D and E `ok`; verify_evidence_bindings E `failures 0`; composition E 18 failures (all stale rows); `gemini_reference_smoke --host-check` ok, 0 provider calls.
- DONE (exit 0, rebound D+E unless noted): 02-sdxl-service (146.9 s, 7254 MiB, RSS 9.45 GB), 03-sdxl-images-edit (453.2 s, 7254 MiB, 9.76 GB), 05-flux-service-E, 05d-flux-service-D, 06-flux-http-D, 06e-flux-http-E, 07-flux-images-edit (D+E rebound; 533.1 s, 6098 MiB, 3.94 GB), 07e-flux-images-edit-E (needed: E rejected D's report, "other listener budgets"; rebound E only), 08-qwen-base-1536, 09-qwen-service-1536 (rebound).
- Script defect (mine, not a step failure): first `Redirect` for qwen-http used the R2 dir; profiles' `output_directory` already pointed at run 1's `025305/qwen-http`; fixed and chain resumed with `-From 10` (log of the aborted line in chain-status.txt).
- Running: 10-qwen-http, then 11, 11b, 12, 13, 14 (embedding). Remaining after chain: arm A, Gemini smoke (4 calls left), post digest checks, report. Arm B and correction-on are `not_run` (section above).

## Progress note 3: PM stop (decision 280) at 2026-10-11T23:43Z

- Row 10-qwen-http, 11-qwen-images-edit, 11b-qwen-base-images-edit, 12-qwen-base-2048 finished (exit 0) and were rebound in D and E before the stop. Qwen 08 and 09 likewise.
- **13-qwen-2048-images-edit: `not_run (stopped by the user, decision 280)`.** The PM killed the process tree mid-run. Nothing rebound; D and E still bind the stale run-1 `025305/qwen-2048-images-edit` report. Partial dir `runs/r3-gpu/20261011-200332/qwen-2048-images-edit` kept unbound as abort evidence.
- Policy from here: the 8 GB dev machine runs FLUX.2 Klein only on the GPU. Qwen rows not requalified are reported stale/unqualified on dev; no Qwen process is started now or later. (Qwen3-Embedding in row 14 is the embedding model, not Qwen-Image; the PM listed 14 as in scope.)
- State after stop: VRAM 0 MiB, only baseline `ChatGPT.exe` 5312, ports 8101/8092/8093 free, GPU 65 C, free RAM ~16.3 GB. Next: 15 min cool-down until GPU <= 55 C and RAM >= 17.5 GB, then 14-embedding, arm A, Gemini smoke.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-ROUND-3 (sonnet-gpuround3): combined FLUX-only 8 GB round

Branch `r3-batch-20261011` at `a1692c17`; no git writes. Requirements R-216, R-009, R-164, R-165, R-222, R-225, R-229, R-249, R-250, R-075, R-110. Decisions 202e, 280 (FLUX.2 only on dev), 279, 281-286. Times local (UTC+7). Scratch: `.tmp/r3-gpu3/`.

## Progress note (kept current)

- 2026-10-12 start: import origin = canonical `src`; WeeLLM pin `f9330d1edf9c` named; GPU 0 MiB, 50 C, no compute apps (no `ChatGPT.exe` listed at start), ports 8070/8092/8093/8101 free, free RAM 17.0 GB.
- Step 1 CPU preflight done (below). Step 2 done: profiles E, B, C rebuilt from tracked examples by `.tmp/r3-gpu3/build_profiles.py` (flips extracted from the runbook block, exact-once asserted); `doctor` status ok on all three. B has NO retrieval/knowledge block yet (to add before arm B). E/B/C flux-base rebound to the fresh `runs/r3-gpu/20261011-025305/flux-base` report (digest 01459d56...).
- Step 3 running: stamp `20261012-132720`, evidence `runs/r3-gpu/20261012-132720/`, tools `tools/{step.ps1,gb3.ps1}` (step.ps1 samples temp, aborts at 90 C; Cool waits until <60 C or 300 s). Chain = background PowerShell PID in `.tmp/r3-gpu3/chain.pid`; families service -> http -> edit (D and E variants); status in `chain-status.txt`. Rebinds go to D (dev.yaml) and E/B/C.
- Plan after chain: composition check E/B/C (if B/C reject E's reports, requalify under that profile), batch measure, embedding smoke, knowledge build+activate (store `data/knowledge` already holds an index dir; docs/knowledge-platform.md lines 71-72), arms E/B/C, Gemini smoke (ledger 1 of 5 used before this round, so 4 calls max), final checks.

## Step 1: stale inventory at `a1692c17` (probe `.tmp/r3-gpu3/stale_probe.py`; composition before: `.tmp/r3-gpu3/composition-D-before.txt`, 9 failures)

| Scope (bound in D) | Report hash | Current hash | State |
|---|---|---|---|
| flux-base-d (`runs/r3-gpu/20261011-025305/flux-base-d`) | 8e72327fb367 | 8e72327fb367 | FRESH (no rerun) |
| flux-service base part | 8e72327fb367 | 8e72327fb367 | FRESH |
| flux-service service part (`20261011-200332/flux-service-d`) | 2eb272199357 | f16aa34c4a26 | STALE |
| flux-http (`20261011-200332/flux-http`) | 21c239133be1 | 03b6b991dcbe | STALE |
| flux-images-edit (`20261011-200332/flux-images-edit`) | implementation file list differs from current hash scope | | STALE |
| embedding live smoke (unbound, evidence only) | 21803f5c2de1 | 22e16f0d1169 | STALE |
| gemini-reference | | | not_run (decision 257: no budget/allocation path) |
| SDXL service, SDXL images-edit, Qwen base/service/2048, Qwen images-edit x3 | | | stale, requalify off the dev machine (decision 280) |

## Step 3: FLUX requalification (stamp `20261012-132720`, evidence `runs/r3-gpu/20261012-132720/`, status `chain-status.txt`, per-step logs `logs/`)

All rows exit 0, VRAM back to 0 MiB after each, no compute apps left, peak temperature at most 80 C (abort threshold never reached).

| Step | Profiles rebound | Evidence dir | Wall s | Peak MiB | Peak C |
|---|---|---|---|---|---|
| 05-flux-service-E | E, B, C | `flux-service` | see log | ~6.1 GB | <=80 |
| 05d-flux-service-D | D | `flux-service-d` | see log | ~6.1 GB | <=80 |
| 06-flux-http-D / 06e-flux-http-E | D / E, B, C | `flux-http`, `flux-http-e` | see log | ~6.1 GB | <=80 |
| 07-flux-images-edit-D | D | `flux-images-edit` | 525.1 | 6110 | 79 |
| 07e-flux-images-edit-E | E, B, C | `flux-images-edit-e` | 522.4 | 6110 | 79 |

- `verify_evidence_bindings.py` (D, E, B, C): `failures 0`.
- `check_evidence_composition.py` (`.tmp/r3-gpu3/composition-after.txt`): the FLUX listener and images-edit route pass in D, E and C. Remaining failures are only SDXL and Qwen rows (stale, decision 280: requalify off the dev machine) plus B's FLUX rows: B differs from E in `worker_max_frame_bytes` (256 MiB vs 128 MiB) and `reference_generation.enabled: true`, so B needs its own service and images-edit reports (family `refb`, steps 05b and 07b below).
- B-specific requalification (added after the composition check): `05b-flux-service-B` (148.1 s, 6110 MiB, 76 C), `07b-flux-images-edit-B` (598.3 s, 6098 MiB, 78 C), `06b-flux-http-B` (170.9 s, 6098 MiB, 77 C); evidence `flux-service-b`, `flux-images-edit-b`, `flux-http-b`; rebound in B only. Afterwards `verify_evidence_bindings` failures 0 and the FLUX listener and images-edit route are OK in D, E, B and C; the 28 remaining composition failures are the SDXL and Qwen rows (stale, requalify off the dev machine, decision 280).

## Step 4: dev FLUX.2 batch measurement

- Under D the generator is `disabled` (`generator_disabled`, 503; aborted attempt kept at `runs/r3-gpu/20261012-132720/batch-aborted-d-generator-disabled/`, no calls made). Measured under E with the E listener (`editor-serve`, 8101, PID 11980, stopped by PID; VRAM 0 MiB after).
- Command: `scripts/generation_batch_measure.py --project-root . --config configs/evaluation/r3-gen-8gb-e2e.local.yaml --generator flux2-klein --prompt "A cobalt blue ceramic mug on a wooden table, soft window light." --output runs/r3-gpu/20261012-132720/batch/batch-measure-flux2-klein.json --parallel 2`. Record sha256 `6fa457e510b62a59d69fa6f8c5c725d5862036532576fcc6885ed5bdf35df6f0`; `measured_binding_sha256` `0f43a2ac...147b`. Largest passing n = 2 (per-call `max_n`), 57.9 s per call at n = 2; two concurrent n = 2 calls took 57.1 s and 115.3 s (wall 115.3 s): the endpoint serialises them, so `parallel_calls` stays 1. Sampler peak 4,024 MiB at 5 s sampling (`batch/vram.csv`), peak 75 C. `qualified: false` per call (the E generator client carries no qualification evidence).
- **D stays `provisional`.** The binding hashes the client `request` block, and D's differs from E's (`mode` disabled vs qualification, `n` 1 vs 2, `seed` 42 vs 182), so E's `measured_binding_sha256` fails D's validation (`doctor` failed; reverted, D diff holds only evidence rebinds). A D measurement needs the D generator enabled with a qualification request: PM decision pending user review (not done on the dev machine, no tracked-profile semantics changed).
- Applied `status: measured`, the two hashes and `seconds_per_call: 57.912369599995145`, `parallel_calls: 1` to the ignored E, B and C profiles (their bindings match; `doctor` ok on D, E, B, C).

## Step 5: embedding live smoke

`embedding-live-smoke --project-root . --config configs/dev.yaml --output-dir runs/r3-gpu/20261012-132720/embedding --confirm-live`: exit 0, `status passed` (semantic pairs, concurrency 2 requests in one batch of 8 inputs, GPU activity, idle unload, `vram_released`, `ram_released`). Model `Qwen/Qwen3-Embedding-0.6B` @ `97b0c614be4d`, 1024 dims. Evidence `runs/r3-gpu/20261012-132720/embedding/embedding-live-smoke-v3.json` sha256 `c782b1156a9fa22193e9fa1cfc1bf018974aa2a493a059db66d6d58e92a5353d`, `implementation_sha256` 22e16f0d1169 (= current hash, fresh). 30.6 s wall, peak 1,294 MiB, 58 C, VRAM 0 MiB after. Evidence only, bound in no profile.

## Step 6: knowledge index build and activation: BLOCKED (`not_run`)

- `knowledge-serve --config <B>` exited 2 at setup, `{"status":"failed","reason":"knowledge_service_setup"}` (logs `runs/r3-gpu/20261012-132720/knowledge/`; no GPU use, VRAM 0 MiB, nothing left running, sampler PID stopped).
- Root cause (reproduced with the project loader, secret values never printed): `knowledge_server.compose_curator_service` -> `load_inbound_security` raises `inbound API key is unavailable`. `SecretLoader.load` answers "Credential is unavailable or does not meet the security policy" for BOTH `./.secrets/generation-retrieval.api-key` (STATUS says the PM created it 2026-10-12, so it is missing or rejected by the credential policy; I may not inspect `.secrets/` to tell which) and `./.secrets/correction-retrieval.api-key` (my path for the second principal; nothing says it exists; the example uses `.secrets/correction-retrieval.key`). Both principals are mandatory when `knowledge.auto_bundle.enabled` (doctor fails with only one).
- No index build, no activation, no curator PIN, no approval. Build id and counts: not recorded. **Needed from the PM:** make `generation-retrieval.api-key` pass the credential policy (or tell me the policy failure), create a distinct `correction-retrieval.api-key` (or give the file name the PM chose), then run the build and activation (`POST /index/builds` with `Idempotency-Key`, `GET /index/status` etag, `POST .../activate` with `If-Match`; the curator calls must NOT carry a service key, `authenticate` refuses service principals).
- Consequence: arm B `not_run` (no activated index, so a reference job would be capped `retrieval_unavailable`).

## Step 7 arm E (text-only, profile E; run `runs/r3-gpu3-arms/e-20261012-132720/`, run-summary sha256 `87a3d614e19e1af3e924cd23c0f93ba328317ff494f5af6a0d42c446336f6623`; sampler/logs `runs/r3-gpu/20261012-132720/arm-e/`)

- Command (chain `.tmp/r3-gpu3/run_arm_e.ps1`): FLUX listener `editor-serve --config <E> --service-id flux2-klein-editor` (PID 26520, sampler PID 20308, both stopped by PID; VRAM 0 MiB and no compute apps after), then `run_generation_e2e.py --project-root . --config <E> --plan .tmp/r3-gpu3/plans/arm-e-plan.json (the tracked example, only output_root changed to runs/r3-gpu3-arms) --run-id e-20261012-132720 --confirm-live`. Driver exit 1 (finished, no case `completed`). Gemini 0 successful calls (allow_cloud false), Claude not configured. `quality.judged: false` (the user judges).
- Per image (n=2 each, 10 candidates, all produced, none failed): every case ended `completed_unverified`, cap `ledger_untrusted`, `selected_unverifiable`; deliverable = raw candidate 0.

| Case | Wall s | Planner (qwen35-2b) | Deliverable sha256 (12) |
|---|---|---|---|
| e2e-001 | 75.1 | 1 req, needs_review, `planner_segment_not_atomic` x2 attempts | ece1caedfbd2 |
| e2e-006 | 65.1 | 5 req, needs_review, `planner_segment_not_atomic` | 5d6090948f6d |
| e2e-022 | 145.2 | 1 req, needs_review, `planner_segment_not_atomic` | 48399dba8ffe |
| e2e-027 | 95.1 | 0 req, `planner_segment_uncovered` (normal attempt `response_failure`) | 5865ca7d00f2 |
| e2e-033 | 75.1 | 5 req, needs_review, `planner_segment_not_atomic` | bf8f5f976f4e |

- Driver wall per job p50 75.1 s, p95 145.2 s (nearest rank, n=5). **R-249 stage split not available:** `timing.json` has `enhancement_timing_present: false` and null VLM/lease/rewrite fields because enhancement was skipped (`prompt.lineage.skipped: ledger_untrusted`), and the job record holds no planning/verification stage seconds; only the driver wall (generation n=2 at about 58 s of it, the rest planning, lease waits and the 60 s cooldown is excluded). Peak board VRAM sampled 3,502 MiB at 5 s intervals (the FLUX listener alone reached 6.1 GB in its qualification steps; a 5 s sampler can miss a peak). Model swaps are part of the wall.
- Finding (not a defect of this round): the Qwen3.5-2B planner failed to build a trusted atomic requirement ledger for all 5 prompts (fail-closed by design), so no candidate was verified and enhancement never ran. Under this profile the pipeline cannot reach `completed`; the quality gates stay unmet, no gate was relaxed.

## Step 7 arm C (correction-on over HTTP, profile C; run `runs/r3-gpu3-arms/c-20261012-132720/`, run-summary sha256 `3d9ea9b1d4fd90ae34fcbdfc0cc00eae78642537ae172536c9167f4e2230557f`; logs/sampler `runs/r3-gpu/20261012-132720/arm-c/`)

- Command (chain `.tmp/r3-gpu3/run_arm_c.ps1`): FLUX listener PID 6668, `correction-serve --config <C>` PID 15372 (8070), sampler PID 13580, then `run_generation_e2e.py --project-root . --config <C> --service-client configs/evaluation/r3-gen-8gb-correction-client.example.yaml --plan .tmp/r3-gpu3/plans/arm-c-plan.json (same 5 prompts as arm E) --run-id c-20261012-132720 --confirm-live`. Driver exit 1 (finished, no case `completed`). All processes stopped by PID; VRAM 0 MiB and no compute apps after. Gemini 0 successful calls; Claude not configured.
- HTTP binding proven in `environment.json`: `mode http`, `service_id correction`, `profile_digest_match true` (server and local runtime digest `98e96566...`), `correction_mode after_generation`, `correction_provider_profile_id flux2-klein-images-edit`, `authenticated false` (loopback development actor).
- Per image: all 5 `completed_unverified` (cap `ledger_untrusted`); the correction job existed for every case and ended `status not_corrected`, `reason planning_requires_review` (state `failed`, no bundle, no result), deliverable = raw candidate 0 (`deliverable_sha256 == raw_candidate_sha256`: e2e-001 ece1caedfbd2, e2e-006 5d6090948f6d, e2e-022 48399dba8ffe, e2e-027 5865ca7d00f2, e2e-033 bf8f5f976f4e: identical to arm E, same seeds). Driver wall per job 65.1, 66.2, 62.1, 89.2, 64.1 s; p50 65.1 s, p95 (nearest rank, n=5) 89.2 s. Correction stage seconds per image not recorded in the evidence (no correction pass ran: planning stopped at review).
- Finding: the planner/ledger problem of arm E blocks correction as well (nothing to repair is provable); SAM 3 segmentation and the FLUX images-edit stage were therefore not exercised in arm C. This is evidence about the Qwen3.5-2B planner on 8 GB, not about FLUX.
- Arm B: `not_run` (step 6 blocker above).

## Step 8: Gemini generation smoke (cloud live, 1 image)

- Profile G (ignored) `configs/evaluation/r3-gen-8gb-e2e-gemini.g3.local.yaml` = current E + overlay `configs/overlays/gemini-generator.example.yaml`: `policy.allow_cloud true`, generator `gemini` (`max_calls_per_job 4`, `max_calls_total 5`, ledger `./.tmp/gemini-generation-call-ledger-r3batch.sqlite3`, `cloud_references forbidden`), `generation_pipeline.enabled true`, default generator stays `flux2-klein`. Claude escalation stays `not_configured`. `doctor` ok. The key file was never opened by me (project Python loaded it).
- Command (`.tmp/r3-gpu3/run_gemini.ps1`): `run_generation_e2e.py --project-root . --config <G> --plan .tmp/r3-gpu3/plans/gemini-plan.json --run-id g-20261012-132720 --confirm-live`. Plan = tracked smoke plan with `output_root runs/r3-gpu3-arms` and `gemini_success_budget 4` (one case e2e-006, `n 1`, `generator_id gemini`). No FLUX listener was started (Gemini needs none). Driver exit 1 (finished, case not `completed`); wall 15.5 s.
- Ledgers read read-only before/after. Generation ledger (`r3batch`): 1 completed -> 2 completed (this smoke used **1 successful call**, 0 failed; 3 of the 5-call total remain; 2 of 5 used across rounds). Main ledger `.tmp/gemini-call-ledger.sqlite3`: role rows unchanged (image_edit 4, planner 4 + 8 failed, reference_evidence 3); only its `commit_generation` token moved 439 -> 440 with no reservation row (not explained; no Gemini call is attributed to it).
- Result: `e2e-006` `completed_unverified`, caps `ledger_untrusted` (`ledger_not_trusted_original`, `verification_failed_ledger_untrusted`): the same Qwen3.5-2B planner limit as arms E and C. Route `cloud`, 1 candidate (sha256 `fd8804d85b6bdc6a891cb6a2cf873d67306fa95a17656b47ae36fb840e56fcb7`), `provider_response_ids [null]`. Quality unjudged (`quality.judged false`); my glance at the image is not a judgement.
- Evidence: `runs/r3-gpu3-arms/g-20261012-132720/` (run-summary sha256 `733440e8f19847833615664d64643141a25e69a372cd73c906dd9d9a0fd37d2f`, environment.json `a19157311da9f376c462047b6c5288f91c7a5a89480abea755422dc4bce6228f`), VRAM peak 2200 MiB (VLM only), sampler `runs/r3-gpu/20261012-132720/gemini/vram.csv`; VRAM after 0 MiB.

## Step 9: digest checks and tests

- `verify_evidence_bindings.py --project-root . configs/dev.yaml`: **failures 0** (log `runs/r3-gpu/20261012-132720/logs/step9-verify-dev.log`, sha256 `cfd72fdf9bc84ccd4210e3c2ac893d3c2ba199e06ae32be3655067c41368a457`).
- `test_slot.py -- <.venv python> -B -m pytest tests/unit/test_r3_gen_8gb_profile.py tests/unit/test_auto_reference_off_golden.py tests/unit/test_evidence_hash_scopes.py` (`PYTHONNOUSERSITE=1`, `ANTHROPIC_*` unset): **97 passed, 2 failed** (146 s; log `.../logs/step9-tests.log`, sha256 `999749098c03c15d282e12f7489c65155a9baccf4eccd7581c99cbf2e2f64bdd`). Both failures follow from the required `configs/dev.yaml` evidence rebind; I may not edit tests or examples:
  - `test_auto_reference_off_golden.py::test_off_mode_profile_digests_include_explicit_verifier_trust[configs/dev.yaml]`: pinned digest `256cb31c...` (line 129); the dev runtime digest is now `41adbd8d...`. Proven: HEAD's `configs/dev.yaml` loaded in this worktree gives exactly `256cb31c...`, so the pin was current before the rebind.
  - `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`: the evidence fields under `editor.openai_images_routes` in dev differ from the tracked example (the example still holds the previous rebind). PM: rebind the example and the pin in the integration change (the same documented step as every earlier rebind).
- My first invocation failed on my side (relative interpreter path passed to `test_slot.py`, `FileNotFoundError`); the rerun with the absolute path is the result above.

## Step 10: configuration audit, `not_run`, files, teardown

No source change in this round. The configuration surfaces touched are evidence bindings and the batch block.

| Row | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| FLUX batch (seconds_per_call 57.912, parallel_calls 1, `measured`) | `generation_pipeline.generators.flux2-klein.batch` in profiles E, B, C | `doctor` ok on each; the loader re-checks `measured_binding_sha256` | tracked example keeps `provisional`; D intentionally `provisional` (E's binding does not bind D) | the failed D attempt (doctor refused E's binding) is the failure evidence; existing unit tests cover the block | `configurable` (measured value, bound by hash) |
| Evidence rebinds (flux-service, flux-http, flux-images-edit, B-specific families) | `editor.*evidence_path/sha256` in D (tracked) and E/B/C | `verify_evidence_bindings` failures 0; composition FLUX rows pass | n/a | the two expected test failures above | `artifact-bound` |
| Gemini smoke profile G | `policy.allow_cloud`, `generation_pipeline.generators.gemini.*` | `doctor` ok | overlay `configs/overlays/gemini-generator.example.yaml` | budget enforced by the ledger (`max_calls_total 5`, plan budget 4) | `configurable`; the ledger cap is a user-approved budget |
| Arm and Gemini plans (`output_root runs/r3-gpu3-arms`) | plan copies under `.tmp/r3-gpu3/plans/` (scratch, deleted) | driver validates the closed keys | tracked plan examples | n/a | `test-only` |
| Defects | none new in code; see the PM list | | | | none classified `defect` |

`not_run`: step 6 index build and activation (credential policy blocker); arm B (needs the index and both retrieval keys); D batch measurement (D's FLUX generator is disabled by design: `generator_disabled`); Qwen-Image and SDXL requalification (decision 280: stale on dev, composition keeps 28 failures, all SDXL/Qwen rows); Gemini reference role (budget spent, D1); Claude escalation (off); any quality judgement of an image (the user judges); R-249 enhancement stage timings (`timing.json` has no enhancement fields in any arm: enhancement was skipped); correction-pass stage timings in arm C (planning stopped at review, so SAM and the edit never ran).

Files changed: tracked `configs/dev.yaml` (evidence rebinds only; FLUX `batch` stays `provisional`); `tasks/R3_GPU_ROUND3_TASK.md` (new); ignored: profiles E, B, C, G under `configs/evaluation/*.local.yaml`; evidence under `runs/r3-gpu/20261012-132720/` and `runs/r3-gpu3-arms/`. The untracked `data/` directory pre-dates this round (created Sep 20); the job stores under it were written by the arm C server. No git writes.

Teardown: every process started this round (FLUX listeners, `correction-serve`, samplers, embedding and knowledge attempts) was stopped by literal PID; ports 8101/8070/8092/8093 are free; no `python` or `nvidia-smi` process remains; VRAM 0 MiB (baseline); only the baseline `ChatGPT.exe` runs. `.tmp/r3-gpu3` scratch deleted.

For the PM:
- Make the `generation_retrieval` key pass the `SecretLoader` policy and provide the `correction_retrieval` key, then build and activate the index (24 reference sources, 180 approved heads expected) to unblock arm B and step 6.
- Update the `256cb31c...` pin and the example for the dev rebind (the 2 tests above).
- A D batch measurement needs D's FLUX generator enabled with a matching qualification request.
- The Qwen3.5-2B planner yields `ledger_untrusted` on every prompt (arms E, C and the Gemini smoke): no job reached `completed`, so no quality evidence reaches the user's criteria until the planner/verifier path produces a trusted ledger.

## R3-GPU-ARM-B (2026-10-12)

Head 198ccd09. Evidence `runs/r3-gpu/armb-20261012-223943/`; arm output `runs/r3-gpu-armb-arms/b-20261012-223943/`. Scratch `.tmp/r3-gpu-armb/`.

- Preflight: `verify_evidence_bindings.py` dev and B: failures 0; profile B (`configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml`, already holds the knowledge/auto_bundle block, both principals at `.secrets/{generation,correction}-retrieval.api-key`, `retrieval.mode auto`, `reference_verification on`): `doctor` status ok. No file under `.secrets/` was opened.
- Step 2: `knowledge-serve` on 8092 (loopback). `POST /knowledge-v1/index/builds` (Idempotency-Key `r3-armb-20261012-223943`, no service key): build `build-ec0eaa18c97749ebb34cce015e5acad6`, `ready` after about 16 s, `indexedRecords 24`, candidate `snapshot-c2b8cfec702830b8e2b6fedc`. `POST .../activate` with `If-Match` (status etag): HTTP 200, `activeRevision snapshot-c2b8cfec702830b8e2b6fedc`, state idle. Embedding ran in the knowledge process (peak 1,730 MiB, back to 0). No set-pin, decide or approval, no curator PIN.
- Counts (read-only SQLite on the store): approved heads 180 = 24 source_document + 24 each of applicability, assertion, asset, provenance_activity, rights_policy, transfer_policy + 11 concept + 1 publisher; pending_review heads (15 per kind) are not approved and not indexed. Matches the expected 24 sources and 180 approved heads.
- Step 3 running: FLUX listener (profile B) + knowledge-serve; plan = tracked arm E/C 5 prompts + e2e-041/042/044 (reference subjects), `gemini_success_budget 0`, `allow_cloud false`.
- Step 3 result (run `runs/r3-gpu-armb-arms/b-20261012-223943/`, run-summary sha256 `94f517611aa8d95d2d811867170c31423e317fd01c2c48a45519d7af30bcab97`; logs, sampler, per-case table `runs/r3-gpu/armb-20261012-223943/arm-b/`): driver finished, 8 cases, **0 completed**, wall 956.4 s. Gemini 0 calls (`allow_cloud false`, budget 0), Claude not configured. Quality unjudged.

| Case | Wall s | Outcome / reason | Retrieval | Plan s | Gen s | Verif s | Deliverable (12) |
|---|---|---|---|---|---|---|---|
| e2e-001 | 75.1 | completed_unverified, cap ledger_untrusted | skipped (ledger_untrusted) | 9.0 | 62.9 | 0.0 | ece1caedfbd2 |
| e2e-006 | 65.1 | same | skipped | 10.2 | 51.4 | 0.0 | 5d6090948f6d |
| e2e-022 | 60.1 | same | skipped | 8.2 | 51.3 | 0.0 | 48399dba8ffe |
| e2e-027 | 85.1 | same | skipped | 29.1 | 53.0 | 0.0 | 5865ca7d00f2 |
| e2e-033 | 65.1 | same | skipped | 10.3 | 50.4 | 0.0 | bf8f5f976f4e |
| e2e-041 Basenji | 60.3 | **failed**, `planner_identity_missing` (planning 58.0 s, no generation) | none | 58.0 | - | - | none |
| e2e-042 hoopoe | 60.1 | completed_unverified, ledger_untrusted | skipped | 6.5 | 52.5 | 0.0 | 0d91758bfd63 |
| e2e-044 Nyckelharpa | 65.1 | completed_unverified, ledger_untrusted | skipped | 11.8 | 51.5 | 0.0 | ebb9e183f39d |

- Driver wall per job (nearest rank, n=8): **p50 65.1 s, p95 85.1 s**. Stage seconds come from the job `timeline` (monotonic); the 5 s driver poll rounds the wall.
- **Retrieval and reference verification were NOT exercised.** Every job that planned ended `retrieval: {status: skipped, reason: ledger_untrusted}`, so no reference ids were retrieved, no per-reference verdicts exist, and the knowledge service log shows zero retrieval or bundle requests (only /health, /index/status, build, activate). Cause: the known 2B planner limit (no trusted ledger => retrieval skipped, enhancement skipped, `send_references false`), diagnosed under R3-LEDGER-DIAG; not fixed here. Stage timings for enhancement, retrieval and reference verification: none exist (not run). e2e-041 failed earlier in planning (`planner_identity_missing`, a different planner failure on the Basenji prompt; the job record holds no further detail). Deliverables for the five shared prompts are byte-identical to arms E and C (same seeds), as expected.
- Peak VRAM sampled at 5 s: 3,962 MiB (22:55:07, 64 C; the sampler can miss a shorter peak), peak temperature line `2026/10/12 22:57:23.098, 522, 73` (below 85 C; no abort). Cooldown: the driver's 60 s between jobs; knowledge build ran at 51 C.
- Teardown: stopped by literal PID (launcher and real child): FLUX listener 16904 and 14036 (and child 7912), knowledge 9932 and 8188 (and child 23088), samplers 17296 and 3176; driver 25056 had exited. Ports 8101/8092/8093/8070 free, VRAM 0 MiB (baseline 0), no compute apps, 48 C. Only the activated index remains in `data/knowledge/index/` (untracked, intended).

Configuration audit: no source or tracked config change; ignored profile B was used as found (knowledge block, both principals, `retrieval.mode auto`, `reference_verification on`). The plan copy (`gemini_success_budget 0`, `output_root`) is `test-only` scratch. No literal changed.

`not_run`: retrieval of references, per-reference verification verdicts, enhancement/retrieval/reference-verification stage timings, correction, Gemini and Claude (ledger_untrusted blocks the whole retrieval path; brief forbids a workaround).

Handoff labels: **Current status:** knowledge index built (`build-ec0eaa18c97749ebb34cce015e5acad6`, 24 records) and active; arm B ran on FLUX only but retrieval never started. **Done:** preflight, build, activation, counts, 8-job arm B, teardown. **Next agent must do:** R3-LEDGER-DIAG so a trusted ledger exists; then rerun arm B (the index is already active; start `knowledge-serve` + listener under B, no rebuild). **Must not be repeated:** FLUX requalification, rebinds, batch measure, embedding smoke, index build/activation, arms E/C.

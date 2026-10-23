# R3 Vast / H200 round plan (preparation only)

Read 2026-10-23. Task: [R3_VAST_PREP_TASK](../../tasks/R3_VAST_PREP_TASK.md). Requirements: R-261, R-169. Decisions: 204, 218, 221, 388, 400, 408, 417, 430, 459-461. Nothing here was run: no Vast call, no rental, no download, no paid call. The round waits for the user's explicit go (decision 417). Labels: **hub** = Hugging Face API read today; **kit** = `configs/vast/l40s-host.json` (N079, [runbook](../../tasks/R3_GPU_BATCH_RUNBOOK.md) is not copied); **assumption** = planning figure, not measured.

## 1. Scope split (PM answer to Q1)

| Part | Host | Gate evidence for R-261? |
|---|---|---|
| (a) L40S Vast round | one L40S, 45 GB VLM budget (decisions 217, 221, 271, 400) | No: numbers are reported only (decision 430) |
| (b) H200 readiness | a separate, later H200 host; no H200 host file is invented here | Yes, once a live H200 run exists |

The kit renders its runtime profile from `dev.yaml` (`vast_host.py:1500`, `render_vast_profile`), not from `linux-h200.yaml`. The H200 profile therefore has CPU load tests but no live evidence yet.

## 2. H200 VLM profile (decision 218), built in this task

`configs/linux-h200.yaml` now selects the registered `qwen38-27b` identity (`model_artifacts.py:97-133`). Every value was re-read from the Hub today (**hub**, `huggingface.co/api/models/unsloth/Qwen3.8-27B-GGUF`, tree `main`):

| Row | Value |
|---|---|
| Repository, revision | `unsloth/Qwen3.8-27B-GGUF` @ `4ca720788d1e01f1bff70c033e0d0028fd02e502` (head; lastModified 2026-08-20; licence apache-2.0) |
| Checkpoint | `Qwen3.8-27B-UD-Q2_K_XL.gguf`, 9,828,981,664 B, LFS oid `fd4730dd8aad070517978752b63d530aeb1740d2283cab9fa24f1e404032ddb0` |
| Projector | `mmproj-F16.gguf`, 927,607,488 B, LFS oid `cbb841a9ee0636b2ec172f5bb8df2ea8dfeb01e90fe7c6126581d662a0b4e43e` (the repository also lists `mmproj-BF16.gguf`, 931,146,432 B, not selected) |
| VRAM | `estimate_vlm_vram` = 15,726,052,960 B at context 28,672 and 2 slots (estimate); profile budget 45,000,000,000 B (decision 218's 45 GB), reserve 1 GiB unchanged |
| RAM budget | 17,179,869,184 B (16 GiB): assumption, the mapped pair is 10.76 GB; unmeasured |
| Trust | `verification.independence_scope: model`; planner and verifier are both `qwen38-27b`, so the relation is `same_model` (`verification_contracts.py:353-370`) |

Candidates of decision 408 that are documented but not in the registry (no committed profile, hashes `unknown`):

| Candidate | Hub facts read today | Hashes | Registry |
|---|---|---|---|
| `Qwen/Qwen3.8-27B-FP8` | head `017b9c7af6b5689d5dd426a76e0bc077eb5ca20a`, apache-2.0, lastModified 2026-08-14, 81 files, about 30.89 GB (sum of tree sizes, a summarised read), BF16 3.08 B + F8_E4M3 24.70 B params | per-file sha256 `unknown` (not read) | Not registered: only GGUF identities are expressible (R-169 gap). Needs a file-closure pin before a config can select it |
| SGLang or vLLM serving the GGUF + mmproj (A+) | documented in N079 and the 408 order | those of the GGUF above | Same files; the runtime is a kit item |

## 3. Price basis (estimate, read 2026-10-23, no API call)

Vast's own page [vast.ai/pricing](https://vast.ai/pricing) states three tiers (on-demand, interruptible, reserved) and **no per-GPU rate**. Third-party trackers are the only citable figures, so every USD figure is hours x price, an estimate to be replaced by the live console offer:

| GPU | Headline | Range cited | Sources |
|---|---|---|---|
| L40S | $0.61/h | $0.40-$0.61 | [Thunder Compute, May 2026](https://www.thundercompute.com/blog/nvidia-l40-pricing) $0.61; [ComputePrices](https://computeprices.com/providers/vast/gpus/l40s) $0.535; [Flopper](https://flopper.io/pricing/nvidia-l40s-48gb) $0.54; [GPUs.io](https://gpus.io/en/gpus/l40s) $0.40 |
| H200 | $3.55/h | $2.29-$4.17 | [ComputePrices](https://computeprices.com/providers/vast/gpus/h200) "from $3.55"; Barrack (April 2026) $2.29-2.32; ComputePrices H200 NVL $4.17 (a different SKU, used as the upper bound) |

Storage and bandwidth charges are unknown and excluded.

## 4. Round tasks, downloads, hours, USD

Minutes are wall clock. Kit rows are the profile's own estimates (`total_minutes` = 256, checked by running the loader). Rows marked A are assumptions with no measurement.

| # | Task | Downloads | Minutes | Basis |
|---|---|---|---|---|
| 1 | Kit as committed: bootstrap 58, smoke and qualification 132, serve 66 | VLM pair 10.76 GB; core 35.2 GB; external snapshots 49.1 GB (N079); SDXL and embedding per manifests (not re-read); venvs about 25 GB (estimate) | 256 | kit |
| 2 | Generation flow, >= 30 jobs, <= 30 s each (decisions 459, 460) | none | 30 | A: 30 x 30 s = 15 min at target, doubled for planner, verifier, retries |
| 3 | Edit flow, >= 30 jobs, <= 30 s each | none | 30 | A: same factor |
| 4 | Generate+edit flow, >= 30 jobs, <= 40 s total (461) | none | 40 | A: 30 x 40 s = 20 min, doubled |
| 5 | Requalification not in the kit: FLUX.2 HTTP, images-edit, global edit (rows 6, 7, 7b); Qwen-Image HTTP, images-edit, 2048 (rows 10-13); SDXL images-edit (row 3) | none | 75 | A: round-3 8 GB times 137-171 s and 522-598 s, Qwen-Image doubled, 7b unmeasured |
| 6 | VLM requalification against the 27B (count verifier, WP10) | none | 30 | A |
| 7 | Decision 408 arms: FP8 on SGLang and vLLM (call-and-parse only), SGLang + GGUF one-image check | Qwen3.8-27B-FP8 about 30.9 GB | 45 | A: 2 x (10 load + 5 requests) + 15 |
| 8 | Warm pool (388 for the H200, 400 for the L40S): not built; measure only after it is | none | 15 | A |
| | Rows 2-8 subtotal 265, plus 20% contingency | | 318 | A |

| Plan | Minutes | Hours | USD at $0.61 | USD at $0.40 |
|---|---|---|---|---|
| (a1) Kit only (row 1) | 256 | 4.27 | 2.60 | 1.71 |
| (a2) Whole L40S round in one rental (rows 1-8 + contingency) | 574 | 9.57 | 5.84 | 3.83 |
| (a3) Two rentals: kit, then rows 2-8 on a new host (re-bootstrap 58 min) | 632 | 10.53 | 6.43 | 4.21 |

| Plan | Minutes | Hours | USD at $3.55 | USD at $2.29 | USD at $4.17 |
|---|---|---|---|---|---|
| (b) H200 gate run: bootstrap 58 + 1.2 x (rows 2-6 and 8 = 220) | 322 | 5.37 | 19.05 | 12.29 | 22.38 |

Row 7 (decision 408 arms) is left out of (b): the VLM is chosen on the L40S round. The three flows alone need at least 15 + 15 + 20 = 50 min at the targets. No H200 host profile exists, so (b) assumes the kit's bootstrap time carries over (assumption).

The kit's `session.deadline_minutes` is 360 (decision 221), so (a2) needs that value raised to at least 600 or plan (a3).

## 5. Readiness gaps

| # | Gap | Evidence | Owner or fix |
|---|---|---|---|
| G1 | The kit has no step for the three flows (>= 30 jobs each), nor FLUX HTTP/images-edit/global edit, Qwen-Image HTTP/images-edit/2048, SDXL images-edit or 27B VLM requalification | step list of `l40s-host.json` | New kit steps: separate task after the user's go |
| G2 | No pre-registered job set with >= 30 jobs per flow: `r3-e2e-generation-plan.example.json` has 5 jobs, the reference plan 3 | `configs/evaluation/` | User-judged set (R-258, R-261); user input |
| G3 | Scope `model` with one 27B model makes every verifier reading untrusted (`verification_trust(same_model, model)` is False), so with T9 (fully automatic, unverifiable never passes) nothing can pass automatically on the committed H200 profile unless another model or provider attests | `verification_contracts.py:360-370`; test `test_one_27b_model_planning_and_verifying_is_same_model_and_not_trusted` | PM decision pending user review: keep `model` (fail closed, applied as answered) or choose `trust_all` with the `same_model` label in the report |
| G4 | `vision.startup_timeout_seconds` stays 180 s (the 8 GB value); the kit uses 600 s for the 27B. Raising it to 600 requires `vlm.enhancement.timeout_seconds` >= 690 s once enhancement is on (tested refusal in `test_r3_gen_enhance_deadline.py`) | run of the 60 linux-h200 test files with 600 | Set from the measured cold load in the L40S round |
| G5 | H200 Qwen-Image and Klein routes use `*.example.invalid` hosts and zero evidence digests (unqualified by design) | `linux-h200.yaml:303, 361, 1400` | H200 qualification after the host exists |
| G6 | Warm pool of decisions 388/400 is not built; `l40s-host.json` has no warm-pool or concept entry | grep count 0; DECISIONS_INDEX row 388 | Separate task |
| G7 | All requalification reports are stale (`implementation_sha256`), and any report bound to the 2B VLM must be redone for the 27B | runbook s2 | Rows 5 and 6 above |
| G8 | FP8 arms cannot be selected by profile: no registry identity, no per-file hashes | `model_artifacts.py` registry; `test_unregistered_27b_bf16_vlm_is_refused_fail_closed` | File-closure pin task if the user wants those arms |
| G9 | FP8 weights (about 30.9 GB) plus KV and the 45 GB cap on a 48 GB L40S: fit unverified | arithmetic only | Measure in row 7 |
| G10 | `.secrets/huggingface.token` is needed on the host for the gated SAM 3 download | N079 credentials table | User action at rental time |
| G11 | The Haiku arm is outside this round (decision 412) | | Reported as its own arm |

## 6. Verification status

Hub reads: today, through the project's read-only fetch, summarised by the tool (sizes and oids quoted verbatim; the FP8 total is a summed figure). CPU tests: see the task file. No GPU, host or live evidence.

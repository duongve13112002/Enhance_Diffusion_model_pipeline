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

Minutes are wall clock. Kit rows are the profile's own estimates (`total_minutes` = 420 after Batch C, checked by running the loader). Rows marked A are assumptions with no measurement.

| # | Task | Downloads | Minutes | Basis |
|---|---|---|---|---|
| 1 | Kit: bootstrap 58, smoke and qualification 132, serve 66 (the former 256) plus Batch C: four images-edit requalifications (FLUX.2, Qwen-Image, Qwen-Image 2048, SDXL: 64) and the three flow runs (100) | VLM pair 10.76 GB; core 35.2 GB; external snapshots 49.1 GB (N079); SDXL and embedding per manifests (not re-read); venvs about 25 GB (estimate) | 420 | kit |
| 2 | Generation flow, >= 30 jobs, <= 30 s each (decisions 459, 460): kit step `flow-generation` | none | 30 (in row 1) | A: 30 x 30 s = 15 min at target, doubled for planner, verifier, retries |
| 3 | Edit flow, >= 30 jobs, <= 30 s each: kit step `flow-edit` | none | 30 (in row 1) | A: same factor |
| 4 | Generate+edit flow, >= 30 jobs, <= 40 s total (461): kit step `flow-generate-edit` | none | 40 (in row 1) | A: 30 x 40 s = 20 min, doubled |
| 5 | Requalification still outside the kit: FLUX.2 HTTP and global edit (rows 6, 7b); Qwen-Image HTTP (rows 10-13). The images-edit rows 3, 7, 10-13 are in row 1 | none | 30 | A: round-3 8 GB times 137-171 s and 522-598 s, Qwen-Image doubled, 7b unmeasured |
| 6 | VLM requalification against the 27B (count verifier, WP10) | none | 30 | A |
| 7 | Decision 408 arms: FP8 on SGLang and vLLM (call-and-parse only), SGLang + GGUF one-image check | Qwen3.8-27B-FP8 about 30.9 GB | 45 | A: 2 x (10 load + 5 requests) + 15. Blocked: section 8 |
| 8 | Warm pool (399 budget): the profile example exists, no kit entry; measure only after one is added (section 9) | none | 15 | A |
| | Rows 5-8 subtotal 120, plus 20% contingency | | 144 | A |

| Plan | Minutes | Hours | USD at $0.61 | USD at $0.40 |
|---|---|---|---|---|
| (a1) Kit only (row 1) | 420 | 7.00 | 4.27 | 2.80 |
| (a2) Whole L40S round in one rental (rows 1 and 5-8 + contingency) | 564 | 9.40 | 5.73 | 3.76 |
| (a3) Two rentals: kit, then rows 5-8 on a new host (re-bootstrap 58 min) | 622 | 10.37 | 6.32 | 4.15 |

| Plan | Minutes | Hours | USD at $3.55 | USD at $2.29 | USD at $4.17 |
|---|---|---|---|---|---|
| (b) H200 gate run: bootstrap 58 + 1.2 x (rows 2-6 and 8 = 220) | 322 | 5.37 | 19.05 | 12.29 | 22.38 |

Row 7 (decision 408 arms) is left out of (b): the VLM is chosen on the L40S round. The three flows alone need at least 15 + 15 + 20 = 50 min at the targets. No H200 host profile exists, so (b) assumes the kit's bootstrap time carries over (assumption).

The kit's `session.deadline_minutes` is 360 (decision 221) and the kit alone is now 420, so even (a1) needs that value raised to at least 420 (and (a2) to at least 564), or two rentals: PM decision pending user review. Until then the deadline guard marks the late serve steps `not_run: deadline`; the loader does not refuse the overrun (`test_step_schedule_is_cumulative_and_reports_the_overrun_of_the_six_hour_budget`).

## 5. Readiness gaps

| # | Gap | Evidence | Owner or fix |
|---|---|---|---|
| G1 | PARTLY CLOSED (Batch C; Batch D added the Qwen-Image-2.1 and SDXL required arms, FP8 and A+ steps and the 480-minute L40S deadline; the schedule is 534 min, 54 over, all in the serve phase). The kit has `flow-generation`, `flow-edit`, `flow-generate-edit` and `requal-{flux,qwen,qwen-2048,sdxl}-images-edit` (`not_run: missing_input` until the operator supplies the registered plans and flow profiles). Still without a step: FLUX.2 HTTP, FLUX.2 global edit (needs the listener's `flux_global_edit.mode: qualification`, set by hand), Qwen-Image HTTP and the 27B VLM requalification (WP10: stored job, authorization and verifier directories, PM-run) | `l40s-host.json`, `rtx5090-host.json` | HTTP rows need rebind steps (`rebind_evidence.py`, old paths at `dev.yaml` 910/912/1314/1317 FLUX and 1106/1108/1346/1349 Qwen) and an output-directory redirect: next batch |
| G2 | CLOSED (Batch D, decisions 484-487): the sets are registered as `configs/evaluation/r3-vast-*.json` (prompts byte-identical to the proposals, `n` 1, cooldown 10, deadlines 3600/14400 as safety ceilings, PM decision pending). The edit sources come from an approval manifest (`edit_source_approval.py`, `bind_edit_sources.py`): a zero digest or an unapproved source is refused. The 30 scene prompts for the laptop images are `r3-vast-edit-sources-generation-plan.json` (not run). The proposals stay as refused history ([note](R3-job-set-proposals.md)) | `configs/evaluation/`, `tests/unit/test_r3_vast_job_sets.py` | none |
| G3 | CLOSED by decision 483: `configs/linux-h200.yaml` uses `independence_scope: trust_all`; planner and verifier are one 27B model, so `relation` stays `same_model` in every verification provenance, generation report and edit disposition (`is_independent_from_planner` is False). Test: `test_the_same_model_label_reaches_the_edit_and_generation_records`. Agreement below 85%: next step is a verifier from a different model (not built), section 7 | `verification_contracts.py:349-372, 537-549` | none |
| G12 | OPEN (Batch D did not build it). The kit has the flow steps in the 489 order (`flow-generation`, `flow-edit`, `flow-generate-edit`, `flow-followups`, `flow-edit-qwen`, `flow-edit-sdxl`), still on operator-supplied `*.local.yaml` flow profiles; no listener start and no committed flow profile, so the 455 stages (retrieval, REF-VERIFY, route A, DINO, OCR/leak check, knowledge store) are all `off` ([stage table](../../tasks/R3_VAST_PREP_TASK.md)). The overlay trio `merged-concepts.h200` + `route-a-generation` + `route-a-local-vlm` loads on `dev.yaml` (spike); evidence-bound flips need the same rental's `requal-*` digests | `run_generation_e2e.py` (no listener start) | Batch E: structured overlay renderer, `run_flow.sh`, stage wiring |
| G13 | CLOSED (Batch D, decision 460): `r3-e2e-followup-edit-plan/1`, `followup_edit_plan.py`, `scripts/r3_e2e/run_followup_edits.py`, kit step `flow-followups` (depends on `flow-generate-edit`); a failed generation stays in the denominator as `generation_failed`; per-job seconds against 40 s and each step against 60 s | `tests/unit/test_r3_followup_edits.py` | none |
| G14 | CLOSED (Batch D, decision 483): `round_agreement.py` + `scripts/r3_e2e/round_agreement.py` (`build-rubric`, `compare`), `relation` copied from the runs and refused when mixed, missing or not `same_model`. Open: the requirement lists (`r3-round-requirements/1`) are not authored | `tests/unit/test_r3_round_agreement.py` | Author the lists from the prompt text before any judge run |
| G4 | `vision.startup_timeout_seconds` stays 180 s (the 8 GB value); the kit uses 600 s for the 27B. Raising it to 600 requires `vlm.enhancement.timeout_seconds` >= 690 s once enhancement is on (tested refusal in `test_r3_gen_enhance_deadline.py`) | run of the 60 linux-h200 test files with 600 | Set from the measured cold load in the L40S round |
| G5 | H200 Qwen-Image and Klein routes use `*.example.invalid` hosts and zero evidence digests (unqualified by design) | `linux-h200.yaml:303, 361, 1400` | H200 qualification after the host exists |
| G6 | The warm pool code and the H200 example profile exist; no committed profile enables it and the kit has no entry. Analysis: section 9 | `concept_model_pool.py`; `configs/services/concept-models.h200.example.yaml` | Separate task |
| G7 | All requalification reports are stale (`implementation_sha256`), and any report bound to the 2B VLM must be redone for the 27B | runbook s2 | Rows 5 and 6 above |
| G8 | PARTLY CLOSED (Batch D, decision 408(1)): the closure manifest `configs/artifacts/qwen3.8-27b-fp8-017b9c7af6b5689d5dd426a76e0bc077eb5ca20a.json` (77 files; 67 LFS sha256 from the Hub tree, 10 small non-LFS files hashed from the pinned revision), `artifacts-vlm-fp8` fetch step, `scripts/vast/serve_vlm_runtime.sh` and the steps `vlm-fp8-sglang` / `vlm-fp8-vllm`, a call-and-parse probe (`vast_host probe-vlm`). Unverified: that the pinned runtimes load the repository and accept the serve flags (help-flag gate only); live run not done | `test_vast_vlm_probe.py`, `test_vast_kit.py` | Row 7 live check |
| G9 | FP8 weights (about 30.9 GB) plus KV and the 45 GB cap on a 48 GB L40S: fit unverified | arithmetic only | Measure in row 7 |
| G10 | `.secrets/huggingface.token` is needed on the host for the gated SAM 3 download | N079 credentials table | User action at rental time |
| G11 | The Haiku arm is outside this round (decision 412) | | Reported as its own arm |

## 6. Verification status

Hub reads: today, through the project's read-only fetch, summarised by the tool (sizes and oids quoted verbatim; the FP8 total is a summed figure). CPU tests: see the task file. No GPU, host or live evidence.

## 7. Agreement rule (decision 483)

Planning and verification are one 27B model: every report keeps `relation: same_model` (provenance `relation`, generation report `relation` and `independence_scope`, edit disposition `verifier_relation`); `trust_all` only lets the reading count, it never relabels it as independent. The round reports automatic-judge vs user agreement against the R-261 target (85%).

**Rule:** if the agreement verdict is `below` (or `undetermined` for lack of pairs), the next step is a verifier from a different model (option B). It is not built and not scheduled; the user decides after the numbers.

**Gap entry (G14, closed in Batch D; the table lists what was missing, decision 475).** `scripts/r3_a0/agreement.py` already pairs judge and user answers per requirement, per image `intent_met` and quality, with exact Clopper-Pearson bounds and a `meets`/`below`/`undetermined` verdict against `--target` (tests: `test_r3_a0_scripts.py:729+`). What is missing:

| Part | Gap |
|---|---|
| Inputs | A rubric built from the registered round sets (the script takes the A0 rubric, label keys `a\|image\|index`), the user's labels for the round jobs, and judge rows from the 27B run (`vlm_judge_reader.py` shape) |
| Output | No `relation` field: the agreement report must copy `relation` and `independence_scope` from the run's records and refuse a mix |
| Home | A round wrapper beside `scripts/r3_a0/agreement.py` (for example `scripts/r3_e2e/round_agreement.py`), reading the three flow runs' job records |
| Tests | Pairing of judge and user per job; `unsure` excluded from the denominator and listed; a below-target verdict names option B; a missing label is refused, not counted as agreement; the `same_model` label is present in the output |

## 8. FP8 arms (decision 408): plan; steps 2-4 built in Batch D

Batch D built steps 2-4 for 408(1) (call-and-parse only, never the full flow) and added 408 A+ (SGLang with the GGUF file, one solid-colour image request; `image_seen` is a recorded finding, and N038 found no mmproj path in SGLang v0.5.20, so the flow stays on llama.cpp unless an image was seen). Step 5 is the live run. The text below is the Batch C plan, kept for the reasoning. What existed: `vision.served_model` (`vlm_served_identity.py`, example `configs/vlm-vllm-served-model.example.yaml`) lets a profile name a vLLM or SGLang model by id, declared repository and 40-hex revision with `declared_only` proof (SGLang: `declared_gateway_listing` behind the VLM gateway, external). `weight_quantization: fp8` means online FP8 on a BF16 checkpoint (`vlm_identity.py:130`), not the pre-quantized `Qwen/Qwen3.8-27B-FP8` repository.

| Step | Work | Kind |
|---|---|---|
| 1 | Decide what the FP8 arm is: the pre-quantized repository (`weight_quantization: none`, the checkpoint carries its own scheme) or online FP8 of a BF16 checkpoint (`fp8`, a different download); `required_quantization_bits` is 16 for safetensors either way | User question |
| 2 | File-closure manifest for the chosen repository (81 files, about 30.9 GB; sha256 from the hub tree, no download) under `configs/artifacts/`, as the Qwen-Image and FLUX external manifests are, so the fetch verifies hashes (CLAUDE.md section 6) | Data plus one hub read |
| 3 | Kit: a VLM serve script for vLLM and for SGLang (the existing `serve_vllm.sh`, `serve_sglang.sh` serve the diffusion models; `serve_vlm.sh` is llama.cpp), an arm step per runtime and a fetch entry | Kit scripts and `l40s-host.json`, `rtx5090-host.json` |
| 4 | Overlay example for the arm (`vision.runtime`, `served_model`, `weight_quantization`), the arm reported as its own arm, plus load, override and refusal tests | Config and tests |
| 5 | Run (row 7): 2 x (10 load + 5 requests) + 15 min, call-and-parse only; fit on 48 GB unverified (G9) | Live, PM |

Size: steps 2-4 are config and kit work (no `src` change expected); step 1 gates everything. Unverified: whether the pinned vLLM and SGLang versions load this repository.

## 9. Warm pool: Step 0 analysis (not built)

| Item | State |
|---|---|
| Code | Exists: `concept_model_pool.py` (`ConceptModelPool`, `load_concept_model_pool`): restorer, reranker and embedder under one host lease, budgets, LRU eviction, idle unload, owned loads, host check against `configs/hosts` (a pool whose VRAM budget exceeds the GPU total is refused) |
| Profile | `configs/services/concept-models.h200.example.yaml`: `warm_pool`, 900 s idle, 24 GiB RAM, 6 CPU threads, 12 GiB VRAM (decision 399); `configs/overlays/concept-retrieval.h200.example.yaml` is the knowledge-side overlay. Committed profiles keep `concept_retrieval` and `concept_pool` null |
| Budget discrepancy | The brief quotes decision 388 (12 GiB VRAM, 16 GiB RAM, 4 CPU); decision 399 raised it to 24 GiB RAM and 6 CPU, and decision 400 gives the L40S the same pool. The example follows 399. Which figure applies is a PM question |
| Missing | (1) A host file under `configs/hosts` for the H200 and for the L40S (only dev-8gb and generic gpu-host examples exist); (2) an L40S concept-models profile (decision 400; only H200 and dev-8gb examples); (3) a kit entry: fetch of the three members' artifacts, a start step for the knowledge service with the pool, and a measure step; (4) the live measurement (cold load, warm hit, idle unload at 900 s, eviction under peer wait): never run |
| Size | Small for 1-3 (profile and kit data, tests of load, override and refusal; no `src` change expected); the measurement is a GPU task of about 15 min (row 8) after the kit entry exists |

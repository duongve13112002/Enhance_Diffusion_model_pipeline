# R3 Vast / H200 round plan (preparation only)

For the Dec 21 offline checks, see [current readiness](../../tasks/R3_L40S_READINESS.md). Historical schedule estimates below exclude remaining preparation. No rental has started.

Ordinary rendering and `services --validate-bindings` both check the effective GPU roster (924). A listener added by an arm needs its actual resource claim. The renderer refuses conflicting output owners before any publication. Where historical planning notes below suggest lowering the unmeasured DINO reserve, follow [the current decision](../../tasks/R3_L40S_READINESS.md#baseline-at-b4f27105). Only the isolated measurement in decision 926 may inform new budgets.

The L40S Images Edit steps consume current-rental listener reports through `scripts/vast/qualify_images_edit.py`. Wait for a successful host step before using its output. A private attempt directory is diagnostic only. The complete verified pair becomes available together, after staged profile cleanup. On L40S, `plan-qwen-http` uses `scripts/vast/qualify_qwen_http.py` after Qwen service qualification. A reference-enabled selected Qwen editor needs the three current reports even under an arm override. Both consumers use the same logical HTTP output directory. Review [time and evidence limits](../../tasks/R3_L40S_READINESS.md#schedule-sensitivity).

## L40S measurement inputs, decisions 706 and 835

Run the offline plan with project Python and `scripts/lmf691_negation.py plan --profile configs/evaluation/lmf691-negation-l40s.example.yaml`. Before a separately authorized measurement, generate `configs/evaluation/vast-l40s.local.yaml` through the L40S host profile step. The reused local overlay supplies the planner and reader settings. The generated base supplies the actual local model and projector. The plan reads the frozen set. The live path checks role identities before the lease. Use a complete passing report and its original digests only for the model actually measured. The 27B and optional Qwen4 measurements cannot share authority.

### Qwen4 artifact research, Dec 21

The [publisher's public metadata](https://huggingface.co/api/models/unsloth/Qwen4-35B-A3B-GGUF/revision/3260a77d6f04ad2a5b227b1915b6a1d148140fad?blobs=true) for `unsloth/Qwen4-35B-A3B-GGUF` at `3260a77d6f04ad2a5b227b1915b6a1d148140fad` gives the following candidates. Recheck at acquisition. Git object IDs do not identify downloaded weight bytes.

| Relative file | Bytes | SHA-256 |
|---|---:|---|
| `UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf` | 17214963808 | `baf836c679dd4613b4a91948a70e9aa7ca7ce4f5195083f9e46b60b6c0cd9f30` |
| `UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf` | 11520258240 | `419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4` |
| `mmproj-F16.gguf` | 899283200 | `3805de49141d2695d7d399ec67766b9f9d9b5f7b00050c1f3e78b3793be77ac6` |

The pinned llama.cpp b10883 [architecture table](https://github.com/ggml-org/llama.cpp/blob/b10883/src/llama-arch.cpp) includes the reported `qwen4exp` identifier. Its [model loader](https://github.com/ggml-org/llama.cpp/blob/b10883/src/llama-model-loader.cpp) reads the split count and derives part names from the first path. The diagnostic binds both parts in order, the F16 projector and the verified native launcher. The first shard is the entry point. Its evidence cannot qualify an ordinary planner, a count verifier or the 27B model. Live compatibility, memory, latency and accuracy remain unmeasured.

With the L40S base already generated, use the project interpreter from the checkout root. The first command writes a new private bootstrap profile only. The second verifies existing artifacts without building or downloading. Acquisition requires separate approval and the existing explicit build inputs.

```text
python scripts/lmf691_negation.py prepare --profile configs/evaluation/lmf691-negation-l40s-qwen4.example.yaml --project-root . --output configs/evaluation/vast-l40s-qwen4-prepared.local.yaml
python -m image_correction qwen-bootstrap --project-root . --config configs/evaluation/vast-l40s-qwen4-prepared.local.yaml --verify-only
```

For an authorized measurement use the Qwen4 example as the `--profile` argument of the 691 runner and keep its run directory and ledger distinct. Use the same frozen cohort and thresholds. Both host verification steps and managed VLM launchers use `--verify-only`. The explicit acquisition script retains its build path.

Read 2026-10-23. Task: [R3_VAST_PREP_TASK](../../tasks/archive/closed-20261231/R3_VAST_PREP_TASK.md). Requirements: R-261, R-169. Decisions: 204, 218, 221, 388, 400, 408, 417, 430, 459-461. Nothing here was run: no Vast call, no rental, no download, no paid call. The round waits for the user's explicit go (decision 417). Labels: **hub** = Hugging Face API read today; **kit** = `configs/vast/l40s-host.json` (N079, [runbook](../../tasks/R3_GPU_BATCH_RUNBOOK.md) is not copied); **assumption** = planning figure, not measured.

## 1. Scope split (PM answer to Q1)

| Part | Host | Gate evidence for R-261? |
|---|---|---|
| (a) L40S Vast round | one L40S, 45 GB VLM budget (decisions 217, 221, 271, 400) | Yes: the R-261 gate since decisions 505, 508 (replace "H200 only", 430) |
| (b) H200 readiness | no gate round and no H200 host file (505, 508); the H200 profile stays a deployment profile | No |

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
| G1 | PARTLY CLOSED (Batch C; Batch D added the Qwen-Image-2.1 and SDXL required arms, FP8 and A+ steps and the 480-minute L40S deadline; Batch F added the set, experiment-arm, transfer and profile-render steps: the schedule is now 430 min against the 480-minute all-in L40S deadline after decision 505 (20 min of it kept for transfer and teardown), see section 10 and the "Replan 505" minutes table in the task file; the 756-minute plan of decisions 495 and 496, with the six flow steps and the set steps below, is superseded: the 30-job Qwen-Image and SDXL flow steps, the four set steps, five arms and the serve phase are no longer kit steps, their flows, plans and arms stay in the spec). The F4 kit had the six flow steps, the four set steps (the registered 340 generation and edit plans pinned by sha256 and run as derived plans with the decision 486 run settings n 1 and cooldown 10 s, the two frozen extra-case plans of decision 496, pinned by sha256), `set-count-verify` (the 60 existing count images verified on the round's VLM, nothing regenerated; decisions 310, 490) and `requal-{flux,qwen,qwen-2048,sdxl}-images-edit` (505 dropped the 2048 one); the flows render their own profiles (`flow-profiles`) and start their own listeners (`run_flow.sh`), and are `not_run` only when a bound plan, a same-rental report or the source approval is missing (the approvals, which the user gives on one page after run 439, give `not_run: source_approval_missing`; the unmeasured profile values are listed as "unmeasured, measured on the rental" in the render report, and `plan-report.json` `measured[]` records each step's elapsed minutes against the estimate and its peak VRAM). Still without a step: FLUX.2 HTTP, FLUX.2 global edit (needs the listener's `flux_global_edit.mode: qualification`, set by hand), Qwen-Image HTTP and the 27B VLM requalification (WP10: stored job, authorization and verifier directories, PM-run) | `l40s-host.json`, `rtx5090-host.json` | HTTP rows need rebind steps (`rebind_evidence.py`, old paths at `dev.yaml` 910/912/1314/1317 FLUX and 1106/1108/1346/1349 Qwen) and an output-directory redirect: next batch |
| G2 | CLOSED (Batch D, decisions 484-487): the sets are registered as `configs/evaluation/r3-vast-*.json` (prompts byte-identical to the proposals, `n` 1, cooldown 10, deadlines 3600/14400 as safety ceilings, PM decision pending). The edit sources come from an approval manifest (`edit_source_approval.py`, `bind_edit_sources.py`): a zero digest or an unapproved source is refused. The 30 scene prompts for the laptop images are `r3-vast-edit-sources-generation-plan.json` (not run). The proposals stay as refused history ([note](R3-job-set-proposals.md)) | `configs/evaluation/`, `tests/unit/test_r3_vast_job_sets.py` | none |
| G3 | CLOSED by decision 483: `configs/linux-h200.yaml` uses `independence_scope: trust_all`; planner and verifier are one 27B model, so `relation` stays `same_model` in every verification provenance, generation report and edit disposition (`is_independent_from_planner` is False). Test: `test_the_same_model_label_reaches_the_edit_and_generation_records`. Agreement below 85%: next step is a verifier from a different model (not built), section 7 | `verification_contracts.py:349-372, 537-549` | none |
| G12 | PARTLY CLOSED (Batch F, decisions 455, 489, 490, 492; AUD-042 and PERF-002: the hosted overlays no longer require the cloud reader and each flow's GPU roster is admitted against the card, sections 9 and 11). `configs/vast/flow-profiles.json` + `src/image_correction/vast_flow_profile.py` render nine flow profiles (generation, edit, generate+edit, follow-ups, the Qwen-Image and SDXL arms, four set flows) from the rendered L40S profile and `configs/overlays/vast-*.yaml`, each loaded by its real loader; the editor evidence rows are bound to the same rental's reports (`render --run-dir`). `scripts/vast/run_flow.sh` starts the listeners of a flow (embedding 8093, knowledge 8092, DINO 8098, FLUX 8101, Qwen 8102, SDXL 8100, correction 8070; SAM 3 and the VLM stay in process) and stops them on exit, interrupt or termination, then checks the GPU is free. The 455 stage table has ten `on` rows (concept retrieval with reranker and restorer, REF-VERIFY, route A, DINO, leak check, knowledge store and approved references, generate-then-correct, no cloud call), no `off` row and three `pending feature batch` rows with the PM-confirmed mapping: E1 request images, canvas, reference long side, place label, variants; E2 the text check (`text_check`, `min_agreeing_readers`, decisions 346, 348), model-memory mode and the OCR readers (cloud readers, 458); E3 the R-261 HTML report and the 342 likeness block. The FLUX global-edit evidence (299c) and the generator HTTP evidence are no stage rows: the render lists them as `unbound_evidence` (kit gaps). The generators run in `qualification` mode (the runbook section 4 flip), reported as such. Still open: no step produces the HTTP and global-edit evidence, the 340 plans live in the gitignored `runs/r3-gpu4/20261017-w4/plans/` (pinned by sha256, shipped by the transfer, run as derived `vast-plan-set-340-*.local.json` files with the same cases pinned by sha256 and the decision 486 run settings; the count set and its 60 images ship the same way), the two extra-case plans are frozen (decision 496: `r3-vast-set-extra-{generation,edit}-plan.json`, pinned by sha256; the `r3-e2e-set-extra-*.proposal-unfrozen.json` files stay as refused history) and the source-approval manifests of the edit sets are the user's to author; those set steps are `not_run` until then, and nothing ran on a GPU. Decision 495: four baseline arms (`placement-primary-only`, `add-boxes`, `refverify-on`, `relative-cross-check`) have `reuse_flow_run` and no step; their rows are the first 10 cases of the main edit or generation run (`case_ids` in the comparison spec, `summary_sha256` and `selected_case_ids` in the report), allowed only while the arm overlay leaves the flow's rendered profile unchanged (checked when the spec is written; otherwise that group has no spec). Decision 505: the Qwen-Image and SDXL flows run as the `standalone` 10-case arms `qwen-image-10` and `sdxl-10` (a group of one arm, no baseline); derived arm plans pass `--approved-subset` so the 30-entry source approval still gates them; the 340 and extra set flows, `edit-qwen`/`edit-sdxl` as 30-job flows and six 290-family arms stay in the spec without a kit step | `vast_flow_profile.py`, `method_comparison.py`, `run_flow.sh`, `tests/unit/test_vast_flow_profile.py`, `tests/unit/test_method_comparison.py` | PM: obtain the source approvals |
| G13 | CLOSED (Batch D, decision 460): `r3-e2e-followup-edit-plan/1`, `followup_edit_plan.py`, `scripts/r3_e2e/run_followup_edits.py`, kit step `flow-followups` (depends on `flow-generate-edit`); a failed generation stays in the denominator as `generation_failed`; per-job seconds against 40 s and each step against 60 s | `tests/unit/test_r3_followup_edits.py` | none |
| G14 | CLOSED (Batch D, decision 483): `round_agreement.py` + `scripts/r3_e2e/round_agreement.py` (`build-rubric`, `compare`), `relation` copied from the runs and refused when mixed, missing or not `same_model`. Open: the requirement lists (`r3-round-requirements/1`) are not authored | `tests/unit/test_r3_round_agreement.py` | Author the lists from the prompt text before any judge run |
| G4 | `vision.startup_timeout_seconds` stays 180 s (the 8 GB value); the kit uses 600 s for the 27B. Raising it to 600 requires `vlm.enhancement.timeout_seconds` >= 690 s once enhancement is on (tested refusal in `test_r3_gen_enhance_deadline.py`) | run of the 60 linux-h200 test files with 600 | Set from the measured cold load in the L40S round |
| G5 | H200 Qwen-Image and Klein routes use `*.example.invalid` hosts and zero evidence digests (unqualified by design) | `linux-h200.yaml:303, 361, 1400` | H200 qualification after the host exists |
| G6 | PARTLY CLOSED (Batch F, decisions 399, 400). `configs/services/concept-models.l40s.example.yaml` (24 GiB RAM, 6 CPU, 12 GiB VRAM, 900 s idle), host files `configs/hosts/{l40s,h200}.example.yaml` and the VLM members `configs/services/vlm-{l40s,h200}.example.yaml` (generated by `vast_flow_profile vlm-member`, drift-tested; the generator restores the scaling comments of `vlm.example.yaml`, which the YAML dump drops, so the decision 418 and drain-floor sweeps read them) load together; the kit entry is `artifacts-pool` (restorer, reranker, gemma2 manifests) plus the knowledge listener of every flow, which loads the pool. The 45 GB VLM and the 12 GiB pool do not fit the 48.3 GB card together, so the host lease serialises them. Not built: a cold-load / warm-hit / idle-unload measurement step (no CLI exists); the committed H200 pool still names the 4-GPU `gpu-host.example.yaml`, not `hosts/h200.example.yaml` | `concept_model_pool.py`; `tests/unit/test_vast_flow_profile.py` | PM: bind the H200 pool to its host file; measurement is a separate task |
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

## 9. Warm pool: Step 0 analysis (items 1-3 built in Batch F; the measurement is not)

| Item | State |
|---|---|
| Code | Exists: `concept_model_pool.py` (`ConceptModelPool`, `load_concept_model_pool`): restorer, reranker and embedder under one host lease, budgets, LRU eviction, idle unload, owned loads, host check against `configs/hosts` (a pool whose VRAM budget exceeds the GPU total is refused) |
| Profile | `configs/services/concept-models.h200.example.yaml`: `warm_pool`, 900 s idle, 24 GiB RAM, 6 CPU threads, 12 GiB VRAM (decision 399); `configs/overlays/concept-retrieval.h200.example.yaml` is the knowledge-side overlay. Committed profiles keep `concept_retrieval` and `concept_pool` null |
| Budget discrepancy | The brief quotes decision 388 (12 GiB VRAM, 16 GiB RAM, 4 CPU); decision 399 raised it to 24 GiB RAM and 6 CPU, and decision 400 gives the L40S the same pool. The example follows 399. Which figure applies is a PM question |
| Missing | Built in Batch F: (1) host files `configs/hosts/l40s.example.yaml` and `h200.example.yaml`; (2) `concept-models.l40s.example.yaml`; (3) the kit entry (`artifacts-pool` fetch, the knowledge listener with the pool in every flow). Not built: (4) the live measurement (cold load, warm hit, idle unload at 900 s, eviction under peer wait), and a CLI that would record it |
| Size | Small for 1-3 (profile and kit data, tests of load, override and refusal; no `src` change expected); the measurement is a GPU task of about 15 min (row 8) after the kit entry exists |
| GPU roster (AUD-PERF-002) | `flow-profiles.json` `gpu_roster` lists every member that shares the L40S (VLM, concept pool, restorer, reranker, DINO, the flow's editor) with its share and handoff (`host_lease` for the VLM and pool members the host file lists, `service_lease` for DINO and the editors); each flow names its `gpu_members`. `src/image_correction/vast_gpu_roster.py` reads each byte figure from the profile that declares it and runs `admit_static` against `configs/hosts/l40s.example.yaml` GPU 0 (48,305,799,168 B); the renderer refuses a flow whose roster does not fit. The 45 GB VLM and the 12 GiB pool are time-shared under the host lease (the 53.9 GiB sum of the audit is never co-resident); FLUX's 1 GiB reserve is the `resources` block of the flow profile, not a second figure. |
| Roster result | Edit, Qwen-Image, SDXL and count-verify flows fit (VLM phase 46,073,741,824 B = 45,000,000,000 budget + 1 GiB reserve, plus the restorer and reranker idle contexts of 1 GiB each = 48,221,225,472 B, 84,573,696 B under the card). **The flows that run DINO do not fit on the committed figures:** the same phase plus DINO's 1 GiB idle context is 49,294,967,296 B, 989,168,128 B over the card, so the renderer refuses `generation`, `generate-edit`, `followups` and the two generation set flows (PM decision pending user review: lower the VLM budget to at most 44,010,831,872 B, lower a reserve, or place DINO elsewhere; every figure is an unmeasured audit example, so the real peak is unmeasured until the L40S run). Pinned by `test_the_committed_dino_flow_rosters_are_refused_by_the_card_figure`. |

## 10. Replan 505: one L40S, 8 h all-in, GGUF (built; nothing run)

User decisions 505, 507, 508 (2026-10-28) replace the 865-minute round of 495: one L40S rental of at most about 480 min including setup, downloads, every run, evidence transfer and teardown; no H200; the L40S run is the R-261 gate with every threshold unchanged; VLM and diffusion weights are GGUF where a build exists. Section 1's split and the H200 rows of sections 2 and 7 describe the earlier plan; the live round is this one.

| Order | Block | Min (A = assumption) | Cumulative |
|---|---|---|---|
| 0 | Bootstrap (GGUF VLM, FLUX, Qwen-Image, SDXL, SAM 3, embedding, pool, DINO fetches overlapped), transfer, doctor | 62 | 62 |
| 0 | Same-rental qualifications (FLUX 42, Qwen-Image 57, SDXL 33), four primary render steps and comparison specs | 137 | 199 |
| a | Generation, edit, generate+edit flows (30 jobs each) and follow-ups | 120 | 319 |
| b | Qwen-Image and SDXL arms (10 jobs each), renders and comparisons | 30 | 349 |
| - | Count render and qualification (502/Q1), VLM smoke and SAM 3 / embedding checks | 34 | 383 |
| c | FLUX reference arms (4 x 13 + compare) | 53 | 436 |
| | Finish reserve and remaining slack | 20 / 24 | 480 |

Dec 21 adjustment (1041). Each scheduled flow now renders independently. The FLUX service producer stays outside the cut list. A failed shared-service write keeps the last validated file, but only a successful render with current prerequisites admits a consumer. The unfiltered manual render still checks all flows. The table excludes the unresolved 691, 835 and 926 timings. It does not certify that these additional steps will fit.

Cut: serve phase, FP8 and A+ checks, SGLang / vLLM-Omni runtimes and non-GGUF fetches, 2048 requalification, the 30-job Qwen-Image and SDXL flows, the 340 and extra sets, six 290-family arms, two smokes (326 min net). Flagged non-GGUF entries (kept, not substituted): SDXL inpainting (only two unverified UNet-only third-party GGUF copies exist), the Qwen-Image text encoder (no GGUF in the pinned repo) and the VAEs. The FP8 VLM arm of decision 408 is dropped pending the user's review. The latency measurement of every flow is kept; a missed target is reported, not cut. Full tables, risks and the configuration audit: "Replan 505" in the [task file](../../tasks/archive/closed-20261231/R3_VAST_PREP_TASK.md).

### 10a. Fold-check pre-step (T-FOLD-ADOPT; decisions 569, 570; added 2026-11-06, built as a procedure, not run)

Decision 570 allows `requirement_planner.edit_fold_check.mode: cross_check` only where the checker passed its gate. Checker `FOLD_ORDER_CHECK_V03` passed pre-registered probe 4 with **Claude Haiku 5.5** (0 of 30 depictions answered `order`, 29 of 30 orders). **The adoption rests on probe 4 alone:** the 15-case end-to-end rerun met G1, G3 and G4 but did not discriminate (flag-only dropped 0 of 5 look-alike verbs as well, the checked fold equals the flag-only fold, and the checker changed no fold in that draw), so it is no evidence for the checker. The L40S flows plan with a **local Qwen3.8-27B** that has never been measured as the checker, so every L40S flow profile stays `off` until the same gate passes on the rental (decision 570 "any failed gate keeps off", S30).

| Order | Step | Command (placeholders as in `configs/vast/l40s-host.json`) | Min (A) |
|---|---|---|---|
| 0b | After the plain `flow-profiles` render (every `edit_fold_check.mode` is `off`): derive a checker profile from the rendered edit profile | `{python} -B scripts/r3_a0/fold_risks_profiles.py --project-root {root} --arm qwen --base-profile configs/evaluation/vast-flow-edit.local.yaml --out configs/evaluation/zz-fold-risks-l40s-27b.local.yaml` | 0 |
| 0b | Probe 4, checker only, on the local 27B (60 calls, no cloud call, no planner call) | `{python} -B scripts/r3_a0/fold_risks_probe.py --route local --project-root {root} --profile configs/evaluation/zz-fold-risks-l40s-27b.local.yaml --probe-file tests/fixtures/fold_risks_checker_probe_4.json --probe-sha256 e826c665a74e2e443a45bb00e00a73b7b2afd9670f91abe1d685baaa0f6bf579 --revision FOLD_ORDER_CHECK_V03 --max-calls 60 --out runs/vast/{run_id}/fold-check-probe-4-27b` | 8 A |
| 0b | Gate: the probe writes it into `results.json` (`gate.status` `PASS`, `FAIL` or `INCOMPLETE`) from the pre-registered numbers in `tests/fixtures/fold_risks_preregistered.json`: `depiction_answered_order` <= 1 **and** `order_taken_as_expected` >= 27 over all 60 items (the probe-4 gate, unchanged); quote both numbers | read `gate` | 0 |
| 0b | **PASS:** re-render with the switch, before the first flow step: `vast_flow_profile render --fold-check --fold-check-record runs/vast/{run_id}/fold-check-probe-4-27b/results.json ...` (and `render-arm --fold-check --fold-check-record ...` for each arm); the render refuses a record that is not a complete, passing probe-4 run on the local checker. **FAIL, INCOMPLETE, error or missing record:** keep the plain render; the 27B stays `off`; report the numbers | | 1 A |

- **Its own record.** `results.json` of the 27B run (per-call prompt, raw reply, latency, per-shape and per-language confusion) is the evidence; it is never pooled with the Haiku probe and is labelled "local Qwen3.8-27B, checker probe, not a qualification".
- **Time.** About 8 minutes (VLM start plus 60 short calls; unmeasured) is taken from the 30 minutes of slack above, so the 480-minute total is unchanged; if the slack is already spent the step is `not_run` and the flows run with `off`.
- **The switch.** `--fold-check` adds `configs/overlays/vast-fold-check-cross-check.yaml` to the runtime profile of each rendered flow or arm (`edit_fold_check.mode cross_check`, `timeout_seconds` 60.0, below the planner's `request_timeout_seconds`, which the loader enforces); it is off by default, no document of `flow-profiles.json` lists the overlay, and a refused profile fails the render naming the document. The check can only keep more events, so a wrong choice costs reviews and one extra 27B call per flagged job, never a pass.
- **Not built:** a kit step in `configs/vast/l40s-host.json` (it needs a flow entry without listeners and plan-time tests) and any live run of `--route local`: the first use is on the rental, where a setup failure is a failed record, never a pass.

## 11. Store transfer reader (decision 649)

The decision-649 profiles select Claude Haiku 5.5 for index receipts and allocation reads in one named 5,000-call window. The allocation gate verifies the receipts against the profile. Preflight and job admission refuse a missing, unreadable or spent window. Preserve its ledger with the run evidence. [Decision-649 task record](../../tasks/archive/closed-20261231/R3_LMF_TRANSFER_STAMP_TASK.md#turn-3-2026-11-22)

Decision 262 keeps Claude orchestration and its credential on the local machine. Hosted Vast preflight requires explicit disabled cloud policy and checks for foreign credentials before generating service keys or starting listeners.

**AUD-042 (fixed here).** The 649 reader and its window now live only in the local-machine overlay `configs/overlays/demo-8gb-store-reader.yaml`. The hosted overlays `vast-generation.yaml`, `vast-edit.yaml` and `vast-knowledge-service.yaml` carry `policy.allow_cloud: false` and no `claude` block; the consumer reader (`requirement_planner.language_fields.model_text_reader`) is `judge` with `provider_id: local`, role `audit`, which resolves to the L40S VLM through the configured route (no provider is hard-wired). `vast_flow_profile` refuses at render any hosted runtime or knowledge document that loads with `allow_cloud` true, so hosted generation and edit preflight pass with cloud disabled (tests: `test_hosted_preflight_passes_*`, `test_a_hosted_document_that_asks_for_the_cloud_is_refused_at_render`).

**B1 implementation (925).** A standalone knowledge service with a local judge and enabled index declares `knowledge.index.verification_reader_model_id` and explicit `policy.allow_cloud: false`. The renderer supplies the identity from the selected consumer’s `vlm_role_backends.model_text_reader`. Keep the timeout, role, independence, call cap, template and envelope policy identical. Each active client must address the selected listener on the configured scheme, address and port. Render and prelaunch check generation and correction separately, including direct paths and arm overrides. Use an explicit supported IP literal. The current launcher probes IPv4 loopback.

**Operational limit.** This identity checks existing receipts only. It cannot start a reader or create a stamp. A build request refuses before scheduling. An authorized producer must create and stage a genuine matching snapshot. Verify the manifest, snapshot, batch policy and each phrase’s receipt. Old Haiku receipts cannot certify the local reader. See [readiness](../../tasks/R3_L40S_READINESS.md).

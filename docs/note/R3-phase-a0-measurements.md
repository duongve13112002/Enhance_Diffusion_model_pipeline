# R3-PHASE-A0 measurements (measure first)

Purpose: baseline numbers for Phase A (decisions 340-352; R-261, R-262), taken before any behaviour change. Used when planning the Phase A judge, text-reader, planner, 8 GB capacity and embedding work. Task record (commands, mutants, audit): [tasks/R3_PHASE_A0_TASK.md](../../tasks/R3_PHASE_A0_TASK.md). Run evidence lives under ignored `runs/r3-phase-a0/`; scripts are `scripts/r3_a0/` (tests: `tests/unit/test_r3_a0_scripts.py`).

Status words: `verified` = measured here with the stated inputs; `not_run` = not measured, with the reason. A judge or reader result is never user judgement.

Reference long side: 1536 px was used wherever a long-side cap applies (reader inputs, item d reference parameter), as a script parameter (decision 352). The decision-349 reference long-side profile value is not implemented (no schema field at `40699c9d`); the PM queued it for Phase A.

## a. Judge versus user agreement (16 GPU-round images)

| Field | Value |
|---|---|
| Inputs | 16 distinct images (14 FLUX.2 Klein candidates of 7 cases, 2 Gemini), frozen rubric `evaluation-data/r3-a0/rubric-v1.json` sha256 `7e5a0bcb…ad57` (frozen before any judge run) |
| Method | Managed local Qwen3.5-2B GGUF (sha256 `dbcf2842…8ccb`, profile `r3-gen-8gb-e2e.local.yaml`, thinking off, temperature 0), one call per rubric requirement plus one quality call, `max_tokens` 8; first-token parse |
| Result | 112 questions: 86 pass, 26 fail, 0 unsure, 0 unparsed. Intent (all requirements pass): 10/16 pass. Quality question: fail on 16/16. Run `ab-20261015-110631` (judge 64.8 s, peak 2,496 MiB) |
| Agreement | `not_run`: no per-image user labels yet (the earlier blanket "all pass" is not per-image ground truth). Label page: `runs/r3-phase-a0/labels-20261015-083003/index.html` |
| Phase A meaning | The 2B judge cannot be trusted on the quality question as worded: 16/16 "fail" suggests it answers the defect question literally (pass = no defect is inverted for it), or it rejects all images. The user labels decide which. Either way, R-261's 85% agreement gate cannot be shown with this judge until the labels arrive. |

## b. Text-reader accuracy

| Field | Value |
|---|---|
| Inputs | Hand transcription `evaluation-data/r3-a0/ocr-ground-truth-v1.json` sha256 `691e2dd8…f60c8` (frozen before any reader run): 49 images triaged, 22 contain text (21 with certain lines), 35 certain lenient lines, 20 certain strict lines; uncertain lines go to the label page. Reader inputs shrink-only to long side 1536 |
| Method | Line recall per mode (decision 347): lenient ignores diacritics, case, spacing, punctuation; strict exact after NFC |
| Surya 0.17.1 (CPU, `.venv-ocr-surya`) | lenient 19/35 (0.54), strict 13/20 (0.65), 0 errors, 100.5 s total, max 11.4 s/image. `verified` |
| PaddleOCR-VL 1.6 (CPU, transformers path, `.venv-ocr-paddle`, rev `c5630aba`) | lenient 18/35 (0.51), strict 11/20 (0.55), 0 errors, 8,206.8 s total, max 3,326 s/image (pathological long decodes; unrelated CJK output on some images). `verified` |
| Qwen3.5-2B VLM (GPU, managed llama-server) | lenient 16/35 (0.46), strict 9/20 (0.45), 0 errors, 34.4 s for 22 images. `verified` |
| Licences | Surya: code GPL-3.0-or-later, weights modified AI Pubs Open Rail-M; PaddleOCR-VL: Apache-2.0. Use is non-commercial R&D (decision 346) |
| Phase A meaning | No reader reaches half of the certain strict lines; reference-text leak checks (R-261 zero leaks) cannot rely on any single reader here. Surya is the fastest CPU option with the best strict score; PaddleOCR-VL on CPU is too slow for a pipeline step. WebP inputs: see the defect candidate below. |

### Phase A defect candidate: WebP images into the managed llama-server

| Field | Value |
|---|---|
| Request | a+b run 2 (`ab-20261015-104716`), reader stage: `POST <managed llama-server>/v1/chat/completions` (loopback), JSON `{"model", "temperature": 0.0, "max_tokens": 1024, "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/webp;base64,<original file bytes>"}}, {"type": "text", "text": <reader prompt>}]}]}`; inputs `kb-hau-dong-3` (1200x673) and `src-be-trai` (`be_trai.webp`, 1300x1300), both under the 1536 cap, so sent unchanged; Qwen3.5-2B GGUF sha256 `dbcf2842…8ccb` |
| Response | `HTTP Error 400: Bad Request` for both (`reader.jsonl` rows 9 and 22); the other 20 PNG/JPEG requests of the run succeeded. The response body was not recorded (the script's urllib call discards it) |
| Production path | `qwen_client.py:880-889` forwards WebP bytes unchanged and `vlm_gateway.py:74` admits `image/webp`, so a WebP source or reference reaching the managed VLM would likely fail the same way. Reasoned from code, not reproduced on the production path; the 8 GB planner profile sends no source image (`include_source_image: false`), so item c was unaffected |
| Status | Not fixed in A0 (the measurement script converts non-PNG/JPEG to lossless PNG, run 3). Phase A: reproduce on the production path with the body captured, then convert or refuse WebP before the VLM call |

## c. Planner-only run

| Field | Value |
|---|---|
| Inputs | The 70 prompts of `data/requirement_experiment` (`note.txt`, `extra_cases.txt`); edit prompts planned through the correction `RequirementPlanningInvocation` (profile `include_source_image: false`, so the planner sees text only) |
| Method | Production planner service, planner only (no editor, retrieval or enhancement). Local: 8 GB profile, `allow_cloud=False`, concurrency 2. Haiku: a copy of the same profile with a Claude primary planner (repair 0, escalation off), 15 cases stratified over the sections, Claude call ledger read before and after |
| Local Qwen3.5-2B | 67 planned, 3 `not_run` (V.d.1-3: no source image). **Trusted 3/67.** 57 cases `planner_segment_not_atomic`: the whole prompt comes back as one requirement and the repair attempt returns the identical response. Requirements per case: median 1, max 7. 129.7 s wall (II.7 89 s outlier), peak 2,358 MiB, 0 Claude calls. `verified` |
| Haiku 5.5 sample | II.3 II.7 II.11 III.a.3 III.b.3 III.c.3 IV.3 IV.7 IV.11 IV.16 IV.20 IV.24 V.a.3 V.b.3 V.c.3. **Trusted 14/15** (the same 15 locally: 0/15); miss III.c.3: one uncovered segment ("Hình ảnh về"). Requirements per case: median 4, max 13. 6-20 s per case. Ledger `planner/succeeded` 21 -> 36 (exactly 15 calls). `verified` |
| Phase A meaning | The local 2B planner as configured is not a usable primary planner on this set (4.5% trusted); repair adds nothing because it repeats the same answer. A Claude primary planner reaches 93% on a 15-case sample, at one paid call per prompt. Because an untrusted ledger cannot pass automatically, the R-261 8 GB intent bar depends on a planner change or on paid planning. |

## d. 8 GB edit capacity

| Field | Value |
|---|---|
| Inputs | Case III.b.1 (global edit prompt), `generate_image/be_trai.webp` (1300x1300, sha256 `565f456a…0e10`, hashed before and after, never written). Run 1: edge-padded to 1312x1312. Run 2 (PM option A): Lanczos-shrunk to 1120x1120 and edge-padded 208 px left and right to **1536x1120 = 1,720,320 px** (0.06% below 1312²; copy sha256 `127a8b97…daa9`). Ignored profile = local correction profile with one diff, `flux2-klein.source_max_pixels` (1721344 in run 1, 1720320 in run 2). Reference long side 1536 recorded only (route `reference_hard_limit 0`) |
| Method | `scripts/r3_a0/edit_capacity.py`: cold VLM plan -> FLUX through `image_correction flux2-live-qualification` (the editor evidence bound at `40699c9d` is stale, so `editor-serve` cannot start; the qualification runs 4 cold child processes: full-mask, partial-mask, empty-mask edits and a 2-image batch, then reaps each) -> cold VLM reload; 1 s sampling of board VRAM, temperature and host RAM |
| Run 1, 1312x1312 (`d-20261015-111536`) | FLUX `not_run`: the qualification refuses a source whose long side is below the profile's `source_max_side` 1536 (it must exercise the largest admitted geometry, N032); lowering the side cascades into a measured batch binding (GPU re-measurement). No GPU used past the refusal |
| Run 2, 1536x1120 (`d2-20261015-112759`) | **FLUX passed, exit 0.** Per edit, timed around `infer_raw_batch`, which includes the cold model load (`flux2_editor.py:417`; `flux2_smoke.py:1155-1189`): full mask 68.5 s, partial 64.9 s, empty 61.8 s, a 2-image batch 110.8 s (55.4 s per image); stage wall 374.1 s for the 4 cold children (the rest is process start, import and teardown). Peak board VRAM 6,474 MiB (report `peak_gpu_used_mib` 6,506 of 8,151); child peak RSS 3.15 GB, host RAM +3.9 GB at peak; 79 C peak. Unload: report `process_reaped true`, `resource_returned true`, `after_gpu` 0 MiB; board VRAM 0 MiB from 7 s before the stage ended; `production_capability_minted false`. Preservation outside the mask (mean absolute error): partial 2.04, empty 2.12, batch 1.97 / 1.96. Edit result: `runs/r3-phase-a0/d2-20261015-112759/flux/candidate-full.png` (report sha256 `43c3dcce…bd40`). `verified` |
| VLM cold cycle (both runs) | Plan 5.3-6.6 s wall (call 5.0-5.3 s), peak 2,350 MiB, VRAM 0 within about 0.6 s of close; reload 4.3-4.4 s, same peak; host RAM +1.3 to +1.6 GB while loaded. `verified` |
| Phase A meaning | A 1.72 Mpx FLUX.2 Klein edit fits 8 GB with about 1.6 GB headroom and takes about 62-69 s per cold edit including the model load (about 93 s per cold child process end to end); a second image in the same batch adds about 45 s (2 images in 110.8 s against 62-69 s for one). On 8 GB the edit alone exceeds the H200's 1-minute full-flow target (R-261 8 GB latency is reported, not gated). The VLM swaps out in under a second, so model swapping is not the bottleneck. Agent look at the full-mask output (not a user judgement): the boy became anime with a red shirt, but the shoes stayed white although the prompt asks for red shoes; the edge-pad stripes are visible at the sides. |

## e. Gemma versus Qwen embeddings on the knowledge base

| Field | Value |
|---|---|
| Inputs | 16 records (one per `database/<folder>`, `semantic_text_v2` of `infor.txt`), 70 queries (all prompts; 49 with gold, 21 `none`), PM-confirmed keyword map `evaluation-data/r3-a0/kb-keyword-map-v1.json` (`optional` folders removed before scoring) |
| Method | Production backend factories in-process on CPU, float32 (Qwen: instruction on queries; Gemma: prompts by role); cosine ranking; recall@1/3/5 over gold groups, MRR, gold-vs-best-other margin, top score on `none` queries, forbidden folders in the top 5; no threshold fitted. Run `e-20261015-104007` |
| Qwen3-Embedding-0.6B (rev `97b0c614`, 1024 d) | R@1 0.650, R@3 0.861, R@5 0.956, MRR 0.895, mean margin 0.105, 8 negative margins, `none` top max 0.500, forbid hits 2. `verified` |
| EmbeddingGemma 2 (rev `914f7f89`, 768 d) | R@1 0.762, R@3 0.942, R@5 0.976, MRR 0.980, mean margin 0.058, 2 negative margins, `none` top max 0.726, forbid hits 2. `verified` |
| By language (R@1 / MRR, Qwen vs Gemma) | en 0.559/0.767 vs 0.853/0.971; vi 0.698/0.957 vs 0.716/0.982; zh-ja-ko-fr-th 0.70/1.0 both; es: no gold query |
| Match vs no-match by top score (49 gold, 21 `none` queries) | **Neither embedder separates no-match from match by score.** Qwen: gold-query top score min 0.333, mean 0.590; `none` max 0.500, mean 0.379; 10/49 gold queries score at or below the `none` max and 16/21 `none` queries at or above the gold min. Gemma: gold min 0.630, mean 0.738; `none` max 0.726, mean 0.661; 17/49 and 18/21 overlap. Best single threshold, fitted on these same 70 queries (an optimistic upper bound): Qwen 0.478 -> 63/70 correct, Gemma 0.673 -> 60/70, against 49/70 for "always match". Scratch computation over the two run reports (`top_score` per query) |
| Phase A meaning | Gemma ranks better (mostly on English); Qwen's scores spread wider, but the score ranges overlap for both, so an abstention decision cannot rest on a raw cosine threshold: R3-CONCEPT-RETRIEVAL needs a reranker or an explicit abstention check. Both rank a forbidden folder in the top 5 on IV.3 (áo ngũ thân) and IV.4 (khăn đóng). With 16 records this is a ranking signal only, not a calibration. |

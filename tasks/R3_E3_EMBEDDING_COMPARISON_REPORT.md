# R3-E3 Embedding comparison report

Date: 2026-10-08. **Run 6 is measured; no backend/default switch or production threshold is accepted by this report.** Its recorded classes are `gpu_live`, `performance` and `quality_review`. This documentation update reads existing evidence only; it did not run inference, alter the run, or change a profile, index or default.

## Evidence and provenance

Immutable canonical evidence root: `D:/Project_github/Enhance_Diffusion_model_pipeline/runs/r3-e3/20261008T084754.079726Z` (called `R` below). `R/result.json` records `status: measured`, `default_switch: user decision only`, and `text_to_image: not_run: A4 rendered references absent`. Earlier blocked/failed attempts remain historical evidence; their results are not rebound to this run.

`R/source.json` binds source commit `8fcce1783831ffe467a6b498ae1534fa49b045b7`, package file hashes and runner SHA-256 `73cf610a4b493bd74b85176329eac3dd4abc51f4a894b14faf7835c238d3e2c0`. `R/tracked-inputs.json` binds profiles, artifact manifests and input files; `R/evidence-hashes.json` inventories evidence. This report transcribes existing JSON fields without calculating replacement metrics or claiming a fresh hash-verification pass.

`R/manifest.json` records 48 synthetic records, 296 queries, author `gpt-6.1-sol (user-assigned; runtime identity not independently attested)`, generator revision `r3-e3-data-v1`, N059 origin at `2bd53bf155fd5f6c2a58fcc109804f33848432f9`, and dataset SHA-256 `90b5f196af31d7b3936fee33d939c245420c115b6eb50b16a9c0e4456f679695`. The same agent authored the dataset and operated the comparison; labels lack independent review. [Data provenance](../evaluation-data/r3-e3-v1/README.md) documents repetitive keywords, bilingual aliases, ordered held-out objects and concentrated material contradictions. The corpus and simplified record forms do not qualify production knowledge imports or real reference quality.

Recorded child environments use Python 3.12.10 and torch 2.14.0+cu130; Qwen uses transformers 5.17.0 and Gemma 5.19.0. `baseline.json`/`after.json` record NVIDIA GeForce RTX 5070 Laptop GPU, 8151 MiB, driver 616.92. `configuration.json` selects two embedding passes, 2000 bootstrap repetitions, batch size 8, concurrency 2, latency batch sizes 1/8/32, six latency repetitions, and 300.0-second cooldowns. These are run observations/settings, not new deployment defaults.

Variant directory mapping (every subsequent source suffix is relative to its directory under `R`):

| Report label | Directory |
|---|---|
| Qwen current fp16 | `qwen3_embedding-baseline-current-cuda-float16` |
| Qwen candidate fp16 | `qwen3_embedding-baseline-candidate-cuda-float16` |
| Gemma baseline bf16 | `embeddinggemma2-baseline-current-cuda-bfloat16` |
| Gemma titled bf16 | `embeddinggemma2-titled-current-cuda-bfloat16` |
| Gemma reference fp32 | `embeddinggemma2-baseline-current-reference-cuda-float32` |

## Retrieval quality (`quality_review`)

Each row quotes `<form>/summary.json.ranking` over its recorded 192 positive queries. Recall@k and MRR are dense-cosine ranking metrics; canonical JSON and prose are separate forms. All numbers retain the precision recorded in the JSON.

| Variant | Form | Recall@1 | @3 | @5 | @10 | @20 | MRR | nDCG@10 |
|---|---|---|---|---|---|---|---|---|
| Qwen current fp16 | canonical_json_v1 | 0.8385416666666666 | 0.8802083333333334 | 0.9114583333333334 | 0.953125 | 0.9895833333333334 | 0.8703445400965782 | 0.8875889602004104 |
| Qwen current fp16 | prose_v1 | 0.84375 | 0.90625 | 0.9322916666666666 | 0.9739583333333334 | 0.9947916666666666 | 0.8838302153010034 | 0.9040015042988778 |
| Qwen candidate fp16 | canonical_json_v1 | 0.84375 | 0.8697916666666666 | 0.9010416666666666 | 0.9479166666666666 | 0.984375 | 0.8705628435086156 | 0.886017792930221 |
| Qwen candidate fp16 | prose_v1 | 0.8385416666666666 | 0.90625 | 0.9427083333333334 | 0.9791666666666666 | 0.9947916666666666 | 0.8823984941309503 | 0.9045528976860431 |
| Gemma baseline bf16 | canonical_json_v1 | 0.8958333333333334 | 0.9427083333333334 | 0.9479166666666666 | 0.9791666666666666 | 0.9947916666666666 | 0.9225065489456936 | 0.9349367478712055 |
| Gemma baseline bf16 | prose_v1 | 0.9375 | 0.9895833333333334 | 0.9895833333333334 | 0.9895833333333334 | 1.0 | 0.960776458019105 | 0.9676332214657747 |
| Gemma titled bf16 | canonical_json_v1 | 0.890625 | 0.9583333333333334 | 0.9739583333333334 | 0.9791666666666666 | 0.9947916666666666 | 0.9247251446470197 | 0.9372615821920626 |
| Gemma titled bf16 | prose_v1 | 0.9375 | 0.984375 | 0.984375 | 0.9947916666666666 | 1.0 | 0.9610487891737892 | 0.969134090925897 |
| Gemma reference fp32 | canonical_json_v1 | 0.8958333333333334 | 0.9427083333333334 | 0.9479166666666666 | 0.9739583333333334 | 0.9947916666666666 | 0.9224217261326636 | 0.9333428135332312 |
| Gemma reference fp32 | prose_v1 | 0.9375 | 0.984375 | 0.9895833333333334 | 0.9895833333333334 | 1.0 | 0.9603329613095238 | 0.9672721618724069 |

Score separation and calibration quote `<form>/summary.json.separation` (ROC AUC and d-prime) and `.calibration.fit` (N95, P10, gap and threshold). N95/P10 below are calibration-split quantiles, not whole-corpus quantiles. Different cosine scales require their own analysis.

| Variant | Form | N95 | P10 | Gap | Fitted threshold | ROC AUC diagnostic | d-prime | Stable | Confirmation passed |
|---|---|---|---|---|---|---|---|---|---|
| Qwen current fp16 | canonical_json_v1 | 0.5374888463208298 | 0.3951821057665313 | -0.14230674055429854 | 0.5790001042858132 | 0.8473958333333333 | 1.6660328356514138 | false | false |
| Qwen current fp16 | prose_v1 | 0.5370532477751123 | 0.3895418863448659 | -0.1475113614302464 | 0.6085317061654261 | 0.8994140625 | 2.1063484040456286 | false | false |
| Qwen candidate fp16 | canonical_json_v1 | 0.6069876197764614 | 0.4396201761355123 | -0.16736744364094913 | 0.6382306785365727 | 0.816796875 | 1.4911824815189747 | true | false |
| Qwen candidate fp16 | prose_v1 | 0.5704061064486651 | 0.41564999642218464 | -0.15475611002648043 | 0.5882079075782507 | 0.8827473958333333 | 1.9301001757739027 | false | false |
| Gemma baseline bf16 | canonical_json_v1 | 0.6974171379513994 | 0.6829323396905373 | -0.01448479826086202 | 0.7140036576265948 | 0.9490234375 | 2.4941985954166377 | true | false |
| Gemma baseline bf16 | prose_v1 | 0.7153680922669 | 0.7123175594281594 | -0.0030505328387405717 | 0.757090941862372 | 0.9710286458333334 | 3.018141967636318 | false | false |
| Gemma titled bf16 | canonical_json_v1 | 0.6979803126319126 | 0.6846114027889367 | -0.013368909842975896 | 0.7128985368960359 | 0.9561197916666667 | 2.7666813580564384 | true | false |
| Gemma titled bf16 | prose_v1 | 0.7177958825446655 | 0.7214505865266438 | 0.0036547039819783134 | 0.757319542929466 | 0.9754557291666667 | 3.3103092580854816 | false | false |
| Gemma reference fp32 | canonical_json_v1 | 0.6971419045806159 | 0.6828360422584621 | -0.014305862322153806 | 0.7121016638293839 | 0.9495442708333334 | 2.4962919753860526 | true | false |
| Gemma reference fp32 | prose_v1 | 0.714906527780516 | 0.7118632305257353 | -0.003043297254780697 | 0.7586538643704969 | 0.9707682291666667 | 3.021530405408655 | false | false |

Every row records `fit.status: weak_separation` and `confirmation_passed: false`. The listed thresholds are failed evaluation candidates and must not be deployed from this report. Per-category/language slices, near-miss admission before gates, leave-category-out checks, exact FAR/recall bounds, bootstrap stability and empirical fixed-FAR diagnostics remain in the same summaries. High ranking recall does not satisfy conservative all-phrasing object recall or threshold confirmation.

Lexical/fused diagnostics remain separate from the dense comparison: each summary records `fused_recall`, `fused_mrr`, `fused_ndcg10` and `lexical_rescue_count`; `<form>/lexical.json` retains its evidence. Gemma offline MRL analyses are in `<form>/mrl-512.json` and `mrl-256.json`; slicing stored vectors is not another live model variant. The separate verbatim smoke pilot is in each `sanity.json`: current/candidate Qwen, baseline Gemma and the fp32 reference record MRR/recall@1 as 1.0 and all paired-positive checks true; titled Gemma records `not_run: smoke has no titles; see baseline pilot`. The pilot never fits thresholds.

## Paired deltas and precision drift

`R/paired-summary.json` records object-cluster bootstrap **Qwen current fp16 minus Gemma baseline bf16**, using identical queries/forms. The mean below is the stored bootstrap mean, not a newly calculated subtraction of point estimates. Bounds are its recorded p05/p95 interval (configured 0.05/0.95 quantiles), not a 95% interval. Correlated phrasings stay within object clusters; synthetic selection/author bias remains.

| Form | Metric | Recorded mean delta | p05 | p95 | SD |
|---|---|---|---|---|---|
| canonical_json_v1 | recall@1 | -0.05688802083333334 | -0.08854166666666674 | -0.02083333333333337 | 0.021182935014767045 |
| canonical_json_v1 | recall@3 | -0.0619921875 | -0.08854166666666674 | -0.03645833333333326 | 0.017111569771392474 |
| canonical_json_v1 | recall@5 | -0.03597916666666667 | -0.06770833333333326 | -0.00520833333333337 | 0.018057627418520714 |
| canonical_json_v1 | recall@10 | -0.025471354166666668 | -0.05208333333333326 | 0.0 | 0.01482821715629658 |
| canonical_json_v1 | recall@20 | -0.0050416666666666604 | -0.02083333333333337 | 0.01041666666666663 | 0.00897130843299905 |
| canonical_json_v1 | mrr | -0.051777161186673845 | -0.07501564114121324 | -0.028277694535962843 | 0.0145952969511195 |
| canonical_json_v1 | ndcg10 | -0.046893974406465075 | -0.06817254885949857 | -0.025627126434540626 | 0.013226465415337712 |
| prose_v1 | recall@1 | -0.09359375 | -0.125 | -0.0625 | 0.018736323136824367 |
| prose_v1 | recall@3 | -0.0827734375 | -0.109375 | -0.05729166666666663 | 0.016884115135616686 |
| prose_v1 | recall@5 | -0.05678645833333333 | -0.08333333333333337 | -0.03125 | 0.016573298857681946 |
| prose_v1 | recall@10 | -0.01508333333333333 | -0.03645833333333337 | 0.00520833333333337 | 0.013417079121506949 |
| prose_v1 | recall@20 | -0.005119791666666675 | -0.015625 | 0.0 | 0.005128849227754859 |
| prose_v1 | mrr | -0.07666356396638226 | -0.09886870295602905 | -0.05345693506639002 | 0.01389826508087001 |
| prose_v1 | ndcg10 | -0.06325525394234117 | -0.08515690353183307 | -0.04207420868120115 | 0.013170751479406021 |

Recorded recall@1 and MRR deltas favor Gemma baseline on this synthetic set in both forms. They do not select a production backend or prove transfer to a real corpus.

| Form | Stored bf16 vs CUDA fp32 maximum cosine drift |
|---|---|
| canonical_json_v1 | 0.0031739258606944265 |
| prose_v1 | 0.0028856383734821023 |

The drift pairs the baseline Document arm at both precisions. Every variant/form summary records `max_repeat_cosine_drift: 0.0` across the configured passes; this is observed repeat stability for this run, not a universal determinism guarantee. Reference `precision.json`, `child-environment.json` and `result.json` record device cuda, IDs `[CUDA0]`, dtype float32, and `requested_allow_tf32`, `cuda_matmul_allow_tf32`, `cudnn_allow_tf32` all false. Other child environments record observed matmul=false/cuDNN=true with no requested override.

Precision caveat from the [Claude Fix 9 review](R3_E3_FIX9_REVIEW_CLAUDE.md): dtype evidence is selected/configured policy, not a loaded-parameter dtype observation, and the selected SDPA kernel is not recorded. Both disabled TF32 flags do not prove strict IEEE attention kernels. The measured cosine drift therefore compares the recorded CUDA fp32 reference policy, without asserting kernel-level IEEE certification. The [Sol review](R3_E3_FIX9_REVIEW_SOL.md) records the stale historical test-file manifest; no old manifest or run is rewritten here.

## Latency and resources (`performance`, `gpu_live`)

All latency values are seconds, copied from `latency.json.groups.<mode>/<batch>.p50/p95`. Single groups contain 6 caller samples and concurrent groups 12. These are end-to-end HTTP timings with load/queue waits; unload can finish after reply. **Warm steady-state latency is `not_run: queue-drain unload required; no warm pool approved`.** No speedup or throughput ratio is calculated.

| Variant | Mode / batch inputs | p50 seconds | p95 seconds |
|---|---|---|---|
| Qwen current fp16 | single/1 | 2.9225932501722127 | 2.9722138000652194 |
| Qwen current fp16 | single/8 | 2.945786349941045 | 2.993256325018592 |
| Qwen current fp16 | single/32 | 2.9675648000556976 | 3.0845212751301005 |
| Qwen current fp16 | concurrent/1 | 2.8658296500798315 | 2.940570140024647 |
| Qwen current fp16 | concurrent/8 | 2.927480250131339 | 3.0825104549061506 |
| Qwen current fp16 | concurrent/32 | 3.003383600153029 | 3.371761189773679 |
| Qwen candidate fp16 | single/1 | 2.9074466000311077 | 3.0376613249536604 |
| Qwen candidate fp16 | single/8 | 3.0211068498902023 | 3.103484250139445 |
| Qwen candidate fp16 | single/32 | 3.0446440000087023 | 3.167871824814938 |
| Qwen candidate fp16 | concurrent/1 | 2.9820311502553523 | 3.077907014777884 |
| Qwen candidate fp16 | concurrent/8 | 3.0324687000829726 | 3.3741095201577993 |
| Qwen candidate fp16 | concurrent/32 | 3.139707800000906 | 3.6437304152408614 |
| Gemma baseline bf16 | single/1 | 4.563964750152081 | 4.766571925138123 |
| Gemma baseline bf16 | single/8 | 4.61550235026516 | 4.737297800369561 |
| Gemma baseline bf16 | single/32 | 4.488750550197437 | 4.8017929253401235 |
| Gemma baseline bf16 | concurrent/1 | 4.535869300132617 | 4.714555489970371 |
| Gemma baseline bf16 | concurrent/8 | 4.221607899991795 | 4.257916930015199 |
| Gemma baseline bf16 | concurrent/32 | 4.3778639999218285 | 4.593767540063709 |
| Gemma titled bf16 | single/1 | 4.114212649874389 | 4.2507657499518245 |
| Gemma titled bf16 | single/8 | 4.138696149922907 | 4.268338575027883 |
| Gemma titled bf16 | single/32 | 4.412301850039512 | 4.5558156000915915 |
| Gemma titled bf16 | concurrent/1 | 4.083819300169125 | 4.1809466648846865 |
| Gemma titled bf16 | concurrent/8 | 4.24298799992539 | 4.298059399798513 |
| Gemma titled bf16 | concurrent/32 | 4.445505199953914 | 4.66025462008547 |
| Gemma reference fp32 | single/1 | 4.4708547501359135 | 4.7755222748965025 |
| Gemma reference fp32 | single/8 | 4.672947349958122 | 5.43364932492841 |
| Gemma reference fp32 | single/32 | 6.3363548999186605 | 6.955872150021605 |
| Gemma reference fp32 | concurrent/1 | 4.413257349980995 | 4.517503255046904 |
| Gemma reference fp32 | concurrent/8 | 6.270169750088826 | 10.950657764822244 |
| Gemma reference fp32 | concurrent/32 | 5.648313399869949 | 5.959001710102894 |

Startup values quote `startup.json`; the first embedding includes lazy model startup and request processing, so it is not isolated cold-load time. Memory quotes `allocator-peaks.json` and `cleanup.json.sampled_peak_mib.0`. Allocator bytes and sampled whole-board MiB are different measurements; board sampling can miss short transients.

| Variant | HTTP ready seconds | First embedding request seconds | Total first embedding seconds | Peak allocated bytes | Peak reserved bytes | Sampled board peak MiB |
|---|---|---|---|---|---|---|
| Qwen current fp16 | 5.149885900318623 | 8.222184599842876 | 13.372089100070298 | 1441446912 | 1468006400 | 1554 |
| Qwen candidate fp16 | 5.625407400075346 | 10.330941699910909 | 15.956364300101995 | 1446829056 | 1495269376 | 1580 |
| Gemma baseline bf16 | 6.716401499696076 | 30.041961900424212 | 36.758376699872315 | 1059118080 | 1151336448 | 1252 |
| Gemma titled bf16 | 5.148079399950802 | 9.908273400273174 | 15.056364299729466 | 1059118080 | 1151336448 | 1252 |
| Gemma reference fp32 | 5.10791189968586 | 10.479817099869251 | 15.587744599673897 | 1966717952 | 1975517184 | 2038 |

Closure is recorded for every variant in `cleanup.json`: `exit_code: 0`, `forced: false`, `descendants_remaining: 0`, `processes_closed: true`, `port_free: true`, `vram_returned: true`, and `sampler_errors: []`. Each `baseline.json` and `after.json` records board used MiB 0 and an empty compute-process listing. Each `child-lifecycle.json` records closed=true, active requests/queue depth/worker count 0, cleanup_error_code=null, rejected=0, and max_observed_batch_requests=2 / max_observed_batch_inputs=32. This is measured micro-batching and closure on the named GPU/run, not Linux/H200/multi-GPU or cancellation qualification. RAM return is not certified by these board/allocator fields.

The run retains cooldown start/end files for ordinals 1 through 4, with `configuration.json.cooldown_seconds: 300.0`; the reference is the final CUDA variant. No measured results are rebound to later source changes.

## Research evidence and configuration audit

| Source / version | Read form | Finding | Evidence class |
|---|---|---|---|
| Run 6 JSON at the named immutable root, source commit recorded above | Raw primary run fields | Measured quality, latency, resources, precision policy and closure; failed confirmation and absent images | gpu_live / performance / quality_review |
| Frozen data README/manifest, r3-e3-data-v1; N060 original research | Raw project records | Synthetic provenance, same-agent bias, documented method and limits | Source/provenance review |
| Fix 9 Sol and Claude reviews, reviewed delta 00eb3c5..7bf7d52 | Full raw reports | CPU/source PASS; precision and historical test-manifest limitations retained | CPU/source review; not live evidence |

Configuration impact: **none introduced**. Documentation transcribes immutable observations and existing explicit reference fields; it changes no runtime, schema, example/profile or default. Root-owned Fix 10 handoff carries the runtime audit and regression/mutation results.

| Existing path / value documented | Validation authority | Example / immutable source | Override or failure evidence | Literal class |
|---|---|---|---|---|
| reference.enabled | Required StrictBool in ComparisonConfig | E3 example; run configuration enabled=true | Fix 9 reviews: disabled schedule/strict refusal tests | configurable |
| reference.device | Required cuda/cpu enum | E3 example; run configuration cuda | Fix 9 reviews: CPU overlay, alias refusal | configurable |
| reference.dtype | Required float32/bfloat16 enum | E3 example; run configuration float32 | Fix 9 reviews: bf16 override, float16 refusal | configurable |
| reference.allow_tf32 | Required StrictBool | E3 example; run configuration false | Fix 9 reviews: true override and strict/child policy tests; test gaps triaged in Fix 10 | configurable |
| Run identities, hashes and measured numeric fields | Immutable existing run; no defaults inferred | Named source, input, summary and resource files | Documentation field transcription; no runtime tests in this slice | artifact-bound |

## Remaining limits and decision

**Text-to-image is not_run because A4 rendered labelled references are absent.** No image metric or Qwen image baseline is invented. Independent label review, real-corpus transfer, sentence-transformers parity, exact loaded tensor/kernel precision, warm-pool performance, CPU reference inference, Linux/CI live execution, H200 and multi-GPU performance are not qualified by this report.

Keep the shipped Qwen default pending the user's decision. The measured synthetic ranking preference can inform that decision, but failed threshold confirmation and author bias remain material limits. No default switch, provider call, install, model/GPU execution, commit or push was performed by this documentation task. PM owns Fix 10 test acceptance and Git delivery.

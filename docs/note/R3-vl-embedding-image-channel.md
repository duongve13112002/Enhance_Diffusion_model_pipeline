# R3 Qwen3-VL-Embedding family and the prompt-to-reference-image channel

Task T-VL-EMBED (decision 558; R-261, R-236, R-262, R-055, R-219, R-250, R-254). Verification status: code and CPU tests; the parity check, both embedding arms and the evaluation ran on the 8 GB GPU on 2026-11-04 (23:01-23:07, results below, run `runs/retrieval-eval/vl-embed/20261104-vl-embed-1`). No committed default changed.

## What exists

- **Family `qwen3_vl_embedding`**: `Qwen/Qwen3-VL-Embedding-2B` at revision `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda` (manifest `configs/artifacts/qwen3-vl-embedding-2b-9f2f….json`, 17 files, 4.27 GB, hashes checked against the Hub API). Role-aware: the query role uses the configured instruction, document and image use "Represent the user's input."; system-instruction chat template, last-token pool, Matryoshka slice 64..2048 and float32 L2. Plain transformers (`Qwen3VLModel`, `AutoProcessor`); the image role needs `mm_token_type_ids`. Served by `embed-serve` (`configs/services/embedding-qwen3-vl.example.yaml`).
- **Wire**: vLLM-style `messages` with one `data:` image part per conversation; the response must echo `X-Image-Correction-Input-Kind: image-v1` and the identity header. The client (`embed_images`) posts through the transport's own hardened httpx client; one attempt, no SDK retry.
- **Image channel** (`knowledge.image_channel`, `null` = off): at index build every approved asset whose rights class permits `image_index` is embedded once (records of one asset share the vector); vectors live inside the snapshot records, bound by `image_channel_sha256` (embedding identity, visual-token bound, sorted record/asset pairs). A restart recomputes the digest and refuses a mismatch (rebuild, never convert). At query time `apply_image_channel` merges the text order and the top-k image hits by weighted reciprocal-rank fusion; an image-only hit enters the pool only above `min_cosine`. Rights, the concept allowlist, blob checks and the VLM reference verifier (attestation, decision 537) are unchanged.
- **Rights**: `RightsClassUse.IMAGE_INDEX`; an unclassed licence permits every use, a `rights-class:<name>` licence only what the profile map lists; the committed maps grant it nowhere.
- **Committed text-retrieval default (decision 560)**: `dev`, `linux-h200`, both `r3-gen-8gb` evaluation profiles and `external-knowledge.example` bind `qwen3_vl_embedding` / `Qwen/Qwen3-VL-Embedding-2B`, 1024 wide, text only, `image_channel: null` (off) in all 13 knowledge profiles; the loopback service is `embedding-qwen3-vl.example.yaml` on port 8099 (8095 is the Surya OCR port). An index built under the old 0.6B identity is refused (`embedding_identity_mismatch`), not reused. Left on 0.6B pending a PM decision: the seven in-process `managed_local` profiles (that runtime serves only `qwen3_embedding`), the services example set (`knowledge.example` + `embedding.example` + B3; the live and cluster smokes support only `qwen3_embedding`) and the Vast host plan (its derived profile pins the client back to the served 0.6B service, `vast_host.pin_vast_embedding_identity`). `configs/overlays/image-channel.example.yaml` carries the unmeasured image-channel proposals; `image_index` is granted only there.

## Deviations and limits (for the PM)

- `knowledge.image_channel` is a **required** key (S23, decisions 315/457; PM ruling after the code-steps report): every committed profile states `image_channel: null` explicitly (null = off), a profile without the key is refused at load, and the dump keeps the explicit null. This moved the profile and resolved-stack digest pins; each is refreshed and listed in `tasks/R3_VL_EMBED_TASK.md`, and the older "previous" pin tables are rebuilt without that one leaf.
- An external provider cannot declare the image modality in `knowledge.embedding`, so the image bounds live in `image_channel`; `image_max_soft_tokens` must equal the served value (the run identity does not echo it) and is bound into the index digest.
- The in-process managed runtime has no image support; the channel needs an external, server-owned, image-capable service.
- Shared embedding modules changed, so the live-smoke and FLUX hash scopes moved (four `IMPLEMENTATION_FILES` lists gained the new modules; one depth-inventory row); the requalification belongs to the PM.

## Evaluation

`scripts/retrieval_eval/vl_embed_queries.py` (378 agent-authored queries: 27 concepts x 14; 189 code-mixed over 26 `mix_family` tags; not native-reviewed) and `vl_embed_eval.py` (`freeze`, `embed --arm a0|a1`, `evaluate`). The freeze writes corpus, queries, concept split, protocol and spec read-only and hashed (`freeze.json`) before any vector. Arms: A0 0.6B dense, A1 VL dense (2048 and 1024), A2 VL text-to-image, A3 weighted-RRF of A1+A2 with the grid fitted on fit concepts only. Metrics are Recall@1/@5/MRR (asset and concept level) with Clopper-Pearson bounds and `n` beside every rate, per language, per mix family, accented and unaccented Vietnamese, plus latency and VRAM. The frozen adopt rule (VL-2B must be >= the 0.6B baseline on R@1 and R@5 overall and in Vietnamese; A3 >= max(A0, A1) without more wrong top-1) is a verdict only and flips no profile. The dense component is evaluated alone; the FTS5 lexical channel is model-independent and left out of every arm.

## Results (confirm split, 252 queries; labels agent-authored, not native-reviewed)

Dense component only, one run, no repeat. R@1 / R@5; "mixed" = 126 code-mixed queries.

| Arm | Overall | Vietnamese (54) | vi accented (36) | vi unaccented (18) | Mixed (126) |
|---|---|---|---|---|---|
| A0 0.6B (1024) | 0.905 / 0.940 | 0.759 / 0.833 | 0.917 / 0.972 | 0.444 / 0.556 | 0.976 / 0.984 |
| A1 VL-2B 2048 | 0.972 / 0.992 | 0.907 / 0.963 | 0.972 / 1.000 | 0.778 / 0.889 | 1.000 / 1.000 |
| A1 VL-2B 1024 | 0.964 / 0.984 | 0.889 / 0.944 | 0.944 / 1.000 | 0.778 / 0.833 | 1.000 / 1.000 |
| A2 text to image 2048 | 0.810 / 0.988 | 0.704 / 0.963 | 0.833 / 1.000 | 0.444 / 0.889 | 0.833 / 0.992 |
| A3 RRF 2048 | 0.964 / 1.000 | 0.889 / 1.000 | 0.972 / 1.000 | 0.722 / 1.000 | 0.992 / 1.000 |
| A3 RRF 1024 | 0.964 / 1.000 | 0.907 / 1.000 | 0.972 / 1.000 | 0.778 / 1.000 | 0.992 / 1.000 |

- `mix_family` groups (confirm, 26 groups, `n` in `report.md`): A1 reaches 1.000 / 1.000 in all of them; A0 misses only `ko+vi` (n=11, 0.818 / 0.818) and `id+vi` (n=10, 0.900 / 1.000); A2 is weaker in most (e.g. `en+th` n=10 0.700, `ja+vi` n=6 0.500); A3 misses only `en+ko+vi` (n=3, 0.667 R@1).
- Latency (query, p50 / p95): 0.034 / 0.064 s for both models; VL-2B image embedding p50 0.47 s, p95 0.58 s (first call 13.4 s, warm-up); load 7.4 s (0.6B) and 13.2 s (VL-2B). Peak VRAM allocated / reserved: 2.53 / 2.74 GB (0.6B), 5.94 / 6.35 GB (VL-2B).
- Frozen adopt rule: `a1_2048` and `a1_1024` pass all four checks (overall, Vietnamese, accented, unaccented) with no language worse than the margin, so VL-2B is a text-default candidate. The image channel is a default-on candidate at 1024 (`a3_1024`; wrong top-1 0.036) and not at 2048 (`a3_2048` is below A1 2048 on overall and Vietnamese R@1). A verdict only: no profile was changed.
- Parity (service backend vs. the card's `Qwen3VLEmbedder`, 5 text + 5 image): text cosine 0.999999 for all five; images 0.9983 to 0.99999 (4 of 5 below the 0.999 gate, `parity.json`). Cause, measured on CPU: the processor grids are identical and the pixel tensors differ by at most one 8-bit level (0.0078) wherever the image is resized (PIL resize before `do_resize=False` on the card side, the processor's own resize in the service) and by exactly 0 for the image that needs no resize. The card script ran with a local stand-in for `qwen_vl_utils` (not installed, not installed here), so this is a rounding explanation, not a pass of the 0.999 gate as written.
- Labels are agent-authored and the corpus is small (27 concepts, 70 assets); cells with small `n` are not evidence. The 1024 vs 2048 differences are 2 or fewer queries.

## Commands

`python -B -I .tmp/<task>/run_eval.py freeze --data-root <canonical>/data/knowledge --out-dir runs/retrieval-eval/vl-embed/<run_id> --rights-class-uses <json> --seed N --fit-concepts N`, then the parity check, `embed --arm a0 --profile <configs/...yaml> --root <root> --data-root <canonical>/data/knowledge --chunk-texts 64 --cool-down-seconds 2`, the same for `--arm a1` (one model at a time, teardown between), `evaluate --run-dir <run>`. The profile must sit in the root's `configs/` and the root must hold the manifest and the weights; the two profiles used are kept in the run's `profiles/` (hashes in `vectors/*.json`).

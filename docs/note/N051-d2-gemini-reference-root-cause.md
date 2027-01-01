# N051 D2 Gemini reference-evidence live failure: root-cause analysis

Status: research complete, read-only. Created 2026-10-02 by a delegated researcher (Claude Sonnet 5.5). No provider call, no live runner, no `.secrets/` access, nothing under `runs/` modified, nothing committed.

## Question and purpose

The D2 live matrix (`runs/d2-reference/matrix`, ledger 0 to 1, `passed=false`) failed at its first (baseline) call. The PM's working conclusion was "provider ordering failure, because the adapter labels every image". This note tests that conclusion, separates documented fact from inspection, observation and hypothesis, and recommends what to do with the 5 remaining budgeted calls. Used by: `tasks/archive/closed-20261231/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md`, `tasks/STATUS.md` (D2 live), the Gemini `reference_support` capability decision.

## Sources and evidence

| ID | Source | Type | Accessed |
|---|---|---|---|
| S1 | `runs/d2-reference/matrix/gemini-reference-influence.json` (schema 5, model `gemini-3.1-flash-lite-image`, SDK `google-genai-2.23.0`, nonce `af46f3f7...`) | live report | 2026-10-02 |
| S2 | `runs/d2-reference/matrix/candidate-baseline.jpg`, `source.png`, `baseline-reference-{1..4}.png` | live/fixture images, pixels read with Pillow | 2026-10-02 |
| S3 | `src/image_correction/gemini_editor.py` lines 292-420 (`edit`), 502-545 (`_input_blocks`) | code inspection | 2026-10-02 |
| S4 | `src/image_correction/gemini_reference_smoke.py` lines 785-928 (`_fixture_image`, `_case_colors`, `build_reference_matrix`), 930-965 (`slot_color_fractions`) | code inspection | 2026-10-02 |
| S5 | `src/image_correction/edit_compiler.py` (`EDIT_INSTRUCTION_V06`, `_render_references`) | code inspection | 2026-10-02 |
| S6 | https://ai.google.dev/gemini-api/docs/image-generation | official docs, fetched through a summarizing tool (not raw) | 2026-10-02 |
| S7 | https://deepmind.google/models/model-cards/gemini-3-1-flash-lite-image/ | official model card, summarized fetch | 2026-10-02 |
| S8 | https://ai.google.dev/gemini-api/docs/models | official docs, summarized fetch | 2026-10-02 |

Web content came through a summarizing fetch, so quotes are as reported by that tool and not byte-verified against raw HTML.

## Findings

### 1. What was actually sent (code inspection plus offline reconstruction)

I rebuilt the baseline request offline with the report's nonce (`build_reference_matrix` then `compile_edit_instruction` then `_input_blocks`; no network, no ledger). The recomputed `request_sha256` (`4347dfb7...`) and instruction sha256 (`e16b37a7...`) equal the report values, so the reconstruction is the request that was sent.

- Nine input blocks to `client.aio.interactions.create`, in this order: text label, source image, then for each of references 1 to 4 a text label followed by its image, then one final text block (`EDIT INSTRUCTION V06`, about 4 KB).
- Every image is an inline `image/png`, 256x256 solid swatch (reference PNGs about 1 KB; source is gray 128 with 4 px black dividers). No downscale, no ceiling drop: all four references were sent. The configured ceiling is 4 and the matrix capability sets `max_reference_images=4`. Total images 5.
- Labels: `IMAGE ROLE: REFERENCE:reference-N. Use this swatch's color only in the <position> quadrant. Applies only to requirements requirement-N and edits edit-N.` The final instruction repeats the mapping in three further places (requirements, edits, reference roles) using the strings "reference N" and "REFERENCE:reference-N".
- Request options: `response_format` image, `image_size` "1K", `image/jpeg`; `generation_config thinking_level="minimal"`; `store=False`. The candidate is therefore 1024x1024 (verified), the source was 256x256.
- Notable property: the labels are by name ("reference-2"), not by ordinal position, and there are no pixel/coordinate cues beyond the words "top-right" etc.

The PM statement "the adapter labels every image" is correct and supported. The inference "so it is an ordering failure" does not follow (see 3).

### 2. What Google documents (documented facts)

- Gemini 3.1 Flash-Lite Image accepts "Up to 14 images of objects with high-fidelity" (S6). So 4 references are inside the documented maximum. No ordering/labelling guidance was found on that page (S6, summarized); none is documented for this model.
- Model ID `gemini-3.1-flash-lite-image` is listed as Stable (S8); no per-image input limit on that page.
- The model card lists "Occasional confusion around spatial localisation (e.g. left/right etc.)" (S7). It also lists "partial instruction following" for masked editing, and an evaluation row "Multi Input (up to 5)" (S7). The meaning of that row is unconfirmed; the request used 5 images (source plus 4), which would sit exactly at that figure.
- The "works best with up to 3 images" guidance applies to the older Gemini 2.5 Flash Image, not to this model (not confirmed again in this fetch; unconfirmed here).

### 3. Does the output discriminate between the hypotheses? (observation)

Measured, by pixel mean of the central region of each quadrant of `candidate-baseline.jpg` (1024x1024):

| Quadrant | Required reference colour (nonce-derived) | Observed mean RGB | Observed matches |
|---|---|---|---|
| top-left | ref 1 dark (25,25,25) | (28,28,28) | ref 1 (correct) |
| top-right | ref 2 yellow (230,230,25) | (125,125,125) | unchanged source gray |
| bottom-left | ref 3 green (25,230,25) | (229,226,37) | ref 2 yellow |
| bottom-right | ref 4 white (230,230,230) | (34,216,37) | ref 3 green |

Reference file colours match the report palette (checked), and the slot-N intervention files change only slot N, so the fixture and palette/nonce handling are sound. Report `expected_fractions=[1,0,0,0]` and `counterfactual_fractions=[0,0,0,0]` agree with these pixels (no intervention colour appears anywhere).

Pattern: ref 1 correct; ref 2 and ref 3 both appear, in order, but one quadrant late (bottom row instead of top-right and bottom-left); the top-right is left untouched; ref 4 is absent. That is a left-to-right/top-to-bottom shift with one hole, not a random permutation and not a global "ignore references" failure.

Hypothesis assessment:

- (a) provider ignores or reorders images beyond a count. Not supported as stated. All four were sent and three of four colours were used, so no outright drop of ref 2 or 3. A silent drop of ref 4 alone (3-reference effective limit) is compatible but unproven, and would not explain the displaced placements.
- (b) labels not bound to images. Weakly supported at most. The colours came out in reference order, which is what image-to-reference binding would produce; the failure is in colour-to-quadrant placement, not in identifying which swatch is which. Cannot be excluded from one sample.
- (c) the task exceeds the model's instruction following. Supported by the pattern: a spatial-assignment task with four same-size solid swatches on a 256 px source, which the model re-rendered at 1024 px at minimal thinking. The model card documents left/right spatial confusion (S7). The failure is consistent with it, but a consistent document does not prove cause.
- (d) adapter or fixture bug (off-by-one quadrant mapping, palette mismatch). Not supported: `_POSITIONS` maps index 0..3 to TL, TR, BL, BR; the metric reads quadrant `index` with `x=index%2`, `y=index//2` (TL, TR, BL, BR), matching the labels; reconstructed request hashes match; reference bytes match the report palette. A mapping bug would also produce zero-sum errors in the verifier, not a visibly shifted candidate. The verifier, however, is correct only if the labels' meaning matches the model's reading of "bottom-left".
- (e) other: possible that "reference N" naming plus a swatch that carries no spatial cue gives the model nothing to align on. Not testable offline.

### 4. Root cause

The PM's "provider ordering failure because labels are explicit" is not verified. The observed result is a spatial-assignment failure (colours placed in the wrong quadrants, one quadrant skipped, one colour omitted) by the provider, not a missing label, not an adapter off-by-one, not a dropped reference. Most probable cause: Gemini 3.1 Flash-Lite Image does not reliably carry out four-way quadrant-to-reference assignment in one call (hypothesis c, aided by the documented left/right confusion), with a possible additional cap on useful image count (hypothesis a for ref 4).

Confidence: medium that the adapter and fixture are not at fault (high on the request content, since hashes reproduce); low to medium that the cause is the model's spatial/instruction-following limit rather than an image-count cap. A single call cannot separate "model cannot map 4 slots" from "model cannot use the fourth image".

Unproven: whether any smaller count (2 or 3) works; whether interleaved labels versus a single listing matters; whether `thinking_level="high"` changes the outcome; run-to-run variance (n=1, no repeat).

### 5. Effect on the capability decision

Fail-closed evidence is correct: `exercised_reference_count=0`, Gemini gains no qualified multi-reference capability. The documented limit (14) must not be advertised from docs; the D2 evidence is required.

## Decision impact and tradeoffs (recommendation for the remaining 5 calls)

Decision status (2026-10-02, user decision 114 item 5): option B is selected as a separate
diagonal two-reference baseline followed only by the pre-registered slot-2 intervention,
with at most two additional calls. The CPU revision uses fixture
`gemini-reference-diagonal-two-v1`, metric `rgb-diagonal-gray-fraction-v1` and report
schema 6. This experiment never qualifies a route (`qualifies_route: false`), even if it
passes; Gemini remains at zero advertised references. Independent review and PM live
execution remain pending. Do not repeat the four-reference baseline. See
[the experiment runbook](../editors.md#d2-diagonal-two-experiment-decision-114) and
[the implementation handoff](../../tasks/archive/closed-20261231/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md#attempt-1-two-reference-experiment).

The following options were recorded before decision 114. None is an automatic retry. At research time the matrix runner could not spend them as written: it refused a matrix restart and allowed only one diagnostic after a completed five-call matrix. The selected option now has a separate CPU revision awaiting review; the historical report remains bound to `gemini-reference-slot-interventions-v4`.

| Option | What it tests | Needed change | Information per call |
|---|---|---|---|
| A. Stop; keep multi-reference unqualified | nothing | none | none; zero cost, remains honest |
| B. 2-reference baseline (TL and BR, diagonal) then per-slot interventions | whether the model can bind references at all when spatial confusion is minimized | fixture and options change (slot count 4 to 2), new report schema or fixture revision | high: distinguishes "cannot map spatially" from "cannot bind references" |
| C. 3-reference baseline | tests the "3 images" guess, and exposes whether the cap is at the third reference | same as B | medium; both hypotheses (a) and (c) still confounded |
| D. same 4-reference call, interleaved text rewritten to give ordinals ("image 3 of 4") or a position-first label | whether the label wording is the factor | adapter label change touches evidence-hashed shared code | low to medium; the labels already name the reference and the quadrant three times |
| E. `thinking_level="high"` | whether reasoning budget fixes it | config only, but changes a qualified setting | medium, but changes cost and the configuration under test |

My recommendation: Option A unless the user wants a Gemini multi-reference capability for the R2 scope. If that capability is wanted, take option B as a single, new, separately specified experiment with at most 2 calls (baseline plus one intervention), then stop. If B passes, a follow-up with 3 references; do not go back to four without cause. Do not spend the reserve diagnostic on the same four-reference baseline: it cannot add a new fact beyond variance.

Considerations that apply to any option: each call is non-renewable and costs real budget; a single pass is easy to explain by luck, and a single failure is easy to explain by variance, so one call per condition is a weak signal. Do not label any follow-up as D2 qualification unless it is the documented, pre-registered matrix.

## Validation still required

- Cloud live (separate approval): any new Gemini call. All not_run here.
- Raw doc confirmation: re-fetch the three Google pages as raw HTML (the summarizing fetch may misstate), and confirm the "Multi Input (up to 5)" row and the Gemini 2.5 Flash Image "up to 3" statement.
- The SDK serialization of `input` blocks (`google/genai` 2.23.0) was not inspected; the report records the call, and the request content was reconstructed from project code, not captured on the wire.
- Visual review in the report is `not_run`; the pixel means here are my own agent observation, not part of the evidence.

## Index update

Row added to `docs/note/README.md` as N051.

# N058: How each editor is documented to be prompted with and without reference images

- **ID:** N058. **Owner:** delegated researcher (Claude Sonnet 5.5), R3 auto-retrieval branch `r3-auto-retrieval-20261006`. **Created:** 2026-10-06 (all sources accessed that day).
- **Status:** research complete; documentation and source inspection only. No model call, no live run, no code change, no `.secrets/` access. Every behavioural claim about our own services is `not_run`.
- **Evidence classes used:** `documented` (official docs or model card read raw), `source-verified` (library source read, file plus commit or tag), `repo-inspection` (this repository's code), `community` (third-party report or summary-fetch, not authoritative), `assumption` (my inference, to be tested).

## Question and purpose

The next feature retrieves reference images automatically from a curated knowledge base (per object or keyword, embedding plus threshold, top-k per keyword, a total cap within the editor's reference limit), sends them to the editor, and writes an edit prompt that names which input image shows which object. This note records, per editor, the officially documented or source-verified way to prompt (a) without a reference and (b) with references, and contrasts that with what our code sends today. It feeds the R3 prompt-composition adapter (one template per editor) and the retrieval-cap logic.

## Sources and evidence

Versions looked at:

- diffusers installed in the canonical `.venv`: `0.41.0.dev0`, commit `e0118ade2f60234c41bacf40330a7e2f61108849` (`direct_url.json`). Files: `pipelines/qwenimage21/pipeline_qwenimage21.py`, `pipelines/qwenimage/pipeline_qwenimage_edit_plus.py`, `pipelines/flux2/pipeline_flux2.py`, `pipelines/flux2/pipeline_flux2_klein.py`, `pipelines/flux2/system_messages.py`.
- diffusers `main`, raw files fetched 2026-10-06 (remote HEAD observed immediately after: `bc5e3bd9c55412cb74b6ac5e4c690fc7030461aa`): `pipeline_qwenimage_edit_plus.py`, `pipeline_flux2.py`, `pipeline_flux2_klein.py`, `pipeline_stable_diffusion_xl_inpaint.py`, `docs/source/en/using-diffusers/inpaint.md`.
- Model cards read raw from `huggingface.co/.../raw/main/README.md`: `Qwen/Qwen-Image-2.1`, `Qwen/Qwen-Image-2.1-PE-I2I` (plus its `system_prompt.txt`), `Qwen/Qwen-Image-Edit-2509`, `Qwen/Qwen-Image-Edit-2511`, `diffusers/stable-diffusion-xl-1.0-inpainting-0.1`. The FLUX.2 [dev] and [klein] 9B cards returned HTTP 401 (gated), so they were not read; BFL docs are used instead.
- Raw markdown of vendor docs (`.md` suffix of the doc URL): BFL `docs.bfl.ai` pages `guides/prompting_guide_flux2`, `flux_2/flux2_image_editing`, `flux_2/flux2_overview`, `guides/prompting_editing_multi_reference` (also served as `docs.bfl.ml`), `guides/prompting_editing_single_reference`; Google `ai.google.dev/gemini-api/docs/image-generation.md.txt`; Qwen `github.com/QwenLM/Qwen-Image-2.1` README, ComfyUI `Comfy-Org/docs` page `tutorials/image/qwen/qwen-image-2-1.mdx`; SGLang `docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1.md`.
- Summary-fetch or search-snippet only (paraphrase risk, labelled `community` or `summary` below): deAPI and fal.ai FLUX.2 Klein prompt guides, thinkdiffusion/runcomfy Qwen 2509 pages, an arXiv benchmark snippet (I2I-Bench, 2512.04660), the BFL web search snippet. The raw Qwen and BFL pages supersede these where they overlap.
- Repository files read: `src/image_correction/flux_reference_prompt.py`, `openai_images_editor.py` (lines 1020-1170), `edit_compiler.py`, `gemini_editor.py` (lines 500-545), `qwen21_editor.py` (lines 455-500), `local_editor.py` (`sdxl_native_prompt`), `qwen21_qualification.py` and `flux2_private_http.py` (grep only: neither contains prompt wording about image ordinals), `gemini_reference_smoke.py` (grep only), `prompts/README.md`, `prompts/editor/edit-instruction.md`, `configs/dev.yaml`, and notes N051 and N052.

## Findings

### 1. Per-editor summary

| Editor | Index convention in the prompt | Which input is the edited image | Max references | Evidence |
|---|---|---|---|---|
| Qwen-Image-2.1 (Diffusers `QwenImage21Pipeline`) | `<image1>`, `<image2>`, ... (angle-bracket tags, no space). The pipeline itself injects these tags as literal text before each vision block. The SGLang cookbook demo prompt uses "Picture 1" and "Picture 2" instead. | `<image1>` is the edited image: ComfyUI doc says "`image_1` is the image being edited"; the Qwen PE-I2I system prompt asks for the canvas image to be named. The pipeline takes the output size from `image[-1]` when no width and height are passed. | 10 (model card, GitHub README). Our dev route is capped at 2 by VRAM (N052). | documented, source-verified |
| Qwen-Image-Edit-2509 / 2511 (`QwenImageEditPlusPipeline`) | The pipeline injects `Picture 1: `, `Picture 2: ` before each vision block. Model cards give no prompt-wording rule; the only card example never names an image. Third-party guides write "Image 1/2/3". | Not defined by the cards. A third-party page says image 2 is the canvas in its demo, which is a workflow choice, not a rule. | "Optimal performance is currently achieved with 1 to 3 input images" (2509 card). 2511 card states no number. | documented (cards), source-verified (template), community (wording) |
| FLUX.2 [dev], [klein], [pro] (Diffusers `Flux2Pipeline`, `Flux2KleinPipeline`; BFL API) | "image 1", "image 2" by position (BFL multi-reference guide: "'Image 1' is the first entry in `images`"). Other BFL prose also says "the first image". The pipelines have no text index at all: order is encoded positionally as a per-image time offset. | Image 1 is the base: BFL says "Put the base image first"; with auto aspect ratio the output follows image 1. In the Diffusers pipelines the first image sets the default output size. | BFL overview: [klein] up to 4, [pro]/[flex]/[max] up to 8 via API and 10 in the playground, [dev] recommended max 6. Community guides say the Klein image-to-image endpoint accepts 3. No pipeline-side cap. | documented, source-verified, community (the 3) |
| Gemini image models (`gemini-2.5-flash-image`, `gemini-3-pro-image`, `gemini-3.1-flash-image`, `gemini-3.1-flash-lite-image`) | Ordinal words and "image N" in templates: "[element from image 1]", "the first image", "the second image". No label or ordering syntax is specified. | The first image in the prompt's examples; the docs do not define an edited-image slot. | 2.5 Flash Image: "works best with up to 3 images". 3 Pro Image: 5 with high fidelity, 14 total (6 objects, 5 characters, 3 style). 3.1 Flash Image: 14 total (10 objects, 4 characters). 3.1 Flash Lite Image: 14 objects. | documented |
| SDXL inpainting 0.1 | No images other than source and mask; no index. | The `image` input; white mask pixels are repainted. | 0 references. | documented, source-verified |

### 2. Qwen-Image-2.1 and its relatives

**Pipeline template (source-verified).** In `pipeline_qwenimage21.py` of diffusers `e0118ade...` (lines 206-259) the image-conditioned template is `<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n<|im_start|>user\n<image1><|vision_start|><|image_pad|><|vision_end|>{prompt}<|im_end|>\n<|im_start|>assistant\n`. For N images it joins further placeholders with a space: ` <image2><|vision_start|><|image_pad|><|vision_end|>`, and so on. So a prompt that says `<image2>` repeats text the model saw verbatim in its own context. There is no "Picture N:" prefix in this pipeline. The text-only template drops the vision prefix. The processor is called with `padding_side="left"` and no truncation (matches N052). The pipeline resizes RGBA condition images over white for the vision encoder.

**Relatives (source-verified).** `QwenImageEditPlusPipeline._get_qwen_prompt_embeds` (lines 228-252, both the pinned and the `main` copy) uses `img_prompt_template = "Picture {}: <|vision_start|><|image_pad|><|vision_end|>"`, concatenated in list order and placed in front of the prompt, with a fixed system prompt that begins "Describe the key features of the input image". A single non-list image also gets `Picture 1:`. So for Edit-2509 and 2511 the model sees "Picture N:", while the cards say nothing about wording. The bear example in both cards ("The magician bear is on the left, the alchemist bear is on the right...") passes two images without naming them, so naming is optional for generic scene merges but not for our case.

**What Qwen itself recommends for 2.1 (documented).**
- ComfyUI doc (Qwen-Image-2.1 page): reference images "are spliced into the text encoder in slot order, and the prompt addresses each one by index"; `image_1` is the edited image; example prompt: "Keep the character and pose in `<image1>` unchanged, put this light blue denim shirt from `<image2>` on the character, preserve the original facial features, hair, body shape and pose". Slots go up to 16, the shipped templates wire 10.
- `Qwen-Image-2.1-PE-I2I` model card: "referred to as `<image1>`, `<image2>`, etc." with the example "Place `<image1>`'s subject into `<image2>`'s scene".
- `Qwen-Image-2.1-PE-I2I/system_prompt.txt` ("Image Reference Rules", lines 57-61): for N >= 2 the instruction "MUST use `<image1>`, `<image2>`, ..." and must not use "the first image" or "image A"; for N = 1 do not use tags and say "the image". It also says to "State each image's role explicitly" (the canvas that survives, and what is taken from each), to describe every referenced image individually, and never to compress several into a range. This file is the rewriter's instruction, so it documents the convention Qwen trained or tuned the editor against, not an API guarantee.
- Same file: "Say what stays, without repainting it ... prefer one blanket preservation clause"; "Lead with the operation"; "Identity is the hardest invariant ... When identity comes from a reference image, point at that image rather than describing features in words - verbal descriptions make the model regenerate and degrade the likeness." Also the ratio rules: the output follows the image that holds the scene (`ratio_follow`).
- GitHub README of Qwen-Image-2.1: "up to 10 reference images"; its multi-reference demo prompt ("These three characters are sitting around a campfire in a forest") names none of them.
- SGLang cookbook (raw `.md`): upload ordered `image[]` multipart fields to `/v1/images/edits`, "Picture 1 and Picture 2 follow this order", demo prompt "Combine the subjects from Picture 1 and Picture 2 into one coherent scene, preserving their appearance." The cookbook's UI exposes one and two reference modes; that is a demo, not a documented cap.

**Conflict to resolve by test.** Two official-looking conventions exist for 2.1: `<imageN>` (Qwen's own docs and rewriter, matching the pipeline's literal tags) and "Picture N" (SGLang cookbook, matching the Edit-Plus template). Which one our managed WeeLLM runtime and an external SGLang or vLLM-Omni endpoint expects is unconfirmed (see risks).

**Limits.** 2.1: 10 references (documented); our profile uses 2 (N052, VRAM and RoPE budget). Edit-2509: 1 to 3 recommended. The pinned 2.1 pipeline checks no maximum, and the `image` list is one flat set for the whole prompt batch (source-verified), which is why reference requests never share a batch (N052).

**Output size pitfall (source-verified).** When `height` and `width` are omitted, `QwenImage21Pipeline.__call__` derives them from `image[-1]`, the last reference (lines 621-625), not from the source. Our `qwen21_editor.py` always passes the source width and height (lines 469-476), so this is mitigated today. Any other client of the pipeline (or an external runtime) must be checked for the same default.

### 3. FLUX.2 (Klein and dev)

**Pipeline behaviour (source-verified, diffusers `e0118ade...` and `main`).**
- `Flux2KleinPipeline.__call__(image=...)` accepts a PIL image or a list. The only prompt input is `prompt` (plus `negative_prompt` handling in the Klein pipeline for base variants); there is no template that mentions image numbers. Each reference is resized to at most 1024x1024 area, cropped to a multiple of 16, and encoded to latents. Reference order is encoded by a per-image time coordinate (`t_coords = [scale + scale * t ...]`, "create time offset for each reference image"), so position, not any text, identifies a reference. The first image's size becomes the default output size (`height = height or image_height`). Neither pipeline file enforces a maximum number of references.
- `Flux2Pipeline` (dev) adds optional caption upsampling. The upsampling system messages, copied from BFL's `flux2` repository (commit `5a5d316b...` per the file header), include an image-edit rewriter: "convert editing requests into one concise instruction (50-80 words, ~30 for brief requests)", "Specify what changes AND what stays the same (face, lighting, composition)", "Reference actual image elements", "Turn negatives into positives". BFL's own overview states [klein] "does not include prompt upsampling. Write detailed, descriptive prompts".

**Documented prompting conventions (BFL, raw).**
- Multi-reference guide: "Refer to each image by position. 'Image 1' is the first entry in `images`... Use the same words every time you mention an image." "Specify what each image supplies" with a role table (Subject, Product, Setting, Style) and example phrasing such as "the woman in image 2", "the bottle from image 3, label facing the camera". "Say how the pieces relate." "Put the base image first." Example: "replace the cartridge from image 1 with the van in image 2, adjust the lighting on the van to integrate well within image 1". The page is written for FLUX 3 Image with FLUX.2 examples; the position rule is the same in the older FLUX.2 editing page ("Create a house for the chickens from image 1 using materials from images 2, 3, 4, and 5...").
- Vague-to-specific checklist: "Combine these images" becomes "Place the couple from image 2 at the table in image 4, with the view from image 1 through the window."
- FLUX.2 prompting guide: "FLUX.2 does not support negative prompts"; say "keep X" rather than "no X"; hex codes work when tied to an object ("The car is #FF0000"), signalled by "color" or "hex"; JSON structured prompts (`scene`, `subjects[]` with `description`, `position`, `action`, `color_palette`, ...) are understood "equally well" as prose, aimed at complex scenes and automation. The guide gives no JSON schema for references or image indices, so JSON is not a documented way to bind a reference.
- Optional box rows (`from: "ref_image_1"`, `src_bbox`, `tgt_bbox`, `[top, left, bottom, right]` on a 0-1000 grid) are documented for FLUX 3 Image only; not verified for FLUX.2 [klein]. Not used here.
- Limits: BFL overview table gives [klein] "Up to 4", API models "Up to 8 (API), 10 (playground)", [dev] "Recommended max 6". The [pro] API has a 9 MP input-plus-output budget.

**Community (summary-fetch, not authoritative).** deAPI: Klein "ignores" negative prompts, image-to-image accepts at most 3 inputs, and "reference bleeding" or identity mixing appears when scene references dominate or more than 3 are sent; uses ordinal wording ("the first reference image"). fal.ai: ordinal wording, keep prompts under about 100 words. The 3-input figure conflicts with BFL's "up to 4" for [klein]; BFL is documentation, deAPI is about a hosted endpoint, so use BFL's number as the ceiling and qualify downward live.

### 4. Gemini

**Documented (raw Google docs, `image-generation.md.txt`).**
- Multi-image requests are an ordered `input` list of text and image blocks. The 14-reference example puts the text first and five images after it; the style-transfer example puts the image first; no ordering rule is stated.
- Official templates:
  - Composition: "Take the [element from image 1] and place it with/on the [element from image 2]. The final image should be a [description of the final scene]." Worked prompt: "Take the blue floral dress from the first image and let the woman from the second image wear it ... with the lighting and shadows adjusted to match the outdoor environment."
  - High-fidelity preservation: "Using the provided images, place [element from image 2] onto [element from image 1]. Ensure that the features of [element from image 1] remain completely unchanged." Worked prompt: "Take the first image of the woman with brown hair, blue eyes, and a neutral expression. Add the logo from the second image onto her black t-shirt. Ensure the woman's face and features remain completely unchanged." The doc's instruction: "describe them in great detail along with your edit request." Note this describes the preserved source features; the reference (the logo) is named by ordinal only.
  - Inpainting (semantic masking): "Using the provided image, change only the [specific element] to [new element/description]. Keep everything else in the image exactly the same, preserving the original style, lighting, and composition."
- Best practices: be hyper-specific, give context and intent, use step-by-step instructions, use "semantic negative prompts" (describe the empty scene instead of "no cars").
- Limitations: "`gemini-2.5-flash-image` works best with up to 3 images as input, while `gemini-3-pro-image` supports 5 images with high fidelity, and up to 14 images in total. `gemini-3.1-flash-image` supports character resemblance of up to 4 characters and the fidelity of up to 10 objects." Per-model reference table above (14 total for Flash Lite).
- This note's raw read corrects N051's "unconfirmed" items: the 2.5 "up to 3" statement and the 14-image statement for 3.1 Flash Lite are both present in the raw doc. The "Multi Input (up to 5)" model-card row from N051 was not re-checked here (the model card was not fetched).

**Repository evidence on Gemini (N051, repo-inspection).** Our four-reference spatial-assignment swatch test failed in a pattern that matches left/right spatial confusion, not a missing label. Do not extrapolate a working multi-reference count from the 14-image documentation; the D2 diagonal-two experiment is the only qualification path.

### 5. SDXL inpainting, no references

**Documented.**
- Model card `diffusers/stable-diffusion-xl-1.0-inpainting-0.1`: example `prompt = "a tiger sitting on a park bench"` with `guidance_scale=8.0`, `num_inference_steps=20  # steps between 15 and 30 work well for us`, `strength=0.99  # make sure to use strength below 1.0`. Limitation: strength 1 "degraded" quality, "less sharp". Also "cannot render legible text", "struggles with ... compositionality", "faces and people ... may not be generated properly".
- The prompt describes the content that should appear in the masked region as a final-state caption ("a tiger sitting on a park bench"), not an edit instruction. diffusers inpaint guide: white mask pixels are repainted, "The white pixels are filled in by the prompt."; the example adds style words and a negative prompt: `negative_prompt = "bad anatomy, deformed, ugly, disfigured"`; "A negative prompt ... guides the model away from generating certain things". It also documents `padding_mask_crop` (crop to the mask region plus padding for higher detail), `mask_processor.blur` (blend softness), `strength`, and `VaeImageProcessor.apply_overlay` to force unmasked pixels unchanged ("inpaint specific checkpoints ... are more likely to change your unmasked area").
- CLIP limit: two text encoders with 77 tokens each; our adapter fails with `prompt_too_long` rather than truncate (`local_editor.py` `_require_prompt_within_encoder_limits`).

**Repository.** `sdxl_native_prompt` emits repaired requirement texts first, then reviewed change instructions, and deliberately omits preserved content because naming it pulls the masked region toward the content that must change (docstring; a project observation, not an upstream rule). The adapter never sends a negative prompt (no `negative_prompt` use in `local_editor.py`).

### 6. Cross-cutting guidance

**Index plus description, or index alone.**
- Documented: BFL, Google and Qwen all say name each image's role and what to take from it. They differ on appearance text. Qwen's rewriter rule says point at the image for identity and do not describe features in words, because verbal descriptions degrade the likeness (documented, Qwen system prompt). Google says add detail for what must remain unchanged (the source's face), which is a statement about the source, not the reference. BFL's examples pair index with a noun and a placement or orientation ("the bottle from image 3, label facing the camera"). No source recommends describing a reference's appearance in addition to indexing it.
- Assumption (to test): use index plus the object category noun (and one discriminating word only when two references share a category), plus text about how it must fit the source (where, how worn, scale, lighting). Keep appearance attributes in the prompt only for source content to preserve and for states that no reference shows.
- Conflict with the user's example "the dish shown in picture 3": for Qwen-Image-2.1 write `<image3>` not "picture 3"; for Gemini "the third image"; for FLUX "image 3".

**Partial retrieval (some objects have references, some do not).**
- Documented: BFL says name each image's role; Qwen's rewriter rules say tag only when N >= 2 and describe every referenced image individually; the diffusers 2.1 template numbers images from the actual list. Nothing documents blank slots or placeholders, and a placeholder would shift indices.
- Therefore (assumption, derived from the above): compile the prompt after the final reference selection and cap; number references by their sent position; mention an index only for objects that have a sent reference; describe the other objects in text with no index and no apology. Never leave an index gap and never mention an image that was dropped by the cap. With zero selected references use the no-reference template unchanged (do not retain "image 1" wording; Qwen's rule for N = 1 is "the image").

**Ordering.**
- Source first is documented (BFL "Put the base image first", ComfyUI `image_1` edited) and source-verified (FLUX default output size from the first image; Qwen condition list in our editor). In the Qwen 2.1 pipeline the default output size follows the last image, so size must be passed explicitly.
- Reference order is positional in FLUX (per-image time offset) and Qwen (slot order); BFL: "Use the same words every time you mention an image"; community: keep order stable across iterations. Place the most important reference first among references (assumption: no documentation ranks them). Order references to match the order in which the prompt mentions them (assumption; BFL examples do this).
- N051 (repo-inspection plus observation): with four swatches the model's failure was spatial assignment, not index confusion; keep spatial words out of reference binding where possible.

**Failure modes.**
- Reference bleeding, copying the reference background, identity mixing: community-reported for FLUX.2 Klein (deAPI summary) when more than about 3 references are sent or when a scene reference dominates; no BFL or Qwen document lists them. Our compact FLUX prompt already carries "Never copy a reference's background, faces, pose or camera angle unless a change asks for it".
- Quality drops with more images: a third-party benchmark snippet (I2I-Bench) reports a fall from single-image to multi-image scores for Qwen-Image-Edit-2509 (naturalness 0.807 to 0.556); snippet only, not read at source. Treat as `community`.
- Qwen 2.1 PE rule: more verbal description of a preserved or referenced item raises drift risk ("the more concretely you describe something you meant to keep, the more likely it drifts").
- Gemini: documented left/right confusion (model card, via N051) and "won't always follow the exact number of image outputs".
- Assumption (not documented anywhere I found): retrieval images with cluttered backgrounds increase bleeding; cropping or background-cleaning curated references is a cheap mitigation to test.

### 7. What our code sends today

| Route | Current behaviour (repo-inspection) | Contrast with findings |
|---|---|---|
| Qwen-Image-2.1 and any `prompt_projection: edit_instruction_v06` route (`configs/dev.yaml` lines 301 and 362) | Sends the full V06 text (`prompts/editor/edit-instruction.md`, `edit_compiler.py`): opaque ids ("REFERENCE:ref_cap", "EDIT:ed_cap"), `SOURCE defines the current scene...`, and `Transfer: only ...` lines. No ordinal and no `<imageN>` anywhere. References are bound only by multipart upload order (`openai_images_editor.py` lines 1103-1144). The source is first and refs follow (`qwen21_editor.py` line 461). | Qwen documents `<imageN>` and says to name the canvas and each image's role. The id-based names cannot be resolved by the model against the images; whether it infers the order is untested. This is the largest gap. |
| FLUX.2 Klein reference route (`flux_reference_compact_v1`) | `compile_flux_reference_instruction` says "Edit image 1, the SOURCE", numbers references from 2, lists "Image N (role): ..." with `Take only` and `Never take` lines, and ends with "Use images 2, 3" per change (`flux_reference_prompt.py` lines 34-108). | Matches BFL's "image N by position, base first" and "name what each supplies". Differences: long structured text; "Never take X" is negative phrasing while BFL says positive phrasing (keep X) and no negative prompts. |
| FLUX.2 Klein no-reference (`flux_correction_compact_v1`) | One short instruction; preservation list; no ids. | Consistent with BFL "say what changes and what stays", ~50-80 word guidance. |
| Gemini | `gemini_editor._input_blocks`: text block "IMAGE ROLE: SOURCE (id). This is the image to edit.", the image, then per reference "IMAGE ROLE: REFERENCE:id. role_description Applies only to requirements ... and edits ...", the image, then a final "EDIT INSTRUCTION V06" block (about 4 KB) that again uses ids. | Interleaved label-plus-image is not in Google's docs (they show list order and ordinal prose) but is not contradicted by them. Ids are repeated in three places and ordinals ("first", "second") are never used. N051 shows four references failed; qualification stays at zero advertised references. |
| SDXL inpainting | Final-state style text only, preserved content omitted, no negative prompt, 77-token guard. | Consistent with the model card (a target-state caption). A negative prompt is documented as optional and is a possible new setting. |
| Planner and prompts contract | `prompts/README.md`: "Do not let the VLM infer anonymous image indices" (this governs the planner's own images, not the editor prompt). | The editor prompt needs the same discipline: explicit, ordinal image names, derived from the final sent list. |

## Decision impact and tradeoffs

### Recommended prompt-composition design (proposal for PM review, not an approved requirement)

One deterministic compiler, per-editor adapter template, run after retrieval and the cap, so indices always equal the sent order. Inputs per reference: `index` (position in the sent list, source = 1), `category noun` (from the knowledge-base entry or the prompt keyword), optional single `discriminator`, `role` (object, identity, landmark, style), and the fit text (placement, scale, orientation, lighting) from the plan. Output rules:

1. Source is always image 1, references are 2..N in the order they are mentioned. A different order is never used.
2. Only objects with a sent reference carry an index. Objects without a reference are described in text only.
3. Describe a reference by index plus category noun plus how it must fit; do not restate its appearance (Qwen documented rule; assumption for the other editors until tested). Add one discriminator only when two references share a category.
4. State what stays once, positively ("Keep ... unchanged"), without repainting it in words.
5. Never emit an index for a dropped, failed or unsent reference; recompile if the set changes.
6. Keep wording to what the model needs: Qwen and FLUX prefer short operation-first instructions, so do not carry plan ids into the editor text.

**Qwen-Image-2.1 (no references).** "{Operation on the target}. {One blanket preservation clause}." Natural references to "the image", no tags (documented, Qwen rewriter rule for N = 1). Example: "Replace the plain white shirt on the girl with a navy school uniform. Keep everything else in the image unchanged."

**Qwen-Image-2.1 (with references).** Tag every image, source first:
"Keep <image1> as the canvas: its scene, pose, face and camera stay unchanged. Dress the girl in <image1> in the school uniform from <image2>, matching <image1>'s viewpoint and lighting. Place the dish from <image3> on the table in <image1>. {Object without a reference, described in words.}" Candidate fallback if the endpoint expects the SGLang wording: replace `<imageN>` by "Picture N" (a config choice per endpoint, to be settled by a live A/B).

**Qwen-Image-Edit-2509 / 2511 (if added).** Same sentence frame with "Picture N" or "Image N", since the pipeline injects "Picture N:" (source-verified) and the cards give no rule; limit to 3 references (documented).

**FLUX.2 Klein (no references).** One instruction of about 30 to 80 words: change, location, then "Keep X unchanged" (documented in BFL single-reference guide and the upsampling system message). No negative prompt; hex codes only tied to an object if a colour is needed.

**FLUX.2 Klein (with references).** "Edit image 1. Put the {category noun} from image 2 {placement and fit}, adjusting lighting to image 1. Use image 3 only for {role}. Keep the rest of image 1 unchanged." Keep the existing "Never copy a reference's background..." idea but phrase it positively ("Render the taken feature in image 1's viewpoint and lighting"). JSON prompts: not for references; at most for no-reference colour precision. Cap at 4 (BFL [klein]); our qualified N is lower.

**Gemini (no references).** Google's inpainting template, verbatim shape: "Using the provided image, change only the [element] to [description]. Keep everything else in the image exactly the same, preserving the original style, lighting, and composition."

**Gemini (with references).** "Using the provided images, take the [category noun] from the second image and place it [placement] in the first image. Ensure that the [source features to keep] of the first image remain completely unchanged. The added element should [how it integrates]." Keep the "image N" or ordinal wording identical in the labels and in the final text. Retain the interleaved labels only if they carry the same ordinals ("IMAGE 2 OF 3: ..."). Hold the count at the qualified value (currently zero, see N051).

**SDXL inpainting.** No indices. "{target-state caption of the masked region, with its host context}" such as "a navy school uniform with a white collar, worn by a girl". Optional, config-gated: a short negative prompt (documented example only, no quality claim) and `padding_mask_crop`. Preserved content stays out of the text (existing project rule).

### Retrieval-cap implications

- The cap per editor should be the minimum of the documented maximum, the recommended value, and the project's qualified value: Qwen-Image-2.1 2 (N052 profile), Qwen-Image-Edit-2509 3, FLUX.2 Klein 4 documented and fewer qualified, Gemini 0 qualified.
- Counts must include the source image (Qwen RoPE budget: N052).
- Reference crops: prefer object crops with a plain background over whole-scene images, to reduce background copying (assumption).

### Affected files if adopted (for the R3 plan, not touched here)

`prompts/editor/edit-instruction.md` (a per-editor appendix), `edit_compiler.py` or a new compiler module, `openai_images_editor.py` (`prompt_projection` registry), `gemini_editor.py` (`_input_blocks`), `flux_reference_prompt.py`, `local_editor.py` (optional negative prompt). Runtime changes need the configuration gate (a per-endpoint `reference_tag_style`, `max_reference_images`, optional SDXL negative prompt text). No implementation is requested here.

## Validation still required

All of these are `not_run`; none can be answered by documentation.

1. Qwen-Image-2.1, managed WeeLLM and an external SGLang endpoint: A/B of `<imageN>` versus "Picture N" versus our current V06 id text, at N = 2, on the swatch or object fixture, with measured binding accuracy. Confirm whether WeeLLM injects `<imageN>` tags itself (the diffusers template does; WeeLLM's template was not inspected) and whether SGLang or vLLM-Omni do. GPU live, separate approval.
2. Qwen: whether naming only a category noun (no appearance) beats noun plus attributes, once on identity-like and once on object-like references (tests the Qwen rewriter rule on the editor itself).
3. FLUX.2 Klein 9B (our Diffusers-based service): confirm 4 references work and where bleeding starts; confirm whether positive phrasing beats the current "Never take" lines.
4. Gemini: the D2 diagonal-two experiment; then 2-reference prompts with ordinal wording versus id labels. Cloud live, budgeted.
5. SDXL: whether a short negative prompt helps or harms preservation; CPU tests for the compiler only.
6. A CPU contract test table for the compiler: index equals sent order, no index for an unsent reference, deterministic output, one-reference and zero-reference forms.

## Open risks

- R-1: The `<imageN>` versus "Picture N" convention for Qwen-Image-2.1 differs between Qwen's docs and the SGLang cookbook, and our runtime's template is unconfirmed. Wrong choice may leave references unbound, as today's id-only text may already do.
- R-2: Our Qwen route sends opaque ids, no ordinals; reference binding currently rests on upload order alone and has not been shown to work on live evidence beyond N052's budget checks.
- R-3: No official document describes reference bleeding or partial-reference prompts; the failure-mode claims are community-level.
- R-4: BFL's multi-reference page is written for FLUX 3 Image; the FLUX.2 [klein] card could not be read (gated), so the [klein]-specific limit of 4 comes from the BFL overview only.
- R-5: Gemini documents up to 14 images but our own evidence failed at 4 (N051); do not advertise from documentation.
- R-6: The "describe only category plus fit" rule is derived from Qwen's rewriter instructions and BFL examples, not from a measured comparison.
- R-7: Pinned diffusers defaults output size from `image[-1]` for Qwen-Image-2.1; any caller that omits width and height silently follows the last reference.
- R-8: Summary-fetch sources (deAPI, fal.ai, thinkdiffusion, the arXiv snippet) may misstate their pages.

## Sources

Raw reads, accessed 2026-10-06:

1. diffusers `pipeline_qwenimage_edit_plus.py` (main) https://raw.githubusercontent.com/huggingface/diffusers/main/src/diffusers/pipelines/qwenimage/pipeline_qwenimage_edit_plus.py
2. diffusers `pipeline_flux2.py`, `pipeline_flux2_klein.py`, `pipeline_stable_diffusion_xl_inpaint.py` (main), same base path; installed copies at commit `e0118ade2f60234c41bacf40330a7e2f61108849` in the canonical `.venv`.
3. https://huggingface.co/Qwen/Qwen-Image-2.1/raw/main/README.md
4. https://huggingface.co/Qwen/Qwen-Image-2.1-PE-I2I/raw/main/README.md and `.../raw/main/system_prompt.txt`
5. https://huggingface.co/Qwen/Qwen-Image-Edit-2509/raw/main/README.md and https://huggingface.co/Qwen/Qwen-Image-Edit-2511/raw/main/README.md
6. https://raw.githubusercontent.com/QwenLM/Qwen-Image-2.1/main/README.md
7. https://raw.githubusercontent.com/Comfy-Org/docs/main/tutorials/image/qwen/qwen-image-2-1.mdx
8. https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1.md
9. https://docs.bfl.ai/guides/prompting_guide_flux2.md, https://docs.bfl.ai/flux_2/flux2_image_editing.md, https://docs.bfl.ai/flux_2/flux2_overview.md, https://docs.bfl.ai/guides/prompting_editing_multi_reference.md, https://docs.bfl.ai/guides/prompting_editing_single_reference.md
10. https://ai.google.dev/gemini-api/docs/image-generation.md.txt
11. https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1/raw/main/README.md and https://raw.githubusercontent.com/huggingface/diffusers/main/docs/source/en/using-diffusers/inpaint.md

Summary-fetch or search snippets (lower trust):

12. https://deapi.ai/blog/prompting-flux-2-klein-what-works-what-doesnt-and-why
13. https://fal.ai/learn/devs/flux-2-klein-prompt-guide
14. https://learn.thinkdiffusion.com/qwen-image-edit-2509-combine-multiple-images-into-one-scene-for-fashion-products-poses-more/ and https://www.runcomfy.com/playground/qwen/qwen-edit-2509/multi-image-edit
15. https://arxiv.org/pdf/2512.04660 (I2I-Bench), snippet only

Not accessible: `black-forest-labs/FLUX.2-klein-9B` and `FLUX.2-dev` model cards (HTTP 401, gated); the Gemini model cards were not re-fetched here.

Repository: files listed under "Sources and evidence"; notes [N051](N051-d2-gemini-reference-root-cause.md) and [N052](N052-qwen21-references-and-package-identity.md).

## Index update

A row for this note was added to [README.md](README.md).

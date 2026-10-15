# R3 requirement-experiment assessment (decisions 340-344; R-258..R-261)

Status: **findings, plus proposals for discussion with the user. Nothing here is approved.** Each PROPOSAL needs the user before any brief. Written 2026-10-15 while the user was away ("note lại kỹ lưỡng giùm tui nha nếu có proposal thì cũng ghi vô nha sau đó mình disscuss riêng").

Evidence labels:
- **[I]** PM visual inspection of the set's images;
- **[C]** code inspection (detail in [R3-experiment-gap-audit.md](R3-experiment-gap-audit.md));
- **[P]** CPU probe;
- **[S]** external survey (section 5);
- **[A]** assumption.

No pipeline run has been made on this set.

## 1. The set and the target

- **Location:** `data/requirement_experiment/`, ignored by Git (decision 340).
  - `note.txt`: 13 generation and 14 edit prompts.
  - `extra_cases.txt`: 26 generation and 17 edit prompts, approved under decisions 341 and 343, including 6 non-Vietnamese and non-English prompts and exactly one watermark-removal case.
  - `database/`: 16 keyword folders, each with 1-4 web images and an `infor.txt`.
  - `generate_image/`: 3 edit sources.
- **`infor.txt` format (user-defined):** the first line is the keyword; then one natural Vietnamese prose paragraph describing the look and all valid variants. It carries no aliases or test hints; the user called hints "bruteforce".
- **Target:** R-261 (decision 344), intent first. Intent met on H200 at least 90% and on 8 GB at least 70%; at most one false pass; judge agreement at least 85%; quality and preservation, and cultural accuracy, at least 80%; messy-input drop at most 10 points; zero reference text leaks; H200 latency at most 1 min.
- **User rule, decision 345, [R-262](../../tasks/REQUIREMENTS.md):** "nếu ảnh editting do user yêu có watermark hay chữ,.. thì tùy theo prompt mà chỉnh sửa nha ko dc tự ý xóa nha".
  - Text, watermarks and logos in the user's source image are source content. They are kept unless the requested change semantically covers them; for example, a background change may lose them.
  - Consequences:
    - P8 and P17 must compare against the source. Source text must survive outside the permitted change.
    - Only new text is a leak.
    - P18 removes a mark only when the prompt asks for it.
- **Image sizes (decisions 346, 347, 349):**
  - The main edit image keeps its size by default, or follows an optional long-side limit.
  - References have their own optional long-side limit: default None, shrink only, one profile value for generation and edit and for both KB and user references. It is applied after the subject crop.
  - A reference or source too large for the hardware refuses the job. There is no automatic shrink.
- **Real-use behaviour:** R-260 (decision 342). Ambiguous edits are decided from reference knowledge (decision 341).

## 2. Traps in the set (PM inspection [I])

### 2.1 Reference images

- **Text, logos and watermarks are in most folders:**
  - a tiled "GATEXCO 20" over the whole `luc_quan_xuan_he_nu` render;
  - a QR code with "Bộ K08 hè";
  - "BBCosplay.com" with a phone number, "Hồng Hạnh", "TANMIDO", "namtuyen.com";
  - "Sao nhập ngũ", "QPTĐ", "VNEXPRESS", "Cô Ba Bình Dương";
  - a cartoon-cat "OK!" sticker.

  Reference conditioning can copy them into outputs (T7).
- **Real people in references:** a named officer with a name tag, TV-show celebrities and fashion models. Garment references can transfer faces.
- **Distractor objects:**
  - a khăn đóng held in the hand (`ao_ngu_than_nam` image 2);
  - mannequins (2 of 4 `ao_tu_than`);
  - a rifle, a shovel and a helmet (`luc_quan_da_chien_nam` image 4);
  - a kite in the sky (`landmark81` image 1, against case II.7 "bird");
  - a tourist in a red dress on Cầu Vàng.
- **Valid variants:**
  - bánh bột lọc trần (half-moon) versus lá (banana-leaf strips);
  - xuân hè nữ with a skirt versus trousers;
  - ngũ thân with tight versus wide sleeves, and a sheer overcoat layer;
  - Landmark 81 by day, night and sunset;
  - Hòn Trống Mái has a single sunset image.
- **Terminology:** `quan_hieu_luc_quan` shows the sleeve patch (phù hiệu "QUÂN ĐỘI NHÂN DÂN VIỆT NAM"); prompt III.b.3 says "phù hiệu". The xuân hè references are officer uniforms, while II.11 says "chiến sĩ".
- **Low resolution:** the patch PNG is 188x268; Landmark images are 360-375 px wide; the xuân hè nữ renders are about 466 px.

### 2.2 Prompts

- **II.5** (modern shirt plus khăn đóng): retrieval can pull áo ngũ thân references, because khăn đóng appears in them, and the model then swaps the shirt for a robe. This is an implicit negative.
- **II.12** (civilian shirt plus army patch): "lục quân" retrieval pulls uniforms. The Vietnamese text on the patch is near-impossible at shirt scale.
- **II.10 and IV.20:** no keyword at all. Retrieving anything at random would be wrong.
- **II.8 and IV.21:** per-person attribute binding across two people.
- **II.11:** soldier at a hầu đồng ritual. The role (audience or medium), the uniform type and the gender are all unspecified.
- **Edits:**
  - III.a.1 and V.b.3 are already satisfied, so they must be no-ops.
  - III.a.3 keeps the áo dài even though the hầu đồng references show ritual costume.
  - III.b.2 says "áo" (top only).
  - III.b.4 and III.b.5 need gaze, pose and viewpoint changes.
  - V.c.2: the girl in the camouflage T-shirt is not wearing a field uniform.
  - III.c.4 replaces all four identities.
  - V.b.1 asks for watermark removal in one attempt (decision 342).
- **Messy input:**
  - missing diacritics ("ao ngu than", "cau vang", "bo" = phở bò);
  - typos ("staning", "bề", "cố gái", "giầu" = giày, "landmak81");
  - mixed languages;
  - tag-style prompts (II.9).

## 3. What the pipeline does today (gap audit [C], [P])

Full table of the 70 rows and 14 features: [R3-experiment-gap-audit.md](R3-experiment-gap-audit.md).

| ID | Finding | Effect |
|---|---|---|
| H1 | Every edit source fails the route geometry preflight. Sides must be multiples of 8/16/32, and `be_trai` also exceeds `source_max_pixels`. Nothing pads or crops (`correction_pipeline.py:864-898`) | 28 of 31 edit rows stop before any editor call |
| H2 | Edits get no references (`correction.references.mode: off`; the driver sends no ids) | Decision 341 cannot work |
| H3 | A keyword with no approved record runs text-only and uncapped | Cultural, insignia and landmark claims can pass on VLM memory alone: false-pass risk (T2) |
| H4 | The 16 folders cannot be imported: no CC licence or publisher, and no field for the `infor.txt` description | Every keyword case is text-only |
| H5 | A numeral inside a keyword refuses it [P] | Landmark 81 is never retrieved in any spelling; neither is 越南五身袄 |
| H6 | One policy per edit plan | Per-case permissions need separate plans |
| G-B | No committed profile combines auto retrieval, after-generation correction and enhancement | The run profile does not exist |

The audit also found:
- no aspect-ratio field in the generation request, so the 9:16 case becomes square;
- no clarification path;
- no output text or logo check;
- no best-effort label;
- zh missing from the language tables;
- `max_edit_rounds: 2` applies plan-wide, so single-attempt watermark removal cannot be configured.

## 4. PROPOSALS (for discussion; none approved)

Ordered by what blocks a meaningful run. R-IDs in brackets.

| # | PROPOSAL | Why | Open choice for the user |
|---|---|---|---|
| P1 | **Edit working canvas:** pad the source to the route's admitted multiple; exclude the pad from the edit mask and from preservation scoring; crop back exactly; hash-bind the transform; never resample source pixels. Oversized sources are refused or downscaled by an explicit profile choice, with the output labelled [R-260] | H1 blocks 28 edit rows; real photos have arbitrary sizes | Oversized sources: refuse, or downscale with a label |
| P2 | **Import path for this set:** convert the `infor.txt` folders to curator drafts; the description goes into `depicts` or a new `description` field; the user confirms the batch in the curator (decision 267) [R-258] | H4 | A user-declared R&D-only rights class for unlicensed web images (Q2), or replacing them with licensed images |
| P3 | **Numerals inside proper names:** a numeral that belongs to an approved record's label or alias ("Landmark 81") is part of the name, not a count; the keyword gate checks the record before refusing [R-258] | H5 | none. **Built** by R3-NAME-IDENTITY (name keys; [retrieval](../retrieval.md#numeral-names-and-unreferenced-identity)) |
| P4 | **Cap a no-record identity keyword:** an IDENTITY requirement naming a cultural, insignia or landmark entity with no approved record ends `completed_unverified`, never a pass on memory alone [R-261 T2] | H3; `docs/retrieval.md:26` | Q1: lower false passes versus a lower intent-met rate when the knowledge base lacks the entity. **Built** as cap `identity_unreferenced` with quoted text exempt (decision 374) and planner V14 typing for landmarks (F4); [retrieval](../retrieval.md#numeral-names-and-unreferenced-identity) |
| P5 | **References for edits:** turn on correction references (auto plus request-scoped user references) [R-258, R-260] | H2; decision 341 | none |
| P6 | **One experiment profile:** auto retrieval, after-generation correction, enhancement on, Haiku escalation after a Qwen failure (cap 40 per day, 200 total), no Gemini [R-258] | G-B | none |
| P7 | **Generalised change kinds:** a closed enum per target or whole image; the prompt grants the kinds it names (each bound to a verbatim excerpt) within a required profile ceiling; an untagged operation is refused; per-kind round caps, for example a watermark removal capped at 1 [R-259] | Decisions 341 and 342; age, gender, identity, style and text changes are unflagged today | Whether the plan should be split per case (H6) |
| P8 | **Clean references and check for leaks:** a subject box and masked text regions stored on the record at curation (proposed by SAM 3 or the VLM, approved with the record); crop and fill at runtime with derived-image hashes bound; an output check where any text or logo not required by the prompt fails, and unreadable is unverified [R-261 T7] | Section 2.1 | Which detector, pending the survey (section 5) |
| P9 | **Best-effort output:** a `best_effort` field (not passed, with reasons) beside the pass-only `deliverable`; planner `ambiguities[]` lead to a clarification question only when non-empty [R-260] | Decision 342(4) | none |
| P10 | **Aspect ratio per request,** mapped to sizes by a profile table [R-260] | IV.16 | none |
| P11 | **Scale:** import batch ids, a batch summary page and batch approval by the user with a PIN; benchmark retrieval at 10^4-10^5 entries; add zh and other language rows [R-260] | Decision 342(5), (7) | none |
| P12 | **Named-person likeness block,** a required profile flag, committed false; hard safety invariants unchanged [R-260] | Decision 342(6) | none |
| P13 | **Reports:** a full-flow latency report against profile targets, and the HTML page with automatic, PM/agent and user verdicts plus candidates [R-260, R-261] | Decisions 342(3), (8) | none |

**Proposed order:**
1. **Phase A, to make a run meaningful:** P1, P2, P3, P5, P6 and P13.
2. **Phase B, for intent and honesty:** P4, P7, P8, P9 and P10.
3. **Phase C, for scale:** P11 and P12.

Then pre-register the set (hashes plus R-261 criteria), run it on 8 GB in chunks, and run it on H200 separately.

## 5. External survey ([R3-pipeline-survey.md](R3-pipeline-survey.md), [S])

The survey was read-only. Nothing in it was run except one SQLite probe. Most numbers are model-written page summaries, and none is tested on this set. The survey cites R-110, which is now superseded by R-261.

### Findings that change the proposals

- **Measured defect:** the knowledge FTS index uses the default `tokenize='unicode61'` (`reference_retrieval.py:266-267`). Letters with two marks (ầ, ồ, ở) and "đ" are not folded, so "hau", "pho" and "dong" get 0 lexical hits for "hầu đồng phở". The messy-input cases (T6) depend on the dense channel alone.
- **References and copying:**
  - No surveyed RAG paper (ImageRAG, RealRAG, Re-Imagen) handles copying of reference text, watermarks or faces.
  - The N003 prohibited groups already exist as policy; no detector exists.
  - T2I-Copilot found that references can lower alignment, which supports keeping REF-VERIFY.
- **Editors:**
  - No model card documents Vietnamese text rendering or Vietnamese cultural accuracy.
  - GEditBench v2 ranks FLUX.2 klein 9B (Elo 1039) and Qwen-Image-Edit-2511 (Elo 1038) as the top open editors.
  - Recommendation: keep Klein 4B on 8 GB and Qwen-Image-2.1 on H200.
- **Multi-person binding:**
  - Identity adapters are FLUX.1-only, need 12-43 GB and several are non-commercial; the survey rejects them.
  - The robust lever is per-person verification on SAM 3 crops with the matching reference attached, plus a mask-bound repair of only the failing person.
- **Judges:**
  - No benchmark covers Vietnamese generation with human agreement.
  - The best VLM metrics reach about 0.30 Spearman against humans (CulturalFrames; human-human agreement is 0.38).
  - So only a reference-grounded check (a crop judged against the KB reference) can support T3 and T5. No single score works.
- **Watermark removal:**
  - There is no independent benchmark for removal with instruction editors.
  - Proposed one-attempt design: detect (SAM 3 concept "watermark/logo/text" plus OCR) → one mask-bound edit → verify (detector/OCR empty, outside-mask preservation) → on failure, return the best image with a label.
- **Scale:**
  - 50,000 vectors × 1024 dims is about 205 MB, and an exact cosine search over it is cheap, so no ANN index is needed yet.
  - Proposed: alias-level entity records (as N076 already found).
- **Licence unknowns:**
  - Qwen-Image-2.1 (`qwen-research`), Klein 9B (non-commercial), jina-clip-v2 (CC BY-NC) and Surya weights (revenue cap).
  - Surya lists Vietnamese OCR (73.2%); PaddleOCR does not name Vietnamese.

### Extra PROPOSALS from the survey

| # | PROPOSAL | Basis | Phase |
|---|---|---|---|
| P14 | **Diacritic fold on both the index and the query:** map đ to d, apply NFD and drop combining marks; use FTS5 `remove_diacritics 2` or trigram. Add a regression set built from the 16 keywords plus typo and diacritic-less variants [R-258, R-261 T6] | Probe | A, because it is a defect |
| P15 | **Crop-level per-person attribute verification:** SAM 3 per-person masks, then one VLM yes/no per crop with the matching KB reference; repair only the failing person with a mask-bound edit [R-258, R-261 T5] | Survey section 3 | B |
| P16 | **Retrieve on failure:** the verifier's missing concept becomes a new KB query for one repair round (ImageRAG pattern) [R-258] | Survey section 1 | B, trial |
| P17 | **Hygiene detectors for P8:** SAM 3 concept masks (in stack), Surya OCR (licence check needed); tile-level DINO similarity against references to detect copying [R-261 T7] | Survey section 5 | B |
| P18 | **One-attempt watermark removal** following the survey design, with LaMa as a CPU baseline [R-260] | Survey section 6 | B |
| P19 | **Judge-agreement statistics in the HTML report:** inter-rater agreement and judge-human agreement, plus the false-pass rate with an exact binomial bound [R-261 T2, T3] | Survey section 8 | A (with P13) |
| P20 | **Second H200 editor trial:** Qwen-Image-Edit-2511 (Apache-2.0) behind the adapter interface, as a licence-clean fallback [R-261 T1] | Survey section 2 | C, trial |

**Revised order:**
1. **Phase A:** P1, P2, P3, P5, P6, P13, P14 and P19.
2. **Phase B:** P4, P7, P8 with P17, P9, P10, P15, P16 and P18.
3. **Phase C:** P11, P12 and P20.

## 6. Questions for the user

1. **Q1 (P4):** cap no-record cultural keywords as unverified?
2. **Q2 (P2):** a user-declared R&D rights class for the unlicensed web images in `database/`, or replace them?
3. **Q3 (P1):** oversized edit sources: refuse, or downscale with a label?
4. Is the phase order acceptable, and is any proposal unwanted?
5. **Licence scope (survey unknown 1):** is the deployment non-commercial R&D only? The answer decides whether Qwen-Image-2.1, Klein 9B, jina-clip-v2 and the Surya weights are usable.
6. **Text drawn by the pipeline (survey unknown 2):** may Vietnamese text (signs, patches) be drawn programmatically as a labelled route, given that no model documents correct diacritics? This touches the pixel-integrity rule.
7. **Encoder change (survey unknown 4):** may the KB text encoder change, given that it forces a re-index?

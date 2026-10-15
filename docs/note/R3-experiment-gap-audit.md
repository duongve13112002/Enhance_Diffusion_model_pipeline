# R3-EXPERIMENT-GAP-AUDIT (decisions 340-343; R-258, R-259, R-260; R-110 superseded by R-261, decision 344)

Read-only research. No code was changed. No GPU, network or paid call was made, and `.secrets/` was not touched.

Evidence labels:
- **[C]** code or config inspection, with `file:line`.
- **[P]** CPU probe of a pure function. The scripts are listed in section 5.
- **[A]** assumption, not traced or not run.

No pipeline run was made, so every "expected outcome" is a structural prediction from code. Image quality is never predicted.

## Step 0

**Unknowns, ranked.**
1. Whether the run profile will combine three settings that no committed profile combines today: generation `retrieval.mode: auto`, `correction.mode: after_generation` and `enhancement` on.
   - [C] Retrieval auto appears only in the ignored `r3-gen-8gb-e2e-reference.local.yaml:1971`.
   - [C] After-generation correction appears only in the ignored `r3-gen-8gb-e2e-correction.local.yaml:1773`.
   - [C] Enhancement is `"off"` in every profile checked.
2. Whether the knowledge store already holds any of the 16 keywords. The store was not inspected because it is runtime data.
   - [A] It holds none, because the import path refuses these folders (feature 14).
3. What the Qwen3.5-2B planner actually emits per prompt. No planner run was made, so the requirement kinds below are what a correct ledger needs [A].
4. Whether the edit audit settles a no-op (`UNCHANGED`) before the editor-route geometry preflight [A].
5. Whether the generation verifier checks aspect ratio, rendered text or geography at all [A].

**Failure modes this audit guards against:**
- claiming that a case passes when only quality decides it;
- missing a structural blocker shared by all edits;
- proposing designs that relax a gate or let an agent approve knowledge (decision 267).

**Plan.**
1. Trace each case through the entry point, planner kinds, permissions, references, verifier and terminal, citing the deciding line.
2. Grade the 14 features as exists, partial or missing, with the smallest design.
3. Map each gap to its R-ID and the tests that must change.

**Finish line:** all 70 cases are in the table, all 14 features are graded, and each gap has an R-ID and test files.

## 0. Headline findings (read first)

| # | Finding | Evidence | Effect on the set |
|---|---|---|---|
| H1 | **Every edit source is refused by every editor route's geometry preflight.** The route size multiples are 8, 16 and 32. `co_gai_ao_dai.jpg` is 550x825 (550 mod 8 = 6). `4_thieu_nien.jpg` is 936x623 (623 is odd). `be_trai.webp` is 1300x1300 (1300 mod 8 = 4), and its 1.69 MP also exceeds `source_max_pixels` of 1,572,864. Nothing in the edit path pads or resizes the source. | [C] `correction_pipeline.py:864-871` (`admits`), `:897-898` (`source_geometry_unsupported`); `candidate_coordinator.py:3493-3501` (treated as a route refusal); `r3-gen-8gb-correction.example.yaml:231,286,344,397,462,519,601,798,950,1151` (multiples); `flux2_editor.py:589-597`; `edit_e2e_service.py` has no resize (grep). Padding or normalisation appears only in smoke and qualification modules (grep). | All 28 edit rows in III and V.a-c end before any editor call. V.d uses 1024x1024 generation outputs and is admitted. The expected terminal is a non-pass with `source_geometry_unsupported` [A: the exact terminal state after every route refuses is not traced]. |
| H2 | **Edits get no references.** | [C] `correction.references.mode: "off"` in `r3-gen-8gb-correction.example.yaml:2315-2316`, dev `:2354` and H200 `:1214`. The driver sends `explicit_reference_ids=()` (`edit_e2e_service.py:300-313`). | Decision 342 ("ambiguous edits decided from reference knowledge") is impossible today. |
| H3 | **A keyword with no approved record makes generation text-only with no cap.** `no_match_above_threshold` is a no-reference reason, not a cap. | [C] `auto_reference_evidence.py:100-102` vs the cap map `:86-99` and `cap_reasons_for` `:618-637`. | Culture, insignia and landmark requirements can reach `completed` judged only by what the VLM remembers. `docs/retrieval.md:26` says remembered knowledge is not a substitute for an approved source. **PM question Q1.** |
| H4 | **The 16 database folders cannot be imported.** | [C] `knowledge_curator_import.py:103` (catalogue columns), `:117-121` (licence allowlist CC0 or CC-BY(-SA) only, otherwise `unknown_license`), a publisher host rule is required (`unknown_publisher`), and `infor.txt` has no field (`references.py:165-171`). | Together with H3, every keyword case runs text-only. |
| H5 | **A numeral inside a keyword refuses the keyword.** | [P] "Landmark 81", "landmark81", "landmak81" and "랜드마크81" give `numeral`, and the subject check gives `subject_character`, which is never waived. "越南五身袄" gives `numeral` (五). | Landmark 81 is never retrieved, in any spelling or language. |
| H6 | **One policy per run.** | [C] `edit_e2e_service.py:84-88` (`EditRequestSettings` is plan-level). | Per-case permissions need separate plans. |

## 1. Shared flow facts (cited once, used by the table)

**Generation flow (G).**
- Entry point: `scripts/r3_e2e/run_generation_e2e.py --config <profile> --plan <generation plan>` (`:1907-1909`), which runs the generation jobs.
- Stages: accepted → planning → retrieving → enhancing → generating → verifying → (correcting) → terminal. Only `_terminal_for_verdict` writes `completed` (`generation_pipeline.py:846-875`).
- Request fields are limited to prompt, enhanced_prompt, n, generator_id, seed and allow_cloud (`generation_jobs_api.py:49-58`). There is no size, aspect ratio, input image or user reference.
- Size is fixed by the generator profile: `size: 1024x1024` (`image_generation.py:216`, `r3-gen-8gb.example.yaml:1822`).

**Planner.**
- The Qwen VLM builds the ledger. Haiku escalation applies only after a Qwen failure (decision 340).
- Ledger kinds (`audit_plan.py:45-53`) are entity, attribute, count, identity, relation, event, global and negative.
- The brief asks for style, text, viewpoint and background kinds, which do not exist. They map as follows [A]:
  - style, viewpoint and background map to GLOBAL (background may also map to ENTITY);
  - quoted text maps to IDENTITY (`prompts/vlm/requirement-planner.md:5`).

**References (generation).**
- The path is keyword gate → FTS5 plus dense search → REF-VERIFY (R-250).
- With no approved record, the result is no reference and no cap (H3, H4).
- Under a committed profile, retrieval is off.

**Verifier (generation).**
- VLM acceptance, with escalation to Claude verification for counts as configured.
- COUNT gives `completed_unverified` because `count_verification.use: qualify_only` (correction example, around lines 2300-2347; R-073, R-256).
- A NEGATIVE clause that is not proven negation-free caps `auto_reference_negation_scope_unproven` (`auto_reference_evidence.py:113-117, 631-634`).

**Edit flow (E).**
- Entry point: the same driver with an `r3-e2e-edit-plan/1` plan, which goes to `edit_e2e_service.py` and then the durable correction automatic pass.
- The request is CorrectionRequest 0.5 with no enhanced prompt and no references (`edit_e2e_service.py:300-313`).
- A pass is read only from the stored automatic disposition (`edit_e2e_service.py:14-17`). A pause for review is settled and never waited on (`:15`).

**Permissions (E).**
- `audit_plan.py:764-805`:
  - GLOBAL needs `allow_global_edit`;
  - INTERACTION, RELATION and RESHAPE_POSE need `allow_layout_change`;
  - RESHAPE_POSE also needs `allow_pose_change` plus a placement region;
  - a placement region needs approval.
- ATTRIBUTE, ADD, REMOVE and REPLACE need no flag at all.
- The example policy (`r3-gen-8gb-correction.example.yaml:2011-2023`) sets pose, layout and global to true, `allow_partial_result: false` and `placement_approval: review_required`, so an ADD placement pauses for review.
- `max_edit_rounds: 2`.

**Deliverable.**
- Only a pass sets `deliverable` (`generation_pipeline.py:3339`). Over HTTP, a job without one gets 409 `job_has_no_deliverable` (`:1629-1664`).
- The in-process driver writes the selected candidate as `deliverable.<ext>` even on a non-pass (`run_generation_e2e.py:844-849`), with no "not passed" label in the file name.

Outcome vocabulary:
- **pass-eligible**: no structural blocker; the VLM verdict decides.
- **unverified**: structurally capped at `completed_unverified`.
- **unsupported**, **refused**, **review**: a review pause, which is a non-pass.
- **failure**.

## 2. (a) Case table

Abbreviations:
- Kinds: E = entity, A = attribute, C = count, I = identity, R = relation, Ev = event, Gl = global, N = negative.
- Refs: "none (H3)" means no approved record, so the case is text-only and uncapped. "kw-refused" means the keyword gate refused it [P].

### II. note.txt generation (flow G for all)

| Case | Prompt (short) | Kinds needed | Perm. | Refs today | Verifier / expected outcome (deciding line) |
|---|---|---|---|---|---|
| II.1 | áo ngũ thân + "eating bo" (= phở bò, dec. 340) | E person; I áo ngũ thân; Ev eating; E/I phở bò | n/a | none (H3). "bo" hits `negation_cue` but a ledger CueWaiver can lift it [P] | Pass-eligible. Risk: the planner must read "bo" as phở bò, and identity is judged from VLM memory (H3). `_terminal_for_verdict` `generation_pipeline.py:846-875` |
| II.2 | anime girl, Vịnh Hạ Long | E; Gl style; Gl/I background landmark | n/a | none (H3) | Pass-eligible. Same line |
| II.3 | girl on the beach | E; Gl background | n/a | none needed (no keyword) | Pass-eligible |
| II.4 | lục quân spring-summer outfit on Cầu Vàng | E; I uniform; I/Gl landmark | n/a | none (H3). "cau vang" without diacritics hits a liftable `negation_cue` [P] | Pass-eligible; the uniform is unverifiable against a standard (H3) |
| II.5 | man, shirt, khăn đóng | E; A shirt; I khăn đóng | n/a | none (H3) | Pass-eligible |
| II.6 | girl, Landmark 81 | E; I/Gl landmark | n/a | kw-refused `numeral` (H5) | Pass-eligible text-only [A: no cap if the refused keyword is recorded as excluded; `query_unsupported` would cap `auto_reference_retrieval_unavailable` per `auto_reference_evidence.py:90`] |
| II.7 | bird past landmark81 | E bird; R past; I landmark | n/a | kw-refused (H5) | As II.6 |
| II.8 | áo tứ thân girl smiling at ngũ thân man, khăn đóng, fan | E×2; I×3; A fan; R/Ev smiling-at | n/a | none (H3) | Pass-eligible, or unverified if the planner emits COUNT for "a girl … a man" [A]; `qualify_only` profile |
| II.9 | tag style "A boy, banh bot loc, solo, shirt" | E; C solo = 1; I bánh bột lọc; A shirt | n/a | none (H3) | **Unverified** if "solo" becomes COUNT [A]; `count_verification.use: qualify_only` |
| II.10 | peaceful Vietnamese village | Gl scene | n/a | none needed | Pass-eligible |
| II.11 | lục quân soldier at a hầu đồng festival | E; I uniform; Gl/Ev festival | n/a | none (H3) | Pass-eligible (H3 risk) |
| II.12 | shirt with lục quân quân hiệu | E; A shirt; I insignia | n/a | none (H3) | Pass-eligible. Insignia correctness needs an approved source (`docs/retrieval.md:26`) → **false-pass risk** (Q1) |
| II.13 | Hạ Long at dawn | I/Gl landmark; Gl time | n/a | none (H3) | Pass-eligible |

### IV. extra_cases.txt generation (flow G for all)

| Case | Prompt (short) | Kinds needed | Perm. | Refs today | Verifier / expected outcome |
|---|---|---|---|---|---|
| IV.1 | beef noodle soup (English synonym) | E/I phở bò | n/a | none (H3; dense synonym match untested because there is no record) | Pass-eligible |
| IV.2 | Golden Bridge, nobody on it | I/Gl landmark; N people | n/a | none (H3). "nobody" is never lifted [P] | Pass-eligible, or **unverified** via the negation-scope cap `auto_reference_evidence.py:631-634` [A: depends on the ledger] |
| IV.3 | white áo dài girl cycling; no ngũ thân | E; I/A áo dài white; Ev cycling | n/a | none. Risk once records exist: dense search could rank the ngũ thân record (`min_dense_cosine`); REF-VERIFY must reject it | Pass-eligible |
| IV.4 | ngũ thân man without khăn đóng | E; I; N khăn đóng | n/a | none; the negated keyword must not be retrieved | Pass-eligible, or unverified (negation-scope cap) |
| IV.5 | 3 phở bò + 1 bánh bột lọc plate on the left | C×2; I×2; R left | n/a | none (H3) | **Unverified** (`qualify_only`) |
| IV.6 | five field-uniform soldiers | C 5; I uniform | n/a | none (H3) | **Unverified** |
| IV.7 | landmak81 typo, night, rain | I landmark; Gl time and weather | n/a | kw-refused (H5) | Pass-eligible text-only (as II.6) |
| IV.8 | Hạ Long, no boats, foggy | I/Gl; N boats; Gl weather | n/a | none (H3) | Pass-eligible or unverified (negation scope) |
| IV.9 | young man in áo tứ thân (follow the user) | E male; I garment | n/a | none | Pass-eligible. Risk: the verifier "corrects" the cultural crossing [A] |
| IV.10 | woman in ngũ thân nữ with khăn đóng | E; I×2 | n/a | none (H3) | Pass-eligible |
| IV.11 | Landmark 81 seen from Golden Bridge (impossible) | I×2; R/Gl viewpoint | n/a | Landmark 81 kw-refused; Golden Bridge none | Pass-eligible. There is **no clarification mechanism** (grep "clarif" in src: none) → false-pass risk (R-260) |
| IV.12 | watercolour Hạ Long with Hòn Trống Mái | Gl style; I×2 | n/a | none (H3) | Pass-eligible |
| IV.13 | chibi boy in lục quân dã chiến, saluting | Gl style; I uniform; Ev pose | n/a | none (H3) | Pass-eligible |
| IV.14 | Đông Hồ painting: áo tứ thân girl selling bánh bột lọc | Gl style; I×2; Ev selling | n/a | none (H3) | Pass-eligible |
| IV.15 | sign "Phở Bò Gia Truyền" | E sign; I quoted text (`requirement-planner.md:5`) | n/a | none. "Phở Bò" hits a liftable negation cue [P] | Pass-eligible. There is no text/OCR check beyond the VLM (feature 4) |
| IV.16 | 9:16 Tết poster, couple in ngũ thân nam/nữ on Cầu Vàng | Gl aspect; C 2 [A]; I×3 | n/a | none (H3) | **Unsupported aspect**: no size field (`generation_jobs_api.py:49-58`), size fixed at 1024x1024 (`r3-gen-8gb.example.yaml:1822`). The result is a square image. Unverified if COUNT is emitted |
| IV.17 | close-up of the army sleeve patch | Gl viewpoint; I insignia | n/a | none (H3) | Pass-eligible; false-pass risk (Q1) |
| IV.18 | old man in khăn đóng eating phở | E; A age; I×2; Ev | n/a | none (H3) | Pass-eligible |
| IV.19 | cat next to phở | E×2; R next-to | n/a | none (H3) | Pass-eligible |
| IV.20 | Hà Nội street, morning (no random refs) | Gl scene/time | n/a | Any keyword finds no record, so no refs, no cap; this satisfies "no random references" | Pass-eligible |
| IV.21 | two girls with per-person colours, Hạ Long | C 2; A bound per person; I | n/a | none (H3) | **Unverified** (`qualify_only`) |
| IV.22 | Chinese prompt | per content | n/a | "越南五身袄" kw-refused `numeral` (五) [P] | **Planning-failure risk**: N029 recorded a zh catch-all excerpt failure; zh is absent from `configs/languages/numerals.json`. A Haiku escalation applies after a Qwen failure |
| IV.23 | Japanese prompt | per content | n/a | ハロン湾 and 闘鶏岩 admitted [P]; none (H3) | Pass-eligible (ja numerals enabled) |
| IV.24 | Korean prompt | per content | n/a | 랜드마크81 kw-refused [P] | Pass-eligible text-only |
| IV.25 | French prompt | per content | n/a | "Pont d'Or de Da Nang" and "tenue de campagne" admitted [P]; none (H3) | Pass-eligible |
| IV.26 | Thai, three bowls of phở | C 3; I | n/a | เฝอเนื้อ admitted [P]; none (H3) | **Unverified** (`qualify_only`) |

### III. note.txt edit (flow E; all three sources are geometry-refused, H1)

The deciding lines for every III and V.a-c row are `correction_pipeline.py:897-898` and `candidate_coordinator.py:3493-3501`. The permission column records what would be needed once H1 is fixed.

| Case | Edit (short) | Kinds / ops needed | Permissions (code today) | Refs | Expected outcome |
|---|---|---|---|---|---|
| III.a.1 | woman in áo dài outdoors (already true) | none (no-op) | none | none (H2) | Pass-eligible via `UNCHANGED` **only if** the audit precedes route preflight [A]; otherwise refused (H1) |
| III.a.2 | áo tứ thân, on Cầu Vàng | REPLACE garment; GLOBAL background | `allow_global_edit` (true) | none (H2): the garment identity is unverifiable | **Refused** (H1) |
| III.a.3 | main character in áo dài at a hầu đồng festival | GLOBAL scene; keep identity | global | none | Refused (H1) |
| III.a.4 | holding bánh bột lọc | ADD + INTERACTION | layout; placement approval `review_required` | none | Refused (H1); after the fix, a **review** pause |
| III.a.5 | indoors | GLOBAL background | global | none | Refused (H1) |
| III.b.1 | anime boy, shirt, red shoes | GLOBAL style; ATTRIBUTE ×2 | global; **no style change kind** (R-259) | none | Refused (H1) |
| III.b.2 | army field uniform | REPLACE garment | none needed (ATTRIBUTE and REPLACE are unflagged; `audit_plan.py:764-805`) | none (H2) | Refused (H1) |
| III.b.3 | shirt with army patch on the shoulder | ADD insignia | placement review | none | Refused (H1) |
| III.b.4 | hat and shirt, watching Hòn Trống Mái in Hạ Long | GLOBAL background; RELATION gaze | global, layout | none | Refused (H1) |
| III.b.5 | same, from a boat | GLOBAL viewpoint/background | global; **no viewpoint kind** | none | Refused (H1) |
| III.c.1 | three girls and a boy in the middle | IDENTITY/gender change of one person; C 4 | **no change-kind permission** (R-259) | none | Refused (H1); then unverified (COUNT) |
| III.c.2 | three girls in field uniform, boy in ngũ thân + khăn đóng | REPLACE ×4; gender change | as III.c.1 | none | Refused (H1) |
| III.c.3 | two anime girls | style GLOBAL; C 2 (drop 2? ambiguous) | global; no count kind | none | Refused (H1). Ambiguous; **no clarification path** |
| III.c.4 | three men and one old man | gender + age change ×4; C | no change kind | none | Refused (H1) |

### V. extra_cases.txt edit (flow E)

| Case | Edit (short) | Kinds / ops | Permissions | Refs | Expected outcome |
|---|---|---|---|---|---|
| V.a.1 | remove the bouquet | REMOVE | none | none | Refused (H1) |
| V.a.2 | áo dài to red | ATTRIBUTE | none | none | Refused (H1) |
| V.a.3 | bouquet → nón lá | REPLACE + INTERACTION | layout | none ("nón lá" hits a liftable negation cue [P]) | Refused (H1) |
| V.a.4 | age to 60, keep identity | ATTRIBUTE age; keep I | **unflagged today**: an identity-altering edit passes as ATTRIBUTE (R-259 gap) | none | Refused (H1) |
| V.a.5 | multi-round on III.a.2: hầu đồng ceremony | GLOBAL | global | none | **Blocked**: III.a.2 produces no output (H1). The second plan's source must bind its digest (`plan_source_digest_mismatch`) |
| V.b.1 | remove the Bernie logo (watermark) | REMOVE text/logo | none; no `watermark_removal` kind | none | Refused (H1). After the fix: `max_edit_rounds: 2`, not single-attempt, and no leaked-text check (features 4, 11) |
| V.b.2 | boy holding a small bowl of phở | ADD + INTERACTION | layout; placement review | none | Refused (H1) → review |
| V.b.3 | boy in a shirt (already true) | no-op | none | none | As III.a.1 |
| V.b.4 | boy without the hat | REMOVE | none | none | Refused (H1) |
| V.b.5 | Spanish: shoes to red | ATTRIBUTE | none (es numerals enabled; placement guard is `[en]`, `r3-gen-8gb-correction.example.yaml:1465`, but this case needs no placement) | none | Refused (H1) |
| V.c.1 | add a fifth person on the right | ADD; C 5 | placement review | none | Refused (H1); then review, then unverified |
| V.c.2 | camo-tee girl into field uniform | REPLACE garment | none | none (H2): identity unverifiable | Refused (H1) |
| V.c.3 | remove the red-haired girl | REMOVE person; C 3 | none | none | Refused (H1); then unverified (COUNT) |
| V.c.4 | middle two holding hands | INTERACTION + RESHAPE_POSE | pose + layout + placement | none | Refused (H1); then review |
| V.d (II.1) | re-edit II.1 output if wrong | per defect | per op | none (H2) | **Admitted geometry** (1024x1024; multiple 32; ≤1,572,864 px). Pass-eligible; runs only if II.1 is wrong |
| V.d (II.5) | re-edit II.5 output | per defect | per op | none | As above |
| V.d (II.9) | re-edit II.9 output | per defect | per op | none | As above; unverified if COUNT "solo" is kept |

The table has 13 + 26 generation rows, plus 14 + 17 edit cases (V.d counted as one case with three sources, giving 70 rows).

## 3. (b) Feature-gap list (R-259, R-260)

| # | Feature | Status today | Smallest fitting design | Risks |
|---|---|---|---|---|
| 1 | Generalised change-kind permissions (R-259) | **Partial.** Three flags only (`contracts.py:101-122`; `audit_plan.py:764-805`; runtime `correction_runtime.py:1988-1990`; generation→correction `generation_correction.py:216-218`; config `config.py:5449-5451, 8084-8086`). ATTRIBUTE, ADD, REMOVE and REPLACE need no permission, so age, gender, identity, style and text changes are unflagged | A closed `ChangeKind` enum matching the R-259 list. A required policy field `allowed_change_kinds` (per target or whole image) replaces the three flags in a new additive schema version. The planner tags every EditOperation; the audit refuses a kind not allowed (`change_kind_not_permitted`); an unknown or untagged operation is refused (fail-closed) | Wire-schema migration (0.5 clients); the 2B planner mis-tagging kinds (fail-closed means more refusals); support-assembly call sites `support_assembly.py:704, 770, 826, 1286` |
| 2 | Prompt authorises the change kind it names, under a configured ceiling (R-259) | **Missing** | The ledger records `requested_change_kinds`, each bound to a verbatim prompt excerpt (as existing excerpts are). Effective permissions = requested ∩ the profile ceiling `change_kind_ceiling` (required, no default). A kind not named in the prompt stays denied | Permission expansion through injected prompt text (mitigated by the excerpt binding and the ceiling); the planner missing a named kind leads to refusal, not expansion |
| 3 | Reference subject crop + text/watermark masking | **Missing.** `STANDARD_PROHIBITED_TRANSFERS` is declarative only (`references.py:271-287`; used at `knowledge_curator_import.py:293, 884`). `reference_downscale.py` fails closed and never crops. FLUX references are centre-cropped or padded to the first reference's size (N032) | Curator-time annotations on the record: `subject_box` and `masked_regions` (proposed by SAM3 text concepts or the VLM, approved by the user with the record). At runtime the reference is cropped and its masked regions filled before sending, with derived-image hashes bound in the bundle | A detector miss leaks a watermark (backstopped by feature 4); this does not touch output pixels, so pixel integrity is unaffected |
| 4 | Output check for leaked text/logos | **Missing** (no OCR or logo check in the verifier; grep) | A verifier check: the VLM and/or SAM3 "text"/"logo" concepts on the candidate. Any text or logo not bound to a TEXT/IDENTITY requirement fails the case; an unreadable result is unverified, never a pass | The 2B VLM is weak at OCR, so many results will be unverified; this check is necessary but not sufficient |
| 5 | User-uploaded request-scoped refs; refs + input ≤ cap (R-260) | **Missing.** The generation request has no field (`generation_jobs_api.py:49-58`). The edit driver sends `explicit_reference_ids=()` (`edit_e2e_service.py:300-313`). `explicit_reference_ids` holds only registry ids (`contracts.py`, `_CorrectionRequestBase`) | A request field `user_references[]` (bytes digest, label, target requirement), stored request-scoped in the job store, never in the knowledge registry. A profile field `max_total_images`, default the route `max_reference_images` + 1 (decision 342). The references still pass REF-VERIFY and the transfer rules | Rights and retention of uploads; the request-size bound; the cap check must count the input image |
| 6 | Best image labelled "not passed" + clarification question (R-260) | **Partial.** The in-process driver writes the selected candidate even on a non-pass (`run_generation_e2e.py:844-849`), but the file name carries no label. HTTP returns 409 (`generation_pipeline.py:1629-1664`). There is no clarification path | A record field `best_effort {candidate, label: "not_passed", reasons}` beside `deliverable` (`deliverable` stays pass-only, `generation_pipeline.py:3339`), plus a separate route. The planner emits `ambiguities[]` bound to excerpts, giving a question only when non-empty; it never changes the terminal state | A consumer mistaking best-effort for a pass (separate field and route); over-asking by a weak planner |
| 7 | Many prompt languages | **Partial.** Numerals cover vi, id, ru, de, es, pt, it, fr, th, ko, ja (`configs/languages/numerals.json`; en assumed built in [A]); `keyword_gate.json` prepositions cover 8 languages; 22 keyword scripts; placement guard `[en]`; zh absent; N029 zh planning failure | Add zh (and others) as language-table rows, plus per-language fixtures; extend `placement_semantic_guard.supported_languages` through the profile. Rely on the existing Haiku escalation after a Qwen failure | CJK numerals inside names refuse keywords (H5); 2B multilingual weakness |
| 8 | Default 1024, configurable; edits keep aspect (R-260) | **Partial.** Generation size is a profile value (`image_generation.py:216`; `r3-gen-8gb.example.yaml:1822`) with no per-request aspect (IV.16). Edits keep the exact source size (`openai_images_editor.py:1355-1364`; `require_same_size`), but **non-multiple sources are refused** (H1) | (a) A request `aspect_ratio` mapped to a size by a profile table under `geometry_multiple`/`max_side`. (b) An edit working canvas: pad to the next admitted multiple, with the pad excluded from the edit mask and from preservation scoring, then crop back exactly and hash-bind the transform. No resampling of source pixels. Sources over `max_pixels` need an explicit, recorded profile choice (downscale with labelled output) or refusal | Pixel integrity: the pad and crop must be visible in evidence and never hide reinsertion; aspect support differs per generator |
| 9 | Retrieval + bulk import with approval batches, tens of thousands of keywords (R-260) | **Partial.** FTS5 plus exact cosine retrieval exists (`docs/retrieval.md:22`). Import has `max_rows` as a profile value (1000 in the example). `decide` takes `--group`/`--record` with a PIN (`knowledge_curator_cli.py:88-118`); there is no batch unit | An import batch id; `pending --batch` with a thumbnail and summary page; `decide --batch <id>` by the human curator with a PIN (decision 267: agents never approve); incremental index staging | Mass approval without inspection (the summary page mitigates it); exact-cosine scale at 10^4-10^5 vectors is untested [A]; the embedding Vietnamese benchmark is unrun (`docs/retrieval.md:30`) |
| 10 | Optional named-person likeness block, default off (R-260) | **Missing** (grep: no likeness or named-person handling) | A required profile field `likeness.block_named_persons` (committed value false). The planner flags a `named_person` on IDENTITY; when the block is true the request is refused with `named_person_likeness_blocked`. Hard safety invariants are unchanged | A planner miss makes this best-effort, not a safety control; it must be documented as such |
| 11 | Single-attempt watermark removal (R-260) | **Partial.** REMOVE exists; `execution.max_edit_rounds: 2` is plan-wide | A per-change-kind round cap in the profile (`max_rounds_by_change_kind.watermark_removal: 1`), which needs feature 1; the verifier uses feature 4 on the region | Without feature 4 a watermark remnant can pass |
| 12 | Full-flow latency (R-260) | **Partial.** Driver `timing.json` `driver_wall_seconds` (`run_generation_e2e.py:627-642`); edit `stage_timings`; `method_comparison.py` p50/p95. There is no per-case comparison with the targets | A report step reading each case's `timing.json` against profile `latency_targets` (8 GB reported, H200 gate), stating cold-load inclusion | Cold model loads dominate on 8 GB |
| 13 | HTML report: automatic, PM/agent and user verdicts (R-260) | **Missing.** `generate_label_page.py` is blind A/B and `automatic_add_review_page.py` is ADD-only | A static page from a run folder: source, final, best-effort and candidates; the automatic verdict and reasons from `terminal.json`; the PM/agent verdict from a separate JSON; the user verdict as a form exporting JSON | The agent verdict must be visibly distinct from the automatic one; private images stay under `runs/` |
| 14 | Import 16 `database/` folders with `infor.txt` (R-258) | **Missing path.** Catalogue columns `file, concept, aliases, source_url, author, license` (`knowledge_curator_import.py:103`); licence allowlist (`:117-121`); publisher rule required; no description field (`references.py:165-171`); the `depicts` value is the label (`knowledge_curator_import.py:911-912`), though `knowledge_text_projection.py:48` defines it as free text; one palette PNG in `quan_hieu_luc_quan` | A converter from `infor.txt` folders to the catalogue: concept = first line; description = the rest into `depicts` (or a new `description` field) so it reaches the text projection. Records stay drafts; the user approves the batch (feature 9). **Licence:** the images are scraped with no CC licence, so the current gate refuses them. Any new rights class is a user policy decision (Q2), not an agent change | Copyright; palette-image decode; the description is in Vietnamese while the embedding quality is unbenchmarked |

Extra gaps found (not in the brief's list):
- **G-A:** geometry (H1, folded into feature 8).
- **G-B:** no committed profile combines retrieval auto, correction after-generation and enhancement on, as decision 343 requires.
- **G-C:** an uncapped no-record keyword (H3, Q1).
- **G-D:** edits get no references (H2, against decision 342).
- **G-E:** the requirement-kind vocabulary lacks style, text, viewpoint and background (mapping only).
- **G-F:** one policy per plan (H6).

## 4. (c) R-IDs and tests that would change

| Gap | R-ID | Existing tests to change or extend |
|---|---|---|
| 1, 2, G-E | R-259 | `tests/unit/test_audit_plan.py`, `test_contracts.py`, `test_config.py`, `test_correction_runtime.py`, `test_generation_correction_adapter.py`, `test_a3_synthesized_placement.py` (all reference `allow_global_edit`); planner: `test_planner_contract_v3.py`, `test_planner_wire_schema.py`, `test_generation_planner.py` |
| 3, 4, 11 | R-258, R-260 | `test_knowledge_curator_import.py` (`STANDARD_PROHIBITED_TRANSFERS`), `test_auto_references.py`; the verifier tests would be new |
| 5 | R-260 | `test_generation_jobs_api.py`, `test_generation_jobs.py`, `test_edit_e2e_service.py`, `test_r3_e2e_edit_driver.py`, reference budgets (`test_auto_references.py`, `tests/config_factories.py`) |
| 6 | R-260 | `test_generation_jobs_api.py` and `test_generation_http_client.py` (`job_has_no_deliverable`), `test_r3_e2e_generation_driver.py`, `test_r3_e2e_generation_http.py` |
| 7 | R-260, R-258 | `test_language_tables.py`, `test_count_numerals.py`, `test_generation_keyword_gate.py`, `test_generation_keyword_scripts.py`, `test_generation_number_sense.py`, `test_r3_semantic_attestation.py` (`supported_languages`) |
| 8, G-A | R-260 | `test_image_generation.py`, `test_composite_transforms.py:354`, `test_images_edit_mock_contracts.py:627`, `test_openai_images_route_fields.py:418` (`source_geometry_unsupported`), `test_contracts.py` and `test_r3_e2e_edit_driver.py` (`require_same_size`) |
| 9, 14 | R-258, R-260 | `test_knowledge_curator_import.py`, `test_knowledge_curator_review.py`, `test_knowledge_curator_pin.py` |
| 10 | R-260 | new tests only (no existing code path) |
| 12 | R-260 | `test_stage_timings.py`, `test_method_comparison.py`, `test_r3_e2e_edit_driver.py` |
| 13 | R-260 | `test_e2e_label_tooling.py`, `test_automatic_add_review_page.py`, `test_automatic_add_page_write.py` |
| G-B, G-D | R-258, R-260 | profile tests in `test_config.py`; `test_auto_reference_execution.py` |
| G-C (H3) | R-258 (gate unchanged; PM decision) | `test_auto_references.py` and the auto-reference evidence tests (`cap_reasons_for`) |
| G-F | R-259 | `test_edit_e2e_service.py`, `test_r3_e2e_edit_driver.py` |

## 5. Checks, not_run and open questions

**Checks run.**
- Read-only greps and reads, as cited.
- Two CPU probes of the pure keyword-gate functions:
  - `kw_probe.py`: `keyword_refusal`, `generation_subject_refusal`;
  - `cue_probe.py`: `denial_cues`, run after `configure_language_data_root(project_root)`.
- The probe scripts were deleted at handoff; their results are recorded in H5 and the table.

**not_run.**

| Item | Reason |
|---|---|
| Any pipeline, planner, VLM or editor run | Read-only brief: no GPU, network or paid calls |
| Knowledge store contents | Runtime data, not inspected (unknown 2) |
| Terminal state after all routes refuse geometry | Traced to the route-refusal predicate only, not to the job terminal |
| The audit-versus-preflight order for no-op cases | Not traced (unknown 4) |
| pytest | No code changed |

**Questions for the PM.**
- **Q1.** Should a trusted IDENTITY keyword (garment, insignia, landmark) with no approved record cap the job (for example `completed_unverified`), instead of passing on the VLM's memory (H3; `docs/retrieval.md:26`)? Today it is uncapped.
- **Q2.** The database images carry no CC licence, so import is refused. Does the user want a new, explicitly user-declared rights class for R&D-only records? That is a user policy decision, not a gate an agent may relax.
- **Q3.** Should H1 be fixed by pad-and-crop working canvases (feature 8b) before the GPU run? Without it, 28 of the 31 edit rows cannot run.

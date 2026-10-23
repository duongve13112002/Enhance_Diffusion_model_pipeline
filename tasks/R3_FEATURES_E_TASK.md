# R3 Batch E: approved but unbuilt features before the first Vast rental

Role: planner (read-only Step 0, decision 336). Date: 2026-10-23. Nothing was edited, run or called except this new file.
Inspected: root tree `f41597a0` and, because it is 4 commits ahead, the PM integration worktree `r3-merge-20261023` (`b572aa55`). Every `file:line` below is from `r3-merge`; the 4 extra commits touch object-fit, not these rows.
Decisions: 298d (user, in row 298: "Tui nghĩ nên làm trước nha để test 1 lần luon tui có nói rùi mà"), 475 ("các việc còn lại tui nghĩ cũng cần làm ko để backlog nha"). The text of 489 is not in any file under `tasks/` (rows 465-475+ are still queued for `DECISIONS_INDEX`, queue item 6); I use the brief's wording: "the first rental contains every approved feature". Recall DB not built (build writes a file); I read the decision rows directly.

## Step 0

### 1. Unknowns and failure modes
- **Hidden prerequisite not on the list.** `input_image`, `user_references` and `text_check` are validated, digest-bound and stored, but admission refuses any non-null value: `generation_pipeline.py:418-426` (`SUPPORTED_REQUEST_FIELDS = {aspect_ratio, size}`), `:1981-1991` (`<field>_unsupported`), `:2012-2016` (mode validated only); `docs/generation-pipeline.md:151` ("Declared but not consumed yet"). Rows 352, 346, 349 and 348 all need these consumers. Without them the rental tests no edit-canvas, no user reference and no text check. They are approved work (R-260, decision 342) and queue item 1-10 does not name them (`.tmp/pm-state/queue.md`; no hit for P1/P5/P8/P17 in IMPLEMENTATION_PLAN or STATUS). I treat them as in scope of batch E.
- **Config merge hot spot.** `config.py` (about 13k lines) is touched by almost every row; parallel batches must add settings blocks in separate regions and the PM merges them serially.
- **Running branch overlap.** Row 458 is already S6 of `R3_VLM_NEUTRAL_TASK.md:93,310` (branch `r3-vlmn-r3-20261023`, not merged, `OcrSettings.reader` still `Literal["surya","paddleocr_vl","vlm"]` at `config.py:6041` in both trees). Building it here would conflict with `config.py` and `ocr_vlm_reader.py`.
- **Decision conflict (349 vs decisions 55 and 59).** 349(4) says a reference too large under `None` refuses the job with no automatic shrink; `GenerationReferenceSendSettings` (`config.py:9421-9447`) downscales silently to `max_pixels`. See question Q5.
- **Data unknown.** `data/requirement_experiment/database/*/infor.txt` shows no variant marker in the one folder I grepped; the per-image variant line format of 357 must be read from all 16 folders in the research step before code.
- **Weak planner.** 2B planner mis-tagging (likeness flag, place landmark, change kinds) fails closed into more refusals, never into more permission.

### 2. Questions (ranked; each checked against rows 346-358, 401, 458, 475 and R-259..R-266, none already answered)
- **Q1 (R-259 scope).** Is R-259 code in the first rental, or plan only? Recommendation: plan only; the rental runs with the three flags (`allow_global_edit` and the pose/layout flags). The row says "plan for user review" and the plan was never shown, so code now would build an unapproved wire-schema change. Example: "đổi cô gái thành cụ già" is refused today (no age change kind, gap audit III.c.1); with R-259 it passes under `change_kind_ceiling`; without it the case is reported refused.
- **Q2 (352 scoring).** Do `reference_as_canvas` outputs count in the headline T1/T4, or form a separate labelled arm? Recommendation: separate arm, not in T4 (preservation is against the reference photo, not the user's input). Example: prompt "người đàn ông đứng trên thuyền ở Vịnh Hạ Long" with a Hạ Long photo as canvas: output is that photo plus the man, labelled "reference used as canvas".
- **Q3 (347 pair).** May one of the two confirmers be a budgeted cloud VLM on 8 GB, where only one local VLM fits? Recommendation: yes (profile list of at least 2 distinct provider/model ids, labelled "verified by model memory, no reference", cloud calls on the existing ledger); H200 uses two local. Example: keyword with no record: Qwen says yes, Haiku says yes -> pass; Qwen yes, Haiku no -> `completed_unverified`.
- **Q4 (346 strict text).** Strict definition: Unicode NFC, then byte-exact (case, diacritics, spacing, punctuation count)? Recommendation: yes, one definition shared by all readers; lenient = NFKD fold of diacritics, case, spacing, punctuation, letter errors still fail. Example: requested "PHỞ BÒ", read "Phở bò" or "Pho bo": lenient pass, strict fail; read "Phở ba" (wrong base letter): both fail.
- **Q5 (349 vs 55/59).** With `reference_long_side: None`, does a reference above the hardware bound refuse (349(4)) or still get the existing Lanczos downscale to `max_pixels`? Recommendation: keep `max_pixels` as the hardware bound and make over-bound refuse under `None` (349 is the later decision), with a value (1536 8 GB / 2048 L40S per 352) as the only shrink path. Example: 4000 px reference, `None`: job refused `reference_too_large`; value 1536: sent at 1536, original and sent hashes recorded.

### 3. Plan and finish line
Batches (decision 481), files chosen to avoid conflicts; the PM serialises `config.py` merges.

| Batch | Rows | Main files (new modules where possible) | Size |
|---|---|---|---|
| **E1 request consumers and references** | consumers of `input_image`/`user_references` + 352, 349, 346 (edit-source long side), 351, 357 | `generation_pipeline.py`, `generation_jobs_api.py`, `generation_references.py`, `generation_reference_send.py`, `knowledge_infor_import.py`, `references.py`, `config.py` (generation blocks) | L |
| **E2 verification** | 348, 346 strict, 347 (458 consumed from VLMN S6, not built here) | new `text_check` module, new `model_memory_pass` module, `generation_keyword_gate.py`, `candidate_coordinator.py` hook, OCR client (new), `config.py` (verification blocks) | L |
| **E3 report, likeness, plans** | R-261 HTML report, 342, R-259 plan, 401 plan | new `scripts/r3_e2e/` report script (+ new module under `src`), `audit_plan.py` + `requirement_planner.py` (likeness flag only), docs/notes | M |

Order before the rental: (1) E1, because the edit and user-reference flows are untested without it; (2) E2 text consumers and 347; (3) E3 report (the user judges the round in it, R-261); (4) 342 small; (5) plans (R-259 for the user; 401 as a measurement kit entry). Cross-batch dependency: E2 cloud OCR readers wait for VLMN S6; local readers (`surya`, `paddleocr_vl`, `vlm`) do not.

Finish line for the whole batch: for each row, the tracked tests in its table row pass on the Ubuntu CI of the merge, each profile value has a committed example/profile, a non-default override test and a refusal test (missing or invalid value), the docs/notes listed in section 9 are updated once at acceptance, and the Configuration audit is filled per row. No GPU, network or paid call.

## Row by row

Status key: built / partly / unbuilt. Examples follow decision 377A (input -> expected result); the PM or user approves them before code.

### 352 reference_as_canvas
- Words: "Remainder: reference_as_canvas mode and 1536/2048 values missing"; row text: "`reference_as_canvas` only as an opt-in profile mode, default off, labelled" (also 351(3): using the reference photo as canvas "stays open, pixel integrity").
- Status: **unbuilt**. No hit in `src` or `configs` (grep over both trees). Prerequisite `input_image` consumer is refused (`generation_pipeline.py:1989`).
- Plan: profile block `generation_pipeline.reference_as_canvas.mode: off|on` (committed off); when on, a chosen reference whose scene offers a plausible standing place becomes the source image of the editor call; record the reference id and hash as `canvas_source`, and the output label "reference used as canvas"; preservation is measured against the reference; raw candidate and hashes kept (pixel-integrity rule; no paste, no hidden reinsertion). Tests: off by default refuses nothing and changes nothing; on binds hashes; missing field refused.
- Finish line: a CPU test with a synthetic reference shows the label and the `canvas_source` hash, and the digest differs from the off run.
- Config impact: `reference_as_canvas.mode`; selection rule inherits the existing reference choice (no new threshold). Labelled constants are protocol-bound.
- Examples: (a) mode off, prompt "người đứng ở Vịnh Hạ Long" -> person generated, no canvas, reference used for context only. (b) mode on -> output edits the Hạ Long photo, label shown, reference hash in the record. (c) mode on but no reference with a standing place -> falls to (a), reason recorded, no silent canvas.
- Size M.

### 347 model-memory pass mode
- Words: "optional profile mode: pass by model memory only when two independent models confirm, labelled 'verified by model memory, no reference'"; the second part (no-record keyword caps `completed_unverified`) is stated as the default.
- Status: **partly**. Cap exists (`completed_unverified`: `automatic_review.py:947`, `candidate_coordinator.py:2779`; I did not re-trace the no-record keyword path itself and rely on the row's own remainder). Model-memory mode and text-check off switch: no hit for `model_memory` anywhere; `text_check: off` is only an admission-validated value (`generation_pipeline.py:428`).
- Plan: profile block `model_memory_pass: {mode: off|on, confirmers: [provider/model ids], min_confirmers: 2}`; confirmers must be distinct and registered; off by default (decision 352: "optional, default off, Phase B"). Fable F-21 notes it cannot be discriminated on a 16-record base; build anyway per 475/489, measure in the round.
- Finish line: tests for pass, one-disagrees, one-unavailable (-> unverified), duplicate confirmer refused, label text present.
- Config impact: `mode`, `confirmers`, `min_confirmers`, per-confirmer budget from the provider registry; cloud confirmers need `allow_cloud` (VLMN rule).
- Examples: see Q3. Also: confirmers equal -> startup refusal.
- Size M. Depends on VLMN registry (provider ids) for the cloud arm.

### 351 `consistent_with` place label
- Words: "a place is verified as `consistent_with` the references and labelled place-identity unverified, unless the prompt names a distinctive landmark"; "the pipeline chooses a plausible placement and records it".
- Status: **unbuilt**. `consistent_with` appears only in `docs/note/R3-fable-pipeline-review.md`. Missing-object placement exists (R2, `automatic_placement.py`), but no place verdict kind. `L40S profile` part of the same remainder is Vast prep (`r3-vast-prep`), not mine.
- Plan: a place requirement gets verdict `consistent_with` plus label `place_identity_unverified`, except when the planner marks a distinctive landmark (then normal verify). Record the chosen placement. Closed vocabulary in the verifier result; no free text.
- Finish line: tests for landmark present/absent, label always present on non-landmark, never promoted to `is`.
- Config impact: `place_identity.landmark_source` (planner flag) and `require_landmark_for_verified` (bool, committed true).
- Examples: "người ở Vịnh Hạ Long" -> pass-with-label `consistent_with`, identity unverified; "người trước tháp Eiffel" (named landmark) -> normal identity verification; no reference photo -> unverified.
- Size M.

### 357 variant-tag handling
- Words: "variant tags per image copied verbatim from the `infor.txt` description, confirmed by the user when approving drafts; the prompt's named variant wins, else the variant with the most approved references; a negated variant is excluded".
- Status: **unbuilt**. `knowledge_infor_import.py:96` parses keyword + verbatim description only; `references.py:70` has `EdgeType.VARIANT_OF` for records but no per-image tag. No variant selection in `generation_references.py` / `auto_references.py`.
- Plan: research first (read all 16 `infor.txt`); additive per-image `variant_tag` field in the draft (user confirms at approval, decision 267), retrieval returns one variant per keyword: named in the prompt > most approved references > refuse tie as ambiguous; a negated variant (negation judge exists: `auto_reference_negation_judge.py`) is excluded.
- Finish line: Hypothesis property test (selection is deterministic, never returns a negated variant, never mixes variants); import round trip keeps tags verbatim.
- Config impact: `variant_selection.mode`, tie rule; schema bump additive (knowledge contract version).
- Examples: "bánh bột lọc lá" -> the leaf variant; "bánh bột lọc" -> variant with most approved references, recorded; "bánh bột lọc, không lá" -> trần variant only.
- Size M.

### 342 likeness block
- Words: "Tui nghĩ vẫn làm nha (cái này tui muốn làm R&D experiment trước nhưng có optional chặn default hiện tại ko gurail nha)" -> optional configurable block, default off.
- Status: **unbuilt**. No hit for likeness/named-person handling in `src`; only prompt text `merged_vlm_contract.py:137`, `requirement_planner.py:1507`. Gap audit feature 10 agrees.
- Plan: required profile field `likeness.block_named_persons` (committed false); planner flags `named_person` on IDENTITY; when true the job is refused `named_person_likeness_blocked`. Documented as best-effort, not a safety control (hard safety invariants unchanged).
- Finish line: tests for flag false (served), true (refused), missing field refused, planner miss path documented.
- Config impact: one bool plus the example profiles.
- Examples: block off, "Sơn Tùng M-TP đứng ở Hà Nội" -> served; block on -> refused with the code; a generic "a man" never flagged.
- Size S.

### 401 bf16 measurement (plan only)
- Words: "the concept reranker (float16) and diacritics restorer (float32) move to bf16, only after a fit-set measurement shows identical restorations and no reranker rank change; any difference goes back to the user first".
- Status: **unbuilt, as expected**. Restorer dtype is checked at `diacritics_restorer_backend.py:517` (float32 admitted size); example comment `configs/services/diacritics-restorer.example.yaml:18-19`. No measurement script.
- Plan (no code now): a GPU run kind in the Vast kit that runs the fit set twice (current dtype, bf16), compares restorations byte for byte and the reranker order, writes a small report; a difference stops and asks the user. Add to the Vast task list (`r3-vast-prep`) and the VRAM accounting remainder (L40S 45 GB pool, row 401(2)). The config flip itself waits for the report.
- Examples: identical restorations and ranks -> propose the bf16 flip; one rank swap -> report to the user, no flip.
- Size S (plan and script stub in E3 docs; measurement is a GPU item).

### 348 text-check form with `min_agreeing_readers`
- Words: "profile value `min_agreeing_readers` (default 2, may be set to 1)"; "with text checking switched off, text requirements are reported 'not checked' and the case may still pass on its other requirements, labelled 'text not checked'".
- Status: **unbuilt**. No hit for `min_agreeing_readers` or the label in `src`. OCR service exists (`ocr_*.py`, 4639 lines) but nothing in the pipeline consumes it; the verdict has no text reader stage (Fable F-03 said so).
- Plan: `text_check` modes `lenient|strict|off` now consumed: a client of the OCR service(s) listed in `text_check.readers`; the requirement passes when at least `min_agreeing_readers` selected readers agree under the mode; mode off reports `text_not_checked` and does not block the case. Reader outputs and provider labelled in the record; no fallback between readers.
- Finish line: tests for agree/disagree/one-reader-down, `min_agreeing_readers` 1 and 2 and greater than the reader count (refused at load), off label, and the strict/lenient definitions (Q4).
- Config impact: `text_check.default_mode`, `readers`, `min_agreeing_readers`, per-reader service endpoint and key file (independent service rule), timeout.
- Examples: prompt shows "PHỞ BÒ" written on a sign; readers surya and paddleocr_vl read "Phở bò" and "PHO BO": lenient agree 2/2 -> pass; strict -> fail. One reader down with `min_agreeing_readers 2` -> unverified, never pass.
- Size M-L (shares the E2 batch with 346 strict).

### 458 OCR readers `gemini` and `claude`
- Words: "Về ocr thì cũng cho trong config nha chọn giữa paddle ocr, ocr model gì đó tui quên, gemini, claude, local vlm nha"; then "model ocr tui quên tên là surya đó support giùm nha".
- Status: **unbuilt, owned elsewhere.** R-266 and `R3_VLM_NEUTRAL_TASK.md:93,310` (S6, "after S5"). Today `config.py:6041` has `surya`, `paddleocr_vl`, `vlm` only; `ocr_vlm_reader.py` has no `claude` string in either tree.
- Plan: do not duplicate. Keep S6 in VLMN, ask the PM to schedule S6 before the rental, and make batch E2 read the reader id from the OCR profile so it works with all five. If VLMN is not merged before E2, E2 targets the three local readers and `gemini`/`claude` land with S6.
- Finish line (VLMN's): reader override per kind, refusal of unknown id, cloud reader needs `allow_cloud` and its own budget, no fallback, record names provider/model.
- Example: OCR profile `reader: claude` with budget 5 -> sixth call refused with the budget code; `reader: gemini` without key file -> startup refusal.
- Size M (VLMN S6), not counted in E1-E3.

### 346 and 349 open items
- 346 words: "optional default là None thì giữ nguyên ảnh còn set thì cạnh dài nhất = kích thước set kèm giữ ratio" (edit-source long side). Status: **unbuilt** (edit source is never resized; `input_image` is refused; Images Edit keeps the source size and refuses non-multiples, gap audit item 8). Plan: `edit_source_long_side: int|None`, shrink and grow allowed (the user said "set" resizes to it), ratio kept, transform hash-bound, output labelled; refuse if hardware cannot run an oversized source (347(3): limits reflect measured capacity). Example: source 4000x3000, value 1024 -> works at 1024x768 and the label says resized; `None` -> kept at 4000x3000 or refused only when the measured capacity says it cannot run.
- 346 strict-text definitions: **unbuilt** (see 348 and Q4).
- 349 words: "Tui nghĩ A nha ... a reference too large for the hardware under None refuses the job; no automatic shrink"; "one profile value for generation and edit and for knowledge-base and user-uploaded references". Status: **partly**. Related mechanism exists (`reference_downscale` pixel cap, `config.py:9421-9447`, plus `ReferenceCap` in `correction_composition.py:42`) but there is no separate long-side value and it shrinks silently. Plan: `reference_long_side: int|None` (default None, shrink only) in each profile, applied to all four reference paths by one function; committed values 1536 (8 GB) and 2048 (L40S) in the experiment profiles (352). See Q5 for the conflict. Examples: in Q5.
- Config audit rows for both: model family none; geometry (long side), device (capacity-based refusal), paths none; override test and refusal test (zero, negative, string).
- Size M (inside E1).

### R-259 change-kind permission model (plan for user review only)
- Words: "Tui nghĩ ok nhưng ngoài đời có nhiều case lắm bạn mở rộng dc ko"; "3 có"; R-259: "an explicit prompt instruction authorises the change kind it names, under a configurable deployment ceiling".
- Status: **partly**: three flags only (gap audit feature 1 cites `contracts.py:101-122`, `audit_plan.py:764-805`, `correction_runtime.py:1988-1990`; I did not re-verify those lines). `test_generation_request_v2.py:178` refuses `permitted_change_kinds` in a request (permissions are profile values).
- Deliverable now: `docs/note/R3-R259-change-kind-plan.md` (E3), one page for the user: the closed `ChangeKind` enum from the R-259 list, per-target and whole-image scope, prompt-named kinds bound to verbatim excerpts, ceiling `change_kind_ceiling` (required, no default), migration of the three flags, fail-closed on unknown/untagged operations, tests that must change (list in gap audit section 4), 5 input->result examples, and the cost. No code until the user answers Q1.
- Size S (plan); the later build is L.

### R-261 HTML three-verdict judging report
- Words (R-261): "Judging uses the HTML report with automatic, PM/agent and user verdicts"; 342(8): "an HTML report with the automatic verdict, the PM/agent review and the user verdict side by side".
- Status: **unbuilt** for the round. Existing pages are different: blind A/B `scripts/r3_e2e/generate_label_page.py`, `scripts/r3_a0/label_page.py`, `text_confirm_page.py`, ADD-only `automatic_add_review_page.py`, and the WP8 gallery `wp8_report.py`. None shows three verdicts or the T-columns.
- Plan: one static self-contained page per run folder: source, final, best-effort and candidates; automatic verdict and reasons from `terminal.json`; PM/agent verdict from a separate JSON visibly distinct; user verdict as a form exporting JSON; T1-T9 columns, per-flow tables, Vietnamese-text column (346), judge-agreement and false-pass bound (P19). Private images stay under `runs/`; escape all text; no network.
- Finish line: a CPU test renders a synthetic run with three verdicts, the page contains no unescaped input, the export JSON round-trips, a missing PM verdict shows as pending not as pass.
- Config impact: report paths under `runs/`, thresholds read from the profile `latency_targets` and R-261 values (no constants in source), pass policy per T.
- Examples: case with automatic pass, PM fail, user not yet judged -> row shows three cells, not counted as agreement; automatic pass + user fail -> counted as false pass; export JSON for 30 jobs per flow.
- Size M.

## Configuration impact (batch level; per-row details above)
Affected: reference long side, edit-source long side, canvas mode, text-check mode and readers and `min_agreeing_readers`, model-memory confirmers and `min_confirmers`, variant tie rule, place-identity landmark rule, likeness block, report paths and target thresholds. All are validated profile values with a committed example, a non-default override test and a refusal test; none is a source constant (decisions 315, 457). Retained literals are classified at handoff: label strings and wire names `protocol-bound`, none `configurable`-disguised. Configuration audit table is filled per row by the implementer (template columns).

## Not run / limits
No test, GPU, network or paid call. Lines marked "did not re-verify" come from `docs/note/R3-experiment-gap-audit.md`. The text of 489 and the recall DB were not available. Row 458 status in VLMN's branch was checked by grep for `Literal` and `claude`, not by running its tests.

---

# E1 worker section (implementer; 2026-10-23; branch `r3-features-e1-20261023`, base `b572aa55`)

PM answers applied (not re-asked): Q5 refuse under `None` with the limit from the profile; Q4 strict = NFC then exact (E2 scope, only noted); Q2 `reference_as_canvas` is a separate labelled arm, default off. Choices marked **PPUR** are "PM decision pending user review".

## Design decisions (from reading the code; evidence = file:line in this worktree)

1. **Capability.** `SUPPORTED_REQUEST_FIELDS` (`generation_pipeline.py:426`) gains `input_image` and `user_references`; `text_check` stays refused (E2). Transport, digest, store and resume of the bytes already exist (`generation_jobs_api.py:285-333`, `generation_pipeline.py:567-577`, `:2429`, `:2687`); only the consumers are missing.
2. **`user_references` = conditioning images of a self-hosted generator**, sent BEFORE the knowledge-base references (user's order; `generation_output_size.select_first_reference(user, sent)` already ranks the first user reference first, decisions 467/470). They get synthetic `GenerationReferenceRecord`s (no rights duty), their own send plan under `record["user_reference_send"]` (the KB `record["reference_send"]` document and its preflight stay byte-identical), and a combined roster 1..N. They are NOT bound to a ledger requirement (a label cannot bind semantics), so acceptance never judges them (an IDENTITY requirement stays `identity_unreferenced`-capped, fail-closed). A hosted (Gemini) generator refuses them (`user_references_unsupported_by_generator`: the hosted route stages only frozen-rights bytes). **PPUR.**
3. **`input_image` = the edit flow**: the (optionally resized) input is adopted as candidate 0 instead of generator calls (no generator call; `n` absent or 1), then the existing verification and `after_generation` correction edit it. A profile without `correction.mode: after_generation` refuses it (`input_image_requires_correction`); with `correct_when: not_passed` an input that already passes is delivered unchanged (no-op path). **PPUR.**
4. **`input_image` + `user_references` together are refused** (`user_references_with_input_image_unsupported`): the correction submission (`generation_correction.py:211-246`, `explicit_reference_ids=()`) has no transport for user references. Not built; listed under open items.
5. **349 reference long side** is `reference_send.reference_long_side` (optional int, absent = `None`, hash-stable via `exclude_if`). One pure function (`reference_downscale.planned_reference_size(..., long_side, allow_shrink)`) decides every reference size. `None`: no shrink; a reference above `reference_send.max_pixels` is REFUSED (`reference_too_large_for_hardware`, job fails) instead of silently downscaled; the size-multiple rounding (a transform, not a shrink) stays. A value: shrink to the long side, then, if the hardware bound is still exceeded, shrink on to it (the user opted into shrinking; recorded). Never enlarged. **PPUR** (the measured knowledge base has 18 of 46 images above 1 MP and 14 above 1536 px long side, so refusing after the long-side step would fail about 39% of KB references on 8 GB; `FLUX_REFERENCE_MAX_PIXELS` is 1 MP, an artifact bound).
6. **346 edit-source long side** is `request_images.edit_source_long_side` (`None` keeps the source bytes untouched; a value resizes the long side to it, ratio kept, shrink AND grow, Lanczos PNG; original and sent sha256/size are recorded and the result is the candidate). A source above the generator's `candidate_max_pixels` under `None` is refused `edit_source_too_large`.
7. **352 `reference_as_canvas`**: `request_images.reference_as_canvas: off|on` (absent = off). On, with no `input_image`/user reference and a retrieved reference whose frozen role is in the profile's `canvas_roles` -> that reference's ORIGINAL bytes (after the same `edit_source_long_side`) are the candidate of the edit flow; the record carries `canvas_source` and the label `reference_used_as_canvas`. No eligible reference: normal generation, reason recorded. Nothing is pasted back; raw and final hashes are recorded. The label is a record annotation, never a `DeliverableLabel` change (`passed` carries no reason, `deliverable_label.py:119`). **PPUR.**
8. **351 `consistent_with`**: `place_identity` block (`mode: off|label`, `reference_roles`, `landmark_names`). Signals available today are the sent reference's frozen role and the original prompt; the planner flag and the concept kind (PLACE vs LANDMARK) need a ledger/knowledge schema bump that is NOT made here. A sent reference of a listed role whose prompt names no listed landmark gets verdict `consistent_with` + label `place_identity_unverified` (record annotation, never promoted); a named landmark keeps the normal verification. **PPUR.**
9. **357 variant tags**: additive `variant_tag` on `ReferenceAsset` (absent = no field, digests stable), optional per-folder `variants.txt` in the infor import (`<image file name><TAB><tag>`, tag a verbatim NFC substring of the description), carried by `AutoBundleEntry.variant_tag`, and a pure selector (`variant_selection.py`) used by the allocator: named in the prompt > most approved references > tie rule (profile); a negated variant (its distinguishing words inside a ledger NEGATIVE requirement) is excluded. `variant_selection` block absent = off.

## Input -> result examples (decision 377A)

| # | Input | Result |
|---|---|---|
| E1 | `user_references=[a.png 4000x2250]`, no size, `reference_long_side` None, `max_pixels` 1 MP | refused `reference_too_large_for_hardware` (job `failed`, record names the reference sha256) |
| E2 | same, `reference_long_side: 1536` | planned 1536x864 then on to the hardware bound; record: original sha, sent sha, steps; output aspect follows a.png (16:9) |
| E3 | two user references, no size | send order = user 1, user 2, then KB references; roster "Image 1 shows the provided reference image."; output aspect follows user reference 1 |
| E4 | `input_image` 4000x3000, `edit_source_long_side: 1024`, correction `after_generation` | candidate 0 = 1024x768 PNG (record: original sha/size, sent sha/size, resized); verification then correction edit it |
| E5 | `input_image` 4000x3000 above `candidate_max_pixels`, `edit_source_long_side: None` | refused `edit_source_too_large` |
| E6 | `input_image` + `n: 3` | refused `input_image_n_unsupported` |
| E7 | `input_image` on a profile without `correction.after_generation` | refused `input_image_requires_correction` |
| E8 | `input_image` + `user_references` | refused `user_references_with_input_image_unsupported` |
| E9 | `user_references` with the hosted (Gemini) generator | refused `user_references_unsupported_by_generator` |
| E10 | `reference_as_canvas: on`, prompt "người đàn ông đứng trên thuyền ở Vịnh Hạ Long", retrieval returns a `placement_guide` Hạ Long photo | candidate 0 = that photo; record `canvas_source`, label `reference_used_as_canvas`; correction adds the man |
| E11 | `reference_as_canvas: on`, only an `illustration`-role reference | normal generation; record `canvas: {"used": false, "reason": "canvas_not_eligible"}` |
| E12 | `reference_as_canvas: off` (default) | behaviour and request digest unchanged |
| E13 | reference role `placement_guide`, prompt "người ở Vịnh Hạ Long" | `place_identity`: `consistent_with`, label `place_identity_unverified` |
| E14 | same reference, prompt names listed landmark "Landmark 81" | normal verification, no label |
| E15 | variants "bánh bột lọc lá" (3 refs) and "bánh bột lọc trần" (2 refs); prompt "bánh bột lọc lá" | the leaf variant (named) |
| E16 | same, prompt "bánh bột lọc" | leaf variant (most approved), recorded `most_references` |
| E17 | same, prompt "bánh bột lọc, không lá" | the trần variant only |
| E18 | 2 vs 2 references, prompt "bánh bột lọc" | `tie_rule` (profile) decides |

## Pre-mortem catalogue (decision 130; each becomes a tracked test)

- **Binding/identity.** A user reference whose bytes equal a KB blob (one `images` entry, two roster lines); a mask sent as a reference (no mask field: `extra=forbid`, decision 384 holds); resume with a changed user plan (`user_reference_send_changed`); swapped bytes (`request_image_digest_mismatch` exists) so the consumer reads only `bind_request_images` output.
- **Fail-closed allowlist invariant.** A user reference/input image is used only if it is in the declared set, its bytes hash to the declaration and its header decodes within `reference_send.max_decode_pixels`; anything else ends the job, never "skipped".
- **Unicode.** Landmark names, roles and variant tags: NFC then casefold on both sides, token-bounded ("lá" is no match inside "lát"); a tag with a zero-width or compatibility character is refused at import.
- **Size edges.** long side 1 or below `size_multiple`; a 1xN strip; EXIF-rotated input (size follows the oriented original); a reference exactly at the bound; `edit_source_long_side` equal to the source (no resize, no new hash); growing a tiny source (edit source only, never a reference); aspect rounding error beyond tolerance (now a job refusal under `None`).
- **Failures.** hosted generator + user refs; planner down (`_generate_without_planner`) with user refs recorded `user_references_unused`; correction stage absent; resume of a canvas/edit job (candidate 0 has `seed None`); `n` conflicts; duplicates.
- **Digest scope.** Profiles that do not declare the new blocks keep the `settings` and `config_sha256` bytes (blocks optional with `exclude_if`); the `reference_send` document body gains `reference_long_side` only when set.

## Progress log
- Step 0 extension written (this section).
- Code done (uncommitted, ruff-clean): `reference_downscale.py` (`long_side`, `shrink`, `ReferenceTooLargeError`); `config.py` (`reference_send.reference_long_side`, optional blocks `request_images`, `place_identity`, `variant_selection`, canvas-needs-correction validator); `generation_reference_send.py` (long side, record key only when set, preflight check); new `generation_request_images.py` (user-reference records, edit-source resize, canvas, place identity); `generation_pipeline.py` (capabilities, admission `_check_request_images`, `_edit_source`, `_user_references`, `_adopt_edit_source`, size lead = user ref, planner-down fail-closed `request_images_need_planner`, `user_references_not_sent`, `user_reference_unusable`). `reference_long_side` added to dev (1536), linux-h200 (2048), r3-gen-8gb and r3-gen-8gb-correction (1536); Qwen examples left without (Qwen is never resized).
- Tests fixed so far: `test_generation_reference_send.py` (SEND carries a long side of 8192; the optional field is excluded from the "must declare" parametrization). `test_generation_request_v2.py`: 7 tests still fail because they admit `input_image` with the default n / no correction / `user_references` together; to be adapted (valid edit-flow settings: n=1, correction after_generation, no resume, no user refs; job-running tests use user_references only).
- 357 chain code DONE (uncommitted, ruff-clean): `word_boundaries.py` (shared NFC/casefold word-bounded match; `generation_request_images.landmark_named` now uses it); `variant_selection.py` (pure selector + `VariantDecision`); `references.ReferenceAsset.variant_tag` (optional, `exclude_if None`, NFC/NFKC-stable/no hidden chars, 128 chars); `knowledge_auto_bundles.AutoBundleEntry.variant_tag` (same, set in `_entry`); `knowledge_curator_import.InforImportRule.variants_filename` (optional, `exclude_if None`, must differ from `infor_filename`) + `linked_asset_payloads(variant_tag=)`; `knowledge_infor_import.parse_variants` + `InforFolder.variants/variants_sha256` (sidecar `<image name><TAB><tag>`, tag verbatim in the description; `_draft_summary` shows `variant_tags`; provenance `method` names the sidecar sha only when present); `generation_references` (`AllocationOutcome` + `dropped_variant_not_selected`, `dropped_variant_ambiguous` -> cap reason `variant_ambiguous`; `VariantRequest`; `GenerationAllocation.variants`; allocator hook after `editor_entries`); `generation_retrieval` (`variants=` kwarg, `GenerationRetrievalOutcome.variants`); `generation_pipeline_runtime._variant_request` (denied texts from the ORIGINAL ledger via `original_denied_texts`); `generation_pipeline` records `retrieval.variants` only when a keyword had variants.
- Tests written: `tests/unit/test_batch_e1_units.py` (size function + Hypothesis, send settings, user-reference records, edit source, request_images/place/variant settings, canvas, place label, landmark matching + Hypothesis, selector + Hypothesis, sidecar parser, asset tag). Writing note: the Write tool decodes `\uXXXX`, so invisible characters are built with `chr()`. Never run two pytest sessions at once (shared `.tmp/pytest` basetemp).
- Known flake (not E1): `test_generation_correction_lifecycle.py::...window_before_the_correction_task_exists...[manual-cancel-always-False]` failed once under load, passes alone (0.1 s sleep race).
- Window 3 (done, all green when run alone): `variant_ambiguous` joined `CORRECTION_UNLIFTABLE_CAPS` (references withheld, a correction cannot lift it); `test_generation_request_images.py` adapted (own `images_service` = correction on + n=1 + self-hosted reference family; resume tests use user references only; the "production gate" test names a deployment whose `request_capabilities` omit the image fields); `generation_pipeline_doubles.ScriptedStages.retrieve` now passes `variants` like the runtime; new `tests/unit/test_generation_batch_e1_pipeline.py` (24 tests: admission refusals, user refs first + output size, dropped user ref fails the job, edit flow, resize, unusable source, canvas used/long side/role/user-refs/resume, place label, variants, off); sidecar tests appended to `test_knowledge_infor_import.py`; `AutoBundleEntry` digest test in `test_auto_bundle_v3.py`; committed-profile long-side pin in `test_batch_e1_units.py`. Doc: `docs/generation-pipeline.md` request-images paragraph written.
- Facts learned: a `placement_guide` reference needs binding strength `should_guide` (else it is not retrieved); alpha input is refused only when a resize would flatten it.
- Window 4 (done): docs (`knowledge-platform.md` sidecar, `generation_reference_send.py` docstring, `implementation-notes.md` entry), broader affected-test run, mutants, mypy, ruff/format/eol, audit (section "E1 Configuration audit and checks" at the end), scratch cleanup. Nothing committed.
- Not run / not built (report): editor-route (correction service) reference long side; `input_image` with `user_references`; planner/concept-kind signal for 351; landmark negation; acceptance of the edit flow gets no references (`identity_unreferenced` cap possible); variant selection reads the whole prompt; strict text is E2 (note: NFC then exact, PM decision pending user review); resume with a changed user plan; curator approval flow for variant tags (decision 267) is only the draft summary row.

## E1 Configuration audit and checks (final, 2026-10-23)

| Item | Validated config | Example / profile value | Override test | Refusal test |
|---|---|---|---|---|
| 349 reference long side | `generation_pipeline.reference_send.reference_long_side` (`int >= 1` or `null`; `null` refuses an over-bound reference) | dev 1536, r3-gen-8gb and -correction 1536, linux-h200 2048 (the 2048 belongs to the vast-prep merge); code default `null` | `test_batch_e1_units.py` (640), `test_generation_reference_send.py` | bad values and "shrink off + long side"; `reference_too_large_for_hardware` in the pipeline path |
| 346 edit-source long side | `request_images.edit_source_long_side` (`int >= 1` or `null`) | block absent (= `null`) in every committed profile | pipeline tests (24, 20, 4) | `ge=1`; every field required when the block exists |
| 352 canvas | `request_images.reference_as_canvas` (`off`/`on`), `canvas_roles` | absent = `off` | canvas used / role / user-refs / resume tests | `on` without roles, canvas without correction `after_generation`, duplicate roles |
| 351 place label | `place_identity.mode`, `reference_roles`, `landmark_names` | absent = `off` | pipeline label test, landmark matching tests | `label` without roles, duplicate or non-NFC names, missing field |
| 357 variants | `variant_selection.mode`, `tie_rule` | absent = `off` | four pipeline cases + off | missing field, bad enum |
| 357 sidecar name | `infor_import.variants_filename` (optional) | absent | `test_knowledge_infor_import.py` (renamed to `tags.txt`) | equals `infor_filename`, path separators |
| User references: size and count | request `size`; generator `reference_limit` | n/a | output-size test | `user_references_over_limit` |

Retained literals in the changed path: `MAX_VARIANT_TAG_CHARACTERS = 128`, the id prefix `user-ref-`, role `user_reference`, labels `reference_used_as_canvas` / `place_identity_unverified`, schema ids, refusal / failure code names, the cap name `variant_ambiguous`, the neutral reference noun: `protocol-bound`. The Unicode script-name prefixes of the unspaced-script rule in `word_boundaries.py`: `protocol-bound` (Unicode data). `n == 1` and correction `after_generation` for `input_image`: `protocol-bound` (one adopted candidate; an admission refusal, not a clamp). No `configurable`, `safety-bound` or `defect` literal is left; test sizes and colours: `test-only`.

Moved digests (key by key): the `settings` / config digests of `configs/dev.yaml`, `configs/linux-h200.yaml`, `r3-gen-8gb.example.yaml`, `r3-gen-8gb-correction.example.yaml` change only by the added key `generation_pipeline.reference_send.reference_long_side`. The optional blocks (`request_images`, `place_identity`, `variant_selection`, `variants_filename`) and `ReferenceAsset.variant_tag` / `AutoBundleEntry.variant_tag` use `exclude_if None`, so every profile, asset, bundle entry and draft that omits them serializes as before (pinned by `test_an_asset_without_a_tag_keeps_its_serialized_form`, `test_an_entry_without_a_variant_tag_keeps_its_digest_and_a_tag_moves_it`, `test_the_new_blocks_are_optional_and_leave_the_settings_dump_unchanged_when_absent`). The `reference_send` record body gains the key only when set. Source digests of `config.py`, `generation_pipeline*.py`, `generation_references.py`, `generation_reference_send.py` and `knowledge_*` changed, so served evidence bound to them is stale after merge.

Checks: `ruff check` "All checks passed!" and `ruff format --check` "25 files already formatted" on all changed Python files; mypy on the 15 changed source files "Success: no issues found" (after renaming a redefined variable); `eol_check.py --root .` "clean"; affected set (generation, knowledge, bundle, reference, config, correction tests) "9333 passed, 11 skipped" (host symlink skips); `test_generation_request_v2.py` + `test_generation_request_images.py` after the last import fix "206 passed". Mutants (scratch copy, focused tests, 2 workers): M1 canvas under resume, M2 user refs not first, M3 denied variant kept, M4 tie inverted, M5 silent shrink, M7 sidecar name equals infor, M8 `variant_ambiguous` lifted by correction, M9 canvas on without roles: all KILLED; M6 (a user reference may be the canvas) SURVIVED as an equivalent mutant: `canvas_roles` hold `ReferenceRole` values and the user role is not one, so the guard is defence in depth.

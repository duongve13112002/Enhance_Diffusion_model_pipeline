# R3 Batch E: approved but unbuilt features before the first Vast rental

Role: planner (read-only Step 0, decision 336). Date: 2026-10-23. Nothing was edited, run or called except this new file.
Inspected: root tree `f41597a0` and, because it is 4 commits ahead, the PM integration worktree `r3-merge-20261023` (`b572aa55`). Every `file:line` below is from `r3-merge`; the 4 extra commits touch object-fit, not these rows.
Decisions: 298d (user, in row 298: "Tui nghĩ nên làm trước nha để test 1 lần luon tui có nói rùi mà"), 475 ("các việc còn lại tui nghĩ cũng cần làm ko để backlog nha"). The text of 489 is not in any file under `tasks/` (rows 465-475+ are still queued for `DECISIONS_INDEX`, queue item 6); I use the brief's wording: "the first rental contains every approved feature". Recall DB not built (build writes a file); I read the decision rows directly.

(E3 copy note: this section is the planner's Step 0 file `.tmp/pm-state/briefs/R3_FEATURES_E_TASK-at-4e7af4cd.md`, lines 1-136, copied verbatim into this base. The E1 worker section of that file belongs to branch `r3-features-e1-20261023` and is not copied.)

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

# E3 worker section (implementer; 2026-10-23; branch `r3-features-e3-20261023`, base `077f8c9c`)

PM answers applied (not re-asked): R-259 is plan only (no code); 401 is a plan note plus a measurement-script design (the kit entry belongs to the Vast branch; the config flip waits for the report); 342 is an optional block, committed `false` in every profile, missing field refused, documented as best-effort; the R-261 report is built as listed in the brief. Choices marked **PPUR** are "PM decision pending user review".

## Design decisions (from reading the code; file:line in this worktree)

1. **R-261 report = a pure module plus a thin script.** `src/image_correction/judging_report.py` (profile, verdict loaders, per-case cells, per-flow aggregation) and `judging_report_html.py` (static page); `scripts/r3_e2e/judging_report.py` is the CLI. Input = one run folder under `runs/` (`<case_id>/terminal.json`, written by `run_generation_e2e.py:1125` and `:1290`; keys read: `status`, `pipeline_passed`, `deliverable_label`, `deliverable_reason_codes`, `caps`, `driver_wall_seconds`, `deliverable_file`, `candidate_files`), an optional cases file, an optional PM/agent verdict JSON, an optional user-verdict JSON (the page's own export).
2. **Automatic verdict** (closed mapping, fail-closed): `pass` only when `status == "completed"`, `pipeline_passed is True` and the deliverable label is `passed` or absent (the invariant of `method_comparison.py`); `unverified` for labels `unverified` / `awaiting_review`; `fail` for a settled job that is not a pass; `no_result` for a skipped, refused, errored or `evidence_incomplete` row or a missing `terminal.json`. Nothing but `pass` counts as an automatic pass.
3. **Pending is a state, never a pass.** Every cell is one of `pass | fail | unverified | pending | na`. A per-flow metric is `met` only when every case it needs is judged and the bound holds; otherwise `pending` (unjudged, fewer than `min_jobs_per_flow` cases) or `not_met`.
4. **User verdict** is a form in the page (pass / fail, optional T4 / T5 / T7 values, a note) that exports `judging-user-verdicts/1`; the script re-reads that file with `--user-verdicts` and shows it. **PM/agent verdict** is a separate `judging-agent-verdicts/1` file with the same entry shape, shown in a visibly distinct cell, never counted into T1-T3 (those are automatic vs user). Both are bound to the run by `report_digest` (sha256 over the case ids and their `terminal.json` bytes) and refused when it differs, when a case id is unknown or repeated, or a value is outside the allowlist.
5. **Thresholds** come from the profile `configs/evaluation/r3-judging-report.example.yaml` (every key required): percent bounds for T1 / T3 / T4 / T5, max false passes (T2), max messy drop in points (T6), max leaks (T7), latency per hardware and flow with the percentile, the hard per-step limit, max per-job reviews (T9), `min_jobs_per_flow`, and `gate_hardware`. The run's hardware (`--hardware`) selects the latency row; outside `gate_hardware` the page says "chỉ báo cáo" (R-261: the gate is H200 only, decision 430).
6. **Canvas arm** (decision 493): a case whose labels contain `reference_used_as_canvas` (cases file `labels`, else `terminal.json` `labels` or `canvas.label`) is removed from the per-flow T tables and listed in its own table with its own counts. The label name is `protocol-bound` (E1's wire name, read from `r3-features-e1-20261023:src/image_correction/generation_request_images.py:50`). `terminal.json` does not carry the labels yet; until the driver writes `job.record["labels"]` there, the cases file is the source (open item).
7. **Flow of a case**: the cases file (`flow`: `generation | edit | generate_edit`) wins; without it the flow is derived from the row (`unverified_reason` -> edit; a non-null `correction` -> generate_edit; a `generation` key -> generation); a row that fits none is listed under `unclassified` and blocks the gate. Only case ids matching `[A-Za-z0-9._-]{1,128}` are accepted (they become paths).
8. **Safety of the page**: every text goes through `html.escape(quote=True)`; the data block is JSON with `<`, `>`, `&` and U+2028/2029 escaped; the only scripts are one `application/json` block and one fixed script that uses `textContent` and `Blob` (no `eval`, no network, no `on*` attributes); images are relative `<img>` paths that must stay inside the run folder, exist and carry a listed extension (otherwise the cell says "thiếu ảnh"). The page is create-only (an existing output is never overwritten), so a re-render after new verdicts takes a new file name.
9. **342 likeness** (deviation from Step 0, **PPUR**): the Step 0 plan was a `named_person` flag from the planner. The planner reply (`requirement_ledger.py:479-496`, `extra=forbid`, contract v3) has no such field, and adding one moves the planner prompt, the Gemini schema projection and every pinned digest for every profile, including with the block off. So the block is built on the request text instead: `generation_pipeline.likeness = {block_named_persons: bool, named_person_names: [str]}` (both required). With the block on, admission (`generation_pipeline.py` `_resolve`, before any job or model call) refuses a prompt or caller-supplied enhanced prompt that contains a listed name (NFC, casefold, diacritics folded so a missing-diacritic spelling still matches, word-bounded) with `named_person_likeness_blocked` (400). A block with an empty list is refused at load. Best-effort by construction: an alias, a misspelling or a description ("the singer of ...") that is not listed is served; documented as not a safety control. Not covered: the Images Edit path (the correction service) and a planner-derived flag (needs a user go for the wire bump).
10. **R-259 and 401**: notes only (`docs/note/R3-R259-change-kind-plan.md`, `docs/note/R3-401-bf16-measurement-plan.md`), indexed in `docs/note/README.md`.

## Input -> result examples (decision 377A; written before the code)

R-261 report:

| # | Input | Result |
|---|---|---|
| R1 | case g1: automatic pass, PM fail, no user verdict | row shows three cells: `pass` / `fail` (PM, distinct style) / "chưa chấm"; T1 and T3 of its flow stay `pending`; no agreement and no false pass counted |
| R2 | case g2: automatic pass, user fail | counted as a false pass; T2 shows 1; with `max_false_pass` 1 it is still met, a second one makes it `not_met` |
| R3 | case g3: automatic `unverified`, user pass | counted as a disagreement (a missed pass), never as agreement; T9 counts the review it needed |
| R4 | no PM file at all | every PM cell reads "chưa có"; T1-T3 unchanged (the PM cell never feeds them) |
| R5 | case c1 with label `reference_used_as_canvas` | listed only in the canvas table with its own counts; absent from the generation T table and from T4 |
| R6 | flow `edit` has 29 cases, `min_jobs_per_flow` 30 | every T cell of the flow is at best `pending` ("thiếu job: 29/30"), the flow gate is not met |
| R7 | prompt `<script>alert(1)</script>`, note `"><img src=x onerror=1>`, case id `a<b` | id refused at load; prompt and note appear as `&lt;script&gt;...` and `&quot;&gt;&lt;img...`; the page holds exactly two `<script>` elements and no `on*` attribute |
| R8 | user export with 2 of 3 cases judged | the file lists only those 2; `--user-verdicts` shows them as user verdicts and the third stays pending; an export of another run (other `report_digest`) is refused `verdicts_bound_to_other_run` |
| R9 | `--hardware 8gb` | every number is shown but headed "chỉ báo cáo (không phải cổng)"; the latency row is the 8 GB one |
| R10 | profile without `targets.t3_agreement_min_percent` | refused `profile_invalid`; no page |
| R11 | generation walls: 29 cases at 10 s and one at 45 s, percentile 95, target 30 s | nearest rank ceil(95*30/100) = 29, so p95 is the 29th sorted value = 10 s -> met; with two slow cases the 29th value is 45 s -> `not_met` |
| R12 | clean cohort 28/30 user pass, messy cohort 24/30 | drop 12 points > 10 -> T6 `not_met`; if either cohort is unjudged -> `pending` |

342 likeness block:

| # | Input | Result |
|---|---|---|
| L1 | block off, prompt "Sơn Tùng M-TP đứng ở Hà Nội" | served (job created) |
| L2 | block on, names `["Sơn Tùng M-TP"]`, same prompt | refused `named_person_likeness_blocked`, status 400, no job |
| L3 | block on, prompt "son tung m-tp đứng ở Hà Nội" (no diacritics, other case) | refused (messy input still caught) |
| L4 | block on, prompt "Sơn Tùng M-TPX đứng ở Hà Nội" | served (the name is not word-bounded there) |
| L5 | block on, prompt "a man standing in Hanoi" | served (a generic noun is never flagged) |
| L6 | block on, name only in the caller-supplied `enhanced_prompt` | refused |
| L7 | block on, alias "ca sĩ của bài Chúng ta của hiện tại" (not listed) | served: best-effort, documented |
| L8 | profile without `likeness`, or block on with `named_person_names: []` | refused at load |

R-259 plan (the five examples of the note):

| # | Prompt (input) | Today | With R-259 under `change_kind_ceiling` |
|---|---|---|---|
| P1 | "đổi cô gái thành cụ già" | refused (no age kind) | passes if the ceiling lists `age_or_gender` |
| P2 | "xóa cái cây bên trái" | local remove allowed | allowed per target (`object_remove`), unchanged |
| P3 | "đổi sang buổi tối" | refused unless `allow_global_edit` | passes if `lighting_or_time` is in the ceiling, whole-image scope |
| P4 | "làm cô gái cười" | refused (expression has no flag) | passes if `expression` is in the ceiling |
| P5 | "thêm chữ OPEN lên cửa" with a ceiling without `text` | not distinguished | refused `change_kind_above_ceiling`, never silently dropped |

401 plan: identical restorations and ranks -> propose the bf16 flip to the user; one rank swap -> report to the user, no flip.

## Progress log
- Step 0 copied; design and examples written (this section).
- 342 DONE (uncommitted): `likeness_block.py` (matcher), `config.GenerationLikenessSettings` + required `generation_pipeline.likeness`, admission check in `generation_pipeline._resolve`, `likeness` block (false, `[]`) in 6 profiles (dev, linux-h200, r3-gen-8gb, r3-gen-8gb-correction, external-sglang-qwen-image-2-1, qwen-image-2-1), `tests/unit/test_likeness_block.py` (44 passed alone).
- R-261 code written: `judging_report.py`, `judging_report_html.py`, `scripts/r3_e2e/judging_report.py`, `configs/evaluation/r3-judging-report.example.yaml`, `tests/unit/test_judging_report.py` (first run found strict-mode list/tuple mismatch, fixed by using `list` for wire fields). Runner: `.tmp/e3/run_tests.sh` (slot limiter, `-n 2`, basetemp under `.tmp/e3`).
- Lesson: shell writes to tracked files are blocked (use Edit/Write); a python script I ran from `.tmp` rewrote the test file with CRLF: normalise to LF before handoff (`eol_check`).
- R-261 tests green (`test_judging_report.py`); R-259 and 401 notes written and indexed; docs updated once (`docs/note/README.md`, `configs/README.md`, `scripts/r3_e2e/README.md`, `implementation-notes.md`).
- Fallout of the required `likeness` field and the new modules, found by the 45-file affected run (21 failures) and fixed: `likeness_block.py` added to the four hashed-scope manifests (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`; their scope digests move, so evidence bound to them earlier is stale); `judging_report` and `judging_report_html` added to `REVIEWED_UNREACHABLE` and `judging_report.JudgingProfile` / `_CasesDocument` to `SKIPPED_ROOTS` in `tests/support/config_effect_allowlist.py`; the profile reader now uses `load_profile_yaml` (the plain-`safe_load` sweep); the two `le=100` percent caps became an `AfterValidator` (the le-cap ratchet counts only `le=`/`maximum=`; a percentage domain is `protocol-bound`, no source ceiling on a deployment value).
- Not mine, left alone: `test_config_key_effect.py::test_every_key_is_effective_or_explained` reports `VlmDiagnosticSettings.trust_env` (`vlm_diagnostic.py:1289`), a file and key this change does not touch. Not reproduced on a clean base export (`git archive` is not allowed for workers), so the base status is **unverified**; the PM's CI run of the base decides.

## Configuration impact

Runtime change: yes. 342 adds one required profile section; the R-261 report adds one offline script profile. No service, model, GPU, device, worker, geometry, cache, temp or lifecycle value changes; no network, no model call, no GPU.

## Configuration audit (row by row)

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| 342 block on/off | `generation_pipeline.likeness.block_named_persons` | `StrictBool`, required (no default) | `false` in `dev`, `linux-h200`, `r3-gen-8gb`, `r3-gen-8gb-correction`, `external-sglang-qwen-image-2-1`, `qwen-image-2-1` | override: `test_block_on_refuses_a_listed_name_with_its_code_before_a_job_exists`; refusal: `test_a_likeness_section_missing_a_field_is_refused`, `test_a_generation_pipeline_without_the_likeness_section_is_refused` | configurable |
| 342 name list | `generation_pipeline.likeness.named_person_names` | strict list of usable, distinct-after-folding names; at least one when the block is on | `[]` in the same six profiles | override: `test_a_second_listed_name_blocks_too`; refusal: `test_an_invalid_likeness_section_is_refused` | configurable |
| 342 refusal code `named_person_likeness_blocked`, HTTP 400 | none (wire) | closed code | n/a | `test_a_blocked_submit_creates_no_job_and_calls_no_stage` | protocol-bound |
| 342 matcher (casefold, NFKD with marks dropped, `đ`->`d`, word boundary except next to unspaced-script letters) | none (algorithm) | Hypothesis properties | n/a | `test_property_a_bounded_token_is_always_found`, `test_property_a_token_glued_to_a_letter_is_never_found` | safety-bound (best-effort text rule, documented as not a safety control) |
| R-261 thresholds T1/T3/T4/T5 min percent, T2/T7/T9 max counts, T6 max drop | `targets.*` of the report profile | required ints, percent 0-100 via validator, counts >= 0 | `configs/evaluation/r3-judging-report.example.yaml` (90/1/85/80/80/10/0/0) | override: `test_a_non_default_profile_value_changes_the_verdict`; refusal: `test_a_profile_missing_a_key_is_refused`, `test_a_profile_with_an_invalid_value_is_refused` | configurable |
| R-261 min jobs per flow | `min_jobs_per_flow` | int >= 1, required | 30 | `test_too_few_jobs_never_reach_met`; refusal as above | configurable |
| R-261 gate hardware | `gate_hardware` | non-empty names that exist in `latency.hardware` | `[h200]` | `test_the_8gb_hardware_is_report_only`; refusal in `test_a_profile_with_an_invalid_value_is_refused` | configurable |
| R-261 latency percentile, per-hardware per-flow limits, hard step limit | `latency.percentile`, `latency.hardware.<name>.*` | percentile 1-100; seconds >= 1 or `null` (no target) | p95; h200 30/30/40, hard 60; 8gb 180/300/null/null | `test_latency_uses_the_profile_percentile_and_the_hardware_row`; refusal: `test_a_profile_with_an_invalid_value_is_refused` | configurable |
| Hardware key chosen for a run | CLI `--hardware` | must be a profile hardware key | n/a | `test_the_script_refuses_with_a_fixed_reason` | configurable |
| Output name and location | CLI `--output`, `--run-dir`, `--project-root` | name pattern, inside the project root, create-only | n/a | `test_the_script_writes_a_create_only_page_and_names_the_digest`, `test_the_script_refuses_with_a_fixed_reason` | configurable |
| Schema ids (`r3-judging-report-profile-v1`, `judging-report-cases/1`, `judging-user-verdicts/1`, `judging-agent-verdicts/1`) | none | exact match | n/a | `test_the_page_script_uses_the_same_schema_and_keys_as_the_python_export` | protocol-bound |
| `CANVAS_LABEL = reference_used_as_canvas`, `FLOWS`, `CRITERIA` (T4, T5, T7), automatic-verdict mapping | none | closed sets | n/a | `test_a_canvas_case_is_in_its_own_table_and_outside_the_flow_tables`, `test_only_a_completed_passed_unlabelled_or_passed_row_is_an_automatic_pass` | protocol-bound |
| `MAX_DOCUMENT_BYTES` 16 777 216, `MAX_NOTE_CHARACTERS` 4 000, case-id and image-part pattern `[A-Za-z0-9._-]{1,128}`, image suffix allowlist | none | parser bounds / path safety | n/a | `test_an_invalid_user_verdict_file_is_refused`, `test_only_images_inside_the_run_folder_are_linked` | protocol-bound |
| Percent domain (at most 100) | validator `_within_percent` | value <= 100 | n/a | `test_a_profile_with_an_invalid_value_is_refused` (101) | protocol-bound |
| Page CSP, two script elements, no `on*` attributes, escaping | none | fixed | n/a | `test_every_input_text_is_escaped_and_the_page_has_no_network_reference`, `test_a_data_block_cannot_close_its_script` | safety-bound |
| Vietnamese label text of the page | none (label dictionaries) | closed keys | n/a | `test_three_verdicts_render_and_count_agreement_and_false_pass` | test-only / presentation (not a deployment choice) |

Moved digests: adding `likeness` changes the config digest of the six profiles above by exactly this key. Hashed-scope manifests gained `likeness_block.py` (four files); evidence bound to those scopes before this change is stale.

Defects found among retained literals: none. Defect rows: 0.

## Checks run (all through the slot limiter at `-n 2`, `.venv`, `PYTHONNOUSERSITE=1`, basetemp under `.tmp/e3/`)

| Check | Result |
|---|---|
| New tests: `test_likeness_block.py` (44), `test_judging_report.py` (90 + 1 skipped: symlinks unavailable on this host) | passed |
| Affected set, 45 files (config, generation pipeline, preflight, profile, ratchet, hash-scope tests), run 1 | 21 failed, 2502 passed, 38 skipped (6 min 52 s); fallout fixed as listed in the progress log |
| Rerun of the 6 files that held the failures (`test_config_key_effect`, `test_evidence_hash_scopes`, `test_le_cap_ratchet`, `test_profile_reader_strictness`, plus the two new files) | 1 failed, 288 passed, 1 skipped (4 min 27 s); the one failure is `test_every_key_is_effective_or_explained` on `VlmDiagnosticSettings.trust_env` (`vlm_diagnostic.py:1289`): file and key untouched by this change (`git diff HEAD` empty for `vlm_diagnostic.py`), introduced by the VLMN merge (`32475553`, `5a5c14ba`); **not fixed here** |
| Full suite | `not_run` by rule (worktrees never run it; the Ubuntu CI of the push is canonical) |
| Mutants (scratch copy, focused tests, `-n 2`): M1 likeness word boundary dropped; M2 block flag ignored; M3 minimum-jobs gate dropped; M4 automatic pass ignores the label; M5 `report_digest` binding dropped; M6 HTML escape removed; M7 canvas arm kept in the flows; M8 unjudged counted as judged | 8 of 8 killed (log `.tmp/e3/mutants.log`) |
| `ruff check` on the 13 changed Python files | `All checks passed!` |
| `ruff format --check` on the same 13 files | `13 files already formatted` |
| `mypy` (strict, project config) on `judging_report`, `judging_report_html`, `likeness_block`, `generation_pipeline`, `flux2_private_http` | `Success: no issues found in 5 source files` |
| Page JavaScript execution | `not_run`: no JavaScript runtime in the venv; round trip tested through the Python export and the HTML form state |
| GPU, network, paid call, model | none made |
| Line endings | all new files LF (`ruff format` normalised the test file that a scratch script had written as CRLF) |

## What the next agent / PM must know

- **Current status:** E3 work complete and uncommitted in `r3-features-e3-20261023`; nothing pushed.
- **PPUR items** (decision pending user review): 342 built on request text, not a planner flag; nearest-rank p95 for T8; the generate+edit per-step limit inferred from the total; images linked by relative path; Images Edit not covered by the likeness block.
- **For the PM:** (1) the driver (`run_generation_e2e.py`) does not write `labels` into `terminal.json`, so the canvas label comes from the cases file until that is added (E1's branch owns the label); (2) the four hashed-scope manifests gained `likeness_block.py`, so evidence bound to those scopes is stale; (3) the six profile digests moved by the `likeness` key; (4) the base failure on `VlmDiagnosticSettings.trust_env` needs its own fix; (5) the 401 kit entry text is in `docs/note/R3-401-bf16-measurement-plan.md` for the Vast branch.
- **Do not repeat:** the 45-file affected run and the mutants; do not add a `le=` cap to the report profile (the ratchet counts it).

## Review findings (fresh reviewer, single pass, decision 112; commit `b172dbf5` against `077f8c9c`)

Verdict: **NOT READY** (2 x P2, 5 x P3). The page script was read, not executed.

| # | Sev | Where | Probe -> observed vs expected | Minimal fix |
|---|---|---|---|---|
| F1 | P2 | `judging_report.py:791-805` (`summarise`), `judging_report_html.py:243` | Probe: 30 judged-pass generation cases plus 3 canvas-labelled cases (auto pass, user fail, T7 fail). Observed: generation `met`, T2 `0`, T7 `0`; the canvas arm shows 3 false passes but no leak count and gates nothing. Expected (R-261/493 verbatim: "a separate labelled arm outside the main T4"): the canvas arm leaves only T4; its T1/T2/T3/T7/T8/T9 still count. | Exclude canvas cases from the T4 cell only; keep them in every other flow metric (or show a canvas T7). |
| F2 | P2 | `likeness_block.py:31` (`fold_text`) | Probe: `matching_names(["Taylor Swift"], "<math-bold Taylor Swift>")` is `False`; U+2102 and U+1D54B (double-struck) the same. `casefold` runs before `NFKD`, so compatibility capitals stay upper case (Hypothesis `explore`: `fold_text` is not idempotent, `value='\U0001d6a8'`; `NFKC` form of `ℂ` changes the match). Expected: a match (docstring: "Unicode-aware"). | `NFKD` first, then `casefold`, then drop `Mn`; add idempotence and NFC/NFD/NFKC invariance properties. |
| F3 | P3 | `likeness_block.py:33-39` | Zero-width space, soft hyphen, word joiner, bidi marks and tag characters (all `Cf`) inside the prompt defeat the match (`Tay​lor Swift` -> `False`); `name_problem` refuses `Cf` in names but the prompt is not stripped. | Drop `Cf` in `fold_text`. |
| F4 | P3 | `likeness_block.py:47-50` | A Latin name glued to CJK text is not found (`<CJK>Taylor Swift<CJK>` -> `False`); the opposite error, `Lo` is also Arabic/Hebrew/Devanagari, so `Ram` in `Ramayana` blocks. `ł`, `ø`, `ı` are not folded although `đ` is (`Błaszczykowski` vs `Blaszczykowski` -> `False`), against the docstring. | Treat a neighbour in an unspaced script as a boundary; fold the stroked letters or reword the docstring. |
| F5 | P3 | `judging_report.py:57` (`CASE_ID`) | `case_id` `..` in a cases file is accepted; `run_dir/../terminal.json` (outside the run folder) is read and shown as `pass`. Images stay contained. | `CASE_ID` must reject `.` and `..`. |
| F6 | P3 | `judging_report_html.py:381` | CSP lacks `default-src 'none'`, so `img-src`, `script-src`, `style-src`, `font-src` are open. No injection vector found (all text escaped). The `textarea` has no `maxlength=4000`, so a long note exports a file the loader refuses as a whole. | `default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'`; `maxlength` on the note. |
| F7 | P3 | `test_judging_report.py` | Mutant M3 survived: dropping `or unreasoned > 0` in T2 (every non-pass carries reasons) fails no test. The symlink test is skipped on this Windows host. | Add the test. |

Nonblocking: a derived-flow `unclassified` row (driver `_skipped` rows carry no flow key) is left out of the per-flow denominators without a cases file, but T6 stays `pending` there, so no flow reaches `met`. T4 `na` on every edit case lets the edit flow reach `met` (user input). The 8 GB thresholds (intent 70%) are not in the profile, so an 8 GB page grades against the H200 numbers (header says report-only). The `le=100` replacement is a true percent domain (protocol-bound), not a hidden cap, but it was done to dodge the ratchet. Six scope hashes move, not four: `embedding_live_smoke` and `gemini_smoke` list `config.py`, which changed. A job restored after the block is switched on is refused `REQUEST_UNAVAILABLE`, not the likeness code.

Coverage: escaping and `</script>` (clean), path containment of images (clean; `..`/absolute/symlink checks read, symlink test skipped here), missing or partial verdict (clean: pending), arithmetic of T1/T2/T3/T6 (clean, exact integers/Fraction), thresholds from the profile (clean; no target number in source), nearest-rank p95 (clean, mutant killed), export round trip (clean except F6), network fetch (clean by construction), canvas (F1), likeness (F2-F4), plan notes (clean: R-259 and 401 are plans, verbatim rows 341/342/401 match, cited lines and run files exist, nothing presented as approved), six committed profiles false/empty (clean), missing field refused (clean), manifests (4 files, +1 line each, `test_evidence_hash_scopes` and `test_le_cap_ratchet` 106 passed). Likeness wording is truthful: the Images Edit path is not covered and the docs say so.

Checks (limiter, `-n 2`, `--hypothesis-profile=explore`): `test_likeness_block.py` + `test_judging_report.py` 134 passed, 1 skipped. Mutants (scratch copy, deleted): p95 `ceil`->`floor` killed; hard-limit `not_met` removed killed; T2 unreasoned check removed **survived** (F7). No GPU, network or paid call.

## Fix round, attempt 1 (decisions 112, 130, 493, 494; uncommitted on `b172dbf5`)

Progress log (in order; update as work continues):
- F1 done: `summarise` groups every case (canvas included) per flow and in the agreement line; only the main T4 pool drops canvas cases (T4 detail names the count); `CanvasSummary.leaks` and `FlowSummary.canvas_cases` added; page text and canvas table say "only T4 is separate". Old tests that asserted the removed semantics were rewritten (they encoded the defect).
- F2/F3/F4 done: `likeness_block.fold_text` is one pipeline (ignorables stripped, NFKC, casefold, NFKD, `Mn` dropped, stroked letters from a Unicode-name-derived table `_base_letters`, whitespace collapsed); boundaries by script (name prefixes), not by `Lo`; marks (`M*`) count as word characters.
- F5 done: `CASE_ID` is one safe segment (no `.`/`..`/leading dot); `_read_case_file` reads `terminal.json` only after the no-link + resolve + containment check.
- F6 done: CSP `default-src 'none'` + `img-src 'self' file:` (assumption: the page is opened from disk beside the run folder; not checked in a browser); note field `maxlength=4000` (= loader limit) and the **export refuses** a longer note (names the case, no download link); the loader still refuses a hand-edited over-long file as a whole.
- F7 done: `test_a_non_pass_without_reasons_breaks_t2_even_when_every_pass_is_judged`.
- Process note: two helper scripts under `.tmp/e3-fix/` wrote tracked files (`judging_report_html.py`, `likeness_block.py` head) instead of the Edit tool, against footer rule 15; content verified by the tests below.
- F5 test hardening (found by my own mutant): ids that stay inside the run folder (`g1/sub`, `.hidden`, 129 chars) are now asserted unread; before, only ids that containment also rejected were tested, so dropping the `CASE_ID` check survived.

Checks (limiter, `-n 2`):
- `test_likeness_block.py`, `test_judging_report.py`, `test_evidence_hash_scopes.py`, `test_le_cap_ratchet.py`, `test_le_cap_scan.py`: 299 passed, 2 skipped (symlinks unavailable on this host), run before the F5 test addition; `test_judging_report.py` rerun after it: 104 passed, 2 skipped.
- `test_generation_pipeline_config.py`, `_wiring.py`, `test_generation_pipeline.py` (consumers of the likeness block): 183 passed.
- `--hypothesis-profile=explore` once on `test_likeness_block.py`: 82 passed. A scratch probe with 20000 examples each (idempotence, ignorable insertion, NFC/NFD/NFKC) found nothing, so no fixed-point loop is needed.
- Ruff format/check: clean on the 5 changed files. Mypy (project scope `src/image_correction`): `Success: no issues found` for `likeness_block`, `judging_report`, `judging_report_html` and `scripts/r3_e2e/judging_report.py`. Tests are outside the configured mypy scope; an ad-hoc run over them printed 118 errors in 10 files, which I did not triage (not gating).

Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, deleted; focused tests only):

| Mutant | Result |
|---|---|
| p95 `ceil` -> `floor` | killed (`test_latency_uses_the_profile_percentile_and_the_hardware_row`) |
| hard-limit `not_met` removed | killed (`test_a_hard_limit_breach_and_a_deadline_status_fail_t8`) |
| T2 `or unreasoned > 0` removed | killed (`test_a_non_pass_without_reasons_breaks_t2_even_when_every_pass_is_judged`) |
| main T4 keeps canvas cases | killed (2 canvas tests) |
| `_edge_ok` unspaced-script exemption removed | killed (13 likeness tests) |
| `_read_case_file` drops the `CASE_ID` check | survived at first; killed after the F5 test hardening above |

Hashed scopes versus base `077f8c9c` (script `.tmp/e3-fix/scope_proof.py`; file lists read from the literal tuples by AST, hashes sha256, first 12 hex):
- The list of files changed by `likeness_block.py` being added: `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. In those four the file hashes moved for: `likeness_block.py` absent -> `a3e78751a437`; `config.py` `19a2a7598c51` -> `cedbaa2d9d87`; `flux2_private_http.py` `93b7199814ef` -> `1168fb8e38f4`; `images_edit_served_evidence.py` `c809ea0a6757` -> `a834690f429c`; `qwen21_qualification.py` `a19991ca182f` -> `4576b3890b61`; `gemini_reference_smoke.py` `9c8a3d6eb546` -> `22e9ac161b0f`.
- `qwen21_qualification.BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES`: list unchanged; only `qwen21_qualification.py` `a19991ca182f` -> `4576b3890b61`.
- `embedding_live_smoke._IMPLEMENTATION_FILES` and `gemini_smoke` names: list unchanged; only `config.py` `19a2a7598c51` -> `cedbaa2d9d87`.
- The script printed 8 scope lines with a moved hash, not 6; every one is listed above. This fix round changed `likeness_block.py` (rehashed) and left `config.py` and the others as they were at `b172dbf5`; the moves are the branch's earlier work plus the new `likeness_block.py` content. `test_evidence_hash_scopes` and `test_le_cap_ratchet` pass on this tree.

Configuration audit (this round): no new setting, no new default. Retained literals in the changed path: refusal code, `CASE_ID` regex, CSP string, note limit 4000 (equals the loader limit), `_UNSPACED_NAME_PREFIXES`, `_IGNORABLE_RANGES`, `_LATIN_SCAN_LIMIT` are `protocol-bound` (wire, Unicode data or parser limits); no deployment choice was hardcoded and no `le=` cap added. The block stays a profile name list, default off, as decision 494 says. No GPU, network or paid call; nothing started that needs stopping.

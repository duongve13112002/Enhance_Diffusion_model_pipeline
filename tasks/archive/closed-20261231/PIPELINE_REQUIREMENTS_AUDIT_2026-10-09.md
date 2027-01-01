> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pipeline requirements audit (2026-10-09)

Auditor: Claude Opus 5.5 (effort high), read-only. Brief: `.tmp/codex-prompts/pipeline-requirements-audit-opus.md`.

## Sources and evidence classes

- **CC**: Claude Code project transcripts (user turns, UTC timestamps). `answer` = the user's AskUserQuestion reply; the PM question is paraphrased in brackets.
- **CX**: Codex session `rollout-2026-09-11T12-31-57-01a08ef3...` (user turns, UTC).
- **ARCH**: `tasks/archive/STATUS_THROUGH_R2.md:102-125`, the PM record of the 2026-10-01 generation-feature answers. It was the only written record, and it was labelled "nothing is approved".
- **Register**: `tasks/REQUIREMENTS.md` on main `291ca9d`. **DI** = `tasks/DECISIONS_INDEX.md`.
- **INT**: integration worktree `.tmp/worktrees/r3-integration`, HEAD `0b2b79e`. All code evidence is code inspection only. **Nothing in R3 has run live on a GPU.** "Implemented" therefore means implemented in code with CPU and contract tests at most, never live-qualified.
- Credential-like transcript content was not quoted. One user answer containing a contact email (CC 2026-10-09T09:37) is cited by timestamp only.

---

## 1-3. Requirement inventory, register check and implementation check

Columns:
- **Register**: the R-row and its class (faithful / narrowed / broadened / wrong / not registered).
- **Built on INT**: the class (implemented / narrowed-different / missing / contradicted / unknown) and its evidence.

### (A) Editing and correction

| ID | User words (source) | Meaning | Register | Built on INT |
|---|---|---|---|---|
| A1 | "enhance prompt ko bắt buộc nha nhưng prompt với ảnh generate là bắt buộc, bên cạnh đó prompt/enhance prompt có thể ở mọi loại caption nha" (CX 2026-09-11T13:28 #1) | Correction input is prompt plus generated image, with an optional enhanced prompt. Prompts may use any caption format (tag, natural language, JSON, XML). | R-007 for the ledger source: faithful. Caption-format coverage: not found as its own row. | **Implemented** for the ledger source (R-007 cites `requirement_planner.py:909-912`). Format breadth: `PromptFormat` is passed through (`image_generation_client.py:274`). Coverage of every format was not verified. |
| A2 | "Prompt gốc là bắt buộc (Recommended)" (CC answer 2026-10-08T12:57) [which prompt correction follows] | Verification and correction obey the original prompt. Enhanced-prompt additions are never mandatory. | R-007, R-188 (verifiers judge the plain-prompt ledger): faithful | **Implemented** (R-007 evidence) |
| A3 | "Tui nghĩ dùng default semantic nha" (CC answer 2026-10-08T12:57) and "Cái này default sematic nha" (CC 2026-10-08T23:24) | Default preservation is semantic; pixel_exact stays selectable. Supersedes CX 2026-09-11T13:31 "Đúng rùi là `pixel_exact`". | R-058, R-182: faithful. Status text is stale: it says `pixel_exact`. | **Implemented**: `configs/dev.yaml:1600` `preservation_mode: semantic` |
| A4 | "A nha, chuyển native_only ngay" (CC 2026-10-08T23:58) | Qwen and FLUX routes return the editor image without compositing. | R-024, R-172: faithful. Status "planned" is stale. | **Implemented**: `dev.yaml:1691-1694,1712-1715` (report-mode drift), per-route strategy block `:1721` |
| A5 | "Tui muốn dùng flux vì nó nhẹ hơn qwen á chứ test lớn kiểu kia tui sợ máy nóng như cái lò á" (CC answer 2026-10-08T23:44) [dev editing order: Qwen first?]; also "edit tui dùng flux.2" (CC answer 2026-10-08T12:47) | FLUX.2 first for dev editing. Supersedes "default bạn dùng con qwen image 2.1 nha cho cả generator và edititng" (CC 2026-10-01T03:35) on dev. | R-164 (202e): faithful for editing | **Contradicted**: `dev.yaml:1686` `ordered_service_ids: [qwen-image-images-edit, flux2-klein-images-edit, sdxl-images-edit]` puts Qwen first |
| A6 | "giới hạn số lượng ảnh với từng keyword và limit từng keyword (chọn top k ý nhưng phải hơn ngưỡng) nhưng prompt phải miêu tả ảnh X hay ảnh Y" (CC 2026-10-06T13:56) and "cái prompt dùng ảnh reference có j áp dụng cho pipeline editting hiện tại luôn nha" (13:58) | Automatic retrieval per keyword: top-k above threshold, capped per keyword, with the prompt naming references by image index. The 13:58 turn shows editing was the *addition*; the main target was generation (see B5). | R-055 (155): **narrowed**. "also in current correction" became correction-only; generation was dropped until R-219. | Correction: **implemented**, off by default. Evidence:<br>• keywords from ledger entities (`auto_reference_stage.py:3-20,189-194`)<br>• per-keyword cap (`auto_references.py:555-563`)<br>• index naming (`reference_prompt_compiler.py:1,20-22`)<br>• `dev.yaml:1783` `references.mode: "off"` and `:1574` `auto_bundle.enabled: false`, with the threshold provisional (`:1571-1575`) |
| A7 | "cho 2 option nha default khi VLm thấy sai nha (tui nghĩ nên có flow so sánh 2 method này)" (CC answer 2026-10-06T14:02) | Trigger is `on_vlm_mismatch` (default) or `always`, plus a flow that compares the two. | R-057: faithful. Missing from the queue (G-06). | Options: **implemented** (`config.py:5313`; `dev.yaml:1784`). Comparison flow: **missing** (no A4/A5 code or queue item). |
| A8 | "Thì mình bỏ nó nha ko nhắc tơi nha chỉ sửa những cái nào vượt ngưỡng á." and "Chỉ bỏ phần reference (Recommended)" (CC answers 2026-10-06T14:00/14:02) | With no match above threshold, drop only that object's reference part and do not mention it; still correct the requirement as text. | R-055/156: faithful | **Implemented**: `auto_reference_synthesis.py:394-395` turns `no_match_above_threshold` into decision `no_reference`. A retrieval failure is handled separately as `text_only`, capped at NEEDS_REVIEW (`:393`; `auto_reference_stage.py:18-20`). Whether the plain edit still runs was not traced end to end. |
| A9 | "Điểm cao, ≥1 ảnh/keyword (Recommended)" (CC answer 2026-10-06T14:02); per-deployment limit "trên cloud hay server thì 10 ảnh vô tư" (14:00) | Over the cap: one image per keyword first, by score, then extras; the cap is per deployment. This supersedes the 2026-10-01 #6 answer (see Q1). | R-055/156: faithful | **Implemented**: tops first by fusion score (`auto_references.py:535-542`); cap = min(policy, route, total) (`:406`); `dev.yaml:1785` total 2. |
| A10 | "nếu strict thì trả unsupported còn nếu mode warmning chỉ warmning thui vẫn chạy bth nha" (CX 2026-09-23T06:24) and "Đúng, vượt hard limit luôn unsupported" (06:27) | Strict or warning reference-overflow mode; over the hard limit is always unsupported. | Not checked row by row. Capability rows exist. | **Implemented** for FLUX global edit (`flux2_operations.py:37-39`). Other routes: not traced. |
| A11 | "Tùy chọn, mặc định tắt" and "Cho optional nha default là từ chối nha" (CC answers 2026-10-08T23:03) | Multi-pass is optional and off by default. An object whose references exceed one pass is refused by default. This supersedes the same-minute "Tui nghĩ để default bật nha" (23:02). | R-031, R-032: faithful | **Implemented** in config: `dev.yaml:1801-1804` (`enabled: false`, `object_overflow_policy: refuse`) |
| A12 | "Tui nghĩ để default bật nha tại tui muốn service tự automation á" (CC 2026-10-08T23:02); "Thêm, bật tắt bằng config" (answer 13:08); "Bật ngay (199d)" (answer 23:39) | Fully automatic mode, on by default. | R-070, R-071, R-160: faithful | **Implemented**: `dev.yaml:1681-1683` `review.mode: automatic`, `completed_unverified_only` |
| A13 | "Trả ảnh tốt nhất, gắn nhãn chưa xác minh (Recommended)" (CC answer 2026-10-08T23:03) | An unverifiable result returns the best image labelled unverified. | R-072: faithful | **Implemented** per the AUTO-MODE merge; CPU only |
| A14 | "Hỗ trợ cả 2 luôn nha" (CC 2026-10-09T08:32) [automatic ADD on open background, and counted ADD] | Automatic ADD both un-hosted and counted. | R-194, R-195: faithful | **Missing**: R3-AUTO-ADD is open, and `dev.yaml:1796` has `synthesize_absent_add: false` |
| A15 | "Tui nghĩ bạn check cho qwen tự kiểm tra nếu ko ổn thì gọi claude haiku 5,5 nha" (CC answer 2026-10-08T13:08) | Qwen self-verifies; Haiku if Qwen is not good enough. Later narrowed by 202c (Haiku for evaluation only). | R-076, R-162: faithful to the later decision | In progress (VERIFIER-SELECT a2 running); not audited here |
| A16 | "Có, kiểm tra lại quyền (Recommended)" (CC answer 2026-10-08T13:08) | ADD may use the A3 references after rights are rechecked. | Not checked | **Unknown**: needs a trace of `auto_reference_synthesis.py` ADD with `synthesize_absent_add` on |

### (B) Generation

| ID | User words (source) | Meaning | Register | Built on INT |
|---|---|---|---|---|
| B1 | "dùng enhance_prompt (nếu có) còn ko dùng prompt thường + truy vấn thêm đối tượng nếu có từ prompt/enhance prompt (nếu có trong cơ sở dữ liệu) kết hợp lại để tạo ra output" (CC 2026-10-01T03:21) | Generation uses the enhanced prompt or the plain prompt, **plus objects retrieved from the DB, combined** to produce the output (Qwen-Image-2.1, FLUX.2 Klein, Ideogram later). | R-006: **narrowed** (keeps only the enhanced-else-plain rule). R-219: faithful but only added on 2026-10-09. | See B5-B8 |
| B2 | "1, Ok nha" (CC 2026-10-01T03:28 #1) [generation service in this repo] | Generation is a separately deployable service in this repository. | R-002: faithful | **Implemented**: `editor_service.py:1709` `POST /v1/images/generations` |
| B3 | "Tui nghĩ service sinh ảnh và service edit tui nghĩ chung ý nhỉ tại nó chỉ khác thêm ảnh input thui" (CC 2026-10-08T13:01) | One service per model exposes both Generations and Edit. | R-002 (188a): faithful | **Implemented** for Qwen. FLUX: `flux2_image_backend.py:300` `generate_batch` exists. Not qualified. |
| B4 | "Dùng qwen image 2.1 chính nha nhưng tui muốn flux.2 support generation luôn nha và global ediit nha" (CC answer 2026-10-08T23:10) [what generates R3-E2E images] | Qwen-Image-2.1 is the main generator; FLUX.2 must also generate and global-edit. | R-003: faithful. R-164/R-009 move E2E generation to FLUX: **broadened from an editing answer** (see Q4). | FLUX generation code: **implemented**. Profile: **missing** (B12). |
| B5 | "Tui tưởng đường generate là làm 2 điều lấy prompt user truy vấn vi6 database lấy top k keyword trong  từng keyword lấy top m ảnh reference sau đó làm ảnh reference cùng với prompt để làm input" (CC answer 2026-10-09T14:27) | Generation retrieves top-k keywords from the prompt, then the top-m images per keyword above threshold. The same intent is in B1 (2026-10-01) and in "flow từ caption + retrieval (ảnh reference/ co hoặc ko)" (CC 2026-10-06T13:51). | R-219 (223e): faithful. Before 2026-10-09: **not registered**. | **Missing**:<br>• no generation module imports retrieval;<br>• the auto-bundle principal is the correction service only (`dev.yaml:1569`);<br>• auto-reference modules are imported only by correction modules (grep over `src`). |
| B6 | "+ ảnh reference nếu có (ko thì vẫn generate) để generate luôn" (CC answer 2026-10-09T14:27) | The generator receives the references; with none, it generates from text as usual. | R-219: faithful | References into generation: **missing**. Evidence:<br>• the wire is text-only (`image_generation.py:1` "Strict text-only image requests"; `WIRE_FIELDS` `:48-63` has no image field);<br>• the route reads JSON only (`editor_service.py:1740` `read_generation_json`).<br>Text-only generation: **implemented** (it is the only path). |
| B7 | "có thể nhờ con VLM từ những bức ảnh reference + prompt để tạo ra final prompt cho từng model nha" (CC 2026-10-01T03:28 #3) and "còn ko lấy prompt + reference để VLM nó edit ok hơn" (CC answer 2026-10-09T14:27) | The enhancing VLM sees the reference images plus the prompt and writes a per-model final prompt. Ideogram JSON is deferred. | R-006, R-184, R-187: **narrowed** (no references, no per-model wording). R-219: faithful. | **Missing**: the enhancer sends no images (`prompt_enhancement.py:480-484` `images=()`). Per-model final prompt: **unknown** (one system prompt plus generator identity and token budget, `:358-361`). |
| B8 | "Bạn có thể gọi con VLM qwen 3,5 2B để enhance prompt cũng dc nha nếu có enhance prompt thì ưu tiên nó nha còn ko dùng prompt thường" (CC 2026-10-08T12:54) | Optional VLM enhancement; a supplied enhanced prompt has priority. This extends 2026-10-01 #2 "Truyền vào nha" (caller-supplied). | R-006, R-184: faithful for this sentence | Modes: **implemented** (`prompt_enhancement.py:372-390`). Production use: **narrowed**, because `vlm` mode needs a caller-supplied ledger and none passes one (`image_generation_client.py:272,319-323`; R-187 status). `dev.yaml:1960` mode `"off"`. |
| B9 | "À cái ehance prompt này là optional trong config nha có thể đến từ user (service khác) hoặc ko dùng hoặc như hiện tại all để enhance nha" (CC 2026-10-09T05:30); "cấu hình nha mặc định là tin luôn nha" and "Config chọn, request không đổi được" (answers 05:31) | Three modes chosen by config (off / caller / VLM); a caller-supplied prompt is trusted by default; the request cannot change the mode. | R-188: faithful | **Implemented**: `prompt_enhancement.py:3-4,372-390`; `dev.yaml:1960-1961` (`verify_caller_supplied: false`) |
| B10 | "Giữ chặt (Recommended)" (CC answer 2026-10-09T09:37) [R-187 strict ledger match] | A rewrite is used only when its ledger matches the original exactly. | R-200: faithful | **Implemented**: `prompt_enhancement.py:497-515`. Conflicts with B7 (Q2). |
| B11 | "Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha (có option chọn nha)" (CC 2026-10-01T03:28 #5) | Generation connects to verify/correct behind an option; generation-only runs come first. 202f made it one request. | R-008, R-165: faithful | **Missing**: no orchestration calls generation. `create_async_openai_images_generation_client` (`external_openai_services.py:505-511`) is used only by tests and `scripts/qwen21_generation_smoke.py`. Branch `r3-gen-correct` has design note N077 only (`76ff3ce`), and N077 omits references. |
| B12 | "Đúng rùi nha default bạn dùng con qwen image 2.1 nha cho cả generator và edititng nha" (CC 2026-10-01T03:35 #2) [the request may name its generator, else the profile default] | The request may choose the generator; a failure is never rerouted. | R-005: faithful, missing | **Missing**: one `generation:` block with one identity (`dev.yaml:1856-1866`); no per-request generator choice |
| B13 | "nếu dc bạn sinh nhiều ảnh mỗi request nếu dc nha" (CC 2026-10-01T03:35 #3) and "Không có tối đa nha chỉ có mặc dịnh là 2 nha" (03:39 #2) | Several images per request; `n` defaults to 2 with no product maximum (bounded by deadlines and backpressure). | **Not registered** | **Contradicted**: schema `max_n` `le=8` (`image_generation.py:204`); `dev.yaml:1881,1892` `n: 1`, `max_n: 2` |
| B14 | "(cái chọn ảnh tốt nhất này là auto hay user chọn nhỉ)" (CC 2026-10-01T03:35). The PM proposed automatic ranking by default plus `selection: manual` (03:35:57); the user's next turn (03:39) answered other points without objecting (implied acceptance, ARCH:122). | Best-of-n selection is automatic, with ranked candidates returned and a manual option. | **Not registered** | **Missing**: no selection code (grep for `best_of`, `select_best` and `selection` in `src`: none) |
| B15 | "Ok nha ... còn độ đo này tui muốn bạn làm auto nha" (CC 2026-10-01T03:35 #5) | Generation acceptance uses automatic VLM verification against the prompt and references, plus an automatic identity metric. | Not registered for generation | **Missing**: no generation verification path; it would come only through B11 |
| B16 | "7. Có nha" (CC 2026-10-01T03:28) [Gemini also as a cloud generator] | Gemini is a cloud generator. | **Wrong**: capability matrix says "not decided (Q-07)" (`REQUIREMENTS.md:13`). DI 202(g) records the PM default "parity ... Qwen and FLUX.2 only" with no user quote found (Q3). | **Missing**: `gemini_editor.py` has edit only, no text-to-image adapter |
| B17 | "8. Đúng rùi nha" (CC 2026-10-01T03:28) [Ideogram: adapter design only] | Ideogram 4.5 gets an interface design only, until weights exist. | Not registered | **Missing** (no `ideogram` in INT `src`); low impact |
| B18 | "Code xong + GPU 8GB thật chạy khoảng 5 prompt nha" (CC answer 2026-10-09T14:27) and "optional nha máy dev giữ nguyên còn vast tui muốn dùng turbo" | Vast rental is gated on editing, generation and retrieval passing about 5 live prompts on 8 GB. Turbo is optional and only for Vast. | R-216, 223: faithful | Gate open. Turbo profile not inspected (VAST-READY a2 running). |

### (C) Reference retrieval and knowledge DB

| ID | User words (source) | Meaning | Register | Built on INT |
|---|---|---|---|---|
| C1 | "Reference data này thì nó chia thành nhiều loại bắt buộc đúng, kiểu reference để cho hiểu context" (CX 2026-09-11T13:28 #3) | References are typed and hierarchical (uniform sub-variants with insignia; landmarks with sub-landmarks). | Knowledge rows (not re-checked) | A2 facets exist (`knowledge_auto_bundles.py:13` `facet_unconstrained`). Hierarchy depth: **unknown**. |
| C2 | "4. Đúng rùi nha" (CC 2026-10-01T03:28) [Qwen3.5-2B extracts objects, embedding match with a configurable threshold, no hard keyword matching] | Planner extraction then embedding match with a threshold. | Not registered as such; R-055 says "top-k above threshold" | Correction: **implemented**. Keywords come from planner ledger entities (`auto_reference_stage.py:6,189`); eligibility needs raw dense cosine ≥ `min_dense_cosine`, ranked by fused lexical+dense score (`knowledge_auto_bundles.py:10-13,608`). The threshold is provisional, waiting for A4 (`dev.yaml:1571`). Generation: **missing**. |
| C3 | "trong  từng keyword lấy top m ảnh reference" (CC answer 2026-10-09T14:27) | Top-m images per keyword. | R-219 (k, m and thresholds configurable): faithful | Correction: **narrowed**. Extras beyond the first image are sent only when they share the top image's identity key (`auto_references.py:564-567`, ATK-NEG-04). This is a PM safety design, not a user rule. Generation: **missing**. |
| C4 | "Tui có test thì để 10 vẫn ok nha" (CC answer 2026-10-09T01:47) | On servers the reference limit is configurable, up to about 10. | 156 (per-deployment limit): faithful | **Implemented** as config (`dev.yaml:1785` `total_reference_limit: 2` on dev) |

### (D) Prompt enhancement

D items are B7-B10 above. Supersession chain:
1. CC 2026-10-01T03:28 #2: caller-supplied.
2. CC 2026-10-08T12:54: VLM allowed, supplied prompt takes priority.
3. CC 2026-10-09T05:30/05:31: three config modes, trusted caller by default.
4. CC 2026-10-09T09:37: strict ledger.

The reference-seeing requirement (B7, from 2026-10-01 and 2026-10-09) was never withdrawn.

Two more points:
- The 2026-10-08T23:44 approval of "(a) tăng cường prompt mặc định tắt" covers the committed default (R-170). It does not remove `vlm` mode.
- `docs/upstream-integration.md` (initial commit `7b238cf`) says an enhanced prompt never promotes details to mandatory requirements. This is consistent with A2.

### (E) Automatic mode and verification as they affect A and B

| ID | User words (source) | Meaning | Register | Built on INT |
|---|---|---|---|---|
| E1 | "Tui target là pipeline phải tự động ý tui nhiên tránh false và chất lượng ảnh tốt nhất á" (CC 2026-10-08T13:17) | Both pipelines are automatic, with false passes minimised and the best quality. | Quality section (185, 186, 191): faithful | Editing: automatic mode in place (A12/A13). Generation: no verification path (B15). |
| E2 | "E2E là sử dụng cả embedding prompt enhance prompt vlm,.. ý" (CC 2026-09-24T14:55) | E2E must exercise retrieval (embedding), prompt enhancement and the VLM across the image models. | R3-E2E rows (not re-checked) | **Not run**. A generation E2E with retrieval cannot run, because B5-B7 are missing. |
| E3 | "tui muốn là piepline editing và geenration nó phải work perfect á" ... "Tui muốn bạn cần chứng minh ko làm dc nha chứ đừng pass cho xong á" (CC 2026-10-08T12:43) | Both pipelines are at product quality; prove shortfalls, never pass to finish. | 185/191: faithful | No live R3 evidence |

---

## 4. End-to-end flow: built vs asked

### A. Editing and correction

| Stage | User asked | Built on INT (CPU or contract only) | Gap |
|---|---|---|---|
| Input | Prompt, generated image, optional enhanced prompt, any caption format (A1) | Correction API takes the reviewed envelope; ledger from the original prompt | none known |
| Plan | Qwen3.5-2B ledger and plan | Implemented (R2) | - |
| Retrieval | Automatic top-k per keyword above threshold, two triggers, comparison flow (A6, A7) | Implemented but `references.mode: "off"` and `auto_bundle.enabled: false`; threshold provisional; comparison flow missing | A4 calibration and A5 comparison not queued (G-06) |
| Reference allocation | ≥1 per keyword by score, per-deployment cap, image-index prompts (A6, A9) | Implemented | Extras limited to the same identity (C3); minor |
| Edit route | FLUX.2 first on dev, native_only, semantic default, global edit allowed (A3-A5) | native_only, semantic and global edit set; **route order Qwen first** | **A5 contradicted** |
| Multi-pass | Optional, off, refuse overflow (A11) | Config present | - |
| ADD | Automatic open-background and counted (A14) | Off / missing | R3-AUTO-ADD open |
| Verify and outcome | Automatic by default; unverifiable gives best image unverified (A12, A13) | Implemented (CPU) | Verifier selection in progress |
| Live | 8 GB, then H200 | Nothing live in R3 | Whole-pipeline live run pending (R-216) |

### B. Generation

| Stage | User asked (B1, B5-B7, B11-B15) | Built on INT | Gap |
|---|---|---|---|
| 1. Retrieval | Prompt → planner objects → top-k keywords → top-m images above threshold | **None** for generation | **Missing (G1)** |
| 2. Enhancement | Optional; caller-supplied takes priority; else the VLM sees prompt plus references and writes a per-model prompt | Modes exist, but the VLM gets no images; `vlm` mode falls back without a ledger; dev `off` | **Missing references (G2); not wired (G3)** |
| 3. Generate | (Enhanced) prompt plus reference images through the reference-conditioned path; text-only when none | Text-only Generations wire and route | **Missing reference conditioning (G1)** |
| 4. n and selection | n default 2, no product maximum, automatic best-of-n, manual option | n=1, max_n 2 (schema ≤ 8); no ranking | **Contradicted (G6)** |
| 5. Generator choice | Per-request generator, profile default, never rerouted; FLUX and Qwen (Gemini, see Q3) | One identity block; `request.mode: disabled` (`dev.yaml:1875`) | **Missing (G5)** |
| 6. Correct | Optional generate-then-correct as one request; generation-only first | None (N077 design only, without references) | **Missing (G4)** |
| 7. Accept | Automatic VLM plus identity metric | None | **Missing (G4)** |

---

## 5. Gaps ranked by impact

| # | Gap | Fix / task |
|---|---|---|
| G1 | **Generation has no retrieval and no reference conditioning.** This is the user's core generation pipeline (B5, B6, C2, C3), and the Vast gate R-216 depends on it. | Run R3-GEN-RETRIEVAL as already registered (R-219), with these parts:<br>(a) a generation request accepts ordered reference images (multipart Images Edit-style, or an extended Generations schema) and both Qwen and FLUX backends route them to their reference-conditioned path, with per-model hard/soft limits (A10);<br>(b) an orchestrator, a generation stage, reuses the A2 auto-bundle client under a new principal: planner ledger → keywords → top-k/top-m above threshold → frozen bundle;<br>(c) image-index prompt compilation is reused from A1;<br>(d) with no match, text-only;<br>(e) tests for 0, 1 and over-cap keyword cases. |
| G2 | **The enhancing VLM never sees the references** (B7). | Pass the bundle images to `PromptEnhancer.enhance` (it currently calls with `images=()`) and record their hashes in the lineage. A per-generator system prompt, selected by generator identity, covers the "final prompt per model" part. |
| G3 | **The `vlm` enhancement mode is unusable in production**: no caller supplies the original ledger (R-187/R-206 open). | R3-ENHANCE-WIRING: the orchestrator from G1/G4 runs the planner once and passes the ledger. Then settle Q2: with the strict ledger match, almost every reference-informed rewrite will fall back. |
| G4 | **No generate-then-correct product flow and no generation acceptance** (B11, B15). | R3-GEN-CORRECT-FLOW. Extend N077 to include stages 1-3 above. The correction step should reuse the same frozen bundle instead of re-retrieving, and keep correction on the original prompt. |
| G5 | **Generation config is single-model and disabled** (B12, R-005). | Replace the `generation:` block with a map of generators (Qwen, FLUX) plus a profile default and a per-request `model` choice, with no rerouting. |
| G6 | **`n` and best-of-n contradict the user** (B13, B14). | Register both. Set `n` default 2 in profiles. Remove the product cap from the schema (`le=8`) or document it as a protocol bound. Add automatic ranking plus `selection: manual`. This depends on G4's verifier. |
| G7 | **Dev editing order puts Qwen first** (A5, `dev.yaml:1686`). | One-line profile change to FLUX first, with an override test (R-164). |
| G8 | **Register errors and omissions.** | Q-07/capability matrix "not decided" while the user said "Có nha" (B16). R-006/R-184 omit references (B7). n, best-of-n, Ideogram, per-request generator and the identity metric are not registered. Stale statuses: R-024, R-027, R-058, R-071 still describe pre-merge `dev.yaml`. PM fix: add rows citing the CC timestamps above. Make the 2026-10-01 answers a numbered decision row. |
| G9 | **Correction retrieval is off and uncalibrated; the trigger comparison is missing** (A6, A7). | Queue A4 (threshold calibration) and A5 (`on_vlm_mismatch` vs `always`, ADD on/off) with R3-E2E data, as G-06 already proposes. |
| G10 | **Automatic ADD is not done** (A14). | R3-AUTO-ADD (registered). |
| G11 | **Gemini cloud generator absent** (B16). | Depends on Q3. If wanted: a Gemini Generations adapter under `policy.allow_cloud`, inside the 20-call budget (ARCH:120). |
| G12 | **Ideogram adapter design absent** (B17). | Short design note only. Low priority. |

### Questions for the user (genuine conflicts only)

- **Q1. Over-cap rule for generation.**
  - 2026-10-01 #6 (PM proposal answered "6. Ok nha", CC 03:28): "Đối tượng bắt buộc thì không bao giờ bỏ; không đủ chỗ thì từ chối".
  - 2026-10-06 (CC answer 14:02): "Điểm cao, ≥1 ảnh/keyword (Recommended)". When there are more keywords than the cap, this drops the lowest keywords.
  - The later answer was given for correction. Does it also govern generation, or should generation refuse when a matched object cannot fit?
- **Q2. Strict ledger vs reference-informed enhancement.**
  - "Giữ chặt (Recommended)" (CC 2026-10-09T09:37) makes any rewrite that adds detail fall back to the plain prompt.
  - "lấy prompt + reference để VLM nó edit ok hơn" (CC 2026-10-09T14:27) asks the VLM to enrich the prompt from the references.
  - Should reference-derived descriptions be allowed as non-mandatory additions in generation (the ledger still from the original prompt), or should strict mode apply there too?
- **Q3. Gemini as a generator.**
  - "7. Có nha" (CC 2026-10-01T03:28).
  - DI 202(g) "188a parity applies to Qwen-Image-2.1 and FLUX.2 only". No user quote for 202(g) was found in the transcripts read; it matches the PM default for Q-07.
  - Is Gemini text-to-image still wanted?
- **Q4. Which model generates the E2E images on 8 GB.**
  - "Dùng qwen image 2.1 chính nha" (CC 2026-10-08T23:10, E2E images).
  - The FLUX preference (23:44) answered a question about dev *editing* order, but R-164 and 202e also apply it to E2E generation.
- **Q5. Retrieval source when a caller supplies an enhanced prompt.**
  - 2026-10-01T03:21: "truy vấn thêm đối tượng nếu có từ prompt/enhance prompt".
  - 2026-10-09T14:27: "lấy prompt user truy vấn".
  - Retrieve from the original prompt only, or from the enhanced prompt as well?

---

## 6. Process cause

| Gap | Entry point | How |
|---|---|---|
| G1, G2, G4-G6, G8, G11 | **Record-keeping, 2026-10-01** | The generation-feature answers (three rounds) went only into STATUS as "under clarification, nothing approved" (ARCH:104). They never got a decision number, DI row or plan entry. STATUS was later archived, so the answers fell out of the live context. |
| G1, G2 | **Decision 155 wording, 2026-10-06** | The user asked about "flow từ caption + retrieval" (13:51) and added editing two minutes later ("áp dụng cho pipeline editting hiện tại luôn", 13:58). The PM had proposed option (a), retrieval inside correction. DI 155 recorded "(also for existing correction)", and A1-A3 were briefed for correction only. The generation half was lost at the decision-recording step. |
| G2, G3 | **Decision 186 and R-006/R-184 (2026-10-08)** | Enhancement was registered from the 12:54 sentence alone, without the 2026-10-01 #3 requirement that the VLM sees references. The VLM-SELECT brief then built a text-only enhancer (`images=()`) and accepted it as done with "no production caller passes the ledger yet" (R-187 status). Review checked it against the narrowed register, not the user's words. |
| G6, G8 | **Register and gap-audit construction (2026-10-09)** | Both were built from DI rows 1-202 only. The 2026-10-01 answers and the Codex kickoff were outside their input. As a result, the gap audit proposed defaults (Q-06, Q-07) that contradicted existing user answers (B11, B16). |
| G4 | **Briefing** | GEN-QI21 and FLUX2-GEN were briefed as services ("text-only", `image_generation.py:1`); no task owned the product flow until 202f. N077 (2026-10-09) again omits retrieval because it cites R-165 and 186 only. |
| G7 | **Integration** | R-164 (202e) was recorded, but no task changed `ordered_service_ids`. The register shows it as "planned" with no owner action on the profile. |
| G9 | **Queue management** | A4/A5 stayed in IMPLEMENTATION_PLAN line 21 but were dropped from the active queue (G-06). |
| Stale register statuses | **Integration bookkeeping** | Merges (NATIVE-ONLY, SEMANTIC, AUTO-MODE) did not update R-row status columns. |

**Prevention (proposal):**
- Every multi-question answer round gets a decision row the same day, even when marked "future".
- Requirement rows quote the user's words, not a PM paraphrase.
- Every brief cites the user quote, not only the R-row.
- Reviewers check acceptance against the quote.

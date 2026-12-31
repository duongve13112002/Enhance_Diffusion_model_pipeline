> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Second Review: R3-FIX-282-B (Generation Pipeline & Concurrency)

- **Reviewer:** `fix282-gen-review-g`, Independent Reviewer (Gemini 3.8 Flash, Decision 130).
- **Target:** Branch `r3-fix282-gen-20261012`, `git diff 88ce3fad 01178470`.
- **Mode:** Static reasoned code-path analysis (no commands, no network, no subagents, decision 112).
- **Authoritative Rules:** Decisions 278, 280, 281a, 282a, 282g; CLAUDE.md sections 5, 7, 8, 10.

---

## 1. Executive Summary & Verdict

The implementation in `01178470` delivers substantial, well-architected progress across batch queuing, single heavy-hold scheduling, multi-item Images Edit, and multilingual script widening:
1. `windowed` dispatch in `generation_pipeline.py` maintains plan-order ingestion determinism, enforces fail-closed cancellation/overrun cleanup, and prevents GPU lease starvation across sub-batches on single-tenant hardware.
2. `images_edit_many` in `editor_service.py` provides a bounded per-seed loop with early deadline infeasibility rejection (504) and zero partial returns.
3. Script admission widens to 22 tokenizer-backed families with robust rejection of confusables (`script_mixed`), control characters (`control_character`), and numerals.

However, two findings violate binding user decisions and prevent unconditional acceptance:
- **Finding 1 (P2, Decision 278):** Generation `n > 64` is refused at admission as `n_exceeds_job_protocol_bound`. While 64 reflects internal single-job record bounds (1 MiB) and acceptance verifier model limits, it functions as a disguised product cap on user quantity, violating Decision 278 ("ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok").
- **Finding 2 (P2, Decision 282g):** The introduction of `_CORE_STEMS` prefix matching in `generation_keyword_gate.py` reintroduces a hard lexical prefix rule that marks derivations (`exceptional`, `absentee`, `lackluster`, `prohibitive`) as unliftable cues (`key=None`), stripping the trusted VLM ledger of authority to admit affirmative entities, contrary to Decision 282g ("negation is decided by the VLM, not by word suffixes").

**Verdict: RETURN** pending resolution of Findings 1 and 2.

---

## 2. Findings Table

| ID | Severity | File & Line | Bug Class | Summary |
|---|---|---|---|---|
| **F-01** | **P2** | `src/image_correction/generation_registry.py:47`, `src/image_correction/generation_registry.py:490` | Disguised Product Cap | `n > 64` refused as `n_exceeds_job_protocol_bound`, violating Decision 278 |
| **F-02** | **P2** | `src/image_correction/generation_keyword_gate.py:1070`, `:1161`, `:1192` | Lexical Authority Inversion | `_CORE_STEMS` prefix check creates unliftable cues overriding VLM affirmative typing (Decision 282g) |
| **F-03** | **P3** | `src/image_correction/generation_keyword_gate.py:801-815`, `generation_keywords.py:487` | Asymmetric Safety Posture | Untyped negation in 19 sibling scripts admitted if planner misses it (Residual R-F2) |

---

## 3. Detailed Finding Reports

### Finding F-01: Disguised product cap `n > 64` violates Decision 278
- **Severity:** P2 (Violated user decision 278 is at least P2).
- **File:line:** [`src/image_correction/generation_registry.py:47-49`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py#L47-L49), [`src/image_correction/generation_registry.py:490-492`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py#L490-L492).
- **Exact input or probe:** `POST /v1/generation/jobs` with payload `{"prompt": "A serene mountain lake", "n": 65}`.
- **Observed:** Request is rejected at admission with HTTP 400 `JobProtocolBoundError` (`code: "n_exceeds_job_protocol_bound"`, `detail: "n: 65 requested, job protocol bound 64"`).
- **Expected:** In Decision 278, the user explicitly commanded: *"ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok"*. Decision 282a reinforces that large image counts must be batched and queued, never refused. While 64 corresponds to the acceptance model limit (`_MAX_CANDIDATES = 64`) and the single SQLite record limit (`1 MiB` in `generation_jobs.py`), neither external protocol standards (e.g., OpenAI API) nor wire contracts define 64. Labeling an internal architectural and persistence limit as an immutable "protocol bound" turns it into a disguised product cap. Note that [`images_edit_endpoint.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/images_edit_endpoint.py#L97) admits $n$ up to 999,999 without a 64 cap.
- **Impact:** Legitimate user requests for quantities above 64 are blocked at the front door, directly contravening the user's primary design intent.
- **Minimal fix:**
  1. Either chunk generation jobs into linked sub-jobs of size $\le 64$ coordinated by a parent job, or stream candidate records to prevent exceeding the 1 MiB record threshold;
  2. Admit $n$ up to the parser bound (e.g. 999,999) and schedule constituent batches through the existing queue.
- **Bug class:** Disguised Product Cap / Decision 278 Non-Compliance.
- **Siblings probed:** [`images_edit_endpoint.py:images_edit_count`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/images_edit_endpoint.py#L2386) (allows $n \le 999,999$; clean); `check_deadline_feasible` (refuses only from measured `seconds_per_call`; clean); `image_generation.py:max_n` (mirrors worker protocol limit 8; clean).

---

### Finding F-02: `_CORE_STEMS` prefix rule reintroduces keyword negation authority over VLM
- **Severity:** P2 (Violated user decision 282g is at least P2).
- **File:line:** [`src/image_correction/generation_keyword_gate.py:1070`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L1070), [`src/image_correction/generation_keyword_gate.py:1161-1162`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L1161-L1162), [`src/image_correction/generation_keyword_gate.py:1192-1193`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L1192-L1193).
- **Exact input or probe:** Natural language prompt `"A still life painting of an exceptional cake"`, where the VLM planner correctly types `"exceptional cake"` as affirmative `ENTITY` with no negative dependencies.
- **Observed:**
  1. In `_word_denial(token)`, `skeleton.startswith(_CORE_STEMS)` matches `"except"` on `"exceptional"`.
  2. Because `"exceptional"` is not in `_LIFTABLE_CUES`, `_word_denial(token, liftable=False)` returns `NEGATION_CUE`.
  3. In `denial_cues(text)`, `liftable` evaluates to `False`, appending `(start, end, None)` with key `None`.
  4. In `_denial(candidate, lifted)`, `any(key is None ...)` immediately returns `NEGATION_CUE`.
  5. Keyword extraction fails with `negation_scope_unproven`, blocking reference retrieval.
- **Expected:** Decision 282g mandates: *"negation is decided by the VLM, not by word suffixes (-less, -free)"*. While the implementer correctly deleted `_PRIVATIVE_SUFFIXES`, adding `_CORE_STEMS` (`"lack"`, `"absen"`, `"except"`, `"exclud"`, `"avoid"`, `"prohibit"`, `"forbid"`, `"omit"`) with `startswith()` reintroduces a prefix stem rule. Affirmative English words (`exceptional`, `absentee`, `lackluster`, `prohibitive`, `avoidable`) are permanently treated as unliftable negation cues, completely overriding the VLM's affirmative typing without possibility of waiver.
- **Impact:** Affirmative reference retrieval is over-refused on valid vocabulary words, re-entrenching lexical regex authority above the VLM.
- **Minimal fix:**
  1. Remove `_CORE_STEMS` prefix checking (`skeleton.startswith(_CORE_STEMS)`);
  2. Keep true negative words in `_ENGLISH_NEGATION` as exact whole words (`absent`, `absence`, `absences`, `excluding`, `except`, `exceptions`);
  3. Add non-core removal/avoidance whole-word derivations to `_LIFTABLE_CUES` so that the trusted VLM ledger retains authority to waive them when typed affirmatively.
- **Bug class:** Lexical Authority Inversion / Decision 282g Violation.
- **Siblings probed:** `_PRIVATIVE_SUFFIXES` (deleted; clean); `_LIFTABLE_CUES` (properly waived via `CueWaiver`; clean); `_ENGLISH_NEGATION` (exact words; clean).

---

### Finding F-03: Sibling scripts lack lexical defense-in-depth against planner negation omission (Residual R-F2)
- **Severity:** P3 (Acceptable residual under Plan B8 and Decision 282g, but creates an asymmetric fail-open safety risk under Decisions 185/191).
- **File:line:** [`src/image_correction/generation_keyword_gate.py:801-815`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L801-L815), [`src/image_correction/generation_keywords.py:487-533`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keywords.py#L487-L533).
- **Exact input or probe:** Natural language prompt in Greek (`"γάτα χωρίς καπέλο"`), Arabic (`"قطة بدون قبعة"`), Devanagari (`"बिना टोपी के बिल्ली"`), Thai (`"แมวไม่มีหมวก"`), Japanese Kana (`"帽子のない猫"`), or Korean Hangul (`"모자 없는 고양이"`) ("cat without hat"), where the VLM planner hallucinates or omits the negation, typing the phrase as an affirmative `ENTITY`.
- **Observed:** Because `generation_keyword_gate.py` defines lexical negation cues only for Latin (`_ENGLISH_NEGATION`, `_ACCENTED_CUES`) and Han ideographs (`_CJK_CUES`), the gate admits the query, retrieving reference images for the negated object ("hat"). In contrast, an equivalent English prompt (`"cat without hat"`) fails closed as `negation_scope_unproven` even if the planner omits the negation.
- **Expected:** In accordance with Plan Row B8 and Decision 282g, relying on the VLM ledger for scripts lacking curated lists is documented behavior. However, per Decisions 185 and 191 (minimize false passes), this creates an asymmetric safety gap where 19 out of 22 admitted scripts fail open on planner errors.
- **Impact:** Reference retrieval may supply unwanted references for non-Latin/non-Han prompts if the planner is imperfect.
- **Minimal fix:** Maintain tracking as Residual R-F2; schedule future addition of curated multi-script negative particles or post-retrieval VLM verification.
- **Bug class:** Asymmetric Safety Posture / Fail-Open Residual.
- **Siblings probed:** Cyrillic, Greek, Arabic, Hebrew, Devanagari, Bengali, Tamil, Thai, Malayalam, Telugu, Gujarati, Kannada, Georgian, Ethiopic, Khmer, Sinhala, Lao, Myanmar, Armenian, Gurmukhi.

---

## 4. Architectural Analysis & Open Questions

### Q1: `n > 64` Protocol Bound vs Product Cap
The implementer notes that candidates per job are bounded at 64 by acceptance models (`generation_acceptance.py`) and by the 1 MiB SQLite record size (`generation_jobs.py`). However, under Decision 278:
- A user-facing boundary that terminates a request with HTTP 400 is perceived as a product cap.
- The minimal compliant resolution is parent-child job decomposition: a submission for $n=120$ should transparently allocate Sub-Job 1 ($n=64$) and Sub-Job 2 ($n=56$), aggregate results, and return them under a unified handle.

### Q2: Images Edit $n > 1$ Identical Bytes Rule
In [`images_edit_endpoint.py:2458`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/images_edit_endpoint.py#L2458), `len(digests) != len(finished)` raises `ValueError("Images Edit items returned identical candidates")`, yielding HTTP 500 `invalid_output`.
- **Analysis:** In diffusion inpainting with varying PRNG seeds (`seed + i`), the mathematical probability of identical decoded candidate PNG bytes is $< 10^{-100}$. Duplicate candidate digests indicate that the editor backend ignored the seed parameter, which constitutes a silent failure.
- **Verdict:** The rule is sound and fail-closed. It prevents returning duplicate images when variations were requested.

### Q3: GPU Lease Continuity in Windowed Dispatch (Invariant I-CONC-2)
In [`generation_pipeline.py:2731-2737`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_pipeline.py#L2731-L2737), `_generate` wraps `loop` (which executes `windowed(width)`) inside a single `self._stage(..., heavy=True)`.
- **Analysis:** On dev (`parallel_calls: 1`), sub-batches execute sequentially under an unbroken hold of `self._heavy`. On multi-GPU configurations (`parallel_calls: 2`), `windowed` launches up to `width` tasks concurrently. Sub-batches never release the GPU lease between calls, preventing lease starvation or heavy-stage deadlock (pre-mortem Riskiest #3).

---

## 5. Clean Dimensions Coverage Table

| Dimension | Verification Evidence (Reasoned Trace) | Status |
|---|---|---|
| **Seed Determinism** | [`generation_registry.py:plan_generation_calls`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py#L527): monotonic consecutive sequence `[S0 .. S0 + n - 1]` with no duplicates or wrap-arounds. | **CLEAN** |
| **Provisional vs Measured Batch Config** | [`generation_registry.py:GeneratorBatchSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py#L2154): `status: measured` strictly requires `measurement_sha256` (64 hex); `seconds_per_call` requires measured status. | **CLEAN** |
| **Feasibility Refusal Truthfulness** | [`generation_registry.py:check_deadline_feasible`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py#L495): evaluates only when `seconds_per_call` is measured; provisional profiles never refuse on guesses. | **CLEAN** |
| **Windowed Dispatch Order** | [`generation_pipeline.py:windowed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_pipeline.py#L2660): `started[0]` awaited first, preserving strict plan-order ingestion index regardless of completion order. | **CLEAN** |
| **Fail-Closed Overrun & Cancel** | [`generation_pipeline.py:loop`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_pipeline.py#L2694): `finally` cancels and awaits all tasks in `started`; `inflight` marked as `failed_seeds`; incomplete deliveries add `CAP_N_INCOMPLETE`. | **CLEAN** |
| **Images Edit Loop & Early 504** | [`editor_service.py:images_edit_many`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/editor_service.py#L1822): halts before item $i > 0$ if remaining budget $< longest$; any non-completed item fails the entire request. | **CLEAN** |
| **Script Allowlist Enforcement** | [`generation_keyword_gate.py:_script_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L795): enforces 22 allowlisted families; unlisted scripts yield `script_unsupported`; mixed yield `script_mixed`. | **CLEAN** |
| **Unicode Controls & Compatibility** | [`generation_keyword_gate.py:_control_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L785): blocks default-ignorable (ZWJ/ZWNJ), control codes, and NFKC-unstable forms (`COMPATIBILITY_FORM`). | **CLEAN** |
| **Numeral Defense-in-Depth** | [`generation_keyword_gate.py:_reference_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L1145): Western Arabic, Arabic-Indic, Devanagari, Thai, and Fullwidth digits all rejected as `NUMERAL`. | **CLEAN** |
| **R-239 Sense Disambiguation** | [`generation_references.py:517`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_references.py#L517): `waived_numbers` and `waived_cues` cleanly segregated; neither alters the other's gate logic. | **CLEAN** |
| **Batch Measurement Script** | [`scripts/generation_batch_measure.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/scripts/generation_batch_measure.py): paths strictly validated under `runs/`, FLUX.2 only on dev (Decision 280), VRAM/client context cleanly released in `finally`. | **CLEAN** |
| **Configuration Audit Completeness** | New keys validated with explicit models, no hidden defaults, documented in `configs/README.md`, present across all 5 profiles. | **CLEAN** |

---

## 6. Qualification Hash Scope & Stale Routes

The following source files modified in `01178470` lie within qualification hash scopes:
- [`src/image_correction/editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/editor_service.py)
- [`src/image_correction/images_edit_endpoint.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/images_edit_endpoint.py)
- [`src/image_correction/image_generation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/image_generation.py)
- [`src/image_correction/generation_registry.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_registry.py)

**Stale Routes Requiring Requalification in the GPU Round:**
1. `capacity-one` (capacity qualification);
2. `flux-http` (FLUX.2 HTTP edit endpoint qualification);
3. `gemini-reference` (Gemini reference qualification);
4. `qwen-http` (Qwen-Image-2.1 HTTP endpoint qualification);
5. `qwen-service` (Qwen-Image-2.1 service concurrency qualification);
6. `served` (served route qualification).

---

## 7. Actionable Remediation Plan

To move this change to `ACCEPT`:
1. **Resolve F-01:** Remove `n > 64` rejection at admission. Either implement linked sub-job dispatch for $n > 64$ or document a user-approved phased migration plan where parent-child job scheduling handles arbitrary $n$.
2. **Resolve F-02:** Remove `_CORE_STEMS` prefix checking in [`generation_keyword_gate.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/generation_keyword_gate.py#L1070). Enumerate genuine negative words as exact whole words, and add valid non-core removal/avoidance derivations into `_LIFTABLE_CUES` to restore VLM semantic authority per Decision 282g.
3. **Re-run qualification:** Execute the live batch measurement script (`scripts/generation_batch_measure.py`) on dev FLUX.2 and requalify stale routes during the subsequent GPU round.

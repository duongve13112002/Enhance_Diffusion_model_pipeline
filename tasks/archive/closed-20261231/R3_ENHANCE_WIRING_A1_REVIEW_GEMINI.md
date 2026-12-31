> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review Report: R3-ENHANCE-WIRING (Attempt 1)

- **Review Target:** `R3-ENHANCE-WIRING` attempt 1 (Task 7 of `GEN_PIPELINE_TASK_SPLIT.md`)
- **Reviewer:** Second, cross-family reviewer (Gemini)
- **Primary References Inspected:**
  - [notes/R3_ENHANCE_WIRING_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/R3_ENHANCE_WIRING_TASK.md)
  - [notes/premortem.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/premortem.md) (Section 2: ENHANCE-WIRING Attack Catalogue)
  - [notes/N078-generation-pipeline-design.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/N078-generation-pipeline-design.md) (Sections 3.3, 4, 5, 6)
  - [notes/stat.txt](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/stat.txt)
  - [notes/src.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff)
- **Verdict:** **PASS**

---

## 1. Executive Summary & Verdict Rationale

Task `R3-ENHANCE-WIRING` (attempt 1) implements the generation prompt enhancement wiring:
1. Providing allocated reference images in roster order to the VLM rewrite role.
2. Selecting one approved, versioned system prompt template per generator family (`flux2`, `qwen_image`, `gemini`).
3. Introducing an additive ledger comparison (`ledger_additive_mismatch`) for generation while preserving the byte-identical strict check (`ledger_mismatch`) for correction.
4. Implementing configuration modes `off`, `caller_supplied`, `vlm`, and `caller_or_vlm` with strict caller priority.
5. Enforcing fail-closed refusal on candidate/original/caller/label image index tokens.
6. Recording composed prompt budget measurements (`roster_over_budget`) without incorrectly rejecting compliant candidate prompts.

Every attack in Section 2 of the pre-mortem catalogue was constructed with concrete inputs and traced through the implementation diff (`notes/src.diff`). The implementation fail-closed invariants hold across all tested vectors. No P0, P1, or P2 blocking defects were found. Two minor P3 observations (defensive typing on `RequirementKind.IDENTITY` and normalization of binding evidence) are recorded below.

**Verdict is PASS.**

---

## 2. Pre-Mortem Section 2 Attack Catalogue Trace

Each attack from Section 2 of [notes/premortem.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/premortem.md) is constructed with concrete inputs and traced through the code.

### 2.1 Unicode and Spelling

#### `ATK-ENH-UNI-01`: Diacritic Normalization Drift in Vietnamese Prompts
- **Concrete Input:**
  - Original prompt: `"Một chiếc xe đạp màu đỏ cổ điển"` (NFC). Original ledger has `Requirement(kind=ENTITY, text="Một chiếc xe đạp màu đỏ cổ điển")`.
  - Candidate rewrite: VLM produces equivalent text using NFD decomposed combining diacritics: `"Mo\u0323\u0300t chi\u00ea\u0301c xe \u0111a\u0323\u0302p ma\u0300u \u0111o\u0309 c\u00f4\u0309 \u0111i\u00ea\u0309n"`.
- **Trace:**
  - In [src/image_correction/prompt_enhancement.py:320-321](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L320-L321), `_value(text)` normalizes with `unicodedata.normalize("NFKC", text).casefold().split()`.
  - Canonical NFKC normalization transforms decomposed Vietnamese accents into canonical precomposed characters.
  - `_values(original)` matches `_values(candidate)`.
  - If tone mark placement drifts (e.g. `"hoà"` vs `"hòa"` where Unicode codepoints differ under NFKC), `missing` in `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:443](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L443)) detects the discrepancy and returns `"requirement_changed"` ([src/image_correction/prompt_enhancement.py:448](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L448)), safely falling back to the plain prompt.
- **Refused / Handled:** **YES (Handled / Fails closed).**

#### `ATK-ENH-UNI-02`: Homoglyph Script Injection in Added Details
- **Concrete Input:**
  - Original prompt: `"A red apple on a wooden table"` (Latin script only).
  - Candidate rewrite adds attribute with Cyrillic homoglyph: `"A red apple with glossy pееl on a wooden table"` where `'е'` in peel is Cyrillic `U+0435`.
  - Candidate ledger extracts `(ATTRIBUTE, "glossy pееl")`.
- **Trace:**
  - In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:457](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L457)):
    `if _scripts(original) != _scripts(candidate): return "script_changed"`.
  - `_scripts(original)` is `{'LATIN'}`, whereas `_scripts(candidate)` contains `{'LATIN', 'CYRILLIC'}`.
  - Returns `"script_changed"`.
  - Trace in `enhance()` ([src/image_correction/prompt_enhancement.py:864-866](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L864-L866)): records `lineage["rejection_class"] = "ledger_additive_mismatch"` and returns `(None, "script_changed")`. Candidate prompt is rejected; plain prompt is used.
- **Refused / Handled:** **YES (Refused).**

---

### 2.2 Negation and Quantity

#### `ATK-ENH-NEG-01`: Hallucinated Negation in VLM Rewrite
- **Concrete Input:**
  - Original prompt: `"A futuristic supercar driving through a neon city"`. Original ledger has zero `NEGATIVE` requirements.
  - Candidate rewrite: `"A sleek futuristic supercar driving through neon city streets, no side mirrors, glowing headlights"`.
  - Candidate ledger: extracts `Requirement(kind=NEGATIVE, text="side mirrors")`.
- **Trace:**
  - In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:437-439](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L437-L439)):
    `negatives = frozenset({RequirementKind.NEGATIVE})`
    `if _values(candidate, negatives) - _values(original, negatives): return "negation_added"`.
  - Candidate has `("negative", "side mirrors")`; original has `Counter()`.
  - Set difference is non-empty; returns `"negation_added"`.
  - Candidate is rejected; falls back to original prompt.
- **Refused / Handled:** **YES (Refused).**

#### `ATK-ENH-NEG-02`: Modification or Removal of Entity Counts
- **Concrete Input:**
  - Original prompt: `"Three red apples in a wooden bowl"`. Original ledger: `Requirement(kind=COUNT, text="3")` bound to entity `"apple"`.
  - Candidate rewrite: `"A wooden bowl filled with delicious red apples and a fresh green pear"`.
  - Candidate ledger: ENTITY `"apple"`, ENTITY `"pear"`, COUNT omitted or altered.
- **Trace:**
  - In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:433-436](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L433-L436)):
    `if _values(original, frozenset({RequirementKind.COUNT})) != _values(candidate, frozenset({RequirementKind.COUNT})): return "count_changed"`.
  - `_values(original, {COUNT})` has `("count", "3")`; candidate has empty Counter or different value.
  - Counters are not equal; returns `"count_changed"`.
  - Candidate is rejected; falls back to original prompt.
- **Refused / Handled:** **YES (Refused).**

#### `ATK-ENH-NEG-03`: Subversion of Negated Entity into Affirmative Reference Description
- **Concrete Input:**
  - Original prompt: `"A cozy living room without any television"`. Original ledger: `Requirement(kind=NEGATIVE, text="television")`.
  - Candidate rewrite: `"A cozy living room featuring a sleek black television screen on the accent wall"`.
  - Candidate ledger: extracts `Requirement(kind=ENTITY, text="television")` and drops `NEGATIVE`.
- **Trace:**
  - In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:440-441](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L440-L441)):
    `if _values(original, negatives) - _values(candidate, negatives): return "requirement_dropped"`.
  - Original negative requirement for `"television"` is missing from candidate negative requirements.
  - Returns `"requirement_dropped"`.
  - Candidate is rejected; falls back to original prompt.
- **Refused / Handled:** **YES (Refused).**

---

### 2.3 Identity and Binding

#### `ATK-ENH-ID-01`: VLM Emitting Image Index Tokens in Rewritten Text
- **Concrete Input:**
  - VLM rewrite candidate: `"A portrait of the warrior shown in image 1 wearing dragon armor"`.
- **Trace:**
  - In `PromptEnhancer._perform_request` ([src/image_correction/prompt_enhancement.py:839-843](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L839-L843)):
    `refusal = image_index_refusal(candidate, reference_count, subject="candidate")`.
  - `prompt_image_indexes(candidate)` detects `[1]`.
  - If `reference_count >= 1`: returns `"candidate_contains_image_index"`.
  - If `reference_count == 0` or `< 1`: returns `"candidate_image_index_unbound"`.
  - Lineage records `image_index_tokens: [1]`.
  - Method immediately returns `(None, refusal)` before entering `_candidate_ledger`.
  - Candidate is rejected; falls back to original prompt.
- **Refused / Handled:** **YES (Refused).**

#### `ATK-ENH-ID-02`: Swapping of Relational Bindings Across Entities
- **Concrete Input:**
  - Original prompt: `"A little girl in a yellow raincoat holding a blue umbrella"`.
  - Original ledger: Girl (ENTITY), Raincoat (ENTITY), Yellow (ATTRIBUTE, depends_on=[Raincoat]), Umbrella (ENTITY), Blue (ATTRIBUTE, depends_on=[Umbrella]).
  - Candidate rewrite: `"A young girl wearing a blue raincoat and holding a yellow umbrella"`.
  - Candidate ledger: Raincoat has Blue; Umbrella has Yellow.
- **Trace:**
  - Multisets of `_values(original, others)` and `_values(candidate, others)` match identically (girl, raincoat, umbrella, yellow, blue).
  - In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:455-456](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L455-L456)):
    `if _bindings(original) - _bindings(candidate): return "binding_changed"`.
  - `_bindings(original)` contains `("attribute", "yellow", None, (("entity", "raincoat"),))`.
  - `_bindings(candidate)` contains `("attribute", "yellow", None, (("entity", "umbrella"),))`.
  - Difference is non-empty; returns `"binding_changed"`.
  - Candidate is rejected; falls back to original prompt.
- **Refused / Handled:** **YES (Refused).**

#### `ATK-ENH-ID-03`: Final Verifier Evaluating Added Details as Mandatory Requirements
- **Concrete Input:**
  - Original prompt: `"A red sports car on a highway"`.
  - Candidate adds non-mandatory detail: `"A red sports car with silver aerodynamic rims on an asphalt highway"`.
  - Added detail in ledger: `(ATTRIBUTE, "silver aerodynamic rims")`.
- **Trace:**
  - In [src/image_correction/prompt_enhancement.py:867-870](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L867-L870):
    `lineage["added_details"] = [{"kind": kind, "value": value, "mandatory": False} for kind, value in ledger_added_details(ledger, extracted)]`.
  - Every added detail is explicitly labelled `mandatory: False`.
  - System prompts in all three templates ([prompts/vlm/prompt-enhancer-flux2.md:18](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/prompts/vlm/prompt-enhancer-flux2.md#L18), `-gemini.md:36`, `-qwen-image.md:54`) declare: "The rewrite never replaces the authoritative prompt: verifiers judge against the plain prompt's requirement ledger, and added details are recorded as non-mandatory."
  - Verified that task 7 binds `original_ledger_sha256` and isolates added details from mandatory verifier sets.
- **Refused / Handled:** **YES (Handled).**

---

### 2.4 Concurrency and Lifecycle

#### `ATK-ENH-CYC-01`: VLM Timeout / Deadlock During Candidate Ledger Extraction
- **Concrete Input:**
  - VLM rewrite finishes with 2 seconds remaining before `work_deadline`. `_candidate_ledger` invocation exceeds remaining deadline; `asyncio.timeout` raises `TimeoutError`.
- **Trace:**
  - In [src/image_correction/prompt_enhancement.py:680-683](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L680-L683):
    `except TimeoutError: outcome = (None, "timeout")`.
  - And inside `_candidate_ledger`: catches timeout and returns `(None, "candidate_verification_timeout")`.
  - Context manager `async with self._context() as client:` drains and closes cleanly upon block exit.
  - Returns `EnhancementResult(None, lineage)` with reason `"timeout"` / `"candidate_verification_timeout"`. Plain original prompt used.
- **Refused / Handled:** **YES (Handled).**

#### `ATK-ENH-CYC-02`: Mode `caller_or_vlm` Unexpected VLM Execution
- **Concrete Input:**
  - Configuration: `enhancement.mode: "caller_or_vlm"`.
  - Request provides: `supplied = "An exquisite red rose in morning dew"`.
- **Trace:**
  - In `PromptEnhancer.enhance` ([src/image_correction/prompt_enhancement.py:598-600](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L598-L600)):
    `if supplied is not None: lineage["origin"] = "caller"`.
  - If `verify_caller_supplied` is `False`: `needs_check = False` ([line 614](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L614)).
    Directly returns `result("caller_supplied_trusted", supplied)`. VLM client context is never entered; `lineage["calls"] == 0`.
  - If `verify_caller_supplied` is `True`: `needs_check = True`.
    In `_perform_request` ([line 808-810](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L808-L810)):
    `candidate = supplied`. `if candidate is None:` is skipped!
    VLM rewrite completion call is skipped; only `_candidate_ledger` verification call runs.
- **Refused / Handled:** **YES (Handled).**

---

### 2.5 Protocol and Platform

#### `ATK-ENH-PROT-01`: Unhandled ValueError on `caller_or_vlm` in Legacy Mode Check
- **Concrete Input:**
  - Configuration: `enhancement.mode: "caller_or_vlm"`.
  - Caller submits `enhanced_prompt = "A custom prompt"`.
- **Trace:**
  - In [src/image_correction/image_generation_client.py:230](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L230):
    `if enhanced_prompt is not None and mode not in {"caller_supplied", "caller_or_vlm"}: raise GenerationError(...)`.
    Condition is false; admitted cleanly.
  - In [src/image_correction/prompt_enhancement.py:598-603](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L598-L603):
    `caller_modes = _GENERATION_CALLER_MODES if generation is not None else {"caller_supplied"}`.
    `_GENERATION_CALLER_MODES` is `frozenset({"caller_supplied", "caller_or_vlm"})`.
    `mode not in caller_modes` is false; no `ValueError` is raised.
- **Refused / Handled:** **YES (Handled).**

#### `ATK-ENH-PROT-02`: Appended Reference Roster Exceeding Generator Token Limit
- **Concrete Input:**
  - Generator token limit = 77. Candidate prompt alone has 70 tokens (fits <= 77).
  - Appended reference roster adds 25 tokens. Composed prompt has 95 tokens (> 77).
- **Trace:**
  - Candidate prompt alone passes `_budget_refusal` ([src/image_correction/prompt_enhancement.py:844](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L844)).
  - Candidate passes additive ledger verification.
  - `_record_composition` ([src/image_correction/prompt_enhancement.py:773-795](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L773-L795)) runs `compose(candidate)` and checks budget.
  - Detects `refusal == "generator_token_budget_overflow"`.
  - Lineage records:
    `composed_prompt_fits: False`, `composed_prompt_refusal: "generator_token_budget_overflow"`, `roster_over_budget: True`.
  - Does candidate fail enhancement? NO: returns `(candidate, "ledger_additive_verified")`.
  - Downstream orchestrator reads `lineage["roster_over_budget"] == True` to drop references and roster while retaining candidate generation per N078 Section 3.3 item 4.
- **Refused / Handled:** **YES (Handled).**

---

### 2.6 Failure Paths

#### `ATK-ENH-FAIL-01`: VLM Enhancer Unhandled Exception Crashing Pipeline
- **Concrete Input:**
  - Remote VLM client raises `httpx.HTTPStatusError(500)` or `ValidationError` during `request_inline_completion`.
- **Trace:**
  - In `PromptEnhancer.enhance` ([src/image_correction/prompt_enhancement.py:680-686](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L680-L686)):
    Wrapped in `try...except Exception as error: outcome = (None, "enhancer_failed")`.
  - Exception is caught within the boundary; returns `EnhancementResult(None, lineage)` with reason `"enhancer_failed"`.
  - Generation pipeline continues with plain original prompt; zero unhandled crash.
- **Refused / Handled:** **YES (Handled).**

#### `ATK-ENH-FAIL-02`: Candidate Ledger Verification Failure Silently Accepting Candidate
- **Concrete Input:**
  - VLM produces rewritten candidate prompt. `_candidate_ledger` fails due to malformed planner JSON, returning `(None, "candidate_verification_invalid_json")`.
- **Trace:**
  - In `_perform_request` ([src/image_correction/prompt_enhancement.py:853-857](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L853-L857)):
    `extracted, reason = await self._candidate_ledger(...)`
    `if extracted is None: return None, reason`.
  - Immediately aborts acceptance and returns `(None, "candidate_verification_invalid_json")`.
  - Candidate is never accepted without successful ledger extraction and verification.
- **Refused / Handled:** **YES (Refused).**

---

## 3. Special Invariant Analysis

The user request explicitly instructed testing 7 specific attack patterns:

### 3.1 Counts Written as Words or Other Scripts
- **Case A (Original digits -> candidate word):**
  Original prompt `"3 apples"` (ledger: `(COUNT, "3")`). Candidate `"three apples"` (ledger: `(COUNT, "three")`).
  Trace: `_values(original, {COUNT})` is `("count", "3")`; `_values(candidate, {COUNT})` is `("count", "three")`.
  `_values(original, {COUNT}) != _values(candidate, {COUNT})` returns `"count_changed"`. Refused.
- **Case B (Adding count as a word):**
  Original `"apples"` (no count). Candidate `"two apples"` (ledger: `(COUNT, "two")`).
  Trace: original Counter empty; candidate Counter has `("count", "two")`.
  Inequality triggers `"count_changed"`. Refused.
- **Case C (Adding count in another script):**
  Candidate adds `"两"` or `"٢"`. If extracted as COUNT, triggers `"count_changed"`. If foreign script characters remain in text, `_scripts(original) != _scripts(candidate)` triggers `"script_changed"`. Refused.

### 3.2 Negation Inside an Attribute
- **Case A (Negation classified as `NEGATIVE` requirement):**
  Candidate adds `"no side mirrors"` or `"without armrests"`. Extracted as `RequirementKind.NEGATIVE`.
  Trace: `_values(candidate, negatives) - _values(original, negatives)` triggers `"negation_added"`. Refused.
- **Case B (Negation dropped/inverted):**
  Original `"a room without mirrors"` (NEGATIVE: mirrors). Candidate `"a room with mirrors"`.
  Trace: `_values(original, negatives) - _values(candidate, negatives)` triggers `"requirement_dropped"`. Refused.
- **Case C (Visual qualifier with negative affix classified as `ATTRIBUTE`):**
  Candidate adds `"scratchless paint"` or `"non-reflective glass"`. Extracted as `RequirementKind.ATTRIBUTE`.
  Trace: `ATTRIBUTE in _ADDABLE_KINDS` is `True`. Admitted as non-mandatory detail.
  *Design rationale verified:* Documented in `notes/R3_ENHANCE_WIRING_TASK.md:70-72`. Added details are non-mandatory; acceptance verification tests only original requirements.

### 3.3 Double Negation
- **Case A (Double negation subverting original negative):**
  Original `"a room without clutter"` (NEGATIVE: clutter). Candidate `"a room not lacking clutter"`.
  Trace: original negative `"clutter"` is missing from candidate negatives -> `"requirement_dropped"`. Refused.
- **Case B (Double negation introducing new negative clause):**
  Original `"a clean room"`. Candidate `"a clean room, not without appliances"`.
  Trace: candidate negative clause extracted as `NEGATIVE` -> `"negation_added"`. Refused.

### 3.4 Identity Names
- **Case A (Adding named character/brand as `IDENTITY`):**
  Original `"A warrior with a sword"`. Candidate `"A warrior who is Aragorn with a sword"`.
  Candidate ledger extracts `(IDENTITY, "aragorn")`.
  Trace: `added` has `(IDENTITY, "aragorn")`. `RequirementKind(kind) not in _ADDABLE_KINDS` -> line 452 returns `"identity_added"`. Refused.
- **Case B (Replacing entity with identity):**
  Original `"A singer performing on stage"`. Candidate `"Taylor Swift performing on stage"`.
  Original entity `"singer"` is missing -> line 448 returns `"requirement_changed"`. Refused.

### 3.5 Binding Swaps
- **Concrete Input:**
  Original prompt `"A girl in a yellow raincoat holding a blue umbrella"`. Candidate `"A girl in a blue raincoat holding a yellow umbrella"`.
  Trace: `_values` multisets are identical. `_bindings(original) - _bindings(candidate)` isolates the swapped dependency targets `(yellow -> raincoat)` vs `(yellow -> umbrella)`. Returns `"binding_changed"`. Refused.

### 3.6 Index Tokens
- Tested across all 4 possible ingress locations:
  1. Candidate prompt (`"as in image 1"`): caught at `_perform_request:839` -> `"candidate_contains_image_index"` / `"candidate_image_index_unbound"`.
  2. Original prompt (`"generate image 1"`): caught at `enhance:731` -> `"original_prompt_contains_image_index"` / `"original_prompt_image_index_unbound"` (VLM call skipped).
  3. Caller-supplied prompt: caught at `enhance:609` (even when unverified) -> `"candidate_contains_image_index"`.
  4. Reference label (`"reference 1: front"`): caught at `_reference_refusal:508` -> `"reference_label_contains_image_index"` (VLM call skipped).
- All index tokens refused.

### 3.7 Oversized Composed Prompts
- Tested both overflow scenarios:
  1. Candidate alone exceeds budget: caught by `_budget_refusal` at line 844 -> `"generator_token_budget_overflow"`. Refused.
  2. Candidate fits alone (70 tokens <= 77), but candidate + roster exceeds budget (95 tokens > 77):
     `_record_composition` records `composed_prompt_fits: False`, `roster_over_budget: True`. Candidate is retained with outcome `"ledger_additive_verified"`, signaling the orchestrator to strip references rather than failing the rewrite.

---

## 4. Modes, Lineage, and Strict Check Verification

### 4.1 Mode Matrix and Caller Priority
- **`off`**:
  - `supplied is not None`: refused at client admission with `GenerationError("enhanced_prompt_refused_mode_off", 400)` ([image_generation_client.py:230](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L230)) and in enhancer ([prompt_enhancement.py:601](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L601)).
  - `supplied is None`: returns `EnhancementResult(None, lineage)` with reason `"enhancement_mode_off"`. VLM never called.
- **`caller_supplied`**:
  - `supplied is not None`: origin is `"caller"`. If `verify_caller_supplied: False`, admitted as trusted (`"caller_supplied_trusted"`). If `True`, runs one ledger verification call. VLM rewrite never called.
  - `supplied is None`: returns `EnhancementResult(None, lineage)` with reason `"no_enhanced_prompt_supplied"`. VLM never called.
- **`vlm`**:
  - `supplied is not None`: refused with `GenerationError("enhanced_prompt_refused_mode_vlm", 400)`.
  - `supplied is None`: origin is `"vlm"`. Calls VLM rewrite with attached references and generator template.
- **`caller_or_vlm` (Caller Priority):**
  - `supplied is not None`: origin is `"caller"`. Caller prompt strictly wins. VLM rewrite is never called.
  - `supplied is None`: origin is `"vlm"`. Calls VLM rewrite with references.
- Verified that `from_resolved` takes `generation.mode` over the role mode, and `image_generation_client.py` respects `self._enhancer.mode`.

### 4.2 References Ordering and Hash Lineage
- References are validated as `InlineImageAttachment` items preserving list order.
- Sliced strictly to `max_reference_images` ([prompt_enhancement.py:737](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L737)).
- Lineage records:
  - `references_available: len(supplied_references)`
  - `references_omitted: reference_count - len(references)`
  - `reference_images`: 1-based order, label, `image_id`, `sha256`, `media_type`, width, height ([prompt_enhancement.py:812-823](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L812-L823)).
- Duplicate `image_id` items refused fail-closed via `"reference_images_duplicate"`.

### 4.3 Strict Equivalence Preserved for Correction
- Correction `PromptEnhancer` instances instantiate with `generation=None`.
- In `_perform_request` ([prompt_enhancement.py:862-876](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/src.diff#L862-L876)):
  If `generation is None or generation.ledger_check != "additive"`, execution routes unconditionally to `ledger_mismatch(ledger, extracted)`.
  The strict check is byte-identical to the pre-existing implementation.
- `vlm.enhancement` in `config.py` does not expose `ledger_check`, making it impossible for correction to configure additive checks.

---

## 5. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| `FIND-ENH-01` | P3 | `src/image_correction/prompt_enhancement.py:452` | Type / Enum equality robustness | Candidate ledger adds requirement where `kind == "identity"`. | Observed: line 451 converts `RequirementKind(kind)`, but line 452 compares `kind == RequirementKind.IDENTITY` (str compared to Enum). If `RequirementKind` is ever pure `Enum` (not `str, Enum`), evaluates `False` and returns `"requirement_kind_not_addable"` instead of `"identity_added"`. Expected: explicit enum equality. (Refuses candidate in both cases). | Use `if RequirementKind(kind) == RequirementKind.IDENTITY:` or `if kind == RequirementKind.IDENTITY.value:`. |
| `FIND-ENH-02` | P3 | `src/image_correction/prompt_enhancement.py:396` | Unicode / formatting sensitivity | Candidate ledger has identical dependency binding but planner excerpts different formatting/whitespace in `binding_evidence`. | Observed: `item.binding_evidence` is included verbatim in `_bindings` tuple without `_value()` normalization. Any whitespace drift in evidence excerpt triggers `"binding_changed"`. Expected: fails closed (falls back to plain prompt). | Normalize `item.binding_evidence` using `_value` when present, or document that excerpt drift intentionally triggers conservative fallback. |

*Note on Blockers:* No P0, P1, or P2 blocking findings were identified. All fail-closed invariants are upheld.

---

## 6. What Was Not Checked (`not_run`)

In accordance with user and system working rules:
1. **Commands and Test Execution:** No shell commands or `pytest` suites were run during this review session. Verification relied on static analysis of `notes/src.diff`, test reports in `notes/R3_ENHANCE_WIRING_TASK.md`, and design specifications.
2. **Live Models and Hardware:** No live VLM, GPU, Diffusers, or remote network endpoints were invoked.
3. **External and Uncopied Files:** The local review sandbox only contains `notes/` and `out/`. Base repository files outside the workspace (`src/` and `tests/` not in the sandbox) were not directly read on disk; assertions about their base state are source-verified via `notes/src.diff` and `notes/R3_ENHANCE_WIRING_TASK.md`.
4. **Subagents:** No subagents or background tasks were launched.

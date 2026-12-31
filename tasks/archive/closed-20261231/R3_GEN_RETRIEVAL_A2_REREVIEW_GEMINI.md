> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-GEN-RETRIEVAL Attempt 2 (Round 2 of 2)

- **Review Target:** `R3-GEN-RETRIEVAL` attempt 2 (GEN-RETRIEVAL, Task 6 of [tasks/GEN_PIPELINE_TASK_SPLIT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/tasks/GEN_PIPELINE_TASK_SPLIT.md))
- **Reviewer:** Gemini (delta re-review, round 2 of 2)
- **Base Commit / Worktree:** `432b11b` / `gen-retrieval-review-g`
- **Scope & Changes Examined:**
  - Delta patch: [notes/a2.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/notes/a2.diff)
  - Attempt 2 handoff: [tasks/R3_GEN_RETRIEVAL_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tasks/R3_GEN_RETRIEVAL_TASK.md) (Attempt 2 section)
  - Earlier reviews: [out/review.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/out/review.md), [out/followup.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/out/followup.md), [notes/opus-review.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/notes/opus-review.md)
  - Code under `src/` and `tests/`:
    - [`src/image_correction/generation_retrieval.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py)
    - [`src/image_correction/generation_references.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_references.py)
    - [`src/image_correction/config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py)
    - [`src/image_correction/knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/knowledge_auto_bundles.py)
    - [`src/image_correction/knowledge_service_identity.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/knowledge_service_identity.py)
    - [`tests/unit/test_generation_retrieval.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval.py)
    - [`tests/unit/test_generation_references.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_references.py)
    - [`tests/unit/test_generation_retrieval_config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval_config.py)
    - [`tests/unit/test_auto_reference_off_golden.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_auto_reference_off_golden.py)
- **Verdict:** **PASS**

---

## 1. Executive Summary

This delta re-review verifies the fixes implemented in Attempt 2 across the high-risk boundaries identified in Round 1:
1. **F1 (Negation leak across requirement kinds):** The negative scope evaluation in [`generation_retrieval.py:434-436`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L434-L436) now folds and extracts text from **all** requirements within the reviewed negative scope regardless of `RequirementKind` (removing the previous `item.kind is RequirementKind.ENTITY` restriction). Sibling sweep verifies bare negatives (`negative:x`), negative tags with dependencies, and negative-scoped clauses are all strictly filtered.
2. **F2 (Principal credential-role ownership in both directions):** [`config.py:6807-6812`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6807-L6812) explicitly binds `principal_id` into `_knowledge_client_role` for all knowledge client configurations (`("outbound", *listener, principal_id)` or inbound equivalent). Sharing a credential key file between `correction_retrieval` and `generation_retrieval` is rejected bidirectionally across external, loopback, combined, and case-variant configurations.
3. **F3 (Bundle cross-field validation & extra consistency rules):** [`generation_references.py:280-318`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_references.py#L280-L318) validates keyword-to-requirement bindings for both allocations and references, enforces that an unavailable retrieval must be text-only and capped with `retrieval_unavailable`, and enforces the three sibling rules: (a) bidirectional correspondence between `sent` allocations and reference records (`sent == carried`), (b) referenced keywords must have resolved as `matched`, and (c) references cannot duplicate keyword IDs. Deserialization re-validation ensures reloaded and stamped JSON models are equally fail-closed.
4. **F4 (Untrusted original ledger & hand-built EnhancedKeywordPlan):** [`generation_retrieval.py:278-290`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L278-L290) gates original ledgers on `is_trusted_generation_ledger(ledger)`, returning an empty keyword set with failure and protocol cap reason `ledger_untrusted` (added to `CAP_REASONS`), bypassing all outbound service calls and returning a text-only capped bundle. Hand-built caller plans with untrusted caller ledgers are similarly refused extras (`caller_enhanced_untrusted`) at [`generation_retrieval.py:325-337`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L325-L337).
5. **Gemini F-01 (Early-exit structure on caller scope failure):** [`generation_retrieval.py:336-344`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L336-L344) isolates caller keyword admission into `_admit_caller_keywords` and strictly branches on `extra is None or extra.failure is not None`, completely bypassing candidate processing when caller scope is unproven.
6. **No Regressions in Changed Lines:** All delta modifications preserve protocol constants, fail-closed security invariants, and config normalization.

No P0, P1, or P2 blocking defects were found. Attempt 2 passes.

---

## 2. Checkpoint Verification with Concrete Probes

### 2.1 Checkpoint F1: Negative Scope of Every Requirement Kind Blocks Caller Keywords

- **Implementation Location:** [`generation_retrieval.py:418-439`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L418-L439) (`_negated_texts`) and [`generation_retrieval.py:382-392`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L382-L392) (`_admit_caller_keywords`).
- **Mechanism:** In Attempt 1, `_negated_entity_texts` filtered only `item.kind is RequirementKind.ENTITY`. In Attempt 2, `_negated_texts` takes every requirement with `item.id in scope`:
  ```python
  texts = tuple(
      folded for item in ledger.requirements if item.id in scope if (folded := _fold(item.text))
  )
  words = frozenset(word for text in texts for word in _words(text))
  ```
- **Concrete Probe Input:**
  - Original prompt: `"entity:table, negative:dog"`.
  - Caller-enhanced prompt: `"entity:table, entity:dog, entity:bird"`.
  - Configuration: `keyword_source = "original_plus_caller_enhanced"`.
- **Trace Through Code:**
  1. [`generation_retrieval.py:278`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L278): Original ledger is validated as complete and trusted.
  2. [`generation_retrieval.py:292`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L292): Base extraction yields `table` (Tier 0).
  3. [`generation_retrieval.py:316`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L316): Calls `_negated_texts(ledger, original, planner_settings)`.
  4. [`generation_retrieval.py:431`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L431): `reviewed_negative_scope(ledger, ...)` resolves scope containing requirement ID for `negative:dog` (kind `NEGATIVE`).
  5. [`generation_retrieval.py:434-438`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L434-L438): The requirement has text `"dog"`, which is folded to `"dog"`. `texts` is `("dog",)` and `words` is `frozenset({"dog"})`.
  6. [`generation_retrieval.py:326`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L326): `extra` extracts caller candidates `[table, dog, bird]`.
  7. [`generation_retrieval.py:339`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L339): Dispatches to `_admit_caller_keywords`.
  8. [`generation_retrieval.py:382`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L382): Tests `_overlaps_negated("dog", negated)`. At lines 459-460, `_words("dog") & words` is `{"dog"}` (True).
  9. [`generation_retrieval.py:384-391`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L384-L391): Candidate `"dog"` is excluded with `reason=NEGATED_IN_ORIGINAL`.
  10. Candidate `"table"` is excluded as `"duplicate_of_original"` (line 398); candidate `"bird"` is admitted as Tier 1 extra.
- **Sibling Sweep:** Sibling sweep in [`tests/unit/test_generation_retrieval.py:378-396`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval.py#L378-L396) and property test lines 522-538 verifies bare `negative:dog`, plural `negative:dogs`, mixed tags with `scene:park`, and caller variants `entity:dogs` / `entity:red dog`.
- **Verdict:** **PASS** (Fixed as a class).

---

### 2.2 Checkpoint F2: Principal Bound into Knowledge Client Key Ownership (Both Directions)

- **Implementation Location:** [`config.py:6768-6786`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6768-L6786) and [`config.py:6807-6812`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6807-L6812) (`_knowledge_client_role`).
- **Mechanism:** `_knowledge_client_role(base_url, principal_id)` returns:
  - If own listener: `("inbound", "knowledge-service-principal", principal_id)`.
  - If separate/remote listener: `("outbound", *_outbound_listener(base_url), principal_id)`.
  Because the principal ID is appended to the credential role tuple, the correction client (`KNOWLEDGE_SERVICE_PRINCIPAL_IDS[0]`) and generation client (`KNOWLEDGE_SERVICE_PRINCIPAL_IDS[1]`) are assigned distinct owner roles for any URL.
- **Concrete Probe Input:**
  - `correction.references.knowledge.base_url = "http://127.0.0.1:8195"`, `api_key_file = "<credential_path>/client.key"`.
  - `generation_pipeline.retrieval.knowledge.base_url = "http://127.0.0.1:8195"`, `api_key_file = "<credential_path>/client.key"`.
- **Trace Through Code:**
  1. [`config.py:6768-6775`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6768-L6775): `owned` registers correction client key with role `("outbound", "http", "127.0.0.1", 8195, "correction_retrieval")`.
  2. [`config.py:6780-6786`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6780-L6786): `owned` registers generation client key with role `("outbound", "http", "127.0.0.1", 8195, "generation_retrieval")`.
  3. [`config.py:6796-6804`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py#L6796-L6804): Normalizes path to `key.casefold()`.
  4. First entry records key mapped to `("outbound", "http", "127.0.0.1", 8195, "correction_retrieval")`.
  5. Second entry encounters existing key: `owners.setdefault(...)` returns the correction role, which differs from `owner` (the generation role).
  6. Line 6801 raises `ValueError("a key file must not be shared by bindings to different service listeners or credential roles")`.
- **Directional & Variant Invariants:**
  - Direction A (generation client reuses correction key file): Refused.
  - Direction B (correction client reuses generation key file): Refused.
  - Case variant (e.g. `client.key` vs `CLIENT.KEY`): Normalized via `key.casefold()`; refused.
  - Distinct files: Accepted ([`tests/unit/test_generation_retrieval_config.py:470-488`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval_config.py#L470-L488)).
- **Verdict:** **PASS** (Fixed as a class).

---

### 2.3 Checkpoint F3: Bundle Cross-Field Validation Including Three Extra Rules

- **Implementation Location:** [`generation_references.py:257, 280-318`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_references.py#L280-L318) (`_validate_bindings`).
- **Mechanism:** Cross-checks field consistency on creation and deserialization:
  - Allocation requirement matches keyword requirement: `allocation.requirement_id != requirement_of[allocation.keyword_id]`.
  - Reference requirements match keyword requirements: `reference.requirement_ids != tuple(requirement_of[k] for k in reference.keyword_ids)`.
  - Retrieval failure enforcement: `self.retrieval_failure is not None` requires `self.status == "text_only"` and `"retrieval_unavailable" in self.cap_reasons`.
  - Extra Rule 1 (sent allocation correspondence in both directions): Every reference `(keyword_id, asset_id, blob_id)` must exist in `sent`, and `sent == carried` ensures no orphan sent allocation exists without a corresponding reference.
  - Extra Rule 2 (keyword match status): Referenced keywords must have `resolution == "matched"`.
  - Extra Rule 3 (no duplicate keyword in reference): `len(set(reference.keyword_ids)) == len(reference.keyword_ids)`.
- **Concrete Probe Inputs & Code Traces:**
  1. *Reference requirement swap:* `references[0].requirement_ids = ("req-2",)` for keyword `G1` (whose requirement is `req-1`).
     - Traced at line 301: `reference.requirement_ids != tuple(...)` triggers `ValueError("reference requirements differ from its keywords")`.
  2. *Allocation requirement swap:* `allocations[0].requirement_id = "req-2"` for keyword `G1`.
     - Traced at line 291: triggers `ValueError("allocation requirement differs from its keyword")`.
  3. *Failure without cap:* `retrieval_failure = "boom"`, `cap_reasons = ()`.
     - Traced at lines 315-318: `"retrieval_unavailable" not in self.cap_reasons` triggers `ValueError("an unavailable retrieval must be text-only and capped")`.
  4. *Failure with status references:* `retrieval_failure = "boom"`, `status = "references"`, `cap_reasons = ("retrieval_unavailable",)`.
     - Traced at line 316: `self.status != "text_only"` triggers `ValueError("an unavailable retrieval must be text-only and capped")`.
  5. *Orphan sent allocation:* `allocations` has `sent` outcome, but reference was removed.
     - Traced at line 313: `sent != carried` triggers `ValueError("sent allocation has no reference")`.
  6. *Unmatched keyword referenced:* `keywords[0].resolution = "no_match_above_threshold"`, reference names `G1`.
     - Traced at line 307: `resolution_of[keyword_id] != "matched"` triggers `ValueError("reference names a keyword that did not match")`.
  7. *Duplicate keyword in reference:* `reference.keyword_ids = ("G1", "G1")`.
     - Traced at line 304: `len(set(...)) != len(...)` triggers `ValueError("reference names a keyword twice")`.
  8. *Tampered reload via JSON:* [`tests/unit/test_generation_references.py:762-778`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_references.py#L762-L778) validates that recomputing `sha256` over tampered JSON and calling `GenerationReferenceBundle.model_validate_json(...)` still triggers `_validate_bindings` and raises `ValidationError`.
- **Verdict:** **PASS** (Fixed as a class).

---

### 2.4 Checkpoint F4: Untrusted Original Ledger & Hand-Built EnhancedKeywordPlan Refused with Cap `ledger_untrusted`

- **Implementation Location:** [`generation_references.py:65, 70`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_references.py#L65-L70), [`generation_retrieval.py:164-165, 278-290, 323-337, 528-529, 635`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L278-L290).
- **Mechanism:**
  - `LEDGER_UNTRUSTED: Final = "ledger_untrusted"` is added to `CAP_REASONS`.
  - `build_generation_keyword_set` checks `if not is_trusted_generation_ledger(ledger):`. If false, returns empty keywords, failure `ledger_untrusted`, and cap reason `ledger_untrusted`.
  - In `retrieve_generation_references`, `requested` is empty, leading to `_text_only(..., failure=None, resolution="not_retrieved")`. Line 635 merges `keyword_set.cap_reasons`, producing `status="text_only"`, `references=()`, and `cap_reasons=("ledger_untrusted",)`. The `client_factory` is never invoked.
  - In caller plan handling, `extra = extract_reference_keywords(...) if is_trusted_generation_ledger(plan.ledger) else None`. If caller ledger is untrusted, `extra` is None, `used_source = "caller_enhanced_untrusted"`, and extras are dropped without capping the job.
- **Concrete Probe Inputs & Code Traces:**
  1. *Untrusted original ledger:*
     - Input: `ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})`.
     - Traced at [`generation_retrieval.py:278`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L278): `is_trusted_generation_ledger(ledger)` returns False.
     - Lines 280-290 return `GenerationKeywordSet(keywords=(), failure="ledger_untrusted", ...)`.
     - Line 164: `cap_reasons` property outputs `("ledger_untrusted",)`.
     - In `retrieve_generation_references` line 528: `if not requested:` matches; returns `_text_only(...)`.
     - Line 635 bundles `cap_reasons=("ledger_untrusted",)`. `client_factory` not called.
  2. *Untrusted caller ledger in hand-built plan:*
     - Input: `plan = EnhancedKeywordPlan("caller_enhanced", 1, enhanced_ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}), envelope)`.
     - Traced at line 333: `is_trusted_generation_ledger(plan.ledger)` returns False -> `extra = None`.
     - Line 336: `extra is None` branches to `used_source = "caller_enhanced_untrusted"`.
     - Line 339 (`_admit_caller_keywords`) is skipped.
     - Final keyword set retains only original keywords (`cat`), records `caller_enhanced_untrusted`, and adds no cap reasons ([`tests/unit/test_generation_retrieval.py:456-474`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval.py#L456-L474)).
- **Verdict:** **PASS** (Fixed as a class).

---

### 2.5 Checkpoint F-01: Extracted Helper & Early Bypass on Caller Scope Failure

- **Implementation Location:** [`generation_retrieval.py:336-344, 361-414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L336-L344).
- **Mechanism:** Admission logic is factored into `_admit_caller_keywords(...)`. When `extra is None or extra.failure is not None`:
  ```python
  if extra is None or extra.failure is not None:
      used_source = "caller_enhanced_untrusted"
  else:
      _admit_caller_keywords(plan.ledger, extra, negated, keywords, excluded, k)
  ```
  The candidate loop, `taken` set calculation, and `extra.excluded` iteration are completely bypassed.
- **Concrete Probe Input:**
  - Original prompt: `"entity:cat"`.
  - Caller-enhanced prompt: `"entity:cup, entity:lacking hat"` (where `lacking hat` fails positive vocabulary extraction, producing `extra.failure = "negation_scope_unproven"`).
- **Trace Through Code:**
  1. Caller extraction returns `extra.failure == "negation_scope_unproven"`.
  2. [`generation_retrieval.py:336`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py#L336): `extra.failure is not None` evaluates to True.
  3. `used_source = "caller_enhanced_untrusted"` is set.
  4. Execution skips the `else` block containing `_admit_caller_keywords`.
  5. Keywords tuple has `("cat",)`, `excluded` is empty, `cap_reasons` is empty ([`tests/unit/test_generation_retrieval.py:476-483`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval.py#L476-L483)).
- **Verdict:** **PASS** (Fixed as a class).

---

### 2.6 Regression Analysis in Changed Lines

Every modified hunk in [notes/a2.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/notes/a2.diff) was examined against unchanged callers and interfaces:
1. [`config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/config.py):
   - `_knowledge_client_role` cleanly abstracts inbound/outbound distinction without altering VLM, SAM, Editor, or Embedding credential role structures.
   - Null `api_key_file` handling (`if key_file is None: continue`) is preserved for disabled retrieval modes.
2. [`generation_references.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_references.py):
   - `LEDGER_UNTRUSTED` added to `CAP_REASONS` maintain sorting and set-membership invariants in `validate_body`.
   - `_validate_bindings` adds no breaking constraints to valid allocator outputs (proven by `test_a_consistent_references_body_is_accepted_and_failure_with_its_cap_too`).
3. [`generation_retrieval.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/generation_retrieval.py):
   - Trust checks precede extraction, preventing wasted CPU cycles on invalid ledgers.
   - Combined ledger digest calculation (`combined_ledger_sha256`) is preserved and only executed if caller-enhanced keywords are actually admitted with status `request`.
4. Docstrings & Comments:
   - [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/knowledge_auto_bundles.py), [`knowledge_service_identity.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/src/image_correction/knowledge_service_identity.py), [`test_auto_reference_off_golden.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_auto_reference_off_golden.py), and [`test_generation_retrieval_config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tests/unit/test_generation_retrieval_config.py) accurately reflect the two-principal architecture and off-mode profile configurations.
- **Verdict:** **PASS** (Zero regressions detected).

---

## 3. Findings Table

| ID | Severity | File:Line | Bug Class | Input | Observed vs Expected | Minimal Fix |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **None** | - | - | - | - | No P0, P1, or P2 blocking defects identified in Attempt 2. | - |
| *F-02 (Note)* | P3 | `generation_retrieval.py:455-460` | Heuristic Boundary | Negated original object "microwave"; caller provides semantic synonym "oven". | **Observed:** Plural-stripped substring check does not catch non-stemming semantic synonyms. **Expected:** Acknowledged design residual in task handoff (line 204); optional extra admission does not compromise fail-closed safety. | Documented as known residual. |
| *F5 (Note)* | P3 | `tasks/R3_GEN_RETRIEVAL_TASK.md:209-225` | Documentation / Digest Tracking | Sweep of `*implementation*` scopes across repository base and head. | Stale scope list expanded from 5 to 10 digests (including `embedding_live_smoke`, `gemini_smoke`, `image_generation`, `wp8_evaluation`). | Updated in Attempt 2 handoff table; pending PM requalification decision. |

*Note: In accordance with the review instructions, only P0-P2 defects with a named wrong result are blocking; none were found. P3 items are recorded as non-blocking notes.*

---

## 4. Coverage Table

| Dimension / Checkpoint | Audit Verification & Evidence | Status |
| :--- | :--- | :--- |
| **F1: Negation Scope Completeness** | All requirement kinds in negative scope checked via `_negated_texts`; bare negatives and non-entity clauses blocked from caller prompt; tested in `test_a_negative_kind_requirement_blocks_the_same_object_from_the_caller_prompt` (12 parametrized cases) and Hypothesis property test. | **PASS** |
| **F2: Principal Credential Isolation** | `_knowledge_client_role` embeds `principal_id` in both outbound and inbound roles; cross-principal sharing prevented bidirectionally; tested in `test_two_clients_of_one_separate_service_cannot_share_a_key_file_either_way` (4 cases), case-variant test, and listener distinction test. | **PASS** |
| **F3: Bundle Binding & Consistency** | `_validate_bindings` checks keyword-to-requirement links, allocation-to-reference parity (`sent == carried`), unmatched keyword prohibition, unique keywords per reference, and failure-implies-cap; tested in `test_a_tampered_stored_bundle_is_refused_on_stamping_and_on_reload` (10 tampered cases on build and JSON reload). | **PASS** |
| **F4: Untrusted Ledger Rejection** | Both original and caller ledgers gated on `is_trusted_generation_ledger`; original failure caps with `ledger_untrusted` and bypasses service calls; tested in `test_an_untrusted_original_ledger_retrieves_nothing_and_is_capped` (6 cases) and `test_a_hand_built_plan_with_an_untrusted_caller_ledger_admits_nothing`. | **PASS** |
| **Gemini F-01: Caller Scope Early Exit** | Admission factored into `_admit_caller_keywords`; unproven caller scope early-returns before candidate/excluded loops; tested in `test_an_unproven_caller_scope_admits_nothing_and_never_caps`. | **PASS** |
| **Changed Lines Regression** | Comprehensive inspection of `notes/a2.diff` and current workspace files under `src/` and `tests/`; all protocol constants, schemas, and imports intact. | **PASS** |
| **Mutant Quality (Attempt 2)** | Implementer mutants MA1-MA9 targeting a2 changes (scope, client role, bindings, trust) were all killed. | **PASS** |
| **Configuration Impact & Migration** | Tracked YAML profiles retain off-mode golden hashes; no new settings; schema validation ensures strict isolation. | **PASS** |

---

## 5. Limitations and What Could Not Be Checked

In accordance with strict operating guidelines:
1. **Command Execution:** No CLI commands (`pytest`, `mypy`, `ruff`) were executed during this review session per the rule ("run no commands unless the task says so"). Verification of test passes (543 passed in delta suite, lint/format/mypy clean) and mutant kills (9 of 9 in a2) relies on code inspection of test definitions, assertions, and attested results in [tasks/R3_GEN_RETRIEVAL_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-retrieval-review-g/tasks/R3_GEN_RETRIEVAL_TASK.md).
2. **Heavy Test Suites & CI:** Full test suites, heavy auto-reference suites (`a8`, `a9`, `authority`, `revocation`), and live GPU/network suites were not executed, as they remain owned by CI and are outside this delta review's scope.
3. **Closed-Vocabulary Limitation:** The underlying positive-content vocabulary constraint (`POSITIVE_CONTENT_WORDS`) in the shared extractor is an inherited framework limitation, not modified in this delta.
4. **Credential Secrets:** In accordance with the non-negotiable security rule to never inspect, read, or mention any credentials path, all key files were reviewed solely by reference to credential parameter bindings and abstract roles.

---

## 6. Final Verdict

**VERDICT: PASS**

All four findings (F1, F2, F3, F4) and finding F-01 are comprehensively resolved as bug classes. The implementation fail-closes against untrusted ledgers, binds client credentials to principal roles bidirectionally, blocks negated concepts across all requirement kinds, enforces strict bidirectional bundle cross-field integrity, and introduces no regressions.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-FIX-282-A (Editing Pipeline)

**Reviewer Model Family:** Gemini (Second Reviewer, Decision 130 / Decision 282h)  
**Target Commit / Tree:** Detached at `18146cae` against base `88ce3fad` (`notes/delta.diff`)  
**Scope:** Edit rounds, editor fallback, multilingual ADD count reading with numeral cross-checks, multi-kind ADD, evidence-hashed correction runtime, deadlines.  
**Mode:** Static Reasoned Code & Trace Inspection (CLAUDE.md sections 2, 3, 5, 6, 7, 8, 10; Decisions 203a, 273, 278, 280, 281, 282).

---

## Findings

| ID | Severity | File:Line | Bug Class | Summary |
|---|---|---|---|---|
| F-01 | **P2** | `src/image_correction/add_counts.py:175` | Lexical boundary confusion | Unanchored substring matching in `reading_supported` permits sub-numeral slicing (e.g. reading 3 from 13 or 300) |
| F-02 | **P2** | `src/image_correction/add_counts.py:183` | Vacuous truth evaluation | Quantified reading allows arbitrary count injection ($1..999$) via digit-free spans (`all([]) == True`) |
| F-03 | **P2** | `src/image_correction/openai_images_correction_route.py:592`, `src/image_correction/edit_rounds.py:76` | Decision violation / omitted wiring | Sequential multi-kind ADD (`multi_kind_mode: sequential`) receives zero edit rounds (violates Decisions 282b, 282c) |
| F-04 | **P2** | `src/image_correction/observation_audit.py:3871-3881` | Decision violation / unhandled cap | D4 chunking for counts $> 64$ is omitted, retaining hard refusal on user count (violates Decisions 278, 282f) |
| F-05 | **P3** | `docs/note/README.md:25`, `docs/note/N083-*.md` | Note ID collision | Note ID N083 is concurrently assigned by Implementer A and Implementer B |

---

### Finding Details

#### F-01: Unanchored substring matching permits sub-numeral slicing (P2)
* **File:Line:** [`src/image_correction/add_counts.py:175`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/src/image_correction/add_counts.py#L175)
* **Exact input / probe:**  
  `original_prompt = "add 13 mugs"`, `reading = CountReading(form=CountForm.DELTA, value=3, span="3")`.
* **Observed vs Expected:**  
  `_comparable("3")` evaluates to `"3"`, which satisfies `span in _comparable(original_prompt)` because `"3"` is a raw substring of `"add 13 mugs"`. Next, `numeral_values("3")` returns `(3,)`, and `all(value == 3 for value in (3,))` evaluates to `True`. `reading_supported` returns `True`.  
  *Expected:* `reading_supported` must verify that the span boundary coincides with token/numeral boundaries in `original_prompt`. A single digit extracted from inside a multi-digit numeral (`"13"`, `"300"`, `"204"`) must fail cross-check.
* **Impact:** Wrong-authorization defect. A VLM hallucinating a smaller single-digit count can slice it out of larger multi-digit numbers or contextual IDs in the prompt, authorizing an edit with an incorrect count.
* **Minimal Fix:**  
  Anchor `span` in `_comparable(original_prompt)` to ensure that the matched span is not immediately preceded or followed by a character belonging to the same numeral script or word character.
* **Bug Class:** Lexical boundary confusion / unanchored substring matching.
* **Siblings Probed:** `spans_overlap`, `_han_run`, mixed script runs.

---

#### F-02: Vacuous truth evaluation over digit-free spans allows arbitrary count injection (P2)
* **File:Line:** [`src/image_correction/add_counts.py:183`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/src/image_correction/add_counts.py#L183)
* **Exact input / probe:**  
  `original_prompt = "add 5 mugs"`, `reading = CountReading(form=CountForm.DELTA, value=1, span="mugs")`.
* **Observed vs Expected:**  
  `"mugs"` is present in `"add 5 mugs"`. `numeral_values("mugs")` returns `()` (empty tuple). For `CountForm.DELTA`, line 183 executes `all(value == 1 for value in ())`, which evaluates to `True`. `reading_supported` returns `True`.  
  *Expected:* For quantified forms (`DELTA`, `TOTAL`, `ORDINAL`), citing a digit-free span when the user's prompt contains numerals must fail cross-check. Even for natural word numerals (e.g. `"three mugs"`), evaluating `all([]) == True` means any arbitrary integer `value` (e.g. $42$) passes cross-check unchecked.
* **Impact:** Wrong-authorization defect. The VLM can output any arbitrary number $1..999$ and bypass the deterministic digit cross-check by simply citing the noun without the numeral.
* **Minimal Fix:**  
  For quantified forms (`DELTA`, `TOTAL`, `ORDINAL`), require `len(values) >= 1` unless the span matches a validated word-numeral allowlist, and disallow digit-free spans if the prompt contains digits syntactically modifying the entity.
* **Bug Class:** Vacuous truth evaluation over empty sets (`all([]) == True`).
* **Siblings Probed:** `CountForm.UNQUANTIFIED`, `objects_to_add`.

---

#### F-03: Sequential multi-kind ADD receives zero edit rounds (P2)
* **File:Line:** [`src/image_correction/openai_images_correction_route.py:592`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/src/image_correction/openai_images_correction_route.py#L592), [`src/image_correction/edit_rounds.py:76`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/src/image_correction/edit_rounds.py#L76)
* **Exact input / probe:**  
  `AutomaticAddSettings(multi_kind_mode="sequential", count_reading="vlm_reading")` with 2 ADD kinds (mug and plate), `max_edit_rounds = 2`. Round 1 places mug (passes) and plate (fails verification).
* **Observed vs Expected:**  
  In `openai_images_correction_route.py:592`:
  ```python
  multipass = run_reference_passes(...)
  if multipass is not None:
      return multipass
  ```
  `run_reference_passes` executes sequential passes and immediately returns the result. `run_edit_rounds` is never called. Moreover, in `edit_rounds.py:76`, `round_scope` explicitly checks `if result.multipass: return None`. Thus, sequential mode is completely deprived of edit rounds.  
  *Expected:* User Decision 282b ("có 2 config nha mặc định là 1 lần còn lại tuần tự; retry missing kind alone in the next round, keep present ones: 'Ok nha'") requires that in sequential mode, a missing kind is retried in subsequent rounds while keeping accepted kinds.
* **Impact:** Violates user decisions 282b and 282c. The sequential configuration is broken with respect to multi-round retries.
* **Minimal Fix:**  
  Wire `run_edit_rounds` or per-pass round retries into `reference_pass_execution.py`, retrying only the failed pass scope while preserving earlier passes in `prior_support_masks`.
* **Bug Class:** Incomplete feature wiring / decision violation.
* **Siblings Probed:** `one_pass` edit rounds, `_sequential_add`.

---

#### F-04: Omission of D4 chunking retains hard product refusal on counts > 64 (P2)
* **File:Line:** [`src/image_correction/observation_audit.py:3871-3881`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/src/image_correction/observation_audit.py#L3871-L3881)
* **Exact input / probe:**  
  `original_prompt = "Add 70 lemons to the table"` (`count_value = 70`).
* **Observed vs Expected:**  
  `to_add = 70 > MAX_ADDED_INSTANCES (64)`. `validate_placement` rejects with `PlacementCode.REPLY_BOUNDS`. The job halts with `automatic_add_reply_bounds: 70 to add; one reply carries at most 64 new boxes`.  
  *Expected:* Decision 278 ("ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok") and Decision 282f ("D4-D8 fixed as the audit proposed. D4 means chunking VLM placement beyond 64 boxes") mandated implementing D4 chunking so requests exceeding the single-reply limit (64) are placed across successive calls.
* **Impact:** Violates user decisions 278 and 282f. Legitimate high-quantity user requests are refused by a product cap disguised as an unhandled protocol limit.
* **Minimal Fix:**  
  Implement the approved D4 chunking loop in `audit_service._place_missing_objects`: chunk requests into batches of $\le 64$ boxes, passing previous chunks as `reserved_boxes`, and verify $\sum |C_k| == N_{requested}$.
* **Bug Class:** Unimplemented approved user capability / persistent product cap.
* **Siblings Probed:** `max_placements_per_audit`, `max_plural_candidates`.

---

#### F-05: Note ID collision on N083 (P3)
* **File:Line:** [`docs/note/README.md:25`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-review-g/docs/note/README.md#L25), `docs/note/N083-r3-fix282-editing-rounds-multikind.md`
* **Exact input / probe:**  
  Arm A registers N083 for editing rounds and multi-kind ADD. Arm B concurrently registered N083 for generation changes.
* **Observed vs Expected:**  
  Two distinct notes share identifier N083 in the research note registry.  
  *Expected:* Each active research note must have a unique stable ID.
* **Impact:** Merge collision and ambiguous cross-references between Arm A and Arm B.
* **Minimal Fix:**  
  Renumber Arm A's note to N084 upon PM integration.
* **Bug Class:** ID collision.
* **Siblings Probed:** N065, N070, N072 (prior dual-assigned IDs).

---

## Technical Audit & Verification Dimensions

| Dimension | Verification Evidence | Assessment |
|---|---|---|
| **Disguised Caps (278, D4–D8)** | D5 plural candidates lifted to 128 (matches `SamQuery` wire protocol). D6 context bytes replaces 16-item cap (4096 bytes). D7 request references defaults to `None` (route capability). However, **D4 chunking is omitted**; $> 64$ is refused. | **FAIL (F-04)** |
| **Edit Rounds Architecture** | Maximum rounds bounded by `execution.max_edit_rounds` (default 2) and request `policy.max_edit_rounds`. Re-edits only failed edits with same editor; keeps earlier support masks protected. Exhaustion fails closed (`edit_rounds_exhausted`, `NOT_COMPLETED`). | **PASS** |
| **Sequential Mode Rounds (282b, Q5)** | In `multi_kind_mode: sequential`, `run_reference_passes` bypasses `run_edit_rounds` completely, and `round_scope` refuses `result.multipass`. Zero rounds executed. | **FAIL (F-03)** |
| **Fallback List Decoupling** | `fallback_service_ids` is separate from `ordered_service_ids`; chained as `route_chain`. Rounds no longer count routes; `route_window` removed. Dev is FLUX-only (`fallback_service_ids: []`). | **PASS** |
| **ADD Semantics & Ordinal Rules** | Delta adds $N$; total tops up; unquantified chooses $K \ge 1$. Ordinal adds $1$ if $N_{vis} == M - 1$, $0$ (adds nothing) if $N_{vis} \ge M$, and review if $N_{vis} < M - 1$ (exact match to Decision 282e). | **PASS** |
| **Numeral Systems Cross-Check** | Supports Arabic-Indic, Extended Arabic-Indic, Devanagari, Thai, fullwidth, and structural Han numerals (`_han_run`). Mixed-script runs fail closed (`CountUnreadableError`). | **PASS** |
| **Numeral Substring Isolation** | `reading_supported` uses unanchored substring matching `span in prompt` without token boundaries, allowing single digits to be sliced from multi-digit numbers. | **FAIL (F-01)** |
| **Word Numeral & Quantified Truth** | Quantified forms with digit-free spans evaluate `all([]) == True`, allowing unverified count injection. | **FAIL (F-02)** |
| **Multi-Kind One-Pass Mode** | Single audit carries up to `max_placements_per_audit` kinds. Binds per kind, passes `reserved_boxes`, enforces pairwise disjointness and `BOXES_OVERLAP`. | **PASS** |
| **H200 SDXL Composite (203a)** | `configs/linux-h200.yaml` configures SDXL with `deterministic_composite` (`inner_feather_px: 0`, `mask_dilation_px: 0`). | **PASS** |
| **`allow_partial_result` Retention (Q9)** | Kept as `Literal[False]` in `CorrectionPolicy`; `True` strictly refused. Preserves wire shape and `policy_sha256` hash continuity for stored authorizations. | **PASS** |
| **Evidence Hash Scopes** | Changed files in `src/image_correction/` (`config.py`, `candidate_coordinator.py`, `edit_rounds.py`, `contracts.py`, routes) invalidate served and HTTP evidence for `flux2-klein-images-edit`, `qwen-image-images-edit`, and `sdxl-images-edit`. Per Decision 280, only FLUX.2 can be requalified on dev; Qwen and SDXL remain stale until off-dev. | **PASS** |
| **Configuration Audit** | All 10 new/modified keys are validated, present in profiles, and have non-default override tests. No hidden source defaults. Dev time budget (720 s planning + 1400 s candidate = 2120 s $\le$ 4500 s) is truthful for the FLUX-only dev chain. | **PASS** |
| **Documentation Parity** | `docs/editors.md:294` accurately reflects the FLUX-only dev chain, empty fallback list, and `max_edit_rounds: 2`. Note collision on N083 flagged. | **PASS (with F-05)** |

---

## Verdict

**RETURN**

**Rationale:**  
While the architectural decoupling of edit rounds from candidate routes, the structural Han/Unicode digit cross-check engine, and the multi-kind one-pass coordination are robustly engineered, this change cannot be accepted due to four blocking **P2** defects:
1. **Wrong-Authorization Defects (F-01, F-02):** Unanchored substring matching permits slicing single digits out of multi-digit numbers, and vacuous truth evaluation over digit-free spans permits arbitrary count injection ($1..999$) for quantified prompts.
2. **User Decision Violations (F-03, F-04):** Sequential multi-kind mode is completely deprived of edit rounds (violating Decisions 282b and 282c), and D4 chunking was omitted, maintaining an arbitrary hard refusal on user counts exceeding 64 (violating Decisions 278 and 282f).

All four P2 defects must be remediated before this change can be merged.

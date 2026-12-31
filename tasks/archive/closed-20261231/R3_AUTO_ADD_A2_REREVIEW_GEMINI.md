> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-AUTO-ADD and R3-ADD-REVIEW-PAGE (Attempt 2)

**Reviewer Model Family:** Gemini (Fresh Delta Re-Reviewer)  
**Date:** 2026-10-11  
**Scope:** R-163, R-189, R-190, R-193, R-194, R-195; Decisions 202d, 215, 216, 264, 273, 276  
**Target Delta:** Attempt 2 (commits `2e9d3d94..5cc967ef`)  
**Verdict:** **ACCEPT**

---

## 1. Evaluation of Earlier Findings (Attempt 1)

Each finding from `notes/files/R3_AUTO_ADD_A1_REVIEW_GEMINI.md` is re-evaluated against the Attempt 2 delta:

### Finding 1 (P2 - Earlier Blocking Finding): English-only plural heuristic in `_is_unquantified_plural` fails open on Vietnamese / multilingual prompts
- **Status:** **Fixed as a class**
- **File:Line Evidence:** 
  - [`automatic_placement.py:368-395`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L368-L395): Replaced `_is_unquantified_plural` with `_total_established(ledger, group)`.
  - [`automatic_placement.py:449-458`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L449-L458): Fail-closed enforcement invoking `_text_reason` and checking `_total_established`.
  - [`observation_audit.py:2117-2132`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L2117-L2132): `trusted_singular` requiring explicit singular determiners in `_SINGULAR_DETERMINERS = frozenset({"a", "an"})`.
- **Concrete Inputs:**
  - Non-ASCII Vietnamese prompt: `"thêm những quả táo vào đĩa"`
  - Unaccented ASCII prompt: `"them nhung qua tao vao dia"`
  - Bare noun: `"apples"` (with target `"apple"`) or `"hat"`
- **Analysis:**
  The implementer replaced the vulnerable blacklist heuristic (`last.endswith("s")` and irregular plural lists) with a strict, fail-closed allowlist architecture:
  1. A total of 1 is established *only* if:
     - An explicit trusted quantity is extracted from the trusted ledger text via `trusted_count(...)`, OR
     - Every requirement in the group is a certified English sentence whose target noun phrase explicitly opens with an indefinite singular article in `{"a", "an"}` via `trusted_singular(...)`, OR
     - The request is a recognized closed ordinal bound from the trusted ledger text (`group.ordinal`).
  2. For accented Vietnamese `"thêm những quả táo vào đĩa"`, `_closed_alphabet` fails in C2 grouping; `_text_reason` detects non-ASCII requirement text and immediately yields `automatic_add_text_unsupported` (lines 397-406, 449-455).
  3. For ASCII-unaccented `"them nhung qua tao vao dia"`, `trusted_count` is `None` and `trusted_singular` fails (no English determiner in `{"a", "an"}`). `_total_established` returns `False`, cleanly terminating with `automatic_add_count_unquantified` (lines 457-458).
  4. Bare nouns (`"apples"`, `"cats"`, `"hat"`) and definite articles (`"the cats"`, `"the hat"`) fail `trusted_singular` because `"the"`, possessives, and bare nouns are number-neutral. They terminate terminal with `automatic_add_count_unquantified`.
  The flaw is completely eliminated as a bug class across both English and multilingual domains.

---

### Finding 2 (P3 - Non-blocking in Attempt 1): Potential unhandled `StopIteration` if `placement_regions` is empty
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`automatic_placement.py:493-497`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L493-L497)
- **Concrete Input:** An assembled candidate plan where `placement_regions = ()` (0 regions).
- **Analysis:**
  Previously, `host_ids = {item.parent_region_id for item in placement_regions}` resulted in an empty set, bypassing `len(host_ids) > 1` and triggering an unhandled `StopIteration` on `next(iter(host_ids))`.
  The changed code now guards:
  ```python
  if len(data.edits) != 1 or len(host_ids) != 1:
      raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
  ```
  When `placement_regions` is empty, `len(host_ids) == 0 != 1`, which cleanly raises `AutomaticPlacementError(REASON_PROPOSAL_INVALID)`. `next(iter(host_ids))` is never reached. This is directly verified by `test_plan_without_placement_regions_is_a_proposal_failure`.

---

### Finding 3 (P3 - Non-blocking in Attempt 1): Ordinal requests terminated terminal (R-195 scope narrowing)
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`observation_audit.py:894-922`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L894-L922): `_ORDINAL_WORDS` (2..12, 2nd..12th).
  - [`observation_audit.py:1050-1052`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L1050-L1052): `_ORDINAL_LEADS`.
  - [`observation_audit.py:2020-2088`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L2020-L2088): `_count_phrase(..., ordinal=True)`.
  - [`observation_audit.py:2548-2555, 2634-2638`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L2548-L2555): Ordinal binding in `_bind_group`.
  - [`automatic_placement.py:463-468`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L463-L468): Exact $n-1$ visible check and cap enforcement.
- **Concrete Input:** `"add a second mug"` with 1 mug visible.
- **Analysis:**
  Per User Decision 276, ordinals were implemented in Attempt 2 under the new `review.automatic_add.ordinal_requests` setting. The system extracts the ordinal index $n$ from trusted ledger text, verifies that exactly $n-1$ objects are already visible, verifies $n \le \text{max\_placements}$, and derives a placement of exactly 1 object. Tested comprehensively in `test_automatic_add_selection.py` across all ordinals 2..12.

---

## 2. Check of Changed Lines for New Defects (P0–P2)

The Attempt 2 delta (`notes/delta.diff`) was audited line-by-line against the specific risk criteria:

### 2.1 Count or Total Taken from Model-Named Text
- **Audit:**
  - In `_total_established` ([`automatic_placement.py:368-395`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L368-L395)), the model-named `group.target` is passed to `trusted_count` and `trusted_singular`. However, `_certified_nominal(target)` explicitly returns `None` if `target` carries any quantity words or numeric characters (`if _carries_quantity(text): return None`).
  - The actual numerical total is extracted solely by `_count_phrase` over the trusted `ledger.requirements[index].text`.
  - In `derive_selection` ([`automatic_placement.py:505`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L505)), `expected_count` is derived strictly as `group.required_total - reply.visible_count`, where `group.required_total` was certified from trusted ledger text.
  - In `validate_placement` ([`observation_audit.py:3335-3345`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L3335-L3345)), `_bind_group` re-validates the binding from the ledger and rejects any tampering with `PlacementCode.COUNT_UNESTABLISHED`.
- **Verdict:** **NO DEFECT**. The model-named target cannot inject, alter, or establish a count.

---

### 2.2 Non-English or Mixed-Script Prompts Reaching Placement
- **Audit:**
  - Non-ASCII text (e.g. `"thêm những quả táo"`) fails `_COUNT_TEXT.fullmatch` and `_closed_alphabet`. In `derive_selection` ([`automatic_placement.py:449-455`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L449-L455)), `_text_reason` intercepts unestablished counts and emits `REASON_TEXT_UNSUPPORTED` (`automatic_add_text_unsupported`).
  - ASCII non-English text (e.g. `"deux mugs"`, `"them nhung qua tao"`) contains no English number words or singular articles in `{"a", "an"}`. `_total_established` evaluates to `False`, immediately triggering `AutomaticPlacementError(REASON_COUNT_UNQUANTIFIED)`.
  - Mixed-script prompts with non-ASCII characters fail closed at `_closed_alphabet`.
- **Verdict:** **NO DEFECT**. No non-English or mixed-script prompt can reach placement.

---

### 2.3 Ordinal Parsing
- **Audit of specific cases:**
  - **"eleventh":** Present in `_ORDINAL_WORDS` (mapped to 11). Correctly parsed.
  - **"12th":** Present in `_ORDINAL_WORDS` (mapped to 12). Correctly parsed.
  - **"13th" / "thirteenth":** Intentionally absent from `_ORDINAL_WORDS`. `_ordinal` returns `None`. Because `"13th"` contains digits, `_carries_quantity` evaluates to `True`, which prevents `trusted_singular` from certifying it as singular. Fails closed with `automatic_add_count_unestablished` / `automatic_add_count_unquantified` (covered by `test_text_outside_the_closed_ordinal_set_is_not_an_ordinal`).
  - **"second-hand":** Contains a hyphen `'-'`, which fails `_COUNT_TEXT = re.compile(r"[a-z0-9\s]+\.?")`. `_count_phrase` returns `None`. Fails closed.
  - **"second hand" (without hyphen):** If target is `"mug"`, `_same_phrase` mismatches `("hand", "mug")` against `"mug"`, returning `None`. Fails closed.
  - **"a second opinion":** Consumes `"opinion"` as a valid noun phrase if target is `"opinion"`. However, in image editing, abstract non-physical concepts cannot be segmented or proposed by VLM/SAM.
  - **Numerals with suffix typos ("2th", "3nd", "4st", "2rd"):** Absent from `_ORDINAL_WORDS`. `_ordinal` returns `None`. Because they contain numeric characters, `_carries_quantity` is `True`, so `trusted_singular` returns `False`. They fail closed with `automatic_add_count_unestablished` / `automatic_add_count_unquantified`.
- **Verdict:** **NO DEFECT**. Ordinal parsing is bounded, strict, and fail-closed.

---

### 2.4 Off-by-One in Visible $n-1$
- **Audit:**
  - Ordinal value $n$ represents the required total scene count after placement (e.g. for `"second"`, $n = 2$).
  - In `derive_selection` ([`automatic_placement.py:467-468`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L467-L468)):
    `if reply.visible_count != group.required_total - 1: raise AutomaticPlacementError(REASON_ORDINAL_COUNT_MISMATCH)`
  - In `validate_placement` ([`observation_audit.py:3335-3340`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L3335-L3340)):
    `to_add = group.required_total - reply.visible_count`
    `if group.ordinal and to_add != 1: return reject(PlacementCode.COUNT_INCONSISTENT)`
  - If $n = 2$ and `visible_count == 1`, $to\_add = 1$ (places exactly 1).
  - If $n = 2$ and `visible_count == 0`, $to\_add = 2 \ne 1$, rejected (`automatic_add_ordinal_count_mismatch`).
  - If $n = 2$ and `visible_count == 2`, $to\_add = 0 < 1$, rejected (`automatic_add_ordinal_count_mismatch`).
  - Hypothesis property test `test_ordinal_places_one_only_with_exactly_n_minus_one_visible_property` exercises $n \in [2..12]$ and visible counts $\in [0..12]$, confirming zero off-by-one errors.
- **Verdict:** **NO DEFECT**. Exact $n-1$ visible requirement is strictly enforced.

---

### 2.5 Placements Above `max_placements`
- **Audit:**
  - For ordinals: In `derive_selection` ([`automatic_placement.py:465-466`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L465-L466)):
    `if group.required_total > limits.max_placements: raise AutomaticPlacementError(REASON_COUNT_ABOVE_CAP)`
  - For all selections: In `check_selection` ([`automatic_placement.py:335-336`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L335-L336)):
    `if len(boxes) > limits.max_placements: raise AutomaticPlacementError(REASON_COUNT_ABOVE_CAP)`
  - In `validate_placement` ([`observation_audit.py:3341-3342`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/observation_audit.py#L3341-L3342)):
    `if to_add > limits.max_added_instances: return reject(PlacementCode.COUNT_EXCEEDS_LIMIT)`
- **Verdict:** **NO DEFECT**. Placements above cap cannot proceed.

---

### 2.6 The New Required Setting `review.automatic_add.ordinal_requests`
- **Audit:**
  - **Schema:** Defined in `AutomaticAddSettings` as `ordinal_requests: StrictBool` ([`config.py:5122`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/config.py#L5122)).
  - **No Hidden Default:** `require_explicit_profile` checks `set(cls.model_fields).difference(value)`. An omitted key in YAML raises `ValueError("automatic ADD profile must declare every setting explicitly")`.
  - **Committed Profiles:** Declared explicitly as `ordinal_requests: true` across all 4 production and evaluation profiles (`dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `evaluation/r3-gen-8gb.example.yaml`).
  - **Validation & Override Tests:**
    - Reject non-bools (`ordinal_requests: 1`, `ordinal_requests: "true"`): verified in `test_an_unknown_value_is_refused`.
    - Override to `False`: verified in `test_non_default_values_are_accepted_and_reach_the_settings`.
    - Flag behavior: `test_ordinal_flag_off_leaves_ordinal_text_unestablished` verifies that when `ordinal_requests: false`, ordinal prompts terminate with `REASON_COUNT_UNESTABLISHED`.
    - Routing: `test_ordinal_requests_flag_reaches_only_the_automatic_planner_limits` and `test_the_human_f4_path_never_accepts_ordinal_text` verify that the human F4 path never inherits this flag and always fails closed.
- **Verdict:** **NO DEFECT**. Fully validated, zero hidden defaults, comprehensively tested.

---

### 2.7 Empty `placement_regions` Path
- **Audit:**
  - [`automatic_placement.py:493-497`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-rereview/notes/files/automatic_placement.py#L493-L497) guards:
    `if len(data.edits) != 1 or len(host_ids) != 1: raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)`
  - Empty `placement_regions` yields `len(host_ids) == 0 != 1`, which cleanly raises `REASON_PROPOSAL_INVALID` without exhausting `next(iter(...))`.
  - Tested directly in `test_plan_without_placement_regions_is_a_proposal_failure`.
- **Verdict:** **NO DEFECT**.

---

### 2.8 Verification Tests
- **Audit:**
  The Attempt 2 delta adds extensive test coverage:
  - 14 new tracked unit and property tests in `test_automatic_add_selection.py`.
  - 1 new tracked test file `test_automatic_add_receipt.py` (7 tests covering receipt tampering and bundle mismatch).
  - 2 new negative tests in `test_automatic_add_record.py` for non-automatic job resolution.
  - Configuration audit tests in `test_automatic_add_config.py`.
  - 12 mutation tests (M1–M12) probed by the implementer, killing all real mutants.
- **Verdict:** **PASS**.

---

## 3. Judgment of Implementer Notes

1. **Ordinals limited to 2..12:**  
   *Judgment:* **ACCEPTABLE FAIL-CLOSED RESIDUAL / BOUNDED NARROWING OF R-195.**  
   The system mirrors the closed cardinal lexicon (1..12). Because diffusion image editing has an architectural limit of 3 added instances in profiles and at most 8 instances in schema, supporting ordinals up to the 12th object exceeds realistic generation capability. Prompts requesting ordinals $\ge 13$ terminate terminal without guessing.

2. **Fourth terminal under cap 3:**  
   *Judgment:* **ACCEPTABLE FAIL-CLOSED BEHAVIOR.**  
   "A fourth mug" specifies a post-placement total of 4 objects. Under profiles where `max_placements = 3`, this exceeds the configured scene quota and correctly terminates with `automatic_add_count_above_cap`. Overriding `max_placements` to 4 allows it to pass, proving configurability.

3. **"the mug" or bare "mug" terminal:**  
   *Judgment:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.**  
   In English, definite and bare nouns ("the mug", "mug") are number-neutral and frequently refer to existing objects or mass nouns. Terminating terminal with `automatic_add_count_unquantified` upholds the core invariant that the pipeline must never guess an unquantified count. Phrasing as `"a mug"` or `"1 mug"` succeeds.

---

## 4. Requirement and Gate Coverage Table

| Area / Requirement | Gate / File Check | Status | Verification Evidence / Notes |
|---|---|---|---|
| **R-193 Automatic ADD** | G02 acceptor, single job, no human attestation | **PASS** | `AutomaticPlacementRecord` persisted; real mint chains to `CANDIDATE_QUEUED`. |
| **R-193 Terminal State** | G17 settles `completed_unverified` | **PASS** | `passed_automated_checks = False`, reason `placement_final_count_required`. |
| **R-194 Un-hosted Geometry** | Area fraction, pixel aspect, image bounds | **PASS** | Normalized area fraction; pixel aspect using bound source size. |
| **R-194 Zero Protected Overlap** | Zero shared pixel with keep boxes | **PASS** | Outward-rounded pixel bounding box intersection with protected keep boxes. |
| **R-195 Counted Plurals** | Derived count equals `required - visible` | **PASS** | Derived strictly from trusted requirement text, capped by `max_placements`. |
| **R-195 Ordinal Requests** | "add a second mug" placement (Decision 276) | **PASS** | Closed ordinals 2..12, exact $n-1$ visible, places exactly 1. |
| **R-190 Unquantified Plural** | Never guess count on plural or unestablished noun | **PASS** | Strict fail-closed allowlist via `_total_established` and `trusted_singular`. |
| **Multilingual Safety** | Non-English / mixed-script prompts | **PASS** | Accented non-ASCII ends `automatic_add_text_unsupported`; unaccented ASCII ends `automatic_add_count_unquantified`. |
| **R-163 Offline Review Page** | Static HTML, CSP, data URIs, no write-back | **PASS** | Full escaping, no `<script>`, bound SHA-256 validation. |
| **Configuration Audit** | All 9 fields explicit, no hidden defaults | **PASS** | `ordinal_requests: StrictBool` added; all 4 profiles updated; override tested. |
| **Authority Isolation** | Replay & tamper fail-closed | **PASS** | Tampered receipt fields, bundle mismatches, and route mismatches rejected. |

---

## 5. Final Verdict

**ACCEPT**

The Attempt 2 implementation resolves all earlier findings from Attempt 1, replaces the heuristic plural check with a fail-closed allowlist architecture, cleanly integrates ordinal requests per User Decision 276, and introduces no new P0–P2 defects.

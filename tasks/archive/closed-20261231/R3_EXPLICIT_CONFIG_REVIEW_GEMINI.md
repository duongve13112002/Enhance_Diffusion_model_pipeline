> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-EXPLICIT-CONFIG attempt 1

**Reviewer:** Independent Reviewer (Gemini 3.8 Flash)  
**Date:** 2026-10-14  
**Scope:** `notes/delta.diff`, `tasks/R3_EXPLICIT_CONFIG_TASK.md`, `notes/brief.md`, modified source files in `src/image_correction/`, and language configurations in `configs/languages/`.  
**Note:** Profiles and tests are not present in this workspace (recorded as not checked per `notes/brief.md`).

---

## Verdict

**RETURN**

The change successfully converts numerous hidden source defaults into required profile fields, eliminates singleton application instances with implicit defaults (`create_correction_app()`), removes `exclude_if` omissions from automatic ADD configurations so evidence bindings and digests fail closed on legacy dumps, and allowlists Pillow resampling filters. 

However, the task must be **RETURNED** due to:
1. **[P1] False-Pass Safety Defect in Language Gates:** Disabling a language in `configs/languages/keyword_gate.json` drops index-head and subject-preposition vetoes for that language in `generation_keyword_gate.py`. As a result, candidate reference prompts (e.g. `"Kapitel Zwei"` or `"Entwurf 2"` when German is disabled) cease to be vetoed, match the name form, and have their numeral refusal waived, allowing a false pass. This violates the non-negotiable rule that a disabled language must only make checks stricter or leave text visibly unread, never allow a false pass.
2. **[P2] Missing Path Containment Validation:** `language_tables.py` (`_read_json`, `load_keyword_gate_tables`, `load_numeral_languages`) reads arbitrary paths without checking that resolved paths are contained within `<project_root>`, violating workspace storage containment rules (Section 6).

---

## Findings Table

| # | Severity | Location | Summary | Status |
|---|---|---|---|---|
| F1 | **P1** | [generation_keyword_gate.py:985-987](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/generation_keyword_gate.py#L985-L987) | Disabling a language in `keyword_gate.json` drops index-head vetoes, causing false-pass admittance of numbered references as names | **Reasoned** (Blocks) |
| F2 | **P2** | [language_tables.py:163-170, 184-187](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/language_tables.py#L163-L170) | `_read_json` and loader functions do not validate path containment within `<project_root>` | **Reasoned** (Blocks) |
| F3 | **P3** | [language_tables.py:3027-3047](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/language_tables.py#L3027-L3047) | Missing Unicode canonical decomposition/composition (`NFC`) normalization upon loading table words | **Reasoned** (Advisory) |
| F4 | **P3** | [generation_keyword_gate.py:984](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/generation_keyword_gate.py#L984) | Hardcoded dependency on English (`"en"`) in `_index_vocabulary()` raises unhandled `KeyError` if `"en"` is omitted from custom table concepts | **Reasoned** (Advisory) |

---

## Detailed Findings

### F1. [P1] Disabling a language in `keyword_gate.json` drops index-head vetoes, causing false-pass admittance of numbered references
* **File & Lines:** [`src/image_correction/generation_keyword_gate.py:985-987`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/generation_keyword_gate.py#L985-L987), [`src/image_correction/language_tables.py:9-14`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/language_tables.py#L9-L14)
* **Input:** Prompt referencing an indexed draft, chapter, or candidate version in an unenabled or disabled language, e.g. `"Ein Kapitel Zwei"` or `"Entwurf 2"` when `"de"` is removed from `enabled_languages` in `configs/languages/keyword_gate.json`.
* **Observed:**
  In `_index_vocabulary(tables)`, vocabulary is assembled by iterating strictly over `tables.enabled_languages`:
  ```python
  for language in tables.enabled_languages:
      for form in all_forms(language):
          ...
          exact |= found_exact
          skeletons |= found_skeletons
  ```
  When a language (e.g. `"de"`) is omitted from `enabled_languages`, its index concepts (`"kapitel"`, `"entwurf"`, `"teil"`, etc.) are absent from `_INDEX_HEADS` and `_EXACT_INDEX_HEADS`.
  In `_plain_word(token)`:
  ```python
  def _plain_word(token: _Token) -> bool:
      return (
          token.kind == "word"
          ...
          and not _index_head(token)
          and not _subject_preposition(token)
      )
  ```
  `_index_head("Kapitel")` evaluates to `False`, so `"Kapitel"` is classified as a valid plain name head.
  In `number_in_name_position()`:
  - `_veto_scope()` checks `any(_index_word(word) for word in words[low:high])`. Since `"Kapitel"` is not an index word, no veto triggers (`_veto_scope()` returns `False`).
  - `_name_form()` verifies that the preceding token is a plain word (`"Kapitel"`) and that `"Zwei"` begins with an uppercase letter. It returns `True`.
  - `number_in_name_position()` returns `True`, treating `"Zwei"` as a legitimate person/entity name (like `"Henry VIII"`).
  - The numeral refusal for `"Zwei"` is waived.
  - The keyword gate ADMITS the prompt.
* **Expected:**
  At baseline (with German enabled), `"Kapitel"` is recognized as an index head, `_veto_scope()` returns `True`, `number_in_name_position()` returns `False`, `"Zwei"` is NOT waived, and the prompt is REFUSED with code `NUMERAL`.
  Per R3-EXPLICIT-CONFIG acceptance criteria and `notes/brief.md` Check #2: *"a disabled language must only make checks stricter or leave text unread visibly, never allow a false pass"*. Disabling a language must never weaken safety checks or drop vetoes.
* **Impact:**
  Severe false pass in reference safety gating. Disabling an unneeded language creates an inadvertent bypass for numbered candidate and reference prompts, allowing users or LLM planners to refer to generated candidates and drafts using words from disabled languages.
* **Minimal Fix:**
  In `generation_keyword_gate.py:985` (and similarly for `_preposition_vocabulary`), populate `_INDEX_HEADS`, `_EXACT_INDEX_HEADS`, `_INDEX_HEAD_PAIRS`, and `_COMPOUND_TAILS` across **all** covered languages in `tables.index_concepts` (or `covered_languages()`), ensuring index-head and preposition vetoes remain fail-closed regardless of whether a language is enabled for reader execution (mirroring how `count_numerals.py` correctly preserves all `_LEXICONS` for masking).

---

### F2. [P2] Missing Path Containment Validation in Language Table Loaders
* **File & Lines:** [`src/image_correction/language_tables.py:163-170, 184-187, 256-259`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/language_tables.py#L163-L170)
* **Input:** Calling `load_keyword_gate_tables(path=Path("/etc/passwd"))` or `load_numeral_languages(known, path=Path("C:/external/table.json"))`.
* **Observed:**
  `_read_json(path)` reads the target file directly using `path.read_bytes()` without checking that `path.resolve()` resides within `<project_root>` (or `LANGUAGES_DIR`).
* **Expected:**
  CLAUDE.md / AGENTS.md Section 6 mandates: *"Configurable paths are valid only inside the root: validate containment after normalizing and resolving links or junctions; an outside path fails clearly; never substitute or write elsewhere"*. `notes/brief.md` Check #2 explicitly specifies auditing *"path containment"*.
* **Impact:**
  Violation of path boundary constraints. Any external caller or script providing a custom path can read files outside the repository workspace.
* **Minimal Fix:**
  In `_read_json(path)`:
  ```python
  root = Path(__file__).resolve().parents[2]
  resolved = path.resolve()
  try:
      resolved.relative_to(root)
  except ValueError:
      raise LanguageTablesError(f"language data path outside project root: {path}")
  ```

---

### F3. [P3] Missing Unicode Canonical Decomposition/Composition (`NFC`) Normalization Upon Loading
* **File & Lines:** [`src/image_correction/language_tables.py:3027-3047`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/language_tables.py#L3027-L3047)
* **Input:** A JSON data file containing decomposed Unicode sequences (NFD), e.g. `"i\u0301ndice"`.
* **Observed:**
  `language_tables.py` does not import `unicodedata` and performs no normalization on strings extracted from JSON. `HeadForm(text, ambiguous)` stores `text` in whatever encoding was in the file, and `_MAX_FORM_CHARACTERS` validates raw code point length rather than grapheme/canonical character count.
* **Expected:**
  Per Brief Check #2 (*"Unicode normalization"*), table words should be canonically normalized to NFC at load time to prevent discrepancies across consumers that inspect `index_concepts` or `subject_prepositions` directly.
* **Impact:**
  Advisory / non-blocking. Code point counting in `_MAX_FORM_CHARACTERS` may reject valid multi-byte decomposed characters or pass unnormalized representations to consumers.
* **Minimal Fix:**
  Import `unicodedata` in `language_tables.py` and normalize in `parse_word()`:
  ```python
  text = unicodedata.normalize("NFC", raw.strip())
  ```

---

### F4. [P3] Hardcoded English Dependency in `_index_vocabulary()` Causes Unhandled `KeyError`
* **File & Lines:** [`src/image_correction/generation_keyword_gate.py:984`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/explicitconfig-rev-g/src/image_correction/generation_keyword_gate.py#L984)
* **Input:** A custom or operator-provided `keyword_gate.json` where `"en"` is not present in `index_concepts`.
* **Observed:**
  `_index_vocabulary()` executes `english = {_skeleton(form.text.casefold()) for form in all_forms("en")}`. If `"en"` is omitted from the table, `all_forms("en")` raises `KeyError: 'en'` during subscriber initialization at module import time.
* **Expected:**
  `load_keyword_gate_tables()` should explicitly validate that `"en"` is included in `languages`, raising a structured `LanguageTablesError` rather than crashing later with `KeyError`.
* **Impact:**
  Advisory / non-blocking. An unhandled `KeyError` crashes import if a non-English table is supplied.
* **Minimal Fix:**
  In `load_keyword_gate_tables()`, assert `"en" in languages` and `"en" in enabled` with `raise LanguageTablesError("keyword gate tables must include 'en'")`.

---

## Coverage Table

| Dimension | Scope / Target | Assessment & Reasoning |
|---|---|---|
| **1. Behaviour at Today's Values** | Profiles, constants, defaults across G3/G4 | **Clean**: All defaults removed from source have been preserved as required profile keys at today's values (`restore_resample: "bicubic"`, `host_match_min_iou: 0.9`, `relation_envelope_fraction_ceiling: 0.4`, `output_resolution: 1024`, `flux_reference_ceiling: 3`). Behaviour is identical when today's values are declared. |
| **2. Silent Fallback & Profile Gates** | Refusal on missing keys, `.get(..., default)`, `Field(default=...)` | **Clean**: `SegmentationSettings`, `ExecutionSettings`, and `AutomaticAddSettings` enforce `require_explicit_profile`, which compares `model_fields` against provided keys and raises `ValueError` on any missing key. Adapter dataclasses (`Sam3ExternalClientConfig`, `CorrectionApiLimits`, `EditorExternalClientConfig`, `Flux2BackendConfig`, etc.) have had all non-safety defaults removed; missing arguments raise `TypeError`. Module-level unconfigured singleton `app = create_correction_app()` removed. |
| **3. Language Tables Loading & Safety** | `language_tables.py`, `keyword_gate.json`, `numerals.json` | **Defect**: Loading and schema validation are thorough (checks schemas, top keys, integer bounds, duplicate keys). Numeral masking in `count_numerals.py` correctly retains all lexicons to stay fail-closed. However, disabling a gate language drops index-head vetoes, creating a false pass (**F1, P1**). Loader lacks path containment (**F2, P2**). |
| **4. Evidence Binding & Digests** | Digest inclusions, legacy dumps & stored proposals | **Clean**: `exclude_if` removed from `placement_fallback`, `placement_mode`, `placement_mode_by_route`, `editor_placed`. New required fields enter `.model_dump()` and SHA-256 digests. Old stored dumps/proposals lacking these keys are rejected fail-closed with explicit validation errors. |
| **5. Source Clamps & Literal Classifications** | Single-value Literals, model-bounds | **Clean**: `output_resolution: Literal[1024]` in `GeminiEditorSettings` is legitimate and correctly classified as `artifact-bound (model-bound)` because the official Google Gemini API documentation for `gemini-3.1-flash-lite-image` only supports 1K resolution. Default was removed, forcing explicit declaration. `RestoreResample` allows `bilinear`, `bicubic`, `lanczos` (decision 35 configurable). |
| **6. Edge & Failure Paths** | Standalone profiles, boundary validators | **Clean**: Standalone profiles forbid `execution` sections; `restrict_standalone_sections` strictly enforces placeholder and raises `ValueError` if a full profile omits `execution` or a standalone profile includes it. |
| **7. Security & Secrets** | Secrets handling, loopback invariants | **Clean**: No secrets exposed or modified. `secret_path` in `GeminiEditorSettings` has default removed. `allow_loopback_http: bool = False` properly retained as safety-bound. |
| **8. Tests & Documentation** | Task handoff, audit table, docs | **Partially Checked**: Tests and profiles are not present in this workspace (not checked per brief). Configuration audit table in task handoff is complete. Docs updated in `configs/README.md` and `docs/editors.md`. |

---

## Conclusion

The refactoring achieves the goal of eliminating hidden defaults across G3/G4 settings. However, the task must be returned to resolve the safety gate false-pass defect (**F1**) and path containment (**F2**). Once `generation_keyword_gate.py` keeps index-head vetoes permanently active across all table concepts and `language_tables.py` enforces workspace path containment, the change will be ready for acceptance.

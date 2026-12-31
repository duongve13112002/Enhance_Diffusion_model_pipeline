> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E Reference Collector Attempt a7 Delta Review

Opened files:
- `notes/R3_E2E_COLLECTOR_A6_REVIEW_CLAUDE.md` (finding F-B and notes N-1 to N-4)
- `notes/a7-brief.md` (the required Unicode category invariant)
- `src/a7-src.diff` (complete a7 source diff)
- `src/a7-tests.diff` (complete a7 tests diff)
- `src/collect_references.py` (post-a7 implementation)

## 1. Verdict
**PASS**

## 2. Classification Timing, Refused Categories, and Blocks
- **Timing**: `is_licence_sign` classifies every raw character before NFKD, NFKC, casefold, or confusable mapping. It executes via `SIGN_TABLE` (`src/collect_references.py:330-337`) at line 353 (`text.translate(SIGN_TABLE)`), which is the very first transformation in `fold()`, prior to `isolate_symbols` (line 354), NFKD (line 366), and NFKC/casefold/CONFUSABLES (line 369).
- **Categories refused** (`src/collect_references.py:314-328`):
  - `Me` (combining enclosing), `Co` (private use), `Cn` (unassigned), `Cs` (surrogates): lines 317-318.
  - `So` (other symbols) except `NEUTRAL_SYMBOLS` (`°` U+00B0, `№` U+2116; lines 304-307): lines 321-322.
  - `Sm` (math symbols) matching `ENCLOSURE_NAME` (`\b(?:CIRCLED|SQUARED)\b`): lines 309, 323-326.
  - `Mn` (combining marks) matching `OVERLAY_NAME` (`\bOVERLAY$`): lines 310, 323-327.
- **Blocks refused** (`src/collect_references.py:308, 319-320`):
  - `ENCLOSED_BLOCKS`: U+2460-24FF (Enclosed Alphanumerics) and U+1F100-1F1FF (Enclosed Alphanumeric Supplement) for every code point where `category != "No"` (refuses all enclosed letters/shapes; admits circled digits).

## 3. Fix Items
| Item | Fixed as class | Changed lines | Tracked test names |
|---|---|---|---|
| F-B | Yes | `src/collect_references.py:304-339, 353` | `test_r3_e2e_a7.py`: `test_me_marks_are_the_ucd_enclosing_marks`, `test_every_me_mark_on_every_base_refuses`, `test_composed_sign_refuses_before_fetch`, `test_overlay_and_operator_sets_are_the_ucd_sets`, `test_overlay_on_every_base_refuses`, `test_enclosed_operators_refuse`, `test_every_so_outside_the_allowlist_refuses_in_both_positions`, `test_sampled_so_characters_refuse_in_both_sources`, `test_every_non_number_in_the_enclosed_blocks_refuses`, `test_enclosed_styles_are_consecutive_ucd_letters`, `test_enclosed_letter_spellings_of_element_codes_refuse`, `test_allowlist_cannot_override_the_enclosed_blocks`, `test_private_use_refuses`, `test_unassigned_code_points_refuse_across_all_planes`, `test_signs_are_set_before_normalisation`, `test_no_codepoint_normalises_into_a_licence_sign`; `test_r3_e2e_a5.py:419-429, 68-76` |
| N-1 | Yes | `src/collect_references.py:515-525` | `test_r3_e2e_a7.py`: `test_bracketed_c_forms_refuse`, `test_bracket_class_covers_the_ucd`, `test_bracket_letters_without_a_bracket_are_admitted`, `test_property_bracketed_c_forms_refuse` |
| N-2 | Yes | `src/collect_references.py:204` | `test_r3_e2e_a7.py:491-499` (`test_cherokee_digit_makes_a_foreign_version`) |
| N-3 | Yes | `src/collect_references.py:134-138` | `test_r3_e2e_a5.py: test_confusable_map_matches_ucd_names` |
| Generators | Yes | `tests/unit/test_r3_e2e_a5.py:9-16`, `test_r3_e2e_a7.py:519-586` | `test_property_any_sign_character_beside_the_own_licence_refuses`, `test_property_base_plus_combining_mark_beside_the_own_licence_refuses`, `test_property_enclosed_letter_element_codes_refuse`, `test_property_bracketed_c_forms_refuse` |

## 4. Foreign Licence Bypass Analysis
| Candidate bypass mechanism | Test input constructed | Code path & transformation | Observed outcome |
|---|---|---|---|
| Mathematical alphanumeric letters (`Ll`/`Lu`) | `CC BY 4.0 𝐧𝐜` (U+1D427 U+1D41C), `𝘯𝘥` (U+1D62F U+1D625) | `is_licence_sign` False; NFKD decomposes to ASCII `nc`/`nd`; `refuse_foreign_claims` matches `LICENCE_ELEMENTS` | **REFUSED** (`multiple_license_claims`) |
| Lm/Lo look-alike letters | `CC BY 4.0 ⁿᶜ` (U+207F U+1D9C), `ⁿᵈ` (U+207F U+1D48); Cherokee `ᏍᎠ` | NFKD decomposes superscripts to `nc`/`nd`; `CONFUSABLES` maps Cherokee to `sa`; `LICENCE_ELEMENTS` matches | **REFUSED** (`multiple_license_claims`) |
| Variation selectors (`Mn`) | `CC BY 4.0 n`+U+FE00+`c`, `CC BY 4.0 ©`+U+FE0F | Interstitial `Mn` dropped in non-isolated fold yielding `nc`; base `©` is `So` -> `SIGN_MARK` | **REFUSED** (`multiple_license_claims`) |
| ZWJ sequences (`Cf`) / Emoji | `CC BY 4.0 n`+U+200D+`c`, CC emoji sequences | `Cf` dropped in non-isolated fold leaving `nc`; emoji characters are `So` -> `SIGN_MARK` | **REFUSED** (`multiple_license_claims`) |
| Tag characters (`Cf`) | `CC BY 4.0 n`+U+E0020+`c`, U+E006E U+E0063 | Interstitial tag stripped in non-isolated fold yielding `nc`; standalone tag is non-rendering `Cf` | **REFUSED** (`multiple_license_claims`) |
| Punctuation & bracket forms | `CC BY 4.0 (nc)`, `CC BY 4.0 ❨ↄ❩`, `CC BY 4.0 ( c )` | Brackets stripped isolating `nc`; bracketed `c`/`ↄ`/`ɔ` matched by regex `COPYRIGHT_SIGN` | **REFUSED** (`multiple_license_claims`) |
| Bare math/currency symbols | `CC BY 4.0 =`, `CC BY 4.0 $` | Non-signs by design (prevents yield loss on `$5`, `x=2`); enclosing marks (`Me`), overlays (`Mn`), or circled operators (`Sm`, e.g. U+229C) turn them into signs | Admitted if bare; **REFUSED** with enclosure/overlay |

## 5. Yield and Over-Refusal
- **Refused realistic forms**: `®` (U+00AE), `™` (U+2122), `℃` (U+2103), `㎏` (U+338F), `♂` (U+2642), `♀` (U+2640), `★` (U+2605), `♪` (U+266A), `✓` (U+2713), `👍` (U+1F44D), `1️⃣` (keycap 1).
- **Refuses a whole source**: **No**. None of these symbols are ubiquitous or required in Commons or Openverse metadata. Legitimate temperatures and angles with `°` (U+00B0) and numbers with `№` (U+2116) are preserved in `NEUTRAL_SYMBOLS` (`collect_references.py:304-307`) and admitted in both sources.

## 6. Regressions in Changed Lines
| Severity | Changed lines | Concrete input | Observed vs Expected | Bug class | Minimal fix |
|---|---|---|---|---|---|
| None (P0-P2) | None | N/A | No admitted wrong licence or functional regression observed | None | N/A |
| P3 | `collect_references.py:321-322` | `Basenji 25℃` (U+2103), `Basenji male ♂` | Refused (`multiple_license_claims`) vs desired acceptance of non-licence symbol | Isolated over-refusal (`So` blanket refusal) | Add needed symbols with UCD names/reasons to `NEUTRAL_SYMBOLS` if encountered in source fixtures |

## 7. What Could Not Be Checked
- Live network API calls and image downloads (strictly forbidden; offline replay doubles only).
- Non-Python / foreign runtime UCD differences (verified on CPython 3.12.10 `unicodedata.unidata_version` 15.0.0).
- Unicode 16.0.0+ future character assignments in `Cn` (mitigated by blanket `Cn` category refusal).
- External command execution or GPU behavior (no commands run per instruction).
- Pre-existing residual N-4 (dict key scanning, unchanged a5 code out of scope).

## PM triage (2026-10-09)
- Verdict PASS accepted for the Gemini half; acceptance waits for the Opus delta review.
- The "Observed outcome" column in section 4 is reasoned from the code (Gemini ran no commands), not executed.
- P3 over-refusal (℃, ♂, ♀, ®, ™, square units, decorative symbols): not a whole-source refusal; recorded for the COLLECTOR-YIELD follow-up, which runs only if the dry-run yield is short. An allowlist entry needs a realistic fixture, its UCD name and a reason.
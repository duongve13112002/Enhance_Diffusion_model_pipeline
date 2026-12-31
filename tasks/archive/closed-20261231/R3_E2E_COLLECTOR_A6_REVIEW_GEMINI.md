> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E Collector a6 Delta Review (Gemini Second Reviewer)

Opened files:
- `notes/R3_E2E_COLLECTOR_A5_REVIEW_CLAUDE.md` (finding F-A and notes N-A to N-G)
- `notes/a6-brief.md` (fix list and the unchanged allowlist invariant)
- `notes/a6-delta.diff` (complete a6 change, source and tests)
- `src/collect_references.py` (post-a6)

## 1. Verdict
**PASS** (no P0–P2 blocking regressions; invariant holds; download unblocked for <= 300 CC0/CC-BY/CC-BY-SA images).

## 2. Fix-List Items Audit
| Fix-List Item | Fixed as a class? | File:Line | Tracked Test Name from Diff | Sibling Forms Still Open |
|---|---|---|---|---|
| F-A (Symbol class) | Yes | `src/collect_references.py:293-324,338` | `test_licence_symbol_refuses_next_to_own_claim`, `test_ucd_sweep_symbols_all_refuse`, `test_no_codepoint_normalises_into_a_licence_symbol`, `test_licence_symbol_refuses_before_fetch` | None in UCD 15.0 / 18.0; U+33C4 SQUARE CC deliberate omission (folds to 'cc') |
| N-C (Lookbehind) | Yes | `src/collect_references.py:492` | `test_version_after_period_refuses`, `test_neutral_and_own_controls_admitted` | Comma decimal versions (`4,0`), versions outside `VERSIONS` |
| N-E (photoCC0 & suffix tests) | Yes | `tests/unit/test_r3_e2e_a5.py:262,293-301` | `test_sibling_forms_all_refuse`, `test_openverse_attribution_must_equal_generated_text` | Non-allowlisted glued endings not in `GLUED_CODE` (`PhotoNC`, deliberate residual N-D) |
| N-A (Confusables) | Yes | `src/collect_references.py:139-280,317-323` | `test_confusable_map_matches_ucd_names`, `test_confusable_letters_fold_to_latin`, `test_lookalike_forms_refuse`, `test_parenthesized_c_keeps_its_copyright_form` | Cherokee/Lisu non-letters, digits other than U+13CE, math alphanumerics |
| Audit rows | Yes | `tests/unit/test_r3_e2e_a5.py:323-338` | `test_openverse_slug_outside_allowlist_refuses`, `test_openverse_version_outside_list_refuses` | None (VERSIONS at `collect_references.py:61`, slug allowlist at `:837` verified) |

## 3. Symbol Detection Before Normalisation
Licence and copyright symbols are detected **before** normalisation can erase them. In `src/collect_references.py:338`, `text = text.translate(PRE_FOLD)` runs inside `fold()` prior to NFKD (`:349`), casefolding (`:354`), and NFKC (`:354`). `PRE_FOLD` (`:316-324`) maps all 17 codepoints in `LICENCE_SYMBOL_POINTS` (`:293-311`) to `" © "` (`SIGN_MARK` = U+00A9). This prevents NFKC compatibility decomposition from converting circled/squared symbols (e.g. U+24B8 / U+24D2) into plain ASCII `c`/`C`. The resulting `©` survives NFKD/NFKC and is matched by `COPYRIGHT_SIGN` (`:494`) in `refuse_foreign_claims` (`:533`). Parenthesized letters (U+249C–U+24B5, U+1F110–U+1F129) map to bare letters so element runs like `(n)(d)` trigger `GLUED_CODE`/`LICENCE_ELEMENTS`, while parenthesized `c` (U+249E, U+1F112) is preserved and decomposes to `(c)`, triggering `COPYRIGHT_SIGN`.

## 4. Foreign Licence Sign Construction Probes
Tested constructions placing a foreign licence sign next to own licence (`CC-BY-4.0` / `CC0-1.0`):
| Probe Category | Constructed Input | Code Scan Outcome | Mechanism / Reason |
|---|---|---|---|
| NC | `"CC BY 4.0 NC"` | Refused | `own_mentions` removes own; remainder `nc` triggers `LICENCE_ELEMENTS` and `GLUED_CODE` (`:523,525`) |
| ND | `"CC BY 4.0 ND"` | Refused | Remainder `nd` triggers `LICENCE_ELEMENTS` and `GLUED_CODE` (`:523,525`) |
| SA | `"CC BY 4.0 SA"` | Refused | Remainder `sa` triggers `LICENCE_ELEMENTS` (`:525`) |
| BY | `"CC0 1.0 BY"` | Refused | Remainder `by` triggers `LICENCE_ELEMENTS` (`:525`) |
| Another version | `".4.0:CC BY 1.0"`, `"CC BY 4.0 2.0"` | Refused | `(?<![0-9])(?<![0-9]\.)` catches `.4.0` (`:492`); `(?!{SEP}[0-9])` blocks `own_mentions` on `4.0 2.0` |
| CC symbol | `"CC BY 4.0 " + chr(0x1F10F)` (NC) | Refused | `PRE_FOLD` (`:338`) produces `©`; caught by `COPYRIGHT_SIGN` (`:533`) |
| Copyright sign | `"CC BY 4.0 ©"`, `"... " + chr(0x2117)` | Refused | `COPYRIGHT_SIGN` matches `\u00a9` directly or via `PRE_FOLD` expansion (`:533`) |
| Look-alike letter | `"CC BY 4.0 \u0274\u1D04"` (small cap NC) | Refused | `CONFUSABLES` (`:144,151`) folds to `nc`; caught by `LICENCE_ELEMENTS` (`:525`) |

## 5. Regressions in Changed Lines Only
| Severity | File:Line | Concrete Input | Observed vs Expected | Bug Class | Minimal Fix |
|---|---|---|---|---|---|
| None (P0–P2) | N/A | N/A | No wrong licence admitted (P1=0); no whole source refused (P2=0) | N/A | N/A |
| P3 (Isolated over-refusal) | `src/collect_references.py:185-280,317-323` | Lisu/Cherokee/parenthesized text folding into `nc`/`nd`/`sa` | Refused vs Neutral text | Over-inclusive confusable mapping | Acceptable per brief invariant; no fix needed |

## 6. What Could Not Be Checked
1. Command execution: No commands were run; test execution via `test_slot.py`, `pytest`, `ruff format --check`, and Hypothesis probes could not be run.
2. Network and live services: No live API calls to Wikimedia Commons or Openverse; no image downloads or binary fetches.
3. Unopened files: Did not open or inspect `tests/unit/test_r3_e2e_a5.py` post-a6 full file (inspected via delta diff), Unicode consortium chart PDFs, or `.tmp/review-claude-a5/` raw probe outputs.
4. Environments: Multi-OS (Linux CI) and GPU execution were not checked.

## PM triage (2026-10-09)
- Accepted as the second (static) review: PASS, no P0-P2. Its P3 (confusable over-refusal) is acceptable under the invariant. Open siblings it names (comma decimal versions, math alphanumerics, Cherokee/Lisu non-letters) are recorded residuals; the Opus delta review decides acceptance.

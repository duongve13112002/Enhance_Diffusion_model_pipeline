> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a6 delta re-review (Claude Opus 5.5, opus-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `2b898c6` against `1aba11a`; frozen hashes matched (collector 6518999a..., a5 test 8b3c6126...). CPython 3.12.10, `unicodedata.unidata_version` 15.0.0. Verdict: **FAIL** (F-B P2; download stays blocked).

## Findings
- **F-B (P2, reproduced, blocking): F-A fixed for the 17 listed code points, not as a class.** `scripts/r3_e2e/collect_references.py:293-324` (`LICENCE_SYMBOL_POINTS`, `PRE_FOLD`: a 17-point denylist), `:338-353` (`fold()`), `:494-534` (`COPYRIGHT_SIGN`, word vocabulary). Root cause: refusal sees only alphanumeric words plus a fixed code-point list. Combining enclosing marks (category Me) become non-word characters (glued view, `:352`) or spaces (isolated view, `:342`), leaving an unrefused base (`$`, `=`, `c`, `ↄ`, `p`); enclosed letters without compatibility decomposition (U+1F150-1F169 negative circled, U+1F170-1F189 negative squared, U+1F1E6-1F1FF regional indicators) stay invisible; a6 mapped only the C forms (1F152, 1F172) and circled P (24C5), not negative circled P (1F15F). Admitted in both sources for CC-BY-4.0, CC-BY-SA-4.0 and CC0-1.0 (`.tmp/review-opus-a6/reports/probe.json`): `$`+U+20E0 (NC), `$`+U+20DD+U+0338, `=`+U+20DD (ND), `C`/`c`+U+20DD, `C`+U+20DE, U+2184/U+0254+U+20DD (copyleft), `P`+U+20DD, `0`+U+20E0 (CC0), U+1F15D U+1F153 (ND), U+1F17D U+1F173 (ND), regional-indicator ND, NC, BY NC. End to end (`reports/collect.json`): `documented_page("CC-BY-4.0")` with `ImageDescription = "CC BY 4.0 $"+U+20E0` gives `total_images=1, downloads=1, rejections=[]` (also `=`+U+20DD, `C`+U+20DD, U+2184+U+20DD, U+1F15D U+1F153). UCD sweep (`reports/sweep.json`): all 7 Me enclosing marks (U+20DD-20E0, U+20E2-20E4) on `$` pass; all 26 negative circled and all 26 negative squared Latin letters except C pass. Expected refusal before fetch (a6 brief objective 1; 207b; R-185). Same outcome as F-A (P2); fails open, so not acceptable as a fail-closed residual. Bug class: non-alphanumeric licence signs (Me marks, enclosed-letter blocks, regional indicators, parenthesis variants, copyleft letter forms). Fix: map every Me code point to ` © ` in `PRE_FOLD` (UCD 15.0.0: U+0488-0489, U+1ABE, U+20DD-20E0, U+20E2-20E4, U+A670-A672), derived from `unicodedata` or pinned by a UCD test; map every Latin or regional-indicator letter in U+2460-24FF and U+1F100-1F1FF to its bare letter (or refuse every So in those blocks); add U+1F15F; tracked UCD-derived test over every Me mark x {C, c, $, =, P, 0, ↄ} and enclosed-letter spellings of nc, nd, by, sa, both sources, all three licences. Expected over-refusal: keycap emoji and decorative enclosed letters (acceptable).

## Non-blocking notes
- **N-1 (P3, reproduced):** `(ↄ)` U+2184, `(ɔ)` U+0254, ornament parentheses `❨c❩` U+2768/2769 and spaced `( c )` admitted on all three licences in both sources. Fix `COPYRIGHT_SIGN = ©|\((?:c|ↄ|ɔ)\)` (casefold covers U+2183, U+0186).
- **N-2 (P3, test gap, reproduced):** reviewer mutant RM3 (drop the `0x13CE: "4"` Cherokee digit) survives (643 passed). Add `"CC BY 2.0 Ꮞ.0"` on CC-BY-2.0 as a refusal case.
- **N-3 (wording):** comment `:134-135` and the task file claim every confusable entry is re-checked against its UCD name; `test_confusable_map_matches_ucd_names` checks only the script prefix for Cherokee and Lisu and only a one-ASCII-character target for the 16 other Latin look-alikes (for example U+026F, U+0284). Fix the wording.
- **N-4 (residual, unchanged a5 code):** dict keys are not scanned (Openverse `meta_data` keys `{"NonCommercial": "true"}`, a Commons extmetadata key `NonCommercial`). Contrived (fixed API schemas), P3, separate task.
- Bare "by" over-refusal ("Photograph by the uploader") already recorded in a5.

## Coverage
| Dimension | Result |
|---|---|
| F-A 17 listed symbols | fixed; RM1 (`PRE_FOLD` moved after NFKD) killed with 74 failures, so the check runs before `fold()` |
| F-A as a class | **open (F-B)**; N-1 |
| N-C | fixed |
| N-E (R1, R3) | fixed (tests present and passing; replays not rerun) |
| N-A | fixed within its recorded scope; N-3 wording |
| M10 equivalence | confirmed (RM2, allowlist removed, survives: tag normalisation and deed prefix admit only `by`, `by-sa`) |
| Regression in changed lines | none; documented CC-BY-4.0, CC-BY-SA-4.0, CC0 pages and Openverse records admitted; realistic own-work texts (Cyrillic, Greek, Japanese, NBSP, U+2011, °, №) admitted |
| Hypothesis explore | 22 passed; generators lack Me marks and enclosed letters (why F-B was missed) |
| Configuration audit, research table | complete; Configuration impact None justified |
| Security, network, lifecycle | clean |

## Commands
Through `test_slot.py` via `.tmp/review-opus-a6/run.py`: `tests/unit/test_r3_e2e_a5.py -q -n 2` 643 passed; explore subset 22 passed; probes `test_review_opus_a6_probe.py` and `test_review_opus_a6_sweep.py` passed (mock_contract, replay double). Mutants: RM1 killed, RM2 survived (equivalent), RM3 survived (N-2).

## not_run
Ruff, flake8, mypy (no suspicion); `ruff format --check`; author mutants M1-M11 and R1/R3 replays; other affected modules; raw `confusables.txt` and Unicode 16-18 data; live calls and downloads; full suite, CI, Linux, GPU.

## Lessons learned (PM to append at acceptance)
Symptom: licence signs escaped a third time, composed with combining enclosing marks or as enclosed letters without decomposition. Root cause: a code-point denylist instead of an invariant over Unicode categories and blocks. Prevention: refuse or map whole categories (Me) and blocks (Enclosed Alphanumerics), and include both in the property-test generators.

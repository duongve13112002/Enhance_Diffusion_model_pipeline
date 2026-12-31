> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a5 delta review (Claude Opus 5.5, opus-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `11f1e5c` against `521b67c`; frozen hashes matched the a5 report. Verdict: **FAIL** (one P2; download stays blocked).

## Summary
a5 closes F-1, F-2, N-1 and N-4 as classes for ASCII and look-alike-letter forms. About 12,000 explore examples (all Unicode punctuation, symbol, separator, control, format and combining characters; entity, tag and comment splits) found no ASCII escape. Yield for all three Commons families and Openverse is intact; the Openverse attribution template matches its primary source exactly.

## Findings
- **F-A (P2, reproduced, blocking): Unicode Creative Commons licence symbols are not in the vocabulary.** `scripts/r3_e2e/collect_references.py:312-379` (`LICENCE_ELEMENTS`, `LICENCE_STEMS`, `GLUED_CODE`, `COPYRIGHT_SIGN`) only see alphanumeric words; `fold()` (`:173-199`) leaves these symbols unchanged (no compatibility decomposition). Probe `reports/test_review_claude_a5_table.py` (output `reports/outcomes.json`): `ImageDescription = "CC BY 4.0 " + U+1F10F` on `documented_page("CC-BY-4.0")` gives `total_images=1, downloads=1, rejections=[]`. Admitted in Commons and Openverse on CC-BY-4.0, CC-BY-SA-4.0 and CC0: own + U+1F10F (NC), own + U+229C (ND), own (U+1F16D U+1F16F U+1F10F) (CC BY NC), U+1F16D U+1F16F U+1F10E (CC BY SA) on a BY or CC0 image, U+1F16D U+1F10D (CC zero) on a BY image, own + U+1F12F (copyleft). Expected refusal before fetch (brief invariant; 207b; R-185). Bug class: non-letter licence-family signs (Unicode 13.0 added CC licence symbols; UCD 15.0.0 names; categories So/Sm). Sibling: U+24B8 / U+24D2 circled C fold to `c` and are not caught as a copyright sign. Fix: safety-bound symbol set {U+1F10D, U+1F10E, U+1F10F, U+1F12F, U+1F16D, U+1F16E, U+1F16F, U+229C, U+24B8, U+24D2} refused in the remainder; add to `SIBLING_FORMS` (both sources) and the property test family list.

## Non-blocking notes
- **N-A (residual, reproduced):** look-alikes outside the Cyrillic/Greek map admitted next to the own licence: Latin small capitals U+0274 U+1D04, Lisu U+A4E0 U+A4DA, Cherokee U+13DF, parenthesized U+24A9 U+249F. Fix if wanted: extend `CONFUSABLES`.
- **N-B (residual, reproduced):** non-English NC/ND prose without a version (`nicht kommerziell`, `keine Bearbeitung`, `NoComercial`, `niet-commercieel`) and English `for personal use only` admitted.
- **N-C (P3, reproduced):** `LICENCE_VERSION` lookbehind `(?<![0-9.])` lets a version after a period escape: `".4.0:CC BY 1.0"` admitted on CC-BY-1.0. Fix `(?<![0-9])(?<![0-9]\.)`.
- **N-D (notes):** other licence names (`WTFPL`) admitted (dual licence is disjunctive); own deed URL with crafted suffix `.../by/4.0/deed.en-nc-nd` admitted as own mention (`DEED_SUFFIX`, unchanged a4 grammar); end-glued `PhotoNC` admitted (deliberate: `and`, `sand`, `inc`).
- **N-E (test gaps):** reviewer mutant R1 (drop `cc0?$` anchor in `GLUED_CODE`) survived; R3 (attribution carve-out `==` to `startswith`) survived. Add `photoCC0` to `SIBLING_FORMS` and an Openverse case of the generated sentence followed by `" NC"`.
- **N-F (yield, unchanged code, separate task):** `policy_check` refuses every Flickr-imported Commons file (Artist link `flickr.com/people/...` hits `people`) and the SDC tracking category hits `copyright`; own-work records still admitted.
- **N-G (yield, P3):** random UUIDs in Openverse `id`, `thumbnail`, `detail_url`, `related_url` refuse 145/4000 = 3.6% (`reports/uuid-rate.txt`).

## Yield against primary sources (accessed 2026-10-09)
- CommonsMetadata `src/TemplateParser.php`: `$licenseData['Copyrighted'] = ( $licenseData['UsageTerms'] === 'Public domain' ) ? 'False' : 'True';` -> F-1 fix correct. `Template:Cc-by-sa-layout` emits `licensetpl_attr` only with a non-empty attribution parameter.
- openverse-attribution `license.py`, `license_name.py`; API `media.py`, `media_serializers.py`: `openverse_attribution()` matches exactly. Assumption: whether search results serialize from DB models or Elasticsearch hits (mismatch only refuses).
- Realistic own-work Commons records admitted for CC-BY-4.0, CC-BY-SA-4.0, CC0; realistic Openverse record admitted in 96.4% of UUID draws.

## Coverage
| Dimension | Result |
|---|---|
| Admission invariant | Holds for ASCII, entities, tags, comments, format/combining characters, Cyrillic/Greek; F-A open; N-A..N-C residuals |
| Own forms with Unicode separators | stay admitted |
| Yield | no whole source refused; N-F, N-G isolated |
| F-1, F-2, N-1, N-4 | fixed (F-2 except F-A) |
| Regression in changed lines | none (pacing, Retry-After, redirects, quarantine, staging, licence evidence untouched) |
| Mutants | R2 killed; R1, R3 survived (N-E) |
| Configuration audit, research table | complete and accurate |

## Commands
Delta tests (a5, a4, collector, a3, a3_followup) `-n 2` via test_slot.py on a copied tree: 1268 passed. Probes with `--hypothesis-profile=explore` (reports in `.tmp/review-claude-a5/reports/`). `ruff format --check`: `5 files already formatted`.

## not_run
Ruff check, flake8, mypy (no suspicion); author's other affected modules and mutants M1-M10; live calls and downloads; Unicode chart PDF; full suite, CI, Linux, GPU.

## Lessons learned (PM to append at acceptance)
Symptom: vocabulary covered only letter and number words, so non-letter licence signs escaped across a redesign. Prevention: when an invariant names licence-family signs, list Unicode licence and copyright symbols in the attack catalogue beside letter forms.

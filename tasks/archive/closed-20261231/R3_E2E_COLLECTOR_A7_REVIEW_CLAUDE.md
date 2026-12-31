> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a7 delta review (Claude Opus 5.5, opus-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `f8afddc` against `fca45d9`; frozen hashes match the task file (collector `4637572a…`, a5 test `f50f545e…`, a7 test `0d3346c4…`); CPython 3.12.10, UCD 15.0.0. Verdict: **PASS** (no P0-P2; F-B, N-1, N-2, N-3 fixed; 3/3 reviewer mutants killed).

## F-C (P3, reproduced, non-blocking): ornate Arabic parentheses escape the bracket rule
- `collect_references.py:521-524` (`OPENING`, `CLOSING`, `COPYRIGHT_SIGN`). Since Unicode 14, U+FD3E ORNATE LEFT PARENTHESIS is Pe and U+FD3F ORNATE RIGHT PARENTHESIS is Ps; the rule requires opening (Ps/Pi) then closing (Pe/Pf), so `﴾c﴿` never matches.
- Probe `.tmp/review-opus-a7/test_review_opus_a7_probe2.py`, `reports/probe2.json`: `"CC BY 4.0 " + U+FD3E + x + U+FD3F`, x in {c, C, U+2184, U+0254}, with and without spaces: admitted in Commons and Openverse on CC-BY-4.0 and CC0-1.0; expected refused like `(c)`.
- Same form and severity as a6 N-1 (copyright/copyleft letter in brackets), not an NC/ND sign or another allowlisted licence.
- Bug class: category assumed to give the side of the pair (false for these two and for RTL text). Siblings admitted (none a licence sign): `»c«`, `›c‹`, `)c(`, `⎛c⎞`, `(ȼ)`, `(¢)`. Siblings refused: super/subscript, small-form, fullwidth, flattened parentheses; Cyrillic с, small roman numeral c, Fraktur C, math bold c in parentheses; parentheses with RLM or CGJ.
- Minimal fix: one class on both sides, `[{Ps,Pe,Pi,Pf}]\s*[c-shapes]\s*[{Ps,Pe,Pi,Pf}]`; add `﴾c﴿` to `BRACKET_PAIRS`.

## Notes
- N-a: circled zeros U+1F10B, U+1F10C, U+24FF admitted (numbers are exempt by rule); the CC0 sign U+1F10D is refused. Optional to add.
- N-b: look-alike version digits `CC BY 2.0 ❹.0` (U+2779) and Arabic-Indic `٤.٠` admitted on CC-BY-2.0: existing a6 residual (digits other than U+13CE).
- N-c (wording): comment at `collect_references.py:134-138` overstates `test_confusable_map_matches_ucd_names` (`test_r3_e2e_a5.py:726-741`), which checks letters only via the Cherokee and Lisu name prefixes; Cyrillic, Greek, IPA keys only via the one-ASCII target.
- N-d: `SIGN_TABLE` process-wide cache bounded by Unicode (worst case ~1.1M entries, ~100 MB); observation.
- Refusing enclosed letters instead of mapping them first is sound (every non-number there already refuses); M7 protects the allowlist/blocks rule.
- Audit nit: `ENCLOSED_BLOCKS` given two literal classes.

## Checks
| Dimension | Result |
|---|---|
| Category invariant (`:314-339`, `:353`, classified before normalisation) | holds |
| Hunt outside classes (Sk 125 admitted, none a sign; circle/stroke letters; VS16; ZWJ; keycap; tags; math alphanumerics; non-overlay Mn; visible format chars; lone surrogate) | no licence sign admitted except F-C; invisible tags spelling "nc" is a recorded residual |
| F-B / N-1 / N-2 / N-3 | fixed (N-1 variant F-C; N-3 wording N-c); M14 (RM3 replay) killed |
| Regression and yield (`reports/probe-realistic.json`: Thai, Hebrew, Korean, Chinese, ʻokina, ×, ±, →, …, •, €, en dash, decomposed Vietnamese, tatweel, Tamil, Georgian, Ethiopic, quotes, Japanese brackets) | admitted in all three licences and both sources |
| Over-refusal (℃, ♀, ♂, ®, ㎡, ★, ↗, ✓) | per image, not a whole source; not P2. ®/™ already hit brand policy words. Add U+2640/U+2642 only if prompts include animal or insect subjects; do not allowlist square units (U+33C4 folds to "cc") |
| U+33C4 refused on CC0 | acceptable fail-closed over-refusal |
| Reviewer mutants RA1 (cache stores unchanged char), RA2 (overlay limited to stroke/solidus), RA3 (closing limited to Pe) | killed (376, 23, 5 failures) |
| Configuration audit, research evidence, tests, security/network/lifecycle | complete / present / adequate / clean |

## Commands
Through `test_slot.py` on a copy built from `src`, `scripts`, `tests`, `configs`, `pyproject.toml`: `test_r3_e2e_a7.py test_r3_e2e_a5.py -n 2` 851 passed; probe files 7 + 1 passed (replay doubles, not live).

## not_run
Ruff/mypy (author ran, no suspicion); explore profile (properties fix their own counts; whole-UCD sweeps replace it); author mutants (kill report sampled); other modules, full suite, CI, GPU; live Commons/Openverse calls; Unicode 16-18 data.

## Lesson
A Unicode category can disagree with a character's name and look (U+FD3E/FD3F Ps/Pe swap in Unicode 14); a paired-bracket rule should accept any bracket category on either side.

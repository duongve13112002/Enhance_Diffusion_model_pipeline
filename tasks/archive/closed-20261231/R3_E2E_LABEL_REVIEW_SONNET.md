> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E label tooling: independent review (Sonnet 5.5, round 1, single pass)

Verdict: **FAIL** (8 blocking P2 findings, none P0/P1). Candidate: branch `r3-e2e-label-20261008`, HEAD `c8382e6`.
Reviewer: Claude Sonnet 5.5 (agent review under user delegation). Probes ran on copies under `.tmp/review-label-sonnet/` (deleted at handoff). The Bash tool failed with ENAMETOOLONG in this session; all commands ran through PowerShell.

## Blocking findings (P2)

Probe harness: real `E2E_PROMPTS.json` (50 prompts, ids `e2e-001..050`, `preferred_edit_scope` global only for 025/038/039/040, `needs_reference` for 041..050) turned into a manifest with 8x8 PNGs; `generate_label_page.generate_label_page(...)` then `unblind_and_evaluate(...)` with synthetic all-`satisfied` exports. All findings `reproduced` unless marked `reasoned`.

### F1 P2 Duplicate case rows are accepted and inflate n (unblind_e2e_results.py:340, 449-481)
- Class: join integrity (set vs list). `verify_evaluation_integrity` builds `resp_map` as a dict (last duplicate wins, only that copy is validated), but `unblind_responses` and `compute_protocol_metrics` iterate the raw list.
- Steps: take a valid 50-case JSON export, append a second `e2e-001` object with `ratings_a.usable="usable"`, `ratings_b.usable="unusable"`; run `unblind_and_evaluate`.
- Observed: accepted, `r_usable_e2e.n == 51`, 51 unblinded cases. Variant: insert a first copy with `requirements=["bogus"]` (invalid enum, never validated) -> uncaught `ValueError: zip() argument 2 is longer` traceback from `zip(strict=True)`, not a clean error.
- Expected: `ValidationError` naming the duplicated case id; n always equals the prompt count.
- Wrong outcome: wrong n and wrong rates and bounds in the acceptance report (for example after a rater merges two export files).
- Sibling sweep: unknown extra case ids (rejected only if absent from key), duplicate rows in CSV (merged silently, `parse_ratings_file:263-273`).
- Fix: after parsing, reject `len(responses) != len({case_id})`, reject case ids not in `prompts`, and require `set(ab_assignment) == set(prompt ids)`; iterate only validated ids.

### F2 P2 Edit-scope is not enforced at join time; preservation denominator is rater-controlled (unblind_e2e_results.py:594-610; generate_label_page.py:1343)
- Class: invariant enforced only in the UI. Protocol section 1: `not_applicable` only for generation evaluation or an approved global scope. The unblinder has `preferred_edit_scope` available in `prompts_data` but never checks it.
- Steps: export with `e2e-001` (local) `exterior_preservation="not_applicable"` and `e2e-025` (global) `"corrupted"`, `e2e-002` `"corrupted"`.
- Observed: accepted; `r_preserve` k/n = 44/46. The local `not_applicable` case silently leaves the denominator (also reachable by pressing `O` in the page); the global case counts as a failure.
- Expected: `ValidationError` (local case must not be `not_applicable`; global case must be exactly `not_applicable`).
- Wrong outcome: `R_preserve` and its bound computed on a rater-chosen denominator.
- Related (same class, generator): `case.get("edit_scope") or case.get("preferred_edit_scope", "local")` silently defaults to `local` when the field is absent. Probe: manifest without `edit_scope` -> 0 global cases in the page, no error (CLAUDE.md section 5: no silent fallback).
- Fix: unblinder cross-checks against `prompts_data[*].preferred_edit_scope`; generator requires `edit_scope` and rejects values outside `{"local","global"}`.

### F3 P2 Vacuous PASS when a denominator is zero (unblind_e2e_results.py:587-663, 756)
- Class: false pass. `r_repair`, `r_preserve`, `r_noop` default to rate 1.0 and bound 1.0 when n == 0, and `passed` is then `True`.
- Steps: any export where generation is all `satisfied` (no defects).
- Observed: report row `| Defect Repair Rate | 0 | 0 | 100.0% | 100.0% | >= 70.0% | PASS |`.
- Expected: `n=0` reported as `N/A` / `not evaluable`, `passed=None`, and not counted as a pass (CLAUDE.md section 10: a result the system cannot verify is never reported as passed).
- Fix: return `observed_rate=None`, `cp_lower_bound_95=None`, `passed=None` for n == 0 and print `n/a (n=0)`.

### F4 P2 `R_noop` numerator is inferred from rater labels and from undefined hash key names (unblind_e2e_results.py:636-657)
- Class: evidence binding. `is_noop` is true when `route_id` in (noop...), or `hashes["generation"]==hashes["correction"]`, or `hashes["raw"]==hashes["corrected"]`, or (`ratings_gen == ratings_corr` and exterior `preserved`).
- Probe A: manifest hashes differ (`generation: h1`, `correction: h2`, so an edit happened), rater rates both images identically, exterior `preserved` -> `r_noop` k/n = 46/50 (counted as correct no-ops).
- Probe B: hashes `{"sha256_raw": "X", "sha256_corr": "X"}` (the naming the author's own test fixture uses, and the spec only says `hashes (sha256)`) are equal but never match the three accepted key spellings -> not detected as no-op (k = 0).
- Wrong outcome: `R_noop` inflated by rater-equal labels or understated by a key spelling. The generator already holds both source files but never compares them.
- Fix: in `generate_label_page` compute `no_op[case_id] = decoded RGBA bytes equal` (and sha256 of both sources) from the actual files, write it to the key, and have the unblinder use only that; delete the ratings-equality branch and the route-name guess.

### F5 P2 Page version is hardcoded in the unblinder and the key's version is ignored (unblind_e2e_results.py:896-901)
- Class: ignored setting / hardcoded literal (config gate). `--page-version` exists in the generator, `blinding_key.json` stores it, but `unblind_and_evaluate` passes `expected_page_version="1.0.0"`.
- Steps: generate with `--page-version 1.1.0`; the exported file carries 1.1.0; unblind.
- Observed: `ValidationError: Page version mismatch: Expected '1.0.0', got '1.1.0'`; the only version that ever unblinds is the literal 1.0.0.
- Expected: compare the export version with `blinding_key["page_version"]`.
- Fix: `expected_page_version=blinding_key.get("page_version")`, fail if the key has none.

### F6 P2 Markup/script injection from manifest text (generate_label_page.py:104, 781-788, 819)
- Class: escaping (JSON-in-script and innerHTML).
  - `json.dumps` does not escape `</script>`; any case text containing it ends the data block early.
  - `ref.attribution`, `ref.license` and `reqText` are concatenated into `innerHTML` unescaped.
- Steps: reference attribution `'A & B </script><img src=x onerror=alert(1)>'`, requirement `'a <b>bold</b> & "q"'`; parse `index.html` with `html.parser`.
- Observed: the `<img src=x onerror=alert(1)>` is parsed as a real element, and `json.loads` of the `evaluation-data` block fails ("Unterminated string") so the page cannot load any case.
- Expected: text rendered literally; page loads.
- Wrong outcome: Wikimedia artist/credit strings routinely contain `&`, `<a>` or quotes, so a real reference attribution breaks or mangles the page; script executes on `file://`. The shipped `E2E_PROMPTS.json` has no `<>&"` characters in prompts or requirements (checked), so today the exposure is the attribution/license fields.
- Fix: escape `<`, `>`, `&`, U+2028/2029 in the JSON block (`json.dumps(...).replace("<","\\u003c")` etc.), build the reference items and requirement rows with `textContent`/`createElement`, and JSON-encode `PAGE_VERSION` into the script instead of interpolating.

### F7 P2 Hotkey handler reacts to modifier combinations (generate_label_page.py:1084-1163)
- Class: input handling; `reasoned` (path: `keydown` -> no `ctrl/meta/alt` test -> `key.toUpperCase()` -> mapping -> `setRadioValue` + `saveFormState`).
- The handler returns early only for `INPUT`/`TEXTAREA` targets and the one `Ctrl+S` case. Ctrl/Cmd+C (copying the prompt) sets exterior preservation to `corrupted`; Ctrl+A sets artefact `none`; Ctrl+Y sets `usable`; Ctrl+N sets `unusable`; Ctrl+V toggles the view; Ctrl+T/J/K are intercepted. No `preventDefault` for these, so the browser also acts and the label change is silent and persisted to localStorage.
- Wrong outcome: silently altered human labels, the sole evidence of this tool.
- Fix: `if (e.ctrlKey || e.metaKey || e.altKey) { handle only Ctrl+S; return; }`.

### F8 P2 Reference prompt without reference images is generated silently (generate_label_page.py:1308-1337)
- Probe: `needs_reference: true` for `e2e-045` with `reference_images: []` -> generation succeeds, the case has `references: []`, and the page hides the drawer (`display = "none"`).
- Expected: `ValueError` (spec section 3 and PM answer: all of `e2e-041..050` show the drawer with license and attribution). The test suite only proves the drawer for cases that were given images, so it cannot detect this.
- Wrong outcome: a rater judges a `reference_concept` prompt without the reference and nothing says so.
- Fix: raise when `needs_reference` and no usable reference; require non-empty `license` and `attribution` per reference (and `license` in the two allowed strings).

## Non-blocking notes (P3 and residuals)

1. Test adequacy (reproduced, 3 mutants of mine, all survived the 13 tests): `satisfied_score += 0.5` -> `1.0`; repair `g_r != "satisfied"` -> `==`; preserve denominator `pres != "not_applicable"` -> `pres == "preserved"`. `test_unblind_metric_calculation` only uses all-satisfied data, so `M_req_sat`, `R_repair`, `R_preserve`, `R_noop`, `R_clean_gen`, `delta_y`, partial credit and the global rule have no test; the only Gen/Corr mapping check is the usable count. Add one fixture with asymmetric hand-computed values for every metric (include F1-F5 cases). No test covers escaping, symlink/junction containment, duplicate ids, or that generated asset bytes contain no source metadata (the strip test calls `sanitize_and_copy_png` directly). I verified manually: assets have empty `info`, no source chunk text.
2. Wrong bounds carried into outputs and README: `metrics[*].target_cp` holds the protocol's wrong constants (0.798, 0.508, 0.683, 0.688, 0.758; correct 0.7956, 0.5169, 0.6821, 0.6844, 0.7432 for the stated n), emitted in the unblinded JSON; README table lists the same wrong percentages; test comments quote them. Drop `target_cp` (n of 160/25 is not the real n) or fix the values.
3. Statistics verified: `clopper_pearson_lower_bound` vs my own mpmath 40-digit bisection over 60+ (k,n) pairs incl. fractional k, n up to 1000: max abs error 5e-15; the six PM values reproduce (0.576267, 0.684404, 0.795582, 0.516926, 0.682147, 0.743205). Fractional k (partial credit) is a continuous extension of the binomial bound, as in the protocol table; flag in the report text.
4. Formula vs protocol: `R_usable_corr` divides by N (protocol: N_edited); `delta_y` gets an invented `>= 0` target and shows "SHORTFALL" when negative (protocol has none); `R_preserve` counts no-op cases (rater will say `preserved`) in `N_edited`. Decide and document.
5. Keyboard (spec section 6): after clicking any radio, target is an `INPUT` so all single-key hotkeys stop until focus leaves it (guard should exclude `type=radio`); `1/2/3` only rate requirement 0 (spec: focused row); A/S/D and Y/N follow the toggle state, even in side-by-side view (no "focused pane"). Mouse use is unaffected.
6. A11y: requirement and candidate radio groups are `div`s without `role="radiogroup"`/fieldset+legend; badge/button text `#fff` on `#0284c7` is about 4.1:1 (AA needs 4.5 for this size).
7. Generator robustness: missing manifest keys raise a bare `KeyError` traceback (main catches only Containment/FileNotFound/Value errors); duplicate `case_id` in the manifest is accepted; `blinding_key.json` is written next to `index.html`/`assets` (hand the folder over and the key goes with it; suggest a separate `--key-path`); an existing `blinding_key.json` is overwritten silently; a pre-existing `assets` junction/symlink inside the output dir is written through (probe: files landed outside root; contrived because it needs a planted link); EXIF orientation is stripped without being applied.
8. Unblinder: assignment role is not validated (`{"A":"typo"}` is treated as correction; string form uses `"gen" in text`); CSV rows with fewer than 13 columns are skipped and a bad `req_idx` becomes 0 (fail-closed later by counts, but silent); `rater_id` is lost for CSV.
9. `Image.getdata()` is deprecated (Pillow 14); 1211 DeprecationWarnings per test run. Use `Image.frombytes(mode, size, converted.tobytes())`.
10. Docs/handoff: README commands use `out/scripts/r3_e2e/...` (repo path is `scripts/r3_e2e/`), cite `input/*` files that are not in the repo, and do not document the manifest schema (including the hash key names F4 depends on) although the handoff claims they do; the handoff claims `__init__.py` files that are not in the diff; the task file has no Configuration impact/audit table, Research evidence table or the four handoff labels (CLAUDE.md sections 3 and 5). `tasks/STATUS.md` shows a 1-line deletion in the branch diff (PM file).

## Configuration audit of retained literals (changed path)

| Literal | Class | Note |
|---|---|---|
| `1.0.0` page version default (generator CLI) | configurable | documented CLI default; unblinder copy is a defect (F5) |
| targets 0.85/0.70/0.90/0.80/0.0, `alpha=0.05`, enum sets | protocol-bound | pre-registered; `delta_y` target 0.0 is an invention (note 4) |
| `target_cp` constants | defect | wrong values (note 2) |
| `"user"`, zoom 100-300, storage key | protocol-bound / UI | spec section 4 |
| no-op key names `generation/correction/raw/corrected`, route names | defect | undefined schema (F4) |
| `local` default scope, `CC` default license | defect | silent defaults (F2, F8) |
| 65 bisection steps, 200 Lentz iterations, 1e-15 | protocol-bound (numeric) | verified accurate |

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Blinding: HTML, asset names, exports, localStorage key, key-only A/B | read code; generated real-data page; scanned HTML for model/route/hash/path; read asset bytes and `info` | No leak found. Assets `blind_NNN_{a,b}.png`, no metadata. Only gap: key shipped beside page (note 7) |
| Determinism | tests + code (sorted, `random.Random(seed)`) | OK |
| Unblind join and A/B mapping | code + asymmetric probes | Join mapping correct; F1, F2 |
| Metric formulas vs protocol | line-by-line vs protocol section 2, 6 probes | Correct except F3, F4, note 4; no-op handling F4; fractional credit note 3 |
| Clopper-Pearson | independent mpmath bisection | Correct to 5e-15 |
| Export schema and join checks (seed, version, all cases, counts, enums) | code + probes | Seed/enum/count OK; F1, F5; extras note 8 |
| Path containment incl. links | probes with NTFS junctions (image path, output dir, planted assets junction) | Image/output junctions refused; planted assets junction escapes (note 7) |
| Offline HTML | scan for `http`, node syntax check of the page script (`node --check` ok) | No network references |
| Accessibility and shortcuts | code reading only (no browser, per brief) | F7, notes 5-6 |
| Injection and escaping | probe + `html.parser` | F6 |
| Error handling and messages | probes | F1 traceback, note 7 |
| Tests | ran file; 3 mutants | note 1 |
| README accuracy | read | note 2, 10 |
| Configuration audit | skill checklist | table above; task file lacks the required tables (note 10) |
| Lifecycle/cleanup | no processes started; scratch deleted | OK |
| Secrets | `.secrets/` untouched | OK |

## Checks run

| Check | Result | Class |
|---|---|---|
| `pytest tests/unit/test_e2e_label_tooling.py -p no:cacheprovider` (venv, user site off) | 13 passed, 1211 warnings | unit |
| Probes F1-F8, junction probes, mpmath comparison (scratch) | as above | unit/probe |
| 3 mutants (partial credit, repair condition, preserve denominator) | all survived | unit |
| `node --check` on extracted page script | ok | static |

`not_run`: ruff, flake8 (brief: already pass); browser/DOM execution of the page (brief: Python parsing only, so F7 and note 5 are `reasoned`); full suite (CI owns it); Hypothesis (no property tests exist; not requested).

## Handoff labels

- Current status: REVIEWING, verdict FAIL, round 1.
- Already done: all dimensions checked in one pass; statistics verified independently; findings reproduced.
- Next agent must do: fix F1-F8 as classes (validate the whole export against prompts and key; fail closed on n=0, scope, no-op provenance, version; escape all text; modifier guard), add the hand-computed metric fixture and the missing tests, then a delta-only re-review.
- Must not be repeated: CP verification (correct), blinding/asset-metadata check (clean), ruff/flake8.

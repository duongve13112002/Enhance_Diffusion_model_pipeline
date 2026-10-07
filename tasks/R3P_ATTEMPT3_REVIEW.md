# R3-P attempt 3: independent review

- **Reviewer:** Opus 5.5 (`opus-qa-high`) on Claude Code. This is agent review under user delegation, not human review. Claude-only mode, so there is no cross-family reviewer.
- **Scope:** delta `c78bebb..409492c` on `r3-bounded-drift-20261006`, the label package in the main checkout's `.tmp/r3p-labels/`, and the displacement reports in `<worktree>/.tmp/calibration/`.
- **Verdict: RETURN.** One P2 is reproduced: the contact sheet carries labels across packages and binds them to the wrong bytes. The fix is narrow. Everything else passes. The P3s are wording, audit and test-gap items that the PM can fix at integration.

## Findings

| ID | Sev | Class | Location | Status |
|---|---|---|---|---|
| F1 | P2 | Identity binding: browser label state is keyed by display id, not content | `src/image_correction/bounded_drift_realdata.py:918-931`, `:995-1000` (id assigned at `:800`) | reproduced |
| F2 | P3 | Claim arithmetic | `docs/note/N057-bounded-drift-calibration.md:290`, `tasks/R3_BOUNDED_DRIFT_TASK.md:863` | reproduced |
| F3 | P3 | Configuration audit: unclassified literals | `bounded_drift_realdata.py:918`, `:967`, `:1004`, and the `_PAGE` CSS | reasoned |
| F4 | P3 | Test gap: the `</` escape is untested | `bounded_drift_realdata.py:850`; `tests/unit/test_bounded_drift_realdata.py:388-398` | reproduced (mutant) |

### F1 (P2): labels carry over between packages and are exported against other images

- **Root cause.** The page stores labels under the fixed `localStorage` key `preservation-labels-v1`, and inside it by `item_id` only (`group-NN`). Ids are positional: the group name plus a rank by case and row. The export copies the saved label into the row of whatever item now has that id, together with the new item's digests. The export carries no package identity.
- **Reproduction.**
  1. Build two pages with `contact_sheet_html`, each with one `LabelItem` `flux_native-01`. The first has `output_sha256` `111…`; the second has `222…` and `split=unassigned`, standing in for the planned test split.
  2. Serve both on one loopback origin (`python -m http.server 8799 --bind 127.0.0.1`).
  3. On page 1, click `good`.
  4. Open page 2.
- **Observed.** Page 2 shows "1 / 1 labelled" with `good` already selected. Its export is `flux_native-01,…,2222…,…,no,unassigned,good,`.
- **Expected.** Page 2 opens unlabelled. A label applies only to the bytes it was given for, as pre-registration step 1 requires.
- **Why it matters.** Pre-registration step 2 has the test split built and labelled with this same tool, using the same group names, so the item ids collide.
  - Opened in the same browser, the calibration labels pre-fill the one-shot test labels. The export then binds them to the test digests, so the PM cannot detect it.
  - Rebuilding the calibration package (another `--run` or `--max-per-group`, or a different group order) re-numbers items in the same way.
  - The current 36-item session is affected only if the user's browser already holds that key.
  - The browser pane renders `file://` as `data:`, so the file-origin case was not reproduced here. In Chromium all `file://` pages share one storage origin, which is the user's expected path (the author's not_run item).
- **Sibling sweep.**
  - Cross-package id collision: reproduced.
  - Re-numbering after a rebuild: reasoned from the sort at `:774-777` and the id at `:800`.
  - Notes: same key and same defect.
  - No package id in the export: confirmed in the code at `:995-1000`.
  - The CSV and manifest bindings themselves are correct: all 36 rows were re-hashed, and the CSV and manifest agree.
- **Minimal fix.**
  - Pass the package identity (for example `labels_csv_sha256`) into `contact_sheet_html` and put it in the storage key.
  - Store each item's `output_sha256` with its label, and ignore a saved entry whose digest differs.
  - Add a package-digest column to the export.
  - Add a test that two packages with colliding ids use different keys and that a stale digest is ignored.
  - Rebuild the package before the user starts labelling.

### F2 (P3): "10-40 times FLUX's at most 0.026" is arithmetically wrong

The far-field over-16 fraction after translation removal is:
- **Qwen:** 0.038 (C01), 0.039 (C12), 0.111 (C10) and 0.171 (C07);
- **FLUX, the same cases:** 0.0043, 0.0043, 0.0068 and 0.0083 (`displacement-a3.json`).

The per-case ratio is 9-21 times. Against the stated maximum of 0.026 it is 1.5-6.6 times.

The conclusion still holds, and my probe makes it stronger. A full affine registration, which also removes the fitted scale with a separable Lanczos-4 resampler, leaves 0.033 (C01), 0.034 (C12), 0.103 (C10) and 0.172 (C07). Warping the source alone by the fitted affine, then correcting translation only, leaves 0.002-0.019. The residual is therefore regeneration, not the uncorrected scale.

**Fix (PM wording):** "9-21 times FLUX's on the same cases (0.004-0.008)".

### F3 (P3): literals in the changed path are missing from the classification

The following are not in the retained-literal list:
- the flicker period of 600 ms;
- the storage key `preservation-labels-v1`;
- the export name `labels-filled.csv`;
- the `_PAGE` CSS sizes and colours.

All are offline-viewer presentation and protocol values with no runtime effect. Under CLAUDE.md section 5 they still need a class (suggested: protocol-bound for the key and the filename, configurable-not-exposed or presentation for the period and the CSS). This is a PM fix at integration. After F1, the key becomes package-derived.

### F4 (P3): the escape of `</` in the embedded JSON is untested

Reviewer mutant R1 removed `.replace("</", "<\\/")`, and `test_contact_sheet_links_images_relatively_and_escapes_its_data` still passed, because no fixture string contains `</`. The code is correct.

**Fix:** a fixture route or row containing `</script>`, asserting that one `</script>` remains and that the JSON round-trips.

## Non-blocking notes

1. **The evidence at condition scale 0.5 is weak.**
   - The two 2048² rows fit only with `--min-peak 0.05`: 20 of 169 tiles, with median peaks 0.063-0.067, below the tool's own 0.1 default.
   - The images-edit row has `scale_x` 1.002 (edge 2.06 px), so N057:278's "about 1.000" understates it.
   - The causal claim is already labelled a hypothesis; the wording should say "low-confidence tiles".
2. **The author left `<worktree>/.tmp/hypothesis/`** (31 files, 41 KB, created 07:44). It is a decision 109 cleanup item.
3. **`--project-root` accepts any existing directory**, and outputs go to `<that>/.tmp`. This is the same pattern as `scripts/bounded_drift_calibration.py`, so it is not a new regression.
4. **`label-package` writes three files in sequence.** A failure midway leaves a partial package, and create-only then blocks a rerun until it is cleaned up.
5. **The manifest names `held-out-3.json`**, which holds per-item `outcome`, `violations` and the PM `label`s. The package itself leaks no verdict: there are no metric words in the CSV or manifest, and every item carries the same `held_out_3_seen` flag. Keep that report away from the user until the labels are in.
6. **`pyproject.toml` reads `requirements.txt`**, so `pip install -e .` now declares `numpy==2.5.3`. This is consistent with both Windows CUDA locks and the CI path. The `docs/dependencies-and-environments.md` NumPy paragraph is due at acceptance.
7. **Spreadsheet formula injection.** A note starting with `=` would act as a formula if the CSV is opened in Excel. The risk is low; quote or prefix on ingestion.

## Coverage

| Dimension | Checked | How | Result |
|---|---|---|---|
| Research evidence | yes | read the table; checked the pinned diffusers `calculate_dimensions`, the condition resize (`resize` and `preprocess`, Lanczos default), `vae_scale_factor` 16, and the adapter kwargs `qwen21_editor.py:469-486`; WP8 profile sha256 `e9108d3b…`, lines 491 and 529 | present and accurate |
| Phase correlation and sign | yes | traced `second*conj(first)` → peak at +d, matching `moved(x)=ref(x-d)`; the upsampled DFT kernels; `_signed` wrap; the Fourier-shift sign in `registration_residual` | correct |
| Robust fit | yes | code trace; author tests and mutants M2/M3 | correct |
| Half-token refutation, VAE and runtime arguments | yes | recomputed -24/13 px (1248x832) and -8 px (1024²); the x-dominance holds on portrait and landscape rows | sound |
| "Registration does not rescue" | yes | own affine probe on the stored Qwen C01/C07/C10/C12 and FLUX C01/C10 raws, with a geometry-only control | conclusion holds; ratio wording is F2 |
| Label package integrity | yes | probe: CSV sha matches the manifest; 36/36 rows re-hashed (0 mismatches); CSV and manifest agree; labels and notes empty; all `split=calibration` and `seen=yes`; held-out sha `83afc4e7…` matches; 24 direct keys plus 12 by identity dedupe | pass, except F1 |
| Blindness | yes | searched the CSV, manifest and HTML for verdict, metric or threshold words; read the page meta text | no leak; note 5 |
| Pre-registration | yes | read steps 1-7: no reuse of calibration items in the test split, labels before metrics, one evaluation, no retune | present; the 7/10 bar is pending PM and user, as stated |
| Path containment and writes | yes | `_path` uses `resolve_project_path` with `runs`/`.tmp` allowlists; outputs create-only; `_relative` refuses outside paths | pass; notes 3-4 |
| Dependency manifests and CI chain | yes | `cpu-ci.yml` installs sam3-cpu-ci (torch only), then dev (`-r requirements.txt` gives numpy 2.5.3), then the editor (no numpy pin); every NumPy pin is 2.5.3; `.venv` numpy 2.5.3 | pass |
| `requirements.lock` is historical | yes | lock header ("Regenerate from requirements-dev.txt") and `docs/dependencies-and-environments.md:29,60` | claim supported |
| Tests | yes | `pytest -n 2` on the two delta files: 35 passed; Hypothesis `explore` on both properties: 2 passed | pass; F4 gap |
| Mutants (own, at most 3) | yes | R1 `</` escape removed: survived (F4). R2 wrap margin 0: killed. R3 `round`→`floor` in `_calculate_dimensions`: killed | 2/3 killed |
| Configuration audit | yes | rows against the CLI flags and the classification list | complete for the CLI flags; F3 for the page literals |
| Security and secrets | yes | no `.secrets` access; JSON-in-script escaping; relative links only | pass |
| Lifecycle | yes | my loopback server (8799) stopped; no listener on 8765 or 8799; browser tabs closed; localStorage cleared | clean |
| Docs | yes | N057 attempt-3 section and the index row | F2 wording; note 1 |

**Environment.**
- Interpreter: `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`.
- Import origin: `<worktree>/src/image_correction`. Each mutant tree's origin was asserted separately.
- Scratch: `<worktree>/.tmp/r3p-review` (about 21 MB, no reparse points) was deleted. No GPU, network or install was used.

## Handoff

- **Current status:** REVIEWING → RETURN on F1 (P2). F2-F4 are P3s for the PM at integration.
- **What was already done:**
  - The package hashes match the task file (`labels.csv` `f4160565…`, `index.html` `6e2dd946…`, `manifest.json` `1527b931…`), as do the displacement reports (`ce78d7b0…`, `299a1d86…`).
  - The delta tests pass, and both Hypothesis properties pass under `explore`.
  - The NumPy chain and the lock claim are verified.
  - The displacement conclusion is confirmed with an affine control.
- **What the next agent must do:**
  1. Fix F1: a package-scoped storage key and a per-item digest check, plus the test.
  2. Optionally add the F4 test.
  3. Rebuild `.tmp/r3p-labels` (create-only, so the PM removes the old copy first) before the user labels.
  4. The PM fixes the F2 and note-1 wording, and the F3 classification.
  5. Remove `.tmp/hypothesis`.
- **What must not be repeated:** the displacement diagnosis, the affine probe (its numbers are above), the package digest re-verification, the CI-chain check, and reviewer mutants R2 and R3.

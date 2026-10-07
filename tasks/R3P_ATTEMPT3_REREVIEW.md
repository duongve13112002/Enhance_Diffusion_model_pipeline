# R3-P attempt 3: delta re-review of the PM fix after review 3

- **Reviewer:** Opus 5.5 (`opus-qa-high`) on Claude Code. This is an agent review under user delegation, not a human review. The PM wrote the fix; I did not.
- **Scope:** the delta `409492c..cd07505` on `r3-bounded-drift-20261006`, and the rebuilt package in the main checkout's `.tmp/r3p-labels/`. Under CLAUDE.md section 13, rule 5, I checked only the delta.
- **Verdict: ACCEPT WITH RESIDUALS.** F1 is fixed as a class. F2, F3 and F4 are fixed. No P0-P2 regression was found. The residuals below are P3 or non-blocking notes.

## Finding status

| ID | Review 3 severity | Status | Evidence |
|---|---|---|---|
| F1 | P2 | **fixed** (reproduced) | Package-scoped key, digest binding on load and on export, a `package_id` column, refusal of an invalid id, and the CSV digest passed by the script. Probes in node and in a real browser are listed below. |
| F2 | P3 | fixed | The ratios recompute to 8.8, 9.1, 16.3 and 20.6, which matches "about 9-21 times". The FLUX range is 0.004-0.008, and the affine numbers 0.033-0.172 match review 3. No "10-40" wording is left (`git grep`). The FLUX "at most 0.026" at task line 848 is FLUX's own statistic, which is correct. |
| F3 | P3 | fixed, with one residual (R1) | The label-page literals are classified in the task file's protocol-bound list. |
| F4 | P3 | fixed | The test now passes a hostile `case="</script><b>x</b>"`. It asserts that the page has one `</script>` and that the JSON round-trips. |

## F1 class check

**Package files.**
- `labels.csv` is `f416056545e3a7c68e00fbe68ca200ff1c666c7ce206de35cbb2624c60adf1a5` and `manifest.json` is `1527b9313e6dfa18623f3e4a5c4cf4c13fd68ef9ca90dd2f0d4fd7addeb7f582`. Both are byte-identical to the hashes in review 3.
- `index.html` is `af431ab35f8b55925dbf07fe622f18d0a73e838646bb22f4de969334ed0c6615`. It contains `const PACKAGE = "f4160565…"`, which equals the manifest's `labels_csv_sha256`, and it has no `preservation-labels-v1`.

**Reproducibility.**
- I re-ran the recorded `label-package` command with the `cd07505` code, writing to a scratch directory.
- The CSV and the manifest came out with the same hashes.
- The page is identical to the served `index.html` once the scratch directory's deeper relative image links are normalised (68525 characters each). The served page is therefore exactly what the reviewed code emits.

**The PM probe** (`node label_page_probe.js .tmp/r3p-labels/index.html`):
- `a_count` and `a_reopen` are 1/36.
- `b_count` is 0/36 for another package.
- `c_count` is 0/36 when a digest changes, and that item exports unlabelled.
- The export header ends in `package_id`.

**My edge-case probe** (node, a DOM double and one shared `localStorage`) ran on the served page:

| Case | Result |
|---|---|
| Stored value `null`, `"x"`, `5`, `true` or invalid JSON | 0/36, no exception |
| Stored value is an array (`[]`) | typeof `object` passes the guard. A click shows 1/36, but the stored value stays `[]`, so the label is lost on reopen. No label is misattributed: the failure is closed. Note N1. |
| Entry `null`, a string, an array, no `output_sha256`, an empty `output_sha256`, or another digest | 0/36, and the label and note export empty |
| Entry with the item's own digest | 1/36, and the label and note export |
| Item whose `output_sha256` is `""` against an entry with no digest | 0/36 (`undefined !== ""`) |
| Item whose `output_sha256` is `""` against an entry with `""` | 1/36. Not reachable: every `output_sha256` comes from `_read_verified` digests, and the package id binds them (`:788-791`). |
| Stale `preservation-labels-v1` key | not read (0/36). It is left in storage, unused. |
| Note kept but label empty, with a mismatched digest | the note is not shown and exports empty. The stale entry stays in storage until the next `persist()`, and is dropped again on every load. |
| One item listed twice in one page, with different output digests | A click on the first listing exports `good` against the **second** listing's digest, and the first row empty. This is not reachable through the script; see note N2. |
| Round trip: label, a note with quotes and a comma, reopen, export | the label and the quoted note survive, and the row ends in the package id |

**Real browser** (the Browser pane over a loopback `http.server` on port 8813, serving copies of the served page; one origin):
- Page A (the real package): `good` and a note on `sdxl_composite-01`.
  - The storage key is `preservation-labels-v2:f4160565…`, and the entry stores `output_sha256` `dc72068e…`.
  - The export row ends `calibration,good,note A,f4160565…`, with 37 lines.
- Page B (the same items, package id `b…b`): 0/36, no button on, empty note.
- Page C (the same package, the first item's digest changed): 0/36, an empty note, and the export row ends `calibration,,,f4160565…`.
- Page A reopened: 1/36.
- Storage was cleared, the tab closed and the server stopped. There is no listener on 8813.

**Mutants** (my own, 3, each in a copied tree with its import origin asserted, focused `-k "contact_sheet or saved_labels or label_package"`, 2 workers):

| ID | Mutation | Result |
|---|---|---|
| M1 | Remove the `if (saved === null \|\| typeof saved !== "object") saved = {};` guard | **survived**, 8 passed. Behaviour: stored `null` makes the script throw at `saved[item.item_id]`, so the page is blank. The failure is closed but untested. Residual R2. |
| M2 | Script passes `sha256(b"")` instead of the CSV digest | killed (`test_cli_label_package_writes_three_bound_files_once`, PACKAGE assert) |
| M3 | Accept upper-case hex in the `package_id` check | killed (`test_saved_labels_are_bound_to_the_package_and_the_output_bytes`, `"A"*64` refusal) |

**Remaining paths to the wrong bytes or the wrong package.** I found none that the CLI can reach.
- One package id means one `labels.csv`, and so one set of per-item digests.
- Group names are unique (`:757-758`) and hyphen-free (`:653`), so ids of the form `group-NN` are unique within a package.
- The binding still holds on the export side once rows reach ingestion. That depends on the future ingestion step; see note N3.

## Residuals (non-blocking)

- **R1 (P3, audit wording).** The new `package_id` format literals at `src/image_correction/bounded_drift_realdata.py:842` (length 64, lower-case hex alphabet) are not named in the retained-literal list. They are protocol-bound: they are the sha256 hex format. The PM can add them at integration. The review-3 suggestion to call the 600 ms flicker "presentation" was folded into protocol-bound with a reason. That is acceptable, because the six-class rule allows nothing else.
- **R2 (P3, test gap).** `tests/unit/test_bounded_drift_realdata.py:409-430` pins the page's script by exact text. It does not exercise behaviour, and M1 survives. The behavioural evidence (the PM's node probe and mine) is not tracked. A minimal fix is to assert the guard line's text as well, or to add a node-based behaviour test that is skipped when `node` is absent.

## Non-blocking notes

- **N1.** An array under the v2 key passes the `typeof` guard, and its labels are then not persisted (`:933`). This page never writes an array, so only a foreign writer of that exact key can cause it. The fix is `Array.isArray(saved) ||` in the guard.
- **N2.** `contact_sheet_html` does not itself refuse duplicate `item_id`s. If it ever received them, both listings would share one state object, and the label would be exported against the last listing's digest (`:946-950`, `:1017-1022`). Its only caller goes through `build_label_items`, which guarantees unique ids, so nothing reachable goes wrong today. Hardening: raise `CalibrationError` on a duplicate id in `contact_sheet_html`.
- **N3.** The ingestion of `labels-filled.csv` is not built yet. It must check three things:
  - `package_id` equals the manifest's `labels_csv_sha256`;
  - every non-label column equals the matching `labels.csv` row;
  - no item id is repeated.

  Without these checks, a hand-edited or mixed export could still bind labels to the wrong items. The page cannot hash the image files under `file://`, so ingestion should also re-verify the on-disk digests.
- **N4.** `.replace("__PACKAGE__", …)` runs after `__DATA__` is substituted (`:864-868`). A run row whose case segment contains `__PACKAGE__` would therefore break the script's syntax. The page would fail closed as a blank page. `__COLUMNS__` already had this ordering before the delta. Substituting the data last would avoid it.

## Coverage

| Dimension | Checked | How | Result |
|---|---|---|---|
| F1 storage key | yes | read `:929-930`; served page; browser key listing | fixed |
| F1 digest binding on load | yes | read `:931-938`, `:948-950`; node edge probe (13 cases); browser page C | fixed; N1 |
| F1 digest binding on export | yes | read `:1014-1024`; node and browser exports | fixed; N2 (unreachable) |
| F1 `package_id` column | yes | export header and rows (node and browser) | fixed |
| F1 invalid-id refusal | yes | read `:842-843`; tests; mutant M3 | fixed |
| Script passes the CSV digest | yes | read `scripts/bounded_drift_realdata.py:280-290`; mutant M2; regeneration | fixed |
| Package hashes and reproducibility | yes | `Get-FileHash` on all three files; regeneration with `cd07505` | match |
| F2 wording | yes | recomputed ratios; `git grep` for stale wording | fixed |
| F3 literals | yes | task file `:996` | fixed; R1 |
| F4 test | yes | read the test; one `</script>` in the served page | fixed |
| Regression in changed lines | yes | full delta read; sentinel order; CSV quoting of notes in a real browser | none blocking; N4 |
| Delta tests | yes | `pytest tests/unit/test_bounded_drift_realdata.py -n 2`: 33 passed | pass |
| Configuration audit | yes | `package_id` is derived, not user configuration; no new CLI flags | complete except R1 |
| Security and secrets | yes | no `.secrets` access; the id is hex-validated before it goes into the script | pass |
| Lifecycle and cleanup | yes | server stopped (0 listeners); tab closed; storage cleared; scratch deleted | clean |

**Environment.**
- Interpreter: the canonical `.venv`, read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` set to the worktree `src`.
- Import origin: `<worktree>/src/image_correction/__init__.py`. Each mutant's origin was asserted in its copy.
- Scratch: `<worktree>/.tmp/r3p-rereview` (27.7 MB, no reparse points) was deleted. My test run recreated `<worktree>/.tmp/hypothesis` (24 files, 40 KB), and I deleted it too.
- No GPU, no network beyond loopback, no install, no commit.
- Files not modified: `.tmp/r3p-labels` and every tracked file.

## Handoff

- **Current status:** REVIEWING → ACCEPT WITH RESIDUALS. R3-P attempt 3 with the PM fix can go to integration.
- **What was already done:**
  - F1-F4 were verified.
  - The package hashes were confirmed and the page was shown to be reproducible.
  - Node and real-browser probes passed.
  - Mutants: M2 and M3 were killed, and M1 survived (R2).
- **What the next agent must do:**
  1. The PM classifies the `package_id` format literals (R1) at integration.
  2. Optionally assert the guard line or add a node behaviour test (R2), and harden N1 and N2.
  3. Build the ingestion checks in N3 before any labels are scored.
  4. Keep the user's labels in the `f4160565…` package.
- **What must not be repeated:** review 3's displacement and affine probes; the package re-hash; these edge probes and mutants M1-M3 (record them as `not_run`, superseded, unless the page script changes again).

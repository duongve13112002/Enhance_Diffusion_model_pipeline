> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COLLECTOR-YIELD a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `d880ab8` against its parent. Verdict: **FAIL** (one P2). Licence admission, rendition binding and purge held under probes.

## Blocking finding
| ID | Sev | Where | Finding | Evidence | Minimal fix |
|---|---|---|---|---|---|
| F-1 | P2 | `scripts/r3_e2e/collect_references.py:1258-1262` (loop over non-rights `extmetadata` calling `refuse_foreign_claims`), `rejection_evidence` `:1834-1881`; sibling: title scan in `Candidate.validate_identity` `:812-816` | A residual-token rejection records the site and matched word but not the field or text that triggered it; the title scan raises inside a pydantic validator and becomes `invalid_candidate` with `site=None`; list-valued `Restrictions` reported as `null`. The metadata-only report therefore cannot decide the unnarrowed sites (bare "by", copyright sign in credit, "CC BY 4.0, 2019"), the largest refusal class in the first run (`multiple_license_claims`, 662). | reproduced (probe4: `Credit="Photo by Joe Smith"`, `Artist="© Joe Smith"`, `ImageDescription="A dog, CC BY 4.0, 2019"`; probe5: title `File:Photo NC 4.0.jpg`) | catch `RefusalError` in the `ext.items()` loop and title scan, re-raise with `field` and bounded `context` (<= `EVIDENCE_TEXT`); copy both into the evidence entry; run the title scan before building `Candidate`; one test per scan site |

Bug class: decision-site evidence lost where an exception crosses a loop or validator boundary. Sibling sweep: category sites keep the category name (fine); text regex sites keep text but not field; title scan (validator case).

## Notes (non-blocking)
- N-1: `PORT` is any two letters; `cc-by-3.0-nc/-nd/-sa/-by/-cc` with matching URL and names admitted as a port (no real Commons input; licence still CC BY). Allowlist of CC jurisdiction codes would be cleaner.
- N-2: EXIF-rotated JPEG renditions may be refused as `rendition_mismatch` after download (fail-closed, yield cost; reasoned).
- N-3: Permission `class`/`id`/`rel` values scanned only against licence vocabulary (60000-value fuzz: no licence-ish attribute admitted).
- N-4: dry run briefly creates `.collector.lock`; a leftover `needs-user-label-manifest.json` refuses the whole purge; real NTFS junction refused (`linked_path`); hard-linked `image.png` deleted only the link.
- N-5: handoff lists two changed older tests; the diff also drops three CC0 `UsageTerms` refusal rows in `_a4` (justified by R-204) and edits two `_a7` tests.
- N-6: `--report-file` can overwrite any private-area file outside the reference stores.
- N-7: `iiurlwidth` makes Commons render up to 50 thumbnails per call; throttling risk unverified.
- N-8: stored long side can be up to the 1920 ceiling (Commons rounding); report shows the real size.
- N-9: metadata-only report contains `hard_cases` with empty reference lists (misleading).

## Coverage
Licence allowlist (Hypothesis `explore` 2000 examples, Permission fuzz 60000): clean apart from N-1, N-3. Rendition binding: clean (original sha1 and rendition sha256 recorded; wrong/swapped URL refused; Openverse oversize refused; keys required). Metadata-only: no download, no quarantine write, same caps/pacing/User-Agent; content insufficient (F-1). Purge: clean. a7 residuals done. Config audit complete; research table present.

## Mutants
M1 Openverse oversize check removed: killed. M2 port compare removed: survived (equivalent; `license_identity(..., port)` already fails). M3 thumbnail leaf check removed: killed.

## Commands
8 collector test modules: 2637 passed, 1 skipped. `explore` on the new properties: 6 passed. Mutant tree baseline 1084 passed.

## not_run
Live API/metadata-only runs; full suite; four unaffected modules; ruff/mypy; real-symlink purge (junction probe instead).

## Lesson (for LESSONS_LEARNED at acceptance)
Symptom: evidence report names the decision site but not the triggering field. Root cause: field context dropped across a loop or validator boundary. Prevention: every refusal site scanning a keyed record attaches the key and a bounded text window; one test per scan site.

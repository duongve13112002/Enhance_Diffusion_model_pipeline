> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a4 delta re-review (Claude Opus 5.5, opus-qa-high)

Agent review under user delegation, not a human review. Scope: `29791b3` (a4) against `263016e`. Frozen hashes match the a4 report (`collect_references.py` 40093b6b…d35a, `test_r3_e2e_a4.py` af356e3e…0889). Requirements: R-185 (210c) and 207b.

## Verdict: FAIL (the PM must not run the authorized download yet)

Two P2 findings block. The S-07 class is still open for CC0 (F-1): the upstream source shows that every real Commons CC0 file is refused. The second-licence class is still open for NC/ND qualifiers that sit next to the image's own licence mention (F-2). Both fixes are small. Everything else in the delta is fixed as a class with no regression found, including the policy attribute scan, the parser crash, the redirect and pacing tests, the Openverse sibling scan and the deed grammar.

## Findings

| ID / severity | Location | Reproduction | Observed vs expected | Class and minimal fix | Evidence |
|---|---|---|---|---|---|
| F-1 / **P2** (blocking) | `scripts/r3_e2e/collect_references.py:472-475` (`expected = "False" if family == "CC0"` for `Copyrighted`). Invented fixtures: `tests/unit/test_r3_e2e_a4.py:54`, `test_r3_e2e_a3_followup.py:52`, `test_r3_e2e_a3.py:277` | Probe `reports/test_review_claude_a4.py::test_documented_cc0_copyrighted_value_is_admitted`. It uses the documented `Template:Cc-zero` page (`documented_page("CC0-1.0")`) with `Copyrighted` set to `"True"`, the value CommonsMetadata emits (see (b) below), and runs `c.collect`. | **Observed:** `total_images=0`, rejection `rights_flag_mismatch`. **Expected:** the documented single-licence CC0 file is admitted. | **Class:** the S-07 upstream-format mismatch. The CC0 flag expectation was invented, not documented, so Commons CC0 yield is zero, and 207b lists CC0 first. **Fix:** require `Copyrighted == "True"` for every allowlisted family. CommonsMetadata sets `"False"` only when `UsageTerms === 'Public domain'`, which the CC0 usage-terms allowlist already excludes. Keep `AttributionRequired` `false` for CC0. Replace the three fixtures and cite `TemplateParser.php`. **Sibling sweep:** `AttributionRequired` comes from `licensetpl_attr_req`, which is `false` in Template:Cc-zero, so the current code is correct. `NonFree` is absent from the template. Openverse has no `Copyrighted` field. | Reproduced (probe on a copied tree). The upstream value comes from inspecting the extension source, not from an observed API payload. |
| F-2 / **P2** (blocking) | `collect_references.py:256-286` (`refuse_foreign_claims`). Own mentions are blanked at `:281-283` before `FOREIGN_CLAIM` runs at `:284`. The vocabulary at `:214-230` requires a `cc` or `creative commons` anchor for licence elements. | `reports/realistic_forms.py` (output in `realistic_forms.txt`) puts each form into `ImageDescription` of the documented Commons page and into the Openverse `title`. `reports/enumerate_escapes.py` (output in `enumerate_escapes.txt`) adds one separator character between NC/ND and the own claim. Explore hunt: `test_hunt_nc_nd_next_to_own_claim` fails on `'CC BY 4.0<NC'`. | **Observed (admitted for both Commons and Openverse):** `NC CC BY 4.0`, `NC-CC BY 4.0`, `NC/CC BY 4.0`, `ND CC BY 4.0`, `NC CC0`, `NC-CC0`, `CC BY-SA 4.0 (NC)`, `CC BY 4.0 + NC`, `CC0 (NC)`. Any punctuation or symbol outside `SEP` between the own claim and `NC` escapes; 10,585 single-character forms out of the probe set were admitted. Bare names of another licence without an anchor are also admitted: `BY-SA 4.0` and `Attribution 4.0 International` on a CC0 or CC-BY image, and `NC 4.0`. **Expected:** the brief's invariant "NC/ND never hidden" and R-185 "no multi-licence sign" mean every one of these refuses before the fetch. | **Class:** a qualifier next to the own mention loses its anchor. Blanking the own claim to `" "` drops the `cc` or `by` that `(?:nc\|nd){SEP}(?:cc\|by\|sa)` needs, and the tail group accepts only `SEP` separators. A licence element without an anchor is not vocabulary. `-NCCC-BY-4.0` is refused only because the lookbehind stops `CC_CLAIM` from matching. **Minimal fix:** after blanking, refuse any standalone `(?<![a-z0-9])(?:nc\|nd)(?![a-z0-9])` token. This is fail-closed: it over-refuses "NC" (North Carolina), which only reduces yield. Alternatively, replace each own mention with a marker and refuse NC/ND within a few non-alphanumeric characters of it. Also refuse a versioned `(?:by\|sa\|by-sa\|attribution(?:-share alike)?) <d.d>` unless it equals the own identity. Add these forms to `FOREIGN_FORMS`. **Sibling sweep:** Cyrillic confusables (`СС0`, `CC ВY-NC 4.0`, admitted) are already an a4 residual. English restriction prose (`not for commercial use`, `commercial use prohibited`, `all rights reserved`, `©`) is admitted too; this review records it as a note, not part of the blocking class. | Reproduced. Mitigations: the reconciled rights fields still agree, and the assets stay quarantined. The PM triaged this class as P2 (G-P2-2 with S-08), and these forms are plain ASCII, so the finding keeps P2. |

### Non-blocking notes

- **N-1 (test gap, P3):** reviewer mutant R3 removes the `(?:by|sa){SEP1}(?:nc|nd)` alternative and **survives** 640 focused tests. No tracked test has a bare `BY-NC 4.0` without `CC`. Add one with the F-2 fix.
- **N-2 (equivalent mutant):** reviewer mutant R2 drops the markup view from `text_views` and survives. The fully decoded raw view already contains the attribute and comment text, so the markup view is redundant today. This is not a defect.
- **N-3 (yield):** the Openverse scan now covers `url`, `detail_url` and similar fields. An upload path such as `/c/cc/Sand…jpg` (`cc/sa`), or a UUID segment that starts with `cc0`, therefore refuses. This only reduces yield, by roughly 1/256 or less. Excluding URL-valued keys, or scanning only `title`/`creator`/`tags`/`attribution`, would restore it.
- **N-4 (audit wording, PM at integration):** reclassify the "assumed deed forms" row as `protocol-bound` (see (a)), and reclassify the `CC0 Copyrighted == "False"` row as `defect` (F-1).

## Open questions (a)-(c), from primary sources (accessed 2026-10-09)

- **(a) Deed URL forms: keep all of them.**
  - Each form is either documented or provably cannot change licence identity.
  - The CC deed page https://creativecommons.org/licenses/by-sa/4.0/deed.en shows "Canonical URL" `https://creativecommons.org/licenses/by-sa/4.0/` (trailing `/`) and links the legal code as `legalcode.en`.
  - https://creativecommons.org/licenses/by-sa/4.0/deed.de exists, titled "Deed - Namensnennung-Share Alike 4.0 International", with the same canonical URL. Other deed languages therefore stay the same licence.
  - CommonsMetadata `TemplateParser.php` (master, raw at https://raw.githubusercontent.com/wikimedia/mediawiki-extensions-CommonsMetadata/master/src/TemplateParser.php) reads `licensetpl_link` from inner HTML and discards `LicenseUrl` unless its scheme is http or https. A scheme-relative `//` can therefore never reach `LicenseUrl`; it can only appear in supplementary text as the same host.
  - The grammar matches the scheme, the host and the full family/version base exactly, and only `""`, `/`, `/deed.<lang>` and `/legalcode` may follow. The explore hunt `test_hunt_deed_suffix` drew 3,000 random suffixes over all 11 licences and none crossed identity.
  - `legalcode.<lang>` (the documented CC link) is refused, which only reduces yield.
- **(b) CC0 `Copyrighted` is `"True"`, so F-1 is P2.**
  - `TemplateParser::parseLicenses` sets `Copyrighted` only when `UsageTerms` is present. The value is `'False'` only for `UsageTerms === 'Public domain'` and `'True'` otherwise. Exact line: "$licenseData['Copyrighted'] = ( $licenseData['UsageTerms'] === 'Public domain' )".
  - The CC0 `UsageTerms` is "Creative Commons Zero, Public Domain Dedication" (Template:Cc-zero raw source, `licensetpl_long`), so the result is `True`.
  - The same file maps `licensetpl_long` to `UsageTerms` and `licensetpl_link` to `LicenseUrl`, and trims leading and trailing whitespace (`'/^\s+|\s+$/' => ''`). The trailing `{{{country|}}}` space is therefore removed; a4's whitespace folding is harmless.
  - `LicenseParser.php` names CC0 `cc0`, which matches the machine `License` check.
  - https://www.mediawiki.org/wiki/Extension:CommonsMetadata only says "`Copyrighted` – `True` or `False` (for public domain images)".
  - `DataCollector.php` never sets `Copyrighted`.
- **(c) Openverse: no P2.**
  - The official schema at https://api.openverse.org/v1/schema/ (Image) describes `license_url` as "A direct link to the license deed or legal terms." Its example is `https://creativecommons.org/publicdomain/zero/1.0/`, with no `?ref=` query.
  - The `attribution` example reads: "\"Tree Bark Photo\" by Tim Sullivan is marked with CC0 1.0. To view the terms, visit https://creativecommons.org/publicdomain/zero/1.0/."
  - The probe `test_openverse_documented_cc0_example_admitted`, which uses that exact record text, is **admitted**.
  - The BY/BY-SA attribution wording "is licensed under CC BY 4.0. To view a copy of this license, visit …" is an assumption; the documentation shows only the CC0 example. The probe `test_openverse_assumed_by_attribution_admitted` admits all eight BY/BY-SA identities.

## Over-refusals (objective 3)

Confirmed yield-only. Each listed over-refusal ends in `raise ToolError` before a `Candidate` is built, so none can admit a licence: the own name without a version, "photo by NC/ND", "125 cc by", accented policy words, policy words in attribute values, and the `www.` deed form in text. The reasoning traces `refuse_foreign_claims` → `own_claim`/`own_url`/`FOREIGN_CLAIM`, and `policy_check` → `prohibited_metadata`. The tracked tests and the probes above agree.

## Coverage

| Dimension | Result | How checked |
|---|---|---|
| S-07 BY/BY-SA deed and names | Fixed as a class | Delta tests pass; `test_hunt_deed_suffix` (explore, 3,000 examples); research (a) |
| S-07 CC0 | **Not fixed (F-1)** | Upstream source (b) plus a reproduced probe |
| Second licence and NC/ND (G-P2-2, S-08) | Obfuscation forms fixed. **Adjacent and bare forms open (F-2)** | Explore hunts, enumeration and realistic-form probes |
| Own licence never refuses itself | Holds for documented forms | `test_hunt_own_mentions_admitted` (explore: 11 licences × 3 forms × 7 wrappers × 3 fields) |
| Policy attribute scan (G-P2-1) | Fixed | Delta tests; R2 equivalent; raw view covers attributes |
| Parser crash sibling | Fixed; no other exception escapes | `test_hunt_parser_only_refuses` (explore, markup fuzz over `text_views`/`plain`/`policy_check`/`refuse_foreign_claims`) |
| Openverse sibling and cached revalidation | Fixed; documented record admitted | Delta tests plus the (c) probes |
| Redirect 3xx and mixed-source pacing tests | Added; pass | Delta run |
| Regression in changed lines | None found apart from F-2 and N-3 | Diff read plus the delta tests |
| Configuration audit | Complete. Two rows reclassified (N-4) | Rows read against the code |
| Secrets, lifecycle, path containment | Not touched by the delta; nothing started | Diff read |
| Docs | Deferred to acceptance (decision 113); no contradiction found | Task file read |

## Commands (all pytest through `.tmp/pm-scripts/test_slot.py`, `.venv` Python 3.12.10, copied tree, import origin asserted; runner `.tmp/review-claude-a4/run.py`)

- Delta tests: `pytest tests/unit/test_r3_e2e_a4.py tests/unit/test_r3_e2e_collector.py tests/unit/test_r3_e2e_a3.py tests/unit/test_r3_e2e_a3_followup.py -q -n 2` → **961 passed in 18.70s** (unit/mock_contract).
- Probes: `pytest tests/unit/test_review_claude_a4.py -n 2 --hypothesis-profile=explore`. The final run (`probes2`) gave 14 passed and 4 failed. Of the 4 failures, 3 are findings: the F-1 reproduction, the F-2 reproduction, and a hunt-2 case for `CC-BY-4.0` + `Attribution 4.0 International`, which is a probe-filter error because that is the image's own licence. The fourth was a strategy bug, fixed and rerun as `probes3`: 1 passed.
- `enumerate_escapes.py` and `realistic_forms.py` ran through the slot limiter; outputs are in `reports/`.
- Mutants (`mutants.py`, focused `test_r3_e2e_a4.py` and `test_r3_e2e_a3_followup.py`, `-x -n 2`): R1 (`LONG_FOLLOWERS` removed) **killed**; R2 (markup view dropped) survived as an equivalent mutant; R3 (bare `by/sa`+`nc/nd` alternative removed) **survived**, a test gap (N-1).
- `ruff format --check` on the 5 changed files: `5 files already formatted`.
- Documentation fetched (WebFetch, official pages and the Wikimedia extension source only): the URLs listed under (a)-(c).

## not_run

- Ruff check, flake8 and mypy: the author ran them and the reviewer had no concrete suspicion (decision 111).
- Author's full affected selection (add_review, generator, a2): outside the changed tests.
- Author's mutants: superseded; samples R1-R3 above.
- Live Commons and Openverse API calls, downloads, DNS/TLS: prohibited. CommonsMetadata output is inferred from extension source, not from an observed payload.
- Openverse BY attribution wording: not documented; assumed.
- Full suite, CI, Linux, GPU: out of scope.

Cleanup: removed 3,011 scratch files (19,047,051 bytes; no links seen). Kept 22 files (47,722 bytes): `.tmp/review-claude-a4/reports/`, `run.py`, `mutants.py`. Nothing left running.

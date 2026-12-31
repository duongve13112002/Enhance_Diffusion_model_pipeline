> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a3 independent review (Claude Opus 5.5)

**Verdict: FAIL. The PM must not run the authorized download on this revision.**

The a2 findings S-01 to S-06 and N-01 are closed as classes, and the PM readiness decision is implemented. The licence parser fails closed. However, it rejects the deed URL and CC0 usage-term forms that the Commons licence templates actually emit (S-07, P2). In the first real download, every Wikimedia Commons candidate would be refused before the binary fetch, so the user-designated primary source would contribute zero images.

- **Scope:** HEAD `8b08f39` (a3 `cd781de` plus follow-up) against `16162a1`. The working tree was clean at the start and end of the review.
- **Reviewer:** agent review under user delegation (Claude Opus 5.5, opus-qa-high). This is not a human review.
- **Constraints honoured:** no source edits, Git writes, image-service API calls, downloads, provider calls or `.secrets/` access. Web reads were limited to documentation and template pages (listed below). The Gemini review file was not read.

## Findings

| ID / severity | File:line | Probe; observed vs expected | Bug class, root cause, minimal fix | Evidence |
|---|---|---|---|---|
| S-07 / **P2** (blocking) | `scripts/r3_e2e/collect_references.py:106-114` (`license_identity` requires `https` and a path ending `/` or `/deed.en`), called from `:281-285`; `:286-298` (CC0 `UsageTerms` set) | `reports/test_review_claude_a3.py::test_documented_commons_template_values_are_admitted[CC-BY-4.0, CC-BY-SA-4.0, CC0-1.0]` and `::test_documented_commons_collection_outcome`; `reports/stepwise_rights.py`. Inputs are the template values documented below: `LicenseUrl` `https://creativecommons.org/licenses/by-sa/4.0` (BY and BY-SA templates emit no trailing slash), CC0 `LicenseUrl` `http://creativecommons.org/publicdomain/zero/1.0/deed.en`, and CC0 `UsageTerms` `Creative Commons Zero, Public Domain Dedication`. **Observed:** all three refused with `license_url_mismatch`. A collect over the three pages gives `total_images=0`, `downloads=0` and three `license_url_mismatch` rejections. After the URL is canonicalised, BY and BY-SA are admitted, but CC0 still refuses with `usage_terms_mismatch`. **Expected:** documented single-licence CC0, BY 4.0 and BY-SA 4.0 Commons files are admitted, provided every other PM condition holds. | **Class:** upstream-format mismatch in the rights grammar. Fixtures invented a trailing-slash https deed and a `CC0 Waiver` long name that do not match the upstream templates, so 395 rights tests pass against a shape Commons does not produce. The PM condition is that `LicenseUrl` "independently maps" to the licence. That allows deed canonicalisation; it does not require byte equality. **Fix:** canonicalise the deed before identity comparison. Accept `http` or `https`, scheme-relative `//`, an optional trailing `/`, and an optional `/deed.en`. Keep host, path family and version exact. Keep `/legalcode`, other languages, query and fragment refused unless researched. Add `Creative Commons Zero, Public Domain Dedication` to the CC0 usage terms and compare `UsageTerms` after whitespace normalisation. Replace the fixtures with the documented template outputs and keep the Hypothesis cross-identity property (below). **Sibling sweep:** the Openverse deed (`openverse_rights` builds its own canonical deed), the cached-manifest revalidation in `Candidate.validate_identity` (it calls the same `license_identity`, so it inherits the fix), and the URL claims scan at `:355-357`. | **Reproduced** on copied source with the documented values as input. The live API response was not observed (network prohibited). The mapping from CommonsMetadata `LicenseUrl` to the template's `licensetpl_link` text is reasoned from the documented class names, not from the extension's source code. |
| S-08 / P3 (non-blocking) | `collect_references.py:347-357` | `reports/test_review_claude_a3.py::test_multilicence_sign_encoding_variants`. `ImageDescription` containing `CC BY-NC 4.0` is refused (control). The same sign written as `CC BY-<b>NC</b> 4.0`, `CC BY-&#78;C 4.0` or `CC&nbsp;BY-NC&nbsp;4.0` is **admitted** (`total_images=1`). The explore-profile property also admitted a category value `-NCCC-BY-4.0`, where gluing removes the `\bCC` word boundary. | **Class:** multi-licence sign detection runs on raw JSON text, not on decoded plain text. The authoritative fields (`License`, `LicenseShortName`, `LicenseUrl`, `UsageTerms`, flags, `Restrictions`) still agree on one licence, and dual licensing still permits use under the admitted licence, so no wrong rights outcome is proven. **Fix:** apply the claim and URL regexes to both the raw text and the NFKC form of `plain()` of each value. | Reproduced. |

Non-blocking notes (suspicions, not findings):

- **Openverse pagination:** `collect` continues to a second Openverse page only when `payload.get("next")` is truthy (`:1061`). The documented v1 response fields (`page_count`, `page`) were not verified to include `next`. If `next` is absent, only page 1 is used. This fails safe but reduces yield. Unverified.
- **Transient errors skip Openverse:** retries exhausted on a Commons search by 5xx or transport errors raise `retries_exhausted`. That marks the whole concept `failed` (`:1069-1070`) and skips Openverse for that concept. The failure is visible in the report, not silent.
- **Reserved device names:** `reserved_component` (`tool_config.py:46-52`) covers the names N-01 required. Microsoft naming guidance may also list `COM0`/`LPT0`, and `CONIN$`/`CONOUT$` are console device names. This is unverified and was not probed on a device.
- **Unverified CommonsMetadata outputs:** the CC0 `Copyrighted` value is not checked by this review. The BY template `licensetpl_long` has a trailing `{{{country|}}}` parameter, so a trailing space is possible if it is not trimmed. Both strengthen the whitespace normalisation in the S-07 fix.

## a2 finding closure and readiness conditions

| Item | Result | Evidence |
|---|---|---|
| S-01 licence authority | PASS as a class: machine `License` is required and allowlisted; short name, deed, terms and flags must agree; display text never decides. Over-refusal is S-07. | Sol probes on a copy: `test_machine_license_is_required_and_reconciled[cc-by-nc-4.0, pd, cc-by-sa-4.0]` pass. The `[None]` case is a stale probe: the fixture now carries `License`, and tracked `test_r3_e2e_a3.py:41-49` pops it and passes. |
| S-02 lock/bytes | PASS: zero-byte exclusive lock (`:720-735`); `before_write` precedes the staging, image and atomic JSON writes. | Sol `test_lock_write_obeys_cap` passes on the copy; tracked near-full/exception tests pass. |
| S-03 per-concept uniqueness | PASS: one `counted` set per concept (`:866-1025`). | Sol `test_approved_hit_count_is_unique_per_concept` passes; tracked digest-alias test passes. |
| S-04 stale authority | PASS: `ReviewRecord` binds manifest SHA, context SHA and concepts; `validate_review_binding` checks the record, the selection and the current registry; promotion and approved-cache paths revalidate (`review_references.py:106-170`, `:567-597`; collector `:758-775`). | Sol `test_promotion_rejects_new_unreviewed_concept` passes; tracked stale sweep passes. |
| S-05 blinding | PASS: anonymous IDs, fixed diagnostics, numeric page version. | Tracked `test_add_model_identity_is_hidden` and label anonymity tests pass. The Sol versions fail only on the new required `binding_dir` argument (API drift, not a regression). |
| S-06 display binding | PASS: private create-only receipt; `verify_binding` rehashes displayed source and candidate pixels; the export binds one receipt; originals are rehashed as before (`display_binding.py:63-91`, `add_review.py:151-171`). | Tracked display/original/integrated/tamper drift tests pass. |
| N-01 | PASS for the required names on all platforms (lexical check). | Sol path probes pass. |
| Commons readiness | Implemented: `License`, short name and deed map to one allowlisted identity; `UsageTerms`, `Copyrighted` and `AttributionRequired` consistent; `Restrictions` must be present and empty; multi-licence signs refuse; unknown rights fields refuse. **Not usable on documented values (S-07).** | Mutants R1 and R3 killed. |
| Openverse readiness | PASS: `license` and `license_version` are allowlisted; top-level and `meta_data` `license_url` must agree; exact client-side `source == "wikimedia"`; `mature` must be false. | Explore property `test_openverse_nc_nd_cannot_hide`: no admission. |
| Bypass hunt (explore profile) | Deed variants (scheme, host case, `www`, trailing `/`, `/deed.fr`, `/legalcode`, `//`, `/./`, `%2e`, PDM/CC0, NC/ND paths) never crossed identity. NC/ND tokens (fullwidth, zero-width, markup, entities, separators) never hid in `License`, `LicenseShortName`, `LicenseUrl` or `UsageTerms`. The only escapes are the S-08 forms. | `reports/claude-probes.txt` |
| Transport | PASS: only the three official hosts (two API hosts plus the upload host); no redirect following (3xx refused); serial lock; pacing ceiling 1 req/s; 429/503 counted per source across retries and calls; `Retry-After` numeric or IMF-fixdate within `max_backoff_seconds`, otherwise the source stops; exponential backoff; stopped source recorded on the report and on each concept as incomplete; shared-origin stop and advice; placeholder User-Agent refused; byte caps before writes; quarantine containment; raw `extmetadata` and categories stored. | Source read `:434-644`; mutant R2 killed; follow-up transport tests pass. |
| Haiku sample/budget | Unchanged apart from the added binding checks. The sample, ledger, ≤60 successful and ≤20 error ceilings, and `cannot_judge` exclusion remain covered by the affected tests. | Review diff; `affected.txt` |

## Configuration audit check

- **New settings:** `collector.requests_per_second` (strict, >0 and ≤1.0), `collector.max_consecutive_throttles` (strict int ≥1, example 3) and `add_review.binding_directory` (contained, private, disjoint). Each is in the example YAML and has override, missing-key and refusal tests (`test_pacing_ceiling_refusals`, `test_throttle_threshold_refusals`, `test_required_transport_configuration`, `test_binding_configuration_missing_override_and_overlap`). PASS.
- **Literal classes:** the Retry-After 128-character bound, exponential factor 2, `RIGHTS_FIELDS`, `VERSIONS` and the long-name map are classified correctly as protocol- or safety-bound. The accepted deed forms in `license_identity` and the CC0 long name are labelled protocol-bound, but they do not match the documented upstream protocol. Reclassify them as **defect** until S-07 is fixed.
- **Hidden defaults:** none found. No device, model or budget defaults changed.

## Reviewer mutants (copied source, three)

| Mutant | Change | Focused tests | Result |
|---|---|---|---|
| R1-restrictions | `Restrictions` guard → `if False:` | `test_r3_e2e_a3_followup.py` | KILLED: `test_restrictions_missing_or_ambiguous_before_fetch[None]` admitted 1 |
| R2-throttle-threshold | `>=` → `>` on the consecutive-throttle check | `test_r3_e2e_a3_followup.py` | KILLED: `test_source_threshold_across_calls_and_isolation` saw `retries_exhausted` instead of a stop |
| R3-usage-terms | `UsageTerms` check disabled | follow-up + a3 | KILLED: `test_rights_reconciliation_property` (`CC-BY-1.0` vs `CC0-1.0`) did not raise |

## Research evidence

| Source (retrieved 2026-10-09) | Finding | Class |
|---|---|---|
| https://www.mediawiki.org/wiki/Extension:CommonsMetadata | `License` is "a best guess at the license of the image". `LicenseShortName` "is probably more reliable". Multi-licensed values are "currently unreliable". `Restrictions` is described as an array of keywords. `LicenseUrl` has no format description. | documented |
| https://commons.wikimedia.org/wiki/Commons:Machine-readable_data | `licensetpl_link` is "The link to the license deed". The example `www.creativecommons.org/licenses/by-sa/XXX/YYY` has no trailing slash. | documented |
| https://commons.wikimedia.org/w/index.php?title=Template:Cc-by-sa-layout&action=raw | The `licensetpl_link` span is `https://creativecommons.org/licenses/by-sa/` + version, followed by `/{country}/deed.en` only when a country is set. No trailing slash otherwise. The long name is "Creative Commons Attribution-Share Alike …". | documented (template source, summarised by the fetch tool) |
| https://commons.wikimedia.org/w/index.php?title=Template:Cc-by-layout&action=raw | Link `creativecommons.org/licenses/by/{version}` with the same country rule. Long name "Creative Commons Attribution {version} {country}". | documented (summarised) |
| https://commons.wikimedia.org/w/index.php?title=Template:Cc-zero&action=raw | Link `http://creativecommons.org/publicdomain/zero/1.0/deed.en`, short "CC0", long "Creative Commons Zero, Public Domain Dedication", `attr_req` false. | documented (summarised) |
| https://commons.wikimedia.org/wiki/Template:Cc-by-sa-4.0 (rendered) | The hidden plain URL renders as `https://creativecommons.org/licenses/by-sa/4.0`. | documented |
| https://www.mediawiki.org/wiki/API:Imageinfo | No example `extmetadata` values are shown. | documented absence |
| CommonsMetadata copies the template span text verbatim into `LicenseUrl` and `UsageTerms` | Reasoned from the class-name contract. Extension source was not read. | assumption (strong) |

## Commands (canonical `.venv` Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; TEMP/TMP and basetemps under `.tmp/review-claude-a3/`; every pytest run through `test_slot.py`; import origin asserted first)

- **Read-only Git:** `git log`, `git status --short`, `git diff --stat 16162a1 HEAD`, scoped diffs, `git diff --check 16162a1 HEAD` (exit 0).
- **Affected tests in place:** `pytest tests/unit/test_r3_e2e_a3.py test_r3_e2e_a3_followup.py test_r3_e2e_collector.py test_r3_e2e_a2.py test_r3_e2e_add_review.py test_e2e_label_tooling.py -o pythonpath=<wt>/src -o addopts= -p no:cacheprovider -n 2`. Result: **562 passed in 25.74s** (`reports/affected.txt`).
- **Sol a2 probes on a copy:** `pytest tests/unit/test_review_sol_probes.py -n 0 -rA`. Result: 21 passed, 3 failed (`reports/sol-probes.txt`). The failures are the stale `[None]` fixture semantics and two `binding_dir` signature changes. Tracked equivalents pass.
- **Reviewer probes on a copy:** `pytest tests/unit/test_review_claude_a3.py --hypothesis-profile=explore`. Result: 7 failed, 3 passed (`reports/claude-probes.txt`): the S-07 and S-08 reproductions plus three passing properties. Outcome probe: `reports/claude-probe-outcome.txt`. Stepwise probe: `reports/stepwise_rights.txt`.
- **Mutants:** `python -B reports/run_mutants.py`: 3 of 3 killed (`reports/mutants.json`, `R*.txt`).

## not_run

- Live Commons/Openverse API responses, downloads and DNS/TLS: prohibited. S-07 relies on documented template source, not an observed API payload.
- Ruff, mypy: not rerun; the author's results stand and there was no concrete suspicion (decision 111).
- Full suite and CI: out of scope. Author and historical mutants: the targets are unchanged.
- Browser rendering, provider/Claude calls, GPU, Linux: out of scope.
- The Openverse response `next` field and numeric anonymous limits: not verifiable without the API reference.

## Handoff

- **Current status:** REVIEWING → returned. FAIL on S-07 (P2). S-08 is P3 and non-blocking.
- **What was already done:** full delta review; 562 affected tests; Sol probes replayed; explore-profile bypass hunt; 3 killed mutants; documentation and template research above.
- **What the next agent must do:** fix S-07 as a class (deed canonicalisation, CC0 long name, whitespace normalisation). Replace the Commons fixtures with the documented template outputs for CC0, BY and BY-SA across versions. Optionally fix S-08. Then request a delta re-review before any download.
- **What must not be repeated:** invented upstream shapes in rights fixtures; loosening host, version or family checks while canonicalising.
- **Cleanup:** removed 7,442 scratch files (18,566,427 bytes). No links were traversed. Small cited reports remain under `.tmp/review-claude-a3/reports/`. Nothing is left running.

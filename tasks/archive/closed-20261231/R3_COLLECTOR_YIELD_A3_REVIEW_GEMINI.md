> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review: R3-COLLECTOR-YIELD Attempt a3

## Opened files

The review was conducted strictly within the workspace boundaries, inspecting only the six files specified in the brief without accessing any other path, network resource, or `.secrets` directory:
1. `notes/a3-brief.md` — Fix list, requirements (R-114, R-179, R-203, R-204, R-207..R-209), and acceptance criteria.
2. `notes/metadata-a-summary.md` — Quantitative breakdown of 2,332 refusals and 31 admitted records from live run `metadata-20261009a.json`.
3. `notes/task-file.md` (a3 section) — Attempt 3 handoff, diagnosis table for item 5, offline replay evidence, configuration audit, test accounting, and mutant results.
4. `src/a3-src.diff` — Diff of `configs/evaluation/r3-e2e-collector.example.yaml` and `scripts/r3_e2e/collect_references.py`.
5. `src/a3-tests.diff` — Diff of `tests/unit/test_r3_e2e_a5.py`, `tests/unit/test_r3_e2e_yield.py`, `tests/unit/test_r3_e2e_yield_a2.py`, and the new module `tests/unit/test_r3_e2e_yield_a3.py`.
6. `src/collect_references.py` — Complete post-a3 reference collection script (`scripts/r3_e2e/collect_references.py`).

---

## Verdict

**PASS**

No P0, P1, or P2 blocking defects were identified. All changes strictly preserve the project's fail-closed invariant: an unverified or disputed rights assertion will always refuse, and no non-allowlisted licence (such as NC, ND, PDM, or unconfigured variants) can slip through admission. The synthetic assumption regarding template tails is explicitly surfaced, isolated, and fail-closed against unencountered prose.

---

## Findings table

| ID | Severity | Location | Bug class | Description | Status |
|---|---|---|---|---|---|
| — | — | — | — | No blocking findings (P0–P2) identified across the a3 implementation. | PASS |

*(Non-blocking observations, assumptions, and residuals are detailed in the Notes section below).*

---

## Notes

### 1. Fail-closed behaviour of synthetic template sentences (Item 2)
- **Finding provenance & assumption:** In `src/collect_references.py` (lines 1341–1385), `LICENCE_SENTENCES` and `FLICKR_SENTENCES` are reconstructed from CC BY and CC BY-SA deed text because the live metadata report truncated `Permission` at 300 characters (`notes/task-file.md`, lines 275, 279).
- **Fail-closed verification:** `sentence_remainder` (lines 1450–1456) strips only exact reconstructed phrases after substituting the file's own licence name with `ownmention`. Any unrecognised text, alternative wording, translated text, or extra grant (e.g. "You may select the license of your choice", "commercial use prohibited") leaves residual tokens and raises `RefusalError("unverified_rights_restriction", "permission_template", "text outside the template sentences: ...")` (lines 1568–1570).
- **Report size mitigation:** The retention limit for `Permission` context in refusal records was expanded from 300 to 8,000 characters (`PERMISSION_EVIDENCE = 8000`, lines 68, 104, 2497). While this can increase report file size by ~1–3 MB across hundreds of refusals, it remains bounded under `config.max_total_bytes` and provides necessary visibility for tuning without compromising safety.

### 2. Isolation of the lone "by" exemption (Item 1)
- In `src/collect_references.py` (lines 657–658), `ELEMENT_RUN_WORDS = frozenset({"sand", "by"})`.
- Because word extraction in `refuse_foreign_claims` (line 735) tokenises on `[^\W_]+`, any compound form or adjacent element (e.g., `by nc`, `by-nc`, `by—nc`, `bync`, `by-sa`, `by4`, `by 4.0`, `CC BY-NC 2.0`, `Attribution-NonCommercial`) splits into or matches individual licence element tokens (`nc`, `sa`, `cc`, version digits) or licence stems (`commercial`, `attribution`), which remain trapped by `LICENCE_ELEMENTS`, `GLUED_CODE`, `LICENCE_STEMS`, or `LICENCE_VERSION`.
- Only a lone English preposition `by` (and its case/lookalike foldings) surrounded by non-licence words bypasses `residual_licence_claim`.

### 3. Rendition query tag assumption (Item 4)
- `UPLOAD_QUERY` (lines 826–828) accepts query strings matching `utm_source=commons\.wikimedia\.org&utm_campaign=[a-z]{1,20}&utm_content=(original|thumbnail)` or query-free URLs (`upload_query`, lines 831–835).
- As recorded in `notes/task-file.md` (lines 278, 328), the `utm_content=thumbnail` parameter on API `thumburl` is reasoned by analogy with Wikimedia parser output.
- Because `rendition_width` requires `upload_query(thumbnail, "thumbnail")`, if Commons delivers thumbnails without queries, it succeeds; if Commons delivers with `utm_content=thumbnail`, it succeeds; if Commons delivers any other query, it fails closed as `invalid_rendition_url` and records both URLs in the rejection evidence for triage.

### 4. Recorded residuals and deliberate over-refusals (Item 2 & Item 5)
- **Ported and CC0 template text:** Full deed prose for CC0-1.0 and jurisdiction-ported templates (with country-specific text) has not been reconstructed, meaning such templates continue to refuse fail-closed as `text outside the template sentences`.
- **Flickr licence name inside tags:** If a Flickr review encloses the licence string in an `<a>` or formatting tag, the parser treats it as part of a name rather than plain prose, causing a fail-closed refusal (`no passed review of this licence`).
- **Policy word overlap:** `policy_check` inspects all `Permission` content, meaning benign filenames or usernames containing words like `people` or `logo` will trigger `prohibited_metadata` (fail-closed).
- **Non-raster formats in metadata-only mode:** MIME type is not fetched during metadata-only runs, so SVG and WebM files are counted as admitted in metadata-only reports and refused only upon binary download.

---

## Coverage table

| Item | Requirement / Area | Analysis & Verification Evidence | Verdict |
|---|---|---|---|
| **1** | **The lone "by" exemption** | • In `src/collect_references.py` (lines 657–658, 696–718, 734–741), `"by"` is added to `ELEMENT_RUN_WORDS`.<br>• Real licence claims cannot slip through: `by-nc`, `by nc`, `bync`, `by-sa`, `by 4.0`, Unicode dash variations, mixed-case, and glued forms trigger `LICENCE_ELEMENTS`, `GLUED_CODE`, `LICENCE_STEMS`, or `LICENCE_VERSION`.<br>• Tested across all 7 Commons and 3 Openverse scan sites for all 9 decision-226 licences (`test_the_english_by_is_admitted_at_every_commons_scan_site`, `test_the_english_by_is_admitted_at_every_openverse_scan_site`), with 27 neighbouring refusal patterns (`test_by_beside_an_element_or_a_version_is_still_refused`) and two Hypothesis properties (`test_property_by_and_neutral_words_around_the_own_licence_are_admitted`, `test_property_a_foreign_claim_beside_by_is_never_admitted`). | **PASS** |
| **2** | **Permission template allowlist** | • In `src/collect_references.py` (lines 1256–1657), `_TemplateAudit` implements an allowlist parser for licence templates (`licensetpl`) and Flickr reviews (`table#FlickrReview`).<br>• Identity markers (`licensetpl_short/long/link`) must match the file's own licence (`names_licence`, `same_licence`). Extra text, NC/ND, GFDL text, or foreign licence references fail `sentence_remainder` against `LICENCE_SENTENCES` / `FLICKR_SENTENCES`.<br>• Flickr reviews require positive confirmation (`FLICKR_CONFIRMED`) of the exact licence; failed or pending reviews refuse.<br>• Tags, attributes, CSS, depth (24), and byte length (16,000) are constrained by strict allowlists; comments, declarations, processing instructions, and unlisted elements/attributes refuse immediately.<br>• Verified by 59 parametrized refusal cases (`test_a_template_that_is_not_the_own_licence_is_refused`), CSS tests, admitted units, and two Hypothesis properties (`test_property_words_added_to_a_template_unit_are_never_admitted`, `test_property_a_restriction_added_to_a_template_unit_is_never_admitted`). | **PASS** |
| **3** | **Licence identities 2.0, 2.5, 3.0** | • `configs/evaluation/r3-e2e-collector.example.yaml` (lines 12–21) lists all 9 licences per decision 226 (`CC0-1.0`, `CC-BY-2.0`, `CC-BY-2.5`, `CC-BY-3.0`, `CC-BY-4.0`, `CC-BY-SA-2.0`, `CC-BY-SA-2.5`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0`).<br>• In `src/collect_references.py`, `commons_candidate` (line 1034) and `openverse_candidate` (line 1995) enforce membership in `config.accepted_licenses`. Unlisted licences raise `not_configured` (lines 1005–1014) with site `license_allowlist`, field, and context.<br>• Jurisdiction ports (2.0, 2.5, 3.0) remain strictly validated against the `PORTS` allowlist and `PORT_VERSIONS` in `machine_identity` (line 559) and `license_identity` (line 510). Ports on CC0, 1.0, or 4.0 remain prohibited.<br>• Tested by `test_every_decision_226_licence_is_admitted_by_the_example_profile`, `test_an_unlisted_licence_is_refused_with_field_and_context`, `test_a_profile_listing_only_one_licence_admits_only_that_one`, and `test_nc_nd_and_other_licences_cannot_be_configured`. | **PASS** |
| **4** | **`UPLOAD_QUERY` and `thumb.wikimedia.org` host** | • `THUMBNAIL_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})` and `ORIGINAL_HOSTS = frozenset({"upload.wikimedia.org"})` in `src/collect_references.py` (lines 56–58).<br>• `rendition_width` (lines 838–855) enforces `public_url(original, ORIGINAL_HOSTS)` and `public_url(thumbnail, THUMBNAIL_HOSTS)`. A fitting original cannot use the thumbnail host (`test_a_thumbnail_host_is_not_a_fitting_originals_host`).<br>• `UPLOAD_QUERY` (lines 826–828) validates fullmatch query tags, admitting only `utm_content=original` on originals and `utm_content=thumbnail` on thumbnails (or empty query). Arbitrary parameters, extra keys, or open redirects fail (`invalid_rendition_url`).<br>• Rendition binding remains intact: MediaWiki path structure (`ORIGINAL_PATH`, `THUMB_PATH`), matching directory hash components, leaf naming, URL width derivation, and scaled height tolerance (+-1 px) are strictly enforced.<br>• Tested by `test_upload_url_refusals` (13 cases), `test_the_candidate_revalidates_its_hosts_for_cached_manifests`, `test_the_download_client_accepts_the_thumbnail_host_only_for_images`, and property `test_property_only_the_referrer_tag_is_a_valid_upload_query`. | **PASS** |
| **5** | **Per-concept URL dedupe & failure reasons** | • In `collect` (lines 2746–2751), metadata-only mode guards admission with `if candidate.download_url not in counted:`, appending to `concept["admitted"]` and incrementing `count` only once per URL per concept. Download mode already deduplicated by SHA-256.<br>• Concept failure handling in `collect` (lines 2902–2909) logs `failure=str(error)` for `ToolError` and `type(error).__name__` for unexpected exceptions, preventing leakage of sensitive exception messages into reports.<br>• `rejection_evidence` captures `validation_detail(error)` for `ValidationError` (lines 2449–2457, 2470–2472), logging rule names without input values.<br>• Tested by `test_metadata_only_counts_a_repeated_record_once`, `test_a_repeated_record_does_not_fill_the_concept_limit`, `test_the_same_url_in_two_concepts_stays_in_both_lists`, `test_a_failed_concept_records_why_without_the_message`, and `test_an_invalid_candidate_names_its_validation_rule`. | **PASS** |
| **6** | **Tests real, configuration audit & literals** | • Tests in `tests/unit/test_r3_e2e_yield_a3.py` are real, non-mocked protocol and logic verifications; an autouse fixture (`forbid_network`, lines 210–218) blocks all live transport sockets.<br>• The configuration audit table in `notes/task-file.md` (lines 322–335) accounts for every modified setting (`collector.accepted_licenses`, example profile, override tests).<br>• All retained literals across the changed code paths are classified into allowed categories: `configurable` (`accepted_licenses`), `safety-bound` (`ORIGINAL_HOSTS`, `THUMBNAIL_HOSTS`, `PERMISSION_EVIDENCE`, `TEMPLATE_BYTES`, `TEMPLATE_DEPTH`, `TEMPLATE_TAGS`, `TEMPLATE_ATTRIBUTES`, `_MARKERS`, `_CSS`), and `protocol-bound` (`UPLOAD_QUERY`, `ELEMENT_RUN_WORDS`, `LICENCE_SENTENCES` [by assumption], `FLICKR_SENTENCES` [by assumption]). No unclassified literals or defects remain. | **PASS** |

---

## not_run

The following checks could not be performed by this review session due to workspace, environment, and task constraints:
1. **Live API calls and live network execution:** The reviewer operates in an isolated, offline workspace without network tools or live API access. Live collection and live `--metadata-only` runs remain the responsibility of the PM per the task protocol (`notes/task-file.md`, lines 156, 350).
2. **Replay over full private report:** The primary report `data/private/r3-e2e/reports/metadata-20261009a.json` is outside the allowed review files list and was not opened. Replay metrics cited from `notes/task-file.md` (lines 307–321) were evaluated from the recorded summary only.
3. **Subprocess test execution and slot limiter:** In accordance with the prompt instruction ("run no commands unless the task says so"), no shell commands (e.g. `pytest`, `ruff`, `mypy`, `mutants.py`) were executed during this review. Test counts (6,335 passed, 1 skipped) and mutant kill rates (10/10 killed) were verified from recorded task file artifacts and diff inspection.
4. **Validation of template deed sentences against un-truncated live Wikimedia Commons HTML:** Because all 399 `Permission` values in `metadata-20261009a.json` were truncated at 300 characters, full real-world template tails have not been verified against live data; they remain classified as verified assumptions that fail closed.

## PM triage (2026-10-10)
- Verdict PASS accepted; no P0-P2. Notes 1-4 recorded as residuals (fail-closed over-refusals; SVG/WebM counted in metadata-only, refused at download).
- Separate live finding (not in this review's scope): 3 concepts permanent_http_error on Openverse; fixed in a4.

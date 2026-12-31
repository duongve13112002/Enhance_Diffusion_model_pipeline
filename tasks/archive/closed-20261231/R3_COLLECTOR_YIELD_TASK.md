> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COLLECTOR-YIELD task

Follows [R3_E2E_COLLECTOR_TASK.md](R3_E2E_COLLECTOR_TASK.md) (a7 accepted). Requirements: R-203, R-204, R-207, R-208, R-209 ([REQUIREMENTS.md](REQUIREMENTS.md), decisions 203c, 205, 219, 220).

## Task brief

- **Task name:** R3-COLLECTOR-YIELD a1.
- **Responsible role:** AI engineer (implementer).
- **Task difficulty and assigned model:** high-risk (rights admission, evidence binding); Claude Code, `sonnet-implementer-high`, model Sonnet 5.5. Effort not set by me beyond the agent default.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** scaled renditions from the source API, wider licence admission as allowlist rules, rejection evidence with a metadata-only mode, a safe quarantine purge, the a7 P3 residuals and Hypothesis properties.
- **Current status:** READY FOR REVIEW (CPU/source only; no live API call, no download).
- **What was already done:** all six objectives, 14 mutants, lint and type checks, the 12 affected test modules (2861 passed, 1 skipped).
- **Scope and affected files:** `scripts/r3_e2e/collect_references.py`, `scripts/r3_e2e/tool_config.py`, `configs/evaluation/r3-e2e-collector.example.yaml`; new `tests/unit/test_r3_e2e_yield.py`, `tests/unit/test_r3_e2e_yield_licences.py`; fixture updates in `test_r3_e2e_collector.py`, `_a2.py`, `_a3.py`, `_a4.py`, `_a7.py`; one link line in the closed collector task. No README, notes, `implementation-notes.md`, lessons or PM-owned file touched (docs once, at acceptance).
- **Acceptance criteria:** the brief `r3-collector-yield-a1-sonnet.md` objectives 1-6, each narrowing with an accepted-shape and nearby refused-shape test.
- **Constraints and security cautions:** fixtures only; no network, install, GPU, `.secrets/` access or Git write.
- **What must not be repeated:** the a7 Unicode sweep; the Commons or Openverse research below (cite it).

### Research required before code

Answered in `Research evidence`. Live API behaviour is not checked (no network); the PM verifies with `--metadata-only`.

### Configuration impact

| Setting | Schema / source | Profile |
|---|---|---|
| `collector.rendition_long_side` (new, required) | `CollectorConfig`, `StrictInt`, 512-2048 | example `1536` (user value, decision 219) |
| `collector.rendition_max_long_side` (new, required) | `CollectorConfig`, `StrictInt`, 512-4096, not below the long side | example `1920` |
| `--metadata-only`, `--report-file` | CLI, report path validated in `data/private/r3-e2e/`, outside both reference stores | commands below |
| `--purge-quarantine`, `--confirm-purge` | CLI, the configured `collector.output_directory` | commands below |
| `accepted_licenses` | unchanged; ports and GFDL offers never widen it | the local YAML needs the base licence of each port (for example `CC-BY-SA-3.0`) |

The ignored local YAML (`configs/evaluation/r3-e2e-collector.local.yaml`) must gain both new keys; it is not touched.

## Completion report

- **Work completed:** see the per-site verdict table and the audit.
- **Result and evidence:** 2861 passed, 1 skipped in the 12 affected modules; Hypothesis `explore` profile 869 passed (`test_r3_e2e_yield_licences.py`, `test_r3_e2e_a7.py`); 14 of 14 mutants killed after one added test.
- **Important changes and reasons:**
  - Candidate and manifest gain required fields (pageid, file timestamp, original API sha1, original and rendition geometry, port, alternatives). Quarantine entries of the first run lack them, so they are purged, not migrated (R-203).
  - An oversize original is fetched only as the API thumbnail; a fitting original keeps its API-sha1 check; a rendition is bound by URL-derived width, derived height (+-1) and ceiling because the original's sha1 cannot describe it.
  - Two older tests changed because the behaviour changed by design: `_a2::test_total_stored_cap_before_write` now supplies the matching API sha1; `_a3::test_rights_sibling_refusal_before_binary` no longer lists `License=CC-BY-4.0` (case is a spelling, R-204, now an accepted shape in `test_machine_name_case_and_edge_spaces_are_a_spelling`).
- **Problems, risks and remaining work:**
  - Residual (pinned by `test_known_residual_a_free_text_port_is_not_compared_with_the_rights_port`): a port named in free text next to the rights port is not compared with it. The text still has to name the file's own base licence and version.
  - Not narrowed because there are no recorded field shapes (PM triage: never assume): bare English "by", copyright sign in credit text, "License migration" categories, descriptive licence categories. `_a5::OVER_REFUSED` still pins them. The report from `--metadata-only` gives the data to decide.
  - Multi-version machine names stay refused (fail-closed; the brief allowed admitting them only with a recorded choice, which no shape requires yet).
  - Thumbnail leaves other than `<w>px-<file>[.png|.jpg]` (long file names shortened by Commons, page-prefixed leaves) are refused: lower yield, never a wrong binding.
  - The real-symlink purge test is skipped on this machine (`not_run`, below).

### Research evidence

| Question | Source (file plus version or read date) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Thumbnail parameters and fields | mediawiki.org API:Imageinfo; Phabricator T360589, read 2026-10-09 | summary | `iiurlwidth`/`iiurlheight` add `thumburl`, `thumbwidth`, `thumbheight`; Commons may round a request up to a pregenerated size and report another size, so the URL width is authoritative | documented |
| Thumbnail URL grammar | Commons `thumb/<h>/<hh>/<file>/<w>px-<file>[.png\|.jpg]` (code comments at `ORIGINAL_PATH`/`THUMB_PATH`) | summary | Page-prefixed and shortened leaves exist and are refused | documented plus assumption (leaf forms) |
| Height of a thumbnail | MediaWiki thumbnail sizing (rounding) | summary | height = `max(1, round(oh*w/ow))`; decoded height is accepted within 1 pixel | assumption, covered by the +-1 tests |
| Machine licence names and region | CommonsMetadata `LicenseParser`, master, read 2026-10-09 | raw | lowercase `cc0`, `cc-by[-sa]-<ver>[-<region>]`; region two word characters or `scotland`; no name for NC/ND or multi-version strings | source-verified |
| Layout of deed URLs and ports | Template:Cc-by-layout, Cc-by-sa-layout, Cc-zero raw source, read 2026-10-09 | raw | deed path `/licenses/{by,by-sa}/<ver>[/<country>]`; CC0 `/publicdomain/zero/1.0/deed.en` | source-verified |
| Which CC versions have ports | CC jurisdiction ports (creativecommons.org) | summary | ports exist for 2.0, 2.5, 3.0; 1.0 excluded fail-closed, 4.0 international only | documented plus assumption (1.0, 4.0) |
| GFDL offer (R-207) | Commons:Multi-licensing; Template:GFDL; CommonsMetadata `DataCollector::selectLicense`, read 2026-10-09 | raw | `License` keeps the highest-priority licence only; the other licence is visible only as a category; Template:GFDL sets `Category:GFDL` | source-verified |
| Dual-licence category name | Commons mirror | summary | `Files dual-licensed under <cc> and GFDL-1.2 and later versions` | assumption |
| Permission boilerplate (R-209) | Template:Information; Template:PermissionTicket/en raw source, read 2026-10-09 | raw | blank or "see licence section" pointer; VRT sentence with ticket number | documented; rendered value is an assumption until `--metadata-only` shows real values |
| Openverse scaled size | Openverse `MediaThumbnailRequestSerializer` (main), read 2026-10-09 | raw | thumbnail endpoint has a fixed size and only a `full_size` flag, on a host the collector never fetches | source-verified |
| HTML parsing of `Permission` | Python 3.12 `html.parser.HTMLParser` (installed) | raw | tags, attributes, comments and declarations are all reported; anything unlisted marks the value unsafe | source-verified |

### Per-site verdict table

Sites are those of the pre-mortem (`COLLECTOR_YIELD_PREMORTEM.md` section 1) in `collect_references.py`. T = `test_r3_e2e_yield_licences.py`, Y = `test_r3_e2e_yield.py`.

| Site | Rule before | Rule after | Accepted shapes | Still refused | Tests |
|---|---|---|---|---|---|
| `invalid_machine_license` | lowercase `cc0` or `cc-by[-sa]-<ver>` | `strip().lower()` of ASCII; `cc0`, `cc0-1.0`, `cc-zero` are CC0-1.0; region (two letters or `scotland`) only on 2.0, 2.5, 3.0 | `CC-BY-4.0`, ` cc-by-4.0 `, `cc-zero`, `cc-by-sa-3.0-de` | multi-version lists, NC/ND, `pd`, `gfdl`, non-ASCII, port on 1.0/4.0/CC0 | T `test_machine_name_case_and_edge_spaces_are_a_spelling`, `test_machine_names_with_several_licences_or_versions_stay_refused`, `test_port_refused_shapes` |
| LicenseShortName, UsageTerms, LicenseUrl spellings | exact canonical strings | `name_forms`: Commons template short and long names, canonical code, official CC titles, after dropping case, space, hyphen, comma, underscore | `CC BY-SA 4.0`, `Creative Commons Attribution-Share Alike 4.0 International`, `cc-by-sa-4.0` | any other word, version, family or licence; non-ASCII | T `test_spellings_of_the_same_licence_are_admitted`, `test_other_licences_and_non_spellings_are_refused`, `test_name_forms_of_distinct_licences_never_overlap` |
| `multiple_license_claims` foreign deed (line 542) | deed must equal the selected licence | `same_licence`: own licence with its port, or the international form of the same licence and version | own deed, own international deed | other family, version, port or CC0 deed | T `test_port_collection_end_to_end_records_the_port`, `test_international_licence_with_a_ported_deed_is_refused` |
| Residual-token scan (line 565) | own exact mentions removed, everything else refused | unchanged (no recorded shapes); a7 residuals folded in (below) | as before | bare "by", `(c)`, "CC BY 4.0, 2019" and the other `OVER_REFUSED` rows | `_a5::test_known_over_refusals` (pinned, unchanged) |
| Multi/dual-licence signal (line 810) | any "dual/multi licens" refuses | the GFDL offer categories are removed before the scan; the rest refuses | exactly the offer categories | other dual wording, "License migration" categories | T `test_gfdl_nearby_refused_shapes`, `test_gfdl_offer_does_not_hide_a_second_restriction` |
| GFDL token (line 812; R-207) | any `GFDL` refuses | exact categories `GFDL` or `Files dual-licensed under <own cc> and GFDL-1.2 and later versions`, only beside the file's own CC category; recorded in `license_alternatives` | CC-BY / CC-BY-SA / CC0 files with those categories, with a port too | GFDL as the selected licence, in any other field, any other category, FAL/LGPL/GPL/PDM, negation forms | T `test_gfdl_*` |
| Unreconciled CC claim (line 825) | exact | own licence with or without its port | `CC BY-SA 3.0 de` for a `de` file | other licence or version | T `test_port_claim_in_free_text_names_the_files_own_licence_and_version`; residual `test_known_residual_a_free_text_port_is_not_compared_with_the_rights_port` |
| Category licence (line 834; R-208) | category must equal the tag | the file's own port suffix is stripped; `CC0`/`CC-ZERO` read as CC0-1.0 | `CC-BY-SA-3.0-de` for a `de` file | another port or licence; descriptive categories (no recorded shape) | T `test_port_category_matches_the_files_own_port_only` |
| Port admission (R-208) | none | `license_port` recorded; the base licence must be in `accepted_licenses`; deed must carry the port | `cc-by-sa-3.0-de` with `.../by-sa/3.0/de/` | international licence with ported deed, Openverse ports | T `test_port_of_an_allowlisted_licence_is_admitted_and_recorded`, `test_port_is_admitted_only_when_its_base_licence_is_configured`, `test_openverse_has_no_ports` |
| `Permission` (line 772; R-209) | any non-empty value refuses | a licence-section pointer or the VRT sentence, as plain text or with allowlisted tags, attributes and links; all licence fields must agree; the text is scanned as any other text | `See below`, `see license section`, VRT ticket sentence | any other text, tag, attribute, comment, link or confusable | T `test_permission_boilerplate_is_admitted_when_every_licence_field_agrees`, `test_other_permission_text_stays_refused`, `test_permission_audit_is_not_an_allowlist_of_the_licence_pointer_words` |
| `DeletionReason` (line 772) | non-empty refuses | unchanged: any non-empty value refuses | empty | every non-empty value | T `test_any_deletion_reason_refuses`, `test_empty_deletion_reason_is_admitted` |
| Restrictions, NonFree | refuse | unchanged | none | all | T `test_restrictions_and_non_free_stay_refused` |
| Rendition (R-203, new) | original fetched | thumbnail for an oversize original, bound by URL width, derived height, ceiling, original sha1 and geometry | see Y rendition tests | no `thumburl`, URL not derived from the original, not smaller, above the ceiling, changed pixels; never falls back to the original | Y `test_rendition_refusals`, `test_a_refused_rendition_never_falls_back_to_the_original`, `test_the_decoded_height_may_differ_by_one_pixel_of_rounding` |
| Openverse oversize (R-203) | any size | stored only when the original fits the long side | fitting original | oversize or missing dimensions | Y `test_openverse_*` |

a7 P3 residuals (in `collect_references.py`, tests in T and `_a7`): bracket rule now covers all four bracket categories on either side (`test_any_bracket_category_on_either_side_of_a_c_is_a_copyright_sign`, `test_the_bracket_class_has_every_bracket_category_and_nothing_else`); circled and squared zeros refuse (`test_circled_and_squared_zeros_refuse`, `test_circled_non_zero_numbers_are_still_ordinary`); look-alike version digits fold through a UCD digit table (`test_lookalike_version_digits_*`); N-c comment corrected; `ENCLOSED_BLOCKS` is `safety-bound`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Rendition long side | `collector.rendition_long_side` | `StrictInt` 512-2048, required | example 1536 | Y `test_a_non_default_long_side_moves_the_boundary`, `test_rendition_long_side_refusals`, `test_cli_dry_run_shows_the_rendition_settings` | configurable |
| Delivered long-side ceiling | `collector.rendition_max_long_side` | `StrictInt` 512-4096, not below the long side | example 1920 | Y `test_rendition_max_long_side_refusals`, `test_the_delivered_ceiling_cannot_be_below_the_requested_side`, `test_verify_decoded_size_enforces_the_delivered_ceiling` | configurable |
| Example carries both keys | example YAML | loaded by `load_config` | yes | Y `test_example_profile_carries_the_user_value_and_both_keys` | configurable |
| Metadata-only mode and report path | CLI `--metadata-only`, `--report-file` | both or neither; path inside `data/private/r3-e2e/`, not inside either store | commands below | Y `test_metadata_only_report_path_is_validated_before_any_request`, `test_cli_refuses_inconsistent_flags` | configurable (CLI) |
| Metadata-only caps, pacing, User-Agent | existing `collector.*` (`total_limit`, `per_concept_limit`, `max_total_bytes`, pacing, retries, contact) | unchanged | unchanged | Y `test_metadata_only_applies_the_same_caps`, `..._keeps_pacing_user_agent_and_hosts`, `..._honours_throttling_and_records_the_stop` | configurable |
| Purge scope | `collector.output_directory`, `review.records_file` | containment, links refused, records block | commands below | Y `test_purge_*`, `test_cli_purge_is_a_dry_run_unless_confirmed` | configurable |
| `PURGE_FILES` (`image.png`, `manifest.json`) | none | an entry with any other content refuses the whole purge | n/a | Y `test_purge_refuses_everything_when_one_entry_is_not_the_collectors` | artifact-bound |
| `ORIGINAL_PATH`, `THUMB_PATH`, `THUMB_FORMAT_SUFFIXES`, `DOWNLOAD_HOSTS` | none | exact grammar, host `upload.wikimedia.org` | n/a | Y `test_property_only_the_documented_thumbnail_leaf_is_parsed`, `test_rendition_refusals` | protocol-bound (host: safety-bound) |
| Height tolerance of 1 pixel | none | derived height, +-1 | n/a | Y `test_the_decoded_height_may_differ_by_one_pixel_of_rounding` | protocol-bound |
| `PORT`, `PORT_VERSIONS`, `MACHINE_LICENCE`, `CC0_MACHINE_NAMES`, `OFFICIAL_SUFFIX`, `name_forms` | none | exact grammar | n/a | T port and spelling tests | protocol-bound |
| `GFDL_CATEGORY` and dual-offer name | none | exact category names only | n/a | T `test_gfdl_*` | protocol-bound (dual form: assumption, recorded) |
| `PERMISSION_POINTER`, `PERMISSION_VRT`, `PERMISSION_TAGS`, `PERMISSION_ATTRIBUTES`, `PERMISSION_HREF` | none | full match | n/a | T permission tests | protocol-bound (rendered shape: assumption) |
| `PERMISSION_BYTES` 4000 | none | longer values refuse | n/a | T `test_other_permission_text_stays_refused` | safety-bound |
| `EVIDENCE_TEXT` 300, `EVIDENCE_CATEGORIES` 40 | none | evidence truncated | n/a | Y `test_evidence_is_bounded` | safety-bound |
| `ENCLOSED_BLOCKS`, `SIGN_MARK`, `ENCLOSURE_NAME`, `OVERLAY_NAME` | none | UCD ranges and names | n/a | `_a7`, T a7 tests | safety-bound |
| Hypothesis `max_examples`, seeds | `tests/conftest.py` profiles | n/a | n/a | n/a | test-only |

No hidden default, ignored field or unclassified literal in the changed path; no `defect` row.

### Tests run

All via `.tmp/collector-yield/run.py` (project `.venv`, slot limiter, `-n 2`, `PYTHONNOUSERSITE=1`, import origin asserted):

| Check | Result |
|---|---|
| 12 modules: `test_r3_e2e_{a2,a3,a3_followup,a4,a5,a7,add_review,collector,generator,yield,yield_licences}.py`, `test_e2e_label_tooling.py` | 2861 passed, 1 skipped (55 s) |
| `--hypothesis-profile=explore` on `test_r3_e2e_yield_licences.py`, `test_r3_e2e_a7.py` | 869 passed |
| `ruff format --check` on the 7 changed source files | `7 files already formatted` |
| `ruff check`, `flake8 --isolated --max-line-length 100 --extend-ignore E203,W503` | clean |
| `mypy` strict on `collect_references.py`, `tool_config.py`; mypy on the two new test modules | `Success: no issues found in 2 source files` (both) |
| CRLF scan of the 8 changed files | 0 carriage returns |

`ruff format --check` output after the last edit to the two older test files: `2 files already formatted`.

### Mutants (changed lines, copied tree, focused modules, `-x`, `-n 2`)

| Id | Mutation | Result |
|---|---|---|
| M1 | decoded height tolerance 1 to 9 | killed |
| M2 | `thumb_width >= width` to `>` | killed |
| M3 | API ceiling check removed | killed |
| M4 | decoded ceiling check removed | killed |
| M5 | fitting-original oversize check removed | killed |
| M6 | `DeletionReason` refusal removed | killed |
| M7 | `Permission` boilerplate match removed | killed |
| M8 | GFDL own-category requirement removed | killed |
| M9 | port version 4.0 allowed | killed |
| M10 | digit folding removed | killed |
| M11 | purge size check removed | killed |
| M12 | purge hash check removed | survived at first (the tamper test changed the size too); added `image byte flipped, same size` row, then killed |
| M13 | purge exact-content check weakened | killed |
| M14 | metadata report inside stores allowed | killed |

Baseline of the mutant tree: 871 passed, 1 skipped. Script and per-mutant outputs: `.tmp/collector-yield/mutants.py` and `reports/` (removed at cleanup; the table above is the record).

### Final SHA-256

`collect_references.py` f1ae9565dc74567ea072328168d22439bf5943efc533443ffae74b4259b81753; `tool_config.py` fddf2d0f7a38d6acfd4bc743a5d6309ee7e5aa5fc42d55f8728b93e34e1a11fb; example YAML 53492ae6405a30c17143b87d4a585088015989216169e193bcd0c45600958bcd; `test_r3_e2e_yield.py` e0735e049e5256ff1544660ee2c01568097069e027acdfbc33cb023de45eb079; `test_r3_e2e_yield_licences.py` c9a2caa6d94e192d22566a0868b87a9369fe7aecaa30e128b5bdf04f27fd28d6; `test_r3_e2e_collector.py` b7f0f86a436f24784cda94f991e36b41e1097f5a5e4b214a8e256f3ea5542283; `_a2` c01bcb5f864e3b7926af449e207781fdcab70b37b07ac3e50c15afab01aaed74; `_a3` e42dc8291eb937995cc4bbd0dd887bc7fdbd4a6669e00513b0a7d709456da98f; `_a4` deb7ba604843cc030bc8d48d4dcf94e73dde4b51bba99cb6f09c5daa96cf71fb; `_a7` 0709aaaec708552e26c88932ddf324d7931f4c9e8ec13c7577d42d59e105ecd8.

### Not run

| Item | Reason |
|---|---|
| Live `--metadata-only`, live collection, any API call | no network on this machine; PM runs them (commands below) |
| Real-symlink purge test | skipped here because the account may not create symbolic links (`os.symlink` fails); `test_purge_refuses_an_entry_that_reports_as_a_link` covers the same refusal with a stand-in |
| Full repository suite, Windows/Ubuntu CI | worktrees never run the full suite |
| Replay of a7 mutants | a7 targets unchanged by this task except the four P3 lines, which have their own tests |
| Reviewer mutants | reviewer task |

### PM commands

Run from the worktree root in PowerShell (set `$root`, `$python`, the project env and `PYTHONPATH="$root/src"` as in the closed collector task, "PM commands").

1. Add `rendition_long_side: 1536` and `rendition_max_long_side: 1920` to the local YAML, and every base licence the ports need (for example `CC-BY-SA-3.0`) to `accepted_licenses`.
2. Dry run (config check, shows both rendition keys):
   `& $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --dry-run`
3. Metadata-only live run (network, no download, no quarantine write; `status` complete or incomplete, exit 2 when incomplete):
   `& $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --metadata-only --report-file data/private/r3-e2e/metadata-only-report.json`
   Read `rejections[*].site`, `excerpt` and `rights` in the report to verify each narrowing before any download.
4. Quarantine purge dry run (lists entries; refuses the whole purge on anything not collector-bound or while review records exist):
   `& $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --purge-quarantine`
5. Purge (deletes only `image.png` and `manifest.json` of each listed entry and its directory; keeps `collection-report.json`):
   `& $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --purge-quarantine --confirm-purge`
6. Re-collection dry run: command 2. Live run (after review of the metadata report):
   `& $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml`
   then `review_references.py review --dry-run`, as in the closed task.

## Handoff

- **Current status:** READY FOR REVIEW. CPU/source only; nothing committed, nothing running, scratch removed.
- **What was already done:** implementation, tests, 14 mutants, lint, types, the affected test modules; the PM commands are above.
- **What the next agent must do:** review the diff of `collect_references.py` and the two new test modules (reviewers: rendition binding, Permission audit, GFDL offer, purge); then the PM runs commands 2-4, reads the metadata report, decides the unnarrowed sites from real shapes, purges and re-collects; the accepted attempt updates README/docs/notes/`implementation-notes.md`/lessons once.
- **What must not be repeated:** the a7 Unicode sweep; a download before the metadata report is reviewed; admitting a site without a recorded field shape.

## a2 (Claude Sonnet 5.5, `sonnet-implementer-medium`): review fixes and docs

Brief: `.tmp/codex-prompts/r3-collector-yield-a2-sonnet.md`. Requirements R-203..R-209. Current status: READY FOR DELTA REVIEW (CPU/source only; nothing committed, nothing running).

### Configuration impact (a2)

`collector.report_directory` (new, required `StrictStr`, `CollectorConfig`; `validate_paths` requires it inside the private area and apart from quarantine, approved, generated, records and the add-review paths). Example YAML carries it. The ignored local YAML must gain it (not touched).

### Changes

| Item | Change | Tests (`test_r3_e2e_yield_a2.py` unless noted) |
|---|---|---|
| F-1 (P2) | `RefusalError.field` and `.context`; `scan_field` (ext loop, categories, title, Openverse record keys), `refuse_at`/`locate_text` (multi-licence, other-licence, unreconciled CC claim and URL), `keyed_leaves` (policy check path), field on Permission and DeletionReason; title scanned in `commons_candidate` before `Candidate`; `bounded` keeps list-valued fields as bounded lists; report entries gain `field`, `context` | one test per site: `test_non_rights_extmetadata_refusal_*`, `test_the_text_window_is_bounded_*`, `test_whole_evidence_regex_sites_*` (2), `test_category_sites_*`, `test_title_refusal_*`, `test_policy_refusal_*`, `test_rights_field_refusals_*`, `test_openverse_refusal_*`, `test_list_valued_restrictions_*` |
| N-1 | `PORTS` allowlist replaces any-two-letters; used in `license_identity` and `machine_identity` | `test_the_port_allowlist_*`, `test_a_licence_element_or_unknown_code_is_not_a_port`, `test_license_identity_refuses_*`, `test_a_listed_port_*` |
| N-9 | metadata-only report has no `hard_cases` | `test_metadata_only_report_has_no_hard_cases` |
| N-6 | `collector.report_directory`; report must be a new file inside it; exclusive create (`create_json`) | `test_a_report_*`, `test_an_existing_report_*`, `test_a_non_default_report_directory_*`, `test_the_report_directory_setting_*`, `test_the_default_report_directory_*` |
| N-5 | correction below | n/a |
| Docs | `scripts/r3_e2e/README.md`, `docs/note/r3-e2e-acquisition-and-generation.md` and its index row, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` | n/a |

Older tests changed (N-5, corrected list; a1 listed only two): in a1, `_a2::test_total_stored_cap_before_write` (matching API sha1), `_a3::test_rights_sibling_refusal_before_binary` (no `License=CC-BY-4.0`), the three CC0 `UsageTerms` refusal rows dropped from `_a4` (R-204) and two `_a7` tests edited. In a2: `test_r3_e2e_yield.py::test_a_malformed_record_is_reported_without_rights` (entry gains `field`, `context`), the `REPORT` constant (now inside the report directory) and `test_metadata_only_applies_the_same_caps` (second run writes another report file).

Sibling sweep of the bug class (decision-site evidence lost across a loop or validator boundary): all `RefusalError`/`ToolError` raises in the scan paths were listed. Fixed: ext loop, category names, title, Openverse keyed scan, regex sites, policy check, Permission, DeletionReason. Kept as reason-only (the report's `rights` block already shows the field and value): `invalid_machine_license`, `license_metadata_mismatch`, `usage_terms_mismatch`, `rights_flag_mismatch`, `nonfree_rights`, `missing_or_nonempty_restrictions`, `unknown_rights_field`, `invalid_categories`, `license_url_mismatch`.

### Research evidence (a2)

| Question | Source (read 2026-10-09) | Raw or summary | Finding | Class |
|---|---|---|---|---|
| CC jurisdiction port codes | CC wiki Jurisdiction_Database and Jurisdiction_Database/Research, creativecommons.org/licenses/by-sa/3.0/, GitHub cc-legal-tools-data listing | summary | none lists the URL codes; the DB page says no new ports for 4.0 | documented (absence) |
| Same | Wikipedia "Creative Commons jurisdiction ports" | summary | list of 57 jurisdictions incl. England and Wales, Scotland; codes derived as ISO 3166-1 alpha-2 plus `uk`, `scotland` | secondary plus assumption |
| Region shape in machine names | CommonsMetadata `LicenseParser.php` (master) | summary | any two word characters or `scotland`; no region list | source-verified |

I could not reach a primary list of the codes. Residual: a real port missing from `PORTS` is refused (yield cost, never a wrong licence).

### Configuration audit (a2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Report directory | `collector.report_directory` | `StrictStr`, required; inside private area, no overlap with stores, records, add-review paths | example `data/private/r3-e2e/reports` | `test_a_non_default_report_directory_moves_the_boundary`, `test_the_report_directory_setting_is_validated`, `test_the_default_report_directory_validates_and_is_required` | configurable |
| Report is a new file | CLI `--report-file` | refuses outside the directory or existing file | n/a | `test_a_report_outside_*`, `test_an_existing_report_is_never_overwritten`, `test_a_report_created_during_the_run_is_not_overwritten` | configurable (CLI) |
| `PORTS` / `PORT_CODES` | none | exact allowlist | n/a | `test_a_licence_element_or_unknown_code_is_not_a_port`, `test_license_identity_refuses_*` | protocol-bound (list is an assumption, recorded) |
| `EVIDENCE_TEXT` 300, `EVIDENCE_CATEGORIES` 40 (now also window and list bounds) | none | truncation | n/a | `test_the_text_window_is_bounded_*`, `test_list_valued_restrictions_*` | safety-bound |
| `MULTI_LICENCE_SIGNAL`, `OTHER_LICENCE_TOKEN` | none | regexes moved to module level, unchanged | n/a | existing yield and a5 tests | protocol-bound |

No hidden default, ignored field or unclassified literal; no `defect` row.

### Tests run (a2)

Through `.tmp/collector-yield-a2/run.py` (project `.venv`, slot limiter, `-n 2`, import origin asserted): 13 modules (`test_r3_e2e_{a2,a3,a3_followup,a4,a5,a7,add_review,collector,generator,yield,yield_a2,yield_licences}.py`, `test_e2e_label_tooling.py`): 2936 passed, 1 skipped (symlink test). `ruff format --check`: `4 files already formatted` (changed source and test files); `ruff check`: `All checks passed!`; flake8 (`--isolated --max-line-length 100 --extend-ignore E203,W503`): clean; mypy (`--explicit-package-bases`, `MYPYPATH=src;.;tests/unit`) on `collect_references.py`, `tool_config.py`, the new test module: `Success: no issues found in 3 source files`. Hypothesis `explore` profile: not_run (no property changed).

### Mutants (a2; copied allowlisted tree, focused modules, `-x`, `-n 2`)

M1 scan_field drops field; M2 regex sites never locate; M3 title pre-scan removed; M4 machine port allowlist removed; M5 identity port allowlist removed; M6 report-directory check removed; M7 exclusive create replaced by overwrite; M8 list evidence dropped; M9 policy field dropped; M10 hard cases computed in metadata-only: 10 of 10 killed.

### Final SHA-256 (a2)

`collect_references.py` 760df73f65ed351fec6115a90f95d09ef4d4c55aefe0cc5349542672f84cf8c2; `tool_config.py` 39051eeafbbe79419daee54f2dc5ea58618584c4230c753cdc0ea22bbf31c132; example YAML f7b325de94bccc1ad542f19912ff10708b693d4475d31195a0cbb52099edbbd9; `test_r3_e2e_yield.py` e232ca6ce2db368407eb96f42ff258cb856b75d208ae1995c3c3a724ca95e6db; `test_r3_e2e_yield_a2.py` 19ddd7301a35ca582e49f62075e6a55affee233141c78357a1a8b1e084da25e6.

### Not run (a2)

Live `--metadata-only` and collection (no network by brief); full repository suite; Windows/Ubuntu CI; Hypothesis `explore`; real-symlink purge test (skipped here).

### Residuals recorded, not fixed (per brief)

N-2 (EXIF-rotated renditions refused fail-closed after download), N-3 (Permission `class`/`id`/`rel` scanned against licence vocabulary only), N-4 (PM deletes `needs-user-label-manifest.json` before purge; purge dry run briefly creates `.collector.lock`), N-7 (`iiurlwidth` renders up to 50 thumbnails per call; throttling risk unverified), N-8 (stored long side up to the 1920 ceiling), Gemini P3 free-text port and dual-offer wording.

### PM commands (a2 delta)

Add `report_directory: data/private/r3-e2e/reports` to the local YAML, then command 3 of a1 with `--report-file data/private/r3-e2e/reports/metadata-only-report.json` (a new file per run; pick another name for a rerun).

### Handoff (a2)

- **Current status:** READY FOR DELTA REVIEW.
- **What was already done:** all five fix items and docs; tests, lint, types, 10 mutants.
- **What the next agent must do:** delta review of the F-1 sites, `PORTS`, `create_json` and the report-directory validation; then the PM runs the live metadata-only report and decides the unnarrowed sites.
- **What must not be repeated:** the a7 Unicode sweep; a download before the metadata report is read; widening a site without a recorded field shape; trusting `PORTS` as a primary list.

## a3 (Claude Sonnet 5.5, `sonnet-implementer-high`): over-refusal found by the live metadata-only run

Brief: `.tmp/codex-prompts/r3-collector-yield-a3-sonnet.md`. Requirements R-114, R-179, R-203, R-204, R-207..R-209; user decision 226. Current status: READY FOR DELTA REVIEW (CPU/source only; nothing committed, nothing running; effort level was not stated to me).

### Configuration impact (a3)

`collector.accepted_licenses` (existing, validated by `tool_config.LICENSES`, which already holds CC0 and CC BY / BY-SA 1.0-4.0; `tool_config.py` is unchanged, same SHA-256 as a2). The example profile now lists the decision-226 set. No new setting. The ignored local YAML must replace its list with the same nine values (PM; not touched).

### Research evidence (a3)

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Template shapes in Permission | stored report `data/private/r3-e2e/reports/metadata-20261009a.json`, 399 `permission` rejections | raw heads (300 chars) | 211 responsive div, 72 `FlickrReview` table, 25 `licensetpl` tables (23 CC0), 91 plain text or other markup; every value is cut at 300 characters | observed |
| Upload URL shape | same report, `url` of every record | raw | `?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original` | observed |
| Thumbnail host | same report, `src` of icon images inside Permission markup | raw | `https://thumb.wikimedia.org/wikipedia/commons/thumb/...` | observed for markup; for the API `thumburl` it is reasoned (see item 5) |
| `utm_content=thumbnail` on `thumburl` | none | n/a | assumed from the parser-output tag | assumption |
| Licence-template sentences and the Flickr review sentence | CC BY / BY-SA deed text from memory | summary | the tails of every template fixture are SYNTHETIC; the audit refuses any other sentence | assumption |
| Marker classes `licensetpl_short/long/link/attr_req/link_req` | Commons:Machine-readable_data as read in a1 (not re-read in a3: no network) | summary | identity markers | documented (recalled) |

The first live run with `PERMISSION_EVIDENCE` (8000 characters, a refusal keeps the whole value) must confirm or correct the sentences and the thumbnail query; until then item 2 is verified against fixtures only.

### Fixes (bug class and sibling sweep)

| # | Class and cause | Change | Tests (`test_r3_e2e_yield_a3.py` unless noted) | Sibling sweep |
|---|---|---|---|---|
| 1 | A natural-language word that is also an element code was a licence claim: `ELEMENT_RUN_WORDS` held only `sand` | `by` added (comment states why) | admitted at 7 Commons sites (description, object name, artist, credit, attribution, category, title) and 3 Openverse sites (title, creator, tag) for 9 licences x 16 prose forms; refused neighbours (27 forms: `by NC`, `by-nc`, `by-sa`, `bync`, `by4`, `by 4.0`, `CC BY-NC 2.0`, ...) at every site; 2 properties | `sa nd nc zero 2nd cc pd` still refuse (pinned in `test_other_element_words_stay_refused`); old a5/a2 pins edited: lone `BY` row, small-capital `by`, 3 over-refusal rows, `marked with CC BY 4.0` attribution (now admitted: only the own licence), two a2 rows |
| 2 | Permission carried a rendered licence template that no sentence-level rule can read | allowlist audit of the markup (`permission_refusal`, `template_verdict`, `_TemplateAudit`): only licence units (`licensetpl` at top level, or `table#FlickrReview`); each unit needs an identity marker equal to the file's own licence (`names_licence` / `same_licence`), all text must reduce to the reconstructed sentences after the own name is replaced, a Flickr unit must state `was confirmed to be licensed under the terms of` its own licence; attributes, CSS, addresses (own deed only for creativecommons.org), comments, declarations, depth (24) and size (16000) are allowlisted; refusal site `permission_template` carries the reason and the whole value | 59 refusal rows, each with the part of the audit that must refuse (`REASON_OF`); admitted: responsive div x 8 licences, doubled unit, CC0 table, Flickr review x 4, both together, end-to-end collect; CSS words; 2 properties (any added words, any added restriction word or sign) | found and fixed while testing: placeholder words typed into a value (`ownmention`, `nameslot`) now refuse; signs (copyright, trade mark, licence symbols) no longer vanish as punctuation (`TEMPLATE_UNLISTED_CHARACTER`); page addresses are scanned as text; `import` and `content` CSS words no longer over-refuse |
| 3 | `license_not_configured` had no field or context | `not_configured()` -> site `license_allowlist`, field `extmetadata.License` (Commons) or `license` (Openverse), context `<code> is not in collector.accepted_licenses`; example YAML lists CC0-1.0 and CC-BY / CC-BY-SA 2.0, 2.5, 3.0, 4.0 | example equals decision 226; each of the 9 admitted by the example, refused when unlisted (both APIs), a one-licence profile admits only that one; NC/ND/PDM/GFDL/5.0 cannot be configured | `tool_config` already refused unsupported identities |
| 4 | The metadata-only branch appended every hit to the concept list while the count came from a set (the stored counts are right: 31 unique; only the lists repeat) | append once per concept | repeated record once, the concept limit not consumed by a repeat, the same URL in two concepts stays in both, a download run fetches a repeat once | download path already deduplicated by hash |
| defect from item 5 | Commons rendition and download URLs: `upload.wikimedia.org` only and no query at all; live URLs carry the referrer query and thumbnails come from `thumb.wikimedia.org` | `ORIGINAL_HOSTS`, `THUMBNAIL_HOSTS`, `UPLOAD_QUERY`; `Candidate` validates the host by kind; a rendition refusal keeps both URLs (`rendition_url`) | live-shaped URLs (end-to-end, reload), 13 refusal rows (wrong `utm_content`, extra query, wrong source, thumb-host original, other hosts), candidate revalidation, `OfficialClient` accepts the thumbnail host for images only, a property over queries | URLs of earlier fixtures (no query) stay valid |
| evidence | concepts failed with no reason; `invalid_candidate` had no rule | concept `failure` (ToolError text or exception type, never a message) and `detail` (validator rule or `field:type`) | `test_a_failed_concept_records_why_without_the_message`, `test_an_invalid_candidate_names_its_validation_rule` | n/a |

### Item 5: diagnosis (one row each)

| Category | Count | Verdict | Evidence |
|---|---|---|---|
| `invalid_machine_license` (`pd`) | 697 | correct refusal | public domain is excluded (R-179); every record has `License: pd` |
| `unapproved_host` | 204 | DEFECT, fixed in a3; unverified until the next live run | all 204 are accepted-licence files; no URL is stored. Only `imageinfo.url` (host `upload.wikimedia.org`, observed on every admitted record) and the oversize `thumburl` are host-checked after admission, and the old set held only the upload host while Commons serves thumbnails from `thumb.wikimedia.org` (observed in markup) |
| `invalid_rendition_url` | 17 | DEFECT, fixed | old code refused any query; the observed original URL always has one |
| Openverse `consecutive_throttle_limit` | 1 stop (concept e2e-058) | needs next-run evidence | the stop is `max_consecutive_throttles` (3) consecutive 429/503 at `requests_per_second` 1.0; the report has no request log. Pacing or limit changes are configuration choices for the PM |
| `License migration` categories | 63 | needs user decision (fail-closed today) | all in hidden `Categories`, e.g. `GFDL`, `CC-BY-SA-3.0,2.5,2.0,1.0`, `License migration redundant` on cc-by-sa-3.0 (56), cc-by-sa-4.0 (5), cc-by-2.5 (2) files. They are GFDL plus CC BY-SA multi-licensing history; the a1 GFDL rule admits only exact category names, not the migration marker |
| NEW: concepts `failed` | 11 of 12 | needs next-run evidence, high yield impact | status `failed` means an exception escaped the per-concept `try` (a ToolError from `client.search`, or a non-rejection error); the a1 report kept no reason. Candidates (unverified): `invalid_continuation` for an `iicontinue` key, `permanent_http_error`, `payload_too_large`, or an Openverse request refused outright. The new `failure` field names it |
| NEW: non-raster files | not counted | residual, not fixed | `mime` is not requested, so svg/gif/webm files are admitted in metadata-only and refused only at download |

### Replay (offline, over the stored report; replay evidence, not a live run)

Script and output: `.tmp/collector-yield-a3/replay.py`, `replay-output.txt` (SHA-256 BA0E2ED080DD98D9558FFF5875F6DF0010DE135C7910FD24763BBC768BC8D112). The stored records hold 300-character values, so only some sites replay; a pass is an upper bound (later sites were never reached).

| Reason | Records of decision-226 licences | Result today |
|---|---|---|
| `element_run` with `by` | 601 records on 445 files (categories 348, description 178, attribution 32, credit 24, object name 10, artist 9) | 594 no longer refuse at the site; 7 refuse for another claim in the same text (3 copyright sign, 2 `attribution`, 1 `rights reserved`, 1 `nd`) |
| `element_run` other | 6 (`sa` 3, `2nd` 2, `zero` 1) | still refused (pinned residual) |
| `license_not_configured` | 64 (cc-by-sa-3.0 54, cc-by-3.0 6, cc-by-sa-2.0 4) | all pass the licence check (all reached it) |
| `unapproved_host` 204, `invalid_rendition_url` 17 | no URL stored | not replayable |
| `permission` | 399: 211 responsive div, 72 Flickr review, 25 template tables, 91 plain | 0 replayable (all cut at 300); 308 are template heads whose outcome the next report decides; the 91 plain sentences stay refused by design |
| duplicate list entries | 3 concepts, 9 extra of 40 listed (31 unique) | lists fixed; counts were right |

The brief's "153" does not match the report: it holds 601 lone-`by` records on 445 files.

### Configuration audit (a3)

| Value or behaviour | Config path | Validation | Example | Override or failure test | Class |
|---|---|---|---|---|---|
| Accepted licences | `collector.accepted_licenses` | `tool_config.LICENSES` allowlist | decision-226 list | `test_every_decision_226_licence_*`, `test_an_unlisted_licence_*`, `test_a_profile_listing_only_one_*`, `test_nc_nd_and_other_licences_cannot_be_configured` | configurable |
| `ORIGINAL_HOSTS`, `THUMBNAIL_HOSTS`, `DOWNLOAD_HOSTS` | none | exact host sets in `public_url` | n/a | `test_upload_url_refusals`, `test_the_candidate_revalidates_its_hosts_*`, `test_the_download_client_accepts_the_thumbnail_host_only_for_images` | safety-bound (Wikimedia hosts are the approved source) |
| `UPLOAD_QUERY` | none | full match, kind compared | n/a | `test_upload_url_refusals`, `test_property_only_the_referrer_tag_*` | protocol-bound (observed; the thumbnail form is an assumption) |
| `ELEMENT_RUN_WORDS` | none | word set | n/a | item 1 tests | protocol-bound |
| `PERMISSION_EVIDENCE` 8000 | none | truncation bound | n/a | `test_evidence_is_bounded`, `test_template_refusal_evidence_reaches_the_report` | safety-bound (report size) |
| `TEMPLATE_BYTES` 16000, `TEMPLATE_DEPTH` 24 | none | refusal above | n/a | `oversize`, `deeply nested`, `flickr oversize` rows | safety-bound |
| `TEMPLATE_TAGS`, `_ATTRIBUTES`, `_MARKERS`, `_CSS`, `_URL`, `_PAGE_HOST`, `_IMAGE_HOSTS`, `_CLASS_FOREIGN`, `_UNLISTED_CHARACTER`, `_RESERVED` | none | allowlists | n/a | the 59 refusal rows and the CSS tests | safety-bound |
| `LICENCE_SENTENCES`, `ICON_TEXTS`, `FLICKR_SENTENCES`, `FLICKR_CONFIRMED`, `TEMPLATE_DATE` | none | whole-sentence match | n/a | admitted fixtures and `REASON_OF` rows | protocol-bound **by assumption** (reconstructed; residual until the live report) |

No hidden default, ignored field or unclassified literal; no `defect` row beyond the two fixed above.

### Tests run (a3)

Through `.tmp/collector-yield-a3/run.py` (project `.venv`, slot limiter, `-n 2`, import origin asserted to be the worktree): the 13 modules of a2 plus the new `test_r3_e2e_yield_a3.py` (3411 tests): 6335 passed, 1 skipped (symlink test), 62 s. Hypothesis `explore` (2000 examples) on the 5 new properties: passed (the new properties carry no explicit settings so the profile controls them). `ruff format --check`: `6 files already formatted`; `ruff check`: `All checks passed!`; flake8 (`--isolated --max-line-length 100 --extend-ignore E203,W503`): clean; mypy strict (`--explicit-package-bases --namespace-packages --ignore-missing-imports`, `MYPYPATH=src;.;tests/unit`) on `collect_references.py`, `tool_config.py` and the new module: `Success: no issues found`. Carriage returns in the 7 touched files: 0.

### Mutants (a3; copied allowlisted tree, new module with `-x`, `-n 2`; `mutants.py`, output `mutants-output.txt`)

M1 lone-`by` exemption removed; M2 `utm_content` kind not compared; M3 thumbnail host removed; M4 repeated URL appended again; M5 marker-name check removed; M6 Flickr confirmation not required; M7 Commons `accepted_licenses` check removed; M8 unlisted symbols stay punctuation; M9 placeholder words allowed in text; M10 page-address text not scanned: 10 of 10 killed (baseline 3403 passed). The CSS regex and the 8000-character context were changed after the run and are covered by tracked tests only (`not_run` as mutants).

### Final SHA-256 (a3)

`collect_references.py` c71fd2644bfaf4eb50a68a1b93633ca0cb2ff6edfbd62574579a44c9bb59f045; `tool_config.py` 39051eeafbbe79419daee54f2dc5ea58618584c4230c753cdc0ea22bbf31c132 (unchanged); example YAML 3ab8e0f7ad52808b96f6a2221b9f4016c14f12a137d157da87cac3f70167589f; `test_r3_e2e_yield_a3.py` b4ef1587f7b85a031aa76e2434982e90ccdbae894220c67b229b5c813b96f05c; `test_r3_e2e_a5.py` 7f326c35a053656d53cc6b522461a4abd5b6cc6c3bf812441a14d18b93566c9b; `test_r3_e2e_yield.py` 8a6938e7c9873dcbf783b5af9552a71312b184784ff969ccb0321a44385b3df3; `test_r3_e2e_yield_a2.py` 05f9f37a257a1aa5ac0cb1bbe6aeaa53c5313474a014de10e3dcbafa1b047008.

### Not run (a3)

Live `--metadata-only` and collection (no network by brief); full repository suite; Windows/Ubuntu CI; Hypothesis `explore` on the older property modules (their explicit settings pin the profile, and the changed rows were re-run in the normal run); item 2 against real full Permission values (cut at 300 in the stored report); the `thumb.wikimedia.org` and `utm_content=thumbnail` assumptions.

### Residuals recorded, not fixed

Template prose for CC0, ported licences (country names) and GFDL units is not reconstructed, so those units refuse; a Flickr licence name inside a link refuses; `policy_check` still scans Permission, so a real value with `people` or `logo` in an address or file name refuses as `prohibited_metadata`; lone `sa`, `nd`, `nc`, `zero`, `2nd` in plain prose, copyright sign in Attribution or Artist, `attribution` / `rights reserved` words; a `#CCF`-style colour in CSS is allowed only inside the CSS grammar; 8000-character Permission evidence can enlarge a report (up to about 3 MB for 400 refusals).

### Handoff (a3)

- **Current status:** READY FOR DELTA REVIEW.
- **What was already done:** items 1-4, the rendition host and query defect, the evidence fields, item 5 diagnosis, replay, tests, lint, types, 10 mutants.
- **What the next agent must do:** delta review of `_TemplateAudit`, the sentence regexes, the `UPLOAD_QUERY` assumption and the item 1 exemption; then the PM updates the local YAML list and runs a live `--metadata-only` run to read the 8000-character Permission values and the concept `failure` reasons.
- **What must not be repeated:** the a7 Unicode sweep; a download before the new metadata report is read; admitting a template whose prose was not observed; fixtures with query-free upload URLs (copy URLs from live reports).

## a4 (Claude Sonnet 5.5, `sonnet-implementer-high`): Openverse page size and per-source HTTP failures

Brief: `.tmp/codex-prompts/r3-collector-yield-a4-sonnet.md`. Requirements R-114, R-179, R-203, R-207..R-209, R-230. Current status: READY FOR REVIEW (CPU/source only; nothing committed, nothing running; effort level was not stated to me). The Gemini a3 review left nothing to fix.

### Configuration impact (a4)

| Setting | Schema / source | Profile |
|---|---|---|
| `collector.openverse_page_size` (new, required) | `CollectorConfig`, `StrictInt`, 1..`OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE` (20) | example `20` |
| `collector.page_size` (existing, now the Commons `gsrlimit` only) | `StrictInt`, 1..`COMMONS_MAX_PAGE_SIZE` (50), unchanged value range | example `50` |

The ignored local YAML must gain `openverse_page_size: 20` (PM; not touched). The local `page_size: 50` stays valid for Commons.

### Research evidence (a4)

| Question | Source (read 2026-10-10) | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Openverse anonymous page size and depth | `WordPress/openverse` `api/api/constants/restricted_features.py`, last changed by commit `e0c29511cf7f2cb7c488db708134e095f86b8531` (2024-05-29, PR #4372); `main` at read time `c815ba4942a3d53cb687d51121f7d44caec7b7e3` | summary of the fetched file (line numbers are counted by the fetch tool, approximate) | `MAX_PAGE_SIZE`: anonymous 20 (about line 56), authenticated 50, privileged 240; `MAX_RESULT_COUNT`: anonymous `12 * MAX_PAGE_SIZE.anonymous` = 240 (about line 70), authenticated the same, privileged `20 * 240` | source-verified (summary) |
| Error on exceeding either | same repo, `api/api/serializers/media_serializers.py`, last changed by commit `af38397940169ac83ae1ece9b5da9c63e078b1bd` (2024-12-16); `PaginatedRequestSerializer` (about line 45), `validate_page_size` (about 73-96), `validate` (about 121-150) | summary | a non-privileged request above the page-size limit, or with `page * page_size` above the depth, raises DRF `NotAuthenticated` ("page_size may not exceed 20 for anonymous requests"; "pagination depth may not exceed 240 ..."); the field default is the anonymous maximum | source-verified (summary) |
| HTTP status of that error | Openverse OpenAPI schema (401 example body "Authentication credentials were not provided."), PM read 2026-10-10; make.wordpress.org post of 2022-06-17 (401 for an anonymous `page_size` above 20, release v2.5.5) | PM note and search summary | 401 documented; DRF can turn `NotAuthenticated` into 403 when no authenticate header exists and the exception handler (`api.utils.exceptions.exception_handler`) was not read | documented, status code not source-verified; so 401 and 403 are both a source refusal |
| Commons search limit | MediaWiki `includes/Api/SearchApi.php` (master): `limit` `PARAM_MAX = ApiBase::LIMIT_BIG1`; `ApiBase.php`: `LIMIT_BIG1 = 500`, `LIMIT_SML1 = 50` | summary | `gsrlimit` itself allows 500 without `apihighlimits` | source-verified (summary) |
| Commons thumbnails per call | `includes/Api/ApiQueryImageInfo.php` (master): `TRANSFORM_LIMIT = 50`, files past it continue via `iicontinue` | summary | the request asks `iiurlwidth` for every file, so 50 is the effective per-call ceiling; the existing bound is kept and named | source-verified (summary) |
| Anonymous rate limits | `api/conf/settings/rest_framework.py` defaults (`THROTTLE_ANON_BURST` 5/hour, `THROTTLE_ANON_SUSTAINED` 100/day) | summary | repository defaults; the production values were not read, so no pacing change | documented, not applied |

I could not obtain the files raw with line numbers (the fetch tool summarises), so file, commit and the approximate lines are the citation. The two numbers (20, 240) are each confirmed by two independent fetches of the same file, and by the 2022 post for 20.

### Fixes (bug class and sibling sweep)

| # | Class and cause | Change | Tests (`test_r3_e2e_yield_a4.py` unless noted) |
|---|---|---|---|
| 1 | One shared parameter bounded by the larger API's limit: `page_size: 50` reached the anonymous Openverse API, which answers a deeper size with an auth error | `openverse_page_size` (required, 1..20); `page_size` is the Commons value only (1..50, named constants in `tool_config`); Openverse is never asked for a page with `page * size` above 240 (loop guard `OPENVERSE_ANONYMOUS_MAX_DEPTH`) | `test_wikimedia_and_openverse_pages_carry_their_own_size`, `test_openverse_page_size_above_the_anonymous_limit_is_refused`, `test_commons_page_size_above_its_limit_is_refused`, `test_example_profile_declares_both_sizes_within_their_limits`, `test_openverse_is_never_asked_beyond_the_anonymous_depth`, property `test_property_no_requested_page_exceeds_the_depth`; `_collector::test_api_parameter_contract_and_retry_after_limits` (changed), `OVERRIDES` row |
| 2 | Failure detail lost at the raise site | `HttpFailureError` (a `ToolError`, same message as before) carries source, numeric status and site (`search`, `image`); `detail()` returns only those three | `test_a_permanent_status_names_source_status_and_site_only`, `test_the_site_follows_the_kind_of_request`, `test_a_redirect_is_a_failure_with_its_own_reason_and_status`, `test_recorded_failures_never_contain_the_query_url_email_or_body` |
| 3 | A source-level failure aborts the whole concept (second source, remaining queries) | search handler: 401/403 -> `source_stops[api] = "source_access_refused"` for the run; any other 3xx/4xx -> `query_refused`, that query only; both append `http_failures` (`prompt_id`, `source`, `status`, `site`, `query_index`, `effect`) to the report and the concept; the query text is never recorded, only its index. A failed request admits nothing | `test_openverse_access_refusal_keeps_the_wikimedia_admissions` (401, 403), `test_wikimedia_access_refusal_keeps_the_openverse_results`, `test_a_refused_query_skips_only_that_query` (400, 404, 410, 422, 451), `test_a_refused_query_does_not_stop_the_later_queries_of_the_other_source`, `test_metadata_only_run_survives_an_openverse_refusal_and_reports_it`, `test_a_replay_double_raising_the_failure_is_handled_like_the_client` |
| 4 | Image-site status | decision: a permanent status while fetching one image skips that file (it was already caught per record; now the rejection carries `http` = source, status, `image`), never the concept and never the source: the image host is a different origin from the API and one missing or forbidden file says nothing about API access. No source stop, no `http_failures` event | `test_an_image_status_skips_the_file_and_keeps_the_concept` (401, 403, 404, 410), `test_an_image_redirect_is_a_skipped_file_with_its_status` |

Sibling sweep: every `ToolError` that `client.search` can raise was listed: `network_disabled`, `contact_placeholder`, `invalid_acquisition_source`, `unapproved_host` and `unsafe_url` (configuration or programming errors, must stay loud), `request_queue_timeout`, `retries_exhausted` (5xx or transport), `payload_too_large`, `invalid_api_response`, `invalid_continuation`, `redirect_refused`/`permanent_http_error` (fixed here), `SourceStoppedError` (already isolated). Only the HTTP-status class is isolated, as the brief asks; the transient and payload classes still end the concept as `failed` (pinned by `test_the_other_search_errors_still_fail_the_concept`) and are a residual below.

### Configuration audit (a4)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Openverse results per page | `collector.openverse_page_size` | `StrictInt` 1..20, required | example `20` | `_collector::test_every_configuration_override` (10) and `_refusal`; `test_openverse_page_size_above_the_anonymous_limit_is_refused`; `test_wikimedia_and_openverse_pages_carry_their_own_size` (7 reaches the URL) | configurable |
| Commons results per page | `collector.page_size` | `StrictInt` 1..50, required | example `50` | `_collector::test_every_configuration_override` (25) and `_refusal`; `test_commons_page_size_above_its_limit_is_refused`; same URL test (`gsrlimit`) | configurable |
| `COMMONS_MAX_PAGE_SIZE` 50 | none | bound of `page_size` | n/a | `test_the_documented_anonymous_limits_are_the_validation_bounds`, mutant M10 | protocol-bound |
| `OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE` 20, `OPENVERSE_ANONYMOUS_MAX_DEPTH` 240 | none | bound of `openverse_page_size`; depth guard in the page loop | n/a | same test, `test_openverse_is_never_asked_beyond_the_anonymous_depth`, property, mutants M2, M3, M12 | protocol-bound (anonymous access is a safety choice; no credential is added) |
| `SOURCE_REFUSAL_STATUSES` {401, 403} | none | which statuses stop a source | n/a | `test_openverse_access_refusal_keeps_the_wikimedia_admissions`, M4, M5 | protocol-bound |
| Existing `max_pages_per_query`, retries, pacing | unchanged | unchanged | unchanged | unchanged | configurable |

No hidden default, ignored field or unclassified literal; no `defect` row.

### Tests run (a4)

Through `.tmp/collector-yield-a4/run.py` (project `.venv`, slot limiter, `-n 2`, import origin asserted to be the worktree): new module 54 passed; the 14 collector modules plus `test_e2e_label_tooling.py`: 6391 passed, 1 skipped (symlink test), 65 s; the new module under `--hypothesis-profile=explore`: 54 passed. `ruff format --check`: `4 files already formatted` (`collect_references.py`, `tool_config.py`, `test_r3_e2e_yield_a4.py`, `test_r3_e2e_collector.py`); `ruff check`: `All checks passed!`; flake8 (`--isolated --max-line-length 100 --extend-ignore E203,W503`): clean; mypy strict (`--follow-imports=silent --explicit-package-bases --namespace-packages --ignore-missing-imports`, `MYPYPATH=src;.;tests/unit`) on both sources and the new module: `Success: no issues found in 3 source files`. Dry run on the example profile prints `page_size` 50 and `openverse_page_size` 20. Carriage returns in the 5 touched files: 0.

### Mutants (a4; copied allowlisted tree, new module with `-x`, `-n 2`; `mutants.py`)

M1 Openverse uses the Commons size; M2 Openverse bound 50; M3 depth guard removed; M4 403 not a refusal; M5 every refusal stops the source; M6 site always `search`; M7 rejection loses `http`; M8 handler never matches; M9 concept loses its failure list; M10 Commons bound 500; M11 query index from 1; M12 depth 260: 12 of 12 killed (baseline 54 passed).

### Final SHA-256 (a4)

`collect_references.py` 98034a30265c02088ae0f8722874777f9dde9b131c8beb79b63eea5e165cd98c; `tool_config.py` c46b1fa075ea5b2a3fc98f99a177a4b1d8c2e27c5344dcc35a2d483962448416; example YAML a993345b76c13e543d8e1fd317a9646eecc288f70468d3774f88eda737cc5ab3; `test_r3_e2e_collector.py` db7e4cfd939d32dbe534b3be738fdfebd3d1cd75902810586b290ad52d2edd59; `test_r3_e2e_yield_a4.py` 07acb89ce4929e43699d414b88e0fcb8de07a2c0bd7676cb68244159813e84ce.

### Not run (a4)

Live `--metadata-only` and collection (no network by brief); full repository suite; Windows/Ubuntu CI; the 3 concepts' real Openverse answer (the 401 hypothesis is source-supported but the live status and the three concepts' cause are unconfirmed until the next report); Hypothesis `explore` on older modules (not changed).

### Residuals and PM decision points

- **PM decision (not taken):** a stopped source keeps every later concept `incomplete` even when the other source filled its count (pinned by `_a3_followup::test_filled_quota_does_not_hide_a_source_stop`, which I kept). With `source_access_refused` an Openverse refusal would therefore end a run `incomplete` (exit 2) although Wikimedia filled every concept. The brief's "complete or incomplete by count" is read as "never `failed`"; I did not overturn the pinned rule. A change would be one condition at the status line.
- `retries_exhausted` (5xx), `payload_too_large`, `invalid_api_response`, `invalid_continuation` and `request_queue_timeout` on a search still fail the concept (sibling sweep above).
- The Openverse HTTP status for an over-limit request is documented as 401 but not source-verified; 401 and 403 are both handled.
- An Openverse query with `max_pages_per_query` above 12 at size 20 silently ends at page 12 (depth); the report does not mark it.
- Anonymous Openverse throttling (repository default 5/hour burst) was not checked against production values; pacing unchanged.

### Handoff (a4)

- **Current status:** READY FOR REVIEW.
- **What was already done:** the three fix items and the image-site decision; tests, lint, types, 12 mutants.
- **What the next agent must do:** review `HttpFailureError`, the search handler in `collect`, the depth guard and the two bounds; then the PM adds `openverse_page_size: 20` to the local YAML and runs a metadata-only run, reading `http_failures` and `source_stops`; the accepted attempt updates README/docs/notes/lessons once.
- **What must not be repeated:** the Commons or Openverse research above; a metadata-only run before the local YAML has `openverse_page_size`; passing one page size to both APIs.

## a5 (Claude Sonnet 5.5, `sonnet-implementer-high`): the byte cap leaves room for the final report

Requirements: R-114, R-203, R-209, R-234 (decision 228); decision 230 keeps `max_total_bytes` at 600,000,000.

### Configuration impact (a5)

`collector.report_reserve_bytes` (`tool_config.CollectorConfig`): required, `StrictInt`, 1..100,000,000 and below `max_total_bytes`; in `configs/evaluation/r3-e2e-collector.example.yaml` (10,000,000). The ignored local YAML needs the same line (PM).

### Fixes (bug class: a late write that the earlier writes made impossible)

- Image and manifest writes stop at `max_total_bytes - report_reserve_bytes`; the start-up check and the final report use the whole cap. The first `total_byte_cap_exceeded` file rejection sets `cap_reached`: no further search or download; remaining concepts get `stop_reason`; the status is `incomplete`; the report is written.
- If the full report still exceeds the cap, a compact report (totals, per-reason counts, `report_compacted`) is written instead.
- Sibling sweep: hard-case seed is checked before storage; a hard-case selection failure after storage is reported (`hard_cases_failure`); manifests and the review page are written during the loop (inside the reserved limit); the metadata-only report goes to the report directory, outside the quarantine, after no storage write.
- Stale report: removed after all start-up checks pass and before the first search. A start-up refusal touches nothing, so the old report (still accurate) stays. A run that dies later leaves no report.
- Rerun at the cap: stored files are reused (zero fetches) and the report is written (`test_rerun_at_the_cap_reuses_files_and_writes_its_report`).

### Configuration audit (a5)

| Value | Path | Validation | Example | Test | Class |
|---|---|---|---|---|---|
| report reserve | `collector.report_reserve_bytes` | StrictInt 1..1e8, < `max_total_bytes` | example YAML 10,000,000 | `OVERRIDES` (collector), `test_reserve_is_a_setting_with_an_effect`, `test_reserve_refusals`, `test_reserve_is_required`, `test_reserve_must_leave_room_for_images` | configurable |
| 100,000,000 bound | `CollectorConfig` | field bound | n/a | `test_reserve_refusals` | safety-bound |
| `total_byte_cap_exceeded` | rejection category | n/a | n/a | cap tests | protocol-bound |

### Tests and mutants (a5)

- `tests/unit/test_r3_e2e_yield_a5.py` (19 tests, mock_contract); all `test_r3_e2e_*` modules: 6,321 passed, 1 skipped (symlink); ruff format/check clean.
- 9 mutants, all killed (reserve ignored, no admission stop, stale report kept, reserve at start-up, no compaction, no reserve<cap check, seed check removed, hard-case failure uncaught, reserve lower bound).

### Residuals

- The reserve is shared with review records written by `review_references.py` (full cap); 10 MB covers both.
- A quarantine within a few KB of the cap cannot fit even the compact report: the run then refuses after storage (unchanged hazard, much narrower).

### a5 P3 fix (review F-1)

`main()` printed `rejections 0` and empty `rejection_reasons` for a compacted report because it counted the emptied `rejections` list. New `rejection_summary()` returns the report's own `rejection_reasons` when `report_compacted`, else counts the list; `main()` uses it. Test: `test_compact_report_when_the_evidence_exceeds_the_reserve` (extended).

## Attempt 6 (COLLECTOR a6): byte-aware review batching

Cause: the live Haiku review was refused locally (`Claude original image bytes exceed the configured budget`, `claude_client.py:526`) because ten PNG originals (~26 MB) exceed `max_total_image_bytes`. Ledger unchanged.

- `review_references.py`: `pack_batches()` packs the sampled order greedily; a batch closes at `min(review.batch_size, claude.max_images)` images or when summed original bytes would exceed `claude.max_total_image_bytes` (`image_limits()` reads both from the resolved profile). `requests_for_review()` takes the byte limit as a required keyword (no fail-open default).
- Oversized single image: the whole plan is refused (`review_image_exceeds_byte_budget`) before the client exists; nothing is sent or marked reviewed.
- `check_budget()` counts planned calls plus a repair allowance (`planned * (max_attempts_per_call - 1)`, 0 today because the profile pins 1 attempt) against `review.max_claude_calls` and the ledger; it runs before client creation, as before. Preparation of every request still precedes the first call.
- Example YAML `batch_size` comment updated. No new setting; the local profile value (`max_total_image_bytes: 22000000`) is the PM's.
- Tests: `tests/unit/test_r3_e2e_collector_a6.py` (count, byte, exact fit, oversized, Hypothesis invariants, requests, repair allowance, over-budget and oversized refusal with no client, profile limits); `claude_resolved` double gained `max_images`, `max_total_image_bytes`, `max_attempts_per_call`; two call sites pass the new keyword.
- Verified: 622 passed (a6, collector, a2, a3, add_review, a7; `-n 2`, slot limiter, no ANTHROPIC_*); ruff format/check clean. mypy on `review_references.py`: only `import-untyped` errors for `image_correction.*` (project mypy covers `src` only).
- Mutants (4, all killed): `>` to `>=` on bytes, oversized check removed, repair allowance ignored, count off by one.
- Real 50-image sample (`haiku-sample.json`, 125.4 MB, max image 5.58 MB), batch 10: at 22,000,000 bytes: 7 calls, sizes [9,7,10,9,7,7,1], largest batch 21.86 MB (29.1 MB after base64, under 32 MB). At 16,000,000: 9 calls.

## a7 (COLLECTOR a7, Claude Sonnet 5.5, effort high): promotion from an agent review; generator registry port (B3)

User words (2026-10-10): "Nhập ngay" for the reviewed references (decision 238d); six needs_user decisions in `.tmp/haiku-review/user-decisions.json` (decision 238a). Requirements: R-114, R-203, R-219/R-225, R-216.

### Research evidence

| Source | Finding | Class |
|---|---|---|
| `.tmp/haiku-review/verdicts-batch-{1..5}.json`, `batch-{1..5}.json`, `user-decisions.json` (read, structure and counts) | 50 rows: 38 approved, 6 needs_user, 6 rejected; every row `seen`, hash equals quarantine bytes; reviewer label exact; no hash in two files; overlay 5 rejected + 1 approved | code inspection / data |
| Same files | `concepts_shown` is a subset of the collected concepts and of the batch queries (38 rows differ at query level, 5 at id level) | data |
| `src/image_correction/generation_registry.py` (this branch) | `select_generator(None)` returns the default and raises `GenerationError` for unknown or disabled; `resolve_count(n)`; `from_resolved` already uses the same default | code inspection |
| `scripts/r3_e2e/review_references.py` before the change | `validate_review_binding` and `cached_assets` required record concepts == collected ids, so a per-concept subset needed a binding change | code inspection |
| Knowledge store (`configs/dev.yaml` `retrieval.knowledge_path`, `src/image_correction/knowledge_*`) | `data/knowledge.jsonl` is a KnowledgeRecord bundle (rights, hierarchy); no existing code turns `approved/` into one | code inspection |

### Fixes (bug class: provenance and concept binding that a provider-only review model could not express)

| Item | Change |
|---|---|
| Records | `ReviewRecord` gains `review_kind` (`provider_api` default for old records, `agent_review`) and `agent_provenance` (reviewer, agent decision, quality note, verdict and batch file and SHA-256, PM spot check, user decision id and file hash); the two must agree |
| Binding | New `concepts_bound()` used by `validate_review_binding` and `collect_references.cached_assets`: provider records keep the all-concepts rule; agent records bind exactly the shown concepts and queries, which must exist in the sampled selection and the current prompt set |
| Promotion | New `promote-agent-review` mode: `plan_agent_review()` (fail-closed) then the existing `promote()` gates; records are written only after every gate passed; JSON report with counts and per-image outcome |
| Fail-closed | exact label and batch number; `seen`; SHA recomputed from quarantine bytes; sampled and unique across batches; a flagged, null-flag or concept-less agent approval becomes `needs_user`; overlay only for pending images, matching decision id, no duplicates; a user approval of a concept-less image is refused; input files fixed by name (an `INVALID` file is never read); a missing input is `agent_review_input_missing` |
| B3 | `generate_images.py` reads `generation_pipeline` through `select_generator()` and `resolve_count(1)`; an absent block is `generation_not_configured`. Behaviour change: a disabled default generator is now refused at plan time (`generator_disabled`) instead of at run time; the dry run no longer prints a plan for a disabled generator |
| Sibling sweep | no `settings.generation` reader is left in `scripts/r3_e2e`; other `ReviewRecord` consumers (`review()`, `promote()`, `validated_approved`) run unchanged and green |

### Configuration impact and audit

New optional block `agent_review` (`tool_config.AgentReviewConfig`) in `configs/evaluation/r3-e2e-collector.example.yaml`; absent means the mode is refused (safety-bound opt-in).

| Value | Path | Validation | Example | Test | Class |
|---|---|---|---|---|---|
| inputs directory | `agent_review.directory` | project path, no links | `.tmp/haiku-review` | `test_agent_review_override`, required-field test | configurable |
| reviewer label | `agent_review.reviewer_label` | non-empty, no padding | exact label | `test_agent_review_refusals`, `test_reviewer_label_and_batch_number_are_exact` | configurable |
| batch count | `agent_review.batch_count` | int 1..60 | 5 | refusals 0, 61, bool | configurable |
| user decisions file and id | `user_decisions_file`, `user_decision_id` | path; non-empty; id must equal the file's | 238a | `test_overlay_refusals`, override tests | configurable |
| PM spot-check prefixes | `pm_spot_check_prefixes` | non-empty, unique, 8-64 lowercase hex | 3 prefixes | refusals, `test_pm_spot_check_is_recorded_per_image` | configurable |
| report file | `report_file` | private area, outside the stores | `data/private/r3-e2e/agent-review-report.json` | `test_agent_review_report_must_stay_outside_the_stores` | configurable |
| file names `verdicts-batch-N.json`, `batch-N.json` | code | fixed | n/a | `test_invalid_named_files_are_never_read` | protocol-bound |
| `review_kind` default `provider_api` | `ReviewRecord` | Literal | n/a | record tests | protocol-bound (schema) |
| `n` = 1 per prompt and seed | `resolve_count(1)` | registry limit | `generation_pipeline.n` | `test_plan_uses_the_registry_default_generator_and_product_n` | protocol-bound (one image per receipt) |

The generator is the profile default (`generation_pipeline.default_generator`); no per-run generator id is configurable (not requested).

### Tests, mutants

- `tests/unit/test_r3_e2e_collector_a7.py` (44 tests incl. a Hypothesis binding invariant); two new and one changed test in `test_r3_e2e_generator.py`. All `test_r3_e2e_*`: 6,375 passed, 1 skipped (symlinks), `-n 2` through the slot limiter, `ANTHROPIC_*` removed. `ruff format --check`: `12 files already formatted`; `ruff check`: `All checks passed!`; mypy on the changed scripts: only `import-untyped` errors on `image_correction.*` imports (project mypy covers `src`).
- 10 mutants, all killed (two first survived and drove two new tests): seen unchecked, logo flag ignored, overlay on a non-pending image, shown concepts need not be collected, label unchecked, hash vs bytes, downgrade keeps approval, absent pipeline, product n, spot check.

### Real promotion (local, no network, no cloud)

Run with `--project-root` the main checkout and a derived ignored profile `configs/evaluation/r3-e2e-agent-promotion.local.yaml` (the local collector profile plus the `agent_review` block; the PM should add the same block to `r3-e2e-collector.local.yaml`). Dry run first (50 outcomes, 3 spot-checked), then the real run: 50 images, 39 approved (38 agent, 1 user overlay), 11 rejected (6 agent, 5 user overlay), 0 pending. `data/private/r3-e2e/references/approved` holds 39 directories; quarantine holds 179 entries; `review-records.json` has 50 records; `validated_approved()` reloads 39. Report: `data/private/r3-e2e/agent-review-report.json`.

### Not run, residuals

- `data/knowledge.jsonl` does not exist (0 lines) and `data/knowledge/` holds only `candidates/`. This task promotes into the reference store (`approved/`); importing those images into the knowledge store (a KnowledgeRecord bundle with rights and hierarchy) is not defined by the brief and was not done. Question for the PM and user: which record mapping and rights values the knowledge import should use.
- No GPU, provider, network or CI run; the non-collector suites were not run.
- A provider-API record serialises two extra keys (`review_kind`, `agent_provenance`); old files load unchanged.

## a8 (COLLECTOR a8, Claude Sonnet 5.5, effort high): knowledge import package for the 39 approved references

User words (2026-10-10, decision 238d): import the approved references into the local knowledge store. Requirements R-219/R-225, R-203. PM answer (pending user review, conservative): no mapping existed, build it on the real contract. Scope here is the package and its validation; the PM imports and indexes it.

### Research evidence

| Source | Finding | Class |
|---|---|---|
| `src/image_correction/knowledge_contracts.py:77-80` | `KnowledgeDomain` has `vietnamese_uniform`, `hanoi_landmark`, `other`; the R3-E2E references fit none of the first two, so `other` is the only honest value | code inspection |
| `references.py:91-99` (`EDITOR_INPUT_ROLES`), `knowledge_auto_bundles.py:858,974-975` | a reference reaches the editor only with a role in that set and `USE_AS_EDITOR_INPUT` granted; `illustration` is in the set | code inspection |
| `knowledge_index.py:173` (`_ROLE_STRENGTH`), `:350-470` (`_project_snapshot`) | `illustration` is SHOULD_GUIDE (not MUST_MATCH); an indexable asset needs rights permitting `index_text`, applicability (>=1 facet), transfer policy, >=1 assertion (concept or asset subject, source document with matching publisher, extraction activity, source asset rights permitting `index_text`), one domain per link | code inspection |
| `knowledge_auto_bundles.py:1019-1053` (`_auto_facet_gate`) | an unstated facet is unconstrained; a stated facet whose record value is unknown gives gate UNKNOWN, never a false pass | code inspection |
| `knowledge_auto_bundles.py:974-995`; `auto_reference_safety.py:398-407` | requested transfers are exactly the policy's allowed phrases; each must pass `transfer_text_is_safe` (no `.;:!?<>`, no control characters, lexical allowlist) | code inspection |
| `knowledge_import.py:103-300` | validator: JSONL bounded by `KnowledgeImportLimits`, ZIP member name equals `AssetPayload.bundle_path`, content type by decoded magic bytes, sha256 equal, no unreferenced member, compression ratio bound | code inspection |
| `knowledge_runtime.py:127`, `configs/dev.yaml:1425` | the store import builds `KnowledgeImportLimits` from `knowledge.import_limits`; the export reads the same block | code inspection |
| `references.py:102-106` | `AssertionStatus` has official, expert_curated, user_approved, unverified; no value fits an agent-reviewed set better than `user_approved` (the user approved this import) | code inspection, PM decision |
| `approved/*/manifest.json` (39) | licences CC-BY-SA-4.0 16, SA-2.0 6, SA-3.0 6, BY-4.0 3, BY-2.0 3, CC0-1.0 3, BY-3.0 2; every manifest has creator, licence URL, source URL; apis wikimedia 35, openverse 4 | data |

### Fixes (bug class: a parallel or implicit rights mapping; here one explicit, fail-closed mapping)

| Item | Change |
|---|---|
| Mode | `review_references.py export-knowledge` (no dry run) calls `knowledge_export.export_knowledge`; refused while `knowledge_export` is absent |
| Source | `validated_approved()` (approval, binding and hash gates) plus a second SHA-256 of `image.png` and a decode through `validate_raster_image`; media type comes from the bytes |
| Records | per image: rights (`index_text`, `use_as_editor_input` only; licence id, rights holder, attribution duty from the manifest; commercial use left unknown), applicability (`depiction_context` unknown), transfer policy (configured phrases), provenance activity (label, kind, verdict and batch file and SHA-256, PM spot check, user decision id and file SHA-256), assertions (one per shown concept, value = approved query), asset (role from configuration), source document (title = approved query, locator = source URL); per concept and per API shared records |
| Refusals | licence not in `accepted_licenses`; API without a publisher; empty or markup creator, licence URL or source URL; concept not in the configured prompt queries; approved/record hash or binding mismatch; validator failure |
| Package | JSONL and ZIP (stored, fixed timestamps, reproducible) written as `.part`, validated, then replaced; `.part` files removed on any failure; report JSON with counts, per-concept images, licences, hashes |
| Sibling sweep | only `review_references.py main` and `tool_config` touched outside the new module; promotion, review and label modes unchanged and green |

### Configuration impact and audit

New optional block `knowledge_export` (`tool_config.KnowledgeExportConfig`) in `configs/evaluation/r3-e2e-collector.example.yaml`.

| Value | Path | Validation | Example | Test | Class |
|---|---|---|---|---|---|
| runtime profile for import limits | `knowledge_export.knowledge_profile` | under `configs/`; its `knowledge.import_limits` | `configs/dev.yaml` | override, `test_validator_limits_come_from_the_configured_profile` (max_records 3 refuses) | configurable |
| package, assets, report files | `jsonl_file`, `assets_file`, `report_file` | private area, distinct, outside stores | `data/private/r3-e2e/knowledge-import/...` | override, outside-stores, distinct tests | configurable |
| accepted licences | `accepted_licenses` | non-empty, unique, unpadded | 7 CC ids | override, refusals, licence refusal test, Hypothesis | configurable |
| publisher names | `publishers` | non-empty, registry-id keys, non-blank names | wikimedia, openverse | override, unmapped-API test, `test_overrides_change_the_exported_records` | configurable |
| authority tier | `authority_tier` | 1..128 | `community_licensed` | override, record test | configurable |
| curator and reviewer ids | `curator_id`, `reviewer_id` | registry id | collector, agent-review id | override, record test | configurable |
| role | `reference_role` | `ReferenceRole` and in `EDITOR_INPUT_ROLES` | `illustration` | override, refusals (unknown, negative_example, verification_only), mutant M8 | configurable |
| assertion status | `assertion_status` | `AssertionStatus` except unverified | `user_approved` | override, refusals, mutant M10 | configurable |
| allowed transfers | `allowed_transfer_properties` | non-empty, unique, `transfer_text_is_safe`, not standard-prohibited | shape, color, texture, material | override, refusals | configurable |
| granted actions (`index_text`, `use_as_editor_input`) | `GRANTED_ACTIONS` | code | n/a | rights test, Hypothesis, mutant M3 | safety-bound |
| whole-image selector, predicate `depicts`, facet `depiction_context` unknown, package format id, member extensions | constants | code | n/a | record tests | protocol-bound |
| registry id pattern | `REGISTRY_ID` | mirrors `contracts.RegistryId` | n/a | refusal tests | protocol-bound |

Domain `other`, lifecycle active, review approved, revision 1 are contract values for a first import, not deployment choices (protocol-bound). No literal in the changed path is a `defect`.

### Tests, mutants

- `tests/unit/test_r3_e2e_knowledge_export_a8.py`: 67 tests, including the real validator on the written package, `_project_snapshot` projection (labelled stand-in snapshot), reproducibility, tamper and limit failures, `main` mode, and a Hypothesis licence/rights/concept invariant (150 examples, derandomized). All `test_r3_e2e_*`: 6,442 passed, 1 skipped (symlinks), `-n 2` through the slot limiter, `ANTHROPIC_*` removed. ruff format and check clean on the changed files; mypy on the changed scripts reports only import-resolution and `StrictModel` `Any` noise, as for the earlier script modules (project mypy covers `src`).
- 11 mutants on a copied tree, all killed (M5 and M6 first survived; the property was strengthened): licence check, publisher check, store granted, limits altered, assertion bound to first concept, markup creator, staged files kept, role not editor input, spot check text, status ignored, outputs coincide.

### Real run (local only; no network, no cloud, no knowledge-serve, no embedding, no GPU)

Main checkout as `--project-root`, worktree code on `PYTHONPATH`, ignored profile `configs/evaluation/r3-e2e-agent-promotion.local.yaml` (now with `knowledge_export`; `knowledge_profile` points at the ignored copy `configs/evaluation/r3-e2e-knowledge-profile.local.yaml` of this branch's `configs/dev.yaml`, because the main checkout's `configs/dev.yaml` still has a legacy key this code refuses; after the merge the example value `configs/dev.yaml` applies).

- Package: `data/private/r3-e2e/knowledge-import/knowledge-import.jsonl` (sha256 `23f2a484843c...e4b`) and `knowledge-assets.zip` (sha256 `fc14304b58ed...33a1`), report `export-report.json` in the same directory.
- 286 records (39 assets; per image rights, applicability, transfer, activity, assertion, source; 11 concepts; 2 publishers); `KnowledgeImportValidator` with the profile's limits: 286 records and 39 assets validated.
- Images per concept: e2e-041 4, e2e-042 2, e2e-043 4, e2e-044 3, e2e-045 3, e2e-046 3, e2e-048 1, e2e-049 5, e2e-050 5, e2e-057 5, e2e-058 4 (sum 39; each image shows exactly one concept).
- Licences: BY-SA-4.0 16, SA-2.0 6, SA-3.0 6, BY-4.0 3, BY-2.0 3, CC0-1.0 3, BY-3.0 2.

### PM decisions pending user review (conservative choices made)

1. Records are `active` with an approved review by `reviewer_id` (the index only projects active+approved); a draft would need curator approval first.
2. Assertion status `user_approved` (decision 238d, 238a); role `illustration` (SHOULD_GUIDE, editor input allowed); authority tier `community_licensed`.
3. Transfer phrases shape, color, texture, material; the standard prohibited groups stay denied.
4. Provenance method (hashes, file names, label) and the attribution text (creator, licence, source URL) enter the searchable embedding text by design of the index; creator names and URLs are web metadata, not reviewed text.
5. Facet `depiction_context` is a placeholder the contract requires (at least one facet); it is not a gate facet, so no request can state it. Any stated gate facet (for example `season`) is missing on these records, so the gate is UNKNOWN and the entry is dropped, never a pass (a9 correction of the a8 wording).

### Not run, residuals

- No store import, index build, embedding, retrieval or generation run (told not to; the PM does it). `build_and_activate_knowledge_index` was not run; only `_project_snapshot` was exercised on the package.
- No GPU, provider, network or CI run; non-collector suites not run.
- CC0 (3 images) is within the collector's admitted licences although the brief spoke of the BY and BY-SA family; it is in the example `accepted_licenses` and is exported with the same two grants.
- `r3-e2e-collector.local.yaml` is not in this worktree; the PM adds the `agent_review` block (a7) and the `knowledge_export` block (both are in the example YAML) to it.

## a9 (COLLECTOR a9, Claude Sonnet 5.5, effort medium): P3 fixes from the a7+a8 Opus review

Source: `tasks/R3_COLLECTOR_A78_REVIEW_CLAUDE.md` (PASS, 7 P3). User words: "Nhập ngay" (decision 238d). The Gemini review covers a7+a8+a9 together.

### Research evidence

| Source | Finding | Class |
|---|---|---|
| `src/image_correction/knowledge_index.py:590-607` (`_searchable_text`), `:470-540` (`_join_assertion`) | The embedded text is the canonical JSON of the asset, applicability, transfer policy, rights policy and, per assertion, the assertion, subject, source, publisher and provenance activity payloads. Every payload field is embedded; only record-level fields (`record_id`, `review`, `created_by`) are not. No payload field can hold a hash outside the embedding | code inspection |
| `src/image_correction/references.py:223-234` (`RightsPolicy`) | The only duty field is `attribution_duties: tuple[str, ...]`; there is no ShareAlike or derivative-licence field | code inspection |
| `src/image_correction/references.py:189-205` (`ReferenceAssertion`), `:251-258` (`ReferenceAsset`) | `sha256` is required (64 hex) on the assertion and the asset, so two full digests per document stay | code inspection |
| `src/image_correction/contracts.py:39-46` (`RegistryId`) | ids: `[A-Za-z0-9][A-Za-z0-9._:-]*`, max 128 | code inspection |
| `knowledge_auto_bundles.py:111-114`, `knowledge_index.py:186-194` (via review F2) | `depiction_context` is not a gate facet | code inspection (review) |
| Real package before/after (`measure.py`, read-only, labelled stand-in snapshot, no embedding) | numbers below | measured |
| `data/private/r3-e2e/references/approved/*/manifest.json` (39) | source host: `commons.wikimedia.org` for all 39 (35 `wikimedia` API, 4 `openverse` API) | data |

### Fix table (class, fix, sibling sweep)

| Id | Class | Fix | Sibling sweep |
|---|---|---|---|
| F1 | retrieval-text pollution | ids `<kind>-<12 hex>` (`ID_DIGEST_CHARS`, prefix collision refused `export_id_collision`); provenance method holds labels only; hashes and files move to `export-report.json` `provenance` rows and stay in `review-records.json`; source title is a short description from concept label and approved query | rights `attribution_duties` URLs and `rights_holder` stay (required licence metadata); assertion/asset `sha256` stay (contract-required); the rest is JSON keys and boilerplate that only an index change (separate task, not done) can remove |
| F7 | binding subset untested | `test_record_binds_only_the_shown_concepts_not_the_assigned_ones` (batch assigns two queries, reviewer saw one; agent approval and user overlay approval); mutant m6 dies | both promotion paths use the one line; `concepts_bound` unit test unchanged |
| F4 | evidence in temp storage | example and docs point at `data/private/r3-e2e/agent-review/` (configurable, `project_path` containment); the durable copy's hashes equal every hash recorded in the 50 records (0 mismatches over 10 files + overlay) | no other `.tmp/haiku-review` reference remains in tracked files except the history in this task file and the review file |
| F3 | identity labelling | `user_reviewer_id` (required, registry id, must differ from `reviewer_id`); a record whose review is by `USER_REVIEWER` (new constant, also used by promotion) gets it on all per-image records and the assertion; the extraction activity keeps the agent as `agent_id` | `asserted_by` stays the curator; concept and publisher records are not per-image reviews |
| F5 | aggregator vs publisher | `publisher_hosts` (source host to publisher id); `publishers` is now keyed by publisher id; unmapped host refuses; Openverse is gone from the example | the 35 Wikimedia rows were already right |
| F2 | doc vs contract | comment on `UNKNOWN_FACET` and decision 5 above corrected | README carries no facet claim |
| F6 | doc vs code | `write_package` docstring and README: each file replaced atomically, a mixed pair is refused by the validator; markup sentence now matches the code | |
| SA | licence obligation | CC BY-SA licences (`-SA-<n>` in the id) add a second `attribution_duties` entry "ShareAlike: adaptations must be shared under <id> or a compatible licence". No contract field for ShareAlike exists, so it is attribution text (the duty list). No grant added; `create_derivative` and `publish_output` stay denied by omission | PM decision pending user review: whether published generations guided by BY-SA references must carry this notice is a product question; no runtime gate reads it |

### Real run (local only; no network, no GPU, no embedding, no serve)

Profile: ignored `configs/evaluation/r3-e2e-agent-promotion-a9.local.yaml` in the main checkout (the a8 profile plus `agent_review` paths at `data/private/r3-e2e/agent-review`, `publisher_hosts`, `user_reviewer_id: user-decision-238a`). The PM should apply the same keys to `r3-e2e-collector.local.yaml`.

- Promotion: not rerun. The 50 records already exist (a7) and promotion refuses existing records (`promote-agent-review --dry-run` returns `ToolError`, the existing-record gate); instead every recorded verdict, batch and overlay hash was recomputed from the new durable copy: 0 mismatches.
- Export rerun: 285 records (39 assets, 11 concepts, 1 publisher), `KnowledgeImportValidator` with the profile limits: 285 records and 39 assets validated. JSONL sha256 `0d9949174f1e...dfd6c`; ZIP sha256 `fc14304b58ed...33a1` (unchanged, same image bytes). Reviewer on assets: 38 `claude-haiku-5-5-agent-review`, 1 `user-decision-238a`. 28 CC BY-SA records carry the ShareAlike duty.
- Embedded text (39 documents, `_project_snapshot` with a labelled stand-in snapshot; no embedding run):

| Measure | Before (a8) min / median / max | After (a9) min / median / max |
|---|---|---|
| text length (chars) | 4,313 / 4,436 / 4,707 | 3,260 / 3,391 / 3,611 |
| runs of 12+ hex chars | 29.1% / 30.4% / 31.2% | 9.2% / 9.8% / 10.5% |
| concept text (query + labels) | 1.4% / 2.0% / 2.3% | 1.8% / 2.5% / 3.0% |
| concept text + description title | 1.7% / 2.4% / 2.8% | 2.7% / 3.7% / 4.7% |

F1 is only partly solved: the text is 24% shorter and the hex share is a third of before, but concept text is still under 5% because the index embeds JSON keys, ids, lifecycle fields, licence and URL metadata. Making the text concept-dominant needs an index change (embed only semantic fields), which this task may not do (src). Dense cosine for the 11 concept queries is unmeasured (R3-A4 calibration, PM).

### Configuration impact and audit

| Value | Path | Validation | Example | Test | Class |
|---|---|---|---|---|---|
| inputs directory, user decisions file | `agent_review.directory`, `user_decisions_file` | `project_path` (inside root, no links) | `data/private/r3-e2e/agent-review` | a7 override tests (non-default `.tmp/other-review`), real run | configurable |
| source host to publisher | `knowledge_export.publisher_hosts` | non-empty; lowercase host chars; values must be listed publishers | `commons.wikimedia.org: wikimedia` | override (paired with `publishers`), 4 refusals, `test_publisher_follows_the_source_host_not_the_discovery_api`, unmapped refusals, Hypothesis | configurable |
| publisher id to name | `knowledge_export.publishers` | registry-id keys (was: collector API ids) | `wikimedia` | override, refusal | configurable |
| user reviewer id | `knowledge_export.user_reviewer_id` | required registry id, differs from `reviewer_id` | `user-decision-238a` | override, required test, refusals, `test_user_reviewer_id_override_reaches_the_records`, `test_user_approval_is_recorded_with_the_user_reviewer_id` | configurable |
| `ID_DIGEST_CHARS = 12` | code | prefix collision refused | n/a | `test_ids_are_short_and_a_shared_prefix_is_refused`, mutants m4, m5 | protocol-bound (id format) |
| `SHARE_ALIKE` (`-SA-\d` over the licence id) | code | n/a | n/a | parametrised ShareAlike test, Hypothesis, m3 | protocol-bound (SPDX CC family) |
| `USER_REVIEWER = "user"` | `review_references.py` | n/a | n/a | a7 tests, m1 | protocol-bound (record schema value, now one constant) |
| `UNKNOWN_FACET`, `DEPICTION_PREDICATE`, `GRANTED_ACTIONS`, selector | code | unchanged | n/a | unchanged | protocol-bound / safety-bound |

No literal in the changed path is a `defect`. Behaviour change: the example `publishers` no longer lists `openverse`, and existing local profiles need `publisher_hosts` and `user_reviewer_id` (required, no hidden default).

### Tests, mutants, checks

- Delta: `test_r3_e2e_collector_a7.py`, `test_r3_e2e_knowledge_export_a8.py`, `test_r3_e2e_generator.py`, `test_r3_e2e_collector.py`, `test_r3_e2e_collector_a6.py`: 373 passed, `-n 2` through the slot limiter, `ANTHROPIC_*` removed. New tests: 1 (a7) and 13 cases (a8); several a8 tests updated for short ids and host mapping.
- `ruff format --check`: `12 files already formatted`; `ruff check`: `All checks passed!`; mypy on `knowledge_export.py`, `tool_config.py`: only `import-not-found` for the relative script imports and `no-any-return` that follows from them (same noise as a8; project mypy covers `src`).
- Mutants (copied allowlisted tree, a7+a8 tests, `-x -n 2`), all killed: m1 user reviewer ignored, m2 publisher ignores host, m3 ShareAlike never matches, m4 collision unchecked, m5 full-digest ids, m6 assigned concepts bound (the review's F7 mutant).

### Not run

- Embedding, index build, store import, retrieval, dense-cosine calibration, generation, GPU, network, CI; non-collector suites; promotion rerun (refused by design, hashes verified instead).
- Review non-blocking notes not acted on: unmatched or multiply matched `pm_spot_check_prefixes` still accepted; revision path for a second import; `AgentProvenance` still lacks the person/logo flags (the durable copy of the verdict files holds them).

### Handoff

- **Current status:** a9 fixes done and staged; not committed (sandbox denies commit).
- **What was already done:** F1 (partial), F2-F7, ShareAlike duty, real export rerun and validated, durable-copy hash check.
- **What the next agent must do:** PM commits; copy `publisher_hosts`, `user_reviewer_id` and the new `agent_review` paths into `r3-e2e-collector.local.yaml`; decide on an index task that embeds only semantic fields; run the store import and the dense-cosine calibration; user decision on ShareAlike notice for generations.
- **What must not be repeated:** the delta tests, m1-m6, the embedded-text measurement (numbers above).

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

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-COLLECTOR-YIELD Attempt a1

Opened files:
- `notes/brief.md` (task brief with user requirements R-203 R-204 R-207 R-208 R-209)
- `notes/handoff.md` (implementer handoff)
- `notes/premortem.md` (attack catalogue)
- `src/source.diff`
- `src/tests.diff`

## 1. Verdict
**PASS**. All user requirements (R-203, R-204, R-207, R-208, R-209) are implemented strictly with fail-closed allowlists, complete cryptographic/geometry binding, non-downloading metadata-only mode, safe purge protections, and exhaustive tests. No P0–P2 defects found.

## 2. Licence Admission Audit
Can any input admit a non-allowlisted, mixed, multi-version, NC/ND licence, mismatched port, solo GFDL, term-expanding Permission, or DeletionReason? **No**.

| Licence Condition / Abuse Attempt | Source Hunk & Mechanism | Concrete Input & Refusal Behavior | Verdict |
|---|---|---|---|
| Non-allowlisted / NC / ND machine licence | `collect_references.py:188-206` (`machine_identity`) | `License="cc-by-nc-4.0"` or `"gfdl"`: regex `MACHINE_LICENCE` rejects non-allowlisted families; raises `ToolError("invalid_machine_license")`. | BLOCKED |
| Multi-version machine licence | `collect_references.py:188-206` (`machine_identity`) | `License="cc-by-sa-4.0,3.0"`: fails `re.fullmatch(MACHINE_LICENCE)`; raises `ToolError("invalid_machine_license")`. | BLOCKED |
| Mixed / contradictory rights fields | `collect_references.py:737-764` (`commons_rights_detail`) | `License="cc-by-4.0"`, `LicenseShortName="CC BY-SA 4.0"`: `names_licence` checks against exact `name_forms`; raises `ToolError("license_metadata_mismatch")`. | BLOCKED |
| Port whose base differs from rights field | `collect_references.py:158-164, 430-431` (`license_identity`, `Candidate`) | `License="cc-by-sa-3.0-de"`, `LicenseUrl=".../by-sa/3.0/fr"` or `.../by/3.0/de`: base constructed from code; path mismatch raises `ToolError("license_url_mismatch")`. | BLOCKED |
| Port on non-ported version (1.0, 4.0, CC0) | `collect_references.py:203-204` (`machine_identity`) | `License="cc-by-4.0-de"`: `version not in PORT_VERSIONS` (`{"2.0","2.5","3.0"}`); raises `ToolError("invalid_machine_license")`. | BLOCKED |
| GFDL without the same CC | `collect_references.py:815-826, 877-878` (`dual_offer_names`, scan) | `Category:GFDL` without `Category:CC-BY-SA-3.0`: `dual_offer_names` returns empty; unstripped token fails regex `\bGFDL\b`; raises `RefusalError("multiple_license_claims")`. | BLOCKED |
| Permission text adding terms | `collect_references.py:696-720` (`permission_is_boilerplate`) | `Permission="See below. Not for commercial use."`: `re.fullmatch` fails; non-allowlisted tags/attributes fail `_PermissionAudit`; raises `RefusalError("unverified_rights_restriction")`. | BLOCKED |
| Any DeletionReason | `collect_references.py:773-777` (`commons_rights_detail`) | `DeletionReason="Copyright violation"` or `" "`: non-empty string raises `RefusalError("unverified_rights_restriction", "deletion_reason")`. | BLOCKED |

## 3. Rendition Binding Audit

| Requirement | Source Hunk & Implementation | Status |
|---|---|---|
| Original identity & rendition bytes bound | `collect_references.py:462-497, 880-886, 1284-1296`: `Candidate` and `ReferenceManifest` bind `pageid`, `file_timestamp`, `remote_sha1` (original API sha1), `original_url`, `original_width/height`, `download_url`, `rendition_width/height`, `scaled`, `download_sha256`, and normalized `sha256`. | BOUND |
| Wrong-size / swapped thumbnail URLs refused | `collect_references.py:372-390` (`rendition_width`): verifies exact URL tree `thumb/<h>/<hh>/<file>/<w>px-<file>[.ext]`; host, file, hash mismatch raise `ToolError("invalid_rendition_url")`. Downscale failure (`thumb_width >= width`) and ceiling breach raise `RefusalError`. | REFUSED |
| Openverse oversize refused not resized | `collect_references.py:966-969, 1021-1027`: `max(width, height) > rendition_long_side` raises `RefusalError("rendition_unavailable_oversize")`. Decoded size check also refuses oversize. Never resized. | REFUSED |
| New keys validated with no source default | `tool_config.py:1442-1452`: `rendition_long_side: StrictInt = Field(ge=512, le=2048)` and `rendition_max_long_side: StrictInt = Field(ge=512, le=4096)` have no default; cross-checked `max >= long`. Both present in example YAML. | VALIDATED |

## 4. Metadata-Only Mode Audit
- **Network & Pacing**: Uses identical client search, User-Agent, request pacing, backoff, and caps (`collect_references.py:1200-1250`).
- **No Image Fetch**: In `collect()` (`collect_references.py:1258-1265`), `if metadata_only:` appends candidate to memory and calls `continue`, bypassing `client.get(..., image=True)` entirely.
- **No Quarantine Writes**: `assets` and locks bypassed (`nullcontext`); writes only single JSON report to `--report-file` outside reference stores (`collect_references.py:1200, 1220, 1318-1338`). Stores untouched.

## 5. Purge Safety Audit
- **Dry-run by default**: `--purge-quarantine` runs with `confirm=False` (`collect_references.py:1109, 1384`), calculating plan and printing JSON summary without unlinking files. Deletion requires explicit `--confirm-purge`.
- **Containment & Link Safety**: Directory confined to `output_directory` via `project_path(..., area=PRIVATE_AREA / "references")`. Symlinks and junction links are strictly rejected by `project_path` (`linked_path`).
- **Collector-bound verification**: Every directory must be 64-char hex, contain exclusively `image.png` and `manifest.json`, have valid JSON manifest matching folder sha256, status quarantined, matching file size and payload sha256 (`collect_references.py:1130-1147`). Presence of review records blocks purge (`review_records_present`). Report file retained.

## 6. Premortem Attack Catalogue Coverage

| Attack Class (`premortem.md`) | Threat Description | Implementing Test(s) |
|---|---|---|
| Identity & Binding | Mismatched thumburl, swapped leaf, wrong dimensions, pixel tamper | `test_r3_e2e_yield.py`: `test_rendition_refusals`, `test_a_server_that_did_not_downscale_is_refused_and_nothing_is_stored`, `test_scaled_candidate_binding_is_validated`, `test_a_tampered_rendition_binding_is_refused_on_reload` |
| Unicode & Spelling | Homoglyphs, zero-width spaces, Cyrillic lookalikes disguising restrictions | `test_r3_e2e_yield_licences.py`: `test_other_licences_and_non_spellings_are_refused`, `test_other_permission_text_stays_refused`, `test_property_a_foreign_licence_or_restriction_is_never_admitted` |
| Negation & Quantity | "Not for commercial use", "no CC BY 4.0", contradictory dual claims | `test_r3_e2e_yield_licences.py`: `test_other_licences_and_non_spellings_are_refused`, `test_gfdl_negation_forms_refuse`, `test_property_unaccounted_rights_text_is_never_admitted` |
| Protocol & Redirects | 301/302 redirects, unapproved hosts, internal IP | `test_r3_e2e_yield.py`: `test_rendition_refusals`, `test_rendition_download_uses_the_original_transport_rules` |
| Failure Paths | Truncated payloads, staging leftovers | `test_r3_e2e_yield.py`: `test_truncated_rendition_payload_leaves_nothing_behind` |
| Configuration | Out-of-bounds `rendition_long_side`, `max < requested` | `test_r3_e2e_yield.py`: `test_rendition_long_side_refusals`, `test_rendition_max_long_side_refusals`, `test_the_delivered_ceiling_cannot_be_below_the_requested_side` |

All Section 1 diagnoses and Section 3 attack classes from `notes/premortem.md` are covered.

## 7. Defects in Changed Lines (P0–P3)
No P0, P1, or P2 blocking defects were found in changed lines.

| Severity | Location / Hunk | Concrete Input | Observed vs Expected | Bug Class | Minimal Fix |
|---|---|---|---|---|---|
| P3 | `collect_references.py:689` (`refuse_foreign_claims`) | `License="cc-by-sa-3.0-de"`, `ImageDescription="Photo, CC BY-SA 3.0 fr"` | Description with differing port of same allowlisted base/version is admitted as `de` instead of refused. Expected: port in free text compared with rights port if feasible. | Known residual / parser limitation | Compare free-text port tokens against `port` when a 2-letter word follows base licence. |
| P3 | `collect_references.py:822` (`dual_offer_names`) | Commons category for dual GFDL offer with slightly different phrasing | Only matches exact `"files dual-licensed under <cc> and gfdl-1.2 and later versions"`. Slightly variant wording refuses. | Known assumption / narrow allowlist | Verify real category strings via `--metadata-only` report before widening. |

## 8. What Could Not Be Checked
- Live Wikimedia Commons and Openverse HTTP/API calls (fixtures and transport doubles only; offline reviewer environment).
- Live execution of `--metadata-only` against live Wikimedia servers (requires network, reserved for PM).
- Real OS filesystem symlink deletion on Windows without Developer Mode / elevated privileges (`os.symlink` skipped in test suite, covered by `lstat` mock test).
- Metadata contents of the 55 quarantined files from the stopped run (not present in workspace).
- Parallel Claude reviewer report (independent cross-family review).

## PM triage (2026-10-09)
- Verdict PASS; waiting for the Sonnet QA review before acceptance.
- P3 free-text port mismatch: already a recorded residual (handoff); keep, a test pins it.
- P3 narrow dual-offer category wording: decide from the live --metadata-only report.

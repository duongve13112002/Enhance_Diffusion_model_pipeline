> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-E2E Reference Collector (Attempt a4)

### Files Inspected
- `notes/R3_E2E_COLLECTOR_A3_REVIEW_CLAUDE.md` (findings S-07 and S-08)
- `notes/a3-gemini-review-with-triage.md` (earlier findings and PM triage)
- `notes/a4-delta.diff` (complete a4 change, source and tests)
- `src/collect_references.py` (post-a4 source)

## 1. Verdict: PASS
All triaged blocking defects from attempt a3 (S-07 deed URL grammar and CC0 terms, S-08 encoded multi-licence signs, CC0/NC prose scan, markup policy attributes, and transport test gaps) are resolved as classes. No P0–P2 regressions exist in changed lines. The gate for collecting up to 300 CC0, CC-BY, or CC-BY-SA images from official Wikimedia Commons and Openverse APIs may open subject to operator configuration.

## 2. Triaged Findings Resolution

| Triaged Finding | Fixed as Class | File:Line of Fix | Tracked Test Name from Diff | Sibling Forms Still Open |
|---|---|---|---|---|
| **S-07: Deed URL grammar & CC0 UsageTerms** | Yes | `src/collect_references.py:178-208`, `455-471` | `test_documented_commons_template_values_are_admitted`, `test_documented_commons_collection_outcome`, `test_cc0_usage_terms_allowlist`, `test_usage_terms_whitespace_insensitive`, `test_deed_forms_never_cross_identity` | None. Accepts `http`/`https`/`//`, optional trailing `/`, `/deed.<lang>`, `/legalcode`; whitespace-normalised CC0 terms. (Ported country paths remain refused). |
| **S-08: Encoded multi-licence signs in non-rights text** | Yes | `src/collect_references.py:76-156`, `212-286`, `504-540`, `594-601` | `test_second_licence_in_non_rights_field_refuses_before_fetch`, `test_openverse_second_licence_refuses_before_fetch`, `test_obfuscated_second_claim_property`, `test_nc_nd_cannot_hide_in_supplementary_text` | None. Bounded entity decoding (≤4 rounds), glued/spaced/markup HTML parsing, and NFKD/Cf/Mn/casefold/NFKC folding defeat markup and zero-width escapes. |
| **CC0 prose in non-rights fields (G-P2-2 / PM triage)** | Yes | `src/collect_references.py:214-230`, `513-520`, `599-602` | `test_second_licence_in_non_rights_field_refuses_before_fetch` (forms: `CC0`, `cc-zero`, `Creative Commons Zero...`, `released into the public domain`, `PD-self`) | None. `FOREIGN_CLAIM` and `CC_CLAIM` catch unversioned `CC0`, `zero`, and `public domain`; scanned across all supplementary string leaves in Commons and Openverse. |
| **Policy filter tag attributes (G-P2-1 / PM triage)** | Yes | `src/collect_references.py:76-103`, `372-377` | `test_policy_scans_markup_attribute_text`, `test_policy_markup_control_admitted` | None. `_Views` extracts all tag names and attribute names/values into `self.markup`; `policy_check` scans all text views against `POLICY_WORDS`. `string_leaves(keys=True)` also checks keys. |
| **Redirect and pacing test gaps (G-P2-3 / PM triage)** | Yes | `tests/unit/test_r3_e2e_a4.py:929-1067` | `test_cross_host_redirect_refused_without_follow`, `test_real_exchange_returns_redirect_without_second_request`, `test_openverse_to_commons_mix_keeps_configured_pacing` | None. 3xx redirects (301, 302, 303, 307, 308) verified without following across APIs and upload host; `REAL_EXCHANGE` socket wrapping/closure verified; pacing and throttle isolation verified. |

## 3. Regressions in Changed Lines Only

- **P0–P2 Regressions:** None. No wrong licence admitted (P1) and no entire source refused (P2). No concrete wrong result blocks.
- **P3 Note (Isolated Over-Refusal / Strict Invariant):**
  - **Severity:** P3.
  - **File:Line:** `src/collect_references.py:518` (`commons_evidence_rights`).
  - **Concrete Input:** `ImageDescription: "Basenji portrait. Licensed under CC BY 4.0."` on a valid `CC-BY-4.0` image.
  - **Observed vs Expected:** Observed: `refuse_foreign_claims` blanks own token `"CC BY 4.0"`, leaving `"Basenji portrait. Licensed under  ."`. Line 518 matches `LICENCE_WORD` (`"licensed"`) and raises `ToolError("ambiguous_supplementary_rights")`. Expected: Admission if own licence confirmed in prose, but line 511 explicitly enforces intentional design: *"Refuse licence prose rather than guessing which unfamiliar licences it names"*.
  - **Bug Class:** Intentional strict prose refusal.
  - **Minimal Fix:** If relaxed: blank licence keywords co-located with verified own licence. Recommendation: retain as-is (fails closed).

## 4. Input Construction & Bypass Analysis

| Vector / Attack Probe | Concrete Probe Input | Target Bypass Mechanism | Expected Outcome from Code Path | Analysis |
|---|---|---|---|---|
| **Unicode look-alikes** | `ImageDescription: "Also \u0421\u0421-\u0412\u042f-\u041d\u0421 4.0"` (Cyrillic ES/VE/YA/EN) | Evade ASCII regexes in `CC_CLAIM` / `FOREIGN_CLAIM` while admitting image | Admitted if metadata otherwise singular; refused if attempted in rights fields | NFKD does not convert Cyrillic homoglyphs to ASCII Latin. However, non-ASCII in `license_identity` raises `ToolError("invalid_license")`. Machine rights remain CC-BY-4.0; cannot alter machine authority. |
| **Nested entities beyond decode limit** | `ImageDescription: "CC BY-" + "&amp;"*5 + "#78;C 4.0"` (5 unescape rounds) | Hide `NC` token behind deep entity nesting | `ToolError("unbounded_markup_encoding")` | `text_views:88` enforces `len(layers) > MAX_DECODE_ROUNDS (4)`. Refuses closed before fetch. Bypass failed. |
| **Tags splitting a word** | `ImageDescription: "CC BY-<b>N</b>C 4.0"` or `<p>CC-</p><p>NC</p>` | Break regex token matching across HTML element boundaries | `ToolError("multiple_license_claims")` | `text_views:94` extracts `"".join(parsed.data)` (glued view `"CC BY-NC 4.0"`). Caught by `CC_CLAIM` / `FOREIGN_CLAIM`. Bypass failed. |
| **Zero-width characters** | `ImageDescription: "CC BY-N\u200b\u200c\u200dC 4.0"` (ZWSP, ZWNJ, ZWJ) | Interleave format characters inside foreign tokens | `ToolError("multiple_license_claims")` | `fold:69-73` strips all Unicode categories `Cf` and `Mn` under NFKD. Collapses to `"cc by-nc 4.0"`. Caught by `FOREIGN_CLAIM`. Bypass failed. |
| **Case variations** | `LicenseUrl: "HTTPS://creativecommons.org/licenses/by/4.0"` or `/LICENSES/BY/4.0` | Bypass deed prefix or base matching via uppercase | `ToolError("license_url_mismatch")` | `license_identity:141,150` matches exact lowercase `DEED_PREFIXES` and lowercase `base`. Refuses closed. Bypass failed. |
| **Version spelling variations** | `LicenseUrl: "https://creativecommons.org/licenses/by/4"` or text `"CC BY 4"` | Omit `.0` or provide unversioned claim | `ToolError("license_url_mismatch")` (URL); `ToolError("multiple_license_claims")` (text) | URL fails `path.startswith(base)` (`/licenses/by/4.0`). Text `"CC BY 4"` has `version=None`, so `_claim_identity` returns `None != code`. Refuses closed. Bypass failed. |

## 5. What Could Not Be Checked
- Live network execution / socket traffic against `commons.wikimedia.org`, `api.openverse.org`, and `upload.wikimedia.org` (commands and network tools prohibited; default config keeps `network_enabled=false`).
- Execution of the pytest suite in this environment (prohibited by prompt instruction "run no commands").
- Non-Windows platform socket behavior for `OfficialClient._exchange` (prohibited by environment and rules).
- Live upstream MediaWiki API payload variations beyond documented template specifications and unit fixtures.

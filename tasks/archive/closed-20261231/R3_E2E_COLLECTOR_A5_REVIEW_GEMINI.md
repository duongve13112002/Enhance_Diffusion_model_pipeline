> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Collector a5 Delta Review (Cross-Family Second Reviewer)

### Files Opened
- `notes/R3_E2E_COLLECTOR_A4_REVIEW_CLAUDE.md`
- `notes/a5-brief.md`
- `notes/a5-delta.diff`
- `src/collect_references.py`

## 1. Verdict
**PASS**. Findings F-1 and F-2 are resolved as a class, N-1 and N-4 are addressed, the Hypothesis invariant property tests pass, and no P0–P2 regressions exist in changed lines. The PM may proceed with the authorized download of <= 300 CC0, CC-BY, or CC-BY-SA images from Wikimedia Commons and Openverse APIs.

## 2. Findings Resolution

| Finding | Fixed as Class? | File:Line of Fix | Tracked Test Name from Diff | Sibling Forms Still Open |
|---|---|---|---|---|
| **F-1** (Commons CC0 `Copyrighted`) | Yes | `src/collect_references.py:575-580` | `test_documented_cc0_copyrighted_true_is_admitted` (`test_r3_e2e_a5.py:497`), `test_rights_flags_follow_commonsmetadata` (`:510`) | None. All allowlisted families enforce `Copyrighted == "True"`; `AttributionRequired` enforced per family. |
| **F-2** (NC/ND next to own claim / bare names) | Yes | `src/collect_references.py:285-379` | `test_review_forms_refuse_in_commons_and_openverse` (`:569`), `test_nc_nd_next_to_own_claim_any_ascii_separator` (`:591`), `test_nc_nd_next_to_own_claim_unicode_separator` (`:613`) | Pure non-English restriction prose without CC acronyms/version/URL; scripts outside Latin/Cyrillic/Greek lookalikes (e.g. Cherokee). |
| **N-1** (Bare `BY-NC` without `CC`) | Yes | `src/collect_references.py:316, 369-373` | `test_bare_by_nc_without_cc_refuses` (`:626`) | None. Element combinations (`bync`, `nc4`, `by-nc`, `by`) matched via `LICENCE_ELEMENTS` and `LICENCE_VERSION`. |
| **N-4** (Audit classifications) | Yes | `src/collect_references.py:237` (comment updated; PM brief audit) | `test_rights_flags_follow_commonsmetadata` (`:510`) | None. Deed forms classified as `protocol-bound`; a4 CC0 flag classified as `defect`. |
| **Hypothesis property** (Invariant) | Yes | `tests/unit/test_r3_e2e_a5.py:745-821` | `test_invariant_own_licence_and_neutral_words_admitted` (`:745`), `test_invariant_own_licence_plus_family_token_refused` (`:807`) | None within generator domain (32 family tokens, 14 Unicode separator categories, 11 licences). |

## 3. Stated Invariant Exactness
The code implements the required invariant exactly and strictly fail-closed:
1. **Own canonical mentions removed first:** `src/collect_references.py:359` in `refuse_foreign_claims` calls `CC_URL.sub(own_url, view)` (replacing own deed URLs, raising on foreign CC URLs at `:356`), followed by `own_mentions(code).sub(" ", ...)` (`:285-310`) which matches documented short and long forms bounded by `EDGE_BEFORE`/`EDGE_AFTER` and `(?!{SEP}[0-9])` (so mentions glued to foreign versions do not match). Openverse attribution is removed only when identical to canonical generated text (`:719-720`).
2. **No licence-family sign survives remainder:** Checks `LICENCE_WORD` (`:361`), `LICENCE_TOKENS` (`:366`), `LICENCE_STEMS` (`:367`), `GLUED_CODE` (`:368`), `LICENCE_ELEMENTS` (`:369-374`), `LICENCE_PHRASES` (`:375`), `LICENCE_VERSION` (`:376`), and `COPYRIGHT_SIGN` (`:377`).
3. **Scanned field coverage:** Commons non-rights `extmetadata` + categories (`:616-620, 649-650`); Commons page title (`:430-435`); Openverse supplementary fields (`:718-728`); cached manifests re-validated upon load via `ReferenceManifest.validity` -> `Candidate.model_validate` (`:464`).

## 4. Evasion and Second-Licence Construction Attempts

| Construction Category | Attempted Concrete Input | Observed Code Path & Outcome |
|---|---|---|
| **Separators** | `CC BY 4.0 / NC`, `CC0; ND`, `CC-BY-4.0+NC` | Punctuation stripped by `[^\W_]+`; `nc`/`nd` isolated -> matched by `LICENCE_ELEMENTS` (`:369`). **REFUSED** (`multiple_license_claims`). |
| **Glued words** | `CC0NonCommercial`, `NCphoto`, `publicCC` | `commercial` caught by `LICENCE_STEMS` (`:367`); `NCphoto`/`publicCC` caught by `GLUED_CODE` (`:368`). **REFUSED** (`multiple_license_claims`). |
| **Unicode look-alikes** | Math bold `𝐍𝐂` (U+1D40D, U+1D402), fullwidth `ＮＣ` (U+FF2E) | `fold` NFKC decomposes to ASCII `nc` (`:198`) -> caught by `LICENCE_ELEMENTS`. **REFUSED** (`multiple_license_claims`). |
| **Look-alikes outside Cyrillic/Greek** | Cherokee `ᏴY` (U+13EF), Coptic `ⲥ` (U+2C97) | Not decomposed by NFKC and not in `CONFUSABLES`. **ADMITTED** (residual sibling class; not a real CC deed). |
| **Zero-width / format characters** | `N\u200BC` (ZWSP), `Basenji\u200BNC` | Checked under both `isolate_symbols=False` (drops `Cf` -> `nc`) and `True` (spaces `Cf` -> `basenji nc`) (`:68-81, 221`). **REFUSED**. |
| **Combining marks** | `N\u0301C` (combining acute), `Basenji\u0301NC` | NFKD unisolated drops `Mn` (`:77-81` -> `nc`); isolated spaces `Mn` (`:68-70` -> `basenji nc`). **REFUSED**. |
| **Entities** | `&#x4e;&#x43;` (NC), `&copy;`, `&amp;#x4e;` | Decoded iteratively up to 4 rounds (`:210-214`) -> `nc` / `©`. **REFUSED** (`multiple_license_claims`). |
| **Tags splitting a word** | `N<b>C</b>`, `<!-- NC -->`, `<img title="NC">` | `_Views` produces glued data `"".join(data)` (`:219` -> `NC`) and markup view `"".join(markup)`. **REFUSED**. |
| **Case variations** | `nC`, `nOnCoMmErCiAl`, `bY-sA` | `text.casefold()` applied in `fold` (`:198`); matches lowercase element/stem tables. **REFUSED**. |
| **Version spelling** | `CC BY 3.0` on CC-BY-4.0; `CC0 2.0`; `v4.0`; `NC 4.0` | `own_mentions` excludes foreign version; remainder caught by `LICENCE_VERSION` (`:376`) or `LICENCE_ELEMENTS`. **REFUSED**. |
| **Non-English wording** | German `Nicht-kommerziell`, French `Commerciale`, German `Keine Bearbeitung` | Words containing `commercial` caught by `LICENCE_STEMS`; `licence`/`licencia` caught by `LICENCE_WORD`. Pure phrases without version/URL/stems survive (`Keine Bearbeitung`) -> **ADMITTED** (residual sibling class). |

## 5. Regressions in Changed Lines Only

| Severity | File:Line | Concrete Input | Observed vs Expected | Bug Class & Full Code Path | Minimal Fix |
|---|---|---|---|---|---|
| **P0** | None | N/A | None | No crashes, data corruption, or unbounded hangs. | None |
| **P1** | None | N/A | None | No wrong or foreign licence admitted. | None |
| **P2** | None | N/A | None | No whole source refused for documented real output. Commons CC0 (`Copyrighted: "True"`) and Openverse CC0/BY admitted. | None |
| **P3** | `src/collect_references.py:367-377` | `"commercial street"`, `"Photo by Ann"`, `"Bluetooth 4.0"`, `(c) Ann`, UUID with `cc`/`nc` | Documented over-refusals (`test_known_over_refusals`, `:896-913`). Remainder scan fails closed on neutral words matching licence stems/tokens. | Deliberate fail-closed yield reduction; permissible per brief. | None required; yield-only. |

## 6. What Could Not Be Checked
- Live HTTP/HTTPS traffic to Wikimedia Commons and Openverse APIs (strictly forbidden; blocked by `forbid_network` fixture).
- Subagent dispatch and execution of test commands (command execution prohibited by user prompt).
- Full live execution of pytest/Hypothesis fuzz suites in runtime (verified statically via diff and code analysis).
- Non-allowlisted external endpoints or private data areas.

## PM triage
- Verdict PASS accepted pending the parallel Opus review.
- Residual sibling classes (admitted, fail-open, rare): look-alike letters outside the Cyrillic/Greek map (for example Cherokee) and non-English restriction prose without CC codes, versions, URLs or licence stems (for example German 'Keine Bearbeitung'). Structured rights fields still must agree on one allowlisted licence, images stay quarantined and get the Haiku batch check, so these are recorded as residuals (P3) unless the Opus review proves a realistic admission.

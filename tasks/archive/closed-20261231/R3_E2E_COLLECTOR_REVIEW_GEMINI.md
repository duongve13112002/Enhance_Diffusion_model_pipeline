> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Code Review: R3-E2E Reference Collector & Generator (Attempt 1)

## Files Opened
1. `notes/DECISIONS.md`
2. `notes/R3_E2E_COLLECTOR_TASK.md`
3. `notes/r3-e2e-acquisition-and-generation.md`
4. `notes/PREMORTEM.md`
5. `src/collect_references.py`
6. `src/review_references.py`
7. `src/tool_config.py`
8. `src/generate_images.py`
9. `src/README.md`
10. `src/r3-e2e-collector.example.yaml`
11. `tests/test_r3_e2e_collector.py`
12. `tests/test_r3_e2e_generator.py`

---

## Review Dimension Coverage

| Dimension | Status | Key Evidence / Citations |
|---|---|---|
| **Network Safety** | **FAIL** | Pinned public DNS (`src/collect_references.py:284-288`), no proxies/redirects (`src/collect_references.py:358-361`), strict hosts (`src/collect_references.py:60-61`), bounded timeout/retries/pacing (`src/collect_references.py:340-374`). **Defect**: 300-image cap enforced (`src/collect_references.py:549`), but 600 MB cumulative storage cap is completely missing. |
| **Licence Handling** | **WARN** | Strict ASCII reconciliation against HTTPS CC deeds (`src/collect_references.py:87-112`), Unicode/homoglyph rejection (`src/collect_references.py:89`), attribution required (`src/collect_references.py:155-156`), unknown/NC/ND rejected (`src/collect_references.py:98, 205`). PDM-1.0 allowed in example YAML (`src/r3-e2e-collector.example.yaml:14`). |
| **Quarantine & Promotion** | **WARN** | Content-addressed SHA-256 dirs (`src/collect_references.py:633-644`), strict containment under `data/private/r3-e2e` (`src/tool_config.py:45-77`), fresh metadata-free PNG (`src/collect_references.py:420-428`), atomic rename, no overwrites (`src/review_references.py:354-356`). Deduplication ignores approved cache (`src/collect_references.py:593-605`). |
| **Claude Review Budget** | **FAIL** | Read-only ledger preflight (`src/review_references.py:101-127`), stops on failure (`src/review_references.py:275-296`), no credentials in tests. **Defect**: Deadlock prevents validating ~50 images only (Decision 205); `finally` block corrupts records with synthetic `needs_user` (`src/review_references.py:298-306`). |
| **Generator Integration** | **PASS** | Backend-neutral `AsyncImageGenerationClient` (`src/generate_images.py:140`), explicit int64 seeds (`src/tool_config.py:29, 140`), receipt & output hashes verified (`src/generate_images.py:146-157`), exclusive run directory (`src/generate_images.py:132`), no blank-canvas substitution. |
| **Configuration** | **PASS** | Strict Pydantic models (`forbid` extra, frozen, no NaN/inf, `src/tool_config.py:80-84`), endpoints/limits validated, duplicate YAML/JSON keys rejected (`src/tool_config.py:204-245`), opt-in `network_enabled: false` default. |
| **Test Quality** | **WARN** | 174 synthetic CPU tests verify error refusals, parser rules, doubles and invariants. Real network APIs, Claude VLM responses, GPU inference, and multi-concept live loads remain 100% untested. |

---

## Findings

| ID | Sev | File:Line | Scenario | Observed vs Expected | Minimal Fix | Blocks Download? |
|---|---|---|---|---|---|---|
| **F-01** | **P0** | `src/tool_config.py:86-126`<br>`src/collect_references.py:549, 616-654` | Quarantining up to 300 reference images (each up to 50 MiB). | **Observed**: Only `total_limit` (300 images) and per-image `max_bytes` (50 MiB) are enforced. Quarantined bytes can reach ~15 GB without triggering any limit.<br>**Expected**: Decisions 200c/203c (`notes/DECISIONS.md:3`) strictly mandate "at most 300 open-licence images, at most 600 MB". 600 MB total cap must be enforced before downloading/writing. | Add `max_total_bytes: StrictInt = Field(default=629145600, le=629145600)` to `CollectorConfig`. In `collect()`, sum disk bytes of cached/new assets and abort before write if total exceeds cap. | **YES** |
| **F-02** | **P1** | `src/review_references.py:137-142, 195-197, 419-421` | Quarantined 200-300 images; user configures `max_claude_calls: 5` (batch 10) to validate ~50 images per Decision 205 (`notes/DECISIONS.md:4`). | **Observed**: `requests_for_review()` batches *all* pending images (`pending = sorted(set(assets) - set(records))`). `check_budget()` checks `planned (20) <= max_claude_calls (5)` and aborts with `review_call_budget_exceeded`. Setting `max_claude_calls: 20` violates Decision 205 usage economy.<br>**Expected**: Slices pending assets to at most `max_claude_calls * batch_size` so Claude reviews ~50 images while remainder safely stay quarantined for later user review. | In `requests_for_review()`, slice `pending = pending[:config.review.max_claude_calls * config.review.batch_size]` and calculate planned calls from sliced count. | **YES** |
| **F-03** | **P1** | `src/review_references.py:298-306` | Transient error or early exit during Claude review. | **Observed**: `finally:` block writes synthetic `ReviewRecord(decision="needs_user", reviewer=model_id, reason="review_incomplete")` for *all* unreviewed assets to `review-records.json`. Subsequent runs exclude them from `pending`, permanently blocking Claude from ever reviewing them.<br>**Expected**: Only images evaluated by Claude should be recorded. Unreviewed assets must remain unrecorded so review can resume. | Remove synthetic record injection from `finally:`. Only export `needs_user_manifest` for unreviewed/flagged assets. | **NO** |
| **F-04** | **P2** | `src/collect_references.py:392-398` | Querying Openverse API for reference concepts. | **Observed**: Search `params` omit `source: "wikimedia"`. Openverse returns multi-source results, and `src/collect_references.py:243` rejects non-Wikimedia sources client-side, causing searches to exhaust `max_pages_per_query` with 0 collected assets.<br>**Expected**: Query parameter includes `"source": "wikimedia"` to retrieve Wikimedia uploads directly. | Add `"source": "wikimedia"` to Openverse query `params` in `OfficialClient.search()`. | **NO** |
| **F-05** | **P2** | `src/collect_references.py:575-576, 707-708` | MediaWiki search returns `clcontinue` in top-level `continue` block (categories truncated across generator batch). | **Observed**: Line 575 raises `ToolError("incomplete_categories")` outside candidate loop. Caught by concept outer block (`src/collect_references.py:707`), immediately marking entire concept as `"failed"` and aborting remaining queries.<br>**Expected**: Incomplete categories should reject the specific candidate or paginate, without aborting the entire concept. | Move incomplete category check to candidate evaluation or handle continuation without failing concept. | **NO** |
| **F-06** | **P2** | `src/collect_references.py:593-605, 617` | Collector rerun after promotion where search returns an already approved asset. | **Observed**: `existing` (line 593) and `assets.get(digest)` (line 617) only check `assets` (quarantine), not `previously_approved`. Image is re-downloaded and stored in quarantine, duplicating the approved asset.<br>**Expected**: Check union of `previously_approved` and `assets` before download. | In `collect()`, check `{**previously_approved, **assets}` when matching download URL or hash digest. | **NO** |
| **F-07** | **P3** | `src/r3-e2e-collector.example.yaml:14`<br>`src/tool_config.py:32` | Configuring accepted licences. | **Observed**: `accepted_licenses` in example YAML and `LICENSES` include `PDM-1.0`.<br>**Expected**: Decision 200c/203c (`notes/DECISIONS.md:3`) limits collection to "(CC0, CC-BY, CC-BY-SA)". PDM-1.0 is a public domain mark, not an open licence. | Remove `PDM-1.0` from default `accepted_licenses` in example YAML. | **NO** |

---

## Test Suite Analysis

### What the Tests Prove
- Strict offline refusal of non-compliant licences (NC, ND, unverified, deed mismatches) and Unicode homoglyphs (`test_reject_missing_nc_nd_unverified_license`, `test_reject_license_url_mismatch`).
- Strict SSRF / network confinement: rejects private IPs, unapproved hosts, HTTP redirects (302), and unapproved DNS resolution (`test_reject_ssrf_hosts`, `test_reject_ssrf_redirect_and_private_dns`).
- EXIF stripping, fresh RGB PNG reconstruction, and payload size bounds (`test_sanitize_exif_metadata`, `test_abort_oversized_download`).
- Atomic manifest writes and tamper detection on promotion (`test_atomic_manifest_commit`, `test_promotion_refuses_tampered_hash`).
- Claude review doubles require unanimous absence of flags, and budget preflight reads ledger without mutation (`test_every_flag_or_uncertainty_requires_user`, `test_budget_remaining_is_read_only`).
- Generator client double binds model identity, request policy, explicit seeds, and geometry (`test_generation_manifest_complete`, `test_generation_receipt_binding_and_cleanup`).

### What Remains Untested
- **600 MB Cumulative Cap**: Entirely absent from implementation, hence 0% test coverage.
- **Live Network & Real API Contracts**: Wikimedia Action API generator/imageinfo shapes, continuation tokens (`clcontinue`), Openverse v1 fields/source filtering, and real HTTP responses have never been called.
- **Live Claude Review**: Real Anthropic API calls, image batch payloads (`ClaudeImage`), and vision classification accuracy.
- **Live GPU Generation**: Real model loading, CUDA leases, and VRAM management under load.
- **Operating Systems**: Tested on Windows CPU only; Linux filesystem and permission semantics unverified.

---

## Ambiguities and Questions for User / PM
1. **Public Domain Mark (PDM-1.0)**: Decision 200c/203c states "(CC0, CC-BY, CC-BY-SA)", but PREMORTEM.md and config include `PDM-1.0`. Should `PDM-1.0` be strictly excluded from reference collection?
2. **Openverse Anonymous Rate Limits**: Without API keys, Openverse limits anonymous requests. Should collection prioritize Wikimedia Commons and use Openverse strictly as secondary fallback?

---

## Final Verdict

**VERDICT: FAIL (Download Readiness Rejected)**

**Blocking Reasons**:
1. **P0 (Finding F-01)**: Absence of the authoritative 600 MB total quarantine storage cap violates Decision 200c / 203c (`notes/DECISIONS.md:3`).
2. **P1 (Finding F-02)**: Claude review budget logic deadlocks when collection exceeds 50 images, preventing validation of "about 50 only" per Decision 205 (`notes/DECISIONS.md:4`).

## PM triage
- Blocking for the download (fix in collector a2, each with a tracked test): F-01 (600 MB total cap on stored bytes, counted after PNG re-encoding, checked before every write; P1 rather than P0 since nothing has been downloaded), F-02 (review only the configured ~50 sample; remainder stays quarantined, R-176), F-03 (no synthetic records for unreviewed assets).
- Fix in a2, non-blocking: F-04 (Openverse source filter, verify the parameter in the official API docs first), F-05, F-06.
- F-07 / Q1: user decisions 200c/203c name CC0, CC-BY, CC-BY-SA only; PDM-1.0 is excluded from the committed profile (PM decision pending user review).
- Q2: Wikimedia Commons first, Openverse secondary (PM proposal).
- Gemini could not run tests; the implementer reproduces each finding before fixing.

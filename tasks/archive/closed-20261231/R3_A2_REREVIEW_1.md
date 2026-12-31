> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A2 attempt 2: re-review 1 of 2 (delta only)

- **Reviewer:** Claude Opus 5.5 (`claude-opus-5-5`), independent QA, reviewer 1 of 2 (high-risk). I did not write the fix.
- **Scope:** `git diff b941157 26e06b5` in `.tmp/worktrees/r3-retrieval-a2` (branch `r3-retrieval-a2`, HEAD `26e06b5`, clean). Covers the PM triage T1-T7, D2 and D7, and the "Attempt 2" record in `tasks/R3_A2_KNOWLEDGE_AUTO_RETRIEVAL_TASK.md`.
- **Rules applied:** CLAUDE.md section 13. This is a single-pass re-review of the delta: each triage item is checked as a class, and the changed lines are checked for regressions. An issue in unchanged code fails the attempt only if it is P0 or P1.
- **Verdict:** **ACCEPT WITH RESIDUALS.**
  - Every triage item is fixed as a class.
  - I found no P0-P2 regression.
  - There is one P3 test-adequacy finding (RR1-1). It does not block.
  - The six proposed residuals are all fail-closed or non-authorization issues, at P3 or below.

## Triage items

| Item | Verdict | Evidence |
|---|---|---|
| T1 (my F-1, P1): rights and transfer currentness on every surface | Fixed as a class | **Shared helper.** `_authorization_current` and `_policy_head_current` (`knowledge_production.py:2399-2439`) gate all three surfaces:<br>- the auto freeze recheck (`_require_current_selection`, `:856-925`), with horizon `evaluated_at + min_rights_validity_seconds`;<br>- the curator `/bundles` freeze, with horizon `evaluated_at`;<br>- the blob route (`_require_entry_authorization_current`, `:1168-1212`), which reads the asset, rights and transfer heads in one `read_snapshot` (`:1114-1123`) and rechecks `may_send_to_cloud` against the current retention profile.<br>**Snapshot binding.** `snapshot_authorization` (`knowledge_auto_bundles.py:753-790`) binds the payload digests of the snapshot document and cross-checks them against the typed record.<br>**My F-1 scenarios** (rights revoked, withdrawn, cloud right revoked, after activation) are tracked in `test_current_rights_and_transfer_heads_gate_every_surface_t1`: 3 surfaces × 6 drifts (editor right revoked, withdrawn, cloud revoked, expiry inside the horizon, transfer narrowed, and an unchanged re-approval that must pass). The cloud retention and projection sibling is `test_cloud_blob_route_follows_the_current_cloud_profile_t1`. All pass. |
| T2 (my F-2, P2): script families | Fixed as a class | Families now come from Script and Script_Extensions in the generated `knowledge_unicode.py`, which imports only `bisect`; `git grep` finds no `regex` import under `src/`. Probe results:<br>- U+30FC with hiragana → {HAN};<br>- ª and º → {LATIN};<br>- ℓ → neutral;<br>- Kelvin and Ångström signs → LATIN;<br>- U+3005 → HAN;<br>- U+0640 and U+02BC → neutral;<br>- Tangut → TANGUT.<br>The coverage test (`test_unicode_tables_are_ordered_and_cover_every_runtime_letter`) checks every runtime letter with no UNLISTED letter, and it ran. |
| T3 (P3): invisible and blank characters, normalization v2 | Fixed as a class | **Probe:** the Hangul fillers U+3164 and U+FFA0 and the braille blank become a space. U+115F, U+1160, U+180E, the soft hyphen, CGJ, VS16, VS256, tag characters and the word joiner are removed. U+1D159 is kept (residual).<br>**Fixpoint sweep:** `"a" + chr(c) + "b"` over every non-surrogate code point gave **0** `*_normalization_unstable` results. |
| T4 (my F-3, P3): bound applied after casefold | Fixed | **Probe:**<br>- `"ß"*4096` → `keyword_too_long`; `"ß"*2048` → accepted;<br>- with `max_query_characters=64`: `"ß"*33` and `"ﬃ"*22` → refused, `"ß"*32` → accepted;<br>- U+0390 recomposes under NFC, so it does not lengthen and is correctly accepted.<br>**Config cross-check** (`config.py:4055`): it runs only when the route is enabled, and every checked-in profile uses 4096. |
| T5 (P3): `_raw_cosine` | Fixed | Power-of-two scaling is exact; the sqrt of a value scaled by 4^k is exactly 2^k times the sqrt. Non-finite or zero input raises. Tracked tests pass. |
| T6 and T7, D2, D7 | Fixed | The tracked tests for deadline, drain, sidecar, frozen bound, expired-replay 410 (D2), destination key (D2), and per-candidate byte and pixel drops (D7) all pass. `KnowledgeImagePixelBoundError` is a subclass of `KnowledgeImportError`, so other callers are unaffected. |

## Questions from the coordinator

1. **Exclusive expiry at the horizon.** This is correct. `rights_valid_after` uses `expires_at > instant` (`knowledge_auto_bundles.py:793-805`), which matches the binding gate (`references.py:427-431`, `decision_time >= expiry` means expired). A naive expiry fails closed. The con_02 boundary test pins both sides (equal → dropped, +1 µs → kept), and author mutant M6 is killed.
2. **Curator freeze returns 409 when current rights have expired.** This is correct and fail-closed, but in practice the earlier gates refuse first.
   - **Probe:** rights-1 was set to expire at NOW+1 h, the selection retrieved at NOW, and the freeze run at expiry -1 µs, 0 and +1 µs. The results were 422 `bundle_selection_not_accepted`, then 409 `retrieval_result_changed` twice. No operation file was written in any case.
   - So the new horizon in the helper is defensive on this path. It does not change any observable curator result that I could reach.
   - **The curator suites pass unchanged.** `git diff b941157 26e06b5 -- tests/unit/test_knowledge_index.py tests/unit/test_knowledge_api.py` is empty, and both files pass (part of the 540 below).
3. **The two intentionally changed attempt-1 tests are justified.**
   - **Tangut pin.** The Script property names Tangut, so the attempt-1 "UNNAMED" bucket is gone and Tangut plus Latin is refused as mixed. This is the T2 fix itself.
   - **con_03 cloud replay.** Under decision D2 the destination is part of the idempotency key. A cloud request for the same job and ledger is therefore its own operation and replays as itself, not as a 409. Author mutant M3 is killed by con_03.
   - **Other edits.** I compared code points against b941157: the other edited literals (İSTANBUL, Hòa, U+E000, U+0378) only changed from literal characters to escapes, and the code points are identical.
4. **The Unicode table is reproducible.** `regex` 2026.9.10 and `unicodedata` 15.0.0 are installed, so `test_unicode_tables_match_the_unicode_properties` ran and was not skipped. It re-derives the table with `scripts/generate_knowledge_unicode_tables.py` and compares bytes, and it passed. `regex` is imported only inside the generator's `main()` and in that test; there is no runtime dependency.
5. **No proposed residual is P0-P2.** See the next section.

## Residuals assessed (none is P0-P2)

| Residual | Assessment |
|---|---|
| T1-r: applicability, publisher, source and provenance not rechecked | These are not authorization records. Applicability drift affects match quality inside one activated snapshot, as the curator path already tolerated (CON-01). P3. |
| T1-b: blob route does not recheck assertions or open conflicts | Authorization (asset, rights, transfer and cloud) is rechecked per read. The bytes are hash-bound, and the bundle cannot outlive the rights or its own expiry (410). The issue is the semantic freshness of an already frozen bundle. P3. |
| "5µm" stays mixed | Refused with 422 `keyword_mixed_script`, so it fails closed. Sibling: `"aͅ"` also casefolds into Greek and is refused. This is the same class (casefold moves the script). P3. |
| Latin with CJK stays refused | Fails closed. Highly Restrictive (UTS #39) is a product proposal for the PM. P3. |
| U+1D159 kept | A visible So symbol. It changes only the request digest and the embedding text, not authorization. P3. |
| Tiny-norm vectors refused | Fails closed. Inside `_raw_cosine`, any finite non-zero vector is scaled so that its largest component lies in [0.5, 1), so the norm cannot underflow there. P3. |

## Findings

### RR1-1 (P3, non-blocking): the new conflict scope for rights and transfer policy has no tracked test

- **Bug class:** test adequacy for a behaviour change introduced by the delta.
- **Location:** `src/image_correction/knowledge_production.py:879-880`. `_require_current_selection` now adds `authorization.rights_policy_id` and `transfer_policy_id` to `touched_ids`, so an open DRAFT conflict on a rights or transfer record blocks both freezes with 409 `open_conflict`. This applies to the curator `/bundles` freeze too. The task file does not list it among the behaviour changes.
- **Steps:**
  1. Mutant R3 deletes those two lines.
  2. Run the focused tests `tests/unit/test_knowledge_auto_bundle_service.py tests/unit/test_knowledge_index.py -k "conflict or gate_every_surface"` with `-n 2`, on the control and on the mutant.
  3. Run my probe `test_probe_open_conflict_on_policy_record_blocks_auto_freeze`: a DRAFT conflict whose members are `rights-1` and `publisher-1` (same domain), then the auto freeze.
- **Observed:**
  - Control: 32 passed. Mutant: 32 passed, so the mutant **survives** the tracked tests.
  - My probe passes on the control (409 `open_conflict`) and fails on the mutant (`DID NOT RAISE`).
- **Expected:** a tracked test kills this mutant.
- **Why it matters:** the code is correct today. Without a test, a refactor could drop the scope silently, and a disputed rights record would no longer block freezes.
- **Minimal fix:**
  - Add the probe as a tracked case, rights record and transfer record, on the auto surface and the curator surface.
  - List this third behaviour change in the task file.
- **Status:** reproduced.

## Non-blocking notes

- **N-1:** A replay of an unexpired bundle (`freeze_auto_bundle` replay, `knowledge_production.py:1002-1014`) and `get_auto_bundle` still return the bundle metadata after its rights are revoked. The blob route refuses the bytes (409 `evidence_not_current`). This is fail-closed at the byte level and consistent with D2. Clients should treat a 409 from the blob route as authoritative.
- **N-2:** The threshold set binds `QUERY_UNICODE_VERSION = unicodedata.unidata_version` (`knowledge_auto_bundles.py:94`), not the table's `UNICODE_TABLE_VERSION`.
  - On a host whose Python carries a different UCD, a letter added after 15.0 gets its own `UNLISTED-*` family, which fails closed. The bound version would then not describe the script table.
  - CI and the profiles use Python 3.12 (UCD 15.0.0), so nothing is wrong today.
  - Option: bind both versions, or refuse to start when they differ.
- **N-3:** In `_policy_head_current`, the check `review.state is APPROVED` cannot be reached through the store API.
  - `KnowledgeRecord` refuses ACTIVE without APPROVED.
  - The store refuses the ACTIVE→DRAFT transition; my probe hit "knowledge lifecycle transition is not permitted".
  - The check is a valid defence in depth, but a mutant there would be equivalent. Not a defect.

## Mutants (mine, each with an unchanged control on the same focused tests, `-n 2`)

| Mutant | Target | Control | Mutant | Result |
|---|---|---|---|---|
| R1 | Blob-route cloud recheck disabled (`if False and current and bundle.destination == "cloud"`, `knowledge_production.py:1197`) | 7 passed | 1 failed (`test_cloud_blob_route_follows_the_current_cloud_profile_t1`) | killed |
| R2 | `snapshot_authorization` stops comparing the rights digest with the typed record (`knowledge_auto_bundles.py:780`) | 23 passed | 1 failed (`test_snapshot_authorization_binds_rights_and_transfer_payloads_t1[overrides1-False]`) | killed |
| R3 | Rights and transfer IDs dropped from the conflict scope (`knowledge_production.py:879-880`) | 32 passed | 32 passed | **survived** the tracked tests; killed by my probe (RR1-1) |

I spot-checked the author's mutants M1-M10 by reading their targets against the tests listed for them; I did not replay them.

## Tests run

All runs used the canonical `.venv` (Python 3.12.10) read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider` and `--no-cov`. A plugin asserted the import origin of `image_correction` at `pytest_configure`, and basetemps were under `.tmp/a2-rereview1/`. Every result class is `unit` or `mock_contract`.

| Run | Result |
|---|---|
| Delta files in the worktree, `-n 2`:<br>- `test_knowledge_auto_bundles.py`, `test_knowledge_auto_bundle_service.py`, `test_knowledge_auto_bundle_inputs.py`;<br>- `test_knowledge_index.py` and `test_knowledge_api.py` (unchanged curator suites);<br>- `test_knowledge_import.py`, `test_reference_retrieval.py`, `test_evidence_hash_scopes.py`, `test_knowledge_server.py` | 540 passed, 4 skipped. Every skip is a symlink-capability skip on this Windows host. The Unicode regeneration test ran. |
| `--hypothesis-profile=explore`, `-n 2`, `test_knowledge_auto_bundles.py` and `test_reference_retrieval.py` | 120 passed. A statistics run confirmed 2000 examples per property. |
| My probes (`test_rr1_probes.py`) in a `git archive` copy of 26e06b5 under `.tmp/a2-rereview1/tree` | Curator expiry boundary (3 cases), script classes, invisible and blank characters, casefold length bound, full single-code-point fixpoint sweep (0 unstable), policy-record conflict (2 cases): all pass on the control |
| Mutants R1-R3 plus controls | See the table above |

## not_run

| Item | Reason |
|---|---|
| Full suite | Not allowed for worktrees or reviewers; the Ubuntu CI run is the canonical full suite. |
| Ruff and mypy | Run by the author and again by the PM at integration; I had no concrete suspicion. |
| `test_config.py` and `test_wp12_service_profiles.py` | T4 changed only an enabled-route cross-check. Its tracked test `test_index_query_bound_above_the_contract_cap_is_refused_t4` is in the service file and passed, and every profile uses 4096. |
| Author mutants M1-M10 replay | Decision 110: reviewers sample results and add at most 3 mutants of their own. |
| Linux, GPU and live runs | The scope is CPU unit and contract work only. |

## Cleanup

- **Deleted:** `.tmp/a2-rereview1/` (about 60 MB: the review tree copy, mutants, probes, basetemps and OS-temp redirect). I checked it for reparse points first and found none.
- **Processes:** none of mine were left running.
- **Left in place:** the delta-test run inside the worktree created per-test `project_tmp` directories under `.tmp/worktrees/r3-retrieval-a2/.tmp/tests/`, created by the shared `tests/conftest.py` fixture. Reviewer 2 runs the same tests in that worktree at the same time, and the directory names come from the same node IDs, so I cannot tell my directories from theirs. I left `.tmp/tests/` for the PM to remove together with the worktree.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A2 independent review 1 (first review, single pass)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), fresh agent, reviewer 1 of 2 (high-risk). Agent review under user delegation, not human review.
- **Candidate:** branch `r3-retrieval-a2`, commit `d70918e` against parent `94a221a` (32 files, +6086/-116).
- **Mode:** Claude-only. CPU only, no network, no GPU, no keys; `.secrets/` never opened.
- **Verdict:** **RETURN.** One P1 (wrong authorization: revoked or withdrawn rights still granted) and one P2 (valid single-script keywords refused). One P3 and several non-blocking notes.

## Environment and import origin

Canonical interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>\src` (plus `<worktree>` for probes that reuse the labelled test doubles), TEMP/TMP and `--basetemp` under `.tmp/a2-review1/`. `image_correction.__file__` was asserted to be `<worktree>\src\image_correction\__init__.py` before the runs, and by a session-start plugin inside every mutant run.

## Findings

### F-1 (P1, reproduced): selection and blob serving trust the snapshot's rights and transfer policy after the store revoked or withdrew them

- **Bug class:** freeze-time currentness recheck covers only part of the evidence a selection depends on. Root cause: `_require_current_selection` (`src/image_correction/knowledge_production.py:820-871` at `d70918e`, the shared helper refactored from the curator freeze) checks open conflicts, the asset head and the assertion heads, but never the asset's linked `rights_policy_id` or `transfer_policy_id` records. The automatic route then binds `entry.rights` and the cloud check from the pinned snapshot (`knowledge_auto_bundles.py:581-588`, `895-899`, `916-944`), and the blob route rechecks only the asset head (`knowledge_production.py:1062-1068`, `read_auto_bundle_blob`).
- **Reproduction (probe `.tmp/a2-review1/probe_rights.py`, deleted after the run; essence below).** Reuse `tests/unit/test_knowledge_auto_bundle_service._service` (labelled embedding double, test-owned store). After index activation:
  1. `editor_right_revoked`: `store.create_version` of `rights-1` revision 2 with `USE_AS_EDITOR_INPUT: DENIED` (asset untouched), then `freeze_auto_bundle(_request())`, then `read_auto_bundle_blob(...)`.
  2. `rights_withdrawn`: revision 2 of `rights-1` with `lifecycle=WITHDRAWN`, same calls.
  3. `cloud_revoked`: revision 2 grants `SEND_TO_CLOUD` plus `cloud_retention_allowed=True`, rebuild and activate, then revision 3 sets `SEND_TO_CLOUD: DENIED`; freeze with `destination="cloud"`.

  Command: `python .tmp\a2-review1\probe_rights.py` with the environment above.
- **Observed:**
  ```
  editor_right_revoked store head: rights-1-v2 active
  editor_right_revoked freeze status: matched ... granted: ['index_text', 'use_as_editor_input']
  editor_right_revoked editor projection: ['dc1534c349a4']   blob route served bytes: 76 image/png
  rights_withdrawn store head: rights-1-v2 withdrawn
  rights_withdrawn freeze status: matched ... editor projection: ['dc1534c349a4']   blob route served bytes: 76
  cloud_revoked store head: rights-1-v3 active
  cloud_revoked freeze status: matched ... granted: ['index_text', 'send_to_cloud', 'use_as_editor_input']
  cloud_revoked editor projection: ['dc1534c349a4']   blob route served bytes: 76 image/png
  ```
- **Expected:** 409 `evidence_not_current` at freeze (as for a withdrawn asset, ATK-ID-06) and at the blob route; never a `cloud` bundle entry whose current store rights deny `SEND_TO_CLOUD` (ATK-ID-07).
- **Why it matters:** the automatic route has no curator in the loop. A revoked editor right or cloud right keeps flowing to editors, including Gemini, until someone rebuilds and activates the index. With a *withdrawn* rights record the rebuild itself fails (`knowledge_index.py:376`, `_required_record` refuses an inactive link), so the stale snapshot, and the leak, persist. This is wrong authorization, which decision 130 says always blocks.
- **Sibling sweep:** rights record revised (reproduced), rights record withdrawn (reproduced), cloud right revoked (reproduced); transfer policy narrowed (reasoned: `transfer_policy_id` is not in `touched_ids`, so `allowed_transfers` and `requested_transfers` come from the snapshot); blob route (reproduced, asset-only recheck); curator freeze (reasoned: the same shared helper, so the gap pre-exists there; the auto route newly automates it). Applicability revisions are tolerated on purpose by `test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01`; see note N-3.
- **Minimal fix:** in `_require_current_selection`, add each asset's `rights_policy_id` and `transfer_policy_id` to the touched ids. Require their heads to be ACTIVE and APPROVED, and require their canonical payloads to equal the snapshot document's frozen `rights` and `transfer` entries (the same comparison already used for assertions). In `read_auto_bundle_blob`, also recheck the rights head against `entry.rights.version_id`. Add tests for the three reproduced variants plus a transfer-policy revision, at freeze and at the blob route.

### F-2 (P2, reproduced): the letter-script heuristic refuses valid single-script keywords

- **Bug class:** script identity is derived from the first word of the Unicode character name (`letter_script_families`, `knowledge_auto_bundles.py:426-444`) instead of the Unicode Script property. Letters that Unicode assigns to Latin, or to Common with Hiragana/Katakana extensions, get a spurious "script", so a single-script keyword fails `keyword_mixed_script` (`:476-481`) and the whole request is refused with 422.
- **Reproduction (probe `.tmp/a2-review1/probe_scripts.py`, deleted).** `normalize_auto_bundle_request` on a one-keyword request with `max_keywords=8, max_query_characters=4096`:
  ```
  ja_coffee  "コーヒー"     families=['HAN','KATAKANA-HIRAGANA'] -> 422 keyword_mixed_script
  ja_beer    "ビール"       -> 422 keyword_mixed_script
  es_ordinal "1ª edición"   families=['FEMININE','LATIN'] -> 422 keyword_mixed_script
  pt_ordinal "3º andar"     families=['LATIN','MASCULINE'] -> 422 keyword_mixed_script
  litre      "5ℓ bottle"    families=['LATIN','SCRIPT']   -> 422 keyword_mixed_script
  controls: "赤いカップ", Vietnamese, Korean, Thai and Arabic keywords -> accepted
  ```
- **Expected:** U+30FC KATAKANA-HIRAGANA PROLONGED SOUND MARK (Lm, Script=Common, Script_Extensions=Hira Kana) belongs to the HAN family; U+00AA and U+00BA (Lo, Script=Latin) are Latin. These keywords are single-script and must be queried.
- **Why it matters:** every katakana word with a long vowel (very common: コーヒー, ビール, スーパー, ケーキ) refuses the entire multi-keyword request, so the correction job gets no references for any keyword. The failure is closed (no wrong reference), so the PM may accept it as a pinned residual. As code it is a wrong refusal of valid input.
- **Sibling sweep:** probed U+30FC, U+30FB (Po, neutral, fine), ª, º, ℓ, plus controls (CJK + kana + Hangul, Vietnamese, Thai, Arabic). Pinned by the author as intended: µ to Greek mu (`test_script_family_edges_are_pinned`). Not probed: other Lm letters with non-script name prefixes.
- **Minimal fix:** map the `KATAKANA-HIRAGANA` prefix to `HAN`. Treat `Lm` letters as neutral, as `MODIFIER LETTER` already is. Map `FEMININE ORDINAL INDICATOR` and `MASCULINE ORDINAL INDICATOR` to `LATIN`. Pin each case, and the remaining name-prefix residuals such as ℓ, in `test_script_family_edges_are_pinned`.

### F-3 (P3, reproduced): a fixed 4096-character contract cap undercuts the configurable query bound

- **Bug class:** a schema limit silently overrides a validated setting. `AutoBundleKeyword.query` and `AutoKeywordResolution.query_text` are capped at `_MAX_QUERY_INPUT_CHARACTERS = 4096` (`knowledge_auto_bundles.py:89, 150, 307`), while `knowledge.index.max_query_characters` accepts up to 1 048 576 (`config.py:3677`). The audit row reuses that setting as the query bound.
- **Reproduction (probe `.tmp/a2-review1/probe_length.py`, deleted):** with `max_query_characters=8192`, `"ß"*4096` normalizes to 8192 characters, passes `normalize_auto_bundle_request`, and is then refused by `AutoKeywordResolution` (`string_too_long`). In the service this surfaces only after the embedding call, as a generic 422 `invalid_request`. A 5000-character keyword is refused at parsing despite the 8192 setting.
- **Expected:** either a config cross-check `index.max_query_characters <= 4096` while the route is enabled, or contract caps derived from the setting; and a precise `keyword_too_long` before any embedding work.
- **Impact:** only for non-default profiles (all 14 use 4096). The failure is closed, so this does not block.

## Non-blocking notes (pending decisions and suspicions)

- **N-1 (D2):** a replay of an expired bundle returns 200 with that bundle. The blob route then answers 410, and the only way out is a new job id. I recommend that a replay past `expires_at` either answers 410 `bundle_expired` or refreezes under the same key, so A3 cannot mistake a dead bundle for success. This is a PM decision; the brief's literal text ("a repeat returns the identical bundle") supports the current behaviour.
- **N-2 (D7):** the blob verifier runs before the multiplicity clamp (`resolve_keyword`, `knowledge_auto_bundles.py:598-615`). A blob fault on a candidate that would be clamped away still fails the whole request with 409. This is fail-closed and acceptable; only the attribution is noisy.
- **N-3 (CON-01 vs ID-06):** a revision of the applicability record (facets) during or after activation is tolerated by design, so a stated-facet PASS can rest on a superseded applicability record. The PM should decide whether facets join the F-1 recheck (that would change the CON-01 test).
- **N-4 (deadline):** `public_request_timeout_ms` bounds the embedding call and the scoring. It does not bound `_require_current_selection` (`list_current` up to `record_scan_limit`) or the per-keyword blob read and decode in the owned threads; it is checked only between keywords.
- **N-5 (lifecycle):** `get_auto_bundle`, `read_auto_bundle_blob` and the replay path do not check `_closed`. The bundle file read bound is recomputed from the current k and `max_keywords`, so lowering them after a freeze can make an older stored bundle unreadable (500). The derived bound is not cross-checked against `knowledge.api.max_response_bytes`; real bundles are far below 64 MiB.
- **N-6:** POST body parsing precedes the scope dependency, so a curator-key request with malformed JSON gets 422 rather than 403. No data is exposed.
- **D8, D19, D20:** agreed. Profiles ship disabled with every value declared. The cross-checks run when the route is enabled. Serving `canonical_json_bytes` is correct. The curator `/knowledge-v1/bundles` routes still emit seed-ordered sets (pre-existing); a separate task is appropriate.

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Research evidence table | Read rows 1a-5c against the cited code (`reference_retrieval.py` cosine and fusion, `knowledge_api` auth seam, `service_boundary`, `safe_artifact_io`, `knowledge_import`) | Complete, written before code; no finding |
| Configuration audit | Read the `config.py` diff, `dev.yaml` and `linux-h200.yaml`; `git grep` shows the `auto_bundle` section in exactly the 14 profiles that carry the knowledge API; override tests located in the service tests (`_dev_payload` sets every field to a non-default value) | Rows complete, literals classified; F-3 |
| Selection correctness (raw-cosine gate, no fused threshold, ranking, k, k>1 same-identity) | Code read of `resolve_keyword`, `rank_scored_records` and `score_records_async`; properties under `--hypothesis-profile=explore` | No finding |
| Fail-closed invariants and evidence binding | Code read of `_require_current_selection`, the blob route recheck and the snapshot rights flow; probe | **F-1** |
| Authorization of `correction_retrieval` | Read the identity middleware, `authenticate` marker refusal, `_require_service_scope`, composition key separation and middleware order; read the route-table 403 test; mutant R2 | No finding |
| Snapshot pinning per transaction | Code read: `active` captured once under `_lock`, per-request retriever, `snapshot_id` check per keyword | No finding |
| Idempotency (job + ledger, D2 refreeze) | Code read of the per-key lock, operation file and replay path | N-1 |
| Rights validity horizon, cloud projection, `dropped_cloud_rights` | Code read; probe (cloud revoked) | Correct against the snapshot; stale against the store (F-1) |
| Blob route (allowlisted id, containment, links, `max_blob_bytes`, media allowlist, sha256 header) | Code read of `read_blob`, `read_bounded_project_file` use, `validate_raster_image` and the response headers | No finding beyond F-1 |
| Text ingress normalization | Code read; probe of script edges | **F-2** |
| Canonical serialization (F4/D20) | Code read of `_canonical_bundle_response` and the digest path | No finding |
| Decoder error paths (F2) | Code read of the catch-all at `_validate_image` | No finding |
| Disabled-route behaviour (F3/D19/D13) | Code read of config, composition and the directory pinning | No finding |
| Concurrency and lifecycle | Code read of the per-key lock cleanup, task registration and close | N-4, N-5 |
| Secrets | Tests use dummy keys written to a test-owned `.secrets` under `project_tmp`; no real secret path is read | No finding |
| Hash-scope impact | `test_evidence_hash_scopes.py` passed in my delta run | Claims accurate |
| Tests and Hypothesis | A2 files, explore profile, 3 reviewer mutants with controls | Adequate except F-1 and F-2 gaps; R3 is an equivalent mutant |
| Docs | Lean delivery: docs are due at acceptance; the task file matches the code except as F-1 shows | No finding |

## Tests, probes and mutants run

| Run | Result | Class |
|---|---|---|
| `pytest tests/unit/test_knowledge_auto_bundles.py test_knowledge_auto_bundle_service.py test_knowledge_auto_bundle_inputs.py -n 2` | 179 passed, 1 skipped (symlink privilege) | unit / mock_contract |
| Same three files, `-k property --hypothesis-profile=explore -n 2` | 5 passed | unit (property) |
| `test_knowledge_api`, `test_knowledge_server`, `test_reference_retrieval`, `test_evidence_hash_scopes`, `test_knowledge_import`, `test_knowledge_store`, `test_knowledge_runtime`, `-n 2` | 289 passed, 4 skipped (symlink privilege) | unit / mock_contract |
| Probe `probe_rights.py` (3 variants) | F-1 reproduced | mock_contract (labelled doubles) |
| Probe `probe_scripts.py` | F-2 reproduced | unit |
| Probe `probe_length.py` | F-3 reproduced | unit |
| Mutant R1: bundle-level cloud recheck disabled (`_validate_resolution`) | killed (1 failed); control 64 passed | mutation |
| Mutant R2: forged-marker stripping removed (identity middleware) | killed (1 failed); control 5 passed | mutation |
| Mutant R3: stated facet missing on record no longer marks the gate UNKNOWN | survived; **equivalent**, because `unknown_facts` independently forces NEEDS_REVIEW (`references.py:446-447`) | mutation |

Mutants ran on copied `src/` trees with `PYTHONHASHSEED=0`, `-n 2`, focused tests only, and an import-origin session plugin.

## not_run

- The full suite, ruff, flake8 and mypy: author-run, with no concrete suspicion (decision 111).
- The author's 11 mutants were not replayed; their targets did not change.
- The hash-seed sweep was not repeated; the D20 code was read instead.
- Symlink or junction tests: Windows privilege missing on this host.
- Live embedding, an HTTPS listener and real keys: out of scope for a CPU review.

## Cleanup

`.tmp/a2-review1/` (probes, basetemps, mutant trees and plugin) was deleted after this review was written. The shared `.tmp/tests/` and `.tmp/hypothesis/` directories also hold per-test directories from my runs, including dummy test-owned key files. They are interleaved with reviewer 2's concurrent runs and the implementer's runs, so I left them. The PM should purge them once both reviewers finish.

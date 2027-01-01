> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A2 review 2 (independent, high-risk, first review)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), reviewer 2 of 2, agent review under PM delegation. Claude-only mode. I did not write this change and did not read `tasks/R3_A2_REVIEW_1.md`.
- **Candidate:** commit `d70918e` against parent `94a221a`, worktree `.tmp/worktrees/r3-retrieval-a2`.
- **Emphasis:** the trust boundary and evidence binding. Every other dimension was covered once.
- **Verdict: RETURN.** There is one blocking finding (F1, P1, a wrong-authorization class) and four P3 findings. The rest of the attempt is strong. The identity middleware, scope allowlist, blob containment, sha-verified blob reads, idempotency, snapshot pinning and canonical serving all held under my probes.

## Findings

### F1 (P1, blocking, reproduced): the automatic route authorizes with stale rights and transfer policies from the snapshot

- **Bug class.** The store-currency recheck covers only asset and assertion heads. Rights and transfer authorizations are read from the snapshot, which is frozen at index build time, and are never rechecked against the current store head. This happens at freeze time and on the blob route.
- **Root cause.**
  - `knowledge_production.py:820-866` (`_require_current_selection`) builds `touched_ids` from asset ids, assertion ids and gate evidence ids only (line 832 onward). It never looks up the asset's `rights_policy_id` record or its `transfer_policy_id` record.
  - `knowledge_auto_bundles.py:581-588` (horizon and cloud gate) and `knowledge_auto_bundles.py:754-808` (rights gate, requested transfers) use `record.rights_policy` and `record.candidate.transfer_policy` from the snapshot.
  - The blob route (`knowledge_production.py:1062-1068`) rechecks only `_asset_head_current`.
- **Steps.** The probe is `.tmp/a2-review2/probes/test_review2_probes.py`, now deleted. It reuses the test-owned `_service` fixture from `tests/unit/test_knowledge_auto_bundle_service.py`.
  1. Seed the fixture corpus. Revise `rights-1` to v2, which grants `SEND_TO_CLOUD` and sets `cloud_retention_allowed=True` (approved, ACTIVE). Then activate the index.
  2. `freeze_auto_bundle(destination="cloud", job_id="job-c1")` returns `matched`. This is expected.
  3. The curator revises `rights-1` to v3, which removes `SEND_TO_CLOUD` (approved, ACTIVE). The index is not rebuilt.
  4. `freeze_auto_bundle(destination="cloud", job_id="job-c2")`.
  5. `read_auto_bundle_blob(after.bundle_id, digest)`.
  6. Sibling A: rights v2 with `expires_at = NOW + 10 s`, local destination, profile horizon 60 s.
  7. Sibling B: transfer policy `transfer-1` narrowed to `{"color"}`.
- **Observed** (command: pytest on the probe file, `-s`, canonical `.venv`, worktree `src`):
  - `AFTER revoke (cloud): matched ['rights-reference-v2'] ['index_text', 'send_to_cloud', 'use_as_editor_input'] editor_projection= ['dc1534c3']`, followed by `BLOB served after revoke: 76 bytes`.
  - Expiry sibling: `EXPIRY probe: matched [] bundle.expires_at - NOW = 0:10:00`. The rights expire at `NOW + 10 s`, but the bundle claims validity for 600 s.
  - Transfer sibling: `store allows {'color'}; bundle editor allowed_transfers = [['geometry']]`.
- **Expected** (brief behaviour 5, ATK-ID-07 and ATK-CON-02):
  - The cloud keyword resolves `no_match_above_threshold` with `dropped_cloud_rights`, or the request fails 409 `evidence_not_current`.
  - The expiring candidate is `dropped_rights_expiring`.
  - The bundle's `allowed_transfers` follow the current transfer policy, or the request fails 409.
  - The blob route stops serving once the rights head changed.
- **Why it matters.** A reference whose cloud transfer the curator has revoked is frozen into a `cloud` bundle and its bytes are served for transfer to a cloud editor (Gemini). This continues, unattended, until a curator happens to rebuild and activate the index. Rights that expire inside the horizon are used, and the bundle claims a lifetime beyond the rights expiry. Under AGENTS.md section 13, wrong-authorization defects always block.
- **Sibling sweep.**

  | Change after the snapshot | Result |
  |---|---|
  | Asset withdrawn | handled: 409 at freeze, 409 on the blob route (author test) |
  | Assertion revised | handled |
  | Open conflict | handled |
  | Rights: cloud revoked | **leaks** (reproduced) |
  | Rights: expiry shortened | **leaks** (reproduced) |
  | Rights: editor right revoked | same code path (reasoned) |
  | Rights record withdrawn | same code path (reasoned) |
  | Transfer policy narrowed | **leaks** (reproduced) |
  | Applicability facets revised | snapshot-pinned by design (CON-01 test); not claimed as a defect |

  The curator freeze shares `_require_current_selection`, so the curator `/bundles` route has the same gap. That part is pre-existing (reasoned). The automatic route is the new unattended path that the brief built to enforce ID-07 and CON-02.
- **Minimal fix (class level).**
  - Extend the currency check used by the automatic freeze, and preferably the curator freeze too: for every selection, the current head of `asset.rights_policy_id` and of the asset payload's `transfer_policy_id` must be ACTIVE and APPROVED, and its payload must equal the snapshot record's `rights_policy` and `transfer_policy` (canonical JSON). Otherwise return 409 `evidence_not_current`. Add both ids to `touched_ids` for the open-conflict check.
  - Apply the same rights-head (and expiry) recheck in `read_auto_bundle_blob`.
  - Add tests for each sibling row above, ideally one parametrized table.

### F2 (P3, reproduced): invisible non-`Cf` characters survive ingress normalization

- **Bug class.** Normalization removes `Cc`/`Cf` only. Default-ignorable code points in other categories are kept:
  - U+034F combining grapheme joiner (Mn);
  - U+FE00-FE0F and U+E0100-E01EF variation selectors (Mn);
  - U+2800 braille blank (So).

  Hangul fillers (U+115F, U+3164, U+FFA0, category Lo) are refused only when mixed with another script.
- **File and line.** `knowledge_auto_bundles.py:396-423`.
- **Steps.** `normalize_ingress_text("blue️ shoulder insignia", field="keyword")`; the probe is parametrized over 8 characters.
- **Observed and expected.** Observed: `U+FE0F Mn VARIATION SELECTOR-16: kept families=['LATIN']`, and the same for U+034F, U+FE00, U+E0100 and U+2800. Expected: removed, like ZWSP (ATK-UNI-05 class, invisible characters).
- **Wrong outcome.** Two visually identical keywords have different `query_text` and `request_sha256`. A retry that differs only by an emoji-style VS16 gets 409 `idempotency_conflict`, and the query embedding is perturbed. FTS tokens are unaffected.
- **Fix.** Drop, or refuse, the Unicode `Default_Ignorable_Code_Point` set (a named protocol table), and bump `QUERY_NORMALIZATION`.

### F3 (P3, reproduced): casefold expansion passes `keyword_too_long` and then fails as an internal validation error

- **Bug class.** Two length bounds disagree. The configurable `knowledge.index.max_query_characters` (up to 1 048 576) is checked after normalization, while the contract field `AutoKeywordResolution.query_text` has a fixed `max_length` of 4096.
- **File and line.** `knowledge_auto_bundles.py:307` and `:470`; there is no cross-check in `config.py:4038`.
- **Steps.** Set the service profile's `index.max_query_characters` to 8192 (valid with `max_keywords` 4). Send the query `"ß" * 3000`, which casefolds to 6000 characters.
- **Observed and expected.** Observed: the service raises a pydantic `ValidationError` (`query_text String should have at most 4096 characters`), and HTTP returns `422 invalid_request "Request validation failed."`, after the embedding call was spent. Expected: `422 keyword_too_long` before embedding.
- **Fix.** When enabled, cross-check `index.max_query_characters <= 4096`, or compare the normalized length with `min(configured, 4096)`. The facet-value sibling has no bound on `stated_facets`, so it cannot fail; requirement ids are ASCII-only.
- Shipped profiles use 4096, so the fault is fail-closed and only reachable through a non-default value.

### F4 (P3, reproduced at function level): `_raw_cosine` clamps NaN to 1.0

- **File and line.** `reference_retrieval.py:808-812`.
- **Steps.** `_raw_cosine((1e200,0,0), (-1e200,0,0))`.
- **Observed and expected.** Observed `1.0`; expected `-1.0` or an error. The overflow gives `inf/inf = nan`, and `min(1.0, nan)` returns `1.0`.
- **Why it matters.** Raw cosine is now the only threshold gate. The trigger needs non-normalized, very large vectors from an external provider, because `_validate_embedding_result` checks finiteness, model, dimensions and count, but not magnitude. The sibling `_normalized_cosine` has the same clamp (pre-existing).
- **Fix.** Scale by the maximum absolute component before the dot product, and raise when the cosine is not finite.

### F5 (P3, reproduced by a mutant): the "bundle outlives entry rights" validator invariant is untested

- **Mutant R2.** In `knowledge_auto_bundles.py:974`, the condition `entry.rights.expires_at is not None and entry.rights.expires_at < bundle.expires_at` was replaced by `False and ...`. `test_knowledge_auto_bundles.py` and `test_knowledge_auto_bundle_inputs.py` still gave 129 passed, 1 skipped, so the mutant **survived**.
- **Fix.** Add this case to `test_bundle_rejects_entries_that_break_the_selection_invariants`. The build path is covered by `test_bundle_expires_at_the_earliest_rights_expiry`; only the load-time defense is unpinned.

## Non-blocking notes (suspicions, design and nits)

- **N1 (D2).** The key `(principal, job, ledger)` makes a second destination for the same job a 409. Decision 156 allows mixed routes in one job (local and cloud), so A3 would have to mint job ids per destination. Recommendation: add `destination` to the operation key. Separately, a replay after expiry returns 200 with an already expired READY bundle. Recommendation: return 410 `bundle_expired` on replay, or allow a refreeze.
- **N2.** `NO_NEGATED_CONSTRAINT_CONFLICT` is recorded as PASS (`auto_pass`) without evaluating any negated facts, because the request carries none. Recommendation: annotate it as `negation_unchecked`, like `target_identity_unconstrained`, so the PASS is not success-shaped. A3 owns the source.
- **N3 (D9 with D6).** A top-ranked `NEGATIVE_EXAMPLE` or verification-only candidate whose identity differs from the next candidate clamps the keyword to top-1. That can discard an editor-capable reference and leave an empty editor projection. Fail-closed; a quality issue only.
- **N4 (D7 sibling).** An over-byte blob is dropped, but a blob over the pixel bound (`import_limits.max_image_pixels` lowered after import) fails the whole request with 409.
- **N5.** With the development loopback authorizer (no curator key) and the route enabled, any keyless loopback request is curator. The service key adds nothing, but the separation in ID-08 holds only for requests that carry the key. Consider requiring a curator key whenever `auto_bundle.enabled`.
- **N6.** `threshold_set_digest` binds model, revision, dimensions and the instruction hash, but not the embedding provider kind or dtype (managed fp32 versus external bf16). These can shift raw cosine near the threshold.
- **N7.** `drops` disclose the record ids and scores of rights-denied records to the service principal. Minor.
- **N8.** There is no cross-check that the worst-case bundle (`_auto_bundle_file_max_bytes`) fits `api.max_response_bytes`. A bundle that is stored but cannot be served would replay as a 502 forever. Unlikely with the current values (64 MiB). Reasoned.
- **N9.** Docs (configuration reference, `implementation-notes.md`, knowledge docs) are deferred to acceptance per lean delivery. The author's D-list and lessons are complete inputs for that.

## Pending decisions

| Decision | Assessment |
|---|---|
| D2 | Acceptable as fail-closed. I recommend adding `destination` to the operation key and returning 410 on an expired replay (N1). |
| D7 | Accept. A missing or corrupt blob, a non-raster or a media mismatch gives 409, and an oversize blob is dropped. The pixel-bound sibling is inconsistent (N4). |
| D8 | Accept. Probe: with only `enabled: true` plus a key path, 13 of 14 profiles validate. The 14th (`external-sglang-qwen-image-2-1.example.yaml`) fails on its pre-existing unfilled Qwen prompt-contract placeholder, which is unrelated. |
| D19 | Accept. The cross-checks are enforced at enable time (same probe); a disabled route drives nothing. |
| D20 | Accept. Byte equality of create and read is verified by test, and the digest already used canonical JSON. The curator `/bundles` non-canonical JSON is a pre-existing residual (separate task). |

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Identity: service key reaching curator routes | Read the middleware, `authenticate` and `_require_service_scope`. Probe through the real middleware: 12 path, method and encoding variants (trailing slash, HEAD, OPTIONS, uppercase, `%00`, `%0a`, `/openapi.json`, `/docs`, `/runtime-config.json`, `/knowledge-v1/records`). Keyless requests to the 3 auto routes. Author tests M04-M06, M09. | All 403 except the exact allowlist; keyless requests get 403 `service_identity_required`. No finding. |
| Identity: other principals' data | Owner check on get and blob; mutant R1 (owner check removed) | Killed by `test_auto_freeze_is_idempotent_per_principal_job_and_ledger_con_03` |
| Containment and ids (`..`, separators, NUL, confusables, long input, normalization collisions) | Read the `RegistryId`, `Sha256Digest`, `_BLOB_ID` and `_AUTO_BUNDLE_ID` fullmatch checks, `read_blob` and `read_bounded_project_file`. Ids are ASCII-only (Rust regex, fullmatch), so no normalization collision is possible. The author's traversal property ran under explore. | No finding |
| Idempotency and snapshot binding | Read the operation key and `request_sha256` (normalized; principal included), the per-key lock and the replay path | Holds. Design notes N1. |
| `threshold_set_digest` completeness | Enumerated every value that `resolve_keyword` and `score_records_async` read | All selection values bound; N6 |
| Rights, cloud and expiry | Code read plus store-revision probes | **F1** |
| Blob route sha verification before serving | `read_blob` passes `expected_sha256`, and the bytes are fully read and verified before the response. Author byte-flip test. | Holds |
| Error leakage | Every new error message read; composition errors | No paths or keys leaked; F3 misclassifies an internal error as 422 |
| Concurrency (freeze, read, rotation, close) | Read the lock lifecycle, `_retrieval_tasks` registration and snapshot materialization; author CON-01 and CON-03 tests | No finding |
| Unicode normalization | Code read, 8-character probe, author properties under explore | F2 and F3 |
| Scoring numerics | Function probe | F4 |
| Configuration audit | All 14 profiles declare every field (grep). Enabled-validation probe on all profiles. Every named audit test exists (grep). Validators read. | Complete; no missing row |
| Literal classes | Read the diff literals against the author's classification | Agree; no unclassified literal found |
| Hash-scope claims | Diff of the 4 scope tuples; `test_evidence_hash_scopes.py` (63 passed) | Claims accurate |
| Research evidence table | Present before code. Spot-checked 1c (`qwen_embedding_backend.py` L2 normalize after truncation) and 2b (`DevelopmentLoopbackAuthorizer` loopback grant) against the source. | Accurate |
| Lifecycle and cleanup | Directories only when enabled, per-key lock cleanup, close cancellation; no new subprocess | No finding |
| Secrets | Tests use test-owned roots and dummy keys; no `.secrets/` access in tests; no logging of keys | No finding |
| Tests and mutants | 3 own mutants plus an unchanged control | R1 and R3 killed, R2 survived (F5) |
| Docs | Deferred to acceptance (N9) | n/a |

## Tests and probes run (canonical `.venv`, read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `src`, import origin asserted)

| Run | Result | Class |
|---|---|---|
| The 3 A2 test files, `-n 2` | 179 passed, 1 skipped (symlink privilege) | unit / mock_contract |
| A2 properties (`-k property`), `--hypothesis-profile=explore`, `-n 2` | 5 passed | unit (property) |
| `tests/unit/test_evidence_hash_scopes.py`, `-n 2` | 63 passed | unit |
| Reviewer probes (rights, transfer, Unicode, middleware, casefold) | 13 run; F1-F3 reproduced; middleware clean | mock_contract (labelled doubles) |
| Profile enable probe (14 profiles) | 13 ok, 1 unrelated pre-existing failure | unit |
| Mutants: control, R1, R2, R3 (copied `src`, import-origin plugin, focused files, `-n 2`) | control passed 50/50; R1 killed; R2 survived; R3 killed | mutation |

## not_run

- The full suite, ruff, flake8 and mypy. Lint was not rerun because there was no concrete suspicion (decision 111).
- Delta suites beyond the A2 files and the hash-scope file.
- Symlink tests (host privilege).
- Live, GPU, network and real keys.
- The curator `/bundles` freeze probe for F1 (reasoned through the shared function).

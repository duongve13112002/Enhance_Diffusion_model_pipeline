> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A2 attempt 2 re-review, reviewer 2 of 2

- Scope: the delta `git diff b941157 26e06b5` in worktree `.tmp/worktrees/r3-retrieval-a2`, branch `r3-retrieval-a2`, head 26e06b5.
- Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), as an independent re-review. I did not write the fix and did not read `tasks/R3_A2_REREVIEW_1.md`.
- Date: 2026-10-07.
- Protocol: CLAUDE.md section 13, re-review of the delta only. I checked each listed finding (T1-T7, D2, D7) and the changed lines.

## Verdict

**PASS. No P0, P1 or P2 finding.** There are two P3 findings, which do not block. Neither proposed residual is P0-P2.

## Findings

### RR2-F1 (P3, reproduced): Hangul choseong and jungseong fillers are removed, not folded to a space

- **Bug class:** blank-looking code point, "joins or splits a key" (the T3 class). It is the sibling of U+3164 and U+FFA0.
- **Location:** `src/image_correction/knowledge_auto_bundles.py:124` (`_BLANK_SYMBOLS`) together with `:1171` (default-ignorable removal). The ranges are at `src/image_correction/knowledge_unicode.py:33`.
- **Steps:** `.tmp/a2-rereview2/probes/test_rr2_probes.py::test_p7_blank_variants_one_key` and `::test_p6_unicode_sweep` (a sweep of every code point as `"red" + c + "hat"`).
- **Observed:**
  - `normalize_ingress_text("redㅤhat")` and `"redﾠhat"` give `"red hat"`.
  - `"redᅟhat"` and `"redᅠhat"` give `"redhat"`.
  - The sweep shows that U+115F and U+1160 (both Lo) are the only removed code points outside Cc, Cf, Mn and Me.
- **Expected:** the module comment says "a visually blank character never joins or splits a key", and the brief says the Hangul fillers are handled. U+115F is the most common "invisible name" filler, and fonts render it as a wide blank. It should fold to a space, like U+3164.
- **Why it matters:** two keywords that look the same get two request digests and two query texts. The joined one (`redhat`) can miss the match. This is not an authorization issue.
- **Minimal fix:** add U+115F and U+1160 to `_BLANK_SYMBOLS`, and add both to the uni_07 table.
  - An alternative is to keep removal and document why: inside a conjoining-jamo sequence the filler is part of a syllable block. In that case, pin the choice as a residual.
- **Sibling sweep:** the full code point sweep covered 1,112,064 scalars in three contexts (`red?hat`, alone, and `a?`). The results:
  - no `*_normalization_unstable` result;
  - 32 code points fold to a space, of which U+2800, U+3164 and U+FFA0 are not `isspace`;
  - removed visible-category characters: only U+115F and U+1160.

### RR2-F2 (P3, reproduced): the new open-conflict coverage of rights and transfer records has no tracked test

- **Bug class:** test adequacy for new code. It is the same class as the round-1 F5.
- **Location:** `src/image_correction/knowledge_production.py:879-880` (`touched_ids.add(...rights_policy_id)` and `...transfer_policy_id`).
- **Steps:**
  1. Mutant M1 deletes both lines.
  2. Run `.tmp/a2-rereview2/mutants.py control m1_conflict_ignores_policy_records` over the two A2 test files. Control: 183 passed. M1: 183 passed, so the mutant **survived**.
  3. Probe `.tmp/a2-rereview2/probes/test_rr2_mutant_gaps.py` writes a DRAFT `ConflictPayload` with `rights-1` and `publisher-1`, or with `transfer-1` and `concept-1`, then runs the auto freeze.
     - Real code: 2 passed (409 `open_conflict`).
     - M1 copy: 2 failed (the freeze goes through).
- **Observed:** no tracked test pins the behaviour.
- **Expected:** a tracked test, because the PM triage made "rights or transfer heads" part of the T1 invariant.
- **Why it matters:** a regression that drops these lines would let both freeze routes freeze evidence whose rights or transfer-policy record is under an open dispute. The suite would stay green.
- **Minimal fix:** add the probe as a tracked case. Parametrize over member `rights-1` or `transfer-1`, and over surface auto freeze or curator freeze.
- **Sibling sweep:**
  - Mutant M2 drops the review-state clause in `_policy_head_current`. It also survived, but it is **equivalent**: `KnowledgeRecord` refuses ACTIVE with any review state other than APPROVED ("active knowledge must be explicitly approved"), so the clause cannot change an outcome. No finding.
  - Mutant M3 makes `rights_valid_after` inclusive (`>=`). It was killed by `test_rights_expiring_inside_the_horizon_are_dropped_con_02`.

## Emphases checked

| Item | Result | Evidence |
|---|---|---|
| T1 race between recheck and serving | Holds within design. The heads are read in one WAL snapshot, then the blob is read. A revoke that commits in between is served once. This is the normal time-of-check window, and it is not a bypass of state that was committed before admission. | reasoned, `knowledge_production.py:1114-1138` |
| T1 new nested version id with identical other content | Refused on the blob route and the auto freeze (the payload digest changes). Restoring the identical payload (ABA) serves again, which is correct: the authorization is equal. | reproduced, `test_p2_nested_version_only_and_aba` |
| T1 superseding or relinked record | The asset head must link the same rights and transfer ids (`_authorization_current`, lines 2415-2421). A withdrawn or superseded head is not ACTIVE, so it is refused. | reasoned, plus the tracked drift table (18 cases) |
| T1 expiry boundary | Exclusive everywhere. Bundle `expires_at` equals the rights expiry. At expiry minus 1 µs the blob is served; at expiry it is 410. A freeze where the rights expire exactly at `evaluated_at + min_rights_validity` gives `dropped_rights_expiring`; 1 µs earlier it is kept. | reproduced, `test_p1_rights_expiry_boundary` |
| T1 curator path | The shared `_require_current_selection` with horizon `evaluated_at` is covered by the tracked table. It also adds rights and transfer ids to the conflict check (see RR2-F2). | tracked tests, M1 |
| T1 local bundle on the blob route | The cloud check keys on `bundle.destination`, which is self-hashed. A local bundle never passed the cloud gate and is served as local. The destination is declared by the single trusted principal (see note N1). | reasoned, `test_p3_cross_destination` |
| F2/T3 one digest for blank variants, no visible character removed | Holds except for U+115F and U+1160 (RR2-F1). The fixpoint holds over every scalar. The explore-profile properties pass. | reproduced |
| F3/T4 | `ß`×2049 gives 422 `keyword_too_long`. A facet of `ß`×1024 gives 422 `facet_value_too_long`. The config cross-check only runs when the route is enabled, and every shipped profile is at 4096. | reproduced, `test_p8_casefold_caps`, config:4049-4062 |
| F4/T5 | NaN, inf, zero and signed-zero vectors raise `HybridRetrievalError`, which maps to 500 `retrieval_failed`. Huge values (1e308), subnormal values (5e-324) and mixed magnitudes give a correct cosine. | reproduced, `test_p9_*` |
| F5/T6 | The outlives-rights validator is now covered: `test_bundle_never_outlives_entry_rights_t6` passes. | tracked test |
| D2 cross-destination replay | Separate operation keys. A local bundle and a cloud bundle coexist, and the cloud one is gated (`dropped_cloud_rights`). Each replays to itself, and there are two operation files. | reproduced, `test_p3_cross_destination` |
| D2 expired replay | 410 `bundle_expired`, with no new bundle, sidecar or operation file. Another principal gets 404 on GET and on the blob route, so nothing leaks. | reproduced, `test_p4_expired_foreign_principal` |
| D7 | An over-size verdict drops only that candidate. An unknown verdict is 500. Integrity faults are 409. Clamped extras are never fetched (the fetch happens only after the identity decision, `resolve_keyword`). The pixel bound maps through `KnowledgeImagePixelBoundError`. | tracked tests, code read |
| T7 deadline, closed service | `timeout_at` covers the heads, the authorization and the decode on the blob route, and the scoring, gating, blobs and recheck on the freeze. GET, blob and freeze are 503 when closed. | tracked tests |
| T7 sidecar tamper or desync | Swapping the whole pair gives 500 `auto_bundle_invalid`. A relabelled sidecar gives 500 on GET and on the blob route. A lost sidecar gives 404 on GET, 500 `auto_bundle_ledger_inconsistent` on replay (never a refreeze), and 404 on the blob route. A same-length byte edit gives 500 (tracked). | reproduced, `test_p5_sidecar_swap_and_loss` |

## Proposed residuals: severity check

None of them is P0-P2. Each one either fails closed or affects only selection quality, never authorization.

- **T1-r** (applicability, publisher, source and provenance not rechecked): these are not authorization records. Applicability is pinned by snapshot by design (CON-01). P3 residual.
- **T1-b** (the blob route does not recheck assertions or conflicts): rights, transfer and asset are rechecked. The exposure is limited to bundle lifetime, which is at most `max_age_seconds` (3600 s in shipped profiles, 7200 s on linux-h200). P3 residual. The PM should keep `max_age_seconds` short while this residual stands.
- **"5µm" stays mixed, Latin plus CJK stays refused:** both fail closed with 422. This is a product limitation, not wrong data. P3 (the UTS #39 proposal).
- **U+1D159 kept:** the result is a different key and no authorization effect. P3.
- **Tiny-norm vectors refused:** `_validated_query_vector` computes the norm unscaled, so components around 1e-170 are refused. This fails closed, and real embeddings are unit scale. P3.

## Non-blocking notes

- **N1.** `destination` is declared by the client. A local bundle (whose rights were not cloud-gated) remains readable and servable to the same principal. The consumer (R3 orchestration) must refuse to send a local bundle's blobs to a cloud editor. This needs a test when the consumer lands.
- **N2.** Replay and GET return the stored bundle metadata after its rights were revoked (D2 by design). Only the blob route refuses. A consumer should treat a blob 409 as a hard failure, not retry with another bundle.
- **N3.** A stale record anywhere in a keyword's selection fails the whole freeze with 409 until the index is rebuilt. This is availability, not safety. It is not dropped per candidate.
- **N4.** The blob route uses the first entry whose `blob_id` matches. Two entries with the same bytes but different rights would be judged by the first. This fails closed if the first is stale, and is otherwise authorized by that entry.
- **N5.** A crash between the bundle, sidecar and operation writes leaves an orphan bundle file. A retry refreezes under a new id. This is a storage leak only.

## Coverage table

| Dimension | Checked how | Result |
|---|---|---|
| Correctness (T1 to T7, D2, D7) | Full read of the delta in `knowledge_production`, `knowledge_auto_bundles`, `knowledge_unicode`, `reference_retrieval`, `knowledge_import`, `config` and the 4 IMPLEMENTATION_FILES lists, plus probes p1-p9 | RR2-F1 (P3) |
| Edge and failure paths | Expiry boundaries, expired replay, tamper, lost sidecar, non-finite or zero vectors, casefold caps | ok |
| Security and trust boundary | Owner check before the 410, cross-destination, authorization heads, conflict scope | ok; N1 |
| Evidence binding | Payload digests of rights and transfer, sidecar size and hash, unicode version in the threshold set | ok |
| Configuration audit | `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` (protocol-bound, cross-checked when enabled, every shipped profile at 4096), `QUERY_UNICODE_VERSION` and `UNICODE_TABLE_VERSION` (artifact-bound; `requires-python` is pinned to 3.12, so Unicode 15.0.0), `_BLANK_SYMBOLS` (safety-bound). No new user setting. Serving reuses `import_limits.max_image_pixels` and `auto_bundle.blobs`. | ok |
| Lifecycle and cleanup | `_admitted_request` registration, the order of the key lock and admission, 503 when closed, the lock map drained after timeout (tracked) | ok |
| Tests and mutants | Delta files 183 passed; properties under explore 8 passed; 3 mutants plus control (M3 killed, M2 equivalent, M1 survived, which is RR2-F2) | RR2-F2 (P3) |
| Docs | The task-file Attempt 2 record matches the code | ok |
| Secrets | `.secrets/` was not touched. Only test dummy keys appear. | ok |

## Tests run

| Command (canonical `.venv`; `PYTHONPATH` set to the worktree `src`; origin asserted; `-p no:cacheprovider`; basetemp under `.tmp/a2-rereview2/`) | Result |
|---|---|
| `pytest tests/unit/test_knowledge_auto_bundles.py tests/unit/test_knowledge_auto_bundle_service.py -n 2` | 183 passed |
| The same plus `test_knowledge_auto_bundle_inputs.py`, `-k property --hypothesis-profile=explore -n 2` | 8 passed |
| Reviewer probes `test_rr2_probes.py` (23 cases, `-n 2`) | 21 passed, 2 failed (RR2-F1, as expected) |
| Reviewer probe `test_rr2_mutant_gaps.py` on real code, the control copy and the M1 copy | 2 passed, 2 passed, 2 failed |
| Mutant runner: control, M1, M2, M3 over the two A2 files (`-n 2 -x`, origin plugin) | control 183 passed; M1 survived; M2 survived (equivalent); M3 killed |

## Not run

- Full suite, ruff, mypy: not_run. Under decisions 111 and 120 they belong to the author and the PM.
- The author's 10 mutants: not_run (no target changed after the author ran them).
- Round-1 probes: not_run (superseded by the tracked T1 to T7 tests).
- Live, GPU and network tests: not_run (out of scope).

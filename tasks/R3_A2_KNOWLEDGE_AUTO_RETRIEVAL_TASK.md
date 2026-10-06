# R3-A2: knowledge-service automatic retrieval, threshold and multi-keyword bundle

## Task brief

- **Task name:** R3-A2. **Role:** Developer and AI Engineer.
- **Assignment:** Claude Code, Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`. Tier 3, attempt 1, Claude-only mode (Codex is unavailable until 2026-10-10).
- **Difficulty and effort:** hard, high-risk (authorization, evidence binding). Effort xhigh, because a scope or binding mistake lets an unapproved or foreign reference reach an editor.
- **Skills:** `config-audit`, `handoff-report`.
- **Branch and worktree:** `r3-retrieval-a2-20261006` at `.tmp/worktrees/r3-retrieval-a2`, base `b442c24`. A1 works on a separate branch and worktree; do not touch it.
- **User decisions:** 155, 156 and 157 (2026-10-06). Design: [R3_AUTO_RETRIEVAL_DESIGN.md](R3_AUTO_RETRIEVAL_DESIGN.md), sections 1, 3.1-3.3, 4 and 8. Code map: [R3_AUTO_RETRIEVAL_CODEMAP.md](R3_AUTO_RETRIEVAL_CODEMAP.md). Pre-mortem: [R3_AUTO_RETRIEVAL_PREMORTEM.md](R3_AUTO_RETRIEVAL_PREMORTEM.md), Gemini job `premortem-r3-retrieval-1006`, 0 denied actions.
- **Objective:** the knowledge service offers one versioned, service-identity route. In a single transaction pinned to one snapshot, it:
  - retrieves for several reference keywords, with a raw-cosine threshold and per-keyword top-k;
  - freezes one multi-keyword bundle in which every keyword is resolved (`matched` or `no_match_above_threshold`);
  - serves the bundle and its reference blobs, bound by sha256, to that identity only.

  The correction side (A3) consumes it later. A2 does not change correction code beyond the shared contract models it needs.
- **Current status:** PLANNING.
- **What was already done:** design, code map, pre-mortem, and PM triage (below).
- **Research notes:**
  - N058, prompting.
  - N059, calibration and evaluation. It is uncommitted on branch `r3-auto-retrieval-20261006`; read it at `.tmp/worktrees/r3-auto-retrieval/docs/note/N059-retrieval-calibration-and-evaluation.md`. It is read-only for you.

  N059 already answers research question 1 for the embedding card (last-token pooling, L2 normalization, query instruction format). Cite it, and verify only the code side.

### Research required before code (the research gate, AGENTS.md section 3)

Record the answers in a `Research evidence` table before the first code change.

1. **Embeddings and scoring.** How the current code computes and stores dense vectors and the fused score (`reference_retrieval.py`, `knowledge_index.py`, `knowledge_production.py`), and whether vectors are L2-normalized, so raw cosine equals the dot product. Check the Qwen3-Embedding-0.6B model card for normalization and the query instruction (cite N059 if it covers this).
2. **Authentication.** The existing authentication and identity model in `knowledge_api.py` and `knowledge_server.py`: the curator identity dependency, the trusted-gateway and production-service seams, and how a scoped service identity can be added without weakening curator routes. Also the project's existing outbound HTTPS and service-key pattern (`outbound_tls.py`, `secrets.py`, and how other services check keys).
3. **Snapshot and idempotency.** Snapshot activation and locking (`knowledge_production.py`, around 569-579) and the existing idempotency-key machinery (`knowledge_api.py`, around 1499-1506).
4. **Blobs.** Blob storage layout, the existing image decode limits (`knowledge_import.py`), and Pillow format detection at the installed version.
5. **Unicode.** Python `unicodedata` NFC behaviour and the existing project normalizers (search for NFC usage in `src/`), so one helper is reused rather than a new one invented.

### Required behaviour (design plus PM triage of the pre-mortem; binding)

1. **Text ingress normalization** (ATK-UNI-01, 05 and 06; class fix).
   - Keyword text and facet values are normalized at the knowledge API boundary: NFC, removal of Unicode `Cf`/`Cc` characters, all `Zs` whitespace mapped to one ASCII space and collapsed, and locale-independent casefold.
   - The same normalization is applied to the indexed facet values and the FTS query. Reuse an existing project helper if one exists.
   - Vietnamese tone-placement variants (ATK-UNI-04, "Hòa" vs "Hoà") and homoglyphs (ATK-UNI-02): record them as residuals with a pinning test. Do not invent a transliteration table. A mixed-script keyword is refused with a precise code rather than silently queried.
2. **Threshold and top-k.**
   - Expose the raw cosine per candidate. Add `min_dense_cosine` (required) and `per_keyword_max_references` (k) to the validated settings and every knowledge profile.
   - There is no fused-score threshold. N059 (section on fusion) shows that any lexical hit scores at least 0.725 fused even at cosine 0, so a fused-score threshold cannot separate matches; gate on raw cosine only.
   - A candidate must pass all of the gates and have raw cosine ≥ `min_dense_cosine`.
   - Rank by the fused score, with ties broken by raw cosine, then record id. Keep at most k per keyword.
   - The thresholds are service-side profile values only; client-supplied threshold fields are refused (ATK-ID-03).
   - A `threshold_set_digest` is bound into the bundle. It is sha256 over:
     - the canonical threshold values;
     - the embedding model id and revision, dimensions and query-instruction hash;
     - a `record_text_form` identifier for how record text is built for indexing.

     The text form is kept as it is today; N059 proposes an A/B in A4. Name the current form explicitly, so a later change invalidates the calibrated threshold.
   - Until A4 calibrates, profile values are explicit and marked provisional in a comment that cites the pending calibration note.
3. **Facets** (design flaw 1 of the pre-mortem; user decision 157 Q1).
   - In the automatic route, a facet absent from the request context evaluates to PASS with an annotation of `facet_unconstrained` (recorded per candidate).
   - A facet stated in the context that contradicts the record is FAIL.
   - Any other UNKNOWN gate drops the candidate (it never becomes a job-wide NEEDS_REVIEW).
   - The curator routes keep today's semantics unchanged.
4. **Keyword multiplicity** (ATK-NEG-04). k > 1 for one keyword is allowed only when the extra candidates share the top candidate's target entity identity (additional views of the same entity). Otherwise that keyword is clamped to its top-1, and the clamp is recorded.
5. **Automatic route.** A new versioned route, `POST /knowledge-v1/auto-bundles` or similar; follow the existing naming style.
   - **Input:**
     - the job id;
     - the canonical job ledger sha256;
     - the keywords (requirement id, normalized query text, stated facets);
     - the target destination class (`local` or `cloud`).

     Only positive ENTITY requirements may appear; the service validates the shape, and A3 guarantees the source (ATK-NEG-01).
   - **Snapshot:** one snapshot is captured at the start, and every keyword runs against it (ATK-CON-01).
   - **Idempotency:** keyed by job id plus ledger hash; a repeat returns the identical bundle (ATK-CON-03).
   - **Resolution per keyword:** `matched` (ranked accepted candidates with scores, gates and annotations) or `no_match_above_threshold`. Both are resolved, so the bundle is READY. NEEDS_REVIEW is kept for real conflicts.
   - **Bundle binding:**
     - the snapshot id;
     - the embedding identity;
     - `threshold_set_digest`;
     - k;
     - the ledger hash and job id;
     - every candidate's raw cosine, fused score, gates and rights;
     - each blob's sha256, media type and dimensions.
   - **Rights validity horizon** (ATK-CON-02): candidates whose rights expire sooner than `now + min_rights_validity_seconds` are dropped and recorded. This is a configured value.
   - **Cloud:** for `cloud`, only candidates that pass `SEND_TO_CLOUD` and retention enter the projection; the others are recorded as `dropped_cloud_rights` (ATK-ID-07).
   - **Roles:** `NEGATIVE_EXAMPLE` and verification-only roles never enter an editor projection (ATK-NEG-05).
6. **Service identity** (ATK-ID-08, ATK-PRO-01). A new scoped principal, `correction_retrieval`, authorized only for:
   - the automatic route;
   - reading its own bundles;
   - reading blobs of its own bundles.

   Every curator route returns 403 to it. Keys follow the existing project secret pattern: project-local `.secrets/` file, loaded only by project Python. Off loopback, HTTPS is required.
   - **Tests** use dummy test-owned keys only, and include a 403 test for every curator route (generated from the route table, so new routes are covered).
7. **Blob read route** (ATK-PRO-02, 03, 04, 05; ATK-ID-04).
   - Blob ids are validated by an allowlist pattern, never by path.
   - Paths are resolved inside the blob root, with containment checked after resolution.
   - A blob is served only if it belongs to a bundle readable by the caller.
   - Enforced: a configured `max_blob_bytes`, a raster format allowlist (PNG, JPEG, WebP if already supported by the import path), and a decode check of the dimensions.
   - Responses carry the sha256, and the content-type comes from the validated format, not from the file name.
   - The bundle never contains filesystem paths (ATK-PRO-06).
8. **Determinism.** Selection and ordering are deterministic for identical inputs. Hypothesis properties cover:
   - ordering;
   - k and the threshold;
   - keyword resolution completeness (every input keyword resolved exactly once);
   - no candidate below the threshold or with a failed gate ever selected.

### Configuration impact

| Setting | Schema and source | Profiles |
|---|---|---|
| `knowledge.retrieval.min_dense_cosine` (required), `per_keyword_max_references` | `config.py` knowledge settings, `HybridRetrievalSettings` | dev, linux-h200, external-knowledge and services examples, every evaluation profile that enables knowledge |
| `knowledge.auto_bundle.enabled`, `max_keywords`, `max_age_seconds`, `min_rights_validity_seconds` | new validated model | same |
| service principal `correction_retrieval`: key file reference under `.secrets/`, allowed scopes | knowledge server identity settings | same (example values point to example key paths, never real keys) |
| `knowledge.blobs.max_blob_bytes`, allowed formats | knowledge settings | same |
| route version and identifiers, `threshold_set_digest` algorithm | protocol-bound constants | n/a |

Every new value needs validation, a profile entry and a non-default override or failure test.

### Acceptance criteria

1. Every ATK id in the pre-mortem that belongs to A2 (UNI-*, NEG-01 shape, NEG-04, NEG-05, ID-02, 03, 04, 06, 07, 08, CON-01, 02, 03, PRO-01..06, FAIL-07 ordering) is a row in a tracked test table: a test, or a named residual with a pinning test. ATK ids that belong to A3 are listed as "A3".
2. The Hypothesis properties above pass under the `ci` profile.
3. Curator routes and existing bundle behaviour are unchanged: existing tests pass untouched, or change only with a stated reason.
4. ruff, ruff format, flake8 and mypy pass on the CI scope. Delta tests run at most `-n 2`. 3-10 targeted mutants run, using `-o pythonpath=<tree>` with an import-origin assertion.
5. The handoff includes the Configuration audit, the literal classification, the `Research evidence` table, and the hash-scope impact list.

### Constraints and security cautions

- **Workspace and environment.**
  - Work only in this worktree; the main checkout is read-only.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`.
  - Run pytest with `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider` and `--basetemp`; TEMP and TMP go under `<worktree>/.tmp/`.
- **Secrets.** Never open, list or print `.secrets/`. Tests use dummy keys in test-owned temp paths.
- **Forbidden actions.** No installs, network, GPU, provider calls or commits. Never run the full suite.
- **Scope.** Do not implement correction-side behaviour (A3) or prompt compilation (A1).

### Handoff

Append "Attempt 1" here. Include:
- the result;
- the checks table;
- the ATK test table;
- the Research evidence;
- the Configuration audit with literal classes;
- the hash-scope impact;
- the not_run items;
- the four labels.

### What must not be repeated

The design, code map, pre-mortem and research notes.

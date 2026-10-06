# R3-A3: correction-side automatic reference retrieval

## Task brief

- **Task name:** R3-A3, correction-side automatic reference retrieval.
- **Responsible role:** Developer and AI Engineer.
- **Task difficulty and assigned model:** hard and high-risk (authorization, evidence binding, architecture). Claude Code, Opus 5.5 (`claude-opus-5-5`), definition `.claude/agents/opus-implementer-high.md`, tier 3, attempt 1 of 4. The mode is Claude-only: Codex is unavailable until 2026-10-10.
- **Reasoning effort and reason:** high. The task couples correction orchestration, a new network client, the audit and verifier VLM calls, per-route allocation and evidence-bound prompts. The default path (`mode: off`) must stay byte-for-byte unchanged.
- **Preloaded skills:** `config-audit` and `handoff-report`, as set by the definition.
- **Objective:** implement section 3 of `tasks/R3_AUTO_RETRIEVAL_DESIGN.md` on the correction side. The design is approved by user decisions 155-157. The parts are:
  - reference keywords and stated facets from the requirement ledger;
  - a knowledge-v1 automatic-bundle client;
  - the audit with references;
  - the trigger modes `on_vlm_mismatch` and `always`;
  - per-route allocation;
  - prompt compilation through the A1 compiler;
  - the verifier projection with a reference-identity judgement;
  - result gating.
- **Current status:** IMPLEMENTING, attempt 1.
  - The branch is `r3-a3-20261007` in the worktree `.tmp/worktrees/r3-a3`, at base `ebce2bb`. That base merges:
    - A2, accepted with residuals: `r3-retrieval-a2-20261006` at `6c22e84`;
    - A1, accepted with residuals: `r3-auto-retrieval-20261006` at `6be0760`;
    - `main` at `b224098`.
  - The PM merged them cleanly and ran `test_evidence_hash_scopes`, `test_reference_prompt_compiler`, `test_knowledge_auto_bundles` and `test_config`: 515 passed.
- **What was already done:**
  - **A1:** `src/image_correction/reference_prompt_compiler.py`, with the editor adapters, Qwen evidence v7 and FLUX projection v2. Read the "Attempt 1" handoff and the PM triage in `tasks/R3_A1_PROMPT_COMPILER_TASK.md`.
  - **A2:** the server side of `POST /knowledge-v1/auto-bundles`, the bundle GET, the blob GET and the scoped `correction_retrieval` principal. Read the "Attempt 1" and "Attempt 2" handoffs and both PM triages in `tasks/R3_A2_KNOWLEDGE_AUTO_RETRIEVAL_TASK.md`.
  - **Pre-mortem:** `tasks/R3_AUTO_RETRIEVAL_PREMORTEM.md` covers A2 and A3. The A3 classes are NEG, ID-01/04/05/07/09, CON-02..05, PRO-01/06 and FAIL-01..07, plus the "6 most likely to slip" list and the design-flaw list at the end.
  - **Notes:**
    - N058, editor reference prompting;
    - N059, retrieval calibration and evaluation. A4 will build the calibration; do not calibrate here.
- **Scope and affected files** (expected; read before changing):
  - the correction orchestration and planner path. `retrieval_requests` is hard-coded empty today; see `tasks/R3_AUTO_RETRIEVAL_CODEMAP.md` for file:line pointers;
  - the requirement ledger reader;
  - the audit and visual-verifier VLM request builders;
  - the route chain and candidate coordinator;
  - `correction_production.py`;
  - `config.py` and every correction profile;
  - a new client module for the knowledge-v1 automatic routes;
  - tests.

  The knowledge server code is A2's; change it only for a proven contract defect, and record that as a finding for the PM.
- **Expected output:** the code, tests, profiles and the task-file records listed below. Nothing is committed by the implementer.
- **Acceptance criteria:**
  1. **Default unchanged.** `correction.references.mode: off` is the value in every tracked profile. With `off`, no knowledge call is made, and the request, prompt, evidence and result bytes are unchanged against the base. Prove this with a test over the existing golden or fixture paths.
  2. **Keywords and query.**
     - One reference keyword per affirmative ENTITY requirement of the ledger.
     - The query text is the requirement's prompt span plus its attribute words. An enhanced prompt may add retrieval text but never creates a keyword.
     - Negated, excluded, REMOVE or quantity-zero requirements never produce a keyword (ATK-NEG-01/02/05/06).
     - Stated facets go into the applicability context. An unstated facet is unconstrained (decision 157 Q1).
  3. **Client.**
     - It calls only the versioned knowledge-v1 automatic routes, with the `correction_retrieval` key loaded by project Python from the configured `.secrets/` path. The key is never logged, persisted or exported.
     - Any non-loopback endpoint requires HTTPS (ATK-PRO-01).
     - There is no shared-filesystem path (ATK-PRO-06).
     - It verifies the bundle `bundle_sha256` and each blob's `X-Content-SHA256` against the frozen bundle. A mismatch is an integrity failure, not a skip.
     - It enforces a streaming byte limit, so the body is never buffered beyond the limit before refusal (ATK-PRO-03/04).
     - It binds the request to the job ledger hash (ATK-ID-01).
     - Retries are bounded, and idempotency follows A2's D2: the key includes the destination, and 410 means expired.
  4. **Resolutions.**
     - `matched` keywords take part.
     - `no_match_above_threshold` keywords get no reference edit and are not mentioned in any prompt (decision 156). Their text-only violations are still corrected as today.
  5. **Knowledge unavailable** (PM decision pending user review). An outage, timeout or integrity failure must not block text-only correction (ATK-FAIL-01). The affected keywords are recorded as `retrieval_unavailable`, and the job result is capped at NEEDS_REVIEW, never PASSED, so an un-retrieved reference is never hidden.
  6. **Audit.**
     - The audit VLM call receives the source plus at most `max_audit_reference_images` references, by default the top-1 per keyword, each labelled with its keyword and image index.
     - It returns `matches`, `mismatch` or `absent` per keyword.
     - A keyword the audit omits is never treated as `matches` (ATK-FAIL-03).
     - Over capacity, the audit splits per keyword within `max_extra_vlm_calls`, or reports `unsupported` for the excess. It never silently skips (ATK-FAIL-06).
     - Qwen3.5-2B stays the first VLM (AGENTS §10).
  7. **Trigger.**
     - `on_vlm_mismatch`, the default:
       - `mismatch` gives a reference edit;
       - `absent` gives a reference add through the existing placement logic;
       - `matches` gives no edit for that keyword.
     - `always`: every matched keyword gets a reference edit, unless an equal or stricter text edit already covers it.
  8. **Allocation** per ordered route attempt.
     - `cap = min(policy max_reference_images, the route's qualified max_reference_images, total_reference_limit)`.
     - Take each keyword's top-1 by score, descending. Over the cap, keep the first `cap` keywords and record the rest as `dropped_by_cap`.
     - Fill the remaining slots by score, at most `per_keyword_max_references` per keyword, with k > 1 only for the same entity (ATK-NEG-04).
     - Break ties by score, then record id (ATK-FAIL-07).
     - A cap-0 route runs text-only and records `dropped_by_route_cap` (ATK-FAIL-05).
     - Every dropped reference is recorded.
     - Recompile the prompt per route attempt with the A1 compiler, from the final sent list.
  9. **Cloud.**
     - A local bundle's blobs are never sent to a cloud editor, which closes A2 reviewer 2 N1. Only a cloud-destination bundle's cloud projection may reach Gemini (ATK-ID-07).
     - A reference whose rights expire before the editor call is not sent (ATK-CON-02).
  10. **Verification.**
      - The visual verifier receives the verifier projection of the edited keywords and judges reference identity.
      - A failed or unknown identity judgement gives NEEDS_REVIEW, never PASSED (ATK-FAIL-04, ATK-ID-09).
      - Existing preservation evidence classes still apply.
  11. **Prompt safety in automatic mode** (closes A1 residuals F1 and F1b for this path). Image indices in the editor prompt come only from the compiler.
      - State and test an allowlist invariant: in auto mode, the reference clauses are built only from compiler templates and curator-approved record display names.
      - If plan or ENTITY text that reaches the prompt names an image by any form, the reference edit for that keyword is refused (text-only plus a recorded reason). It is never mis-bound.
      - The A1 reviewer's 23-form sweep (in `tasks/R3_A1_REVIEW.md`) becomes a tracked Hypothesis property.
  12. **Evidence.**
      - The candidate summary binds the bundle id, the bundle sha256, the threshold-set digest, the per-keyword resolutions, the allocation decisions with drop reasons, the trigger mode, the audit verdicts and the compiled prompt.
      - Hash-scope tuples are updated for every new module.
      - No existing evidence is regenerated or rebound; the PM requalifies at the R3 merge.
  13. **Tests.**
      - Turn every A3-relevant pre-mortem attack into a tracked test-table row, or a named limit with a test that pins it.
      - Add Hypothesis properties for allocation (determinism, cap, at least 1 per kept keyword, no index for an unsent reference) and for keyword extraction (negation never yields a keyword).
      - Labelled doubles only: no live VLM, editor, GPU or network.
  14. **Concurrency and lifecycle.** Retrieval and audit respect the existing worker and GPU-lease model (ATK-CON-05). Every client connection is closed on success, failure, timeout and cancellation, and no partial blob is left on disk (ATK-CON-04).
- **Constraints and security cautions:**
  - Never open, list, search, hash or print `.secrets/`; tests use dummy keys only.
  - CPU only.
  - pytest at most 2 workers, and only the tests that cover your delta; never the full suite.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` set to this worktree's `src`.
  - Pass `-o pythonpath=` with forward slashes; `shlex` mangles backslashes (lesson 2026-10-07).
  - Assert the import origin, including in child processes.
  - All temp, caches and basetemp go under this worktree's `.tmp/a3/`.
  - No installs, network, GPU or paid calls.
  - Never delete `models/` or `runs/`.
  - Do not change AGENTS.md or CLAUDE.md.
  - Do not commit.
- **What must not be repeated:**
  - the A1 and A2 research, and the N058/N059 research;
  - the pre-mortem;
  - A1's and A2's mutants and reviewer probes;
  - the hash-seed sweep;
  - treating the `.venv`-dependent worktree failures (17 in A1's set, 2 in A2's) as regressions.

### Research required before code

Answer each question from primary sources at the installed versions, or from existing notes, and record it in `Research evidence` before the first code change. Cite a note rather than repeating its research.

1. The VLM multi-image request for Qwen3.5-2B through the configured llama.cpp-compatible OpenAI endpoint:
   - how several images are passed and ordered in one chat request;
   - what each image costs in context tokens with the pinned mmproj;
   - what limits the 8 GB profile;
   - check the existing VLM notes first.
2. The exact A2 wire contract, read from the A2 code and tests: request and response schemas, status codes (409/410/422/503), headers (`X-Content-SHA256`), idempotency key fields and the destination semantics.
3. The streaming download API at the installed HTTP client version (httpx or whatever the project uses for service clients): how to enforce a byte limit while streaming, and how to close the connection on every path.
4. How the ledger represents ENTITY requirements, attributes, negation, quantity and facets today, and where `retrieval_requests` is produced. This is project code; cite file:line.
5. How the route chain obtains a route's qualified `max_reference_images` from qualification evidence, and how candidate summaries are hash-bound. This is project code.
6. How the visual verifier currently receives references, and what the verifier projection of an A2 bundle contains.
7. Any library function used for timeouts, cancellation or retries: verify that it exists and its semantics at the installed version.

### Configuration impact

Every setting is validated in `src/image_correction/config.py`, declared in every correction profile (tracked `configs/*.yaml`, `configs/services/*`, and examples), and has a non-default override or failure test. None of them is hidden in source.

| Setting | Values and validation | Profiles |
|---|---|---|
| `correction.references.mode` | `off` or `auto` | `off` in every tracked profile (PM decision pending user review: enable per deployment after the A4 calibration and A5 qualification) |
| `correction.references.trigger` | `on_vlm_mismatch` or `always` | `on_vlm_mismatch` in every profile |
| `correction.references.total_reference_limit` | int ≥ 0 | dev 2; linux-h200 bounded by the qualified route caps; others explicit |
| `correction.references.max_audit_reference_images` | int ≥ 0, bounded by the VLM capacity | explicit per profile |
| `correction.references.per_keyword_max_references` | int ≥ 1; must not exceed the knowledge side's per-keyword k | explicit per profile |
| `correction.references.knowledge` | endpoint URL (HTTPS unless loopback), service key file path (contained in the project, under `.secrets/`), connect and read timeouts, total deadline, bounded retry count and backoff, `max_bundle_bytes`, `max_blob_bytes` (streaming limit), allowed media types | explicit per profile |
| Allocation, audit and verifier limits | anything else needed | as configuration, never a hidden default |

- **Cross-checks at config load:**
  - `auto` requires the knowledge block;
  - the client blob limit must not exceed the knowledge service's documented maximum where it is known from the same profile;
  - per-route caps come from qualification evidence, not from a new setting.
- **Existing settings reused, not duplicated:** each route's `max_reference_images` from evidence, `reference_tag_style` (A1), `max_extra_vlm_calls`, and the policy `max_reference_images`.

## Completion report

(Implementer fills: work completed, result and evidence, important changes and reasons, problems, risks and remaining work.)

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

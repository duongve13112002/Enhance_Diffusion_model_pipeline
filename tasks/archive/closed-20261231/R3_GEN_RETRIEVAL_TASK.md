> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RETRIEVAL a1: generation retrieval under its own principal

## Task brief

- **Task name:** R3-GEN-RETRIEVAL attempt 1 (GEN-RETRIEVAL, task 6 of `tasks/GEN_PIPELINE_TASK_SPLIT.md` on main).
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** high-risk (authorization between principals, evidence binding, correction retrieval modules touched). Claude Code, Sonnet 5.5, `sonnet-implementer-high`. Reviewers: `opus-qa-high` + Gemini.
- **Reasoning effort and reason:** high; two principals share one listener and one bundle store, so a confusion is a cross-principal data leak.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** a `generation_retrieval` principal for auto-bundles (both-direction isolation from `correction_retrieval`); generation keyword set (original ledger by default, optional caller-enhanced keywords ranked after, within a planner-call budget); generation allocator (tops first by score, then extras up to m, over cap keep at least one image per keyword and record `dropped_by_cap`); roster compiler; frozen generation reference bundle with ordered references, hashes and keyword-to-requirement binding. Requirements: R-219, R-225, R-227, R-229, R-232 (context R-002, R-003). Design: N078 sections 3.2, 4, 5, 6.
- **Current status:** IMPLEMENTING (attempt 1).
- **What was already done:** N078, the task split, the pre-mortem catalogue (`gen-w2-premortem-gemini-20261010.md`, section 1) and the PM answers Q1-Q4 were read; base `432b11b` (includes GEN-PLANNER) inspected.
- **Scope and affected files:** see "Files changed" in the Completion report.
- **Expected output:** code, tracked tests (pre-mortem table, Hypothesis properties), this task file, one-page handoff.
- **Acceptance criteria:** wrong principal refused in both directions; allocator property test equal to the correction order; over-cap, no-match versus unavailable, enhanced-after-original, Q1 lineage and Q2 refusal tested; every pre-mortem item tracked or rejected with a reason; 3-10 mutants; delta tests, ruff, mypy green; hash scopes listed.
- **Constraints and security cautions:** no commits; no `.secrets` access (credentials referenced by name only, tests use dummies); no network, GPU or provider calls; `allocate_references` is not edited; docs once at acceptance (none edited in this attempt).
- **What must not be repeated:** n/a (first attempt).

User words (acceptance is checked against these):

- "Tui tưởng đường generate là làm 2 điều lấy prompt user truy vấn vi6 database lấy top k keyword trong từng keyword lấy top m ảnh reference sau đó làm ảnh reference cùng với prompt để làm input ... + ảnh reference nếu có (ko thì vẫn generate) để generate luôn"
- Over the cap: "Như bước sửa: ≥1 ảnh/keyword theo điểm". Keyword source: "optional nha default prompt gốc". Service down: "Tui ok với solution này nha".

PM answers: Q1 `original_plus_caller_enhanced` without an enhanced prompt uses original keywords and records `enhanced_keywords_source: none`; never keywords from a VLM-written prompt. Q2 a reference whose subject does not resolve to exactly one subject is refused with a recorded reason. Q3 cloud Gemini gets no references by default (R-232); retrieval never sends. Q4 generation shares the correction threshold set.

### Research required before code

1. Where is the principal hardcoded (client request hash, `_verify_binding`, API scope check, identity middleware, server composition, config) at base `432b11b`?
2. Which correction allocator rules (order key, tops-first, extras, identity-key equality, asset dedupe, cap on distinct assets) must the generation allocator reproduce?
3. How does `reference_subject` resolve a subject and what makes it return `None`?
4. Which evidence hash scopes contain the files this task edits?

### Configuration impact

- **Settings:** `knowledge.auto_bundle.principals.<id>` (replaces `service_principal`; ids `correction_retrieval`, `generation_retrieval`; each `api_key_file` is a direct child of `.secrets/` or null, plus scopes); `generation_pipeline.retrieval.{mode, max_keywords (k), per_keyword_max_references (m), total_reference_limit, keyword_source, enhanced_keyword_budget_calls, pre_check, knowledge}`.
- **Schema/source:** `src/image_correction/config.py`. **Profiles:** all tracked profiles migrate `service_principal` to `principals`; `dev.yaml` and `linux-h200.yaml` declare `generation_pipeline.retrieval.mode: off` (R-233) and a disabled `generation_retrieval` principal.
- **Digest effect:** the key rename changes the configuration digest of every profile with a `knowledge` block (listed in the Completion report). The `generation_pipeline` section is omitted from dumps while retrieval is off.
- **Evidence:** correction retrieval modules change; the hash-scope list is in the Completion report.

## Completion report

### Result

Retrieval for generation is implemented under its own `generation_retrieval` principal. Behaviour:

- **Isolation (R-225, R-227):** `knowledge.auto_bundle.principals` (map, ids `correction_retrieval` and `generation_retrieval`) replaces `service_principal`. Each principal has its own key file and scopes; the listener has one identity layer per principal; keys must differ from the curator key and from each other (by value and by file); the API accepts only the two protocol ids; the service already scopes every read and blob read to `owner_principal`. The client binds its principal into the request digest and requires the bundle to name it. Both directions are tested at bundle, service, HTTP and composition level.
- **Keywords (R-219):** `build_generation_keyword_set` takes the ENTITY keywords of the TRUSTED ledger of the original prompt (shared extraction with correction, plan `None`). `keyword_source: original_plus_caller_enhanced` appends keywords of a CALLER prompt after every original one (tier key), within `enhanced_keyword_budget_calls` planner invocations; a caller keyword that names an object the original negates is excluded (`negated_in_original`). Q1: no caller prompt gives `enhanced_keywords_source: none`; a VLM-written prompt is never a source.
- **Allocation (R-219, user "≥1 ảnh/keyword theo điểm"):** `allocate_generation_references` mirrors the correction allocator for original keywords (property-tested equal), adds the tier key, and over the cap drops the lowest keywords with `dropped_by_cap` (not capped). A generator limit below the configured total, an unresolved or unsafe subject (Q2), a binding or transfer conflict, expiring rights and a cloud route are recorded cap reasons. A cloud route drops every reference (`cloud_references_forbidden`, Q3, R-232).
- **Failure (R-229):** no keyword or no match is text-only and not capped; client setup, transport, auth, binding or expiry failure is text-only with `retrieval_unavailable` and the outcome is capped unverified.
- **Output:** a frozen self-hashed `GenerationReferenceBundle` (ordered references with blob hashes, keyword-to-requirement binding, lineage, cap reasons) plus the image bytes; GEN-PIPELINE and GEN-CORRECT reuse it, correction never re-retrieves. `compile_generation_roster` and `prompt_conflicts_with_roster` give the roster text per style.

### Files changed

- New source: `src/image_correction/generation_references.py` (allocator, models, roster, bundle), `src/image_correction/generation_retrieval.py` (keyword set, enhanced planning, request, retrieval).
- Edited source: `config.py` (principals, generation settings classes, ownership and combined-profile validators), `auto_reference_client.py` (principal parameter, allowlist, binding), `auto_reference_keywords.py` (plan `None`, `removed_requirement_ids`), `knowledge_auto_bundles.py` (`GENERATION_PRINCIPAL_ID`), `knowledge_api.py` (principal allowlist), `knowledge_server.py` (one identity layer per principal, key distinctness).
- Profiles: 15 tracked YAML files migrate `service_principal` to `principals`; `configs/dev.yaml` and `configs/linux-h200.yaml` add `generation_pipeline.retrieval` (mode off; dev k=4 m=1 total=4, h200 k=8 m=2 total=9, both source `original`, budget 0, pre_check off, knowledge null).
- New tests: `tests/unit/test_generation_references.py` (59), `test_generation_retrieval.py` (46), `test_generation_retrieval_config.py` (46), `test_generation_retrieval_service.py` (28), double `generation_retrieval_doubles.py`.
- Edited tests: `auto_reference_doubles.py` (`principal_id` parameters), `test_auto_reference_off_golden.py` (8 pins), `test_auto_reference_config.py`, `test_knowledge_auto_bundle_inputs.py`, `test_knowledge_auto_bundle_service.py` (principals migration).
- No documentation edited (docs once, at acceptance). `allocate_references` is not edited.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| 1. Where is the principal fixed? | worktree at base `432b11b`: `auto_reference_client.retrieve` (request digest), `_verify_binding` (owner), `knowledge_api._require_service_scope`, `knowledge_server.compose_curator_service`, `config.KnowledgeAutoBundleSettings.service_principal`, test doubles | code inspection | Seven fixed points, all migrated; the service store already compares `owner_principal` to the caller | code inspection |
| 2. Correction allocator rules | `allocate_references` (read only) | code inspection | Tops first by (-fusion, -raw_cosine, record_id, requirement_id); extras next; cap on distinct assets; per-keyword limit includes the top; identity-key equality for extras; asset dedupe with identity and subject conflict | code inspection, confirmed by the equivalence property test |
| 3. `reference_subject` | `reference_prompt_compiler.reference_subject`, `subject_is_safe` | code inspection | Returns the one subject of the requirement group or `None`; an unsafe word is refused; both give `dropped_subject_unresolved` (Q2) | code inspection, tests |
| 4. Hash scopes | `tests/unit/test_evidence_hash_scopes.py`, `.tmp/scopes.py` | experiment | See "Hash scopes changed" | experiment |
| Library behaviour | pydantic 2.13 (`Field(exclude_if=...)`, frozen models), FastAPI router dependencies, Hypothesis `ci` profile | existing use in the repo plus passing tests | `exclude_if` omits an off block from dumps; scopes dependencies are local names in parameter defaults | code inspection, tests |

### Pre-mortem dispositions (catalogue: `.tmp/pm-state/gen-w2-premortem-gemini-20261010.md` section 1)

Fail-closed allowlist invariant: a reference enters the frozen bundle only from a service bundle that the generation-principal client retrieved, whose `owner_principal` is `generation_retrieval`, whose request digest binds that principal, and that passes the allocator rules; every other path is text-only with a recorded reason, never a partial or guessed reference. Principals, scopes, keyword sources, cap reasons and resolutions are closed allowlists.

| Item | Disposition |
| --- | --- |
| UNI-01, UNI-02, UNI-03 | tested in `test_generation_retrieval.py` (mixed-script prompt admits nothing; bound applies to the normalized query; normalized duplicate) |
| NEG-01 | tested (`test_caller_keywords_never_name_an_object_the_original_negates`); heuristic residual below |
| NEG-02 | tested (zero-count entities give no keyword from either prompt) |
| NEG-03 | tested in `test_generation_references.py` (lowest keywords dropped, never the last image) |
| ID-01 | tested at bundle, client, service, HTTP and composition level (both directions) |
| ID-02, ID-03 | tested (roster index properties; divergent identity extra dropped as binding conflict) |
| CYC-01 | justified rejection: this module opens no GPU lease; lease lifecycle is covered in `test_knowledge_runtime.py` |
| CYC-02 | justified rejection and replacement: the budget is the planner-invocation count for the caller prompt (`enhanced_keyword_budget_calls`, 0 on the default path), tested; the original prompt keeps its single GEN-PLANNER call |
| PROT-01 | tested (cloud route sends nothing, capped `cloud_references_forbidden`) |
| PROT-02 | justified rejection: the CA path form is validated by the shared client settings (`tls_ca_bundle_file`) and tested with the correction client |
| FAIL-01, FAIL-02 | tested (no match versus unavailable; expiring bundle drops all and caps) |

Hypothesis properties: allocator equals the correction allocator (outcomes and sent-asset order over 1-4 keywords and 1-3 references); roster and binding invariants.

### Configuration audit

Tests: C = `test_generation_retrieval_config.py`, S = `test_generation_retrieval_service.py`, R = `test_generation_retrieval.py`, A = `test_generation_references.py`, I = `test_knowledge_auto_bundle_inputs.py`, G = `test_auto_reference_off_golden.py`. Profiles: all 15 tracked YAML files (principals); `dev.yaml` and `linux-h200.yaml` (generation block).

| Config path | Validation | Example or profile | Override or failure test | Literal class |
| --- | --- | --- | --- | --- |
| `knowledge.auto_bundle.principals` (keys) | only `correction_retrieval`, `generation_retrieval`; correction required; legacy `service_principal` refused | 15 profiles | C refusal rows (legacy, unknown id, missing correction), C optional generation | protocol-bound (ids) |
| `knowledge.auto_bundle.principals.<id>.api_key_file` | direct `.secrets` child or null; enabled needs a key for every entry, disabled none; unique across principals (case and slash normalized); credential-role ownership; distinct from curator and each other by value at composition | `null` in the profiles (key created by the operator) | C (enabled/disabled, shared, case and slash variants, non-direct path), S composition (shared value, curator value, missing file) | configurable |
| `knowledge.auto_bundle.principals.<id>.scopes` | closed scope allowlist, unique, at least one | all three scopes in the profiles | C non-default scope set and refusals, S generation read-only scope | configurable (names protocol-bound) |
| `generation_pipeline.retrieval.mode` | `off` or `auto`; `off` forbids `knowledge`, `auto` requires it | `off` in dev and h200 (R-233) | C, R off raises `GenerationRetrievalDisabledError` | configurable |
| `...max_keywords` (k) | integer 1..256, not bool | dev 4, h200 8 | C bounds, R k limit, combined-profile bound vs `auto_bundle.max_keywords` | configurable (bounds safety-bound) |
| `...per_keyword_max_references` (m) | integer 1..16, not above the total | dev 1, h200 2 | C, A allocation with m=1..3, combined-profile bound | configurable |
| `...total_reference_limit` | integer 1..64 | dev 4, h200 9 | C, A over-cap and `dropped_by_cap` | configurable |
| `...keyword_source` | `original` or `original_plus_caller_enhanced` | `original` | C, R enhanced after original, Q1 lineage, mismatch refusal | configurable |
| `...enhanced_keyword_budget_calls` | integer 0..2; `original` requires 0, enhanced requires at least 1 | 0 | C consistency rows, R budget tests | configurable (cost bound is safety-bound; PM decision pending) |
| `...pre_check` | `off` or `reference_audit_text`; recorded in the bundle for the orchestrator | `off` | C, R lineage field | configurable |
| `...knowledge` (client block) | same validation as the correction client plus label "generation knowledge client", direct `.secrets` key child, HTTPS for a remote endpoint | `null` while off (same pattern as `correction.references.knowledge`) | C (every refusal names the label; remote override), combined-profile key-role tests | configurable |
| `generation_pipeline` omitted when off | `exclude_if` on `RuntimeSettings.generation_pipeline` | dev, h200 | C (dump omits block, round trip when on), G digests | protocol-bound |

Mutants (copied source tree `.tmp/gen-retrieval/mut`, focused tests only, slot limiter; runner `.tmp/run_mutants.py`, removed after the run): 12 of 12 killed.

| Mutant | Target | Focused tests | Result |
| --- | --- | --- | --- |
| M1 tier key removed | `generation_references.order` | A | killed |
| M2 `dropped_by_cap` becomes a cap reason | `_CAP_REASON_BY_OUTCOME` | A | killed |
| M3 expiry boundary `<=` to `<` | allocator horizon | A | killed |
| M4 cloud route sends | `cloud_route` branch | A | killed |
| M5 subject conflict ignored | asset dedupe | A | killed |
| M6 negated-in-original allowed | `_overlaps_negated` use | R | killed |
| M7 source `original` accepts an enhanced plan | `build_generation_keyword_set` guard | R | killed |
| M8 generation principal not in the API allowlist | `knowledge_api._SERVICE_PRINCIPAL_IDS` | S | killed |
| M9 principals may share a key value | `knowledge_server._service_authorizations` | S | killed |
| M10 principals may share a key file | `KnowledgeAutoBundleSettings.validate_switch` | C, S | killed |
| M11 `original` allows a planner budget | `GenerationRetrievalSettings.validate_retrieval` | C | killed |
| M12 generation client key owns the correction role | `RuntimeSettings.validate_outbound_service_key_files` | C | killed |

Retained literals in the changed path: `KNOWLEDGE_SERVICE_PRINCIPAL_IDS`, `GENERATION_PRINCIPAL_ID`, `_TIER`, `_CAP_REASON_BY_OUTCOME`, `CAP_REASONS`, `ENHANCED_REQUIREMENT_PREFIX`, `_MAX_ID_CHARACTERS` (128, RegistryId), `_ENHANCED_REQUEST_SUFFIX`, `destination="local"` (Q3), schema version strings: protocol-bound. `_MIN_PLURAL_WORD` (3) and `_ARTICLES` in the negated-in-original overlap test: safety-bound heuristic (over-exclusion is allowed). Test fixtures: test-only. No `defect`.

### Checks (all unit or mock_contract on CPU; no live, GPU or cloud work)

Slot limiter, `-n 2`, `ANTHROPIC_*` removed, project `.venv`, project-local TEMP:

| Check | Result |
| --- | --- |
| New tests (`test_generation_references`, `_retrieval`, `_retrieval_config`, `_retrieval_service`) | 59 + 46 + 46 + 28 = 179 passed |
| `test_knowledge_*` and `test_generation_*` (17 files) | 882 passed, 7 skipped |
| config, profile, hash-scope, wp12, claude, gemma2 config suites (19 files) | 1029 passed, 23 skipped, 2 failed (both pre-existing, see below) |
| auto-reference client, config, keywords, off_golden, atk_table, negation, one_door, reader_inventory, release_gate, stage, synthesis, auto_references (12 files) | 597 passed, 1 failed (pre-existing) |
| After the final `dev.yaml` comment: off_golden, retrieval config, auto-reference config | 144 passed |
| Pre-existing failures, re-run on an extracted copy of base `432b11b` | `test_wp12_service_boundary::test_editor_serve_wires_the_inbound_key_as_its_authorization_value`, `test_vlm_diagnostic_config::test_enabled_block_requires_the_vision_profile`, `test_auto_reference_atk_table[A1-T8-R1-F7]` fail there too |
| `ruff format --check src tests scripts` | `641 files already formatted` |
| `ruff check src tests scripts` | `All checks passed!` |
| `mypy src` (win32) and `mypy --platform linux src` | `Success: no issues found in 231 source files` (both) |
| CR/BOM byte scan of the 34 changed files | none |
| Mutants | 12 of 12 killed |
| `not_run` | heavy auto-reference suites on unchanged code (see Problems), full suite (CI), live, GPU, cloud |

### Hash scopes changed

Computed with `.tmp/scopes.py` against the declared manifests used by `tests/unit/test_evidence_hash_scopes.py`:

- Edited existing modules `config.py`, `auto_reference_client.py`, `auto_reference_keywords.py`, `knowledge_auto_bundles.py`, `knowledge_api.py`, `knowledge_server.py` are inside five top scopes: `gemini-reference`, `flux-http`, `qwen-http`, `served` and `capacity-one`. Evidence that binds those scope hashes is stale and needs requalification (PM decision; no live evidence was regenerated here). They are in no `*-base` or `*-service` list.
- New modules `generation_references.py` and `generation_retrieval.py` are in no scope (no in-scope module imports them), so they stale nothing. `placement_implementation_sha256()` hashes the whole package and changes.
- Configuration digests: all eight profiles with a `knowledge` block changed (pins updated in `test_auto_reference_off_golden.py`); `configs/services/correction.example.yaml` is unchanged.

### Important changes and reasons (decisions not in the brief; PM decision pending user review)

- A cloud route drops every reference and records the cap reason `cloud_references_forbidden` (Q3, R-232); retrieval itself never sends and the bundle destination is always `local`. No `cloud_send_allowed` flag was added.
- `enhanced_keyword_budget_calls` is 0..2; `original` requires 0 and the enhanced source requires at least 1 (no silently ignored setting). `linux-h200.yaml` carries budget 0 (source `original`), not the design's 1, because the default path never plans a caller prompt.
- Cap-reason split: a generator limit below the configured total is capped (`generator_reference_limit`); the configured total is policy and not capped (`dropped_by_cap`).
- New modules instead of editing in-scope modules, to keep five evidence scopes stable beyond the unavoidable edits.
- Rejected: reading keywords from a VLM-written enhanced prompt (circular, Q1); a second knowledge service or shared key for generation (isolation by key and principal instead).

### Problems, risks and remaining work

- **Closed-vocabulary limitation (product finding).** The shared extractor only admits ENTITY clauses made of the closed positive vocabulary (`auto_reference_negation.POSITIVE_CONTENT_WORDS`); any clause with another word becomes `negation_scope_unproven` (no keyword, capped). Real generation prompts will mostly fall into text-only capped jobs until a reviewed vocabulary-widening task lands. Not widened here (shared with correction).
- NEG-01 heuristic residual: the overlap test is lexical (plural strip, substring); a synonym for a negated object (for example "oven" for "microwave") is not caught.
- Ignored `configs/evaluation/*.local.yaml` profiles still carry `service_principal` and will fail to load until the PM patches them to `principals`.
- `tests/unit/test_vlm_diagnostic_config.py::test_enabled_block_requires_the_vision_profile` fails in this worktree at the base commit (stale test, fixed on main by 3d28681): pre-existing, not touched.
- `tests/unit/test_wp12_service_boundary.py::test_editor_serve_wires_the_inbound_key_as_its_authorization_value` fails at the base commit too ("managed service configuration is incomplete"): pre-existing.
- `tests/unit/test_auto_reference_atk_table.py::test_every_attack_row_names_existing_tests[A1-T8-R1-F7]` fails at the base commit too (row names `off_golden::test_off_mode_profile_digests_equal_the_base_bytes`, which does not exist): pre-existing.
- `test_auto_reference_authority.py::test_revocation_leaves_no_derived_candidate_bytes[after_commit-False]` failed once under xdist load (it ran 97 s alone at base and 223 s here) and passed alone in this worktree: timing-sensitive, not caused by this change (the file's code path is untouched; the doubles change only adds defaulted parameters).
- Not run: heavy auto-reference suites that exercise unchanged code (`a8`, `a9`, `authority`, `revocation`, `use_guard`, `artifacts`, `execution`, `audit`, `linearization`, `safety`, `stage`, `synthesis`, `consumer_lifetime`, `r3_a3_merge` and similar), live and GPU work (none in scope), the full suite (CI owns it).

### Lessons learned (for `tasks/LESSONS_LEARNED.md`)

1. Symptom: most realistic generation prompts produced no keywords. Root cause: the shared extractor accepts a closed vocabulary and fails closed on any other word. Prevention: build retrieval test prompts from the vocabulary and record the coverage limit when reusing a fail-closed extractor.
2. Symptom: evidence scopes go stale from small edits. Root cause: scopes are import closures. Prevention: put new behaviour in new modules that no in-scope module imports and list the unavoidable scope edits in the handoff.
3. Symptom: a field rename changed every profile digest. Prevention: recompute the golden pins in the same change and say which profiles are unaffected.
4. Symptom: `Bash` fails with ENAMETOOLONG in this worktree path. Prevention: use PowerShell and the dedicated file tools.
5. Symptom: a Grep `glob` containing `.tmp/**` matched nothing. Root cause: the worktree path itself contains `.tmp`. Prevention: pass the directory as `path` and filter by file name.

## Handoff

- **Current status:** REVIEWING (attempt 1 complete, uncommitted in the worktree, ready for `opus-qa-high` and Gemini).
- **What was already done:** everything in the Completion report above: principals map and one identity layer per principal, generation settings and client block, allocator, keyword set, bundle, retrieval, roster, 15 profile migrations, 8 digest pins, 179 new tests, 12 mutants, lint and mypy clean.
- **What the next agent must do:** (1) review with the pre-mortem table as the checklist; (2) PM decisions: cloud references as a recorded cap reason, budget range 0..2, h200 budget 0, no `cloud_send_allowed` flag; (3) PM patches ignored `configs/evaluation/*.local.yaml` from `service_principal` to `principals`; (4) PM decides requalification for the five hash scopes; (5) plan a reviewed task to widen the keyword vocabulary, or generation retrieval will mostly return capped text-only jobs; (6) docs, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once at acceptance.
- **What must not be repeated:** do not run two pytest jobs with the same `--basetemp` (they delete each other's files); do not rerun the heavy auto-reference suites for this delta; do not edit `allocate_references`; do not widen the shared vocabulary here; the three base failures and the load-sensitive authority test are not caused by this change.

## Attempt 2 (fixes for the a1 reviews)

Brief: `.tmp/codex-prompts/r3-gen-retrieval-a2-sonnet.md`. Inputs: `tasks/R3_GEN_RETRIEVAL_A1_REVIEW_CLAUDE.md` (F1-F6) and `..._GEMINI.md` (F-01, F-02). Developer: Claude Code, Sonnet 5.5, effort high. Nothing committed (the PM commits). No documentation, notes or PM-owned files edited.

### Fixes (each as a class, with the sibling sweep)

| Finding | Class | Fix | Sibling sweep |
| --- | --- | --- | --- |
| F1 (P2) negation leak | Negation: the overlap test read one requirement kind | `generation_retrieval._negated_texts` takes the text of every requirement in the reviewed negative scope, of every kind (was ENTITY only) | bare `negative:x` and NEGATIVE with a dependency (now caught); `entity:no x` and zero-count ENTITY (still caught); other kinds that share a tainted segment (now over-excluded, allowed for optional extras); the caller prompt's own negative scope stays on the shared extractor (`extra.failure`) |
| F2 (P2) key ownership per listener | Identity and binding: credential role keyed by listener | `RuntimeSettings._knowledge_client_role` returns `("outbound", *listener, principal_id)` for a client of a separate service and the inbound principal role for its own listener; both clients use it (`config.py`, `validate_outbound_service_key_files`) | embedding, retrieval, VLM, SAM, editor bindings are unchanged; a combined profile keeps its own-listener role; case variants of the key path are normalized by the existing check |
| F3 (P2) bundle bindings | Evidence binding: per-field checks only | `GenerationReferenceBundleBody._validate_bindings`: reference requirement ids equal its keywords'; allocation requirement equals its keyword's; `retrieval_failure` needs `text_only` and `retrieval_unavailable`; each reference keyword has a `sent` allocation for that asset and blob; every `sent` allocation has a reference; a reference keyword resolved `matched`; no keyword twice in a reference | the last three are siblings the review did not list |
| F4 (P2) untrusted original ledger | Fail-closed boundary: trust checked for the optional ledger only | `build_generation_keyword_set` returns no keyword, failure and cap reason `ledger_untrusted` (new protocol-bound name in `CAP_REASONS`) when `is_trusted_generation_ledger` is false; retrieval then makes no service call and freezes a text-only, capped bundle | a hand-built `EnhancedKeywordPlan` with an untrusted caller ledger now admits no extra (`caller_enhanced_untrusted`); the planner path already checked trust |
| Gemini F-01 (P3) | Structure | an extractor failure of the caller prompt skips the admission helper (`_admit_caller_keywords` is a separate function) | behaviour is identical (candidates were empty); tested |
| Opus F6 (P3) | Stale wording | docstrings of `knowledge_service_identity.py` and `knowledge_auto_bundles.py`; off-golden note; config test renamed `test_every_tracked_knowledge_profile_declares_correction_and_stays_keyless_while_off` | notes and docs (N067 `service_principal`) left for the PM |
| Gemini F-02 (P3) | Heuristic boundary | not fixed: recorded as a residual (lexical overlap does not catch synonyms such as oven for microwave) | none |
| Opus F5 (P3) evidence | Scope list | recomputed below | every `implementation_*` definition swept |

### Hash scopes: full before/after list

Method: `git archive` of `432b11b` (base), `2fd87ee` (a1) and the a2 worktree into scratch; one script imported each digest function from each tree and printed it. Swept definitions: `editor_smoke`, `flux2_smoke`, `editor_concurrency_smoke`, `flux2_service_concurrency_smoke`, `gemini_reference_smoke`, `embedding_live_smoke`, `gemini_smoke`, `images_edit_served_evidence` (micro-batch and capacity-one files), `images_edit_qualification`, `images_edit_capacity_one_qualification` (same file tuple as capacity-one), `image_generation`, `flux2_private_http`, `qwen21_qualification` (base, service, HTTP), `reviewed_placement`, and `wp8_evaluation.implementation_closure` (whole package).

| Scope | Base `432b11b` | a1 `2fd87ee` | a2 (this tree) | Status vs base |
| --- | --- | --- | --- | --- |
| capacity-one | 985d44af7c32 | 2b6099b41b1d | 1d844a04aa07 | STALE |
| embedding-live-smoke | 38054611d9b1 | 9819235e1b08 | 927c4b7e31ee | STALE |
| flux-http | 60b5f97bfa0a | 477b9fe6587a | 5d0a3837ed61 | STALE |
| gemini-reference | 50c9750502d2 | 1c812ac48482 | 3a54cd06be18 | STALE |
| gemini-smoke | fb5f334c90a3 | faf6b1e75193 | 02842754644d | STALE |
| image-generation | 8ea35896cb07 | 3ad672c7f5de | 4cbb65c10c38 | STALE |
| images-edit-qualification = served micro-batch | d3e1ad22e43f | 65f46753dd77 | 89a116032257 | STALE |
| placement (whole package) | 3691ea296991 | 26cdafbec2f1 | f43ed1576b6d | STALE |
| qwen21-http | ef6473e10556 | 65abeb4a2445 | d6c960e56f8d | STALE |
| wp8 closure (whole package) | b08924051ec1 | 53d770044a0e | 16186cc35f73 | STALE |
| editor-smoke, editor-concurrency-service, flux2-smoke, flux2-concurrency-service, qwen21-base, qwen21-service | unchanged | unchanged | unchanged | unchanged |

So the stale list is ten digests (eight file-list scopes plus placement and wp8 as whole-package closures; the a1 list of five scopes plus placement missed embedding-live-smoke, gemini-smoke, image-generation and wp8). Every stale digest also changed between a1 and a2, so no a1 digest of these scopes stays valid. New modules are not exempt for the whole-package closures (placement, wp8). Requalification is a PM decision; no live evidence was regenerated.

### Configuration impact and audit (a2)

No new setting. Changed behaviour only:

| Operational value or behavior | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
| --- | --- | --- | --- | --- | --- |
| Credential role of the correction and generation knowledge clients | `correction.references.knowledge.api_key_file`, `generation_pipeline.retrieval.knowledge.api_key_file` | role includes the principal; a shared file is refused for any listener | tracked profiles keep both clients off (`null`) | `test_two_clients_of_one_separate_service_cannot_share_a_key_file_either_way` (4 cases), `test_the_shared_client_key_check_survives_a_case_variant`, `test_a_client_key_stays_distinct_from_another_service_binding_on_the_same_listener`, `test_the_generation_client_cannot_send_the_correction_principal_key`; key VALUE equality is checked at service start by `test_composition_refuses_a_generation_key_equal_to_another_principal` (values are read only by project Python at run time) | configurable |
| Cap reason and failure `ledger_untrusted` | none (derived from the ledger status) | member of `CAP_REASONS`; bundle refuses unknown reasons | not a setting | `test_an_untrusted_original_ledger_retrieves_nothing_and_is_capped` (6 cases), `test_every_cap_reason_is_an_allowlisted_protocol_name` | protocol-bound |
| Bundle cross-field rules | none (stored-bundle validation) | `_validate_bindings` | not a setting | `test_a_tampered_stored_bundle_is_refused_on_stamping_and_on_reload` (10 cases), `test_a_consistent_references_body_is_accepted_and_failure_with_its_cap_too` | protocol-bound |
| Negative-scope overlap | none (heuristic, `_MIN_PLURAL_WORD`, `_ARTICLES` unchanged) | all kinds in scope | not a setting | `test_a_negative_kind_requirement_blocks_the_same_object_from_the_caller_prompt` (12 cases), `test_no_requirement_kind_of_a_denial_lets_the_object_return_through_the_caller_prompt` (Hypothesis) | safety-bound |

Pins that change: none. No profile, example or configuration digest changed (the off-golden pins pass unmodified); the only profile-visible effect is that an invalid profile (two clients sharing a key file) is now refused.

### Mutants (copied allowlist tree `src tests prompts configs contracts scripts tasks`, focused tests, slot limiter, `-n 2`)

| Mutant | Target | Focused tests | Result |
| --- | --- | --- | --- |
| MA1 | negative scope back to ENTITY only | F1 rows and property | killed (2 failed) |
| MA2 | client role drops the principal | F2 rows | killed (2 failed) |
| MA3 | reference requirement binding unchecked | tampered-bundle rows | killed |
| MA4 | allocation requirement binding unchecked | tampered-bundle rows | killed |
| MA5 | failure needs no cap | tampered-bundle rows | killed |
| MA6 | reference without sent allocation accepted | tampered-bundle rows | killed |
| MA7 | untrusted ledger still retrieves | F4 rows | killed |
| MA8 | untrusted ledger records no cap reason | F4 rows | killed |
| MA9 | hand-built untrusted caller ledger admitted | sibling row | killed |

Not mutated: the F-01 early-return structure (behaviourally equivalent by design), docstrings, the `sent != carried` and keyword-twice rules (covered by tampered rows, not individually mutated).

### Checks (unit and mock_contract, CPU only)

| Check | Result |
| --- | --- |
| Delta: `test_generation_references`, `_retrieval`, `_retrieval_config`, `_retrieval_service`, `test_auto_reference_off_golden`, `test_auto_reference_config`, `test_knowledge_auto_bundle_inputs`, `test_knowledge_auto_bundle_service`, `test_evidence_hash_scopes` (slot limiter, `-n 2`, `ANTHROPIC_*` removed) | 543 passed, 1 skipped (symlinks unavailable on this host) |
| `test_vlm_diagnostic_config`, `test_vlm_selection_a2`, `test_wp12_service_profiles`, `test_automatic_mode` (key-sharing message users) | 194 passed, 1 failed: `test_enabled_block_requires_the_vision_profile` (pre-existing at base, stale test, see a1) |
| `ruff format --check src tests scripts` | `641 files already formatted` |
| `ruff check src tests scripts` | `All checks passed!` |
| `mypy src` and `mypy --platform linux src` | `Success: no issues found in 231 source files` (both) |
| Import origin | `image_correction` imported from the worktree `src` (checked in every probe) |
| `not_run` | full suite and heavy auto-reference suites (CI owns them); `--hypothesis-profile=explore` hunt; live, GPU, cloud and network work; replay of a1 mutants M1-M12 (targets unchanged except the ones re-mutated here) |

### Handoff (a2)

- **Current status:** REVIEWING (attempt 2 complete, uncommitted in the worktree).
- **What was already done:** F1-F4, the P3 items (Gemini F-01, Opus F6 wording in source and tests), the stale hash-scope list (above), tracked tests and 9 killed mutants.
- **What the next agent must do:** (1) delta review only: each of F1-F4 fixed, no regression in the changed lines (`generation_retrieval.py`, `generation_references.py`, `config.py`, three docstrings, four test files); (2) PM: `docs/note/N067` still says `service_principal`; correct the hash-scope list from a1 to the table above and decide requalification of the ten stale digests; patch the ignored `configs/evaluation/*.local.yaml`; record Gemini F-02 (synonym overlap) as a residual; (3) docs, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once at acceptance.
- **What must not be repeated:** do not recompute the hash scopes before the source is final (any later `src` edit changes the digests above); do not rerun the heavy auto-reference suites; the failing `test_enabled_block_requires_the_vision_profile` and the other two base failures are not caused by this change.
- **Lessons learned:** (1) Symptom: a negation guard read one requirement kind. Root cause: the guard was written for the shape of the first test row (ENTITY). Prevention: a negation or scope guard takes all kinds of the scope and gets a Hypothesis row per kind. (2) Symptom: credential-role ownership keyed by listener let two principals share a file. Root cause: the principal was not part of the role key. Prevention: every credential role names its principal. (3) Symptom: the stale-scope list in a handoff missed four scopes. Root cause: scopes were recalled by import closure instead of enumerated. Prevention: sweep every `*implementation*` definition and diff digests between two archived trees.

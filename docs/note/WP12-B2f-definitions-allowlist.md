# WP12-B2f definitions-only hash exclusions: superseded and retired

Date: 2026-09-27. Status: **SUPERSEDED AND RETIRED** by [Attempt 4 (Astra 2)](../../tasks/archive/closed-20261231/R2_WP12_B2F_TASK.md). The Attempt 3 policy below is historical, not an active safety gate. No live qualification.

## Retirement decision

**PM decision approved, decision 159:** retire the definitions-only exemption mechanism rather than patch it again. The active exclusion table was already empty. Evidence manifests must equal the full transitive project-import closure of their entry roots, with no exemption path. A narrower scope requires restructuring imports so the module leaves that closure; no syntactic safety assessment authorizes omission.

Three successive review rounds found distinct bypass families:

1. **Blacklist gaps:** permitted assignments, defaults, decorators and class bodies could execute at import; checking selected dangerous forms was incomplete.
2. **Allowlist gaps:** apparently approved names/definitions could execute through local callables, decorator application or rebound guard sentinels. Origin checks and a literal allowlist did not establish import-time safety.
3. **Class-creation hooks:** QA3's local `A.__init_subclass__` ran when `class B(A)` was defined although the checker returned no offenses. Imported bases have the same implicit execution boundary, including Pydantic's `__pydantic_init_subclass__` and Enum's `_generate_next_value_`; accepting their visible syntax is not a safety proof.

Attempt 4 removes the exclusion table, exemption-aware traversal, callable/decorator/base allowlists, guard-safety helpers and definition-only tests. `WITHDRAWN_B2F_EXCLUSIONS` retains just 16 historical names for membership regressions. Closure traversal includes conditional imports without evaluating guard names, as well as function imports, literal dynamic imports and subprocess entry points. Expected membership starts from each qualification entry root plus package initialization, independently of the manifest, so equality rejects both omissions and unreachable additions. External dependencies remain outside this project-source graph; this is not a general Python sandbox or a detector for arbitrary computed dynamic imports.

The copied-manifest regression invokes the real equality test for both removal and addition in each of four scopes. The extra entry is an existing project file outside the closure, so the failure proves equality enforcement rather than a missing-file check. The four ordered lists and production-computed digests must be identical before/after; snapshot artifacts are `.tmp/b2f-attempt4-before.json` and `.tmp/b2f-attempt4-after.json`. Final commands/results are in Attempt 4. The previously verified **13 newly stale reports** remain unchanged; evidence is not rebound. Other already-stale evidence, including WP10, is not declared fresh.

Verified Attempt 4 result: all four ordered lists/digests identical; **8/8** copied-manifest mutations rejected; **47** focused tests pass; full suite **4766 passed, 28 skipped, 1 warning in 420.49s (0:07:00)**. Ruff check/format and mypy pass. P1 is fixed by retirement; independent QA of this attempt and live requalification remain pending.

## Historical Attempt 3 policy (not valid for future exemptions)

**PM decision approved, decision 159:** replace the blacklist with the user's explicit statement/expression allowlist. Unknown AST forms are offenses. Import origins must resolve without rebinding; class decorators use the same imported-decorator allowlist as functions, because a module-defined decorator can execute arbitrary code when applied. Module-defined accepted classes may be bases. Reviewed builtins resolve to explicit `builtins.*` entries only while unshadowed. Calls have recursively checked arguments; neither `__all__` nor annotations receive a call exemption. Default arguments and annotations must be constants or names, including postponed annotations. Class bodies recurse through the same rules. Only a never-rebound `__name__` equality guard has an exempt body; a never-rebound imported `typing.TYPE_CHECKING` guard permits imports only. Else branches, star imports, generic parameter lists, metaclass keywords and unknown statements fail closed.

This is a conservative syntactic policy, not a Python sandbox or a proof that imported classes and attribute accesses have no behavior. Imported origins remain an explicitly reviewed trust boundary. There is no general `typing.*` or project-constructor wildcard. The implementation uses Python 3.12's existing `ast` API in the selected project interpreter (3.12.10), with no new library dependency or runtime invocation.

## Scope consequence

All 16 former exclusions fail the literal policy. The AST inventory and full import closure are retained in `.tmp/b2f-attempt3-scopes.json`; the tracked regression parametrizes all 16 withdrawn entries and requires each in every top scope. Reasons below are syntactic disqualifications, not observed malicious execution.

| Withdrawn exclusion | Disallowed forms present |
|---|---|
| `correction_review_operator` | Compound annotations in model/dataclass fields and function signatures |
| `embedding_live_smoke` | `Literal[...]` and container annotations |
| `embedding_server` | Compound annotations, `pass` class bodies, lambda and attribute defaults |
| `knowledge_runtime` | Compound annotations and generic function parameters |
| `knowledge_server` | Compound annotations and imported bases outside the reviewed base allowlist |
| `llama_build` | Subscripted callable alias and compound annotations |
| `qwen21_acquisition` | Callable alias, compound annotations and a called default (`tuple(Qwen21Component)`) |
| `qwen_embedding_artifacts` | Union annotations in function signatures |
| `sam3_smoke` | Container annotations and a lambda default |
| `service_contracts` | Subscripted aliases with field calls, compound annotations and lambda field factories |
| `vlm_gateway` | Compound annotations, negative-number expressions, `pass` class body and attribute defaults |
| `sam3_service` | Compound protocol/function annotations |
| `knowledge_api` | Generic functions, compound annotations and `pass` class bodies |
| `openai_embeddings` | `Literal[...]` annotations and subscripted aliases |
| `gemini_correction_route` | Compound annotations |
| `gemini_editor` | `Literal[...]` annotations and arithmetic expressions in field arguments |

Each top scope additionally gained the 13 modules reached through those withdrawn boundaries: `gemini_smoke`, `knowledge_contracts`, `knowledge_import`, `knowledge_index`, `knowledge_production`, `knowledge_store`, `managed_embeddings`, `qwen_embedding_backend`, `sam3_adapter`, `sam3_artifacts`, `sam3_process`, `sam3_worker`, and `sam3_worker_protocol`. Capacity-one inherits the served scope. Attempt 4 preserves these lists and removes the gate entirely; future exemptions are not permitted.

## Evidence and limitations

Historical focused scope suite: 116 passed; eight copied-source mutants were killed. Those results covered selected rules, not class-creation hooks, and cannot qualify the retired policy. No tracked references to `.tmp/b2f_attempt3_mutations.py` or `.tmp/b2f-attempt3-mutants/` were found before cleanup. Automatic approval review rejected their project-local deletion as "blocked by policy", so both are retained as obsolete historical artifacts, not runnable acceptance evidence. QA3's independent review is `.tmp/codex-reviews/b2f-qa3.txt`.

The previous ten stale HTTP/served reports still require requalification. Changing the HTTP manifest inside `qwen21_qualification.py` also changed its base/service file hashes: the two Qwen base reports (1536x1024 and 2048x2048) and the 1536x1024 service report became stale. Attempt 3 composition validation rejected the Qwen routes; the project's `_files_sha256` independently confirmed all three mismatches in `.tmp/b2f-attempt3-evidence.json`. Its profile binding verification reported zero digest mismatches. QA3 independently confirmed the 13-report inventory. The full re-run ordering and commands remain in the task handoff. No evidence was rebound. GPU, Linux and a new independent review of Attempt 4 remain separate work.

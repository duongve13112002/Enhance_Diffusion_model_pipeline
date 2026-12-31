> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Planner binding Attempt 2

## Task brief

- **Task name:** Planner binding Attempt 2, decisions 109-113.
- **Responsible role:** Implementer (AI Engineer / Developer).
- **Task difficulty and assigned model:** Moderately hard; Codex CLI, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 2 of the Sol pair.
- **Reasoning effort and reason:** high; changes affect evidence-bound payload provenance and permitted binding endpoints.
- **Preloaded skills:** repository `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`, read before edits.
- **Objective:** fix all four PM-triaged findings from `.tmp/review/PB_A1_REVIEW_SOL61.md` with tracked regressions and fresh targeted mutant evidence.
- **Current status:** REVIEWING; scoped implementation and validation complete, independent delta reviews pending.
- **What was already done:** Attempt 1 implemented payload v3/wire v4; its independent review reproduced lost rebuild provenance, ambiguous source endpoints and scorer graph bypass. PM deleted one manifest-bound mutant result; historical artifacts will not be rewritten.
- **Scope and affected files:** planner review reconstruction, ledger endpoint resolution, shared excerpt matching, WP13 actual-row validation and corresponding unit tests. This task file holds the detailed plan; repository-wide documentation is deferred until acceptance/integration per decisions 109-113.
- **Expected output:** source fixes, tracked regressions, 3-10 targeted mutants, fresh `.tmp/pb-a2/candidate-manifest.json`, approximately one-page `.tmp/pb-a2-final.md`.
- **Acceptance criteria:** incomplete v3 replies return bounded review outcomes with provenance intact; repeated explicit endpoints fail closed while unique duplicates and legacy matching remain valid; every v3 row receives graph validation and item evidence requires v3; focused tests, changed-file flake8/ruff and one mypy pass; no survivors or unexplained mutant errors; temporary trees removed and retained evidence hashed.
- **Constraints and security cautions:** canonical read-only virtual environment; worktree source/import assertions; project-local temporary paths; CPU-only, sequential jobs, no xdist, installs, network, providers, GPU, secrets, real ledgers, main edits, commits or pushes.
- **What must not be repeated:** broad Attempt 1 mutant replay, old reviewer probes, full suite, redundant verification of identical bytes, historical evidence rebinding or cleanup of another owner's artifacts.

### Configuration impact

None: no model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting changes. Existing `RequirementPlannerSettings` and dev/H200 profiles remain untouched. Payload identity and upgrade markers are protocol provenance; ambiguity refusal and graph validation are safety invariants. Temporary paths and mutation limits are test-only controls specified by this assignment.

## Detailed implementation plan

1. Preserve both `planner_payload_version` and `upgraded_from_version` in validated `_review_ledger` reconstruction. Test incomplete normal/repair replies, failed repair/fallback, retained requirements and marked upgrade provenance; inspect timeout reconstruction separately.
2. Detect multiple exact or normalized excerpt occurrences using the shared matching rules. Before v3 explicit endpoint deduplication, refuse ambiguous dependent/target endpoints with a blocking `binding_ambiguous` issue and no executable requirements. Preserve legacy first-match behavior and genuine duplicate declarations at a unique occurrence. Test repeated entities/attributes, case/separator normalization and overlapping matches with full coverage.
3. Validate v3 graphs independently of optional binding evidence: dependency existence, uniqueness, self/cycle, supported dependent kind and same-segment entity targets. Require v3 for item evidence and retain inference agreement checks. Preserve legacy scoring. Add graph-without-evidence regressions and adjust existing explicit fixtures to declare their required provenance.
4. Run focused files once on final bytes; run changed-file flake8 and ruff check/format, then mypy once. Use copied-source targeted mutations with passing baselines, import-origin assertions and bounded sequential children. Retain small results/logs, remove all Attempt 2 temporary trees after validating containment, and bind fresh source and evidence hashes.
5. Exhaustive self-review covers every finding, changed edge/failure path, security, provenance, configuration, lifecycle, tests and documentation consistency. Record the result here and hand off to PM for fresh independent delta reviews and integration.

## Completion report

- **Work completed:** preserved payload and upgrade provenance in validated review reconstruction; added a shared ambiguity check using existing exact/normalized matching rules and refused explicit dependent/target endpoints before deduplication; moved v3 scorer graph checks outside optional item evidence and required row provenance for evidence. Added tracked regressions in four test modules. No operational setting, dependency or profile changed.
- **Result and evidence:** all four PM-triaged findings addressed. Fresh `.tmp/pb-a2/mutant-results.json` replaces the missing evidence only for this new attempt; `.tmp/review/candidate-manifest.json` and Attempt 1 artifacts remain unchanged. New freeze: `.tmp/pb-a2/candidate-manifest.json`; short handoff: `.tmp/pb-a2-final.md`. These are CPU unit/mock_contract results, with no semantic/live quality claim.
- **Important changes and reasons:** ambiguity checks cover normalized matches even when an exact match exists, and include overlapping matches. Only explicitly declared endpoints are checked, retaining v2 and v3-omission compatibility. Genuine repeated declarations at a unique occurrence still merge. V3 normalized rows without evidence still receive uniqueness/self/cycle and compatible-kind/target/segment checks; legacy scoring is unchanged. Empty graphs validate structurally and cannot create mandatory coverage. Installed Python 3.12.10 `graphlib.TopologicalSorter(graph).prepare()` and its `CycleError` behavior were verified by local signature/source inspection; Pydantic 2.13.5 validates reconstruction, without unchecked copies.
- **Problems, risks and remaining work:** initial focused run had 14 failures caused by three newly written fixture mistakes: nonexistent failure enum, a v2-only upgrade field retained in a v1 fixture, and punctuation-only input omitted by segmentation. Corrected tracked fixtures pass. A mutation replacement marker matched both a diagnostic and the blocking set; the harness stopped before that mutant ran. An anchored marker corrected it, and the six remaining mutants ran without repeating the baseline/four completed mutants; reused source digests were checked. No scoped unresolved defect was found. Independent reviews and integration acceptance remain pending. Shared matching changes also stale any historical evidence scope that binds `prompt_segments.py`, including the inherited WP10 scope; do not rebind it.

### Commands and counts

All commands used canonical `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (`$py`), `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/TMPDIR `<worktree>\.tmp\pb-a2\tmp`. Offline library flags were enabled. Ruff/mypy cache paths were local. `run_focused.py` asserts application import origin and redirects the existing `project_tmp` fixture to direct `.tmp/pb-a2/fixture-*` children, preserving its `parents[2]` root contract. Mutation children assert copied ledger/planner/segment/scorer/producer import origins, override pytest `pythonpath`, use unique copied-source basetemps and a 45-second child timeout. One worker; no xdist.

| Check | Command | Result |
|---|---|---|
| Focused six files | `$py .tmp/pb-a2/run_focused.py -p no:cacheprovider --basetemp=.tmp/pb-a2/pytest-focused-01 tests/unit/test_planner_binding.py tests/unit/test_requirement_ledger.py tests/unit/test_requirement_planner.py tests/unit/test_prompt_segments.py tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py -q` | 261 passed, 14 new-fixture failures; 6.25 s |
| Corrected regressions | `$py .tmp/pb-a2/run_focused.py -p no:cacheprovider --basetemp=.tmp/pb-a2/pytest-regression-02 tests/unit/test_requirement_planner.py::test_incomplete_v3_rebuild_preserves_binding_provenance tests/unit/test_requirement_planner.py::test_review_rebuild_preserves_legacy_upgrade_provenance tests/unit/test_prompt_segments.py::test_excerpt_ambiguity_uses_all_matching_occurrences -q` | 23 passed; 0.44 s |
| Additional exact reproduction/overlap cases | `$py .tmp/pb-a2/run_focused.py -p no:cacheprovider --basetemp=.tmp/pb-a2/pytest-binding-final-03 tests/unit/test_planner_binding.py::test_distinct_repeated_entity_mentions_cannot_collapse_into_trusted_bindings tests/unit/test_planner_binding.py::test_ambiguous_binding_issue_is_release_blocking tests/unit/test_prompt_segments.py::test_excerpt_ambiguity_uses_all_matching_occurrences -q` | 13 passed; 1.39 s |
| Flake8 | `$py -m flake8 <changed src/tests files listed below>` | pass; 7 files |
| Ruff lint | `$py -m ruff check --no-cache <all changed Python files listed below>` | pass; 8 files |
| Ruff format | `$py -m ruff format --check --no-cache <all changed Python files listed below>` | pass; 8 files |
| Mypy, once | `$py -m mypy --platform win32 src` | pass; 152 source files |
| Targeted copied-source mutations | `$py .tmp/pb-a2/mutants.py`, then `$py .tmp/pb-a2/resume_mutants.py` | baseline 39 passed; 10 killed, 0 survivors |
| Diff hygiene | `git diff --check` | pass |

The six focused files contain **278 distinct final cases with passing evidence across these runs** (275 original cases plus three additions). Corrected tests were rerun; unchanged successful cases were reused. The copied-source baseline covers all 39 Attempt 2 regression cases. Its benign warning is pytest's already-imported anyio assertion-rewrite warning; collection and selected tests succeed. No broad suite or Attempt 1 mutant replay was run.

Exact static-check file list (flake8 omits the script):

```text
src/image_correction/requirement_planner.py
src/image_correction/requirement_ledger.py
src/image_correction/prompt_segments.py
scripts/wp13_planner_score.py
tests/unit/test_requirement_planner.py
tests/unit/test_planner_binding.py
tests/unit/test_prompt_segments.py
tests/unit/test_wp13_planner_score.py
```

### Targeted mutant results

| Mutant | Changed guard | Result |
|---|---|---|
| drop-payload-provenance | Omit rebuild payload identity | killed |
| drop-upgrade-provenance | Omit rebuild upgrade identity | killed |
| ignore-target-ambiguity | Check dependent endpoints only | killed |
| ignore-dependent-ambiguity | Check target endpoints only | killed |
| ambiguity-advisory-v2 | Remove ambiguity from blocking issue set | killed |
| ignore-normalized-ambiguity | Ignore normalized second occurrence | killed |
| skip-v3-cycle-check | Skip topological cycle validation | killed |
| skip-v3-unique-self-check | Skip dependency uniqueness/self guard | killed |
| graph-needs-item-evidence | Reintroduce graph checks gated by evidence | killed |
| allow-unversioned-evidence | Accept item evidence without v3 marker | killed |

Each result binds its mutation text, original/mutated source digests, selector, exit code, copied import-origin assertion and retained log. Exit/collection/import errors are not counted as kills. The interrupted harness log is retained to disclose the marker failure.

### Exhaustive self-review

| Dimension / criterion | Evidence and result |
|---|---|
| All four triaged findings | Tracked reproductions pass; fresh mutant results will be bound by the new manifest |
| Reconstruction / edge and failure paths | Incomplete repair, schema/response/deadline failure and failed/incomplete fallback retain valid v3 bindings; marked upgrade persists; round trips validate and outcomes remain review-only |
| Timeout / lifecycle | Actual timeout branch rebuilds the structured base, which has no retained v3 requirements; unchanged existing timeout/concurrency tests passed in the focused file. No additional service timeout behavior introduced. All owned child sessions exited; no server/worker started |
| Source ambiguity / permissions | Repeated entity and attribute endpoints, case/separator normalization and overlap refuse before deduplication; full-coverage catch-all cannot make the refused ledger trusted/executable |
| Compatibility | Unique duplicate declarations, forward references, v2 first-match/hash shape and v3 omitted bindings remain covered by passing focused tests |
| Scorer integrity | All v3 rows validate graph independently of evidence; cycles cannot return strict_complete; item evidence requires v3; unsupported gold scopes stay unscorable; legacy fixture scoring passed |
| Security / credentials | Only synthetic fixtures and generated dummy credentials; no secrets, real ledgers, provider/network/GPU access, installs or Git mutation |
| Configuration / literals | Every retained literal classified below; no operational setting or hidden material default changed |
| Tests / dependency usage | Focused coverage and targeted mutants pass; static checks pass once on final bytes; installed stdlib/Pydantic behavior verified locally |
| Docs / evidence / delivery | Existing contract claims remain consistent with the fixes. Repository-wide docs deferred to PM acceptance; historical freeze untouched; branch `codex/planner-binding-20261001`, base `dd75b068b842e9c968c81147bf9803b24c340367`, no commit/push |
| Cleanup | `.tmp/pb-a2/cleanup.json`: 23 direct temporary trees removed, including all 12 mutation-copy directories; zero remaining temporary directories; small scripts/logs/JSON retained |

### Lessons for PM acceptance

New fixtures must use actual enum members and exact version-specific schemas. Mutation markers must be anchored to one syntax location before running the harness; preserve completed hash-bound results when only the harness fails. Append to the shared lessons file only at acceptance per decisions 109-113.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational setting changes | Existing `RequirementPlannerSettings`; unchanged profiles | Existing validation unchanged | dev/H200 unchanged | No changed operational value requiring override | configurable |
| Preserve payload/upgrade fields and existing version identities | `RequirementLedger` provenance schema | Validated reconstruction and round trip | Existing ledger contract; no profile value | `test_incomplete_v3_rebuild_preserves_binding_provenance`, `test_review_rebuild_preserves_legacy_upgrade_provenance` | protocol-bound |
| Ambiguous explicit endpoints cannot authorize a binding | Shared source matcher and `resolve_planner_payload` | Before deduplication; dependent and target checks; entire ledger refusal | Existing exact-span binding contract | `test_ambiguous_explicit_endpoints_refuse_even_with_full_coverage`, `test_distinct_repeated_entity_mentions_cannot_collapse_into_trusted_bindings` | safety-bound |
| `binding_ambiguous` and fixed redacted diagnostic text | `PlannerIssueCode`, blocking registry | Literal allowlist; blocking issue; no provider text persisted | Planner repair/refusal protocol | `test_ambiguous_binding_issue_is_release_blocking` plus endpoint tests | protocol-bound |
| Matching normalization and zero-based offsets, retained regex/separator syntax | `prompt_segments._excerpt_pattern`, `locate_excerpt` | Existing matching semantics; exact raw offsets | Existing source-span contract | Existing prompt-segment focused tests; `test_excerpt_ambiguity_uses_all_matching_occurrences` | protocol-bound |
| Second occurrence / overlapping offset increment `1`, negative find sentinel `0` checks, boolean refusal results | `excerpt_is_ambiguous` | Count at least two eligible starts; no configurable ambiguity bypass | Binding safety invariant | `test_excerpt_ambiguity_uses_all_matching_occurrences` includes exact/normalized overlap and unique/missing cases | safety-bound |
| WP13 version `3`, evidence field and fixed error strings | `_validate_actual` normalized protocol | Evidence requires v3; invalid versions rejected | Existing planner-run producer format | `test_item_binding_evidence_requires_v3_row_provenance`; existing version/evidence tests | protocol-bound |
| V3 graph uniqueness/self/cycle and dependent/target/segment constraints | `_validate_actual` | Every v3 row, independently of evidence; topological cycle check | Binding safety invariants | `test_v3_graph_is_checked_without_item_evidence`; existing explicit refusal tests | safety-bound |
| Synthetic prompts, selectors, work paths, one mutant worker and 45-second child ceiling | Attempt 2 regression/mutation harness | Test-only copies, local containment, import assertions and exit checks | Assignment's bounded CPU test environment | Passing baseline; 10 targeted mutants; cleanup report | test-only |

No new deployment/default value, unclassified literal, ignored configured setting or dependency change remains. Existing literal kind/evidence/version names retain their protocol meaning; graph/ambiguity rejection is a safety invariant, not an operator toggle.

**not_run:** full/canonical suite, Linux, old reviewer probe suites (superseded by tracked regressions), broad Attempt 1 mutants, tokenizer/chat-template/repair capacity, live providers/Gemini/Qwen, GPU, quality/performance, P5 requalification, fresh independent reviews, commit/push/main edits.

## Handoff

- **Current status:** REVIEWING; scoped fixes validated and ready for fresh independent delta reviews; integration acceptance pending.
- **What was already done:** all four fixes, tracked regressions, passing focused evidence for 278 distinct cases, final static checks, 39-case copied baseline, 10 mutant kills, Configuration audit, exhaustive self-review, cleanup and new candidate freeze.
- **What the next agent must do:** verify new manifest hashes, obtain fresh Sol/Opus delta reviews, then PM integrates and updates repository documentation once at acceptance; canonical/full/CI and P5 live requalification require their own authorized scope.
- **What must not be repeated:** unchanged focused/static checks during review absent concrete suspicion, old probes/broad mutants, historical evidence rebinding, frozen-gold edits, deleted Attempt 1 evidence restoration under its old identity, unauthorized providers/GPU/secrets or Git mutation.

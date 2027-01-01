> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# C5/C6 Audit Fix Task (decisions 628–633)

## Brief header (decision 336)

- **Goal:** remove all owned audit violations under R-261 and decisions 628-633 without rule-based interpretation or hidden operational defaults.
- **Done check:** the checkable finish line below; implementation is partial and is not accepted while the open findings remain.
- **Scope:** assigned scripts, tests/support, and tests by subject ownership; this task file; requested t4 classifier output after approval. No other cluster's files or PM-owned state.
- **Run limit:** Step 0 only until PM answers; execution-time budget unspecified. No paid calls, GPU, network, installations, detached processes, Git writes or sub-agents.
- **Trivial:** no.

## Task brief

- **Task name:** C5/C6 scripts and tests audit fixes
- **Responsible role:** Implementer, cluster C5/C6
- **Task difficulty and assigned model:** Code task; user requested Codex Luna. Actual session model is unverified here.
- **Reasoning effort and reason:** Not reported; not explicitly supplied by the assignment metadata.
- **Preloaded skills:** Integration continuation reads and applies `config-audit` and `handoff-report`; no sub-agent/model-setting change.
- **Current status:** Integration continuation on `r3-int-c56`; see its root-cause table, audit and latest handoff below. Required named suites are green; source-owner seams, frozen labels/pins and strict mypy failures remain open. Decision635 still removes collector licence/source attribution. Historical results apply only to their recorded bytes; the old broad runs are not restarted.
- **What was already done:** Approved Step0 and prior C56/635 work were integrated by PM. Current continuation migrates strict script callers and the explicitly assigned count helper, preserves refusals, and records current owner/importer evidence. No src/schema/profile/C7 or Git writes in this continuation.
- **Expected output:** Fix every in-scope confirmed P0–P2 finding and sibling in scripts/tests, classify all 237 t4 rows in `.tmp/afix-input/t4-class.md`, add red-proof regressions, and complete the configuration audit. Done when the scoped audit has no unresolved in-scope P0–P2 findings, required targeted test sets pass, and the task file records every finding, sweep disposition, test, audit row, and `not_run` item.
- **Constraints and security cautions:** No natural-language word lists or meaning-reading word/regex rules in scripts, test support, tests, tools, or configs; model output or structured fields decide. Fail closed on missing configuration/evidence. No paid calls, GPU, network, credential/auth/secrets access, Git writes, detached children, or `Start-Process`/`start`. Tests only via the foreground test-slot wrapper, max two pytest workers. Read only/edit only this checkout. Never edit A1/A2/C3/C4/C7-owned files; record dependent test files in this task file. No gate relaxation.
- **What must not be repeated:** Do not trust old class labels or provisional verdicts without tracing behavior. Do not edit tests owned by A1/A2/C3/C4; list them for their owners. Do not implement before the PM reads and answers this plan.
- **Ignored evidence paths:** `.tmp/afix-input/` contains the supplied audit evidence and must be read for the verdict; do not modify source audit inputs. `.tmp/` artifacts are not deliverables except the requested `t4-class.md` and small cited reports.

## Research required before code

Before changing each setting or rule, trace every caller and data path, enumerate every committed profile/config that must carry a new key, and inspect tests pinning the current behavior. Read the relevant rows in `PM-VERIFY.md`, `FIX-REGISTER.md`, `AUDIT-2026-11-08-FULL.md`, `wl-rows.md`, `t1-class.md` through `t3-class.md`, `unicode-review.md`, and the raw TSVs. For classifier consistency, inspect the existing `*-class.md` verdict vocabulary and apply it to all rows in `t4.tsv`. Verify any relied-on library behavior against the installed project `.venv` source or primary documentation; record version and evidence before code. Scope includes scripts, tests/support, and tests for modules not owned by A1/A2/C3/C4. Identify and list any required out-of-scope source/config changes before implementation; if a fix depends on such a change, stop and report the owning cluster/file.

## Configuration impact

Historical Step 0 impact inventory as submitted. The approved implementation uses required script-owned inputs and no shared YAML/schema edits; the final per-key Configuration audit below supersedes the preliminary entries.

| Affected behavior / supplied cite | Configuration impact and ownership boundary |
|---|---|
| `scripts/r3_a0/planner_only.py:48-49`; `scripts/r3_e2e/add_review.py:217-218`; `scripts/wp13_qwen_live.py:40,431` | Paid-call cap, false-pass target, request timeout: inspect existing validated settings before proposing any required new field. No source clamp or hidden default. |
| `scripts/r3_a0/kb_embedding_compare.py:40,167,215`; `scripts/count_verifier_qualification.py:67`; `scripts/check_evidence_composition.py:80` | Backend families, route/artifact groups, backend capability dispatch. Trace declared capabilities/config; source-schema dependencies go to C3/C4. |
| `scripts/vast/bootstrap.sh:320-326`; `scripts/removal_flag_probe.py:32,69` | Deployment route/profile and case minimum must be supplied by validated configuration. |
| `scripts/r3_e2e/run_generation_e2e.py:126-133,196,380-381,505,521-554,1674` | Cases, images, budget, deadlines, cancellation/poll/cooldown and GPU probe timeout: inventory every consumer and current profile. |
| `scripts/r3_e2e/unblind_e2e_results.py:604-648` | All gate thresholds from validated profile; preserve R-261 requirements. Do not encode user choices again as source equality clamps. |
| `scripts/wp13_qwen_live.py:335`; `scripts/wp13_planner_score.py:285`; `scripts/retrieval_eval/build_concept_cards.py:1065` | Required evaluation route and settled-cost evidence: absent/invalid data refuses; no fabricated route or zero cost. |
| `scripts/r3_e2e/collect_references.py`; `scripts/r3_refverify_replay.py:41-45`; `scripts/retrieval_eval/concept_route_prompts.py:24` | License/semantic decisions use model or structured evidence; request/requirements supplied explicitly. Any new model/call/budget path needs its full configuration inventory and PM-approved semantics first. |
| `src/image_correction/generation_jobs.py:79-81` (PM verification cite) | `MAX_RESUMES_BOUND` belongs to C3/C4, including profile value 10. C5/C6 must not edit it or duplicate its fix. |

No device, model identity, concurrency, generation geometry, artifact path, or lifecycle change is authorized by this documentation step. If later research requires one, add its audit row and settle ownership before editing. `configs/` and `src/image_correction/config.py` are not owned here: a required change to either is a stop-and-report dependency, not permission to edit them.

## Step 0 (decision 336; before any edit)

### Unknowns and failure modes

- The supplied audit may contain P0–P2 findings in scripts/tests beyond the explicitly listed findings; scope can only be finalized after searching the full report by owned path and cross-checking the register.
- `t1-class.md` includes 12 provisional rows; accepting them without reading their evidence could preserve a false classification or overlap another owner.
- Config schema/profile ownership may be outside C5/C6. Adding only a consumer-side key would create a hidden default or make profiles fail to load; such dependencies must be surfaced before implementation.
- Some exact error-text assertions may merely test presentation, while others may decide behavior from prose. Classification requires tracing whether the test asserts a stable error code or uses prose as a semantic rule.
- The 237 t4 rows may contain malformed/duplicate evidence, ambiguous classes, or findings owned by other clusters; class/verdict must follow the existing classifier tables and ownership rules, not guesswork.
- Tests may hide secondary language rules in fixtures, helpers, monkeypatches, or generated prompt support. A lexical search alone can miss behavior-based siblings; inspect callers and data flow.
- Red-proof tests and the prescribed suites can fail from environment/import-path or test-slot setup. Any environment issue must be reported, not bypassed.

### Ranked questions (proposed answers)

1. **Does any required fix cross into A1/A2/C3/C4/C7 ownership?** Proposed answer: no cross-owned edits; record affected files and transfer the dependency to its owner, stopping dependent behavior changes.
2. **Who supplies new schema/profile keys, including the resume bound?** Proposed answer: C3/C4 owns `src/image_correction/config.py`, `src/image_correction/generation_jobs.py` and shared configuration integration; PM must identify/approve the exact owner for any required `configs/` edits. Resume-bound value 10 is already settled and must not be re-asked or implemented here.
3. **What counts as a semantic word rule in tests?** Proposed answer: a test is prohibited when prose, a human-language token, or regex decides semantic behavior; exact stable error-code assertions remain allowed, and error-text-only assertions are retained only when they verify presentation without deciding behavior.
4. **How are ambiguous t4 rows classified?** Proposed answer: apply the exact classes and verdict criteria used by existing `*-class.md` tables; flag unresolved/other-owner rows with evidence and disposition instead of inventing a class.

No additional user decision is requested at Step 0; these are plan assumptions for PM review. If evidence contradicts them, stop and raise the specific blocker before code.

### Plan and checkable finish line

1. Inspect the supplied register, PM verification, full audit, word-list rows, classifier tables, raw TSVs, and Unicode review; identify every in-scope P0–P2 row and every cross-owned test/source file. Read and resolve all provisional t1 rows before relying on them.
2. Write `.tmp/afix-input/t4-class.md` with exactly 237 row classifications, using the other classifier tables' class/verdict format. Record ambiguous and cross-owned cases with evidence and disposition.
3. Before runtime changes, trace callers, tests, schemas, and all committed profiles for every affected choice. Complete Configuration impact and Research evidence; if required edits belong to another owner, stop and report paths.
4. Remove script/test word-list rules so semantic intent comes from configured model output or structured fields. Move each confirmed operational choice into required validated configuration; missing or invalid fields fail closed, and no gate is relaxed. Add red-proof regressions, override/refusal tests for each new value, and remove/rewrite tests pinning the old behavior.
5. Sweep owned scripts, tests/support, and in-scope tests for sibling patterns of every finding class; record each site with file:line and disposition. Search the complete audit for any other P0–P2 rows under owned paths and record the result.
6. Run the required focused test sets through `tools/agent-workflow/test_slot.py` in the project environment, foreground only, no more than two workers: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites, every test importing a changed module, and `rg -l "configs/" tests` if profiles change. Assert worktree import origin; use exact worktree `src` for PYTHONPATH and pytest `-o pythonpath`, and absolute owned scratch/TEMP/TMP/basetemp paths. Prove regressions against scratch pre-fix copies and run about 3-10 focused mutants of changed lines only, through the limiter, never tracked trees. Run no full suite. Record exact commands/results and `not_run` reasons.
7. Self-review ownership, fail-closed behavior, configuration audit rows, retained literal classifications, docs/research records required in scope, and Git status without writing Git metadata. Remove owned scratch artifacts except requested cited reports.

**Finish line:** all in-scope confirmed P0–P2 findings and siblings are fixed; cross-owner dependencies are separately listed with file/line and owner (a transfer does not count as fixed); all 237 t4 rows are classified; each changed behavior has a red-proof regression; each new config value has a non-default override and missing/invalid refusal test; required targeted sets pass through the limiter; task file contains the row-by-row configuration audit, sweep index, evidence, exact checks and `not_run`; no gate has been relaxed and no out-of-scope file was edited. An unresolved required dependency prevents completion.

### Fail-closed invariant

Only validated structured fields or configured model output may decide semantic intent, licensing, or acceptance. Required configuration and evidence are validated at the boundary; absent, invalid, ambiguous, or unsettled values cause explicit refusal/failure rather than a source default, clamp, inferred value, or success-shaped fallback. Exact NFC quote binding follows option A (decision 631), with no case/accent/compatibility folding or spelling inference. Literal multilingual inputs are allowed fixtures. Stable error-code assertions and exact error-message presentation tests are not automatically semantic word rules: trace their actual use. No quality gate is reduced.

### Sibling sweep plan

For each class, search owned scripts, `tests/support/`, and tests by subject module, then follow callers/fixtures/configs to find equivalent behavior: (1) human-language words and regexes deciding meaning; (2) source-pinned user/deployment limits, thresholds, timeouts, retries, defaults and clamps; (3) missing evidence coerced to a passing/zero value; (4) tests/support that encode semantic rules or pin removed behavior; (5) false literal-gate coverage caused by path omissions or self-declared classifications; (6) all remaining P0–P2 audit findings under owned paths. Record every hit as `file:line — class — evidence — fixed / test-only / protocol-bound / transferred / no finding`, with a concise reason. Cross-check the final sweep against the full audit, word-list rows and classifier TSVs.

## Steps

### Initial finding and ownership index (audit claims, not yet source-verified here)

- C5/C6 script P0-P2 candidates in the P5 table: P5-01/02/03/04/05/06/07/16/17/22/27/28; paid-call W2-P5-F9; WL-001 through WL-011. Verify uncertain P5-04/07 by full-path behavior. Audit suggestions to restore source pins or add language lists are not authority and conflict with decisions 629-633.
- C5/C6 gate candidates P5-08/09/10/11: `tests/support/literal_table_scan.py`, `tests/support/le_cap_scan.py`, `tests/support/bound_scan.py`, their inventories and `tests/unit/test_src_no_literal_tables.py`. Coordinate any C8 integration with PM before another owner edits these files. Full-report non-P5 sections and wave-2 findings still need a complete owned-path sweep.
- **Path discrepancy:** the brief cites `scripts/r3_e2e/build_concept_cards.py:1065`; full-audit P5-28 cites `scripts/retrieval_eval/build_concept_cards.py:1065`. Resolve by content/callers before edits; do not invent or create the former module.
- **A1 test referrals from t1:** `tests/unit/test_auto_reference_keywords.py:154,440`, `test_auto_reference_synthesis.py:871`, `test_concept_mentions.py:337`, `test_concept_retrieval_stack.py:41`. Read-only classification remains allowed; edits belong to A1.
- **A2 test referrals from t1:** `tests/unit/reviewed_placement_fixtures.py:61`, `test_count_agreement_rule.py:24,29`, `test_count_qualification.py:922,931`, `test_count_refs_538.py:56`, `test_count_relative.py:406`, `test_count_removal_merge.py:58`. Check provisional rows before relying on verdicts. `tests/unit/number_forms.py` is shared count-test support: trace ownership/callers and refer rather than assuming permission.
- **C3/C4 subject-test referrals:** `tests/unit/test_correction_negation_judgement.py:364`, t2 `test_editor_route_profiles.py:46,78`, `test_generation_reference_send.py:88,93`, t3 `test_noncomposable_profiles.py:30`, and likely `test_r3_content_predicate.py:49,50` (verify subject ownership before any edit).
- **Ownership to resolve after caller inspection:** `tests/fixtures/lmf1/{build_lmf1.py:37,kits.py:58}`, `tests/unit/test_lmf1_set.py:33,34` (A1/A2 linguistic benchmark), `tests/unit/generation_acceptance_doubles.py:97` (shared subjects), `tests/unit/test_automatic_gate_sweep.py:47` (gate tooling). `tests/support/field_readings.py:30` is explicitly C5/C6-owned, but changed APIs require cross-owner caller coordination.
- First classify all t4 rows using L/I/F/P/C/O and allowed/violation, verifying definitions and uses. Provisional t1 rows and exact-message t3 rows are unresolved, not accepted findings. Record each final site/disposition and row totals after approval.

### Step 0 — plan submitted

Copied the task-template structure and recorded unknowns, ranked questions, finish checks, fail-closed invariant, and class-sweep plan. No implementation changes made.

PM read and approved this plan in the follow-up assignment. Script-only settings use required validated CLI/config inputs under scripts; no shared config/profile edits. Resume bound remains C3/C4-owned. Recheck all 22 t4 I verdicts; parameter fixtures alone are allowed. Literal-path scratch cleanup is explicitly authorized at handoff.

### Step 1 — evidence reconciliation

Read actual script paths and found baseline WIP already removes the planner ceiling and exposes ADD false-pass target; these require verification, not duplicate fixes. WP13 has a script run-plan timeout but still clamps it against planner timeout.

Confirmed raw spend fallback at `scripts/retrieval_eval/build_concept_cards.py:1065`, script prose defaults and relation-policy sets, collector language rules, source caps in generation runner, and count-parser grammar in support. Shared-support consumers are cross-owner dependencies; no source/schema edits authorized.

### Step 2 — explicit script inputs and refusal paths

Made planner call caps and replay intent explicit, relation policies configurable over wire enums, missing scoring paths refused, and settled spend required rather than zero-filled. Removed runner operational ceilings; added required GPU-probe timeout and a required metric-target document (historical rates preserved in the script example).

Focused CPU regressions: 35 passed through the limiter (command and detailed evidence will be consolidated below). Existing owned caller suites now run in a separate bounded delta selection; no live inference, paid calls, GPU, or shared-profile edits.

### t4 I-row recheck (22 rows; PM answer 4)

All entries below are allowed test fixtures/protocol expectations, not deployment defaults. No row was accepted merely from its prior label. Assignment and relevant parameter-use sites were read; these decisions do not certify the underlying subject implementation.

| Original t4 site / name | Verdict and actual use |
|---|---|
| `test_retrieval_eval_dense_calibration.py:67` SNAPSHOT_IDENTITY | Allowed: synthetic snapshot identity paired with explicitly constructed embedding settings; evidence-binding fixture. |
| `test_reviewed_ledger_attempt5.py:299` BOUND_CONTROLS | Allowed: declared-format/expected-kind parameter cases; no prompt classifier in this table. A1/A2 subject, no edits. |
| `test_reviewed_placement_authority.py:605` CLOUD_PROVENANCE_CASES | Allowed: matching/mismatching provenance input tuples exercise identity binding; A2 subject. |
| `test_route_a_config.py:119` ROWS | Allowed: per-field override and invalid-input cases exercise configurable code; C3/C4 subject. |
| `test_sam_count_attestation.py:249` FRENCH | Allowed: explicit non-default language-scope configuration; A2 subject. |
| `test_sam_count_route.py:103` TAGS | Allowed: languages supplied to a test profile; does not set production defaults; A2 subject. |
| `test_text_e2d_review.py:70` PROVIDER_IDS | Allowed: parameterizes provider-neutral code over two providers; A1 subject. |
| `test_vast_remote_session.py:1511` TWO_ROUTES | Allowed: synthetic transport argument tuples test endpoint failover, not a deployed route choice. |
| `test_verifier_attestation.py:60` UNNAMED | Allowed: malformed identity inputs must fail exact protocol-name validation. |
| `test_verifier_attestation.py:98` STORED | Allowed: compatibility alias protocol expectations, not provider selection. |
| `test_verifier_attestation.py:177` KNOWN | Allowed: property-test input generator probes attestation listing; authorization comes from its supplied list. |
| `test_vlm_diagnostic.py:90` ALL_GEMINI | Allowed: explicit all-Gemini test configuration; no deployment default. |
| `test_vlm_gaps_1a_count.py:142` SPELLINGS | Allowed: malformed provider spelling refusal parameters; A2/C3/C4 subject. |
| `test_vlm_gaps_1a_enhancement.py:118` SPELLINGS | Allowed: invalid provider input parameters; C3/C4 subject. |
| `test_vlm_gaps_1a_judge_config.py:61` SPELLINGS | Allowed: invalid provider input parameters; C3/C4 subject. |
| `test_vlm_provider_neutral.py:86` EXPECTED_ALIASES | Allowed: stored identity compatibility protocol expectations, not deployment pins. |
| `test_vlm_provider_neutral.py:95` NEITHER | Allowed: malformed identity input parameters. |
| `test_vlm_provider_neutral.py:571` COMPOSITIONS | Allowed: explicit profile/overlay inputs, not forced production composition. |
| `test_vlm_served_identity.py:307` _ALLOWED | Allowed: accepted runtime/mode/proof input cases exercise identity evidence requirements. |
| `test_vlm_served_identity.py:315` _REFUSED | Allowed: rejected runtime/mode/proof input cases with stable refusal codes. |
| `test_wp12_b2d_settings.py:42` GUARD_MESSAGE | Allowed presentation assertion: stable configuration refusal is separately raised; no intent inference. |
| `test_wp12_service_profiles.py:30` EXAMPLES | Allowed: example-file inputs exercise separate service settings; C3/C4 subject. |

Other t4 referrals: `test_r3_prov_238.py:385` ENTITIES (planner double, A2); `test_r3_semantic_attestation.py:736,879` TABLE/_VOCABULARY (A2 semantic guard). Reviewed-ledger attempts 2-5 belong to C3/C4's remaining `reviewed_ledger.py`, not A1/A2. SAM count/sweep tables belong to A2; `test_sam_mask_rle.py:117` inflection oracle exercises A1 variants, with mask implementation in C3/C4. `test_support_deadline_completion.py:52` SAM_CALLS is I/allowed: a structured task-kind/call-count oracle. `test_retrieval_eval_cli.py:1661` RESTORER_SCRIPT and its sibling `vector_for` at :93 require migration with A1 retrieval/restoration tests; no replacement prompt lookup was introduced. `test_r3_e2e_yield_a3.py:1041,1117` REASON_OF is allowed presentation: the test separately requires the stable refusal code, site and field; the collector producing those refusals remains a violation.

### Script-key configuration inventory (current delta)

| Operational value | Required script input / example | Validation / test |
|---|---|---|
| Planner paid calls | `planner_only.py --max-calls`; historical example 15, local 0 | Required CLI; nonnegative local/positive Claude plus case count. CLI regressions pass. |
| Replay intent | `--request-text`, repeated `--requirement kind:text` | Required; nonblank request and nonempty valid structured requirements; C56 refusal regressions pass. |
| Relation policy | pre-registration `pick_relations` | Required for relation replies; known unique nonempty wire identifiers. Non-default sibling/broader combinations and refusals pass. |
| Generation case/image/budget/deadline/poll/cooldown values | Existing required generation/edit plan fields | Positive/nonnegative finite values, no source ceilings. Existing plan examples remain valid; large override regression passes. |
| GPU probe timeout | `run_generation_e2e.py --gpu-probe-timeout-seconds`; example 15 | Required; finite positive, before profile load. 23.5 override and invalid-value refusals pass. |
| Metric targets | `unblind_e2e_results.py --metric-targets scripts/r3_e2e/metric_targets.example.json` | Every metric key required; finite rate in [0,1], unknown keys refused. Six override/missing tests plus property refusal pass. |
| Removal minimum cases | `removal_flag_probe.py --minimum-cases`; historical example 30 | Required positive integer, case count enforced. Invalid, override and missing-input tests pass. |
| Bootstrap artifact route/profile | `--flux-route-id`, `--qwen-bootstrap-profile` | Required by selected artifact steps; isolated Bash override/missing/empty tests pass. |
| Embedding evaluation adapter | Required `kb_embedding_compare.py --backend` label, `--backend-family`, `--backend-factory module:class`, `--encoder-api encode/encode_role` | Explicit family/factory/API inputs, namespace/class validation and effective encoder-method tests pass. Lifecycle/model execution is not tested live. |

Remaining retained numeric literals in this delta: zero/one positivity and probability endpoints are mathematical domains, classified protocol-bound; seed and request/identifier byte/shape limits remain wire/parser-bound pending complete sibling audit; script example rates are configurable; all new synthetic values are test-only. Settled cost is recorded evidence, not configuration; missing/unsettled/invalid costs refuse. No source key/profile owned by C3/C4 was edited.

### Research evidence before implementation

| Behavior | Repository primary evidence read | Finding / implementation boundary |
|---|---|---|
| Paid-call cap | `scripts/r3_a0/planner_only.py`, complete file | Ceiling 15 already absent at HEAD; `--max-calls` still defaults to 0. Make explicit and test refusal/override. |
| ADD false-pass target | `scripts/r3_e2e/add_review.py`, complete file; `tool_config.py:252` | Required validated script config already used by verify and CLI; test baseline rather than inventing duplicate field. |
| Replay request/requirements | `scripts/r3_refverify_replay.py:41-45,305-366` | Hidden English defaults; replace with required validated inputs. |
| Relation selection | `scripts/retrieval_eval/concept_route_prompts.py:1-281` | Model emits structured relation enum; source pins allowed pick combinations. Validate configured combinations against wire vocabulary instead. |
| Spend aggregation | `scripts/retrieval_eval/build_concept_cards.py:1065` | Settled attempt cost is coerced to zero when absent; require finite nonnegative recorded values. |
| Runner input bounds | `scripts/r3_e2e/run_generation_e2e.py:115-275,285-390,460-556,1663-1675` | Operational values already required in plans but capped in source; remove ceilings while retaining true parser/wire bounds. Probe timeout needs required plan field and caller/test updates. |
| Collector | `scripts/r3_e2e/collect_references.py:1-150,335-735,740-915,1490-1755` | Licensing/policy reads prose and lossy spelling; model assessment authority design requires full caller/fixture research before changing this high-risk path. |
| Scanner scope | `tests/support/runtime_scan_scope.py`, complete file | HEAD already includes scripts. Missing test/tool/config scope and semantic-label trust still need concrete coverage analysis. |

No new external SDK/API integration chosen. Current work uses project-owned parsers and existing argparse/Pydantic patterns. All rows above are source-verified, not live inference evidence. Node read helper was denied by exact role allowlist and was not retried; continued scoped shell reads.

Embedding adapter research: read `qwen_embedding_backend.py:93-132` and `embedding_gemma2_backend.py:137-180,356-361`: both factories construct without model loading, then accept `(settings, *, device_id)` asynchronously. Their encode contracts are `encode(inputs, instruction=...)` and `encode_role(inputs, role=...)`, returning `.vectors`. Config selects the exact project-owned factory and API; no provider-family map, model-name guess, or cross-family fallback is needed. This uses existing installed project interfaces only; no external library parameters changed.

### Step 3 — callers and synthetic evidence

Migrated owned generation/edit/follow-up, replay, scoring and unblinding callers to explicit inputs. Historical WP13 fixture bytes and hashes remain frozen; separate labelled synthetic projections supply case-id/path inputs, never an English fallback.

The corrected core selection passed 492 tests. Cross-owned importer failures are recorded below rather than edited or hidden. No double is model evidence.

### Step 4 — sibling fixes

Replaced embedding provider mapping with explicit factory/family/API inputs, bootstrap artifact choices with required arguments, removal category inference with declared spans, and two profile readers with the existing strict loader. The removal scorer now refuses missing per-language recall evidence, preventing a vacuous pass.

The 330-test selection passed; after further owned importer migrations, the final delta selection passed 286 tests. ADD policy and WP13 source timeout were already corrected at HEAD and were verified without duplicate implementation.

### Step 5 — red proofs and mutants

Ran pre-fix copies using `git show HEAD:path` in contained scratch trees: 52 failed/11 passed; a later changed-test delta gave 11 failed/5 passed. Tests that depend on new helpers produce absent-API errors on HEAD and are not counted alone as behavioral proof; the command-level spend test, absent-path tests, explicit CLI acceptance/refusal, and restored-line mutants supply behavioral evidence.

Seven changed-line mutants were killed. The request-default test initially failed indirectly on a missing file; its I/O double was corrected and the mutant rerun failed directly with `DID NOT RAISE SystemExit` after producing `{}`. No mutated tracked file or real provider call was used.

### Step 6 — review and remaining work

Inspected the scoped runtime diff, source/caller paths, missing-evidence paths, CLI forwarding and stale inventory removal. Ruff lint passed; exact formatter output: `37 files already formatted`. Default repository mypy: `Success: no issues found in 482 source files` (src scope; this does not type-check every script).

This is partial implementation, not completion. Collector authority, shared semantic support, scanner completeness, remaining operational siblings and cross-owner migrations still prevent acceptance. No gate was relaxed to conceal them.

## Completion report — partial; R-261 remains open

### Step 8 — PM continuation decision and research

PM authorized configured model-only collector meaning, explicit structured test readings and all owned scanner/operational siblings. Provider/model/budget and policy inputs will be required in a separate script-owned profile; no shared source schema/profile changes. Old cleanup remains PM-owned; do not retry the denied deletions.

Read collector candidate/cache/collection/main callers, both evidence parsers, shared-helper wrappers and scanner traversal/bound extraction. The installed OpenAI chat parameter source confirms model/messages and JSON-schema response_format wire fields; transport implementation will use an explicit endpoint, bounded HTTP response, explicit timeout/retries and no environment proxy/auth defaults. Pre-mortem cases: metadata injection, mismatched hashes/provider/model, NFC-only quotes, malformed/refused/truncated output, exhausted budget, stale cache and failure cleanup. These become CPU regressions; no live inference is authorized.

### Finding index (sites refer to verified baseline; dispositions include continuation)

| Finding/class | Verified site | Disposition |
|---|---|---|
| W2-P5-F9 paid ceiling/default | `scripts/r3_a0/planner_only.py:349,357` | Ceiling 15 absent at HEAD; made cap required; refuse invalid caps and non-finite sampling period. |
| P5-01 false-pass policy | `scripts/r3_e2e/add_review.py:217`; `tool_config.py:252` | Already profile-owned at HEAD; override/missing/invalid tests pass in `test_hardcode_gate_policy`. No duplicate key. |
| P5-02 timeout clamp | `scripts/wp13_qwen_live.py`, `RunPlan.request_timeout_seconds` and run dispatch | Source 900 clamp absent at HEAD; remaining minimum composes two explicit budgets. Shared planner/config changes remain C3/C4. |
| WL-009/010 defaults | `scripts/r3_refverify_replay.py:45,80,305` | Removed reconstructed English request/requirements; require version, rounds and cap; rounds affect dry/live/local plans and paid preflight. |
| WL-011 relation policy | `scripts/retrieval_eval/concept_route_prompts.py:194,216` | Removed allowed pick-set pin; validate required unique known wire tokens. Updated owned guard property test to cover any configured combination. |
| P5-03 adapter map | `scripts/r3_a0/kb_embedding_compare.py:42,227,307` | Explicit family/factory/API; runtime managed scheduler now uses all selected devices and profile workers, preserving output order and close. CPU two-device doubles only. |
| P5-04 artifact groups | `scripts/count_verifier_qualification.py:82` | Already fixed at HEAD: local groups derive from deployment settings. Remaining branches implement supported route/artifact wire contracts and refuse unsupported formats; no fixed deployment group is restored. Backend contract changes belong to C3/C4. |
| P5-05 bootstrap choices | `scripts/vast/bootstrap.sh:326,331` | Required route/profile, fetch jobs, base configs and host/remote/embedding base-profile inputs. Missing/empty refuse; nondefault isolated Bash inputs reach consumers. |
| P5-06 minimum / category inference | `scripts/removal_flag_probe.py:57,130,198` | Required positive minimum; explicit flag spans decide expected labels, not category words; absent language recall evidence refuses. |
| P5-07 checker dispatch | `scripts/check_evidence_composition.py:77-100` | Unchanged dependency: C3/C4 `_load_editor_capabilities` only handles SDXL; replacing all branches would omit FLUX/Qwen HTTP evidence checks. Needs a generic capability/evidence loader before migration. |
| P5-08 scanner scope | `tests/support/runtime_scan_scope.py:13`; `le_cap_scan.py:69` | Expanded Python and data scope to scripts/tests/support/tests/tools/configs, with non-Python format review units. No fixture/path exemption. Independent inventory classifications remain required; C7 code itself remains parked. |
| P5-09 singleton/name sets | `tests/support/literal_table_scan.py:63,145` | Fixed singleton, unknown-name, ordinary string/table and regex discovery. Every review is content-bound; old labels alone do not approve changed source. |
| P5-10 self-raised allowance | `tests/unit/test_src_no_literal_tables.py:94` | Fixed: pending defects forbidden and inventory allowance must be zero; raised-ceiling regression passes. |
| P5-11 bound forms | `tests/support/le_cap_scan.py:23,43`; `bound_scan.py` | Added max_length/max_bytes/max_items/high/low and argparse numeric defaults across all Python areas. Bound inventory review is still open; no classifications fabricated. |
| P5-16 operational ceilings | `scripts/r3_e2e/run_generation_e2e.py:331,369,454,495` | Removed case/image/budget/deadline/poll/cooldown source ceilings; required plan fields and type/finite/domain validation remain. |
| P5-17 probe timeout | `scripts/r3_e2e/run_generation_e2e.py:1651,1996,2195`; `run_followup_edits.py:241` | Required positive finite CLI/API input, forwarded through local/HTTP/follow-up callers. |
| P5-22 metric policy | `scripts/r3_e2e/unblind_e2e_results.py:554,639,1182` | Required validated document supplies all six rates and partial-credit weight. Example preserves HEAD values; no quality approval or relaxed gate inferred from test overrides. |
| P5-27 route default | `scripts/wp13_qwen_live.py:294,427`; `wp13_planner_score.py:285` | Missing/invalid evaluation paths refuse. Historical unlabelled inputs cannot run until separately labelled/approved; hashes unchanged. |
| P5-28 missing spend | `scripts/retrieval_eval/build_concept_cards.py:932,1064,1086` | Require recorded finite nonnegative cost on every sent attempt; preserve raw evidence and mark aborted/null spend when unknown. Sum every attempt, not only first. |
| Profile-loader sibling | `scripts/gguf_token_counter.py:163`; `lmf1_experiment.py:211` | Strict loader; duplicate budget cannot overwrite. Counter requires plan/profile/probes, correct invocation arguments and contained non-linked artifact. LMF cap required in every mode. No shared schema/profile bytes changed. |
| Collector WL-001–008 and siblings | `scripts/r3_e2e/collect_references.py:84,344,462,514,1019,1081,1189,1211,1219,1230,1467,1506,1556` | Deleted prose licensing/policy/template rules, `names_licence`, generated regexes and metadata-key substring checks. Required configured model supplies bound structured rights; configured jurisdiction codes replace PORT_CODES. Invalid/refused/exhausted output means human review, never collection. |
| Shared semantic helper | `tests/support/field_readings.py:30,56,78,175,193,245` | Removed grammar/default readings; explicit CountReading inputs by ID only. Sibling polarity/text-reader/G4 helpers now use structured IDs and exact NFC. Cross-owner callers remain open migrations, indexed below. |
| Retrieval test semantics | `tests/unit/test_retrieval_eval_cli.py:93,1661,1696`; `test_concept_retrieval_stack.py:41,49` | A1 dependencies: substring vectors and exact-prompt restoration must both be replaced by structured scripted outcomes. No instance-only edit. |

These sites are the verified finding index, not an exhaustive clean bill for all scripts. Remaining independent literal/bound classification and the named ownership dependencies prevent closure. Discovered LMF cap, partial-credit and token-counter profile siblings were fixed in the continuation; their current values are explicit validated inputs.

### Classification reconciliation

PM supplied the completed `.tmp/afix-input/t4-class.md` (237 classified rows, 38 original violation verdicts); it was read and preserved, not falsely claimed as this implementer's output. All 22 I rows were rechecked individually above. REASON_OF and SAM_CALLS are allowed for the concrete reasons above. Remaining L/C rows are referred by subject; referral does not mean fixed.

Remaining t4 L/C referral sites (all unchanged):

| Site / table | Owner / required disposition |
|---|---|
| `tests/unit/test_r3_prov_238.py:385` ENTITIES | A2 planner double; replace text-to-entity inference with explicit outcomes. |
| `tests/unit/test_r3_semantic_attestation.py:736,879` TABLE/_VOCABULARY | A2 semantic guard/config; model/structured attestation migration. |
| `tests/unit/test_retrieval_eval_cli.py:1661` RESTORER_SCRIPT | A1 restoration/retrieval subject; migrate with :93 substring vector sibling. |
| `tests/unit/test_reviewed_ledger_attempt2.py:95` LEGACY_CUE_FORMS | C3/C4 reviewed ledger; inspect model-vs-fixture use before migration. |
| `tests/unit/test_reviewed_ledger_attempt3.py:162` CUES | C3/C4 reviewed ledger; no cross-owned edit. |
| `tests/unit/test_reviewed_ledger_attempt4.py:182` DENIAL_NAMES | C3/C4 reviewed ledger; no cross-owned edit. |
| `tests/unit/test_reviewed_ledger_attempt4.py:517` STRUCTURE_E2E | C3/C4 reviewed ledger; explicit structured outcomes required. |
| `tests/unit/test_reviewed_ledger_attempt4.py:559` ROUND_FOUR_CUES | C3/C4 reviewed ledger; no cross-owned edit. |
| `tests/unit/test_reviewed_ledger_attempt5.py:375` VALUE_TAINT_WORDS | C3/C4 reviewed ledger; no cross-owned edit. |
| `tests/unit/test_sam_count_dump.py:97` SCRIPT | A2 count/segmentation double; remove concept-name response selection. |
| `tests/unit/test_sam_count_sweep.py:278,325` CHANGE_TEXT/NOUN_FORMS | A2 count sweep; no per-language generation/inflection rule substitution. |
| `tests/unit/test_sam_mask_rle.py:117` IRREGULAR | A1 phrase variants; C3/C4 owns masks. Split by subject before editing. |

These are supplied findings with source/use reconciliation where stated, not a claim that every referred implementation was fully audited here.

The twelve provisional t1 violation rows were read at assignment/use sites:

| Site | Recheck / owner |
|---|---|
| `reviewed_placement_fixtures.py:61` | Confirmed semantic veto vocabulary; A2. |
| `test_auto_reference_synthesis.py:871,875-906` | P/allowed prompt-generation fixtures; explicit `reader_mentions_reference` controls the double, not cue membership. A1 subject. |
| `test_automatic_gate_sweep.py:47,216` | I/allowed exact module/function/state inventory; reason strings are only required nonempty, not interpreted. C3/C4 subject. |
| `test_concept_retrieval_stack.py:41,49` | Confirmed substring semantic vector checker; A1. |
| `test_correction_negation_judgement.py:364,376` | Confirmed exact text-to-negation double at :378; C3/C4/A1 semantic subject, requires explicit structured outcome migration. |
| `test_count_agreement_rule.py:24` | I/allowed CountReading unit enums supplied as test parameters; A2. |
| `test_count_agreement_rule.py:29` | P/allowed multilingual prompt/value fixture input; code receives explicit CountReading fields; A2. |
| `test_count_qualification.py:922` | I/allowed supplied language-tag test inputs; A2. |
| `test_count_qualification.py:931,1033` | I/allowed expected tag canonicalization with language_sets supplied to the test route; no deployment set selected here; A2. |
| `test_count_refs_538.py:56` | I/allowed explicit test KeywordGate configuration of Unicode script IDs; underlying keyword implementation remains A1-owned. |
| `test_count_relative.py:406` | P/allowed number-to-prompt generation; not a prose reader. Dependence on `field_readings` remains A2 work. |
| `test_count_removal_merge.py:58,62` | P/allowed number-to-prompt generation; shared semantic reader is separately a confirmed defect; A2. |

Nonprovisional t1 referrals remain in the initial index. t2's four deployment-test rows belong to C3/C4 and were not edited. t3 `test_noncomposable_profiles.py:30,40` compares recorded error prose to decide whether a profile refusal is acceptable: confirmed C3/C4 dependency. `test_r3_content_predicate.py:49,50,141` checks exception presentation while calling structured authorization, not prompt meaning; permitted presentation assertion under the PM answer. Its subject is C3/C4, unchanged. `test_lmf1_set.py:33,34` coverage pins require A1/A2 ownership work.

### Cross-owner caller migrations

`tests/support/field_readings.py` is owned here, but caller changes are prohibited by the brief. A2 must coordinate explicit `CountReading` inputs for these imports (test filenames under `tests/unit/`): `test_accepted_alternative_counts.py:40`, `test_agreement_count_route.py:62`, `test_cloud_audit_features.py:35`, `test_count_attestation.py:46`, `test_count_entities_plumbing.py:25`, `test_count_observation.py:55`, `test_count_relative.py:48`, `test_count_removal.py:57`, `test_count_removal_merge.py:38`, `test_count_removal_pairs.py:31`, `test_count_removal_same_target.py:35`, `test_count_removal_support.py:65`, `test_count_source_english.py:46`, `test_edit_batching_counts.py:37`, `test_mint_two_route.py:54`, `test_placement_verification_coordinator.py:43`, `test_relative_count_method.py:89`, `test_sam_count_attestation.py:70`, `test_sam_count_route.py:81`. Mixed C3/C4 support: `generation_acceptance_doubles.py:74,97`. Owned consumer to migrate with that API: `test_r3_e2e_edit_driver.py:55`.

Observed importer failures requiring owner edits: A1 `test_concept_selection_prompts.py` still expects removed harness `PICK_RELATION_SETS`; A2 `test_planner_binding.py` has four cases missing explicit evaluation paths; A2 `test_planner_required_fit.py` and `test_planner_wf_fix.py` still call the HEAD-required `_invocation(case, plan)` with only a case. Mixed C3/C4 `test_profile_reader_strictness.py:160` omits HEAD-required `base_path` in two parameter cases. These are not fixed and not hidden with compatibility defaults. C7 `tools/agent-workflow/` violations listed by the register remain parked; no tools were edited.

### Configuration audit — implemented delta only

All examples below are in `scripts/C56_INPUTS.md` unless a file is named. No shared YAML/schema/profile changed. A row marked verified describes CPU/double evidence, never live inference. Remaining open choices above prevent a complete section-5 audit.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Planner paid cap | required `--max-calls` | positive Claude cap covers cases; local explicitly zero | 15 / local 0 | cap 23 accepted, missing and invalid caps refuse in C56 tests | configurable |
| Planner sampling period | existing required `--gpu-sample-seconds` | positive finite | 1 in CPU fixture | NaN/Inf refuse before dispatch | configurable |
| Replay request/requirements | required `--request-text`, repeated `--requirement` | nonblank, nonempty structured requirements | actual run request, no canned answer | missing/empty refuse; explicit synthetic request used by replay suite | configurable |
| Replay template | required repeated `--version` | registered exact wire ID | v02 example | explicit v02 and missing/unknown tests | configurable |
| Replay repetitions | required `--rounds` | positive integer, affects every mode | 1 example | 3 planned calls; zero/missing refuse | configurable |
| Replay paid cap | required `--max-calls` | nonnegative, zero unpaid; covers versions × rounds paid | 0 dry run | replay budget/preflight and missing tests | configurable |
| Relation admission policy | required `selection.pick_relations` | unique nonempty known wire IDs for relation prompt | preregistered relation list | sibling/broader combinations and property tests; missing/invalid/duplicates refuse | configurable |
| Generation plan limits | existing required plan count/budget/timing fields | positive/nonnegative finite, seed wire bound only | existing plans unchanged | n32, budget2000, large deadlines accepted; existing invalid-plan tests | configurable |
| GPU probe timeout | required CLI/API, forwarded by follow-up runner | positive finite before profile load | 15 | actual subprocess timeout23.5; invalid values refuse | configurable |
| m_req_sat target | required metric-target document key | finite numeric [0,1], no bool | example 0.85 | key override0.123/missing; actual gate changes at0/1 | configurable |
| r_usable_gen target | same document key | same rate domain | example0.70 | per-key override/missing and invalid-rate property | configurable |
| r_repair target | same document key | same rate domain | example0.70 | per-key override/missing and invalid-rate property | configurable |
| r_preserve target | same document key | same rate domain | example0.85 | per-key override/missing and invalid-rate property | configurable |
| r_usable_e2e target | same document key | same rate domain | example0.80 | per-key override/missing and invalid-rate property | configurable |
| r_noop target | same document key | same rate domain | example0.90 | per-key override/missing and invalid-rate property | configurable |
| Removal sample minimum | required `--minimum-cases` | positive integer, count enforced | 30 | minimum1 accepted,31/zero/bool/missing refused | configurable |
| Bootstrap artifact route | required `--flux-route-id` in selected step | missing/empty refused; canonical route validated by existing acquisition CLI | flux2-klein | isolated function receives nondefault route; absent/empty refuse | configurable |
| Bootstrap Qwen profile | required `--qwen-bootstrap-profile` in selected step | missing/empty refused; path/profile checked by existing bootstrap CLI | historical package example | isolated function receives nondefault path; absent/empty refuse | configurable |
| Embedding label/family | required CLI inputs, family equals profile | label syntax, nonblank family, profile match | documented historical two families | nondefault runner arguments, missing and blank refusal tests | configurable |
| Embedding factory/API | required `module:class`, `--encoder-api` | project interface namespace/class/callable and implemented method wire contract | documented exact factory classes | explicit factory and encode/encode_role doubles; missing/invalid refusal tests | configurable |
| Case evaluation path | required case field | exact supported path enum | separate synthetic case-id labels | missing refuses; both labelled paths tested | configurable |
| Recorded spend | attempt `settled_usd` evidence | finite nonnegative, every sent attempt; no default | real run evidence, not an example charge | sum0.3; missing/negative/nonfinite/bool refuse; partial paid run aborts | protocol-bound evidence contract |
| Profile parsing | existing strict profile loader | duplicate keys / missing call-limit spelling refused | committed profiles unchanged | duplicate paid budget cannot overwrite; malformed-token-probe profiles refuse | safety-bound integrity |

New wire identifiers/method names, metric-key schema, mathematical domain endpoints and exact error codes are protocol-bound. Synthetic prompts/paths/values and CASE_PATHS are test-only. The zero-defect gate is a test-only integrity invariant, not a configurable defect allowance. Existing parser-byte/id/seed bounds and immutable heldout identities were retained; their complete class sweep is unfinished and is not certified merely by existing comments. No new source timeout/cap/provider default was added.

### Historical checks, red proofs and not_run (before PM continuation)

Environment: canonical project `.venv` Python3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; worktree `src` used for PYTHONPATH and pytest `-o pythonpath`. Every pytest/red-proof/mutant/probe ran in foreground through `D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py` with the canonical interpreter and at most two workers. Source-origin regression passed in current and scratch runs. TEMP/TMP/basetemp/cache remained in owned `.tmp/c56`; `ANTHROPIC_BASE_URL` unset. No models, GPU, paid/provider/network calls or credential reads.

| Selection | Result / evidence |
|---|---|
| Initial C56 configuration regressions | 35 passed,9.92s; early cache warning resolved with an explicit contained cache directory. |
| Initial importer delta | 64 failed,725 passed; owned stale fixtures/callers corrected; no failure erased by weakening expectations. |
| Corrected core delta | 492 passed,44.57s (`delta2.log`). |
| Required config/hash/depth/digest selection | 795 passed,2 skipped,2 warnings,281.06s (`required.log`): C56 config, replay, config_key_effect, evidence_hash_scopes, json_depth, gemini_client_pin, knowledge_curator_pin, requirement_pins, runtime_pins, weellm_runtime_pin, knowledge_digest_v2. Windows skips: POSIX mode bits and unavailable symbolic links. |
| Additional CLI/adapter/Bash/gate/caller selection | 330 passed,26.21s (`remaining.log`). |
| Broader changed-module importers | 43 failed,619 passed,2 collection errors,61.31s (`importers.log`). Owned relation/WP13 fixture errors fixed; cross-owner failures listed above remain. |
| Owned importer follow-up | 3 failed,120 passed,1 skipped,18.11s; exposed two more obsolete relation pins and a sibling plain profile loader, then fixed. Skip: ignored candidate-D patch absent. |
| Final changed delta | 286 passed,18.91s (`final-delta.log`): C56 config/adapter/Bash/profile, relation guard, WP13 plan, LMF experiment/denominators and no-plain-profile-loader gate. |
| Final causal profile regression | 4 passed,3.96s (`profile-final.log`); loader tests isolate rendering with labelled doubles. |
| HEAD scratch red proofs | `red-final.log`:52 failed/11 passed; `red-delta.log`:11 failed/5 passed; strengthened loader isolation `red-profile.log`:4 failed/1 passed. Missing-helper errors distinguished from behavioral proof. Separate command-level spend test on HEAD also failed as expected in the first baseline run. |
| Changed-line mutants | All seven killed: request default, relation pin, cost zero fallback, evaluation-path fallback, image ceiling16, probe timeout15, metric target0.85. Logs and exact command JSON retained; request mutant rerun uses the stronger causal refusal test. |
| Ruff | Lint `All checks passed!`; formatter exact output `37 files already formatted`. |
| Mypy | `Success: no issues found in 482 source files`; repository default src scope, not a claim of script-wide strict typing. |
| Scoped whitespace/Git inspection | `git diff --check -- scripts tests` passed; only owned paths and task report edited. No Git write. |

Command prefix for targeted sets: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -m pytest <listed selection> -q -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/src -o cache_dir=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/.tmp/c56/pytest-cache --basetemp=<absolute owned per-run path> --tb=short`. Red/mutant commands instead use `-n 0`, scratch cwd/src/temp and exact arguments in their command JSON. Retained evidence is under `.tmp/c56-reports/`; `delta-manifest.json` identifies final code/test bytes. Large scratch trees are disposable and are not evidence deliverables.

`not_run`: full suite (forbidden); configs sweep (no profile changed); live paid/GPU/network/Linux execution (not authorized/available); collector model experiments and their mutants (contract unresolved); shared-helper replacement tests (cross-owner migration required); scanner-expansion regressions (not implemented). Default mypy does not validate the new script adapter's full production lifecycle. Model identity/effort remain unverified; no claim of Luna execution was fabricated.

### Initial technical question (resolved by PM continuation)

PM selected the configured model-call contract in the continuation brief. The implementation sends complete metadata, validates structured rights/policy fields and exact NFC quotes, and records provider/model plus configuration, metadata and request hashes. Unavailable, invalid, refused and exhausted assessments never admit an asset and are listed for human review. Cached origins need fresh assessment; corrupt approval/hash bindings still refuse. The ambitious design is model assessment over complete bound evidence; the dropped narrow design is an expanded licence-word/template allowlist. CPU doubles prove plumbing only; no live model experiment is authorized.

### Step 9 — Implement collector authority and remove semantic test oracles

Implemented `licence_model.py`, required script-owned model profile, fresh cache assessment, human-review reporting, explicit transfer/report limits and model-field count doubles. Removed collector prose/template/confusable rules and migrated owned callers; source IDs, deed/URL, rendition, pixel, hash and approval checks remain structural gates.
Evidence: `authority2.log` 524 passed/1 failed/2 collection errors; `authority3.log` 152 passed/3 failed. The approved-cache regression was fixed by retaining strict failure for corrupt approved manifests; collection errors and three stale fixture expectations were corrected. Later model/request/buffer deltas need the queued final checks. `.tmp/c56/obsolete-semantic-tests.json` now maps179 superseded word-rule test definitions to output-driven regressions; URL/hash/pixel/approval tests were preserved.

### Step 10 — Expand scanner coverage and finish operational siblings

Implemented all six Python areas and four data areas, singleton/name/ordinary string collections, regex candidates, extra bound keywords and argparse numeric defaults. Bound literal reviews to content SHA-256; class labels alone cannot approve changed values. No old inventory labels or hashes were fabricated to make the wider gate pass.
Implemented profile scheduler/device use in the embedding comparison, explicit bootstrap fetch/base/host/remote inputs, LMF call cap, token-counter profiles/plan/probes, partial-credit policy and required collector network choice. Pending checks, per-key evidence and fresh inventory review remain distinct from implementation; `continue-core` is queued through the canonical limiter (two external slots occupied at the last observation).

### Step 11 — Complete caller propagation and audit-wide siblings

Threaded required model authority through knowledge export and reviewer CLI, retained corrupt-approval refusals, bounded model requests/responses and atomic call reservations, and removed obsolete semantic expectations while preserving transport/pixel/hash/report tests. Counter artifacts now require contained, non-linked paths; mixed-case secret path spellings refuse before filesystem inspection.
Fixed audit F6 thermal/prompt/count/geometry ceilings, F10's Claude endpoint fallback and F12's missing hard-case annotations. F3 multilingual extension tables, F4 generated numeral semantics and F7 planner thinking overrides are already absent at HEAD; current implementations consume declared plan data/base profiles. Step12 removes the neighboring count-tool operational ceilings through a separate script-owned resource profile, without changing a shared schema or profile.

### Continuation research evidence

| API / caller class | Primary source inspected | Verified behavior / limits of evidence |
|---|---|---|
| Model task transport | canonical `.venv/Lib/site-packages/`: OpenAI3.13.0 `chat/completion_create_params.py`; HTTPx0.28.1 `_client.py` and `_transports/default.py`; Pydantic2.13.5 | Explicit model/messages/JSON-schema wire; temperature [0,2], top_p [0,1], penalties [-2,2]; seed is best effort. HTTP transport's internal retries are explicitly zero so each outer attempt books exactly one request. CPU MockTransport only. Versions were read from each installed distribution's `METADATA:3` during final self-review; API source inspection preceded implementation. |
| Credentials | `src/image_correction/secrets.py:229`, `paths.py:108` | Existing `SecretLoader(ProjectPaths(root), max_bytes=...)` verifies direct secret-child containment, file permissions and one-line bounded reads. Runtime delegates to it; tests replace the complete loader and access no secret path. |
| Embedding lifecycle | `ManagedEmbeddingService`, managed scheduler and both existing factory APIs | Profile worker/device topology drives the dynamic queue. CPU two-device doubles verify use, order and close; no actual accelerator evidence. |
| Collector consumers | candidate/cache/collect/main; reviewer promotion/selection/CLI; `knowledge_export.py:491` | Every admission path now requires the same configured session. A cached origin needs a fresh bound assessment. Corrupt approved manifests still raise. |
| Other audit rows | `vl_embed_extension.py`, `generate_count_sets.py`, `wp13_qwen_live.py`, `claude_vlm_smoke.py`, `tool_config.py` plus their direct tests | Distinguished already-fixed HEAD data-driven code from thermal/count/prompt/default/annotation siblings; no frozen dataset/hash or shared source/profile schema edited. |

### Configuration audit — required collector profile (continuation)

Every row below is required in `scripts/r3_e2e/rights_model.example.json`, validated by `RightsModelConfig`; no field has a source default. `test_every_model_configuration_key_is_required` exercises omission for every row. Named override/refusal tests are tracked CPU/double evidence; final run results follow separately. Null is an explicit value for the credential/seed fields, not an omitted setting.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Provider provenance | `provider` | nonblank strict string, no controls | rights model example | `nondefault_identity_and_budget_reach_the_model`; blank/missing refuse | configurable |
| Model identity | `model` | nonblank strict string; response identity must match | same | identity override and response-model refusal | configurable |
| Adapter | `transport_factory` | explicit project module:callable syntax | same | `selected_factory_is_loaded_from_required_input`; missing/invalid namespace refuse | configurable |
| Endpoint | `endpoint` | HTTPS remote; HTTP loopback only; no userinfo/query/fragment | same | `endpoint_and_credential_are_the_explicit_inputs`; insecure remote/missing refuse | configurable |
| Credential reference | `credential_file` | explicit nullable strict string; required for network-enabled or remote input; SecretLoader containment/ACL | same | endpoint/credential loader double; absent/blank/unauthenticated network refuse | configurable |
| Credential byte budget | `credential_max_bytes` | strict positive integer | same | loader receives313; zero/missing refuse | configurable |
| Network permission | `network_enabled` | strict boolean; transport refuses off before credentials | same (false) | transport off/on double; missing refuses | configurable |
| Attempt budget | `call_budget` | strict nonnegative integer; locked reservation before each attempt | same (0) | identity/budget, exhaustion, concurrent reservations; negative/bool/missing refuse | configurable |
| Retry count | `retries` | strict nonnegative integer; each attempt consumes budget | same | `retry_attempts_are_bounded_by_both_explicit_inputs`; negative/missing refuse | configurable |
| Deadline | `timeout_seconds` | finite positive number | same | transport receives3.25; zero/Inf/missing refuse | configurable |
| Output token budget | `max_output_tokens` | strict positive integer | same | request receives37; zero/missing refuse | configurable |
| Sampling temperature | `temperature` | finite OpenAI wire domain [0,2] | same | `inference_values_are_required_and_reach_the_request`; out-of-domain/NaN/missing refuse | configurable |
| Nucleus sampling | `top_p` | finite wire probability [0,1] | same | same override test; invalid/missing refuse | configurable |
| Sampling seed | `seed` | explicit nullable strict integer | same | request receives17; bool/missing refuse | configurable |
| Presence penalty | `presence_penalty` | finite wire domain [-2,2] | same | request receives0.4; NaN/missing refuse | configurable |
| Frequency penalty | `frequency_penalty` | finite wire domain [-2,2] | same | request receives-0.3; invalid/missing refuse | configurable |
| Provider extensions | `request_options` | explicit JSON object, finite values; cannot override protected request/schema/sampling keys | same | configured stop option reaches request; reserved/nonfinite/missing refuse | configurable |
| Input byte budget | `max_metadata_bytes` | strict positive integer; complete input or refusal, never truncation | same | 4 refuses/200 admits in metadata-byte regression; zero/missing refuse | configurable |
| Reply byte budget | `max_response_bytes` | strict positive integer; streamed response bounded | same | transport positive/oversize3; zero/missing refuse | configurable |
| Reply read buffer | `response_chunk_bytes` | strict positive integer | same | MockTransport bounded reads with explicit2; zero/missing refuse | configurable |
| Asset read buffer | `asset_chunk_bytes` | strict positive integer, forwarded to real OfficialClient constructor | same | client read sizes2/11; zero/bool/missing refuse | configurable |
| Rejection text limit | `evidence_text_characters` | strict positive integer | same | `report_limits_are_explicit_and_effective`; zero/missing refuse | configurable |
| Rejection category/list limit | `evidence_category_limit` | strict positive integer | same | same configured report test; zero/missing refuse | configurable |
| Permission evidence limit | `permission_evidence_characters` | strict positive integer | same | same configured report test; zero/missing refuse | configurable |
| Jurisdiction admission | `jurisdiction_codes` | unique lowercase ASCII codes, explicit empty allowed | same | configured xy and allowed/disallowed jurisdiction tests; duplicate/uppercase/missing refuse | configurable |
| Semantic policy prompt | `policy_instructions` | nonblank strict string; model reads it | same | configured prompt reaches system message; blank/missing refuse | configurable |
| Commercial-use requirement | `require_commercial_use` | strict boolean; structured model field gates admission | same | `every_configured_rights_policy_changes_admission`; missing refuses | configurable |
| Derivative-use requirement | `require_derivative_use` | same | same | same policy override/refusal test; missing refuses | configurable |
| Attribution-duty permission | `allow_attribution_duty` | same | same | same policy override/refusal test; missing refuses | configurable |
| Share-alike permission | `allow_share_alike` | same | same | same policy override/refusal test; missing refuses | configurable |
| Explicit non-mature requirement | `require_explicit_non_mature` | strict boolean; Openverse mature field must itself be boolean | same | `source_maturity_policy_is_required_and_effective`; missing/nonboolean source refuse | configurable |

Additional continuation configuration audit (examples in `scripts/C56_INPUTS.md` unless named):

| Value | Required validated input | Validation | Override / refusal evidence | Class |
|---|---|---|---|---|
| Partial-credit score | metric JSON `partial_credit` | finite number in[0,1], not bool |0.1/0.9 change actual scoring; omission/invalid refuse; committed metric example0.5 | configurable |
| Fetch concurrency | bootstrap `FETCH_JOBS` | explicit nonnegative decimal integer | isolated Bash accepts0/7 and forwards value; missing/empty/negative/noninteger refuse | configurable |
| Host profile | common.sh `HOST_PROFILE` | nonempty before dispatch; existing consumer validates profile path/schema | `test_service_profile_functions_refuse_missing_and_forward_override`: nondefault path, missing/empty refuse | configurable |
| Remote profile | common.sh `REMOTE_PROFILE` | same | same per-setting test; nondefault/missing/empty | configurable |
| Main base profile | bootstrap `BASE_CONFIG` | nonempty before profile step; existing consumer validates profile | `test_profile_step_requires_both_explicit_base_profiles`: nondefault/missing/empty | configurable |
| Embedding base profile | bootstrap `EMBEDDING_BASE_CONFIG` | same | same per-setting test | configurable |
| Counter run plan | required `--run-plan` / `rendered_probe(plan=...)` | strict existing run-plan loader; no profile inferred from a filename | explicit nondefault planner values reach rendering; omitted plan refuses; missing/duplicate values refuse | configurable |
| Counter experiment profile | required `--experiment-profile` | existing strict profile loader and project containment | `test_token_probe_uses_the_explicit_profile_and_run_plan`; missing/duplicate profile fields refuse | configurable |
| Counter probe texts | required repeated `--probe` | nonempty trimmed content; no canned English probes | explicit synthetic probe rendered; omission/blank refuse before model work | configurable |
| Counter model artifact | required `--gguf` / `counter_artifact` | existing contained non-linked file; no substitute path | nondefault tiny owned fixture accepted; missing/outside/link refuse; no real model loaded | configurable |
| LMF call budget | required `--max-calls` in every mode | nonnegative; unpaid explicit0; paid preflight covers calls | nondefault cap and missing/negative refusal regressions; no source fallback sentinel | configurable |
| Collector network permission | existing profile `collector.network_enabled` now required | strict boolean | explicit on/off CPU transport doubles; missing refuses; profiles unchanged | configurable |
| Collector licence admission | existing `collector.accepted_licenses` | nonempty unique canonical wire IDs; no source policy list | configured CC-BY-NC admission requires the matching explicit model policy; malformed/duplicate/missing refuse | configurable |
| Count fixture readings | explicit `CountReading` / ID map | typed fields; missing reading stays unverifiable | field-only regressions and legacy-text-reader refusal; labelled doubles only | test-only |
| Count fixture quote budget | required helper `max_quote_characters` | strict positive integer | supplied nondefault used; omitted/zero/bool refuse | test-only |

Retained structural literals in the new model/collector path: task field names and error codes, one non-streaming judgement per booked HTTP attempt, SHA-256 lengths, JSON/NFC binding and OpenAI wire domains are protocol-bound. Official source/asset host identities prevent arbitrary fetching and are safety-bound. The explicitly supported CC identifier/deed parser is wire grammar, not a permission decision; policy/commercial/derivative/attribution/share-alike meaning comes from the configured model. Test model answers, buffer/score examples and synthetic credentials are test-only. Script JSON values are configurable. Count-plan/CSV/manifest parser byte envelopes and machine-ID grammar remain protocol-bound; image, seed and error-report budgets are required configuration in Step12.

### Step 12 — Finish resource configuration and structured-helper siblings

Added required `--resource-config` and strict `GeneratorResources` for every count-generator mode. Image reads, generated/reseeded seed validation and error presentation consume that profile; no shared configuration changed. Removed helper prose lookup/callbacks, first-word negation guesses and folded G4 quote equality; labelled doubles now use segment/field/ledger IDs and exact NFC evidence.
Research covered all six image reads, plan/override/error callers and direct script tests. Tracked tests exercise every resource omission/invalid value, nondefault budgets and actual read/report effects; source resource caps are no longer treated as protocol limits. Full model evidence must fit the configured manifest reader budget or collection refuses and removes staged asset files. Final checks and causal scratch proofs are recorded below when complete.

Self-review found a sibling format gap after the broad selection started: Python/JSON/YAML coverage omitted shell, PowerShell, JavaScript and other executable/configuration formats. These now produce whole-file review units bound to SHA-256; no prose parser or self-approval was added. Thirteen tracked format cases verify discovery and stale-content refusal, including uppercase format suffixes; Python suffix casing is also covered. A focused delta and refreshed site index are required; an additional scratch omission mutant covers this new finding. The broader run remains evidence for its loaded bytes, not the later format delta.

| Operational value | Required validated path | Validation | Committed example | Override / refusal regression | Class |
|---|---|---|---|---|---|
| Count image byte budget | resource profile `max_image_bytes` | strict positive integer, used at every image read | `scripts/r3_e2e/count_resources.example.json` | `test_configured_image_read_limit_has_an_effect`; per-key missing/invalid resource tests | configurable |
| Count seed budget | resource profile `max_seed` | strict nonnegative integer; covers base, stride and allowed regeneration | same | nondefault5000000000 accepted; generated seed beyond configured limit and missing/invalid refuse | configurable |
| Count error-report budget | resource profile `max_validation_errors` | strict positive integer | same | configured1 versus3 changes presented errors; missing/invalid refuse | configurable |

### Cross-owner migrations

The earlier count-helper caller index remains authoritative alongside this continuation list. These migrations survive the interrupted broad run; no missing field/default or prose oracle was restored. Paths below are under `tests/unit/`; no caller edits made.

| Owner | File:line | Required migration |
|---|---|---|
| A1 | `test_auto_reference_keywords.py:45` | `negative_texts` to explicit negative ledger IDs |
| A1 | `test_generation_negation_ledger.py:167,169,224` | callable oracle to segment-ID fields |
| A1 | `test_generation_polarity_admission.py:274,297,328,352,371,381` | callable/text oracle to segment-ID fields |
| A1 | `test_generation_polarity_judge_migration.py:59,81` | callable oracle to segment-ID fields |
| A1 | `test_generation_polarity_per_item.py:73`; `test_generation_retrieval_attacks.py:104` | explicit bound negation quotes |
| A2 | `test_count_refs_538.py:439` | negative ledger IDs |
| A2 | `test_missing_object_placement.py:204`; `test_planner_key_path.py:206` | explicit bound negation quotes |
| A1 | `test_auto_reference_synthesis.py:209,858,897` | unsafe field IDs, no text lookup; owner confirmed by `FIX-REGISTER.md:11` |
| C3/C4 | `test_enhancer_image_references.py:195` | unsafe field IDs, no text lookup |
| C3/C4 | `test_reader_stage_and_veto.py:160,204`; `test_route_a_runtime.py:189` | explicit segment-ID fields |

### Remaining configuration/ownership dependencies

- `scripts/check_evidence_composition.py:77-100` cannot gain a generic loader by editing its branches alone: C3/C4 owns `src/image_correction/managed_service_server.py:376`, whose capability loader currently admits only SDXL. A generic typed source loader must preserve FLUX/Qwen HTTP evidence checks. No source edit or bypass was made.
- Count resource configuration is implemented in Step12; the earlier proposed shared-profile dependency is superseded. Source count/backend support for values above former caps remains with A2/C3/C4; the script no longer silently clamps them.
- Shared count helpers now accept structured model fields only. A2/C3/C4 must migrate the callers in the cross-owner index; no prose reader or compatibility default was restored. C7 tooling remains parked.
- The expanded literal/bound inventories need fresh independent classifications bound to final content. Existing rows without source hashes are deliberately refused; this task does not fabricate approval metadata. Content binding prevents stale labels; it does not cryptographically prove independent reviewer identity.

### Continuation verification ledger

All commands use the environment and foreground canonical limiter described above. The final selection is the union of117 changed-module importers, the `configs/`-referencing tests and required config/hash/depth/digest suites:463 explicit files, not the full suite. Exact arguments and recorded PIDs are in `.tmp/c56/continuation-*-command.json`; results below distinguish historical bytes from final bytes.

| Check | Actual result / disposition |
|---|---|
| Continuation integration before caller fixes | `85 failed,1062 passed,1 skipped,14 errors` in35.46s; stale owned semantic fixtures and missing export propagation were then fixed. No green result claimed. |
| Continuation caller follow-up | `6 failed,640 passed,2 skipped` in21.62s; collector CLI buffer/authority forwarding and a stale prose-based fixture expectation were corrected. Bootstrap input cases passed on unchanged Bash bytes in this selection. |
| Count sibling follow-up before old-pin migration | `11 failed,561 passed,1 skipped` in103.77s; old ladder/thermal expectations and count error presentation were corrected, then resource-profile cases were added. |
| Corrected focused delta | `179 passed in 27.77s` (`continuation-focused.log`), before the final manifest-budget regression. |
| Current Ruff lint | `All checks passed!` |
| Current Ruff formatter | Exact output: `76 files already formatted` |
| Complete syntax candidate sweep |57769 candidates on final bytes, all unclassified against the old inventory;16 stale reviews. Area totals: scripts824, src5895, tests48246, tools2593, configs211. These are candidates, not confirmed semantic violations. Every file:line, kind, content hash and disposition is in `.tmp/c56/reports/sweep-candidates.tsv`; the JSON summary and importer indexes accompany it. Inventory gates remain failing pending independent review. |
| HEAD scanner red proof |7 failed/1 passed,4.58s: changed-content review rejection plus singleton/unknown-name/ordinary-string/regex discovery. |
| HEAD collector CLI red proof |1 failed/1 passed,4.08s: absent model profile reaches an action sentinel in the old collector. |
| HEAD count helper red proof |1 failed/1 passed,4.53s: legacy text reader remains callable before the change. |
| HEAD G4 red proof |1 failed/1 passed,4.07s: folded quote equality before exact NFC binding. |
| HEAD polarity helper red proof |1 failed/1 passed,5.58s: old oracle uses text lookup instead of segment IDs. |
| HEAD count-resource CLI red proof |1 failed/1 passed,5.04s: old CLI acts without a resource profile. |
| Continuation changed-line mutants | Ten causal kills recorded: quote binding, call budget, rights policy, tests scan scope, review hash, partial credit, annotation bypass, thermal clamp, seed ceiling and image-read ceiling. Individual logs/command JSON preserve the evidence. The first annotation-default experiment was invalid because its fixture hit `KeyError`; it is superseded by annotation-bypass (`DID NOT RAISE`,8 failed/1 passed), not counted as a kill. |
| Additional manifest-budget mutant | Killed:1 failed/1 passed,4.57s; removing the writer/reader budget guard incorrectly collects the asset. |
| Additional format-scope mutant | Killed:13 failed/1 passed,4.12s; omitting non-Python formats hides all13 required review units. These two additional self-review findings explain the continuation total of12 mutants rather than the planned approximate3–10. |
| Final scanner-format delta | `105 passed in 6.90s`; covers the later format/root/suffix changes. |
| Final463-file selection | `not_run`/incomplete: stopped at the240-minute turn limit, PM reports rc-9, last progress near73%. No aggregate pass/fail total or completed JUnit report exists. Preserve the partial log; do not restart this broad selection. |
| Resumed resource/manifest/collector delta | `2 failed,459 passed in154.72s`: only two owned count-test callers omitted the newly required resource CLI/input. Both callers were fixed; runtime code was unchanged. |
| Corrected count caller delta | `3 passed in6.87s`, including source origin and the two failed callers; the property regression still exercises all three reuse bindings. All other count-generator CLI callers were checked for explicit resource input; only the intentional missing-resource refusal omits it. |
| New counter CLI configuration evidence | `7 passed in5.26s`, including source origin, required-input omissions, blank-probe refusal and actual nondefault argument forwarding through labelled doubles. |
| HEAD counter CLI red proof | `1 failed,1 passed in4.08s`: HEAD reaches the forbidden profile-I/O sentinel without explicit choices. The fixed CLI refuses first. |
| Resumed required config/hash/depth/digest suites | `734 passed,2 skipped,2 warnings in219.41s`; skips are Windows POSIX mode-bit/symlink limitations. Warnings are installed dependency deprecations. Exact nine-suite selection plus source origin is in `continuation-required-command.json`; no full suite. |

`not_run`: interrupted463-file/importer/configs selection (turn limit; partial progress is not aggregate evidence), full suite (forbidden), live model/provider/network/GPU qualification (not authorized), Linux execution (Windows environment), source-wide mypy repeat (unchanged source and historical482-module result already recorded), independent inventory approval (separate review, not fabricated). Earlier completed focused/required checks remain historical evidence and will not be rerun without a changed path or unresolved concern. A tool-clock query was rejected by the role allowlist; no retry or alternative time query was made.

### Step13 — Resume and preserve state after timeout

Verified scoped Git status and `git diff --check`; no half-written patch or tracked change outside owned roots was found. Recorded the interrupted broad run as incomplete and promoted the cross-owner migration list to its own heading before any further implementation.
The recorded broad limiter PID6576 is absent at resume. Check descendants and finish only focused unresolved deltas; retain the current-byte/evidence manifest without depending on the absent completed broad XML. Step0 approval and all ownership boundaries remain unchanged.

Process limitation: querying descendants with local `Get-CimInstance Win32_Process -Filter 'ParentProcessId = 6576'` returned `Access denied` (HRESULT0x80041003). This action was not retried or reformulated; no process was stopped by name or guessed PID. The root PID is absent, but complete descendant cleanup cannot be certified through this denied interface. PM must verify any orphaned processes. Recall rebuild used the existing owned database (`indexed=0 unchanged=242 refused=0`); the combined search returned no hit, and no settled decision was re-asked.

### Step14 — Close the counter CLI configuration-evidence gap

Expanded the per-key continuation audit and added direct CPU/double CLI tests for required run-plan/profile/probe choices, blank-probe refusal before I/O, and nondefault plan/profile/probe/server/timeout/row forwarding. Runtime code is unchanged in this resumed turn.
Run only the new profile-reader delta, the unfinished count-resource/manifest/collector delta and one causal HEAD counter-CLI proof in the existing scratch tree. Historical successful suites and the12 completed mutants are not repeated. Final evidence retention now records the broad interruption explicitly instead of requiring or synthesizing a completed XML report.

### Step15 — Finish focused verification and freeze evidence

The461-case resumed selection exposed only two stale count-test callers; supplying the required resource argument/profile fixed both (3 passed with origin), while459 other cases had passed. New counter CLI cases7 passed and the HEAD absence-of-input proof failed at the intended pre-I/O sentinel. Required config/hash/depth/digest selection734 passed,2 Windows skips,2 Starlette/AnyIO deprecation warnings. Final Ruff lint passed; formatter exact output: `76 files already formatted`; scoped `git diff --check` passed.
Retained85 small evidence files (1722903 bytes excluding the evidence manifest) under `.tmp/c56-reports/continuation/`, including a compressed complete site index, explicit broad-interruption status,12-mutant index, exact commands/logs and SHA-256 manifests for85 code/test/input files and retained evidence. No runtime/test bytes changed after freezing. Policy-blocked cleanup was not retried; all resumed foreground commands exited. The old timeout's descendant inventory remains unverifiable because CIM denied access.

Environment self-review found that the initial runners did not explicitly set `HYPOTHESIS_STORAGE_DIRECTORY`; `tests/conftest.py:37` otherwise selects worktree `.tmp/hypothesis`, outside the task-specific scratch directory. The default Hypothesis profile has no example database, but that does not prove no auxiliary cache writes. Future child runs explicitly select their owned `.tmp/c56/hypothesis`. Existing run environments cannot be changed retrospectively; the broad run and already-started format check remain subject to this limitation. No shared Hypothesis tree was deleted or attributed to this task without evidence.

## Handoff — prior continuation (historical)

- **Current status:** Partial candidate with completed focused evidence; acceptance is blocked by the named ownership/API migrations and independent inventory classification. The interrupted broad selection is `not_run`, not green.
- **What was already done:** Model-only collector authority, structured count/polarity/text doubles, exact NFC binding, wider content-bound scans, required script inputs/resource profile and audit siblings. Rechecked22 t4 I rows and twelve provisional t1 rows. Required suites734 passed/2 skipped; scanner105 passed; resumed459 passed plus corrected callers3 passed; counter CLI7 passed;12 continuation mutants killed. Historical evidence is separate.
- **What the next agent must do:** PM coordinates A1/A2/C3/C4 caller and generic capability-loader migrations, obtains independent literal/bound classifications bound to final hashes, then requests delta review. Check affected importers/config profiles after integration using focused selections. PM alone commits, removes the policy-blocked scratch and verifies any descendants of the timed-out run.
- **What must not be repeated:** Do not restart the463-file broad selection, restore compatibility defaults/prose readers, self-approve inventory labels, change frozen fixture hashes, repeat unchanged successful checks, edit another owner's files, or retry denied cleanup/CIM access. Step0 remains approved; no new approval request is needed.

## Round4 — C3/C4 integration dependencies (PM approved, no new Step0)

Baseline737670bd verified clean in the scoped roots. Read `.tmp/afix-input/c34-other-owner-deps.md` and the relevant cd343b60 source through read-only Git. No source/profile cherry-pick or edit. Recall rebuild unchanged242; the scoped query produced no hit, so the PM's explicit contract remains authoritative.
Research: Qwen comparison validates its selected `LocalEditorSettings`; forward that block's required `reference_manifest_required`. Fixture allocation has three direct callers (conftest, registry fixture helper and cleanup tests); remove the shared `.tmp/tests` path in allocation and cleanup together, preserving no-follow/inode ownership. Run-flow real invocation already forwards `VAST_PROFILE_OUT`; its display must match. Effect consumers are `ReviewedCorrectionComposer.compose` and `GenerationStoreLimits.__post_init__`. Removed WP8 keys must lose obsolete rows, never gain exemptions. Source-resample already has a runtime effect on C3/C4; no redundant mapping.

Integration-only nodes will be listed explicitly because the source schema/required signature changes are not in this checkout. Existing broad-run and cleanup limitations above remain historical; this round runs only its delta and named required suites, never the463-file broad selection.

### Step16 — Implement the four requested dependencies and direct callers

Added the two real C3/C4 consumer rows, removed obsolete WP8 exemptions, forwarded the explicit reference policy, replaced shared fixture storage with validated task basetemp, migrated its three direct callers and corrected Vast's dry-run base-profile display. No new exemption or source/profile change.
Added CPU contract, negative scanner, fixture configuration and shell-display regressions. Real comparison/profile integration remains deferred to the exact nodes below; labelled doubles are not GPU or provider evidence.

### Round4 Research evidence

| Question | Primary evidence inspected | Result |
|---|---|---|
| Where are new fields consumed? | `git show cd343b60:src/image_correction/correction_composition.py`, `generation_jobs.py`, `config.py` | Diagnostic support is read in `ReviewedCorrectionComposer.compose`; resume bound is read in `GenerationStoreLimits.__post_init__`. C3/C4 schema owns validation, profiles and overrides. |
| What comparison input should be forwarded? | C3/C4 local-editor settings and capability-factory signature; this checkout's comparison settings loader | Forward required `local.reference_manifest_required`, strict boolean, without a default; selected local settings already pass profile validation. No new script config format. |
| Can pytest provide the task root before import-time registry allocation? | Installed pytest9.1.1 (`_pytest/_version.py:21`), canonical `.venv/Lib/site-packages/_pytest/tmpdir.py`: `pytest_configure`, `TempPathFactory.from_config`, `getbasetemp`; lifecycle regression | Pytest configures `_tmp_path_factory` before session start. Validate explicit basetemp before its factory can create/clear a path; bind context before collection and per test; reset on teardown. Private attribute dependency is covered by the real child-pytest test. |
| Is the old qualification mapping a real read? | `external_openai_services.py:169`; `qualification_settings.py:98-102` | Keyword label alone is not a read. Map the loaded `qualification_from_runtime` call, which reads and validates the entire qualification record; do not restore keyword credit. |
| Does dry-run match execution? | `scripts/vast/run_flow.sh:94-101`; isolated Bash block with a labelled `flow_profile` double | Both paths forward the same selected `VAST_PROFILE_OUT`, including spaces. No server or deployment launched. |

### Round4 sibling sweep and dispositions

| Site | Disposition |
|---|---|
| `tests/support/config_effect_allowlist.py`: diagnostic-support and resume-bound rows | Required real consumers added; no exemption. Two obsolete WP8 rows removed. |
| `tests/support/config_effect_scan.py:1436` | Loaded field/parameter/accessor arguments qualify; store-only identifiers, keyword labels and inert field-name strings refuse. Existing reviewed accessor strings and dynamic field tables remain supported. |
| `tests/support/config_effect_allowlist.py:700-728,854`; `managed_service_server.py:403` (C3/C4, read only) | Qualification sibling changed from keyword token to actual loaded accessor function. Preserve real accessor f-string suffix consumption for the existing hash mapping; inert strings/f-strings do not qualify. |
| `scripts/qwen21_condition_size_compare.py:111,229` | Sole script capability-factory caller migrated through strict helper. Other source callers belong to C3/C4 and are untouched. |
| `tests/fixture_cleanup.py:54,70,80,223` | Required explicit root, no source location fallback; missing/disjoint/relative/outside/traversal/secret/reparse paths refuse. Existing inode ownership and exclusive creation retained. Context `None` denotes missing configuration, not a material default. |
| `tests/conftest.py:81,457,499`; `tests/registry_authority_fixtures.py:198`; cleanup-test `_owned` helper | All direct owned allocator callers pass configured root. Cleanup-test `.tmp/tests` occurrences are explicit synthetic overrides testing storage protection; production never selects that value. |
| `scripts/vast/run_flow.sh:97,101` | Only arm display/dispatch pair; base argument now identical. Existing required profile input is unchanged. |

### Round4 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Comparison reference-manifest policy | Existing selected local-editor `reference_manifest_required` from C3/C4 | Required `StrictBool` in C3/C4; owned helper refuses non-bool/missing before capability factory | Existing C3/C4 profiles, not edited here; `scripts/C56_INPUTS.md` records integration dependency | `test_manifest_policy_is_forwarded_without_a_default` covers both booleans; `test_invalid_manifest_policy_refuses_before_capabilities`; actual call-expression regression uses a required-keyword double. Full validated-profile comparison: verify at integration. | configurable |
| Shared fixture storage | Required keyword `fixture_root`; pytest explicit task `--basetemp`, no fallback | Absolute, no parent traversal, project-contained, no secrets or redirected ancestors; exclusive allocation and inode-bound cleanup. Missing context refuses. | Foreground command JSON in round4 evidence supplies absolute task roots; input docs updated | `test_fixture_root_is_required_and_nondefault`, `test_invalid_fixture_root_refuses_before_creation`, `test_fixture_context_without_a_root_refuses`, `test_generated_fixture_roots_preserve_configured_containment`, root-intersection test and existing no-follow/property/lifecycle cases | configurable path; `None` missing-state marker protocol-bound; `..` and `.secrets` path prohibitions safety-bound; unchanged Win32 flags protocol-bound |
| Vast arm base profile | Existing explicit `VAST_PROFILE_OUT` | Existing required input unchanged; display now mirrors execution | Existing run instructions; no profile edit | `test_displayed_base_profile_matches_the_real_shell_forward` uses a selected path containing spaces; upstream missing-input checks unchanged, not rerun | configurable; argument names protocol-bound |
| Diagnostic support, resume bound and source resample | C3/C4 profile fields, not owned here | Mappings point at real consumers; store/keyword/string decoys do not earn scanner read credit | C3/C4 cd343b60 profiles; no duplicate config | Owned mapping/scanner regressions; real schema gate nodes below verify at integration. C3/C4 owns per-field validation/override tests | configurable; AST names and field identifiers protocol-bound |
| Capability call positional `0`, `False`; synthetic test inputs | Existing source-only diagnostic contract; unchanged from original factory call | These arguments mean zero reference inputs and reference support disabled, matching this diagnostic's source-only request; they do not decide manifest policy. Verified against `_base_capabilities` signature and this script's `qwen21_request` call. | Source-only diagnostic described in script docstring; no reference-input option | Labelled factory forwarding and lifecycle doubles | zero reference arity and disabled reference capability protocol-bound; synthetic fixtures test-only |

No model/provider/device/geometry/threshold/budget/timeout/retry/pass-policy choice was added. No profile changed, so the configs-profile sweep is `not_run`, not applicable to this delta. Mapping rows and machine field identifiers never read human-language meaning.

### Round4 Cross-owner migrations and verify at integration

The configurable fixture root exposes helpers that inferred a project root from the old fixed directory depth. Do not reproduce that shape or restore a fallback. Owners should pass the actual `project_root` fixture/explicit project argument and construct paths in its approved storage. No cross-owner test was edited.

| Owner | File:line | Required migration / evidence |
|---|---|---|
| C3/C4 | `tests/unit/test_correction_runtime.py:168,275` | Replace `project_tmp.parents[2]`; required JSON-depth test reproduced ledger refusal at line275. |
| C3/C4 | `tests/unit/test_artifact_publish_race.py:46`; `test_candidate_coordinator.py:74`; `test_correction_deliverable.py:487` | Same old-depth root inference found by sibling sweep; reasoned, not executed this round. |
| C3/C4 | `tests/unit/test_correction_jobs.py:43,228,684`; `test_gemini_call_ledger.py:1004,1020`; `test_reviewed_authorizations.py:415` | Same root-depth assumption; reasoned, no edit. |
| A2 | `tests/unit/test_requirement_planner.py:599` | Same root-depth assumption; pass actual project root, no edit. |
| C3/C4 | `tests/unit/test_json_depth.py:614` | Same root-depth assumption in runtime-wrapper test; no edit. Exact required-depth failing node below uses the shared correction-runtime helper. |

The initial sibling-search output was truncated after the authorization match; a follow-up formatting command was denied by the pre-tool command guard (computed command name could not be classified). It was not retried/reworded. The additional-match inventory is therefore incomplete; PM must finish that inventory. An unscoped `git diff --check` also emitted `.secrets/README.md: Permission denied`; no contents were returned and the command was not retried. Earlier scoped diff checks passed on their then-current bytes; final acceptance must not infer a current global diff check.

**Verify at integration (exact node IDs):**

- `tests/unit/test_config_key_effect.py::test_every_key_is_effective_or_explained`
- `tests/unit/test_config_key_effect.py::test_every_single_value_literal_is_pinned_for_a_reason`
- `tests/unit/test_config_key_effect.py::test_consumer_mappings_are_needed_and_real`
- `tests/unit/test_qwen_condition_size.py::test_atk_proto_05_comparison_script_aborts_arm_b_if_arm_a_teardown_fails`
- `tests/unit/test_qwen_condition_size.py::test_atk_conc_03_comparison_script_runs_separate_subprocesses`
- `tests/unit/test_json_depth.py::test_request_limit_leaves_room_for_measured_wrapping`

The first three currently fail because this checkout retains the removed WP8 keys and lacks the two new schema fields. The qualification sibling has been corrected separately; it is not an integration excuse. The last node fails because the cross-owner helper infers the old fixture directory depth. Qwen end-to-end CPU doubles need the actual merged schema/factory signature and are `not_run` before integration. PM owns these follow-ups.

### Step17 — Verify focused deltas and preserve causal evidence

Final owned delta108 passed/7 Windows symlink skips; required hash/depth/digest selection709 passed/2 platform skips/one cross-owner helper failure. The key-effect run retains the three named integration failures; its final consumer-only check reports only the two absent C3/C4 schema keys. No gate relaxed.
Final HEAD replay has nine causal failures, plus three changed-line mutants killed. Ruff lint passed; formatter exact output `20 files already formatted`. Commands, logs and hashes retained under `.tmp/c56-reports/round4/`; historical continuation evidence is separate.

### Round4 checks, red proofs and mutants

All pytest commands use the canonical absolute test-slot wrapper, explicit worktree `src`, task-local basetemp/TEMP/TMP/Hypothesis storage, faulthandler and at most two workers. Exact argv, working directory, recorded PID and exit status are in each adjacent JSON. The runner and selected source hashes accompany the reports. Source origin is checked by the first selected node. No profile edit, live inference, network or provider call.

| Check / report under `.tmp/c56-reports/round4/` | Actual result and interpretation |
|---|---|
| `unit-final.log/json`: new round4 tests, scanner unit tests, fixture cleanup tests, origin | `108 passed,7 skipped in63.04s`; skips lack Windows symlink privilege. Includes real nested pytest lifecycle and standalone registry-atexit checks. A nested child briefly waits for a limiter slot; no hang was hidden or retried. |
| `root-property.log/json`: new containment/context-restoration property and origin | `2 passed in3.88s`; property executes25 derandomized generated nested/traversal roots. Added after the108-pass selection; only this new node and origin ran, with no redundant replay of unchanged tests. |
| `required.log/json`: evidence hash scopes, JSON depth, Gemini/curator/requirement/runtime/WeeLLM pins, knowledge digest, origin | `1 failed,709 passed,2 skipped,2 warnings in232.10s`; sole failure is the exact JSON-depth node and C3/C4 helper root assumption listed above. Skips: POSIX mode bits and unavailable symbolic links; warnings: installed Starlette/AnyIO deprecation. No green aggregate claimed. |
| `gate3.log/json`: full key-effect gate and early mapping/load deltas | `3 failed,28 passed in39.41s`; exactly two obsolete WP8 schema pins and two new absent keys. No keyword-only qualification error remains. |
| `gate-final.log/json`: stricter inert-string scanner delta | `3 failed,30 passed in40.93s`; additionally identified the genuine f-string hash accessor case. This was fixed by recognizing a literal suffix only within a call argument, without restoring inert-string credit. |
| `mapping-final.log/json`: final consumer gate plus origin | `1 failed,1 passed in38.85s`; only the two absent C3/C4 keys remain. No residual qualification/hash consumer errors. Other two schema-dependent gate failures are unchanged, not redundantly rerun. |
| `red-final.log/json`: 737670bd copies of the four old script/scanner/map files in the owned scratch tree | `9 failed,1 passed in3.82s`: missing required manifest keyword (one), store/keyword/inert-string/f-string false credit (six), missing real mapping/obsolete exemptions (one), mismatched dry-run argv (one). All are causal assertions, not collection/setup errors. Final108-pass delta includes these cases on fixed bytes. |
| `mutant-policy.log/json` | Killed: `1 failed,2 passed in4.63s`; pinning policy to false ignores configured true. |
| `mutant-fixture.log/json` | Killed: `1 failed,1 passed in3.73s`; restoring the old project `.tmp/tests` selection ignores the nondefault fixture root. This also gives the causal old-storage regression proof; the full old fixture module cannot be replayed with new root-context imports. |
| `mutant-read.log/json` (final scanner bytes) | Killed: `6 failed,1 passed in3.60s`; restoring broad token acceptance falsely credits all six non-read decoys. The initial mutation runner stopped before this mutant due to a nonunique edit anchor; that is an invalid experiment, not a kill. It was corrected to a unique source comment and run only for this changed target. |
| Initial failing deltas retained | `unit`:2 failed/98 passed/7 skipped (missing child basetemp parent; import before root context), both fixed; `unit2`:100 passed/7 skipped before additional negative cases. `gate`:3 failed/22 passed; `gate2`:3 failed/22 passed while qualification keyword mapping was still stale. Historical failed experiments remain visible. |
| `ruff-lint.log` | Exact output: `All checks passed!` |
| `ruff-format.log` | Exact output: `20 files already formatted` |

`not_run`: full suite/broad importer replay (forbidden; previous463-file run remains incomplete), remaining cross-owner fixture-depth migrations and their subject suites (ownership; inventory truncation/denied follow-up noted above), real C3/C4 profile comparison nodes (schema/factory not merged), unchanged configs sweep (no profile changes), source-wide mypy repeat (no source change; previous result historical), unchanged historical mutants/checks (no redundant verification), live GPU/provider/network and Linux qualification (not authorized/environment unavailable). Independent scanner inventory approval remains a separate uncompleted review, never self-approved.

Self-review covered required-input forwarding, refusal before side effects, no-follow ownership, child cleanup, strict consumer evidence, shell quoting, schema merge dependencies and scope. All round4 foreground command records have exit statuses; no owned running test/server remains. No scratch cleanup was retried: PM's explicit instruction leaves prior policy-blocked trees for PM deletion. The old timed-out run's descendants remain PM-verifiable only, as recorded above.

### Step18 — Complete the new validation property's evidence

Added a generated-root regression for exact configured containment, traversal refusal and context restoration;25 generated examples passed (2 focused nodes including origin). Existing cleanup properties remain intact and successful.
Repeated Ruff only for the newly added test bytes: lint `All checks passed!`; formatter `20 files already formatted`. Refreshed round4 source/evidence manifests after the final test addition; no runtime/test changes after retention.

## Handoff — Round4

- **Current status:** Four owned dependency changes implemented and delta verified. Candidate remains partial until the named C3/C4 schema/caller integration and independent inventory review; no acceptance claim.
- **What was already done:** Real consumer mappings and scanner read checks, required manifest-policy forwarding, task-root fixture allocation/caller migration, matching Vast dry-run argv, input docs, audit and regression evidence. Owned delta108 passed/7 skipped plus new property/origin2 passed; required selection709 passed with one cross-owner failure; nine causal HEAD failures and three mutants killed.
- **What the next agent must do:** PM merges C3/C4, routes the root-depth helper migrations to C3/C4 and A2, completes the truncated sibling inventory, and runs the exact integration nodes above. Preserve stale-evidence/schema refusals. PM handles commits, parked C7 tooling, inventory approval and policy-blocked scratch/old-orphan cleanup.
- **What must not be repeated:** No broad/full rerun, cross-owner edits, compatibility defaults, exemptions, fixture-depth emulation, self-approved inventory, denied-action retries, or old unchanged mutant replays. Do not quote historical734-pass/76-file checks as this round's results.

## Decision635 — Remove collector licensing and attribution (authorized removal)

User decision635 withdraws the earlier PM collector-licensing authority. No new Step0 is required by the brief. Baseline23082cf2 is clean in owned roots. Runtime changes below remove this requirement rather than replacing it with a heuristic. Admins own source licensing; other content policy remains configured-model-only. Keep download/original/source identity URLs for retrieval integrity, not credit presentation.

### Configuration impact and research before code

| Area | Planned impact / evidence already inspected |
|---|---|
| Collector/model | Remove legal output/evidence fields, commercial/derivative/attribution/share-alike/jurisdiction config and licence admission/cache checks. Preserve required provider/model/budget/transport/policy inputs, exact NFC evidence and fail-closed content assessment. Explicit upstream legal wire fields are excluded from policy evidence, not interpreted. |
| Evaluation profile | Collector and knowledge-export `accepted_licenses` are script-schema fields; remove both from `configs/evaluation/r3-e2e-collector.example.yaml`, the sole declaring committed evaluation profile. Strict extra-key refusal must reject obsolete profiles clearly. No C3/C4 src-schema key is changed. |
| Downstream owned scripts | Label page removes credit fields/rendering/gate. Knowledge export stops deriving legal duties or licence allowlisting from collector metadata; `RightsPolicy` permits absent optional legal metadata (`src/image_correction/references.py:262-273`, inspected). Preserve structured action permissions, real import validation, review/identity binding and export hash checks. |
| Tests/callers | Inventory1749 matching sites across assigned search roots (not1749 violations);42 caller files indexed before edits under `.tmp/c56/d635/`. Inspect direct importers, migrate owned fixtures/assertions and record non-owned dependencies. No removal of unrelated model-artifact licensing or planner-provider attribution. |
| Documents | Owned script docs updated; `tasks/REQUIREMENTS.md:313` R-238 records the older conditional attribution rule, not an earlier global removal. Collector requirements R-114/R-185/R-204/R-207..209/R-230 are stale under635; list them For PM, no PM-owned edits. Recall built242 files; attribution query returned the older rule and documentation, no verified earlier drop decision. |

Research uses project source, installed strict Pydantic behavior already exercised by these models and the existing labelled CPU transport doubles. No external API behavior changes, library installation or network research. Full before-site and caller inventories are retained; every final site receives a scope/disposition.

### Step19 — Trace the removed authority and its consumers

Read the collector, model session, profile validators, manifest/cache paths, label presentation, knowledge exporter and their fixture contracts. Confirmed downstream export can omit legal metadata without a src-schema edit; download identity and quality review remain independent gates.
Implement policy-only evidence/output, remove obsolete settings and presentation, then run importer/profile/required suites and3–5 scratch mutants. Record removed fields, per-key audit and any integration failures without restoring defaults or relaxing gates.

### Step20 — Remove legal authority across the owned pipeline

Removed the legal model schema/config/identity parser, collector manifest and cache gates, source-credit page URL, label credit presentation and export licence/duty derivation. Kept configured content assessment with exact NFC quotes, full non-legal evidence, official-origin/rendition/pixel/hash checks, quarantine/review and action-permission bindings. Official Openverse `meta_data` legal members are removed as a sibling of top-level members; unknown content evidence remains intact.
Replaced obsolete legal tests with policy-only and obsolete-profile-key refusals; retained the removed-test index. Initial focused run135 passed/5 stale-test failures, then importer run1865 passed/17 stale assertions/callers failed; all owned failures were corrected and are queued for focused follow-up. New profile sweep, named required suites and scratch baseline replay are running/waiting through the limiter. No green aggregate yet; no failure hidden by a waiver.

### Removed fields and compatibility boundary

- Model output and evidence: `license_id`, `license_url`, `jurisdiction`, `attribution_duty`, `share_alike`, `commercial_use`, `derivative_use`. Only `policy_allowed` and its exact NFC evidence remain; the response task is `reference_content_policy`.
- Config: `collector.accepted_licenses`, `knowledge_export.accepted_licenses`, model `jurisdiction_codes`, `require_commercial_use`, `require_derivative_use`, `allow_attribution_duty`, `allow_share_alike`, `permission_evidence_characters`. The last field becomes required general `evidence_context_characters`; no hidden default or compatibility alias.
- Candidate/manifest: `license`, `license_url`, `license_port`, `license_alternatives`, `author_or_attribution`, `source_url`; old raw `license_evidence`/`rights_assessment` become filtered `policy_evidence`/`policy_assessment`. Official Commons legal/credit members and Openverse top-level/`meta_data` legal members are omitted without interpreting their values. All other evidence remains available to the configured model.
- Outputs: metadata-only legal/source-credit columns, rejection-report raw `rights`, label-page legal/credit fields and presentation, export-report `licenses`, and JSONL `license_id`/`rights_holder`/`attribution_duties`. Technical original/download URLs, hashes, review records, action permissions and publisher identity binding remain.
- Removed implementations: deed/identifier grammar and validation, licence allowlisting, duty/ShareAlike derivation, and fresh/cache licence identity comparison. The old module filename, `RightsModelConfig`/`RightsSession` names and `--rights-model-config` flag remain stable entry-point identifiers, carrying only content policy.

Obsolete config keys refuse with structured `extra_forbidden` and their field location; they are never ignored. Old legal manifest shapes also refuse strict parsing rather than receiving fabricated policy provenance or restamped approval. A fresh content assessment/review binds the new shape; this is an evidence migration, not a licensing review. No real stored data or credentials were read/migrated.

### Decision635 Research evidence

| Question | Primary source / observed evidence | Conclusion |
|---|---|---|
| Earlier source-credit decision? | Required index/requirements/docs search; recall build242 files and attribution search; `tasks/REQUIREMENTS.md:313` R-238/decision240 | Verified older conditional generated-result attribution, not an earlier global removal. No earlier drop decision is claimed.635 is the controlling new instruction for this collector. |
| Can export omit legal metadata? | `src/image_correction/references.py:262-273`; existing `KnowledgeRecord`/payload hash and real import-validator path; importer tests | Core legal fields are optional. Omit them from JSONL while keeping structured action permissions, canonical payload validation and hash-bound review. No source-schema edit required. |
| How do obsolete inputs refuse? | `tool_config.StrictModel`, installed Pydantic2.13 error codes and nested `model_dump(exclude=...)`; focused tests | `extra="forbid"` identifies the removed key with `extra_forbidden`; nested serialization omission remains accepted by the actual knowledge import validator. No message-prose classifier. |
| What source fields must be removed? | Official API wire examples and `docs/note/r3-e2e-acquisition-and-generation.md:44-48` (historical source citations) | Openverse legal data can occur in `meta_data`, not only at top level. Delete exact registered wire members at both locations, retaining other content fields; do not match licence prose or metadata-key substrings. |
| Which callers/profiles are affected? | Before-site/caller inventories; AST import scan; committed evaluation profiles | One script-owned YAML and one model JSON example declare removed keys. Raw scan42 caller files; AST scan30 direct importer test files, with one extra whole-file selection (`test_c56_script_configuration.py`) beyond importer/config selections. Source schemas and unrelated model-artifact profiles are untouched. |

### Decision635 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Licence admission list | `collector.accepted_licenses` removed | Strict extra-key refusal; no licence comparison | Removed from sole collector YAML | Non-default override intentionally unsupported after635; `test_obsolete_licence_key_is_refused_with_a_clear_field_error[collector]` verifies field/type, with no-legal-metadata collection regression | removed by635 |
| Export licence list | `knowledge_export.accepted_licenses` removed | Same strict refusal; exporter retains real package validation | Removed from same YAML | Corresponding `[knowledge_export]` refusal; real-validator/action-binding export tests | removed by635 |
| Jurisdiction choices | Model `jurisdiction_codes` removed | Unknown config key refused, no port list | Removed from sole model JSON example | `test_obsolete_model_legal_configuration_refuses[jurisdiction_codes]`; no-licence candidate/schema tests | removed by635 |
| Commercial-use requirement | Model `require_commercial_use` removed | Extra-key refusal, no such output/evidence field | Removed from JSON | Corresponding obsolete-model-key case; schema regression proves no legal output requirement | removed by635 |
| Derivative-use requirement | Model `require_derivative_use` removed | Same | Removed from JSON | Corresponding obsolete-model-key case and policy-only schema regression | removed by635 |
| Attribution duty choice | Model `allow_attribution_duty` removed | Same; no credit requirement or output | Removed from JSON | Corresponding obsolete-model-key case; label/manifest absent-credit regressions | removed by635 |
| ShareAlike choice | Model `allow_share_alike` removed | Same; regex/duty derivation deleted | Removed from JSON | Corresponding obsolete-model-key case; export action/concept binding property | removed by635 |
| Permission-specific context limit | Model `permission_evidence_characters` removed | Obsolete key refused, no alias | Removed from JSON | Corresponding obsolete-model-key case | removed by635 |
| General refusal context size | Required model `evidence_context_characters` | Strict positive integer; no source default/clamp | Sole JSON explicitly8000 | `test_content_context_limit_is_required_and_effective`: override7 changes actual output; missing and0 refuse. Existing report-limit case also covers5 | configurable |
| Content assessment instructions | Required model `policy_instructions`; existing required provider/model/transport/budget/inference fields | Nonblank instructions; existing validation/budget/error paths intact; policy bool and NFC evidence mandatory | JSON now instructs content-only assessment with admin licensing responsibility; network disabled, budget0 retained | Existing non-default request/config tests, false-verdict/unbound-quote/refusal cases and legal-text independence property | configurable; task schema/field identities protocol-bound |
| Publisher identity host map | Required `knowledge_export.publisher_hosts` | Existing nonempty validated host-to-publisher map; original-download identity replaces source-credit page URL | Sole YAML now maps `upload.wikimedia.org` | Existing override and unmapped-host refusal tests; `test_overrides_change_the_exported_records` and publisher-host test | configurable |
| Publisher authority label | Required `knowledge_export.authority_tier` | Existing nonblank string | Sole YAML `community_source`, replacing the inappropriate legal assertion `community_licensed` | Existing `other_tier` override changes the actual record; empty/missing refusal cases | configurable |
| Source/API member removal and legal serialization omission | Internal635 schema boundary, not a selectable legal policy | Exact official wire members omitted; all semantic content decisions remain model fields; unknown APIs/malformed source structure refuse | Source contract and current script docs; no new deployment choice | Schema/request, nested Openverse, no-credit collect/cache, label and real-validator export regressions | protocol-bound member identities; synthetic fixtures test-only |
| Fold-risk probe recorder cap (caller sibling) | Existing required `--max-calls`, now forwarded to `Recorder` on both routes | Existing positive/fixture-coverage validation; paid route also checks the loaded ledger window; no new key or source default | `scripts/C56_INPUTS.md`; existing explicit CLI/profile inputs | Local labelled-double override23 reaches the real recorder; existing missing/invalid/under-sized cap cases pass in the86-node sibling selection. Scratch baseline and cap-removal mutant both fail the exact forwarding assertion | configurable |
| Vast and planner test scenario inputs | Explicit labelled fixture arguments/environment: host/remote profile, fetch count, base profiles, artifact route/bootstrap profile, planner design | Production missing-input refusals unchanged; tests supply their intended scenario, preserving explicit non-default overrides | Existing committed examples; synthetic test fixtures only | Vast delta plus hold follow-up; explicit fetch3 precedence regression; planner design cases and disabled-role preservation in sibling selection | test-only |

Removed keys intentionally have no supported override; restoring an override would reintroduce the withdrawn requirement. Existing operational keys retain their required examples/override/refusal coverage. No model/provider/device/budget/timeout/retry or quality threshold was silently selected, widened or removed.

### Class sweep and For PM

`.tmp/c56/d635/site-dispositions.json` records every before hit with file:line and its removal/retained disposition, plus every after hit on current bytes. The latest scan found1749 before/1463 after syntax matches, not defect counts; final retained inventory supersedes these intermediate counts. Runtime legal matches are exact wire-member deletion, explicit JSONL omission, admin-boundary documentation or stable legacy module identifiers. Test-only upstream legal metadata and negative obsolete-key tests do not interpret prose. Unrelated planner attribution and model-artifact licence acknowledgements remain unchanged.

For PM (not owned; do not rewrite historical evidence or relax its gates):

- `tasks/DECISIONS_INDEX.md`: record635 and withdraw the earlier PM licence-model/review proposal; no earlier global-drop decision was verified by this search.
- `tasks/REQUIREMENTS.md:114,193,252,260-262,305`: align collector requirements R-114/R-185/R-204/R-207..209/R-230. At313, clarify R-238's older conditional generated-result rule against635's collector scope.
- `docs/note/r3-e2e-acquisition-and-generation.md:9-29,44-48`: historical reconciliation/raw-rights gate now superseded. Its header still presents acquisition guidance; PM should distinguish history from current635 behavior and update `docs/note/README.md` accordingly.
- `docs/note/N003-reference-knowledge-architecture.md:204` and other unowned documentation sites in the full disposition report: review source-rights guidance only within the clarified scope; no authority to remove unrelated model-artifact or administrator-store contracts here.
- `scripts/retrieval_eval/vl_embed_eval.py:138-186` retained: a separate knowledge-store benchmark consumes the configured rights-class contract. It is not collector admission or a collector report. If635 should also remove that independent benchmark policy or core generated-result provenance, route its scope/source dependencies explicitly; no change inferred here.
- Earlier C3/C4 schema/fixture-depth and A1/A2/C7/inventory dependencies remain as recorded above. No source/config-schema edit or gate exemption was made to conceal them.

### Step21 — Freeze the implementation and finish targeted evidence

All22 changed Python files pass Ruff lint and format (`All checks passed!`; `22 files already formatted`). Final self-review removed a stale ShareAlike comment after its implementation was deleted; no additional behavior changed. The final extra selection covers the new metadata-structure branches and model-policy/quote paths; focused failure follow-up covers the migrated importer fixtures.
The expressly required configs selection is still running (past92%); named required suites, focused failure follow-up and scratch baseline replay are queued through the shared limiter. Early importer/focused logs describe then-loaded bytes, not a fabricated frozen snapshot. Final extra/mutant command records hash their selected source inputs. Do not restart the old timed-out broad run or repeat this profile selection.

### Step22 — Close causal regressions and changed-line mutants

Final extra selection197 passed; focused follow-up23 passed/one stale raw-metadata assertion failed. Corrected that property to check projected content and preservation of arbitrary unknown text; the exact failed node plus origin then passed (2 passed). No runtime behavior was relaxed. Required suites730 passed/2 skipped/four known integration failures; the profile selection is still finishing.
Baseline23082cf2 scratch replay produced8 causal failures/one origin pass. Four changed-line mutants were killed by assertion failures: quote binding (1 failed/1 passed), false content verdict (1/1), obsolete extra-key acceptance (2/1) and legal-metadata leakage (1/1). Scratch files restored in `finally`; no mutation touched the working source. Ruff initially reported `22 files already formatted`; after the stale comment and final property edits each changed file separately reported `1 file already formatted`, with lint `All checks passed!`.

### Decision635 checks and limits

Results below are overlapping selections, not a unique-test sum. Command JSON records contain the exact absolute wrapper/interpreter, node selection, worktree source path, PID and exit; the retained runner defines the isolated task-local environment. Every pytest/mutant replay ran foreground through the limiter, with at most2 workers. Model/API/image doubles are synthetic CPU evidence, never live inference.

| Report | Actual result / interpretation |
|---|---|
| `focused.log/json` | 5 failed,135 passed in10.32s; stale legal-policy and raw-rights assertions subsequently migrated. |
| `importers.log/json` | 17 failed,1865 passed,1 skipped in132.99s; importer inventory selection. All17 owned failures were addressed, without changing a source schema or relaxing a runtime refusal. |
| `followup.log/json` | 1 failed,23 passed in20.85s; every original importer failure selected, plus rewritten config/report/export-property cases. Sole residual was the raw-metadata property assertion below. |
| `delta.log/json` | 2 passed in7.11s; the exact remaining Unicode/property node plus origin. It now proves arbitrary unknown content survives projection and cannot override a structured false verdict. |
| `extra.log/json` | 197 passed in8.08s; final decision635/model-authority files plus the additional direct-importer script-configuration file. Includes nested Openverse deletion, malformed Commons structure before model call, all removed-key refusals, effective required context size and NFC/policy refusal paths. |
| `required.log/json` | 4 failed,730 passed,2 skipped,2 warnings in227.05s. Exactly the three schema/consumer integration nodes and JSON-depth helper node already listed under Round4. Skips: POSIX mode bits, unavailable Windows symlinks. Warnings: installed Starlette/AnyIO deprecation. |
| `configs.log/json` | 586 failed,26205 passed,97 skipped,7 warnings,294 errors in3626.25s; exact393-file `configs/` reference selection in `configs-selection.json`. It ran once.48 owned failure rows are subsequently covered by the Vast/sibling follow-ups; the832 remaining rows route to source owners. These are rows, not832 independent defects. Full file:line/node/owner/disposition index retained. |
| `red.log/json` | 8 failed,1 passed in5.30s against baseline23082cf2 in scratch. Causal cases: missing legal/credit metadata for both APIs; both obsolete profile sections; legal-free model schema/request; metadata/rejection output; label-page references; exported legal-field omission. No collection/setup failure counted as red proof. |
| `mutant-quote.log/json` | Killed:1 failed/1 passed in4.55s; unbound quote no longer refused. |
| `mutant-policy.log/json` | Killed:1 failed/1 passed in4.25s; false model verdict no longer refused. |
| `mutant-obsolete.log/json` | Killed:2 failed/1 passed in4.00s; removed profile keys silently accepted. |
| `mutant-metadata.log/json` | Killed:1 failed/1 passed in4.05s; upstream legal members leak into the content-model request. |
| `vast.log/json`, `hold.log/json` | Initial39 profile-selection failures replayed with origin:35 passed/5 hold-profile failures. Explicit remote fixture input then fixes those5:6 passed in10.99s. |
| `siblings.log/json` | 86 passed in9.63s across the probe, derived-profile and planner-design files, including non-default cap23 and disabled-role preservation. |
| `fetch-red.log/json` | Self-review regression:1 failed/1 passed in4.93s; the first helper edit appended fixture cap0 after explicit cap3. Corrected argument order rather than weakening the test. |
| `vast-final.log/json` | 125 passed,2 skipped in137.90s; both complete owned Vast files after caller/override changes. Only Linux `setsid` process-group cases skip on Windows. |
| Ruff | Lint `All checks passed!`; formatter exact initial output `22 files already formatted`; each final changed-file delta `1 file already formatted`. |

Final extra/mutant/delta commands record their selected input hashes. Earlier importer/config runs started before the final fixture migrations: retain their actual errors and qualify them as then-loaded bytes, not a retrospective frozen-manifest certificate. Focused follow-ups cover those changed bytes. The model-only/strict-error regressions replace the obsolete legal gates; the removed-test index is retained.

`not_run`: full suite and the old463-file broad run (forbidden; earlier run stopped at turn limit); another configs sweep (no redundant broad replay); actual C3/C4 merged-schema checks (branch absent, exact integration nodes already listed); unrelated src/myPy and unchanged old mutants (outside delta); Linux/GPU/provider/live network (unavailable or prohibited). No real assets, secrets or stored approvals were read or migrated. A `clock.sleep` call was rejected by the tool-role hook; it was not retried. Existing cleanup/CIM denials likewise were not retried.

### Step23 — Resolve owned failures from the required profile selection

The393-file selection completed with880 failure/error rows. Owned test callers omitted the already-required Vast host/remote/fetch/base inputs and planner design; the probe itself omitted the recorder's required cap. Supplied explicit scenario inputs, forwarded the validated cap, and corrected the test that expected disabled ledger roles to receive a paid allowance. Source refusals and disabled-role zeros remain intact.
Vast failure delta35 passed/5 hold-input failures; those five then passed with origin (6 passed). Three probe/profile/planner files86 passed. Self-review caught a fixture argument-order error that overrode an explicit fetch cap3 with0; its regression failed before correction (1 failed/1 passed). Both full owned Vast files are receiving a final focused check because their common test callers changed; no profile/broad replay. No cross-owner test was edited.

### Additional causal evidence and cross-owner migrations

`red-probe-final`: baseline23082cf2 lacks the required recorder keyword,1 failed/1 passed in3.96s. `mutant-probe-cap-final`: replacing the configured cap withNone is killed,1 failed/1 passed in4.00s. This is the fifth valid changed-line mutant, not a replay of the first four. Initial `red-probe` and `mutant-probe-cap` each had a fixture setup error: nested scratch has no Git index at its own root, so the tracked-file copier copied nothing. Those invalid experiments are retained and never counted as causal proof or kills. Final scratch checks use an explicitly labelled, frozen Git-file-inventory double from the original checkout; no `.git` write or production fallback was introduced.

The full `configs-failure-index.json` records880 original rows with current AST file:line, exact node, owner and disposition; original execution line numbers/tracebacks remain in `configs.log`.48 C56 rows are fixed in focused follow-ups. Remaining832 rows are routed by source subject (A1/A2/C3/C4); PM should confirm mixed-subject routing while deduplicating root causes. Source ownership, not a failed test count, determines who edits.

| Owner / class | Concrete sites and required action |
|---|---|
| C3/C4 fixture-root migration | `tests/unit/test_correction_runtime.py:168,275`; source-ledger containment refusal propagates into correction/Gemini-reference/review/JSON-depth tests. Pass the actual root; do not restore the old directory shape. |
| C3/C4 Qwen contract integration | `tests/unit/test_qwen_condition_size.py:269,667` and remaining exact23 nodes in the index; qualification doubles and comparison factory inputs must follow the merged source contract. The file's subject is the owned Qwen module; no C56 edit. |
| C3/C4 source-approval driver callers | `tests/unit/test_r3_vast_job_sets.py:866`: the test subject is `edit_source_approval`; its driver parser helper lacks required `--gpu-probe-timeout-seconds`. Add an explicit test value in that owner's file. |
| A2 planner/counter migrations | Existing `test_planner_required_fit.py` / `test_planner_wf_fix.py` callers still omit the explicit plan argument; count/support/observation rows are indexed under A2. Preserve structured helper fields and the required input contracts. |
| A1 semantic/retrieval migrations | Indexed automatic-reference/retrieval/merged-escalation subject tests and earlier shared-helper list; route source contract fixes to A1 without restoring prose oracles. |
| A1 / A2 shared-fixture collection | `tests/unit/test_model_text_plan.py:12`, `test_r3_a3_merge.py:19` import A1 `test_auto_reference_synthesis.py:110`; A2 `test_missing_object_placement.py:204,239` omits explicit negation evidence required by `tests/support/generation_polarity.py:82`. A1/A2 migrate that fixture once; four indexed collection rows include both workers, not four defects. |
| C3/C4 schema/profile/digest integration | Remaining source-subject settings, profile and resolved-digest rows; merge actual C3/C4 schema/profile changes first, then verify exact affected nodes. No exemption, default or digest restamp made here. |

All prior For PM documentation/C7/independent-inventory items remain open. The required selection's832 remaining rows are not evidence that635 needs a legal gate restored.

### Step24 — Freeze the handoff and retain evidence

Final owned Vast selection125 passed/2 Windows skips; probe/profile/planner86 passed; final collector/model/script-configuration197 passed, with prior owned failure follow-ups23 passed plus the corrected property/origin2 passed. These overlap; no summed unique-test claim. Nine causal baseline failures across the two scratch replays, five valid mutants killed, and the fixture-precedence red proof are retained alongside every initial failure/invalid experiment.
Ruff covers28 changed Python files in the initial22-file check and six-file sibling delta. Exact format outputs: `22 files already formatted`, `6 files already formatted`, and `1 file already formatted` for subsequent comment/property/helper deltas. The last helper-test line initially reported `1 file would be reformatted, 1 file already formatted`; it was wrapped and its final lint/format checks passed. This final change is formatting only. All current command records have exits; no owned service or foreground test remains running.

Self-review covered removed authority/schema/config/output fields, strict obsolete-key refusal, full non-legal evidence, NFC quote binding, false/unavailable-model refusal, cache/review/hash/action bindings, validated cap propagation, fixture override precedence, caller ownership, lifecycle and truthful test evidence. Read-only Git status shows32 modified tracked files plus the new635 regression file (33 intended files including this report); HEAD remains23082cf2. No Git writes or `src/`/C7 edits.

Small reports, exact argv/PID/exits, final source/evidence hashes, the full site-disposition archive and per-row failure index are retained under `.tmp/c56-reports/d635/`. PM owns deletion of policy-blocked `.tmp/c56` and `.tmp/c56-step0-recall` and verification of old timed-out descendants; no cleanup/CIM denial was retried. No real credential, private asset or approval data was accessed. All model/provider evidence is labelled doubles; no paid/GPU/external network work.

## Handoff — Decision635

- **Current status:** Collector licence/source-credit removal implemented and owned deltas green. R-261 and the wider C56 audit remain open for the concrete source-owner integration, documentation and inventory items; no overall gate acceptance claimed.
- **What was already done:** Removed legal request/config/manifest/cache/label/export fields and gates; retained model-only content authority and NFC binding; strict old-key refusal; owned caller/cap siblings,28-file Ruff coverage, regression properties, nine causal baseline failures and five killed mutants. Final checks197 passed,86 passed,125 passed/2 skipped, with smaller failure follow-ups recorded separately.
- **What the next agent must do:** PM reviews/commits, updates the named unowned635 docs, integrates C3/C4 and routes/deduplicates the832 remaining profile-selection rows plus four named required-suite failures by their source owners. Confirm mixed-subject routing in the full index; complete independent inventory/C7 work and exact integration nodes. PM handles policy-blocked scratch and old orphan verification.
- **What must not be repeated:** Do not restore licence/review/credit gates, prose classifiers, compatibility defaults, gate exemptions, disabled paid roles or the old fixture directory shape. No broad/full/config replay of unchanged inputs, old unchanged mutant replay, cross-owner edit, Git write, real provider call or denied cleanup/tool action retry.

## Integration continuation — r3-int-c56 (R-261)

Step INT1 — PM explicitly waived a new Step0 for integration fixes. Read the approved scope, current routing, INT-C34-01/03/06/09 leads, template, skills and platform/lesson digests. Current branch is `r3-int-c56`; no owned changes at entry. A protected-name deletion appeared in read-only status and is not inspected or touched.
Step INT1 evidence — recall indexed251 records; queries `C56 structured fixtures integration count_qualification_doubles` and `generation_polarity` returned no hits. Historical groups are leads only. First run the five C56 files and the previous four required nodes on integrated bytes, then resolve shared-helper causes before script callers. No full suite/union, pin regeneration, compatibility arguments, semantic tables or quote defaults.

### Integration configuration impact (before runtime edits)

Shared fixture/support migrations are test-only: use explicit model fields, stable IDs, configured language tags/quote budgets and caller-supplied polarity evidence. No production model/provider/route/cap/timeout/profile choice may be introduced by a helper. Fixture errors must remain refusals. Any script-source fix will preserve and consume the already validated settings and receive its own researched audit row before editing. Source ownership remains A1/A2/C34; script-only settings are C56. No profile change is planned.

### Integration research required / finish checks

Trace every failing helper's current constructor/schema and all caller shapes in the routed files; inspect exact evidence/stamp boundaries, SQLite handle ownership and diagnostic model settings. Separate missing explicit fixture/caller input from a source defect. Finish with root-cause table, owned deltas and all importing tests, named hash/depth/config/digest sets, one final scoped Ruff/mypy pass, source-only mutants when needed, and an exact cross-owner/pin/not_run index. Retain commands and small reports under `.tmp/c56-int/`; old policy-blocked scratch is not retried.

### Integration research evidence / refined configuration impact

| Question | Primary project source inspected | Conclusion |
|---|---|---|
| Count fixture authority | `count_qualification_doubles.py:67-136`, `field_readings.py:129-180`, `count_reading_carrier.py:152-177` | Remove prose-keyed registry and required-ID lookup shortcuts; require explicit language tags and model readings by requirement ID. Preserve missing/invalid refusal and real carrier validation/digests. Request-ID maps also replace prose-keyed fault/status decisions. Test-only data, no production setting/profile change. |
| Current planner contract | `requirement_ledger.py:1457`, current planner/render signatures; `.tmp/c56-int/caller-sites.json` | Atomicity/coverage come from model fields and structured ledger status/diagnostics. Retired atomic-unit/word-coverage settings must leave owned script calls/reports and scorers; no replacement length threshold or new profile default. Unowned VLM-diagnostic wrappers still forwarding those arguments are source dependencies. |
| Quoted fixture evidence | `generation_polarity.py:66-91,163-184`, `model_ledger_fixtures.py:42-50` | Existing missing-negation/segment-map/unknown-kind refusals are correct; migrate explicit caller declarations in the owning cluster, without aliases, callbacks or quote defaults. |
| SQLite teardown | `conftest.py:451-487`, `gemini_call_ledger.py:180-193,374-409`, `sqlite_driver.py:203-211` | Current source closes failed connections and awaits non-abandonable identity work. Reproduce the two exact contention nodes before changing cleanup; no suppression or old-path cleanup retry. |

Step INT2 — corrected an invalid origin-test selection: the historical origin file imports the now-retired scorer parser. Both initial commands stopped at collection (one error each), so their owner/required sets were not executed. Added an independent origin node and reran the exact selections: owner41 failed/369 passed; prior four nodes plus origin5 passed. The collected owner failures are current evidence; the historical groups are not.
Step INT2 evidence — four new carrier regressions fail before its rewrite (4 failed/1 origin passed). Required stable-ID/tag/reading parameters now replace the registry; explicit empty maps remain empty. No callable or claim-text fallback decides verifier status/fault injection. Initial per-file results and source manifests are retained under `.tmp/c56-int/`.

### Cross-owner migrations — integration API notice

`fixture_carrier_fields(plan, tags, *, readings)` and `with_english_carrier(evidence, plan, tags, *, readings)` / `with_english_request(request, tags, *, readings)` now require `Mapping[requirement_id, CountReading]`; legacy `extra`/prose tables are removed, not aliased. `ScriptedVerifier.lies/fail/status` select by request ID; status is an explicit mapping, never a prompt callback. Full sites are in `caller-sites.json`.

- A2: `test_claude_count_attestation.py:228`, `test_count_attestation.py:102`, `test_count_reading_edit_path.py:76,109,123`, `test_placement_verification_coordinator.py:199`, `test_relative_count_method.py:1031`, `test_sam_count_attestation.py:163` must pass declared model readings/tags.
- A1: `test_vlm_gaps_1a_coordinator.py:131` needs the same request-carrier migration.
- A1/A2: existing `JudgeDouble`/annotation/fielded-ledger failures require explicit segment/requirement IDs, wire kinds, quote evidence and budgets; no helper acceptance rule is weakened here.

### Integration findings (current, not historical leads)

| Cause / owner | Current input and observed result | Expected / disposition |
|---|---|---|
| A1 stale diagnostic wrapper | `src/image_correction/vlm_diagnostic.py:1916,1924` still requires/forwards `max_atomic_excerpt_units`; core ledger binder no longer accepts it. Owned WP9 now calls the strict core contract; owner-delta has31 failures at `scripts/wp9_gemini_diagnostic.py:362` requiring the retired argument. | A1 remove retired wrapper parameters/forwarding, also planner-stage `:1578,1620,1629`. No compatibility argument or replacement constant in C56. |
| A1 contention-test lifecycle | Exact `test_vlm_diagnostic.py::test_cancelled_contended_diagnostic_write_leaves_no_late_row[False-stdlib]` and `[False-pysqlite3]`: setup at `:1805-1806` fails in stale renderer kwargs (`vlm_diagnostic.py:1578`) after starting the lock thread but before its `try/finally`. Two teardown WinError32 errors follow. | A1 construct request before starting thread or include setup in the cleanup scope. `tests/conftest.py` correctly refuses locked scratch; no suppression or retry. Exact paths/traces retained in `shared-repro-events.json`. |
| A2 explicit carrier input | `test_count_attestation.py:102`, typed-match `[False]`, omits required tags/readings and fails before attestation. | Migrate caller using declared model fields. Shared helper must not infer readings/nouns from prose or expected labels. |
| A2 noun transport lead | `src/image_correction/count_qualification.py:446,449` constructs reading from expected labels without noun; historical `_total` failure at shared helper `:239`. | Source-inspected lead only: current reproduction stops earlier at missing explicit carrier input. Preserve `_total` assertion and require bound model noun; no gold-derived noun added. |

Step INT3 — removed retired word-unit settings from owned planner/WP13/WP9/LMF/fold/token-counter calls, reports and scorer. Count carrier and generation-ledger doubles require explicit model records, language tags and quote budgets; no prose registry/boolean field shortcut remains.
Step INT3 evidence — owner-delta375 passed/36 failed:31 A1 wrapper failures above and five stale local `_record` doubles. The latter signature was migrated, with focused replay pending. Prior four required failures are all green on the integrated head (five passed including origin).

### Ownership correction / additional cross-owner evidence

`generation_acceptance_doubles.py` is a C3/C4 subject helper, unlike the explicitly assigned `count_qualification_doubles.py`. A draft explicit-record migration in that file was removed completely after ownership review; scoped Git diff is empty for it. The generation importer run used that temporary draft: its18 boolean-shortcut failures are evidence of stale callers, not frozen-final-byte evidence. On the untouched integration helper `:265`, the underlying failure is instead the missing required `fielded_ledger` tags/readings/quote budget. C3/C4 must migrate that constructor and its13-file caller class; C56 does not define that module's new API.

C3/C4 additional reproduced defect: `generation_acceptance_doubles.py:98-134,369,468` still interprets number words/digits from prose; `:362` also falls back from wire keys to requirement-label keys. `generation-prose-red` (1 failed/1 origin passed,3.05s) supplies an `r0` count schema whose requirement is `two apples`, with no declared count output; `observation_reply` silently generates a count instead of refusing. The proposed probe lived temporarily in the new C56 regression file and was removed with the unowned draft; its exact schema/command/trace is retained in the integration report. Required fix: declared structured count records and wire-key answer maps, no prose classifier or numeric fallback. Do not restore legal gates to fix the separate C3/C4 `test_r3_prov_238` failures.

Step INT4 — independent importer groups ran once: scripts27 failed/1439 passed/1 Windows skip; generation-helper176 failed/2279 passed (temporary helper bytes qualified above). Required remaining named sets633 passed/2 Windows skips/2 installed-library warnings. All selected config/hash/depth/digest tests are now green with the earlier five-node check; no pin was regenerated.
Step INT4 evidence — sibling scan found zero `excerpt_units` sites and no retired threshold caller in owned scripts. Remaining exact sites are archived in `caller-sites.json`; A1/A2 module/test subjects stay unedited. Local WP13 doubles, resource-config parser fixture and explicit model coverage/atomicity fixtures are receiving focused deltas; script-group residual source-subject/pin rows are routed separately.

### Integration root-cause table

| Cause | Stale fixture/caller or source defect | Owned files / other owner | Tests after |
|---|---|---|---|
| Removed planner word-unit / uncovered-word contracts | Stale script callers and scorer defect (old semantic length rule) | Eight scripts in scoped diff; A1 diagnostic wrappers still stale | Five owner files initially41 failed; after caller fixes375 passed/36 failed, followed by20 passed covering all five local WP13 failures and other local deltas. Remaining31 WP9 nodes require A1. |
| Prose-keyed count carrier and fault/status doubles | Helper defect | `count_qualification_doubles.py`; explicit tags/readings by requirement ID and fault/status by request ID | Four causal red failures before rewrite; six carrier/origin regressions passed, including arbitrary-Unicode prompt property; callback refusal covered in20-pass delta. |
| Missing noun in qualified count transport | Source defect / A2 | `count_qualification.py:446,449`; current helper `_total:231` preserves its assertion | Now reproduced in count-helper:129 events at `_total`, so the earlier reasoned lead is confirmed. Example nodes and full input stack in `count-helper-events.json`. No noun synthesized from labels. |
| Explicit shared-helper contracts absent at callers | Stale fixtures / A1,A2,C34 | Count carrier tags/readings; fielded-ledger budget; segment-ID judge; wire-kind annotation | Count-helper424 failed/1407 passed across22 files (includes current C56 regressions).123 events at `test_count_attestation.py:102`,27 at `test_claude_count_attestation.py:228`,27 at `test_sam_count_attestation.py:163`,22 at `test_relative_count_method.py:1031`,30 fielded-ledger events at `test_placement_verification_coordinator.py:58`; exact remainder in index. No helper fallback restored. |
| Relative-count acceptance fixture lacks model noun | Stale C56 fixture | `test_r3_e2e_edit_driver.py` explicitly declares `cups` in its CountReading | All eight original edit-driver failures passed in owner-delta; no assertion changed. |
| Fold fixture pinned word-coverage rather than model fields | Stale C56 fixture | `test_fold_risks_live_analysis.py` declares `atomic` and `coverage_complete` | All five failing fold nodes pass in20-pass follow-up; incomplete declaration remains untrusted. |
| Required resource-profile argument / positional record index | Stale C56 fixtures | `test_gpu_preflight_entry_points.py`, `test_lmf_plan_field_evidence_execution.py`, `test_c56_script_configuration.py`, WP13 double | Explicit resource-config path and current four-argument record call; focused20 passed. |
| SQLite lock cleanup bypassed by setup failure | A1 test lifecycle defect | `test_vlm_diagnostic.py:1805-1806`, outside `try/finally` after lock thread starts | Two exact contention nodes fail before cleanup on obsolete renderer keyword; two teardown errors. No conftest relaxation. |
| LMF oracle T3 disagreement | Investigation in progress; no threshold change | `lmf1_scoring.py` / oracle projection | Report probe2 passed; T3 uncovered0.84545, messy0.625; T1,T2,T4-T7 true. Exact mismatch probe pending limiter. |

### Integration Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Atomicity/coverage authority | Removed `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction`; current model `atomic`/`coverage_complete` and ledger diagnostics | No length/word substitute. Old scorer key explicitly refused; strict ledger/binder signatures refuse old arguments | No profile/schema changes; integrated A2 schema already removes keys | `test_model_atomicity_and_unscorable_scope`; `test_retired_word_unit_gate_is_refused_in_a_run_record`; five fold follow-ups (passed) | protocol-bound model fields and error codes |
| Source-image choice | Existing `requirement_planner.include_source_image` (unchanged) | Required strict profile field, forwarded to renderer | Existing committed profiles unchanged | `test_token_probe_uses_the_explicit_profile_and_run_plan` forwards true and refuses omitted plan (passed in script group); counter mutant killed | configurable |
| Planner attempt cap, request/probe deadlines | Existing `RunPlan.max_planner_attempts/request_timeout_seconds/gpu_probe_timeout_seconds` | Strict positive required fields, no defaults/clamps added | Existing script run plans unchanged | `test_wp13_choices_reach_run_boundaries`:7 attempts,17s request,11s probe (passed); `test_run_plan_requires_every_choice`, `test_run_plan_refuses_invalid_choices` (passed in script group) | configurable |
| Carrier language tags and model count records | Required test-double tags and requirement-ID readings | `plan_readings`, `CountReadingApproval`, public `check_carrier`; missing/unknown IDs refused | Explicit labelled fixtures; no profile key | `test_carrier_wrappers_preserve_explicit_model_fields` uses `fr` and value3; missing/prose-key refusals and empty-map/property tests (passed) | test-only |
| Status / failure injection | Request-ID maps only | Prompt callbacks refused; no claim-string registry | Labelled test double, no deployment setting | `test_verifier_status_double_refuses_a_prompt_classifier_callback` (passed); stale owner status callbacks remain a routed failure | test-only |
| Other retained literals in changed paths | Existing parser/wire/artifact identities and labelled fixture data | `3`, schema names, kinds and statuses are wire identities; exact spans/hash binding retained. No new model/provider/route/budget/path/geometry/lifecycle default | No profile files changed | Named required suites633 passed/2 Windows skips plus prior5 passed; unchanged exact-span/gold tests passed in script group | protocol-bound / artifact-bound / test-only, by the identities stated here |

The dropped narrow design is the word-length/coverage heuristic and prose registry. Current unit evidence proves structured-field transport/refusal, not real model interpretation quality. No live model, GPU, provider, network or benchmark-performance claim is made.

Step INT5 — the LMF mismatch probe completed (2 passed including origin). Every lost polarity item has a refused field record, chiefly `count_noun_missing`; one repeated Spanish quote yields `count_quote_ambiguous` / `image_quote_ambiguous`. Old frozen labels carry no noun quote, so a perfect old-schema oracle cannot satisfy the new contract. Gates and assertions remain unchanged.
Step INT5 impact/evidence — owned `lmf1_scoring.oracle_payload` also drops a noun even when the label explicitly supplies it: add only declared `count.noun_quote` transport, never derive a noun or supply a quote default. Required current source is `language_fields.py:229-240` and `PlannerRequirementItem.count_noun_quote`. New explicit-noun/absent-noun regression before the fix; frozen `tests/fixtures/lmf1/dev.jsonl`, `heldout.jsonl` and their manifest/profile pins stay untouched. PM must authorize new labelled noun/context quotes and associated pin work; existing nine LMF failures remain open until then.

### Integration completion report (current continuation only)

Work completed: nine owned scripts now follow current strict planner contracts; the scorer uses model atomicity/coverage and refuses its obsolete key; the LMF oracle forwards an explicitly labelled noun and never invents one. The assigned count helper has no sentence-key registry or prompt callback. Ten owned caller/test files and the new regression file follow those contracts. No src, profile, C7 or other-owner final edit; scoped diff for the withdrawn generation-helper draft is empty. Branch/HEAD read-only: `r3-int-c56`, `93d494ca`.

| Result / evidence label | Actual result and limits |
|---|---|
| CPU mock_contract `owned-followup` |20 passed in10.47s; exact five WP13 failures, two positional record callers, required resource argument, five model coverage/atomicity nodes and carrier regressions. |
| CPU mock_contract `lmf-final` |9 failed/103 passed in6.34s; both complete LMF importer files plus final regression module. Nine failures are unchanged frozen-label prerequisites, individually indexed; explicit-noun transport and absent-noun refusal pass. |
| CPU replay `noun-baseline` |1 failed/1 passed in2.91s on HEAD `lmf1_scoring.py` in the scratch tree: declared `birds` was dropped toNone. Causal regression, not collection failure. |
| CPU mock_contract `lmf-noun-red` |2 passed in2.69s. Despite its label this queued worktree command loaded the fixed scorer, so it is positive evidence only; the preceding scratch replay is the red proof. |
| CPU changed-line mutants |Three killed, each1 failed/1 origin passed: obsolete key acceptance4.79s; token-counter retired argument7.08s; scorer ignoring model status/blocking2.76s. All on copied trees; no tracked mutation or unchanged old mutant replay. |
| Required sets | `prior-current`:5 passed; `required-rest`:633 passed/2 Windows skips/2 dependency deprecation warnings; evidence-hash scopes covered in the script importer run. No full suite, broad union or profile rerun. |
| Ruff |Initial lint found two import-order errors, corrected. Initial format exact output: `1 file would be reformatted, 19 files already formatted`. Final delta exact outputs: `All checks passed!`, `4 files already formatted`, then `All checks passed!`, `1 file already formatted`. Initial unchanged files plus those deltas cover all21 changed Python files. |
| Strict mypy, one pass |`Found 136 errors in 16 files (checked 21 source files)`. Recorded flags preserve strict project options and check explicit changed modules; imported dependencies are silent. Seven missing retired WP9 arguments confirm the A1 seam. Other rows include dynamic sibling import roots, unavailable psutil stubs, existing test annotations/intentional missing-argument probes, nullable settings and local typing defects. No suppression, compatibility value or install was added. One new test return annotation was corrected afterward; post-annotation mypy is `not_run` under the requested single-pass limit. This gate remains failed. |

Commands are retained as exact argv/cwd/env/source-hash/PID/exit JSON beside JUnit/logs. `failure-routes.json` includes every failed event from original owner, importer, contention and final LMF selections, with source stacks and disposition; repeated rows are not independent defects or a unique-test total. `caller-sites.json` / `migration-sites.json` preserve exact constructor/keyword sibling sites. All reported positive runs are labelled doubles/CPU contract checks, never live inference.

### For PM / unresolved integration prerequisites

- A1: remove retired VLM diagnostic wrapper arguments at `vlm_diagnostic.py:1572-1583,1620-1631,1917-1924`; then replay the31 indexed WP9 nodes and fix contention-test setup cleanup (`test_vlm_diagnostic.py:1805-1806`). No conftest refusal change.
- A2: carry a bound model noun through `count_qualification.py:446,449` (129 current `_total` events), and migrate explicit tag/reading/request-ID fixtures listed above. Current helper assertion is at `count_qualification_doubles.py:231` in the recorded run; source-line offsets are retained per execution.
- C3/C4: migrate untouched `generation_acceptance_doubles.py:265` to the required fielded-ledger inputs and remove its numeral parser `:98-134`, prose answer lookup and count-reading callers. The reproduced input is a response schema with one `r0` count property, `requirement.const="two apples"`, `answer.enum=[SATISFIED]`, `counted={}`, and no supplied count declaration: `observation_reply` returned instead of refusing. Do not add aliases/defaults to shared support.
- Frozen labels/pins: LMF dev/heldout gold lacks `count.noun_quote`; repeated Spanish `dos` in `ho-es-01` also makes the short count/image quotes ambiguous under exact NFC binding. New annotations must be explicitly supplied, reviewed and pinned by PM. No noun/context quote may be derived by a word rule or copied as a default. Nine exact affected nodes are in `lmf-final-events.json`. Separately, C3/C4 `test_attest_listing_paths.py:360` has three legitimate integration digest differences, and `model_text_contract.py:383` refuses three stale reader stamps; no stamp/pin was regenerated.
- Remaining A1/A2/C34 importer failures stay routed with exact observations/asserted expectations. Main classes are missing model-field declarations/identity, negative-scope evidence, old canvas/reference fixtures, unsupported constructor fields, obsolete legal-output expectations and stale qualifications. Cases not independently resolved to source versus fixture remain explicitly unowned seams in the index; do not infer a production defect from their count. Owner review is required before any gate change.
- Mypy remains open as recorded; no successful type-check claim. No new configurable value/profile key was introduced. For the added oracle field, `count.noun_quote` is explicit labelled data (test-only); payload validation and production exact-quote binding decide validity. Its override/refusal regression passes with quote budget37. Profiles, endpoints/devices/batches/geometry/retries/paths/lifecycle are unchanged.

`not_run`: full suite/broad union and another configs sweep (forbidden or no profile change); real models/GPU/paid/external network (prohibited); actual updated frozen labels/pins/stamps and repaired A1/A2 source seams (not in this checkout's authorized edits); repeated old mutants and post-annotation mypy (single-pass/no redundant verification). A `clock__curr_time` request was rejected by the exact role tool allowlist; no retry or alternate time query was attempted. Old cleanup/CIM/tool denials were not retried.

Lesson for PM: shared helpers under `tests/unit` must be checked against subject ownership before editing; the generation-helper draft was withdrawn, not promoted into an unauthorized cross-owner API. Preserve queued-run versus frozen-source distinctions: the mislabelled noun worktree check is not red proof, and the temporary generation draft's18 failures cannot certify final untouched bytes.

| Operational value or behavior (audit addendum) | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Oracle count noun | Explicit gold `count.noun_quote` -> payload `count_noun_quote`; not a deployment setting | Payload schema plus `evaluate_fields` exact bound noun; absent label stays absent/refused | Labelled regression row; frozen committed dataset/profile pins unchanged | `test_lmf_oracle_transports_only_an_explicit_count_noun`: explicit `birds` passes at37-character quote budget; missing label is not reconstructed and is refused. HEAD red1 failed/1 origin passed; fixed file in103-pass LMF subset | test-only input label; protocol-bound payload field |

## Handoff — integration continuation

- **Current status:** BLOCKED for acceptance: owned integration changes are reviewable;31 WP9 source-seam nodes, nine frozen-label LMF nodes, other-owner helper migrations/pins and the failed strict mypy gate remain. No all-green/overall R-261 completion claim.
- **What was already done:** Nine scripts, assigned count helper, ten existing owned test callers and one new regression file updated; source/caller/sibling inventory completed. Required sets5 passed and633 passed/2 skipped; local delta20 passed; final LMF103 passed/9 prerequisite failures; four carrier causal red failures, noun causal red and three killed changed-line mutants. Ruff covers21 changed Python files. Exact failures, invalid experiments and source-byte qualifications retained.
- **What the next agent must do:** PM reviews the diff, integrates A1 wrapper/thread cleanup and A2 noun/input migrations, routes the indexed C34 seams, supplies reviewed frozen noun/context labels and any required pins/stamps, and resolves the recorded mypy rows. Replay only listed repaired nodes and source deltas. PM owns old policy-blocked scratch plus the untouched shared-repro cleanup boundary.
- **What must not be repeated:** No word/regex semantic fallback, claim-text map, implicit quote/tag/budget/default, compatibility argument, weakened assertion, conftest suppression, skip/xfail, qualification/digest regeneration or licence gate restoration. No cross-owner final edit, Git write, paid/GPU/network call, full/broad union, unchanged old mutant or denied cleanup/tool retry. Generation importer numbers apply to their temporary recorded bytes, not final untouched helper bytes.

Step INT6 — froze21 Python-file hashes and23 completed command PID/exit records; retained99 small reports (5,212,497 bytes) under `.tmp/c56-reports/integration-93d494ca/`. `final-manifest.json`, `retained-files.json`, `failure-routes.json`, all execution logs/JUnit/argv and current sibling inventories are the review evidence. Earlier `.tmp/c56-int/` report references now resolve by filename in that archive.
Step INT6 cleanup — verified the literal scratch root and retained hashes, then removed disposable scratch without following links/junctions. Cleanup exited0 and left183 excluded protected-name fixture paths / shared-repro boundaries; exact paths are in retained `cleanup.json` for PM. No previously denied tree was retried. All23 recorded commands exited; no owned test/service remains running. Scoped status contains the intended21 Python files and this task only; no final generation-helper diff, src/profile/C7 edit or Git write.

## Worker completion

- [x] Changes: Integration continuation updates nine scripts, the assigned count helper, ten existing owned test callers and one regression file; no final cross-owner/src/profile/C7 edit or Git write. Prior Decision635 removal remains intact.
- [x] Checks: Required5 passed and633 passed/2 skipped; focused owned20 passed; LMF103 passed/9 frozen-label failures. Four carrier red failures, one causal noun red and three killed mutants. Ruff covers21 Python files; strict mypy reports136 errors and remains failed. Full owner/importer failures and byte qualifications retained; no all-green claim.
- [x] Cleanup:23 recorded commands exited;99 reports retained under `.tmp/c56-reports/integration-93d494ca/`. Disposable scratch removed, cleanup exit0.183 excluded protected-name fixture/shared-repro boundaries remain for PM per `cleanup.json`; old denied cleanup/tool actions were not retried.
- [x] Remaining: A1 wrappers/contention cleanup, A2 noun/carrier migrations, indexed C34 helper/source seams and stamps, reviewed frozen LMF labels/pins, strict mypy rows and PM review/commit. Earlier task-wide documentation/C7/inventory dependencies remain; no assertion, gate, quote default or compatibility fallback was relaxed.

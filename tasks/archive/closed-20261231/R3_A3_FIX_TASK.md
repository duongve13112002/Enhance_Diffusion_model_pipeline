> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 merge fix, attempt 1

> Runtime work follows `AGENT_TASK_TEMPLATE.md`; Configuration impact is completed before edits.

## Task brief

- **Task name:** R3-A3 merge fix, decisions 180a and 190c.
- **Responsible role:** implementer, authorization/evidence binding.
- **Task difficulty and assigned model:** high-risk; user assigned GPT-6.1 Sol on Codex, no Claude definition. Runtime model identity is not independently exposed.
- **Reasoning effort and reason:** user assigned high; exact internal effort is not independently exposed. Authorization and exact evidence require source tracing.
- **Preloaded skills:** none; project-owned runtime APIs.
- **Objective:** reconcile absent ADD with decision 148, close N2 and the v2 byte pin gap, remove the unused budget helper.
- **Current status:** READY for PM delta review (Windows CPU/source scope); inherited test residuals below.
- **What was already done:** fully read both merge reviews, supplied Gemini pre-mortem and canonical PM brief; traced synthesis, gate, F4 publication/revalidation/fork, and registry material ownership. User explicitly selected parent-bound reference authority (190c).
- **Scope and affected files:** synthesis/runtime composition and needed F4 integration, authorization inventory/codec tests, unused budget helper/tests, this task record.
- **Expected output:** reviewable uncommitted fix, bounded CPU evidence, mutants, audit and handoff.
- **Acceptance criteria:** no unauthorized placement call or ADD; exactly one attested ADD with exact hash; mismatch behavior unchanged; exact field inventory and authorization bytes.
- **Constraints and security cautions:** decision-183 footer below; no Git writes, secret inspection, installs, network/provider/GPU/model work or PM-owned task edits.
- **What must not be repeated:** parent acceptance reviews, historical evidence rebinding, broad full suite, unrelated mutations.

### Research required before code

Trace canonical proposal reconstruction and child reference ownership; verify local installed dataclass/Pydantic/pytest behavior where used. Reuse N056 for decision 148/S8. No new external provider API.

### Configuration impact

Completed before runtime edits: no new setting or profile default. Existing `correction.references.mode` (off), `synthesize_absent_add` (false), `policy.placement_approval` (review_required), `placement_planning` and `placement_semantic_guard` control admission. Schemas remain in `config.py`/`contracts.py`, with dev, linux-h200 and correction examples unchanged. Models/providers/paths/device/resources/concurrency/geometry/repair budgets/deadlines are unchanged. The initially unresolved child-reference semantics were resolved by the user's explicit 190c answer before implementing that path: retain parent locators only during bounded F4 review/child lifetime, under existing rights expiry, job/proposal deadline, revocation and purge gates. No publication switch or hidden deployment default.

### Implementation plan

1. Verify reviewed candidate and baseline; read callers, profiles and tests.
2. Close independent inventory/byte-pin/dead-helper findings.
3. Resolve F4 child reference semantics, then compose guard/policy gates and immutable proposal evidence with deterministic revalidation.
4. Track every applicable pre-mortem attack; test exact attested plan and refusal siblings.
5. Run requested bounded import selection, static checks and 4-10 isolated mutants; classify failures; clean owned scratch and hand off exact paths.

## Completion report

- **Work completed:** absent synthesis returns immutable proposal data and stops the parent for F4 review; the attested, claimed child gets the exact reconstructed ADD and parent-bound automatic-reference locators. Inventory, byte pin and dead-helper findings are closed.
- **Result and evidence:** Windows CPU/store/contract tests and labelled transports; checks and ten copied-source kills recorded below. The new end-to-end control uses real stage/store/F4/registry/support/coordinator APIs with a labelled editor result double; it proves authority and dispatch, not editing quality or live identity judgement.
- **Important changes and reasons:** child consumer identity and parent storage identity are independently revalidated at every dispatch. Existing B/L synchronous admission and parent lease/purge coordination own byte release; reference bytes are not copied into the child. Allocation refusal cannot degrade this ADD to text-only.
- **Problems, risks and remaining work:** PM fresh dual review and batch Linux/Windows CI/live qualification remain outside this attempt. The existing whole-package placement implementation digest changes with this fix; old proposals are intentionally stale and must not be rebound.

### Dispositions and sibling sweep

| Item / class | Root cause | Disposition / own sibling sweep |
|---|---|---|
| Claude F1 + Sol N1: unattestable synthesized ADD | A3 selected autonomous `approved_scope` while every executable ADD requires F4 `review_required`; runtime composed limits without S8 guard | Redesigned, preserving 148. Policy/guard checks precede transport. Canonical proposal-only grouper/assembler, raw reply receipt and original ledger/plan are frozen; existing publication/attestation/claim/registry resolve exact plan. Swept no-op vs existing edits, mixed mismatch/absent flags, two objects, negative/dependent requirements, ID collisions, repair/geometry failure, cancellation after reply, arbitrary instruction/hash changes. REPLACE/ATTRIBUTE keep existing tests. |
| 190c: parent-bound child references | Previous authority equated storage owner with consuming job; terminal parent cleanup would erase evidence before F4 child dispatch | New registry-resolved owner follows frozen automatic proposal, actor, exact child and current F4 claim. Grant keeps consumer child and original parent locators. Current parent rights/bundle/reply/member/expiry/purge and physical image hash are rechecked under existing final admission. Swept stale rights, revoked/purged parent, swapped bytes/hash, expiry, post-encoding revocation, route count limits, dropped/reassigned owner, child-end purge. Bounded metadata-only retention covers transition-to-publication gap; rights purges always win. |
| Sol N2: exhaustive inventory drift | Accepted A3 added two runtime fields without updating exact test inventory | Explicit overlay and registry-use exclusion decisions added; unknown-field regression still fails; each nonempty ephemeral field refuses durable serialization. |
| Claude note 2: missing exact v2 bytes | Existing comparisons could share the same faulty encoder | Independent checked-in exact JSON fixture with both empty A3 fields present; one trailing fixture LF is excluded. Both omitted/default and explicitly empty fields yield pinned bytes. |
| Claude note 1: unused budget helper | Test-only duplicate of production pre-review budget logic | Deleted definition and helper-only assertions/cases. Live compiler/tokenizer, route registration and production pre-review checks retained. `rg` verifies no remaining helper reference. |
| Claude note 3 | Expired preparation removes private use but leaves assignments; current pipeline ordering refuses before transport | Residual, unchanged lines; no code change or broader claim. |
| Claude note 4 | Automatic preparation horizon uses candidate deadline although SAM/support has a separate shorter deadline | Residual, unchanged lines; no code change or measured timeout claim. |
| Own sibling: refusal reason | Initial material refusal escaped through generic candidate execution/coordination handling; explicit revocation changes the parent's ETag before a purge marker exists | Copied-source regression reproduced `candidate_coordination_failed`, zero editor calls. Coordinator checks the exact parent's explicit revocation or D before advancing the child and preserves `auto_reference_authority_revoked` for in-execution material refusals. |
| Own sibling: derived artifact lifetime | Separating consuming child from storage parent left T11's derived-output purge indexed only by the parent | Copied-source regression reproduced readable child candidate bytes after parent revocation. Child derived reads now follow frozen parent ownership; rights purge validates proposal hash, parent/child IDs, actor and child request before cascading the existing child drain. Parent completion waits for it; ordinary `job_ended` cleanup still preserves outputs. No new setting. |
| Owned inventory siblings | New optional proposal metadata is omitted while null; two exact-schema tests assumed every model field was always serialized. Three decoder sites were absent from the closed parser manifest | Explicit null omission and invalid supplied-value tests retain exhaustive inventories. Manifest gains exactly the three inspected sites; strict proposal rehydration now uses the existing bounded JSON helper. No general unknown-field exemption. |

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Candidate drift | `git log -3`, `git diff --stat 59f5541 HEAD`; HEAD eee5738 | raw | Only two review reports added; runtime bytes remain the A3 merge | source-verified |
| Placement policy and guard | `audit_service.py`, `requirement_runtime.py`, N056 implementation status; eee5738 | raw | Auditor proposal-only path requires review_required; absent guard suppresses calls | source-verified |
| Exact F4 identity | `reviewed_placement.py`, `correction_review_operator.py`, `placement_authority.py`; eee5738 | raw | Canonical reconstruction, source attestation and claimed child precede registry authority; exactly one ADD and exact plan/policy hashes required | source-verified |
| Reference child rights | `reviewed_placement.py:validate_binding`, `reviewed_authorizations.py:auto_reference_material`; eee5738 | raw | Existing F4 forbids references; auto bundle belongs to one job. Inheritance needs a separately explicit authority implementation | source-verified |
| Ephemeral serialization | `reviewed_authorizations.py:_encode_authorization`; eee5738 | raw | Rejects nonempty route overlays, omits both empty ephemeral fields from canonical v2/v3 bytes | source-verified |
| Dead helper | `rg -n candidate_flux_budget_fits src tests`; eee5738 | raw | Definition and tests only; production pre_review_check owns refusal precedence | source-verified |
| User-authorized child semantics | User message, decision 190c, 2026-10-08 | raw | Parent-bound authority rechecks rights/revocation/purge/expiry/exact hashes at each final child admission; failed checks refuse, no text-only downgrade | explicit product decision |
| Strict JSON and skipped validation | Installed Pydantic 2.13.5, `pydantic/main.py:743` and `functional_validators.py:811-835` | raw | JSON entry delegates strict schema validation; `SkipValidation` produces `any_schema`. Persisted outcome ledger must be explicitly rebuilt; strict tuple proposal data uses the JSON boundary after a depth guard | installed-source |
| Worker import origin | Installed pytest-xdist, `remote.py:405-414`, `workermanage.py:346-349`; existing `tasks/reports/r3-integration/origin_guard.py` | raw | Workers inherit controller sys.path; start/finish plugin asserts selected source in controller and both workers. Copied-source runs use matching child PYTHONPATH and pytest pythonpath | installed-source + bounded test |
| Final release / purge | `auto_reference_access.py`, `admitted_threads.py`, `correction_jobs.py` | raw | Existing synchronous B/L admission rechecks use immediately before transport; original parent storage lease coordinates purge and byte lifetime. This fix changes owner resolution, not admission linearization | source-verified + labelled transport tests |
| Defaults and environment | `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`; canonical `.venv` interpreter/package metadata | raw | Off/false/review_required unchanged. Python 3.12.10, pip 25.0.1, pytest 9.1.1, Hypothesis 6.168.3, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1 | installed-source/profile verified |

### Configuration audit

| Operational value/behavior | Configuration path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Empty route overlay omission | None; durable codec invariant | rejects nonempty auto_references/use | no deployment choice | exact-byte pin and overlay refusal tests | safety-bound field omission; protocol-bound schema |
| Exhaustive runtime inventory | None; test only | exact dataclass field set | not applicable | exact inventory; unknown-field regression | test-only |
| Unused candidate helper | None; dead code removed | live production checks retained | unchanged | route/compiler/registration tests | removed literals; test-only fixtures |
| Feature activation | `correction.references.mode`, `.synthesize_absent_add`, mismatch operation | Existing strict reference settings and planner requirements | dev/linux-h200/correction.example; off/false unchanged | config suite; synthesis switch matrix and non-default ATTRIBUTE/REPLACE | configurable |
| Placement consent | Request `policy.placement_approval` | Existing literal schema; only review_required authorizes this proposal path | Same profiles, review_required unchanged | approved_scope zero-call regression; successful review_required F4 flow | configurable consent; safety-bound equality |
| Semantic guard / placement limits | `placement_semantic_guard`, `placement_planning` | Existing strict validator and factory limits; no guard means no composed placement path | Same profiles/guard table | absent guard zero calls; configured veto override; placement invalid/override suite | configurable limits/vocabulary; safety-bound gate |
| ADD shape and lineage | No user setting; canonical F4 plan and registry claims | Exactly one ADD, original source/ledger, exact actor/plan/policy/config/proposal/decision hashes | Existing F4 schemas | proposal/fork/registry binding suites; new exact-plan property | safety-bound single ADD/actor; protocol-bound schema, IDs and hashes |
| Parent retention lifetime | Existing job/proposal deadline, rights expiry, cancellation and child state; reference retention cadence | NEEDS_REVIEW parent plus bounded pending evidence; current publication ETag; rejection/child end/expiry ends retention; purge never bypassed | Existing correction service profiles; no new warm/retention setting | new inherited fixture proves survival at review; child-end sweep; rights expiry/revocation/purge tests | configurable deadlines/cadence; safety-bound predicates |
| Lease / dispatch window | Existing `use_lease_ttl_seconds`, `expiry_safety_margin_seconds`, candidate deadline | Existing finite/positive settings and horizon bound; repeated parent and consumer registry checks | Existing reference profiles (unchanged) | auto config/lease/release tests; parent expiry and post-encoding revocation | configurable TTL/margin; safety-bound final check |
| Reference count / cloud route | Existing total/per-keyword limits, editor max_reference_images and allow_cloud | Existing allocator; inherited drop outcome now refuses ADD dispatch | Existing reference/editor profiles | two refs with route max 1 refuses; existing cap/cloud override/refusal tests | configurable capacity/consent; safety-bound no downgrade |
| Stored proposal JSON | Existing PROPOSAL_MAX_BYTES and MAX_STORED_JSON_DEPTH | Bound size/depth before rebuilding ledger/strict data; immutable store hash | Existing stored-evidence protocol; no profile choice | parser inventory/depth, stored evidence and retention tests | protocol-bound parser bounds |
| Reply receipt | Existing Qwen model identity, request/source/base-plan hashes and prompt bytes | Actual owned response digest plus canonical logical locator, rechecked on publication | Existing planner profile; no synthetic provider identity | new end-to-end publication; reply digest/schema/failure tests | protocol-bound locator prefix; artifact-bound reply hash; test-only double model |
| Scratch / fixture literals | Test-owned images, routes, deadlines, hash pin, runner paths | Canonical import origin and project-local temp; validated fixture overrides | Tests only | final test selection/mutants | test-only; exact fixture bytes artifact-bound test oracle |
| Child derived artifacts / refusal reasons | Existing T11 rights reasons, artifact kinds and coordinator refusal code | Frozen proposal/actor/request ownership before child drain; parent marker prevents derived reads before child marker; no cascade for normal job-ended cleanup | Existing F4/reference protocols; no deployment choice | new parent-revocation candidate purge and pre-preparation reason regressions; existing store/artifact/coordinator suites | safety-bound ownership/purge predicates; protocol-bound reason/artifact names |

### Tracked pre-mortem test table

All 19 supplied attacks apply. Names below replace inaccurate suggested node names with actual tracked regressions. Abbreviations: SYN=`test_auto_reference_synthesis.py`, NEW=`test_a3_synthesized_placement.py`, F4=`test_reviewed_placement.py`, AUTH=`test_reviewed_placement_authority.py`, BIND=`test_reviewed_authorization_bindings.py`, I1=`test_r3_content_predicate.py`. Rows run in the required selection unless a final exception is explicitly recorded.

| Attack | Validator / tracked regression |
|---|---|
| ATK-ID-01 cross actor/job | AUTH `test_real_registry_refuses_missing_config_cross_actor_and_terminal_child`; `test_registry_compares_every_lineage_leaf_to_frozen_counterpart` |
| ATK-ID-02 foreign ledger/source/reference | SYN `test_a_ledger_that_differs_from_the_plan_refuses_placement_162b`; BIND `test_each_reference_destination_field_is_bound`, `test_durable_source_artifact_must_match_review_even_with_new_submission_hash` |
| ATK-ID-03 reused F4 attestation | F4 `test_t02_every_rehashed_field_change_refuses_original_acceptance`; NEW exact attestation/claimed-child positive control |
| ATK-ID-04 plan/config/source substitution | AUTH `test_plan_geometry_and_instruction_substitution_refuses`, `test_changed_authority_binding_refuses`; NEW `test_any_instruction_change_is_outside_the_attested_exact_plan` (Hypothesis validator) |
| ATK-AUTH-01 direct executable ADD | `test_r3_a3_merge.py::test_automatic_material_never_bypasses_the_attested_addition_gate`; NEW parent stops at review and candidate runs only after real F4 |
| ATK-AUTH-02 approved_scope transport | SYN `test_no_placement_path_or_permission_refuses_without_a_call_162b`; auditor zero-call regression retained |
| ATK-AUTH-03 disguised operation/dilation | I1 `test_r3_i1_predicate_edges_are_fail_closed`, `test_r3_i1_property_operation_visibility_region_family`; AUTH `test_f4_dilation_refuses_before_any_editor_call` |
| ATK-NEG-01 negation | SYN `test_a_negative_or_unsatisfied_dependent_refuses_synthesis`, `test_excluded_requirements_are_never_synthesized` |
| ATK-NEG-02 quantity/multiple/mixed edits | SYN `test_one_audit_places_one_object_162b`, `test_a_plan_that_already_places_an_object_refuses_another_162b`, `test_both_switches_in_both_triggers` |
| ATK-NEG-03 ID collision | SYN `test_a_taken_identifier_refuses_synthesis`; canonical single-ADD reconstruction owns final IDs |
| ATK-LIF-01 revoked rights | NEW `test_parent_bound_dispatch_rechecks_every_parent_state[revoked]`; existing automatic revocation/release suites |
| ATK-LIF-02 proposal/rights expiry | NEW parent_expired/rights_expired rows; F4 `test_t09_expiry_boundary_refuses`; AUTH `test_expiry_is_rechecked_at_boundary` |
| ATK-LIF-03 placement cancellation | SYN `test_a_review_plan_or_a_cancelled_stage_never_changes_the_plan`, `test_cancellation_during_placement_retains_reply_but_publishes_no_proposal`; existing gate drain tests |
| ATK-LIF-04 purge/cached bytes | NEW parent purged row and post-encoding revocation; existing release-gate/one-door/consumer lifetime tests |
| ATK-PROTO-01 legacy v1 | F4 `test_t12_v1_cannot_carry_placement_lineage`; proposal binding requires guarded v2 for automatic evidence |
| ATK-PROTO-02 exact Unicode/JSON/platform identity | `test_r3_a3_merge.py::test_a3_parser_union_refuses_depth_before_recursive_decode`; AUTH data-only hash; placement properties raw Unicode and nested key tests; native Linux execution not_run |
| ATK-FAIL-01 transport error | SYN `test_a_placement_reply_failure_or_transport_failure_caps_162b`; replies received are retained, no successful proposal |
| ATK-FAIL-02 malformed/unsafe geometry | SYN `test_a_refused_placement_caps_and_keeps_its_reply_162b`; missing-object schema/geometry/repair tests |
| ATK-FAIL-03 partial publication/fork | F4 `test_t08_failed_fork_spends_claim_and_settles_child`, `test_t08_ordinary_submission_and_recovery_refuse_reserved_child`; authority resolves durable claim only |
| 190c stale rights | NEW parent state `[stale_rights]`: substituted parent bundle bytes refuse before transport |
| 190c revoked/purged parent | NEW parent state `[revoked]` / `[purged]`: already-prepared child refuses |
| 190c swapped reference hash | NEW parent state `[swapped_hash]`: actual image artifact integrity mismatch refuses |
| 190c child after parent expiry | NEW parent state `[parent_expired]` plus `[rights_expired]`: clocks at exact expiry refuse |
| 190c above route reference limit | NEW `test_parent_reference_count_above_route_limit_refuses_without_text_only_fallback` |
| 190c final admission race | NEW `test_parent_revocation_after_encoding_refuses_final_synchronous_admission`: revocation inside base64 encoding yields zero transport calls |
| 190c owner/cleanup siblings | NEW `test_synthesized_proposal_cannot_drop_or_reassign_its_reference_edit`, `test_child_end_releases_parent_retention` |
| N1 absent semantic guard | `test_r3_a3_merge.py::test_automatic_add_without_semantic_guard_spends_no_placement_call` |
| N2 unknown/ephemeral fields | BIND exact inventory and unknown-field injection; execution test parametrizes nonempty overlay/use persistence refusal |
| v2 byte pin | `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` |
| T11 descendant lifetime | NEW `test_parent_rights_revocation_invalidates_and_purges_child_candidate`: parent D invalidates child reads immediately; completed rights purge removes its physical raw candidate and records child completion |
| Honest pre-dispatch refusal | NEW `test_parent_refusal_before_preparation_reports_authority_refusal`: known authority refusal reports its existing reason, zero editor calls |

### Checks and reproduction

Runner: `.tmp/a3fix1/check.py`; selected 76 files: `.tmp/a3fix1/selection.txt`. It asserts canonical controller and worker origins, enables faulthandler, sets forward-slash PYTHONPATH and pytest pythonpath, and keeps basetemp/TMP/TEMP/cache/Hypothesis data under this scratch. Source stays frozen while whole-package placement hashes are tested. No simultaneous test sessions exceed two workers.

| Check | Result |
|---|---|
| Focused development controls | Initial inventory/codec/synthesis merge selection 305 passed; repaired two delta nodes 2 passed in 8.48 s. These are development evidence, superseded by the final selection for unchanged nodes. |
| Required 76-file selection | **7,708 passed, 26 failed, 4 skipped, 1 warning; 3,979.16 s.** Import selection plus all automatic-reference tests, changed FLUX budget tests, correction jobs/API/editor process and evidence scopes. Three owned inventory failures fixed below; fifteen known environment failures and eight unchanged-HEAD fixture failures are classified as residuals. No broad replay. |
| Unchanged HEAD controls | Exact HEAD source exported only under owned `src-copy`, 196-file manifest; support-deadline file plus configuration node: **8 failed, 11 passed, 7.41 s**, matching the eight candidate failures. |
| New parent sibling probes | Copied current source before the fixes: **2 failed, 43.12 s**. Concrete assertion failures: wrong reason code and child candidate remained readable; neither an import nor fixture error. |
| First post-sweep delta | **649 passed, 4 failed, 1 skipped, 1 warning; 354.27 s.** Reproduced the explicit-event-vs-D issue, a missing required `max_bytes` test argument and parser-manifest ordering. All corrected; four nodes superseded by frozen control below. |
| Intermediate repair | 235 passed, 1 skipped; excluded as final evidence because a source edit overlapped its package-hash window. No failure/kill claim from it. |
| Final frozen copied-source control | **259 passed, 1 skipped; 256.46 s.** Full new parent-bound module, full candidate coordinator and correction jobs modules, both remaining inventory/property nodes, all mutation control nodes. Every final source byte frozen before this run; 196-file root/copy manifests match. |
| Latest result per original broad node | **7,711 passed, 23 failed, 4 skipped**: the three owned broad failures pass on the delta/control; fifteen environment and eight unchanged-HEAD fixture failures remain. Additional nodes are reported separately rather than summed over duplicate runs. |
| Ruff | `All checks passed!`, exit 0, 21 changed Python files |
| Ruff format --check (exact output) | `21 files already formatted` (exit 0) |
| Flake8 | Empty output, exit 0, same 21 files |
| Mypy, project configuration | `Success: no issues found in 196 source files`, exit 0, `mypy --cache-dir .tmp/a3fix1/mypy-cache src` |
| Whitespace | `git diff --check`, empty output, exit 0 |

Development failures were diagnosed, not ignored: fixture API/route/deadline/query-policy mismatches were corrected against installed project APIs; source edits during an early package-hash run invalidated that run (excluded); explicit ledger rebuilding corrected SkipValidation reload; missing-guard constructor rejection and nested Hypothesis decorator healthcheck were fixed with tracked deltas. No worker crash/access violation/hang has been observed; any such finding in final checks must be reported.

### Mutants

**10/10 killed**, copied source only under `.tmp/a3fix1/src-copy`. Controls pass before mutation; each mutant uses its exact focused node(s), `-n 0`, faulthandler, and restored original bytes. XML confirms test-body failures, zero fixture/import errors. Root and restored-copy 196-file manifests remain equal after every mutation.

| Mutant | Changed/fixed line | Tracked kill / concrete result |
|---|---|---|
| M1 | Remove synthesis review_required policy gate | SYN zero-call refusal node gets a reference-edit proposal under approved_scope instead of NOT_PERMITTED |
| M2 | Compose limits without semantic guard | Merge absent-guard node observes non-null placement limits instead of suppressed path |
| M3 | Remove existing/mixed edit guard | SYN switch matrix (two failures, six passes): mixed path reaches placement_shape_unexpected instead of immediate placement_limit_exceeded |
| M4 | Delete `support.pop("auto_references", None)` | Exact v2 pin differs at byte 1108; kills Claude's previously surviving mutant |
| M5 | Ignore parent evidence equality | NEW dropped/reassigned owner test's None-evidence call no longer raises |
| M6 | Disable inherited allocation refusal | NEW over-route-limit preparation no longer raises (text-only downgrade) |
| M7 | Remove post-transport cancellation refusal | SYN cancellation test receives a non-null proposal |
| M8 | Use child storage ID for parent grant | NEW positive F4/locator/candidate test fails inside preparation with revoked authority; matching unmutated control succeeds |
| M9 | Skip pre-advance parent refusal gate | NEW pre-preparation test gets candidate_coordination_failed instead of the authority refusal reason |
| M10 | Skip rights descendant drain | NEW candidate rights test finds child purge state none instead of completed; physical derived-output drain is missing |

Full mutations, exact nodes, commands and byte changes: `.tmp/a3fix1/mutants.py`, `mutant-results.json`. Receipt: `results-summary.json`; frozen/parent manifests: `source-manifest.json`, `parent-manifest.json`. Mutation targets outside this ten-line-class set are not_run (scope cap, unchanged accepted code).

### not_run and residuals

| Item | Reason |
|---|---|
| Full repository suite | Forbidden in worktree; canonical batch belongs to PM |
| Native Linux and CI | Native Windows scope; PM batch qualification |
| GPU, model/provider/network/live editor, quality/performance | Not authorized; all transport/editor substitutions are labelled doubles |
| Historical parent acceptance reviews/evidence requalification | Unchanged accepted scope; no rebinding old proposal hashes |
| Broader/unrelated mutation replay | Scope is 4-10 changed-line mutants only |
| Known missing-worktree `.venv` class | Fifteen editor-process nodes ran and failed at `ProjectPathError: Required project path does not exist`, before launching their intended worker. Exact node names/messages are in `results-summary.json:broad.failed`. `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job` is not_run, outside this importing/touched selection (the sixteenth known environment case). No environment workaround or retry. |
| Seven inherited support-deadline fixture failures | Unchanged HEAD reproduces exactly the placement variants (tail-past-deadline, timely, offsets -0.001/0/0.001, inactive guard, property). Their helper supplies a data-only ADD without registry authority; assembler correctly refuses before the clock hook. Tests, not runtime authorization, need a separate fixture correction. |
| One inherited configuration fixture failure | Unchanged HEAD reproduces `test_configuration_factories_consume_non_default_operational_values`; its 320-s support / 1120-s candidate override violates the configured Qwen worker+request+cleanup budget. Validator correctly refuses. No deployment default changed to accommodate it. |
| Four skips | Linux fork inheritance unavailable on Windows; directory links unavailable; two approved FLUX tokenizer cases lack their project-local artifact. No downloads. |
| Fresh independent dual review | PM review step after this author handoff; not author self-review |

## Handoff

### Self-review and reproduction receipt

| Dimension | Checked result |
|---|---|
| Correctness / failure paths | Proposal-only parent, canonical one-ADD child, mismatch regressions, raw reply retention, caps and precise authority refusal |
| Authorization / evidence | Real F4 claim and registry, exact hashes/actor/IDs, parent rights/member rechecks, no durable transient use or overlay, exact v2 pin |
| Lifecycle / concurrency | Existing final synchronous B/L admission, post-encoding revocation, parent storage lease, bounded retention, child-end cleanup, inherited derived-output invalidation/drain |
| Configuration / platform | No new setting/default/profile; every changed value/behavior classified above. Native Windows only, canonical read-only environment; Linux/live boundaries explicit |
| Tests / docs / secrets | All requested importing files selected; three owned broad failures closed; twenty-three residuals classified; ten real test-body kills; no secret/model inspection or Git publication. Task-only documentation until acceptance |

Reproduction uses the canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -s -B`. `check.py` sets/validates the selected source, forward-slash pytest pythonpath, faulthandler and local scratch. Actual selections and calls:

```text
check.py -n 2 -q <76 exact paths in selection.txt> --junitxml=.tmp/a3fix1/broad.xml
check.py -n 2 -q tests/unit/test_support_deadline_completion.py tests/unit/test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values [HEAD src-copy]
check.py -n 2 -q <nine files: synthesized placement, candidate coordinator, reviewed placement, reviewed placement properties, auto execution, auto artifacts, correction jobs, JSON depth, JSON inventory indirection>
mutants.py [final copied-source 259-test control at -n 2, then ten focused -n 0 runs]
python -m ruff check --cache-dir .tmp/a3fix1/ruff-cache <21 changed Python paths>
python -m ruff format --check --cache-dir .tmp/a3fix1/ruff-cache <same paths>
python -m flake8 <same paths>
python -m mypy --cache-dir .tmp/a3fix1/mypy-cache src
git diff --check [GIT_OPTIONAL_LOCKS=0]
```

Recurring process finding: editing during a package-hash run invalidates its receipt even if it reports passes. Intermediate repair excluded; the final control/mutants used a frozen source copy and enforced 196-file equality. PM should fold this prevention rule into the owning lessons at acceptance; no historical source/evidence was rebound.

### Exact paths for one PM commit

Branch `r3-integration-20261008`; HEAD remains `eee5738e8878a11e7ce374260a3398030fa00765` (review-report-only successor of `59f5541`). No commit, staging, push or Git metadata-writing command.

```text
src/image_correction/auto_reference_artifacts.py
src/image_correction/auto_reference_execution.py
src/image_correction/auto_reference_stage.py
src/image_correction/auto_reference_synthesis.py
src/image_correction/candidate_coordinator.py
src/image_correction/correction_gate.py
src/image_correction/correction_jobs.py
src/image_correction/correction_production.py
src/image_correction/correction_review_operator.py
src/image_correction/requirement_runtime.py
src/image_correction/reviewed_authorizations.py
src/image_correction/reviewed_placement.py
tests/fixtures/r3_depth_inventory.json
tests/fixtures/reviewed-authorization-v2-a3-pin.json
tests/unit/test_a3_synthesized_placement.py
tests/unit/test_auto_reference_execution.py
tests/unit/test_auto_reference_synthesis.py
tests/unit/test_flux_correction_prompt_budget.py
tests/unit/test_r3_a3_merge.py
tests/unit/test_reviewed_authorization_bindings.py
tests/unit/test_reviewed_authorizations.py
tests/unit/test_reviewed_placement.py
tests/unit/test_reviewed_placement_properties.py
tasks/R3_A3_FIX_TASK.md
```

### Cleanup

All owned command sessions completed; no server started. Runtime fixtures close their owned composition. Final source-copy restoration checks passed; last owned mutant child PID is absent. Final whitespace check is empty; Git status contains exactly the 24 paths above.

**Automatic approval review rejected the guarded native PowerShell deletion of owned `.tmp/a3fix1` before execution, with `blocked by policy`.** No deletion, escalation or alternative deletion was attempted. **0 bytes reclaimed.** Read-only inventory: **11,364 files / 377,816,029 logical bytes retained**, zero reparse points and zero protected directories entered. Source copy, test basetemps/caches and raw XML/logs remain with the cited small reports. PM must perform the blocked cleanup; this is an explicit unmet handoff cleanup gate, not a clean-scratch claim.

- **Current status:** implementation READY for fresh PM delta reviews; cleanup BLOCKED by automatic approval review. No release/live qualification claim, unclassified test failure or surviving mutant.
- **What was already done:** authorized 180a/190c redesign, all tracked attack rows, configuration impact/audit, required importing selection, inherited-HEAD controls, final frozen delta, ten killed mutants and static checks.
- **What the next agent must do:** PM clean the retained owned scratch, obtain fresh dual delta reviews, resolve the eight inherited fixture residuals before canonical batch, run the sixteen environment-dependent cases there, update owning docs/lessons at acceptance, stage the exact paths above and run authorized CI/live qualification.
- **What must not be repeated:** parent reviews, historical evidence rebinding, full worktree suite, unrelated mutants, Git writes or copying parent reference bytes into child artifacts.

## Rules (decision 183, verbatim)

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.

# R3 audit fix C3/C4: hidden source defaults, source clamps, hard-wired providers, silent skips

Decisions 628-633. Branch `r3-afix-c34` from `r3-audit-fix` 1636b5f1. Owner: one Codex worker. Other clusters: A1, A2, C5/C6, C7 (see the brief); never edit their files.

## Brief header (decision 336)

The header and questions below preserve the approved Step 0 scout record. The PM subsequently authorized implementation in afix-c34-go; current results and unresolved post-research dependencies are in the implementation verification and handoff sections.

- **Goal:** close owned C3/C4 hidden-default, source-clamp, provider-selection and silent-skip findings for R-261, decisions 628-633, without weakening gates or duplicating another cluster's work.
- **Done check:** each assigned finding and owned sibling has a current source disposition and regression evidence; every changed operational setting has explicit validated profiles, override/refusal tests and literal classification. Independent acceptance remains with the PM.
- **Scope:** this turn changes only this task file. Subsequent code work is limited to the original assignment's owned source/configuration keys and tests. A1/A2 modules and their excluded `config.py` sections, `scripts/`, `tests/support/`, `tools/agent-workflow/` and PM documents remain outside ownership.
- **Run limit:** current assignment is a plan-only scout retry; save Step 0 and stop for PM review. No code/profile/test changes or test runs. No numeric wall-clock limit supplied; no installs, network, GPU, models, paid calls, detached children or Git writes.
- **Trivial:** no.

## Step 0 (decision 336; before any edit)

Post-approval ownership dependency discovered during caller research: making the sent-source resize filter configurable changes required `downscaled_png` arguments. Its caller `src/image_correction/auto_reference_access.py:606` belongs to the A1 reference/retrieval area, and no compatibility default is permitted. Stop that filter change here; PM must coordinate A1's configured caller. No signature/filter implementation has been changed. The independent composite-strategy defaults and source resolution floor can be fixed within C3/C4 ownership. The remaining hard-wired `SENT_SOURCE_RESAMPLE` is a recorded defect/dependency, not accepted merely because its old comment labels a digest-bound algorithm protocol-bound.

Post-approval gate ownership dependency: `test_config_key_effect.py::test_every_key_is_effective_or_explained` reports the two new keys at dataclass forwarding hops. Its reviewed consumer mappings live in C5/C6-owned `tests/support/config_effect_allowlist.py` / scanner support. Do not edit or bypass them. Supply downstream reads (`generation_jobs.py:224-226`, `correction_composition.py:640`) and tracked functional proof to that owner; the failing gate remains an acceptance blocker.

Post-research caller dependency: `scripts/qwen21_condition_size_compare.py:214` calls Qwen's private `_base_capabilities` and needs the required manifest declaration from its validated local profile. The initial constructor sweep missed this positional caller family; a unit caller reproduced a prompt-contract object being bound to the new boolean. Correct owned callers and make the new argument keyword-only; leave the script for C5/C6. No compatibility value or provider inference is added.

### 1. Unknowns and failure modes

- **Stale findings and unreviewed WIP:** the audit describes older commits; 1636b5f1 already contains several changes. Reapplying a retired-rule fix can undo model-based behavior or collide with A1/A2. Verify current source, callers and tests before treating an audit row as open or fixed.
- **Resume policy representation:** `MAX_RESUMES_BOUND` is already absent, while `configs/dev.yaml:1936` and `configs/linux-h200.yaml:1502` set `max_resumes_per_job: 2`. The requested configurable bound of 10 is not established by merely removing the source ceiling. Proposed representation needs PM review below.
- **Capability and evidence binding:** a new manifest declaration affects adapters, constructors, serialization, capability comparison and evidence hashes. A missing-field default or provider-name inference could exempt a backend. Source changes can stale qualification reports; never repin or fabricate passing evidence.
- **Missing stage obligations:** subset-flow rendering can omit a referenced document. Existing `check_stages` skips it; an active row with no executed checks also passes. Verify spec/callers, then refuse unresolved declared obligations instead of inventing subset semantics.
- **Classification uncertainty:** a source bound or broad catch is not automatically a defect. Read the full consumer path to distinguish deployment choices from actual wire/artifact/integrity limits and explicit unverified outcomes. Dump/digest omission can hide a value even after its constructor becomes required.
- **Ownership:** supporting fixes may reach another cluster's caller or helper. Stop the dependent change and name its exact path for PM routing; do not edit it. No required forbidden-file edit has yet been established because caller discovery is incomplete.
- **Tools:** the previous task-file writes failed with `Failed to write file D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-afix-c34\tasks\R3_AUDIT_FIX_C34_TASK.md`. PM now reports inherited permissions restored and explicitly authorizes this retry plus a `.tmp/c34-step0/STEP0.md` fallback. `rg` and named Read/Grep tools were unavailable; bounded PowerShell reads worked with read-router advisories. Node-repl was denied by the exact role allowlist and was not retried. Do not inspect private paths or repeat broad Git status traversal.

### 2. Ranked questions with proposed answers

1. **Resume bound representation:** should 10 be a separate configurable ceiling or replace the existing per-job count? **Proposed:** required `generation_pipeline.store.max_resumes_bound: 10` in every applicable committed profile, retaining each explicit `max_resumes_per_job` and validating it against that configured bound. Explicitly raised bound/count values above 10 must work without a source change. Confirm before implementation.
2. **Manifest contract:** approve a required provider-neutral capability declaration propagated from validated profile settings through applicable adapters? **Proposed:** require an explicit declaration, preserve manifest obligations of implementations that emit one, bind the declaration through existing capability/evidence checks, and reject absent/mismatched required manifests regardless of provider spelling. Choose the exact field/type after caller research; no permissive compatibility default.

3. **Post-research, unanswered: WP8 sample accounting.** Raising `quality_generations_per_row` needs more than unpinning the schema: receipts currently bind one candidate. Proposed conservative design: retain a separately bound receipt and verdict for every requested sample, count every call/latency, and select an explicit validated aggregation/pass policy without changing the existing gates. The aggregation semantics and receipt migration need PM direction; no silent best-of-N or ignored count is implemented.
4. **Post-research, unanswered: WP8 residency accounting.** `max_resident_heavy_models` is pinned to one and unread. Proposed: enforce a configured upper bound against actually owned model lifetimes with admission/refusal and cleanup tests; clarify how this binds the existing single-candidate evaluator and independent service scheduler. Merely accepting values above one while retaining an unread key is rejected. No residency semantics are assumed or GPU evidence claimed.

Model-only meaning, exact NFC quote binding, missing-value refusal, inclusion of agent tooling under its separate owner, and fail-closed stage checking are settled by the brief; do not ask them again. PM review of this plan is required by the explicit assignment and decision 336.

### 3. Plan with checkable finish line

1. **Inventory and research.** Read relevant source, all callers/serializers, assigned audit/classifier/raw rows and old-behavior tests; enumerate committed full profiles and overlays by content. Finish: every finding and owned sibling has current `file:line`, callers, profile/test dependencies and a disposition; forbidden dependencies are named for PM routing.
2. **Specify configuration and regressions.** Resolve the two PM questions; complete exact schema/profile paths before runtime editing; write tests for each remaining finding and verify existing WIP changes. Finish: each regression fails on an isolated pre-fix scratch copy; each operational key has a non-default override and missing/invalid refusal case.
3. **Fix the owned classes.** Remove hidden material defaults and policy clamps; implement the confirmed resume representation; replace provider-name selection with declared capability/configuration; refuse missing stage documents and unchecked active rows. Finish: every owned defect is fixed, settings reach consumers, semantic authority stays with the configured model/structured fields, and no other cluster's implementation is edited.
4. **Verify the delta.** Run the mandatory suites, changed-module import consumers, digest-pin suites and profile consumers through the test-slot limiter; focused scratch-only mutants, then applicable Ruff/mypy checks once. Finish: exact commands/results and red/green/mutant evidence recorded; no full suite, paid call or live-quality claim.
5. **Self-review and handoff.** Review correctness, failure paths, security/evidence binding, configuration, lifecycle, tests/docs and ownership. Update affected owned docs once at acceptance, coordinating shared documents with PM. Finish: row-by-row audit and literal classifications, all sibling dispositions, scoped diff/status, four handoff labels, owned scratch removed and no processes left running. PM owns independent review, integration and Git writes.

**Fail-closed allowlist invariant:** admit behavior only through explicitly validated profile values, declared capabilities and model-produced semantic fields. Missing/invalid settings, unresolved required documents, unchecked active obligations, unsupported capabilities and absent/mismatched required evidence refuse configuration/execution or remain explicitly unverified. Neither provider spelling nor a human-language word/regex rule grants authority. Quote integrity binds exact NFC text only; case/accent/confusable/token transformations cannot infer meaning. Preserve existing quality, attestation and pixel-integrity gates.

**Sibling sweep:** search owned source for defaulted keys beside required keys, `default_factory`, `get`/`getattr`/`or` fallbacks, dump/digest exclusions, `min`/`max` clamps, source `le=` ceilings, single-value policy Literals, provider/model-name branches, missing-file/document `continue`, broad exception-to-empty/success paths and semantic word/regex rules. Cross-check audit/classifier/raw rows and trace each result's callers; self-declared labels are not evidence. Record every site with `file:line`, concrete behavior, owner, disposition, proof/test and exactly one retained-literal class: `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only` or `defect`. Dispositions: fix; already changed/proof pending; retain with evidence; other owner/PM routing. Do not move semantic word rules into configuration. The completed site inventory is required before handoff; initial leads below are not that completed sweep.

## Task brief

- **Task name:** R3_AUDIT_FIX_C34; R-261; decisions 628-633.
- **Responsible role:** assigned C3/C4 implementer after PM approval; no subagents.
- **Task difficulty and assigned model:** multi-module configuration/evidence work; original assignment requests Codex Luna. Exact active model/effort was not independently verified; no session configuration changed.
- **Reasoning effort and reason:** inherited session setting; no unsupported effort claim.
- **Preloaded skills:** none applied; the exposed catalog has no config-audit/handoff-report entry. No external integration is introduced in this turn.
- **Current status:** approved implementation in progress; remaining checks/dependencies are recorded below.
- **What was already done:** prior turn read the template, startup indexes, platform/editor rules, lesson digest, PM workflow/policy, supplied verification/register and targeted audit/source regions; built/searched local recall; removed recall scratch. This retry records that work without rerunning it.
- **Expected output:** this saved Step 0 now; after approval, owned fixes and complete tests/configuration audit under the done check above.
- **Constraints and security cautions:** original scope and footer below; canonical venv read-only; no private-file access, network/GPU/paid calls, installs, detached processes, Git writes or PM-document edits.
- **What must not be repeated:** duplicate WIP fixes, forbidden-owner edits, source-cap relabeling as safety, semantic lexicons relocated to config, qualification claims based on CPU doubles or stale repinned reports.
- **Ignored evidence paths:** `.tmp/afix-input/PM-VERIFY.md`, `FIX-REGISTER.md`, `AUDIT-2026-11-08-FULL.md`, `unicode-review.md`, classifier `*-class.md`, raw `*.tsv`, and `wl-rows.md`. These supplied artifacts guide inventory; they do not qualify runtime behavior. No ignored local profiles or private run payloads were opened.

### Research required before code

- Trace every constructor, loader, composition/client/adapter caller and serializer/digest consumer for each changed value/rule; identify tests asserting the old behavior. Verify against this checkout, not historical line numbers.
- Enumerate every committed profile and overlay carrying affected blocks, resolving composition and required-versus-explicit-null semantics. Report keys that ignored local profiles will need without opening those files.
- Inspect the canonical venv's installed Pydantic version/source for required nullable fields, inheritance/defaults, validators and dump/schema behavior actually used. No network or installation is permitted.
- Trace manifest production/validation and capability/evidence hash scopes before selecting the capability field. Trace stage spec construction, selected-flow behavior and every `check_stages` caller before editing its failure path.
- Reuse applicable existing `docs/note/` evidence discovered by content and cite it here. Complete external API evidence before code; research remains incomplete at this plan gate.

### Configuration impact

No runtime/configuration value changes in this turn. The planned impact inventory follows; exact profile enumeration and proposed new field names must be finalized before any runtime edit.

| Area | Schema and profile source | Planned impact |
|---|---|---|
| Negation authority | `CorrectionReferencesSettings.negation_judgement`; applicable `correction.references` blocks | Verify explicit model/ledger route, absence of word-list default and dump/digest integrity; coordinate A1's retired-rule sections. |
| Preservation geometry | `CorrectionPreservationSettings.mask_dilation_px`, `.max_resolution`; applicable preservation-route blocks | Required explicit values; explicit null only where documented; sweep neighboring defaulted operational keys. |
| Correction handoff retries | `CorrectionStoreSettings`, `CorrectionStoreLimits`; `correction.store` | Verify required attempt/backoff settings propagate and have override/refusal coverage. |
| Generation recovery | `GenerationStoreSettings`, `GenerationStoreLimits`; `generation_pipeline.store` | PM-confirmed representation of configurable bound 10, required profile values, no source maximum. |
| Manifest capability | `EditorCapabilities`, profile capability constructors and supported adapters | Required provider-neutral declaration with bound provenance and no provider-name exemption. Exact path/type pending research. |
| Diagnostic support | `correction_composition` route settings and their profile source | Explicit diagnostic-support choice, removing Gemini-name bypass; exact configuration path pending caller trace. |
| Flow obligations | `FlowProfileSpec` stage checks; applicable `configs/vast/` specifications | Refuse absent required documents/keys, mismatched checks and unchecked active obligations; no permissive skip policy. |
| Qualification/pass policy | `QualificationCriteria`, Images Edit and sibling qualification consumers; WP8 settings/profiles | Verify existing configurable thresholds/ratio fixes; fix remaining owned policy pins while preserving committed gate values. |
| Additional audit leads | Curator PIN attempts, knowledge page limits, generation attestation defaults, vision strategy, resource floors and candidate-count bounds | Verify each lead's consumer/owner/class; add individual schema/profile/test rows for every actual change. |
| Other service dimensions | Existing model/artifact, provider/endpoint, device/dtype/topology, workers/batch/concurrency, inference/seed, retry/deadline, cache/temp/output and lifecycle profiles | No planned changes except those explicitly inventoried above. If research establishes additional impact, expand this inventory before editing; do not hide a material default. |

## Initial source inventory

Read-only evidence from the preceding discovery turn at checkout 1636b5f1; not completed regression evidence or the full sibling sweep.

| Finding | Current source / lead | Disposition and next check |
|---|---|---|
| P4-02/P7-F03 | `config.py:8540-8559`, `:8630`, `:14825-14826` | Word-list constant/mode not found in this module; explicit `ledger`/`vlm` already required. Verify profiles/callers/tests and digest omission; respect A1 ownership. |
| P3-F2 | `config.py:8271-8272` | Dilation already required; resolution still defaults to null. Fix remaining default and inspect siblings. |
| W2-P1-F4 | `correction_jobs.py:397-398`; `config.py:7467-7468` | Both handoff settings already required; propagation/profile/override/refusal proof pending. |
| W2-P1-F5 | `generation_jobs.py:208-222`, `:888`; `config.py:10125` | Source ceiling already removed; current profile count remains 2. Resolve configured-bound representation. |
| W2-P1-F6 | `correction_pipeline.py:2728`, `:2736-2738`; `editor_contracts.py:493-517` | Provider set still selects manifest checks; inspected capability fields have no corresponding declaration. Trace all constructors before change. |
| W2-P4 | `vast_flow_profile.py:1123-1125`, `:1137-1138` | Missing documents skipped; zero checked active row accepted. Test both failure classes and subset rendering. |
| W2-P3 reviewed-ledger lexicon | `reviewed_ledger.py:81-152`; Unicode review row 12; `n1-class.md:55` | Old cited region now contains wire parsers/schema. Full helper/caller sweep required; moved lines do not prove removal or correctness. |
| W2-P3 Images Edit thresholds | `images_edit_qualification.py:1139-1169` | Uses supplied `QualificationCriteria` fields already. Verify profile propagation and sibling validators. |
| W2-P3 WP8 thinking clamp | `wp8_contracts.py:588-591` | Former upper bound removed; finite/minimum validation remains. Verify non-default override/refusal and other policy Literals. |
| W2-P1-F7 | `correction_composition.py:373`, `:640-641` | Source bool default and Gemini-name override remain. Trace profile source; fix the policy class. |
| W2-P2-F06 | `knowledge_curator_import.py:140`, `:365` | Source PIN-attempt ceiling 10 remains. Trace profiles/callers; remove policy cap while retaining actual credential-integrity requirements. |
| Additional owned candidates | Full-audit lines `1251`, `1260`, `1436`, `1665`, `1741`, `1747`, `1754`, `1809-1810` | Verify generation attestation/defaults, candidate-count wire limit, knowledge pagination, broad catch/empty paths, parity/smoke thresholds, WP8 pins, resource floors and vision strategy. Audit leads alone are not confirmed defects. |

## PM plan approval

- PM read and approved Step 0: add required `generation_pipeline.store.max_resumes_bound` (10 in every applicable committed profile), retain explicit count (currently 2), validate count <= bound, and allow explicitly raised values above 10 without a source ceiling.
- Manifest capability approved: required `EditorCapabilities.reference_manifest_required: StrictBool`, supplied by explicit backend profile settings through adapters; no compatibility default, provider-name inference or evidence repinning. Constructors and exact configuration paths are inventoried before their runtime edits.
- A1 retired-rule sections (including negation judgement) and A2 placement configuration remain dependencies only; tools belong to C7. Existing evidence/digest pins that become stale are listed for PM rather than regenerated.

## Steps

- **Step 0:** assembled the template-based plan, source leads, ownership boundaries, questions and configuration impact; no implementation started.
- **Result:** pending PM review. Subsequent implementation steps receive two task-file lines each after approval.
- **Step 1 research in progress:** PM answers recorded; traced resume settings/store/runtime wiring and manifest consumers/constructors. No runtime edits yet.
- **Remaining research:** enumerate backend profile constructors, strict-field behavior, sibling sites and owned tests; route A1-owned test constructor dependencies to PM.
- **Step 1 evidence:** canonical interpreter/import origin confirmed; Pydantic 2.13.5 (`fields.py:746-752`) defines a required field as having neither a default nor a factory; PyYAML 6.0.3 used for tracked-profile inventory. `.tmp/c34/source-inventory.json` records constructors, profile blocks, default candidates and source-pattern sites.
- **Step 2 red run:** `tests/unit/test_r3_audit_c34.py`: 10 failed, 6 passed (7.19 s), `.tmp/c34/red.log`; curator failure includes an incorrect outer-profile fixture and is not yet a valid red proof. No runtime changes at this point.

### Finalized impact before the first runtime edit

| Setting | Schema / consumer / profile source | Validation and planned coverage |
|---|---|---|
| Resume bound | Required `GenerationStoreSettings.max_resumes_bound` and `GenerationStoreLimits.max_resumes_bound`; `generation_pipeline_runtime.build_generation_pipeline_service`; six profiles carrying `generation_pipeline.store` from the tracked inventory | Strict nonnegative integer; count <= bound; profile bound 10, existing count 2; above-10 override, zero boundary, missing/type/negative/excess refusals. |
| Resolution | Required nullable `CorrectionPreservationSettings.max_resolution`; existing preservation composition; all `correction.preservation.*` profiles | Existing resolution/domain and strategy validation retained; omission refused; explicit null and non-default transform tested. |
| Manifest requirement | Required `reference_manifest_required: StrictBool` in `EditorCapabilities`, `LocalEditorSettings`, runtime/adapter Gemini settings, runtime/adapter OpenAI Images settings and Images Edit capability evidence | Explicit backend keys under `editor.local`, `editor.local_services.*`, `editor.gemini`, `editor.openai_images`, `editor.openai_images_routes.*`; true for existing WeeLLM manifest-producing routes, false for other committed backends; strict missing/type refusal, non-default override and mismatch/order/hash tests. No evidence pin regeneration. |
| Manifest constructors | `editor_smoke:823`; `flux2_service_concurrency_smoke:418`; `gemini_editor:920`; `openai_images_editor:1765`; `private_flux_evaluation:301`; `qwen21_capacity_one:135`; `qwen21_qualification:2049,2911,2936`; Images Edit evidence constructors in `images_edit_qualification`, `images_edit_capacity_one_qualification`, `flux2_global_edit_qualification` | Propagate explicit backend setting or required helper argument at every constructor; request/result checks consume capability, not provider spelling. Existing full capability/evidence comparisons bind the new field. |
| Diagnostic support | Required `EditorServiceSelectionSettings.verify_with_diagnostic_support`; required `CorrectionEditorRoute` argument; Gemini/OpenAI route composition | Explicit `editor.services.*` profile flag; committed flags preserve existing behavior; remove provider-name bypass and source bool default; true/false provider-independent override and omission/type refusal. |
| Reference downscale | Required nullable `OpenAIImagesEditorSettings.reference_long_side` and `OpenAIImagesEditConfig.reference_long_side` | Existing consumer and validation retained; every applicable binding declares explicit value/null; missing and invalid refuse. |
| Curator PIN attempts | `CuratorImportProfile.pin_max_attempts`; configured PIN-authorizer caller; `knowledge_curator_import` profiles | Keep required positive integer, remove source ceiling; >10 override plus missing/type/negative refusal. Adjacent `stamp_asset_concept_kind` and `default_publisher` defaults are included in the sweep. |
| Stage obligations | Existing `FlowProfileSpec.stages[].checks`; `check_stages` and `render_all` | Missing document fails even when a sibling check passes; active empty rows refuse; no new operational parameter or weaker pass policy. |

The old required-declaration findings in negation judgement belong to A1's retired-rule section, and `GenerationCountGate`'s permissive count-attestation flag is an A2 count-path dependency (`generation_acceptance.py:257`). Record them without editing those sections.

### Sibling impact additions before their runtime edits

- `VisionSettings.server_strategy`: retain explicit null for externally managed topology, refuse null for managed local topology, remove all three `or "replicated"` fallbacks; committed managed profiles already name their strategy. Existing replica-port and resource validation remain.
- `LocalEditorSettings.resources`: remove the unconfigured 1 GiB VRAM / 4 GiB RAM floors and positive-reserve policy. Required profile budgets and the actual resource/lease/admission checks remain authoritative; committed budgets are unchanged. This makes no claim that a model fits a smaller budget.
- `TechnicalVerificationProfile`: require the three existing quality settings (`max_outside_support_change_ratio`, `max_protected_change_ratio`, `pixel_change_threshold`) at the composition boundary. The runtime constructor already propagates their explicit per-route profile values; owned unit constructors will do so too.
- `GenerationReferenceSendSettings.reference_long_side`: same nullable-default/dump-omission class as the editor binding; require explicit value/null and preserve it in serialized settings, including the two committed generation profiles that omitted it.
- Flow validation: check every declared obligation for the explicitly selected flow documents; report other-flow stages as `not_selected`, never checked/passed. A flow already marked `not_run` cannot yield verified stages. Direct `check_stages` remains strict when no narrower structural scope is supplied.
- WP8 W2-09: source pins still exist; retries have a real consumer in `wp8_evaluation.py:888`, but generation count/residency are known unread keys (`docs/note/R3-config-effect-findings.md:223-234`). A single row currently binds one candidate (`wp8_live.py:1630,1702`, `wp8_live_runtime.py:502`); multi-generation row semantics need PM routing rather than a silently accepted unused knob. Recall found the same note. The clarification tool was denied by the exact role allowlist; no retry. Keep the unresolved issue explicit while doing independent work.

## Completion report

- **Work completed:** approved owned runtime/profile/fixture fixes, regressions, isolated baseline proof, ten scratch mutants and scoped lint/type checks. The mandatory broad run finished with failures; authoritative delivery results and unresolved work are below.
- **Result and evidence:** the results below distinguish historical red proofs, superseded intermediate checks and current delta evidence. No provider/model/GPU evidence is claimed.
- **Important changes and reasons:** missing active configuration now refuses at the changed boundaries; route capabilities replace provider-name checks; missing declared stage obligations cannot pass.
- **Problems, risks and remaining work:** incomplete broad failure classification, unresolved WP8 accounting/residency semantics and A1-owned resampling caller. The remaining inventory leads are not a clean audit or accepted completion.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Who approves Step 0? | `tasks/AGENT_TASK_TEMPLATE.md`; `tasks/PM_WORKFLOW_RULES.md:19-23`; current explicit PM retry | Raw | Save plan and stop before code; this task waits for PM review. | documented |
| Which findings remain in current source? | Initial source inventory at checkout 1636b5f1; R2 `inventory-dispositions.json` and source chunks | Raw code, every original lead individually located | 783 source/default leads classified, C3 changes and excluded-owner defects distinguished. Acceptance requires the recorded regressions and routed integration. | source-verified |
| Is profile bound 10 already represented? | PM approval afix-c34-go; `generation_pipeline.store` in six applicable profiles; runtime/store consumers | Raw settings, validators, profile mappings and tests | Required bound 10 and existing count 2 are explicit; count <= configured bound, raised bound accepts counts above 10; missing/invalid refuses. | documented; source-verified; CPU experiment |
| What do supplied audits establish? | `.tmp/afix-input/PM-VERIFY.md`, `FIX-REGISTER.md`, targeted full-audit/classifier/Unicode rows | Raw, preceding turn | Historical findings, scope and research leads; not proof of current runtime behavior. | documented |
| What did recall find? | Worktree `tools/agent-workflow/recall.py`; preceding local build/search | Command output | Build indexed 242 files; broad query had no matches and query `629` found unrelated historical rows. Supplied decisions govern; no recall result was treated as new authority. | experiment |
| Which external API behavior is verified? | Canonical Pydantic 2.13.5 `fields.py:746-752,1169`; Pillow 12.3.0 `_version.py`, `Image.py:2329`; R2 `research-probe.log` | Installed raw source/signatures and limiter-run import-origin assertion | Required = no default/factory; resize accepts explicit resampling enum; configured RGB filter is checked against decoded pixels and provenance in Hypothesis regressions. | source-verified; CPU experiment |
| Does stored support wire bind the new ordinary SAM budget? | `reviewed_authorizations.py:242-254,285` installed checkout source; `SupportAssemblyRequest` fields | Raw dynamic schema construction and reconstruction | Every dataclass field is projected; required fields have no wire default, and reconstruction calls the validated dataclass. No manual A2 wire edit or old-receipt compatibility default is needed. | source-verified |

### Configuration audit

Implementation audit follows. Profile inventory: `.tmp/c34/profile-audit.json` validates 303 applicable blocks across 54 committed profiles, including preservation and candidate-policy blocks. These are applicable blocks, not a count of changed profiles. Tests below name tracked CPU regressions; required-suite acceptance failed and remains open. Historical pending annotations are superseded by Delivery status below. No live model or qualification claim is made.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Negation authority | `correction.references.negation_judgement` | Existing explicit ledger/VLM mode; A1 section excluded by PM | Existing applicable profiles | A1 dependency; no C3/C4 rewrite or evidence repin | configurable |
| Dilation | `correction.preservation.*.mask_dilation_px` | Required strict nonnegative integer in settings and strategy; baseline schema fix preserved | Existing preservation blocks | Missing/invalid refusal, route override 4; dilation-default mutant killed; strategy missing-argument red proved | configurable |
| Resolution | `correction.preservation.*.max_resolution` | Required nullable positive integer in settings/strategy; removed source floor 64, backend geometry still enforced | Existing explicit null/resolution values | Override 32 produces 32x24 geometry; missing/zero/negative/bool refusal; three composite red cases reproduced | configurable |
| Handoff attempts | `correction.store.handoff_max_attempts` | Required positive strict integer in settings/limits, baseline fix | Existing values retained | `test_handoff_retry_values_already_fixed_in_baseline_remain_explicit`: 17 override, missing/invalid refusal; pending final delta | configurable |
| Handoff backoff | `correction.store.handoff_retry_backoff_seconds` | Required finite positive float; `correction_runtime.py:2221-2222` passes both | Existing values retained | Same test: 0.125 override, missing/invalid refusal; pending final delta | configurable |
| Resume count | `generation_pipeline.store.max_resumes_per_job` | Strict nonnegative count <= configured bound in settings and limits | Six applicable profiles retain 2 | `test_resume_bound_is_required_and_has_no_source_ceiling`, property refusal test; wiring tuple test | configurable |
| Resume bound | `generation_pipeline.store.max_resumes_bound` | Required strict nonnegative integer; no source ceiling | All six applicable profiles explicitly 10 | Bound 31/count 27 override, missing and five invalid types/ranges refused; resume-bound mutant killed | configurable |
| Manifest declaration | `editor.gemini.reference_manifest_required`; `editor.local{,_services.*}.reference_manifest_required`; `editor.openai_images{,_routes.*}.reference_manifest_required` | Required StrictBool; profile -> adapter -> capability; OpenAI evidence identity and request capability checks bind it | Existing manifest-producing local/WeeLLM paths true; other paths false, explicit in every applicable block | `test_adapter_policy_flags_require_strict_explicit_profile_values`; strict missing/invalid and opposite-value overrides; adapter-evidence mismatch refusal | configurable |
| Manifest integrity | `EditorCapabilities.reference_manifest_required`, Images Edit capability evidence | Completed result must carry exact required manifest; optional claimed manifests also checked; no provider set | Capability/evidence constructors listed below | Three provider spellings including unseen provider, missing result manifest, correct/wrong claimed manifest; bypass mutant killed | protocol-bound |
| Diagnostic support | `editor.services.*.verify_with_diagnostic_support` | Required StrictBool, validated again at route boundary; no Gemini provider bypass | True for configured Gemini/OpenAI routes, false for project-editor routes | Strict profile flag test covers override/missing/invalid; existing composite/route tests cover transport propagation; broad results pending | configurable |
| Reference long side | `generation_pipeline.reference_send.reference_long_side`; OpenAI binding `reference_long_side` | Required nullable positive integer, retained null in dumps; no missing-field fallback | Applicable profiles retain existing sizes or explicit null | Existing `test_generation_reference_send` and OpenAI/config suites plus broad selection; final status pending | configurable |
| Technical ratio thresholds | `correction.technical_verification.*.{max_outside_support_change_ratio,max_protected_change_ratio}` | Existing finite [0,1] settings; composition dataclass now requires values | Existing committed thresholds retained | Required-field regression and existing technical/composite suites; initial threshold red proof captured | configurable |
| Technical pixel threshold | `correction.technical_verification.*.pixel_change_threshold` | Required strict byte-distance integer; composition boundary no default; byte domain 0..255 is a separate wire constraint | Existing committed values retained | Override 17, missing/256 refusal; technical/composite suites | configurable |
| Negative prompt | `editor.local{,_services.*}.negative_prompt` | Required nullable string; explicit null survives dumps; managed SDXL-only semantics preserved | Existing SDXL text unchanged, other bindings explicit null | Independent omission red; null dump regression; existing SDXL/config cases in selected suites | configurable |
| Preservation metric | `correction.technical_verification.*.preservation_metric` | Required nullable validated metric; calibration requirements preserved | Existing metric selections unchanged, other routes explicit null | Independent omission red; null dump regression; existing metric parameter/calibration tests selected | configurable |
| Fallback editor routes | `correction.candidate_policy.fallback_service_ids` | Required validated tuple, including explicit empty tuple in dumps; existing route identity/mode rules remain | All applicable base profiles already explicit; overlays inherit base | Missing-field red; secondary route override changes route_chain; overlap refused | configurable |
| Technical canvas width | `correction.technical_verification.*.fixed_canvas_width` | Required nullable positive integer; paired dimensions and configured pixel budget | Existing profile values retained | Dataclass required-field regression; geometry/config/composite suites selected | configurable |
| Technical canvas height | `correction.technical_verification.*.fixed_canvas_height` | Same, paired with width | Existing profile values retained | Same boundary/geometry suites | configurable |
| Stage obligations | Declared stage checks and explicit selected-flow document set | Every scoped obligation checked; missing documents, active zero checks and zero active obligations refuse; incomplete flow inputs => not_run/failing CLI | Existing Vast stage specs; count-only spec currently lacks scoped active checks and is correctly refused | Missing-doc property test, empty-stage test, explicit-scope tests, `test_vast_flow_profile`; count test supplies an explicit test-only stage to prove rendering separately | configurable declared obligations; exact comparison is protocol-bound |
| Curator PIN attempts | `knowledge_curator_import.pin_max_attempts` | Required positive integer, former source cap 10 removed | Existing committed number retained | Override 23; curator schema refusal suite; retry-ceiling mutant killed | configurable |
| Curator concept stamping | `knowledge_curator_import.stamp_asset_concept_kind` | Required StrictBool, hidden false removed | Existing profiles already explicit | Existing curator suite selected; final per-key result pending | configurable |
| Curator default publisher | `knowledge_curator_import.default_publisher` | Required nullable publisher setting, hidden null removed | Existing profiles already explicit | Existing curator suite selected; final per-key result pending | configurable |
| Managed VLM topology | `vision.server_strategy` | Managed-local refuses null; removed all three implicit replicated fallbacks; attached/external explicit null remains legitimate | Existing declared strategies retained | `test_managed_vision_requires_an_explicit_topology_strategy`, existing topology overrides/refusals | configurable |
| Editor VRAM budget | `editor.local*.resources.gpu_vram_budget_bytes` | Existing required positive per-GPU budgets; removed unconfigured 1 GiB floor from settings and evidence | Existing budgets unchanged | 512 MiB override, real admission remains; listener-floor mutant killed | configurable |
| Editor VRAM reserve | `editor.local*.resources.gpu_reserve_bytes` | Required nonnegative reserve; removed unconfigured positive floor in settings/evidence | Existing reserves unchanged | Explicit zero accepted, negative evidence reserve refused | configurable |
| Editor host RAM budget | `editor.local*.resources.ram_budget_bytes` | Required positive budget; removed unconfigured 4 GiB floor in settings/evidence | Existing budgets unchanged | 2 GiB accepted; zero evidence budget refused; no inference-fit claim | configurable |
| Knowledge public page size | `knowledge.api.public_page_size` | Positive strict integer <= configured record scan budget; endpoint Query default reads it | Existing committed values retained | 151 override; OpenAPI proves default 7 and configured maximum 17; baseline red 25 vs 7 | configurable |
| Knowledge retrieval default | `knowledge.api.public_retrieval_default_limit` | Positive strict integer <= configured maximum; removed 100 ceiling | Existing values retained | 201 override; existing cross-field refusal tests selected | configurable |
| Knowledge retrieval maximum | `knowledge.api.public_retrieval_max_limit` | Positive strict integer; retrieval endpoint refuses above configured maximum, no source 100 | Existing values retained | 301 override; existing actual endpoint-limit refusal tests selected | configurable |
| Knowledge public payload | `knowledge.api.public_max_payload_bytes` | Positive strict integer <= configured transport bounds, curation bound still cross-validated | Existing values retained | 512-byte override, missing/zero refusal; former 1024 floor red reproduced | configurable |
| Knowledge public timeout | `knowledge.api.public_request_timeout_ms` | Positive strict integer <= API request deadline; no source 100 ms floor | Existing values retained | 25 ms override; existing configured deadline refusal tests selected | configurable |
| Cache root | `paths.cache_root` | Required string, project containment enforced by resolver | Every runtime profile explicit, former empty/missing paths populated | Per-key omission test, existing path-containment/override suites | configurable |
| Temp root | `paths.temp_root` | Same containment/required rule | Same profile inventory | Same per-key omission and path suites | configurable |
| Output root | `paths.output_root` | Same containment/required rule | Same profile inventory | Same per-key omission and path suites | configurable |
| Model download permission | `model_setup.download_missing` | Required StrictBool; existing network/acquisition checks retained | Existing configured values retained | Per-key omission regression; existing model acquisition/config tests selected | configurable |
| Model network permission | `model_setup.allow_network` | Required StrictBool; no implicit permission choice | Existing configured values retained | Same omission/acquisition override/refusal suites | configurable |
| Model credential location | `model_setup.hf_token_file` | Required nullable path; no source credential-path default; never opened by worker | Existing configured values retained | Same omission/path refusal tests; no live credential test | configurable |
| Cloud permission | `policy.allow_cloud` | Required StrictBool; correction-capable root requires policy | Existing effective values made explicit | Per-key omission regression and existing cloud-policy tests selected | configurable |
| Pose permission | `policy.allow_pose_change` | Required StrictBool agrees with explicit grants | Existing values retained | Per-key omission plus grant agreement tests selected | configurable |
| Layout permission | `policy.allow_layout_change` | Required StrictBool agrees with explicit grants | Existing values retained | Same omission/grant tests | configurable |
| Placement approval | `policy.placement_approval` | Required review_required/approved_scope selection | Existing effective values explicit; A2 placement implementation untouched | Per-key omission; existing policy override/refusal tests selected | configurable |
| Same-size policy | `policy.require_same_size` | Required StrictBool | Existing effective true explicit | Per-key omission and existing preservation policy tests selected | configurable |
| Reference paste prohibition | `policy.reference_asset_paste` | Required StrictBool; true refused by explicit pixel-integrity invariant | Explicit false in profiles | Per-key omission plus existing forbidden-paste tests | safety-bound |
| Generated reinsertion prohibition | `policy.generated_region_reinsert` | Required StrictBool; true refused by same invariant | Explicit false in profiles | Same omission/forbidden-reinsertion tests | safety-bound |
| WP8 edit retries | `generation.images_edit_retries` in WP8 profile | Required nonnegative strict integer, matched against adapter transport retries | Existing `configs/evaluation/wp8.example.yaml` stays zero | Override 3, missing/five invalid refusals, old Literal red and retry-pin mutant killed | configurable |
| WP8 generation count | `generation.quality_generations_per_row` | Still Literal[1], no effective consumer/accounting beyond single-candidate receipt | Existing profile 1 | Not fixed: requires reviewed multiple-generation accounting semantics | defect |
| WP8 model residency cap | `resources.max_resident_heavy_models` | Still Literal[1], no effective residency-limit consumer | Existing profile 1 | Not fixed: requires residency enforcement/accounting semantics | defect |

**Not_run:** paid/provider/network/GPU/live model checks (forbidden), full suite (forbidden), CI/platform live checks and evidence regeneration/repinning (outside authorization). Required selected CPU suites are in progress, not passed. Later delta results do not convert an earlier failing broad snapshot into a passing result.

### Implementation verification (supersedes the Step 0 not_run paragraph)

- Environment: canonical Python 3.12.10, Pydantic 2.13.5, PyYAML 6.0.3; canonical pip 25.0.1. Import-origin assertion resolved `image_correction` to this worktree. Installed `pydantic/fields.py:746-752` confirms required = no default/factory. FastAPI's unresolved local annotation was reproduced against installed `fastapi/_compat/v2.py:336`; Query constraints now use evaluated defaults. All model/provider objects in unit evidence are labelled doubles, never live calls.
- Central red: `.tmp/c34/red.log` 10 failed/6 passed; the curator case there was malformed and excluded as proof. Corrected curator-only red: 1 failed. Central first green: 16 passed (5.82 s). Three sibling red tests (topology/resource floors/technical defaults): all failed before changes. Adjacent path/model/policy/canvas red: 4 failed. API infrastructure red: 6 failed (all returned 422); green: 6 passed. WP8 retries red: 1 failed on Literal[0]. Listener evidence floor red: 1 failed. Later targeted results: 115 passed for knowledge/central Query fixes; 258 passed for config/central fixtures after required-profile updates.
- Isolated HEAD baseline: `.tmp/c34/baseline-proof.log`, 4 failed/79 deselected (14.40 s). Two are intended pagination reds (100 ceiling and default 25 vs profile 7). Both generation artifact tests fail `artifact_unknown` on HEAD as well as the modified tree; only these two have experimentally proven baseline attribution. `.tmp/c34/red-reviewed-api.log`: sibling reviewed-execution binding infrastructure failure returns 422 on isolated HEAD (1 failed).
- Required broad selection: `.tmp/c34/select_tests.py` derives 648 tracked test paths from actual imports/config references and mandatory suite names; exact reasons/paths in `.tmp/c34/test-selection.json` and `.txt`. Foreground limiter invocation uses `-n 2`, absolute worktree source/basetemp and `--junitxml=.tmp/c34/required.xml`. It is running; many failures/errors are not yet classified. No full-suite invocation.
- Ruff, after fixing findings: `.tmp/c34/ruff-accepted.log`: `All checks passed!`. Exact `ruff format --check` output on that checked state: `70 files already formatted`. `.tmp/c34/mypy.log`: `pyproject.toml: note: unused section(s): module = ['surya.*']` and `Success: no issues found in 25 source files`. Subsequent test-only additions and any later runtime delta require their delta checks; these results are not claims about later bytes.
- Ten unique mutants ran on tracked-source scratch copies, never in place, through the canonical limiter. All were killed by focused pytest assertions (exit 1): resolution default (PID 9380), inverted resume bound (10004), manifest bypass (24596), missing-stage skip (11144), zero-check row (23268), curator cap (8996), listener floor (10184), WP8 retry pin (14064), handoff default (10476), dilation default (10636). Zero-check proof was strengthened with an empty active row beside a passing row and replayed (20880): semantic refusal failed, not only a diagnostic match. The runner stopped before mutant seven on its own replacement-pattern mismatch; corrected scratch logic ran only the two remaining mutants. Logs: `mutants-run.log`, `mutants-remaining.log`, `mutant-empty-stage-strengthened.log`, `mutant-handoff-default-run.log`, `mutant-dilation-default-run.log`. No crashes/hangs were retried away. Additional mutants are not_run: the ten representative mutants already cover the changed finding classes; tracked regressions cover the later adjacent constructor/floor/fallback fixes.
- Later delta evidence: serialization/config/jobs/central follow-up 383 passed (63.09 s); this supersedes the 98-failure intermediate delta whose required-null serializer and typed integrity double were fixed. Composite/route batch: 240 passed, one malformed new profile fixture failed on extra runtime-only fields; fixture corrected. Central/preservation follow-up: 124 passed, one old 64-pixel-floor expectation failed; rewritten as zero-dimension refusal. Targeted refusal follow-up: 6 passed (3.50 s). Central cases passed in the latter two runs; later fallback/override additions still require their own final delta.
- Exact latest completed format output before fallback edits: `76 files already formatted`; Ruff `All checks passed!`; mypy delta: `pyproject.toml: note: unused section(s): module = ['surya.*']`, `Success: no issues found in 3 source files`. These are checked states, not claims about later bytes. Scoped `git diff --check` passed before the latest task/test changes.
- Frozen-source gate selection (ten mandatory config/hash/JSON/digest suites): **755 passed, 1 failed, 2 skipped, 265.99 s**. Both skips are host-specific curator PIN checks: POSIX mode bits and unavailable symbolic links. `test_every_key_is_effective_or_explained` reports exactly two `ignored:hop-unread` keys: `EditorServiceSelectionSettings.verify_with_diagnostic_support` and `GenerationStoreSettings.max_resumes_bound`. Actual downstream reads are `correction_composition.py:640` and `generation_jobs.py:224-226`; schema/constructor refusal and route effect tests cover them. PM must route the consumer mapping review to C5/C6 (`tests/support/config_effect_allowlist.py` and related scanner mappings). Those files were not edited, no exemption was added, and this gate remains failed.
- Frozen-source fallback/config/central delta: **175 passed, 2 warnings, 17.96 s**. Existing non-default metric/negative-prompt selections and missing/invalid declarations are exercised. Frozen-source Ruff: `All checks passed!`; exact format output: `76 files already formatted`; mypy final config delta: `pyproject.toml: note: unused section(s): module = ['surya.*']`, `Success: no issues found in 1 source file`. Two later test-only effect additions receive their own Ruff/format checks; no later runtime edit.
- Denied tools: node-repl and async clarification were rejected by exact role allowlist in earlier turns; later clock tool was likewise rejected. CIM process query was denied (`HRESULT 0x80041003`, `Access denied`); no alternate process query or termination was attempted. Test slots were queued normally; no limiter bypass, lock removal, process-name stop, model/GPU/network/install operation or Git write.

### Verified sibling-site dispositions

Historical audit line numbers are retained in the initial inventory; these are inspected current sites. The machine source inventory is a set of leads, not a claim that every candidate has been reviewed.

| Class/site | Disposition and evidence |
|---|---|
| `config.py:1110-1122` paths/model setup; `:7175-7200` permission defaults | Fixed required active choices; explicit existing profile values; missing-field red and config/central green. Standalone correction-forbidden roles keep an inert internal policy object, while correction-capable roots refuse omission. |
| `config.py:8170-8175`, `correction_composition.py:68-73` technical thresholds/canvas | Fixed required settings and constructor parameters. `protected_mask_png` is optional request artifact data, not a deployment choice. Optional metric selection remains under inspection and is not declared clean by this row. |
| `config.py:8255-8256`; `correction_jobs.py:397-398`; `config.py:7451-7452`; `correction_runtime.py:2221-2222` | Dilation/handoff required in baseline, verified propagation; resolution hidden null removed here. No duplicate WIP rewrite. |
| `generation_jobs.py:209-223`; `config.py:10110-10116`; `generation_pipeline_runtime.py:2225-2226` | Required configured resume bound, passed through constructor; no constant ceiling; count <= configured bound. |
| `correction_pipeline.py:2730-2742`; `editor_contracts.py:512` | Removed provider-ID set; required capability plus exact manifest equality. Any claimed optional manifest also checked. |
| Manifest capability constructors: `editor_smoke.py:823`; `flux2_service_concurrency_smoke.py:418`; `gemini_editor.py:928`; `openai_images_editor.py:1749`; `private_flux_evaluation.py:301`; `qwen21_capacity_one.py:135`; `qwen21_qualification.py:2052,2916,2943` | All nine concrete constructors researched and supplied from validated profile settings; helper constructor signatures now require the value. Exact current field assignments are discoverable with `git grep -n reference_manifest_required -- src/image_correction`. |
| Manifest adapters/evidence: `gemini_editor.py:298-300,638,870,953`; `openai_images_editor.py:243,462,656,1514,1721,1782`; `external_openai_services.py:220`; `images_edit_qualification.py:3413`; `images_edit_capacity_one_qualification.py:356`; `flux2_global_edit_qualification.py:366` | Strict declaration propagates through adapters, evidence identity and result provenance. Missing/mismatched declaration refuses; no historical evidence rewritten. |
| `config.py:4419`; `correction_composition.py:370,389,640`; Gemini/OpenAI route composers | Fixed source false default/provider-name bypass; route flag from explicit selected service profile. |
| `vast_flow_profile.py:1107-1166,1390-1422` | Missing document and active zero-check refusal; explicit profile-declared flow scope, never successful-build scope. Incomplete flow => not_run; no zero-active success. Count-only flow without declared scoped checks now refuses and needs the count/spec owner to declare obligations. |
| `knowledge_curator_import.py:351,364,373` | Removed PIN attempt ceiling and two adjacent defaults; existing committed values retained. Publisher jurisdiction is optional record metadata, not a routing/pass choice. |
| `knowledge_api.py:240-246,305,1051,1218,1537,1762`; `config.py:6522-6526` | Removed source 100/25 and 1024-byte/100-ms floors; positive domains/configured cross-field budgets remain. Query defaults/maxima are profile-derived. |
| `config.py` managed-VLM topology methods; former WeeLLM RAM/VRAM floor validator; `openai_images_editor.py:214-220` | Removed implicit replicated fallback and both schema/evidence copies of material resource floors. Real resource admission/lease checks remain. |
| `correction_jobs_api.py:1239-1244,1285-1290,1323-1328,1372-1377,1404-1409,1454-1459,1494-1499,1560-1565,1602-1607,1641-1646,1684-1689` | Swept all 11 endpoint broad-exception-to-422 siblings. Expected ValueError/domain validation remains a refusal; unexpected infrastructure errors return fixed 500 and log exception type only. Plan-review stored integrity refusal retains existing 422 contract. Earlier background catches record failures/recovery state; they are not silent success. |
| `correction_api.py:374,428,470,492,812,831` | Capability/registry/runner failures report 503/500; cleanup catches keep physical work owned. The outer execution boundary now distinguishes ValueError validation from unexpected infrastructure failure (fixed redacted 500), proved by isolated HEAD red and central green. |
| `generation_jobs_api.py:404,448`; `knowledge_api.py:193,631` | Authentication catch refuses 401, generic generation error logs fixed 500. Knowledge catches join/cancel owned tasks and release admission; no success verdict is invented. |
| `reviewed_ledger.py:65-121,346-447,768-843` | Denial lexicon identifiers absent. Retained sets/regex are Unicode categories, exact JSON/XML syntax, structural member/locator IDs and typed failure enums. Recognition folding applies to structural `kind` names; source spans align by exact locator/start/end, not fuzzy quotation. Language meaning is read from checked model fields/second reader owned by A2. No semantic language table added. |
| `images_edit_qualification.py:1139-1169`; `sam3_parity.py:63,69,228,250`; `flux2_smoke.py`/`editor_smoke.py` qualification consumers | Audited hard thresholds already replaced in baseline by supplied criteria/fixture-plan settings; preserve gates, run their existing suites, no duplicate replacement or evidence repin. |
| `wp8_contracts.py:588-591`, `:507`; `wp8_evaluation.py:888-889` | Thinking ratio source upper clamp already removed in baseline. Retry pin removed here and actual consumer matched to profile. Other two WP8 pins remain defects, not safety exemptions; their acceptance is blocked pending real accounting semantics. |
| `generation_registry.py:55-60,660-661`; `image_generation.py` candidate index grammar | Retained actual parser bound derives from decimal digits addressable by the candidate route, with explicit refusal rather than truncation; this is protocol-bound, not an accepted relabeling of a deployment cap. |
| `config.py:14804-14810` handoff identity projection | Retry settings remain required and complete in profile dumps; only identity of a references-off configuration omits inert retry policy. Both keys are used by automatic-reference handoff only. A1 negation/reference identity projections are excluded ownership and remain a dependency. |
| `config.py:1176-1191` stage overrides; managed embedding optional fields; conditional editor evidence | Sparse structured overrides inherit explicit base settings; inactive backend fields/evidence data cannot open an unsupported route. Before/after validators require active operational fields. This is not evidence that every optional candidate in the machine inventory is clean. |
| A1/A2 config/module/test dependencies | Retired negation/rule, retrieval/variants/prompt/text/unicode/likeness/merged VLM and placement/count/requirement/planner code remains untouched. `generation_acceptance.py:255` permissive count-gate default belongs to A2. Fixture dependencies: `test_edit_compiler.py:84`, `test_reference_prompt_compiler.py:131` need the manifest declaration; `test_reviewed_placement_authority.py:350,353` need explicit route/technical values; `test_quantity_caps_messages.py:38,42` need explicit fallback tuples. No forbidden-owner test was changed. |
| `deterministic_composite.py:97-175`, `config.py` preservation resolution field | Strategy dilation/resolution constructor defaults removed; inert native-only constructor explicitly supplies zero/null. The source resolution floor 64 is removed from strategy, settings and provenance positive-domain validation. Profile composition already passes both values. Legacy optional provenance measurements remain artifact data, not active configuration. |
| `deterministic_composite.py:46,726,765`; `composite_transport.py:133,178,252`; A1 `auto_reference_access.py:606` | Fixed bicubic source filter is a retained defect, not protocol/safety-bound. Changing the helper signature needs A1's reference caller and independently configured filter/provenance binding; this affected fix is stopped at the ownership boundary. |
| `config.py:8084-8124` fallback routes | Hidden empty tuple and dump exclusion removed; required explicit tuple. All applicable committed base profiles already declare it. Existing route-chain validation remains. |

### Final routing-default sibling impact before edit

`CorrectionCandidatePolicySettings.fallback_service_ids` still silently chooses an empty route list and omits it from dumps. Make the existing tuple required and preserve explicit empty lists in dumps. Every applicable committed base profile already declares it; partial overlays inherit the explicit base. Existing route-chain validation and consumers remain unchanged. Research: `config.py:8084-8128,9345`; the existing route override/refusal tests are in `test_config_r1_edges.py:674-738`. Add a missing-field red proof before changing source; do not repin evidence whose settings identity changes.

Final composition sibling impact before edit: `TechnicalVerificationProfile.preservation_metric` still defaults to None beside the newly required quality fields. Require the nullable binding explicitly too. The sole runtime constructor (`correction_composition.py:330`) already passes the configured binding, so deployment behavior and profile values stay unchanged; owned unit constructors must supply explicit None and excluded-owner fixtures remain dependencies. Optional per-request `protected_mask_png` is image artifact data, not a metric selection. Add a constructor omission red before source edit; the earlier frozen-source checks do not cover this later constructor contract.

## Historical handoff (superseded by Delivery status)

- **Current status:** runtime/profile/fixture fixes implemented; bounded regression and audit work in progress. This is not an accepted completion.
- **What was already done:** approved manifest/bound design, source/caller/profile research, red-proof regressions, owned fixes and isolated baseline proof.
- **What the next agent must do:** finish required selected suites, mutation/lint/audit work; PM routes forbidden-owner dependencies and resolves WP8 row/residency protocol semantics.
- **What must not be repeated:** denied node-repl attempt, broad private-directory/Git traversal, guessed paths, duplicate WIP rewrites, or redundant same-byte checks without new evidence. Do not interpret planning audit rows as accepted evidence.

## Historical continuation record

### Implementation continuation (PM approval afix-c34-go)

Current status: implementation in progress; the plan-only status above is historical Step 0, not the current result. PM approved required `generation_pipeline.store.max_resumes_bound` (10 in all applicable profiles), provider-neutral required manifest declarations, ownership exclusions and no evidence repinning.

Step 1 — inspected installed Pydantic 2.13.5 (`fields.py:746-752`), all tracked YAML mappings, constructors and owned test fixtures; Python/import-origin probe used the canonical venv and worktree source through the test limiter.
Evidence — `.tmp/c34/research.py`, `.tmp/c34/source-inventory.json`; research is source inspection and labelled CPU doubles, never live model evidence.

Step 2 — added explicit resume bound, manifest capability/evidence binding, nullable resolution/reference sizing, diagnostic-support route policy; removed curator attempt ceiling, implicit managed-VLM strategy and editor RAM/VRAM floors. Updated applicable committed profiles and owned fixtures only.
Evidence — central red regressions failed before fixes; initial central green was 16 passed. Broader focused run: 804 passed, 25 failed, 2 skipped; failures are being resolved/classified, not accepted.

Step 3 — missing stage documents/zero active checks now refuse; explicit selected-flow scope derives from declared flow documents, never from successful builds. Incomplete selected flow inputs produce explicit not_run and a failing CLI result.
Evidence — missing-document and empty-stage red tests; selected-flow delta validation pending. No stage threshold or evidence digest was relaxed or regenerated.

Additional Configuration impact before the pagination sibling fix: existing `knowledge.api.public_page_size`, `public_retrieval_default_limit`, `public_retrieval_max_limit`, public payload/time budgets and `record_scan_limit` govern the API. Remove the false protocol ceiling of 100 and source pagination default 25; endpoint defaults use the explicit public page size and maximum uses the existing explicit scan budget. Positive domains and configured cross-field limits remain; no new deployment values are invented.

Additional impact before HTTP error sibling fix: no operational setting added. Unexpected correction job API failures must remain server failures (500), with a fixed redacted error code and exception type logged; expected validation/domain refusals retain their existing codes. Sweep every broad endpoint exception-to-422 handler, not only submit/status. No message or traceback payload is returned to clients.

Additional Configuration impact before adjacent-default fixes: `paths.{cache_root,temp_root,output_root}`, `model_setup.{download_missing,allow_network,hf_token_file}`, the explicit `policy` permissions/preservation fields and technical `fixed_canvas_{width,height}` must refuse omission at their configuration boundaries. Existing profile values are retained. Optional stage overrides remain sparse structured overrides of explicit base settings; absent evidence/component data is distinguished from an active operational choice. Standalone roles that forbid correction policy keep an inert internal value, never a selectable policy. WP8 Images Edit retry count becomes a required nonnegative integer, compared with the configured adapter transport retry count; the committed value stays zero.

Final sibling impact (delta after the broad-run source snapshot): local editor `negative_prompt` and technical `preservation_metric` become required nullable settings, including explicit null in dumps/profiles. Both omissions were reproduced independently before editing. Preserve all existing non-null selections; a nullable declaration does not enable a metric or negative prompt. The synchronous reviewed-execution outer error boundary receives the same 500-vs-422 distinction proved in isolated HEAD. The broad run started before these final sibling edits and is not by itself validation of these later bytes; final delta suites and gates must be distinguished explicitly.

Composite sibling impact before edits: `PreservationStrategy.mask_dilation_px/max_resolution` must be supplied explicitly by callers, as at the profile boundary. Remove the decision-35 source floor 64 from config, strategy and provenance range validation: positive dimensions plus configured `size_multiple`/backend geometry still refuse impossible canvases. Existing committed resolutions remain unchanged. Current provenance's optional legacy measurement fields are artifact data rather than missing active configuration. The separate fixed source resampling method cannot be completed without the A1 caller named in Step 0 and is left as a dependency.

Dependencies/unknowns: A1 retired-rule sections including negation judgement and A2 placement/count sections remain untouched. Other-owner constructor fixture dependencies are listed in `.tmp/c34/other-owner-test-dependencies.md`. WP8 retries have a real consumer, but `quality_generations_per_row` and `max_resident_heavy_models` are pinned and unread, while row receipts bind one candidate; accepting arbitrary values without implementing accounting would violate the configuration rule. A PM clarification attempt via the async tool was denied by its role allowlist; no answer is assumed, and independent fixes continue.

Check notes: the first focused selection named nonexistent `test_correction_composition.py`; no tests ran for that invocation. Corrected from actual tracked paths to `test_visual_composition.py`. Prevention: derive subsequent selections from tracked paths/content, never guessed filenames. Two generation artifact tests failed in A1 retrieval helpers; baseline proof is pending before assigning cause. No evidence pins have been edited.

Historical checkpoint only: the then-pending broad selection, Ruff/mypy and mutants subsequently ran; see Delivery status. No paid/network/GPU evidence, installation or Git write.

## Delivery status — R-261, not accepted completion

### PM routing continuation (2026-11-09; current work)

Step R2.1 — accepted PM decisions 1-7 without reopening Step 0. `reviewed_ledger.py` whole file/tests, planner measurement keys/validators and merged-only concept retirement regions are now excluded. Existing diff inspection finds no `reviewed_ledger.py` edits and no config planner-measurement or merged-only retirement hunks; no transferred hunk needs forwarding.
Evidence — `git diff -- src/image_correction/reviewed_ledger.py` empty; config hunk headers inspected. Canonical recall rebuilt/searched under `.tmp/c34-r2`, import origin and installed Pillow/Pydantic verified via the test limiter (`research-probe.log`).

Configuration impact before runtime edits: remove unsupported `resources.max_resident_heavy_models` and `generation.quality_generations_per_row` from WP8 schema/profile, explicitly refuse obsolete keys; no residency or aggregation semantics invented. Add required nullable `correction.preservation.<route>.source_resample` (`bilinear|bicubic|lanczos`, null only for native_only), forward it to `PreservationStrategy`, source/reference encoding and required composite provenance. Existing composite profiles explicitly choose bicubic; native profiles explicitly null. A raised/non-default filter must affect decoded transport pixels and provenance, missing/invalid declarations refuse, and filter/manifest mismatch refuses. Require explicit `--base-config` on the four rendered/comparison CLI commands; no fallback path. Gemini verifier regression must compare the selected explicit verification budget. C5/A1 callers remain coordinated dependencies; no compatibility default or evidence repinning.

Additional inventory impact before edits: the last Qwen helper must refuse a null `vision.server_strategy`; existing profiles already declare it. Remove the WP8 one-week runtime ceiling, keeping the existing required finite positive timeout/active/wall budgets and their cross-field ordering. FLUX backend/registry must use the existing explicit prompt budgets without a source 512 cap; the helper `limit` becomes required (A1 owns remaining shared token-contract caps and its prompt fixtures). `SamQuery.max_candidates` becomes required structured input, retaining the actual versioned collection bound; production callers already pass configured counts, while fixed smoke/test scenes need explicit query values. Make `RuntimeSettings.service_profile` a required nullable role: existing full profiles explicitly declare null, standalone profiles retain their selected role. Cold-start child owner release failure must raise instead of preserving a successful cycle; no new budget, timeout or cleanup policy is invented.

Test-slot queue note: six focused commands were submitted while the two shared slots were busy. Before changing the remaining targets, 484 current source files were captured into the isolated `.tmp/c34-r2/red-tree`; this preserves the vulnerable bytes for a genuine red replay even if a queued command later observes fixed bytes. Such a queued green is never labelled red proof. No limiter bypass, slot deletion, process query retry or foreign process termination.

Finish line for this continuation: each old inventory lead has an individually recorded current disposition/evidence/owner, the approved changes have red/green plus configured override/refusal proofs and scratch mutants, exact routed dependencies are split For A1/For A2/For C56, and targeted deltas/static checks/cleanup are recorded. No repeated broad two-hour run.

- **Current status:** substantial owned fixes are implemented, but C3/C4 is incomplete. The key-effect gate remains failed; remaining WP8 accounting, source-resampling ownership, CLI defaults and unclosed inventory leads prevent a clean configuration audit. No gate was relaxed.
- **What was already done:** required resume bound (10 in six applicable profiles, raised bounds supported); required provider-neutral manifest capability through adapters/evidence; required nullable and adjacent settings/dumps; source material floors/caps and broad exception-to-invalid-input mappings removed; missing Vast documents/active obligations refuse. Current Vast sibling fixes additionally refuse an unbuilt declared service document and return exit 2 for an incomplete render-arm result.
- **What the next agent must do:** PM routes the exact ownership dependencies below, resolves real WP8 multi-generation/residency accounting, completes every remaining source-inventory lead and its disposition, then verifies the integrated delta and required selections. This handoff does not authorize pin regeneration. Final acceptance and documentation integration remain PM work.
- **What must not be repeated:** do not reintroduce false permissions into partial overlays; do not repin qualification reports/digests, weaken attestation/reader gates, add scanner exemptions, assume every failed test predates C3/C4, rerun the two-hour selection before its known integration failures are addressed, or repeat denied operations.

### Final changes and self-review

The first profile migration incorrectly materialized six false permission values into eleven partial overlays, overriding explicit base permissions. This was an implementer defect. Two red inheritance regressions reproduced it; the eleven fragments now retain their HEAD policy mappings, and only complete policy mappings receive required values. Profile documentation explains validation after merge. New adapter helper parameters are keyword-only to preserve the existing optional prompt-contract argument position; callers were swept and owned callers corrected.

The fail-closed invariant remains: missing or invalid active profile settings refuse; completed editor results satisfy the declared manifest contract irrespective of provider name; every selected declared document and active obligation must be available and checked before verification can pass. Exact NFC/model evidence rules and other-owner semantic implementations were not replaced with word rules.

Self-review covered changed failure paths, null serialization, constructor propagation, configured overrides, evidence binding, provider-neutral checks, containment, lifecycle, platform behavior and owned fixture changes. It found and corrected overlay inheritance, positional helper binding and missing service-document siblings. It did **not** close all 166 configuration leads in `source-inventory.json`; that inventory is research, not a clean audit. No new live quality or performance claim is made.

### Actual validation and supersession

All behavioral checks used the canonical project interpreter through the canonical absolute `test_slot.py`, foreground, at most two workers. Source/import origin was asserted first. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `src` for `PYTHONPATH` and pytest `-o pythonpath`, absolute owned basetemp/TEMP/TMP, `ANTHROPIC_BASE_URL` unset. Commands and selectors are preserved in the scratch report/helper archive; all reports are labelled CPU tests/doubles, never live inference.

| Check/report in `.tmp/c34/` | Actual result | Scope/limit |
|---|---|---|
| `required.log`, `required.xml`, `test-selection.json/.txt` | 36,228 passed; 1,739 failed; 41 errors; 119 skipped; 7,660.36 s | 648 selected test paths, not the full suite. Started before later fixes; not final-byte acceptance. No blanket baseline attribution. |
| `gates-current.log` | 755 passed, 1 failed, 2 skipped | Config/hash/JSON/digest selection. Only key-effect scanner fails on two mappings; host POSIX/symlink skips. |
| `effect-delivery.log` | 1 failed, 36.07 s | Same two key-effect mappings still fail; never exempted. |
| `inheritance-delta.log` | 529 passed, 1 failed, 85.95 s | Central, generation/primary-arm/gaps/Gemini-edit/Flux delta after overlay fix. Gemini verifier budget expectation still differs; no assumption that it is baseline. |
| `policy-contract-delta.log` | 125 passed, 115 s | Tracked-config/g9b/WP8; configured retry 3 is consumed and mismatch refused. |
| `vfp-final.log` | 264 passed, 1 skipped, 40.51 s | Central plus Vast suite after final source fix; symlink unavailable. Final formatting changes whitespace only. |
| `serialization-delta.log`, `fallback-green.log` | 383 passed; 175 passed | Required nullable dump and explicit route fallback deltas. |
| `capability-effects.log`, `additional-import.log` | 6 passed; 15 passed | Real adapters with labelled fake transport, actual flag effects and additional import consumers. |
| `metric-binding-final.log` | 1,594 passed, 27 failed | Composition consumer selection. Later deltas supersede fixed owned constructor cases; remaining reader/placement/receipt dependencies are not bypassed. |
| `caller-delta.log`, `route-delta.log`, `constructor-delta.log` | 434 passed/38 failed/4 skipped; 17 passed/3 failed; 55 passed/2 failed | Intermediate owned helper/fixture errors subsequently corrected. C5 helper caller and A1/A2 stale-reader dependencies remain. |

Red proof additions: missing composition metric (1 failure), overlay inheritance (2 failures), render-arm `not_run` success (1 failure), missing declared service document (corrected valid `on` stage fixture: 1 failure, observed verified=True). Earlier red proofs and ten killed scratch mutants remain listed above. The initial missing-service test used an invalid `active` stage spelling and is not counted as proof; the corrected test is `vfp-document-red.log`.

The resolution-default mutant was killed before removal of the source resolution floor. Replaying that mutant against its later `ge=1` target is **not_run**: a scratch-runner edit was refused by the tool guard (`[IO.File]::WriteAllText: path argument 1 is not a literal string; ... the guard cannot tell what it writes`). No alternate edit/rewording of that refused operation was attempted. Ten unique earlier mutants are historical evidence, not a claim that this replay occurred.

Final required-selection rerun is **not_run**: known ownership/integration failures remain and the broad run already took over two hours. Exact later-node passes and still-unattributed failures are indexed in `required-triage.json`; a later passing node supersedes that historical failure only, never the rest of its module. No full suite, GPU, model/provider/network call, installation or CI execution.

### Open audit rows and ownership dependencies

| Site | Disposition / concrete next action |
|---|---|
| `tests/support/config_effect_allowlist.py` and consumer mapping scanner (C5/C6) | Key-effect gate reports unread hops for `EditorServiceSelectionSettings.verify_with_diagnostic_support` and `GenerationStoreSettings.max_resumes_bound`. Real consumers: `correction_composition.py:640`, `generation_jobs.py:224-226`, runtime forwarding. Functional/refusal tests pass; owner must map the actual consumption, not exempt the fields. |
| `scripts/qwen21_condition_size_compare.py:214` (C5/C6) | Supply required keyword `reference_manifest_required` to `_service_base_capabilities`; omitted declaration currently refuses. No compatibility default. |
| `auto_reference_access.py:606` (A1); owned `deterministic_composite.py:46,726,765` | Source-resample bicubic remains a defect. Need independently configured filter/provenance and A1 helper caller coordination; signature change stopped at ownership boundary. |
| `wp8_contracts.py:473,506`; WP8 receipt/evaluation consumers | `max_resident_heavy_models` and `quality_generations_per_row` remain pinned/unread defects. PM must decide multisample receipt/aggregation and actual residency enforcement; merely widening the schema would accept ignored choices. No value or pass policy invented. |
| `vast_flow_profile.py:1845,1874,1877` | Three CLI base-config source defaults remain open. Bootstrap/profile schema and C5 callers need coordinated explicit selection; not classified as protocol-bound. |
| `visual_composition.py:938-1006`; `test_gemini_edit_profiles.py:447` | Gemini test expects window budget 65,536; current composition reads explicit verification budget 1,048,576. This observation/verifier contract needs A2/PM disposition; no silent source fallback or test expectation rewrite. |
| A1/A2 constructor fixtures | `test_edit_compiler.py:84`, `test_reference_prompt_compiler.py:131`, `test_reviewed_placement_authority.py:350,353`, `test_quantity_caps_messages.py:38,42`; explicit new manifest/technical/route/fallback values required. Details in `other-owner-test-dependencies.md`. |
| A1/A2 reader/stamp/receipt consumers | Three OpenAI geometry paths now expose `StoreTransferSetupError: policy_stale`; production runtime double lacks `second_reader`; relation/placement fixtures contain older contracts. No restamping or digest repinning. Only the two isolated generation artifact failures have experimentally proven HEAD attribution. |
| `tests/fixture_cleanup.py:184-185` (shared test owner) | Shared fixture hard-wires project `.tmp/tests` despite task TEMP/basetemp. This environment-rule deviation was discovered late; do not claim every fixture stayed in `.tmp/c34`. Owner must make fixture root configurable. No foreign/shared fixture tree was manually deleted. |
| Remaining inventory leads | `source-inventory.json` preserves file/line leads; every still-unclassified site must be researched and closed. Existing classified sibling table above does not certify the entire owned tree. |

## Implementation history and integration research

### Integration conflict-resolution continuation (R-261)

PM explicitly waived a new Step 0 for the current `r3-audit-int` merge. Scope: resolve five conflict hunks in the three named test files, migrate A2 callers of the strict helpers, fix proven merge seams, run the scoped importer/mandatory/integration nodes, and report cross-owner defects. Git index/merge state remains PM-owned.

Configuration impact: **None for deployment settings**. This continuation changes labelled CPU test doubles and test inputs only; no runtime module, model/provider/device/resource/timeout/lifecycle choice or profile is changed. Count readings and negation quotations are explicit structured fixture inputs. Retained fixture numbers, code field names and expected failure messages are test-only/protocol identifiers, never a semantic word table.

Fail-closed invariant: no prompt-text lookup can manufacture a reading; an absent reading stays absent. Negative fixture declarations require a separately supplied exact quote; the excerpt is never a quote fallback. Historical fixtures without a declared model evaluation path remain rejected before planning.

Integration Step 1 — inspected both conflict sides, the shared-helper callers and the task-file integration dependencies; canonical recall build/search completed under `.tmp/c34-integration`.
Evidence — `recall-build.log`, `recall-search.log`, `importers.txt` and `polarity-callers.txt` preserve the scoped inventory. A `GIT_*` environment assignment was denied by the worker hook and was not retried; subsequent Git commands remain read-only without that assignment.

#### Integration findings

- **INT-C34-01 / P2 / cross-owner, source-verified:** `tests/unit/count_qualification_doubles.py:67,94-99` contains a prose-keyed `FIXTURE_READINGS` table and text lookup in `fixture_carrier_fields`. Read-only `git diff HEAD -- tests/unit/count_qualification_doubles.py` proves the table already exists at integration HEAD; A2 adds noun columns rather than creating this merge seam. Expected: callers supply readings by stable requirement ID. This is a real 629/630 violation, not an allowed fixture-table exemption; route its producer/caller migration to A2/C56 rather than conceal it in conflict resolution.
- **INT-C34-02 / P2 / cross-owner, source-verified:** `merged_vlm_contract.py:489` and `merged_vlm_service.py:489-491` still forward the three deleted planner measurement arguments. A2's `For A1` records the complete migration; A1 has not been merged. Do not restore retired settings or compatibility defaults.
- **INT-C34-03 / P2 / shared fixture migration:** `tests/unit/generation_acceptance_doubles.py:267`, `test_count_entities_plumbing.py:57`, `test_cloud_audit_features.py:89`, `test_count_source_english.py:225` and the complete `.tmp/c34-integration/field-caller-sites.txt` inventory retain stale `fielded_ledger`/`plan_readings` signatures. Supply tags, quote budget and readings by stable requirement ID; the existing prose-keyed `overrides` argument must not be restored. These pre-existing HEAD migration gaps are outside the five conflict hunks; route to A2/C56 with the pending test results.
- **INT-C34-04 / P2 / cross-owner, source-verified:** `generation_acceptance.py:880`, `visual_verifier.py:185` and `count_qualification.py:446,449` have the model-noun transport/qualification gap already recorded by A2. Never manufacture a noun or count reading from gold labels.
- **INT-C34-05 / residual source lead:** `tests/unit/test_reviewed_ledger_attempt3.py:661,665` still assigns an excerpt as a negation quote. This is separate from `with_fields`; route its explicit-quote migration to A2. A contextual read was blocked by the command guard and was not retried, so this row is a source-search lead, not a reproduced failing test.
- **INT-C34-06 / P2 / A1-C56 structured fixture callers, reproduced:** `test_auto_reference_synthesis.py:209` supplies removed `unsafe_texts`; `test_count_refs_538.py:114` and `test_auto_reference_keywords.py:45,53` supply removed `negative_texts`; `generation_polarity.py:170` refuses absent segment-ID verdict maps. Supply explicit field/requirement/segment IDs, never reconstruct these maps from prose. `model_ledger_fixtures.py:49` also refuses the old `scene` kind; migrate its caller's explicit model declarations rather than invent a semantic alias table.
- **INT-C34-07 / P2 / A2 constructor/settings fixtures, reproduced:** `test_relation_envelope.py:460`, `test_editor_placed_support.py:93`, `test_missing_object_placement.py:1632` omit required `SupportAssemblyRequest.sam_max_candidates`. `requirement_runtime.py:868` receives partial doubles without `requirement_planner`. These are the previously routed A2 fixture/authorization dependencies; provide the configured values and complete validated settings, never restore defaults. The full failing-node index identifies siblings.
- **INT-C34-08 / P2 / stale contract/evidence consumers, reproduced:** `test_relation_fields.py:91,157` and `test_clarification_contract.py:226` pin retired planner versions; `wp8_evaluation.py:1605`, `wp8_grounding.py:603` refuse stale C2 revisions; `model_text_contract.py:383` refuses stale reader policy; `reviewed_authorizations.py:2346` refuses changed stored bindings. PM/A1/A2/C56 must distinguish updated unit oracles from historical qualification/stamp evidence requiring fresh authorization. No digest, qualification report or reader stamp was repinned here.
- **INT-C34-09 / P2 / teardown ownership, reproduced:** the two `test_sqlite_provenance_contention_leaves_loop_available[False-stdlib/False-pysqlite3]` teardowns fail at `tests/conftest.py:414` with WinError 32 on `heartbeat.sqlite3`. Investigate handle ownership before teardown; do not suppress the cleanup failure. Their two parent trees were excluded from cleanup without retry; exact paths are in `cleanup-report.json`.

Integration Step 2 — resolved all five hunks using HEAD's strict contracts, retaining compatible A2 docstrings only; migrated count-reading and negation-quote callers, including generated graph fixtures with explicit quote metadata.
Integration Step 2 result — no positional production-double `reading_for(text)` caller remains; two deliberate refusal tests retain that invalid call, while `test_text_check.reading_for(index, outcome)` is a different API. Restored quotes are explicit inputs, never an excerpt fallback. The historical WP13 fixture loop now asserts refusal before planning.

Integration Step 3 — migrated all 13 `project_tmp.parents[2]` sites in nine test modules to the actual repository root, using the same resolved source-file provenance as `project_root` in `tests/conftest.py:372`; added the missing `Path` import. No fixture directory shape or root fallback was restored.
Integration Step 3 result — the exact JSON-depth integration node first reproduced `GeminiCallLedgerError: Gemini call ledger path is outside project storage` (1 failed, 3.66 s). The current importer selection includes that node; a green result is not yet available.

### Integration research and configuration audit

| Question | Raw source | Finding / evidence class |
|---|---|---|
| Which merge contract is authoritative? | Both conflict sides; PM integration brief; `field_readings.reading_for`, `generation_polarity.with_fields` | Explicit structured values and negative quote evidence only; source-verified |
| Where does the project root come from? | `tests/conftest.py:372`, `fixture_cleanup.fixture_root_scope`, all old-depth sites | The repository root is independent of configured basetemp depth; source-verified, causal red proof above |
| Which tests are required? | AST imports of changed modules; A2/C34/C56 task reports; prior approved `test-selection.json` | 184 files selected, including all 10 approved mandatory/digest-pin suites and all six C56 integration nodes; source-verified |

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override/refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Explicit count-reading fixture input | None: test double only | `CountReading` or explicit `None`; maps keyed by requirement ID | Explicit count fields in relative/SAM fixtures | Structured-reading/type/ID refusal tests and changed assembly/SAM cases pass in `selected`; positional-reader mutant killed | test-only |
| Explicit negative quote | None: test double only | Missing quote refuses for typed negatives and explicit negative polarity; production retains exact NFC binding | Per-call maps, explicit property-generator metadata | Expanded two-case `test_negative_quote_is_explicit_and_g4_binding_is_exact_nfc` passes; both missing-quote mutants killed | test-only |
| Fixture store project root | No deployment setting changed; actual source checkout, not inferred scratch depth | Existing storage containment remains enforced | Nine test modules; no profile edits | JSON-depth node fails before, passes in `selected` after | test-only |
| Historical WP13 case admission | None: test oracle only | Unlabelled historical cases explicitly refuse | Existing historical fixtures unchanged | Strict refusal test passes in `selected` and `delta` | test-only |
| SAM candidate count / SQLite busy timeout in fixtures | Existing runtime fields unchanged | Required constructor arguments supplied explicitly: query cap 1, busy timeout 5,000 ms | Synthetic request and invalid-role cases only | SAM version-contract node passes; all 12 invalid-role cases pass after reaching the intended validator | test-only |
| Qualification metadata/criteria in Qwen doubles | Existing validated `qualification` settings, no new key | Explicit required keyword; double asserts object identity; synthetic report double supplies current criteria | CPU comparison fixtures only; no evidence artifact changed | All 192 Qwen/comparison/importer tests pass, including both named C56 nodes | test-only |

### Integration execution record (historical progress; final result below)

Environment/origin: canonical `.venv`, worktree `src`, no user-site/bytecode, absolute `.tmp/c34-integration` TEMP/TMP/basetemp, `ANTHROPIC_BASE_URL` unset. The limiter-wrapped origin assertion passed. Recall build/search (`629 630 fixture structured reading negation quote`) completed; no settled decision was re-asked. No source/profile/evidence pin changed in this continuation.

The foreground command is canonical `python -B tools/agent-workflow/test_slot.py -- <canonical python> -B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/c34-integration/selected-temp --tb=short --junitxml=.tmp/c34-integration/selected.xml @.tmp/c34-integration/selected.txt`. Exact files/selection are in `selection.json` and `changed-python.json`; the log is `selected.log`. This is a CPU unit/mock-contract run, never live model evidence. It stopped reporting progress at 34% for nearly four minutes, then resumed. No aggregate result is available yet.

Owned limiter PID **11424**, recorded from canonical `slot-1.lock` with this worktree and start `2026-11-09T07:09:42`, exec session 50796. After approximately 15 minutes, `taskkill /PID 11424 /T /F` returned **`ERROR: Access denied`**; see `stopped-selected-processes.log`. It was not retried or replaced with another termination method. The process continued to 42%; no second pytest command was started. PM must handle termination if it does not finish naturally; do not clean the active scratch tree.

Other denial: the guard blocked a compound contextual-read command because `::|` made its called code unclassifiable. That read was not retried/reworded. The earlier denied `GIT_*` environment mutation was likewise not retried. No Git index/commit/merge writes occurred.

Static checks on the final 26-file Python delta passed: Ruff `All checks passed!`; exact formatter output **`26 files already formatted`**. Scoped `git diff --check -- tests tasks/R3_AUDIT_FIX_C34_TASK.md` passed. Actual markers (`<<<<<<<`, `>>>>>>>`, exact seven-equals separator) are absent across all requested roots. The brief's broader `=======` prefix pattern also matches old decorative/pytest-report separators; these historical reports were not rewritten to manufacture an empty search result. `rg` is unavailable, so scoped read-only Git searches supplied the equivalent inventories.

`not_run`: new scratch mutants (active two-worker run and unresolved stop denial); broad profiles sweep (no profiles changed in this continuation); A1 post-merge checks (A1 absent); full suite, model/provider/GPU/network/CI (not authorized). Prior R2 mutants/static results remain historical, not a substitute for integration validation. A generated caller patch initially confused UTF-8 AST byte offsets with character offsets; the AST preflight caught one malformed call before pytest, and that call was corrected explicitly. PM lesson: convert AST byte columns before source slicing.

**Current status (R2, supersedes earlier delivery):** owned implementation and profile migrations are prepared. The 1,061-node followup finished with 1,055 passes, four failures and two skips; both owned fixture failures were corrected and their exact two-node replay passed (5.42 s). Two C56 key-effect gate failures and the separately routed A1 interface mismatch remain. R-261 is not accepted or closed; every started foreground test command has completed.

**What was already done:** required resume/capability/preservation/geometry/operational configuration, source-clamp removal, fail-closed document and lifecycle paths, WP8 obsolete-key refusal, explicit Vast base arguments, source-filter pixel/provenance binding and complete 783-lead disposition inventory. Ordinary SAM caller plumbing and explicit retention inheritance corrected gaps in the first delta; no count/placement semantics or qualification evidence was changed.

**What the next agent must do:** integrate the exact A1/A2/C56 contracts in `.tmp/c34/other-owner-test-dependencies.md`, preserve failed gates, and perform delta acceptance after those owner changes. Review the shared support/operator budget-only hunks during integration. Documentation/evidence qualification beyond CPU contracts remains with PM acceptance.

**What must not be repeated:** no two-hour broad selection rerun, forbidden-owner edit, provider-name shortcut, nullable/default compatibility shim, gate exemption, evidence restamp/digest repin, secret/auth read, model/provider/GPU/network execution, Git write, foreign-process stop, slot-limit increase or retry of denied cleanup/process queries. Old malformed fixture failures are not red proof; old passing reports are not current integrated acceptance.

### R2 implementation and audit delta (authoritative over the earlier open-row table)

Step R2.2 — removed both unsupported WP8 keys and the source week ceiling; implemented required source-resample/profile/provenance binding, explicit runtime role, required Vast CLI base profile, required SAM candidate count and remaining Qwen topology refusal. Removed C3 FLUX backend/registry prompt ceiling/default copies; A1's token contract remains a separate integration dependency. Cold-start owner release errors now fail the cycle.
Evidence — first nine-module delta: 694 passed, 4 failed, 1 skipped (66.24 s). Four failures were old fixture expectations for serialized resize, removed WP8 fields and implicit CLI profile; all were corrected. Central new-feature first green: 15 passed. Later larger delta, isolated before-code replay and final-source followup completed; authoritative results are below. No two-hour selection rerun.

| Changed value/behavior | Validated field / declaration | Committed values / effect | Override and refusal evidence | Literal class |
|---|---|---|---|---|
| Source/reference resize filter | Required nullable `correction.preservation.<route>.source_resample`; required strategy member | Bicubic on every composite mapping, null on native-only; three implemented Pillow filters; encode and re-derive using selected value | Round2 missing/invalid cases; Hypothesis covers each filter through real settings/composition/PNG pixels/provenance and tampered binding refusal | configurable; enum/mapping names protocol-bound |
| Composite filter receipt | Required `CompositeProvenance.source_resample`, `CompositeResize.source_resample` | No source default or legacy compatibility value; result validates receipt-vs-resize filter and stored verification re-derives bytes | Pixel/provenance regression plus ignored/unbound-filter scratch mutants scheduled | artifact binding; required active choice comes from profile |
| Runtime role | Required nullable `RuntimeSettings.service_profile` | All applicable committed runtime profiles already explicitly declare null or their standalone role | Missing-field refusal; existing full/standalone config suites and committed-profile assertion | configurable |
| SAM query candidate budget | Required `SamQuery.max_candidates` | Existing production callers pass configured values; fixed smoke/test cases now explicitly supply their fixture count | Missing structured field regression; SAM schema/client/adapter/worker/service targeted selection | configurable structured input; maximum 128 follows the versioned bounded candidate collection, fixture 32 is test-only |
| Qwen managed topology | Existing required `vision.server_strategy` | Final helper no longer substitutes replicated | Missing-strategy regression uses a labelled valid base-config double; existing topology override/refusal suite | configurable |
| FLUX prompt count | Existing `prompt_max_tokens` / generator request token budget; helper `limit` now required | No C3 source 512 cap; source callers already pass configured counts | Backend 600-token configured limit forwarded to actual inference kwargs with labelled CPU pipeline/Torch doubles; missing helper limit refuses; A1 end-to-end token contract pending | configurable; synthetic 512 test budget is test-only |
| WP8 generation timeout | `generation.generation_timeout_seconds` | Required finite positive, committed value unchanged, no source week ceiling | 900000 override in round2; existing missing/nonfinite refusal tests | configurable |
| WP8 active runtime | `budget.total_active_runtime_seconds` | Required finite positive, committed value unchanged, no source week ceiling | 1000000 override in round2; existing missing/nonfinite/ordering refusals | configurable |
| WP8 wall runtime | `budget.total_wall_runtime_seconds` | Required finite positive and wall >= active, committed value unchanged, no source week ceiling | 2000000 override in round2; existing missing/nonfinite/ordering refusals | configurable |
| Ordinary SAM support budget | `correction.service.sam_max_candidates` / `SupportAssemblyRequest.sam_max_candidates` | Required 1..128 bounded wire input; 32 in 12 complete service profile mappings; all four operator constructors forward it | Missing/invalid profile and actual work-item override 7 regressions, caller fixtures and before-code probe | configurable; 128 is existing candidate wire collection bound |
| Retention inheritance/override | `correction.service.auto_reference_retention_interval_seconds` | Required nullable, dumped; null in 12 complete service mappings; existing configured-cadence inheritance unchanged | Missing/invalid/dump regression and existing 0.25/0.37 service lifecycle consumer tests | configurable |
| Unsupported WP8 controls | Removed `max_resident_heavy_models`, `quality_generations_per_row` | Removed from the only committed profile containing them; **unsupported until implemented** | Both old value 1 and arbitrary 2 explicitly refuse with obsolete-key explanation; no ignored accepted value | obsolete key names protocol-bound; not configuration choices anymore |
| Vast base configuration | Required `--base-config` for render, render-arm, comparison-spec and comparison-specs | No source-selected machine profile path | Per-command missing exit 2 and alternate explicit path parse | configurable explicit input |
| Cold-start owner release | Fixed `child_cleanup_failed` refusal code | A failed owner close cannot preserve a successful cycle | Direct labelled failing-owner regression; silent-release mutant scheduled | real lifecycle integrity; reason enum protocol-bound |
| Gemini verifier budget expectation | Existing `verification.max_response_bytes`, `verification.max_images` | Test reads the explicit selected committed verification settings, with no source/profile fallback | Gemini edit profile suite included in targeted delta | configurable; test-only expectation |

The R2 inventory report `.tmp/c34-r2/inventory-dispositions.json` contains **783 individually located rows** (617 source-pattern leads and 166 config-default leads), including ownership, original file:line/content, reason and current config declaration/line. Each lead has a disposition; excluded-owner defects remain explicit rather than being relabelled safe. Constructor/profile lists in the original inventory are supporting research data, not additional findings. This classification is source review, not live model/qualification evidence. Read the current status of an implementation against its targeted test report; `implemented-pending-validation` does not mean accepted.

### For A1

Exact signatures, required opaque transform/filter recording and prompt-budget dependencies are in `.tmp/c34/other-owner-test-dependencies.md#for-a1`. Mypy currently reports exactly the expected two integration errors: `composite_source_resample` is not yet a keyword of A1's `transformed_reference`, and its old algorithm Literal does not yet include `composite_source`. No type-ignore, Any adapter or silent bicubic fallback hides the mismatch. A1 must update registration/private re-derivation and its callers together; C3 does not read opaque bytes.

### For A2

See `.tmp/c34/other-owner-test-dependencies.md#for-a2` for placement/reader constructor and receipt work, including new explicit source filter fields in preservation fixtures. Newly transferred `reviewed_ledger.py` and planner measurement/retirement regions have no C3 hunks; they remain untouched. Stale reader/profile bindings continue to refuse.

### For C56

See `.tmp/c34/other-owner-test-dependencies.md#for-c56` for the exact two key-effect mappings, new filter consumption chain, required Qwen capability keyword and configurable fixture root. `scripts/vast/run_flow.sh:99-100` already forwards the explicit base profile; its dry-run display at line 97 should show the same argument. No Python script caller of these Vast CLI operations was found. No C56 script/support/helper was edited.

### R2 check limitations and corrections

R2.3 configuration impact (before the caller correction): `SamQuery.max_candidates` research was incomplete: `support_assembly._sam_work_item` still relied on the removed default for ordinary selections. Add required `correction.service.sam_max_candidates` (explicit 32, matching the former value, in every committed service mapping), forward it as required `SupportAssemblyRequest.sam_max_candidates`, and use it for ordinary queries. Preserve the existing configured plural overflow probe unchanged. Missing/invalid values refuse; a non-default structured budget must reach the actual work item. Reviewed authorization wire serialization belongs to A2 and must declare and bind the same required member; no old-wire default. Every constructor and fixture is inventoried before migration. This is an operational budget, classified configurable, with only the existing versioned candidate collection's 128 wire bound retained.

R2.3 research evidence: inspected `support_assembly.py:1740-1781`, its request dataclass, all four `correction_review_operator` constructors, the authorization wire reconstruction, all tracked `sam_timeout_seconds` callers, and the existing config/service/profile fixtures. The earlier claim that all production SAM callers were explicit was incorrect; the 50 failing nodes in `final-failures.json` exposed this gap. The frozen first final-delta report remains historical evidence and will not be overwritten.

R2.4 configuration impact (before correction): the inventory's conditional-boundary label for `CorrectionServiceSettings.auto_reference_retention_interval_seconds` was too broad. Its nullable inheritance choice must be explicit and dumped, rather than hidden by `default=None` / `exclude_if`. Make it required nullable and put null in all committed service mappings. Existing `correction_jobs_api.py:1818-1825` forwards the selected positive override or the separately configured reference-cleanup cadence; there is no invented cadence. Existing A1-owned override tests use 0.25/0.37 and larger finite values; add owned missing/invalid/dump regression. No A1 tests or retrieval code will be edited.

Several small queued commands named `*-red` eventually observed fixed bytes: they are green checks, not red proof. The isolated 484-source-file snapshot predates the six later source fixes and is used for the actual red replay. The initial Qwen test had an incomplete base-config double (five required fields missing); it is excluded as proof and the double was corrected. The first week-cap test used a nonexistent `budgets` key; it is excluded and corrected to `budget`. The new FLUX consumer test initially omitted precision ownership for its labelled Torch double; it now uses the existing configured-double ownership context and unloads its backend. None of these fixture failures was assigned to baseline or hidden by changing runtime gates.

Latest completed static checks before the fixture-only precision fix: Ruff `All checks passed!`, exact format output `101 files already formatted`; mypy reports only the two A1 interface integration errors (13 source files checked). Static delta recheck, actual final test results, mutant logs and cleanup are recorded at final handoff. Full original import/config/broad selection is not_run again by explicit PM instruction; only bounded targeted deltas are authorized for this continuation. No paid/provider/GPU or external-network execution is claimed.

### R2 final validation and self-review

Step R2.5 — completed the targeted final-source followup (1,055 passed, four failed, two skipped, 265.86 s), corrected its two owned fixture defects, and replayed those exact nodes (2 passed, 5.42 s). The only remaining pytest failures in this selection are C56's two key-effect gates: unread consumer mappings for diagnostic-support/resume-bound, and two obsolete WP8 allowlist rows. No gate was weakened.
Evidence — `.tmp/c34-r2/followup-failures.json` gives all four failures and their disposition; `.tmp/c34-r2/historical-final-triage.json` matches 73 of the earlier 75 failing/error nodes to later exact passes, a repaired collection, or the explicitly rewritten unsafe cleanup expectation. The two remaining historical nodes are the same C56 gates. The earlier 648-file run is historical, not current acceptance; its unrerun nodes are not declared baseline or resolved.

All eight R2 mutants are killed by the intended pixel/provenance/refusal/budget assertions (`mutants.json`, `late-mutants.json` and archived logs). Seven isolated late-fix before-code regressions fail for their intended missing-refusal/source-ceiling behavior; earlier source-filter/WP8/CLI red evidence and excluded malformed fixture inputs are indexed in `handoff-checks.md`. The old resolution-mutant replay remains **not_run** because its runner edit was guard-denied and was not retried; tracked resolution regressions passed. No unchanged mutant or broad suite was replayed merely to improve a count.

| Self-review dimension | Coverage / practical limit |
|---|---|
| Correctness and configuration | Required settings reach owned consumers; profile/override/omission/invalid tests and the final tracked-profile sweep pass. Each of the 783 inventory leads has a disposition; this does not certify excluded-owner defects. |
| Meaning and ownership | No user-language rule/list added. Model/structured-field authority retained. Ledger/planner/retired concept sections untouched; shared support/operator changes only forward/consume ordinary SAM budget, leaving count/placement policy unchanged. |
| Evidence and integrity | Filter choice binds real decoded PNG pixels and composite receipts; missing/mismatched required manifests and stale contracts refuse. No qualification report, digest or reader stamp was regenerated or repinned. A1 opaque transform interface remains an explicit type/integration failure. |
| Failure and lifecycle | Missing required documents, zero checked obligations and failed owned handle release refuse success. All started foreground commands completed naturally; no model/service was manually started and no foreign process was stopped. |
| Static checks | Full changed-Python Ruff passes, exact format output `108 files already formatted`; final fixture-only delta Ruff passes and `2 files already formatted`; final WP8 comment delta Ruff passes and `1 file already formatted`. Settings mypy passes (one file), support/operator mypy passes (two files); prior 13-source check retains exactly two A1 interface errors, not hidden with Any/type-ignore. Scoped `git diff --check` passes. |
| Acceptance and not_run | R-261 remains open for C56/A1/A2 integration. Repeating the full imports/configs/broad selection, live model/provider/GPU/network tests, CI and new qualification evidence are **not_run** under the explicit continuation limits. CPU doubles are not live evidence. |

R2 evidence archive: `.tmp/c34-r2/reports.zip` was CRC-verified: **235,897 bytes, 86 members**. Archived XML/log/helper paths above name archive members unless retained directly. Current inventory, exact-node triage, commands, mutant metadata and handoff index remain loose for PM review. R2 cleanup removed 20 owned directories, its recall database and 75 archived loose files; caches and red/mutant source copies are gone. See `.tmp/c34-r2/cleanup.json`.

R2 cleanup refused two complete test-temp trees before entering test-created secret-named directories: `final-temp/popen-gw1/test_stored_review_bundle_with1/.secrets` and `followup-temp/popen-gw0/test_stored_review_bundle_with1/.secrets`. Exact error prefix: `RuntimeError('refusing secret-named directory without reading it: ...')`; full absolute errors are in `cleanup.json`. Neither tree was retried or entered. The two earlier permission/link refusal cases below remain unchanged; shared `.tmp/tests` belongs to C56 and was not adopted.

Final scoped Git metadata: **147 tracked files changed**, plus this task file and the two new C34 regression modules; no stage, commit, reset, branch mutation or push. Only owned source/config/test paths were checked. No claim is made about unrelated processes or private-directory status.

- [x] Changes: R2 source/profile/fixture changes and required ordinary-SAM/retention declarations prepared; WP8 obsolete controls and CLI defaults are resolved. No Git write or evidence pin regeneration.
- [x] Checks: R2 historical larger delta had 2,786 passes, 74 failures, one collection error and four skips. Final-source followup: 1,055 passed, four failed, two skipped; both corrected fixture nodes then passed exactly (2 passed, 5.42 s). All eight R2 scratch mutants failed for the intended assertions/refusals. Latest two-file Ruff passes; exact format output `2 files already formatted` (earlier full delta: `108 files already formatted`; final WP8 comment-only delta: `1 file already formatted`). Settings/caller mypy pass; A1 integration type errors remain explicit.
- [x] Cleanup: all foreground sessions completed naturally. Prior delivery removed 29 scratch directories and retained two refusal cases below; R2 owned cleanup and archive results are recorded below. No foreign process, shared fixture tree or denied old cleanup target is adopted.
- [x] Remaining: A1 transform/token contract integration, C56 actual key-effect mappings/obsolete-row removal/callers, A2 excluded constructor/reader fixtures and integrated acceptance. R-261 remains open. Two R2 secret-named fixture trees and the two historical denied cleanup cases remain untouched.

### Previous-delivery archival notes (historical; R2 above is authoritative)

Final static checks: Ruff `All checks passed!`; exact `ruff format --check` output: `83 files already formatted`. Latest source delta mypy: `pyproject.toml: note: unused section(s): module = ['surya.*']` and `Success: no issues found in 1 source file`. Earlier full changed-source mypy checked 25 source files; later source deltas were checked separately. Scoped `git diff --check` passed. The final edit after these checks only updates this handoff.

The required-triage index conservatively groups duplicate class/name pairs: 1,777 historical failing/error node identities, 113 exact passes in reports completed after the broad report, and 1,664 without that narrow supersession proof. **1,664 is not a current unresolved-defect count**: many repaired deltas completed while the broad run was still active and are intentionally not inferred by this timestamp-only helper. Consult the actual delta reports and full historical findings index before attributing a failure. The remaining unattributed cases are not declared baseline.

Evidence storage: [reports.zip](../.tmp/c34/reports.zip) is a verified 1,494,502-byte archive containing 138 report/helper files (including complete JUnit/logs, red/mutant commands, failure index and triage). Small current logs, source/profile inventories, selected paths and other-owner dependencies remain directly in `.tmp/c34/`. The archive was verified before removing 123 archived working files and the owned recall database. Archived paths in historical sections name archive members where the loose file was removed.

Cleanup remaining, with exact observed errors:

- `.tmp/c34/policy-contract-delta`: `PermissionError: [WinError 5] Access is denied: 'D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.tmp\\worktrees\\r3-afix-c34\\.tmp\\c34\\policy-contract-delta\\popen-gw0\\test_helper_matches_the_glob_s0\\.git\\objects\\a8\\926a52d8dcba5c4386945476ab6a2ad008afd4'`. Partial cleanup stopped; no permission reset or alternate removal attempted.
- `.tmp/c34/required`: containment prewalk refused a test-created link/reparse point before deleting this tree (`RuntimeError: refusing link/reparse point`, `required/popen-gw0/test_scr_scrub_refuses_a_secre0/` fixture). No target traversal, inspection or alternate recursive removal attempted. Only immediate directory metadata was used to confirm the two remaining roots.

Git status: 122 tracked scoped files changed, plus untracked task handoff and `tests/unit/test_r3_audit_c34.py`; no commit/stage/reset/branch write. Git metadata also reported an unrelated deleted tracked private-directory README; it was not read, restored or adopted into this change. No server/service/model process remains from this worker; all started foreground commands completed naturally. The denied CIM query was not retried, so no claim is made about unrelated processes.

## Completion report — integration continuation (authoritative)

**Work completed:** all five conflict hunks keep HEAD's strict field/quote/refusal contracts; only compatible A2 docstrings were merged. Count callers changed in `test_count_relative`, `test_relative_count_method`, `test_sam_count_route`. Explicit quote callers/wrappers changed in `test_generation_{polarity_per_item,retrieval_attacks,negation_ledger,batch_e1b_pipeline,keyword_scripts,polarity_admission}`, `test_{missing_object_placement,planner_key_path,polarity_authority,count_removal}`. The expanded `test_c56_model_authority` proves both negative forms. Nine root-depth modules, the Qwen comparison doubles, SAM constructor and invalid-role fixture complete the pure merge seams. The complete 27-file list is `final-changed-python.json` in the archive. No runtime/profile bytes were edited by this continuation.

**Result and evidence (overlapping CPU unit/mock-contract runs, never summed as distinct tests):**

| Run | Actual result |
|---|---|
| Required/importer union, 184 files | 8,520 passed / 1,291 failed / 25 errors / 8 skipped, 2,902.96 s; all 10 approved mandatory/pin suites included |
| First targeted delta, including missing A2 quote/repair/segmentation files | 46 passed / 12 Qwen failures, 13.34 s; isolated the required-keyword seam |
| Final Qwen module plus two newly affected direct importers | **192 passed**, 33.92 s; no remaining comparison failure |
| Invalid role-limit fixture after supplying busy timeout | **12 passed**, 0.32 s |
| Three copied-tree mutants | **3 killed** by intended `DID NOT RAISE`: explicit negative quote, typed-negative excerpt fallback, positional prose reader |
| Static delta | Ruff `All checks passed!`; exact format output **`27 files already formatted`**. Final one-file timeout-fixture delta: `All checks passed!`, **`1 file already formatted`** |

All six C56 integration nodes pass; per-node run/status is in `.tmp/c34-integration/integration-result.json`. The final quote/refusal cases pass. The original union remains failed evidence: 26 specific old failures now have passing delta evidence, not a claimed all-green rerun. `failure-location-groups.json` indexes all 1,316 captured failing/error nodes into 230 code-location groups; these are indexing groups, not 230 independently proven defects. Remaining nodes stay open for owner triage. INT-C34-01–09 above identify concrete cross-owner blockers and one explicitly unconfirmed source lead.

**Evidence package:** `.tmp/c34-integration/evidence.zip`, 64 members, 636,672 bytes, CRC verified, SHA256 `4327c897543631548a0801e54439cf4cca5dd0ab7c92f5ce4d3af3f066327559`. It contains commands/environment, exact selections, full JUnit/logs, failure indexes, sweeps, source-copy mutant runner and outputs. Small retained indexes: `integration-result.json`, `evidence-manifest.json`, `cleanup-report.json`. Skills used: `.agents/skills/config-audit/SKILL.md`, `.agents/skills/handoff-report/SKILL.md`. The row-by-row audit above covers this test-only continuation; earlier runtime audits remain historical evidence.

**Cleanup and limitations:** all foreground runner/preparation/mutant commands exited. PID 11424 finished naturally at 07:58 after the denied termination attempt; there is no outstanding request to kill that stale PID. Cleanup removed **15,473** entries. It deliberately retained two prior WinError 32 trees, fifteen protected-name fixture parents and one redirect without entering/following them. No cleanup denial was retried. Previous R2 refused trees were untouched. No service/model run outside the CPU test harness and no paid/provider/GPU/external-network invocation was started. No Git writes; the three resolved-content files remain `UU` until PM stages them.

`not_run`: another broad union/full suite (known owner failures; explicit targeted-only instruction), configs sweep (no profile edit in this continuation), A1 post-merge verification (A1 absent), mypy (no runtime edit), live qualification/model/provider/GPU/CI (not authorized). Historical pins/stamps were not regenerated. The broad marker-prefix query still matches old decorative log separators; the actual conflict-marker query is empty. Scoped diff checks pass. Guard refusals and the corrected UTF-8 patch-generation lesson remain recorded above.

- **Current status:** REVIEWING — conflict contents and pure seams resolved; integration remains unaccepted.
- **What was already done:** six C56 nodes, A2 quote/repair delta, three mutants and final static checks pass; complete failed-union evidence retained.
- **What the next agent must do:** PM stages the three content-resolved files, merges A1, routes INT-C34-01–09 and remaining indexed failures, then verifies only affected deltas before acceptance.
- **What must not be repeated:** no prose-keyed tables, quote defaults, compatibility arguments, gate relaxation, qualification/digest repinning, broad rerun, denied termination/cleanup retry or stale-PID kill.

## Handoff — integration continuation

- **Current status:** REVIEWING — conflict contents and pure seams resolved; integration remains unaccepted.
- **What was already done:** six C56 nodes, A2 quote/repair delta, three mutants and final static checks pass; complete failed-union evidence retained.
- **What the next agent must do:** PM stages the three content-resolved files, merges A1, routes INT-C34-01–09 and remaining indexed failures, then verifies only affected deltas before acceptance.
- **What must not be repeated:** no prose-keyed tables, quote defaults, compatibility arguments, gate relaxation, qualification/digest repinning, broad rerun, denied termination/cleanup retry or stale-PID kill.

## Worker completion — A2 merge (historical)

- [x] Changes: five HEAD conflict hunks resolved; explicit count/quote callers and pure constructor/root/keyword seams fixed across 27 Python files; no runtime/profile edit.
- [x] Checks: failed union retained with exact counts; final deltas 192 and 12 passed; all six C56 integration nodes pass; three mutants killed; Ruff/diff/actual-marker checks pass.
- [x] Cleanup: foreground commands exited; 15,473 scratch entries removed; small verified archive retained; 18 protected/refused/redirect cases recorded without retry or traversal.
- [x] Remaining: A1 merge and cross-owner fixture/evidence migrations; indexed union failures and 18 cleanup cases need PM handling; Git staging/merge commit belongs to PM.

## A1 merge continuation — R-261 (2026-11-09)

PM waived Step 0 after A2 merge commit `36bc15bf`. Scope: resolve the five named A1 conflict files, preserve strict structured evidence/model authority and frozen pins, then produce an exact disjoint routing inventory from the prior 230 failure-location groups. No source/profile/qualification edits are planned. Configuration impact: **None for this worker delta**, because changes are test-fixture contracts and routing metadata; the incoming A1 merge changes committed profiles, so its configs-consumer selection is required. Do not rerun the old union.

Research: read both conflict sides, current fixture constructors and historical identity witnesses, and completed canonical recall build/search (`628 629 630 merge strict profile digest retirement`). Git index remains PM-owned. Five files are unmerged; A1 changed 31 configuration/example paths plus `configs/README.md`. Values pinned by either parent remain evidence, not targets to regenerate.

Step A1.1 — resolve conflicts using A1's current wire/authority shape and explicit structured fields/quotes; preserve both historical identity witnesses without changing their hashes.
Step A1.1 finish — syntax/import/caller checks and the real-marker inventory must be clean; incompatible frozen identity pins must remain visible failures rather than be repinned.

Step A1.2 — route each archived failure location by an explicit module-owner catalogue and give each affected test file one editing owner; record cross-owner reproduction dependencies separately.
Step A1.2 finish — verified all 230 groups / 1,316 events assigned once, all 98 current test files AST-parsed and assigned once, and four runnable file lists pairwise disjoint; INT-C34-01–09 each has one owner.

### Resolved hunks and callers

| File | Hunks | Chosen contract and disposition |
|---|---:|---|
| `tests/unit/test_auto_reference_off_golden.py` | 10 | HEAD's nine current pins unchanged; A1 historical identity witness retained. Compose A2 archived-field restoration with `retired_a1_payload` only for historical artifact reconstruction. No retired settings re-enter runtime constructors. Frozen pin mismatches remain visible. |
| `tests/unit/test_generation_keyword_scripts.py` | 1 | A1 model-authority fixture shape replaces the retired script-vocabulary/grammar shortcuts; only explicitly structured admission evidence remains. |
| `tests/unit/test_knowledge_curator_review.py` | 1 | Keep HEAD's explicit ledger helper and A1's labelled transfer service; both imports have real callers. Replace obsolete invalid attempt-count 11 with -1 and add an explicit profile override accepting 11. |
| `tests/unit/test_merged_vlm_plan_authority.py` | 1 | A1 wire/authority wins: structured tags cannot shortcut the model, missing model plans refuse, and coverage/atomic/nonvisual declarations are explicit. No compatibility arguments. |
| `tests/unit/test_prompt_enhancement_modes.py` | 1 | A1 planner payload fixture, explicit all-entity answers by segment ID. Move the negative-comparison case out of that all-entity helper into explicit entity/negative declarations with polarity, quote and dependency ID. No vocabulary or excerpt-default quote. |

Caller inventory: 12 actual direct-import test files plus the five resolved files (17 total), stored in evidence `selection.json` and `caller-references.txt`. A thirteenth textual reference in `test_qwen_prompt_preflight.py:400` is a comment, not an import. No changes to their source modules, profiles, qualification reports, stamps or hash values. Five paths remain `UU` in the Git index because staging belongs to the PM.

### Research evidence — A1 continuation

| Question | Primary evidence | Result |
|---|---|---|
| Which wire/authority shape survives? | Both index parents and current `merged_vlm_contract.py`, `requirement_ledger.py`, `prompt_enhancement.py`; conflict choices archived in `resolved-hunks.json` | A1's model-first payload shape plus explicit structured fixtures; no retired compiler authority. |
| What makes the negative fixture valid? | `requirement_ledger.py:1232` polarity field, dependent-kind contract, and real Pydantic 2.13 validation | Wire polarity is `negative`; the negative item needs its entity participant. Explicit quote `no` is supplied by the fixture. |
| Are pins preserved? | AST comparison of HEAD and resolved `EXPECTED_PROFILE_DIGESTS` in `final-inventory.json` | All nine values equal; actual identity failures are reported, not repinned. |
| Why does attempt count 11 pass? | Current configured pin-attempt policy and the failing old invalid-case regression | The source ceiling was retired. Existing zero/type/path refusals stay; -1 is invalid, 11 is accepted as an explicit profile value. Final curator file: 68 passed. |
| What is a routing owner? | Archived location paths and test module identities; explicit `owner-map.json` catalogue | No inference from exception prose. 21 location groups have cross-owner test dependencies; dependencies do not create duplicate file-edit ownership. |

### Configuration audit — A1 continuation

Configuration impact remains **None for this worker's runtime surface**: only five test files and this task document changed. The incoming A1 profile migration is separately owned by A1; its validity is not certified by conflict resolution.

| Surface / retained literal | Classification | Config / override / refusal evidence | Disposition |
|---|---|---|---|
| Runtime services, provider/model routes, resource budgets, defaults and limits | No new or changed worker runtime value | No runtime/profile edit; new-key override and missing-field tests are inapplicable for this delta | No new configurable surface. Existing integration failures remain open. |
| Structured fixture kinds, coverage fields, quote, participant IDs | `test-only` | Explicit negative comparison passes; old all-entity misuse failed before replacement. No text-keyed answers or inferred quote. | Pass. |
| Attempt-count 11 and invalid -1 | `test-only` exercising existing validated profile configuration | Final curator regression file: 68 passed, including override above retired ceiling and invalid refusal | Pass; no source ceiling restored. |
| Nine existing current profile pins and A1 historical artifact identities | `artifact-bound` | HEAD-to-resolved AST comparison passes; real digest assertions still fail on integrated profile bytes | Values preserved; integration evidence migration remains for PM/owner review. |
| Routing catalogue, owner IDs and node lists | `test-only` workflow metadata | 230/230 groups, 1,316 events, 98/98 files, AST validation, disjoint file ownership | Pass under the documented routing-format assumption below. |

### Checks and exact commands — A1 continuation

All execution was foreground, canonical project Python, `-B`, no user site, worktree `src` on `PYTHONPATH`, absolute worktree scratch/TEMP/TMP, `ANTHROPIC_BASE_URL` unset, and at most two pytest workers. Origin was asserted before testing. No provider, network, GPU, install or Git-write command ran.

Canonical command prefix: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -I .tmp/c34-integration-a1/run_tests.py`. Executed arguments were `--label LABEL --selection .tmp/c34-integration-a1/LABEL-selected.txt --workers 2 --maxfail N`; labels/N were `conflict/0`, `mandatory/0`, `profiles/10`, `delta/0`, `delta2/0`, `delta3/0`. Every expanded pytest argv, owned controller/child PID, duration and exit code is retained in the corresponding process JSON. Working directory is this task's worktree.

| Check | Actual result / scope |
|---|---|
| `conflict` (unit / labelled mock contracts) | 17 files: **817 passed, 133 failed** in 302.01 s. Five-file breakdown: golden 2 pass/60 fail; scripts 11 pass; curator 66 pass/1 fail; merged authority 13 pass; enhancement 38 pass/1 fail. Failures retained, not hidden. |
| `mandatory` (unit/config/artifact) | **755 passed, 2 skipped**, 2 warnings, 194.39 s. Includes `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and all seven selected pin suites. Skips: POSIX mode bits and unavailable symbolic-link privilege. |
| `profiles` (configs-consumer selection) | 384 additional disjoint files selected because incoming A1 changed profiles. Fail-fast result: **1,508 passed, 18 failed, 2 errors, 1 skipped**, 4 warnings, 260.39 s. Xdist stopped after its failure threshold; collection error appears twice in console and once in deduplicated JUnit. Remaining nodes are `not_run`, not a passing sweep. |
| Enhancement delta | Full file first gave 38 pass/1 fail (own invalid polarity enum); corrected enum then exposed missing dependent entity (1 fail). Final explicit entity/negative payload node **1 passed**, command elapsed 6.61 s. The other 38 cases were unchanged. Both failed attempts remain archived. |
| Curator final delta | Canonical limiter then canonical Python `-B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/c34-integration-a1-final/curator-temp --tb=short --junitxml=<worktree>/.tmp/c34-integration-a1-final/curator.xml @<worktree>/.tmp/c34-integration-a1-final/selection.txt`: **68 passed** in 31.46 s. Selection is the whole curator test file. |
| Ruff check | `python -B -m ruff check` on all five, then each changed delta: exact output `All checks passed!`. |
| Ruff final format | `python -B -m ruff format --check` on all five: exact result line **`5 files already formatted`**, exit 0. Final invocation also emitted `warning: Failed to write cache file` with `Access is denied. (os error 5)` for `.tmp/c34-integration-a1-final/ruff-cache/0.16.7/7757405054729031424`; concurrent Ruff calls shared that cache. No retry. |
| Diff / markers / pins | `git diff --check`: exit 0. Actual conflict marker query `^(<<<<<<<\|>>>>>>>\|=======$)` empty over requested roots. PM's broader prefix query still matches **152 historical separator lines under tasks/**; preserved reports were not rewritten to manufacture empty output. Nine HEAD pins unchanged. |
| Mutants / broad reruns / live checks | New mutants `not_run`: this continuation changes fixture contracts, not runtime decisions. Prior three mutation results remain historical evidence and were not replayed on unchanged targets. Old 184-file union, unrestricted A1 source-import union, remaining interrupted profile nodes and live checks `not_run`: PM requested targeted deltas/no broad repeat and prohibited live/network/GPU work. |

Final Ruff formatter output, verbatim:

```text
warning: Failed to write cache file `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-afix-c34/.tmp/c34-integration-a1-final/ruff-cache\0.16.7\7757405054729031424`: Access is denied. (os error 5)
5 files already formatted
```

Red-proof list: the original merged negative comparison returned `candidate_requirements_differ` because its helper declared entity; the explicit model negative fixture now passes. The old curator invalid case accepted 11; its corrected invalid -1 case plus an explicit above-ten override now pass. Frozen golden pin failures remain unaltered evidence. No regression was suppressed or qualification artifact regenerated.

### Routing and retained evidence

Required output: `.tmp/c34-integration/routing.md`; machine-readable companion `routing.json`; runnable disjoint lists `A1-tests.txt`, `A2-tests.txt`, `C34-tests.txt`, `C56-tests.txt` in the same directory.

| Owner | Historical groups | Events | Exclusive test files | Existing INT leads |
|---|---:|---:|---:|---|
| A1 | 62 | 302 | 21 | 02 |
| A2 | 136 | 756 | 56 | 04, 05, 07 |
| C34 | 17 | 44 | 16 | 08 |
| C56 | 15 | 214 | 5 | 01, 03, 06, 09 |

All group causes are explicitly **guesses** based on failing modules. The historical groups predate A1 and include already-fixed seams; they are not 230 proven current defects. Routing-format assumption: group ownership follows the failing module, while exclusive test-file editing follows the module tested; 21 groups therefore record cross-owner reproduction dependencies separately. The attempted asynchronous clarification was blocked by the PreToolUse exact-role allowlist, so no tool retry was made. The informational clock tool was likewise refused; neither refusal blocked the code work. PM should confirm this format when dispatching owners.

New evidence archive `.tmp/c34-integration/a1-evidence.zip`: 49 verified members, 5,571,932 bytes, SHA-256 `1961de4be38cf80ebbac21b349839ec3f69becbc79fb62a6090238a507c0d560`. Includes commands, selections, full failed logs/JUnit, routing catalogue, hunk decisions and static inventory. Final curator delta is retained separately as `a1-final-curator.log` / `.xml`; neither earlier archive was overwritten.

A later optional archive-log inspection using PowerShell `Add-Type` was blocked by PreToolUse: the guard could not identify what that code might write. No alternate inspection or retry followed. The earlier Python archive CRC/member/byte verification and manifest had already completed; the optional reinspection is `not_run`.

Cleanup: all foreground test commands exited naturally; no termination command ran in this continuation. Main scratch removed **3,602 entries**, final delta scratch removed **7 entries**, with no link traversal. One final Ruff-cache subtree remains untouched because of its recorded write refusal; see `a1-final-cleanup.json`. Older 18 protected/refused/redirect cleanup cases were not retried or traversed.

Lessons for PM: construct dependent model fixtures from the current wire schema before asserting semantic outcomes; the incorrect `negated` enum and missing participant caused two avoidable own failures. Give concurrent static tools separate cache paths or disable their caches; the shared Ruff cache caused a write warning. No source fallback or relaxed validation was used to fix either issue.

## Completion report — A1 merge

- **Current status:** REVIEWING — five content conflicts and two pure fixture seams resolved; routing complete; integrated branch still has real failed checks and is not accepted.
- **What was already done:** 14 hunks resolved; strict model/structured evidence retained; nine HEAD pins unchanged; mandatory 755 pass/2 skip; final authority/script tests pass, curator 68 pass, explicit negative delta 1 pass; all 230 historical groups and 98 files routed exactly once.
- **What the next agent must do:** PM stages/commits the five `UU` paths, confirms routing-file ownership format, then dispatches owner deltas from `routing.md` and current failed logs. Review profile/evidence identity mismatches without repinning to pass; complete interrupted affected checks after fixes. Handle retained cache and historical cleanup cases with the PM's permissions.
- **What must not be repeated:** no old union rerun, prose-keyed table, implicit quote, compatibility constructor, source ceiling, gate relaxation, pin/stamp regeneration, refused-tool/cache retry or stale-PID termination.

## Handoff — A1 merge

Authoritative context is the preceding completion report and the routing artefacts. Git remains `r3-audit-int` mid-merge; the worker performed no index/staging/commit operation. No source/config/profile change was added by this continuation.

- **Current status:** REVIEWING; conflict contents resolved, integration tests still failing.
- **What was already done:** strict 14-hunk resolution, exact disjoint routing and targeted verification/evidence preservation.
- **What the next agent must do:** PM handles Git and owner fix-round dispatch; owners reproduce only their affected deltas and dependencies.
- **What must not be repeated:** broad replay, implicit semantics/defaults, evidence repinning or refused operations.

## Worker completion

- [x] Changes: five conflict files resolved; explicit negative payload and pin-attempt override regressions repaired; task and exact routing artefacts written; source/profile/pins untouched.
- [x] Checks: 17-file baseline failures retained; mandatory 755 pass/2 skip; bounded profile result 1,508 pass/18 fail/2 error/1 skip; final curator 68 pass and negative node 1 pass; Ruff/diff and true-marker checks pass with the documented cache warning.
- [x] Cleanup: all started test commands ended; 3,609 scratch entries removed without links; verified evidence retained; one refused cache subtree and historical cleanup cases left explicitly recorded.
- [x] Remaining: PM staging/commit, routing-format confirmation and owner fixes for failed integration checks; interrupted profile nodes are not_run; no claim of integration acceptance.

## Agent brief footer (append verbatim to every brief; dec. 183)

A broken rule fails the handoff.

**Step 0 first (dec. 336):** unless the brief marks the task `trivial`, write the template's Step 0 in your task file, reply with it and stop for PM approval (read-only roles: atop the report, then continue). Then build step by step, two task-file lines per step.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` = worktree `src` (forward slashes); assert `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP`, `TMP`, scratch: absolute paths under `<worktree>/.tmp/<task>/` (no `..`); create nothing outside the project. No installs, GPU, models, downloads, provider or network calls unless the brief allows.
2. **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (the PM commits); or edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`, unless the brief names the file and the edit. Denied (permission/policy): report, do not retry or reword; your own malformed input (patch, syntax): fix it.
3. **No assumptions.** Verify library behaviour, defaults and file claims against installed source or primary docs; cite; label the rest assumptions. Ambiguous semantics, permissions, model identity: stop, ask.
4. **Report truthfully:** quote exact `ruff format --check` output; unrun tests/mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes** run on a scratch copy of the trees they need, never in place.
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` / `faulthandler.enable()`; **never** pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes/hangs, never retry them away.
7. **Leave nothing running:** stop every process you started.
8. **Clean up** scratch before handoff (keep small cited reports); never recurse through links/junctions.
9. **Configuration:** CLAUDE.md section 5 and the template's audit.
10. **Test slots (dec. 197):** run every pytest, mutant or probe command through the limiter (absolute paths): `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 4 test commands at once (limit file `.tmp/pm-state/test-slots/max`, else 2); never bypass it.
11. **Economy (dec. 244):** final reply about 10 short lines (details in task file; reviewers add the full findings index, dec. 353); small tool output (`pytest -q`, grep/tail; no whole files/diffs).
12. **Process safety:** stop only processes you started, by recorded PID, never by name or command line.
12a. **GPU for models (dec. 383):** allowed model work runs on the GPU via the profile's device setting, chunked with cool-down; GPU busy: wait or report, never fall back to CPU (CPU: tiny doubles, unit tests).
13. **Hooks:** obey `[ctx-nudge]`, `[loop-warning]`.
14. **Recall first (dec. 272, 299e):** before asking or deciding, `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`; never re-ask a settled point.
15. **Tools (dec. 353):** read with Read, search with Grep/Glob (scoped `path`); change tracked files only with Edit/Write (shell writes only under `.tmp/` (run logs: `runs/`); never `/tmp`, `$env:TEMP` or home); multi-line logic goes in a script file (no `python -c` newlines, stdin, heredocs); check `--help` before using a CLI; one state change per call, then verify it; identify files by content, never by number or existence.
16. **No word lists (dec. 576):** no natural-language word list or per-language rule in `src/` (any/mixed language); meaning from model output or structure. Propose the ambitious, experiment-proven design; name the narrow one dropped.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 F4 Attempt 1 — exact reviewed placement

## Acceptance

2026-10-04, decisions 113, 137 and 138: Attempt 1 code is accepted in CPU/source scope, pending the single final Opus integration review. The fresh Sol 6.1 review returned **READY** (seven independent probes and one killed reviewer mutant); the Gemini 3.8 review returned **READY**, with no blocking finding under decision 138. These are agent reviews under user delegation, not human image-quality acceptance.

PM fix **`6283edd`** explicitly refuses F4 decisions in `wp8_evaluation.parse_fork_packet`, adds its regression and retains a disabled placement profile in the legacy round-trip test. It closes an unchanged caller affected by the widened public parser return type; it does not relax F4 or W2 authority.

Residuals: semantic hypernym/synonym negation (decision 138b), self-consistent wrong visual counts, permanent placement-graph retention until a safe explicit reclamation operation exists, inherited test typing debt, and previously blocked author/reviewer scratch cleanup. All seven top evidence scopes require fresh qualification in the final GPU batch; no historical evidence is rebound.

**not_run:** GPU live, Linux live, CI, quality/performance and final Opus review (pending). Runtime suites/static/mutants are not rerun by this docs-only task; the recorded CPU results below remain their original evidence. No runtime, test, configuration, prompt-protocol or agent-rule change, network, install, commit or push is made. Configuration impact: none for this documentation delta; the row-by-row runtime audit and its tests below are retained without modification.

Acceptance documentation covers architecture, operator commands, profile settings, the historical placement audit, implementation notes, lesson and plan/status/snapshot. Relative links and the refrozen candidate manifest are checked after these edits; final command results are recorded in the acceptance validation below.

**Current status:** REVIEWING final integration; CPU code accepted. **What was already done:** exact-proposal implementation, independent READY reviews, PM fixes and one acceptance docs pass. **What the next agent must do:** final Opus review, PM integration/freeze and authorized seven-scope requalification/final GPU batch, then CI and release decisions. **What must not be repeated:** no editable approval, second authority path, spent-claim replay, stale-evidence rebind, unchanged mutant replay or cleanup workaround.

### Acceptance validation (documentation only)

- Command: canonical Python `-B .tmp/f4/docs-scratch/check_links.py`, with user-site/bytecode disabled and TMP/TEMP set to that owned project-local directory. Result: **11 documents, 714 relative links, bad 0**, including Markdown heading anchors. The validator was corrected to accept directory links; an existing B3 heading link in `configs/README.md` was repaired to include `-only`.
- Self-review: checked changed prose against proposal reconstruction, registry authority, operator packet/CLI, store retention and profile schemas; inspected the docs-only diff and retained the runtime audit without changing its evidence. `git diff --check` passed. No prompt protocol change, so `prompts/README.md` stays unchanged; AGENTS/CLAUDE stay unchanged.
- Cleanup: automatic approval review rejected contained native PowerShell removal of the one owned script and empty parent directory with **blocked by policy**, before execution. No alternate deletion tool or escalation was attempted. Reclaimed **0 bytes**; `.tmp/f4/docs-scratch/check_links.py` remains, excluded from candidate evidence. PM must remove it when policy permits. Prior author/reviewer scratch remains untouched.
- Manifest commands: canonical Python runs PM `refreeze.py <worktree> .tmp/f4/reports/candidate-manifest.json` with the three PM fix files and all 11 changed documents, then `verify_any.py <worktree> .tmp/f4/reports/candidate-manifest.json`. The manifest retains prior evidence entries and excludes its own hash and scratch. No release/live claim follows from integrity verification.
- Manifest result: **entries 143 bad 0**. Branch remains `f4-20261003`, HEAD `6283edd2dd038146cd28ed96e1e6c816cfe23b96`; the tracked delta contains only the 11 documents. No commit or push. This result entry is refrozen and verified again before handoff.
- Four labels: **Implementation:** CPU/source code accepted; docs complete. **Tests:** reused CPU evidence; documentation links pass; runtime/static/mutation reruns `not_run`. **Review:** Sol/Gemini READY, final Opus pending. **Release:** pending; GPU live, Linux live and CI `not_run`; documentation scratch cleanup blocked.

## Task brief

- Responsible role: implementation under PM delegation; Codex GPT-6 Astra, high effort; attempt 1 of 3, decision 135.
- Objective: execute only the human-accepted exact missing-object proposal through WP8 W2. Decision 137b permits accept/reject, never edits or a second approval mechanism.
- Base: `2e537b73a9543ad3df09363dc6c4a1eaef01f34a`; branch `f4-20261003`. No commit or push.
- Binding inputs: `R2_F4_REVIEWED_PLACEMENT_PLAN.md` sections 1–9, merged W2, C2/N1, and `.tmp/f4/F4_PREMORTEM_GEMINI38.md`. G1–G5 supersede the catalogue where its suggested fix is weaker or asks for semantic negation inference.
- Constraints: CPU only; no providers/network/models/GPU/install/credentials/junctions. Canonical environment read-only; owned caches under `.tmp/f4/scratch`; no broad repository suite.
- Skills applied: repository `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`. Independent review remains a PM gate.

### Configuration impact

The task template and the full plan section 6 impact were copied here before runtime edits. Before adding the only new setting, the impact was extended for `correction.review.placement_editor_seed`: validated nullable seed, explicit D/P/H values, non-default 37 consumption test. The former template/planning wording is replaced by this final audit, not treated as test evidence.

Schema owners: `PlacementPlanningSettings`, `RuntimeSettings.validate_placement_planning`, `CorrectionServiceSettings`, `CorrectionReviewSettings`, `CorrectionStoreSettings`, `CorrectionCandidatePolicySettings` in `config.py`; existing `CorrectionPolicy` and `PlacementLimits` mappings. New internal `CorrectionRuntimeSettings.max_metadata_bytes` consumes the existing service setting; it is not a new deployment default.

D=`configs/dev.yaml`; E=`configs/external-qwen.example.yaml`; P=`configs/services/correction.example.yaml`; H=`configs/linux-h200.yaml`. All retain `initial_placement_policy: review_required` / serialized `policy.placement_approval`. H declares the complete placement block, using P values. Enabled review-required planning now spends its configured bounded proposal call; accepting a proposal spends no further Qwen call. Null/disabled placement remains safe. No new TTL, model, device, endpoint, worker, cache or inference default.

## Design and implementation

W1: `observation_audit.py` exposes proposal-only eligibility using the existing C2 gates; `audit_service.py` retains the actual validated reply and original raw-response provenance. The ordinary result remains review-required with no executable edits. `correction_gate.py` carries typed pending evidence only from the actual Qwen service with a receipt. No live call was run in this attempt.

W2: `correction_jobs.py` schema 7 preserves the schema-6 generation/commit-token protections and adds append-only publication, decision, claim and dispatch records. Separate connections and barriers exercise each atomic race. One immutable decision reserves one fixed child; the first dispatch is spent even on failure, cancellation or uncertainty. Partial children cannot enter ordinary planning or be recovered as fresh work. The full retained F4 graph is excluded from automatic pruning to keep lineage resolvable; a future explicitly designed graph-retention operation is needed to reclaim it safely.

W3: `reviewed_placement.py` owns strict frozen proposal data, canonical hashes, typed artifact/media, original response bytes, source/config/ledger/request counterparts and C2 reconstruction. `PlacementPlanData` is nonexecutable. `placement_authority.py` holds a non-model, non-pickleable exact-class token guarded by a private sentinel. Only `ReviewedExecutionRegistry` resolves it after reading the immutable store. W2 v2 lineage identifies accepted placement separately from planner authorship; v1 canonical encoding remains unchanged. The accept/reject packet has only schema, proposal ID/hash and decision. No caller plan, regions, seed, reference or deadline is accepted. The operator derives support, builds the existing W2 fork, registers once through the existing reviewed registry, and queues that child.

W4: `support_assembly.py`, composer and the editor routes carry explicit in-process authority (the Gemini route currently ends an accepted placement as unsupported, because its request rename breaks the exact-request comparison; this fails closed), derive exact box masks, refuse dilation and post-assembly geometry changes, and revalidate just before dispatch. `candidate_coordinator.py` permits only the frozen first route and candidate ordinal zero. A rejected/failed candidate cannot obtain a fallback attempt. The inherited deadline is the minimum of the parent deadline and configured window; no review/fork/restart renews it. `cli.py` adds offline create-only proposal display and routes the existing fork command through the exact packet. Display includes source overlay, kept boxes, requirements, all negatives, hashes, route and expiry.

W5: updated D/E/P/H profiles, strict seed setting, bounded metadata/image reads and writes, exact source-closure inventories and tracked tests. Actual source-package hashes bind proposals; stale candidates must be rebuilt, never rebound. No prompt protocol change or new provider interface.

### G1–G5 closure

| Correction | Implementation and evidence |
|---|---|
| G1 | No authority field in any Pydantic/wire/context model. Registry-only sentinel token, exact plan hash/policy/edit/region/child/config/route binding and expiry. A roundtrip, forged dictionary, uninitialized object or imported manifest cannot grant authority. A authority tests and H strict-wire properties. |
| G2 | F4 fork loads only the durable typed proposal, verifies its canonical hash and C2 reconstruction. A packet carrying `reviewed_plan` refuses. P packet, rehashed original-acceptance and candidate reconstruction tests. |
| G3 | Region IDs/support recipes derive solely from the single frozen group; external registration/decision files cannot supply F4 support. P packet and A support/mask/dilation/transform tests. |
| G4 | Distinct PLACEMENT_PROPOSAL media/kind; PLACEMENT_RESPONSE binds raw bytes. Stopped-planning evidence alone cannot be a proposal. S wrong-kind and publication counterpart tests; P response corruption; gate malicious auditor test. |
| G5 | C2 reconstruction checks the target against every negative ledger entry again, independent of reply forbidden indices. G lexical-negative test. Offline review displays negatives and the hypernym residual. This is lexical overlap coverage, not semantic negation or visual-count truth. |

## Configuration audit

Aliases: P=`test_reviewed_placement.py`; H=`test_reviewed_placement_properties.py`; A=`test_reviewed_placement_authority.py`; S=`test_reviewed_placement_store.py`; G=`test_reviewed_placement_planning.py`; M=`test_missing_object_placement.py`; R=`test_correction_runtime.py`, all under `tests/unit/`. Shortened test names in this table have their normal `test_` prefix. Existing unchanged operational settings retain their schemas; rows describe the reused consuming boundary, not new configuration.

| Configuration path | Validation / consumption | Example / profile | Override or failure evidence | Literal class |
|---|---|---|---|---|
| `policy.placement_approval` | Closed enum; unchanged digest; exact registry grant needed under review-required | review_required in all; E default made explicit | P positive acceptance asserts unchanged policy; A candidate roundtrip refuses authority; M profiles serialization | configurable |
| `placement_planning` / `.enabled` | Nullable block, strict bool, explicit fields; enabled admits proposals only | true / true / true / true (H was null) | M without_placement_settings_no_call_is_made; profiles override false/null; G refused eligibility | configurable |
| `.max_placements_per_audit` | StrictInt pinned to 1, preserved finalize guard | 1 / 1 / 1 / 1 | M c2r4_h2_placement_capacity_is_pinned_to_one_object; A single-group refusal | safety-bound |
| `.max_added_instances` | StrictInt 1..8; validates visible/required/add count | 2 / 2 / 2 / 2 | P C05 cap3 executes; H c05_default_two_addition_cap_refuses; M added_instance_limit_follows_configuration | configurable |
| `.min_box_area_fraction` | StrictFloat >0, <max | .002 / .002 / .002 / .002 | M each_placement_setting_is_overridable_and_reaches_the_limits; size_bounds_follow_configuration | configurable |
| `.max_box_area_fraction` | StrictFloat <=1, >min | .25 / .25 / .25 / .25 | M each_placement_setting_is_overridable_and_reaches_the_limits; size_bounds_follow_configuration | configurable |
| `.max_occlusion_fraction` | Finite fraction [0,1], union coverage | .2 / .3 / .3 / .3 | M occlusion_and_scale_limits_follow_configuration; override mapping | configurable |
| `.min_host_contact_fraction` | Finite .1..1; same value in placement and SAM support | .2 / .2 / .2 / .2 | M the_configured_host_contact_is_applied_to_the_sam_host_mask; below-floor refusal | configurable |
| `.max_adjacency_gap_fraction` | Finite fraction [0,1] | .05 / .05 / .05 / .05 | M each_placement_setting_is_overridable_and_reaches_the_limits; placement geometry matrix | configurable |
| `.max_instance_scale_ratio` | Finite 1..100 | 3.0 / 3.0 / 3.0 / 3.0 | M occlusion_and_scale_limits_follow_configuration; override mapping | configurable |
| `.max_schema_repairs` | StrictInt 0..1; further bounded by shared extras | 1 / 1 / 1 / 1 | M no_repair_budget_routes_a_broken_reply_to_review; G repaired proposal retains validated payload | configurable |
| `.request_timeout_seconds` | Finite >0 <=600, <=vision; worst-case inside planning deadline | 90 / 120 / 60 / 60 | M service_spends_one_placement_call_with_its_own_timeout; client_timeout_override_can_only_shorten_the_configured_timeout | configurable |
| `policy.max_extra_vlm_calls` | Existing strict bounded policy; repairs share budget | Preserve each selected profile's explicit value | M no_repair_budget_routes_a_broken_reply_to_review; P accept executes with no planner rerun | configurable |
| `correction.service.job_timeout_seconds` | Existing finite validated timeout; stored parent and capped child deadline | D/P 2400; H 4800; E has no correction service | R configuration_factories_consume_non_default_operational_values; P exact inherited deadline; S expired_claim_and_config_drift_refuse | configurable |
| `correction.service.planning_timeout_seconds` | Existing finite stage cap and placement worst-case validator | Retain D/P/H; E uses its validated vision call cap | R runtime_settings_reject_invalid_operational_overrides; M profile timeout cross-field validation | configurable |
| `correction.service.support_timeout_seconds` | Existing support cap, clipped to remaining job time | Retain D/P/H; E not a correction host | R configuration_factories_consume_non_default_operational_values; M configured SAM contact; A exact support authority | configurable |
| `correction.service.candidate_timeout_seconds` | Existing stage cap, clipped to remaining approved deadline | Retain D/P/H | R configuration_factories_consume_non_default_operational_values; coordinator deadline cleanup tests; S spent dispatch | configurable |
| `correction.review.mode` | Existing mode cannot bypass F4 human decision | Retain D/P/H | Unchanged mode schema. P reject/no decision cannot obtain child; H full W2 lifecycle; F4 requires registry decision independently of mode | configurable |
| `correction.candidate_policy.mode` | Preserve selected config; F4 permit narrows to one attempt | Retain D/P/H; no hidden policy rewrite | Unchanged mode schema. S dispatch_race_and_fallback_never_rearms; candidate coordinator existing ordered-route regressions | configurable |
| `correction.candidate_policy.ordered_service_ids` | Selected route/capability bound before review | Retain explicit route list | A support_refuses_cross_child_config_route_seed_and_region; actual selected config digest check; existing W2 route variants | configurable |
| `correction.store.database_path` | Existing project containment/link checks | Retain selected D/P/H locations | R configuration_factories_consume_non_default_operational_values; S separate-store peers; live junction test not_run | configurable |
| `correction.store.artifact_root` | Existing ownership/containment and immutable bytes | Retain selected D/P/H locations | R configuration_factories_consume_non_default_operational_values; S wrong_artifact_kind_cannot_be_published_as_proposal; P retained graph | configurable |
| `correction.store.max_transaction_records` | New atomic operations account for every inserted event/index | Retain explicit profile values | S claim_transaction_capacity_is_atomic_and_existing_key_cannot_hijack | configurable |
| `correction.service.max_metadata_bytes` | Bound proposal/decision streaming reads and encoded writes; retain any tighter W2 protocol bound | Retain explicit D/P/H; E does not host durable review | P t13_proposal_metadata_limit_refuses_before_reading_payload; t11_configured_metadata_bound_reaches_pending_write; R byte-bound fixture | configurable |
| `correction.service.max_image_bytes` | Bound source/support byte reads before hashing/decoding | Retain explicit D/P/H | P t13_image_bounds_refuse_before_support_allocation (max_image_bytes) | configurable |
| `correction.service.max_image_pixels` | Validate source canvas and derived support allocation | Retain explicit D/P/H | P t13_image_bounds_refuse_before_support_allocation (max_image_pixels) | configurable |
| `correction.review.placement_editor_seed` | StrictInt or null; 0..MAX_SEED; config digest, proposal and exact support compare | D/P/H explicit null (provider-selected); E has no correction host | P publication_uses_configured_seed_and_original_response_bytes; t01_t05 C02 dispatch seed37; seed_setting_rejects_invalid_values | configurable |

Other deployment dimensions remain validated by the selected full profile and bound by its digest: model family/variant/task/format, provider and endpoint, devices/dtype/RAM/VRAM, workers/concurrency/batch, steps/guidance/strength, existing inference seeds, directories and lifecycle. F4 introduces no alternative defaults. Host SAM provenance must be explicitly available; external SAM without pinned provenance refuses. References, arbitrary masks and mixed existing edits are unsupported for this F4 path. Those are explicit capability refusals, not fallback or permission expansion.

Literal inventory: configuration values and nullable seed are **configurable**; schema/media versions, enum/reason identifiers, canonical hash domain separators, SHA-256 length, coordinate grid and 1MiB codec ceiling are **protocol-bound**; frozen model/proposal/source/plan/support identities are **artifact-bound**; exact class/sentinel, one group/decision/child/dispatch, closed state allowlists, deadline minimum, no retries/fallback, no dilation, host IoU/contact floors and evidence-retention dependency are **safety-bound**; fixture geometry/timestamps/seeds/counters and mutation selections are **test-only**. Offline HTML styling is fixed protocol presentation, not model geometry or permission. No retained runtime literal is intentionally classified as defect. Hidden source defaults were checked against profiles; the seed default null is documented and explicit in correction profiles.

## Test plan and evidence

| Plan row | Tracked implementation / evidence class |
|---|---|
| T01 | P exact accept/reject, real store/registry/W2/support and labelled candidate result double. Same bytes execute once; replay refuses. |
| T02 | H every-schema-field/nested mutation property plus P original-acceptance rehashed-field rejection and candidate reconstruction. A full-lineage leaf inventory. |
| T03 | H store lifecycle and full W2 generated lifecycle machines; S atomic replay/cancel/restart guards. `ci` is derandomized. |
| T04 | H strict wire, Unicode, duplicate keys, nonfinite, bool/int and naive clock siblings; retained M closed-alphabet properties. |
| T05 | P C02 one footprint; C05 three footprints under cap3; H default cap2 refuses C05; G all-negatives revalidation. Actual case requirement text with synthetic image/receipt, not original-image E2E. |
| T06 | Registry and A actor/child/route/config/seed binding; P full frozen field and original-response corruption; existing reviewed-authorization binding regressions. |
| T07 | Shared C2 geometry/ownership/occlusion/kept evidence, A exact mask/SAM support, P C2 re-entry. |
| T08 | S real separate SQLite connections with barriers at decision/claim/dispatch; H lifecycle; P failed-fork settlement and ordinary-planning refusal. No sleeps as synchronization. |
| T09 | P equal/after deadline; A monotonic expiry; S chronology/config/deadline; inherited runtime deadline/cleanup tests. |
| T10 | P closed packet; A no added permission/dilation/transform; S one dispatch/no fallback; existing route and candidate verification regressions. |
| T11 | Configuration table above, D/E/P/H loading/serialization, seed37 and bounds. Live junction checks excluded. |
| T12 | W2 v1 regression; P v1 F4 refusal; full expected lineage model comparison, including receipt/semantic digest/output/failure codes and deterministic lineage ID. |
| T13 | Exact import closures and missing-member rejection; bounded proposal/source reads, typed pending evidence, distinct candidate verification and acceptance. |

Reports are under `.tmp/f4/reports/`. All runtime tests are Windows CPU unit/mock_contract or replay evidence. No GPU/cloud/quality/performance result is implied.

- Initial bounded planning regression: 3,623 passed (`planning-checks.json`); W2 regression: 325 passed (`w2-regression.txt`).
- Bounded WP8/W2/F4 batch: 1,189 passed, 3 failed, 1 deselected (`final-focused-tests.txt`). The three failures were two old WP8 call-count expectations and a now-inconsistent metadata/total-byte fixture. Fix-only rerun plus gate module: 31 passed (`final-delta-tests.txt`). The subsequent gate provenance module: 29 passed (`gate-provenance-tests.txt`). Do not relabel the original red batch as a single green run.
- Final F4/W2/source-boundary batch: **281 passed in 166.89s** (`final-f4-tests.txt`). Command: canonical Python `-m pytest -p no:cacheprovider --basetemp .tmp/f4/scratch/main/f4-final-freeze --hypothesis-profile=ci tests/unit/test_reviewed_placement.py tests/unit/test_reviewed_placement_authority.py tests/unit/test_reviewed_placement_store.py tests/unit/test_reviewed_placement_properties.py tests/unit/test_reviewed_placement_planning.py tests/unit/test_reviewed_plan_lineage.py tests/unit/test_reviewed_fork.py tests/unit/test_correction_gate.py tests/unit/test_evidence_hash_scopes.py -q --tb=short`.
- Ruff check, format and flake8: **41 changed Python files pass**. Strict mypy win32/Linux: **24 runtime + 6 new test/helper files pass**. Broader all-41-files mypy: **210 errors in 10 existing test files** on each platform; not an all-files pass. Exact commands/file lists/results: `final-static.json`; baseline comparison is recorded separately in the final addendum.
- The explicit junction-creation WP8 test is deselected because the assignment forbids junctions. No full repository suite.

Exact environment: canonical `.venv/Scripts/python.exe`, Python3.12.10; pip25.0.1, pytest9.1.1, Hypothesis6.168.3, pydantic2.13.5, Pillow12.3.0, Ruff0.16.7, mypy2.3.1, flake8 7.3.0 (`environment.json`). User site and bytecode disabled; parent/child import origins asserted. Commands use `-p no:cacheprovider --basetemp <unique .tmp/f4/scratch path> --hypothesis-profile=ci`; no parallel run exceeded two workers. Static commands and exact file lists are retained in `final-static.json`; mypy uses `--follow-imports=silent --platform win32/linux` and project-owned caches.

### Targeted mutants

Copied source and explicit `-o pythonpath=<copy>/src`, with child import-origin assertion. **10/10 targeted mutants killed**: proposal regeneration comparison; operator exact proposal hash; registry sentinel; full plan hash/geometry; authority expiry; cross-child binding; immutable decision; store expiry; spent-dispatch/fallback; full lineage comparison. Reports: `parent-mutants.json`, `authority-mutants.json`, `store-mutants.json`, `authority-lineage-mutant.json`. The packet-hash mutant initially survived because a downstream store check still refused; an exact early-refusal assertion was added and killed it. Initial result retained in `parent-mutants-initial.json`. The final lineage mutant had a passing copied-source control. No unrelated historical mutants replayed.

### Sibling sweeps and limits

Reviewed classes: all proposal and lineage leaves; publication/index/payload counterparts; strict parser at all depths; source/request/ledger/config/route/model/support provenance; actor/child/state allowlists; accepted/rejected/cancelled/expired/spent transitions; direct submit/recovery/import/registration routes; support masks/SAM/dilation/transforms; metadata/image allocation boundaries; artifact role/media; exact source closures. Fixed classes at shared boundaries rather than special-case attack strings.

Catalogue map below distinguishes class-level evidence from exact-vector tests and semantic residuals. No semantic truth is inferred from a hash, receipt, HTTP response or schema.

## Attack-to-test map

Each catalogue row is retained. Reusing a shared test means class-level coverage, not that every illustrative attack string was replayed. B=`test_reviewed_authorization_bindings.py`.

| Attack | Tracked test / honest scope |
|---|---|
| ATK-UNI-01 | M `test_c2n1_closed_alphabet_is_not_relaxed`; H every-field property. Cross-script class, not a dedicated Cyrillic-children fixture. |
| ATK-UNI-02 | M `test_c2r3_i2_any_character_outside_the_closed_alphabet_never_authorizes`; H field mutation. |
| ATK-UNI-03 | H `test_t04_raw_unicode_spelling_never_reuses_an_exact_identity`; raw identity class, not explicit paired NFC/NFD example. |
| ATK-UNI-04 | P rehashed-field acceptance; M `test_c2r3_validate_placement_pins_the_group_to_the_trusted_text`. Catalogue expectation corrected: the target is not required to equal an entire ledger sentence verbatim. |
| ATK-UNI-05 | P exact hash; M `test_c2r3_c05_children_spellings_merge_into_one_group`. Certified C2 inflection is allowed; accepted proposal substitution is not. |
| ATK-UNI-06 | H nested-field mutation and invalid UTF8; P closed packet. No dedicated fullwidth-solidus path execution. |
| ATK-NEG-01 | M `test_each_failed_check_routes_to_review_with_its_own_code`, `test_visible_kept_object_without_boxes_is_missing_evidence`. Internal count/box consistency only: self-consistent false visual zero-count is a human/quality residual. |
| ATK-NEG-02 | G `test_g5_revalidates_all_negatives_even_with_forged_empty_forbidden_indices`; P review-display negatives. Hypernym semantics remain residual, not a passed semantic rejection test. |
| ATK-NEG-03 | H `test_t04_wire_type_and_naive_clock_siblings_refuse`; full-field mutation. |
| ATK-NEG-04 | H default cap2 C05 refusal; P C05 cap3 positive; G `test_three_additions_need_explicit_nondefault_cap`. |
| ATK-NEG-05 | M failed-check code matrix covers zero addition; H strict count siblings. Negative-addition illustration is not a separate matrix row. |
| ATK-NEG-06 | M `test_finalize_never_accepts_a_second_decision_whatever_its_geometry`, random multi-group property; A single-group permission gate. |
| ATK-NEG-07 | M `test_c2n1_every_modifier_must_be_certified`, insertion property, `test_c2r5_two_requirements_merge_only_when_they_describe_one_object`; P candidate reconstruction. |
| ATK-ID-01 | S publication-index drift; A support child/config/route/seed/region binding; P exact acceptance hash. |
| ATK-ID-02 | A `test_real_registry_refuses_missing_config_cross_actor_and_terminal_child`; S counterparts. Registry actor binding, not an external tenant-authentication claim. |
| ATK-ID-03 | B `test_qa7_swapped_valid_png_with_refreshed_digest_and_etag_is_refused`, `test_durable_source_artifact_must_match_review_even_with_new_submission_hash`. |
| ATK-ID-04 | A route binding; existing `test_reviewed_forks_bind_route_and_reference_variants`; P full-field acceptance hash. |
| ATK-ID-05 | S expiry/config drift and exact live authorization/candidate-zero; A support binding. |
| ATK-ID-06 | P closed operator packet, regenerated candidate comparison and exact acceptance hash. Caller plan refuses rather than being ignored. |
| ATK-ID-07 | P packet rejects region/support fields; A changed token binding and exact support. |
| ATK-ID-08 | Existing W2 route/reference variants include parent-output reuse; S claim-key collision; H nested output mutation; A full-lineage comparison. Arbitrary other-job output collision is not separately exercised in F4. |
| ATK-ID-09 | B `test_reference_bundle_and_prompt_id_bind_independent_durable_sources`; H ledger mutation. F4 reference-bearing proposals refuse; inherited reference coverage is not an F4 capability. |
| ATK-CON-01 | S `test_accept_reject_race_one_immutable_winner`. |
| ATK-CON-02 | S `test_claim_race_one_child_and_same_bytes_retry_refuses`; H lifecycle machines. |
| ATK-CON-03 | S `test_dispatch_race_and_fallback_never_rearms`; H real-codec full-W2 lifecycle. Store race isolates codecs with labelled test doubles. |
| ATK-CON-04 | S interrupted-child recovery; H reopen/restart. Actual process killed mid-inference is not_run. |
| ATK-CON-05 | S terminal reject despite reviewer/nonce changes; P reject no child; H state machines. |
| ATK-CON-06 | Existing jobs authorization/idempotency cross-job evidence test; S claim capacity and existing-key collision. |
| ATK-CON-07 | P failed-fork spent claim and ordinary submission/recovery refusal; S interrupted-child recovery. |
| ATK-PROT-01 | H `test_t04_nonfinite_values_refuse_at_all_json_depths`. |
| ATK-PROT-02 | H duplicate-key tests at every depth; existing lineage decoder duplicate/nonfinite bounds. |
| ATK-PROT-03 | H unknown authority fields; P closed packet; A uninitialized token/context injection. |
| ATK-PROT-04 | Existing contracts run-specific project-relative output validation; H path mutation/P exact hash. Cross-platform live path transfer not_run. |
| ATK-PROT-05 | not_run: junction creation forbidden. Existing containment code retained; no live junction claim. |
| ATK-PROT-06 | G invalid placement; P typed-proposal C2 geometry re-entry; M geometry/code matrix. |
| ATK-FAIL-01 | P expiry equal/after; A monotonic boundary; S expired claim. |
| ATK-FAIL-02 | P packet refuses deadline edit and positive child inherits deadline; S deadline counterpart mutation. |
| ATK-FAIL-03 | A candidate roundtrip, decoded authority and uninitialized token; S exact live dispatch auth; malicious gate auditor receipt refuses. |
| ATK-FAIL-04 | M missing visible-kept boxes; G invalid placement includes empty keep evidence. |
| ATK-FAIL-05 | Existing pipeline technical-failure gate; coordinator unsafe outside-support failure and composite mismatch. Inherited verification coverage; F4 synthetic candidates prove no pixel/visual quality. |
| ATK-FAIL-06 | H strict naive-clock siblings; existing lineage `test_require_aware_refuses_naive_times`. |
| ATK-FAIL-07 | S wrong artifact kind; A nonexecutable decoded data; gate fake receipt. Actual missing-model crash through complete F4 path is not_run; discriminator class is tested. |

## Evidence hash scope

`evidence-scope-hashes.json` records exact path/hash mappings and base/current digests. All seven inspected scopes require fresh qualification: served micro-batch, served capacity-one, FLUX private HTTP, Gemini references, Qwen HTTP, Qwen base and Qwen service. Qwen base/service inventory tuples did not expand, but member bytes changed, so they are not unaffected. No historical evidence was edited or rebound. Full package source hash also invalidates old F4 proposals after code changes. Current run/manifests require normal PM requalification; this task grants no live-call budget.

## Completion report

- **Work completed:** W1–W5 runtime, profiles, strict contracts and tests are present. Exact changed paths and hashes are frozen in `candidate-manifest.json`; no commit/push.
- **Result and evidence:** CPU contract implementation is submitted for independent review, not accepted release. See the result records above and the final verification report.
- **Important changes and reasons:** nullable seed made explicit because the accept-only packet cannot choose it; actual reply bytes retained to bind provenance; F4 graph retention pins prevent evidence loss; v2 lineage full comparison closes omitted-counterpart class without changing W2 v1 semantics.
- **Problems, risks and remaining work:** cleanup blocked; broad changed-file mypy includes inherited test typing debt; independent reviews and live qualification not run. The hypernym/synonym negation and self-consistent visual-count error remain human/quality risks. Human acceptance is permission, not a correctness oracle.

### Final static baseline addendum

`mypy-existing-baseline-comparison.json` compares the exact base versions of 11 modified existing test files against the same current runtime APIs, with line shifts ignored and path/message/error-code multisets preserved. Both platforms: base test sources 211 diagnostics; current 210; 210 identical, zero new, one removed (the test now supplies the new internal metadata-bound argument). This establishes no additional test-source diagnostic under current APIs, not historical whole-base cleanliness or proof that changed APIs never affect old tests. The required broader all-changed-file mypy command still fails and is reported as a limitation; no checks or typing rules were disabled to conceal it.

Self-review inspected the full diff, shared authority/lifecycle boundaries, proposal/lineage field inventories, profile mapping, actual test results and evidence hashes. Only source/config/test/task/report files enter the candidate manifest; no credentials, models, runtime candidate images or cache contents are included. AGENTS.md and CLAUDE.md remain unchanged and byte-identical. Fresh independent review is not claimed.

Manifest verification: canonical Python executed `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/verify_any.py <worktree> .tmp/f4/reports/candidate-manifest.json` and reported **entries 131 bad 0**. Manifest covers 46 changed/new tracked-candidate paths plus authored reports and the cited premortem, with the six required keys. It excludes its own hash, blocked scratch and pre-existing PM run logs. The manifest is regenerated and verified after this final handoff entry. `git diff --check` passes; branch and HEAD remain the stated base, with no commit or push.

### Cleanup and not_run

Automatic approval review rejected both contained recursive removal and per-file/empty-directory PowerShell removal with only `blocked by policy`. No alternate deletion tool was used. Reclaimed bytes: 0. `cleanup-final.json` lists retained `.tmp/f4/scratch` sizes; `store-cleanup-inventory.json` identifies additional store-owned legacy `.tmp/tests` paths. Pre-existing fixture ownership was not guessed. Scratch is not candidate evidence and is excluded from the manifest. No server or worker was started for live service execution, and no unowned process was killed.

Final read-only inventory: **3,265,751,786 bytes** remain under `.tmp/f4/scratch` (no links traversed), plus the separately inventoried legacy fixture trees. Cleanup is incomplete; this is a blocker, not an exemption or a successful cleanup claim.

Not_run: fresh independent Sol/Gemini review and final integration Opus review (PM); acceptance docs/status/snapshot updates (once accepted); Linux runtime, GPU/H200/multi-GPU, providers, quality and performance; full suite; live junction/symlink tests; canonical-root environment ownership tests (`test_editor_process.py`, `test_sam3_process.py`, `test_windows_atomic_job_launch.py`, relevant `test_editor_smoke.py`) for PM trial merge; qualification reruns; commit/push. No installs or dependency changes.

### Lessons learned for PM acceptance

Nested strict JSON models need explicit canonical roundtrip checks where Pydantic Python-vs-JSON behavior differs; annotations alone do not ensure wire strictness. A local variable reused for raw-response digest initially replaced the plan digest; distinct names and a non-equality regression now guard it. A mutant blocked at a later boundary is insufficient evidence for the targeted early guard; assert the intended refusal cause. PowerShell native arguments do not expand shell-style brace/glob paths; use `rg -g` and explicit arrays. Check test-file typing scope as well as production-source scope before claiming all changed-file mypy success.

## Handoff

- **Current status:** REVIEWING implementation; cleanup BLOCKED; NOT READY for acceptance/release until review and recorded check limitations are resolved.
- **What was already done:** exact accept/reject W2 integration, immutable lifecycle, C2/support revalidation, profile/audit work, bounded CPU regressions/properties/mutations and evidence-closure computation; no publication.
- **What the next agent must do:** inspect frozen manifest (`verify_any.py` must return `bad 0`), review code and residuals independently, resolve cleanup authorization and inherited static-check scope with PM, run canonical-root trial merge checks, update acceptance docs once, then seek separately authorized qualification.
- **What must not be repeated:** do not rebind historical evidence, treat data as authority, loosen review_required, add another approval mechanism, replay spent accepts, retry cleanup through a different tool after rejection, run live providers or rerun unchanged mutants without cause.

### Final Opus review (2026-10-04)

READY, with no blocking findings. Its notes are recorded as fail-closed residuals:
- the Gemini route always refuses an accepted placement;
- an unrunnable route (Gemini, dilation, resize) is refused only after the claim, so the acceptance is spent;
- after a restart, an already-sent child is labelled FAILED `interrupted_placement_fork` rather than NEEDS_REVIEW;
- a crash between the decision and the child claim strands the accept;
- a service restart during a fork spends the acceptance;
- one parse uses the default 1 MiB bound after the configured bound was already checked on the same immutable file.

The PM corrected the wording on the Gemini route and on `automatic` review mode.

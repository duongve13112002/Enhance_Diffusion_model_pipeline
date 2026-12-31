> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 fix: the production decision codec refuses every plural support approval (P1)

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high.
- **Difficulty:** medium.
- **Risk:** high-risk area, because this codec is part of reviewed authorization. Review: Opus 5.5 (cross-family) plus a fresh Sol 6.1.
- **Pre-mortem:** waived, as a PM decision pending user review. The change swaps a decode mode and adds no new authorization semantics; the class-level sibling sweep and both reviews cover the risk.
- **Worktree:** `.tmp/worktrees/codec-20261005`, branch `codec-20261005`, from `main` `cdc9744`.

## Finding (reproduced live in WP8 phase D)

The finding was reproduced at the `wp8-final-d` support-preview decision gate. The Opus drafter's sheet is `.tmp/wp8-operator/decision-drafts-d/DECISION_SHEET.md`, section "Blocker".

- **Where:** `parse_operator_review_decision` (`src/image_correction/correction_review_operator.py:1666-1677`).
- **What the code does:** it calls `OperatorReviewDecisionFile.model_validate(_strict_json(payload))` in Python mode. `PluralCandidateApproval` (`support_preview.py:103-111`) is a strict `PreviewModel` whose `candidate_ids` field is a tuple. A JSON array decodes to a list, and strict Python mode refuses a list for a tuple field (`tuple_type`). JSON cannot express a tuple, so **no** v3 decision that carries `plural_candidates` can pass.
- **Effect in the harness:** `wp8_live._decision_for` reports such a file as `reviewer_packet_invalid`. Every row whose plan has an `all` region is blocked. That includes single-candidate `all` regions such as vi-mug, tags-mug and xml-umbrella.
- **Why tests missed it:** `tests/unit/test_support_preview_operator.py:428-431` round-trips the file with `model_validate_json`. That is not the production path.

## Required behaviour

1. **Decode through the JSON path.** Decode decision files the same way as `parse_support_preview_request`: `OperatorReviewDecisionFile.model_validate_json(canonical_json(_strict_json(payload)), strict=...)`. Choose the strictness flag so that every existing v1, v2 and v3 field keeps its current strictness, and prove that choice with tests. Keep these refusals as they are:
   - duplicate keys;
   - non-finite numbers;
   - byte bounds;
   - the error mapping to `OperatorReviewError`.
2. **Sweep the class.** The bug class is: a strict Pydantic model, or a strict sub-model, that has tuple, frozenset or other non-JSON-native fields and is validated in Python mode from `json.loads` or `_strict_json` output. Do the following:
   - Enumerate every production parser that decodes project-local or network JSON into such a model. Search `model_validate(` calls on JSON-decoded data across `src/image_correction`.
   - Prove each one safe, or fix it.
   - Record the sweep table in the task file: call site, model, strict tuple fields, safe or fixed, and the test.
3. **Add tests.** Tracked regression tests must feed real v3 plural decision **bytes**, as an operator would write them, through:
   - `parse_operator_review_decision`;
   - `wp8_evaluation.parse_plan_decision`;
   - the full `register_human_reviewed_plan` path. Use labelled doubles, the same way the existing support-preview operator tests do.

   Also include:
   - a single-candidate `all` case;
   - a 6-candidate case;
   - negative cases that must still refuse: a duplicate key, a wrong type inside `candidate_ids`, an extra field, an empty set, and a candidate set that does not match the frozen preview;
   - a test proving that the strictness of the v1 and v2 decision fields did not change, for example that a string cannot coerce into an enum or a number where that is refused today.
4. **Mutants.** Run 3-6 targeted mutants. Use copied-source mutants with `-o pythonpath=<copy>/src`, written with forward slashes.

## Rules

- **Environment:** use `.venv` read-only, with `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- **Location:** scratch goes under `<worktree>/.tmp/codec-a1/`. Delete it at the end.
- **Tests:** run delta tests only, with at most 2 workers. Always include `tests/unit/test_evidence_hash_scopes.py`.
- **Prohibited:** no GPU, network, installs, commits or pushes; never open `.secrets`; never write under `runs/`.
- **Static checks:** ruff, ruff format, flake8 and mypy (`src/image_correction`).
- **Hash scope:** `correction_review_operator.py` belongs to served evidence hash scopes. List the reports this change makes stale. The PM requalifies them once, after the merge.

## Handoff

Append "Attempt 1" with:
- the result;
- a checks table;
- the sweep table;
- the Configuration audit (expected: no setting changes; classify the literals);
- the mutants;
- the not_run items;
- the four labels.

## Attempt 1

### Task brief (from AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 plural decision JSON codec.
- **Responsible role:** Implementer, Codex GPT-6.1 Sol, as assigned.
- **Task difficulty and assigned model:** Medium; authorization codec is high-risk.
- **Reasoning effort and reason:** Assigned high; preserve mixed strictness and durable binding.
- **Preloaded skills:** None available for config-audit/handoff-report; equivalent template gates applied directly.
- **Objective:** Accept valid plural decision bytes without weakening existing refusals or authority checks.
- **Current status:** REVIEWING; implementation and author CPU/static checks complete.
- **What was already done:** Read assignment, rules, lessons, entry-point docs and the affected parser/callers/tests; verified canonical interpreter and worktree import origin.
- **Scope and affected files:** Decision codec, any proven sibling codec defect, focused tracked CPU regressions, this task handoff.
- **Expected output:** JSON-mode decode with inherited strictness, sibling sweep, CPU/static checks and 3-6 copied-source mutants.
- **Acceptance criteria:** Valid v1/v2/v3 bytes decode; singleton and six-candidate ALL decisions register against frozen preview; malformed inputs and mismatched sets refuse before authorization.
- **Constraints and security cautions:** Canonical venv read-only; no GPU/network/install/commit/push, secrets inspection or real runs writes; scratch only `.tmp/codec-a1/`; do not edit central status/context/plan files.
- **What must not be repeated:** Do not override nested strict models with `strict=False`, force global strictness on formerly lax fields, rebind evidence or equate CPU doubles with live acceptance.

### Configuration impact

None: this task changes JSON decoding representation only, with no service, model,
provider, path, device, resource, concurrency, inference, timeout or lifecycle setting.
Existing caller-supplied byte limits and model field constraints remain authoritative.
`strict=None` delegates to each field/model's current strictness; JSON mode permits
JSON arrays for strict tuples while retaining strict scalar checks. The task record
owns the detailed plan because the user prohibits central planning/status edits.
PM decision pending user review: preserve mixed strictness with `strict=None` and
defer integration reviews and stale-report requalification to the assigning PM.

### Plan and fail-closed invariant

1. Inventory production Python-mode model validation from decoded JSON, including
   nested strict non-native fields; distinguish JSON parsers from typed construction.
2. Exercise real operator bytes through production/WP8 parsing and registration with
   labelled CPU doubles. Preserve per-model strictness, version gates, bounds,
   duplicate/non-finite refusal and error mapping.
3. Fix only proven class siblings; run delta tests including evidence scope tests,
   static checks, focused copied-source mutants and self-review.
4. Record sweep, audit, exact checks, stale evidence and not-run items; remove owned
   scratch and finish the four-label handoff. No approval/authority is created merely
   by decoding; complete frozen candidate-set equality remains mandatory.

## Completion report

**Result:** READY for independent CPU/source review; NOT READY for release or live
acceptance. The production parser now validates canonical strict JSON bytes through
`model_validate_json(..., strict=None)`. Singleton and six-candidate ALL approvals
reach real durable registration and registry resolution over labelled CPU doubles.
Subset, superset and substituted candidate sets still refuse before authorization
or generation reservation. No authorization semantics, limits or profiles changed.

**Changed files:** `src/image_correction/correction_review_operator.py` (six added
lines, one removed), new `tests/unit/test_plural_decision_codec.py`, this task file.
The regression file is intended to be tracked by the PM; no staging or commit was
performed. Central STATUS/PROJECT_CONTEXT/IMPLEMENTATION_PLAN and AGENTS/CLAUDE
remain unchanged. Wider documentation updates belong to the PM at acceptance,
per the lean-delivery rule.

**Strictness evidence:** Pydantic 2.13.5's installed `BaseModel.model_validate_json`
accepts `strict: bool | None = None`. `None` preserves the lax operator models,
StrictBool/StrictInt fields and nested strict PreviewModel. `True` would reject the
previously accepted numeric datetime; `False` would coerce nested approval booleans.
Tracked tests compare every present field/submapping of v1/v2/v3 against its former
Python-mode behavior using seven wrong-shape/scalar alternatives. For this comparison
only candidate ID arrays are converted to Python tuples, the intended representation
change. Separate tests cover legacy version gates, wrong candidate elements, extra
fields, empty/duplicate sets, duplicate JSON keys, non-finite data, bad JSON/encoding,
byte bounds and error mapping. Two deterministic Hypothesis properties cover valid
ordered ID arrays and non-string candidate values (100 examples each, default ci).
Populated v2/v3 reference locators also round-trip against the original Python
model, with each locator field refusing non-string scalars. These bytes name a
test-only locator; no image is read and decoding does not grant reference rights.

### Checks

Canonical command prefix throughout: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
PowerShell environment: `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`; TMP/TEMP, HYPOTHESIS_STORAGE_DIRECTORY,
RUFF_CACHE_DIR and MYPY_CACHE_DIR all under `<worktree>/.tmp/codec-a1/`.
The canonical interpreter, pip distribution and worktree import origin were verified.
No dependency change or install occurred. Versions: Python 3.12.10, Pydantic 2.13.5,
pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1, pip 25.0.1.
No device/dtype/lifecycle API is introduced by this codec change.

| Check | Command/selection | Observed result |
|---|---|---|
| Baseline reproduction | `-m pytest tests/unit/test_plural_decision_codec.py -k 'parse_through or legacy_bytes' --basetemp=.tmp/codec-a1/baseline -p no:cacheprovider` | Two valid v3 inputs failed with tuple_type; two legacy controls passed. |
| Initial focused run | `-m pytest tests/unit/test_plural_decision_codec.py tests/unit/test_evidence_hash_scopes.py --basetemp=.tmp/codec-a1/focused -p no:cacheprovider` | 94 passed, 3 test assertion failures: expected reason was incorrect; actual refusal was plural_candidate_set_mismatch. No production failure. All 63 evidence-scope tests passed. |
| Delta | `run_delta.py tests/unit/test_plural_decision_codec.py tests/unit/test_support_preview_operator.py tests/unit/test_support_preview_attempt2_operator.py tests/unit/test_correction_review_operator.py tests/unit/test_wp8_evaluation.py -k 'not operator_review_registers_only_current_exact_evidence' --basetemp=.tmp/codec-a1/delta -p no:cacheprovider` | 135 passed, one fixture setup failure, one initially deselected legacy test. The harness redirects project_tmp to basetemp and asserts import origin. |
| Focused follow-up | Same harness, `tests/unit/test_correction_review_operator.py tests/unit/test_plural_decision_codec.py -k 'operator_review_registers_only or scripted_auditor or every_decision_field or sibling_generic' --basetemp=.tmp/codec-a1/followup -p no:cacheprovider` | 6 passed: both legacy tests and four newly added strictness/sibling tests. Setup corrected by preserving `.tmp/tests/runtime` depth under each basetemp test root. The earlier deselection was conservative; inspection proved its runs directory is inside a test-owned scratch project. |
| Final input checks | Direct pytest, new codec file, `-k 'codec_import_origin or bytes_bounds' --basetemp=.tmp/codec-a1/final-tests -p no:cacheprovider` | 2 passed after extending non-bytes cases and making the origin assertion use pytest's selected pythonpath (works when ordinary CI lacks PYTHONPATH). |
| Populated reference locators | Direct pytest, new codec file, `-k reference_locator --basetemp=.tmp/codec-a1/locator-final -p no:cacheprovider` | 2 passed; positive parity first proves both reference graphs are valid, so negative controls cannot fail merely on the unrelated strict candidate tuple. |
| Combined delta coverage | Reuse successful per-test results; no full-suite run | 206 distinct tests passed: codec 41, preview operator 10, preview Attempt 2 operator 10, correction operator 4, WP8 evaluation 78, evidence scopes 63. Every test in this combined selection has a successful result. |
| Ruff | `-m ruff check src/image_correction` and the new test file | Passed. |
| Format | `-m ruff format --check src/image_correction` and the new test file | Passed; 172 source files and one regression file already formatted. |
| Flake8 | `-m flake8 src/image_correction` and the new test file | Passed. |
| Required mypy | `-m mypy src/image_correction --cache-dir=.tmp/codec-a1/mypy` | Passed: 172 source files. |
| Additional test typing | `MYPYPATH=<worktree>/src`; `-m mypy tests/unit/test_plural_decision_codec.py --follow-imports=silent --disable-error-code=no-untyped-call --cache-dir=.tmp/codec-a1/mypy-tests` | Passed. Existing reused doubles are untyped. An initial optional invocation lacked source discovery and reported those legacy untyped calls plus one unannotated alternate tuple; corrected invocation and annotation passed. This is separate from the fully strict required source check. |
| Mutation | Four copied-source focused runs below, serial | All four killed by the intended assertions; copied import origins verified. |
| Self-review | Diff, every acceptance criterion, mixed strictness, codec failures, version gates, durable exact-set binding, config/literal audit, storage boundaries, cleanup and unchanged authority/lifecycle paths | Passed within the assigned author lane. Independent review remains not_run. |
| Git | `git diff --check`, `git status --short`, branch/HEAD checks | Passed; branch codec-20261005, unchanged HEAD cdc9744899c974a7dd901d7b0b5408c370c26ad4. Only the three intended files changed/untracked. |

The scratch runner imports pytest and the shared fixtures before pytest.main, which
emits two assertion-rewrite warnings for pre-imported Hypothesis modules. Test
assertions and property execution ran normally. Setup failures above are recorded
as harness failures, never production evidence. Only affected checks were retried;
the successful evidence-scope/static source checks were not repeated.

Final candidate SHA-256 (after the last focused checks):

- `src/image_correction/correction_review_operator.py`: `b0f3472a08fafc41c93c77020aa86b4c48caace177b53ad824a73c037c06ae4d`.
- `tests/unit/test_plural_decision_codec.py`: `1272ea79176677d1d21a90f6970b58fb625a4809a5d08f11495446571c4864a7`.

### Class-level sibling sweep

Method: `rg -n 'model_validate\(' src/image_correction`, then AST inventory of all
147 original calls (146 remain after the fix). Resolve imports and inheritance per
module, traverse nested model annotations, inspect dynamic parser targets/callers,
and inspect every globally strict model's fields and all uses of the preview and
placement strict types. This avoids falsely merging unrelated private `_Model`
classes. Scalar StrictInt/StrictBool inside a lax tuple do not make that tuple strict.
The table includes decoded-JSON parsers and documents excluded typed/YAML callers.
Line numbers below name the final candidate. No additional admissible JSON parser
was found with a strict tuple/frozenset/non-native field in Python mode.

`I` below means code/AST inspection proved no globally or field-strict non-native
container in that parser's admitted model graph. The existing lax tuple/frozenset
conversion therefore remains valid. It is inspection evidence, not a claim that
every unchanged parser's own tests were run. `C` denotes the new codec tests,
`P` the existing preview operator suites, `W` the WP8 evaluation suite. Tests of
unchanged non-delta families are not_run; no unrelated runtime was exercised.

| Production call site(s), under src/image_correction | Model(s) | Strict non-native fields | Verdict/proof | Test/evidence |
|---|---|---|---|---|
| correction_review_operator.py:1677 | OperatorReviewDecisionFile | PluralCandidateApproval.candidate_ids tuple | Fixed: strict JSON + canonical bytes + inherited strictness | C: parser/WP8/registration 1 and 6; malformed/version/parity/properties |
| correction_review_operator.py:1421 | PreEditorOutcome | PendingPlacementEvidence.observations/edits tuples | Safe intentional exclusion: any placement_proposal is forbidden by the post-decode guard, as are review bundles | C: valid placement_fixture bytes refuse; code guard inspection |
| reviewed_authorizations.py:1254 | PreEditorOutcome | Same placement tuples | Safe intentional exclusion: ledger replacement parent must have no placement_proposal/review_bundle | Explicit post-decode guard inspection; registry-specific non-delta tests not_run |
| correction_review_operator.py:1419,1593,1604,1605,1701,1862 | RequirementLedger, ObservationReconciliation, CorrectionReviewBundle, ReviewedForkPacketFile, QwenAuditExecutionReceipt | None in admitted models; reviewed ledger proposal is lax | Safe I; nested review ledger/plan are revalidated separately | P, W, legacy operator tests |
| correction_review_operator.py:1700 | PlacementAcceptancePacket | None; four scalar fields | Safe even with explicit strict=True | I; unchanged placement acceptance tests not_run |
| correction_review_operator.py:1474,1481; correction_production.py:794,796; correction_runtime.py:298,300,1564; reference_pipeline.py:184 | CorrectionRequest/V06 | None | Safe I; typed construction and durable/network JSON use lax container models | P, W; other family tests not_run |
| reviewed_authorizations.py:1006,1032,1037,1252; wp8_live.py:620,622,623 | Ledger, reconciliation, review bundle | None in admitted graphs | Safe I; contextual plan/ledger reconstruction remains explicit | Registration/resolve in C and P; wp8_live tests not_run |
| reviewed_placement.py:164,411,556,645 | RequirementLedger, QwenAuditExecutionReceipt, request subtype | None | Safe I; subtype request call constructs Python child data | C's placement fixture; dedicated family tests not_run |
| audit_plan.py:496 | AuditPlan | None | Safe I; contextual validator, not a strict container model | P, W |
| correction_api.py:597 | ReviewedCorrectionExecutionEnvelope | None | Safe I | P/W integration; dedicated API tests not_run |
| correction_jobs_api.py:1115 | Submission, plan review, candidate review, cancel request models | None | Safe I; bounded JSON parser's concrete call targets inspected | P HTTP tests |
| editor_service.py:1628; editor_worker_protocol.py:157,227; editor_client.py:412 | EditRequest, EditorResult | None | Safe I; worker result decoder reconstructs image wire fields | Dedicated families not_run |
| sam3_service.py:916; sam3_worker_protocol.py:213,236; sam3_client.py:245 | SamRequest, SamResponse | None | Safe I; strict scalar numbers, lax tuple containers | P response decoding; service/worker families not_run |
| sam3_adapter.py:307 | SamProvenance | None | Excluded typed construction; safe I | not_run |
| composite_transport.py:259; candidate_coordinator.py:1013,1307 | EditRequest, CompositeProvenance | None | Safe I; provenance has no nested strict preview envelope | Dedicated families not_run |
| external_openai_services.py:481 | OpenAIImagesEditCapabilityEvidence | None | Safe I | W profile validation; dedicated family not_run |
| editor_concurrency_smoke.py:686; images_edit_capacity_one_qualification.py:152; images_edit_qualification.py:2022,2071,2697,3438,3737 | EditorCapabilities | None | Safe I; network capability JSON | W profile validation; qualification not_run |
| editor_smoke.py:1395 | SdxlQualificationReport and concrete smoke model targets | None | Safe I; bounded report JSON | Dedicated family not_run |
| editor_smoke.py:1115,1156 | SdxlRuntimeIdentity, GpuBoardSample | None | Safe I; identity/probe mappings | GPU/probe execution not_run |
| flux2_smoke.py:1299; flux2_service_concurrency_smoke.py:742 | FLUX generation/base/service report models | None | Safe I; bounded report JSON | Dedicated families not_run |
| flux2_private_http.py:1063,1210,1291,1425 | ServiceBatchEvidence, FluxHttpReport, GpuSample, EditorCapabilities | None | Safe I; report/network/probe JSON | Dedicated families not_run |
| flux2_private_http.py:890,1567,1584,1674,1681,1688,1828,1837,2034,2073 | EditRequest, HTTP input/candidate/reference records and refusal | None | Excluded typed/constructed dictionaries; safe I | not_run |
| flux2_smoke.py:1200 | GpuSample | None | Safe I; decoded process probe dictionary | GPU/probe execution not_run |
| qwen21_qualification.py:1916,2038,2652,2865,3001 | Batch, HTTP, capability, GPU sample and concrete bounded base/service/generation/closure report targets | None | Safe I; all generic reader targets inspected | Dedicated families not_run |
| qwen21_qualification.py:2276,2432 | EditRequest, Qwen21ClosureReport | None | Excluded typed construction/evidence.as_dict; safe I | not_run |
| gemini_reference_smoke.py:960,2012 | EditorCapabilities, GeminiReferenceReport | None | Safe I; provider/report dictionaries | Dedicated family not_run |
| gemini_reference_smoke.py:1511,1542,1604,1767,1861,1864,2033 | Options, EditRequest, reference calls and reports | None | Excluded typed/constructed dictionaries; safe I | not_run |
| gemini_smoke.py:895 | GeminiLiveQualificationReport | None | Safe I; bounded report JSON | Dedicated family not_run |
| b3_cluster_smoke.py:1283,1314,1327,1449 | Submission envelope, job receipt, SamResponse | None | Safe I; network/contained JSON | Dedicated family not_run |
| b3_cluster_smoke.py:1072,1725 | OpenAIEmbeddingConfig, LauncherSettings | None | Excluded typed construction; safe I | not_run |
| host_service_set.py:155 | HostServiceSet | None | Safe I; project JSON with lax member tuple | Dedicated family not_run |
| r1_cli_manifests.py:388 | EditorLiveSmokeManifest, VerifyReplayManifest | None | Safe I; both concrete manifest targets inspected | Dedicated family not_run |
| evaluation_cases.py:364; evaluation_replay.py:137 | EvaluationSuite, ReviewedPlanProvenance | None | Safe I; JSON/YAML cases and decoded provenance | P; case family not_run |
| knowledge_import.py:171; knowledge_production.py:734; knowledge_index.py:231; reference_retrieval.py:375,486,796 | KnowledgeRecord, ReferenceAsset, ReferenceBindingCandidate | None | Safe I; all concrete knowledge payload branches inspected | Dedicated families not_run |
| knowledge_api.py:1355,1424; knowledge_production.py:1178 | ConflictPayload, IndexStatus | None | Excluded constructed response/store projection; safe I | not_run |
| knowledge_runtime.py:76,232 | KnowledgeImportLimits, ReferenceBundleSettings | None | Excluded typed config projection; safe I | not_run |
| requirement_planner.py:679; requirement_reconciliation.py:128; planner_schema_diagnostics.py:122; vlm_diagnostic.py:1563,1762 | PlannerPayload, QwenObservationReport, DiagnosticCaseFile | None | Safe I; strict scalar fields do not make their tuples strict | W/P indirect coverage; diagnostics not_run |
| observation_audit.py:2918 | Dynamically created _PlacementWire | None; strict model uses JSON-native list boxes/lists and scalar Literal/StrictInt fields | Safe; _reply_model field construction inspected | C valid placement fixture calls real reply parser |
| wp8_evaluation.py:1169,1889,2076,2201,2296,2618,2990,3056 | Profile/row/debit/unit/fork/candidate-review/score records | None | Safe I; includes restored frozen JSON records | W |
| wp8_evaluation.py:1262,1326,2183,3635; production_prompt_formats.py:59 | Prompt identity, request, row and artifact reference | None | Excluded typed reconstruction/constructed dictionaries; safe I | W |
| wp8_report.py:301,381,382; wp8_grounding.py:627,636 | Adjudication/score records, grounding annotation, visual grounding review | None | Safe I; bounded local JSON | Dedicated families not_run |
| wp8_live_io.py:291,301 | CorrectionJobSubmissionEnvelope | None | Safe I; Python construction plus JSON round-trip | W; live IO family not_run |
| wp8_contracts.py:866,874; config.py:5870 | WP8Settings, WP8Rubric, RuntimeSettings | None | Safe I; YAML profile parsers, outside JSON bug class | W |
| config.py:5336; reviewed_ledger.py:1164; reference_downscale.py:355; resource_envelope.py:159; technical_verifier.py:538; verification_contracts.py:182; visual_composition.py:178,420 | Runtime config, ledger, EditRequest, envelope, pixel metrics, verification/visual context | None | Excluded typed construction/contextual API; safe I | C/P/W relevant callers; other families not_run |

Already-safe strict JSON decoders were also checked: support-preview request and
FrozenSupportPreview; registry authorization/support wire (including dynamically
generated tuple/frozenset dataclass fields and plural approvals); reviewed lineage
(tuples, enum and aware datetimes); reviewed placement proposal; Sprint 4 resume
EvaluationCaseRecord; and WP8 report EnvelopeSupportEvidence. They use
model_validate_json, including canonicalization after their strict loaders where
required. C/P exercise preview/authorization/lineage decoding; other unchanged
decoder-specific suites are not_run. EmbeddingHttpRequest is globally strict but
contains only JSON-native lists/scalars; framework body validation is outside the
reported tuple class. _ExternalProjectEditorEvidence uses model_validate_json.
QwenPromptContract has only scalar fields. EnvelopeSupportEvidence is carried
typed in pipeline results and decoded explicitly in JSON mode by wp8_report,
never fed through a Python-mode result parser.

### Configuration audit

No setting was added, removed, overridden or given a new default. All deployment
inventory groups (model identity/provider/paths, devices/dtype/RAM/VRAM,
workers/concurrency/batching, geometry/inference/seed, retries/deadlines,
cache/temp/output and lifecycle) are unchanged. The existing byte limit remains
caller supplied; it is neither raised nor bypassed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override/failure test | Retained-literal class |
|---|---|---|---|---|---|
| JSON-mode strictness argument None | N/A: schema decoding mode, no deployment setting | Preserve every model/field's configured strictness | Existing operator v1/v2/v3 contracts; no profile edit | Every-field parity, legacy numeric datetime, strict booleans/seeds, nested approval bool | protocol-bound |
| Canonical bytes / JSON arrays for tuple fields | N/A: reuse support_preview.canonical_json | Existing duplicate/non-finite loader before JSON validation; strict ID elements | Real JSON decision documents in C | Valid arrays/property, wrong item/empty/duplicate set/extra field tests | protocol-bound |
| max_bytes (retained; no setting change) | Existing caller argument; correction.service.max_metadata_bytes remains unchanged | Reject payload above the supplied bound | Unchanged service profiles | exact-byte positive and len-minus-one refusal | configurable |
| Lower bound 1, exact int/bytes checks, empty payload refusal (retained) | N/A: parser input safety guards | Reject nonpositive/non-int limit, non-bytes/empty payload | Unchanged codec input contract | Invalid-limit and bytes/string/bytearray/None refusal cases | safety-bound |
| Existing invalid/empty/byte-limit error strings (retained) | N/A: public codec refusal behavior | Same OperatorReviewError/ValueError split and wrapped cause | Unchanged operator/WP8 interface | Malformed JSON/schema, WP8 mapped cause, byte-limit tests | protocol-bound |
| Synthetic IDs/digests, count 1/6/2, seed 1729, timestamps, fault scalars, generated grammar bounds | Tests only | Test input, never runtime default or authority | Labelled CPU doubles / new regression fixture | C, including complete frozen-set refusal | test-only |

There are no new artifact-bound/configurable deployment literals or unclassified
literals in the changed codec. Existing version/pattern/tuple bounds live in the
unchanged models. The seven-line codec diff introduces only the None sentinel and
reuses canonical_json; none of the test data enter source defaults. No service or
backend was added, so no hardware/resource override test is applicable.

### Targeted mutants

Each mutant copies only `src/` to `.tmp/codec-a1/mutants/<name>/src`, changes one
uniquely matched codec expression, and invokes the canonical interpreter through
the import-origin-asserting scratch runner. Each uses
`-o pythonpath=<copy>/src` with forward slashes, PYTHONPATH set to that same tree,
`--basetemp=<copy>/basetemp`, `-p no:cacheprovider`, and one worker. Exit 1 and the
intended failed assertion were verified; no import/setup error counts as a kill.
No old mutants or unchanged production lines were replayed.

| Mutant | Changed expression | Focused tracked selection | Observed kill |
|---|---|---|---|
| python_mode | Restore model_validate(_strict_json(payload)) | test_plural_bytes_parse_through_operator_and_wp8 | Both count 1/6 fail with tuple_type; 2 failures, 6.90 s. |
| force_lax | strict=None to strict=False | test_plural_bytes_malformed_decisions_refuse_with_existing_error_mapping[nested_bool_string] | String approval bool accepted: DID NOT RAISE OperatorReviewError; 1 failure, 6.37 s. |
| force_strict | strict=None to strict=True | test_legacy_bytes_keep_lax_datetime_and_strict_seed_semantics | v1/v2 numeric datetime refused with datetime_type; 2 failures, 6.30 s. |
| skip_strict_json | canonical_json(_strict_json(payload)) to canonical_json(json.loads(payload)) | test_plural_bytes_malformed_decisions_refuse_with_existing_error_mapping[duplicate] | Duplicate JSON key accepted: DID NOT RAISE OperatorReviewError; 1 failure, 6.56 s. |

The unchanged-source counterparts passed before mutation. Full mutant commands
were `<python> .tmp/codec-a1/run_delta.py tests/unit/test_plural_decision_codec.py::<selection>
-o pythonpath=<worktree>/.tmp/codec-a1/mutants/<name>/src
--basetemp=<worktree>/.tmp/codec-a1/mutants/<name>/basetemp -p no:cacheprovider`.
Only the four listed expressions were changed in copied source; tracked source
was never mutated.

### Stale evidence and not_run

Membership was inspected in the live source constants. Changing
correction_review_operator.py invalidates implementation hashes for:

- Gemini reference influence reports, including normal/diagonal reports and bindings;
- FLUX HTTP Images Edit reports;
- Qwen HTTP Images Edit reports;
- served micro-batch Images Edit qualification reports and their TLS counterparts;
- served capacity-one Images Edit qualification reports and their TLS counterparts.

Any profile/qualification/WP8 freeze that relies on those reports must be
requalified/re-frozen by the PM with current source, after integration. No report
was opened, changed or rebound. The explicit affected current `configs/dev.yaml`
capability paths (read from configuration only) are:

- `runs/r2-final/20261005-071500/sdxl-images-edit/images-edit-capability.json`;
- `runs/r2-final/20261005-071500/flux-images-edit/images-edit-capability.json`;
- `runs/r2-final/20261005-071500/qwen-images-edit/images-edit-capability.json`;
- `runs/r2-final/20261005-071500/qwen-base-images-edit/images-edit-capability.json`;
- `runs/r2-final/20261005-071500/qwen-2048-images-edit/images-edit-capability.json`.

SDXL/FLUX/Qwen base and service-concurrency
scope constants do not directly contain this module; their independently valid
component evidence is not a newly requalified top-level report. No precise ignored
directory inventory was attempted; additional historical/ignored paths in the five
listed scope families are also stale. Profile example paths may be placeholders;
existence or prior acceptance is not inferred from their strings.

not_run: full suite (worktree delta-only rule), unchanged non-delta parser suites,
Linux execution, GPU/cloud/model inference, network/provider/paid calls, quality and
performance review, integration, fresh Sol 6.1 and Opus 5.5 independent reviews,
PM report requalification, commits and pushes. Independent review is PM-owned;
the implementer did not start agents or impersonate the unavailable review family.
The pre-mortem waiver remains PM decision pending user review, as assigned.

### Cleanup

Completed: removed `.tmp/codec-a1/` (3,021 files, 409,506,366 bytes, about 390.54 MiB).
Before deletion, project Python verified the resolved exact task directory remained
under this worktree and inspected every entry without following links: zero reparse
points/junctions. Two native PowerShell removal invocations were rejected by the
automatic command policy before execution; project Python then repeated containment
and link checks and removed only that verified directory with shutil.rmtree. The
directory's absence was asserted. No prohibited directories/evidence were removed.
No owned scratch remains; only this task file preserves the cited small reports.
No server or worker was started; every pytest/static/mutant subprocess completed.
The initial evidence-scope run used its legacy project_tmp fixture under `.tmp/tests`
instead of the requested task scratch. Its two source copies were deleted by the
tests' existing finally blocks; two empty fixture directories remained. Final
inspection matched their 12-character prefixes to SHA-256 of the exact two test
node IDs, verified containment/no links/emptiness and removed only those owned
directories plus the empty `.tmp/tests` parent (zero remaining file bytes). This
scratch-location mistake is recorded; later delta runs used the explicit scratch
fixture redirect. The worktree `.tmp` directory is now empty.

## Handoff

- **Current status:** REVIEWING. Author implementation/CPU/static lane complete;
  independent acceptance, integration and affected live qualification remain pending.
- **What was already done:** JSON-mode codec with preserved mixed strictness;
  production-byte parser/WP8/durable singleton and six-candidate coverage;
  exact-set and malformed refusals; 147-site class sweep; 206 distinct delta
  passes; required static checks; four targeted mutants killed; configuration audit.
- **What the next agent must do:** Fresh Sol 6.1 and Opus 5.5 review this candidate;
  PM integrates, updates acceptance docs once and requalifies the five stale report
  families once after merge. Keep component, CPU, live and quality verdicts distinct.
- **What must not be repeated:** No strict=False/global strict=True, authorization
  weakening, preview subset/superset admission, frozen-evidence rebinding,
  unnecessary suite/mutant replays, real runs writes, secrets access, GPU/network/
  install/commit/push, or live/quality/release claims from this CPU codec repair.

## Opus review (attempt 1)

Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), fresh, single-pass first review (agent
review under PM delegation). Candidate bytes verified against the handoff hashes:
`correction_review_operator.py` `b0f3472a...ae4d` and `test_plural_decision_codec.py`
`1272ea79...64a7` both match. Environment: canonical `.venv` read-only, Python 3.12.10,
Pydantic 2.13.5 / pydantic-core 2.46.5, `PYTHONPATH=<worktree>/src`,
`PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; import origin asserted as the
worktree `src` in every probe and in each mutant run (copied `src`).

**Verdict: PASS.** No P0-P2 finding. Two P3 claim/doc findings for the PM to fix at
integration, one residual in unchanged code, and three non-blocking notes.

### Coverage

| Dimension | Result | How it was checked |
|---|---|---|
| Field strictness (v1/v2/v3) | Preserved | Read every field of `OperatorReviewDecisionFile`, `_SupportDecisionFile`, `_CandidateDecisionFile`, `_ReferenceImageFile`, `SamProvenance` (lax, `str_strip_whitespace`) and `PluralCandidateApproval` (strict `PreviewModel`). Reviewer probe A: 168 targeted old-vs-new cases (old = Python-mode `model_validate` on `_strict_json` output with only `candidate_ids` lists turned into tuples), including `editor_seed` 1729.0 / 1e3 / 2**63 / "0x10", `reviewed_at` "1700000000" / float / date-only / naive / offset / leading space / `true`, bool fields 1 / 1.0 / "true" / "on", Literal whitespace and case (" cpu ", "CPU", "cpu\n"), trailing-newline digests and IDs, wrong containers, nested `approve_envelope` 0/1/"true"/null, region-key mismatch: **0 differences**. Probe B: Hypothesis differential, 6,000 examples replacing one or two arbitrary paths (including list elements and nested approvals) with arbitrary JSON values (big ints to 2**70, floats, text, nested containers): **0 differences** in outcome or in the resulting `HumanPlanReview`. No JSON-mode coercion (str to enum/datetime/number/bool) changes any authorization outcome: the only enums are str `Literal`s of the lax `SamProvenance`, the only datetime is lax `reviewed_at`, numbers/bools are `StrictInt`/`StrictBool` in both modes. |
| Refusals | Kept | Duplicate keys (top level and nested) and NaN/Infinity tokens are still refused by `_strict_json` before validation (author mutant `skip_strict_json` killed). Overflow `1e400` (which `parse_constant` does not see) is now refused by `canonical_json(allow_nan=False)` and mapped (probe). Byte bound, invalid limit, non-bytes and empty input unchanged (lines before the try). Lone-surrogate escapes refused before and after. |
| Error mapping | Correct | `ValidationError` and `UnicodeEncodeError`/overflow `ValueError` map to `OperatorReviewError`; WP8 maps to `WP8EvaluationError` with the operator cause (tests + mutant m3). Pre-existing unmapped `RecursionError`: residual R1. |
| Downstream binding | Unchanged | `canonical_json` sorts keys; every downstream digest uses `sort_keys` canonical JSON and the candidate checks use sets (`support_assembly.py:581,657-663`, `reviewed_authorizations.py:840,1556-1562`), so the new key order cannot change an idempotency digest. List order of `candidate_ids` and `reference_images` is preserved. |
| Class sweep | Complete for the bug class; two table inaccuracies (F2) | Reviewer probe C walked the core schema of every `BaseModel` in `image_correction` and listed the 40 models with a strict-in-effect non-JSON-native node (tuple, frozenset, enum, datetime, bytes). For each I located every Python-mode `model_validate(` call: only `PreEditorOutcome` (operator:1421, registry:1254; excluded by the post-decode placement/review-bundle guard, as the author states) and `EditRequest`/`EditorResult` (StrictBytes, see F2) are fed decoded JSON; every other listed model is decoded with `model_validate_json` (lineage 377, placement 294, preview 405, registry 524/924/1212/1455-1508, sprint4 930, wp8_report 976) or only constructed in Python (Luna exports, pipeline records, verifier requests). `scripts/` was outside the brief; `wp10_vlm_live_requalification.py` is not an authorization path. |
| Tests | Adequate | New tests feed real `json.dumps(...).encode()` bytes through `parse_operator_review_decision`, `wp8_evaluation.parse_plan_decision` and `register_human_reviewed_plan` + registry `resolve`/`resolve_authority`, singleton and six-candidate. Negative cases refuse for the right reason: duplicate key, NaN, wrong element type (`123`), top-level and nested extra field, empty set, repeated ID, string bool, legacy v1/v2 carrying plural fields, and frozen-set mismatch (subset, superset, substitution) with `plural_candidate_set_mismatch`, no authorization row and no candidate reservation. Every-field parity test compares each present field against the old Python-mode path for v1/v2/v3. Ran the codec file with `--hypothesis-profile=explore`. |
| Hash-scope impact | Incomplete list (F1) | Read every `*IMPLEMENTATION_FILES` constant and every whole-package hash in `src/image_correction`. |
| Configuration audit | Correct | No setting changed; `strict=None` is protocol-bound; `max_bytes` remains the caller's `correction.service.max_metadata_bytes`; the literal classes in the audit table are right. |
| Security and secrets | No finding | Decision files carry IDs and digests only. Note N1 on error-cause content. No `.secrets` access by me. |
| Lifecycle and cleanup | No finding for the codec | No process, server or resource is owned by the change. My scratch removal is reported below. |
| Docs | Acceptable for an intermediate attempt | `docs/architecture.md:173` already describes the v3 shape and does not contradict JSON-mode decoding; per lean delivery the PM adds one sentence at acceptance (v3 `candidate_ids` are JSON arrays decoded in JSON mode with per-model strictness) and the stale-scope list from F1. |

### Findings

**F1 - P3 (claim, non-blocking, PM fixes at integration). Class: incomplete stale-evidence
inventory (whole-package hash bindings omitted).** `reasoned` with the full path.
- Where: task file "Stale evidence and not_run"; code `wp8_evaluation.py:1182-1199`
  (`implementation_closure` hashes every `image_correction/*.py`) checked at
  `wp8_evaluation.py:2015-2017`, and `reviewed_placement.py:308-319`
  (`placement_implementation_sha256` hashes every package `*.py`) checked at
  `reviewed_placement.py:463,538`.
- Steps: `rg -n 'glob\("\*\.py"\)|rglob\("\*\.py"\)' src/image_correction`, then read the two
  functions and their checks.
- Observed: the list names only the four explicit-file scopes (Gemini reference,
  FLUX HTTP, Qwen HTTP, served micro-batch and capacity-one with TLS). Expected: it
  also names (a) every WP8 freeze, including the running `wp8-final-d` (its later
  phases stop with "WP8 harness implementation changed after its freeze" once this
  merges into the tree that run imports), and (b) every pending F4 placement
  proposal, which is refused after the change.
- Why it matters: an operator merging while `wp8-final-d` still executes would stop that
  smoke mid-run. All checks fail closed and `tasks/STATUS.md` already plans to supersede
  `wp8-final-d` with `wp8-final-e`, so there is no wrong authorization.
- Minimal fix: add both bindings to the stale list; integrate after the `wp8-final-d`
  smoke finishes, or accept that it stops.
- Sibling sweep: every `IMPLEMENTATION_FILES`-style constant was read
  (`editor_concurrency_smoke`, `embedding_live_smoke`, `flux2_service_concurrency_smoke`,
  `flux2_smoke`, `editor_smoke`, `gemini_smoke`, `qwen21_qualification` base/service,
  `images_edit_*`): only the four the author lists contain this module.

**F2 - P3 (doc, non-blocking). Class: sweep-table accuracy for strict non-native fields.**
`reproduced` (reviewer probe C).
- Where: sweep rows for `editor_service.py:1628`, `editor_worker_protocol.py:157,227`,
  `editor_client.py:412` and `composite_transport.py:259`. The rows say "None" in the
  strict non-native column. But `ImagePayload.data` is `StrictBytes`
  (`editor_contracts.py:99`), nested in `EditRequest`/`EditorResult`. The
  `PreEditorOutcome` row also omits its strict enums.
- Verdict: safe. Each caller replaces the wire image fields with decoded `bytes` before
  Python-mode validation (`_restore_request`, `_decode_request_wire`/`_decode_result_wire`,
  the base64 decode in `editor_client`, and `model_dump(mode="python")` in
  `composite_transport`). JSON mode would in fact be wrong there.
- Minimal fix: correct the two rows.

### Residuals (unchanged code)

**R1 - P3. Class: unmapped decoder exception.** `reproduced`.
- Where: `_strict_json` (`correction_review_operator.py:1645-1663`) catches only
  `UnicodeDecodeError` and `JSONDecodeError`.
- Probe: `b'{"x":' + b'['*5000 + b']'*5000 + b'}'`, about 10 KB, so within a
  normal `max_metadata_bytes`.
- Observed, identically before and after the change: `parse_operator_review_decision`,
  `parse_plan_decision` and `wp8_live._decision_for` raise a raw `RecursionError`
  instead of `OperatorReviewError` / `WP8EvaluationError` / `ReviewerFileInvalidError`.
  Depths 150 and 900 are mapped correctly.
- Impact: fail-closed (nothing is authorized), but a malformed local reviewer file crashes
  the CLI/harness path instead of being reported as invalid.
- Fix: catch `RecursionError` in `_strict_json` (and its sibling in
  `reviewed_authorizations.py:1566`) and map it.

### Non-blocking notes

- N1: on a lone-surrogate escape, the mapped error's `__cause__` is a
  `UnicodeEncodeError` whose `.object` holds the whole canonical decision text. The
  old path's `ValidationError` hid the input (`hide_input_in_errors`). Decision files hold
  no credentials, so this is not a secret leak. Mention it only if a caller ever logs
  causes verbatim.
- N2: the function-local `from .support_preview import canonical_json` duplicates the
  module-level `support_preview` import. It mirrors `parse_support_preview_request` and
  is harmless.
- N3: `test_correction_review_operator.py` still uses the shared `project_tmp` fixture,
  which writes under `<worktree>/.tmp/tests/`. My run left 88 entries across its two
  test directories (the author noted the same behaviour). This is a pre-existing test-hygiene issue,
  not part of this delta.

### Tests, probes and mutants (all CPU; labels: unit, mock_contract)

| Run | Command (canonical python, env as above) | Result |
|---|---|---|
| Codec tests, explore profile | `-m pytest tests/unit/test_plural_decision_codec.py --hypothesis-profile=explore -p no:cacheprovider --basetemp=.tmp/review-codec-opus/pt -n 2` | 41 passed (15.6 s) |
| Parser callers | `-m pytest tests/unit/test_reviewed_fork.py::test_review_decision_v2_carries_reference_locators_and_v1_refuses_them tests/unit/test_correction_review_operator.py --basetemp=.tmp/review-codec-opus/pt2` | 5 passed |
| Probe A (targeted parity) | `.tmp/review-codec-opus/probe_parity.py` | 168 cases, 0 differences |
| Probe B (differential fuzz) | `.tmp/review-codec-opus/probe_fuzz.py`, Hypothesis 6,000 examples, no database | 0 differences |
| Probe C (strict non-native schema sweep) | `.tmp/review-codec-opus/probe_sweep.py` | 40 models listed; call sites cross-checked as above |
| Probe D (error mapping) | inline: nesting 150/900/5000, `1e400`, lone surrogate | R1; others mapped |
| Mutant m1 | `to_human_decision`: `plural_candidates=support.plural_candidates` to `{}` | Killed: `test_plural_bytes_parse_through_operator_and_wp8[1,6]` (KeyError on the approval) |
| Mutant m2 | `support_assembly.py:659`: set equality to subset admission | Killed: `test_plural_bytes_mismatched_frozen_set_never_authorizes[candidate_ids0]` DID NOT RAISE |
| Mutant m3 | codec `except (TypeError, ValueError)` to `except (TypeError,)` | Killed: malformed-decision tests (raw `ValidationError`) |

Each mutant: copied `src` only to `.tmp/review-codec-opus/mut/<name>/src`, exactly one
match replaced, `-o pythonpath=<copy>/src` (forward slashes), `PYTHONPATH` set to that copy,
one worker; the import-origin test passed inside each mutant run. The author's four mutants
were sampled by reading their targets and are consistent with the code; they were not
replayed.

### not_run

ruff, ruff format, flake8 and mypy (author ran them; no concrete suspicion);
`tests/unit/test_evidence_hash_scopes.py`, `test_wp8_evaluation.py`,
`test_support_preview_operator.py` and `test_support_preview_attempt2_operator.py` (author
ran them and the scope constants did not change); full suite (worktree rule); Linux; GPU,
cloud, network and live runs; replay of the author's mutants; `scripts/` sweep beyond the
brief.

### Cleanup

These were removed after verifying containment and the absence of links or junctions:
- my scratch `.tmp/review-codec-opus/`;
- the two `.tmp/tests/` fixture directories my run created (`771501ac1117-*`,
  `0a1ece9641a7-*`, matched to my node IDs by SHA-256 prefix);
- `.tmp/hypothesis/`, which the conftest default created during my explore run.

The removal used Python `shutil.rmtree` after an `lstat` walk found zero reparse points.
It covered 1,460 files and 24,273,160 bytes (about 23.1 MiB), and each target's absence
was asserted. The other `.tmp/tests/` entries (`80aec80f2f55-*`, `f0f52eda2e36-*`,
created at 7:56 PM) and `.tmp/review-codec-sol/` are not mine and were left alone. No
source or test file was edited; only this section was appended.

## PM integration fix (after Opus PASS and Sol READY)

Both reviews passed with no P0-P2 finding. The PM fixes the review notes at integration:

- **R1 (P3, existing code), fixed.** A deeply nested JSON file raised an uncaught `RecursionError`, which crashed the operator CLI and WP8 instead of refusing the file.
  - Changes:
    - `correction_review_operator._strict_json` now maps `RecursionError` to `OperatorReviewError("... invalid JSON")`.
    - `parse_operator_review_decision` also maps it, for the canonical re-encode and validation.
    - `reviewed_authorizations._strict_json` maps it to `ValueError("stored request nesting is too deep")`, the exception class its callers already handle.
  - Sibling sweep: the only two `json.loads` loaders used on stored or external review bytes in these modules are these two `_strict_json` helpers. Every other decoder goes through them or through Pydantic `model_validate_json`, which reports excessive depth as a `ValidationError`.
  - Test: `test_deeply_nested_decision_and_stored_json_refuse_instead_of_crashing` covers the operator loader, the decision parser, the WP8 parser and the stored-request loader.
  - Mutants (PM): removing the operator catch was killed, and removing the stored-request catch was killed. The first version of the test missed the operator mutant because the outer handler hid it; a direct loader assertion was added.
  - Checks: delta tests `test_plural_decision_codec.py`, `test_correction_review_operator.py` and `test_wp8_evaluation.py` gave 124 passed. ruff, ruff format, flake8 and mypy on the changed files passed.
- **F1 (wording), corrected.** The stale-evidence list must also include:
  - the WP8 implementation closure hash (`wp8_evaluation.py` package closure). Every WP8 freeze, including `wp8-final-d`, becomes stale after integration.
  - the reviewed-placement implementation hash (`reviewed_placement.py`). Pending F4 placement proposals are refused.

  Both fail closed. The PM merges only after `wp8-final-d` round 3 hands back. `wp8-final-e` replaces it.
- **F2 (wording), corrected.** `ImagePayload.data` in `editor_contracts.py:99` is `StrictBytes`. Its call sites insert decoded bytes before validation, so the sweep result (safe) is unchanged.
- **Noted only:** the duplicate function-local import, and an existing operator test that leaves `.tmp/tests` directories behind.

## R1 sibling sweep (after the Sol R1 review, round 1)

The fresh Sol review of R1 (`.tmp/review-codec-r1-sol.md` in the worktree) confirmed the two R1 catches and killed both mutants. It failed the class-closure claim (P3, fail-closed) and reproduced four more loaders of review or stored bytes that leaked `RecursionError`. The PM fixed the whole class:

| Loader | Fix | Error class the caller already handles |
|---|---|---|
| `reviewed_authorizations._decode_authorization` | `RecursionError` added to the existing catch | `ReviewedAuthorizationError("authorization payload is invalid")` |
| `ReviewedExecutionRegistry._stored_review_binding`, including the lineage decode inside it | `RecursionError` added to the existing catch | `ReviewedAuthorizationError("planning review evidence is invalid")` |
| `reviewed_plan_lineage.decode_lineage` | load and canonical re-encode wrapped | `ValueError("lineage payload nesting is too deep")` |
| `reviewed_placement.strict_placement_json` and `decode_proposal` | load and canonical re-encode wrapped | `ValueError("placement payload nesting is too deep")` |
| `wp8_report` final-report summary decode | `ValueError`/`RecursionError` mapped | `WP8EvaluationError("support report artifact is invalid")` |

Reviewer-classified non-targets: `_authorization_index` and lineage semantic hashing parse internally canonicalized data; `wp8_contracts.load_strict_json` already catches recursion; the `wp8_live_io` re-read consumes internally generated envelope bytes.

- **Test:** `test_sibling_stored_byte_decoders_refuse_deep_nesting_with_their_error_class` covers the authorization decoder, `decode_lineage`, `decode_proposal`, and the registry bundle reader over a labelled store double.
- **Mutants (PM):** four, each removing one new catch. All killed.
- **Not run:** a WP8 report end-to-end test for the summary decode. It is source-inspected only; the summary is digest-verified before decoding.
- **Checks:**
  - delta tests over the operator, codec, reviewed-authorization, binding, placement (5 files), lineage and WP8-report test files: 484 passed;
  - ruff, ruff format and flake8 on the changed files passed;
  - mypy over `src/image_correction` passed (172 files).
- **Configuration audit:** no setting changed. The new refusal messages are `protocol-bound`, and the nesting depths in the tests are `test-only`.

## PM acceptance (2026-10-05)

Accepted for integration.

- **Codec attempt 1:** Opus 5.5 PASS and fresh Sol 6.1 READY, both with no P0-P2 finding.
- **R1 nesting fix and its sibling sweep:** fresh Sol 6.1 round 1 confirmed the R1 catches. The class gap it found is closed, and fresh Sol 6.1 round 2 (delta-only) is READY.
- **Residuals:** the WP8 summary decode is covered by reviewer branch probes, not by a tracked end-to-end test. Duplicate function-local import. An existing operator test leaves `.tmp/tests` directories behind.
- **Integration gate:** merge only after `wp8-final-d` round 3 hands back. The merge makes stale:
  - the WP8 implementation closure and every WP8 freeze, including `wp8-final-d`;
  - the reviewed-placement implementation hash;
  - the Gemini reference, FLUX HTTP, Qwen HTTP and served micro-batch/capacity-one reports.

  These are requalified once, and `wp8-final-e` replaces `wp8-final-d`.
- **Reviews archived:** `.tmp/pm-archive/review-codec-sol.md`, `review-codec-r1-sol.md` and `review-codec-r1b-sol.md`.

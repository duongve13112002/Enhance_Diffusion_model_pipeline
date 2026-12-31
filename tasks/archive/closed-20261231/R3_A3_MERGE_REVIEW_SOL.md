> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 merge-resolution review

**VERDICT: PASS — merge-resolution scope.** No P0-P2 defect found. Two non-blocking P3 residuals: N1 is an unnecessary automatic-placement call; N2 is an inherited A3 test-inventory failure. This is not release qualification.

## Task brief

- Role: fresh high-risk reviewer; assigned GPT-6.1 Sol, high effort, Codex host. No delegation or additional skills.
- Candidate: `59f5541d8e1db6c85d948b95cc6d53752b106f17`, branch `r3-integration-20261008`; parents `4d3bee1` and `557667e`, common ancestor `b224098`.
- Scope: decision-112 first review of merge resolutions and necessary shared-path interactions; accepted parent implementations are not reopened.
- Output: this review only. At the user's later direction, tests and three temporary mutants use an isolated `59f5541` source copy; tracked runtime files are never edited. No Git metadata writes, installs, external network/provider/model/GPU calls, secret access, commit or publication.
- Acceptance: preserve both parents' authorization, evidence, deadline, cancellation, parser, storage and cleanup invariants; validate attested ADD fixtures and off-mode identity; classify every test failure.
- What was already done: read resolver research/audit and reconciliation; inspect remerge diff and three-way function comparisons; independently reproduce all nine full profile identity payloads and digests.
- What must not be repeated: parent acceptance reviews, ruff/mypy, full suite, established residual parent controls, historical evidence rebinding.

### Research required before code

No implementation. Inspect project-owned union paths and local installed asyncio source for admission cancellation; reuse accepted A8/A9, DV2, placement, depth and fixture-cleanup evidence. No external API or dependency changes.

### Configuration impact

None: review adds no runtime setting, schema, profile, default or literal. Temporary mutants in the isolated source copy remove one existing check/propagation at a time solely to test regression coverage, then restore exact bytes. Existing store retry/backoff, reference TTL/margin/retention, candidate deadlines, placement semantic tables, protocol bounds, identity projections and model/resource profiles remain the audit subjects.

### Research evidence

| Question | Primary source/version | Read | Finding | Class |
|---|---|---|---|---|
| Merge-only delta | `git show --remerge-diff 59f5541`; both parents and `b224098` | raw | 12 source conflicts plus correction-jobs test; other resolution interactions include parser inventory, refusal precedence and fixture/pin reconciliation | source-verified |
| Resolver intent and audits | `tasks/R3_INTEGRATION_TASK.md`, A3 merge/reconciliation | raw | Union requirements, inherited residuals and all 18 assertion attributions documented | documented |
| Admission and cancellation | `admitted_threads.py`, `auto_reference_access.py`, local CPython 3.12.10 asyncio | raw | Direct admitted await reaches the revoking waiter; backing ownership remains until actual completion | source-verified |
| Off identity | Fresh `git archive --format=zip <commit> src configs` for both parents and candidate; isolated canonical Python children | experiment | All nine full identity payloads/digests equal between integration parent and candidate; all 52 changed fields relative to A3 match the recorded attribution | experiment |
| Fixture ownership | `tests/conftest.py`, `tests/fixture_cleanup.py`, parent source | raw | Strict test-owned cleanup and explicit connection closure retained | source-verified |
| Extra field-inventory failure | Original first assertion at `test_reviewed_authorization_bindings.py:706`; isolated `4d3bee1`, `557667e`, `59f5541` dataclass imports | raw and probe | A3 and merge have the identical two omitted ephemeral fields; integration passes | experiment |

## Review evidence

### Coverage (single exhaustive pass)

| Dimension | Merge-specific coverage | Disposition |
|---|---|---|
| Correctness | All 13 conflict files; AST function comparison against both parents and common ancestor; automatically merged intersections; refusal precedence and candidate deadline propagation | No blocking wrong result identified; N1 below |
| Edge/failure paths | UTF-8/16/32 and depth unions, duplicate/nonfinite rules, ADD/REPLACE/corrupt-attestation controls, missing/stale authority, failed publication, ambiguous purge and deadline equality | Covered by final focused results below |
| Security/authorization | Registry registration/load re-resolve F4 authority; support preflight independently applies content predicate; automatic grants remain registry-minted, nonserializable and admission-bound; no production test bypass added | Both authorization designs retained |
| Evidence binding | DV2 identity/role acknowledgment tuple, current stored ledger/plan/auto evidence, relation approvals and v2/v3 codec, implementation import closure, all 18 profile assertions | Nine fresh full payloads/digests match parent; field attribution exact |
| Configuration | Resolver impact/research/audit checked before runtime probes; retry/backoff, TTL/margin/retention, placement veto overrides, candidate deadlines, named wire/storage bounds and off identity | Row audit below; N1 is missing-prerequisite work suppression |
| Lifecycle/cleanup | U/B/L order and final release admission, backing operation ownership after cancellation, bounded 176a retry, no-clobber/index ordering and revocation cleanup, terminal/expiry retention, SQLite closure and strict fixture teardown | No weakening found in union; scoped runtime checks completed |
| Tests | Existing conflict-path files, all `test_auto_reference*.py`, evidence scopes, depth/DV2/ownership; three riskiest resolution mutants only | 3/3 killed; failures fully classified below; no lint/mypy repeat |
| Docs | A3 merge/reconciliation source claims, both research/audit tables, parent receipts, 18 field attributions, S8 documented behavior; AGENTS/CLAUDE byte identity | N1 contradicts the no-call prerequisite on the new automatic path; other resolution claims consistent |

### Conflict resolutions and sibling sweep

| File | Resolved union / callers traced |
|---|---|
| `correction_jobs.py` | JSON-bound imports coexist with file locks; transaction-bound placement reader and `AutoReferenceUse` both remain. `_read_artifact(connection, id)` retains path/inode/size/hash checks through `_read_artifact_record`, and refuses automatic raw-image reads/rights-revoked derivatives. Purge-marker parse is bounded with original error mapping. Publication retains strict attestation decoding, no-clobber winner validation and post-publication terminal/purge checks with owned-file removal. |
| `correction_jobs_api.py` | Relation candidate attestation, v3 authorization media type and forwarding remain alongside authenticated owner revocation, precise purge outcomes and retention shutdown. |
| `correction_pipeline.py` | Separate omitted-when-empty relation envelopes (max 1) and automatic assignments (max 512); existing private authority survives `model_copy`. Compiler, editor, technical/composite/visual verifier and finalizer retain dispatch gates; relation evidence remains in replay/result projections. |
| `editor_client.py` | Bounded response parsing retained; explicit carrier extraction does not replace metadata, capability, digest or output validation. |
| `editor_service.py` | Bounded request metadata parsing and byte extraction coexist with scheduler admission/lifecycle and configured artifact identity. |
| `editor_worker_protocol.py` | Bounded framed JSON, exact field/version/generation checks, frame/batch limits and byte serialization remain. No worker-version change. |
| `flux2_private_http.py` | Bounded response/provenance decoding plus explicit bytes; original implementation closure and evidence/currentness validations retained. |
| `openai_embeddings.py` | `_embed` directly awaits admitted work, retaining detached backing ownership on cancel and DV2's `(result, acknowledged)` return. Public `embed`, role probes, input validation, header/identity validation and close drainage traced. An outer shield would hide synchronous cancellation revocation. |
| `openai_images_correction_route.py` | Composer still resolves placement; assembled work receives the candidate deadline before the runner, then A3 finalization uses that same candidate deadline. Owned HTTP call cleanup remains in `finally`; QCS sizing survives. |
| `requirement_runtime.py` | Ordinary semantic factory and auto stage both retained; configured veto table reaches synthesis limits. Absent guard suppresses ordinary placement but fails to suppress automatic placement: N1. |
| `reviewed_authorizations.py` | Stored binding returns ledger, plan and validated automatic evidence together. Relation v3 projection and v2 omission coexist with rejection/removal of ephemeral route overlays. Registration, resolve, manifest/import and automatic-grant freshness still reach the real ADD authority check. |
| `support_assembly.py` | Strict stored parser and relation ceiling retained; preflight still requires real introducing-content authority before SAM. Effective automatic reference IDs extend reviewed IDs; relation masks and automatic assignments propagate independently. |
| `test_correction_jobs.py` | Depth-before-candidate-insert regression and typed WAL fixture retained with every explicit SQLite `closing(...)` context. |

Automatically merged siblings checked: `correction_production._candidate_flux_budget_fits` preserves first compiler refusal, then first input refusal; fitting routes still win. New A3 bundle/error/audit/reply/marker parsers use request 32 or stored 64 with existing duplicate/nonfinite hooks. Closed depth and release-reader inventories remain exact. Gemini and OpenAI Images routes pass `resolve_placement` after automatic allocation into composer/support assembly. No resolver mock, relaxed validator, production bypass flag or test-only production branch was introduced by reconciliation.

SQL/state audit: all **70** integration-parent SQL string literals and all **73** A3-parent SQL string literals exist unchanged in the candidate (whitespace-normalized AST inventory). `_initialize`/`_connection` equal A3; `_placement_transition`/`_require_completion_proof` equal integration; `_write_transaction` equals both. This inventory is secondary evidence; call tracing checks the actual execution paths. `PROTOCOL_VERSION` is **`editor-worker-1` in all three trees**. Named schema identities and strict field validation are preserved; the additive relation and automatic fields retain their parents' empty-field omission rules.

### N1 — P3, automatic placement omits the absent-guard prerequisite

- **Bug class/root cause:** inconsistent prerequisite gating between two placement composition paths.
- **Location:** `src/image_correction/requirement_runtime.py:361-368`; compare the retained ordinary-auditor guard at lines 297-304. `_synthesize_absent` calls its placement transport at `auto_reference_synthesis.py:815`.
- **Observed:** a validated profile with automatic mode, `synthesize_absent_add=True`, enabled placement planning and no `placement_semantic_guard` builds placement limits/transport. A labelled absent-cat synthesis consumes **one scripted placement call** and returns `decision=reference_edit`, `reason=synthesized_edit`.
- **Expected:** refuse or cap the automatic synthesis before its placement call when the semantic prerequisite is absent, matching accepted S8: `R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md:480,511,551` and `docs/note/N056-semantic-negation-and-count-truth.md:195`.
- **Why non-blocking:** this is unnecessary work/proposal production, not executable authority. `ReviewedExecutionRegistry._validate_review_binding` still resolves the durable attested child and refuses without it (`reviewed_authorizations.py:1107-1113`); support preflight independently refuses (`support_assembly.py:701-726`). Defaults keep synthesis off. No P0-P2 wrong authorization, data loss or deadline bypass was demonstrated.
- **Minimal fix:** treat absent semantic guard as an unavailable automatic ADD prerequisite before constructing/calling the placement path; retain an explicit setup refusal or the existing fail-closed reason. Do not synthesize a default guard or weaken F4 authority.
- **Classification:** reproduced CPU labelled-double call; downstream authority refusal is source-verified and covered by the combination regressions.
- **Sibling sweep:** present non-default guard reaches the automatic table; ordinary placement already suppresses the absent-guard call; disabled/absent planning and wrong audit protocol refuse configuration; synthesis-off skips the path; REPLACE remains independent; attested ADD/corrupt attestation/no-authority controls retain their security assertions. This is a merge interaction, not a reopened accepted-parent authorization finding.

Reproducer (save under owned `.tmp`, canonical Python `-s -B`; common environment below). All imports are existing test helpers; `forbidden` prevents model/network activity. The synthesis transport is explicitly a CPU double.

```python
import sys
from pathlib import Path
from dataclasses import replace
root = Path.cwd()
sys.path[:0] = [str(root), str(root / "tests/unit")]
from test_auto_reference_config import _references, _with_references
from test_auto_reference_synthesis import (
    _decide, _keyword, _placement, ScriptedPlacement, SynthesisSettings,
    CAT_ID, UNCHANGED, cat_reply,
)
from image_correction.audit_plan import EditOperationKind
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.requirement_runtime import auto_reference_stage_from_settings
data = _with_references(_references(synthesize_absent_add=True))
data.pop("placement_semantic_guard", None)
settings = RuntimeSettings.model_validate(data)
resolved = replace(load_runtime_settings("configs/dev.yaml", root), settings=settings)
def forbidden(*args, **kwargs):
    raise AssertionError("no model or network work")
stage = auto_reference_stage_from_settings(
    resolved, planner_settings=settings.requirement_planner,
    client_context=forbidden, client_factory=forbidden,
)
transport = ScriptedPlacement(reply=cat_reply())
result = _decide(
    (_keyword("K1", CAT_ID, "absent", query="cat"),), plan=UNCHANGED,
    settings=SynthesisSettings("on_vlm_mismatch", True, EditOperationKind.REPLACE, True),
    placement=replace(_placement(transport), limits=stage._placement_limits),
)
print(len(transport.calls), result.outcomes[0].decision, result.outcomes[0].decision_reason)
# Observed: 1 reference_edit synthesized_edit
```

### N2 — P3, inherited exact field inventory omits A3's ephemeral fields

- **Bug class/root cause:** stale exhaustive test inventory after an accepted parent added runtime fields.
- **Location:** `tests/unit/test_reviewed_authorization_bindings.py:706` (first assertion); missing `auto_references` and `auto_reference_use` from the expected `SupportAssemblyRequest` field set.
- **Steps/observed:** the focused run reproduces an AssertionError with exactly those two extra fields. A canonical-Python, isolated-source probe evaluates the unchanged first assertion against fresh `4d3bee1`, `557667e` and `59f5541` exports. Integration passes; accepted A3 and merge both fail with the identical two fields and no missing field. The test's first assertion is unchanged relative to A3; integration only added its separate relation-evidence inventory row later in the same test.
- **Expected:** the exact inventory names both ephemeral fields and records their binding/exclusion responsibilities; adding an unknown field must still fail.
- **Minimal fix:** update that inventory with explicit decisions for route overlays and registry-minted use authority; retain tests proving nonempty overlays cannot be persisted and empty fields do not change authorization bytes. Do not delete the assertion or serialize the new fields.
- **Why non-blocking here:** inherited from accepted A3, outside the merge-resolution delta; production already rejects route overlays at `_encode_authorization` and independently strips empty ephemeral fields. Current grant/reload/consumer tests cover authority validation. This is a failing test residual beyond the known 16 environment failures, not a new authorization weakness. The PM must resolve it before the canonical full-suite batch.
- **Classification:** reproduced candidate test plus exact-assertion parent controls; no full parent suite replay.
- **Sibling sweep:** `SupportAssemblyEvidence.relation_envelopes` has its intended integration inventory row; auto field serialization, empty omission, real registry reload, bound use dispatch and reader/source inventories were checked. No other missing support-request field appeared in the exact set difference.

The parent probe's essential assertion is the original test expression: `{field.name for field in dataclasses.fields(SupportAssemblyRequest)} == <unchanged expected set>`. It imports each commit from its own exported source and asserts that origin. Observed extra sets: integration `[]`; A3 and merge `['auto_reference_use', 'auto_references']`.

### Configuration audit (resolution delta)

No setting/default/profile/schema choice is added by this review. The resolver's audit is present and covers both operational intersections and fixture/pin reconciliation. Accepted parent resource/model/provider/device choices retain their owning audits. Retained numeric bounds and sentinels are protocol/safety constants, not hidden deployment settings.

| Value/behavior | Configuration / validation | Profile/example | Override/failure coverage | Literal class |
|---|---|---|---|---|
| Handoff attempt count | `correction.store.handoff_max_attempts`, strict 1..100; same production factory/limits | Ten incoming profiles declare 3 | A9/A9-fix1 count 7, invalid values, exact-cap/retry tests | configurable |
| Handoff backoff | `correction.store.handoff_retry_backoff_seconds`, finite >0..60 | Same profiles declare 0.05 | A9/fix1 0.123 and failure matrix | configurable |
| SQLite wait/publication | `busy_timeout_ms`; nonblocking B, owned staging/inode validation, no-clobber publication | Existing correction store profiles | Correction-jobs 321-ms override; A8 storage/revocation/publication cases | configurable wait; safety-bound publication |
| Reference lifetime | `use_lease_ttl_seconds`, `expiry_safety_margin_seconds`; finite validated values bounded by request/rights | Existing reference profiles | Auto config/use/release/expiry/cancellation tests | configurable |
| Retention cadence | `retention_sweep_interval_seconds`; required valid cadence for retained state | Existing correction profiles | Auto artifacts/storage/API expiry and recovery | configurable |
| Mode/off identity | `references.mode`, synth flags; inert off/absent projection excludes only named A3 settings | Nine loaded profiles, plus inherited invalid SGLang example | Off golden; A9 absent/off/auto count/backoff override; all nine independent snapshots | configurable; protocol-bound projection |
| Candidate vs support deadline | Existing configured timeouts, absolute job deadline and context monotonic deadline | Existing service profiles | Distinct support/candidate route fixture; deadline equality, cancellation; M3 killed | configurable; safety-bound comparison |
| Placement semantic vetoes | `placement_planning`, `placement_semantic_guard`; validated limits/table | Dev, Linux-H200 and correction service | Non-default toy/doll/ball automatic-stage regression; N1 absent-guard probe | configurable; safety-bound authority |
| Stored/wire JSON depths | Existing `MAX_STORED_JSON_DEPTH=64`, `MAX_REQUEST_JSON_DEPTH=32`; scan before recursive decode | Existing protocol families | Six-site UTF/depth union tests; closed parser inventory | protocol-bound |
| Relation and assignment fields | Existing bounds 1 and 512; exact identity/reference checks, empty omission | Relation modes remain explicit in profiles | Pipeline/support, relation codecs, auto assignment and off-byte golden | protocol-bound |
| Durable authorization | Existing v2/v3 relation projection; no ephemeral carrier/authority serialization; F4 content predicate | Existing authorization protocols | Registry binding/corruption/ADD controls | protocol-bound schemas; safety-bound authority |
| DV2 acknowledgments | Existing opt-in headers and identity contract; exact response role/identity | Existing embedding profiles | Embedding/DV2 and combined admission/ack cancellation regression; M1 killed | protocol-bound |
| ADD fixture and pins | Existing proposal/attestation/decision/child APIs; test-owned ids, masks and five-minute deadline; immutable exported expected hashes | `placement_fixture("A3")`; nine pin rows | Actual registry execution, corruption, missing-authority refusal; G/A assertion pairs | test-only |
| Review paths/cache/workers/mutants | Canonical interpreter, selected source origin, owned scratch; at most two workers | Review runner only | Session/worker origin assertions; exact-byte mutant restoration | test-only |

### Independent off-mode identity and attribution

Fresh, isolated `git archive --format=zip <commit> src configs` exports were computed at **4d3bee1, 557667e and 59f5541**. Each canonical-Python child asserted its own `image_correction` origin. Candidate and integration-parent **entire identity payloads**, not just their digests, compare equal for every profile. All **52** field differences relative to A3 exactly match the archived field-level attribution; each has an intended owning commit. A9 imports the shared golden table, so the nine G and nine A assertions have the same individually identified attribution. The original three gate/outcome pins remain unchanged.

G = off-golden profile assertion; A = A9 retry-digest assertion. This table names all 18 parameterized assertions.

| G/A profile | Recomputed parent = candidate SHA-256 | Intended field attribution |
|---|---|---|
| `configs/dev.yaml` | `a44f05c43be4a8f88a56ae891abdfd2f7c4c197d68c714a1f9b6047bc1fe9053` | C07 relation mode; semantic guard; E2 identity; QCS condition-size policy on two services; QPREF route order/rounds/candidate and job timeouts; approved WeeLLM pins |
| `configs/linux-h200.yaml` | `c3ef2ea215d8f15a636ecbef4b40b727b588245e7291df5b3b709292effccf88` | C07 relation mode, semantic guard, E2 identity |
| `configs/services/correction.example.yaml` | `6baf684fa3954685f9b312aea8849ebd934f7a1fefeca4ec987181bf90d8f631` | C07 relation mode, semantic guard |
| `configs/external-vllm-omni-flux2-klein-9b.example.yaml` | `84638aeab7e8d0d02eb0c5e0019175282bdab580ff9e64f27c948ff69fc194c5` | C07 relation mode, E2 identity |
| `configs/external-vllm-omni-flux2-klein.example.yaml` | `33d5661ed3e83b7e3028df20778adfbf87123f2d2200d2682799891ce7f55a63` | C07 relation mode, E2 identity |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `afb012ff9ebdcdbcbf4a3369b6c0b661c9f938c607b24a88bf8edf8436e72dec` | C07 relation mode, E2 identity, approved WeeLLM pin |
| `configs/r1-gemini-planner-e2e.example.yaml` | `273e064e2a9afe4f0a0ae87a9f1fb7704830431cd821b20598cabdb4839d3aec` | C07 relation mode, E2 identity |
| `configs/r1-private-flux-evaluation.example.yaml` | `a5aca140bedacf55e232d08fc9c8bdc9cbc14a6adc437170ad7b3d9bd443bca8` | C07 relation mode, E2 identity, approved local/route WeeLLM pins |
| `configs/r1-white-mug-e2e.example.yaml` | `402907441d8b6bf2b8b123b591940309ce5957535c93138732c77f0e5f1f4e17` | C07 relation mode, E2 identity |

Exact field owners checked against Git source/profile changes: `b557f49` (`correction.support_preview.relation_envelope_mode`); `d48185e` (`placement_semantic_guard`); `339e4a7` (`knowledge.embedding.family`, `.modalities`, `.allowed_image_media_types`); `c5ba2c6` (`editor.local_services.{qwen-image,qwen-image-2048}.qwen_image.condition_size_policy`); `c44532d` (`correction.candidate_policy.ordered_service_ids`, `execution.max_edit_rounds`, correction candidate/job timeouts); `e2e93c8` (per-service `weellm_revision` / per-route `runtime_revision`). No automatic-reference identity delta is hidden in off mode.

### Checks, commands and limitations

Native Windows, canonical read-only Python **3.12.10**, pip **25.0.1**, selected copied-source origin asserted in controller/workers/children. No Linux/GPU/live/provider/CI inference is claimed. Existing parent controls for the 16 missing-worktree-venv failures have identical failed-node sets; all 16 candidate nodes match that set and retain `ProjectPathError: Required project path does not exist`. Their parent controls were not rerun. N2 is separately proven inherited and is explicitly outside that 16-node set.

| Check | Actual result |
|---|---|
| Main 50-file frozen-source selection | 2,388 passed, 25 failed, 11 skipped; 4,147.58 s. Eight failures stop at the QCS helper's origin assertion because the additional `QWEN_EXPECTED_SOURCE_ROOT` was not set; no test behavior was weakened. |
| Those eight nodes only, corrected origin variable | 8 passed, 0 failed, 10.18 s. Latest result per original main node: **2,396 passed, 17 failed, 11 skipped**; not a second broad run. |
| Failure classification | Exactly the known 15 editor-process / 1 FLUX `.venv` nodes plus N2, the inherited exact inventory assertion. No unclassified failure. |
| Additional relation/codec/API/authority and ordinary absent-guard checks | 9 passed, 0 failed, 9.63 s; exact nodes below. |
| Evidence hash scopes, included in main selection | 64 cases passed; not rerun. |
| Independent profile identity | 9/9 full integration-parent/candidate payloads and digests equal; 52 field deltas match attribution for all 18 assertions. |
| Parent inventory control | Original first assertion passes on integration and fails identically on A3 and candidate with exactly the two ephemeral fields. |
| Reviewer mutants | 3/3 killed by tracked regression calls; no import/fixture error counted as a kill; original copied bytes restored after each. |
| Frozen manifest | All 196 Python source hashes match before/after checks. No tracked runtime/test edit by this reviewer. |

Eleven skips: seven unavailable symlink privileges, one unavailable directory-link case, one Linux fork inheritance case, one Linux procfs case, one absent ignored WP12 diagnostic run. Four warnings: Starlette's deprecated AnyIO portal alias and expected fixture-refusal warnings from deliberate handle/ownership probes; no teardown error was hidden.

Reviewer mutations, executed serially with the common environment and `-n 0`:

| Mutant / resolved hunk | Focused node | Concrete kill |
|---|---|---|
| M1 `openai_embeddings.py`: restore an outer shield around response validation | `test_r3_a3_merge.py::test_embedding_identity_ack_and_admission_share_owned_response_validation[True]` | `Task.cancel must revoke before owner resumption`; admission incorrectly remains live. |
| M2 `requirement_runtime.py`: discard the configured semantic guard argument | `test_r3_a3_merge.py::test_automatic_add_synthesis_preserves_configured_semantic_veto_override` | Actual related-term set is empty instead of `{'doll', 'toy'}`. |
| M3 `openai_images_correction_route.py`: run `binding.work` instead of candidate-deadline-updated `work` | `test_openai_images_correction_route.py::test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call` (all four cases) | All four calls fail at the runner's deadline check: the deliberately incomplete labelled binding work lacks `deadline_monotonic`. This proves the resolved propagation is required; it is not claimed as a measured real-editor timeout. |

The nine additional nodes: `test_relation_envelope.py::{test_positive_envelope_is_added_and_reported,test_v2_and_v3_authorization_codec,test_jobs_api_accepts_the_v3_authorization_media_type,test_jobs_api_forwards_the_relation_attestation,test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher,test_relation_candidate_is_never_auto_accepted,test_approvals_are_revalidated_by_content_not_type}`, `test_missing_object_placement.py::test_approved_scope_spends_no_placement_call_and_routes_to_review`, and `test_r3_semantic_attestation.py::test_r3_absent_guard_spends_no_placement_call`.

Scratch: `.tmp/review-a3merge-sol/`. `git show --remerge-diff` first failed because Git tried to create temporary objects in protected metadata. Successful command redirected only temporary objects to this owned scratch:

```powershell
$env:GIT_OBJECT_DIRECTORY = "$w/.tmp/review-a3merge-sol/objects"
$env:GIT_ALTERNATE_OBJECT_DIRECTORIES = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/objects'
git show --remerge-diff 59f5541
```

No index/ref/object in `.git` was written. The initial pytest environment mistakenly appended a second `PYTHONPATH` entry and was aborted; its setup errors are excluded. WMI process enumeration was denied. A brief second launch occurred before that failed stop was noticed; both owned process trees were terminated through exact-script process ownership before the corrected run. The corrected shared-tree run later encountered a parallel reviewer's tracked-source mutant; the user confirmed that ownership and explicitly directed isolated tests/mutants. That run was also stopped, without restoring or altering the other reviewer's file. No candidate result or mutant kill is claimed from any interrupted run. The final source environment and origin assertions use `.tmp/review-a3merge-sol/src-copy`, a fresh committed `59f5541` export, as authorized by that clarification.

Runner reproduction form (the actual 50-file selection is the 27 sorted `test_auto_reference*.py` files followed by the 23 names below). The main run omitted `QWEN_EXPECTED_SOURCE_ROOT`; the displayed origin-corrected value was added for the eight-node delta and subsequent mutants. No broad rerun was performed with that correction.

```powershell
$w = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-integration'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$s = "$w/.tmp/review-a3merge-sol"
$srcCopy = "$s/src-copy"
$env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = $srcCopy; $env:R3_EXPECTED_SRC = $srcCopy
$env:QWEN_EXPECTED_SOURCE_ROOT = $srcCopy
$env:TEMP = "$s/temp"; $env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$s/hypothesis"
$env:XDG_CACHE_HOME = "$s/cache"
$files = @(Get-ChildItem tests/unit/test_auto_reference*.py | Sort-Object Name |
  ForEach-Object { "tests/unit/$($_.Name)" })
$files += @('r3_a3_merge','correction_jobs','correction_jobs_api','correction_pipeline',
  'correction_pipeline_validation','editor_client','editor_service',
  'editor_service_failure_contracts','editor_process','flux2_private_http',
  'openai_embeddings','openai_images_correction_route','requirement_runtime',
  'reviewed_authorizations','reviewed_authorization_bindings',
  'reviewed_placement_authority','support_assembly','knowledge_digest_v2',
  'json_depth','json_inventory_indirection','r3_handle_ownership',
  'fixture_cleanup','evidence_hash_scopes') |
  ForEach-Object { "tests/unit/test_$_.py" }
& $py -s -B tasks/reports/r3-integration/pytest_entry.py -p origin_guard `
  -o "pythonpath=$srcCopy" -o "cache_dir=$s/pytest-cache" -n 2 `
  --basetemp="$s/basetemp-frozen" --junitxml="$s/focused.xml" -q @files
```

The source copy was created from the independently exported `59f5541:src` tree, preserving every tracked source byte. Its 196-file SHA-256 manifest is checked before and after the remaining checks. Mutants use the same source/origin environment with `-n 0`, separate basetemps and their exact focused node selections; original bytes are copied back afterward. Full repository suite, ruff/mypy, native Linux/CI, fixed-SQLite/power-loss qualification, GPU/model/provider/network/live inference, quality/performance, historical evidence requalification and unrelated mutants are `not_run` by scope. This review does not claim release qualification.

### Cleanup and final Git receipt

- Every review runner completed; successful read-only process enumeration found **zero remaining owned review runners**. Peer/process tests retain their own join/reap assertions. No server was started by this reviewer.
- **Automatic approval review rejected the guarded native PowerShell deletion of `.tmp/review-a3merge-sol` before execution, with `blocked by policy`.** No deletion, alternative deletion, escalation or permission workaround was attempted. **0 bytes reclaimed.** A subsequent read-only inventory confirms **12,464 files / 230,422,042 logical bytes retained** (about 219.7 MiB), zero reparse points. Raw logs/XML, commands, frozen manifests, parent exports and restored mutant source are retained there; the report's counts above summarize the cited evidence.
- Branch remains `r3-integration-20261008`, HEAD remains `59f5541d8e1db6c85d948b95cc6d53752b106f17`. `git diff --name-only` is empty. Final `git status --short` contains only `tasks/R3_A3_MERGE_REVIEW_SOL.md` and the user-confirmed parallel reviewer's `tasks/R3_A3_MERGE_REVIEW_CLAUDE.md`; that report is preserved. This reviewer's sole tracked-scope write is its own untracked review file. No commit/push or Git metadata write.

## Handoff

- **Current status:** PASS for this merge-resolution review; no P0-P2 finding, not a release-readiness claim.
- **What was already done:** exhaustive resolution/caller review, full field/hash attribution, frozen-source focused checks, exact failure classification, inherited-inventory parent controls, three killed copied-source mutants and 196-file restoration verification.
- **What the next agent must do:** PM triage N1/N2; resolve N2 before the canonical full-suite batch, run the 16 interpreter-dependent cases in that batch, retain accepted A3 residuals and live/CI qualification boundaries.
- **What must not be repeated:** parent acceptance reviews, interrupted-run counts, broad tests after these unchanged bytes, unrelated mutants, historical evidence rebinding, tracked-file mutation, Git metadata writes or any deletion of the parallel reviewer's report.

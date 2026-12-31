> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QPREF Task and Configuration Audit

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R3-QPREF (decision 169a).
- **Responsible role:** Implementer.
- **Task difficulty and assigned model:** Tier 2 attempt 1, Codex GPT-6.1 Sol.
- **Reasoning effort and reason:** High; route evidence, preservation and deadline gates must be established before editing.
- **Preloaded skills:** None; project-owned configuration and CPU checks only.
- **Objective:** Prefer Qwen, then FLUX, then SDXL in dev; permit three rounds with validated deadlines; refresh stale route documentation.
- **Current status:** READY for CPU/configuration review after attempt 1 continuation; live/release acceptance remains pending batch integration and requalification.
- **What was already done:** Accepted QCS branch inherited at 8ee25ae.
- **Scope and affected files:** configs/dev.yaml, five affected test files, docs/editors.md, configs/README.md and the two QPREF task records. H200 and PM-owned plan/status/context remain unchanged.
- **Expected output:** Local commit only; research, tested configuration audit and one-page handoff.
- **Acceptance criteria:** Worktree composition not_run per PM answer; order Qwen/FLUX/SDXL; rounds 3; bounded deadlines; override/refusal tests; Ruff, format, configured mypy; 3-10 focused mutants. Stop fail-closed if route evidence or a necessary user choice is missing.
- **Constraints and security cautions:** No GPU/model/provider/network calls, installs, secret inspection or push. Canonical .venv read-only; worktree source/import assertions; at most two pytest workers; own project-local scratch only.
- **What must not be repeated:** Do not requalify evidence, redesign preservation (R3-P), transfer Windows evidence to H200, or repeat the support/pipeline deadline misdiagnosis.

### Research required before code

1. How are ordered routes validated and consumed, and why must their preservation strategies match?
2. Is the Qwen dev route complete, evidence-bound and present in technical/preservation maps? What does the composition checker report with worktree source?
3. What validates max_edit_rounds and the candidate/job floors? Does 2400/900 cover three Qwen-first rounds given the measured 283 s generation, listener budgets and R3-T fix?
4. Which current tests and documentation pin route order/names? Is R3-T present in this branch?

### Configuration impact

- `correction.candidate_policy.ordered_service_ids`: `CorrectionCandidatePolicySettings` and `RuntimeSettings` cross-validation in `src/image_correction/config.py`; `configs/dev.yaml` only. Intended Qwen/FLUX/SDXL order.
- `execution.max_edit_rounds`: `ExecutionSettings`; intended dev change 2 to 3, validated against route count and runtime policy.
- `correction.service.candidate_timeout_seconds` and `job_timeout_seconds`: `CorrectionServiceSettings` and RuntimeSettings budget floors; apply the researched candidate floor 1400 s and configured job budget 4500 s per PM answer.
- Qwen technical verification and preservation: `CorrectionTechnicalVerificationSettings` / `CorrectionPreservationSettings`; add only if absent. Keep shared deterministic_composite, with clipping risk explicit.
- Existing Qwen model/provider/artifact/path/device/resource/concurrency/inference/lifecycle settings and evidence identities remain unchanged. QCS is inherited; this task does not qualify its edited scope.
- H200 has no Qwen route until route-specific Linux/H200 live evidence exists; no profile changes authorized there.

## Historical pre-code completion report

- **Work completed:** Pre-code research, environment/import-origin assertion, composition check, static checks and durable blocked handoff. No runtime, configuration, test, product documentation or H200 changes.
- **Result and evidence:** **BLOCKED / NOT READY.** `scripts/check_evidence_composition.py configs/dev.yaml` exits 1 with nine failures, including `qwen-image-images-edit`: `OpenAI Images Edit capability evidence could not be loaded`. The bound report is absent from this worktree. Its canonical path exists, but existence is not current qualification. QCS is accepted only in CPU/source scope; affected scopes still require requalification. Raw output and commands: [R3_QPREF_CHECKS.md](R3_QPREF_CHECKS.md).
- **Important changes and reasons:** Only task/plan/status/context records changed. The user's explicit missing-evidence stop overrides proceeding with a schema-valid order change. No evidence copied, rebound or waived; no network call or acquisition.
- **Problems, risks and remaining work:** Accepted R3-T fix `5bf6376` is absent (`git merge-base --is-ancestor` exit 1). Both editor executors still pass the support deadline into support composition and then run its unchanged pipeline work. R3-T integration and fresh matching evidence are prerequisites, not an invitation to duplicate its fix in QPREF. Broad Ruff format check fails on two pre-existing Markdown snippets; no unrelated repair.

### Research evidence

Sources below were read raw at base `8ee25aefc177d976e927af70154396ad037dc36d` unless explicitly historical. No external API was added or used; project primary source and existing research/task evidence answer this configuration task without network access.

| Question | Source (file:line and version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Route-list validation | `src/image_correction/config.py:4228-4245`, `:4933-4973` | Raw | 1-64 route IDs; unique identifier syntax; known/enabled services; technical map required; capacity-one Images Edit cannot be ordered; round limit must cover list. An arbitrary valid permutation is a supported user choice, so wrong default order needs a profile assertion, not a global Qwen-first validator. | source-verified |
| Ordered consumption | `src/image_correction/correction_production.py:268-322`, `:525`; `src/image_correction/candidate_coordinator.py:286`, `:338`; `src/image_correction/correction_review_operator.py:1100-1102` | Raw | Production builds route callbacks in configured order; coordinator orders routes and advances by ordinal; reviewed placement selects first route; reviewed authorization checks ordinal/round limit. Three routes mean at most one candidate stage per route, not three Qwen retries or guaranteed generation. | source-verified |
| Shared preservation | `src/image_correction/config.py:4406-4432`; `configs/dev.yaml:1492-1535`; `tests/unit/test_config_preservation.py:149-155` | Raw | Exactly the verified route keys and one preservation strategy across ordered routes. Qwen already has deterministic_composite, zero feather/dilation, no resolution override, untagged declaration. Keep this shared strategy; no R3-P redesign. | source-verified |
| Complete Qwen definition vs usable evidence | `configs/dev.yaml:284-352`, `:1107-1118`, `:1472-1479`, `:1521-1535`; `scripts/check_evidence_composition.py:106-154`; `tasks/R3_QWEN_CONDITION_SIZE_TASK.md:443` | Raw plus experiment | Endpoint/model/runtime/processor contract, enabled production route, technical map and preservation map exist. Served path/digest are populated. Worktree composition fails to load the Qwen report; all nine checks fail. Accepted QCS source changes still await affected-scope requalification. A populated binding is not verified evidence. | source-verified / experiment |
| Round range | `src/image_correction/config.py:4078`, `:4972`; `src/image_correction/correction_runtime.py:150` | Raw | Strict integer at least 1; no finite schema upper bound. Under three-route order, 1 or 2 fails cross-validation; 0/negative/noninteger fail. Do not invent an upper-bound requirement. Raising 2 to 3 permits the third route but does not force use after an accepted candidate or unsafe stop. | source-verified |
| Deadline floors | `src/image_correction/config.py:4134-4139`, `:5080-5102`; `configs/dev.yaml:333-334`, `:1435-1440`; `tests/unit/test_qwen21_routes.py:53-63` | Raw | Candidate minimum is 300 support + 1080 Qwen transport + 20 cleanup = **1400 s**. Job minimum is 240 planning + 3 x 1400 = **4440 s**. Existing 900/2400 fails these floors. Existing helper uses 4500 s, a configurable 60 s margin, not a safety constant. Proposed profile on resume: 1400/4500, subject to prerequisite evidence and integration checks. No value applied. | source-verified |
| Measured latency and exact deadline owner | `tasks/R2_FINAL_REPORT_DRAFT.md:118-122` (section 4); `src/image_correction/openai_images_correction_route.py:544-562`; `src/image_correction/gemini_correction_route.py:379-400`; `src/image_correction/support_assembly.py:1293`; `src/image_correction/correction_pipeline.py:1358`; accepted R3-T branch fix `5bf6376` | Raw historical report and current source | Historical report names about 283 s generation and 306-311 s result-gate timeouts. Current source still propagates 300 s support deadline to whole pipeline; R3-T is not an ancestor. A 1400/4500 budget satisfies configured floors and comfortably exceeds three 283 s generations but cannot repair this deadline ownership bug or establish live SLA. | documented / source-verified |
| Existing order tests/docs | `tests/unit/test_config_r1_edges.py:457-476`, `:145-168`; `tests/unit/test_editor_route_profiles.py:37`, `:114`; `tests/unit/test_qwen21_routes.py:40-63`, `:225`; `tests/unit/test_config.py:1469`, `:1673`; `docs/editors.md:501`, `:555`; `configs/README.md:11` | Raw | Tests pin FLUX/SDXL or Qwen last. Docs contain obsolete project route names and historical eligibility text. Future focused delta includes these tests plus preservation/runtime and deadline-owner regressions; update product docs only after evidence gate resolves. | source-verified |
| Composite consequence and H200 boundary | `tasks/R2_FINAL_REPORT_DRAFT.md:122`; `configs/linux-h200.yaml:635`; `docs/editors.md:501` | Raw historical finding/profile | PM analysis: composite clips Qwen whole-frame regeneration at support rectangle in C01/C07/C12. It can discard useful regenerated content and retain seams; raw candidate remains evidence, composite is not editor preservation proof. R3-P decision 153 owns redesign. H200 stays SDXL-only: no route-specific Linux/H200 Qwen live evidence. | documented / source-verified |

### Historical pre-code configuration audit

**Actual change inventory: none.** These are blocked intended changes and explicitly retained settings, not accepted configuration or completed test claims. No runtime literals were introduced. Documented numerical calculations are proposals or historical evidence, not hidden defaults.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Proposed Qwen/FLUX/SDXL order (unchanged FLUX/SDXL) | `correction.candidate_policy.ordered_service_ids` | Syntax, uniqueness, known/enabled/capacity, matching maps | `configs/dev.yaml:1454` | Existing non-default/duplicate/malformed tests `test_config_r1_edges.py:145-168`; unknown `test_config.py:1469`; new Qwen-first profile assertion not_run (blocked) | configurable |
| Proposed 3 rounds (unchanged 2) | `execution.max_edit_rounds` | StrictInt >=1; >= ordered length | `configs/dev.yaml:1390` | Existing round-underflow `test_config_r1_edges.py:457`; zero/negative/noninteger and non-default 4 tests not_run (blocked); no invented upper cap | configurable |
| Proposed 1400 s candidate (unchanged 900) | `correction.service.candidate_timeout_seconds` | finite, >0, <=7200; support + slowest editor + cleanup floor | `configs/dev.yaml:1439` | Existing Qwen override helper `test_qwen21_routes.py:53-63`; below-floor failure `test_config.py:1673`; new profile override/floor boundaries not_run | configurable |
| Proposed 4500 s job (unchanged 2400) | `correction.service.job_timeout_seconds` | finite, >0, <=86400; planning + all candidate stages floor | `configs/dev.yaml:1435` | Existing Qwen helper uses floor +60; new 4440/4439/override assertions not_run (blocked) | configurable |
| Qwen technical entries already present, retained | `correction.technical_verification.qwen-image-images-edit.*` | Bounded image/byte/ratio/geometry fields | `configs/dev.yaml:1472-1479` | Existing technical/profile coverage retained; no new settings or tests; not_run | configurable |
| Qwen preservation already present, retained | `correction.preservation.qwen-image-images-edit.*` | Complete route maps, shared strategy, bounded composite controls | `configs/dev.yaml:1521-1535` | Existing mixed-strategy and native override `test_config_preservation.py:138-155`; no changed controls; not_run | configurable |
| Qwen endpoint/model/provider/device/resources/concurrency/inference/lifecycle/evidence binding retained | `editor.openai_images_routes.qwen-image-images-edit`, `editor.services.qwen-image-images-edit`, `editor.local_services.qwen-image` | Existing selected-version/identity/path/evidence contracts; actual composition FAIL | `configs/dev.yaml:284-352`, `:723`, `:1107-1118` | No changes; composition experiment fails; no live qualification or identity substitution | configurable |
| Qwen pinned hashes/revisions retained | Existing route/processor evidence identity fields | Hash/revision equality and current evidence required; current composition FAIL | Same unchanged dev route | No rebinding or new tests; not_run | artifact-bound |
| Qwen protocol identifiers retained | Existing Images Edit protocol/revision/model convention fields | Existing selected-version protocol contracts | Same unchanged dev route | No protocol change; not_run | protocol-bound |
| H200 route list retained | `correction.candidate_policy.ordered_service_ids` | Existing SDXL-only order | `configs/linux-h200.yaml:635` | No Qwen route added; Linux/H200 live not_run | configurable |

Literal inventory: changed files contain records only. Retained operational defaults in unchanged runtime/profile paths above are configurable; immutable pinned artifact identities are artifact-bound; named versioned protocol identifiers are protocol-bound. No safety-bound or defect literal is being introduced or relabelled. Test fixtures/assertion values remain test-only and unchanged. The blocked audit is not a release pass.

### Pending question and fail-closed stop

**Question for PM/user:** Which approved, freshly qualified evidence bundle should be made available to this worktree for the accepted QCS source, and should R3-QPREF resume only after accepted R3-T integration and affected-scope requalification? The worktree has no bound Qwen served report; the canonical file exists but was not copied or rebound, and QCS still lists requalification as pending. No GPU/network authorization is requested or assumed by this task.

Decision 169a is supplied by the current user brief; this inherited `tasks/STATUS.md` does not yet contain that decision. This record preserves its provenance without presenting a new PM decision as user approval.

### Checks and cleanup

See [R3_QPREF_CHECKS.md](R3_QPREF_CHECKS.md) for exact commands and output. Ruff check and configured mypy pass; broad format check has two inherited Markdown failures; composition fails. Affected pytest and 3-10 mutants are not_run because the mandatory evidence gate stopped before any runtime/config/test change. No GPU, model, provider, network, secrets, install, Linux/H200 or push work ran.

Own scratch: only `.tmp/r3-qpref` created. Cleanup and Git outcome are recorded below after the final local actions. AGENTS.md and CLAUDE.md are unchanged.

## Historical pre-code handoff

- **Current status:** BLOCKED / NOT READY at pre-code route-evidence gate; no production change.
- **What was already done:** Template copied and completed before editing; research table, deadline/root-cause analysis, import assertion, composition/static checks, row-by-row blocked audit and continuation records.
- **What the next agent must do:** Resolve the pending evidence/integration question; validate the exact accepted worktree source with fresh evidence; then apply Qwen/FLUX/SDXL, rounds 3, candidate/job budgets justified above, tests, focused mutants and stale route docs. Review row-by-row and commit locally without push.
- **What must not be repeated:** No copying/rebinding stale evidence, R3-T reimplementation, preservation redesign, H200 capability extrapolation, hidden timeout changes, live calls, secret inspection, broad test/mutant replays or unrelated format fixes.



### Final local actions

- Self-review: checked scope, configuration/evidence blockers, exact deadline owner, security/lifecycle boundaries, truthful not_run entries, docs consistency and the intended five-file list. No production acceptance claim.
- Cleanup blocked: automatic approval review rejected both the containment-checked recursive and non-recursive PowerShell cleanup commands, stating only `blocked by policy`. No deletion ran, no bypass attempted. Own scratch `.tmp/r3-qpref` remains: 23 files, 180,813,129 bytes (about 172.4 MiB); reclaimed 0 bytes. It contains static-check logs, mypy cache and TEMP root only. Raw composition result is separately retained in `tasks/R3_QPREF_CHECKS.md`. PM must remove this owned tree when allowed. No server/worker was started.
- Rules: AGENTS.md/CLAUDE.md verified byte-identical and unchanged. Git diff whitespace check passed. No active default Git hooks found.
- Git configured identity: `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`. Authorized local commit message: `Record R3-QPREF evidence blockers and configuration research`; branch `r3-qpref-20261008`. No attribution trailer or push; actual commit result is reported in chat.

- Git outcome: `git add -- tasks/R3_QPREF_TASK.md tasks/R3_QPREF_CHECKS.md tasks/IMPLEMENTATION_PLAN.md tasks/STATUS.md tasks/PROJECT_CONTEXT.md` failed with `fatal: Unable to create .../.git/worktrees/r3-qpref/index.lock: Permission denied`. Shared Git metadata is outside the writable worktree root. No files staged, no commit created, no push. Do not bypass permissions or create an alternate repository. Both `git var GIT_AUTHOR_IDENT` and `GIT_COMMITTER_IDENT` matched the configured user identity above, with no tool attribution.

### PM answer to the pending question (2026-10-08, PM decision pending user review)

1. **Evidence gate.** `runs/` evidence lives only in the canonical checkout and is never copied into worktrees, so composition fails in every worktree by construction. QCS already changes hash-scoped source, so every bound route needs requalification after the R3 batch merge anyway (planned in `tasks/PROJECT_CONTEXT.md`: GPU requalification once after the merge). For this branch the composition check is recorded as `not_run (expected: no runs/ in worktree; post-merge requalification)`. It is not an implementation gate. Never copy or rebind evidence.
2. **R3-T.** The accepted deadline fix `5bf6376` (branch `r3-deadline-20261006`) is integrated at the R3 batch merge. Do not merge or reimplement it here. Size the budgets assuming it is present. The combined behaviour is verified at batch integration and requalification.
3. **Budgets.** Apply the researched floors as validated configuration: `candidate_timeout_seconds: 1400`, `job_timeout_seconds: 4500`. Floor-boundary tests must prove 1399 and 4439 are refused for the three-route Qwen-first profile. The material cost (a longer worst-case job on 8 GB) is reported as a PM decision pending user review.
4. Composite clipping on Qwen stays an R3-P risk, recorded in docs; H200 stays without a Qwen route.

Resume as attempt 1 continuation: implement, test, mutate and hand off per the original brief.

## Attempt 1 continuation (2026-10-08)

The current user explicitly authorizes implementation using the PM answer above.
The preceding research and blocked report remain historical evidence. Composition
is `not_run` in this worktree; R3-T is integrated only at the R3 batch merge.

### Configuration impact and implementation plan

Reuse the completed template and research before configuration edits. Change only
dev's ordered IDs to Qwen Images Edit, FLUX Images Edit, SDXL Images Edit, rounds
to 3, candidate deadline to 1400 s and job deadline to 4500 s. Existing models and
cross-validation enforce these settings; no schema, runtime API or dependency
changes are needed. Preserve Qwen technical/preservation settings and the shared
`deterministic_composite` strategy. Linux/H200 stays unchanged without a Qwen route.

1. Update the dev profile and old order assertions; add route-list, strict-round,
   non-default override and deadline-boundary tests. Valid permutations must load;
   malformed, duplicate and unknown IDs must refuse.
2. Refresh editors/config docs with actual Images Edit IDs, rounds, budget floors,
   the R3-P composite clipping risk and the H200 qualification boundary.
3. Run changed-file Ruff/format, configured mypy and affected CPU test files only,
   asserting worktree import origin and read-only canonical interpreter/pip.
4. Run 3-10 focused mutants of changed profile lines in isolated copied-source
   roots, asserting each import origin and selecting only relevant tests.
5. Self-review and complete the actual audit/check reports; clean owned scratch
   if permitted and try a local commit with verified user identity and no push.
   Leave unstaged if shared Git metadata denies staging.

Continuation records stay in the two QPREF task files. PM-owned status, context
and implementation plan files are not edited. No new research is needed.


## Continuation completion report

**Result: READY for CPU/configuration review.** Dev now orders Qwen Images Edit,
FLUX Images Edit and SDXL Images Edit, permits three rounds, and configures candidate
1400 s / job 4500 s. No service/schema change was necessary. The complete technical
and preservation maps, editor settings, artifact/protocol identities and H200 bytes
are unchanged. Product docs now distinguish listener/served IDs and report the
R3-P clipping risk, longer worst-case 8 GB job budget and H200 qualification boundary.
R3-T remains a batch-merge dependency; composition is not_run here by PM direction.

The authoritative pre-code Research evidence table above was reused without new
research. Its failed composition experiment is historical; it is not this
continuation's implementation gate. No external function/class was introduced.

### Configuration audit

| Operational value / behaviour | Configuration path | Validation | Example / profile | Actual override or failure evidence | Literal class |
|---|---|---|---|---|---|
| Qwen / FLUX / SDXL order | `correction.candidate_policy.ordered_service_ids` | Unique valid string IDs; known/enabled routes; complete verification and shared preservation; rounds cover length | `configs/dev.yaml`, Qwen Images Edit first | `test_dev_profile_orders_qwen_first_with_shared_preservation`; invalid-element and duplicate/unknown profile tests; non-default permutation in `test_dev_non_default_rounds_and_route_order_are_preserved` and Qwen-last override; M1/M2 killed | configurable |
| Three rounds | `execution.max_edit_rounds` | StrictInt >= 1 and >= route count; no invented upper bound | `configs/dev.yaml: max_edit_rounds: 3` | `test_dev_edit_rounds_refuse_invalid_or_insufficient_values` (0, -1, 3.0, 3.5, string, Boolean, 1/2); non-default 4 retained; M3/M4 killed | configurable |
| Candidate budget 1400 s | `correction.service.candidate_timeout_seconds` | Finite positive, <=7200; support + slowest transport + cleanup floor | `configs/dev.yaml: 1400.0` | `test_dev_three_route_deadline_floor_boundaries`: 1399 refused, 1400 accepted; `test_dev_non_default_candidate_and_job_deadlines_are_preserved`: 1500 retained; M5/M6 killed | configurable |
| Job budget 4500 s | `correction.service.job_timeout_seconds` | Finite positive, <=86400; planning + one candidate stage per ordered route | `configs/dev.yaml: 4500.0` | Same floor test: 4439 refused, 4440 accepted; non-default 4800 retained; ceiling property adjusted to check floor failures; M7/M8 killed | configurable |
| Retained budget inputs: planning 240, support 300, Qwen transport 1080, cleanup 20 s | Existing service/Images Edit budget paths | Existing stage, listener and transport validation; 1400 candidate / 4440 job calculation | Existing dev fields; no changes | Boundary regressions and existing slowest-route/startup tests pass; these values are profile settings, not new source defaults | configurable |
| Retained Qwen technical bounds | `correction.technical_verification.qwen-image-images-edit.*` | Existing byte/pixel/ratio/geometry checks | Dev map byte-equivalent by YAML comparison with HEAD | Qwen-first profile asserts route coverage; complete affected configuration suite passes; whole map equality checked | configurable |
| Retained shared composite controls | `correction.preservation.qwen-image-images-edit.*` and other ordered entries | Exact verification map, common strategy, bounded composite controls | Existing dev `deterministic_composite` entries | Shared-strategy assertion; mixed strategies refused separately on each of the three routes; all-routes native override and unordered-difference tests pass; whole map equality checked | configurable |
| Retained Qwen model/provider/endpoints/artifact paths, device/RAM/VRAM, workers/concurrency/batching, geometry/steps/guidance/seed, retries/deadlines, cache/temp/output and lifecycle | Existing `editor` route, listener and artifact settings | Existing selected-version/path/topology/identity/config contracts; no runtime acceptance inferred | Dev complete editor mapping unchanged | Complete editor mapping equality with HEAD; existing Qwen route tests pass; composition/live not_run | configurable |
| Retained pinned hashes and revisions | Existing route/listener evidence and artifact identities | Existing immutable identity contracts; fresh qualification still required | Unchanged dev bindings | Editor equality confirms no rebinding; no evidence copied or renewed | artifact-bound |
| Retained versioned wire and strategy identities | Existing protocol/contract fields; named strategy enum identifiers | Existing selected-version protocol/enum validation | Unchanged dev bindings; docs identify served route correctly | No protocol change; scoped contract tests pass | protocol-bound |
| H200 SDXL-only correction | `correction.candidate_policy.ordered_service_ids` in H200 | Existing single SDXL route contract | `configs/linux-h200.yaml` unchanged | Profile contract passes; byte comparison with HEAD; Linux/H200 live not_run | configurable |

Literal inventory: all four changed profile values, ordered IDs, budget inputs and
retained deployment/resource/inference/lifecycle settings are `configurable`.
Immutable artifact/evidence hashes and source revisions are `artifact-bound`;
versioned protocol/enum identifiers are `protocol-bound`. All test IDs, invalid
values, expected defaults, sample override values and mutation values are
`test-only`. Documentation numbers that reproduce profile settings/floors are
`configurable`; historical report IDs/metrics and pinned identities are
`artifact-bound`; named wire/provenance identities are `protocol-bound`. No runtime
source literal was added or changed; no safety-bound or defect literal was newly
introduced or relabelled. There is no hidden material default or ignored field.

### Checks, limitations and self-review

Detailed commands, versions, initial failure, delta rerun and eight mutants live in
[R3_QPREF_CHECKS.md](R3_QPREF_CHECKS.md). Configured mypy passed (174 files). The final
290-test delta passed; 84 unchanged-file tests already passed in the first suite.
The copied-source control passed and all 8 mutants were killed. The initial
request/job regression test needed a valid two-route override to isolate its
comparison below the request field's ceiling; production validation was unchanged.
Final Ruff/format, cleanup and Git outcomes are recorded after execution below.

Self-review covered every acceptance criterion/audit row, defaults and overrides,
strict refusal semantics, test isolation and origins, preservation/technical and
artifact identity retention, documentation accuracy, lifecycle and security scope.
No GPU, model, provider/network, cloud, install, composition or quality/performance
claim. No full suite, Linux/H200 live, R3-T merge/reimplementation, old mutant replay
or push. PM-owned STATUS/PROJECT_CONTEXT/IMPLEMENTATION_PLAN and paired agent rules
are byte-unchanged. No skills/subagents were needed for this configuration task.

## Current handoff

- **Current status:** READY for CPU/configuration review; batch integration and live acceptance pending.
- **What was already done:** Exact dev configuration, affected failure/override tests,
  docs, retained-map/boundary checks, configured mypy, focused pytest and 8 killed
  mutants; research reused and row-by-row audit filled. Final local actions below.
- **What the next agent must do:** Review this delta, integrate R3-T at the R3 batch
  merge, and run post-merge affected-scope requalification. PM owns status/context,
  final push and Linux/H200 qualification decisions. Preserve the R3-P clipping risk.
- **What must not be repeated:** Do not rerun pre-code research, copy/rebind evidence,
  merge/reimplement R3-T here, redesign preservation, add Qwen to H200, repeat static
  or mutant checks on identical bytes without a new finding, run a worktree full
  suite, inspect secrets, install dependencies or make live/provider calls.


### Final continuation local actions (2026-10-08)

- Final changed-file Ruff check: PASS. Final Ruff format --check: PASS, 9 applicable
  Python/Markdown files already formatted; dev YAML validated by scoped tests.
  Configured mypy: PASS (174 files); no runtime source changed afterward.
- Aggregate affected test coverage: 374 distinct tests passed on final applicable
  bytes (290 corrected-file tests in the final delta run, 84 unchanged-file tests
  in the initial run). Initial run's one stale test failure is documented above;
  no remaining test failure or skip. Copied-source control PASS; 8/8 mutants killed.
- Final pre-staging diff whitespace: PASS. Exactly ten intended files changed;
  no secrets, model files, runtime source or dependency files staged/changed.
- Cleanup: containment and no-link traversal checks measured 1870 task-owned files,
  233,650,287 bytes, zero reparse points in `.tmp/r3-qpref`. Automatic approval
  review rejected the containment-checked PowerShell recursive Remove-Item command
  with `blocked by policy` before execution. No deletion or bypass; reclaimed 0
  bytes, 233,650,287 bytes left. Reports are preserved in the two task records;
  the PM may remove this task-owned scratch tree when policy permits. No server,
  model worker or subprocess started by these checks remains running.
- Git author and committer: both verified as the configured user
  `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`. No configured
  custom hooks path or active default hooks found. Intended local message:
  `Prefer Qwen in development correction routing`, no attribution trailer.
  Actual staging/commit outcome is recorded after the attempt below. No push.

- **Actual continuation Git outcome:** staging failed with `fatal: Unable to create
  D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-qpref/index.lock:
  Permission denied`. Shared metadata is outside this sandbox's writable root.
  No retry, alternate repository or permission bypass. All ten intended files remain
  unstaged on `r3-qpref-20261008`; HEAD remains
  `2fcb1e5e6f345aae909e4396627d1a8bafd28651`. No commit or push was created.
  PM must stage/commit the reviewed delta from an authorized Git context.

## Review and PM acceptance (2026-10-08)

- Gemini READY ([R3_QPREF_REVIEW_1_GEMINI.md](R3_QPREF_REVIEW_1_GEMINI.md)), no findings; three informational notes (Git index.lock for Codex, scratch cleanup policy, two pre-existing Markdown format failures).
- **Accepted** in CPU/configuration scope (not high-risk: profile order, rounds and budgets with validated floors). Merges with the R3 batch after the QCS attempt 3 fix (this branch starts at QCS `8ee25ae`) and R3-T. Composition and live requalification run after the batch merge. PM decision pending user review: the 1400 s and 4500 s budgets.

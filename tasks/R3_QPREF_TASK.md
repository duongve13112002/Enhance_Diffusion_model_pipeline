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
- **Current status:** BLOCKED / NOT READY; missing route evidence stops implementation.
- **What was already done:** Accepted QCS branch inherited at 8ee25ae.
- **Scope and affected files:** configs/dev.yaml, affected configuration tests, docs/editors.md, configs/README.md, task/plan/status/context/research records. linux-h200.yaml stays unchanged pending live evidence.
- **Expected output:** Local commit only; research, tested configuration audit and one-page handoff.
- **Acceptance criteria:** Qwen route evidence composition ready; order Qwen/FLUX/SDXL; rounds 3; bounded deadlines; override/refusal tests; Ruff, format, configured mypy; 3-10 focused mutants. Stop fail-closed if route evidence or a necessary user choice is missing.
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
- `correction.service.candidate_timeout_seconds` and `job_timeout_seconds`: `CorrectionServiceSettings` and RuntimeSettings budget floors; adjust only to source-proven minimums after research.
- Qwen technical verification and preservation: `CorrectionTechnicalVerificationSettings` / `CorrectionPreservationSettings`; add only if absent. Keep shared deterministic_composite, with clipping risk explicit.
- Existing Qwen model/provider/artifact/path/device/resource/concurrency/inference/lifecycle settings and evidence identities remain unchanged. QCS is inherited; this task does not qualify its edited scope.
- H200 has no Qwen route until route-specific Linux/H200 live evidence exists; no profile changes authorized there.

## Completion report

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

### Configuration audit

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

## Handoff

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

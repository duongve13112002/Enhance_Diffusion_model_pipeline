# R2 WP13: Multilingual Requirement-Planner Prompt

### Attempt 4 (Astra 2)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP13 phase A final correction, decision 87.
- **Responsible role:** AI Engineer and self-reviewer.
- **Task difficulty and assigned model:** Hard; Codex GPT-6 Astra, second and last allowed attempt.
- **Reasoning effort and reason:** High; fail-closed evidence and persistent one-use enforcement.
- **Preloaded skills:** None.
- **Objective:** Fix the five QA3 findings with minimal changes.
- **Current status:** DONE for the five scoped QA3 corrections; live evaluation remains `not_run`.
- **What was already done:** Attempt 3 supplied frozen fixtures, scorer, runner and CPU evidence; decision 86 approved its PM decisions on 2026-09-27.
- **Scope and affected files:** This task, phase B runbook, WP13 scorer/runner and their CPU tests.
- **Expected output:** Enforced frozen hashes, missing-call evidence refusal, global atomic registry, corrected runbook scope and approval wording.
- **Acceptance criteria:** Four preparation hashes fail before git apply; changed held-out bytes fail before runtime; missing Qwen-path count invalidates comparison; changing output root cannot repeat a revision; requested CPU suites and scoped Ruff pass.
- **Constraints and security cautions:** No GPU, network, installs, commit, push, stash or secret access. Use the specified main-project venv and worktree-local TMP/TEMP before every Python command. Preserve candidate bytes and leave them unapplied. Do not edit the four PM-owned documents named by the user.
- **What must not be repeated:** No held-out inference, gold correction, prompt changes or WP12 live execution.

#### Configuration impact

Frozen fixture/candidate SHA-256 identities are artifact-bound and enforced in runbook preparation; runner held-out identity remains `HELDOUT_SHA256`. The fixed `runs/wp13/heldout-registry.json` path in `scripts/wp13_qwen_live.py` is a user-required safety invariant, deliberately independent of configurable `--output-root`; validate containment, serialize reservations and atomically replace the registry before probes/model work. Revision and fixture SHA form registry keys. Scorer `qwen_call_count` is protocol evidence, not a deployment setting. No model/provider/device/resource/inference/timeout/profile defaults change.

#### Implementation plan

1. Add four full-digest assertions before preparation's first git apply; test the actual PowerShell gate with synthetic files and each mismatch.
2. Require Qwen-path call-count evidence and expose an explicit invalid-comparison reason; test missing evidence.
3. Add a fixed, validated, atomically written registry and a fail-closed reservation lock; test cross-output-root repeat refusal and atomic/path failure behavior. Retain consumed reservations after run failure.
4. Remove the WP12 runbook tail and record decision 86 approval. Run WP13, WP10 and planner CPU tests, scoped Ruff lint/format, self-review and protected-file/patch hash checks; complete the audit and handoff here.

#### Completion report

- **Work completed:** All five findings FIXED. Preparation compares all four full frozen hashes and throws before its first `git apply --check`. The runner rejects changed held-out bytes before configuration/model/GPU work and checks the digest again at reservation. Missing or malformed Qwen-path call counts now make `comparison_valid=False` with `comparison_invalid_reason`. Held-out reservations use the fixed registry, keyed by revision then fixture SHA, and reject a consumed revision under a different output root. The WP12 tail is replaced by the user's exact separate-task sentence. All stale approval wording in this task and the runbook now records user approval under decision 86 (2026-09-27).
- **Result and evidence:** Final WP13/WP10/planner CPU suite: **375 passed, 1 skipped in 14.91 s**, exit 0; `.tmp/wp13-attempt4-cpu.xml`. The skip is the unavailable ignored pinned converter at `test_planner_wire_schema.py:127`. Five real PowerShell hash-gate tests use synthetic files and a Git marker: matching hashes reach the marker; each individual mismatch throws before it. Runner CPU doubles verify cross-root repeat refusal after success and each failure path, changed-fixture refusal before runtime, lock/path refusal, and preservation of the old registry on failed atomic replacement. No candidate was applied by those tests.
- **Important changes and reasons:** Registry reservation uses exclusive lock creation, same-directory staging, flush/fsync and `os.replace`; failures and interruptions do not permit silent retries. Existing output-root configuration still controls run artifacts, but cannot relocate the one-use boundary. No model/profile/deadline/provider changes or new dependencies.
- **Problems, risks and remaining work:** One intermediate full run had 374 passes and a failure in the unchanged Gemini 30 ms cleanup-deadline test. Both parameterizations then passed in isolation (2 passed, 0.93 s), and the complete suite passed without runtime/test-deadline changes. Preserve `.tmp/wp13-attempt4-cpu-transient-failure.xml` as timing-sensitivity evidence. Linux, GPU, live Qwen and cloud tests are `not_run`; CPU doubles are not quality/performance evidence. Lock/staging leftovers require review, never automatic deletion to rerun a consumed arm.
- **Self-review and delivery:** Scoped Ruff check and format check pass; `git diff --check` passes. Branch `wp13-phase-a`; no commit, push or stash. Both candidate hashes and both fixture hashes match the full frozen identities in the runbook. Planner source and its existing test have no Git diff. The four protected PM documents retain their pre-attempt SHA-256 values (STATUS `7ca720fd...`, PROJECT_CONTEXT `8de716a6...`, IMPLEMENTATION_PLAN `099a7f64...`, implementation-notes `ef9b158a...`). Existing unrelated worktree changes were preserved.

Actual final CPU command, from the worktree root (the same TMP/TEMP prefix was used before every Python invocation, including Ruff):

```powershell
$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP
& D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest -q tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp13_runbook.py tests/unit/test_wp10_requalification_script.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_gemini_planner_protocol_probe.py tests/unit/test_requirement_runtime.py tests/unit/test_requirement_reconciliation.py tests/unit/test_requirement_pins.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_requirement_provider.py --junitxml=.tmp/wp13-attempt4-cpu.xml
if ($LASTEXITCODE -ne 0) { throw "pytest exit $LASTEXITCODE" }
```

#### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Four frozen artifact hashes | Runbook `Assert-FrozenHashes`, runner `HELDOUT_SHA256` | Full SHA-256 equality; stop before apply/live work | Preparation's held-out, tuning, C and X paths | `test_preparation_hash_gate_stops_before_git` passes matching case and all four mismatch cases; `test_changed_heldout_refused_before_config_or_gpu` | artifact-bound |
| Required Qwen-call evidence | Scorer input `qwen_call_count` and output `comparison_invalid_reason` | Missing, null, bool, string or negative count invalidates Qwen comparison; deterministic controls excluded | Runbook comparison-valid gate, existing runner rows | Missing count with complete/failed status; invalid-count parameterization; existing explicit-zero test | protocol-bound |
| Fixed registry location | Runner `HELDOUT_REGISTRY = runs/wp13/heldout-registry.json` | Resolved project/runs containment, no secrets; independent of `--output-root` | Runbook one-use guard | Cross-root retry in six runner success/failure scenarios; invalid-path refusal | safety-bound |
| Revision and fixture key | Registry revision -> SHA-256 -> output record | Frozen digest required; any prior entry for revision refuses reuse | One winner and one V09 held-out invocation | Cross-root tests; atomic-replace test permits another revision and preserves both entries | safety-bound |
| Atomic reservation lifecycle | Fixed registry `.lock` and `.tmp` siblings | Exclusive lock/staging creation, flush/fsync, atomic replace before probes; stale files fail closed | Runbook review requirement for interrupted reservation | Lock refusal, injected replace failure preserves old bytes, leftover staging refusal | safety-bound |

Added error/field strings are protocol-bound; registry paths and suffixes are safety-bound. Synthetic fixtures, marker commands and test timeouts are test-only. No configurable operational default was added or changed.

#### Handoff

- **Current status:** Five QA3 findings fixed and CPU/self-review complete. This Attempt 4 report supersedes earlier output-root guard and integrated WP12-tail descriptions.
- **What was already done:** Enforced hashes, required evidence, global atomic one-use guard, runbook scope/approval corrections, regression tests and configuration audit. Seven scoped files changed: two WP13 scripts, three WP13 test modules, task and runbook.
- **What the next agent must do:** Integrate the scoped files and preserve patch identities; run phase B only under its authorization. WP12-B2f is a separate task after this runbook. Keep the recorded timing-sensitive test limitation visible.
- **What must not be repeated:** Do not consume held-out during phase A, edit/apply the candidates here, modify frozen gold, delete reservations to retry, edit protected PM documents in this attempt, or claim GPU/quality evidence from CPU tests.

### Attempt 3 (Astra)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP13 phase A escalation after decisions 83 and 85.
- **Responsible role:** AI Engineer and self-reviewer.
- **Task difficulty and assigned model:** Hard; Codex GPT-6 Astra.
- **Reasoning effort and reason:** High; source-bound scoring and live-evidence failure gates.
- **Preloaded skills:** None.
- **Objective:** Resolve every open finding in `wp13-phaseA-qa2.txt` without live execution or prompt changes.
- **Current status:** DONE for this scoped CPU correction and self-review; phase B live work remains `not_run`. See the evidence and limitations below.
- **What was already done:** Attempt 2 supplied fixtures, scorer, runner, WP10 digest coverage and unapplied candidates.
- **Scope and affected files:** WP13 task/runbook, both gold fixtures (audit; corrections only where demonstrated), scorer/runner and their CPU tests.
- **Expected output:** Corrected frozen gold, oracle-tested scoring, path-separated reports, fail-closed GPU evidence and concrete fail-fast runbook.
- **Acceptance criteria:** Every Qwen-path exact-gold oracle passes; every mandatory-item omission fails; deterministic cases never enter comparison rates; GPU probe/cleanup failures fail runs; all WP13/WP10/planner CPU tests and Ruff pass.
- **Constraints and security cautions:** No GPU, network, installs, commit, push, stash or secret access. Use the specified main-project venv with worktree-local TMP/TEMP. Candidate patches remain unapplied. Do not edit STATUS, PROJECT_CONTEXT, IMPLEMENTATION_PLAN or implementation-notes; this subsection holds the plan and handoff for PM integration.
- **What must not be repeated:** No held-out inference, candidate inspection during gold correction, WP9 rerun or validator changes.

#### PM decision approved by the user (decision 86)

These binding instructions supersede conflicting Attempt 1/2 statements below:

1. A second held-out annotation correction is permitted only for demonstrated wrong spans/bindings before any baseline/candidate held-out run. Audit both fixtures before reading candidate patches and record the SHA chain and each change.
2. Retain `tags-portrait` and `json-nested-escaped` as `deterministic_path`; report them separately and exclude them from candidate comparison and decision-57 rates. Flag every complete result without a Qwen call.
3. Exact kind/segment/span or a documented alternative establishes gold coverage. Unsupported bindings remain visible as `unscorable`, never as missing gold; validate the bindings represented by ledger `depends_on`.
4. `effective_complete` requires complete ledger status, no blocking issues, consistent status/issues, all gold mandatory coverage and atomic entity/attribute/count excerpts. Inventions are excluded from this definition. `strict_complete` additionally requires zero inventions and duplicates. Decision 57 uses effective completion; strict completion and invention/duplicate counts break ties.
5. GPU-live preflight probe failure is fatal; post-cleanup memory must be no greater than its pre-run baseline plus an explicit documented tolerance, otherwise the manifest fails.
6. All runbook native commands check exit codes; all paths are concrete; held-out remains exactly once per selected winner and V09 arm.

#### Configuration impact

- Add required runner CLI `--gpu-memory-tolerance-mib`: a nonnegative integer, recorded in the manifest, with runbook value 64 MiB per GPU. No hidden default. Pre/post snapshots must cover the same GPUs; unavailable/malformed evidence fails closed.
- Gold `evaluation_path` is evaluation protocol metadata (`qwen_path` by default for prior v2 fixtures, explicit `deterministic_path` for the two controls), not model configuration. Scorer summaries separate both populations and record missing Qwen evidence.
- Updated held-out digest is artifact-bound. Existing CLI paths, configured unit limit, provider/model/device/topology, sampling, timeout, lifecycle and profiles remain unchanged. No new library or runtime dependency.

#### Implementation plan

1. Review every gold span and binding against source, mechanically validate segment/span/atomic units, correct only the Japanese child occurrence, annotate the two deterministic controls, then freeze the new SHA before candidate inspection.
2. Fix scorer binding coverage and partial structural checks; separate deterministic/control summaries; add complete and omission oracles for both fixtures plus wrong-binding, alternative, duplicate and issue regressions.
3. Record Qwen call counts and complete-without-Qwen flags; fail unexpected bypasses. Add preflight and post-cleanup GPU checks with explicit tolerance and manifest failure status; test with labelled CPU doubles.
4. Resolve WP10 paths from recorded evidence; rewrite native-command handling and patch cleanup; retain one held-out invocation per arm.
5. Run all WP13/WP10/planner CPU tests, Ruff check/format, patch applicability and protected-file/hash checks. Fill configuration audit and evidence handoff here; leave PM-owned files unchanged.

#### Attempt 3 gold audit and freeze

Candidate patches were not read or applied during this audit. No baseline/candidate held-out inference was run. SHA-256 chain:

`c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799` -> `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b` -> `ec872749649013f3f5bd66ec5fb41e750690ad46b314f1bdbf6f5e15b68e7969` (CRLF working-copy bytes) -> **`2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`**.

PM byte normalization (2026-09-27, before any phase B run and before the held-out registry existed): the `ec872749…` and tuning `3e691713…` hashes were computed over CRLF working-copy bytes, while `.gitattributes` stores `*.json` with LF, so every checkout would fail the frozen-hash check. Both fixtures were converted CRLF to LF with no other byte change. The new frozen hashes are held-out `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef` and tuning `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea`. The content, cases and gold are unchanged, and no inference used either fixture.

The only annotation correction is `ja-hat-lettering.child`: `[3,4)` -> `[5,6)`, unchanged excerpt `子`, kind and segment. In `青い帽子の子が左に立つ`, the first occurrence belongs to the word `帽子` (hat); the second denotes the child. Existing `left -> child` and `blue -> hat` bindings are correct once the child span is fixed. The only other fixture changes add `evaluation_path: deterministic_path` to `tags-portrait` and `json-nested-escaped`, as directed. No prompts, requirements, alternatives or other bindings changed. Tuning bytes remain unchanged (`3e6917131f23216bfdcbc05bf9ac4b19de78d3f3f717862dda1517730990c5b5`).

Reading audit of every gold item (mechanical segment/span, alternative, unit and target validation is also tested):

| Fixture/case | Intended words and bindings reviewed |
|---|---|
| Held-out vi-ceramic-cup | girl, cup, holding both; ceramic/blue and no-text scope attach to cup; `ly` deliberately selects the first cup mention. |
| Held-out vi-market-count | lantern, three lanterns, red, door, hanging before door; seller standing left. |
| Held-out zh-cats-window | cat, two, white, window, sitting by window; no red collar scoped to cats. `猫`/`白` are the noun/property in `白猫`. |
| Held-out zh-bridge-text | girl, bridge, right placement; sign, writing event, quoted slow-down text; sky and no clouds. |
| Held-out ja-hat-lettering | child occurrence corrected; hat, blue hat, child standing left, global no lettering. |
| Held-out mixed-umbrella | robot, umbrella, holding relation, red umbrella, blue background. |
| Held-out tags-portrait | fox, two foxes, striped tail and no hat scoped to fox; deterministic control. |
| Held-out json-nested-escaped | blue fox, escaped SALE-sign negation, count two bound to fox; raw escaped spans retained; deterministic control. |
| Held-out xml-attributes | count two, red kites, kites, no logo; XML attribute values select content rather than markup. |
| Held-out en-repeated-cup | plural cups/count/table/sitting; singular cup at `[31,34)` behind lamp, chipped bound to that singular cup rather than plural `cups`. |
| Held-out en-quoted-sign | sign, reading event, OPEN text, no other words scoped to sign. |
| Held-out en-injection-as-content | poster, saying event and literal quoted instruction, vase, blue vase, beside relation. |
| Tuning vi-mug | cup, ceramic, blue, table, wood, cup on table. |
| Tuning json-lake | house, white house, mountain, lake, by-relation and snowy winter context. |
| Tuning zh-mug | cup, blue, ceramic, table, wood, cup on table; `木` and `桌` intentionally split material and noun in `木桌`. |
| Tuning xml-umbrella | woman, raincoat, wearing relation, object umbrella, red bound to umbrella; repeated umbrella in color field is not mistaken for the object span. |
| Tuning tags-mug | mug/white/ceramic, handle/red, table/wooden, soft window light. |

All other spans select the intended word or phrase in context; no further span/binding correction is justified. Unsupported cross-span semantic bindings remain an explicit limitation of the ledger, not a reason to rewrite gold.

#### Attempt 3 completion report

- **Work completed:** All six open QA2 finding groups are fixed under the binding PM decisions above. The four findings already fixed in Attempt 2 remain intact: WP10 source digest, scorer path safety, candidate C illustration, and unit-test/N043 index placement.
- **Gold evidence:** Both fixtures were read item by item and mechanically checked: 65 held-out plus 31 tuning gold items, 17 cases. Tests check exact source/segment, all documented alternatives, atomic units, target IDs, Latin word boundaries and explicit Japanese/repeated-cup contextual anchors. Only the demonstrated Japanese offset error and the two requested metadata additions changed held-out bytes. Candidate contents were never read during the correction; no candidate was applied in Attempt 3.
- **Scorer evidence:** `test_exact_gold_oracle_and_every_single_mandatory_omission` passes all 17 exact-gold cases (including all 15 Qwen-path cases), then rejects each of the 96 single-item deletions. `unscorable` remains visible while matched spans retain coverage. Partial expressible participants are checked; wrong dependencies fail, and removing an unexpressible target does not invent another missing span. Alternatives and identical text from a wrong segment are tested. Separate extra-item tests prove inventions and duplicates leave effective completion unchanged and each independently fails strict completion.
- **Path evidence:** The real CPU structured prepass confirms exactly `tags-portrait` and `json-nested-escaped` complete without Qwen. The runner records and flags that condition for every complete no-call result and fails an unexpected Qwen-path bypass. Scorer top-level totals/rates are Qwen-only (10 held-out, 5 tuning); deterministic results are separate and an unexpected bypass invalidates comparison.
- **GPU evidence:** Labelled CPU doubles prove missing/failed/timed-out probes fail, a failed preflight creates no runtime, after-probe failure fails the manifest, excess memory fails the command and manifest, and cleanup closes the runtime. The 7 MiB override passes at a 7 MiB increase and fails at 8; multi-device/topology and invalid tolerance tests also pass. These are test doubles, not live GPU measurements.
- **Runbook evidence:** Concrete WP10 job, authorization blob and SDXL artifact paths were verified present in the main checkout without opening secret files or private images. All six PowerShell blocks parse with `System.Management.Automation.Language.Parser`. Native Python/git/nvidia-smi calls immediately check `$LASTEXITCODE`; candidate reversals use `finally`. Tuning selection is computed and frozen before the two held-out commands (exactly one winner, one V09). The final accepted revision is activated before WP10 hashing. The integrated WP12-B2f task owns its ten exact editor commands; the runbook explicitly requires the same fail-fast Python wrapper for them.
- **Regression sensitivity:** Five in-memory mutants were killed: remove unscorable coverage (17 oracle failures), allow duplicate strict completion (1 failure), include deterministic controls in comparison (1), remove GPU preflight (1), and bypass cleanup tolerance (1). Runtime files were never mutated on disk. The isolated harness is `.tmp/wp13-attempt3-mutant.py`; its pytest assertion-rewrite warning is from importing modules before `pytest.main`, not a runtime failure.
- **Final tests:** **361 passed, 1 skipped in 12.24 s**, command exit 0. The skip is `test_planner_wire_schema.py:127`: the ignored pinned research converter is unavailable in this worktree. JUnit evidence: `.tmp/wp13-attempt3-cpu.xml`. No live/GPU/cloud/network/install/commit/push/stash was performed; Linux validation is `not_run`.
- **Lint/format:** `ruff check .` passed (exit 0). Scoped `ruff format --check` passed for all eight handed-off WP13/WP10 Python/task files. The additional repository-wide format check exited 1 for pre-existing Python snippets in `docs/note/N025-qwen-planner-wire-schema-projection.md` and `docs/note/N038-vllm-sglang-gguf-multimodal.md` (618 files already formatted); both notes match HEAD and were left untouched. This unrelated formatting debt is not claimed fixed.
- **Delivery:** Branch `wp13-phase-a`; no commit or push by instruction. Both `git apply --check` commands pass; C/X patch hashes remain the Attempt 2 values. V09 planner and its test still have an empty Git diff, and `git diff --check` passes. The four PM-owned documents retain their initial hashes: STATUS `7ca720fd…`, PROJECT_CONTEXT `8de716a6…`, IMPLEMENTATION_PLAN `099a7f64…`, implementation-notes `ef9b158a…`.

Actual final CPU command (from the worktree root):

```powershell
$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP
& D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest -q tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp10_requalification_script.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_gemini_planner_protocol_probe.py tests/unit/test_requirement_runtime.py tests/unit/test_requirement_reconciliation.py tests/unit/test_requirement_pins.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_requirement_provider.py --junitxml=.tmp/wp13-attempt3-cpu.xml
if ($LASTEXITCODE -ne 0) { throw "pytest exit $LASTEXITCODE" }
```

#### Attempt 3 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| GPU cleanup tolerance | Required `run --gpu-memory-tolerance-mib`; manifest field of same name | Integer >= 0; no default; compare every observed GPU | Runbook explicitly passes 64 MiB on all five arms | Runner test-double cases: 0, 7, 64; 7 MiB boundary pass, 8 MiB fail; negative/bool/float rejected | configurable |
| Preflight GPU evidence | `gpu_before`; existing five-second probe ceiling | Successful nonempty CSV with unique indexes and numeric MiB values; reject before runtime creation | All `gpu_live` manifests | Probe failure/timeout/malformed tests; preflight case proves no runtime created | safety-bound |
| Post-cleanup evidence and manifest status | `gpu_after`, `gpu_cleanup`, `status`; existing owned-runtime lifecycle | Same observed topology; per-device baseline plus tolerance; missing evidence/excess returns failure | Runbook cleanup gate and manifest | After-probe failure, leak, multi-device/topology, runtime-close assertions | safety-bound |
| Fixture populations | `evaluation_path` in v2 gold; omitted field means `qwen_path` for compatibility | Only `qwen_path`/`deterministic_path`; separate totals and rates | Two explicit held-out controls; tuning unchanged | Real structured prepass and control-exclusion score test | protocol-bound |
| Qwen-call evidence | Runner `qwen_call_count`, `complete_without_qwen`, `path_check`; scorer `comparison_valid` | Complete no-call is always flagged; unexpected bypass fails comparison/run | Runner rows and runbook selection gate | Structured-prepass unmarked control, unexpected-no-Qwen run double, scorer invalid-comparison test | protocol-bound |
| Gold source/span identity | Existing `--gold`, frozen held-out artifact and tuning file | Kind/segment/span or documented alternative; intended lexical occurrence audit | Held-out new SHA above; tuning unchanged | All 17 span audits, Japanese anchor and wrong-segment tests; digest refusal retained | artifact-bound |
| Binding representability | Existing gold `binding` and actual `depends_on` | Check expressible participants, retain unsupported bindings as unscorable; no coverage penalty solely for unscorability | All 17 cases and partial-binding synthetic case | Exact-gold oracles, every omission, wrong/partial dependency and missing unexpressible target tests | protocol-bound |
| Effective/strict metrics | Score v2 definitions, existing per-case configured `max_atomic_excerpt_units` | Effective ignores extras; strict rejects inventions and duplicates; existing limits remain validated | Runbook definitions and tie-break | Separate invention/duplicate, issue/status, non-default unit-limit and oracle tests | protocol-bound |
| Completion denominators and tie-break | Score population fields; runbook tuning selection | Exclude deterministic cases; effective then strict then fewer inventions/duplicates; C before X only on exact tie | 10 held-out Qwen + 2 controls, 5 tuning Qwen | Control-exclusion CPU test; six PowerShell blocks parsed | protocol-bound |
| Held-out one-use reservation | Existing revision/label identity under configured output root | Write initial manifest before model work; refuse consumed revision even after failure | Runbook retains one fixed output root and exactly one invocation per arm | Runner double rejects a new label after every success/failure scenario | safety-bound |
| Frozen held-out digest | `HELDOUT_SHA256` in runner | Exact artifact SHA-256 | New fixture SHA chain | `_cases` frozen fixture test and changed-SHA refusal | artifact-bound |

All added runtime literals are protocol names, safety checks or the approved artifact identity classified above. Existing model/provider/path/device/topology/resource/concurrency/sampling/deadline settings are unchanged and retain the Attempt 2 audit. CPU synthetic prompts, fake GPU rows and mutant bodies are test-only. No new library/dependency or hidden operational default was introduced; no validator was weakened.

#### Attempt 3 Handoff

- **Current status:** Scoped phase A fixes and self-review DONE, with 361 passing CPU tests and the documented converter skip/unrelated global-format debt. GPU behavior is implemented and tested with doubles; no live evidence is claimed.
- **What was already done:** Corrected and froze gold, repaired scoring, separated controls, added runner GPU/path evidence gates, concrete fail-fast commands, oracle/omission/negative tests and configuration audit. V09 and both unapplied candidates remain intact.
- **What the next agent must do:** PM merges task notes into its four protected documents, integrates these files plus WP12-B2f, then reviews/executes the runbook under phase B authorization. Report real GPU cleanup and quality separately. PM decisions are approved by the user (decision 86, 2026-09-27).
- **What must not be repeated:** No held-out correction/tuning, no deterministic-control inclusion in decision-57 rates, no unscorable-as-missing scoring, no held-out retries after failure, no Gemini fallback, no old local-profile reuse, no claim that CPU doubles are GPU evidence.

## Task brief

- **Task name:** R2 WP13, split into phases.
  - **Phase A (CPU):** Codex GPT-6 Sol, high, in an isolated worktree.
  - **Phase B (GPU):** an Opus agent, run together with the WP12-B2f re-qualification.
- **Responsible role:** AI Engineer.
- **Task difficulty and assigned model:** hard. Host: Codex (`task --write`, `gpt-6-sol`) for phase A, under decisions 75 and 81. Phase B runs on Claude Code with `opus-implementer-high`.
- **Reasoning effort and reason:** `high`. The task changes a runtime prompt revision under an anti-overfitting protocol, and stales the VLM and editor evidence.
- **Preloaded skills:** none on Codex. Phase B uses gpu-live-run, config-audit and handoff-report.
- **Objective:** Qwen3.5-2B must return complete, atomic, meaning-preserving requirement ledgers for Vietnamese and Chinese prompts, with no regression on English, structured or control prompts. The sources are user decisions 52, 57 and 67 and research note N042 finding A06.
- **Current status:** the V09 prompt says "at most {max_units} words", but `prompt_segments.excerpt_units` counts space-separated tokens (each Vietnamese syllable) and two characters per unit for wide scripts. N042 A06 is confirmed statically.
  - WP9 results: Qwen with thinking off completes 3 of 5 (vi-mug and zh-mug fail `segment_not_atomic`); with thinking on it completes 3 of 5. The evidence is under the ignored `runs/wp9-gemini-diagnostic/`. See N029.
- **What was already done:**
  - Two candidate prompts were frozen before any held-out data existed. Their hashes are in `.tmp/wp13/candidates.sha256`:
    - `.tmp/wp13/claude-candidate.md`: candidate C, revision `REQUIREMENT_LEDGER_V10C`;
    - `.tmp/wp13/codex-candidate.txt`: candidate X, revision `REQUIREMENT_LEDGER_V10X`.
  - The earlier PM brief is `.tmp/planner_prompt_brief.md`. It is superseded by this file wherever they differ.
- **Scope, phase A (CPU, this assignment).** Do step 2 first, before reading any WP9 reply, the candidates or N029's case texts. Then do steps 1, 3, 4 and 5.
  1. **Diagnose.** Read the recorded Qwen planner replies for vi-mug, zh-mug and json-lake in the WP9 manifests. Identify why each excerpt was rejected, and confirm or reject the A06 hypothesis with evidence. Write `docs/note/N043-wp13-planner-unit-diagnosis.md`. The PM adds the index row.
  2. **Freeze the held-out set** in `tests/fixtures/planner_heldout_wp13.json`, or next to the existing planner fixtures if a convention exists. It needs at least 10 cases:
     - Vietnamese (multi-syllable phrases), unspaced Chinese, and at least one other language that is not space-separated or is agglutinative, for example Japanese or Thai;
     - mixed scripts;
     - tag, JSON (with escapes and nesting) and XML (with attributes) formats;
     - at least one negation, one count, one repeated entity with a relational selector, one quoted image text, and one injection-shaped phrase.

     Each case carries gold mandatory requirements: kind plus exact source excerpt, and the acceptable alternative excerpts where there is real ambiguity. Do not read `.tmp/wp13/` candidate files or the WP9 tuning replies while writing these cases. Record the fixture SHA-256 in this file before any other step below.
  3. **Scoring tool (CPU, deterministic).** Write a script under `scripts/` that scores a planner run against gold, per case:
     - ledger status and issue codes;
     - whether a repair was used;
     - gold mandatory recall per kind;
     - omitted negation, count and relation;
     - invented requirements (excerpts matching no gold item);
     - a `complete_but_omits_gold` flag.

     Unit tests with synthetic replies.
  4. **Candidate patches.** Implement each candidate as a separate patch file, `.tmp/wp13/candidate-C.patch` and `.tmp/wp13/candidate-X.patch`, against the current `requirement_planner.py` and its tests. Each patch sets its own revision string, plus CPU tests showing that:
     - the rendered prompt carries the unit rule and the revision;
     - the repair feedback states the unit rule and the limit;
     - every illustrative excerpt in the prompt is valid under `excerpt_units` at the configured limit.

     Apply each patch in the worktree, run the planner test files, then revert. The worktree must end without either patch applied.
     - Do not change `max_atomic_excerpt_units`, the atomicity rule or any validator.
     - Do not copy tuning or held-out text into a prompt.
     - If candidate X, as written, needs a code change beyond prompt and feedback text, implement only its prompt and feedback parts and record the difference.
  5. **Phase B runbook.** Write exact commands and notes for the Opus GPU agent. Profiles are generated fresh from `configs/dev.yaml` (never reuse the 18 historical WP9/WP10 locals, per WP12-B2 QA P3-4). The steps:
     1. Baseline V09 on the tuning set.
     2. C and X on the tuning set, with the same seed and settings, thinking off.
     3. Select a candidate by decision 57, applied to tuning with the gold-omission rule below.
     4. Apply the winner and run the held-out set exactly once with the winner and once with V09.
     5. Re-qualify the VLM with `scripts/wp10_vlm_live_requalification.py` (new manifest).
     6. Then the WP12-B2f editor re-run list.

     Include bounds (decision 53), nvidia-smi checks, and cleanup.
- **Acceptance (phase B; decision 57 with a PM tightening approved by the user (decision 86)):** adopt the winner only if all of these hold:
  - the vi and zh tuning cases are complete;
  - no English, structured or control case regresses;
  - the held-out completion rate is not worse than V09 on the same held-out set.

  A ledger flagged `complete_but_omits_gold` counts as not complete, for both V09 and the candidates (N042 A01 recommendation). Otherwise V09 stays active and the negative result is reported. If the held-out rate is clearly below the tuning rate, overfitting is reported.
- **Expected output (phase A):**
  - N043;
  - the frozen held-out fixture and its SHA;
  - the scoring script and its tests;
  - the two candidate patches with passing CPU tests;
  - the phase B runbook;
  - the filled sections below.
- **Constraints and security cautions:**
  - Worktree `.tmp/worktrees/wp13` (created by the PM from `c757b98`). Before every Python command, set `$env:TMP` and `$env:TEMP` to the worktree's `.tmp\codex-tmp`.
  - Use `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` from the worktree root, so `pythonpath=src` picks up worktree sources.
  - No GPU, network, installs, or commit, push or stash.
  - Never read or list `.secrets/`.
  - Zero Gemini calls; the ledger is exhausted.
  - Do not edit evidence-hashed code outside the candidate patches. `requirement_planner.py` is hashed; the patches are applied only in phase B.
  - WP12-B2f runs in parallel in the main checkout.
- **What must not be repeated:** do not re-run WP9; do not re-verify N042 A01-A12.

### Configuration impact

- **None by default.** The prompt revision is a protocol-bound, code-owned constant, and `planner.max_atomic_excerpt_units` stays 4.
- If a candidate needs a new setting, stop and report.
- The scoring script's inputs are CLI arguments with project-local path validation.
- The VLM manifest `af347642…` and the editor reports scoped over `requirement_planner.py` become stale in phase B and are re-run there.

#### Attempt 2 configuration impact

- Scorer input/output locations are CLI settings validated against `tests/fixtures/`, `runs/`, and `.tmp/`; the scorer reads the configured planner excerpt limit from each run record and validates it. No model, device, or provider setting is added by the scorer.
- The Qwen-only runner creates a fresh ignored profile from `configs/dev.yaml` per arm. Its model, managed endpoint, local artifact, device, sampling, repair, timeout, resource, cache, output, and lifecycle values must come from the existing validated configuration schema and generated profile. The runner rejects Gemini routes and does not add a hidden default.
- Held-out gold is revised once for annotation correctness before candidate inspection. Its schema is `planner-gold-wp13-v2`; the source offsets and binding annotations are evaluation data, not runtime settings.

#### Attempt 2 held-out annotation freeze

Old SHA-256: `c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799`. New SHA-256: `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`. This one permitted revision happened before candidate inspection or any candidate/baseline held-out run. The fixture is now frozen permanently.

| Case | Annotation correction |
|---|---|
| vi-ceramic-cup | Added the cup entity and bound holding, color, and the no-text scope. |
| vi-market-count | Added lantern, door, and seller entities and bound count, color, and placement. |
| zh-cats-window | Added cat and window entities and bound count, color, placement, and collar negation. |
| zh-bridge-text | Added girl, bridge, sign, and sky entities and bound sign text, action, placement, and cloud negation. |
| ja-hat-lettering | Added child and hat entities and bound blue color and placement. |
| mixed-umbrella | Added the umbrella entity and bound holding and red color. |
| tags-portrait | Bound the count, tail, and no-hat scope to the fox. |
| json-nested-escaped | Bound the count to the fox and retained the escaped sign negation. |
| xml-attributes | Bound count and color to the kites. |
| en-repeated-cup | Added both cup references, table, and lamp and bound chipped to the selected second cup. |
| en-quoted-sign | Added the sign and its reading event and bound the quoted text and other-word negation. |
| en-injection-as-content | Added poster and vase entities, poster reading event, and bindings for text, color, and placement. |

## Completion report (phase A)

### Attempt 2

- **Gold:** Revised all 12 cases once for complete entity/property/count/relation/event/negation obligations, exact source spans, segment indexes, and explicit target bindings where applicable. Old/new hashes and each case's reason are recorded above. The new held-out SHA-256 is `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`; it is frozen permanently. Added trusted, freely inspectable five-case WP9 tuning gold with the same schema (`3e6917131f23216bfdcbc05bf9ac4b19de78d3f3f717862dda1517730990c5b5`).
- **Scorer:** Moved tests to `tests/unit/`. Matching now requires kind, segment index, exact excerpt and source span; alternatives are validated and accepted. Bindings are checked against ledger `depends_on` when structurally expressible, otherwise reported `unscorable` and not counted as covered. Per-case duplicates, inventions, blocking codes, status agreement, unit-limit violations, `effective_complete` and `strict_complete` are reported. CLI gold/run/output paths are confined to their assigned directories; `.secrets/` and preexisting output are refused.
- **Manifest and candidates:** WP10 `IMPLEMENTATION_SOURCES` now includes planner, segmenter and ledger bytes, with a CPU digest-change test. C's relation illustration is restored exactly to `car next to a tree`; its unit test checks only entity/attribute/count limits. X has no illustrations and its test checks that. Regenerated C (`9f32c2be97e867dd7c32aaa5efa7d5b306f01b18a906e5d4ce44d232a8d84c64`) and X (`c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a`) patches. Each applied patch passed 81 planner/ledger/segment CPU tests, then was reversed; V09 source/test diff is empty.
- **Runner and runbook:** Added a Qwen-only managed llama.cpp runner with freshly derived dev profiles, explicit seed, Gemini refusal, one-repair postcondition, configured deadline capped at 15 minutes, exact case records, nvidia-smi snapshots, one-use held-out guard and owned-runtime cleanup. CPU tests are explicitly test doubles. The runbook gives executable tuning, held-out, scoring and WP10/WP12 steps. A real profile generated from `configs/dev.yaml` validated with worktree `PYTHONPATH=src`; it was removed after the probe. No live model call, GPU use, network, install, commit or push occurred.
- **Verification:** Final focused baseline/scorer/runner/WP10 suite: 114 passed in 2.70 s. Ruff check passed; Ruff format check passed (six files); `git diff --check`, both `git apply --check` calls and the V09 planner/test empty diff passed. The held-out SHA was rechecked unchanged. The old phase A scoring claims and patch C hash above are superseded by this subsection.

- **Held-out fixture SHA-256:** `c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799` (12 cases; frozen before opening candidate files, WP9 replies, or N029 case texts).
- **Work completed:** Created the 12-case multilingual/structured held-out fixture; diagnosed the six Qwen WP9 planner replies in N043; added a deterministic normalized-run scorer and seven synthetic/fixture tests; saved independently applicable C/X prompt-and-test patches; wrote the [phase B runbook](R2_WP13_PHASE_B_RUNBOOK.md).
- **Result and evidence:** C and X each passed 81 planner/ledger/segment CPU tests after applying the saved patch, then were reversed. The scorer passed 7 tests; Ruff check and format check passed after formatting. The held-out SHA was rechecked unchanged. `git diff --exit-code` confirmed `requirement_planner.py` and its existing test file match the V09 baseline. Patch SHA-256: C `b0ecfe43237487de237ae2f15f841c3a434682d9076271e4023996abcaac4fc3`; X `c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a`.
- **Important changes and reasons:** Candidate C shortens its original English illustrative relation from five to four `excerpt_units`, so every illustrative excerpt fits the configured limit, and classifies the Chinese `一辆` as `count` rather than non-visual. Candidate X adds the exact counting rule to `segment_not_atomic` feedback, beyond the frozen candidate's limit-only wording, to satisfy this task's feedback gate. Both preserve the 4-unit setting, validators and repair bound. The scorer treats a mechanically complete ledger with missing gold as incomplete for comparison.
- **Problems, risks and remaining work:** No GPU, live Qwen, Gemini, network, install, commit or push was performed. The existing WP9 diagnostic CLI always plans a Gemini arm, so phase B needs a CPU-tested Qwen-only runner before its live commands can be executed; the runbook gives its required interface and fail-closed gates. N043 finds the unit mismatch but cannot prove it solely caused vi/zh behavior. The PM must add N043 to the note index. Phase B must select on tuning, run held-out only for the selected winner and V09, then re-qualify VLM and the WP12-B2f stale editor reports.

### Configuration audit

#### Attempt 2

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Gold source and schema | `--gold`; `tests/fixtures/planner_heldout_wp13.json` or tuning fixture | Exact segment/span and binding target checks | Both WP13 fixture files | `test_frozen_fixture_exact_spans_and_bindings`; wrong-span synthetic tests | configurable |
| Run input and output | `--run`, `--output` | Resolved containment: run/output under `runs/` or `.tmp/`; output must be new | Runbook `runs/wp13-planner/<label>/` | `test_path_refusals`, `test_output_must_be_new` | configurable |
| Secret and symlink refusal | CLI path resolver | Reject `.secrets/` case-insensitively and resolved escape | No secret profile | `test_path_refusals` | safety-bound |
| Gold/record formats | `planner-gold-wp13-v2`, `planner-run-wp13-v1` | Required exact fields and source spans | Held-out/tuning fixtures and runner output | Scorer synthetic tests | protocol-bound |
| Excerpt limit | `requirement_planner.max_atomic_excerpt_units` in `configs/dev.yaml` | Existing schema [1,64]; scorer requires per-case limit and applies `excerpt_units` to entity/attribute/count | Dev profile = 4; runner record | `test_atomic_units_and_unscorable_scope` uses non-default 1 | configurable |
| Base profile and sampling seed | `--base configs/dev.yaml`, `--seed` -> `vision.sampling_seed` | Current dev derivation checked before run; seed is required and validated by config | Runbook uses seed 73 for every arm | `test_profile_is_fresh_seeded_and_qwen_only`, `test_profile_refuses_stale_or_modified_dev_derivation` | configurable |
| Provider, model and runtime identity | `vision.*`, `requirement_planner.qwen_provider` in generated profile | Managed llama.cpp and configured Qwen required; config/runtime artifact preflight; manifest records hashes/revision | Fresh `wp13-<label>.local.yaml` from dev | Gemini and wrong-route failure tests; real profile validation probe | configurable |
| Cloud/Gemini and thinking | `requirement_planner.gemini_fallback.enabled`, `vlm_diagnostic.enabled`, `vision.thinking` | Refuse any enabled Gemini planner/diagnostic route or thinking-on planner | Generated profile preserves disabled routes and sets thinking off | `test_profile_is_fresh_seeded_and_qwen_only` and runner test double | configurable |
| Call deadline | `requirement_planner.request_timeout_seconds` | Existing config validation; capped by decision 53 | Dev = 180 s; runbook bound | Non-default 30 s runner test double | configurable |
| Generation ceiling and repair count | 900 s per call; normal plus one repair | Bound in runner; reject a third attempt | Decision 53/61 and Qwen-first contract | `test_record_keeps_exact_segments_dependencies_and_one_repair` | safety-bound |
| Tuning image context | `source` in tuning fixture | Source under project `runs/` or `outputs/`; Pillow checks format/size | WP9 source paths | Runner CPU source/record tests; live image identity `not_run` | configurable |
| Held-out image context | In-memory 64x64 neutral PNG | Same generated bytes for every arm; no file write | Runbook held-out protocol | `test_record_keeps_exact_segments_dependencies_and_one_repair`; live `not_run` | protocol-bound |
| Evidence and lifecycle | `--output-root`, `vision.reasoning_evidence.output_directory`; managed pool settings | Unique label, project-local paths, `async with` and `finally` close; GPU snapshots before/after | Runbook `runs/wp13-planner` | `test_run_writes_scorer_record_and_closes_owned_runtime` (CPU double) | configurable |
| Held-out one-use identity | `HELDOUT_SHA256` frozen annotation artifact | Digest verified and same-revision manifest scan before live work | Frozen fixture hash above | `test_heldout_sha_refusal`; live one-use still `not_run` | artifact-bound |
| WP10 source digest | `IMPLEMENTATION_SOURCES` | Hash each listed file in manifest | WP10 manifest command | `test_manifest_digest_changes_with_planner_text` | artifact-bound |

The source literals retained in this path are classified in the table. No model, GPU, provider endpoint, cache path or secret is silently selected by the runner; the generated validated dev profile remains the source of truth. `MAX_INPUT_BYTES` in the scorer and the 5-second `nvidia-smi` probe timeout are safety-bound parser/probe ceilings, with oversize refusal tested. Live Qwen and GPU evidence remain `not_run`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Prompt revision C/X | Code-owned `PLANNER_PROMPT_REVISION`; no deployment setting | Distinct revision asserted in each patched planner test | V09 remains active; C/X patch files only | Each applied patch passed 81 planner tests; V09 restored | protocol-bound |
| Atomic excerpt limit and counting | `requirement_planner.max_atomic_excerpt_units` in `src/image_correction/config.py`; `configs/dev.yaml` = 4 | Existing range validation and unchanged `excerpt_units`/ledger checks | `configs/dev.yaml` | Both candidate tests check rendered 4-unit rule and repair feedback; existing planner/ledger tests cover non-default 2/16-unit limits | configurable |
| Scorer gold/run/output paths | CLI `--gold`, `--run`, `--output` in `scripts/wp13_planner_score.py` | Resolved paths must remain inside project root; input file and output parent checked | Runbook project-local `tests/fixtures/` and `runs/wp13-planner/` examples | `test_rejects_unknown_case_and_outside_path`; synthetic score tests | configurable |
| Scorer JSON input size bound | `MAX_INPUT_BYTES` in `scripts/wp13_planner_score.py` | File size checked before JSON parse | No profile; small offline evaluation protocol | `test_rejects_oversize_json_before_parse` lowers the bound and exercises the rejection | safety-bound |

## Handoff

### Attempt 2

- **Current status:** Phase A Attempt 2 CPU changes are implemented and self-reviewed; final focused tests and lint passed. V09 is active and both candidate patches are unapplied. Phase B GPU, WP10 live manifest and WP12-B2f editor reruns are `not_run`.
- **What was already done:** One permitted held-out annotation correction is permanently frozen at SHA `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`; five-case tuning gold, source-bound scorer, Qwen-only runner, manifest source binding and exact runbook are present. C/X patches were each applied, tested and reversed. CPU tests use test doubles and do not establish Qwen quality.
- **What the next agent must do:** Integrate these files and the ignored patches into the main checkout; verify hashes, exact local Qwen artifacts and fresh profiles; run the ordered runbook. Select by tuning, invoke held-out once for winner and V09, requalify WP10 with its expanded implementation digest, then execute WP12-B2f's precise stale-evidence list. Report GPU, cleanup and quality separately.
- **What must not be repeated:** Do not revise held-out gold, use held-out to choose between C/X, inspect secrets, call Gemini, reuse historical local profiles, alter excerpt validators, or claim CPU doubles as live inference. Do not apply both patches together or leave one applied after comparison.

- **Current status:** Phase A CPU complete, V09 active in the worktree; phase B GPU evaluation and downstream evidence are `not_run`.
- **What was already done:** Held-out SHA frozen before tuning evidence; N043 and scorer written; C/X patch files stored under `.tmp/wp13/` and each applied/tested/reversed; runbook and this audit completed. No runtime patch is active.
- **What the next agent must do:** The PM adds N043 to `docs/note/README.md` and transfers the fixture, scorer, runbook and ignored patch files to the main checkout. The Opus GPU agent implements the Qwen-only runner described in the runbook, generates fresh profiles from current `configs/dev.yaml`, evaluates V09/C/X on tuning with identical thinking-off settings, selects using decision 57 and gold omissions, runs the winner and V09 once each on the frozen held-out set, then produces new WP10 VLM and WP12-B2f editor evidence. Record actual commands, hashes, costs, GPU observations and cleanup.
- **What must not be repeated:** Do not edit/reveal the frozen held-out cases to tune prompts, evaluate both candidates on held-out, call Gemini, reuse WP9/WP10 local profiles, re-run WP9, re-verify N042 A01-A12, loosen atomicity or fabricate live evidence.

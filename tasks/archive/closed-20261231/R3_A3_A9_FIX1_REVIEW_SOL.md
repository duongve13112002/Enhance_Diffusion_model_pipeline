> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 9 fix round 1: Sol delta re-review, round 2

## Verdict: PASS

Reviewed **c352df7..bc13096**, candidate **bc13096e7a3cd04b3b3185c3c51c3803dd74ccd1**, branch **r3-a3-20261007**. Requested reviewer assignment: GPT-6.1 Sol, high effort, fresh reviewer. This review is independent of implementation and the parallel Opus re-review; its results were not consulted. Scope follows decision 112 point 5: merged findings, their siblings, and regressions from changed lines. No remaining delta defect or new P0/P1 review miss was identified. This is Windows CPU/source acceptance, not release or live-inference qualification.

All four merged items are fixed. N4/N5 remain the explicitly assigned unchanged residuals. Decisions 176a and approved 178b retain their existing meaning. Runtime/test/profile files were not edited; this report is the sole reviewer-added repository file. This reviewer made no commit or push.

## Per-item disposition

| Merged item | Disposition | Evidence and sibling schedules |
|---|---|---|
| **1. A9-C1 + N3: complete dumps; omit retry fields only in identity/planning digests; unchanged off golden** | **Fixed** | `config.py:5845-5859` provides explicit identity projections; the general serializer was removed. `:5862-5889` restores explicit off-reference declarations in reconstructable profile payloads. General JSON, JSON-string, shaped and profile dumps retain both required retry fields; Python/JSON profile payloads reconstruct the same settings. The main selection replayed the placement reconstruction and B3 six-overlay dry-run/CLI tests that previously failed. Unchanged off golden passes. Independent parent/head comparison covers 55 configurations, every applicable digest consumer, and a non-retry store override: only the intended dump and WP8 changes occur. |
| **2. A9-C2 + N1: recovery resumes committed reason; deletion follows that reason; marker-write failure has an honest outcome** | **Fixed** | `correction_jobs.py:1734-1741` selects only validated pending reasons, preferring rights over job-ended cleanup. `auto_reference_artifacts.py:266-276` uses that reason and retains known D across later ordinary failures. Original sharing-violation schedule passes. Independent probes interrupt cleanup twice, with either another sharing violation or completion-marker write failure, then recover. Siblings cover rights revocation followed by job end, both orders of job-ended/rights pending markers, two pending rights reasons, and actual terminal `transition()` calls. Normal cleanup preserves all six derived artifact kinds byte-for-byte; rights drains remove them. Started reason sets never acquire invented `rights_unverifiable`. Completion failure before publication, failure after COMMIT, and later inspection failure report `revoked_drain_incomplete`, never `not_committed` for the already observed D. |
| **3. Sol R1: absolute request deadline compared at H, sync and async** | **Fixed** | `auto_reference_access.py:439-440` captures the durable job deadline; `:408` supplies it to the shared final gate; `:228,235` compare it after B-protected validation. The exact round-1 Sol forward-clock probe now passes in both helpers: request deadline is now+20 ms, monotonic remains 100.0, and validation advances the aware clock to now+30 ms; zero sends occur. Tracked before/equal/after request and lease controls, rollback/cap controls, and request-comparison callback revocation pass. Comparisons and coercion precede the last local allowlist check. |
| **4. N2: exact-cap equality test** | **Fixed** | New tracked `test_exact_monotonic_cap_at_h` covers request/lease, sync/async, equality and `nextafter(cap, -infinity)` with aware rollback. Round-1 boundary probes also pass at below/equal/above. Reviewer M1 changes only the final monotonic `>=` to `>` and is killed by the new tracked equality case, with an intended assertion failure and no setup error. |

The parent-source negative control reproduces five failures: C1 lossless JSON, N3 WP8 identity, C2 sharing-violation recovery, and R1 in both helpers. It asserts import origin under the extracted exact parent source. N2 was a coverage gap in otherwise correct code; it is demonstrated by the mutant rather than an artificial parent failure.

## Findings and residual dispositions

**Blocking findings: none.** No concrete wrong result was found in the delta. No unchanged P0/P1 defect was discovered that would fail this round as a review miss.

| Residual | Class / location | Disposition, behavior, and remaining action |
|---|---|---|
| **N4** | Unchanged sweep isolation; `correction_jobs.py:1759-1804`, `auto_reference_artifacts.py:327` | Retained as requested. Initial target enumeration can fail on an unreadable marker before other jobs are attempted. Source-reasoned, unchanged class; this review does not claim a new reproduction or a fix. Use remains refused, but unrelated recovery can be delayed. A separate task can isolate target inspection failures and retain deterministic error reporting. |
| **N5** | Unchanged unreadable prior marker; `correction_jobs.py:1743-1766,2099-2146` | Retained as requested. An unreadable earlier marker prevents proving a later requested reason and gives unknown until storage is repaired. Source-reasoned, unchanged class. This is distinct from the newly fixed recovery path that already observed D and subsequently loses readability. PM must preserve unknown-outcome guidance and the lack of repair tooling in acceptance documentation. |

Neither residual is relabeled as completed work. SQLite 3.49.1, Linux/CI, power-loss durability and later socket/provider timing remain separate qualification limitations. Under 176a, H is the authority handoff; this review does not impose socket-time authorization or remote recall. Under 178b, retries remain bounded, BUSY-only and outside B/L. The non-BUSY refusal regression still passes; no new generic retry or second transport owner was added.

## Research evidence

Checked the fix handoff's research/configuration tables first. Reused existing primary-source research instead of making forbidden network requests.

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| SQLite marker authority, writer reservation, publication phases | `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md`, E11/E12/E20/E22; fix handoff at bc13096; raw current store | Reused recorded primary documentation/experiments; raw project source | Started/completed reasons require integrity-validated durable artifacts; recovery carries the observed reason and phase. B excludes cooperating writers; no new SQL enters L. | documented / source-verified |
| Clock and handoff boundary | Same research, E13/E16 and ordering model; raw access layer and original Sol probe | Reused research; raw source; fresh clock experiments | Aware deadlines and monotonic elapsed caps serve different purposes. Both are checked before H; all callback-bearing comparison/coercion occurs before final local state validation. | source-verified / experiment |
| JSON serialization API | Installed Pydantic **2.13.5**, `BaseModel.model_dump` and `model_dump_json`, canonical CPython **3.12.10** | Inspected local signatures and raw implementations; fresh reconstruction tests | `model_dump(mode=...)` returns mappings, JSON string dumping uses the selected serializer. Required profile fields must remain available to reconstruction; evidence projection belongs at identity boundaries. No device/dtype/model lifecycle behavior is added. | source-verified / experiment |
| Identity canonicalization and source-evidence closure | Six consumer implementations at parent/candidate; `test_evidence_hash_scopes.py` closure implementation | Raw source and independent source-isolated comparison | Original canonicalization is retained. Scope memberships and complete import closures match the parent; changed source bytes stale existing bound evidence normally. | source-verified / experiment |

Environment receipt verifies canonical interpreter and pip origin: CPython 3.12.10, pip 25.0.1 in the canonical read-only `.venv`, Pydantic 2.13.5, SQLite 3.49.1, Windows build 26200. No dependency/environment change or install.

## Configuration impact and row-by-row audit

Review-only: no runtime edit or new configuration was introduced. Audited the implementation's existing retry configuration, identity projection, deadline sources and retention behavior. Ten profiles still explicitly declare retries **3 / 0.05** and references off; nine load and retain their golden digests. The SGLang example's existing validation refusal is unchanged. No unclassified delta literal, ignored setting or hidden deployment default was identified.

| Operational value/behavior | Configuration/source | Validation | Example/profile | Executed override/failure test | Literal class |
|---|---|---|---|---|---|
| Reservation attempts | `correction.store.handoff_max_attempts`; CorrectionStoreSettings/Limits; production factory | Required StrictInt 1..100 | Ten unchanged profiles, 3 | A9 nine-profile 7 override; A8 fix1 factory/observed retry and invalid cases; fix1 complete-dump matrix | configurable |
| Retry delay | `correction.store.handoff_retry_backoff_seconds` | Required finite StrictFloat >0..60 | Same profiles, 0.05 | 0.123 dump/digest/factory overrides; A8 fix1 backoff and invalid cases | configurable |
| Absent/off/auto references | `correction.references.mode`; optional references block | Existing mode and auto prerequisites | Existing correction profiles | Absent/off/auto matrices; unchanged golden; both profile serialization modes reconstructed | configurable |
| Runtime/store identity projection and JSON field names | `config.py:5845-5859`, six consumer call sites | Only the two named keys omitted when references absent/off; auto retains them | No profile or golden re-pin | 55 parent/head configurations; non-retry busy-timeout override stays bound in all applicable identities | protocol-bound |
| Reconstructable profile declarations | `config.py:5862-5889` | Complete required retry fields; explicit off reference block restored; stage/placement contracts retained | Dev and all placement profile round trips; B3 overlays | JSON-string/shaped dumps, YAML loader, Python/JSON reconstruction, B3 dry-run/CLI | protocol-bound |
| Absolute request deadline | DurableCorrectionJob `deadline_at`; existing service job timeout | Existing aware timestamp; captured once and checked at H with equality refusing | Unchanged profiles | Original forward-aware-clock schedule in both helpers; before/equal/after tracked request controls; M3 killed | configurable |
| Lease deadline | Reference use TTL, rights expiry, `expiry_safety_margin_seconds` | Existing finite/aware bounds and margin | Existing validated profiles | Lease/request sibling controls; A8/A9 expiry and rollback; original forward-lease probe | configurable |
| Monotonic cap | Earlier request/lease remaining budget | Captured once; checked before B and again after validation, before final local check | Shared sync/async path | Equal, nextafter-below and above; rollback; slow validation; M1 killed | safety-bound |
| Comparison coercion and callback ordering | `_check_release`, including new request comparison | Every callback-bearing sample/comparison before final local allowlist; no I/O under L | Both helpers | Tracked request comparison callback, A8/A9 reentrant comparison/clock tests | safety-bound |
| Pending purge reason and precedence | Validated immutable marker protocol; `pending_auto_reference_purge_reason` | Started minus completed; prefer rights; completed rights certifies the same closed drain set | Retention and job-end recovery | Four tracked reasons; independent mixed/two-rights/repeated-interruption/terminal schedules; M2 killed | safety-bound |
| Known-D recovery failure envelope | Existing purge exception protocol; sweep recovery block | Later ordinary failure cannot erase observed D; process interrupts retain their class | Store/sweep entry points | Started-write refusal, completion pre/post-COMMIT failure, later inspection failure; A8/A9 phase/interrupt cases | safety-bound |
| Marker reasons, error codes, serialized keys and modes | Existing purge protocol; identity/profile mapping keys | Validated reasons; typed incomplete/unknown/absent classes unchanged | Existing service/API | A9 public/locked/API matrices and new recovery controls | protocol-bound |
| None sentinels, empty pending set and deterministic reason choice | New private optional request deadline/reason state | No pending work returns None; selection uses validated nonempty sets | No deployment choice | No-pending/repeated-sweep controls; mixed pending schedules; both helpers | safety-bound |
| Ordinary SQLite writer wait | Existing `correction.store.busy_timeout_ms`; B remains zero-wait | Existing configured bounds | Existing profiles | A8 real-peer contention; independent +1 non-retry override identity binding | configurable |
| Model family/variant/task/format; provider/path/endpoint | Existing schemas, unchanged | No model/backend/network protocol changes | Existing profiles | Diff/source audit; no live inference claim | configurable |
| Device topology/dtype/RAM/VRAM; workers/concurrency/batch | Existing schemas, unchanged | No resource/residency choice added | Existing profiles | CPU scheduling/store/peer tests only | configurable |
| Geometry/steps/guidance/strength/seed; inference and provider budgets | Existing schemas, unchanged | No inference policy change | Existing profiles | Diff/source audit and permitted unit/contract tests | configurable |
| Cache/temp/output and lifecycle | Existing contained settings, unchanged | No runtime directory/default added; reason governs deletion scope | Existing profiles | Artifact, store and terminal tests; byte-preservation probes; owned cleanup receipt | configurable |
| Synthetic bytes, sharing/write faults, clocks, neighbors, matrices, pool/transport doubles | Tests/probes only | Explicit offline contract tests; no inference or performance claim | None | All selected tests and three mutants | test-only |

No new artifact-bound literal. All new runtime literals are protocol-bound names/modes or safety-bound optional state/reason-selection logic; no new numeric operational default appears in changed runtime lines.

## Digest consumers and evidence scope

| Touched consumer | Independent result against exact parent |
|---|---|
| `correction_runtime.correction_settings_from_runtime(...).config_sha256` | Equal wherever applicable, absent/off/auto and both retry overrides; non-retry store override changes identity. |
| `embedding_live_smoke._config_sha256` | Equal in all configurations; non-retry store override changes identity. Implementation source inventory remains equal; source bytes still change its implementation hash. |
| `r1_cli_manifests.runtime_settings_sha256` | Equal in all configurations; non-retry override remains bound. None/malformed inputs remain covered by module tests. |
| `reviewed_authorizations.runtime_config_sha256` | Equal in all configurations, including nine unchanged off pins. Auto retry override remains bound. |
| `sprint4_evaluation.managed_sprint4_evaluation_runner` | Equal for all applicable managed profiles. Constructor uses a labelled pool double whose lease raises; no service starts. Explicit absent/off/auto override probes pass. |
| `wp8_evaluation.planning_identity` | `include_store=False` remains equal. `include_store=True` changes only absent/off: reinserting exactly the two original retry fields into the captured candidate payload reproduces the parent's digest. Auto remains equal and binds overrides. |

Comparison receipt: **357 unchanged digest/payload comparisons**, **36 intended complete-dump changes**, **36 intended WP8 changes**. All other identity fields and original UTF-8/canonicalization choices retain their meaning. Full auto-mode JSON dumps match the parent. Configurations without correction remain equal.

Independent comparison of the five top evidence-scope inventories, their full project-import closures, and embedding's implementation inventory gives **six equal inventories**. No scope broadened or narrowed; `test_evidence_hash_scopes.py` passed. Changed source bytes invalidate source-bound qualification under existing rules. This review does not refresh, relabel or rebind historical live evidence. The deliberate WP8 projection can make a parent-era off-mode freeze stale; it remains an explicit identity mismatch rather than silent acceptance.

## Commands and results

Aliases: `W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S=W/.tmp/review-a9f1-sol`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Every Python invocation used `P -s -B`. `S/runner.py` sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash source-only `PYTHONPATH`, matching `-o pythonpath`, S-local TEMP/TMP, Hypothesis storage and pytest cache, and `CUDA_VISIBLE_DEVICES=-1`. Controller and each xdist worker assert source origin and flags. `project_tmp` is redirected to the owning basetemp. Exact parent/mutant source overrides stay within S and are origin-asserted; production imports always use W/src. Maximum `-n 2`; negative controls and mutants use `-n 0`.

```powershell
& P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-main --junitxml=S/main.xml `
  tests/unit/test_auto_reference_a9.py tests/unit/test_auto_reference_a9_fix1.py `
  tests/unit/test_auto_reference_a8.py tests/unit/test_auto_reference_a8_fix1.py `
  tests/unit/test_auto_reference_a8_regressions.py tests/unit/test_auto_reference_a8_storage.py `
  tests/unit/test_auto_reference_off_golden.py tests/unit/test_auto_reference_artifacts.py `
  tests/unit/test_missing_object_placement.py tests/unit/test_b3_cluster_smoke.py `
  tests/unit/test_correction_jobs.py tests/unit/test_evidence_hash_scopes.py `
  tests/unit/test_correction_runtime.py tests/unit/test_embedding_live_smoke.py `
  tests/unit/test_r1_cli_manifests.py tests/unit/test_reviewed_authorizations.py `
  tests/unit/test_sprint4_evaluation.py tests/unit/test_wp8_evaluation.py

& P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-probes --junitxml=S/probes.xml `
  S/test_probes.py S/test_round1_replay.py::test_forward_wall_request_jump_at_h `
  S/test_round1_replay.py::test_exact_monotonic_boundary_at_h `
  S/test_round1_replay.py::test_forward_wall_lease_jump_at_h_refuses

git archive --format=zip --output=S/base.zip c352df7 src/image_correction
Expand-Archive -LiteralPath S/base.zip -DestinationPath S/base
# With REVIEW_SOURCE set to the actual absolute forward-slash S/base/src:
& P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-base --junitxml=S/base.xml `
  'tests/unit/test_auto_reference_a9_fix1.py::test_complete_dumps_and_identity_only_retry_projection[off]' `
  tests/unit/test_auto_reference_a9_fix1.py::test_off_planning_identity_ignores_retry_policy `
  'S/test_probes.py::test_interrupted_twice_reason_and_byte_scope[sharing-reasons0]' `
  S/test_round1_replay.py::test_forward_wall_request_jump_at_h

& P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-extra --junitxml=S/extra.xml `
  S/test_probes.py::test_actual_terminal_transition_after_interrupted_purge `
  S/test_probes.py::test_completion_commit_then_acknowledgement_failure
& P -s -B S/identity_matrix.py head
# Same script with REVIEW_SOURCE=S/base/src, then reset it:
& P -s -B S/identity_matrix.py base
& P -s -B S/compare_identities.py
& P -s -B S/mutants.py
& P -s -B S/environment.py
& P -s -B S/process_check.py
& S/cleanup.ps1
git diff --check c352df7..bc13096
git diff --quiet
git status --short
```

The aliases describe the actual absolute arguments; the retained scripts/logs provide exact executable/source/basetemp details. Counts below are per invocation, not an additive full-suite claim.

| Check | Actual result | Evidence class / retained receipt |
|---|---|---|
| Main permitted selection, including all six other touched modules' test files | **4,465 passed, 4 skipped**, 366.01 s, one dependency warning | Windows CPU unit/contract, real SQLite stores/peers, labelled model/transport doubles; `S/main.log`, `main.xml` |
| Independent original/sibling probes | **31 passed**, 53.18 s | Real stores, synthetic sharing/write faults and injected clocks; `S/probes.log/xml`, `test_probes.py`, `test_round1_replay.py` |
| Actual terminal transition and post-COMMIT completion failure | **3 passed**, 7.14 s | Additional sibling schedules only; `S/extra.log/xml` |
| Exact parent negative controls | **5 expected behavioral failures**, 11.18 s; zero collection/setup errors | `S/base.log/xml`; C1/N3/C2/R1 reproduced |
| Identity/source-scope matrix, parent and candidate | **55 configurations each**, six equal inventories; all intended-equality/projection/non-retry-override controls passed | `S/head-identities.json`, `base-identities.json`, `identity-comparison.json`, scripts/logs |
| Targeted reviewer mutations | **3/3 killed**, four intended assertion failures, zero setup errors | `S/mutants.json`, scripts and per-mutant log/XML |
| Canonical Python/pip, Pydantic signatures/source, origin/flags | Passed | `S/environment.json/log`; no install |
| Candidate source/test identity and read-only Git checks | Twelve source/test blobs match bc13096; diff checks pass; AGENTS/CLAUDE identical | `S/candidate-files.json`; branch unchanged; concurrent documentation-only HEAD advance recorded below; report is sole reviewer addition |
| Process ownership and cleanup | Zero reviewer Python processes remained; **113,151,422 bytes reclaimed**, 7,573 files removed; zero scratch subdirectories remain | `S/process-check.json`, `cleanup-targets.json`, `cleanup-result.json` |

Main skips: Linux fork inheritance, B3 POSIX symlink probe, B3 native Linux ownership, unavailable directory links. Warning: existing Starlette/AnyIO deprecated BlockingPortal alias. These are not delta failures.

Final Git observation: another actor advanced HEAD to **4e29c11aa575e18c93b88553939b7974255260fd**, adding only `tasks/R3_A3_A9_FIX1_REVIEW_CLAUDE.md`. Its commit title reports PASS; only the title/file inventory was observed after completing this review, and its contents/findings were not read or incorporated. `src`, `tests` and `configs` are identical to bc13096, and all twelve candidate source/test blobs were rechecked. This review still covers exactly c352df7..bc13096; its report remains untracked. No tracked modification was made by this reviewer.

One identity-scope harness error used `set(root_name)` instead of `{root_name}` and attempted a character-named module. Both early matrix logs were retained as harness errors; correcting the scratch script produced the successful receipts above. Those errors are not product findings, test passes or mutant kills. A WMI process query was denied; the later successful psutil ownership check inspected process command lines privately, reported only owned PIDs/counts, found zero remaining owned Python processes and zero unreadable Python processes. No unrelated process was stopped.

| Mutant | Deliberate defect | Killing case and observed wrong result |
|---|---|---|
| M1-cap-equality | Final monotonic `>=` becomes `>` | New tracked exact-cap sync/request case sends instead of refusing; 1 assertion failure. |
| M2-invent-reason | Recovery substitutes `rights_unverifiable` for the committed pending reason | Independent twice-interrupted job-end schedule records an extra reason; 1 assertion failure before accepting any data-loss outcome. |
| M3-request-at-H | Disable new final aware request comparison | Original Sol forward-aware jump permits H in sync and async; 2 assertion failures. |

## Coverage and not_run

| Dimension | Coverage / result |
|---|---|
| Research/configuration gates | Tables present and audited first; selected-version installed API and existing primary evidence reused. All changed values/literals classified above. |
| Serialization/reconstruction | General/JSON-string/shaped/profile dumps, Python/JSON/YAML round trips, placement loader, B3 six-service overlay/dry-run/CLI; passed. |
| Purge phase/reason/deletion scope | All four reasons; mixed pending reasons in both orders; two rights reasons; repeated interruptions; actual terminal job end; failed writes before/after completion COMMIT; later unreadability; exact reason/phase API matrices; passed. |
| Byte/evidence retention | Six derived kinds preserved under job-end cleanup and removed under rights drain; bundle/source/metadata retention covered by artifact/store tests; no fabricated recovery reason. |
| Deadline and authorization | Both helpers, aware request/lease, before/equal/after, monotonic rollback and boundary, comparison callbacks, durable B/H schedules, single H, BUSY-only retry; passed. |
| Other touched modules | Full permitted test files executed; every applicable digest compared against exact parent; WP8 two-key projection verified independently; unchanged evidence scopes/closures. |
| Lifecycle/platform/security | All reviewer invocations completed and peers joined; no service/model/provider started; owned process check and guarded cleanup passed. Windows CPU evidence only; no real secrets inspected. |
| Documentation/Git | Scoped task report only; no tracked edit, commit or push. Acceptance documentation remains PM-owned. |

**not_run:** full repository suite; other auto-reference modules outside the authorized A8/A9/artifact/golden selection; redundant historical scratch probes/mutants; extra static checks (no source edit, no unresolved static suspicion); Linux/Ubuntu CI/native fork/ownership; unavailable link probes; fixed-SQLite release qualification; power-loss/unsupported-filesystem durability; GPU/model/provider/network/cloud/live inference; quality, throughput, performance and fairness; live-profile/evidence requalification; independent Opus results; commit/push. No `.secrets/` credential was opened, searched, copied, hashed or staged. Test credentials are generated dummy fixture data only.

Cleanup traversed only reviewer-owned S targets, verified resolved workspace containment and zero reparse points before native PowerShell deletion. Other reviewers, earlier task scratch, shared `.tmp/tests`, models, venv, real secrets and run evidence were untouched. Only small cited receipts and reproduction scripts remain at S top level, approximately **1.01 MB**; there are no retained copied-source/cache/test/temp subdirectories. The parent zip was removed.

## Handoff

- **Current status:** REVIEWING. **PASS for c352df7..bc13096**, round 2 of the attempt-9 chain. No remaining delta blocker; no live/release qualification claim.
- **What was already done:** all four merged items dispositioned; 4,465 selected tests passed/4 skipped; 34 independent probe cases passed across two invocations; five exact-parent failures reproduced; three mutants killed; six identity consumers and six evidence-scope inventories audited; row-by-row configuration/literal audit; twelve candidate blobs verified; owned scratch removed and receipts retained. No tracked file edit, commit or push.
- **What the next agent must do:** PM combine this report with the independent Opus re-review and make the round-2 accept/redesign decision. At acceptance consolidate public documentation/unknown-outcome guidance and lessons, retain N4/N5 and fixed-SQLite/Linux qualification limitations, and qualify stale source-bound evidence separately. PM owns integration/publication.
- **What must not be repeated:** general serializer identity omission; fabricated recovery rights reasons; loss of observed D; omission of final absolute request or monotonic checks; equality acceptance; callbacks after final local allowlist; off-golden re-pin; silent historical evidence rebinding; reopening approved 178b or changing 176a to socket authority; counting harness failures as mutant kills; broad unauthorized replays; deletion of another reviewer's scratch; secrets access; reviewer commit/push.

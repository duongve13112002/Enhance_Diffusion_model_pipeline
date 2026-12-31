> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1 — fix round 1 delta review (Sol)

**VERDICT: FAIL.** New P1 dispatch-authority regression; the requested refusal of invisible risk-reason code points is incomplete (P2). Original F1/F2/F3/SOL-1/SOL-2 reproductions are closed. This is round 2, the last review of this chain; PM disposition/redesign is required, not another unrestricted review round.

Candidate: `ee4aa4a`, delta `e6e1238..ee4aa4a`, branch `r3-sqlite-driver-20261008`. Fresh independent Codex reviewer, user-assigned GPT-6.1 Sol / high effort; no delegation. The separate Opus review was not read. No tracked file changed, commit or push; this newly requested report is untracked.

## Per-item disposition

| Round-1 / PM item | Fixed? | Delta evidence and sibling result |
|---|---|---|
| Claude F1: health opens poisoned store / bypasses read limit | **Fixed** | Setup identity property; only `SqliteSetupError` maps to SQLite 503. Tracked rollback and held-read-slot tests pass for both drivers. Independent native held-write-lock probe opens no store connection and returns 200; injected setup failure under that lock returns structured 503. Rollback still refuses data access. |
| Claude F2: ignored machine-local profile scan | **Fixed** | `git ls-files -- configs` supplies the inventory. Forbidden-`rglob` regression passes; no local profile created or edited. Deliberately selected profiles still receive schema validation. |
| Claude F3: reference binding / per-connection recheck / origin tests absent | **Fixed** | Reference positive admission and five tampered fields refuse; prefix, distribution, native-parent and stdlib-wrapper origin tests pass; both-driver mismatch tests demonstrate actual connection closure. Author RA/RB/RC failure logs sampled below. |
| SOL-1 / Claude N1: synchronous async-caller provenance reads | **Fixed for reads; regression in sibling hook** | Original Sol held-exclusive-lock probe replay: heartbeat 16 ms (stdlib), 31 ms (pysqlite3), versus 359 ms in round 1. Tracked pre/post-paid heartbeat, cancellation and error translation pass. Independent two-caller repeated cancellation drains reads, closes connections and settles each paid call once. However moving the pre-dispatch validator off-loop introduces F1 below. |
| SOL-2: Gemini evidence ignores policy/runtime | **Fixed** | Complete eight-field identity equality, three-field policy digest and producer-policy checks. Original mismatched producer now refuses before dispatch. Unchanged synthetic reports admit before tampering; tracked field mismatches refuse. Independent reports generated on each actual driver refuse when loaded under the other driver. Unavailable runtime refuses in both loaders. |
| Visible accepted-risk reason; invisible code points refused | **Partly fixed; not complete** | Invisible-only format, combining and bidi strings refuse. Mixed ASCII plus U+200B/U+202E/U+2066/NUL still authorizes risk; F2 below. Visible ASCII with an ordinary combining accent also remains verbatim; it is not treated as an invisible-only reason. |
| Canonical minimum version | **Fixed** | Leading-zero properties pass; reviewer plus signs in every component, leading/trailing whitespace, newline and tab all refuse. Shared policy validator reaches every owner and evidence model. |
| SOL-N1 / wider import linter, including scripts | **Fixed for requested static forms** | Ten imported/attribute/builtins aliases and literal-name variable cases pass; miniature scripts-tree violation is detected. Computed arbitrary module strings remain outside the documented static check, not a new production import violation. |
| Public health body documentation | **Fixed** | Architecture/deployment enumerate fields, degradation, engine-only setup identity, setup 503 and rollback data refusal. No instance identity is exposed. Text warns that operator risk reasons are public. |

## Findings

### F1 — P1 — pre-dispatch worker completion is no longer the final authority check

- **Class:** authorization/transport handoff; sibling cancellation/deadline schedules.
- **Changed location:** `src/image_correction/gemini_editor.py:340-343`. Reachable caller: `gemini_correction_route.py:319-337`, where the callback checks cancellation, the candidate deadline and destination authorization.
- **Root cause:** the new `await run_non_abandonable_thread(pre_dispatch_validate)` checks state in a worker, then yields back through worker completion/shield/task scheduling. The event loop can process revocation or cancellation before the editor resumes; it unconditionally calls `client.aio.interactions.create` without another guard or a release token binding authority to handoff.
- **Reproduction:** [test_review_probes.py](../.tmp/review-sqlite2-sol/test_review_probes.py), `test_real_route_resume_gap`, six cases. Run the real `GeminiCorrectionRouteExecutor.execute`, real route callback, real `GeminiEditorAdapter` and real ledger. Support/runtime/registry, credentials and transport are explicitly labelled test doubles. The registry's last successful validation schedules an event-loop callback with `call_soon_threadsafe`; that callback revokes destination rights, sets `context.cancel_requested()`, or advances the route clock beyond its deadline. Transport records the state at its entry. No actual provider/network call occurs.
- **Observed:** each current-delta case records `validated -> revoked/cancel_flag/deadline -> dispatch-invalid -> completed`, **one transport call**. A single runtime control substitutes the prior synchronous callback scheduling at the changed line: `validated -> dispatch-valid -> invalidation -> completed`. The actual guard would refuse a subsequent check in each invalid state. [route-gap-fixed.txt](../.tmp/review-sqlite2-sol/route-gap-fixed.txt). Direct adapter schedules independently show the same ordering in [probes.txt](../.tmp/review-sqlite2-sol/probes.txt).
- **Expected / impact:** a revocation/cancellation/deadline change processed before paid transport handoff must prevent dispatch. The previous no-await callback-to-SDK path did not allow this event-loop schedule. Current behavior can send cloud-bound image bytes after the route's authority is invalid, even if later orchestration refuses the result.
- **Status:** **reproduced** for the real route/control flow with labelled authority/transport doubles; the production registry's rejection behavior is source-verified at `_revalidate` / `validate_destination_now`. No claim of live cloud reproduction.
- **Sibling sweep:** all three invalidation forms reproduce; both direct adapter and correction-route consumers exercised. Task cancellation during owned ledger reads correctly drains (separate passing probes); that does not close this cancellation-flag schedule. Reference witness callbacks also acquire the new resume gap, but no additional witness corruption finding is asserted.
- **Minimal fix:** split blocking preparation from final dispatch admission. Keep ledger reads off-loop, then revalidate a revocation-aware authority/operation token, cancellation and deadline at the final handoff with no unguarded scheduling gap; serialize concurrent revocation and transport release where required. Merely re-running the same blocking callback on the event loop restores SOL-1, and merely checking task cancellation does not cover destination revocation. Track the three schedules as refusal regressions.

### F2 — P2 — mixed invisible characters still satisfy the accepted-risk gate

- **Class:** validation allowlist / incomplete requested bug-class fix.
- **Changed location:** `src/image_correction/sqlite_driver.py:57-64`; test expectation at `tests/unit/test_sqlite_driver.py:765-772`.
- **Root cause:** `any("!" <= char <= "~" ...)` establishes existence of one ASCII glyph, not exclusion of invisible code points. The property test explicitly accepts every other character when such a glyph exists. The handoff/note narrow the rule to invisible-*only* strings; the user's review brief requires invisible code points refused.
- **Steps:** reviewer `test_record_mixed_unicode_behavior` and `test_mixed_invisible_reason_bypasses_real_minimum`. Construct `SqlitePolicy("stdlib", "999.0.0", "review" + character + " reason")` for U+200B (format), U+202E (bidi override), U+2066 (bidi isolate), and NUL; qualify the actual installed engine. Probe source above; [unicode-gate.txt](../.tmp/review-sqlite2-sol/unicode-gate.txt).
- **Observed:** all four reasons qualify real stdlib SQLite **3.49.1**, `minimum_version=999.0.0`, `wal_reset_fixed=false`, retaining the invisible character. The invisible reason is also eligible for verbatim public health/evidence serialization.
- **Expected / impact:** these reasons must fail validation under the requested code-point refusal, before they can authorize the minimum/fix bypass. This does not imply an attacker can change operator configuration; the defect is incomplete enforcement of the explicitly requested risk-acceptance contract.
- **Status:** **reproduced**, CPU native engine and policy validation.
- **Sibling sweep:** standalone U+200B/U+FEFF, combining U+0301/U+034F and bidi U+202E/U+2066 refuse; mixed format/bidi/NUL accept. An ASCII base plus combining accent is retained and is a different, potentially visible text case; do not silently normalize evidence or blanket-ban legitimate composed text to fix invisible controls.
- **Minimal fix:** define/enforce a whole-string character policy for forbidden controls, format/bidi/default-ignorable fillers, alongside a visible-text requirement and length bound. Preserve acceptable text verbatim. Add mixed-character refusal properties instead of mirroring the `any` implementation. Align the note/audit with the user's requested rule.

## Coverage, research and configuration audit

Research gate checked first: the fix handoff supplies its research table and configuration impact. Reused part-1 primary-source research; no external API/version invention or online access.

| Research source/version | Read / evidence | Conclusion |
|---|---|---|
| Project `resources.py`, `gemini_call_ledger.py` at ee4aa4a | Raw source; worker/cancellation/closure probes | Non-abandonable reads retain owned work; final dispatch admission is a separate invariant. |
| Installed CPython 3.12.10 `asyncio.to_thread`, `Runner.close` | Raw local library source in [bootstrap-source.txt](../.tmp/review-sqlite2-sol/bootstrap-source.txt) | `to_thread` uses the loop executor/context copy; runner shuts that executor down. Both-driver loop-shutdown probes find no added live threads. |
| Delta, round-1 reports, retained Sol probe source and author RA/RB/RC/M4/M5 logs | Raw project source/logs; experiment replay | Original reader, health, inventory and evidence defects close; new callback schedule remains unsafe. |

No values were changed by this review. Profiles, schemas, budgets and artifacts remain those audited in the fix task. Rows verify the changed paths, including all four owners' triples.

| Configuration path / value | Validation / profile | Override or failure evidence | Literal class / disposition |
|---|---|---|---|
| `knowledge.store.sqlite_driver` | Closed driver; existing dev/service profiles | Both-driver health/store/origin tests | configurable; pass |
| `knowledge.store.sqlite_minimum_version` | Shared canonical triplet + engine gates; same profiles | Version properties; plus/whitespace refusal | configurable; pass |
| `knowledge.store.sqlite_accepted_risk` | Shared bounded reason; same profiles | Invisible-only refusal, mixed-character probe | configurable; **F2** |
| `requirement_planner.sqlite_driver` | Producer policy equality; full identity admission; existing planner profiles | Both producer refusals; both actual-driver report swaps | configurable; pass |
| `requirement_planner.sqlite_minimum_version` | Canonical validation; hash/runtime binding; same profiles | Nondefault policy digest; tampered report refusal | configurable; pass |
| `requirement_planner.sqlite_accepted_risk` | Bounded reason, hash/identity binding; same profiles | Policy hash/identity tamper; mixed-character probe | configurable; binding pass, **F2** |
| `vlm_diagnostic.sqlite_driver` | Existing explicit factory policy; dev diagnostic profile | Both-driver native heartbeat, two-caller cancellation | configurable; pass |
| `vlm_diagnostic.sqlite_minimum_version` | Shared canonical validator; same profile | Required/invalid configuration and version probes | configurable; pass |
| `vlm_diagnostic.sqlite_accepted_risk` | Shared reason validator; same profile | Provenance identity assertion; mixed-character probe | configurable; **F2** |
| `correction.store.sqlite_driver` | Existing required schema; dev/correction profiles | Tracked inventory/configuration tests | configurable; runtime explicitly part 2 |
| `correction.store.sqlite_minimum_version` | Shared syntax only in part 1; same profiles | Canonical properties/configuration tests | configurable; runtime explicitly part 2 |
| `correction.store.sqlite_accepted_risk` | Shared reason validator; same profiles | Invisible/mixed probes | configurable; **F2**, runtime part 2 |
| `knowledge.store.max_read_connections` | Existing data-read semaphore; health opens none | Held read slot and native held write lock, both drivers | configurable; pass |
| Existing ledger busy timeout / lifecycle | No budget/default change; owned read helper | Native lock heartbeat; repeated two-caller cancellation and same-thread closed-connection checks | configurable budget / safety-bound ownership; pass |
| Existing candidate deadline, cancellation and authorization at pre-dispatch | Route controls remain configured; new worker handoff | Real route invalidation/control schedules | configurable deadline / safety-bound release; **F1** |
| Health/report/digest fields, canonical parser width and length bound | Documented schemas and existing constants | Positive admission, per-field refusal, health bodies, properties | protocol-bound; pass except F2 character policy |
| Origin checks, engine fix floors, wheel identities | Unchanged selected-driver gates/pins | New origin/closure regressions; author mutant logs sampled | safety-bound / artifact-bound; live install/CI not_run |
| Fixture clocks, policies, budgets, doubles | Reviewer-owned scratch, explicit labels | Focused native/mock tests only | test-only |

Model family/variant/task/format, provider/endpoints, artifact paths, devices/dtype/RAM/VRAM, inference geometry/steps/seed, retry counts, cache/output/temp configuration are unchanged by this delta. No hidden new deployment default found. F1 violates lifecycle/authority behavior; F2 invalidates the character-policy audit claim.

| Dimension | Coverage / result |
|---|---|
| Correctness, health, failure paths | Rollback/saturation/setup failure replay; held write lock; data refusal preserved. Pass. |
| Evidence binding and staleness | Eight-field concurrency identity, reference identity, policy hashes, producer mismatch, actual other-driver loading, unavailable driver, evidence hash scopes. Pass. Synthetic report `cloud_live` labels establish no provider qualification. |
| Concurrency, cancellation, settlement | Both-driver exclusive-lock heartbeat; pre/post-paid cancellation/errors; two callers repeatedly canceled with two distinct settled sequences and no resettlement. Pass for ledger reads; F1 at transport. |
| Threads, connections, shutdown | Same-worker execute-after-close checks for every captured ledger context; eight simultaneous identity reads per driver followed by `asyncio.run` shutdown leave no added thread; Windows ledger rename succeeds. Fake provider clients close; real route call ownership clears. No new leak found. |
| Parsing, configuration, literals | Canonical parser tests pass; Unicode sibling sweep identifies F2. |
| Imports/origins/platform | Alias/scripts regressions and all four origin tests pass. Windows native evidence only; Linux/CI not_run. |
| Tests and research | Appropriate delta/store/smoke/configuration/hash selection; original source/log replays. Research gate present. Test harness mistakes corrected only in scratch and identified below. |
| Docs, security, scope | Health docs match body; risk docs expose F2 narrowing. No secrets inspection, installs, network, GPU/model/provider calls, tracked edits or publication. |

## Bootstrap timing disposition

**Not a new flake introduced by this delta.** `test_legacy_wal_bootstrap_waits_only_within_configured_budget`, ledger `__init__`, and `_enable_wal_before_deadline` have identical ASTs between e6e1238 and ee4aa4a; [source comparison](../.tmp/review-sqlite2-sol/bootstrap-source.txt). The selected policy remains canonical and unchanged. The test sleeps before releasing its exclusive lock while the constructor has a 500 ms wall-clock budget; scheduling/host load can consume that budget. New tests can increase suite load, but no changed bootstrap behavior is responsible. It passed in this review's two-worker suite. Keep the author's observed parallel sensitivity as an inherited test/environment residual; no P0/P1 review miss is alleged and no unchanged runtime failure blocks this attempt.

## Commands and results

All runs: canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python 3.12.10 / pip 25.0.1; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src`; `TEMP`/`TMP=.tmp/review-sqlite2-sol/temp`; Hypothesis storage under that reviewer root; `-p no:cacheprovider`; at most `-n 2`. Worktree import origin asserted before the suite and in each reviewer script. Existing project-owned fixture cleanup still owns its fixture directories.

Main: `python -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<source> --basetemp=.tmp/review-sqlite2-sol/pytest` with exactly:

```text
tests/unit/test_sqlite_driver.py tests/unit/test_knowledge_store.py tests/unit/test_gemini_call_ledger.py tests/unit/test_reference_retrieval.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_smoke.py tests/unit/test_vlm_diagnostic.py tests/unit/test_gemini_editor.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_api.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py
```

Reviewer runs use `python -m pytest -q -s -p no:cacheprovider -o pythonpath=<source> --basetemp=.tmp/review-sqlite2-sol/<listed-temp> .tmp/review-sqlite2-sol/test_review_probes.py`, with the selections below. Tests that observe wrong dispatch/character acceptance intentionally assert the observed ordering; their green execution reproduces findings, not release acceptance.

| Run | Result / retained log |
|---|---|
| Main scoped suite | **1399 passed, 22 skipped**, 269.38 s; [tests.txt](../.tmp/review-sqlite2-sol/tests.txt). Four Windows symlink privilege skips, eighteen profiles without editor. |
| Initial reviewer probes, `probe-tests`, all then-defined cases | **35 passed, 4 harness failures**; [probes.txt](../.tmp/review-sqlite2-sol/probes.txt). Mistaken `VlmStageRequest.request_id` argument corrected; no product finding inferred. |
| Two callers, `probe-two-callers`, `-k two_callers` | Four harness assertion failures: cross-thread DB-API access reports thread affinity before closed-state checking. Replaced with same-worker context closure assertions. [probes-two-callers.txt](../.tmp/review-sqlite2-sol/probes-two-callers.txt). |
| Corrected two callers, `probe-two-callers-fixed`, same selection | **4 passed**, 5.92 s; [probes-two-callers-fixed.txt](../.tmp/review-sqlite2-sol/probes-two-callers-fixed.txt). |
| Initial real route, `route-gap`, `-k real_route` | Six harness failures: visual verifier double was not callable. Corrected the double before inferring any finding. [route-gap.txt](../.tmp/review-sqlite2-sol/route-gap.txt). |
| Corrected real route, `route-gap-fixed`, same selection | **6 passed**, 4.82 s; three unsafe schedules reproduced, three old-scheduling controls. [route-gap-fixed.txt](../.tmp/review-sqlite2-sol/route-gap-fixed.txt). |
| Mixed invisible actual gate, `unicode-gate`, `-k bypasses_real_minimum` | **4 passed**, 4.15 s; four forbidden-character acceptances reproduced. [unicode-gate.txt](../.tmp/review-sqlite2-sol/unicode-gate.txt). |
| Original Sol script copied into reviewer root: `python .tmp/review-sqlite2-sol/round1_replay.py` | Both native heartbeat probes fixed. Script then exits 1 at the newly correct mismatched-producer refusal; original positive expectation is obsolete. Tamper/admission siblings replayed by tracked/current reviewer tests. [round1-replay.txt](../.tmp/review-sqlite2-sol/round1-replay.txt). Claude scratch was deleted; its recorded health/inventory/origin/mismatch probes replay through corresponding regressions and added schedules. |
| Mutations / controls | One reviewer runtime substitution at the changed hook replays prior synchronous scheduling; real route and direct adapter probes distinguish it. No tracked mutation or source copy needed. Author RA/RB/RC/M4/M5 logs sampled: respectively 5, 2, 1, 4, 7 substantive failures. Their unchanged mutant reruns are not_run. |
| Static/Git | `git diff --check` clean; tracked diff remains empty. HEAD initially ee4aa4a; an external documentation-only commit advanced it to `7efe47b` during review, adding only the Claude report. `git diff ee4aa4a..HEAD -- src tests` is empty; tested candidate source/test bytes remain unchanged. This reviewer made no commit. |

Successful reviewer probe executions: **49 cases** (35 initial unaffected cases + 4 corrected concurrent cases + 6 corrected route cases + 4 new Unicode cases). No broad repeat of identical passing bytes.

## not_run, cleanup and handoff

- **not_run:** full suite, Linux, hosted Windows/Ubuntu CI, clean dependency install/download/wheel availability, GPU/model/cloud/provider/network/quality/performance, correction-job part 2 / A3 all-writer qualification. These are explicit scope/environment gates. Ruff/mypy/Flake8 and unchanged author mutants were not repeated without concrete lint/type suspicion. No live qualification claim.
- **Cleanup:** removed **164.79 MiB** (15,995 files) of reviewer-owned disposable scratch; retained 674 report/protected entries. No traversal/deletion of links, `.secrets`, models, run evidence or ledger/database files. Small cited sources/logs and protected synthetic ledger/run fixtures remain; exact totals/skipped paths are in [cleanup.json](../.tmp/review-sqlite2-sol/cleanup.json). No service started. Probe tasks, native lock threads, owned reads, loop executors and fake clients drained/closed.
- **Current status:** REVIEWING / **FAIL**, final round of this chain; F1 is wrong authorization at transport and cannot be accepted as a fail-closed residual.
- **What was already done:** original finding replays, changed-line review, requested sibling schedules, configuration/research audit, worker shutdown/closure checks, bootstrap classification and scoped tests. Production and existing task files remain unchanged.
- **What the next agent must do:** PM merges this report with the independent Opus delta review, confirms F1/F2 dispositions and chooses redesign/next task under decision 112/130. Retain part-2/platform/CI release gates; add final-handoff invalidation regressions before accepting a redesigned implementation.
- **What must not be repeated:** another broad round on unchanged bytes; full-suite worktree runs; installs/provider/network/GPU/model calls; local-profile changes; protected-evidence cleanup; or treating passing observation probes/synthetic cloud-shaped reports as provider acceptance.

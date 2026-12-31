> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 4 independent review

Reviewed once on Windows CPU: `3b64212..a7ce78e5fb4125d0f20016ee1e45d23eb33150dd`, branch `r3-a3-20261007`. No tracked files edited. Read the round-2 triage and Attempt 4 before code inspection. The source delta comprises seven runtime files, two test files and the task record; it changes no configuration or profile. This report and `sol-a3-a4-review-evidence.json` are the small retained reviewer reports. The evidence report embeds the independent probe and mutation-builder source plus the observed output, so reproductions survive scratch deletion.

## Findings

### R3-A4-SOL-F1 — P1 — authority is constructible and transferable, rather than registry-bound

**Locations:** `src/image_correction/correction_jobs.py:3053` and `:3126`; `correction_pipeline.py:621`; `support_assembly.py:253` and `:1348`; `reviewed_authorizations.py:608`. New Attempt 4 code. **Class:** wrong authorization / missing issuer and subject binding. **Reproduced**, five independent cases across the main probes and restart probe.

`AutoReferenceUse` has a public constructor accepting the store, job, digest, expiry and clock, with no minting token or registry membership. Dispatch accepts subclasses and calls their virtual `dispatch`. Support assembly checks only `isinstance` and copies the object; neither the accessor nor pipeline compares its job/store/bundle with the consuming input. The type annotation `InstanceOf` makes the same type check, not a registry grant.

Steps, using the real `Stored` fixture, preparation, assembly and pipeline with labelled consumers:

1. Construct a new `AutoReferenceUse` with the correct stored digest, expiry one day beyond the actual bundle expiry, and clock one second beyond that actual expiry. Dispatch succeeds; expected refusal of expired rights. `test_public_constructor_cannot_extend_bundle_expiry` fails `DID NOT RAISE AutoReferenceRevokedError`.
2. Prepare donor and victim stores. Revoke/purge the victim completely. Replace its support authority with the donor's genuine authority; assemble and run. Run for matching `job-1` identifiers in different stores and for support relabelled `job-2`. In both cases the editor receives one revoked reference payload and the result is `unsupported`; expected no editor call and FAILED `auto_reference_authority_revoked`. These use the public support replacement path, not private-attribute injection.
3. Construct an `AutoReferenceUse` subclass whose `dispatch` returns `consumer(*args, **kwargs)`. Support accepts it. After revocation the accessor calls the consumer without checking or leasing. Expected refusal; observed `DID NOT RAISE`.
4. Start a fresh canonical Python interpreter, assert the copied worktree import origin, reopen the store and reconstruct `AutoReferenceUse` from scalar store paths, digest, expiry and clock. No registry is created. Child exits 0 and prints `accepted without registry mint`; expected that scalar reconstruction cannot recreate process authority.

**Why it matters:** dispatch can validate the wrong job's purge marker, or caller-supplied lifetime, while handing another job's revoked bytes to a consumer. This breaks the central allowlist invariant despite every visible call using the accessor. These are in-process API misuse paths; no claim is made that a remote HTTP client directly supplies Python objects.

**Minimal fix:** mint through a process-local issuer registry, require exact registered authority identity and prohibit subclass dispatch substitution. Bind the consuming job, store/registry instance and exact approved reference material to that grant; validate the binding on assembly and dispatch. Derive clock/expiry from revalidated registry material, not public constructor arguments. Persist only descriptors; require fresh registry resolution on process restart. Exact-type checking alone does not fix the constructor or cross-job cases.

**Sibling sweep:** public construction, subclass dispatch, same-name jobs in different stores, different job identity, public support replacement and fresh-interpreter reconstruction all fail. Direct pickle fails and public pipeline reconstruction drops the private authority (pass); these serialization checks do not prevent public scalar reminting. Shallow copying retains the active lock and does not defeat nesting exclusion (pass). Pipeline and identity share the same type-only accessor; both need the issuer/subject binding.

### R3-A4-SOL-F2 — P2 — structural tests accept a new unguarded bytes reader

**Locations:** `tests/unit/test_auto_reference_use_guard.py:392`, `:401`, `:443`, with limited helper coverage at `:673`. New Attempt 4 tests. **Class:** incomplete taint propagation / structural false negative. **Reproduced** by own mutant S1.

In copied source only, append:

```python
def _review_unguarded_reference_reader(request: EditRequest) -> bytes:
    return request.references[0].image.data if request.references else b""
```

In `CorrectionPipeline.run`, immediately before `_request_binding_problem`, add:

```python
hashlib.sha256(_review_unguarded_reference_reader(request)).hexdigest()
```

This reads and hashes automatic reference bytes before the first guarded preflight, including when the reference authority has already been revoked. The seven applicable structural tests all pass on this mutated copied source. Expected a structural failure on the new unguarded consumer.

The scan trusts local calls as internal; their result taint is inferred only from a four-name carrier annotation regexp. A `bytes` return therefore loses taint. Direct return of `.image.data` is not a checked consumer operation. This is not an equivalent mutant: a real byte consumer was inserted before dispatch.

**Why it matters:** the mandatory future-reader release gate provides a false pass for an ordinary helper extraction, so the instance repair does not enforce the claimed structural invariant.

**Minimal fix:** propagate reference-derived byte taint through helper bodies/returns irrespective of a `bytes`/container annotation; reject direct byte reads outside approved scopes. Include reachable helper modules rather than only selected route files. Add this exact regression and a helper-module variant.

**Sibling sweep:** S2 appends the same new reader in the OpenAI route; the exact-site registry rejects it with an assertion (killed). Existing guard-removal self-tests pass on baseline. S1 survives all seven structural assertions covering the pipeline, constructor/import classification, identity and route entry/read/handoff registries. Only two own mutants were used; none of the implementer's nine was replayed. Helper modules such as `visual_composition`, `composite_transport` and `reference_downscale` are not in `ROUTE_LEVEL_MODULES`; their current guarded callers were source-traced, but the registry is not an exhaustive reader test over those modules.

### R3-A4-SOL-F3 — P2 — cancellation skips the post-consumer authority check

**Location:** `src/image_correction/correction_jobs.py:1648`. New Attempt 4 exception handling. **Class:** incomplete exceptional-exit invalidation. **Reproduced**.

Dispatch a consumer through a genuine minted authority. Inside the consumer revoke the job, observe `AutoReferencePurgeError` while its lease is held, then raise `asyncio.CancelledError`. The consumer's cancellation escapes because `except Exception` excludes this `BaseException` subclass. Expected revocation to outrank the consumer error and become `AutoReferenceRevokedError` / FAILED `auto_reference_authority_revoked`.

**Observed:** `test_revocation_outranks_consumer_cancellation` fails with `asyncio.exceptions.CancelledError`; the post-yield check never runs. The test's finally block verifies both locks were released and purge can complete, so this is a precedence defect, not a lock leak.

**Why it matters:** the new failed-call guarantee does not cover a required cancellation path. **Minimal fix:** recheck authority for exceptional exits including cancellation (using a correctly scoped `BaseException` handler or equivalent finalization), preserving the original cancellation when authority remains current.

**Sibling sweep:** baseline RuntimeError plus revocation is correctly superseded; independent RuntimeError, TimeoutError and CancelledError without revocation all release the descriptor and active locks and permit another dispatch/purge. Cancellation with revocation is the failing case. Entry failure, busy lease, nesting and cross-process drain are covered by the focused baseline tests.

### R3-A4-SOL-R1 — P2 residual / pre-existing review miss — late persistence leaves refused artifacts

**Locations:** `src/image_correction/candidate_coordinator.py:848`, `:860`, `:899`, `:905`; store refusal at `correction_jobs.py:1872`. These persistence lines are unchanged by Attempt 4; treat this as a residual/separate fix, not an Attempt 4 ladder-budget finding under the parent single-pass policy. **Class:** publication before authority commit / non-atomic evidence retention. **Reproduced** on ordinary and composite branches.

Run real guarded preparation, pipeline and identity finalization to obtain a passed result. Revoke and fully purge before `_persist_candidate`. Invoke the real persistence method. `record_candidate` raises `AutoReferenceRevokedError` and records no candidate, but preceding artifact writes have already committed. Ordinary branch retains `raw_candidate` and `final_report`; composite branch additionally retains `composite_candidate` (and support mask artifacts). Expected no candidate/report/composite retained after this late revocation.

**Why it matters:** refusing candidate registration is not equivalent to withholding candidate bytes and success reports from artifact storage. **Minimal fix:** use an authority-checked atomic publication operation which stages the artifacts and commits their records plus candidate registration only while the job is current; clean owned staged outputs on refusal. A one-time precheck alone leaves the concurrent-revocation race.

**Sibling sweep:** both raw and composite late windows reproduced; store registration and final COMPLETED transition correctly refuse revoked jobs. The retained artifacts, not candidate acceptance, are the failing result. The request explicitly included after-consumer retention, which is why this unchanged sibling was examined.

## Coverage

All pass entries below assume a genuine authority bound to the intended material; F1 invalidates that premise for substituted inputs.

| Dimension | Evidence / result |
|---|---|
| Capability preflight | `_use`, entry/exit revocation sweep: pass |
| Sent-edit planning / composite geometry | `_use`; `composite_transport` byte readers traced inside it; consumer sweep: pass |
| Reference cap / resizing | `_use`; `reference_downscale` readers traced; focused suite: pass |
| Compiler and compiled evidence | `_use` on default and route compiler; compiled images are descriptors only: pass |
| Editor / provider payload construction / retries | `_use` surrounds route closure, placement wrapper and adapter; Gemini retry prevalidation and Images SDK retries disabled traced; no live calls: pass |
| Raw technical check, ordinary and transformed | Both `_use` sites and stage sweep: pass |
| Composite final technical check | `_use`, revocation re-raised and evidence discarded: pass |
| Ordinary visual / composite visual | Both `_use` sites; ADD/REPLACE x owner/record/policy/blob before/during visual: pass |
| Visual helper attachment construction / transport | `PipelineVisualVerifier` -> request builder -> attachments -> Qwen transport traced under outer dispatch; no additional current repair loop found in `verify_live`: pass in CPU/source scope |
| Identity split calls and reply storage | Finalize dispatch covers the complete judgement and storage; per-split `require_current`, revocation rethrow: pass |
| Revocation before/during each consumer | 32-point deterministic sweep and 24-example property, branch/selector regressions: pass |
| Purge API while use drains / afterwards | Real ASGI test verifies 409/started, then 204/completed; cross-store/process lease tests: pass |
| Minting, subject/material binding, process restart | FAIL F1: forged expiry, subclass, foreign store/job and fresh-process remint |
| Direct serialization / public rebuild | Pickle refusal; private authority omitted and public rebuild refuses: pass; scalar reconstruction fails F1 |
| Reentrancy / concurrent same-job use | Nonwaiting active lock, second grant/store refusal; copy shares lock: pass |
| Error precedence | Ordinary exceptions: pass; cancellation with revocation: FAIL F3 |
| Failure, timeout, cancellation resource release | Independent three-exception probes, subsequent dispatch/purge, no owned process remaining: pass |
| Structural guard catches future readers | FAIL F2: S1 survives; S2 caught |
| Candidate registration / final acceptance | Transactional tombstone gates: pass |
| No retained output after late revocation | FAIL residual R1: raw/report/composite artifact commits precede registration refusal |
| Research evidence | All five Attempt 4 rows have source/version, raw/summary, finding and evidence class. Reuse is explicit. Installed Python 3.12.10, Pydantic 2.13.5 `InstanceOf`, Hypothesis 6.168.3 and httpx 0.28.1 inspected locally: table complete |
| Configuration audit | All nine Attempt 4 rows present with configuration path, validation, profile, test and literal class. No settings/profiles changed. Behavioural claims in accessor, exceptional recheck and foreign-authority rows fail F1/F2/F3; table presence is not passing evidence |
| Docs / hash scopes / Git | Task handoff and named limits inspected; source-scope tests and diff whitespace pass; deferred integration documentation remains PM-owned. Branch/HEAD unchanged and tracked working tree clean |
| Security / environment | Read-only canonical venv, user site and bytecode disabled, worktree and mutant import origins asserted including child, no real secrets/GPU/model/provider/network calls or installs |
| Platforms / quality / performance | Windows CPU/mock/store evidence only; Linux, GPU/cloud, quality/performance and full suite `not_run` |
| Cleanup | Outcome appended after owned-tree deletion; inherited scratch is excluded |

## Tests and commands

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (3.12.10), pip 25.0.1 from that environment. Set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; TMP/TEMP/Hypothesis storage and all pytest basetemps/caches under `<worktree>/.tmp/sol-a3-a4-review`. Mutants replace PYTHONPATH with their copied `src`. Use forward-slash `-o pythonpath=...`; standalone probes also need `tests/unit` for the repository's legacy test imports. GPU visibility explicitly disabled for the independent probes and subsequent runs. No accelerator call occurred in the initial run.

Common arguments: `-n 2 -o pythonpath=<source> -o cache_dir=.tmp/sol-a3-a4-review/pytest-cache --basetemp=<scratch>/<run>`. First run: the two requested tests plus correction pipeline, composite pipeline, correction jobs/API, support assembly, auto-reference execution/audit/references, reviewed authorizations and both route suites: **529 passed, 1 directory-link host skip** (70.04 s). Direct persistence/runtime/source-scope follow-up: candidate coordinator, correction runtime, reference downscale and evidence hash scopes: **329 passed** (73.82 s). Total scoped tracked regressions: **858 passed, 1 skipped**; no full suite.

Independent main probe (`-n 2`): **5 failed, 4 passed** (7.28 s), proving F1/F3 and the release/pickle/copy controls. Late-persistence probe (`-n 0`): **2 failed** (5.12 s), both R1 branches. Fresh-process probe (`-n 0`): **1 failed** (4.10 s), F1 restart. Total independent probes: **8 failed, 4 passed**. Their first collection attempt failed on missing legacy `auto_reference_doubles`; corrected the standalone test path before any counted runtime result. No product or tracked test change.

Own mutations, copied source, focused tests only: **S1 survived** (seven structural tests passed, 9.39 s); **S2 killed** (exact-site assertion, 7.67 s). Each used `-n 1`, running together with at most two workers total. Parent and worker import-origin checks verified the mutant source. No third mutant, author-mutant replay, lint/typecheck replay, installs, external calls, model inference or broad tests.

Git diff whitespace check passed. No commit or push. The findings are proven defects; fixing them requires PM triage before implementation. Current status is REVIEW COMPLETE / NOT READY. Next agent must triage F1-F3 and the pre-existing R1 residual, preserve the genuine-authority consumer coverage, and repair the invariant. Do not replay the implementer's nine mutants, repeat unchanged research, edit frozen evidence or mistake CPU doubles for live acceptance.

Cleanup completed: **93,646,284 bytes / 3,751 files / 1,611 directories reclaimed**. Removed the reviewer scratch tree and 303 newly created test-fixture directories; 0 link entries removed without traversal. All inherited test/review/implementer trees were left untouched. Only the two small cited reviewer reports remain. All started test workers and child probes exited; no server was started.

VERDICT: FAIL

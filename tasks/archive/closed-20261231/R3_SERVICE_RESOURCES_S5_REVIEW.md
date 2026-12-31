> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES S5 review (fresh reviewer, Sonnet 5.5)

Scope: `git diff 3958c49c dbb6a9a9` in worktree `r3-svcres-s5`. Decisions 112, 130, 315, 371, 373, 407-410, 416(5); R-254, R-255, R-261. Single pass (decision 112), read-only except this file.

## Verdict: READY (P0 0, P1 0, P2 1 non-blocking-by-reading, P3 4)

F1 is the one finding that could be read as blocking. I did not block on it because no wrong outcome exists today: no consumer reads the attached gateway's drain `closed` as proof of anything (no GPU claim is released by this service, and the host-file admission never treats a resident member as a release proof). It becomes a wrong outcome the moment a supervisor trusts drain `closed` as "the model is gone". The PM may reasonably decide to return the task for F1; the fix is small (see F1).

## Evidence run (once, same bytes)

| Check | Result |
|---|---|
| Changed and new test files through `test_slot` (`-n 2`): `test_vlm_backend_{config,protocol,gateway}`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`, `test_wp12_vlm`, `test_evidence_hash_scopes`, `test_config_effect_{scan,gates}`, `test_config_key_effect` | 928 passed |
| Hypothesis `explore` hunt (6 properties in `test_vlm_backend_protocol.py`) | passed, no counterexample |
| Mutants (scratch copy, focused tests) | 3 of 3 killed (below) |
| Probes (scratch): loopback hostname matrix, lifecycle-dodge matrix over all non-OCR profiles, omitted-key matrix over both attached examples | clean except F3 |

Mutants: M1 alias containment instead of equality in `require_listed_alias`, killed. M2 freshness window times 100, killed. M3 attached accepts `allow_remote_endpoint`, killed.

Not run: full suite (decision 111), OCR profile dodge probe (OCR rules live in `load_ocr_service_settings`, not `RuntimeSettings`, unchanged by S5), live vLLM or SGLang (no GPU, no network).

First run note: the first test launch mis-passed the worktree as a positional argument and started collecting everything; I stopped it by recorded PID and re-ran with `--rootdir`. No effect on results.

## Findings

### F1 (P2, bug class: vacuous release proof) Drain reports `closed` for an attached gateway

- Where: `src/image_correction/vlm_backend.py:618` (`signal_counters(...)` hard-codes `loaded=False`); consumed by `src/image_correction/service_drain.py:84-97` (`counters_released`) and `:300-321` (`_close`); asserted by `tests/unit/test_vlm_backend_gateway.py:519` (`drain.state == "closed"`).
- Input: SIGTERM or drain on an attached gateway while the operator's vLLM or SGLang process still holds the model and its VRAM.
- Observed: drain ends `closed` (exit 0). The generic `counters_released` check sees `loaded=False`, no leases, so the proof holds. Nothing was released.
- Expected: the brief says an attached backend is a resident member with release proof `none`. `closed` should not be evidence of a release. Either report `loaded` truthfully (the resident model is loaded from this service's point of view, `model` residency), or give the attached pool a drain hook that returns "no release proof" so `_close` reports a distinct, non-release outcome.
- Impact: today none (documentation says "releases nothing"). Tomorrow any supervisor or evidence step that reads `closed` as "VRAM free" gets a false positive. The same `loaded=False` also contradicts the `claim_from_resources` resident-as-idle-`model` view in `resource_admission.py`.
- Minimal fix: set `loaded=True` while the poller sees a matching backend (or add an explicit `release_proof: none` field to the counters), and change line 519 to assert the truthful outcome; add one test that drain does not report a release.
- Evidence: `reasoned` (full path: `signal_counters` -> `_GatewaySignals.counters` -> `DrainController._close`); the test at line 519 is `reproduced` as the current asserted behaviour.

### F2 (P3, observability) A permanently mismatched backend is silent

- Where: `vlm_backend.py` state mapping (not ready, stale or mismatched -> `starting`) and `service_signal_front.py` `/ready`.
- Input: operator points the gateway at a backend with the wrong alias or version.
- Observed: unkeyed `/ready` stays 503 `service_starting` with a Retry-After advisory forever; no log line, no metric. The reason is visible only through the keyed `/ready`, service-info, or a chat 503 `backend_identity_mismatch`.
- Expected: a permanent mismatch is a configuration fault; `starting` invites retries indefinitely. Documented with a rationale, so this is a design note, not a defect.
- Fix: log once per distinct mismatch reason from the poll thread, or switch to `failed` after N consecutive mismatches (a profile value, decision 315). `reasoned`.

### F3 (P3, decision 315) Inherited source clamps on the poll settings apply to attached mode

- Where: `src/image_correction/config.py:1314-1315`: `readiness_poll_interval_seconds` `le=10`, `readiness_probe_timeout_seconds` `le=60`.
- Input: an attached profile with `readiness_probe_timeout_seconds: 120` (or poll interval 11).
- Observed: refused by the generic field bound (probe: 0.05 refused at the `gt`, 11.0 and 61.0/120.0 refused). The attached freshness window is derived from these, so the clamp bounds a user timeout choice.
- Expected: decision 315 forbids a constant ceiling on a user timeout unless classified as a wire/parser/real integrity limit. The clamps pre-date S5 for the managed path but are not classified in the S5 audit and S5 reuses them for a new mode.
- Fix: classify both as `defect` or `protocol-bound` with a reason in the audit, or lift them to a profile-level ceiling. `reproduced` (probe_missing).

### F4 (P3, robustness) Probe cycle bounds

- Where: `vlm_backend.py:283` (`BackendReading.checked_at`), `:408-412` (`fresh`), `_probe`.
- Observed: `checked_at` is stamped after the whole cycle (including the optional `/metrics` scrape), so a slow cycle makes a reading look newer than the earliest probe it contains. httpx timeouts are per operation, so a slow-drip body can exceed `probe_timeout` in total (the byte cap bounds size, not time). `stop()` joining the poll thread can raise.
- Impact: the freshness window `poll_interval + 4*probe_timeout` covers the usual case; a pathological backend can make `fresh()` true slightly longer than intended. Not a wrong outcome on a normal path.
- Fix: stamp `checked_at` at cycle start; add a total deadline per probe. `reasoned`.

### F5 (P3) `stop()` with leases held raises before stopping the poller

- Where: `vlm_backend.py:548-553`: `AttachedBackendPool.stop` raises `AttachedPoolError` when `_leased` is nonzero, before `self.backend.stop()`.
- Observed: a shutdown with in-flight leases leaves the poll thread running until the exception is handled by the caller.
- Expected: the drain waits for leases first, so this is reachable only on a forced stop. Fix: stop the poller in a `finally`. `reasoned`.

## Minor notes (not findings)

- The SGLang `--api-key` "health and models routes stay open" claim in `docs/note/R3-s5-backend-protocols.md` I could not confirm from the pinned `utils/auth.py` read; the routes the gateway probes are correct against `http_server.py` at v0.5.20.
- A comment mentions GPU utilization 0.92 where the example uses 0.9.
- `image_limit_per_prompt` is declared by the operator but not verified against the server (consistent with the brief: declared, not probed).
- JSON-schema `$ref` remote fetch in the backend was not probed (no network access allowed).

## Sibling forms probed

- Alias: exact equality (M1 killed); extra models listed, empty list, case and whitespace variants refused.
- Version: reported version other than the pin refused; prefix, suffix, `+local`, `.dev` forms refused; vLLM `/version` and SGLang `/server_info` shapes parsed per pinned source.
- Loopback: `localhost`, hostnames, `127.0.0.1`, `::1`, `0.0.0.0`, IPv4-mapped IPv6, userinfo, decimal and octal integer forms, trailing dot: only IP literals in the loopback range are accepted; `allow_remote_endpoint` and `service_api_key_file` refused (M3 killed).
- Redirects and proxy: `follow_redirects=False`, `trust_env=False`; real-transport test covers 302 not followed and bounded bodies.
- Images: non-inline (http, file, relative) refused by `validate_gateway_request`; unsupported request fields refused; response `finish` echoes the alias with fixed error codes.
- Lifecycle: `resident` iff `release_proof none`; no non-attached profile can dodge the release proof via `resident`/`none`; host admission refuses any peer beside an exclusive member; the gateway never signals or stops the operator's process.
- Clock: `time.monotonic` only; freshness scaled by M2 and killed.

## Coverage table

| Dimension | Result |
|---|---|
| 1 Fail-closed identity | Clean. States, alias, version, freshness window and clock verified; `starting` choice documented (F2 design note). |
| 2 Protocol / SSRF | Clean. Routes and bodies match pinned vLLM v0.30.0 and SGLang v0.5.20 source; non-inline images and unsupported fields refused. |
| 3 Loopback and redirects | Clean. |
| 4 Lifecycle / resources | F1 (P2), F5 (P3). S1 signals consistent otherwise; S2 drain generic proof vacuous for attached. |
| 5 Configuration audit | F3 (P3). New keys only `parallelism`, `max_queue_requests`, `image_limit_per_prompt`; no attached key can be omitted; llama.cpp unchanged; inline-only images classified `safety-bound` with no key. |
| 6 Evidence and docs | Clean. Nine golden re-pins match the removed lines; hash scopes and manifests agree; docs and examples agree with code; doubles labelled. |

## Retained literals in the changed path

Classified: route paths and header names `protocol-bound`; pinned versions `artifact-bound`; inline-only images and loopback-only `safety-bound`; test fixtures `test-only`; `loaded=False` in F1 and the inherited `le=10`/`le=60` in F3 are the two `defect`-class items.

## Delta review (fix round 1)

Scope: `git diff be49e9f8 f7d31ada` (17 paths), fresh Sonnet 5.5 reviewer, single pass (decisions 112(4), 130, 315, 416(5)), read-only except this section. Read: the first review above, the Gemini first review, `### S5 fix round 1` of the task file (both turns).

### Verdict: READY (P0 0, P1 0, P2 0, P3 2)

All five first-review findings and Gemini F1 are fixed and the fixes cover their bug class. The new `stopped_resident` outcome is reachable only as specified and nothing in the worktree reads exit 5 or the state as a release. No concrete wrong outcome found; the two P3 are residuals.

### Evidence (once, same bytes)

| Check | Result |
|---|---|
| Import origin (`PYTHONPATH` = worktree `src`, `ANTHROPIC_*` cleared) | `...\r3-svcres-s5\src\image_correction\__init__.py`; scratch copy asserted before each mutant |
| Changed test files through `test_slot`, `-n 2`: `test_service_drain`, `test_service_signal_front`, `test_vlm_backend_{config,gateway,protocol}` | `826 passed, 1 skipped` (the skip: Windows never generates SIGTERM, S2 D7) |
| Mutant R1: `counters_stopped_resident` without `not counters.stranded` | killed (2 tests: the `stranded` row of the 7-row matrix and `test_release_proof_none_can_never_be_a_release_...`) |
| Mutant R2: `counters_stopped_resident` with `slots_busy >= 0` instead of `== 0` | killed (same two tests, `busy_slots` row) |
| Probe `p1.py` (field validators, `freshness_seconds` arithmetic) | see P3-1 |

`not_run`: full suite (decision 111), Hypothesis `explore` (no new grammar or parser in the delta), ruff/mypy (the author ran them once; no suspicion), live vLLM/SGLang, Linux SIGTERM and exit-status execution, any S6 reader (absent in this worktree).

### First-review findings

| Finding | Status | Class coverage |
|---|---|---|
| F1 (P2) vacuous release proof | Fixed. `AttachedEndpoint.loaded` and `signal_counters(loaded=True)`; counters declare `release_proof_none`; `counters_released` is false for it; a clean drain ends `stopped_resident`, never `closed` | Every `SignalCounters(` constructor and `counters_released` consumer re-read: editor/SAM 3 proofs and DINO/embedding/OCR/gateway defaults leave the flag false and keep their own proof; the llama.cpp gateway still reads `any(replica.loaded)` from processes it stops |
| F2 (P3) and Gemini F1 silent permanent mismatch | Fixed. Fault code `backend_identity_mismatch` on a fresh `starting` reading; keyed `/ready` reason without `Retry-After` (the public body stays `{"ready":false}`); `service_ready_fault` on the keyed `/metrics`; one WARNING per reason and episode, logging only fixed codes and profile values | The mapping is an allowlist (`STARTING_FAULT_REASONS`); an unlisted fault string, `failed`, `closed`, `draining`, `serving` never change the reason (tests). Sibling forms left: P3-2 |
| F3 (P3) ceilings on the poll settings | Fixed for the briefed fields and, by the PM's second turn, for `request`, `startup`, `shutdown` timeouts. `gt` floors kept, `allow_inf_nan=False` added; override tests above the old ceilings and refusal tests for 0, negative, inf, nan, string, bool; the gateway cross-field rules (`config.py:1831-1836`, `:1855`) still hold (4000 s request timeout refused by the cross-field rule, not the field). A finite-but-overflowing value is P3-1 | Residual `le=` list recorded by the author as outside the brief |
| F4 (P3) probe bounds | Fixed. `checked_at` is the cycle start; total deadline per probe in `get_from_backend` and in the poller's `_get` (so any transport is bounded) | Safe direction: a reading's age is counted from its earliest probe, so it can never look fresher than its content; an overdue metrics scrape only drops the counts. Tests kill the end-stamp and no-deadline mutants (author M6-M8) |
| F5 (P3) stop order | Fixed. `stop()` stops the poller in a `finally`; a poller that will not stop replaces the lease error, both `AttachedPoolError`; a second `stop()` finds no thread and returns | `serve_vlm_gateway` closes only an unclosed pool; the managed pool is untouched |

### Check 2: the `stopped_resident` outcome

- Reachability. `_close` sets it only when `hooks.release_proof is None`, a source exists, `hooks.resident` is true (set by `create_vlm_gateway_app` only for `AttachedBackendPool`) and `counters_stopped_resident` holds (declares `release_proof_none`, `closed`, no fault, nothing stranded, no busy slot). A source that raises, a failed close (`AttachedBackendPool.stop` raising included) or any missing term ends `failed` (exit 4); `bind` refuses `resident` with a `release_proof`. The 7-row matrix covers each term; mutants R1 and R2 kill the two terms the author's own list did not touch.
- A managed service claiming `none`: `counters_released` is false and `hooks.resident` is false, so `failed` / `drain_proof_missing` / exit 4. A resident hook whose counters do not claim `none` gets the ordinary `closed` or `failed`.
- Ordering. The source is read after `hooks.close()` returned, and `AttachedBackendPool.stop()` sets `_closed` under its lock and joins the poller before the hook returns, so the counters are stable when read (`closed`, local leases only, no fault: a closed `_view` never carries the mismatch code). `resident` is a constructor-time constant, so it cannot race the counters. During `closing` the overlay already reads the source's `closed`, so `/health` and `/ready` stay 503 `closed` / `service_closed` through the whole transition.
- Consumers swept. `overlay` maps it to `closed` counters; `health_failure`, `ready_reading`, `_STATE_REASON`, `DrainGate.refusing` (any state but `serving`) and the `POST /v1/drain` body (state string) need no change; `serve_listener` is the only exit-status reader in `src`, `scripts` and `tools` (grep of `DRAIN_FAILED_EXIT_STATUS`, `drain.state`, exit 4/5: no script, supervisor or evidence step reads either; `deploy/compose.example.yaml` uses `restart: "no"`). Nothing treats exit 5 or the state as a release; `contracts/README.md`, `docs/deployment.md` and the protocol note say only `0` is a proven release. Note for S6 (author already states it): a restart-on-failure supervisor would read every clean SIGTERM of an attached gateway as a failure (exit 5); that is the PM-decided contract, not a defect.

### Check 3 and 4

- Timeout fields: `gt=0` floors kept; `inf` and `nan` refused (probe: all five fields refuse `inf`, `nan`, `0.0`); override and refusal tests exist (names in `test_vlm_backend_config.py:339-416`). One gap: P3-1.
- Probe-cycle deadline and start stamp cannot make a stale reading look fresh (above). The doubled window `poll + 2 x 4 x probe_timeout` is stated in both example profile comments, `configs/README.md`, the protocol note and `freshness_seconds`'s docstring; the one dependent test was updated.

### Findings

#### P3-1 (P3, bug class: removed ceiling without arithmetic closure) A finite huge probe timeout makes the freshness window infinite

- Where: `config.py:1316-1319` (no upper bound, only `allow_inf_nan=False`), `vlm_backend.py:318-326` (`freshness_seconds`), `vlm_backend.py:408` (`fresh`).
- Input: attached profile with `readiness_probe_timeout_seconds: 1.0e308` (finite, accepted by the field: probe confirmed `ok`).
- Observed: `AttachedBackendSpec(..., probe_timeout_seconds=1e308, poll_interval_seconds=2.0).freshness_seconds == inf` (probe `p1.py`), so `clock() - checked_at > inf` is never true: the last ready reading stays fresh forever and the gateway keeps reporting `serving` after the backend dies. A poll interval above `threading.TIMEOUT_MAX` makes `Event.wait` raise `OverflowError` in the poller thread (probe: `wait OverflowError` at 1e308), which ends the poller silently; the window is then as long as the declared interval, so that case is only the operator's own value.
- Expected: the refusal of `inf` is meant to keep the stale-reading guard finite; the derived window must stay finite.
- Impact: contrived (a value above about 2.2e307 s); no committed profile is near it. Before the ceiling removal `le=60` made this impossible.
- Minimal fix: in the attached gateway validator, require `math.isfinite(poll + 2 * 4 * probe)` (an invariant of the derived value, not a ceiling), plus the same finite check on the derived join timeout. `reproduced`.

#### P3-2 (P3, bug class: mismatch classification boundary) The fault code is wider and narrower than "configuration fault"

- Where: `vlm_backend.py:_probe` (`status != 200` on the version route returns `REASON_VERSION`) and `_IDENTITY_REASONS`.
- Observed (wider): a single non-200 answer from the version route (`/version`, `/server_info`) while the backend is otherwise healthy reads `backend_version_mismatch`, so for that cycle `/ready` carries the permanent-fault reason without `Retry-After`, `/metrics` shows `service_ready_fault` and a WARNING says "fix the backend or the profile". The next good cycle clears it (and the next mismatch logs again, since the episode ended). Chat already answered `backend_identity_mismatch` for it before the round; the round makes the signal louder.
- Observed (narrower): a backend whose models route is permanently malformed or of the wrong shape reads `backend_protocol_error`, which stays `starting` with `Retry-After` and no log: the silent form F2 targeted, for a different reason.
- Impact: operator-facing wording only; no wrong serve decision (every form is fail-closed). `reasoned`.
- Fix (optional): separate "version route answered but unequal" from "version route not 200", and either log `backend_protocol_error` once per episode or treat it with the identity reasons.

### Coverage table

| Dimension | Result |
|---|---|
| 1 Findings fixed, class covered | Clean. F1-F5 and Gemini F1 fixed; sweeps re-checked (P3-2 sibling note) |
| 2 `stopped_resident` contract | Clean. Reachability, managed refusal, failed-close exit 4, consumer sweep, ordering verified; two new mutants killed |
| 3 Removed timeout ceilings | P3-1. Floors, inf/nan refusal, cross-field rules, override and refusal tests present |
| 4 Deadline and start stamp | Clean. Age counted from the earliest probe; doubled window documented in profile comments and docs |
| 5 Regression in changed lines | Clean. 826 passed, 1 skipped; no changed line affects a non-attached service (the flag defaults false, the fault code needs the attached pool) |
| 6 Configuration, docs, secrets, cleanup | Clean. No new key; logs carry only fixed codes and profile values; contract, deployment, protocol note and configs README agree with the code; scratch removed |

### Retained literals in the changed path

`DRAIN_STOPPED_RESIDENT_EXIT_STATUS = 5`, the state name `stopped_resident`, `BACKEND_MISMATCH_CODE`: `protocol-bound`; `PROBES_PER_CYCLE` and the factor 2: `protocol-bound`; no `defect` left in the changed path apart from the P3-1 derived-window closure.

### READY

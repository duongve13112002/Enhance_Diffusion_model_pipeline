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

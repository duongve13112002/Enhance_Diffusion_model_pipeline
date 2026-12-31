> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP8 SAM diagnosis: `sam_execution_failed` in run `wp8-final-c`

Date: 2026-10-05. Host: Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), diagnosis only. No tracked source, test, config or `dev.yaml` was edited. Main at `e5937a5`.

## Result

**Root cause: nothing was listening on the SAM endpoint.** The WP8 execute phase never starts `sam3-serve`. The route's `owned_services` hold only `editor-serve` and `correction-serve`. `correction-serve` reaches SAM as an HTTP client on `segmentation.base_url` (`http://127.0.0.1:8090/v1`) and, with no server there, gets a refused connection. `support_assembly.py` collapses every non-`startup_timed_out` exception into `sam_execution_failed`. SAM, its profile settings and VRAM co-residency are not the problem: with the service started, the same profile and source segment `cup` correctly, with or without `sdxl-editor` running.

This is a harness composition defect, not a SAM defect. It is also the same failure as Phase B attempt `-e` ("support failure, because SAM was not started", `tasks/R2_FINAL_GPU_PHASE_B_TASK.md:70`).

## Checks

| Check | Class | Result |
|---|---|---|
| Error mapping: `support_assembly.py:523-530` (`except Exception` to `sam_execution_failed`; only `code == "startup_timed_out"` is separate) | CPU, code inspection | Confirmed. The real cause is hidden by design. |
| Client path: `openai_images_correction_route.py:400` (`self._sam_client_factory()`), `correction_production.py:1081-1099` (`_sam_client`, `Sam3ExternalClient` over httpx to `segmentation.base_url`) | CPU, code inspection | Confirmed. The route never runs SAM in process. |
| Profile `segmentation` block vs `configs/dev.yaml:110-` | CPU | Identical for every setting I compared: repository and revision, snapshot path, cuda, bfloat16, sdpa, thresholds, workers, `unload_when_idle`, host lease, port 8090. No derivation mismatch. |
| Owned services of the route: `configs/evaluation/wp8.local.yaml:46-76` and `wp8.example.yaml:61-86` | CPU | Only `editor-serve` and `correction-serve` per route. `ServeCommand.SAM3` exists in `wp8_contracts.py:233` and is allowed by the schema, but no route lists it. |
| Execute logs `.tmp/wp8-wp8-final-c/logs/execute-20261005T000525291128Z/` | CPU | Only `editor-serve` and `correction-serve` logs. There is no `sam3-serve` log. |
| Live repro 1: client call with 8090 empty (`.tmp/samdiag/sam_probe.py`, vi-mug source sha256 `61188190fad1...`, text `cup`, `selection all`) | CPU live, no model | Failed in 2.0 s. Chain: `Sam3ClientError code='transport_failed'` ("External SAM 3 transport failed with unknown completion"), caused by `httpx.ConnectError`, `httpcore.ConnectError` and `ConnectionRefusedError [WinError 10061]`. |
| Live repro 2: `sam3-serve` started on the same profile, same probe | GPU live | OK in 15.9 s (cold). `region_target_0` detected, 1 candidate, score 0.953, 321874 px, provenance `transformers_sam3`, `facebook/sam3` at `3c879f39...`, transformers 5.17.0, cuda, bfloat16. |
| Live repro 3: `sdxl-editor` `editor-serve` started the WP8 way (port 8100, idle), then the same probe | GPU live | OK in 12.5 s, same result. The editor holds no VRAM while idle (0 MiB). SDXL is not loaded during the support stage, so co-residency does not arise. |
| Teardown | - | Both owned process trees killed. Ports 8070, 8090 and 8100 free. Board 0 MiB, same as the 0 MiB baseline. The remaining `python.exe` processes are other agents' pytest runs (not touched). |

Baseline before the live runs: RTX 5070 Laptop, 0 MiB of 8151 MiB used, 19.0 GB free RAM, no listener on 8070/8080/8090/8100-8102.

Not proven, and not needed: the exact execute-phase child log. It was redacted, so the root cause rests on the identical failure signature reproduced from the real client code and profile, plus the absence of any `sam3-serve` child.

## Fix proposal

Class: harness composition gap, an owned dependency of the execute route is missing, and the error mapping hides it.

1. **Minimal, config only.** Add a `sam3-serve` owned service to each active route in `configs/evaluation/wp8.local.yaml` and `wp8.example.yaml`, before `correction-serve`, which must stay last (`wp8_contracts.py:399-403`):

   ```yaml
   - command: sam3-serve
     service_id: null
     readiness_base_url: http://127.0.0.1:8090
   ```

   - `readiness_base_url` is the loopback origin of `segmentation.service.port`.
   - `/health` is the readiness path (`ServeCommand.readiness_path`, verified 200 live).
   - The schema allows up to 4 services and `service_id` only for editor. No code change is needed for the launcher (`wp8_live_process.py:405-431` builds the argv generically).
   - Side effect: `service_specs` is also used by the plan phase (`wp8_live.py:734`, `include_editor=False`), so SAM would start there too. It loads no weights while idle (`unload_when_idle`), so the cost is one extra process and one more `_service_bound` slot. If the PM wants SAM only at execute, that needs a small per-phase code change in `service_specs` or the route schema. Not proposed as the first step.
2. **Optional hardening (separate task, not a gate).** In `support_assembly.py:525-530`, keep the one-code mapping but carry the client error `code` as a non-secret reason suffix or log field (for example `transport_failed`), so that a missing service is distinguishable from an inference failure. Changing the reason string needs a test update. Only the `code` string may be exposed, never the message or URL.
3. **Precondition check (optional).** Have `run-phase execute` refuse before the first job when the route's `segmentation.base_url` is loopback and no owned `sam3-serve` is in `owned_services`.

Sibling sweep (what this affects):
- **Rows:** every SAM-backed row fails identically on every route. In the SDXL fork drafts the SAM rows are C04 (`child`), vi-mug (`cup`), tags-mug (`handle`) and xml-umbrella (`umbrella`). C06 (global, no region) is unaffected, which matches the observed C06 pass then vi-mug fail. Other cases with `existing` regions in the suite hit the same path. FLUX.2 and Qwen-Image routes have the same four diagnostic and C04 rows and the same missing owned service.
- **Profiles:** `wp8-sdxl.local.yaml` and the other derived route profiles all carry the same `segmentation` block (port 8090), so no per-profile segmentation change is needed. `wp8_derive_route_profiles.py` needs no change.
- **Other callers:** `gemini_correction_route.py:273/376` uses the same client factory, so any harness that composes it must also own a SAM service. The plan phase passed without a `sam3-serve` child (its logs show only `correction-serve`); I did not trace whether it calls SAM at all.
- **Phase B** already fixed this by hand ("Start SAM, the selected editor and correction").

## Configuration impact

None to runtime schema or code in this diagnosis. For the proposed fix: `routes[].owned_services` in `configs/evaluation/wp8.local.yaml` (ignored) and `wp8.example.yaml` (tracked), schema `OwnedServiceSettings` / `RouteSettings` in `src/image_correction/wp8_contracts.py`. The SAM port, device, dtype, lease and lifecycle stay in the existing `segmentation` section of each profile (unchanged). A test should load the example with the new entry and assert that `sam3-serve` precedes the last `correction-serve` (`test_wp8_contracts` and the example-load test). Literal class of `8090` readiness origin: configurable (must equal `segmentation.service.port`; a cross-check test is advisable).

## Not run

- Full execute rerun of the vi-mug row (outside scope, needs the config fix first).
- FLUX.2 and Qwen-Image route repro (same code path; not run).
- Any pytest. No source changed.
- Reading the redacted child logs further (nothing left to read).

## Handoff

**Current status:** BLOCKED on a PM-assigned config fix; root cause proven, diagnosis complete.

**What was already done:**
- The mapping, client and route composition were traced.
- The failure was reproduced with the real `Sam3ExternalClient` and the WP8 route profile (`ConnectionRefusedError` WinError 10061, `transport_failed`).
- SAM was shown to work on the same profile and source, alone and with `sdxl-editor` up (1 candidate, score 0.953).
- Everything started was stopped, and VRAM and ports are back to baseline.

**What the next agent must do:**
- Add the `sam3-serve` owned service to the WP8 route settings (wp8.example.yaml, local profile) as above, with a test that the example validates and orders it before `correction-serve`.
- Confirm the plan phase still passes with it, then rerun the execute phase.
- Optionally add the `code`-carrying reason or the precondition check as a separate small task.

**What must not be repeated:**
- Do not re-diagnose SAM weights, dtype, device, VRAM or the SAM profile settings; they are correct and the model works.
- Do not look for a sam3 log in the execute logs; there is none because the service was never started.
- Do not run another live SAM reproduction. The evidence above is current for the unchanged code at `e5937a5`.

**Lessons learned (for `tasks/LESSONS_LEARNED.md`):**
- Symptom: `sam_execution_failed` with redacted logs.
- Root cause: an owned-services list that omits a downstream the correction service calls over HTTP.
- Prevention: when a service is an HTTP client of another, the harness's owned-services list or readiness check must include it, and a generic failure code should carry the client error code.

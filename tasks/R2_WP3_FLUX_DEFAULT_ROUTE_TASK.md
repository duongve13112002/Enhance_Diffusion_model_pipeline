# R2 WP3 FLUX.2 Klein as a normal, default editor route

## Task brief

- **Task name:** R2-WP3-FLUX-DEFAULT-ROUTE.
- **Responsible role:** AI Engineer (delegated implementer), PM live E2E and review, independent QA afterwards.
- **Task difficulty and assigned model:** Hard. Host Claude Code, Claude Opus 5.5 through the general-purpose agent with `model: opus` (planned definition `opus-implementer-high`; not loaded in this PM session, R2 decision 17).
- **Reasoning effort and reason:** planned `high`: removing the license gate must not remove evidence, capability, key-coverage or process-ownership checks. Constraint: per-agent effort cannot be set in this session.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (read `.claude/skills/<name>/SKILL.md` first).
- **Objective:** turn the private-evaluation FLUX.2 Klein route into a normal managed `project_editor_v1` route that production composition can select when its evidence is current, and make it the first route in development profiles (R2 WP3, user decisions 2 and 6).
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:** FLUX.2 Klein 4B (Apache-2.0; Q4_K_M transformer, Qwen3-4B Q5_K_M text encoder) is downloaded and ran through WeeLLM behind private-evaluation gates. `EditorServiceSelectionSettings.validate_route` in `config.py` requires `private_evaluation_enabled`, `private_license_ambiguity_acknowledged`, `evaluation_only: true`, `production_eligible: false`, loopback only and `http_qualification` for `backend: flux2_klein_native_mask`; `private_flux_evaluation.py` (line ~88) checks the same flags. WP1 moved WeeLLM/Diffusers to new pins (see `tasks/R2_WP1_DEPENDENCY_MIGRATION_TASK.md`), so every earlier FLUX report is stale. N018 records reference limits (vLLM-Omni documents four references; local WeeLLM unqualified).
- **Scope and affected files:** `config.py` (FLUX route validation), `private_flux_evaluation.py`, `flux2_editor.py`, `flux2_private_http.py`, `flux2_artifacts.py`, `flux2_smoke.py`, `flux2_service_concurrency_smoke.py`, `flux2_reference_smoke.py`, `editor_service.py`, `managed_service_server.py`, `correction_production.py`, `cli.py` if `editor-serve` needs it, every profile with a FLUX route (`configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-*.example.yaml`, ignored `configs/evaluation/*.local.yaml`), `docs/editors.md`, `configs/README.md`, N027, tests.
- **Expected output:** FLUX route valid with `evaluation_only`/`production_eligible` as profile decisions; license-ambiguity flag removed from code and profiles with the user decision cited; adapter working on the new WeeLLM API with native `mask_image`/`strength` calls (bypassing WeeLLM kwargs filtering as before); ordered references qualified through the same service up to the count actually exercised; fresh FLUX capability, service-concurrency and HTTP qualification evidence; `configs/dev.yaml` and local evaluation profiles list the FLUX route first in `ordered_service_ids`, SDXL second.
- **Acceptance criteria:** `editor-serve --service-id <flux route id> --config configs/dev.yaml` starts without private flags and stops cleanly; the three FLUX qualifications pass on this machine with GPU back at baseline; production composition selects FLUX when evidence is current and rejects stale evidence (tests); full Windows suite with `--cov-fail-under=85` plus static gates pass. The PM then runs the durable C06 and tags-mug E2E with FLUX (not part of your task).
- **WP1 finding that changes this brief:** WeeLLM `df785ea5` maps the FLUX timestep tensors directly to `time_guidance_embed`. The old `time_in` alias bridge in `flux2_editor.py` now finds nothing to map and fails closed with `unsupported_runtime` (see [N031](../docs/note/N031-r2-editor-runtime-pins.md) and the WP1 task report). Re-derive the key mapping from the pinned WeeLLM source. Remove or replace the bridge only with a proof that every transformer tensor still maps to exactly one expected name and shape. Record the change in the audit.
- **Constraints and security cautions:** full transformer key coverage (verify it against the new WeeLLM mapping; do not keep the obsolete `time_in` bridge blindly), component closure and hash-bound evidence checks; keep the atomic Windows Job launch helper; no model download (FLUX is already local; stop and report if anything is missing); no cloud call; one heavy model at a time.
- **What must not be repeated:** reusing pre-WP1 FLUX reports; advertising a reference count that was not exercised; widening the route to remote endpoints without the external protocol.

### Configuration impact

- Remove `private_license_ambiguity_acknowledged` (code and every profile); record the user decision (WeeLLM accepted as MIT, 2026-09-24) in the audit.
- `production_eligible`, `evaluation_only`, `private_evaluation_enabled`, `private_reference_evaluation_enabled`, `http_qualification`, `private_http_evidence_path/sha256`: decide which remain meaningful for a normal FLUX route, keep them explicit in every FLUX profile (no hidden defaults for material behavior), and test a non-default value or failure for each retained field.
- Reference limits for FLUX (hard/soft or equivalent existing fields): bounded by exercised evidence.
- `correction.candidate…ordered_service_ids` in development and local evaluation profiles: FLUX first, SDXL second.
- Evidence bindings: FLUX `capability_evidence_*`, `concurrency_evidence_*`, HTTP evidence in each FLUX profile.
- WeeLLM runtime settings (`weellm_revision`, `weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `weellm_ram_budget_gb`, `weellm_prefetch`, `weellm_cache_to_ram`) stay explicit in every FLUX profile.

#### Implementer completion of the Configuration impact (2026-09-25, before runtime edits)

Schema source of truth: `src/image_correction/config.py` (`EditorServiceSelectionSettings`, `LocalEditorSettings`, `RuntimeSettings`). Profiles: `configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, ignored `configs/evaluation/r1-claude-greedy.local.yaml`, `r1-qwen-5120-c06.local.yaml`, `r1-qwen-official-vl-c06.local.yaml`. `configs/linux-h200.yaml` and the other SDXL-only examples are unaffected (no FLUX route).

| Setting | Decision | Validation and failure test to add |
|---|---|---|
| `editor.services.<id>.private_license_ambiguity_acknowledged` | Removed from code and every profile (user decision 2, WeeLLM accepted as MIT on 2026-09-24). The installed WeeLLM metadata must still declare MIT (`License: MIT` or the MIT classifier); any other declaration fails closed. | Unknown field rejected (`extra="forbid"`); metadata-license failure test in `test_flux2_editor.py`. |
| `...private_evaluation_enabled` | Removed: it only existed to opt into the license-gated evaluation path; admission now depends on evidence plus the two explicit eligibility flags. | Unknown field rejected. |
| `...production_eligible`, `...evaluation_only` | Retained as explicit FLUX profile decisions (either combination except both true). Development and local evaluation profiles: `production_eligible: true`, `evaluation_only: false`, mirroring SDXL (PM/user to confirm, see handoff). Reference example stays evaluation-only. | FLUX route must declare both; production-eligible FLUX route test; both-true rejection test. |
| `...private_reference_evaluation_enabled` → `...reference_evaluation_enabled` | Renamed to match the bound `LocalEditorSettings.reference_evaluation_enabled`; must be declared on every FLUX route and equal the local value. Correction routing of a reference-enabled FLUX route stays refused (open reference-rights gate in `docs/editors.md`). | Mismatch and missing-declaration failure tests. |
| `...private_http_evidence_path/sha256` → `...http_evidence_path/sha256` | Renamed; declared explicitly on every FLUX route (may be `null` until a live run). Required and current for correction composition; required for `editor-serve` only when references are enabled. | Missing-evidence composition failure, stale-hash failure, reference-serve failure tests. |
| `...http_qualification` | Retained, required for FLUX. | Existing tests plus renamed-field tests. |
| `LocalEditorSettings.model_package_support_status` | `implemented_private_evaluation` → `implemented`. | Old value rejected test. |
| `LocalEditorSettings.reference_evaluation_enabled/hard/soft/overflow/max_total_reference_pixels` | Names kept (brief: existing fields). Hard limit remains ≤ 3; the HTTP qualification must exercise exactly `reference_hard_limit` ordered references through the service; the report binds that count. | Exercised-count mismatch failure test. |
| `correction.candidate_policy.ordered_service_ids` | FLUX first, SDXL second in `dev.yaml`, the three local evaluation profiles and the two FLUX examples that hold both routes. | Profile-load test asserting order. |
| FLUX evidence bindings (`capability_evidence_*`, `concurrency_evidence_*`, `http_evidence_*`) | Rebound to fresh WP3 reports in every FLUX profile that the live runs cover; others hold `null` HTTP evidence and explicit placeholder capability evidence where a managed-local profile needs one. | Existing stale-evidence tests, new composition tests. |
| WeeLLM settings | Unchanged values, explicit in every FLUX profile. | Existing tests. |
| Artifact-bound identities | Provider `weellm_diffusers`; runtime label `FLUX2_RUNTIME_REVISION`; evidence types `gpu_live`/`http_gpu_live`; tensor contract ID bumped to a v2 that names the WeeLLM `Flux2KeyMap` mapping; `QualificationStatus.EVIDENCE_BOUND`; load-time key/shape coverage bound to 169 tensors. | Schema literal tests, coverage verifier tests. |
| CLI | `flux2-private-qualification` → `flux2-live-qualification`, `flux2-private-http-qualification` → `flux2-http-qualification`, `--confirm-private-evaluation --acknowledge-license-ambiguity` → `--confirm-live`. | CLI tests for missing confirmation. |

Plan and ordering: (1) replace the alias bridge with an exact coverage verifier and run a diagnostic live base qualification early to de-risk WeeLLM `df785ea5` on the GPU; (2) config, adapter, evidence-label and service/composition changes; (3) HTTP reference case; (4) profiles; (5) tests and static gates; (6) final live qualifications last, because every report hashes the implementation; (7) rebind evidence, `editor-serve` start/stop check, full suite, docs. Internal module, class and function names that still contain `private` (for example `flux2_private_http.py`) are kept to limit churn and are recorded as naming debt.

## Completion report

Implementer: Claude Opus 5.5 through the general-purpose agent. This session could not load the planned `opus-implementer-high` definition or set the effort. Date 2026-09-25, Windows 11, RTX 5070 Laptop 8 GB, driver 616.92. Nothing was committed or pushed.

- **Work completed:**
  - FLUX.2 Klein is a normal managed loopback `project_editor_v1` route with provider `weellm_diffusers` and runtime `weellm-0.1.0-df785ea5ed87-diffusers-0.41.0.dev0-e0118ade2f60`.
  - The license-ambiguity and private-evaluation selectors and CLI flags are removed (user decision 2, 2026-09-24). The loader still requires MIT in the installed WeeLLM metadata.
  - `production_eligible`/`evaluation_only` are explicit profile decisions.
  - The obsolete `time_in` bridge is replaced by an exact key-coverage proof; the tensor contract ID is now `...-transformer-169-bfl-weellm-flux2keymap-v2`.
  - Native `mask_image`/`strength` calls are unchanged.
  - The HTTP qualification exercises exactly `reference_hard_limit` ordered references through the same served endpoint on a reference route.
  - Fresh base, service and HTTP evidence is bound in every FLUX profile.
  - `dev.yaml` and the three ignored local evaluation profiles order `[flux2-klein, sdxl]`.
  - Docs updated: `docs/editors.md`, `configs/README.md`, `scripts/README.md`, N027, N031, the note index, `implementation-notes.md`, `tasks/STATUS.md` and `tasks/LESSONS_LEARNED.md`.
- **Result and evidence:** all runs below are under ignored `runs/`, and all passed with the GPU at 0 MiB before and after.

  | Evidence | Path | SHA-256 | Measurements |
  |---|---|---|---|
  | Key-map exact cover (CPU, header only) | `runs/r2-wp3-keymap/keymap-probe.json`, `verifier-probe.json` | `39abe973…cb0e6`, `49b23518…fe3b` | 149 GGUF tensors → 169 targets, no gaps; negative control → `unsupported_runtime` |
  | Base `gpu_live` | `runs/r2-wp3-flux-base/flux2-qualification.json` | `d4d9df778b5d6d2aa7fa87a8463dba14a4f005635939ae7b0f5fcf2e6bfcd82f` | 159 s wall; full/partial/empty 21.0/19.5/19.3 s; two-item batch 12.1 s per image; peak 4,718 MiB; child RSS 2,950,029,312 B |
  | Service `gpu_live` (zero-reference profiles) | `runs/r2-wp3-flux-service/flux2-service-concurrency.json` | `e1aaf4caea1f81e6a84be70548202fed793faf4f14987d4079bce7d7b8c99eb5` | 51 s wall; one coalesced two-request batch 33.9 s including load |
  | Service `gpu_live` (reference profile) | `runs/r2-wp3-flux-service-reference/flux2-service-concurrency.json` | `b5747b1289d08ef2cbf53c6309e41a07a7e7dfecbc15529c4726758fe4f52dcd` | 50 s wall |
  | HTTP dev (production-eligible) | `runs/r2-wp3-flux-http-dev/flux2-http-qualification.json` | `31786c6aae5908634278c4fcd356ed46fe420a6b23e1754fda7231f987e142d5` | 74 s wall; callers 33.1 s for one two-item batch (~16.5 s per image with load); peak 4,170 MiB; RSS 3.01 GB |
  | HTTP eval (FLUX example, C06) | `runs/r2-wp3-flux-http-eval/flux2-http-qualification.json` | `c5c17c3c13e8bf46802ab8f923573c61c0d566b20c1bb05ffc41f9b4e839a45f` | 73 s wall; batch 32.9 s; peak 4,170 MiB |
  | HTTP reference (3 references) | `runs/r2-wp3-flux-http-reference/flux2-http-qualification.json` | `e2c1859a5e7acee2a1382f060ff08ce584bcc3d0434caa500a6ce0882d0ca026` | 108 s wall; batch 33.1 s; reference request 34.2 s; peak 4,342 MiB |
  | `editor-serve` start/stop | `runs/r2-wp3-flux-serve-check/serve-check.json` | — | ready 18.6 s; capability `flux2-native-mask-7763abc2…` binds the base/service hashes; CTRL_BREAK → uvicorn "Application shutdown complete", launcher exit 3 (CRT SIGBREAK default after uvicorn re-raises); no process left |
  | SDXL service re-qualification (see problems) | `runs/r2-wp3-sdxl-service-requal/sdxl-editor-service-concurrency.json` | `bcf490dce8d686a62bb0788c652103910868086bb70fc6dd224ceb8fbeca46e9` | 123 s wall |

  - Production composition was checked on CPU (`_load_route_capabilities` for every ordered route of all nine changed profiles). `dev.yaml` resolves `flux2-klein` then `sdxl`. The reference example refuses its FLUX route by design.
  - Doctor is `ok` on all nine changed profiles.
  - Final full suite: 2,750 passed, 17 skipped (platform skips), 85.40% branch coverage. `runs/` had 102 entries before and after the suite (90 baseline plus 12 WP3 directories), so there was no leak.
  - Static gates are clean: `ruff check src tests scripts`, `ruff format --check src tests scripts`, `flake8 src tests`, strict `mypy`, `compileall -q src tests`, `pip check` and `cmp CLAUDE.md AGENTS.md`.
  - None of the three known timing flakes failed.
- **Important changes and reasons:**
  - The key-coverage verifier reads pinned `GGUFSeeker` metadata plus a header-only GGUF read. Coverage is proven before any tensor data is read, and silent duplicate-target overwrites are caught.
  - The HTTP report is schema `0.2`. It binds route eligibility flags and the exercised reference count, and it retains the ordered reference case.
  - The reference request is sent after the batch because a worker admits only one reference-bearing caller at a time. The references are distinct test-owned derivations of the qualification source.
  - `editor-serve` needs current HTTP evidence only for a reference-enabled route; the qualification's own owned child is exempt.
  - Correction routing refuses reference-enabled FLUX routes (open reference-rights gate).
  - The HTTP runner polls within the existing teardown bound for scheduler idle and records its own fixed failure reason.
- **Problems, risks and remaining work:**
  - The first dev HTTP attempt failed after both callers completed; its record lacked a reason (`runs/r2-wp3-flux-http-dev-failed-1/`). A same-code retry passed and is kept as `-superseded-2/`. Code inspection found an idle-teardown race: futures resolve before the scheduler counts completion and retires its worker. The fix was followed by passing runs, but the original failure cause is inferred, not observed.
  - Changing `editor_service.py` staled the WP2 SDXL service report, which hashes shared service files. SDXL service concurrency was re-qualified live and rebound in eight profiles; SDXL base evidence was unaffected.
  - `configs/linux-h200.yaml` SDXL service evidence is stale for the same reason (`not_run`, needs H200).
  - FLUX preservation and reference-conditioning quality are unmeasured.
  - Linux FLUX live qualification is unsupported by design.
  - PM/user decisions pending:
    - FLUX `production_eligible: true` in dev and local evaluation profiles.
    - `execution.max_edit_rounds` 1 → 2 (required by the existing budget rule for two routes).
    - Naming debt in `flux2_private_http.py`, `private_flux_evaluation.py` and the `r1-private-flux-evaluation.example.yaml` file name.
  - Evidence is host- and implementation-bound. Any further change to a hashed file, including `config.py` and `cli.py` for the HTTP report, requires re-running the qualifications.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| License-ambiguity selector removed | `editor.services.<id>.private_license_ambiguity_acknowledged` (deleted) | `extra="forbid"` rejects it | removed from all FLUX profiles | `test_private_flux_evaluation.py::test_flux_route_is_a_normal_loopback_route_with_explicit_controls` | — |
| Accepted WeeLLM license | installed distribution metadata (not a setting) | `License: MIT` or OSI MIT classifier, else `unsupported_runtime` | — | `test_flux2_editor.py::test_weellm_provenance_rejects_any_other_declared_license`, `..._accepts_the_mit_metadata_without_a_license_file` | Safety invariant (user decision 2) |
| Private-evaluation selector removed | `editor.services.<id>.private_evaluation_enabled` (deleted) | `extra="forbid"` | removed | same route test (retired fields) | — |
| FLUX production eligibility | `editor.services.flux2-klein.production_eligible` | explicit declaration; both-true rejected; report binds value | dev/local eval `true`; examples `false` | route test (true/false override, both-true rejection); `test_dev_profile_flux_route_is_production_eligible_and_reference_free`; `test_flux2_private_http.py::test_report_binds_reference_count_to_the_retained_case_and_route` | — |
| FLUX evaluation-only | `editor.services.flux2-klein.evaluation_only` | as above; eval-only stays out of automatic acceptance | dev `false`; examples `true` | `test_evaluation_only_flux_route_stays_out_of_automatic_acceptance` | — |
| Route reference enablement | `editor.services.flux2-klein.reference_evaluation_enabled` | explicit; equals local value; correction refuses `true`; serve needs HTTP evidence | reference example `true`, others `false` | `test_flux_route_reference_setting_must_match_its_local_binding`, `test_reference_enabled_flux_route_is_refused_for_correction_routing`, `test_reference_route_serve_requires_current_http_evidence_except_owned_child` | — |
| HTTP evidence pair | `editor.services.flux2-klein.http_evidence_path/_sha256` | explicit; paired; hex digest; below output root; current for composition | bound in all 7 FLUX profiles | route test (pairing, hash); `test_config_pair_topology_and_non_default_qualification_overrides`; `test_production_composition_selects_flux_first_only_with_current_evidence` (stale rejected); `test_cpu_or_foreign_http_evidence_cannot_open_correction_gate` | — |
| HTTP qualification bounds and output | `editor.services.flux2-klein.http_qualification.*` | required for FLUX; output below `output_root` | `./runs/r2-wp3-flux-http-{dev,eval,reference}` | pair test overrides 12.5 s / 50 ms / 9.5 s and a new output directory; alternate output root rejected | — |
| Idle settle after callers | reuses `http_qualification.teardown_timeout_seconds` and `readiness_poll_milliseconds` | bounded poll; strict checks after | same | `test_settled_service_info_waits_for_bounded_idle_teardown` (10 s/0.25 s settles; 1 s/0.5 s times out) | — |
| Package support status | `editor.local_services.<id>.model_package_support_status` | `Literal["implemented"]` | FLUX profiles | `test_config.py::test_flux_support_status_rejects_the_retired_private_evaluation_value` | — |
| Reference hard limit and exercised count | `editor.local_services.flux2-klein.reference_hard_limit` (+ soft, overflow, pixels) | ≤ 3; enabled ⇔ ≥ 1; HTTP count must equal it | reference example 3/1/warning/3,145,728; others 0 | `test_flux_config_binds_reference_enablement_to_a_positive_hard_limit`; `test_reference_request_carries_exact_ordered_hard_limit` (2 and 3; 0 and 4 rejected); `test_reference_route_rejects_evidence_without_its_exercised_references` | — |
| Candidate route order | `correction.candidate_policy.ordered_service_ids` | known, enabled, verified routes | dev/local eval `[flux2-klein, sdxl]`; C06 `[flux2-klein, sdxl, gemini-c06]`; reference `[flux2-klein, sdxl]` | `test_development_and_evaluation_profiles_order_flux_before_sdxl`; `test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values`; `test_gemini_correction_route.py::test_three_route_profile_is_explicit_and_does_not_load_evidence_or_secret` | — |
| Edit-round budget | `execution.max_edit_rounds` | ≥ number of ordered routes | dev/local eval 1 → 2 | `test_config_r1_edges.py::test_edit_round_budget_must_cover_every_explicit_editor_candidate` (1 rejected) | — |
| FLUX technical verification | `correction.technical_verification.flux2-klein` | required for every ordered route | dev/local eval (same values as SDXL) | same test (deleting the entry is rejected) | — |
| Named FLUX local settings | `editor.local_services.flux2-klein` (port 8101, `flux2-klein-editor`, WeeLLM 6/1/16 GiB, prefetch off) | full explicit `LocalEditorSettings` | dev and local eval (identical to the example; verified by a scratch comparison) | `test_sprint4_cli.py::test_flux2_live_qualification_binds_named_route_and_forwards_prompt`; `test_direct_named_route_validates_selected_flux_without_rebinding_evidence_paths` | — |
| FLUX base/service evidence | `editor.local_services.flux2-klein.service.capability_evidence_*`, `concurrency_evidence_*` | hash-bound; current implementation/config | WP3 reports; reference profile has its own service report | `test_flux_loader_rejects_stale_or_changed_evidence`, `test_flux2_service_concurrency_smoke.py::test_flux_service_helpers_reject_stale_or_non_fresh_evidence` | — |
| SDXL service evidence rebinding | `editor.local_services.sdxl.service.concurrency_evidence_*` | existing SDXL staleness check | 8 profiles → `runs/r2-wp3-sdxl-service-requal/` | `test_editor_smoke.py::test_stale_partial_or_changed_evidence_never_mints_capabilities` | — |
| CLI route selection and confirmation | `flux2-live-qualification`/`flux2-service-qualification --route-id`, `--confirm-live` | route must be a managed FLUX route | `scripts/README.md` | `test_flux2_live_qualification_requires_explicit_live_confirmation`; `test_flux2_live_qualification_binds_named_route_and_forwards_prompt` (`sdxl` rejected) | — |
| Provider identity | `FLUX2_PROVIDER_ID = "weellm_diffusers"`; `MANAGED_ONLY_EDITOR_PROVIDER_IDS` | external routes reject both managed identities | — | `test_external_route_cannot_claim_the_managed_flux_provider`, `test_r1_local_routes.py::test_external_profile_requires_explicit_runtime_identity` | Protocol-bound identity / security invariant |
| Tensor contract | `FLUX2_TRANSFORMER_TENSOR_COUNT = 169`, contract ID `...flux2keymap-v2`, `_FLUX2_KLEIN_GGUF_KEYMAP = "Flux2KeyMap"` | exact cover before compute | — | `test_flux2_gguf_coverage_*`, `test_gguf_tensor_names_reads_a_real_header`, `test_tensor_contract_identity_and_count_mismatch_reject` | Artifact-bound (pinned WeeLLM `df785ea5` and GGUF) |
| Reference derivations | `_REFERENCE_TRANSPOSES` (mirror, flip, rotate), `REFERENCE_REQUEST_ID` | count 1..3; distinct digests required | — | `test_reference_request_carries_exact_ordered_hard_limit` (uniform source rejected) | Protocol-bound qualification input, bounded by the schema hard limit 3 |
| Failure-reason bound | `error_reason` limited to 160 characters of module-owned `FluxHttpError` text | other exception text excluded | — | `test_injected_http_runner_failure_reaps_child_without_live_report` (`scheduler` and `sampler_failure` cases) | Bounded protocol limit |
| Report schema and names | HTTP `schema_version "0.2"`, `http_gpu_live`, `flux2-*.json` names | literal validation | — | `test_report_requires_two_overlapping_callers_and_actual_batch` | Wire/schema constants |

No unclassified runtime literal remains in the changed path. No setting was left without an override or failure test. Note: the Configuration-impact table above predicted `null` HTTP evidence in some profiles. After the live runs, all seven FLUX profiles bind HTTP evidence.

### PM decisions and independent QA (agent review under user delegation, 2026-09-25)

- **PM decisions on the implementer's open items:**
  - FLUX `production_eligible: true` / `evaluation_only: false` in `configs/dev.yaml` and the local evaluation profiles: accepted. This follows the user's decision that FLUX is the normal default route, selected only while its evidence is current.
  - `max_edit_rounds` 2: accepted. The budget rule requires it for two ordered routes.
  - Renaming the remaining `private` file names (`flux2_private_http.py`, `private_flux_evaluation.py`, `configs/r1-private-flux-evaluation.example.yaml`) is deferred to WP6 to avoid churn here.
- **QA:** Claude Opus 5.5, a general-purpose agent separate from the implementer (planned `opus-qa-high`). Verdict: approve with fixes.
  - The reviewer confirmed that removing the gates kept the checks for evidence, capability and provider/runtime pins, loopback, Windows Job ownership and reference refusal.
  - All 37 evidence bindings in the 9 changed profiles match the files on disk.
  - 705 targeted tests passed.
  - The idle-wait fix is bounded and does not hide a service bug.
- **Blocker, fixed by the PM:**
  - **Problem:** `correction_pipeline._editor_result_problem` required a reference-input manifest from every completed editor result whose request carried references. Gemini and OpenAI Images results carry none, so a paid Gemini edit with approved references would have been marked failed.
  - **Fix:** the check now applies to providers that bind a manifest (`_REFERENCE_MANIFEST_PROVIDER_IDS = {FLUX2_PROVIDER_ID}`) and to any result that emits a manifest.
  - **Regression test:** `test_reference_manifest_is_required_only_from_manifest_binding_providers`. No qualification report hashes `correction_pipeline.py`, so no evidence changed.
- **Deferred to the next FLUX re-qualification (WP5)**, because these files are hashed by evidence:
  - (2a) make the key-map proof count each (raw, slice) pair, so that duplicated split indices or one raw tensor mapped twice fail;
  - (2b) wrap `IndexError`, `KeyError`, `struct.error` and `NotImplementedError` from a corrupt GGUF header as `unsupported_runtime`;
  - (3) reject a conflicting `License` field even when an MIT classifier is present;
  - (6) re-check that reference digests are distinct in `_validate_reference_case`.
- **Optional notes:**
  - (4) `service-info` exposes `server_pid`, `recent_batches` and reference concurrency on loopback. WP12 adds inbound authentication.
  - (5) the local `--serve-child` bypass of the HTTP-evidence gate needs shell access. WP12 may bind the child to its parent's Job.
  - (7) `configs/r1-private-flux-evaluation.example.yaml` lists a reference-enabled FLUX route that composition always refuses. Handle it in WP6.
- **PM gates after the fix (Windows):**
  - Ruff check and format, Flake8, strict mypy (121 files), compileall and rule sync are clean.
  - Full suite: 2,751 passed, 17 skipped, 85.40% coverage.
  - `runs/` had 102 entries before and after the suite.

## Handoff

- **Current status:** `REVIEWING`. Implementation, live qualification, evidence binding, docs and gates are done on Windows. PM review and independent QA are pending, and nothing is committed or pushed.
- **What was already done:**
  - Normal FLUX route with explicit eligibility flags.
  - License and private selectors removed, and the MIT metadata check kept.
  - Exact key-cover proof replaced the bridge.
  - Reference count bound to HTTP evidence.
  - Idle-race fix in the HTTP runner.
  - Fresh base, service and HTTP evidence (dev, eval, reference).
  - SDXL service evidence re-qualified after the shared-file change.
  - `editor-serve` start/stop proven.
  - Docs and records updated.
- **What the next agent must do:**
  - PM/user confirm FLUX `production_eligible: true` in dev and local evaluation profiles, and `max_edit_rounds: 2`.
  - PM durable E2E (C06, tags-mug) with FLUX, then WP5.
  - Independent QA of the coverage verifier, the HTTP reference case and the serve gate.
  - Decide on renaming the `private` module names.
  - Re-qualify `configs/linux-h200.yaml` SDXL service evidence on the H200.
- **What must not be repeated:**
  - Do not reuse pre-WP3 FLUX reports or the WP2 SDXL service report; both are stale.
  - Do not edit any hashed implementation file (FLUX adapter, service, `config.py`, `cli.py`, HTTP runner) without re-running the affected qualifications.
  - Do not advertise more references than the HTTP report exercised.
  - Do not route reference-enabled FLUX into correction before the reference-rights gate closes.
  - Do not widen FLUX to remote endpoints (WP12).
  - Do not run `ruff format .`.

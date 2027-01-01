> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-H200-PROFILE (CPU part), attempt 1

Agent `sonnet-h200-base` (Claude Sonnet 5.5, effort high). Worktree `r3-h200-base`, branch `r3-h200-base-20261011`, base `e5417055`. Requirements: R-030, R-111, R-132, R-134, R-167, R-169, R-180. State: READY FOR REVIEW (CPU part done; no H200 live qualification, no git writes).

## Configuration impact

`configs/linux-h200.yaml` (routes, services, reference limits) and `EditorSettings` validation. Rows below.

## Research evidence

| # | Question | Source / version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|---|
| Q1 | How is "unqualified" expressed without new schema? | `config.py` (`production_qualification`, `evaluation_only`, `production_eligible`, zero evidence digest), `configs/linux-h200.yaml` flux2-klein service, this worktree at `e5417055` | raw code read | Existing fields suffice: route `production_qualification: none`, service `evaluation_only: true` / `production_eligible: false`, zero digest fails composition closed, route absent from `correction.candidate_policy.ordered_service_ids`; generators use `request.mode: disabled`. Test `test_h200_routes_are_unqualified`. | source-verified |
| Q2 | Per-route reference cap | `auto_references.py:406` | raw | Effective cap is `min(policy.max_reference_images, route_max, total_reference_limit)`; raising the total to 10 does not advertise 10. | source-verified |
| Q3 | Klein 9B licence gate | `config.py` `OPENAI_IMAGES_RESTRICTED_LICENSES`, `OpenAIImagesEditorSettings.model_license_acknowledgement`; N081 (copy of N078) | raw + summary | `flux2-klein-9b` requires the exact string `flux-non-commercial-license`; 4B/Qwen require `None`. | source-verified, documented (Hub card, via N081) |
| Q4 | VLM family selection (R-169) | `vlm_selection.py`, `model_artifacts.py` `APPROVED_VLM_GGUF_IDENTITIES` | raw | Only registered GGUF/llama.cpp identities (qwen35-2b, qwen38-27b). Qwen3.5-27B BF16 under vLLM/SGLang is not expressible; registering it needs a Hub file-closure pin (network). | source-verified |
| Q5 | Model facts: Qwen-Image-2.1 licence `qwen-research` (non-commercial), up to 10 refs on the card, vLLM-Omni docs 4, SGLang cookbook 2; Klein 9B gated; Qwen3.5-27B Apache-2.0 BF16 55.6 GB | [N081](../docs/note/N081-h200-primary-sources.md) (verbatim copy of the unmerged N078, fetched 2026-10-09) | summary | Reused, not re-fetched (no network). Runtime caps are unconfirmed, so 10 is a declared target. | documented (not re-verified here) |
| Q6 | Multi-GPU validation | `ExecutionSettings` (`gpu_ids`/`gpu_count`/`max_gpu_workers`), managed-VLM check "managed Qwen devices must match execution GPU IDs" | raw + CPU experiment | Ids, count and workers must agree; managed VLM `server_gpu_devices` must match `execution.gpu_ids`. Verified by tests (ids (0,1), (0,1,2,3), (2,5), range(8)). | source-verified, experiment (CPU) |
| Q7 | Endpoint sharing | all tracked profiles loaded after the new validator | experiment | `dev.yaml` legitimately shares one endpoint between two routes of the same model identity, so the validator refuses only conflicting identities. | experiment |

## Design

- **Routes (R-134, R-167):** `qwen-image-2.1-images-edit` (SGLang contract from `configs/external-sglang-qwen-image-2-1.example.yaml`) and `flux2-klein-4b-images-edit` (vLLM-Omni contract from the 9B example, 4B variant) added to `editor.openai_images_routes` and `editor.services`; evaluation-only, `production_qualification: none`, zero digests, placeholder `*.example.invalid` HTTPS hosts, key file paths only (never opened). `correction.candidate_policy.ordered_service_ids` unchanged (`[sdxl-images-edit]`).
- **Klein 9B (R-167):** selected by two-field override (`model_variant: flux2-klein-9b` plus `model_license_acknowledgement: flux-non-commercial-license`); the committed profile never acknowledges on the operator's behalf. Managed 9B stays unsupported (no approved tokenizer manifest).
- **References (R-030, R-180):** `correction.references.total_reference_limit` 4 -> 10 and `generation_pipeline.retrieval.total_reference_limit` 9 -> 10. Route caps bind: Qwen declared 10 (unqualified), Klein 3 (vLLM-Omni takes 4 images including the source), SDXL 0.
- **Endpoint identity:** new `EditorSettings.validate_openai_images_route_endpoints_are_distinct`: two enabled Images Edit routes may share a normalized `(base_url, endpoint_route)` only with identical `(model, model_variant, provider_id, runtime_id, runtime_revision)`. Closes a copy-paste hazard where one model's requests reach another's server while each binding passes its own checks.
- **VLM (R-169):** qwen38-27b is selectable by configuration only (tested); an unregistered Qwen3.5-27B BF16 identity and a swapped hash are refused fail-closed.
- **GPUs (R-132):** no source change; `ExecutionSettings` already validates. H200 profile tests cover default one H200, multi-GPU overrides, mismatch refusals and a Hypothesis invariant.

## Configuration audit

| Item | Config path | Validation | Example / profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| Qwen route identity, runtime, prompt contract | `editor.openai_images_routes.qwen-image-2.1-images-edit.*` | `OpenAIImagesEditorSettings` plus new endpoint-identity validator | `configs/linux-h200.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml` | `test_two_h200_models_cannot_share_one_endpoint`, `test_same_runtime_cannot_serve_two_model_variants_on_one_endpoint` | artifact-bound (processor repo/revision/hashes, runtime revision); wire constants protocol-bound |
| Klein 4B route identity, tokenizer contract | `...flux2-klein-4b-images-edit.*` | same | `linux-h200.yaml`, 9B example | `test_klein_route_model_identity_must_match_its_service`, licence tests | artifact-bound |
| Placeholder hosts, key file paths | `...base_url`, `...service_api_key_file` | https and remote key required | `linux-h200.yaml` | `test_qwen_route_requires_the_remote_key_and_https` | configurable |
| Services unqualified | `editor.services.<route>.evaluation_only/production_eligible` | production eligibility without live qualification refused | `linux-h200.yaml` | `test_h200_routes_are_unqualified`, `test_production_eligibility_without_live_qualification_is_refused` | safety-bound |
| Reference totals | `correction.references.total_reference_limit`, `generation_pipeline.retrieval.total_reference_limit` | 1-64 range, per-keyword <= total | `linux-h200.yaml` | override 6 loads, 65 refused, per-keyword above total refused | configurable |
| Route reference caps | `...max_reference_images` (Qwen 10, Klein 3) | per-route cap enforced | `linux-h200.yaml` | reference-limit tests; mutant M9 | Qwen configurable (declared, unqualified); Klein protocol-bound |
| Klein 9B licence | `...model_license_acknowledgement` | exact-match gate | override recipe in `configs/README.md` | exact-string tests plus Hypothesis property | safety-bound |
| GPU topology | `execution.gpu_ids/gpu_count/max_gpu_workers`, `vision.server_gpu_devices` | must agree | `linux-h200.yaml` (one H200) | multi-GPU and mismatch tests, Hypothesis | configurable |
| VLM family | `vision.*` | registry membership and hash binding | `linux-h200.yaml` (qwen35-2b) | qwen38-27b selection; unregistered 27B BF16 and hash swap refused | artifact-bound |
| Timeouts, concurrency, byte limits on the new routes | `...request_timeout_seconds`, `max_concurrent_requests`, `max_*_bytes` | existing field validators | copied from the examples | not changed by this task | configurable; no defect found |

No retained literal in the changed path is classified `defect`.

## Tests and commands

All through `tools/agent-workflow/test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/h200/`.

- `tests/unit/test_h200_profile.py`: 30 tests (2 Hypothesis properties: GPU-topology invariant, exact-acknowledgement). Green.
- Regression over the 35 unit files that mention `linux-h200`: 6560 passed, 22 skipped, 3 failed:
  - `test_auto_reference_off_golden[configs/linux-h200.yaml]`: expected, the profile digest changed. Pin updated to `a7385a29...` (previous `676c0444...`); green.
  - `test_auto_reference_off_golden[configs/dev.yaml]`: pre-existing at `e5417055` (same hash `7374f49e...` vs pin `15de59d2...` on a pristine `git archive` copy). Not touched; PM item.
  - `test_r3_gen_enhance_deadline::...old_window...`: timing test, failed once under `-n 2`, passes alone; unrelated.
- A wider 84-file run (`EditorSettings` references) was started, showed isolated failures at 5% (the same files above), and was stopped by me; not completed (`not_run`).
- `ruff check`, `ruff format --check`, `flake8`, `mypy`: clean on `config.py`, `test_h200_profile.py`, `test_auto_reference_off_golden.py`.

## Mutants (copied allowlist tree `.tmp/h200/mut`, baseline green, 30 tests)

| # | Mutant | Result |
|---|---|---|
| M1 | validator: identity mismatch not refused | KILLED |
| M2 | validator: remote flag hard-coded False | KILLED |
| M3 | validator: model/variant dropped from identity | SURVIVED in the first pass (other identity fields differed in the test); added `test_same_runtime_cannot_serve_two_model_variants_on_one_endpoint`; KILLED on rerun |
| M4 | correction reference limit back to 4 | KILLED |
| M5 | generation retrieval limit back to 9 | KILLED |
| M6 | Qwen route claims live qualification | KILLED |
| M7 | Klein service production-eligible | KILLED |
| M8 | Klein route pre-acknowledges 9B licence | KILLED |
| M9 | Klein cap 3 -> 10 | KILLED |

A first mutant pass was invalid (copied tree lacked `tests/fixture_cleanup.py`, so everything "died" on import; baseline RED exposed it); fixed and rerun.

## not_run

- H200 live qualification of every new route (Qwen-Image-2.1 SGLang/vLLM-Omni, Klein 4B/9B), real reference caps, generation routes: no hardware or network. All routes stay unqualified.
- Multi-GPU live dispatch and VRAM behaviour: CPU configuration and validation only.
- Qwen3.5-27B BF16 VLM registration (R-169): needs a Hub file-closure pin; blocked, not invented. qwen38-27b GGUF is selectable.
- Qwen-Image-2.1 `qwen-research` non-commercial licence has no acknowledgement gate (user decision per N081); Klein 9B tokenizer manifest and managed 9B unsupported.
- Windows/Ubuntu CI; full unit suite (PM runs once at code freeze); the widened 84-file run.
- Evidence-hash check: no `runs/` in this worktree, so no evidence report cites the old `linux-h200.yaml` digest; the stale `MANIFEST.json` entry predates this task (dated 2026-09-19). No evidence-hashed file touched. Other branches or the main checkout's `runs/` that bind the old digest of `linux-h200.yaml` would be stale: PM to confirm.

## PM decisions pending user review

1. Committed profile does not pre-acknowledge the Klein 9B licence (operator override instead).
2. Note renumbered to N081 because N078 is taken here; the unmerged `r3-h200-profile` branch holds N078: PM check for a collision at integration.
3. `test_auto_reference_off_golden[dev.yaml]` fails on base: separate fix.
4. Qwen3.5-27B BF16 registration needs a network task.

## Handoff

- **Current status:** CPU part complete and self-reviewed; ready for single-pass review. Files: `configs/linux-h200.yaml`, `src/image_correction/config.py`, `tests/unit/test_h200_profile.py` (new), `tests/unit/test_auto_reference_off_golden.py` (pin), `configs/README.md`, `docs/note/N081-h200-primary-sources.md` (new), `docs/note/README.md`, this file. Docs `docs/editors.md` and `implementation-notes.md`/`tasks/LESSONS_LEARNED.md` are left for acceptance (docs once).
- **What was already done:** routes and services, reference limits, endpoint-identity validator, 30 tests, golden pin, 9 mutants (all killed), lint/mypy clean, `.tmp/h200` removed.
- **What the next agent must do:** review the delta; at integration update `docs/editors.md`, `implementation-notes.md`, lessons (mutant-tree rule: copy every test support module and check baseline green first); run H200 live qualification later and only then change `production_qualification`, digests and `ordered_service_ids`; handle pending decisions above.
- **What must not be repeated:** do not re-research the Qwen/Klein/27B sources (N081); do not widen the endpoint validator beyond identity conflicts (dev.yaml shares endpoints legitimately); do not run the full suite in the worktree; do not register Qwen3.5-27B BF16 without a pinned file closure.

# Attempt 2 (`sonnet-h200b2`, Claude Sonnet 5.5, effort high)

Requirements: R-030, R-111, R-132, R-134, R-167, R-169. State: READY FOR DELTA REVIEW (CPU part; no git writes). Attempt-1 text above is history; where it disagrees (Qwen route in Design, audit and Q1; "zero digest fails composition closed"; Qwen cap 10; Klein service GPUs `[0,1]`), this section wins.

## Configuration impact

`configs/linux-h200.yaml` (Qwen edit route and service removed, Klein service GPU list, Qwen generator reference cap), new validators in `src/image_correction/config.py`, tests, `configs/README.md`.

## Research evidence

| Source / version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| [N081](../docs/note/N081-h200-primary-sources.md) (fetched 2026-10-09, reused, no network) | summary | Reference caps: Qwen-Image-2.1 card 10, vLLM-Omni models page "up to 4 condition images", SGLang cookbook 2; Klein on vLLM-Omni takes 4 images including the source (route cap 3). SGLang's `_get_max_edit_input_images` value is not shown, so the smallest documented SGLang value is 2. | documented (not re-verified here) |
| `qwen_prompt_contract.py` `require_supported_qwen_prompt_mapping`, `config.py` generator prompt-budget check (R-245) | raw code read | Only the WeeLLM pinned pair and `sglang-diffusion` `sglang:0.5.21` have a Qwen edit prompt mapping; a `vllm_omni` Qwen generator cannot be enabled (`generator_prompt_budget_unsupported`). | source-verified |
| `docs/gpu-execution.md`, all tracked profiles (CPU scan) | raw + experiment | `service_profile: null` profiles are one host sharing its GPUs; standalone service profiles are independent hosts. No tracked single-host profile selects sections outside `execution.gpu_ids`. | source-verified, experiment |
| `urllib.parse.urlsplit` / `ipaddress` behaviour | experiment (CPU) | `urlsplit().hostname` already lower-cases (so a `casefold` mutant is equivalent); IPv4-mapped IPv6 loopback needs `ipv4_mapped`. | experiment |

## Findings

| # | Sev | Verdict | Evidence |
|---|---|---|---|
| 1 | P1 | **Rejected as specified; route removed** | The PM-specified `vllm_omni` Qwen edit route cannot load (no vLLM-Omni Qwen prompt mapping) and the same-service Qwen generator cannot be enabled (R-245); N081 confirms no vLLM-Omni tag serving Qwen-Image-2.1. Choosing a runtime is a user decision, so the profile declares no Qwen edit route (`test_profile_loads_and_declares_only_the_klein_h200_image_route`, `test_qwen_vllm_omni_generator_cannot_be_enabled_so_no_qwen_edit_route_is_declared`). The expressible shape stays `configs/external-sglang-qwen-image-2-1.example.yaml`. Logged as PM decision pending user review. |
| 2 | P1/P2 | Fixed by removal and sibling | The route's cap 10 is gone with the route. Sibling: Qwen generator `reference_generation.max_reference_images` 10 -> 4 (vLLM-Omni documented value, N081). Profile total stays 10; Klein cap 3. If a Qwen edit route is added later: 4 for vLLM-Omni, 2 (smallest documented) for SGLang. |
| 3 | P2 | Fixed | Same host: single-host profiles share GPUs, so `RuntimeSettings.validate_managed_gpu_sections_fit_the_host` requires segmentation, `editor.local`, `editor.local_services` and managed `knowledge.embedding` GPU ids to be a subset of `execution.gpu_ids`; standalone service profiles are exempt. Profile `flux2-klein` service is `[0]`, count 1, workers 1, domain `gpu-0-flux2` (was `[0,1]`, which silently exceeded the one-GPU host). No GPU count is assumed. Tests below. |
| 4 | P2 | Fixed | `canonical_service_endpoint` (scheme/host case, trailing dot, default ports, trailing slashes, loopback aliases incl. IPv4-mapped) keys `validate_openai_images_route_endpoints_are_distinct`; new `RuntimeSettings.validate_image_service_endpoints_are_distinct` adds enabled `generation_pipeline.generators` clients by `served_model_key` (provider/runtime vocabularies differ between schemas). Same model on one service is accepted, different models refused, disabled generators claim nothing. Hypothesis properties over URL spellings, loopback aliases, ports/hosts. |
| 5 | P2 | Fixed | Audit rows below. Override tests: `generation_pipeline.retrieval.total_reference_limit` (loads at 6, 0 and 65 refused), `correction.references.total_reference_limit`, Klein route cap/timeout/concurrency/byte limits (parametrized halving, 0 refused). |
| 6 | P2 | **Validator rejected; guard test added; wording corrected** | The base `sdxl-images-edit` route (pre-existing) claims `production_qualification: live_endpoint` with an all-zero digest, so a schema refusal would make the committed profile unloadable. `test_zero_digest_live_endpoint_claim_is_only_the_base_sdxl_placeholder` pins the set to `{sdxl-images-edit}`. Corrected claim: the Klein route is `production_qualification: none`; its zero digest matches no evidence file, so run-time evidence verification refuses it. The schema does not refuse it. Logged as PM decision pending user review. |

Bug class: unvalidated service identity across route types (endpoint, GPU host, evidence digest). Siblings probed: editor routes, `editor.services`, generator clients, segmentation, `editor.local`, `editor.local_services`, managed embedding, `vision` (already exact-match), `execution`, generator evidence fields (all disabled/null). All tracked profiles still load (scan: same 7 unrelated pre-existing skips).

## Configuration audit

| Item | Config path | Validation | Profile / example | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Klein route identity, runtime pin, tokenizer contract | `editor.openai_images_routes.flux2-klein-4b-images-edit.*` | route/service model match, licence gate, endpoint identity | `linux-h200.yaml`, 9B example | identity, licence (+Hypothesis), key/https tests | artifact-bound |
| Klein `max_reference_images` 3 | same | 0-64 | `linux-h200.yaml` | override 2 loads, 65 refused | protocol-bound (vLLM-Omni 4 incl. source) |
| Klein `request_timeout_seconds`, `max_concurrent_requests` | same | `gt 0`, `1..1024` | `linux-h200.yaml` | override loads, 0 refused | configurable |
| Klein byte/char limits (`max_input_image_bytes`, `max_total_input_bytes`, `max_response_bytes`, `max_candidate_bytes`, `max_prompt_characters`) | same | `ge 1`, total >= per-image | `linux-h200.yaml` | each halved loads, 0 refused | configurable |
| Klein `base_url` / key file | same | https, remote key, canonical endpoint identity | placeholder host | spelling, port, host, same-identity tests | configurable |
| Klein service flags, `resource_domain` | `editor.services.flux2-klein-4b-images-edit` | production needs live qualification | `evaluation_only: true`, `production_eligible: false`, `remote-flux2-klein` | `test_production_eligibility_without_live_qualification_is_refused` | safety-bound |
| Klein evidence digest / qualification | route `capability_evidence_sha256`, `production_qualification` | existing | zero digest, `none` | zero-digest guard test | artifact-bound placeholder |
| Klein managed topology | `editor.local_services.flux2-klein.gpu_ids/gpu_count/max_gpu_workers`, `service.resource_domain` | subset of `execution.gpu_ids`, concurrency admits workers | `[0]`, 1, 1, `gpu-0-flux2` | per-section refusals, multi-GPU follow, Hypothesis subset, standalone exemption | configurable |
| Qwen edit route | removed | n/a | none | no-route test; Qwen vLLM-Omni generator not enableable | n/a |
| Qwen generator reference cap | `generation_pipeline.generators.qwen-image-2.1.client.reference_generation.max_reference_images` | 0-64 | 4 (N081), generator disabled | pinned by profile test | protocol-bound |
| Reference totals | `correction.references.total_reference_limit`, `generation_pipeline.retrieval.total_reference_limit` | range, per-keyword <= total | 10 | 6 loads, 65 refused, 0 refused (retrieval) | configurable |
| GPU topology | `execution.*`, `vision.server_gpu_devices`, sections above | agree / subset | one GPU | multi-GPU, mismatch, Hypothesis | configurable |

No retained literal in the changed path is classified `defect`.

## Tests and commands

All through `tools/agent-workflow/test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, `-n 2`, basetemp under `.tmp/h200b2/`.

- `tests/unit/test_h200_profile.py`: 61 passed (Hypothesis properties: GPU topology, GPU subset, acknowledgement, URL spellings, loopback aliases, ports/hosts).
- Neighbours (`test_config`, `test_generation_registry`, `test_editor_route_profiles`, `test_external_openai_services`, `test_generation_pipeline_config`, `test_automatic_config`, `test_config_preservation`, `test_b3_correction_setup`, `test_generation_correction_config`): 674 passed.
- Golden pins, stale list before changing: `[configs/dev.yaml]` fails on base (`15de59d2...` pinned vs `7374f49e...`); not caused by this task, not touched. `[configs/linux-h200.yaml]` stale because this task changed the profile; re-pinned only that one: `a7385a29...` -> `fda71d15b4637c47cafd6900a31fa986f1a644d3e0bb17d53afd9870b14099b1`. All other pins pass.
- Lint once on the changed files: `ruff check` -> `All checks passed!`; `ruff format --check` -> `2 files already formatted` (`config.py`, `test_h200_profile.py`; golden test file separately `1 file already formatted`); `flake8` no output; `mypy` -> `Success: no issues found in 2 source files`.

## Mutants (scratch copy `.tmp/h200b2/mut`, baseline green; `test_h200_profile` + `test_generation_registry`)

| # | Mutant | Result |
|---|---|---|
| M1 | path trailing slash kept | KILLED |
| M2 | no loopback aliasing | KILLED |
| M3 | https default port 80 | KILLED |
| M4 | section never refused (subset) | KILLED |
| M5 | managed embedding not checked | KILLED |
| M6 | standalone profile not exempt | SURVIVED first; added `test_standalone_service_profile_is_exempt_from_the_host_gpu_subset`; KILLED on rerun |
| M7 | models never differ across kinds | KILLED |
| M8 | disabled generators claim an endpoint | KILLED |
| M9 | host `casefold` dropped | equivalent (`urlsplit().hostname` lower-cases); no test |
| M10 | Klein service on two GPUs (YAML) | KILLED |

## not_run

- Full suite (CI is canonical; worktrees never run it), Windows/Ubuntu CI.
- H200 live qualification of the Klein route, real reference caps, any Qwen edit route (needs the user's runtime choice and a prompt mapping), multi-GPU live dispatch.
- Repair of the pre-existing `dev.yaml` golden pin (separate task).
- Qwen3.5-27B BF16 registration (unchanged from attempt 1).

## PM decisions pending user review

1. **Qwen-Image-2.1 edit runtime/route:** none committed. User chooses vLLM-Omni or SGLang (caps 4 / 2, card 10); a Qwen edit prompt mapping must exist for that runtime first.
2. **Zero-digest `live_endpoint` schema refusal:** deferred because the pre-existing `sdxl-images-edit` placeholder would stop loading; PM decides real evidence or `production_qualification: none` for it, then adds the validator.
3. Klein service GPUs `[0,1]` -> `[0]` (one selected H200); scaling means changing `execution.gpu_ids` and every managed section together (validator enforces).
4. Qwen generator reference cap 10 -> 4 follows the vLLM-Omni documentation; revisit at qualification.
5. `dev.yaml` golden pin failure remains (pre-existing).

## Handoff

- **Current status:** all six findings handled (1 and 6 deliberately differ from the PM text, evidence above); focused tests, lint, mypy green; ready for delta review.
- **What was already done:** validators and endpoint canonicalisation, profile edits, 61 profile tests, golden re-pin (linux-h200 only), `configs/README.md`, 10 mutants, scratch removed.
- **What the next agent must do:** review the delta only (six findings, changed lines). At integration update `docs/editors.md`, `implementation-notes.md` and lessons (Windows Python text-mode writes make CRLF in LF files: use `newline=""`/bytes or `sed -i 's/\r$//'`; mutant trees need every test support module). Resolve pending decisions 1-2.
- **What must not be repeated:** do not re-add a Qwen edit route or guess its runtime; do not add the zero-digest schema validator before the sdxl placeholder is resolved; do not re-research N081; do not run the full suite in the worktree.

## Attempt 2 follow-up (user decision 271: external SGLang, one shared Qwen service) (`sonnet-h200b2`)

User decision 271 replaces fix-list item 1 (above): the H200 Qwen-Image-2.1 edit route is external SGLang Diffusion on Vast.ai (L40S), and the Qwen generator moves to the same service. Everything else in Attempt 2 stands. Requirements: R-030, R-111, R-132, R-134, R-167, R-169.

### Configuration impact

`configs/linux-h200.yaml` (new Qwen route and service, Qwen generator runtime, pins, prompt budget, cap), `configs/README.md`, tests: `test_h200_profile.py`, `test_flux2_generation.py`, `test_image_generation.py`, `test_generation_prompt_budget.py`, `test_auto_reference_off_golden.py`. No `src` change.

### Research evidence (reused, no network)

| Source | Finding | Class |
|---|---|---|
| [N081](../docs/note/N081-h200-primary-sources.md), N079, N030 | SGLang v0.5.21 serves Qwen-Image-2.1 edits; cookbook example sends two ordered references; no cap is stated; model card says 10, vLLM-Omni says 4. The model snapshot is `b3179ad355be050328e483a9dfdd9e60cd62adfa` (the pinned processor revision of `external-sglang-qwen-image-2-1.example.yaml`). | documented |
| `qwen_prompt_contract.py` `require_supported_qwen_prompt_mapping` | Route loads only with `sglang-diffusion` and `sglang:0.5.21`. | source-verified |
| `generation_registry.py` `TRACED_PROMPT_BUDGET_ROUTES` | `(qwen_image21_raw, sglang_diffusion)` is traced, so an SGLang Qwen generator can be enabled; `vllm_omni` cannot. | source-verified |

### Gap check (item 7, before any change)

`src/image_correction` already validates, for an SGLang Qwen generator: https, remote key file under `.secrets`, the identity key set `{provider_id, model, model_revision, runtime_revision}` and each value's format, the traced prompt-budget route (rule + runtime), the tokenizer manifest, and endpoint distinctness against editor routes (canonical URL, `served_model_key`). It does **not** validate:

1. that the generator identity values (`provider_id`, `runtime_revision`, `model_revision`) equal the editor route's `runtime_revision` / `qwen_prompt_contract.processor_revision` or the prompt-budget approved revision (the generator accepts any well-formed string, including `unqualified-runtime-revision`, for every runtime);
2. that route and generator on one URL agree on the key file (only the URL is compared, and model names by `served_model_key`).

Scope was not widened. The shared-service equality is pinned by `test_qwen_generator_and_edit_route_are_one_sglang_service`, not enforced by `src`. Possible follow-up task: a `src` validator for 1-2.

### Findings and result

| # | Result |
|---|---|
| 1 (replaced) | Qwen edit route `qwen-image-2.1-images-edit` + service added: external SGLang (`self-hosted-sglang-diffusion` / `sglang-diffusion` / `sglang:0.5.21`), snapshot `b3179ad3...`, `indexed Qwen` prompt contract of the SGLang example, `mask_encoding: none`, `extension_fields: [seed]`, `evaluation_only`, `production_eligible: false`, `production_qualification: none`, zero digest, absent from every order. |
| 1b | Qwen generator moved to `runtime: sglang_diffusion`: same base URL and key file as the route, `identity` = (`sglang_diffusion`, `Qwen/Qwen-Image-2.1`, `b3179ad3...`, `sglang:0.5.21`), `prompt_budget` (`qwen_image21_raw`, processor tokenizer, manifest `c6abd895...`). Still `request.mode: disabled`. |
| 2 | Reference caps: route 2 and generator 2 (smallest figure shown by the SGLang cookbook; **demonstrated, not a stated limit**; N079 kept 0 until confirmed). Klein stays 3; totals stay 10. |
| 3-6 | Unchanged from Attempt 2. |

Pins come only from sources already cited; no pin was invented. A missing pin fails validation (`test_qwen_generator_identity_requires_every_pin`, 4 cases; runtime revision other than `sglang:0.5.21` is refused).

### Regression I caused in Attempt 2 and its repair

Attempt 2 changed the Klein service GPUs `[0,1]` -> `[0]` but I did not run `test_flux2_generation.py` (R3-FLUX2-GEN fixtures assumed two GPUs): 15 failures surfaced only in this follow-up. Repair (tests only): the profile assertion is now `(0,)`, and `test_h200_topology_budget_overrides_and_missing_keys` builds its two-GPU fixture explicitly (`gpu_ids=(0, 1)`, count 2, workers 2). Also repaired: `test_image_generation.py::test_active_generation_in_loopback_destination_inventory` (vLLM-Omni runtime still refused; the SGLang generator now enables and is inventoried) and two `test_generation_prompt_budget.py` tests (force `vllm_omni` explicitly instead of relying on the profile).

### Configuration audit (new or changed rows)

| Item | Config path | Validation | Profile / example | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Qwen route identity (provider, runtime id, runtime revision, model, variant) | `editor.openai_images_routes.qwen-image-2.1-images-edit` | prompt mapping supports only the SGLang pair; service `model_id` match | `linux-h200.yaml`, SGLang example | revision 0.5.9 / `unqualified-runtime-revision` refused; `model_id` mismatch refused | artifact-bound |
| Qwen processor contract (revision, manifest, files digest, algorithm, `max_prompt_tokens` 2048) | route `qwen_prompt_contract` | existing contract validation | same | pinned by profile test | artifact-bound |
| Route `base_url` / key file | route | https, remote key, canonical endpoint identity | `qwen-image.example.invalid:8443`, `./.secrets/qwen-image-sglang.api-key` | http refused, missing key refused, shared-URL model clash refused | configurable |
| Route `max_reference_images` 2 | route | 0-64 | profile | 1 loads; 0 / 65 refused (65 case) | protocol-bound (documented demonstration, not a limit) |
| Route `request_timeout_seconds` 480, `max_concurrent_requests` 2 | route | `gt 0`, `1..1024` | profile | 600 / 1 load; 0 refused | configurable |
| Route byte/char limits (input image, total, response, candidate, prompt characters; pixel limits) | route | `ge 1` | profile | each halved loads, 0 refused | configurable |
| Service flags and `resource_domain` `remote-qwen-image` | `editor.services.qwen-image-2.1-images-edit` | production needs live qualification | evaluation-only | production flip refused; domain pinned distinct from Klein | safety-bound / configurable |
| Evidence digest, `production_qualification: none` | route | existing | zero digest | pinned | artifact-bound placeholder |
| Generator runtime, URL, key, identity (4 pins) | `generation_pipeline.generators.qwen-image-2.1.client` | identity set, formats, endpoint distinctness | `linux-h200.yaml` | each pin required; equal to route (profile test); enable test; other-model clash refused | artifact-bound |
| Generator `reference_generation.max_reference_images` 2, `max_reference_bytes` | same | 0-64 | profile | 1 loads; 0 / 65 refused | protocol-bound / configurable |
| Generator `prompt_budget` (rule, tokenizer path, manifest sha) | `...generators.qwen-image-2.1.prompt_budget` | traced route + manifest | `qwen_image21_raw`, `./models/editors/qwen-image-2.1/official/processor` | vLLM-Omni refused (`generator_prompt_budget_unsupported`) | artifact-bound |
| Route `prompt_tokenizer_path` | route | project-contained path | `./models/external/qwen-image-2.1-diffusers/processor` | existing path tests | configurable |
| Qwen `source_size_multiple` 32, `reference_max_aspect_error` 0.02 | route | existing | copied from the SGLang example | none new | protocol-bound |

No retained literal in the changed path is classified `defect`.

### Tests and commands

All through `tools/agent-workflow/test_slot.py` (`-n 2`), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/h200b2/`.

- `tests/unit/test_h200_profile.py`: 83 passed (new Qwen tests: route and unqualified, shared service, caps, enabling, other-model clash, vLLM-Omni refusal, revision refusals, identity pins, overrides).
- All 35 test files that mention `linux-h200`: 6613 passed, 22 skipped, 3 failed (`dev.yaml` golden pin, pre-existing and untouched; two prompt-budget tests, then repaired: `test_generation_prompt_budget.py` 79 passed). The earlier run in this follow-up showed 19 failures (15 flux2-generation, 1 image-generation, 3 others); all repaired as above.
- Golden pins: `[configs/linux-h200.yaml]` stale because this task changed the profile; re-pinned only that one `fda71d15...` -> `db715567698c7eacc983c67bd870a90a5a009141a03490b26f94d9a34747eab7`. `[configs/dev.yaml]` fails on base (`15de59d2...` vs `7374f49e...`), not touched.
- Lint on the five changed test files: `ruff check` -> `All checks passed!`; `ruff format --check` -> `5 files already formatted` (and `1 file already formatted` for `test_h200_profile.py` after the last edit); `flake8` no output; `mypy` (configured for `src/image_correction`, no `src` change) -> `Success: no issues found in 253 source files`.

### Mutants (scratch copy `.tmp/h200b2/mut`, baseline 83 passed, `test_h200_profile` only)

My first runner used the wrong interpreter and imported the main-repo `src`, so its results were void; the table is from the corrected rerun.

| # | Mutant | Result |
|---|---|---|
| M1 | route runtime revision `sglang:0.5.9` | KILLED (load refuses, prompt mapping) |
| M2 | generator back to `vllm_omni` | KILLED (load refuses, `generator_prompt_budget_unsupported`) |
| M3 | route cap 2 -> 4 | KILLED (caps test) |
| M4 | generator key file differs from route | KILLED (shared-service test) |
| M5 | Qwen service `production_eligible: true` / `evaluation_only: false` | KILLED (load refuses / route test) |
| M6 | Qwen route added to the order | KILLED (load refuses) |
| M7 | generator URL differs | KILLED (shared-service test) |
| M8 | generator cap 2 -> 3 | KILLED (caps test) |
| M9 | generator `model_revision` drifts | KILLED (shared-service test) |
| M10 | Qwen `resource_domain` reused from Klein | SURVIVED first; added the domains assertion to `test_no_h200_route_is_in_any_candidate_order`; KILLED on rerun |

### not_run

- Live SGLang / Vast.ai L40S qualification, the real SGLang reference cap, the Qwen edit prompt end to end, real tokenizer-manifest closure on the server host.
- Full suite (CI is canonical), Windows/Ubuntu CI.
- `dev.yaml` golden-pin repair (pre-existing).
- Zero-digest `live_endpoint` validator for the sdxl placeholder (still deferred).

### PM decisions pending user review

1. **Reference cap 2** is the cookbook's demonstrated figure, not a documented limit; raise or lower it at qualification.
2. **Gap 1-2 above** (no `src` binding between generator identity, route and prompt-budget revision): a separate `src` task, or accept the profile-test pin.
3. **Model spelling:** route model `qwen-image-2.1` vs generator model `Qwen/Qwen-Image-2.1` (the SGLang example has the same split); only `served_model_key` equality is checked.
4. **Shared key file** `.secrets/qwen-image-sglang.api-key` (new name; the user creates the file, never read here).
5. Klein service GPUs `[0]` (Attempt 2) and the five test-fixture repairs it required.
6. Placeholder host `qwen-image.example.invalid:8443` until the Vast.ai address exists.

### Handoff

- **Current status:** decision 271 implemented in the profile and tests; lint and the 35-file regression run green except the pre-existing `dev.yaml` pin; ready for delta review.
- **What was already done:** SGLang route + service, generator moved to the same service, pins, cap, README, test repairs, golden re-pin, 10 mutants, scratch removed.
- **What the next agent must do:** review the delta; at integration update `docs/editors.md`, `implementation-notes.md`, lessons (run every test file that loads a profile you edit, not only the neighbours); resolve decisions 1-6; later, qualify the endpoint live.
- **What must not be repeated:** do not re-add a `vllm_omni` Qwen route or generator; do not invent a pin; do not run mutants with `sys.executable` from a venv launcher (wrong interpreter); do not run the full suite in the worktree.

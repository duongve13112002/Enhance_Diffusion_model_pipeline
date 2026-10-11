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

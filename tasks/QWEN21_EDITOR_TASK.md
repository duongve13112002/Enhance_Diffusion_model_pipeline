# Qwen-Image-2.1 Managed Editor and External Protocol Qualification

## Task brief

- **Task name:** Q21-01 pinned Q4_K_M editor package, managed service and external protocol qualification
- **Responsible role:** AI Engineer/Developer with independent QA after implementation
- **Task difficulty and assigned model:** Hard; GPT-6 Sol (`gpt-6-sol`) after R1 baseline closure
- **Reasoning effort and reason:** Planned `high` for pinned-runtime API, package, concurrency and 8 GB resource uncertainty; PM confirms or revises with evidence when dispatching after R1.
- **Objective:** Add a real, private-evaluation Qwen-Image-2.1 editing candidate behind the existing provider-neutral service contract without overstating multi-reference, mask, canvas, concurrency or release capabilities.
- **Current status:** `PLANNING`, queued behind R1 `TESTING` closure. Sprint 5 and Sprint 6 remain `TESTING`.
- **What was already done:** N016 and the implementation plan identify an official-base revision, a community Q4_K_M transformer and companion encoder/VAE hashes, a WeeLLM revision, a maximum of one source plus nine additional references, and non-commercial/license constraints. Existing `editor_model_packages.py`, `editor_contracts.py`, `openai_images_editor.py`, service scheduler and configuration provide starting contracts; they do not yet implement or qualify this model.
- **Scope and affected files:** After R1 delivery, inspect the current editor package registry, bootstrap, backend/service, Images Edit client, scheduler, configuration, profiles, tests and relevant docs. Add a managed WeeLLM service route and separately qualified external SGLang/vLLM-Omni profiles. Do not silently rewrite the existing C06 authorization or production route.
- **Expected output:** Exact local-first package preflight/acquisition; real ordered image-byte transport; a truthful managed service with bounded concurrent execution or explicit unsupported capacity; separately evidenced external profiles; progressive real-image and teardown reports; updated documentation and row-by-row configuration audit.
- **Acceptance criteria:** Reverify all upstream revisions, callable APIs, licenses and artifact identities before acquisition. The selected project-local package must pass complete key/shape/closure checks. CPU contracts, override/failure tests, at least two non-sequential independent calls or compatible microbatch evidence, progressive 1/2/4/8/10-total-image live probes and naturalness review must pass before advertising their corresponding capabilities. Record the observed lower limit if one step fails. No production eligibility while commercial rights or WeeLLM license text are missing.
- **Constraints and security cautions:** Use only the project `.venv`, project-root paths and approved downloads. Never inspect `.secrets/` contents. Bound RAM/VRAM, GPU IDs, workload and deadlines; unload immediately on queue drain. Do not call a remote deployment that the user has not configured, alias providers, claim 15 references, or infer `pixel_exact` from semantic image quality.
- **What must not be repeated:** Do not rerun managed embedding v9, re-download verified SDXL/FLUX artifacts, relabel prior negative C06 evidence, or promote private Qwen evaluation into production certification.

### Configuration impact

This task will change runtime behavior and therefore requires a concrete pre-edit amendment after R1 closure. Inventory and validate at least the following in `src/image_correction/config.py` and explicit `configs/` profiles: family/variant/task/layout/quantization and pinned source/revision/hash; local package/component/cache/temp/output paths and download policy; managed versus external provider and HTTPS endpoint/opaque credential; exact maximum source-plus-reference count, aggregate bytes/pixels and ordering policy; supported mask/canvas/output fields; resolution/steps/guidance/seed/dtype/device/GPU IDs; physical RAM/VRAM minima, ceiling and budgets; worker/batch/concurrency/queue limits; startup/request/shutdown deadlines; load-on-demand/idle teardown; capability-evidence identity and candidate-route selection. Existing schemas may be reused only when each selected setting is consumed, documented in a relevant example and override/failure-tested. `None` is not valid for the future runtime edits.

## Completion report

- **Work completed:** Pending R1 closure and assignment.
- **Result and evidence:** Pending.
- **Important changes and reasons:** Pending.
- **Problems, risks and remaining work:** Upstream/version drift and the non-commercial/license boundary remain open.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Complete one row per changed operational value before handoff | Pending | Pending | Pending | Pending | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:** Qwen-Image-2.1 route is approved but not implemented or qualified.
- **What was already done:** N016 and the combined plan define selected identities, license limits and measured-evidence gates; R1 baseline is being closed separately.
- **What the next agent must do:** Wait for PM acceptance of R1, reverify sources, complete the precise Configuration impact amendment, then implement and test the real route.
- **What must not be repeated:** Do not treat N016 research as installed-source or live evidence, infer 15 references, or silently inherit another editor's capability.

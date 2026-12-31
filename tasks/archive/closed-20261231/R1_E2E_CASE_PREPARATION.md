> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 fresh correction E2E case preparation

## Task brief

- **Task name:** R1 E2E case/source and trusted continuation preflight.
- **Responsible role:** QA/PM preparation.
- **Objective:** Identify a truthful new real-image case and executable route through the durable correction API, without running models, services, GPU work, or paid endpoints.
- **Current status:** Preparation complete; live E2E is blocked on a distinct source/prompt pair and a trusted reviewed-authorization operator path.
- **What was already done:** Read the project rules, required documentation, the existing durable-flow runbook, API/contracts, active development profile, C06 closure, and evaluation fixture registry.
- **Scope:** Read-only inspection and this task report only. No runtime/config changes, model execution, API calls, key access, or live service startup.
- **Expected output:** Exact API submission shape, gates, accounting and teardown prerequisites, plus a finding on whether any existing source/prompt pair is a valid new case.
- **Acceptance criteria:** Do not relabel a repeated C06 request as a new case; identify all safe-stop gates and the trusted authorization boundary; distinguish user-facing run instructions from a missing operator-tool prerequisite.
- **Constraints:** No paid calls; Qwen normal call plus at most one configured repair; keep C06 evidence immutable; never fabricate an original prompt, frozen plan, SAM support evidence, or execution authorization.
- **What must not be repeated:** Do not rerun C06 under a new ID while presenting it as an independent case; do not use the C06 failed plan; do not use stale SDXL capability evidence; do not post hand-crafted authorization JSON as trusted evidence.

## Configuration impact

None. This is a read-only preflight and task-level procedure; it changes no runtime behavior, profile, model, route, endpoint, timeout, resource limit, call ceiling, or artifact path. No configuration override or failure test applies.

## Evidence-based case selection

The only live generated source found with an explicit upstream prompt binding is `runs/sprint5-c06-closure/source.png`, 1536x1024, SHA-256 `cd22d557301016daac139648bc034d4725aa7f67dc62cbe9f56d40b738436e32`. It is the same lakeside-house source and source/prompt identity used by C06. Its registered original prompt is `lakeside_house, mountains, lake, twilight_lighting` in `configs/evaluation/sprint4-cases.yaml`.

That image is suitable for reproducing C06, but it is not a distinct fresh case when paired with its actual registered original prompt. Giving it a new request or output directory would not change that. The other tracked evaluation images have known prompts but are adversarial/complex cases (missing cap insignia, missing balcony, children pose/count, umbrella contact, wrong-version uniform detail); they are poor first smoke cases and several use a different expected route. R1 CLI fixture images are test artifacts, not a verified generated-image/prompt pair.

Therefore no compliant distinct simple case can be frozen from the existing tracked live inputs without inventing or misbinding its upstream prompt. A new generated image plus the exact prompt used to generate it is required for an independent test-owned case. User-authorized image generation can provide that pair; record the generation prompt and source hash together. If instead the PM deliberately elects to repeat C06, label it as a C06 rerun and do not count it as the fresh-case acceptance run.

## Executable service path and request outline

The production composition exposes a durable HTTP jobs API, not a one-shot E2E command:

1. Run the project `.venv` interpreter's `python -m image_correction doctor --project-root . --config configs/dev.yaml`; stop on any artifact/config/setup error. The package `__main__` is the executable entrypoint; `image_correction.cli` alone does not invoke `main()`.
2. Confirm the source plus its exact upstream generation prompt, immutable SHA-256, dimensions, media type and run-local destination. Pick a unique request/job ID and `runs/<case-id>` output directory. No references are needed for the minimal case.
3. Verify the current SDXL qualification and concurrency evidence against the exact active profile/service/config hashes. The active `configs/dev.yaml` orders only `[sdxl]`; a stale capability hash or route mismatch must block dispatch.
4. Start `python -m image_correction correction-serve --project-root . --config configs/dev.yaml`. This is a managed long-running service, owned by the operator until its shutdown completes.
5. Submit multipart `POST /v1/correction/jobs` with exactly the `metadata` JSON part and `source` image part. The v1 metadata is:

```json
{
  "schema_version": "correction-job-v1",
  "idempotency_key": "<unique-case-id>",
  "source_media_type": "image/png",
  "source_byte_count": 123,
  "request": {
    "schema_version": "0.5",
    "request_id": "<unique-case-id>",
    "original_prompt": "<exact upstream user prompt; never reconstructed>",
    "enhanced_prompt": null,
    "source_image_id": "<registered-source-id>",
    "source_sha256": "<sha256 of uploaded source bytes>",
    "source_size": {"width": 1536, "height": 1024},
    "user_selections": {},
    "explicit_reference_ids": [],
    "policy": {
      "allow_cloud": false,
      "allow_pose_change": false,
      "allow_layout_change": false,
      "allow_global_edit": false,
      "placement_approval": "review_required",
      "preservation_mode": "semantic",
      "require_same_size": true,
      "reference_asset_paste": false,
      "generated_region_reinsert": false,
      "max_edit_rounds": 1,
      "allow_partial_result": false,
      "max_reference_images": 0,
      "max_extra_vlm_calls": 1
    },
    "provider_profile_id": "dev_gemini_8gb",
    "output_dir": "runs/<case-id>",
    "upstream_metadata": {"kind": "test-owned-generated-image", "generation_prompt_sha256": "<sha256>"}
  }
}
```

   This is a shape outline, not a ready-to-send fixture: the case ID, actual original prompt, exact bytes/count/hash, source size, and registry provenance must be populated from the frozen case manifest. Enhanced prompt is optional. Semantic preservation is necessary for current SDXL; the active request/deployment policy must agree and same-size remains mandatory. Do not request a global scene change or `pixel_exact` from SDXL.
6. Persist the 202 receipt and its ETag, then poll `GET /v1/correction/jobs/{job_id}`. `202`, liveness, or request acceptance is not evidence of a completed stage.
7. Require Qwen3.5-2B as the first planner. The current authorized logic is Qwen normal plus at most one repair. Stop and classify a `NEEDS_REVIEW`/planner safe-stop without creating an editor candidate. Gemini Flash-Lite planner fallback is currently disabled in `configs/dev.yaml`; the cumulative authorized ledger ceiling is six with three historical logical planner calls already charged, but an allowance alone does not enable fallback. Do not call Gemini in this smoke unless the validated profile, ledger and exact trigger are separately confirmed; no Gemini image-edit call is authorized by this procedure.
8. For an actionable plan, fetch `GET /v1/correction/jobs/{job_id}/plan-review-bundle`; a human reviews the exact source-bound requirements, changes, preservation, support region and route. Then a trusted operator must create/import a typed reviewed execution manifest bound to that exact job, request, immutable bundle, current config, SDXL capability, review actor and destination rights. Post it to `POST /v1/correction/jobs/{job_id}/reviewed-authorizations` using media type `application/vnd.image-correction.reviewed-authorization+json;version=1` and an `Idempotency-Key`; send the returned registry authorization ID plus the current job ETag to `POST /v1/correction/jobs/{job_id}/plan-review`.
9. A manually assembled manifest is not automatically trusted merely because it is valid JSON. `CorrectionProductionComposition` has typed `register_reviewed_authorization`/`import_reviewed_authorization` seams, but there is no CLI/operator command that turns the live reviewed plan bundle and actual support evidence into this manifest. The endpoint intentionally resolves through an injected trusted importer. Before attempting a full flow, implement or designate an authenticated test-only operator harness that consumes the returned bundle and real support evidence, requires human approval, and registers through that trusted seam. Never synthesize support masks, plan provenance, reviewer identity or permission from the client POST.
10. After authorization, verify the actual SAM call only if the reviewed plan requires a visible-object mask; otherwise prove it was not called. Require one selected SDXL route, preserved raw candidate/hash/provenance, same-canvas technical checks, independent visual verification, and a separate human naturalness/preservation decision through `POST .../candidate-review` with the current ETag. Save all case evidence below the project `runs/` root.
11. On success, safe stop, failure, timeout, or cancellation: stop the correction service and every owned child process; verify Windows Job/process-tree termination, queue drain, released model allocations, RAM/VRAM baseline and sanitized logs. Do not leave models/services resident.

## Budget, blockers and honest outcome rules

| Gate | Current observation | Required before live run |
|---|---|---|
| Fresh case input | Only matched real source/prompt found is C06 | Create a new generated source and retain its actual generation prompt, or explicitly label any C06 rerun |
| Planner capacity | Authorized cumulative Gemini planner ceiling 6; 3 historical calls charged | Preserve the same durable ledger. Use Qwen first and at most one repair; current active dev profile has Gemini planner fallback disabled |
| Image edit budget | 4/5 Gemini image calls used, one remains | This procedure is SDXL-only; no paid image call |
| SDXL route | `configs/dev.yaml` orders `[sdxl]` | Refresh source/config-bound capability and concurrency evidence after final Windows process-safety changes |
| Human review authority | HTTP API requires a trusted registry authorization after human plan review | Supply a real operator harness or trusted deployment integration; no CLI exists to mint/import the full authorization from an interactive plan review |
| End-to-end pass | No candidate has passed mandatory automated and human visual gates | Preserve any safe stop/failure; only claim full E2E after actual raw candidate, verification, human review and teardown evidence |

### Configuration audit

None: no runtime or configuration value changed. The JSON request above is an illustrative protocol shape with test-owned placeholders, not a changed configuration profile. No override/failure test applies.

### Handoff

- **Current status:** `PLANNING` for a new live case; this read-only preflight is complete.
- **What was already done:** Traced the actual service API, schema 0.5 submission, Qwen-first stage, trusted review/import boundary, SDXL-only active route, resource/rights rules and call ledger; verified the only matched live input pair is C06.
- **What the next agent must do:** Prepare a distinct test-owned source with its actual upstream prompt; close Windows process-ownership integration and refresh SDXL route evidence; provide a trusted operator harness for reviewing/registering the real plan/support; then execute once through the API and report each stage, candidate, review, resource sample and teardown result.
- **What must not be repeated:** Do not relabel C06 as a new case, reuse its failed plan, invent an upstream prompt, use stale route evidence, consume the final paid Gemini image call, bypass trusted authorization, or equate a safe stop/API 202 with full E2E success.

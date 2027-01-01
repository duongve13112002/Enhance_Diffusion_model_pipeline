> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 language-neutral planner and observation-first audit

## Task brief

- **Task name:** R1-LANGUAGE-NEUTRAL-PLANNER-AUDIT.
- **Responsible role:** Claude Code (Opus 5.5) acting as PM and implementer by explicit user delegation on 2026-09-24. The user also delegated plan and candidate review to this agent; every such review is recorded as an agent review under user delegation, never as a human review.
- **Task difficulty and assigned model:** Hard. Implemented directly by Claude Opus 5.5; the GPT-6 Luna/Sol assignment policy does not apply to this session because those models are not available here.
- **Reasoning effort and reason:** High. Root causes were misattributed across seven live C06 attempts; each conclusion below is backed by a reproducible probe.
- **Objective:** Make the Qwen-first correction gate work for arbitrary prompt languages and formats (tags, JSON, XML, natural language) and reach a real reviewed candidate for C06 plus additional multilingual/multi-format prompts, without weakening provenance, permissions or result gating.
- **Current status (at task start):** Sprint 5/6 `TESTING`. No C06 run has produced a trusted ledger, review bundle or candidate.
- **What was already done (verified by this task on 2026-09-24):**
  - Baseline Windows suite: 2,649 passed / 17 skipped.
  - Live Qwen reproduction of V07 (`.tmp/claude-diag/c06-a`): normal and repair fail at `source_offset_pair`. The model also copies the whole prompt as every excerpt, duplicates items and omits `twilight_lighting`; it is asked to compute character offsets, which a 2-bit 2B model cannot do reliably.
  - `semantic_decomposition_is_complete` / `_semantic_cues` is an English keyword and suffix heuristic. It labels `woman` in "a woman in a red dress" as an attribute and `in` as an entity, `building` as an event, returns no cues for "red car", and rejects every prompt containing non-ASCII letters. It also rejects the fully typed prompt `entity:lakeside_house, entity:mountains, entity:lake, global:twilight_lighting` without any model call, because `twilight_lighting` ends in "-ing".
  - With a hand-typed JSON prompt that bypasses the planner, the Qwen audit perceived the correct fact ("prompt specifies twilight, image shows daylight") but failed validation twice. It had to regenerate application-owned IDs, text, source spans and dependencies and invent the region geometry in one 19 KB prompt, and it mis-paired status and observation type (`not_applicable` + `out_of_frame`). Its source-span echo differed from the trusted excerpt, which reconciliation would also reject.
- **Scope and affected files:** New `prompt_segments.py`; `requirement_ledger.py`, `requirement_planner.py`, `planner_wire_schema.py`, `planner_schema_diagnostics.py`, `gemini_flash_lite_planner.py` (shared payload), `audit_service.py`, new observation-first audit module and prompt templates, `config.py`, every profile enabling `requirement_planner`, `correction_review_operator.py` (prompt revision provenance) and focused tests/docs. Downstream support/SAM/editor/verification changes only when a live run proves a defect.
- **Expected output:** Segment-indexed planner wire (delivered as v3), language-neutral coverage, observation-first audit assembling a normal validated `AuditPlan`, tests, research note, configuration audit, live multi-prompt evidence and a pushed commit.
- **Acceptance criteria:** Full Windows suite and static checks green. Real Qwen runs produce trusted ledgers for tags, JSON, XML, English and Vietnamese prompts. C06 and at least two additional prompts reach a real editor candidate that is technically verified, with an agent visual review recorded truthfully. No Gemini call unless repeated Qwen fallback needs a flow-versus-model diagnosis. Every started service/GPU allocation is stopped.
- **Constraints and security cautions:** Project `.venv`, caches and outputs under the project root; no secret inspection; `allow_cloud=false` by default; no manual plan fabrication; preserve the failed evidence of earlier jobs.
- **What must not be repeated:** Prompt-only or sampling-only live retries without a demonstrated root cause; blaming the model for application-side contract defects; English-only lexical gates.

### Configuration impact

- New required `requirement_planner.include_source_image` (strict boolean), `requirement_planner.max_atomic_excerpt_units` (strict int 1-64) and `requirement_planner.audit_protocol` (`observation_first_v1` | `full_audit_plan_v06`) in `config.py` `RequirementPlannerSettings`, declared in every tracked and local profile that enables the planner.
- New required `vision.verification_protocol` (`observation_first_v1` | `full_payload_v06`) in `config.py` `VisionSettings`, declared in every tracked and local profile with `vision`; it reaches `VisualVerifierSettings.protocol` (also required). Reviewed Luna replays stay pinned to `full_payload_v06` because their prompt hash is V06-bound.
- Local SDXL route evidence paths/SHA-256 (`editor.local.service.capability_evidence_*`, `concurrency_evidence_*`) in the local evaluation profiles and in `configs/r1-white-mug-e2e.example.yaml` / `configs/r1-gemini-planner-e2e.example.yaml` now point to evidence regenerated after the adapter change.
- Protocol-bound identities (not deployment settings): `requirement-planner-wire-v3`, `REQUIREMENT_LEDGER_V09`, `OBSERVATION_AUDIT_V01`, `OBSERVATION_VERIFY_V01`, answer enumerations, fixed item labels and the evidence/instruction/target character bounds.
- Removed literals: English count, negation, relation, determiner, copula, stop-word and "-ing"/"-ed" suffix lexicons used as coverage gates.
- Unchanged and still configurable: `vision.*` model/context/output/sampling/response format, planner timeouts, concurrency and response bytes, SAM deadlines, editor steps/guidance/strength, routes and `policy.*`. The SAM cold-start deadline observation is reported, not changed.

## Completion report

- **Work completed:** see [N026](../docs/note/N026-language-neutral-planner-observation-audit.md) for root causes, design, rejected alternatives and live evidence. Code: new `prompt_segments.py`, `observation_audit.py`, `observation_verify.py`; rewritten planner ledger/wire/prompt; observation-first audit in `audit_service.py`; redacted failure details in `correction_gate.py` and `correction_pipeline.py`; SAM detector-box consumer fix in `support_assembly.py`; owner-bound audit artifact IDs; observation-first verification in `visual_verifier.py`; SDXL native prompt projection and tokenizer check in `local_editor.py`; config fields and profiles.
- **Result and evidence:** full Windows suite 2,673 passed / 17 skipped at 85.26% coverage; flake8, ruff check, ruff format check, mypy (120 files), compileall and AGENTS/CLAUDE sync passed. Live: planner complete on 6 of 7 constructed prompts; correct reviewed plans for C06, English prose, XML and tags; durable-service E2E ran through SAM 3, SDXL, technical and observation verification, and both candidates were correctly rejected. SDXL `editor-live-smoke` (5 GPU cases) and service-concurrency qualification (two-request overlap observed) passed after the adapter change. All services and GPU allocations were stopped.
- **Important changes and reasons:** the model now only quotes, labels and observes; the application owns spans, IDs, dependencies, regions, plan and report assembly, because every earlier failure came from asking a 2B model to regenerate application-owned structure.
- **Problems, risks and remaining work:** no accepted corrected image: SDXL-inpaint 0.1 cannot relight a scene with a whole-image mask while preserving it, did not recolor the handle with a delivered prompt, and its VAE round trip changes nearly every outside-mask pixel; json-lake and vi-mug plans would be rejected in review; Chinese extraction fails closed; a cold-cache SAM request exceeded 120 s; Linux CI not run.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Send SOURCE to the planner | `requirement_planner.include_source_image` | StrictBool, required | all planner profiles: `false` | `test_language_neutral_planner_settings_are_explicit_and_validated`, `test_non_default_language_neutral_planner_settings_reach_runtime`, `test_source_image_is_described_only_when_the_profile_includes_it` | Configurable |
| Atomic excerpt length for blocking coverage | `requirement_planner.max_atomic_excerpt_units` | StrictInt 1-64, required | all planner profiles: `4` | same config/runtime tests (7 and 9), `test_non_default_atomic_unit_limit_changes_the_blocking_decision`, `test_planner_service_rejects_invalid_profile_values` | Configurable |
| Audit protocol | `requirement_planner.audit_protocol` | Literal, required | all planner profiles: `observation_first_v1` | config/runtime tests with `full_audit_plan_v06`; `test_observation_protocol_requires_a_trusted_ledger_and_known_protocol` | Configurable |
| Candidate verification protocol | `vision.verification_protocol` → `VisualVerifierSettings.protocol` | Literal, required at both layers | all vision profiles: `observation_first_v1` | `test_verification_protocol_is_explicit_validated_and_overridable`, `test_every_tracked_planner_profile_declares_the_language_neutral_settings`, V06 verifier tests with `full_payload_v06` | Configurable |
| Replay verifier protocol | none (replay contract) | V06 prompt-hash binding | n/a | existing `verify-replay` tests | Protocol-bound |
| SDXL route evidence path/SHA | `editor.local.service.capability_evidence_*`, `concurrency_evidence_*` | existing path/hash/implementation checks | local profiles and two white-mug/Gemini example profiles | stale evidence rejected at startup (observed live); regenerated reports load | Artifact-bound |
| SDXL prompt projection and token limit | none (adapter behavior; limit read from the pipeline tokenizer) | `prompt_too_long` failure | n/a | `test_sdxl_rejects_a_prompt_the_text_encoder_would_truncate`, `test_sdxl_native_prompt_names_targets_and_changes_but_not_preserved_content` | Protocol-bound |
| Wire/prompt revisions, answer enums, item labels | none | exact strings in schemas and tests | n/a | `test_planner_wire_schema.py`, `test_observation_audit.py`, `test_observation_verify.py` | Protocol-bound |
| Evidence/instruction/target bounds (400/400/80 chars), evidence character class | none | grammar pattern plus local check | n/a | pattern acceptance/rejection tests | Protocol-bound (parser limit) |
| Failure-detail reason code format | none | `RegistryId`-compatible regex | n/a | `test_incomplete_planner_and_audit_failure_fail_closed`, coded editor failure test | Safety-bound (no message text) |
| Audit artifact ID owner binding | none | registry uniqueness | n/a | `test_identical_replies_for_two_jobs_are_both_retained` | Safety-bound |
| SAM detector box versus mask bounds | none | digest and area still bound | n/a | `test_detector_box_may_differ_from_mask_bounds_but_mask_digest_may_not` | Protocol-bound |
| Local greedy evaluation sampling (temperature 0, top-k 1) | `vision.*` sampling in ignored `configs/evaluation/r1-claude-greedy.local.yaml` | existing vision validation | local evaluation profile only | existing sampling config tests | Configurable (evaluation only) |

No retained runtime literal is unclassified; no configured field is ignored.

### Commands actually run

- `.venv/Scripts/python.exe -m pytest -q --cov=image_correction --cov-fail-under=85` (project-local `TEMP`/`TMP`, `--basetemp` under `.tmp/`): 2,673 passed, 17 skipped, 85.26%.
- `.venv/Scripts/python.exe -m flake8 src tests`; `-m ruff check src tests scripts`; `-m ruff format --check src tests scripts`; `-m mypy`; `-m compileall -q src tests`; AGENTS/CLAUDE byte comparison.
- `.venv/Scripts/python.exe -m image_correction editor-live-smoke --config configs/evaluation/r1-claude-greedy.local.yaml --request-manifest runs/claude-e2e/sdxl-requal/request.json --output-dir runs/claude-e2e/sdxl-requal/qualification --confirm-live`, then `run_sdxl_editor_service_concurrency_smoke` into `runs/claude-e2e/sdxl-requal/service-concurrency`.
- `correction-serve`, `sam3-serve` and `editor-serve --service-id sdxl-editor` with the local greedy profile; jobs submitted over HTTP; plans registered with `correction-review-register --confirm-reviewed-plan`; candidates started with `POST plan-review` and reviewed with `POST candidate-review`.

## Handoff

- **Current status:** implemented, CPU-tested on Windows and live-probed; Sprint 5/6 `TESTING`; no accepted corrected image.
- **What was already done:** root causes verified live and fixed; language-neutral planner and observation-first audit/verification shipped with explicit configuration; downstream service defects fixed (artifact ID collision, SAM box check, silent failures, SDXL prompt truncation); SDXL evidence regenerated; E2E reaches verification and rejects bad candidates correctly.
- **What the next agent must do:** obtain the user's decision on an instruction-capable editor route (Gemini editing requires explicit cloud permission) or implement a Qwen-Image-Edit/FLUX adapter; start the queued pixel-exact task; decide the SAM cold-start deadline; run Linux CI; extend multilingual evaluation with genuinely matched prompt/image pairs.
- **What must not be repeated:** prompt-only or sampling-only C06 retries; English lexical coverage gates; asking the model for offsets, IDs, geometry or complete plans/reports; treating SDXL whole-image inpainting as a relighting editor; reusing SDXL evidence produced for an older adapter implementation; describing agent reviews as human reviews.

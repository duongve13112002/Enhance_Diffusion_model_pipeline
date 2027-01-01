# Model-memory pass (T-E2f)

Task: [R3_FEATURES_E_TASK.md](../../tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md) (section "T-E2f"). Requirement: no `tasks/REQUIREMENTS.md` row owns this pass (R-262 is the source-text row; `rg "model memory"` finds none), so the owner is decision 347; decisions 130, 315, 347, 352, 355 (P4), 457, 475, 514. Overlay: [model-memory-pass.example.yaml](../../configs/overlays/model-memory-pass.example.yaml). Key table: [configs/README.md](../../configs/README.md). Status: built with doubles; no live call, no key read, no GPU.

## What it is

A specific-entity keyword with no approved knowledge record caps a generation job at `completed_unverified` (cap `identity_unreferenced`). The optional block `generation_pipeline.model_memory_pass` lets two or more configured models vouch for that entity from their own memory. If every configured confirmer answers `recognised` for every keyword on every candidate, that ONE cap is lifted and the job may pass with the exact label **"verified by model memory, no reference"** (`model_memory_pass.LABEL`). The label is carried in the stored record, `result`, `deliverable` and the judging report (counted apart in `FlowSummary.model_memory_cases`); it is never reference-verified evidence and is never pooled with it.

| Question | Answer |
|---|---|
| Default | None. The block is required in every full profile (decision 315); a missing block or field is refused. Every committed profile declares `mode: off` (QA fix, 2026-10-29), which asks nothing. |
| Which cap | Only `identity_unreferenced`. Another cap (any other reason, a negated entity, `reference_not_assignable`) keeps the job as it was; the pass does not run. `count_reseed` beside `mode: on` is refused at load. |
| Who confirms | Every entry of `confirmers` (floor `min_confirmers`, `2 <= n <= len`; never a K-of-N quorum). `local` leases the profile's VLM stage; `claude` books the role `model_memory_confirm` in the primary-arm window and ledger; `gemini` never attests (decision 475) and is refused at load. |
| Verdict | A closed JSON object: `recognised`, `not_recognised` or `unsure`. Anything unparseable, duplicate-keyed, oversize, off-schema, a refusal, a fault, a timeout or a served model other than the configured `model_id` never confirms. |
| Independence | Distinct `(provider_id, model_id)` pairs under NFKC-casefold; a collision is refused at load. `require_distinct_providers` (decision 514, committed `false`) additionally refuses two confirmers of one provider family. |
| Cloud | A `claude` confirmer needs `claude.enabled`, `policy.allow_cloud`, `sdk_max_retries: 0`, `model_id == claude.escalation.model_id` and a window whose `granted_roles` lists `model_memory_confirm`. The byte-pinned legacy windows (412, 429, 439, 451) never grant it: live use needs a NEW decision, its job manifest and the user's per-run go. |
| Budget | `max_calls_per_job` (null = unlimited, decision 457) caps candidates x keywords x confirmers; a job that would exceed it asks nothing and stays `completed_unverified`. |

## Where it acts

`generation_pipeline._model_memory_pass` runs once all other caps of the job are known and before `run.caps` is recorded and accepted: it removes only `IDENTITY_UNREFERENCED` from `run.caps`, so the acceptance gate and `_verdict_gate` (cap equality, `verdict_cap_mismatch`) read the waived cap set and need no special case. The waiver record (schema `model-memory-pass/1`) is bound to the job, each candidate sha256, each keyword and each confirmer's identity, verdict and reply hash (`record_sha256`). The waiver is job-level: every candidate must be confirmed.

- Resume: a stored record is replayed only after `record_is_bound` re-verifies it against the current profile, candidates and keywords (stored body equals the rebuilt body); a changed confirmer list, a tampered field or an unbound record is not kept and is not asked again: `confirm_model_memory` returns `None` and the job stays `completed_unverified`.
- Call ids: each cell's image is named `candidate-<index>-item-<position>` on the wire, and a Claude call id digests the texts and the image ids, so two identical keyword texts are two distinct, deterministic (resume-safe) calls. Identical candidates (equal sha256) are ineligible and ask nothing. The first dissent records `model_memory_not_recognised` (the unasked cells are not an incomplete plan).
- Correction cannot take over a waived pass: `_correction_pass_is_bound` is false when the waiver is set.
- Restored waits (terminal records): `record_is_intact` (job id, candidate sha256) must hold, else the job fails `MODEL_MEMORY_RECORD_INVALID`.
- Any exception in the stage is a `not_confirmed` record with a closed reason; the job is never failed by the pass and never passed by it.

## Limits stated plainly

- Aliases of one cloud model (two ids, one model) and a local gateway fronting a cloud model cannot be detected from a profile; `require_distinct_providers` does not claim to. Local `model_id` is compared with the model the service reports serving at run time, not at load.
- Model memory is recall, not evidence: two models can share one wrong belief. The label says so; the judging report counts these jobs apart and the user's verdict stays the quality gate.
- The six committed full profiles declare `mode: off` explicitly, so their serialized dumps and settings hashes moved once (intended). A partial overlay (every `configs/overlays/vast-*` file) inherits the block from its base and stays byte-identical. The example overlay carries `mode: "on"` (quoted: unquoted `on` is a YAML 1.1 boolean).

## Evidence

CPU tests with labelled doubles only: `test_model_memory_pass.py` (verdict grammar, independence, record binding, Hypothesis properties), `test_model_memory_stage.py` (call cap, timeout, served-model check, image bounds), `test_model_memory_config.py` (every required field, overrides, refusals, overlay), `test_model_memory_pipeline.py` (pass, dissent, fault, resume, forged record, other caps, correction), plus `test_judging_report.py` (label count). Hashed evidence scopes moved because `config.py` imports `model_memory_pass.py` (`images_edit_served_evidence`, `flux2_private_http`, `gemini_reference_smoke`, `qwen21_qualification` manifests). Not run: any live confirmer call (local or Claude), GPU, CI.

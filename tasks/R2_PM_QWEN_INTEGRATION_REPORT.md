# PM integration: reviewed Qwen early preflight

## Task brief

- **Task name:** Integrate the independently reviewed Qwen P3 candidate and reconcile later B3 changes.
- **Responsible role:** PM/integrator; independent Qwen QA already completed on the frozen source.
- **Task difficulty and assigned model:** Bounded integration, PM direct; no new agent for comment/diagnostic text corrections.
- **Reasoning effort and reason:** Inspect exact deltas and preserve unrelated approved documentation; no redesign of the accepted algorithm.
- **Preloaded skills:** `config-audit` and `handoff-report` read fully before this integration task.
- **Objective:** Bring the exact accepted runtime/test/profile changes into canonical source, correct two nonblocking text inaccuracies, and retain truthful combined gates before live use.
- **Current status:** `REVIEWING`, 2026-09-29. Qwen QA returned READY for CPU/source integration, not live/release. B3 remains a separate candidate awaiting independent security review.
- **What was already done:** PM verified 40/40 author/copy hashes against `.tmp/pm-continuation/qwen-p3-candidate.json`. Independent QA ran 47 tests/one Windows symlink skip, 255 cross-boundary tests, 127 registry/FLUX tests, a real-tokenizer/geometry/concurrency probe and static checks. Author's task records its separate tests/mutations. No new inference has occurred.
- **Scope and affected files:** Exactly the manifest's reviewed source/tests/configuration/docs, preserving later PM notes. PM additionally corrects stale v4 wording in `images_edit_capacity_one_qualification.py` and FLUX-only loader wording in `external_openai_services.py`; no behavior/threshold change. Central snapshot/status/plan and this report are PM-owned.
- **Expected output:** Integrated candidate with source hash correspondence, recorded text-only delta, targeted canonical regression/static evidence, later combined full-suite/coverage after B3 acceptance, complete audit/stale limitations and Git delivery.
- **Acceptance criteria:** No unrelated diff lost; reviewed source retained except declared text corrections; relevant tests pass; no claim that separate branch checks are combined acceptance. B3 review/integration and canonical full gates precede P4.
- **Constraints and security cautions:** Shared canonical `.venv`, local temp/cache, exact source origin; no real secret inspection, model/provider/GPU calls, install or old evidence rewriting. Preserve old reports and authorizations as stale. No force push or unrelated file staging.
- **What must not be repeated:** Do not infer external SGLang semantics, grant Qwen correction references from counter support, claim image success from CPU checks, or treat the author's known 13-report subset as a complete project-wide stale inventory.

### Configuration impact

The integrated change is exactly the reviewed Qwen task: explicit descriptor model/runtime/processor/algorithm identity; `max_prompt_tokens` and `condition_resolution`; project-local `prompt_tokenizer_path`; V06/character ceiling; existing sent-image geometry; v6 evidence/provider binding; CPU counter serialization with unchanged concurrency/lifecycle settings. Schema/profile/override evidence is the author and independent QA tables. Existing normal model/GPU/RAM/inference/timeout/lifecycle choices remain unchanged. PM's two text corrections add no operational setting/default; human-readable diagnostics and comments merely identify the already accepted model-neutral path and v6 evidence accurately.

## Completion and Configuration audit

Pending canonical application/checks. Do not treat this prepared report as acceptance of the integrated tree. The final row table must preserve one permitted literal class per row; scalar parser bounds and wire labels are separate rows.

## Handoff

- **Current status:** Qwen source accepted by independent QA; canonical integration and B3/security review remain.
- **What was already done:** Frozen manifest, separate QA branch and report; approved small PM text fixes identified.
- **What the next agent must do:** PM applies/reconciles the reviewed patch, runs integrated checks and records exact Git/source evidence, then handles the separately reviewed B3 merge and complete stale inventory.
- **What must not be repeated:** No stale report rebinding, hidden reference capability, credential disclosure, or premature live/release claim.

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

Completed 2026-10-01 by the Claude PM (Opus 5.5, direct work).

### Application to main

- All 40 author files were verified against the manifest (0 mismatches). 37 were copied unchanged.
- Main changed three of the files after base `490978c`: `docs/note/README.md`, `implementation-notes.md` and `tasks/R2_QWEN21_PREFLIGHT_TASK.md`.
  - These were merged three-way with `git merge-file`.
  - `docs/note/README.md`: the candidate's N047 row was kept, followed by main's N048 row.
  - `tasks/R2_QWEN21_PREFLIGHT_TASK.md`: the candidate's skills line was kept, with main's note that the PM required both complete reads.
  - `implementation-notes.md` merged cleanly and was normalized to LF.
  - No `src`, `tests` or `configs` drift existed between `490978c` and `3f10c3b`.
- PM text corrections, as planned:
  - `images_edit_capacity_one_qualification.py`: the module docstring now says v6.
  - `openai_images_prompt_token_counter`: the docstring and the missing-path diagnostic now name FLUX.2 Klein or Qwen-Image-2.1 and the matching contract field. The existing test still matches `requires prompt_tokenizer_path`.

### Canonical full suite: 32 stale tests outside the candidate

The first canonical full suite failed 28 tests, and 4 more failed in `test_wp12_b2d_settings.py`. All 32 encoded pre-P3 behavior. They were updated to the approved P3 design, and no runtime code changed. Details are in `implementation-notes.md` (2026-10-01).

- **Updated tests:** `test_wp12_b2b/b2c/b2d_settings.py`, `test_weellm_runtime_pin.py`, `test_images_edit_mock_contracts.py`, `test_images_edit_mock_isolation.py`, `test_config.py`, `test_config_preservation.py`, `test_editor_route_profiles.py` and `test_openai_images_production_and_geometry.py`.
- **New test-only files:**
  - `tests/support/tracked_profiles.py`: a registry of the intentionally noncomposable SGLang example, with its exact refusal.
  - `tests/unit/test_noncomposable_profiles.py`: proves that each registered profile still refuses for its recorded reason.
- **Retired coverage:** SGLang Qwen wire-level mock coverage, because no SGLang Qwen adapter configuration can exist. A refusal test replaces it, and the generic overlap and geometry checks moved to vLLM-Omni.

### Results (Windows, canonical `.venv`, offline flags, import origin asserted)

| Check | Result |
|---|---|
| Ruff lint and format | All checks passed; 361 files formatted |
| mypy | 150 source files, no issues |
| flake8 | No diagnostics |
| Full suite with coverage, Qwen and CI recovery merged | **5,074 passed, 29 skipped**, 87.61% coverage (gate 85%), 663 s |

### Not run

- Linux CI, which is read once after the batched push.
- The combined Qwen and B3 suite, because B3 is NOT READY and Attempt 2 is in progress.
- GPU, model and service requalification, and the stale inventory.

### Configuration audit

| Value or behavior | Configuration path | Validation | Example/profile | Override or failure test | Class |
|---|---|---|---|---|---|
| Qwen descriptor, budget, processor path, V06 and v6 evidence | As in the author's and QA's tables | Unchanged from the reviewed candidate | `configs/dev.yaml`, `configs/qwen-image-2-1.example.yaml` | Author/QA tables; the canonical full suite passes | configurable (unchanged) |
| Loader diagnostic text | none (human-readable message) | n/a | n/a | `test_the_runtime_guard_repeats_the_configuration_rule` | protocol-bound text, not a setting |
| Noncomposable-profile registry | `tests/support/tracked_profiles.py` | `test_noncomposable_profiles.py` | SGLang example | Refusal-reason test and exact path-matching test | test-only |

No operational value, default or runtime literal was added by the PM.

## Handoff

- **Current status:** `REVIEWING`. Qwen is integrated in the canonical working tree, and the full suite passes, but nothing is committed yet. B3 Attempt 2 is running.
- **What was already done:** Hash-verified application; semantic merge; the two text fixes; 32 stale-test updates; the noncomposable-profile registry; full suite, coverage and static checks all green.
- **What the next agent must do:** Integrate B3 after a READY re-review, then run the combined full suite. A cross-family GPT-6 Sol review of the PM integration diff, test-only adjustments included, happens before the batched push. Then complete the stale inventory.
- **What must not be repeated:** Do not reload the SGLang example expecting it to compose. Do not restore SGLang wire mocks without a qualified mapping. Do not treat CPU checks as image or live evidence.

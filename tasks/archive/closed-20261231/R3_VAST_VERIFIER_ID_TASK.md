> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 Vast verifier id (integration fix, VAST-VERIFIER-ID)

Role: Developer, Sonnet 5.5 (effort high). Worktree `r3-integration`. Merge of `r3-vast-ready-20261009` left staged, not committed. Provenance: PM decision pending user review (R-201, decision 185: the verifier is the selected VLM; one VLM per host).

## Cause
`RuntimeSettings.validate_verification_selection` required `verification.model_id == APPROVED_QWEN_MODEL_ID` (`qwen35-2b`), while `render_vast_profile` rewrote only the vision alias and descriptors to `qwen38-27b`.

## Change (class: host VLM identity has one source)
| File | Change |
|---|---|
| `src/image_correction/vast_host.py` | `render_vast_profile` also sets `verification.model_id` to the selected registry identity (`verification` block, key `model_id`). |
| `src/image_correction/config.py` | `qwen` verifier: `model_id` must be in `APPROVED_VLM_GGUF_IDENTITIES`; every `vlm` descriptor bound to the `vision` connection must equal `verification.model_id` (now also when alias == id, previously unchecked); alias != id still needs bound descriptors. |
| `tests/unit/test_vast_host.py` | 27B profile asserts verifier 27B; new: 2B default and 2B override verified by 2B, mismatched verifier vs descriptors refused, unregistered/filename-shaped id refused, diverging alias/descriptor refused. |
| `configs/README.md` | verification rule text updated. |

## Sweep of `APPROVED_QWEN_MODEL_ID` / `qwen35-2b`
| Place | Verdict |
|---|---|
| `config.py:922` `VisionSettings.model_alias` default; `:937-939` default paths | default of the committed 2B profile; profiles state the field explicitly. Unchanged (`artifact-bound` default). |
| `qwen_service.py:55` `QwenServerConfig.model_alias` default | launch default; the managed path passes `vision.model_alias` (`:870`). No identity check. Unchanged. |
| `model_artifacts.py:567,651` `model_id` parameters default | defaults of helpers; callers pass the id (Vast uses the registry). Unchanged. |
| `visual_composition.py:762,777,884`, `visual_verifier.py`, `verification_contracts.py`, `claude_visual_transport.py` | take `verification.model_id` as a `RegistryId`; no 2B pin. Unchanged. |
| `qwen_client.py:1347` | wire alias only (`vision.model_alias`). Unchanged. |
| Prompt contracts, evidence binding | no `qwen35-2b` literal in `src/prompts/contracts`. |

## Checks
- Pinned digests: none changed (no failing digest test); no recomputation needed.
- 770 passed, 3 skipped (`test_vast_host`, `_runtime`, `test_config*`, `test_vlm_selection*`, `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden`, `test_runtime_pins`, `test_r3_integration_union`). Skips: symlinks unavailable, process groups need Linux.
- `ruff format --check`: 3 files already formatted; `ruff check`: All checks passed; `mypy` (config.py, vast_host.py): no issues.
- `not_run`: `test_vast_kit*`, full suite (CI canonical), mutants (changed lines covered by the four refusal tests).

## Configuration audit
| Value | Path | Validation | Example/profile | Test | Literal class |
|---|---|---|---|---|---|
| verifier id | `verification.model_id` | registry membership plus bound-descriptor equality | `configs/dev.yaml` (2B), rendered Vast profile (27B) | 2B/27B accept; mismatch, unregistered, filename-shaped refused | `artifact-bound` (registry) |

Current status: fix done, staged by `git add` only. Done: code, tests, README. Next agent: PM commits the merge. Do not repeat: the broad verifier sweep above.

## Attempt 2 (Sonnet 5.5, effort high): review F1 (P2, id-only comparison)
Class: an id string was compared with id strings and never with the served artifact. Fix: the verifier id is bound to the registry artifact the `vision` connection declares.

| File | Change |
|---|---|
| `src/image_correction/vlm_selection.py` | `require_vision_registry_identity(vision, model_id)`: every declared repository, revision, GGUF/projector filename and SHA-256 must equal the `APPROVED_VLM_GGUF_IDENTITIES` entry (`None` = undeclared, as in `require_supported`; managed connections always declare). A safetensors connection is already pinned to the 2B repo revision, so only `qwen35-2b` binds. New context key `DERIVED_ROLE_CONNECTION_CONTEXT`; `role_settings` passes it when it swaps in a role connection. |
| `src/image_correction/config.py` | `validate_verification_selection` (qwen): runs the registry check, and `descriptor.require_supported(vision)` for each GGUF descriptor bound to `vision`. Both are skipped only under the derived-role context (the swapped `vision` is not the verifier's connection; the source profile was validated in full). |
| `tests/unit/test_vast_host.py` | 2B-served labelled 27B and 27B-served labelled 2B refused (with loading controls); each of repository, revision, GGUF sha, projector sha refused; foreign descriptor hash refused; safetensors connection binds only 2B; forged vision refused at the verifier stage. |
| `configs/README.md` | verification rule describes artifact binding. |

Decisions and limits:
- **Verifier stage** has no own check: `role_settings` revalidates the source JSON as `RuntimeSettings`, which now includes the registry check, so no stage skips it. A separate stage call was dead code (mutant survived), removed. Proof: the forged-vision test.
- **vLLM/SGLang examples** (`vlm-vllm`, `vlm-sglang`) keep loading: their safetensors descriptors are structural only and every role call already refuses them; `require_supported` at load covers GGUF connections. Residual (PM decision pending user review): those descriptors are not artifact-qualified at load.
- **External GGUF connection with `null` artifact fields** (`external-qwen`, `vlm-llamacpp` examples) is an unverifiable configured expectation, as for descriptors. Not a pass of identity: the served model is not inspected.
- **Sweep of other roles:** planner and prompt enhancer already run `require_supported` at the role stage (connection from `vision` or `vlm.connections`); non-vision connections are validated there, not at load. No other id-only comparison found (`reviewed_ledger`, `requirement_planner`, `reviewed_*` compare recorded ids with `configured_planner_identity`, which derives from the descriptor that passed `require_supported`).

Checks: `ruff format --check`: 3 files already formatted; `ruff check`: All checks passed; `mypy` (config.py, vlm_selection.py): no issues. `test_vast_host*`, `test_config*`, `test_vlm_selection*`, `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden` (`-n 2`): 747 passed, 3 skipped (symlinks; Linux process groups). Mutants (copied tree, focused tests): M1 drop load registry check, M2 skip GGUF sha, M3 drop `require_supported`, M4 safetensors any id, M5 derived always true: all killed (M3, M4 and the stage-call mutant first survived; tests added, stage call removed). `not_run`: `test_vast_kit*`, full suite (CI canonical).

Configuration audit: `verification.model_id` row unchanged in class (`artifact-bound`); validation now registry membership, vision artifact equality, bound-descriptor support; refusal tests above; 2B (`dev.yaml`) and rendered 27B profiles load.

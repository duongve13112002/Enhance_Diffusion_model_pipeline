> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 Vast verifier id, attempt 2: delta review (Claude Opus 5.5, effort medium)

Sole reviewer (decision 243). I did not write this fix. Scope: `require_vision_registry_identity` (`vlm_selection.py:62-89`), the load check (`config.py:6387-6402`), the removed verifier-stage call and the new derived-role context (`vlm_selection.py:333-385`), the new tests (`tests/unit/test_vast_host.py:628-737`) and `configs/README.md`.

## Verdict: ACCEPT (no P0-P2)

F1 is fixed as a class for every connection that declares an artifact. A managed or declared GGUF connection is bound to the registry entry of `verification.model_id`. Bound GGUF descriptors pass `require_supported` at load. The verifier stage revalidates the source profile in full, so no stage path skips the check.

## F1 class check
| Case | Result | Evidence |
|---|---|---|
| a1 P1: id-only relabel 2B->27B and 27B->2B (descriptor `model_id` plus verifier) | refused at load | probe `test_a1_p1_id_only_relabel_now_refused` |
| Full label relabel (family, variant, hashes, ids), both directions | refused | tracked `test_verifier_and_descriptors_relabelled_...` |
| One field: repository, revision, GGUF sha, projector sha | refused | tracked parametrized test |
| One field: `gguf_filename` | refused | probe. `mmproj_filename` is `mmproj-F16.gguf` for both models, so changing it is not an identity change. |
| No `vlm` section: alias and verifier relabelled over the other model's artifacts | refused (`differs_from_registry`) | probe (both directions) |
| Verifier stage, forged settings, `vlm_source_config_json=None` | refused: the dump is revalidated (`differs_from_registry`) | probe (a) |
| Verifier stage, valid source JSON, forged current connection | refused (`resolved_role_connection_mutation`) | probe (b) |
| Derived context reachable from a profile | no: only `role_settings` (`vlm_selection.py:384`) passes a validation context to `RuntimeSettings`. Derived settings swap only the vision connection of a role call. The verifier always takes `source_settings.require_vision()` from the fully validated source (`:339`). | grep of `context=` in `src` |
| Every verifier client path goes through `role_settings` | yes: `visual_composition.py:834,842` -> `qwen_client_config_from_settings` -> `role_settings` (`qwen_client.py:1322`) | code read |
| dev 2B and rendered 27B profiles load | yes | tracked `test_verifier_is_the_selected_vlm_...`, delta run |

## Stated limits
- **Safetensors (vLLM, SGLang):** the connection validator pins the repository and revision to Qwen3.5-2B (`config.py:1061-1065`). The registry check accepts only `qwen35-2b` there, and a 27B label is refused (tracked test). Result: fails closed. The structural descriptors are the recorded residual.
- **External GGUF:** this limit holds whenever the connection is external, not only for some fields. `config.py:1198-1202` forbids an external GGUF connection from declaring any artifact field, so `require_vision_registry_identity` never binds one. Probe: `external-qwen` and `vlm-llamacpp` relabelled to 27B (alias, verifier and descriptors) load. This was already true before the change (HEAD recorded any external verifier as `qwen35-2b`), and the task file states the limit. It is not a new wrong result from this delta, so it does not block. See N1 and N2.

## Findings
None blocking.

Non-blocking notes (P3 or residual, PM to fix in docs or record):
- **N1 (docs, P3):** `configs/README.md` says "an external connection may leave a field `null`". In fact an external GGUF connection *must* leave all of them null, so its verifier identity is always a configured expectation and is never bound to an artifact. Suggested text: "an external GGUF connection declares no artifact fields; its verifier id is a configured expectation, not an artifact binding".
- **N2 (residual, pre-existing):** the verifier evidence (`VisualVerifierSettings`, `visual_composition.py:772-782`) records `verifier_model_id` without an `identity_source` label. Role calls record `configured_external_expectation` (`vlm_selection.py:401-404`). For an external verifier, the evidence therefore does not show that the id is unverified. This is outside the delta: record it as a residual or a separate task.
- **N3 (test gap, P3):** mutant MC survived. MC restricts the registry check to profiles with a `vlm` section. No tracked test loads a profile without `vlm`, while my probe catches the mutant. Runtime impact is nil today because `role_settings` refuses `role_selection_not_configured` before any verifier call (`vlm_selection.py:330-331`). Suggested fix: promote the probe `test_no_vlm_section_alias_and_verifier_relabelled` to a tracked test.

## Tests and mutants
| Check | Result |
|---|---|
| `int_delta_tests.ps1`: `test_vast_host*`, `test_config*`, `test_vlm_selection*` (`-n 2`) | 730 passed, 3 skipped (no symlinks; Linux process groups) |
| Probes `.tmp/vast-verifier-a2-review/probe/test_probe_a2.py` | 8 passed (above). External relabels accepted, as stated in the limit. |
| MA: drop `context={DERIVED_ROLE_CONNECTION_CONTEXT: True}` in `role_settings` | killed (`test_role_specific_external_connection_and_source_config_are_independent`) |
| MC: registry check only when `self.vlm is not None` | **survived** (N3) |
| Both copies: `test_linux_gpu_dependency_pins_...` failed | environmental: `requirements-sam3-cu130.txt` is outside the copy allowlist. Not a mutant result. |
| ruff, mypy | `not_run`: no suspicion (decision 111); the author reported them clean |
| `test_vast_kit*`, full suite | `not_run`: outside scope; CI is canonical |

## Coverage
| Dimension | Result |
|---|---|
| Correctness of the artifact binding | no finding |
| Class closure: both directions, single fields, no-`vlm` profile | no finding (N3 is a test gap) |
| Stage paths: verifier, derived role, forged settings | no finding |
| Stated limits: safetensors, external GGUF | safetensors fails closed; external is an expectation, truthful in the task file, N1 for README, N2 for evidence |
| Edge cases: shared projector filename, unregistered id | no finding |
| Security and secrets | no finding; no secret paths touched |
| Configuration audit row | consistent with the code |
| Lifecycle | not applicable (validation only) |
| Docs | N1 |

Scratch: mutant trees, basetemps and `.tmp/pm-int/bt` deleted. The probe file is kept as cited evidence.

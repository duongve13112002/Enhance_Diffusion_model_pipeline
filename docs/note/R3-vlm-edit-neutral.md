# Provider-neutral edit permission, window and attesting verifier (decisions 526-528)

Task: [R3_VLM_EDIT_NEUTRAL_TASK.md](../../tasks/R3_VLM_EDIT_NEUTRAL_TASK.md). Requirements R-261, R-262, R-263; decisions 412, 429, 454, 457, 502, 526, 527, 528. Code: `src/image_correction/provider_windows.py`, `edit_arm_verifier.py`. Verification: CPU tests with labelled doubles only (`test_provider_windows`, `test_edit_window_profiles`, `test_edit_arm_verifier`, `test_edit_arm_binding`); no live call, key read, GPU or paid run.

## What changed

| Question | Answer |
|---|---|
| Who may open `allow_cloud` on an edit plan | Any provider whose profile window is declared, ledgered and grants the role the surface uses. `edit_cloud_refusal(settings)` returns `None` or one closed reason: `cloud_policy_off`, `merged_step_off`, `no_window`, `edit_provider_unsupported`, `edit_verifier_not_granted`, `hosted_surface_not_ledgered`, `profile_unreadable`. The driver prints the reason as `detail` beside `plan_cloud_edit_unsupported`. A purely local profile has no window and is `no_window`. |
| Provider table | `EDIT_ADAPTER_ROLES` maps the neutral roles `edit_planner` / `edit_verifier` to the stored role of each provider. Claude: `merged_vlm_primary` / `verification_primary`. Gemini has an empty row: any edit use of it is `edit_provider_unsupported` (closed). Its adapters are a later task (T-GEMINI-EDIT-VLM). A provider without a row, a misspelt id or a `str` subclass is refused; there is no fallback between providers. |
| Verifier spend | The edit verifier is booked as `verification_primary` with purpose `escalation` in the same window as the planner (no new number, no `evaluation` spend). The job must be in the arm manifest with mode `edit`; else `UnregisteredEditTransport` refuses before the ledger (`arm_job_not_registered`). Planner and verifier key the manifest by the same digest, sha256 of the UTF-8 original prompt (tested through the real edit-driver path). |
| Spent window | A ceiling that admitted nothing (`window_exhausted`) leaves the edit **unverified**: `needs_review` with `visual_verification_missing` + `window_exhausted`, never a pass, never a local fallback. Any other ledger error (settlement after a send, tamper) stays a failed verification. Generation keeps its own failure codes. |
| Legacy windows | The four byte-pinned windows (412, 429, 439, 451) fill their `granted_roles` in the loader. They never grant the edit verifier (it did not exist when they were authorized); the edit planner under them is unchanged (decision 429). A new window lists its roles in the profile (`granted_roles`, with `verification_primary` for a Claude verifier). PM decision pending user review: the load-time check that a listed placement verifier differs from the arm model applies to non-legacy windows only; for the four legacy stacks the run-time placement judgement (decision 502) refuses that pairing. |
| Same model plans and attests | Decision 528: with `verification.independence_scope: trust_all` (every committed profile) the configured VLM may plan and attest an ordinary edit; the relation is `same_model`, trusted by the profile's choice and never labelled independent. [`edit-attest-different-model.example.yaml`](../../configs/overlays/edit-attest-different-model.example.yaml) sets `independence_scope: model`, so a same-model verifier is untrusted and cannot attest (`provider` is stricter). Automatic placement is not affected: it always refuses the placing model as its verifier (decision 502). |

## Haiku-arm compatibility

`claude_call_ledger.py`, `arm_window_store.py`, `claude_arm_manifest.py` and `call_limits.py` are byte-identical to the base (sha256 pinned in `test_edit_arm_verifier`); stored literals (`merged_vlm_primary`, `verification_primary`, `primary_vlm_route`, `claude-api`, the manifest schema ids) are unchanged, and a plan+edit+verify cycle on a ledger with old rows leaves those rows and the witness identity untouched.

## Known limits

- The evaluation-purpose Claude verifier (`claude.roles.verification`) is kept apart from a declared window only by the loader (`claude_verifier_beside_primary_arm`); a settings object built without validation is not re-checked at run time. Residual, loader path closed.
- No non-Haiku explicit edit-window example overlay ships: it needs a new authorizing decision and a v2 job manifest with its sha. The test profiles build such a window in code.
- Gemini edit planning and attestation: `edit_provider_unsupported` until its transport exists.

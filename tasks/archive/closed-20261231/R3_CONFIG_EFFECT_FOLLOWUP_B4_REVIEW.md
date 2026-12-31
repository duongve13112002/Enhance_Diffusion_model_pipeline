> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CONFIG-EFFECT-FOLLOWUP Batch 4 review (Claude, fresh reviewer 1 of 2)

Scope: commit `777dd4ab` against `388e2acf`, Batch 4 delta only (single pass, decision 112). Model: Claude Opus 5.5 (`claude-opus-5-5`); effort is not stated to me, so none is claimed.

**Verdict: ACCEPT.** No P0-P2. Four P3s (nonblocking).

## Step 0 (read-only role; continued without approval)

- Unknowns: does any removed `Literal` gate now admit a value it refused before? Do the four schema-pin guards sit on the real call path? Which digests and projections bind the removed keys?
- Plan: read the diff; run behavioural probes on base and head over the same inputs (base `src`/`configs` rebuilt with `git show` under `.tmp/r3-review/cfgb4/`); run the changed tests once through the limiter; run 3 reviewer mutants; check the docs.
- Finish line: every check item in the brief has a coverage row, every finding has evidence, and a verdict is given.

## Findings

| ID | Sev | Finding |
|---|---|---|
| F1 | P3 | `ClaudeEscalationController.model_id` changes only the label: the request still sends `claude.model_id`, and nothing in the controller refuses divergence |
| F2 | P3 | The license gate has no test for trailing whitespace or Unicode look-alikes (reviewer mutant R1 survives) |
| F3 | P3 | `OFFLINE_ARTIFACT_LOADING` is cited as the offline invariant, but no loader reads it |
| F4 | P3 | The digest-effect list misses the VLM `connection_sha256` and the WP8 planning digest (both fail closed) |

### F1 (P3, reasoned plus test evidence): controller `model_id` is a label, not the call's model

- Where: `src/image_correction/claude_escalation.py:70-72` now returns `self._settings.model_id` (`claude.escalation.model_id`). The request body still uses `self.settings.model_id` (`claude.model_id`, `claude_client.py:619`), and so does the response-model check (`claude_client.py:809`, `:940`). Consumers of `controller.model_id`: `claude_requirement_provider.py:124` (descriptor), `claude_count_route.py:175`, `claude_visual_transport.py:305`, `generation_verification_escalation.py:72`, `claude_escalation.py:232`.
- Input: `tests/unit/test_claude_escalation.py:1123-1138` reassigns `transport.settings` to a copy whose escalation `model_id` is `claude-escalation-only`.
- Observed: the controller reports `claude-escalation-only`, but the client would send `claude.model_id`. The test asserts exactly this split.
- Expected: either the controller names the model it actually sends, or it refuses divergence.
- Impact: none on a validated path. `ClaudeStageClient.__init__` revalidates (`claude_client.py:529`), `coherent_profile` refuses divergence while escalation is enabled (`claude_settings.py:483`), and the controller exists only when escalation is enabled. So "impossible", not "refused". The PM's Q5 default ("the escalation path reads its own model_id") is met for labels only.
- Minimal fix: in `ClaudeEscalationController.__init__`, raise `ClaudeSetupError` when `client.settings.model_id != client.settings.escalation.model_id`, and turn the test into a refusal test.
- Bug class: identity binding (the label and the request come from different sources). Siblings probed: count route and visual transport compare `verifier_model_id` (the client's) with `controller.model_id`. Under divergence they would now refuse, which is fail-closed. No silent pass was found.
- Reviewer mutant R2 (revert to the client read) is killed only by the new divergence-label test.

### F2 (P3, reproduced): license gate lacks trailing-whitespace and Unicode refusal tests

- Where: `config.py:3532-3536` compares exactly (correct). Tests: `test_config_effect_gates.py:252-271` covers None, a foreign name and the variant. `test_h200_profile.py:250` covers None, empty, foreign, upper case and a leading space.
- Probe (`probe.py`/`probe2.py`, base vs head): the accept/refuse sets are identical. Only the exact string is admitted for 9B, and only `None` for 4B, `operator-declared` and `qwen-image-2.1`. Refused forms: leading space, trailing space, trailing `\n`, NBSP, ZWSP, en dash, U+2011, fullwidth `f`, upper case, empty, bytes. **No newly accepted value.**
- Mutant R1 (`acknowledgement.rstrip()` before the compare, on a scratch copy): `test_config_effect_gates.py -k license` plus `test_h200_profile.py -k license` gave 4 passed. **Survived.** A future stripping regression would admit `"flux-non-commercial-license "`, which the old `Literal` refused.
- This also answers the brief's M9 question: yes, a focused test is missing. M9 (strip) is killed only through the leading-space case in `test_h200_profile`.
- Minimal fix: add trailing-space, `\n`, NBSP and en-dash cases to `test_the_openai_images_binding_gates_the_model_license`.
- Bug class: Unicode and spelling normalisation of an authorization string.

### F3 (P3, reasoned): `OFFLINE_ARTIFACT_LOADING` is an evidence constant, not the enforcement point

- Where: `config.py:154-158`. It is read only by `managed_service_server.py:644` (digest re-emit) and `cli.py:944` (bootstrap report).
- Offline loading is actually enforced by literals at the loader call sites: `sam3_adapter.py:74,102,155`, `editor_safetensors.py:530,934`, `local_editor.py:532`, `qwen21_component_mapping.py:356`.
- Docs say "safety-bound in source (`config.OFFLINE_ARTIFACT_LOADING`)" (N067 rows 2.2 and 8.4; `configs/README.md:127`). If someone flipped the constant, evidence would record `false` while loading stayed offline, and the reverse also holds.
- Impact: no wrong result today. Behaviour is unchanged, because the removed `sam3_artifacts.py`/`sam3_parity.py` checks tested an always-true value.
- Minimal fix: say in the constant's comment and in N067 that the loaders hard-wire `local_files_only=True` and that this mapping only records it in evidence. Alternatively, have the SAM 3 adapter read the constant.
- Siblings: `LISTENER_SERVER_WORKERS` is wired at all four `run_listener` call sites (`correction_production.py:1327`, `dino_server.py:417`, `managed_service_server.py:477`, `vlm_gateway.py:612`) and in the digest (`:671`). That one is clean.

### F4 (P3, reasoned): digest-effect inventory is incomplete (every effect fails closed)

- The task (`R3_CONFIG_EFFECT_FOLLOWUP_TASK.md:134`) names `generation_listener_digest`, `runtime_config_sha256`, `edit_evidence_projection` and `runtime_settings_identity_payload`. It omits these:
  - `vlm_selection.connection_payload` / `connection_sha256` (`vlm_selection.py:295-298,418`). It dumps `vision.service`, which no longer has `server_workers`. `validate_role_call_identity` (`:430`) would refuse a connection captured before Batch 4 ("Extra inputs").
  - `wp8_evaluation.py:1030-1037`, the planning digest over the `vision` and `segmentation` dumps.
- Recorded served reports: the 12 `images-edit-qualification.json` files under the main checkout's `runs/r3-gpu/` still carry `local_files_only`/`offline_only_startup`. `validate_served_report` refuses them at `images_edit_served_evidence.py:887` (and `:816` in B3 mode). They already carried the Batch 1-3 keys `mask_white_means_edit`/`flux_reference_ceiling`, so this break predates Batch 4.
- Nothing silently passes. Each removed key had one value, so dropping it from both sides cannot make a different configuration compare equal.
- Minimal fix: add the two digests to the "Digest effects" line, so the PM re-binds them at integration.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Pixel integrity, all input forms | Clean. True, "true", 1, 0, 1.0, None, "false", bytes, "yes", YAML true/yes/on/'true'/1, JSON true/"true"/1/0/null: refused in base and head for both owners and both fields. Only the error type changes (`value_error` to `bool_type`) | `probe.py` base vs head diff |
| Pixel integrity, bypass forms | Same as base. `model_copy(update=)` and `model_construct` bypass in both (pydantic). The two production `model_copy` calls update fixed other keys only (`correction_runtime.py:438`, `wp8_evaluation.py:1288`). Request policy is validated by the contract | grep, probe |
| Pixel integrity, bytes | Default dump identical. The owners' JSON schema loses `const: false`, but it is not published (`openapi_url=None`), and no model-facing schema embeds it (AuditPlan, planner, enhancement, verifier, structural, receipt digests unchanged) | `probe2.py` |
| License gate | Clean (no newly accepted value); test gap F2 | probes, mutant R1 |
| `approved_model_ids`, `max_calls_per_key_per_day`, `host_class`/`host_scope` | Clean. No source change, only reclassification. The named validators and tests exist and assert refusals (`test_claude_config.py:217`, `test_claude_escalation.py:507`, `test_generation_registry.py:327`) | read |
| `ClaudeEscalation.model_id` | Divergence impossible on the validated path; label-only wiring, F1 | read, mutant R2 |
| Schema pins plus guards | Clean. Each is a wire or section-10 marker; vendor and model choice stay with `vision.runtime` and the registry. Guards sit on the client-config path (`qwen_client.py:1328`, `external_openai_services.py:292`, `sam3_adapter.py:592`) | read, tests |
| Removed safety pins | Clean. Every reader uses the constant. `retry_ambiguous_outcomes=False` is still refused if true by the coordinator and both routes (`candidate_coordinator.py:418`, `gemini_correction_route.py:279`, `openai_images_correction_route.py:476`). Recovery is independent of the removed key (`correction_jobs.py:2974`). Old keys are refused by name (parametrized test). No remaining `server_workers` reader outside the knowledge block | grep, tests |
| Evidence binding | `generation_listener_digest` golden passes, and `json_digest` sorts keys. 9 goldens re-pinned with the old digests recorded. F4 | tests, read |
| Untouched areas | Knowledge `server_workers` (`config.py:4828`, `5019`) and `Retrieval.backend_extension_policy` kept; `model_runtime.py` not in the diff | diff stat, grep |
| Audit rows and literal classes | Allowlist rows match the outcome table. `LISTENER_SERVER_WORKERS` and `OFFLINE_ARTIFACT_LOADING` are classified `safety-bound`; the three guards `protocol-bound` | allowlist diff |
| Mutants | Author's M1-M10 are meaningful; M9 gap is F2. Reviewer R1 survived, R2 and R3 (contracts pixel gate checks one field) were killed | scratch runs |
| Docs | `configs/README.md:127,401`, `contracts/DATA_MODEL.md:24-25`, N067 2.2/7.8/8.4/9.3 and N068 S8 match the code (F3 wording aside) | grep |
| Lifecycle, secrets | No server started; `.secrets/` not touched | — |

## Commands and checks

- Tests (once, via `test_slot.py`, `-n 2`, basetemp under scratch): 14 files (effect trio, contracts, claude escalation, external OpenAI services, generation registry, correction production, precision fix1, golden, image generation fix round, cli, candidate coordinator, h200 profile): **982 passed, 2 failed**. The 2 failures are `test_image_generation_fix_round::test_smoke_distinct_seed_groups_httpx2_and_arbitrary_failure_marker[False|True]`, which the brief lists as failing on HEAD; not chased.
- Mutants (scratch copies; focused tests only): R1 survived; R2 and R3 killed.
- `not_run`:
  - Ruff and mypy: no concrete suspicion (decision 111).
  - Full suite: worktree rule.
  - Hypothesis explore: no parser change.
  - GPU and network: out of scope.
- `recall.py search` queries (after `build`):
  - "model_license_acknowledgement restricted license" (1 hit, N030 9B license)
  - "server_workers single process safety"
  - "retry_ambiguous_outcomes paid re-send"
  - "recovery_policy auto-resume"
  - "ClaudeEscalation model_id equality 316"
  - "host_class host_scope vast refusal"
  - The last five returned no hits.
- Scratch `.tmp/r3-review/cfgb4/` deleted after this report.

## AUTO PROGRESS 2026-10-15T12:50:29+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-config-followup):
  - `## r3-config-followup-20261015`
  - `?? tasks/R3_CONFIG_EFFECT_FOLLOWUP_B4_REVIEW.md`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-config-followup/tasks/R3_CONFIG_EFFECT_FOLLOWUP_B4_REVIEW.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-config-followup/.tmp/r3-review/cfgb4/mutant.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-config-followup/.tmp/r3-review/cfgb4/probe2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-config-followup/.tmp/r3-review/cfgb4/probe.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-config-followup/.tmp/r3-review/cfgb4/mkbase.py`
- last assistant text: No blocking defects found. Writing the review file, then cleaning up the scratch directory.

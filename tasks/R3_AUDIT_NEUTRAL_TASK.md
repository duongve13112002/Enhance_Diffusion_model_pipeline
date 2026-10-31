# T-AUDIT-NEUTRAL: provider-neutral audit stage (decision 555)

R-IDs: R-261, R-236, R-262. Kind: feature (high-risk: evidence binding, authorization). Base `85ee18ea`, branch `r3-audit-neutral`.

## User words

- Decision 454 (2026-10-22): "Vlm ở đây là cả google gemini claude và local model deploy bằng (vllm hay sglang,... Mien sao tuân thủ openai compiable)": every VLM stage picks Gemini, Claude or any OpenAI-compatible local deployment by admin config.
- 2026-10-31: "Ủa tui nhớ là cho chọn vlm mà ta sao chặn haiku /gemini vậy", then "chọn option A2" (decision 555).
- Memory rule (user): "test 2B; if not OK -> Haiku, including verification".

## Problem (evidence)

- Demo 2 edit9 (`runs/r3-smoke517-edit9/smoke517-edit9/edit-vn-02/terminal.json`): the Haiku planner succeeded; the local Qwen 3.5-2B audit (`UD-Q2_K_XL`) failed validation twice (`audit_error:response_validation_failed`), so no mask (`editor_mask_required`) and no image.
- The audit reply text is not kept: `runs/vlm-evidence/smoke517-edit9-edit-vn-02-d6b35e034776/audit_plan-*.json` hold only `content_sha256`. `qwen_client.py:844-867` raises `response_validation_failed` without the validation detail.
- `config.py:11582-11585` refuses `claude.roles.audit.enabled` ("Claude audit is unsupported until a provider-neutral audit receipt exists"). `requirement_runtime.py:468-478` already builds `ClaudeAuditService`. There is no Gemini audit path. `config.py:12048-12049` (automatic_count_removal) and `config.py:12195-12197` (editor-placed ADD) require the Qwen audit.
- Decision 454 was archived as applied on the Gemini provider alone (`tasks/archive/DECISIONS_INDEX-applied-20261023.md` row 454).

## Scope

1. The audit stage selects its provider by validated config: OpenAI-compatible (local Qwen / vLLM / SGLang / llama.cpp, as today), Claude, Gemini. No Haiku-only path, no behaviour named after a model (memory "VLM features provider-neutral").
2. One provider-neutral audit receipt that every consumer (review bundle, operator review, reviewed authorizations, correction gate, region replan, auto references) verifies the same way, binding provider, model identity, prompt revision, request and response hashes, and the raw response artifact. Existing Qwen receipts and evidence stay valid or are migrated explicitly (state which in Step 0).
3. Capture of an invalid audit reply (any provider), like the decision-551 planner capture: config switch, project-local directory, bounded size, no credentials, the specific validation code and location. `response_validation_failed` gains the specific code.
4. Verification stage: confirm Claude and Gemini can be selected (Step 0 table); fix only if the gap is small, else list it.
5. Features that need the observation-first audit (automatic count removal, editor-placed ADD, placement planning): either work with every provider, or refuse clearly at config load naming the provider. Step 0 states which, with the cost.
6. Paid-call accounting: Claude audit calls count in the Claude ledger (role `audit`); Gemini audit calls in the Gemini ledger; budgets are profile values (decision 457), never source constants.

## Step 0 must include

- A table: every VLM stage (planner, audit, verification, count, prompt enhancement, concept select, reference verify, model memory confirm, edit planner/verifier) x provider family (OpenAI-compatible, Claude, Gemini): loads / refused (file:line) / missing.
- The receipt design and every consumer that must change.
- Committed profiles and overlays to change; digest-pinned or FLUX-scoped files touched (requal needed?).

## Out of scope

- Live or paid calls (the PM runs demo 2 after merge: <= 6 Haiku calls, decision 555). No `*.local.yaml` edits. No GPU.

## Notes

- PM will run demo 2 after merge with the audit on Claude in the local demo profile only.

# Step 0 (decision 336; no code edited yet; awaiting PM go)

Evidence below is source inspection in the worktree at base `85ee18ea` (no network, no calls). Installed: `anthropic` 1.12.1, `google-genai` 2.23.0 (`.venv` metadata). Rows marked "grep" were located by search, not read in depth.

## 1. Unknowns and failure modes

- **Correction to the Problem section.** The failing Qwen replies ARE kept: `runs/r3-smoke517-edit9/.../edit-vn-02/correction/vlm/audit_plan-01-d9072363eb20618d.txt` and `audit_plan-02-38116e31aa2e138e.txt` exist (`QwenAuditService._persist_raw_responses_redacted`, `audit_service.py:1105-1125`, runs on the `QwenClientError` path at `:551-555`). What is missing is the validation code and location: `qwen_client.py:857-861` raises `response_validation_failed` with a fixed message. Scope item 3 therefore adds the specific code/location and a single capture directory for every provider, not the reply text for Qwen alone.
- **Whole review chain is Qwen-named.** `PlannerEvidenceSource.QWEN_LIVE` (`evaluation_replay.py:24`), `ReviewedPlanSource.QWEN_LIVE_PARENT` (`reviewed_plan_lineage.py:48,58-61`), `LOCAL_PLANNER_PROVIDER_ID` (`correction_review_operator.py:1443-1445`), `type(self._auditor) is QwenAuditService` (`correction_gate.py:664-667,1116`) and `configured_planner_identity` (`vlm_selection.py:549`) decide who may author a reviewable plan. A neutral receipt that only the producer emits would be refused by every consumer; the failure mode is a half-neutral chain.
- **Evidence-bound modules.** `audit_service`, `correction_gate`, `correction_runtime`, `evaluation_replay`, `observation_audit`, `orchestration`, `qwen_service` are in `NEWLY_SCOPED` (`test_evidence_hash_scopes.py:172-199`) and `correction_review_operator` in the top-scope list (`:151`); editing them moves hashed implementation scopes, so evidence bound to the old bytes goes stale (same as the 551 precedent).
- **Digest pins move.** A new required key moves every resolved-profile digest (`test_object_fit_config.py:94-117`, `test_call_limit_null.py:801-826,1416-1442`, `test_auto_reference_off_golden.py`), including the 412/429/439/451 run-window profiles. Precedent: the 551 `schema_failure_capture` leaf moved them (`test_object_fit_config.py:91`).
- **Multi-call audit.** Observation-first is two calls (observe, then edit proposals; `claude_audit.py:132,153`). The Qwen receipt binds only the last reply (`audit_service.py:1055-1076`). A neutral receipt that binds one reply would leave the other call unbound.
- **Claude wiring is only a skeleton.** `ClaudeAuditService.audit` raises unconditionally after the EXIF check (`claude_audit.py:96-99`); `ClaudeStageClient.complete` refuses role `audit` (`claude_client.py:804-807`); config refuses the flag (`config.py:11582-11585`). `_execute` (`:105-206`) is untested live code; it never sets `editor_placed`, has no repair, and its `_persist` writes `claude-audit-*.txt` rather than the `vlm/<stage>-NN-<sha>.txt` layout the operator verifier checks (`correction_review_operator.py:3262-3269`).
- **Capture leak surface.** A reply is model text about the user's prompt; capture must reuse the 551 rules (opt-in, `runs/` only, `xb`, link re-resolve after mkdir, never header/key/request). The planner classifier (`classify_planner_validation_error`, `claude_client.py:948-952`) is planner-payload specific; the audit needs its own safe classifier (no input values, bounded locations).
- **Other:** `AuditExecutionError` text says "Qwen" (`audit_service.py:102`); ledger role `audit` and `claude.ledger.role_limits.audit` already exist (`claude_settings.py:327-331`); Gemini has no `audit` stage (`gemini_vlm_settings.py:41`).

## 2. Questions (ranked; proposed answer first)

1. **Which audit-dependent features support every provider, which refuse at load?** Proposal: *support* editor-placed ADD (no extra call: context flag + `assemble_audit_plan(editor_placed=True)`); *refuse at config load, naming the provider*: placement planning (`_place_missing_objects`, `replan_placement`: 8 Qwen-only consumers), automatic count removal (`select_count_removal` is a third, Qwen-only call, `config.py:12048`), region re-plan (`replan_region`) and auto-reference placement receipts (`auto_reference_stage.py:475`). Each refusal is a follow-up task, not a hidden gap. Cost of supporting all: roughly doubles the change (5 more methods, 2 more call kinds).
2. **Receipt slot and Qwen migration.** Proposal: no migration. Local audits keep writing `qwen-audit-execution-v1` into `qwen_live_receipt` byte-for-byte; Claude/Gemini write a new `audit-execution-v2` into a new optional `audit_receipt` slot (omitted when None, so old bundles keep their digests). Exactly one slot may be set. Every consumer calls one `verify_audit_receipt(...)` which reads either. Alternative (one slot, rewrite old bundles) invalidates stored evidence.
3. **Provenance labels.** Proposal: add `claude_live` and `gemini_live` to `PlannerEvidenceSource` and matching `ReviewedPlanSource` members (additive; `qwen_live` values and digests untouched), mirroring `VerifierEvidenceSource = local_live|claude_live|gemini_live` (`verifier_attestation.py:40`). Audit never attests a verdict; it authors the plan.
4. **Selector key.** Proposal: `requirement_planner.audit_provider_id: local|claude|gemini` (required, committed value `local`), with validators tying `claude.roles.audit.enabled == (provider is claude)` and `"audit" in gemini_vlm.stages == (provider is gemini)`, as `verification.provider_id` does (`config.py:11278`). Alternative: keep only the existing flags (no explicit key; Gemini is then inferred from the stage list).
5. **Capture shape.** Proposal: new `requirement_planner.audit_failure_capture {enabled, directory, max_bytes}` (the brief's "size cap" is a key; the 551 planner capture reuses `max_response_bytes`), record schema `audit-reply-failure-v1`, off in every committed profile.

## 3. Stage x provider table

| Stage | OpenAI-compatible (`local`) | Claude | Gemini |
|---|---|---|---|
| planner | loads: `vlm.roles.planner` (`vlm_selection.py:35`) | loads: `claude.roles.planner_primary/fallback` (`config.py:11580,11586`) | fallback only: `requirement_planner.gemini_fallback` (`config.py:11589`); `edit_planner` stage on edit jobs (`config.py:11276-11320`) |
| audit | loads: `QwenAuditService` (`requirement_runtime.py:445`) | refused (`config.py:11582`, `claude_client.py:804`, `claude_audit.py:96`) | missing (`gemini_vlm_settings.py:41`) |
| verification | loads (`config.py:11711`) | loads (`verifier_attestation.py:63`, `config.py:11733`) | loads, edits only (`config.py:11668-11685`); generation refused (`:11675`) |
| count verification | route `vlm` loads (`config.py:7414`) | route `claude` loads (`config.py:7464`) | missing (`CountRouteKind` has no gemini); grep |
| counted removal selection (F2) | loads, inside the audit (`audit_service.py:778`) | missing | missing |
| prompt enhancement | loads: `vlm.enhancement` mode `vlm` (`vlm_selection.py:39,267`) | escalation only (`claude.escalation.roles.prompt_enhancement`, `config.py:13283`); grep | missing; grep found no Gemini enhancement key |
| concept select (route A) | loads (`config.py:8557`) | loads (`:8546`) | loads (`:8567`) |
| reference verify | loads (`config.py:11413`) | loads (`:11412-11427`) | refused: no adapter (`config.py:11407-11410`) |
| model-memory confirm | loads (`model_memory_pass.py:150`) | loads | refused: never attests (`model_memory_pass.py:148`) |
| edit planner / edit verifier | merged-VLM local arm (grep) / verifier loads | Claude merged escalation or primary arm (`config.py:11613-11646`) / loads | `edit_planner`, `edit_verifier` load (`gemini_vlm_settings.py:50-55`; `gemini_visual_transport.py:239`) |

Item 4 (verification): Claude and Gemini are selectable today (rows above); no fix needed. Remaining gaps are the audit row (this task), count-via-Gemini and enhancement-via-Gemini (listed, not fixed).

## 4. Receipt design

`audit-execution-v2` (frozen pydantic, `extra=forbid`, `hide_input_in_errors`): `provider_id` (one of `PROVIDER_IDS`), `evidence_source` (`local_live|claude_live|gemini_live`, must match the provider), `request_id`, `source_sha256`, `original_prompt_sha256`, `plan_sha256` (`canonical_plan_sha256`), `model_id` (answering identity), `configured_model_id`, `identity_verified`, `protocol` (`audit_protocol`), and `calls`: 1..N ordered records `{stage, prompt_revision, call_id_sha256, request_sha256, response_sha256, artifact_relative_path}`. Every call is bound, not just the last. The writer is the producer of each service; the reader is `verify_audit_receipt` in one new module, replacing `_verify_planner_receipt`'s Qwen-only body (`correction_review_operator.py:3235-3279`). v1 is adapted into the same verified view (one call, its stage).

Every consumer (file:line), and what changes:

| Consumer | Today | Change |
|---|---|---|
| `audit_service.py:1065` (producer) | v1 receipt | unchanged (local) |
| new cloud audit service (Claude, Gemini) | none | producer of v2; artifacts under `vlm/<stage>-NN-<sha>.txt` like v1 |
| `correction_gate.py:170,211,664-683,1115-1117,1420-1427` | `type(...) is QwenAuditService`; v1 binding | capability and receipt-based; bundle binding check covers both slots |
| `correction_review_operator.py:1442,2721,2874,3157-3279,3544-3552` | v1 + configured planner identity | `verify_audit_receipt`; identity from the audit provider's configured identity |
| `correction_review_operator.py:3174-3232`, `placement_verification.py:501-575`, `reviewed_placement.py:512,597,757`, `correction_production.py:1058-1074`, `auto_reference_stage.py:475`, `automatic_placement.py:1281` | placement receipts (v1) | unchanged; non-local audit + placement refused at load (Q1) |
| `reviewed_authorizations.py:1843,2377` | `QWEN_LIVE` + model id | source/provider from the receipt |
| `reviewed_plan_lineage.py:23,48-61,86,279-300` | `QWEN_LIVE_PARENT`, `qwen_receipt` | additive source members; neutral receipt type |
| `correction_runtime.py:723,987`, `correction_review_operator.py:2721` | forks must not carry a receipt | both slots checked |

## 5. Fail-closed allowlist invariant

A plan is reviewable or authorizable as "audited by P" only if a receipt exists whose `(provider_id, evidence_source, model_id)` is exactly an allowlisted triple AND equals the audit stage's configured identity in the verifying profile, AND every call record's artifact lies in the run's own `vlm/` directory, re-reads within the configured size bound and re-hashes to the recorded digest, AND `request_id`, `source_sha256`, `original_prompt_sha256` and `plan_sha256` bind the bundle. Unknown provider or schema version, a missing, extra or duplicate call, a second slot set, a provider/source mismatch, a path outside the run, or any hash mismatch refuses (`OperatorReviewError`/`ValueError`), never downgrades. Cloud audits require `policy.allow_cloud`, listed provider windows and a budget; no silent fallback to another provider; the audit never attests a verifier verdict.

Attack classes for the pre-mortem reviewer to extend: receipt substitution across providers/models, second-slot smuggling, call-reordering or dropping the first call, artifact path traversal and link planting (Windows junctions), replay of a Claude receipt against a Qwen-configured profile, `evidence_source` mismatch, Unicode/case-folded provider ids, budget bypass (SDK retries, repair calls, concurrent jobs sharing a ledger), capture writing outside `runs/`, capture of credentials, oversized/NUL/lone-surrogate replies, concurrent writes to one capture digest, cancellation mid-call leaving a charged ledger row without an artifact.

## 6. Configuration impact

| Value | Path | Committed value | Notes |
|---|---|---|---|
| audit provider | `requirement_planner.audit_provider_id` (new, required) | `local` in all 21 YAML profiles that carry `schema_failure_capture` (`requirement_planner`) | tied to `claude.roles.audit.enabled` and `gemini_vlm.stages` |
| Claude audit budget | `claude.ledger.role_limits.audit` (exists), `claude.roles.audit.enabled` (exists), `role_inference.audit` row | unchanged (`null`/false) | demo-only values go in the PM's local overlay, never committed |
| Gemini audit | `gemini_vlm.stages` += `audit`; `stage_limits.audit`; `max_calls_per_job` must hold the audit calls | overlay `gemini-vlm.example.yaml` only (no committed profile has a `gemini_vlm` block) | manifest job mode for `audit` = `edit` |
| capture | `requirement_planner.audit_failure_capture.{enabled,directory,max_bytes}` (new, required) | `enabled: false`, directory `runs/audit-failure-capture`, `max_bytes` as the planner path's `max_response_bytes` | directory must be under `runs/` |
| feature refusals | validators at `config.py:12048`, `:12195`, placement/count/replan | refuse naming the provider | Q1 |

Profiles to change: the 21 YAML files (plus `configs/README.md`) that carry `schema_failure_capture` (`rg -l schema_failure_capture configs`): `dev.yaml`, `linux-h200.yaml`, `evaluation/r3-gen-8gb{,-correction}.example.yaml`, `external-*.example.yaml` (editor, qwen, sam3, sglang-qwen-image-2-1, vllm-omni-flux2-klein{,-9b}), `flux2-klein-native-mask`, `qwen-image-2-1`, `r1-*` (4), `services/correction.example.yaml`, `vlm-{llamacpp,sglang,vllm,vllm-served-model}.example.yaml`, plus `configs/README.md`. Overlays: `claude-vlm.example.yaml` and `gemini-vlm.example.yaml` get the audit example; the byte-frozen 412/429/439 pinned-window overlays are not edited (their resolved digests still move through the base profile; `test_call_limit_null.py:1416-1442` re-pinned with proof, as for 551). Digest-pin suites to re-pin: `test_object_fit_config.py`, `test_call_limit_null.py`, `test_auto_reference_off_golden.py`. Hash-scope suite: `test_evidence_hash_scopes.py` (moved scopes listed, requal needed for evidence bound to `audit_service`, `correction_gate`, `correction_review_operator`, `correction_runtime`, `evaluation_replay`). FLUX-scoped files: `correction_gate.py` imports `FluxPromptTokenizerError` (`:56`) and refuses with `flux_prompt_budget_unsupported` (`:720-725,1052-1055`); the receipt edit stays outside those blocks, but the file is touched, so FLUX-bound evidence on its scope may need requal (PM to confirm). No other touched file was found with FLUX in its name; a `rg -il flux` sweep over the final diff is a step-1 check.

## 7. Plan and finish line

1. Pre-mortem handoff, then attempt-1 tests from its catalogue (receipt binding, capture, refusals) written first.
2. Neutral receipt module + `verify_audit_receipt` + Hypothesis tests (binding/validation invariant; derandomized `ci`, `explore` for hunting).
3. Audit-reply classifier + capture writer (`audit-reply-failure-v1`), wired into Qwen (`qwen_client.py:844-867` gains the specific code), Claude and Gemini failure sites.
4. Cloud audit service: finish `ClaudeAuditService` (remove the stub at `claude_audit.py:96`, the `claude_client.py:804` refusal, `editor_placed`, `vlm/` layout, v2 receipt, ledger role `audit`); Gemini `audit` stage on `GeminiVlmProvider` (settings, manifest, ledger, transport like `gemini_visual_transport.py`).
5. Consumers per section 4; additive provenance members.
6. Config: key, validators, 22 profiles, overlays, README, configs sweep; re-pin digests with proof.
7. Docs once at acceptance: `configs/README.md`, a `docs/note/` note + index, `implementation-notes.md`, CLAUDE.md/AGENTS.md only if a rule changes (PM-owned files untouched).

Finish line (checkable): (a) with `audit_provider_id: claude` and a double client, an audit yields a v2 receipt that the gate, operator verifier and reviewed authorization all accept, and every attack-class test refuses; (b) same for a Gemini double; (c) a Qwen v1 bundle from before the change verifies unchanged and keeps its digest; (d) an invalid audit reply under each provider writes one capture record with the specific code/location (switch off: nothing written; oversize: `too_large`); (e) each refused feature names the provider at load; (f) Claude/Gemini audit calls land in their ledgers under role/stage `audit` with profile budgets, and a missing or invalid key is refused; (g) the named test sets pass once under `test_slot.py`, Ruff and mypy clean on changed files, 3-10 mutants killed, Configuration audit filled.

## 8. Research evidence

| Question | Source | Raw/summary | Finding | Class |
|---|---|---|---|---|
| How does the Claude client send structured output and images? | `claude_client.py:733-739` (`output_config.format json_schema`), `:588` (image block), `:837-886` (per-call client, `messages.create`); `anthropic` 1.12.1 (`.venv` metadata) | raw | Schema goes in `output_config`; images are base64 blocks after text labels; one call = one ledger row; reply must be the configured model byte for byte; no JSON repair | source-verified |
| Which role does the Claude ledger accept for audit? | `claude_settings.py:42,327-331`; `claude_client.py:804` | raw | `audit` is in `CLAUDE_ROLES` with a role limit, but `complete` refuses it | source-verified |
| How does Gemini send the same under the pin? | `docs/note/R3-gemini-vlm-provider.md`; `gemini_vlm_provider.py:317-520`; `gemini_visual_transport.py:234-246`; `google-genai` 2.23.0 | note + raw | Provider-neutral `ProviderRequest` -> `ProviderReply`; client built only by `gemini_client_pin`; images behind `send_images`; per-stage ledger; edit stages already use a transport for images; `audit` stage not present | source-verified |
| Which receipts do consumers verify today? | Section 4 table (grep of `qwen_live_receipt`, `QwenAuditExecutionReceipt`) | raw | Only v1; identity compared with `configured_planner_identity`; artifact must sit in `vlm/` (or `replan-*`) and re-hash | source-verified |
| Do committed profiles/pins move? | `test_object_fit_config.py:91`, `test_call_limit_null.py:801-1442` | raw | Yes, as for 551 | source-verified |
| Real Claude/Gemini audit quality | none | - | Not known; no live call allowed here | assumption |

**Stopped for the PM go (decision 336).** No code edited, nothing running.

# Go received and scope change (PM, 2026-10-31)

Go with answers 2-7. **Answer 1 replaced ("2 B", user):** editor-placed ADD, automatic count removal (`select_count_removal`), placement planning (`_place_missing_objects`, `replan_placement`), region re-plan (`replan_region`) and auto-reference placement receipts must WORK with local, Claude and Gemini audits (no refusal at load), each extra call kind bound in the v2 receipt, ledger role/stage `audit`, capture, refusal tests, pre-mortem classes. Plan section 7 and finish line (e) now read: "each feature works and is tested with a Claude and a Gemini double". A feature that cannot be made neutral without changing product behaviour is stopped and reported with evidence, never silently refused.

## Architecture decision (attempt 1)

One provider-neutral service, not three. `QwenAuditService` (audit_service.py) already holds every feature (`audit`, `replan_region`, `replan_placement`, `select_count_removal`, `_place_missing_objects`, editor-placed) and talks to its client only through `client.request_validated(prompt, images, owner_run_id, validator, repair_renderer, expected_schema, extra_call_budget, timeout_seconds) -> QwenValidatedResult(value, raw_responses: tuple[OwnedRawResponse], repaired)` and `QwenClientError(code, msg, raw_responses=...)`. Claude/Gemini get client adapters with that exact shape (new module `audit_provider_clients.py`), plugged through the existing `client_context` factory. `ClaudeAuditService` (stub that raises) is deleted. The class keeps its name (tests, `type(...) is` checks become `isinstance`); it gains `provider_id`. `OwnedRawResponse` gains optional `provider_id`, `request_sha256`, `prompt_revision`, `call_id_sha256` (None for local). `_finish` emits v1 for `local` (byte-identical) and v2 (`audit-execution-v2`, every call bound) for claude/gemini into `AuditExecution.audit_receipt`.
Call bridging: `audit()` runs in a worker thread (`run_non_abandonable_thread`, correction_gate.py:579), so adapters use `asyncio.run` (precedent `claude_visual_transport.py:300`).
Gemini needs `admission_refusal(allow_cloud, original_prompt_sha256)` in the same task before `complete` (contextvar `_JOB_BINDING`), plus a registered job manifest; stage `audit` has job mode `edit`.
Failure capture: the Claude client keeps a reply only for the planner (`claude_client.py:944-975`) and Gemini exposes the text through `ReplyCapture` (`route_a_reply_capture.py:34`); the adapters take the text from there and write one `audit-reply-failure-v1` record via the new writer.

## Progress log (files done)

- `config.py`: `AuditFailureCaptureSettings` (+`max_bytes`), `RequirementPlannerSettings.audit_provider_id` + `audit_failure_capture` (required). Validators in RuntimeSettings (claude audit refusal at ~11602, count-removal ~12068, editor-placed ~12215, gemini edit stages ~11296) NOT yet changed.
- `gemini_vlm_settings.py`: stage `audit` (`GEMINI_AUDIT_STAGE`, mode `edit`).
- `audit_receipt.py` (new): v2 receipt (per-call `answering_model_id`, `provider_id` limited to claude/gemini so a `local` v2 is refused), `stage_sequence_valid` per protocol and namespace, `audit_artifact_name(stage, index, sha)` (file name derived, verified), `verify_audit_receipt` (verifying profile's `audit_provider_id`, leaf not a link, parent equals the namespace dir).
- `audit_reply_failure.py` (new): classifier + capture writer; file name `<provider>-<sha(provider,model,request,call,reply)>.json` (pre-mortem B-7/L-4), record carries `request_id`.
- `qwen_client.py`: `QwenClientError.validation`, `OwnedRawResponse` provider fields.
- `audit_service.py`: provider-neutral (`provider_id`, `configured_model_id`, `failure_capture`), `_admit` (allow_cloud, `_policy_limit`, original-prompt digest ContextVar), `_ask` (call kind), `_client_failure`/`_plan_failure`/`_capture_failure`, `_cloud_receipt`, `_persist` re-resolve after `mkdir` + leaf-not-link.
- `audit_provider_clients.py` (new): `ClaudeAuditClient`, `GeminiAuditClient` (one counted call each, no repair; ledger call id digest in the receipt).
- `claude_client.py`: audit-role refusal removed (the `roles.allows("audit")` gate in `prepare` stays).
- Pre-mortem advisory items taken: A1 (editor-placed cost stated in the audit table), A2 (ledger rows == receipt calls test), A3 (Gemini audit counted in the `max_calls_per_job` fit), A4 (load sweep, not the grep count), A6 (`call_id_sha256` recorded). A5 respected (explicit key).
- Not yet: `ClaudeAuditService` deletion + the four evidence closure lists (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`: drop `claude_audit.py`, add `audit_receipt.py`, `audit_reply_failure.py`, `audit_provider_clients.py`; required by `test_top_scope_equals_full_project_import_closure`), `requirement_runtime` wiring, config validators, consumers, 21 profiles, tests, README, notes.

## Progress log 2 (consumers done; import check of 16 modules passes, nothing else run yet)

- `audit_service.execution_audit_receipt(execution)`: the one receipt of an execution (exactly one slot, else `None`).
- `audit_receipt.py`: added `parse_audit_receipt` (by exact `schema_version`), `planner_evidence_source` (local_live→`qwen_live`, claude_live→`claude_live`, gemini_live→`gemini_live`).
- `evaluation_replay.PlannerEvidenceSource`: additive `CLAUDE_LIVE`, `GEMINI_LIVE`.
- `correction_gate.py`: `CorrectionReviewBundle.audit_receipt` (omitted when None; two slots refused), `PreEditorOutcome.placement_receipt` takes v1 or v2, bundle binding through `bind_audit_receipt`, reason code `audit_reply:<category>:<code>` next to `audit_error:<code>`.
- `correction_review_operator.py`: `_verify_planner_receipt` now calls `verify_audit_receipt` against `configured_audit_identity(resolved)` (the verifying profile's audit provider); provenance source/provider/model come from the verified receipt (`_configured_audit` for preview/relation/region replays); the automatic placement receipt is parsed by version; child bundles may carry no receipt of either slot; a fork of a Claude/Gemini-audited plan is refused with the fixed reason `fork_parent_audit_provider_unsupported` (**reported gap**, reviewed forks are outside the five features: `LineageParent.qwen_receipt` takes v2 and `QWEN_LIVE_PARENT` requires v1, but the operator fork-parent path is not extended).
- `reviewed_authorizations.py`: key `cloud_audit_receipt` only when set (omitted when None); cloud provenance must match the receipt's provider/model/source; a cloud-live provenance without a bundle receipt needs the registry placement authority (closes the missing-receipt path for cloud; the v1 path is unchanged).
- `reviewed_plan_lineage.py`: `LineageParent.qwen_receipt` union; `ReviewedPlanLineage.evidence_source` follows the parent receipt for an accepted placement proposal.
- `reviewed_placement.py`, `placement_verification.py`: receipt read through `parse_audit_receipt`/`audit_receipt_view`; proposal provider and model compared with `configured_audit_identity`; placers keyed by the receipt's provider (independence).
- `correction_production.py`, `correction_runtime.py`: both receipt slots.
- `auto_reference_synthesis.py`: cloud placement transport (`provider_id`), `PLACEMENT_ORIGINAL_PROMPT_SHA256` ContextVar set by the stage; `auto_reference_stage.py`: v2 receipt for cloud placement replies (locator `auto-reference-reply/<nn>-<sha>`); `requirement_runtime.py` passes the audit provider's client to the placement transport.
- Auto-reference judges (inline judge, negation judge) stay on the local VLM: **reported gap** (list-only), they are not audit calls.
- Test messages "live Qwen audit receipt" become "live audit receipt" (3 asserts).

## Progress log 3 (digest pins and first neutral tests green)

- Digest pins (the 551 method, old→new proof): `test_vlm_provider_neutral` (8 MERGED pins), `test_auto_reference_off_golden` (9 `EXPECTED_PROFILE_DIGESTS`, new `AUDIT_LEAVES_PREVIOUS` + test; the older "previous" tests also delete the two audit leaves), `test_object_fit_config` (`PRE_BLOCK_DIGESTS` = the new golden pins), `test_call_limit_null` (`_CAPTURE_LEAF` also excludes `audit_provider_id`/`audit_failure_capture`, so the 9 stack pins are unchanged; new test pins the leaves per stack). Proof: deleting both leaves from each resolved payload reproduces the old pin of all nine (`.tmp/audit-neutral/digests_golden.py`, all `old_matches_pin=True`). 787 tests green.
- Test rig `tests/unit/audit_provider_rig.py` (Claude SDK double with scripted replies over a real Claude ledger, real `GeminiVlmProvider` over the Gemini edit rig) and `tests/unit/test_cloud_audit_service.py` (per provider: one-call and two-call audits, ledger rows == receipt calls, full-plan protocol, cloud denied before spend, wrong answering model, refused reply code + capture file, disabled capture, budget refusal, EXIF). 25 green.
- **Gemini + `full_audit_plan_v06` was refused** (`audit_setup_refused`): the plan schema uses `prefixItems` (boxes) and the Gemini projection allowlist lacked it, though Google's documented subset (cited in `test_gemini_flash_lite_planner._JSON_SCHEMA_FIELDS`) has it. Fix: `gemini_flash_lite_planner._CURRENT_PROVIDER_JSON_SCHEMA_KEYWORDS` + recursion for `prefixItems`; no schema accepted before carries it, so no existing wire form changes.
- Obsolete `ClaudeAuditService` tests converted in `test_claude_fix_round.py`; still to do: `test_claude_roles.py` (5 tests + 2 composition), `test_count_removal_support.py`, `test_editor_placed_plan.py`, `test_vlm_image_transfer_fidelity.py`.
- Runner: `sh .tmp/audit-neutral/run.sh <pytest args>` (the slot, `-n 2`, private basetemp/TEMP).

## Progress log 4 (2B feature tests, receipt/capture tests; sweep running)

- All `ClaudeAuditService` tests converted (test_claude_roles, test_count_removal_support, test_editor_placed_plan, test_vlm_image_transfer_fidelity, test_claude_fix_round): green.
- `tests/unit/test_cloud_audit_features.py` (21 + 6 tests, per provider Claude/Gemini on real adapters and real ledger files): placement planning (3 counted calls, v2 receipt stages observations/edit_proposals/placement, approved scope = no placement call, refused placement reply = 1 billed call and no repair), editor-placed ADD (schema 0.6, mask-free region, 2 calls), automatic count removal (offer remove_count, `select_count_removal` 1 call, digest = stored reply, invalid reply = 1 billed call + `count_removal_reply_invalid`, deadline = nothing spent), `replan_placement` (fresh call bound in `replan-01`, no budget = nothing spent), `replan_region` (own `replan-region-01`, verifies only with `region_attempt`), auto-reference placement (`qwen_placement_transport` provider adapter: 1 counted call, `_cloud_placement_receipt` v2, parse roundtrip, mixed/unverified replies refused).
- **Second Gemini projection gap found by the placement feature test**: the placement reply schema has an integer `const` (`required_total`), which the projector refused (`audit_setup_refused`). Fix in `gemini_flash_lite_planner._project_provider_json_schema`: an int `const` (not bool, no sibling enum/minimum/maximum) becomes `minimum == maximum`; every other non-string const still refused. Tested in `test_cloud_audit_features`.
- `tests/unit/test_audit_receipt_binding.py` (123 pass, 4 skip = symlink privilege): 3x3 provider matrix, exact model compare, per-call answerer, one slot, v1 byte-frozen field set, v2 local refused, source pairing, stage sequences per protocol and namespace, call drop/swap/dup, artifact name binds stage+position+hash, path forms, other job, tamper/size/link, bind fields, Hypothesis (call-tuple invariant, provider/source pairing). Known limit (documented in the test): a receipt that loses only a trailing call still names real replies and the same plan digest; the verifier has no plan, so edit-presence is not cross-checked (C-6 partial).
- `tests/unit/test_audit_failure_capture.py` (37 pass): provider-keyed names, same reply under 2 providers/models/jobs/calls kept apart, exists, concurrent writers (1 written), lone surrogate roundtrip, digest mismatch, max_bytes bound + no ceiling, directory refusals, link planted after composition (junction), write error = label, switch off = no writer/no dir, classifier closed alphabet (Hypothesis).
- P-6 implemented: `RequirementPlannerSettings.validate_capture_directories_are_apart` (audit vs planner capture directory equal/nested refused). Not done: overlap with `claude.evidence_directory` / a job `vlm/` (to do in test_audit_config or list).
- Runners: `sh .tmp/audit-neutral/run_one.sh <list-file> [pytest args]` (own basetemp bt2/tmp2, safe beside the sweep); sweep: `run_list.sh configs_tests_only.txt` into `configs_sweep.log` (basetemp bt; do NOT start another run on bt: it deletes the sweep's dirs).
- Still to do: `test_audit_config.py` (keys override+refusal, role/provider ties, allow_cloud, limit below protocol calls, capture overlap, load sweep), extend `test_json_depth`/`test_config_key_effect`, cancel/close/charged-failure-no-receipt tests, example-profile audit blocks + configs/README, docs note, ruff/mypy, mutants, config audit rows, flux sweep, not_run list.

## Progress log 5 (lifecycle tests, lint, docs; required sets running)

- New `tests/unit/test_cloud_audit_lifecycle.py` (29 pass): cancel before call 1 / between calls / during a Claude call, client close midway (no receipt, charged row kept, nothing refunded), charged reply that failed validation = no receipt call, no fallback to another provider (one call, no repair), awkward replies (lone surrogate, escaped surrogate, NUL, depth, NaN) = closed refusal never a crash, capture write error leaves the outcome unchanged, local refusal keeps `response_validation_failed` and gains the specific detail (F-8), audit role needs its own switch and is never an escalation (F-9), shared-ledger limit: second job stops at the limit and the first receipt still verifies, 3 threads racing 2 slots pay exactly 2 calls.
- Real defect found by it and fixed: `gemini_vlm_provider._reply_text` raised `UnicodeEncodeError` on a lone-surrogate reply text (shared Gemini planner path too); now `_fits_in_bytes` makes it `FAILURE_BAD_TEXT`.
- `test_json_depth.py`: new `test_stored_review_bundle_with_audit_receipt_depth` (both providers); `_inline_protocol_revision` now uses `loads_bounded` and is listed in `tests/fixtures/r3_depth_inventory.json` (the closed capability inventory test caught the plain `json.loads`).
- Example-profile comment edits verified: 823 tests that load `claude-vlm.example.yaml` / the Gemini overlay pass.
- Lint/types: `ruff check` and `ruff format --check` clean on the 46 changed Python files; `mypy` (strict) on the 27 changed src files: no issues (5 findings fixed: shadowed `code`, untyped `receipt`, `audit_client_context` type, `cast(Any)` return). `audit_receipt.py` had CRLF endings (repo attr eol=lf): rewritten with LF. `zip(..., strict=True)` in `_cloud_receipt` is guarded by an explicit length check (closed refusal, no ValueError).
- Docs written: `configs/README.md` (audit provider paragraph, count-removal row, projector row), `docs/note/R3-audit-neutral.md` + index row, `implementation-notes.md` entry.
- Required sets in flight (logs under `.tmp/audit-neutral/`): `seven.log` (79 files: config_key_effect, evidence_hash_scopes, gate, operator-adjacent, reviewed, placement, region replan, auto reference, ledgers, gemini provider/planner, new tests) and `configs_sweep.log` (351 files referencing `configs/`). Mutants: `.tmp/audit-neutral/mutants.py` (10 mutants, scratch copy) to run after both finish.
- FLUX sweep (`rg -il flux` over the changed files): no changed file mentions flux. The four evidence-manifest module lists edited earlier (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`) hold changed audit modules, and `gemini_flash_lite_planner.py` (edited twice: `prefixItems`, integer `const`) is in a pinned list: the PM requalifies the FLUX/Qwen-Image evidence after merge.

## Progress log 6 (sweep result, final lint)

- Configs sweep (351 files referencing `configs/`, run once under the slot): `5 failed, 29067 passed, 93 skipped` in 57:54. Causes: `test_gemini_vlm_settings::test_the_stage_vocabulary_is_exactly_the_adopted_stages` (stale assertion, `audit` is now the fourth stage; fixed, file 222 passed); the three `test_automatic_add_mint` cases and one `test_images_edit_served_evidence` case failed on bytes edited while the sweep ran (the mint stubs were fixed after the sweep started); re-run of those three files on the final bytes: all pass.
- `ruff check`: `All checks passed!`; `ruff format --check`: `52 files already formatted` (52 changed Python files, two wraps fixed by hand in `test_region_replan_receipt.py` and `test_placement_replan_mint.py`).

## Final results (attempt 1)

**Checks run once on the final bytes (all under `test_slot.py`, `-n 2`, private basetemp/TEMP):**

| Set | Result |
|---|---|
| Configs sweep (351 files referencing `configs/`, incl. `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_vlm_provider_neutral`, digest-pin suites) | 29067 passed, 93 skipped, 5 failed: 1 stale assertion (`test_gemini_vlm_settings` stage tuple, fixed) and 4 on bytes edited while the sweep ran; re-run of those files on the final bytes: pass |
| Audit/operator/authorization/gate/ledger/region/auto-reference/planner-capture/gemini suites (106 files, `seven_all.txt`) | 9307 passed, 6 skipped |
| New audit tests after the mutant round (`test_audit_receipt_binding`, `test_cloud_audit_service`, `test_reviewed_authorization_bindings`) | 283 passed, 4 skipped |
| `ruff check` (52 changed Python files) | `All checks passed!` |
| `ruff format --check` (same 52 files) | `52 files already formatted` |
| `mypy` (strict, 27 changed src files) | no issues (run once; no src file changed afterwards) |

**Mutants (10, scratch copy, focused tests, never in place): 10 killed, 0 survived.** m1 answerer not compared, m4 source pairing unchecked, m8 cloud answering model unchecked, m10 length mismatch unchecked: first run SURVIVED because the pydantic validators of the v2 receipt refuse the same inputs; fixed by 5 new tracked tests that bypass the validators (`model_copy`, direct `_cloud_receipt` call) and assert the verifier's/writer's own closed refusal. m9 provider binding in `reviewed_authorizations` survived because the stored cloud receipt had no authorization test at all: new `test_a_stored_cloud_audit_receipt_*` tests (accept own identity; refuse another provider or model; Claude and Gemini). m2 edit call first, m3 artifact name unbound, m5 lone surrogate crash, m6 nested capture directory (first run killed for an unrelated scratch-path reason; re-run on the one targeted test: killed), m7 integer const lower bound only (first definition had a syntax error; re-defined, killed).

**Reported gaps (with evidence; none silently refused):**
1. C-6 partial: the verifier has no plan, so it cannot cross-check that an edit call exists for a plan with violations (`test_audit_receipt_binding.py`, documented in the test and the note).
2. No overlap check of the audit capture directory with `claude.evidence_directory` or a job `vlm/` directory (only audit vs planner capture, P-6).
3. Auto-reference inline/negation judges stay on the local VLM (not audit calls; list-only).
4. A reviewed fork of a Claude/Gemini-audited plan is refused with `fork_parent_audit_provider_unsupported` (outside the five features).
5. Count-via-Gemini and enhancement-via-Gemini: list-only, as instructed.

**Shared-code changes found by the 2B feature tests (not in the original plan):** Gemini schema projection accepts `prefixItems` and turns an integer `const` into `minimum == maximum` (`gemini_flash_lite_planner.py`); `gemini_vlm_provider._reply_text` no longer raises `UnicodeEncodeError` on a lone-surrogate reply (it ends as `FAILURE_BAD_TEXT`).

**Advisory items (pre-mortem):** A1, A2, A3, A4, A6 taken; A5 respected (explicit key). Blocking B-0..B-7 folded in; every class is a tracked test (`test_audit_receipt_binding`, `test_audit_failure_capture`, `test_cloud_audit_lifecycle`, `test_cloud_audit_service`, `test_cloud_audit_features`, `test_audit_config`).

**FLUX sweep:** `rg -il flux` over the changed files: none mentions flux. The four evidence-manifest module lists (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`) and `gemini_flash_lite_planner.py` (pinned list; edited for `prefixItems` and integer `const`) changed: the PM requalifies FLUX/Qwen-Image evidence after merge. `gemini_vlm_provider.py` is also touched (shared Gemini planner path).

**`not_run`:** every live/paid Claude or Gemini call, GPU, network and installation (not allowed here); real audit quality of Claude/Gemini (assumption, class "assumption" in section 8); symlink/junction tests (4 skips in attempt 1; fix round 1 runs them with `_winapi.CreateJunction`); the full test suite and Windows+Ubuntu CI (the PM's push does it); demo 2 with the audit on Claude in the local demo profile (the PM runs it after merge).

**Git:** no Git writes of any kind; the PM commits. Scratch `.tmp/audit-neutral` deleted before handoff.

## Fix round 1 (QA feedback on 8246b27d; done, one round)

**Changes (the whole deduplicated list):**
- F1 docs: `README.md`, `configs/README.md`, 3 overlay comments and `claude_settings.CLAUDE_AUDIT_ESCALATION_UNSUPPORTED` say audit is a role chosen by `audit_provider_id`, never an escalation (the code prefix `claude-audit-escalation-unsupported` is kept; tests match it).
- F2: `validate_audit_provider` checks `gemini_vlm.window.max_window_calls` with `fits_within(minimum, ...)`; tests `test_the_gemini_window_limit_*` (1 refused, 2 / None accepted, full-plan protocol accepts 1).
- F3: `audit_provider_clients._reply_failure_code`: a Claude/Gemini `seen.code` in `REPLY_PROVIDER_CODES` minus `model_mismatch` ends the call as `audit_reply_<code>` (closed set, ahead of the budget/default mapping). The adapters read no reply text for those causes (`seen.text` is None), so nothing is captured. `test_audit_reply_failure_codes.py`: Claude truncated / stop_reason_unexpected / content_blocks_invalid / text_block_invalid / credential_in_reply / http200_unreadable, Gemini truncated / finish unexpected / no candidate / two parts / bad text / credential in reply: each ends as `audit_reply_<cause>`, one SDK call, one ledger row; `model_mismatch` keeps its code; the code set equals the closed set. `reasoning_unexpected` is in the set but no cloud adapter can produce it (the local OpenAI-compatible client only).
- F4: `request_validated(..., allow_cloud=False)` refuses with `audit_cloud_not_allowed` before images or ledger; `_call` receives it (Gemini `admission_refusal(allow_cloud=allow_cloud, ...)`, no more hard-coded `True`); `QwenAuditService._admit` sets `_ALLOW_CLOUD` from the request policy; `AutoReferenceStage` sets `PLACEMENT_ALLOW_CLOUD` from `request.policy.allow_cloud` and the placement transport passes it. Tests: `test_a_cloud_placement_call_without_the_policys_permission_sends_nothing` (both providers; policy forbids / variable never set: no SDK call, no ledger row, no proposal) and `test_the_stage_tells_the_placement_transport_the_request_policys_cloud_permission` (stage, True/False, variable restored).
- Reviewer 1 (1): new `reviewed_placement.placement_replies_bound`: a v1 receipt binds the last reply; a v2 receipt needs a protocol-valid stage sequence, every answerer equal to the configured model, and its placement-stage digests equal to the proposal's stored `response_sha256s`, in order (`test_placement_replies_bound.py`: dropped, extra, swapped, non-placement reply, dropped middle call, impossible sequences, other answerer, unknown protocol, empty list). `_verify_placement_lineage` re-reads a v2 receipt in full with `_verify_planner_receipt`.
- Reviewer 1 (2): `_verify_placement_lineage` compares `lineage.parent.qwen_receipt` with the stored `placement_receipt` and refuses `placement lineage differs from immutable acceptance` (`test_r3_reviewed_plan_lineage_parent_receipt_is_the_stored_receipt`). The v2 full re-read branch of that function is covered only through `_verify_planner_receipt`'s own tests (no cloud placement lineage fixture exists); reported, not hidden.
- Reviewer 1 (3): `ReviewedExecutionRegistry._bind_cloud_provenance`: Claude/Gemini provenance under a placement authority must equal the authority's own receipt (human placement: the validated stored proposal's provider and model; automatic placement: the stored planning evidence's v2 receipt provider, model and evidence source). The stripped-bundle refusal now requires the authority to be a `RegistryResolvedPlacement` (an editor-placed authority holds no receipt of its own and no longer excuses a missing one). The QWEN_LIVE tolerance is unchanged. Tests: `test_cloud_provenance_under_a_placement_authority_is_the_authoritys_own_receipt` (human and automatic; claude ok, gemini ok, provider / source / model mismatch, local provenance) and `..._cannot_be_read` (labelled doubles only replace the reads of the stored receipt).
- Reviewer 1 (4): `test_audit_receipt_binding.py` linked-leaf and linked-`vlm` tests no longer skip: `link_directory` uses `_winapi.CreateJunction` on Windows (the leaf test plants a junction in the leaf's place) and a POSIX symlink elsewhere.
- Fixes to existing tests caused by the changes: `test_cloud_audit_lifecycle` allowed-code set gains `audit_reply_text_block_invalid`; `_auto_reference_placement` helper sets `PLACEMENT_ALLOW_CLOUD`; `test_the_gemini_window_limit_holds_one_full_plan_call` uses `observation_first_only` (the full-plan protocol excludes count removal).

**Checks (once, on the final bytes, `test_slot.py`, `-n 2`, private basetemp/TEMP):**
| Set | Result |
|---|---|
| 38 files: audit/cloud/receipt/capture, auto-reference stage/synthesis, reviewed authorizations/placement/lineage/fork/operator, automatic ADD, editor-placed, re-plan mint/receipt, semantic attestation, Claude roles/escalation, Gemini settings, tracked-config sweep, key-effect, evidence-hash scopes, JSON depth inventory | 2068 passed, 0 failed, 0 skipped by this task (link tests now run) |
| `ruff check` / `ruff format --check` (19 changed Python files) | `All checks passed!` / `19 files already formatted` |
| `mypy` strict (project config = `src/`; the 10 changed src files plus the two new test files) | 0 errors in src and in the new tests; two real src type errors found and fixed first (`Mapping.get` default, `composition.resolved` narrowing). The 17 remaining errors are in older untouched test files |

**Mutants (7, scratch copy of src, focused tests): 6 killed, 1 not run.** m1 `allow_cloud` guard removed (killed by the placement-permission tests), m2 `_reply_failure_code` returns None (killed by all reply-code tests), m3 v2 placement-reply compare shortened to the last digest (killed by `test_placement_replies_bound`), m4 lineage receipt compare removed (killed), m5 provenance model compare removed (killed, human and automatic), m7 stage sets `PLACEMENT_ALLOW_CLOUD` to `True` (killed by the `allow_cloud=False` case). m6 (window check `fits_within` removed) `not_run`: every config test imports a module that asserts `image_correction` is imported from the checkout's own `src`, which a scratch copy cannot satisfy and running it in place is not allowed; its tests ran green on the real bytes only.

**Configuration audit additions:** see the new rows below (window limit; reply-failure codes; policy permission). **Git:** no Git writes. Scratch `.tmp/audit-neutral` deleted before handoff.

## Configuration audit (decision 555; row by row)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Audit provider | `requirement_planner.audit_provider_id` | exact `local`/`claude`/`gemini`; no source default; Claude/Cyrillic/full-width/zero-width/trailing-space/`anthropic` spellings refused | all 21 committed profiles say `local`; Claude example and Gemini overlay carry the comment block | `test_audit_config.py` (per-key missing, override, invalid; spelling parametrized + Hypothesis); `test_cloud_audit_service.py` / `test_cloud_audit_features.py` run every audit on both cloud providers | configurable |
| Claude audit role | `claude.enabled`, `claude.roles.audit.enabled`, `claude.ledger.role_limits.audit`, `role_inference.audit` | role enabled exactly when provider is `claude`; limit finite and >= 2 calls (`observation_first_v1`) or >= 1 (`full_audit_plan_v06`); `policy.allow_cloud` required | `claude-vlm.example.yaml` (disabled, comment) | `test_audit_config.py` (role/provider ties both ways, limit 1 refused, 2 and 7 accepted, full-plan 1 accepted); `test_a_profile_limit_below_the_calls_an_audit_needs_stops_the_audit` | configurable |
| Gemini audit stage | `gemini_vlm.enabled`, `stages` += `audit`, `stage_limits.audit`, `max_calls_per_job`, `send_images` | stage listed exactly when provider is `gemini`; images + correction profile required; `stage_limits.audit` finite and >= calls; `max_calls_per_job` holds audit + other stages (3 refused, 4 accepted) | `overlays/gemini-edit-vlm.example.yaml` (disabled, comment) | `test_audit_config.py`; `test_cloud_audit_service.py` (Gemini `stage_limit=1` stops the audit after its first call) | configurable |
| Cloud permission | `policy.allow_cloud` | cloud audit refused at load and per job before any reservation | profiles keep it false | `test_a_job_that_denies_the_cloud_spends_nothing` (both providers: no SDK call, no ledger row); `test_audit_config.py` | configurable |
| Gemini window call limit (fix round 1, F2) | `gemini_vlm.window.max_window_calls` (existing key) | finite limit must hold one audit of the configured protocol (`fits_within(minimum, ...)`: 2 calls for `observation_first_v1`, 1 for `full_audit_plan_v06`); `None` accepted | existing overlay | `test_the_gemini_window_limit_must_hold_an_observation_first_audit` (1 refused, 2 and None accepted), `test_the_gemini_window_limit_holds_one_full_plan_call` | configurable |
| Reply-failure codes (fix round 1, F3) | none (closed output set `audit_reply_<cause>` for `REPLY_PROVIDER_CODES` minus `model_mismatch`) | derived from the shared provider code tuple; unknown or forged codes fall to the existing mapping | - | `test_audit_reply_failure_codes.py` (12 reply shapes, set equality, forged codes) | protocol-bound |
| Per-request cloud permission to client and placement transport (fix round 1, F4) | `policy.allow_cloud` (existing key) via `_ALLOW_CLOUD` / `PLACEMENT_ALLOW_CLOUD` | default False (fail closed); set only from the request policy | profiles keep it false | the placement-permission tests (both providers), the stage test (True/False) | safety-bound |
| Extra-call / deadline limits of an audit | `policy.extra_vlm_calls_limit`, job deadline (existing keys) | cloud audits read the same limit before the first call and count placement calls against it | existing | `test_a_placement_replan_without_budget_spends_nothing`, `test_a_count_selection_past_the_deadline_spends_nothing` (features, both providers) | configurable (existing keys, no new literal) |
| Invalid-reply capture | `requirement_planner.audit_failure_capture.{enabled,directory,max_bytes}` | strict bool; directory under `runs/` (no absolute, `..`, `:`, link, planter after mkdir); `max_bytes` >= 1, no source ceiling; not equal/nested with the planner capture directory | profiles: `false`, `./runs/audit-failure-capture` | `test_audit_config.py` (missing/invalid/override, overlap), `test_audit_failure_capture.py` (37), `test_cloud_audit_service.py` (captured record, disabled writes nothing), lifecycle (write error changes nothing) | configurable (`max_bytes`, `enabled`); directory containment safety-bound |
| Model identity | `claude.model_id`, `gemini_vlm.model`, local planner model | receipt model compared exactly, every call's answering model must equal it; no normalization | existing | `test_audit_receipt_binding.py` (3x3 provider matrix, exact compare, per-call answerer); `test_an_answer_from_another_model_is_billed_but_is_no_evidence` | configurable |
| Stored reply size | `claude.max_response_bytes`, `gemini_vlm.max_response_bytes`, `vision.max_response_bytes` | verifier re-reads at most the configured size + 1 | existing | `test_a_reply_over_the_configured_size_is_refused` | configurable |
| Per-call timeout | existing stage timeouts (`vision.request_timeout_seconds`, Claude/Gemini `timeout_seconds`) passed through `timeout_seconds` | unchanged validators | existing | features + lifecycle (deadline, cancel) | configurable (no new literal) |
| Ledger paths, budgets, USD guard | existing `claude.ledger.*`, `gemini_vlm.ledger.*`, `usd.*` | unchanged | existing | `test_claude_*`, `test_gemini_*ledger*` suites | configurable (no change) |
| Retries | none for a cloud audit: exactly one counted call per stage, no repair, no fallback | PM-answered at Step 0 (a repair would be a second paid call with its own go); local keeps its configured repairs | - | lifecycle: failure never falls back, one SDK call, one row | protocol-bound |
| Retained literals in the changed path | `AUDIT_RECEIPT_MAX_CALLS = 64`; stage names and the allowed sequences; schema ids `audit-execution-v2` / `qwen-audit-execution-v1`; `_MAX_LOCATIONS = 8` and the 60-character slug of the capture classification; artifact file name `{stage}-{index:02d}-{sha16}.txt`; capture file name `<provider>-<sha256>.json`; `MAX_STORED_JSON_DEPTH` for the prompt-revision read; Gemini projection allowlist (`prefixItems`, integer `const`) | each is a wire/schema/artifact bound, none a deployment choice | - | binding, capture, depth-inventory and projection tests | protocol-bound (stages, sequences, schema ids, depth, projection, locations bound); artifact-bound (file names); safety-bound (`runs/` containment) |
| Defects | none left open; two partial limits are reported, not hidden: C-6 (the verifier cannot cross-check that an edit call exists for a plan with violations) and no overlap check of the audit capture directory with `claude.evidence_directory` | - | - | documented in the note | reported residual |

## AUTO PROGRESS 2026-10-31T21:33:36+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral):
  - `## r3-audit-neutral`
  - `M README.md`
  - `M configs/README.md`
  - `M configs/overlays/claude-escalation.example.yaml`
  - `M configs/overlays/claude-haiku-primary-arm.example.yaml`
  - `M configs/overlays/claude-merged-escalation.example.yaml`
  - `M src/image_correction/audit_provider_clients.py`
  - `M src/image_correction/audit_service.py`
  - `M src/image_correction/auto_reference_stage.py`
  - `M src/image_correction/auto_reference_synthesis.py`
  - `M src/image_correction/automatic_placement.py`
  - `M src/image_correction/claude_settings.py`
  - `M src/image_correction/config.py`
  - `M src/image_correction/correction_review_operator.py`
  - `M src/image_correction/reviewed_authorizations.py`
  - `... 4 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\tests\unit\test_audit_receipt_binding.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\correction_review_operator.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\reviewed_placement.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\reviewed_authorizations.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\automatic_placement.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\tasks\R3_AUDIT_NEUTRAL_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\auto_reference_stage.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\auto_reference_synthesis.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\audit_service.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-audit-neutral\src\image_correction\audit_provider_clients.py`
- last assistant text: Now reviewer 1's last item: the junction tests that skip on Windows.

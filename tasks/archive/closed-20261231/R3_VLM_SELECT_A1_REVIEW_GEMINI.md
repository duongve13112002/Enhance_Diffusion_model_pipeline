> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-VLM-SELECT (Attempt a1)

## Files Opened and Read
1. `notes/R3_VLM_SELECT_TASK.md` (brief, decisions, configuration audit, attack coverage)
2. `notes/premortem.md` (pre-mortem attack catalogue ATK-01..24)
3. `notes/a1-delta.diff` (source and configuration changes)
4. `src/vlm_selection.py` (post-change role descriptor and validation implementation)
5. `src/prompt_enhancement.py` (post-change advisory enhancement and preservation verification)
6. `src/image_generation_client.py` (post-change OpenAI generation client and admitted dispatch)

## 1. Verdict
**FAIL** (Blocked by P1 defect in `image_generation_client.py` where external endpoints discard `enhanced_prompt` while recording acceptance in evidence, plus missing test implementations in the review diff).

## 2. Findings Table
| Severity | File:Line | Concrete Scenario | Observed vs Expected | Bug Class & Siblings | Minimal Fix |
|---|---|---|---|---|---|
| **P1** | `src/image_generation_client.py:356-370` | Generation request against external runtime (`sglang_diffusion` or `vllm_omni`) with accepted `enhanced_prompt`. | **Observed**: `body["prompt"]` is set to `request.prompt` (plain unenhanced text); lines 367-370 only set `extension["enhanced_prompt"]` for `managed_weellm`. External endpoint receives unenhanced prompt, while delivery evidence binds `enhanced_prompt_sha256` as `accepted`.<br>**Expected**: Requirement 4 demands generation use the enhanced prompt when present. External OpenAI endpoints must receive `enhanced_prompt` in `body["prompt"]`. | Payload construction parameter omission / silent field drop. Sibling: sending unenhanced prompt to diffusion model while attesting enhancement in audit metadata. | `if self._settings.runtime == "managed_weellm": body["prompt"] = prompt; if enhanced_prompt is not None: extension["enhanced_prompt"] = enhanced_prompt`<br>`elif enhanced_prompt is not None: body["prompt"] = enhanced_prompt` |
| **P2** | `src/image_generation_client.py:347-355` | `enhanced_prompt` generated under `managed_weellm` whose loaded qualification evidence omits `"enhanced_prompt"` from `supported_fields`. | **Observed**: Raises `GenerationError("runtime_field_unsupported", param="enhanced_prompt")`, crashing the user job with HTTP 502.<br>**Expected**: On runtime extension incompatibility, generation must fall back to plain prompt and record the reason, not fail the entire generation request. | Hard failure on advisory feature rejection. Sibling: failing job when downstream extension is unsupported rather than falling back. | Catch unsupported field check or reset `enhanced_prompt = None`, log `lineage["reason"] = "runtime_field_unsupported"`, and proceed with plain prompt. |
| **P2** | `src/prompt_enhancement.py:65` | Enhancer returns any rewritten prompt where `candidate != original`. | **Observed**: `preserved_prompt` returns `"semantic_preservation_unproven"`, forcing fallback to plain prompt. Exactly 0% of rewrites can ever be accepted in production.<br>**Expected**: Acknowledged as PM decision pending user review, but creates a complete functional dead end until validator contracts exist. | Overly restrictive preservation gate / no-op feature lock. Sibling: zero-coverage semantic equivalence gates. | Implement structured entity/count/negation validator or formally retain PM decision pending user review. |

## 3. Pre-Mortem Attack Coverage
*Note: Test implementations were omitted from `notes/a1-delta.diff`; test names below are those cited in `notes/R3_VLM_SELECT_TASK.md` and cannot be verified from the diff alone.*

| Attack | Status | Implementing Code | Test Named in Diff / Handoff | Notes |
|---|---|---|---|---|
| ATK-01 (Projector Mismatch) | Covered | `src/vlm_selection.py:101-109, 131-134` | `test_projector_pairing_mismatch_refused` | Enforces approved checkpoint & mmproj SHA-256 pair |
| ATK-02 (Chat Template Mismatch) | Covered | `src/vlm_selection.py:90-98` | `test_unqualified_tuple` | Enforces `qwen3.5` family check before setup |
| ATK-03 (Unqualified Quantization) | Covered | `src/vlm_selection.py:90-98` | `test_unqualified_tuple` | Only `UD-Q2_K_XL` + `gguf` + `llama_cpp` eligible |
| ATK-04 (Inferred from Filename) | Covered | `src/vlm_selection.py:56-70` | `test_filename_never_supplies_missing_identity` | Explicit fields required; filenames never parsed |
| ATK-05 (Schema Degradation/Bypass)| Covered | `src/prompt_enhancement.py:240-242` | `test_output_locally_validated_even_if_http_schema_is_ignored` | Local `validate_json_bounded(EnhancementOutput)` |
| ATK-06 (Thinking Parameters) | Covered | `src/vlm_selection.py:2740-2748` | `test_runtime_thinking_and_sampling_allowlists` | Validates against `runtime_adapter(vision.runtime)` |
| ATK-07 (Image Token Overflow) | Covered | `src/vlm_selection.py:2750-2755` | `test_managed_image_and_slot_context_bounds` | Inherits slot context and image bounds |
| ATK-08 (Context Truncation) | Covered | `src/vlm_selection.py:2750-2755` | `test_enhancer_context_output_budget` | Verifies `max_output_tokens < context_size // slots` |
| ATK-09 (Sampling Collisions) | Covered | `src/vlm_selection.py:2740-2748` | `test_runtime_thinking_and_sampling_allowlists` | Reuses runtime adapter parameter validation |
| ATK-10 (Hidden Source Defaults) | Covered | `src/vlm_selection.py:50-54`, `src/image_correction/config.py:1027-1049` | `test_every_descriptor_key` | Strict Pydantic models forbid missing/extra keys |
| ATK-11 (Residual Literal Pins) | Covered | `src/vlm_selection.py:56-70` | `test_unqualified_tuple` | Descriptors use validated string schemas; eligibility gated at setup |
| ATK-12 (Old Model Capability Ev.)| Covered | `src/vlm_selection.py:101-135, 2705-2719` | `test_identity_mismatch` | Hashes, revisions, model_id bound; mutations refused |
| ATK-13 (Evidence Impersonation) | Covered | `src/vlm_evidence.py:2410`, `src/image_correction/qwen_client.py:2083-2108` | `test_tampered_record` | Call identity bound to evidence sink; physical `model_identity` separated |
| ATK-14 (Stale Cache Ledgers) | Covered | `src/vlm_selection.py:2668-2679` | `test_cache_key` | `ledger_cache_key` binds prompt SHA, planner digest, config digest |
| ATK-15 (Enhancement Drops Req.) | Covered | `src/prompt_enhancement.py:214-216` | `test_ledger_and_verifier_authority_remain_original` | Ledger strictly derived from unenhanced original prompt |
| ATK-16 (Enhanced Text Leaks) | Covered | `src/image_correction/correction_review_operator.py:1215`, `src/prompt_enhancement.py:214` | `test_ledger_and_verifier_authority_remain_original` | Verifiers check against original prompt ledger |
| ATK-17 (Mutates Counts/Identity)| Covered | `src/prompt_enhancement.py:65` | `test_unproven_counts_negation_binding_language_fallback` | Strict equality fallback (`candidate != original`) |
| ATK-18 (Language/Unicode Corr.) | Covered | `src/prompt_enhancement.py:65` | `test_unproven_counts_negation_binding_language_fallback` | Non-identical text fails closed as unproven |
| ATK-19 (Generator Token Overflow)| Covered | `src/prompt_enhancement.py:253-255` | `test_selected_generator_token_budget` | Preflight checks `budget.count(prompt) <= generator_limit` |
| ATK-20 (Oversized 8 GB Alloc.) | Covered | `src/vlm_selection.py:90-108, 2757-2760` | `test_managed_multiple_role_topologies` | Only approved 2B tuple eligible; blocks multiple managed pools |
| ATK-21 (Lease Stranding on Stop)| Covered | `src/image_correction/qwen_service.py:2201-2240`, `src/image_correction/vlm_gateway.py:2436` | `test_failed_replica_stop_keeps_lease` | `QwenLeaseStrandedError` returned as HTTP 503 |
| ATK-22 (Silent Serialization) | Covered | `src/image_generation_client.py:249-256`, `src/image_correction/qwen_client.py:1865` | `test_gateway_overlaps_admitted_requests` | Concurrency admission condition and lease timeout guarded |
| ATK-23 (Unverified Assumption) | **Open** | None | `not_run` | Live R3-E2E quality gate evaluation omitted per task brief |
| ATK-24 (Unpaired Rater Bias) | **Open** | None | `not_run` | Randomized double-blind evaluation omitted per task brief |

## 4. User Requirements Check
| Requirement | Status | Evidence & Verification Path |
|---|---|---|
| 1. VLM selectable per role by validated config (family, model, artifacts) with Qwen3.5-2B GGUF + projector 8 GB default | **PASS** | `src/vlm_selection.py:56-135, 2635-2658`; `configs/dev.yaml:1871-1903`. All profiles declare `vlm.providers`, `vlm.roles`. |
| 2. Called through openai library at configured endpoint, never assuming localhost or falling back to public provider | **PASS** | `src/image_generation_client.py:163-193`, `src/vlm_selection.py:2730-2735`. External endpoints mandate HTTPS and service credential; loopback explicitly validated. |
| 3. Prompt enhancement enabled false in committed profiles | **PASS** | All 21 profile deltas in `notes/a1-delta.diff` set `vlm.enhancement.enabled: false`. |
| 4. On failure plain prompt is used and cause recorded | **PASS** | `src/image_generation_client.py:283-305`, `src/prompt_enhancement.py:203-209, 256-285`. Sets `status: fallback` and records specific reason code. |
| 5. Enhancement call budget default 1 with no repair | **PASS** | `src/vlm_selection.py:2629` (`calls_per_request: StrictInt = Field(ge=1, le=1)`), `src/prompt_enhancement.py:226` (`calls = 1`). No retry loop. |
| 6. Legacy keys refused with migration message | **PASS** | `src/image_correction/config.py:1028-1031, 1045-1046, 1136-1145`. Refuses `qwen_provider` and `stage_providers` with explicit migration messages. |
| 7. Enhanced prompt used only when existing validators prove original requirements preserved, no extra model call | **PASS** | `src/prompt_enhancement.py:48-68`. Validates `RequirementLedger` status and verdict; no secondary model call. |
| 8. draft_rater out of scope | **PASS** | Explicitly out of scope per brief; omitted from delta. |
| 9. Generation uses enhanced prompt when one exists else plain prompt | **FAIL** | `src/image_generation_client.py:356-370` (Finding P1: external OpenAI endpoints send unenhanced plain prompt even when enhancement is accepted). |
| 10. Selected model identity and artifact hashes bound into evidence | **PASS** | `src/vlm_selection.py:303-319`, `src/image_correction/qwen_client.py:2083-2108`, `src/image_correction/vlm_evidence.py:2410`, `src/image_generation_client.py:442`. |

## 5. What Could Not Be Checked
1. **Test code and test execution**: `notes/a1-delta.diff` includes 0 test files (only 21 YAML and 21 python source files). Test names cited in `notes/R3_VLM_SELECT_TASK.md` could not be verified from the diff.
2. **Live model/GPU inference and VRAM**: No commands were run and no GPU calls permitted; cannot verify real VRAM consumption on 8 GB GPU or H200.
3. **Mypy and Ruff verification**: Cannot run linters or type checkers; handoff reports candidate had 358 inherited mypy errors in test files.
4. **ATK-23 and ATK-24**: Quality gates and rater blinding were intentionally not run per task scope.

## PM corrections/triage (2026-10-09)
- **P1 rejected (wrong premise):** `normalize_generation` sets `GenerationRequest.prompt` to the enhanced prompt when one exists (`image_generation.py:362,400`), so `body["prompt"] = request.prompt` (`image_generation_client.py:357`) already sends the enhanced prompt to external runtimes; only managed WeeLLM sends the plain prompt plus the `enhanced_prompt` extension (`:367-370`). Requirement 186 holds.
- **P2 "runtime_field_unsupported" -> P3:** the refusal is fail-closed; the better fix is a configuration-time refusal when enhancement is enabled for a managed WeeLLM listener whose qualification lacks `enhanced_prompt`. Not blocking.
- **P2 "exact equality" -> not a defect:** it implements R-184 literally (existing validators cannot prove equivalence of altered text and no extra model call is allowed), so every rewrite falls back to the plain prompt. This is a product consequence; raised to the user as a question.
- Test files were not in the diff given to Gemini (PM packaging gap); test coverage is left to the Opus review.
- Net Gemini result after triage: no P0-P2 finding.
# Language-model-first completion settings

Purpose: migrate R-261/R-255 artifact setup, verification and qualification choices out of source defaults. Use this note when updating an existing profile or renewing qualification evidence. Implementation and bounded CPU results are tracked in [G9c](../../tasks/R3_LANG_MODEL_FIRST_TASK.md); no live model qualification is claimed.

| Profile home | Required values when the section is present | Validation and use |
|---|---|---|
| `model_setup` | `bootstrap_lock_poll_seconds`, `bootstrap_max_extracted_bytes`, `release_download_timeout_seconds` | Finite positive poll/download timeouts and positive integer extraction budget; passed to artifact acquisition. Offline verification grants no acquisition authority when these budgets are absent. |
| `verification` | `max_response_bytes`, `max_prompt_bytes`, `max_images` | Positive integers carried to the selected verifier, including the local route. Provider-specific escalation/count routes retain their own explicit budgets. |
| `qualification` | `vram_return_tolerance_mib`, `empty_mask_max_mae`, `outside_mask_max_mae`, `edit_region_min_mae` | Nonnegative integer VRAM tolerance; finite nonnegative preservation errors and positive edit error floor. Qualification refuses an absent section. Reports carry the criteria and loaders require equality with the current profile. |

Committed profiles state their previous operational values explicitly. Qualification criteria are accepted in correction and editor profiles; unrelated standalone services do not acquire this section. Changed profile/source identities stale old evidence: renew qualification through its authorized procedure, never rewrite a digest pin to make an old report pass.

Cold-start runs require `--clock-slack-seconds` (finite, nonnegative), alongside their explicit VRAM tolerance. Images Edit polling accepts a positive configured interval. Host support uses the configured `min_host_contact_fraction` in the mathematical range `(0, 1]`; source imposes no quality floor. A human F4 placement remains one kind because its reviewed group and source attestation bind one total; automatic ADD has a separate multi-kind protocol.

Reviewed prompt admission checks Unicode readability and refuses controls, invalid scalars and lossy decoded views; it does not determine language or meaning. A valid JSON UTF-16 surrogate pair decodes to its one supplementary scalar; lone surrogates still refuse. Model fields and structured identities retain semantic authority. Word-form generation plans supply ordered per-case `claim_numerals` records containing `value` and exact `quote`. Every record must match the planned structural quantity and be consumed once; missing, extra and mismatched records refuse. No spelling table, morphology rule or automatic numeral translation participates. The authored quote's meaning requires artifact/model review.

Verification status: source migration and tracked CPU regressions implemented; executed checks, limitations, digest drift and the exact host remainder are recorded in G9c. No provider call, GPU inference or visual quality claim is part of this change.

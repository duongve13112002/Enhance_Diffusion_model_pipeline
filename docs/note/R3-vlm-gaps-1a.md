# Remaining VLM stages selectable by provider (T-VLM-GAPS-1A, decision 555 part 1A)

Task: [R3_VLM_GAPS_1A_TASK.md](../../tasks/archive/closed-20261231/R3_VLM_GAPS_1A_TASK.md); pre-mortem: [R3_VLM_GAPS_1A_PREMORTEM.md](../../tasks/archive/closed-20261231/R3_VLM_GAPS_1A_PREMORTEM.md). Requirements R-261, R-236, R-262; decisions 309, 315, 457, 537, 555. Status: built and tested with labelled doubles; no live call, no key read, no GPU, no network. Every committed profile keeps today's behaviour (`local`).

## What changed

| Part | Stage | Selection (validated profile value) | Result |
|---|---|---|---|
| A | Count | `count_verification.route: gemini`; method-B source counter `gemini` | One single-image Gemini reading per row ([`gemini_count_route.py`](../../src/image_correction/gemini_count_route.py)) under the Gemini stage `count` (edit jobs only), the per-job cap and the window; `gemini` must be in `verification.attesting_providers` (decision 537). Never an agreement member; `use: attest` needs a bound qualification report and none exists for this route, so a Gemini count never attests alone (decision 309). |
| B | Prompt enhancement | `vlm.enhancement.provider_id: local \| gemini` | Text-only Gemini rewrite under stage `prompt_enhancement`, same ledger checks and candidate ledger as the local enhancer (extraction method `gemini`). Claude stays the decision-236 escalation and is refused beside a Gemini primary. Enhancement never attests; a skipped or refused call falls to the plain prompt, never to the local model. |
| C | Auto-reference **planning** judges (negation, reference audit) | `correction.references.judge_provider_id: local \| claude \| gemini` | `gemini` runs both judges on stage `reference_judge` (edit jobs only: generation retrieval freezes local bundles, so no generation judge exists; the per-job limit is `correction.references.judge_max_calls_per_job`, and the profile needs `send_images` with room for two images in one call). `claude` is refused at load ("not available yet"). A cloud judge writes a `judge-execution-v1` receipt and the bundle carries `destination: cloud`; local evidence bytes are unchanged. The identity judge belongs to the route's visual verifier and is not part of this part. |
| D | Failure-capture directories | `requirement_planner.audit_failure_capture.directory` and the planner capture | A capture directory may not overlap any directory or ledger the run owns, nor the request `output_dir`. |

## Why it is safe

- **One ledger, one window.** All three Gemini stages run through the existing `GeminiVlmProvider`; a stage is listed exactly when its provider is `gemini`, its limit must hold at least one call, and a budget refusal records nothing. The call order stays checks, key, client, reservation, dispatch.
- **Stage modes.** `GEMINI_VLM_STAGE_MODE_SETS` states which modes a stage may run (`reference_judge`: edit; a stage with two modes is still supported by the provider, none uses it now). `admission_refusal` binds the (mode, job digest) pair to the asyncio task, so concurrent generate and edit jobs never share a mode.
- **Judge receipt.** `auto_reference_judge_receipt.py` binds every planning judge call of one request to the ledger digest and the reply digests; `verify_judge_receipt` refuses a missing, extra, reordered or foreign call. `destination` is `cloud` exactly when a receipt exists. A refused cloud policy sends nothing; the receipt then has no calls and the verdicts are `unsupported` / `not_audited`.
- **Guarded references.** An automatic reference reaches the provider only inside `release_to_transport`; the two new call sites are pinned in `tests/unit/test_auto_reference_reader_inventory.py`.
- **Attestation.** A verdict attests only when `verification.attesting_providers` lists the provider (decision 537); none of A, B or C adds an attesting path.

## Part D: the overlap rule

Directories are compared component by component, never by string prefix. A component is NFC-normalised, case folded through upper case and back (so a dotless `i` meets `I`), stripped of trailing dots and spaces, and `./`, `//` and backslashes are normalised. Two directories overlap if equal or nested either way; a file neighbour overlaps if the capture is its directory or contains it. At load the validator compares the capture against 14 owned directories and files (`RuntimeSettings.capture_neighbours()`); at write the real (resolved) paths are compared again, also against the request `output_dir`, before and after the directory is made, so a link or junction swapped in after load is refused. A refused write records the label `failed` and writes nothing. Planner invocations carry no run directory, so a planner capture gets the neighbour guard only (residual). Fix round 1 added the `runs` root itself: a capture directory must be a proper subdirectory of `runs`, lexically at load and resolved at write (a link planted to `runs` itself is refused, label `failed`). A store whose `artifact_root` is `runs` owns every capture directory and is refused by the overlap rule; no committed profile does that.

## Tests

| File | Covers |
|---|---|
| `test_vlm_gaps_1a_count.py` | Part A: spelling, validators, reading, caps, refusals, no SDK import |
| `test_vlm_gaps_1a_enhancement.py` | Part B: profile, ledger checks, lineage, no images, secrets, deadlines |
| `test_vlm_gaps_1a_ledger_modes.py` | stage-mode table and per-task binding |
| `test_vlm_gaps_1a_judge_config.py`, `_judge_adapter.py`, `_judge_receipt.py`, `_judge_evidence.py`, `_judge_stage.py` | Part C: profile, provider adapter, receipt, evidence, end-to-end stage |
| `test_vlm_gaps_1a_capture_overlap.py` | Part D: lexical, Unicode, Windows alias, link and junction cases, the `runs` root, Hypothesis laws |
| `test_vlm_gaps_1a_coordinator.py`, `_count_identity.py`, `_imports.py` | Fix round 1: the job-prompt digest at the coordinator, the count-identity and admission cases, and no-SDK imports |

## Residuals

- A cancelled SDK call inside `GeminiSourceCounter` becomes a `counter_failed`/`counter_refused` record (tested in fix round 1).
- A cancel before the ledger reservation leaves a failed receipt entry without a ledger row; `finish` refuses it (fail-closed).
- Negation mode `vlm` is refused beside the Gemini merged edit planner (two judges would decide), so the Gemini negation call is reachable only in a profile that grants `reference_judge` without `edit_planner`; no committed profile does, and the stage limit must then hold two calls (`test_the_stage_limit_also_holds_the_negation_call_in_mode_vlm`).
- The Claude judge role is refused at load; the generation reference verifier, the model-memory confirmers and the SAM concept call are batch 1B.
- `configured_judge_identity` is the production check that a built Gemini judge is the one the profile names; stored evidence is validated by the `JudgeExecutionReceipt` model (its `schema_version` is a literal). The ledger check of a receipt happens once, in `GeminiReferenceJudge.finish` (both directions); stored evidence is not re-verified against the ledger later.
- Enhancement lineage stores only SHA-256 digests of the Gemini ledger call ids.
- Live effect of every Gemini stage: `not_run` (no call made).

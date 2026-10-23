# Gemini as a VLM provider of the registry (R3-VLMN-R3)

Task: [R3_VLMN_R3_TASK.md](../../tasks/R3_VLMN_R3_TASK.md). Requirements R-261, R-265; decisions 130, 365, 450, 454, 456, 457, 458, 475. Status: built and tested with labelled doubles; no live call, no key read, no GPU. Not merged before run 439.

## What it is

`gemini` is the third provider of the VLM provider registry (`local`, `claude`, `gemini`). The adapter ([`gemini_vlm_provider.py`](../../src/image_correction/gemini_vlm_provider.py)) sends the provider-neutral request to the Gemini Developer API through `google-genai` 2.23.0 and returns a `ProviderReply`. Route A (the concept pick) is its first and only consumer. It is a labelled, budgeted cloud arm: off in every committed profile, never Qwen 2B evidence, and it never attests a verdict.

| Question | Answer |
|---|---|
| Where it is configured | The top-level `gemini_vlm` block ([keys](../../configs/README.md#gemini-vlm-provider-keys-r3-vlmn-r3)); route A selects it with `concept_selection.provider_id: gemini`. Every value is a profile value, a missing one is refused, a cap is an integer or an explicit `null`. |
| What bounds the spend | One durable ledger of its own (`gemini_vlm_ledger.py`): per job, per day, per key and day, per stage, an API-error stop, the window ceiling over a pre-registered job manifest (pinned by sha256), and a monthly USD guard from the profile's price row (the worst case is reserved before the call). Neither the Claude nor the older Gemini ledger is touched. |
| What the request carries | Text; images only behind the required `send_images` flag, fitted through `image_transfer` (decision 458). The key is read per call, handed to the SDK and never logged or stored. |
| Identity | A reply is the configured model only if `model_version` equals the profile model byte for byte (`identity_verified`); otherwise the keyword ends `model_unverified` and no pick is made. What the hosted alias really echoes is **unknown until a live check** (a separate per-run go of the user). |
| Failure codes | Closed `vlm_gemini_*` reasons inside the adapter; the stage records the neutral `provider_error` / `provider_timeout`, never a `claude_*` code (those stay for provider `claude`). A 5xx, a network error or a timeout after the dispatch settles the row `ambiguous` (it counts as spent). A job id reused under another registered job is refused with `job_not_admitted`. |
| One task | `admission_refusal` stores the job binding in a context variable and `complete` reads it, so both must run in one task; a `complete` in another context, or after a refused admission, raises `job_not_admitted` and reads no key (tests: `test_gemini_route_a_stage.py`). |

## Records

A route-A record names its provider; the writer emits the lowest version that can name it, so `claude` and `local` records (run 439 evidence) are byte-identical to before.

| Version | Provider ids it may name |
|---|---|
| 1, 2 | the retired `claude-api`, `vlm-role` |
| 3 | `claude`, `local` |
| 4 | `claude`, `local`, `gemini` (a version-3 record never claims `gemini`) |

A Gemini record: `evidence_class` `experimental_gemini_route_a`, `route` `gemini_cloud`, `qwen_2b_evidence` false, `arm_role` `concept_select` (the stage), `arm_id` and `window_decision` of the `gemini_vlm` window, `vlm_stage` absent. The preflight gate (`scripts/r3_e2e/preflight_check.py`) proves such a record against the Gemini window of the profile (arm id, decision and window key), never against a Claude arm. `vlm_arm.py` adds a `concept_select` row to the role table for a Gemini route A and leaves the two merged-call arm labels alone (open for the PM: a distinct arm label would touch every report reader).

## The pinned client (security bug class, decision 130)

`google-genai` 2.23.0 builds a client without `base_url` from `GOOGLE_GEMINI_BASE_URL`, and the request carries the API key: an environment variable could send the key and the prompt to any host (a test shows the unpinned SDK doing it). Every `genai.Client` of the project now comes from [`gemini_client_pin.py`](../../src/image_correction/gemini_client_pin.py): `vertexai=False`, the Google origin written out, redirects off (`follow_redirects` false in both transports), and a foreign host, a true `follow_redirects` or a caller-supplied HTTP client refused. Sites: this provider, the editor, the planner, the generator, the reference smoke, the planner and multimodal probes, `gemini_smoke` (two entry points) and the VLM diagnostic. `test_gemini_client_pin.py` checks the helper against the real SDK under a hostile environment, one check per site, and an AST ratchet that fails on any other naming of the SDK client class in `src/`.

Because the helper is imported by the Gemini editor and smokes, their hashed implementation scopes moved (the branch merges after run 439): `flux2_private_http`, `images_edit_served_evidence` (served and capacity-one), `qwen21_qualification`, `gemini_reference_smoke`, `gemini_smoke` (`_implementation_sha256`) and `scripts/wp9_gemini_diagnostic.IMPLEMENTATION_SOURCES` now include `gemini_client_pin.py`; evidence bound to those scopes before this change is stale.

## Known limits

- `scripts/r3_e2e/pcr2_measure.py` (the run-439 harness) handles `claude` and `local` only and fails closed for `gemini`.
- No live call was made: the real `model_version`, the hosted price table and the behaviour under real 4xx/5xx replies are unverified (doubles only).
- The record schema is verified by tests, not by a real job.

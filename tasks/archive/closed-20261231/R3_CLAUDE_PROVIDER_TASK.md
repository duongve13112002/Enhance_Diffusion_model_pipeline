> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-PROVIDER — attempt 1

- **Status:** fix round 1 complete for independent delta review; release acceptance pending. Initial broad selection retains ten inherited failures; fix-round regressions and static checks pass.
- **Branch:** `r3-claude-provider-20261008`, based on `r3-integration-20261008`; no Git writes, commit or push.
- **Assignment:** requested GPT-6.1 Sol/high effort; runtime model attestation is unavailable. No agents or skills were invoked. Dates: research 2026-10-08, final checks 2026-10-09.
- **Authorization:** user decision 193; current trust decision 196 and approved EXIF decision 194d. Earlier decision 194a history is superseded.
- **Bounds:** no real credential inspection, external/provider calls, installs, downloads, GPU or production model loading. Existing required CPU tests include labelled local loopback servers; new Claude HTTP tests use SDK-layer MockTransport or an injected client protocol. The smoke script was not executed, including dry-run.

## Configuration impact

The task template was copied and the initial Claude impact/research table completed before the first runtime edit. New optional `RuntimeSettings.claude` has explicit fields in dev/H200/Claude example, SHA-bound provider facts, three role budgets and durable runs paths. `max_prompt_bytes` makes the existing prompt limit explicit. User decision 194a adds required `verification.independence_scope` to all 36 runtime profiles, provenance and verifier settings; no source default. Cache TTL is required explicitly to avoid the SDK's material 5m default. Operational values are audited below. Cloud has no local weights/device/dtype/GPU/steps/guidance/seed/warm-pool choices; existing configured planner/correction admission applies, and every HTTP call closes its client. Local image work is bounded by configured bytes/count and snapshot geometry; RAM/performance was not measured.

**Process disclosure:** the decision-194a impact amendment was recorded after its initial policy edit, rather than before it. Initial Claude impact preceded code; cache-TTL impact preceded its edit. This sequencing miss is not presented as compliant pre-edit evidence.

## Research evidence

SDK paths below are relative to the canonical `.venv/Lib/site-packages`; read raw installed source unless marked otherwise. API facts are supplied research/primary-document summaries, not a new fetch or live experiment.

| Question | Source/version and location | Finding | Evidence class |
|---|---|---|---|
| Inputs and errata | `.tmp/pm-input/N069-claude-api-provider.md`, pre-mortem, `STATUS-decisions.md`, `n069-review-gemini-20261008.md`, read fully | Proposed APIs/design reused; review's missing-source claims corrected to `src/image_correction`; no unrelated enhancement/rater seam | supplied raw research / source inspection |
| Constructor/environment | anthropic 1.12.1 `_client.py:589-722`; credentials `_constants.py:38-53`, `_providers.py:88-128` | Explicit api_key/base_url/timeout/http_client/max_retries supported. Key/auth/profile/federation discovery plus webhook/base-url/custom-header env paths exist. Reject every ANTHROPIC_* name, including future names, without inspecting values | source-verified |
| Retry/redirect/close | `_base_client.py:1625-1634,1791-1795,1883-1931`; redirect setdefault plus explicit http client false | SDK retry budget zero prevents retries; HTTP retries zero; explicit follow_redirects false supported; async close owns HTTP client | source-verified |
| Messages/schema/thinking | `resources/messages/messages.py:2455` AsyncMessages.create; `types/output_config_param.py:11-25`, `thinking_config_adaptive_param.py:11-22`, `base64_image_source_param.py:12-20` | output_config.format/effort, max_tokens, thinking type/display, inference_geo and base64 image blocks are actual SDK parameters | source-verified |
| Response/error types | `types/message.py:17-117`, `_exceptions.py:57-179` | Content union has text/thinking blocks; exact model field; stop reasons; status, validation, connection/timeout errors. Select text by type and map fixed local outcomes | source-verified |
| HTTP/log boundary | httpx2 2.12.0 `_transports/default.py:275-286`; anthropic `_base_client.py:533-553,2046-2078`; httpcore2 2.12.0 `_trace.py:12-85` | trust_env/retries knobs exist; SDK debug logs headers/exceptions; HTTP-core debug can log raw headers first. Bound/sanitize responses before SDK and refuse real HTTP-core DEBUG at startup and dispatch | source-verified |
| Models API | anthropic `resources/models.py:210-275`, `types/model_info.py`, `model_capabilities.py` | retrieve returns max_input_tokens, max_tokens, lifecycle and selected capability flags. Used only by explicit live smoke | source-verified; live not_run |
| Cache TTL | `types/cache_control_ephemeral_param.py:12-23` | 5m/1h accepted, hidden default 5m. Expose explicit nullable TTL and reject ignored combinations | source-verified |
| Model limits | [Models overview](https://platform.claude.com/docs/en/about-claude/models/overview), PM primary-document summary via fetch 2026-10-08; N069 vision/structured-output source summaries | Haiku/Sonnet/Opus: 1M context/128K synchronous output; decimal inventory values. Haiku adaptive/disabled, medium default, retirement not before 2027-10-07; Opus always thinking. Fable always-thinking fact recorded as excluded because complete limits were not supplied. Batch 300K not used | primary documentation summary; no live qualification |
| Image normalization | Pillow 12.3.0 `ImageOps.py:690-744`, `ImageCms.py:370-488,745-790`; project `image_headers.py` and Gemini inline-byte path | EXIF transpose returns a copy; profileToProfile performs sRGB transform, alpha retained. Common header reader reports oriented geometry. Planner binds encoded/declared/transfer geometry; spatial EXIF 2-8 refuses before that reader. Gemini does not transpose inline bytes; original proposed matching claim was incorrect | source-verified / CPU doubles |
| JSON/ledger helpers | project `json_depth.py`, `resources.py`, Gemini seams; Python contextlib closing; canonical SQLite 3.49.1 experiment | Shared bounded JSON and non-abandonable operations reused. BEGIN IMMEDIATE tested for last-slot concurrency. SQLite context exit commits/rolls back but leaves handle usable; 25 test-owned connections now explicitly close while retaining transactions | source inspection / labelled CPU experiment |
| Package isolation | canonical Python, pip 25.0.1; anthropic 1.12.1, httpx2/httpcore2 2.12.0, Pillow 12.3.0, Pydantic 2.13.5, Hypothesis 6.168.3 | Worktree/copy import origin asserted; canonical environment read-only. Dependency pin beside google-genai, no install/lock claim | environment inspection |

**Unconfirmed:** N069's adaptive+structured runtime combination, maxItems (omitted), alias response exactness, API-error/Models billing, high-resolution tier applicability, xhigh/max coverage and per-request grammar latency. Source summaries are not qualification evidence.

## Design as built

- Optional Claude block selects primary/fallback, audit and verification independently, sharing one configured model and durable ledger. Primary/fallback and Gemini/Claude fallback conflicts refuse. SDK/transport have zero retry, no redirect or environment proxy. Startup, pre-dispatch and official factory enforce environment/version and retry invariants.
- Separate SQLite ledger: unique call/request/role/token binding, atomic global/role/error holds, one dispatch claim, immutable terminal settlement. Every HTTP 200 is `succeeded` for accounting, even refusal/schema/truncation; receipt records `response_identity_verified` separately. Unknown dispatch is ambiguous. Process death leaves reserved/dispatch holds charged across restart without stealing active reservations; no automatic lease reclamation. API errors stop at 20, successful/ambiguous calls at 60; changing budget identity cannot reset history.
- Projection strips rejected/unconfirmed bounds, preserves semantic constants/enums/required/property data and rechecks existing strict local models. Exact response model, one text block, fixed error messages, no speculative Claude JSON repair. HTTP/body/text/depth/context bounds precede or protect parsing; context includes image labels. Call evidence contains identities/digests/usage/normalization metadata, no credentials or image bytes.
- All image byte/media/count/geometry checks precede reservation. Planner can normalize EXIF and sRGB; originals and transfer identity are recorded, including encoded versus displayed dimensions. Audit/verifier refuse every EXIF 2-8 with canonicalize-upstream reason and never rotate/flip spatial evidence.
- `verification.independence_scope` separates policy trust/independence from the factual relation. Provenance relation is derived from explicit validated provider/model IDs, with exact protocol role aliases, never model-name inference. `trust_all` can pass self-verification with `independent_visual_evidence=false`, `trusted_visual_evidence=true`, relation `same_model`. Model/provider policies apply their precise comparisons. Reviewed Luna stays non-production under all scopes.
- Evidence source choice: retain closed `live_service`; explicit `claude-api`, exact model and `anthropic-1.12.1` distinguish cloud/local. Existing prompt revisions reused. Result gate, composite acceptance and final-decision consumers preserve trusted versus independent facts. R1 replay composition explicitly receives the configured policy.
- Claude audit activation and execution are unsupported until a provider-neutral approval receipt exists. Internal strict audit/persistence contracts remain; no paid audit call or Qwen receipt is fabricated. Guarded automatic-reference Claude verification is also unsupported. No enhancement/rater code or stubs.
- `scripts/claude_vlm_smoke.py` defaults dry-run, explicit --live plus policy/role needed; at most four calls including Models and three Messages probes, charged conservatively and counts printed. It does not qualify visual quality/reference dependence.
- Gemini runtime seams and VLM role enum are byte-equivalent after Git LF normalization: [report](../.tmp/claude-a1/reports/unchanged-provider-seams.json). Four evidence-manifest constants gain the full nine-module Claude import closure, with no Gemini transport/ledger change.

## Pre-mortem tracked test rows

Abbreviations under `tests/unit/`: C=`test_claude_config.py`, H=`test_claude_client.py`, L=`test_claude_call_ledger.py`, S=`test_claude_schema.py`, R=`test_claude_roles.py`. Names below omit the `test_` prefix. All listed tracked cases ran; they are labelled CPU doubles, never live evidence.

| Attack/class | Tracked test(s) and adaptation | Result |
|---|---|---|
| Environment injection / future names | H::env_injection_refuses_before_client_or_credential; environment_rechecked_at_dispatch (13 names) | pass |
| Credential reflection/artifacts/debug | H::typed_api_errors_are_free_but_stop_limited; SDK HTTP-layer reflection tests; request_cannot_reflect_key_into_sdk_debug_or_budget; real_http_debug_rechecked_immediately_before_dispatch | pass |
| Model alias/Unicode drift | H::model_identity_is_byte_exact; response_identity_verification_is_explicit_in_call_evidence | pass |
| Snapshot drift/unsupported features | C::snapshot_mutation_and_path_overrides_are_bound; snapshot_capabilities_are_enforced; capability_mismatch_refuses_before_client_creation; snapshot_identity_uses_committed_lf_bytes | pass |
| Independence spoof | R::configured_independence_table (54 cases, all scopes/providers/relations); explicit_role_aliases_share_lineage; provenance_relation_cannot_be_spoofed; result-gate self-model table | pass; original provider-only expectation superseded by 194a |
| Dispatch/process crash | L::crash_after_dispatch_and_before_dispatch_remain_charged; child_exit_after_dispatch_claim_is_durably_charged | pass; conservative held budget, no unsafe startup reclamation |
| Last-slot concurrency | L::concurrent_last_slot_reservation_is_atomic; global_budget_shared_across_roles_and_role_limit_independent | pass |
| HTTP 200 refusal/token starvation | H::every_http_200_stop_failure_counts; schema_invalid_http_200_is_spent | pass |
| Hidden retries/double dispatch | H::official_client_disables_redirects_proxies_and_retries; official_factory_refuses_retry_override_before_creating_client; L::single_dispatch_identity_binding_idempotent_settlement | pass |
| Thinking preceding text/multiple blocks | H::text_selected_by_type | pass |
| Terminal refusal | H::every_http_200_stop_failure_counts[refusal-safety_blocked] | pass, non-retryable |
| Unsupported wire keywords | S::rejected_or_unconfirmed_keywords_omitted; unknown_schema_constructs_fail_closed; H::strict_local_validator_runs_after_projection_and_counts_failure | pass |
| Truncated JSON/no repair | H::every_http_200_stop_failure_counts[max_tokens]; R::claude_primary_gets_no_speculative_repair | pass |
| Image bytes/count/pixels/context | H::image_snapshot_edge_base64_and_many_image_limits; local-image limit cases; prompt_and_response_nondefault_byte_limits_are_enforced; image_labels_are_included_in_the_context_bound_before_reservation | pass; >20 images uses 2000-edge rule, snapshot count cap 600, profile 20 |
| Order/labels | H::image_order_orientation_and_original_transfer_binding / actual SDK kwargs assertions | pass |
| EXIF/ICC/alpha | H::spatial_roles_refuse_every_noncanonical_exif_before_spend; accept_canonical_or_absent_exif_without_rotation; planner_context_records_every_exif_normalization; displayed geometry and ICC cases; R::public_audit/verifier_exif_acceptance_and_precise_refusal (all 2-8, 1, absent) | pass |
| Negation/quantity | S::projection_preserves_negative_quantity_constants_and_field_names (50 Hypothesis examples); planner_kind_binding_and_indices_survive_projection; R::strict Claude primary ledger | pass |
| Path/platform/proxy drift | C::platform_neutral_path_normalization_and_traversal; H::official_client_disables_redirects_proxies_and_retries | Windows CPU pass; Linux live not_run |
| Error taxonomy/caps | H::typed_api_errors_are_free_but_stop_limited (400/401/402/403/404/409/413/422/429/500/503/504/529); spend_cap_429_is_permanent; unknown_dispatch_outcome_is_ambiguous; L::global_sixty_success_and_twenty_api_error_ceilings | pass |
| Cancellation/concurrent close (sibling sweep) | H::overlap/cancellation/partial-200/close-redaction cases; R::inline_visual_close_cancels_owned_call_and_closes_client | pass |
| Role selection / dropped authority | R::runtime_composes_claude_selected_roles_without_reading_key_or_starting_qwen; claude_observation_audit_uses_real_validator_and_no_qwen_receipt; claude_full_audit_role_uses_existing_strict_audit_plan_schema; cloud policy refusal | pass |

## Configuration audit

Every leaf is explicit in dev/H200/Claude example. C tests are `tests/unit/test_claude_config.py`; H/R/S/L above cover effective behavior. `test_every_declared_leaf_has_a_tracked_override_row` checks completeness.

| Path | Validation/use | Example/default | Override and refusal test | Literal class |
|---|---|---|---|---|
| `claude.enabled` | Strict bool; roles require enabled, enabled requires a role; allow_cloud required | `False`; dev/H200/example | C::test_boolean_switch_override_and_refusal[enabled] | configurable |
| `claude.model_id` | Claude syntax + exact coverage in SHA-bound snapshot at active setup/dispatch | `claude-haiku-5-5`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[model_id] | configurable |
| `claude.api_key_file` | Direct project credential child; containment and credential-role separation | `./.secrets/claude.api-key`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[api_key_file] | configurable |
| `claude.base_url` | Null selects protocol origin; override HTTPS origin, no credentials/path/query/fragment | `None`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[base_url] | configurable |
| `claude.request_timeout_seconds` | Strict float, 0 < value <= 600; per-call aggregate network deadline | `120.0`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[request_timeout_seconds] | configurable |
| `claude.sdk_max_retries` | Strict integer Literal 0, also refused by official factory | `0`; dev/H200/example | C::test_one_attempt_no_retry_are_protocol_refusals (non-default rejected) | safety-bound |
| `claude.max_attempts_per_call` | Strict integer Literal 1; one create/dispatch authorization | `1`; dev/H200/example | C::test_one_attempt_no_retry_are_protocol_refusals (non-default rejected) | safety-bound |
| `claude.max_response_bytes` | Strict integer 1..1048576; HTTP envelope and selected text | `1048576`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[max_response_bytes] | configurable |
| `claude.max_prompt_bytes` | Strict integer 1..1048576; application prompt byte cap | `294912`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[max_prompt_bytes] | configurable |
| `claude.max_output_tokens` | Positive strict integer <= selected snapshot limit; context checked | `4096`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[max_output_tokens] | configurable |
| `claude.thinking_mode` | Closed default/adaptive/disabled/enabled + snapshot support | `adaptive`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[thinking_mode] | configurable |
| `claude.thinking_budget_tokens` | Null or strict integer >=1024 below output; only enabled thinking | `None`; dev/H200/example | C::test_enabled_thinking_budget_is_validated_and_not_ignored | configurable |
| `claude.thinking_display` | Null/omitted/summarized; non-null needs adaptive/enabled | `omitted`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[thinking_display] | configurable |
| `claude.effort` | Null or low/medium/high/xhigh/max; snapshot support; null binds snapshot default | `None`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[effort] | configurable |
| `claude.sampling_temperature` | Null or strict float 0..1; selected snapshot allowlist | `None`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[sampling_temperature] | configurable |
| `claude.response_format_mode` | json_schema/prompt_only; same strict local validation | `json_schema`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[response_format_mode] | configurable |
| `claude.max_images` | Positive strict integer <= snapshot; verification config needs >=2 | `20`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[max_images] | configurable |
| `claude.max_total_image_bytes` | Positive strict integer <= snapshot; original, derivative and full wire caps | `16000000`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[max_total_image_bytes] | configurable |
| `claude.inference_geo` | Null/us/global, wired to SDK parameter | `None`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[inference_geo] | configurable |
| `claude.prompt_cache` | off/system; explicit TTL coherence | `off`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[prompt_cache] | configurable |
| `claude.prompt_cache_ttl` | Null when off; 5m/1h when system caching on, wired to cache_control.ttl | `None`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[prompt_cache_ttl] | configurable |
| `claude.capability_snapshot_path` | Project-contained configs child; active existence, bounded JSON | `./configs/providers/claude-capabilities-20261008.json`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[capability_snapshot_path] | configurable |
| `claude.capability_snapshot_sha256` | Lowercase 64 hex + exact LF bytes SHA-256 | `12bde97bae03ce569e243e55ac1e86bd00948dd184f6970c42097d6232cf1e9c`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[capability_snapshot_sha256] | configurable |
| `claude.ledger.path` | Project-contained runs child, durable; distinct from Gemini ledgers | `./runs/claude-provider/call-ledger.sqlite3`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.path] | configurable |
| `claude.ledger.busy_timeout_ms` | Strict integer 1..60000, wired to SQLite timeout | `5000`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.busy_timeout_ms] | configurable |
| `claude.ledger.max_successful_calls` | Strict integer 1..60, pinned to ledger history | `60`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.max_successful_calls] | configurable |
| `claude.ledger.max_api_errors` | Strict integer 1..20, holds admission for concurrent possible errors | `20`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.max_api_errors] | configurable |
| `claude.ledger.role_limits.planner` | Strict integer 1..global successful ceiling; global budget remains shared | `60`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.planner] | configurable |
| `claude.ledger.role_limits.audit` | Strict integer 1..global successful ceiling | `60`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.audit] | configurable |
| `claude.ledger.role_limits.verification` | Strict integer 1..global successful ceiling | `60`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.verification] | configurable |
| `claude.roles.planner_primary.enabled` | Strict bool; mutually exclusive with Claude fallback | `False`; dev/H200/example | C::test_boolean_switch_override_and_refusal[roles.planner_primary.enabled] | configurable |
| `claude.roles.planner_fallback.enabled` | Strict bool; mutually exclusive with primary and Gemini fallback | `False`; dev/H200/example | C::test_boolean_switch_override_and_refusal[roles.planner_fallback.enabled] | configurable |
| `claude.roles.audit.enabled` | Strict bool; activation unsupported until provider-neutral receipt | `False`; dev/H200/example | C::test_boolean_switch_override_and_refusal[roles.audit.enabled] | configurable |
| `claude.roles.verification.enabled` | Strict bool; uses existing vision verification protocol | `False`; dev/H200/example | C::test_boolean_switch_override_and_refusal[roles.verification.enabled] | configurable |
| `claude.evidence_directory` | Project-contained runs child; exclusive reservation-bound metadata files | `./runs/claude-provider/evidence`; dev/H200/example | C::test_every_config_leaf_has_override_and_refusal[evidence_directory] | configurable |
| `verification.independence_scope` | Required Literal trust_all/model/provider; no default; common standalone section; explicit in 36 profiles | trust_all in all runtime profiles | C::test_verification_scope_override_is_explicit / refuses_invalid_value / has_no_source_default; R::test_configured_independence_table; result gate table | configurable |

Additional retained literals: SDK/version and dated snapshot facts/digests are **artifact-bound**; wire names, closed provider/role/stop enums, evidence revisions, EXIF tag 274, PNG/sRGB derivative encoding/compression 6 and existing prompt revisions are **protocol-bound**; parser caps, credential containment, no redirects/proxies/retries, ledger state/budget limits, debug/reflection guards are **safety-bound**; profile/operator settings are **configurable**; dummy bytes/keys/limits are **test-only**. No known retained literal is classified defect. Remote RAM/VRAM/precision/model files are N/A; local normalization peak/RPC quality/performance remains unmeasured.

## Checks and actual commands

Canonical executable: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (P below). Every test uses PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1, worktree/copy forward-slash PYTHONPATH and pytest -o pythonpath, task-local basetemp/TEMP/TMP/Hypothesis/cache. Runner drops inherited ANTHROPIC_* **names only**, without reading values, for dummy-only child tests; production refusal is unchanged.

- Selection: rg -l required import names in tests, AST-check imports, union touched modules and `test_evidence_hash_scopes.py`: [169 exact paths](../.tmp/claude-a1/reports/delta-test-paths.txt). No full suite.
- Test command shape: `P -X faulthandler -m pytest -o pythonpath=<worktree>/src -o cache_dir=<task>/pytest-cache --basetemp=<task>/<run> [-n 2] <selected paths> -q`. All child/copy runners asserted import origin. No worker crash or hang; injected child exit 7 is an intentional crash-accounting probe.
- Static commands: `P -m ruff check <54 changed Python paths>`; `P -m ruff format --check <same>`; `P -m flake8 <same>`; `P -m mypy --config-file pyproject.toml --cache-dir <task>/mypy-cache`. [Exact Python paths](../.tmp/claude-a1/reports/python-paths.txt).

| Check | Actual outcome |
|---|---|
| Required selection, pre-final | 10,736 passed, 859 failed, 60 skipped, 20 errors; failures diagnosed, not hidden |
| Failed-file rerun after consumer/fixture fixes | 6,242 passed, 14 failed, 42 skipped, 15 errors; subsequent tracked fixes below resolved regressions/teardown |
| Final focused source/roles/config/schema/gates/R1/goldens/parser inventory | 348 passed; full V06 audit and image-label context edge each separately passed after additions |
| Required evidence scope checks + preceding focused run | 391 passed; complete closure/meta/source-import checks included |
| Final Gemini fixture, A9, profile/parser and R1 checks | 109 passed, 1 skipped (directory symlinks unavailable); 25 SQLite test handles explicitly closed |
| Frozen residual probes | 10 failed, 2 passed; all ten failures reproduced on copied HEAD, including a second B3 probe after supplying its missing copied requirement manifests |
| Ruff | All checks passed! |
| Ruff format --check, exact final output | `54 files already formatted` |
| Flake8 | Exit 0, no output |
| Mypy/project configuration | `Success: no issues found in 205 source files` |
| Provider/paid/live/GPU calls | 0; smoke script not run |

Small [check summaries](../.tmp/claude-a1/reports/checks-summary.json), final static outputs and [residual assertions](../.tmp/claude-a1/reports/residual-current.txt) are retained. First inherited-env and test-fixture/formatting failures were corrected; no double was promoted to live evidence.

## Targeted copied-source mutants

All mutations ran under `<worktree>/.tmp/claude-a1/src-copy`, canonical Python, faulthandler, copied import-origin assertion, focused tests, zero workers. Original source never mutated. Eight final variants killed: exact model guard; HTTP200 debit; ambiguous global/role/report debit; single dispatch token state; semantic const retention; configurable model trust; spatial EXIF refusal; request credential reflection. [Exact mutant table/results](../.tmp/claude-a1/reports/mutants.json) and short failure traces retained.

One additional M3a variant removed ambiguous state membership: the tracked test failed with fixed ClaudeLedgerError, proving fail-closed refusal rather than free budget. M3b separately proved an unsafe debit omission is killed by the ceiling assertion. Nine total variants; no survivors or unrun planned mutants. Initial harness missed pytest's `E assert` spelling, then reclassified saved outputs without rerunning unchanged variants.

## Evidence/profile/fixture impact

- Seven stale implementation scopes: Gemini reference, FLUX HTTP, Qwen HTTP, Qwen base, Qwen service, served micro-batch and inherited capacity-one. Full import closure gains nine Claude modules in four manifest constants. [Member inventory](../.tmp/claude-a1/reports/evidence-inventory.json), [scope delta](../.tmp/claude-a1/reports/scope-delta.json).
- Every one of the 36 profile identities changes with explicit trust; dev/H200 also bind disabled Claude. Nine golden configuration pins intentionally updated; original edit/no-op gate pins retained. [Old/new hashes](../.tmp/claude-a1/reports/profile-hash-delta.json). A9 consumer uses renamed current-profile pins; no recorded runs edited.
- Existing different-Qwen-model test remains independent under explicit model policy; same-model fixtures remain untrusted under model. Policy/relation matrix covers Qwen/Gemini/Claude, same model, same provider different model and different providers. Existing low-level fixtures explicitly choose model to retain meaning; all changed test paths are in the commit list.
- [Every profile's verifier inventory](../.tmp/claude-a1/reports/profile-verifier-inventory.json): 18 default Qwen planner/verifier pairs are factually same-model and therefore lack an independent default verifier. They are trusted under the user's trust_all setting. Other profiles have no configured correction pair. No route selection changed.
- Parser inventory adds four bounded Claude rows. Old verification records without explicit policy cannot silently gain trust; required provenance scope/relation revalidation fails closed. Worktree runs JSON inventory: 0 files/0 verifier records. External PM-owned runs inventory not_run; all applicable implementation/profile scopes above require requalification there.

## Residuals and not_run

Ten reproduced HEAD failures remain outside Claude implementation: candidate timeout fixture below existing safety minimum; missing worktree-local venv launcher; B3 deep-error sentinel mismatch; two stale FLUX-first expectations versus existing Qwen-first dev routes; capacity-one CLI missing required path; two Qwen prompt-budget/position qualification failures; support-field inventory missing existing auto_reference_use; installed WeeLLM revision not the approved pin. Exact nodes/assertions are retained. B3 current served-evidence stale failure and semantic-attestation case passed on frozen source; mid-run source edits caused temporary hash invalidation, so no final all-selection-green claim is made.

- **not_run:** live Claude/Models calls, smoke dry-run/live, visual quality, reference dependence, cloud latency/cost, GPU, Linux live/CI/full suite, Linux dependency lock and installs: excluded/unavailable/not authorized; PM owns batch CI and qualification.
- **not_run:** external runs enumeration/rewrite, actual credential loading: outside this worktree/forbidden here. No old evidence changed.
- **Residual:** snapshot marks N069 uncertainties; real response aliases/SDK/API combinations and compressed-response refusal need smoke. HTTP-core DEBUG is precisely unsupported for keyed real transport. Observation-reference and automatic-reference authority/Claude placement routes refuse, documented above.
- **Residual:** ledger intentionally retains unknown crash holds; changing/rolling back operator-owned storage is not a recovery mechanism. Live operational qualification remains required; production_eligible denotes configured implementation eligibility, not measured quality.
- **Process residual:** decision-194a pre-edit impact sequencing miss disclosed above; PM must not infer perfect process compliance.

## Self-review and handoff

Cleanup: removed 778153839 bytes in 45688 files, including 28 journalled failed fixture roots; retained only small cited reports. All recorded runners completed. Independent Win32 process inventory was not_run after access denied; no detached process was started. [Cleanup record](../.tmp/claude-a1/reports/cleanup.json).

Reviewed identity/SDK/evidence binding, budget concurrency and cancellation, enums/fallback seams, exact response parsing and JSON inventory, images/spatial authority, every configuration leaf, profiles, replay/final consumers, docs, dependency pin and cleanup. Fixed findings include exposed API-default cache TTL, oriented-header refusal reason, separate trusted final-decision fact, inline close ownership, bounded snapshot JSON, labels in context bound and LF-bound artifact bytes. No independent acceptance is claimed.

Exact paths for one PM commit: [101-path manifest](../.tmp/claude-a1/reports/commit-paths.txt). PM-owned files, AGENTS/CLAUDE, real credentials, model files and runs remain untouched. No commit/push.

- **Current status:** complete scoped implementation; ready for independent high-risk review, not release acceptance. Broader selected suite retains ten reproduced baseline failures.
- **What was already done:** provider/config/snapshot/ledger/roles/trust/EXIF implementation; tracked pre-mortem/config/property tests; requested import selection; static checks; nine isolated variants; stale-scope/profile inventory and small evidence reports.
- **What the next agent must do:** fresh two-reviewer high-risk review, PM triage of baseline/process residuals; stage only listed paths; qualify live API/model/cost/quality later under a separately authorized budget; refresh stale external evidence and batch CI.
- **What must not be repeated:** no installs, real-key inspection, provider/GPU calls or smoke execution in this attempt; no Git writes/PM file edits; no rerunning unchanged broad checks or mutants without a new reason; no changing Gemini runtime or recorded evidence.

## Fix round 1 — PM merged triage (2026-10-09)

Configuration impact recorded before fix-round runtime edits: independence remains required trust_all/model/provider; policy-derived independence now follows decision 196 while relation records actual canonical identities. All producer provider IDs become explicit allowlisted identities; unknown IDs refuse. Request cloud permission is bound into verification requests/composition with fail-closed defaults. Claude audit.enabled remains explicit false in profiles and enabling it is unsupported until a provider-neutral receipt exists. Claude example gains existing required paths/model_setup/loopback_test_security sections. No new deployment choices or silent material defaults. Override/refusal regressions will cover each changed setting. Runtime cancellation and identical-artifact persistence changes add no settings.

Research: both committed reviews read fully; decision 196 and approved EXIF decision 194d supersede earlier wording. Existing pinned SDK research remains applicable; no new SDK API assumed.

### Resolution and sibling sweep

| ID / class | Built fix and tracked regression (under tests/unit/) | Before-fix evidence |
|---|---|---|
| C-F1 + G-F01 / identity and policy facts | Canonical QWEN_PLANNER_PROVIDER_ID at operator preview, relation proposal, approval, placement publication and WP8 route-facts producers. Fork/placement identity consumers compare the same identity. Unknown IDs, including configured_vision/openai_compatible, refuse before verification dispatch. verification_relation derives the factual relation; verification_trust derives policy trust. Independence additionally requires a non-self relation and follows the configured scope. | Original operator and placement results contained configured_vision; both new integration assertions failed. WP8 facts assertion also failed. Real-producer table failed for all three same-provider cross-model provider-scope rows; unknown-ID refusals and final-decision facts failed. |
| C-F2 / missing request authorization | Job allow_cloud is passed by both Images Edit and Gemini routes into composition, pipeline request, direct verifier and transport. Unbound permission defaults false; inline transport requires a bound job grant. Local Images Edit revalidation refuses a cloud verifier before construction/SAM/spend. Planner and audit job gates retained. | Local route and inline: DID NOT RAISE; direct verifier dispatched the labelled double instead of the expected cloud refusal. Composition refusal absent. |
| C-F3 / Qwen-specific authority | Audit activation is unsupported in RuntimeSettings and ClaudeStageClient.complete. Public audit preserves the spatial EXIF refusal and otherwise returns claude-audit-unsupported before SDK construction/reservation. No Qwen receipt bypass. Both audit protocol tests now expect unsupported. | Configuration accepted audit activation; public audit regression failed. |
| C-F4 / lost owned-operation result | Owned reserve task retains the committed handle. Cleanup adopts its successful result after cancellation and settles cancelled, freeing both ceilings; call ID remains once-only. Sweep: reservation, dispatch, response, settlement, evidence write and client close. Dispatched unknown results remain charged. | Repeated cancellation during the held reserve thread left consumed_or_held=1 with zero HTTP calls. |
| G-F02 / idempotent immutable persistence | Exclusive create retained. Existing bytes must equal the digest-bound content; registry registration is idempotent for the same owner/artifact. Different bytes/digest/metadata refuse without overwrite. | Identical second persistence raised FileExistsError. |
| G-F03 / explicit example declarations | Add paths.project_root, model_setup:null and loopback_test_security:null; load and explicit-presence tests. | The original example actually loaded because service_profile:null does not select standalone validation. The missing-declaration regression fails on its copied original YAML. The review's claimed load failure was not reproduced. |
| C-notes N3 / surviving guard mutants | New ledger collision rows use valid runs paths for both planner and diagnostic Gemini ledgers. Injected credential loader changes the environment after prepare so an injected factory cannot conceal a missing dispatch recheck. | These guards were already correct; new tests kill both reviewer-surviving mutation classes. |

Additional sweep findings fixed: two consumer comparisons still used configured_vision (20 broad-test failures, then 56 producer/fork/placement tests passed); WP8 generated review requests still carried that selector. Known planner setup/ledger/credential failures now remain typed PlannerProviderError, preserving prior planner attempts through the existing taxonomy. ReadTimeout remains a redacted timeout through the SDK rather than becoming a generic connection failure.

### Research additions and notes N1-N8

| Source | Verified finding | Evidence class |
|---|---|---|
| Both committed review files, read fully | PM merged findings define this fix round; trust decision 196 and EXIF decision 194d govern current behavior | supplied review / user-PM instruction |
| resources.py:16-45; claude_call_ledger.py async methods | Non-abandonable wait can rethrow cancellation after the thread committed, losing its return value; retaining/adopting the task result closes the class | source inspection plus deterministic CPU event regression |
| Installed anthropic 1.12.1 _base_client.py:2052-2055 | httpx2.TimeoutException becomes APITimeoutError; preserve a sanitized timeout subclass at the HTTP boundary | primary installed source; HTTP-layer double |
| secrets.py:48-52 | SecretLoadError has a zero-argument constructor and redacted fixed message | local source; labelled dummy-loader regressions |

N1/N2 fixed as classes, including missing credentials. N4 wording now uses 196/194d and four smoke calls. N5: user-owned ignored configs/evaluation/*.local.yaml need verification.independence_scope (current user value trust_all); not inspected or edited. N6: SDK DEBUG can include prompts/image data; N070 documents access-control requirements, without changing global logging. N7: expiry/cancellation after dispatch claim remains conservatively ambiguous unless HTTP 200 was observed. N8: planner normalization lives in call evidence and ledger metadata, linked by call-ID hash, not PlannerAttemptEvidence.

### Fix-round Configuration audit

Existing operational Claude values and profile route selection are unchanged. The following rows supersede affected initial audit/wording rows; no new operator setting was added.

| Value | Validation/use and profile | Override/refusal evidence | Literal class |
|---|---|---|---|
| verification.independence_scope | Required trust_all/model/provider; same committed profile values; relation always factual, flags follow scope | real_producer_identity_policy_table; existing three-scope matrix; provider_scope_final_decision_has_consistent_facts; existing override/invalid/missing tests | configurable |
| claude.roles.audit.enabled | Explicit false in dev/H200/example; true refuses for missing provider-neutral receipt | audit_configuration_and_public_role_refuse_before_spend; existing boolean/schema override; both public protocols refuse | configurable; unsupported boundary safety-bound |
| Request allow_cloud and composition/transport grant | Strict request bool; route forwards actual reviewed job policy; absence/other truthy values cannot grant cloud | local_images_route_denies_cloud_verifier_before_factory; composition_denies_job_cloud_before_factory; public_verifier_denies_job_cloud_before_spend; inline_denies_unbound_request_policy_before_images; positive verifier tests explicitly grant | safety-bound; request permission, not a deployment default |
| claude.ledger.path versus Gemini paths | Existing validated durable paths remain distinct after normalization; no production profile edits | ledger_separation_is_required[gemini_call_ledger_path/diagnostic] | configurable |
| Example paths.project_root | Explicit existing Literal dot declaration; actual root supplied by loader; no alternative root declaration accepted | example_loads; example_declares_existing_common_sections_explicitly; existing_common_section_override_and_refusal[paths] | protocol-bound |
| Example model_setup | Explicit null; existing optional validated ModelSetupSettings unchanged | common_section_override_and_refusal[model_setup], with non-default lock values and rejected zero | configurable; null disables acquisition |
| Example loopback_test_security | Explicit null; existing mode/root validation unchanged; cloud excludes active test security | common_section_override_and_refusal[loopback_test_security], canonical owned-root override and outside-root refusal | configurable; null disables test mode |
| Provider identities, relation/trust enums, audit refusal/collision codes | Explicit allowlisted protocol identities; unknown values refuse, never infer from model prefix | unknown_and_transport_provider_ids_refuse; real operator/placement/WP8 assertions; scope matrix; persistence collision | protocol-bound; allowlist/refusals safety-bound |
| Owned reservation adoption / byte-equal artifact retry | No deployment choice; cancellation cannot discard a committed handle, and persistence cannot overwrite differing bytes | cancellation_during_reservation_releases_committed_result; audit_persist_is_identical_only_idempotent | safety-bound |
| Test values and SDK/model pins | Dummy-only fixtures; original SDK/snapshot pins unchanged | pinned snapshot/config tests and SDK HTTP doubles | test-only / artifact-bound respectively |

### Fix-round checks and mutants

Canonical project Python, disabled user site/bytecode, faulthandler, forward-slash worktree/copy PYTHONPATH and pytest -o pythonpath, task-local TEMP/TMP/basetemps. Host ANTHROPIC_BASE_URL removed by name without inspecting its value. Codex exception: direct pytest, one command at a time, at most -n 2. No full suite. [Exact changed Python paths](../.tmp/claude-f1/reports/python-paths.txt) and [test commands](../.tmp/claude-f1/reports/commands.json).

| Run | Actual result |
|---|---|
| Copied original-source core regressions | 17 failed, 27 passed; before collection had one incorrect helper import, corrected |
| Copied original producer/ledger/route/inline probes | 5 failed; two real producer assertions, typed-ledger refusal, route and inline policy refusals |
| Copied original explicit-example check | 1 failed; original load alone passed, as disclosed above |
| Additional original-source notes/sweep | Timeout/known setup/credential/WP8 regressions failed; initial credential fixture supplied an invalid constructor argument, corrected and reproduced separately |
| First focused check | 356 passed, 2 test-fixture failures (cloud grant omitted in fixture and generic-message regex), corrected |
| Broader 21-file delta | 898 passed, 20 failed; exposed remaining two legacy identity consumer comparisons, fixed |
| Corrected operator/fork/placement selection | 56 passed |
| Regression + evidence scopes checkpoint | 116 passed |
| Latest regression + WP8 facts selection | 55 passed |
| Final evidence hash scope check | 64 passed |
| Copied unmutated mutation control | 52 passed at that checkpoint |
| Ruff / flake8 | All checks passed! / exit 0, no output |
| Ruff format --check, exact final output | 28 files already formatted |
| Mypy, project config | Success: no issues found in 205 source files |
| Live/provider/paid/GPU calls | 0; no smoke execution |

Ten copied-source mutants, all killed: unknown lineage fallback; scope-ignoring independence; real producer identity; local-route cloud policy; unsupported audit configuration; lost reservation result; artifact collision; ledger separation; dispatch environment recheck; explicit example declarations. [Exact mutations, commands and traces](../.tmp/claude-f1/reports/mutants.json). M6 was initially misclassified by the harness because pytest printed plain E assert; saved output proves held budget 1 versus 0. Classification corrected without replay; recorded in lessons. No original source mutation, survivor, worker crash or hang. Controlled initial-attempt crash tests remain labelled as injected faults.

### Fix-round stale evidence, not_run and residuals

- Current delta stales Gemini reference, FLUX HTTP, Qwen HTTP, served micro-batch (including qualification aliases) and capacity-one implementation digests, plus the whole-package placement digest. Initial-attempt Qwen base/service evidence remains stale from that earlier delta. [Scope members](../.tmp/claude-f1/reports/stale-scopes.json). Old plan/verification records using configured_vision or openai_compatible must be regenerated with canonical identity; same-provider provider-scope independence flags must be regenerated. WP8 review requests with legacy Qwen identity need regeneration. Recorded runs were not read or edited.
- No dev/H200 route or configuration identity change in this fix round. The example's raw YAML bytes change with explicit existing declarations. Default same-model Qwen checks remain trusted under trust_all with independent=false.
- not_run: full suite, original 169-file broad replay, inherited baseline replay, unchanged original schema/accounting mutants, untouched WP8 process/hardware matrix, Linux/CI/GPU/model/quality/performance, real credentials and all live/smoke calls. Reasons: bounded delta only, no changed relevant target or authorization; PM owns qualification/CI.
- Residual: provider-neutral audit receipt/approval is a separate task; audit stays unsupported. Source-only/live API uncertainty and conservative post-dispatch debit remain as initially documented. SDK DEBUG data access and ignored-local-profile updates are operator/PM actions.
- Self-review: identity producers and consumers, closed lineage/policy facts, all role/request cloud gates, unsupported authority, reserve/dispatch/settlement cancellation, immutable persistence, profile declaration, typed errors, docs, static checks and owned cleanup. Gemini SDK/ledger/provider code untouched; Gemini route only forwards reviewed job permission.

Exact fix-round paths for PM: [commit manifest](../.tmp/claude-f1/reports/commit-paths.txt); no staging, commit or push.

- **Current status:** merged fixes implemented and CPU/static validated; awaiting independent delta review, not release acceptance.
- **What was already done:** all merged classes and sibling sweeps, before-fix regressions, ten killed mutants, configuration audit, corrected docs and stale-scope inventory.
- **What the next agent must do:** review this delta and triage disclosed residuals; PM stages only listed files and separately schedules qualification/CI and ignored-profile updates.
- **What must not be repeated:** no live/key/model/GPU calls, provider-neutral receipt bypass, recorded-evidence rewrites, PM file/Git writes, or unchanged broad/mutation replays without a new reason.

Fix-round cleanup: reclaimed 238818306 bytes in 1777 files; copied source, test basetemps and owned caches removed. Only small reports retained. All recorded commands completed; no detached process started. [Cleanup](../.tmp/claude-f1/reports/cleanup.json).

## Accepted-fix follow-up (R1, N-a, N-b, N-c)

### Task brief and Configuration impact (before runtime edit)

- Objective: align coordinator regression with decision 196; refuse unrecognized planner identity at request and fork admission; retire test-only provider aliases. CPU doubles only, no live calls or Git writes.
- Scope: verification allowlist, reviewed-fork admission, affected test fixtures and regressions.
- Configuration impact: no setting, profile, model, path, resource, timeout or route-selection value changes. Existing verification.independence_scope remains required and configurable (trust_all/model/provider). Narrow the protocol-bound provider-ID allowlist by removing qwen-local/qwen-primary; no production producer uses either (src search). Fork admission reuses that allowlist.
- Research required before code: project-owned identity/gate/fork paths only; no new external SDK behavior. Read both accepted fix reviews fully.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Alias producers | src search qwen-local/qwen-primary; verification_contracts.py:232-258 | raw | Only allowlist entries in production; fixtures contain aliases and unrelated model IDs | source-verified |
| Request refusal | visual_verifier.py:160 field validator | raw | Request validation refuses unknown provider before transport | source-verified |
| Fork admission | correction_review_operator.py:1208-1318 | raw | Free-form packet provider reaches child admission without allowlist validation | source-verified |
| Trust versus independence | candidate_coordinator.py automatic evidence check; result_gate.py; accepted reviews | raw | Trust_all permits truthful self-verification; independent flag remains false | source-verified |

### Handoff

- **Current status:** READY for follow-up review; CPU/source scope only.
- **What was already done:** R1/N-a/N-b/N-c fixed, affected tests passed, all three targeted mutants killed.
- **What the next agent must do:** review only this follow-up delta; PM stages the listed files and schedules qualification separately.
- **What must not be repeated:** no live calls, full suite, recorded-evidence edits, credential reads or commits.

### Design as built and sibling sweep

| Residual | Fix / regression evidence |
|---|---|
| R1 | Replace the stale visual_not_independent fault row with test_automatic_composite_self_verification_obeys_scope. Revalidate provenance and apply the real result gate; assert persisted same_model relation, configured scope and false independent_visual_evidence. trust_all completes; model/provider pause. Before: old row failed because actual completion was correct. |
| N-a | test_unknown_planner_refuses_before_claude_reservation covers unknown-planner, configured_vision, openai_compatible and both retired aliases. A reservation sentinel proves no reservation; injected factory and ledger assertions prove no paid client construction or held/consumed budget. Reviewer m1 is killed on a copied tree. |
| N-b | Remove both fixture-only aliases from _PROVIDER_LINEAGES; migrate provider fixtures to qwen-requirement-planner. Source/scripts/profile searches found no producer. Unrelated qwen-local model IDs remain model IDs. Retired-alias rows fail before removal. |
| N-c | fork_reviewed_child checks packet planner identity immediately after composition/packet type admission, before parent reads, child creation, authorization or editor eligibility. Regression sentinel at parent loading plus no-child assertion; all three rows fail before fix. |

Sibling sweep: producer paths use canonical Qwen identity or reviewed lineage; placement admission uses the canonical proposal producer. Existing result-gate self-model pause explicitly configures model and remains correct; Luna simulation remains untrusted under its existing contract. Corrupt decision_not_independent row still tests disagreement between persisted flags and truthful cross-provider provenance, rather than prohibiting trust_all self-checks. Existing scope/producer tables rerun.

### Configuration audit

| Operational value or behavior | Configuration / identity path | Validation | Profile / example | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| Independence policy (unchanged) | verification.independence_scope | Required trust_all/model/provider enum, no default | Existing dev/H200/examples unchanged | New coordinator all-three-scope table; existing test_verification_scope_override_is_explicit / refuses_invalid_value retained | configurable |
| Canonical planner identity | VisualVerificationRequest.planner_provider_id; ReviewedForkPacketFile.planner_provider_id | Shared closed provider_lineage_identity lookup; retired aliases refuse | No profile value changed; production qwen-requirement-planner | Follow-up request five-row and fork three-row refusal tables; existing producer identity table | protocol-bound |
| Fork refusal boundary | fork admission | Unknown identity raises OperatorReviewError before parent/child authority | No deployment setting | test_reviewed_fork_unknown_provider_refuses_at_admission | safety-bound |
| Synthetic IDs, assertion fixtures | tests only | Labelled doubles; no actual SDK network | Test fixtures only | Affected fixture modules below | test-only |

### Checks and exact output

All pytest commands ran sequentially through the canonical project interpreter with -B -X faulthandler, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1; worktree PYTHONPATH and explicit forward-slash -o pythonpath, scratch TEMP/TMP/cache/basetemp. ANTHROPIC_BASE_URL removed by name without reading it. Import origin asserted first, and before each copied-source mutant. Codex direct-test exception applied; sweep used -n 2, other commands no workers. Exact selections and commands: [command record](../.tmp/claude-followup/reports/commands.md).

| Check | Result / report |
|---|---|
| Before-fix regressions + existing coordinator faults | 6 failed, 61 passed; old trust_all row, two retired request aliases, three fork rows reproduced [before](../.tmp/claude-followup/reports/before.txt) |
| First delta: coordinator, fork, result gate, follow-up | 227 passed; new three-row fixture rejected invalid exact_pixel_evidence=True in semantic mode. Corrected to False; no production change [delta](../.tmp/claude-followup/reports/delta.txt) |
| Corrected R1 rows | 3 passed [R1](../.tmp/claude-followup/reports/r1-final.txt) |
| Affected fixture consumers + verification/hash scopes (15 files) | 4357 passed [sweep](../.tmp/claude-followup/reports/sweep.txt) |
| Final reservation sentinel + real producer/unknown identity tables | 39 passed [request](../.tmp/claude-followup/reports/request-final.txt) |
| Ruff / flake8, 17 changed Python files | All checks passed! / exit 0, no output |
| ruff format --check, 17 changed Python files | Exact output: `17 files already formatted` [format](../.tmp/claude-followup/reports/format-final.txt) |
| mypy, project configuration, two changed runtime files | `Success: no issues found in 2 source files` [mypy](../.tmp/claude-followup/reports/mypy.txt) |

Initial lint/format caught one overlong migrated assertion; formatter corrected it before affected-file tests. No worker crashes, access violations or hangs observed.

### Targeted copied-source mutants

| Mutant | Target / focused test | Observed kill |
|---|---|---|
| m1 (explicit reviewer residual) | Remove request planner validator; request follow-up table | 5 failed at reservation sentinel [m1](../.tmp/claude-followup/reports/m1-sentinel.txt) |
| m2 | Restore retired allowlist aliases; request follow-up table | 2 failed at reservation sentinel, 3 passed [m2](../.tmp/claude-followup/reports/m2-sentinel.txt) |
| m3 | Remove fork admission allowlist check; fork follow-up table | 3 failed at parent-load sentinel [m3](../.tmp/claude-followup/reports/m3.txt) |

m1/m2 first killed at unexpected post-dispatch strict-response validation; after strengthening the tracked test with the reservation sentinel they were rerun to prove the earlier boundary. m3 ran once. All mutants isolated in copied src trees; never in place.

### Stale scopes, not_run and PM files

- Hash-scoped production changes stale Gemini reference, FLUX HTTP, Qwen HTTP, served micro-batch (including qualification aliases), capacity-one and whole-package placement digests. Existing earlier stale scopes remain as recorded above. No recorded runs read or edited. Legacy qwen-local/qwen-primary provider evidence must be regenerated; unrelated model IDs stay valid.
- not_run: full suite (explicitly prohibited), unchanged accepted-round tests/mutants outside affected selections (no redundant replay), live Claude/Models API/smoke/provider calls, credentials, GPU/model loading, Ubuntu/CI (outside CPU follow-up authorization). No planned follow-up regression or mutant omitted.
- Ignored user-owned configs/evaluation/*.local.yaml still need verification.independence_scope; not edited. Provider-neutral Claude audit receipt remains a separately tracked residual; this follow-up changes no routes or support claims.
- Self-review: checked source diff, canonical producer sweep, policy truth/persistence, admission order, failure/lifecycle paths, configuration/literal rows, before-fix and mutant traces, focused consumers, and LF output. No commit/push.
- Exact 18 PM paths: [file manifest](../.tmp/claude-followup/reports/files.txt), including the new untracked tests/unit/test_claude_followup.py.

Follow-up cleanup: reclaimed 253803183 bytes in 2276 files; retained only small reports. All started commands completed; no detached process started. [Cleanup](../.tmp/claude-followup/reports/cleanup.json).

# Explicit audit-tool inputs (R-261; decisions 628-633)

These are run instructions, not source defaults. Supply each value explicitly and retain
the command with the run evidence. Existing pre-registered quality requirements still apply.

| Tool | Required input | Historical example |
|---|---|---|
| `r3_a0/planner_only.py` | `--max-calls` | `15` for the approved Claude run; `0` for local |
| `r3_refverify_replay.py` | `--request-text`, repeated `--requirement kind:text`, repeated `--version`, `--rounds`, `--max-calls` | Pass the actual request and requirements; `--version generation_reference_verify_v02 --rounds 1 --max-calls 0` for a dry run |
| `r3_e2e/run_generation_e2e.py` and `run_followup_edits.py` | `--gpu-probe-timeout-seconds` | `15` |
| `r3_e2e/unblind_e2e_results.py` | `--metric-targets` | `scripts/r3_e2e/metric_targets.example.json` |
| `removal_flag_probe.py` | `--minimum-cases` before the subcommand | `--minimum-cases 30 check` |
| `vast/bootstrap.sh` artifact steps | `--flux-route-id`, `--qwen-bootstrap-profile` | `flux2-klein`, `configs/qwen21-package.bootstrap.example.json` |
| `vast/bootstrap.sh` | `--fetch-jobs`, `--host-profile`; the profile step also needs `--base-config`, `--embedding-base-config` | `--fetch-jobs 0 --host-profile configs/vast/l40s-host.json --base-config configs/dev.yaml --embedding-base-config configs/services/embedding.example.yaml`; explicit `0` retains the historical uncapped fetch group |
| `r3_a0/fold_risks_probe.py` | `--route`, `--revision`, `--max-calls`; the cap is forwarded to the recorder on both routes | An explicit local test cap of `23` is exercised without model/provider calls; paid runs also remain within their configured ledger window |
| `r3_a0/kb_embedding_compare.py` | `--backend` report label, `--backend-family`, `--backend-factory module:class`, `--encoder-api` | See adapter examples below |
| `lmf1_experiment.py` | `--max-calls` in every mode | `0` for an unpaid plan; a paid run also needs `--live` and a cap within its profile budget |
| `gguf_token_counter.py` | `--run-plan`, `--experiment-profile`, repeated `--probe` | Select the approved WP13 run plan and LMF profile explicitly; each probe is literal operator input |
| Reference collector and reviewer | `--rights-model-config` | `scripts/r3_e2e/rights_model.example.json` |
| `r3_e2e/generate_count_sets.py` | `--resource-config` | `scripts/r3_e2e/count_resources.example.json`; image-read, seed and validation-report budgets are required |

The historical embedding comparison inputs are explicit:

```text
--backend qwen3 --backend-family qwen3_embedding --backend-factory image_correction.qwen_embedding_backend:TransformersQwenEmbeddingBackendFactory --encoder-api encode
--backend gemma2 --backend-family embeddinggemma2 --backend-factory image_correction.embedding_gemma2_backend:TransformersEmbeddingGemma2BackendFactory --encoder-api encode_role
```

The selected family must match the runtime profile. The project factory still verifies its
artifacts, supported architecture, device, dtype and lifecycle; a different factory or model
combination is not qualified by these examples. Missing or unsupported choices refuse.

The metric example retains the historical six rates and the `partial_credit` score weight
of `0.50`. All seven values are required and validated. A run must use its approved,
pre-registered policy; editing the example does not approve a different quality gate.
ADD false-pass policy remains the required `add_review.false_pass_target_rate` in the
evaluation YAML, independently of these observed-rate metrics.

Generation/edit plans still require their case, image, budget and timing fields. The driver
no longer caps these choices with separate source constants. Backend capabilities and
the configured run/job budgets still apply; unsupported requests must be refused.

Replay intent and requirements have no reconstructed English defaults. `--rounds` affects
dry-run plans and live/local calls; paid mode must budget every version and round. Without
paid mode the explicit call cap is zero. A missing or invalid input refuses before dispatch.

WP13 cases must explicitly declare `evaluation_path` (`qwen_path` or `deterministic_path`).
Unlabelled historical fixture files now refuse; their frozen bytes and hashes were not
rewritten. Prepare a separately approved, explicitly labelled input before any live rerun.
Synthetic test projections carry separate case-id/path fixtures and are not live evidence.

Concept-card accounting refuses missing, invalid or non-finite recorded costs. Completed
raw results remain saved with the run marked aborted when spend cannot be established;
unknown spend is not reported as zero or a completed paid run.

The embedding comparison uses the runtime profile's worker queue and selected devices.
Its per-role load readings describe backend loads; the embedding timer includes them.
Every backend is closed on completion, failure or cancellation. CPU doubles do not qualify GPUs.

Count generation takes a separate validated resource profile, so the preregistered case plan
does not supply hidden image-read or seed ceilings. Every read uses `max_image_bytes`, and the
plan checks every generated/reseeded seed against `max_seed`. Embedded resource fields must
match the explicitly selected profile. The tool imposes no source ceiling on prompt length,
case/image/claim counts, numeral values, geometry or the selected cooling threshold. Backend
and count-contract capabilities still apply and may refuse an unsupported plan.

The collector sends non-legal source metadata to its configured content-policy model.
Decision635 removes licence/source-credit requirements; administrators own licensing.
Official API legal/credit members are omitted without interpreting their values. Other
content evidence remains intact. Validated policy fields bind exact NFC evidence quotes;
rendition, pixel and hash integrity still refuse mismatches. No prose/keyword fallback
decides content policy. Cached origins also require a fresh content assessment.
An approval/hash binding failure still refuses. Each request records provider/model and hashes
of configuration, metadata and request; each retry consumes the explicit call budget.

The model example disables network and has budget zero. It is a complete configuration example,
not permission to call a provider. Set every deployment value explicitly in an approved input
before a live run. Endpoint, adapter, credential reference, timeout, retries, output and parser
limits and content-policy instructions are all required. The example's selected adapter implements
the OpenAI-compatible chat wire contract with JSON-schema output, no environment credentials,
proxies, automatic redirects or hidden retries. Remote endpoints require HTTPS; every network-enabled
profile requires an explicit project credential reference and positive `credential_max_bytes`.
The runtime uses the existing permission-checked `SecretLoader`; tests replace that loader with a
labelled synthetic double and never access credentials. Sampling values (`temperature`, `top_p`,
`seed`, presence/frequency penalties) and provider-specific `request_options` are also required.
Options cannot replace the bound model, messages, schema, call cardinality or sampling fields.
No paid or network evidence was collected for this fix.
Unavailable, malformed, refused, unbound or exhausted assessments leave assets uncollected and
listed for human review for content-policy uncertainty. Missing licence or credit metadata
never creates that review requirement. A labelled model double is not live policy evidence.
The historical `licence_model.py`, `RightsSession` and `--rights-model-config` identifiers
remain stable entry points; they now carry only content policy. Removed legal config keys
are refused by strict validation. `evidence_context_characters` is a required general report
context limit, replacing the obsolete permission-specific field.

Shared count helpers now need explicit `CountReading` fields keyed by requirement ID. Missing
fields stay unverifiable. Cross-owner test migrations and the expanded scanner's fresh bound
inventory review are recorded in `tasks/archive/closed-20261231/R3_AUDIT_FIX_C56_TASK.md`; gates are not waived.
The scanner covers source, scripts, tests, tools and configuration, including data documents.
Shell, PowerShell, JavaScript and other executable/configuration formats require complete
review units; their filenames do not exempt them from the inventory. A code table is keyed by
symbol name (decision 1230, D2), so an old row cannot approve a new, renamed or re-keyed table.

The Qwen condition-size comparison forwards the selected local-editor profile's required
boolean `reference_manifest_required`; it does not select a reference policy. That field
requires the matching C3/C4 schema and capability-factory changes at integration.
Pytest fixture registries use the explicitly supplied absolute task `--basetemp`, validated
inside the project before allocation. Missing or invalid roots refuse; no shared `.tmp/tests`
fallback exists. Vast dry-run output includes the same explicit base profile as execution.

# Application Contracts

Read [the architecture](../docs/architecture.md), [the data model](DATA_MODEL.md), and [AuditPlan](AUDIT_PLAN.md) before implementing adapters.

The field names in these documents define the application interface, not a vendor API. Schema 0.5 remains supported without semantic changes. Sprint 6 adds an explicit additive schema 0.6 request with hash-bound prompt-evidence identities and an optional frozen `reference_bundle_v1` identity. A 0.5 request without a bundle does not activate retrieval implicitly. Runtime prompts remain V06.

Typed request, prompt, reference, service and configuration models live under `src/image_correction/`. They reject unknown fields where appropriate, preserve nullable distinctions and validate identifiers, hashes, source locators, applicability, permissions and bounded inputs. Sprint 6 additionally implements the separate `knowledge-v1` record/import/API contract and `reference_bundle_v1`; these are not vendor APIs and are not silently projected into schema 0.5. A structurally valid object does not prove semantic correctness.

The application, not the VLM, owns paths, configuration, provider selection, credentials, permissions, mandatory flags and final acceptance. See [validation requirements](../tests/VALIDATION_AND_PROMPT_EVAL.md).

In wire 0.5, an unmistakable delimited list of at least two atomic Unicode identifiers is inferred as tags without adding a wire field. Each tag retains an exact source span and requires its own provider binding; ambiguous or mixed syntax remains reviewable. Tag prompt evidence uses parser revision `prompt-envelope-tags-v2`, while natural language, JSON and XML retain `prompt-envelope-v1`. The grammar and its limits are recorded in [N022](../docs/note/N022-wire05-atomic-tag-coverage.md).

Planner attempt evidence optionally records a fixed `qwen_failure_code` for Qwen transport/response failures. Old ledgers without the field remain readable; arbitrary provider error text is rejected. The allowlist and outcome constraints are recorded in [N023](../docs/note/N023-qwen-planner-response-failure-codes.md).

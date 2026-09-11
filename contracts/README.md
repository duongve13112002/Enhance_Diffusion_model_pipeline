# Application Contracts

Read [the architecture](../docs/architecture.md), [the data model](DATA_MODEL.md), and [AuditPlan](AUDIT_PLAN.md) before implementing adapters.

The field names in these documents define the proposed application interface, not a vendor API. The wire schema stays at version 0.5 in documentation release 0.6. Runtime prompts change to V06 because their language and wording change.

Implement typed models and application validators; documentation examples are not executable schema files. Reject unknown fields where appropriate, preserve nullable distinctions, and validate identifiers, dependency relationships, source spans, geometry, permissions and coverage. A valid JSON object does not prove semantic correctness.

The application, not the VLM, owns paths, configuration, provider selection, credentials, permissions, mandatory flags and final acceptance. See [validation requirements](../tests/VALIDATION_AND_PROMPT_EVAL.md).

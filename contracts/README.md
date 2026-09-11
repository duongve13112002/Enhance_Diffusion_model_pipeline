# Application Contracts

Read [the architecture](../docs/architecture.md), [the data model](DATA_MODEL.md), and [AuditPlan](AUDIT_PLAN.md) before implementing adapters.

The field names in these documents define the application interface, not a vendor API. The wire schema stays at version 0.5 in documentation release 0.8. Runtime prompts remain V06.

Sprint 1 implements typed request, prompt, reference, service and configuration models under `src/image_correction/`. They reject unknown fields where appropriate, preserve nullable distinctions and validate identifiers, hashes, source locators, applicability, permissions and bounded inputs. Geometry/edit-plan contracts remain later milestones. A structurally valid object does not prove semantic correctness.

The application, not the VLM, owns paths, configuration, provider selection, credentials, permissions, mandatory flags and final acceptance. See [validation requirements](../tests/VALIDATION_AND_PROMPT_EVAL.md).

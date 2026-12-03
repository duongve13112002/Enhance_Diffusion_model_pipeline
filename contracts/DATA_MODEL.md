# Data Model and Ownership

Wire schema: 0.5. Documentation release: 0.8. See [AuditPlan](AUDIT_PLAN.md) for the controller response.

## CorrectionRequest

Minimum fields: `request_id`, `original_prompt`, `source_image_id`, `source_sha256`, `source_size`, `user_selections`, `explicit_reference_ids`, `policy`, `provider_profile_id`, `output_dir`, and `upstream_metadata`.

`edit_job` (optional, `"edit-v1"` or absent, omitted from dumps while absent so stored requests keep their bytes) marks the request as an Images Edit job; the requirement ledger folds the order's own words only when it is set (decision 561). Only the Images Edit entry sets it: the generic correction-jobs submit route refuses a request that carries it, and generate-then-correct never sets it.

`enhanced_prompt` is optional and separately sourced; it does not automatically create mandatory requirements. Prompt content may represent natural language, tags, JSON, XML or another caption form. Wire schema 0.5 keeps the current string fields; the raw-format envelope, parser revision, media type and source locators in [N003](../docs/note/N003-reference-knowledge-architecture.md) require a reviewed future schema migration rather than undocumented extra fields. Application-controlled registries resolve source/reference IDs. The VLM cannot invent a new file path or URL.

Normalize EXIF orientation into the canonical image space, retain the original upload separately, and record both original-byte and canonical-pixel/preprocessing hashes. A filename alone is not a stable cache key.

## Policy

| Field | Meaning and proposed default |
|---|---|
| `allow_cloud` | false; explicit permission is required for Gemini. |
| `allow_pose_change` | false until approved. |
| `allow_layout_change` | false; approved placement in free space is distinct from rearranging the scene. |
| `allow_global_edit` | false; a full-frame proposal cannot grant permission. |
| `change_kinds` (R-259) | Optional list of `{kind, scope}` grants; default empty and omitted from the dump (so `policy_sha256` is unchanged). Empty means the kinds the three flags above imply. Kinds are the closed 15-value `ChangeKind` enum; `scope` is `target` or `whole_image` and must suit the kind (`SCOPES_BY_KIND`). A request kind above the deployment `policy.change_kind_ceiling` is refused at admission (`change_kind_above_ceiling`); an explicit list must agree with the flags. |
| `placement_approval` | `review_required`; automatic approval needs a user-configured scope. |
| `preservation_mode` | `semantic` (request default) or `pixel_exact`; runtime profiles declare it explicitly. These are different requirements. |
| `require_same_size` | true in the baseline profile. |
| `reference_asset_paste` | strict bool, default false; true is refused (pixel integrity, CLAUDE.md section 10). |
| `generated_region_reinsert` | strict bool, default false; true is refused (pixel integrity, CLAUDE.md section 10). |
| `max_edit_rounds` | `null` (1-100 when set): same-editor re-edit rounds for this request; `null` uses the deployment maximum `execution.max_edit_rounds`, and a larger value is refused (decision 282c). |
| `allow_partial_result` | Must be `false` (any other value is refused); kept only for the wire shape. A partial result is never delivered as success; failed candidates may be saved as evidence. |
| `max_reference_images` | `null` follows the selected route's declared reference capability; a set value only narrows it. An application budget, not a vendor limit. |
| `max_extra_vlm_calls` | 1 initially for optional query/resolve/placement/schema repair combined; excludes ordinary audit and verify calls. |

The application derives required permissions from the operation and support, and checks them against trusted policy. Model-proposed permissions are requests, not approvals. Environment, download and GPU-execution policy are application configuration, not VLM output.

## Requirement ledger

Each requirement has an ID, kind, text, origin, source span or record field, dependencies, observation status and concise evidence. The application sets whether a requirement is mandatory from approved user/policy data.

Freeze the ledger after audit and applicability validation, before editing. A user-approved change produces a new revision and invalidates downstream state. Verification must cover all applicable required IDs, including those already satisfied before editing. No-op also requires appropriate coverage. Formal schema checks cannot prove that an LLM understood every natural-language requirement.

## RegionProposal and GroundedRegion

RegionProposal is a proposal from a model or person, not measured segmentation. Supported kinds:

| Kind | Meaning |
|---|---|
| `existing` | Find visible content using a concept and an instance-selection rule. |
| `host_subregion` | Propose a subregion on an already-selected host. |
| `placement` | Propose space for absent content or a changed shape/pose. |
| `global` | Intentionally request the full image, subject to policy. |

GroundedRegion is the application's resolved output. Include `region_id`, source hash, canonical size, mask path/hash, selected instance IDs, producer, query, ROI, scores, selection evidence, preprocessing revision, proposal approval and quality flags.

Producer values distinguish `sam3_transformers`, `sam3_host_intersection`, `layout_rasterizer`, `full_frame_policy`, and `human_annotation`. A rasterized box is not a SAM detection. Approval must be invalidated when the source, plan, region or mask changes.

## EditRequest

Include the source image, requirements needing repair, already-satisfied requirements to protect, validated operations, per-region assignment, reference roles, preservation policy, backend capabilities, prompt revision and output settings.

Bind each reference to the relevant edit/requirement instead of sending anonymous images. A union mask carries spatial support only; it does not assign different content to different regions. Preserve this assignment in metadata and editor instructions.

`RequirementBinding.disposition` accepts `repair`, `protect`, and `constraint`. A `constraint`
records an independent negative result requirement for a call with a reviewed membership change.
SDXL's positive CLIP prompt includes repair requirements and change instructions. The full
requirement and verification evidence still carries the negative condition.

`EditBinding.membership_target_ids` contains the reviewed targets of a current ADD, REMOVE or
REPLACE. An empty tuple is omitted from the wire. `PreservationBinding.bound_requirement_ids`
links a keep goal to its reviewed requirement IDs. An explicit empty tuple marks an independent
goal, while an omitted value represents a legacy goal without known provenance. A scoped call
can have an empty preservation roster and empty per-edit assignments when every bound goal is
deferred or excluded. The receiver refuses assignments to absent goals and goals without an edit.

These are additive fields and values within editor request versions `0.1` and `0.2`. Older
structured editor receivers reject the added fields or `constraint` under strict validation.
Upgrade both ends before sending affected requests through the structured editor API. Do not
strip the fields to retry a refused request. The opaque served Images Edit prompt remains text.

## EditorCapabilities

Record provider/model/revision, source-image and reference support, `mask_transport` (`none`, `visual_hint`, `native_mask`), tested mask semantics, pixel-preservation evidence, supported output geometry, image parsing, actual timeout/cancel/idempotency behavior, server-side postprocessing, and the capability-evidence report.

A configured `mask_execution_tested=true` requires evidence for the same checkpoint/runtime/preset. Native transport is not proof of pixel-exact preservation. Strict requirements need their own capability check and may be rejected.

## Result and status

Preserve source, candidate, mask, checks, versions and timings independently of final status. The application decides the final result; the VLM only recommends. Status definitions are in [verification](../docs/verification.md). Return explicit unresolved/unsupported states rather than silently choosing defaults that change meaning.

## Configuration ownership

Model root, per-model paths, cache directories, endpoints, device IDs, worker counts, precision, thresholds and budgets come from validated application settings. The schema examples do not authorize filesystem access, downloads, cloud use, process termination or Git operations. Model outputs never become shell commands or executable configuration.

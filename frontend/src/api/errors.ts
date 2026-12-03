// Fixed curator refusal vocabulary. Server messages and bodies are never displayed.
const REFUSAL_MESSAGES: Record<string, string> = {
  open_conflict: "An open conflict affects this evidence. Resolve or dismiss it before freezing a new bundle.",
  conflict_stale: "A pinned conflict member changed. Reload and register a new conflict with current revisions, or dismiss this one.",
  conflict_member_not_active: "Every pinned member must be active before supersession. Review the members or dismiss this conflict.",
  conflict_loser_referenced: "An active record still references a losing member. Repair those links before resolving.",
  active_graph_invalid: "The active knowledge graph is invalid and this resolution would not repair it. Choose a repair that leaves a valid graph.",
  review_links_unresolved: "Approval refused because a linked record is missing, retired or incompatible. Repair the links before review.",
  evidence_not_current: "Selected evidence is no longer current and approved. Retrieve current evidence before freezing.",
  etag_mismatch: "This record changed elsewhere. Reload before trying again.",
  idempotency_conflict: "This create key already belongs to a different request. Reload and start a new creation.",
  conflict_closed: "This conflict is already closed. Reload to see its decision.",
  conflict_winner_invalid: "Choose a winner from the pinned conflict members.",
  conflict_member_invalid: "Conflict members must be ordinary records from the same domain.",
  conflict_members_exceeded: "There are too many members for the configured conflict limit. Use fewer members.",
  conflict_summary_exceeded: "The summary exceeds the configured conflict limit. Shorten it.",
  conflict_payload_exceeded: "The conflict or decision exceeds the configured payload limit. Shorten the text or use fewer members.",
  region_area_too_small: "The region is below the configured minimum area. Use a larger box.",
  region_links_exceeded: "The region has too many links for the configured limit. Use fewer links.",
  region_count_exceeded: "This asset has reached its configured region limit.",
  region_link_invalid: "Region links must identify assertions or concepts in the asset's domain.",
  asset_not_editable: "This asset is no longer editable. Reload and select a draft or active asset.",
  wrong_record_kind: "The selected record has the wrong kind for this operation.",
  dedicated_route_required: "Use the region or conflict workflow for this record.",
  invalid_cursor: "The list cursor is invalid. Return to the first page.",
  invalid_request: "The request failed validation. Check the fields and required headers.",
  not_found: "This feature is disabled or unavailable in the current backend profile.",
  record_not_found: "The selected record no longer exists. Reload the list.",
  asset_not_found: "The selected asset no longer exists. Reload the asset list.",
  record_version_not_found: "The selected revision no longer exists. Reload the record.",
  review_not_found: "The review item no longer exists. Reload the review queue.",
  bundle_not_found: "The reference bundle no longer exists. Retrieve evidence and freeze a new bundle.",
  invalid_import: "The import failed validation. Check the import content before submitting again.",
  production_service_unavailable: "The index and retrieval service is unavailable. Contact the operator.",
  record_kind_changed: "A record's kind cannot be changed. Create a separate record of the required kind.",
  record_not_editable: "Only an unsubmitted draft can be edited. Reload and select an editable draft.",
  retrieval_limit_exceeded: "The retrieval limit exceeds the configured maximum. Request fewer candidates.",
  index_not_active: "There is no active knowledge index. Activate an index before retrieving evidence.",
  trusted_retrieval_context_required: "Retrieval requires trusted requirement context. This Curator cannot supply it.",
  trusted_bundle_context_required: "Freezing a bundle requires the original trusted requirement context. This Curator cannot supply it.",
  review_stale: "The review item changed or is no longer pending. Reload the review queue.",
  review_submission_invalid: "Only an editable draft can be submitted for review. Reload the record.",
  rights_identity_changed: "The rights policy identity cannot be changed. Keep its original identity.",
  http_404: "This feature is disabled or unavailable in the current backend profile.",
  unauthorized: "The gateway did not authorize this request. Sign in through the trusted gateway.",
  identity_required: "A trusted curator identity is required. Sign in through the gateway.",
  knowledge_conflict: "The mutation conflicted with current knowledge. Reload before trying again.",
  store_capacity_exhausted: "The knowledge store cannot complete this operation within its configured capacity. Contact the operator.",
  service_busy: "The knowledge service is busy. Try again after current work finishes.",
  service_shutting_down: "The knowledge service is shutting down. Try again when it is available.",
  request_timeout: "The request timed out. Reload before retrying a mutation.",
  request_too_large: "The request exceeds the configured payload limit. Reduce its size.",
  response_too_large: "The response exceeds the configured payload limit. Contact the operator.",
  knowledge_store_failed: "Knowledge storage failed. Contact the operator before retrying.",
  internal_error: "The knowledge service failed. Contact the operator before retrying.",
  request_failed: "The knowledge service could not complete this request.",
  rights_denied: "Cloud editing is prohibited by the selected rights policy.",
  gateway_unavailable: "Gateway unavailable. Try again when the service is reachable.",
};

export function refusalMessage(status: number, code: string): string {
  return (Object.hasOwn(REFUSAL_MESSAGES, code) ? REFUSAL_MESSAGES[code]! : undefined) ?? (status === 422 ? REFUSAL_MESSAGES.invalid_request! : status === 412 ? REFUSAL_MESSAGES.etag_mismatch! : "Knowledge service request failed. Reload before trying again.");
}

// Only a known 4xx refusal proves a create was refused; transport failures remain uncertain.
export function definitiveCreateRefusal(status: number, code: string): boolean {
  return status >= 400 && status < 500 && Object.hasOwn(REFUSAL_MESSAGES, code)
    && !["http_404", "request_timeout", "response_too_large", "request_failed"].includes(code);
}

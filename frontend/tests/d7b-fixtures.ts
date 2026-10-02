import type { ConflictItem, KnowledgePayload } from "../src/api/types";

export function wireResource(payload: KnowledgePayload, extra: { stale?: boolean; status?: string } = {}) {
  return { contract_version: "curator-record-resource-v1", etag: '"resource-v1"', record: { schema_version: "knowledge-v1", record_id: "curation-1", version_id: "curation-1-v1", domain: "other", revision_number: 1, revision_of: null, created_at: "2026-10-02T00:00:00Z", created_by: "curator", lifecycle_state: "draft", review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null }, payload_sha256: "a".repeat(64), payload }, ...extra };
}
export const regionBody = { label: "Badge", role: "component_evidence" as const, geometry: { x0: 0.1, y0: 0.2, x1: 0.4, y1: 0.6 }, assertion_ids: ["assertion-1"], concept_ids: ["concept-1"] };
export const regionResource = wireResource({ kind: "asset_region", region_id: "region-1", asset_id: "asset-1", asset_version_id: "asset-head-v7", asset_sha256: "b".repeat(64), selector: "box:0.1,0.2,0.4,0.6", ...regionBody }, { stale: true });
export const conflictBody = { conflict_type: "identity" as const, member_record_ids: ["one", "two", "three"], member_version_ids: { one: "one-head-v3", two: "two-head-v5", three: "three-head-v9" }, summary: "Incompatible identities" };
export const conflictResource = wireResource({ kind: "conflict", conflict_id: "conflict-1", ...conflictBody, resolution: null, dismissal_reason: null }, { status: "open" });
export const openConflict: ConflictItem = { conflictId: "conflict-1", conflictType: "context", recordIds: ["member-1", "member-2", "member-3"], memberVersionIds: { "member-1": "member-1-v1", "member-2": "member-2-v1", "member-3": "member-3-v1" }, summary: "Competing labels", status: "open", resolution: null, dismissalReason: null, etag: '"conflict-current"' };

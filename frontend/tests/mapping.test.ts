import { describe, expect, it } from "vitest";
import { mapAsset, mapAuditEvent, mapPendingReview, mapRecordSummary, mapReferenceBundle, mapRetrievalResult, mapRightsPolicy, rightsMatrixRows, serializeRightsPolicy } from "../src/api/mapping";

const payloads = [
  [{ kind: "publisher", publisher_id: "publisher-1", name: "City archive", authority_tier: "official", jurisdiction: null }, "City archive"],
  [{ kind: "source_document", source_document_id: "source-1", title: "Catalogue", publisher_id: "publisher-1", asset_id: "asset-1", source_locator: "urn:catalogue:1", selector: "page=1", languages: ["en"], issued_at: null }, "Catalogue"],
  [{ kind: "provenance_activity", activity_id: "activity-1", activity_type: "manual_review", agent_id: "curator-1", input_version_ids: [], method: "review" }, "manual_review"],
  [{ kind: "applicability", applicability_id: "applicability-1", facets: { period: { state: "known", value: "modern" } } }, "Applicability applicability-1"],
  [{ kind: "concept", concept: { concept_id: "concept-1", preferred_label: "Ceremonial tunic" } }, "Ceremonial tunic"],
  [{ kind: "edge", edge: { edge_id: "edge-1", relationship: "located_in" } }, "Edge located_in"],
  [{ kind: "assertion", assertion: { assertion_id: "assertion-1", predicate: "has_color" } }, "Assertion has_color"],
  [{ kind: "asset", bundle_path: "assets/reference.webp", asset: { asset_id: "asset-1" } }, "assets/reference.webp"],
  [{ kind: "rights_policy", rights_policy: { policy_id: "rights-1" } }, "Rights policy rights-1"],
  [{ kind: "transfer_policy", transfer_policy_id: "transfer-1", transfer_policy: { allowed_properties: [] } }, "Transfer policy transfer-1"],
] as const;

function resource(payload: unknown) {
  return { contract_version: "curator-record-resource-v1", etag: '"etag-1"', record: { schema_version: "knowledge-v1", record_id: "record-1", version_id: "record-1-v1", domain: "other", revision_number: 1, revision_of: null, created_at: "2026-09-18T10:00:00Z", created_by: "curator-1", lifecycle_state: "draft", review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null }, payload_sha256: "a".repeat(64), payload } };
}

describe("knowledge-v1 curator mapping", () => {
  it.each(payloads)("maps every discriminated payload title: %#", (payload, title) => expect(mapRecordSummary(resource(payload)).title).toBe(title));
  it("maps an asset record without inventing file metadata", () => {
    const mapped = mapAsset(resource({ kind: "asset", bundle_path: "assets/reference.webp", asset: { asset_id: "asset-1", version_id: "asset-1-v1", sha256: "b".repeat(64), content_type: "image/webp", roles: ["illustration"], assertion_ids: [], rights_policy_id: "rights-1", lifecycle_state: "active" } }));
    expect(mapped).toMatchObject({ assetId: "asset-1", bundlePath: "assets/reference.webp", mediaType: "image/webp", roles: ["illustration"], regions: [] });
  });
  it("maps RightsAction decisions and makes omitted permission denial visible", () => {
    const mapped = mapRightsPolicy(resource({ kind: "rights_policy", rights_policy: { policy_id: "rights-1", version_id: "rights-1-v1", permissions: { store: "granted", send_to_cloud: "unknown" }, license_id: null, rights_holder: "Archive", attribution_duties: [], territories: [], commercial_use_allowed: null, expires_at: null, privacy_or_biometric_restrictions: [], cloud_retention_allowed: null } }));
    const rows = rightsMatrixRows(resource({ kind: "rights_policy", rights_policy: { policy_id: "rights-1", version_id: "rights-1-v1", permissions: { store: "granted", send_to_cloud: "unknown" }, license_id: null, rights_holder: "Archive", attribution_duties: [], territories: [], commercial_use_allowed: null, expires_at: null, privacy_or_biometric_restrictions: [], cloud_retention_allowed: null } }));
    expect(mapped.permissions.send_to_cloud).toBe("unknown"); expect(rows.find((row) => row.action === "use_as_editor_input")?.decision).toBe("denied"); expect(serializeRightsPolicy(mapped)).toMatchObject({ mapping_version: "curator-mapping-v1", rights_policy: { permissions: { store: "granted" } } });
  });
  it("rejects unversioned and mismatched records", () => {
    expect(() => mapRecordSummary({ ...resource(payloads[0][0]), contract_version: "other" })).toThrow(/version/i);
    expect(() => mapRecordSummary({ ...resource(payloads[0][0]), record: { ...resource(payloads[0][0]).record, schema_version: "knowledge-v2" } })).toThrow(/schema/i);
  });
  it("maps pending reviews and exact knowledge audit fields", () => {
    const pending = resource(payloads[1][0]); pending.record.review.state = "pending_review";
    expect(mapPendingReview(pending)).toMatchObject({ reviewId: "record-1-v1", recordTitle: "Catalogue", submittedBy: "curator-1" });
    expect(mapAuditEvent({ event_id: "event-1", occurred_at: "2026-09-18T12:00:00Z", actor_id: "curator-1", action: "revise", record_id: "record-1", version_id: "record-1-v2", idempotency_key_sha256: "a".repeat(64), record_etag: "b".repeat(64) })).toMatchObject({ eventId: "event-1", action: "revise", recordId: "record-1" });
  });
  it("maps requirement retrieval and frozen bundle contracts without relabeling decisions", () => {
    const retrieval = mapRetrievalResult({ snapshot_id: "snapshot-1", requirement_id: "requirement-1", query_text: "query", retrieval_receipt: "a".repeat(32), candidates: [{ record_id: "record-1", binding: { decision: "needs_review", reason_codes: ["gate_unknown:season_context_match"] }, lexical_score: .4, dense_score: .7, fusion_score: .55 }] });
    expect(retrieval).toMatchObject({ snapshotId: "snapshot-1", candidates: [{ recordId: "record-1", decision: "needs_review" }] });
    const entry = { requirement_id: "requirement-1", binding_id: "binding-1", reference_asset_id: "asset-1", reference_version_id: "asset-1-v1", reference_sha256: "b".repeat(64), reference_role: "illustration", binding_strength: "SHOULD_GUIDE", allowed_transfers: [], source_assertion_id: null, selector: null, rights_policy_id: "rights-1", rights_policy_version_id: "rights-1-v1", rights_expires_at: null, granted_rights_actions: ["use_as_editor_input"], cloud_retention_allowed: null };
    const bundle = mapReferenceBundle({ contract_version: "reference_bundle_v1", bundle_id: "bundle-1", bundle_sha256: "c".repeat(64), snapshot_id: "snapshot-1", ledger_id: "ledger-1", ledger_sha256: "d".repeat(64), frozen_at: "2026-09-18T10:00:00Z", expires_at: "2026-09-18T11:00:00Z", cloud_retention_required: true, status: "needs_review", evaluated_bindings: [], selected_entries: [entry], editor_projection: [], cloud_editor_projection: [], verifier_projection: [entry], cloud_verifier_projection: [], unresolved_requirement_ids: ["requirement-2"] });
    expect(bundle).toMatchObject({ contractVersion: "reference_bundle_v1", status: "needs_review", unresolvedRequirementIds: ["requirement-2"] });
  });
});

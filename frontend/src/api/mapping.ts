import {
  CURATOR_MAPPING_VERSION,
  CONFLICT_TYPES,
  REFERENCE_ROLES,
  type ConflictItem,
  type NormalizedBox,
  KNOWLEDGE_SCHEMA_VERSION,
  type AssetRegion,
  type KnowledgeAsset,
  type KnowledgePayload,
  type KnowledgeRecord,
  type KnowledgeRecordSummary,
  type RightsAction,
  type RightsDecision,
  type RightsMatrixRow,
  type RightsPolicy,
  type ReviewQueueItem,
  type AuditEvent,
  type VersionedRecordResource,
  type WireKnowledgeRecord,
  type RetrievalResult,
  type RetrievalCandidate,
  type ReferenceBundle,
  type FrozenReferenceEntry,
} from "./types";

export class CuratorMappingError extends Error {
  constructor(message: string) { super(message); this.name = "CuratorMappingError"; }
}

const RIGHTS_ACTIONS: readonly RightsAction[] = ["store", "index_text", "index_image", "display_to_user", "send_to_cloud", "use_as_editor_input", "create_derivative", "publish_output", "train_or_finetune"];

function object(value: unknown, label: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new CuratorMappingError(`${label} must be an object.`);
  return value as Record<string, unknown>;
}

const VERSIONED_PAYLOADS = new Set(["concept", "edge", "assertion", "asset", "rights_policy"]);

function orderedJson(value: unknown): string | undefined {
  return JSON.stringify(value, (_key, child: unknown) => {
    if (!child || typeof child !== "object" || Array.isArray(child)) return child;
    const fields = child as Record<string, unknown>;
    return Object.fromEntries(Object.keys(fields).sort().map((key) => [key, fields[key]]));
  });
}

export function prepareDraftPayload(current: KnowledgePayload, proposed: KnowledgePayload): KnowledgePayload {
  const kind = proposed.kind;
  if (kind !== current.kind || !VERSIONED_PAYLOADS.has(kind)) return proposed;
  const previous = object(current[kind], kind);
  const next = object(proposed[kind], kind);
  if (next.version_id !== previous.version_id || orderedJson(current) === orderedJson(proposed)) {
    return proposed;
  }
  return { ...proposed, [kind]: { ...next, version_id: crypto.randomUUID() } };
}
function string(value: unknown, label: string): string {
  if (typeof value !== "string" || !value) throw new CuratorMappingError(`${label} must be a non-empty string.`);
  return value;
}
function optionalString(value: unknown, label: string): string | null {
  return value === null ? null : string(value, label);
}
function strings(value: unknown, label: string): string[] {
  if (!Array.isArray(value)) throw new CuratorMappingError(`${label} must be a string array.`);
  return value.map((item: unknown) => {
    if (typeof item !== "string") throw new CuratorMappingError(`${label} must be a string array.`);
    return item;
  });
}

function rightsDecision(value: unknown, label: string): RightsDecision | undefined {
  if (value === undefined) return undefined;
  if (value === "granted" || value === "denied" || value === "unknown") return value;
  throw new CuratorMappingError(`Invalid rights decision for ${label}.`);
}

export function parseRecordResource(value: unknown): VersionedRecordResource {
  const resource = object(value, "record resource");
  if (resource.contract_version !== "curator-record-resource-v1") throw new CuratorMappingError("Record resource mapping version is unsupported.");
  const record = object(resource.record, "knowledge record");
  if (record.schema_version !== KNOWLEDGE_SCHEMA_VERSION) throw new CuratorMappingError("Knowledge record schema is unsupported.");
  const required = ["record_id", "version_id", "domain", "revision_number", "revision_of", "created_at", "created_by", "lifecycle_state", "review", "payload_sha256", "payload"];
  if (required.some((key) => !(key in record))) throw new CuratorMappingError("Knowledge record is missing required fields.");
  const payload = object(record.payload, "knowledge payload");
  string(payload.kind, "knowledge payload kind");
  return { contract_version: "curator-record-resource-v1", record: record as unknown as WireKnowledgeRecord, etag: string(resource.etag, "record resource etag") };
}

function titleFor(payload: KnowledgePayload, recordId: string): string {
  const nested = (key: string) => object(payload[key], `${payload.kind}.${key}`);
  switch (payload.kind) {
    case "publisher": return string(payload.name, "publisher.name");
    case "source_document": return string(payload.title, "source_document.title");
    case "provenance_activity": return string(payload.activity_type, "provenance_activity.activity_type");
    case "applicability": return `Applicability ${string(payload.applicability_id, "applicability.applicability_id")}`;
    case "concept": return string(nested("concept").preferred_label, "concept.preferred_label");
    case "edge": return `Edge ${string(nested("edge").relationship, "edge.relationship")}`;
    case "assertion": return `Assertion ${string(nested("assertion").predicate, "assertion.predicate")}`;
    case "asset": return string(payload.bundle_path, "asset.bundle_path");
    case "rights_policy": return `Rights policy ${string(nested("rights_policy").policy_id, "rights_policy.policy_id")}`;
    case "transfer_policy": return `Transfer policy ${string(payload.transfer_policy_id, "transfer_policy.transfer_policy_id")}`;
    case "asset_region": return string(payload.label, "asset_region.label");
    case "conflict": return string(payload.summary, "conflict.summary");
    default: return recordId;
  }
}

export function mapRecordSummary(resourceValue: unknown): KnowledgeRecordSummary {
  const { record, etag } = parseRecordResource(resourceValue);
  return { recordId: record.record_id, versionId: record.version_id, revisionNumber: record.revision_number, title: titleFor(record.payload, record.record_id), kind: record.payload.kind, domain: record.domain, lifecycleState: record.lifecycle_state, reviewState: record.review.state, updatedAt: record.created_at, etag };
}

export function mapRecord(resourceValue: unknown): KnowledgeRecord {
  const { record } = parseRecordResource(resourceValue); const summary = mapRecordSummary(resourceValue);
  return { ...summary, revisionOf: record.revision_of, createdBy: record.created_by, review: record.review, payloadSha256: record.payload_sha256, payload: record.payload };
}

export function mapAsset(resourceValue: unknown, regions: readonly AssetRegion[] = []): KnowledgeAsset {
  const { record, etag } = parseRecordResource(resourceValue);
  if (record.payload.kind !== "asset") throw new CuratorMappingError("Asset resource must contain an asset payload.");
  const asset = object(record.payload.asset, "asset payload asset");
  return { assetId: string(asset.asset_id, "asset_id"), versionId: string(asset.version_id, "asset.version_id"), bundlePath: string(record.payload.bundle_path, "asset.bundle_path"), mediaType: string(asset.content_type, "asset.content_type"), sha256: string(asset.sha256, "asset.sha256"), roles: strings(asset.roles, "asset.roles"), rightsPolicyId: string(asset.rights_policy_id, "asset.rights_policy_id"), lifecycleState: string(asset.lifecycle_state, "asset.lifecycle_state"), regions: [...regions], etag };
}

export function validNormalizedBox(box: NormalizedBox): boolean {
  return Object.values(box).every((value) => Number.isFinite(value) && value >= 0 && value <= 1) && box.x0 < box.x1 && box.y0 < box.y1;
}

export function mapRegion(value: unknown): AssetRegion {
  const { record, etag } = parseRecordResource(value);
  if (record.payload.kind !== "asset_region") throw new CuratorMappingError("Region resource must contain an asset_region payload.");
  const payload = record.payload; const resource = object(value, "region resource");
  const geometry = object(payload.geometry, "region.geometry");
  const box = { x0: geometry.x0, y0: geometry.y0, x1: geometry.x1, y1: geometry.y1 };
  if (Object.values(box).some((coordinate) => typeof coordinate !== "number") || !validNormalizedBox(box as NormalizedBox)) throw new CuratorMappingError("Region box is invalid.");
  const role = REFERENCE_ROLES.find((item) => item === payload.role);
  if (!role || typeof resource.stale !== "boolean") throw new CuratorMappingError("Region role or staleness is invalid.");
  return { regionId: string(payload.region_id, "region_id"), assetId: string(payload.asset_id, "asset_id"), assetVersionId: string(payload.asset_version_id, "asset_version_id"), assetSha256: string(payload.asset_sha256, "asset_sha256"), label: string(payload.label, "label"), role, geometry: box as NormalizedBox, selector: string(payload.selector, "selector"), assertion_ids: strings(payload.assertion_ids, "assertion_ids"), concept_ids: strings(payload.concept_ids, "concept_ids"), stale: resource.stale, etag };
}

export function mapConflict(value: unknown): ConflictItem {
  const { record, etag } = parseRecordResource(value);
  if (record.payload.kind !== "conflict") throw new CuratorMappingError("Conflict resource must contain a conflict payload.");
  const payload = record.payload; const resource = object(value, "conflict resource");
  const conflictType = CONFLICT_TYPES.find((item) => item === payload.conflict_type);
  const ids = strings(payload.member_record_ids, "member_record_ids"); const pins = object(payload.member_version_ids, "member_version_ids");
  if (!conflictType || ids.length < 2 || new Set(ids).size !== ids.length || Object.keys(pins).length !== ids.length) throw new CuratorMappingError("Conflict members or type are invalid.");
  const memberVersionIds = Object.fromEntries(ids.map((id) => [id, string(pins[id], "member version")]));
  const status = resource.status;
  if (status !== "open" && status !== "resolved" && status !== "dismissed") throw new CuratorMappingError("Conflict status is invalid.");
  const resolution = payload.resolution === null ? null : object(payload.resolution, "resolution");
  const mappedResolution = resolution && { winningRecordId: string(resolution.winning_record_id, "winning_record_id"), reason: string(resolution.reason, "resolution reason") };
  const dismissalReason = optionalString(payload.dismissal_reason, "dismissal_reason");
  if ((status === "open" && (mappedResolution || dismissalReason)) || (status === "resolved" && (!mappedResolution || !ids.includes(mappedResolution.winningRecordId) || dismissalReason)) || (status === "dismissed" && (!dismissalReason || mappedResolution))) throw new CuratorMappingError("Conflict decision is inconsistent with its status.");
  return { conflictId: string(payload.conflict_id, "conflict_id"), conflictType, recordIds: ids, memberVersionIds, summary: string(payload.summary, "summary"), status, resolution: mappedResolution, dismissalReason, etag };
}

export function mapRightsPolicy(resourceValue: unknown): RightsPolicy {
  const { record, etag } = parseRecordResource(resourceValue);
  if (record.payload.kind !== "rights_policy") throw new CuratorMappingError("Rights resource must contain a rights_policy payload.");
  const policy = object(record.payload.rights_policy, "rights policy"); const permissionsValue = object(policy.permissions, "rights policy permissions");
  const permissions = {} as Record<RightsAction, RightsDecision | undefined>;
  for (const action of RIGHTS_ACTIONS) permissions[action] = rightsDecision(permissionsValue[action], action);
  const nullableBoolean = (value: unknown, label: string) => { if (value !== null && typeof value !== "boolean") throw new CuratorMappingError(`${label} must be boolean or null.`); return value; };
  return { rightsId: string(policy.policy_id, "rights policy id"), versionId: string(policy.version_id, "rights policy version"), permissions, licenseId: optionalString(policy.license_id, "license_id"), rightsHolder: optionalString(policy.rights_holder, "rights_holder"), attributionDuties: strings(policy.attribution_duties, "attribution_duties"), territories: strings(policy.territories, "territories"), commercialUseAllowed: nullableBoolean(policy.commercial_use_allowed, "commercial_use_allowed"), expiresAt: optionalString(policy.expires_at, "expires_at"), privacyOrBiometricRestrictions: strings(policy.privacy_or_biometric_restrictions, "privacy restrictions"), cloudRetentionAllowed: nullableBoolean(policy.cloud_retention_allowed, "cloud_retention_allowed"), etag };
}

export function rightsMatrixRows(resourceValue: unknown): RightsMatrixRow[] {
  const resource = parseRecordResource(resourceValue); const policy = mapRightsPolicy(resourceValue); const title = titleFor(resource.record.payload, resource.record.record_id);
  return RIGHTS_ACTIONS.map((action) => ({ recordId: resource.record.record_id, recordTitle: title, lifecycleState: resource.record.lifecycle_state, reviewState: resource.record.review.state, policy, action, decision: policy.permissions[action] ?? "denied" }));
}

export function serializeRightsPolicy(policy: RightsPolicy): Record<string, unknown> {
  return { mapping_version: CURATOR_MAPPING_VERSION, kind: "rights_policy", rights_policy: { policy_id: policy.rightsId, version_id: policy.versionId, permissions: policy.permissions, license_id: policy.licenseId, rights_holder: policy.rightsHolder, attribution_duties: policy.attributionDuties, territories: policy.territories, commercial_use_allowed: policy.commercialUseAllowed, expires_at: policy.expiresAt, privacy_or_biometric_restrictions: policy.privacyOrBiometricRestrictions, cloud_retention_allowed: policy.cloudRetentionAllowed } };
}

export function mapPendingReview(resourceValue: unknown): ReviewQueueItem {
  const resource = parseRecordResource(resourceValue); const summary = mapRecordSummary(resourceValue);
  if (resource.record.review.state !== "pending_review") throw new CuratorMappingError("Review queue may contain only pending_review records.");
  return { reviewId: resource.record.version_id, recordId: resource.record.record_id, recordTitle: summary.title, submittedAt: resource.record.created_at, submittedBy: resource.record.created_by, etag: resource.etag };
}

export function mapAuditEvent(value: unknown): AuditEvent {
  const event = object(value, "knowledge audit event");
  const action = string(event.action, "audit action");
  if (action !== "create" && action !== "revise" && action !== "import" && action !== "manifest_approve") throw new CuratorMappingError("Audit action is unsupported.");
  const manifestId = action === "manifest_approve"
    ? string(event.manifest_id, "audit manifest id")
    : optionalString(event.manifest_id ?? null, "audit manifest id");
  return { eventId: string(event.event_id, "audit event id"), occurredAt: string(event.occurred_at, "audit event time"), actor: string(event.actor_id, "audit actor"), action, recordId: optionalString(event.record_id, "audit record id"), versionId: optionalString(event.version_id, "audit version id"), idempotencyKeySha256: string(event.idempotency_key_sha256, "audit idempotency digest"), recordEtag: optionalString(event.record_etag, "audit record etag"), ...(manifestId === null ? {} : { manifestId }) };
}

export function mapRetrievalResult(value: unknown): RetrievalResult {
  const result = object(value, "retrieval result"); const candidatesValue = result.candidates;
  if (!Array.isArray(candidatesValue)) throw new CuratorMappingError("Retrieval candidates must be an array.");
  const candidates = candidatesValue.map((candidateValue) => {
    const candidate = object(candidateValue, "retrieved reference"); const binding = object(candidate.binding, "reference binding");
    const decisionValue = string(binding.decision, "binding decision");
    if (decisionValue !== "accepted" && decisionValue !== "rejected" && decisionValue !== "needs_review") throw new CuratorMappingError("Binding decision is unsupported.");
    const decision: RetrievalCandidate["decision"] = decisionValue;
    const number = (item: unknown, label: string) => { if (typeof item !== "number" || !Number.isFinite(item)) throw new CuratorMappingError(`${label} must be finite.`); return item; };
    const recordId = string(candidate.record_id, "retrieval record id");
    return { recordId, title: recordId, lexicalScore: number(candidate.lexical_score, "lexical score"), denseScore: number(candidate.dense_score, "dense score"), fusedScore: number(candidate.fusion_score, "fusion score"), decision, reasonCodes: strings(binding.reason_codes, "binding reason codes") };
  });
  const receipt = string(result.retrieval_receipt, "retrieval receipt");
  if (!/^[0-9a-f]{32}$/u.test(receipt)) throw new CuratorMappingError("Retrieval receipt is invalid.");
  return {
    snapshotId: string(result.snapshot_id, "snapshot id"),
    requirementId: string(result.requirement_id, "requirement id"),
    queryText: string(result.query_text, "query text"),
    candidates,
    receipt,
  };
}

function mapFrozenEntry(value: unknown): FrozenReferenceEntry {
  const entry = object(value, "frozen reference entry");
  const retention = entry.cloud_retention_allowed;
  if (retention !== null && typeof retention !== "boolean") throw new CuratorMappingError("entry cloud retention must be boolean or null.");
  return { requirementId: string(entry.requirement_id, "entry requirement id"), bindingId: string(entry.binding_id, "entry binding id"), referenceAssetId: string(entry.reference_asset_id, "entry asset id"), referenceVersionId: string(entry.reference_version_id, "entry version id"), referenceSha256: string(entry.reference_sha256, "entry sha256"), referenceRole: string(entry.reference_role, "entry role"), bindingStrength: string(entry.binding_strength, "entry strength"), allowedTransfers: strings(entry.allowed_transfers, "entry allowed transfers"), sourceAssertionId: optionalString(entry.source_assertion_id, "entry assertion id"), selector: optionalString(entry.selector, "entry selector"), rightsPolicyId: string(entry.rights_policy_id, "entry rights policy id"), rightsPolicyVersionId: string(entry.rights_policy_version_id, "entry rights policy version"), rightsExpiresAt: optionalString(entry.rights_expires_at, "entry rights expiry"), grantedRightsActions: strings(entry.granted_rights_actions, "entry granted rights"), cloudRetentionAllowed: retention };
}

export function mapReferenceBundle(value: unknown): ReferenceBundle {
  const bundle = object(value, "reference bundle");
  if (bundle.contract_version !== "reference_bundle_v1") throw new CuratorMappingError("Reference bundle version is unsupported.");
  const entries = (field: string) => { const value = bundle[field]; if (!Array.isArray(value)) throw new CuratorMappingError(`${field} must be an array.`); return value.map(mapFrozenEntry); };
  const status = string(bundle.status, "bundle status"); if (status !== "ready" && status !== "needs_review") throw new CuratorMappingError("Bundle status is unsupported.");
  if (!Array.isArray(bundle.evaluated_bindings)) throw new CuratorMappingError("evaluated_bindings must be an array.");
  if (typeof bundle.cloud_retention_required !== "boolean") throw new CuratorMappingError("bundle cloud retention requirement must be boolean.");
  return { contractVersion: "reference_bundle_v1", bundleId: string(bundle.bundle_id, "bundle id"), bundleSha256: string(bundle.bundle_sha256, "bundle sha256"), snapshotId: string(bundle.snapshot_id, "bundle snapshot id"), ledgerId: string(bundle.ledger_id, "bundle ledger id"), ledgerSha256: string(bundle.ledger_sha256, "bundle ledger sha256"), frozenAt: string(bundle.frozen_at, "bundle freeze time"), expiresAt: string(bundle.expires_at, "bundle expiry time"), cloudRetentionRequired: bundle.cloud_retention_required, status, selectedEntries: entries("selected_entries"), editorProjection: entries("editor_projection"), cloudEditorProjection: entries("cloud_editor_projection"), verifierProjection: entries("verifier_projection"), cloudVerifierProjection: entries("cloud_verifier_projection"), unresolvedRequirementIds: strings(bundle.unresolved_requirement_ids, "unresolved requirements"), evaluatedBindings: Array.from(bundle.evaluated_bindings, (item: unknown) => item) };
}

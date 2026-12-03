export const KNOWLEDGE_SCHEMA_VERSION = "knowledge-v1";
export const CURATOR_MAPPING_VERSION = "curator-mapping-v1";

export type ReviewState = "draft" | "pending_review" | "approved" | "rejected";
export type LifecycleState = "draft" | "active" | "rejected" | "superseded" | "withdrawn";
export type Domain = "vietnamese_uniform" | "hanoi_landmark" | "other";
export type RightsDecision = "granted" | "denied" | "unknown";
export type RightsAction = "store" | "index_text" | "index_image" | "display_to_user" | "send_to_cloud" | "use_as_editor_input" | "create_derivative" | "publish_output" | "train_or_finetune";
export type KnowledgeKind = "publisher" | "source_document" | "provenance_activity" | "applicability" | "concept" | "edge" | "assertion" | "asset" | "rights_policy" | "transfer_policy" | "asset_region" | "conflict";

export interface Page<T> { items: T[]; nextCursor: string | null; total: number; }
export interface ReviewDecision { state: ReviewState; reviewed_by: string | null; reviewed_at: string | null; reason: string | null; }

export interface KnowledgePayload {
  kind: KnowledgeKind;
  [key: string]: unknown;
}

export interface WireKnowledgeRecord {
  schema_version: typeof KNOWLEDGE_SCHEMA_VERSION;
  record_id: string;
  version_id: string;
  domain: Domain;
  revision_number: number;
  revision_of: string | null;
  created_at: string;
  created_by: string;
  lifecycle_state: LifecycleState;
  review: ReviewDecision;
  payload_sha256: string;
  payload: KnowledgePayload;
}

export interface VersionedRecordResource {
  contract_version: "curator-record-resource-v1";
  record: WireKnowledgeRecord;
  etag: string;
}

export interface DashboardSnapshot {
  recordsByState: Record<LifecycleState, number>;
  pendingReviews: number;
  unresolvedConflicts: number;
  activeIndexRevision: string | null;
  lastAuditAt: string | null;
}

export interface KnowledgeRecordSummary {
  recordId: string;
  versionId: string;
  revisionNumber: number;
  title: string;
  kind: KnowledgeKind;
  domain: Domain;
  lifecycleState: LifecycleState;
  reviewState: ReviewState;
  updatedAt: string;
  etag: string;
}

export interface KnowledgeRecord extends KnowledgeRecordSummary {
  revisionOf: string | null;
  createdBy: string;
  review: ReviewDecision;
  payloadSha256: string;
  payload: KnowledgePayload;
}

// These choices and box bounds are knowledge-v1 protocol constants, not deployment limits.
export const REFERENCE_ROLES = ["binding_standard", "identity_reference", "component_evidence", "context_reference", "illustration", "negative_example", "verification_only", "placement_guide"] as const;
export type ReferenceRole = typeof REFERENCE_ROLES[number];
export const CONFLICT_TYPES = ["version", "identity", "jurisdiction", "context", "negation", "provenance", "rights"] as const;
export type ConflictType = typeof CONFLICT_TYPES[number];
export interface NormalizedBox { x0: number; y0: number; x1: number; y1: number; }
export interface RegionCreate { label: string; role: ReferenceRole; geometry: NormalizedBox; assertion_ids: string[]; concept_ids: string[]; }
export interface AssetRegion extends RegionCreate { regionId: string; assetId: string; assetVersionId: string; assetSha256: string; selector: string; stale: boolean; etag: string; }
export interface KnowledgeAsset {
  assetId: string;
  versionId: string;
  bundlePath: string;
  mediaType: string;
  sha256: string;
  roles: string[];
  rightsPolicyId: string;
  lifecycleState: string;
  regions: AssetRegion[];
  etag: string;
}

export interface RightsPolicy {
  rightsId: string;
  versionId: string;
  permissions: Record<RightsAction, RightsDecision | undefined>;
  licenseId: string | null;
  rightsHolder: string | null;
  attributionDuties: string[];
  territories: string[];
  commercialUseAllowed: boolean | null;
  expiresAt: string | null;
  privacyOrBiometricRestrictions: string[];
  cloudRetentionAllowed: boolean | null;
  etag: string;
}

export interface RightsMatrixRow { recordId: string; recordTitle: string; lifecycleState: LifecycleState; reviewState: ReviewState; policy: RightsPolicy; action: RightsAction; decision: RightsDecision; }
export interface GraphNode { recordId: string; label: string; reviewState: ReviewState; }
export interface GraphEdge { edgeId: string; fromRecordId: string; toRecordId: string; relation: string; }
export interface GraphSnapshot { nodes: GraphNode[]; edges: GraphEdge[]; }
export interface ReviewQueueItem { reviewId: string; recordId: string; recordTitle: string; submittedAt: string; submittedBy: string; etag: string; }
export interface ConflictCreate { conflict_type: ConflictType; member_record_ids: string[]; member_version_ids: Record<string, string>; summary: string; }
export interface ConflictItem { conflictId: string; conflictType: ConflictType; recordIds: string[]; memberVersionIds: Record<string, string>; summary: string; status: "open" | "resolved" | "dismissed"; resolution: { winningRecordId: string; reason: string } | null; dismissalReason: string | null; etag: string; }
export interface IndexStatus { buildId: string | null; state: "idle" | "building" | "ready" | "failed"; activeRevision: string | null; candidateRevision: string | null; indexedRecords: number; startedAt: string | null; finishedAt: string | null; failureCode: string | null; etag: string; }
export interface RetrievalCandidate { recordId: string; title: string; lexicalScore: number; denseScore: number; fusedScore: number; decision: "accepted" | "rejected" | "needs_review"; reasonCodes: string[]; }
export interface WireRequirementRetrievalResult { snapshot_id: string; requirement_id: string; query_text: string; candidates: unknown[]; }
export interface RetrievalResult { snapshotId: string; requirementId: string; queryText: string; candidates: RetrievalCandidate[]; wire: WireRequirementRetrievalResult; }
export interface FrozenReferenceEntry { requirementId: string; bindingId: string; referenceAssetId: string; referenceVersionId: string; referenceSha256: string; referenceRole: string; bindingStrength: string; allowedTransfers: string[]; sourceAssertionId: string | null; selector: string | null; rightsPolicyId: string; rightsPolicyVersionId: string; rightsExpiresAt: string | null; grantedRightsActions: string[]; cloudRetentionAllowed: boolean | null; }
export interface ReferenceBundle { contractVersion: "reference_bundle_v1"; bundleId: string; bundleSha256: string; snapshotId: string; ledgerId: string; ledgerSha256: string; frozenAt: string; expiresAt: string; cloudRetentionRequired: boolean; status: "ready" | "needs_review"; selectedEntries: FrozenReferenceEntry[]; editorProjection: FrozenReferenceEntry[]; cloudEditorProjection: FrozenReferenceEntry[]; verifierProjection: FrozenReferenceEntry[]; cloudVerifierProjection: FrozenReferenceEntry[]; unresolvedRequirementIds: string[]; evaluatedBindings: unknown[]; }
export interface AuditEvent { eventId: string; occurredAt: string; actor: string; action: "create" | "revise" | "import" | "manifest_approve"; recordId: string | null; versionId: string | null; idempotencyKeySha256: string; recordEtag: string | null; manifestId?: string | null; }
export interface ImportValidation { valid: boolean; recordCount: number; assetCount: number; errors: Array<{ line: number | null; code: string; message: string }>; }
export interface ImportReceipt { importId: string; createdRecords: number; draftRecords: number; }
export interface RecordListQuery { search: string; state: LifecycleState | "all"; cursor?: string; limit: number; }
export interface RecordUpdate { payload: KnowledgePayload; }
export interface RetrievalQuery { requirementId: string; query: string; language: string; domain: Domain; limit: number; }

export interface KnowledgeClient {
  getDashboard(signal?: AbortSignal): Promise<DashboardSnapshot>;
  listRecords(query: RecordListQuery, signal?: AbortSignal): Promise<Page<KnowledgeRecordSummary>>;
  getRecord(recordId: string, signal?: AbortSignal): Promise<KnowledgeRecord>;
  updateRecord(recordId: string, update: RecordUpdate, etag: string): Promise<KnowledgeRecord>;
  submitReview(recordId: string, etag: string, idempotencyKey: string): Promise<KnowledgeRecord>;
  validateImport(content: string): Promise<ImportValidation>;
  importRecords(content: string, idempotencyKey: string): Promise<ImportReceipt>;
  getGraph(signal?: AbortSignal): Promise<GraphSnapshot>;
  listAssets(signal?: AbortSignal, cursor?: string): Promise<Page<KnowledgeAsset>>;
  listRegions(assetId: string, signal?: AbortSignal, cursor?: string): Promise<Page<AssetRegion>>;
  createRegion(assetId: string, region: RegionCreate, etag: string, idempotencyKey: string): Promise<AssetRegion>;
  listRights(signal?: AbortSignal, cursor?: string): Promise<Page<RightsMatrixRow>>;
  updateRights(recordId: string, rights: RightsPolicy, etag: string): Promise<RightsPolicy>;
  listReviews(signal?: AbortSignal, cursor?: string): Promise<Page<ReviewQueueItem>>;
  decideReview(reviewId: string, decision: "approved" | "rejected", etag: string, note: string): Promise<KnowledgeRecordSummary>;
  listConflicts(signal?: AbortSignal, cursor?: string): Promise<Page<ConflictItem>>;
  createConflict(conflict: ConflictCreate, etag: string, idempotencyKey: string): Promise<ConflictItem>;
  resolveConflict(conflictId: string, supersedingRecordId: string, reason: string, etag: string): Promise<ConflictItem>;
  dismissConflict(conflictId: string, reason: string, etag: string): Promise<ConflictItem>;
  getIndexStatus(signal?: AbortSignal): Promise<IndexStatus>;
  startIndexBuild(idempotencyKey: string): Promise<IndexStatus>;
  activateIndex(buildId: string, etag: string): Promise<IndexStatus>;
  retrieve(query: RetrievalQuery): Promise<RetrievalResult>;
  freezeBundle(result: RetrievalResult, selectedRecordIds: string[], idempotencyKey: string): Promise<ReferenceBundle>;
  getBundle(bundleId: string, signal?: AbortSignal): Promise<ReferenceBundle>;
  listAuditEvents(cursor?: string, signal?: AbortSignal): Promise<Page<AuditEvent>>;
}

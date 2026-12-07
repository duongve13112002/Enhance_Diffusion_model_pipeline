import type { RuntimeConfig } from "../config/runtime";
import type {
  AssetRegion,
  RegionCreate,
  ConflictCreate,
  AuditEvent,
  ConflictItem,
  DashboardSnapshot,
  GraphSnapshot,
  ImportReceipt,
  ImportValidation,
  IndexStatus,
  KnowledgeAsset,
  KnowledgeClient,
  KnowledgeRecord,
  KnowledgeRecordSummary,
  Page,
  RecordListQuery,
  RecordUpdate,
  ReferenceBundle,
  RetrievalQuery,
  RetrievalResult,
  ReviewQueueItem,
  RightsPolicy,
  RightsMatrixRow,
} from "./types";
import { mapAsset, mapRegion, mapConflict, mapAuditEvent, mapPendingReview, mapRecord, mapRecordSummary, mapReferenceBundle, mapRetrievalResult, mapRightsPolicy, rightsMatrixRows, serializeRightsPolicy } from "./mapping";
import { refusalMessage } from "./errors";

export class KnowledgeApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;

  constructor(message: string, status: number, code: string, requestId: string | null = null, options?: ErrorOptions) {
    super(message, options);
    this.name = "KnowledgeApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

interface ApiFailure {
  error?: { code?: unknown; message?: unknown };
}

export function featureUnavailable(error: unknown): boolean {
  return error instanceof KnowledgeApiError && error.status === 404 && (error.code === "not_found" || error.code === "http_404");
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function requireObject<T>(value: unknown, label: string): T {
  if (!isObject(value)) throw new KnowledgeApiError(`${label} response is malformed.`, 502, "invalid_response");
  return value as T;
}

function requireFields<T>(value: unknown, label: string, fields: readonly string[]): T {
  const result = requireObject<T>(value, label) as T & Record<string, unknown>;
  if (fields.some((field) => !(field in result))) throw new KnowledgeApiError(`${label} response is malformed.`, 502, "invalid_response");
  return result;
}

function requirePage<T>(value: unknown, label: string): Page<T> {
  const page = requireObject<Page<T>>(value, label);
  if (!Array.isArray(page.items) || !Number.isInteger(page.total)) {
    throw new KnowledgeApiError(`${label} response is malformed.`, 502, "invalid_response");
  }
  return page;
}

function mapPage<T>(value: unknown, label: string, mapItem: (item: unknown) => T): Page<T> {
  const page = requirePage<unknown>(value, label);
  try { return { items: page.items.map((item) => mapItem(item)), nextCursor: page.nextCursor, total: page.total }; }
  catch (error) { throw new KnowledgeApiError(`${label} response violates the curator mapping contract.`, 502, "invalid_response", null, { cause: error }); }
}

function encoded(value: string): string {
  return encodeURIComponent(value);
}

function combineSignals(timeoutMs: number, signal?: AbortSignal): { signal: AbortSignal; dispose: () => void } {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(new DOMException("Request timed out", "TimeoutError")), timeoutMs);
  const abort = () => controller.abort(signal?.reason);
  if (signal?.aborted) abort();
  else signal?.addEventListener("abort", abort, { once: true });
  return {
    signal: controller.signal,
    dispose: () => {
      window.clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
    },
  };
}

async function readBoundedJson(response: Response, maximumBytes: number): Promise<unknown> {
  const declared = Number(response.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > maximumBytes) {
    throw new KnowledgeApiError("Response exceeded the configured payload limit.", 502, "response_too_large");
  }
  const chunks: Uint8Array[] = [];
  let length = 0;
  if (response.body) {
    const reader = response.body.getReader();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        length += value.byteLength;
        if (length > maximumBytes) {
          await reader.cancel("configured response limit exceeded");
          throw new KnowledgeApiError("Response exceeded the configured payload limit.", 502, "response_too_large");
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
  }
  const bytes = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  if (bytes.byteLength === 0) return null;
  try {
    return JSON.parse(new TextDecoder().decode(bytes)) as unknown;
  } catch (error) {
    throw new KnowledgeApiError("Service response is not valid JSON.", 502, "invalid_json", null, { cause: error });
  }
}

export class HttpKnowledgeClient implements KnowledgeClient {
  constructor(
    private readonly config: RuntimeConfig,
    private readonly fetchImpl: typeof fetch = globalThis.fetch.bind(globalThis),
  ) {}

  private async request<T>(
    path: string,
    options: RequestInit = {},
    parse: (value: unknown) => T = (value) => requireObject<T>(value, "API"),
  ): Promise<T> {
    const url = `${this.config.apiBasePath}${path}`;
    const bodyBytes = typeof options.body === "string" ? new TextEncoder().encode(options.body).byteLength : 0;
    if (bodyBytes > this.config.maxPayloadBytes) {
      throw new KnowledgeApiError("Request exceeded the configured payload limit.", 413, "request_too_large");
    }
    const combined = combineSignals(this.config.requestTimeoutMs, options.signal ?? undefined);
    try {
      const headers = new Headers(options.headers);
      headers.set("Accept", "application/json");
      const response = await this.fetchImpl(url, {
        ...options,
        signal: combined.signal,
        credentials: "same-origin",
        redirect: "error",
        headers,
      });
      const payload = await readBoundedJson(response, this.config.maxPayloadBytes);
      if (!response.ok) {
        const failure = isObject(payload) ? (payload as ApiFailure) : {};
        const code = typeof failure.error?.code === "string" ? failure.error.code : `http_${response.status}`;
        throw new KnowledgeApiError(refusalMessage(response.status, code), response.status, code, response.headers.get("x-request-id"));
      }
      try { return parse(payload); }
      catch (error) { if (error instanceof KnowledgeApiError) throw error; throw new KnowledgeApiError("Service response violates the knowledge-v1 mapping contract.", 502, "invalid_response", response.headers.get("x-request-id"), { cause: error }); }
    } catch (error) {
      if (error instanceof KnowledgeApiError) throw error;
      if (combined.signal.aborted) {
        throw new KnowledgeApiError("Knowledge service request was cancelled or timed out.", 504, "request_timeout");
      }
      throw new KnowledgeApiError("Knowledge gateway is unavailable.", 502, "gateway_unavailable");
    } finally {
      combined.dispose();
    }
  }

  private json(method: string, body: unknown, headers: HeadersInit = {}): RequestInit {
    const requestHeaders = new Headers(headers);
    requestHeaders.set("Content-Type", "application/json");
    return { method, body: JSON.stringify(body), headers: requestHeaders };
  }

  getDashboard(signal?: AbortSignal): Promise<DashboardSnapshot> {
    return this.request("/dashboard", { signal: signal ?? null }, (value) => requireFields(value, "Dashboard", ["recordsByState", "pendingReviews", "unresolvedConflicts", "activeIndexRevision", "lastAuditAt"]));
  }

  listRecords(query: RecordListQuery, signal?: AbortSignal): Promise<Page<KnowledgeRecordSummary>> {
    const params = new URLSearchParams({ search: query.search, state: query.state, limit: String(query.limit) });
    if (query.cursor) params.set("cursor", query.cursor);
    return this.request(`/records?${params}`, { signal: signal ?? null }, (value) => mapPage(value, "Record list", mapRecordSummary));
  }

  getRecord(recordId: string, signal?: AbortSignal): Promise<KnowledgeRecord> {
    return this.request(`/records/${encoded(recordId)}`, { signal: signal ?? null }, mapRecord);
  }

  updateRecord(recordId: string, update: RecordUpdate, etag: string): Promise<KnowledgeRecord> {
    return this.request(`/records/${encoded(recordId)}`, this.json("PUT", { mapping_version: "curator-mapping-v1", payload: update.payload }, { "If-Match": etag }), mapRecord);
  }

  submitReview(recordId: string, etag: string, idempotencyKey: string): Promise<KnowledgeRecord> {
    return this.request(`/records/${encoded(recordId)}/submit-review`, {
      method: "POST", headers: { "If-Match": etag, "Idempotency-Key": idempotencyKey },
    }, (value) => {
      const submitted = mapRecord(value);
      if (submitted.recordId !== recordId || submitted.lifecycleState !== "draft"
        || submitted.reviewState !== "pending_review") {
        throw new KnowledgeApiError("The review response did not confirm submission.", 502, "invalid_response");
      }
      return submitted;
    });
  }

  validateImport(content: string): Promise<ImportValidation> {
    return this.request("/imports/validate", this.json("POST", { content }), (value) => requireFields(value, "Import validation", ["valid", "recordCount", "assetCount", "errors"]));
  }

  importRecords(content: string, idempotencyKey: string): Promise<ImportReceipt> {
    return this.request("/imports", this.json("POST", { content }, { "Idempotency-Key": idempotencyKey }), (value) => requireFields(value, "Import receipt", ["importId", "createdRecords", "draftRecords"]));
  }

  getGraph(signal?: AbortSignal): Promise<GraphSnapshot> {
    return this.request("/graph", { signal: signal ?? null }, (value) => requireFields(value, "Graph", ["nodes", "edges"]));
  }

  listAssets(signal?: AbortSignal, cursor?: string): Promise<Page<KnowledgeAsset>> {
    return this.request(`/assets${this.pageQuery(cursor)}`, { signal: signal ?? null }, (value) => mapPage(value, "Asset list", mapAsset));
  }

  listRegions(assetId: string, signal?: AbortSignal, cursor?: string): Promise<Page<AssetRegion>> {
    return this.request(`/assets/${encoded(assetId)}/regions${this.pageQuery(cursor)}`, { signal: signal ?? null }, (value) => mapPage(value, "Region list", mapRegion));
  }

  createRegion(assetId: string, region: RegionCreate, etag: string, idempotencyKey: string): Promise<AssetRegion> {
    return this.request(`/assets/${encoded(assetId)}/regions`, this.json("POST", { mapping_version: "curator-mapping-v1", ...region }, { "If-Match": etag, "Idempotency-Key": idempotencyKey }), mapRegion);
  }

  listRights(signal?: AbortSignal, cursor?: string): Promise<Page<RightsMatrixRow>> {
    return this.request(`/rights${this.pageQuery(cursor)}`, { signal: signal ?? null }, (value) => {
      const page = requirePage<unknown>(value, "Rights list");
      try { const items = page.items.flatMap(rightsMatrixRows); return { items, nextCursor: page.nextCursor, total: page.total }; }
      catch (error) { throw new KnowledgeApiError("Rights list violates the curator mapping contract.", 502, "invalid_response", null, { cause: error }); }
    });
  }

  updateRights(recordId: string, rights: RightsPolicy, etag: string): Promise<RightsPolicy> {
    return this.request(`/records/${encoded(recordId)}/rights/${encoded(rights.rightsId)}`, this.json("PUT", serializeRightsPolicy(rights), { "If-Match": etag }), mapRightsPolicy);
  }

  listReviews(signal?: AbortSignal, cursor?: string): Promise<Page<ReviewQueueItem>> {
    return this.request(`/reviews${this.pageQuery(cursor)}`, { signal: signal ?? null }, (value) => mapPage(value, "Review list", mapPendingReview));
  }

  decideReview(reviewId: string, decision: "approved" | "rejected", etag: string, note: string): Promise<KnowledgeRecordSummary> {
    return this.request(`/reviews/${encoded(reviewId)}/decisions`, this.json("POST", { state: decision, reason: note || null }, { "If-Match": etag }), mapRecordSummary);
  }

  private pageQuery(cursor?: string): string {
    const params = new URLSearchParams({ limit: String(this.config.pageSize) });
    if (cursor) params.set("cursor", cursor);
    return `?${params}`;
  }

  listConflicts(signal?: AbortSignal, cursor?: string): Promise<Page<ConflictItem>> {
    return this.request(`/conflicts${this.pageQuery(cursor)}`, { signal: signal ?? null }, (value) => mapPage(value, "Conflict list", mapConflict));
  }

  createConflict(conflict: ConflictCreate, etag: string, idempotencyKey: string): Promise<ConflictItem> {
    return this.request("/conflicts", this.json("POST", { mapping_version: "curator-mapping-v1", ...conflict }, { "If-Match": etag, "Idempotency-Key": idempotencyKey }), mapConflict);
  }

  resolveConflict(conflictId: string, supersedingRecordId: string, reason: string, etag: string): Promise<ConflictItem> {
    return this.request(`/conflicts/${encoded(conflictId)}/supersession`, this.json("POST", { supersedingRecordId, reason }, { "If-Match": etag }), mapConflict);
  }

  dismissConflict(conflictId: string, reason: string, etag: string): Promise<ConflictItem> {
    return this.request(`/conflicts/${encoded(conflictId)}/dismissal`, this.json("POST", { reason }, { "If-Match": etag }), mapConflict);
  }

  getIndexStatus(signal?: AbortSignal): Promise<IndexStatus> {
    return this.request("/index/status", { signal: signal ?? null });
  }

  startIndexBuild(idempotencyKey: string): Promise<IndexStatus> {
    return this.request("/index/builds", this.json("POST", {}, { "Idempotency-Key": idempotencyKey }));
  }

  activateIndex(buildId: string, etag: string): Promise<IndexStatus> {
    return this.request(`/index/builds/${encoded(buildId)}/activate`, this.json("POST", {}, { "If-Match": etag }));
  }

  retrieve(query: RetrievalQuery): Promise<RetrievalResult> {
    return this.request("/retrieval", this.json("POST", query), mapRetrievalResult);
  }

  freezeBundle(result: RetrievalResult, selectedRecordIds: string[], idempotencyKey: string): Promise<ReferenceBundle> {
    return this.request("/bundles", this.json("POST", {
      mapping_version: "curator-mapping-v2",
      retrieval_receipt: result.receipt,
      selected_record_ids: selectedRecordIds,
    }, { "Idempotency-Key": idempotencyKey }), mapReferenceBundle);
  }

  getBundle(bundleId: string, signal?: AbortSignal): Promise<ReferenceBundle> {
    return this.request(`/bundles/${encoded(bundleId)}`, { signal: signal ?? null }, mapReferenceBundle);
  }

  listAuditEvents(cursor?: string, signal?: AbortSignal): Promise<Page<AuditEvent>> {
    const params = new URLSearchParams();
    if (cursor) params.set("cursor", cursor);
    const suffix = params.size ? `?${params}` : "";
    return this.request(`/audit-events${suffix}`, { signal: signal ?? null }, (value) => mapPage(value, "Audit list", mapAuditEvent));
  }
}

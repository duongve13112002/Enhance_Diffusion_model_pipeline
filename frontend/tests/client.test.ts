import { describe, expect, it, vi } from "vitest";
import { HttpKnowledgeClient, KnowledgeApiError } from "../src/api/client";
import type { RuntimeConfig } from "../src/config/runtime";

const config: RuntimeConfig = { schemaVersion: "curator-runtime-v1", apiBasePath: "/test-knowledge", gatewayRequired: true, maxPayloadBytes: 1024, requestTimeoutMs: 1000, pageSize: 5, retrievalDefaultLimit: 3, retrievalMaxLimit: 8, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
const payload = { kind: "publisher" as const, publisher_id: "a/b", name: "Saved", authority_tier: "official", jurisdiction: null };
const resource = { contract_version: "curator-record-resource-v1", etag: '"2"', record: { schema_version: "knowledge-v1", record_id: "a/b", version_id: "a/b-v2", domain: "other", revision_number: 2, revision_of: "a/b-v1", created_at: "2026-01-01T00:00:00Z", created_by: "curator-1", lifecycle_state: "draft", review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null }, payload_sha256: "a".repeat(64), payload } };

describe("HttpKnowledgeClient", () => {
  it("uses same-origin credentials, encoded identifiers and ETag headers", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify(resource), { status: 200, headers: { "Content-Type": "application/json" } }));
    const client = new HttpKnowledgeClient(config, fetcher);
    await client.updateRecord("a/b", { payload }, '"1"');
    const [url, options] = fetcher.mock.calls[0]!; expect(url).toBe("/test-knowledge/records/a%2Fb"); expect(options).toMatchObject({ credentials: "same-origin", redirect: "error" }); expect(new Headers(options?.headers).get("If-Match")).toBe('"1"');
  });
  it("preserves structured stale-write evidence", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ error: { code: "etag_mismatch", message: "Stale version" } }), { status: 412, headers: { "x-request-id": "request-7" } }));
    await expect(new HttpKnowledgeClient(config, fetcher).updateRecord("rec", { payload }, '"1"')).rejects.toMatchObject({ status: 412, code: "etag_mismatch", requestId: "request-7" });
  });
  it("rejects oversized requests and responses", async () => {
    const client = new HttpKnowledgeClient(config, vi.fn<typeof fetch>());
    await expect(client.validateImport("x".repeat(2000))).rejects.toMatchObject({ status: 413, code: "request_too_large" });
    const huge = new HttpKnowledgeClient(config, vi.fn<typeof fetch>().mockResolvedValue(new Response("x", { status: 200, headers: { "content-length": "2048" } })));
    await expect(huge.getDashboard()).rejects.toMatchObject({ code: "response_too_large" });
  });
  it("normalizes transport failures without leaking request contents", async () => {
    const client = new HttpKnowledgeClient(config, vi.fn<typeof fetch>().mockRejectedValue(new Error("socket contains sensitive payload")));
    const failure = await client.getDashboard().catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(KnowledgeApiError); expect((failure as Error).message).toBe("Knowledge gateway is unavailable.");
  });
  it("rejects success-shaped unversioned record responses", async () => {
    const client = new HttpKnowledgeClient(config, vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ recordId: "fixture-only" }), { status: 200 })));
    await expect(client.getRecord("fixture-only")).rejects.toMatchObject({ status: 502, code: "invalid_response" });
  });
});

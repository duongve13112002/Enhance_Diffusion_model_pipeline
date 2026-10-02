import { describe, expect, it, vi } from "vitest";
import { featureUnavailable, HttpKnowledgeClient } from "../src/api/client";
import { refusalMessage } from "../src/api/errors";
import type { RuntimeConfig } from "../src/config/runtime";
import { conflictBody, conflictResource, regionBody, regionResource } from "./d7b-fixtures";

const config: RuntimeConfig = { schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true, maxPayloadBytes: 4096, requestTimeoutMs: 1000, pageSize: 7, retrievalDefaultLimit: 3, retrievalMaxLimit: 8, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
function response(body: unknown, status = 200) { return new Response(JSON.stringify(body), { status }); }
describe("D7b HTTP contract", () => {
  it("creates a region resource with exact body and both required headers", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response(regionResource));
    const created = await new HttpKnowledgeClient(config, fetcher).createRegion("asset/id", regionBody, '"asset-current"', "region-key");
    expect(created).toMatchObject({ regionId: "region-1", stale: true });
    const [url, options] = fetcher.mock.calls[0]!;
    expect(url).toBe("/knowledge-v1/assets/asset%2Fid/regions");
    expect(new Headers(options!.headers).get("If-Match")).toBe('"asset-current"');
    expect(new Headers(options!.headers).get("Idempotency-Key")).toBe("region-key");
    expect(JSON.parse(options!.body as string)).toEqual({ mapping_version: "curator-mapping-v1", ...regionBody });
    expect(options).toMatchObject({ credentials: "same-origin", redirect: "error", method: "POST" });
  });
  it("sends first-member and conflict ETags with pins and decision reasons", async () => {
    const fetcher = vi.fn<typeof fetch>().mockImplementation(async () => response(conflictResource)); const client = new HttpKnowledgeClient(config, fetcher);
    await client.createConflict(conflictBody, '"first-member"', "conflict-key");
    await client.resolveConflict("conflict/id", "three", "Verified source", '"conflict-current"');
    await client.dismissConflict("conflict/id", "Different contexts", '"conflict-latest"');
    const requests = fetcher.mock.calls;
    expect(requests.map(([, options]) => new Headers(options!.headers).get("If-Match"))).toEqual(['"first-member"', '"conflict-current"', '"conflict-latest"']);
    expect(requests.map(([, options]) => new Headers(options!.headers).get("Idempotency-Key"))).toEqual(["conflict-key", null, null]);
    expect(JSON.parse(requests[0]![1]!.body as string)).toEqual({ mapping_version: "curator-mapping-v1", ...conflictBody });
    expect(requests[1]![0]).toBe("/knowledge-v1/conflicts/conflict%2Fid/supersession");
    expect(JSON.parse(requests[1]![1]!.body as string)).toEqual({ supersedingRecordId: "three", reason: "Verified source" });
    expect(requests[2]![0]).toBe("/knowledge-v1/conflicts/conflict%2Fid/dismissal");
    expect(JSON.parse(requests[2]![1]!.body as string)).toEqual({ reason: "Different contexts" });
  });
  it("maps paged lists using the runtime page-size override", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValueOnce(response({ items: [regionResource], nextCursor: "7", total: 8 })).mockResolvedValueOnce(response({ items: [conflictResource], nextCursor: null, total: 1 })); const client = new HttpKnowledgeClient(config, fetcher);
    expect((await client.listRegions("asset-1", undefined, "3")).items[0]?.stale).toBe(true);
    expect((await client.listConflicts()).items[0]?.recordIds).toHaveLength(3);
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual(["/knowledge-v1/assets/asset-1/regions?limit=7&cursor=3", "/knowledge-v1/conflicts?limit=7"]);
  });
  it.each([
    ["open_conflict", "open conflict"], ["conflict_stale", "member changed"], ["conflict_member_not_active", "must be active"], ["conflict_loser_referenced", "references a losing"], ["active_graph_invalid", "would not repair"], ["review_links_unresolved", "linked record"], ["evidence_not_current", "no longer current"],
    ["etag_mismatch", "changed elsewhere"], ["idempotency_conflict", "different request"], ["conflict_closed", "already closed"], ["conflict_winner_invalid", "pinned conflict members"], ["conflict_member_invalid", "same domain"], ["conflict_members_exceeded", "too many members"], ["conflict_summary_exceeded", "Shorten it"], ["conflict_payload_exceeded", "payload limit"], ["region_area_too_small", "larger box"], ["region_links_exceeded", "fewer links"], ["region_count_exceeded", "region limit"], ["region_link_invalid", "asset's domain"], ["asset_not_editable", "no longer editable"], ["wrong_record_kind", "wrong kind"], ["dedicated_route_required", "workflow"], ["invalid_cursor", "first page"], ["invalid_request", "validation"], ["not_found", "disabled"], ["record_not_found", "no longer exists"], ["asset_not_found", "no longer exists"], ["record_version_not_found", "revision"], ["unauthorized", "authorize"], ["identity_required", "identity"], ["knowledge_conflict", "conflicted"], ["store_capacity_exhausted", "capacity"], ["service_busy", "busy"], ["service_shutting_down", "shutting down"], ["request_timeout", "timed out"], ["request_too_large", "Reduce"], ["response_too_large", "response exceeds"], ["knowledge_store_failed", "storage failed"], ["internal_error", "service failed"], ["request_failed", "could not complete"],
  ])("maps fixed refusal %s without server text", async (code, expected) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response({ error: { code, message: "PRIVATE SERVER BODY" } }, 409));
    const error = await new HttpKnowledgeClient(config, fetcher).listConflicts().catch((value: unknown) => value);
    expect(error).toMatchObject({ code }); expect((error as Error).message).toContain(expected); expect((error as Error).message).not.toContain("PRIVATE");
  });
  it("distinguishes disabled gates, validation and unknown failures safely", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response({ error: { code: "not_found", message: "PRIVATE" } }, 404));
    const gate = await new HttpKnowledgeClient(config, fetcher).listConflicts().catch((error: unknown) => error);
    expect(featureUnavailable(gate)).toBe(true);
    expect(refusalMessage(422, "unknown")).toContain("validation"); expect(refusalMessage(500, "unknown")).not.toContain("unknown");
    expect(refusalMessage(500, "__proto__")).toBeTypeOf("string");
    expect(refusalMessage(404, "unknown")).not.toContain("disabled");
  });
  it.each(["record_not_found", "asset_not_found"])("keeps %s 404 reloadable without disabling the feature", async (code) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response({ error: { code, message: "PRIVATE" } }, 404));
    const error = await new HttpKnowledgeClient(config, fetcher).listConflicts().catch((value: unknown) => value);
    expect(featureUnavailable(error)).toBe(false);
    expect((error as Error).message).toContain("no longer exists");
  });
  // Status/code pairs verified in knowledge_api.py; invalid_import validation also appears in HTTP 200 reports.
  it.each([
    [404, "review_not_found", "review item no longer exists"], [404, "bundle_not_found", "bundle no longer exists"],
    [422, "invalid_import", "import failed validation"], [503, "production_service_unavailable", "retrieval service is unavailable"],
    [422, "record_kind_changed", "kind cannot be changed"], [409, "record_not_editable", "unsubmitted draft"],
    [422, "retrieval_limit_exceeded", "configured maximum"], [409, "review_stale", "no longer pending"],
    [409, "review_submission_invalid", "editable draft"], [422, "rights_identity_changed", "identity cannot be changed"],
  ] as const)("maps backend %i %s to specific confidential guidance", async (status, code, expected) => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response({ error: { code, message: "PRIVATE SERVER BODY" } }, status));
    const error = await new HttpKnowledgeClient(config, fetcher).listConflicts().catch((value: unknown) => value);
    expect(error).toMatchObject({ status, code });
    expect((error as Error).message).toContain(expected);
    expect((error as Error).message).not.toMatch(/PRIVATE|feature is disabled/u);
    expect(featureUnavailable(error)).toBe(false);
  });
});

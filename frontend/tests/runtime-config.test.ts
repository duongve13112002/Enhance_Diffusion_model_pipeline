import { describe, expect, it, vi } from "vitest";
import { loadRuntimeConfig, parseRuntimeConfig, validateSameOriginPath } from "../src/config/runtime";

const valid = { schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true, maxPayloadBytes: 4_194_304, requestTimeoutMs: 15_000, pageSize: 25, retrievalDefaultLimit: 10, retrievalMaxLimit: 50, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };

describe("runtime configuration", () => {
  it("accepts a non-default same-origin API path and disabled feature", () => {
    const result = parseRuntimeConfig({ ...valid, apiBasePath: "/tenant-a/knowledge-v1", pageSize: 7, retrievalDefaultLimit: 3, retrievalMaxLimit: 9, features: { ...valid.features, bundles: false } });
    expect(result.apiBasePath).toBe("/tenant-a/knowledge-v1"); expect(result.pageSize).toBe(7); expect(result.retrievalDefaultLimit).toBe(3); expect(result.retrievalMaxLimit).toBe(9); expect(result.features.bundles).toBe(false);
  });
  it.each(["https://api.example.test", "//evil.test/api", "/api?token=x", "/api/../admin", "/api/%2e%2e/admin", "/%2f%2fevil.test/api", "/api\\admin", "/api/%ZZ"])("rejects unsafe paths: %s", (path) => expect(() => validateSameOriginPath(path, "path")).toThrow());
  it("rejects missing, unknown, secret, and out-of-range fields", () => {
    expect(() => parseRuntimeConfig({ ...valid, pageSize: undefined })).toThrow();
    expect(() => parseRuntimeConfig({ ...valid, endpointToken: "hidden" })).toThrow(/secret/i);
    expect(() => parseRuntimeConfig({ ...valid, maxPayloadBytes: 1 })).toThrow(/range/i);
    expect(() => parseRuntimeConfig({ ...valid, requestTimeoutMs: 120_001 })).toThrow(/range/i);
    expect(() => parseRuntimeConfig({ ...valid, pageSize: 101 })).toThrow(/range/i);
    expect(() => parseRuntimeConfig({ ...valid, retrievalDefaultLimit: 51, retrievalMaxLimit: 50 })).toThrow(/range/i);
  });
  it("loads a non-default config document path using same-origin credentials", async () => {
    document.head.innerHTML = '<meta name="runtime-config-path" content="/deploy/curator.json">';
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ ...valid, gatewayRequired: false })));
    const result = await loadRuntimeConfig(fetcher, document);
    expect(result.gatewayRequired).toBe(false); expect(fetcher).toHaveBeenCalledWith("/deploy/curator.json", expect.objectContaining({ credentials: "same-origin", redirect: "error" }));
  });
});

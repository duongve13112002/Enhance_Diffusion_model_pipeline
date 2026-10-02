import { describe, expect, it } from "vitest";
import { mapConflict, mapRecordSummary, mapRegion } from "../src/api/mapping";
import { conflictResource, regionResource } from "./d7b-fixtures";

describe("D7b resource mapping", () => {
  it("preserves region staleness, knowledge asset revision, geometry, links and ETag", () => {
    expect(mapRegion(regionResource)).toMatchObject({ regionId: "region-1", assetVersionId: "asset-head-v7", role: "component_evidence", stale: true, geometry: { x0: .1, y0: .2, x1: .4, y1: .6 }, assertion_ids: ["assertion-1"], concept_ids: ["concept-1"], etag: '"resource-v1"' });
    expect(mapRegion({ ...regionResource, stale: false }).stale).toBe(false);
    expect(mapRecordSummary(regionResource).title).toBe("Badge");
  });
  it("maps N ordered conflict members and both closed decisions", () => {
    expect(mapConflict(conflictResource)).toMatchObject({ recordIds: ["one", "two", "three"], memberVersionIds: { one: "one-head-v3", two: "two-head-v5", three: "three-head-v9" }, conflictType: "identity", status: "open", etag: '"resource-v1"' });
    const resolved = { ...conflictResource, status: "resolved", record: { ...conflictResource.record, payload: { ...conflictResource.record.payload, resolution: { winning_record_id: "three", reason: "Verified" } } } };
    expect(mapConflict(resolved).resolution).toEqual({ winningRecordId: "three", reason: "Verified" });
    const dismissed = { ...conflictResource, status: "dismissed", record: { ...conflictResource.record, payload: { ...conflictResource.record.payload, dismissal_reason: "Different contexts" } } };
    expect(mapConflict(dismissed).dismissalReason).toBe("Different contexts");
    expect(mapRecordSummary(conflictResource).title).toBe("Incompatible identities");
  });
  it("rejects malformed, unversioned and inconsistent curation resources", () => {
    for (const value of [{ ...regionResource, stale: undefined }, { ...regionResource, contract_version: "other" }, conflictResource, { ...regionResource, record: { ...regionResource.record, payload: { ...regionResource.record.payload, geometry: { x0: NaN, y0: 0, x1: 1, y1: 1 } } } }]) expect(() => mapRegion(value)).toThrow();
    for (const value of [{ ...conflictResource, status: "other" }, { ...conflictResource, status: "resolved" }, regionResource, { ...conflictResource, record: { ...conflictResource.record, payload: { ...conflictResource.record.payload, member_version_ids: { one: "v1" } } } }]) expect(() => mapConflict(value)).toThrow();
  });
});

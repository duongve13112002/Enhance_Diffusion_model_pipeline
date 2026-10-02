import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { KnowledgeApiError } from "../src/api/client";
import { refusalMessage } from "../src/api/errors";
import { mapRegion } from "../src/api/mapping";
import type { KnowledgeClient } from "../src/api/types";
import type { RuntimeConfig } from "../src/config/runtime";
import { createFakeClient } from "../src/testing/fakeClient";
import { openConflict, regionResource } from "./d7b-fixtures";

const config: RuntimeConfig = { schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true, maxPayloadBytes: 4096, requestTimeoutMs: 1000, pageSize: 7, retrievalDefaultLimit: 3, retrievalMaxLimit: 8, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
function show(path: string, client: KnowledgeClient) { window.history.pushState({}, "", path); return render(<App config={config} client={client} />); }
async function fillRegion(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(await screen.findByRole("combobox", { name: "Asset" }), "asset-1");
  await screen.findByRole("heading", { name: /Regions \(/ });
  await user.type(screen.getByLabelText("Label"), "Badge"); await user.selectOptions(screen.getByLabelText("Role"), "component_evidence");
  for (const [name, value] of [["x0", "0.1"], ["y0", "0.2"], ["x1", "0.4"], ["y1", "0.6"]]) await user.type(screen.getByLabelText(name!), value!);
}
describe("D7b curator pages", () => {
  it("blocks resolution when a version mismatch is the only blocker", async () => {
    const base = createFakeClient(); const getRecord = vi.fn<KnowledgeClient["getRecord"]>(async (id) => {
      const member = await base.getRecord(id);
      return id === "member-1" ? { ...member, versionId: "new-revision" } : member;
    });
    const resolveConflict = vi.fn(); const user = userEvent.setup(); show("/conflicts", createFakeClient({ getRecord, resolveConflict }));
    await user.click(await screen.findByRole("radio", { name: /member-3 · active/ }));
    expect(screen.getByRole("radio", { name: /member-2 · active/ })).toBeEnabled();
    await user.type(screen.getByLabelText("Decision reason for conflict-1"), "Current winner");
    expect(screen.getByRole("button", { name: "Resolve conflict" })).toBeDisabled();
    expect(resolveConflict).not.toHaveBeenCalled();
  });
  it("clears loaded pins when member text changes and aborts the replaced pin operation", async () => {
    const base = createFakeClient(); const getRecord = vi.fn<KnowledgeClient["getRecord"]>((id, signal) => base.getRecord(id, signal));
    const user = userEvent.setup(); show("/conflicts", createFakeClient({ getRecord, listConflicts: async () => ({ items: [], total: 0, nextCursor: null }) }));
    await user.type(await screen.findByLabelText("Ordered member record IDs"), "member-1 member-2");
    await user.selectOptions(screen.getByLabelText("Conflict type"), "identity"); await user.type(screen.getByLabelText("Summary"), "Identity");
    await user.click(screen.getByRole("button", { name: "Load member pins" })); await screen.findByText("member-1 · member-1-v1 · active");
    const firstSignal = getRecord.mock.calls[0]![1]!;
    await user.click(screen.getByRole("button", { name: "Load member pins" }));
    await waitFor(() => expect(getRecord).toHaveBeenCalledTimes(4)); expect(firstSignal.aborted).toBe(true);
    await screen.findByText("member-1 · member-1-v1 · active");
    expect(screen.getByRole("button", { name: "Register conflict" })).toBeEnabled();
    await user.type(screen.getByLabelText("Ordered member record IDs"), " member-3");
    expect(screen.queryByText("member-1 · member-1-v1 · active")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Register conflict" })).toBeDisabled();
  });
  it.each(["conflict_loser_referenced", "active_graph_invalid"])("renders refused decision %s inside its card", async (code) => {
    const resolveConflict = vi.fn().mockRejectedValue(new KnowledgeApiError(refusalMessage(409, code), 409, code));
    const user = userEvent.setup(); show("/conflicts", createFakeClient({ resolveConflict }));
    const heading = await screen.findByRole("heading", { name: "Competing period labels" }); const card = within(heading.closest("article")!);
    await user.click(await card.findByRole("radio", { name: /member-3 · active/ }));
    await user.type(card.getByLabelText("Decision reason for conflict-1"), "Repair evidence"); await user.click(card.getByRole("button", { name: "Resolve conflict" }));
    expect(await card.findByRole("alert")).toHaveTextContent(refusalMessage(409, code));
    expect(card.getByLabelText("Decision reason for conflict-1")).toHaveValue("Repair evidence");
  });
  it("shows a field error for a whitespace-only label", async () => {
    const createRegion = vi.fn(); const user = userEvent.setup(); show("/assets", createFakeClient({ createRegion })); await fillRegion(user);
    await user.clear(screen.getByLabelText("Label")); await user.type(screen.getByLabelText("Label"), "   ");
    await user.click(screen.getByRole("button", { name: "Create region" })); expect(await screen.findByRole("alert")).toHaveTextContent("nonblank label"); expect(createRegion).not.toHaveBeenCalled();
  });
  it("shows a field error for a whitespace-only summary", async () => {
    const createConflict = vi.fn(); const user = userEvent.setup(); show("/conflicts", createFakeClient({ createConflict }));
    await user.type(await screen.findByLabelText("Ordered member record IDs"), "member-1 member-2"); await user.selectOptions(screen.getByLabelText("Conflict type"), "identity");
    await user.click(screen.getByRole("button", { name: "Load member pins" })); await screen.findByText("member-1 · member-1-v1 · active");
    await user.type(screen.getByLabelText("Summary"), "   "); await user.click(screen.getByRole("button", { name: "Register conflict" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nonblank summary"); expect(createConflict).not.toHaveBeenCalled();
  });
  it("lists stale regions and creates a normalized region using the current asset ETag", async () => {
    const client = createFakeClient({ listRegions: vi.fn().mockResolvedValue({ items: [mapRegion(regionResource)], total: 1, nextCursor: null }) }); const create = vi.spyOn(client, "createRegion"); const user = userEvent.setup(); show("/assets", client);
    await fillRegion(user); expect(screen.getByText(/Stale asset pin/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Assertion IDs (optional)"), "assertion-1,assertion-2"); await user.type(screen.getByLabelText("Concept IDs (optional)"), "concept-1");
    await user.click(screen.getByRole("button", { name: "Create region" }));
    expect(await screen.findByText(/Region created\./)).toBeInTheDocument();
    expect(create).toHaveBeenCalledWith("asset-1", { label: "Badge", role: "component_evidence", geometry: { x0: .1, y0: .2, x1: .4, y1: .6 }, assertion_ids: ["assertion-1", "assertion-2"], concept_ids: ["concept-1"] }, '"asset-1"', expect.any(String));
  });
  it("checks box order locally and clears a definitively refused create attempt", async () => {
    const createRegion = vi.fn().mockRejectedValue(new KnowledgeApiError(refusalMessage(422, "region_area_too_small"), 422, "region_area_too_small")); const client = createFakeClient({ createRegion }); const user = userEvent.setup(); show("/assets", client); await fillRegion(user);
    await user.clear(screen.getByLabelText("x0")); await user.type(screen.getByLabelText("x0"), "0.9"); await user.click(screen.getByRole("button", { name: "Create region" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("x0 < x1"); expect(createRegion).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("x0")); await user.type(screen.getByLabelText("x0"), "0.1");
    await user.click(screen.getByRole("button", { name: "Create region" })); expect(await screen.findByRole("alert")).toHaveTextContent("larger box");
    await user.click(screen.getByRole("button", { name: "Create region" })); await waitFor(() => expect(createRegion).toHaveBeenCalledTimes(2));
    expect(createRegion.mock.calls[0]![3]).not.toBe(createRegion.mock.calls[1]![3]);
  });
  it("registers three ordered pinned members and uses the first member precondition", async () => {
    const client = createFakeClient(); const create = vi.spyOn(client, "createConflict"); const user = userEvent.setup(); show("/conflicts", client);
    await screen.findByRole("heading", { name: "Competing period labels" });
    await user.selectOptions(screen.getByLabelText("Conflict type"), "identity"); await user.type(screen.getByLabelText("Ordered member record IDs"), "member-3, member-1 member-2");
    await user.click(screen.getByRole("button", { name: "Load member pins" })); await screen.findByText("member-3 · member-3-v1 · active");
    await user.type(screen.getByLabelText("Summary"), "Manual identity conflict"); await user.click(screen.getByRole("button", { name: "Register conflict" }));
    expect(await screen.findByText("Conflict registered with the displayed revision pins.")).toBeInTheDocument();
    expect(create).toHaveBeenCalledWith({ conflict_type: "identity", member_record_ids: ["member-3", "member-1", "member-2"], member_version_ids: { "member-3": "member-3-v1", "member-1": "member-1-v1", "member-2": "member-2-v1" }, summary: "Manual identity conflict" }, '"member-3"', expect.any(String));
    await user.type(screen.getByLabelText("Ordered member record IDs"), "member-1 member-1"); await user.click(screen.getByRole("button", { name: "Load member pins" })); expect(await screen.findByRole("alert")).toHaveTextContent("unique");
  });
  it("resolves with an active winner and a reason then shows a closed decision", async () => {
    const client = createFakeClient(); const resolve = vi.spyOn(client, "resolveConflict"); const user = userEvent.setup(); show("/conflicts", client);
    await user.click(await screen.findByRole("radio", { name: /member-3 · active/ })); expect(screen.getByRole("button", { name: "Resolve conflict" })).toBeDisabled();
    await user.type(screen.getByLabelText("Decision reason for conflict-1"), "Authoritative evidence"); await user.click(screen.getByRole("button", { name: "Resolve conflict" }));
    expect(await screen.findByText("Winner: member-3 · Authoritative evidence")).toBeInTheDocument(); expect(resolve).toHaveBeenCalledWith("conflict-1", "member-3", "Authoritative evidence", '"conflict-1"');
    expect(screen.queryByRole("button", { name: "Resolve conflict" })).not.toBeInTheDocument();
  });
  it("blocks stale or inactive member resolution while permitting dismissal", async () => {
    const base = createFakeClient(); const getRecord = vi.fn(async (id: string) => { const value = await base.getRecord(id); return id === "member-1" ? { ...value, versionId: "new-revision" } : id === "member-2" ? { ...value, lifecycleState: "draft" as const } : value; });
    const client = createFakeClient({ getRecord, listConflicts: async () => ({ items: [openConflict], nextCursor: null, total: 1 }) }); const dismiss = vi.fn().mockResolvedValue({ ...openConflict, status: "dismissed", dismissalReason: "Unrelated context" }); client.dismissConflict = dismiss;
    const user = userEvent.setup(); show("/conflicts", client); expect(await screen.findByRole("radio", { name: /stale pin/ })).toBeDisabled(); expect(screen.getByRole("radio", { name: /member-2 · draft/ })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /member-3 · active/ })); await user.type(screen.getByLabelText("Decision reason for conflict-1"), "Unrelated context"); expect(screen.getByRole("button", { name: "Resolve conflict" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Dismiss conflict" })); await waitFor(() => expect(dismiss).toHaveBeenCalledWith("conflict-1", "Unrelated context", '"conflict-current"'));
  });
  it.each(["list", "create"])("disables conflict actions after a backend %s 404 gate", async (operation) => {
    const gate = new KnowledgeApiError("disabled", 404, "not_found"); const client = createFakeClient(operation === "list" ? { listConflicts: vi.fn().mockRejectedValue(gate) } : { createConflict: vi.fn().mockRejectedValue(gate) }); const user = userEvent.setup(); show("/conflicts", client);
    if (operation === "create") { await screen.findByRole("heading", { name: "Competing period labels" }); await user.selectOptions(screen.getByLabelText("Conflict type"), "context"); await user.type(screen.getByLabelText("Ordered member record IDs"), "member-1 member-2"); await user.click(screen.getByRole("button", { name: "Load member pins" })); await screen.findByText("member-1 · member-1-v1 · active"); await user.type(screen.getByLabelText("Summary"), "Context"); await user.click(screen.getByRole("button", { name: "Register conflict" })); }
    expect(await screen.findByText(/Conflicts is disabled or unavailable/)).toBeInTheDocument(); expect(screen.queryByRole("button", { name: "Register conflict" })).not.toBeInTheDocument();
  });
  it("disables region creation on a backend gate and displays the dashboard count", async () => {
    const client = createFakeClient({ listRegions: vi.fn().mockRejectedValue(new KnowledgeApiError("disabled", 404, "not_found")) }); const user = userEvent.setup(); show("/assets", client);
    await user.selectOptions(await screen.findByLabelText("Asset"), "asset-1"); expect(await screen.findByText(/Asset regions is disabled/)).toBeInTheDocument(); expect(screen.queryByRole("button", { name: "Create region" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Dashboard" })); const label = await screen.findByText("Open conflicts"); expect(within(label.parentElement!).getByText("1")).toBeInTheDocument();
  });
});

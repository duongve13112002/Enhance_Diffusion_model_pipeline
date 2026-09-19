import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { KnowledgeApiError } from "../src/api/client";
import type { RuntimeConfig } from "../src/config/runtime";
import { createFakeClient } from "../src/testing/fakeClient";

const config: RuntimeConfig = { schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true, maxPayloadBytes: 4_194_304, requestTimeoutMs: 15_000, pageSize: 25, retrievalDefaultLimit: 10, retrievalMaxLimit: 50, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
function show(path: string, client = createFakeClient(), runtime = config) { window.history.pushState({}, "", path); return render(<App config={runtime} client={client} />); }

describe("curator workflows", () => {
  beforeEach(() => window.history.pushState({}, "", "/"));

  it("supports keyboard navigation into a record editor", async () => {
    const user = userEvent.setup(); show("/records");
    expect(await screen.findByRole("heading", { name: "Knowledge records" })).toBeInTheDocument();
    await user.tab(); expect(screen.getByRole("link", { name: "Skip to main content" })).toHaveFocus();
    const recordLink = await screen.findByRole("link", { name: "Hanoi ceremonial tunic" });
    recordLink.focus(); await user.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "Hanoi ceremonial tunic" })).toBeInTheDocument();
  });

  it("turns a stale ETag into actionable editor feedback", async () => {
    const client = createFakeClient({ updateRecord: vi.fn().mockRejectedValue(new KnowledgeApiError("stale", 412, "etag_mismatch")) });
    client.getRecord = vi.fn().mockResolvedValue({ ...(await createFakeClient().getRecord("source-1")), reviewState: "draft", review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null } });
    const user = userEvent.setup(); show("/records/rec-1", client);
    await screen.findByRole("heading", { name: "Hanoi ceremonial tunic" }); await user.click(screen.getByRole("button", { name: "Create revision" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed elsewhere");
  });

  it("blocks edits while a draft is pending review", async () => {
    const client = createFakeClient(); show("/records/rec-1", client);
    expect(await screen.findByText(/not editable while it is submitted/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create revision" })).toBeDisabled();
    expect(screen.getByLabelText("Typed payload (JSON)")).toBeDisabled();
  });

  it("surfaces rights rejection and keeps the selected decision", async () => {
    const updateRights = vi.fn().mockRejectedValue(new KnowledgeApiError("Cloud use is prohibited.", 422, "rights_denied"));
    const user = userEvent.setup(); show("/rights", createFakeClient({ updateRights }));
    const select = await screen.findByRole("combobox", { name: /Decision for/ }); await user.selectOptions(select, "denied"); await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cloud use is prohibited"); expect(select).toHaveValue("denied");
  });

  it("offers retry after a gateway failure", async () => {
    const getDashboard = vi.fn().mockRejectedValueOnce(new KnowledgeApiError("Knowledge gateway is unavailable.", 502, "gateway_unavailable")).mockResolvedValue({ recordsByState: { draft: 0, active: 2, rejected: 0, superseded: 0, withdrawn: 0 }, pendingReviews: 0, unresolvedConflicts: 0, activeIndexRevision: "r2", lastAuditAt: null });
    const user = userEvent.setup(); show("/", createFakeClient({ getDashboard }));
    expect(await screen.findByRole("alert")).toHaveTextContent("gateway is unavailable"); await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Active records")).toBeInTheDocument(); expect(getDashboard).toHaveBeenCalledTimes(2);
  });

  it("hides and blocks disabled feature routes", async () => {
    show("/bundles", createFakeClient(), { ...config, features: { ...config.features, bundles: false } });
    expect(await screen.findByRole("heading", { name: "Bundles is disabled" })).toBeInTheDocument(); expect(screen.queryByRole("link", { name: "Bundles" })).not.toBeInTheDocument();
  });

  it("hides and blocks index when no production service is configured", async () => {
    show("/index", createFakeClient(), { ...config, features: { ...config.features, index: false } });
    expect(await screen.findByRole("heading", { name: "Index is disabled" })).toBeInTheDocument(); expect(screen.queryByRole("link", { name: "Index" })).not.toBeInTheDocument();
  });

  it("retrieves candidates and freezes a deliberate bundle", async () => {
    const client = createFakeClient(); const retrieve = vi.spyOn(client, "retrieve"); const freezeBundle = vi.spyOn(client, "freezeBundle"); const user = userEvent.setup(); show("/retrieval", client);
    await user.type(screen.getByLabelText("Requirement ID"), "requirement-1"); await user.type(screen.getByLabelText("Query"), "blue ceremonial tunic"); await user.click(screen.getByRole("button", { name: "Run retrieval" }));
    expect(await screen.findByRole("rowheader", { name: "source-1" })).toBeInTheDocument(); await user.click(screen.getByRole("button", { name: "Freeze selected bundle" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Bundle bundle-1 frozen"); expect(retrieve).toHaveBeenCalledOnce(); expect(freezeBundle).toHaveBeenCalledOnce();
  });

  it("moves focus to main content after route changes", async () => {
    const user = userEvent.setup(); show("/"); await screen.findByText("Active records"); await user.click(screen.getByRole("link", { name: "Records" }));
    await waitFor(() => expect(document.querySelector("main")).toHaveFocus());
  });
});

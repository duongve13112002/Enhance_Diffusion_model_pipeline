import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { App } from "../src/App";
import { HttpKnowledgeClient } from "../src/api/client";
import { prepareDraftPayload } from "../src/api/mapping";
import type { KnowledgeRecord } from "../src/api/types";
import type { RuntimeConfig } from "../src/config/runtime";
import { createFakeClient, record, retrievalResult } from "../src/testing/fakeClient";

const config: RuntimeConfig = {
  schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true,
  maxPayloadBytes: 4096, requestTimeoutMs: 5000, pageSize: 2, retrievalDefaultLimit: 1,
  retrievalMaxLimit: 2, features: { assetRegions: true, conflicts: true, index: true,
    retrieval: true, bundles: true, auditHistory: true },
};
const draft: KnowledgeRecord = {
  ...record, reviewState: "draft", review: { ...record.review, state: "draft" },
};
function show(path: string, client = createFakeClient()) {
  window.history.pushState({}, "", path);
  return render(<App config={config} client={client} />);
}

it.each(["concept", "edge", "assertion", "asset", "rights_policy"] as const)(
  "rotates only the nested version on a changed %s save",
  async (kind) => {
    const old = { version_id: "nested-1", title: "Before", linked_version_id: "pinned-v1" };
    const current: KnowledgeRecord = { ...draft, kind, payload: { kind, [kind]: old } };
    const updateRecord = vi.fn().mockResolvedValue(current);
    show("/records/source-1", createFakeClient({ getRecord: async () => current, updateRecord }));
    const user = userEvent.setup();
    const textarea = await screen.findByLabelText("Typed payload (JSON)");
    await user.clear(textarea);
    await user.paste(JSON.stringify({ kind, [kind]: { ...old, title: "After" } }));
    await user.click(screen.getByRole("button", { name: "Create revision" }));
    const [id, body, etag] = updateRecord.mock.calls[0]!;
    expect(id).toBe(current.recordId);
    expect(etag).toBe(current.etag);
    expect(body.payload[kind]).toMatchObject({ title: "After", linked_version_id: "pinned-v1" });
    expect(body.payload[kind].version_id).not.toBe(old.version_id);
  },
);

it("revises a changed rights decision with a fresh policy version", async () => {
  const client = createFakeClient();
  const original = (await client.listRights()).items[0]!;
  const updateRights = vi.spyOn(client, "updateRights");
  show("/rights", client);
  const user = userEvent.setup();
  await user.selectOptions(await screen.findByRole("combobox", { name: /Decision for/ }), "granted");
  await user.click(screen.getByRole("button", { name: "Save" }));
  const [id, policy, etag] = updateRights.mock.calls[0]!;
  expect([id, policy.rightsId, etag]).toEqual([original.recordId, original.policy.rightsId, original.policy.etag]);
  expect(policy.permissions.send_to_cloud).toBe("granted");
  expect(policy.versionId).not.toBe(original.policy.versionId);
});

it("keeps unchanged and explicitly revised version identities", () => {
  const current = { kind: "asset", asset: { version_id: "v1", asset_id: "asset-1" }, bundle_path: "before" } as const;
  const reordered = { kind: "asset", bundle_path: "before", asset: { asset_id: "asset-1", version_id: "v1" } } as const;
  expect(prepareDraftPayload(current, reordered)).toBe(reordered);
  const explicit = { ...current, asset: { ...current.asset, version_id: "given-v2" }, bundle_path: "after" };
  expect(prepareDraftPayload(current, explicit)).toBe(explicit);
  expect(prepareDraftPayload(current, { ...current, bundle_path: "after" }).asset).toMatchObject({
    asset_id: "asset-1", version_id: expect.not.stringMatching(/^v1$/u),
  });
});

it("submits a persisted draft only after an explicit action", async () => {
  const submitted: KnowledgeRecord = {
    ...draft, etag: '"pending"', reviewState: "pending_review",
    review: { ...draft.review, state: "pending_review" },
  };
  let persisted = draft;
  const submitReview = vi.fn(async () => (persisted = submitted));
  const client = Object.assign(createFakeClient({ getRecord: async () => persisted }), { submitReview });
  show("/records/source-1", client);
  const action = await screen.findByRole("button", { name: "Submit for review" });
  expect(submitReview).not.toHaveBeenCalled();
  await userEvent.setup().click(action);
  expect(submitReview).toHaveBeenCalledExactlyOnceWith(draft.recordId, draft.etag, expect.any(String));
  expect(await screen.findByText(/submitted for review/i, { selector: ".success" })).toBeInTheDocument();
});

it.each([
  ["/records", "listRecords"], ["/assets", "listAssets"], ["/rights", "listRights"],
  ["/reviews", "listReviews"], ["/audit", "listAuditEvents"],
] as const)("continues the server cursor on %s", async (path, method) => {
  const client = createFakeClient();
  const list = vi.fn().mockResolvedValueOnce({ items: [], total: 3, nextCursor: "2" })
    .mockResolvedValue({ items: [], total: 3, nextCursor: null });
  Object.assign(client, { [method]: list });
  show(path, client);
  await userEvent.setup().click(await screen.findByRole("button", { name: "Next page" }));
  const next = list.mock.calls[1]!;
  expect(next[method === "listAuditEvents" ? 0 : 1] === "2" || next[0]?.cursor === "2").toBe(true);
  expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
});

it("shows the typed retrieval refusal without exposing the server body", async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({
    error: { code: "trusted_retrieval_context_required", message: "untrusted detail" },
  }), { status: 422, headers: { "Content-Type": "application/json" } }));
  const client = new HttpKnowledgeClient(config, fetcher);
  show("/retrieval", client);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Requirement ID"), "requirement-1");
  await user.type(screen.getByLabelText("Query"), "blue tunic");
  await user.click(screen.getByRole("button", { name: "Run retrieval" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/trusted requirement context/i);
  expect(screen.queryByText("untrusted detail")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Freeze selected bundle" })).not.toBeInTheDocument();
  const request = fetcher.mock.calls[0]?.[1];
  expect(JSON.parse(String(request?.body))).not.toHaveProperty("ledger");
});

it("preserves the typed resource and authority refusals in the HTTP client", async () => {
  const fetcher = vi.fn<typeof fetch>().mockImplementation(async (path) => {
    const code = String(path).endsWith("/bundles") ? "trusted_bundle_context_required" : "index_not_active";
    return new Response(JSON.stringify({ error: { code, message: "untrusted detail" } }), {
      status: code === "index_not_active" ? 409 : 422, headers: { "Content-Type": "application/json" },
    });
  });
  const client = new HttpKnowledgeClient(config, fetcher);
  await expect(client.retrieve({
    requirementId: "requirement-1", query: "blue tunic", language: "en", domain: "other", limit: 1,
  })).rejects.toMatchObject({ code: "index_not_active", message: expect.stringMatching(/no active knowledge index/i) });
  await expect(client.freezeBundle(retrievalResult, ["source-1"], "freeze-key")).rejects.toMatchObject({
    code: "trusted_bundle_context_required", message: expect.stringMatching(/original trusted requirement context/i),
  });
  expect(JSON.parse(String(fetcher.mock.calls[1]?.[1]?.body))).not.toHaveProperty("retrieval_request");
});

it.each([null, "retrieval_receipt_unavailable", "retrieval_result_changed"])(
  "retrieves and selects through the HTTP client with freeze outcome %s",
  async (refusal) => {
    const receipt = "a".repeat(32);
    const candidate = {
      record_id: "asset-1", lexical_score: 0.4, dense_score: 0.7, fusion_score: 0.55,
      binding: { decision: "accepted", reason_codes: [] },
    };
    const retrieve = {
      snapshot_id: "snapshot-1", requirement_id: "req-1", query_text: "blue shoulder insignia",
      retrieval_receipt: receipt,
      candidates: [candidate, { ...candidate, record_id: "asset-2", binding: { decision: "needs_review", reason_codes: [] } }],
    };
    const bundle = {
      contract_version: "reference_bundle_v1", bundle_id: "bundle-1", bundle_sha256: "c".repeat(64),
      snapshot_id: "snapshot-1", ledger_id: "ledger-1", ledger_sha256: "d".repeat(64),
      frozen_at: "2026-09-18T10:00:00Z", expires_at: "2026-09-18T11:00:00Z",
      cloud_retention_required: true, status: "ready", evaluated_bindings: [],
      selected_entries: [], editor_projection: [], cloud_editor_projection: [],
      verifier_projection: [], cloud_verifier_projection: [], unresolved_requirement_ids: [],
    };
    const jsonResponse = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
      status, headers: { "Content-Type": "application/json" },
    });
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse(retrieve))
      .mockResolvedValueOnce(refusal
        ? jsonResponse({ error: { code: refusal, message: "private detail" } }, 409)
        : jsonResponse(bundle));
    show("/retrieval", new HttpKnowledgeClient(config, fetcher));
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Requirement ID"), "req-1");
    await user.type(screen.getByLabelText("Query"), "blue shoulder insignia");
    await user.selectOptions(screen.getByLabelText("Domain"), "vietnamese_uniform");
    await user.click(screen.getByRole("button", { name: "Run retrieval" }));
    const selected = await screen.findByRole("checkbox", { name: "Select asset-1" });
    expect(selected).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select asset-2" })).toBeDisabled();
    await user.click(selected);
    expect(screen.getByRole("button", { name: "Freeze selected bundle" })).toBeDisabled();
    await user.click(selected);
    await user.click(screen.getByRole("button", { name: "Freeze selected bundle" }));
    if (refusal) {
      expect(await screen.findByRole("alert")).toHaveTextContent(/run a new retrieval/i);
      expect(screen.queryByText("private detail")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Freeze selected bundle" })).not.toBeInTheDocument();
    } else {
      expect(await screen.findByRole("status")).toHaveTextContent("Bundle bundle-1 frozen");
      fetcher.mockResolvedValueOnce(jsonResponse(bundle));
      await user.click(screen.getByRole("button", { name: "Freeze selected bundle" }));
      expect(await screen.findByRole("status")).toHaveTextContent("Bundle bundle-1 frozen");
      expect(new Headers(fetcher.mock.calls[2]?.[1]?.headers).get("Idempotency-Key"))
        .toBe(new Headers(fetcher.mock.calls[1]?.[1]?.headers).get("Idempotency-Key"));
    }
    const [retrieveUrl, retrieveOptions] = fetcher.mock.calls[0]!;
    const [freezeUrl, freezeOptions] = fetcher.mock.calls[1]!;
    expect(retrieveUrl).toBe("/knowledge-v1/retrieval");
    expect(retrieveOptions?.credentials).toBe("same-origin");
    expect(JSON.parse(String(retrieveOptions?.body))).toEqual({
      requirementId: "req-1", query: "blue shoulder insignia", language: "en",
      domain: "vietnamese_uniform", limit: 1,
    });
    expect(freezeUrl).toBe("/knowledge-v1/bundles");
    expect(JSON.parse(String(freezeOptions?.body))).toEqual({
      mapping_version: "curator-mapping-v2", retrieval_receipt: receipt, selected_record_ids: ["asset-1"],
    });
    expect(new Headers(freezeOptions?.headers).get("Idempotency-Key")).toBeTruthy();
  },
);

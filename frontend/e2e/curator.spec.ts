import { expect, test, type Page, type Route } from "@playwright/test";

const runtime = { schemaVersion: "curator-runtime-v1", apiBasePath: "/knowledge-v1", gatewayRequired: true, maxPayloadBytes: 4_194_304, requestTimeoutMs: 15_000, pageSize: 25, retrievalDefaultLimit: 10, retrievalMaxLimit: 50, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
const title = "Hanoi ceremonial tunic";
const record = { contract_version: "curator-record-resource-v1", etag: '"r1"', record: { schema_version: "knowledge-v1", record_id: "rec-1", version_id: "rec-1-v1", domain: "vietnamese_uniform", revision_number: 1, revision_of: null, created_at: "2026-09-18T10:00:00Z", created_by: "curator-1", lifecycle_state: "draft", review: { state: "pending_review", reviewed_by: null, reviewed_at: null, reason: null }, payload_sha256: "a".repeat(64), payload: { kind: "source_document", source_document_id: "rec-1", title, publisher_id: "publisher-1", asset_id: "asset-1", source_locator: "urn:catalogue:1", selector: "page=1", languages: ["en"], issued_at: null } } };
const editableRecord = { ...record, record: { ...record.record, review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null } } };
const rights = { contract_version: "curator-record-resource-v1", etag: '"right-1"', record: { schema_version: "knowledge-v1", record_id: "right-1", version_id: "right-1-v1", domain: "other", revision_number: 1, revision_of: null, created_at: "2026-09-18T10:00:00Z", created_by: "curator-1", lifecycle_state: "draft", review: { state: "draft", reviewed_by: null, reviewed_at: null, reason: null }, payload_sha256: "b".repeat(64), payload: { kind: "rights_policy", rights_policy: { policy_id: "right-1", version_id: "right-1-v1", permissions: { send_to_cloud: "unknown" }, license_id: null, rights_holder: "City archive", attribution_duties: [], territories: [], commercial_use_allowed: null, expires_at: null, privacy_or_biometric_restrictions: [], cloud_retention_allowed: null } } } };

async function json(route: Route, body: unknown, status = 200) { await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) }); }
async function installRoutes(page: Page) {
  await page.route("**/runtime-config.json", (route) => json(route, runtime));
  await page.route("**/knowledge-v1/**", async (route) => {
    const url = new URL(route.request().url()); const path = url.pathname; const method = route.request().method();
    if (path.endsWith("/dashboard")) return json(route, { recordsByState: { draft: 2, active: 4, rejected: 0, superseded: 0, withdrawn: 0 }, pendingReviews: 1, unresolvedConflicts: 1, activeIndexRevision: "index-7", lastAuditAt: null });
    if (path.endsWith("/records") && method === "GET") return json(route, { items: [record], nextCursor: null, total: 1 });
    if (path.endsWith("/records/rec-1") && method === "GET") return json(route, record);
    if (path.endsWith("/graph")) return json(route, { nodes: [{ recordId: "rec-1", label: title, reviewState: "approved" }], edges: [] });
    if (path.endsWith("/assets")) return json(route, { items: [], nextCursor: null, total: 0 });
    if (path.endsWith("/rights")) return json(route, { items: [rights], nextCursor: null, total: 1 });
    if (path.endsWith("/reviews")) return json(route, { items: [record], nextCursor: null, total: 1 });
    if (path.endsWith("/conflicts")) return json(route, { items: [{ conflictId: "conflict-1", recordIds: ["rec-1", "rec-2"], summary: "Competing labels", status: "open", etag: '"c1"' }], nextCursor: null, total: 1 });
    if (path.endsWith("/index/status")) return json(route, { buildId: "build-1", state: "ready", activeRevision: "index-7", candidateRevision: "index-8", indexedRecords: 1, startedAt: null, finishedAt: null, failureCode: null, etag: '"index-8"' });
    if (path.endsWith("/retrieval")) return json(route, { snapshot_id: "index-7", requirement_id: "req-1", query_text: "ceremonial tunic", candidates: [{ record_id: "rec-1", binding: { decision: "accepted", reason_codes: ["rights_granted"] }, lexical_score: .8, dense_score: .7, fusion_score: .75 }] });
    if (path.endsWith("/bundles") && method === "POST") { const entry = { requirement_id: "req-1", binding_id: "binding-1", reference_asset_id: "asset-1", reference_version_id: "asset-1-v1", reference_sha256: "b".repeat(64), reference_role: "illustration", binding_strength: "SHOULD_GUIDE", allowed_transfers: [], source_assertion_id: null, selector: null, rights_policy_id: "rights-1", rights_policy_version_id: "rights-1-v1", rights_expires_at: null, granted_rights_actions: ["use_as_editor_input"], cloud_retention_allowed: null }; return json(route, { contract_version: "reference_bundle_v1", bundle_id: "bundle-1", bundle_sha256: "a".repeat(64), snapshot_id: "index-7", ledger_id: "ledger-1", ledger_sha256: "c".repeat(64), frozen_at: "2026-09-18T10:00:00Z", expires_at: "2026-09-18T11:00:00Z", cloud_retention_required: true, status: "ready", evaluated_bindings: [], selected_entries: [entry], editor_projection: [entry], cloud_editor_projection: [], verifier_projection: [entry], cloud_verifier_projection: [], unresolved_requirement_ids: [] }); }
    if (path.endsWith("/audit-events")) return json(route, { items: [], nextCursor: null, total: 0 });
    return json(route, { error: { code: "not_found", message: "Fixture route not found" } }, 404);
  });
}

test.beforeEach(async ({ page }) => { await installRoutes(page); });

test("keyboard navigation reaches all primary curator workflows", async ({ page }) => {
  await page.goto("/"); await expect(page.getByRole("heading", { name: "Curator dashboard" })).toBeVisible();
  await page.keyboard.press("Tab"); await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  const destinations = [["Records", "Knowledge records"], ["Graph", "Knowledge graph"], ["Assets & regions", "Assets and regions"], ["Rights", "Rights matrix"], ["Reviews", "Review queue"], ["Conflicts", "Conflicts and supersession"], ["Index", "Index status"], ["Retrieval", "Retrieval playground"], ["Bundles", "Bundle inspector"], ["Audit", "Audit history"]] as const;
  for (const [link, heading] of destinations) { await page.getByRole("link", { name: link, exact: true }).click(); await expect(page.getByRole("heading", { name: heading })).toBeVisible(); }
});

test("stale editor write is blocked with reload guidance", async ({ page }) => {
  await page.route("**/knowledge-v1/records/rec-1", async (route) => route.request().method() === "PUT" ? json(route, { error: { code: "etag_mismatch", message: "stale" } }, 412) : json(route, editableRecord));
  await page.goto("/records/rec-1"); await page.getByRole("button", { name: "Create revision" }).click(); await expect(page.getByRole("alert")).toContainText("changed elsewhere");
});

test("rights rejection remains visible", async ({ page }) => {
  await page.route("**/knowledge-v1/records/right-1/rights/right-1", (route) => json(route, { error: { code: "rights_denied", message: "Cloud editing is prohibited." } }, 422));
  await page.goto("/rights"); const decision = page.getByRole("combobox", { name: /Decision for.*send_to_cloud/ }); await decision.selectOption("denied"); const row = page.getByRole("row").filter({ has: decision }); await row.getByRole("button", { name: "Save" }).click(); await expect(page.getByRole("alert")).toContainText("Cloud editing is prohibited");
});

test("gateway failure is recoverable without leaving the route", async ({ page }) => {
  let calls = 0; await page.route("**/knowledge-v1/dashboard", (route) => { calls += 1; return calls === 1 ? json(route, { error: { code: "gateway_unavailable", message: "Gateway unavailable." } }, 502) : json(route, { recordsByState: { draft: 0, active: 1, rejected: 0, superseded: 0, withdrawn: 0 }, pendingReviews: 0, unresolvedConflicts: 0, activeIndexRevision: "index-7", lastAuditAt: null }); });
  await page.goto("/"); await expect(page.getByRole("alert")).toContainText("Gateway unavailable"); await page.getByRole("button", { name: "Try again" }).click(); await expect(page.getByText("Active records")).toBeVisible();
});

test("curator completes import review index retrieval and bundle workflow", async ({ page }) => {
  await page.route("**/knowledge-v1/imports/validate", (route) => json(route, { valid: true, recordCount: 1, assetCount: 0, errors: [] }));
  await page.route("**/knowledge-v1/imports", (route) => json(route, { importId: "import-1", createdRecords: 1, draftRecords: 1 }));
  await page.route("**/knowledge-v1/reviews/rec-1-v1/decisions", (route) => json(route, record));
  await page.route("**/knowledge-v1/index/builds", (route) => json(route, { buildId: "build-2", state: "ready", activeRevision: "index-7", candidateRevision: "index-8", indexedRecords: 1, startedAt: null, finishedAt: null, failureCode: null, etag: '"index-8"' }));
  await page.route("**/knowledge-v1/index/builds/build-1/activate", (route) => json(route, { buildId: "build-1", state: "idle", activeRevision: "index-8", candidateRevision: null, indexedRecords: 1, startedAt: null, finishedAt: null, failureCode: null, etag: '"index-8-active"' }));

  await page.goto("/records");
  await page.getByLabel("Records").fill(JSON.stringify(record.record));
  await page.getByRole("button", { name: "Validate import" }).click();
  await expect(page.getByRole("status")).toContainText("1 records and 0 assets are valid");
  await page.getByRole("button", { name: "Import validated drafts" }).click();
  await expect(page.getByText("Imported 1 records as drafts.", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Reviews", exact: true }).click();
  await page.getByLabel("Decision reason").fill("Official source and rights evidence reviewed.");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Review approved.", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Index", exact: true }).click();
  await page.getByRole("button", { name: "Start build" }).click();
  await expect(page.getByText("Build build-2 started.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Activate candidate" }).click();
  await expect(page.getByText("Candidate revision activated.", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Retrieval", exact: true }).click();
  await page.getByLabel("Requirement ID").fill("req-1");
  await page.getByLabel("Query").fill("ceremonial tunic");
  await page.getByRole("button", { name: "Run retrieval" }).click();
  await expect(page.getByRole("heading", { name: "Candidates" })).toBeVisible();
  await page.getByRole("button", { name: "Freeze selected bundle" }).click();
  await expect(page.getByText(/^Bundle bundle-1 frozen with digest /)).toBeVisible();
});

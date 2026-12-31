# Curator SPA

React, TypeScript, and Vite frontend for the versioned `knowledge-v1` curator API. The application obtains a public, same-origin runtime profile before rendering and relies on the authenticated gateway for identity. It neither accepts nor stores credentials.

## Local setup

Use Node 24 or 26 and exactly pnpm 11.19.0. Package, temporary, cache, Playwright browser, and build artifacts are constrained to this directory by `.npmrc` and the local wrappers.

```powershell
node scripts/pnpm-local.mjs install --frozen-lockfile
node scripts/pnpm-local.mjs run typecheck
node scripts/pnpm-local.mjs run lint
node scripts/pnpm-local.mjs run test
node scripts/pnpm-local.mjs run build
node scripts/pnpm-local.mjs exec playwright install chromium
node scripts/pnpm-local.mjs run e2e
```

Run package installation only when network use has been authorized. Playwright browser acquisition is also a separate, networked setup step and must use `PLAYWRIGHT_BROWSERS_PATH=frontend/.cache/playwright-browsers`; the scripts already set it for test execution.

If the Playwright installer cannot finish on a host but a verified browser executable is already present below `frontend/.cache/playwright-browsers`, E2E can select that project-local file explicitly. The configuration rejects missing files and paths that resolve outside the browser cache. This is a test setup override, not evidence that the normal installer succeeded:

```powershell
$env:PLAYWRIGHT_EXECUTABLE_PATH = (Resolve-Path .cache/playwright-browsers/chromium-1161/chrome-win/chrome.exe).Path
node scripts/pnpm-local.mjs run e2e
Remove-Item Env:PLAYWRIGHT_EXECUTABLE_PATH
```

The `chromium-1161` path above documents the bounded Windows 2026-09-23 run; use only the verified browser version installed for the pinned Playwright package on another host. Linux uses its own project-local executable path and the same containment rule. The six Playwright workflows use mocked API routes and do not qualify live Python or image-model behavior. The PM D7b rerun passed **6/6**, including the complete curation workflow, using `frontend/.tmp/d7b-playwright.config.ts`; its report is `.tmp/d7b/pm-e2e-rerun.md`. Attempt 2 also passed the six workflows once. See [the attempt report](../tasks/archive/closed-20261231/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-2-d7b).

## Runtime integration

The HTML meta element selects a same-origin public configuration document, currently `/runtime-config.json`. `public/runtime-config.json` is the deployable example. `apiBasePath` must be a same-origin absolute path; URL origins, queries, fragments, traversal, backslashes, unknown fields, and secret-like keys fail closed. The application sends `credentials: same-origin` and never builds an authorization header.

The gateway must expose the versioned operations implemented by `src/api/client.ts`, preserve structured error bodies, provide ETags for mutable resources, and route SPA paths back to `index.html`. A `412` is treated as a stale edit, rights failures remain visible, and transport failures are retryable by the user. Production responses are never mocked; deterministic fixtures live only in `src/testing`, `tests`, and `e2e`. The checked-in static `public/runtime-config.json` is a conservative standalone example with index, retrieval, bundle, asset-region and conflict workflows disabled; it is not the current `configs/dev.yaml` service profile. A gateway serving the development backend must use that backend's same-origin `/runtime-config.json`, which now advertises concrete index/retrieval/bundle routes without claiming an approved corpus or qualified index. Record and rights editors also disable mutation while a draft is pending review; the API independently enforces that boundary.

For a keyed deployment, serve the UI and runtime document through the same-origin gateway. The gateway supplies upstream authorization for the keyed listener, including on `/runtime-config.json`. The retrieval form sends ordinary selectors. The knowledge server resolves the reviewed requirement grant and returns a short-lived receipt with the candidates. Freeze sends the receipt, selected record IDs, and an idempotency key. If the receipt expires or the index changes, run retrieval again. [Server setup](../docs/knowledge-platform.md#curator-retrieval-grants)

Changed nested draft payloads get a fresh version identity on save when the editor still holds the old one. The backend enforces immutable revisions and the ETag. **Submit for review** is a separate action on the saved draft. It sends the head ETag and an idempotency key, then reloads the record to reconcile the review state. Follow a region's link from its asset to submit it through the same workflow. The lists use server cursors and configured page sizes, and the asset selector shows the assets on its current page.

### Knowledge contract mapping

`src/api/types.ts` mirrors the backend `knowledge-v1` record vocabulary: immutable `record_id`/`version_id` revisions, `draft|active|rejected|superseded|withdrawn` lifecycle states, `draft|pending_review|approved|rejected` review states, all twelve discriminated payload kinds (including `asset_region` and `conflict`), and `RightsAction` decisions `granted|denied|unknown`. The gateway wraps each record and its HTTP concurrency token in this explicit resource contract:

```json
{
  "contract_version": "curator-record-resource-v1",
  "record": { "schema_version": "knowledge-v1", "...": "complete KnowledgeRecord" },
  "etag": "opaque If-Match value"
}
```

`src/api/mapping.ts` is the only production translation boundary. It maps every payload discriminator to a human label, maps asset and rights-policy payloads without inventing absent metadata, derives the review queue only from `pending_review` record resources, maps the exact append-only audit fields, preserves `RequirementRetrievalResult` binding decisions and `reference_bundle_v1` projections, displays an omitted rights permission as the backend's conservative `denied` decision, and serializes rights revisions with `curator-mapping-v1`. Mapping tests cover every discriminator, asset fields, all RightsAction rows, conservative omission, review/audit translation, retrieval/bundle translation, and version/schema rejection. Record editing operates on one typed payload and creates a revision; it is not the former aggregate source/assertion DTO.

The API contract and runtime response shapes must be confirmed during S6-01/S6-02 integration. In particular, region mutations require an asset ETag, index activation requires a build concurrency token, and error responses are expected as `{ "error": { "code": string, "message": string } }`.

### Regions and conflicts (D7b)

Select an asset to page through its regions and see the server-computed stale/current asset pin. Create a normalized box with a label, one explicit reference role and optional assertion/concept IDs separated by commas or whitespace. The server derives the selector and pins the knowledge asset revision and hash. `createRegion` maps that region resource, not an asset response. Regions still use the ordinary review lifecycle.

Conflict registration accepts at least two unique ordered ordinary record IDs. Load and inspect their current knowledge revision pins before registering a type and summary; the first member supplies the create ETag. An open conflict offers current active winners, but supersession requires every member to remain active and match its pin. Provide a reason for supersession or dismissal; closed cards show the decision and offer no mutation. Stale and draft-member conflicts can still be dismissed. Refresh returns to the first list page. The dashboard displays the backend's open-conflict count.

The client sends `If-Match` on region/conflict mutations and `Idempotency-Key` on their creates. After an ambiguous region-create failure (network/timeout/5xx or an unrecognized reply), an unchanged retry replays the exact original asset ID, body, asset ETag and key without another head lookup, even if the asset has moved. Any input edit or **Start a new attempt** discards that tuple so the next create uses a fresh head and key. Success or a known definitive 4xx refusal clears it too. Conflict creation retains its key for unchanged displayed pins. Pin lookups are aborted on replacement and page exit; editing member text invalidates loaded pins. Blank labels and summaries show field errors. Backend gate codes hide the feature's actions, while missing assets, records, reviews and bundles remain specific errors. Unknown codes stay sanitized. Server messages and raw bodies are never rendered. The mappings preserve D7a staleness, ordered pins, ETags and both decision shapes. These contracts and refusals are documented in [knowledge-platform.md](../docs/knowledge-platform.md#d7b-wire-contract).

No backend curation limits are exposed in the public runtime contract. The UI checks only protocol geometry/uniqueness/type requirements and relies on server refusal codes for configured area, region/link/member/summary/payload limits. Page size, transport bounds and feature flags continue to come from the existing validated runtime configuration. The static public profile stays unchanged with curation disabled.

For a worktree with authorized read-only dependency/browser junctions, avoid Vite's default ESM loader, which writes `node_modules/.vite-temp`. Use Vite 6's `--configLoader runner` for build/preview and an in-memory CommonJS Vitest config with the same setup/include/environment and automatic JSX. The D7b task records the exact temporary harness and commands. Keep the real filesystem browser-containment tests unchanged; exclude their execution when their fixtures would write through the browser junction, and run them on main at integration. Explicit shared-browser selection belongs only in the task-owned Playwright harness; the production browser containment guard is unchanged.

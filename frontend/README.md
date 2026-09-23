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

The `chromium-1161` path above documents the bounded Windows 2026-09-23 run; use only the verified browser version installed for the pinned Playwright package on another host. Linux uses its own project-local executable path and the same containment rule. The five Playwright workflows use mocked API routes and do not qualify live Python or image-model behavior.

## Runtime integration

The HTML meta element selects a same-origin public configuration document, currently `/runtime-config.json`. `public/runtime-config.json` is the deployable example. `apiBasePath` must be a same-origin absolute path; URL origins, queries, fragments, traversal, backslashes, unknown fields, and secret-like keys fail closed. The application sends `credentials: same-origin` and never builds an authorization header.

The gateway must expose the versioned operations implemented by `src/api/client.ts`, preserve structured error bodies, provide ETags for mutable resources, and route SPA paths back to `index.html`. A `412` is treated as a stale edit, rights failures remain visible, and transport failures are retryable by the user. Production responses are never mocked; deterministic fixtures live only in `src/testing`, `tests`, and `e2e`. The checked-in static `public/runtime-config.json` is a conservative standalone example with index, retrieval, bundle, asset-region and conflict workflows disabled; it is not the current `configs/dev.yaml` service profile. A gateway serving the development backend must use that backend's same-origin `/runtime-config.json`, which now advertises concrete index/retrieval/bundle routes without claiming an approved corpus or qualified index. Record and rights editors also disable mutation while a draft is pending review; the API independently enforces that boundary.

### Knowledge contract mapping

`src/api/types.ts` mirrors the backend `knowledge-v1` record vocabulary: immutable `record_id`/`version_id` revisions, `draft|active|rejected|superseded|withdrawn` lifecycle states, `draft|pending_review|approved|rejected` review states, all ten discriminated payload kinds, and `RightsAction` decisions `granted|denied|unknown`. The gateway wraps each record and its HTTP concurrency token in this explicit resource contract:

```json
{
  "contract_version": "curator-record-resource-v1",
  "record": { "schema_version": "knowledge-v1", "...": "complete KnowledgeRecord" },
  "etag": "opaque If-Match value"
}
```

`src/api/mapping.ts` is the only production translation boundary. It maps every payload discriminator to a human label, maps asset and rights-policy payloads without inventing absent metadata, derives the review queue only from `pending_review` record resources, maps the exact append-only audit fields, preserves `RequirementRetrievalResult` binding decisions and `reference_bundle_v1` projections, displays an omitted rights permission as the backend's conservative `denied` decision, and serializes rights revisions with `curator-mapping-v1`. Mapping tests cover every discriminator, asset fields, all RightsAction rows, conservative omission, review/audit translation, retrieval/bundle translation, and version/schema rejection. Record editing operates on one typed payload and creates a revision; it is not the former aggregate source/assertion DTO.

The API contract and runtime response shapes must be confirmed during S6-01/S6-02 integration. In particular, region mutations require an asset ETag, index activation requires a build concurrency token, and error responses are expected as `{ "error": { "code": string, "message": string } }`.

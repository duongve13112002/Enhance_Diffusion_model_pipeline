# R3-E2E acquisition and generation boundaries

Purpose: constrain `scripts/r3_e2e/` acquisition, quarantine and evaluation.
Current verification: a3 follow-up, 2026-10-09; primary documentation read over the web,
synthetic CPU tests only. No image-service API, binary download, provider or GPU call.
Research evidence, configuration audit and commands are owned by
[the follow-up task record](../../tasks/archive/closed-20261231/R3_E2E_COLLECTOR_TASK.md#a3-follow-up).

## Documentation findings and acquisition gate

- [CommonsMetadata](https://www.mediawiki.org/wiki/Extension:CommonsMetadata)
  describes `LicenseShortName` as human-readable and `License` as a best guess
  that may change; multi-licence fields are unreliable. It does **not** establish
  the guaranteed canonical machine-identity contract required by this task.
  [Machine-readable data](https://commons.wikimedia.org/wiki/Commons:Machine-readable_data)
  explains template short/long names, attribution and restrictions.
  The PM's replacement readiness policy requires independently agreeing claims;
  display text alone never grants licence authority.
- [Choosing a licence](https://commons.wikimedia.org/wiki/Commons:Choosing_a_license/en)
  documents CC0 1.0 and BY/BY-SA versions 1.0, 2.0, 2.5, 3.0 and 4.0.
  Exact `extmetadata.License` mappings across those versions remain unverified.
  The local parser requires one machine identity, deed, short name, terms,
  copyright and attribution flags to agree. Missing, excluded, conflicting,
  ported, multi-licence and unknown forms refuse. `Restrictions` must explicitly
  contain an empty string or list. Supplementary licence prose and ambiguous
  rights-bearing categories refuse; a singular machine field cannot override them.
  Synthetic fixtures exercise `cc0` and `cc-by[-sa]-<version>` without certifying
  an upstream guarantee. Raw rights evidence is retained and revalidated in
  manifests (full extmetadata and categories); old partial-evidence manifests refuse.
- [Imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo),
  [Search](https://www.mediawiki.org/wiki/API:Search),
  [Query](https://www.mediawiki.org/wiki/API:Query),
  [Continue](https://www.mediawiki.org/wiki/API:Continue) and
  [Categories](https://www.mediawiki.org/wiki/API:Categories) document query
  composition, metadata fields and continuation. Extmetadata is expensive;
  request few results. Category continuation is conservatively rejected locally.
- The [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy)
  requires informative client identity and operator contact.
  [API etiquette](https://www.mediawiki.org/wiki/API:Etiquette) recommends serial
  requests and considerate rates/backoff. The example's 1 request/second remains
  local policy, not a certified Wikimedia rate allowance.
- Openverse's [media-property documentation](https://docs.openverse.org/meta/media_properties/api.html)
  identifies `license`, `license_version`, `creator`, `creator_url`,
  `foreign_landing_url`, and distinct source/provider fields. Required `license`
  and `license_version` decide identity; optional top-level or nested
  `meta_data.license_url` must agree when present. The canonical attribution link
  is derived from that identity, while the full raw record preserves absent fields.
  [Throttling documentation](https://docs.openverse.org/api/reference/authentication_and_throttling.html)
  was read on 2026-10-09: it publishes no anonymous numeric limits. This is an
  observed absence, not a quoted numeric allowance. Server source-filter spelling
  remains unverified; the exact client-side Wikimedia filter remains.

**PM decision pending user review:** the unconditional
`acquisition_contract_unverified` refusal is replaced by the reconciliation above.
Network opt-in and descriptive User-Agent/contact remain required. The example
paces serial requests at 1 request/second; validated slower overrides are allowed,
with a local ceiling of 1. Required `max_consecutive_throttles` is 3 in the example.
HTTP 429/503 count across calls and retries for each source; a non-throttle HTTP
response resets that source's count. A reached limit stops the source for this run.
The report names stopped sources and marks affected concepts incomplete even when
the secondary source fills the quota. Shared binary-host delays/stops also bind
requests reached through the other API.

[Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#name-retry-after) decimal
seconds and canonical IMF-fixdate dates are honored within configured
`max_backoff_seconds`; absent advice uses bounded exponential backoff. Malformed,
unsupported date forms (including obsolete HTTP dates), or over-budget advice stop
the source instead of shortening its wait. Exhausting one call's retries does not
erase the next permitted request time. Serial-lock admission uses request_timeout.

This is a conservative local readiness policy, not a guarantee of upstream licence
accuracy or rate entitlement. Independent review remains required before downloads;
this attempt made no live calls. All acquired images still require the unchanged
hash-bound review while quarantined. CPU tests do not prove content safety.

## Yield rules (R3-COLLECTOR-YIELD a2)

- Jurisdiction port codes are an allowlist in the collector. The codes were taken from the
  Wikipedia list of Creative Commons jurisdiction ports (read 2026-10-09, secondary); the CC
  wiki Jurisdiction Database and licence pages (read 2026-10-09) do not list the URL codes.
  CommonsMetadata `LicenseParser` (master, read 2026-10-09) accepts any two word characters
  or `scotland` as a region, which is why the collector must not.
- Verification status: CPU/source tests only; the live `--metadata-only` report decides
  whether a real port or a field shape is missing.

## Authority and evaluation

- Limits stay at at most 300 images and 600000000 stored reference bytes, including
  metadata and atomic-write peaks; exclusive locks have no payload. Per-concept
  counts use unique digests across queries, pages, sources and aliases. New concept
  matches against promoted pixels remain pending without altering their approval.
- Review records bind exact manifest bytes and concept queries; promotion/resume
  revalidate them and the hash-bound prompt registry. Changed or legacy approvals
  refuse without invented replacement decisions. Stale evidence is preserved.
- Label and ADD displays use anonymous IDs. Private keys/receipts retain original
  IDs and provenance. Diagnostic prose is projected to fixed neutral categories.
  ADD placement permits neutral region enums or normalized `box: [x0,y0,x1,y1]`,
  optionally with `region`; arbitrary strings/dictionaries refuse before writes.
  Page versions contain numeric components only. Requirement text and legally
  required reference credits remain user content.
- Required `add_review.binding_directory` is private, contained and disjoint from
  public pages. Exports identify their create-only receipt. Ingestion rehashes exact
  manifest/page bytes plus original and displayed source/candidate pixels, for
  standalone and integrated pages. Legacy unbound exports refuse.
- `cannot_judge` stays separate from false-pass numerator/denominator. Human
  `added_correctly` never changes `completed_unverified` to an automatic pass.

The approved prompt registry still contains 60 entries. Haiku's configured sample
is about 50, with at most 60 successful calls and 20 API errors; remaining assets
stay quarantined. FLUX.2 Klein generation follows its separately merged profile;
the historical Qwen profile is not a substitute. Provider quality, real browser
rendering, GPU/performance and H200/Linux live qualification remain `not_run`.

Installed-source evidence reused from a1/a2: CPython 3.12 socket/HTTP/JSON,
Pillow 12.3.0 verification/orientation/RGBA copying and Pydantic 2.13.5 strict
validation. No dependency added. Note-index edit omitted under the task's explicit
two-document scope; the existing index entry remains the entrypoint.

## S25 planner resolution (decision 860, R-261, R-267)

The r4 job receipt records an early unavailable retrieval with
`cause: model_reading_missing`, no `retrieval.references`, an untrusted attribution
of `planner_binding_ambiguous`, and integer zero sent counts in `reference_payload`.
Source inspection traced these fields to `generation_pipeline.py` and
`planner_attribution.py` at base f38208ca. The next-run gate can use their bound
record through [the planner resolution](../../scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028).
The gate also accepts the causes `no_mentions` and `model_quote_unbound`; its
other evidence checks are the same for all three.
The focused tests use a synthetic receipt and a fix-source double. The live rerun
and quality qualification are `not_run`.

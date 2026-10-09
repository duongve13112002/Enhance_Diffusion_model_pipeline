# R3-E2E acquisition and generation boundaries

Purpose: constrain `scripts/r3_e2e/` acquisition, quarantine and evaluation.
Current verification: a3, 2026-10-09; primary documentation read over the web,
synthetic CPU tests only. No image-service API, binary download, provider or GPU call.
Research evidence, configuration audit and commands are owned by
[the a3 task record](../../tasks/R3_E2E_COLLECTOR_TASK.md#a3).

## Documentation findings and acquisition gate

- [CommonsMetadata](https://www.mediawiki.org/wiki/Extension:CommonsMetadata)
  describes `LicenseShortName` as human-readable and `License` as a best guess
  that may change; multi-licence fields are unreliable. It does **not** establish
  the guaranteed canonical machine-identity contract required by this task.
  [Machine-readable data](https://commons.wikimedia.org/wiki/Commons:Machine-readable_data)
  explains template short/long names, attribution and restrictions.
  Display text therefore never grants licence authority.
- [Choosing a licence](https://commons.wikimedia.org/wiki/Commons:Choosing_a_license/en)
  documents CC0 1.0 and BY/BY-SA versions 1.0, 2.0, 2.5, 3.0 and 4.0.
  Exact `extmetadata.License` mappings across those versions remain unverified.
  The local parser requires one machine identity, deed, short name, terms,
  copyright and attribution flags to agree. Missing, excluded, conflicting,
  ported, multi-licence and unknown forms refuse; extra restrictions refuse.
  Synthetic fixtures exercise `cc0` and `cc-by[-sa]-<version>` without certifying
  an upstream guarantee. Raw rights evidence is retained and revalidated in
  manifests; old manifests without it refuse.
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
  `foreign_landing_url`, and distinct source/provider fields. Nested
  `meta_data.license_url` is reconciled when supplied. The public API reference
  could not be retrieved; numeric anonymous limits and server source-filter
  spelling remain unverified. [Throttling documentation](https://docs.openverse.org/api/reference/authentication_and_throttling.html)
  explains implementation tiers without confirming those numeric limits.
  No source query is guessed; the exact client-side Wikimedia filter remains.

**Acquisition is BLOCKED:** real `OfficialClient.get` refuses with
`acquisition_contract_unverified` before transport, even with network enabled.
Only explicitly injected offline transports exercise the local contract. This is
the user's required fail-closed response to unverified facts, not download readiness.
PM must resolve primary contract evidence and obtain independent acceptance of a
follow-up before enabling acquisition. Passing CPU tests is not authority to remove
the gate. No provider rate, licence validity or content safety is inferred.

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

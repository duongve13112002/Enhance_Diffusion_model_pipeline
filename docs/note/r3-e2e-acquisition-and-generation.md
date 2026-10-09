# R3-E2E acquisition and generation boundaries

Purpose: constrain decisions 182/200 tooling in `scripts/r3_e2e/`. Inspected offline
2026-10-09 at base 1173d30; no API, credential, GPU/model or provider call performed.

| Source actually read | Finding | Evidence class |
|---|---|---|
| N003, N014 | Provenance/rights and visual authority are distinct. Neither documents requested Commons/Openverse fields. | documented local policy |
| User brief | Fixtures use the named API fields only. Endpoint spelling, pagination, source IDs, usage-term strings and SHA1 encodings remain unverified upstream. | assumption about external APIs |
| image_generation.py, image_generation_client.py, qwen21_generation_smoke.py | Existing client normalizes requests and binds identity/policy/hashes/geometry; listener owns compute and precision. | source-verified |
| claude_client.py, claude_call_ledger.py, claude_runtime.py, claude_vlm_smoke.py | Verification supports image batches, strict-schema validation and shared durable spend reservations. | source-verified |
| Python 3.12 http/client.py; Pillow 12.3.0; Pydantic 2.13.5 | Checked public socket plus host SNI; read1 bounded reads; verify/reopen/exif_transpose and fresh RGB PNG; strict model validators. | source-verified and synthetic CPU evidence |

Primary entrypoints for later PM verification: [Commons imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo),
[CommonsMetadata](https://www.mediawiki.org/wiki/Extension:CommonsMetadata),
[Openverse API](https://api.openverse.org/v1/). These links were **not accessed** here.

Metadata cannot establish pixel safety. Every collected image is quarantined until
hash-bound approval and promotion. Decision-200 Claude review is an approved workflow,
not a measured absence guarantee. Flags/uncertainty require user review; quotas can fail
without weakening policy. Binary fetches are narrowed to Wikimedia uploads. Unknown
usage terms, incomplete categories and unparsed HTTP-date retry instructions refuse.
OS DNS resolution precedes bounded socket operations. The PM must verify actual API
contracts before acquisition and qualify generation/review separately. Commands,
settings, recovery and exact evidence live in the script README/task.


## Attempt 2 boundary (2026-10-09)

User decisions 207b/207d resolve the old proposals: exactly CC0/BY/BY-SA,
PDM excluded, Commons primary and Openverse secondary; approved prompt set has
60 entries. Decision 202e supersedes the old FLUX exclusion: R3-E2E uses its
Generations path after R3-FLUX2-GEN merges. Existing Qwen configuration remains a
disabled historical placeholder, with no guessed FLUX keys.

Research was offline. The following links identify primary documents for PM
verification; none was fetched, and no API rate-limit value is claimed verified.

| Relied-on parameter/field | Primary entrypoint | Status |
|---|---|---|
| action=query, format=json, generator=search; gsrsearch, gsrnamespace, gsrlimit | https://www.mediawiki.org/wiki/API:Search | upstream assumption; synthetic request contract |
| prop=imageinfo, iiprop=url/size/sha1/extmetadata; url, descriptionurl, width/height/sha1 | https://www.mediawiki.org/wiki/API:Imageinfo | upstream assumption; strict local refusals |
| prop=categories, cllimit=max; categories; clcontinue | https://www.mediawiki.org/wiki/API:Categories | upstream assumption; truncated batches rejected without aborting concept |
| continue, gsroffset | https://www.mediawiki.org/wiki/API:Continue | upstream assumption; no arbitrary cursor URLs |
| LicenseShortName, LicenseUrl, Artist, Credit, UsageTerms/value | https://www.mediawiki.org/wiki/Extension:CommonsMetadata | upstream assumption; exact reconciliation required |
| Openverse q/page/page_size/mature; results/next; license/license_version/license_url/creator/source/foreign_landing_url/url/title/mature | https://docs.openverse.org/api/reference.html ; https://api.openverse.org/v1/ | upstream assumption; client-side source filter only |
| Server-side Openverse source parameter | Same Openverse reference | unverified, deliberately not sent; F-04 permitted fallback |
| User-Agent contact, pacing/rate limits and Retry-After | https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy ; https://www.mediawiki.org/wiki/API:Etiquette ; Openverse reference above | local configurable policy, upstream rules unverified |

Installed primary sources reused: Pillow 12.3.0 Image.py (Image.frombytes:925),
Pydantic 2.13.5 main.py (model_validate:693), CPython 3.12 json/__init__.py
(dumps:183), plus the a1 source evidence. New hashes use canonical JSON and existing
RGBA8/geometry hashes. ADD statistics use the existing local CP numerical function;
the zero-false-pass upper bound is exactly 1 - 0.05**(1/n), tested at 58/59/60.
No new external SDK or dependency is introduced.

Operational settings, audited paths, observed defects, tests and retained literals
are owned by [Attempt 2 handoff](../../tasks/R3_E2E_COLLECTOR_TASK.md#attempt-2);
usage and current class coverage by the [tooling README](../../scripts/r3_e2e/README.md).
Status: source/synthetic CPU evidence; actual API contracts, licence metadata,
browser rendering, provider quality and GPU/performance remain unqualified.

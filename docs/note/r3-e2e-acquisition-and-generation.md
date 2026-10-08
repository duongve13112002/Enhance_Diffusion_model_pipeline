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

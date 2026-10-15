# R3-CORRECT-HTTP: generate-then-correct through the HTTP service

Purpose: facts behind the HTTP client of the generation-jobs API and the driver's HTTP mode (R-165, R-003, R-175, R-216). Usage: [docs/generation-pipeline.md](../generation-pipeline.md), [scripts/r3_e2e/README.md](../../scripts/r3_e2e/README.md), [task](../../tasks/R3_CORRECT_HTTP_TASK.md). Verification: code inspection and CPU tests with labelled model-backend doubles; no live GPU run.

- Code inspection: `correction-serve` hosts `/v1/correction/jobs*` and `/v1/generation/jobs*` on one listener; generate-then-correct runs inside the server (`InProcessGenerationCorrector`), so a client only needs the generation routes.
- Gap found: the corrected image had no download route (the candidate route serves generation candidates only). Added `GET /v1/generation/jobs/{id}/deliverable`, digest-checked against the job record; with correction off the record has no `deliverable` and the route answers 409.
- Auth: `Authorization: Bearer <key>`; a loopback listener without `inbound_api_key_file` runs as the development actor. The server never echoes the actor id, so the client records none.
- The server's `config_sha256` equals `reviewed_authorizations.runtime_config_sha256(resolved)` (a test proves it), which lets the driver refuse a server started from another profile.
- R3-REQUEST-V2: the client and service-info speak `generation-jobs/2` (a `generation-jobs/1` server is `service_contract_mismatch`); `submit(images=...)` sends the multipart form the route reads, with a fresh boundary that never occurs in a part, and refuses an unlisted declared media type before any request. CPU tests only.
- Unverified: the 8 GB sequence enhancement VLM -> FLUX -> SAM 3 + VLM -> FLUX edit -> VLM verification (each model unloaded before the next loads) has never run end to end.

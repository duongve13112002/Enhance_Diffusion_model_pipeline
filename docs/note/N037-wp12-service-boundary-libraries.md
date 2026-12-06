# N037: WP12 service boundary: llama.cpp, uvicorn TLS and proxy headers, key comparison and OS GPU-lease locks

- **Owner:** R2 WP12-A1 implementer (Claude Code, Claude Opus 5.5, `opus-implementer-high`), under user delegation.
- **Created:** 2026-09-26. **Revised:** 2026-09-26 for the WP12-A1 QA fix round (outbound CA trust, the uvicorn connection guard, encrypted keys, raw key bytes, docs routes and the lease descriptor).
- **Status:** source inspection of the installed or pinned versions named below, plus CPU tests. No live server exposed off loopback, no GPU run and no network call.

## Question and purpose

WP12-A1 makes every project service independently deployable. Every non-loopback hop must use HTTPS and a key that the receiving service checks, and GPU services on one host must coordinate only through a host-local lease. This note records which library behaviours the implementation relies on, in the versions actually installed or pinned, so reviewers can check the claims without repeating the research.

Modules that use these findings:
- `service_boundary.py`, `vlm_gateway.py`, `gpu_lease.py` and `host_service_set.py`;
- the serve paths in `managed_service_server.py`, `embedding_server.py`, `knowledge_server.py`, `correction_production.py` and `cli.py`.

## Sources and evidence

| Topic | Source (version) | Evidence type |
|---|---|---|
| llama.cpp inbound key and TLS | `.cache/research/llama-cpp-src`, tag `b10883` (commit `91f6a6cf`), `tools/server/server-http.cpp` lines 106-123, 175-180 and 206-240 | source inspection |
| uvicorn TLS | installed uvicorn 0.52.4, `uvicorn/config.py` lines 118-135 (`create_ssl_context`, `load_cert_chain`) and 235-238 (`ssl_certfile`, `ssl_version`, `ssl_cert_reqs=CERT_NONE`) | source inspection plus a real loopback TLS test |
| uvicorn proxy headers | uvicorn 0.52.4, `config.py` lines 220-223, 355-359 and 526-527; `middleware/proxy_headers.py` lines 9-35 and 108-126 | source inspection plus ASGI tests |
| Constant-time comparison | Python 3.12 `hmac.compare_digest` documentation | documentation |
| TLS minimum version | Python 3.12 `ssl` documentation: `PROTOCOL_TLS_SERVER` contexts use secure defaults (minimum TLS 1.2 since 3.10) | documentation |
| Windows lock | Python 3.12 `msvcrt.locking` documentation (`LK_NBLCK` raises `OSError` when the bytes are held); Microsoft `LockFileEx` and `UnlockFileEx` remarks on release at process exit | documentation plus a killed-child test |
| Linux lock | Python 3.12 `fcntl.flock` documentation; Linux `flock(2)`: the lock belongs to the open file description and is released when the last descriptor closes, including at process exit | documentation; the Linux run is `not_run` locally and is covered by the CPU CI matrix |

## Findings

**llama.cpp b10883 (`llama-server`):**
- `--api-key` is checked with `std::find` over `std::string` equality (lines 230-232). That comparison is not constant time.
- At trace level, the server logs the last four characters of a single key (lines 175-178).
- A key given as a command-line argument can be seen in process listings.
- TLS exists only when the binary is built with `CPPHTTPLIB_OPENSSL_SUPPORT`. Otherwise a configured certificate makes start-up fail with "built without SSL support" (lines 117-121). The managed runtime pins a prebuilt release binary whose TLS build flag is not declared in the pinned manifest.
- **Decision (PM decision approved, decision 159):** `llama-server` stays on loopback and never receives an API key. The network service is the project `vlm-serve` gateway. The gateway owns the constant-time key check, TLS, bounded admission, byte bounds, deadlines and GPU leases, and forwards only non-streaming `POST /v1/chat/completions`.

**uvicorn 0.52.4 TLS:**
- `ssl_certfile` and `ssl_keyfile` produce an `SSLContext(ssl_version)` with `load_cert_chain`. The default `ssl_version` is `PROTOCOL_TLS_SERVER` and the default `ssl_cert_reqs` is `CERT_NONE`, so client certificates are not requested.
- `service_boundary.load_inbound_security` preflights the same `load_cert_chain` before binding. That turns a bad or mismatched pair into a redacted configuration error rather than a start-up traceback.
- `test_service_tls_serves_https_with_the_key_check_on_loopback` runs the real uvicorn listener on loopback with a throwaway certificate. It shows that HTTPS works, that the key check applies over TLS and that a plaintext request fails.

**uvicorn proxy headers:**
- `proxy_headers` defaults to `True`.
- `forwarded_allow_ips=None` reads the `FORWARDED_ALLOW_IPS` environment variable, which defaults to `127.0.0.1`. That is hidden configuration.
- **Consequence:** every project runner passes `proxy_headers=False`. `tls.mode: proxy` instead wraps the app in `ProxyHeadersMiddleware(trusted_hosts=[...])` with the explicit, validated list.
- The config rejects `*`, hostnames and non-loopback networks.
- A test shows that `X-Forwarded-For` and `X-Forwarded-Proto` are honoured from a listed proxy and ignored from any other client.

**`hmac.compare_digest`:** it compares two `bytes` values in time that does not depend on where they differ; the length may still leak. The middleware compares the whole `Authorization` header value against the expected bytes and accepts exactly one such header.

**GPU-lease locks:**
- **Windows:** `msvcrt.locking(fd, LK_NBLCK, 1)` locks byte 0 at the current position. The code seeks to 0 first. When the byte is held, it raises `OSError` (observed as `EACCES` or `EDEADLOCK`).
- **Linux:** `fcntl.flock(fd, LOCK_EX | LOCK_NB)` raises `BlockingIOError` (`EWOULDBLOCK`) when the lock is held.
- **Scope:** both locks conflict between two opens in one process, and between processes.
- **Release on exit:** the operating system releases both when the process exits or is killed. Microsoft documents that the unlock after termination may be deferred while system resources allow it. The bounded lease wait absorbs that delay, and the crash test waits for the child to be reaped before it asserts.

**QA fix round (2026-09-26), additional library behaviour relied on:**
- **httpx 0.28.1 `verify`:** `_config.py` `create_ssl_context` (line 23) accepts an `ssl.SSLContext` and uses it unchanged. `verify=True` builds `ssl.create_default_context(cafile=certifi.where())` unless `trust_env` is on and `SSL_CERT_FILE` or `SSL_CERT_DIR` is set. Every project client passes `trust_env=False`, so `tls_ca_bundle_file: null` means certifi, never an environment-selected store. The OpenAI 3.13.0 clients receive the same context through their `http_client` (`DefaultHttpxClient` / `DefaultAsyncHttpxClient`).
- **`ssl.create_default_context(cafile=...)`** (Python 3.12): a client context with `CERT_REQUIRED` and `check_hostname=True`. `outbound_tls.client_verify` re-checks both before use. `test_wp12_outbound_tls.py` runs a real loopback TLS handshake for the SAM, editor, embedding and Qwen transports: the issuing CA succeeds; a different CA and the default store fail with `CERTIFICATE_VERIFY_FAILED`.
- **`SSLContext.load_cert_chain(password=callable)`:** an exception raised by the callable propagates out of `load_cert_chain` (probe `.tmp/wp12a1/probe_encrypted_key.py`, Python 3.12 on Windows). The preflight passes a callable that always raises, so an encrypted key fails at once instead of OpenSSL prompting on the terminal.
- **uvicorn 0.52.4 `limit_concurrency`:** `protocols/http/h11_impl.py` lines 224-229 (and `httptools_impl.py` line 267) swap the app for `flow_control.service_unavailable` when the open connections or tasks reach the limit. That response is 503 `text/plain` `Service Unavailable` with `Connection: close` (`flow_control.py` lines 42-54). It runs before the application, so it counts unauthenticated and idle keep-alive connections. The gateway therefore keeps its own 429 for admission and a separate, larger `max_open_connections` guard.
- **Starlette 1.6.0 / FastAPI 0.141.1:** `FastAPI(docs_url=None, redoc_url=None, openapi_url=None)` registers none of the three routes, so they return 404 (tested on every service app).
- **Raw `Authorization` bytes:** the SAM and editor apps now compare the raw header bytes from the ASGI scope with `hmac.compare_digest` instead of decoding them first, so a non-ASCII header is a 401 rather than a decode error.
- **GPU-lease descriptor on error:** `os.open` succeeds before the lock call. An unexpected `OSError` from the lock is now caught around that single call and the descriptor is closed before re-raising; the test counts every descriptor opened and checks that `os.fstat` fails on each.

**QA round 2 (2026-09-26), additional behaviour relied on:**
- **Pillow 12.3.0 `Image.open`:** `PIL/Image.py` `_open_core` (lines 3660-3687) picks the format plugin by each plugin's `accept(prefix)` test on the leading bytes, never by a declared MIME type or file name, and reads only the header. `_decompression_bomb_check` (lines 3564-3582) warns above `MAX_IMAGE_PIXELS` (89,478,485) and raises above twice that. `image_headers.read_encoded_image_header` turns the warning into an error and applies its own smaller bound, so the gateway's magic-byte check decodes no pixels.
- **Windows junctions and `Path.resolve`:** `_winapi.CreateJunction` needs no privilege, and `Path.resolve()` (Python 3.12.10) follows a junction to its target. `resolve_ca_bundle` therefore re-checks the resolved path against `<root>/.secrets`, compared case-insensitively. A file symlink needs a privilege on Windows; the test uses one only when the host allows it.
- **WP10 sampler bounds:** `vlm_runtime.VlmRequestParameters` and `config.VisionStageOverrides` hold the ranges; `MAX_SEED` is 2,147,483,647 (inside uint32, below llama.cpp's 0xFFFFFFFF random-seed sentinel). The gateway mirrors the float ranges instead of editing the hash-bound `vlm_runtime.py`; a unit test pins them to the `VisionStageOverrides` field metadata.

### Mapped and scoped IP literals (audfix1 follow-up)

CPython 3.12.10 exposes IPv6 mappings and zones through `IPv6Address.ipv4_mapped` and
`IPv6Address.scope_id` in `Lib/ipaddress.py`. The outbound TLS settings validator explicitly
refuses both forms. OCR VLM validates canonical URL spelling first, then applies the TLS check
before its service-key check. Knowledge embedding applies the TLS check before remote
approval. The Test UI accepts unscoped, unmapped loopback IP literals for `bind_host`.
These are configuration-schema checks exercised by
[the TLS and UI regressions](../../tests/unit/test_audfix1_contracts.py),
[the OCR rendering tests](../../tests/unit/test_ip_host_canonical.py) and
[the knowledge embedding cases](../../tests/unit/test_knowledge_embedding_loopback.py).

## Decision impact and tradeoffs

**PM decisions approved, decision 159:**
- the VLM gateway replaces direct `llama-server` exposure;
- proxy mode is loopback-only;
- health routes are public (`/health`, and `/health/live` for correction);
- the minimum key length is 32 characters;
- (QA round) a loopback HTTPS endpoint must name a CA bundle, a CA bundle may not live under `.secrets/`, and `null` means certifi;
- (QA round) the gateway keeps 429 for admission and adds a separate `max_open_connections` guard whose 503 is uvicorn's, rather than trying to make uvicorn return 429.
- (QA round 2) the guard can be exhausted before authentication; this is accepted, and a remote bind must sit behind a proxy or network ACL;
- (QA round 2) request-shape caps (`max_images_per_request`, `max_image_pixels`, `max_json_schema_bytes`, `max_json_schema_depth`) are configurable `vision.service` fields.

**Alternatives rejected:**
- Relying on llama.cpp `--api-key`: not constant time, and it partly logs the key.
- Enabling uvicorn `proxy_headers` with `forwarded_allow_ips`: the environment fallback is hidden configuration.
- Advisory `.pid` files for GPU leases: a crash would strand the GPU.

`implementation-notes.md` records the WP12-A1 decisions in its WP12-A1 entry.

## Validation still required

- A Linux run of the lease tests (CPU CI matrix).
- A live TLS deployment with a CA-issued certificate on a real host.
- A two-host live check of the HTTPS and key path (WP12-B or WP12-C).
- Measuring how long Windows takes to release a lock after a crash on a loaded host.

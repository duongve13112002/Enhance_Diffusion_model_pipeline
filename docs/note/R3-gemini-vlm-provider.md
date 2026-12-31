# Gemini as a VLM provider of the registry (R3-VLMN-R3)

Task: [R3_VLMN_R3_TASK.md](../../tasks/archive/closed-20261231/R3_VLMN_R3_TASK.md). Requirements R-261, R-265; decisions 130, 365, 450, 454, 456, 457, 458, 475. Status: built and tested with labelled doubles; no live call, no key read, no GPU. Not merged before run 439.

## What it is

`gemini` is the third provider of the VLM provider registry (`local`, `claude`, `gemini`). The adapter ([`gemini_vlm_provider.py`](../../src/image_correction/gemini_vlm_provider.py)) sends the provider-neutral request to the Gemini Developer API through `google-genai` 2.23.0 and returns a `ProviderReply`. Route A (the concept pick) is its first and only consumer. It is a labelled, budgeted cloud arm: off in every committed profile, never Qwen 2B evidence, and it never attests a verdict.

| Question | Answer |
|---|---|
| Where it is configured | The top-level `gemini_vlm` block ([keys](../../configs/README.md#gemini-vlm-provider-keys-r3-vlmn-r3)); route A selects it with `concept_selection.provider_id: gemini`. Every value is a profile value, a missing one is refused, a cap is an integer or an explicit `null`. |
| What bounds the spend | One durable ledger of its own (`gemini_vlm_ledger.py`): per job, per day, per key and day, per stage, an API-error stop, the window ceiling over a pre-registered job manifest (pinned by sha256), and a monthly USD guard from the profile's price row (the worst case is reserved before the call). Neither the Claude nor the older Gemini ledger is touched. |
| What the request carries | Text; images only behind the required `send_images` flag, fitted through `image_transfer` (decision 458). The key is read per call, handed to the SDK and never logged or stored. The whole inline request (system instruction, text, schema, base64 images) is checked against the documented inline limit before the key, a row or the network: "Inline image data limits your total request size (text prompts, system instructions, and inline bytes) to 20MB" ([image understanding](https://ai.google.dev/gemini-api/docs/image-understanding)); refused as `vlm_gemini_request_too_large` (protocol-bound constant `GEMINI_INLINE_REQUEST_BYTE_LIMIT` = 20,000,000 bytes, shared with the diagnostic arm; Google writes "20MB" without saying MB or MiB, so the stricter decimal reading fails closed, decision 479; boundary tests at 20,000,000 sent and 20,000,001 refused). |
| Order of effects | Admission, request checks (shape, images, schema, inline size), key, client, reservation, dispatch mark, network (`test_the_order_of_side_effects_is_checks_then_key_then_client_then_row_then_network`). The key and the client come before the reservation on purpose: an unusable key file or an SDK that cannot build is a setup refusal that leaves no row (pre-mortem row 8); a cancelled row costs nothing but would still be written for every such failure. |
| Key file | Its own file, a direct child of `.secrets/`. The text comparison of the profile validator is repeated on real paths and file identity when the profile is resolved against the project root (`config.refuse_aliased_key_files`: resolved real path, then `os.path.samefile`; `stat` only, no read), so a symlink or hard link to another role's key is refused. |
| Identity | A reply is the configured model only if `model_version` equals the profile model byte for byte (`identity_verified`); otherwise the keyword ends `model_unverified` and no pick is made. What the hosted alias really echoes is **unknown until a live check** (a separate per-run go of the user). |
| Failure codes | Closed `vlm_gemini_*` reasons inside the adapter; the stage records the neutral `provider_error` / `provider_timeout`, never a `claude_*` code (those stay for provider `claude`). A 5xx, a network error or a timeout after the dispatch settles the row `ambiguous` (it counts as spent). A job id reused under another registered job is refused with `job_not_admitted`. |
| One task | `admission_refusal` stores the job binding in a context variable and `complete` reads it, so both must run in one task; a `complete` in another context, or after a refused admission, raises `job_not_admitted` and reads no key (tests: `test_gemini_route_a_stage.py`). |

## Later stages (decision 555 part 1A)

Three more stages use this provider and ledger: `count` (edit jobs only), `prompt_enhancement` and `reference_judge` (modes generate and edit). None attests alone; see [R3-vlm-gaps-1a](R3-vlm-gaps-1a.md).

## Records

A route-A record names its provider; the writer emits the lowest version that can name it, so `claude` and `local` records (run 439 evidence) are byte-identical to before.

| Version | Provider ids it may name |
|---|---|
| 1, 2 | the retired `claude-api`, `vlm-role` |
| 3 | `claude`, `local` |
| 4 | `claude`, `local`, `gemini` (a version-3 record never claims `gemini`) |

A Gemini record: `evidence_class` `experimental_gemini_route_a`, `route` `gemini_cloud`, `qwen_2b_evidence` false, `arm_role` `concept_select` (the stage), `arm_id` and `window_decision` of the `gemini_vlm` window, `vlm_stage` absent. The preflight gate (`scripts/r3_e2e/preflight_check.py`) proves such a record against the Gemini window of the profile (arm id, decision and window key), never against a Claude arm. `vlm_arm.py` adds a `concept_select` row to the role table for a Gemini route A and leaves the two merged-call arm labels alone (open for the PM: a distinct arm label would touch every report reader).

## The pinned client (security bug class, decision 130)

`google-genai` 2.23.0 builds a client without `base_url` from `GOOGLE_GEMINI_BASE_URL`, and the request carries the API key: an environment variable could send the key and the prompt to any host (a test shows the unpinned SDK doing it). Every `genai.Client` of the project now comes from [`gemini_client_pin.py`](../../src/image_correction/gemini_client_pin.py): `vertexai=False`, the Google origin written out, redirects off on every transport, the proxy and CA environment under the caller's required `trust_env` (below), and a foreign host, a true `follow_redirects`, a `trust_env` that disagrees with the request, a caller-chosen proxy, mount or transport, or a caller-supplied HTTP client refused. Sites: this provider, the editor, the planner, the generator, the reference smoke, the planner and multimodal probes, `gemini_smoke` (two entry points) and the VLM diagnostic. `test_gemini_client_pin.py` checks the helper against the real SDK under a hostile environment, one check per site, and an AST ratchet over `src/`, `scripts/` and `tools/` that fails on any other way to reach the SDK client class (attribute, `from ... import Client as X`, alias assignments `C = genai.Client` / `G = genai`, `getattr`, `vars(genai)["Client"]`, `importlib.import_module("google.genai")`).

**Every transport (SDK source `_api_client.py`, 2.23.0; reviewed P2).** The sync path is always httpx. The async path is aiohttp when `aiohttp` is importable and `async_client_args` names no `transport` (`_use_aiohttp`, line 1281), else httpx. aiohttp drops `follow_redirects` (`_ensure_aiohttp_ssl_ctx` keeps only `ClientSession._request` keywords, so aiohttp's default `allow_redirects=True` applies) and the SDK builds its session with `trust_env=True` (line 1059), which no option reaches. The pin therefore supplies the async client itself (`httpx_async_client`: an `httpx.AsyncClient` with `follow_redirects=False` and the requested `trust_env`), which makes `_use_aiohttp` false whether or not aiohttp is installed, writes `allow_redirects=False` as a second layer, and inspects the built client (httpx on both paths, redirects off, `trust_env` equal to the request); a client that cannot be proven pinned is refused. No explicit httpx `transport` is used: httpx computes `allow_env_proxies = trust_env and transport is None`, so a transport would silently switch the proxy variables off for `trust_env: true`. Tested with a fake `aiohttp` module (not installed here): the unpinned client does switch, the pinned one does not.

**Proxy and CA environment: `gemini_vlm.transport.trust_env` (user decision 479).** The value is a required profile field (bool, no source default, decision 457); the example overlay sets `false` (no other committed profile carries a `gemini_vlm` block). `pinned_gemini_client(api_key=..., trust_env=...)` has no default for it, and `official_gemini_client` passes the profile value on every call.

- `false`: `HTTP(S)_PROXY`, `ALL_PROXY`, `SSL_CERT_FILE` and `SSL_CERT_DIR` are ignored; the certifi CA bundle is pinned (the SDK reads `SSL_CERT_FILE` itself when no `verify` is given, so the pin supplies the certifi context, and also the `ssl` spelling the SDK uses for its websocket path).
- `true`: httpx and the SDK read the standard variables as usual. The certifi pin is **not** applied; the CA variables apply as written below.

### How to use a proxy

1. Set `gemini_vlm.transport.trust_env: true` in the profile (the example overlay shows the key). Nothing else in the profile changes.
2. Export the standard variables for the process that runs the pipeline: `HTTPS_PROXY` (also `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`) for the proxy, and `SSL_CERT_FILE` (a PEM bundle) or `SSL_CERT_DIR` when the proxy re-signs TLS with a private CA. A named `SSL_CERT_FILE` that is missing or unreadable fails the client build (fail closed), it does not fall back.
3. Still enforced: the Developer API origin `https://generativelanguage.googleapis.com/` is written into the client (`GOOGLE_GEMINI_BASE_URL` and the Vertex variables are ignored), redirects are refused on every transport, a caller cannot name a proxy or mount in code, and the key goes only to that origin (through the proxy tunnel when one is set).
4. Risk: a proxy sees the destination and, with a private CA that it signs for, the whole request (prompt, images and API key header). Use only a proxy and a CA bundle you control or trust. `false` is the setting for a direct connection.

The other Gemini sites carry the same required `trust_env` in the profile block they read (PM follow-up, same decision): `editor.gemini.trust_env` (editor, `gemini_smoke`, `gemini_reference_smoke`), `requirement_planner.gemini_fallback.trust_env` (Flash-Lite planner, both protocol probes), `vlm_diagnostic.trust_env` (diagnostic arm) and `trust_env` in a `kind: gemini` generator entry (generator). Each is a `StrictBool` with no source default, `false` in every committed profile and in the generator overlay; a missing or non-bool value is refused at load. The site writes it into `client_args` and `async_client_args` of its `HttpOptions`; `pinned_gemini_client_from_options` reads both back and refuses a missing, non-bool or disagreeing declaration (the old `pinned_gemini_client_from_environment`, which hard-wired `true`, is removed). The blocks are independent: setting one to `true` leaves the others on `false`. No block is evidence-bound in a way that `false` would invalidate a qualified route: the four R1 Gemini evaluation profiles are digest-bound and go stale for any added key whatever its value (see the moved digests in the task file).

Because the helper is imported by the Gemini editor and smokes, their hashed implementation scopes moved (the branch merges after run 439): `flux2_private_http`, `images_edit_served_evidence` (served and capacity-one), `qwen21_qualification`, `gemini_reference_smoke`, `gemini_smoke` (`_implementation_sha256`) and `scripts/wp9_gemini_diagnostic.IMPLEMENTATION_SOURCES` now include `gemini_client_pin.py`; evidence bound to those scopes before this change is stale.

## Known limits

- `scripts/r3_e2e/pcr2_measure.py` (the run-439 harness) handles `claude` and `local` only and fails closed for `gemini`.
- No live call was made: the real `model_version`, the hosted price table and the behaviour under real 4xx/5xx replies are unverified (doubles only).
- The record schema is verified by tests, not by a real job.

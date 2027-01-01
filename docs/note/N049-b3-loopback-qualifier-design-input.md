# N049: B3 loopback credential qualifier design input

## Question and use

How should a TLS/key-aware Images Edit qualifier bind test-only credentials and evidence when the editor and correction consumer use separate temporary credential roots? The original finding and Attempt 1 below are historical; Attempt 2 closes the independently reviewed gaps.

## Inspected evidence

- Source inspection in the B3 author and independent QA worktrees on 2026-10-01: `loopback_test_security_identity` records the absolute `service_credential_root` (`src/image_correction/config.py`); `validate_served_report` compares that identity with the consumer's resolved context (`src/image_correction/images_edit_served_evidence.py`).
- The B3 deployment guidance gives each standalone profile its own run ID (`docs/deployment.md`, section 10). The current anonymous Images Edit qualifier refuses test mode at plan selection and runner entry (`src/image_correction/images_edit_qualification.py`).
- Opus independent CPU/source review reported the cross-root conflict as F5 in `.tmp/review/OPUS_QA_REPORT_A1.md` in its QA worktree. No GPU or keyed qualifier run supports a resolution yet.

## Finding and design input

An editor-side served report containing its own absolute temporary root cannot equal a correction-side consumer identity when the services use different run IDs or hosts. The absolute path also binds evidence to one machine layout. The later qualifier must define separate producer and consumer identity fields, their trust and comparison rules, and a versioned TLS/key-aware report before test-mode evidence can be accepted. Preserve the current fail-closed refusal until that design is reviewed and implemented. Do not rewrite historical reports or rebind their hashes to make them match.

## Status and validation needed

At the original finding: source inspection and independent QA only. At that point a separately reviewed qualifier, CPU contract tests, live endpoint qualification and fresh evidence were `not_run`. Current candidate checks are reported below and in the task record; independent qualifier review and GPU qualification remain `not_run`.

## 2026-10-01 scoped implementation (Attempt 1)

The reviewed brief authorizes a TLS/key-aware qualifier; see
[R2_B3_TLS_QUALIFIER_TASK.md](../../tasks/archive/closed-20261231/R2_B3_TLS_QUALIFIER_TASK.md).
The candidate keeps the existing configuration identity for other evidence, while served
reports alone use images_edit_loopback_security_v1 with separate producer/consumer records.
The record binds mode, service ID, normalized loopback HTTPS endpoint, sorted DER CA
certificate fingerprints and service-token fingerprint. Producer and consumer keys load
independently through the scoped credential loader. The consumer compares both records
using its own key/CA; run IDs and security filenames are not authority.

The two test-only schemas are images_edit_served_qualification_v7_loopback_tls_v1 and
images_edit_capacity_one_qualification_v4_loopback_tls_v1. Normal v6/v3 schemas, hash
algorithms, anonymous transport and historical bytes are preserved. Source changes still
stale implementation-bound old evidence, so this does not grandfather obsolete reports.
Only test-mode security filenames are omitted from settings equality; every other
binding/listener field and source/runtime/report digest retains the existing checks.

Verification uses generated dummy CA, certificate and service keys under worktree .tmp,
real verified HTTPS with backend/process/GPU doubles, per-role identity failures and
copied-source mutation controls. Exact final results are in the task completion report.
Attempt 1 independent Sol and Opus reviews returned NOT READY. Live GPU qualification
and release acceptance remain not_run.
The separate P3-A2-3 question is unchanged and out of scope. No upstream/network research
or real credential inspection was needed. Local installed openai 3.13.0/httpx 0.28.1 and
stdlib TLS API usage were inspected through existing clients and exercised by CPU tests.

## 2026-10-01 Attempt 2 remediation

PM decision (agent-reviewed, conservative choice): wire B3 consumer validation rather
than narrow the correction-consumer claims. B3 correction composition now preflights
every declared Images Edit route, even external and diagnostic-only capacity-one routes.
The existing capacity-one candidate-policy restriction remains. Each requires the
evidence-bound sibling v7/v4 TLS report. Its listener is strictly decoded before using
its authorized service ID, settings or budgets; the consumer's route, URL, CA and key
are independently configured and compared against both identity roles. The consumer
never loads the producer's private files. Missing and normal-mode reports fail closed.

Both producer and qualifier-consumer CA fields come from the binding's outbound trust
bundle. They are not independently extracted from the served chain. Chain/key preflight
and the verified live handshake establish the relationship; chain parsing cannot infer
the full selected trust policy. Bundles are refused when the count of PEM certificates
differs from OpenSSL's loaded CA count, including self-signed CA:FALSE additions.
DER identity remains independent of PEM order and wrapping. Key grammar is protocol-bound.
Unsalted key digests are confined to high-entropy generated B3 dummy credentials; reuse
outside B3 needs separate HMAC/domain-label review.

Unknown endpoint SDK error codes map to fixed `unrecognized_error_code` before storage
or interpolation. Tracked tests inspect single/concurrent exceptions, DEBUG log records
and actual failure artifacts for reflected dummy tokens. Failures use the TLS schema.
SDK wrong-CA, plan-transport, service-info HTTPS and configured IPv6 port probes are
tracked regressions. Exact validation, reviewer probes and mutant outcomes are in the
task completion report. PM's canonical full suite after integration is the acceptance
gate; the confirmed missing worktree environment/processor prerequisites are not repaired.

## 2026-10-01 Attempt 3 remediation (logging part superseded by Attempt 4 below)

Inspection of the pinned `openai` 3.13.0 client showed that it reads `x-request-id` from the
response and logs it at DEBUG (`openai._base_client`), and that its `httpx2` transport (via
`httpcore2`) traces response headers at DEBUG. A verified loopback endpoint can therefore
reflect the received token into a header and have it kept in a log record, even though
SDK error codes and bodies were already redacted. The qualifier now keeps the token out of
every record with independent layers: a response hook that replaces a reflected value in
SDK response headers, a reference-counted record-factory redaction of the rendered message,
exception and stack text, SDK and transport loggers held at WARNING for the dynamic extent
of a request (an encoded copy that a substring match cannot recognize is not logged), and
recursive redaction of parsed service-info. Batch `outcome` values pass a fixed allowlist.
Tracked tests use a reflecting TLS endpoint at DEBUG for single and concurrent requests and
disable each layer in turn to prove the other suffices.

Capability evidence now names its test mode. The B3 qualifier writes
`loopback_test_security_schema` into the evidence it publishes (normal evidence omits the
key and keeps its bytes). A normal external correction profile has no managed listener, so
it never loaded the sibling report and previously accepted unchanged B3 evidence; both
consumers now decide from the digest-bound evidence, refusing the other mode in both
directions. CA identity compares unique DER sets (a repeated valid CA is the same trust)
and still refuses omitted anchors, added certificates and malformed PEM. The recorded
producer listener of the B3 external consumer is self-referential, so a tampered, rehashed
listener budget is caught by the evidence-versus-listener budget check, and a strictly valid
external recorded listener is refused by the `managed_local` check; each has a rehashed-tamper
composition test that also pins the refusal message. Without that check an external listener
would still be refused later (budget mismatch or the listener comparison), so it is a pinned
defense-in-depth layer, not the only guard.

## 2026-10-01 Attempt 4 remediation: sanitise at the data boundary

GPT-6.1 Sol rejected the Attempt 3 logging guard. Its probes showed that policing library
logging with process-global state cannot be sound: a factory replaced during an active scope,
a child logger created late at DEBUG and structured `extra` fields all bypassed it; a 302
`Location` and a percent-encoded copy of the key in the body escaped through exceptions and
persisted service-info fields (a substring match does not recognise an encoded copy); and the
process-wide WARNING hold dropped unrelated threads' INFO records and overwrote concurrent
operator level changes. Attempt 4 removes every piece of that state (record factory, logger
levels, SDK response hook, placeholder, service-info substring redaction) and keeps the key out
of what the libraries log and raise by never giving them the endpoint's text.

Boundary transport. Both clients (the pinned `openai` 3.13.0 SDK client over `httpx2` 2.12.0,
and the service-info client over `httpx` 0.28.1) sit on one `BaseTransport` subclass that wraps
the verifying HTTP transport (a client built over an explicit transport ignores its own
`verify`, so the TLS context lives on the inner transport). It forwards only
`content-type`, `content-length` and `content-encoding` (strict grammar), keeps `x-request-id`
only as a plain identifier that carries no spelling of the key (else
`unrecognized-request-id`), drops the reason phrase, turns a 3xx, a malformed head and any
non-2xx service-info status into fixed `TransportError` refusals raised outside any `except`
block (no cause or context), and presents SDK error statuses as a fixed JSON body whose only
variable part is a code from the qualifier's own allowlist.

Typed projection. `project_service_info` rebuilds the document from the exact key sets and
value kinds the service's own dataclasses and snapshots produce (a test compares the
specifications with the real objects, so drift fails). It validates `capabilities` through
`EditorCapabilities`, rebuilds `images_edit` from `ImagesEditEndpointConfig.advertisement`
and requires equality, types and then drops free-text fields (`ownership`, `exit_reason`,
`resource_envelope`), keeps the batch `outcome` allowlist, and refuses a document that carries
the key as a literal, reversed, percent-encoded, hex or base64 copy (three alignments, also for
`Bearer <key>`). `served_report_views` re-types the report fields from the projections, and the
report and failure record are scanned before they are written. Refusals are fixed messages that
name only the field.

Residual limit, verified experimentally: `httpcore2` DEBUG traces log the raw response head
below any transport wrapper. The project does not configure logging and cannot control that
logger, so a keyed run refuses to send, and the runner refuses to start, while a
`httpcore`/`httpcore2` logger would emit DEBUG (a read-only check; reversible by the PM if a
different handling is preferred). Behaviour changes: a non-2xx service-info now raises
`httpx.TransportError` with a fixed message (it was `httpx.HTTPStatusError`), and reports no
longer carry the raw lifecycle `ownership`, `resource_envelope`, `exit_reason` or worker
`ownership` text. Hash formulas and the v6/v3 and v7/v4 schemas are unchanged (25 definitions
compared identical); existing implementation-bound evidence remains stale and was not rebound.

## 2026-10-01 Attempt 5 remediation: own the keyed wire and the whole body

GPT-6.1 Sol rejected Attempt 4 with two P1 findings. (1) The boundary caught protocol errors
only while the inner transport returned the response head. An error body was read later and a
success stream was passed through unchanged, so a legal head followed by an illegal chunk-size
line raised an `h11` error that quotes the endpoint's bytes (`h11/_readers.py` formats an
illegal chunk header with its byte repr); the reflected key reached `__cause__`/`__context__`,
`args` and `repr` on both clients and both status classes. (2) The read-only DEBUG refusal had a
check/use race: `httpcore`/`httpcore2` decide whether to trace when each `Trace` starts
(`self.debug = self.logger.isEnabledFor(logging.DEBUG)` in `httpcore2/_trace.py`, inspected in
the installed 2.12.0) and log the raw `receive_response_headers` return value, so an operator
thread that enables DEBUG after the check still records the raw head.

Design chosen (Attempt 5, Claude Opus 5.5):

- **Body boundary.** `_boundary_transport` now reads the whole body inside `handle_request`
  through `_drain`, which never raises: any iteration or close failure is reduced by
  `_transport_refusal` to its category (connect timeout, read timeout, connect error, other)
  with module text only, and the caller raises that fresh exception after the handler has
  finished, so it has no cause or context and no frame of the raised traceback holds the body.
  Head-stage errors of any type are reduced the same way. A success body must fit its bound
  (the binding's `max_response_bytes` for the SDK, `MAX_SERVICE_INFO_BYTES` for service-info),
  be strict UTF-8 without NUL (so `json.loads` cannot decode it as UTF-16/32 text that the scan
  did not see) and carry no spelling of the key; it is then handed to the client as a byte
  stream. Both clients ask for `Accept-Encoding: identity` and the head allowlist accepts only
  `identity`, so no decoder runs above the boundary.
- **Wire ownership for keyed requests.** `_owned_https_transport` speaks HTTP/1.1 over
  `socket` and `ssl` with the pure `h11` 0.16.0 parser (no `logging` import in the installed
  package; inspected). It requires a `CERT_REQUIRED`, hostname-checking `SSLContext`
  (`client_verify`), opens one verified connection per request, uses no proxy or pool, and maps
  every socket, TLS (`SSLCertVerificationError` to a fixed `CERTIFICATE_VERIFY_FAILED` text) and
  parser failure to a fixed exception raised outside its handler. Keyed requests therefore never
  reach a pool library, so no logging configuration at any moment of the run can record a keyed
  head. Keyless normal-mode clients keep `httpx`/`httpx2` with their pools.
- **Rejected alternatives.** Re-checking logging at every request boundary has the same race
  (Sol). Holding logger levels or filtering records repeats the rejected Attempt 3 process-wide
  state. A child process per keyed operation would own logging but adds process lifecycle and
  IPC for no benefit over a non-logging wire. The `trace` request extension of `httpcore` only
  adds a callback; it cannot stop the DEBUG trace.
- **DEBUG refusal kept.** The PM provisionally kept the Attempt 4 start-of-run and per-request
  refusal (pending user review). It is now a conservative operator policy; confidentiality does
  not depend on it, and its message says so.

Library evidence used: `openai` 3.13.0, `httpx` 0.28.1, `httpx2` 2.12.0, `httpcore2` 2.12.0,
`h11` 0.16.0 (installed in the canonical `.venv`, source inspected, no network lookup).
`httpx.Response(content=...)` pre-reads its body, which breaks `iter_raw`; the boundary
therefore returns `stream=ByteStream(body)` with the body's own `content-length`.

Tracked regressions (`tests/unit/test_b3_wire_ownership.py`) use a test-owned raw TLS listener
on `127.0.0.1` with the generated B3 CA: nine hostile bodies or heads on both clients and both
status classes, oversized and stalled bodies, the owned transport on its own, the operator race
on both clients and pool loggers, DEBUG for the whole keyed operation with a positive control
that the same sink captures a raw head from a pool library, and a runner-level body error that
quotes the key. Hash formulas and the v6/v3 and v7/v4 schemas are unchanged.

## 2026-10-02 Attempt 6 remediation: scan decoded values, one deadline, owned closure (accepted)

GPT-6.1 Sol rejected Attempt 5 with three reproduced findings, and a fresh Opus 5.5 review added
three P3s. All six were fixed in one attempt (Claude Opus 5.5, tier 3, attempt 2 of 4).
- **Decoded scan (P1).** The byte scan missed a JSON-escaped key (`\uXXXX`, `\/`, escaped
  object keys). A keyed success body must now be one JSON document. It is parsed with the same
  stdlib `json` the SDK clients use, and every decoded key and string value (duplicates
  included) is scanned. Where the two decoders differ (BOM, invalid UTF-8, oversized integers)
  the boundary refuses.
- **Charset (P3).** A 2xx `Content-Type` may name no charset or `utf-8` only. Otherwise the SDK
  could decode the key back with `utf-7` or `unicode_escape` after the UTF-8 scan.
- **Total deadline (P2).** The per-phase socket timeouts let a slow drip outlive the operation.
  - One monotonic deadline now bounds every connect attempt, the TLS handshake, each write
    (an owned partial-write loop, because `SSLSocket.sendall` restarts its timeout), the head,
    buffered events and every body read.
  - The edit route takes its deadline from the binding's `request_timeout_seconds`. The
    service-info read takes it from its `timeout_seconds`, which the runner sets to the teardown
    budget.
  - At most 8 interim (1xx) responses are accepted.
  - Name lookup is unbounded, which is acceptable because B3 endpoints are loopback IP literals.
- **Closure (P2).** The transport, response stream, `_drain` and boundary close their socket or
  stream in `finally`, so cancellation and `KeyboardInterrupt` still close the socket. Tracked
  close assertions cover the success, head-error, body-error, oversize and cancellation paths
  (`tests/unit/test_b3_wire_lifecycle.py`). A keyed `[::1]` test is included.
- **Rejected:** `Connection: close`. It makes uvicorn reset the connection after an early 401
  or 429 while the upload is unread, so the capacity-one test would see a send failure.

Reviews: the fresh GPT-6.1 Sol and Opus 5.5 delta reviews are both READY, with no P0-P3.
- Sol ran nine files once, including the keyless, capacity-one and loopback suites: 750
  passed, 1 skipped.
- Opus ran 21 probes; its 3 mutants were all killed.
- Residual notes, all non-blocking:
  - the content-type regex is not ASCII-only;
  - the decoded scan of a hostile body near the 24 MiB limit can take seconds after the
    deadline;
  - a cancellation window a few bytecodes wide leaves one stream to garbage collection
    (reasoned only).

# N048: B3 loopback-test credential boundary

Status: source-inspected design, 2026-09-28. User selected an explicit loopback-only test mode with independent security QA. No new service, TLS, GPU or cloud evidence is claimed. Used by `tasks/archive/closed-20261231/R2_B3_LOOPBACK_SECURITY_TASK.md`; the broader inventory is `tasks/archive/closed-20261231/R2_B3_WP8_PREREQUISITES.md`.

## Evidence and decision

`config.py`'s direct-child validators, `_resolve_direct_secret`, `SecretLoader._validate_path` and `service_boundary.load_inbound_security` currently bind service keys/certificate/private-key files to canonical `.secrets`. Decision 96 instead requires B3-owned dummy material under project `.tmp`. Existing TLS unit tests achieve that by using a test-owned project root, but that alone is not a model-backed B3 setup.

Moving all services to a new project root with hard-linked weights would preserve the loader policy but alter resolved managed paths. For example, `flux2_private_http.configuration_sha256` includes absolute cache/temp/output roots, so copying a report cannot make it valid for the new configuration. The user selected explicit test mode rather than paying this extra staging/qualification cost. Do not infer that every Qwen report hashes exactly the same fields; each validator remains authoritative.

## Approved implementation boundary

The PM task keeps ordinary logical `.secrets/<filename>` references and strict loading. An explicit standalone-only `loopback_test_security` block selects a bounded credential project root below canonical `.tmp`, where generated dummy files live in its own direct `.secrets` directory. Model/cache/output roots do not move. Normal mode remains unchanged and never silently opts in.

The enabled mode must reject non-loopback listeners/destinations, cloud/provider credentials, acquisition and unsafe path mappings before reads or composition. Cross-service hops retain TLS, explicit CA and key checks; owned local llama.cpp transport remains a distinct internal path. All inbound/outbound consumers must share the validated context, with no global mutable state or fallback to real credentials. Exact constraints, configuration inventory and negative tests are in the task brief; an implementation is not accepted merely because that brief exists.

The user separately clarified that project Python may load and use real credentials normally. Agents still must not inspect/display/search/copy/hash their contents or expose them in logs/context/Git. This does not expand paid-call budgets or permit unit tests to access real files. B3's dummy-material mode is a test-path requirement, not a workaround for a supposed ban on using keys.

## Pending evidence

Focused configuration/loader/TLS/isolation/mutation tests, independent security review, integrated full checks and refreshed source closures precede the later B3 live smoke. Test material stays owned and bounded; production credential policy, actual GPU editing and public authentication certification remain separately reported.

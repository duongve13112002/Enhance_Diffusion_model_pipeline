> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-IPV6-CANON: interpreter-independent canonical IP host

## Task brief

- **Task name:** R3-CI-IPV6-CANON (CI run 39677900514, ubuntu-24.04, Python 3.12, shard 3).
- **Responsible role:** implementer (Sonnet 5.5; effort not set explicitly).
- **Current status:** implemented and checked in the worktree `r3-ipv6-canon` (branch `r3-ipv6-canon-20261022`); not committed.
- **Expected output:** `tests/unit/test_config_effect_gates.py::test_the_ocr_vlm_key_exemption_is_for_a_canonical_loopback_literal_only` is green on every 3.12 patch release; canonical IP-host spelling is our own deterministic rule.
- **Constraints:** decisions 336, 265, 159, 130; section 4 (platform- and version-neutral shared logic). No GPU, network or paid call. Requirements: no R-ID change; this is a CI-red fix of the R3-A3 URL gate.

## Step 0 (approved by the PM)

1. **Failure modes:** a hex-only rule that changes a spelling a committed profile already uses; a hand-written compression that disagrees with RFC 5952 on ties or single zero groups; scope ids dropped; a mapped loopback regarded as loopback.
2. **Questions (all answered by the PM):** Q1 canonical form is pure hex (yes). Q2 fix all four `.compressed` sites with one helper (yes). Q3 two sibling mapped-loopback behaviours are report-only (see Residuals).
3. **Plan:** one helper `canonical_ip_host`, four call sites, one new test file; finish line below.

## Research required before code

How `ipaddress.IPv6Address.__str__` / `.compressed` render an IPv4-mapped address in each CPython 3.12 patch release, and whether the loopback judges depend on that string.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| When did `str(IPv6Address)` start rendering mapped addresses dotted? | [CPython 3.12 changelog](https://docs.python.org/3.12/whatsnew/changelog.html), section "Python 3.12.11 final", Library: bpo-43633 (the changelog id of gh-87799) "Improve the textual representation of IPv4-mapped IPv6 addresses (RFC 4291 Sections 2.2, 2.5.5.2)". Backport commit "[3.12] gh-87799 ... (GH-29345) (GH-135081)" of 2025-06-03 on `Lib/ipaddress.py` | summary (changelog page was read up to the 3.12.9 section; the 3.12.11 entry was returned by the fetch tool) | 3.12.11 and later render `::ffff:127.0.0.1`; 3.12.10 and earlier render `::ffff:7f00:1`. The Windows interpreter here is 3.12.10 (`Lib/ipaddress.py` read locally: no `_ipv4_mapped_ipv6_to_str`). | documented (changelog) plus source-verified (local 3.12.10 source, 3.12 branch source via raw GitHub) |
| Does `.compressed` follow `__str__`? | local `Lib/ipaddress.py:395` (`return str(self)`) | raw | yes, so every `.compressed` site changes with the rendering | source-verified |
| Do the loopback judges read the string? | `qwen_client.py:1928-1950` `endpoint_is_loopback` | raw | no: it tests `ipv4_mapped`, `scope_id` and `is_loopback` attributes, so a mapped host is never loopback and needs the service key under every rendering | source-verified |
| Reproduction without the newer interpreter | `tests/unit/test_ip_host_canonical.py::rendering("dotted")` patches `IPv6Address.__str__` to the dotted form (the shape of the 3.12.11 source); mutant M1 (the old `.compressed` code) fails under it | experiment | the CI failure reproduces on 3.12.10 under the patch | experiment |

Not reproduced on a real 3.12.11+ interpreter (none installed; no installs allowed); the patch mirrors the 3.12-branch source quoted above.

## Configuration impact

**None.** The change computes the spelling of an IP literal already supplied through the existing validated `base_url` fields; it adds no model, provider, device, resource, concurrency, inference, timeout or lifecycle setting and no default. The canonical rule is a protocol-bound spelling rule (RFC 5952, RFC 4291). Accepted forms are unchanged for every committed profile: the output equals what 3.12.10 produced, and `configs/` holds no mapped IPv6 literal (grep for `ffff:`, `[::1]`, `[::]` found none).

## Steps

1. `config.py`: added `canonical_ip_host` (hex groups from `int(address)`, longest run of 2 or more zero groups compressed, first run on a tie, `%scope` kept); used at `canonical_service_endpoint` and `validate_knowledge_client_url`.
2. `qwen_client.py:validate_base_url` and `wp8_evaluation._dependency_origin` use the same helper (lazy import in `qwen_client`, the file's existing pattern; `wp8_evaluation` already imports `config`).
3. `tests/unit/test_ip_host_canonical.py` (new): table, both-rendering tests, Hypothesis properties.

## Security check (bug-class sweep: `ipaddress`, `is_loopback`, `ipv4_mapped`, `compressed`)

Mapped loopback never counts as loopback in the key and remote-approval gates: `endpoint_is_loopback` is the single judge for `validate_knowledge_client_url`, `validate_base_url`, `OcrVlmSettings`, `generation_http_client` and `image_generation_client`, and reads attributes, not the string. Sibling `.compressed` uses: `config.py` canonical endpoint (maps to IPv4 first, so mapped never reaches the string), `config.py` URL normaliser, `qwen_client.validate_base_url`, `wp8_evaluation._dependency_origin`: all four now use the helper. `b3_cluster_smoke.py:842`, `config.py:576/603`, `vast_remote.py:748` only parse.

## Residuals (report only; the PM queues a separate task)

| Place | Behaviour | Risk |
|---|---|---|
| `wp8_evaluation.py:753` `_loopback_endpoint` (used at 794, 815, 837) | counts `localhost` and a mapped loopback (`::ffff:127.0.0.1`) as loopback, unlike `endpoint_is_loopback` | Decides which dependencies the WP8 evaluation treats as locally owned and so must be served by an owned listener; it does not skip a key requirement. A mapped or `localhost` spelling is then judged a local dependency, where the project judge calls it remote. Low-impact (evaluation harness, fails toward demanding an owned listener), but a divergent judge. Not rendering-dependent. |
| `knowledge_server.py:150` `DevelopmentLoopbackAuthorizer.authorize` | `ipaddress.ip_address(host).is_loopback` on the connection peer address; for an IPv4-mapped peer, `is_loopback` answers with the IPv4 half | A dual-stack socket reports a local IPv4 client as `::ffff:127.0.0.1`, so accepting it is probably intended; the peer address is set by the kernel, not by a URL spelling. Dependency on the interpreter: very old 3.12 patch releases that did not delegate mapped `is_loopback` would answer False (fail closed). Needs a decision, not a fix here. |
| `vast_host.py:3063` `address_is_loopback` | mapped loopback is loopback | Reads listener addresses from `/proc/net/tcp6` to prove a service is bound to loopback only; correct for that purpose (a mapped loopback listener is reachable only locally). Not a risk. |
| `vast_host.py:2622` `_is_loopback` | exact string set `{127.0.0.1, localhost, ::1}` | Strict, mapped refused. Not a risk. |

## Completion report

- **Work completed:** helper, four sites, new test file (below).
- **Result and evidence:** commands run through `test_slot.py` with `-n 2`, `PYTHONPATH`/`-o pythonpath` = worktree `src`; import origin asserted (`...\r3-ipv6-canon\src\image_correction\__init__.py`).
  - `tests/unit/test_ip_host_canonical.py` + `tests/unit/test_config_effect_gates.py`: 96 passed (the target test is green natively; its dotted twin `..._in_any_rendering[dotted]` is green).
  - Loopback/URL neighbours (`test_auto_reference_config`, `test_h200_profile`, `test_knowledge_embedding_loopback`, `test_loopback_composition_security`, `test_loopback_security_mutations`, `test_loopback_test_security`, `test_qwen_client`, `test_wp8_evaluation`): 744 passed, 4 skipped (3 directory-symlink privilege skips and 1 DOS short-name skip, Windows host limits).
  - `ruff format --check` (4 changed files): `4 files already formatted`. `ruff check`: `All checks passed!`. `mypy` (project config, `files = ["src/image_correction"]`): `Success: no issues found in 386 source files`. A mypy run that names the new test file also reaches older test modules and reports 23 errors in `tests/config_factories.py`, `tests/support/merged_vlm_double.py`, `test_count_qualification.py`, `test_gpu_preflight.py`, `test_preservation_config.py` (none in a changed file; CI does not check `tests/`).
  - Hypothesis: `test_property_normalization_is_idempotent_and_spelling_invariant` (150 examples, both renderings: round-trips to the same address, lowercase, no dot, `validate_knowledge_client_url` idempotent and equal across 4-6 spellings, mapped never loopback) and `test_property_an_ipv4_literal_is_unchanged`; `ci` profile only (`explore` profile `not_run`).
- **Mutants (scratch copy, focused file only):** 7 of 7 killed. M1 knowledge URL site back to `.compressed`; M2 last zero run wins a tie; M3 single zero group compressed; M4 scope suffix dropped; M5 `qwen_client.validate_base_url` back to `.compressed`; M6 `wp8_evaluation._dependency_origin` back to `.compressed`; M7 uppercase hex.
- **Problems, risks:** not run on a real 3.12.11+ interpreter (patch-based reproduction only); Ubuntu CI is the canonical confirmation. Full suite `not_run` in a worktree (rule 111).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| IP-host spelling of `base_url` | existing `base_url` fields (`ocr.vlm`, knowledge client, generation clients); no new field | `validate_knowledge_client_url`, `validate_base_url` (unchanged refusals) | existing example profiles, unchanged | override: mapped spellings normalise to one origin (`test_a_mapped_loopback_spelling_normalizes_to_one_hex_origin`); refusal: dotted mapped URL refused as non-canonical, mapped without key refused (`..._in_any_rendering`) | protocol-bound (RFC 5952 spelling; `0xFFFF` group mask and 8-group width are the IPv6 wire format) |

## Requalification list (PM; nothing edited here)

Changed files: `src/image_correction/config.py`, `qwen_client.py`, `wp8_evaluation.py`; new `tests/unit/test_ip_host_canonical.py`. Occurrences by manifest (count of lines naming the file):

| Manifest | config.py | qwen_client.py | wp8_evaluation.py | new test |
|---|---|---|---|---|
| `MANIFEST.json` (bytes entries) | 2 | 2 | 0 | not listed; needs an entry if tests are listed (e.g. `tests/unit/test_config.py` is) |
| `tasks/R3_A3_A6A_EVIDENCE.json` (source hashes and closures) | 10 | 6 | 0 | 0 |
| `tasks/reports/r3-integration/source-hash-scopes.json` | 14 | 13 | 3 (source list, `source_sha256`, EOL map) | 0 |
| `tasks/reports/R3_A2_DIGEST_V2_SOURCE_HASHES.json` | 1 | 0 | 0 | 0 |
| `tasks/reports/r3-integration/commit-paths.json` | 1 | 0 | 0 | 0 |

`wp8_evaluation.py` is pinned only in `source-hash-scopes.json`; it is absent from `R3_A2_DIGEST_V2_SOURCE_HASHES.json`. The `tasks/reports/*-command.json` and `candidate-files.json`/`overlap-files.json` hits are command and overlap logs, not evidence closures.

## Handoff

- **Current status:** done in the worktree, uncommitted; scratch (`.tmp/r3-ci-ipv6-canon/` mutant copy and basetemps) removed; the small `origin.py` and `run_mutants.py` scripts remain there.
- **What was already done:** everything above.
- **What the next agent must do:** commit, run Ubuntu CI for shard 3, requalify the manifests above, queue the two residuals.
- **What must not be repeated:** the mapped-loopback sweep and the four-site `.compressed` audit.

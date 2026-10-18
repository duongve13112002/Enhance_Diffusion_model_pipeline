# R3-EMBED-LOOPBACK task (decisions 426, 364(3), 265, 315, 424; R-254, R-255, R-258)

Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md). Worktree `.tmp/worktrees/r3-embed-loopback`, branch `r3-embed-loopback-20261018`. Role: implementer. Trivial: no.

## Step 0 (written before any edit)

### Evidence read so far (source-verified)

- Gate: `config.py:5290` `KnowledgeEmbeddingSettings.validate_provider` raises "external embedding requires remote endpoint approval" for every external block, then calls `validate_base_url(url, allow_remote_endpoint=True)` (`:5293`), which defeats its own loopback/HTTPS test.
- Project loopback predicate: `ipaddress.ip_address(parsed.hostname).is_loopback`, inline in `qwen_client.validate_base_url` (`:1948-1956`; loopback needs no flag, non-loopback needs flag + HTTPS) and in `config.validate_knowledge_client_url` (`:7439-7449`). `localhost` is not loopback to either (DNS name, needs flag + HTTPS). No shared helper exists; `_is_remote_base_url` (`qwen_client.py:1973`) is private and has the same semantics.
- Python 3.12.10 in `.venv`: `ipaddress.ip_address("::ffff:127.0.0.1").is_loopback` is `True`. The brief wants IPv4-mapped IPv6 refused, so the existing predicate alone is not fail-closed for this case.
- `service_api_key_file` is already in the required `external` tuple, so the key stays required for a loopback external block (decision 265, "keys stay required").
- Profiles: `dev.yaml:1555`, `linux-h200.yaml:854` and the `r3-gen-8gb*.example.yaml` files use `managed_local`; `external-knowledge.example.yaml:136` and `services/knowledge.example.yaml:65` use `prompt_owner: client` + `forbid`. `dev.yaml:1623` also carries an enabled `knowledge.embedding_service` block, which I have not yet read.

### Unknowns and failure modes

1. IPv4-mapped IPv6 (`::ffff:127.0.0.1`), `0.0.0.0`, zone ids (`fe80::1%lo`), DNS names (`localhost`, `127.0.0.1.nip.io`), userinfo tricks (`http://127.0.0.1@evil:8093/v1`), uppercase or bracketed hosts and port 0: each must keep the flag/HTTPS rule.
2. Several endpoints in one block: flag-free only if every endpoint is loopback.
3. `allow_remote_endpoint: true` with a loopback URL (the window's setting) must keep loading.
4. Loopback with HTTP, and a key: the key is required by the external tuple. A loopback block with `allow_remote_endpoint: false` and a key is the new legal shape.
5. Downstream consumers of the flag: `config.py:10807` (key/credential binding), `:8346`, `:12133`, `wp8_evaluation.py:842`, `knowledge_runtime.py:245-307`, `openai_embeddings.py` (calls `validate_base_url(..., allow_remote_endpoint=True)`; fine). They are not yet read; I will read only the flag-dependent branches.
6. Hash scopes: `rg -l '"config.py"' src` lists `flux2_private_http.py`, `embedding_live_smoke.py`, `gemini_reference_smoke.py`, `gemini_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`. Editing `config.py` changes their `IMPLEMENTATION_FILES` digests, so I will run `tests/unit/test_evidence_hash_scopes.py` and list each bound qualification. I will not rebind any evidence.
7. Moving the `managed_local` knowledge profiles to external changes the `embedding_service` block, the resource and lease validators, and the profile-load tests that pin the current shape. Some of these tests may assert the managed shape.
8. Hooks/CI that read profile files: doc budgets, `configs/README.md` tables, profile-parity tests.

### Questions (ranked)

1. **Which file is "the tracked 8 GB example"?** There are `configs/evaluation/r3-gen-8gb.example.yaml`, `r3-gen-8gb-correction.example.yaml` and `configs/hosts/dev-8gb.example.yaml`. *Proposal:* change both `evaluation/r3-gen-8gb*.example.yaml` files (they carry the `knowledge.embedding` block); leave `hosts/dev-8gb.example.yaml` unless it also carries one. Other `managed_local` knowledge blocks (`r1-*`, `external-sglang*`, `external-vllm*`) are untouched as out of scope.
2. **Embedding service profile:** reuse `configs/services/embedding.example.yaml` (keyless loopback, `default_input_kind: query`) as the "matching" profile, adding no new file, and change only what the new `knowledge.embedding` block needs to match (port 8093, same model and dimensions). *Proposal:* yes, no new file; I will state in the doc which fields must match.
3. **Evidence placeholder:** `capability_evidence_sha256` must be 64 hex chars to load. *Proposal:* the all-zero value `0000…0000` with a comment, and the path `./runs/embedding-probe/UNQUALIFIED/capability.json` (nonexistent). Reading `knowledge-serve` setup against it must fail on the missing evidence file, not on the `managed_local` refusal; the CPU test asserts exactly that. The existing `aaaa…` placeholder in `external-knowledge.example.yaml` is replaced by the same zero value.
4. **Loopback with the flag set to true:** keep accepted (window). *Proposal:* yes, as in Option A.
5. **`dev.yaml` `embedding_service` block (enabled, in-process managed service):** if the profile validator rejects `enabled: true` with an external embedding, I will set it to the disabled shape used in `external-knowledge.example.yaml` and say so in the report. *Proposal:* go.

### Plan

1. Add one shared predicate in `qwen_client.py` next to `validate_base_url`, `endpoint_is_loopback(url) -> bool`. It is the same `ip_address(...).is_loopback` test, but IPv4-mapped IPv6, zone ids and non-IP hosts return False. Make `validate_base_url` use it, so behaviour for existing callers changes only for IPv4-mapped IPv6 (stricter). Confirm that no current profile or test relies on `::ffff:127.0.0.1` being accepted.
2. `config.py:5290-5293`: replace the unconditional flag requirement with `validate_base_url(url, allow_remote_endpoint=self.allow_remote_endpoint)` per endpoint. Non-loopback then needs the flag plus HTTPS (already enforced) and the key stays required. Update the error text and comments.
3. Tests, `tests/unit/test_knowledge_embedding_loopback.py`: an allow/refuse table over host spellings and flag values; multi-endpoint mixed case; key-missing refusal; a Hypothesis property (`ci` profile) that a flag-free load succeeds iff every host is a literal canonical loopback IP; a `knowledge-serve` setup CPU test per profile that gets past the `managed_local` refusal; a parametrized "every changed committed profile loads via `load_runtime_settings`". Then I will fix any existing tests that pin the old behaviour.
4. Profiles: external `openai_embeddings` block (`prompt_owner: server`, `input_kind_header_v1`, `instruction: null`, `endpoints: [http://127.0.0.1:8093/v1]`, `allow_remote_endpoint: false`, key `./.secrets/embedding-service.api-key`, zero-sha placeholder, `transport_retries: 0`) in `dev.yaml`, `linux-h200.yaml` and the 8 GB examples. Also fix `external-knowledge.example.yaml` and `services/knowledge.example.yaml` from `client`+`forbid` to the server owner. The https example keeps its non-loopback URL and `allow_remote_endpoint: true`.
5. Run the hash-scope test and list the affected bound qualifications. Run 3-6 mutants on the changed lines (flip the loopback check, drop the https check, accept mapped IPv6, skip the all-endpoints check, drop the key requirement). Run ruff and mypy once.
6. Docs: `configs/README.md`, `docs/knowledge-platform.md`, `docs/note/R3-window-d7d8-embedding-probe.md` (known-limits and the `external-knowledge` follow-up), `implementation-notes.md`. Then the Configuration audit rows, scratch cleanup and the 5-line report. No commit.

### Finish line (checkable)

- The new test file and the touched existing tests pass under `test_slot -n 2`.
- `load_runtime_settings` loads every changed profile.
- The `knowledge-serve` CPU test passes the `managed_local` gate and stops at the missing evidence.
- `tests/unit/test_evidence_hash_scopes.py` is green, or its failures are listed.
- ruff and mypy are clean, and the mutants are killed or recorded.

### Research required before code

Answered from source above: validator, loopback predicate, profiles and the D8 note. Python 3.12 `ipaddress` mapped-address behaviour is an experiment on the project `.venv` (`True`). Still to read at implementation: the `embedding_service` rules and the flag-dependent branches in item 5 of the unknowns.

### Configuration impact

`knowledge.embedding.allow_remote_endpoint` (schema `KnowledgeEmbeddingSettings`, profile source the changed YAMLs) changes meaning: it is required only for a non-loopback or non-literal host. The other changes are `endpoints[].url`, `service_api_key_file`, `prompt_owner`, `backend_extension_policy`, `instruction` and `capability_evidence_*`, plus the removal of managed-local resources from the changed profiles. No new setting and no source literal is added. The loopback rule itself is a safety-bound invariant (network boundary).

## PM answers (GO) and deviation

PM: both `evaluation/r3-gen-8gb*` files; `hosts/dev-8gb.example.yaml` has no embedding block (untouched); mapped IPv6 stricter accepted; list `qwen_client.py` in hash scopes; no rebinding. Deviation (PM decision pending user review): `services/embedding.example.yaml` is already receiver-checked (inbound key, TLS, bind 0.0.0.0, GPU 3; deploy compose and `hosts/gpu-host.example.yaml` use it), so it is unchanged. Its key-checked loopback pairing is an override set (bind 127.0.0.1, `allow_remote_bind` false, `tls.mode` none, inbound key = the knowledge block's `service_api_key_file`) documented in `configs/README.md` and validated by a test; no keyless pair ships.

## Steps

1. `qwen_client.endpoint_is_loopback` (literal loopback IP; mapped and scoped IPv6 refused) backs `validate_base_url` and `_is_remote_base_url`; port 0 refused. `config.py` external embedding passes the real flag per endpoint (key stays required).
2. Profiles: `dev`, `linux-h200`, `evaluation/r3-gen-8gb(-correction)` get the external server-owned loopback block (`embedding_service.enabled: false`); `external-knowledge.example` and `services/knowledge.example` get server owner, `input_kind_header_v1`, `instruction: null`, zero-sha placeholder under `runs/embedding-probe/UNQUALIFIED/`. The first four plus both examples were loaded once with `load_runtime_settings` by a scratch script (all OK) before the two example edits; the examples were not reloaded after.
3. New `tests/unit/test_knowledge_embedding_loopback.py` (invariant at top, allow/refuse tables, userinfo/port/path classes, pool, Hypothesis properties, profile loads, `knowledge-serve` gate, key-checked loopback pairing). Updated `test_config_r1_edges.py` (refusal text, managed helper), `test_knowledge_server.py`, `test_h200_profile.py` and `tests/support/embedding_service_profile.py` (managed engine source `r1-white-mug-e2e.example.yaml`, block byte-identical to the old dev block; `swap_in_managed_knowledge_embedding`).
4. Docs: `configs/README.md`, `docs/knowledge-platform.md`, D8 note, `implementation-notes.md`.

## Round 2 (edits only, no test runs): fix tests that read the old managed dev block / client-owned example

Pattern: a managed-local test builds its payload with `tests.support.embedding_service_profile.managed_knowledge_dev_payload` (or `swap_in_managed_knowledge_embedding`); a test that needs the old client-owned (`forbid`) external example overrides `prompt_owner`, `backend_extension_policy` and `instruction` itself. No assertion weakened.

Changed in round 2 (static edits, none run): `test_knowledge_runtime.py`, `test_embedding_gemma2_config.py` (shipped example now asserted `server` / `input_kind_header_v1`), `test_knowledge_external_qualification.py` and `test_external_embedding_probe.py` (client-owned override for `probe_v2` evidence), `test_cli.py` (managed refusal test uses `r1-white-mug-e2e.example.yaml`), `test_b3_correction_setup.py` (client-owned override), `test_knowledge_auto_bundle_service.py`, `test_knowledge_auto_bundle_inputs.py`, `test_knowledge_curator_review.py`, `test_knowledge_index.py`, `test_knowledge_text_projection.py` (`_dev_payload` managed), `test_wp12_service_profiles.py` (gpu-lease-below-deadline test uses the managed payload), `test_wp12_service_boundary.py` (`profile_payload` swaps the managed embedding for `configs/dev.yaml`, because the injected never-loaded backend seam is the managed path), `test_r3_precision_a2_followup.py` (the `dev.yaml` precision-topology case takes the managed engine), `test_wp8_evaluation.py` (`dev_payload` keeps the managed embedding: `validate_loopback_dependencies` refuses an external loopback embedding, WP8 has no owned launcher for it). `tests/support/embedding_service_profile.py` carries the helpers. Round-1 files as listed above.
Reviewed, no change needed: `test_embedding_live_smoke.py`, `test_embedding_server.py`, `test_embedding_role_header.py`, `test_b3_best_effort.py`, `test_b3_cluster_smoke.py`, `test_concept_wiring_config.py`, `test_embedding_resources.py`, `test_loopback_test_security.py`, `test_loopback_composition_security.py` (example evidence was unreadable before too), `test_config_effect_gates.py`, `test_gpu_lease.py`, `test_endpoint_settings.py`, `test_config.py`, `test_r3_gen_8gb_profile.py` (the four spliced blocks are byte-identical: md5 f3b478b9378d), `test_wp8_dependencies.py` (reads the fixed `dev_payload`), `test_editor_route_profiles.py`, `test_r3_precision_fix1.py`, `test_knowledge_concept_composition.py` (uses `_composition_payload` from `test_knowledge_auto_bundle_service`, fixed above).
**Needs the PM before the test run:** `tests/unit/test_auto_reference_off_golden.py` pins `runtime_config_sha256` of `configs/dev.yaml` and `configs/linux-h200.yaml`; both profile bytes changed, so those two pins must be recomputed with that test's own procedure (needs a run; not done). The 8 GB examples and the two knowledge examples are not pinned there.
Open source-side items (no code change made): (1) `src/image_correction/b3_cluster_smoke.py` (`client.probe(...)`, about line 1775) writes plain `probe_v2` evidence, which the server-owned `services/knowledge.example.yaml` refuses at compose time; the B3 setup test is worked around with a `forbid`/`client` override. (2) WP8 evaluation cannot run a profile derived from the new `dev.yaml` as is (external loopback embedding refused by `validate_loopback_dependencies`); the WP8 tests keep the managed binding.

## Round 3 (PM go: tests, golden, WP8, mutants, mypy) - progress log

- Run 1 (`test_slot -n 2`; new file + changed files + golden + hash scopes): 19 failed, 1142 passed, 4 skipped. Causes: `test_external_embedding_probe::test_a_managed_local_profile_is_not_probed` still used `configs/dev.yaml` as the managed profile (now `ENGINE_SOURCE_PROFILE`); 16 failures in my new file were test defects (an HTTPS first endpoint needs `tls_ca_bundle_file`, a pool needs `dispatch.readings: service_signals`, and settings strip surrounding whitespace so `...\n`/`... ` load clean: now a separate strip test); 2 golden digests.
- Golden pins (documented path: "recomputed with this test's own procedure", `runtime_config_sha256(load_runtime_settings(profile))`): dev `9affdec17721ef12b4ff40463522a276f142dc8b45896f0a3ee9b2cd311fc392` -> `329a1560748df55a34f0ce53cee867ea3d1e50cd9e72b9f16ce21c8db8e87913`; linux-h200 `fc07dad8d04a650547a3e379cf1edcaa2080ec3c1b7e8af9e4ff483641951bc6` -> `3820a9dec0886d4dfcc95e1330ca795ff8e949ace3a14d1339ba3b6d99aa2241`. Other seven pins unchanged (they passed).
- Run 2 (fixed files + 13 extra dependent files): 38 failed, 1386 passed, 5 skipped. 37 failures are `tests/unit/test_b3_best_effort.py` (I had marked it "no change needed": wrong). Cause (traceback, `b3_cluster_smoke.py:1775 client.probe` -> `openai_embeddings.py:1391 _require_probe_policy(..., "forbid")`): the B3 cluster smoke qualifies the shipped `services/knowledge.example.yaml` with the plain `probe_v2` probe, which refuses `input_kind_header_v1`. This is the B3 follow-up item; the rest of run 2 passed (incl. `test_wp8_dependencies`, `test_loopback_*`, `test_r3_gen_8gb_profile`).
- Run 3 (fixed files + B3 files, `-n 2`): 527 passed, 2 skipped, 3 failed (the three environment-caused subprocess tests listed under `not_run`). `test_b3_cluster_smoke.py`'s `root` fixture now reverts its copy of `services/knowledge.example.yaml` to `forbid`/`client` + the Qwen instruction (test-side workaround for the follow-up below). New loopback file: 108 passed.
- Follow-up (record only, no code, per PM): `b3_cluster_smoke.py` (`probe`, `client.probe(...)` ~line 1775) uses the plain `probe_v2` probe, which `_require_probe_policy(..., "forbid")` refuses for the server-owned `input_kind_header_v1` policy now shipped in `services/knowledge.example.yaml` (traceback: `openai_embeddings.py:1391`, "This embedding probe does not qualify the configured extension policy"). Before the test workaround 37 tests of `test_b3_best_effort.py` failed with `unexpected_exception`. The live B3 cluster smoke against the shipped example therefore needs the role probe (or a client-owned override) before the next GPU window.
- Mutants (scratch copy `.tmp/r3-embed-loopback/mut`, focused `test_knowledge_embedding_loopback.py`, `-n 2 -x`; baseline 108 passed): M1 scope-id check dropped, M2 IPv4-mapped check dropped, M3 first endpoint only, M4 flag forced true, M5 service key removed from the `external` tuple, M6 port-0 check removed: 6 of 6 killed. mypy once on `config.py` + `qwen_client.py`: `Success: no issues found in 2 source files`.
- WP8 refusal (exact): `WP8DependencyError("loopback_dependency_invalid")` from `validate_loopback_dependencies` (`wp8_evaluation.py` ~845) for an enabled `knowledge` with an `openai_embeddings` loopback endpoint. Reproduced in the scratch copy with the real new `dev.yaml` (no swap in `dev_payload`): 10 of 46 `test_wp8_dependencies.py` tests fail, every one raising at `wp8_evaluation.py:845` (enabled knowledge, `openai_embeddings`, loopback endpoint). Classification: a deliberate "own every loopback dependency, probe no ambient server" guard (WP8 owns only correction/editor/sam3 children; no `embed-serve` command exists in `ServeCommand`), not a `managed_local` hard-requirement. Relaxing it or adding an owned embedding command is a design decision, so no WP8 source change was made; the WP8 tests keep the managed binding (`test_wp8_evaluation.dev_payload`). Options: (A) keep as is: WP8 route profiles are derived with a managed embedding block, the committed dev profile is not directly WP8-usable; (B) narrow relaxation: allow an external loopback embedding when no owned WP8 service consumes `knowledge.embedding` (needs the PM to confirm the correction child never reads it); (C) add an owned `embed-serve` `ServeCommand` with readiness and key handling (largest). Recommendation: A now, B once confirmed.

## not_run (reason)

- Round-1/2 `not_run` entries are superseded by Round 3 (the window's `step.ps1` had ended; rechecked once before starting).
- Not run: the full suite (CI is canonical). Run only: the files in Round 3 below. Other tests that read `dev.yaml` and were not in those sets may still fail; the Ubuntu CI will show them.
- `test_b3_cluster_smoke.py::test_native_child_log_redacts_both_streams_and_encoded_keys[False|True]` and `::test_descendant_failure_survives_gateway_catch_and_thread` fail in this worktree (3 of 530): the child interpreter asserts `image_correction.__file__` equals this worktree's `src` (`program` line 4), but a subprocess does not get pytest's `pythonpath`, so it imports the canonical checkout. Environment-caused, not reproduced on a clean base (not run); unrelated to the changed lines.
- `tests/unit/test_evidence_hash_scopes.py`: ran in run 1 and passed. Hash scopes by `IMPLEMENTATION_FILES`: `config.py` is in `embedding_live_smoke`, `flux2_private_http`, `gemini_reference_smoke`, `gemini_smoke`, `images_edit_served_evidence`, `qwen21_qualification`; `qwen_client.py` in `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`. Their bound reports are stale by construction; no rebinding (merge only after the GPU window).
- Remaining `managed_local` knowledge profiles (out of scope): `r1-c06-three-route-evaluation`, `r1-gemini-planner-e2e`, `r1-private-flux-evaluation`, `r1-white-mug-e2e`, `external-sglang-qwen-image-2-1`, `external-vllm-omni-flux2-klein`, `external-vllm-omni-flux2-klein-9b` (all `*.example.yaml`).
- `validate_knowledge_client_url` keeps its own inline loopback test (mapped IPv6 not tightened there).

## Research evidence

| Question | Source | Kind | Result |
|---|---|---|---|
| Does Python 3.12 treat `::ffff:127.0.0.1` as loopback? | `.venv` Python 3.12.10, `ipaddress` (experiment) | experiment | `True`, so `endpoint_is_loopback` refuses mapped and scoped IPv6 explicitly; tests `test_endpoint_is_loopback_table`, property test |
| What does the validator require for an external block? | `config.py` `KnowledgeEmbeddingSettings.validate_provider`, `qwen_client.validate_base_url` | code inspection | flag removed as an unconditional gate; per-endpoint judgement; key stays in the `external` tuple |
| Does a loopback HTTPS endpoint need a CA bundle? | `outbound_tls.validate_ca_bundle_setting` | code inspection + run 1 failures | yes, and a bundle is valid only when every endpoint is HTTPS; tests set it accordingly |
| Does whitespace padding smuggle a URL? | `config.FrozenConfigModel` (`str_strip_whitespace`), run 1 | code inspection + run | stripped before judging; stored URL is clean; `test_surrounding_whitespace_...` |
| Who consumes the evidence policy? | `knowledge_runtime.load_external_embedding_capability_evidence`, `openai_embeddings._require_probe_policy`, B3 traceback | code inspection + run | policy selects the evidence type; B3 smoke uses the plain probe (follow-up) |
| Why does WP8 refuse the new dev? | `wp8_evaluation.py:839-845`, scratch run | code inspection + run | unowned loopback dependency guard (see Round 3) |
| Hash scopes | `rg -l '"config.py"' src`, `IMPLEMENTATION_FILES`, `test_evidence_hash_scopes.py` | code inspection + run | listed under `not_run`; test passed |

## Configuration audit (rows verified by the Round 3 runs)

| Value | Config path | Validation | Profile | Override / refusal test | Class |
|---|---|---|---|---|---|
| Endpoint approval | `knowledge.embedding.allow_remote_endpoint` | per-endpoint `validate_base_url(flag)`, loopback exempt | all knowledge profiles | `test_literal_loopback_loads...`, `test_ambiguous_hosts...`, pool and property tests | configurable; loopback predicate safety-bound |
| Endpoint URLs | `knowledge.embedding.endpoints[].url` | scheme, userinfo, query, port, path | dev, h200, 8 GB, examples | malformed-URL table | configurable |
| Service key | `service_api_key_file` | required in the external tuple | same | `test_the_service_key_stays_required...` | configurable |
| Prompt owner, policy, instruction | `prompt_owner`, `backend_extension_policy`, `instruction` | family contract | same | profile tests plus existing contract tests | configurable |
| Evidence path and digest | `capability_evidence_*` | 64 hex; file read at serve | same (placeholder) | `knowledge-serve` gate test | artifact-bound |
| Embedding listener | `knowledge.embedding_service.enabled` | false with an external provider | same | profile tests | configurable |
| Retained literals | `/v1`, port 8093, `127.0.0.1` in profiles | protocol-bound / configurable | | | no `defect` known |
| Port 0 refusal | `qwen_client.validate_base_url` | `port == 0` refused (all callers) | n/a | `test_validate_base_url_refuses_port_zero`, mutant M6 killed | safety-bound |
| Mapped / scoped IPv6 | `endpoint_is_loopback` | refused as loopback | n/a | table, property test, mutants M1, M2 killed | safety-bound |
| Golden pins | `test_auto_reference_off_golden.EXPECTED_PROFILE_DIGESTS` | recomputed (old/new above) | dev, h200 | test passes | test-only |

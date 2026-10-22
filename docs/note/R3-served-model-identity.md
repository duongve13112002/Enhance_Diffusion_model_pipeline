# R3 VLM-NEUTRAL R2: what vLLM, SGLang and llama.cpp can prove about the model they serve (decisions 454, 456 Q6a = A; R-261, R-263, R-265)

Source for `vlm_served_identity.py`, `VisionSettings.served_model` and `vlm_backend.require_listed_served_model`. Evidence class: **code inspection of raw upstream source at the pinned tags** (vLLM `v0.30.0`, SGLang `v0.5.20`, llama.cpp commit `91f6a6cf361385700bbe15981f0f39909df77498` = release b10883, the project pin), fetched 2026-10-23 from `raw.githubusercontent.com` into a scratch folder (deleted). No server was started: **live behaviour is `not_run`**. The vendor documentation pages were read first but only summarised (SGLang and vLLM pages redirected, llama.cpp's README does not document `/v1/models`), so none of them is cited as a source.

## 1. Findings

| Question | vLLM v0.30.0 | SGLang v0.5.20 | llama.cpp b10883 |
|---|---|---|---|
| Flag that sets the served name | `--served-model-name`, one or several names; empty falls back to `--model` (`config/model.py:301-308`, `get_served_model_name` `:2176-2188`) | `served_model_name` (`tokenizer_manager.py:543`); default not read (assumption: `model_path`) | `--alias` (one or several names kept in a `std::set<std::string>`, `common/common.h:507`, so the name used is the lexicographically smallest alias, not the first given; read by the R2 reviewer at the pinned commit, not re-read here), else the model's own name, else the file name (`server-context.cpp:1372-1383`) |
| `GET /v1/models` `id` | every served name (`app_state.py:49-61`, `models/serving.py:64-77`) | the one `served_model_name` (`http_server.py:1868-1882`) | `meta.model_name` plus `aliases` (`server-context.cpp:4546-4552`) |
| `/v1/models` artifact fields | `root` = the raw `--model` argument (repo id or path), `max_model_len` | `root` = **the served name** (not the path), `max_model_len` = context length | `meta`: `n_params`, `size`, `n_vocab`, `n_ctx_train`, `n_embd`, `ftype` (`:4553-4562`); `digest` is a dummy (`:4576`) |
| Other route with the path | none | `GET /model_info`: `model_path`, `served_model_name`, `weight_version` (operator-set) (`http_server.py:760-784`) | `GET /props`: `model_alias`, `model_path` (`:4612-4617`) |
| Chat reply `model` | the **first served name**, never the request's (`chat_completion/serving.py:291` `model_name = self.models.model_name(lora_request)` -> `base_model_paths[0].name`, `models/serving.py:47-48`); an unknown request name is a 404 (`check_model`) | **the request's `model`, echoed** (`serving_chat.py` `model=request.model`, 14 sites) | the server's own name (`oaicompat_model = meta->model_name`, `:4329`) |
| Revision or content hash | none | none (`weight_version` is operator-set) | none (`size`/`n_params` are a fingerprint) |

**Verdict.** No runtime proves a revision or a hash of an externally started server. vLLM proves the *served name* from the reply and the listing; SGLang proves it only from the listing (its reply echoes the request, so the existing reply check proves nothing there); llama.cpp proves the name from the reply and offers a weak size/parameter fingerprint, and a managed `llama-server` is proven by the supervisor's sha256 manifest, not by the server.

**Correction to an earlier note.** `R3-s5-backend-protocols.md` fact 8 says both vLLM and SGLang echo the request's model name. At the v0.30.0 tag vLLM does not: the chat reply carries its own first served name. SGLang does echo. The attached adapter's behaviour is unchanged (it accepts only the alias either way); only the stated reason differs. The S5 note is left as written (docs are updated once, at acceptance); the docstring of `vlm_backend.py` carries the corrected statement.

## 2. What the code does with it

`vision.served_model` (optional while absent = the registry rule; every field required when present):

| Field | Allowed values and refusals |
|---|---|
| `served_model_id` | byte-equal to `vision.model_alias`, the descriptor `model_id` and (verifier `local`) `verification.model_id`; no surrounding whitespace, no control, surrogate, format (Cf: zero-width, bidi override) or line/paragraph separator (Zl, Zp) character, at most 256 characters |
| `served_model_id` (registry) | any registered VLM name (`registered_vlm_names()`: registry keys and `model_id`s, today `qwen35-2b`, `qwen38-27b`) is refused (`served_model_id_registered`): a block, whose artifact is declared, never wears a registry identity. A string no registry entry uses (for example `qwen3.5-2b-q4-k-m`) loads, labelled `declared_only` |
| `hash_proof` (evidence label, not a profile value) | a non-empty descriptor `artifact_hashes` beside a block is only a declared claim: the call identity's `served_model_proof.hash_proof` is `declared`, or `none` for an empty table; registry profiles carry no label (their hashes are compared exactly) |
| `family`, `variant` | descriptor-pattern text (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`); every descriptor bound to the connection must carry the same text (`served_model_label_differs`); there is no registry entry to derive them from. `provider_id` stays the profile's registry key (already checked equal to the descriptor), a handle and not a model claim |
| `name_proof` | `server_reply` (vLLM, external only; SGLang refused: echo), `gateway_listing` (attached only: this process's poll reads `/v1/models`) or `declared_gateway_listing` (external only: the admin claims the endpoint is the project VLM gateway; nothing here reads its listing, so the evidence cannot be mistaken for a polled one) |
| `artifact_proof` | `declared_only` (repository and revision in `vision.artifact_*` are the admin's claim) or `reported_root` (attached vLLM only: the listing `root` must equal `reported_root`; still a self-report) |
| `reported_root` | text for `reported_root`, otherwise `null` |

llama.cpp keeps the registry rule (`served_model_registry_only`). The comparison is `served_text_matches`: two plain `str` values that are code-point equal; no case folding, normalisation, stripping, path handling or alias lookup (Hypothesis property tests in `tests/unit/test_vlm_served_identity.py`). Evidence: the call identity carries `served_model_proof` (name and artifact proof) next to the digest-bound connection, so a result is labelled by how far its model was proven. `qwen_2b_evidence` stays false.

## 3. Verification status

Source-verified (raw upstream code at the pinned tags). Not run: any live server, any real model, the vendor documentation behaviour, SGLang's default served name, `/model_info` and `/props` against a running server. The test doubles for the listing shape (`tests/support/vlm_backend_doubles.py`) predate this note and are reconstructed from the same sources.

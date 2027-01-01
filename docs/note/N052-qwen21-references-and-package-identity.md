# N052: Qwen-Image-2.1 references in the budget, and the editor package identity

- **ID:** N052 (created as N051 in the P4a worktree; N051 is the D2 root-cause note on main). **Owner:** R2 P4a implementer (Opus 5.5, attempt 1 and its P3 follow-up). **Created:** 2026-10-02.
- **Status:** source inspection and CPU contract tests (P4a); the P4b live requalification ran on 2026-10-02 at N = 2 (see the P4b update below). Every D3 live run is `not_run`.
- **Task:** [R2_P4A_QUALIFICATION_TOOLING_TASK.md](../../tasks/archive/closed-20261231/R2_P4A_QUALIFICATION_TOOLING_TASK.md).

## Question and purpose

P4 requalifies the dev Qwen-Image-2.1 route with N = 3 ordered references (user decision 114, 2026-10-02). Before that GPU run, the CPU side must answer four questions:

1. Does the pinned pipeline truncate the text encoder's input, and so silently drop image tokens, when references add condition images?
2. Can a reference-bearing request share a micro-batch with another request?
3. How does correction count references against the pinned 8192-position RoPE table before it spends authority?
4. How does evidence of one weight layout (GGUF) stay out of a route that loads another (materialized safetensors, D3)?

## Sources and evidence

All sources were inspected read-only in the canonical `.venv` on 2026-10-02.

| Source | Evidence type | Finding |
|---|---|---|
| `diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py:249-285` | source inspection | One `<imageN><|vision_start|><|image_pad|><|vision_end|>` placeholder is added per condition image (`n_imgs = len(image)`). The processor is called with `padding=True`, `padding_side="left"` and `return_tensors="pt"`. It passes no `truncation` and no `max_length`. |
| `transformers/models/qwen3_vl/processing_qwen3_vl.py:30-38` | source inspection | The processor's text defaults are `padding: False`, `return_token_type_ids: False` and `return_mm_token_type_ids: True`. No truncation default exists. |
| `src/image_correction/editor_service.py:366-391` (unchanged by P4a) | code inspection | `EditorManagedService.edit` admits a reference request through `_reference_admission` (`BoundedSemaphore(worker_count)`). It then gives the request a unique batch key `(key, object())`. |
| `src/image_correction/qwen_prompt_tokens.py:70-113` | code inspection | `condition_dimensions` rounds `sqrt(R^2 * ratio)` to the nearest multiple of 32. `prompt_position_budget` adds `max(cw // 16, ch // 16)` per condition image and requires `text_tokens + frames < 8192`. |

## Findings

1. **No truncation.** The pinned pipeline and processor neither truncate nor cap the chat-template input, so references cannot silently drop image tokens. The real limit is the RoPE frame table, which the project already counts. The 2,048-token text cap and the prompt contract revision stay unchanged (option A of user decision 114, 2026-10-02).
2. **No batching.** A reference request is never coalesced: it gets a unique batch key and takes one of `worker_count` reference slots. So no configured batching switch is needed, and the service-concurrency stage stays instruction-only. The pinned pipeline also repeats the same image list for every prompt in one call (`pipeline_qwenimage21.py:262-272`), so batching requests that carry different references would have been wrong anyway.
3. **Reference frames in correction.** `_qwen_route_budget_fits` (`correction_production.py`) now:
   - counts the sent source plus every ordered, unique plan reference;
   - refuses only when the plan names more references than the route's `max_reference_images`, or when the counter refuses.

   It counts at two points:
   - **Pre-review:** no bytes exist yet, so each reference counts as a `condition_resolution` square. For a fixed area, the square gives the fewest frames, because the longer side is at least `R` and nearest-32 rounding never brings it below `R`. A plan refused here can never fit.
   - **Registration and import:** each reference counts at its exact header size. The size is read from the support request's reference bytes, whose SHA-256 must equal the bound destination digest. A Qwen route forbids `reference_max_pixels`, so the size it reads is the size the client sends.

   A plan without references behaves exactly as before.
4. **Recorded budget.** Each Qwen base case and HTTP candidate now records a `position_budget` with these fields: `condition_count`, `prompt_tokens`, `text_tokens`, `condition_frames`, `target_frame` and `rope_limit`. The validators require:
   - `condition_count == 1 + references`;
   - `target_frame == text_tokens + condition_frames < 8192`;
   - a reference case that counts more frames than the instruction case.

   The served Images Edit report does not repeat it: the listener-side base and HTTP reports already prove the reference request's budget.
5. **Package identity (D3).** `editor_package_identity.py` defines `EditorPackageIdentity` with these fields: backend, package, layout, weight format, quantization, key convention, manifest digests, a transformer digest, and the provider, model and runtime labels.
   - Qwen-Image and FLUX.2 safetensors generation delivery labels come from `safetensors_package_identity` of the selected package at both the emitter and the IPC receiver (AUD-030), validated before any compute: the manifest must bind digest, source, repository, revision, destination (equal to the snapshot path) and weight format, with no archives and a sized transformer digest; a forged or mismatched label refuses `generation_binding_mismatch`. A FLUX.2 route without a safetensors package keeps its pinned GGUF labels.
   - Package members and snapshot files pass a casefolded format allowlist (`.safetensors`, `.json`, `.jinja`, `.txt`, extensionless `LICENSE`) in both package identity and loader preflight; any other file (for example `.bin`, `.pt`, `.ckpt`, `.gguf`, or a stray `README.md` from a hand-run download) is refused. The SDXL artifact check requires the exact manifest roster plus only `.artifact-manifest.json`.
   - A GGUF identity must equal the approved bundle tuple. A safetensors identity must carry the adapter's labels (`diffusers_local`, `SAFETENSORS_RUNTIME_REVISION`, `bfloat16`).
   - The FLUX and Qwen base, service, private-HTTP and served reports record the identity. Each loader recomputes the configured identity from the reviewed manifests and refuses evidence of another package, for example "gguf evidence cannot qualify a safetensors package".
   - `require_package_capability` replaces the blanket `qualification_required` refusal. Its caller passes the full identity recorded by the validated evidence that minted the capability. The gate requires that identity to equal the configured package's recomputed identity in every field, and the capability to carry exactly that package's backend, provider, model and runtime labels. Labels alone are not enough: every reviewed safetensors package of one layout shares them.

## Decision impact and tradeoffs

- **N = 3.** `configs/dev.yaml` now sets:
  - on the `qwen-image` listener: references enabled, hard and soft limit 3, `max_total_reference_pixels` 4,718,592 (3 x 1536 x 1024), and `worker_max_frame_bytes` 268,435,456. A reference input batch needs at least 179,485,360 bytes, so 128 MiB is refused at load.
  - on the route: `max_reference_images: 3`, with `reference_max_pixels: null`.
  - the 2048 capacity-one listener keeps references disabled.
- **P4b update (2026-10-02): the dev value is now N = 2.** The N = 3 reference edit peaked at 6,308 MiB board VRAM and its private HTTP run failed resource admission (the failure record names no limit; exceeding the 6,144 MiB budget, `weellm_vram_budget_gb` 6.0, is inferred from that peak and the enforcing code path); N = 2 peaked at 5,754 MiB. P4b set `reference_hard_limit` and `reference_soft_limit` 2, `max_total_reference_pixels` 3,145,728 (2 x 1536 x 1024) and the route's `max_reference_images` 2, then requalified the Qwen base, service, private HTTP and served reports. The N = 3 values above are the P4a record, not the current profile.
- **Served safetensors residual.** `select_served_binding` still refuses a safetensors listener. The binding's runtime label, the served runtime check and the Qwen prompt contract all pin the streamed WeeLLM GGUF runtime. Qualifying a materialized layout for served Images Edit needs its own runtime identity first.
- **Report schemas.** These versions changed:
  - the served report moved from v6 to v7, and the capacity-one report from v3 to v4; the TLS forms moved to `..._v8_loopback_tls_v1` and `..._v5_loopback_tls_v1`;
  - the FLUX private HTTP report moved from 0.4 to 0.5.

  The base and service reports keep `0.1`. Their new required fields already refuse every earlier report.
- **Stale evidence.** P4a itself stales 12 of the 13 `configs/dev.yaml` editor reports: the SDXL service-concurrency report (its scope hashes `editor_service.py` and `editor_process.py`) and the SDXL Images Edit route report (served schema v7); the FLUX.2 Klein base, service, private HTTP and Images Edit route reports; the Qwen-Image-2.1 base, service, private HTTP and Images Edit route reports; and the Qwen-Image-2.1 2048 capacity-one base and Images Edit route reports. It does not stale the SDXL base capability report, whose implementation digest covers only `editor_smoke.py` and `local_editor.py`, both unchanged; the stale inventory lists it for regeneration as a plan choice. The D2 Gemini reference report also becomes stale: `gemini_reference_smoke.py` itself changed, and its validator compares the recorded `implementation_sha256` with the current scope hash. A re-bind cannot make it current. It needs a budgeted `cloud_live` re-run within the user's Gemini call budget; user decision 114 schedules that two-reference experiment after the last hash-scope merge.

## Validation still required

- P4b (done 2026-10-02 at N = 2, see the P4b update above): the live base, service and HTTP run of the dev Qwen route with references, then rebinding and the served run. The recorded frames must rise, and the reference edit must stay within its VRAM budget.
- D3: a live materialized safetensors qualification, once a reviewed package exists locally.
- CPU coverage: the `tests/unit` files listed in the task's completion report.

## Index update

A row for this note was added to [README.md](README.md).

# FLUX.2 shared image operations

Implementation candidate: [R3-FLUX2-GEN handoff](../../tasks/archive/closed-20261231/R3_FLUX2_GEN_TASK.md). Research: [N073](N073-flux2-generation-and-global-edit.md), [N074](N074-flux2-qwen21-capability-parity.md), [N072](N072-qwen21-images-generations.md). CPU contract evidence only; GPU qualification, quality and performance are `not_run`.

## Contract and use

- One configured FLUX listener serves OpenAI-compatible `/v1/images/generations` and `/v1/images/edits`; the generic generation client accepts its exact model/runtime identity. The collector can target this protocol without a FLUX-only request dialect.
- Text generation calls the regular `Flux2KleinPipeline` with `image=None`. Instruction/reference editing calls that pipeline with ordered `[source, *references]`, no mask, and semantic preservation. `pixel_exact`, strength and masks are refused on this operation. Native mask editing retains `Flux2KleinInpaintPipeline`.
- Generation geometry, steps, distilled guidance, count, contiguous effective seed list, precision, encoding and deadlines come from explicit configuration. The loaded VAE confirms the geometry divisor; component dtype must match the selected precision. Distilled guidance other than 1 and negative prompts are refused because they are ineffective.
- `images_generations` and `flux_global_edit` are required non-null, independent FLUX policies. Both are `disabled` in committed FLUX profiles. Global `guidance_scale` and `inference_steps` govern only the regular edit pipeline; changing them preserves the native-mask projection. `qualification` enables the real path without advertising it; `qualified` requires current GPU-live evidence bound to identity, configuration, deployment and implementation, including the full selected safetensors package. Global reference caps, pixel budget and the shared effective prompt character limit are enforced before compute.
- Reference transport implements the validated cap end to end. Base laptop profiles select zero. The [two-reference overlay](R3-flux-ref-laptop.md) applies only to native-mask editing. Native-mask evidence does not qualify global editing or generation. Global capability reports capacity one until independent concurrency evidence exists.

Profiles: `configs/flux2-klein-native-mask.example.yaml`, `configs/dev.yaml`, `configs/linux-h200.yaml`; evaluation profiles carry the same explicit disabled blocks. H200 has a separate two-device FLUX selection; dev routing is unchanged. External Klein 9B remains selectable through its existing endpoint profile. The managed component verifier currently supports the pinned 4B layout and returns precise unsupported/setup errors for another selection.

## Ownership and scheduling

Both operations share admission, queue, dynamic device slots and host-local leases. Compatible generations micro-batch; global edits with different source/reference conditioning are isolated. Independent selected devices may execute distinct operations concurrently. Each owned child loads exactly one pipeline and unloads before releasing its lease. Operation changes reload under the lease, avoiding two heavy residencies on the dev device.

An enabled new operation may explicitly select CPU/float32 with `gpu_ids: []`, `gpu_count: 0`, `max_gpu_workers: 0`, configured `max_cpu_workers`, and `gpu_sharing: null`. CPU admission budgets host RAM and creates one registry per CPU worker; GPU-only budgets apply only to accelerator admission. Installed WeeLLM `pipelines/weebasepipeline.py:307-309,568-583` supports CPU on Windows/Linux and honors dtype. CPU contract/device/registry tests use labelled doubles; approved-pin live CPU inference is unqualified.

Installed Diffusers `0.41.0.dev0`: regular `pipeline_flux2_klein.py:179-205` and inpaint `pipeline_flux2_klein_inpaint.py:214-237` use the same five component types. `pipeline_utils.py:2100-2199` supports component reuse with `from_pipe`, but WeeLLM mutates hooks/scheduler state; sharing safety is unqualified. Transient reload is the implemented conservative choice. Regular arguments at `:616-637` contain no mask or negative prompt; reference conditioning at `:762-807` is shared across the prompt batch. Distilled guidance behavior is at `:587-596`.

## Setup and evidence limits

The managed runtime requires the approved WeeLLM `f9330d1` pin and verified project-local component closure. This workstation has `de0fa799`; no dependency was changed. Missing pin/artifacts return setup errors. No model was loaded or downloaded in this attempt.

Labelled CPU pipeline doubles test real validation, scheduling, worker receipts and Pillow encoding. ASGI tests use actual ordered image bytes and the generic OpenAI-compatible client. Real Windows process tests cover termination and descendant closure. These checks do not qualify GPU inference, throughput, preservation, reference influence or image quality. Historical qualification bytes remain unchanged and do not bind the changed source/profiles.

### Images Edit failure reports

The served qualifier retains registered editor and Images Edit error codes with their HTTP status. Its response boundary drops raw error text and suppresses unknown or credential-matching codes. Both failed live step 07 attempts recorded `MemoryError` at the pinned WeeLLM GGUF read-buffer allocation in `gguf_seek.py:125`. The shared editor classifier preserves bare Python allocation failures as `out_of_memory`, including when the exception message is empty. CPU replay with a finite pipeline double passed the recorded full-mask upload, and an injected allocation failure returned HTTP 507. Live memory headroom and image completion await the rerun.

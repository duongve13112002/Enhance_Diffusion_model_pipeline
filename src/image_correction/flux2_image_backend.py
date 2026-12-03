"""Unified transient FLUX owner for native mask, generation and semantic global edit."""

from __future__ import annotations

import base64
import hashlib
import inspect
import io
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

from PIL import Image

from .config import FLUX2_KLEIN_REVISION
from .editor_contracts import (
    CanvasMode,
    EditorResult,
    EditRequest,
    MaskTransport,
    PreservationMode,
)
from .flux2_editor import (
    Flux2KleinNativeMaskBackend,
    _finite_denoise_callback,
    _install_finite_guards,
    _load_pinned_weellm_pipeline,
    require_prompts_within_encoder_limit,
)
from .flux2_operations import GLOBAL_EDIT_CAPABILITY_SUFFIX, parse_global_edit_settings
from .image_generation import (
    OUTPUT_TYPES,
    GenerationError,
    GenerationRequest,
    GenerationResult,
    GenerationSettings,
    GenerationWorkItem,
    parse_generation_settings,
    validate_normalized,
)
from .local_editor import (
    EditorWorkItem,
    LocalEditorError,
    _decode_image,
    _is_out_of_memory,
    _request_seed,
    request_prompt_text,
)
from .reference_generation import (
    ReferenceGenerationLimits,
    ReferenceGenerationRequest,
    ReferenceGenerationWorkItem,
    build_generation_result,
)
from .references import EDITOR_INPUT_ROLES
from .resources import (
    TorchPrecisionError,
    tf32_environment,
    torch_precision_ownership,
    torch_tf32_scope,
)

# Artifact-bound Klein call fields, verified in installed Diffusers :616-637.
_REGULAR_PARAMETERS = frozenset(
    {
        "image",
        "prompt",
        "height",
        "width",
        "num_inference_steps",
        "guidance_scale",
        "generator",
        "num_images_per_prompt",
        "output_type",
        "return_dict",
        "callback_on_step_end",
        "callback_on_step_end_tensor_inputs",
        "max_sequence_length",
    }
)


@dataclass(slots=True)
class Flux2ImageBackend(Flux2KleinNativeMaskBackend):
    """Each child loads exactly one operation; no shared mutable pipeline hooks."""

    # R3 GEN-WIRE: the listener's reference-generation limits (configured count and total
    # pixels, decision 229); ``None`` means the capability is not enabled. Held on the
    # backend, not in ``Flux2BackendConfig``, so the FLUX native-mask base report, which
    # hashes that configuration and module, stays current.
    reference_generation: ReferenceGenerationLimits | None = field(
        default=None, repr=False, kw_only=True
    )
    _regular: bool = field(default=False, init=False, repr=False)

    def generation_identity(self) -> dict[str, str]:
        package_json = self.config.safetensors_package_json
        if package_json is not None:
            from .editor_package_identity import safetensors_generation_identity

            return safetensors_generation_identity(
                self.config.project_root, self.backend_id, package_json
            )
        provider, model, runtime = self._runtime_identity()
        return {
            "provider_id": provider,
            "model": model,
            "model_revision": FLUX2_KLEIN_REVISION,
            "runtime_revision": runtime,
        }

    def generation_settings(self) -> GenerationSettings:
        if self.config.generation_settings_json is None:
            raise GenerationError("generation_disabled", 503)
        return parse_generation_settings(self.config.generation_settings_json)

    def _result(self, request: EditRequest, image: Image.Image) -> EditorResult:
        result = super(Flux2ImageBackend, self)._result(request, image)
        if request.selected_mask_transport is MaskTransport.NONE:
            assert self.config.global_edit_settings_json is not None
            policy = parse_global_edit_settings(self.config.global_edit_settings_json)
            return result.model_copy(
                update={
                    "reason_codes": (
                        ("reference_soft_limit_exceeded",)
                        if len(request.references) > policy.reference_soft_limit
                        else ()
                    )
                }
            )
        return result

    def validate_generation(self, request: GenerationRequest) -> None:
        settings = self.generation_settings()
        if settings.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        validate_normalized(request, settings)
        if (
            settings.geometry_divisor() != self.config.source_size_multiple
            or settings.guidance_policy() != "distilled"
            or request.true_cfg_scale != 1.0
            or request.negative_prompt is not None
            or settings.max_prompt_tokens > self.config.prompt_max_tokens
        ):
            raise GenerationError("runtime_field_unsupported")
        if request.precision != self.config.dtype:
            raise GenerationError("unsupported_precision")
        self._validate_geometry(*request.dimensions)

    def validate_reference_generation(self, request: ReferenceGenerationRequest) -> None:
        """Admit 1..N ordered references and no source (``canvas=none``)."""

        limits = self.reference_generation
        if limits is None:
            raise GenerationError("reference_generation_disabled", 503)
        limits.require(request.references)
        self.validate_generation(request.text_request())
        if any(
            binding.width * binding.height > self.config.source_max_pixels
            for binding in request.references
        ):
            raise GenerationError("reference_pixel_budget_exceeded")

    def reference_generate_batch(
        self, work_items: Sequence[ReferenceGenerationWorkItem]
    ) -> tuple[GenerationResult, ...]:
        """Run one request with its ordered reference list as the pipeline ``image=`` list.

        Klein shares one condition list across the whole call (Diffusers
        ``pipeline_flux2_klein.py:763-811``), so a second request is refused rather than
        given another request's references.
        """

        items = tuple(work_items)
        if len(items) != 1 or not isinstance(items[0], ReferenceGenerationWorkItem):
            raise GenerationError("incompatible_batch")
        item = items[0]
        request = item.request
        self.validate_reference_generation(request)
        if item.deadline_monotonic <= time.monotonic():
            raise GenerationError("deadline_exceeded", 504)
        policy = self.generation_settings()
        if policy.encoding is None:
            raise GenerationError("generation_encoder_not_configured", 503)
        identity = self.generation_identity()
        references = [_decode_image(payload, "RGB") for payload in item.references]
        outputs = self._regular_call(
            prompts=[request.prompt] * request.n,
            seeds=[request.seed + i for i in range(request.n)],
            dimensions=request.dimensions,
            steps=request.num_inference_steps,
            guidance=request.true_cfg_scale,
            token_limit=policy.max_prompt_tokens,
            images=references,
        )
        return (
            build_generation_result(
                request,
                outputs,
                policy=policy,
                identity=identity,
                max_output_bytes=self.config.max_output_bytes,
                effective_seeds=True,
            ),
        )

    def select_regular(self) -> None:
        if self.loaded and not self._regular:
            raise LocalEditorError(
                "lifecycle_reuse_unsupported", "FLUX operation is already loaded."
            )
        self._regular = True

    def prepare_edit(self, requests: Sequence[EditRequest]) -> None:
        if not requests or len({request.selected_mask_transport for request in requests}) != 1:
            raise LocalEditorError("incompatible_batch", "FLUX operation batch differs.")
        for request in requests:
            self._validate_request(request)
        if requests[0].selected_mask_transport is MaskTransport.NONE:
            self.select_regular()

    def _load(self) -> tuple[Any, ModuleType]:
        if not self._regular:
            return super(Flux2ImageBackend, self)._load()
        if self._pipeline is not None and self._torch is not None:
            return self._pipeline, self._torch
        try:
            loader = self.pipeline_loader
            pipeline, torch = (
                loader(self.config)
                if loader is not None
                else _load_pinned_weellm_pipeline(self.config, pipeline_name="Flux2KleinPipeline")
            )
            # Retain ownership even if validation or hook installation fails.
            self._pipeline, self._torch = pipeline, torch
            parameters = inspect.signature(pipeline.__call__).parameters
            if not parameters.keys() >= _REGULAR_PARAMETERS or "mask_image" in parameters:
                raise LocalEditorError("unsupported_runtime", "Regular Klein call differs.")
            factor = getattr(pipeline, "vae_scale_factor", None)
            if type(factor) is not int or factor * 2 != self.config.source_size_multiple:
                raise LocalEditorError("unsupported_runtime", "Klein VAE geometry differs.")
            if getattr(getattr(pipeline, "config", None), "is_distilled", None) is not True:
                raise LocalEditorError("unsupported_runtime", "Klein variant differs.")
            selected_dtype = getattr(torch, self.config.dtype, None)
            if selected_dtype is None or any(
                getattr(getattr(pipeline, name, None), "dtype", None) != selected_dtype
                for name in ("transformer", "text_encoder")
            ):
                raise LocalEditorError(
                    "unsupported_runtime", "Klein precision differs from policy."
                )
            _install_finite_guards(pipeline, torch)
            return pipeline, torch
        except BaseException:
            self.unload()
            raise

    def _validate_request(self, request: EditRequest) -> None:
        if request.selected_mask_transport is not MaskTransport.NONE:
            return super(Flux2ImageBackend, self)._validate_request(request)
        policy = self.config.global_edit_settings_json
        if policy is None:
            raise LocalEditorError("unsupported", "FLUX global edit is disabled.")
        global_policy = parse_global_edit_settings(policy)
        if global_policy.mode == "disabled":
            raise LocalEditorError("unsupported", "FLUX global edit is disabled.")
        cap = request.capabilities
        provider, model, runtime = self._runtime_identity()
        if (
            cap.backend_id != self.backend_id
            or cap.provider_id != provider
            or cap.model_id != model
            or cap.model_revision != FLUX2_KLEIN_REVISION
            or cap.runtime_revision != runtime
            or not cap.capability_id.endswith(GLOBAL_EDIT_CAPABILITY_SUFFIX)
            or cap.mask_transport is not MaskTransport.NONE
            or cap.supports_pixel_exact
            or request.preservation_mode is not PreservationMode.SEMANTIC
            or request.native_mask is not None
            or request.region_guide is not None
            or request.canvas.mode is not CanvasMode.SOURCE_SIZE
            or request.strength is not None
            or cap.max_reference_images != global_policy.reference_hard_limit
            or len(request.references) > global_policy.reference_hard_limit
            or any(ref.role not in EDITOR_INPUT_ROLES for ref in request.references)
        ):
            raise LocalEditorError("unsupported", "FLUX global request exceeds capabilities.")
        if global_policy.guidance_scale != 1.0:
            raise LocalEditorError("unsupported", "Distilled global guidance is ineffective.")
        if len(request_prompt_text(request)) > self.config.max_prompt_characters:
            raise LocalEditorError(
                "prompt_too_long", "FLUX global prompt exceeds character budget."
            )
        self._validate_geometry(
            request.source.descriptor.size.width, request.source.descriptor.size.height
        )
        if (
            sum(
                ref.image.descriptor.size.width * ref.image.descriptor.size.height
                for ref in request.references
            )
            > global_policy.max_total_reference_pixels
        ):
            raise LocalEditorError("resource_limited", "FLUX reference pixels exceed budget.")
        if (
            len(request.references) > global_policy.reference_soft_limit
            and global_policy.reference_overflow_mode == "strict"
        ):
            raise LocalEditorError("unsupported", "FLUX reference soft limit exceeded.")

    def _regular_call(
        self,
        *,
        prompts: list[str],
        seeds: list[int],
        dimensions: tuple[int, int],
        steps: int,
        guidance: float,
        token_limit: int,
        images: list[Image.Image] | None,
    ) -> tuple[Image.Image, ...]:
        self.select_regular()
        pipeline, torch = self._load()
        require_prompts_within_encoder_limit(pipeline, prompts, limit=token_limit)
        if self._inference_consumed:
            raise LocalEditorError("lifecycle_reuse_unsupported", "FLUX child is single-use.")
        generators = [
            torch.Generator(device=self._generator_device()).manual_seed(seed) for seed in seeds
        ]
        self._inference_consumed = True
        width, height = dimensions
        try:
            # Same owned PREC lease and provenance capture as native infer_raw_batch; the
            # scope restores the selectors on success, failure and cancellation.
            with torch_tf32_scope(torch, self.config.allow_tf32) as tf32:
                self._precision_owner = torch_precision_ownership(torch, self.config.allow_tf32)
                self._precision = dict(tf32)
                self._precision_environment = tf32_environment(self.config.allow_tf32)
                output = pipeline(
                    prompt=prompts,
                    image=images,
                    height=height,
                    width=width,
                    num_inference_steps=steps,
                    guidance_scale=guidance,
                    generator=generators,
                    num_images_per_prompt=1,
                    output_type="pil",
                    return_dict=True,
                    callback_on_step_end=_finite_denoise_callback(torch),
                    callback_on_step_end_tensor_inputs=["latents"],
                    max_sequence_length=token_limit,
                )
        except LocalEditorError:
            raise
        except Exception as error:
            if isinstance(error, TorchPrecisionError):
                raise LocalEditorError(error.code, str(error)) from error
            code = "out_of_memory" if _is_out_of_memory(error, torch) else "runtime_failed"
            raise LocalEditorError(code, "FLUX regular inference failed.") from error
        outputs = getattr(output, "images", None)
        if (
            not isinstance(outputs, list)
            or len(outputs) != len(prompts)
            or any(
                not isinstance(image, Image.Image)
                or image.size != dimensions
                or image.mode != "RGB"
                for image in outputs
            )
        ):
            raise LocalEditorError("invalid_output", "FLUX regular output differs.")
        return tuple(outputs)

    def generate_batch(
        self, work_items: Sequence[GenerationWorkItem]
    ) -> tuple[GenerationResult, ...]:
        items = tuple(work_items)
        if not items or len({item.request.compatibility_key() for item in items}) != 1:
            raise GenerationError("incompatible_batch")
        for item in items:
            self.validate_generation(item.request)
            if item.deadline_monotonic <= time.monotonic():
                raise GenerationError("deadline_exceeded", 504)
        first = items[0].request
        policy = self.generation_settings()
        if policy.encoding is None:
            raise GenerationError("generation_encoder_not_configured", 503)
        identity = self.generation_identity()
        requests = tuple(item.request for item in items)
        outputs = self._regular_call(
            prompts=[request.prompt for request in requests for _ in range(request.n)],
            seeds=[request.seed + i for request in requests for i in range(request.n)],
            dimensions=first.dimensions,
            steps=first.num_inference_steps,
            guidance=first.true_cfg_scale,
            token_limit=policy.max_prompt_tokens,
            images=None,
        )
        results: list[GenerationResult] = []
        offset = 0
        for request in requests:
            encoded: list[bytes] = []
            for image in outputs[offset : offset + request.n]:
                buffer = io.BytesIO()
                image.save(
                    buffer,
                    format=OUTPUT_TYPES[request.output_format],
                    **policy.encoding.parameters(request.output_format),
                )
                data = buffer.getvalue()
                if not 0 < len(data) <= self.config.max_output_bytes:
                    raise GenerationError("invalid_output", 502)
                encoded.append(data)
            results.append(
                GenerationResult(
                    effective_seeds=tuple(request.seed + i for i in range(request.n)),
                    request_id=request.request_id,
                    request_sha256=request.digest,
                    identity=identity,
                    images=tuple(base64.b64encode(data).decode("ascii") for data in encoded),
                    image_sha256s=tuple(hashlib.sha256(data).hexdigest() for data in encoded),
                    output_format=request.output_format,
                    size=request.size,
                )
            )
            offset += request.n
        return tuple(results)

    def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        items = tuple(work_items)
        self.prepare_edit(tuple(item.request for item in items))
        if not self._regular:
            return super(Flux2ImageBackend, self).edit_batch(items)
        if len(items) != 1:
            # A flat image list is shared conditioning in Klein, not per-request sources.
            raise LocalEditorError("incompatible_batch", "Global sources cannot share a call.")
        item = items[0]
        if item.deadline_monotonic is not None and item.deadline_monotonic <= time.monotonic():
            raise LocalEditorError("deadline_exceeded", "FLUX global edit expired.")
        request = item.request
        assert self.config.global_edit_settings_json is not None
        global_policy = parse_global_edit_settings(self.config.global_edit_settings_json)
        source = _decode_image(request.source, "RGB")
        references = [_decode_image(ref.image, "RGB") for ref in request.references]
        outputs = self._regular_call(
            prompts=[request_prompt_text(request)],
            seeds=[_request_seed(request)],
            dimensions=source.size,
            steps=global_policy.inference_steps,
            guidance=global_policy.guidance_scale,
            token_limit=self.config.prompt_max_tokens,
            images=[source, *references],
        )
        return (self._result(request, outputs[0]),)

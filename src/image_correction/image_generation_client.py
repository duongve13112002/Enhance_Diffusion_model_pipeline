"""OpenAI Images Generations client with runtime-specific verified extension mapping."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.reference_dispatch import observe_generation_dispatch
from image_correction.wait_limits import bounded_wait

from .endpoint_settings import refuse_endpoint_list
from .image_generation import (
    EXTENSION_FIELDS,
    SERVER_ERROR_CODES,
    FluxGenerationSettings,
    GenerationError,
    GenerationModel,
    GenerationResult,
    GenerationSettings,
    decode_image,
    json_digest,
    normalize_generation,
    recheck_generation_evidence,
    require_generation_evidence,
    strict_generation_json,
)
from .openai_transport_safety import (
    reject_ambient_openai_configuration,
    validate_openai_model_identifier,
)
from .outbound_tls import client_verify, resolve_ca_bundle, validate_ca_bundle_setting
from .prompts import PromptFormat
from .qwen_client import endpoint_is_loopback
from .reference_generation import ReferenceGenerationClientSettings


class GenerationClientSettings(GenerationModel):
    runtime: Literal["managed_weellm", "sglang_diffusion", "vllm_omni"]
    base_url: StrictStr
    allow_remote_endpoint: StrictBool
    service_api_key_file: StrictStr | None
    tls_ca_bundle_file: StrictStr | None
    identity: dict[StrictStr, StrictStr]
    extension_map: dict[StrictStr, StrictStr]
    server_fixed_fields: tuple[
        Literal["num_inference_steps", "true_cfg_scale", "negative_prompt", "seed", "precision"],
        ...,
    ]
    request: GenerationSettings | FluxGenerationSettings
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_concurrent_requests: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)
    max_candidate_bytes: StrictInt = Field(ge=1)
    # Optional ``reference_generation`` capability of the Images Edit endpoint (R3
    # GEN-WIRE). Absent or disabled means the capability is not advertised; it is outside
    # ``deployment()`` so the text-generation qualification bytes do not change.
    reference_generation: ReferenceGenerationClientSettings | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @model_validator(mode="before")
    @classmethod
    def refuse_endpoint_list_input(cls, value: object) -> object:
        # The URL is bound into the generation evidence (``deployment()``): one URL only.
        return refuse_endpoint_list(value, label="generation client")

    @model_validator(mode="after")
    def endpoint(self) -> Self:
        url = urlsplit(self.base_url)
        _ = url.port  # Validate the configured port before any SDK/network work.
        # The project-wide judge: a canonical loopback IP literal only (``localhost`` is a DNS
        # name, mapped and scoped IPv6 are not canonical).
        loopback = endpoint_is_loopback(self.base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.path.rstrip("/") != "/v1"
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or (
                not loopback
                and (
                    url.scheme != "https"
                    or not self.allow_remote_endpoint
                    or self.service_api_key_file is None
                )
            )
            or (self.allow_remote_endpoint is False and not loopback)
        ):
            raise ValueError("generation endpoint security invalid")
        validate_ca_bundle_setting(
            self.tls_ca_bundle_file, base_url=self.base_url, label="generation"
        )
        if self.service_api_key_file is not None:
            from pathlib import PurePosixPath

            p = PurePosixPath(self.service_api_key_file.replace("\\", "/"))
            if len(p.parts) != 2 or p.parts[0] != ".secrets" or p.parts[1] in {".", ".."}:
                raise ValueError("generation credential must be a direct project secret child")
        if set(self.identity) != {"provider_id", "model", "model_revision", "runtime_revision"}:
            raise ValueError("generation identity incomplete")
        for value in self.identity.values():
            validate_openai_model_identifier(value, max_length=256)
        fixed = set(self.server_fixed_fields)
        if len(fixed) != len(self.server_fixed_fields) or fixed & set(self.extension_map):
            raise ValueError("generation fixed fields overlap mappings or repeat")
        if self.runtime == "managed_weellm" and fixed:
            raise ValueError("managed generation fields are request controlled")
        if not set(self.extension_map).issubset(EXTENSION_FIELDS) or len(
            set(self.extension_map.values())
        ) != len(self.extension_map):
            raise ValueError("generation extension mapping invalid")
        if any(
            value
            not in {
                "num_inference_steps",
                "true_cfg_scale",
                "negative_prompt",
                "seed",
                "precision",
                "steps",
                "guidance_scale",
            }
            for value in self.extension_map.values()
        ):
            raise ValueError("generation extension alias unknown")
        if (self.runtime == "managed_weellm") != (self.request.encoding is not None):
            raise ValueError("encoder settings belong only to the managed runtime")
        if self.runtime == "managed_weellm" and self.extension_map != {
            key: key for key in EXTENSION_FIELDS
        }:
            raise ValueError("managed generation mapping differs from implemented protocol")
        if (
            self.reference_generation is not None
            and self.reference_generation.enabled
            and self.request.mode == "disabled"
        ):
            raise ValueError("reference generation requires an enabled generation policy")
        return self

    def deployment(self) -> dict[str, Any]:
        # Bind every transport/limit/mapping choice. Exclude evidence reference itself.
        values = self.model_dump(mode="json", exclude={"request", "reference_generation"})
        return {"client_sha256": json_digest(values)}


class AsyncImageGenerationClient:
    """Bounded concurrent admission, one total deadline and explicit owned close.

    Test transport injection is at the runtime/SDK boundary only. Production uses the
    installed OpenAI SDK's raw streaming-response API to bound bytes before JSON parsing.
    """

    def __init__(
        self,
        settings: GenerationClientSettings,
        root: Path,
        credential_provider: Any,
        *,
        transport: Any = None,
        ca_bundle: Path | None = None,
    ) -> None:
        self._enhancer: Any = None
        self._settings, self.root = settings.model_copy(deep=True), root
        settings = self._settings
        self._evidence = require_generation_evidence(
            root, settings.request, settings.identity, deployment=settings.deployment()
        )
        self._transport = transport
        self._client: Any = None
        self._condition = asyncio.Condition()
        self._close_lock = asyncio.Lock()
        self._close_done = False
        self._close_task: asyncio.Task[None] | None = None
        self._closed = False
        self._active = 0
        self._idle = asyncio.Event()
        self._idle.set()
        if transport is None:
            import openai

            if openai.__version__ != "3.13.0":
                raise GenerationError("unsupported_sdk", 503)
            reject_ambient_openai_configuration()
            import httpx2

            from .openai_images_editor import _load_validated_credential

            credential = _load_validated_credential(credential_provider)
            boundary = _bounded_async_transport(
                httpx2,
                httpx2.AsyncHTTPTransport(verify=client_verify(ca_bundle), trust_env=False),
                credential,
                settings.max_response_bytes,
            )
            self._client = openai.AsyncOpenAI(
                api_key=credential,
                admin_api_key="",
                organization="",
                project="",
                webhook_secret="",
                base_url=settings.base_url,
                max_retries=0,
                timeout=bounded_wait(settings.request_timeout_seconds),
                default_headers={"Accept-Encoding": "identity"},
                default_query={},
                http_client=openai.DefaultAsyncHttpxClient(
                    follow_redirects=False, trust_env=False, transport=boundary
                ),
            )

    @property
    def settings(self) -> GenerationClientSettings:
        """Expose a detached view; qualification binds the owned construction snapshot."""
        return self._settings.model_copy(deep=True)

    @classmethod
    def from_resolved(
        cls,
        resolved: Any,
        *,
        generator_id: str | None = None,
        managed_clients: Any = None,
        with_enhancer: bool = True,
    ) -> AsyncImageGenerationClient:
        """Build the client of one registered generator (the profile default when unnamed).

        An unknown or disabled id is refused and never rerouted to another generator.
        ``with_enhancer`` False builds the plain transport the generation pipeline uses: it
        enhances the prompt itself, once per job, so a second embedded enhancer would
        enhance twice (and the embedded one refuses a generation-pipeline enhancer).
        """

        from .config import (
            ResolvedRuntimeSettings,
            outbound_ca_forbidden_secret_root,
            project_service_secret_loader,
        )
        from .generation_registry import GeneratorSettings
        from .qwen_client import ProjectSecretCredentialProvider

        if (
            not isinstance(resolved, ResolvedRuntimeSettings)
            or resolved.settings.generation_pipeline is None
        ):
            raise GenerationError("generation_not_configured", 503)
        _, generator = resolved.settings.generation_pipeline.select_generator(generator_id)
        if not isinstance(generator, GeneratorSettings):
            # A cloud Gemini generator has its own client (``gemini_generator``).
            raise GenerationError("generator_kind_mismatch", 400)
        settings = generator.client
        assert settings is not None  # An enabled generator always defines its client.
        loader = project_service_secret_loader(resolved)
        credential = (
            (lambda: "loopback-generation-placeholder")
            if settings.service_api_key_file is None
            else ProjectSecretCredentialProvider(loader, settings.service_api_key_file, resolved)
        )
        ca = resolve_ca_bundle(
            resolved.project_paths,
            settings.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
        client = cls(settings, resolved.project_paths.root, credential, ca_bundle=ca)
        if with_enhancer and resolved.settings.vlm is not None:
            from .prompt_enhancement import PromptEnhancer

            client._enhancer = PromptEnhancer.from_resolved(
                resolved, managed_clients=managed_clients
            )
        return client

    @property
    def enhancement_mode(self) -> str:
        """The configured R-188 mode; a request can never change it."""

        return "off" if self._enhancer is None else str(self._enhancer.mode)

    def _validate_before_admission(
        self, prompt: str, enhanced_prompt: str | None, fields: dict[str, Any]
    ) -> None:
        """Refuse an invalid request before it can take a slot or cause a 429."""

        if self._enhancer is not None and self._enhancer.generation_pipeline:
            # Admission is never wider than execution: this client passes no generator
            # family, references or composer, which a generation-pipeline enhancer needs.
            raise GenerationError("enhancer_requires_generation_pipeline", 503)
        mode = self.enhancement_mode
        if enhanced_prompt is not None and mode != "caller_supplied":
            # R-188: never silently ignored; the refusal names the configured mode.
            raise GenerationError(
                f"enhanced_prompt_refused_mode_{mode}", 400, param="enhanced_prompt"
            )
        raw = {"prompt": prompt, **fields}
        if enhanced_prompt is not None:
            raw["enhanced_prompt"] = enhanced_prompt
        normalize_generation(raw, self._settings.request, request_id="admission-check")
        if "model" in fields and fields["model"] != self._settings.identity["model"]:
            raise GenerationError("model_mismatch")
        if self._settings.request.mode == "disabled":
            raise GenerationError("generation_disabled", 503)

    async def generate(
        self,
        prompt: str,
        *,
        enhanced_prompt: str | None = None,
        original_ledger: Any = None,
        generator_prompt_budget: Any = None,
        original_prompt_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
        escalation_job_id: str | None = None,
        **fields: Any,
    ) -> dict[str, Any]:
        """``escalation_job_id`` is the generation job's id, shared by every escalating role.

        An enhancer with Claude escalation (decision 236) refuses a call without it.
        """
        self._validate_before_admission(prompt, enhanced_prompt, fields)
        deadline = asyncio.get_running_loop().time() + self._settings.request_timeout_seconds
        cancellation = threading.Event()
        async with self._condition:
            if self._closed:
                raise GenerationError("client_closed", 503)
            if self._active >= self._settings.max_concurrent_requests:
                raise GenerationError("overloaded", 429)
            self._active += 1
            self._idle.clear()
        try:
            async with asyncio.timeout_at(deadline):
                from contextlib import nullcontext

                from .model_text_reader import bound_model_text_job, model_text_session_bound
                from .reader_judges import READER_REQUEST_ALLOW_CLOUD

                loop = asyncio.get_running_loop()
                scope = (
                    nullcontext()
                    if model_text_session_bound()
                    else bound_model_text_job(
                        request_id=escalation_job_id or uuid4().hex,
                        request_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                        allow_cloud=READER_REQUEST_ALLOW_CLOUD.get() is True,
                        cancelled=cancellation.is_set,
                        remaining_seconds=lambda: deadline - loop.time(),
                        replay=False,
                        mode="generate",
                    )
                )
                with scope:
                    return await self._generate_admitted(
                        prompt,
                        enhanced_prompt=enhanced_prompt,
                        original_ledger=original_ledger,
                        generator_prompt_budget=generator_prompt_budget,
                        original_prompt_format=original_prompt_format,
                        escalation_job_id=escalation_job_id,
                        deadline=deadline,
                        **fields,
                    )
        except asyncio.CancelledError:
            cancellation.set()
            raise
        except TimeoutError:
            raise GenerationError("deadline_exceeded", 504) from None
        finally:
            self._active -= 1
            if self._active == 0:
                self._idle.set()

    async def _generate_admitted(
        self,
        prompt: str,
        *,
        enhanced_prompt: str | None = None,
        original_ledger: Any = None,
        generator_prompt_budget: Any = None,
        original_prompt_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
        escalation_job_id: str | None = None,
        deadline: float,
        **fields: Any,
    ) -> dict[str, Any]:
        enhancement_lineage = None
        if self._enhancer is not None:
            from .model_text_reader import (
                ModelTextReadingError,
                current_model_text_session,
                model_text_session_bound,
            )

            allow_cloud = False
            if model_text_session_bound():
                try:
                    session = current_model_text_session()
                except ModelTextReadingError:
                    pass
                else:
                    allow_cloud = (
                        session.allow_cloud
                        and session.request_sha256 == hashlib.sha256(prompt.encode()).hexdigest()
                        and (escalation_job_id is None or session.request_id == escalation_job_id)
                    )
            # The configured mode alone decides; the enhancer records mode, origin and
            # both prompt hashes, and any failed check leaves the plain prompt.
            enhancement = await self._enhancer.enhance(
                prompt,
                supplied=enhanced_prompt,
                ledger=original_ledger,
                budget=generator_prompt_budget,
                generator_identity=self._settings.identity,
                generator_limit=self._settings.request.max_prompt_tokens,
                request_id=uuid4().hex,
                original_format=original_prompt_format,
                escalation_job_id=escalation_job_id,
                allow_cloud=allow_cloud,
            )
            enhanced_prompt = enhancement.enhanced_prompt
            enhancement_lineage = enhancement.lineage
        elif enhanced_prompt is not None:
            raise GenerationError("enhanced_prompt_refused_mode_off", 400, param="enhanced_prompt")
        raw = {"prompt": prompt, **fields}
        if enhanced_prompt is not None:
            raw["enhanced_prompt"] = enhanced_prompt
        request = normalize_generation(raw, self._settings.request, request_id=uuid4().hex)
        if "model" in fields and fields["model"] != self._settings.identity["model"]:
            raise GenerationError("model_mismatch")
        if self._settings.request.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        # Re-read immutable qualification before each transport handoff.
        evidence = None
        evidence_timed_out = False
        try:
            async with asyncio.timeout_at(deadline):
                evidence = await asyncio.to_thread(
                    recheck_generation_evidence, self.root, self._settings.request, self._evidence
                )
        except TimeoutError:
            evidence_timed_out = True
        if evidence_timed_out:
            raise GenerationError("deadline_exceeded", 504)
        supported = (
            set(evidence["supported_fields"])
            if evidence
            else set(EXTENSION_FIELDS)
            | {"model", "prompt", "size", "n", "output_format", "response_format"}
        )
        fixed = set(self._settings.server_fixed_fields)
        # A fixed field's exact effective value is in the qualification-bound policy.
        changed_fixed = {
            key for key in fixed if getattr(request, key) != getattr(self._settings.request, key)
        }
        active = {
            key for key in EXTENSION_FIELDS if key in fields or getattr(request, key) is not None
        }
        request_fields = active - fixed
        missing = (
            changed_fixed
            | (request_fields - set(self._settings.extension_map))
            | (request_fields - supported)
        )
        missing |= {"model", "prompt", "size", "n", "output_format", "response_format"} - supported
        if (
            enhanced_prompt is not None
            and self._settings.runtime == "managed_weellm"
            and evidence is not None
            and "enhanced_prompt" not in supported
        ):
            missing.add("enhanced_prompt")
        if missing:
            raise GenerationError("runtime_field_unsupported", param=sorted(missing)[0])
        body = {
            "prompt": request.prompt,
            "model": self._settings.identity["model"],
            "size": request.size,
            "n": request.n,
            "output_format": request.output_format,
            "response_format": "b64_json",
        }
        extension = {
            self._settings.extension_map[key]: getattr(request, key) for key in request_fields
        }
        if self._settings.runtime == "managed_weellm":
            body["prompt"] = prompt
            if enhanced_prompt is not None:
                extension["enhanced_prompt"] = enhanced_prompt
        failure: str | None = None
        failure_status = 502
        failure_param: str | None = None
        try:
            async with asyncio.timeout_at(deadline):
                if self._transport is not None:
                    pending = self._transport.generate(**body, extra_body=extension)
                    try:
                        response = await pending
                    finally:
                        observe_generation_dispatch(())
                    data = (
                        response
                        if isinstance(response, bytes)
                        else json.dumps(response, allow_nan=False).encode()
                    )
                else:
                    chunks = bytearray()
                    stream = self._client.images.with_streaming_response.generate(
                        **body, extra_body=extension
                    )
                    try:
                        async with stream as exchange:
                            async for chunk in exchange.iter_bytes():
                                if len(chunks) + len(chunk) > self._settings.max_response_bytes:
                                    raise GenerationError("response_too_large", 502)
                                chunks.extend(chunk)
                    finally:
                        observe_generation_dispatch(())
                    data = bytes(chunks)
                if len(data) > self._settings.max_response_bytes:
                    raise GenerationError("response_too_large", 502)
                decoded = strict_generation_json(data)
                if (
                    not isinstance(decoded, dict)
                    or type(decoded.get("created")) is not int
                    or decoded["created"] < 0
                    or not isinstance(decoded.get("data"), list)
                    or len(decoded["data"]) != request.n
                ):
                    raise GenerationError("invalid_output", 502)
                images = tuple(
                    decode_image(
                        row.get("b64_json"),
                        request,
                        max_bytes=self._settings.max_candidate_bytes,
                    )
                    for row in decoded["data"]
                    if isinstance(row, dict) and row.get("url") is None
                )
                if len(images) != request.n:
                    raise GenerationError("invalid_output", 502)
                if self._settings.runtime == "managed_weellm":
                    receipt = decoded.get("generation")
                    if not isinstance(receipt, dict):
                        raise GenerationError("generation_binding_mismatch", 502)
                    # Server owns the request ID; wire/effective settings remain client-bound.
                    server_request = request.model_copy(
                        update={"request_id": receipt.get("request_id")}
                    )
                    result = validate_json_bounded(
                        GenerationResult,
                        json.dumps(
                            {**receipt, "images": [row["b64_json"] for row in decoded["data"]]}
                        ),
                        max_depth=MAX_STORED_JSON_DEPTH,
                    )
                    result.validate_for(
                        server_request,
                        identity=self._settings.identity,
                        max_bytes=self._settings.max_candidate_bytes,
                    )
                    if isinstance(
                        self._settings.request, FluxGenerationSettings
                    ) and result.effective_seeds != tuple(
                        request.seed + i for i in range(request.n)
                    ):
                        raise GenerationError("generation_binding_mismatch", 502)
                delivery: dict[str, Any] = {
                    "request": request.model_dump(mode="json"),
                    "identity": dict(self._settings.identity),
                    "images": images,
                    "image_sha256s": tuple(hashlib.sha256(image).hexdigest() for image in images),
                    "qualified": evidence is not None,
                    "quality_acceptance": "not_evaluated",
                    "prompt_enhancement": enhancement_lineage,
                }
                # Include bounded validation and metadata hashing in the same deadline.
                if asyncio.get_running_loop().time() >= deadline:
                    raise GenerationError("deadline_exceeded", 504)
                return delivery
        except GenerationError:
            raise
        except TimeoutError:
            failure = "deadline_exceeded"
            failure_status = 504
        except Exception as error:
            # Only fixed, known API codes/field names survive an SDK status error.
            error_body = getattr(error, "body", None)
            status = getattr(error, "status_code", None)
            payload = error_body.get("error", error_body) if isinstance(error_body, dict) else None
            code = payload.get("code") if isinstance(payload, dict) else None
            param = payload.get("param") if isinstance(payload, dict) else None
            if (
                isinstance(code, str)
                and code in SERVER_ERROR_CODES
                and type(status) is int
                and 400 <= status <= 599
            ):
                failure = code
                failure_status = status
                failure_param = param if isinstance(param, str) else None
            else:
                failure = "generation_transport_failed"
        # Do not expose SDK exception/headers or credential-bearing traceback chaining.
        raise GenerationError(
            failure or "generation_transport_failed", failure_status, param=failure_param
        )

    async def close(self) -> None:
        async with self._close_lock:
            if self._close_done:
                return
            self._closed = True
            if self._close_task is None or self._close_task.done():
                self._close_task = asyncio.create_task(self._close_when_idle())
            close_task = self._close_task
        # A caller cancelling close cannot abandon the owned transport cleanup.
        await asyncio.shield(close_task)

    async def _close_when_idle(self) -> None:
        await self._idle.wait()
        failure = False
        if self._enhancer is not None:
            try:
                await self._enhancer.close()
            except Exception:
                failure = True
        try:
            if self._client is not None:
                await self._client.close()
            elif self._transport is not None and callable(getattr(self._transport, "close", None)):
                await self._transport.close()
        except Exception:
            failure = True
        if failure:
            raise GenerationError("client_cleanup_failed", 503)
        self._close_done = True

    async def __aenter__(self) -> AsyncImageGenerationClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()


def _bounded_async_transport(
    http: Any,
    inner: Any,
    credential: str,
    limit: int,
    *,
    codes: frozenset[str] = SERVER_ERROR_CODES,
) -> Any:
    """Bound every status before the SDK; mirror the Edit qualifier's response boundary.

    ``codes`` is the fixed error vocabulary kept from a server error body; the default is
    the text-generation vocabulary and the reference client passes its wider one.
    """
    import json

    from .image_generation import WIRE_FIELDS
    from .images_edit_qualification import (
        _credential_forms,
        _forwarded_headers,
        _success_body_problem,
        _transport_tracing_enabled,
    )

    forms = _credential_forms((credential,))

    class BoundaryTransport(http.AsyncBaseTransport):  # type: ignore[misc]
        async def handle_async_request(self, request: Any) -> Any:
            if _transport_tracing_enabled():
                raise http.TransportError("credential transport tracing is unsupported")
            response = None
            forwarded = None
            refusal = None
            try:
                response = await inner.handle_async_request(request)
                status = response.status_code
                headers = _forwarded_headers(response.headers, forms)
                if headers is None or 300 <= status < 400:
                    raise ValueError
                if any(
                    name == "content-encoding" and value.strip().lower() != "identity"
                    for name, value in headers
                ):
                    raise ValueError
                chunks = bytearray()
                async for chunk in response.aiter_raw():
                    if len(chunks) + len(chunk) > limit:
                        raise ValueError
                    chunks.extend(chunk)
                data = bytes(chunks)
                if _success_body_problem(data, limit, forms) is not None:
                    raise ValueError
                if status >= 400:
                    raw = strict_generation_json(data)
                    error = raw.get("error") if isinstance(raw, dict) else None
                    code = error.get("code") if isinstance(error, dict) else None
                    param = error.get("param") if isinstance(error, dict) else None
                    if not isinstance(code, str) or code not in codes:
                        code = "generation_transport_failed"
                    param = param if isinstance(param, str) and param in WIRE_FIELDS else None
                    data = json.dumps(
                        {
                            "error": {
                                "code": code,
                                "message": "Image generation refused",
                                "param": param,
                            }
                        }
                    ).encode()
                kept = [
                    (name, value)
                    for name, value in headers
                    if name not in {"content-length", "content-encoding"}
                ]
                forwarded = http.Response(status, headers=kept, stream=http.ByteStream(data))
            except Exception:
                refusal = "generation response refused"
            finally:
                if response is not None:
                    try:
                        await response.aclose()
                    except Exception:
                        refusal = "generation response cleanup failed"
            if refusal is not None:
                raise http.TransportError(refusal)
            return forwarded

        async def aclose(self) -> None:
            await inner.aclose()

    return BoundaryTransport()

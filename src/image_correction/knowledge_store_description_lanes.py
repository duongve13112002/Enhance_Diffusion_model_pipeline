"""Composition of the store description role with existing VLM transports and spend windows."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from typing import Any, Final, cast

from image_correction.claude_call_ledger import (
    read_capacity_snapshot,
    require_store_transfer_window,
)
from image_correction.claude_capabilities import load_capabilities
from image_correction.claude_client import ClaudeImage, ClaudeStageClient, ClaudeStageRequest
from image_correction.claude_runtime import claude_stage_client_from_settings
from image_correction.claude_usd_budget import ClaudeUsdCall, price_for, worst_case_cost
from image_correction.config import ResolvedRuntimeSettings
from image_correction.knowledge_curator_import import AssetSource, CuratorImportError
from image_correction.knowledge_declared_names_settings import StoreDescriptionSettings
from image_correction.knowledge_store_description import DescriptionCall
from image_correction.knowledge_store_description_run import (
    DescriptionCompletion,
    DescriptionSender,
)
from image_correction.knowledge_store_description_wire import (
    DESCRIPTION_PROTOCOL,
    DESCRIPTION_SYSTEM,
    DescriptionReply,
    description_picture_label,
)
from image_correction.openai_vlm_ledger import maximum_cost
from image_correction.openai_vlm_media import transfer_receipt
from image_correction.openai_vlm_provider import OpenAIVlmProvider, openai_provider_from_settings
from image_correction.qwen_client import (
    InlineImageAttachment,
    QwenClient,
    managed_qwen_client_pool_from_settings,
    qwen_client_from_settings,
)
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_backends import VlmBackendDefinition
from image_correction.vlm_provider_ids import (
    DESCRIBE_ROLE,
    PROVIDER_CLAUDE,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)
from image_correction.vlm_providers import (
    JobIdentity,
    ProviderBuild,
    ProviderImage,
    ProviderRequest,
    StageBinding,
)
from image_correction.vlm_selection import role_settings

# The local inline transport reads the existing audit profile's inference bounds.
_LOCAL_TRANSPORT_STAGE: Final = "audit"
_OPENAI_STAGE = StageBinding(DESCRIBE_ROLE, "generate")


def description_transport_reply_limit(
    resolved: ResolvedRuntimeSettings, backend: VlmBackendDefinition
) -> int:
    """Read the response byte ceiling of the same transport that will send the call."""
    if backend.provider == PROVIDER_LOCAL:
        bound = role_settings(resolved, _LOCAL_TRANSPORT_STAGE, backend_role=DESCRIBE_ROLE)
        return cast(int, bound.settings.require_vision().max_response_bytes)
    if backend.provider == PROVIDER_CLAUDE:
        claude = resolved.settings.claude
        assert claude is not None
        return claude.max_response_bytes
    openai = resolved.settings.openai_vlm
    assert openai is not None
    return openai.max_response_bytes


def maximum_description_usd(
    resolved: ResolvedRuntimeSettings, backend: VlmBackendDefinition, call_count: int
) -> str:
    """Quote an upper bound using the same pricing functions as the spend ledgers."""
    if call_count == 0 or backend.provider == PROVIDER_LOCAL:
        return "0"
    if backend.provider == PROVIDER_CLAUDE:
        settings = resolved.settings.claude
        assert settings is not None
        capability = load_capabilities(resolved.project_paths, settings)
        price = price_for(settings.escalation.budget.usd, settings.model_id)
        bound = ClaudeUsdCall(
            settings.model_id,
            capability.max_input_tokens - settings.max_output_tokens,
            settings.max_output_tokens,
            settings.inference_geo == "us",
            settings.attempts_per_call,
        )
        per_call = max(
            worst_case_cost(price, bound),
            worst_case_cost(price.model_copy(update={"long_prompt": None}), bound),
        )
    else:
        openai = resolved.settings.openai_vlm
        assert openai is not None
        per_call = maximum_cost(openai, openai.max_output_tokens)
    total = call_count * per_call
    with localcontext(rounding=ROUND_CEILING):
        return str(Decimal(total.numerator) / Decimal(total.denominator))


def _media(
    call: DescriptionCall, sources: Mapping[str, AssetSource]
) -> list[tuple[AssetSource, bytes]]:
    images = []
    for picture in call.pictures:
        source = sources[picture.sha256]
        data = source.read()
        if (
            source.raster is None
            or source.raster.media_type != source.content_type
            or len(data) != picture.size
            or sha256(data).hexdigest() != picture.sha256
        ):
            raise CuratorImportError("description picture bytes differ from the approved schedule")
        images.append((source, data))
    return images


def _completion(
    provider: str, model: str, content: str, request_sha256: str | None, reply_sha256: str
) -> DescriptionCompletion:
    return DescriptionCompletion(
        provider=provider,
        model=model,
        request_sha256=request_sha256,
        reply_sha256=reply_sha256,
        content=content,
    )


@dataclass(frozen=True, slots=True)
class LocalDescriptionSender:
    client: QwenClient
    model: str
    timeout: float

    def preflight(
        self, calls: Sequence[DescriptionCall], sources: Mapping[str, AssetSource]
    ) -> None:
        for call in calls:
            _media(call, sources)

    def send(
        self, call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> DescriptionCompletion:
        images = []
        for source, data in _media(call, sources):
            assert source.raster is not None
            images.append(
                InlineImageAttachment(
                    description_picture_label(source.sha256),
                    source.sha256,
                    source.sha256,
                    source.content_type,
                    source.raster.width,
                    source.raster.height,
                    data,
                )
            )
        result = self.client.request_inline_completion(
            system_text=DESCRIPTION_SYSTEM,
            user_text=call.user_text(),
            images=images,
            owner_run_id=call_id,
            stage=DESCRIPTION_PROTOCOL,
            response_schema=DescriptionReply.model_json_schema(),
            timeout_seconds=self.timeout,
        )
        if result.model_identity != self.model or result.finish_reason != "stop":
            raise CuratorImportError("local description model or finish reason refused")
        return _completion(
            PROVIDER_LOCAL, self.model, result.content, result.request_sha256, result.sha256
        )


@dataclass(frozen=True, slots=True)
class ClaudeDescriptionSender:
    client: ClaudeStageClient
    resolved: ResolvedRuntimeSettings
    timeout: float

    def _request(
        self, call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> ClaudeStageRequest:
        images = []
        for source, data in _media(call, sources):
            assert source.raster is not None
            images.append(
                ClaudeImage(
                    description_picture_label(source.sha256),
                    source.sha256,
                    source.content_type,
                    source.raster.width,
                    source.raster.height,
                    source.sha256,
                    data,
                )
            )
        return ClaudeStageRequest(
            "reader",
            call_id,
            DESCRIPTION_PROTOCOL,
            DESCRIPTION_SYSTEM,
            call.user_text(),
            DescriptionReply.model_json_schema(),
            tuple(images),
        )

    def preflight(
        self, calls: Sequence[DescriptionCall], sources: Mapping[str, AssetSource]
    ) -> None:
        paths = self.resolved.project_paths
        self.client.require_description_credential()
        settings = self.client.settings
        budget = settings.escalation.budget
        price = price_for(budget.usd, settings.model_id)
        amounts = []
        for call in calls:
            _, receipt = self.client.prepare(self._request(call, call.sha256, sources))
            tokens = receipt["input_tokens_upper_bound"]
            if type(tokens) is not int or tokens < 1:
                raise CuratorImportError("Claude description has no input price bound")
            amounts.append(worst_case_cost(price, self.client.usd_call(tokens)))
        require_store_transfer_window(paths, settings.ledger, attempts=len(calls))
        status = read_capacity_snapshot(
            paths, settings.ledger, budget=budget, unpriced_call_cost=max(amounts)
        ).usd
        total = sum(amounts, Fraction())
        if (
            status is None
            or status.refusal is not None
            or (status.remaining is not None and total > status.remaining)
            or (status.allowance is not None and status.today_spend + total > status.allowance)
        ):
            raise CuratorImportError("Claude description schedule exceeds the USD budget")

    def send(
        self, call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> DescriptionCompletion:
        async def complete() -> DescriptionCompletion:
            response = await self.client.complete(
                self._request(call, call_id, sources),
                DescriptionReply.model_validate,
                deadline=asyncio.get_running_loop().time() + self.timeout,
            )
            if response.request_sha256 is None:
                raise CuratorImportError("Claude description reply lacks a request digest")
            return _completion(
                PROVIDER_CLAUDE,
                self.client.settings.model_id,
                response.content,
                response.request_sha256,
                response.sha256,
            )

        return asyncio.run(complete())


@dataclass(frozen=True, slots=True)
class OpenAIDescriptionSender:
    client: OpenAIVlmProvider
    timeout: float

    @staticmethod
    def _request(
        call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> ProviderRequest:
        images = tuple(
            ProviderImage(description_picture_label(source.sha256), source.content_type, data)
            for source, data in _media(call, sources)
        )
        receipts = tuple(transfer_receipt(index, image) for index, image in enumerate(images))
        return ProviderRequest(
            call_id,
            DESCRIPTION_PROTOCOL,
            DESCRIPTION_SYSTEM,
            call.user_text(),
            DescriptionReply.model_json_schema(),
            images,
            identity=JobIdentity(_OPENAI_STAGE, call.sha256, receipts),
        )

    @classmethod
    def grant_rows(
        cls, calls: Sequence[DescriptionCall], sources: Mapping[str, AssetSource]
    ) -> list[dict[str, Any]]:
        """Expose the exact static picture grants needed by the existing OpenAI ledger."""
        rows = []
        for call in calls:
            request = cls._request(call, call.sha256, sources)
            assert request.identity is not None
            rows.append(
                {
                    "mode": _OPENAI_STAGE.mode,
                    "original_sha256": call.sha256,
                    "roles": [DESCRIBE_ROLE],
                    "parent": None,
                    "transfers": [
                        {"role": DESCRIBE_ROLE, "receipts": request.identity.source_receipts}
                    ],
                }
            )
        return rows

    def preflight(
        self, calls: Sequence[DescriptionCall], sources: Mapping[str, AssetSource]
    ) -> None:
        self.client.require_description_batch(
            [self._request(call, call.sha256, sources) for call in calls]
        )

    def send(
        self, call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> DescriptionCompletion:
        async def complete() -> DescriptionCompletion:
            request = self._request(call, call_id, sources)
            refused = self.client.admission_refusal(
                allow_cloud=True, original_prompt_sha256=call.sha256
            )
            if refused is not None:
                raise CuratorImportError("OpenAI description job is unregistered")
            identity = self.client.bind_transfers(job_id=call_id, produced={})
            if request.identity != identity:
                raise CuratorImportError(
                    "OpenAI description picture grant differs from the schedule"
                )
            reply = await self.client.complete(
                replace(request, identity=identity),
                DescriptionReply.model_validate,
                job_id=call_id,
                deadline=asyncio.get_running_loop().time() + self.timeout,
                role_cap=None,
                seen=ReplyCapture(),
                send_once=True,
            )
            if not reply.identity_verified or reply.request_sha256 is None:
                raise CuratorImportError("OpenAI description model or request identity unverified")
            return _completion(
                PROVIDER_OPENAI,
                self.client.model_id,
                reply.content,
                reply.request_sha256,
                reply.sha256,
            )

        return asyncio.run(complete())


@contextmanager
def open_description_sender(
    resolved: ResolvedRuntimeSettings,
    backend: VlmBackendDefinition,
    settings: StoreDescriptionSettings,
) -> Iterator[DescriptionSender]:
    timeout = settings.timeout_seconds
    if backend.provider == PROVIDER_LOCAL:
        bound = role_settings(resolved, _LOCAL_TRANSPORT_STAGE, backend_role=DESCRIBE_ROLE)
        if bound.settings.require_vision().deployment_mode == "managed_local":
            pool = managed_qwen_client_pool_from_settings(
                resolved, stage=_LOCAL_TRANSPORT_STAGE, backend_role=DESCRIBE_ROLE
            )
            try:
                with pool.lease(stage=_LOCAL_TRANSPORT_STAGE, backend_role=DESCRIBE_ROLE) as client:
                    yield LocalDescriptionSender(client, backend.model_id, timeout)
            finally:
                pool.stop()
        else:
            with qwen_client_from_settings(
                resolved, stage=_LOCAL_TRANSPORT_STAGE, backend_role=DESCRIBE_ROLE
            ) as client:
                yield LocalDescriptionSender(client, backend.model_id, timeout)
    elif backend.provider == PROVIDER_CLAUDE:
        claude = resolved.settings.claude
        if (
            claude is None
            or claude.sdk_max_retries != 0
            or claude.ledger.reader_window is None
            or claude.escalation.primary_vlm_arm.standalone
        ):
            raise CuratorImportError(
                "Claude description requires a named reader budget with zero retries"
            )
        require_store_transfer_window(resolved.project_paths, claude.ledger, attempts=1)
        yield ClaudeDescriptionSender(
            claude_stage_client_from_settings(resolved), resolved, timeout
        )
    elif backend.provider == PROVIDER_OPENAI:
        settings_openai = resolved.settings.openai_vlm
        if settings_openai is None or settings_openai.max_retries != 0:
            raise CuratorImportError("OpenAI description requires a role budget with zero retries")
        build = ProviderBuild(
            model_id=backend.model_id,
            call_prefix=DESCRIPTION_PROTOCOL,
            arm_role=DESCRIBE_ROLE,
            backend_role=DESCRIBE_ROLE,
            stage_identity=_OPENAI_STAGE,
            window_key=settings_openai.window.authorizing_decision,
        )
        yield OpenAIDescriptionSender(openai_provider_from_settings(resolved, build), timeout)
    else:
        raise CuratorImportError("store description provider has no supported lane")

"""Optional hosted Gemini text-to-image generator (R3 GEN-GEMINI, R-223, N078 3.6).

Fail-closed invariants (allowlists, not denylists):

1. Nothing leaves the host unless ``policy.allow_cloud`` is true and the registry entry is
   enabled: construction refuses with ``cloud_not_allowed`` / ``generator_disabled``.
2. Every provider call first reserves a slot in the generator's own durable ledger; an
   exhausted ``max_calls_total`` or ``max_calls_per_job`` fails the whole request with
   ``cloud_budget_exhausted`` before the call and never falls back to another generator.
3. A retrieved reference is sent only when ``cloud_references`` is ``rights_checked`` and its
   frozen rights grant cloud transfer (``may_send_to_cloud``), outlast the call and stay inside
   the configured count and byte bounds. Every offered reference gets exactly one recorded
   outcome (sent or withheld, with its hash) in the delivery lineage.
4. The prompt must stay consistent with the images the model sees: a prompt that names an
   image index beyond the images actually sent, or any index while a reference was withheld,
   is refused (indexes would point at the wrong picture).

The caller owns prompt composition (enhancement, roster text); this module sends the final
text after the ordered image blocks. The credential is loaded only through the project
``SecretLoader`` and is never logged or placed in an error.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException

from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_editor import (
    _NEXTGEN_ZERO_RETRY_ATTEMPTS,
    GEMINI_RUNTIME_REVISION,
    GeminiClientCleanupError,
    GeminiClientFactory,
    _close_client,
    _field,
    _gemini_api_failure_reason,
    _GeminiClient,
    _is_safe_retry_status,
    _iter_image_blocks,
    _response_has_error,
    _safe_provider_response_id,
)
from image_correction.generation_registry import (
    GEMINI_GENERATOR_MODEL,
    GeminiGeneratorSettings,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.knowledge_auto_bundles import AutoBundleRights, may_send_to_cloud
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.references import RightsAction, RightsDecision, RightsPolicy
from image_correction.resources import wait_non_abandonable_task
from image_correction.secrets import SecretLoader, SecretLoadError

# Artifact-bound identity of the hosted model in delivery lineage (the editor's identity).
GEMINI_GENERATOR_PROVIDER_ID: Literal["gemini"] = "gemini"
GEMINI_GENERATOR_MODEL_REVISION: Literal["gemini-3.1-flash-lite-image-hosted"] = (
    "gemini-3.1-flash-lite-image-hosted"
)
# Protocol-bound: the only image media type the Interactions image response format offers
# (``ImageResponseFormatMimeType`` in google-genai 2.23.0).
GEMINI_OUTPUT_MIME_TYPE: Literal["image/jpeg"] = "image/jpeg"
# Protocol-bound: grammar of the caller's job id, which seeds the idempotent ledger keys.
_JOB_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}")
_REFERENCE_ID_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,256}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_REFERENCE_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
# Protocol-bound parser bound of one prompt (a request body bound, not a quality choice).
MAX_PROMPT_CHARACTERS = 65_536


class GeminiGeneratorError(RuntimeError):
    """A fixed, payload-free refusal or failure of the Gemini generator.

    ``reason`` is a fixed code (never provider text); ``status`` is ``refused`` before any
    provider call and ``failed`` after the first reservation.
    """

    def __init__(self, reason: str, *, status: Literal["refused", "failed"] = "refused") -> None:
        super().__init__(reason)
        self.reason, self.status = reason, status


@dataclass(frozen=True, slots=True)
class GeminiReference:
    """One retrieved reference offered to the generator, with its frozen rights."""

    reference_id: str
    data: bytes
    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    sha256: str
    rights: AutoBundleRights

    def __post_init__(self) -> None:
        if (
            not isinstance(self.reference_id, str)
            or _REFERENCE_ID_PATTERN.fullmatch(self.reference_id) is None
            or not isinstance(self.data, bytes)
            or not self.data
            or self.media_type not in _REFERENCE_MEDIA_TYPES
            or not isinstance(self.sha256, str)
            or _SHA256_PATTERN.fullmatch(self.sha256) is None
            or hashlib.sha256(self.data).hexdigest() != self.sha256
            or not isinstance(self.rights, AutoBundleRights)
        ):
            raise GeminiGeneratorError("gemini_reference_invalid")


class GeminiGenerator:
    """Generate images with the hosted Gemini model: bounded, ledgered, no fallback."""

    def __init__(
        self,
        settings: GeminiGeneratorSettings,
        secret_loader: SecretLoader,
        call_ledger: GeminiCallLedger,
        *,
        allow_cloud: bool,
        client_factory: GeminiClientFactory | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(settings, GeminiGeneratorSettings):
            raise TypeError("settings must be GeminiGeneratorSettings")
        if not isinstance(call_ledger, GeminiCallLedger):
            raise TypeError("call_ledger must be GeminiCallLedger")
        if allow_cloud is not True:
            raise GeminiGeneratorError("cloud_not_allowed")
        if not settings.enabled:
            raise GeminiGeneratorError("generator_disabled")
        if settings.model != GEMINI_GENERATOR_MODEL:
            raise GeminiGeneratorError("gemini_model_unsupported")
        # The ledger's generation ceiling is the approved total budget; a larger ceiling
        # would let a stale ledger file outspend the configuration.
        if call_ledger.limit_for(GeminiCallRole.GENERATION) != settings.max_calls_total:
            raise GeminiGeneratorError("gemini_ledger_budget_mismatch")
        self._settings = settings
        self._secret_loader = secret_loader
        self._ledger = call_ledger
        self._client_factory = client_factory or cast(GeminiClientFactory, genai.Client)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_requests)

    def __repr__(self) -> str:
        return (
            f"GeminiGenerator(model={self._settings.model!r}, "
            f"cloud_references={self._settings.cloud_references!r}, ledger=<redacted>)"
        )

    @classmethod
    def from_resolved(
        cls,
        resolved: Any,
        *,
        generator_id: str | None = None,
        secret_loader: SecretLoader | None = None,
        client_factory: GeminiClientFactory | None = None,
    ) -> GeminiGenerator:
        """Build the registered Gemini generator; unknown, disabled or other kinds refuse."""

        from .config import ResolvedRuntimeSettings
        from .image_generation import GenerationError

        if (
            not isinstance(resolved, ResolvedRuntimeSettings)
            or resolved.settings.generation_pipeline is None
        ):
            raise GeminiGeneratorError("generation_not_configured")
        try:
            _, generator = resolved.settings.generation_pipeline.select_generator(generator_id)
        except GenerationError as error:
            raise GeminiGeneratorError(error.code) from None
        if not isinstance(generator, GeminiGeneratorSettings):
            raise GeminiGeneratorError("generator_kind_mismatch")
        planner = resolved.settings.requirement_planner
        if planner is None:
            raise GeminiGeneratorError("gemini_ledger_policy_unavailable")
        if not resolved.settings.policy.allow_cloud:
            raise GeminiGeneratorError("cloud_not_allowed")
        ledger = GeminiCallLedger(
            resolved.project_paths.root,
            generator.call_ledger_path,
            sqlite_policy=planner.sqlite_policy,
            busy_timeout_ms=planner.gemini_ledger_busy_timeout_ms,
            generation_limit=generator.max_calls_total,
        )
        return cls(
            generator,
            secret_loader or SecretLoader(resolved.project_paths),
            ledger,
            allow_cloud=resolved.settings.policy.allow_cloud,
            client_factory=client_factory,
        )

    @property
    def identity(self) -> dict[str, str]:
        return {
            "provider_id": GEMINI_GENERATOR_PROVIDER_ID,
            "model": self._settings.model,
            "model_revision": GEMINI_GENERATOR_MODEL_REVISION,
            "runtime_revision": GEMINI_RUNTIME_REVISION,
        }

    def partition_references(
        self, references: Sequence[GeminiReference]
    ) -> tuple[tuple[GeminiReference, ...], tuple[dict[str, str], ...]]:
        """Split offered references into the ones that may be sent and withheld records.

        A caller composing a roster prompt calls this first, so the prompt names only the
        images that will be sent. ``generate`` applies the same partition again.
        """

        sent: list[GeminiReference] = []
        withheld: list[dict[str, str]] = []
        horizon = self._clock() + timedelta(seconds=self._settings.request_timeout_seconds)
        for reference in references:
            reason = self._withhold_reason(reference, horizon)
            if reason is None:
                sent.append(reference)
            else:
                withheld.append(
                    {
                        "reference_id": reference.reference_id,
                        "sha256": reference.sha256,
                        "reason": reason,
                    }
                )
        return tuple(sent), tuple(withheld)

    def _withhold_reason(self, reference: GeminiReference, horizon: datetime) -> str | None:
        if self._settings.cloud_references != "rights_checked":
            return "cloud_references_forbidden"
        rights = reference.rights
        # Rebuild the frozen policy from the bundle's grants so the one shared decision
        # function (``may_send_to_cloud``) judges it; an omitted grant stays denied.
        policy = RightsPolicy(
            policy_id=rights.policy_id,
            version_id=rights.version_id,
            permissions=dict.fromkeys(rights.granted_actions, RightsDecision.GRANTED),
            expires_at=rights.expires_at,
            cloud_retention_allowed=rights.cloud_retention_allowed,
        )
        if RightsAction.SEND_TO_CLOUD not in rights.granted_actions:
            return "cloud_rights_not_granted"
        if not may_send_to_cloud(policy, require_retention=self._settings.require_cloud_retention):
            return "cloud_retention_not_granted"
        # ``AutoBundleRights`` only holds timezone-aware expiries (it refuses a naive one).
        if rights.expires_at is not None and rights.expires_at <= horizon:
            return "rights_expiring"
        return None

    async def generate(
        self,
        prompt: str,
        *,
        job_id: str,
        n: int = 1,
        references: Sequence[GeminiReference] = (),
    ) -> dict[str, Any]:
        """Return ``n`` independent candidates (one provider call each) or raise.

        The result mirrors the OpenAI Images generator delivery (``request``, ``identity``,
        ``images``, ``image_sha256s``, ``qualified``, ``quality_acceptance``,
        ``prompt_enhancement``) and adds ``cloud``: the reference lineage and call receipts.
        All candidates must succeed; a failed call fails the request (no partial result and no
        other generator).
        """

        settings = self._settings
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > MAX_PROMPT_CHARACTERS
            or not isinstance(job_id, str)
            or _JOB_ID_PATTERN.fullmatch(job_id) is None
            or type(n) is not int
            or n < 1
        ):
            raise GeminiGeneratorError("gemini_request_invalid")
        if n > settings.max_calls_per_job:
            raise GeminiGeneratorError("cloud_budget_exhausted")
        sent, withheld = self.partition_references(tuple(references))
        if len(sent) > settings.max_reference_images:
            raise GeminiGeneratorError("gemini_reference_limit_exceeded")
        if (
            any(len(item.data) > settings.max_reference_image_bytes for item in sent)
            or sum(len(item.data) for item in sent) > settings.max_total_reference_bytes
        ):
            raise GeminiGeneratorError("gemini_reference_bytes_exceeded")
        indexes = prompt_image_indexes(prompt)
        if indexes and (withheld or max(indexes) > len(sent)):
            raise GeminiGeneratorError("gemini_prompt_references_mismatch")
        if sent and os.environ.get("GOOGLE_GENAI_DEBUG"):
            # The installed SDK logs the complete request body in this mode.
            raise GeminiGeneratorError("gemini_reference_logging_unsafe")
        if await self._ledger.used(GeminiCallRole.GENERATION) + n > self._ledger.limit_for(
            GeminiCallRole.GENERATION
        ):
            raise GeminiGeneratorError("cloud_budget_exhausted")
        try:
            loaded = self._secret_loader.load(settings.api_key_file)
        except SecretLoadError:
            raise GeminiGeneratorError("gemini_credential_unavailable") from None
        blocks = _input_blocks(prompt, sent)
        results = await asyncio.gather(
            *(
                self._one_call(loaded.value, blocks, f"gemini-generation:{job_id}:{index}")
                for index in range(n)
            ),
            return_exceptions=True,
        )
        for outcome in results:
            if isinstance(outcome, BaseException):
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
                if isinstance(outcome, GeminiGeneratorError):
                    raise outcome
                raise GeminiGeneratorError("gemini_request_failed", status="failed")
        calls = [cast(tuple[bytes, str | None], outcome) for outcome in results]
        images = tuple(image for image, _ in calls)
        digests = tuple(hashlib.sha256(image).hexdigest() for image in images)
        return {
            "request": {
                "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                "n": n,
                "model": settings.model,
                "image_size": settings.image_size,
                "aspect_ratio": settings.aspect_ratio,
                "output_format": "jpeg",
                "job_id": job_id,
            },
            "identity": self.identity,
            "images": images,
            "image_sha256s": digests,
            "qualified": False,
            "quality_acceptance": "not_evaluated",
            "prompt_enhancement": None,
            "cloud": {
                "provider_response_ids": tuple(response_id for _, response_id in calls),
                "cloud_references": {
                    "policy": settings.cloud_references,
                    "offered": len(references),
                    "sent": tuple(
                        {
                            "reference_id": item.reference_id,
                            "sha256": item.sha256,
                            "media_type": item.media_type,
                            "byte_count": len(item.data),
                            "rights_policy_id": item.rights.policy_id,
                            "rights_version_id": item.rights.version_id,
                            "rights_payload_sha256": item.rights.payload_sha256,
                        }
                        for item in sent
                    ),
                    "withheld": withheld,
                },
            },
        }

    async def _one_call(
        self, api_key: str, blocks: list[dict[str, Any]], logical_call_id: str
    ) -> tuple[bytes, str | None]:
        """One logical provider call: reserve, claim, dispatch, settle (never twice)."""

        settings = self._settings
        async with self._semaphore:
            reservation: GeminiCallReservation | None = None
            claimed = False
            outcome = "failed"
            try:
                reservation = await self._ledger.reserve(GeminiCallRole.GENERATION, logical_call_id)
                for attempt_index in range(settings.max_transport_attempts):
                    claimed = await self._ledger.claim_transport_attempt(
                        reservation, max_attempts=settings.max_transport_attempts
                    )
                    if not claimed:
                        raise GeminiGeneratorError("gemini_call_already_attempted", status="failed")
                    client: _GeminiClient | None = None
                    try:
                        client = self._client_factory(
                            api_key=api_key,
                            http_options=types.HttpOptions(
                                # SDK-internal retries stay off; retries are ledgered here.
                                retry_options=types.HttpRetryOptions(
                                    attempts=_NEXTGEN_ZERO_RETRY_ATTEMPTS
                                ),
                                client_args={"follow_redirects": False},
                                async_client_args={"follow_redirects": False},
                            ),
                        )
                        response = await client.aio.interactions.create(
                            **self._interaction_arguments(blocks)
                        )
                        image, response_id = self._parse_response(response)
                        outcome = "completed"
                        return image, response_id
                    except (genai_errors.APIError, nextgen_errors.APIError) as error:
                        reason = _gemini_api_failure_reason(error)
                        final = attempt_index + 1 >= settings.max_transport_attempts
                        if (
                            _is_safe_retry_status(error)
                            and not final
                            and await self._ledger.mark_retryable_failure(
                                reservation, "rate_limited"
                            )
                        ):
                            continue
                        outcome = "timed_out" if reason == "gemini_timeout_ambiguous" else "failed"
                        raise GeminiGeneratorError(reason, status="failed") from None
                    finally:
                        if client is not None:
                            await _close_client(client)
                raise GeminiGeneratorError("gemini_request_failed", status="failed")
            except GeminiBudgetExhaustedError:
                raise GeminiGeneratorError("cloud_budget_exhausted") from None
            except GeminiClientCleanupError:
                raise GeminiGeneratorError(
                    "gemini_client_cleanup_unverified", status="failed"
                ) from None
            except (TimeoutError, TimeoutException):
                outcome = "timed_out"
                raise GeminiGeneratorError("gemini_timeout_ambiguous", status="failed") from None
            except NetworkError:
                raise GeminiGeneratorError("gemini_connection_failed", status="failed") from None
            except asyncio.CancelledError:
                outcome = "cancelled"
                raise
            finally:
                if reservation is not None and claimed:
                    settlement = asyncio.create_task(self._ledger.settle(reservation, outcome))
                    await wait_non_abandonable_task(settlement)

    def _interaction_arguments(self, blocks: list[dict[str, Any]]) -> dict[str, Any]:
        """Keyword arguments of ``client.aio.interactions.create`` (google-genai 2.23.0)."""

        settings = self._settings
        image_format: dict[str, Any] = {
            "type": "image",
            "image_size": settings.image_size,
            "mime_type": GEMINI_OUTPUT_MIME_TYPE,
        }
        if settings.aspect_ratio is not None:
            image_format["aspect_ratio"] = settings.aspect_ratio
        return {
            "model": settings.model,
            "input": blocks,
            "response_format": image_format,
            "generation_config": {"thinking_level": settings.thinking_level},
            "background": False,
            "store": False,
            "stream": False,
            "timeout": settings.request_timeout_seconds,
        }

    def _parse_response(self, response: object) -> tuple[bytes, str | None]:
        status = _field(response, "status")
        if status != "completed" or _response_has_error(response):
            blocked = status in {"budget_exceeded", "requires_action", "failed"} or (
                _response_has_error(response)
            )
            raise GeminiGeneratorError(
                "gemini_provider_blocked" if blocked else "gemini_interaction_incomplete",
                status="failed",
            )
        image_blocks = _iter_image_blocks(response)
        if len(image_blocks) != 1:
            raise GeminiGeneratorError(
                "gemini_image_missing" if not image_blocks else "gemini_multiple_images",
                status="failed",
            )
        block = image_blocks[0]
        encoded = _field(block, "data")
        if _field(block, "uri") is not None:
            raise GeminiGeneratorError("gemini_inline_image_required", status="failed")
        if _field(block, "mime_type") != GEMINI_OUTPUT_MIME_TYPE:
            raise GeminiGeneratorError("gemini_image_mime_invalid", status="failed")
        if not isinstance(encoded, str) or not encoded:
            raise GeminiGeneratorError("gemini_image_data_invalid", status="failed")
        if len(encoded) > 4 * ((self._settings.max_candidate_bytes + 2) // 3):
            raise GeminiGeneratorError("gemini_image_size_invalid", status="failed")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise GeminiGeneratorError("gemini_image_data_invalid", status="failed") from None
        if not data or len(data) > self._settings.max_candidate_bytes:
            raise GeminiGeneratorError("gemini_image_size_invalid", status="failed")
        try:
            header = read_encoded_image_header(
                data, max_image_pixels=self._settings.max_output_pixels
            )
        except ValueError:
            raise GeminiGeneratorError("gemini_image_decode_invalid", status="failed") from None
        if header.media_type != GEMINI_OUTPUT_MIME_TYPE:
            raise GeminiGeneratorError("gemini_image_mime_invalid", status="failed")
        return data, _safe_provider_response_id(response)


def _input_blocks(prompt: str, references: Sequence[GeminiReference]) -> list[dict[str, Any]]:
    """Ordered inline image blocks, then the final text (the editor's block shapes)."""

    blocks: list[dict[str, Any]] = [
        {
            "type": "image",
            "data": base64.b64encode(item.data).decode("ascii"),
            "mime_type": item.media_type,
        }
        for item in references
    ]
    blocks.append({"type": "text", "text": prompt})
    return blocks

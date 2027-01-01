"""Mock-contract tests: the real Images Edit adapter and OpenAI SDK against loopback mocks.

Evidence class: ``mock_contract``. Every request crosses the real SDK multipart encoder
and a real loopback HTTP connection to a test-owned mock from
``tests/support/images_edit_mocks.py``. No real runtime, network, GPU or credential is
used; the API key is a dummy value owned by this module. Live qualification against a
real vLLM-Omni or SGLang Diffusion server remains ``not_run``.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

import pytest
from PIL import Image
from prompt_token_fakes import counter_for, fake_contract
from pydantic import ValidationError
from test_openai_images_editor import (
    edit_request,
    expected_reference_projection,
    image_payload,
    mask_payload,
    route_instruction,
    route_projection,
)

from image_correction.editor_contracts import (
    CanvasMode,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResultStatus,
    EditRequest,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
)
from image_correction.flux_reference_prompt import compile_flux_reference_instruction
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    OpenAIImagesEditCapabilityEvidence,
    OpenAIImagesEditConfig,
    _OfficialAsyncImagesEditTransport,
    openai_images_capabilities_from_config,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES
from image_correction.qwen_prompt_contract import (
    QWEN_PROMPT_MODEL_ID,
    QWEN_PROMPT_RUNTIME_REVISION,
    qwen_prompt_contract,
)
from tests.support.images_edit_mocks import (
    OPENAI_REFERENCE,
    SGLANG_DIFFUSION_QWEN_IMAGE_2_1,
    UNAUTHORIZED_BODY,
    UNAUTHORIZED_STATUS,
    UNCONFIRMED_ASSUMPTIONS,
    VLLM_OMNI_FLUX2_KLEIN,
    ImagesEditMockServer,
    MockFault,
    MockRuntimeProfile,
    paint_box_candidate,
    running_mock,
)

DUMMY_KEY = "test-owned-dummy-images-key"

# The approved Qwen descriptor. P3 still refuses the SGLang mapping with it, so these
# values never reach a tokenizer.
QWEN_TEST_CONTRACT = qwen_prompt_contract(max_prompt_tokens=2048, condition_resolution=1024)

# Per-runtime route identity used only by these tests; the example profiles carry the
# operator-facing values.
RUNTIMES: dict[str, dict[str, Any]] = {
    "vllm_omni": {
        "profile": VLLM_OMNI_FLUX2_KLEIN,
        "model": "flux.2-klein-4b",
        "model_variant": "flux2-klein-4b",
        "data_boundary": "self_hosted",
        "runtime_id": "vllm-omni",
        "runtime_revision": "v0.30.0rc1:59db6a4285e9086391efc85a6eff6030a6294878",
        "mask_encoding": "none",
        "max_reference_images": 3,
    },
    "sglang_diffusion": {
        "profile": SGLANG_DIFFUSION_QWEN_IMAGE_2_1,
        "model": "qwen-image-2.1",
        "model_variant": "qwen-image-2.1",
        "data_boundary": "self_hosted",
        "runtime_id": "sglang-diffusion",
        "runtime_revision": "main:f9c2791460b3",
        "mask_encoding": "none",
        "max_reference_images": 0,
    },
    "openai_reference": {
        "profile": OPENAI_REFERENCE,
        "model": "reference-image-edit-model",
        "model_variant": "operator-declared",
        "data_boundary": "third_party",
        "runtime_id": "reference-openai-images",
        "runtime_revision": "reference-revision",
        "mask_encoding": "openai_alpha",
        "max_reference_images": 0,
    },
}


@pytest.fixture(autouse=True)
def _no_ambient_sdk_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def route_config(
    runtime: str,
    base_url: str,
    *,
    extension_fields: frozenset[str] = frozenset({"seed"}),
    tested_fields: frozenset[str] = frozenset({"seed"}),
    request_timeout_seconds: float = 5.0,
    mask_encoding: str | None = None,
    max_response_bytes: int = 4_000_000,
    source_size_multiple: int = 1,
) -> OpenAIImagesEditConfig:
    spec = RUNTIMES[runtime]
    encoding = mask_encoding or spec["mask_encoding"]
    native = encoding != "none"
    hosted = spec["data_boundary"] == "third_party"
    references = spec["max_reference_images"]
    reference_support = "none" if references == 0 else ("single" if references == 1 else "multiple")
    flux_cap = (
        1_000_000 if spec["model_variant"].startswith("flux2-klein-") and references else None
    )
    # R3-A1: a Qwen route binds v7 evidence with the indexed projection and the SGLang
    # cookbook's "Picture N" tag style; every other route has no tag style.
    qwen = spec["model_variant"] == "qwen-image-2.1"
    tag_style = "picture_n" if qwen else None
    evidence = OpenAIImagesEditCapabilityEvidence.model_validate(
        {
            "reference_manifest_required": False,
            "evidence_revision": (
                "openai_images_edit_probe_v7" if qwen else "openai_images_edit_probe_v5"
            ),
            "report_sha256": hashlib.sha256(runtime.encode()).hexdigest(),
            "protocol": "openai_images_edit",
            "protocol_revision": "openai-3.13.0",
            "endpoint_route": "/images/edits",
            "base_url": base_url,
            "data_boundary": spec["data_boundary"],
            "model": spec["model"],
            "model_variant": spec["model_variant"],
            "provider_id": f"test-{spec['runtime_id']}",
            "capability_id": f"{runtime.replace('_', '-')}-capability",
            "backend_id": f"{spec['runtime_id']}-backend",
            "model_revision": "test-model-revision",
            "runtime_id": spec["runtime_id"],
            "runtime_revision": spec["runtime_revision"],
            "mask_transport": "native_mask" if native else "none",
            "mask_encoding": encoding,
            "extension_fields_tested": sorted(tested_fields),
            "source_size_multiple": source_size_multiple,
            "qualification_kind": "contract_probe",
            "production_qualified": False,
            "reference_support": reference_support,
            "max_reference_images": references,
            "canvas_modes": ["source_size"],
            "fixed_output_size": None,
            "cancellation": "none",
            "idempotency": "none",
            "concurrency_mode": "request_overlap",
            "output_format": "png",
            "source_edit_tested": True,
            "base64_output_tested": True,
            "model_identity_verified": True,
            "mask_empty_full_partial_tested": native,
            "mask_source_canvas_tested": native,
            "observed_reference_images": references,
            "observed_concurrent_requests": 2,
            "capacity_rejection_observed": False,
            "reference_prompt_projection": expected_reference_projection(
                spec["model_variant"], references
            ),
            "prompt_projection": (
                "flux_reference_compact_v2"
                if spec["model_variant"].startswith("flux2-klein-") and references
                else "flux_correction_compact_v1"
                if spec["model_variant"].startswith("flux2-klein-")
                else "qwen_image_indexed_v1"
                if qwen
                else "edit_instruction_v06"
            ),
            "prompt_contract": (
                fake_contract()
                if spec["model_variant"].startswith("flux2-klein-")
                else QWEN_TEST_CONTRACT
                if qwen
                else None
            ),
            "reference_tag_style": tag_style,
            "managed_listener_budget": None,
        }
    )
    return OpenAIImagesEditConfig.model_validate(
        {
            "reference_manifest_required": False,
            # Decisions 1216 and 1217: the values of each runtime's example profile. Only a
            # hosted route scales references at the editor.
            "edit_source_orientation": "preserve_bytes" if hosted else "upright",
            "reference_transfer": (
                {
                    "max_edge_px": 1_000,
                    "min_edge_px": 1,
                    "max_pixels": 1_000_000,
                    "max_transfer_bytes": 1_000_000,
                    "max_total_transfer_bytes": 4_000_000,
                    "max_original_bytes": 4_000_000,
                    "max_decode_pixels": 1_000_000,
                    "max_total_decode_pixels": 4_000_000,
                    "max_aspect_error": 0.02,
                }
                if hosted
                else None
            ),
            "reference_long_side": None,
            "protocol": "openai_images_edit",
            "protocol_revision": "openai-3.13.0",
            "endpoint_route": "/images/edits",
            "base_url": base_url,
            "data_boundary": spec["data_boundary"],
            "model": spec["model"],
            "model_variant": spec["model_variant"],
            "provider_id": f"test-{spec['runtime_id']}",
            "runtime_id": spec["runtime_id"],
            "runtime_revision": spec["runtime_revision"],
            "mask_encoding": encoding,
            "extension_fields": extension_fields,
            "source_size_multiple": source_size_multiple,
            "production_qualification": "none",
            "reference_max_aspect_error": 0.02,
            "output_format": "png",
            "fixed_output_size": None,
            "max_reference_images": references,
            "max_concurrent_requests": 2,
            "request_timeout_seconds": request_timeout_seconds,
            "max_input_image_bytes": 1_000_000,
            "max_total_input_bytes": 4_000_000,
            "max_input_pixels": 1_000_000,
            "max_response_bytes": max_response_bytes,
            "max_candidate_bytes": 1_000_000,
            "max_output_pixels": 1_000_000,
            "max_prompt_characters": 16_384,
            "transport_retries": 0,
            "backend_extension_policy": "forbid",
            "prompt_projection": route_projection(evidence),
            "prompt_contract": (
                QWEN_TEST_CONTRACT
                if spec["model_variant"] == "qwen-image-2.1"
                else evidence.prompt_contract
            ),
            "reference_tag_style": tag_style,
            # QA P3-3 and decision 63: a FLUX.2 Klein reference route declares its cap and
            # raw ceiling (here the whole 1 MP input budget); every other route declares null.
            "reference_max_pixels": flux_cap,
            "max_raw_reference_pixels": flux_cap,
            "reference_size_policy": None if flux_cap is None else "one_size",
            "capability_evidence": evidence,
        }
    )


def request_for(
    capabilities: EditorCapabilities,
    *,
    references: int = 0,
    seed: int | None = None,
    native_mask: bool = False,
) -> EditRequest:
    payload = edit_request().model_dump(mode="python")
    base_reference = payload["references"][0]
    reference_payloads = []
    for index in range(references):
        reference = dict(base_reference)
        reference["reference_id"] = f"reference-{index + 1}"
        reference["image"] = image_payload(
            f"reference-image-{index + 1}",
            ImageRole.REFERENCE,
            color=("blue", "green", "yellow", "white")[index % 4],
        )
        reference_payloads.append(EditorReferenceBinding.model_validate(reference))
    payload["references"] = tuple(reference_payloads)
    payload["edits"][0]["reference_ids"] = tuple(item.reference_id for item in reference_payloads)
    if native_mask:
        payload["selected_mask_transport"] = MaskTransport.NATIVE_MASK
        payload["native_mask"] = NativeMaskBinding(
            image=mask_payload(box=(1, 1, 3, 2)),
            region_ids=("region-1",),
            edit_ids=("edit-1",),
        )
    else:
        payload["selected_mask_transport"] = MaskTransport.NONE
        payload["native_mask"] = None
    payload["capabilities"] = capabilities
    payload["seed"] = seed
    return EditRequest.model_validate(payload)


async def run_edit(config: OpenAIImagesEditConfig, request: EditRequest) -> Any:
    # Decision 64: an external FLUX.2 Klein route counts its prompt (test-only counter).
    async with AsyncOpenAIImagesEditorAdapter(
        config, lambda: DUMMY_KEY, prompt_token_counter=counter_for(config)
    ) as adapter:
        return await adapter.edit(request, route_instruction(request, config))


def only_request(mock: ImagesEditMockServer) -> Any:
    assert len(mock.requests) == 1
    return mock.requests[0]


@pytest.mark.asyncio
async def test_vllm_omni_receives_ordered_source_and_references_with_proven_seed() -> None:
    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN,
        served_model=spec["model"],
        expected_api_key=DUMMY_KEY,
        candidate_factory=paint_box_candidate((0, 0, 2, 2)),
    ) as mock:
        config = route_config("vllm_omni", mock.base_url)
        capabilities = openai_images_capabilities_from_config(config)
        request = request_for(capabilities, references=3, seed=1234)
        result = await run_edit(config, request)

    assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
    received = only_request(mock)
    assert received.authorized
    images = received.image_parts()
    # The OpenAI SDK sends a list as repeated ``image[]`` parts; both runtimes bind it.
    assert [part.name for part in images] == ["image[]"] * 4
    assert [part.filename for part in images] == [
        "000-source.png",
        "001-reference.png",
        "002-reference.png",
        "003-reference.png",
    ]
    assert images[0].data == request.source.data
    assert [part.data for part in images[1:]] == [item.image.data for item in request.references]
    fields = received.fields()
    assert fields == {
        # Decision 54: a FLUX.2 Klein reference route sends the compact projection.
        "prompt": [compile_flux_reference_instruction(request)],
        "model": [spec["model"]],
        "n": ["1"],
        "output_format": ["png"],
        "response_format": ["b64_json"],
        "size": ["4x3"],
        "stream": ["false"],
        "seed": ["1234"],
    }
    assert not received.files("mask", "mask_image")
    assert mock.unbound_fields(received) == set()


@pytest.mark.asyncio
async def test_vllm_omni_input_cap_is_enforced_by_adapter_and_mock() -> None:
    """Four inputs is the confirmed FLUX.2 Klein cap; a fifth is HTTP 400 (N030 B.2)."""

    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config("vllm_omni", mock.base_url)
        capabilities = openai_images_capabilities_from_config(config)
        # The provider-neutral contract refuses a fourth reference before any adapter call.
        with pytest.raises(ValidationError, match="reference_limit_exceeded"):
            request_for(capabilities, references=4)
        assert mock.requests == []

        transport = _OfficialAsyncImagesEditTransport(config, lambda: DUMMY_KEY)
        png = request_for(capabilities).source.data
        try:
            with pytest.raises(Exception) as caught:
                await transport.edit_image(
                    images=tuple((f"{i:03d}.png", png, "image/png") for i in range(5)),
                    prompt="five inputs",
                    mask=None,
                    model=spec["model"],
                    output_format="png",
                    size="4x3",
                    timeout_seconds=5.0,
                    extension_fields={},
                )
        finally:
            await transport.close()
    assert getattr(caught.value, "status_code", None) == 400
    assert "At most 4 images are supported by this model." in str(caught.value)


def test_sglang_qwen_route_is_refused_until_its_prompt_algorithm_is_qualified() -> None:
    """P3 (N047): SGLang's Qwen prompt/position algorithm is unqualified.

    Even with a well-formed descriptor the adapter configuration refuses the mapping, so no
    SGLang Qwen transport can exist and its former wire-level checks have nothing to reach.
    The SGLang mock profile assumptions stay pinned below for a future qualified mapping.
    """

    with pytest.raises(ValidationError, match="Qwen prompt algorithm mapping is unsupported"):
        route_config("sglang_diffusion", "http://127.0.0.1:9/v1")


@pytest.mark.asyncio
async def test_openai_alpha_mask_is_sent_as_exact_rgba_alpha_conversion() -> None:
    spec = RUNTIMES["openai_reference"]
    with running_mock(
        OPENAI_REFERENCE, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config("openai_reference", mock.base_url, extension_fields=frozenset())
        capabilities = openai_images_capabilities_from_config(config)
        request = request_for(capabilities, native_mask=True)
        result = await run_edit(config, request)

    assert result.status is EditorResultStatus.COMPLETED, result.reason_codes
    received = only_request(mock)
    (mask_part,) = received.files("mask")
    assert mask_part.filename == "000-native-mask.png"
    with Image.open(io.BytesIO(mask_part.data)) as sent:
        assert sent.mode == "RGBA" and sent.size == (4, 3)
        alpha = sent.getchannel("A").tobytes()
    assert request.native_mask is not None
    with Image.open(io.BytesIO(request.native_mask.image.data)) as project_mask:
        editable = project_mask.tobytes()
    assert alpha == bytes(0 if value == 255 else 255 for value in editable)
    assert set(alpha) == {0, 255}
    assert "seed" not in received.fields()


@pytest.mark.asyncio
async def test_binary_mask_on_an_alpha_endpoint_is_rejected_by_the_server() -> None:
    """A route declared ``binary`` sends the project mask unchanged; an alpha server refuses it."""

    spec = RUNTIMES["openai_reference"]
    with running_mock(
        OPENAI_REFERENCE, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config(
            "openai_reference",
            mock.base_url,
            extension_fields=frozenset(),
            mask_encoding="binary",
        )
        capabilities = openai_images_capabilities_from_config(config)
        request = request_for(capabilities, native_mask=True)
        result = await run_edit(config, request)

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("openai_images_request_rejected",)
    assert request.native_mask is not None
    assert only_request(mock).files("mask")[0].data == request.native_mask.image.data


# SGLang Qwen routes are refused at configuration since P3; only vLLM-Omni reaches HTTP.
@pytest.mark.parametrize("runtime", ["vllm_omni"])
@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (400, "openai_images_request_rejected"),
        (413, "openai_images_request_too_large"),
        (422, "openai_images_request_unprocessable"),
        (429, "openai_images_rate_limited"),
        (500, "openai_images_server_error"),
        (503, "openai_images_server_error"),
        (418, "openai_images_http_error"),
    ],
)
@pytest.mark.asyncio
async def test_error_statuses_map_to_fixed_redacted_reason_codes(
    runtime: str, status: int, reason: str
) -> None:
    spec = RUNTIMES[runtime]
    profile: MockRuntimeProfile = spec["profile"]
    with running_mock(profile, served_model=spec["model"], expected_api_key=DUMMY_KEY) as mock:
        mock.faults.append(
            MockFault(kind="status", status=status, detail=f"private detail {DUMMY_KEY}")
        )
        config = route_config(runtime, mock.base_url)
        request = request_for(openai_images_capabilities_from_config(config))
        result = await run_edit(config, request)

    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == (reason,)
    assert DUMMY_KEY not in repr(result)
    assert len(mock.requests) == 1


# Give wire faults time to reach the decoder on shared CI runners.
_WIRE_FAULT_HANG_GUARD_SECONDS = 30.0


@pytest.mark.parametrize(
    ("fault", "status", "reason"),
    [
        (
            MockFault(kind="delay", delay_seconds=3.0),
            "timed_out",
            "openai_images_timeout_ambiguous",
        ),
        (MockFault(kind="truncated"), "failed", "openai_images_request_failed"),
        (MockFault(kind="malformed_json"), "failed", "openai_images_request_failed"),
        (
            MockFault(kind="oversized", oversized_bytes=300_000),
            "failed",
            "openai_images_response_too_large",
        ),
    ],
)
@pytest.mark.asyncio
async def test_slow_truncated_malformed_and_oversized_responses_fail_closed(
    fault: MockFault, status: str, reason: str
) -> None:
    spec = RUNTIMES["vllm_omni"]
    timeout = 0.4 if fault.kind == "delay" else _WIRE_FAULT_HANG_GUARD_SECONDS
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        mock.faults.append(fault)
        config = route_config(
            "vllm_omni",
            mock.base_url,
            request_timeout_seconds=timeout,
            max_response_bytes=200_000,
        )
        request = request_for(openai_images_capabilities_from_config(config))
        result = await run_edit(config, request)

    assert result.status.value == status
    assert result.reason_codes == (reason,)


@pytest.mark.asyncio
async def test_wrong_key_and_model_mismatch_are_server_rejections() -> None:
    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model="another-served-model", expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config("vllm_omni", mock.base_url)
        request = request_for(openai_images_capabilities_from_config(config))
        mismatch = await run_edit(config, request)
        async with AsyncOpenAIImagesEditorAdapter(
            config, lambda: "wrong-key", prompt_token_counter=counter_for(config)
        ) as adapter:
            unauthorized = await adapter.edit(request, route_instruction(request, config))

    assert mismatch.reason_codes == ("openai_images_request_rejected",)
    assert unauthorized.reason_codes == ("openai_images_http_error",)
    assert [item.authorized for item in mock.requests] == [True, False]
    assert spec["model"] != "another-served-model"


@pytest.mark.asyncio
async def test_seed_not_on_allowlist_and_unknown_extension_never_reach_transport() -> None:
    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config("vllm_omni", mock.base_url, extension_fields=frozenset())
        request = request_for(openai_images_capabilities_from_config(config), seed=5)
        result = await run_edit(config, request)
        assert result.status is EditorResultStatus.UNSUPPORTED
        assert result.reason_codes == ("openai_images_seed_not_allowed",)

        transport = _OfficialAsyncImagesEditTransport(config, lambda: DUMMY_KEY)
        try:
            with pytest.raises(ValueError, match="not allowlisted"):
                await transport.edit_image(
                    images=(("000-source.png", request.source.data, "image/png"),),
                    prompt="unknown extension",
                    mask=None,
                    model=spec["model"],
                    output_format="png",
                    size="4x3",
                    timeout_seconds=5.0,
                    extension_fields={"guidance": 1},
                )
        finally:
            await transport.close()
        unseeded = await run_edit(config, request.model_copy(update={"seed": None}))
    assert unseeded.status is EditorResultStatus.COMPLETED
    assert len(mock.requests) == 1
    assert "seed" not in mock.requests[0].fields()


@pytest.mark.asyncio
async def test_two_requests_overlap_on_one_mock() -> None:
    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        mock.default_fault = MockFault(kind="delay", delay_seconds=0.3)
        config = route_config("vllm_omni", mock.base_url)
        request = request_for(openai_images_capabilities_from_config(config))
        async with AsyncOpenAIImagesEditorAdapter(
            config, lambda: DUMMY_KEY, prompt_token_counter=counter_for(config)
        ) as adapter:
            import asyncio

            results = await asyncio.gather(
                adapter.edit(request, route_instruction(request, config)),
                adapter.edit(request, route_instruction(request, config)),
            )
    assert [item.status for item in results] == [EditorResultStatus.COMPLETED] * 2
    assert mock.peak_in_flight == 2


def test_mock_assumptions_are_documented_not_invented() -> None:
    """Pin each emulated behavior to N030 and each unconfirmed fact to "not emulated"."""

    assert VLLM_OMNI_FLUX2_KLEIN.max_input_images == 4
    assert VLLM_OMNI_FLUX2_KLEIN.mask_field is None  # mask_image binding unconfirmed
    assert "strength" in VLLM_OMNI_FLUX2_KLEIN.bound_fields
    assert SGLANG_DIFFUSION_QWEN_IMAGE_2_1.max_input_images is None  # cap unconfirmed
    assert SGLANG_DIFFUSION_QWEN_IMAGE_2_1.mask_field == "mask"
    assert not SGLANG_DIFFUSION_QWEN_IMAGE_2_1.applies_mask  # source-confirmed no-op
    assert "strength" not in SGLANG_DIFFUSION_QWEN_IMAGE_2_1.bound_fields
    assert "model" not in SGLANG_DIFFUSION_QWEN_IMAGE_2_1.bound_fields  # not in N030 table
    assert OPENAI_REFERENCE.applies_mask
    for profile in (VLLM_OMNI_FLUX2_KLEIN, SGLANG_DIFFUSION_QWEN_IMAGE_2_1, OPENAI_REFERENCE):
        assert "image" not in profile.bound_fields  # image parts are handled separately
    assert CanvasMode.SOURCE_SIZE.value == "source_size"
    # The wrong-key response is a documented test assumption, not an N030 fact.
    assert set(UNCONFIRMED_ASSUMPTIONS) == {"unauthorized_response"}
    assert (UNAUTHORIZED_STATUS, dict(UNAUTHORIZED_BODY)) == (401, {"detail": "Invalid API key"})


@pytest.mark.asyncio
async def test_source_geometry_rule_refuses_the_source_before_transport() -> None:
    # N030's SGLang rule is a size multiple of 32. SGLang Qwen routes are refused since P3,
    # so the generic adapter rule is exercised on a vLLM-Omni route with the same multiple.
    # The 4x3 fixture violates it, so the adapter refuses before any request; nothing resizes.
    spec = RUNTIMES["vllm_omni"]
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=spec["model"], expected_api_key=DUMMY_KEY
    ) as mock:
        config = route_config("vllm_omni", mock.base_url, source_size_multiple=32)
        capabilities = openai_images_capabilities_from_config(config)
        result = await run_edit(config, request_for(capabilities))

    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_source_geometry_unsupported",)
    assert mock.requests == []


def supported_qwen_route(tag_style: str) -> OpenAIImagesEditConfig:
    """A no-reference Qwen route on the one supported WeeLLM prompt mapping.

    The SGLang Qwen mapping is still refused (see the RUNTIMES note), so the route is
    derived from the FLUX one with the Qwen identity, v7 evidence and a test listener
    budget (a WeeLLM runtime label requires one).
    """

    flux = route_config("vllm_omni", "http://127.0.0.1:1/v1")
    qwen_identity = {
        "model": QWEN_PROMPT_MODEL_ID,
        "model_variant": "qwen-image-2.1",
        "runtime_id": "weellm",
        "runtime_revision": QWEN_PROMPT_RUNTIME_REVISION,
        "max_reference_images": 0,
        "source_size_multiple": 32,
        "prompt_projection": "qwen_image_indexed_v1",
        "prompt_contract": QWEN_TEST_CONTRACT,
        "reference_tag_style": tag_style,
    }
    evidence = OpenAIImagesEditCapabilityEvidence.model_validate(
        {
            "reference_manifest_required": False,
            **flux.capability_evidence.model_dump(mode="python"),
            **qwen_identity,
            "evidence_revision": "openai_images_edit_probe_v7",
            "backend_id": "qwen_image_2_1",
            "reference_support": "none",
            "observed_reference_images": 0,
            "reference_prompt_projection": None,
            "managed_listener_budget": {
                "backend": "qwen_image_2_1",
                "vram_budget_bytes": 5 << 30,
                "vram_reserve_bytes": 1 << 30,
                "ram_budget_bytes": 24 << 30,
                "weellm_prefetch": False,
                "weellm_cache_to_ram": False,
            },
        }
    )
    return OpenAIImagesEditConfig.model_validate(
        {
            **flux.model_dump(mode="python"),
            **qwen_identity,
            "reference_max_pixels": None,
            "max_raw_reference_pixels": None,
            "reference_size_policy": None,
            "capability_evidence": evidence,
        }
    )


def test_qwen_evidence_binds_its_tag_style_only_in_v7() -> None:
    """R3-A1: v7 is the only revision that names a tag style, and only for Qwen."""

    config = supported_qwen_route("picture_n")
    evidence = config.capability_evidence
    assert evidence.evidence_revision == "openai_images_edit_probe_v7"
    assert evidence.reference_tag_style == config.reference_tag_style == "picture_n"
    assert supported_qwen_route("qwen_angle").reference_tag_style == "qwen_angle"
    payload = evidence.model_dump(mode="json")
    for change, message in (
        ({"reference_tag_style": None}, "evidence revisions that say so name a reference tag"),
        (
            {"evidence_revision": "openai_images_edit_probe_v6"},
            "requires the exact family prompt contract",
        ),
        ({"reference_tag_style": "image_n"}, "reference_tag_style"),
        (
            {"prompt_projection": "edit_instruction_v06"},
            "requires the exact family prompt contract",
        ),
        ({"prompt_contract": None}, "requires the exact family prompt contract"),
    ):
        with pytest.raises(ValidationError, match=message):
            OpenAIImagesEditCapabilityEvidence.model_validate({**payload, **change})
    # A FLUX evidence file cannot carry a tag style either.
    flux = route_config("vllm_omni", "http://127.0.0.1:1/v1").capability_evidence
    with pytest.raises(
        ValidationError, match="evidence revisions that say so name a reference tag"
    ):
        OpenAIImagesEditCapabilityEvidence.model_validate(
            {**flux.model_dump(mode="json"), "reference_tag_style": "qwen_angle"}
        )
    # The route's tag style must be the one its evidence exercised.
    other = evidence.model_copy(update={"reference_tag_style": "qwen_angle"})
    with pytest.raises(ValidationError, match="prompt contract differs"):
        OpenAIImagesEditConfig.model_validate(
            {**config.model_dump(mode="python"), "capability_evidence": other}
        )


def test_a_reference_route_config_requires_a_position_indexed_projection() -> None:
    """R3-A1: V06 has no indexed reference form, so a V06 route cannot send references."""

    config = route_config("openai_reference", "http://127.0.0.1:1/v1")
    assert config.prompt_projection == "edit_instruction_v06"
    with pytest.raises(ValidationError, match="position-indexed prompt projection"):
        OpenAIImagesEditConfig.model_validate(
            {**config.model_dump(mode="python"), "max_reference_images": 1}
        )

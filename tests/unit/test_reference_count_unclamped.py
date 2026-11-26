"""Reference counts follow the profile; no source constant clamps them (R3-T93 4E E3).

The old 1-2 digit part-name grammar capped references at 100 and ``MAX_REFERENCES`` = 64 capped
the editor contract. The profile keys ``max_parts``, ``reference_hard_limit`` and
``max_reference_images`` are the only limits; a model-card limit refuses, never clamps.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from starlette.requests import Request
from test_editor_client import config as external_client_config
from test_editor_contracts import capabilities, image_payload, request_payload

from image_correction.config import (
    QWEN21_MAX_REFERENCE_IMAGES,
    CorrectionServiceSettings,
    LocalEditorSettings,
    load_runtime_settings,
)
from image_correction.correction_api import (
    _PART_NAME,
    CorrectionApiLimits,
    ExecutionBinaryMetadata,
    ReviewedCorrectionExecutionEnvelope,
    _read_multipart,
    check_payload_count,
    is_reference_part_name,
    reference_index_within,
    reference_part_name,
    served_envelope_schema,
)
from image_correction.editor_contracts import (
    EditBinding,
    EditorReferenceBinding,
    EditorRequest,
    ImageRole,
    ReferenceInputProvenance,
)
from image_correction.flux2_operations import FluxGlobalEditSettings
from image_correction.references import ReferenceRole
from tests.config_factories import (
    make_correction_api_limits,
    make_correction_app,
    make_editor_service_config,
)

PNG_FILE = b"\x89PNG-fixture"
COUNTS = (64, 65, 100, 101, 1000)


@pytest.mark.parametrize("index", [0, 9, 10, 63, 64, 65, 99, 100, 101, 1000, 10**30])
def test_part_name_grammar_admits_any_index(index: int) -> None:
    name = reference_part_name(index)

    assert _PART_NAME.fullmatch(name) is not None
    assert is_reference_part_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "reference-00",
        "reference-01",
        "reference-007",
        "reference-",
        "reference--1",
        "reference-1.0",
        "reference-٣",
        "Reference-1",
        "reference-1 ",
        "reference_1",
    ],
)
def test_part_name_grammar_refuses_other_spellings(name: str) -> None:
    assert _PART_NAME.fullmatch(name) is None
    assert not is_reference_part_name(name)


@given(index=st.integers(min_value=0, max_value=10**40))
def test_property_every_index_has_exactly_one_accepted_spelling(index: int) -> None:
    name = reference_part_name(index)

    assert is_reference_part_name(name)
    assert not is_reference_part_name(name.replace("reference-", "reference-0"))


def test_index_within_compares_digits_before_converting() -> None:
    assert reference_index_within("reference-99", 100)
    assert not reference_index_within("reference-100", 100)
    assert reference_index_within("reference-100", 101)
    assert not reference_index_within("reference-" + "9" * 50_000, 68)


def _metadata(name: str, role: str, image_id: str) -> dict[str, object]:
    return {
        "part_name": name,
        "image_id": image_id,
        "role": role,
        "sha256": hashlib.sha256(image_id.encode()).hexdigest(),
        "media_type": "image/png",
        "size": {"width": 8, "height": 6},
        "byte_count": 10,
    }


def _envelope(reference_count: int) -> dict[str, object]:
    source = _metadata("source", "source", "source-image")
    payloads = [source] + [
        _metadata(reference_part_name(index), "reference", f"reference-image-{index}")
        for index in range(reference_count)
    ]
    return {
        "execution_id": "execution-1",
        "job_id": "job-1",
        "replay_id": "replay-1",
        "plan_id": "plan-1",
        "evidence_source": "qwen_live",
        "reviewed": True,
        "frozen": True,
        "prompt_sha256": "a" * 64,
        "source_sha256": source["sha256"],
        "plan_sha256": "b" * 64,
        "config_sha256": "c" * 64,
        "timeout_seconds": 30.0,
        "payloads": payloads,
    }


@pytest.mark.parametrize("count", COUNTS)
def test_envelope_carries_any_reference_count_the_profile_admits(count: int) -> None:
    envelope = ReviewedCorrectionExecutionEnvelope.model_validate(_envelope(count))

    check_payload_count(envelope, make_correction_api_limits(max_parts=count + 2))
    with pytest.raises(ValueError, match="payload count exceeds"):
        check_payload_count(envelope, make_correction_api_limits(max_parts=count + 1))


# SHA-256 of ``model_dump_json()`` of the validated 64-reference envelope below, measured on
# revision 0193afe4 (the old grammar and the old 67-payload bound both admit it) and on the
# head before this fix: ``.tmp/t93-4e-fix1/digest_probe.py`` (synthetic fixture, no stored
# record is known). Codex's own probe digest (``fba74ac6…5e6f``) used a fixture this round
# could not see, so it is not comparable.
OLD_VALID_64_DIGEST = "4654ca4387576f87f102be566b184ed4d323f437b37bc6e463a76abb48f462a5"


def test_synthetic_old_valid_64_reference_envelope_serializes_as_it_did_on_the_base() -> None:
    envelope = ReviewedCorrectionExecutionEnvelope.model_validate(_envelope(64))

    assert len(envelope.payloads) == 65  # source + 64 references, inside the old 67 bound
    assert hashlib.sha256(envelope.model_dump_json().encode()).hexdigest() == OLD_VALID_64_DIGEST
    check_payload_count(envelope, make_correction_api_limits(max_parts=68))


def test_synthetic_envelope_wider_than_the_old_bound_is_new_valid_only() -> None:
    # 100 references (101 payloads) were refused by the old ``max_length=67``: a new-valid
    # fixture, not a regression fixture for old records.
    envelope = ReviewedCorrectionExecutionEnvelope.model_validate(_envelope(100))

    assert [item.part_name for item in envelope.payloads[1:]] == [
        f"reference-{index}" for index in range(100)
    ]
    check_payload_count(envelope, make_correction_api_limits(max_parts=68 + 100))


def test_envelope_refuses_non_contiguous_or_leading_zero_reference_names() -> None:
    skipped = _envelope(3)
    skipped["payloads"][2]["part_name"] = "reference-2"  # type: ignore[index]
    padded = _envelope(2)
    padded["payloads"][1]["part_name"] = "reference-00"  # type: ignore[index]

    for value in (skipped, padded):
        with pytest.raises(ValidationError):
            ReviewedCorrectionExecutionEnvelope.model_validate(value)


def test_binary_metadata_name_has_no_width_cap() -> None:
    item = ExecutionBinaryMetadata.model_validate(
        _metadata(reference_part_name(10**40), "reference", "reference-image-x")
    )

    assert item.part_name == "reference-" + "1" + "0" * 40


async def _read(names: list[str], limits: CorrectionApiLimits):  # type: ignore[no-untyped-def]
    files = [("metadata", ("metadata.json", b"{}", "application/json"))] + [
        (name, (f"{name}.png", PNG_FILE, "image/png")) for name in names
    ]
    built = httpx.Request("POST", "http://test/x", files=files)
    body = built.read()
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "query_string": b"",
        "headers": [(key.lower().encode(), value.encode()) for key, value in built.headers.items()],
    }
    sent = False

    async def receive() -> dict[str, object]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return await _read_multipart(Request(scope, receive), limits)


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [65, 101])
async def test_multipart_reader_admits_references_up_to_the_profile_part_count(
    count: int,
) -> None:
    names = ["source", *(reference_part_name(index) for index in range(count))]

    _metadata_bytes, binary, _media = await _read(
        names, make_correction_api_limits(max_parts=count + 2)
    )

    assert set(binary) == set(names)
    with pytest.raises(ValueError, match="part count exceeds"):
        await _read(names, make_correction_api_limits(max_parts=count + 1))


@pytest.mark.asyncio
async def test_multipart_reader_refuses_a_reference_index_past_the_profile_part_count() -> None:
    with pytest.raises(ValueError, match="part is invalid"):
        await _read(["source", "reference-5"], make_correction_api_limits(max_parts=4))
    with pytest.raises(ValueError, match="part is invalid"):
        await _read(["source", "reference-007"], make_correction_api_limits(max_parts=400))


@pytest.mark.parametrize("value", [0, -1, True, None, 1.5])
def test_part_count_limit_is_refused_when_invalid(value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        make_correction_api_limits(max_parts=value)


def test_service_profile_refuses_a_missing_part_count(project_root: Path) -> None:
    path = project_root / "configs" / "services" / "correction.example.yaml"
    section = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["service"]
    assert section["max_parts"] == 68  # today's committed value stays
    del section["max_parts"]

    with pytest.raises(ValidationError, match="max_parts"):
        CorrectionServiceSettings.model_validate(section)


def _references(count: int) -> tuple[EditorReferenceBinding, ...]:
    return tuple(
        EditorReferenceBinding(
            reference_id=f"reference-{index}",
            image=image_payload(f"reference-image-{index}", ImageRole.REFERENCE),
            role=ReferenceRole.COMPONENT_EVIDENCE,
            role_description="Approved identifying design for the requested detail.",
            requirement_ids=("requirement-1",),
            edit_ids=("edit-1",),
            region_ids=("region-1",),
            allowed_transfers=("cap emblem geometry",),
            do_not_transfer=("face", "background", "camera angle"),
        )
        for index in range(count)
    )


@pytest.mark.parametrize("count", COUNTS)
def test_editor_request_and_capability_carry_any_profile_reference_count(count: int) -> None:
    payload = request_payload(active_capabilities=capabilities(max_reference_images=count))
    references = _references(count)
    edit = payload["edits"][0]  # type: ignore[index]
    payload["references"] = references
    payload["edits"] = (
        EditBinding(
            edit_id=edit.edit_id,
            requirement_ids=edit.requirement_ids,
            region_ids=edit.region_ids,
            reference_ids=tuple(item.reference_id for item in references),
            preservation_ids=edit.preservation_ids,
            change_instruction=edit.change_instruction,
        ),
    )

    item = EditorRequest.model_validate(payload)

    assert len(item.references) == count
    assert item.capabilities.max_reference_images == count


def test_reference_provenance_index_has_no_ceiling() -> None:
    item = ReferenceInputProvenance(
        order_index=100,
        reference_id="reference-100",
        image_id="reference-image-100",
        role=ReferenceRole.COMPONENT_EVIDENCE,
        sha256="a" * 64,
    )

    assert item.order_index == 100
    with pytest.raises(ValidationError):
        ReferenceInputProvenance.model_validate({**item.model_dump(), "order_index": -1})


_SERVICE = {
    "max_image_bytes": 1_000_000,
    "max_image_pixels": 1_000_000,
    "max_request_body_bytes": 2_000_000,
    "max_output_bytes": 1_000_000,
    "max_queue_size": 2,
    "max_batch_size": 2,
    "max_concurrent_requests": 2,
    "batch_window_seconds": 0.01,
    "request_deadline_seconds": 5.0,
    "worker_startup_timeout_seconds": 5.0,
    "worker_count": 1,
}


@pytest.mark.parametrize("count", [65, 101])
def test_editor_service_config_admits_a_profile_reference_limit(count: int) -> None:
    config = make_editor_service_config(
        **_SERVICE,
        reference_evaluation_enabled=True,
        reference_hard_limit=count,
        reference_soft_limit=count,
    )

    assert config.reference_hard_limit == count


@pytest.mark.parametrize(
    "overrides",
    [
        {"reference_hard_limit": -1},
        {"reference_hard_limit": 3, "reference_soft_limit": 4},
        {"reference_hard_limit": 65, "reference_evaluation_enabled": False},
    ],
)
def test_editor_service_config_refuses_invalid_reference_limits(
    overrides: dict[str, object],
) -> None:
    values: dict[str, object] = {
        **_SERVICE,
        "reference_evaluation_enabled": True,
        "reference_hard_limit": 3,
        "reference_soft_limit": 3,
        **overrides,
    }
    with pytest.raises(ValueError, match="reference evaluation settings are invalid"):
        make_editor_service_config(**values)


@pytest.mark.parametrize("count", [65, 101])
def test_external_client_config_admits_a_profile_reference_limit(count: int) -> None:
    config = external_client_config(reference_contract_version="0.2", reference_hard_limit=count)

    assert config.reference_hard_limit == count
    with pytest.raises(ValueError, match="reference contract is invalid"):
        external_client_config(reference_contract_version="0.2", reference_hard_limit=-1)
    with pytest.raises(ValueError, match="reference contract is invalid"):
        external_client_config(reference_contract_version="0.1", reference_hard_limit=count)


def _flux_global(**overrides: object) -> FluxGlobalEditSettings:
    values: dict[str, object] = {
        "mode": "disabled",
        "guidance_scale": 1.0,
        "inference_steps": 4,
        "reference_hard_limit": 65,
        "reference_soft_limit": 65,
        "reference_overflow_mode": "strict",
        "max_total_reference_pixels": 1,
        "evidence_path": None,
        "evidence_sha256": None,
        **overrides,
    }
    return FluxGlobalEditSettings.model_validate(values)


def test_flux_global_edit_settings_follow_the_profile_reference_limits() -> None:
    assert _flux_global().reference_hard_limit == 65
    wide = _flux_global(reference_hard_limit=101, reference_soft_limit=100)
    assert wide.reference_hard_limit == 101
    with pytest.raises(ValidationError):
        _flux_global(reference_hard_limit=-1)
    with pytest.raises(ValidationError, match="soft limit exceeds hard limit"):
        _flux_global(reference_hard_limit=65, reference_soft_limit=66)


def test_qwen_hard_limit_above_the_model_card_is_refused_not_clamped(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/qwen-image-2-1.example.yaml", project_root)
    local = next(
        item
        for item in resolved.settings.editor.local_services.values()
        if item.backend == "qwen_image_2_1"
    )
    payload = local.model_dump(mode="python")
    over = QWEN21_MAX_REFERENCE_IMAGES + 1

    with pytest.raises(ValidationError, match=r"Qwen-Image-2\.1 input ceiling"):
        LocalEditorSettings.model_validate({**payload, "reference_hard_limit": over})
    at_card = LocalEditorSettings.model_validate(
        {**payload, "reference_hard_limit": QWEN21_MAX_REFERENCE_IMAGES}
    )
    assert at_card.reference_hard_limit == QWEN21_MAX_REFERENCE_IMAGES


async def _served_schema(max_parts: int) -> dict[str, object]:
    app = make_correction_app(
        resolver=lambda _identifier: None,
        limits=make_correction_api_limits(max_parts=max_parts),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/v1/schemas/reviewed-correction")
    assert response.status_code == 200
    return response.json()["execution_envelope"]  # type: ignore[no-any-return]


def _served_bounds(schema: dict[str, object]) -> tuple[int, int]:
    payloads = schema["properties"]["payloads"]  # type: ignore[index]
    defs = schema["$defs"]
    name = defs["ExecutionBinaryMetadata"]["properties"]["part_name"]  # type: ignore[index]
    return payloads["maxItems"], name["maxLength"]


@pytest.mark.asyncio
async def test_served_schema_pins_the_bounds_of_the_committed_profile(project_root: Path) -> None:
    path = project_root / "configs" / "services" / "correction.example.yaml"
    max_parts = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["service"][
        "max_parts"
    ]

    max_items, max_name = _served_bounds(await _served_schema(max_parts))

    # Formula: payloads <= max_parts - 1 (the metadata part takes one slot), so 67 = the old
    # constant at max_parts 68; a name is "reference-" plus the digits of max_parts - 1.
    assert (max_parts, max_items, max_name) == (68, 67, len("reference-67"))
    assert max_items <= 67 and max_name <= 32  # equal or stricter than the removed constants


@pytest.mark.asyncio
@pytest.mark.parametrize("max_parts", [2, 11, 68, 202, 1001])
async def test_served_schema_bound_follows_a_changed_part_count(max_parts: int) -> None:
    schema = await _served_schema(max_parts)
    max_items, max_name = _served_bounds(schema)

    assert max_items == max_parts - 1
    assert max_name == max(len(reference_part_name(max_parts - 1)), len("source"))
    # The served bounds admit exactly what the runtime admits: the widest envelope the
    # profile carries (source plus max_parts - 2 references) fits, one more does not.
    widest = ReviewedCorrectionExecutionEnvelope.model_validate(_envelope(max_parts - 2))
    check_payload_count(widest, make_correction_api_limits(max_parts=max_parts))
    assert len(widest.payloads) == max_items
    assert max(len(item.part_name) for item in widest.payloads) <= max_name
    assert served_envelope_schema(make_correction_api_limits(max_parts=max_parts)) == schema


def test_served_schema_is_refused_for_an_invalid_part_count() -> None:
    with pytest.raises(ValueError, match="positive integers"):
        served_envelope_schema(make_correction_api_limits(max_parts=0))

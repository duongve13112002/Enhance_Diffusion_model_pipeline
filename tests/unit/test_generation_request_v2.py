"""R3-REQUEST-V2 B1/B2: the ``generation-jobs/2`` request contract (labelled doubles, no model).

Fail-closed allowlist invariant: a request is admitted only when it names the
``generation-jobs/2`` contract, every field is known and exactly typed, every value is inside
its named bound and every optional field is consumed by this service (otherwise refused as
``<field>_unsupported``). The request digest covers every caller value (an absent field stays
distinct from an explicit default), every resolved value and every declared image digest, in
order, over the exact UTF-8 bytes; a stored request re-resolves to the same document and digest.

Test names cite the pre-mortem classes of ``.tmp/pm-state/reqv2-pm-g.md`` (``AC-nn``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import sqlite3
import unicodedata
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from image_correction.candidate_text import CandidateTextChecker
from image_correction.generation_entry import GENERATION_CONTRACT, _identity
from image_correction.generation_http_client import CONTRACT as CLIENT_CONTRACT
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    REQUEST_CONTRACT,
    SUPPORTED_REQUEST_FIELDS,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    RequestImage,
    RequestMask,
    ResolvedSubmission,
    submission_from_document,
)
from image_correction.generation_registry import (
    GeneratorBatchSettings,
    GeneratorOutputGeometrySettings,
    GeneratorSettings,
    batch_measurement_binding,
)
from image_correction.generation_resume import (
    REQUEST_SCHEMA_RETIRED,
    REQUEST_UNAVAILABLE,
    decode_request,
    encode_document,
    parse_request,
    request_document,
)
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_jobs_api import CONTRACT, build_app, client_for, post
from tests.unit.test_generation_request_images import (
    IMAGE_B,
    IMAGE_C,
    IMAGE_D,
    declare,
    metadata,
    send,
    sha,
)
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_phase2_text_gate import Reader
from tests.unit.test_phase2_text_gate import settings as text_reader_settings

ALL = frozenset(OPTIONAL_REQUEST_FIELDS)
HEX = "0123456789abcdef"
DIGEST_A, DIGEST_B, DIGEST_C = "a" * 64, "b" * 64, "c" * 64
JOB = "gen-0123456789abcdef01234567"
# AC-06: the same Vietnamese words, precomposed (NFC) and decomposed (NFD).
NFC = unicodedata.normalize("NFC", "áo dài đỏ")
NFD = unicodedata.normalize("NFD", NFC)
# AC-02, AC-25: look-alikes of ASCII characters (built from code points, kept out of source).
HYPHEN = chr(0x2010)
CYRILLIC_E = chr(0x0435)


def fullwidth(digits: str) -> str:
    return "".join(chr(0xFF10 + int(digit)) for digit in digits)


def edit_settings() -> Any:
    """The dev block with correction after generation and one image per job: the profile an
    ``input_image`` request needs (batch E1; correction edits the supplied image)."""

    base = corrected()
    return base.model_copy(update={"n": base.n.model_copy(update={"default": 1})})


def reference_stages(settings: Any) -> ScriptedStages:
    """Stage double of a self-hosted generator that takes references and never resizes them
    (the tiny test images must reach the roster unchanged)."""

    stages = ScriptedStages(settings)
    stages.reference_family = "qwen_image"
    return stages


def receipt_capable_text_checker() -> CandidateTextChecker:
    """Use the phase-2 boxed OCR receipt double behind the real candidate checker."""

    reader = Reader()
    return CandidateTextChecker(text_reader_settings(), lambda: (reader,))


def full_service(root: Path, **kwargs: Any) -> GenerationPipelineService:
    """A service whose admission consumes every optional field (labelled: the production
    capability set is ``SUPPORTED_REQUEST_FIELDS``)."""

    settings_ = edit_settings()
    return make_service(
        root,
        reference_stages(settings_),
        settings=settings_,
        corrector=StubCorrector(),
        request_capabilities=ALL,
        text_checker=receipt_capable_text_checker(),
        user_mask_pixel_change_threshold=0,
        **kwargs,
    )[0]


def refusal(
    service: GenerationPipelineService, submission: GenerationSubmission
) -> tuple[str, int]:
    with pytest.raises(GenerationPipelineError) as refused:
        service._resolve(submission)
    return refused.value.code, refused.value.status


def image(digest: str, media_type: str = "image/png", label: str | None = None) -> RequestImage:
    return RequestImage(digest, media_type, label)


# --- one contract identity, v1 refused by name (AC-01, AC-02, AC-03) ----------------------


def test_the_server_pipeline_and_client_name_one_contract() -> None:
    assert GENERATION_CONTRACT == REQUEST_CONTRACT == CLIENT_CONTRACT == CONTRACT


@pytest.mark.parametrize(
    "body",
    [
        {"prompt": PROMPT_TAGS},
        # AC-01: v2 fields smuggled into a body without the v2 discriminator.
        {"prompt": PROMPT_TAGS, "aspect_ratio": "16:9", "text_check": "strict"},
        {"schema_version": "generation-jobs/1", "prompt": PROMPT_TAGS},
        {"schema_version": "generation-jobs/3", "prompt": PROMPT_TAGS},
        {"schema_version": "generation-jobs/0", "prompt": PROMPT_TAGS},
        {"schema_version": "GENERATION-JOBS/2", "prompt": PROMPT_TAGS},
        {"schema_version": "generation-jobs/2 ", "prompt": PROMPT_TAGS},
        {"schema_version": f"generation{HYPHEN}jobs/2", "prompt": PROMPT_TAGS},
        {"schema_version": 2, "prompt": PROMPT_TAGS},
        {"schema_version": None, "prompt": PROMPT_TAGS},
        {"schema_version": ["generation-jobs/2"], "prompt": PROMPT_TAGS},
    ],
)
@pytest.mark.asyncio
async def test_ac01_ac02_a_body_without_the_exact_v2_contract_is_refused_by_name(
    tmp_path: Path, body: dict[str, Any]
) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL)
    async with client_for(build_app(service)) as client:
        response = await post(client, body, versioned=False)
    assert (response.status_code, response.json()) == (
        400,
        {"error": "generation_contract_unsupported"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    "extra",
    [
        # AC-03: v2 discriminator with fields of another shape or name.
        {"aspect": "16:9"},
        {"output_size": {"width": 1024, "height": 1024}},
        {"text_check_mode": "strict"},
        {"size": {"width": 1024, "height": 1024}},
        {"size": 1024},
        {"aspect_ratio": 1.5},
        # AC-11: the wire carries digests, never a path.
        {"input_image": "runs/input.png"},
        {"input_image": "../../.secrets/key.txt"},
        {"input_image": {"path": "../x.png", "media_type": "image/png"}},
        {"input_image": {"sha256": DIGEST_A, "media_type": "image/png", "path": "x.png"}},
        {"input_image": {"sha256": DIGEST_A, "media_type": "image/png", "label": "x"}},
        {"input_image": {"sha256": DIGEST_A}},
        {"user_references": {"sha256": DIGEST_A, "media_type": "image/png"}},
        {"user_references": [DIGEST_A]},
        {"user_references": [{"sha256": DIGEST_A, "media_type": "image/png", "url": "x"}]},
        # AC-24, AC-25: a closed, exact, lowercase ASCII enum.
        {"text_check": "bypass"},
        {"text_check": "false"},
        {"text_check": ""},
        {"text_check": 123},
        {"text_check": True},
        {"text_check": "Strict"},
        {"text_check": "STRICT"},
        {"text_check": f"l{CYRILLIC_E}nient"},
        {"text_check": "strict "},
        # AC-31: permissions and review settings are profile values only.
        {"placement_approval": "automatic"},
        {"preservation_mode": "semantic"},
        {"permitted_change_kinds": ["*"]},
        {"selection": "automatic"},
        {"max_reference_images": 99},
        # AC-26: n is a strict integer.
        {"n": "2"},
        {"n": 1.0},
    ],
)
@pytest.mark.asyncio
async def test_ac03_ac11_ac24_ac25_ac31_a_mistyped_or_unknown_v2_field_is_422(
    tmp_path: Path, extra: dict[str, Any]
) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL)
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS, **extra})
    assert (response.status_code, response.json()) == (422, {"error": "generation_request_invalid"})
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    ("n", "code"),
    [
        (0, "inference_setting_out_of_bounds"),
        (-1, "inference_setting_out_of_bounds"),
        (10_001, "n_exceeds_request_parser_bound"),
    ],
)
@pytest.mark.asyncio
async def test_ac26_n_outside_its_named_bounds_is_refused(
    tmp_path: Path, n: int, code: str
) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL)
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS, "n": n})
    assert (response.status_code, response.json()["error"]) == (400, code)
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


# --- the capability gate: refused by name, never ignored ---------------------------------


VALID_OPTIONAL: dict[str, Any] = {
    "aspect_ratio": "16:9",
    "size": "768x1024",
    "text_check": "strict",
    "expected_text": ("brown mane",),
    "input_image": image(DIGEST_A),
    "user_references": (image(DIGEST_B, label="garment"),),
    "edit_scope": "whole_image",
    "user_mask": RequestMask(DIGEST_C, "image/png"),
    "keep_unchanged": True,
}


def test_the_production_service_refuses_exactly_the_fields_it_does_not_consume(
    tmp_path: Path,
) -> None:
    service = make_service(tmp_path)[0]
    assert service.unsupported_request_fields == tuple(
        field
        for field in OPTIONAL_REQUEST_FIELDS
        # Consumed only with a correction half, which this service lacks.
        if field not in SUPPORTED_REQUEST_FIELDS or field in {"user_mask", "keep_unchanged"}
    )
    for name in service.unsupported_request_fields:
        submission = GenerationSubmission(PROMPT_TAGS, **{name: VALID_OPTIONAL[name]})
        assert refusal(service, submission) == (f"{name}_unsupported", 400)


@pytest.mark.parametrize("name", OPTIONAL_REQUEST_FIELDS)
def test_a_field_outside_the_capability_set_is_refused_by_name_even_when_valid(
    tmp_path: Path, name: str
) -> None:
    service = make_service(
        tmp_path,
        request_capabilities=ALL - {name},
        settings=edit_settings(),
        corrector=StubCorrector(),
        user_mask_pixel_change_threshold=0,
    )[0]
    assert service.unsupported_request_fields == (name,)
    submission = GenerationSubmission(PROMPT_TAGS, **{name: VALID_OPTIONAL[name]})
    assert refusal(service, submission) == (f"{name}_unsupported", 400)
    # The gate runs first: an invalid value of a refused field is still refused by name.
    invalid_fields: dict[str, Any] = {name: "?"}
    invalid = GenerationSubmission(PROMPT_TAGS, **invalid_fields)
    assert refusal(service, invalid) == (f"{name}_unsupported", 400)


@pytest.mark.asyncio
async def test_the_http_route_refuses_an_unsupported_field_before_any_work(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL - {"text_check"})
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS, "text_check": "strict"})
    assert (response.status_code, response.json()) == (400, {"error": "text_check_unsupported"})
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text_fields",
    [{"text_check": "strict"}, {"text_check": "lenient"}, {"expected_text": ["brown mane"]}],
)
async def test_a_text_capability_without_a_checker_is_refused_before_work(
    tmp_path: Path, text_fields: dict[str, Any]
) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL)
    try:
        async with client_for(build_app(service)) as client:
            response = await post(client, {"prompt": PROMPT_TAGS, **text_fields})
        assert (response.status_code, response.json()) == (
            400,
            {"error": "text_verification_unavailable"},
        )
        assert stages.events == [] and store.count_open() == 0
    finally:
        await service.aclose()


def test_service_info_lists_the_refused_fields_in_contract_order(tmp_path: Path) -> None:
    service = make_service(tmp_path, request_capabilities=frozenset({"size", "input_image"}))[0]
    assert service.unsupported_request_fields == (
        "aspect_ratio",
        "text_check",
        "expected_text",
        "user_references",
        "edit_scope",
        "user_mask",
        "keep_unchanged",
    )
    context = SimpleNamespace(
        resolved=SimpleNamespace(
            settings=SimpleNamespace(generation_pipeline=None, correction=None)
        ),
        config_sha256="c" * 64,
    )
    identity = _identity(context, service)  # type: ignore[arg-type]
    assert identity["contract"] == REQUEST_CONTRACT
    assert identity["unsupported_fields"] == [
        "aspect_ratio",
        "text_check",
        "expected_text",
        "user_references",
        "edit_scope",
        "user_mask",
        "keep_unchanged",
    ]
    every = full_service(tmp_path / "all")
    assert _identity(context, every)["unsupported_fields"] == []  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "capabilities",
    [
        {"size"},  # a set, not a frozenset
        frozenset({"size", "output_size"}),
        frozenset({"Size"}),
        ("size",),
    ],
)
def test_an_invalid_capability_set_is_refused_at_construction(
    tmp_path: Path, capabilities: Any
) -> None:
    with pytest.raises(ValueError):
        make_service(tmp_path, request_capabilities=capabilities)


# --- value refusals inside admission ------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"aspect_ratio": "16/9"}, "aspect_ratio_invalid"),
        ({"aspect_ratio": "0:1"}, "aspect_ratio_invalid"),
        ({"aspect_ratio": "16:9 "}, "aspect_ratio_invalid"),
        ({"aspect_ratio": f"{fullwidth('16')}:9"}, "aspect_ratio_invalid"),
        ({"aspect_ratio": "16:9\n"}, "aspect_ratio_invalid"),
        ({"aspect_ratio": "10000:1"}, "aspect_ratio_invalid"),
        ({"aspect_ratio": 1}, "aspect_ratio_invalid"),
        ({"size": "1024X1024"}, "size_invalid"),
        ({"size": "01024x1024"}, "size_invalid"),
        ({"size": "0x1024"}, "size_invalid"),
        ({"size": "-512x512"}, "size_invalid"),
        ({"size": "1024x1024\n"}, "size_invalid"),
        ({"size": f"{fullwidth('1024')}x1024"}, "size_invalid"),
        ({"size": (1024, 1024)}, "size_invalid"),
        ({"size": "1000x1000"}, "size_geometry_unsupported"),  # not a multiple of 16
        ({"size": "2048x512"}, "size_geometry_unsupported"),  # a side above max_side
        ({"size": "1536x1536"}, "size_geometry_unsupported"),  # above max_pixels
        ({"size": "1024x1024", "aspect_ratio": "1:1"}, "output_geometry_conflict"),
        # AC-21/AC-32: only the generator's profile table serves an aspect ratio.
        ({"aspect_ratio": "5:4"}, "aspect_ratio_unsupported_by_generator"),
        ({"aspect_ratio": "100:1"}, "aspect_ratio_unsupported_by_generator"),
        ({"aspect_ratio": "2:2"}, "aspect_ratio_unsupported_by_generator"),
        ({"text_check": "Strict"}, "text_check_invalid"),
        ({"text_check": f"l{CYRILLIC_E}nient"}, "text_check_invalid"),
        ({"text_check": 1}, "text_check_invalid"),
        ({"input_image": image("A" * 64)}, "input_image_invalid"),
        ({"input_image": image("a" * 63)}, "input_image_invalid"),
        ({"input_image": image(DIGEST_A, "image/gif")}, "input_image_invalid"),
        ({"input_image": image(DIGEST_A, "IMAGE/PNG")}, "input_image_invalid"),
        ({"input_image": image(DIGEST_A, label="x")}, "input_image_invalid"),
        ({"input_image": "runs/input.png"}, "input_image_invalid"),
        ({"input_image": {"sha256": DIGEST_A, "media_type": "image/png"}}, "input_image_invalid"),
        ({"user_references": [image(DIGEST_A)]}, "user_references_invalid"),
        ({"user_references": (DIGEST_A,)}, "user_references_invalid"),
        ({"user_references": (image(DIGEST_A, label=" "),)}, "user_references_invalid"),
        ({"user_references": (image(DIGEST_A, label="a\x00b"),)}, "user_references_invalid"),
        ({"user_references": (image(DIGEST_A, label="\ud800"),)}, "user_references_invalid"),
        (
            {"user_references": (image(DIGEST_A, label=b"x"),)},  # type: ignore[arg-type]
            "user_references_invalid",
        ),
        # AC-09: one image is never sent twice, also not as the input image.
        (
            {"user_references": (image(DIGEST_A), image(DIGEST_A, "image/jpeg"))},
            "user_reference_duplicate",
        ),
        (
            {"input_image": image(DIGEST_A), "user_references": (image(DIGEST_A),)},
            "user_reference_duplicate",
        ),
    ],
)
def test_ac09_ac19_ac24_an_out_of_contract_value_is_refused_by_name(
    tmp_path: Path, fields: dict[str, Any], code: str
) -> None:
    service = full_service(tmp_path)
    assert refusal(service, GenerationSubmission(PROMPT_TAGS, **fields)) == (code, 400)


def test_a_label_above_the_prompt_limit_is_refused_as_too_long(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    limit = pipeline_settings().admission.max_prompt_characters
    long_label = (image(DIGEST_A, label="x" * (limit + 1)),)
    assert refusal(service, GenerationSubmission(PROMPT_TAGS, user_references=long_label)) == (
        "user_references_too_long",
        413,
    )


def test_an_admitted_request_keeps_every_value_and_the_default_geometry_when_none_is_sent(
    tmp_path: Path,
) -> None:
    service = full_service(tmp_path)
    references = (image(DIGEST_B, label="garment"), image(DIGEST_C, "image/webp"))
    resolved = service._resolve(
        GenerationSubmission(
            PROMPT_TAGS,
            size="768x1024",
            text_check="off",
            user_references=references,
        )
    )
    assert (resolved.size, resolved.aspect_ratio, resolved.text_check) == ("768x1024", None, "off")
    assert resolved.input_image is None and resolved.user_references == references
    record = resolved.record_document()
    assert record["user_reference_count"] == 2 and "garment" not in json.dumps(record)
    # The edit source is a request of its own: it cannot travel with user references.
    edited = service._resolve(
        GenerationSubmission(PROMPT_TAGS, input_image=image(DIGEST_A, "image/jpeg"))
    )
    assert edited.input_image == image(DIGEST_A, "image/jpeg")
    record = edited.record_document()
    assert record["contract"] == REQUEST_CONTRACT and record["input_image_sha256"] == DIGEST_A
    assert record["user_reference_count"] is None
    default = service._resolve(GenerationSubmission(PROMPT_TAGS))
    generator = pipeline_settings().select_generator(None)[1]
    geometry = generator.output_geometry  # type: ignore[union-attr]
    assert geometry is not None
    assert (default.aspect_ratio, default.size) == (
        geometry.default_aspect_ratio,
        geometry.default_size(),
    )
    assert default.document()["requested"]["size"] is None


# --- B2: the generator's profile table and measured capacity (AC-20 .. AC-23, AC-32) -------


def _with_generator(**update: Any) -> Any:
    settings = pipeline_settings()
    generator = settings.generators[GENERATOR].model_copy(update=update)
    return settings.model_copy(update={"generators": {**settings.generators, GENERATOR: generator}})


DEV_GEOMETRY = cast(GeneratorSettings, pipeline_settings().generators[GENERATOR]).output_geometry
DEV_TABLE = DEV_GEOMETRY.aspect_sizes  # type: ignore[union-attr]


@pytest.mark.parametrize(("aspect", "size"), sorted(DEV_TABLE.items()))
def test_ac21_the_production_service_serves_each_table_aspect_as_its_exact_size(
    tmp_path: Path, aspect: str, size: str
) -> None:
    service = make_service(tmp_path)[0]
    resolved = service._resolve(GenerationSubmission(PROMPT_TAGS, aspect_ratio=aspect))
    assert (resolved.aspect_ratio, resolved.size) == (aspect, size)
    width, height = map(int, size.split("x"))
    left, right = map(int, aspect.split(":"))
    assert width * right == height * left


def test_ac23_a_measured_batch_refuses_a_size_above_the_measured_pixels(tmp_path: Path) -> None:
    generator = cast(GeneratorSettings, pipeline_settings().generators[GENERATOR])
    assert generator.client is not None and generator.client.request.size == "1024x1024"
    measured = GeneratorBatchSettings(
        status="measured",
        measurement_sha256=DIGEST_A,
        measured_binding_sha256=batch_measurement_binding(generator.client),
        parallel_calls=1,
        seconds_per_call=1.0,
    )
    service = make_service(tmp_path / "m", settings=_with_generator(batch=measured))[0]
    assert refusal(service, GenerationSubmission(PROMPT_TAGS, size="1040x1040")) == (
        "size_exceeds_measured_capacity",
        400,
    )
    for size in ("1024x1024", "1280x720", "512x512"):
        assert service._resolve(GenerationSubmission(PROMPT_TAGS, size=size)).size == size
    # Provisional capacity has no measured time to protect: the size bounds alone apply.
    provisional = make_service(tmp_path / "p")[0]
    assert provisional._resolve(GenerationSubmission(PROMPT_TAGS, size="1040x1040")).size == (
        "1040x1040"
    )


def test_ac32_a_replaced_profile_table_alone_drives_admission(tmp_path: Path) -> None:
    table = GeneratorOutputGeometrySettings(
        default_aspect_ratio="5:4", aspect_sizes={"5:4": "1280x1024"}
    )
    service = make_service(tmp_path, settings=_with_generator(output_geometry=table))[0]
    default = service._resolve(GenerationSubmission(PROMPT_TAGS))
    assert (default.aspect_ratio, default.size) == ("5:4", "1280x1024")
    assert refusal(service, GenerationSubmission(PROMPT_TAGS, aspect_ratio="16:9")) == (
        "aspect_ratio_unsupported_by_generator",
        400,
    )


# --- the digest (AC-05 .. AC-09) ----------------------------------------------------------


def _digest(service: GenerationPipelineService, **fields: Any) -> str:
    return service._resolve(GenerationSubmission(**{"prompt": PROMPT_TAGS, **fields})).sha256()


def test_ac06_ac07_ac08_ac09_every_caller_value_and_image_byte_digest_changes_the_digest(
    tmp_path: Path,
) -> None:
    service = full_service(tmp_path)
    settings_ = edit_settings()
    generator = settings_.select_generator(None)[1]
    profile_size = generator.client.request.size
    default_aspect = generator.output_geometry.default_aspect_ratio
    refs = (image(DIGEST_B), image(DIGEST_C))
    variants: dict[str, dict[str, Any]] = {
        "base": {},
        "nfc": {"prompt": f"{PROMPT_TAGS} {NFC}"},
        "nfd": {"prompt": f"{PROMPT_TAGS} {NFD}"},
        # AC-07: an explicit value equal to the profile default is not an absent one.
        "n_default": {"n": settings_.n.default},
        "allow_cloud_false": {"allow_cloud": False},
        "generator_default": {"generator_id": settings_.select_generator(None)[0]},
        "size_default": {"size": profile_size},
        "aspect_default": {"aspect_ratio": default_aspect},
        "aspect_other": {"aspect_ratio": "16:9"},
        "text_check_off": {"text_check": "off"},
        "text_check_lenient": {"text_check": "lenient"},
        "size_other": {"size": "768x1024"},
        "seed": {"seed": 7},
        # AC-08: the declared bytes' digest and media type are bound, not a name.
        "input_a": {"input_image": image(DIGEST_A)},
        "input_a_jpeg": {"input_image": image(DIGEST_A, "image/jpeg")},
        "input_b": {"input_image": image(DIGEST_B)},
        # AC-09: order and labels of the references are part of the request.
        "refs": {"user_references": refs},
        "refs_reversed": {"user_references": refs[::-1]},
        "refs_labelled": {"user_references": (image(DIGEST_B, label="hat"), refs[1])},
        "refs_empty": {"user_references": ()},
    }
    digests = {name: _digest(service, **fields) for name, fields in variants.items()}
    assert len(set(digests.values())) == len(digests), digests
    assert NFC != NFD
    # The resolved values of an explicit default equal the absent ones: only ``requested``
    # tells them apart.
    absent = service._resolve(GenerationSubmission(PROMPT_TAGS)).document()
    explicit = service._resolve(
        GenerationSubmission(PROMPT_TAGS, aspect_ratio=default_aspect)
    ).document()
    assert absent["resolved"] == explicit["resolved"]
    assert absent["requested"] != explicit["requested"]
    # An explicit size equal to the default entry serves the same size, but no aspect ratio.
    sized = service._resolve(GenerationSubmission(PROMPT_TAGS, size=profile_size)).document()
    assert sized["resolved"]["size"] == absent["resolved"]["size"] == profile_size
    assert (sized["resolved"]["aspect_ratio"], absent["resolved"]["aspect_ratio"]) == (
        None,
        default_aspect,
    )


def _shuffled(value: Any, rng: random.Random) -> Any:
    if isinstance(value, dict):
        items = list(value.items())
        rng.shuffle(items)
        return {key: _shuffled(item, rng) for key, item in items}
    if isinstance(value, list):
        return [_shuffled(item, rng) for item in value]
    return value


digests = st.text(HEX, min_size=64, max_size=64)
media = st.sampled_from(sorted({"image/png", "image/jpeg", "image/webp"}))
labels = st.none() | st.sampled_from(["garment", "hat", NFC, NFD, "ảnh 2"])
# An aspect ratio of the profile table, an explicit size or neither (both is a refusal).
geometries = st.one_of(
    st.tuples(st.none(), st.none()),
    st.tuples(st.sampled_from(sorted(DEV_TABLE)), st.none()),
    st.tuples(st.none(), st.sampled_from(["512x512", "768x1024", "1024x768", "1024x1024"])),
)
submissions = st.builds(
    lambda geometry, images, **fields: GenerationSubmission(
        aspect_ratio=geometry[0], size=geometry[1], **images, **fields
    ),
    geometry=geometries,
    prompt=st.sampled_from([PROMPT_TAGS, f"{PROMPT_TAGS} {NFC}", f"{PROMPT_TAGS} {NFD}"])
    | st.text(min_size=1, max_size=40).map(lambda text: f"{PROMPT_TAGS} {text}"),
    n=st.none() | st.just(1),
    seed=st.none() | st.integers(0, 1000),
    allow_cloud=st.none() | st.booleans(),
    text_check=st.none() | st.sampled_from(["lenient", "strict", "off"]),
    # An input image and user references are separate requests (batch E1 admission).
    images=st.one_of(
        st.just({}),
        st.builds(lambda value: {"input_image": value}, st.builds(RequestImage, digests, media)),
        st.builds(
            lambda value: {"user_references": value},
            st.lists(st.builds(RequestImage, digests, media, labels), max_size=4).map(tuple),
        ),
    ),
)


@settings(
    max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(submission=submissions, order=st.randoms(use_true_random=False))
def test_ac05_property_a_stored_request_re_resolves_to_the_same_document_and_digest(
    tmp_path: Path, submission: GenerationSubmission, order: random.Random
) -> None:
    service = full_service(tmp_path)
    try:
        resolved = service._resolve(submission)
    except GenerationPipelineError as error:
        # Only the prompt contract and duplicate digests may refuse a drawn request.
        assert error.code in {"prompt_invalid", "user_reference_duplicate"}
        assume(False)
        return
    document = resolved.document()
    # The digest is the canonical encoding of the document, whatever its key order...
    shuffled = _shuffled(document, order)
    canonical = json.dumps(shuffled, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert resolved.sha256() == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    # ...and the stored document, in any key order, rebuilds the same request.
    stored = json.dumps(request_document(JOB, shuffled), ensure_ascii=False).encode("utf-8")
    for raw in (encode_document(request_document(JOB, document)), stored):
        fields = parse_request(decode_request(raw, job_id=JOB))
        again = service._resolve(submission_from_document(fields))
        assert again.document() == fields == document
        assert again.sha256() == resolved.sha256()
    asyncio.run(service.aclose())


# --- idempotency (AC-28, AC-29) -----------------------------------------------------------


@pytest.mark.asyncio
async def test_ac28_a_changed_v2_field_under_the_same_key_is_409(tmp_path: Path) -> None:
    service, stages, _ = make_service(
        tmp_path, request_capabilities=ALL, text_checker=receipt_capable_text_checker()
    )
    body = {"prompt": PROMPT_TAGS, "size": "768x1024", "text_check": "strict"}
    async with client_for(build_app(service)) as client:
        created = await post(client, body)
        assert created.status_code == 202
        change: dict[str, Any]
        for change in (
            {"size": "1024x768"},
            {"size": None},
            {"text_check": "lenient"},
            {"text_check": None},
            # A changed image is pinned with real parts in test_generation_request_images.
            {"user_references": []},
        ):
            response = await post(client, {**body, **change})
            assert (response.status_code, response.json()) == (
                409,
                {"error": "idempotency_key_reused"},
            ), change
        replay = await post(client, dict(reversed(list(body.items()))))
        assert replay.status_code == 200 and replay.json()["job_id"] == created.json()["job_id"]
    await service.wait_idle()
    assert stages.names().count("plan") == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_ac29_concurrent_identical_v2_submits_create_exactly_one_job(tmp_path: Path) -> None:
    settings_ = edit_settings()
    service, stages, _ = make_service(
        tmp_path,
        reference_stages(settings_),
        settings=settings_,
        corrector=StubCorrector(),
        request_capabilities=ALL,
    )
    fields = {"size": "768x1024", "user_references": [declare(IMAGE_B, label="hat")]}
    parts = [metadata(fields), ("user_reference-0", "image/png", IMAGE_B)]
    async with client_for(build_app(service)) as client:
        responses = await asyncio.gather(*(send(client, parts) for _ in range(4)))
    assert sorted(response.status_code for response in responses) == [200, 200, 200, 202]
    assert len({response.json()["job_id"] for response in responses}) == 1
    await service.wait_idle()
    assert stages.names().count("plan") == 1
    await service.aclose()


# --- durable request and resume (AC-05 stored round trip; Q2 retired schema) --------------


# Resumable jobs carry user references only: an input image starts the edit flow, which a
# resumable profile refuses at admission (an adopted candidate has no seed to resume from).
V2_SUBMISSION = GenerationSubmission(
    PROMPT_TAGS,
    n=2,
    size="768x1024",
    text_check="strict",
    user_references=(image(sha(IMAGE_B), label=NFD), image(sha(IMAGE_C), "image/webp")),
)
V2_IMAGES = (IMAGE_B, IMAGE_C)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text_check", "expected_state"),
    [("off", GenerationJobState.COMPLETED), ("strict", GenerationJobState.NEEDS_REVIEW)],
    ids=["off-completes", "strict-requires-review"],
)
async def test_ac05_a_v2_job_stores_its_request_and_resumes_under_the_same_digest(
    tmp_path: Path, text_check: str, expected_state: GenerationJobState
) -> None:
    settings_ = pipeline_settings()
    crashed = await crash(
        tmp_path,
        at="plan",
        settings=settings_,
        stages=reference_stages(settings_),
        submission=replace(V2_SUBMISSION, text_check=text_check),
        images=V2_IMAGES,
        service_kwargs={
            "request_capabilities": ALL,
            "text_checker": receipt_capable_text_checker(),
        },
    )
    job = job_of(crashed)
    data, _ = crashed.store.read_artifact(crashed.job_id, "request", 0)
    fields = parse_request(decode_request(data, job_id=crashed.job_id))
    assert fields["requested"]["size"] == "768x1024" and fields["requested"]["n"] == 2
    assert fields["requested"]["text_check"] == text_check
    assert [item["label"] for item in fields["user_references"]] == [NFD, None]
    service, second, _ = await restart(
        crashed,
        tmp_path,
        stages=reference_stages(settings_),
        request_capabilities=ALL,
        text_checker=receipt_capable_text_checker(),
    )
    assert second.names()[:2] == ["resume", "plan"]
    final = job_of(crashed)
    assert final.state is expected_state
    assert final.request_sha256 == job.request_sha256
    assert final.record["request"]["size"] == "768x1024"
    if text_check == "strict":
        receipts = final.record["candidate_text"]["candidates"]
        assert receipts and {receipt["reason"] for receipt in receipts.values()} == {
            "text_not_checked"
        }
        assert not final.record.get("pass_proof")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restart_that_no_longer_consumes_a_stored_field_fails_the_job_closed(
    tmp_path: Path,
) -> None:
    settings_ = pipeline_settings()
    crashed = await crash(
        tmp_path,
        at="plan",
        settings=settings_,
        stages=reference_stages(settings_),
        submission=V2_SUBMISSION,
        images=V2_IMAGES,
        service_kwargs={
            "request_capabilities": ALL,
            "text_checker": receipt_capable_text_checker(),
        },
    )
    service, second, recovered = await restart(
        crashed, tmp_path, request_capabilities=ALL - {"text_check"}
    )
    assert recovered == ((crashed.job_id, GenerationJobState.FAILED, REQUEST_UNAVAILABLE),)
    assert second.names() == []
    await service.aclose()


def _plant_request(crashed: Any, document: dict[str, Any]) -> None:
    """Replace the stored request with ``document`` and re-index its digest, so only the
    schema check can refuse it (labelled: simulates a job stored by the v1 build)."""

    store = crashed.store
    artifact = store.artifacts(crashed.job_id, "request")[0]
    data = encode_document(document)
    (store.artifact_root / artifact.relative_path).write_bytes(data)
    with sqlite3.connect(store.database_path) as connection:
        connection.execute(
            "UPDATE generation_artifacts SET sha256 = ?, byte_size = ? "
            "WHERE job_id = ? AND kind = 'request' AND ordinal = 0",
            (hashlib.sha256(data).hexdigest(), len(data), crashed.job_id),
        )
    connection.close()


V1_SUBMISSION = {
    "prompt": PROMPT_TAGS,
    "enhanced_prompt": None,
    "n": 2,
    "generator_id": "flux2-klein",
    "seed": None,
    "allow_cloud": False,
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("document", "cause"),
    [
        (
            {"schema": "generation_request_v1", "job_id": "<job>", "submission": V1_SUBMISSION},
            REQUEST_SCHEMA_RETIRED,
        ),
        (
            {"schema": "generation_request_v1", "job_id": JOB, "submission": V1_SUBMISSION},
            REQUEST_UNAVAILABLE,
        ),
        (
            {"schema": "generation_request_v0", "job_id": "<job>", "submission": V1_SUBMISSION},
            REQUEST_UNAVAILABLE,
        ),
    ],
)
async def test_q2_an_open_v1_job_ends_failed_with_the_retired_schema_named(
    tmp_path: Path, document: dict[str, Any], cause: str
) -> None:
    crashed = await crash(tmp_path, at="plan")
    if document["job_id"] == "<job>":
        document = {**document, "job_id": crashed.job_id}
    _plant_request(crashed, document)
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, GenerationJobState.FAILED, cause),)
    assert second.names() == []
    final = job_of(crashed)
    assert final.state is GenerationJobState.FAILED and final.record["failure"] == cause
    await service.aclose()


def test_a_stored_document_of_another_contract_never_re_verifies(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    document = service._resolve(V2_SUBMISSION).document()
    other = {**document, "contract": "generation-jobs/1"}
    again = service._resolve(submission_from_document(other))
    assert again.document() != other
    asyncio.run(service.aclose())


@pytest.mark.asyncio
async def test_a_v2_route_round_trip_sends_every_field_to_admission(tmp_path: Path) -> None:
    settings_ = edit_settings()
    service, _, _ = make_service(
        tmp_path,
        reference_stages(settings_),
        settings=settings_,
        corrector=StubCorrector(),
        request_capabilities=ALL,
        text_checker=receipt_capable_text_checker(),
    )
    seen: list[GenerationSubmission] = []
    original = service._resolve

    def spy(submission: GenerationSubmission) -> ResolvedSubmission:
        seen.append(submission)
        return original(submission)

    service._resolve = spy  # type: ignore[method-assign]
    edit = {
        "size": "768x1024",
        "text_check": "lenient",
        "input_image": declare(IMAGE_D, "image/jpeg"),
    }
    references = {
        "size": "768x1024",
        "text_check": "lenient",
        "user_references": [declare(IMAGE_B, label="hat"), declare(IMAGE_C, "image/webp")],
    }
    edit_parts = [metadata(edit), ("input_image", "image/jpeg", IMAGE_D)]
    reference_parts = [
        metadata(references),
        ("user_reference-0", "image/png", IMAGE_B),
        ("user_reference-1", "image/webp", IMAGE_C),
    ]
    async with client_for(build_app(service)) as client:
        edited = await send(client, edit_parts, key="k-edit")
        referenced = await send(client, reference_parts, key="k-references")
    assert edited.status_code == referenced.status_code == 202
    expected_edit = GenerationSubmission(
        PROMPT_TAGS,
        size="768x1024",
        text_check="lenient",
        input_image=image(sha(IMAGE_D), "image/jpeg"),
    )
    expected_references = GenerationSubmission(
        PROMPT_TAGS,
        size="768x1024",
        text_check="lenient",
        user_references=(image(sha(IMAGE_B), label="hat"), image(sha(IMAGE_C), "image/webp")),
    )
    # The route screens the request once before reading parts; ``submit`` resolves it again.
    assert seen == [expected_edit, expected_edit, expected_references, expected_references]
    assert edited.json()["request_sha256"] == original(expected_edit).sha256()
    assert referenced.json()["request_sha256"] == original(expected_references).sha256()
    await service.wait_idle()
    await service.aclose()

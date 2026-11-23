"""R-261 relay contracts; explicit model/codec doubles, never inference evidence."""

from __future__ import annotations

import copy
import hashlib
import inspect
import io
import json
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.auto_reference_access as access
import image_correction.deterministic_composite as composite
import image_correction.merged_vlm_contract as merged
from image_correction.contracts import ImageSize
from image_correction.correction_jobs import AutoReferenceRevokedError
from image_correction.editor_contracts import ImageDescriptor, ImageMediaType, ImageRole
from image_correction.flux_prompt_contract import (
    FLUX_CHAT_TEMPLATE_REVISION,
    FLUX_TOKENIZER_FILES,
    FLUX_TOKENIZER_MANIFEST_SHA256,
    FLUX_TOKENIZER_REPOSITORY,
    FLUX_TOKENIZER_REVISION,
    FluxPromptContract,
)
from image_correction.flux_prompt_tokens import FluxPromptTokenCounter, FluxPromptTokenizerError
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

PROJECTION = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/audit_a1_v27_projection.json").read_text(
        encoding="utf-8"
    )
)
RETIRED = {
    "max_atomic_excerpt_units",
    "min_blocking_uncovered_run_units",
    "max_uncovered_unit_fraction",
}


class TokenizerDouble:
    """One token per code point, including a fixed one-token test wrapper."""

    def apply_chat_template(self, messages, **kwargs):
        assert kwargs == {
            "tokenize": False,
            "add_generation_prompt": True,
            "enable_thinking": False,
        }
        return ":" + messages[0]["content"]

    def __call__(self, text, *, truncation):
        assert truncation is False
        return {"input_ids": list(range(len(text)))}

    def reserved_tokens(self):
        return ("<fixture-control>",)


@pytest.mark.parametrize("limit", [127, 769, 2048])
def test_explicit_flux_budget_has_no_source_ceiling(limit):
    counter = FluxPromptTokenCounter(
        model_variant="flux2-klein-4b",
        manifest_sha256="a" * 64,
        tokenizer=TokenizerDouble(),
        limit=limit,
    )
    contract = FluxPromptContract(
        max_tokens=limit,
        repository=FLUX_TOKENIZER_REPOSITORY,
        revision=FLUX_TOKENIZER_REVISION,
        manifest_sha256=FLUX_TOKENIZER_MANIFEST_SHA256,
        files=FLUX_TOKENIZER_FILES,
        chat_template_revision=FLUX_CHAT_TEMPLATE_REVISION,
    )
    assert counter.limit == contract.max_tokens == limit
    assert counter.fits("x" * (limit - 1))
    assert not counter.fits("x" * limit)


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, None])
def test_flux_budget_refuses_invalid_explicit_limits(limit):
    with pytest.raises(FluxPromptTokenizerError):
        FluxPromptTokenCounter(
            model_variant="flux2-klein-4b",
            manifest_sha256="a" * 64,
            tokenizer=TokenizerDouble(),
            limit=limit,
        )
    with pytest.raises(ValueError):
        FluxPromptContract(
            max_tokens=limit,
            repository=FLUX_TOKENIZER_REPOSITORY,
            revision=FLUX_TOKENIZER_REVISION,
            manifest_sha256=FLUX_TOKENIZER_MANIFEST_SHA256,
            files=FLUX_TOKENIZER_FILES,
            chat_template_revision=FLUX_CHAT_TEMPLATE_REVISION,
        )


def test_flux_counter_requires_an_explicit_limit():
    with pytest.raises(TypeError, match="limit"):
        FluxPromptTokenCounter(
            model_variant="flux2-klein-4b",
            manifest_sha256="a" * 64,
            tokenizer=TokenizerDouble(),
        )


@given(
    limit=st.integers(min_value=1, max_value=1100), size=st.integers(min_value=0, max_value=1100)
)
def test_configured_counter_boundary_property(limit, size):
    counter = FluxPromptTokenCounter(
        model_variant="flux2-klein-4b",
        manifest_sha256="a" * 64,
        tokenizer=TokenizerDouble(),
        limit=limit,
    )
    assert counter.fits("x" * size) is (size + 1 <= limit)


def test_measurement_members_are_retired_without_replacement_defaults():
    from image_correction.merged_vlm_service import MergedPlanningLimits
    from image_correction.prompt_enhancement import LedgerExtractionLimits

    assert not RETIRED.intersection(inspect.signature(merged.build_merged_request).parameters)
    assert not RETIRED.intersection(field.name for field in fields(MergedPlanningLimits))
    assert not RETIRED.intersection(field.name for field in fields(LedgerExtractionLimits))


def bind_projection_double(monkeypatch, mode):
    """Use frozen primary schema/text, not a simulated language reader."""
    entry = PROJECTION["modes"][mode]
    enabled = mode == "required"
    values = PROJECTION["planner_values"]
    for name, value in values.items():
        monkeypatch.setattr(merged, name, value, raising=False)
    monkeypatch.setattr(
        merged, "_render_illustrations", lambda: PROJECTION["illustrations"], raising=False
    )
    monkeypatch.setattr(
        merged, "planner_wire_schema_revision", lambda *args, **kwargs: PROJECTION["wire_revision"]
    )
    monkeypatch.setattr(
        merged,
        "project_requirement_planner_wire_schema",
        lambda *args, **kwargs: copy.deepcopy(entry["schema"]),
    )
    from image_correction.prompt_segments import segment_prompt

    monkeypatch.setattr(
        merged,
        "untyped_planner_segments",
        lambda original, **kwargs: tuple(
            replace(item, declared_kind=None) for item in segment_prompt(original)
        ),
    )
    calls = []

    def render(original, enhanced, **kwargs):
        calls.append((original, enhanced, kwargs))
        system = values["_PLANNER_SYSTEM_TEXT"].format(illustrations=PROJECTION["illustrations"])
        if enabled:
            system += (
                values["_PLANNER_FIELDS_TEXT"]
                + values["_PLANNER_COUNT_NOUN_TEXT"]
                + values["_PLANNER_RELATION_TEXT"]
            )
        return SimpleNamespace(
            system_text=system, user_text=json.dumps({"enhanced_prompt_context": None})
        )

    monkeypatch.setattr(merged, "render_requirement_planner_prompt_for_envelopes", render)
    return calls


@pytest.mark.parametrize("mode", ["off", "required"])
def test_merged_projection_carries_full_source_and_model_declarations(monkeypatch, mode):
    calls = bind_projection_double(monkeypatch, mode)
    original = build_prompt_envelope(
        prompt_id="relay-original",
        role=PromptRole.ORIGINAL,
        raw_content=' {"entity": "B52"} ',
        declared_format=PromptFormat.JSON,
    )
    # Frozen-baseline API adapter only; never a runtime/model fallback.
    legacy = (
        {"max_atomic_excerpt_units": 16}
        if "max_atomic_excerpt_units" in inspect.signature(merged.build_merged_request).parameters
        else {}
    )
    request = merged.build_merged_request(
        original,
        (),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=769,
        plan_required=True,
        limits=merged.MergedVlmLimits(4, 200, 200),
        language_fields=mode == "required",
        **legacy,
    )
    rendered = merged.render_merged_request(request)
    payload = json.loads(rendered.user_text)
    assert payload.get("original_prompt") == original.raw_content
    assert payload["original_prompt_sha256"] == original.sha256
    assert payload["original_prompt_format"] == "json"
    assert "entity" not in payload["segments"][0]["text"]
    assert len(calls) == 1 and calls[0][0] is original
    assert not RETIRED.intersection(calls[0][2])
    assert payload["output_schema_revision"] == "merged-vlm-v4+requirement-planner-wire-v13"
    plan = rendered.response_schema["properties"]["plan"]
    assert "coverage_complete" in plan["required"]
    assert '"atomic"' in json.dumps(plan) and '"covered_by"' in json.dumps(plan)
    frozen = PROJECTION["modes"][mode]
    language_fields = mode == "required"
    current_id = merged.merged_template_id(language_fields)
    shared = (
        merged._SYSTEM_WITH_PLAN,
        merged._SYSTEM_WITHOUT_PLAN,
        merged.MERGED_PLANNER_WIRE_REVISION,
        merged._PLANNER_SYSTEM_TEXT,
        merged._render_illustrations(),
    )
    adapter = (merged._PLANNER_SCHEMA_TOKEN, merged._MERGED_PLAN_SCHEMA_PATH)
    tail = (
        (
            merged._PLANNER_FIELDS_TEXT,
            merged._PLANNER_COUNT_NOUN_TEXT,
            merged._PLANNER_RELATION_TEXT,
        )
        if language_fields
        else ()
    )

    def digest(*parts: str) -> str:
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()

    # Invert ae6a52c2: undo the ID bump and remove exactly the two adapter parts.
    historical_id = frozen["merged_template_id"]
    historical_digest = frozen["merged_template_sha256"]
    assert digest(historical_id, *shared, *tail) == historical_digest
    assert digest(historical_id, *shared, *adapter, *tail) != historical_digest
    assert digest(current_id, *shared, *tail) != historical_digest

    expected_id, expected_digest = {
        "off": (
            "merged_vlm_v11",
            "1787fdf4677c558509871d07c45240eda371f595ca9e7c440dbabbd259b65909",
        ),
        "required": (
            "merged_vlm_v12",
            "f0b072046948e21ecef87119681a4cf9e29beef8df5c14a3dcd98a0a5baacb96",
        ),
    }[mode]
    assert current_id == expected_id
    assert digest(current_id, *shared, *adapter, *tail) == expected_digest
    assert merged._template_fingerprint(current_id, language_fields) == expected_digest


def test_missing_model_coverage_is_refused_before_binding():
    with pytest.raises(merged.MergedReplyError, match="plan_invalid"):
        merged.validate_merged_plan(
            {"requirements": [{"segment": 0, "kind": "entity", "excerpt": "B52"}], "non_visual": []}
        )


def test_v13_plan_preserves_atomicity_dependency_and_carrier_fields_at_integration():
    if merged.planner_wire_schema_revision(False) != PROJECTION["wire_revision"]:
        pytest.skip("verify at integration: A2 cbebd5be wire-v13 source is not installed")
    plan = {
        "coverage_complete": True,
        "non_visual": [],
        "requirements": [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "cat",
                "atomic": True,
                "change_kind": "object_remove",
            },
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "no cat",
                "atomic": True,
                "change_kind": "object_remove",
                "depends_on": [0],
                "requested_edit": True,
            },
            {
                "segment": 0,
                "kind": "event",
                "excerpt": "remove",
                "atomic": True,
                "change_kind": "object_remove",
                "depends_on": [0],
                "requested_edit": True,
                "covered_by": [1],
            },
        ],
    }
    parsed = merged.validate_merged_plan(plan)
    assert parsed.coverage_complete is True
    assert all(item.atomic is True for item in parsed.requirements)
    assert tuple(parsed.requirements[-1].covered_by) == (1,)
    assert tuple(parsed.requirements[-1].depends_on) == (0,)


@pytest.mark.parametrize(
    "algorithm,resample",
    [
        ("composite_source", None),
        ("composite_source", "nearest"),
        ("bicubic", "lanczos"),
        ("lanczos", "bicubic"),
    ],
)
def test_transform_refuses_missing_or_inapplicable_filter(algorithm, resample):
    assert "composite_source_resample" in {
        field.name for field in fields(access.ReferenceTransform)
    }
    with pytest.raises(ValueError):
        access.ReferenceTransform(algorithm, 2, 2, 64, 3, "a" * 64, resample)


@pytest.mark.parametrize("resample", ["bilinear", "bicubic", "lanczos"])
def test_filter_is_registered_rederived_and_forgery_refused(monkeypatch, resample):
    """Real private reader/provenance; labelled in-memory store/codec/authority doubles."""
    assert "composite_source_resample" in inspect.signature(access.transformed_reference).parameters

    def png(image):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    source = png(Image.new("RGB", (4, 4), (10, 20, 30)))
    digest = hashlib.sha256(source).hexdigest()
    descriptor = ImageDescriptor(
        image_id="reference-original",
        role=ImageRole.REFERENCE,
        sha256=digest,
        media_type=ImageMediaType.PNG,
        size=ImageSize(width=4, height=4),
        byte_count=len(source),
    )
    blob = access.AutoReferenceBlob(
        "job",
        "bundle",
        "artifact",
        digest,
        "image/png",
        4,
        4,
        len(source),
        "authorization",
        "route",
    )
    original = access.AutomaticReferenceImage(descriptor, blob)
    registered = {original}
    reads, filters = [], []

    def validate(use, image):
        assert use == "use"
        if image not in registered:
            raise AutoReferenceRevokedError("fixture grant refuses unregistered provenance")

    def register(use, prior, result):
        validate(use, prior)
        assert result.transforms[-1].composite_source_resample == resample
        registered.add(result)

    def read(*args, **kwargs):
        reads.append(kwargs)
        return source

    def downscaled(image, size, compress_level, *, source_resample):
        filters.append(source_resample)
        return png(image.rgba.resize(size, composite.RESTORE_RESAMPLE_FILTERS[source_resample]))

    registry = SimpleNamespace(
        validate_auto_reference_image=validate,
        register_auto_reference_transform=register,
        store=SimpleNamespace(read_auto_reference_image=read),
    )
    scope = SimpleNamespace(registry=registry, use="use", lease="lease", consumer=lambda: None)
    monkeypatch.setattr(access, "_scope", lambda: scope)
    monkeypatch.setattr(access, "_admitted", lambda scoped: True)
    monkeypatch.setattr(composite, "downscaled_png", downscaled)
    transformed = access.transformed_reference(
        original,
        image_id="reference-derived",
        algorithm="composite_source",
        width=2,
        height=2,
        max_decode_pixels=64,
        png_compress_level=3,
        composite_source_resample=resample,
    )
    assert filters == [resample, resample]
    assert hashlib.sha256(access._read(transformed)).hexdigest() == transformed.descriptor.sha256
    assert filters == [resample] * 3
    forged = replace(
        transformed,
        transforms=(
            replace(
                transformed.transforms[-1],
                composite_source_resample="bilinear" if resample != "bilinear" else "lanczos",
            ),
        ),
    )
    before = len(reads)
    with pytest.raises(AutoReferenceRevokedError, match="unregistered"):
        access._read(forged)
    assert len(reads) == before

"""R3-GEN-REF-DOWNSCALE: a generation reference is brought to its generator's bound when sent.

Labelled doubles only (``ScriptedStages`` stands in for every model); the downscale itself is
the real ``reference_downscale`` code on real PNG/JPEG bytes. Fail-closed invariant: no
reference above the configured cap, with a side that is not a size multiple or of another
size than the first sent one, reaches the generator, and every sent reference has a record
whose SHA-256 is that of the bytes handed to the generator.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import generation_pipeline
from image_correction.config import (
    FLUX_REFERENCE_MAX_PIXELS,
    GenerationCountReseedSettings,
    GenerationPipelineSettings,
    GenerationReferenceSendSettings,
)
from image_correction.generation_correction_skip import CORRECTION_UNLIFTABLE_CAPS
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import PlanOutcome, PromptOutcome
from image_correction.generation_reference_send import (
    CAP_REFERENCE_SEND_DROPPED,
    REFERENCE_SIZE_MISMATCH,
    ReferenceSendBindingError,
    plan_reference_send,
    verify_sent_bytes,
)
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.generation_retrieval import build_generation_keyword_set
from image_correction.image_headers import read_encoded_image_header
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_downscale import (
    REFERENCE_ASPECT_DISTORTED,
    REFERENCE_DOWNSCALE_UNSUPPORTED,
    downscale_reference_png,
)
from tests.support.generation_polarity import stated_ledger
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_acceptance_doubles import count_ledger
from tests.unit.generation_pipeline_doubles import GENERATOR, pipeline_settings
from tests.unit.test_generation_count_reseed import RESEED, VERIFIER_STATUS_GATE, count_miss
from tests.unit.test_generation_pipeline_failures import (
    PAIR,
    dated,
    finished,
    retrieval_setup,
)
from tests.unit.test_generation_resume_pipeline import (
    DATED,
    _clone,
    crash,
    job_of,
    restart,
)
from tests.unit.test_generation_retrieval import PLANNER, _keyword_set, retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
State = GenerationJobState


def _profiles_with_a_pipeline() -> dict[str, dict[str, Any]]:
    """Every committed profile or overlay that carries a ``generation_pipeline`` section."""

    found: dict[str, dict[str, Any]] = {}
    for path in sorted(tracked_configs(ROOT, "*.y*ml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "generation_pipeline" in raw:
            found[path.relative_to(ROOT).as_posix()] = raw
    return found


# Exempt from the listener cross-check, each with its reason; any other profile must be checked.
NO_LISTENER_PROFILES = {
    "configs/external-sglang-qwen-image-2-1.example.yaml": (
        "external SGLang server: no local listener profile; its own bound is not in this file"
    ),
}
PARTIAL_OVERLAYS = {
    # Every other overlay below configs/ (the Vast arm and flow overlays) is found by directory.
    **{
        name: "overlay merged onto a full profile"
        for name in _profiles_with_a_pipeline()
        if is_partial_overlay(name)
    },
    "configs/overlays/gemini-generator.example.yaml": "overlay merged onto a base profile",
    "configs/overlays/route-a-generation.example.yaml": "overlay merged onto a base profile",
    "configs/overlays/route-a-generation-context.example.yaml": (
        "overlay applied after route-a-generation; changes only concept_selection values"
    ),
    "configs/overlays/route-a-local-vlm.example.yaml": (
        "overlay applied to a copy of dev.yaml; changes only the concept_selection provider"
    ),
    "configs/overlays/route-a-measurement.example.yaml": (
        "overlay applied last to a copy of dev.yaml; declares no reference_send or listener"
    ),
    "configs/overlays/model-memory-pass.example.yaml": (
        "overlay merged onto a base profile; carries only the model_memory_pass block"
    ),
}
PROFILES = tuple(name for name in _profiles_with_a_pipeline() if name not in PARTIAL_OVERLAYS)
CAP = 1_048_576
SEND = GenerationReferenceSendSettings(
    max_pixels=CAP,
    size_multiple=16,
    max_decode_pixels=16_777_216,
    max_aspect_error=0.02,
    size_policy="keep_first_size",
    # Decision 349: a long side is chosen (above every test image), so a reference above the
    # hardware bound still shrinks to it; the unset case is tested on its own below.
    reference_long_side=8192,
)


def send_settings(**updates: Any) -> GenerationReferenceSendSettings:
    return SEND.model_copy(update=updates)


# The committed profiles state ``per_reference``; the one-size rule stays available and tested.
KEEP_FIRST = send_settings(size_policy="keep_first_size")


# --- image builders ----------------------------------------------------------------------


def encode(image: Image.Image, fmt: str = "PNG", **options: Any) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format=fmt, **options)
        return output.getvalue()


def gradient(width: int, height: int, mode: str = "RGB") -> Image.Image:
    """A non-uniform image, so a wrong resampling or a crop changes decoded pixels."""

    image = Image.new("RGB", (width, height))
    image.putdata(
        [
            (x * 255 // max(width, 1), y * 255 // max(height, 1), 90)
            for y in range(height)
            for x in range(width)
        ]
    )
    return image if mode == "RGB" else image.convert(mode)


def record(index: int, data: bytes, width: int, height: int, media: str = "image/png"):
    digest = hashlib.sha256(data).hexdigest()
    return GenerationReferenceRecord(
        roster_index=index,
        reference_asset_id=f"asset-{index}",
        reference_version_id=f"asset-{index}-v1",
        blob_id=digest,
        media_type=media,  # type: ignore[arg-type]
        width=width,
        height=height,
        byte_size=len(data),
        record_id=f"record-{index}",
        keyword_ids=("k1",),
        requirement_ids=("req-1",),
        subject=f"subject {index}",
        reference_role="component_evidence",
        binding_strength="must_match",
        allowed_transfers=("geometry",),
        fusion=0.9,
        raw_cosine=0.9,
        rights_policy_id="rights-1",
        rights_version_id="rights-1-v1",
        rights_payload_sha256="a" * 64,
        license_id=None,
        rights_holder=None,
        attribution_duties=(),
    )


def plan_of(images: list[bytes | tuple[bytes, int, int, str]], **kwargs: Any):
    """Plan ``images`` (bytes, or bytes with its declared size and media type)."""

    family = kwargs.pop("family", "flux2")
    settings_ = kwargs.pop("settings", SEND)
    records = []
    blobs: dict[str, bytes] = {}
    for position, item in enumerate(images, start=1):
        if isinstance(item, tuple):
            data, width, height, media = item
        else:
            data = item
            header = read_encoded_image_header(data, max_image_pixels=settings_.max_decode_pixels)
            width, height, media = header.width, header.height, header.media_type
        made = record(position, data, width, height, media)
        records.append(made)
        blobs[made.blob_id] = data
    return plan_reference_send(records, blobs, settings_, family=family), blobs


def sent_header(data: bytes):
    return read_encoded_image_header(data, max_image_pixels=CAP)


# --- the downscale rule (unit) --------------------------------------------------------------


def test_a_reference_exactly_at_the_cap_with_multiple_sides_is_sent_unchanged() -> None:
    original = encode(gradient(1024, 1024))
    plan, _ = plan_of([original])
    assert plan.payloads == (original,)
    (entry,) = plan.sent
    assert entry["downscaled"] is False
    assert entry["sent_sha256"] == entry["original_sha256"] == hashlib.sha256(original).hexdigest()
    assert (entry["sent_width"], entry["sent_height"]) == (1024, 1024) and not plan.dropped


def test_a_reference_one_pixel_row_above_the_cap_is_downscaled_to_the_bound() -> None:
    original = encode(gradient(1024, 1025))  # 1,049,600 px > 1,048,576
    plan, _ = plan_of([original])
    (entry,) = plan.sent
    assert entry["downscaled"] is True
    width, height = entry["sent_width"], entry["sent_height"]
    assert width * height <= CAP and width % 16 == 0 and height % 16 == 0
    assert width <= 1024 and height <= 1025  # never upscaled
    assert (width, height) == (
        sent_header(plan.payloads[0]).width,
        sent_header(plan.payloads[0]).height,
    )
    assert entry["original_sha256"] != entry["sent_sha256"]
    assert entry["sent_sha256"] == hashlib.sha256(plan.payloads[0]).hexdigest()


def test_a_fitting_reference_with_odd_sides_is_rounded_down_to_the_size_multiple() -> None:
    plan, _ = plan_of([encode(gradient(1000, 1000))])
    (entry,) = plan.sent
    assert (entry["sent_width"], entry["sent_height"]) == (992, 992) and entry["downscaled"]


def test_the_downscale_is_the_correction_paths_lanczos_and_never_crops() -> None:
    original = encode(gradient(1600, 1200))
    plan, _ = plan_of([original])
    (entry,) = plan.sent
    target = (entry["sent_width"], entry["sent_height"])
    assert plan.payloads[0] == downscale_reference_png(
        original, target, max_decode_pixels=16_777_216
    )
    expected = gradient(1600, 1200).resize(target, Image.Resampling.LANCZOS)
    with Image.open(io.BytesIO(plan.payloads[0])) as decoded:
        assert decoded.convert("RGB").tobytes() == expected.tobytes()
    # the aspect ratio is kept (no crop, no pad): 4:3 within the configured tolerance
    assert abs(target[0] * 1200 / (target[1] * 1600) - 1.0) <= SEND.max_aspect_error


def test_an_extreme_aspect_ratio_that_fits_is_kept_and_one_that_cannot_be_rounded_is_dropped() -> (
    None
):
    wide = encode(gradient(8192, 64))  # 524,288 px, both sides multiples of 16: unchanged
    plan, _ = plan_of([wide])
    assert plan.payloads == (wide,) and not plan.dropped
    thin = encode(gradient(4000, 100))  # 100 rounds to 96/112: 4%/12% aspect error > 2%
    plan, _ = plan_of([thin])
    assert plan.records == () and plan.payloads == ()
    assert [item["reason"] for item in plan.dropped] == [REFERENCE_ASPECT_DISTORTED]


def test_an_exif_oriented_reference_that_needs_resizing_is_dropped_with_the_closed_code() -> None:
    exif = Image.Exif()
    exif[274] = 6
    data = encode(gradient(1600, 1200), "JPEG", exif=exif)
    plan, _ = plan_of([data])
    assert plan.sent == () and plan.dropped[0]["reason"] == REFERENCE_DOWNSCALE_UNSUPPORTED
    assert plan.dropped[0]["original_sha256"] == hashlib.sha256(data).hexdigest()


def test_a_palette_and_a_transparent_png_that_need_resizing_are_dropped_not_guessed() -> None:
    palette = encode(gradient(1200, 900).convert("P"))
    translucent = Image.new("RGBA", (1200, 900), (10, 20, 30, 128))
    plan, _ = plan_of([palette, encode(translucent)])
    assert plan.sent == ()
    assert [item["reason"] for item in plan.dropped] == [REFERENCE_DOWNSCALE_UNSUPPORTED] * 2


def test_an_opaque_rgba_png_stays_rgba_and_a_palette_png_that_fits_is_sent_as_it_is() -> None:
    opaque = encode(gradient(1600, 1200, "RGBA"))
    palette_fits = encode(gradient(256, 256).convert("P"))
    plan, _ = plan_of([opaque])
    with Image.open(io.BytesIO(plan.payloads[0])) as decoded:
        assert decoded.mode == "RGBA"
    plan, _ = plan_of([palette_fits])
    assert plan.payloads == (palette_fits,)  # fits and multiples: no decode, as on correction


def test_references_of_different_sizes_keep_the_first_size_and_drop_the_rest_in_order() -> None:
    a, b = encode(gradient(1600, 1200)), encode(gradient(1000, 1000))
    c = encode(Image.new("RGB", (1600, 1200), (5, 6, 7)))
    plan, _ = plan_of([a, b, c])
    assert [item["source_roster_index"] for item in plan.sent] == [1, 3]
    assert [item["roster_index"] for item in plan.sent] == [1, 2]
    assert [item.roster_index for item in plan.records] == [1, 2]
    assert [item.reference_asset_id for item in plan.records] == ["asset-1", "asset-3"]
    assert plan.dropped == (
        {
            "source_roster_index": 2,
            "reference_asset_id": "asset-2",
            "original_sha256": hashlib.sha256(b).hexdigest(),
            "reason": REFERENCE_SIZE_MISMATCH,
        },
    )
    sizes = {(item["sent_width"], item["sent_height"]) for item in plan.sent}
    assert len(sizes) == 1  # never resized to force a match, never padded


def test_the_first_sent_reference_is_the_anchor_even_when_an_earlier_one_was_dropped() -> None:
    thin = encode(gradient(4000, 100))
    a, b = encode(gradient(1000, 1000)), encode(gradient(1600, 1200))
    plan, _ = plan_of([thin, a, b])
    assert [item["source_roster_index"] for item in plan.sent] == [2]
    assert {item["source_roster_index"]: item["reason"] for item in plan.dropped} == {
        1: REFERENCE_ASPECT_DISTORTED,
        3: REFERENCE_SIZE_MISMATCH,
    }


def test_per_reference_downscales_each_reference_on_its_own_and_drops_none_for_size() -> None:
    policy = send_settings(size_policy="per_reference")
    a, b = encode(gradient(1600, 1200)), encode(gradient(1000, 1000))
    c = encode(gradient(2400, 800))  # 3:1, rounded to multiples of 16 within the tolerance
    plan, _ = plan_of([a, b, c], settings=policy)
    assert not plan.dropped and [item["source_roster_index"] for item in plan.sent] == [1, 2, 3]
    sizes = [(item["sent_width"], item["sent_height"]) for item in plan.sent]
    assert len(set(sizes)) == 3  # each keeps its own geometry: no crop, no pad, no common size
    for entry, payload in zip(plan.sent, plan.payloads, strict=True):
        assert entry["sent_width"] * entry["sent_height"] <= CAP
        ratio = entry["sent_width"] * entry["original_height"]
        assert abs(ratio / (entry["sent_height"] * entry["original_width"]) - 1) <= 0.02
        assert hashlib.sha256(payload).hexdigest() == entry["sent_sha256"]
    # The one-size rule is the only policy that drops for a size mismatch.
    plan, _ = plan_of([a, b, c], settings=send_settings(size_policy="keep_first_size"))
    assert {item["reason"] for item in plan.dropped} == {REFERENCE_SIZE_MISMATCH}
    assert len(plan.sent) == 1


def test_a_reference_above_the_decode_ceiling_is_dropped_before_any_decode() -> None:
    policy = send_settings(max_pixels=262_144, max_decode_pixels=400_000)
    plan, _ = plan_of([(encode(gradient(800, 800)), 800, 800, "image/png")], settings=policy)
    assert plan.sent == ()
    assert plan.dropped[0]["reason"] == REFERENCE_DOWNSCALE_UNSUPPORTED


def test_a_non_default_cap_and_multiple_are_honoured() -> None:
    policy = send_settings(max_pixels=262_144, size_multiple=32, max_aspect_error=0.05)
    plan, _ = plan_of([encode(gradient(1600, 1200))], settings=policy)
    (entry,) = plan.sent
    assert entry["sent_width"] * entry["sent_height"] <= 262_144
    assert entry["sent_width"] % 32 == 0 and entry["sent_height"] % 32 == 0
    assert plan.document["max_pixels"] == 262_144 and plan.document["size_multiple"] == 32


def test_a_qwen_image_reference_is_never_resized_and_one_above_the_cap_is_dropped() -> None:
    fits = encode(gradient(1000, 700))  # not multiples: still sent as it is
    big = encode(gradient(1600, 1200))
    other = encode(gradient(640, 480))
    plan, _ = plan_of([fits, big, other], family="qwen_image")
    assert [item["source_roster_index"] for item in plan.sent] == [1, 3]  # no size rule either
    assert plan.payloads == (fits, other) and not any(item["downscaled"] for item in plan.sent)
    assert [item["reason"] for item in plan.dropped] == [REFERENCE_DOWNSCALE_UNSUPPORTED]
    assert plan.document["family"] == "qwen_image"


def test_a_qwen_image_reference_exactly_at_the_cap_is_sent_and_one_pixel_row_above_is_not() -> None:
    at_cap = encode(gradient(1024, 1024))
    above = encode(gradient(1024, 1025))
    plan, _ = plan_of([at_cap, above], family="qwen_image")
    assert plan.payloads == (at_cap,)
    assert [item["source_roster_index"] for item in plan.dropped] == [2]


def test_the_plan_binds_the_sent_bytes_and_refuses_other_bytes() -> None:
    plan, _ = plan_of(
        [encode(gradient(1600, 1200)), encode(Image.new("RGB", (1600, 1200), (9, 8, 7)))]
    )
    verify_sent_bytes(plan, plan.payloads)
    assert plan.document["judged_against"] == "original"
    with pytest.raises(ReferenceSendBindingError):
        verify_sent_bytes(plan, plan.payloads[:1])
    with pytest.raises(ReferenceSendBindingError):
        verify_sent_bytes(plan, (plan.payloads[0], plan.payloads[1] + b"x"))
    with pytest.raises(ReferenceSendBindingError):
        verify_sent_bytes(plan, tuple(reversed(plan.payloads)))
    flipped = bytearray(plan.payloads[0])
    flipped[-20] ^= 0x01  # same length, one bit different
    with pytest.raises(ReferenceSendBindingError):
        verify_sent_bytes(plan, (bytes(flipped), plan.payloads[1]))
    records = [record(1, b"not the bytes", 4, 4)]
    with pytest.raises(ReferenceSendBindingError):
        plan_reference_send(records, {records[0].blob_id: b"changed"}, SEND, family="flux2")
    with pytest.raises(ReferenceSendBindingError):
        plan_reference_send(records, {}, SEND, family="flux2")
    with pytest.raises(ReferenceSendBindingError):
        plan_reference_send([], {}, SEND, family="gemini")


def test_the_plan_is_deterministic_and_its_digest_follows_every_setting() -> None:
    data = encode(gradient(1600, 1200))
    first, _ = plan_of([data])
    again, _ = plan_of([data])
    assert first.payloads == again.payloads and first.sha256 == again.sha256
    other, _ = plan_of([data], settings=send_settings(max_pixels=262_144))
    assert other.sha256 != first.sha256
    other, _ = plan_of([data], settings=send_settings(size_policy="per_reference"))
    assert other.sha256 != first.sha256


@settings(max_examples=25, deadline=None)
@given(
    width=st.integers(1, 1700),
    height=st.integers(1, 1700),
    policy=st.sampled_from(["keep_first_size", "per_reference"]),
)
def test_property_every_sent_reference_fits_the_bound_or_is_dropped_with_a_closed_reason(
    width: int, height: int, policy: str
) -> None:
    data = encode(Image.new("RGB", (width, height), (1, 2, 3)))
    plan, _ = plan_of([data], settings=send_settings(size_policy=policy))
    assert len(plan.sent) + len(plan.dropped) == 1
    for entry, payload in zip(plan.sent, plan.payloads, strict=True):
        assert entry["sent_width"] * entry["sent_height"] <= CAP
        assert entry["sent_width"] % 16 == 0 and entry["sent_height"] % 16 == 0
        assert entry["sent_width"] <= width and entry["sent_height"] <= height
        assert entry["sent_sha256"] == hashlib.sha256(payload).hexdigest()
        header = sent_header(payload)
        assert (header.width, header.height) == (entry["sent_width"], entry["sent_height"])
    for entry in plan.dropped:
        assert entry["reason"] in {REFERENCE_DOWNSCALE_UNSUPPORTED, REFERENCE_ASPECT_DISTORTED}


# --- configuration -----------------------------------------------------------------------------


def _block() -> dict[str, Any]:
    return SEND.model_dump(mode="python")


def test_the_pipeline_requires_the_reference_send_block() -> None:
    values = pipeline_settings().model_dump(mode="python")
    del values["reference_send"]
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate(values)


@pytest.mark.parametrize("name", sorted(set(_block()) - {"reference_long_side"}))
def test_every_reference_send_setting_must_be_declared(name: str) -> None:
    values = _block()
    del values[name]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationReferenceSendSettings.model_validate(values)


@pytest.mark.parametrize(
    "updates",
    [
        {"max_pixels": 0},
        {"max_pixels": 1_048_576.0},
        {"max_pixels": "1048576"},
        {"max_pixels": True},
        {"size_multiple": 0},
        {"size_multiple": 2048},  # size_multiple**2 above max_pixels
        {"max_decode_pixels": 1_048_575},  # below max_pixels
        {"max_decode_pixels": 67_108_865},
        {"max_aspect_error": 0.0},
        {"max_aspect_error": 1.0},
        {"max_aspect_error": float("nan")},
        {"max_aspect_error": 1},
        {"size_policy": "crop_to_first"},
        {"size_policy": "send_none"},  # retired value
        {"size_policy": None},
        {"extra": 1},
    ],
)
def test_reference_send_refuses_invalid_values(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GenerationReferenceSendSettings.model_validate({**_block(), **updates})


def test_a_non_default_reference_send_block_is_accepted_and_reaches_the_pipeline() -> None:
    custom = {
        "reference_long_side": None,
        "max_pixels": 262_144,
        "size_multiple": 32,
        "max_decode_pixels": 4_194_304,
        "max_aspect_error": 0.05,
        "size_policy": "keep_first_size",
    }
    parsed = GenerationReferenceSendSettings.model_validate(custom)
    assert parsed.model_dump() == custom
    assert pipeline_settings(reference_send=parsed).reference_send.max_pixels == 262_144


def _listeners(raw: Mapping[str, Any]) -> list[tuple[str, int]]:
    editor = raw.get("editor") or {}
    services = editor.get("local_services") or {}
    return [
        (name, value["source_max_pixels"])
        for name, value in services.items()
        if isinstance(value, dict)
        and value.get("backend") in {"flux2_klein_native_mask", "qwen_image_2_1"}
    ]


def _cap_violations(raw: Mapping[str, Any]) -> list[str]:
    cap = raw["generation_pipeline"]["reference_send"]["max_pixels"]
    return [name for name, limit in _listeners(raw) if cap > limit]


@pytest.mark.parametrize("profile", PROFILES)
def test_every_committed_profile_states_a_cap_its_generator_listeners_accept(profile: str) -> None:
    raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    block = GenerationReferenceSendSettings.model_validate(
        raw["generation_pipeline"]["reference_send"]
    )
    assert block.size_policy == "per_reference"
    assert _cap_violations(raw) == []
    if profile not in NO_LISTENER_PROFILES:
        assert _listeners(raw), "the profile names a generator listener to check against"


def test_the_exempt_profiles_are_exactly_the_ones_that_need_it() -> None:
    discovered = _profiles_with_a_pipeline()
    assert set(NO_LISTENER_PROFILES) | set(PARTIAL_OVERLAYS) <= set(discovered)
    assert len(PROFILES) >= 6  # a profile that moved out of the glob would shrink this
    for name in NO_LISTENER_PROFILES:
        assert not _listeners(discovered[name])
    for name in PARTIAL_OVERLAYS:  # an overlay that gains its own block must be checked
        assert "reference_send" not in (discovered[name]["generation_pipeline"] or {})
    for name in set(PROFILES) - set(NO_LISTENER_PROFILES):
        assert _listeners(discovered[name])


def test_the_listener_cross_check_refuses_a_cap_above_a_listener_bound() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["editor"]["local_services"]["flux2-klein"]["source_max_pixels"] = CAP - 1
    assert _cap_violations(raw) == ["flux2-klein"]


def test_the_dropped_reference_cap_is_one_a_correction_cannot_lift() -> None:
    assert CAP_REFERENCE_SEND_DROPPED in CORRECTION_UNLIFTABLE_CAPS


def _with_client_decode_bound(bound: int, *, enabled: bool = True) -> dict[str, Any]:
    values = pipeline_settings().model_dump(mode="python")
    block = values["generators"][GENERATOR]["client"]["reference_generation"]
    block["enabled"], block["max_reference_pixels"] = enabled, bound
    return values


def test_the_plan_decode_bound_cannot_exceed_a_clients_reference_decode_bound() -> None:
    # Acceptance decodes the ORIGINAL of a sent reference up to the client's bound: a plan that
    # decodes (and sends) a larger original would fail the job after generation.
    plan = SEND.max_decode_pixels
    values = _with_client_decode_bound(plan - 1)
    with pytest.raises(ValidationError, match="max_decode_pixels exceeds generator"):
        GenerationPipelineSettings.model_validate(values)
    for bound in (plan, plan + 1):
        accepted = GenerationPipelineSettings.model_validate(_with_client_decode_bound(bound))
        assert accepted.reference_send.max_decode_pixels == plan
    # A generator that cannot receive references has no decode to bound.
    off = GenerationPipelineSettings.model_validate(_with_client_decode_bound(1, enabled=False))
    assert off.reference_send.max_decode_pixels == plan


def _with_send_cap(cap: int, *, enabled: bool = True, client_bound: int = 2**40) -> dict[str, Any]:
    values = pipeline_settings().model_dump(mode="python")
    block = values["generators"][GENERATOR]["client"]["reference_generation"]
    block["enabled"], block["max_reference_pixels"] = enabled, client_bound
    values["reference_send"]["max_pixels"] = cap
    # The decode bound sits above any cap tested here; it is not what these cases check.
    values["reference_send"]["max_decode_pixels"] = 67_108_864
    return values


def test_the_send_cap_has_no_source_ceiling_of_its_own() -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): only the generators that receive references bound it."""

    wide = GenerationReferenceSendSettings.model_validate(
        {**_block(), "max_pixels": FLUX_REFERENCE_MAX_PIXELS * 4}
    )
    assert wide.max_pixels == FLUX_REFERENCE_MAX_PIXELS * 4


def test_a_flux_generator_holds_the_send_cap_to_its_artifact_reference_area() -> None:
    GenerationPipelineSettings.model_validate(_with_send_cap(FLUX_REFERENCE_MAX_PIXELS))
    with pytest.raises(ValidationError, match=r"FLUX\.2 reference area"):
        GenerationPipelineSettings.model_validate(_with_send_cap(FLUX_REFERENCE_MAX_PIXELS + 1))


def test_a_client_reference_bound_still_bounds_the_send_cap_through_the_decode_bound() -> None:
    values = _with_send_cap(CAP, client_bound=CAP - 1)
    values["reference_send"]["max_decode_pixels"] = CAP
    with pytest.raises(ValidationError, match="max_decode_pixels exceeds generator"):
        GenerationPipelineSettings.model_validate(values)


def test_a_generator_that_cannot_receive_references_leaves_the_send_cap_unbounded() -> None:
    off = GenerationPipelineSettings.model_validate(
        _with_send_cap(FLUX_REFERENCE_MAX_PIXELS * 4, enabled=False, client_bound=1)
    )
    assert off.reference_send.max_pixels == FLUX_REFERENCE_MAX_PIXELS * 4


@pytest.mark.asyncio
async def test_a_text_only_call_records_that_no_reference_was_transmitted(tmp_path: Path) -> None:
    sizes = {"cat-1": (2000, 1500), "hat-1": (2000, 1500), "cat-2": (2000, 1500)}
    settings_, stages, _ = sized_setup(sizes)
    stages.prompt_override = PromptOutcome(
        generator_prompt=PAIR,
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=("roster_over_budget",),
        enhancer_saw=(),
        lineage={},
    )
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    document = job.record["reference_send"]
    assert document["transmitted"] is False and len(document["sent"]) == 3
    assert stages.calls["generate_args"][0][2] == ()  # nothing reached the generator
    await service.aclose()


@pytest.mark.asyncio
async def test_a_count_reseed_round_sends_the_recorded_downscaled_bytes(tmp_path: Path) -> None:
    prompt, ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    assert ledger.language_fields is not None
    counts = {
        item.item: item.count for item in ledger.language_fields.items if item.count is not None
    }
    ledger = stated_ledger(ledger)
    assert ledger.language_fields is not None
    ledger = ledger.model_copy(
        update={
            "language_fields": ledger.language_fields.model_copy(
                update={
                    "items": tuple(
                        item.model_copy(update={"count": counts[item.item]})
                        if item.item in counts
                        else item
                        for item in ledger.language_fields.items
                    )
                }
            )
        }
    )
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=envelope,
        planner_settings=PLANNER,
        settings=retrieval_settings(),
        enhanced=None,
    )
    horses = keyword_set.keywords[0].requirement_id
    refs = {
        horses: [
            Ref("h-1", raw=0.9, width=2000, height=1500),
            Ref("h-2", raw=0.8, width=1000, height=1000),
        ]
    }
    settings_, stages, _ = retrieval_setup(refs)
    stages.reference_family = "flux2"
    stages.reference_max_pixels = SEND.max_decode_pixels
    settings_ = settings_.model_copy(
        update={"count_reseed": GenerationCountReseedSettings.model_validate(RESEED)}
    )
    stages.settings = settings_
    stages.transport = count_miss(below=2)  # candidates 0 and 1 miss only the count
    stages.count_gate = VERIFIER_STATUS_GATE
    stages.plan_override = PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner")
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, prompt=prompt, n=2, seed=0)
    assert job.state is State.COMPLETED, job.record
    assert len(stages.calls["accept_args"]) == 2  # the first round, then one reseed round
    document = job.record["reference_send"]
    expected = [entry["sent_sha256"] for entry in document["sent"]]
    assert len(expected) == 2 and document["transmitted"] is True
    assert all(entry["downscaled"] for entry in document["sent"])
    calls = stages.calls["generate_args"]
    assert len(calls) >= 2  # the reseed round called the generator again
    for _call, _prompt, sent in calls:
        # Every round, the retried one included, hands over the recorded downscaled bytes.
        assert [hashlib.sha256(item).hexdigest() for item in sent] == expected
        assert all(
            hashlib.sha256(item).hexdigest() != entry["original_sha256"]
            for item, entry in zip(sent, document["sent"], strict=True)
        )
    await service.aclose()


# --- the pipeline (end to end, labelled doubles) -------------------------------------------------


def sized_setup(
    sizes: Mapping[str, tuple[int, int]], *, family: str | None = "flux2", **changes: Any
):
    """A retrieval of cat-1, hat-1, cat-2 (bundle order) whose served images have ``sizes``."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)

    def ref(record_id: str, raw: float) -> Ref:
        width, height = sizes[record_id]
        return Ref(record_id, raw=raw, width=width, height=height)

    refs = {
        cat: [ref("cat-1", 0.9), ref("cat-2", 0.8)],
        hat: [ref("hat-1", 0.85)],
    }
    base, stages, service = retrieval_setup(refs)
    if changes:
        base = base.model_copy(update=changes)
        stages.settings = base
    stages.reference_family = family
    stages.reference_max_pixels = SEND.max_decode_pixels
    return base, stages, service


def originals(service: Any) -> dict[str, bytes]:
    """The served bytes by SHA-256 (what the generation record calls ``original_sha256``)."""

    return {hashlib.sha256(item).hexdigest(): item for item in service.served_bytes()}


@pytest.mark.asyncio
async def test_oversize_references_reach_the_generator_downscaled_and_recorded(
    tmp_path: Path,
) -> None:
    sizes = {"cat-1": (2000, 1500), "hat-1": (2000, 1500), "cat-2": (2000, 1500)}
    settings_, stages, _ = sized_setup(sizes)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    _call, prompt, sent = stages.calls["generate_args"][0]
    document = job.record["reference_send"]
    assert document["transmitted"] is True and document["dropped"] == []
    assert len(sent) == len(document["sent"]) == 3
    for payload, entry in zip(sent, document["sent"], strict=True):
        header = read_encoded_image_header(payload, max_image_pixels=CAP)
        assert header.width * header.height <= CAP  # nothing above the bound reaches FLUX
        assert (header.width, header.height) == (entry["sent_width"], entry["sent_height"])
        assert hashlib.sha256(payload).hexdigest() == entry["sent_sha256"]
        assert len(payload) == entry["sent_byte_count"]
        assert (entry["original_width"], entry["original_height"]) == (2000, 1500)
        assert entry["original_sha256"] != entry["sent_sha256"] and entry["downscaled"]
    assert prompt.count("Image 1 ") == prompt.count("Image 3 ") == 1
    # Acceptance judged the ORIGINAL bytes, in send order, and said so.
    accepted = stages.calls["accept_args"][0]["references"]
    assert document["judged_against"] == "original"
    assert [hashlib.sha256(item.image.data).hexdigest() for item in accepted] == [
        entry["original_sha256"] for entry in document["sent"]
    ]
    # The trim and the licence still bind the bundle (the original bytes' bundle).
    trim = job.record["retrieval"]["reference_trim"]
    assert trim["sent"] == [entry["reference_asset_id"] for entry in document["sent"]]
    assert len(trim["sent"]) == 3 and CAP_REFERENCE_SEND_DROPPED not in job.record["caps"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_reference_of_another_size_is_dropped_capped_and_the_roster_names_what_is_sent(
    tmp_path: Path,
) -> None:
    sizes = {"cat-1": (1600, 1200), "hat-1": (1000, 1000), "cat-2": (1600, 1200)}
    settings_, stages, _ = sized_setup(sizes, reference_send=KEEP_FIRST)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert CAP_REFERENCE_SEND_DROPPED in job.record["caps"]
    document = job.record["reference_send"]
    assert document["size_policy"] == "keep_first_size"
    assert [item["reason"] for item in document["dropped"]] == [REFERENCE_SIZE_MISMATCH]
    assert [item["source_roster_index"] for item in document["sent"]] == [1, 3]
    _call, prompt, sent = stages.calls["generate_args"][0]
    assert len(sent) == 2 and "Image 2 " in prompt and "Image 3" not in prompt
    accepted = stages.calls["accept_args"][0]["references"]
    assert [item.keyword_id for item in accepted] == ["R1", "R2"]
    await service.aclose()


@pytest.mark.asyncio
async def test_the_committed_per_reference_policy_sends_every_reference_at_its_own_size(
    tmp_path: Path,
) -> None:
    sizes = {"cat-1": (1600, 1200), "hat-1": (1000, 1000), "cat-2": (1500, 1000)}
    settings_, stages, _ = sized_setup(sizes)
    assert settings_.reference_send.size_policy == "per_reference"
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    assert CAP_REFERENCE_SEND_DROPPED not in job.record["caps"]
    document = job.record["reference_send"]
    assert document["dropped"] == [] and document["transmitted"] is True
    sent = stages.calls["generate_args"][0][2]
    assert len(sent) == 3
    shapes = {
        (header.width, header.height)
        for header in (read_encoded_image_header(item, max_image_pixels=CAP) for item in sent)
    }
    assert len(shapes) == 3  # nothing resized to match, nothing cropped or padded
    assert [hashlib.sha256(item).hexdigest() for item in sent] == [
        entry["sent_sha256"] for entry in document["sent"]
    ]
    accepted = stages.calls["accept_args"][0]["references"]
    assert [hashlib.sha256(item.image.data).hexdigest() for item in accepted] == [
        entry["original_sha256"] for entry in document["sent"]
    ]
    await service.aclose()


@pytest.mark.asyncio
async def test_an_undecodable_reference_is_dropped_and_the_job_never_fails_for_size(
    tmp_path: Path,
) -> None:
    palette = encode(Image.new("P", (1600, 1200), 3))  # small blob: the client bounds bytes too
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    refs = {
        cat: [
            Ref("cat-1", 0.9, width=1600, height=1200, data=palette),
            Ref("cat-2", 0.8, width=1600, height=1200),
        ],
        hat: [Ref("hat-1", 0.85, width=1600, height=1200)],
    }
    settings_, stages, _ = retrieval_setup(refs)
    stages.reference_family = "flux2"
    stages.reference_max_pixels = SEND.max_decode_pixels
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    document = job.record["reference_send"]
    assert [(item["source_roster_index"], item["reason"]) for item in document["dropped"]] == [
        (1, REFERENCE_DOWNSCALE_UNSUPPORTED)
    ]
    assert len(stages.calls["generate_args"][0][2]) == 2
    await service.aclose()


@pytest.mark.asyncio
async def test_a_generator_without_a_reference_family_gets_the_references_unchanged(
    tmp_path: Path,
) -> None:
    sizes = {"cat-1": (2000, 1500), "hat-1": (1000, 1000), "cat-2": (4, 4)}
    settings_, stages, _ = sized_setup(sizes, family=None)
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert (
        "reference_send" not in job.record and CAP_REFERENCE_SEND_DROPPED not in job.record["caps"]
    )
    assert [hashlib.sha256(item).hexdigest() for item in stages.calls["generate_args"][0][2]]
    await service.aclose()


@pytest.mark.asyncio
async def test_bytes_that_differ_from_the_record_fail_the_job_before_the_generator_is_called(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any) -> None:
        raise ReferenceSendBindingError("changed")

    monkeypatch.setattr(generation_pipeline, "verify_sent_bytes", refuse)
    settings_, stages, _ = sized_setup(
        {"cat-1": (2000, 1500), "hat-1": (2000, 1500), "cat-2": (2000, 1500)}
    )
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    assert job.state is State.FAILED and job.reason_code == "reference_send_binding_mismatch"
    assert "generate_call" not in stages.names()
    await service.aclose()


# --- resume --------------------------------------------------------------------------------------


def _resume_setup(
    family: str | None, sizes: Mapping[str, tuple[int, int]] | None = None, **changes: Any
):
    sizes = sizes or {"cat-1": (2000, 1500), "hat-1": (2000, 1500), "cat-2": (2000, 1500)}
    return sized_setup(sizes, family=family, **changes)


def _family_clone(stages: Any, settings_: Any, family: str | None) -> Any:
    copy = _clone(stages, settings_)
    copy.reference_family = family
    copy.reference_max_pixels = SEND.max_decode_pixels
    return copy


@pytest.mark.asyncio
async def test_a_resumed_job_sends_the_same_bytes_and_keeps_its_record(tmp_path: Path) -> None:
    settings_, stages, _ = _resume_setup("flux2")
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings_, service_kwargs=DATED
    )
    before = dict(job_of(crashed).record["reference_send"])
    first_sent = stages.calls["generate_args"][0][2]
    service, second, recovered = await restart(
        crashed, tmp_path, stages=_family_clone(stages, settings_, "flux2"), **DATED
    )
    assert recovered == () and job_of(crashed).state is State.COMPLETED
    assert second.calls["generate_args"][0][2] == first_sent
    after = job_of(crashed).record["reference_send"]
    assert after["sha256"] == before["sha256"] and after["sent"] == before["sent"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stored_record_that_no_longer_re_derives_refuses_the_resume(tmp_path: Path) -> None:
    settings_, stages, _ = _resume_setup("flux2")
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings_, service_kwargs=DATED
    )
    changed = settings_.model_copy(update={"reference_send": send_settings(max_pixels=262_144)})
    again = _family_clone(stages, changed, "flux2")
    crashed.settings = changed
    service, _second, _recovered = await restart(crashed, tmp_path, stages=again, **DATED)
    job = job_of(crashed)
    assert job.state is State.FAILED and job.reason_code == "reference_send_changed"
    assert "generate_call" not in again.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_an_unrecorded_job_with_candidates_is_refused_when_a_reference_would_change(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = _resume_setup(None)  # pre-change: references went as they were
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings_, service_kwargs=DATED
    )
    assert "reference_send" not in job_of(crashed).record
    stored = crashed.store.get_job(crashed.job_id)
    assert stored is not None
    assert stored.record["progress"]["candidates"]
    service, second, _ = await restart(
        crashed, tmp_path, stages=_family_clone(stages, settings_, "flux2"), **DATED
    )
    job = job_of(crashed)
    assert job.state is State.FAILED and job.reason_code == "reference_send_unrecorded"
    assert "generate_call" not in second.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_stored_before_the_record_existed_without_candidates_resumes_and_records(
    tmp_path: Path,
) -> None:
    settings_, stages, _ = _resume_setup(None)
    crashed = await crash(
        tmp_path, at="generate1", stages=stages, settings=settings_, service_kwargs=DATED
    )
    stored = crashed.store.get_job(crashed.job_id)
    assert stored is not None
    assert not stored.record.get("progress", {}).get("candidates")
    service, second, _ = await restart(
        crashed, tmp_path, stages=_family_clone(stages, settings_, "flux2"), **DATED
    )
    job = job_of(crashed)
    assert job.state is State.COMPLETED, job.record
    document = job.record["reference_send"]
    sent = second.calls["generate_args"][0][2]
    assert [hashlib.sha256(item).hexdigest() for item in sent] == [
        entry["sent_sha256"] for entry in document["sent"]
    ]
    await service.aclose()


@pytest.mark.asyncio
async def test_an_unrecorded_job_is_refused_when_its_prompt_names_a_now_dropped_reference(
    tmp_path: Path,
) -> None:
    sizes = {"cat-1": (1600, 1200), "hat-1": (1000, 1000), "cat-2": (1600, 1200)}
    settings_, stages, _ = _resume_setup(None, sizes, reference_send=KEEP_FIRST)
    crashed = await crash(
        tmp_path, at="generate1", stages=stages, settings=settings_, service_kwargs=DATED
    )
    service, second, _ = await restart(
        crashed, tmp_path, stages=_family_clone(stages, settings_, "flux2"), **DATED
    )
    job = job_of(crashed)
    assert job.state is State.FAILED and job.reason_code == "reference_send_unrecorded"
    assert "generate_call" not in second.names()
    await service.aclose()


def test_the_plan_never_reads_a_key_or_the_network() -> None:
    import image_correction.generation_reference_send as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "secrets" not in source and "httpx" not in source and "socket" not in source

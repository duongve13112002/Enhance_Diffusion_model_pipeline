"""Profile, grant and authority boundaries of the OpenAI reference role (decision 1151)."""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_profile_yaml
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.generation_pipeline_runtime import reference_verifier_from_settings
from image_correction.generation_reference_second_look import SecondLookReference, SecondLookRow
from image_correction.openai_reference_verifier import openai_reference_verifier_from_settings
from image_correction.openai_vlm_settings import ROLE_CONTRACTS, JobGrant, Role, RuntimeSlot
from image_correction.vast_flow_profile import merge_overlay
from image_correction.vlm_providers import ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_retrieval import _keyword_set
from tests.unit.test_openai_audit_enhancement import profile, response
from tests.unit.test_openai_reference_verifier import (
    digest_bytes,
    encoded,
    pictures,
    readings,
    reference_profile,
    refuse_local,
    resolve,
    rig,
    verdicts,
)
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_reference_refill import PAIR, scenario

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).resolve().parents[2]
VISION_OVERLAY = ROOT / "configs/overlays/openai-vlm-vision.example.yaml"
SHA = "a" * 64


def _check(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    return block


def _vision(raw: dict[str, Any], **values: Any) -> None:
    raw["openai_vlm"]["capability"]["vision"].update(values)


def _role_limit(raw: dict[str, Any], value: int) -> None:
    raw["openai_vlm"]["window"]["role_limits"]["reference_verifier"] = value


ACCEPTED: dict[str, tuple[bool, Callable[[dict[str, Any]], None]]] = {
    "role_limit_equal_to_the_first_check": (False, lambda raw: _role_limit(raw, 6)),
    "role_limit_equal_to_both_stages": (True, lambda raw: _role_limit(raw, 10)),
    "one_picture_per_call": (False, lambda raw: _check(raw).update(max_references_per_call=1)),
    "no_refill": (False, lambda raw: _check(raw).update(max_refills_per_concept=0)),
    "other_template": (
        False,
        lambda raw: _check(raw).update(template_id="generation_reference_verify_v01"),
    ),
    "two_rows_per_second_look": (
        True,
        lambda raw: _check(raw)["second_look"].update(max_rows_per_call=2),
    ),
}


@pytest.mark.parametrize("name", ACCEPTED)
def test_each_setting_can_be_changed(name: str) -> None:
    look, change = ACCEPTED[name]
    raw = reference_profile(look=look)
    change(raw)
    RuntimeSettings.model_validate(raw)


REFUSED: dict[str, tuple[bool, Callable[[dict[str, Any]], None], str]] = {
    "unlisted": (
        False,
        lambda raw: raw["verification"].update(attesting_providers=["local"]),
        "attesting_providers",
    ),
    "listed_as_other_providers": (
        False,
        lambda raw: raw["verification"].update(attesting_providers=["local", "claude", "gemini"]),
        "attesting_providers",
    ),
    "unknown_spelling": (False, lambda raw: _check(raw).update(provider_id="OpenAI"), "provider"),
    "missing_limit": (
        False,
        lambda raw: _check(raw).pop("max_calls_per_job"),
        "must declare every setting",
    ),
    "unlimited_job": (
        False,
        lambda raw: _check(raw).update(max_calls_per_job=None),
        "cannot hold",
    ),
    "unlimited_second_look": (
        True,
        lambda raw: _check(raw)["second_look"].update(max_calls_per_job=None),
        "cannot hold",
    ),
    "role_limit_below_the_first_check": (False, lambda raw: _role_limit(raw, 5), "cannot hold"),
    "role_limit_below_both_stages": (True, lambda raw: _role_limit(raw, 9), "cannot hold"),
    "too_few_vision_images": (
        False,
        lambda raw: _check(raw).update(max_references_per_call=6),
        "room for 6",
    ),
    "second_look_images": (True, lambda raw: _vision(raw, max_images=4), "room for 5"),
    "backend_images": (
        True,
        lambda raw: raw["vlm_backends"]["luna_vision"]["capabilities"].update(max_images=4),
        "room for 5",
    ),
    "other_backend": (
        False,
        lambda raw: raw["vlm_role_backends"].update(reference_verifier="local_vlm"),
        "",
    ),
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_missing_or_too_small_setting_is_refused_at_load(name: str) -> None:
    look, change, reason = REFUSED[name]
    raw = reference_profile(look=look)
    RuntimeSettings.model_validate(raw)
    change(raw)
    with pytest.raises(ValidationError, match=reason):
        RuntimeSettings.model_validate(raw)


def test_a_picture_bound_above_the_vision_limits_loads_because_the_transport_scales() -> None:
    raw = reference_profile(look=True)
    vision = raw["openai_vlm"]["capability"]["vision"]
    # Exercise a picture above both OpenAI wire caps within the separate connection input bounds.
    vision["max_total_bytes"] = vision["max_image_bytes"]
    above = {
        "max_image_bytes": vision["max_total_bytes"] + 1,
        "max_image_pixels": vision["max_patches"] * vision["patch_edge_pixels"] ** 2 + 1,
    }
    _check(raw).update(above)
    _check(raw)["second_look"].update(above)
    assert RuntimeSettings.model_validate(raw).openai_vlm is not None


def test_an_absent_provider_id_follows_the_named_binding() -> None:
    raw = reference_profile()
    del _check(raw)["provider_id"]
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.retrieval.reference_verification.provider_id == "openai"


@pytest.mark.parametrize("change", ["cloud", "vision", "http", "keyless"])
def test_the_openai_binding_needs_cloud_consent_vision_https_and_a_key(change: str) -> None:
    raw = reference_profile()
    # Only the reference role on OpenAI, so no other role's rule hides this one.
    settings = RuntimeSettings.model_validate(raw)
    pipeline, block = settings.generation_pipeline, settings.openai_vlm
    assert pipeline is not None and block is not None
    settings._require_openai_reference_window(pipeline)
    update: dict[str, Any]
    if change == "cloud":
        update = {"policy": settings.policy.model_copy(update={"allow_cloud": False})}
    elif change == "vision":
        capability = block.capability.model_copy(update={"vision": None})
        update = {"openai_vlm": block.model_copy(update={"capability": capability})}
    elif change == "http":
        update = {"openai_vlm": block.model_copy(update={"base_url": "http://127.0.0.1:8080/v1"})}
    else:
        update = {"openai_vlm": block.model_copy(update={"credential_required": False})}
    with pytest.raises(ValueError, match="requires its named vision binding"):
        settings.model_copy(update=update)._require_openai_reference_window(pipeline)


def test_an_unlisted_provider_is_refused_again_at_composition(tmp_path: Path) -> None:
    resolved = resolve(tmp_path, reference_profile())
    verification = resolved.settings.verification.model_copy(
        update={"attesting_providers": ("local",)}
    )
    object.__setattr__(
        resolved, "settings", resolved.settings.model_copy(update={"verification": verification})
    )
    with pytest.raises(ValueError, match="reference_verifier_not_listed"):
        reference_verifier_from_settings(resolved, local_context=refuse_local, ledger=None)
    with pytest.raises(ProviderSetupError, match="reference_verifier_not_listed"):
        openai_reference_verifier_from_settings(resolved)


@pytest.mark.parametrize("chat", [False, True])
def test_reference_attestation_requires_metadata_at_load_and_composition(
    tmp_path: Path, chat: bool
) -> None:
    raw = reference_profile(chat=chat)
    resolved = resolve(tmp_path, raw)
    block = resolved.settings.openai_vlm
    assert block is not None and block.require_metadata
    openai_reference_verifier_from_settings(resolved)

    raw["openai_vlm"]["require_metadata"] = False
    with pytest.raises(
        ValidationError, match=r"reference_verifier requires openai_vlm\.require_metadata"
    ):
        resolve(tmp_path, raw)
    # The rejected load wrote a manifest for the modified block. Bypass only profile validation.
    changed = resolved.settings.model_copy(
        update={"openai_vlm": type(block).model_validate(raw["openai_vlm"])}
    )
    with pytest.raises(
        ProviderSetupError, match=r"attesting roles require openai_vlm\.require_metadata"
    ):
        openai_reference_verifier_from_settings(replace(resolved, settings=changed))
    del raw["openai_vlm"]["require_metadata"]
    with pytest.raises(ValidationError, match="require_metadata"):
        RuntimeSettings.model_validate(raw)


def test_non_attesting_profile_may_disable_metadata() -> None:
    raw = profile()
    raw["openai_vlm"]["require_metadata"] = False
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None and not settings.openai_vlm.require_metadata


def test_an_off_check_composes_no_openai_verifier(tmp_path: Path) -> None:
    resolved = resolve(tmp_path, reference_profile())
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None
    retrieval = pipeline.retrieval
    off = retrieval.reference_verification.model_copy(update={"mode": "off"})
    changed = pipeline.model_copy(
        update={"retrieval": retrieval.model_copy(update={"reference_verification": off})}
    )
    object.__setattr__(
        resolved,
        "settings",
        resolved.settings.model_copy(update={"generation_pipeline": changed}),
    )
    _, admission = reference_verifier_from_settings(
        resolved, local_context=refuse_local, ledger=None
    )
    assert admission is None


# --- the committed profiles stay as they were -------------------------------------------------


def test_no_committed_profile_lists_openai_or_binds_a_verifier_role_to_it() -> None:
    seen = set()
    for path in tracked_configs(ROOT):
        raw = load_profile_yaml(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            continue
        seen.add(path)
        assert "openai" not in ((raw.get("verification") or {}).get("attesting_providers") or ())
        backends = raw.get("vlm_backends") or {}
        for role in (
            "reference_verifier",
            "identity_judge",
            "generation_verifier",
            "edit_verifier",
            "count",
        ):
            name = (raw.get("vlm_role_backends") or {}).get(role)
            assert (backends.get(name) or {}).get("provider") != "openai", (path, role)
            # Both committed OpenAI examples name their OpenAI backends this way.
            assert name is None or not str(name).startswith("luna"), (path, role)
        retrieval = (raw.get("generation_pipeline") or {}).get("retrieval") or {}
        assert (retrieval.get("reference_verification") or {}).get("provider_id") != "openai"
    assert {ROOT / "configs/dev.yaml", VISION_OVERLAY} <= seen


def _example_reference_profile() -> dict[str, Any]:
    text = VISION_OVERLAY.read_text(encoding="utf-8")
    block = text.split("# reference-block-begin\n")[1].split("# reference-block-end\n")[0]
    overlay = "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))
    raw = profile()
    merge_overlay(raw, load_profile_yaml(overlay))
    return raw


def test_the_commented_example_block_is_a_loadable_profile() -> None:
    settings = RuntimeSettings.model_validate(_example_reference_profile())
    assert settings.generation_pipeline is not None
    check = settings.generation_pipeline.retrieval.reference_verification
    assert (check.mode, check.provider_id, check.second_look.mode) == ("on", "openai", "on")
    block = settings.openai_vlm
    assert block is not None and block.capability.vision is not None
    assert check.max_image_bytes == block.capability.vision.max_image_bytes == 4_000_000
    assert check.second_look.max_image_bytes == check.max_image_bytes
    assert check.max_image_pixels == check.second_look.max_image_pixels == 16_777_216
    assert block.capability.vision.max_total_bytes == 20_000_000
    assert block.max_request_bytes == 27_000_000


@pytest.mark.parametrize("second_look", [False, True], ids=["reference-check", "second-look"])
@pytest.mark.parametrize("limit", [None, 0, "97"], ids=["missing", "zero", "string"])
def test_missing_or_invalid_example_pixel_limits_are_refused(
    second_look: bool, limit: int | str | None
) -> None:
    raw = _example_reference_profile()
    stage = _check(raw)["second_look"] if second_look else _check(raw)
    if limit is None:
        del stage["max_image_pixels"]
    else:
        stage["max_image_pixels"] = limit
    match = "must declare every setting" if limit is None else "max_image_pixels"
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(("limit", "admitted"), [(97, True), (95, False)])
def test_reference_check_applies_overridden_pixel_limit_before_send_and_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int, admitted: bool
) -> None:
    raw = _example_reference_profile()
    _check(raw)["max_image_pixels"] = limit
    target = rig(tmp_path, monkeypatch, raw)
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    case = scenario({cat: [Ref("cat-1", width=12, height=8)], hat: [Ref("hat-1")]})
    replies = [response(verdicts(R1="keep", R2="keep"), chat=False)] if admitted else []
    bodies = mock_sdk(monkeypatch, replies)

    result = target.verify(case)

    if admitted:
        assert result.status == "verified"
        assert len(bodies) == target.spent() == 1
        original = case.images[case.bundle.references[0].blob_id]
        assert pictures(bodies[0], chat=False)[0] == ("REFERENCE:R1", original)
    else:
        assert result.status == "unavailable"
        assert result.failure == "reference_image_unreadable"
        assert not bodies and target.spent() == 0


@pytest.mark.parametrize(
    ("size", "limit", "wire_size"),
    [
        ((12, 8), 97, (12, 8)),
        ((12, 8), 95, None),
        ((4032, 3024), 1_048_576, None),
        ((4032, 3024), None, (1024, 768)),
    ],
    ids=["one-under", "one-over", "phone-old-cap", "phone-example-cap"],
)
def test_second_look_applies_pixel_limit_before_send_and_fits_admitted_jpeg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    size: tuple[int, int],
    limit: int | None,
    wire_size: tuple[int, int] | None,
) -> None:
    raw = _example_reference_profile()
    if limit is not None:
        _check(raw)["second_look"]["max_image_pixels"] = limit
    target = rig(tmp_path, monkeypatch, raw)
    data = encoded("JPEG", size)
    image = ImagePayload(
        descriptor=ImageDescriptor(
            image_id="reference",
            role=ImageRole.REFERENCE,
            sha256=digest_bytes(data),
            media_type=ImageMediaType.JPEG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )
    row = SecondLookRow("r0", "requirement r0", (SecondLookReference("k0", "subject", image),))
    replies = [response(readings(Q1="met"), chat=False)] if wire_size is not None else []
    bodies = mock_sdk(monkeypatch, replies)

    (reading,) = target.look([row])

    if wire_size is None:
        assert reading.outcome == "unavailable" and reading.failure == "reference_image_invalid"
        assert not bodies and target.spent() == 0
    else:
        assert reading.outcome == "met"
        assert len(bodies) == target.spent() == 1
        _, (label, sent_bytes) = pictures(bodies[0], chat=False)
        assert label == "REFERENCE:REF1"
        with Image.open(io.BytesIO(sent_bytes)) as sent_image:
            assert sent_image.size == wire_size
            assert sent_image.format == ("JPEG" if wire_size == size else "PNG")
        assert (sent_bytes == data) is (wire_size == size)


# --- grants -----------------------------------------------------------------------------------


def _grant(role: str, receipts: list[Any], **values: Any) -> JobGrant:
    mode = "generate" if "generate" in ROLE_CONTRACTS[role].modes else "edit"  # type: ignore[index]
    return JobGrant.model_validate(
        {
            "mode": mode,
            "original_sha256": SHA,
            "roles": [role],
            "parent": None,
            "transfers": [{"role": role, "receipts": receipts}] if receipts else [],
        }
        | values
    )


REFERENCE = {"runtime": "reference"}
CANDIDATE = {"runtime": "candidate"}


@pytest.mark.parametrize("receipts", [[REFERENCE], [CANDIDATE, REFERENCE]])
def test_the_reference_role_takes_only_its_two_runtime_grants(receipts: list[Any]) -> None:
    grant = _grant("reference_verifier", receipts)
    for bad in (
        [],
        [SHA],
        [SHA, SHA],
        [CANDIDATE],
        [REFERENCE, CANDIDATE],
        [REFERENCE, REFERENCE],
        [CANDIDATE, CANDIDATE, REFERENCE],
        [CANDIDATE, SHA],
        [{"runtime": "source"}],
        [{"runtime": "partner"}],
    ):
        with pytest.raises(ValidationError):
            _grant("reference_verifier", bad)
    reference = RuntimeSlot(runtime="reference")
    assert grant.call_slots("reference_verifier", 3, candidate=False) == (reference,) * 3
    with_candidate = grant.call_slots("reference_verifier", 3, candidate=True)
    assert with_candidate == (
        *([RuntimeSlot(runtime="candidate")] if len(receipts) == 2 else [reference]),
        reference,
        reference,
    )


OTHERS = tuple(role for role in get_args(Role) if role != "reference_verifier")
EXACT_SLOTS = tuple(role for role in OTHERS if role != "identity_judge")


@pytest.mark.parametrize("role", OTHERS)
def test_no_other_role_takes_a_reference_slot(role: str) -> None:
    for receipts in ([REFERENCE], [SHA, REFERENCE]):
        with pytest.raises(ValidationError):
            _grant(role, receipts)


@given(
    role=st.sampled_from(EXACT_SLOTS),
    slots=st.lists(
        st.one_of(
            st.sampled_from([SHA, "b" * 64]),
            st.sampled_from([RuntimeSlot(runtime="source"), RuntimeSlot(runtime="candidate")]),
        ),
        max_size=4,
    ),
    count=st.integers(min_value=0, max_value=6),
    candidate=st.booleans(),
)
def test_property_every_other_role_keeps_its_exact_slots(
    role: Any, slots: list[Any], count: int, candidate: bool
) -> None:
    """Whatever a call carries, the slots of another role are its reviewed list, unchanged."""

    from image_correction.openai_vlm_settings import CallAdmission, RoleTransfer

    transfers = (RoleTransfer.model_construct(role=role, receipts=tuple(slots)),) if slots else ()
    mode: Any = "generate" if "generate" in ROLE_CONTRACTS[role].modes else "edit"
    grant = JobGrant.model_construct(
        mode=mode, original_sha256=SHA, roles=(role,), parent=None, transfers=transfers
    )
    assert grant.call_slots(role, count, candidate=candidate) == tuple(slots)
    receipts = ("c" * 64,) * count
    admission = CallAdmission(role=role, mode=mode, original_sha256=SHA, source_receipts=receipts)
    # One exception: an audit placement may show the first granted picture, SOURCE, alone.
    permitted = slots[:1] if role == "audit" and count == 1 else slots
    expected = count == len(permitted) and all(isinstance(slot, RuntimeSlot) for slot in permitted)
    assert grant.permits(admission) is expected


@pytest.mark.parametrize("role", ["audit", "prompt_enhancement"])
def test_only_an_audit_may_show_its_granted_source_alone(role: Any) -> None:
    from image_correction.openai_vlm_settings import CallAdmission, RoleTransfer

    source, reference = SHA, "b" * 64
    grant = JobGrant.model_construct(
        mode="edit",
        original_sha256=SHA,
        roles=(role,),
        parent=None,
        transfers=(RoleTransfer.model_construct(role=role, receipts=(source, reference)),),
    )

    def permits(*receipts: str) -> bool:
        return grant.permits(
            CallAdmission(role=role, mode="edit", original_sha256=SHA, source_receipts=receipts)
        )

    assert permits(source, reference)
    assert permits(source) is (role == "audit")
    assert not any(
        permits(*shown)
        for shown in ((), (reference,), (reference, source), (source, source), (source,) * 3)
    )

"""User-declared rights classes: the use-map parser and the fail-closed class check."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.references import RightsAction, RightsDecision, RightsPolicy
from image_correction.rights_classes import (
    MAX_RIGHTS_CLASSES,
    RightsClassError,
    RightsClassUse,
    canonical_rights_class_uses,
    class_permits,
    license_class_permits,
    parse_rights_class_uses,
    rights_class_license_id,
    rights_class_of,
)

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
INDEX = RightsClassUse.TEXT_INDEX
USES = parse_rights_class_uses({"rnd_noncommercial": ["text_index", "local_vlm"]})


def _policy(license_id: str | None) -> RightsPolicy:
    return RightsPolicy(
        policy_id="rights-1",
        version_id="rights-1-v1",
        license_id=license_id,
        permissions={RightsAction.INDEX_TEXT: RightsDecision.GRANTED},
    )


@pytest.mark.parametrize(
    "value",
    [
        None,  # a missing map is refused, never read as "no classes"
        ["rnd_noncommercial"],
        "rnd_noncommercial",
        {"rnd_noncommercial": "text_index"},
        {"rnd_noncommercial": b"text_index"},
        {"rnd_noncommercial": {"text_index": True}},
        {"rnd_noncommercial": None},
        {"rnd_noncommercial": ["gemini"]},
        {"rnd_noncommercial": ["TEXT_INDEX"]},
        {"rnd_noncommercial": ["text_index", "text_index"]},
        {"Rnd": []},
        {"rnd-noncommercial": []},
        {"rnd_noncommercial\n": []},
        {"_rnd": []},
        {"": []},
        {"a" * 65: []},
        {"rnd_" + chr(0x131): []},  # dotless i
        {1: []},
    ],
)
def test_invalid_or_missing_use_maps_are_refused(value: object) -> None:
    with pytest.raises(RightsClassError):
        parse_rights_class_uses(value)


def test_too_many_classes_are_refused_and_the_bound_is_accepted() -> None:
    accepted = {f"class_{index}": [] for index in range(MAX_RIGHTS_CLASSES)}
    assert len(parse_rights_class_uses(accepted)) == MAX_RIGHTS_CLASSES
    with pytest.raises(RightsClassError, match="too many"):
        parse_rights_class_uses(accepted | {"one_more": []})


def test_parsed_map_is_sorted_read_only_and_canonical() -> None:
    parsed = parse_rights_class_uses({"b_set": ("local_vlm", "text_index"), "a_set": set()})
    assert list(parsed) == ["a_set", "b_set"]
    assert parsed["b_set"] == frozenset({RightsClassUse.LOCAL_VLM, INDEX})
    with pytest.raises(TypeError):
        parsed["c_set"] = frozenset()  # type: ignore[index]
    assert canonical_rights_class_uses(parsed) == {
        "a_set": [],
        "b_set": ["local_vlm", "text_index"],
    }
    assert parse_rights_class_uses({}) == {}


@pytest.mark.parametrize(
    ("license_id", "use", "permitted"),
    [
        (None, RightsClassUse.PUBLISH, True),  # an ordinary licence is unaffected
        ("CC-BY-4.0", RightsClassUse.TRAINING, True),
        ("rights-class:rnd_noncommercial", INDEX, True),
        ("rights-class:rnd_noncommercial", RightsClassUse.LOCAL_VLM, True),
        ("rights-class:rnd_noncommercial", RightsClassUse.CLOUD_VLM, False),
        ("rights-class:rnd_noncommercial", RightsClassUse.PUBLISH, False),
        ("rights-class:other_class", INDEX, False),  # absent from the map: nothing
        ("rights-class:", INDEX, False),
        ("rights-class:Rnd_noncommercial", INDEX, False),
        ("rights-class:rnd_noncommercial ", INDEX, False),
        ("Rights-Class:rnd_noncommercial", INDEX, False),  # look-alike marker (CF-1): nothing
    ],
)
def test_class_check_is_fail_closed_for_every_class_marker(
    license_id: str | None, use: RightsClassUse, permitted: bool
) -> None:
    assert license_class_permits(license_id, use, USES) is permitted
    assert class_permits(_policy(license_id), use, USES) is permitted


@pytest.mark.parametrize(
    "profile", ["r3-gen-8gb.example.yaml", "r3-gen-8gb-correction.example.yaml"]
)
def test_committed_experiment_map_honours_no_publish_training_or_cloud_editor_use(
    profile: str,
) -> None:
    # F7 (decision 356): the committed class permits exactly its four listed uses, so
    # publish, training and cloud_editor_reference are never honoured.
    raw = yaml.safe_load((CONFIGS / "evaluation" / profile).read_text(encoding="utf-8"))
    uses = parse_rights_class_uses(raw["knowledge"]["index"]["rights_class_uses"])
    license_id = rights_class_license_id("rnd_noncommercial")
    permitted = {use for use in RightsClassUse if license_class_permits(license_id, use, uses)}
    assert permitted == {
        INDEX,
        RightsClassUse.EDITOR_REFERENCE,
        RightsClassUse.LOCAL_VLM,
        RightsClassUse.CLOUD_VLM,
    }


def test_licence_id_round_trips_and_refuses_invalid_names() -> None:
    license_id = rights_class_license_id("rnd_noncommercial")
    assert license_id == "rights-class:rnd_noncommercial"
    assert rights_class_of(_policy(license_id)) == "rnd_noncommercial"
    assert rights_class_of(_policy("CC-BY-4.0")) is None
    for name in ("", "Bad", "a b", "rnd:x"):
        with pytest.raises(RightsClassError):
            rights_class_license_id(name)


_NAMES = st.from_regex(r"[a-z][a-z0-9_]{0,15}", fullmatch=True)
_USE_SETS = st.frozensets(st.sampled_from(list(RightsClassUse)))


@given(st.dictionaries(_NAMES, _USE_SETS, max_size=8), st.sampled_from(list(RightsClassUse)))
def test_property_canonical_form_round_trips_and_decides_like_the_map(
    uses: dict[str, frozenset[RightsClassUse]], use: RightsClassUse
) -> None:
    parsed = parse_rights_class_uses({name: sorted(items) for name, items in uses.items()})
    canonical = canonical_rights_class_uses(parsed)
    assert parse_rights_class_uses(canonical) == parsed
    assert canonical_rights_class_uses(parse_rights_class_uses(canonical)) == canonical
    for name, items in uses.items():
        assert license_class_permits(rights_class_license_id(name), use, parsed) is (use in items)


@given(st.text(max_size=24), st.sampled_from(list(RightsClassUse)))
def test_property_an_arbitrary_class_marker_never_widens_a_use(
    suffix: str, use: RightsClassUse
) -> None:
    permitted = license_class_permits("rights-class:" + suffix, use, USES)
    assert permitted is (suffix == "rnd_noncommercial" and use in USES["rnd_noncommercial"])

"""Decisions 498 and 499: permissive-by-default rights, automatic placement, labelled partial.

Pinned here: the profile ``cloud_use`` key of the curator importers (required, two values, the
only source of ``send_to_cloud``); the rights class every committed profile declares; the
cloud gate that still needs record permission, record retention, the class use and the request
opt-in; the partial-result and placement switches of the committed profiles; and the stable
digest of the rights class map.
"""

from __future__ import annotations

import os
import subprocess
import sys
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.knowledge_auto_bundles import may_send_to_cloud
from image_correction.knowledge_contracts import RightsPolicyPayload
from image_correction.knowledge_curator_import import (
    CLOUD_USE_VALUES,
    CuratorImportProfile,
    cloud_retention_for,
    plan_folder_import,
    rights_permissions,
)
from image_correction.reference_bundles import BundleStatus, build_frozen_reference_bundle
from image_correction.references import RightsAction, RightsDecision
from image_correction.rights_classes import (
    RightsClassError,
    RightsClassUse,
    canonical_rights_class_uses,
    license_class_permits,
    parse_rights_class_uses,
)
from tests.knowledge_curator_support import (
    csv_row,
    example_profile,
    import_limits,
    import_profile_payload,
    png_bytes,
    write_folder,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_non_runtime
from tests.unit.test_knowledge_curator_import import NOW as IMPORT_NOW
from tests.unit.test_knowledge_curator_import import _plan, _profile_in, _run, _two_images
from tests.unit.test_reference_bundles import NOW, bundle_settings, ledger, result, retrieved

ROOT = Path(__file__).resolve().parents[2]
EVERY_USE = sorted(use.value for use in RightsClassUse)
PERMISSIVE_CLASS = "rnd_noncommercial"
# The one fragment that grants the image-index use: an operator applies it to switch the image
# channel on (decision 558); it is never loaded alone and no committed profile carries it.
IMAGE_CHANNEL_OVERLAY_PATH = "configs/overlays/image-channel.example.yaml"
# Committed maps grant the image-index use nowhere (decision 558, Q1): embedding an asset's pixels
# is a separate, operator-granted use, so the committed permissive class lists every other use.
COMMITTED_USES = [use for use in EVERY_USE if use != RightsClassUse.IMAGE_INDEX.value]
# Evaluation profiles keep their restrictive maps (decision 498, Q2): their runs are pinned.
RESTRICTIVE_PROFILES = frozenset(
    {
        "configs/evaluation/r3-concept-cards.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
    }
)
# Labelled cloud or evaluation files that state allow_cloud or default_allow_cloud true (Q5).
CLOUD_OPT_IN_FILES = frozenset(
    {
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        # Decision 755: the labelled generation-only Haiku window in the test UI example.
        "configs/evaluation/r3-test-ui.example.yaml",
        # Decision 1087: the round flow on the page (Haiku roles on a capped window share); the
        # overlay is a fragment and the inventory grants no runtime cloud access.
        "configs/evaluation/r3-test-ui-fullon.example.yaml",
        "configs/overlays/fullon-ui.example.yaml",
        "configs/evaluation/sprint4-cases.yaml",
        "configs/external-openai-images.example.yaml",
        "configs/overlays/claude-haiku-primary-arm.example.yaml",
        "configs/overlays/gemini-edit-vlm.example.yaml",
        # Decision 1214: the Gemini generation verifier fragment, shipped with its window off.
        "configs/overlays/gemini-generation-verifier.example.yaml",
        "configs/overlays/gemini-generator.example.yaml",
        "configs/overlays/gemini-vlm.example.yaml",
        "configs/overlays/haiku-planner-fold-check.example.yaml",
        # Existing, separately budgeted LMF arms; this inventory grants no runtime cloud access.
        "configs/overlays/haiku-planner-lmf1.example.yaml",
        "configs/overlays/haiku-planner-lmf2.example.yaml",
        "configs/overlays/haiku-planner-lmf3.example.yaml",
        # Decision 693 (49b387e9): the labelled Haiku arm of the 691 negation measurement, its own
        # 222-call window `lmf691-haiku`; the inventory grants no runtime cloud access.
        "configs/overlays/haiku-lmf691.example.yaml",
        # Decision 706 (97bf3787): the labelled Haiku 5.5 C11 route of the laptop generation flow,
        # its own 300-call window `c11-haiku-laptop`; the inventory grants no runtime cloud access.
        "configs/overlays/c11-haiku-laptop-gen.example.yaml",
        # Decision 712 (e29664d5): the edit twin of that route (edit second reader), its own
        # 135-call window `c11-edit712`; the inventory grants no runtime cloud access.
        "configs/overlays/c11-haiku-laptop-edit.example.yaml",
        "configs/overlays/planner-effort-ab.example.yaml",
        # Decision 1122. The selector example still needs consent and an approved manifest.
        "configs/overlays/openai-vlm.example.yaml",
        # Decision 1214. The merged planning example: synthetic grants, and the same two conditions.
        "configs/overlays/openai-merged.example.yaml",
        # AUD-042: the hosted Vast overlays (vast-edit, vast-generation, vast-knowledge-service)
        # left this list; decision 262 keeps cloud credentials off a rented host.
        "configs/r1-c06-three-route-evaluation.example.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
    }
)
PARTIAL_PROFILES = frozenset(
    {
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
        "configs/services/correction.example.yaml",
    }
)
GENERATION_PARTIAL_PROFILES = frozenset({"configs/dev.yaml", "configs/linux-h200.yaml"})


@cache
def committed_yaml() -> dict[str, Any]:
    found: dict[str, Any] = {}
    for path in tracked_configs(ROOT, "*.yaml"):
        relative = path.relative_to(ROOT).as_posix()
        if path.name.endswith(".local.yaml") or is_non_runtime(relative):
            continue
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            found[relative] = loaded
    return found


def values_of(node: Any, key: str) -> list[Any]:
    """Every value stored under ``key`` anywhere in a parsed YAML document."""

    found: list[Any] = []
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key:
                found.append(value)
            found.extend(values_of(value, key))
    elif isinstance(node, list):
        for item in node:
            found.extend(values_of(item, key))
    return found


def class_maps() -> dict[str, Any]:
    maps: dict[str, Any] = {}
    for name, raw in committed_yaml().items():
        if name == IMAGE_CHANNEL_OVERLAY_PATH:
            continue  # an operator fragment, not a committed profile (checked separately)
        found = values_of(raw, "rights_class_uses")
        assert len(found) <= 1, name
        if found:
            maps[name] = found[0]
    return maps


def sorted_uses(declared: dict[str, list[str]]) -> dict[str, list[str]]:
    return {name: sorted(uses) for name, uses in declared.items()}


# --- the curator profile key -------------------------------------------------------------------


def curator_base() -> dict[str, Any]:
    return import_profile_payload(example_profile(ROOT))


def test_the_cloud_use_key_has_exactly_two_values() -> None:
    assert CLOUD_USE_VALUES == ("denied", "granted")


def test_the_cloud_use_key_is_required() -> None:
    base = curator_base()
    del base["cloud_use"]
    with pytest.raises(ValidationError, match="cloud_use"):
        CuratorImportProfile.model_validate(base)


@pytest.mark.parametrize("value", ["denied", "granted"])
def test_each_cloud_use_value_is_accepted(value: str) -> None:
    profile = CuratorImportProfile.model_validate({**curator_base(), "cloud_use": value})
    assert profile.cloud_use == value


@settings(max_examples=60, deadline=None)
@given(
    value=st.one_of(
        st.text(max_size=12),
        st.integers(),
        st.booleans(),
        st.none(),
        st.lists(st.text(max_size=4), max_size=2),
    )
)
def test_property_cloud_use_accepts_exactly_the_two_values(value: object) -> None:
    payload = {**curator_base(), "cloud_use": value}
    if value in CLOUD_USE_VALUES:
        assert CuratorImportProfile.model_validate(payload).cloud_use == value
    else:
        with pytest.raises(ValidationError):
            CuratorImportProfile.model_validate(payload)


def test_a_licence_row_still_cannot_grant_the_cloud() -> None:
    base = curator_base()
    rule = base["licenses"]["CC0-1.0"] | {"granted_actions": ["send_to_cloud"]}
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "licenses": {"CC0-1.0": rule}})


@pytest.mark.parametrize("licence", ["CC-BY-NC-4.0", "CC-BY-ND-4.0", "CC-BY-NC-SA-4.0"])
def test_non_commercial_and_no_derivative_licences_are_still_refused(licence: str) -> None:
    base = curator_base()
    rule = base["licenses"]["CC-BY-4.0"]
    with pytest.raises(ValidationError):
        CuratorImportProfile.model_validate({**base, "licenses": {licence: rule}})


def policy_for(project_tmp: Path, cloud_use: str) -> Any:
    staging = (project_tmp / "staging").relative_to(ROOT).as_posix()
    profile = example_profile(ROOT, staging_dir=staging, cloud_use=cloud_use)
    folder = write_folder(project_tmp / "src", {"a.png": png_bytes()}, [csv_row("a.png")])
    planned = plan_folder_import(
        profile,
        project_root=ROOT,
        source_dir=folder,
        catalogue=None,
        limits=import_limits(),
        now=IMPORT_NOW,
    )
    return next(
        record.payload.rights_policy
        for record in planned.records
        if isinstance(record.payload, RightsPolicyPayload)
    )


def test_the_profile_cloud_use_decides_the_imported_cloud_permission(project_tmp: Path) -> None:
    granted = policy_for(project_tmp / "g", "granted")
    denied = policy_for(project_tmp / "d", "denied")
    assert granted.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.GRANTED
    assert granted.cloud_retention_allowed is True
    assert denied.permissions[RightsAction.SEND_TO_CLOUD] is RightsDecision.DENIED
    assert denied.cloud_retention_allowed is None
    assert may_send_to_cloud(granted, require_retention=True)
    assert not may_send_to_cloud(denied, require_retention=True)
    assert not may_send_to_cloud(denied, require_retention=False)


def test_the_committed_curator_example_is_opt_out_of_the_cloud() -> None:
    # Decision 499(3): cloud use is opt-in, so the committed profile imports denied (R1-4).
    assert example_profile(ROOT).cloud_use == "denied"


def test_granted_cloud_use_does_not_change_any_other_permission() -> None:
    profile = example_profile(ROOT)
    for rule in profile.licenses.values():
        granted = rights_permissions(rule, "granted")
        denied = rights_permissions(rule, "denied")
        assert {a: d for a, d in granted.items() if a is not RightsAction.SEND_TO_CLOUD} == {
            a: d for a, d in denied.items() if a is not RightsAction.SEND_TO_CLOUD
        }
    assert cloud_retention_for("granted") is True
    assert cloud_retention_for("denied") is None


@settings(max_examples=60, deadline=None)
@given(
    decision=st.sampled_from(list(RightsDecision)),
    retention=st.sampled_from([True, False, None]),
    require=st.booleans(),
)
def test_property_the_cloud_gate_needs_the_grant_and_the_retention_flag(
    decision: RightsDecision, retention: bool | None, require: bool
) -> None:
    base = retrieved("req", "p", cloud_right=decision, retention=retention).rights_policy
    allowed = decision is RightsDecision.GRANTED and (retention is True or not require)
    assert may_send_to_cloud(base, require_retention=require) is allowed


# --- the committed profiles ----------------------------------------------------------------


def test_the_sweep_finds_the_profiles_with_a_rights_class_map() -> None:
    assert len(class_maps()) == 14
    assert set(class_maps()) >= RESTRICTIVE_PROFILES


def test_every_other_committed_profile_declares_the_permissive_class() -> None:
    for name, declared in class_maps().items():
        if name in RESTRICTIVE_PROFILES:
            assert sorted_uses(declared) != {PERMISSIVE_CLASS: COMMITTED_USES}, name
            continue
        assert sorted_uses(declared) == {PERMISSIVE_CLASS: COMMITTED_USES}, name
        parsed = parse_rights_class_uses(declared)
        assert parsed[PERMISSIVE_CLASS] == frozenset(RightsClassUse) - {RightsClassUse.IMAGE_INDEX}


def test_only_the_image_channel_overlay_grants_the_image_index_use() -> None:
    granting = [
        name
        for name, raw in committed_yaml().items()
        if any(
            RightsClassUse.IMAGE_INDEX.value in uses
            for declared in values_of(raw, "rights_class_uses")
            for uses in declared.values()
        )
    ]
    assert granting == [IMAGE_CHANNEL_OVERLAY_PATH]


def test_the_permissive_class_does_not_lift_the_cloud_opt_in() -> None:
    swept = 0
    for name, raw in committed_yaml().items():
        for key in ("allow_cloud", "default_allow_cloud"):
            for value in values_of(raw, key):
                swept += 1
                assert isinstance(value, bool), (name, key)
                if value:
                    assert name in CLOUD_OPT_IN_FILES, (name, key)
    assert swept > 20
    stated = {
        name
        for name, raw in committed_yaml().items()
        for key in ("allow_cloud", "default_allow_cloud")
        if True in values_of(raw, key)
    }
    assert stated == CLOUD_OPT_IN_FILES


def test_the_cloud_retention_requirement_is_never_relaxed() -> None:
    values = [
        v
        for raw in committed_yaml().values()
        for v in values_of(raw, "require_cloud_retention_permission")
    ]
    assert values and all(v is True for v in values)


def test_no_committed_profile_approves_placement_edits() -> None:
    # sprint4-cases.yaml is an evaluation case list, not a deployment profile.
    values = [
        v
        for name, raw in committed_yaml().items()
        if name != "configs/evaluation/sprint4-cases.yaml"
        for v in values_of(raw, "placement_approval")
    ]
    assert values and all(v == "review_required" for v in values)


def test_partial_results_are_on_exactly_where_a_decision_499_profile_allows_them() -> None:
    on = {
        n for n, raw in committed_yaml().items() if True in values_of(raw, "allow_partial_result")
    }
    assert on == PARTIAL_PROFILES
    generation = {
        name
        for name, raw in committed_yaml().items()
        if True in values_of((raw.get("generation_pipeline") or {}), "partial_result")
    }
    assert generation == GENERATION_PARTIAL_PROFILES


@pytest.mark.parametrize("profile", sorted(PARTIAL_PROFILES))
def test_a_profile_with_partial_results_loads_in_automatic_review(profile: str) -> None:
    resolved = load_runtime_settings(profile, ROOT).settings
    assert resolved.policy.allow_partial_result is True
    assert resolved.correction is not None
    assert resolved.correction.review.mode == "automatic"
    if profile in GENERATION_PARTIAL_PROFILES:
        generation = resolved.generation_pipeline
        assert generation is not None and generation.correction is not None
        assert generation.correction.permissions.partial_result is True


@pytest.mark.parametrize("profile", sorted(GENERATION_PARTIAL_PROFILES))
def test_the_generation_partial_ceiling_may_not_exceed_the_deployment_switch(
    profile: str,
) -> None:
    payload = load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")
    payload["policy"]["allow_partial_result"] = False
    with pytest.raises(ValueError, match=r"permissions\.partial_result exceeds"):
        RuntimeSettings.model_validate(payload)
    payload["generation_pipeline"]["correction"]["permissions"]["partial_result"] = False
    assert RuntimeSettings.model_validate(payload).policy.allow_partial_result is False


# --- the digest of the rights class map ------------------------------------------------------


def test_the_class_map_is_dumped_sorted() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT).settings
    dumped = resolved.model_dump(mode="json")["knowledge"]["index"]["rights_class_uses"]
    assert dumped == {PERMISSIVE_CLASS: COMMITTED_USES}
    assert yaml.safe_load(yaml.safe_dump(dumped)) == dumped


DIGEST_SCRIPT = (
    "import sys\n"
    "from pathlib import Path\n"
    "from image_correction.config import load_runtime_settings\n"
    "from image_correction.reviewed_authorizations import runtime_config_sha256\n"
    "print(runtime_config_sha256(load_runtime_settings(sys.argv[1], Path(sys.argv[2]))))\n"
)


def test_the_config_digest_does_not_depend_on_the_hash_seed() -> None:
    digests = set()
    for seed in ("1", "2", "3"):
        environment = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=str(ROOT / "src"))
        done = subprocess.run(
            [sys.executable, "-c", DIGEST_SCRIPT, "configs/dev.yaml", str(ROOT)],
            capture_output=True,
            text=True,
            env=environment,
            cwd=ROOT,
            check=True,
        )
        digests.add(done.stdout.strip())
    assert len(digests) == 1 and len(next(iter(digests))) == 64


use_lists = st.lists(st.sampled_from(EVERY_USE), unique=True, max_size=7)
class_names = st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True)


@settings(max_examples=60, deadline=None)
@given(mapping=st.dictionaries(class_names, use_lists, max_size=5))
def test_property_a_valid_map_parses_and_dumps_in_one_canonical_order(
    mapping: dict[str, list[str]],
) -> None:
    parsed = parse_rights_class_uses(mapping)
    canonical = canonical_rights_class_uses(parsed)
    assert list(canonical) == sorted(mapping)
    assert all(uses == sorted(uses) for uses in canonical.values())
    reordered = {name: list(reversed(mapping[name])) for name in reversed(list(mapping))}
    assert canonical_rights_class_uses(parse_rights_class_uses(reordered)) == canonical


@settings(max_examples=60, deadline=None)
@given(
    name=class_names,
    uses=use_lists,
    asked=st.sampled_from(list(RightsClassUse)),
    other=class_names,
)
def test_property_a_class_permits_only_the_uses_its_map_lists(
    name: str, uses: list[str], asked: RightsClassUse, other: str
) -> None:
    parsed = parse_rights_class_uses({name: uses})
    licence = f"rights-class:{name}"
    assert license_class_permits(licence, asked, parsed) is (asked.value in uses)
    # A class the map does not list permits nothing; an ordinary licence is not a class.
    if other != name:
        assert license_class_permits(f"rights-class:{other}", asked, parsed) is False
    assert license_class_permits("CC0-1.0", asked, parsed) is True
    assert license_class_permits(None, asked, parsed) is True


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {"Upper": ["publish"]},
        {"a b": ["publish"]},
        {"cls": "publish"},
        {"cls": ["publish", "publish"]},
        {"cls": ["unknown_use"]},
        {1: ["publish"]},
    ],
)
def test_a_malformed_class_map_is_refused(bad: object) -> None:
    with pytest.raises(RightsClassError):
        parse_rights_class_uses(bad)


# --- the bundle gate under the committed class map --------------------------------------------


def committed_uses() -> Any:
    declared = class_maps()["configs/dev.yaml"]
    return parse_rights_class_uses(declared)


def class_bundle(cloud_right: RightsDecision, retention: bool | None) -> Any:
    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    item = retrieved(
        first.id,
        "class-a",
        cloud_right=cloud_right,
        retention=retention,
        license_id=f"rights-class:{PERMISSIVE_CLASS}",
    )
    return build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (result(first.id, item),),
        evaluated_at=NOW,
        rights_class_uses=committed_uses(),
    )


@pytest.mark.parametrize(
    ("cloud_right", "retention", "reaches_cloud"),
    [
        (RightsDecision.GRANTED, True, True),
        (RightsDecision.GRANTED, False, False),
        (RightsDecision.GRANTED, None, False),
        (RightsDecision.DENIED, True, False),
        (RightsDecision.DENIED, None, False),
    ],
)
def test_the_committed_class_map_still_needs_the_record_cloud_grant_and_retention(
    cloud_right: RightsDecision, retention: bool | None, reaches_cloud: bool
) -> None:
    bundle = class_bundle(cloud_right, retention)
    assert bundle.status is BundleStatus.READY
    assert [e.reference_asset_id for e in bundle.editor_projection] == ["asset-class-a"]
    assert [e.reference_asset_id for e in bundle.verifier_projection] == ["asset-class-a"]
    for projection in (bundle.cloud_editor_projection, bundle.cloud_verifier_projection):
        assert bool(projection) is reaches_cloud


# --- pre-mortem rows CF-1 .. CF-10 -------------------------------------------------------------

ZERO_WIDTH = "\u200b"


@pytest.mark.parametrize(
    "spoof",
    [
        "Rights-Class:rnd_noncommercial",
        "RIGHTS-CLASS:rnd_noncommercial",
        " rights-class:rnd_noncommercial",
        "rights-class:rnd_noncommercial".replace("-", ZERO_WIDTH + "-"),
        "rights-class\u200b:rnd_noncommercial",
        "rights-class\uff1arnd_noncommercial",
        "rights\u2010class:rnd_noncommercial",
        "rights\u2011class:rnd_noncommercial",
        "rights-class :rnd_noncommercial",
        "rights- class:rnd_noncommercial",
        "\ufeffrights-class:rnd_noncommercial",
        "\uff52ights-class:rnd_noncommercial",
        "CC0-1.0 rights-class:rnd_noncommercial",
        "rights\u2212class:rnd_noncommercial",  # minus sign (R1-3)
        "r\u0456ghts-class:rnd_noncommercial",  # Cyrillic dotted i
        "r\u0131ghts-class:rnd_noncommercial",  # dotless i
        "rights-\u0441lass:rnd_noncommercial",  # Cyrillic es: no Latin letter in its name
        "rights\x00-class:rnd_noncommercial",
        "ri\u0301ghts-class:rnd_noncommercial",  # combining acute
        "rights_class:rnd_noncommercial",
        "rights.class/rnd_noncommercial",
    ],
)
def test_cf1_a_look_alike_class_marker_permits_nothing(spoof: str) -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": EVERY_USE})
    for use in RightsClassUse:
        assert license_class_permits(spoof, use, uses) is False, (spoof, use)


def test_cf1_the_exact_marker_and_real_licences_are_unchanged() -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": ["publish"]})
    assert license_class_permits("rights-class:rnd_noncommercial", RightsClassUse.PUBLISH, uses)
    assert not license_class_permits(
        "rights-class:rnd_noncommercial", RightsClassUse.TRAINING, uses
    )
    for licence in ("CC0-1.0", "CC-BY-4.0", "CC-BY-SA-3.0-DE", None):
        for use in RightsClassUse:
            assert license_class_permits(licence, use, uses) is True


MARKER = "rights-class:"
SPOOF_STEPS = st.lists(
    st.sampled_from(["upper", "zwsp", "fullwidth_colon", "space", "unicode_hyphen", "bom"]),
    min_size=1,
    max_size=4,
)


def spoofed(steps: list[str]) -> str:
    text = MARKER + "rnd_noncommercial"
    for step in steps:
        if step == "upper":
            text = text.upper()
        elif step == "zwsp":
            text = text.replace("-", "\u200b-", 1)
        elif step == "fullwidth_colon":
            text = text.replace(":", "\uff1a", 1)
        elif step == "space":
            text = " " + text
        elif step == "unicode_hyphen":
            text = text.replace("-", "\u2010", 1)
        else:
            text = "\ufeff" + text
    return text


@settings(max_examples=80, deadline=None)
@given(steps=SPOOF_STEPS, use=st.sampled_from(list(RightsClassUse)))
def test_property_cf1_any_marker_that_is_not_the_exact_id_permits_nothing(
    steps: list[str], use: RightsClassUse
) -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": EVERY_USE})
    licence = spoofed(steps)
    exact = licence == MARKER + "rnd_noncommercial"
    assert license_class_permits(licence, use, uses) is exact


@settings(max_examples=80, deadline=None)
@given(licence=st.text(max_size=30), use=st.sampled_from(list(RightsClassUse)))
def test_property_cf1_an_id_is_ordinary_only_when_it_holds_no_marker(
    licence: str, use: RightsClassUse
) -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": EVERY_USE})
    permitted = license_class_permits(licence, use, uses)
    if licence.startswith(MARKER):
        assert permitted is (licence == MARKER + "rnd_noncommercial")
    elif licence.isascii() and "rights" not in licence.casefold():
        assert permitted is True


# Characters a spoofer may insert: control, format, space, mark, dash and symbol classes (R1-3).
INSERTED = st.characters(
    whitelist_categories=("Cc", "Cf", "Mn", "Zs", "Zl", "Zp", "Pd", "Sm"), codec="utf-8"
)


@settings(max_examples=200, deadline=None)
@given(
    inserts=st.lists(
        st.tuples(st.integers(min_value=0, max_value=len(MARKER + "rnd_noncommercial")), INSERTED),
        min_size=1,
        max_size=4,
    ),
    use=st.sampled_from(list(RightsClassUse)),
)
def test_property_r1_3_inserting_any_separator_class_into_the_marker_permits_nothing(
    inserts: list[tuple[int, str]], use: RightsClassUse
) -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": EVERY_USE})
    text = MARKER + "rnd_noncommercial"
    for position, char in inserts:
        text = text[:position] + char + text[position:]
    assert text != MARKER + "rnd_noncommercial"
    assert license_class_permits(text, use, uses) is False


@pytest.mark.parametrize(
    "licence", ["CC0-1.0", "CC-BY-4.0", "CC-BY-SA-3.0-DE", "Lizenz-\u00e4\u00f6"]
)
def test_r1_3_ordinary_licence_ids_stay_ordinary(licence: str) -> None:
    uses = parse_rights_class_uses({"rnd_noncommercial": ["publish"]})
    assert license_class_permits(licence, RightsClassUse.TRAINING, uses) is True


def test_cf2_the_cloud_grant_is_import_wide_and_a_row_has_no_cloud_field() -> None:
    from image_correction.knowledge_curator_import import LicenseRule

    assert set(LicenseRule.model_fields) == {
        "url",
        "commercial_use_allowed",
        "attribution_required",
        "share_alike",
        "granted_actions",
    }
    profile = example_profile(ROOT)
    for rule in profile.licenses.values():
        assert rights_permissions(rule, "granted")[RightsAction.SEND_TO_CLOUD] is (
            RightsDecision.GRANTED
        )
        assert rights_permissions(rule, "denied")[RightsAction.SEND_TO_CLOUD] is (
            RightsDecision.DENIED
        )
    assert "cloud_retention" not in CuratorImportProfile.model_fields


def test_cf3_a_narrowed_class_map_changes_the_runtime_config_digest() -> None:
    from image_correction.reviewed_authorizations import runtime_config_sha256

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    knowledge = resolved.settings.knowledge
    assert knowledge is not None
    index = knowledge.index
    digests = {runtime_config_sha256(resolved)}
    for uses in (
        {PERMISSIVE_CLASS: [u for u in EVERY_USE if u != "cloud_editor_reference"]},
        {PERMISSIVE_CLASS: EVERY_USE[:1]},
        {},
    ):
        narrowed_index = index.model_copy(
            update={"rights_class_uses": parse_rights_class_uses(uses)}
        )
        narrowed_knowledge = knowledge.model_copy(update={"index": narrowed_index})
        narrowed = resolved.settings.model_copy(update={"knowledge": narrowed_knowledge})
        digests.add(runtime_config_sha256(SimpleNamespace(settings=narrowed)))
    # The resume path refuses a job stored under another digest (config_changed).
    assert len(digests) == 4


def test_cf4_duplicate_class_keys_and_yaml_booleans_are_refused() -> None:
    from image_correction.config import load_profile_yaml

    duplicate = (
        "rights_class_uses:\n"
        "  rnd_noncommercial: [text_index]\n"
        "  rnd_noncommercial: [text_index, cloud_editor_reference]\n"
    )
    with pytest.raises(yaml.YAMLError):
        load_profile_yaml(duplicate)
    for word in ("yes", "on", "True"):
        loaded = load_profile_yaml(f"cloud_use: {word}\n")
        assert loaded["cloud_use"] is True
        with pytest.raises(ValidationError):
            CuratorImportProfile.model_validate(
                {**curator_base(), "cloud_use": loaded["cloud_use"]}
            )
    assert parse_rights_class_uses({"rnd_noncommercial": []})["rnd_noncommercial"] == frozenset()


def test_cf6_a_second_import_under_another_cloud_use_never_rewrites_a_record(
    project_root: Path, project_tmp: Path
) -> None:
    from tests.knowledge_curator_support import make_store

    folder = _two_images(project_tmp / "src")
    store = make_store(project_root, project_tmp)
    first_profile = _profile_in(project_root, project_tmp, cloud_use="denied")
    _run(store, _plan(first_profile, project_root, folder), first_profile, project_root)
    before = {r.record_id: r.version_id for r in store.list_current(100, require_complete=True)}
    assert before
    granted = _profile_in(project_root, project_tmp, cloud_use="granted")
    report = _run(store, _plan(granted, project_root, folder), granted, project_root)
    after = {r.record_id: r.version_id for r in store.list_current(100, require_complete=True)}
    assert after == before
    assert report["status"] in {"refused", "imported"}
    assert report["records_created"] == 0


class FakeVerifierRanking:
    """A labelled double with the attributes ``partial_result_record`` reads."""

    candidate_sha256 = "a" * 64
    satisfied_requirement_ids = ("q0", "q1")
    unmet_requirement_ids = ("q2",)
    unmet_preservation_ids = ("p0",)

    def __init__(self, verifier: object) -> None:
        self.verifier = verifier


@settings(max_examples=60, deadline=None)
@given(
    trusted=st.one_of(st.booleans(), st.none(), st.text(max_size=4), st.integers()),
    relation=st.sampled_from(["same_model", "same_provider_different_model", "independent", None]),
)
def test_property_cf10_a_partial_record_is_never_a_pass_whatever_the_verifier(
    trusted: object, relation: object
) -> None:
    from image_correction.automatic_review import partial_result_record

    record = partial_result_record(
        FakeVerifierRanking({"trusted": trusted, "relation": relation}),  # type: ignore[arg-type]
        ("candidate_routes_exhausted",),
    )
    assert record["passed"] is False
    verified = record["verified_requirement_ids"]
    assert (verified == ["q0", "q1"]) is (trusted is True)
    assert record["label"] == ("partial" if trusted is True else "nothing_verified")
    assert "q2" in record["unmet_requirement_ids"]  # type: ignore[operator]

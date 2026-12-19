"""``requirement_planner.max_stated_items`` is a required profile key (decisions 731, 735).

It replaces the source constant ``MAX_STATED_ITEMS``: the ledger path (``_stated``), the split
path (``split_queries``) and the stored-keyword reader take the count from the planner profile.
"""

from __future__ import annotations

import copy
import inspect
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from image_correction import (
    auto_reference_evidence,
    auto_reference_keywords,
    mixed_span_repair,
)
from image_correction.config import RequirementPlannerSettings, load_runtime_settings
from image_correction.mixed_span_repair import BoundSplitItem, SplitLimits, split_queries
from image_correction.vast_flow_profile import merge_overlay
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_auto_reference_keywords import (
    SETTINGS,
    _envelope,
    _stated_build,
    extract_reference_keywords,
    plan_double,
)
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
TODAY = 64  # test-only: the committed profiles' value


def _documents() -> list[tuple[Path, dict]]:
    found = []
    for path in tracked_configs(ROOT):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(document, dict) and "requirement_planner" in document:
            found.append((path, document))
    return found


def test_every_tracked_root_profile_declares_the_key_and_overlays_inherit_it() -> None:
    documents = _documents()
    overlays = [(p, d) for p, d in documents if p.parent.name == "overlays"]
    roots = [(p, d) for p, d in documents if p.parent.name != "overlays"]
    assert roots and overlays
    for path, document in roots:
        assert document["requirement_planner"]["max_stated_items"] == TODAY, path
    base = roots[0][1]
    for path, overlay in overlays:
        # Replace semantics would need the key in the overlay; the merge is key by key.
        assert isinstance(overlay["requirement_planner"], dict), path
        merged = copy.deepcopy(base)
        merge_overlay(merged, overlay)
        assert merged["requirement_planner"]["max_stated_items"] == (
            overlay["requirement_planner"].get("max_stated_items", TODAY)
        ), path


def test_the_default_profile_loads_with_the_value() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert resolved.settings.requirement_planner.max_stated_items == TODAY


@pytest.mark.parametrize("bad", [0, -1, True, 2.0, "64", None])
def test_the_key_refuses_an_invalid_value(bad: object) -> None:
    data = load_runtime_settings("configs/dev.yaml", ROOT).settings.requirement_planner
    payload = data.model_dump(mode="python")
    payload["max_stated_items"] = bad
    with pytest.raises(ValidationError):
        RequirementPlannerSettings.model_validate(payload)


def test_the_key_is_required_under_every_language_fields_mode() -> None:
    data = load_runtime_settings("configs/dev.yaml", ROOT).settings.requirement_planner
    for mode in ("off", "required"):
        payload = data.model_dump(mode="python")
        payload["language_fields"]["mode"] = mode
        del payload["max_stated_items"]
        with pytest.raises(ValidationError):
            RequirementPlannerSettings.model_validate(payload)


def test_no_source_constant_holds_the_count() -> None:
    for module in (auto_reference_evidence, auto_reference_keywords, mixed_span_repair):
        assert not hasattr(module, "MAX_STATED_ITEMS"), module.__name__
    for model in (auto_reference_evidence.AutoKeywordOutcome,):
        for name in ("stated_attributes", "stated_facets"):
            assert not any(
                getattr(meta, "max_length", None) for meta in model.model_fields[name].metadata
            ), name
    assert "MAX_STATED_ITEMS" not in inspect.getsource(auto_reference_keywords)


def _hat(count: int):
    words = ["red", "wide", "old", "big"][:count]
    original = _envelope(" ".join(words) + " hat.")
    items = [{"segment": 0, "kind": "entity", "excerpt": "hat"}]
    items += [
        {"segment": 0, "kind": "attribute", "excerpt": word, "depends_on": [0]} for word in words
    ]
    return original, _stated_build(original, items)


@pytest.mark.parametrize(("limit", "count", "stated"), [(2, 3, False), (3, 3, True), (2, 2, True)])
def test_the_ledger_path_states_attributes_up_to_the_profile_count(
    limit: int, count: int, stated: bool
) -> None:
    original, ledger = _hat(count)
    result = extract_reference_keywords(
        ledger,
        plan_double({}),
        original=original,
        planner_settings=SETTINGS.model_copy(update={"max_stated_items": limit}),
        max_keywords=8,
    )
    [candidate] = result.candidates
    assert (candidate.status == "request") is stated
    assert len(candidate.stated_attributes) == (count if stated else 0)


@pytest.mark.parametrize(("limit", "stated"), [(2, False), (3, True)])
def test_the_generation_ledger_path_states_attributes_up_to_the_profile_count(
    limit: int, stated: bool
) -> None:
    from image_correction.generation_keywords import extract_generation_keywords
    from image_correction.generation_retrieval import keyword_gate
    from tests.support.generation_prose import prose_ledger

    original, ledger = prose_ledger(
        "A red big old hat.",
        [
            ("entity", "hat", []),
            ("attribute", "red", [0]),
            ("attribute", "big", [0]),
            ("attribute", "old", [0]),
        ],
    )
    result = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER.model_copy(update={"max_stated_items": limit}),
        gate=keyword_gate(retrieval_settings()),
        max_keywords=4,
    )
    [candidate] = result.candidates
    assert (candidate.status == "request") is stated
    assert len(candidate.stated_attributes) == (3 if stated else 0)


@pytest.mark.parametrize(("limit", "supported"), [(2, False), (3, True)])
def test_the_split_path_supports_a_query_up_to_the_profile_count(
    limit: int, supported: bool
) -> None:
    prompt = "cat red big old"
    items = [BoundSplitItem(0, 3, "entity", "affirmative", -1)]
    for start, end in ((4, 7), (8, 11), (12, 15)):
        items.append(BoundSplitItem(start, end, "attribute", "affirmative", 0))
    [query] = split_queries(items, prompt, SplitLimits(TODAY, limit))
    assert len(query.stated_attributes) == 3 and query.supported is supported


@pytest.mark.parametrize(("limit", "admitted"), [(3, True), (2, False)])
def test_the_authorization_reload_checks_the_stored_count_against_the_profile(
    tmp_path: Path, limit: int, admitted: bool
) -> None:
    """A stored keyword stating more items than the profile allows is refused on reload.

    Public constructors only: a REPLACE job whose stored keyword states three attributes, and a
    registry built from a profile resolved with ``max_stated_items`` 3 (admitted) or 2 (refused).
    The profile value is the sole variable (the registry takes the stored
    config hash).
    """

    from image_correction.audit_plan import EditOperationKind
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.correction_jobs import AutoReferenceRevokedError
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
    from tests.support.generation_polarity import with_edit_judge, with_test_authority
    from tests.support.model_text import enable_fixture_reader
    from tests.support.vlm_backend_profiles import bind_used_roles
    from tests.unit.auto_reference_placement_fixture import addition_fixture, addition_profile_data
    from tests.unit.test_auto_reference_execution import NOW, Stored, _support

    def forge(evidence: AutoReferenceEvidence) -> AutoReferenceEvidence:
        document = evidence.model_dump(mode="python")
        document["keywords"][0]["stated_attributes"] = ["big", "old", "red"]
        return AutoReferenceEvidence.model_validate(document)

    # REPLACE with a mismatch verdict, as in the split-bound reload test in test_c11_split_replay.
    stored = Stored(
        tmp_path / "stored", _support(EditOperationKind.REPLACE), verdict="mismatch", forge=forge
    )
    data = with_test_authority(
        with_edit_judge(
            enable_fixture_reader(addition_profile_data(addition_fixture()[0].proposal, ROOT))
        )
    )
    data["requirement_planner"]["max_stated_items"] = limit
    registry = ReviewedExecutionRegistry(
        stored.store,
        config_sha256=stored.authorization.config_sha256,
        now=lambda: NOW,
        resolved=resolve_runtime_settings(
            RuntimeSettings.model_validate(bind_used_roles(data)), ROOT
        ),
    )
    if admitted:
        assert registry.auto_reference_material(stored.authorization) is not None
        return
    # The fresh-authorization wrapper turns the reader's ``ReviewedAuthorizationError`` into the
    # revoked error (its cause is dropped), so the count of 3 admitted above, with only the
    # profile value changed, is what ties this refusal to the stored-count check.
    with pytest.raises(AutoReferenceRevokedError):
        registry.auto_reference_material(stored.authorization)


@pytest.mark.parametrize("bad", [0, -1, True, 2.0, None])
def test_split_limits_refuse_an_invalid_stated_bound(bad: object) -> None:
    with pytest.raises(ValueError):
        SplitLimits(TODAY, bad)  # type: ignore[arg-type]
    assert SplitLimits.optional(None, TODAY) is None
    assert SplitLimits.optional(TODAY, None) is None

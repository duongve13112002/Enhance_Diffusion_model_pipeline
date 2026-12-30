"""R-206, R-258 and R-261 representative freezes with labelled CPU embeddings."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import knowledge_production
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.config import ConfigurationError, load_profile_yaml, load_runtime_settings
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_REQUEST_VERSION,
    AutoReferenceBundle,
    AutoReferenceBundleV5,
    _bundle_body_sha256,
    _bundle_id,
    auto_bundle_request_sha256,
    blob_ids_of,
    canonical_bundle_response_bytes,
    normalize_auto_bundle_request,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    RightsPolicyPayload,
)
from image_correction.knowledge_store import KnowledgeSnapshot
from image_correction.reference_representatives import (
    PictureChoice,
    PictureOrder,
    ReferenceSelectionSettings,
    choose_request_pictures,
)
from image_correction.references import RightsAction, RightsDecision
from tests.unit import test_auto_bundle_v3_service as route
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_index as index
from tests.unit import test_storevectors as vectors

SHARED = "asset-1"
ROBE = "concept-1"
HAT = "concept-2"
THIRD = "concept-3"
HAT_NAME = "Nón quai thao"
ROBE_NAME = "Áo giao lĩnh"
SOLOS = {ROBE: "solo-1", HAT: "solo-2", THIRD: "solo-3"}
_RECORD_SUFFIX = ":identity_reference"


def _settings(
    limit: int = 2,
    order: tuple[PictureOrder, ...] = ("fewest_unrequested", "most_requested", "keyword_score"),
) -> ReferenceSelectionSettings:
    return ReferenceSelectionSettings(
        representatives_per_concept=2,
        near_duplicate_cosine=1.0,
        max_pictures_per_concept=limit,
        order_policy=order,
    )


@asynccontextmanager
async def _environment(
    root: Path,
    temp: Path,
    *,
    settings: ReferenceSelectionSettings | None,
    solos: tuple[str, ...] = (ROBE, HAT),
    confirmed_hat: bool = True,
    descriptions: dict[str, str] | None = None,
    item_alone: tuple[str, ...] = (),
) -> AsyncIterator[Any]:
    async with service._service(
        root, temp, embedding=vectors._VisualEmbedding(), activate=False
    ) as env:
        vectors._add_shared_links(env)
        if not confirmed_hat:
            shared = env.store.get_current(SHARED)
            shared_asset = shared.payload.asset.model_copy(
                update={"assertion_ids": ("assertion-1",), "version_id": "shared-confirmed"}
            )
            vectors._write(
                env,
                vectors._revise(shared, shared.payload.model_copy(update={"asset": shared_asset})),
            )
        for concept_id, name in ((ROBE, ROBE_NAME), (HAT, HAT_NAME)):
            concept = env.store.get_current(concept_id)
            payload = ConceptPayload(
                concept=concept.payload.concept.model_copy(
                    update={
                        "preferred_label": name,
                        "version_id": f"{concept_id}-named",
                        "description": (descriptions or {}).get(concept_id),
                    }
                )
            )
            renamed = vectors._revise(concept, payload)
            if concept_id == ROBE:
                activity = env.store.get_current("activity-1")
                vectors._write(
                    env,
                    renamed,
                    vectors._revise(
                        activity,
                        activity.payload.model_copy(
                            update={"input_version_ids": (renamed.version_id,)}
                        ),
                    ),
                )
            else:
                vectors._write(env, renamed)
        if THIRD in solos:
            concept = env.store.get_current(HAT).payload.concept
            assertion = env.store.get_current("assertion-2").payload.assertion
            vectors._write(
                env,
                index._record(
                    ConceptPayload(
                        concept=concept.model_copy(
                            update={
                                "concept_id": THIRD,
                                "version_id": "concept-reference-3",
                                "preferred_label": "Third concept",
                            }
                        )
                    )
                ),
                index._record(
                    AssertionPayload(
                        assertion=assertion.model_copy(
                            update={
                                "assertion_id": "assertion-3",
                                "version_id": "assertion-reference-c",
                                "subject_id": THIRD,
                            }
                        )
                    )
                ),
            )
        colors = {ROBE: (250, 251, 100), HAT: (33, 114, 255), THIRD: (7, 22, 30)}
        for concept_id in solos:
            vectors._add_solo(env, SOLOS[concept_id], int(concept_id[-1]), colors[concept_id])
            if concept_id in item_alone:
                head = env.store.get_current(SOLOS[concept_id])
                asset = head.payload.asset.model_copy(
                    update={
                        "item_alone_concept_id": concept_id,
                        "version_id": f"{concept_id}-item-only",
                    }
                )
                vectors._write(
                    env, vectors._revise(head, head.payload.model_copy(update={"asset": asset}))
                )
        # The selection fixture starts from an existing cache directory. Concurrent
        # first creation by S2 workers can race Windows path resolution.
        cache_dir = temp / "storepick-vectors"
        cache_dir.mkdir()
        vectors._enable(env, settings, cache_directory=cache_dir.name)
        failures = []
        failure_code = knowledge_production._index_build_failure_code

        def report_build_error(error: Exception) -> str:
            failures.append(error)
            return failure_code(error)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(knowledge_production, "_index_build_failure_code", report_build_error)
            try:
                env.revision = await service._activate(env.service, "representatives")
            except AssertionError:
                if failures:
                    raise failures[-1] from None
                raise
        env.service._pool_bindings = PoolBindingRegistry(max_entries=8, ttl_seconds=60.0)
        yield env


def _request(
    env: Any,
    concepts: dict[str, tuple[str, ...]],
    *,
    job: str = "job-1",
    per_keyword: int = 1,
    total: int | None = None,
) -> Any:
    pool = route.sha(job)
    env.service._pool_bindings.record(
        route.PRINCIPAL, pool, route.binding(env.revision, job_id=job, concepts=concepts)
    )
    request = route.request(
        *(
            route.keyword(f"req-{concept[-1]}", concept_id=concept, pool=pool)
            for concept in concepts
        ),
        job_id=job,
    )
    return type(request).model_validate(
        {
            **request.model_dump(),
            "per_keyword_max_references": per_keyword,
            "total_reference_limit": total,
        }
    )


def _assets(bundle: AutoReferenceBundle) -> dict[str | None, tuple[str, ...]]:
    return {
        keyword.concept_id: tuple(entry.candidate.reference_asset_id for entry in keyword.entries)
        for keyword in bundle.keywords
    }


async def test_a_shared_is_used_when_it_is_the_cleanest_available(
    project_root: Path, project_tmp: Path
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings(), solos=(ROBE,)) as env:
        request = _request(env, {HAT: (SHARED,)})
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: (SHARED,)}
        match = bundle.keywords[0].entries[0].concept_match
        assert match.matched.name == HAT_NAME
        assert match.assertion_id == "assertion-2"
        assert [(item.concept_id, item.name) for item in match.other_shown] == [(ROBE, ROBE_NAME)]


async def test_b_one_shared_picture_has_two_bindings_and_one_slot(
    project_root: Path, project_tmp: Path
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings()) as env:
        request = _request(env, {HAT: (SHARED, "solo-2"), ROBE: (SHARED, "solo-1")}, total=1)
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: (SHARED,), ROBE: (SHARED,)}
        assert bundle.picture_selection.picture_order == (SHARED,)
        assert [word.entries[0].concept_match.assertion_id for word in bundle.keywords] == [
            "assertion-2",
            "assertion-1",
        ]
        assert len(blob_ids_of(bundle)) == 1


async def test_c_separate_pictures_and_named_cap_loss(
    project_root: Path, project_tmp: Path
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings()) as env:
        candidates = {HAT: ("solo-2",), ROBE: ("solo-1",)}
        for cap in (1, 2):
            request = _request(env, candidates, job=f"limit-{cap}", total=cap)
            bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
            assert set(bundle.picture_selection.picture_order) == (
                {"solo-1"} if cap == 1 else {"solo-1", "solo-2"}
            )
            hat = next(word for word in bundle.keywords if word.concept_id == HAT)
            assert (hat.concept_name, hat.concept_drop_reason) == (
                HAT_NAME,
                "picture_limit" if cap == 1 else None,
            )


@pytest.mark.parametrize("limit", [1, 2])
async def test_d_solo_wins_and_picture_cap_controls_shared_extras(
    project_root: Path,
    project_tmp: Path,
    limit: int,
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings(limit)) as env:
        single = _request(env, {HAT: (SHARED, "solo-2")}, job="single")
        bundle = await env.service.freeze_auto_bundle(single, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: ("solo-2",)}
        request = _request(env, {HAT: (SHARED, "solo-2")}, per_keyword=2)
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: ("solo-2", SHARED)[:limit]}
        assert all(entry.identity_key == (HAT,) for entry in bundle.keywords[0].entries)


@pytest.mark.parametrize("confirmed_hat", [True, False])
async def test_e_declared_visibility_stays_declaration(
    project_root: Path, project_tmp: Path, confirmed_hat: bool
) -> None:
    # This solid-color fixture shows neither concept. The approved declaration is all
    # the freeze has. S1 owns model-checked import and S6 owns visual verification.
    async with _environment(
        project_root,
        project_tmp,
        settings=_settings(),
        solos=(),
        confirmed_hat=confirmed_hat,
    ) as env:
        request = _request(env, {HAT: (SHARED,)})
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: (SHARED,) if confirmed_hat else ()}
        assert bundle.keywords[0].concept_drop_reason == (
            None if confirmed_hat else "no_eligible_picture"
        )


async def test_swapped_policy_chooses_separate_solos(project_root: Path, project_tmp: Path) -> None:
    settings = _settings(order=("fewest_unrequested", "representative_rank", "most_requested"))
    async with _environment(project_root, project_tmp, settings=settings) as env:
        request = _request(env, {HAT: (SHARED, "solo-2"), ROBE: (SHARED, "solo-1")}, total=2)
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: ("solo-2",), ROBE: ("solo-1",)}


@pytest.mark.parametrize("change", ["withdrawn", "revoked", "unselected_withdrawal"])
async def test_freeze_checks_exactly_the_selected_pictures(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings()) as env:
        request = _request(env, {HAT: (SHARED, "solo-2")})
        currentness = env.service._require_current_selection

        async def change_head(selections: Any, **kwargs: Any) -> dict[str, str | None]:
            assert {item.asset.asset_id for item in selections} == {"solo-2"}
            if change == "revoked":
                rights = env.store.get_current("rights-1")
                policy = rights.payload.rights_policy
                denied = dict(policy.permissions) | {
                    RightsAction.INDEX_IMAGE: RightsDecision.DENIED
                }
                vectors._write(
                    env,
                    vectors._revise(
                        rights,
                        RightsPolicyPayload(
                            rights_policy=policy.model_copy(
                                update={"permissions": denied, "version_id": "rights-reference-v3"}
                            ),
                        ),
                    ),
                )
            else:
                asset_id = "solo-2" if change == "withdrawn" else "solo-1"
                asset = env.store.get_current(asset_id)
                assert isinstance(asset.payload, AssetPayload)
                records = (
                    asset,
                    env.store.get_current(asset.payload.applicability_id),
                    env.store.get_current(asset.payload.transfer_policy_id),
                )
                vectors._write(
                    env,
                    *(
                        vectors._revise(
                            item, item.payload, lifecycle=KnowledgeLifecycleState.WITHDRAWN
                        )
                        for item in records
                    ),
                )
            return await currentness(selections, **kwargs)

        monkeypatch.setattr(env.service, "_require_current_selection", change_head)
        if change == "unselected_withdrawal":
            bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
            assert _assets(bundle) == {HAT: ("solo-2",)}
        else:
            await service._expect_error(
                env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL),
                409,
                "evidence_not_current",
            )


async def test_v5_reader_rechecks_version_and_assertion_binding(
    project_root: Path,
    project_tmp: Path,
) -> None:
    async with _environment(project_root, project_tmp, settings=_settings()) as env:
        request = _request(env, {HAT: (SHARED,)})
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert isinstance(bundle, AutoReferenceBundleV5)
        wire = canonical_bundle_response_bytes(bundle)
        assert AutoReferenceBundleV5.model_validate_json(wire) == bundle
        with pytest.raises(ValidationError, match="contract version"):
            AutoReferenceBundle.model_validate_json(wire)
        corrupt = bundle.model_dump(mode="python", exclude={"bundle_id", "bundle_sha256"})
        corrupt["keywords"][0]["entries"][0]["concept_match"]["assertion_id"] = "assertion-1"
        digest = _bundle_body_sha256(corrupt)
        corrupt.update(bundle_id=_bundle_id(digest), bundle_sha256=digest)
        with pytest.raises(ValidationError, match="assertion is not bound"):
            AutoReferenceBundleV5.from_wire(corrupt)
        assert await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL) == bundle


async def test_null_replays_v4_and_preserves_legacy_m4(
    project_root: Path,
    project_tmp: Path,
) -> None:
    async with _environment(project_root, project_tmp, settings=None) as env:
        request = _request(env, {HAT: (SHARED, "solo-2")}, per_keyword=2)
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert len(_assets(bundle)[HAT]) == 1
        assert bundle.keywords[0].multiplicity_clamped
        assert {item.partition(":")[0] for item in bundle.keywords[0].clamped_record_ids} | set(
            _assets(bundle)[HAT]
        ) == {SHARED, "solo-2"}
        wire = canonical_bundle_response_bytes(bundle)
        assert AutoReferenceBundle.model_validate_json(wire) == bundle
        with pytest.raises(ValidationError, match="contract version"):
            AutoReferenceBundleV5.model_validate_json(wire)
        capped = _request(env, {HAT: (SHARED,)}, job="disabled-cap", total=1)
        await service._expect_error(
            env.service.freeze_auto_bundle(capped, principal_id=route.PRINCIPAL),
            422,
            "representative_selection_disabled",
        )
        vectors._enable(env, _settings())
        assert (
            canonical_bundle_response_bytes(
                await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
            )
            == wire
        )


def test_profile_refuses_both_retrieval_routes(project_root: Path) -> None:
    path = "configs/services/knowledge.example.yaml"
    profile = load_profile_yaml((project_root / path).read_text(encoding="utf-8"))
    overlay = load_profile_yaml(
        (project_root / "configs/overlays/concept-retrieval.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    profile["knowledge"].update(
        image_vectors=vectors._vector_settings().model_dump(mode="json"),
        reference_selection=_settings().model_dump(mode="json"),
        concept_retrieval=overlay["knowledge"]["concept_retrieval"],
    )
    with pytest.raises(ConfigurationError, match="cannot be combined with concept-retrieval-v3"):
        load_runtime_settings(path, project_root, encoded=yaml.safe_dump(profile).encode())


def test_picture_limit_request_is_strict_and_changes_identity() -> None:
    request = route.request(route.keyword())
    payload = request.model_dump()

    def digest(cap: int) -> str:
        bound = type(request).model_validate({**payload, "total_reference_limit": cap})
        keywords = normalize_auto_bundle_request(bound, max_keywords=2, max_query_characters=128)
        return auto_bundle_request_sha256(route.PRINCIPAL, bound, keywords)

    assert digest(1) != digest(2)
    for value in (0, True, "1"):
        with pytest.raises(ValidationError):
            type(request).model_validate({**payload, "total_reference_limit": value})
    with pytest.raises(ValidationError):
        type(request).model_validate(
            {
                **payload,
                "request_version": AUTO_BUNDLE_REQUEST_VERSION,
                "keywords": (route.keyword(concept_id=None),),
                "total_reference_limit": 1,
            }
        )


def test_aliases_share_the_concept_picture_cap() -> None:
    def picture(requirement: str, asset: str) -> PictureChoice:
        return PictureChoice(requirement, HAT, asset, asset, frozenset({HAT}), 0.0, 1)

    result = choose_request_pictures(
        (picture("first", "only-a"), picture("second", "only-b")),
        wanted=frozenset({HAT}),
        settings=_settings(1),
        per_keyword_limit=2,
        total_limit=2,
        admit=lambda _: True,
    )
    assert result.pictures == ("only-a",)
    assert result.capped_requirements == {"second"}


@given(
    st.sets(st.tuples(st.integers(0, 5), st.integers(0, 2)), max_size=15),
    st.integers(1, 2),
    st.integers(1, 6),
    st.data(),
)
def test_picture_choice_properties(
    memberships: set[tuple[int, int]],
    per_concept: int,
    total: int,
    data: st.DataObject,
) -> None:
    shown = {
        asset: frozenset(str(concept) for item, concept in memberships if item == asset)
        for asset, _ in memberships
    }
    choices = tuple(
        PictureChoice(str(concept), str(concept), str(asset), str(asset), shown[asset], 0.0, 1)
        for asset, concept in sorted(memberships)
    )
    wanted = frozenset(item.concept_id for item in choices)

    def choose(rows: tuple[PictureChoice, ...], concepts: frozenset[str]) -> Any:
        return choose_request_pictures(
            rows,
            wanted=concepts,
            settings=_settings(per_concept),
            per_keyword_limit=2,
            total_limit=total,
            admit=lambda _: True,
        )

    result = choose(choices, wanted)
    assert result == choose(data.draw(st.permutations(choices)), wanted)
    assert len(set(result.pictures)) == len(result.pictures) <= total
    assert {item.requirement_id for item in result.bindings} | result.capped_requirements == wanted
    for concept in wanted:
        assert sum(item.concept_id == concept for item in result.bindings) <= per_concept
        alone = tuple(item for item in choices if item.concept_id == concept)
        if any(item.shown == {concept} for item in alone):
            assert choose(alone, frozenset({concept})).bindings[0].shown == {concept}


@pytest.mark.parametrize("size", [1_000, 10_000])
async def test_three_concepts_only_read_representatives_and_selected_heads(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    size: int,
) -> None:
    async with _environment(
        project_root,
        project_tmp,
        settings=_settings(),
        solos=(ROBE, HAT, THIRD),
    ) as env:
        active = env.service._active
        retriever = active.retriever
        rows = {row.record_id: row for row in active.snapshot.records}
        actual_count = len({row.candidate.reference_asset_id for row in rows.values()})
        sample = next(iter(rows.values()))
        for position in range(size - actual_count):
            asset_id = f"background-{position}"
            record_id = f"{asset_id}{_RECORD_SUFFIX}"
            rows[record_id] = sample.model_copy(
                update={
                    "record_id": record_id,
                    "candidate": sample.candidate.model_copy(
                        update={"reference_asset_id": asset_id}
                    ),
                }
            )
        picture_records: list[str] = []
        current_records: list[str] = []
        get_current = KnowledgeSnapshot.get_current

        def record_by_id(record_id: str) -> Any:
            if record_id in rows:
                picture_records.append(record_id)
            return rows.get(record_id)

        def get_head(snapshot: KnowledgeSnapshot, record_id: str) -> Any:
            current_records.append(record_id)
            return get_current(snapshot, record_id)

        def refuse_full_store(*args: Any, **kwargs: Any) -> Any:
            pytest.fail("representative retrieval attempted a whole-store read")

        monkeypatch.setattr(retriever, "record_by_id", record_by_id)
        monkeypatch.setattr(retriever, "score_records_async", refuse_full_store)
        monkeypatch.setattr(KnowledgeSnapshot, "list_current", refuse_full_store)
        monkeypatch.setattr(KnowledgeSnapshot, "get_current", get_head)
        request = _request(
            env, {HAT: (SHARED, "solo-2"), ROBE: (SHARED, "solo-1"), THIRD: ("solo-3",)}
        )
        bundle = await env.service.freeze_auto_bundle(request, principal_id=route.PRINCIPAL)
        assert _assets(bundle) == {HAT: (SHARED,), ROBE: (SHARED,), THIRD: ("solo-3",)}
        assert len(picture_records) == 7  # Four scoring reads and three selected evidence lookups.
        # Two assets, three assertions, three depicted concepts, two transfers, one right.
        assert len(current_records) == 11
        print(
            f"{size:,} pictures: {len(picture_records)} index records, {len(current_records)} heads"
        )

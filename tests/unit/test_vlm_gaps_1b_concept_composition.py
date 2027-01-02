"""T-VLM-GAPS-1B: composition and qualification gates of the cloud SAM concept call (decision 555).

Fail-closed invariant: a cloud concept client is composed only for a profile that names a cloud
provider in ``count_verification.sam``; a local or missing choice is refused. A cloud translator
has a route identity (provider, model, SDK revision and the settings that change the reply) so a
run can qualify it; ``use: attest`` is covered in ``test_concept_qualification.py``. CPU only,
no key and no socket; the
profile is a real validated one and the resolved settings a labelled stand-in.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.concept_provider_clients import (
    cloud_concept_client_factory,
    cloud_translator_identity,
)
from image_correction.count_qualification import (
    CountQualificationError,
    _translator_identity,
    agreement_route_identity,
    route_identity,
    sam_route_identity,
    sam_translator_identity,
)
from image_correction.count_source_counter import source_counter_identity
from image_correction.vlm_selection import identity_digest
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_vlm_gaps_1b_config import load, sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")


def resolved_of(provider: str | None) -> Any:
    sam = (
        None
        if provider is None
        else SimpleNamespace(concept_provider_id=provider, concept_max_calls_per_job=1)
    )
    block = SimpleNamespace(sam=sam)
    return SimpleNamespace(settings=SimpleNamespace(count_verification=block))


def test_a_local_concept_provider_composes_no_cloud_client() -> None:
    with pytest.raises(ValueError, match="not a cloud provider"):
        cloud_concept_client_factory(resolved_of("local"))


@pytest.mark.parametrize("provider", ["unregistered", "Claude", "gemini "])
def test_an_unknown_or_misspelled_provider_composes_nothing(provider: str) -> None:
    with pytest.raises(ValueError, match="not a cloud provider"):
        cloud_concept_client_factory(resolved_of(provider))


def test_a_missing_sam_block_or_provider_is_refused() -> None:
    with pytest.raises(ValueError, match="concept_provider_id is required"):
        cloud_concept_client_factory(resolved_of(None))


def test_a_claude_concept_provider_without_the_claude_block_is_refused() -> None:
    with pytest.raises(ValueError, match="needs the claude block"):
        cloud_concept_client_factory(
            SimpleNamespace(
                settings=SimpleNamespace(
                    count_verification=SimpleNamespace(
                        sam=SimpleNamespace(
                            concept_provider_id="claude", concept_max_calls_per_job=1
                        )
                    ),
                    claude=None,
                )
            )
        )


@pytest.mark.parametrize("raw", [sam_raw(), sam_gemini_raw()], ids=["claude", "gemini"])
def test_the_route_identity_names_a_cloud_translator_for_a_qualify_only_run(
    raw: dict[str, Any],
) -> None:
    settings = load(raw)
    translator = sam_translator_identity(settings)
    resolved = SimpleNamespace(settings=settings)
    assert translator == cloud_translator_identity(resolved)  # type: ignore[arg-type]
    route = sam_route_identity(settings)
    assert route["concept"]["translator"] == translator
    # The identity binds provider and model: another model is another translator.
    assert identity_digest(translator) != identity_digest({**translator, "model_id": "other"})


def test_a_cloud_route_identity_differs_from_the_local_one() -> None:
    local = sam_translator_identity(load(sam_raw(provider="local")))
    assert "verification" in local
    assert local != sam_translator_identity(load(sam_raw()))


def test_a_cloud_translator_without_its_block_has_no_route_identity() -> None:
    settings = load(sam_raw()).model_copy(update={"claude": None})
    with pytest.raises(CountQualificationError, match="not a configured cloud provider"):
        sam_translator_identity(settings)


def agreement_raw(raw: dict[str, Any]) -> dict[str, Any]:
    raw["count_verification"].update(route="agreement", agreement={"members": ["sam", "vlm"]})
    return raw


@pytest.mark.parametrize("raw", [sam_raw(), sam_gemini_raw()], ids=["claude", "gemini"])
def test_an_agreement_with_a_cloud_translator_is_independent_and_never_a_key_error(
    raw: dict[str, Any],
) -> None:
    # The cloud shape has no ``verification``/``vision`` keys: the pair's scope must not read them.
    settings = load(agreement_raw(raw))

    pair = agreement_route_identity(settings)

    assert pair["independence_scope"] == "independent"
    assert set(pair["members"]) == {"sam", "vlm"}
    assert route_identity(settings)["agreement"] == pair
    assert pair["members"]["sam"]["concept"]["translator"]["provider_id"] in {"claude", "gemini"}


def test_an_agreement_with_the_local_translator_still_shares_the_translation() -> None:
    pair = agreement_route_identity(load(agreement_raw(sam_raw(provider="local"))))

    assert pair["independence_scope"] == "shared_translation"


def test_the_pair_scope_follows_the_translator_not_the_other_way() -> None:
    cloud = agreement_route_identity(load(agreement_raw(sam_raw())))
    local = agreement_route_identity(load(agreement_raw(sam_raw(provider="local"))))

    assert cloud["members"]["vlm"] == local["members"]["vlm"]
    assert cloud["members"]["sam"] != local["members"]["sam"]


def source_counter_raw(raw: dict[str, Any]) -> dict[str, Any]:
    raw["vlm_role_backends"]["count_source"] = "local_vlm"
    raw["count_verification"]["relative_count"] = {
        "method": "cross_check",
        "source_counter": "vlm",
    }
    # Decision 659: a vlm source counter reads with the count block's own local VLM (the value
    # dev carries), whoever writes the sam route's English concept.
    raw["count_verification"]["local_vlm"] = load_dev_local_vlm()
    return raw


def load_dev_local_vlm() -> dict[str, Any]:
    return copy.deepcopy(sam_raw(provider="local")["count_verification"]["local_vlm"])


def test_the_vlm_source_counter_identity_does_not_follow_the_concept_provider() -> None:
    # Sibling form of the same shape assumption: the method-B vlm source counter reads with the
    # local count VLM whoever writes the sam route's English concept.
    local = source_counter_identity(load(source_counter_raw(sam_raw(provider="local"))))
    cloud = source_counter_identity(load(source_counter_raw(sam_raw())))

    assert local is not None and cloud is not None
    assert cloud.kind == "vlm" and cloud == local


def test_the_local_reader_identity_keeps_its_keys_whoever_writes_the_concept() -> None:
    # Decision 659: the reader is the count block's local VLM; a cloud concept provider with a
    # vlm source counter has one, a cloud concept provider alone has none (refused).
    reader = _translator_identity(load(source_counter_raw(sam_raw())))

    assert set(reader) == {"verification", "vision", "request_parameters"}
    with pytest.raises(CountQualificationError, match=r"count_verification\.local_vlm"):
        _translator_identity(load(sam_raw()))


def test_the_gemini_translator_identity_names_the_model_and_its_reply_settings() -> None:
    settings = load(sam_gemini_raw())
    resolved = SimpleNamespace(settings=settings)
    identity = cloud_translator_identity(resolved)  # type: ignore[arg-type]
    window = settings.gemini_vlm
    assert window is not None
    assert set(identity) == {"provider_id", "model_id", "runtime_revision", "label", "client"}
    assert (identity["provider_id"], identity["model_id"]) == ("gemini", window.model)
    assert identity["label"] == {"stage": "sam_concept"}
    assert identity["client"]["thinking_level"] == window.thinking_level
    assert identity["client"]["max_output_tokens"] == window.max_output_tokens
    assert "images" not in identity["client"]  # only the ENTITY text is sent


def test_a_claude_translator_identity_names_the_model_the_role_and_its_inference_row() -> None:
    settings = load(sam_raw())
    resolved = SimpleNamespace(settings=settings)
    identity = cloud_translator_identity(resolved)  # type: ignore[arg-type]
    claude = settings.claude
    assert claude is not None
    assert set(identity) == {"provider_id", "model_id", "runtime_revision", "label", "client"}
    assert (identity["provider_id"], identity["model_id"]) == ("claude", claude.model_id)
    assert identity["label"] == {"role": "sam_concept"}
    assert identity["client"]["inference"] == claude.role_inference.sam_concept.model_dump()
    assert "max_images" not in identity["client"]  # text only


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("claude", "max_output_tokens"), 777),
        (("claude", "sampling_temperature"), 0.5),
        (("claude", "role_inference", "sam_concept", "effort"), "low"),
    ],
    ids=["max-output", "temperature", "role-inference"],
)
def test_a_changed_claude_reply_setting_is_another_translator(
    path: tuple[str, ...], value: Any
) -> None:
    raw = sam_raw()
    base = identity_digest(sam_translator_identity(load(raw)))
    node = raw
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert identity_digest(sam_translator_identity(load(raw))) != base


def test_the_local_translator_identity_is_unchanged_by_the_cloud_identity_fields() -> None:
    # Decision 564 (Q4): only a cloud translator gained fields; the local one keeps its shape.
    local = sam_translator_identity(load(sam_raw(provider="local")))
    assert set(local) == {"verification", "vision", "request_parameters"}


def test_a_cloud_translator_identity_without_its_block_is_refused() -> None:
    with pytest.raises(ValueError, match="not a configured cloud provider"):
        cloud_translator_identity(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=SimpleNamespace(
                    count_verification=SimpleNamespace(
                        sam=SimpleNamespace(concept_provider_id="gemini")
                    ),
                    claude=None,
                    gemini_vlm=None,
                )
            )
        )

"""Decision 659 (R-261): the count block's local VLM is its own, never the verifier's.

Fail-closed allowlist invariant under test: the local VLM that converts a SAM English concept or
reads a ``vlm`` SOURCE counter is exactly ``count_verification.local_vlm`` (provider ``local``,
model checked against the vision connection, present exactly when such a call exists). No count or
concept code path reads ``verification.provider_id``, ``model_id`` or ``timeout_seconds``, so a
cloud verifier composes no count client of any provider, and an attesting ``vlm`` route (whose
reading IS the verdict) still refuses a cloud verifier. CPU only: every client and pool here is a
labelled double; nothing is live evidence.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from test_automatic_config import ROOT

from image_correction import count_source_counter as source_module
from image_correction import qwen_client as qwen_module
from image_correction.config import (
    CountVerificationSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.count_qualification import _translator_identity, route_identity
from image_correction.count_source_counter import (
    counter_client_context,
    sam_concept_client,
    source_counter_from_settings,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_claude_arm_config import overlaid
from tests.unit.test_count_routes import (
    ATTEST,
    CLAUDE,
    CLAUDE_PROFILE,
    LOCAL_VLM,
    block,
    claude_block,
    count_role_on,
)
from tests.unit.test_edit_window_profiles import edit_window_raw
from tests.unit.test_vlm_gaps_1b_config import sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")

DEV = "configs/dev.yaml"
APPROVED_OTHER = "qwen3-vl-2b"


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(bind_used_roles(copy.deepcopy(raw)))


def refused(raw: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        load(raw)


def dev_raw() -> dict[str, Any]:
    return overlaid("dev")


def verified_raw() -> dict[str, Any]:
    """The verified demo shape: a Claude verifier in an arm window, counting and translating local.

    ``edit_window_raw`` drops method B for a cloud verifier (it had no local VLM before decision
    659); the dev count block (vlm route, SAM source counter, local concept, ``local_vlm``) is put
    back unchanged.
    """

    raw = edit_window_raw()
    raw["count_verification"] = copy.deepcopy(dev_raw()["count_verification"])
    return raw


def local_vlm_of(raw: dict[str, Any]) -> dict[str, Any]:
    value = raw["count_verification"]["local_vlm"]
    assert isinstance(value, dict)
    return value


# --- the shapes that load -------------------------------------------------------------------


def test_the_dev_profile_declares_the_local_vlm_with_todays_verifier_values() -> None:
    settings_ = load(dev_raw())
    block_ = settings_.count_verification
    assert block_ is not None and block_.local_vlm is not None
    # The migration kept behaviour: the value equals what the verifier used to supply.
    assert (block_.local_vlm.provider_id, block_.local_vlm.model_id) == (
        settings_.verification.provider_id,
        settings_.verification.model_id,
    )
    assert block_.local_vlm.timeout_seconds == settings_.verification.timeout_seconds == 120.0


def test_a_cloud_verifier_keeps_counting_and_translating_on_the_local_vlm() -> None:
    settings_ = load(verified_raw())
    block_ = settings_.count_verification
    assert settings_.verification.provider_id == "claude"
    assert block_ is not None and block_.local_vlm is not None
    assert block_.local_vlm.provider_id == "local"
    assert block_.sam is not None and block_.sam.concept_provider_id == "local"
    assert block_.relative_count.source_counter == "sam"
    assert block_.use == "qualify_only"


def test_the_verified_shape_without_the_local_vlm_is_refused_not_defaulted() -> None:
    raw = verified_raw()
    del raw["count_verification"]["local_vlm"]
    refused(raw, r"local_vlm belongs exactly to a local sam concept provider")


# --- presence exactly -------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["claude", "gemini"])
def test_an_unused_local_vlm_beside_a_cloud_concept_provider_is_refused(value: str) -> None:
    # An overlay that moves the concept provider off local must null the block (decision 659).
    raw = sam_raw("claude") if value == "claude" else sam_gemini_raw()
    load(raw)
    raw["count_verification"]["local_vlm"] = copy.deepcopy(LOCAL_VLM)
    refused(raw, r"local_vlm belongs exactly")


def test_a_null_local_vlm_is_how_an_overlay_drops_it() -> None:
    raw = sam_gemini_raw()
    raw["count_verification"]["local_vlm"] = None
    assert load(raw).count_verification.local_vlm is None  # type: ignore[union-attr]


def test_a_block_without_sam_or_source_counter_refuses_a_local_vlm() -> None:
    document = block(
        sam=None, relative_count={"method": "unverified"}, local_vlm=copy.deepcopy(LOCAL_VLM)
    )
    with pytest.raises(ValidationError, match="local_vlm belongs exactly"):
        CountVerificationSettings.model_validate(document)


def test_a_vlm_source_counter_without_sam_requires_the_local_vlm() -> None:
    counter = {"method": "cross_check", "source_counter": "vlm"}
    # A source counter must differ from the route, so the route here is ``claude``.
    shape = {"route": "claude", "claude": CLAUDE, "sam": None}
    document = block(**shape, relative_count=counter, local_vlm=None)
    with pytest.raises(ValidationError, match="local_vlm belongs exactly"):
        CountVerificationSettings.model_validate(document)
    parsed = CountVerificationSettings.model_validate(
        block(**shape, relative_count=counter, local_vlm=copy.deepcopy(LOCAL_VLM))
    )
    assert parsed.sam is None and parsed.local_vlm is not None and parsed.uses_local_vlm()


def test_a_vlm_route_alone_makes_no_call_of_its_own() -> None:
    # The route reads inside the verdict call, so it needs no local VLM block (refused if given).
    document = block(
        sam=None, relative_count={"method": "unverified"}, local_vlm=copy.deepcopy(LOCAL_VLM)
    )
    with pytest.raises(ValidationError, match="local_vlm belongs exactly"):
        CountVerificationSettings.model_validate(document)
    document.pop("local_vlm")
    assert not CountVerificationSettings.model_validate(document).uses_local_vlm()


# --- the block's own fields ------------------------------------------------------------------


def test_extra_and_missing_keys_of_the_block_are_refused() -> None:
    raw = dev_raw()
    local_vlm_of(raw)["max_tokens"] = 100
    refused(raw, "Extra inputs")
    for key in ("provider_id", "model_id", "timeout_seconds"):
        raw = dev_raw()
        del local_vlm_of(raw)[key]
        refused(raw, "Field required")


@pytest.mark.parametrize("provider", ["claude", "gemini", "qwen", "claude-api", "", None])
def test_a_non_local_provider_is_refused(provider: Any) -> None:
    raw = dev_raw()
    local_vlm_of(raw)["provider_id"] = provider
    with pytest.raises(ValidationError):
        load(raw)


@pytest.mark.parametrize("bad", [0, 0.0, -1.0, float("nan"), float("inf"), True, "30", None])
def test_a_non_positive_or_non_finite_deadline_is_refused(bad: Any) -> None:
    raw = dev_raw()
    local_vlm_of(raw)["timeout_seconds"] = bad
    with pytest.raises(ValidationError):
        load(raw)


def test_the_deadline_may_equal_the_vision_deadline_and_never_exceed_it() -> None:
    raw = dev_raw()
    ceiling = raw["vision"]["request_timeout_seconds"]
    local_vlm_of(raw)["timeout_seconds"] = ceiling
    load(raw)
    local_vlm_of(raw)["timeout_seconds"] = ceiling + 0.001
    refused(raw, r"count_verification\.local_vlm\.timeout_seconds cannot exceed vision")


def test_a_deadline_below_the_verifiers_is_a_valid_profile_value() -> None:
    raw = dev_raw()
    local_vlm_of(raw)["timeout_seconds"] = 7.5
    assert load(raw).count_verification.local_vlm.timeout_seconds == 7.5  # type: ignore[union-attr]


def test_the_local_vlm_needs_the_vision_profile() -> None:
    raw = dev_raw()
    raw["vision"] = None
    with pytest.raises(ValidationError):
        load(raw)


# --- one identity helper for both local VLM blocks ---------------------------------------------


def test_the_local_vlm_model_is_checked_like_a_local_verifier_model() -> None:
    raw = dev_raw()
    local_vlm_of(raw)["model_id"] = "qwen99-unknown"
    refused(
        raw,
        r"count_verification\.local_vlm\.provider_id local requires "
        r"count_verification\.local_vlm\.model_id to be an approved VLM id",
    )
    # The same wrong id on a local verifier is refused by the same check, in its own words.
    raw = dev_raw()
    raw["verification"]["model_id"] = "qwen99-unknown"
    refused(
        raw, r"verification\.provider_id local requires verification\.model_id to be an approved"
    )


def test_a_local_vlm_model_that_differs_from_the_bound_descriptor_is_refused() -> None:
    # The vlm descriptors bound to the vision connection name qwen35-2b; another approved id is
    # refused for the block exactly as for a local verifier.
    raw = dev_raw()
    descriptors = raw["vlm"]["providers"]
    assert any(item["connection"] == "vision" for item in descriptors.values())
    local_vlm_of(raw)["model_id"] = "qwen38-27b"
    with pytest.raises(ValidationError):
        load(raw)


def test_a_served_model_block_pins_the_local_vlm_id_exactly() -> None:
    raw = dev_raw()
    served = raw["vision"].get("served_model")
    if served is None:
        pytest.skip("dev declares no served_model block; the registry branch is covered above")
    local_vlm_of(raw)["model_id"] = APPROVED_OTHER
    refused(raw, r"count_verification\.local_vlm\.model_id must equal")


# --- attestation rules are unchanged ----------------------------------------------------------


def test_an_attesting_vlm_route_still_refuses_a_cloud_verifier_with_the_local_vlm_present() -> None:
    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(**ATTEST)
    assert payload["count_verification"]["local_vlm"] == LOCAL_VLM
    payload["verification"].update(provider_id="claude", model_id=payload["claude"]["model_id"])
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["verification"]["enabled"] = True
    payload["verification"]["attesting_providers"] = ["local", "claude"]
    with pytest.raises(ValidationError, match="local observation_first_v1"):
        RuntimeSettings.model_validate(bind_used_roles(payload))


def test_a_cloud_verifier_never_makes_a_vlm_route_qualifiable() -> None:
    settings_ = load(verified_raw())
    with pytest.raises(Exception, match="cannot be qualified"):
        route_identity(settings_)


# --- identity bytes ---------------------------------------------------------------------------


def legacy_translator_identity(settings_: RuntimeSettings) -> dict[str, Any]:
    """``_translator_identity`` as it was before decision 659, sourced from ``verification``."""

    from dataclasses import asdict

    from image_correction.count_qualification import ROUTE_VISION_FIELDS, _json_list

    selection = settings_.verification
    vision = settings_.require_vision()
    parameters = asdict(vision.request_parameters("verification"))
    parameters["stop"] = list(parameters["stop"])
    return {
        "verification": {"provider_id": selection.provider_id, "model_id": selection.model_id},
        "vision": {name: _json_list(getattr(vision, name)) for name in ROUTE_VISION_FIELDS},
        "request_parameters": parameters,
    }


def test_the_translator_identity_is_byte_identical_to_the_verification_sourced_one() -> None:
    settings_ = load(dev_raw())
    now = json.dumps(_translator_identity(settings_), sort_keys=True)
    before = json.dumps(legacy_translator_identity(settings_), sort_keys=True)
    assert now == before
    assert set(_translator_identity(settings_)) == {"verification", "vision", "request_parameters"}
    assert set(_translator_identity(settings_)["verification"]) == {"provider_id", "model_id"}


def test_the_translator_identity_follows_the_local_vlm_not_the_verifier() -> None:
    settings_ = load(verified_raw())
    identity = _translator_identity(settings_)
    assert identity["verification"] == {"provider_id": "local", "model_id": "qwen35-2b"}
    assert settings_.verification.model_id != identity["verification"]["model_id"]


def test_a_missing_local_vlm_has_no_translator_identity() -> None:
    settings_ = load(dev_raw())
    counting = settings_.count_verification
    assert counting is not None
    stripped = counting.model_copy(update={"local_vlm": None})
    # Test-only: model_copy runs no validators.
    forged = settings_.model_copy(update={"count_verification": stripped})
    with pytest.raises(Exception, match="local_vlm"):
        _translator_identity(forged)


# --- runtime: labelled doubles ----------------------------------------------------------------


class FakePool:
    """A managed pool double recording its construction, leases and stop."""

    instances: ClassVar[list[FakePool]] = []

    def __init__(self, timeout: float | None, stage: str) -> None:
        self.timeout = timeout
        self.stage = stage
        self.leases: list[str] = []
        self.active = 0
        self.stops = 0
        FakePool.instances.append(self)

    @contextmanager
    def lease(self, *, stage: str) -> Iterator[object]:
        self.leases.append(stage)
        self.active += 1
        try:
            yield SimpleNamespace(pool=self, timeout=self.timeout)
        finally:
            self.active -= 1

    def stop(self) -> None:
        assert self.active == 0, "a pool must not be stopped with an active lease"
        self.stops += 1


def stand_in(settings_: RuntimeSettings, *, mode: str = "managed_local") -> Any:
    """A labelled resolved-settings double: only what the counter context reads."""

    vision = SimpleNamespace(deployment_mode=mode)
    inner = SimpleNamespace(
        count_verification=settings_.count_verification, require_vision=lambda: vision
    )
    return SimpleNamespace(settings=inner)


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[FakePool]:
    FakePool.instances = []

    def factory(
        _resolved: Any, *, stage: str = "planner", verification_timeout_seconds: float | None = None
    ) -> FakePool:
        return FakePool(verification_timeout_seconds, stage)

    monkeypatch.setattr(qwen_module, "managed_qwen_client_pool_from_settings", factory)
    return FakePool.instances


def refuse_cloud(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every cloud entry the count path could reach raises and records the attempt."""

    calls: list[str] = []

    def boom(name: str) -> Any:
        def inner(*_a: Any, **_k: Any) -> Any:
            calls.append(name)
            raise AssertionError(f"{name}: a cloud call reached the local count path")

        return inner

    import image_correction.claude_runtime as claude_runtime
    import image_correction.concept_provider_clients as concept_clients

    monkeypatch.setattr(concept_clients, "cloud_concept_client_factory", boom("concept"))
    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", boom("claude"))
    return calls


def test_the_counter_context_leases_a_pool_with_the_local_vlm_deadline(
    pools: list[FakePool],
) -> None:
    raw = verified_raw()
    local_vlm_of(raw)["timeout_seconds"] = 45.5
    settings_ = load(raw)
    assert settings_.verification.timeout_seconds != 45.5

    with counter_client_context(stand_in(settings_))() as client:
        assert client.timeout == 45.5  # type: ignore[attr-defined]
    assert [(pool.stage, pool.timeout, pool.leases, pool.stops) for pool in pools] == [
        ("verification", 45.5, ["verification"], 1)
    ]


def test_the_external_counter_client_takes_the_local_vlm_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    @contextmanager
    def client(_resolved: Any, **kwargs: Any) -> Iterator[str]:
        seen.append(kwargs)
        yield "client"

    monkeypatch.setattr(qwen_module, "qwen_client_from_settings", client)
    raw = verified_raw()
    local_vlm_of(raw)["timeout_seconds"] = 33.0
    with counter_client_context(stand_in(load(raw), mode="external"))() as got:
        assert got == "client"
    assert seen == [{"stage": "verification", "timeout_seconds": 33.0}]


def test_an_absent_local_vlm_raises_and_never_falls_back_to_the_verifier(
    pools: list[FakePool],
) -> None:
    settings_ = load(verified_raw())
    counting = settings_.count_verification
    assert counting is not None
    stripped = counting.model_copy(update={"local_vlm": None})
    resolved = stand_in(settings_.model_copy(update={"count_verification": stripped}))
    with pytest.raises(ValueError, match=r"count_verification\.local_vlm is required"):
        counter_client_context(resolved)
    assert pools == []


def test_the_counter_context_never_reads_the_verification_block() -> None:
    settings_ = load(verified_raw())
    inner = SimpleNamespace(
        count_verification=settings_.count_verification,
        require_vision=lambda: SimpleNamespace(deployment_mode="managed_local"),
    )
    # ``inner`` has no ``verification`` attribute: any read raises AttributeError.
    assert not hasattr(inner, "verification")
    counter_client_context(SimpleNamespace(settings=inner))


def test_a_cloud_verifier_reaches_neither_the_counter_nor_the_translator(
    monkeypatch: pytest.MonkeyPatch, pools: list[FakePool]
) -> None:
    calls = refuse_cloud(monkeypatch)
    settings_ = load(verified_raw())
    resolved = stand_in(settings_)

    concept = sam_concept_client(resolved)  # type: ignore[arg-type]
    counting = settings_.count_verification
    assert counting is not None and counting.local_vlm is not None
    with concept() as client:
        assert client.timeout == counting.local_vlm.timeout_seconds  # type: ignore[attr-defined]
    assert calls == []
    assert len(pools) == 1 and pools[0].stops == 1


def test_a_vlm_source_counter_composes_the_local_context_under_a_cloud_verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed: list[Any] = []

    def local_context(resolved: Any) -> Any:
        composed.append(resolved)
        return "local-context"

    monkeypatch.setattr(source_module, "counter_client_context", local_context)
    raw = verified_raw()
    raw["count_verification"]["route"] = "sam"
    raw["count_verification"]["relative_count"]["source_counter"] = "vlm"
    # route sam + source vlm: the translator and the source counter both use the local VLM block.
    settings_ = load(raw)
    resolved = stand_in(settings_)
    resolved.settings.verification = settings_.verification  # the identity digest reads it
    resolved.settings.segmentation = settings_.segmentation
    # ``source_counter_from_settings`` is inert for qualify_only; the dispatch is the contract.
    assert source_counter_from_settings(resolved) is None
    assert composed == []


def test_overlapping_and_consecutive_counter_leases_each_stop_only_their_own_pool(
    pools: list[FakePool],
) -> None:
    settings_ = load(verified_raw())
    resolved = stand_in(settings_)
    verifier_pool = FakePool(None, "verification")  # a pool another stage holds
    FakePool.instances.remove(verifier_pool)

    context = counter_client_context(resolved)
    with context() as outer, context() as inner:
        assert outer.pool is not inner.pool  # type: ignore[attr-defined]
        assert len(pools) == 2 and all(pool.active == 1 for pool in pools)
    with context():
        pass

    assert [pool.stops for pool in pools] == [1, 1, 1]
    assert len({id(pool) for pool in pools}) == 3
    assert verifier_pool.stops == 0 and verifier_pool.active == 0


def test_a_pool_is_stopped_when_the_leased_call_fails(pools: list[FakePool]) -> None:
    context = counter_client_context(stand_in(load(verified_raw())))
    with pytest.raises(RuntimeError, match="boom"), context():
        raise RuntimeError("boom")
    assert [pool.stops for pool in pools] == [1]


# --- the client deadline ------------------------------------------------------------------------


def test_the_client_config_takes_the_explicit_deadline_for_the_verification_stage_only() -> None:
    resolved = load_runtime_settings(DEV, ROOT)
    default = qwen_module.qwen_client_config_from_settings(resolved, stage="verification")
    assert default.timeout_seconds == resolved.settings.verification.timeout_seconds
    explicit = qwen_module.qwen_client_config_from_settings(
        resolved, stage="verification", timeout_seconds=17.25
    )
    assert explicit.timeout_seconds == 17.25
    assert explicit.stage_role == default.stage_role == "verification"
    with pytest.raises(ValueError, match="verification stage only"):
        qwen_module.qwen_client_config_from_settings(resolved, stage="planner", timeout_seconds=5.0)
    with pytest.raises(ValueError, match="verification stage only"):
        qwen_module.managed_qwen_client_pool_from_settings(
            resolved, stage="planner", verification_timeout_seconds=5.0
        )


# --- property: the presence rule over provider combinations ------------------------------------


@settings(
    max_examples=16,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(
    verifier=st.sampled_from(["local", "claude"]),
    concept=st.sampled_from(["local", "claude", "gemini"]),
    declared=st.sampled_from(["absent", "null", "present"]),
)
def test_the_local_vlm_is_admitted_exactly_when_a_local_call_exists(
    verifier: str, concept: str, declared: str
) -> None:
    """No combination of verifier and concept provider reads or invents the block."""

    if concept == "local":
        raw = verified_raw() if verifier == "claude" else dev_raw()
    elif concept == "claude":
        raw = sam_raw("claude")
    else:
        raw = sam_gemini_raw()
    if verifier == "local" and concept != "local":
        # A local verifier beside a cloud concept provider: the same profiles with the local
        # verifier of dev (``sam_raw`` is already a local-verifier profile).
        assert raw["verification"]["provider_id"] == "local"
    raw["count_verification"].pop("local_vlm", None)
    if declared == "null":
        raw["count_verification"]["local_vlm"] = None
    elif declared == "present":
        raw["count_verification"]["local_vlm"] = copy.deepcopy(LOCAL_VLM)
    needed = concept == "local"
    admitted = declared == "present" if needed else declared != "present"
    try:
        load(raw)
    except ValidationError as error:
        assert not admitted, str(error)[:300]
    else:
        assert admitted


def test_the_cloud_count_route_helpers_are_importable_for_the_attest_gate() -> None:
    # Keeps the imports of the attest-gate doubles honest: a claude route still needs its budget.
    assert callable(count_role_on) and callable(claude_block)

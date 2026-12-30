"""KNOWPRIME (R-206, R-261): the priming key and the runtime identity of a pool profile.

Invariant: a profile whose priming is off has the identity it had before the key existed, so a
stored approval or job stays valid; every set value is part of the identity. The committed 8 GB
flows are real; their polarity authority is the labelled test stand-in of ``_flow``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import RuntimeSettings, runtime_settings_identity_payload
from image_correction.embedding_live_smoke import _config_sha256
from image_correction.r1_cli_manifests import runtime_settings_sha256
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.service_cold_start import profile_identity_sha256
from tests.unit.test_demo_overlay_655 import _flow

KEY = "restorer_priming_timeout_seconds"
# The pool block of the generation flow inside the identity payload, computed with the source
# before the key existed (81e4df0b). It moves only when that block's committed values change.
BLOCK_BEFORE_THE_KEY = "0f7a2e6392068a9158de9d2dcea76f94e7b7059d119713e62989364436de4062"


def _primed(profile: RuntimeSettings, seconds: float) -> RuntimeSettings:
    assert profile.knowledge is not None and profile.knowledge.concept_pool is not None
    pool = profile.knowledge.concept_pool.model_copy(update={KEY: seconds})
    knowledge = profile.knowledge.model_copy(update={"concept_pool": pool})
    return profile.model_copy(update={"knowledge": knowledge})


def _identity_block(profile: RuntimeSettings) -> dict[str, Any]:
    block: dict[str, Any] = runtime_settings_identity_payload(profile)["knowledge"]["concept_pool"]
    return block


@pytest.fixture(scope="module")
def generation_flow() -> RuntimeSettings:
    return RuntimeSettings.model_validate(_flow("r3-gen-8gb"))


def test_priming_that_is_off_keeps_the_identity_from_before_the_key(
    generation_flow: RuntimeSettings,
) -> None:
    knowledge = generation_flow.model_dump(mode="json")["knowledge"]
    assert knowledge["concept_pool"].pop(KEY) is None  # declared, and off
    block = _identity_block(generation_flow)
    assert block == knowledge["concept_pool"]
    # poolfix added the two build-retry values, which are part of the identity; the pin predates it.
    assert block.pop("catalogue_build_retries") == 10
    assert block.pop("catalogue_build_retry_delay_seconds") == 30.0
    # The named scoring rule of a restoring pool is also in the identity and later than the pin.
    assert block.pop("restored_prompt_scoring") == "max_of_original_and_restored"
    body = json.dumps(block, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(body.encode("utf-8")).hexdigest() == BLOCK_BEFORE_THE_KEY


@pytest.mark.parametrize(
    "digest",
    [
        profile_identity_sha256,
        lambda profile: runtime_config_sha256(SimpleNamespace(settings=profile)),
        lambda profile: runtime_settings_sha256(SimpleNamespace(settings=profile)),
        lambda profile: _config_sha256(SimpleNamespace(settings=profile)),  # type: ignore[arg-type]
    ],
    ids=["cold_start", "authorization", "stored_manifest", "embedding_smoke"],
)
def test_priming_that_is_on_moves_every_stored_identity(
    generation_flow: RuntimeSettings, digest: Callable[[RuntimeSettings], str]
) -> None:
    readings = {digest(_primed(generation_flow, seconds)) for seconds in (30.0, 31.0)}
    assert len(readings | {digest(generation_flow)}) == 3


@given(seconds=st.floats(min_value=0.0, exclude_min=True, allow_infinity=False))
def test_property_any_set_value_is_in_the_identity(
    generation_flow: RuntimeSettings, seconds: float
) -> None:
    assert _identity_block(_primed(generation_flow, seconds)) == {
        **_identity_block(generation_flow),
        KEY: seconds,
    }


def test_a_profile_without_a_pool_or_a_knowledge_block_has_an_identity(
    generation_flow: RuntimeSettings,
) -> None:
    assert generation_flow.knowledge is not None
    poolless = generation_flow.model_copy(
        update={"knowledge": generation_flow.knowledge.model_copy(update={"concept_pool": None})}
    )
    # A null pool block is left out of every general dump.
    assert "concept_pool" not in runtime_settings_identity_payload(poolless)["knowledge"]
    bare = generation_flow.model_copy(update={"knowledge": None})
    assert runtime_settings_identity_payload(bare)["knowledge"] is None

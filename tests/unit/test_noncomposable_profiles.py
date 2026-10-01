"""Each registered noncomposable tracked profile refuses for exactly its recorded reason.

Evidence class: ``unit``. Profile sweeps skip the registry entries, so this test keeps them
honest: a listed profile that starts loading, or fails for another reason, fails here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from image_correction.config import ConfigurationError, load_runtime_settings
from tests.support.tracked_profiles import NONCOMPOSABLE_TRACKED_PROFILES, is_noncomposable

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("profile", "reason"), sorted(NONCOMPOSABLE_TRACKED_PROFILES.items()))
def test_registered_profile_refuses_for_its_recorded_reason(profile: str, reason: str) -> None:
    assert (ROOT / profile).is_file(), profile
    with pytest.raises(ConfigurationError, match="configuration did not pass validation") as caught:
        load_runtime_settings(profile, ROOT)
    assert reason in str(caught.value.__cause__)


def test_registry_matching_is_exact_by_path_suffix() -> None:
    name = next(iter(NONCOMPOSABLE_TRACKED_PROFILES))
    assert is_noncomposable(name)
    assert is_noncomposable(str(ROOT / name))
    assert not is_noncomposable("configs/dev.yaml")
    assert not is_noncomposable("x" + name)

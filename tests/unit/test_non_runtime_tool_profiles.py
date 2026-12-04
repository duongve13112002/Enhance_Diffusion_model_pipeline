"""Registered tool documents under configs/services/ stay loadable by their own loader.

Runtime-profile sweeps skip ``NON_RUNTIME_TOOL_PROFILES``; this proves each entry still loads
as the file kind named in the registry and that no runtime loader accepts it, so an entry
cannot hide a broken profile or a real runtime profile.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.concept_model_pool import load_concept_model_pool
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.diacritics_restoration import load_restorer_profile
from image_correction.reranker import load_reranker_profile
from scripts.retrieval_eval.compare_multimodal_embeddings import (
    load_profile as load_comparison_profile,
)
from tests.support.tracked_profiles import NON_RUNTIME_TOOL_PROFILES, is_non_runtime

ROOT = Path(__file__).resolve().parents[2]

# Registry path -> (the single top-level block, the loader that owns the document).
OWN_LOADERS: dict[str, tuple[str, Callable[[Path, Path], Any]]] = {
    "configs/evaluation/m833-multimodal-comparison.example.yaml": (
        "multimodal_embedding_comparison",
        load_comparison_profile,
    ),
    "configs/services/concept-models.dev-8gb.example.yaml": (
        "concept_model_pool",
        load_concept_model_pool,
    ),
    "configs/services/concept-models.h200.example.yaml": (
        "concept_model_pool",
        load_concept_model_pool,
    ),
    "configs/services/concept-models.l40s.example.yaml": (
        "concept_model_pool",
        load_concept_model_pool,
    ),
    "configs/services/diacritics-restorer.example.yaml": (
        "diacritics_restorer",
        load_restorer_profile,
    ),
    "configs/services/reranker.example.yaml": ("reranker", load_reranker_profile),
}


def test_every_registered_tool_profile_has_an_own_loader() -> None:
    assert set(NON_RUNTIME_TOOL_PROFILES) == set(OWN_LOADERS)
    assert all(is_non_runtime(name) for name in NON_RUNTIME_TOOL_PROFILES)


@pytest.mark.parametrize("name", sorted(NON_RUNTIME_TOOL_PROFILES))
def test_registered_tool_profile_loads_with_its_own_loader_only(name: str) -> None:
    block, loader = OWN_LOADERS[name]
    raw = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    assert set(raw) == {block}
    loader(ROOT, Path(name))
    with pytest.raises(ConfigurationError):
        load_runtime_settings(name, ROOT)

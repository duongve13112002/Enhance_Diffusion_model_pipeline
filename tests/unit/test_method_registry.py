"""D7/P6 (decision 315): retrieval and diagnostic method names are registry keys, not Literals.

The registry holds one entry per axis today (no second backend exists, so none is invented). The
override tests install a labelled TEST-ONLY entry to prove that validation reads the registry and
that every consumer (profile settings and the retrieval settings) follows it; nothing here shows a
second backend working.
"""

from __future__ import annotations

import copy
import unicodedata
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import method_registry
from image_correction.config import KnowledgeIndexSettings, VlmDiagnosticSettings
from image_correction.method_registry import (
    DENSE_BACKEND,
    DIAGNOSTIC_PROVIDER,
    FUSION_ALGORITHM,
    LEXICAL_BACKEND,
    REGISTERED_METHODS,
    require_method,
)
from image_correction.reference_retrieval import (
    IMPLEMENTED_DENSE_BACKEND,
    IMPLEMENTED_FUSION_ALGORITHM,
    IMPLEMENTED_LEXICAL_BACKEND,
    HybridReferenceRetriever,
    HybridRetrievalError,
)
from tests.unit.test_reference_retrieval import retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
TEST_ONLY = "test_only_method_not_a_backend"
AXES = (LEXICAL_BACKEND, DENSE_BACKEND, FUSION_ALGORITHM, DIAGNOSTIC_PROVIDER)
TODAY = {
    LEXICAL_BACKEND: "sqlite_fts5",
    DENSE_BACKEND: "exact_cosine",
    FUSION_ALGORITHM: "weighted_sum_v1",
    DIAGNOSTIC_PROVIDER: "gemini_developer_api",
}
INDEX_FIELD = {
    LEXICAL_BACKEND: "lexical_backend",
    DENSE_BACKEND: "dense_backend",
    FUSION_ALGORITHM: "fusion_algorithm",
}


def profile_block(*path: str) -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    for part in path:
        raw = raw[part]
    return copy.deepcopy(raw)  # type: ignore[no-any-return]


@pytest.fixture
def test_only_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register ``TEST_ONLY`` on every axis (labelled test-only; no implementation behind it)."""

    monkeypatch.setattr(
        method_registry,
        "REGISTERED_METHODS",
        MappingProxyType({axis: keys | {TEST_ONLY} for axis, keys in REGISTERED_METHODS.items()}),
    )


def test_the_registry_has_exactly_todays_one_entry_per_axis() -> None:
    assert {axis: set(keys) for axis, keys in REGISTERED_METHODS.items()} == {
        axis: {key} for axis, key in TODAY.items()
    }


def test_the_committed_profile_values_are_the_registered_keys() -> None:
    index = KnowledgeIndexSettings.model_validate(profile_block("knowledge", "index"))
    for axis, field in INDEX_FIELD.items():
        assert getattr(index, field) == TODAY[axis]
    assert (
        VlmDiagnosticSettings.model_validate(profile_block("vlm_diagnostic")).provider
        == (TODAY[DIAGNOSTIC_PROVIDER])
    )


@pytest.mark.parametrize("axis", sorted(INDEX_FIELD))
def test_knowledge_index_accepts_a_registered_override_and_refuses_the_rest(
    axis: str, test_only_entry: None
) -> None:
    field = INDEX_FIELD[axis]
    block = profile_block("knowledge", "index")
    assert (
        getattr(KnowledgeIndexSettings.model_validate(block | {field: TEST_ONLY}), field)
        == TEST_ONLY
    )
    for bad in (TEST_ONLY.upper(), f" {TEST_ONLY}", "other", "", None, 1):
        with pytest.raises(ValidationError, match=r"registered|string"):
            KnowledgeIndexSettings.model_validate(block | {field: bad})
    missing = {key: value for key, value in block.items() if key != field}
    with pytest.raises(ValidationError, match=field):
        KnowledgeIndexSettings.model_validate(missing)


@pytest.mark.parametrize("axis", sorted(INDEX_FIELD))
def test_knowledge_index_refuses_an_unregistered_key_and_lists_the_allowed_ones(axis: str) -> None:
    block = profile_block("knowledge", "index")
    with pytest.raises(ValidationError, match=rf"allowed: \['{TODAY[axis]}'\]"):
        KnowledgeIndexSettings.model_validate(block | {INDEX_FIELD[axis]: TEST_ONLY})


@pytest.mark.parametrize("axis", sorted(INDEX_FIELD))
def test_the_retrieval_settings_follow_the_same_registry(
    axis: str, tmp_path: Path, test_only_entry: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    field = INDEX_FIELD[axis]
    assert getattr(retrieval_settings(tmp_path, **{field: TEST_ONLY}), field) == TEST_ONLY
    monkeypatch.undo()
    with pytest.raises(ValidationError, match="registered"):
        retrieval_settings(tmp_path, **{field: TEST_ONLY})


@pytest.mark.parametrize("axis", sorted(INDEX_FIELD))
def test_the_retriever_refuses_a_registered_key_that_has_no_implementation(
    axis: str, tmp_path: Path, test_only_entry: None
) -> None:
    """A key in the registry without code in this build must not be ignored (decision 315)."""

    field = INDEX_FIELD[axis]
    registered = retrieval_settings(tmp_path, **{field: TEST_ONLY})
    with pytest.raises(HybridRetrievalError, match=rf"{field} '{TEST_ONLY}' .*no implementation"):
        HybridReferenceRetriever(registered)
    HybridReferenceRetriever(retrieval_settings(tmp_path))


def test_the_implemented_keys_are_the_registered_ones() -> None:
    assert {axis: TODAY[axis] for axis in INDEX_FIELD} == {
        LEXICAL_BACKEND: IMPLEMENTED_LEXICAL_BACKEND,
        DENSE_BACKEND: IMPLEMENTED_DENSE_BACKEND,
        FUSION_ALGORITHM: IMPLEMENTED_FUSION_ALGORITHM,
    }


def test_the_diagnostic_provider_accepts_a_registered_override_and_refuses_the_rest(
    test_only_entry: None,
) -> None:
    block = profile_block("vlm_diagnostic")
    assert (
        VlmDiagnosticSettings.model_validate(block | {"provider": TEST_ONLY}).provider == TEST_ONLY
    )
    for bad in ("Gemini_Developer_API", "gemini", "", None):
        with pytest.raises(ValidationError):
            VlmDiagnosticSettings.model_validate(block | {"provider": bad})
    missing = {key: value for key, value in block.items() if key != "provider"}
    with pytest.raises(ValidationError, match="explicitly"):
        VlmDiagnosticSettings.model_validate(missing)


def test_an_unknown_axis_is_a_caller_defect() -> None:
    with pytest.raises(ValueError, match="unknown method axis"):
        require_method("knowledge.rerank_backend", "anything")


def _variants(key: str) -> st.SearchStrategy[str]:
    return st.one_of(
        st.just(key),
        st.just(key.upper()),
        st.just(key.title()),
        st.just(f" {key}"),
        st.just(f"{key}\n"),
        st.just(key.replace("_", "-")),
        st.just(unicodedata.normalize("NFKC", key).replace("s", chr(0xFF53), 1)),
        st.just(key[:-1]),
        st.just(key + "​"),
        st.text(max_size=24),
    )


@settings(max_examples=300, deadline=None)
@given(data=st.data())
def test_only_the_exact_registered_spelling_is_accepted(data: st.DataObject) -> None:
    axis = data.draw(st.sampled_from(AXES))
    candidate = data.draw(_variants(TODAY[axis]))
    try:
        accepted = require_method(axis, candidate)
    except ValueError:
        accepted = None
    assert (accepted is not None) == (candidate in REGISTERED_METHODS[axis])
    assert accepted in (None, candidate)

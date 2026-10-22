"""Registered method names for retrieval and the diagnostic arm (R3-CONFIG-CLEANUP D7, P6).

A profile names the lexical backend, the dense backend, the fusion algorithm and the diagnostic
provider by registry key (decision 315: no single-value ``Literal`` pins a deployment choice).
Each axis has exactly one registered key today because exactly one implementation exists; a second
implementation is added by writing it and registering its key here, never by editing a profile
field type. An unknown or mis-spelled key is refused with the allowed list.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BeforeValidator

LEXICAL_BACKEND: Final = "knowledge.lexical_backend"
DENSE_BACKEND: Final = "knowledge.dense_backend"
FUSION_ALGORITHM: Final = "knowledge.fusion_algorithm"
DIAGNOSTIC_PROVIDER: Final = "vlm_diagnostic.provider"

# Artifact-bound: each key names the one implementation that exists in this build
# (SQLite FTS5 bm25, exact cosine over stored vectors, the v1 weighted sum, the Gemini
# Developer API diagnostic client).
REGISTERED_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        LEXICAL_BACKEND: frozenset({"sqlite_fts5"}),
        DENSE_BACKEND: frozenset({"exact_cosine"}),
        FUSION_ALGORITHM: frozenset({"weighted_sum_v1"}),
        DIAGNOSTIC_PROVIDER: frozenset({"gemini_developer_api"}),
    }
)


def require_method(axis: str, key: object) -> str:
    """Return ``key`` when it is exactly a registered key of ``axis``, else raise ``ValueError``."""

    allowed = REGISTERED_METHODS.get(axis)
    if allowed is None:
        raise ValueError(f"unknown method axis {axis!r}")
    if type(key) is not str or key not in allowed:
        raise ValueError(f"{axis} {key!r} is not a registered method; allowed: {sorted(allowed)}")
    return key


# Read at validation time, so a registry installed by a labelled test is honoured.
LexicalBackend = Annotated[str, BeforeValidator(partial(require_method, LEXICAL_BACKEND))]
DenseBackend = Annotated[str, BeforeValidator(partial(require_method, DENSE_BACKEND))]
FusionAlgorithm = Annotated[str, BeforeValidator(partial(require_method, FUSION_ALGORITHM))]
DiagnosticProvider = Annotated[str, BeforeValidator(partial(require_method, DIAGNOSTIC_PROVIDER))]

"""Correction references on in the committed laptop and L40S generate-then-correct compositions.

Decision 942 (refon; R-261, R-260). CPU only: composed dictionaries and the real loader; no
provider call and no network. The laptop fragments turn ``correction.references`` on over the 8 GB
correction profile; the L40S flows already compose ``vast-edit.yaml`` (references auto) before
``vast-generate-edit.yaml``. Fail-closed invariants under test: a missing knowledge client, a
missing ``concepts:pool`` scope, a ``ledger`` negation judgement beside a listed authority and a
reserve above the knowledge service's k are each refused by name; every user value is a profile
value (override observable).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.vast_flow_profile import merge_overlay
from tests.support.vlm_backend_profiles import bind_used_roles

ROOT = Path(__file__).resolve().parents[2]
BASE = "configs/evaluation/r3-gen-8gb-correction.example.yaml"
GEN_FLOW = "configs/overlays/demo-8gb-generation-flow.yaml"
C11 = "configs/overlays/c11-haiku-laptop-gen.example.yaml"
REFERENCES = "configs/overlays/demo-8gb-correction-references.yaml"
C11_REFERENCES = "configs/overlays/c11-haiku-laptop-gen-references.example.yaml"
CORRECTION_KEY = ".secrets/knowledge-correction.api-key"


def _yaml(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _composed() -> dict[str, Any]:
    document = _yaml(BASE)
    for name in (GEN_FLOW, C11, REFERENCES, C11_REFERENCES):
        merge_overlay(document, copy.deepcopy(_yaml(name)))
    # Decision 1011: the references judge this composition turns on is bound to one backend.
    return bind_used_roles(document)


def _references(data: dict[str, Any]) -> dict[str, Any]:
    section: dict[str, Any] = data["correction"]["references"]
    return section


def test_the_laptop_composition_loads_with_correction_references_on() -> None:
    settings = RuntimeSettings.model_validate(_composed())
    assert settings.correction is not None and settings.correction.references is not None
    references = settings.correction.references
    assert references.mode == "auto"
    assert references.negation_judgement.mode == "second_reader"
    assert references.frozen_reuse_unproven_negation == "refuse"
    assert references.knowledge is not None
    assert references.knowledge.api_key_file == CORRECTION_KEY
    assert references.knowledge.base_url == "http://127.0.0.1:8092"
    # The base profile's catalogue (the refill source) is kept, not dropped by the fragments.
    assert references.catalogue is not None and references.catalogue.reserve_per_keyword == 1
    assert settings.knowledge is not None
    principal = settings.knowledge.auto_bundle.principals["correction_retrieval"]
    assert "concepts:pool" in principal.scopes


def test_the_committed_base_profile_stays_off_without_the_fragments() -> None:
    base = RuntimeSettings.model_validate(_yaml(BASE))
    assert base.correction is not None and base.correction.references is not None
    assert base.correction.references.mode == "off"


def test_the_fragments_set_only_the_correction_references_and_the_correction_scope() -> None:
    assert set(_yaml(REFERENCES)) == {"correction", "knowledge"}
    assert set(_yaml(REFERENCES)["correction"]) == {"references"}
    assert set(_yaml(C11_REFERENCES)) == {"correction"}
    c11_references = _yaml(C11_REFERENCES)["correction"]["references"]
    # Decision 683: the overlay restates the frozen-reuse policy (same value as the base) so
    # every references declaration names it; the judgement is the only behavioural change.
    assert set(c11_references) == {"negation_judgement", "frozen_reuse_unproven_negation"}
    assert c11_references["frozen_reuse_unproven_negation"] == "refuse"
    # The later C11 window overlays never touch the correction block, so the fragments compose
    # after any of them (those windows load only after the PM registers their manifests).
    for name in ("c11-haiku-laptop-2-gen", "c11-haiku-laptop-3-gen"):
        assert "correction" not in _yaml(f"configs/overlays/{name}.example.yaml")


def test_every_correction_reference_value_is_a_profile_value() -> None:
    data = _composed()
    references = _references(data)
    references["catalogue"]["reserve_per_keyword"] = 0
    references["knowledge"]["base_url"] = "http://127.0.0.1:18092"
    references["knowledge"]["max_blob_bytes"] = 4_194_304
    references["knowledge"]["api_key_file"] = ".secrets/other-correction.api-key"
    settings = RuntimeSettings.model_validate(data)
    assert settings.correction is not None and settings.correction.references is not None
    loaded = settings.correction.references
    assert loaded.catalogue is not None and loaded.catalogue.reserve_per_keyword == 0
    assert loaded.knowledge is not None
    assert loaded.knowledge.base_url == "http://127.0.0.1:18092"
    assert loaded.knowledge.max_blob_bytes == 4_194_304
    assert loaded.knowledge.api_key_file == ".secrets/other-correction.api-key"


def _without_client(data: dict[str, Any]) -> None:
    _references(data)["knowledge"] = None


def _without_pool_scope(data: dict[str, Any]) -> None:
    principals = data["knowledge"]["auto_bundle"]["principals"]
    principals["correction_retrieval"]["scopes"] = ["auto_bundles:create", "auto_bundles:read"]


def _ledger_judgement(data: dict[str, Any]) -> None:
    _references(data)["negation_judgement"] = {"mode": "ledger", "timeout_seconds": None}


def _reserve_over_k(data: dict[str, Any]) -> None:
    _references(data)["catalogue"]["reserve_per_keyword"] = 2


def _no_key_file(data: dict[str, Any]) -> None:
    del _references(data)["knowledge"]["api_key_file"]


def _unknown_mode(data: dict[str, Any]) -> None:
    _references(data)["mode"] = "sometimes"


@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (_without_client, "requires the knowledge client block"),
        (_without_pool_scope, "concept-pool scope"),
        (_ledger_judgement, "authority must be empty"),
        (_reserve_over_k, "exceed the knowledge k"),
        (_no_key_file, "must declare every setting"),
        (_unknown_mode, "mode"),
    ],
)
def test_a_missing_or_invalid_correction_reference_value_is_refused(
    break_it: Any, message: str
) -> None:
    data = _composed()
    break_it(data)
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(data)


def _flow_overlays(document: str) -> list[str]:
    flows = json.loads((ROOT / "configs/vast/flow-profiles.json").read_text(encoding="utf-8"))
    overlays: list[str] = flows["documents"][document]["overlays"]
    return overlays


@pytest.mark.parametrize("document", ["generate-edit-config", "followups-config"])
def test_the_l40s_generate_then_correct_flows_compose_references_on(document: str) -> None:
    overlays = _flow_overlays(document)
    edit = "configs/overlays/vast-edit.yaml"
    after = "configs/overlays/vast-generate-edit.yaml"
    assert overlays.index(edit) < overlays.index(after)
    references = _yaml(edit)["correction"]["references"]
    assert references["mode"] == "auto"
    assert references["frozen_reuse_unproven_negation"] == "refuse"
    assert references["knowledge"]["api_key_file"] == CORRECTION_KEY
    # Nothing composed after the edit overlay switches the references off again.
    for name in overlays[overlays.index(edit) + 1 :]:
        assert "references" not in (_yaml(name).get("correction") or {})

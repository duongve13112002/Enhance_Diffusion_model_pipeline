"""The one model-neutral ``prompt_contract`` (n7gen1, decision 994): override, refusal, aliases.

Every user value of the block has a non-default override test and a refusal test; a new family
needs only registry rows (shown with a labelled test family, never a shipped one).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.prompt_budget as prompt_budget
import image_correction.prompt_contract as contracts
from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.flux_prompt_contract import FLUX_MODEL_FAMILY
from image_correction.prompt_contract import (
    LEGACY_PROMPT_BUDGET_CODE_ALIASES,
    PROMPT_BUDGET_CODES,
    ProjectionSpec,
    PromptContract,
    PromptFamily,
    TokenizerPin,
    refuse_legacy_contract_keys,
    register_prompt_family,
    stored_prompt_budget_code,
    upgrade_legacy_prompt_contract_keys,
    validate_route_prompt_binding,
)
from image_correction.qwen_prompt_contract import QWEN_MODEL_FAMILY

ROOT = Path(__file__).resolve().parents[2]


def _local(name: str) -> dict[str, Any]:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    return settings.editor.local_services[name].model_dump(mode="python")


def _flux_contract() -> dict[str, Any]:
    contract = _local("flux2-klein")["prompt_contract"]
    assert contract["model_family"] == FLUX_MODEL_FAMILY
    return contract


def _qwen_contract() -> dict[str, Any]:
    contract = _local("qwen-image")["prompt_contract"]
    assert contract["model_family"] == QWEN_MODEL_FAMILY
    return contract


@pytest.mark.parametrize("limit", [64, 384, 4096])
def test_the_token_limit_is_an_editable_per_model_profile_value(limit: int) -> None:
    flux = _flux_contract()
    flux["max_prompt_tokens"] = limit
    assert PromptContract.model_validate(flux).max_prompt_tokens == limit
    local = _local("flux2-klein")
    local["prompt_contract"]["max_prompt_tokens"] = limit
    contract = LocalEditorSettings.model_validate(local).prompt_contract
    assert contract.max_prompt_tokens == limit  # type: ignore[union-attr]
    qwen = _qwen_contract()
    qwen["max_prompt_tokens"] = limit
    assert PromptContract.model_validate(qwen).max_prompt_tokens == limit


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, "512", None])
def test_a_missing_or_invalid_token_limit_is_refused(limit: object) -> None:
    contract = _flux_contract()
    contract["max_prompt_tokens"] = limit
    with pytest.raises(ValidationError):
        PromptContract.model_validate(contract)
    del contract["max_prompt_tokens"]
    with pytest.raises(ValidationError):
        PromptContract.model_validate(contract)


def test_a_family_adapter_may_refuse_a_limit_outside_its_range() -> None:
    qwen = _qwen_contract()
    qwen["max_prompt_tokens"] = 63
    with pytest.raises(ValidationError, match="supported range"):
        PromptContract.model_validate(qwen)


@pytest.mark.parametrize("field", ["repository", "revision", "manifest_sha256"])
def test_a_tokenizer_pin_that_differs_from_the_approved_artifact_is_refused(field: str) -> None:
    contract = _flux_contract()
    contract["tokenizer"][field] = "somewhere-else"
    with pytest.raises(ValidationError, match="approved artifact"):
        PromptContract.model_validate(contract)


def test_a_tokenizer_file_digest_change_or_omission_is_refused() -> None:
    contract = _flux_contract()
    name = sorted(contract["tokenizer"]["files"])[0]
    changed = copy.deepcopy(contract)
    changed["tokenizer"]["files"][name] = "0" * 64
    with pytest.raises(ValidationError, match="approved artifact"):
        PromptContract.model_validate(changed)
    missing = copy.deepcopy(contract)
    del missing["tokenizer"]["files"][name]
    with pytest.raises(ValidationError, match="approved artifact"):
        PromptContract.model_validate(missing)


def test_an_unknown_template_revision_or_family_is_refused() -> None:
    contract = _flux_contract()
    contract["template_revision"] = "unreviewed-template"
    with pytest.raises(ValidationError, match="approved artifact"):
        PromptContract.model_validate(contract)
    contract = _flux_contract()
    contract["model_family"] = "no-such-family"
    with pytest.raises(ValidationError, match="not registered"):
        PromptContract.model_validate(contract)
    contract = _flux_contract()
    contract["surprise"] = 1
    with pytest.raises(ValidationError):
        PromptContract.model_validate(contract)


def test_condition_sizing_is_an_override_for_qwen_and_refused_for_flux() -> None:
    qwen = _qwen_contract()
    qwen["condition_resolution"] = 512
    qwen["condition_size_policy"] = "runtime_default"
    assert PromptContract.model_validate(qwen).condition_resolution == 512
    qwen["condition_resolution"] = 100
    with pytest.raises(ValidationError, match="condition resolution"):
        PromptContract.model_validate(qwen)
    flux = _flux_contract()
    flux["condition_resolution"] = 1024
    with pytest.raises(ValidationError, match="no condition sizing"):
        PromptContract.model_validate(flux)


def test_a_listener_without_its_contract_or_with_another_family_contract_is_refused() -> None:
    local = _local("flux2-klein")
    local["prompt_contract"] = None
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(local)
    local = _local("flux2-klein")
    local["prompt_contract"] = _qwen_contract()
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(local)


def test_a_projection_of_another_family_is_refused_on_a_listener() -> None:
    local = _local("flux2-klein")
    local["prompt_projections"] = ("qwen_image_indexed_v1",)
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(local)
    local["prompt_projections"] = ("no_such_projection",)
    with pytest.raises(ValidationError):
        LocalEditorSettings.model_validate(local)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("flux_prompt_contract", "prompt_contract"),
        ("qwen_prompt_contract", "prompt_contract"),
        ("flux_prompt_projections", "prompt_projections"),
    ],
)
def test_a_profile_with_a_retired_key_is_refused_naming_the_new_key(old: str, new: str) -> None:
    with pytest.raises(ValueError, match=f"{old}.*{new}"):
        refuse_legacy_contract_keys({old: None}, label="listener")
    local = _local("flux2-klein")
    local[old] = None
    with pytest.raises(ValidationError, match=new):
        LocalEditorSettings.model_validate(local)


def test_the_stored_code_alias_table_reads_retired_spellings_only_on_the_read_side() -> None:
    for retired, current in LEGACY_PROMPT_BUDGET_CODE_ALIASES.items():
        assert retired not in PROMPT_BUDGET_CODES
        assert stored_prompt_budget_code(retired) == current
    for code in PROMPT_BUDGET_CODES:
        assert stored_prompt_budget_code(code) == code
    assert stored_prompt_budget_code("qwen_prompt_characters_exceeded") is None
    assert stored_prompt_budget_code(None) is None
    assert stored_prompt_budget_code(["prompt_budget_unsupported"]) is None
    assert stored_prompt_budget_code("PROMPT_BUDGET_UNSUPPORTED") is None


def test_a_stored_record_with_retired_keys_is_read_as_the_generic_ones() -> None:
    contract = _flux_contract()
    pin = contract["tokenizer"]
    legacy = {
        "max_tokens": contract["max_prompt_tokens"],
        "repository": pin["repository"],
        "revision": pin["revision"],
        "manifest_sha256": pin["manifest_sha256"],
        "files": pin["files"],
        "chat_template_revision": contract["template_revision"],
    }
    stored = {
        "flux_prompt_contract": legacy,
        "qwen_prompt_contract": None,
        "flux_prompt_projections": ["flux_correction_compact_v1"],
        "other": 1,
    }
    upgraded = upgrade_legacy_prompt_contract_keys(stored)
    assert isinstance(upgraded, dict)
    assert set(upgraded) == {"prompt_contract", "prompt_projections", "other"}
    assert PromptContract.model_validate(upgraded["prompt_contract"]).model_dump() == contract
    assert upgraded["prompt_projections"] == ["flux_correction_compact_v1"]
    # The input record is never rewritten, and a record without retired keys is returned as is.
    assert "flux_prompt_contract" in stored
    plain = {"prompt_contract": contract}
    assert upgrade_legacy_prompt_contract_keys(plain) is plain
    assert upgrade_legacy_prompt_contract_keys("not a mapping") == "not a mapping"
    with pytest.raises(ValueError, match="both the legacy and the generic"):
        upgrade_legacy_prompt_contract_keys({"flux_prompt_contract": legacy, **plain})


def test_a_new_tokenizer_family_needs_registry_rows_only(monkeypatch: pytest.MonkeyPatch) -> None:
    contracts._ensure_loaded()
    monkeypatch.setattr(contracts, "_FAMILIES", dict(contracts._FAMILIES))
    monkeypatch.setattr(contracts, "_PROJECTIONS", dict(contracts._PROJECTIONS))
    monkeypatch.setattr(prompt_budget, "_ADAPTERS", dict(prompt_budget._ADAPTERS))
    pin = TokenizerPin(
        repository="example/test-only-model",
        revision="r1",
        manifest_sha256="a" * 64,
        files={"tokenizer.json": "b" * 64},
    )
    register_prompt_family(
        PromptFamily(
            model_family="test-only-family",
            listener_backends=frozenset({"test_only_backend"}),
            model_variants=frozenset({"test-only-variant"}),
            tokenizer=pin,
            template_revisions=frozenset({"test-template-v1"}),
            check_contract=lambda contract: None,
            legacy_contract_key="test_only_prompt_contract",
            upgrade_legacy_contract=lambda value: dict(value),
        ),
        (ProjectionSpec("test_only_projection", "test-only-family", "optional"),),
    )
    contract = PromptContract(
        model_family="test-only-family",
        max_prompt_tokens=77,
        tokenizer=pin,
        template_revision="test-template-v1",
    )
    assert contracts.family_for_backend("test_only_backend") is contracts.prompt_family(
        "test-only-family"
    )
    assert contracts.projection_spec("test_only_projection").model_family == "test-only-family"
    # The generic route rule applies without a family-specific branch.
    family = validate_route_prompt_binding(
        model_variant="test-only-variant",
        model="m",
        provider_id="p",
        runtime_id="r",
        runtime_revision="1",
        source_size_multiple=8,
        max_reference_images=0,
        prompt_contract=contract,
        prompt_projection="test_only_projection",
        reference_tag_style=None,
    )
    assert family is not None and family.model_family == "test-only-family"
    # A counter is chosen by ``model_family`` through the registry.
    adapter = prompt_budget.CounterAdapter(
        model_family="test-only-family",
        target_label="test_only",
        load=lambda *args, **kwargs: None,  # type: ignore[arg-type,return-value]
    )
    prompt_budget.register_counter_adapter(adapter)
    assert prompt_budget.counter_adapter("test-only-family") is adapter
    with pytest.raises(ValueError, match="no prompt counter is registered"):
        prompt_budget.counter_adapter("unregistered-family")
    # An unregistered family stays refused, and the monkeypatched rows leave no trace.
    with pytest.raises(ValueError, match="not registered"):
        contracts.prompt_family("unregistered-family")


def test_the_registry_rows_do_not_leak_between_tests() -> None:
    assert "test-only-family" not in {
        f.model_family for f in contracts.registered_prompt_families()
    }
    assert "test_only_projection" not in contracts.registered_projection_ids()

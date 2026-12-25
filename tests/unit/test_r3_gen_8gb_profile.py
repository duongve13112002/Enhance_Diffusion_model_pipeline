"""R3-READY-8GB: the tracked 8 GB generator-only profile loads through the real loader.

The example keeps generation disabled (committed profiles stay off). The ignored local copy
differs by exactly three switches, which are applied here to the parsed example: the listener
generation mode, the registry switch and the registry client mode. No service, model or
transport is started.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.image_generation import GenerationError
from tests.support.vlm_backend_profiles import bind_used_roles

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/evaluation/r3-gen-8gb.example.yaml"
SEED = 182
PRODUCT_N = 2
SIZE = "1024x1024"
# FLUX listener WeeLLM host RAM budget for the 8 GB run (decision 239); dev keeps 16 GiB.
RAM_BUDGET_BYTES = 8 << 30
# Unset-evidence digest convention: an all-zero value fails closed until the report is bound.
UNSET_DIGEST = "0" * 64


def raw_example() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))
    return raw


def listener(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["editor"]["local_services"]["flux2-klein"]
    return block


def client(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    return block


def switch_on(raw: dict[str, Any]) -> dict[str, Any]:
    """The three documented local switches; everything else stays as committed."""

    listener(raw)["images_generations"]["mode"] = "qualification"
    raw["generation_pipeline"]["enabled"] = True
    client(raw)["request"]["mode"] = "qualification"
    # Decision 1011: an enabled generation pipeline uses the generation_verifier role, which the
    # committed (disabled) profile leaves unbound.
    return bind_used_roles(raw)


def test_example_loads_with_generation_disabled_and_the_explicit_run_values() -> None:
    resolved = load_runtime_settings(EXAMPLE, ROOT)
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled is False
    assert pipeline.default_generator == "flux2-klein"
    with pytest.raises(GenerationError, match="generator_disabled"):
        pipeline.select_generator()
    raw = raw_example()
    for policy in (listener(raw)["images_generations"], client(raw)["request"]):
        assert policy["mode"] == "disabled"
        assert (policy["size"], policy["seed"], policy["n"]) == (SIZE, SEED, PRODUCT_N)
    assert client(raw)["base_url"] == listener(raw)["base_url"] == "http://127.0.0.1:8101/v1"
    flux = resolved.settings.editor.local_services["flux2-klein"]
    assert flux.resources is not None
    assert flux.resources.ram_budget_bytes == RAM_BUDGET_BYTES
    # Stale R2 evidence is replaced by unset digests, never carried over.
    service = listener(raw)["service"]
    assert service["capability_evidence_sha256"] == UNSET_DIGEST
    assert service["concurrency_evidence_sha256"] == UNSET_DIGEST
    assert service["capability_evidence_path"].startswith("./runs/r3-ready-8gb/")
    assert service["concurrency_evidence_path"].startswith("./runs/r3-ready-8gb/")


def test_local_switches_enable_the_flux_generator_with_the_run_values() -> None:
    raw = switch_on(raw_example())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled
    generator_id, generator = pipeline.select_generator()
    assert generator_id == "flux2-klein"
    assert generator.client is not None
    request = generator.client.request
    assert (request.mode, request.size, request.seed, request.n) == (
        "qualification",
        SIZE,
        SEED,
        PRODUCT_N,
    )
    # The Qwen generator stays selectable by name but disabled: no reroute.
    with pytest.raises(GenerationError, match="generator_disabled"):
        pipeline.select_generator("qwen-image-2.1")


def test_run_values_follow_the_profile_not_the_source() -> None:
    raw = switch_on(raw_example())
    for policy in (listener(raw)["images_generations"], client(raw)["request"]):
        policy.update(seed=7, n=1, size="512x512")
    listener(raw)["resources"]["ram_budget_bytes"] = 12 << 30
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    resources = resolved.settings.editor.local_services["flux2-klein"].resources
    assert resources is not None and resources.ram_budget_bytes == 12 << 30
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None
    client_settings = pipeline.select_generator()[1].client
    assert client_settings is not None
    request = client_settings.request
    assert (request.seed, request.n, request.size) == (7, 1, "512x512")


def test_ram_budget_below_the_weellm_floor_is_refused() -> None:
    raw = raw_example()
    # cd343b60 removed the 4 GiB floor (decision 315): the budget is a profile value, refused only
    # when it is not a positive integer.
    listener(raw)["resources"]["ram_budget_bytes"] = 0
    with pytest.raises(ValidationError, match="ram_budget_bytes"):
        RuntimeSettings.model_validate(raw)
    # The pre-B3 GB key is refused by name, never silently ignored.
    raw = raw_example()
    listener(raw)["weellm_ram_budget_gb"] = 8.0
    with pytest.raises(ValidationError, match="weellm_ram_budget_gb"):
        RuntimeSettings.model_validate(raw)


def test_inconsistent_switches_are_refused() -> None:
    # Registry enabled while its default generator is still disabled.
    raw = raw_example()
    raw["generation_pipeline"]["enabled"] = True
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)
    # A listener policy that differs from the client policy (here: the seed).
    raw = switch_on(raw_example())
    client(raw)["request"]["seed"] = SEED + 1
    with pytest.raises(ValueError):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)


def test_example_differs_from_dev_only_in_the_documented_fields() -> None:
    dev = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    example = raw_example()
    expected = copy.deepcopy(dev)
    expected["profile"] = example["profile"]
    expected["vlm_diagnostic"] = None  # every non-dev profile keeps it null
    for policy in (
        listener(expected)["images_generations"],
        client(expected)["request"],
    ):
        policy.update(seed=SEED, n=PRODUCT_N)
    listener(expected)["resources"]["ram_budget_bytes"] = RAM_BUDGET_BYTES
    service = listener(expected)["service"]
    for key in (
        "capability_evidence_path",
        "capability_evidence_sha256",
        "concurrency_evidence_path",
        "concurrency_evidence_sha256",
    ):
        service[key] = listener(example)["service"][key]
    # Decisions 293-296: the 8 GB profile runs the Claude planner escalation by default.
    expected["policy"]["allow_cloud"] = True
    expected["generation_pipeline"]["admission"]["default_allow_cloud"] = True
    # Decision 499(2): dev permits a labelled partial result; the pre-registered 8 GB
    # experiment profile keeps its frozen conditions (no partial result).
    expected["policy"]["allow_partial_result"] = False
    expected["generation_pipeline"]["correction"]["permissions"]["partial_result"] = False
    # Decision 1011: the planner escalation is retired; both profiles bind the planner to the one
    # local backend and keep Claude off, so no Claude switch differs from dev.
    # Decision 540: dev and this profile both carry max_output_tokens 16384 (no override needed).
    assert expected["claude"]["max_output_tokens"] == 16384
    escalation = expected["claude"]["escalation"]
    # Decision 297c: the 8 GB host holds the month's USD 100 Haiku credit; dev keeps none.
    escalation["budget"]["usd"]["monthly_credit_usd"] = {"2026-10": 100.0, "2026-11": 100.0}
    # Decisions 280, 299c: the 8 GB host runs FLUX.2 only, so its editor-placed map names
    # only the FLUX.2 global route; dev also maps the Qwen routes it lists.
    # R3-CONCEPT-RETRIEVAL: dev routes the concept-card stage to the local Qwen planner; the
    # 8 GB generation profile runs no card job (cards use their own runtime profile).
    del expected["vlm"]["roles"]["concept_cards"]
    automatic_add = expected["correction"]["review"]["automatic_add"]
    automatic_add["placement_mode_by_route"] = {"flux2-klein-global-images-edit": "editor_placed"}
    # R-256: dev and the 8 GB profiles carry the same count_verification block (R-073
    # thresholds of decisions 308b, 309; set not registered; qualify_only).
    # Decisions 351, 356: the 8 GB experiment index folds Vietnamese diacritics and grants the
    # requirement-experiment rights class its uses; dev keeps the legacy form and no classes.
    # Fix round 1 (PM choice): semantic_text_v3, the only projection indexing descriptions.
    expected["knowledge"]["index"].update(
        text_projection="semantic_text_v3",
        lexical_form="exact_folded_unicode_v2",
        lexical_column_weights={"exact": 2.0, "folded": 1.0},
        rights_class_uses={
            "rnd_noncommercial": ["text_index", "editor_reference", "local_vlm", "cloud_vlm"]
        },
    )
    # R-261/R-267: dormant catalogue profiles, ready for the qualified laptop run.
    expected["generation_pipeline"]["retrieval"]["catalogue_required"] = True
    selection = example["generation_pipeline"]["retrieval"]["concept_selection"]
    assert (selection["provider_id"], selection["model_id"], selection["vlm_stage"]) == (
        "local",
        "qwen35-2b",
        "planner",
    )
    expected["generation_pipeline"]["retrieval"]["concept_selection"] = selection
    # retfix: the correction catalogue searches 8 keywords (two pool rounds), so its selection is
    # the shared block with a longer stage deadline than the generation stage's 1200 s.
    expected["correction"]["references"].update(
        per_keyword_max_references=1,
        catalogue={"selection": {**selection, "stage_seconds": 1300}, "reserve_per_keyword": 1},
    )
    # Decision 1075: the catalogue wait is part of the stage and so of the job deadline; the
    # auto-bundle lifetimes follow that deadline.
    waited = selection["catalogue_wait_seconds"]
    assert waited == 900.0
    expected["generation_pipeline"]["deadlines"]["job_seconds"] += waited
    for key in ("max_age_seconds", "min_rights_validity_seconds"):
        expected["knowledge"]["auto_bundle"][key] += waited
    assert example == expected

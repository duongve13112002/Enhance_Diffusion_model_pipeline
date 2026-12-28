"""T-VLM-GAPS-1A part B (decision 555): prompt enhancement on Gemini, pre-mortem layer B.

Fail-closed allowlist invariant under test: a Gemini prompt enhancement exists only when
``vlm.enhancement.provider_id`` is exactly ``gemini``, the ``prompt_enhancement`` stage is listed in
the same window, the cloud policy is on, no Claude role would author the same rewrite, the model is
actually used and the limits hold one rewrite and one ledger extraction. At run time every call is
admitted for the job mode ``generate`` and the ORIGINAL prompt's digest in the calling task; every
failure is a closed ``gemini_*`` reason and the plain prompt, never the local model, never Claude,
never a second provider. CPU only: the SDK client is a labelled double, the ledger is a real file
below the project-local temp root and the key is an owned dummy (no network, no paid call).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import (
    GEMINI_ENHANCEMENT_STAGE,
    GEMINI_VLM_RUNTIME_REVISION,
)
from image_correction.paths import ProjectPaths
from image_correction.prompt_enhancement import (
    GEMINI_ENHANCEMENT_CALL_PREFIX,
    GeminiEnhancementClient,
    GeminiEnhancementRefusedError,
    GeminiEnhancerRoute,
    PromptEnhancer,
)
from image_correction.prompts import PromptFormat
from image_correction.requirement_ledger import ExtractionMethod
from image_correction.secrets import SecretLoader
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_selection import PromptEnhancementSettings, identity_digest
from tests.support.generation_media import fixture_media_authority
from tests.support.model_text import clear_reader, reading_job
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.test_gemini_edit_profiles import edit_raw, load, refused, with_path
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    response,
    write_key,
)
from tests.unit.test_generation_enhancement import attachment, generation_settings
from tests.unit.test_generation_pipeline_runtime import (
    context,
    references_and_images,
    stages,
    tags_plan,
)
from tests.unit.test_prompt_enhancement_modes import (
    DRIFT_CASES,
    EQUIVALENT,
    FOX_ITEMS,
    GENERATOR_LIMIT,
    LIMITS,
    ORIGINAL,
    GeneratorTokenizerDouble,
    Harness,
    enhancement_settings,
    reply,
    rewrite,
    tags_ledger,
    trusted_ledger,
)

pytestmark = pytest.mark.usefixtures("no_network")

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_SHA = hashlib.sha256(ORIGINAL.encode()).hexdigest()


# --- the profile (B1, B2, B9, B10, B12) ---------------------------------------------------------


def enh_raw(bound: bool = True, **updates: Any) -> dict[str, Any]:
    """The edit-overlay profile with the ``prompt_enhancement`` stage granted and used."""

    raw = edit_raw()
    window = raw["gemini_vlm"]
    window["stages"] = [*window["stages"], GEMINI_ENHANCEMENT_STAGE]
    window["stage_limits"] = {**window["stage_limits"], GEMINI_ENHANCEMENT_STAGE: 50}
    window["max_calls_per_job"] = 8
    raw["vlm"]["enhancement"]["provider_id"] = "gemini"
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    raw["generation_pipeline"]["enhancement"]["mode"] = "vlm"
    raw["generation_pipeline"]["enhancement"]["max_reference_images"] = 0
    for path, value in updates.items():
        node = raw
        *parents, leaf = path.split("__")
        for part in parents:
            node = node[part]
        node[leaf] = value
    # Decision 1011: the enhancer is one bound role (here the Gemini backend).
    return bind_used_roles(raw) if bound else raw


def test_a_gemini_enhancer_loads_from_the_profile() -> None:
    settings = load(enh_raw())
    assert settings.vlm is not None
    assert settings.vlm.enhancement.provider_id == "gemini"
    assert settings.gemini_vlm is not None
    assert GEMINI_ENHANCEMENT_STAGE in settings.gemini_vlm.stages


def test_the_role_level_mode_alone_may_use_the_gemini_enhancer() -> None:
    # The pipeline mode may be off while the role-level mode (the image-generation client's
    # enhancer) calls the model: either one using the model is enough.
    raw = enh_raw(generation_pipeline__enhancement__mode="off")
    assert load(raw).vlm is not None


SPELLINGS: tuple[object, ...] = (
    "claude",
    "Gemini",
    "GEMINI",
    "gemini ",
    " gemini",
    "gemini\n",
    "claude-api",
    "qwen",
    "vlm-role",
    "qwen-requirement-planner",
    "gemini_flash_lite",
    "openai",
    "",
    None,
    1,
    True,
    ["gemini"],
)


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_enhancement_provider_id_refusals(spelling: object) -> None:
    raw = enh_raw()
    raw["vlm"]["enhancement"]["provider_id"] = spelling
    # Decision 755: the claude route's rewrite bound is a named-grant key, so the local bound is
    # withdrawn there and the provider rule is the one that answers.
    if spelling == "claude":
        raw["vlm"]["enhancement"].pop("rewrite_max_output_tokens", None)
    with pytest.raises(ValidationError, match=r"provider_id|vlm_provider"):
        load(raw)


def test_a_retired_spelling_is_named_and_a_claude_primary_is_named() -> None:
    raw = enh_raw()
    raw["vlm"]["enhancement"]["provider_id"] = "claude-api"
    refused(raw, "vlm_provider_legacy_id")
    raw["vlm"]["enhancement"]["provider_id"] = "claude"
    raw["vlm"]["enhancement"].pop("rewrite_max_output_tokens", None)
    # Decision 755: a claude primary rewrite exists only under the named primary grant (the
    # Gemini stage of this fixture is withdrawn so the claude rule is the one that answers).
    window = raw["gemini_vlm"]
    window["stages"] = [stage for stage in window["stages"] if stage != GEMINI_ENHANCEMENT_STAGE]
    del window["stage_limits"][GEMINI_ENHANCEMENT_STAGE]
    refused(raw, "vlm.enhancement.provider_id claude requires policy.allow_cloud")


def test_a_missing_provider_id_is_refused() -> None:
    raw = enh_raw(bound=False)
    del raw["vlm"]["enhancement"]["provider_id"]
    refused(raw, "VLM selection must declare every setting explicitly")


def test_pinned_window_alias_not_extended_to_new_keys() -> None:
    # The byte-frozen 412/429/439/451 overlays resolve ``claude-api`` on two verifier fields only;
    # a pinned window never makes the retired spelling valid here.
    raw = enh_raw()
    raw["claude"]["escalation"]["primary_vlm_arm"]["authorizing_decision"] = "412"
    raw["vlm"]["enhancement"]["provider_id"] = "claude-api"
    with pytest.raises(ValidationError, match="vlm_provider_legacy_id"):
        load(raw)


def test_the_stage_is_listed_exactly_when_the_provider_is_gemini() -> None:
    local = enh_raw()
    local["vlm"]["enhancement"]["provider_id"] = "local"
    refused(local, "lists prompt_enhancement exactly when vlm.enhancement.provider_id is gemini")
    unlisted = enh_raw()
    unlisted["gemini_vlm"]["stages"] = [
        stage for stage in unlisted["gemini_vlm"]["stages"] if stage != GEMINI_ENHANCEMENT_STAGE
    ]
    del unlisted["gemini_vlm"]["stage_limits"][GEMINI_ENHANCEMENT_STAGE]
    refused(unlisted, "lists prompt_enhancement exactly when vlm.enhancement.provider_id is gemini")


@pytest.mark.parametrize(
    ("path", "value", "text"),
    [
        # The overlay's Gemini verifier is refused first in these two rows (also a refusal).
        ("gemini_vlm__enabled", False, "enabled gemini_vlm"),
        ("policy__allow_cloud", False, "policy.allow_cloud"),
    ],
)
def test_the_gemini_enhancer_refuses_each_inconsistent_choice(
    path: str, value: Any, text: str
) -> None:
    refused(enh_raw(**{path: value}), text)


def test_decision_755_lets_the_gemini_rewrite_carry_references_the_window_holds() -> None:
    # C7 replaced the text-only refusal: this fixture's window sends images with room for 2.
    settings = load(enh_raw(generation_pipeline__enhancement__max_reference_images=2))
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.enhancement.max_reference_images == 2


def test_a_mode_that_never_calls_the_model_is_refused_beside_a_granted_stage() -> None:
    raw = enh_raw(generation_pipeline__enhancement__mode="off")
    raw["vlm"]["enhancement"]["mode"] = "off"
    refused(raw, "needs an enhancement mode that calls the model")


def test_a_caller_prompt_check_counts_as_using_the_model() -> None:
    raw = enh_raw(generation_pipeline__enhancement__mode="caller_supplied")
    raw["generation_pipeline"]["enhancement"]["verify_caller_supplied"] = True
    raw["vlm"]["enhancement"]["mode"] = "off"
    assert load(raw).vlm is not None


def test_gemini_enhancement_refuses_the_retired_claude_keys() -> None:
    raw = enh_raw()
    raw["claude"]["escalation"]["roles"]["prompt_enhancement"] = {"enabled": True}
    refused(raw, "vlm_backend_fallback_refused")
    recheck = enh_raw()
    recheck["generation_pipeline"]["enhancement"]["claude_ledger_recheck"] = True
    with pytest.raises(ValidationError, match="claude_ledger_recheck"):
        load(recheck)


@pytest.mark.parametrize(
    ("changes", "accepted"),
    [
        ({"gemini_vlm__stage_limits": {"prompt_enhancement": 1}}, False),
        ({"gemini_vlm__stage_limits": {"prompt_enhancement": 2}}, True),
        # An unlimited stage beside the finite per-day cap is refused by the block itself.
        ({"gemini_vlm__stage_limits": {"prompt_enhancement": None}}, False),
        ({"gemini_vlm__stage_limits": {"prompt_enhancement": 0}}, False),
        ({"gemini_vlm__max_calls_per_job": 1}, False),
    ],
)
def test_enhancement_stage_cap_and_zero(changes: dict[str, Any], accepted: bool) -> None:
    raw = enh_raw()
    limits = changes.get("gemini_vlm__stage_limits")
    if limits is not None:
        raw["gemini_vlm"]["stage_limits"] = {**raw["gemini_vlm"]["stage_limits"], **limits}
    if "gemini_vlm__max_calls_per_job" in changes:
        raw["gemini_vlm"]["max_calls_per_job"] = changes["gemini_vlm__max_calls_per_job"]
    if accepted:
        assert load(raw).gemini_vlm is not None
    else:
        with pytest.raises(ValidationError):
            load(raw)


def test_the_window_must_hold_one_enhancement() -> None:
    raw = with_path(enh_raw(), "gemini_vlm.window.max_window_calls", 1)
    with pytest.raises(ValidationError):
        load(raw)


def test_enhancement_confers_no_attestation() -> None:
    # The enhancer is not an attester: listing or not listing gemini in the attesting providers
    # changes nothing about its configuration.
    # The overlay's verifier is Gemini, so the list must keep gemini; the enhancer adds no entry.
    for providers in (["gemini"], ["local", "gemini"], ["gemini", "claude"]):
        raw = enh_raw()
        raw["verification"]["attesting_providers"] = providers
        assert load(raw).vlm is not None


@pytest.fixture(scope="module")
def committed_enhancement_blocks() -> list[tuple[Path, dict[str, Any]]]:
    blocks = []
    for path in tracked_configs(ROOT):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = ((document or {}).get("vlm") or {}).get("enhancement")
        if block is not None:
            blocks.append((path, block))
    return blocks


def test_every_committed_enhancement_block_names_its_provider(
    committed_enhancement_blocks: list[tuple[Path, dict[str, Any]]],
) -> None:
    seen = 0
    for path, block in committed_enhancement_blocks:
        if "provider_id" not in block and (
            "mode" not in block or is_partial_overlay(path.as_posix())
        ):
            continue  # An overlay can inherit the base provider.
        assert "provider_id" in block, path.name
        PromptEnhancementSettings.require_a_current_primary_provider(block["provider_id"])
        if not is_partial_overlay(path.as_posix()):
            # Complete committed profiles enhance locally or through Gemini.
            assert block["provider_id"] in {"local", "gemini"}, path.name
        seen += 1
    assert seen >= 20
    dev = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del dev["vlm"]["enhancement"]["provider_id"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(dev)


def test_every_committed_enhancement_block_names_its_gemini_call_limit(
    committed_enhancement_blocks: list[tuple[Path, dict[str, Any]]],
) -> None:
    # Decision 457 requires the field on complete profiles. The schema applies it to Gemini.
    seen = 0
    for path, block in committed_enhancement_blocks:
        if "mode" not in block or is_partial_overlay(path.as_posix()):
            continue  # The composed profile validates inherited and overridden values.
        seen += 1
        assert "gemini_max_calls_per_job" in block, path.name
        # No committed complete profile enhances through Gemini: the limit stays an explicit null.
        assert block["gemini_max_calls_per_job"] is None, path.name
        PromptEnhancementSettings.model_validate(block)
    assert seen >= 20
    dev = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del dev["vlm"]["enhancement"]["gemini_max_calls_per_job"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(dev)


@pytest.mark.parametrize(
    ("limit", "accepted"),
    [(None, True), (2, True), (5, True), (1, False), (0, False), (-1, False), (True, False)],
)
def test_the_gemini_enhancement_limit_must_hold_the_rewrite_and_verification(
    limit: Any, accepted: bool
) -> None:
    if accepted:
        built = enhancement_settings(provider_id="gemini", gemini_max_calls_per_job=limit)
        assert built.gemini_max_calls_per_job == limit
    else:
        with pytest.raises(ValidationError):
            enhancement_settings(provider_id="gemini", gemini_max_calls_per_job=limit)


def test_a_local_enhancer_does_not_read_the_gemini_limit() -> None:
    # Capability: a local profile may carry any valid limit; it is read only for gemini.
    assert enhancement_settings(provider_id="local", gemini_max_calls_per_job=1)


def test_the_committed_dev_profile_loads_with_a_local_enhancer() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert resolved.settings.vlm is not None
    assert resolved.settings.vlm.enhancement.provider_id == "local"


# --- the enhancer against a real ledger and a labelled SDK double (B3-B8, B10, B11) ------------


class Rig:
    def __init__(
        self,
        root: Path,
        *,
        jobs: list[str],
        stage_limit: int | None,
        per_job: int,
        image_settings: dict[str, Any] | None = None,
    ):
        raw = fx.with_changes(
            {
                "stages": [GEMINI_ENHANCEMENT_STAGE],
                "stage_limits": {GEMINI_ENHANCEMENT_STAGE: stage_limit},
                "max_calls_per_job": per_job,
                "send_images": image_settings is not None,
                "images": image_settings,
            }
        )
        settings, data = fx.bound(raw, [("generate", digest) for digest in jobs])
        manifest = parse_gemini_job_manifest(data, settings)
        root.mkdir(parents=True, exist_ok=True)
        write_key(root, DUMMY_KEY + "\n")
        self.paths = ProjectPaths(root)
        self.root = root
        self.settings = settings
        self.manifest = manifest
        self.ledger = GeminiVlmCallLedger(self.paths, settings, manifest, clock=fx.Clock())
        self.clients: list[FakeClient] = []

    def rows(self) -> list[tuple[str, str, str]]:
        with closing(sqlite3.connect(self.root / fx.LEDGER_PATH)) as connection:
            return list(
                connection.execute(
                    "SELECT job_id, job_mode, stage FROM gemini_vlm_reservations ORDER BY rowid"
                ).fetchall()
            )

    def calls(self) -> list[dict[str, Any]]:
        return [call for client in self.clients for call in client.models.calls]


def make_rig(root: Path, *, jobs: list[str] | None = None, stage_limit: int | None = 20) -> Rig:
    return Rig(
        root, jobs=[ORIGINAL_SHA] if jobs is None else jobs, stage_limit=stage_limit, per_job=4
    )


def enhancer_for(
    rig: Rig,
    behaviours: list[Any],
    *,
    allow_cloud: bool = True,
    attesting_providers: tuple[str, ...] = (),
    **settings: Any,
) -> PromptEnhancer:
    queue = list(behaviours)

    def factory(**_kwargs: Any) -> FakeClient:
        behaviour = queue.pop(0) if len(queue) > 1 else queue[0]
        client = FakeClient(behaviour)
        rig.clients.append(client)
        return client

    provider = GeminiVlmProvider(
        settings=rig.settings,
        manifest=rig.manifest,
        ledger=rig.ledger,
        secret_loader=SecretLoader(rig.paths),
        stage=GEMINI_ENHANCEMENT_STAGE,
        call_prefix=GEMINI_ENHANCEMENT_CALL_PREFIX,
        model_id=rig.settings.model,
        client_factory=factory,
    )
    return PromptEnhancer(
        enhancement_settings(provider_id="gemini", **settings),
        client_context=None,
        call_identity={
            "descriptor": {
                "provider_id": "gemini",
                "model_id": rig.settings.model,
                "runtime_revision": GEMINI_VLM_RUNTIME_REVISION,
            }
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        # Test-only check bound (a profile's verification.max_prompt_bytes; decision 755, C7).
        gemini=GeminiEnhancerRoute(provider, allow_cloud, 65536),
        model_text_reader=clear_reader(),
        attesting_providers=attesting_providers,
    )


async def run(
    enhancer: PromptEnhancer,
    original: str = ORIGINAL,
    *,
    ledger: Any = "default",
    job_id: str = "job-g",
    original_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
    allow_cloud: bool = True,
    supplied: str | None = None,
    bound_allow_cloud: bool | None = None,
) -> Any:
    with reading_job(
        original, allow_cloud=allow_cloud if bound_allow_cloud is None else bound_allow_cloud
    ):
        return await enhancer.enhance(
            original,
            supplied=supplied,
            original_format=original_format,
            ledger=trusted_ledger(original) if ledger == "default" else ledger,
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            escalation_job_id=job_id,
            allow_cloud=allow_cloud,
        )


@pytest.mark.asyncio
async def test_gemini_same_intent_uses_its_existing_stage_ledger(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, stage_limit=2)
    _, template = VlmPromptRenderer(ROOT).rewrite_same_intent_system()
    binding = identity_digest(
        {
            "original_prompt": ORIGINAL,
            "rewritten_prompt": EQUIVALENT,
            "template_sha256": template.sha256,
        }
    )
    verdict = response(
        json.dumps({"request_sha256": binding, "verdict": "same", "reason": "same fox scene"})
    )
    enhancer = enhancer_for(
        rig,
        [response(rewrite(EQUIVALENT)), verdict],
        attesting_providers=("gemini",),
        same_intent={
            "enabled": True,
            "max_calls_per_job": 1,
            "timeout_seconds": 4.5,
            "max_output_tokens": 180,
            "max_reason_characters": 60,
            "max_rejected_candidate_characters": 300,
        },
    )
    result = await run(enhancer)
    assert result.enhanced_prompt == EQUIVALENT
    assert result.lineage["reason"] == "same_intent_verified"
    assert rig.rows() == [("job-g", "generate", GEMINI_ENHANCEMENT_STAGE)] * 2
    assert result.lineage["same_intent"]["provider_id"] == "gemini"


@pytest.mark.asyncio
@pytest.mark.parametrize("profile_grant,request_grant", [(True, False), (False, True)])
async def test_gemini_rewrite_requires_both_job_and_profile_grants_before_reservation(
    project_tmp: Path, profile_grant: bool, request_grant: bool
) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT))], allow_cloud=profile_grant)
    result = await run(enhancer, allow_cloud=request_grant)
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "gemini_cloud_not_allowed"
    assert rig.rows() == [] and rig.calls() == []
    assert "gemini_call_ids" not in result.lineage


@pytest.mark.asyncio
async def test_gemini_rewrite_cannot_override_the_bound_jobs_refusal(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT))])
    result = await run(enhancer, allow_cloud=True, bound_allow_cloud=False)
    assert result.lineage["reason"] == "gemini_cloud_not_allowed"
    assert result.enhanced_prompt is None and rig.rows() == [] and rig.calls() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("verify,job_grant", [(False, False), (True, False), (True, True)])
async def test_gemini_caller_prompt_respects_the_actual_check_permission(
    project_tmp: Path, verify: bool, job_grant: bool
) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(
        rig,
        [response(reply(FOX_ITEMS))],
        mode="caller_supplied",
        verify_caller_supplied=verify,
    )
    result = await run(enhancer, supplied=EQUIVALENT, allow_cloud=job_grant)
    if verify and not job_grant:
        assert result.enhanced_prompt is None
        assert result.lineage["reason"] == "gemini_cloud_not_allowed"
    else:
        assert result.enhanced_prompt == EQUIVALENT
    assert len(rig.rows()) == len(rig.calls()) == int(verify and job_grant)


@pytest.mark.asyncio
async def test_a_verified_gemini_rewrite_is_accepted_with_gemini_lineage(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))])

    result = await run(enhancer)

    lineage = result.lineage
    assert result.enhanced_prompt == EQUIVALENT
    assert lineage["reason"] == "ledger_equivalence_verified" and lineage["verified"] is True
    assert lineage["enhancer_provider_id"] == "gemini"
    assert lineage["enhancer_model_id"] == rig.settings.model
    assert lineage["runtime_revision"] == GEMINI_VLM_RUNTIME_REVISION
    assert (lineage["calls"], lineage["verification_calls"]) == (1, 1)
    assert rig.rows() == [("job-g", "generate", GEMINI_ENHANCEMENT_STAGE)] * 2
    # A-F1: the lineage keeps only SHA-256 digests of the ledger call ids, never the raw ids.
    call_ids = lineage["gemini_call_ids"]
    assert len(call_ids) == 2 and len(set(call_ids)) == 2
    assert all(re.fullmatch(r"[0-9a-f]{64}", item) for item in call_ids)
    assert not any(GEMINI_ENHANCEMENT_CALL_PREFIX in item for item in call_ids)
    route = enhancer._gemini
    assert route is not None
    booked = {
        hashlib.sha256(item.encode("utf-8")).hexdigest()
        for item in route.provider.booked_call_ids("job-g")
    }
    assert set(call_ids) == booked


@pytest.mark.asyncio
async def test_an_identical_gemini_rewrite_needs_one_call(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(ORIGINAL))])

    result = await run(enhancer)

    assert result.enhanced_prompt == ORIGINAL
    assert result.lineage["reason"] == "preservation_proven"
    assert len(rig.rows()) == 1


@pytest.mark.asyncio
async def test_recheck_is_bound_to_the_original_prompt_digest(project_tmp: Path) -> None:
    # Only the ORIGINAL prompt is registered: the second call checks the rewrite, yet it is
    # admitted, so it is bound to the original digest and never to the rewrite's.
    assert hashlib.sha256(EQUIVALENT.encode()).hexdigest() != ORIGINAL_SHA
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))])

    result = await run(enhancer)

    assert result.enhanced_prompt == EQUIVALENT
    assert len(rig.rows()) == 2


@pytest.mark.asyncio
async def test_nfd_variant_of_registered_prompt_not_admitted(project_tmp: Path) -> None:
    composed = "entity:café"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    rig = make_rig(project_tmp, jobs=[hashlib.sha256(composed.encode()).hexdigest()])
    enhancer = enhancer_for(rig, [response(rewrite(decomposed))])

    result = await run(
        enhancer,
        decomposed,
        ledger=tags_ledger(decomposed),
        original_format=PromptFormat.TAGS,
    )

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "gemini_job_not_registered"
    assert rig.rows() == [] and rig.calls() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tail", ["\n", "﻿", "‮", " ", "​"], ids=["newline", "bom", "bidi", "space", "zwsp"]
)
async def test_a_registered_prompt_with_a_changed_byte_is_not_admitted(
    project_tmp: Path, tail: str
) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(ORIGINAL + tail))])

    result = await run(enhancer, ORIGINAL + tail)

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "gemini_job_not_registered"
    assert rig.calls() == []


@pytest.mark.asyncio
async def test_a_gemini_failure_never_reaches_the_local_model(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [RuntimeError("labelled provider failure")])
    # A local lease would be entered by ``_local``; there is none, and none can be added.
    assert enhancer._context is None

    result = await run(enhancer)

    assert result.enhanced_prompt is None
    assert result.lineage["enhancement_status"] == "fallback"
    assert str(result.lineage["reason"]).startswith("gemini_")
    assert "escalation" not in result.lineage


REFUSALS = ("unregistered", "cloud_off", "model_mismatch", "provider_error", "budget")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", REFUSALS)
async def test_gemini_enhancement_refusal_falls_to_plain_prompt_only(
    project_tmp: Path, case: str
) -> None:
    rig = make_rig(
        project_tmp,
        jobs=[hashlib.sha256(b"another prompt").hexdigest()] if case == "unregistered" else None,
        stage_limit=1 if case == "budget" else 20,
    )
    behaviours: list[Any] = [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))]
    if case == "model_mismatch":
        behaviours = [response(rewrite(EQUIVALENT), model_version="gemini-other")]
    if case == "provider_error":
        behaviours = [RuntimeError("labelled provider failure")]
    enhancer = enhancer_for(rig, behaviours, allow_cloud=case != "cloud_off")

    result = await run(enhancer)

    assert result.enhanced_prompt is None
    lineage = result.lineage
    assert lineage["enhancement_status"] == "fallback" and lineage["verified"] is False
    assert str(lineage["reason"]).startswith("gemini_")
    if case in {"unregistered", "cloud_off"}:
        assert rig.rows() == [] and rig.calls() == []
    if case == "budget":
        # Decision 755 (C7, rules 672/673): the rewrite and its ledger check cannot both fit the
        # stage cap of 1, so the rewrite is refused before it spends; nothing is sent.
        assert rig.rows() == [] and rig.calls() == []
        assert "rewrite_check_capacity_short" in str(lineage["reason"])
    assert len(rig.calls()) <= 2


@pytest.mark.asyncio
async def test_gemini_rewrite_hits_the_same_ledger_checks(project_tmp: Path) -> None:
    for index, (candidate, items, reason) in enumerate(DRIFT_CASES.values()):
        rig = make_rig(project_tmp / f"drift-{index}")
        enhancer = enhancer_for(rig, [response(rewrite(candidate)), response(reply(items))])

        result = await run(enhancer)

        assert result.enhanced_prompt is None, candidate
        assert result.lineage["reason"] == reason
        assert result.lineage["enhancer_provider_id"] == "gemini"
        assert result.lineage["candidate_ledger_sha256"] is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content", ["not json", '{"contract_version":"2"}', json.dumps({"requirements": [], "x": 1})]
)
async def test_an_unusable_gemini_ledger_never_passes(project_tmp: Path, content: str) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(content)])

    result = await run(enhancer)

    assert result.enhanced_prompt is None and result.lineage["verified"] is False
    assert len(rig.calls()) == 2  # no repair: one rewrite and one ledger call


@pytest.mark.asyncio
async def test_a_candidate_ledger_is_authored_by_the_gemini_method(project_tmp: Path) -> None:
    from image_correction import prompt_enhancement as module

    seen: list[Any] = []
    original = module.candidate_ledger_from_reply

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append((kwargs["provider_id"], kwargs["model_id"], kwargs["method"]))
        return original(*args, **kwargs)

    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))])
    module.candidate_ledger_from_reply = spy
    try:
        await run(enhancer)
    finally:
        module.candidate_ledger_from_reply = original

    assert seen == [("gemini", rig.settings.model, ExtractionMethod.GEMINI)]


@pytest.mark.asyncio
async def test_enhancement_lineage_provider_must_equal_profile(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [RuntimeError("labelled provider failure")])

    lineage = (await run(enhancer)).lineage

    # Set before the first call, so a failed attempt names the profile's author too.
    assert lineage["enhancer_provider_id"] == "gemini"
    assert lineage["enhancer_model_id"] == rig.settings.model
    assert lineage["runtime_revision"] == GEMINI_VLM_RUNTIME_REVISION
    assert lineage["role_identity"]["descriptor"]["provider_id"] == "gemini"


def test_a_route_and_a_profile_must_name_the_same_provider(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    provider = enhancer_for(rig, [response()])._gemini
    assert provider is not None
    kwargs: dict[str, Any] = {
        "client_context": None,
        "call_identity": {},
        "project_root": ROOT,
        "limits": LIMITS,
        "cleanup_timeout_seconds": 1.0,
    }
    with pytest.raises(ValueError, match=r"must be the provider vlm\.enhancement names"):
        PromptEnhancer(enhancement_settings(provider_id="local"), gemini=provider, **kwargs)

    async def lease(_a: float, _b: float) -> Any:
        raise AssertionError("never entered")

    with pytest.raises(ValueError, match=r"must be the provider vlm\.enhancement names"):
        PromptEnhancer(
            enhancement_settings(provider_id="gemini"),
            gemini=provider,
            **{**kwargs, "client_context": lease},
        )


@pytest.mark.asyncio
async def test_local_enhancement_lineage_digest_unchanged() -> None:
    harness = Harness(
        {
            "prompt_enhancement": [rewrite(EQUIVALENT)],
            "prompt_enhancement_ledger": [reply(FOX_ITEMS)],
        }
    )
    lineage = (await harness.run()).lineage

    assert lineage["enhancer_provider_id"] == "qwen-requirement-planner"
    assert "gemini_call_ids" not in lineage and "escalation" not in lineage
    assert not any("gemini" in str(key) for key in lineage)


@pytest.mark.asyncio
@pytest.mark.parametrize(("role_cap", "second_call_booked"), [(1, False), (None, True), (2, True)])
async def test_the_profile_limit_reaches_the_ledger_as_the_stage_role_cap(
    project_tmp: Path, role_cap: int | None, second_call_booked: bool
) -> None:
    rig = make_rig(project_tmp)
    provider = enhancer_for(rig, [response(rewrite(EQUIVALENT))])._gemini
    assert provider is not None
    client = GeminiEnhancementClient(
        provider, job_id="job-g", original_prompt_sha256=ORIGINAL_SHA, role_cap=role_cap
    )

    async def call(stage: str) -> Any:
        return await client.request_inline_completion(
            system_text="s",
            user_text="u",
            images=(),
            owner_run_id="r",
            stage=stage,
            response_schema={"type": "object"},
        )

    await call("prompt_enhancement")
    if second_call_booked:
        await call("prompt_enhancement_ledger")
        assert len(rig.rows()) == 2
    else:
        with pytest.raises(Exception):  # noqa: B017 - the ledger refusal type is internal
            await call("prompt_enhancement_ledger")
        assert len(rig.rows()) == 1 and len(rig.calls()) == 1


@pytest.mark.asyncio
async def test_gemini_rewrite_images_on_a_text_only_window_are_refused_unsent(
    project_tmp: Path,
) -> None:
    # Decision 755 (C7, scenario 12): the rewrite may carry references, but this fixture's window
    # sends no images, so the call is refused by name before any row; never a text-only retry.
    rig = make_rig(project_tmp)
    provider = enhancer_for(rig, [response()])._gemini
    assert provider is not None
    client = GeminiEnhancementClient(
        provider, job_id="job-g", original_prompt_sha256=ORIGINAL_SHA, role_cap=None
    )

    with pytest.raises(GeminiEnhancementRefusedError) as raised:
        await client.request_inline_completion(
            system_text="s",
            user_text="u",
            images=(object(),),
            owner_run_id="r",
            stage="prompt_enhancement",
            response_schema={"type": "object"},
        )

    assert raised.value.code == "provider_images_unsupported"
    assert rig.rows() == [] and rig.calls() == [] and client.call_ids == []


@pytest.mark.asyncio
@pytest.mark.parametrize("reference_granted", [False, True])
async def test_gemini_enhancement_with_references_on_a_text_only_window_is_the_plain_prompt(
    project_tmp: Path,
    reference_granted: bool,
) -> None:
    # Decision 755 (C7, scenario 12): the references are no longer dropped by the caller; the
    # rewrite refuses them by name before any call, and generation keeps the plain prompt (186).
    from image_correction.config import GenerationEnhancementSettings
    from image_correction.vlm_prompts import GENERATION_ENHANCER_PROMPT_IDS

    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT))])
    generation = GenerationEnhancementSettings(
        mode="vlm",
        verify_caller_supplied=False,
        ledger_check="strict",
        untrusted_ledger="skip",
        with_references="enhance",
        prompt_ids={
            family: sorted(ids)[0] for family, ids in GENERATION_ENHANCER_PROMPT_IDS.items()
        },
        max_reference_images=2,
        reference_text_check=False,
        reference_text_min_span_bytes=None,
    )
    gen_enhancer = PromptEnhancer(
        enhancement_settings(provider_id="gemini"),
        client_context=None,
        call_identity={"descriptor": {"provider_id": "gemini"}},
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        generation=generation,
        gemini=enhancer._gemini,
    )
    family = sorted(GENERATION_ENHANCER_PROMPT_IDS)[0]
    image = attachment(1)

    result = await gen_enhancer.enhance(
        ORIGINAL,
        ledger=trusted_ledger(ORIGINAL),
        budget=GeneratorTokenizerDouble(),
        generator_identity=GeneratorTokenizerDouble.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="test",
        references=(image,),
        generator_family=family,
        escalation_job_id="job-g",
        allow_cloud=True,
        media_authority=fixture_media_authority(
            "job-g",
            ORIGINAL_SHA,
            (image.sha256,) if reference_granted else (),
        ),
    )

    assert result.enhanced_prompt is None
    expected = (
        "gemini_provider_images_unsupported" if reference_granted else "cloud_media_not_authorized"
    )
    assert result.lineage["reason"] == expected
    assert rig.rows() == [] and rig.calls() == []
    if not reference_granted:
        assert "gemini_call_ids" not in result.lineage


@pytest.mark.asyncio
async def test_disabled_cloud_rewrite_keeps_real_local_stage_reference_dispatch(
    project_tmp: Path,
) -> None:
    from image_correction.generation_registry import GenerationCall

    ctx = context()
    plan = tags_plan()
    rig = make_rig(project_tmp, jobs=[plan.ledger.original_prompt_sha256])
    configured = enhancer_for(rig, [response(rewrite(EQUIVALENT))])
    enhancer = PromptEnhancer(
        enhancement_settings(provider_id="gemini"),
        client_context=None,
        call_identity={"descriptor": {"provider_id": "gemini"}},
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        generation=generation_settings(),
        gemini=configured._gemini,
    )
    local, text, reference = stages(enhancer=enhancer, cloud_authorized=True)
    records, images = references_and_images()
    outcome = await local.prepare_prompt(ctx, plan, records, images)
    assert outcome.lineage["reason"] == "gemini_cloud_not_allowed"
    assert outcome.send_references and outcome.enhanced_prompt is None
    assert "enhancement_unavailable" in outcome.cap_reasons
    ordered = tuple(images[item.blob_id] for item in records)
    await local.generate_call(ctx, GenerationCall(seed=1, n=1), outcome.generator_prompt, ordered)
    assert text.calls == [] and reference.calls[0][1]["references"] == ordered
    assert rig.rows() == [] and rig.calls() == []
    await local.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("cap", [1, 2])
async def test_gemini_rewrite_requires_authority_only_for_the_actual_selected_images(
    project_tmp: Path,
    cap: int,
) -> None:
    from image_correction.qwen_client import InlineImageAttachment
    from tests.unit.generation_acceptance_doubles import png_bytes

    rig = Rig(project_tmp, jobs=[ORIGINAL_SHA], stage_limit=20, per_job=4, image_settings=IMAGES)
    configured = enhancer_for(rig, [response(rewrite(ORIGINAL))])
    enhancer = PromptEnhancer(
        enhancement_settings(provider_id="gemini"),
        client_context=None,
        call_identity={"descriptor": {"provider_id": "gemini"}},
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        generation=generation_settings(max_reference_images=cap),
        gemini=configured._gemini,
        model_text_reader=clear_reader(),
    )
    refs = []
    for index, color in enumerate(("red", "blue"), start=1):
        data = png_bytes(color, (64, 64))
        refs.append(
            InlineImageAttachment(
                f"reference-{index}",
                f"fixture-{index}",
                hashlib.sha256(data).hexdigest(),
                "image/png",
                64,
                64,
                data,
            )
        )
    tokenizer = GeneratorTokenizerDouble()
    with reading_job(ORIGINAL, allow_cloud=True):
        result = await enhancer.enhance(
            ORIGINAL,
            ledger=trusted_ledger(ORIGINAL),
            budget=tokenizer,
            generator_identity=tokenizer.identity,
            generator_limit=tokenizer.limit,
            request_id="fixture",
            escalation_job_id="job-g",
            references=refs,
            generator_family="flux2",
            allow_cloud=True,
            media_authority=fixture_media_authority("job-g", ORIGINAL_SHA, (refs[0].sha256,)),
        )
    if cap == 1:
        assert result.enhanced_prompt == ORIGINAL and len(rig.rows()) == 1
        (sent,) = rig.calls()
        images = [
            part.inline_data for part in sent["contents"].parts if part.inline_data is not None
        ]
        assert len(images) == 1
        assert result.lineage["reference_images"][0]["sha256"] == refs[0].sha256
    else:
        assert result.enhanced_prompt is None
        assert result.lineage["reason"] == "cloud_media_not_authorized"
        assert rig.rows() == [] and rig.calls() == []


@pytest.mark.asyncio
async def test_enhancement_confers_no_attestation_in_the_lineage(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))])

    lineage = (await run(enhancer)).lineage

    assert lineage["origin"] == "vlm"
    assert not any("attest" in str(key) for key in lineage)


@pytest.mark.asyncio
async def test_a_failed_call_is_still_counted_and_the_stage_cap_is_held(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, stage_limit=2, jobs=[ORIGINAL_SHA])
    first = enhancer_for(rig, [RuntimeError("labelled provider failure")])
    await run(first)
    assert len(rig.rows()) == 1  # counted although it failed

    second = enhancer_for(rig, [response(rewrite(EQUIVALENT)), response(reply(FOX_ITEMS))])
    result = await run(second, job_id="job-h")
    # One row left in the stage: decision 755 (C7, rules 672/673) refuses the rewrite before it
    # spends, because its ledger check would not fit; the failed first call stays counted.
    assert result.enhanced_prompt is None
    assert "rewrite_check_capacity_short" in str(result.lineage["reason"])
    assert len(rig.rows()) == 1


@pytest.mark.asyncio
async def test_gemini_enhancement_failure_records_hold_no_secret_or_prompt(
    project_tmp: Path,
) -> None:
    secret_text = f"https://example.invalid/v1?key={DUMMY_KEY}"
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [RuntimeError(secret_text)])

    result = await run(enhancer)

    dump = json.dumps(result.lineage, default=str)
    assert DUMMY_KEY not in dump and secret_text not in dump and "example.invalid" not in dump
    assert ORIGINAL not in dump
    with closing(sqlite3.connect(project_tmp / fx.LEDGER_PATH)) as connection:
        stored = json.dumps(
            list(connection.execute("SELECT * FROM gemini_vlm_reservations")), default=str
        )
    assert DUMMY_KEY not in stored and ORIGINAL not in stored
    assert DUMMY_KEY not in repr(enhancer._gemini)


@pytest.mark.asyncio
async def test_a_prompt_carrying_the_key_is_refused_before_any_row(project_tmp: Path) -> None:
    prompt = f"a red fox, no hat, {DUMMY_KEY}"
    items = (*FOX_ITEMS[:-1], ("global", DUMMY_KEY))
    rig = make_rig(project_tmp, jobs=[hashlib.sha256(prompt.encode()).hexdigest()])
    enhancer = enhancer_for(rig, [response(rewrite(prompt))])

    result = await run(enhancer, prompt, ledger=trusted_ledger(prompt, items))

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "gemini_setup_refused"
    assert rig.rows() == [] and rig.calls() == []


@pytest.mark.asyncio
async def test_a_job_with_a_passed_deadline_sends_nothing(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    enhancer = enhancer_for(rig, [response(rewrite(EQUIVALENT))], timeout_seconds=60.0)
    enhancer.settings = enhancer.settings.model_copy(update={"timeout_seconds": 1e-9})

    result = await run(enhancer)

    assert result.enhanced_prompt is None
    assert rig.calls() == []


def test_the_call_prefix_is_a_protocol_label() -> None:
    assert GEMINI_ENHANCEMENT_CALL_PREFIX == "gemini-prompt-enhancement"

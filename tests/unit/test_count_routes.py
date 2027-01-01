"""R3-COUNT-ROUTES slice 1 (R-256, R-073; decisions 313, 316, 317, 318, 320(4)).

The pre-mortem attack catalogue (tasks/archive/closed-20261231/R3_COUNT_ROUTES_PREMORTEM.md) as
tracked tests: the ``count_verification`` block, the legacy-key refusal, the claim language scope
(317(2)), the report route kind (/1 read as vlm, /2 named), the route admission of generation COUNT
rows and the method labels.

Fail-closed allowlist invariant under test: a COUNT row passes automatically only when the
configured route is not ``none``, ``use`` is ``attest`` with a load-verified passing report
of exactly that route kind and identity, and the bound qualification admits the reading
(provider, model, no escalation, kind revision, 1..max and the claim's exact language set);
``verifier_status`` is the only relaxation and it is labelled on every pass.
CPU only: every verifier is a labelled double; nothing here is live evidence.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import (
    ENGLISH_SIGNATURES,
    ROUTE_NONE,
    bound_block,
    bound_settings,
    reconcile_local_vlm,
    with_block,
)
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_automatic_config import ROOT

from image_correction.audit_plan import RequirementKind
from image_correction.config import (
    SAM_COUNT_MAX,
    ConfigurationError,
    CountVerificationSettings,
    RuntimeSettings,
    SamCountRouteSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.count_qualification import (
    REPORT_SCHEMA_V1,
    CountQualificationError,
    QualifiedCountRoute,
    QualifiedKind,
    load_report,
    report_digest,
    report_language_sets,
    report_route_kind,
    verified_route,
)
from image_correction.generation_acceptance import (
    CLOSED_COUNT_GATE,
    COUNT_ROUTE_NONE,
    COUNT_ROUTE_NOT_ATTESTED,
    COUNT_ROUTE_UNQUALIFIED,
    GenerationAcceptanceError,
    GenerationCountGate,
    judge_candidate,
)
from image_correction.generation_pipeline_runtime import generation_count_gate
from image_correction.method_comparison import method_labels
from image_correction.paths import ProjectPaths
from image_correction.result_gate import FinalResultStatus
from image_correction.vlm_selection import identity_digest
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import copy_tracked_tree
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    count_ledger,
    generation_candidate,
    make_report,
)

DEV = "configs/dev.yaml"
# The 8 GB example enables the Claude client (decisions 293-296), so a claude counter loads.
CLAUDE_PROFILE = "configs/evaluation/r3-gen-8gb.example.yaml"
QUALIFICATION = {
    "set_sha256": "0" * 64,
    "min_cases": 60,
    "max_false_attestations": 1,
    "min_attested_positive_rate": 0.8,
    "confidence": 0.95,
    "report_path": None,
}
ENFORCEMENT = {"generation": "qualified_route", "editor_placed_add": "qualified_route"}
SAM = {"max_count": SAM_COUNT_MAX, "timeout_seconds": 300.0, "verbatim_languages": ["en"]}
# A SAM counter that reads (route sam or an agreement member) names its English-concept call.
# Decision 555 (1B): it also names the provider of that call and the calls one job may make to it.
SAM_READING = SAM | {
    "verbatim_languages": ["en"],
    "concept_timeout_seconds": 30.0,
    "concept_provider_id": "local",
    "concept_max_calls_per_job": None,
}
CLAUDE = {"model_id": "claude-haiku-5-5", "max_calls_per_job": 1, "timeout_seconds": 60.0}
# Decision 659: the local VLM of a local concept call or a vlm source counter (dev's values).
LOCAL_VLM = {"provider_id": "local", "model_id": "qwen35-2b", "timeout_seconds": 120.0}
NO_COUNT_BUDGET = r"needs claude\.escalation enabled with roles\.count"


def dev() -> RuntimeSettings:
    return load_runtime_settings(DEV, ROOT).settings


ATTEST: dict[str, Any] = {"use": "attest", "qualification": bound_block()}


def block(**changes: Any) -> dict[str, Any]:
    """The committed vlm/qualify_only block with ``changes`` (``None`` removes a key)."""

    document: dict[str, Any] = {
        "route": "vlm",
        "use": "qualify_only",
        "qualification": dict(QUALIFICATION),
        "enforcement": dict(ENFORCEMENT),
        "relative_count": {"method": "cross_check", "source_counter": "sam"},
        # G2j: the source counter names its English concept like a reading SAM does.
        "sam": dict(SAM_READING),
    } | changes
    document = {key: value for key, value in document.items() if value is not None}
    document["generation"] = None
    # Decision 659: ``local_vlm`` follows the presence rule unless the caller spells it.
    return reconcile_local_vlm(document, spelled="local_vlm" in changes)


# --- the block (ATK-AUTH-01/06, ATK-QUANT-04/06, decision 315) ------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"route": "none"}, "takes no use or qualification"),
        ({**ROUTE_NONE, "use": "qualify_only"}, "takes no use or qualification"),
        ({**ROUTE_NONE, "relative_count": {"method": "cross_check", "source_counter": "sam"},
          "sam": SAM}, "runs no count check"),
        ({"use": None}, "requires use and qualification"),
        ({"qualification": None}, "requires use and qualification"),
        ({"use": "attest"}, "use attest requires the qualification report"),
        ({"qualification": bound_block()}, "use attest requires the qualification report"),
        ({"use": "verify"}, "use"),
        # `openai` is a count route of its own; it can never be its own source counter.
        ({"route": "openai",
          "relative_count": {"method": "cross_check", "source_counter": "openai"}},
         "source_counter"),
        ({"route": "gemini"}, "gemini block belongs exactly"),
        ({"route": "agreement"}, "agreement block belongs exactly"),
        ({"agreement": {"members": ["vlm", "sam"]}}, "agreement block belongs exactly"),
        ({"route": "agreement", "agreement": {"members": ["vlm", "vlm"]}}, "two distinct"),
        ({"route": "agreement", "agreement": {"members": ["vlm"]}}, "members"),
        ({"route": "agreement", "agreement": {"members": ["vlm", "sam"]}}, "must differ"),
        ({"route": "sam"}, "must differ"),
        ({"sam": None}, "sam block belongs exactly"),
        ({"relative_count": {"method": "unverified"}}, "sam block belongs exactly"),
        ({"claude": CLAUDE}, "claude block belongs exactly"),
        ({"route": "claude"}, "claude block belongs exactly"),
        ({"sam": SAM | {"max_count": SAM_COUNT_MAX + 1}}, "less than or equal"),
        ({"sam": SAM | {"max_count": 0}}, "greater than or equal"),
        ({"sam": SAM | {"timeout_seconds": float("nan")}}, "finite"),
        ({"sam": SAM | {"timeout_seconds": float("inf")}}, "finite"),
        ({"sam": SAM | {"timeout_seconds": 0.0}}, "greater than"),
        # Every SAM use (the source counter included) names its English concept (G2j).
        ({"sam": SAM}, "concept_timeout_seconds belongs to every sam use"),
        ({"route": "sam", "relative_count": {"method": "unverified"}, "sam": SAM},
         "concept_timeout_seconds belongs to every sam use"),
        ({"sam": SAM_READING | {"concept_timeout_seconds": 0.0}}, "greater than"),
        ({"sam": SAM_READING | {"concept_timeout_seconds": float("nan")}}, "finite"),
        ({"sam": SAM_READING | {"concept_timeout_seconds": float("inf")}}, "finite"),
        ({"sam": SAM_READING | {"concept_copy_max_distance": -1}}, "is retired"),
        ({"sam": SAM_READING | {"concept_copy_max_distance": 1.0}}, "is retired"),
        ({"sam": SAM | {"concept_provider_id": "local"}}, "belong exactly"),
        ({"sam": SAM | {"concept_max_calls_per_job": None}}, "belong exactly"),
        ({"sam": SAM | {"concept_max_calls_per_job": 3}}, "belong exactly"),
        ({"claude": CLAUDE | {"model_id": "gpt-5"}, "route": "claude"}, "pattern"),
        ({"claude": CLAUDE | {"max_calls_per_job": 0}, "route": "claude"}, "greater than"),
        ({"enforcement": {"generation": "qualified_route"}}, "editor_placed_add"),
        ({"enforcement": ENFORCEMENT | {"generation": "off"}}, "generation"),
        ({"automatic_count_pass": "count_verified"}, "Extra inputs"),
    ],
)  # fmt: skip
def test_the_block_refuses_every_inconsistent_choice_by_name(
    changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        CountVerificationSettings.model_validate(block(**changes))


def claude_block(**claude: Any) -> dict[str, Any]:
    return block(
        route="claude",
        claude=CLAUDE | claude,
        relative_count={"method": "unverified"},
        sam=None,
        local_vlm=None,
    )


@pytest.mark.parametrize("calls", [1, 3, 40])
def test_the_claude_count_cap_is_the_profiles_value(calls: int) -> None:
    configured = CountVerificationSettings.model_validate(claude_block(max_calls_per_job=calls))

    assert configured.claude is not None and configured.claude.max_calls_per_job == calls


def test_an_explicit_null_claude_count_cap_is_unlimited() -> None:
    configured = CountVerificationSettings.model_validate(claude_block(max_calls_per_job=None))

    assert configured.claude is not None and configured.claude.max_calls_per_job is None


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1"])
def test_an_invalid_claude_count_cap_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        CountVerificationSettings.model_validate(claude_block(max_calls_per_job=bad))


def test_an_absent_claude_count_cap_is_refused_not_read_as_unlimited() -> None:
    document = claude_block()
    del document["claude"]["max_calls_per_job"]

    with pytest.raises(ValidationError, match="max_calls_per_job"):
        CountVerificationSettings.model_validate(document)


@pytest.mark.parametrize("seconds", [600.5, 3_600.0, 1e18])
def test_the_sam_count_deadlines_are_profile_values_without_a_source_ceiling(
    seconds: float,
) -> None:
    # Decision 315: the deployment chooses the deadline; only a non-positive or non-finite one
    # is refused (rows above). The wait sinks cap the value they hand to the platform.
    reading = SAM_READING | {"timeout_seconds": seconds, "concept_timeout_seconds": seconds}
    parsed = SamCountRouteSettings.model_validate(reading)
    assert (parsed.timeout_seconds, parsed.concept_timeout_seconds) == (seconds, seconds)


@st.composite
def documents(draw: st.DrawFn) -> dict[str, Any]:
    route = draw(st.sampled_from(["vlm", "claude", "sam", "agreement", "none"]))
    document: dict[str, Any] = {
        "generation": None,
        "route": route,
        "enforcement": dict(ENFORCEMENT),
    }
    if draw(st.booleans()):
        document["use"] = draw(st.sampled_from(["attest", "qualify_only"]))
    if draw(st.booleans()):
        document["qualification"] = draw(st.sampled_from([dict(QUALIFICATION), bound_block()]))
    method = draw(st.sampled_from(["cross_check", "unverified"]))
    relative: dict[str, Any] = {"method": method}
    if draw(st.booleans()):
        relative["source_counter"] = draw(st.sampled_from(["vlm", "claude", "sam"]))
    document["relative_count"] = relative
    if draw(st.booleans()):
        members = draw(st.lists(st.sampled_from(["vlm", "claude", "sam"]), min_size=2, max_size=2))
        document["agreement"] = {"members": members}
    for name, value in (("sam", SAM), ("claude", CLAUDE)):
        if draw(st.booleans()):
            document[name] = dict(value)
    if "sam" in document and draw(st.booleans()):
        document["sam"] = dict(SAM_READING)
    if draw(st.booleans()):
        document["local_vlm"] = dict(LOCAL_VLM)
    return document


def _oracle(document: dict[str, Any]) -> bool:
    """The documented admission rule of the block, written independently of the validator."""

    route = document["route"]
    relative = document["relative_count"]
    if (relative["method"] == "cross_check") != ("source_counter" in relative):
        return False
    if route == "none":
        if "use" in document or "qualification" in document:
            return False
        if relative["method"] != "unverified":
            return False
    else:
        if "use" not in document or "qualification" not in document:
            return False
        bound = "report_path" in document["qualification"]
        if (document["use"] == "attest") != bound:
            return False
    if (route == "agreement") != ("agreement" in document):
        return False
    members = document.get("agreement", {}).get("members", [])
    if len(set(members)) != len(members):
        return False
    counters = (
        set()
        if route == "none"
        else set(members) if route == "agreement" else {route}
    )  # fmt: skip
    source = None if route == "none" else relative.get("source_counter")
    if source is not None and source in counters:
        return False
    needed = counters | ({source} if source is not None else set())
    if "sam" in document and "concept_timeout_seconds" not in document["sam"]:
        return False
    # Decision 659: the local VLM is declared exactly when a local concept call or a vlm source
    # counter makes a call of its own.
    translates = document.get("sam", {}).get("concept_provider_id") == "local"
    if (translates or source == "vlm") != ("local_vlm" in document):
        return False
    return all((name in needed) == (name in document) for name in ("claude", "sam"))


@given(documents())
def test_the_block_admits_exactly_the_documented_combinations(document: dict[str, Any]) -> None:
    # Decision 130: the block's binding rule as a property against an independent oracle.
    try:
        parsed = CountVerificationSettings.model_validate(copy.deepcopy(document))
    except ValidationError:
        assert not _oracle(document)
        return
    assert _oracle(document)
    assert parsed.route == document["route"]
    if parsed.route == "none":
        assert parsed.counters() == () and parsed.source_counter() is None


def test_a_profile_with_generation_or_correction_requires_the_block() -> None:
    payload = dev().model_dump(mode="python")
    del payload["count_verification"]
    with pytest.raises(ValidationError, match="count_verification is required"):
        RuntimeSettings.model_validate(payload)
    payload["correction"] = None
    without_partial_results(payload)
    payload["generation_pipeline"] = None
    assert RuntimeSettings.model_validate(payload).count_verification is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("automatic_count_pass", "count_verified"),
        ("count_verifier_qualification", QUALIFICATION),
        ("relative_count_method", "sam_cross_check"),
    ],
)
def test_an_old_profile_fails_at_load_naming_the_new_block(
    project_tmp: Path, key: str, value: Any
) -> None:
    # Pre-mortem ATK-PROT: a pre-R-256 YAML profile is refused, never silently remapped.
    import yaml

    document = yaml.safe_load((ROOT / DEV).read_text(encoding="utf-8"))
    document["correction"]["review"][key] = value
    target = project_tmp / "configs" / "old.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(ConfigurationError) as caught:
        load_runtime_settings("configs/old.yaml", project_tmp)
    assert f"correction.review {key} moved to the top-level count_verification" in str(
        caught.value.__cause__
    )


@pytest.mark.parametrize(
    ("profile", "changes", "update", "message"),
    [
        (DEV, ATTEST, {"verification": {"protocol": "full_payload_v06"}}, "local observation"),
        (DEV, {}, {"segmentation": None}, "sam count counter needs the segmentation"),
        (DEV, {}, {"vision": None}, "vision profile"),
        (DEV, {"route": "claude", "claude": CLAUDE}, {}, "needs the enabled claude block"),
        (CLAUDE_PROFILE, {"route": "claude", "claude": CLAUDE | {"model_id": "claude-opus-5-5"}},
         {}, "must be claude.model_id"),
        (CLAUDE_PROFILE, {"route": "claude", "claude": CLAUDE | {"max_calls_per_job": 4}}, {},
         "exceeds the Claude ledger's per-job cap"),
    ],
)  # fmt: skip
def test_a_counter_needs_its_configured_service(
    profile: str, changes: dict[str, Any], update: dict[str, Any], message: str
) -> None:
    payload = load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(**changes)
    if profile == CLAUDE_PROFILE:
        count_role_on(payload)
    for section, value in update.items():
        if isinstance(value, dict) and isinstance(payload[section], dict):
            payload[section].update(value)
        else:
            payload[section] = value
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(payload)


def test_an_attesting_vlm_route_refuses_a_claude_verifier() -> None:
    # A complete Claude verifier profile passes every general check; the vlm count route
    # still refuses to attest through it (a Claude count is route claude).
    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(**ATTEST)
    payload["verification"].update(provider_id="claude", model_id=payload["claude"]["model_id"])
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["verification"]["enabled"] = True
    payload["verification"]["attesting_providers"] = ["local", "claude"]
    with pytest.raises(ValidationError, match="local observation_first_v1"):
        RuntimeSettings.model_validate(bind_used_roles(payload))


def test_a_qualify_only_vlm_route_loads_with_another_verifier_protocol() -> None:
    # Nothing attests under qualify_only, so the profile's verifier stays its own choice
    # (the runner's route_identity refuses to qualify it).
    payload = load_runtime_settings(DEV, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block()
    payload["verification"]["protocol"] = "full_payload_v06"
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.count_verification is not None
    assert loaded.count_verification.use == "qualify_only"


def count_role_on(payload: dict[str, Any]) -> dict[str, Any]:
    """Enable the labelled ``primary_count_route`` budget role a claude counter needs and list
    ``claude`` as an attester (decision 537)."""

    payload["claude"]["enabled"] = True
    escalation = payload["claude"]["escalation"]
    # The count route is a primary Claude route (decision 1011 keeps it); it needs the ledger
    # budget of the escalation block, with both automatic fallback triggers off.
    escalation["enabled"] = True
    escalation["roles"]["count"]["enabled"] = True
    payload["verification"]["attesting_providers"] = ["local", "claude"]
    return payload


def claude_route_payload() -> dict[str, Any]:
    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(route="claude", claude=CLAUDE)
    return bind_used_roles(count_role_on(payload))


def test_a_claude_counter_needs_the_labelled_count_budget() -> None:
    # Decision 318(1): a Claude count call is the labelled role count under the shared
    # escalation ledger budget, never an unbudgeted evaluation call.
    payload = claude_route_payload()
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.claude is not None and loaded.claude.escalation.allows("count")
    payload["claude"]["escalation"]["roles"]["count"]["enabled"] = False
    # Claude stays enabled through another role, so the missing count budget is what refuses.
    payload["claude"]["escalation"]["enabled"] = False
    payload["claude"]["roles"]["planner_primary"]["enabled"] = True
    with pytest.raises(ValidationError, match=NO_COUNT_BUDGET):
        RuntimeSettings.model_validate(payload)
    # Escalation off (an evaluation role keeps Claude itself enabled): the role cannot spend.
    payload = claude_route_payload()
    payload["claude"]["escalation"]["enabled"] = False
    payload["claude"]["roles"]["planner_primary"]["enabled"] = True
    with pytest.raises(ValidationError, match=r"needs claude\.escalation enabled"):
        RuntimeSettings.model_validate(payload)
    payload = claude_route_payload()
    payload["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError, match="allow_cloud"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"route": "sam", "relative_count": {"method": "unverified"}, "sam": SAM_READING},
        {"route": "agreement", "agreement": {"members": ["vlm", "sam"]},
         "relative_count": {"method": "unverified"}, "sam": SAM_READING},
    ],
)  # fmt: skip
def test_the_count_role_without_a_claude_counter_is_refused(changes: dict[str, Any]) -> None:
    # The role opens a budget only a claude counter spends; on without one it is a hidden,
    # unused cloud permission (section 5), so it is refused by name.
    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(**changes)
    RuntimeSettings.model_validate(payload)
    with pytest.raises(ValidationError, match=r"roles\.count is on but no count route"):
        RuntimeSettings.model_validate(count_role_on(payload))


@pytest.mark.parametrize(
    "changes",
    [
        {"route": "agreement", "agreement": {"members": ["vlm", "claude"]}, "claude": CLAUDE},
        {"relative_count": {"method": "cross_check", "source_counter": "claude"},
         "claude": CLAUDE, "sam": None},
    ],
)  # fmt: skip
def test_every_claude_counter_spends_the_count_budget(changes: dict[str, Any]) -> None:
    # An agreement member or a source counter is a claude counter too: same role, same cap.
    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(**changes)
    # Claude is enabled through another role, so the missing count budget is what refuses.
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["planner_primary"]["enabled"] = True
    with pytest.raises(ValidationError, match=NO_COUNT_BUDGET):
        RuntimeSettings.model_validate(payload)
    payload["claude"]["roles"]["planner_primary"]["enabled"] = False
    if "agreement" in changes:
        # One backend per member, in member order (decision 1011).
        bind_role_to_cloud(payload, "count")
        payload["vlm_role_backends"]["count"] = ["local_vlm", "claude_haiku"]
    counted = RuntimeSettings.model_validate(bind_used_roles(count_role_on(payload)))
    assert counted.count_verification is not None


def test_a_claude_route_needs_a_price_row() -> None:
    payload = claude_route_payload()
    assert RuntimeSettings.model_validate(payload).count_verification is not None
    prices = payload["claude"]["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    prices["claude-other-1"] = prices.pop("claude-haiku-5-5")
    with pytest.raises(ValidationError, match="price"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({**ROUTE_NONE}, ("none", None)),
        ({"route": "claude", "claude": CLAUDE}, ("claude", "qualify_only")),
        ({"route": "sam", "relative_count": {"method": "unverified"}, "sam": SAM_READING},
         ("sam", "qualify_only")),
        ({"route": "agreement", "agreement": {"members": ["vlm", "claude"]}, "claude": CLAUDE},
         ("agreement", "qualify_only")),
        ({"relative_count": {"method": "cross_check", "source_counter": "claude"},
          "claude": CLAUDE, "sam": None}, ("vlm", "qualify_only")),
    ],
)  # fmt: skip
def test_every_route_loads_for_qualification_and_never_attests(
    project_tmp: Path, changes: dict[str, Any], expected: tuple[str, str | None]
) -> None:
    # Non-default overrides (section 5): each route and counter loads as configured; with no
    # bound report nothing attests (the coordinator holds no qualification).
    from image_correction.candidate_coordinator import candidate_settings_from_runtime

    settings = with_block(load_runtime_settings(CLAUDE_PROFILE, ROOT).settings, **changes)
    resolved = resolve_runtime_settings(settings, ROOT)
    count = resolved.settings.count_verification
    assert count is not None and (count.route, count.use) == expected
    chosen = candidate_settings_from_runtime(resolved)
    assert (chosen.automatic_count_pass, chosen.count_qualification) == (None, None)
    assert chosen.count_route == expected[0]
    gate = generation_count_gate(resolved)
    assert (gate.route, gate.qualification) == (expected[0], None)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"route": "sam", "relative_count": {"method": "unverified"}, "sam": SAM_READING},
         "the report qualified route vlm, not the configured route sam"),
        ({"route": "agreement", "agreement": {"members": ["vlm", "sam"]},
          "relative_count": {"method": "unverified"}, "sam": SAM_READING},
         "the report qualified route vlm, not the configured route agreement"),
    ],
)  # fmt: skip
def test_every_reading_route_attests_only_on_its_own_routes_report(
    project_tmp: Path, changes: dict[str, Any], message: str
) -> None:
    # Slice 2: every route has a production reader, so attest is no longer refused by build
    # scope; a vlm report is still never mapped onto another route.
    settings = bound_settings(load_runtime_settings(CLAUDE_PROFILE, ROOT).settings, project_tmp)
    changed = with_block(settings, **changes)
    with pytest.raises(ConfigurationError, match=message):
        resolve_runtime_settings(changed, project_tmp)


@pytest.mark.parametrize("counter", ["claude", "vlm"])
def test_a_vlm_or_claude_source_counter_attests_with_its_identity(
    project_tmp: Path, counter: str
) -> None:
    # Decision 317(3): the source counter is not in the route identity, so the vlm route's
    # report binds; the coordinator holds the counter's identity for F4.
    from image_correction.candidate_coordinator import candidate_settings_from_runtime
    from image_correction.count_source_counter import source_counter_identity

    # A full load reads the project's Claude capability snapshot and language tables.
    copy_tracked_tree(ROOT, project_tmp)
    settings = bound_settings(load_runtime_settings(CLAUDE_PROFILE, ROOT).settings, project_tmp)
    route = {"route": "claude", "claude": CLAUDE} if counter == "vlm" else {"claude": CLAUDE}
    changes = {
        "relative_count": {"method": "cross_check", "source_counter": counter},
        "sam": None,
        **route,
    }
    changed = with_block(settings, **changes)
    if counter == "vlm":
        # A claude route with a vlm source counter needs a claude report: refused by name.
        with pytest.raises(ConfigurationError, match="not the configured route claude"):
            resolve_runtime_settings(changed, project_tmp)
        return
    resolved = resolve_runtime_settings(changed, project_tmp)
    chosen = candidate_settings_from_runtime(resolved)
    identity = source_counter_identity(resolved.settings)
    assert identity is not None and identity.kind == "claude"
    assert chosen.source_counter == identity
    assert chosen.relative_count_method == "claude_cross_check"


def test_route_claude_attests_only_on_its_own_routes_report(project_tmp: Path) -> None:
    # Slice 2b: the claude reader exists, so attest is no longer refused by build scope; the
    # bound report is the vlm route's, so load refuses it by name (never mapped onto claude).
    settings = bound_settings(load_runtime_settings(CLAUDE_PROFILE, ROOT).settings, project_tmp)
    changed = with_block(settings, route="claude", claude=CLAUDE)
    with pytest.raises(
        ConfigurationError, match="the report qualified route vlm, not the configured route claude"
    ):
        resolve_runtime_settings(changed, project_tmp)


# --- the report route kind (ATK-ID-07) -------------------------------------------------------


def _as_v1(project_tmp: Path, settings: RuntimeSettings) -> RuntimeSettings:
    """Rewrite the bound /2 report as the /1 form report-E.json has; rebind its digest."""

    block_now = settings.count_verification
    assert block_now is not None and block_now.qualification is not None
    path = project_tmp / str(block_now.qualification.report_path)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["route"]["kind"] == "vlm"
    document["schema_version"] = REPORT_SCHEMA_V1
    document["route"] = document["route"]["vlm"]
    document["route_sha256"] = identity_digest(document["route"])
    path.write_text(json.dumps(document), encoding="utf-8")
    qualification = block_now.qualification.model_dump(mode="python")
    return with_block(
        settings, qualification=qualification | {"report_sha256": identity_digest(document)}
    )


def test_a_v1_report_still_binds_as_the_vlm_route(project_tmp: Path) -> None:
    # report-E.json (decisions 308-312) is /1: its route has no kind and reads as vlm.
    settings = _as_v1(project_tmp, bound_settings(dev(), project_tmp))
    block_now = settings.count_verification
    assert block_now is not None and block_now.qualification is not None
    path = project_tmp / str(block_now.qualification.report_path)
    report = load_report(path, expected_sha256=str(block_now.qualification.report_sha256))
    assert report.schema_version == REPORT_SCHEMA_V1
    assert report_route_kind(report) == "vlm"
    route = verified_route(settings, ProjectPaths(project_tmp))
    assert route.route_kind == "vlm"
    assert route.language_sets == report_language_sets(report) == ENGLISH_SIGNATURES
    assert route.report_sha256 == report_digest(report)


def test_a_vlm_report_never_binds_another_route(project_tmp: Path) -> None:
    # A report qualified as vlm is refused for route sam (kind first, then identity).
    settings = bound_settings(dev(), project_tmp)
    for form in ("/2", "/1"):
        if form == "/1":
            settings = _as_v1(project_tmp, settings)
        moved = with_block(
            settings, route="sam", relative_count={"method": "unverified"}, sam=SAM_READING
        )
        with pytest.raises(CountQualificationError, match="qualified route vlm, not the"):
            verified_route(moved, ProjectPaths(project_tmp))


# --- the claim language scope (decision 317(2), pre-mortem flaw 3) ---------------------------


# Test-only: planner tags of the languages the former grammar covered (no text is read for them).
_TAGS = ("en", "vi", "id", "ru", "de", "es", "pt", "it", "fr", "zh", "ja", "ko", "th")


def test_a_reading_of_one_language_never_attests_under_another() -> None:
    # An English-only report admits a reading tagged English (any region), never a reading
    # tagged with another language or with no tag: the set must equal one the report measured.
    route = QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind="vlm",
        provider_id="qwen",
        model_id="qwen35-2b",
        kinds=(QualifiedKind("total", "OBSERVATION_VERIFY_V08", 9),),
        language_sets=ENGLISH_SIGNATURES,
    )
    for code in _TAGS:
        assert route.language_admitted((code,)) is (code == "en"), code
    assert route.language_admitted(("en-GB",))
    assert not route.language_admitted(())


# --- generation COUNT rows (ATK-AUTH-04, decision 317(1)) ------------------------------------


def _fielded(ledger: Any) -> Any:
    """Test-only: ``ledger`` as minted under ``language_fields: required`` (planner tag ``en``).

    The planner's checked count of the COUNT requirement (a total of 2, quote digit-free) is
    attached by position, so the qualified route reads the ledger's reading and its tag.
    """

    from image_correction.requirement_ledger import (
        LanguageCountRecord,
        LanguageFieldsRecord,
        LanguageItemRecord,
    )

    counted = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    item = LanguageItemRecord(
        item=0,
        segment=0,
        status="ok",
        count=LanguageCountRecord(
            basis="total",
            value=2,
            unit="single",
            digit_bound=False,
            noun_quote="horses",
            # Exact source-span binding supplies this COUNT only, even when it overlaps an ENTITY.
            start=counted.source.start,
            end=counted.source.end,
        ),
    )
    record = LanguageFieldsRecord(
        max_quote_characters=64, language=("en",), items=(item,), shapes=()
    )
    return ledger.model_copy(update={"language_fields": record})


def _verdict(
    gate: GenerationCountGate | None,
    statuses: dict[str, str] | None = None,
    *,
    fielded: bool = True,
    observed: int = 2,
) -> Any:
    prompt, ledger = count_ledger(readings=None, tags=("en",))
    if fielded:
        ledger = _fielded(ledger)
    candidate = generation_candidate()
    report = make_report(
        ledger,
        candidate,
        original_prompt=prompt,
        statuses=statuses,
        counts={"r0": {"counted": observed}},
    )
    return judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=gate
    ), report


def _generation_route(report: Any, **changes: Any) -> Any:
    """A generation-only fixture for the measured total of two."""
    from image_correction.generation_count_reader import QualifiedGenerationRoute

    provenance = report.provenance
    values: dict[str, Any] = {
        "report_sha256": "a" * 64,
        "route_sha256": "b" * 64,
        "route_kind": "vlm",
        "provider_id": provenance.verifier_provider_id,
        "model_id": provenance.verifier_model_id,
        "planner": (provenance.planner_provider_id, provenance.planner_model_id),
        "cells": frozenset({("main_subject", frozenset({"en"}), 2)}),
        "flow": "generation",
    } | changes
    return QualifiedGenerationRoute(**values)


def test_an_unscoped_generation_count_cannot_consume_scoped_evidence() -> None:
    _, report = _verdict(None, fielded=True)
    gate = GenerationCountGate(
        "qualified_route", "vlm", _generation_route(report), attesting_providers=("local",)
    )
    verdict, _ = _verdict(gate, fielded=True)
    assert not verdict.passed and verdict.count_basis == "qualified_route"
    assert verdict.count_unattested == 1
    # A ledger minted without the checked fields carries no planner tag: nothing is admitted.
    legacy, _ = _verdict(gate, fielded=False)
    assert not legacy.passed or legacy.count_basis != "qualified_route"


@pytest.mark.parametrize(
    ("gate", "reasons"),
    [
        (None, (COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_NONE)),
        (CLOSED_COUNT_GATE, (COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_NONE)),
        (GenerationCountGate("qualified_route", "vlm", attesting_providers=("local",)),
         (COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_UNQUALIFIED)),
        ("other_model", (COUNT_ROUTE_NOT_ATTESTED,)),
        ("other_revision", (COUNT_ROUTE_NOT_ATTESTED,)),
        ("other_language", (COUNT_ROUTE_NOT_ATTESTED,)),
        ("below_max", (COUNT_ROUTE_NOT_ATTESTED,)),
        ("other_kind", (COUNT_ROUTE_NOT_ATTESTED,)),
        ("other_route", (COUNT_ROUTE_NOT_ATTESTED,)),
    ],
)  # fmt: skip
def test_an_unattested_generation_count_is_unverifiable_never_satisfied(
    gate: Any, reasons: tuple[str, ...]
) -> None:
    _, report = _verdict(None)
    route_changes: dict[str, dict[str, Any]] = {
        "other_model": {"model_id": "qwen-other"},
        "other_revision": {"flow": "edit"},
        "other_language": {"cells": frozenset({("main_subject", frozenset({"de"}), 2)})},
        "below_max": {"cells": frozenset({("main_subject", frozenset({"en"}), 1)})},
        "other_kind": {"route_kind": "sam"},
        "other_route": {},
    }
    if isinstance(gate, str):
        # other_kind: a sam-kind qualification held by the vlm gate is refused at use;
        # other_route: a vlm-kind qualification held by a sam gate attests nothing.
        gate = GenerationCountGate(
            "qualified_route",
            "sam" if gate == "other_route" else "vlm",
            _generation_route(report, **route_changes[gate]),
            attesting_providers=("local",),
        )
    verdict, _ = _verdict(gate)
    assert not verdict.passed
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert (verdict.count_basis, verdict.count_unattested) == ("qualified_route", 1)
    assert verdict.unverifiable_count >= 1
    for reason in reasons:
        assert reason in verdict.reason_codes


def _count_key() -> str:
    _, ledger = count_ledger(readings=None, tags=("en",))
    (key,) = (
        f"r{index}"
        for index, item in enumerate(ledger.requirements)
        if item.kind is RequirementKind.COUNT
    )
    return key


def test_verifier_status_keeps_the_verifiers_status_and_labels_the_basis() -> None:
    gate = GenerationCountGate("verifier_status", "none", attesting_providers=("local",))
    verdict, _ = _verdict(gate)
    assert verdict.passed and verdict.count_basis == "verifier_status_unqualified"
    # Decision 940: the application compares the counted 3 with the checked 2; no answer is read.
    violated, _ = _verdict(gate, observed=3)
    assert not violated.passed and violated.violated_count == 1


def test_a_violated_count_stays_violated_under_any_gate() -> None:
    _, report = _verdict(None)
    gate = GenerationCountGate(
        "qualified_route", "vlm", _generation_route(report), attesting_providers=("local",)
    )
    verdict, _ = _verdict(gate, observed=3)
    assert not verdict.passed and verdict.violated_count == 1 and verdict.count_unattested == 0


@pytest.mark.parametrize(
    "arguments",
    [
        {"enforcement": "off", "route": "vlm"},
        {"enforcement": "verifier_status", "route": "openai"},
        {"enforcement": "qualified_route", "route": "none", "qualification": "forged"},
        {"enforcement": "qualified_route", "route": "vlm", "attesting_providers": ["local"]},
        {"enforcement": "qualified_route", "route": "vlm", "attesting_providers": None},
        {"enforcement": "qualified_route", "route": "vlm", "attesting_providers": (1,)},
    ],
)
def test_the_gate_is_validated(arguments: dict[str, Any]) -> None:
    if arguments.get("qualification") == "forged":
        _, report = _verdict(None)
        arguments = arguments | {"qualification": _generation_route(report)}
    with pytest.raises(GenerationAcceptanceError, match="count_gate_invalid"):
        GenerationCountGate(**({"attesting_providers": ()} | arguments))


def test_the_attesting_list_has_no_default_so_an_omitted_list_cannot_attest() -> None:
    # R1 P3: ``None`` used to mean "unrestricted" (fail open); the field is now required.
    with pytest.raises(TypeError, match="attesting_providers"):
        GenerationCountGate("qualified_route", "vlm")  # type: ignore[call-arg]
    assert CLOSED_COUNT_GATE.attesting_providers == ()


def test_a_verdict_never_claims_an_unattested_count_without_its_basis() -> None:
    import dataclasses

    verdict, _ = _verdict(None)
    with pytest.raises(GenerationAcceptanceError, match="verdict_counts_invalid"):
        dataclasses.replace(verdict, count_basis="verifier_status_unqualified")
    with pytest.raises(GenerationAcceptanceError, match="verdict_counts_invalid"):
        dataclasses.replace(verdict, count_basis="trusted")  # type: ignore[arg-type]


def test_edit_attestation_is_isolated_from_generation(project_tmp: Path) -> None:
    settings = bound_settings(dev(), project_tmp)
    resolved = resolve_runtime_settings(settings, project_tmp)
    gate = generation_count_gate(resolved)
    assert gate.qualification is None and gate.route == "vlm"
    assert gate.enforcement == "qualified_route"
    block_now = settings.count_verification
    assert block_now is not None and block_now.qualification is not None
    (project_tmp / str(block_now.qualification.report_path)).write_text("{}", encoding="utf-8")
    with pytest.raises(CountQualificationError):
        verified_route(settings, ProjectPaths(project_tmp))
    assert generation_count_gate(resolved).qualification is None


# --- method labels (decision 305.4) ----------------------------------------------------------


def test_an_agreement_route_is_labelled_with_its_members() -> None:
    settings = with_block(
        load_runtime_settings(CLAUDE_PROFILE, ROOT).settings,
        route="agreement",
        agreement={"members": ["vlm", "claude"]},
        claude=CLAUDE,
    )
    labels = method_labels(settings)
    assert labels["count_route"] == "agreement(vlm+claude):qualify_only"
    assert labels["relative_count"] == "cross_check:sam"
    assert method_labels(with_block(dev(), **ROUTE_NONE))["count_route"] == "none"


def test_a_claude_edit_reader_cannot_attest_generation() -> None:
    # Decision 309 (slice 2b): the claude qualification measured the SOURCE + CANDIDATE edit
    # shape; a generation row is read by the generation verifier, never by the claude counter,
    # so no claude qualification admits it, even one naming the generation revision.
    _, report = _verdict(None)

    gate = GenerationCountGate(
        "qualified_route",
        "claude",
        _generation_route(
            report,
            route_kind="claude",
            provider_id="claude-api",
            model_id="claude-haiku-5-5",
            flow="edit",
        ),
        attesting_providers=("local", "claude"),
    )
    verdict, _ = _verdict(gate)
    assert not verdict.passed
    assert verdict.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert (verdict.count_basis, verdict.count_unattested) == ("qualified_route", 1)

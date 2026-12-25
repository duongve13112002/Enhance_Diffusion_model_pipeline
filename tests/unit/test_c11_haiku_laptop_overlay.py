"""C11 authority from Haiku for the laptop 8 GB generation flow (decision 706; R-261).

``configs/overlays/c11-haiku-laptop-gen.example.yaml`` lists the Haiku 5.5 identity as authority,
bound to the tracked byte-identical copy of the 691 report, makes Haiku the primary planner and the
second reader, and opens its own 300-call ledger window. Everything here is CPU only: composed
dictionaries, file hashes and labelled doubles (planner replies, the Claude client); no provider
call, no network, no report is produced. The ledger doubles are never live evidence.

Invariants (fail closed): the entry loads only as the chain's primary producer; the report bytes
must hash to the pinned digest, so one changed byte refuses the profile; a composition that loads
either lists exactly this identity or is refused with a named cause; a request without the cloud
permission never reaches Claude and never falls back to the local model.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import hashlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.config import RuntimeSettings
from image_correction.generation_keywords import (
    admitted,
    extract_generation_keywords,
    polarity_decisions,
)
from image_correction.generation_retrieval import keyword_gate
from image_correction.language_fields import LanguageFieldsAuthorityError, verify_authority_entries
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerServiceDecision,
    RequirementPlannerService,
)
from image_correction.vast_flow_profile import merge_overlay
from tests.config_factories import make_requirement_planner_service
from tests.support.generation_polarity import with_test_authority
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_generation_polarity_per_item import _ledger
from tests.unit.test_generation_retrieval import retrieval_settings
from tests.unit.test_requirement_planner import invocation

ROOT = Path(__file__).resolve().parents[2]
# The project root that holds the tracked copy of the report (a scratch root in a mutant run).
AUTHORITY_ROOT = ROOT
CONFIGS = "configs"
BASE = f"{CONFIGS}/evaluation/r3-gen-8gb.example.yaml"
EDIT_BASE = f"{CONFIGS}/evaluation/r3-gen-8gb-correction.example.yaml"
GEN_FLOW = f"{CONFIGS}/overlays/demo-8gb-generation-flow.yaml"
EDIT_FLOW = f"{CONFIGS}/overlays/demo-8gb-edit-flow.yaml"
OVERLAY = f"{CONFIGS}/overlays/c11-haiku-laptop-gen.example.yaml"

# Artifact-bound: the tracked copy of the 691 Haiku report, byte-identical to
# runs/lmf691-haiku/20261124T070033Z/lmf1-report.json (measured at copy time).
REPORT_PATH = f"{CONFIGS}/authority/lmf691-haiku-20261124T070033Z.json"
REPORT_SHA256 = "405d7c925d18dc446e94d51774deb3b6920b283a1bfadb4cf8584280427e2b40"
REPORT_BYTES = 467_028
HAIKU = ("claude", "claude-haiku-5-5")
LOCAL = ("local", "qwen35-2b")
CAUSE = "not the planner backend's producer"
MERGED_WRITER_AUTHORITY_CAUSE = (
    r"authority lists claude/claude-haiku-5-5, which is not the planner backend's producer "
    r"\(planner backend: local/qwen35-2b;"
)
# Window arithmetic: 100 jobs x (2 planner calls (1 + 1 repair) + 1 reader call) = 300.
WINDOW = "c11-haiku-laptop"
WINDOW_TOTAL, PLANNER_LIMIT, READER_LIMIT = 300, 200, 100


def _yaml(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _composed(base: str = BASE, overlays: tuple[str, ...] = (GEN_FLOW, OVERLAY)) -> dict[str, Any]:
    document = _yaml(base)
    for name in overlays:
        merge_overlay(document, copy.deepcopy(_yaml(name)))
    return document


def _fields(data: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = data["requirement_planner"]["language_fields"]
    return fields


def _ledger_section(data: dict[str, Any]) -> dict[str, Any]:
    section: dict[str, Any] = data["claude"]["ledger"]
    return section


def _load(data: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(data)


# The digest and identity logic is tested on the same bytes under an approved ``runs/`` path (a
# scratch root), so these tests do not depend on where the tracked copy lives; the overlay's own
# path is verified by the ``..._for_the_tracked_copy`` test below.
COPY_PATH = "runs/c11-haiku-laptop-report-copy.json"


def _entry(
    sha: str = REPORT_SHA256, model: str = HAIKU[1], path: str = COPY_PATH
) -> tuple[str, str, str, str]:
    return (HAIKU[0], model, path, sha)


def _verify(root: Path, entries: list[tuple[str, str, str, str]]) -> tuple[tuple[str, str], ...]:
    return verify_authority_entries(
        entries, ProjectPaths(root), local_artifacts=None, gemini_client_pin=None
    )


def test_the_overlay_loads_with_the_haiku_authority_and_the_primary_chain() -> None:
    settings_ = _load(_composed())
    planner = settings_.requirement_planner
    assert planner is not None
    assert [(a.provider_id, a.model) for a in planner.language_fields.authority] == [HAIKU]
    entry = planner.language_fields.authority[0]
    assert (entry.report_path, entry.report_sha256) == (REPORT_PATH, REPORT_SHA256)
    assert planner.planner_provider_id == "claude"
    fields = planner.language_fields
    assert fields.mode == "required"
    assert fields.mixed_span_repair_max_calls == 0
    reader = fields.reviewed_second_reader
    assert (reader.mode, reader.provider_id, reader.max_calls_per_job) == ("judge", "claude", 1)
    assert settings_.claude is not None
    roles = settings_.claude.roles
    assert (roles.planner_primary.enabled, roles.planner_primary.repair_attempts) == (True, 1)
    assert roles.reader.enabled is True
    assert settings_.claude.escalation.enabled is False
    assert settings_.policy.allow_cloud is True
    assert settings_.generation_pipeline is not None
    assert settings_.generation_pipeline.retrieval.mode == "auto"
    assert settings_.merged_vlm is not None
    assert settings_.merged_vlm.mode == "off"


def test_the_window_is_its_own_and_its_roles_fit_the_total() -> None:
    ledger = _ledger_section(_composed())
    assert Path(ledger["path"]).stem == WINDOW
    assert ledger["max_successful_calls"] == WINDOW_TOTAL
    limits = ledger["role_limits"]
    assert (limits["planner"], limits["reader"]) == (PLANNER_LIMIT, READER_LIMIT)
    assert (limits["audit"], limits["verification"]) == (0, 0)
    # The loader does not sum the roles, so the overlay's own arithmetic is pinned here.
    assert sum(limits.values()) <= ledger["max_successful_calls"]
    assert PLANNER_LIMIT == 2 * READER_LIMIT
    # Never the 691 measurement window or the shared 649 window.
    assert "lmf691-haiku" not in Path(ledger["path"]).name
    assert "store-transfer-649" not in str(ledger)
    assert "lmf691-haiku" not in _composed()["claude"]["evidence_directory"]


def test_the_overlay_text_names_the_tracked_copy_and_its_digest() -> None:
    entry = _fields(_yaml(OVERLAY))["authority"]
    assert entry == [
        {
            "provider_id": HAIKU[0],
            "model": HAIKU[1],
            "report_path": REPORT_PATH,
            "report_sha256": REPORT_SHA256,
        }
    ]


def test_the_tracked_report_copy_is_the_measured_691_report() -> None:
    data = (AUTHORITY_ROOT / REPORT_PATH).read_bytes()
    assert len(data) == REPORT_BYTES
    assert hashlib.sha256(data).hexdigest() == REPORT_SHA256


def test_verify_authority_entries_returns_the_haiku_identity_for_the_tracked_copy() -> None:
    assert _verify(AUTHORITY_ROOT, [_entry(path=REPORT_PATH)]) == (HAIKU,)


# The report-path policy (``ProjectPaths.resolve_authority_report``): the approved top-level
# directories plus ``configs/authority`` only.


def _put(root: Path, relative: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"{}")


def test_a_report_under_configs_authority_is_accepted(tmp_path: Path) -> None:
    _put(tmp_path, "configs/authority/report.json")
    paths = ProjectPaths(tmp_path)
    assert (
        paths.resolve_authority_report("configs/authority/report.json", require_exists=True)
        == (tmp_path / "configs/authority/report.json").resolve()
    )
    # An approved directory stays accepted, as before.
    _put(tmp_path, "runs/report.json")
    paths.resolve_authority_report("runs/report.json", require_exists=True)


@pytest.mark.parametrize(
    "relative",
    [
        "configs/report.json",
        "configs/other/report.json",
        "configs/authority-other/report.json",
        "configs/authority",
        "src/report.json",
        "tests/report.json",
    ],
)
def test_a_report_elsewhere_in_configs_or_the_project_is_refused(
    tmp_path: Path, relative: str
) -> None:
    _put(tmp_path, relative)
    paths = ProjectPaths(tmp_path)
    with pytest.raises(ProjectPathError, match="approved project directory or configs/authority"):
        paths.resolve_authority_report(relative, require_exists=True)
    # The composition path reports the same refusal as an unreadable report.
    with pytest.raises(LanguageFieldsAuthorityError, match="not readable"):
        _verify(tmp_path, [_entry(path=relative)])


@pytest.mark.parametrize(
    "candidate", ["configs/authority/../other/report.json", "../report.json", "C:/report.json"]
)
def test_traversal_and_a_foreign_drive_are_refused(tmp_path: Path, candidate: str) -> None:
    # Same containment checks as ``ProjectPaths.resolve``: refused before any path policy.
    with pytest.raises(ProjectPathError):
        ProjectPaths(tmp_path).resolve_authority_report(candidate)


# A link or junction is judged by its RESOLVED target, not by the path that names it:
# ``resolve_authority_report`` calls ``resolve`` (which follows links and proves the target stays
# inside the root) and then applies the directory policy to that target. So a link placed in
# ``configs/authority`` whose target is ``configs/other/...`` is refused, and so is a link in
# ``runs`` that points there; one that points into ``runs`` or ``configs/authority`` is judged as
# the real file. No link fixture is built here (a junction needs privileges the default suite
# does not assume); the case rests on this reading of the function (unmeasured by a test).


def test_verify_authority_entries_returns_the_haiku_identity_for_the_same_bytes(
    tmp_path: Path,
) -> None:
    _copy_into(tmp_path, (AUTHORITY_ROOT / REPORT_PATH).read_bytes())
    assert _verify(tmp_path, [_entry()]) == (HAIKU,)


def _copy_into(root: Path, data: bytes) -> None:
    target = root / COPY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def test_a_copy_that_differs_by_one_byte_is_refused(tmp_path: Path) -> None:
    original = (AUTHORITY_ROOT / REPORT_PATH).read_bytes()
    _copy_into(tmp_path, original)
    assert _verify(tmp_path, [_entry()]) == (HAIKU,)
    for position in (0, len(original) // 2, len(original) - 1):
        changed = bytearray(original)
        changed[position] ^= 0x01
        _copy_into(tmp_path, bytes(changed))
        with pytest.raises(LanguageFieldsAuthorityError, match="differs from its pinned sha256"):
            _verify(tmp_path, [_entry()])
    for altered in (original[:-1], original + b"\n", b""):
        _copy_into(tmp_path, altered)
        with pytest.raises(LanguageFieldsAuthorityError, match="differs from its pinned sha256"):
            _verify(tmp_path, [_entry()])


@settings(max_examples=25, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(position=st.integers(min_value=0, max_value=REPORT_BYTES - 1), mask=st.integers(1, 255))
def test_property_any_single_byte_change_is_refused(
    tmp_path: Path, position: int, mask: int
) -> None:
    changed = bytearray((AUTHORITY_ROOT / REPORT_PATH).read_bytes())
    changed[position] ^= mask
    _copy_into(tmp_path, bytes(changed))
    with pytest.raises(LanguageFieldsAuthorityError, match="differs from its pinned sha256"):
        _verify(tmp_path, [_entry()])


def test_a_wrong_digest_a_missing_file_and_another_identity_are_refused(tmp_path: Path) -> None:
    wrong = REPORT_SHA256[:-1] + ("0" if REPORT_SHA256[-1] != "0" else "1")
    with pytest.raises(LanguageFieldsAuthorityError, match="not readable"):
        _verify(tmp_path, [_entry()])
    _copy_into(tmp_path, (AUTHORITY_ROOT / REPORT_PATH).read_bytes())
    with pytest.raises(LanguageFieldsAuthorityError, match="differs from its pinned sha256"):
        _verify(tmp_path, [_entry(sha=wrong)])
    with pytest.raises(LanguageFieldsAuthorityError, match="not a passing LMF-1 report"):
        _verify(tmp_path, [_entry(model="claude-other-model")])


def test_a_local_planner_backend_is_refused_at_load_by_the_producer_check() -> None:
    # Rebinding the planner to the local backend leaves the Haiku authority entry naming a
    # producer that never writes a ledger.
    data = _composed()
    data["vlm_role_backends"]["edit_planner"] = "local_vlm"
    data["requirement_planner"].update(
        planner_provider_id="local", local_attempts=2, gemini_planner=None
    )
    data["claude"]["roles"]["planner_primary"].update(
        enabled=False, repair_attempts=0, max_fresh_attempts_after_safety_block=0
    )
    with pytest.raises(ValidationError, match=CAUSE) as caught:
        _load(data)
    assert f"planner backend: {LOCAL[0]}/{LOCAL[1]}" in str(caught.value)


def test_a_planner_chain_or_escalation_switch_is_refused_at_load() -> None:
    # Decision 1011: the chain, the Gemini fallback and the escalation planner role are retired.
    data = _composed()
    data["requirement_planner"]["chain"] = [
        {"member": "local_vlm", "attempts": 2},
        {"member": "claude_escalation"},
    ]
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        _load(data)
    data = _composed()
    data["claude"]["escalation"]["roles"]["planner"] = {"enabled": True}
    with pytest.raises(ValidationError):
        _load(data)


# A CPU double of a ledger: one prompt, two affirmative entities, the labelled planner record.
TEXT = "A cat, a lamp"


def _attempt(identity: tuple[str, str], attempt: PlannerAttemptKind) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id=identity[0],
        model_id=identity[1],
        attempt=attempt,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="a" * 64,
    )


def _with_attempts(
    ledger: RequirementLedger, *attempts: PlannerAttemptEvidence
) -> RequirementLedger:
    return ledger.model_copy(update={"planner_attempts": attempts})


def _requested(ledger: RequirementLedger, original: Any) -> list[str]:
    planner = _load(_composed()).requirement_planner
    assert planner is not None
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=planner,
        gate=keyword_gate(retrieval_settings()),
        max_keywords=8,
    )
    return [item.query for item in extraction.candidates if item.status == "request"]


def test_a_ledger_made_wholly_by_haiku_admits_a_keyword_and_a_mixed_one_admits_none() -> None:
    envelope, base = _ledger(TEXT, [("entity", "A cat", None), ("entity", "a lamp", None)])
    haiku = _attempt(HAIKU, PlannerAttemptKind.NORMAL)
    local = _attempt(LOCAL, PlannerAttemptKind.NORMAL)
    repair = _attempt(HAIKU, PlannerAttemptKind.REPAIR)
    planner = _load(_composed()).requirement_planner
    assert planner is not None

    wholly = _with_attempts(base, haiku, repair)
    assert len(_requested(wholly, envelope)) >= 1
    decisions = polarity_decisions(wholly, envelope, planner)
    assert decisions and all(admitted(item, "affirmed") for item in decisions.values())
    # The second reader stays required: planner authority alone admits nothing.
    assert not any(admitted(item, "negated") or admitted(item, None) for item in decisions.values())

    one_local_attempt = _with_attempts(base, local, haiku)
    assert _requested(one_local_attempt, envelope) == []
    mixed = polarity_decisions(one_local_attempt, envelope, planner)
    assert not any(admitted(item, "affirmed") for item in mixed.values())
    # A local-only ledger is not the listed identity either.
    assert _requested(_with_attempts(base, local), envelope) == []


# Overrides (a changed value loads and takes effect) and refusals (every key is checked).


def _set(path: tuple[str | int, ...], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        node: Any = data
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _drop(path: tuple[str | int, ...]) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        node: Any = data
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return apply


def test_a_window_total_of_299_loads_and_is_the_value_the_settings_carry() -> None:
    data = _composed()
    _set(("claude", "ledger", "max_successful_calls"), 299)(data)
    _set(("claude", "ledger", "role_limits", "reader"), 99)(data)
    settings_ = _load(data)
    assert settings_.claude is not None
    assert settings_.claude.ledger.max_successful_calls == 299
    assert settings_.claude.ledger.role_limits.reader == 99


def test_a_second_reader_cap_of_2_loads() -> None:
    data = _composed()
    _set(
        ("requirement_planner", "language_fields", "reviewed_second_reader", "max_calls_per_job"), 2
    )(data)
    settings_ = _load(data)
    assert settings_.requirement_planner is not None
    reader = settings_.requirement_planner.language_fields.reviewed_second_reader
    assert reader.max_calls_per_job == 2


REFUSALS: list[tuple[str, Callable[[dict[str, Any]], None], str]] = [
    (
        "window_total_0",
        _set(("claude", "ledger", "max_successful_calls"), 0),
        "greater than or equal to 1",
    ),
    (
        "window_total_missing",
        _drop(("claude", "ledger", "max_successful_calls")),
        "declare every setting",
    ),
    ("window_path_missing", _drop(("claude", "ledger", "path")), "declare every setting"),
    ("window_missing", _drop(("claude", "ledger")), "declare every setting"),
    ("role_limits_missing", _drop(("claude", "ledger", "role_limits")), "declare every setting"),
    (
        "reader_limit_missing",
        _drop(("claude", "ledger", "role_limits", "reader")),
        "declare every setting",
    ),
    (
        "reader_limit_0_with_reader_on",
        _set(("claude", "ledger", "role_limits", "reader"), 0),
        "role_limits.reader is not 0",
    ),
    (
        "planner_limit_0",
        _set(("claude", "ledger", "role_limits", "planner"), 0),
        "planner role is enabled",
    ),
    (
        "reader_role_off",
        _set(("claude", "roles", "reader", "enabled"), False),
        "role_limits.reader is not 0",
    ),
    (
        "primary_off_with_repair",
        _set(("claude", "roles", "planner_primary", "enabled"), False),
        "needs the primary planner role",
    ),
    (
        "sha_short",
        _set(("requirement_planner", "language_fields", "authority", 0, "report_sha256"), "abc"),
        "at least 64 characters",
    ),
    (
        "sha_missing",
        _drop(("requirement_planner", "language_fields", "authority", 0, "report_sha256")),
        "must declare every field",
    ),
    (
        "path_absolute",
        _set(
            ("requirement_planner", "language_fields", "authority", 0, "report_path"), "C:/x.json"
        ),
        "relative .json path",
    ),
    (
        "path_parent",
        _set(
            ("requirement_planner", "language_fields", "authority", 0, "report_path"), "../x.json"
        ),
        "relative .json path",
    ),
    (
        "no_entry",
        _set(("requirement_planner", "language_fields", "authority"), []),
        "can never admit a keyword",
    ),
    (
        "fields_off",
        _set(("requirement_planner", "language_fields", "mode"), "off"),
        "required under mode required and refused under mode off",
    ),
    (
        "reader_cap_0",
        _set(
            (
                "requirement_planner",
                "language_fields",
                "reviewed_second_reader",
                "max_calls_per_job",
            ),
            0,
        ),
        "greater than or equal to 1",
    ),
    (
        "reader_cap_missing",
        _drop(
            (
                "requirement_planner",
                "language_fields",
                "reviewed_second_reader",
                "max_calls_per_job",
            )
        ),
        "required under mode judge",
    ),
    (
        "split_budget_above_reader_cap",
        _set(("requirement_planner", "language_fields", "mixed_span_repair_max_calls"), 1),
        "at least 2",
    ),
    (
        "merged_vlm_on",
        _set(("merged_vlm", "mode"), "on"),
        MERGED_WRITER_AUTHORITY_CAUSE,
    ),
    (
        "allow_cloud_false",
        _set(("policy", "allow_cloud"), False),
        "Claude requires policy.allow_cloud",
    ),
]


@pytest.mark.parametrize(
    ("edit", "match"), [item[1:] for item in REFUSALS], ids=[i[0] for i in REFUSALS]
)
def test_a_missing_or_invalid_value_is_refused_with_its_cause(
    edit: Callable[[dict[str, Any]], None], match: str
) -> None:
    data = _composed()
    edit(data)
    with pytest.raises(ValidationError, match=match):
        _load(data)


def test_merged_vlm_still_refuses_a_cloud_planner_with_matching_writer_authority() -> None:
    data = _composed()
    data["merged_vlm"]["mode"] = "on"
    # Even with the actual merged writer listed (a test-only authority), the cloud planner
    # remains incompatible with the merged mode.
    with_test_authority(data)
    with pytest.raises(ValidationError, match=r"merged_vlm\.mode on replaces the planner call"):
        _load(data)


def test_the_listing_twice_is_refused() -> None:
    data = _composed()
    authority = _fields(data)["authority"]
    authority.append(copy.deepcopy(authority[0]))
    with pytest.raises(ValidationError, match="repeats an identity"):
        _load(data)


# A request without the cloud permission: no Claude call and no local fallback.


class _ClientDouble:
    """A labelled stand-in of the Claude stage client; any call fails the test."""

    def __init__(self, claude: Any) -> None:
        self.settings = claude
        self.calls = 0

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        raise AssertionError("the Claude client must not be called without the cloud permission")


def test_a_request_without_the_cloud_permission_never_reaches_claude_or_the_local_model() -> None:
    claude = _load(_composed()).claude
    assert claude is not None
    client = _ClientDouble(claude)
    provider = ClaudeRequirementPlannerProvider(client)  # type: ignore[arg-type]
    service: RequirementPlannerService = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=claude.roles.planner_primary.repair_attempts,
        max_attempts=4,
    )
    result = asyncio.run(service.plan(invocation(allow_cloud=False)))
    assert client.calls == 0
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.ledger.status is LedgerStatus.NEEDS_REVIEW
    # Every recorded attempt (if any) is the Claude identity: no local attempt ever exists.
    assert {(a.provider_id, a.model_id) for a in result.ledger.planner_attempts} <= {HAIKU}
    with pytest.raises(PlannerProviderError):
        asyncio.run(
            provider.complete(
                invocation=invocation(allow_cloud=False),
                prompt=SimpleNamespace(),  # type: ignore[arg-type]
                attempt=PlannerAttemptKind.NORMAL,
            )
        )
    assert client.calls == 0


# Edit compositions stay refused (decisions 697, 706).


@pytest.mark.parametrize("overlays", [(OVERLAY,), (EDIT_FLOW, OVERLAY)], ids=["alone", "edit_flow"])
def test_the_overlay_on_the_edit_profile_without_the_generation_flow_is_refused(
    overlays: tuple[str, ...],
) -> None:
    # The overlay turns generation retrieval on; without the generation flow's knowledge client
    # the edit profile has none, and the load names that.
    with pytest.raises(ValidationError, match="requires the knowledge client block"):
        _load(_composed(EDIT_BASE, overlays))


EDIT_CAUSE = "admits a keyword on the planner's checked item alone"


@pytest.mark.parametrize(
    "overlays",
    [(EDIT_FLOW, GEN_FLOW, OVERLAY), (GEN_FLOW, EDIT_FLOW, OVERLAY)],
    ids=["edit_first", "generation_first"],
)
def test_edit_auto_references_on_the_ledger_judgement_are_refused_with_the_haiku_entry(
    overlays: tuple[str, ...],
) -> None:
    # Decisions 697, 706: the planner-alone role admitted 1 of 69 excluded entities in the 691 run.
    with pytest.raises(ValidationError, match=EDIT_CAUSE):
        _load(_composed(EDIT_BASE, overlays))


def test_the_edit_refusal_covers_any_listed_authority_not_only_haiku() -> None:
    data = _composed(EDIT_BASE, (EDIT_FLOW,))
    _fields(data)["authority"] = [
        {
            "provider_id": LOCAL[0],
            "model": LOCAL[1],
            "report_path": "runs/double.json",
            "report_sha256": "0" * 64,
        }
    ]
    fields = _fields(data)
    fields.update(mode="required", mixed_span_repair_max_calls=0)
    fields["mixed_span_repair_timeout_seconds"] = 30.0
    fields["mixed_span_repair_max_split_items"] = 64
    with pytest.raises(ValidationError, match=EDIT_CAUSE):
        _load(data)


def test_the_edit_refusal_leaves_the_vlm_judge_and_the_generation_flow_alone() -> None:
    # The vlm judge decides the clause itself, so the listed entry is not the only admission.
    data = _composed(EDIT_BASE, (EDIT_FLOW, GEN_FLOW, OVERLAY))
    data["correction"]["references"]["negation_judgement"] = {"mode": "vlm", "timeout_seconds": 30}
    try:
        _load(data)
    except ValidationError as error:
        assert EDIT_CAUSE not in str(error)
    # The refusal is about a LISTED entry only: the labelled frozen-bundle reuse (decision 683)
    # with no authority at all stays loadable.
    reuse = _composed(EDIT_BASE, (EDIT_FLOW,))
    reuse["correction"]["references"]["frozen_reuse_unproven_negation"] = "allow"
    # The edit flow's merged step wants the local-only chain of the store-reader composition.
    reuse["merged_vlm"]["mode"] = "off"
    assert _fields(reuse)["authority"] == []
    _load(reuse)
    # With the edit references off the entry reaches no edit path: the composition loads.
    loaded = _load(_composed(EDIT_BASE, (GEN_FLOW, OVERLAY)))
    assert loaded.correction is not None and loaded.correction.references is not None
    assert loaded.correction.references.mode == "off"


# Class sweep: every committed full profile composed with the overlay, alone and after the
# generation flow, either loads exactly this authority or is refused with a named cause.


@functools.cache
def _full_profiles() -> tuple[str, ...]:
    found: list[str] = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        relative = path.relative_to(ROOT).as_posix()
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "schema_version" not in data:
            continue
        try:
            RuntimeSettings.model_validate(data)
        except ValidationError:
            continue
        found.append(relative)
    return tuple(found)


def _outcome(base: str, overlays: tuple[str, ...]) -> str:
    try:
        loaded = _load(_composed(base, overlays))
    except ValidationError as error:
        message = str(error)
        assert message.strip(), (base, overlays)
        return "refused"
    planner = loaded.requirement_planner
    assert planner is not None, (base, overlays)
    listed = [(a.provider_id, a.model) for a in planner.language_fields.authority]
    assert listed == [HAIKU], (base, overlays, listed)
    assert planner.planner_provider_id == "claude", (base, overlays)
    return "loaded"


# Measured at build time (54 full runtime profiles; see the task file): the profiles that compose
# with the overlay. Alone it loads on none (every one lacks the generation flow's sections or its
# knowledge client). After the generation flow it loads on three; the edit base keeps
# ``correction.references.mode: off`` there, so the edit path admits nothing from this entry.
SWEEP_LOADED: dict[tuple[str, ...], frozenset[str]] = {
    (OVERLAY,): frozenset(),
    (GEN_FLOW, OVERLAY): frozenset({BASE, EDIT_BASE, f"{CONFIGS}/dev.yaml"}),
}


def test_every_committed_profile_with_the_overlay_loads_this_authority_or_is_refused() -> None:
    profiles = _full_profiles()
    assert BASE in profiles and EDIT_BASE in profiles
    for overlays, expected in SWEEP_LOADED.items():
        loaded = {base for base in profiles if _outcome(base, overlays) == "loaded"}
        assert loaded == expected, (overlays, sorted(loaded ^ expected))


def test_the_committed_profiles_still_list_no_authority_entry() -> None:
    for relative in _full_profiles():
        data = _yaml(relative)
        planner = data.get("requirement_planner") or {}
        assert not (planner.get("language_fields") or {}).get("authority"), relative

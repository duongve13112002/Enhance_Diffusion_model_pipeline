"""R3-VLM-NEUTRAL R0: which verifier provider may attest is a closed allowlist.

Fail-closed invariant under test: a verifier report attests (or is even bound) only when its
provider id is exactly one the allowlist names AND names ``may_attest``; any other value, spelling,
type or ``None`` has no rule, composes no verifier, binds no report and attests nothing. CPU only,
labelled doubles, no socket (``no_network``), nothing here is live evidence.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.claude_settings import CLAUDE_PROVIDER_ID
from image_correction.config import ResolvedRuntimeSettings, resolve_runtime_settings
from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    GenerationCountGate,
    _count_row_attested,
    judge_candidate,
)
from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import (
    build_production_stages,
    generation_count_gate,
)
from image_correction.verifier_attestation import (
    VERIFIER_PROVIDER_RULES,
    UnknownVerifierProviderError,
    VerifierProviderRule,
    require_verifier_provider,
    verifier_may_attest,
    verifier_provider_rule,
)
from image_correction.visual_verifier import VisualVerifier, VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_generation_verifier_select import (
    composed,
    load,
    no_merged_step,  # noqa: F401
    overlay_payload,
    requirement_runtime_of,
    verifier_payload,
)

pytestmark = pytest.mark.usefixtures("no_network")

# Spellings and types that must never reach a rule: case, whitespace, separators, other family
# names, homoglyphs (Cyrillic e, full-width letters), control characters, empty text.
UNNAMED = [
    "",
    "Qwen",
    "QWEN",
    " qwen",
    "qwen ",
    "qwen\n",
    "qwen\x00",
    "qw" + chr(0x435) + "n",  # Cyrillic small ie
    "".join(chr(0xFF00 + ord(letter) - 0x20) for letter in "qwen"),  # full-width letters
    "claude",
    "Claude-API",
    "claude_api",
    "claude-api ",
    "claude-api\x00",
    "claude-ap" + chr(0x131),  # dotless i
    "gemini",
    "local",
    "openai-compatible",
    "vlm-role",
    "codex",
]
NOT_TEXT: list[Any] = [None, 0, 1.5, True, b"qwen", ("qwen",), ["qwen"], object()]


class _EqualStr(str):
    """A ``str`` subclass that compares and hashes like ``qwen`` (it must still be refused)."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return other == "qwen"

    def __hash__(self) -> int:
        return hash("qwen")


# --- the table ------------------------------------------------------------------------------


def test_the_table_is_the_decision_309_state_and_cannot_be_edited() -> None:
    assert set(VERIFIER_PROVIDER_RULES) == {"qwen", "claude-api"}
    assert CLAUDE_PROVIDER_ID == "claude-api"
    assert VERIFIER_PROVIDER_RULES["qwen"] == VerifierProviderRule(True, False, "qwen_live")
    assert VERIFIER_PROVIDER_RULES["claude-api"] == VerifierProviderRule(False, True, "claude_live")
    assert isinstance(VERIFIER_PROVIDER_RULES, MappingProxyType)
    with pytest.raises(TypeError):
        VERIFIER_PROVIDER_RULES["gemini"] = VerifierProviderRule(True, False, "qwen_live")  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        VERIFIER_PROVIDER_RULES["claude-api"].may_attest = True


@pytest.mark.parametrize("provider", [*UNNAMED, *NOT_TEXT, _EqualStr("qwen")])
def test_an_unnamed_provider_has_no_rule_and_never_attests(provider: object) -> None:
    assert verifier_provider_rule(provider) is None
    assert verifier_may_attest(provider) is False
    with pytest.raises(UnknownVerifierProviderError):
        require_verifier_provider(provider)


def test_the_named_providers_follow_the_table() -> None:
    assert verifier_may_attest("qwen") is True
    assert verifier_may_attest("claude-api") is False
    assert require_verifier_provider("claude-api").cloud is True
    assert require_verifier_provider("qwen").cloud is False


@given(st.one_of(st.text(), st.none(), st.integers(), st.binary()))
def test_property_only_the_exact_names_have_a_rule_and_only_qwen_attests(value: object) -> None:
    assert (verifier_provider_rule(value) is not None) == (value in ("qwen", "claude-api"))
    assert verifier_may_attest(value) is (type(value) is str and value == "qwen")


# --- the production gate: the profile drives it through the table ---------------------------------


def _with_provider(resolved: ResolvedRuntimeSettings, provider: str) -> ResolvedRuntimeSettings:
    """A labelled double of drifted settings: ``model_copy`` skips the load-time validation that
    would refuse the value, which is exactly the state the run-time allowlist must also refuse."""

    verification = resolved.settings.verification.model_copy(update={"provider_id": provider})
    settings = resolved.settings.model_copy(update={"verification": verification})
    return dataclasses.replace(resolved, settings=settings)


@pytest.mark.parametrize("provider", [*UNNAMED, "claude-api"])
def test_the_production_gate_attests_nothing_for_any_provider_but_qwen(provider: str) -> None:
    resolved = resolve_runtime_settings(load(verifier_payload()), ROOT)
    assert generation_count_gate(_with_provider(resolved, provider)).verifier_may_attest is False


def test_the_production_gate_still_attests_for_qwen() -> None:
    resolved = resolve_runtime_settings(load(verifier_payload()), ROOT)
    assert generation_count_gate(_with_provider(resolved, "qwen")).verifier_may_attest is True


@pytest.mark.usefixtures("no_merged_step")
@pytest.mark.parametrize("provider", ["gemini", "Qwen", "claude", "local", ""])
def test_an_unnamed_provider_composes_no_verifier_and_never_the_local_qwen_one(
    project_tmp: Path, provider: str
) -> None:
    resolved, ledger = composed(project_tmp, overlay_payload(claude_verifier=False))

    with pytest.raises(StageFailureError) as raised:
        build_production_stages(
            _with_provider(resolved, provider), requirement_runtime=requirement_runtime_of(ledger)
        )

    assert raised.value.code == "verifier_provider_unsupported"


@pytest.mark.parametrize("provider", ["gemini", "qwen ", "claude"])
def test_the_load_time_validator_refuses_an_unnamed_provider(provider: str) -> None:
    raw = verifier_payload()
    raw["verification"]["provider_id"] = provider
    with pytest.raises(ValueError):
        load(raw)


# --- acceptance: a report of an unnamed provider is never bound and never attests ----------------


def _count_case() -> tuple[Any, Any, Any, Any, Any, str]:
    from tests.unit.generation_acceptance_doubles import (
        count_ledger,
        generation_candidate,
        make_report,
    )

    prompt, ledger = count_ledger()
    candidate = generation_candidate()
    report = make_report(ledger, candidate, original_prompt=prompt)
    count_ids = [item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT]
    assert count_ids
    row = next(item for item in report.payload.checks if item.requirement_id == count_ids[0])
    return prompt, ledger, candidate, report, row.count, count_ids[0]


def _route_of(report: Any, provider: str) -> Any:
    from tests.unit.test_count_routes import _generation_route

    return _generation_route(report, provider_id=provider)


def _drifted(report: Any, provider: str) -> Any:
    provenance = report.provenance.model_copy(update={"verifier_provider_id": provider})
    return report.model_copy(update={"provenance": provenance})


def test_a_qualified_local_report_attests_the_control_case() -> None:
    _, ledger, _, report, observation, row_id = _count_case()
    gate = GenerationCountGate("qualified_route", "vlm", _route_of(report, "qwen"))

    assert _count_row_attested(gate, ledger, row_id, observation, report.provenance) is True


@pytest.mark.parametrize("provider", ["gemini", "Qwen", "claude-api", "claude"])
def test_a_report_of_a_provider_that_may_not_attest_never_attests_even_under_a_matching_route(
    provider: str,
) -> None:
    _, ledger, _, report, observation, row_id = _count_case()
    # The qualification names this very provider and model, and the gate's own flag says "may
    # attest": only the allowlist stands between the report and an attestation.
    gate = GenerationCountGate("qualified_route", "vlm", _route_of(report, provider))
    provenance = _drifted(report, provider).provenance

    assert gate.verifier_may_attest is True
    assert _count_row_attested(gate, ledger, row_id, observation, provenance) is False


@pytest.mark.parametrize("provider", ["gemini", "Qwen", "claude", ""])
def test_a_report_of_an_unnamed_provider_is_refused_at_the_verdict_binding(provider: str) -> None:
    from tests.unit.generation_acceptance_doubles import JOB_ID

    _, ledger, candidate, report, _, _ = _count_case()
    gate = GenerationCountGate("qualified_route", "vlm", _route_of(report, "qwen"))

    verdict = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=gate
    )
    with pytest.raises(GenerationAcceptanceError, match="verification_provider_unknown"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=ledger,
            report=_drifted(report, provider),
            count_gate=gate,
        )
    assert verdict.verification is not None
    drifted = verdict.verification.model_copy(
        update={
            "provenance": verdict.verification.provenance.model_copy(
                update={"verifier_provider_id": provider}
            )
        }
    )
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(verdict, verification=drifted)


# --- the verifier itself --------------------------------------------------------------------------


def test_the_verifier_refuses_to_run_for_an_unnamed_provider() -> None:
    settings = SimpleNamespace(verifier_provider_id="gemini")
    # Labelled double: only the settings the method reads, no prompt files.
    verifier: Any = VisualVerifier.__new__(VisualVerifier)
    verifier._settings = settings

    with pytest.raises(VisualVerifierError) as raised:
        verifier._evidence_source()

    assert raised.value.code == "verification_provider_unsupported"
    settings.verifier_provider_id = "qwen"
    assert verifier._evidence_source() == "qwen_live"
    settings.verifier_provider_id = "claude-api"
    assert verifier._evidence_source() == "claude_live"

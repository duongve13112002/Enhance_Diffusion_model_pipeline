"""Who may attest an edit: the listed-provider check for every provider (decisions 457, 537, 130).

Fix round 1 of T-GEMINI-EDIT-VLM, finding F1 (P1) and its class: the profile list
``verification.attesting_providers`` was read only by the generation COUNT gate, so on the edit
path an unlisted verifier of any provider attested. The edit verifier of the correction pipeline
now carries the profile's verdict (``provider_attests``) and, when it is false, records the closed
reason ``verifier_not_listed`` before any call; the Gemini selection, which only ever verifies
edits, is also refused at load.

Fail-closed invariant under test: a verifier's verdict reaches the result only when its provider is
exactly a known id AND listed; any other spelling, type, list shape or omission means no call, an
unverified result and no other verifier in its place. CPU only, labelled doubles, no socket.
"""

from __future__ import annotations

import asyncio
import dataclasses
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.verifier_attestation import (
    VERIFIER_NOT_LISTED_REASON,
    VERIFIER_PROVIDER_RULES,
    UnlistedVerifierProviderError,
    require_listed_verifier,
    verifier_may_attest,
)
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    visual_pipeline_verifier_from_settings,
)
from image_correction.visual_verifier import VisualVerificationUnverifiedError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_count_routes import CLAUDE, CLAUDE_PROFILE, block, count_role_on
from tests.unit.test_gemini_edit_profiles import composed, edit_raw, load, refused, with_path

pytestmark = pytest.mark.usefixtures("no_network")

LISTING_REFUSAL = "must be listed in verification.attesting_providers"
KNOWN = tuple(VERIFIER_PROVIDER_RULES)


class _StrSubclass(str):
    __slots__ = ()


# --- the one check ---


def test_the_table_knows_exactly_the_three_providers_the_check_judges() -> None:
    assert set(KNOWN) == {"local", "claude", "gemini"}


@pytest.mark.parametrize("provider", KNOWN)
@pytest.mark.parametrize("attesting", [("gemini",), ("local",), ("claude",), ("local", "claude")])
def test_a_known_provider_attests_exactly_when_it_is_listed(
    provider: str, attesting: tuple[str, ...]
) -> None:
    assert verifier_may_attest(provider, attesting) is (provider in attesting)


@pytest.mark.parametrize("provider", KNOWN)
@pytest.mark.parametrize("attesting", [(), "gemini", None, 7, {"gemini": 1}])
def test_a_missing_or_malformed_list_attests_nothing(provider: str, attesting: Any) -> None:
    assert verifier_may_attest(provider, attesting) is False


def test_a_listed_provider_without_a_verifier_rule_attests_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Both conditions are required: the vocabulary may grow before a provider gets a rule.
    rules = {name: rule for name, rule in VERIFIER_PROVIDER_RULES.items() if name != "claude"}
    monkeypatch.setattr("image_correction.verifier_attestation.VERIFIER_PROVIDER_RULES", rules)
    assert verifier_may_attest("claude", ("local", "claude", "gemini")) is False
    assert verifier_may_attest("gemini", ("local", "claude", "gemini")) is True


@pytest.mark.parametrize(
    "provider",
    [
        "Gemini",
        " gemini",
        "gemini\n",
        "gemini\x00",
        "\u200bgemini",
        "gem\u0131ni",
        "\uff47emini",
        "gemini_vlm",
        "openai",
        "",
        None,
        5,
        _StrSubclass("gemini"),
    ],
)
def test_no_other_spelling_or_type_attests_even_when_every_known_id_is_listed(
    provider: Any,
) -> None:
    assert verifier_may_attest(provider, ("local", "claude", "gemini")) is False
    # An id with no rule is left to the older allowlist refusals, never judged here.
    require_listed_verifier(provider, ())


@given(
    provider=st.one_of(
        st.sampled_from([*KNOWN, "Gemini", "gemini ", "gemini_vlm", "openai", ""]),
        st.text(max_size=8),
    ),
    listed=st.lists(st.sampled_from([*KNOWN, "gemini_vlm", "openai"]), max_size=5),
    container=st.sampled_from([tuple, list, frozenset]),
)
def test_property_only_a_known_and_listed_provider_attests(
    provider: str, listed: list[str], container: Any
) -> None:
    attesting = container(listed)
    expected = provider in KNOWN and provider in listed
    assert verifier_may_attest(provider, attesting) is expected
    if provider in KNOWN and not expected:
        with pytest.raises(UnlistedVerifierProviderError, match=LISTING_REFUSAL):
            require_listed_verifier(provider, attesting)
    else:
        require_listed_verifier(provider, attesting)


# --- the loader: Gemini only verifies edits, so an unlisted one is refused ---


@pytest.mark.parametrize("attesting", [[], ["local"], ["claude"], ["local", "claude"]])
def test_a_gemini_verifier_the_profile_does_not_list_is_refused_at_load(
    attesting: list[str],
) -> None:
    refused(with_path(edit_raw(), "verification.attesting_providers", attesting), LISTING_REFUSAL)


@pytest.mark.parametrize("attesting", [["gemini"], ["local", "gemini"], ["gemini", "claude"]])
def test_a_listed_gemini_verifier_loads_with_each_list_the_profile_chooses(
    attesting: list[str],
) -> None:
    settings = load(with_path(edit_raw(), "verification.attesting_providers", attesting))
    assert settings.verification.attesting_providers == tuple(attesting)


def test_a_missing_attesting_list_is_still_refused_not_defaulted() -> None:
    raw = edit_raw()
    del raw["verification"]["attesting_providers"]
    with pytest.raises(Exception, match="attesting_providers"):
        load(raw)


def test_claude_and_local_profiles_without_a_listing_still_load_and_attest_nothing_on_edits() -> (
    None
):
    from tests.unit.test_edit_window_profiles import edit_window_raw

    # Decision 1011: a verifier role bound to a Claude backend the profile does not list is refused.
    with pytest.raises(Exception, match="vlm_backend_attest_unlisted"):
        load(edit_window_raw(attesting=["local"]))
    explicit = load(edit_window_raw())
    assert explicit.verification.attesting_providers == ("local", "claude")
    assert verifier_may_attest("claude", explicit.verification.attesting_providers) is True


def test_the_claude_edit_attest_overlay_changes_only_the_list_and_makes_the_approval_explicit() -> (
    None
):
    import yaml

    from tests.support.profile_identity_history import restore_pre_harness1_missed_samples
    from tests.unit.test_edit_window_profiles import edit_window_raw

    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/claude-edit-attest.example.yaml").read_text(encoding="utf-8")
    )
    raw = edit_window_raw(attesting=["local"])
    # A fragment never states the missed-sample limit (HARNESS-1): the merge keeps the base's.
    repeated = restore_pre_harness1_missed_samples({"qualification": dict(raw["qualification"])})
    assert overlay == {"verification": {"attesting_providers": ["local", "claude"]}, **repeated}
    with pytest.raises(Exception, match="vlm_backend_attest_unlisted"):
        load(raw)
    raw["verification"].update(overlay["verification"])
    from tests.support.vlm_backend_profiles import bind_used_roles

    after = load(bind_used_roles(raw))
    assert verifier_may_attest("claude", after.verification.attesting_providers) is True
    assert after.verification.attesting_providers == ("local", "claude")


@pytest.mark.parametrize(
    ("attesting", "listed"), [(["local"], False), ([], False), (["local", "claude"], True)]
)
def test_a_claude_count_counter_needs_claude_listed(attesting: list[str], listed: bool) -> None:
    from image_correction.config import RuntimeSettings, load_runtime_settings

    payload = load_runtime_settings(CLAUDE_PROFILE, ROOT).settings.model_dump(mode="python")
    payload["count_verification"] = block(route="claude", claude=CLAUDE)
    count_role_on(payload)
    # Decision 1011: the count role binds the Claude backend the count block names.
    from tests.support.vlm_backend_profiles import bind_role_to_cloud

    bind_role_to_cloud(payload, "count", "claude")
    payload["verification"]["attesting_providers"] = attesting
    if listed:
        assert RuntimeSettings.model_validate(payload).count_verification is not None
    else:
        with pytest.raises(Exception, match=r"claude listed in verification\.attesting_providers"):
            RuntimeSettings.model_validate(payload)


def test_an_unlisted_verifier_leaves_the_edit_needs_review_and_never_passes() -> None:
    from tests.unit.test_correction_pipeline import (
        NATIVE_ONLY_PRESERVATION,
        CorrectionPipeline,
        PipelineStatus,
        editor_result,
        pipeline_input,
        technical_report,
    )

    unlisted, recorder = adapter(attests=False)

    def verify(_request: Any, _result: Any, _technical: Any) -> Any:
        return asyncio.run(unlisted._verify(SimpleNamespace(), None))  # type: ignore[arg-type]

    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=verify,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.visual_report is None
    assert VERIFIER_NOT_LISTED_REASON in result.reason_codes
    assert "visual_verification_missing" in result.reason_codes
    assert recorder.calls == 0


# --- the pipeline verifier: no call, an unverified result ---


class _Recorder:
    def __init__(self) -> None:
        self.calls = 0

    async def verify_live(self, request: Any, **_: Any) -> str:
        self.calls += 1
        return "report"


def adapter(*, attests: Any) -> tuple[PipelineVisualVerifier, _Recorder]:
    recorder = _Recorder()
    inline = SimpleNamespace(close=lambda: None, complete_inline=lambda **_: ("reply", "model"))
    verifier = PipelineVisualVerifier(
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        verifier=recorder,  # type: ignore[arg-type]
        transport=inline,  # type: ignore[arg-type]
        provider_attests=attests,
    )
    return verifier, recorder


def test_an_unlisted_provider_records_the_closed_reason_and_makes_no_call() -> None:
    verifier, recorder = adapter(attests=False)

    with pytest.raises(VisualVerificationUnverifiedError) as caught:
        asyncio.run(verifier._verify(SimpleNamespace(), None))  # type: ignore[arg-type]

    assert caught.value.reason == VERIFIER_NOT_LISTED_REASON == "verifier_not_listed"
    assert recorder.calls == 0


def test_a_listed_provider_reaches_its_verifier() -> None:
    verifier, recorder = adapter(attests=True)

    result = asyncio.run(verifier._verify(SimpleNamespace(), None))  # type: ignore[arg-type]
    assert result == "report"
    assert recorder.calls == 1


def test_an_unlisted_provider_gives_no_inline_identity_judgment_either() -> None:
    unlisted, _ = adapter(attests=False)
    listed, _ = adapter(attests=True)
    kwargs: dict[str, Any] = {
        "system_text": "s",
        "user_text": "u",
        "images": (),
        "owner_run_id": "run",
        "response_schema": {},
    }

    with pytest.raises(ValueError, match="does not list the verification provider"):
        unlisted.complete_inline(**kwargs)
    assert listed.complete_inline(**kwargs) == ("reply", "model")


@pytest.mark.parametrize("flag", [None, 1, "yes", 0, "", object()])
def test_a_non_bool_verdict_is_refused_at_construction(flag: Any) -> None:
    with pytest.raises(TypeError, match="provider_attests"):
        adapter(attests=flag)


def test_the_verdict_has_no_default() -> None:
    with pytest.raises(TypeError, match="provider_attests"):
        PipelineVisualVerifier(  # type: ignore[call-arg]
            context=None,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
            verifier=_Recorder(),  # type: ignore[arg-type]
            transport=SimpleNamespace(),  # type: ignore[arg-type]
        )


# --- the factory passes the profile's verdict, for every provider ---


def with_listing(resolved: Any, attesting: tuple[str, ...]) -> Any:
    verification = resolved.settings.verification.model_copy(
        update={"attesting_providers": attesting}
    )
    return dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"verification": verification})
    )


@pytest.mark.parametrize(
    ("attesting", "expected"), [(("local", "gemini"), True), (("local",), False)]
)
def test_the_gemini_factory_carries_the_profile_verdict(
    project_tmp: Path, attesting: tuple[str, ...], expected: bool
) -> None:
    shutil.copytree(ROOT / "prompts" / "vlm", project_tmp / "prompts" / "vlm")
    resolved = with_listing(composed(project_tmp, 0), attesting)

    built = visual_pipeline_verifier_from_settings(
        resolved,
        context=SimpleNamespace(original_prompt_sha256="a" * 64),  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        allow_cloud=True,
        escalation_job_id="job-1",
    )

    try:
        assert built._provider_attests is expected
        if not expected:
            with pytest.raises(VisualVerificationUnverifiedError):
                asyncio.run(built._verify(SimpleNamespace(), None))  # type: ignore[arg-type]
    finally:
        built.close()


@pytest.mark.parametrize(("attesting", "expected"), [(("local",), True), ((), False)])
def test_the_local_factory_carries_the_profile_verdict(
    monkeypatch: pytest.MonkeyPatch, attesting: tuple[str, ...], expected: bool
) -> None:
    import image_correction.visual_composition as module

    transport = SimpleNamespace(evidence_store=None, close=lambda: None)
    monkeypatch.setattr(
        module, "qwen_visual_verifier_from_settings", lambda *_a, **_k: (_Recorder(), transport)
    )
    monkeypatch.setattr(module, "_not_applicable_kinds", lambda _resolved: frozenset())
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            named_edit_verification=None,
            verification=SimpleNamespace(provider_id="local", attesting_providers=attesting),
        )
    )

    built = visual_pipeline_verifier_from_settings(
        resolved,  # type: ignore[arg-type]
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        allow_cloud=False,
    )

    assert built._provider_attests is expected

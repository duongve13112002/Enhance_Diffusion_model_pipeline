"""T-CONCEPT-QUAL (decision 564): qualifying the cloud SAM concept translator end to end.

Fail-closed allowlist invariant under test: a cloud concept call is sent only by the configured
provider's client, bound to the registered set's own qualification job, admitted before the first
call, under the profile's per-job cap and the operator's ``--max-concept-calls`` ceiling; the
report that run writes names that exact translator, and ``use: attest`` loads only against a
passing report of exactly that translator with the provider listed as an attester.

Every provider verifier and the SAM executor are labelled doubles; no key is read, no socket is
opened and nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from count_qualification_doubles import label
from hypothesis import given, settings
from hypothesis import strategies as st
from test_sam_count_route import ScriptedSam, foreign_case, registered, sam_truth, words_case
from test_vlm_gaps_1b_concept_clients import ORIGINAL, DoubleVerifier, concept, request

import image_correction.claude_call_ledger as claude_ledger_module
import image_correction.claude_reference_verifier as claude_verifier_module
import image_correction.concept_provider_clients as clients_module
import image_correction.config as config_module
import image_correction.count_qualification as qualification_module
import image_correction.gemini_generation_verifiers as gemini_verifiers_module
from image_correction.concept_provider_clients import (
    CODE_CALL_CAP,
    CloudConceptClient,
    JobCallCounter,
    cloud_concept_client_factory,
)
from image_correction.config import RuntimeSettings
from image_correction.count_qualification import (
    CLAUDE_CONCEPT_FIELDS,
    CLAUDE_ROUTE_FIELDS,
    CONCEPT_JOB_LABEL,
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    bind_concept_client,
    claude_route_identity,
    concept_job_sha256,
    report_digest,
    require_translator_reading,
    run_concept_smoke,
    run_sam_qualification,
    sam_count_identity,
    sam_translator_identity,
    set_digest,
    translator_reading_count,
    verified_route,
    write_report,
)
from image_correction.count_qualification import concept_plan as _concept_plan
from image_correction.generation_reference_verification import ReferenceVerifierError
from image_correction.immutables import deep_thaw
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientError
from image_correction.sam_count_route import SAM_CONCEPT_REVISION
from image_correction.vlm_selection import identity_digest
from scripts import count_verifier_qualification as script
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_count_routes import claude_route_payload
from tests.unit.test_vlm_gaps_1b_config import load, sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")

PHRASES = {"tasses": "cups", "verres": "cups"}
REPORT = "runs/count-qualification/concept-qual.json"


def concept_plan(
    count_set: CountVerifierSet, verbatim_languages: frozenset[str] = frozenset({"en"})
) -> Any:
    # Test-only default: the committed profiles' ``sam.verbatim_languages``.
    return _concept_plan(count_set, verbatim_languages=verbatim_languages)


def second_foreign_case(index: int) -> dict[str, Any]:
    """A second French entity, so a set converts two distinct ENTITY texts."""

    case = foreign_case(index)
    case.update(
        entity="verres", claims=[label(f"{n} verres", "total", n, "verres") for n in (2, 3, 4)]
    )
    return case


def one_conversion(root: Path) -> CountVerifierSet:
    return registered(root, [foreign_case(0)])


def two_conversions(root: Path) -> CountVerifierSet:
    return registered(root, [foreign_case(0), second_foreign_case(1)])


def profile(provider: str, count_set: CountVerifierSet, *, cap: int | None = 2) -> dict[str, Any]:
    raw = sam_raw(cap=cap) if provider == "claude" else sam_gemini_raw(cap=cap)
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    return raw


def registered_verifier(count_set: CountVerifierSet, **options: Any) -> DoubleVerifier:
    phrases = options.pop("phrases", PHRASES)
    return DoubleVerifier(
        phrases, registered=(concept_job_sha256(set_digest(count_set)),), **options
    )


def failing_verifier(count_set: CountVerifierSet) -> DoubleVerifier:
    return registered_verifier(count_set, error=ReferenceVerifierError("claude_failed"))


def factory_of(
    verifier: DoubleVerifier,
    provider: str = "claude",
    *,
    cap: int | None = None,
    ceiling: int | None = None,
) -> Any:
    counter = JobCallCounter(cap)
    run_ceiling = None if ceiling is None else JobCallCounter(ceiling)

    @contextmanager
    def owned() -> Iterator[CloudConceptClient]:
        yield CloudConceptClient(
            provider_id=provider, verifier=verifier, counter=counter, ceiling=run_ceiling
        )

    return owned


def run(
    root: Path,
    count_set: CountVerifierSet,
    configured: RuntimeSettings,
    context: Any,
    owner: str = "run-1",
) -> CountQualificationReport:
    sam = ScriptedSam(sam_count_identity(configured), sam_truth(count_set))
    return asyncio.run(
        run_sam_qualification(
            configured,
            ProjectPaths(root),
            count_set,
            concept_client=context,
            sam_executor=sam,
            concurrency=2,
            owner_run_id=owner,
        )
    )


def resolved_of(configured: RuntimeSettings, root: Path) -> Any:
    return SimpleNamespace(settings=configured, project_paths=ProjectPaths(root))


@contextmanager
def plain(client: Any) -> Iterator[Any]:
    yield client


# ----------------------------------------------------------------- the job and the call plan


def test_the_job_identity_is_the_documented_digest_of_the_set_and_the_prompt_revision() -> None:
    expected = hashlib.sha256(
        f"{CONCEPT_JOB_LABEL}\x00{'a' * 64}\x00{SAM_CONCEPT_REVISION}".encode()
    ).hexdigest()
    assert concept_job_sha256("a" * 64) == expected
    assert concept_job_sha256("b" * 64) != expected


@settings(max_examples=40, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.binary(min_size=1, max_size=8))
def test_property_two_sets_never_share_a_qualification_job(left: bytes, right: bytes) -> None:
    one, other = hashlib.sha256(left).hexdigest(), hashlib.sha256(right).hexdigest()
    assert (concept_job_sha256(one) == concept_job_sha256(other)) == (one == other)


def test_the_plan_counts_one_conversion_per_distinct_foreign_entity_and_none_for_english(
    project_tmp: Path,
) -> None:
    count_set = registered(
        project_tmp, [foreign_case(0), foreign_case(1), second_foreign_case(3), words_case(2)]
    )

    plan = concept_plan(count_set)

    assert plan.set_sha256 == set_digest(count_set)
    assert [key[0] for key in plan.converted] == ["tasses", "verres"] and plan.calls == 2
    assert len(plan.distinct) == 3 and set(plan.converted) <= set(plan.distinct)


def test_a_set_of_english_claims_converts_nothing(project_tmp: Path) -> None:
    assert concept_plan(registered(project_tmp, [words_case(0)])).calls == 0


# --------------------------------------------------------------------- the qualification run


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_run_binds_the_set_job_books_exactly_the_planned_calls_and_names_the_translator(
    provider: str, project_tmp: Path
) -> None:
    count_set = two_conversions(project_tmp)
    configured = load(profile(provider, count_set))
    verifier = registered_verifier(count_set)

    report = run(project_tmp, count_set, configured, factory_of(verifier, provider), "run-7")

    assert len(verifier.calls) == concept_plan(count_set).calls == 2
    # One ledger job per run: a rerun never reuses a job or call id (owner id is in the job id).
    jobs = {call["job"] for call in verifier.calls}
    assert jobs == {f"count-qual-{set_digest(count_set)[:12]}.run-7"}
    assert all(call["images"] == () for call in verifier.calls)
    translator = report.route["sam"]["concept"]["translator"]
    assert translator == sam_translator_identity(configured)
    assert translator["provider_id"] == provider and translator["runtime_revision"]
    assert report.passed


def test_two_runs_of_one_set_use_two_ledger_jobs(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    configured = load(profile("claude", count_set))
    verifier = registered_verifier(count_set)

    run(project_tmp, count_set, configured, factory_of(verifier), "run-a")
    run(project_tmp, count_set, configured, factory_of(verifier), "run-b")

    assert len({call["job"] for call in verifier.calls}) == 2


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_an_unregistered_job_is_refused_before_any_call(provider: str, project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    verifier = DoubleVerifier(PHRASES, registered=("f" * 64,))

    with pytest.raises(CountQualificationError, match="not admitted before its first call"):
        run(
            project_tmp,
            count_set,
            load(profile(provider, count_set)),
            factory_of(verifier, provider),
        )

    assert verifier.calls == []


def test_a_profile_that_forbids_cloud_is_refused_before_any_call(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    configured = load(profile("claude", count_set))
    forbidding = configured.model_copy(
        update={"policy": configured.policy.model_copy(update={"allow_cloud": False})}
    )
    verifier = registered_verifier(count_set)

    with pytest.raises(CountQualificationError, match="not admitted before its first call"):
        run(project_tmp, count_set, forbidding, factory_of(verifier))

    assert verifier.calls == []


def test_the_client_must_be_the_configured_providers(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    verifier = registered_verifier(count_set)
    configured = load(profile("claude", count_set))

    with pytest.raises(CountQualificationError, match="not the configured claude"):
        run(project_tmp, count_set, configured, factory_of(verifier, "gemini"))
    with pytest.raises(CountQualificationError, match="not the configured claude"):
        run(project_tmp, count_set, configured, lambda: plain(SimpleNamespace()))
    client = CloudConceptClient(
        provider_id="claude", verifier=verifier, counter=JobCallCounter(None)
    )
    local = load(sam_raw(provider="local"))
    with pytest.raises(CountQualificationError, match="under a local concept provider"):
        bind_concept_client(client, local, "1" * 64, "job-1", calls=1)

    assert verifier.calls == []


def test_a_provider_failure_is_a_failed_row_and_the_report_cannot_pass(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    verifier = failing_verifier(count_set)

    report = run(project_tmp, count_set, load(profile("claude", count_set)), factory_of(verifier))

    assert len(verifier.calls) == 1 and not report.passed
    assert any(row.sam is not None and row.sam.concept_refusal for row in report.rows)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_ceiling_below_the_conversions_is_refused_before_the_first_call(
    provider: str, project_tmp: Path
) -> None:
    count_set = two_conversions(project_tmp)
    verifier = registered_verifier(count_set)

    with pytest.raises(CountQualificationError, match="sam_concept_ceiling_short"):
        run(
            project_tmp,
            count_set,
            load(profile(provider, count_set)),
            factory_of(verifier, provider, ceiling=1),
        )

    assert verifier.calls == []


def test_a_ceiling_that_holds_the_conversions_runs_them_all(project_tmp: Path) -> None:
    count_set = two_conversions(project_tmp)
    verifier = registered_verifier(count_set)

    report = run(
        project_tmp,
        count_set,
        load(profile("claude", count_set)),
        factory_of(verifier, ceiling=2),
    )

    assert len(verifier.calls) == 2 and report.passed


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_calls_the_ledger_window_already_booked_for_the_set_count_against_the_ceiling(
    provider: str, project_tmp: Path
) -> None:
    # A smoke (or an earlier run) of this set booked one call: the run shares the ceiling.
    count_set = two_conversions(project_tmp)
    configured = load(profile(provider, count_set))

    one_left = registered_verifier(count_set, prior=1)
    with pytest.raises(CountQualificationError, match="sam_concept_ceiling_short"):
        run(project_tmp, count_set, configured, factory_of(one_left, provider, ceiling=2))
    assert one_left.calls == []

    fits = registered_verifier(count_set, prior=1)
    assert run(project_tmp, count_set, configured, factory_of(fits, provider, ceiling=3)).passed
    assert len(fits.calls) == 2


def test_a_smoke_then_a_run_in_one_ceiling_cannot_exceed_it(project_tmp: Path) -> None:
    count_set = two_conversions(project_tmp)
    configured = load(profile("claude", count_set))
    verifier = registered_verifier(count_set)

    # Two invocations, two factories (two processes), one ledger: the verifier holds the rows.
    smoke = run_concept_smoke(
        configured, count_set, concept_client=factory_of(verifier, ceiling=2), owner_run_id="s"
    )
    assert smoke.booked == 1
    with pytest.raises(CountQualificationError, match="sam_concept_ceiling_short"):
        run(project_tmp, count_set, configured, factory_of(verifier, ceiling=2), "run-after")

    assert len(verifier.calls) == 1  # the run made no call


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_window_that_cannot_hold_the_run_is_refused_before_the_first_call(
    provider: str, project_tmp: Path
) -> None:
    count_set = two_conversions(project_tmp)
    configured = load(profile(provider, count_set))
    short = registered_verifier(count_set, window=1)

    with pytest.raises(CountQualificationError, match="sam_concept_window_short"):
        run(project_tmp, count_set, configured, factory_of(short, provider))
    assert short.calls == []

    exact = registered_verifier(count_set, window=2)
    assert run(project_tmp, count_set, configured, factory_of(exact, provider)).passed
    assert len(exact.calls) == 2


def test_an_unreadable_ledger_refuses_before_the_first_call(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    broken = registered_verifier(count_set, ledger_error=RuntimeError("ledger"))

    with pytest.raises(CountQualificationError, match="sam_concept_ledger_unreadable"):
        run(project_tmp, count_set, load(profile("claude", count_set)), factory_of(broken))

    assert broken.calls == []


def test_the_profile_job_cap_stops_calls_beyond_it(project_tmp: Path) -> None:
    count_set = two_conversions(project_tmp)
    verifier = registered_verifier(count_set)

    report = run(
        project_tmp,
        count_set,
        load(profile("claude", count_set, cap=1)),
        factory_of(verifier, cap=1),
    )

    assert len(verifier.calls) == 1 and not report.passed


@settings(max_examples=30, deadline=None)
@given(attempts=st.integers(0, 8), ceiling=st.integers(1, 8))
def test_property_a_client_never_books_more_than_the_ceiling(attempts: int, ceiling: int) -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    bound = CloudConceptClient(
        provider_id="claude",
        verifier=verifier,
        counter=JobCallCounter(None),
        ceiling=JobCallCounter(ceiling),
    )
    bound.bind_job(job_id="job-1", allow_cloud=True, original_prompt_sha256=ORIGINAL)
    for _ in range(attempts):
        concept(bound)
    assert len(verifier.calls) == min(attempts, ceiling)


def test_a_call_over_the_ceiling_is_the_call_cap_code() -> None:
    bound = CloudConceptClient(
        provider_id="claude",
        verifier=DoubleVerifier({"tasse": "cup"}),
        counter=JobCallCounter(None),
        ceiling=JobCallCounter(1),
    )
    bound.bind_job(job_id="job-1", allow_cloud=True, original_prompt_sha256=ORIGINAL)
    request(bound)
    with pytest.raises(QwenClientError) as error:
        request(bound)
    assert error.value.code == CODE_CALL_CAP


def test_the_factory_refuses_a_ceiling_that_is_not_a_positive_int() -> None:
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            count_verification=SimpleNamespace(
                sam=SimpleNamespace(concept_provider_id="claude", concept_max_calls_per_job=1)
            )
        )
    )
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive integer"):
            cloud_concept_client_factory(resolved, call_ceiling=bad)  # type: ignore[arg-type]


# --------------------------------------------------------------------------------- the smoke


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_the_smoke_books_one_call_on_the_first_converted_key_and_writes_no_report(
    provider: str, project_tmp: Path
) -> None:
    count_set = two_conversions(project_tmp)
    verifier = registered_verifier(count_set)

    smoke = run_concept_smoke(
        load(profile(provider, count_set)),
        count_set,
        concept_client=factory_of(verifier, provider),
        owner_run_id="smoke-1",
    )

    assert smoke.key[0] == "tasses" and smoke.record.phrase == "cups"
    assert smoke.record.refusal is None
    assert smoke.booked == 1  # read from the (double) ledger, not assumed
    (call,) = verifier.calls
    assert call["images"] == () and ".smoke.smoke-1" in call["job"]
    assert not (project_tmp / "runs").exists()


class RepairingVerifier(DoubleVerifier):
    """A ledger that books two rows for the one call (a repair counts, decision 482)."""

    def booked_calls(self, job_prefix: str) -> int:
        return 2 * super().booked_calls(job_prefix)


def test_the_smoke_reports_the_calls_the_ledger_booked_not_the_calls_it_sent(
    project_tmp: Path,
) -> None:
    count_set = one_conversion(project_tmp)
    verifier = RepairingVerifier(PHRASES, registered=(concept_job_sha256(set_digest(count_set)),))

    smoke = run_concept_smoke(
        load(profile("claude", count_set)),
        count_set,
        concept_client=factory_of(verifier),
        owner_run_id="s",
    )

    assert len(verifier.calls) == 1 and smoke.booked == 2


def test_the_booked_count_is_unknown_for_a_client_with_no_ledger_to_read() -> None:
    # An unreadable ledger is refused before the call (capacity_refusal); the smoke itself only
    # reports ``None`` (never a number) for a client that has no ledger (a local translator's).
    assert qualification_module._booked_calls(SimpleNamespace(), "count-qual-x") is None
    broken = CloudConceptClient(
        provider_id="claude",
        verifier=DoubleVerifier({}, ledger_error=RuntimeError("ledger")),
        counter=JobCallCounter(None),
    )
    assert qualification_module._booked_calls(broken, "count-qual-x") is None


def test_the_smoke_is_refused_for_an_unregistered_job_a_foreign_set_and_an_english_set(
    project_tmp: Path,
) -> None:
    count_set = one_conversion(project_tmp)
    configured = load(profile("claude", count_set))
    unregistered = DoubleVerifier(PHRASES, registered=())
    with pytest.raises(CountQualificationError, match="not admitted"):
        run_concept_smoke(
            configured, count_set, concept_client=factory_of(unregistered), owner_run_id="s"
        )
    other = two_conversions(project_tmp)
    with pytest.raises(CountQualificationError, match="digest differs"):
        run_concept_smoke(
            configured,
            other,
            concept_client=factory_of(registered_verifier(other)),
            owner_run_id="s",
        )
    english_set = registered(project_tmp, [words_case(5)])
    with pytest.raises(CountQualificationError, match="nothing to smoke"):
        run_concept_smoke(
            load(profile("claude", english_set)),
            english_set,
            concept_client=factory_of(registered_verifier(english_set)),
            owner_run_id="s",
        )
    assert unregistered.calls == []


# --------------------------------------------- a translator that reads nothing qualifies nothing


def english_set(root: Path) -> CountVerifierSet:
    return registered(root, [words_case(5)])


def test_require_translator_reading_refuses_exactly_zero_conversions() -> None:
    for conversions in (1, 2, 9):
        require_translator_reading(conversions)
    with pytest.raises(CountQualificationError, match="converts no ENTITY text"):
        require_translator_reading(0)


@pytest.mark.parametrize("provider", ["claude", "gemini", "local"])
def test_a_set_that_converts_nothing_is_refused_before_any_call(
    provider: str, project_tmp: Path
) -> None:
    # K = 0: every claim is exactly English, so the translator under qualification reads nothing
    # and a passing report would bind it without evidence (review A, B: the vacuous pass).
    count_set = english_set(project_tmp)
    verifier = registered_verifier(count_set)
    if provider == "local":
        configured, context = local_profile(count_set), None
    else:
        configured, context = load(profile(provider, count_set)), factory_of(verifier, provider)

    with pytest.raises(CountQualificationError, match="converts no ENTITY text"):
        run(project_tmp, count_set, configured, context)

    assert verifier.calls == []


def test_a_smoke_of_a_set_that_converts_nothing_is_refused_before_any_call(
    project_tmp: Path,
) -> None:
    count_set = english_set(project_tmp)
    verifier = registered_verifier(count_set)

    with pytest.raises(CountQualificationError, match="nothing to smoke"):
        run_concept_smoke(
            load(profile("claude", count_set)),
            count_set,
            concept_client=factory_of(verifier),
            owner_run_id="s",
        )

    assert verifier.calls == []


def zero_reading_report(
    root: Path, monkeypatch: pytest.MonkeyPatch, raw: dict[str, Any], context: Any
) -> CountQualificationReport:
    """What an old writer (or a hand edit) would leave: a passing report with K = 0.

    The run-time guard is switched off by a labelled monkeypatch only to build the artifact the
    load-time check must refuse on its own."""

    monkeypatch.setattr(qualification_module, "require_translator_reading", lambda _calls: None)
    count_set = english_set(root)
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    report = run(root, count_set, load(raw), context)
    assert report.passed and translator_reading_count(report) == 0
    return report


@pytest.mark.parametrize("provider", ["claude", "gemini", "local"])
def test_verified_route_refuses_a_passing_report_with_no_translator_reading(
    provider: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    placeholder = english_set(project_tmp)
    if provider == "local":
        raw, context = local_raw(placeholder), None
    else:
        raw = profile(provider, placeholder)
        context = factory_of(registered_verifier(placeholder), provider)
    report = zero_reading_report(project_tmp, monkeypatch, raw, context)
    paths = written(project_tmp, report)

    with pytest.raises(CountQualificationError, match="no translator reading"):
        verified_route(attest_profile(raw, report), paths)


def test_a_translator_reading_is_a_converted_text_the_translator_did_not_fail(
    project_tmp: Path,
) -> None:
    count_set = one_conversion(project_tmp)
    configured = load(profile("claude", count_set))

    read = run(project_tmp, count_set, configured, factory_of(registered_verifier(count_set)))
    failed = run(project_tmp, count_set, configured, factory_of(failing_verifier(count_set)))

    assert translator_reading_count(read) >= 1
    assert translator_reading_count(failed) == 0


def composed(monkeypatch: pytest.MonkeyPatch, provider: str, verifier: DoubleVerifier) -> None:
    """Replace only the provider composition (ledger, key, SDK); the factory stays the real one."""

    if provider == "claude":
        monkeypatch.setattr(
            claude_ledger_module, "ClaudeCallLedger", lambda *_args, **_kwargs: SimpleNamespace()
        )
        monkeypatch.setattr(
            claude_verifier_module,
            "claude_reference_verifier_from_settings",
            lambda *_args, **_kwargs: verifier,
        )
    else:
        monkeypatch.setattr(
            gemini_verifiers_module,
            "gemini_generation_verifier_from_settings",
            lambda *_args, **_kwargs: verifier,
        )


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_the_real_factory_applies_the_ceiling_to_a_run(
    provider: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Through the script's own ``_concept_client`` and the real ``cloud_concept_client_factory``:
    # a factory that dropped ``call_ceiling`` would let this run book its two calls.
    count_set = two_conversions(project_tmp)
    configured = load(profile(provider, count_set))
    resolved = resolved_of(configured, project_tmp)

    short = registered_verifier(count_set)
    composed(monkeypatch, provider, short)
    with pytest.raises(CountQualificationError, match="sam_concept_ceiling_short"):
        run(project_tmp, count_set, configured, script._concept_client(resolved, 1))
    assert short.calls == []

    holds = registered_verifier(count_set)
    composed(monkeypatch, provider, holds)
    assert run(project_tmp, count_set, configured, script._concept_client(resolved, 2)).passed
    assert len(holds.calls) == 2


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_the_real_factory_counts_the_ledger_window_against_the_ceiling(
    provider: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count_set = two_conversions(project_tmp)
    configured = load(profile(provider, count_set))
    factory = cloud_concept_client_factory
    resolved = resolved_of(configured, project_tmp)
    verifier = registered_verifier(count_set, prior=1)
    composed(monkeypatch, provider, verifier)

    with pytest.raises(CountQualificationError, match="sam_concept_ceiling_short"):
        run(project_tmp, count_set, configured, factory(resolved, call_ceiling=2))
    assert verifier.calls == []
    assert run(project_tmp, count_set, configured, factory(resolved, call_ceiling=3)).passed


# ------------------------------------------------------------- use: attest binds the translator


def attest_profile(raw: dict[str, Any], report: CountQualificationReport) -> RuntimeSettings:
    provider = raw["count_verification"]["sam"]["concept_provider_id"]
    document = copy.deepcopy(raw)
    document["count_verification"]["use"] = "attest"
    document["count_verification"]["qualification"].update(
        report_path=REPORT, report_sha256=report_digest(report)
    )
    document["verification"]["attesting_providers"] = list(dict.fromkeys(["local", provider]))
    return load(document)


def written(root: Path, report: CountQualificationReport) -> ProjectPaths:
    paths = ProjectPaths(root)
    write_report(report, paths.resolve(REPORT, approved_directories={"runs"}))
    return paths


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_passing_report_binds_use_attest_for_exactly_its_translator(
    provider: str, project_tmp: Path
) -> None:
    count_set = one_conversion(project_tmp)
    raw = profile(provider, count_set)
    report = run(
        project_tmp, count_set, load(raw), factory_of(registered_verifier(count_set), provider)
    )
    assert report.passed
    paths = written(project_tmp, report)
    attesting = attest_profile(raw, report)

    qualified = verified_route(attesting, paths)

    assert qualified.route_kind == "sam" and qualified.sam is not None
    assert qualified.sam.translator_sha256 == identity_digest(sam_translator_identity(attesting))


def test_a_report_of_one_translator_does_not_bind_another(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    claude_raw = profile("claude", count_set)
    report = run(
        project_tmp, count_set, load(claude_raw), factory_of(registered_verifier(count_set))
    )
    paths = written(project_tmp, report)
    assert report.passed
    differs = "route differs from the configured route"

    with pytest.raises(CountQualificationError, match=differs):
        verified_route(attest_profile(profile("gemini", count_set), report), paths)

    changed = copy.deepcopy(claude_raw)
    changed["claude"]["max_output_tokens"] = changed["claude"]["max_output_tokens"] + 1
    with pytest.raises(CountQualificationError, match=differs):
        verified_route(attest_profile(changed, report), paths)

    local = sam_raw(provider="local", cap=None)
    local["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove("sam_concept")
    local["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    with pytest.raises(CountQualificationError, match=differs):
        verified_route(attest_profile(local, report), paths)


def test_a_failed_report_does_not_bind_use_attest(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    raw = profile("claude", count_set)
    report = run(project_tmp, count_set, load(raw), factory_of(failing_verifier(count_set)))
    paths = written(project_tmp, report)
    assert not report.passed

    with pytest.raises(CountQualificationError, match="verdict is failed"):
        verified_route(attest_profile(raw, report), paths)


def test_use_attest_without_a_bound_report_is_refused_at_load(project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    raw = profile("claude", count_set)
    raw["count_verification"]["use"] = "attest"
    raw["verification"]["attesting_providers"] = ["local", "claude"]

    with pytest.raises(Exception, match="report"):
        load(raw)


def test_the_load_gate_refuses_a_bound_report_of_another_translator(project_tmp: Path) -> None:
    """The load-time gate (``_verify_count_qualification``) runs ``verified_route``."""

    count_set = one_conversion(project_tmp)
    claude_raw = profile("claude", count_set)
    report = run(
        project_tmp, count_set, load(claude_raw), factory_of(registered_verifier(count_set))
    )
    paths = written(project_tmp, report)
    mismatched = attest_profile(profile("gemini", count_set), report)

    with pytest.raises(config_module.ConfigurationError, match="route differs"):
        config_module._verify_count_qualification(mismatched, paths)
    config_module._verify_count_qualification(attest_profile(claude_raw, report), paths)


# ------------------------- every reply-changing setting of either provider binds the report


def different(value: Any) -> Any:
    """Another value of the same kind; ``model_copy`` takes it without running a validator."""

    if value is None:
        return "changed"
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + 0.25
    if isinstance(value, str):
        return value + "-changed"
    raise AssertionError(f"no variant for {type(value).__name__}")


INFERENCE_FIELDS = ("thinking_mode", "thinking_budget_tokens", "thinking_display", "effort")
GEMINI_FIELDS = (
    "model",
    "max_output_tokens",
    "max_response_bytes",
    "thinking_level",
    "thinking_tokens_upper",
    "sampling_temperature",
)
# Written out, not derived from CLAUDE_CONCEPT_FIELDS: a field dropped from the identity must
# fail here and not vanish from the sweep with it.
CLAUDE_CLIENT_FIELDS = (
    "model_id",
    "max_output_tokens",
    "sampling_temperature",
    "response_format_mode",
    "max_prompt_bytes",
    "max_response_bytes",
    "inference_geo",
    "capability_snapshot_sha256",
)
IDENTITY_CASES = (
    *(("claude", f"client.{name}") for name in CLAUDE_CLIENT_FIELDS),
    *(("claude", f"inference.{name}") for name in INFERENCE_FIELDS),
    *(("gemini", f"window.{name}") for name in GEMINI_FIELDS),
)


def changed(settings: RuntimeSettings, provider: str, field: str) -> RuntimeSettings:
    """``settings`` with exactly one translator setting changed, by ``model_copy``."""

    group, name = field.split(".")
    if provider == "gemini":
        window = settings.gemini_vlm
        assert window is not None
        return settings.model_copy(
            update={
                "gemini_vlm": window.model_copy(update={name: different(getattr(window, name))})
            }
        )
    claude = settings.claude
    assert claude is not None
    if group == "client":
        return settings.model_copy(
            update={"claude": claude.model_copy(update={name: different(getattr(claude, name))})}
        )
    row = claude.role_inference.sam_concept
    current = getattr(row, name)
    value = 2048 if name == "thinking_budget_tokens" and current is None else different(current)
    table = claude.role_inference.model_copy(
        update={"sam_concept": row.model_copy(update={name: value})}
    )
    return settings.model_copy(
        update={"claude": claude.model_copy(update={"role_inference": table})}
    )


@pytest.mark.parametrize(
    ("provider", "field"), IDENTITY_CASES, ids=[f"{p}-{f}" for p, f in IDENTITY_CASES]
)
def test_a_changed_reply_changing_setting_refuses_the_bound_report(
    provider: str, field: str, project_tmp: Path
) -> None:
    count_set = one_conversion(project_tmp)
    raw = profile(provider, count_set)
    report = run(
        project_tmp, count_set, load(raw), factory_of(registered_verifier(count_set), provider)
    )
    paths = written(project_tmp, report)
    attesting = attest_profile(raw, report)
    verified_route(attesting, paths)  # the unchanged profile binds

    variant = changed(attesting, provider, field)

    assert sam_translator_identity(variant) != sam_translator_identity(attesting)
    with pytest.raises(CountQualificationError, match="route differs"):
        verified_route(variant, paths)


def test_the_identity_sweep_names_every_key_of_both_translator_identities(
    project_tmp: Path,
) -> None:
    count_set = one_conversion(project_tmp)
    claude = sam_translator_identity(load(profile("claude", count_set)))
    gemini = sam_translator_identity(load(profile("gemini", count_set)))

    assert set(claude["client"]) == {*CLAUDE_CLIENT_FIELDS, "inference"} - {"model_id"}
    assert set(CLAUDE_CONCEPT_FIELDS) == set(claude["client"]) - {"inference"}
    assert set(gemini["client"]) == {name for name in GEMINI_FIELDS if name != "model"}
    assert gemini["model_id"] and claude["model_id"]


def test_max_response_bytes_binds_the_claude_concept_identity_and_no_other_pin(
    project_tmp: Path,
) -> None:
    count_set = one_conversion(project_tmp)
    claude = load(profile("claude", count_set))
    gemini = load(profile("gemini", count_set))

    assert "max_response_bytes" in CLAUDE_CONCEPT_FIELDS
    # The count reader's field list and identity, and the local translator, are unchanged.
    assert CLAUDE_ROUTE_FIELDS == (
        "max_output_tokens",
        "sampling_temperature",
        "response_format_mode",
        "max_prompt_bytes",
        "max_images",
        "max_total_image_bytes",
        "image_transfer",
        "inference_geo",
        "capability_snapshot_sha256",
    )
    assert claude.claude is not None and gemini.gemini_vlm is not None
    assert sam_translator_identity(claude)["client"]["max_response_bytes"] == (
        claude.claude.max_response_bytes
    )
    assert sam_translator_identity(gemini)["client"]["max_response_bytes"] == (
        gemini.gemini_vlm.max_response_bytes
    )
    assert "max_response_bytes" not in claude_route_identity(load(claude_route_payload()))["client"]
    assert set(sam_translator_identity(local_profile(count_set))) == {
        "verification",
        "vision",
        "request_parameters",
    }


def tampered(report: CountQualificationReport, edit: Any) -> CountQualificationReport:
    route = deep_thaw(report.route)
    edit(route)
    return report.model_copy(update={"route": route, "route_sha256": identity_digest(route)})


@pytest.mark.parametrize("field", ["prompt_revision", "prompt_sha256"])
def test_a_report_of_another_prompt_revision_is_refused(field: str, project_tmp: Path) -> None:
    count_set = one_conversion(project_tmp)
    raw = profile("claude", count_set)
    report = run(project_tmp, count_set, load(raw), factory_of(registered_verifier(count_set)))

    def edit(route: dict[str, Any]) -> None:
        route["sam"]["concept"][field] = "an-older-prompt"

    older = tampered(report, edit)
    paths = written(project_tmp, older)

    with pytest.raises(CountQualificationError, match=f"route differs.*concept.{field}"):
        verified_route(attest_profile(raw, older), paths)


# ------------------------------------------------------------------------------ the script


def test_the_call_check_holds_one_plus_the_conversions_and_the_profile_cap(
    project_tmp: Path,
) -> None:
    count_set = two_conversions(project_tmp)
    resolved = resolved_of(load(profile("claude", count_set)), project_tmp)

    assert script._check_concept_calls(resolved, count_set, 3, smoke=False) == 2
    with pytest.raises(CountQualificationError, match="cannot hold the smoke call and the set's 2"):
        script._check_concept_calls(resolved, count_set, 2, smoke=False)
    assert script._check_concept_calls(resolved, count_set, 1, smoke=True) == 2
    tight = resolved_of(load(profile("claude", count_set, cap=1)), project_tmp)
    with pytest.raises(CountQualificationError, match="concept_max_calls_per_job is 1"):
        script._check_concept_calls(tight, count_set, 9, smoke=False)
    for bad in (None, 0, -1):
        with pytest.raises(CountQualificationError, match="--max-concept-calls"):
            script._check_concept_calls(resolved, count_set, bad, smoke=False)


def test_the_call_check_passes_exactly_when_the_ceiling_holds_the_calls(
    project_tmp: Path,
) -> None:
    count_set = two_conversions(project_tmp)
    resolved = resolved_of(load(profile("claude", count_set, cap=6)), project_tmp)
    calls = concept_plan(count_set).calls

    for ceiling in range(1, 7):
        for smoke in (False, True):
            if ceiling >= (1 if smoke else 1 + calls):
                checked = script._check_concept_calls(resolved, count_set, ceiling, smoke=smoke)
                assert checked == calls
            else:
                with pytest.raises(CountQualificationError):
                    script._check_concept_calls(resolved, count_set, ceiling, smoke=smoke)


def write_set(root: Path, count_set: CountVerifierSet) -> str:
    target = root / "data" / "concept-set.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(count_set.model_dump(mode="json")), encoding="utf-8")
    return "data/concept-set.json"


def test_concept_job_prints_the_manifest_entry_without_any_call(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = one_conversion(project_tmp)
    relative = write_set(project_tmp, count_set)

    code = script.main(["--project-root", str(project_tmp), "concept-job", "--set", relative])

    printed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert printed["job"] == {
        "mode": "edit",
        "original_sha256": concept_job_sha256(set_digest(count_set)),
    }
    assert printed["prompt_revision"] == SAM_CONCEPT_REVISION
    assert printed["set_sha256"] == set_digest(count_set)


def test_concept_job_refuses_a_missing_set(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = script.main(["--project-root", str(project_tmp), "concept-job", "--set", "data/no.json"])

    assert code == 2 and "refused" in capsys.readouterr().err


def patch_profile(monkeypatch: pytest.MonkeyPatch, configured: RuntimeSettings, root: Path) -> None:
    monkeypatch.setattr(
        config_module,
        "load_runtime_settings",
        lambda _config, _root: resolved_of(configured, root),
    )


def no_client(*_args: Any, **_kwargs: Any) -> Any:
    pytest.fail("this command must not compose a cloud client")


def plan_args(root: Path, relative: str) -> list[str]:
    return [
        "--project-root",
        str(root),
        "concept-plan",
        "--config",
        "configs/p.yaml",
        "--set",
        relative,
    ]


def test_concept_plan_prints_the_calls_the_limits_and_the_job_without_a_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = two_conversions(project_tmp)
    configured = load(profile("claude", count_set, cap=2))
    patch_profile(monkeypatch, configured, project_tmp)
    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", no_client)

    code = script.main(plan_args(project_tmp, write_set(project_tmp, count_set)))

    printed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert printed["provider_id"] == "claude" and printed["conversions"] == 2
    assert printed["min_max_concept_calls"] == 3 and printed["concept_max_calls_per_job"] == 2
    assert printed["job"]["original_sha256"] == concept_job_sha256(set_digest(count_set))
    assert printed["translator_sha256"] == identity_digest(sam_translator_identity(configured))
    assert printed["set_sha256"] == printed["profile_set_sha256"]
    assert [key["entity"] for key in printed["keys"]] == ["tasses", "verres"]


def local_raw(count_set: CountVerifierSet) -> dict[str, Any]:
    raw = sam_raw(provider="local", cap=None)
    raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove("sam_concept")
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    return raw


def local_profile(count_set: CountVerifierSet) -> RuntimeSettings:
    return load(local_raw(count_set))


def test_concept_plan_refuses_a_local_concept_provider(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = one_conversion(project_tmp)
    patch_profile(monkeypatch, local_profile(count_set), project_tmp)

    code = script.main(plan_args(project_tmp, write_set(project_tmp, count_set)))

    assert code == 2 and "no cloud sam concept provider" in capsys.readouterr().err


def run_args(root: Path, relative: str, *extra: str) -> list[str]:
    return [
        "--project-root",
        str(root),
        "run",
        "--config",
        "configs/p.yaml",
        "--route",
        "sam",
        "--set",
        relative,
        "--preflight-profile",
        "unused-before-the-refusal",
        "--confirm-live",
        *(() if "--concurrency" in extra else ("--concurrency", "1")),
        *extra,
    ]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--output", "runs/x.json"], "--max-concept-calls"),
        (["--output", "runs/x.json", "--max-concept-calls", "2"], "cannot hold the smoke call"),
        (
            ["--concept-smoke", "--output", "runs/x.json", "--max-concept-calls", "1"],
            "drop --output",
        ),
        (["--concept-smoke"], "--max-concept-calls"),
        (["--max-concept-calls", "3"], "--output is required"),
    ],
    ids=["no-ceiling", "ceiling-too-small", "smoke-with-output", "smoke-no-ceiling", "no-output"],
)
def test_a_cloud_run_is_refused_before_any_call_unless_its_values_hold(
    extra: list[str],
    message: str,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # K = 1 conversion, so 1 + K = 2 fits a ceiling of 2; "ceiling-too-small" uses K = 2.
    count_set = two_conversions(project_tmp) if "2" in extra else one_conversion(project_tmp)
    relative = write_set(project_tmp, count_set)
    patch_profile(monkeypatch, load(profile("claude", count_set)), project_tmp)
    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", no_client)

    code = script.main(run_args(project_tmp, relative, *extra))

    assert code == 2 and message in capsys.readouterr().err


def test_a_ceiling_on_a_local_concept_provider_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = one_conversion(project_tmp)
    relative = write_set(project_tmp, count_set)
    patch_profile(monkeypatch, local_profile(count_set), project_tmp)

    code = script.main(
        run_args(project_tmp, relative, "--output", "runs/x.json", "--max-concept-calls", "3")
    )

    assert code == 2 and "cloud sam concept provider only" in capsys.readouterr().err


def test_the_smoke_command_prints_one_record_books_one_call_and_writes_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = two_conversions(project_tmp)
    relative = write_set(project_tmp, count_set)
    patch_profile(monkeypatch, load(profile("claude", count_set)), project_tmp)
    verifier = registered_verifier(count_set)
    ceilings: list[int | None] = []

    def double_factory(_resolved: Any, *, call_ceiling: int | None = None) -> Any:
        ceilings.append(call_ceiling)
        return factory_of(verifier, ceiling=call_ceiling)

    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", double_factory)

    code = script.main(
        run_args(project_tmp, relative, "--concept-smoke", "--max-concept-calls", "1")
    )

    printed = json.loads(capsys.readouterr().out)
    assert code == 0 and ceilings == [1] and len(verifier.calls) == 1
    assert printed["status"] == "smoke_passed" and printed["calls_booked"] == 1
    assert "calls" not in printed
    assert printed["provider_id"] == "claude" and printed["entity"] == "tasses"
    assert printed["phrase"] == "cups" and "response" not in printed
    assert not (project_tmp / "runs").exists()


def test_the_smoke_command_exits_one_when_the_translator_returns_no_phrase(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = one_conversion(project_tmp)
    relative = write_set(project_tmp, count_set)
    patch_profile(monkeypatch, load(profile("claude", count_set)), project_tmp)
    verifier = failing_verifier(count_set)
    monkeypatch.setattr(
        clients_module,
        "cloud_concept_client_factory",
        lambda _resolved, *, call_ceiling=None: factory_of(verifier, ceiling=call_ceiling),
    )

    code = script.main(
        run_args(project_tmp, relative, "--concept-smoke", "--max-concept-calls", "1")
    )

    printed = json.loads(capsys.readouterr().out)
    assert code == 1 and printed["status"] == "smoke_failed"
    assert printed["refusal"] == "sam_concept_vlm_failed" and len(verifier.calls) == 1


def no_preflight(*_args: Any, **_kwargs: Any) -> Any:
    pytest.fail("a refused run must stop before the GPU preflight")


# ------------------------------------------------- the script refuses a set that converts nothing


def test_the_call_check_and_the_plan_refuse_a_set_that_converts_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = english_set(project_tmp)
    configured = load(profile("claude", count_set))

    with pytest.raises(CountQualificationError, match="converts no ENTITY text"):
        script._check_concept_calls(resolved_of(configured, project_tmp), count_set, 5, smoke=False)
    patch_profile(monkeypatch, configured, project_tmp)
    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", no_client)

    code = script.main(plan_args(project_tmp, write_set(project_tmp, count_set)))

    assert code == 2 and "converts no ENTITY text" in capsys.readouterr().err


@pytest.mark.parametrize("provider", ["claude", "local"])
def test_a_run_of_a_set_that_converts_nothing_is_refused_before_the_preflight(
    provider: str,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    count_set = english_set(project_tmp)
    relative = write_set(project_tmp, count_set)
    configured = (
        load(profile("claude", count_set)) if provider == "claude" else local_profile(count_set)
    )
    patch_profile(monkeypatch, configured, project_tmp)
    monkeypatch.setattr(clients_module, "cloud_concept_client_factory", no_client)
    monkeypatch.setattr("image_correction.gpu_preflight.enforce_preflight", no_preflight)
    extra = ["--max-concept-calls", "3"] if provider == "claude" else []

    code = script.main(run_args(project_tmp, relative, "--output", "runs/x.json", *extra))

    assert code == 2 and "converts no ENTITY text" in capsys.readouterr().err
    assert not (project_tmp / "runs").exists()


# ------------------------------------------------------- a cloud run past the static refusals


def test_a_cloud_run_passes_the_preflight_with_the_sam_group_and_forwards_its_ceiling(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = two_conversions(project_tmp)
    relative = write_set(project_tmp, count_set)
    configured = load(profile("claude", count_set))
    patch_profile(monkeypatch, configured, project_tmp)
    bindings: list[Any] = []
    forwarded: list[int | None] = []

    def preflight(_root: Any, _profile: Any, binding: Any, **_kwargs: Any) -> None:
        bindings.append(binding)

    def sam_run(
        resolved: Any, scope: Any, concurrency: int, call_ceiling: int | None = None
    ) -> CountQualificationReport:
        forwarded.append(call_ceiling)
        return run(project_tmp, scope, resolved.settings, factory_of(registered_verifier(scope)))

    monkeypatch.setattr("image_correction.gpu_preflight.enforce_preflight", preflight)
    monkeypatch.setattr("image_correction.gpu_preflight.runtime_gpu_ids", lambda *_a: ())
    monkeypatch.setattr(script, "_run_sam", sam_run)

    code = script.main(
        run_args(
            project_tmp,
            relative,
            "--output",
            "runs/x.json",
            "--max-concept-calls",
            "3",
            "--concurrency",
            "2",
        )
    )

    captured = capsys.readouterr()
    assert code == 0, captured.err
    printed = json.loads(captured.out)
    assert printed["status"] == "passed"
    assert forwarded == [3]
    (binding,) = bindings
    assert binding.groups == ("sam3",) and binding.run_kind == "count_verifier_qualification"
    assert (project_tmp / "runs" / "x.json").is_file()

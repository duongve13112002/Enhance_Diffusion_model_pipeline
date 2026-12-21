"""Decision 950 (R-261, R-234, R-260): the reference-identity judge is a configured route.

``generation_pipeline.acceptance.identity_judge`` names the provider, model, per-job call cap and
call timeout of the judgement of candidate-versus-reference identity. Three layers are tested:

* the settings layer: every field declared, the local and cloud shapes, the load-time gates of a
  cloud provider (listing, model, cloud policy, SDK retries, window grant, summed capacity);
* the route (``generation_identity_judge``): fail-closed allowlist invariant, a judge call returns
  text only when admission, the job cap, the deadline, releasability and the digest-bound reply
  all hold, otherwise the keywords of that call are ``unknown`` and never ``match``;
* the real ``ClaudeReferenceVerifier`` past its client setup (the live refusal of decision 945:
  a label with a space), the labels are in the wire alphabet.

Labelled doubles only (provider callable, Claude controller); nothing here is live inference.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.claude_reference_verifier as claude_module
import image_correction.generation_identity_judge as judge_module
from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.auto_reference_audit import JudgeReply, JudgeReplyError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_reference_verifier import ClaudeReferenceVerifier
from image_correction.claude_settings import CLAUDE_REFERENCE_VERIFY_ROLE, ClaudeSettings
from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED
from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationIdentityJudgeSettings,
    RuntimeSettings,
)
from image_correction.generation_acceptance import (
    IdentityEvidence,
    judge_reference_identity,
)
from image_correction.generation_identity_judge import (
    BoundIdentityJudge,
    IdentityJudgeRecord,
    IdentityJudgeRoute,
    judge_provenance,
    local_identity_call,
)
from image_correction.generation_pipeline import verdict_summary
from image_correction.generation_pipeline_runtime import identity_judge_route_from_settings
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.qwen_client import InlineImageAttachment
from tests.config_factories import generation_acceptance_payload, generation_identity_judge_payload
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    generation_candidate,
    identity_evidence,
    make_report,
    reference_item,
)
from tests.unit.test_claude_primary_rewrite_755 import FakeController, FakeManifest
from tests.unit.test_generation_acceptance import IDS, LEDGER, PROMPT, judge_candidate
from tests.unit.test_generation_verifier_select import composed, overlay_payload
from tests.unit.test_named_primary_window_755 import r6e_raw

pytestmark = pytest.mark.usefixtures("no_network")

OWNER = f"{JOB_ID}-c0"
CLAUDE_MODEL = "claude-haiku-5-5"


# ----------------------------------------------------------------------------- the settings layer


def judge_settings(**overrides: object) -> GenerationIdentityJudgeSettings:
    return GenerationIdentityJudgeSettings.model_validate(
        generation_identity_judge_payload(**overrides)
    )


def cloud_settings(**overrides: object) -> GenerationIdentityJudgeSettings:
    values: dict[str, object] = {
        "provider_id": "claude",
        "model_id": CLAUDE_MODEL,
        "vlm_stage": None,
        "max_calls_per_job": 3,
    }
    values.update(overrides)
    return judge_settings(**values)


@pytest.mark.parametrize("field_name", sorted(GenerationIdentityJudgeSettings.model_fields))
def test_every_identity_judge_field_must_be_declared(field_name: str) -> None:
    payload = generation_identity_judge_payload()
    del payload[field_name]
    with pytest.raises(ValidationError, match="must declare every setting"):
        GenerationIdentityJudgeSettings.model_validate(payload)


def test_the_acceptance_block_must_declare_the_identity_judge() -> None:
    payload = generation_acceptance_payload()
    del payload["identity_judge"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationAcceptanceSettings.model_validate(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"vlm_stage": "verification"},
        {"max_calls_per_job": 7},
        {"timeout_seconds": 11},
        {"provider_id": "claude", "model_id": CLAUDE_MODEL, "vlm_stage": None},
        {"provider_id": "gemini", "model_id": "gemini-3-flash", "vlm_stage": None},
    ],
)
def test_each_identity_judge_value_takes_a_non_default_value(overrides: dict[str, object]) -> None:
    changed = judge_settings(**overrides)
    assert changed != judge_settings()
    for key, value in overrides.items():
        assert getattr(changed, key) == value


@pytest.mark.parametrize(
    "overrides",
    [
        {"provider_id": "Claude"},
        {"provider_id": "has space"},
        {"provider_id": ""},
        {"timeout_seconds": 0},
        {"timeout_seconds": 1.5},
        {"max_calls_per_job": 0},
        {"max_calls_per_job": -1},
        {"max_calls_per_job": True},
        {"vlm_stage": "other"},
        # local: a model id would name a model the stage does not serve; the stage is required
        {"model_id": "qwen35-2b"},
        {"vlm_stage": None},
    ],
)
def test_an_invalid_identity_judge_value_is_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        judge_settings(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [{"model_id": None}, {"vlm_stage": "audit"}],
)
def test_a_cloud_identity_judge_needs_a_model_and_no_stage(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="needs model_id and no vlm_stage"):
        cloud_settings(**overrides)


def test_a_cloud_identity_judge_may_declare_an_unlimited_cap() -> None:
    assert cloud_settings(max_calls_per_job=None).max_calls_per_job is None


# ---- the load-time gates of a cloud provider (real profile, arm window)


def runtime_raw(
    provider: str = "claude", *, reference: str = "claude", **identity: object
) -> dict[str, Any]:
    """The Haiku primary-arm overlay profile with the identity judge routed to ``provider`` and
    the reference verification to ``reference``."""

    raw = overlay_payload()
    check = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    check.update(provider_id=reference, max_calls_per_job=3)
    block = raw["generation_pipeline"]["acceptance"]["identity_judge"]
    block.update(
        provider_id=provider,
        model_id=raw["claude"]["escalation"]["model_id"],
        vlm_stage=None,
        max_calls_per_job=2,
    )
    block.update(identity)
    return raw


def load(raw: dict[str, Any]) -> RuntimeSettings:
    # Decision 1011: each used role binds the one backend its fields name.
    return RuntimeSettings.model_validate(bind_used_roles(raw))


def test_the_committed_overlay_loads_with_a_local_identity_judge() -> None:
    settings = load(overlay_payload())
    assert settings.generation_pipeline is not None
    judge = settings.generation_pipeline.acceptance.identity_judge
    assert (judge.provider_id, judge.vlm_stage, judge.model_id) == ("local", "audit", None)


def test_a_claude_identity_judge_loads_in_the_arm_window_and_sums_the_role_calls() -> None:
    settings = load(runtime_raw())
    pipeline = settings.generation_pipeline
    assert pipeline is not None
    reference = pipeline.retrieval.reference_verification
    assert reference.provider_id == "claude"
    with_identity = pipeline.reference_role_calls("claude")
    without = load(runtime_raw("local", model_id=None, vlm_stage="audit")).generation_pipeline
    assert without is not None
    assert with_identity is not None and with_identity == without.reference_role_calls("claude") + 2


def test_an_unlimited_identity_cap_makes_the_summed_role_calls_unlimited() -> None:
    pipeline = load(runtime_raw(max_calls_per_job=None)).generation_pipeline
    assert pipeline is not None
    assert pipeline.reference_role_calls("claude") is None


def test_a_local_identity_judge_adds_no_claude_role_calls() -> None:
    local = load(runtime_raw("local", model_id=None, vlm_stage="audit")).generation_pipeline
    assert local is not None
    reference = local.retrieval.reference_verification
    assert reference.mode == "on" and reference.calls_per_job is not None
    assert local.reference_role_calls("claude") == reference.calls_per_job


def listing_only(raw: dict[str, Any], providers: list[str]) -> dict[str, Any]:
    raw["verification"]["attesting_providers"] = providers
    return raw


def test_an_unlisted_cloud_identity_judge_is_refused_at_load() -> None:
    raw = runtime_raw()
    # A local reference check keeps the reference gate satisfied; only the identity judge is left
    # unlisted (decision 537: its verdict gates a pass).
    raw["generation_pipeline"]["retrieval"]["reference_verification"]["provider_id"] = "local"
    raw["verification"].update(provider_id="local", model_id="qwen35-2b")
    listing_only(raw, ["local"])
    with pytest.raises(ValidationError, match=r"identity_judge provider claude must be listed"):
        load(raw)


def test_a_cloud_identity_judge_with_another_model_than_its_window_is_refused() -> None:
    with pytest.raises(ValidationError, match=r"model_id must equal claude\.escalation\.model_id"):
        load(runtime_raw(model_id="claude-haiku-4-5"))


def test_a_cloud_identity_judge_needs_cloud_permission() -> None:
    raw = runtime_raw()
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError):
        load(raw)


def test_a_cloud_identity_judge_refuses_sdk_retries_the_window_would_not_count() -> None:
    raw = runtime_raw()
    raw["claude"]["sdk_max_retries"] = 1
    with pytest.raises(ValidationError, match="sdk_max_retries"):
        load(raw)


def test_a_claude_identity_judge_needs_the_reference_role_in_the_window() -> None:
    raw = overlay_payload(claude_verifier=False)  # the arm window without the reference role
    raw["generation_pipeline"]["acceptance"]["identity_judge"].update(
        provider_id="claude", model_id=raw["claude"]["escalation"]["model_id"], vlm_stage=None
    )
    with pytest.raises(ValidationError, match="reference_verify_primary"):
        load(raw)


def test_an_unknown_identity_provider_is_refused_by_name_and_never_served_locally() -> None:
    with pytest.raises(ValidationError, match="openai"):
        load(runtime_raw("openai", model_id="gpt-x-model"))


def test_the_arm_window_must_hold_the_summed_calls() -> None:
    window = runtime_raw()["claude"]["escalation"]["budget"]["max_calls_per_job"]
    assert isinstance(window, int)
    # The reference verification's validator also sums the identity judge's calls ...
    with pytest.raises(ValidationError, match="plus the second look's and the identity judge's"):
        load(runtime_raw(max_calls_per_job=window + 1))
    # ... and the identity judge's own validator holds when only it books the role.
    raw = runtime_raw(max_calls_per_job=window + 1, reference="local")
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    with pytest.raises(ValidationError, match="cannot hold the identity judge's calls"):
        load(raw)
    assert load(runtime_raw(max_calls_per_job=window - 3, reference="local")).generation_pipeline


def test_a_gemini_identity_judge_needs_its_window_stage() -> None:
    raw = runtime_raw("gemini", model_id="gemini-3-flash")
    raw["verification"]["attesting_providers"] = ["local", "claude", "gemini"]
    with pytest.raises(ValidationError, match="reference_verify"):
        load(raw)


# ----------------------------------------------------------------------------- the route


@dataclass
class Provider:
    """Labelled double of a ``ReferenceVerifyCallable``: answers a scripted verdict per keyword."""

    verdicts: Mapping[str, str] = field(default_factory=dict)
    default: str = "match"
    model: str = "judge-model-1"
    fail: Exception | None = None
    unbound: bool = False
    models: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        self.calls.append(
            {
                "images": tuple(images),
                "owner_run_id": owner_run_id,
                "timeout_seconds": timeout_seconds,
                "payload": json.loads(user_text),
            }
        )
        if self.fail is not None:
            raise self.fail
        listed = [item["keyword_id"] for item in json.loads(user_text)["keywords"]]
        content = json.dumps(
            {
                "verdicts": [
                    {
                        "keyword_id": key,
                        "reference_consistency": "consistent",
                        "verdict": self.verdicts.get(key, self.default),
                    }
                    for key in listed
                ]
            }
        )
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        model = self.models.pop(0) if self.models else self.model
        return VerifierReply(content, "0" * 64 if self.unbound else digest, model)


def route_for(
    provider: Callable[..., VerifierReply],
    *,
    settings: GenerationIdentityJudgeSettings | None = None,
    admission: Callable[..., str | None] | None = None,
) -> IdentityJudgeRoute:
    chosen = settings or cloud_settings()

    def admitted(**_: Any) -> None:
        return None

    if admission is None and chosen.provider_id != "local":
        admission = admitted
    return IdentityJudgeRoute(
        chosen,
        provider,  # type: ignore[arg-type]
        admission,
    )


def bind(
    route: IdentityJudgeRoute,
    *,
    job_id: str = JOB_ID,
    allow_cloud: bool = True,
    remaining: Callable[[], float] | None = None,
    original_prompt_sha256: str = "1" * 64,
) -> BoundIdentityJudge:
    from tests.support.generation_media import fixture_media_authority

    allowed = tuple(
        reference_item("fixture", color, ("fixture",)).image.descriptor.sha256
        for color in (*(f"#11223{index}" for index in range(1, 9)), "#223344")
    )
    return route.bind(
        job_id=job_id,
        allow_cloud=allow_cloud,
        original_prompt_sha256=original_prompt_sha256,
        remaining_seconds=remaining,
        media_authority=fixture_media_authority(job_id, original_prompt_sha256, allowed),
    )


def judge(
    bound: BoundIdentityJudge,
    *,
    keywords: Sequence[str] = ("k1", "k2"),
    per_call: int = 4,
    extra: int = 0,
    owner: str = OWNER,
) -> IdentityEvidence:
    items = tuple(
        reference_item(key, f"#11223{index}", [f"R{index}"])
        for index, key in enumerate(keywords, 1)
    )
    return judge_reference_identity(
        bound,
        candidate=generation_candidate(0, "red"),
        references=items,
        max_references_per_call=per_call,
        max_extra_calls=extra,
        owner_run_id=owner,
    )


def verdicts(evidence: IdentityEvidence) -> list[tuple[str, str]]:
    return [(item.keyword_id, item.verdict) for item in evidence.items]


def test_a_cloud_route_judges_through_the_provider_and_records_what_judged() -> None:
    provider = Provider(verdicts={"k2": "mismatch"})
    evidence = judge(bind(route_for(provider)))
    assert verdicts(evidence) == [("k1", "match"), ("k2", "mismatch")]
    (call,) = provider.calls
    # Decision 950: the wire labels carry no space (a space was refused at Claude setup).
    assert [item.label for item in call["images"]] == ["CANDIDATE", "REF1", "REF2"]
    assert call["timeout_seconds"] == 300.0
    assert evidence.judge == IdentityJudgeRecord("claude", "judge-model-1", 1)
    assert evidence.judge is not None
    assert evidence.judge.record() == {
        "provider_id": "claude",
        "calls": 1,
        "model_id": "judge-model-1",
    }


def test_the_call_timeout_is_the_smaller_of_the_profile_value_and_the_remaining_wall() -> None:
    provider = Provider()
    judge(
        bind(
            route_for(provider, settings=cloud_settings(timeout_seconds=40)), remaining=lambda: 12.5
        )
    )
    assert provider.calls[0]["timeout_seconds"] == 12.5
    other = Provider()
    judge(
        bind(route_for(other, settings=cloud_settings(timeout_seconds=40)), remaining=lambda: 900.0)
    )
    assert other.calls[0]["timeout_seconds"] == 40.0


@pytest.mark.parametrize("remaining", [0.0, -3.0])
def test_an_expired_deadline_makes_no_call_and_leaves_every_keyword_unknown(
    remaining: float,
) -> None:
    provider = Provider()
    evidence = judge(bind(route_for(provider), remaining=lambda: remaining))
    assert provider.calls == []
    assert verdicts(evidence) == [("k1", "unknown"), ("k2", "unknown")]
    assert evidence.judge is not None
    assert evidence.judge.calls == 0 and evidence.judge.failures == ("deadline_expired",)


def test_the_per_job_call_cap_is_shared_by_every_candidate_and_never_becomes_a_match() -> None:
    provider = Provider()
    bound = bind(route_for(provider, settings=cloud_settings(max_calls_per_job=1)))
    first = judge(bound, owner=f"{JOB_ID}-c0")
    second = judge(bound, owner=f"{JOB_ID}-c1")
    assert len(provider.calls) == 1
    assert all(item == "match" for _, item in verdicts(first))
    assert verdicts(second) == [("k1", "unknown"), ("k2", "unknown")]
    assert second.judge is not None
    assert second.judge.calls == 0 and second.judge.failures == ("call_cap_reached",)
    assert not any(item.confirmed for item in second.items)


def test_the_cap_survives_a_new_bind_of_the_same_job_and_resets_on_release() -> None:
    provider = Provider()
    route = route_for(provider, settings=cloud_settings(max_calls_per_job=1))
    judge(bind(route))
    again = judge(bind(route), owner=f"{JOB_ID}-c1")
    assert verdicts(again) == [("k1", "unknown"), ("k2", "unknown")]
    route.release(JOB_ID)
    fresh = judge(bind(route), owner=f"{JOB_ID}-c2")
    assert all(item == "match" for _, item in verdicts(fresh))
    assert len(provider.calls) == 2


def test_the_cap_of_another_job_is_independent() -> None:
    provider = Provider()
    route = route_for(provider, settings=cloud_settings(max_calls_per_job=1))
    judge(bind(route, job_id="job-a"))
    other = judge(bind(route, job_id="job-b"))
    assert all(item == "match" for _, item in verdicts(other))


def test_extra_calls_stop_at_the_cap_and_only_the_unanswered_keywords_are_unknown() -> None:
    # Two references per call over four keywords make two calls; a cap of one answers the first.
    provider = Provider()
    bound = bind(route_for(provider, settings=cloud_settings(max_calls_per_job=1)))
    evidence = judge(bound, keywords=("k1", "k2", "k3", "k4"), per_call=2)
    assert len(provider.calls) == 1
    assert [value for _, value in verdicts(evidence)] == ["match", "match", "unknown", "unknown"]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ReferenceVerifierError("refused"), "vlm_refused"),
        (ReferenceVerifierError("timeout"), "vlm_timeout"),
        (RuntimeError("transport"), "call_failed"),
        (TimeoutError(), "call_failed"),
    ],
)
def test_a_refused_or_failed_call_is_unknown_with_a_closed_code(
    error: Exception, code: str
) -> None:
    provider = Provider(fail=error)
    evidence = judge(bind(route_for(provider)))
    assert verdicts(evidence) == [("k1", "unknown"), ("k2", "unknown")]
    assert evidence.judge is not None
    assert evidence.judge.failures == (code,) and evidence.judge.model_id is None
    assert evidence.judge.calls == 1


def test_a_reply_error_keeps_the_received_reply_as_evidence_and_the_keywords_unknown() -> None:
    content = "not json"
    digest = hashlib.sha256(content.encode()).hexdigest()
    provider = Provider(
        fail=JudgeReplyError("response_validation_failed", (JudgeReply(digest, content),))
    )
    evidence = judge(bind(route_for(provider)))
    assert verdicts(evidence) == [("k1", "unknown"), ("k2", "unknown")]
    assert digest in evidence.response_sha256s
    assert evidence.judge is not None
    assert evidence.judge.failures == ("vlm_response_validation_failed",)


def test_a_reply_whose_digest_is_not_its_text_is_never_trusted() -> None:
    provider = Provider(unbound=True)
    evidence = judge(bind(route_for(provider)))
    assert verdicts(evidence) == [("k1", "unknown"), ("k2", "unknown")]
    assert evidence.judge is not None
    assert evidence.judge.failures == ("reply_unbound",) and evidence.judge.model_id is None


def test_a_model_that_changes_within_a_job_is_refused() -> None:
    provider = Provider(models=["model-a", "model-b"])
    bound = bind(route_for(provider))
    first = judge(bound, keywords=("k1",))
    second = judge(bound, keywords=("k1",), owner=f"{JOB_ID}-c1")
    assert verdicts(first) == [("k1", "match")]
    assert verdicts(second) == [("k1", "unknown")]
    assert second.judge is not None
    assert second.judge.failures == ("model_inconsistent",)
    assert first.judge is not None and first.judge.model_id == "model-a"


@pytest.mark.parametrize("reply_model", ["", "m" * 257])
def test_a_reply_without_a_usable_model_is_refused(reply_model: str) -> None:
    evidence = judge(bind(route_for(Provider(model=reply_model))))
    assert evidence.judge is not None and evidence.judge.failures == ("reply_unbound",)
    assert all(item.verdict == "unknown" for item in evidence.items)


def test_a_cloud_admission_refusal_makes_no_call() -> None:
    provider = Provider()
    seen: dict[str, Any] = {}

    def refuse(**kwargs: Any) -> str:
        seen.update(kwargs)
        return "cloud_not_allowed"

    evidence = judge(bind(route_for(provider, admission=refuse), allow_cloud=False))
    assert provider.calls == []
    assert seen == {"allow_cloud": False, "original_prompt_sha256": "1" * 64}
    assert verdicts(evidence) == [("k1", "unknown"), ("k2", "unknown")]
    assert evidence.judge is not None
    assert evidence.judge.failures == ("admission_cloud_not_allowed",) and evidence.judge.calls == 0


def test_a_local_route_needs_no_admission_and_never_consults_it() -> None:
    provider = Provider()

    def refuse(**_: Any) -> str:
        raise AssertionError("a local identity judge has no cloud admission")

    evidence = judge(
        bind(route_for(provider, settings=judge_settings(), admission=refuse), allow_cloud=False)
    )
    assert all(item == "match" for _, item in verdicts(evidence))
    assert evidence.judge is not None and evidence.judge.provider_id == "local"


def test_a_guarded_automatic_reference_never_leaves_for_a_cloud_provider() -> None:
    provider = Provider()
    bound = bind(route_for(provider))
    candidate = generation_candidate(0, "red").image
    reference = reference_item("k1", "#112233", ["R1"]).image
    carrier = AutomaticReferenceImage(
        reference.descriptor,
        SimpleNamespace(),  # type: ignore[arg-type]
    )
    images = (
        InlineImageAttachment(
            "CANDIDATE",
            candidate.descriptor.image_id,
            candidate.descriptor.sha256,
            "image/png",
            candidate.descriptor.size.width,
            candidate.descriptor.size.height,
            candidate.data,
        ),
        InlineImageAttachment(
            "REF1",
            reference.descriptor.image_id,
            reference.descriptor.sha256,
            "image/png",
            reference.descriptor.size.width,
            reference.descriptor.size.height,
            carrier,
        ),
    )
    with pytest.raises(judge_module.IdentityCallRefusedError, match="reference_not_releasable"):
        bound(
            system_text="s",
            user_text="{}",
            images=images,
            owner_run_id=OWNER,
            response_schema={},
        )
    assert provider.calls == []
    record = bound.identity_judge_record(OWNER)
    assert record.failures == ("reference_not_releasable",) and record.calls == 0


def test_a_lost_reference_authority_propagates_and_is_not_swallowed() -> None:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    provider = Provider(fail=AutoReferenceRevokedError("revoked"))
    with pytest.raises(AutoReferenceRevokedError):
        judge(bind(route_for(provider)))


def test_the_record_of_a_candidate_never_asked_has_no_calls() -> None:
    bound = bind(route_for(Provider()))
    assert bound.identity_judge_record("never-asked") == IdentityJudgeRecord("claude", None, 0)
    assert judge_provenance(Provider(), OWNER) is None
    assert judge_provenance(bound, "never-asked") == IdentityJudgeRecord("claude", None, 0)


@pytest.mark.parametrize(
    "bad",
    [
        {"provider_id": ""},
        {"model_id": ""},
        {"model_id": "m" * 257},
        {"calls": -1},
        {"calls": True},
        {"failures": ("Bad Code",)},
        {"failures": tuple(f"code_{index}" for index in range(9))},
        {"failures": ["call_failed"]},
    ],
)
def test_a_record_outside_its_vocabulary_is_refused(bad: dict[str, object]) -> None:
    values: dict[str, Any] = {"provider_id": "claude", "model_id": "m", "calls": 0, "failures": ()}
    values.update(bad)
    with pytest.raises(ValueError, match="outside its vocabulary"):
        IdentityJudgeRecord(**values)


def test_identity_evidence_refuses_a_judge_record_of_another_type() -> None:
    candidate = generation_candidate(0, "red")
    items = (reference_item("k1", "#112233", ["R1"]),)
    good = identity_evidence(candidate, items)
    fields: dict[str, Any] = {name: getattr(good, name) for name in good.__dataclass_fields__}
    fields["judge"] = "claude"
    with pytest.raises((TypeError, ValueError)):
        IdentityEvidence(**fields)


# ----------------------------------------------------------------------------- the job record


def summary_of(judge_callable: Any | None) -> dict[str, Any]:
    """The ``verdict_summary`` of a candidate whose identity a judge (or a hand-built evidence
    without a judge record) produced."""

    candidate = generation_candidate(0, "red")
    refs = (
        reference_item("k1", "#112233", [IDS[0]]),
        reference_item("k2", "#223344", [IDS[3]]),
    )
    if judge_callable is None:
        evidence = identity_evidence(candidate, refs)
    else:
        evidence = judge_reference_identity(
            judge_callable,
            candidate=candidate,
            references=refs,
            max_references_per_call=4,
            max_extra_calls=0,
            owner_run_id=OWNER,
        )
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs),
        references=refs,
        identity=evidence,
    )
    return verdict_summary(verdict, 1)


def test_the_job_record_names_the_provider_and_model_that_judged_identity() -> None:
    summary = summary_of(bind(route_for(Provider())))
    assert summary["identity_judge"] == {
        "provider_id": "claude",
        "calls": 1,
        "model_id": "judge-model-1",
    }
    assert (summary["identity_total"], summary["identity_matches"]) == (2, 2)


def test_a_failed_identity_judge_is_recorded_and_the_candidate_is_not_confirmed() -> None:
    summary = summary_of(bind(route_for(Provider(fail=ReferenceVerifierError("refused")))))
    assert summary["identity_judge"] == {
        "provider_id": "claude",
        "calls": 1,
        "failures": ["vlm_refused"],
    }
    assert summary["identity_matches"] == 0 and summary["passed"] is False


def test_a_verdict_without_a_judge_record_adds_no_identity_judge_row() -> None:
    assert "identity_judge" not in summary_of(None)


# ----------------------------------------------------------------------------- the local provider


def test_the_local_provider_wraps_one_stage_completion_and_reports_its_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_inline(context: Any, **kwargs: Any) -> tuple[str, str]:
        seen["context"] = context
        seen.update(kwargs)
        kwargs["on_model"]("qwen35-2b")
        return "text", hashlib.sha256(b"text").hexdigest()

    monkeypatch.setattr(judge_module, "inline_judgement", fake_inline)
    marker = object()
    call = local_identity_call(lambda: marker, stage="audit")
    reply = call(
        system_text="s",
        user_text="u",
        images=(),
        owner_run_id="owner",
        response_schema={"type": "object"},
        timeout_seconds=9.0,
    )
    assert reply == VerifierReply("text", hashlib.sha256(b"text").hexdigest(), "qwen35-2b")
    assert seen["stage"] == "audit" and seen["timeout_seconds"] == 9.0
    assert seen["owner_run_id"] == "owner"


def test_a_local_reply_without_a_reported_model_is_not_bound_and_stays_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        judge_module,
        "inline_judgement",
        lambda *_, **__: ("text", hashlib.sha256(b"text").hexdigest()),
    )
    call = local_identity_call(lambda: None, stage="audit")
    evidence = judge(bind(IdentityJudgeRoute(judge_settings(), call)))
    assert all(item.verdict == "unknown" for item in evidence.items)
    assert evidence.judge is not None and evidence.judge.failures == ("reply_unbound",)


# ----------------------------------------------------------------------------- real Claude client


class ClaudeControllerDouble(FakeController):
    """Labelled double of the Claude controller: answers every keyword of the request ``match``
    (the transport sends nothing) and records the request it was given."""

    def __init__(self, settings: ClaudeSettings) -> None:
        super().__init__(settings, receipt={"response_identity_verified": True, "images": []})
        self.ledger = SimpleNamespace(
            named_role_remaining=lambda role: 40 if role == CLAUDE_REFERENCE_VERIFY_ROLE else 0
        )

    def allows(self, role: str) -> bool:
        return self.client.settings.escalation.allows(role)

    async def complete(self, request: Any, validator: Any, **kwargs: Any) -> Any:
        self.calls.append({"request": request, **kwargs})
        keywords = [item["keyword_id"] for item in json.loads(request.user_text)["keywords"]]
        content = json.dumps(
            {
                "verdicts": [
                    {"keyword_id": key, "reference_consistency": "consistent", "verdict": "match"}
                    for key in keywords
                ]
            }
        )
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        return SimpleNamespace(content=content, sha256=digest, receipt=self._receipt)


def claude_route(controller: ClaudeControllerDouble) -> IdentityJudgeRoute:
    grant = controller.client.settings.escalation.named_primary_roles
    assert grant is not None
    verifier = ClaudeReferenceVerifier(
        controller=controller,  # type: ignore[arg-type]
        manifest=FakeManifest(grant.job_manifest_sha256),  # type: ignore[arg-type]
        named_primary_role_cap=4,
    )
    return IdentityJudgeRoute(
        cloud_settings(model_id=controller.model_id), verifier, verifier.admission_refusal
    )


@pytest.mark.parametrize("keywords", [("k1",), ("k1", "k2")])
def test_the_identity_judge_passes_the_real_claude_client_setup_with_a_granted_role(
    keywords: Sequence[str],
) -> None:
    from tests.unit.test_claude_primary_rewrite_755 import ORIGINAL_SHA

    controller = ClaudeControllerDouble(ClaudeSettings.model_validate(r6e_raw()))
    evidence = judge(
        bind(claude_route(controller), original_prompt_sha256=ORIGINAL_SHA), keywords=keywords
    )
    assert [value for _, value in verdicts(evidence)] == ["match"] * len(keywords)
    (call,) = controller.calls
    request = call["request"]
    assert request.role == CLAUDE_REFERENCE_VERIFY_ROLE
    assert [item.label for item in request.images] == [
        "CANDIDATE",
        *(f"REFERENCE:REF{index}" for index in range(1, len(keywords) + 1)),
    ]
    assert len({item.image_id for item in request.images}) == len(request.images)
    assert evidence.judge is not None
    assert evidence.judge.provider_id == "claude" and evidence.judge.calls == 1
    assert evidence.judge.model_id is not None


def test_the_old_reference_label_with_a_space_was_what_the_live_job_refused_at_setup() -> None:
    # The failure class (decision 945 slfix, live job lr779-gen-vn-01-r34): a label outside the
    # Claude alphabet becomes the closed setup refusal, the keywords stay unknown, no call goes.
    from tests.unit.test_claude_primary_rewrite_755 import ORIGINAL_SHA

    controller = ClaudeControllerDouble(ClaudeSettings.model_validate(r6e_raw()))
    route = claude_route(controller)
    verifier = route.call

    def spaced(*, images: Sequence[InlineImageAttachment], **kwargs: Any) -> VerifierReply:
        relabelled = tuple(
            InlineImageAttachment(
                "REFERENCE 1" if item.label != "CANDIDATE" else item.label,
                item.image_id,
                item.sha256,
                item.media_type,
                item.width,
                item.height,
                item.content,
            )
            for item in images
        )
        return verifier(images=relabelled, **kwargs)  # type: ignore[call-arg]

    evidence = judge(
        bind(
            IdentityJudgeRoute(route.settings, spaced, route.admission),
            original_prompt_sha256=ORIGINAL_SHA,
        )
    )
    assert all(item.verdict == "unknown" for item in evidence.items)
    assert evidence.judge is not None
    assert evidence.judge.failures == ("vlm_claude_setup_refused",)
    assert controller.calls == []


# ----------------------------------------------------------------------------- the composition


def stub_resolved(provider: str, attesting: tuple[str, ...] = ("local", "claude")) -> Any:
    judge_block = SimpleNamespace(
        provider_id=provider, vlm_stage="audit" if provider == "local" else None, model_id=None
    )
    pipeline = SimpleNamespace(acceptance=SimpleNamespace(identity_judge=judge_block))
    return SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=pipeline,
            verification=SimpleNamespace(attesting_providers=attesting),
        )
    )


def test_the_local_provider_composes_the_stage_client_and_no_admission_rule() -> None:
    settings = judge_settings()
    resolved = stub_resolved("local")
    resolved.settings.generation_pipeline.acceptance.identity_judge = settings
    route = identity_judge_route_from_settings(
        resolved, stage_contexts={"audit": lambda: None}, ledger=None
    )
    assert callable(route.call) and route.admission is None and route.settings is settings


def test_a_local_provider_without_its_stage_context_is_refused_by_name() -> None:
    with pytest.raises(ClaudeSetupError, match="vlm_provider_unavailable"):
        identity_judge_route_from_settings(
            stub_resolved("local"), stage_contexts={"verification": lambda: None}, ledger=None
        )


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_an_unlisted_cloud_identity_provider_composes_nothing(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("an unlisted provider must compose no verifier")

    monkeypatch.setattr(claude_module, "claude_reference_verifier_from_settings", refuse)
    with pytest.raises(ClaudeSetupError, match="identity_judge_not_listed"):
        identity_judge_route_from_settings(
            stub_resolved(provider, attesting=("local",)), stage_contexts={}, ledger=None
        )


def test_the_composition_refuses_an_unknown_identity_provider_by_name() -> None:
    with pytest.raises(ClaudeSetupError, match=r"identity_judge\.provider_id 'openai'"):
        identity_judge_route_from_settings(
            stub_resolved("openai", attesting=("local", "claude", "openai")),
            stage_contexts={"audit": lambda: None},
            ledger=None,
        )


def test_the_claude_provider_composes_the_arm_verifier_and_its_admission_rule(
    project_tmp: Path,
) -> None:
    resolved, ledger = composed(project_tmp, runtime_raw())
    route = identity_judge_route_from_settings(resolved, stage_contexts={}, ledger=ledger)
    assert isinstance(route.call, ClaudeReferenceVerifier)
    assert route.admission is not None
    # A job that did not allow cloud use is refused before any call (fail-closed admission).
    assert route.admission(allow_cloud=False, original_prompt_sha256="0" * 64) == CLOUD_NOT_ALLOWED
    provider = Provider()
    refused = judge(
        bind(IdentityJudgeRoute(route.settings, provider, route.admission), allow_cloud=False)
    )
    assert provider.calls == []
    assert all(item.verdict == "unknown" for item in refused.items)
    assert refused.judge is not None
    assert refused.judge.failures[0].startswith("admission_")

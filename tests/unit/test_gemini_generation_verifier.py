"""The Gemini generation verifier inside its own ``gemini_vlm`` stage (T64 slice D, decision 1214).

CPU only: the profile is dev plus the tracked example overlay, the ledger and the pinned job list
are real files below the test's project directory, the SDK client is the labelled ``FakeClient``
double, the key an owned dummy and ``no_network`` fails any test that opens a socket. Nothing here
is live evidence.

Invariants: a candidate is verified by Gemini only when the profile grants the stage
``generation_verifier`` and lists ``gemini`` in the role's own attester list; a refusal spends
nothing and no other verifier answers; a clock that passes the job deadline never leaves a debit
without a send; a verdict is accepted only for the exact request the pipeline stage built.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    GenerationVerifierSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    _verify_attestation_listings,
)
from image_correction.gemini_generation_observation import (
    REFUSAL_GEMINI_BINDING,
    REFUSAL_GEMINI_IDENTITY,
    REFUSAL_GEMINI_REPEATED,
    GeminiGenerationVerifierTransport,
)
from image_correction.gemini_vlm_manifest import gemini_manifest_document
from image_correction.gemini_vlm_provider import GeminiVlmProvider, gemini_provider_from_settings
from image_correction.gemini_vlm_settings import (
    GEMINI_VLM_STAGE_MODE_SETS,
    GEMINI_VLM_STAGES,
    GeminiVlmSettings,
)
from image_correction.generation_acceptance import (
    GenerationCountGate,
    build_generation_verification_request,
)
from image_correction.generation_pipeline import (
    PlanOutcome,
    RequestImage,
    StageContext,
    StageReviewError,
)
from image_correction.generation_pipeline_runtime import build_production_stages
from image_correction.generation_verifier_route import (
    REFUSAL_GEMINI_LEDGER,
    REFUSAL_VERIFIER_NOT_LISTED,
    GeminiGenerationVerifierSource,
)
from image_correction.image_transfer import ImageTransferLog
from image_correction.paths import ProjectPaths
from image_correction.requirement_planner import PlannerImage
from image_correction.user_supplied_references import UserSuppliedReference
from image_correction.visual_composition import VisualEvidenceStore
from image_correction.visual_verifier import (
    VisualImageAttachment,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
)
from image_correction.vlm_backends import compile_role_leaves
from image_correction.vlm_providers import ProviderSetupError
from image_correction.window_refusal import WindowRefusedError
from tests.support.generation_media import fixture_media_authority
from tests.support.generation_verifier_doubles import claude_reply
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import ROOT
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedTransport,
    generation_candidate,
    reference_item,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import GENERATOR, resolved_submission
from tests.unit.test_claude_escalation import merged
from tests.unit.test_gemini_vlm_provider import DUMMY_KEY, FakeClient, response, write_key
from tests.unit.test_gemini_vlm_retry import Script, limited
from tests.unit.test_generation_pipeline_runtime import JOB, stages
from tests.unit.test_generation_verifier_select import requirement_runtime_of

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/gemini-generation-verifier.example.yaml"
MODEL = "gemini-3.1-flash-lite"
STAGE = "generation_verifier"
POLICY = "generation_pipeline.generation_verifier"
PROMPT, LEDGER = tags_ledger(PROMPT_TAGS)
ROW = (LEDGER.requirements[0].id,)
SIZE = (256, 256)  # the smallest picture the overlay's transfer rule sends unchanged
UNUSED_OR_UNGRANTED = (
    "stages lists generation_verifier exactly when the generation verifier is gemini"
)


# --- profile builders ---


@cache
def documents() -> tuple[dict[str, Any], dict[str, Any]]:
    """The base profile and the overlay, parsed once; ``merged`` copies what it returns."""

    return (
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8")),
        yaml.safe_load(OVERLAY.read_text(encoding="utf-8")),
    )


def profile_raw() -> dict[str, Any]:
    return copy.deepcopy(profile_document())


@cache
def profile_document() -> dict[str, Any]:
    base, overlay = documents()
    raw = merged(base, overlay)
    raw["gemini"]["approved_models"] = sorted({*base["gemini"]["approved_models"], MODEL})
    raw["gemini_vlm"]["enabled"] = True
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    # The other roles an enabled dev pipeline uses stay on the local backend; this lane's own
    # binding comes from the overlay alone, so the helper must not have touched it.
    bound = bind_used_roles(copy.deepcopy(raw))
    assert bound["vlm_role_backends"][STAGE] == raw["vlm_role_backends"][STAGE] == "gemini_vlm"
    return bound


def changed(path: str, value: Any, raw: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = profile_raw() if raw is None else copy.deepcopy(raw)
    node = raw
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    node[leaf] = value
    return raw


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


@cache
def loaded_once(text: str) -> RuntimeSettings:
    """One load per distinct profile text: the settings are immutable, the load is slow."""

    return load(json.loads(text))


def refused(raw: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        load(raw)


# --- runtime rig ---


@dataclass
class Rig:
    root: Path
    resolved: ResolvedRuntimeSettings
    behaviour: Any
    clients: list[FakeClient] = field(default_factory=list)

    def factory(self, **_: Any) -> FakeClient:
        client = FakeClient(self.behaviour)
        self.clients.append(client)
        return client

    def source(self) -> GeminiGenerationVerifierSource:
        return GeminiGenerationVerifierSource(self.resolved, client_factory=self.factory)

    @property
    def calls(self) -> list[dict[str, Any]]:
        return [call for client in self.clients for call in client.models.calls]

    def rows(self) -> list[tuple[str, str]]:
        """(stage, state) of every reservation of the window, oldest first."""

        path = self.root / self.resolved.settings.gemini_vlm.ledger.path  # type: ignore[union-attr]
        with closing(sqlite3.connect(path)) as connection:
            return connection.execute(
                "SELECT stage, state FROM gemini_vlm_reservations ORDER BY rowid"
            ).fetchall()

    def debits(self) -> int:
        """Reservations that count against the window (a cancelled row costs nothing)."""

        return sum(state != "cancelled" for _, state in self.rows())


def request_of(
    index: int = 0,
    *,
    references: tuple[Any, ...] = (),
    job_id: str = JOB,
    planned: tuple[str, Any] = (PROMPT, LEDGER),
    **changes: Any,
) -> Any:
    request = build_generation_verification_request(
        job_id=job_id,
        candidate=generation_candidate(index, "red", size=SIZE),
        ledger=planned[1],
        original_prompt=planned[0],
        references=references,
        planner_provider_id="local",
        planner_model_id="qwen35-2b",
        allow_cloud=True,
    )
    return request.model_copy(update=changes) if changes else request


def reply_text(request: Any, **kwargs: Any) -> str:
    return str(claude_reply(request, **kwargs).content[0].text)


def rig_for(
    root: Path,
    behaviour: Any = None,
    *,
    raw: dict[str, Any] | None = None,
    jobs: tuple[tuple[str, str], ...] = (("generate", LEDGER.original_prompt_sha256),),
) -> Rig:
    raw = profile_raw() if raw is None else copy.deepcopy(raw)
    # The ledger reads the real clock: this month and the next carry an explicit "no USD cap".
    today = datetime.now(UTC)
    months = (today, today + timedelta(days=31))
    raw["gemini_vlm"]["usd"]["monthly_credit_usd"] = {f"{day:%Y-%m}": None for day in months}
    window = raw["gemini_vlm"]["window"]
    unpinned = GeminiVlmSettings.model_validate(raw["gemini_vlm"])
    data = gemini_manifest_document(
        window["authorizing_decision"], list(jobs), unpinned.arm_limits()
    )
    window["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    path = root / window["job_manifest_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    shutil.copytree(ROOT / "prompts/vlm", root / "prompts/vlm", dirs_exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    resolved = ResolvedRuntimeSettings(
        settings=loaded_once(json.dumps(raw)),
        project_paths=ProjectPaths(root),
        managed_paths={},
        credential_paths={},
        component_paths={},
    )
    answer = response(reply_text(request_of())) if behaviour is None else behaviour
    return Rig(root, resolved, answer)


async def verify(
    source: GeminiGenerationVerifierSource,
    *requests: Any,
    expected: tuple[Any, ...] | None = None,
    allow_cloud: bool = True,
    deadline: float | None = None,
    job_id: str = JOB,
    job_mode: str | None = "generate",
    prompt_sha256: str = LEDGER.original_prompt_sha256,
    is_active: Callable[[], bool] | None = None,
) -> tuple[dict[str, Any], list[Any]]:
    record = source.new_record()
    outcomes: list[Any] = []
    async with source.session(
        job_id=job_id,
        job_mode=job_mode,
        allow_cloud=allow_cloud,
        original_prompt_sha256=prompt_sha256,
        record=record,
        expected_requests={
            item.request_id: item for item in (requests if expected is None else expected)
        },
        is_active=is_active,
    ) as verifier:
        for request in requests:
            try:
                outcomes.append(
                    await verifier.verify_generation_live(
                        request,
                        deadline_monotonic=time.monotonic() + 60 if deadline is None else deadline,
                    )
                )
            except VisualVerifierError as error:
                outcomes.append(error)
    return record.as_record(), outcomes


async def accept(
    rig: Rig,
    *,
    source: GeminiGenerationVerifierSource | None = None,
    deadline: float | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    plan: Any = LEDGER,
    references: tuple[Any, ...] = (),
    **edit: Any,
) -> tuple[Any, dict[str, Any], ScriptedTransport]:
    """One candidate through the ordinary acceptance entry point of the production stages.

    ``edit`` holds the request images of a typed edit (``input_image``, ``user_references``); its
    one candidate is then the adopted source, as the pipeline hands it over."""

    candidate = generation_candidate(0, "red", size=SIZE)
    submission = resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, True)
    shown = tuple(item.sha256 for item in edit.get("user_references") or ())
    blue = generation_candidate(5, "blue", size=SIZE).image
    context_fields: dict[str, Any] = {}
    if edit:
        submission = replace(submission, requested=replace(submission.requested, **edit), **edit)
        context_fields = {
            "planning_source": PlannerImage(
                image_id="source",
                sha256=candidate.expected_sha256,
                media_type="image/png",
                width=SIZE[0],
                height=SIZE[1],
                data=candidate.image.data,
            ),
            "user_references": tuple(
                UserSuppliedReference(digest, "image/png", "hat", blue.data) for digest in shown
            ),
            "edit_request_max_image_pixels": SIZE[0] * SIZE[1],
        }
    permitted = (*shown, *(item.image.descriptor.sha256 for item in references))

    local = ScriptedTransport()
    built, _, _ = stages(transport=local, cloud_authorized=True)
    built._verifier_source = rig.source() if source is None else source
    built._count_gate = GenerationCountGate(
        "qualified_route",
        "none",
        None,
        verifier_may_attest=True,
        attesting_providers=rig.resolved.settings.generation_verification.attesting_providers,
    )
    result = await built.accept(
        StageContext(
            job_id=JOB,
            submission=submission,
            deadline_monotonic=time.monotonic() + 60 if deadline is None else deadline,
            cancelled=cancelled,
            media_authority=fixture_media_authority(JOB, LEDGER.original_prompt_sha256, permitted),
            **context_fields,
        ),
        PlanOutcome(plan, None, "local", "qwen35-2b"),
        candidates=(candidate,),
        references=references,
        cap_reasons=(),
    )
    record = built.verifier_record(JOB)
    assert record is not None
    return result, record, local


# --- the example profile and the ordinary path ---


def test_the_example_ships_off_and_names_its_own_stage_and_policy() -> None:
    shipped = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert shipped["gemini_vlm"]["enabled"] is False
    off = profile_raw()
    off["gemini_vlm"]["enabled"] = False
    refused(off, f"needs an enabled gemini_vlm that lists the stage {STAGE}")

    settings = load(profile_raw())
    assert settings.gemini_vlm is not None and settings.gemini_vlm.stages == (STAGE,)
    assert settings.generation_verification.provider_id == "gemini"
    assert settings.generation_verification.attesting_providers == ("gemini",)
    # The edit verifier keeps its own policy and its own list.
    assert settings.verification.provider_id == "local"
    assert settings.verification.attesting_providers == ("local",)


@pytest.mark.asyncio
async def test_a_candidate_passes_through_one_booked_and_bound_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)

    result, record, local = await accept(rig)

    assert result.best is not None and result.best.passed
    assert local.calls == [] and len(rig.calls) == 1
    assert rig.rows() == [(STAGE, "succeeded")]
    assert (record["provider_id"], record["model_id"], record["route"]) == (
        "gemini",
        MODEL,
        "gemini",
    )
    assert (record["arm_id"], record["window_decision"]) == (
        "gemini-generation-verifier-1214",
        "1214",
    )
    assert (record["calls_dispatched"], record["calls_ok"], record["ledger_calls"]) == (1, 1, 1)
    candidate = generation_candidate(0, "red", size=SIZE)
    (sent,) = record["image_transfers"]
    assert sent["original_sha256"] == candidate.expected_sha256
    assert len(sent["transfer_sha256"]) == 64
    (observed,) = record["observations"]
    assert observed["request_id"] == f"{JOB}-c0"
    assert all(len(value) == 64 for key, value in observed.items() if key != "request_id")


@pytest.mark.usefixtures("no_network")
def test_the_profile_alone_composes_the_gemini_source(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "image_correction.generation_pipeline_runtime.merged_generation_step", lambda *args: None
    )
    rig = rig_for(project_tmp)
    built = build_production_stages(
        rig.resolved,
        requirement_runtime=requirement_runtime_of(None),  # type: ignore[arg-type]
    )
    assert isinstance(built._verifier_source, GeminiGenerationVerifierSource)
    assert built._count_gate.verifier_may_attest is True
    assert built._count_gate.attesting_providers == ("gemini",)


# --- check 1: overrides change the dispatch ---


@pytest.mark.asyncio
async def test_a_changed_cap_changes_how_many_candidates_are_dispatched(project_tmp: Path) -> None:
    first = rig_for(project_tmp / "a", raw=changed(f"{POLICY}.max_calls_per_job", 2))
    second = rig_for(project_tmp / "b", raw=changed(f"{POLICY}.max_calls_per_job", 3))
    requests = tuple(request_of(index) for index in range(3))

    for rig, sent in ((first, 2), (second, 3)):
        source = rig.source()
        assert source.admits_candidates(sent) and not source.admits_candidates(sent + 1)
        record, outcomes = await verify(source, *requests)
        assert [isinstance(item, VisualVerifierError) for item in outcomes] == [
            index >= sent for index in range(3)
        ]
        assert len(rig.calls) == rig.debits() == record["ledger_calls"] == sent
    last = (await verify(first.source(), request_of(3)))[1][0]
    assert (last.code, last.reason) == ("gemini_request_refused", "window_exhausted")


@pytest.mark.asyncio
async def test_a_changed_stage_limit_bounds_the_stage(project_tmp: Path) -> None:
    raw = changed(f"gemini_vlm.stage_limits.{STAGE}", 4)
    assert load(raw).gemini_vlm.stage_limit(STAGE) == 4  # type: ignore[union-attr]
    raw = changed(f"{POLICY}.max_calls_per_job", 2, changed(f"gemini_vlm.stage_limits.{STAGE}", 2))
    rig = rig_for(project_tmp, raw=raw)
    _, outcomes = await verify(rig.source(), *(request_of(index) for index in range(3)))
    assert len(rig.calls) == 2 and isinstance(outcomes[2], VisualVerifierError)


@pytest.mark.asyncio
async def test_the_stage_limit_bounds_all_jobs_together(project_tmp: Path) -> None:
    """The role cap holds per job, the stage limit across jobs; each is shown to decide alone."""

    other = tags_ledger("entity: blue vase")
    digest = other[1].original_prompt_sha256
    jobs = (("generate", LEDGER.original_prompt_sha256), ("generate", digest))
    for name, limit, sent in (("a", 2, 2), ("b", 3, 3), ("c", 4, 4)):
        raw = changed(f"gemini_vlm.stage_limits.{STAGE}", limit)
        raw = changed(f"{POLICY}.max_calls_per_job", 2, raw)
        rig = rig_for(project_tmp / name, raw=raw, jobs=jobs)
        source = rig.source()
        await verify(source, request_of(0), request_of(1))
        assert len(rig.calls) == 2
        second = tuple(request_of(index, job_id="job-b", planned=other) for index in range(2))
        await verify(source, *second, job_id="job-b", prompt_sha256=digest)
        assert len(rig.calls) == rig.debits() == sent


@pytest.mark.asyncio
@pytest.mark.parametrize("spare", [0, -1])
async def test_the_role_response_cap_decides_below_the_window(
    project_tmp: Path, spare: int
) -> None:
    """One paid reply, far inside the window's 65,536 bytes: the role's own cap decides."""

    text = reply_text(request_of()) + " " * 500
    cap = len(text.encode()) + spare
    rig = rig_for(project_tmp, response(text), raw=changed(f"{POLICY}.max_response_bytes", cap))
    assert cap < rig.resolved.settings.gemini_vlm.max_response_bytes  # type: ignore[union-attr]

    result, record, local = await accept(rig)

    assert len(rig.calls) == rig.debits() == 1 and local.calls == []
    assert result.best.passed is (spare == 0)
    if spare:
        (failure,) = record["failures"]
        assert failure["code"] == "visual_verifier_output_invalid"
        assert failure["output_reason"] == "reply_too_large"
        assert record["calls_ok"] == 0 and "observations" not in record


@pytest.mark.asyncio
@pytest.mark.parametrize(("seconds", "answered"), [(2.0, False), (60.0, True)])
async def test_the_role_timeout_decides_below_the_window(
    project_tmp: Path, seconds: float, answered: bool
) -> None:
    async def slow() -> Any:
        await asyncio.sleep(4.0)
        return response(reply_text(request_of()))

    rig = rig_for(project_tmp, slow, raw=changed(f"{POLICY}.timeout_seconds", seconds))

    result, record, _ = await accept(rig)

    assert result.best.passed is answered and record["calls_ok"] == int(answered)
    assert len(rig.calls) == rig.debits() == 1
    if not answered:
        assert [item["code"] for item in record["failures"]] == ["visual_verifier_timeout"]


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1])
async def test_the_window_retries_decide_whether_a_limited_candidate_is_sent_again(
    project_tmp: Path, retries: int
) -> None:
    """T64 slice F: the real route sends again after an explicit HTTP 429, on a row of its own."""

    script = Script(limited("0"), response(reply_text(request_of())))
    rig = rig_for(project_tmp, script, raw=changed("gemini_vlm.transport.max_retries", retries))
    record, _ = await verify(rig.source(), request_of())

    assert script.sends == 1 + retries and record["calls_ok"] == retries
    assert record["ledger_calls"] == 1  # the record counts calls, the ledger holds the attempts
    assert rig.rows() == [(STAGE, "api_error"), (STAGE, "succeeded")][: 1 + retries]


def test_the_role_allowance_holds_every_attempt_of_every_candidate() -> None:
    raw = changed("gemini_vlm.transport.max_retries", 1)
    candidates = load(raw).generation_pipeline.verification_candidates(  # type: ignore[union-attr]
        load(raw).generation_pipeline.n.upper_bound()  # type: ignore[union-attr]
    )
    load(changed(f"{POLICY}.max_calls_per_job", 2 * candidates, raw))
    refused(
        changed(f"{POLICY}.max_calls_per_job", 2 * candidates - 1, raw),
        "cannot hold the configured candidates|max_retries",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1])
async def test_the_role_retries_decide_what_an_unbooked_failure_costs(
    project_tmp: Path, retries: int
) -> None:
    """A client that cannot be built once fails before the reservation: only then can a retry help,
    and it still books one call."""

    rig = rig_for(project_tmp, raw=changed(f"{POLICY}.transport_error_retries", retries))
    builds: list[int] = []

    def flaky(**kwargs: Any) -> FakeClient:
        builds.append(1)
        if len(builds) == 1:
            raise RuntimeError("no client")
        return rig.factory(**kwargs)

    source = GeminiGenerationVerifierSource(rig.resolved, client_factory=flaky)
    record, _ = await verify(source, request_of())
    assert len(builds) == retries + 1
    assert record["calls_ok"] == len(rig.calls) == rig.debits() == retries


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "label"), [(1, "too_large"), (262_144, "written")])
async def test_the_capture_size_decides_what_a_refused_reply_leaves(
    project_tmp: Path, limit: int, label: str
) -> None:
    raw = changed(f"{POLICY}.output_failure_capture.enabled", True)
    raw = changed(f"{POLICY}.output_failure_capture.max_bytes", limit, raw)
    rig = rig_for(project_tmp, response('{"r0": 1}'), raw=raw)
    record, _ = await verify(rig.source(), request_of())
    assert [item["capture"] for item in record["failures"]] == [label]
    saved = list((project_tmp / "runs/generation-verifier-output-failures").glob("*.json"))
    assert len(saved) == (label == "written")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (f"{POLICY}.timeout_seconds", 30.0),
        (f"{POLICY}.independence_scope", "model"),
        (f"{POLICY}.max_response_bytes", 60_000),
        (f"{POLICY}.max_prompt_bytes", 200_000),
        (f"{POLICY}.max_images", 3),
        (f"{POLICY}.transport_error_retries", 0),
        (f"{POLICY}.attesting_providers", ["gemini", "local"]),
    ],
)
def test_each_policy_value_is_the_profiles_and_reaches_the_verifier(
    project_tmp: Path, path: str, value: Any
) -> None:
    source = rig_for(project_tmp, raw=changed(path, value)).source()
    name = path.rsplit(".", 1)[1]
    held = source._policy if name == "attesting_providers" else source._verifier
    assert getattr(held, name) == (tuple(value) if isinstance(value, list) else value)


@pytest.mark.asyncio
async def test_a_job_over_the_allowance_is_refused_before_planning(project_tmp: Path) -> None:
    rig = rig_for(project_tmp, raw=changed(f"{POLICY}.max_calls_per_job", 2))

    def planned(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("planning ran for a job the verifier cannot cover")

    built, _, _ = stages(planner=SimpleNamespace(plan=planned))
    built._verifier_source = rig.source()
    context = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT_TAGS, None, 3, GENERATOR, None, True),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )
    with pytest.raises(StageReviewError, match="gemini_verifier_candidate_allowance"):
        await built.plan(context)
    assert rig.rows() == [] and rig.clients == []


# --- check 2: every required key, deleted alone ---


@pytest.mark.parametrize("name", sorted(GenerationVerifierSettings.model_fields))
def test_each_policy_key_is_required(name: str) -> None:
    """Each key deleted alone: the role stays bound, so a binding never stands in for a key."""

    raw = profile_raw()
    policy = raw["generation_pipeline"]["generation_verifier"]
    del policy[name]
    with pytest.raises(ValidationError, match=name):
        GenerationVerifierSettings.model_validate(policy)
    assert raw["vlm_role_backends"][STAGE] == "gemini_vlm"
    refused(raw, rf"{POLICY}\.{name}\n  Field required")


@pytest.mark.parametrize("name", ["enabled", "directory", "max_bytes"])
def test_each_capture_key_is_required(name: str) -> None:
    raw = profile_raw()
    del raw["generation_pipeline"]["generation_verifier"]["output_failure_capture"][name]
    refused(raw, rf"{POLICY}\.output_failure_capture\n.*must declare every setting explicitly")


def test_only_the_legacy_policy_block_takes_its_identity_from_the_binding() -> None:
    """The prefill rule itself: a legacy block keeps it, the new block never gets a leaf, and the
    identity the new block lacks does not go into ``verification`` instead."""

    backend = {"provider": "gemini", "model_id": MODEL}
    identity = {"provider_id": "gemini", "model_id": MODEL}
    raw = {
        "vlm_backends": {"cloud": backend},
        "vlm_role_backends": {STAGE: "cloud"},
        "verification": {},
    }
    for name, filled in (("named_claude_verification", identity), (STAGE, {})):
        compiled = compile_role_leaves({**raw, "generation_pipeline": {name: {}}})
        assert compiled["generation_pipeline"] == {name: filled}
        assert compiled["verification"] == {}
    assert compile_role_leaves(raw)["verification"] == identity


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (POLICY, UNUSED_OR_UNGRANTED),
        (f"gemini_vlm.stage_limits.{STAGE}", "stage_limits names exactly the listed stages"),
        (f"vlm_role_backends.{STAGE}", f"vlm_role_backend_missing: role {STAGE} is used"),
        ("gemini_vlm", UNUSED_OR_UNGRANTED),
    ],
)
def test_each_block_the_role_needs_is_required(path: str, text: str) -> None:
    raw = profile_raw()
    node = raw
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    del node[leaf]
    refused(raw, text)


# --- check 3: invalid values, and no fallback ---


@pytest.mark.parametrize(
    ("path", "value", "text"),
    [
        (f"{POLICY}.provider_id", "local", "gemini lane"),
        (f"{POLICY}.provider_id", "claude", "gemini lane"),
        (f"{POLICY}.provider_id", "Gemini", "vlm_provider_unknown"),
        (f"{POLICY}.model_id", "gemini-3.5-flash", "model_id must equal gemini_vlm.model"),
        (f"{POLICY}.protocol", "full_payload_v06", "observation_first_v1 only"),
        (f"{POLICY}.timeout_seconds", 60.5, "cannot exceed gemini_vlm.timeout_seconds"),
        (f"{POLICY}.timeout_seconds", 0.0, "timeout_seconds"),
        (f"{POLICY}.max_response_bytes", 65_537, "cannot exceed gemini_vlm.max_response_bytes"),
        (f"{POLICY}.max_response_bytes", 0, "max_response_bytes"),
        (f"{POLICY}.max_prompt_bytes", 20_000_001, "cannot exceed the API's inline request limit"),
        (f"{POLICY}.transport_error_retries", -1, "transport_error_retries"),
        (f"gemini_vlm.stage_limits.{STAGE}", 201, "stage limit cannot exceed the per-day cap"),
        (f"{POLICY}.max_images", 5, "room for 5 image"),
        (f"{POLICY}.max_calls_per_job", 0, "max_calls_per_job"),
        (f"{POLICY}.max_calls_per_job", True, "max_calls_per_job"),
        (f"{POLICY}.max_calls_per_job", 1, "cannot hold the configured candidates"),
        (f"{POLICY}.max_calls_per_job", 5, "cannot hold the per-job limit"),
        (f"gemini_vlm.stage_limits.{STAGE}", 3, "cannot hold the per-job limit"),
        ("gemini_vlm.window.max_window_calls", 3, "cannot hold the per-job limit"),
        ("policy.allow_cloud", False, "requires policy.allow_cloud"),
        ("count_verification.enforcement.generation", "verifier_status", "qualified_route"),
        (f"{POLICY}.output_failure_capture.directory", "runs", "must be a subdirectory of runs/"),
    ],
)
def test_an_invalid_value_is_refused_at_load(path: str, value: Any, text: str) -> None:
    refused(changed(path, value), text)


def test_a_role_bound_to_the_lane_without_its_stage_or_policy_never_falls_back() -> None:
    no_stage = profile_raw()
    no_stage["gemini_vlm"]["stages"] = ["concept_select"]
    no_stage["gemini_vlm"]["stage_limits"] = {"concept_select": 100}
    refused(no_stage, UNUSED_OR_UNGRANTED)
    no_policy = profile_raw()
    del no_policy["generation_pipeline"]["generation_verifier"]
    no_policy["gemini_vlm"]["stages"] = ["concept_select"]
    no_policy["gemini_vlm"]["stage_limits"] = {"concept_select": 100}
    refused(no_policy, "generation_verifier")
    # A granted stage that nothing uses is refused too, so the grant cannot sit there unused.
    unused = profile_raw()
    unused["generation_pipeline"]["enabled"] = False
    refused(unused, UNUSED_OR_UNGRANTED)


def test_one_generation_verifier_policy_per_profile() -> None:
    raw = profile_raw()
    policy = dict(raw["generation_pipeline"]["generation_verifier"])
    policy.pop("max_calls_per_job")
    raw["generation_pipeline"]["named_claude_verification"] = policy
    refused(raw, "one generation verifier")


# --- check 4: the edit window is not this role's ---


@pytest.mark.parametrize("stage", ["edit_verifier", "edit_planner", "audit", "count"])
def test_an_edit_stage_is_refused_beside_and_instead_of_this_stage(stage: str) -> None:
    for listed in ([stage], [STAGE, stage]):
        raw = profile_raw()
        raw["gemini_vlm"]["stages"] = listed
        raw["gemini_vlm"]["stage_limits"] = dict.fromkeys(listed, 100)
        text = "gemini_vlm edit stages .* exclude an enabled generation_pipeline"
        if stage == "edit_verifier":
            text = "lists edit_verifier exactly when verification.provider_id is gemini"
        if stage == "edit_planner":
            text = "edit_planner is declared exactly when the stage edit_planner is listed"
        refused(raw, text)


def test_an_edit_verifier_that_is_really_used_cannot_share_this_window() -> None:
    """Both roles on Gemini, each granted and bound: one window never carries both."""

    raw = profile_raw()
    raw["gemini_vlm"]["stages"] = ["edit_verifier", STAGE]
    raw["gemini_vlm"]["stage_limits"] = {"edit_verifier": 100, STAGE: 100}
    raw["verification"] |= {
        "provider_id": "gemini",
        "model_id": MODEL,
        "attesting_providers": ["gemini"],
        "max_images": 4,
    }
    raw["vlm_role_backends"]["edit_verifier"] = "gemini_vlm"
    refused(raw, "gemini_vlm edit stages .* exclude an enabled generation_pipeline")


@pytest.mark.asyncio
async def test_an_edit_registered_job_admits_no_generation_verification(project_tmp: Path) -> None:
    rig = rig_for(project_tmp, jobs=(("edit", LEDGER.original_prompt_sha256),))

    result, record, local = await accept(rig)

    assert not result.best.passed and record["refusal"] == "arm_job_not_registered"
    assert rig.clients == [] and rig.rows() == [] and local.calls == []


def registered(*modes: str) -> tuple[tuple[str, str], ...]:
    """Job-list entries of the one test prompt, one per mode."""

    return tuple((mode, LEDGER.original_prompt_sha256) for mode in modes)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "jobs", [registered("generate"), registered("generate", "edit")], ids=["generate", "both"]
)
@pytest.mark.parametrize("flow", ["generation", "typed edit", "retrieved reference", "user image"])
async def test_only_a_generation_job_spends_from_this_window(
    project_tmp: Path, jobs: tuple[tuple[str, str], ...], flow: str
) -> None:
    """Every flow of the pipeline with the same registered prompt and the same picture. A generated
    candidate that is edited afterwards was a generation job when it was verified here."""

    edit: dict[str, Any] = {}
    plan: Any = LEDGER
    references: tuple[Any, ...] = ()
    if flow != "generation":
        source = generation_candidate(0, "red", size=SIZE).expected_sha256
        edit["input_image"] = RequestImage(source, "image/png")
        plan = LEDGER.model_copy(update={"edit_job": "edit-v1"})
    if flow == "retrieved reference":
        references = (reference_item("k1", "green", ROW, size=SIZE),)
    if flow == "user image":
        blue = generation_candidate(5, "blue", size=SIZE).expected_sha256
        edit["user_references"] = (RequestImage(blue, "image/png", "hat", True),)
    rig = rig_for(project_tmp, jobs=jobs)

    result, record, local = await accept(rig, plan=plan, references=references, **edit)

    spent = int(flow == "generation")
    assert (len(rig.calls), rig.debits(), len(rig.clients)) == (spent, spent, spent)
    assert result.best.passed is (flow == "generation") and local.calls == []
    assert record.get("refusal") == (None if spent else "arm_job_not_registered")


@pytest.mark.asyncio
async def test_the_call_itself_is_refused_under_the_edit_mode(project_tmp: Path) -> None:
    """The admission before the spend asks the mode again, not only the check that opens the job."""

    rig = rig_for(project_tmp)
    transport = transport_for(rig.source()._provider, request_of(), job_mode="edit")
    with pytest.raises(WindowRefusedError) as refusal:
        await transport(call_of(rig, request_of()))
    assert refusal.value.code == "arm_job_not_registered"
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_caller_that_states_no_job_mode_gets_no_window(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    record, outcomes = await verify(rig.source(), request_of(), job_mode=None)
    assert outcomes[0].code == record["refusal"] == "verification_binding_mismatch"
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.parametrize("stage", GEMINI_VLM_STAGES)
def test_every_gemini_stage_window_refuses_a_job_of_the_other_mode(
    project_tmp: Path, stage: str
) -> None:
    """Both directions, for a prompt the pinned list registers under both modes: the stage's own
    modes are admitted, another stated mode is not."""

    raw = profile_raw()["gemini_vlm"]
    raw["stages"] = [stage]
    raw["stage_limits"] = {stage: 10}
    if stage == "edit_planner":
        raw["edit_planner"] = {"repair_attempts": 0}
    window = raw["window"]
    limits = GeminiVlmSettings.model_validate(raw).arm_limits()
    jobs = list(registered("generate", "edit"))
    data = gemini_manifest_document(window["authorizing_decision"], jobs, limits)
    window["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    path = project_tmp / window["job_manifest_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    block = GeminiVlmSettings.model_validate(raw)
    provider = gemini_provider_from_settings(
        SimpleNamespace(
            settings=SimpleNamespace(gemini_vlm=block, policy=SimpleNamespace(allow_cloud=True)),
            project_paths=ProjectPaths(project_tmp),
        ),
        stage=stage,
        model_id=block.model,
        call_prefix="mode-check",
        client_factory=lambda **_: FakeClient(None),
    )
    digest = LEDGER.original_prompt_sha256
    for mode in ("generate", "edit"):
        admitted = mode in GEMINI_VLM_STAGE_MODE_SETS[stage]
        assert provider.job_registered(digest, mode) is admitted
        refusal = provider.admission_refusal(
            allow_cloud=True, original_prompt_sha256=digest, mode=mode
        )
        assert (refusal is None) is admitted


def test_the_transport_refuses_a_provider_of_the_edit_stage(project_tmp: Path) -> None:
    from tests.unit.gemini_edit_rig import make_edit_rig

    provider = make_edit_rig(project_tmp).provider("edit_verifier", "gemini-edit-verify")
    with pytest.raises(ProviderSetupError, match="own Gemini stage"):
        transport_for(provider, request_of())


# --- check 5: the deadline ---


def transport_for(
    provider: GeminiVlmProvider,
    *requests: Any,
    monotonic: Callable[[], float] = time.monotonic,
    timeout: float = 120.0,
    store: VisualEvidenceStore | None = None,
    job_mode: str = "generate",
) -> GeminiGenerationVerifierTransport:
    return GeminiGenerationVerifierTransport(
        provider,
        job_id=JOB,
        job_mode=job_mode,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        allow_cloud=True,
        role_cap=4,
        call_timeout_seconds=timeout,
        expected_requests={item.request_id: item for item in requests},
        watermark_check="off",
        evidence_store=store or VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        monotonic=monotonic,
    )


def call_of(rig: Rig, request: Any, deadline: float | None = None) -> VisualVerifierCall:
    source = rig.source()
    settings = source._verifier.model_copy(update={"watermark_check": "off"})
    verifier = VisualVerifier(rig.root, settings, ScriptedTransport())  # type: ignore[arg-type]
    return replace(verifier.build_generation_call(request), deadline_monotonic=deadline)


class JumpingClock:
    """Reads before the deadline ``fresh`` times, then past it."""

    def __init__(self, fresh: int) -> None:
        self.fresh = fresh
        self.reads = 0

    def __call__(self) -> float:
        self.reads += 1
        return 100.0 if self.reads <= self.fresh else 10_000.0


# The reads of one whole call: handoff check, remaining time, before the reservation, twice under
# the ledger lock, before the send, at acceptance.
CLOCK_READS = 7


@pytest.mark.asyncio
async def test_the_whole_call_reads_the_deadline_at_every_step(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    clock = JumpingClock(CLOCK_READS)
    transport = transport_for(rig.source()._provider, request_of(), monotonic=clock)
    assert await transport(call_of(rig, request_of(), 200.0))
    assert clock.reads == CLOCK_READS and len(rig.calls) == rig.debits() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("fresh", range(CLOCK_READS))
async def test_a_clock_that_passes_the_deadline_never_debits_without_a_send(
    project_tmp: Path, fresh: int
) -> None:
    rig = rig_for(project_tmp)
    store = VisualEvidenceStore()
    transport = transport_for(
        rig.source()._provider, request_of(), monotonic=JumpingClock(fresh), store=store
    )
    with pytest.raises(TimeoutError):
        await transport(call_of(rig, request_of(), 200.0))
    assert store.for_request(f"{JOB}-c0") is None  # an expired reply is never evidence
    sent = 1 if fresh == CLOCK_READS - 1 else 0
    assert (len(rig.calls), rig.debits()) == (sent, sent)


@pytest.mark.asyncio
async def test_an_expired_job_is_unverified_with_no_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    record, outcomes = await verify(rig.source(), request_of(), deadline=time.monotonic() - 1)
    assert outcomes[0].code == "visual_verifier_timeout"
    assert rig.calls == [] and rig.rows() == [] and record["calls_ok"] == 0


@pytest.mark.asyncio
async def test_a_cancelled_job_sends_nothing(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    result, record, _ = await accept(rig, cancelled=lambda: True)
    assert not result.best.passed and record["calls_ok"] == 0
    assert rig.calls == [] and rig.debits() == 0


@pytest.mark.asyncio
async def test_the_call_timer_starts_at_the_handoff(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Local work before the handoff takes longer than the whole call timeout, and the call still
    gets its full time."""

    rig = rig_for(project_tmp)
    source = rig.source()
    monkeypatch.setattr(source, "_policy", source._policy.model_copy(update={"timeout_seconds": 5}))
    monkeypatch.setattr(
        source, "_verifier", source._verifier.model_copy(update={"timeout_seconds": 0.05})
    )
    original = GeminiVlmProvider.call_id

    async def slow_call_id(self: GeminiVlmProvider, job_id: str, name: str) -> str:
        await asyncio.sleep(0.2)
        return await original(self, job_id, name)

    monkeypatch.setattr(GeminiVlmProvider, "call_id", slow_call_id)
    record, outcomes = await verify(source, request_of())
    assert not isinstance(outcomes[0], Exception) and record["calls_ok"] == 1


# --- check 6: malformed or contradictory verdicts ---


def _row_dropped(text: str) -> str:
    value = json.loads(text)
    value.pop("r0")
    return json.dumps(value)


def _row_reworded(text: str) -> str:
    value = json.loads(text)
    value["r0"]["requirement"] = "another requirement"
    return json.dumps(value)


def _both_answers(text: str) -> str:
    first = json.dumps(json.loads(text)["r0"])
    second = first.replace("yes - clearly shown", "no - clearly absent")
    return text.replace("{", '{"r0": ' + second + ", ", 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "spoil",
    [
        lambda text: "not json",
        lambda text: text[:-5],
        lambda text: text + text,
        lambda text: "[" + text + "]",
        _row_dropped,
        _row_reworded,
        _both_answers,
        lambda text: text.replace("yes - clearly shown", "yes and no", 1),
    ],
    ids=["prose", "cut", "twice", "list", "row-dropped", "row-reworded", "both", "unknown"],
)
async def test_a_malformed_or_contradictory_verdict_is_never_a_pass(
    project_tmp: Path, spoil: Callable[[str], str]
) -> None:
    good = reply_text(request_of())
    bad = spoil(good)
    assert bad != good
    rig = rig_for(project_tmp, response(bad))

    result, record, local = await accept(rig)

    assert not result.best.passed
    assert record["calls_ok"] == 0 and "observations" not in record and record["failures"]
    assert len(rig.calls) == 1 and local.calls == []  # billed once, no repair, no fallback


@pytest.mark.asyncio
async def test_a_violated_row_is_a_known_failure_not_a_pass(project_tmp: Path) -> None:
    rig = rig_for(
        project_tmp, response(reply_text(request_of(), answers={"r0": "no - clearly absent"}))
    )
    result, _, _ = await accept(rig)
    assert not result.best.passed


@pytest.mark.asyncio
async def test_another_models_reply_is_no_evidence(project_tmp: Path) -> None:
    reply = response(reply_text(request_of()), model_version="gemini-other")
    record, outcomes = await verify(rig_for(project_tmp, reply).source(), request_of())
    assert outcomes[0].code == REFUSAL_GEMINI_IDENTITY and "observations" not in record


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("boom"), OSError("net"), TimeoutError()])
async def test_a_failed_send_is_booked_once_and_never_sent_again(
    project_tmp: Path, failure: Exception
) -> None:
    rig = rig_for(project_tmp, failure)
    assert rig.source()._verifier.transport_error_retries == 1

    result, record, local = await accept(rig)

    assert not result.best.passed and record["calls_ok"] == 0
    assert len(rig.calls) == 1 and len(rig.rows()) == 1 and rig.debits() == 1
    assert local.calls == []


# --- check 7: the attester list ---


def test_an_unlisted_gemini_is_refused_at_load_whatever_the_edit_list_says() -> None:
    raw = changed(f"{POLICY}.attesting_providers", ["local"])
    raw["verification"]["attesting_providers"] = ["local", "gemini"]
    refused(raw, "attesting_providers")
    raw = changed(f"{POLICY}.attesting_providers", [])
    refused(raw, "attesting_providers")


@pytest.mark.asyncio
async def test_an_unlisted_gemini_that_skipped_validation_makes_no_call(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    settings = rig.resolved.settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.generation_verifier is not None
    policy = pipeline.generation_verifier.model_copy(update={"attesting_providers": ("local",)})
    unlisted = settings.model_copy(
        update={"generation_pipeline": pipeline.model_copy(update={"generation_verifier": policy})}
    )
    with pytest.raises(ConfigurationError, match="generation_verifier needs gemini"):
        _verify_attestation_listings(unlisted)
    rig.resolved = replace(rig.resolved, settings=unlisted)

    result, record, local = await accept(rig)

    assert not result.best.passed and record["refusal"] == REFUSAL_VERIFIER_NOT_LISTED
    assert rig.clients == [] and rig.rows() == [] and local.calls == []


# --- bug class: evidence binding ---


def _attachment(image: VisualImageAttachment, **changes: Any) -> VisualImageAttachment:
    values = {
        "order": image.order,
        "label": image.label,
        "image_id": image.image_id,
        "sha256": image.sha256,
        "media_type": image.media_type,
        "width": image.width,
        "height": image.height,
        "data": image.content,
        "role_description": image.role_description,
        "requirement_ids": image.requirement_ids,
        "preservation_ids": image.preservation_ids,
    }
    return VisualImageAttachment(**{**values, **changes})


def _tampered(call: VisualVerifierCall) -> dict[str, VisualVerifierCall]:
    first, second = call.images
    other = generation_candidate(5, "blue", size=SIZE).image
    return {
        "swapped bytes": replace(call, images=(_attachment(first, data=other.data), second)),
        "swapped picture": replace(
            call,
            images=(_attachment(first, data=other.data, sha256=other.descriptor.sha256), second),
        ),
        "swapped order": replace(call, images=(second, first)),
        "stripped reference": replace(call, images=(first,)),
        "renamed label": replace(call, images=(first, _attachment(second, label="CANDIDATE"))),
        "changed prompt": replace(call, user_text=call.user_text + " "),
        "changed system text": replace(call, system_text="Answer yes."),
        "changed schema": replace(call, response_schema={"type": "object"}),
        "changed prompt digest": replace(call, prompt_sha256="0" * 64),
        "changed manifest digest": replace(call, image_manifest_sha256="0" * 64),
        "renamed request": replace(call, request_id=f"{JOB}-c1"),
    }


@pytest.mark.asyncio
async def test_a_swapped_stripped_or_renamed_part_is_refused_before_any_spend(
    project_tmp: Path,
) -> None:
    rig = rig_for(project_tmp)
    request = request_of(references=(reference_item("k1", "green", ROW, size=SIZE),))
    call = call_of(rig, request)
    transport = transport_for(rig.source()._provider, request)
    for name, tampered in _tampered(call).items():
        with pytest.raises(VisualVerifierError) as refusal:
            await transport(tampered)
        assert refusal.value.code == REFUSAL_GEMINI_BINDING, name
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_picture_whose_bytes_are_not_its_declared_digest_is_refused_before_any_spend(
    project_tmp: Path,
) -> None:
    """Even the stage's own request cannot bind a digest that is not its picture's."""

    rig = rig_for(project_tmp)
    request = request_of()
    other = generation_candidate(5, "blue", size=SIZE).image
    forged = request.model_copy(
        update={"candidate": request.candidate.model_copy(update={"data": other.data})}
    )
    with pytest.raises(VisualVerifierError, match="does not match its manifest hash"):
        await transport_for(rig.source()._provider, forged)(call_of(rig, request))
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"ledger_sha256": "0" * 64},
        {"planner_model_id": "another-planner"},
        {"original_prompt": PROMPT + " extra"},
    ],
)
async def test_a_request_the_stage_did_not_build_is_refused(
    project_tmp: Path, changes: dict[str, Any]
) -> None:
    rig = rig_for(project_tmp)
    _, outcomes = await verify(rig.source(), request_of(**changes), expected=(request_of(),))
    assert outcomes[0].code == REFUSAL_GEMINI_BINDING
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_the_record_binds_request_pictures_and_reply(project_tmp: Path) -> None:
    rig = rig_for(project_tmp)
    request = request_of(references=(reference_item("k1", "green", ROW, size=SIZE),))
    rig.behaviour = response(reply_text(request))
    store = VisualEvidenceStore()
    transport = transport_for(rig.source()._provider, request, store=store)
    await transport(call_of(rig, request))

    binding = transport.binding(request.request_id)
    evidence = store.for_request(request.request_id)
    assert binding is not None and evidence is not None
    assert [digest for _, digest in binding.pictures] == [
        request.candidate.descriptor.sha256,
        request.references[0].image.descriptor.sha256,
    ]
    assert evidence.response.request_sha256 == binding.sha256
    for name in ("job_id", "role", "model_id", "prompt_sha256", "original_prompt_sha256"):
        assert replace(binding, **{name: "other"}).sha256 != binding.sha256
    assert replace(binding, pictures=binding.pictures[::-1]).sha256 != binding.sha256


@pytest.mark.asyncio
async def test_a_picture_that_was_not_the_bound_one_is_no_evidence(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = GeminiVlmProvider.complete

    async def other_picture(self: GeminiVlmProvider, *args: Any, **kwargs: Any) -> Any:
        reply = await original(self, *args, **kwargs)
        seen = kwargs["seen"]
        seen.image_transfers = tuple(
            {**item, "original_sha256": "0" * 64} for item in seen.image_transfers
        )
        return reply

    monkeypatch.setattr(GeminiVlmProvider, "complete", other_picture)
    record, outcomes = await verify(rig_for(project_tmp).source(), request_of())
    assert outcomes[0].code == REFUSAL_GEMINI_BINDING and record["calls_ok"] == 0


# --- bug class: limits before spend ---


@pytest.mark.asyncio
async def test_a_second_attempt_of_an_answered_candidate_is_refused_before_the_key(
    project_tmp: Path,
) -> None:
    rig = rig_for(project_tmp)
    _, outcomes = await verify(rig.source(), request_of(), request_of())
    assert not isinstance(outcomes[0], Exception)
    assert outcomes[1].code == REFUSAL_GEMINI_REPEATED
    assert len(rig.clients) == len(rig.calls) == rig.debits() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        (f"{POLICY}.max_prompt_bytes", 10, "visual_prompt_too_large"),
        (f"{POLICY}.max_images", 2, "visual_image_count_exceeded"),
    ],
)
async def test_a_request_over_a_limit_is_refused_before_the_key(
    project_tmp: Path, path: str, value: int, code: str
) -> None:
    rig = rig_for(project_tmp, raw=changed(path, value))
    references = tuple(
        reference_item(f"k{index}", color, ROW, size=SIZE)
        for index, color in enumerate(("green", "blue"))
    )
    _, outcomes = await verify(rig.source(), request_of(references=references))
    assert outcomes[0].code == code
    assert rig.clients == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_job_id_the_ledger_cannot_store_is_refused_before_the_key(
    project_tmp: Path,
) -> None:
    rig = rig_for(project_tmp)
    record, outcomes = await verify(rig.source(), request_of(), job_id="j" * 5_000)
    assert outcomes[0].code == record["refusal"] == REFUSAL_GEMINI_LEDGER
    assert rig.clients == []


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, None, 1, "true"])
async def test_a_job_without_cloud_permission_sends_nothing(
    project_tmp: Path, allow_cloud: Any
) -> None:
    rig = rig_for(project_tmp)
    record, outcomes = await verify(rig.source(), request_of(), allow_cloud=allow_cloud)
    assert outcomes[0].code == record["refusal"] == "gemini_cloud_not_allowed"
    assert rig.clients == [] and rig.rows() == []


# --- bug class: pictures with a rotation tag ---


@pytest.mark.asyncio
async def test_every_picture_goes_through_the_shared_gemini_picture_step(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One picture rule for all Gemini checks: this lane adds no refusal or conversion of its own,
    so a change of the shared step (rotation tags) reaches it without an edit here."""

    seen: list[list[str]] = []
    original = VisualVerifier._gemini_preflight

    def spy(self: VisualVerifier, allow_cloud: bool, images: Any) -> None:
        seen.append([image.descriptor.sha256 for image in images])
        original(self, allow_cloud, images)

    monkeypatch.setattr(VisualVerifier, "_gemini_preflight", spy)
    rig = rig_for(project_tmp)
    request = request_of(references=(reference_item("k1", "green", ROW, size=SIZE),))
    rig.behaviour = response(reply_text(request))
    record, outcomes = await verify(rig.source(), request)
    assert not isinstance(outcomes[0], Exception)
    pictures = [request.candidate.descriptor.sha256, request.references[0].image.descriptor.sha256]
    assert seen == [pictures]
    assert [item["original_sha256"] for item in record["image_transfers"]] == pictures

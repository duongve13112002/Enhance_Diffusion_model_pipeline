"""CPU tests for the edit flow of the R3-E2E driver (decision 305, R-253, R-249, R-218).

The correction service, the clock and the runtime wiring are labelled test doubles: nothing here
starts a model, reads a store, calls a provider or touches a GPU. ``MethodEditService`` decides
each job with the real relative-count reading (``relative_attested``) of its method, so a run of
method A and a run of method B on one edit prompt set prove that the driver records and
classifies the two methods' outcomes, not any live edit, latency or image quality.

Fail-closed allowlist invariant (decisions 429, 412, 236): an edit plan's ``allow_cloud: true``
is accepted by ``require_edit_cloud_permission`` only when the loaded profile (a) runs the
decision-412 primary Haiku arm (Claude and its escalation enabled, role ``merged_vlm_primary``
on with a declared window, merged step on), (b) has ``policy.allow_cloud`` true, and (c) enables
no hosted surface but ledgered Claude ones: no Gemini or third-party editor route, no
``editor.gemini``, no Gemini planner member or fallback, no VLM diagnostic, no generation
pipeline, and a verifier of ``local`` or ``claude``. Every other combination, and every field
that is missing, unreadable or unknown, refuses with ``plan_cloud_edit_unsupported`` before any
service is built. The flag never opens a cloud editor, a fallback or another provider.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import CorrectionJobState
from image_correction.count_observation import CountBound
from image_correction.count_removal import CountBinding
from image_correction.count_source import SAM_CROSS_CHECK, UNVERIFIED
from image_correction.edit_e2e_service import (
    EditImage,
    EditJob,
    EditOutputs,
    EditRefusedError,
    EditServiceError,
    EditSubmission,
)
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.method_comparison import SPEC_SCHEMA, build_report, method_labels
from image_correction.paths import ProjectPaths
from tests.support.field_readings import observe_count, relative_attested
from tests.unit.count_qualification_doubles import bound_block
from tests.unit.gemini_vlm_fixtures import MODE as GEMINI_MODE
from tests.unit.gemini_vlm_fixtures import Clock as GeminiClock
from tests.unit.gemini_vlm_fixtures import digest as gemini_digest
from tests.unit.gemini_vlm_fixtures import job_digest as gemini_job_digest
from tests.unit.gemini_vlm_fixtures import manifest_for as gemini_manifest_for
from tests.unit.gemini_vlm_fixtures import raw_settings as gemini_raw_settings
from tests.unit.gemini_vlm_fixtures import usd_call as gemini_usd_call
from tests.unit.test_r3_e2e_generation_driver import FakeClock, FakeCounter, _completed_service, drv

_REPOSITORY = Path(__file__).resolve().parents[2]
_EDIT_PLAN_EXAMPLE = _REPOSITORY / "configs" / "evaluation" / "r3-e2e-edit-plan.example.json"
_PROFILE = "configs/evaluation/r3-gen-8gb-correction.example.yaml"
_MOMENT = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
_State = CorrectionJobState
ADD_MORE = "add two more cups"
CUPS = ("cups",)
SOURCE_PATH = "data/e2e-edit/source-0.png"
# Every request permission of ``CorrectionPolicy`` at its documented default.
POLICY: dict[str, Any] = {
    "allow_cloud": False,
    "allow_pose_change": False,
    "allow_layout_change": False,
    "allow_global_edit": False,
    "placement_approval": "review_required",
    "preservation_mode": "semantic",
    "require_same_size": True,
    "max_edit_rounds": None,
    "max_reference_images": None,
    "max_extra_vlm_calls": 1,
}


def _png(width: int, height: int, shade: int = 30) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, shade)).save(buffer, format="PNG")
    return buffer.getvalue()


SOURCE = _png(4, 3)
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()


def _edit_case(case_id: str, prompt: str = ADD_MORE, **overrides: Any) -> dict[str, Any]:
    case: dict[str, Any] = {
        "case_id": case_id,
        "prompt": prompt,
        "source_image": SOURCE_PATH,
        "source_sha256": SOURCE_SHA,
    }
    case.update(overrides)
    return case


def _edit_plan(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": "r3-e2e-edit-plan/1",
        "registered_set": "test edit set",
        "output_root": "runs/e2e-edit",
        "job_deadline_seconds": 100,
        "run_deadline_seconds": 1000,
        "cancel_grace_seconds": 10,
        "poll_interval_seconds": 5,
        "inter_job_cooldown_seconds": 0,
        "provider_profile_id": "local-sdxl-inpaint",
        "policy": dict(POLICY),
        "cases": [_edit_case("edit-a"), _edit_case("edit-b")],
    }
    document.update(overrides)
    return document


def _write_source(root: Path, path: str = SOURCE_PATH, data: bytes = SOURCE) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True, slots=True)
class CountScene:
    """What the double's edit shows for one case: the SOURCE count, the independent SAM
    reference and the candidate's count."""

    source: int
    reference: int | None
    observed: int


SCENES = {
    # Two more of three cups: method B attests five; method A never passes a relative count.
    "edit-a": CountScene(source=3, reference=3, observed=5),
    # The candidate shows one cup too few: neither method passes it.
    "edit-b": CountScene(source=3, reference=3, observed=4),
}


class MethodEditService:
    """Labelled test double for ``EditServiceLike``: a job passes exactly when the real
    ``relative_attested`` reading of ``method`` attests its case's count; no model runs."""

    def __init__(self, method: str, scenes: dict[str, CountScene] | None = None) -> None:
        self.method = method
        self.scenes = SCENES if scenes is None else scenes
        self.submissions: list[EditSubmission] = []
        self.cancels: list[str] = []
        self.refuse: dict[str, Exception] = {}
        self.hold: set[str] = set()
        self.pause: dict[str, _State] = {}
        self.review_mode: str | None = "automatic"
        self.transient_polls: dict[str, tuple[int, _State]] = {}
        self.cancel_settles = True
        self.outputs_error: Exception | None = None
        self.outputs_change: Callable[[EditOutputs], EditOutputs] | None = None
        self.image = _png(4, 3, shade=200)
        self._polls: dict[str, int] = {}
        self._case: dict[str, str] = {}
        self._cancelled: set[str] = set()

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob:
        assert actor_id == drv.ACTOR_ID
        self.submissions.append(submission)
        case_id = submission.upstream_metadata["case_id"]
        if case_id in self.refuse:
            raise self.refuse[case_id]
        job_id = submission.request_id
        self._case[job_id] = case_id
        self._polls[job_id] = 0
        return self._job(job_id)

    async def get(self, actor_id: str, job_id: str) -> EditJob:
        assert actor_id == drv.ACTOR_ID
        self._polls[job_id] += 1
        return self._job(job_id)

    async def cancel(self, actor_id: str, job_id: str) -> EditJob:
        assert actor_id == drv.ACTOR_ID
        self.cancels.append(job_id)
        self._cancelled.add(job_id)
        return self._job(job_id)

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs:
        assert actor_id == drv.ACTOR_ID
        if self.outputs_error is not None:
            raise self.outputs_error
        state = self._state(job_id)
        passed = state is _State.COMPLETED
        digest = hashlib.sha256(self.image).hexdigest()
        finished = state in {_State.COMPLETED, _State.COMPLETED_UNVERIFIED}
        timings = [
            {"stage": "visual_verify", "scope": "final-1", "seconds": 2.5},
            {"stage": "identity_verify", "scope": "final-1", "seconds": 0.5},
        ]
        outputs = EditOutputs(
            passed=passed,
            unverified_reason=None,
            cap_reasons=(),
            delivered_sha256=digest if passed else None,
            images=(EditImage("raw_candidate", digest, "image/png", self.image),)
            if finished
            else (),
            final_reports=({"report_sha256": "f" * 64, "stage_timings": timings, "error": None},)
            if finished
            else (),
            error=None,
        )
        return outputs if self.outputs_change is None else self.outputs_change(outputs)

    def passes(self, case_id: str) -> bool:
        from image_correction.language_fields import CountReading

        scene = self.scenes[case_id]
        reading = CountReading("added", 2, None, "single", False, "cups")
        observation = observe_count(
            ADD_MORE,
            CountBound.RELATIVE,
            2,
            scene.observed,
            CUPS,
            scene.source,
            reading=reading,
        )
        binding = CountBinding(CUPS, True, fields=True, reading=reading)
        return relative_attested(self.method, ADD_MORE, observation, binding, scene.reference)

    def _state(self, job_id: str) -> _State:
        case_id = self._case[job_id]
        if job_id in self._cancelled and self.cancel_settles:
            return _State.CANCELLED
        if case_id in self.transient_polls:
            until_poll, transient_state = self.transient_polls[case_id]
            if self._polls[job_id] <= until_poll:
                return transient_state
        if self._polls[job_id] == 0 or case_id in self.hold:
            return _State.CANDIDATE_RUNNING
        if case_id in self.pause:
            return self.pause[case_id]
        return _State.COMPLETED if self.passes(case_id) else _State.COMPLETED_UNVERIFIED

    def _job(self, job_id: str) -> EditJob:
        return EditJob(
            job_id=job_id,
            actor_id=drv.ACTOR_ID,
            state=self._state(job_id),
            reason_code=None,
            version=1,
            etag="e" * 64,
            created_at=_MOMENT,
            updated_at=_MOMENT,
            deadline_at=_MOMENT,
            cancel_requested=job_id in self._cancelled,
            request_sha256="a" * 64,
            candidate_review_mode=self.review_mode,
        )


def _run(
    root: Path,
    plan_document: dict[str, Any],
    service: Any,
    *,
    run_id: str = "run-1",
    environment: dict[str, Any] | None = None,
    claude: Any = None,
    gemini: Any = None,
) -> tuple[int, dict[str, Any]]:
    clock = FakeClock()
    outcome: tuple[int, dict[str, Any]] = asyncio.run(
        drv.run_plan(
            drv.parse_plan(plan_document),
            paths=ProjectPaths(root),
            service=service,
            claude=claude,
            gemini=gemini,
            run_id=run_id,
            environment=environment or {"python": "test"},
            plan_sha256="c" * 64,
            clock=clock,
            sleep=clock.sleep,
            now=lambda: _MOMENT,
        )
    )
    return outcome


# --- plan ----------------------------------------------------------------------------------


def test_the_example_edit_plan_parses_and_states_every_request_permission() -> None:
    document = _read(_EDIT_PLAN_EXAMPLE)
    plan = drv.parse_plan(document)
    assert plan.edit is not None and plan.gemini_success_budget == 0
    assert set(document["policy"]) == set(POLICY) and document["policy"] == POLICY
    assert plan.output_root.startswith("runs/")
    assert all(case.source_image.startswith("data/") for case in plan.cases)
    # The operator replaces each zero digest with the SHA-256 of the source it names.
    assert {case.source_sha256 for case in plan.cases} == {"0" * 64}
    assert drv.parse_plan(drv._plan_document(plan)) == plan


def test_edit_plan_non_default_values_reach_the_plan_and_round_trip() -> None:
    policy = POLICY | {
        "allow_pose_change": True,
        "allow_layout_change": True,
        "allow_global_edit": True,
        "placement_approval": "approved_scope",
        "preservation_mode": "pixel_exact",
        "require_same_size": False,
        "max_edit_rounds": 3,
        "max_reference_images": 2,
        "max_extra_vlm_calls": 0,
    }
    plan = drv.parse_plan(
        _edit_plan(
            provider_profile_id="local-flux2:edit",
            policy=policy,
            cases=[_edit_case("edit-z", "remove the lamp", source_image="runs/src/x.png")],
            job_deadline_seconds=7.5,
            inter_job_cooldown_seconds=2,
        )
    )
    assert plan.edit.provider_profile_id == "local-flux2:edit"
    assert plan.edit.policy.model_dump(include=set(POLICY)) == policy
    assert (plan.job_deadline_seconds, plan.inter_job_cooldown_seconds) == (7.5, 2.0)
    case = plan.cases[0]
    assert (case.case_id, case.prompt, case.source_image) == (
        "edit-z",
        "remove the lamp",
        "runs/src/x.png",
    )
    document = drv._plan_document(plan)
    assert document["schema"] == drv.EDIT_PLAN_SCHEMA and "gemini_success_budget" not in document
    assert drv.parse_plan(json.loads(json.dumps(document))) == plan


def _mutated(path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    document = _edit_plan()
    target: Any = document
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        (("policy",), KeyError, "plan_keys_invalid"),
        (("gemini_success_budget",), 0, "plan_keys_invalid"),
        (("cases", 0, "n"), 1, "plan_case_keys_invalid"),
        (("cases", 0, "source_sha256"), KeyError, "plan_case_keys_invalid"),
        (("cases", 0, "case_id"), "Edit A", "plan_case_id_invalid"),
        (("cases", 0, "prompt"), "   ", "plan_prompt_invalid"),
        (("cases", 0, "source_image"), "", "plan_source_image_invalid"),
        (("cases", 0, "source_image"), 3, "plan_source_image_invalid"),
        (("cases", 0, "source_image"), "d" * 4_097, "plan_source_image_invalid"),
        (("cases", 0, "source_sha256"), "A" * 64, "plan_source_sha256_invalid"),
        (("cases", 0, "source_sha256"), "0" * 63, "plan_source_sha256_invalid"),
        (("cases", 1, "case_id"), "edit-a", "plan_case_id_duplicate"),
        (("cases",), [], "plan_cases_invalid"),
        (("job_deadline_seconds",), 0, "plan_job_deadline_invalid"),
        (("provider_profile_id",), 3, "plan_provider_profile_invalid"),
        (("provider_profile_id",), "", "plan_provider_profile_invalid"),
        (("provider_profile_id",), "-local", "plan_provider_profile_invalid"),
        (("provider_profile_id",), "p" * 129, "plan_provider_profile_invalid"),
        (("policy",), ["allow_cloud"], "plan_policy_keys_invalid"),
        (("policy", "max_edit_rounds"), KeyError, "plan_policy_keys_invalid"),
        (("policy", "reference_asset_paste"), False, "plan_policy_keys_invalid"),
        (("policy", "allow_pose_change"), "yes", "plan_policy_invalid"),
        (("policy", "max_extra_vlm_calls"), -1, "plan_policy_invalid"),
        (("policy", "placement_approval"), "auto", "plan_policy_invalid"),
        # A plan reader holds no profile: ``allow_cloud: true`` is form-valid here and is
        # authorized (or refused as ``plan_cloud_edit_unsupported``) by the profile gate below.
        (("policy", "allow_cloud"), "true", "plan_policy_invalid"),
        (("policy", "allow_cloud"), 1, "plan_policy_invalid"),
        (("policy", "allow_cloud"), None, "plan_policy_invalid"),
    ],
)
def test_a_malformed_edit_plan_is_refused(path: tuple[Any, ...], value: Any, code: str) -> None:
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(_mutated(path, value))
    assert caught.value.code == code


def test_a_generation_plan_never_takes_edit_cases_or_request_fields() -> None:
    generation = _edit_plan(schema=drv.PLAN_SCHEMA)
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(generation)
    assert caught.value.code == "plan_keys_invalid"


def _write_plan(root: Path, document: dict[str, Any]) -> Path:
    (root / "configs").mkdir(exist_ok=True)
    (root / "configs" / "plan.json").write_text(json.dumps(document), encoding="utf-8")
    return Path("configs/plan.json")


def test_read_plan_checks_every_source_before_any_model_starts(tmp_path: Path) -> None:
    _write_source(tmp_path)
    plan, digest = drv.read_plan(ProjectPaths(tmp_path), _write_plan(tmp_path, _edit_plan()))
    assert len(plan.cases) == 2
    assert digest == hashlib.sha256((tmp_path / "configs/plan.json").read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("source_image", "setup", "code"),
    [
        (SOURCE_PATH, "other_bytes", "plan_source_digest_mismatch"),
        ("data/e2e-edit/absent.png", None, "plan_source_path_refused"),
        ("configs/source.png", "configs_file", "plan_source_path_refused"),
        ("../outside.png", None, "plan_source_path_refused"),
        ("data/e2e-edit", "directory", "plan_source_unreadable"),
        (SOURCE_PATH, "too_large", "plan_source_too_large"),
    ],
)
def test_read_plan_refuses_an_unusable_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_image: str,
    setup: str | None,
    code: str,
) -> None:
    if setup == "other_bytes":
        _write_source(tmp_path, data=_png(4, 3, shade=99))
    elif setup == "configs_file":
        _write_source(tmp_path, "configs/source.png")
    elif setup == "directory":
        (tmp_path / "data" / "e2e-edit").mkdir(parents=True)
    elif setup == "too_large":
        _write_source(tmp_path)
        monkeypatch.setattr(drv, "MAX_SOURCE_BYTES", len(SOURCE) - 1)
    document = _edit_plan(cases=[_edit_case("edit-a", source_image=source_image)])
    with pytest.raises(drv.E2EError) as caught:
        drv.read_plan(ProjectPaths(tmp_path), _write_plan(tmp_path, document))
    assert caught.value.code == code


# --- the run: method A against method B ----------------------------------------------------


def _profile_labels(**count: Any) -> dict[str, str]:
    from tests.unit.count_qualification_doubles import with_block

    return method_labels(with_block(load_runtime_settings(_PROFILE, _REPOSITORY).settings, **count))


def test_methods_a_and_b_on_one_edit_prompt_set_are_recorded_and_compared(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    labels = {
        # Method A: no relative count passes automatically.
        "run-a": _profile_labels(relative_count={"method": "unverified"}, sam=None),
        # Method B: the SAM cross-check, with the count gate that lets it pass (configs/README).
        "run-b": _profile_labels(use="attest", qualification=bound_block()),
    }
    services = {"run-a": MethodEditService(UNVERIFIED), "run-b": MethodEditService(SAM_CROSS_CHECK)}
    for index, (run_id, service) in enumerate(services.items()):
        environment = {
            "runtime_config_sha256": str(index + 1) * 64,
            "gpu": ["NVIDIA H200, 143771 MiB, 570.86"],
            "generation_service": {"mode": "in_process"},
            "methods": labels[run_id],
        }
        code, summary = _run(
            tmp_path, _edit_plan(), service, run_id=run_id, environment=environment
        )
        # edit-b never passes, so neither run completes every case; neither aborts.
        assert (code, summary["abort_code"]) == (1, None)
    rows = {
        run_id: {
            row["case_id"]: row
            for row in _read(tmp_path / f"runs/e2e-edit/{run_id}/run-summary.json")["cases"]
        }
        for run_id in services
    }
    a, b = rows["run-a"]["edit-a"], rows["run-b"]["edit-a"]
    assert (a["status"], a["pipeline_passed"], a["deliverable_file"]) == (
        "completed_unverified",
        False,
        None,
    )
    assert (b["status"], b["pipeline_passed"], b["deliverable_file"]) == (
        "completed",
        True,
        "deliverable.png",
    )
    image = services["run-b"].image
    case_dir = tmp_path / "runs/e2e-edit/run-b/edit-a"
    assert (case_dir / "deliverable.png").read_bytes() == image
    assert b["deliverable_sha256"] == hashlib.sha256(image).hexdigest()
    assert (case_dir / "candidates/candidate-0-raw_candidate.png").read_bytes() == image
    for run_id in services:
        assert rows[run_id]["edit-b"]["status"] == "completed_unverified"
    # Same request in both runs except the run's own key and folder.
    first, second = services["run-a"].submissions[0], services["run-b"].submissions[0]
    assert first.request_id == "run-a-edit-a" and first.source_image_id == first.request_id
    assert first.output_dir == "runs/e2e-edit/run-a/edit-a/correction"
    assert replace(first, request_id="x", source_image_id="x", output_dir="x") == replace(
        second, request_id="x", source_image_id="x", output_dir="x"
    )
    assert (
        first.source_bytes == SOURCE
        and first.settings.policy.model_dump(include=set(POLICY)) == POLICY
    )
    assert dict(first.upstream_metadata) == {
        "registered_set": "test edit set",
        "case_id": "edit-a",
        "source_image": SOURCE_PATH,
    }
    # The evidence files of an edit case.
    timing = _read(case_dir / "timing.json")
    assert [item["stage"] for item in timing["final_reports"][0]["stage_timings"]] == [
        "visual_verify",
        "identity_verify",
    ]
    assert timing["driver_wall_seconds"] == b["driver_wall_seconds"] == 5.0
    calls = _read(case_dir / "calls.json")
    # No Gemini counter in this double run: the count is not configured, never a made-up zero.
    assert calls["gemini"] == {
        "call_record": "not_configured",
        "successful_calls": None,
        "unfinished_or_failed_calls": None,
    }
    assert _read(case_dir / "job.json")["state"] == "completed"
    plan_record = _read(tmp_path / "runs/e2e-edit/run-b/plan.json")
    assert plan_record["plan"]["schema"] == drv.EDIT_PLAN_SCHEMA
    # The comparison report reads both runs as one edit prompt set and two methods.
    (tmp_path / "configs").mkdir(exist_ok=True)
    spec = {
        "schema": SPEC_SCHEMA,
        "latency_target_seconds": 40.0,
        "target_percentile": 95,
        "small_n_threshold": 1,
        "runs": [
            {"run_directory": f"runs/e2e-edit/{run_id}", "state": "warm", "labels": None}
            for run_id in services
        ],
    }
    (tmp_path / "configs" / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    report = build_report(ProjectPaths(tmp_path), "configs/spec.json")
    assert report["prompt_set"]["flow"] == "edit"
    assert {"relative_count", "count_route"} <= set(report["varying_labels"])
    groups = {group["methods"]["relative_count"]: group for group in report["groups"]}
    assert groups["unverified"]["counts"]["passed"] == 0
    assert groups["unverified"]["counts"]["unverified"] == 2
    assert groups["cross_check:sam"]["counts"]["passed"] == 1
    # The per-method answer the operator reads: B meets the target, A has no pass to measure.
    assert groups["cross_check:sam"]["target"]["verdict"] == "met"
    assert groups["unverified"]["target"]["verdict"] == "undetermined"


# --- the run: refusals, deadlines and incomplete evidence ----------------------------------


def _rows(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["case_id"]: row for row in summary["cases"]}


def test_a_source_changed_after_the_plan_is_never_submitted(tmp_path: Path) -> None:
    _write_source(tmp_path, data=_png(4, 3, shade=99))
    service = MethodEditService(SAM_CROSS_CHECK)
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert (row["status"], row["reason_code"]) == ("submit_refused", "source_digest_mismatch")
    assert service.submissions == [] and summary["abort_code"] is None


def test_a_missing_source_at_run_time_is_a_refused_case(tmp_path: Path) -> None:
    service = MethodEditService(SAM_CROSS_CHECK)
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert (row["status"], row["reason_code"]) == ("submit_refused", "source_path_refused")
    assert service.submissions == []


def test_a_refused_submission_is_recorded_and_the_next_case_runs(tmp_path: Path) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.refuse["edit-a"] = EditRefusedError("edit_job_exists")
    _code, summary = _run(tmp_path, _edit_plan(), service)
    rows = _rows(summary)
    assert (rows["edit-a"]["status"], rows["edit-a"]["reason_code"]) == (
        "submit_refused",
        "edit_job_exists",
    )
    assert rows["edit-b"]["status"] == "completed_unverified"
    assert summary["abort_code"] is None


@pytest.mark.parametrize("where", ["submit", "outputs"])
def test_a_case_the_service_cannot_settle_aborts_the_run(tmp_path: Path, where: str) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    if where == "submit":
        service.refuse["edit-a"] = EditServiceError("edit_submission_ambiguous")
    else:
        service.outputs_error = EditServiceError("edit_job_unreadable")
    code, summary = _run(tmp_path, _edit_plan(), service)
    rows = _rows(summary)
    assert rows["edit-a"]["status"] == "service_error"
    if where == "submit":
        assert rows["edit-a"]["reason_code"] == "edit_submission_ambiguous"
        assert rows["edit-a"]["idempotency_key"] == "run-1-edit-a"
    else:
        assert rows["edit-a"]["reason_code"] == "edit_job_unreadable"
        assert rows["edit-a"]["job_id"] == "run-1-edit-a"
    # A job of the case may still hold the GPU: no further case starts.
    assert rows["edit-b"]["status"] == "skipped_after_abort"
    assert (code, summary["abort_code"]) == (1, "service_error")
    assert len(service.submissions) == 1


def _no_pass(outputs: EditOutputs) -> EditOutputs:
    return replace(outputs, passed=False, unverified_reason="disposition_missing")


def _bad_digest(outputs: EditOutputs) -> EditOutputs:
    image = outputs.images[0]
    return replace(outputs, images=(replace(image, sha256="0" * 64),))


def _bad_media(outputs: EditOutputs) -> EditOutputs:
    image = outputs.images[0]
    return replace(outputs, images=(replace(image, media_type="image/gif"),))


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (_no_pass, None),
        (_bad_digest, "candidate_digest_mismatch"),
        (_bad_media, "candidate_media_unsupported"),
    ],
)
def test_a_completed_job_without_a_verified_deliverable_is_never_a_pass(
    tmp_path: Path, change: Callable[[EditOutputs], EditOutputs], error: str | None
) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.outputs_change = change
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert (row["status"], row["state"], row["deliverable_file"]) == (
        "evidence_incomplete",
        "completed",
        None,
    )
    assert row["error"] == error
    assert summary["cases_completed"] == 0


@pytest.mark.parametrize(
    "state",
    [
        _State.AWAITING_CANDIDATE_REVIEW,
        _State.AWAITING_ROUTE_AUTHORIZATION,
        _State.AWAITING_PLAN_REVIEW,
        _State.NEEDS_REVIEW,
    ],
)
def test_a_job_paused_for_a_person_settles_its_case_unverified(
    tmp_path: Path, state: _State
) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.review_mode = "always_review"
    service.pause["edit-a"] = state
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert (row["status"], row["pipeline_passed"]) == (state.value, False)
    # Settled on the first poll in manual review mode: a person's pause is never waited on.
    assert row["driver_wall_seconds"] == 5.0 and service.cancels == []


def test_automatic_mode_keeps_waiting_past_transient_awaiting_plan_review(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.review_mode = "automatic"
    service.transient_polls["edit-a"] = (2, _State.AWAITING_PLAN_REVIEW)
    code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert code == 0 and service.cancels == []
    assert (row["state"], row["status"], row["pipeline_passed"]) == ("completed", "completed", True)
    # Polled at t=5s (awaiting_plan_review), t=10s (awaiting_plan_review), t=15s (completed).
    assert row["driver_wall_seconds"] == 15.0


@pytest.mark.parametrize("settles", [True, False])
def test_an_edit_job_past_its_deadline_is_cancelled_once(tmp_path: Path, settles: bool) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.hold.add("edit-a")
    service.cancel_settles = settles
    code, summary = _run(tmp_path, _edit_plan(), service)
    rows = _rows(summary)
    assert service.cancels == ["run-1-edit-a"]
    if settles:
        assert rows["edit-a"]["status"] == "deadline_cancelled_job"
        assert rows["edit-b"]["status"] == "completed_unverified"
        assert summary["abort_code"] is None
    else:
        assert rows["edit-a"]["status"] == "deadline_not_terminal_job"
        assert rows["edit-b"]["status"] == "skipped_after_abort"
        assert summary["abort_code"] == "job_not_terminal_after_cancel"
    assert rows["edit-a"]["pipeline_passed"] is False and code == 1


def test_the_claude_escalation_of_an_edit_job_is_recorded(tmp_path: Path) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    _code, summary = _run(
        tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service, claude=FakeCounter()
    )
    row = _rows(summary)["edit-a"]
    assert row["claude_job_escalation"] == {"status": "ok", "counts": {"escalations": 0}}
    assert summary["claude"]["before"]["status"] == "ok"
    assert summary["gemini"]["success_budget"] == 0


# --- real call counts, never constants (fixdiag1219) ----------------------------------------


class StepCounter:
    """Labelled double of a Claude ledger: its snapshot moves 3 calls per submitted case and its
    per-job view is unmeasured, as the named-edit counter's is (slots are arm-wide)."""

    def __init__(self, service: MethodEditService) -> None:
        self._service = service

    def snapshot(self) -> dict[str, int]:
        return {"consumed": 3 * len(self._service.submissions), "fixed": 7}

    def job(self, job_id: str) -> dict[str, int]:
        raise drv.CallCountUnmeasuredError("named_edit_slots_are_arm_wide")


def test_the_claude_count_of_an_edit_case_is_its_real_ledger_change(tmp_path: Path) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    _code, summary = _run(tmp_path, _edit_plan(), service, claude=StepCounter(service))
    for case_id in ("edit-a", "edit-b"):
        row = _rows(summary)[case_id]
        # A snapshot difference, not a constant; an unchanged counter is left out.
        assert row["claude_call_delta"] == {"status": "ok", "counts_delta": {"consumed": 3}}
        assert row["claude_job_escalation"] == {
            "status": "unmeasured",
            "reason": "named_edit_slots_are_arm_wide",
        }
    calls = _read(tmp_path / "runs/e2e-edit/run-1/edit-a/calls.json")
    assert calls["claude_delta"]["counts_delta"] == {"consumed": 3}


def test_an_unreadable_or_absent_claude_ledger_is_never_a_zero_delta(tmp_path: Path) -> None:
    _write_source(tmp_path)
    _code, summary = _run(
        tmp_path,
        _edit_plan(cases=[_edit_case("edit-a")]),
        MethodEditService(SAM_CROSS_CHECK),
        claude=FakeCounter(fail=True),
    )
    assert _rows(summary)["edit-a"]["claude_call_delta"] == {
        "status": "unmeasured",
        "reason": "claude_snapshot_unreadable",
    }
    _code, summary = _run(
        tmp_path,
        _edit_plan(cases=[_edit_case("edit-a")]),
        MethodEditService(SAM_CROSS_CHECK),
        run_id="run-2",
    )
    assert _rows(summary)["edit-a"]["claude_call_delta"] == {"status": "not_configured"}


def test_the_named_edit_counter_has_no_per_job_view_and_says_so() -> None:
    counter = object.__new__(drv.NamedEditLedgerCounter)
    with pytest.raises(drv.CallCountUnmeasuredError) as caught:
        counter.job("any-job")
    assert caught.value.reason == "named_edit_slots_are_arm_wide"


def _book_gemini_call(
    ledger: GeminiVlmCallLedger, number: int, job_id: str, job_index: int, state: str
) -> None:
    """Book one call of ``job_id`` in the real Gemini VLM ledger and settle it in ``state``."""

    call_id = f"gemini-vlm:{number}"
    reservation = ledger.reserve(
        call_id,
        gemini_digest(call_id),
        "concept_select",
        job_id,
        job_mode=GEMINI_MODE,
        original_sha256=gemini_job_digest(job_index),
        usd_call=gemini_usd_call(),
        role_cap=None,
    )
    if state != "cancelled":
        ledger.dispatch(reservation)
    ledger.settle(reservation, state)  # type: ignore[arg-type]


def _gemini_ledger(root: Path) -> tuple[GeminiVlmCallLedger, Any]:
    settings, manifest = gemini_manifest_for(gemini_raw_settings())
    ledger = GeminiVlmCallLedger(ProjectPaths(root), settings, manifest, clock=GeminiClock())
    counter = drv.GeminiVlmLedgerCounter(
        ProjectPaths(root), SimpleNamespace(ledger=settings.ledger)
    )
    return ledger, counter


def test_the_gemini_count_of_an_edit_case_is_read_from_the_ledger_that_booked_it(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    ledger, counter = _gemini_ledger(tmp_path)
    # edit-a: two succeeded calls, one API error and one never-sent (cancelled) reservation.
    for number, state in enumerate(["succeeded", "succeeded", "api_error", "cancelled"]):
        _book_gemini_call(ledger, number, "run-1-edit-a", 0, state)
    _book_gemini_call(ledger, 4, "run-1-edit-b", 1, "succeeded")
    _code, summary = _run(
        tmp_path, _edit_plan(), MethodEditService(SAM_CROSS_CHECK), gemini=counter
    )
    rows = _rows(summary)
    fields = ("gemini_call_record", "gemini_successful_calls", "gemini_unfinished_or_failed_calls")
    assert tuple(rows["edit-a"][name] for name in fields) == ("ledger_read", 2, 1)
    assert tuple(rows["edit-b"][name] for name in fields) == ("ledger_read", 1, 0)
    calls = _read(tmp_path / "runs/e2e-edit/run-1/edit-a/calls.json")["gemini"]
    assert calls["call_record"] == "ledger_read" and calls["source"] == "gemini_vlm_ledger"
    assert calls["counts"] == {
        "concept_select.succeeded": 2,
        "concept_select.api_error": 1,
        "concept_select.cancelled": 1,
    }
    assert summary["gemini"] == {
        "success_budget": 0,
        "call_record": "ledger_read",
        "successful_calls": 3,
        "remaining": 0,
        "unfinished_or_failed_calls_not_counted": 1,
    }
    terminal = _read(tmp_path / "runs/e2e-edit/run-1/edit-a/terminal.json")
    assert terminal["gemini_successful_calls"] == 2


def test_a_job_the_ledger_never_booked_is_a_read_zero_not_an_unmeasured_count(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    ledger, counter = _gemini_ledger(tmp_path)
    _book_gemini_call(ledger, 0, "another-job", 3, "succeeded")
    _code, summary = _run(
        tmp_path,
        _edit_plan(cases=[_edit_case("edit-a")]),
        MethodEditService(SAM_CROSS_CHECK),
        gemini=counter,
    )
    row = _rows(summary)["edit-a"]
    assert (row["gemini_call_record"], row["gemini_successful_calls"]) == ("ledger_read", 0)


def test_a_case_that_failed_after_submit_makes_the_gemini_block_unmeasured(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    ledger, counter = _gemini_ledger(tmp_path)
    for number in range(2):
        _book_gemini_call(ledger, number, "run-1-edit-a", 0, "succeeded")
    service = MethodEditService(SAM_CROSS_CHECK)
    # The submit reply was lost: the job may exist and book paid calls the driver cannot see.
    service.refuse["edit-b"] = EditServiceError("edit_submission_ambiguous")
    _code, summary = _run(tmp_path, _edit_plan(), service, gemini=counter)
    rows = _rows(summary)
    assert rows["edit-a"]["gemini_call_record"] == "ledger_read"
    assert "gemini_call_record" not in rows["edit-b"]
    assert summary["gemini"]["call_record"] == "unmeasured"
    assert summary["gemini"]["successful_calls"] is None
    assert summary["gemini"]["remaining"] is None
    assert summary["gemini"]["cases_not_measured"] == ["edit-b"]


@pytest.mark.parametrize("named", ["job_id", "idempotency_key"])
def test_a_row_naming_a_job_without_a_call_record_is_never_skipped_in_the_sum(named: str) -> None:
    ok = {
        "case_id": "a",
        "gemini_call_record": "ledger_read",
        "gemini_successful_calls": 2,
        "gemini_unfinished_or_failed_calls": 0,
    }
    failed = {"case_id": "b", "status": "service_error", named: "run-b"}
    never_ran = {"case_id": "c", "status": "skipped_after_abort", "job_id": None}
    plan = SimpleNamespace(gemini_success_budget=10)
    block = drv._edit_gemini_summary(plan, [ok, failed, never_ran])  # type: ignore[arg-type]
    assert (block["call_record"], block["successful_calls"], block["remaining"]) == (
        "unmeasured",
        None,
        None,
    )
    assert block["cases_not_measured"] == ["b"]
    # A row that never reached a service has no job: it stays out of the sum.
    clean = drv._edit_gemini_summary(plan, [ok, never_ran])  # type: ignore[arg-type]
    assert (clean["call_record"], clean["successful_calls"], clean["remaining"]) == (
        "ledger_read",
        2,
        8,
    )


@pytest.mark.parametrize(
    ("ledger_bytes", "reason"),
    [
        (None, "gemini_ledger_file_absent"),
        (b"this is not a database", "gemini_ledger_unreadable"),
    ],
)
def test_a_gemini_ledger_that_cannot_be_read_is_unmeasured_never_zero(
    tmp_path: Path, ledger_bytes: bytes | None, reason: str
) -> None:
    _write_source(tmp_path)
    settings, _manifest = gemini_manifest_for(gemini_raw_settings())
    if ledger_bytes is not None:
        target = tmp_path / settings.ledger.path
        target.parent.mkdir(parents=True)
        target.write_bytes(ledger_bytes)
    counter = drv.GeminiVlmLedgerCounter(
        ProjectPaths(tmp_path), SimpleNamespace(ledger=settings.ledger)
    )
    _code, summary = _run(
        tmp_path,
        _edit_plan(cases=[_edit_case("edit-a")]),
        MethodEditService(SAM_CROSS_CHECK),
        gemini=counter,
    )
    row = _rows(summary)["edit-a"]
    assert row["gemini_call_record"] == "unmeasured"
    assert row["gemini_call_unmeasured_reason"] == reason
    assert row["gemini_successful_calls"] is None
    assert row["gemini_unfinished_or_failed_calls"] is None
    calls = _read(tmp_path / "runs/e2e-edit/run-1/edit-a/calls.json")["gemini"]
    assert (calls["call_record"], calls["reason"], calls["successful_calls"]) == (
        "unmeasured",
        reason,
        None,
    )
    assert summary["gemini"]["successful_calls"] is None
    assert summary["gemini"]["call_record"] == "unmeasured"


def test_an_edit_run_without_a_gemini_counter_reports_not_configured(tmp_path: Path) -> None:
    _write_source(tmp_path)
    _code, summary = _run(
        tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), MethodEditService(SAM_CROSS_CHECK)
    )
    row = _rows(summary)["edit-a"]
    assert (row["gemini_call_record"], row["gemini_successful_calls"]) == ("not_configured", None)
    assert summary["gemini"]["call_record"] == "not_configured"
    assert summary["gemini"]["successful_calls"] is None


# --- the held candidate's gate decision (fixdiag1219) ---------------------------------------


def _held_gate() -> dict[str, Any]:
    """The stored gate decision of a candidate held for review (test fixture)."""

    reasons = ["verifier_uncertainty", "mandatory_requirement_unverifiable"]
    return {
        "status": "needs_review",
        "terminal_stage": "result_gate",
        "reason_codes": reasons,
        "final_decision": {
            "status": "needs_review",
            "reason_codes": reasons,
            "advisory_check_ids": [],
        },
        "requirement_checks": [{"id": "req-count", "status": "uncertain", "evidence": "two?"}],
        "preservation_checks": [{"id": "pres-bg", "status": "preserved", "evidence": None}],
    }


def _held(outputs: EditOutputs) -> EditOutputs:
    report = {
        "report_sha256": "f" * 64,
        "stage_timings": None,
        "gate_decision": _held_gate(),
        "error": None,
    }
    return replace(outputs, passed=False, final_reports=(report,))


def test_terminal_json_names_why_the_candidate_was_held_for_review(tmp_path: Path) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.outputs_change = _held
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-b")]), service)
    row = _rows(summary)["edit-b"]
    assert (row["status"], row["pipeline_passed"]) == ("completed_unverified", False)
    expected = {"status": "ok", "reports": [{"report_sha256": "f" * 64, **_held_gate()}]}
    assert row["result_gate"] == expected
    terminal = _read(tmp_path / "runs/e2e-edit/run-1/edit-b/terminal.json")
    assert terminal["result_gate"] == expected
    assert terminal["result_gate"]["reports"][0]["reason_codes"] == _held_gate()["reason_codes"]


def test_a_service_that_omits_the_gate_decision_is_unmeasured_not_empty(tmp_path: Path) -> None:
    _write_source(tmp_path)
    _code, summary = _run(
        tmp_path, _edit_plan(cases=[_edit_case("edit-b")]), MethodEditService(SAM_CROSS_CHECK)
    )
    # The double's report (as an HTTP-read report is) carries timings but no gate decision.
    assert _rows(summary)["edit-b"]["result_gate"] == {
        "status": "unmeasured",
        "reason": "gate_decision_not_in_outputs",
    }


def test_a_job_with_no_final_report_has_no_gate_decision_to_show(tmp_path: Path) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.review_mode = "always_review"
    service.pause["edit-a"] = _State.NEEDS_REVIEW
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    assert _rows(summary)["edit-a"]["result_gate"] == {
        "status": "unmeasured",
        "reason": "no_final_report",
    }


def test_audit_reason_codes_are_unmeasured_when_the_planning_evidence_is_unavailable(
    tmp_path: Path,
) -> None:
    _write_source(tmp_path)
    service = MethodEditService(SAM_CROSS_CHECK)
    _code, summary = _run(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service)
    row = _rows(summary)["edit-a"]
    assert (row["planning_evidence_status"], row["audit_reason_codes"]) == ("unavailable", None)
    service = MethodEditService(SAM_CROSS_CHECK)
    service.outputs_change = lambda outputs: replace(
        outputs, planning={"status": "available", "audit_codes": ["audit_x"]}
    )
    _code, summary = _run(
        tmp_path, _edit_plan(cases=[_edit_case("edit-a")]), service, run_id="run-2"
    )
    row = _rows(summary)["edit-a"]
    assert (row["planning_evidence_status"], row["audit_reason_codes"]) == (
        "available",
        ["audit_x"],
    )


def test_a_plan_runs_only_on_its_own_kind_of_service(tmp_path: Path) -> None:
    _write_source(tmp_path)
    generation_plan = {
        "schema": drv.PLAN_SCHEMA,
        "registered_set": "test set",
        "output_root": "runs/e2e-test",
        "job_deadline_seconds": 100,
        "run_deadline_seconds": 1000,
        "cancel_grace_seconds": 10,
        "poll_interval_seconds": 5,
        "inter_job_cooldown_seconds": 0,
        "gemini_success_budget": 0,
        "cases": [
            {
                "case_id": "e2e-a",
                "prompt": "p",
                "n": 1,
                "generator_id": None,
                "seed": None,
                "allow_cloud": False,
                "aspect_ratio": None,
                "size": None,
            }
        ],
    }
    for document, service in (
        (_edit_plan(), _completed_service("p")),
        (generation_plan, MethodEditService(SAM_CROSS_CHECK)),
    ):
        with pytest.raises(drv.E2EError) as caught:
            _run(tmp_path, document, service)
        assert caught.value.code == "plan_service_mismatch"
    assert not (tmp_path / "runs").exists()


# --- production wiring (labelled doubles for the runtime) --------------------------------


class _LiveService(MethodEditService):
    def __init__(self) -> None:
        super().__init__(SAM_CROSS_CHECK)
        self.started = False
        self.closed = False

    async def start(self) -> None:
        self.started = True

    async def aclose(self) -> None:
        self.closed = True


def _settings(
    *, correction: Any = "enabled", pipeline: Any = None, mode: str = "automatic"
) -> SimpleNamespace:
    if correction == "enabled":
        correction = SimpleNamespace(
            service=SimpleNamespace(enabled=True), review=SimpleNamespace(mode=mode)
        )
    return SimpleNamespace(
        correction=correction,
        generation_pipeline=pipeline,
        claude=None,
        # The fields the run's VLM arm label reads (decision 412); no arm is configured.
        verification=SimpleNamespace(provider_id="local_vlm", model_id=None),
        count_verification=None,
        merged_vlm=None,
        vlm_diagnostic=None,
        placement_planning=None,
    )


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    settings: SimpleNamespace,
    service: Any,
) -> list[Any]:
    resolved = SimpleNamespace(project_paths=ProjectPaths(tmp_path), settings=settings)
    built: list[Any] = []
    monkeypatch.setattr(drv, "load_runtime_settings", lambda _config, _root: resolved)
    monkeypatch.setattr(drv, "probe_gpu", lambda _timeout: None)
    monkeypatch.setattr(drv, "method_labels", lambda value: {"read": str(id(value))})
    monkeypatch.setattr(
        "image_correction.reviewed_authorizations.runtime_config_sha256", lambda _resolved: "d" * 64
    )

    def build(value: Any) -> Any:
        assert value is resolved
        built.append(value)
        if isinstance(service, Exception):
            raise service
        return service

    monkeypatch.setattr(
        "image_correction.edit_e2e_service.CorrectionEditService.from_resolved",
        staticmethod(build),
    )
    # `run_plan` binds `sleep=asyncio.sleep` at definition time, so patch its own default.
    monkeypatch.setattr(
        drv.run_plan, "__kwdefaults__", {**drv.run_plan.__kwdefaults__, "sleep": FakeClock().sleep}
    )
    (tmp_path / "configs").mkdir(exist_ok=True)
    (tmp_path / "configs" / "profile.yaml").write_text("x: 1\n", encoding="utf-8")
    _write_plan(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]))
    _write_source(tmp_path)
    return built


def _run_live(tmp_path: Path, **overrides: Any) -> tuple[int, dict[str, Any]]:
    arguments: dict[str, Any] = {
        "project_root": tmp_path,
        "config_path": Path("configs/profile.yaml"),
        "plan_path": Path("configs/plan.json"),
        "run_id": "live-1",
        "require_venv": False,
        "gpu_probe_timeout_seconds": 15.0,
    }
    arguments.update(overrides)
    outcome: tuple[int, dict[str, Any]] = asyncio.run(drv.run_live(**arguments))
    return outcome


def test_run_live_runs_an_edit_plan_on_the_in_process_correction_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _LiveService()
    settings = _settings()
    _wire(monkeypatch, tmp_path, settings=settings, service=service)
    code, summary = _run_live(tmp_path)
    assert (code, summary["cases_completed"]) == (0, 1)
    assert service.started and service.closed
    environment = _read(tmp_path / "runs/e2e-edit/live-1/environment.json")
    assert environment["generation_service"] == {"mode": "in_process"}
    assert environment["runtime_config_sha256"] == "d" * 64
    # Decision 305: the methods are read from this run's own resolved settings.
    assert environment["methods"] == {"read": str(id(settings))}


def test_run_live_closes_the_edit_service_when_the_run_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _LiveService()
    _wire(monkeypatch, tmp_path, settings=_settings(), service=service)
    (tmp_path / "runs" / "e2e-edit" / "live-1").mkdir(parents=True)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == "run_directory_exists"
    assert service.started and service.closed and service.submissions == []


@pytest.mark.parametrize(
    ("settings", "client", "code"),
    [
        (_settings(), Path("configs/client.yaml"), "edit_plan_needs_in_process"),
        (_settings(correction=None), None, "correction_service_disabled"),
        (
            _settings(
                correction=SimpleNamespace(
                    service=SimpleNamespace(enabled=False),
                    review=SimpleNamespace(mode="automatic"),
                )
            ),
            None,
            "correction_service_disabled",
        ),
        (
            _settings(pipeline=SimpleNamespace(enabled=True)),
            None,
            "edit_plan_needs_correction_profile",
        ),
        (_settings(mode="human"), None, "edit_review_mode_not_automatic"),
    ],
)
def test_run_live_refuses_an_edit_plan_on_an_unusable_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    settings: SimpleNamespace,
    client: Path | None,
    code: str,
) -> None:
    built = _wire(monkeypatch, tmp_path, settings=settings, service=_LiveService())
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path, service_client=client)
    assert caught.value.code == code
    assert built == [] and not (tmp_path / "runs").exists()


def test_run_live_maps_a_refused_correction_composition(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from image_correction.correction_production import CorrectionProductionError

    for error, code in (
        (CorrectionProductionError("C:/secret/path is missing"), "correction_composition_refused"),
        (EditServiceError("correction_service_disabled"), "correction_service_disabled"),
    ):
        _wire(monkeypatch, tmp_path, settings=_settings(), service=error)
        with pytest.raises(drv.E2EError) as caught:
            _run_live(tmp_path)
        assert caught.value.code == code and "secret" not in str(caught.value)
    assert not (tmp_path / "runs").exists()


# ------------------------------------------------------------------ allow_cloud (decision 429)

CLOUD_POLICY = {**POLICY, "allow_cloud": True}
REFUSED = "plan_cloud_edit_unsupported"


def _ok_profile() -> SimpleNamespace:
    """A labelled double of a profile that passes every rung: the Haiku arm on, a project-operated
    editor route, a local planner and verifier."""

    return SimpleNamespace(
        policy=SimpleNamespace(allow_cloud=True),
        claude=SimpleNamespace(
            enabled=True,
            ledger=object(),
            escalation=SimpleNamespace(
                enabled=True,
                allows=lambda role: role == "merged_vlm_primary",
                primary_vlm_arm=SimpleNamespace(declared=True),
            ),
        ),
        merged_vlm=SimpleNamespace(mode="on"),
        vlm_diagnostic=None,
        generation_pipeline=None,
        editor=SimpleNamespace(
            gemini=None,
            services={
                "local": SimpleNamespace(
                    enabled=True, protocol="project_editor_v1", backend="sdxl_inpainting"
                )
            },
            route_data_boundary=lambda _route_id: "project_operated",
        ),
        requirement_planner=SimpleNamespace(
            gemini_fallback=SimpleNamespace(enabled=False),
            chain=(SimpleNamespace(member="local_vlm"),),
        ),
        verification=SimpleNamespace(provider_id="local"),
    )


def _boundary_error(_route_id: str) -> str:
    raise ConfigurationError("editor route is not configured")


def _set(profile: SimpleNamespace, path: str, value: Any) -> SimpleNamespace:
    target: Any = profile
    *parents, leaf = path.split(".")
    for name in parents:
        target = target[name] if isinstance(target, dict) else getattr(target, name, None)
        if target is None:
            return profile  # an earlier break already removed this branch
    if isinstance(target, dict):
        target[leaf] = value
    elif value is KeyError:
        if hasattr(target, leaf):
            delattr(target, leaf)
    else:
        setattr(target, leaf, value)
    return profile


def _route(**fields: Any) -> SimpleNamespace:
    return SimpleNamespace(
        **{"enabled": True, "protocol": "project_editor_v1", "backend": "sdxl_inpainting", **fields}
    )


# One mutation per rung of the invariant: each breaks exactly one rung of ``_ok_profile``.
BREAKS: dict[str, tuple[str, Any]] = {
    "deployment policy off": ("policy.allow_cloud", False),
    "deployment policy not a bool": ("policy.allow_cloud", "true"),
    "claude absent": ("claude", None),
    "claude disabled": ("claude.enabled", False),
    "claude without a ledger": ("claude.ledger", None),
    "escalation disabled": ("claude.escalation.enabled", False),
    "arm role off": ("claude.escalation.allows", lambda _role: False),
    "other role only": ("claude.escalation.allows", lambda role: role == "merged_vlm"),
    "arm window undeclared": ("claude.escalation.primary_vlm_arm.declared", False),
    "merged step off": ("merged_vlm.mode", "off"),
    "merged step absent": ("merged_vlm", None),
    "vlm diagnostic on": ("vlm_diagnostic", SimpleNamespace(enabled=True)),
    "generation pipeline on": ("generation_pipeline", SimpleNamespace(enabled=True)),
    "gemini editor on": ("editor.gemini", SimpleNamespace(enabled=True)),
    "gemini route": ("editor.services.local", _route(protocol="gemini_interactions")),
    "gemini backend": ("editor.services.local", _route(backend="gemini")),
    "third-party route": ("editor.route_data_boundary", lambda _id: "third_party"),
    "unknown boundary": ("editor.route_data_boundary", lambda _id: "elsewhere"),
    "unreadable boundary": ("editor.route_data_boundary", _boundary_error),
    "gemini planner fallback": (
        "requirement_planner.gemini_fallback",
        SimpleNamespace(enabled=True),
    ),
    "gemini planner member": (
        "requirement_planner.chain",
        (SimpleNamespace(member="local_vlm"), SimpleNamespace(member="gemini")),
    ),
    "unknown planner member": ("requirement_planner.chain", (SimpleNamespace(member="other"),)),
    "foreign verifier": ("verification.provider_id", "gemini"),
    "editor missing": ("editor", KeyError),
    "escalation missing": ("claude.escalation", KeyError),
    "verification missing": ("verification", KeyError),
}


def _broken(*names: str) -> SimpleNamespace:
    profile = _ok_profile()
    for name in names:
        _set(profile, *BREAKS[name])
    return profile


def test_the_double_profile_passes_and_a_disabled_hosted_surface_is_ignored() -> None:
    assert drv.edit_cloud_permitted(_ok_profile())
    for path, value in (
        ("editor.services.local", _route(enabled=False, protocol="gemini_interactions")),
        ("editor.gemini", SimpleNamespace(enabled=False)),
        ("vlm_diagnostic", SimpleNamespace(enabled=False)),
        ("editor.route_data_boundary", lambda _id: "self_hosted"),
        (
            "requirement_planner.chain",
            (SimpleNamespace(member="local_vlm"), SimpleNamespace(member="claude_escalation")),
        ),
        ("requirement_planner", None),
    ):
        assert drv.edit_cloud_permitted(_set(_ok_profile(), path, value)), path


@pytest.mark.parametrize("name", sorted(BREAKS))
def test_every_broken_rung_refuses_the_cloud_permission(name: str) -> None:
    profile = _broken(name)
    assert drv.edit_cloud_permitted(profile) is False
    with pytest.raises(drv.E2EError) as caught:
        drv.require_edit_cloud_permission(profile, drv.parse_plan(_edit_plan(policy=CLOUD_POLICY)))
    assert caught.value.code == REFUSED


def _main_argv(tmp_path: Path) -> list[str]:
    return [
        "--project-root",
        str(tmp_path),
        "--config",
        str(tmp_path / "p.yaml"),
        "--gpu-probe-timeout-seconds",
        "15",
        "--plan",
        str(tmp_path / "plan.json"),
        "--preflight-profile",
        "pf",
        "--verdict-gate",
        "configs/evaluation/r3-verdict-gate.example.yaml",
        "--confirm-live",
    ]


@pytest.mark.parametrize("reason", ["no_window", "edit_provider_unsupported", None])
def test_main_prints_the_refusal_rung_beside_the_code(
    reason: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise drv.E2EError(REFUSED, reason=reason)

    monkeypatch.setattr(drv, "_preflight_refusal", refuse)
    assert drv.main(_main_argv(tmp_path)) == 2
    printed = json.loads(capsys.readouterr().out)
    expected = {"status": "failed", "reason": REFUSED}
    assert printed == (expected if reason is None else {**expected, "detail": reason})


def test_a_plan_without_cloud_permission_never_reads_the_profile() -> None:
    plan = drv.parse_plan(_edit_plan())
    assert plan.edit is not None and not plan.edit.policy.allow_cloud
    # The false path is unchanged: even a profile with every rung broken is not consulted.
    drv.require_edit_cloud_permission(_broken(*BREAKS), plan)
    drv.require_edit_cloud_permission(SimpleNamespace(), plan)


def test_a_cloud_plan_parses_with_no_profile_and_keeps_its_zero_hosted_image_budget() -> None:
    plan = drv.parse_plan(_edit_plan(policy=CLOUD_POLICY))
    assert plan.edit is not None and plan.edit.policy.allow_cloud is True
    assert plan.gemini_success_budget == 0
    assert set(_edit_plan(policy=CLOUD_POLICY)) == set(_edit_plan())


@given(st.sets(st.sampled_from(sorted(BREAKS))))
def test_property_the_permission_holds_exactly_when_no_rung_is_broken(broken: set[str]) -> None:
    assert drv.edit_cloud_permitted(_broken(*sorted(broken))) is (not broken)


def _real_arm_raw() -> dict[str, Any]:
    """The committed dev profile plus the labelled Haiku arm overlays, as a raw mapping."""

    from tests.unit.test_claude_arm_config import overlaid

    return overlaid("dev")


def test_the_real_haiku_arm_profile_is_permitted_without_a_gemini_adapter() -> None:
    raw = _real_arm_raw()
    # The committed dev profile keeps the shared Gemini adapter on; an arm window profile for the
    # edit jobs must not (no Gemini surface behind the flag), so the gate refuses it as committed.
    assert RuntimeSettings.model_validate(raw).editor.gemini is not None
    assert drv.edit_cloud_permitted(RuntimeSettings.model_validate(raw)) is False
    raw["editor"]["gemini"]["enabled"] = False
    assert drv.edit_cloud_permitted(RuntimeSettings.model_validate(raw)) is True


def test_the_real_profile_without_the_arm_is_refused_with_its_gemini_adapter_off() -> None:
    import yaml

    raw = yaml.safe_load((_REPOSITORY / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    raw["editor"]["gemini"]["enabled"] = False
    off = RuntimeSettings.model_validate(raw)
    assert off.claude is None or not off.claude.escalation.allows("merged_vlm_primary")
    assert drv.edit_cloud_permitted(off) is False


def test_the_runtime_refuses_a_request_that_asks_for_more_cloud_than_the_deployment() -> None:
    from image_correction.contracts import CorrectionPolicy
    from image_correction.correction_runtime import (
        CorrectionRuntimeError,
        DurableCorrectionRuntime,
    )

    deployment = SimpleNamespace(
        max_edit_rounds=1,
        max_extra_vlm_calls=0,
        allow_cloud=False,
        allow_pose_change=False,
        allow_layout_change=False,
        allow_global_edit=False,
        allow_partial_result=False,
        allow_approved_placement=False,
        require_same_size=True,
        change_kind_ceiling=(),
    )
    validate = DurableCorrectionRuntime._validate_request_policy
    request = SimpleNamespace(policy=CorrectionPolicy(allow_cloud=True, max_extra_vlm_calls=0))
    with pytest.raises(CorrectionRuntimeError, match="cloud permission exceeds deployment"):
        validate(SimpleNamespace(_settings=deployment), request)  # type: ignore[arg-type]
    deployment.allow_cloud = True
    validate(SimpleNamespace(_settings=deployment), request)  # type: ignore[arg-type]


def _cloud_live(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: SimpleNamespace, service: Any
) -> list[Any]:
    settings = _settings()
    for name, value in vars(profile).items():
        setattr(settings, name, value)
    built = _wire(monkeypatch, tmp_path, settings=settings, service=service)
    _write_plan(tmp_path, _edit_plan(cases=[_edit_case("edit-a")], policy=CLOUD_POLICY))
    # The ledger counter and the arm label read a real Claude block; the double has none.
    monkeypatch.setattr(drv, "_claude_counter", lambda _resolved: None)
    monkeypatch.setattr(drv, "vlm_arm_from_settings", lambda _settings: None)
    return built


def test_run_live_runs_a_cloud_edit_plan_only_on_the_arm_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _LiveService()
    built = _cloud_live(monkeypatch, tmp_path, _ok_profile(), service)
    code, summary = _run_live(tmp_path)
    assert (code, summary["cases_completed"]) == (0, 1) and len(built) == 1
    assert service.started and service.closed
    assert [item.settings.policy.allow_cloud for item in service.submissions] == [True]
    assert service.submissions[0].settings.provider_profile_id == "local-sdxl-inpaint"


@pytest.mark.parametrize("name", ["arm role off", "gemini route", "vlm diagnostic on"])
def test_run_live_refuses_a_cloud_plan_before_any_service_is_built(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    service = _LiveService()
    built = _cloud_live(monkeypatch, tmp_path, _broken(name), service)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == REFUSED
    assert built == [] and not service.started and not (tmp_path / "runs").exists()


def test_run_live_keeps_the_false_plan_unchanged_on_the_arm_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _LiveService()
    _cloud_live(monkeypatch, tmp_path, _ok_profile(), service)
    _write_plan(tmp_path, _edit_plan(cases=[_edit_case("edit-a")]))
    code, _summary = _run_live(tmp_path)
    assert code == 0
    assert [item.settings.policy.allow_cloud for item in service.submissions] == [False]

"""CPU tests for the R3-E2E generation driver (``scripts/r3_e2e/run_generation_e2e.py``).

The generation service, the Claude counter, the clock and the runtime wiring are labelled test
doubles: nothing here starts a model, calls a provider or touches a GPU. A passing run proves the
driver's plan validation, budget guard, deadline handling, evidence files and cleanup, not any
image quality or live inference.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import ConfigurationError
from image_correction.generation_jobs import (
    GenerationJob,
    GenerationJobState,
    GenerationJobStoreError,
)
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    StageFailureError,
)
from image_correction.paths import ProjectPaths
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE

_REPOSITORY = Path(__file__).resolve().parents[2]
_SCRIPT = _REPOSITORY / "scripts" / "r3_e2e" / "run_generation_e2e.py"
_PLAN_EXAMPLE = _REPOSITORY / "configs" / "evaluation" / "r3-e2e-generation-plan.example.json"
_REFERENCE_PLAN_EXAMPLE = (
    _REPOSITORY / "configs" / "evaluation" / "r3-e2e-generation-reference-plan.example.json"
)
_GEMINI_PLAN_EXAMPLE = (
    _REPOSITORY / "configs" / "evaluation" / "r3-e2e-gemini-smoke-plan.example.json"
)


def _load_driver() -> Any:
    name = "run_generation_e2e"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


drv = _load_driver()

_PNG = b"\x89PNG\r\n\x1a\n" + b"test-candidate"
_MOMENT = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
# "1:1" in look-alike fullwidth digits, which the plan grammar refuses.
WIDE_1_1 = "\N{FULLWIDTH DIGIT ONE}:\N{FULLWIDTH DIGIT ONE}"
# Labelled double for ``method_labels``: the wired settings below are a namespace, not
# RuntimeSettings (the real labels are tested in test_method_comparison.py).
METHODS_DOUBLE = {"relative_count": "double-method"}
_State = GenerationJobState


def _plan_dict(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": "r3-e2e-generation-plan/2",
        "registered_set": "test set",
        "output_root": "runs/e2e-test",
        "job_deadline_seconds": 100,
        "run_deadline_seconds": 1000,
        "cancel_grace_seconds": 10,
        "poll_interval_seconds": 5,
        "inter_job_cooldown_seconds": 0,
        "gemini_success_budget": 5,
        "cases": [_case_dict("e2e-a", "prompt a"), _case_dict("e2e-b", "prompt b")],
    }
    document.update(overrides)
    return document


def _case_dict(case_id: str, prompt: str, **overrides: Any) -> dict[str, Any]:
    case: dict[str, Any] = {
        "case_id": case_id,
        "prompt": prompt,
        "n": 2,
        "generator_id": None,
        "seed": None,
        "allow_cloud": False,
        "aspect_ratio": None,
        "size": None,
    }
    case.update(overrides)
    return case


def _job(
    job_id: str,
    state: _State,
    record: Mapping[str, Any] | None = None,
    reason: str | None = None,
) -> GenerationJob:
    return GenerationJob(
        job_id=job_id,
        actor_id=drv.ACTOR_ID,
        state=state,
        version=1,
        request_sha256="a" * 64,
        config_sha256="b" * 64,
        created_at=_MOMENT,
        updated_at=_MOMENT,
        deadline_at=_MOMENT,
        terminal_at=_MOMENT
        if state in {_State.COMPLETED, _State.FAILED, _State.CANCELLED}
        else None,
        cancel_requested=False,
        reason_code=reason,
        record=record if record is not None else {},
    )


def _completed_record(*, produced: int = 2, selected: int | None = 1) -> dict[str, Any]:
    return {
        "prompt": {
            "lineage": {
                "path": "vlm",
                "timing": {
                    "vlm_load_seconds": 12.5,
                    "gpu_lease_wait_seconds": 0.5,
                    "rewrite_call_seconds": 3.0,
                    "local_total_seconds": 16.0,
                    "server_started": True,
                },
            }
        },
        "generation": {"requested": 2, "produced": produced},
        "result": {"selected_candidate": selected, "status": "completed", "passed": True},
        "caps": ["no_quality_claim"],
        "generator_route": "self_hosted",
    }


class FakeScript:
    """What the fake service does for one prompt (a labelled test double)."""

    def __init__(
        self,
        states: list[_State],
        record: Mapping[str, Any] | None = None,
        *,
        reason: str | None = None,
        cancel_settles: bool = True,
        media_type: str = "image/png",
    ) -> None:
        self.states = states
        self.record = record if record is not None else _completed_record()
        self.reason = reason
        self.cancel_settles = cancel_settles
        self.media_type = media_type


class FakeService:
    """Test double for ``GenerationServiceLike``; scripted per prompt, no models."""

    def __init__(self, scripts: dict[str, FakeScript]) -> None:
        self.scripts = scripts
        self.submissions: list[tuple[str, str, GenerationSubmission]] = []
        self.cancels: list[str] = []
        self.refuse: dict[str, str] = {}
        self._polls: dict[str, int] = {}
        self._cancelled: set[str] = set()
        self._prompt_of: dict[str, str] = {}
        self.started = False
        self.closed = False

    async def start(self) -> None:
        self.started = True

    async def aclose(self) -> None:
        self.closed = True

    async def submit(
        self, *, actor_id: str, idempotency_key: str, submission: GenerationSubmission
    ) -> tuple[GenerationJob, bool]:
        self.submissions.append((actor_id, idempotency_key, submission))
        if submission.prompt in self.refuse:
            raise GenerationPipelineError(self.refuse[submission.prompt], 409)
        job_id = f"job-{len(self.submissions)}"
        self._prompt_of[job_id] = submission.prompt
        self._polls[job_id] = 0
        return self._view(job_id, 0), True

    async def get(self, actor_id: str, job_id: str) -> GenerationJob:
        assert actor_id == drv.ACTOR_ID
        self._polls[job_id] += 1
        return self._view(job_id, self._polls[job_id])

    async def cancel(self, actor_id: str, job_id: str) -> GenerationJob:
        assert actor_id == drv.ACTOR_ID
        self.cancels.append(job_id)
        self._cancelled.add(job_id)
        return self._view(job_id, self._polls[job_id])

    async def candidate_bytes(self, actor_id: str, job_id: str, index: int) -> tuple[bytes, str]:
        script = self.scripts[self._prompt_of[job_id]]
        return _PNG + bytes([index]), script.media_type

    def _view(self, job_id: str, poll: int) -> GenerationJob:
        script = self.scripts[self._prompt_of[job_id]]
        if job_id in self._cancelled and script.cancel_settles:
            return _job(job_id, _State.CANCELLED, script.record, "cancelled")
        state = script.states[min(poll, len(script.states) - 1)]
        return _job(job_id, state, script.record, script.reason)


class FakeClock:
    """Virtual time: ``sleep`` advances it, so deadline tests need no real waiting."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeCounter:
    """Test double for ``CallCounter``."""

    def __init__(self, *, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def snapshot(self) -> Mapping[str, int]:
        if self.fail:
            raise OSError("ledger unreadable")
        self.calls += 1
        return {"calls": self.calls}

    def job(self, job_id: str) -> Mapping[str, int]:
        if self.fail:
            raise OSError("ledger unreadable")
        return {"escalations": 0}


def _run(
    tmp_path: Path,
    plan_document: dict[str, Any],
    service: FakeService,
    *,
    claude: FakeCounter | None = None,
    run_id: str = "run-1",
    clock: FakeClock | None = None,
) -> tuple[int, dict[str, Any], FakeClock]:
    clock = clock or FakeClock()
    paths = ProjectPaths(tmp_path)
    code, summary = asyncio.run(
        drv.run_plan(
            drv.parse_plan(plan_document),
            paths=paths,
            service=service,
            claude=claude,
            run_id=run_id,
            environment={"python": "test"},
            plan_sha256="c" * 64,
            clock=clock,
            sleep=clock.sleep,
            now=lambda: _MOMENT,
        )
    )
    return code, summary, clock


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _completed_service(*prompts: str) -> FakeService:
    return FakeService(
        {prompt: FakeScript([_State.GENERATING, _State.COMPLETED]) for prompt in prompts}
    )


def test_example_plans_parse_and_cite_registered_cases() -> None:
    plan = drv.parse_plan(_read(_PLAN_EXAMPLE))
    assert [case.case_id for case in plan.cases] == [
        "e2e-001",
        "e2e-006",
        "e2e-022",
        "e2e-027",
        "e2e-033",
    ]
    assert plan.output_root.startswith("runs/")
    assert plan.gemini_success_budget == 5
    assert not any(case.allow_cloud for case in plan.cases)
    smoke = drv.parse_plan(_read(_GEMINI_PLAN_EXAMPLE))
    assert [(c.generator_id, c.allow_cloud, c.n) for c in smoke.cases] == [("gemini", True, 1)]
    reference = drv.parse_plan(_read(_REFERENCE_PLAN_EXAMPLE))
    assert [case.case_id for case in reference.cases] == ["e2e-041", "e2e-042", "e2e-044"]
    assert reference.output_root != plan.output_root
    assert not any(case.allow_cloud for case in reference.cases)


def test_plan_non_default_values_reach_the_plan() -> None:
    document = _plan_dict(
        output_root="runs/other",
        job_deadline_seconds=7.5,
        run_deadline_seconds=99,
        cancel_grace_seconds=3,
        poll_interval_seconds=0.5,
        inter_job_cooldown_seconds=0,
        gemini_success_budget=3,
        cases=[_case_dict("e2e-z", "p", n=4, seed=7, generator_id="g", allow_cloud=True)],
    )
    plan = drv.parse_plan(document)
    assert (plan.output_root, plan.job_deadline_seconds, plan.run_deadline_seconds) == (
        "runs/other",
        7.5,
        99.0,
    )
    assert (plan.cancel_grace_seconds, plan.poll_interval_seconds) == (3.0, 0.5)
    assert plan.inter_job_cooldown_seconds == 0.0
    assert plan.gemini_success_budget == 3
    case = plan.cases[0]
    assert (case.n, case.seed, case.generator_id, case.allow_cloud) == (4, 7, "g", True)


def test_plan_seed_covers_the_images_wire_range() -> None:
    wire_seed = 2**63 - 1
    document = _plan_dict(cases=[_case_dict("e2e-z", "p", seed=wire_seed)])
    assert drv.parse_plan(document).cases[0].seed == wire_seed
    for invalid in (-1, wire_seed + 1):
        document["cases"][0]["seed"] = invalid
        with pytest.raises(drv.E2EError, match="plan_seed_invalid"):
            drv.parse_plan(document)


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ({"schema": "other/1"}, "plan_schema_unsupported"),
        # /1 cases had no geometry keys: refused by name, never read as profile defaults.
        ({"schema": "r3-e2e-generation-plan/1"}, "plan_schema_unsupported"),
        ({"registered_set": ""}, "plan_registered_set_invalid"),
        ({"output_root": " "}, "plan_output_root_invalid"),
        ({"job_deadline_seconds": 0}, "plan_job_deadline_invalid"),
        ({"job_deadline_seconds": True}, "plan_job_deadline_invalid"),
        ({"job_deadline_seconds": float("inf")}, "plan_job_deadline_invalid"),
        ({"run_deadline_seconds": -1}, "plan_run_deadline_invalid"),
        ({"cancel_grace_seconds": 0}, "plan_cancel_grace_invalid"),
        ({"poll_interval_seconds": 0}, "plan_poll_interval_invalid"),
        ({"inter_job_cooldown_seconds": -1}, "plan_cooldown_invalid"),
        ({"gemini_success_budget": -1}, "plan_gemini_budget_invalid"),
        ({"gemini_success_budget": 2.0}, "plan_gemini_budget_invalid"),
        ({"gemini_success_budget": True}, "plan_gemini_budget_invalid"),
        ({"cases": []}, "plan_cases_invalid"),
        ({"cases": "x"}, "plan_cases_invalid"),
        ({"cases": [_case_dict("e2e-a", "p"), _case_dict("e2e-a", "q")]}, "plan_case_id_duplicate"),
        ({"cases": [_case_dict("Bad Id", "p")]}, "plan_case_id_invalid"),
        ({"cases": [_case_dict("e2e-a", "  ")]}, "plan_prompt_invalid"),
        ({"cases": [_case_dict("e2e-a", "p", n=0)]}, "plan_n_invalid"),
        ({"cases": [_case_dict("e2e-a", "p", n=True)]}, "plan_n_invalid"),
        ({"cases": [_case_dict("e2e-a", "p", seed=-1)]}, "plan_seed_invalid"),
        ({"cases": [_case_dict("e2e-a", "p", generator_id="")]}, "plan_generator_id_invalid"),
        ({"cases": [_case_dict("e2e-a", "p", allow_cloud="yes")]}, "plan_allow_cloud_invalid"),
        (
            {"cases": [_case_dict("e2e-a", "p", allow_cloud=True, n=None)]},
            "plan_cloud_case_needs_n",
        ),
        *(
            ({"cases": [_case_dict("e2e-a", "p", aspect_ratio=value)]}, "plan_aspect_ratio_invalid")
            for value in ("", "16x9", "0:1", " 1:1", "1:1\n", WIDE_1_1, "12345:1", 1.5, ["1:1"])
        ),
        *(
            ({"cases": [_case_dict("e2e-a", "p", size=value)]}, "plan_size_invalid")
            for value in ("", "1024:1024", "0x512", "1024X1024", "10000x1", 1024, True)
        ),
        (
            {"cases": [_case_dict("e2e-a", "p", aspect_ratio="1:1", size="1024x1024")]},
            "plan_geometry_conflict",
        ),
    ],
)
def test_plan_validation_refuses(mutation: dict[str, Any], code: str) -> None:
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(_plan_dict(**mutation))
    assert caught.value.code == code


@pytest.mark.parametrize("key", sorted(drv._PLAN_KEYS))
def test_plan_requires_every_key(key: str) -> None:
    document = _plan_dict()
    del document[key]
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(document)
    assert caught.value.code == "plan_keys_invalid"
    document = _plan_dict()
    document["extra"] = 1
    with pytest.raises(drv.E2EError):
        drv.parse_plan(document)


def test_case_requires_exact_keys() -> None:
    case = _case_dict("e2e-a", "p")
    del case["seed"]
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(_plan_dict(cases=[case]))
    assert caught.value.code == "plan_case_keys_invalid"


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=8,
)


@settings(max_examples=60, deadline=None)
@given(value=_JSON, key=st.sampled_from(sorted(drv._PLAN_KEYS)))
def test_property_plan_parser_fails_closed(value: Any, key: str) -> None:
    document = _plan_dict()
    document[key] = value
    try:
        drv.parse_plan(document)
    except drv.E2EError:
        return
    # Accepted only when the replacement is itself valid for that key.
    assert key in {"registered_set", "output_root"} or value == document[key]


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"\xef\xbb\xbf{}", "plan_has_bom"),
        (b"\xff\xfe", "plan_not_utf8"),
        (b"{not json", "plan_not_json"),
        (b'{"a": NaN}', "plan_not_json"),
        (b'{"a": 1, "a": 2}', "plan_duplicate_key"),
        pytest.param(b"x" * (drv.MAX_PLAN_BYTES + 1), "plan_too_large", id="too-large"),
    ],
)
def test_read_plan_refuses_bad_files(tmp_path: Path, content: bytes, code: str) -> None:
    (tmp_path / "configs").mkdir()
    target = tmp_path / "configs" / "plan.json"
    target.write_bytes(content)
    with pytest.raises(drv.E2EError) as caught:
        drv.read_plan(ProjectPaths(tmp_path), Path("configs/plan.json"))
    assert caught.value.code == code


def test_read_plan_path_containment_and_hash(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "plan.json").write_text(json.dumps(_plan_dict()), encoding="utf-8")
    with pytest.raises(drv.E2EError) as caught:
        drv.read_plan(paths, Path("other/plan.json"))
    assert caught.value.code == "plan_path_refused"
    with pytest.raises(drv.E2EError) as caught:
        drv.read_plan(paths, Path("configs/missing.json"))
    assert caught.value.code == "plan_path_refused"
    data = json.dumps(_plan_dict()).encode("utf-8")
    (tmp_path / "configs" / "plan.json").write_bytes(data)
    plan, digest = drv.read_plan(paths, Path("configs/plan.json"))
    assert len(plan.cases) == 2
    assert digest == __import__("hashlib").sha256(data).hexdigest()


_EVALUATION = _REPOSITORY / "configs" / "evaluation"
_PROPOSALS = (
    "r3-e2e-generation-plan.proposal-unfrozen.json",
    "r3-e2e-edit-plan.proposal-unfrozen.json",
    "r3-e2e-generate-edit-plan.proposal-unfrozen.json",
)
_CATEGORIES = {"obj", "attr", "cnt", "idn", "rel", "evt", "glb", "neg", "vn"}


@pytest.mark.parametrize("name", _PROPOSALS)
def test_a_proposal_unfrozen_job_set_is_refused_by_name_and_by_content(
    tmp_path: Path, name: str
) -> None:
    """Decisions 459, 460, 483: an unapproved set can never be read as a registered plan."""

    with pytest.raises(drv.E2EError) as by_name:
        drv.read_plan(ProjectPaths(_REPOSITORY), Path("configs/evaluation") / name)
    assert by_name.value.code == "plan_unfrozen_proposal"
    document = _read(_EVALUATION / name)
    with pytest.raises(drv.E2EError) as by_content:
        drv.parse_plan(document)
    assert by_content.value.code == "plan_unfrozen_proposal"
    # The same bytes under an innocent file name are still refused (the content marker alone).
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "plan.json").write_bytes((_EVALUATION / name).read_bytes())
    with pytest.raises(drv.E2EError) as renamed:
        drv.read_plan(ProjectPaths(tmp_path), Path("configs/plan.json"))
    assert renamed.value.code == "plan_unfrozen_proposal"


def test_the_unfrozen_marker_in_a_file_name_alone_refuses_without_case_and_a_plain_name_reads(
    tmp_path: Path,
) -> None:
    # Marker-free content: only the file name can refuse, so the name check is not masked.
    (tmp_path / "configs").mkdir()
    for name in ("plan.PROPOSAL-Unfrozen.json", "plan.proposal-unfrozen.json"):
        (tmp_path / "configs" / name).write_bytes(_PLAN_EXAMPLE.read_bytes())
        with pytest.raises(drv.E2EError) as caught:
            drv.read_plan(ProjectPaths(tmp_path), Path("configs") / name)
        assert caught.value.code == "plan_unfrozen_proposal"
    (tmp_path / "configs" / "plan.json").write_bytes(_PLAN_EXAMPLE.read_bytes())
    plan, digest = drv.read_plan(ProjectPaths(tmp_path), Path("configs/plan.json"))
    assert plan.cases and len(digest) == 64


@pytest.mark.parametrize("registered_set", ["Proposal-Unfrozen x", "  PROPOSAL-UNFROZEN"])
def test_the_unfrozen_marker_is_matched_without_case_or_leading_blanks(
    registered_set: str,
) -> None:
    with pytest.raises(drv.E2EError) as caught:
        drv.parse_plan(_plan_dict(registered_set=registered_set))
    assert caught.value.code == "plan_unfrozen_proposal"
    assert drv.parse_plan(_plan_dict(registered_set="a set that names a proposal later"))


def test_the_registered_marker_free_plans_still_parse() -> None:
    """Non-default value: no marker, no refusal (the example plans parse above)."""

    assert len(drv.parse_plan(_plan_dict()).cases) == 2


def test_the_proposed_job_sets_have_thirty_jobs_spread_over_every_category() -> None:
    """Decision 460: at least 30 jobs per flow; the drafts stay proposals, never registered."""

    documents = {name: _read(_EVALUATION / name) for name in _PROPOSALS}
    for name, document in documents.items():
        assert document["registered_set"].startswith("PROPOSAL-UNFROZEN"), name
        cases = document["cases"]
        assert len(cases) >= 30, name
        assert len({case["case_id"] for case in cases}) == len(cases), name
        categories = {case["case_id"].split("-")[1] for case in cases}
        assert categories == _CATEGORIES, name
        assert all(case["prompt"].strip() for case in cases), name
        # Without the marker the body is a valid plan (edit sources are not chosen yet, so only
        # the parser is exercised, not the source check of read_plan).
        unmarked = {**document, "registered_set": "approved copy of the draft"}
        assert len(drv.parse_plan(unmarked).cases) == len(cases), name
    assert not any(case["allow_cloud"] for case in documents[_PROPOSALS[0]]["cases"])
    assert documents[_PROPOSALS[0]]["gemini_success_budget"] == 0
    assert {case["source_sha256"] for case in documents[_PROPOSALS[1]]["cases"]} == {"0" * 64}
    followups = _read(_EVALUATION / "r3-e2e-generate-edit-followups.proposal-unfrozen.json")
    assert [row["case_id"] for row in followups["followups"]] == [
        case["case_id"] for case in documents[_PROPOSALS[2]]["cases"]
    ]


def test_happy_path_writes_the_evidence_folder(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    counter = FakeCounter()
    code, summary, _clock = _run(tmp_path, _plan_dict(), service, claude=counter)

    assert code == 0
    assert summary["cases_completed"] == 2
    assert summary["run_directory"] == "runs/e2e-test/run-1"
    run_dir = tmp_path / "runs" / "e2e-test" / "run-1"
    assert {path.name for path in run_dir.iterdir()} == {
        "environment.json",
        "plan.json",
        "run-summary.json",
        "e2e-a",
        "e2e-b",
    }
    assert _read(run_dir / "environment.json")["python"] == "test"
    assert _read(run_dir / "plan.json")["plan_sha256"] == "c" * 64
    case_dir = run_dir / "e2e-a"
    assert {path.name for path in case_dir.iterdir()} == {
        "job.json",
        "terminal.json",
        "timing.json",
        "calls.json",
        "candidates",
        "deliverable.png",
    }
    assert (case_dir / "candidates" / "candidate-0.png").read_bytes() == _PNG + b"\x00"
    # The selected candidate (index 1) is the deliverable.
    assert (case_dir / "deliverable.png").read_bytes() == _PNG + b"\x01"
    terminal = _read(case_dir / "terminal.json")
    assert terminal["status"] == "completed"
    assert terminal["pipeline_passed"] is True
    assert terminal["caps"] == ["no_quality_claim"]
    assert terminal["deliverable_file"] == "deliverable.png"
    assert (
        terminal["deliverable_sha256"]
        == hashlib.sha256((case_dir / "deliverable.png").read_bytes()).hexdigest()
    )
    timing = _read(case_dir / "timing.json")
    assert timing["vlm_load_seconds"] == 12.5
    assert timing["gpu_lease_wait_seconds"] == 0.5
    assert timing["rewrite_call_seconds"] == 3.0
    assert timing["enhancement_timing_present"] is True
    assert _read(case_dir / "job.json")["record"]["generator_route"] == "self_hosted"
    calls = _read(case_dir / "calls.json")
    assert calls["claude"] == {"status": "ok", "counts": {"escalations": 0}}
    assert calls["gemini"]["successful_calls"] == 0
    stored = _read(run_dir / "run-summary.json")
    assert stored["claude"]["before"]["counts"] == {"calls": 1}
    assert stored["claude"]["after"]["counts"] == {"calls": 2}
    # Decision 296e: the run summary reconciles the planner attribution with the job rows; the
    # scripted jobs carry no planner evidence, so both count as unattributed.
    attribution = stored["planner_attribution"]
    assert attribution["jobs_total"] == attribution["unattributed"] == 2
    assert attribution["untrusted_total"] == 0
    assert _read(case_dir / "job.json")["record"].get("planner_attribution") is None
    # The driver never accepts quality: the user judges the registered criteria.
    assert stored["quality"] == {"judged": False, "judge": "user", "criteria": "test set"}
    assert "accepted" not in json.dumps(stored).lower().replace("completed_unverified", "")
    assert [item[1] for item in service.submissions] == ["run-1-e2e-a", "run-1-e2e-b"]
    assert service.submissions[0][2] == GenerationSubmission(
        prompt="prompt a", n=2, allow_cloud=False
    )


def test_submission_carries_the_case_settings(tmp_path: Path) -> None:
    plan = _plan_dict(
        cases=[_case_dict("e2e-a", "prompt a", n=3, seed=42, generator_id="g", allow_cloud=True)]
    )
    service = _completed_service("prompt a")
    _run(tmp_path, plan, service)
    submission = service.submissions[0][2]
    assert (submission.n, submission.seed, submission.generator_id, submission.allow_cloud) == (
        3,
        42,
        "g",
        True,
    )
    assert (submission.aspect_ratio, submission.size) == (None, None)


@pytest.mark.parametrize(
    ("geometry", "expected"),
    [({"aspect_ratio": "16:9"}, ("16:9", None)), ({"size": "768x1024"}, (None, "768x1024"))],
)
def test_a_case_geometry_reaches_the_submission_and_the_plan_record(
    tmp_path: Path, geometry: dict[str, str], expected: tuple[str | None, str | None]
) -> None:
    # The driver checks the grammar only; the generator's table and bounds decide at submit.
    plan = _plan_dict(cases=[_case_dict("e2e-a", "prompt a", **geometry)])
    service = _completed_service("prompt a")
    code, _summary, _clock = _run(tmp_path, plan, service)
    assert code == 0
    submission = service.submissions[0][2]
    assert (submission.aspect_ratio, submission.size) == expected
    run_dir = tmp_path / "runs" / "e2e-test" / "run-1"
    case = _read(run_dir / "plan.json")["plan"]["cases"][0]
    assert (case["aspect_ratio"], case["size"]) == expected


def test_missing_enhancement_timing_is_recorded_as_absent(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], {"result": {"passed": None}}),
            "prompt b": FakeScript([_State.COMPLETED], {"result": {"passed": None}}),
        }
    )
    _run(tmp_path, _plan_dict(), service)
    timing = _read(tmp_path / "runs/e2e-test/run-1/e2e-a/timing.json")
    assert timing["enhancement_timing_present"] is False
    assert timing["vlm_load_seconds"] is None
    assert not (tmp_path / "runs/e2e-test/run-1/e2e-a/deliverable.png").exists()


def test_failed_job_is_recorded_not_retried(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.FAILED], {"caps": ["x"]}, reason="generator_failed"),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert code == 1
    assert [row["status"] for row in summary["cases"]] == ["failed", "completed"]
    assert summary["cases"][0]["reason_code"] == "generator_failed"
    # One submission per case: a failed job is never resubmitted.
    assert len(service.submissions) == 2


def test_completed_unverified_is_not_counted_as_completed(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    service.scripts["prompt a"] = FakeScript([_State.COMPLETED_UNVERIFIED])
    code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert code == 1
    assert summary["cases"][0]["status"] == "completed_unverified"
    assert summary["cases_completed"] == 1


def test_submit_refusal_is_recorded_and_the_run_continues(tmp_path: Path) -> None:
    service = _completed_service("prompt b")
    service.scripts["prompt a"] = FakeScript([_State.COMPLETED])
    service.refuse["prompt a"] = "queue_full"
    code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert code == 1
    first = summary["cases"][0]
    assert (first["status"], first["reason_code"]) == ("submit_refused", "queue_full")
    assert _read(tmp_path / "runs/e2e-test/run-1/e2e-a/terminal.json")["status"] == "submit_refused"
    assert summary["cases"][1]["status"] == "completed"


def test_job_deadline_cancels_once_and_records_it(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.GENERATING]),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    code, summary, clock = _run(tmp_path, _plan_dict(job_deadline_seconds=20), service)
    assert code == 1
    assert service.cancels == ["job-1"]
    assert summary["cases"][0]["status"] == "deadline_cancelled_job"
    assert summary["cases"][0]["state"] == "cancelled"
    assert summary["abort_code"] is None
    assert summary["cases"][1]["status"] == "completed"
    assert clock.now >= 20


def test_job_that_ignores_cancel_aborts_the_run(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.GENERATING], cancel_settles=False),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    code, summary, _clock = _run(tmp_path, _plan_dict(job_deadline_seconds=20), service)
    assert code == 1
    assert summary["abort_code"] == "job_not_terminal_after_cancel"
    assert [row["status"] for row in summary["cases"]] == [
        "deadline_not_terminal_job",
        "skipped_after_abort",
    ]
    # The skipped case never reached the service but still has its evidence folder.
    assert len(service.submissions) == 1
    skipped = _read(tmp_path / "runs/e2e-test/run-1/e2e-b/terminal.json")
    assert skipped["status"] == "skipped_after_abort"


class _BlockingCancelService(FakeService):
    """``cancel`` awaits a blocking runner and returns only after ``release`` seconds."""

    def __init__(self, scripts: dict[str, FakeScript], release: float) -> None:
        super().__init__(scripts)
        self.release = release
        self.cancel_finished = False

    async def cancel(self, actor_id: str, job_id: str) -> GenerationJob:
        self.cancels.append(job_id)
        await asyncio.sleep(self.release)
        self.cancel_finished = True
        self._cancelled.add(job_id)
        return self._view(job_id, self._polls[job_id])


def test_blocking_cancel_is_bounded_by_the_cancel_grace_period(tmp_path: Path) -> None:
    service = _BlockingCancelService(
        {
            "prompt a": FakeScript([_State.GENERATING]),
            "prompt b": FakeScript([_State.COMPLETED]),
        },
        release=30.0,
    )
    plan = _plan_dict(job_deadline_seconds=20, cancel_grace_seconds=0.05)
    started = time.monotonic()
    code, summary, _clock = _run(tmp_path, plan, service)
    assert time.monotonic() - started < 10.0
    assert code == 1
    assert service.cancels == ["job-1"]
    assert not service.cancel_finished
    assert summary["abort_code"] == "job_not_terminal_after_cancel"
    assert [row["status"] for row in summary["cases"]] == [
        "deadline_not_terminal_job",
        "skipped_after_abort",
    ]
    assert len(service.submissions) == 1


def test_cancel_that_returns_inside_the_grace_period_still_settles(tmp_path: Path) -> None:
    service = _BlockingCancelService({"prompt a": FakeScript([_State.GENERATING])}, release=0.01)
    plan = _plan_dict(
        job_deadline_seconds=20,
        cancel_grace_seconds=5,
        cases=[_case_dict("e2e-a", "prompt a")],
    )
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    assert service.cancel_finished
    assert summary["cases"][0]["status"] == "deadline_cancelled_job"
    assert summary["abort_code"] is None


def test_cancel_refusal_other_than_already_terminal_is_unexpected(tmp_path: Path) -> None:
    class Refusing(FakeService):
        async def cancel(self, actor_id: str, job_id: str) -> GenerationJob:
            raise GenerationPipelineError("job_store_unavailable", 503)

    service = Refusing({"prompt a": FakeScript([_State.GENERATING])})
    plan = _plan_dict(job_deadline_seconds=20, cases=[_case_dict("e2e-a", "prompt a")])
    with pytest.raises(GenerationPipelineError):
        _run(tmp_path, plan, service)
    summary = _read(tmp_path / "runs/e2e-test/run-1/run-summary.json")
    assert summary["incomplete"] == {"error_class": "GenerationPipelineError"}
    assert summary["abort_code"] == "unexpected_error"


def test_unexpected_error_keeps_a_partial_summary_with_the_paid_totals(tmp_path: Path) -> None:
    class FailsOnSecond(FakeService):
        async def submit(
            self, *, actor_id: str, idempotency_key: str, submission: GenerationSubmission
        ) -> tuple[GenerationJob, bool]:
            if submission.prompt == "prompt b":
                raise RuntimeError("store exploded")
            return await super().submit(
                actor_id=actor_id, idempotency_key=idempotency_key, submission=submission
            )

    service = FailsOnSecond(
        {"prompt a": FakeScript([_State.COMPLETED], _cloud_record(["r1", "r2"]))}
    )
    plan = _plan_dict(cases=[_case_dict("e2e-a", "prompt a"), _case_dict("e2e-b", "prompt b")])
    with pytest.raises(RuntimeError, match="store exploded"):
        _run(tmp_path, plan, service)
    summary = _read(tmp_path / "runs/e2e-test/run-1/run-summary.json")
    assert summary["incomplete"] == {"error_class": "RuntimeError"}
    assert summary["cases_total"] == 1
    assert summary["cases_completed"] == 1
    assert summary["gemini"]["successful_calls"] == 2
    assert summary["claude"]["after"] == {"status": "not_read_after_error"}


def test_run_deadline_bounds_the_job_and_skips_the_rest(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.GENERATING]),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    plan = _plan_dict(job_deadline_seconds=100, run_deadline_seconds=30)
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    assert summary["cases"][0]["status"] == "deadline_cancelled_run"
    assert summary["cases"][1]["status"] == "skipped_run_deadline"
    assert len(service.submissions) == 1


def test_cooldown_sleeps_only_between_cases_that_run(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    plan = _plan_dict(inter_job_cooldown_seconds=60, poll_interval_seconds=5)
    code, _summary, clock = _run(tmp_path, plan, service)
    assert code == 0
    assert clock.sleeps.count(60) == 1
    assert clock.sleeps.index(60) > 0


def test_cooldown_that_exhausts_the_run_deadline_skips_the_case(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    plan = _plan_dict(inter_job_cooldown_seconds=100, run_deadline_seconds=50)
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    assert summary["cases"][1]["status"] == "skipped_run_deadline"
    assert len(service.submissions) == 1


def _cloud_record(ids: list[str], dispatched: int | None = None) -> dict[str, Any]:
    record = _completed_record()
    record["cloud_generation"] = [
        {
            "provider_response_ids": ids,
            "dispatched_calls": len(ids) if dispatched is None else dispatched,
        }
    ]
    return record


def test_gemini_successes_counts_response_ids_only() -> None:
    assert drv.gemini_successes({}) == (0, 0)
    assert drv.gemini_successes(_cloud_record(["r1", "r2"], dispatched=3)) == (2, 1)
    for bad in ("x", [1], [{"provider_response_ids": "r", "dispatched_calls": 1}]):
        with pytest.raises(drv.E2EError) as caught:
            drv.gemini_successes({"cloud_generation": bad})
        assert caught.value.code == "cloud_call_record_unreadable"
    with pytest.raises(drv.E2EError):
        drv.gemini_successes(_cloud_record(["r1", "r2"], dispatched=1))
    # A record the route replaced by its size marker shows no calls: that is not "zero calls".
    with pytest.raises(drv.E2EError) as omitted:
        drv.gemini_successes({"record_omitted": "response_limit"})
    assert omitted.value.code == "cloud_call_record_unreadable"


def test_gemini_budget_counts_successes_and_skips_cases_that_could_overspend(
    tmp_path: Path,
) -> None:
    cloud = {"generator_id": "gemini", "allow_cloud": True}
    plan = _plan_dict(
        gemini_success_budget=3,
        cases=[
            _case_dict("e2e-a", "prompt a", n=2, **cloud),
            _case_dict("e2e-b", "prompt b", n=2, **cloud),
            _case_dict("e2e-c", "prompt c", n=1, **cloud),
        ],
    )
    service = FakeService(
        {
            # Two images requested, one failed: only the successful call counts.
            "prompt a": FakeScript([_State.COMPLETED], _cloud_record(["r1"], dispatched=2)),
            "prompt b": FakeScript([_State.COMPLETED], _cloud_record(["r2", "r3"])),
            "prompt c": FakeScript([_State.COMPLETED], _cloud_record(["r4"])),
        }
    )
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    statuses = [row["status"] for row in summary["cases"]]
    # After one success the remaining budget is 2, which covers prompt b; prompt c then has 0 left.
    assert statuses == ["completed", "completed", "skipped_gemini_budget"]
    assert [item[2].prompt for item in service.submissions] == ["prompt a", "prompt b"]
    assert summary["gemini"] == {
        "success_budget": 3,
        "successful_calls": 3,
        "remaining": 0,
        "unfinished_or_failed_calls_not_counted": 1,
    }
    calls = _read(tmp_path / "runs/e2e-test/run-1/e2e-a/calls.json")
    assert calls["gemini"]["unfinished_or_failed_calls"] == 1
    assert calls["gemini"]["call_record"] == "readable"


def test_gemini_overspend_aborts_the_run(tmp_path: Path) -> None:
    cloud = {"generator_id": "gemini", "allow_cloud": True}
    plan = _plan_dict(
        gemini_success_budget=1,
        cases=[
            _case_dict("e2e-a", "prompt a", n=1, **cloud),
            _case_dict("e2e-b", "prompt b"),
        ],
    )
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], _cloud_record(["r1", "r2"])),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    assert summary["abort_code"] == "gemini_budget_exceeded"
    assert summary["cases"][1]["status"] == "skipped_after_abort"


def test_unreadable_cloud_record_keeps_evidence_and_stops_the_run(tmp_path: Path) -> None:
    record = _completed_record()
    record["cloud_generation"] = "broken"
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], record),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert code == 1
    assert summary["abort_code"] == "cloud_call_record_unreadable"
    calls = _read(tmp_path / "runs/e2e-test/run-1/e2e-a/calls.json")
    assert calls["gemini"]["call_record"] == "cloud_call_record_unreadable"
    # An unreadable record leaves the counts unmeasured (None), never a made-up zero.
    assert calls["gemini"]["successful_calls"] is None
    assert calls["gemini"]["unfinished_or_failed_calls"] is None
    first = summary["cases"][0]
    assert first["gemini_call_record"] == "cloud_call_record_unreadable"
    assert first["gemini_successful_calls"] is None
    assert summary["cases"][1]["status"] == "skipped_after_abort"


def test_zero_budget_skips_every_cloud_case_without_a_submission(tmp_path: Path) -> None:
    plan = _plan_dict(
        gemini_success_budget=0,
        cases=[_case_dict("e2e-a", "prompt a", n=1, generator_id="gemini", allow_cloud=True)],
    )
    service = _completed_service("prompt a")
    code, summary, _clock = _run(tmp_path, plan, service)
    assert code == 1
    assert summary["cases"][0]["status"] == "skipped_gemini_budget"
    assert service.submissions == []


def test_unreadable_claude_ledger_is_evidence_not_a_crash(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    code, summary, _clock = _run(tmp_path, _plan_dict(), service, claude=FakeCounter(fail=True))
    assert code == 0
    assert summary["claude"]["before"] == {"status": "unreadable", "error_type": "OSError"}
    calls = _read(tmp_path / "runs/e2e-test/run-1/e2e-a/calls.json")
    assert calls["claude"]["status"] == "unreadable"


def test_claude_not_configured_is_stated(tmp_path: Path) -> None:
    service = _completed_service("prompt a", "prompt b")
    _code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert summary["claude"]["before"] == {"status": "not_configured"}


def test_unsupported_candidate_media_type_is_recorded(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], media_type="image/gif"),
            "prompt b": FakeScript([_State.COMPLETED]),
        }
    )
    _code, summary, _clock = _run(tmp_path, _plan_dict(), service)
    assert summary["cases"][0]["error"] == "candidate_media_unsupported"
    assert summary["cases"][0]["candidate_files"] == []


@pytest.mark.parametrize(
    ("run_id", "output_root", "code"),
    [
        ("bad id", "runs/e2e-test", "run_id_invalid"),
        ("run-1", "outputs/e2e-test", "output_root_refused"),
        ("run-1", "../escape", "output_root_refused"),
    ],
)
def test_run_setup_refusals(tmp_path: Path, run_id: str, output_root: str, code: str) -> None:
    service = _completed_service("prompt a", "prompt b")
    with pytest.raises(drv.E2EError) as caught:
        _run(tmp_path, _plan_dict(output_root=output_root), service, run_id=run_id)
    assert caught.value.code == code
    assert service.submissions == []


def _key_plan(case_id: str) -> dict[str, Any]:
    return _plan_dict(cases=[_case_dict(case_id, "prompt a")])


def test_idempotency_key_of_128_characters_is_accepted(tmp_path: Path) -> None:
    run_id = "r" * 64
    case_id = "c" * 63
    service = _completed_service("prompt a")
    code, _summary, _clock = _run(tmp_path, _key_plan(case_id), service, run_id=run_id)
    assert code == 0
    key = service.submissions[0][1]
    assert key == f"{run_id}-{case_id}"
    assert len(key) == 128


def test_idempotency_key_of_129_characters_is_refused_before_any_work(tmp_path: Path) -> None:
    service = _completed_service("prompt a")
    with pytest.raises(drv.E2EError) as caught:
        _run(tmp_path, _key_plan("c" * 64), service, run_id="r" * 64)
    assert caught.value.code == "idempotency_key_too_long"
    assert service.submissions == []
    assert not (tmp_path / "runs").exists()


def test_the_longest_case_id_decides_the_key_length(tmp_path: Path) -> None:
    plan = _plan_dict(
        cases=[_case_dict("e2e-a", "prompt a"), _case_dict("c" * 64, "prompt b")],
    )
    with pytest.raises(drv.E2EError) as caught:
        _run(tmp_path, plan, _completed_service("prompt a", "prompt b"), run_id="r" * 64)
    assert caught.value.code == "idempotency_key_too_long"


def test_existing_run_directory_is_refused_and_untouched(tmp_path: Path) -> None:
    existing = tmp_path / "runs" / "e2e-test" / "run-1"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("evidence", encoding="utf-8")
    service = _completed_service("prompt a", "prompt b")
    with pytest.raises(drv.E2EError) as caught:
        _run(tmp_path, _plan_dict(), service)
    assert caught.value.code == "run_directory_exists"
    assert [path.name for path in existing.iterdir()] == ["keep.txt"]


# --- production wiring (labelled doubles for the runtime) --------------------------------


class _Runtime:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    service: Any,
    pipeline: Any = "enabled",
    claude: Any = None,
    generation_verification: Any = None,
) -> _Runtime:
    if pipeline == "enabled":
        pipeline = SimpleNamespace(
            enabled=True,
            acceptance=SimpleNamespace(selection="automatic"),
            # The VLM arm table reads the route-A selection (A3); none is configured here.
            retrieval=SimpleNamespace(concept_selection=None),
        )
    edit_verification = SimpleNamespace(provider_id="local_vlm", model_id=None)
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(tmp_path),
        settings=SimpleNamespace(
            generation_pipeline=pipeline,
            claude=claude,
            # The fields the run's VLM arm label reads (decision 412); no arm is configured.
            verification=edit_verification,
            generation_verification=generation_verification or edit_verification,
            count_verification=None,
            merged_vlm=None,
            vlm_diagnostic=None,
            placement_planning=None,
        ),
    )
    runtime = _Runtime()
    monkeypatch.setattr(drv, "load_runtime_settings", lambda _config, _root: resolved)
    monkeypatch.setattr(drv, "probe_gpu", lambda _timeout: None)
    monkeypatch.setattr(
        drv, "method_labels", lambda settings: dict(METHODS_DOUBLE, read=str(id(settings)))
    )
    monkeypatch.setattr(
        "image_correction.requirement_runtime.requirement_audit_runtime_from_settings",
        lambda _resolved: runtime,
    )
    monkeypatch.setattr(
        "image_correction.reviewed_authorizations.runtime_config_sha256", lambda _resolved: "d" * 64
    )

    def build(_resolved: Any, *, requirement_runtime: Any, config_sha256: str) -> Any:
        assert requirement_runtime is runtime
        assert config_sha256 == "d" * 64
        if isinstance(service, Exception):
            raise service
        return service

    monkeypatch.setattr(
        "image_correction.generation_pipeline_runtime.generation_service_from_runtime", build
    )
    (tmp_path / "configs").mkdir(exist_ok=True)
    (tmp_path / "configs" / "profile.yaml").write_text("x: 1\n", encoding="utf-8")
    (tmp_path / "configs" / "plan.json").write_text(json.dumps(_plan_dict()), encoding="utf-8")
    return runtime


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


def test_run_live_starts_runs_and_closes_everything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _completed_service("prompt a", "prompt b")
    generation = SimpleNamespace(provider_id="claude", model_id="claude-test")
    runtime = _wire(monkeypatch, tmp_path, service=service, generation_verification=generation)
    # `run_plan` binds `sleep=asyncio.sleep` at definition time, so patch its own default.
    monkeypatch.setattr(
        drv.run_plan,
        "__kwdefaults__",
        {**drv.run_plan.__kwdefaults__, "sleep": FakeClock().sleep},
    )
    code, summary = _run_live(tmp_path)
    assert code == 0
    assert summary["cases_completed"] == 2
    assert service.started
    assert service.closed
    assert runtime.closed
    environment = _read(tmp_path / "runs/e2e-test/live-1/environment.json")
    assert environment["runtime_config_sha256"] == "d" * 64
    assert environment["config"] == "configs/profile.yaml"
    assert environment["gpu"] is None
    assert environment["image_correction_origin"].endswith("image_correction/__init__.py")
    run_arm = _read(tmp_path / "runs/e2e-test/live-1/vlm-arm.json")
    verification = {"role": "verification", "provider": "claude", "model": "claude-test"}
    assert verification in run_arm["roles"]
    # Decision 305: the methods are read from this run's own resolved settings.
    resolved = drv.load_runtime_settings(Path("configs/profile.yaml"), tmp_path)
    assert environment["methods"] == dict(METHODS_DOUBLE, read=str(id(resolved.settings)))


def test_run_live_closes_the_service_when_the_run_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _completed_service("prompt a", "prompt b")
    runtime = _wire(monkeypatch, tmp_path, service=service)
    (tmp_path / "runs" / "e2e-test" / "live-1").mkdir(parents=True)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == "run_directory_exists"
    assert service.started
    assert service.closed
    assert runtime.closed
    assert service.submissions == []


def test_run_live_closes_the_service_on_an_interrupt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _completed_service("prompt a", "prompt b")
    runtime = _wire(monkeypatch, tmp_path, service=service)

    async def interrupted(*_args: Any, **_kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(drv, "run_plan", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _run_live(tmp_path)
    assert service.closed
    assert runtime.closed


@pytest.mark.parametrize(
    ("pipeline", "code"),
    [
        (None, "generation_pipeline_disabled"),
        (SimpleNamespace(enabled=False), "generation_pipeline_disabled"),
        (
            SimpleNamespace(enabled=True, acceptance=SimpleNamespace(selection="manual")),
            "manual_selection_needs_the_service",
        ),
    ],
)
def test_run_live_refuses_unusable_profiles_before_starting_anything(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pipeline: Any, code: str
) -> None:
    runtime = _wire(monkeypatch, tmp_path, service=_completed_service(), pipeline=pipeline)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == code
    assert not runtime.closed
    assert not (tmp_path / "runs").exists()


def test_run_live_maps_correction_not_wired_and_still_closes_the_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _wire(monkeypatch, tmp_path, service=StageFailureError("correction_not_wired"))
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == "correction_not_wired"
    assert runtime.closed


def test_run_live_refuses_a_disabled_service_object(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _wire(monkeypatch, tmp_path, service=None)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == "generation_pipeline_disabled"
    assert runtime.closed


def test_run_live_requires_the_project_venv(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    with pytest.raises(drv.E2EError) as caught:
        drv._require_project_environment(paths)
    assert caught.value.code == "project_venv_missing"
    (tmp_path / ".venv").mkdir()
    with pytest.raises(drv.E2EError) as caught:
        drv._require_project_environment(paths)
    assert caught.value.code == "not_running_in_project_venv"


def test_main_requires_confirm_live_and_reports_refusals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = [
        "--project-root",
        str(tmp_path),
        "--config",
        "configs/p.yaml",
        "--gpu-probe-timeout-seconds",
        "15",
        "--plan",
        "configs/x.json",
        "--preflight-profile",
        DOUBLE_PROFILE,
        "--verdict-gate",
        "configs/evaluation/r3-verdict-gate.example.yaml",
    ]
    monkeypatch.setattr(drv, "_preflight_refusal", lambda *_args: None)  # gate: its own tests
    assert drv.main(base) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "confirm_live_required",
    }

    async def refuse(**_kwargs: Any) -> Any:
        raise drv.E2EError("plan_path_refused")

    monkeypatch.setattr(drv, "run_live", refuse)
    assert drv.main([*base, "--confirm-live"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "plan_path_refused"

    async def misconfigured(**_kwargs: Any) -> Any:
        raise ConfigurationError("bad profile")

    monkeypatch.setattr(drv, "run_live", misconfigured)
    assert drv.main([*base, "--confirm-live"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "generation_e2e_setup"

    async def broken_store(**_kwargs: Any) -> Any:
        raise GenerationJobStoreError("database is locked: C:/private/path")

    monkeypatch.setattr(drv, "run_live", broken_store)
    assert drv.main([*base, "--confirm-live"]) == 3
    out = capsys.readouterr().out
    assert json.loads(out) == {"status": "error", "error_class": "GenerationJobStoreError"}
    assert "private" not in out
    assert len(out.strip().splitlines()) == 1


def test_main_returns_the_run_exit_code_and_a_default_run_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    async def fake_live(**kwargs: Any) -> tuple[int, dict[str, Any]]:
        seen.update(kwargs)
        return 1, {"cases_total": 1}

    monkeypatch.setattr(drv, "run_live", fake_live)
    monkeypatch.setattr(drv, "_preflight_refusal", lambda *_args: None)  # gate: its own tests
    argv = [
        "--project-root",
        str(tmp_path),
        "--config",
        "configs/p.yaml",
        "--gpu-probe-timeout-seconds",
        "15",
        "--plan",
        "configs/x.json",
        "--preflight-profile",
        DOUBLE_PROFILE,
        "--verdict-gate",
        "configs/evaluation/r3-verdict-gate.example.yaml",
        "--confirm-live",
    ]
    assert drv.main(argv) == 1
    assert json.loads(capsys.readouterr().out) == {"cases_total": 1}
    assert len(seen["run_id"]) == 15
    assert drv.main([*argv, "--run-id", "my-run"]) == 1
    assert seen["run_id"] == "my-run"


def test_probe_gpu_reads_nvidia_smi_without_a_gpu_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def completed(command: list[str], **kwargs: Any) -> Any:
        assert command[0] == "nvidia-smi"
        assert kwargs["timeout"] == 15.0
        return SimpleNamespace(returncode=0, stdout="GPU, 8188 MiB, 580.0\n\n")

    monkeypatch.setattr(subprocess, "run", completed)
    assert drv.probe_gpu(15.0) == ["GPU, 8188 MiB, 580.0"]
    monkeypatch.setattr(
        subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=9, stdout="x")
    )
    assert drv.probe_gpu(15.0) is None

    def missing(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    assert drv.probe_gpu(15.0) is None


def test_claude_ledger_counter_merges_ledger_and_escalation_counts() -> None:
    class Ledger:
        def counts(self) -> dict[str, int]:
            return {"calls": 3}

        def escalation_counts(self, job_id: str | None = None) -> dict[str, int]:
            return {"sent": 1 if job_id else 2}

    counter = drv.ClaudeLedgerCounter(Ledger())
    assert counter.snapshot() == {"calls": 3, "escalation_sent": 2}
    assert counter.job("job-1") == {"sent": 1}


def test_evidence_is_never_overwritten(tmp_path: Path) -> None:
    target = tmp_path / "file.json"
    drv._write_json(target, {"a": 1})
    with pytest.raises(FileExistsError):
        drv._write_json(target, {"a": 2})
    assert _read(target) == {"a": 1}


def test_plan_document_round_trips_the_parsed_plan() -> None:
    document = _plan_dict()
    plan = drv.parse_plan(document)
    assert drv._plan_document(plan) == copy.deepcopy(
        {
            **document,
            "job_deadline_seconds": 100.0,
            "run_deadline_seconds": 1000.0,
            "cancel_grace_seconds": 10.0,
            "poll_interval_seconds": 5.0,
            "inter_job_cooldown_seconds": 0.0,
        }
    )

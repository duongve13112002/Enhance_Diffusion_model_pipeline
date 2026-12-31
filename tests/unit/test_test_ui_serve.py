"""R-267: the entry script of the R3 test UI (plan documents, tracked services, labels export).

Nothing here starts a service or a model; the HTTP services are labelled doubles and the driver is
the real one, loaded the way the script loads it. One test starts a short-lived loopback uvicorn
server with an idle app (the recovery-after-bind order) and stops it before it returns.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.paths import ProjectPaths
from image_correction.test_ui.paid_gate import WindowUnreadableError
from image_correction.test_ui.settings import ProfileSettings, load_ui_settings
from tests.support.ui_catalog import per_flow

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "r3_e2e" / "test_ui_serve.py"
EXAMPLE = "configs/evaluation/r3-test-ui.example.yaml"


def _load() -> ModuleType:
    name = "test_ui_serve_under_test"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


serve = _load()


def profile(index: int = 0, **updates: Any) -> ProfileSettings:
    raw = yaml.safe_load((ROOT / EXAMPLE).read_text("utf-8"))["profiles"][index]
    return ProfileSettings.model_validate(per_flow(raw | updates))


def test_the_generation_plan_document_is_a_plan_the_driver_accepts() -> None:
    driver = serve.load_driver()
    document = serve.generation_plan_document(
        driver,
        profile(
            images=3,
            seed=5,
            success_budget=2,
            allow_cloud=True,
            paid={"provider": "gemini", "window_decision": None, "calls_per_run": 2},
        ),
        case_id="case-1",
        prompt="a red cup",
        output_root="runs/test-ui/runs",
        allow_cloud=True,
    )
    plan = driver.parse_plan(document)
    (case,) = plan.cases
    assert (case.case_id, case.prompt, case.n, case.seed, case.allow_cloud) == (
        "case-1",
        "a red cup",
        3,
        5,
        True,
    )
    assert plan.output_root == "runs/test-ui/runs" and plan.gemini_success_budget == 2
    assert plan.edit is None and plan.poll_interval_seconds == 5.0


def _claude_paid() -> dict[str, Any]:
    return {"provider": "claude", "window_decision": "946", "calls_per_run": 60}


def _runtime(*, gemini: bool, default_cloud: bool = True) -> Any:
    """The part of a loaded runtime profile the case derivation reads (a labelled double)."""

    return SimpleNamespace(
        enabled_gemini_generators=lambda: {"gemini": object()} if gemini else {},
        generation_pipeline=SimpleNamespace(
            admission=SimpleNamespace(default_allow_cloud=default_cloud)
        ),
    )


class _Refusing:
    """A generation service double: records the submission, then refuses it (no model, no call)."""

    def __init__(self) -> None:
        self.submissions: list[Any] = []

    async def submit(self, *, actor_id: str, idempotency_key: str, submission: Any) -> Any:
        from image_correction.generation_pipeline import GenerationPipelineError

        self.submissions.append(submission)
        raise GenerationPipelineError("double_refused", 409)


def _run_ui_case(tmp_path: Path, entry: ProfileSettings, settings: Any) -> tuple[str, Any]:
    driver = serve.load_driver()
    document = serve.generation_plan_document(
        driver,
        entry,
        case_id="case-1",
        prompt="a red cup",
        output_root="runs/test-ui/runs",
        allow_cloud=serve.generation_case_allow_cloud(entry, settings),
    )
    service = _Refusing()
    _code, summary = asyncio.run(
        driver.run_plan(
            driver.parse_plan(document),
            paths=ProjectPaths(tmp_path),
            service=service,
            claude=None,
            run_id="run-1",
            environment={"python": "test"},
            plan_sha256=serve.plan_sha256(document),
        )
    )
    return summary["cases"][0]["status"], service


def test_a_claude_only_paid_entry_is_not_skipped_for_the_gemini_budget(tmp_path: Path) -> None:
    entry = profile(allow_cloud=True, success_budget=0, paid=_claude_paid())
    status, service = _run_ui_case(tmp_path, entry, _runtime(gemini=False))
    # The request reached the service (which refused it here): the Gemini guard did not fire.
    assert status == "submit_refused"
    assert len(service.submissions) == 1
    # The cloud permission is the profile's own default, which is cloud: the effective request is
    # the same as before, so the Claude paid surfaces keep their permission.
    assert service.submissions[0].allow_cloud is None


def test_a_gemini_capable_profile_with_no_budget_is_still_skipped_before_a_submission(
    tmp_path: Path,
) -> None:
    entry = profile(
        allow_cloud=True,
        success_budget=0,
        paid={"provider": "gemini", "window_decision": None, "calls_per_run": 1},
    )
    status, service = _run_ui_case(tmp_path, entry, _runtime(gemini=True))
    assert status == "skipped_gemini_budget"
    assert service.submissions == []


def test_a_gemini_capable_profile_with_budget_sends_the_explicit_permission(
    tmp_path: Path,
) -> None:
    entry = profile(
        allow_cloud=True,
        success_budget=5,
        paid={"provider": "gemini", "window_decision": None, "calls_per_run": 5},
    )
    status, service = _run_ui_case(tmp_path, entry, _runtime(gemini=True))
    assert status == "submit_refused"
    assert [item.allow_cloud for item in service.submissions] == [True]


@pytest.mark.parametrize(
    ("entry_cloud", "gemini", "default_cloud", "expected"),
    [
        (False, False, True, False),
        (False, True, True, False),
        (False, True, False, False),
        (True, True, True, True),
        (True, True, False, True),
        (True, False, True, None),
    ],
)
def test_the_case_cloud_flag_follows_the_profile_not_the_claude_permission(
    entry_cloud: bool, gemini: bool, default_cloud: bool, expected: bool | None
) -> None:
    entry = profile(allow_cloud=entry_cloud, paid=_claude_paid())
    settings = _runtime(gemini=gemini, default_cloud=default_cloud)
    assert serve.generation_case_allow_cloud(entry, settings) is expected


def test_a_claude_entry_on_a_profile_whose_default_is_not_cloud_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = profile(allow_cloud=True, paid=_claude_paid())
    with pytest.raises(serve.UiBackendError) as refused:
        serve.generation_case_allow_cloud(entry, _runtime(gemini=False, default_cloud=False))
    assert refused.value.code == "generation_default_cloud_off"
    # The readiness report names the same reason before a run starts.
    backend = _root_backend()
    resolved = _fake_resolved(pipeline=True)[0]
    resolved.settings.enabled_gemini_generators = lambda: {}
    resolved.settings.generation_pipeline.admission = SimpleNamespace(default_allow_cloud=False)
    monkeypatch.setattr(backend, "_resolved", lambda *_args: (resolved, Path("fake.yaml")))
    ready = entry.model_copy(update={"flows": ("generation",)})
    assert backend.profile_status(ready).reason == "generation_default_cloud_off"


def test_the_edit_plan_document_is_a_plan_the_driver_accepts_and_states_every_permission() -> None:
    driver = serve.load_driver()
    document = serve.edit_plan_document(
        driver,
        profile(),
        case_id="case-1",
        prompt="add a cup",
        output_root="runs/test-ui/runs",
        source_path="runs/test-ui/uploads/ui-x/source.png",
        source_sha256="a" * 64,
    )
    plan = driver.parse_plan(document)
    assert plan.edit is not None and plan.edit.provider_profile_id == "flux2-klein-images-edit"
    assert plan.edit.policy.preservation_mode == "semantic"
    assert plan.cases[0].source_image == "runs/test-ui/uploads/ui-x/source.png"
    assert serve.plan_sha256(document) == serve.plan_sha256(json.loads(json.dumps(document)))


def test_a_profile_override_reaches_the_plan() -> None:
    driver = serve.load_driver()
    policy = dict(profile().edit_policy) | {"preservation_mode": "pixel_exact"}
    document = serve.edit_plan_document(
        driver,
        profile(
            edit_policy=policy,
            edit_provider_profile_id="sdxl-images-edit",
            job_deadline_seconds=10.0,
            run_deadline_seconds=20.0,
        ),
        case_id="case-1",
        prompt="x",
        output_root="runs/test-ui/runs",
        source_path="runs/test-ui/uploads/ui-x/source.png",
        source_sha256="b" * 64,
    )
    plan = driver.parse_plan(document)
    assert plan.edit is not None
    assert (plan.edit.provider_profile_id, plan.edit.policy.preservation_mode) == (
        "sdxl-images-edit",
        "pixel_exact",
    )
    assert (plan.job_deadline_seconds, plan.run_deadline_seconds) == (10.0, 20.0)


def test_the_tracked_services_match_exactly_one_driver_protocol() -> None:
    driver = serve.load_driver()
    generation, edit = serve.TrackedGeneration(object()), serve.TrackedEdit(object())
    assert isinstance(generation, driver.DeliverableService)
    assert not isinstance(generation, driver.EditServiceLike)
    assert isinstance(edit, driver.EditServiceLike)
    assert not hasattr(edit, "submit") and not hasattr(generation, "submit_edit")


class _Inner:
    def __init__(self, states: dict[str, str]) -> None:
        self.states = states
        self.cancelled: list[Any] = []

    async def get(self, _actor: str, job_id: str) -> Any:
        if self.states[job_id] == "boom":
            raise RuntimeError("unreachable")
        return SimpleNamespace(job_id=job_id, terminal=self.states[job_id] == "done")

    async def cancel(self, _actor: str, job_id: str) -> Any:
        self.cancelled.append(job_id)

    async def submit(self, *, actor_id: str, idempotency_key: str, submission: Any) -> Any:
        return SimpleNamespace(job_id=idempotency_key), True

    async def submit_edit(self, *, actor_id: str, submission: Any) -> Any:
        return SimpleNamespace(job_id=submission)

    async def outputs(self, _actor: str, job_id: str, *, diagnostics: bool = False) -> Any:
        return SimpleNamespace(job_id=job_id)

    async def details(self, job_id: str, *, restoration: bool) -> Any:
        return {"job_id": job_id, "restoration": restoration}


def test_shutdown_cancels_only_unsettled_jobs_and_counts_the_unreachable() -> None:
    async def run() -> None:
        inner = _Inner({"a": "running", "b": "done", "c": "boom", "d": "running"})
        tracked = serve.TrackedGeneration(inner)
        for job in ("a", "b", "c", "d"):
            await tracked.submit(actor_id="x", idempotency_key=job, submission=None)
        assert await tracked.cancel_open() == 1
        assert inner.cancelled == ["a", "d"]

    asyncio.run(run())


def test_the_edit_wrapper_keeps_the_details_of_each_job() -> None:
    async def run() -> None:
        tracked = serve.TrackedEdit(_Inner({"job-1": "done"}))
        job = await tracked.submit_edit(actor_id="x", submission="job-1")
        await tracked.outputs("x", job.job_id)
        # The page asks for what the restore step did (decision 1211).
        assert tracked.details == {"job-1": {"job_id": "job-1", "restoration": True}}

    asyncio.run(run())


def _backend(tmp_path: Path) -> Any:
    (tmp_path / "runs" / "test-ui" / "runs").mkdir(parents=True)
    paths = ProjectPaths(tmp_path)
    ui = SimpleNamespace()
    return serve.DriverBackend(ui, paths, serve.load_driver(), root=tmp_path / "runs" / "test-ui")


def _row(tmp_path: Path, run_id: str, row: dict[str, Any]) -> None:
    case = tmp_path / "runs" / "test-ui" / "runs" / run_id / "case-1"
    case.mkdir(parents=True)
    (case / "terminal.json").write_text(json.dumps(row), encoding="utf-8")


def test_only_a_completed_pipeline_pass_with_a_bound_deliverable_names_a_final_image(
    tmp_path: Path,
) -> None:
    backend = _backend(tmp_path)
    digest = "c" * 64
    good = {
        "status": "completed",
        "pipeline_passed": True,
        "deliverable_file": "deliverable.png",
        "deliverable_sha256": digest,
    }
    _row(tmp_path, "ui-ok", good)
    outcome = backend._outcome("ui-ok", "case-1", 0)
    assert outcome.passed and outcome.final_sha256 == digest
    assert outcome.final_path == "runs/test-ui/runs/ui-ok/case-1/deliverable.png"
    for index, broken in enumerate(
        [
            good | {"status": "evidence_incomplete"},
            good | {"pipeline_passed": False},
            good | {"pipeline_passed": None},
            good | {"deliverable_file": None},
            good | {"deliverable_sha256": None},
        ]
    ):
        _row(tmp_path, f"ui-bad{index}", broken)
        result = backend._outcome(f"ui-bad{index}", "case-1", 1)
        assert not result.passed and result.final_path is None and result.final_sha256 is None
    missing = backend._outcome("ui-absent", "case-1", 1)
    assert not missing.passed


def test_the_outcome_carries_the_label_reason_codes_status_and_delivered_seed(
    tmp_path: Path,
) -> None:
    backend = _backend(tmp_path)
    golden = json.loads(
        (ROOT / "tests/fixtures/test_ui/live-smoke-1-terminal.json").read_text("utf-8")
    )
    _row(tmp_path, "ui-live1", golden)
    outcome = backend._outcome("ui-live1", "case-1", 1)
    assert not outcome.passed and outcome.final_path is None and outcome.final_sha256 is None
    assert outcome.label == "unverified" and outcome.status == "completed_unverified"
    assert outcome.reason_codes[0] == "ledger_not_trusted_original" and outcome.seed == 182
    # The seed is the one of the delivered candidate; any other shape gives None, never a guess.
    for index, row in enumerate(
        [
            golden | {"deliverable": {"candidate_index": 1}},
            golden | {"deliverable": None},
            golden | {"generation": {"candidates": [{"index": 0, "seed": True}]}},
            golden | {"generation": {"candidates": "x"}},
            {k: v for k, v in golden.items() if k != "generation"},
        ]
    ):
        _row(tmp_path, f"ui-seed{index}", row)
        assert backend._outcome(f"ui-seed{index}", "case-1", 1).seed is None
    # An edit row without a label or codes reports none (the view then says not_passed/unknown).
    _row(tmp_path, "ui-edit", {"status": "completed"})
    bare = backend._outcome("ui-edit", "case-1", 1)
    assert (bare.label, bare.reason_codes, bare.seed) == (None, (), None)


def test_edit_details_are_written_once_beside_the_case_row(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    _row(tmp_path, "ui-d", {"status": "completed"})
    tracked = serve.TrackedEdit(object())
    tracked.details["job-1"] = {"verdict": None}
    backend._write_details("ui-d", "case-1", tracked)
    path = tmp_path / "runs" / "test-ui" / "runs" / "ui-d" / "case-1" / "details.json"
    assert json.loads(path.read_text("utf-8")) == {"verdict": None}
    with pytest.raises(FileExistsError):
        backend._write_details("ui-d", "case-1", tracked)


class _Held:
    """A details reply: ``available`` with the two texts, or the service's own "gone"."""

    def __init__(
        self, generator: str | None, enhanced: str | None = None, *, job_id: str = "job-1"
    ) -> None:
        self.generator_prompt, self.enhanced_prompt = generator, enhanced
        self.job_id = job_id
        self.requirements = self.requirements_omitted = None

    @property
    def available(self) -> bool:
        return self.generator_prompt is not None


class _WithDetails(_Inner):
    def __init__(self, states: dict[str, str], replies: list[Any]) -> None:
        super().__init__(states)
        self.replies = replies
        self.asked: list[Any] = []

    async def details(self, actor_id: str, job_id: str) -> Any:  # type: ignore[override]
        self.asked.append((actor_id, job_id))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_the_generation_wrapper_copies_the_text_once_while_the_service_holds_it() -> None:
    async def run() -> None:
        inner = _WithDetails(
            {"job-1": "running"},
            [_Held(None), RuntimeError("down"), _Held("rewritten", "enhanced"), _Held("again")],
        )
        tracked = serve.TrackedGeneration(inner)
        for _ in range(3):
            await tracked.get("x", "job-1")  # gone, error, then the text
        assert list(tracked.prompt_views) == ["job-1"]
        assert tracked.prompt_views["job-1"].generator_prompt == "rewritten"
        await tracked.get("x", "job-1")
        await tracked.capture_prompt("x", "job-1")
        assert len(inner.asked) == 3  # a captured text is never asked for again
        assert tracked.prompt_views["job-1"].generator_prompt == "rewritten"

    asyncio.run(run())


def test_a_service_without_a_details_route_leaves_the_slot_empty_without_an_error() -> None:
    async def run() -> None:
        class Plain:
            async def get(self, _actor: str, job_id: str) -> Any:
                return SimpleNamespace(job_id=job_id, terminal=False)

        tracked = serve.TrackedGeneration(Plain())
        await tracked.get("x", "job-1")
        assert tracked.prompt_views == {}

    asyncio.run(run())


def _saved_job(tmp_path: Path, run_id: str, job_id: str) -> None:
    _row(tmp_path, run_id, {"job_id": job_id})
    path = tmp_path / "runs" / "test-ui" / "runs" / run_id / "case-1" / "job.json"
    path.write_text(json.dumps({"job_id": job_id}), encoding="utf-8")


def test_the_text_is_stored_beside_the_label_ids_once_and_a_failure_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.test_ui.prompt_texts import PromptTextStore

    backend = _backend(tmp_path)
    ui_root = tmp_path / "runs" / "test-ui"

    async def run(tracked: Any) -> None:
        await backend._store_prompt_text("ui-run-1", "case-1", tracked)

    inner = _WithDetails({"job-1": "done"}, [_Held("rewritten", "enhanced")])
    tracked = serve.TrackedGeneration(inner)
    tracked.job_ids.add("job-1")
    _saved_job(tmp_path, "ui-run-1", "job-1")
    asyncio.run(run(tracked))  # the final ask is the only one
    assert PromptTextStore(ui_root).read("ui-run-1", "case-1") == {
        "generator_prompt": "rewritten",
        "enhanced_prompt": "enhanced",
    }
    assert inner.asked == [("", "job-1")]
    asyncio.run(run(tracked))  # create-only: a second copy changes nothing
    kept: Any = PromptTextStore(ui_root).read("ui-run-1", "case-1")
    assert kept["generator_prompt"] == "rewritten"

    gone = serve.TrackedGeneration(_WithDetails({"job-2": "done"}, [_Held(None)]))
    gone.job_ids.add("job-2")
    _saved_job(tmp_path, "ui-run-2", "job-2")
    asyncio.run(backend._store_prompt_text("ui-run-2", "case-1", gone))
    assert PromptTextStore(ui_root).read("ui-run-2", "case-1") is None  # nothing invented

    def full_disk(*_args: Any, **_kwargs: Any) -> bool:
        raise OSError("disk full")

    monkeypatch.setattr(PromptTextStore, "write", full_disk)
    failing = serve.TrackedGeneration(_WithDetails({"job-3": "done"}, [_Held("x", job_id="job-3")]))
    failing.job_ids.add("job-3")
    _saved_job(tmp_path, "ui-run-3", "job-3")
    asyncio.run(backend._store_prompt_text("ui-run-3", "case-1", failing))  # no exception


def test_a_missing_local_runtime_profile_is_a_fixed_setup_refusal(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    (tmp_path / "configs").mkdir()
    with pytest.raises(serve.UiBackendError) as caught:
        backend._resolved(profile(1), "configs/local/r3-test-ui-haiku.local.yaml")
    assert caught.value.code == "local_profile_missing"


def test_the_window_reader_refuses_a_profile_without_a_granted_claude_window() -> None:
    read = serve.make_window_reader(SimpleNamespace(), ProjectPaths(ROOT))
    shipped = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles
    with pytest.raises(WindowUnreadableError):
        read(shipped[0])  # a free profile has no window
    with pytest.raises(WindowUnreadableError):
        read(shipped[1])  # the shipped Haiku entry names no decision
    paid = shipped[1].paid
    assert paid is not None
    other = shipped[1].model_copy(
        update={"paid": paid.model_copy(update={"provider": "gemini", "window_decision": "x"})}
    )
    with pytest.raises(WindowUnreadableError):
        read(other)


def _project(tmp_path: Path) -> Path:
    (tmp_path / "configs" / "evaluation").mkdir(parents=True)
    shutil.copy(ROOT / EXAMPLE, tmp_path / EXAMPLE)
    return tmp_path


def _root_backend() -> Any:
    """A backend over the real project root; ``profile_status`` reads files and writes nothing."""

    return serve.DriverBackend(
        SimpleNamespace(), ProjectPaths(ROOT), serve.load_driver(), root=ROOT / "runs" / "test-ui"
    )


LOCAL_COPY = re.compile(r"^configs/evaluation/[a-z0-9-]+\.local\.yaml$")


def test_every_catalog_entry_names_tracked_profiles_that_exist_or_a_documented_local_copy() -> None:
    entries = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles
    for entry in entries:
        for field in (
            "generation_runtime_profile",
            "edit_runtime_profile",
            "generation_client_config",
            "edit_client_config",
        ):
            path = getattr(entry, field)
            if LOCAL_COPY.fullmatch(path):
                # Only a runtime profile may be an ignored local copy, and it is then reported.
                assert field.endswith("runtime_profile"), (entry.profile_id, field)
            else:
                assert (ROOT / path).is_file(), (entry.profile_id, field, path)
    backend = _root_backend()
    statuses = {entry.profile_id: backend.profile_status(entry) for entry in entries}
    # The entry that needs no local copy is ready; the others are ready or name the missing copy.
    assert statuses["local-8gb-edit"].reason is None
    assert statuses["local-8gb-edit"].paid_providers == frozenset()
    for key in ("local-8gb", "haiku-primary-arm"):
        assert statuses[key].reason in {None, "local_profile_missing"}, key


def test_the_tracked_profile_is_refused_as_a_generation_leg_with_the_pipeline_off() -> None:
    tracked = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[2]
    entry = tracked.model_copy(update={"flows": ("generation",)})
    assert _root_backend().profile_status(entry).reason == "generation_pipeline_disabled"


def test_a_missing_client_configuration_and_an_invalid_runtime_profile_are_fixed_reasons(
    tmp_path: Path,
) -> None:
    entry = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[2]
    absent = entry.model_copy(update={"edit_client_config": "configs/evaluation/absent.yaml"})
    assert _root_backend().profile_status(absent).reason == "client_config_invalid"
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "bad.yaml").write_text("schema_version: nope\n", encoding="utf-8")
    bad = entry.model_copy(update={"edit_runtime_profile": "configs/bad.yaml"})
    assert _backend(tmp_path).profile_status(bad).reason == "runtime_profile_invalid"


def _fake_resolved(
    *,
    pipeline: bool,
    service: bool = True,
    review: str = "automatic",
    refusing: tuple[str, ...] = (),
) -> Any:
    correction = SimpleNamespace(
        service=SimpleNamespace(enabled=service),
        review=SimpleNamespace(mode=review),
        keep_unchanged_refusing_routes=refusing,
    )
    settings = SimpleNamespace(
        correction=correction,
        generation_pipeline=SimpleNamespace(enabled=pipeline),
        policy=SimpleNamespace(allow_cloud=True),
        claude=None,
        text_verification=None,
    )
    return SimpleNamespace(settings=settings), Path("fake.yaml")


@pytest.mark.parametrize(
    ("resolved", "reason"),
    [
        (_fake_resolved(pipeline=True), "edit_plan_needs_correction_profile"),
        (_fake_resolved(pipeline=False, service=False), "correction_service_disabled"),
        (_fake_resolved(pipeline=False, review="required"), "edit_review_mode_not_automatic"),
        (_fake_resolved(pipeline=False), None),
    ],
)
def test_an_edit_leg_needs_the_correction_service_automatic_review_and_no_pipeline(
    monkeypatch: pytest.MonkeyPatch, resolved: Any, reason: str | None
) -> None:
    backend = _root_backend()
    monkeypatch.setattr(backend, "_resolved", lambda *_args: resolved)
    monkeypatch.setattr(
        "image_correction.test_ui.paid_surfaces.runtime_paid_providers",
        lambda *_args, **_kwargs: frozenset(),
    )
    entry = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[2]
    assert backend.profile_status(entry).reason == reason


@pytest.mark.parametrize("refusing", [(), ("sdxl-images-edit",)])
def test_a_correction_entry_reports_a_profile_that_refuses_the_restore_choice(
    monkeypatch: pytest.MonkeyPatch, refusing: tuple[str, ...]
) -> None:
    backend = _root_backend()
    resolved = _fake_resolved(pipeline=False, refusing=refusing)
    monkeypatch.setattr(backend, "_resolved", lambda *_args: resolved)
    monkeypatch.setattr(
        "image_correction.test_ui.paid_surfaces.runtime_paid_providers",
        lambda *_args, **_kwargs: frozenset(),
    )
    status = backend.profile_status(load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[2])
    assert (status.reason, status.restore_choice_refused) == (None, bool(refusing))


@pytest.mark.parametrize("choice", [None, True, False])
def test_the_edit_plan_states_the_restore_choice_only_when_one_was_made(
    choice: bool | None,
) -> None:
    driver = serve.load_driver()
    document = serve.edit_plan_document(
        driver,
        profile(),
        case_id="case-1",
        prompt="add a cup",
        output_root="runs/test-ui/runs",
        source_path="runs/test-ui/uploads/ui-x/source.png",
        source_sha256="a" * 64,
        keep_unchanged=choice,
    )
    assert ("keep_unchanged" in document["policy"]) is (choice is not None)
    plan = driver.parse_plan(document)
    assert plan.edit is not None and plan.edit.policy.keep_unchanged is choice
    stored = driver._plan_document(plan)["policy"]
    assert ("keep_unchanged" in stored) is (choice is not None)
    assert stored.get("keep_unchanged") is choice
    for broken in ("on", 1):
        document["policy"]["keep_unchanged"] = broken
        with pytest.raises(driver.E2EError):
            driver.parse_plan(document)


def test_a_refused_correction_submission_names_its_reason(tmp_path: Path) -> None:
    refusal = {"status": "submit_refused", "reason_code": "keep_unchanged_override_refused"}
    backend = _backend(tmp_path)
    _row(tmp_path, "ui-refused", refusal)
    outcome = backend._outcome("ui-refused", "case-1", 1)
    assert not outcome.passed
    assert outcome.reason_codes == ("keep_unchanged_override_refused",)


def test_the_derived_providers_follow_the_cloud_request_of_each_leg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, bool]] = []

    def derive(settings: Any, *, cloud_requested: bool) -> frozenset[str]:
        leg = "generation" if settings.generation_pipeline.enabled else "edit"
        asked.append((leg, cloud_requested))
        return frozenset({"claude"}) if cloud_requested else frozenset()

    backend = _root_backend()
    resolved = {
        True: _fake_resolved(pipeline=True),
        False: _fake_resolved(pipeline=False),
    }
    monkeypatch.setattr(backend, "_resolved", lambda _profile, name: resolved["generation" in name])
    monkeypatch.setattr("image_correction.test_ui.paid_surfaces.runtime_paid_providers", derive)
    base = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[2]
    paid = base.paid  # None: this entry is free
    assert paid is None
    both = base.model_copy(
        update={
            "flows": ("generation", "generate_edit"),
            "generation_runtime_profile": "configs/evaluation/generation-leg.yaml",
            "edit_runtime_profile": "configs/evaluation/edit-leg.yaml",
            "generation_client_config": base.generation_client_config,
            "allow_cloud": False,
            "edit_policy": {**base.edit_policy, "allow_cloud": True},
        }
    )
    status = backend.profile_status(both)
    assert status.reason is None and status.paid_providers == {"claude"}
    assert asked == [("generation", False), ("edit", True)]


def test_a_service_text_with_a_lone_surrogate_is_stored_losslessly(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    _row(tmp_path, "ui-s", {"status": "completed"})
    tracked = serve.TrackedEdit(object())
    tracked.details["job-1"] = {"verdict": {"note": "bad \ud800 text"}}
    backend._write_details("ui-s", "case-1", tracked)
    path = tmp_path / "runs" / "test-ui" / "runs" / "ui-s" / "case-1" / "details.json"
    assert path.read_bytes().isascii()
    assert json.loads(path.read_bytes())["verdict"]["note"] == "bad \ud800 text"


def test_a_prompt_text_that_cannot_be_stored_never_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.test_ui.prompt_texts import PromptTextStore

    def refused(*_args: Any, **_kwargs: Any) -> bool:
        raise ValueError("id refused")

    monkeypatch.setattr(PromptTextStore, "write", refused)
    held = serve.TrackedGeneration(_WithDetails({"job-1": "done"}, [_Held("x")]))
    held.job_ids.add("job-1")
    backend = _backend(tmp_path)
    _saved_job(tmp_path, "ui-run-1", "job-1")
    asyncio.run(backend._store_prompt_text("ui-run-1", "case-1", held))  # no exception


def test_capture_and_persistence_bind_the_actual_case_job(tmp_path: Path) -> None:
    from image_correction.test_ui.prompt_texts import PromptTextStore

    backend = _backend(tmp_path)
    _saved_job(tmp_path, "ui-run-1", "job-2")
    inner = _WithDetails({"job-1": "done", "job-2": "done"}, [_Held("other job")])
    tracked = serve.TrackedGeneration(inner)
    tracked.job_ids.update({"job-1", "job-2"})
    tracked.prompt_views["job-1"] = _Held("wrong job")
    asyncio.run(backend._store_prompt_text("ui-run-1", "case-1", tracked))
    assert inner.asked == [("", "job-2")]
    assert PromptTextStore(tmp_path / "runs" / "test-ui").read("ui-run-1", "case-1") is None


def test_serve_needs_the_live_confirmation_and_names_no_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project(tmp_path)
    code = serve.main(
        ["--project-root", str(project), "--config", EXAMPLE, "serve"],
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "confirm_live_required",
    }


async def _idle_app(scope: Any, receive: Any, send: Any) -> None:
    raise AssertionError("no request is sent")


def _loopback_config(port: int) -> Any:
    import uvicorn

    return uvicorn.Config(
        _idle_app, host="127.0.0.1", port=port, log_level="critical", lifespan="off"
    )


def test_interrupted_run_recovery_runs_only_after_the_server_holds_its_port() -> None:
    # T-INTEG-1106 (test-ui D3): the loopback listener below is a local socket, no service.
    import socket

    recovered: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        taken = occupied.getsockname()[1]
        failing = serve.recovering_server(_loopback_config(taken), lambda: recovered.append("bad"))
        with pytest.raises(SystemExit):
            asyncio.run(failing.serve())
    assert recovered == []

    holder: list[Any] = []

    def recover_then_stop() -> None:
        recovered.append("ok")
        holder[0].should_exit = True

    serving = serve.recovering_server(_loopback_config(0), recover_then_stop)
    holder.append(serving)
    asyncio.run(serving.serve())
    assert recovered == ["ok"]


def test_export_labels_writes_the_bound_user_verdict_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project(tmp_path)
    run = project / "runs" / "test-ui" / "runs" / "ui-run-1" / "case-1"
    run.mkdir(parents=True)
    (run / "terminal.json").write_text("{}", encoding="utf-8")
    from image_correction.test_ui.labels import LabelStore

    store = LabelStore(
        project / "runs" / "test-ui" / "labels",
        project / "runs" / "test-ui" / "runs",
        max_note_characters=100,
    )
    store.add("ui-run-1", "case-1", verdict="pass", criteria={}, note="")
    argv = ["--project-root", str(project), "--config", EXAMPLE, "export-labels"]
    assert serve.main([*argv, "--run-id", "ui-run-1"]) == 0
    out = json.loads(capsys.readouterr().out)
    exported = project / out["export"]
    assert exported.parent.name == "exports"
    assert json.loads(exported.read_text("utf-8"))["schema"] == "judging-ui-verdicts/2"
    # A run with no labels, and an id that is not a run id, are fixed refusals.
    assert serve.main([*argv, "--run-id", "ui-run-2"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "failed"

"""A missed resource sample is counted; only a run of misses beyond the profile's limit fails.

The samplers here are labelled CPU doubles: no test reads a GPU or proves live behaviour.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ValidationError

import image_correction.editor_concurrency_smoke as editor_concurrency_smoke
import image_correction.editor_smoke as editor_smoke
import image_correction.flux2_private_http as flux_http
import image_correction.flux2_smoke as flux2_smoke
import image_correction.qwen21_qualification as qwen21
import image_correction.qwen_smoke as qwen_smoke
from image_correction.concurrency import QualificationCheck
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.qualification_settings import (
    QualificationCriteria,
    qualification_from_runtime,
)
from image_correction.qwen_smoke import MissedSamples, required_sample, sample_or_miss
from tests.support.module_view import ModuleView
from tests.support.qualification import TEST_QUALIFICATION
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
KEY = "max_consecutive_missed_samples"


class _MissError(RuntimeError):
    """Labelled double of a sampler's own error."""


def _sampler(outcomes: Iterable[int | None]) -> Callable[[], int]:
    """Return a sampler double that raises for each None and returns every other value."""

    remaining = iter(outcomes)

    def sample() -> int:
        value = next(remaining)
        if value is None:
            raise _MissError
        return value

    return sample


def _take(outcomes: list[int | None], limit: int) -> tuple[list[int | None], MissedSamples]:
    misses = MissedSamples(limit)
    sample = _sampler(outcomes)
    return [sample_or_miss(sample, misses, _MissError) for _ in outcomes], misses


def test_limit_zero_keeps_the_rule_that_one_miss_is_fatal() -> None:
    with pytest.raises(_MissError):
        _take([1, None, 2], 0)


def test_one_miss_is_recorded_and_the_run_goes_on() -> None:
    values, misses = _take([1, None, 2], 1)
    assert values == [1, None, 2] and misses.total == 1


def test_repeated_misses_pass_up_to_the_limit_and_fail_beyond_it() -> None:
    values, misses = _take([None, None, None, 5], 3)
    assert values == [None, None, None, 5] and misses.total == 3
    with pytest.raises(_MissError):
        _take([None, None, None, None], 3)


def test_an_answered_sample_ends_the_run_of_misses() -> None:
    values, misses = _take([None, None, 1, None, None, 2], 2)
    assert misses.total == 4 and values[-1] == 2


def test_other_errors_are_never_counted_as_a_miss() -> None:
    misses = MissedSamples(5)
    with pytest.raises(ZeroDivisionError):
        sample_or_miss(lambda: 1 // 0, misses, _MissError)
    assert misses.total == 0


def test_required_sample_repeats_until_an_answer_or_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(qwen_smoke, "time", ModuleView(qwen_smoke.time, sleep=waits.append))
    misses = MissedSamples(2)
    assert required_sample(_sampler([None, None, 7]), misses, _MissError, poll_seconds=0.2) == 7
    assert misses.total == 2 and waits == [0.2, 0.2]
    with pytest.raises(_MissError):
        required_sample(_sampler([None] * 3), misses, _MissError, poll_seconds=0.2)


@pytest.mark.parametrize("limit", [-1, True, 1.0, None])
def test_limit_must_be_a_nonnegative_integer(limit: Any) -> None:
    with pytest.raises(ValueError, match="nonnegative"):
        MissedSamples(limit)


def _raw_profile() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def test_every_committed_profile_states_todays_rule() -> None:
    stated = 0
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "qualification" not in raw:
            continue
        if "schema_version" in raw:
            assert raw["qualification"][KEY] == 0, path
            stated += 1
        else:
            # A fragment is merged over a profile; restating the limit would undo its choice.
            assert KEY not in raw["qualification"], path
    assert stated == 28


_COUNTER_FIELDS: dict[type[BaseModel], tuple[str, ...]] = {
    flux_http.FluxHttpReport: ("missed_gpu_samples", "missed_process_tree_samples"),
    flux2_smoke.Flux2QualificationReport: ("missed_gpu_samples",),
    editor_smoke.ResourceEvidence: ("missed_board_samples",),
    editor_concurrency_smoke.ServiceResourceEvidence: ("missed_board_samples",),
    qwen21.Qwen21QualificationReport: ("missed_boundary_gpu_samples",),
    qwen21.Qwen21ServiceResourceEvidence: ("missed_boundary_gpu_samples",),
    qwen21.Qwen21HttpReport: ("missed_gpu_samples", "missed_process_tree_samples"),
}


@pytest.mark.parametrize("mode", ["python", "json"])
@pytest.mark.parametrize("model", _COUNTER_FIELDS, ids=lambda model: model.__name__)
def test_only_a_record_that_counted_misses_dumps_the_counters(
    model: type[BaseModel], mode: str
) -> None:
    """A record older than the counters keeps exactly its keys, so its recorded digest holds."""

    names = _COUNTER_FIELDS[model]
    assert names == tuple(name for name in model.model_fields if name.startswith("missed_"))
    # Labelled shortcut: model_construct skips validation; only serialisation is under test.
    older = model.model_construct().model_dump(mode=mode)
    assert not set(names) & older.keys()
    counted = model.model_construct(**dict.fromkeys(names, 0)).model_dump(mode=mode)
    assert {name: counted[name] for name in names} == dict.fromkeys(names, 0)


def test_profile_override_reaches_the_samplers(project_root: Path) -> None:
    raw = _raw_profile()
    raw["qualification"][KEY] = 3
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), project_root)
    misses = flux_http.OwnedSampleMisses.from_qualification(qualification_from_runtime(resolved))
    assert [misses.gpu.missed() for _ in range(4)] == [True, True, True, False]
    assert misses.process_tree.total == 0


@pytest.mark.parametrize("value", [-1, 1.5, True, None, "3"])
def test_profile_refuses_an_invalid_limit(value: Any) -> None:
    raw = _raw_profile()
    raw["qualification"][KEY] = value
    with pytest.raises(ValidationError, match=KEY):
        RuntimeSettings.model_validate(raw)


def test_profile_without_the_limit_is_refused() -> None:
    raw = _raw_profile()
    del raw["qualification"][KEY]
    with pytest.raises(ValidationError, match=KEY):
        RuntimeSettings.model_validate(raw)


def _criteria(limit: int) -> QualificationCriteria:
    return TEST_QUALIFICATION.model_copy(update={KEY: limit})


def _board(used: int = 10) -> dict[str, object]:
    return {
        "index": 0,
        "name": "test-gpu",
        "memory_total_mib": 8_000,
        "memory_used_mib": used,
        "driver_version": "test",
    }


def _snapshots(monkeypatch: pytest.MonkeyPatch, module: Any, used: list[int | None]) -> None:
    """Double nvidia-smi: None is a query that did not answer."""

    remaining = iter(used)

    def snapshot(_ids: tuple[int, ...]) -> list[dict[str, object]]:
        value = next(remaining)
        return [] if value is None else [_board(value)]

    monkeypatch.setattr(module, "_gpu_memory_snapshot", snapshot)


def test_http_samplers_count_misses_apart_and_still_enforce_budgets(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    process: Any = SimpleNamespace(pid=123)
    job: Any = SimpleNamespace(process_ids=lambda: (123,))
    baseline = flux_http.GpuSample.model_validate(_board())
    samples, rss_samples = [baseline], []
    rss = iter([1024, None, 1024, 1024, None, None])
    monkeypatch.setattr(flux_http, "_process_tree_rss_bytes", lambda _ids: next(rss))
    _snapshots(monkeypatch, flux_http, [None, 20, None, 30, 40, 50])
    misses = flux_http.OwnedSampleMisses.from_qualification(_criteria(1))

    def take() -> None:
        flux_http._sample_owned(process, job, local, samples, rss_samples, misses=misses)

    for _ in range(5):
        take()
    assert [item.memory_used_mib for item in samples] == [10, 20, 30, 40]
    assert rss_samples == [1024, 1024, 1024]
    assert misses.gpu.total == 2 and misses.process_tree.total == 2
    misses.require_measured_run(samples, rss_samples)
    # The process-tree sampler missed twice in a row: beyond the limit of one.
    with pytest.raises(flux_http.FluxHttpError, match="RAM sample") as caught:
        take()
    assert caught.value.failed_check is QualificationCheck.RESOURCE_SAMPLING

    # A sample that answers after a miss is held to its budget like any other.
    monkeypatch.setattr(flux_http, "_process_tree_rss_bytes", lambda _ids: 1024)
    _snapshots(monkeypatch, flux_http, [None, 7_000])
    misses = flux_http.OwnedSampleMisses.from_qualification(_criteria(1))
    take()
    with pytest.raises(flux_http.FluxHttpError, match="VRAM budget") as caught:
        take()
    assert caught.value.failed_check is QualificationCheck.MEMORY_BUDGET


def test_run_without_one_answered_sample_is_not_measured() -> None:
    baseline = flux_http.GpuSample.model_validate(_board())
    misses = flux_http.OwnedSampleMisses.from_qualification(_criteria(5))
    misses.gpu.missed()
    with pytest.raises(flux_http.FluxHttpError, match="never answered") as caught:
        misses.require_measured_run([baseline], [1024])
    assert caught.value.failed_check is QualificationCheck.RESOURCE_SAMPLING
    misses.require_measured_run([baseline, baseline], [1024])


@pytest.mark.parametrize("sampler", ["gpu", "process_tree"])
@pytest.mark.parametrize(
    ("missed", "answered", "refused"),
    [(True, False, True), (True, True, False), (False, False, False)],
)
def test_each_sampler_must_answer_in_a_phase_in_which_it_missed(
    sampler: str, missed: bool, answered: bool, refused: bool
) -> None:
    sample = flux_http.GpuSample.model_validate(_board())
    samples, rss_samples = [sample, sample], [1024]
    misses = flux_http.OwnedSampleMisses.from_qualification(_criteria(5))
    # A miss before the phase is not charged to it.
    misses.gpu.missed()
    misses.process_tree.missed()
    require_measured = misses.begin_phase(samples, rss_samples)
    if missed:
        getattr(misses, sampler).missed()
    if answered and sampler == "gpu":
        samples.append(sample)
    elif answered:
        rss_samples.append(1024)
    if not refused:
        require_measured()
        return
    with pytest.raises(flux_http.FluxHttpError, match="while callers ran") as caught:
        require_measured()
    assert caught.value.failed_check is QualificationCheck.RESOURCE_SAMPLING


def test_an_empty_reading_is_a_miss_only_where_a_board_is_configured() -> None:
    sample = editor_smoke.GpuBoardSample.model_validate(_board())
    misses = MissedSamples(1)
    misses.missed()
    readings = [(sample,), (), ()]
    board: Any = SimpleNamespace(device="cuda", gpu_id=0)
    assert editor_smoke._missed_board_samples(board, misses, readings) == 3
    for device, gpu_id in (("cpu", None), ("cpu", 0), ("cuda", None)):
        config: Any = SimpleNamespace(device=device, gpu_id=gpu_id)
        assert editor_smoke._gpu_board_samples(config) == ()
        assert editor_smoke._missed_board_samples(config, MissedSamples(0), [(), ()]) == 0


def test_qwen_after_run_wait_outlasts_a_missed_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = qwen21.GpuSample.model_validate(_board(10))
    # First answer (still loaded), one miss, then the memory is back.
    _snapshots(monkeypatch, qwen21, [None, 5_000, None, 10])
    misses = MissedSamples(1)
    after = qwen21._await_gpu_return_seconds(
        0, baseline, 30.0, qualification=_criteria(1), misses=misses
    )
    assert after == baseline and misses.total == 2

    _snapshots(monkeypatch, qwen21, [None])
    with pytest.raises(qwen21.Qwen21QualificationError) as caught:
        qwen21._await_gpu_return_seconds(
            0, baseline, 30.0, qualification=_criteria(0), misses=MissedSamples(0)
        )
    assert caught.value.failed_check is QualificationCheck.RESOURCE_SAMPLING


def test_sdxl_baseline_needs_an_answer_from_its_configured_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config: Any = SimpleNamespace(device="cuda", gpu_id=0)
    _snapshots(monkeypatch, editor_smoke, [None, 10])
    (sample,) = editor_smoke._required_board_samples(
        config, MissedSamples(1), editor_smoke._gpu_board_samples
    )
    assert sample.memory_used_mib == 10
    _snapshots(monkeypatch, editor_smoke, [None])
    with pytest.raises(editor_smoke.EditorLiveSmokeError, match="did not answer"):
        editor_smoke._required_board_samples(
            config, MissedSamples(0), editor_smoke._gpu_board_samples
        )


class _FluxChild:
    """Labelled double of the FLUX child: alive for three polls, then exited with status 0."""

    pid = 100

    def __init__(self) -> None:
        self.polls = 0

    def poll(self) -> int | None:
        self.polls += 1
        return None if self.polls <= 3 else 0

    def wait(self, timeout: float) -> int:
        return 0


def _flux_runner(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> flux2_smoke.SubprocessFlux2QualificationRunner:
    monkeypatch.setattr(flux2_smoke.sys, "platform", "linux")
    monkeypatch.setattr(flux2_smoke.subprocess, "Popen", lambda *_a, **_k: _FluxChild())
    monkeypatch.setattr(flux2_smoke, "linux_process_group_ids", lambda leader: (leader,))
    monkeypatch.setattr(flux2_smoke, "_creation_flags", lambda: 0)
    monkeypatch.setattr(flux2_smoke, "project_editor_python", lambda root: root / "python")
    monkeypatch.setattr(flux2_smoke, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(flux2_smoke, "_write_new_json", lambda *_a: None)
    monkeypatch.setattr(flux2_smoke, "_launch_payload", lambda *_a: {})
    monkeypatch.setattr(flux2_smoke, "_process_tree_rss_bytes", lambda _ids: 1024)
    monkeypatch.setattr(flux2_smoke, "_process_rss_bytes", lambda _pid: None)
    monkeypatch.setattr(
        flux2_smoke.SubprocessFlux2QualificationRunner, "_reap_active_child", lambda _self: None
    )
    monkeypatch.setattr(
        flux2_smoke, "_read_json", lambda *_a: SimpleNamespace(precision_owner=None)
    )
    monkeypatch.setattr(
        "image_correction.resources.validate_precision_owner", lambda *_a, **_k: None
    )
    monkeypatch.setattr("image_correction.resources.precision_owner_in_tree", lambda *_a: True)
    monkeypatch.setattr(
        flux2_smoke, "time", ModuleView(flux2_smoke.time, sleep=lambda _seconds: None)
    )
    monkeypatch.setattr(
        qwen_smoke, "time", ModuleView(qwen_smoke.time, sleep=lambda _seconds: None)
    )
    plan: Any = SimpleNamespace(
        project_root=project_tmp,
        output_directory=project_tmp,
        timeout_seconds=30.0,
        backend=SimpleNamespace(allow_tf32=False, ram_budget_bytes=1 << 30, gpu_id=0),
        qualification=_criteria(limit),
    )
    process: Any = SimpleNamespace(shutdown_seconds=0.1, kill_seconds=0.1)
    return flux2_smoke.SubprocessFlux2QualificationRunner(plan, process)


def _flux_generation(
    runner: flux2_smoke.SubprocessFlux2QualificationRunner,
) -> list[int]:
    baseline = flux2_smoke.GpuSample.model_validate(_board())
    try:
        _generation, _rss, samples, _reaped, _returned = runner._run_generation(
            ("empty",), baseline
        )
    finally:
        assert runner._log is not None
        runner._log.close()
    return [item.memory_used_mib for item in samples]


def test_flux_run_goes_on_after_one_missed_sample(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _flux_runner(project_tmp, monkeypatch, 1)
    # Three in-run queries (the second does not answer), then the after-run one.
    _snapshots(monkeypatch, flux2_smoke, [20, None, 30, 10])
    assert _flux_generation(runner) == [20, 30, 10]
    assert runner._misses.total == 1


def test_flux_run_fails_when_the_sampler_stays_silent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _flux_runner(project_tmp, monkeypatch, 1)
    _snapshots(monkeypatch, flux2_smoke, [20, None, None])
    with pytest.raises(flux2_smoke.Flux2QualificationError):
        _flux_generation(runner)


def test_flux_run_that_was_never_measured_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _flux_runner(project_tmp, monkeypatch, 9)
    _snapshots(monkeypatch, flux2_smoke, [None, None, None])
    with pytest.raises(flux2_smoke.Flux2QualificationError, match="no GPU sample answered"):
        _flux_generation(runner)

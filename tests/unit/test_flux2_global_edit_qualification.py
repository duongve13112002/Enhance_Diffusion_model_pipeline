"""CPU tests of the FLUX.2 global-edit route qualification driver (decision 299c).

Requirements: R-193, R-194, R-195, R-235. Every endpoint, process and client here is a
labelled test double: no GPU, model, ``editor-serve`` process or network is used, so none of
this is live inference evidence. The GPU steps are listed in
``tasks/archive/closed-20261231/R3_MASKFREE_ROUTES_TASK.md`` and stay ``not_run``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from test_images_edit_qualification import (
    ROOT,
    _flux_capabilities,
    _plan_inputs,
    _probe,
    _tmp_project,
)

import image_correction.flux2_global_edit_qualification as driver
from image_correction.config import load_runtime_settings
from image_correction.editor_contracts import ConcurrencyMode, EditorCapabilities, MaskTransport
from image_correction.flux2_global_edit_qualification import (
    GLOBAL_EDIT_MODE,
    IMPLEMENTATION_FILES,
    LISTENER_EVIDENCE_NAME,
    QUEUED_OUTCOME,
    REJECTED_OUTCOME,
    build_global_edit_evidence,
    classify_second_request,
    exercise_global_edit_endpoint,
    listener_evidence_document,
    main,
    plan_global_edit_qualification,
    route_summary_document,
)
from image_correction.flux2_operations import (
    FluxGlobalEditSettings,
    global_edit_capability,
    require_global_edit_evidence,
)
from image_correction.images_edit_capacity_one_qualification import REJECTION_CASE
from image_correction.images_edit_qualification import (
    ExerciseResult,
    ImagesEditQualificationError,
    implementation_sha256,
    plan_images_edit_qualification,
)
from image_correction.images_edit_served_evidence import served_runtime_identity
from image_correction.managed_service_server import (
    generation_listener_digest,
    global_edit_listener_projection,
)
from image_correction.openai_images_editor import managed_listener_budget
from tests.support.qualification import TEST_QUALIFICATION

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")
FLUX_GLOBAL = "flux2-klein-global-images-edit"
FLUX_NATIVE = "flux2-klein-images-edit"
SEED = 11


@pytest.fixture(scope="module")
def dev() -> Any:
    return load_runtime_settings(ROOT / "configs" / "dev.yaml", ROOT)


def route(dev: Any, route_id: str = FLUX_GLOBAL) -> tuple[Any, Any]:
    binding = dev.settings.editor.openai_images_for_route(route_id)
    return binding, dev.settings.editor.managed_listener_for(binding)


def budget(dev: Any) -> Any:
    return managed_listener_budget(route(dev)[1])


def served_capabilities(binding: Any) -> EditorCapabilities:
    payload = _flux_capabilities(2).model_dump(mode="python")
    payload.update(
        model_id=binding.model,
        prompt_contract=binding.prompt_contract,
        prompt_projections=(binding.prompt_projection,),
    )
    return EditorCapabilities.model_validate(payload)


def complete_exercise(*, second_status: int = 429, second_code: str | None = "overloaded") -> Any:
    exercise = ExerciseResult()
    for name in ("wrong_model", "size_mismatch", "reference_overflow"):
        exercise.cases.append({"case": name, "status": 400})
    exercise.cases.append({"case": "instruction", "status": 200})
    exercise.cases.append({"case": REJECTION_CASE, "status": second_status, "code": second_code})
    exercise.extension_fields_tested.add("seed")
    exercise.completed_requests = 1
    exercise.capacity_rejection_observed = second_status == 429
    return exercise


def test_the_second_global_edit_is_classified_and_only_a_429_qualifies() -> None:
    assert classify_second_request({"status": 429, "code": "overloaded"}) == REJECTED_OUTCOME
    assert classify_second_request({"status": 200, "code": None}) == QUEUED_OUTCOME
    for other in ({"status": 429, "code": "busy"}, {"status": 503, "code": "x"}, {}):
        assert classify_second_request(other) == driver.OTHER_OUTCOME


def test_evidence_is_capacity_one_without_a_mask_and_claims_only_what_was_observed(
    dev: Any,
) -> None:
    binding, _ = route(dev)
    capabilities = served_capabilities(binding)
    evidence = build_global_edit_evidence(
        binding,
        capabilities,
        complete_exercise(),
        report_sha256="a" * 64,
        listener_budget=budget(dev),
    )
    assert evidence.mask_transport is MaskTransport.NONE
    assert evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert evidence.observed_concurrent_requests == 1 and evidence.capacity_rejection_observed
    assert evidence.max_reference_images == 0 and evidence.observed_reference_images == 0
    # The route evidence names the global projection, never the native-mask capability.
    assert evidence.capability_id != capabilities.capability_id
    assert (
        evidence.capability_id
        == global_edit_capability(capabilities, reference_cap=0).capability_id
    )
    assert evidence.production_qualified is False


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e.cases.pop(0),
        lambda e: setattr(e, "capacity_rejection_observed", False),
        lambda e: setattr(e, "completed_requests", 2),
        lambda e: e.extension_fields_tested.clear(),
        lambda e: setattr(e, "observed_reference_images", 1),
        lambda e: e.cases[-1].update(status=200, code=None),
    ],
)
def test_evidence_refuses_an_exercise_that_did_not_observe_capacity_one(
    dev: Any, mutate: Any
) -> None:
    binding, _ = route(dev)
    exercise = complete_exercise()
    mutate(exercise)
    with pytest.raises(ImagesEditQualificationError):
        build_global_edit_evidence(
            binding,
            served_capabilities(binding),
            exercise,
            report_sha256="a" * 64,
            listener_budget=budget(dev),
        )


def test_evidence_refuses_other_identities_and_native_bindings(dev: Any) -> None:
    binding, _ = route(dev)
    capabilities = served_capabilities(binding)
    with pytest.raises(ImagesEditQualificationError, match="model identity"):
        build_global_edit_evidence(
            binding,
            capabilities.model_copy(update={"model_id": "other"}),
            complete_exercise(),
            report_sha256="a" * 64,
            listener_budget=budget(dev),
        )
    native, _ = route(dev, FLUX_NATIVE)
    with pytest.raises(ImagesEditQualificationError, match="instruction-only"):
        build_global_edit_evidence(
            native,
            capabilities,
            complete_exercise(),
            report_sha256="a" * 64,
            listener_budget=budget(dev),
        )


def test_the_mode_binds_this_driver_and_the_shared_runner_files() -> None:
    assert GLOBAL_EDIT_MODE.listener_mode == "micro_batch"
    assert GLOBAL_EDIT_MODE.implementation_files == IMPLEMENTATION_FILES
    assert "flux2_global_edit_qualification.py" in IMPLEMENTATION_FILES
    assert "images_edit_qualification.py" in IMPLEMENTATION_FILES
    assert GLOBAL_EDIT_MODE.exercise is exercise_global_edit_endpoint
    assert GLOBAL_EDIT_MODE.build_evidence is build_global_edit_evidence


class _Client:
    def close(self) -> None:
        return None


def service_info(binding: Any, **changes: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "status": "configured",
        "concurrency": {"admitted": 0},
        "recent_batches": [],
        "active_endpoint_requests": 0,
        "images_edit": {
            "model": binding.model,
            "mask_encoding": "openai_alpha",
            "extension_fields": ["seed"],
        },
        "capabilities": served_capabilities(binding).model_dump(mode="json"),
    }
    info.update(changes)
    return info


def install_doubles(monkeypatch: pytest.MonkeyPatch, replies: dict[str, tuple[int, str]]) -> None:
    """Replace the SDK client and the shared case recorders with scripted test doubles."""

    def call_edit(client: Any, probe: Any, **kwargs: Any) -> tuple[int, str | None, None, float]:
        assert kwargs["mask"] is None
        key = (
            "wrong_model"
            if kwargs["model"] != probe.model
            else "size_mismatch"
            if kwargs.get("size") is not None
            else "reference_overflow"
        )
        status, code = replies[key]
        return status, code, None, 0.01

    def held(probe: Any, result: ExerciseResult, **_: Any) -> Any:
        status, code = replies["second"]
        result.cases.append({"case": REJECTION_CASE, "status": status, "code": code})
        if (status, code) != (429, "overloaded"):
            raise ImagesEditQualificationError("a concurrent second request was not refused")
        result.capacity_rejection_observed = True
        return 200, None, b"png", 0.1

    def record(probe: Any, output: Any, result: ExerciseResult, *_: Any, **kw: Any) -> Any:
        result.completed_requests += 1
        result.extension_fields_tested.update(kw["extension"])
        case: dict[str, Any] = {"case": kw["name"], "status": 200}
        result.cases.append(case)
        return case, {"overall_mae": 9.0}

    monkeypatch.setattr(driver, "_openai_client", lambda _probe: _Client())
    monkeypatch.setattr(driver, "_call_edit", call_edit)
    monkeypatch.setattr(driver, "_held_edit_with_rejection", held)
    monkeypatch.setattr(driver, "write_exercise_inputs", lambda *_a, **_k: ({}, None))
    monkeypatch.setattr(driver, "record_edit_case", record)
    monkeypatch.setattr(driver, "require_candidate", lambda *_a, **_k: None)


REFUSED = {
    "wrong_model": (400, "model_mismatch"),
    "size_mismatch": (400, "size_mismatch"),
    "reference_overflow": (400, "reference_limit_exceeded"),
    "second": (429, "overloaded"),
}


def global_probe(binding: Any, tmp_path: Path) -> Any:
    return _probe(
        "http://127.0.0.1:1",
        model=binding.model,
        mask_encoding="none",
        strength=None,
        concurrency=1,
        rounds=1,
        seed=SEED,
        served_reference_limit=0,
    )


def run_exercise(binding: Any, tmp_path: Path, before: dict[str, Any]) -> ExerciseResult:
    calls = iter([before, {"concurrency": {"admitted": 0}}, {"after": True}])
    return exercise_global_edit_endpoint(
        global_probe(binding, tmp_path),
        tmp_path,
        fetch=lambda: next(calls),
        qualification=TEST_QUALIFICATION,
    )


def test_the_exercise_records_every_case_and_the_held_edit(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, REFUSED)
    result = run_exercise(binding, tmp_path, service_info(binding))
    names = [case["case"] for case in result.cases]
    assert names == [
        "wrong_model",
        "size_mismatch",
        "reference_overflow",
        REJECTION_CASE,
        "instruction",
    ]
    rejection = result.cases[3]
    assert rejection["second_request_outcome"] == REJECTED_OUTCOME
    assert result.capacity_rejection_observed and result.completed_requests == 1
    dry = build_global_edit_evidence(
        binding,
        served_capabilities(binding),
        result,
        report_sha256="b" * 64,
        listener_budget=budget(dev),
    )
    assert dry.capacity_rejection_observed


def test_a_queued_second_global_edit_fails_closed_and_names_the_listener_gap(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, {**REFUSED, "second": (200, "")})
    calls = iter([service_info(binding), {"concurrency": {"admitted": 0}}])
    result = ExerciseResult()
    with pytest.raises(ImagesEditQualificationError, match="queued"):
        exercise_global_edit_endpoint(
            global_probe(binding, tmp_path),
            tmp_path,
            fetch=lambda: next(calls),
            result=result,
            qualification=TEST_QUALIFICATION,
        )
    # The rejection case is kept with its outcome, and no evidence derives from it.
    assert result.cases[-1]["second_request_outcome"] == QUEUED_OUTCOME
    assert not result.capacity_rejection_observed


def test_another_second_request_failure_is_kept_but_not_called_queued(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, {**REFUSED, "second": (503, "global_edit_disabled")})
    calls = iter([service_info(binding), {"concurrency": {"admitted": 0}}])
    result = ExerciseResult()
    with pytest.raises(ImagesEditQualificationError, match="not refused"):
        exercise_global_edit_endpoint(
            global_probe(binding, tmp_path),
            tmp_path,
            fetch=lambda: next(calls),
            result=result,
            qualification=TEST_QUALIFICATION,
        )
    assert result.cases[-1]["second_request_outcome"] == driver.OTHER_OUTCOME


@pytest.mark.parametrize(
    ("name", "reply"),
    [
        ("wrong_model", (200, "")),
        ("size_mismatch", (400, "mask_invalid")),
        ("reference_overflow", (503, "global_edit_disabled")),
    ],
)
def test_a_refusal_with_another_code_stops_the_exercise(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, reply: tuple[int, str]
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, {**REFUSED, name: reply})
    with pytest.raises(ImagesEditQualificationError, match=name):
        run_exercise(binding, tmp_path, service_info(binding))


def not_fresh_changes(binding: Any) -> list[dict[str, Any]]:
    advertised = {
        "model": binding.model,
        "mask_encoding": "openai_alpha",
        "extension_fields": ["seed"],
    }
    return [
        {"status": "busy"},
        {"concurrency": {"admitted": 1}},
        {"recent_batches": [{}]},
        {"active_endpoint_requests": 1},
        {"images_edit": None},
        {"images_edit": {**advertised, "model": "other"}},
        # A listener that advertises no mask is not the one the projection rides on.
        {"images_edit": {**advertised, "mask_encoding": "none"}},
        {"images_edit": {**advertised, "extension_fields": []}},
        {"capabilities": {}},
    ]


def test_a_service_that_is_not_the_fresh_native_listener_is_refused(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, REFUSED)
    for change in not_fresh_changes(binding):
        with pytest.raises(ImagesEditQualificationError):
            run_exercise(binding, tmp_path, {**service_info(binding), **change})


def test_a_refused_request_that_reached_the_scheduler_stops_the_exercise(
    dev: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, _ = route(dev)
    install_doubles(monkeypatch, REFUSED)
    calls = iter([service_info(binding), {"concurrency": {"admitted": 1}}])
    with pytest.raises(ImagesEditQualificationError, match="scheduler"):
        exercise_global_edit_endpoint(
            global_probe(binding, tmp_path),
            tmp_path,
            fetch=lambda: next(calls),
            qualification=TEST_QUALIFICATION,
        )


@dataclasses.dataclass(frozen=True)
class _Plan:
    """Test double of the shared plan: only the fields the global wrapper reads.

    It replaces the shared strength check, so ``test_the_real_plan_*`` below run the real plan.
    """

    binding: Any
    local: Any
    probe: Any
    security_report: Any = None
    route_id: str = FLUX_GLOBAL


def fake_plan(
    monkeypatch: pytest.MonkeyPatch, binding: Any, local: Any, **changes: Any
) -> dict[str, Any]:
    probe = dataclasses.replace(
        _probe("http://127.0.0.1:1", mask_encoding="none", strength=None, concurrency=3),
        served_reference_limit=9,
    )
    plan = _Plan(binding=binding, local=local, probe=probe, **changes)
    monkeypatch.setattr(driver, "plan_images_edit_qualification", lambda *_a, **_k: plan)
    return {
        "route_id": FLUX_GLOBAL,
        "source_path": Path("source.png"),
        "source_sha256": "0" * 64,
        "output_directory": Path("runs/out"),
        "prompt": "p",
        "seed": SEED,
        "poll_milliseconds": 50,
    }


def qualification_listener(local: Any, mode: str = "qualification") -> Any:
    policy = local.flux_global_edit.model_copy(update={"mode": mode})
    return local.model_copy(update={"flux_global_edit": policy})


def test_the_plan_needs_the_global_binding_and_a_listener_in_qualification_mode(
    dev: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    binding, local = route(dev)
    arguments = fake_plan(monkeypatch, binding, qualification_listener(local))
    plan = plan_global_edit_qualification(dev, **arguments)
    # The probe is rebuilt for the global projection: capacity one, the global overflow limit.
    assert plan.probe.concurrency == 1
    assert plan.probe.served_reference_limit == local.flux_global_edit.reference_hard_limit
    for mode in ("disabled", "qualified"):
        fake_plan(monkeypatch, binding, qualification_listener(local, mode))
        with pytest.raises(ImagesEditQualificationError, match="qualification"):
            plan_global_edit_qualification(dev, **arguments)
    native, native_local = route(dev, FLUX_NATIVE)
    fake_plan(monkeypatch, native, qualification_listener(native_local))
    with pytest.raises(ImagesEditQualificationError, match="global-edit projection"):
        plan_global_edit_qualification(dev, **arguments)
    fake_plan(
        monkeypatch,
        binding.model_copy(update={"max_concurrent_requests": 2}),
        qualification_listener(local),
    )
    with pytest.raises(ImagesEditQualificationError, match="capacity one"):
        plan_global_edit_qualification(dev, **arguments)
    fake_plan(monkeypatch, binding, qualification_listener(local), security_report={"x": 1})
    with pytest.raises(ImagesEditQualificationError, match="loopback test security"):
        plan_global_edit_qualification(dev, **arguments)


def real_global_project(
    dev: Any, tmp_path: Path, fields: tuple[str, ...]
) -> tuple[Any, dict[str, Any]]:
    """Dev settings whose FLUX listener lists ``fields`` and is in qualification mode."""

    editor = dev.settings.editor
    local = editor.local_services["flux2-klein"]
    local = local.model_copy(
        update={
            "images_edit": local.images_edit.model_copy(update={"extension_fields": fields}),
            "flux_global_edit": local.flux_global_edit.model_copy(update={"mode": "qualification"}),
        }
    )
    settings = dev.settings.model_copy(
        update={
            "editor": editor.model_copy(
                update={"local_services": {**editor.local_services, "flux2-klein": local}}
            )
        }
    )
    resolved, source_sha256 = _tmp_project(dev, tmp_path, settings=settings)
    return resolved, {
        "route_id": FLUX_GLOBAL,
        "source_path": Path("runs/source.png"),
        "source_sha256": source_sha256,
        "output_directory": Path("runs/out"),
        "prompt": "Paint the mug cobalt blue.",
        "seed": SEED,
        "poll_milliseconds": 50,
    }


@pytest.mark.parametrize("fields", [("seed", "strength"), ("seed",)])
def test_the_real_plan_never_demands_a_strength_for_the_global_projection(
    dev: Any, tmp_path: Path, fields: tuple[str, ...]
) -> None:
    """D7: the native route needs ``strength`` on the shared listener; the projection strips it."""

    resolved, arguments = real_global_project(dev, tmp_path, fields)
    plan = plan_global_edit_qualification(resolved, **arguments)
    assert plan.local.images_edit is not None
    assert plan.local.images_edit.extension_fields == fields
    assert plan.probe.strength is None
    assert plan.probe.mask_encoding == "none" and plan.probe.concurrency == 1


def test_the_real_plan_refuses_a_strength_for_the_global_projection(
    dev: Any, tmp_path: Path
) -> None:
    resolved, arguments = real_global_project(dev, tmp_path, ("seed", "strength"))
    with pytest.raises(ImagesEditQualificationError, match="does not accept strength"):
        plan_images_edit_qualification(
            resolved,
            **_plan_inputs(arguments["source_sha256"], route_id=FLUX_GLOBAL, strength=0.37),
        )


def test_the_listener_evidence_is_exactly_what_the_listener_loads(
    dev: Any, project_tmp: Path
) -> None:
    binding, local = route(dev)
    capabilities = served_capabilities(binding)
    plan = _Plan(binding=binding, local=local, probe=None)
    document = listener_evidence_document(plan, capabilities)  # type: ignore[arg-type]
    assert set(document) == {
        "schema",
        "evidence_type",
        "identity",
        "configuration_sha256",
        "implementation_sha256",
        "deployment",
        "passed",
    }
    runs = project_tmp / "runs"
    runs.mkdir()
    data = json.dumps(document).encode()
    (runs / "global.json").write_bytes(data)
    policy = FluxGlobalEditSettings.model_validate(
        {
            **local.flux_global_edit.model_dump(mode="python"),
            "mode": "qualified",
            "evidence_path": "runs/global.json",
            "evidence_sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    identity = {
        "model": capabilities.model_id,
        "provider_id": capabilities.provider_id,
        "model_revision": capabilities.model_revision,
        "runtime_revision": capabilities.runtime_revision,
    }
    deployment = {
        "base_url": local.base_url,
        "gpu_ids": list(local.gpu_ids or ()),
        "dtype": local.dtype,
        "listener_sha256": generation_listener_digest(local),
        "runtime": served_runtime_identity(),
    }
    configuration = global_edit_listener_projection(local)
    assert (
        require_global_edit_evidence(
            project_tmp,
            policy,
            identity=identity,
            configuration=configuration,
            deployment=deployment,
        )
        == document
    )
    # Flipping the policy to `qualified` does not change the configuration it binds, and
    # another gpu topology or a different model revision invalidates the record.
    assert (
        global_edit_listener_projection(qualification_listener(local, "qualified")) == configuration
    )
    for bad in (
        {"deployment": {**deployment, "gpu_ids": [7]}},
        {"identity": {**identity, "model_revision": "other"}},
    ):
        with pytest.raises(ValueError, match="evidence invalid"):
            require_global_edit_evidence(
                project_tmp,
                policy,
                **{
                    "identity": identity,
                    "configuration": configuration,
                    "deployment": deployment,
                    **bad,
                },
            )


def test_the_route_summary_binds_identity_configuration_and_implementation(dev: Any) -> None:
    binding, local = route(dev)
    plan = _Plan(binding=binding, local=local, probe=None)
    summary = route_summary_document(
        plan,  # type: ignore[arg-type]
        report_sha256="a" * 64,
        route_evidence_sha256="b" * 64,
        listener_evidence_sha256="c" * 64,
    )
    assert (
        summary["route_id"] == FLUX_GLOBAL
        and summary["schema_version"] == driver.SUMMARY_SCHEMA_VERSION
    )
    assert summary["implementation_sha256"] == implementation_sha256(IMPLEMENTATION_FILES)
    assert (summary["report_sha256"], summary["route_evidence_sha256"]) == ("a" * 64, "b" * 64)
    other = route_summary_document(
        _Plan(
            binding=binding.model_copy(update={"request_timeout_seconds": 481.0}),
            local=local,
            probe=None,
        ),  # type: ignore[arg-type]
        report_sha256="a" * 64,
        route_evidence_sha256="b" * 64,
        listener_evidence_sha256="c" * 64,
    )
    assert other["binding_sha256"] != summary["binding_sha256"]
    assert other["configuration_sha256"] == summary["configuration_sha256"]
    assert LISTENER_EVIDENCE_NAME.endswith(".json")


def test_the_cli_reports_a_refused_plan_without_starting_anything(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code = main(
        [
            "--project-root",
            str(ROOT),
            "--config",
            "configs/dev.yaml",
            "--route-id",
            FLUX_GLOBAL,
            "--source",
            str(tmp_path / "missing.png"),
            "--source-sha256",
            "0" * 64,
            "--output-dir",
            str(tmp_path / "out"),
            "--prompt",
            "p",
            "--seed",
            "1",
            "--poll-milliseconds",
            "100",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "failed"

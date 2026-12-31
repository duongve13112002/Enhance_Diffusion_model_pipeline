"""WEBUI-S3 (R-267, decisions 1087 and 1088): an edit of the test page through the generation
pipeline, and the calls the confirmation quotes from the window share.

CPU only, nothing is sent. Labelled doubles: the HTTP service is a recorder and the runtime profile
loader hands back a prepared profile; every ledger is a new SQLite file under ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeWindowShareExhaustedError
from image_correction.claude_settings import ClaudeNamedEditCallDemand
from image_correction.e2e_job_evidence import EvidenceError, planned_case
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    RequestImage,
)
from image_correction.paths import ProjectPaths
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
from image_correction.test_ui.runs import ReferenceRef, SourceRef
from image_correction.test_ui.settings import ProfileSettings, load_ui_settings
from image_correction.vast_flow_profile import merge_overlay
from tests.unit.claude_fixtures import USD_CALL, paths, unrestricted_usd
from tests.unit.test_named_primary_window_755 import DIGEST, book, r6e_raw
from tests.unit.test_named_reference_verify_755 import COMPOSITION, _yaml, load, r6e_document
from tests.unit.test_ocr_provenance_cloud import ocr_config_fixture
from tests.unit.test_r3_e2e_generation_driver import _job, _State
from tests.unit.test_test_ui_app import (
    WindowReading,
    b64,
    picture,
    reference,
    served,
    settings_with,
)
from tests.unit.test_test_ui_core import pipeline_entry
from tests.unit.test_ui_named_window_755 import fake_paths, install_loader, serve_module
from tests.unit.window_share_support import SHARE, opened, shared

ROOT = Path(__file__).resolve().parents[2]
serve = serve_module()
driver = serve.load_driver()
PROMPT = "put the red hat on the woman"
FLOWS = ("generation", "edit", "generate_edit")
SOURCE, HAT, BAG = picture(shade=1), picture("JPEG", shade=2), picture(shade=3)
# Test-only calls of one edit (the profile of the round has other numbers).
EDIT_CALLS = {
    "planner": 3,
    "audit": 0,
    "verification": 0,
    "reader": 2,
    "prompt_enhancement_primary": 1,
    "reference_verify_primary": 2,
    "concept_select_primary": 0,
}


def paid(calls: Mapping[str, int] | int = 60, decision: str = "755") -> dict[str, Any]:
    value = dict.fromkeys(FLOWS, calls) if isinstance(calls, int) else dict(calls)
    return {"provider": "claude", "window_decision": decision, "calls_per_run": value}


def entry(**updates: Any) -> ProfileSettings:
    """A paid entry that sends its edits to the pipeline and its references to the cloud judge."""

    base = {
        "allow_cloud": True,
        "paid": paid(),
        "generator_id": "flux2-klein",
        "max_reference_images": 3,
        "reference_cloud_comparison": True,
        # Values of the generation stage: none may reach an edit.
        "images": 2,
        "seed": 5,
        "aspect_ratio": "1:1",
    }
    return ProfileSettings.model_validate(pipeline_entry(**(base | updates)))


def kit_submission(
    source: bytes, references: Sequence[tuple[bytes, str]], media: Sequence[str]
) -> tuple[GenerationSubmission, tuple[bytes, ...]]:
    """The edit request of the laptop round's kit (``kitfullon.prepare``, the edit branch)."""

    def image(data: bytes, media_type: str, label: str | None) -> RequestImage:
        return RequestImage(
            hashlib.sha256(data).hexdigest(),
            media_type,
            label,
            allow_cloud_comparison=label is not None,
        )

    submission = GenerationSubmission(
        prompt=PROMPT,
        n=1,
        generator_id="flux2-klein",
        allow_cloud=True,
        input_image=image(source, media[0], None),
        user_references=tuple(
            image(data, kind, label)
            for (data, label), kind in zip(references, media[1:], strict=True)
        ),
    )
    return submission, (source, *(data for data, _ in references))


class Recorder:
    """HTTP service double: records each submission and ends the job as ``failed``."""

    def __init__(self, record: dict[str, Any] | None = None, reason: str | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.record, self.reason = record or {}, reason
        self.closed = 0

    async def submit(self, **call: Any) -> Any:
        self.calls.append(call)
        return self._job(), True

    def _job(self) -> Any:
        return _job("job-1", _State.FAILED, self.record, self.reason)

    async def get(self, _actor: str, _job_id: str) -> Any:
        return self._job()

    async def candidate_bytes(self, *_: Any) -> Any:
        raise GenerationPipelineError("candidate_not_found", 404)

    deliverable_bytes = candidate_bytes

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture
def run_edit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """``DriverBackend`` on the real driver with ``Recorder`` as the running service."""

    root = tmp_path / "runs" / "test-ui"
    config = tmp_path / "configs" / "gen.yaml"
    config.parent.mkdir()
    config.write_text("{}", encoding="utf-8")
    backend = serve.DriverBackend(SimpleNamespace(), ProjectPaths(tmp_path), driver, root=root)
    settings = SimpleNamespace(
        generation_pipeline=SimpleNamespace(
            enabled=True,
            correction=SimpleNamespace(mode="after_generation", max_reference_images=3),
            admission=SimpleNamespace(default_allow_cloud=True),
        ),
        enabled_gemini_generators=lambda: {},
    )
    monkeypatch.setattr(
        backend, "_resolved", lambda *_: (SimpleNamespace(settings=settings), config)
    )
    monkeypatch.setattr(
        "image_correction.reviewed_authorizations.runtime_config_sha256", lambda _: "a" * 64
    )
    monkeypatch.setattr(driver, "environment_document", lambda *_, **__: {"python": "test"})
    monkeypatch.setattr(driver, "method_labels", lambda _: {})
    monkeypatch.setattr(driver, "vlm_arm_from_settings", lambda *_, **__: None)

    def use(service: Recorder) -> Any:
        async def start(*_: Any, **__: Any) -> Any:
            return service, None, {"mode": "double"}

        (root / "runs").mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(driver, "_start_http_service", start)
        return backend

    return use


def stored(tmp_path: Path, name: str, data: bytes) -> str:
    folder = tmp_path / "runs" / "test-ui" / "uploads" / "ui-1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return f"runs/test-ui/uploads/ui-1/{name}"


def inputs(tmp_path: Path) -> tuple[SourceRef, tuple[ReferenceRef, ...]]:
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    return SourceRef(stored(tmp_path, "source.png", SOURCE), digest(SOURCE), "image/png"), (
        ReferenceRef(stored(tmp_path, "reference-1.jpg", HAT), digest(HAT), "image/jpeg", "hat"),
        ReferenceRef(stored(tmp_path, "reference-2.png", BAG), digest(BAG), "image/png", "bag"),
    )


def edit(backend: Any, profile: ProfileSettings, tmp_path: Path, **updates: Any) -> Any:
    source, references = inputs(tmp_path)
    call = {
        "run_id": "ui-1",
        "case_id": "case-1",
        "prompt": PROMPT,
        "source": source,
        "references": references,
    }
    return asyncio.run(backend.edit(profile, **(call | updates)))


# --- the submission and its record ---------------------------------------------------------


def test_the_pipeline_edit_equals_the_round_kits_submission(run_edit: Any, tmp_path: Path) -> None:
    service = Recorder()
    outcome = edit(run_edit(service), entry(), tmp_path)
    (call,) = service.calls
    expected, data = kit_submission(
        SOURCE, [(HAT, "hat"), (BAG, "bag")], ["image/png", "image/jpeg", "image/png"]
    )
    assert call["submission"] == expected
    assert call["images"] == data
    assert not outcome.passed and service.closed == 1


def test_a_pipeline_edit_without_references_sends_the_source_only(
    run_edit: Any, tmp_path: Path
) -> None:
    service = Recorder()
    edit(run_edit(service), entry(), tmp_path, references=())
    (call,) = service.calls
    assert call["submission"].user_references is None and call["images"] == (SOURCE,)


def test_the_entry_decides_cloud_and_comparison(run_edit: Any, tmp_path: Path) -> None:
    service = Recorder()
    free = entry(allow_cloud=False, reference_cloud_comparison=False, paid=None)
    edit(run_edit(service), free, tmp_path)
    submission = service.calls[0]["submission"]
    assert submission.allow_cloud is False
    assert {item.allow_cloud_comparison for item in submission.user_references} == {False}


def test_a_generation_call_keeps_its_shape_and_carries_no_images(
    run_edit: Any, tmp_path: Path
) -> None:
    service = Recorder()
    backend = run_edit(service)
    asyncio.run(backend.generate(entry(), run_id="ui-g", case_id="case-1", prompt=PROMPT))
    (call,) = service.calls
    assert set(call) == {"actor_id", "idempotency_key", "submission"}
    assert (call["submission"].n, call["submission"].seed) == (2, 5)


def test_the_plan_record_names_the_sent_images_and_never_the_prompt(
    run_edit: Any, tmp_path: Path
) -> None:
    source, references = inputs(tmp_path)
    edit(run_edit(Recorder()), entry(), tmp_path)
    run = tmp_path / "runs" / "test-ui" / "runs" / "ui-1"
    record = json.loads((run / "plan.json").read_bytes())
    (case,) = record["plan"]["cases"]
    assert case["input_image"] == {
        "path": source.path,
        "sha256": source.sha256,
        "media_type": source.media_type,
    }
    assert [
        (item["path"], item["sha256"], item["label"], item["allow_cloud_comparison"])
        for item in case["user_references"]
    ] == [(item.path, item.sha256, item.label, True) for item in references]
    assert case["prompt_sha256"] == hashlib.sha256(PROMPT.encode()).hexdigest()
    for path in run.rglob("*.json"):
        assert PROMPT not in path.read_text(encoding="utf-8"), path.name
    planned = planned_case(record, "case-1", project_root=tmp_path)
    assert (planned.kind, planned.prompt_sha256) == ("generation", case["prompt_sha256"])
    for broken in (
        {"prompt_sha256": "x"},
        {"input_image": {**case["input_image"], "path": "../x.png"}},
        {"user_references": [{**case["user_references"][0], "sha256": None}]},
        {"user_references": None},
        {"prompt": PROMPT},
    ):
        plan = record["plan"] | {"cases": [case | broken]}
        with pytest.raises(EvidenceError):
            planned_case(record | {"plan": plan}, "case-1", project_root=tmp_path)


@pytest.mark.parametrize("choice", [None, True, False])
def test_the_restore_choice_reaches_the_submission_and_the_stored_plan(
    run_edit: Any, tmp_path: Path, choice: bool | None
) -> None:
    service = Recorder()
    edit(run_edit(service), entry(), tmp_path, keep_unchanged=choice)
    assert service.calls[0]["submission"].keep_unchanged is choice
    run = tmp_path / "runs" / "test-ui" / "runs" / "ui-1"
    record = json.loads((run / "plan.json").read_bytes())
    (case,) = record["plan"]["cases"]
    assert ("keep_unchanged" in case) is (choice is not None)
    assert case.get("keep_unchanged") is choice
    assert planned_case(record, "case-1", project_root=tmp_path).kind == "generation"


def test_only_an_image_case_may_state_a_boolean_restore_choice(tmp_path: Path) -> None:
    source, references = inputs(tmp_path)
    document = serve.pipeline_edit_plan_document(
        driver,
        entry(),
        case_id="case-1",
        prompt=PROMPT,
        output_root="runs/x",
        source=source,
        references=references,
        keep_unchanged=True,
    )
    assert driver.parse_plan(document).cases[0].keep_unchanged is True
    (case,) = document["cases"]
    for value in (None, 1, "on"):
        document["cases"] = [case | {"keep_unchanged": value}]
        with pytest.raises(driver.E2EError, match="plan_keep_unchanged_invalid"):
            driver.parse_plan(document)
    images = {"input_image", "user_references"}
    document["cases"] = [{key: value for key, value in case.items() if key not in images}]
    with pytest.raises(driver.E2EError, match="plan_case_keys_invalid"):
        driver.parse_plan(document)


def test_a_changed_upload_is_refused_before_anything_is_sent(run_edit: Any, tmp_path: Path) -> None:
    service = Recorder()
    source, references = inputs(tmp_path)
    changed = ReferenceRef(references[0].path, "0" * 64, "image/jpeg", "hat")
    outcome = edit(run_edit(service), entry(), tmp_path, source=source, references=(changed,))
    assert service.calls == []
    assert outcome.reason_codes == ("source_digest_mismatch",)


def test_an_edit_case_is_not_stopped_by_the_hosted_image_budget(
    run_edit: Any, tmp_path: Path
) -> None:
    # An input image is the one candidate: no hosted generator runs whatever ``allow_cloud`` says.
    service = Recorder()
    edit(run_edit(service), entry(success_budget=0), tmp_path)
    assert len(service.calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"input_image": None},
        {"input_image": {"path": "runs/a.png", "sha256": "a" * 64}},
        {"user_references": None},
        {"user_references": [{"path": "runs/a.png"}]},
        {"input_image": {"path": "runs/a.png", "sha256": "A" * 64, "media_type": "image/png"}},
        {"input_image": {"path": "runs/a.png", "sha256": "a" * 64, "media_type": "image/gif"}},
        {"input_image": {"path": "runs/a.png", "sha256": "a" * 64, "media_type": ["image/png"]}},
    ],
)
def test_a_malformed_image_case_is_refused(tmp_path: Path, change: dict[str, Any]) -> None:
    source, references = inputs(tmp_path)
    document = serve.pipeline_edit_plan_document(
        driver,
        entry(),
        case_id="case-1",
        prompt=PROMPT,
        output_root="runs/x",
        source=source,
        references=references,
    )
    assert len(driver.parse_plan(document).cases[0].user_references) == 2
    document["cases"][0].update(change)
    with pytest.raises(driver.E2EError, match="plan_request_image_invalid"):
        driver.parse_plan(document)


def test_a_plan_file_with_images_is_refused_on_the_command_line(tmp_path: Path) -> None:
    source, references = inputs(tmp_path)
    document = serve.pipeline_edit_plan_document(
        driver,
        entry(),
        case_id="case-1",
        prompt=PROMPT,
        output_root="runs/x",
        source=source,
        references=references,
    )
    path = tmp_path / "runs" / "plan.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(driver.E2EError, match="plan_request_images_unsupported"):
        driver.read_plan(ProjectPaths(tmp_path), path)


# --- the route in the page's own flow --------------------------------------------------------


@pytest.mark.parametrize("route", ["pipeline", "correction"])
def test_only_the_pipeline_route_takes_references(
    run_edit: Any, tmp_path: Path, route: str
) -> None:
    backend = run_edit(Recorder())
    chosen = entry() if route == "pipeline" else settings_with().profiles[0]
    assert chosen.edit_route == route
    assert backend.accepts_references(chosen) is (route == "pipeline")
    if route == "correction":
        with pytest.raises(serve.UiBackendError, match="references_not_supported"):
            edit(backend, chosen, tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["edit", "generate_edit"])
async def test_the_page_sends_the_edit_stage_of_both_flows_to_the_pipeline(
    run_edit: Any, tmp_path: Path, flow: str
) -> None:
    settings = settings_with().model_copy(update={"profiles": (entry(paid=None, **FREE),)})
    service = Recorder()
    own = {"image_base64": b64(SOURCE)} if flow == "edit" else {"edit_prompt": PROMPT}
    async with served(tmp_path, settings) as ui:
        # The generation stage is the page's own double; the edit stage runs the real driver.
        ui.backend.edit = run_edit(service).edit
        response = await ui.post(
            "/api/runs",
            {
                "flow": flow,
                "profile_id": settings.profiles[0].profile_id,
                "prompt": PROMPT if flow == "edit" else "a woman",
                "references": [reference(HAT, "hat")],
                **own,
            },
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        await ui.finish(run_id)
        stage = ui.manager.view(run_id)["stages"][-1]
        generated = ui.backend.image
    # The chained source is the delivered image of the generation stage, byte for byte.
    source = SOURCE if flow == "edit" else generated
    (call,) = service.calls
    submission = call["submission"]
    assert call["images"] == (source, HAT)
    assert submission.prompt == PROMPT
    assert submission.input_image.sha256 == hashlib.sha256(source).hexdigest()
    assert [item.label for item in submission.user_references] == ["hat"]
    assert (stage["kind"], stage["route"]) == ("edit", "pipeline")
    assert stage["details"]["source"] == "job_record"


FREE = {"allow_cloud": False, "reference_cloud_comparison": False}


def runtime(**updates: Any) -> SimpleNamespace:
    """The parts of a loaded runtime profile the readiness check reads (a labelled double)."""

    values: dict[str, Any] = {
        "generation_pipeline": SimpleNamespace(
            enabled=True,
            correction=SimpleNamespace(mode="after_generation", max_reference_images=3),
        ),
        "policy": SimpleNamespace(allow_cloud=True),
        "claude": None,
        "text_verification": None,
        "correction": None,
    }
    return SimpleNamespace(**(values | updates))


def status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: Any, chosen: ProfileSettings
) -> Any:
    (tmp_path / "runs" / "test-ui").mkdir(parents=True, exist_ok=True)
    backend = serve.DriverBackend(
        SimpleNamespace(), ProjectPaths(tmp_path), driver, root=tmp_path / "runs" / "test-ui"
    )
    config = tmp_path / "configs" / "web.yaml"
    monkeypatch.setattr(
        backend, "_resolved", lambda *_: (SimpleNamespace(settings=settings), config)
    )
    monkeypatch.setattr(
        "image_correction.generation_http_client.load_generation_http_client_settings",
        lambda *_: None,
    )
    monkeypatch.setattr(
        "image_correction.test_ui.paid_surfaces.runtime_paid_providers",
        lambda *_, **__: frozenset({"claude"}),
    )
    return backend.profile_status(chosen.model_copy(update={"flows": ("edit",)}))


def pipeline(mode: str | None = "after_generation", *, limit: int = 3, enabled: bool = True) -> Any:
    correction = None if mode is None else SimpleNamespace(mode=mode, max_reference_images=limit)
    return SimpleNamespace(enabled=enabled, correction=correction)


@pytest.mark.parametrize(
    ("block", "reason"),
    [
        (pipeline(), None),
        (None, "generation_pipeline_disabled"),
        (pipeline(enabled=False), "generation_pipeline_disabled"),
        (pipeline(None), "edit_needs_after_generation"),
        (pipeline("off"), "edit_needs_after_generation"),
        (pipeline(limit=2), "reference_limit_above_runtime"),
    ],
)
def test_the_pipeline_route_needs_a_pipeline_that_can_edit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, block: Any, reason: str | None
) -> None:
    found = status(monkeypatch, tmp_path, runtime(generation_pipeline=block), entry())
    assert found.reason == reason
    if reason is None:
        assert found.paid_providers == {"claude"}


@pytest.mark.parametrize("refusing", [(), ("sdxl-images-edit",)])
def test_a_pipeline_entry_reports_a_profile_that_refuses_the_restore_choice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, refusing: tuple[str, ...]
) -> None:
    settings = runtime(correction=SimpleNamespace(keep_unchanged_refusing_routes=refusing))
    found = status(monkeypatch, tmp_path, settings, entry())
    assert (found.reason, found.restore_choice_refused) == (None, bool(refusing))


# --- the Claude text reader of a profile with a share --------------------------------------------


def ocr_file(tmp_path: Path, owner_name: str) -> str:
    """A Claude OCR profile whose owner is ``configs/<owner_name>`` (tracked examples, edited)."""

    config, owner, ocr = ocr_config_fixture(tmp_path)
    (config / owner_name).write_text(yaml.safe_dump(owner), encoding="utf-8")
    ocr["ocr"]["cloud"]["claude_usd"]["owner_profile"] = f"configs/{owner_name}"
    (config / "ocr.yaml").write_text(yaml.safe_dump(ocr), encoding="utf-8")
    return "configs/ocr.yaml"


def claude_reader(*readers: str, share: bool = True) -> SimpleNamespace:
    window_share = SimpleNamespace(share_id=SHARE) if share else None
    return runtime(
        claude=SimpleNamespace(ledger=SimpleNamespace(window_share=window_share)),
        text_verification=SimpleNamespace(
            readers=[SimpleNamespace(reader_id=name) for name in readers]
        ),
    )


@pytest.mark.parametrize(
    ("owner_name", "reason"), [("web.yaml", None), ("round.yaml", "ocr_owner_other_profile")]
)
def test_the_claude_text_reader_must_book_through_the_web_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, owner_name: str, reason: str | None
) -> None:
    chosen = entry(ocr_service_profile=ocr_file(tmp_path, owner_name))
    assert status(monkeypatch, tmp_path, claude_reader("claude"), chosen).reason == reason


@pytest.mark.parametrize(
    ("settings", "file", "reason"),
    [
        (claude_reader("surya", "claude"), None, "ocr_owner_unknown"),
        (claude_reader("claude"), "configs/absent.yaml", "ocr_service_profile_invalid"),
        (claude_reader("claude", share=False), None, None),
        (claude_reader("surya"), None, None),
        (claude_reader("surya"), "configs/ocr.yaml", "ocr_service_profile_unused"),
        (claude_reader("claude", share=False), "configs/ocr.yaml", "ocr_service_profile_unused"),
    ],
)
def test_an_unknown_or_unused_text_reader_owner_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    settings: Any,
    file: str | None,
    reason: str | None,
) -> None:
    chosen = entry(ocr_service_profile=file)
    assert status(monkeypatch, tmp_path, settings, chosen).reason == reason


# --- the quote and the share ----------------------------------------------------------------------


class Share:
    """The web profile's named window with a share (``cap`` ``None``: without), on a new ledger.

    ``checks`` turns the Claude audit and verification on: ``role -> (calls of one edit, ceiling)``.
    ``mode`` is the pipeline's correction mode (``None``: as composed, off)."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        root: Path,
        *,
        cap: int | None,
        quoted: bool = True,
        checks: Mapping[str, tuple[int, int]] | None = None,
        mode: str | None = None,
        sam_ceiling: int = 0,
    ) -> None:
        checks = checks or {}
        calls = EDIT_CALLS | {role: count for role, (count, _) in checks.items()}
        demand = ClaudeNamedEditCallDemand.model_validate(calls) if quoted else None
        raw = r6e_raw()
        for role, (_, ceiling) in checks.items():
            raw["roles"][role]["enabled"] = True
            raw["ledger"]["role_limits"][role] = ceiling
        raw["ledger"]["named_escalation_role_limits"]["sam_concept"] = sam_ceiling
        raw["ledger"]["max_successful_calls"] += sam_ceiling + sum(c for _, c in checks.values())
        raw = shared(raw, max_calls=cap or 1, policy="refuse" if cap is None else "admit_in_share")
        if cap is None:
            del raw["ledger"]["window_share"]
            del raw["escalation"]["named_primary_roles"]["edit_call_demand"]
        self.config, self.ledger = opened(root, raw)
        grant = self.config.escalation.named_primary_roles
        settings = load(r6e_document())
        assert settings.claude is not None and grant is not None
        named = settings.claude.escalation.named_primary_roles
        assert named is not None
        budget = settings.claude.escalation.budget
        # The profile's credit names fixed months; these tests count calls, not dollars.
        usd = type(budget.usd).model_validate(unrestricted_usd(budget.usd.model_dump()))
        escalation = settings.claude.escalation.model_copy(
            update={
                "budget": budget.model_copy(update={"usd": usd}),
                "named_primary_roles": named.model_copy(
                    update={
                        "unregistered_prompts": grant.unregistered_prompts,
                        # The ledger fixture enables fewer roles than the composed profile.
                        "edit_call_demand": demand,
                    }
                ),
            }
        )
        claude = settings.claude.model_copy(
            update={
                "ledger": self.config.ledger,
                "escalation": escalation,
                "roles": self.config.roles,
            }
        )
        pipeline = settings.generation_pipeline
        assert pipeline is not None and pipeline.correction is not None
        if mode is not None:
            correction = pipeline.correction.model_copy(update={"mode": mode})
            pipeline = pipeline.model_copy(update={"correction": correction})
        self.settings = settings.model_copy(
            update={"claude": claude, "generation_pipeline": pipeline}
        )
        install_loader(monkeypatch, root, self.settings)
        self.read = serve.make_window_reader(None, fake_paths(root))
        self.gate = PaidGate(self.read, lifetime_seconds=30)

    def spend(self, count: int, role: Any = "planner") -> None:
        usd = self.config.escalation.budget.usd
        for index in range(count):
            self.ledger.reserve(f"other-{role}-{index}", DIGEST, role, usd, USD_CALL)

    def calls(self) -> dict[str, int]:
        return {flow: self.gate.quote(entry(), flow).calls for flow in FLOWS}


def test_the_edit_quote_is_the_profiles_own_and_the_flows_add_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=60)
    quotes = {flow: share.gate.quote(entry(), flow).calls for flow in FLOWS}
    assert quotes["edit"] == sum(EDIT_CALLS.values()) == 8
    assert quotes["generation"] > 0
    assert quotes["generate_edit"] == quotes["generation"] + quotes["edit"]
    # Reading for a quote books nothing, and every flow shows its figures.
    for flow in FLOWS:
        room = share.gate.quote(entry(), flow).room
        assert room is not None and (room.share_left, room.window_left) == (60, 285)


# One edit of the correction tests: two audits and three verifications, each role with a ceiling.
CHECKS = {"audit": (2, 4), "verification": (3, 9)}


def test_a_generation_that_can_be_corrected_quotes_the_correction_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every flow, ``after_generation`` off and on (review finding F1)."""

    off = Share(monkeypatch, tmp_path / "off", cap=60, checks=CHECKS, mode="off").calls()
    on = Share(monkeypatch, tmp_path / "on", cap=60, checks=CHECKS, mode="after_generation").calls()
    assert off["edit"] == on["edit"] == sum(EDIT_CALLS.values()) + 2 + 3
    assert off["generate_edit"] == off["generation"] + off["edit"]
    # The audit, verification and reader calls of one edit; it never plans or rewrites again.
    correction = 2 + 3 + EDIT_CALLS["reader"]
    assert on["generation"] == off["generation"] + correction
    assert on["generate_edit"] == off["generate_edit"] + correction


@pytest.mark.parametrize("role", ["audit", "verification"])
@pytest.mark.parametrize(("mode", "admitted"), [("after_generation", False), ("off", True)])
def test_a_spent_correction_role_refuses_a_generation_before_the_confirmation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, role: str, mode: str, admitted: bool
) -> None:
    share = Share(monkeypatch, tmp_path, cap=60, checks=CHECKS, mode=mode)
    calls, ceiling = CHECKS[role]
    share.spend(ceiling - calls, role)
    # Exactly the calls of one correction are left; the next call leaves one too few.
    assert share.gate.quote(entry(), "generation").calls > 0
    usd = share.config.escalation.budget.usd
    share.ledger.reserve("last", DIGEST, role, usd, USD_CALL)
    for flow in ("edit", "generate_edit") if admitted else FLOWS:
        with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
            share.gate.quote(entry(), flow)
    if admitted:
        assert share.gate.quote(entry(), "generation").calls > 0


def test_a_correction_whose_calls_no_value_states_is_not_granted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A named grant without ``edit_call_demand``, and an arm, which never states these calls."""

    share = Share(monkeypatch, tmp_path, cap=60, quoted=False, mode="after_generation")
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        share.gate.quote(entry(), "generation")
    claude = share.settings.claude
    assert claude is not None
    block = SimpleNamespace(declared=True, authorizing_decision="412")
    escalation = claude.escalation.model_copy(update={"primary_vlm_arm": block})
    arm = share.settings.model_copy(
        update={"claude": claude.model_copy(update={"escalation": escalation})}
    )
    leg = serve._claude_window_leg(
        SimpleNamespace(settings=arm, project_paths=ProjectPaths(tmp_path)),
        "generate",
        "412",
        catalog_calls=0,
        candidates=1,
        edit_rounds=None,
    )
    assert leg is None


def test_a_correction_that_books_no_claude_call_needs_no_statement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=60, quoted=False, mode="after_generation")
    claude = share.settings.claude
    assert claude is not None
    reader = claude.roles.reader.model_copy(update={"enabled": False})
    roles = claude.roles.model_copy(update={"reader": reader})
    silent = share.settings.model_copy(
        update={"claude": claude.model_copy(update={"roles": roles})}
    )
    assert serve._correction_calls(share.settings, None) is None
    assert serve._correction_calls(silent, None) == {}


def test_the_sam_concept_calls_of_a_correction_are_quoted_from_their_own_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plain = Share(monkeypatch, tmp_path / "plain", cap=60, mode="after_generation").calls()
    share = Share(monkeypatch, tmp_path / "sam", cap=60, mode="after_generation", sam_ceiling=5)
    # Double: a profile whose SAM count route turns a phrase into English with Claude, cap 2.
    monkeypatch.setattr(
        type(share.settings),
        "merged_claude_followup_roles",
        lambda _self, mode, *_: ({"sam_concept": 2} if mode == "edit" else {}, 0),
    )
    assert share.calls() == {
        "generation": plain["generation"] + 2,
        "edit": plain["edit"] + 2,
        "generate_edit": plain["generate_edit"] + 4,
    }


def test_a_registered_edit_quotes_the_audits_of_its_slot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=60, checks=CHECKS)
    slot = SimpleNamespace(planner=1, audit=2, readers={"image_reader": 1}, verification=1)
    edit = SimpleNamespace(authorizing_decision="799", slots=(slot,))
    settings = share.settings.model_copy(update={"named_edit_verification": edit})
    leg = serve._claude_window_leg(
        SimpleNamespace(settings=settings, project_paths=ProjectPaths(tmp_path)),
        "edit",
        "799",
        catalog_calls=0,
        candidates=None,
        edit_rounds=1,
    )
    assert leg.calls == 5
    assert {item.key[-1]: item.demand for item in leg.capacities}["audit"] == 2


@pytest.mark.asyncio
async def test_a_pipeline_entry_without_a_share_shows_no_share_figure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A round-style profile stays accepted (review finding F3); the window and roles decide."""

    share = Share(monkeypatch, tmp_path, cap=None, mode="after_generation")
    settings = settings_with().model_copy(update={"profiles": (entry(),)})
    async with served(tmp_path, settings, WindowReading(0, 1, frozenset())) as ui:
        ui.manager._gate._reader = share.read
        for flow in FLOWS:
            body = {"profile_id": entry().profile_id, "flow": flow}
            answer = await ui.post("/api/paid-gate", body)
            assert answer.status_code == 200
            shown = answer.json()["window"]
            assert (shown["share_left"], shown["share_cap"]) == (None, None)
            assert (shown["window_left"], shown["window_cap"]) == (285, 285)
        page = (await ui.client.get("/")).text
        assert 'const share = room.share_cap === null ? "" :' in page


def test_without_a_share_a_correction_still_needs_its_calls_stated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=None, quoted=False, mode="after_generation")
    for flow in ("generation", "generate_edit"):
        with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
            share.gate.quote(entry(), flow)


def documented_call_demand() -> dict[str, int]:
    """The ``edit_call_demand`` example of the start recipe; the catalog comment shows the same."""

    recipe = (ROOT / "scripts/r3_e2e/README.md").read_text(encoding="utf-8")
    (block,) = re.findall(r"^ +edit_call_demand: (\{.*\})$", recipe, re.MULTILINE)
    demand: dict[str, int] = yaml.safe_load(block)
    catalog = (ROOT / "configs/evaluation/r3-test-ui.example.yaml").read_text(encoding="utf-8")
    (rows,) = re.findall(r"^# +edit_call_demand:\n((?:# {11}\w+: \d+\n)+)", catalog, re.MULTILINE)
    assert yaml.safe_load(rows.replace("#", " ")) == demand
    return demand


@pytest.mark.parametrize("stated", [False, True])
def test_the_shipped_haiku_entry_runs_once_its_profile_states_the_correction_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stated: bool
) -> None:
    """``haiku-primary-arm`` on the profile its start recipe composes, from tracked files only."""

    document = _yaml("configs/evaluation/r3-gen-8gb-correction.example.yaml")
    for name in (*COMPOSITION[1:], "configs/overlays/c11-haiku-laptop-3-gen.example.yaml"):
        merge_overlay(document, _yaml(name))
        if name.endswith("demo-8gb-store-reader.yaml"):
            # As in ``r6e_document``: this raise belongs to the decision-649 window.
            document["claude"]["ledger"].pop("role_ceiling_raise", None)
    if stated:
        grant = document["claude"]["escalation"]["named_primary_roles"]
        grant["edit_call_demand"] = documented_call_demand()
    settings = load(document)
    claude, pipeline = settings.claude, settings.generation_pipeline
    assert claude is not None and pipeline is not None and pipeline.correction is not None
    assert pipeline.correction.mode == "after_generation"
    budget = claude.escalation.budget
    usd = type(budget.usd).model_validate(unrestricted_usd(budget.usd.model_dump()))
    # Fixture steps only: no closed predecessor file under tmp_path and no month-bound credit.
    ledger = claude.ledger.model_copy(
        update={"predecessor_window": None, "budget_binding_migration_from_sha256": None}
    )
    escalation = claude.escalation.model_copy(
        update={"budget": budget.model_copy(update={"usd": usd})}
    )
    claude = claude.model_copy(update={"ledger": ledger, "escalation": escalation})
    ClaudeCallLedger(paths(tmp_path), ledger)
    install_loader(monkeypatch, tmp_path, settings.model_copy(update={"claude": claude}))
    catalog = load_ui_settings(ProjectPaths(ROOT), "configs/evaluation/r3-test-ui.example.yaml")
    (shipped,) = [row for row in catalog.profiles if row.profile_id == "haiku-primary-arm"]
    gate = PaidGate(serve.make_window_reader(None, fake_paths(tmp_path)), lifetime_seconds=30)
    if stated:
        # 11 calls of the generation, then 2 verifications and 2 readings of its correction.
        assert gate.quote(shipped, "generation").calls == 15
        return
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        gate.quote(shipped, "generation")


@pytest.mark.asyncio
async def test_the_page_says_that_text_reader_calls_are_not_in_the_figure(tmp_path: Path) -> None:
    reads = entry(profile_id="reads", ocr_service_profile="configs/ocr.yaml")
    settings = settings_with().model_copy(update={"profiles": (reads, entry())})
    async with served(tmp_path, settings, WindowReading(0, 1, frozenset())) as ui:
        listed = (await ui.client.get("/api/profiles")).json()["profiles"]
        assert [item["paid"]["text_reader_calls_unquoted"] for item in listed] == [True, False]
        page = (await ui.client.get("/")).text
        assert "paid.text_reader_calls_unquoted" in page
        assert "Calls of the Claude text reader are not in this figure" in page
        assert "the web UI share counts and caps them" in page


def test_the_confirmation_shows_share_window_and_smallest_role(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=20)
    share.spend(4)
    quote = share.gate.quote(entry(), "edit")
    room = quote.room
    assert room is not None
    assert (room.share_left, room.share_cap) == (16, 20)
    assert (room.window_left, room.window_cap) == (281, 285)
    assert (room.smallest_role, room.smallest_role_left) == ("prompt_enhancement_primary", 40)


@pytest.mark.parametrize(("spent", "admitted"), [(12, True), (13, False)])
def test_a_share_that_cannot_cover_the_quote_refuses_before_the_confirmation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, spent: int, admitted: bool
) -> None:
    share = Share(monkeypatch, tmp_path, cap=20)
    share.spend(spent)
    if admitted:
        assert share.gate.quote(entry(), "edit").calls == 8
        return
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        share.gate.quote(entry(), "edit")


def test_two_confirmed_runs_cannot_hold_the_same_share(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gate = Share(monkeypatch, tmp_path, cap=15).gate
    token = gate.quote(entry(), "edit").token
    gate.reserve(entry(), token, "ui-1", "edit")
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate.quote(entry(), "edit")
    gate.release(entry().profile_id, "ui-1")
    assert gate.quote(entry(), "edit").calls == 8


@pytest.mark.parametrize(("limit", "admitted"), [(8, True), (7, False)])
def test_a_quote_above_the_flows_own_calls_per_run_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, limit: int, admitted: bool
) -> None:
    gate = Share(monkeypatch, tmp_path, cap=60).gate
    chosen = entry(paid=paid({"generation": 60, "edit": limit, "generate_edit": 60}))
    # The generation value is another flow's: it never lends room to an edit.
    assert gate.quote(chosen, "generation").calls > 0
    if admitted:
        assert gate.quote(chosen, "edit").calls == 8
        return
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate.quote(chosen, "edit")


def test_an_edit_of_another_decision_or_without_a_quote_is_not_granted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=60)
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        share.gate.quote(entry(paid=paid(decision="798")), "edit")
    # A grant that refuses unregistered prompts may state no edit quote.
    quiet = Share(monkeypatch, tmp_path / "quiet", cap=60, quoted=False)
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        quiet.gate.quote(entry(), "edit")
    assert quiet.gate.quote(entry(), "generation").calls > 0


@pytest.mark.asyncio
async def test_the_gate_route_returns_the_figures_the_page_shows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    share = Share(monkeypatch, tmp_path, cap=20)
    settings = settings_with().model_copy(update={"profiles": (entry(),)})
    async with served(tmp_path, settings, WindowReading(0, 1, frozenset())) as ui:
        ui.manager._gate._reader = share.read
        body = {"profile_id": entry().profile_id, "flow": "edit"}
        answer = await ui.post("/api/paid-gate", body)
        assert answer.status_code == 200
        shown = answer.json()
        assert shown["calls"] == 8
        assert shown["window"] == {
            "window_left": 285,
            "window_cap": 285,
            "share_left": 20,
            "share_cap": 20,
            "smallest_role": "prompt_enhancement_primary",
            "smallest_role_left": 40,
        }
        (listed,) = (await ui.client.get("/api/profiles")).json()["profiles"]
        assert listed["paid"]["calls_per_run"] == dict.fromkeys(FLOWS, 60)
        share.spend(13)
        refused = await ui.post("/api/paid-gate", body)
        assert (refused.status_code, refused.json()["error"]) == (403, "paid_allowance_too_low")


def test_a_share_filled_after_the_confirmation_ends_the_run_with_its_own_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_edit: Any
) -> None:
    config, ledger = opened(tmp_path, shared(r6e_raw(), max_calls=5))
    for index in range(5):
        book(config, ledger, f"other-{index}", "planner")
    refusals: list[str] = []

    class FullShare(Recorder):
        """Service double: the planner's reservation meets the real, full share."""

        async def submit(self, **call: Any) -> Any:
            with pytest.raises(ClaudeWindowShareExhaustedError):
                book(config, ledger, "mine", "planner")
            refusals.append("refused")
            return await super().submit(**call)

    # What the pipeline records for a planner call the budget refused (``planner_attribution``).
    attribution = {"planner_provider": "none", "untrusted_reason": "claude_budget_exhausted"}
    service = FullShare({"planner_attribution": attribution}, "planner_unavailable")
    outcome = edit(run_edit(service), entry(), tmp_path)
    assert refusals == ["refused"]
    assert not outcome.passed and outcome.final_path is None
    assert outcome.reason_codes == ("planner_unavailable", "claude_budget_exhausted")
    # No call was booked for the refused run.
    assert isinstance(ledger, ClaudeCallLedger)
    with pytest.raises(ClaudeWindowShareExhaustedError):
        book(config, ledger, "again", "planner")


def test_a_correction_entry_keeps_the_reasons_it_always_had(run_edit: Any, tmp_path: Path) -> None:
    backend = run_edit(Recorder())
    case = tmp_path / "runs" / "test-ui" / "runs" / "ui-1" / "case-1"
    case.mkdir(parents=True)
    row = {"status": "failed", "reason_code": "planner_unavailable"}
    (case / "terminal.json").write_text(json.dumps(row), encoding="utf-8")
    assert backend._outcome("ui-1", "case-1", 1).reason_codes == ()

"""CPU-only generation count regressions. No network client or real image."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import count_qualification as edit
from image_correction import generation_count_reader as gen
from image_correction.audit_plan import RequirementStatus
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.claude_visual_transport import claude_evaluation_verification_id
from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationCountSettings,
    RuntimeSettings,
)
from image_correction.editor_contracts import ImageMediaType, ImageRole
from image_correction.observation_verify import GEN_SCOPED_REVISION
from image_correction.paths import ProjectPaths
from image_correction.verification_contracts import VerificationEvidenceSource
from image_correction.visual_verifier import (
    generation_prompt_sha256,
    generation_references_sha256,
    generation_requirements_sha256,
    generation_row_label,
    scoped_text,
)
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_count_observation import _generation_request
from tests.unit.test_language_fields_carriers import (
    _without_language_fields,
    covered_reply,
)
from tests.unit.test_language_fields_carriers import candidate as language_candidate
from tests.unit.test_named_generation_verifier import MANIFEST, raw_profile
from tests.unit.test_named_generation_verifier import rows as ledger_rows


def qualification() -> dict[str, object]:
    return {
        "set_sha256": "a" * 64,
        "report_path": None,
        "report_sha256": None,
        "min_cases": 20,
        "max_false_attestations": 0,
        "min_attested_positive_rate": 0.8,
        "confidence": 0.95,
        "max_image_pixels": 16777216,
        "max_image_bytes": 16777216,
    }


def generation_profile() -> dict[str, Any]:
    return {
        "route": "claude",
        "use": "qualify_only",
        "qualification": qualification(),
        "projection": None,
        "inline_qualification": None,
    }


def picture(scope: str = "main_subject") -> gen.Picture:
    return gen.Picture.model_validate(
        {
            "case_id": "birds",
            "origin": "cpu",
            "scope": scope,
            "language": "en",
            "true_total": 2,
            "image": "runs/fixture.png",
            "sha256": "1" * 64,
            "claims": [
                {"text": f"{n} cups", "noun_quote": "cups", "kind": "total", "expected_total": n}
                for n in (1, 2, 3)
            ],
        }
    )


def test_generation_reader_identity_and_scope_probe() -> None:

    raw = raw_profile()
    raw["count_verification"]["generation"] = generation_profile()
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    settings = RuntimeSettings.model_validate(raw)
    renderer = gen._renderer(settings, ProjectPaths(Path(__file__).resolve().parents[2]))
    assert len(gen._identity(settings, renderer)) == len("0" * 64)


def test_scoped_request() -> None:
    image = edit._payload(edit._probe_png(0), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1)
    for scope in ("main_subject", "whole_scene"):
        case = picture(scope)
        labels = set()
        for label in case.claims:
            request = gen._request(case, label, image, ("claude", "planner"), "job")
            labels.add(generation_row_label(request.requirements[-1]))
        assert labels == {f'count: "cups" [scope={scope}]'}


@given(st.text().filter(lambda x: x not in ("main_subject", "whole_scene")))
def test_scope_cannot_inject_text(value: str) -> None:
    with pytest.raises(ValidationError):
        picture(value)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("min_cases", False),
        ("max_false_attestations", -1),
        ("min_attested_positive_rate", 0.0),
        ("confidence", 1.0),
        ("report_path", "../elsewhere"),
        ("report_sha256", "x"),
        ("set_sha256", "q" * 64),
        ("max_image_pixels", 0),
        ("max_image_bytes", -1),
    ],
)
def test_config_rejects(key: str, bad: object) -> None:
    inputs = qualification()
    settings = generation_profile() | {"qualification": inputs}
    GenerationCountSettings.model_validate(settings)
    inputs[key] = bad
    with pytest.raises(ValueError):
        GenerationCountSettings.model_validate(settings)
    del inputs[key]
    with pytest.raises(ValueError):
        GenerationCountSettings.model_validate(settings)


def test_select_named_reader() -> None:
    raw = raw_profile()
    raw["count_verification"]["generation"] = generation_profile()
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    settings = RuntimeSettings.model_validate(raw)
    assert gen.selection(settings).route == settings.generation_verification.provider_id
    raw["count_verification"]["generation"]["route"] = "vlm"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key", ["route", "use", "qualification", "projection", "inline_qualification"]
)
def test_flow_fields_are_required(key: str) -> None:
    values = generation_profile()
    del values[key]
    with pytest.raises(ValidationError) as error:
        GenerationCountSettings.model_validate(values)
    assert [(item["loc"], item["type"]) for item in error.value.errors()] == [((key,), "missing")]


def test_generation_profile_round_trips_explicit_nulls() -> None:
    raw = raw_profile()
    raw["count_verification"]["generation"] = generation_profile()
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    settings = RuntimeSettings.model_validate(raw)
    dumped = settings.model_dump(mode="json")["count_verification"]["generation"]
    assert dumped["projection"] is None
    assert dumped["inline_qualification"] is None
    assert GenerationCountSettings.model_validate(dumped) == gen.selection(settings)


def test_flow_uses_separate_proof() -> None:
    raw = raw_profile()
    block = raw["count_verification"]
    del block["generation"]
    with pytest.raises(ValueError, match="generation"):
        RuntimeSettings.model_validate(raw)
    for key in ("use", "route"):
        with pytest.raises(ValueError):
            GenerationCountSettings.model_validate(generation_profile() | {key: "unsupported"})
    for mode in ("qualify_only", "attest"):
        for path, checksum in ((None, "a" * 64), ("runs/reader.json", None)):
            with pytest.raises(ValueError):
                GenerationCountSettings.model_validate(
                    generation_profile()
                    | {
                        "use": mode,
                        "qualification": qualification()
                        | {"report_path": path, "report_sha256": checksum},
                    }
                )


def test_generation_digest_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    from importlib import import_module

    main = import_module("scripts.count_verifier_qualification").main

    pictures, _, _ = trials()
    path = tmp_path / "runs" / "labels.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(pictures.model_dump_json(), encoding="utf-8")
    assert (
        main(["generation-digest", "--project-root", str(tmp_path), "--set", "runs/labels.json"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["set_sha256"] == pictures.digest()
    with pytest.raises(ValueError):
        gen.PictureSet.model_validate(pictures.model_dump() | {"flow": "edit"})
    with pytest.raises(ValueError):
        gen.PictureSet.model_validate(pictures.model_dump() | {"cases": pictures.cases * 2})


def trials() -> tuple[gen.PictureSet, tuple[gen.Result, ...], RuntimeSettings]:
    from image_correction.count_observation import CountBound, CountObservation, compare_observation
    from image_correction.verification_contracts import verification_relation
    from image_correction.visual_verifier import GenerationVerificationProvenance

    raw = raw_profile()
    raw["count_verification"]["generation"] = generation_profile()
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    settings = RuntimeSettings.model_validate(raw)
    source = gen._renderer(settings, ProjectPaths(ROOT))
    image = edit._payload(edit._probe_png(0), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1)
    item = picture().model_copy(update={"sha256": image.descriptor.sha256})
    pictures = gen.PictureSet(
        schema_version="generation-count-set/1", flow="generation", set_id="probe", cases=(item,)
    )
    rows = []
    for job, case, label in gen._trials(pictures):
        request = gen._request(case, label, image, gen._planner(settings), job)
        call = source.build_generation_call(request)
        planner = gen._planner(settings)
        selected = settings.generation_verification
        evidence = GenerationVerificationProvenance(
            independence_scope=selected.independence_scope,
            relation=verification_relation(*planner, selected.provider_id, selected.model_id),
            request_id=request.request_id,
            verifier_provider_id=selected.provider_id,
            verifier_model_id=selected.model_id,
            verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
            planner_provider_id=planner[0],
            planner_model_id=planner[1],
            evidence_source=VerificationEvidenceSource.LIVE_SERVICE,
            prompt_revision=GEN_SCOPED_REVISION,
            prompt_sha256=call.prompt_sha256,
            ledger_sha256=request.ledger_sha256,
            candidate_sha256=image.descriptor.sha256,
            requirements_sha256=generation_requirements_sha256(
                (r.requirement_id, r.kind.value, scoped_text(r.text, r.count_scope))
                for r in request.requirements
            ),
            original_prompt_sha256=generation_prompt_sha256(request.original_prompt),
            references_sha256=generation_references_sha256(()),
        )
        gen._bindings(request, call, evidence, settings)
        needed = label.expected_total
        direction, delta = compare_observation(CountBound.EXACT, needed, case.true_total)
        observation = CountObservation(
            form=CountBound.EXACT,
            requested=needed,
            observed=case.true_total,
            typed=True,
            direction=direction,
            delta=delta,
        )
        rows.append(
            gen.Result(
                request_id=request.request_id,
                candidate_sha256=case.sha256,
                prompt_sha256=call.prompt_sha256,
                scope=case.scope,
                target=needed,
                status=RequirementStatus.SATISFIED
                if case.true_total == needed
                else RequirementStatus.VIOLATED,
                observation=observation,
                reservation_id=claude_evaluation_verification_id(request.request_id),
                elapsed=0.0,
                provenance=evidence,
            )
        )
    return pictures, tuple(rows), settings


def test_score_and_admit() -> None:
    pictures, rows, settings = trials()
    thresholds = edit.thresholds_of(gen.selection(settings).qualification)
    assert not gen.score(pictures, rows, thresholds).passed
    assert not gen.score(pictures, rows, thresholds.model_copy(update={"min_cases": 2})).passed
    assert gen.score(pictures, rows, thresholds.model_copy(update={"min_cases": 1})).passed
    with pytest.raises(ValueError):
        gen.score(pictures, rows[::-1], thresholds)
    with pytest.raises(ValueError):
        gen.score(pictures, (rows[0], rows[0], rows[2]), thresholds)
    proof = rows[1].provenance
    gate = gen.QualifiedGenerationRoute(
        "a" * 64,
        "b" * 64,
        "claude",
        proof.verifier_provider_id,
        proof.verifier_model_id,
        gen._planner(settings),
        frozenset({("main_subject", frozenset({"en"}), 2)}),
        "generation",
    )
    reading = gen.MeasuredReading("main_subject", 2, 2, "2 cups", ("cups",), ("en",))
    assert gate.admits(proof, (reading,))
    assert not gate.admits(proof, (replace(reading, scope="unresolved"),))
    assert not gate.admits(proof, (replace(reading, entities=()),))
    assert not gate.admits(proof, (replace(reading, required=True),))
    assert not gate.admits(proof, (reading, reading))
    for key, value in (
        ("scope", "whole_scene"),
        ("scope", None),
        ("required", 1),
        ("observed", 1),
        ("languages", ("vi",)),
    ):
        changed: dict[str, Any] = {key: value}
        assert not gate.admits(proof, (replace(reading, **changed),))
    assert not gate.reader_admits("claude", proof, "relative")
    assert not gate.reader_admits("vlm", proof, "total")
    forged: Any = "edit"
    assert not replace(gate, flow=forged).admits(proof, (reading,))
    for key, value in (
        ("prompt_revision", "GEN_OBSERVATION_VERIFY_V05"),
        ("verifier_model_id", "other"),
        ("planner_model_id", "other"),
        ("references_sha256", "a" * 64),
    ):
        assert not gate.admits(proof.model_copy(update={key: value}), (reading,))


def test_report_rebind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pictures, rows, settings = trials()
    renderer = gen._renderer(settings, ProjectPaths(ROOT))
    selected = gen.selection(settings)
    thresholds = edit.thresholds_of(selected.qualification).model_copy(update={"min_cases": 1})
    assert settings.claude is not None
    report = gen.GenerationReport(
        schema_version="generation-count-qualification/1",
        flow="generation",
        count_set=pictures,
        set_sha256=pictures.digest(),
        route_sha256=gen._identity(settings, renderer),
        thresholds=thresholds,
        share_id="fixture",
        reader_window=str(settings.claude.ledger.reader_window),
        model=settings.generation_verification.model_id,
        provider=selected.route,
        rows=rows,
        summary=gen.score(pictures, rows, thresholds),
    )
    assert gen.GenerationReport.model_validate_json(report.model_dump_json()) == report
    with pytest.raises(ValueError):
        gen.GenerationReport.model_validate(report.model_dump() | {"flow": "edit"})
    with pytest.raises(ValueError):
        gen.GenerationReport.model_validate(
            report.model_dump() | {"summary": report.summary.model_copy(update={"passed": False})}
        )
    image = edit._payload(edit._probe_png(0), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1)
    monkeypatch.setattr(gen, "_image", lambda *_, profile=None: image)
    monkeypatch.setattr(gen, "_renderer", lambda *_: renderer)
    paths = ProjectPaths(tmp_path)
    (tmp_path / "runs").mkdir(exist_ok=True)

    def pinned(item: gen.GenerationReport, filename: str) -> RuntimeSettings:
        raw = raw_profile()
        profile = qualification()
        profile.update(
            set_sha256=pictures.digest(),
            min_cases=1,
            report_path="runs/" + filename,
            report_sha256=edit.write_report(item, tmp_path / "runs" / filename),
        )
        raw["count_verification"]["generation"] = generation_profile() | {
            "use": "attest",
            "qualification": profile,
        }
        raw["requirement_planner"]["language_fields"]["mode"] = "required"
        return RuntimeSettings.model_validate(raw)

    active = pinned(report, "reader.json")
    assert gen.verified_generation_route(active, paths).cells == {
        ("main_subject", frozenset({"en"}), 2)
    }
    stale = report.model_copy(update={"route_sha256": "b" * 64})
    with pytest.raises(ValueError, match="stale"):
        gen.verified_generation_route(pinned(stale, "stale.json"), paths)
    changed = rows[0].model_copy(update={"prompt_sha256": "b" * 64})
    with pytest.raises(ValueError, match="binding"):
        gen.verified_generation_route(
            pinned(report.model_copy(update={"rows": (changed, *rows[1:])}), "tamper.json"), paths
        )


def test_capacity(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import claude_call_ledger

    raw = raw_profile(limit=6)

    from tests.unit.window_share_support import shared

    raw["claude"] = shared(raw["claude"], max_calls=6)
    raw["generation_pipeline"]["named_claude_verification"]["transport_error_retries"] = 0
    profile = RuntimeSettings.model_validate(raw)
    context: Any = SimpleNamespace(settings=profile, project_paths=ProjectPaths(ROOT))
    key = ("evaluation", "verification")
    snapshot = SimpleNamespace(
        share_remaining=3,
        window_remaining=3,
        role_ceilings={key: 3},
        role_spend={},
        evaluation_error_stop=False,
    )
    monkeypatch.setattr(claude_call_ledger, "read_capacity_snapshot", lambda *_: snapshot)
    gen.require_capacity(context, 3)
    for change in (
        {"share_remaining": 2},
        {"window_remaining": 2},
        {"role_spend": {key: 1}},
        {"evaluation_error_stop": True},
    ):
        with monkeypatch.context() as patch:
            changed = SimpleNamespace(**(vars(snapshot) | change))
            patch.setattr(
                claude_call_ledger, "read_capacity_snapshot", lambda *_, current=changed: current
            )
            with pytest.raises(ValueError, match="cannot fit"):
                gen.require_capacity(context, 3)


@given(st.sampled_from(["main_subject", "whole_scene"]), st.permutations([0, 1, 2]))
def test_set_binding(scope: str, order: list[int]) -> None:
    case = picture(scope)
    values = case.model_dump(mode="json")
    values["claims"] = [values["claims"][index] for index in order]
    checked = gen.Picture.model_validate(values)
    assert checked.scope == scope
    assert gen.Picture.model_validate_json(checked.model_dump_json()) == checked
    with pytest.raises(ValueError):
        gen.Picture.model_validate(values | {"claims": values["claims"][:-1]})


def test_wire_revision() -> None:
    from image_correction.requirement_ledger import PlannerAttemptKind
    from image_correction.requirement_planner import (
        render_requirement_planner_prompt,
    )
    from tests.unit.test_requirement_planner import invocation

    work = invocation(raw="two cups")
    args: dict[str, Any] = {
        "include_source_image": False,
        "attempt": PlannerAttemptKind.NORMAL,
        "previous_content": None,
        "feedback": (),
        "language_fields": True,
        "count_noun": True,
        "relation": True,
    }
    before = render_requirement_planner_prompt(work, **args)
    after = render_requirement_planner_prompt(work, scoped_generation=True, **args)
    assert "count_scope" not in str(before.response_schema)
    assert after.prompt_revision.endswith("_GEN_SCOPE_V01")
    for branch in after.response_schema["properties"]["requirements"]["items"]["anyOf"]:
        assert "count_scope" in branch["required"]
        assert set(branch["properties"]["count_scope"]["enum"]) == {
            "main_subject",
            "whole_scene",
            "unresolved",
            "inapplicable",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["main_subject", "whole_scene", "unresolved"])
async def test_checked_scope(scope: Any) -> None:
    from tests.support.field_readings import total_reading
    from tests.unit.generation_acceptance_doubles import (
        ScriptedTransport,
        count_ledger,
        real_verifier,
    )

    prompt, ledger = count_ledger(
        "5 horses",
        (("entity", "horses"), ("count", "5 horses")),
        readings={1: replace(total_reading(5), noun="horses", scope=scope)},
        tags=("en",),
    )
    request = _generation_request((prompt, ledger))
    index = next(i for i, item in enumerate(request.requirements) if item.kind.value == "count")
    assert request.requirements[index].count_scope == scope
    transport = ScriptedTransport(counts={f"r{index}": {"counted": 5}})
    result = await real_verifier(transport).verify_generation_live(request)
    assert result.provenance.prompt_revision == GEN_SCOPED_REVISION
    from image_correction.generation_acceptance import (
        GenerationCountGate,
        _count_row_attested,
        _count_row_wrong,
        ledger_requirements_sha256,
    )
    from image_correction.generation_count_reader import QualifiedGenerationRoute

    reading_proof = result.provenance
    assert reading_proof.requirements_sha256 == ledger_requirements_sha256(ledger)
    proof = reading_proof.model_copy(
        update={
            "verifier_provider_id": "claude",
            "verifier_runtime_revision": CLAUDE_RUNTIME_REVISION,
            "evidence_source": VerificationEvidenceSource.LIVE_SERVICE,
        }
    )
    gate = GenerationCountGate(
        enforcement="qualified_route",
        route="claude",
        qualification=QualifiedGenerationRoute(
            "a" * 64,
            "b" * 64,
            "claude",
            proof.verifier_provider_id,
            proof.verifier_model_id,
            (proof.planner_provider_id, proof.planner_model_id),
            frozenset(
                {("main_subject", frozenset({"en"}), 5), ("main_subject", frozenset({"en"}), 4)}
            ),
            "generation",
        ),
        primary_claude_arm=True,
        attesting_providers=("claude",),
    )
    count_id = request.requirements[index].requirement_id
    observation = result.payload.checks[index].count
    assert _count_row_attested(gate, ledger, count_id, observation, proof) == (
        scope == "main_subject"
    )
    from image_correction.count_observation import CountBound, CountObservation, compare_observation

    direction, delta = compare_observation(CountBound.EXACT, 5, 4)
    wrong = CountObservation(
        form=CountBound.EXACT, requested=5, observed=4, typed=True, direction=direction, delta=delta
    )
    assert _count_row_wrong(gate, ledger, count_id, wrong, proof) == (
        (4, 5) if scope == "main_subject" else None
    )
    assert any(
        c.status is RequirementStatus.SATISFIED
        for i, c in enumerate(result.payload.checks)
        if i != index
    )
    check = result.payload.checks[index]
    if scope == "unresolved":
        assert check.status is RequirementStatus.UNVERIFIABLE
    else:
        assert check.status is RequirementStatus.SATISFIED


@pytest.mark.asyncio
@pytest.mark.parametrize("projection", [False, True], ids=["inline", "projection"])
async def test_scripted_qualification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projection: bool
) -> None:
    """Real binding, entry points and SQLite reservations with a scripted local client."""
    import base64
    import hashlib
    import shutil

    from image_correction import claude_runtime
    from image_correction.claude_arm_manifest import named_primary_manifest_document
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.visual_verifier import GenerationVerificationRequest
    from tests.support.count_wire import typed_count_fields
    from tests.support.generation_verifier_doubles import claude_reply
    from tests.unit.claude_fixtures import client
    from tests.unit.test_claude_escalation import ScriptedClaude
    from tests.unit.window_share_support import shared

    pictures, _, _ = trials()
    raw = raw_profile(limit=6)
    raw["generation_pipeline"]["named_claude_verification"]["transport_error_retries"] = 0
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    raw["count_verification"]["generation"] = generation_profile() | {
        "qualification": qualification() | {"set_sha256": pictures.digest(), "min_cases": 1},
    }
    if projection:
        raw["count_verification"]["generation"]["projection"] = {
            "enabled": True,
            "provider_id": "claude",
            "max_calls_per_job": 1,
        }
        pipeline = raw["generation_pipeline"]
        pipeline["deadlines"]["verification_seconds"] = 2 * int(
            pipeline["named_claude_verification"]["timeout_seconds"]
        )
    raw["claude"] = shared(raw["claude"], max_calls=6)
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude and settings.claude.escalation.named_primary_roles
    grant = settings.claude.escalation.named_primary_roles
    manifest = named_primary_manifest_document(
        grant.authorizing_decision, [("generate", "e" * 64)], settings.claude
    )
    raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = hashlib.sha256(
        manifest
    ).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude
    shutil.copytree(ROOT / "prompts" / "vlm", tmp_path / "prompts" / "vlm")
    answers = []
    for job, case, claim in gen._trials(pictures):
        image = edit._payload(edit._probe_png(0), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1)
        request: GenerationVerificationRequest = gen._request(
            case, claim, image, gen._planner(settings), job
        )
        answers.append(
            claude_reply(
                request,
                counts={"r1": typed_count_fields({"counted": case.true_total})},
            )
        )
    fake = ScriptedClaude(*answers)
    stage, ledger, _ = client(tmp_path, configured=settings.claude, fake=fake)
    (tmp_path / MANIFEST).write_bytes(manifest)
    resolved = ResolvedRuntimeSettings(
        settings=settings,
        project_paths=stage._paths,
        managed_paths={},
        credential_paths={},
        component_paths={"vision_reasoning_evidence": tmp_path / "vlm-reasoning-evidence"},
    )
    location = tmp_path / pictures.cases[0].image
    location.parent.mkdir(parents=True, exist_ok=True)
    location.write_bytes(edit._probe_png(0))
    monkeypatch.setattr(
        claude_runtime, "claude_stage_client_from_settings", lambda *_a, **_kw: stage
    )
    with pytest.raises(ValueError):
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=False)
    assert len(fake.calls) == 0
    report = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert report.summary.passed
    assert len(ledger_rows(ledger)) == len(fake.calls) == 3
    if projection:
        for sent in fake.calls:
            parts = sent["messages"][-1]["content"]
            images = [part for part in parts if part["type"] == "image"]
            assert len(images) == 1
            assert base64.b64decode(images[0]["source"]["data"]) == location.read_bytes()
            assert "2 cups" not in str(sent)
        inline = gen._identity(settings, gen._renderer(settings, stage._paths), inline=True)
        assert isinstance(report, gen.GenerationReport)
        assert report.route_sha256 != inline
        inline_report = report.model_copy(update={"route_sha256": inline})
        profile = raw["count_verification"]["generation"]
        profile["use"] = "attest"
        profile["qualification"].update(
            report_path="runs/projection.json",
            report_sha256=edit.write_report(report, tmp_path / "runs/projection.json"),
        )
        inline_digest = edit.write_report(inline_report, tmp_path / "runs/inline.json")
        profile["inline_qualification"] = profile["qualification"] | {
            "report_path": "runs/inline.json",
            "report_sha256": inline_digest,
        }
        attesting = RuntimeSettings.model_validate(raw)
        bound = gen.verified_generation_route(attesting, stage._paths, inline=True)
        assert bound.report_sha256 == inline_digest
    with pytest.raises(ValueError):
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert len(ledger_rows(ledger)) == len(fake.calls) == 3


_MISSING = "missing"
_APPROVED_SENTENCE = (
    "Count only the instances the named requirement refers to: the main subject or subjects "
    "of the picture. Do not count small, unrelated figures far in the background, unless the "
    "requirement is about the whole scene."
)


def _cups_reply(scope: Any, entity_scope: str = "inapplicable") -> str:
    """A wire-v15 planner reply for "two cups"; ``scope`` is the COUNT row's ``count_scope``."""

    count: dict[str, Any] = {
        "segment": 0,
        "kind": "count",
        "excerpt": "two cups",
        "atomic": True,
        "depends_on": [0],
        "negative_target": "none",
        "polarity": "affirmative",
        "count_basis": "total",
        "count_value": 2,
        "count_unit": "single",
        "count_quote": "two",
        "count_noun_quote": "cups",
    }
    entity: dict[str, Any] = {
        "segment": 0,
        "kind": "entity",
        "excerpt": "cups",
        "atomic": True,
        "polarity": "affirmative",
    }
    if scope != _MISSING:
        count["count_scope"] = scope
    if entity_scope != _MISSING:
        entity["count_scope"] = entity_scope
    return json.dumps(
        {
            "contract_version": "5",
            "stage": "requirement_planning",
            "source_selectors": [],
            "coverage_complete": True,
            "language": ["en"],
            "requirements": [entity, count],
            "non_visual": [],
        }
    )


async def _plan_cups(*replies: str, scoped: bool = True, repairs: int = 0) -> Any:
    from image_correction.requirement_planner import PlannerProviderKind
    from tests.config_factories import make_requirement_planner_service
    from tests.unit.test_requirement_planner import ScriptedProvider, invocation

    service = make_requirement_planner_service(
        qwen=ScriptedProvider(PlannerProviderKind.GEMINI, list(replies)),
        timeout_seconds=60.0,
        cleanup_timeout_seconds=5.0,
        include_source_image=False,
        primary_repair_attempts=repairs,
        max_attempts=3,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        scoped_generation=scoped,
    )
    work = invocation(raw="two cups", allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    return await service.plan(work)


async def _judge_cups(ledger: Any, *, scoped_counts: bool, judged_scoped: bool, seen: int) -> Any:
    """Request, the real verifier over a scripted reply, and the verdict of one candidate."""

    from image_correction.generation_acceptance import (
        build_generation_verification_request,
        judge_candidate,
    )
    from tests.unit.generation_acceptance_doubles import (
        LISTED_GATE,
        ScriptedTransport,
        generation_candidate,
        real_verifier,
    )

    candidate = generation_candidate(0, "#100000")
    request = build_generation_verification_request(
        job_id="job",
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        original_prompt="two cups",
        ledger=ledger,
        candidate=candidate,
        references=(),
        allow_cloud=False,
        scoped_counts=scoped_counts,
    )
    counts = {
        f"r{index}": {"counted": seen}
        for index, item in enumerate(request.requirements)
        if item.kind.value == "count"
    }
    report = await real_verifier(ScriptedTransport(counts=counts)).verify_generation_live(request)
    verdict = judge_candidate(
        job_id="job",
        candidate=candidate,
        ledger=ledger,
        report=report,
        cap_reasons=(),
        dino=None,
        count_gate=replace(LISTED_GATE, scoped_counts=judged_scoped),
    )
    return request, report, verdict


def _count_index(request: Any) -> int:
    return next(i for i, item in enumerate(request.requirements) if item.kind.value == "count")


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", [_MISSING, None, "", 7, "background", "inapplicable"])
async def test_scoped_planner_refuses_a_count_row_without_a_usable_scope(scope: Any) -> None:
    ledger = (await _plan_cups(_cups_reply(scope))).ledger
    assert [item.outcome.value for item in ledger.planner_attempts] == ["schema_failure"]
    assert ledger.status.value == "needs_review" and not ledger.requirements


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["main_subject", "whole_scene", "unresolved"])
async def test_scoped_planner_keeps_each_real_scope(scope: str) -> None:
    from image_correction.language_fields import ledger_count_readings

    result = await _plan_cups(_cups_reply(scope))
    assert [item.scope for item in ledger_count_readings(result.ledger).values()] == [scope]
    request, report, verdict = await _judge_cups(
        result.ledger, scoped_counts=True, judged_scoped=True, seen=2
    )
    assert report.provenance.prompt_revision == GEN_SCOPED_REVISION
    assert request.requirements[_count_index(request)].count_scope == scope
    assert "visual_verification_missing" not in verdict.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("seen", [2, 3])
async def test_a_stored_count_row_without_scope_is_unverifiable_when_scoped(seen: int) -> None:
    """The second line: a ledger planned (or stored) without scope meets a scoped profile."""

    result = await _plan_cups(_cups_reply(_MISSING, _MISSING), scoped=False)
    request, report, verdict = await _judge_cups(
        result.ledger, scoped_counts=True, judged_scoped=True, seen=seen
    )
    index = _count_index(request)
    assert request.requirements[index].count_scope == "unresolved"
    assert report.provenance.prompt_revision == GEN_SCOPED_REVISION
    assert report.payload.checks[index].status is RequirementStatus.UNVERIFIABLE
    observation = report.payload.checks[index].count
    assert observation is None or not observation.typed
    assert verdict.status.value == "needs_review"


@pytest.mark.asyncio
async def test_a_request_and_gate_that_disagree_on_scoping_are_refused() -> None:
    from image_correction.generation_acceptance import GenerationAcceptanceError

    result = await _plan_cups(_cups_reply(_MISSING, _MISSING), scoped=False)
    with pytest.raises(GenerationAcceptanceError, match="binding_mismatch"):
        await _judge_cups(result.ledger, scoped_counts=False, judged_scoped=True, seen=2)


@pytest.mark.asyncio
@pytest.mark.parametrize(("seen", "status"), [(2, "completed_unverified"), (3, "not_completed")])
async def test_unscoped_generation_is_unchanged(seen: int, status: str) -> None:
    result = await _plan_cups(_cups_reply(_MISSING, _MISSING), scoped=False)
    request, report, verdict = await _judge_cups(
        result.ledger, scoped_counts=False, judged_scoped=False, seen=seen
    )
    assert all(item.count_scope is None for item in request.requirements)
    assert report.provenance.prompt_revision != GEN_SCOPED_REVISION
    assert verdict.status.value == status


@pytest.mark.asyncio
async def test_acceptance_sends_an_unscoped_row_as_unresolved_under_a_scoped_gate() -> None:
    from image_correction.generation_acceptance import accept_generation_candidates
    from image_correction.visual_verifier import SCOPED_COUNT_TEXT
    from tests.config_factories import generation_acceptance_payload
    from tests.unit.generation_acceptance_doubles import (
        LISTED_GATE,
        ScriptedTransport,
        generation_candidate,
        real_verifier,
    )

    ledger = (await _plan_cups(_cups_reply(_MISSING, _MISSING), scoped=False)).ledger
    transport = ScriptedTransport(counts={"r0": {"counted": 3}})
    result = await accept_generation_candidates(
        job_id="job",
        ledger=ledger,
        original_prompt="two cups",
        candidates=(generation_candidate(0, "#100000"),),
        references=(),
        cap_reasons=(),
        settings=GenerationAcceptanceSettings.model_validate(generation_acceptance_payload()),
        verifier=real_verifier(transport),
        judge=None,
        dino_client=None,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=4,
        max_identity_extra_calls=0,
        count_gate=replace(LISTED_GATE, scoped_counts=True),
    )
    assert any(SCOPED_COUNT_TEXT in call.system_text for call in transport.calls)
    assert result.best is not None
    assert result.best.status.value == "needs_review", result.best.reason_codes


def test_only_a_generation_count_block_scopes_the_gate() -> None:
    from image_correction.generation_pipeline_runtime import generation_count_gate

    raw = raw_profile(limit=6)
    raw["requirement_planner"]["language_fields"]["mode"] = "required"

    def gate() -> Any:
        return generation_count_gate(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=RuntimeSettings.model_validate(raw), project_paths=None
            )
        )

    assert gate().scoped_counts is False
    raw["count_verification"]["generation"] = generation_profile()
    assert gate().scoped_counts is True


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [_MISSING, None])
async def test_a_repaired_scope_is_bound_and_must_match_a_measured_cell(first: str | None) -> None:
    from image_correction.generation_acceptance import GenerationCountGate, _count_row_attested
    from image_correction.generation_count_reader import QualifiedGenerationRoute
    from image_correction.language_fields import ledger_count_readings

    result = await _plan_cups(_cups_reply(first), _cups_reply("whole_scene"), repairs=1)
    ledger = result.ledger
    assert [item.scope for item in ledger_count_readings(ledger).values()] == ["whole_scene"]
    request, report, _ = await _judge_cups(ledger, scoped_counts=True, judged_scoped=True, seen=2)
    index = _count_index(request)
    proof = report.provenance.model_copy(
        update={
            "verifier_provider_id": "claude",
            "verifier_runtime_revision": CLAUDE_RUNTIME_REVISION,
            "evidence_source": VerificationEvidenceSource.LIVE_SERVICE,
        }
    )
    for cell, attested in (("main_subject", False), ("whole_scene", True)):
        gate = GenerationCountGate(
            enforcement="qualified_route",
            route="claude",
            qualification=QualifiedGenerationRoute(
                "a" * 64,
                "b" * 64,
                "claude",
                proof.verifier_provider_id,
                proof.verifier_model_id,
                (proof.planner_provider_id, proof.planner_model_id),
                frozenset({(cell, frozenset({"en"}), 2)}),
                "generation",
            ),
            primary_claude_arm=True,
            attesting_providers=("claude",),
            scoped_counts=True,
        )
        assert (
            _count_row_attested(
                gate,
                ledger,
                request.requirements[index].requirement_id,
                report.payload.checks[index].count,
                proof,
            )
            is attested
        )


@pytest.mark.parametrize("fields", [False, True])
@pytest.mark.parametrize("scope", ["main_subject", "whole_scene", "unresolved", "inapplicable"])
def test_merged_planning_refuses_a_scope_it_did_not_request(scope: str, fields: bool) -> None:
    from image_correction.merged_vlm_contract import MergedReplyError, validate_merged_plan

    item: dict[str, Any] = {"segment": 0, "kind": "entity", "excerpt": "cups", "atomic": True}
    plan: dict[str, Any] = {
        "coverage_complete": True,
        "requirements": [item],
        "non_visual": [],
        "source_selectors": [],
    }
    if fields:
        item["polarity"] = "affirmative"
        plan["language"] = ["en"]
    accepted = validate_merged_plan(plan, language_fields=fields)
    assert accepted.requirements[0].count_scope is None
    item["count_scope"] = scope
    with pytest.raises(MergedReplyError):
        validate_merged_plan(plan, language_fields=fields)


@pytest.mark.parametrize("bound", [None, 64])
def test_the_candidate_check_refuses_a_scope_it_did_not_request(bound: int | None) -> None:
    content = covered_reply() if bound else _without_language_fields(covered_reply())
    ledger, reason = language_candidate(content, bound)
    assert reason == "" and ledger is not None
    body = json.loads(content)
    body["requirements"][0]["count_scope"] = "whole_scene"
    ledger, reason = language_candidate(json.dumps(body), bound)
    assert ledger is None and reason == "candidate_verification_invalid_json"


def test_the_scoped_instruction_uses_the_approved_sentence() -> None:
    from image_correction.observation_verify import GEN_COUNT_SYSTEM_TEXT
    from image_correction.visual_verifier import SCOPED_COUNT_TEXT

    assert _APPROVED_SENTENCE in GEN_COUNT_SYSTEM_TEXT
    assert _APPROVED_SENTENCE in SCOPED_COUNT_TEXT
    assert "whole_scene counts all visible instances" in SCOPED_COUNT_TEXT

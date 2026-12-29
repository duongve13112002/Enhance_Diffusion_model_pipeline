"""Audit regressions for listener boot, endpoint syntax and documentation evidence."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast, get_args

import pytest

from image_correction import embedding_server, knowledge_server, observation_audit
from image_correction.config import CountRouteKind, ResolvedRuntimeSettings
from image_correction.deliverable_label import header_unmet_ids
from image_correction.edit_e2e_service import EditServiceError
from image_correction.embedding_families import MISTRAL_EMBEDDING_FAMILY
from image_correction.generation_pipeline_runtime import generation_count_gate
from image_correction.generation_verifier_route import REFUSAL_VERIFIER_BINDING
from image_correction.outbound_tls import validate_ca_bundle_setting
from image_correction.requirement_ledger import CoverageVerdict
from image_correction.result_gate import FinalResultStatus
from image_correction.test_ui.settings import UiSettings
from image_correction.visual_verifier import VisualVerifierError
from image_correction.wp8_grounding import CaseGrounding, GroundingError, evaluate_gate
from tests.unit import test_correction_http_client as edit_client_tests
from tests.unit import test_generation_verifier_select
from tests.unit import test_named_generation_verifier as named_verifier_tests
from tests.unit import test_test_ui_core as ui_core_tests
from tests.unit import test_wp8_grounding as wp8_tests
from tests.unit.test_correction_runtime import png_bytes
from tests.unit.test_generation_pipeline_runtime import JOB, stages

ROOT = Path(__file__).resolve().parents[2]


class ListenerReachedError(Exception):
    """Stop the test at the listener boundary before starting a service."""


@pytest.mark.parametrize("service", ["curator", "embedding", "mistral"])
@pytest.mark.parametrize("outside", [None, "cache", "temp"])
def test_boot_scopes_cache_and_temp_or_refuses_outside_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, service: str, outside: str | None
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    cache = project / ".cache" / "custom"
    temp = project / ".tmp" / "custom"
    cache_input = tmp_path / "outside-cache" if outside == "cache" else cache
    temp_input = tmp_path / "outside-temp" if outside == "temp" else temp
    original = tmp_path / "parent-temp"
    original.mkdir()
    monkeypatch.setenv("HF_HOME", str(original))
    monkeypatch.setenv("TEMP", str(original))
    monkeypatch.setattr(tempfile, "tempdir", str(original))
    resolved = cast(
        "ResolvedRuntimeSettings",
        SimpleNamespace(
            project_paths=SimpleNamespace(root=project),
            managed_paths={"cache_root": cache_input, "temp_root": temp_input},
        ),
    )
    if service == "curator":
        cache /= "knowledge"
        temp /= "knowledge"

    def reached(*args: object, **kwargs: object) -> None:
        assert outside is None, "the listener accepted an out-of-project runtime root"
        assert Path(os.environ["HF_HOME"]) == cache / "huggingface"
        assert Path(os.environ["TEMP"]) == temp
        assert Path(tempfile.gettempdir()) == temp
        raise ListenerReachedError

    boot: Callable[[ResolvedRuntimeSettings], None]
    if service == "curator":
        monkeypatch.setattr(
            knowledge_server,
            "assemble_knowledge_runtime_settings",
            lambda resolved: SimpleNamespace(managed_embedding=None),
        )
        monkeypatch.setattr(knowledge_server, "compose_curator_service", reached)
        boot = knowledge_server.serve_curator_service
    else:
        monkeypatch.setattr(
            embedding_server,
            "assemble_embedding_service_settings",
            lambda resolved: (
                SimpleNamespace(
                    family=MISTRAL_EMBEDDING_FAMILY if service == "mistral" else "test-family",
                    allow_tf32=False,
                    worker_count=1,
                    project_root=project,
                    cache_path=cache_input,
                    temp_path=temp_input,
                ),
                None,
            ),
        )
        monkeypatch.setattr(embedding_server, "_serve_managed_embedding_service", reached)
        boot = embedding_server.serve_managed_embedding_service

    with pytest.raises(ValueError if outside else ListenerReachedError):
        boot(resolved)
    assert os.environ["HF_HOME"] == os.environ["TEMP"] == str(original)
    assert tempfile.tempdir == str(original)
    for path in (tmp_path / "outside-cache", tmp_path / "outside-temp"):
        assert not path.exists()


@pytest.mark.parametrize("host", ["127.0.0.2", "[0:0:0:0:0:0:0:1]", "localhost"])
def test_loopback_tls_requires_a_bundle_for_every_approved_spelling(host: str) -> None:
    url = f"https://{host}:8443/"
    with pytest.raises(ValueError, match="loopback HTTPS endpoint requires"):
        validate_ca_bundle_setting(None, base_url=url, label="test")
    validate_ca_bundle_setting("certs/loopback.pem", base_url=url, label="test")


@pytest.mark.parametrize("host", ["[::1%eth0]", "[::1%25eth0]", "[::ffff:127.0.0.1]"])
def test_tls_refuses_scoped_and_mapped_endpoint_literals(host: str) -> None:
    for bundle in (None, "certs/loopback.pem"):
        with pytest.raises(ValueError, match="unsupported IP literal"):
            validate_ca_bundle_setting(bundle, base_url=f"https://{host}:8443/", label="test")


def test_rafix_f04_readme_separates_historical_reports_from_deployment() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    historical = next(p for p in readme.split("\n\n") if "20261005-071500" in p)
    assert "historical results" in historical and "20261006-122105" in historical
    current = next(p for p in readme.split("\n\n") if p.startswith("**Current deployment.**"))
    assert "selected profile" in current and "digests" in current and "/202610" not in current


def test_rafix_f05_807_import_receipt_is_draft_pending_review() -> None:
    # A closed row moves verbatim to the dated archive, so the live index may no longer hold it.
    sources = [
        ROOT / "tasks/DECISIONS_INDEX.md",
        *sorted(ROOT.glob("tasks/archive/DECISIONS_INDEX-closed-*.md")),
    ]
    decisions = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    row = next(line for line in decisions.splitlines() if line.startswith("| 807 |"))
    assert "as drafts" in row and "approval only by the user's PIN" in row
    status = (ROOT / "tasks/STATUS.md").read_text(encoding="utf-8")
    assert not re.search(r"(?:807.*\buser-approved\b|\buser-approved\b.*807)", status, re.I)
    note = (ROOT / "docs/note/R3-curator-scale.md").read_text(encoding="utf-8")
    receipt = next(p for p in note.split("\n\n") if p.startswith("**Decision 807 import.**"))
    assert "`knowledge-curator-import-report-v1`" in receipt
    assert "`imported`" in receipt and "`draft`" in receipt and "`pending_review`" in receipt
    assert "requires the user's PIN" in receipt


def test_rafix_f07_count_docs_match_route_schema_and_wire_forms() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    doc = (ROOT / "docs/verification.md").read_text(encoding="utf-8")
    readme_routes = next(p for p in readme.split("\n\n") if p.startswith("[Count-verifier"))
    routes = set(get_args(CountRouteKind))
    route_list = re.search(r"lists (.+?), with", readme_routes)
    assert route_list is not None
    assert set(re.findall(r"`([^`]+)`", route_list[1])) == routes
    route_line = next(line for line in doc.splitlines() if line.startswith("- **One block**"))
    route_field = re.search(r"route`? `([^`]+)`", route_line)
    assert route_field is not None
    assert set(route_field[1].split(" | ")) == routes


def test_test_ui_restores_saved_label_on_reopened_stage() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the offline page script test")
    result = subprocess.run(
        [
            node,
            str(Path(__file__).with_name("audfix1_test_ui_label.cjs")),
            str(ROOT / "src/image_correction/test_ui/page.html"),
        ],
        capture_output=True,
        text=True,
        # Bound a hung Node process without timing cold startup on shared CI runners.
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_skip_flag_cannot_admit_a_bound_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, _ = named_verifier_tests.setup(tmp_path, monkeypatch)
    request = test_generation_verifier_select.request_of()
    record = source.new_record()
    async with source.session(
        job_id=JOB,
        allow_cloud=True,
        original_prompt_sha256=test_generation_verifier_select.LEDGER.original_prompt_sha256,
        record=record,
        expected_requests={request.request_id: request},
        verification_skipped=True,
    ) as verifier:
        with pytest.raises(VisualVerifierError):
            await verifier.verify_generation_live(request)
    assert record.refusal == REFUSAL_VERIFIER_BINDING
    assert named_verifier_tests.rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.asyncio
async def test_an_untrusted_ledger_records_a_skip_without_attesting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, resolved = named_verifier_tests.setup(tmp_path, monkeypatch)
    # The profile authorizes the cloud: only the untrusted ledger keeps verification from running.
    built, _, _ = stages(cloud_authorized=True)
    built._verifier_source = source
    built._count_gate = generation_count_gate(resolved, source=source)
    monkeypatch.setattr(
        test_generation_verifier_select,
        "LEDGER",
        test_generation_verifier_select.LEDGER.model_copy(
            update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        ),
    )
    result = await test_generation_verifier_select.accept(built, allow_cloud=True)
    assert (
        result.best is None or result.best.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    )
    evidence = built._verifier_records[JOB].as_record()
    assert "refusal" not in evidence
    assert evidence["verification_skipped"] is True
    assert evidence["calls_dispatched"] == evidence["calls_ok"] == 0
    assert named_verifier_tests.rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.parametrize("disagreement", ["reason_codes", "unmet_ids", "uncut_list", "cut_count"])
async def test_edit_binds_all_deliverable_headers_to_the_receipt(disagreement: str) -> None:
    body = png_bytes()
    unmet = ["first", "second"]
    reasons = ["pass_gate_not_met"]
    headers = {
        "x-image-unmet-requirements": ",".join(unmet),
        "x-image-reason-codes": ",".join(reasons),
    }
    if disagreement == "reason_codes":
        headers["x-image-reason-codes"] = "pass_not_bound"
    elif disagreement == "unmet_ids":
        headers["x-image-unmet-requirements"] = "other,second"
    elif disagreement == "uncut_list":
        headers.update(
            {
                "x-image-unmet-requirements": "first",
                "x-image-reason-codes": "pass_gate_not_met,unmet_list_truncated",
                "x-image-unmet-truncated": "2",
            }
        )
    else:
        unmet = [f"req-{i:03d}-" + "x" * 120 for i in range(90)]
        kept = header_unmet_ids(tuple(unmet))
        assert len(kept) < len(unmet)
        reasons.append("unmet_list_truncated")
        headers.update(
            {
                "x-image-unmet-requirements": ",".join(kept),
                "x-image-reason-codes": ",".join(reasons),
                "x-image-unmet-truncated": str(len(unmet) - 1),
            }
        )
    handler = edit_client_tests._outputs_handler(
        body,
        edit_client_tests._deliverable(
            body, "not_met", reason_codes=reasons, unmet_requirement_ids=unmet
        ),
        headers=headers,
    )
    async with edit_client_tests.started(edit_client_tests.info_or(handler)) as svc:
        with pytest.raises(EditServiceError, match="edit_deliverable_mismatch"):
            await svc.outputs("a", edit_client_tests.JOB)


@pytest.mark.parametrize("host", ["::1%eth0", "::1%25eth0", "::ffff:127.0.0.1"])
def test_ui_rejects_scoped_and_mapped_loopback_bind_hosts(host: str) -> None:
    with pytest.raises(ValueError, match="bind_host must be a loopback IP literal"):
        UiSettings.model_validate({**ui_core_tests.raw_settings(), "bind_host": host})


@pytest.mark.parametrize("host", ["127.0.0.2", "0:0:0:0:0:0:0:1"])
def test_ui_accepts_other_literal_loopback_bind_hosts(host: str) -> None:
    settings = UiSettings.model_validate({**ui_core_tests.raw_settings(), "bind_host": host})
    assert settings.bind_host == host


def test_current_proposal_parses_without_inheriting_historical_qualification() -> None:
    current = wp8_tests.proposal(revision=observation_audit.PLACEMENT_REVISION)
    assert current.revision == observation_audit.PLACEMENT_REVISION
    assert current.sha256 != wp8_tests.proposal().sha256
    with pytest.raises(GroundingError, match="accepted C2 revision"):
        evaluate_gate(
            wp8_tests.ACCEPTED,
            (),
            expected_case_ids=(),
            code_revision=observation_audit.PLACEMENT_REVISION,
        )
    case = CaseGrounding(
        case_id="C02",
        job_state="needs_review",
        reason_code="planning_needs_review",
        placement_codes=(),
        proposal=current,
        annotation=wp8_tests.annotation(),
        visual=wp8_tests.visual(current),
    )
    with pytest.raises(GroundingError, match="proposal revision"):
        evaluate_gate(
            wp8_tests.ACCEPTED,
            (case,),
            expected_case_ids=("C02",),
            code_revision=wp8_tests.proposal().revision,
        )

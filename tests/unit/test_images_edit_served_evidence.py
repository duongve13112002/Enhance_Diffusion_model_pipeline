"""The served Images Edit report re-check at composition (R2 WP12-B2d, Codex high).

Evidence class: ``unit``. Every report and evidence document here is a synthetic,
test-owned file under the project-local test directory, built from the tracked dev
profile; none is live evidence and no model, listener or network is used. R2 WP12-B2e
adds the runtime identity, the served listener URL, endpoint, capacity and GPU lease, and
the listener mode checks (Opus QA P3-1, P3-2).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from test_external_openai_services import weellm_payload
from test_flux2_editor import flux_capabilities
from test_images_edit_endpoint import _qwen_capabilities

import image_correction.images_edit_served_evidence as served_module
from image_correction.config import (
    EditorSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    load_runtime_settings,
)
from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    ReferenceSupport,
)
from image_correction.editor_service import (
    editor_capacity_wire,
    editor_service_config_from_settings,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    managed_listener_for,
    openai_images_config_from_settings,
)
from image_correction.flux2_operations import global_edit_capability
from image_correction.gpu_lease import slot_gpu_leases_from_settings
from image_correction.images_edit_endpoint import ImagesEditEndpointConfig
from image_correction.images_edit_served_evidence import (
    CAPACITY_ONE_REPORT_KIND,
    GLOBAL_EDIT_REPORT_KIND,
    MAX_REPORT_BYTES,
    MICRO_BATCH_REPORT_KIND,
    REPORT_NAME,
    SERVED_RUNTIME_DISTRIBUTIONS,
    ServedReportError,
    ServedReportKind,
    implementation_files_sha256,
    implementation_sha256,
    served_package_identity,
    served_runtime_identity,
    validate_served_report,
)
from image_correction.openai_images_editor import (
    OpenAIImagesEditCapabilityEvidence,
    managed_listener_budget,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import validate_base_url
from tests.support.qualification import TEST_QUALIFICATION

FLUX_ROUTE = "flux2-klein-images-edit"
GLOBAL_ROUTE = "flux2-klein-global-images-edit"
CAPACITY_ONE_ROUTE = "qwen-image-2048-images-edit"
SERVED_FIELDS = ("capability_id", "backend_id", "model_revision")
pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")


@pytest.fixture
def editor(project_root: Path) -> EditorSettings:
    return load_runtime_settings("configs/dev.yaml", project_root).settings.editor


def _route(editor: EditorSettings, route_id: str) -> tuple[OpenAIImagesEditorSettings, Any]:
    binding = editor.openai_images_for_route(route_id)
    assert binding is not None
    listener = managed_listener_for(editor, binding.base_url)
    assert listener is not None
    return binding, listener


def _served_capabilities(listener: LocalEditorSettings) -> EditorCapabilities:
    """A valid capability of the listener's backend and concurrency mode (test-owned)."""

    if listener.concurrency_mode != "capacity_one":
        return flux_capabilities()
    payload = _qwen_capabilities().model_dump(mode="python")
    payload.update(
        capability_id="qwen21-single-request-served-test",
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        concurrency_evidence=None,
    )
    return EditorCapabilities.model_validate(payload)


def _evidence_payload(binding: OpenAIImagesEditorSettings, listener: Any) -> dict[str, Any]:
    """Synthetic live evidence of one managed binding (test-owned, never a live run)."""

    budget = managed_listener_budget(listener)
    masked = binding.mask_encoding != "none"
    capacity_one = listener.concurrency_mode == "capacity_one"
    served = _served_capabilities(listener)
    family_fields: dict[str, Any] = {}
    if binding.reference_tag_style is not None:
        # A tag-styled (Qwen) route binds its family's current evidence revision and contract.
        family_fields = {
            "evidence_revision": "openai_images_edit_probe_v7",
            "prompt_projection": binding.prompt_projection,
            "reference_tag_style": binding.reference_tag_style,
            "prompt_contract": binding.prompt_contract.model_dump(mode="json"),
        }
    return weellm_payload(
        **family_fields,
        backend_id=listener.backend,
        base_url=binding.base_url,
        model=binding.model,
        model_variant=binding.model_variant,
        provider_id=binding.provider_id,
        runtime_id=binding.runtime_id,
        runtime_revision=binding.runtime_revision,
        mask_transport="native_mask" if masked else "none",
        mask_encoding=binding.mask_encoding,
        source_size_multiple=binding.source_size_multiple,
        qualification_kind="live_endpoint",
        production_qualified=True,
        mask_empty_full_partial_tested=masked,
        mask_source_canvas_tested=masked,
        concurrency_mode="capacity_one" if capacity_one else "request_overlap",
        observed_concurrent_requests=1 if capacity_one else 2,
        capacity_rejection_observed=capacity_one,
        managed_listener_budget=None if budget is None else budget.model_dump(mode="json"),
        capability_id=served.capability_id,
        model_revision=served.model_revision,
    )


def _served(project_root: Path, listener: LocalEditorSettings) -> dict[str, Any]:
    """The ``served`` block ``editor-serve`` reports for these listener settings.

    Built with the functions ``managed_service_server.serve_editor_service`` calls; their
    agreement with real served reports is checked against the bound WP12-B2d live reports
    (task record tasks/archive/closed-20261231/R2_WP12_B2E_TASK.md), not here.
    """

    capabilities = _served_capabilities(listener)
    view = SimpleNamespace(settings=SimpleNamespace(editor=SimpleNamespace(local=listener)))
    capacity = editor_service_config_from_settings(view, capabilities=capabilities)
    leases = slot_gpu_leases_from_settings(
        ProjectPaths(project_root),
        listener.gpu_sharing,
        gpu_ids=listener.gpu_ids,
        worker_count=capacity.worker_count,
    )
    return {
        "capabilities": capabilities.model_dump(mode="json"),
        "capacity": editor_capacity_wire(capacity),
        "images_edit": None
        if listener.images_edit is None
        else ImagesEditEndpointConfig.from_settings(listener.images_edit).advertisement(
            capabilities
        ),
        # A live snapshot also carries run counters, which the check ignores.
        "gpu_lease": None if leases is None else {**leases.snapshot(), "acquired_total": 3},
        "server_pid_checked": True,
    }


def _report(
    editor: EditorSettings,
    evidence: dict[str, Any],
    *,
    route_id: str = FLUX_ROUTE,
    kind: ServedReportKind = MICRO_BATCH_REPORT_KIND,
    project_root: Path,
) -> dict[str, Any]:
    """A synthetic passing report of the current code, route, binding and listener."""

    binding, listener = _route(editor, route_id)
    return {
        "qualification": TEST_QUALIFICATION.model_dump(mode="json"),
        "schema_version": kind.schema_version,
        "test": kind.test,
        "listener_mode": kind.listener_mode,
        "passed": True,
        "evidence_type": "http_gpu_live",
        "implementation_files": implementation_files_sha256(kind.implementation_files),
        "implementation_sha256": implementation_sha256(kind.implementation_files),
        "route_id": route_id,
        "binding": binding.model_dump(mode="json"),
        # v8 (R3-MULTIREF-SIZE): the policy the route was qualified under (null without a cap).
        "reference_size_policy": binding.reference_size_policy,
        "listener": listener.edit_evidence_projection(),
        "service_id": listener.service.service_id,
        "service_base_url": validate_base_url(listener.base_url, allow_remote_endpoint=True),
        # A copy: a test that changes the report must not change the evidence with it.
        "managed_listener_budget": json.loads(json.dumps(evidence["managed_listener_budget"])),
        "served": _served(project_root, listener),
        "runtime": {**served_runtime_identity(), "platform": "recorded-platform-string"},
        # R2 P4a (D3): the editor package the listener served.
        "package_identity": served_package_identity(ProjectPaths(project_root), listener),
    }


def _bind(
    directory: Path, report: dict[str, Any] | bytes, evidence: dict[str, Any]
) -> tuple[Path, OpenAIImagesEditCapabilityEvidence]:
    """Write the report beside the evidence and bind its digest into the evidence."""

    encoded = report if isinstance(report, bytes) else json.dumps(report).encode("utf-8")
    (directory / REPORT_NAME).write_bytes(encoded)
    bound = OpenAIImagesEditCapabilityEvidence.model_validate(
        {**evidence, "report_sha256": hashlib.sha256(encoded).hexdigest()}
    )
    return directory / "images-edit-capability.json", bound


def _validate(
    project_root: Path,
    editor: EditorSettings,
    path: Path,
    evidence: OpenAIImagesEditCapabilityEvidence,
    *,
    route_id: str | None = FLUX_ROUTE,
    binding: OpenAIImagesEditorSettings | None = None,
    listener: LocalEditorSettings | None = None,
) -> dict[str, Any]:
    current_binding, current_listener = _route(editor, route_id or FLUX_ROUTE)
    return validate_served_report(
        project_paths=ProjectPaths(project_root),
        evidence_path=path,
        evidence=evidence,
        editor=editor,
        service_id=route_id,
        binding=binding or current_binding,
        listener=listener or current_listener,
        qualification=TEST_QUALIFICATION,
    )


def test_a_current_report_is_accepted_and_evidence_fields_are_ignored(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    # The report is written before its own evidence is bound, so the binding's evidence
    # path and digest may differ from what it recorded.
    report["binding"]["capability_evidence_path"] = "./runs/older/images-edit-capability.json"
    report["binding"]["capability_evidence_sha256"] = "1" * 64
    # The full platform string and the profile digests are provenance only (WP12-B2e).
    report["runtime"]["platform"] = "Windows-10-10.0.99999-SP0"
    report["profile"] = {"config_file_sha256": "2" * 64, "runtime_settings_sha256": "3" * 64}
    path, bound = _bind(project_tmp, report, evidence)
    assert _validate(project_root, editor, path, bound)["route_id"] == FLUX_ROUTE


def test_a_capacity_one_report_is_accepted_with_its_own_scope(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, CAPACITY_ONE_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(
        editor,
        evidence,
        route_id=CAPACITY_ONE_ROUTE,
        kind=CAPACITY_ONE_REPORT_KIND,
        project_root=project_root,
    )
    # The capacity-one listener serves one request at a time (decision 56).
    assert report["served"]["capacity"]["max_concurrent_requests"] == 1
    path, bound = _bind(project_tmp, report, evidence)
    accepted = _validate(project_root, editor, path, bound, route_id=CAPACITY_ONE_ROUTE)
    assert accepted["listener_mode"] == "capacity_one"
    # The same files under the micro-batch identity are not that kind's listener mode.
    report.update(
        schema_version=MICRO_BATCH_REPORT_KIND.schema_version,
        test=MICRO_BATCH_REPORT_KIND.test,
        listener_mode=MICRO_BATCH_REPORT_KIND.listener_mode,
    )
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="not the listener's concurrency mode"):
        _validate(project_root, editor, path, bound, route_id=CAPACITY_ONE_ROUTE)


def _global_evidence(binding: OpenAIImagesEditorSettings, listener: Any) -> dict[str, Any]:
    """Evidence of the mask-free route: it names the projection of the served capability."""

    projected = global_edit_capability(flux_capabilities(), reference_cap=0)
    return {**_evidence_payload(binding, listener), "capability_id": projected.capability_id}


def test_a_global_edit_report_is_accepted_only_through_the_same_checks(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    """Decision 300: the new kind is no bypass of identity, configuration or file hashes."""

    binding, listener = _route(editor, GLOBAL_ROUTE)
    evidence = _global_evidence(binding, listener)
    report = _report(
        editor,
        evidence,
        route_id=GLOBAL_ROUTE,
        kind=GLOBAL_EDIT_REPORT_KIND,
        project_root=project_root,
    )
    path, bound = _bind(project_tmp, report, evidence)
    accepted = _validate(project_root, editor, path, bound, route_id=GLOBAL_ROUTE)
    assert accepted["test"] == GLOBAL_EDIT_REPORT_KIND.test
    # A stale driver file: the kind's own scope names it.
    stale = copy.deepcopy(report)
    stale["implementation_files"]["flux2_global_edit_qualification.py"] = "0" * 64
    path, bound = _bind(project_tmp, stale, evidence)
    with pytest.raises(ServedReportError, match=re.escape("flux2_global_edit_qualification.py")):
        _validate(project_root, editor, path, bound, route_id=GLOBAL_ROUTE)
    # Identity: evidence naming the native (unprojected) capability is refused.
    wrong = {**evidence, "capability_id": flux_capabilities().capability_id}
    path, bound = _bind(project_tmp, report, wrong)
    with pytest.raises(ServedReportError, match="served capability differs"):
        _validate(project_root, editor, path, bound, route_id=GLOBAL_ROUTE)
    # Configuration: a recorded capacity other than the listener's is refused.
    other = copy.deepcopy(report)
    other["served"]["capacity"]["worker_count"] += 1
    path, bound = _bind(project_tmp, other, evidence)
    with pytest.raises(ServedReportError, match="served capacity differs"):
        _validate(project_root, editor, path, bound, route_id=GLOBAL_ROUTE)


def test_the_global_edit_kind_and_the_native_kinds_do_not_stand_in_for_each_other(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    native_binding, native_listener = _route(editor, FLUX_ROUTE)
    native_evidence = _evidence_payload(native_binding, native_listener)
    wrong_kind = _report(
        editor, native_evidence, kind=GLOBAL_EDIT_REPORT_KIND, project_root=project_root
    )
    path, bound = _bind(project_tmp, wrong_kind, native_evidence)
    with pytest.raises(ServedReportError, match="does not match the route"):
        _validate(project_root, editor, path, bound)
    binding, listener = _route(editor, GLOBAL_ROUTE)
    evidence = _global_evidence(binding, listener)
    native_kind = _report(editor, evidence, route_id=GLOBAL_ROUTE, project_root=project_root)
    path, bound = _bind(project_tmp, native_kind, evidence)
    with pytest.raises(ServedReportError, match="does not match the route"):
        _validate(project_root, editor, path, bound, route_id=GLOBAL_ROUTE)


def test_a_report_kind_other_than_the_listener_s_mode_is_refused(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    """WP12-B2e QA P3-2: the hash scope follows the listener, not the report's claim."""

    binding, listener = _route(editor, FLUX_ROUTE)
    assert listener.concurrency_mode == "micro_batch"
    evidence = _evidence_payload(binding, listener)
    # A complete, passing capacity-one report of the capacity-one files for a
    # micro-batch listener: every file digest is current, but it is the wrong scope.
    report = _report(editor, evidence, kind=CAPACITY_ONE_REPORT_KIND, project_root=project_root)
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="not the listener's concurrency mode"):
        _validate(project_root, editor, path, bound)
    # Non-default listener mode: the same report is admitted once the listener runs it.
    capacity_one = listener.model_copy(update={"concurrency_mode": "capacity_one"})
    report["listener"] = capacity_one.model_dump(mode="json")
    path, bound = _bind(project_tmp, report, evidence)
    accepted = _validate(project_root, editor, path, bound, listener=capacity_one)
    assert accepted["listener_mode"] == "capacity_one"


def test_a_stale_report_names_the_changed_files(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    report["implementation_files"]["external_openai_services.py"] = "0" * 64
    report["implementation_files"]["flux_prompt_tokens.py"] = "0" * 64
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(
        ServedReportError,
        match=re.escape(
            "implementation files changed since it ran: "
            "external_openai_services.py, flux_prompt_tokens.py"
        ),
    ):
        _validate(project_root, editor, path, bound)
    report = _report(editor, evidence, project_root=project_root)
    report["implementation_sha256"] = "0" * 64
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="digest does not recompute"):
        _validate(project_root, editor, path, bound)


@pytest.mark.parametrize(
    ("route_id", "kind", "module"),
    [
        (FLUX_ROUTE, MICRO_BATCH_REPORT_KIND, "result_gate.py"),
        (FLUX_ROUTE, MICRO_BATCH_REPORT_KIND, "qwen_service.py"),
        (CAPACITY_ONE_ROUTE, CAPACITY_ONE_REPORT_KIND, "visual_verifier.py"),
        (CAPACITY_ONE_ROUTE, CAPACITY_ONE_REPORT_KIND, "correction_runtime.py"),
    ],
)
def test_a_newly_scoped_module_change_stales_the_report(
    project_root: Path,
    project_tmp: Path,
    editor: EditorSettings,
    monkeypatch: pytest.MonkeyPatch,
    route_id: str,
    kind: ServedReportKind,
    module: str,
) -> None:
    """WP12-B2e (Opus QA P2-1): a WP12-B2d exclusion now in scope stales the report.

    The scope is hashed from a test-owned copy of the package, so the real sources are
    never touched.
    """

    source = Path(served_module.__file__).parent
    copy = project_tmp / "package"
    copy.mkdir()
    for name in kind.implementation_files:
        shutil.copyfile(source / name, copy / name)
    monkeypatch.setattr(served_module, "__file__", str(copy / "images_edit_served_evidence.py"))
    binding, listener = _route(editor, route_id)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, route_id=route_id, kind=kind, project_root=project_root)
    path, bound = _bind(project_tmp, report, evidence)
    assert _validate(project_root, editor, path, bound, route_id=route_id)
    (copy / module).write_bytes((copy / module).read_bytes() + b"\n# changed\n")
    with pytest.raises(
        ServedReportError, match=re.escape(f"implementation files changed since it ran: {module}")
    ):
        _validate(project_root, editor, path, bound, route_id=route_id)


def _set_first_lease_counter(report: dict[str, Any]) -> None:
    lease = report["served"]["gpu_lease"]
    assert lease is not None
    lease["acquired_total"] = 99


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["implementation_files"].pop("cli.py"), "not the current hash scope"),
        (lambda r: r.update(implementation_files=[]), "not the current hash scope"),
        (
            lambda r: r.update(schema_version="images_edit_served_qualification_v4"),
            "report kind or schema is not the current one",
        ),
        # R2 P4a (D3): a v6 report predates the package identity.
        (
            lambda r: r.update(schema_version="images_edit_served_qualification_v6"),
            "report kind or schema is not the current one",
        ),
        # R3-MULTIREF-SIZE (decision 447): a v7 report predates the recorded size policy.
        (
            lambda r: r.update(schema_version="images_edit_served_qualification_v7"),
            "report kind or schema is not the current one",
        ),
        (
            lambda r: r.update(reference_size_policy="per_reference"),
            "another reference size policy",
        ),
        (lambda r: r.pop("reference_size_policy"), "another reference size policy"),
        (lambda r: r.pop("package_identity"), "records no package identity"),
        (lambda r: r.update(package_identity=None), "package identity differs"),
        (lambda r: r.update(package_identity="gguf"), "package identity is not an object"),
        (
            lambda r: r["package_identity"].update(weight_format="safetensors"),
            "package weight format is not the listener's",
        ),
        (
            lambda r: r["package_identity"].update(transformer_digest="0" * 64),
            "names another package than the listener's",
        ),
        (lambda r: r.update(listener_mode="capacity_one"), "report kind or schema"),
        (lambda r: r.update(passed=False), "not a passing live report"),
        (lambda r: r.update(evidence_type="contract_probe"), "not a passing live report"),
        (lambda r: r.update(route_id=None), "names no route"),
        (lambda r: r.update(route_id="sdxl-images-edit"), "qualified another route"),
        (lambda r: r["binding"].update(max_concurrent_requests=1), "other binding settings"),
        (lambda r: r.update(binding=None), "other binding settings"),
        (lambda r: r["listener"].update(source_max_side=1), "other listener settings"),
        (lambda r: r.update(service_id="other-editor"), "names another managed listener"),
        (
            lambda r: r["managed_listener_budget"].update(vram_budget_bytes=(5 << 30) + 1),
            "listener budget differs",
        ),
        (
            lambda r: r["served"]["capabilities"].update(capability_id="other"),
            "served capability differs",
        ),
        (lambda r: r["served"].update(capabilities=None), "served capability differs"),
        (lambda r: r.update(served=None), "served capability differs"),
        # WP12-B2e QA P3-1: the recorded runtime identity.
        (lambda r: r.update(runtime=None), "records no runtime identity"),
        (lambda r: r["runtime"].update(distributions=[]), "records no runtime identity"),
        (
            lambda r: r["runtime"]["distributions"].pop("numpy"),
            "runtime distribution list is not the current one",
        ),
        (
            lambda r: r["runtime"]["distributions"].update(extra_package="1.0"),
            "runtime distribution list is not the current one",
        ),
        (
            lambda r: r["runtime"]["distributions"].update(torch="0.0.1", diffusers="0.0.1"),
            re.escape("its runtime differs from the current one: diffusers, torch"),
        ),
        (
            lambda r: r["runtime"].update(python="2.7.18"),
            re.escape("its runtime differs from the current one: python"),
        ),
        (
            lambda r: r["runtime"].update(os="Plan9", machine="riscv64"),
            re.escape("its runtime differs from the current one: os, machine"),
        ),
        # WP12-B2e QA P3-1: the served listener URL, endpoint, capacity and GPU lease.
        (lambda r: r.update(service_base_url="http://127.0.0.1:1"), "another listener URL"),
        (lambda r: r.pop("service_base_url"), "another listener URL"),
        (
            lambda r: r["served"]["capabilities"].update(max_concurrent_requests=0),
            "not a valid capability",
        ),
        (lambda r: r["served"]["images_edit"].update(extra=True), "Images Edit endpoint differs"),
        (lambda r: r["served"].update(images_edit=None), "Images Edit endpoint differs"),
        (lambda r: r["served"]["capacity"].update(max_batch_size=1), "capacity differs"),
        (lambda r: r["served"]["capacity"].update(worker_count=9), "capacity differs"),
        (lambda r: r["served"].pop("capacity"), "capacity differs"),
        (lambda r: r["served"].update(gpu_lease="dedicated"), "GPU lease differs"),
        # WP12-B2e Opus QA: a report that recorded no lease never matches a leased listener.
        (lambda r: r["served"].update(gpu_lease=None), "GPU lease differs"),
        (lambda r: r["served"].pop("gpu_lease"), "GPU lease differs"),
        (
            lambda r: r["served"].update(
                gpu_lease={"mode": "shared", "lease_timeout_seconds": 1, "slot_gpu_ids": {}}
            ),
            "GPU lease differs",
        ),
    ],
)
def test_a_report_that_does_not_describe_the_current_route_is_refused(
    project_root: Path,
    project_tmp: Path,
    editor: EditorSettings,
    change: Any,
    message: str,
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    change(report)
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match=message):
        _validate(project_root, editor, path, bound)


def test_only_flux_and_qwen_listeners_record_a_package_identity(
    project_root: Path, editor: EditorSettings
) -> None:
    """R2 P4a (D3): SDXL has no package identity; its served report records null."""

    paths = ProjectPaths(project_root)
    _, flux = _route(editor, FLUX_ROUTE)
    _, qwen = _route(editor, CAPACITY_ONE_ROUTE)
    assert served_package_identity(paths, flux)["package_id"] == flux.model_package_id
    assert served_package_identity(paths, qwen)["package_id"] == qwen.model_package_id
    sdxl = flux.model_copy(update={"backend": "sdxl_inpainting"})
    assert served_package_identity(paths, sdxl) is None
    # A listener whose configured manifest is absent fails closed, never records null.
    missing = flux.model_copy(update={"transformer_artifact_manifest_path": None})
    with pytest.raises(ServedReportError, match="package identity is unavailable"):
        served_package_identity(paths, missing)
    # A report of an identity-less listener cannot name a package either.
    evidence = _evidence_payload(*_route(editor, FLUX_ROUTE))
    report = _report(editor, evidence, project_root=project_root)
    with pytest.raises(ServedReportError, match="package identity differs"):
        served_module._require_package_identity(report, paths, sdxl)


@pytest.mark.parametrize("absent", [False, True], ids=["installed", "absent"])
def test_the_runtime_identity_names_every_compared_distribution(
    monkeypatch: pytest.MonkeyPatch, stub_served_runtime_metadata: Any, absent: bool
) -> None:
    assert all(
        value is None or type(value) is str for value in stub_served_runtime_metadata.values()
    )

    if absent:
        stub_version = served_module.importlib.metadata.version

        def version(name: str) -> str:
            if name == "torch":
                raise served_module.importlib.metadata.PackageNotFoundError(name)
            return stub_version(name)

        monkeypatch.setattr(served_module.importlib.metadata, "version", version)

    identity = served_runtime_identity()
    assert set(identity) == {"python", "os", "machine", "distributions", "git_installs"}
    assert set(identity["git_installs"]) == {"weellm", "diffusers"}
    assert all(
        len(item["commit"]) == 40 and item["editable"] is False
        for item in identity["git_installs"].values()
    )
    assert tuple(identity["distributions"]) == SERVED_RUNTIME_DISTRIBUTIONS
    if absent:
        assert identity["distributions"]["torch"] is None
    else:
        assert type(identity["distributions"]["torch"]) is str
    assert all(value is None or type(value) is str for value in identity["distributions"].values())


@pytest.mark.parametrize("change", ["different_commit", "missing_provenance", "editable_changed"])
def test_git_install_provenance_is_required_even_when_versions_match(
    project_root: Path, project_tmp: Path, editor: EditorSettings, change: str
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    if change == "different_commit":
        report["runtime"]["git_installs"]["diffusers"]["commit"] = "a" * 40
        expected = "runtime differs"
    elif change == "missing_provenance":
        report["runtime"].pop("git_installs")
        expected = "no complete Git install provenance"
    else:
        report["runtime"]["git_installs"]["weellm"]["editable"] = True
        expected = "runtime differs"
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match=expected):
        _validate(project_root, editor, path, bound)


@pytest.mark.parametrize(
    "case",
    [
        "wrong_commit",
        "missing_direct_url",
        "absent_distribution",
        "mixed_vcs_and_dir",
        "mixed_vcs_and_dir_not_editable",
        "editable_file_url",
    ],
)
def test_current_git_install_must_match_the_pinned_requirement(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    original = served_module.importlib.metadata.distribution

    class ChangedDistribution:
        def __init__(self, installed: Any) -> None:
            self.installed = installed
            self.version = installed.version

        def read_text(self, name: str) -> str | None:
            text = self.installed.read_text(name)
            if name != "direct_url.json" or case == "missing_direct_url":
                return None if name == "direct_url.json" else text
            assert text is not None
            payload = json.loads(text)
            if case == "wrong_commit":
                payload["vcs_info"]["commit_id"] = "a" * 40
            elif case == "mixed_vcs_and_dir":
                payload["dir_info"] = {"editable": True}
            elif case == "mixed_vcs_and_dir_not_editable":
                payload["dir_info"] = {"editable": False}
            elif case == "editable_file_url":
                payload = {"url": "file:///project/weellm", "dir_info": {"editable": True}}
            return json.dumps(payload)

    def distribution(name: str) -> Any:
        if name == "weellm" and case == "absent_distribution":
            raise served_module.importlib.metadata.PackageNotFoundError(name)
        installed = original(name)
        return ChangedDistribution(installed) if name == "weellm" else installed

    monkeypatch.setattr(served_module.importlib.metadata, "distribution", distribution)
    expected = {
        "mixed_vcs_and_dir": "mixes VCS and directory provenance",
        "mixed_vcs_and_dir_not_editable": "mixes VCS and directory provenance",
        "editable_file_url": "editable Git installation",
    }.get(case, r"weellm.*Git")
    with pytest.raises(ServedReportError, match=expected):
        served_runtime_identity()


def test_a_missing_distribution_is_recorded_and_compared_as_absent(
    project_root: Path,
    project_tmp: Path,
    editor: EditorSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    path, bound = _bind(project_tmp, report, evidence)
    original = served_module.importlib.metadata.version

    def without_gguf(name: str) -> str:
        if name == "gguf":
            raise served_module.importlib.metadata.PackageNotFoundError(name)
        return original(name)

    monkeypatch.setattr(served_module.importlib.metadata, "version", without_gguf)
    assert served_runtime_identity()["distributions"]["gguf"] is None
    with pytest.raises(ServedReportError, match="runtime differs from the current one: gguf"):
        _validate(project_root, editor, path, bound)


def test_the_gpu_lease_is_compared_by_configuration_only(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    # The dev FLUX listener takes a host GPU lease for its one worker slot.
    assert report["served"]["gpu_lease"]["mode"] == "host_lease"
    assert report["served"]["gpu_lease"]["slot_gpu_ids"] == {"0": [0]}
    # Run counters differ from run to run and are not compared.
    _set_first_lease_counter(report)
    report["served"]["gpu_lease"]["held_gpu_ids"] = [0]
    path, bound = _bind(project_tmp, report, evidence)
    assert _validate(project_root, editor, path, bound)
    report["served"]["gpu_lease"]["lease_timeout_seconds"] = 12_345
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="GPU lease differs"):
        _validate(project_root, editor, path, bound)
    # A recorded lease that is missing differs from the listener's.
    report = _report(editor, evidence, project_root=project_root)
    report["served"]["gpu_lease"] = None
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="GPU lease differs"):
        _validate(project_root, editor, path, bound)
    # B3: the pre-B3 lease-free CUDA listener is no longer representable; it is refused.
    payload = listener.model_dump(mode="python")
    payload["gpu_lease"] = None
    with pytest.raises(ValidationError, match="gpu_lease"):
        LocalEditorSettings.model_validate(payload)


def test_listener_settings_that_form_no_served_configuration_are_refused(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    # Test double: an unvalidated copy that no editor-serve could run.
    external = listener.model_copy(update={"deployment_mode": "external"})
    report = _report(editor, evidence, project_root=project_root)
    report["listener"] = external.model_dump(mode="json")
    path, bound = _bind(project_tmp, report, evidence)
    with pytest.raises(ServedReportError, match="form no served configuration"):
        _validate(project_root, editor, path, bound, listener=external)


@pytest.mark.parametrize(
    ("encoded", "message"),
    [
        (b'{"passed": true, "passed": true}', "not valid JSON"),
        (b'{"value": NaN}', "not valid JSON"),
        (b"\xff", "not valid JSON"),
        (b"[]", "root is not an object"),
        (b" " * (MAX_REPORT_BYTES + 1), "missing, too large"),
    ],
    ids=["duplicate-key", "nan", "encoding", "array", "oversized"],
)
def test_a_malformed_report_is_refused(
    project_root: Path,
    project_tmp: Path,
    editor: EditorSettings,
    encoded: bytes,
    message: str,
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    path, bound = _bind(project_tmp, encoded, _evidence_payload(binding, listener))
    with pytest.raises(ServedReportError, match=message):
        _validate(project_root, editor, path, bound)


def test_a_report_other_than_the_bound_one_or_none_is_refused(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    path, bound = _bind(project_tmp, _report(editor, evidence, project_root=project_root), evidence)
    (project_tmp / REPORT_NAME).write_bytes(b"{}")
    with pytest.raises(ServedReportError, match="not the report the evidence binds"):
        _validate(project_root, editor, path, bound)
    (project_tmp / REPORT_NAME).unlink()
    with pytest.raises(ServedReportError, match="missing"):
        _validate(project_root, editor, path, bound)


def test_a_shared_binding_is_qualified_through_a_route_without_its_own(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    routes = {key: value for key, value in editor.openai_images_routes.items() if key != FLUX_ROUTE}
    # Test double of a profile whose FLUX route uses the shared binding (not validated).
    shared = editor.model_copy(update={"openai_images": binding, "openai_images_routes": routes})
    evidence = _evidence_payload(binding, listener)
    path, bound = _bind(project_tmp, _report(editor, evidence, project_root=project_root), evidence)
    accepted = _validate(
        project_root, shared, path, bound, route_id=None, binding=binding, listener=listener
    )
    assert accepted["route_id"] == FLUX_ROUTE
    # A report of a route with its own binding does not qualify the shared one.
    other = _report(editor, evidence, project_root=project_root)
    other["route_id"] = "sdxl-images-edit"
    path, bound = _bind(project_tmp, other, evidence)
    with pytest.raises(ServedReportError, match="qualified another route"):
        _validate(
            project_root, shared, path, bound, route_id=None, binding=binding, listener=listener
        )
    # A report of a route that is not an Images Edit route in this profile.
    other["route_id"] = "flux2-klein"
    path, bound = _bind(project_tmp, other, evidence)
    with pytest.raises(ServedReportError, match="not an Images Edit route"):
        _validate(
            project_root, shared, path, bound, route_id=None, binding=binding, listener=listener
        )


def _composed(
    project_root: Path, editor: EditorSettings, evidence_path: Path, evidence_bytes: bytes
) -> Any:
    """A resolved-settings test double whose FLUX route binds ``evidence_path``."""

    binding = editor.openai_images_routes[FLUX_ROUTE]
    bound = binding.model_copy(
        update={"capability_evidence_sha256": hashlib.sha256(evidence_bytes).hexdigest()}
    )
    routes = {**editor.openai_images_routes, FLUX_ROUTE: bound}
    return SimpleNamespace(
        project_paths=ProjectPaths(project_root),
        settings=SimpleNamespace(
            editor=editor.model_copy(update={"openai_images_routes": routes}),
            # The same criteria the test-owned report is built with (line ~241).
            qualification=TEST_QUALIFICATION,
        ),
        component_paths={f"openai_images_route:{FLUX_ROUTE}:capability_evidence": evidence_path},
    )


def test_composition_accepts_a_current_report_and_refuses_a_stale_one(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    for stale in (False, True):
        report = _report(editor, evidence, project_root=project_root)
        if stale:
            report["implementation_files"]["openai_images_editor.py"] = "0" * 64
        path, bound = _bind(project_tmp, report, evidence)
        encoded = json.dumps(bound.model_dump(mode="json")).encode("utf-8")
        path.write_bytes(encoded)
        resolved = _composed(project_root, editor, path, encoded)
        if not stale:
            config = openai_images_config_from_settings(resolved, FLUX_ROUTE)
            assert config.served_by_managed_flux_listener is True
            continue
        with pytest.raises(
            ExternalServiceConfigurationError,
            match=re.escape(
                "served qualification report is stale or invalid: implementation files "
                "changed since it ran: openai_images_editor.py"
            ),
        ) as caught:
            openai_images_config_from_settings(resolved, FLUX_ROUTE)
        # The private report path and parse context never leak through the chain.
        assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_composition_derives_no_exemption_for_a_relabelled_unserved_flux_binding(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    """WP12-B2d independent QA: the derived flag follows the listener, not the label.

    A FLUX.2 Klein binding that still says ``runtime_id: editor-serve`` but points at a
    loopback URL no listener of this profile serves composes guarded. This kills the
    mutant that derives ``served_by_managed_flux_listener`` from the label alone.
    """

    binding, listener = _route(editor, FLUX_ROUTE)
    # Test double: an unvalidated copy of the dev binding aimed at an unserved URL.
    unserved = binding.model_copy(update={"base_url": "http://127.0.0.1:8199/v1"})
    assert unserved.runtime_id == "editor-serve"
    assert managed_listener_for(editor, unserved.base_url) is None
    evidence = _evidence_payload(unserved, listener)
    path, bound = _bind(project_tmp, b"{}", evidence)
    encoded = json.dumps(bound.model_dump(mode="json")).encode("utf-8")
    path.write_bytes(encoded)
    routes = {**editor.openai_images_routes, FLUX_ROUTE: unserved}
    relabelled = editor.model_copy(update={"openai_images_routes": routes})
    config = openai_images_config_from_settings(
        _composed(project_root, relabelled, path, encoded), FLUX_ROUTE
    )
    assert config.served_by_managed_flux_listener is False
    assert config.requires_prompt_token_guard is True


def test_served_report_refuses_changed_bound_field_and_accepts_changed_excluded_policy(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    binding, listener = _route(editor, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)

    # 1. Base passing report matches.
    report = _report(editor, evidence, project_root=project_root)
    path, bound = _bind(project_tmp, report, evidence)
    assert _validate(project_root, editor, path, bound)

    # 2. Changed bound field in the recorded listener must be refused.
    report_bound_changed = copy.deepcopy(report)
    assert "source_max_side" in report_bound_changed["listener"]
    report_bound_changed["listener"]["source_max_side"] = 1024
    (project_tmp / "bound").mkdir()
    path_bound, bound_ref = _bind(project_tmp / "bound", report_bound_changed, evidence)
    with pytest.raises(ServedReportError, match="it was recorded with other listener settings"):
        _validate(project_root, editor, path_bound, bound_ref)

    # 3. Excluded policy changes (flux_global_edit, images_generations, reference_generation)
    # in recorded report must be accepted without affecting Edit evidence comparison.
    report_excluded_changed = copy.deepcopy(report)
    report_excluded_changed["listener"]["flux_global_edit"] = {"mode": "disabled"}
    report_excluded_changed["listener"]["images_generations"] = {"mode": "disabled"}
    report_excluded_changed["listener"]["reference_generation"] = {"enabled": False}
    (project_tmp / "excluded").mkdir()
    path_excluded, bound_ex = _bind(project_tmp / "excluded", report_excluded_changed, evidence)
    assert _validate(project_root, editor, path_excluded, bound_ex)


def _per_reference_editor(editor: EditorSettings, *, cap: int = 512) -> EditorSettings:
    """The dev FLUX route made a capped two-reference ``per_reference`` route (test-owned)."""

    local = editor.local_services["flux2-klein"].model_copy(
        update={
            "reference_evaluation_enabled": True,
            "reference_hard_limit": 2,
            "reference_soft_limit": 2,
            "max_total_reference_pixels": 1_000_000,
            "max_pixels_per_reference": cap,
            "reference_size_policy": "per_reference",
        }
    )
    binding = editor.openai_images_routes[FLUX_ROUTE].model_copy(
        update={
            "max_reference_images": 2,
            "prompt_projection": "flux_reference_compact_v2",
            "reference_max_pixels": cap,
            "max_raw_reference_pixels": editor.openai_images_routes[FLUX_ROUTE].max_input_pixels,
            "reference_size_policy": "per_reference",
        }
    )
    return editor.model_copy(
        update={
            "local_services": {**editor.local_services, "flux2-klein": local},
            "openai_images_routes": {**editor.openai_images_routes, FLUX_ROUTE: binding},
        }
    )


def _mixed_case(listener: LocalEditorSettings, **changes: Any) -> dict[str, Any]:
    multiple = listener.source_size_multiple
    sizes = [list(size) for size in served_module.mixed_reference_sizes(multiple)]
    return {
        "case": "reference_mixed_sizes",
        "status": 200,
        "reference_count": 2,
        "reference_sizes": sizes,
        "expected_reference_tensor_sizes": served_module.expected_reference_tensor_sizes(
            [tuple(size) for size in sizes]
        ),
        "size_multiple": multiple,
        "pipeline_size_floor": served_module.FLUX_PIPELINE_SIZE_FLOOR,
        "listener_reference_cap": listener.max_pixels_per_reference,
        "candidate_check_passed": True,
        **changes,
    }


def _bound_per_reference_report(
    project_root: Path, project_tmp: Path, editor: EditorSettings, cases: Any
) -> tuple[EditorSettings, Path, OpenAIImagesEditCapabilityEvidence]:
    per_reference = _per_reference_editor(editor)
    binding, listener = _route(per_reference, FLUX_ROUTE)
    evidence = _evidence_payload(binding, listener)
    report = _report(per_reference, evidence, project_root=project_root)
    report["cases"] = cases(listener) if callable(cases) else cases
    path, bound = _bind(project_tmp, report, evidence)
    return per_reference, path, bound


def test_a_per_reference_report_is_accepted_only_with_its_mixed_size_case(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    """Decision 449: the mixed-size case is required and verified when the report loads."""

    per_reference, path, bound = _bound_per_reference_report(
        project_root, project_tmp, editor, lambda listener: [_mixed_case(listener)]
    )
    assert _validate(project_root, per_reference, path, bound)["route_id"] == FLUX_ROUTE
    for cases, message in (
        ([], "exactly one mixed-size reference case"),
        (None, "exactly one mixed-size reference case"),
        ([{"case": "reference", "status": 200}], "exactly one mixed-size reference case"),
    ):
        (project_tmp / "refused").mkdir(exist_ok=True)
        per_reference, path, bound = _bound_per_reference_report(
            project_root, project_tmp / "refused", editor, cases
        )
        with pytest.raises(ServedReportError, match=message):
            _validate(project_root, per_reference, path, bound)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"status": 422}, "accepted, checked request"),
        ({"candidate_check_passed": False}, "accepted, checked request"),
        ({"candidate_check_passed": 1}, "accepted, checked request"),
        ({"reference_count": 1}, "accepted, checked request"),
        ({"size_multiple": 4}, "accepted, checked request"),
        ({"pipeline_size_floor": 8}, "accepted, checked request"),
        ({"listener_reference_cap": 511}, "accepted, checked request"),
        ({"reference_sizes": [[32, 16]]}, "two reference sizes"),
        ({"reference_sizes": [[32, 16], [16, 32], [16, 32]]}, "two reference sizes"),
        ({"reference_sizes": [[32, 16], [True, 32]]}, "two reference sizes"),
        ({"reference_sizes": [[32, 16], [16.0, 32]]}, "two reference sizes"),
        ({"reference_sizes": [[32, 16], [32, 16]]}, "landscape and one portrait"),
        ({"reference_sizes": [[16, 16], [32, 32]]}, "landscape and one portrait"),
        (
            {
                "reference_sizes": [[40, 8], [8, 40]],
                "expected_reference_tensor_sizes": [[40, 8], [8, 40]],
            },
            "would floor",
        ),
        (
            {
                "reference_sizes": [[64, 32], [32, 64]],
                "expected_reference_tensor_sizes": [[64, 32], [32, 64]],
            },
            "exceeds the listener's reference cap",
        ),
        ({"expected_reference_tensor_sizes": [[32, 16], [16, 16]]}, "tensor size other"),
        ({"expected_reference_tensor_sizes": [[16, 16], [16, 16]]}, "tensor size other"),
        ({"expected_reference_tensor_sizes": None}, "tensor size other"),
    ],
)
def test_a_malformed_mixed_size_case_is_refused_on_load(
    project_root: Path,
    project_tmp: Path,
    editor: EditorSettings,
    change: dict[str, Any],
    message: str,
) -> None:
    per_reference, path, bound = _bound_per_reference_report(
        project_root, project_tmp, editor, lambda listener: [_mixed_case(listener, **change)]
    )
    with pytest.raises(ServedReportError, match=message):
        _validate(project_root, per_reference, path, bound)


def test_a_duplicate_mixed_size_case_and_a_case_on_a_one_size_route_are_refused(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    per_reference, path, bound = _bound_per_reference_report(
        project_root,
        project_tmp,
        editor,
        lambda listener: [_mixed_case(listener), _mixed_case(listener)],
    )
    with pytest.raises(ServedReportError, match="exactly one mixed-size reference case"):
        _validate(project_root, per_reference, path, bound)
    # The dev FLUX route is not a capped per_reference route: it does not carry the case.
    binding, listener = _route(editor, FLUX_ROUTE)
    assert binding.reference_size_policy != "per_reference"
    evidence = _evidence_payload(binding, listener)
    report = _report(editor, evidence, project_root=project_root)
    (project_tmp / "plain").mkdir()
    path, bound = _bind(project_tmp / "plain", report, evidence)
    assert _validate(project_root, editor, path, bound)["route_id"] == FLUX_ROUTE
    report["cases"] = [_mixed_case(listener)]
    path, bound = _bind(project_tmp / "plain", report, evidence)
    with pytest.raises(ServedReportError, match="does not qualify"):
        _validate(project_root, editor, path, bound)


def test_a_single_reference_slot_per_reference_report_needs_no_mixed_case(
    project_root: Path, project_tmp: Path, editor: EditorSettings
) -> None:
    """One slot cannot hold two sizes: the case is required only from two references."""

    per_reference = _per_reference_editor(editor)
    local = per_reference.local_services["flux2-klein"].model_copy(
        update={"reference_hard_limit": 1, "reference_soft_limit": 1}
    )
    binding = per_reference.openai_images_routes[FLUX_ROUTE].model_copy(
        update={"max_reference_images": 1}
    )
    single = per_reference.model_copy(
        update={
            "local_services": {**per_reference.local_services, "flux2-klein": local},
            "openai_images_routes": {**per_reference.openai_images_routes, FLUX_ROUTE: binding},
        }
    )
    resolved_binding, listener = _route(single, FLUX_ROUTE)
    assert not served_module.mixed_reference_case_required("per_reference", listener, 1)
    evidence = _evidence_payload(resolved_binding, listener)
    report = _report(single, evidence, project_root=project_root)
    path, bound = _bind(project_tmp, report, evidence)
    assert _validate(project_root, single, path, bound)["route_id"] == FLUX_ROUTE


def test_the_required_case_is_scoped_to_a_capped_two_slot_per_reference_listener(
    editor: EditorSettings,
) -> None:
    listener = _per_reference_editor(editor).local_services["flux2-klein"]
    required = served_module.mixed_reference_case_required
    assert required("per_reference", listener, 2)
    assert not required("one_size", listener, 2)
    assert not required(None, listener, 2)
    assert not required("per_reference", listener, 1)
    for update in (
        {"max_pixels_per_reference": None},
        {"reference_evaluation_enabled": False},
        {"reference_hard_limit": 1},
    ):
        assert not required("per_reference", listener.model_copy(update=update), 2)

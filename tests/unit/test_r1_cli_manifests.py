"""Strict file-artifact tests for the R1 smoke and reviewed replay commands."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

import image_correction.r1_cli_manifests as manifest_module
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.config import load_runtime_settings
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.paths import ProjectPaths
from image_correction.r1_cli_manifests import (
    R1ManifestError,
    import_verify_replay_manifest,
    load_editor_live_smoke_manifest,
    resolve_managed_output_path,
    runtime_settings_sha256,
    write_editor_live_smoke_manifest,
)
from image_correction.visual_verifier import VisualVerificationRequest


def _png(path: Path, color: tuple[int, int, int]) -> bytes:
    Image.new("RGB", (3, 2), color).save(path, format="PNG")
    return path.read_bytes()


def _descriptor(image_id: str, role: str, data: bytes) -> dict[str, object]:
    return {
        "image_id": image_id,
        "role": role,
        "sha256": hashlib.sha256(data).hexdigest(),
        "media_type": "image/png",
        "size": {"width": 3, "height": 2},
        "byte_count": len(data),
    }


def _resolved(project_root: Path) -> object:
    return load_runtime_settings(project_root / "configs" / "dev.yaml", project_root)


# The manifests must live under the configured `runs/` output root, so these
# tests cannot use pytest's tmp_path; each created directory is removed after
# the test instead of accumulating in the real project `runs/` folder.
_CREATED_RUN_DIRS: list[Path] = []


@pytest.fixture(autouse=True)
def _remove_created_run_dirs() -> Iterator[None]:
    yield
    while _CREATED_RUN_DIRS:
        shutil.rmtree(_CREATED_RUN_DIRS.pop(), ignore_errors=True)


def _run_dir(project_root: Path) -> Path:
    path = project_root / "runs" / f"r1-cli-artifact-test-{uuid4().hex}"
    path.mkdir(parents=True)
    _CREATED_RUN_DIRS.append(path)
    return path


def _plan_payload(*, reference_ids: list[str] | None = None) -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "req-1",
                "kind": "entity",
                "text": "A red cap is present.",
                "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "red cap"},
                "depends_on": [],
                "status": "violated",
                "evidence": "The required red cap is absent.",
                "observation_type": "not_observed",
            }
        ],
        "entities": [
            {
                "id": "entity-1",
                "description": "the person",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "region-1",
                "kind": "existing",
                "target_entity_ids": ["entity-1"],
                "sam_text": "person",
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Localize the person before adding the cap.",
            }
        ],
        "edits": [
            {
                "id": "edit-1",
                "requirement_ids": ["req-1"],
                "operation": "attribute",
                "target_entity_ids": ["entity-1"],
                "region_ids": ["region-1"],
                "reference_ids": reference_ids or [],
                "change_instruction": "Add the requested red cap.",
                "preserve_content": ["Preserve the person's identity."],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "The missing cap is assigned to one local edit.",
    }


def _write_verify_manifest(
    project_root: Path,
    *,
    include_reference: bool = False,
) -> tuple[object, Path]:
    resolved = _resolved(project_root)
    root = _run_dir(project_root)
    source = _png(root / "source.png", (10, 20, 30))
    candidate = _png(root / "candidate.png", (30, 20, 10))
    reference = _png(root / "reference.png", (20, 30, 10)) if include_reference else None
    prompt = "A person wearing a red cap"
    source_sha = hashlib.sha256(source).hexdigest()
    config_sha = runtime_settings_sha256(resolved)
    context = {
        "original_prompt": prompt,
        "user_selection_sources": {},
        "approved_standard_sources": {},
        "system_default_sources": {},
        "knowledge_candidate_ids": [],
        "reference_ids": ["reference-1"] if include_reference else [],
        "reference_requirement_allowlist": (
            {"reference-1": ["req-1"]} if include_reference else {}
        ),
        "policy": {},
    }
    plan_data = _plan_payload(reference_ids=["reference-1"] if include_reference else None)
    validated_plan = AuditPlan.validate_payload(
        plan_data, context=AuditPlanValidationContext.model_validate(context)
    )
    plan_sha256 = canonical_plan_sha256(validated_plan)
    request_id = f"edit-{plan_sha256[:24]}"
    preservation_text = "Preserve the person's identity."
    preservation_id = f"preserve-{hashlib.sha256(preservation_text.encode()).hexdigest()[:24]}"
    plan_artifact = {
        "plan": plan_data,
        "provenance": {
            "replay_id": "planner-replay-1",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen35-2b",
            "prompt_revision": "V06",
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "source_sha256": source_sha,
            "config_sha256": config_sha,
            "plan_sha256": plan_sha256,
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    source_descriptor = _descriptor("source-1", "source", source)
    candidate_descriptor = _descriptor("candidate-1", "candidate", candidate)
    reference_descriptor = (
        _descriptor("reference-image-1", "reference", reference) if reference is not None else None
    )
    visual_references = (
        [
            {
                "reference_id": "reference-1",
                "image": {"descriptor": reference_descriptor, "data": reference},
                "role_description": "Approved appearance reference.",
                "requirement_ids": ["req-1"],
                "preservation_ids": [],
            }
        ]
        if reference is not None
        else []
    )
    visual_request = VisualVerificationRequest.model_validate(
        {
            "request_id": request_id,
            "original_prompt": prompt,
            "requirements": [
                {
                    "requirement_id": "req-1",
                    "kind": "entity",
                    "text": "A red cap is present.",
                    "mandatory": True,
                }
            ],
            "preservation_goals": [
                {
                    "preservation_id": preservation_id,
                    "text": preservation_text,
                    "mandatory": True,
                }
            ],
            "applicable_knowledge": {},
            "region_scope_summary": {
                "region-1": {
                    "support_kind": "visible",
                    "description": "Localize the person before adding the cap.",
                    "requirement_ids": ["req-1"],
                    "edit_ids": ["edit-1"],
                }
            },
            "source": {"descriptor": source_descriptor, "data": source},
            "candidate": {"descriptor": candidate_descriptor, "data": candidate},
            "references": visual_references,
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen35-2b",
        }
    )
    from image_correction.r1_cli_manifests import _replay_verifier

    call = _replay_verifier(resolved).build_call(visual_request)
    manifest = {
        "schema_version": "r1-verify-replay-v1",
        "config_sha256": config_sha,
        "planner": {
            "context": context,
            "expectations": {
                "evidence_source": "qwen_live",
                "planner_provider_id": "qwen",
                "planner_model_id": "qwen35-2b",
                "reviewed_by": "reviewer-1",
                "prompt_revision": "V06",
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "source_sha256": source_sha,
                "config_sha256": config_sha,
            },
            "reference_identities": (
                [
                    {
                        "reference_id": "reference-1",
                        "sha256": hashlib.sha256(reference).hexdigest(),
                        "role_description": "Approved appearance reference.",
                    }
                ]
                if reference is not None
                else []
            ),
            "artifact": plan_artifact,
        },
        "visual": {
            "request_id": request_id,
            "original_prompt": prompt,
            "requirements": [
                {
                    "requirement_id": "req-1",
                    "kind": "entity",
                    "text": "A red cap is present.",
                    "mandatory": True,
                }
            ],
            "preservation_goals": [
                {
                    "preservation_id": preservation_id,
                    "text": preservation_text,
                    "mandatory": True,
                }
            ],
            "applicable_knowledge": {},
            "region_scope_summary": {
                "region-1": {
                    "support_kind": "visible",
                    "description": "Localize the person before adding the cap.",
                    "requirement_ids": ["req-1"],
                    "edit_ids": ["edit-1"],
                }
            },
            "source": {"path": f"runs/{root.name}/source.png", "descriptor": source_descriptor},
            "candidate": {
                "path": f"runs/{root.name}/candidate.png",
                "descriptor": candidate_descriptor,
            },
            "references": (
                [
                    {
                        "reference_id": "reference-1",
                        "image": {
                            "path": f"runs/{root.name}/reference.png",
                            "descriptor": reference_descriptor,
                        },
                        "role_description": "Approved appearance reference.",
                        "requirement_ids": ["req-1"],
                        "preservation_ids": [],
                    }
                ]
                if reference is not None
                else []
            ),
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen35-2b",
            "replay": {
                "evidence_source": "luna_agent_simulation",
                "reviewer_id": "reviewer-1",
                "reviewed": True,
                "prompt_sha256": call.prompt_sha256,
                "image_manifest_sha256": call.image_manifest_sha256,
                "source_sha256": source_sha,
                "candidate_sha256": hashlib.sha256(candidate).hexdigest(),
                "payload": {
                    "schema_version": "0.5",
                    "stage": "verify",
                    "checks": [
                        {"requirement_id": "req-1", "status": "satisfied", "evidence": "Visible."}
                    ],
                    "preservation_checks": [
                        {
                            "preservation_id": preservation_id,
                            "status": "passed",
                            "evidence": "Identity is preserved.",
                        }
                    ],
                    "new_issues": [],
                    "uncertainties": [],
                    "recommendation": "accept",
                },
            },
        },
    }
    path = root / "replay.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return resolved, path


def test_verify_replay_imports_frozen_plan_and_luna_evidence_without_live_call(
    project_root: Path,
) -> None:
    resolved, path = _write_verify_manifest(project_root)

    result = import_verify_replay_manifest(resolved, path)

    assert result.verification_count == 1
    assert result.luna_replay_count == 1
    assert result.report.provenance.evidence_source == "luna_agent_simulation"


def test_verify_replay_rejects_changed_binary_and_stale_configuration(project_root: Path) -> None:
    resolved, path = _write_verify_manifest(project_root)
    candidate = path.parent / "candidate.png"
    candidate.write_bytes(b"changed")

    with pytest.raises(R1ManifestError, match="image artifact"):
        import_verify_replay_manifest(resolved, path)

    _, fresh_path = _write_verify_manifest(project_root)
    value = json.loads(fresh_path.read_text(encoding="utf-8"))
    value["config_sha256"] = "0" * 64
    fresh_path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(R1ManifestError, match="stale"):
        import_verify_replay_manifest(resolved, fresh_path)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda value: value["visual"]["requirements"][0].update(
                {"text": "A blue cap is present."}
            ),
            "requirements",
        ),
        (
            lambda value: value["visual"]["preservation_goals"][0].update({"mandatory": False}),
            "preservation",
        ),
        (
            lambda value: value["visual"].update({"request_id": "unbound-request"}),
            "request identity",
        ),
        (
            lambda value: value["visual"].update({"region_scope_summary": {}}),
            "regions",
        ),
    ],
)
def test_verify_replay_rejects_semantic_plan_visual_mismatch(
    project_root: Path,
    mutate: object,
    message: str,
) -> None:
    resolved, path = _write_verify_manifest(project_root)
    value = json.loads(path.read_text(encoding="utf-8"))
    assert callable(mutate)
    mutate(value)
    path.write_text(json.dumps(value), encoding="utf-8")

    with pytest.raises(R1ManifestError, match=message):
        import_verify_replay_manifest(resolved, path)


def test_verify_replay_binds_reference_id_to_trusted_bytes(project_root: Path) -> None:
    resolved, path = _write_verify_manifest(project_root, include_reference=True)
    assert import_verify_replay_manifest(resolved, path).verification_count == 1
    value = json.loads(path.read_text(encoding="utf-8"))
    replacement = _png(path.parent / "replacement.png", (90, 80, 70))
    value["visual"]["references"][0]["image"] = {
        "path": f"runs/{path.parent.name}/replacement.png",
        "descriptor": _descriptor("replacement-1", "reference", replacement),
    }
    path.write_text(json.dumps(value), encoding="utf-8")

    with pytest.raises(R1ManifestError, match="reference assignments"):
        import_verify_replay_manifest(resolved, path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("role_description", "Unreviewed identity authority."),
        ("preservation_ids", ["preserve-unreviewed"]),
    ],
)
def test_verify_replay_rejects_unreviewed_reference_semantics(
    project_root: Path,
    field: str,
    value: object,
) -> None:
    resolved, path = _write_verify_manifest(project_root, include_reference=True)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["visual"]["references"][0][field] = value
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(R1ManifestError, match="reference assignments"):
        import_verify_replay_manifest(resolved, path)


def test_editor_manifest_rejects_path_escape_and_hash_mismatch(project_root: Path) -> None:
    resolved = _resolved(project_root)
    root = _run_dir(project_root)
    source = _png(root / "source.png", (1, 2, 3))
    manifest = {
        "schema_version": "r1-editor-live-smoke-v1",
        "service_id": "sdxl-editor",
        "backend": "sdxl_inpainting",
        "config_sha256": runtime_settings_sha256(resolved),
        "source": {
            "path": "../source.png",
            "descriptor": _descriptor("source-1", "source", source),
        },
    }
    path = root / "editor.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(R1ManifestError, match="command manifest"):
        load_editor_live_smoke_manifest(resolved, path)

    manifest["source"]["path"] = f"runs/{root.name}/source.png"  # type: ignore[index]
    manifest["source"]["descriptor"]["sha256"] = "f" * 64  # type: ignore[index]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(R1ManifestError, match="image artifact"):
        load_editor_live_smoke_manifest(resolved, path)


def test_editor_manifest_writer_binds_the_source_and_round_trips(project_root: Path) -> None:
    """R2 P4a: ``editor-live-smoke-manifest`` writes what the smoke loader accepts."""

    resolved = _resolved(project_root)
    root = _run_dir(project_root)
    source = _png(root / "source.png", (1, 2, 3))
    relative = f"runs/{root.name}"
    manifest = write_editor_live_smoke_manifest(
        resolved,
        service_id="sdxl-editor",
        source_path=f"{relative}/source.png",
        manifest_path=f"{relative}/editor.json",
    )
    assert manifest.config_sha256 == runtime_settings_sha256(resolved)
    assert manifest.source.path == f"{relative}/source.png"
    assert manifest.source.descriptor.sha256 == hashlib.sha256(source).hexdigest()
    assert (manifest.source.descriptor.size.width, manifest.source.descriptor.size.height) == (3, 2)
    assert load_editor_live_smoke_manifest(resolved, root / "editor.json") == manifest
    written = (root / "editor.json").read_bytes()
    with pytest.raises(R1ManifestError, match="exclusively"):
        write_editor_live_smoke_manifest(
            resolved,
            service_id="sdxl-editor",
            source_path=f"{relative}/source.png",
            manifest_path=f"{relative}/editor.json",
        )
    assert (root / "editor.json").read_bytes() == written
    with pytest.raises(R1ManifestError, match="selected managed SDXL service"):
        write_editor_live_smoke_manifest(
            resolved,
            service_id="flux2-klein-editor",
            source_path=f"{relative}/source.png",
            manifest_path=f"{relative}/other.json",
        )
    for source_path, manifest_path in (
        ("configs/dev.yaml", f"{relative}/other.json"),
        (f"{relative}/missing.png", f"{relative}/other.json"),
        (f"{relative}/source.png", "configs/other.json"),
    ):
        with pytest.raises(R1ManifestError, match=r"(output root|source is invalid)"):
            write_editor_live_smoke_manifest(
                resolved,
                service_id="sdxl-editor",
                source_path=source_path,
                manifest_path=manifest_path,
            )
    assert not (root / "other.json").exists()
    assert not (project_root / "configs" / "other.json").exists()


def _bilevel_png(path: Path, size: tuple[int, int]) -> bytes:
    """A large but tiny-to-store PNG; the header bound is checked without decoding."""

    Image.new("1", size).save(path, format="PNG")
    return path.read_bytes()


def test_editor_manifest_is_bounded_by_the_selected_editor_not_correction(
    project_root: Path,
) -> None:
    """R2 P4a R4: the writer and its loader use the editor's ``max_image_pixels``."""

    resolved = _resolved(project_root)
    settings = resolved.settings  # type: ignore[attr-defined]
    editor_bound = settings.editor.local.max_image_pixels
    correction_bound = settings.correction.service.max_image_pixels
    assert editor_bound == 4096 * 4096 < 4097 * 4096 <= correction_bound
    root = _run_dir(project_root)
    relative = f"runs/{root.name}"
    _bilevel_png(root / "at-bound.png", (4096, 4096))
    accepted = write_editor_live_smoke_manifest(
        resolved,
        service_id="sdxl-editor",
        source_path=f"{relative}/at-bound.png",
        manifest_path=f"{relative}/at-bound.json",
    )
    assert (accepted.source.descriptor.size.width, accepted.source.descriptor.size.height) == (
        4096,
        4096,
    )
    over = _bilevel_png(root / "over.png", (4097, 4096))
    with pytest.raises(R1ManifestError, match="source is invalid"):
        write_editor_live_smoke_manifest(
            resolved,
            service_id="sdxl-editor",
            source_path=f"{relative}/over.png",
            manifest_path=f"{relative}/over.json",
        )
    assert not (root / "over.json").exists()
    # A hand-written manifest naming the same source is refused by the loader too.
    descriptor = _descriptor("source-1", "source", over)
    descriptor["size"] = {"width": 4097, "height": 4096}
    manifest = {
        "schema_version": "r1-editor-live-smoke-v1",
        "service_id": "sdxl-editor",
        "backend": "sdxl_inpainting",
        "config_sha256": runtime_settings_sha256(resolved),
        "source": {"path": f"{relative}/over.png", "descriptor": descriptor},
    }
    (root / "hand.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(R1ManifestError, match="image artifact"):
        load_editor_live_smoke_manifest(resolved, root / "hand.json")


def test_editor_manifest_writer_accepts_a_standalone_editor_profile(project_root: Path) -> None:
    """R2 P4a R4: an editor-only profile has no correction block and still works."""

    resolved = load_runtime_settings("configs/services/editor-sdxl.example.yaml", project_root)
    assert resolved.settings.correction is None
    root = _run_dir(project_root)
    relative = f"runs/{root.name}"
    source = _png(root / "source.png", (4, 5, 6))
    manifest = write_editor_live_smoke_manifest(
        resolved,
        service_id="sdxl-editor",
        source_path=f"{relative}/source.png",
        manifest_path=f"{relative}/editor.json",
    )
    assert manifest.config_sha256 == runtime_settings_sha256(resolved)
    assert manifest.source.descriptor.sha256 == hashlib.sha256(source).hexdigest()
    assert load_editor_live_smoke_manifest(resolved, root / "editor.json") == manifest


def test_editor_manifest_rejects_hash_valid_non_image_bytes(project_root: Path) -> None:
    resolved = _resolved(project_root)
    root = _run_dir(project_root)
    source = b"not-an-image-but-hash-valid"
    (root / "source.bin").write_bytes(source)
    manifest = {
        "schema_version": "r1-editor-live-smoke-v1",
        "service_id": "sdxl-editor",
        "backend": "sdxl_inpainting",
        "config_sha256": runtime_settings_sha256(resolved),
        "source": {
            "path": f"runs/{root.name}/source.bin",
            "descriptor": _descriptor("source-1", "source", source),
        },
    }
    path = root / "editor.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(R1ManifestError, match="image artifact"):
        load_editor_live_smoke_manifest(resolved, path)


def test_manifest_read_rejects_oversize_replacement_before_open(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, path = _write_verify_manifest(project_root)
    original_open = Path.open
    replaced = False

    def replacing_open(self: Path, *args: object, **kwargs: object):
        nonlocal replaced
        if self == path and not replaced:
            replaced = True
            self.write_bytes(b"x" * (manifest_module.MAX_MANIFEST_BYTES + 1))
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", replacing_open)
    with pytest.raises(R1ManifestError, match="command manifest"):
        import_verify_replay_manifest(resolved, path)


def test_image_read_rejects_size_changing_replacement_before_open(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, path = _write_verify_manifest(project_root)
    source = path.parent / "source.png"
    original_open = Path.open
    replaced = False

    def replacing_open(self: Path, *args: object, **kwargs: object):
        nonlocal replaced
        if self == source and not replaced:
            replaced = True
            self.write_bytes(b"x" * 100_000)
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", replacing_open)
    with pytest.raises(R1ManifestError, match="image artifact"):
        import_verify_replay_manifest(resolved, path)


def test_r1_artifacts_must_use_the_configured_output_root(project_root: Path) -> None:
    output_name = f"r1-managed-output-{uuid4().hex}"
    configured_output = project_root / "runs" / output_name
    configured_output.mkdir()
    _CREATED_RUN_DIRS.append(configured_output)
    resolved = type(
        "Resolved",
        (),
        {
            "project_paths": ProjectPaths(project_root),
            "managed_paths": {"output_root": configured_output},
        },
    )()

    assert resolve_managed_output_path(resolved, f"runs/{output_name}/result.json") == (
        configured_output / "result.json"
    )
    with pytest.raises(R1ManifestError, match="configured output"):
        resolve_managed_output_path(resolved, "runs/other/result.json")

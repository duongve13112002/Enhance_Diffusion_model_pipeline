"""Authorization regressions reproduced by the two cur809 reviewers."""

from __future__ import annotations

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier, BrokenBarrierError, Event
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction import knowledge_curator_cli as cli
from image_correction import knowledge_curator_prescreen as screen
from image_correction.knowledge_api import ReviewDecisionBody, reviewed_revision
from image_correction.knowledge_contracts import AuditAction, ConceptPayload, KnowledgeAuditEvent
from image_correction.knowledge_curator_import import PROFILE_SECTION, CuratorImportError, utc_now
from image_correction.knowledge_curator_manifest import (
    prepare_folder_manifest,
    prescreen_profile_digest,
)
from image_correction.knowledge_curator_review import decide_records_batched
from image_correction.knowledge_infor_import import plan_infor_import
from image_correction.knowledge_store import KnowledgeStore
from tests.knowledge_curator_support import import_profile_payload, link_directory, png_bytes
from tests.unit.test_knowledge_curator_manifest import (
    CURATOR,
    RIGHTS,
    ConsoleDouble,
    VaultDouble,
    _seed_decisions,
    cli_run,
    source_at,
)
from tests.unit.test_knowledge_curator_manifest import scratch_store as manifest_store_fixture

PREFIX = ["--config", "injected", "--profile", "injected"]
scratch_store = manifest_store_fixture


def test_f1_unpreviewed_selection_refuses(
    scratch_store: Any, project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_decisions(scratch_store, project_root, project_tmp / "first")
    store, runtime, profile = scratch_store
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: VaultDouble())
    console = ConsoleDouble()
    args = cli._parser().parse_args(
        [*PREFIX, "decide", "--all-pending", "--approve", "--curator", CURATOR]
    )
    with pytest.raises(CuratorImportError, match="preview"):
        cli._run_decide(args, project_root, profile, console, None)
    assert not console.prompts
    assert not any(event.action is AuditAction.REVISE for event in store.list_audit_events(100))


@pytest.mark.parametrize("during_pin", (False, True))
def test_f1_exact_preview_refuses_added_drafts(
    during_pin: bool,
    scratch_store: Any,
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original = _seed_decisions(scratch_store, project_root, project_tmp / "first")
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "later", topic="New topic", images=1, seed=70)
    plan = plan_infor_import(
        profile,
        project_root=project_root,
        source_dir=source,
        rights_class=RIGHTS,
        limits=runtime.import_limits,
        now=utc_now(),
    )
    old_ids = {record.record_id for record in original}
    extra = tuple(record for record in plan.records if record.record_id not in old_ids)
    assert len(extra) == 8

    def add() -> None:
        store.create_versions(
            extra,
            actor_id=profile.importer_id,
            idempotency_key="added-drafts",
            expected_heads={record.record_id: None for record in extra},
        )

    class AddOnPin(VaultDouble):
        def verify(self, console: ConsoleDouble, **kwargs: Any) -> None:
            super().verify(console, **kwargs)
            add()

    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    monkeypatch.setattr(cli, "_vault", lambda *_: AddOnPin() if during_pin else VaultDouble())
    console = ConsoleDouble()
    flags = [*PREFIX, "decide", "--all-pending", "--approve", "--curator", CURATOR]
    assert (
        cli._run_decide(
            cli._parser().parse_args([*flags, "--preview"]), project_root, profile, console, None
        )
        == cli.EXIT_OK
    )
    shown = json.loads(capsys.readouterr().out)
    assert {row["record_id"] for row in shown["records"]} == old_ids
    assert shown["effective_rights"]
    if not during_pin:
        add()
    args = cli._parser().parse_args([*flags, "--expect-preview-id", shown["preview_id"]])
    if during_pin:
        assert cli._run_decide(args, project_root, profile, console, None) == cli.EXIT_REFUSED
        report = json.loads(capsys.readouterr().out)
        assert report["results"] == []
        assert report["refusal"]["chunk_index"] == 0
        assert report["refusal"]["type"] == "KnowledgeAuthorizationChangedError"
    else:
        with pytest.raises(CuratorImportError, match="preview changed"):
            cli._run_decide(args, project_root, profile, console, None)
    assert len(console.prompts) == int(during_pin)
    assert not any(row.action is AuditAction.REVISE for row in store.list_audit_events(100))


def test_f1_main_binds_raw_profile_bytes_across_pin(
    scratch_store: Any,
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed_decisions(scratch_store, project_root, project_tmp / "inputs")
    store, runtime, profile = scratch_store
    profiles = project_tmp / "configs"
    profiles.mkdir()
    profile_file = profiles / "curator.yaml"
    profile_file.write_text(
        yaml.safe_dump({PROFILE_SECTION: import_profile_payload(profile, mode="json")}),
        encoding="utf-8",
    )
    (profiles / "runtime.yaml").write_bytes(b"synthetic runtime bytes")

    def runtime_for_test(root: Path, config: str, *, encoded: bytes) -> Any:
        assert root == project_tmp and config == "configs/runtime.yaml"
        assert encoded == b"synthetic runtime bytes"
        return runtime, store

    class EditOnPin(VaultDouble):
        def verify(self, console: ConsoleDouble, **kwargs: Any) -> None:
            super().verify(console, **kwargs)
            profile_file.write_bytes(profile_file.read_bytes() + b"\n# profile changed\n")

    monkeypatch.setattr(cli, "_runtime", runtime_for_test)
    monkeypatch.setattr(cli, "_vault", lambda *_: EditOnPin())
    flags = [
        "--project-root",
        str(project_tmp),
        "--config",
        "configs/runtime.yaml",
        "--profile",
        "configs/curator.yaml",
        "decide",
        "--all-pending",
        "--approve",
        "--curator",
        CURATOR,
    ]
    console = ConsoleDouble()
    assert cli._main([*flags, "--preview"], console=console) == cli.EXIT_OK
    shown = json.loads(capsys.readouterr().out)
    assert (
        cli._main([*flags, "--expect-preview-id", shown["preview_id"]], console=console)
        == cli.EXIT_REFUSED
    )
    assert "CuratorPreviewError" in capsys.readouterr().err
    assert len(console.prompts) == 1
    assert not any(row.action is AuditAction.REVISE for row in store.list_audit_events(100))


@pytest.mark.parametrize("change", ["added", "removed", "changed", "directory"])
def test_f2_pin_time_source_drift_refuses_grant(
    change: str,
    scratch_store: Any,
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    args = ("--source", str(source), "--rights-class", RIGHTS)
    monkeypatch.setattr(cli, "_runtime", lambda *_: (runtime, store))
    assert cli_run(project_root, profile, ConsoleDouble(), "plan-folder-manifest", *args) == 0
    manifest = json.loads(capsys.readouterr().out)["manifest_id"]

    class ChangeOnPrompt(VaultDouble):
        def verify(self, console: ConsoleDouble, **kwargs: Any) -> None:
            super().verify(console, **kwargs)
            folder = source / "Bánh_Bột_Lọc"
            image = folder / "0.png"
            if change == "added":
                image.with_name("extra.png").write_bytes(png_bytes((10, 60, 80)))
            elif change == "removed":
                image.unlink()
            elif change == "changed":
                image.write_bytes(png_bytes((10, 60, 80)))
            else:
                moved = folder.rename(project_tmp / "original")
                shutil.copytree(moved, folder)

    monkeypatch.setattr(cli, "_vault", lambda *_: ChangeOnPrompt())
    console = ConsoleDouble()
    with pytest.raises(CuratorImportError, match="changed"):
        cli_run(
            project_root,
            profile,
            console,
            "approve-folder-manifest",
            *args,
            "--expect-manifest-id",
            manifest,
            "--curator",
            CURATOR,
        )
    assert len(console.prompts) == 1
    assert store.manifest_approval(manifest, max_bytes=profile.manifest_max_bytes) is None
    assert not store.list_audit_events(100)


@pytest.mark.parametrize("limit", (None, 2))
def test_f3_attach_selects_first_five_filenames(
    limit: int | None, scratch_store: Any, project_root: Path, project_tmp: Path
) -> None:
    store, runtime, profile = scratch_store
    initial = source_at(project_tmp / "first", images=1)
    with prepare_folder_manifest(
        project_root, str(initial), RIGHTS, {}, profile, runtime, store
    ) as plan:
        concept = next(
            record for record in plan.plan.records if isinstance(record.payload, ConceptPayload)
        )
    store.create_version(
        concept,
        actor_id=profile.importer_id,
        idempotency_key="draft-concept",
        expected_version_id=None,
    )
    approved = reviewed_revision(concept, CURATOR, ReviewDecisionBody(state="approved"))
    store.create_version(
        approved,
        actor_id=CURATOR,
        idempotency_key="approve-concept",
        expected_version_id=concept.version_id,
    )
    source = source_at(project_tmp / "source", topic="New topic", images=6, seed=100)
    if limit is not None:
        profile = type(profile).model_validate(
            {**import_profile_payload(profile), "attachment_image_limit": limit}
        )
    count = limit if limit is not None else 5
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {"New topic": concept.record_id}, profile, runtime, store
    ) as plan:
        assert len(plan.plan.sources) == count
        assert plan.content["topics"][0]["selected_images"] == [
            f"New topic/{index}.png" for index in range(count)
        ]


@pytest.mark.parametrize("limit", (0, -1, True, "5"))
def test_f3_attachment_limit_refuses_invalid_values(scratch_store: Any, limit: Any) -> None:
    profile = scratch_store[2]
    with pytest.raises(ValueError, match="attachment_image_limit"):
        type(profile).model_validate(
            {**import_profile_payload(profile), "attachment_image_limit": limit}
        )


def test_f4_revisions_fit_at_established_read_bound(
    scratch_store: Any, project_root: Path, project_tmp: Path
) -> None:
    store, runtime, _ = scratch_store
    records = _seed_decisions(scratch_store, project_root, project_tmp / "first")
    limit = len(records) + 1
    bounded = KnowledgeStore(
        project_root,
        store.database_path,
        store.blob_root,
        store._limits.model_copy(update={"max_read_records": limit}),
    )
    result = decide_records_batched(
        bounded,
        records[:2],
        curator_id=CURATOR,
        approve=True,
        reason="read bound",
        batch_size=2,
        api_settings=runtime.api.model_copy(update={"record_scan_limit": limit}),
    )
    assert [row["status"] for row in result] == ["ok", "ok"]


def test_f5_mapper_accepts_ordinary_and_manifest_wire_rows(
    project_root: Path, project_tmp: Path
) -> None:
    if shutil.which("node") is None:
        pytest.skip("Node with native TypeScript support is required")
    event = KnowledgeAuditEvent(
        event_id="audit-fixture",
        occurred_at=datetime.now(UTC),
        actor_id=CURATOR,
        action=AuditAction.REVISE,
        record_id="record-fixture",
        version_id="version-fixture",
        idempotency_key_sha256="0" * 64,
        record_etag="1" * 64,
    ).model_dump(mode="json")
    assert "manifest_id" not in event
    parent = project_root / "frontend" / "src" / "api"
    shutil.copyfile(parent / "types.ts", project_tmp / "types.ts")
    mapping = (parent / "mapping.ts").read_text(encoding="utf-8")
    (project_tmp / "mapping.ts").write_text(
        mapping.replace('from "./types";', 'from "./types.ts";'), encoding="utf-8"
    )
    probe = project_tmp / "audit.mjs"
    probe.write_text(
        'import assert from "node:assert/strict";\n'
        'import { mapAuditEvent } from "./mapping.ts";\n'
        f"const ordinary = {json.dumps(event)};\n"
        "assert.equal(mapAuditEvent(ordinary).manifestId, undefined);\n"
        "assert.equal(mapAuditEvent({...ordinary, manifest_id: null}).manifestId, undefined);\n"
        'const bound = {...ordinary, action: "manifest_approve", '
        'manifest_id: "manifest-fixture"};\n'
        'assert.equal(mapAuditEvent(bound).manifestId, "manifest-fixture");\n'
        'assert.throws(() => mapAuditEvent({...bound, manifest_id: ""}));\n',
        encoding="utf-8",
    )
    result = subprocess.run(
        ["node", str(probe)],
        cwd=project_tmp,
        capture_output=True,
        text=True,
        # Hang bound only: Node's cold start plus TypeScript stripping can exceed 10 s on a
        # loaded shared runner while the probe itself is deterministic.
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_f6_preview_shows_effective_rights(
    scratch_store: Any, project_root: Path, project_tmp: Path
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source", images=1)
    for cloud_use, permission, retention in (
        ("denied", "denied", None),
        ("granted", "granted", True),
    ):
        selected = profile.model_copy(update={"cloud_use": cloud_use})
        with prepare_folder_manifest(
            project_root, str(source), RIGHTS, {}, selected, runtime, store
        ) as plan:
            policies = plan.content["effective_rights"]
            assert policies
            assert all(row["permissions"]["send_to_cloud"] == permission for row in policies)
            assert all(row["cloud_retention_allowed"] is retention for row in policies)
            assert all(row["license_id"] and row["attribution_duties"] for row in policies)


def test_f7_staging_replacement_never_writes_outside_snapshot(
    scratch_store: Any, project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source", images=1)
    outside = project_tmp / "unowned-output"
    outside.mkdir()
    mkdir = Path.mkdir

    def replace_parent(path: Path, *args: Any, **kwargs: Any) -> None:
        mkdir(path, *args, **kwargs)
        if path.parent.name.startswith("kmanifest-"):
            path.rename(project_tmp / "original-staging-parent")
            link_directory(path, outside)

    monkeypatch.setattr(Path, "mkdir", replace_parent)
    try:
        with prepare_folder_manifest(
            project_root, str(source), RIGHTS, {}, profile, runtime, store
        ):
            pass
    except (OSError, ValueError):
        pass
    assert not list(outside.iterdir())


def _screen_profile(profile: Any, project_tmp: Path, *, images: int) -> tuple[Any, Path]:
    file = project_tmp / "configs" / "screen.yaml"
    file.parent.mkdir()
    file.write_bytes(b"reviewed-model")
    return profile.model_copy(
        update={
            "vlm_prescreen_enabled": True,
            "vlm_prescreen_profile": "configs/screen.yaml",
            "vlm_prescreen_stage": "planner",
            "vlm_prescreen_max_images": images,
        }
    ), file


def _stub_screen(
    monkeypatch: pytest.MonkeyPatch,
    path: Path,
    events: list[str],
    slots: int,
    *,
    restore_during_load: bool = False,
) -> None:
    vision = SimpleNamespace(deployment_mode="managed_local", model_alias="reviewed-model")
    selected = SimpleNamespace(settings=SimpleNamespace(require_vision=lambda: vision))

    def load(*_: Any, **kwargs: Any) -> Any:
        if restore_during_load:
            vision.model_alias = path.read_text(encoding="utf-8")
            path.write_bytes(b"reviewed-model")
        else:
            assert kwargs["encoded"] == b"reviewed-model"
        return selected

    class Pool:
        pool = SimpleNamespace(supervisors=tuple(range(slots)))

        @contextmanager
        def lease(self, **kwargs: Any) -> Any:
            events.append("lease")
            try:
                yield object()
            finally:
                events.append("released")

        def stop(self) -> None:
            events.append("stopped")

    monkeypatch.setattr(screen, "load_service_settings", load)
    monkeypatch.setattr(screen, "role_settings", lambda resolved, _: resolved)
    monkeypatch.setattr(screen, "managed_qwen_client_pool_from_settings", lambda *_, **__: Pool())
    monkeypatch.setattr(
        screen, "_screen_asset", lambda *_: (1, {"sha256": "fixture", "disposition": "clear"})
    )


def test_f8_partial_worker_submission_releases_pool(
    scratch_store: Any, project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source")
    enabled, file = _screen_profile(profile, project_tmp, images=2)
    events: list[str] = []
    waiting = Event()
    aborted = Event()
    _stub_screen(monkeypatch, file, events, 2)

    class BoundedBarrier(Barrier):
        def wait(self, timeout: float | None = None) -> int:
            waiting.set()
            try:
                return super().wait(timeout=1)
            except BrokenBarrierError:
                if not aborted.is_set():
                    events.append("stranded")
                raise

        def abort(self) -> None:
            aborted.set()
            super().abort()

    class PartialExecutor(ThreadPoolExecutor):
        def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            if waiting.wait(0) or events:
                assert waiting.wait(1)
                raise RuntimeError("second worker submission failed")
            future = super().submit(fn, *args, **kwargs)
            assert waiting.wait(1)
            return future

    monkeypatch.setattr(screen, "Barrier", BoundedBarrier)
    monkeypatch.setattr(screen, "ThreadPoolExecutor", PartialExecutor)
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as plan:
        bound = replace(
            plan,
            content={
                **plan.content,
                "vlm_prescreen_profile_sha256": prescreen_profile_digest(project_tmp, enabled),
            },
        )
        result = screen.screen_prepared_folder(project_tmp, enabled, bound, max_pixels=4096)
    assert result["status"] == "hold"
    assert events == ["lease", "released", "stopped"]


def test_f9_screen_never_runs_with_other_profile_bytes(
    scratch_store: Any, project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, runtime, profile = scratch_store
    source = source_at(project_tmp / "source", images=1)
    enabled, file = _screen_profile(profile, project_tmp, images=1)
    events: list[str] = []
    _stub_screen(monkeypatch, file, events, 1, restore_during_load=True)
    with prepare_folder_manifest(
        project_root, str(source), RIGHTS, {}, profile, runtime, store
    ) as plan:
        bound = replace(
            plan,
            content={
                **plan.content,
                "vlm_prescreen_profile_sha256": prescreen_profile_digest(project_tmp, enabled),
            },
        )
        file.write_bytes(b"other-model")
        result = screen.screen_prepared_folder(project_tmp, enabled, bound, max_pixels=4096)
    assert result["status"] == "hold"
    assert events == []

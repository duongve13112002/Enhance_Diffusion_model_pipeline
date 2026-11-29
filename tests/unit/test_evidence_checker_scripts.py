"""CPU tests of the promoted evidence checkers under ``scripts/`` (R2 P4a).

Both scripts are loaded from this checkout by path. The binding checker runs against a
test-owned project tree; the composition checker's evidence loaders are replaced by
labelled test doubles, so no tracked evidence, model or service is touched.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"p4a_script_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their module through sys.modules while the class is built.
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bindings(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return _load_script("verify_evidence_bindings", monkeypatch)


@pytest.fixture
def composition(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    return _load_script("check_evidence_composition", monkeypatch)


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _profile(root: Path, document: object, name: str = "profile.yaml") -> str:
    target = root / "configs" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return f"configs/{name}"


def test_binding_checker_reports_every_state(
    bindings: ModuleType, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ok = _write(project_tmp / "runs" / "r" / "ok.json", b'{"ok": true}\n')
    _write(project_tmp / "runs" / "r" / "changed.json", b"changed\n")
    _write(project_tmp / "outside.json", b"outside\n")
    _write(project_tmp / "runs" / ".secrets" / "key.json", b"never read\n")
    document = {
        "editor": {
            "local": {
                "service": {
                    "capability_evidence_path": "./runs/r/ok.json",
                    "capability_evidence_sha256": ok,
                    "concurrency_evidence_path": "./runs/r/changed.json",
                    "concurrency_evidence_sha256": ok,
                }
            },
            "routes": [
                {"http_evidence_path": "./runs/r/missing.json", "http_evidence_sha256": ok},
                {"http_evidence_path": "./runs/r/ok.json"},
                {"http_evidence_path": "./outside.json", "http_evidence_sha256": ok},
                {"http_evidence_path": "./runs/.secrets/key.json", "http_evidence_sha256": ok},
                {"http_evidence_path": "./runs/r", "http_evidence_sha256": ok},
                {
                    "http_evidence_path": "./runs/r/absent.json",
                    "http_evidence_sha256": bindings.PLACEHOLDER_SHA256,
                },
                {"http_evidence_path": None, "http_evidence_sha256": None},
            ],
        }
    }
    profile = _profile(project_tmp, document)
    results = bindings.check_profile(project_tmp, profile)
    assert [(item.state, item.binding.trail) for item in results] == [
        ("OK", ".editor.local.service.capability_evidence_path"),
        ("MISMATCH", ".editor.local.service.concurrency_evidence_path"),
        ("MISSING", ".editor.routes[0].http_evidence_path"),
        ("UNBOUND", ".editor.routes[1].http_evidence_path"),
        ("OUTSIDE", ".editor.routes[2].http_evidence_path"),
        ("OUTSIDE", ".editor.routes[3].http_evidence_path"),
        ("MISSING", ".editor.routes[4].http_evidence_path"),
        ("PLACEHOLDER", ".editor.routes[5].http_evidence_path"),
    ]
    assert [item.failed for item in results] == [False, True, True, True, True, True, True, False]
    assert bindings.main(["--project-root", str(project_tmp), profile]) == 1
    output = capsys.readouterr().out
    assert output.splitlines()[-1] == "failures 6"
    assert "never read" not in output

    clean = _profile(
        project_tmp,
        {
            "service": {
                "capability_evidence_path": "./runs/r/ok.json",
                "capability_evidence_sha256": ok,
            }
        },
        "clean.yaml",
    )
    assert bindings.main(["--project-root", str(project_tmp), clean]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "failures 0"


def test_binding_checker_refuses_unreadable_profiles(
    bindings: ModuleType,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write(project_tmp / "runs" / "profile.yaml", b"service: {}\n")
    _write(project_tmp / "configs" / "broken.yaml", b"service: [unclosed\n")
    _write(project_tmp / "configs" / "latin1.yaml", b"name: \xff\n")
    for profile in ("runs/profile.yaml", "configs/absent.yaml", "configs/broken.yaml"):
        assert bindings.main(["--project-root", str(project_tmp), profile]) == 2
        assert capsys.readouterr().out.startswith("ERROR")
    with pytest.raises(bindings.BindingCheckError, match="UTF-8 YAML"):
        bindings.load_profile(project_tmp, "configs/latin1.yaml")
    monkeypatch.setattr(bindings, "MAX_PROFILE_BYTES", 4)
    with pytest.raises(bindings.BindingCheckError, match="exceeds"):
        bindings.load_profile(project_tmp, "configs/broken.yaml")


class _RecordingStream:
    """Delegates to the real file and records every ``read`` size."""

    def __init__(self, stream: Any, reads: list[int]) -> None:
        self._stream = stream
        self._reads = reads

    def __enter__(self) -> _RecordingStream:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stream.close()

    def fileno(self) -> int:
        return int(self._stream.fileno())

    def read(self, size: int = -1) -> bytes:
        self._reads.append(size)
        return bytes(self._stream.read(size))


def test_binding_checker_bounds_the_profile_read_by_its_size(
    bindings: ModuleType, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a R2: the file size is refused before any byte is read; the read is bounded."""

    _write(project_tmp / "configs" / "large.yaml", b"service: {}\n" + b"#" * 64 + b"\n")
    reads: list[int] = []
    original_open = Path.open

    def recording_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        stream = original_open(self, *args, **kwargs)
        return _RecordingStream(stream, reads) if self.name == "large.yaml" else stream

    monkeypatch.setattr(Path, "open", recording_open)
    monkeypatch.setattr(bindings, "MAX_PROFILE_BYTES", 16)
    with pytest.raises(bindings.BindingCheckError, match="exceeds 16 bytes"):
        bindings.load_profile(project_tmp, "configs/large.yaml")
    assert reads == []
    # A file that is larger than its reported size still yields at most limit + 1 bytes.
    monkeypatch.setattr(
        bindings, "os", SimpleNamespace(fstat=lambda _fd: SimpleNamespace(st_size=0))
    )
    with pytest.raises(bindings.BindingCheckError, match="exceeds 16 bytes"):
        bindings.load_profile(project_tmp, "configs/large.yaml")
    assert reads == [17]
    monkeypatch.setattr(bindings, "MAX_PROFILE_BYTES", 4096)
    assert bindings.load_profile(project_tmp, "configs/large.yaml") == {"service": {}}
    assert reads == [17, 4097]


@pytest.mark.parametrize(
    "text",
    [
        b"root: &r\n  child: *r\n",
        b"items: &a [1, *a]\n",
        b"&top\nself: *top\n",
    ],
)
def test_binding_checker_refuses_a_cyclic_alias(
    bindings: ModuleType,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    text: bytes,
) -> None:
    """R2 P4a R3: a self-referencing alias is a clear exit 2, never a RecursionError."""

    _write(project_tmp / "configs" / "cyclic.yaml", text)
    assert bindings.main(["--project-root", str(project_tmp), "configs/cyclic.yaml"]) == 2
    output = capsys.readouterr().out
    assert output.startswith("ERROR") and "cyclic YAML alias" in output


def test_binding_checker_bounds_depth_and_alias_expansion(
    bindings: ModuleType,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2 P4a R3: nesting and repeated aliases are bounded; an acyclic alias still works."""

    ok = _write(project_tmp / "runs" / "r" / "ok.json", b"ok\n")
    for name, levels in (("deep-63.yaml", 63), ("deep-64.yaml", 64)):
        _write(project_tmp / "configs" / name, b"x: " + b"[" * levels + b"]" * levels + b"\n")
    assert bindings.check_profile(project_tmp, "configs/deep-63.yaml") == []
    assert bindings.main(["--project-root", str(project_tmp), "configs/deep-64.yaml"]) == 2
    assert "nests deeper than 64 levels" in capsys.readouterr().out
    _write(project_tmp / "configs" / "parser.yaml", b"[" * 5000 + b"]" * 5000 + b"\n")
    assert bindings.main(["--project-root", str(project_tmp), "configs/parser.yaml"]) == 2
    assert "nests deeper than 64 levels" in capsys.readouterr().out

    shared = (
        "shared: &s {capability_evidence_path: ./runs/r/ok.json, "
        f"capability_evidence_sha256: {ok}}}\n"
        "uses: [*s, *s]\n"
    )
    _write(project_tmp / "configs" / "shared.yaml", shared.encode("utf-8"))
    # Root, shared, its 2 values, the list and 2 x (mapping + 2 values): 11 visits.
    monkeypatch.setattr(bindings, "MAX_PROFILE_NODES", 11)
    results = bindings.check_profile(project_tmp, "configs/shared.yaml")
    assert [(item.state, item.binding.trail) for item in results] == [
        ("OK", ".shared.capability_evidence_path"),
        ("OK", ".uses[0].capability_evidence_path"),
        ("OK", ".uses[1].capability_evidence_path"),
    ]
    monkeypatch.setattr(bindings, "MAX_PROFILE_NODES", 10)
    assert bindings.main(["--project-root", str(project_tmp), "configs/shared.yaml"]) == 2
    assert "more than 10 nodes" in capsys.readouterr().out


def test_composition_checker_dispatches_each_listener_kind(
    composition: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def capability(name: str, capability_id: str) -> Any:
        def load(_resolved: object, route: str) -> object:
            calls.append((name, route))
            return SimpleNamespace(
                capabilities=SimpleNamespace(capability_id=capability_id),
                source_width=2048,
                source_height=1024,
            )

        return load

    monkeypatch.setattr(
        composition,
        "_load_editor_capabilities",
        lambda _resolved, _local, service: (
            calls.append(("sdxl", service.service_id)) or SimpleNamespace(capability_id="sdxl-cap")
        ),
    )
    monkeypatch.setattr(composition, "load_flux_route_binding", capability("flux", "flux-cap"))
    monkeypatch.setattr(
        composition, "validate_flux_http_report", lambda *_args: calls.append(("flux-http", ""))
    )
    monkeypatch.setattr(
        composition, "load_qwen21_capacity_one_binding", capability("capacity-one", "one-cap")
    )
    monkeypatch.setattr(composition, "load_qwen21_route_binding", capability("qwen", "qwen-cap"))
    monkeypatch.setattr(
        composition, "validate_qwen21_http_report", lambda *_args: calls.append(("qwen-http", ""))
    )
    loaded = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={
                    "flux2-klein": SimpleNamespace(http_evidence_path="./runs/f/http.json"),
                    "qwen-image": SimpleNamespace(http_evidence_path=None),
                }
            )
        )
    )

    def local(backend: str, mode: str = "micro_batch") -> object:
        return SimpleNamespace(
            backend=backend,
            concurrency_mode=mode,
            reference_evaluation_enabled=False,
            service=SimpleNamespace(service_id=f"{backend}-service"),
        )

    check = composition.check_listener
    assert check(None, loaded, "sdxl", local("sdxl_inpainting")) == "sdxl-cap"
    assert check(None, loaded, "flux2-klein", local("flux2_klein_native_mask")) == "flux-cap +http"
    assert check(None, loaded, "qwen-image", local("qwen_image_2_1")) == "qwen-cap"
    assert (
        check(None, loaded, "qwen-image-2048", local("qwen_image_2_1", "capacity_one"))
        == "one-cap capacity_one 2048x1024"
    )
    assert calls == [
        ("sdxl", "sdxl_inpainting-service"),
        ("flux", "flux2-klein"),
        ("flux-http", ""),
        ("qwen", "qwen-image"),
        ("capacity-one", "qwen-image-2048"),
    ]
    with pytest.raises(ValueError, match="unknown editor backend"):
        check(None, loaded, "other", local("another_backend"))


def test_composition_checker_requires_the_http_report_when_references_are_enabled(
    composition: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a F1: references enabled means an HTTP report, exactly as ``editor-serve``."""

    calls: list[str] = []
    binding = SimpleNamespace(capabilities=SimpleNamespace(capability_id="cap"))

    def refused(_resolved: object, _binding: object) -> None:
        calls.append("http")
        raise ValueError("no HTTP report is bound")

    monkeypatch.setattr(composition, "load_flux_route_binding", lambda *_args: binding)
    monkeypatch.setattr(composition, "load_qwen21_route_binding", lambda *_args: binding)
    monkeypatch.setattr(composition, "validate_flux_http_report", refused)
    monkeypatch.setattr(composition, "validate_qwen21_http_report", refused)
    loaded = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={
                    "flux": SimpleNamespace(http_evidence_path=None),
                    "qwen": SimpleNamespace(http_evidence_path=None),
                }
            )
        )
    )

    def local(backend: str, references: bool) -> object:
        return SimpleNamespace(
            backend=backend, concurrency_mode="micro_batch", reference_evaluation_enabled=references
        )

    for name, backend in (
        ("flux", "flux2_klein_native_mask"),
        ("qwen", "qwen_image_2_1"),
        ("unrouted", "qwen_image_2_1"),
    ):
        with pytest.raises(ValueError, match="no HTTP report"):
            composition.check_listener(None, loaded, name, local(backend, True))
        assert composition.check_listener(None, loaded, name, local(backend, False)) == "cap"
    assert calls == ["http", "http", "http"]


def test_composition_checker_reports_every_failure_and_refuses_another_source(
    composition: ModuleType,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listeners = {
        "sdxl": SimpleNamespace(service=SimpleNamespace(service_id="sdxl-editor")),
        "flux2-klein": SimpleNamespace(service=SimpleNamespace(service_id="flux2-klein-editor")),
        "unserved": SimpleNamespace(service=None),
    }
    loaded = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                local_services=listeners,
                openai_images_routes={"sdxl-images-edit": object(), "flux-images-edit": object()},
            )
        )
    )
    monkeypatch.setattr(composition, "load_runtime_settings", lambda *_args: loaded)
    monkeypatch.setattr(composition, "listener_settings", lambda *_args: "resolved")

    def listener(_resolved: object, _loaded: object, name: str, _local: object) -> str:
        if name == "flux2-klein":
            raise ValueError("Qwen model or measured capability differs " + "x" * 400)
        return f"{name}-cap"

    def route(_loaded: object, route_id: str) -> str:
        if route_id == "flux-images-edit":
            raise RuntimeError("served evidence is stale")
        return "revision-1"

    monkeypatch.setattr(composition, "check_listener", listener)
    monkeypatch.setattr(composition, "check_route", route)
    lines: list[str] = []
    assert composition.check_profile(ROOT, "configs/dev.yaml", emit=lines.append) == 2
    assert lines[0] == "configs/dev.yaml listener sdxl OK sdxl-cap"
    assert lines[1].startswith("configs/dev.yaml listener flux2-klein FAILED ValueError ")
    assert len(lines[1]) < 300
    assert lines[2] == "configs/dev.yaml route sdxl-images-edit OK revision-1"
    assert (
        lines[3]
        == "configs/dev.yaml route flux-images-edit FAILED RuntimeError served evidence is stale"
    )
    assert len(lines) == 4

    assert composition.main(["--project-root", str(ROOT), "configs/dev.yaml"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "failures 2"

    def unloadable(*_args: object, **_kwargs: object) -> int:
        raise FileNotFoundError("profile is absent")

    monkeypatch.setattr(composition, "check_profile", unloadable)
    assert composition.main(["--project-root", str(ROOT), "configs/absent.yaml"]) == 1
    output = capsys.readouterr().out
    assert "configs/absent.yaml profile FAILED FileNotFoundError" in output

    composition.require_checkout_source(ROOT)
    with pytest.raises(RuntimeError, match="not"):
        composition.require_checkout_source(project_tmp)
    assert composition.main(["--project-root", str(project_tmp), "configs/dev.yaml"]) == 2
    assert capsys.readouterr().out.startswith("ERROR image_correction is imported from")


def test_binding_checker_refuses_a_duplicate_that_hides_a_binding(
    bindings: ModuleType, project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = "configs/duplicate.yaml"
    _write(
        project_tmp / profile,
        b"service:\n  capability_evidence_path: ./runs/missing.json\nservice: {}\n",
    )
    assert bindings.main(["--project-root", str(project_tmp), profile]) == 2
    assert capsys.readouterr().out.startswith("ERROR")

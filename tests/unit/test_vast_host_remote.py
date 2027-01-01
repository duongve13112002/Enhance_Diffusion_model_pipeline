"""CPU tests of the host-side helpers that option (b) adds to ``vast_host``.

Evidence class: ``unit`` / ``contract``. Nothing here touches a GPU, a real credential or the
network: ``nvidia-smi`` is a fake runner, credentials are generated dummies, ``/proc`` text is a
format sample and the proxy peers are stdlib loopback servers (labelled doubles). Test names carry
the pre-mortem row they close (``tasks/archive/closed-20261231/R3_VAST_B_TASK.md``).
"""

from __future__ import annotations

import ast
import hashlib
import http.client
import http.server
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction
from image_correction import vast_host as vh
from image_correction.model_artifacts import (
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
)

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
HOST_PROFILE = ROOT / "configs/vast/l40s-host.json"
REMOTE_PROFILE = ROOT / "configs/vast/l40s-remote.json"
SCRIPTS = ROOT / "scripts/vast"

# Generated dummy credential shapes (never real keys).
DUMMY_ANTHROPIC = "sk-ant-" + "a" * 24
DUMMY_GOOGLE = "AIza" + "B" * 30


def _slow_profile(tmp_path: Path, **vram: Any) -> Path:
    """A host profile copy whose GPU release wait is short enough for a test."""

    raw = json.loads(HOST_PROFILE.read_text(encoding="utf-8"))
    raw["vram"]["release_wait_seconds"] = 0.05
    raw["vram"]["watch_interval_seconds"] = 0.01
    raw["vram"].update(vram)
    path = tmp_path / "host.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def _smi(used_mib: int, apps: str, *, apps_code: int = 0) -> Any:
    """A fake nvidia-smi runner: one L40S row at ``used_mib`` and the given compute-apps text."""

    def runner(argv: Any) -> tuple[int, str]:
        if any(str(item).startswith("--query-compute-apps") for item in argv):
            return apps_code, apps
        return 0, f"0, NVIDIA L40S, 46068, {used_mib}, 580.95.05, 8.9"

    return runner


def _secret(root: Path, name: str, value: str = "dummy-token-value") -> Path:
    path = root / ".secrets" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    return path


# --- LIF-01/02: the release check needs idle memory AND no compute process --------------------


def test_lif_gpu_release_needs_idle_memory_and_no_compute_process(tmp_path: Path) -> None:
    profile = vh.load_host_profile(_slow_profile(tmp_path))
    idle = profile.vram.idle_used_limit_mib
    assert vh.wait_gpu_released(profile, _smi(idle, ""), sleep=lambda _s: None) == (True, idle, ())
    released, _, pids = vh.wait_gpu_released(
        profile, _smi(idle, "4242, 10\n"), sleep=lambda s: None
    )
    assert (released, pids) == (False, (4242,))
    released, used, pids = vh.wait_gpu_released(
        profile, _smi(idle + 1000, ""), sleep=lambda _s: None
    )
    assert (released, used, pids) == (False, idle + 1000, ())


def test_lif_gpu_free_command_exits_3_while_a_compute_process_remains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _slow_profile(tmp_path)
    monkeypatch.setattr(vh, "default_runner", _smi(1, "77, 512\n"))
    assert vh.main(["gpu-free", "--host-profile", str(path)]) == 3
    assert "released=false compute_apps=1" in capsys.readouterr().out
    monkeypatch.setattr(vh, "default_runner", _smi(1, ""))
    assert vh.main(["gpu-free", "--host-profile", str(path)]) == 0
    assert "released=true compute_apps=0" in capsys.readouterr().out


@pytest.mark.parametrize("row", ["not a row", "12, x", "12", "12, 5, 6", "-1, 5"])
def test_lif_unparsable_compute_app_row_is_an_error_not_an_empty_list(row: str) -> None:
    with pytest.raises(vh.VastHostError, match="cannot be parsed"):
        vh.query_compute_apps(_smi(0, row))


def test_lif_failing_compute_app_query_is_an_error() -> None:
    with pytest.raises(vh.VastHostError, match="could not list"):
        vh.query_compute_apps(_smi(0, "", apps_code=9))
    assert vh.query_compute_apps(_smi(0, "\n  \n")) == ()
    assert vh.query_compute_apps(_smi(0, " 5 , 100 \n6,7\n")) == (5, 6)


def test_lif_release_wait_override_changes_the_decision(tmp_path: Path) -> None:
    quick = vh.load_host_profile(_slow_profile(tmp_path))
    slow = vh.load_host_profile(_slow_profile(tmp_path, release_wait_seconds=0.5))
    assert slow.vram.release_wait_seconds > quick.vram.release_wait_seconds
    calls: list[float] = []
    vh.wait_gpu_released(slow, _smi(1, "9, 9\n"), sleep=calls.append)
    assert calls  # the longer wait polls (sleeps) before it gives up


# --- CRD-01..04: no provider credential other than the HF token on the host -------------------


def test_crd_clean_host_has_no_findings(tmp_path: Path) -> None:
    _secret(tmp_path, "huggingface.token", "hf_" + "x" * 20)
    _secret(tmp_path, "qwen-service.api-key", "k" * 40)
    assert (
        vh.foreign_credential_findings(
            tmp_path, {"PATH": "/usr/bin", "HOME": "/root"}, ["qwen-service.api-key"]
        )
        == []
    )


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_API_KEY",
        "anthropic_auth_token",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "OPENAI_API_KEY",
        "VAST_API_KEY",
        "VASTAI_API_KEY",
    ],
)
def test_crd_foreign_env_name_is_a_finding_without_its_value(tmp_path: Path, name: str) -> None:
    findings = vh.foreign_credential_findings(tmp_path, {name: "dummy-value"}, [])
    assert findings == [{"kind": "env_name", "name": name}]
    assert "dummy-value" not in json.dumps(findings)


@pytest.mark.parametrize("name", ["HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACE_HUB_TOKEN"])
def test_crd_hf_token_in_the_environment_is_refused(tmp_path: Path, name: str) -> None:
    assert vh.foreign_credential_findings(tmp_path, {name: "hf_dummy"}, []) == [
        {"kind": "env_hf_token", "name": name}
    ]


@pytest.mark.parametrize("value", [DUMMY_ANTHROPIC, DUMMY_GOOGLE, f"x {DUMMY_ANTHROPIC} y"])
def test_crd_foreign_key_shape_in_an_innocent_env_name_is_a_finding(
    tmp_path: Path, value: str
) -> None:
    assert vh.foreign_credential_findings(tmp_path, {"MY_SETTING": value}, []) == [
        {"kind": "env_value", "name": "MY_SETTING"}
    ]


def test_crd_unlisted_secret_file_and_foreign_value_in_an_allowed_file(tmp_path: Path) -> None:
    _secret(tmp_path, "gemini.api-key")
    _secret(tmp_path, "qwen-service.api-key", DUMMY_ANTHROPIC)
    _secret(tmp_path, "huggingface.token", "hf_" + "x" * 20)
    findings = vh.foreign_credential_findings(tmp_path, {}, ["qwen-service.api-key"])
    assert findings == [
        {"kind": "secret_file", "name": "gemini.api-key"},
        {"kind": "secret_value", "name": "qwen-service.api-key"},
    ]


def test_crd_oversized_allowed_secret_file_is_a_finding(tmp_path: Path) -> None:
    _secret(tmp_path, "huggingface.token", "a" * (vh.MAX_TOKEN_BYTES + 10))
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_value", "name": "huggingface.token"}
    ]


def test_crd_allowed_secret_that_is_a_directory_is_not_regular(tmp_path: Path) -> None:
    (tmp_path / ".secrets" / "huggingface.token").mkdir(parents=True)
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_not_regular", "name": "huggingface.token"}
    ]


def test_crd_command_exit_3_lists_findings_and_never_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY_ANTHROPIC)
    code = vh.main(["foreign-credentials", "--project-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 3
    assert json.loads(out)["status"] == "failed"
    assert DUMMY_ANTHROPIC not in out
    for name in list(os.environ):
        if name.upper().startswith(vh.FOREIGN_ENV_PREFIXES) or name.upper() in vh.HF_ENV_NAMES:
            monkeypatch.delenv(name)
    assert vh.main(["foreign-credentials", "--project-root", str(tmp_path)]) == 0


@pytest.mark.parametrize(
    "allow", ["huggingface.token", "../x", "a/b", "", ".hidden", "a b", "x" * 200, "a\\b"]
)
def test_crd_allow_names_must_be_plain_file_names(
    tmp_path: Path, allow: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code = vh.main(["foreign-credentials", "--project-root", str(tmp_path), "--allow", allow])
    assert code == 2
    assert "plain service key file name" in capsys.readouterr().err


# --- F1/F2: tracked placeholders by manifest identity, the expected key set from the profile ---

PLACEHOLDER = b"tracked placeholder, not a secret"


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _stage_placeholder(root: Path, *, name: str = "README.md", body: bytes = PLACEHOLDER) -> Path:
    """Write ``.secrets/<name>`` and a release manifest that lists it with the body's hash."""

    path = root / ".secrets" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    entry = {"path": f".secrets/{name}", "bytes": len(body), "sha256": _sha(body)}
    (root / "MANIFEST.json").write_text(json.dumps({"files": [entry]}), encoding="utf-8")
    return path


def _clean_credential_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.upper().startswith(vh.FOREIGN_ENV_PREFIXES) or name.upper() in vh.HF_ENV_NAMES:
            monkeypatch.delenv(name)


def test_crd_real_release_manifest_lists_the_tracked_secrets_readme() -> None:
    # Read from MANIFEST.json only; the real .secrets/ directory is never opened.
    placeholders = vh.tracked_secret_placeholders(ROOT)
    assert set(placeholders) == {"README.md"}
    assert len(placeholders["README.md"]) == 64


def test_crd_tracked_placeholder_with_the_manifest_hash_is_allowed(tmp_path: Path) -> None:
    _stage_placeholder(tmp_path)
    _secret(tmp_path, vh.HF_TOKEN_NAME)
    assert vh.foreign_credential_findings(tmp_path, {}, []) == []


def test_crd_placeholder_edited_after_the_release_is_a_finding(tmp_path: Path) -> None:
    path = _stage_placeholder(tmp_path)
    path.write_bytes(PLACEHOLDER + b" plus a pasted key")
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_placeholder_modified", "name": "README.md"}
    ]


def test_crd_placeholder_name_alone_is_not_enough(tmp_path: Path) -> None:
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets/README.md").write_bytes(PLACEHOLDER)
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_file", "name": "README.md"}
    ]


@pytest.mark.parametrize(
    "manifest",
    [
        "not json",
        "[]",
        json.dumps({"files": "no"}),
        json.dumps({"files": [{"path": ".secrets/README.md"}]}),
        json.dumps({"files": [{"path": ".secrets/README.md", "sha256": "xyz"}]}),
        json.dumps({"files": [{"path": "docs/README.md", "sha256": _sha(PLACEHOLDER)}]}),
        json.dumps({"files": [{"path": ".secrets/sub/README.md", "sha256": _sha(PLACEHOLDER)}]}),
        json.dumps({"files": [{"path": ".secrets/qwen.api-key", "sha256": _sha(PLACEHOLDER)}]}),
        json.dumps(
            {
                "files": [
                    {"path": ".secrets/README.md", "sha256": _sha(PLACEHOLDER)},
                    {"path": ".secrets/README.md", "sha256": _sha(b"another body")},
                ]
            }
        ),
    ],
)
def test_crd_malformed_or_conflicting_manifest_entries_allow_nothing(
    tmp_path: Path, manifest: str
) -> None:
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets/README.md").write_bytes(PLACEHOLDER)
    (tmp_path / ".secrets/qwen.api-key").write_bytes(PLACEHOLDER)
    (tmp_path / "MANIFEST.json").write_text(manifest, encoding="utf-8")
    kinds = {item["kind"] for item in vh.foreign_credential_findings(tmp_path, {}, [])}
    assert kinds == {"secret_file"}


def test_crd_oversized_or_non_regular_placeholder_is_a_finding(tmp_path: Path) -> None:
    path = _stage_placeholder(tmp_path, body=b"x" * (vh.MAX_PLACEHOLDER_BYTES + 1))
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_placeholder_modified", "name": "README.md"}
    ]
    path.unlink()
    path.mkdir()
    assert vh.foreign_credential_findings(tmp_path, {}, []) == [
        {"kind": "secret_not_regular", "name": "README.md"}
    ]


@pytest.fixture(scope="module")
def property_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("crd-property")


@settings(max_examples=60, deadline=None)
@given(
    body=st.one_of(st.just(PLACEHOLDER), st.binary(max_size=80)),
    extra=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=20),
)
def test_crd_property_only_the_exact_listed_bytes_pass(
    property_base: Path, body: bytes, extra: str
) -> None:
    # Invariant: a .secrets file outside the HF token and the allow list passes only when the
    # manifest lists its exact name with the SHA-256 of its exact bytes.
    root = Path(tempfile.mkdtemp(dir=property_base))
    _stage_placeholder(root, body=PLACEHOLDER)
    (root / ".secrets" / "README.md").write_bytes(body)
    (root / ".secrets" / f"x{extra}").write_bytes(PLACEHOLDER)
    names = {item["name"] for item in vh.foreign_credential_findings(root, {}, [])}
    assert f"x{extra}" in names
    assert ("README.md" not in names) == (body == PLACEHOLDER)


def _profile(root: Path, services: object) -> str:
    (root / "configs").mkdir(exist_ok=True)
    (root / "configs/remote.json").write_text(json.dumps({"services": services}), encoding="utf-8")
    return "configs/remote.json"


def test_crd_profile_session_key_names_cover_the_real_remote_profile() -> None:
    names = vh.profile_session_key_names(ROOT, "configs/vast/l40s-remote.json")
    assert sorted(names) == ["qwen-service.api-key", "sglang-diffusion-images.api-key"]


@pytest.mark.parametrize(
    "services",
    [
        {},
        [],
        {"a": {}},
        {"a": {"key_file": 5}},
        {"a": {"key_file": "secrets/a.key"}},
        {"a": {"key_file": ".secrets/sub/a.key"}},
        {"a": {"key_file": ".secrets/huggingface.token"}},
        {"a": {"key_file": ".secrets/.hidden"}},
        {"a": {"key_file": "/abs/.secrets/a.key"}},
    ],
)
def test_crd_profile_session_key_names_reject_hostile_profiles(
    tmp_path: Path, services: object
) -> None:
    with pytest.raises(vh.VastHostError):
        vh.profile_session_key_names(tmp_path, _profile(tmp_path, services))


def test_crd_command_profile_expects_every_service_key_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clean_credential_env(monkeypatch)
    profile = _profile(
        tmp_path,
        {"one": {"key_file": ".secrets/one.api-key"}, "two": {"key_file": ".secrets/two.api-key"}},
    )
    _secret(tmp_path, "one.api-key")
    _secret(tmp_path, "two.api-key")
    args = ["foreign-credentials", "--project-root", str(tmp_path), "--profile", profile]
    assert vh.main(args) == 0
    capsys.readouterr()
    _secret(tmp_path, "three.api-key")
    assert vh.main(args) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["findings"] == [{"kind": "secret_file", "name": "three.api-key"}]


def test_crd_command_profile_combines_with_an_explicit_allow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clean_credential_env(monkeypatch)
    profile = _profile(tmp_path, {"one": {"key_file": ".secrets/one.api-key"}})
    _secret(tmp_path, "one.api-key")
    _secret(tmp_path, "extra.api-key")
    base = ["foreign-credentials", "--project-root", str(tmp_path), "--profile", profile]
    assert vh.main(base) == 3
    assert vh.main([*base, "--allow", "extra.api-key"]) == 0


def test_crd_command_profile_without_services_is_a_setup_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = _profile(tmp_path, {})
    code = vh.main(["foreign-credentials", "--project-root", str(tmp_path), "--profile", profile])
    assert code == 2
    assert "no services" in capsys.readouterr().err


# --- SCR-01..04: the scrub is confined to .tmp/, runs/ and named session keys -----------------


def test_scr_scrub_empties_the_roots_and_removes_named_keys_only(tmp_path: Path) -> None:
    (tmp_path / ".tmp/vast/ready").mkdir(parents=True)
    (tmp_path / ".tmp/vast/ready/vlm.json").write_text("{}", encoding="utf-8")
    (tmp_path / "runs/vast-inputs").mkdir(parents=True)
    (tmp_path / "runs/vast-inputs/a.png").write_bytes(b"png")
    (tmp_path / "models/keep").mkdir(parents=True)
    (tmp_path / "models/keep/w.bin").write_bytes(b"w")
    _secret(tmp_path, "qwen-service.api-key")
    _secret(tmp_path, "huggingface.token")
    result = vh.scrub_paths(tmp_path, [".tmp", "runs"], ["qwen-service.api-key"])
    assert result["removed_files"] == 3
    assert not (tmp_path / ".tmp").exists()
    assert not (tmp_path / "runs").exists()
    assert (tmp_path / "models/keep/w.bin").is_file()
    assert (tmp_path / ".secrets/huggingface.token").is_file()
    assert not (tmp_path / ".secrets/qwen-service.api-key").exists()


@pytest.mark.parametrize(
    "target",
    [
        "models",
        ".secrets",
        ".venv",
        "src",
        ".",
        "../x",
        "/etc",
        "C:/x",
        ".tmpx",
        "runs/../models",
        "runs/../models/w.bin",
        "runs\\..\\models\\w.bin",
        ".tmp/../models/w.bin",
    ],
)
def test_scr_scrub_refuses_anything_outside_the_scrub_roots(tmp_path: Path, target: str) -> None:
    # The scrub root exists, so a parent segment resolves on every platform (a missing
    # root used to skip silently on Linux and to unlink the file on Windows).
    (tmp_path / "runs").mkdir()
    (tmp_path / ".tmp").mkdir()
    (tmp_path / "models").mkdir()
    (tmp_path / "models/w.bin").write_bytes(b"w")
    with pytest.raises(vh.VastHostError):
        vh.scrub_paths(tmp_path, [target], [])
    assert (tmp_path / "models/w.bin").is_file()


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".hidden", "a b", "x" * 200, "a\\b"])
def test_scr_scrub_secret_names_must_be_plain_file_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(vh.VastHostError, match="plain file name"):
        vh.scrub_paths(tmp_path, [], [name])


@pytest.mark.parametrize("missing_root", [False, True])
def test_scr_scrub_refuses_parent_segments_without_touching_the_target(
    tmp_path: Path, missing_root: bool
) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models/w.bin").write_bytes(b"w")
    if not missing_root:
        (tmp_path / "runs").mkdir()
    with pytest.raises(vh.VastHostError, match="scrub is limited"):
        vh.scrub_paths(tmp_path, ["runs/../models/w.bin"], [])
    assert (tmp_path / "models/w.bin").is_file()


def _dir_link(link: Path, target: Path) -> None:
    """A directory link: a symlink, else (Windows without the symlink privilege) a junction."""

    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("symbolic links are not available here")
    # Test-only junction: `mklink /J` needs no privilege; the arguments are fixed paths.
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        check=True,
        capture_output=True,
    )


def _models_with_weight(root: Path) -> Path:
    keep = root / "models/keep"
    keep.mkdir(parents=True)
    (keep / "w.bin").write_bytes(b"w")
    return keep


@pytest.mark.parametrize(
    "target",
    ["runs/C:w.bin", "runs/x:stream", "runs/a/C:", "C:runs", "runs/.. ", "runs/a.", "runs/a /b"],
)
def test_scr_scrub_refuses_drive_and_stream_parts(tmp_path: Path, target: str) -> None:
    (tmp_path / "runs").mkdir()
    with pytest.raises(vh.VastHostError, match="scrub is limited"):
        vh.scrub_paths(tmp_path, [target], [])


@pytest.mark.parametrize("target", ["runs/link/w.bin", "runs/link", "runs/link/"])
def test_scr_scrub_never_deletes_through_a_middle_link(tmp_path: Path, target: str) -> None:
    keep = _models_with_weight(tmp_path)
    (tmp_path / "runs").mkdir()
    _dir_link(tmp_path / "runs/link", keep)
    if target.rstrip("/") == "runs/link":
        # The link is the last segment: it is removed itself, never its target.
        vh.scrub_paths(tmp_path, [target], [])
        assert not (tmp_path / "runs/link").exists()
    else:
        with pytest.raises(vh.VastHostError, match="crosses a link or junction"):
            vh.scrub_paths(tmp_path, [target], [])
    assert (keep / "w.bin").is_file()


@pytest.mark.parametrize("root_name", ["runs", ".tmp"])
def test_scr_scrub_root_that_is_a_link_is_never_followed(tmp_path: Path, root_name: str) -> None:
    keep = _models_with_weight(tmp_path)
    _dir_link(tmp_path / root_name, keep)
    for target in (f"{root_name}/w.bin", f"{root_name}/sub"):
        with pytest.raises(vh.VastHostError, match="crosses a link or junction"):
            vh.scrub_paths(tmp_path, [target], [])
    vh.scrub_paths(tmp_path, [root_name], [])
    assert not (tmp_path / root_name).exists()
    assert (keep / "w.bin").is_file()


def test_scr_scrub_refuses_a_secrets_directory_that_is_a_link(tmp_path: Path) -> None:
    keep = _models_with_weight(tmp_path)
    _dir_link(tmp_path / ".secrets", keep)
    with pytest.raises(vh.VastHostError, match="crosses a link or junction"):
        vh.scrub_paths(tmp_path, [], ["w.bin"])
    assert (keep / "w.bin").is_file()


def test_scr_scrub_does_not_follow_links_out_of_the_roots(tmp_path: Path) -> None:
    keep = _models_with_weight(tmp_path)
    (tmp_path / ".tmp/sub").mkdir(parents=True)
    (tmp_path / ".tmp/sub/x.txt").write_bytes(b"x")
    _dir_link(tmp_path / ".tmp/link", keep)
    _dir_link(tmp_path / ".tmp/sub/deep-link", keep)
    result = vh.scrub_paths(tmp_path, [".tmp"], [])
    assert (keep / "w.bin").is_file()
    assert not (tmp_path / ".tmp").exists()
    assert result == {"removed_files": 3, "removed_dirs": 2}


def test_scr_scrub_validates_every_request_before_deleting_anything(tmp_path: Path) -> None:
    (tmp_path / ".tmp").mkdir()
    (tmp_path / ".tmp/x.txt").write_bytes(b"x")
    with pytest.raises(vh.VastHostError):
        vh.scrub_paths(tmp_path, [".tmp", "models"], [])
    with pytest.raises(vh.VastHostError):
        vh.scrub_paths(tmp_path, [".tmp"], ["../escape"])
    assert (tmp_path / ".tmp/x.txt").is_file()


def test_scr_scrub_of_a_missing_tree_is_a_no_op_and_the_command_prints_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = vh.main(["scrub", "--project-root", str(tmp_path), "--path", ".tmp", "--path", "runs"])
    assert code == 0
    assert json.loads(capsys.readouterr().out) == {"removed_dirs": 0, "removed_files": 0}


# --- RDY-01..03: the ready record is bound to the key digest and stays under .tmp/ -------------


def test_rdy_ready_record_binds_the_key_digest_and_never_the_key(tmp_path: Path) -> None:
    key = "k" * 40
    _secret(tmp_path, "qwen-service.api-key", key)
    fields = {"service_id": "vast-vlm", "port": 30021, "pid": 5}
    record = vh.write_ready_record(
        tmp_path, ".tmp/vast/ready/vlm.json", fields, ".secrets/qwen-service.api-key"
    )
    text = (tmp_path / ".tmp/vast/ready/vlm.json").read_text(encoding="utf-8")
    assert json.loads(text) == record
    assert record["key_sha256"] == hashlib.sha256(key.encode()).hexdigest()
    assert record["schema_version"] == "vast-ready-v1"
    assert key not in text
    assert not (tmp_path / ".tmp/vast/ready/vlm.json.part").exists()


@pytest.mark.parametrize("target", ["runs/ready.json", "ready.json", "../ready.json", "models/r"])
def test_rdy_ready_record_must_stay_under_tmp(tmp_path: Path, target: str) -> None:
    _secret(tmp_path, "k.api-key", "k" * 40)
    with pytest.raises(vh.VastHostError):
        vh.write_ready_record(tmp_path, target, {}, ".secrets/k.api-key")


def test_rdy_ready_record_needs_a_readable_nonempty_key(tmp_path: Path) -> None:
    with pytest.raises(vh.VastHostError, match="service key file"):
        vh.write_ready_record(tmp_path, ".tmp/r.json", {}, ".secrets/missing.api-key")
    _secret(tmp_path, "empty.api-key", "")
    with pytest.raises(vh.VastHostError, match="empty or too large"):
        vh.write_ready_record(tmp_path, ".tmp/r.json", {}, ".secrets/empty.api-key")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("--service-id", "bad id"),
        ("--provider", ""),
        ("--model", "a;b"),
        ("--runtime", "x" * 200),
        ("--runtime-version", "v 1"),
        ("--port", "0"),
        ("--port", "70000"),
    ],
)
def test_rdy_write_ready_command_validates_every_field(
    tmp_path: Path, field: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _secret(tmp_path, "k.api-key", "k" * 40)
    args = {
        "--service-id": "vast-vlm",
        "--provider": "self-hosted-llama-cpp",
        "--runtime": "llama_cpp",
        "--model": "qwen38-27b",
        "--runtime-version": "b10883",
        "--port": "30021",
    }
    argv = ["write-ready", "--project-root", str(tmp_path), "--file", ".tmp/r.json"]
    argv += ["--key-file", ".secrets/k.api-key", "--pid", "5", "--hold-deadline-epoch", "1"]
    args[field] = value
    for name, item in args.items():
        argv += [f"{name}={item}"]
    assert vh.main(argv) == 2
    assert not (tmp_path / ".tmp/r.json").exists()
    assert "k" * 40 not in capsys.readouterr().err


# --- SEC-03/04: the secret store takes stdin only and reports a length ------------------------


def test_sec_store_secret_writes_one_line_and_returns_only_its_length(tmp_path: Path) -> None:
    size = vh.store_secret_from_stream(
        tmp_path, ".secrets/qwen-service.api-key", io.BytesIO(b"  abc123XYZ \n")
    )
    assert size == 9
    stored = tmp_path / ".secrets/qwen-service.api-key"
    assert stored.read_bytes() == b"abc123XYZ\n"
    if sys.platform != "win32":
        assert stored.stat().st_mode & 0o777 == 0o600
        assert stored.parent.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(
    "payload",
    [b"", b"   \n", b"two words", b"tab\there", b"caf\xc3\xa9", b"\x00", b"a" * 5000],
)
def test_sec_store_secret_rejects_malformed_values(tmp_path: Path, payload: bytes) -> None:
    with pytest.raises(vh.VastHostError):
        vh.store_secret_from_stream(tmp_path, ".secrets/x.api-key", io.BytesIO(payload))
    assert not (tmp_path / ".secrets/x.api-key").exists()


@pytest.mark.parametrize(
    "relative", ["x.api-key", ".secrets/sub/x", "models/x", "../x", ".secrets"]
)
def test_sec_store_secret_must_sit_directly_in_the_secrets_dir(
    tmp_path: Path, relative: str
) -> None:
    with pytest.raises(vh.VastHostError):
        vh.store_secret_from_stream(tmp_path, relative, io.BytesIO(b"abc"))


def test_sec_store_token_command_never_prints_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Stdin:
        buffer = io.BytesIO(b"hf_dummyTokenValue\n")

    monkeypatch.setattr(sys, "stdin", Stdin)
    argv = ["store-token", "--project-root", str(tmp_path), "--file", ".secrets/huggingface.token"]
    assert vh.main(argv) == 0
    captured = capsys.readouterr()
    assert "hf_dummyTokenValue" not in captured.out + captured.err
    assert "18-byte" in captured.out


# --- NET-01..03: bind verification covers wildcard, IPv6 and group sockets ---------------------

_TCP_HEADER = "  sl  local_address rem_address   st tx_queue rx_queue uid inode\n"


def _tcp4_row(address: str, port: int, inode: int, state: str = "0A") -> str:
    packed = "".join(f"{int(part):02X}" for part in reversed(address.split(".")))
    return (
        f"   0: {packed}:{port:04X} 00000000:0000 {state} 00000000:00000000 "
        f"00:00000000 00000000  1000        0 {inode} 1 0000000000000000 100 0 0 10 0\n"
    )


def test_net_loopback_only_listener_is_ok() -> None:
    tcp4 = _TCP_HEADER + _tcp4_row("127.0.0.1", 30011, 1) + _tcp4_row("127.0.0.1", 30010, 2)
    report = vh.listener_report(tcp4, "", [30011, 30010])
    assert report["status"] == "ok"
    assert report["listeners"] == {"30011": ["127.0.0.1"], "30010": ["127.0.0.1"]}


@pytest.mark.parametrize("address", ["0.0.0.0", "10.1.2.3"])
def test_net_wildcard_or_public_bind_of_a_checked_port_fails(address: str) -> None:
    tcp4 = _TCP_HEADER + _tcp4_row(address, 30011, 1)
    assert vh.listener_report(tcp4, "", [30011])["status"] == "failed"


def test_net_a_port_with_no_listener_fails_closed() -> None:
    tcp4 = _TCP_HEADER + _tcp4_row("127.0.0.1", 30011, 1)
    report = vh.listener_report(tcp4, "", [30011, 30012])
    assert report["status"] == "failed"
    assert report["listeners"]["30012"] == []


def test_net_a_second_listener_on_the_same_port_must_also_be_loopback() -> None:
    tcp4 = _TCP_HEADER + _tcp4_row("127.0.0.1", 30011, 1) + _tcp4_row("0.0.0.0", 30011, 2)
    assert vh.listener_report(tcp4, "", [30011])["status"] == "failed"


def test_net_a_non_listening_state_row_is_ignored() -> None:
    tcp4 = _TCP_HEADER + _tcp4_row("0.0.0.0", 30011, 1, state="01")
    assert vh.parse_proc_net_listeners(tcp4, ipv6=False) == []


def test_net_group_owned_wildcard_socket_on_another_port_fails() -> None:
    tcp4 = _TCP_HEADER + _tcp4_row("127.0.0.1", 30010, 1) + _tcp4_row("0.0.0.0", 45555, 99)
    assert vh.listener_report(tcp4, "", [30010])["status"] == "ok"
    report = vh.listener_report(tcp4, "", [30010], {99})
    assert report["status"] == "failed"
    assert report["group_non_loopback"] == ["0.0.0.0:45555"]
    unrelated = vh.listener_report(tcp4, "", [30010], {1})
    assert unrelated["status"] == "ok"


def test_net_ipv6_wildcard_and_loopback_rows() -> None:
    loopback6 = "00000000000000000000000001000000"
    wildcard6 = "00000000000000000000000000000000"
    row = "   0: {}:{:04X} 00000000000000000000000000000000:0000 0A 0:0 00:0 0 0 0 {} 1\n"
    good = _TCP_HEADER + row.format(loopback6, 30011, 5)
    assert vh.listener_report("", good, [30011])["status"] == "ok"
    bad = _TCP_HEADER + row.format(wildcard6, 30011, 5)
    assert vh.listener_report("", bad, [30011])["status"] == "failed"


@pytest.mark.parametrize(
    ("text", "ipv6"),
    [
        (_TCP_HEADER + "   0: ZZZZZZZZ:7547 0:0 0A 0:0 0:0 0 0 0 1 1\n", False),
        (_TCP_HEADER + "   0: 7F000001:XYZ1 0:0 0A 0:0 0:0 0 0 0 1 1\n", False),
        (_TCP_HEADER + "   0: 7F0000:7547 0:0 0A 0:0 0:0 0 0 0 1 1\n", False),
        (_TCP_HEADER + "   0: 0000:7547 0:0 0A 0:0 0:0 0 0 0 1 1\n", True),
    ],
)
def test_net_a_malformed_listener_row_is_an_error_not_a_pass(text: str, ipv6: bool) -> None:
    with pytest.raises(vh.VastHostError, match="malformed"):
        vh.parse_proc_net_listeners(text, ipv6=ipv6)


# --- SEC-05: the proxy refuses a wrong key and never echoes or logs the right one --------------


@pytest.fixture
def proxy() -> Iterator[tuple[int, str]]:
    class Upstream(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b'{"data": [{"id": "m"}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    key = "dummy-" + "z" * 30
    front = vh.make_key_proxy(
        key=key,
        listen_port=0,
        upstream_port=upstream.server_address[1],
        max_body_bytes=1024,
        upstream_timeout_seconds=5.0,
    )
    threads = [
        threading.Thread(target=upstream.serve_forever, daemon=True),
        threading.Thread(target=front.serve_forever, daemon=True),
    ]
    for thread in threads:
        thread.start()
    try:
        yield front.server_address[1], key
    finally:
        front.shutdown()
        upstream.shutdown()
        front.server_close()
        upstream.server_close()
        for thread in threads:
            thread.join(timeout=5)


def _get(port: int, header: str | None) -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/v1/models", headers={"Authorization": header} if header else {})
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8", errors="replace")
    finally:
        connection.close()


def test_sec_proxy_refuses_missing_and_wrong_keys_and_never_echoes_a_key(
    proxy: tuple[int, str], capsys: pytest.CaptureFixture[str]
) -> None:
    port, key = proxy
    assert _get(port, None)[0] == 401
    status, body = _get(port, "Bearer wrong-key")
    assert status == 401
    assert "wrong-key" not in body
    status, body = _get(port, f"Bearer {key}")
    assert status == 200
    assert key not in body
    captured = capsys.readouterr()
    assert key not in captured.out + captured.err


def test_sec_proxy_rejects_an_empty_key_and_key_file_reads_are_bounded(tmp_path: Path) -> None:
    with pytest.raises(vh.VastHostError, match="empty"):
        vh.make_key_proxy(
            key="", listen_port=0, upstream_port=1, max_body_bytes=1, upstream_timeout_seconds=1.0
        )
    _secret(tmp_path, "big.api-key", "a" * 5000)
    with pytest.raises(vh.VastHostError, match="empty or too large"):
        vh._read_key_file(tmp_path, ".secrets/big.api-key")
    _secret(tmp_path, "ok.api-key", "good-key")
    assert vh._read_key_file(tmp_path, ".secrets/ok.api-key") == "good-key"


# --- ART-03: the manifest rows the VRAM plan reads match a real ArtifactManifest.as_dict() -----


def _manifest(sizes: tuple[int | None, int | None]) -> ArtifactManifest:
    files = tuple(
        ArtifactFile(role, name, hashlib.sha256(name.encode()).hexdigest(), size)
        for (role, name), size in zip(
            (
                (ArtifactRole.MODEL, "model.gguf"),
                (ArtifactRole.PROJECTOR, "mmproj-F16.gguf"),
            ),
            sizes,
            strict=True,
        )
    )
    return ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="unsloth/Qwen3.8-27B-GGUF",
        revision="a" * 40,
        destination="models/qwen38-27b",
        files=files,
    )


def test_art_manifest_rows_of_a_real_manifest_are_accepted(tmp_path: Path) -> None:
    manifest = _manifest((1_000, 50))
    target = tmp_path / "models/qwen38-27b/.artifact-manifest.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    rows = vh._manifest_files(tmp_path, "models/qwen38-27b/.artifact-manifest.json")
    assert [row["filename"] for row in rows] == ["model.gguf", "mmproj-F16.gguf"]
    assert vh._manifest_bytes(tmp_path, "models/qwen38-27b/.artifact-manifest.json") == 1_050


def test_art_manifest_without_sizes_fails_closed_instead_of_planning_with_zero(
    tmp_path: Path,
) -> None:
    """``size_bytes`` is optional in ``ArtifactFile`` but the VRAM plan needs it: no silent zero."""

    manifest = _manifest((None, 50))
    target = tmp_path / "models/qwen38-27b/.artifact-manifest.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    with pytest.raises(vh.VastHostError, match="unexpected shape"):
        vh._manifest_files(tmp_path, "models/qwen38-27b/.artifact-manifest.json")


# --- Script statics: lifecycle order, mandatory limits, key file agreement ---------------------


def _script(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8")


def test_art_snapshot_verification_precedes_the_start_in_the_lifecycle() -> None:
    text = _script("serve_common.sh")
    body = text[text.index("serve_lifecycle() {") :]
    verify = body.index('"${SV_VERIFY_CMD[@]}"')
    manifest = body.index("acquire-manifest")
    gpu_free = body.index("vast_host_cmd gpu-free")
    assert verify < gpu_free
    assert manifest < gpu_free
    assert body.index("foreign-credentials") < verify


def test_host_offline_vlm_checks_never_build_or_download() -> None:
    for profile in (HOST_PROFILE, HOST_PROFILE.with_name("rtx5090-host.json")):
        steps = json.loads(profile.read_text(encoding="utf-8"))["steps"]
        command = next(step["command"] for step in steps if step["id"] == "plan-qwen-verify")
        assert command[1:4] == ["-m", "image_correction", "qwen-bootstrap"]
        assert command[-1] == "--verify-only" and "--download" not in command
    for script in ("serve_vlm.sh", "serve_vlm_runtime.sh"):
        lines = _script(script).splitlines()
        verify = next(
            line for line in lines if "SV_VERIFY_CMD=(" in line and "qwen-bootstrap" in line
        )
        assert "--verify-only" in verify and "--download" not in verify


def test_art_vlm_hold_verifies_with_qwen_bootstrap_and_sglang_with_its_manifest() -> None:
    vlm = _script("serve_vlm.sh")
    assert re.search(r"SV_VERIFY_CMD=\(.*-m image_correction qwen-bootstrap", vlm)
    assert 'SV_MANIFEST="models/${alias}/.artifact-manifest.json"' in vlm
    assert "SV_VERIFY_CMD" not in _script("serve_sglang.sh")


def test_lif_hold_requires_positive_integer_limits_and_a_provided_key() -> None:
    text = _script("serve_common.sh")
    block = text[text.index("hold_require_limits() {") : text.index("hold_budget_seconds() {")]
    assert "SV_HOLD_SECONDS SV_DEADLINE_MINUTES" in block
    assert "''|*[!0-9]*|0)" in block  # unset, non-digit and zero all abort
    assert 'SV_KEY_PROVIDED:-0}" = "1"' in block
    assert "no default deadline" in block
    for name in ("serve_vlm.sh", "serve_sglang.sh"):
        script = _script(name)
        assert re.search(r'HOLD_SECONDS="\$\{2:\?', script)
        assert re.search(r'DEADLINE_MIN="\$\{2:\?', script)
        assert 'DEADLINE_MIN=""' in script  # no numeric default in the wrapper


def test_net_hold_services_bind_the_proxy_key_files_named_by_the_remote_profile() -> None:
    remote = json.loads(REMOTE_PROFILE.read_text(encoding="utf-8"))["services"]
    sglang = _script("serve_sglang.sh")
    declared = re.search(r'^KEY_REL="([^"]+)"', sglang, re.MULTILINE)
    assert declared is not None
    assert declared.group(1) == remote["sglang"]["key_file"]
    assert "remote_get services.vlm.key_file" in _script("serve_vlm.sh")
    assert remote["vlm"]["key_file"] != remote["sglang"]["key_file"]
    assert 'SV_KEY_MODE="proxy"' in sglang
    assert 'SV_KEY_MODE="proxy"' in _script("serve_vlm.sh")


def test_cfg_hold_wrappers_take_the_service_identity_from_the_remote_profile() -> None:
    for name, service in (("serve_vlm.sh", "vlm"), ("serve_sglang.sh", "sglang")):
        script = _script(name)
        for field in ("service_id", "provider"):
            assert f"remote_get services.{service}.{field}" in script


def test_pkg_vast_host_stays_stdlib_only_at_module_level() -> None:
    tree = ast.parse((ROOT / "src/image_correction/vast_host.py").read_text(encoding="utf-8"))
    imported = {
        (node.module or "").split(".")[0] for node in tree.body if isinstance(node, ast.ImportFrom)
    } | {
        alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported.discard("__future__")
    assert imported <= set(sys.stdlib_module_names)


# --- U5/U3: the reference-count probe and the used-memory reading the warm pool needs -----------


class _EditPeer(http.server.BaseHTTPRequestHandler):
    """Labelled double of an Images Edit endpoint: records the multipart parts it received."""

    seen: ClassVar[list[dict[str, Any]]] = []
    fail_above: ClassVar[int] = 0

    def do_POST(self) -> None:
        import base64
        from email import policy
        from email.parser import BytesParser

        body = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body
        )
        names = [
            part.get_param("name", header="content-disposition") for part in message.iter_parts()
        ]
        _EditPeer.seen.append(
            {"path": self.path, "names": names, "auth": self.headers.get("Authorization")}
        )
        images = [name for name in names if name in vh.IMAGE_FIELD_NAMES]
        if _EditPeer.fail_above and len(images) > _EditPeer.fail_above:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        payload = json.dumps(
            {"data": [{"b64_json": base64.b64encode(vh.synthetic_png(8, 8, 0)).decode()}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def edit_peer() -> Iterator[str]:
    _EditPeer.seen = []
    _EditPeer.fail_above = 0
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _EditPeer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _probe_references(root: Path, url: str, count: int, field: str = "image") -> list[str]:
    return [
        "probe-references",
        "--project-root",
        str(root),
        "--host-profile",
        str(HOST_PROFILE),
        "--base-url",
        url,
        "--model",
        "m",
        "--api-key-file",
        ".secrets/probe-key",
        "--count",
        str(count),
        "--field-name",
        field,
        "--image-size",
        "16x16",
        "--timeout-seconds",
        "10",
        "--output-dir",
        "runs/refs",
    ]


def test_ref_synthetic_png_is_a_decodable_deterministic_png_and_inputs_differ() -> None:
    first = vh.synthetic_png(16, 12, 0)
    assert first == vh.synthetic_png(16, 12, 0)
    assert first != vh.synthetic_png(16, 12, 1)
    assert first.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", first[16:24]) == (16, 12)


@pytest.mark.parametrize("side", [0, -1, vh.MAX_PROBE_IMAGE_SIDE + 1, True])
def test_ref_synthetic_png_rejects_an_out_of_range_side(side: Any) -> None:
    with pytest.raises(vh.VastHostError, match="side"):
        vh.synthetic_png(side, 8, 0)


@pytest.mark.parametrize("count", [1, 2, 4, 10])
def test_ref_probe_sends_exactly_count_image_parts_under_the_requested_field(
    tmp_path: Path, edit_peer: str, count: int, capsys: pytest.CaptureFixture[str]
) -> None:
    _secret(tmp_path, "probe-key")
    assert vh.main(_probe_references(tmp_path, edit_peer, count, "image[]")) == 0
    seen = _EditPeer.seen[0]
    assert seen["path"] == "/v1/images/edits" and seen["auth"] == "Bearer dummy-token-value"
    assert seen["names"].count("image[]") == count and "image" not in seen["names"]
    record_text = (tmp_path / f"runs/refs/reference-probe-{count}.json").read_text("utf-8")
    record = json.loads(record_text)
    assert (record["status"], record["input_images"], record["requested_count"]) == (
        "ok",
        count,
        count,
    )
    assert "dummy-token-value" not in capsys.readouterr().out + record_text


def test_ref_probe_exits_3_and_records_a_refusal_above_the_endpoint_cap(
    tmp_path: Path, edit_peer: str
) -> None:
    _secret(tmp_path, "probe-key")
    _EditPeer.fail_above = 2
    assert vh.main(_probe_references(tmp_path, edit_peer, 2)) == 0
    assert vh.main(_probe_references(tmp_path, edit_peer, 4)) == 3
    record = json.loads((tmp_path / "runs/refs/reference-probe-4.json").read_text("utf-8"))
    assert (record["status"], record["http_status"]) == ("failed", 400)


@pytest.mark.parametrize("count", [0, -3, vh.MAX_PROBE_INPUT_IMAGES + 1])
def test_ref_probe_rejects_a_count_outside_the_allowlist(
    tmp_path: Path, edit_peer: str, count: int, capsys: pytest.CaptureFixture[str]
) -> None:
    _secret(tmp_path, "probe-key")
    assert vh.main(_probe_references(tmp_path, edit_peer, count)) == 2
    assert "--count" in capsys.readouterr().err
    assert _EditPeer.seen == []


def test_ref_probe_field_name_outside_the_allowlist_is_rejected(
    tmp_path: Path, edit_peer: str
) -> None:
    _secret(tmp_path, "probe-key")
    with pytest.raises(SystemExit):
        vh.main(_probe_references(tmp_path, edit_peer, 2, "file"))
    with pytest.raises(vh.VastHostError, match="field"):
        vh.probe_images(
            base_url=edit_peer,
            model="m",
            prompt="p",
            size="8x8",
            api_key=None,
            timeout_seconds=5,
            output_dir=tmp_path / "o",
            inference_steps=1,
            edit_images=[vh.synthetic_png(8, 8, 0)],
            image_field="file",
        )
    assert _EditPeer.seen == []


def test_ref_probe_output_must_stay_under_runs_and_the_endpoint_must_be_loopback(
    tmp_path: Path, edit_peer: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _secret(tmp_path, "probe-key")
    argv = _probe_references(tmp_path, edit_peer, 2)
    argv[argv.index("runs/refs")] = "elsewhere"
    assert vh.main(argv) == 2
    assert "runs/" in capsys.readouterr().err
    assert vh.main(_probe_references(tmp_path, "http://203.0.113.9:9", 2)) == 2
    assert "loopback" in capsys.readouterr().err
    assert _EditPeer.seen == []


def test_ref_probe_rejects_both_input_forms_and_a_non_slug_output_stem(tmp_path: Path) -> None:
    common: dict[str, Any] = {
        "base_url": "http://127.0.0.1:9",
        "model": "m",
        "prompt": "p",
        "size": "8x8",
        "api_key": None,
        "timeout_seconds": 1,
        "output_dir": tmp_path / "o",
        "inference_steps": 1,
    }
    with pytest.raises(vh.VastHostError, match="not both"):
        vh.probe_images(**common, edit_image=b"x", edit_images=[b"y"])
    with pytest.raises(vh.VastHostError, match="slug"):
        vh.probe_images(**common, edit_images=[b"y"], output_stem="../escape")


def test_pool_gpu_used_prints_the_highest_used_memory_and_the_sorted_compute_pids(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(vh, "default_runner", _smi(1234, "9, 10\n3, 5\n"))
    assert vh.main(["gpu-used"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "compute_pids": [3, 9],
        "total_mib": 46068,
        "used_mib": 1234,
    }


def test_pool_gpu_used_fails_instead_of_reporting_zero_when_the_query_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(vh, "default_runner", _smi(0, "", apps_code=9))
    assert vh.main(["gpu-used"]) == 2
    captured = capsys.readouterr()
    assert "could not list" in captured.err and captured.out == ""


def test_lif_hold_credential_preflight_expects_the_whole_profile_key_set() -> None:
    # F2: every service key is on the host after the push, so the preflight takes the profile's
    # key list and never a single --allow derived from this service's key.
    text = _script("serve_common.sh")
    block = text[text.index("hold_require_limits\n") :]
    call = block[block.index("vast_host_cmd foreign-credentials") :].splitlines()[0]
    assert '--profile "${REMOTE_PROFILE}"' in call
    assert "--allow" not in call

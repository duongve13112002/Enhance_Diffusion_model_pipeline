"""Host-probe orchestration with labelled process/DACL doubles; never live Codex."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_cli_worker_codex import TOOLS, World, cb, cw


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def test_probe_fresh_canary_denial_and_dacl_are_required(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    folders: list[Path] = []

    def dacl(folder: Path, timeout: int) -> str:
        assert (
            folder.parent == world.cwd
            and (folder / "canary.txt").read_bytes() == b"owned non-secret canary"
        )
        assert timeout == 20
        folders.append(folder)
        return "D:AI"

    monkeypatch.setattr(probe, "dacl_flag", dacl)

    def run(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" in argv:
            payload = json.loads(kwargs["input"])
            assert payload["tool_name"] == "spawn_agent"
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"hookSpecificOutput": {"permissionDecision": "deny"}}),
            )
        assert "sandbox" in argv and "-P" in argv and "-I" in argv
        assert any("canary.txt" in x for x in argv)
        return SimpleNamespace(returncode=77, stdout="")

    monkeypatch.setattr(probe, "run", run)
    report = world.root / "probe-report.json"
    result = probe.probe(world.config, world.cwd, "codex-dev", report)
    assert result["canary_denied"] and result["direct_adapter_denied"]
    assert result["dacl_flag"] == "D:AI" and len(folders) == 1 and not folders[0].exists()
    assert result["live_exec_resume"].startswith("not_run")
    assert "image_genimagegen" not in result["expected_hook_tools"]
    monkeypatch.setattr(
        probe, "run", lambda *args, **kw: SimpleNamespace(returncode=0, stdout="readable")
    )
    with pytest.raises(ValueError, match="canary denial FAILED"):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert len(folders) == 2 and all(not folder.exists() for folder in folders)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DACL wire only")
def test_dacl_flag_reports_auto_inheritance_without_assuming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    for flag in ("D:AI", "D:", "D:PAI"):
        monkeypatch.setattr(
            probe,
            "run",
            lambda *args, flag=flag, **kw: SimpleNamespace(
                returncode=0, stdout="O:SYG:SY" + flag + "(A;;FA;;;SY)"
            ),
        )
        assert probe.dacl_flag(tmp_path, 5) == flag

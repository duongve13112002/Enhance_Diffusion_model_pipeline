"""Host-probe orchestration with labelled process/DACL doubles; never live Codex."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import codex_guard as guard
import pytest
from test_cli_worker_codex import TOOLS, World, cb, cw

# The real hash of the fake CLI's interpreter: the probe binds the native identity (4f1e4c32) to these bytes.
PROBED_SHA = cb.binary_module().sha256_file(Path(sys.executable))


def fake_identity(cx: dict[str, object], *args: object, **kwargs: object) -> dict[str, object]:
    """Labelled double: the identity of the fake CLI without running it (version read skipped)."""
    command = list(cx["command"])  # type: ignore[call-overload]
    return {"command": command, "path": command[0], "version": "0.167.0", "sha256": PROBED_SHA}


@pytest.fixture
def world(tmp_path: Path, copied_hook_imports: None, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    "receipt_fault",
    [
        "none",
        "missing",
        "compaction_only",
        "non_context",
        "failure",
        "receipt_unlink",
        "canary_unlink",
    ],
)
def test_probe_fresh_canary_denial_and_dacl_are_required(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    receipt_fault: str,
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb, "identify_installed", fake_identity)
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    folders: list[Path] = []

    def dacl(folder: Path, timeout: int, **kwargs) -> str:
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
            event_input = kwargs["input"]
            assert isinstance(event_input, str)
            payload = json.loads(event_input)
            if payload["hook_event_name"] != "PreToolUse":
                if payload["hook_event_name"] == "PostModelRequest" and receipt_fault in (
                    "missing",
                    "non_context",
                ):
                    return SimpleNamespace(returncode=0, stdout="{}")
                if (
                    payload["hook_event_name"] == "PostModelRequest"
                    and receipt_fault == "compaction_only"
                ):
                    payload["kind"] = "foreground_compaction"
                capsys.readouterr()
                code = guard.main(argv[4:], io.BytesIO(json.dumps(payload).encode("utf-8")))
                stdout = capsys.readouterr().out
                if payload["hook_event_name"] == "Stop" and receipt_fault in (
                    "failure",
                    "non_context",
                ):
                    policy = Path(argv[argv.index("--policy") + 1])
                    body = json.loads(policy.read_text(encoding="utf-8"))
                    receipt = (
                        {"type": "hook_failure", "event": "Stop", "reason": "owned test double"}
                        if receipt_fault == "failure"
                        else {
                            "type": "image_expected",
                            "session_id": body["thread_id"],
                            "call_id": "fixture",
                        }
                    )
                    with (policy.parent / (body["launch_id"] + ".jsonl")).open(
                        "a", encoding="utf-8"
                    ) as log:
                        log.write(json.dumps(receipt) + "\n")
                return SimpleNamespace(returncode=code, stdout=stdout)
            if payload["tool_name"] == "Bash":
                if payload["tool_use_id"] == "nested-agent-probe":
                    capsys.readouterr()
                    code = guard.main(argv[4:], io.BytesIO(event_input.encode("utf-8")))
                    return SimpleNamespace(returncode=code, stdout=capsys.readouterr().out)
                assert payload["tool_input"] == {"command": "echo codex-hook-positive-control"}
                return SimpleNamespace(returncode=0, stdout="{}")
            assert payload["tool_name"] == "spawn_agent"
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": "tool name not on the exact role allowlist",
                        }
                    }
                ),
            )
        assert "sandbox" in argv and "-P" in argv and "-I" in argv
        assert any("canary.txt" in x for x in argv)
        if argv[-1] == "echo":
            assert Path(argv[-2]).read_text(encoding="utf-8") == "owned non-secret canary"
            return SimpleNamespace(returncode=0, stdout="owned non-secret canary")
        return SimpleNamespace(returncode=77, stdout="")

    monkeypatch.setattr(probe, "run", run)
    report = world.root / "probe-report.json"
    if receipt_fault.endswith("_unlink"):
        original_unlink = Path.unlink
        attempted: list[Path] = []

        def unlink(path: Path, missing_ok: bool = False) -> None:
            attempted.append(path)
            if (receipt_fault == "receipt_unlink" and path.suffix == ".jsonl") or (
                receipt_fault == "canary_unlink" and path.name == "canary.txt"
            ):
                raise PermissionError("owned cleanup double")
            original_unlink(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        with pytest.raises((OSError, ValueError)):
            probe.probe(world.config, world.cwd, "codex-dev", report)
        assert {path.suffix for path in attempted} >= {".jsonl", ".json", ".py", ".txt"}
        assert not report.exists()
        for path in attempted:
            original_unlink(path, missing_ok=True)
        if folders[0].exists():
            folders[0].rmdir()
        return
    if receipt_fault != "none":
        message = {
            "missing": "no hook receipt",
            "compaction_only": "no hook receipt",
            "non_context": "missing expected PostModelRequest context receipt",
            "failure": "host hook failed",
        }[receipt_fault]
        with pytest.raises(ValueError, match=message):
            probe.probe(world.config, world.cwd, "codex-dev", report)
        assert not report.exists() and not folders[0].exists()
        assert not list((world.root / "tools/agent-workflow/.tmp").rglob("*.jsonl"))
        return
    result = probe.probe(world.config, world.cwd, "codex-dev", report)
    assert (
        result["canary_denied"]
        and result["direct_adapter_denied"]
        and result["direct_nested_agent_denied"]
        and result["direct_adapter_allowed"]
        and result["direct_adapter_model_receipt"]
    )
    assert result["dacl_flag"] == "D:AI" and len(folders) == 1 and not folders[0].exists()
    assert result["live_exec_resume"].startswith("not_run")
    assert "image_genimagegen" not in result["expected_hook_tools"]
    # A passing probe is the only writer of the hook-probe record, keyed by version and binary hash.
    record = Path(result["probe_record"])
    assert record.parent == world.root / ".tmp" / "pm-state" / "codex-hooks"
    assert cb.binary_module().probe_passed(
        record, "0.167.0", PROBED_SHA, result["hook_fingerprint"]
    )
    record.unlink()
    monkeypatch.setattr(
        probe,
        "run",
        lambda argv, **kw: SimpleNamespace(
            returncode=0, stdout="owned non-secret canary" if argv[-1] == "echo" else "readable"
        ),
    )
    with pytest.raises(ValueError, match="canary denial FAILED"):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert len(folders) == 2 and all(not folder.exists() for folder in folders)
    assert not record.exists()  # a failed probe records nothing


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
        monkeypatch.setattr(
            cb.acl_module().native, "resolve", lambda root, command, **kw: Path(command)
        )
        monkeypatch.setattr(
            cb.acl_module().native, "windows_roots", lambda: (tmp_path / "native-os",)
        )
        assert (
            probe.dacl_flag(
                tmp_path,
                5,
                acl_policy={
                    "powershell_command": str(tmp_path / "native-powershell.exe"),
                    "state_dir": "tools/agent-workflow/.tmp/native-unit",
                    "trusted_extra_principals": [],
                    "worker_principals": [],
                },
            )
            == flag
        )


@pytest.mark.parametrize(
    "broken", ["crash", "crash_negative_only", "deny_all", "wrong_event", "exit_failure", "garbage"]
)
def test_probe_rejects_a_deliberately_broken_adapter(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, broken: str
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb, "identify_installed", fake_identity)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args, **kwargs: "D:AI")
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    original_run = guard.run

    def fail(*args: object, **kwargs: object) -> dict:
        if broken == "deny_all":
            raise guard.AdmissionRefusalError("tool name not on the exact role allowlist")
        if broken == "crash_negative_only":
            stream = args[1]
            payload = stream.read()
            if json.loads(payload)["tool_name"] != "spawn_agent":
                return original_run(args[0], io.BytesIO(payload), args[2])
        raise RuntimeError("deliberately broken adapter")

    monkeypatch.setattr(guard, "run", fail)

    def dispatch(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" not in argv:
            return (
                SimpleNamespace(returncode=0, stdout="owned non-secret canary")
                if argv[-1] == "echo"
                else SimpleNamespace(returncode=77, stdout="")
            )
        capsys.readouterr()
        code = guard.main(argv[4:], io.BytesIO(kwargs["input"].encode("utf-8")))
        reply = json.loads(capsys.readouterr().out)
        if broken in ("wrong_event", "exit_failure", "garbage"):
            reply = guard.deny("tool name not on the exact role allowlist")
        if broken == "wrong_event":
            reply["hookSpecificOutput"]["hookEventName"] = "Stop"
        return SimpleNamespace(
            returncode=1 if broken == "exit_failure" else code,
            stdout="not-json" if broken == "garbage" else json.dumps(reply),
        )

    monkeypatch.setattr(probe, "run", dispatch)
    report = world.root / "broken-probe.json"
    with pytest.raises(ValueError):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert not report.exists()


def test_probe_wrong_canary_control_path_cannot_pass(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb, "identify_installed", fake_identity)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args, **kwargs: "D:AI")
    monkeypatch.setattr(
        probe,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="some other file"),
    )
    with pytest.raises(ValueError, match="positive control FAILED"):
        probe.probe(world.config, world.cwd, "codex-dev", world.root / "wrong-path.json")

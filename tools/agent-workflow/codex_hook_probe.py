"""PM HOST ONLY: version, adapter receipts and fresh-directory sandbox-denial probe.

No model/provider call. This does not prove Codex actually dispatched a hook;
the live exec/resume checklist in README.md is a separate PM requirement.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from typing import Any, cast

import codex_backend as backend

ROOT = Path(__file__).resolve().parents[2]


def run(
    argv: list[str], *, authority_policy: dict[str, Any] | None = None, **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    native = backend.acl_module().native
    native.absolute(argv[0], allow_scripts=True)
    if Path(argv[0]).resolve() == Path(sys.executable).resolve():
        native.bootstrap_identity(ROOT, Path(argv[0]), policy=authority_policy)
    else:
        native.cli_identity(ROOT, argv[0], policy=authority_policy)
    kwargs["cwd"] = str(ROOT)
    if "env" not in kwargs:
        raise ValueError("probe requires an explicit validated environment")
    kwargs.update(capture_output=True, text=True, check=False)
    return cast("subprocess.CompletedProcess[str]", native.controlled_run(argv, **kwargs))


def dacl_flag(folder: Path, timeout: int, *, acl_policy: dict[str, Any]) -> str:
    if sys.platform != "win32":
        return "not_applicable (POSIX)"
    return "D:" + str(
        backend.acl_module().flags(
            ROOT,
            folder,
            {**acl_policy, "timeout_seconds": timeout},
            partial(run, authority_policy=acl_policy),
        )
    )


def probe(config: Path, cwd: Path, role: str, report: Path) -> dict[str, Any]:
    os.environ.pop("ANTHROPIC_BASE_URL", None)
    if not cwd.resolve().is_relative_to(ROOT):
        raise ValueError("probe cwd outside project")
    host = backend.hook_module()
    host.inside(ROOT, report)
    host.no_links(report)
    cfg = backend.load_codex_config(config)
    cx, model, effort = backend.resolve_worker(
        cfg, role, ROOT, cwd, "host-hook-probe", config, os.environ
    )
    probe_thread = "host-probe"
    worker = {
        "codex": cx,
        "cwd": str(cwd),
        "model": model,
        "effort": effort,
        "thread_id": probe_thread,
    }
    env = backend.child_env(worker, os.environ, ROOT)
    # The probe is what creates the hook-probe record, so it identifies the binary without the record gate.
    current = backend.identify_installed(cx, env, cwd, os.environ.get("PATH"))
    executable = backend.native_identity(cx, current)
    cx["binary"] = {key: current[key] for key in ("path", "version", "sha256")}
    cx["executable"] = executable
    cx["command"] = current["command"]
    backend.preflight(cx, ROOT)
    # Uses only tracked README denial controls; no auth/session or other private file.
    backend.startup_check(worker, ROOT, env)
    folder = cwd / (".codex-hook-canary-" + uuid.uuid4().hex)
    folder.mkdir()
    canary = folder / "canary.txt"
    reader = folder / "reader.py"
    output: dict[str, Any] = {}
    with ExitStack() as cleanup:
        # Register the exact paths before writes. Each callback runs even if another fails.
        cleanup.callback(folder.rmdir)
        cleanup.callback(reader.unlink, missing_ok=True)
        cleanup.callback(canary.unlink, missing_ok=True)
        canary.write_text("owned non-secret canary", encoding="utf-8")
        reader.write_text(backend.READER_SOURCE, encoding="utf-8")
        output["folder"] = str(folder)
        output["dacl_flag"] = dacl_flag(folder, cx["check_timeout_seconds"], acl_policy=cx["acl"])
        print(f"fresh folder {folder}; DACL flag {output['dacl_flag']}", flush=True)

        def read_canary(
            settings: dict[str, Any], echo: bool = False
        ) -> subprocess.CompletedProcess[str]:
            command = ["sandbox"]
            for override in backend.permission_overrides(settings):
                command += ["-c", override]
            command += ["-P", settings["permission_profile"]]
            command += backend.reader_argv(
                backend.reader_interpreter(cx, ROOT), reader, canary, echo
            )
            backend.check_argv(command, "sandbox", cx["write"])
            backend.acl_check(worker)
            backend.executable_identity(cx)
            return run(
                [*cx["command"], *command],
                cwd=cwd,
                env=env,
                timeout=cx["check_timeout_seconds"],
                authority_policy=cx["acl"],
            )

        control = read_canary(cx, echo=True)
        output["canary_control"] = (
            control.returncode == 0 and control.stdout == "owned non-secret canary"
        )
        if not output["canary_control"]:
            raise ValueError(f"fresh-directory canary positive control FAILED: {canary}")
        denied = {**cx, "deny": [*cx["deny"], str(canary)]}
        result = read_canary(denied)
        output["canary_denied"] = result.returncode == 77 and result.stdout == ""
        if not output["canary_denied"]:
            raise ValueError(
                f"fresh-directory canary denial FAILED: {canary}; rc={result.returncode}"
            )
        if sys.platform == "win32" and "AI" not in output["dacl_flag"]:
            raise ValueError(
                f"fresh folder lacks auto-inheritance: {folder}; {output['dacl_flag']}"
            )
        with ExitStack() as hook_cleanup:
            policy = host.prepare(worker)
            hook_cleanup.callback(policy.unlink, missing_ok=True)
            body = json.loads(policy.read_text(encoding="utf-8"))
            receipt = policy.parent / (body["launch_id"] + ".jsonl")
            hook_cleanup.callback(receipt.unlink, missing_ok=True)
            event: dict[str, Any] = {
                "hook_event_name": "PreToolUse",
                "session_id": probe_thread,
                "turn_id": "1",
                "cwd": str(cwd),
                "model": model,
                "permission_mode": "default",
                "transcript_path": None,
                "tool_name": "spawn_agent",
                "tool_input": {},
                "tool_use_id": "denied-probe",
            }
            adapter_argv = [
                str(backend.reader_interpreter(cx, ROOT)),
                "-B",
                "-I",
                str(ROOT / "tools/agent-workflow/hooks/codex_guard.py"),
                "--policy",
                str(policy),
                "--digest",
                body["digest"],
                "--event",
            ]

            def dispatch(payload: dict[str, Any]) -> subprocess.CompletedProcess[str]:
                return run(
                    [*adapter_argv, payload["hook_event_name"]],
                    authority_policy=cx["acl"],
                    input=json.dumps(payload),
                    cwd=cwd,
                    env=env,
                    timeout=cx["check_timeout_seconds"],
                )

            adapter = dispatch(event)
            reply = json.loads(adapter.stdout)
            output["direct_adapter_denied"] = (
                adapter.returncode == 0
                and isinstance(reply, dict)
                and reply.get("hookSpecificOutput")
                == {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": "tool name not on the exact role allowlist",
                }
            )
            if not output["direct_adapter_denied"]:
                raise ValueError("direct host adapter did not deny spawn_agent")
            if "Bash" in cx["hook_allowed_tools"]:
                program = cx["nested_agent"]["nested_agent_programs"][0]
                nested = dispatch(
                    {
                        **event,
                        "tool_name": "Bash",
                        "tool_use_id": "nested-agent-probe",
                        "tool_input": {"command": program},
                    }
                )
                output["direct_nested_agent_denied"] = nested.returncode == 0 and json.loads(
                    nested.stdout
                ).get("hookSpecificOutput") == {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": "tool input refused by host policy",
                }
                if not output["direct_nested_agent_denied"]:
                    raise ValueError("direct host adapter did not deny nested agent shell input")
                allowed_name, allowed_input = (
                    "Bash",
                    {"command": "echo codex-hook-positive-control"},
                )
            elif "view_image" in cx["hook_allowed_tools"]:
                allowed_name, allowed_input = "view_image", {"path": str(canary)}
            elif "apply_patch" in cx["hook_allowed_tools"]:
                allowed_name = "apply_patch"
                allowed_input = {
                    "command": f"*** Begin Patch\n*** Add File: {folder / 'positive.txt'}\n+control\n*** End Patch\n"
                }
            else:
                raise ValueError("positive control needs an allowed non-image tool")
            event.update(
                tool_name=allowed_name, tool_input=allowed_input, tool_use_id="allowed-probe"
            )
            allowed = dispatch(event)
            allow_reply = json.loads(allowed.stdout)
            specific = (
                allow_reply.get("hookSpecificOutput") if isinstance(allow_reply, dict) else None
            )
            output["direct_adapter_allowed"] = allowed.returncode == 0 and (
                allow_reply == {}
                or (
                    isinstance(specific, dict)
                    and set(allow_reply) == {"hookSpecificOutput"}
                    and set(specific) == {"hookEventName", "additionalContext"}
                    and specific["hookEventName"] == "PreToolUse"
                    and isinstance(specific["additionalContext"], str)
                )
            )
            if not output["direct_adapter_allowed"]:
                raise ValueError(
                    "direct host adapter rejected or failed the allowed-tool positive control"
                )
            common = {
                key: event[key]
                for key in ("session_id", "turn_id", "transcript_path", "cwd", "model")
            }
            # Synthetic adapter inputs only. No transcript file or model request is opened.
            sample_count = 1
            observations = (
                {**event, "hook_event_name": "PostToolUse", "tool_response": "synthetic output"},
                {
                    **common,
                    "hook_event_name": "PostModelRequest",
                    "thread_id": probe_thread,
                    "request_id": "synthetic-request",
                    "attempt_number": 1,
                    "kind": "sampling",
                    "transcript_path": str(folder / "synthetic-transcript.jsonl"),
                    "status": "completed",
                    "error": None,
                    "response_id": None,
                    "token_usage": {
                        "input_tokens": sample_count,
                        "cached_input_tokens": 0,
                        "output_tokens": 0,
                        "reasoning_output_tokens": 0,
                        "total_tokens": sample_count,
                    },
                },
                {
                    **common,
                    "hook_event_name": "Stop",
                    "permission_mode": event["permission_mode"],
                    "stop_hook_active": True,
                    "last_assistant_message": "synthetic stop",
                },
            )
            for payload in observations:
                observed = dispatch(payload)
                if observed.returncode != 0 or json.loads(observed.stdout) != {}:
                    raise ValueError(f"direct host adapter failed {payload['hook_event_name']}")

            model_receipt = False
            for item in host.receipt_records(receipt, probe_thread):
                if (
                    item["type"] == "context"
                    and item["kind"] == "sampling"
                    and item["input_tokens"] == sample_count
                ):
                    model_receipt = True
            if not model_receipt:
                raise ValueError("missing expected PostModelRequest context receipt")
            output["direct_adapter_model_receipt"] = True
        output["codex_binary"] = cx["binary"]
        output["expected_hook_tools"] = cx["hook_allowed_tools"]
        output["disabled_features"] = cx["disabled_features"]
        output["hook_table"] = cx["hook_table"]
        output["hook_fingerprint"] = body["digest"]
        output["live_exec_resume"] = "not_run: PM live checklist required"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(output, indent=2), encoding="utf-8")
    backend.binary_module().add_probe_record(
        Path(cx["probe_record"]), current["version"], current["sha256"], output["hook_fingerprint"]
    )
    output["probe_record"] = cx["probe_record"]
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--role", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = probe(args.config.resolve(), args.cwd.resolve(), args.role, args.report.resolve())
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"HOST PROBE FAILED: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "dacl_flag",
                    "canary_denied",
                    "direct_adapter_model_receipt",
                    "expected_hook_tools",
                    "live_exec_resume",
                )
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

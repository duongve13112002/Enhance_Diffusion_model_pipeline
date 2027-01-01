"""CPU tests of the option (b) session runner: tunnel supervision, phases, stage and teardown.

Evidence class: ``unit`` / ``contract`` with labelled doubles. The remote host is ``FakeHost``: an
in-process executor that parses the exact ``cd <root> && ...`` command strings the session sends
and answers like the real helpers would. Service endpoints are stdlib loopback HTTP servers that
accept only the key the fake host received through ``store-token`` stdin, so the identity,
keyless and wrong-key checks run for real. No ssh, no network beyond loopback, no GPU, no Vast.
Test names carry the pre-mortem row they close
(``tasks/archive/closed-20261231/R3_VAST_B_TASK.md``).
"""

from __future__ import annotations

import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shlex
import shutil
import sys
import threading
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, BinaryIO
from unittest import mock

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction
from image_correction import vast_evidence_pull as pull
from image_correction import vast_host
from image_correction import vast_remote as vr
from image_correction import vast_remote_session as vs
from image_correction import vast_transfer_stage as transfer
from image_correction.vast_flow_profile import TRANSFER_ARCHIVE, TRANSFER_MANIFEST, place_transfer
from image_correction.vast_host import VastHostError, load_host_profile
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.test_vast_evidence_pull import BOOT_ID, clean_runner
from tests.unit.test_vast_transfer_stage import SOURCE, make_pair, make_project, sha

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")

TEMPLATE_FILES = (
    "configs/vast/l40s-host.json",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/external-qwen.example.yaml",
    "configs/evaluation/r3-e2e-generation-plan.example.json",
    "scripts/r3_e2e/run_generation_e2e.py",
)
HOST = "203.0.113.7"
SSH_PORT = 34567
PROXY_HOST = "ssh7.vast.ai"
PROXY_PORT = 24567
SSH_KEY_TEXT = "dummy-ssh-identity-not-a-real-key"
HF_TOKEN = "hf_dummyTokenValue123456"
RENTAL_EPOCH = "1900000000"
RENTAL_BOOT_SAMPLE = "00112233-4455-6677-8899-aabbccddeeff:30000000"
DIRECT = vr.make_endpoint("direct", HOST, SSH_PORT, "root")
PROXY = vr.make_endpoint("proxy", PROXY_HOST, PROXY_PORT, "root")
# test-only: nvidia-smi totals and per-service GPU footprints the fake host reports (MiB).
TOTAL_MIB = 46068
FOOTPRINT_MIB = {"vlm": 12000, "sglang": 25000}


def _blob(key_type: str, payload: bytes) -> bytes:
    name = key_type.encode("ascii")
    return len(name).to_bytes(4, "big") + name + len(payload).to_bytes(4, "big") + payload


def _host_key(payload: bytes = b"\x01" * 32) -> vr.HostKey:
    import base64

    return vr.HostKey("ssh-ed25519", base64.b64encode(_blob("ssh-ed25519", payload)).decode())


def _scan(*keys: vr.HostKey, host: str = HOST) -> str:
    return "".join(f"{host} {key.key_type} {key.blob_b64}\n" for key in keys)


class Clock:
    """Fake monotonic clock; ``sleep`` advances it, so waits cost no real time."""

    def __init__(self) -> None:
        self.now_value = 1000.0

    def now(self) -> float:
        return self.now_value

    def sleep(self, seconds: float) -> None:
        self.now_value += seconds

    def advance_minutes(self, minutes: float) -> None:
        self.now_value += minutes * 60.0


class FakeProc:
    """A child process double: running until ``finish_after`` polls, a terminate or a kill."""

    def __init__(
        self,
        *,
        exit_code: int | None = None,
        finish_after: int | None = None,
        finish_code: int = 0,
        on_finish: Callable[[], None] | None = None,
        ignore_terminate: bool = False,
    ) -> None:
        self.exit_code = exit_code
        self._finish_after = finish_after
        self._finish_code = finish_code
        self._on_finish = on_finish
        self._ignore_terminate = ignore_terminate
        self.polls = 0
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        if self.exit_code is None and self._finish_after is not None:
            self.polls += 1
            if self.polls > self._finish_after:
                self.exit_code = self._finish_code
                if self._on_finish:
                    self._on_finish()
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True
        if not self._ignore_terminate and self.exit_code is None:
            self.exit_code = -15

    def kill(self) -> None:
        self.killed = True
        self.exit_code = -9


class FakeHost:
    """The rented host as seen through ``ssh``: parses command strings, answers like the kit."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # Reentrant: a test hook may run a watchdog tick, which scans the host key again.
        self.lock = threading.RLock()
        self.host_key = _host_key()
        # Per network path: the host keys ssh-keyscan prints, and which paths are unreachable.
        self.keys_by_host: dict[str, list[vr.HostKey]] = {
            HOST: [self.host_key],
            PROXY_HOST: [self.host_key],
        }
        self.scan_down: set[str] = set()
        self.ssh_down: set[str] = set()
        self.tunnel_down: set[str] = set()
        self.ssh_hosts: list[str] = []
        self.keyscan_ports: list[tuple[str, int]] = []
        self.gpu_name = "NVIDIA L40S"
        self.footprint: dict[str, int] = dict(FOOTPRINT_MIB)
        self.zombies: set[str] = set()
        self.gpu_samples: list[int] = []
        self.gguf_fails: set[str] = set()
        self.ref_fail: set[tuple[int, str]] = set()
        self.ref_calls: list[tuple[int, str]] = []
        self.ref_input_images: dict[int, int] = {}
        self.format_started: list[tuple[str, str]] = []
        self.profile: vr.RemoteProfile | None = None
        self.events: list[str] = []
        self.calls: list[tuple[list[str], bytes | None]] = []
        self.raw_commands: list[str] = []
        self.pushed: dict[str, str] = {}
        self.holds: list[tuple[str, list[str]]] = []
        self.pid_of: dict[str, int] = {}
        self.alive: dict[int, bool] = {}
        self.cat_calls: dict[str, int] = {}
        self.ready_after = 0
        self.ready_override: dict[str, dict[str, Any]] = {}
        self.hold_dies: set[str] = set()
        self.served_model: dict[str, str] = {}
        self.open_endpoints: set[str] = set()
        self.exit_codes: dict[str, int] = {}
        self.gpu_free_codes: list[int] = []
        self.remote_files: dict[str, bytes] = {}
        self.hash_override: dict[str, str] = {}
        self.cat_override: dict[str, bytes] = {}
        self.find_rows: list[str] | None = None
        # A cloned-host tree: when set, the credential check runs the REAL vast_host helper on it.
        self.host_root: Path | None = None
        self.credential_reports: list[dict[str, Any]] = []
        self.uploads: dict[str, bytes] = {}
        self.unpack_stdin: list[bytes | None] = []
        self.staged_epoch: str | None = RENTAL_EPOCH
        self.staged_elapsed = 0.0
        self.checkout_has_origin = False
        self.stderr_for: dict[str, str] = {}
        self.on_command: dict[str, Callable[[], None]] = {}
        self.tunnels: list[tuple[list[str], FakeProc]] = []
        self.tunnel_exit_code: int | None = None
        self.e2e_argvs: list[list[str]] = []
        self.e2e_code = 0
        self.popen_envs: list[dict[str, str]] = []
        self.next_pid = 4321
        self.servers: dict[str, http.server.ThreadingHTTPServer] = {}
        self.ports: dict[str, int] = {}

    # -- loopback endpoints (the tunnel's far end) ---------------------------------------

    def start_servers(self, names: Sequence[str]) -> None:
        host = self
        for name in names:

            class Handler(http.server.BaseHTTPRequestHandler):
                service = name

                def do_GET(self) -> None:
                    assert host.profile is not None
                    spec = host.profile.services[self.service]
                    key = host.pushed.get(spec.key_file)
                    open_door = self.service in host.open_endpoints
                    if not open_door and (
                        key is None or self.headers.get("Authorization") != f"Bearer {key}"
                    ):
                        self.send_response(401)
                        self.end_headers()
                        return
                    model = host.served_model.get(self.service, spec.model)
                    body = json.dumps({"data": [{"id": model}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, format: str, *args: Any) -> None:
                    return None

            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.servers[name] = server
            self.ports[name] = int(server.server_address[1])

    def stop_servers(self) -> None:
        for server in self.servers.values():
            server.shutdown()
            server.server_close()

    # -- processes -------------------------------------------------------------------------

    def popen(self, argv: Sequence[str], log_path: Path, env: Any) -> FakeProc:
        self.popen_envs.append(dict(env))
        if Path(argv[0]).name == "ssh":
            target = next(item for item in argv if re.fullmatch(r"[a-z_][a-z0-9_-]*@\S+", item))
            reached = target.split("@", 1)[1]
            down = reached in self.ssh_down or reached in self.tunnel_down
            proc = FakeProc(exit_code=vs.SSH_FAILURE_EXIT if down else self.tunnel_exit_code)
            self.tunnels.append((list(argv), proc))
            self.events.append("tunnel-start")
            return proc
        self.e2e_argvs.append(list(argv))
        self.events.append("e2e-start")
        run_id = list(argv)[list(argv).index("--run-id") + 1]

        def write_outputs() -> None:
            out = self.root / "runs" / run_id
            out.mkdir(parents=True, exist_ok=True)
            (out / "result.json").write_bytes(b'{"dummy":true}')

        return FakeProc(finish_after=2, finish_code=self.e2e_code, on_finish=write_outputs)

    # -- executor ----------------------------------------------------------------------------

    def execute(
        self, argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        with self.lock:
            return self._execute(list(argv), stdin)

    def _execute(self, argv: list[str], stdin: bytes | None) -> tuple[int, bytes, bytes]:
        name = Path(argv[0]).name
        if name == "ssh-keyscan":
            self.events.append("keyscan")
            scanned = argv[-1]
            self.keyscan_ports.append((scanned, int(argv[argv.index("-p") + 1])))
            if scanned in self.scan_down:
                return 1, b"", b"connection timed out"
            return 0, _scan(*self.keys_by_host.get(scanned, []), host=scanned).encode(), b""
        assert name == "ssh", argv
        assert self.profile is not None
        vr.audit_ssh_argv(argv, self.profile, tunnel=False, allowed_services=())
        target = next(item for item in argv if re.fullmatch(r"[a-z_][a-z0-9_-]*@\S+", item))
        reached = target.split("@", 1)[1]
        self.ssh_hosts.append(reached)
        if reached in self.ssh_down:
            return vs.SSH_FAILURE_EXIT, b"", b"ssh: connect to host failed"
        command = argv[-1]
        assert "\\" not in command, "PLA-04: a remote command must be POSIX only"
        self.raw_commands.append(command)
        self.calls.append((argv, stdin))
        words = self._words(command)
        key = self.exit_codes.get("*", 0)
        code, out = self._dispatch(words, stdin)
        err = self.stderr_for.get(words[0] if words else "", "")
        return (code or key), out.encode() if isinstance(out, str) else out, err.encode()

    def _words(self, command: str) -> list[str]:
        tokens = shlex.split(command)
        if "nohup" in tokens:
            inner = tokens[tokens.index("-c") + 1]
            self.background = True
            tokens = shlex.split(inner)
        assert tokens[0] == "cd" and tokens[2] == "&&", tokens
        self.cwd = tokens[1]
        body = tokens[3:]
        if body and body[0] == "env":
            body = body[1:]
            while body and re.fullmatch(r"[A-Z][A-Z0-9_]*=.*", body[0]):
                body = body[1:]
        return body

    def _service_by(self, **match: str) -> str:
        assert self.profile is not None
        for name, spec in self.profile.services.items():
            if all(getattr(spec, field) == value for field, value in match.items()):
                return name
        raise AssertionError(match)

    def ready_record(self, name: str) -> str:
        assert self.profile is not None
        spec = self.profile.services[name]
        record: dict[str, Any] = {
            "schema_version": vr.READY_SCHEMA,
            "service_id": spec.service_id,
            "provider": spec.provider,
            "runtime": spec.runtime,
            "model": spec.model,
            "runtime_version": spec.runtime_version,
            "port": spec.remote_proxy_port,
            "key_sha256": vr.key_sha256(self.pushed[spec.key_file]),
            "pid": self.pid_of[name],
            "hold_deadline_epoch": 1_900_000_000,
        }
        record.update(self.ready_override.get(name, {}))
        return json.dumps(record)

    def _dispatch(self, w: list[str], stdin: bytes | None) -> tuple[int, str | bytes]:
        assert self.profile is not None
        if w[:2] == ["test", "-e"] and w[-1].endswith(vast_host.SESSION_START_FILE):
            return (0 if self.checkout_has_origin else 1), ""
        if w == ["git", "rev-parse", "HEAD"]:
            return 0, COMMIT + "\n"
        if w == ["python3", "-B", "-m", "image_correction.vast_host", "rental-boot-sample"]:
            return 0, RENTAL_BOOT_SAMPLE + "\n"
        if w[:5] == ["python3", "-B", "-m", "image_correction.vast_host", "session-start"]:
            assert "--verify" in w
            return self._helper(w[4], w[5:], stdin)
        if w[:1] == ["nvidia-smi"]:
            return 0, f"0, {self.gpu_name}, 46068, 0, 570.133.20, 8.9\n"
        if w[:4] == [".venv/bin/python", "-B", "-m", "image_correction.vast_host"]:
            return self._helper(w[4], w[5:], stdin)
        if w[:1] == ["bash"] and "--hold" in w:
            name = self._service_by(hold_script=w[1])
            self.events.append(f"hold-start:{name}")
            if "run-hold" in self.on_command:
                self.on_command["run-hold"]()
            pid = self.next_pid
            self.next_pid += 1
            self.holds.append((name, w))
            self.pid_of[name] = pid
            chosen = w[w.index("--weights-format") + 1] if "--weights-format" in w else ""
            self.format_started.append((name, chosen))
            dies = name in self.hold_dies or (name in self.gguf_fails and chosen == "gguf")
            self.alive[pid] = not dies
            return 0, f"{pid}\n"
        if w[:1] == ["bash"] and w[2:3] == ["stop"]:
            name = self._service_by(hold_script=w[1])
            self.events.append(f"stop-command:{name}")
            self.alive[self.pid_of[name]] = False
            return 0, ""
        if w[:2] == ["bash", "scripts/vast/unpack_bundle.sh"]:
            self.events.append("unpack")
            self.unpack_stdin.append(stdin)
            self.unpack_words = w
            if "--rental-start-epoch" in w and not self.exit_codes.get("unpack", 0):
                epoch = w[w.index("--rental-start-epoch") + 1]
                if self.staged_epoch is not None and self.staged_epoch != epoch:
                    return 2, "the rental start conflicts with the staged origin"
                self.staged_epoch = epoch
                self.staged_elapsed = float(w[w.index("--minimum-rental-elapsed-seconds") + 1])
            return self.exit_codes.get("unpack", 0), ""
        if w[:1] == ["cat"] and w[1:2] != ["--"]:
            name = self._service_by(ready_name=Path(w[1]).stem)
            self.cat_calls[name] = self.cat_calls.get(name, 0) + 1
            pid = self.pid_of.get(name)
            if pid is None or not self.alive.get(pid) or self.cat_calls[name] <= self.ready_after:
                return 1, ""
            return 0, self.ready_record(name)
        if w[:1] == ["touch"]:
            name = self._service_by(ready_name=Path(w[1]).stem)
            self.events.append(f"stop-file:{name}")
            if name in self.pid_of:
                self.alive[self.pid_of[name]] = False
            return 0, ""
        if w[:1] in (["rm"], ["mkdir"]):
            return 0, ""
        if w[:1] == ["find"]:
            rows = self.find_rows
            if rows is None:
                rows = [f"{len(data)} {path}" for path, data in sorted(self.remote_files.items())]
            return 0, "".join(row + "\n" for row in rows)
        if w[:2] == ["sha256sum", "--"]:
            path = w[2]
            digest = (
                self.hash_override.get(path) or hashlib.sha256(self.remote_files[path]).hexdigest()
            )
            return 0, f"{digest}  {path}\n"
        if w[:2] == ["sha256sum", "-c"]:
            self.events.append("sha256sum-check")
            return self.exit_codes.get("sha256sum-c", 0), ""
        if w[:2] == ["cat", "--"]:
            return 0, self.cat_override.get(w[2], self.remote_files.get(w[2], b""))
        if w[:1] == ["dd"]:
            target = f"{self.cwd}/{w[1].removeprefix('of=')}"
            self.uploads[target] = stdin or b""
            self.events.append(f"upload:{Path(target).name}")
            return self.exit_codes.get("dd", 0), ""
        if w[:2] == ["git", "clone"]:
            self.events.append("clone")
            return 0, ""
        raise AssertionError(f"the fake host got an unexpected command: {w}")

    def gpu_used_line(self) -> str:
        """What ``vast_host gpu-used`` prints: used MiB and the compute pids of live holders."""

        running = [name for name, pid in self.pid_of.items() if self.alive.get(pid)]
        lingering = [name for name in self.zombies if name in self.pid_of]
        used = sum(self.footprint[name] for name in running)
        pids = sorted(self.pid_of[name] for name in [*running, *lingering])
        self.gpu_samples.append(used)
        return json.dumps({"compute_pids": pids, "total_mib": TOTAL_MIB, "used_mib": used}) + "\n"

    def _real_foreign_credentials(self, args: list[str]) -> tuple[int, str]:
        """Run the shipped ``vast_host foreign-credentials`` against the cloned-host tree."""

        assert self.host_root is not None
        words = [str(self.host_root) if word == "." else word for word in args]
        out = io.StringIO()
        # Clearing the process environment loses empty Git settings on Windows.
        with mock.patch.object(os, "environ", {}), contextlib.redirect_stdout(out):
            code = vast_host.main(["foreign-credentials", *words])
        self.credential_reports.append(json.loads(out.getvalue()))
        return code, out.getvalue()

    def _probe_references(self, args: list[str]) -> tuple[int, str]:
        count = int(args[args.index("--count") + 1])
        field = args[args.index("--field-name") + 1]
        self.ref_calls.append((count, field))
        if (count, field) in self.ref_fail or (count, "*") in self.ref_fail:
            return 3, json.dumps({"status": "rejected", "error": f"{field} not accepted"}) + "\n"
        shown = self.ref_input_images.get(count, count)
        return 0, json.dumps({"status": "ok", "input_images": shown}) + "\n"

    def _helper(self, sub: str, args: list[str], stdin: bytes | None) -> tuple[int, str]:
        self.events.append(f"helper:{sub}")
        if sub in self.on_command:
            self.on_command[sub]()
        self.helper_calls = getattr(self, "helper_calls", [])
        self.helper_calls.append((sub, args))
        if sub == "foreign-credentials" and sub not in self.exit_codes and self.host_root:
            return self._real_foreign_credentials(args)
        if sub == "store-token":
            file = args[args.index("--file") + 1]
            self.pushed[file] = (stdin or b"").decode().strip()
            if self.host_root is not None:
                target = self.host_root / file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.pushed[file] + "\n", encoding="utf-8")
            self.events.append(f"store-token:{Path(file).name}")
            return self.exit_codes.get(sub, 0), "stored\n"
        if sub == "gpu-used":
            return self.exit_codes.get(sub, 0), self.gpu_used_line()
        if sub == "session-start" and "--verify" in args and sub not in self.exit_codes:
            expected = args[args.index("--rental-start-epoch") + 1]
            if self.staged_epoch != expected:
                return 2, "the staged rental origin is missing or mismatched"
            return 0, json.dumps(
                {
                    "rental_start_epoch": int(expected),
                    "elapsed_seconds": self.staged_elapsed,
                }
            )
        if sub == "probe-references":
            return self._probe_references(args)
        if sub == "holder-state":
            pid = int(args[args.index("--pid") + 1])
            state = "running" if self.alive.get(pid) else "exited"
            return self.exit_codes.get(sub, 0), f"{pid} {state}\n"
        if sub == "gpu-free":
            code = self.gpu_free_codes.pop(0) if self.gpu_free_codes else 0
            self.events.append("gpu-free")
            return code, f"gpu_used_mib=0 released={str(code == 0).lower()} compute_apps={code}\n"
        if sub == "scrub":
            self.events.append("scrub")
            if self.host_root is not None and "--secret" in args:
                for name in args[args.index("--secret") + 1 :: 2]:
                    (self.host_root / ".secrets" / name).unlink(missing_ok=True)
        return self.exit_codes.get(sub, 0), "{}\n"


PLACEHOLDER_TEXT = "# Secrets\nThis tracked file holds no credential.\n"


def write_cloned_host_tree(host_root: Path) -> Path:
    """A host as ``unpack_bundle.sh`` leaves it: the tracked placeholder and its manifest entry.

    Test-only synthetic content; the real ``.secrets/README.md`` is never read here.
    """

    secrets = host_root / ".secrets"
    secrets.mkdir(parents=True)
    placeholder = secrets / "README.md"
    placeholder.write_text(PLACEHOLDER_TEXT, encoding="utf-8", newline="\n")
    manifest = {
        "files": [
            {
                "path": ".secrets/README.md",
                "bytes": len(PLACEHOLDER_TEXT),
                "sha256": hashlib.sha256(PLACEHOLDER_TEXT.encode()).hexdigest(),
            }
        ]
    }
    (host_root / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    return placeholder


class Lab:
    """A temporary project root, the fake host and a session factory."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = (tmp_path / "proj").resolve()
        for relative in TEMPLATE_FILES:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        (self.root / ".secrets").mkdir()
        (self.root / ".secrets" / "vast-ssh-key").write_text(SSH_KEY_TEXT, encoding="utf-8")
        self.clock = Clock()
        self.clock_reference = self.clock.now()
        self.host = FakeHost(self.root)
        self.host_root = (tmp_path / "host").resolve()
        self.host.host_root = self.host_root
        self.placeholder = write_cloned_host_tree(self.host_root)
        self.host.start_servers(("vlm", "sglang"))
        self.logs: list[str] = []
        self.raw = json.loads((ROOT / "configs/vast/l40s-remote.json").read_text(encoding="utf-8"))
        self.raw["services"]["vlm"]["local_port"] = self.host.ports["vlm"]
        self.raw["services"]["sglang"]["local_port"] = self.host.ports["sglang"]
        # The watchdog thread must not tick on its own during a test; tests call tick().
        self.raw["ssh"]["watchdog_poll_seconds"] = 30.0
        self.raw["ssh"]["reconnect_backoff_seconds"] = 1.0

    def profile(self) -> vr.RemoteProfile:
        profile = vr.parse_remote_profile(self.raw)
        self.host.profile = profile
        return profile

    def session(
        self,
        *,
        deadline: int = 360,
        live: bool = False,
        run_id: str = "t1",
        port_free: Callable[[int], bool] = lambda port: True,
        fingerprint: str | None = None,
        endpoints: tuple[vr.Endpoint, ...] = (DIRECT, PROXY),
        discard_stale_keys: bool = False,
        rental_start_epoch: str | None = RENTAL_EPOCH,
    ) -> vs.VastSession:
        profile = self.profile()
        host_profile = load_host_profile(self.root / profile.host_profile)
        runtime = vs.Runtime(
            execute=self.host.execute,
            popen=self.host.popen,
            sleep=self.clock.sleep,
            monotonic=self.clock.now,
            wall=lambda: float(RENTAL_EPOCH) + self.clock.now() - self.clock_reference,
            port_free=port_free,
            connectable=lambda port: True,
            live=live,
        )
        connection = vs.Connection(
            endpoints=endpoints,
            identity=self.root / ".secrets" / "vast-ssh-key",
            fingerprint=fingerprint,
        )
        return vs.VastSession(
            self.root,
            profile,
            host_profile,
            connection,
            remote_profile_path="configs/vast/l40s-remote.json",
            deadline_minutes=deadline,
            run_id=run_id,
            runtime=runtime,
            log=self.logs.append,
            discard_stale_keys=discard_stale_keys,
            rental_start_epoch=rental_start_epoch,
        )

    def report(self, result: vs.SessionResult) -> dict[str, Any]:
        text = (self.root / result.report_path).read_text(encoding="utf-8")
        report: dict[str, Any] = json.loads(text)
        return report

    def all_text(self) -> str:
        parts = [json.dumps([argv for argv, _ in self.host.calls]), *self.logs]
        parts += [" ".join(argv) for argv, _ in self.host.tunnels]
        parts += self.host.raw_commands
        for path in self.root.rglob("*"):
            if path.is_file() and path.suffix in {".json", ".log", ".yaml"}:
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(parts)


@pytest.fixture
def lab(tmp_path: Path) -> Iterator[Lab]:
    item = Lab(tmp_path)
    try:
        yield item
    finally:
        item.host.stop_servers()


HAPPY_STEPS = (
    "vlm-qualify",
    "sglang-solo",
    "references-2",
    "references-4",
    "references-10",
    "sglang-stop",
    "vlm-hold",
    "sglang-combo",
    "e2e-generation",
)


def _outcomes(result: vs.SessionResult) -> dict[str, str]:
    return {record.step_id: record.outcome for record in result.steps}


def _key_files(lab: Lab) -> list[str]:
    return sorted(p.name for p in (lab.root / ".secrets").iterdir() if p.name != "vast-ssh-key")


# ---------------------------------------------------------------------------------------
# Happy path and the invariants it must keep
# ---------------------------------------------------------------------------------------


def test_a_full_double_run_passes_every_step_and_never_claims_a_live_label(lab: Lab) -> None:
    session = lab.session()
    result = session.run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    assert _outcomes(result) == dict.fromkeys(HAPPY_STEPS, "passed")
    # EVI-01: a run on a double carries the test-double label, whatever the host looked like.
    assert result.label == vr.LABEL_TEST_DOUBLE
    report = lab.report(result)
    assert report["label"] == vr.LABEL_TEST_DOUBLE and report["live"] is False
    assert report["result_label"] == "vast-l40s" and report["host_verified"] is True
    assert report["gpu_name"] == "NVIDIA L40S" and report["exit_code"] == 0
    assert report["host_key_fingerprint"] == lab.host.host_key.fingerprint
    assert report["host_key_pin"] == {
        "method": "cross-path",
        "key_type": "ssh-ed25519",
        "endpoints": ["direct", "proxy"],
    }
    assert report["tunnel_endpoint"] == "direct"
    assert report["deadline_minutes"] == 360 and report["abort_reason"] == ""
    assert any("DESTROY THE VAST INSTANCE" in line for line in lab.logs)


def test_evi_01_the_live_label_needs_a_live_runtime_and_a_verified_gpu(lab: Lab) -> None:
    live = lab.session(live=True)
    live.host_verified = True
    assert live.label() == "vast-l40s"
    live.host_verified = False
    assert live.label() == vs.LABEL_UNVERIFIED_HOST
    live.rt.live = False
    live.host_verified = True
    assert live.label() == vr.LABEL_TEST_DOUBLE


def _starts(lab: Lab, name: str) -> list[int]:
    return [i for i, event in enumerate(lab.host.events) if event == f"hold-start:{name}"]


def test_lif_05_the_solo_diffusion_run_is_released_before_the_vlm_and_the_combination_start(
    lab: Lab,
) -> None:
    result = lab.session().run()
    assert result.exit_code == 0
    events = lab.host.events
    solo, combo = _starts(lab, "sglang")
    vlm = _starts(lab, "vlm")[0]
    stop = events.index("stop-file:sglang")
    # The solo peak is measured alone and the GPU is verified free before anything else starts.
    assert solo < stop < events.index("gpu-free", stop) < vlm < combo
    # The generation pass runs from the local side only after the combination is held.
    assert combo < events.index("e2e-start")
    # Teardown stops the last started first and ends with the full check, before the scrub.
    teardown = events.index("scrub")
    assert events.index("stop-file:sglang", combo) < events.index("stop-file:vlm", combo) < teardown
    assert events.index("gpu-free", combo) < teardown


def test_u3_the_fit_table_records_each_measured_set_and_only_fitting_sets_are_usable(
    lab: Lab,
) -> None:
    result = lab.session().run()
    assert result.exit_code == 0
    report = lab.report(result)
    assert report["vram_cap_mib"] == 45_000_000_000 // (1024 * 1024)
    table = {tuple(row["set"]): row for row in report["fit_table"]}
    assert table[("sglang",)]["peak_mib"] == FOOTPRINT_MIB["sglang"]
    assert table[("vlm",)]["peak_mib"] == FOOTPRINT_MIB["vlm"]
    assert table[("sglang", "vlm")]["peak_mib"] == sum(FOOTPRINT_MIB.values())
    assert {row["outcome"] for row in table.values()} == {"fit"}
    assert sorted(report["usable_sets"]) == [["sglang"], ["sglang", "vlm"], ["vlm"]]
    assert report["solo_peak_mib"] == FOOTPRINT_MIB
    assert report["reaped_services"] == []
    # U4: the first listed format loaded, and the report says which one.
    assert report["weights_format"] == {"sglang": "gguf"}
    assert report["format_attempts"][0] == {
        "service": "sglang",
        "format": "gguf",
        "outcome": "ready",
    }


def test_u3_a_set_over_the_cap_stops_the_vlm_before_the_diffusion_service_starts(lab: Lab) -> None:
    lab.host.footprint["sglang"] = 35_000  # alone it fits (cap 42915 MiB); beside the VLM not
    result = lab.session().run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    report = lab.report(result)
    rows = [row for row in report["fit_table"] if row["set"] == ["sglang", "vlm"]]
    assert [row["outcome"] for row in rows] == ["not_fit"]
    assert "over the cap" in rows[0]["reason"]
    # The VLM is stopped (and the GPU verified free) before the second diffusion start.
    events = lab.host.events
    stop = events.index("stop-file:vlm")
    assert stop < _starts(lab, "sglang")[1] and "gpu-free" in events[stop:]
    # The orchestrator may use only the sets measured to fit.
    assert sorted(report["usable_sets"]) == [["sglang"], ["vlm"]]
    assert lab.host.gpu_samples and max(lab.host.gpu_samples) <= 45_000_000_000 // (1024 * 1024)


def test_u3_a_resident_service_is_refused_beside_a_diffusion_service_with_no_measured_peak(
    lab: Lab,
) -> None:
    drop = {"sglang-stop", "sglang-combo"}  # the VLM start follows the solo run directly
    lab.raw["e2e"]["steps"] = [s for s in lab.raw["e2e"]["steps"] if s["id"] not in drop]
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["sglang-solo"] == "passed" and outcomes["vlm-hold"] == "failed"
    reason = {r.step_id: r.reason for r in result.steps}["vlm-hold"]
    assert "is not started beside ['sglang']" in reason and "no solo peak" in reason
    assert _starts(lab, "vlm") == [], "the diffusion service is never stopped for a resident one"
    assert outcomes["e2e-generation"] == "passed"


def test_u4_a_gguf_that_does_not_load_falls_back_to_the_bf16_snapshot(lab: Lab) -> None:
    lab.host.gguf_fails.add("sglang")
    result = lab.session().run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    report = lab.report(result)
    assert report["weights_format"] == {"sglang": "bf16"}
    sglang = [row for row in report["format_attempts"] if row["service"] == "sglang"]
    assert sglang[:2] == [
        {"service": "sglang", "format": "gguf", "outcome": "failed"},
        {"service": "sglang", "format": "bf16", "outcome": "ready"},
    ]
    started = [item for item in lab.host.format_started if item[0] == "sglang"]
    # Solo: gguf then bf16. Combination: gguf beside the VLM, gguf alone, then bf16 alone.
    assert started == [
        ("sglang", "gguf"),
        ("sglang", "bf16"),
        ("sglang", "gguf"),
        ("sglang", "gguf"),
        ("sglang", "bf16"),
    ]
    rows = [row for row in report["fit_table"] if row["set"] == ["sglang", "vlm"]]
    assert rows and rows[0]["outcome"] == "start_failed" and "the start failed" in rows[0]["reason"]
    assert result.exit_code == 0 and _outcomes(result)["e2e-generation"] == "passed"


def test_u5_every_reference_count_that_passes_raises_the_qualified_cap(lab: Lab) -> None:
    result = lab.session().run()
    report = lab.report(result)
    assert [row["count"] for row in report["reference_results"]] == [2, 4, 10]
    assert all(row["ok"] for row in report["reference_results"])
    assert report["reference_cap"] == 10
    assert lab.host.ref_calls == [(2, "image"), (4, "image"), (10, "image")]


def test_u5_a_failed_count_caps_the_profile_and_skips_the_higher_counts(lab: Lab) -> None:
    lab.host.ref_fail.add((4, "*"))
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["references-2"] == "passed" and outcomes["references-4"] == "failed"
    assert outcomes["references-10"] == "not_run"
    reasons = {r.step_id: r.reason for r in result.steps}
    assert "4 references already failed" in reasons["references-10"]
    assert lab.report(result)["reference_cap"] == 2
    assert result.exit_code == 3 and outcomes["e2e-generation"] == "passed"
    assert all(count != 10 for count, _ in lab.host.ref_calls)


def test_u5_the_second_field_name_is_tried_and_then_reused_for_higher_counts(lab: Lab) -> None:
    lab.host.ref_fail.add((2, "image"))
    result = lab.session().run()
    assert result.exit_code == 0
    assert lab.host.ref_calls == [(2, "image"), (2, "image[]"), (4, "image[]"), (10, "image[]")]
    assert lab.report(result)["reference_cap"] == 10


def test_u5_an_endpoint_that_reports_fewer_input_images_than_sent_is_not_qualified(
    lab: Lab,
) -> None:
    lab.host.ref_input_images[4] = 3
    result = lab.session().run()
    report = lab.report(result)
    assert _outcomes(result)["references-4"] == "failed" and report["reference_cap"] == 2
    assert all(attempt["ok"] is False for attempt in report["reference_results"][1]["attempts"])


@pytest.mark.parametrize(
    "passed, cap",
    [
        ({2: True, 4: True, 10: True}, 10),
        ({2: True, 4: False, 10: True}, 2),
        ({2: False, 4: True, 10: True}, 0),
        ({2: True}, 2),
        ({}, 0),
    ],
)
def test_u5_the_cap_is_the_highest_count_whose_lower_counts_all_passed(
    lab: Lab, passed: dict[int, bool], cap: int
) -> None:
    session = lab.session()
    session.reference_results = [{"count": c, "ok": ok, "attempts": []} for c, ok in passed.items()]
    assert session._qualified_cap() == cap


def _resident_pair(lab: Lab, session: vs.VastSession) -> None:
    """A session mid-run with the VLM and SGLang held (the connect phase is not repeated)."""

    host = lab.host
    session._start_clock()
    session.pin_host_key()
    for name, pid in (("vlm", 901), ("sglang", 902)):
        host.pid_of[name] = pid
        host.alive[pid] = True
        session.holder_pids[name] = pid
        session.last_used[name] = lab.clock.now()
    session.owned_pids["vlm"] = frozenset({901})


def test_u6_a_resident_service_idle_past_the_profile_timeout_is_stopped_at_a_step_boundary(
    lab: Lab,
) -> None:
    lab.raw["residency"]["idle_timeout_seconds"] = 30  # a non-default profile value
    session = lab.session()
    _resident_pair(lab, session)
    lab.clock.sleep(29)
    session.reap_idle(keep=())
    assert session.reaped == []
    lab.clock.sleep(1)
    session.reap_idle(keep=("vlm",))
    assert session.reaped == [], "a service the next step uses is never reaped"
    session.reap_idle(keep=())
    assert session.reaped == ["vlm"]
    assert "sglang" in session.holder_pids, "a diffusion service is never reaped as idle"
    assert "stop-file:vlm" in lab.host.events and "vlm" not in session.holder_pids


def test_u3_a_resident_stop_whose_gpu_process_lingers_is_an_issue_that_blocks_the_next_step(
    lab: Lab,
) -> None:
    session = lab.session()
    _resident_pair(lab, session)
    lab.host.zombies.add("vlm")
    session.stop_service("vlm")
    assert any(i.startswith("gpu-not-released: vlm") for i in session.issues)
    assert session.issues_block()
    assert session.execute_step(session.profile.e2e.steps[-1])[0] == "not_run"


def test_u3_a_resident_stop_without_recorded_gpu_processes_is_an_issue(lab: Lab) -> None:
    session = lab.session()
    _resident_pair(lab, session)
    session.owned_pids.pop("vlm")
    session.stop_service("vlm")
    assert any("were not recorded" in issue for issue in session.issues)


def test_u3_the_last_service_to_stop_gets_the_full_gpu_free_check(lab: Lab) -> None:
    session = lab.session()
    _resident_pair(lab, session)
    session.stop_service("vlm")
    assert "gpu-free" not in lab.host.events, "another service is still resident"
    session.stop_service("sglang")
    assert lab.host.events.count("gpu-free") == 1 and not session.issues


def test_sec_01_and_sec_02_credential_check_precedes_keys_and_keys_never_hit_an_argv(
    lab: Lab,
) -> None:
    session = lab.session()
    result = session.run()
    assert result.exit_code == 0
    events = lab.host.events
    check = events.index("helper:foreign-credentials")
    assert check < events.index("store-token:qwen-service.api-key")
    assert check < events.index("store-token:sglang-diffusion-images.api-key")
    assert events.index("helper:preflight") < events.index("store-token:qwen-service.api-key")
    allow = next(args for sub, args in lab.host.helper_calls if sub == "foreign-credentials")
    assert allow[:2] == ["--project-root", "."]
    assert allow[2::2] == ["--allow", "--allow"]
    assert sorted(allow[3::2]) == ["qwen-service.api-key", "sglang-diffusion-images.api-key"]
    assert len(lab.host.pushed) == 2
    keys = list(lab.host.pushed.values())
    assert len(set(keys)) == 2 and all(len(key) >= 43 for key in keys)
    blob = lab.all_text()
    for key in keys:
        assert key not in blob, "a service key leaked into an argv, log, report or ledger"
    # No cloud or Hugging Face credential name is ever sent to the host.
    for _sub, args in lab.host.helper_calls:
        assert not any(
            re.search(r"ANTHROPIC|GEMINI|GOOGLE|HF_TOKEN|huggingface", a, re.I) for a in args
        )
    for command in lab.host.raw_commands:
        assert not re.search(r"ANTHROPIC|GEMINI|GOOGLE_API|OPENAI|VAST_API", command)


def test_sec_02_session_keys_are_deleted_locally_and_scrubbed_remotely(lab: Lab) -> None:
    session = lab.session()
    result = session.run()
    assert result.exit_code == 0
    assert _key_files(lab) == []
    assert (lab.root / ".secrets" / "vast-ssh-key").read_text(encoding="utf-8") == SSH_KEY_TEXT
    keys, paths = [args for sub, args in lab.host.helper_calls if sub == "scrub"]
    assert keys[:2] == ["--project-root", "."]
    assert keys[2::2] == ["--secret", "--secret"]
    assert sorted(keys[3::2]) == ["qwen-service.api-key", "sglang-diffusion-images.api-key"]
    assert paths == ["--project-root", ".", "--path", ".tmp", "--path", "runs"]


def test_net_04_the_tunnel_forwards_only_proxy_ports_and_is_stopped_at_the_end(lab: Lab) -> None:
    session = lab.session()
    result = session.run()
    assert result.exit_code == 0
    assert len(lab.host.tunnels) == 1
    argv, proc = lab.host.tunnels[0]
    profile = session.profile
    forwards = sorted(argv[i + 1] for i, token in enumerate(argv) if token == "-L")
    assert forwards == sorted(
        f"127.0.0.1:{s.local_port}:127.0.0.1:{s.remote_proxy_port}"
        for s in profile.services.values()
    )
    assert "ExitOnForwardFailure=yes" in argv and "StrictHostKeyChecking=yes" in argv
    assert proc.terminated, "teardown must stop the tunnel child"
    assert [r for r in lab.host.popen_envs if "ANTHROPIC_API_KEY" in r] == []


def test_lif_03_the_hold_scripts_always_get_a_deadline_and_the_probe_only_for_images(
    lab: Lab,
) -> None:
    lab.session(deadline=300).run()
    assert [name for name, _ in lab.host.holds] == ["sglang", "vlm", "sglang"]
    for name, words in lab.host.holds:
        assert {"--hold", "--key-provided", "--hold-seconds", "--deadline-minutes"} <= set(words)
        assert int(words[words.index("--hold-seconds") + 1]) > 0
        assert 0 < int(words[words.index("--deadline-minutes") + 1]) <= 300
        assert ("--probe" in words) == (name == "sglang")
        # U4: only the diffusion service takes a weights format, the first profile format first.
        assert ("--weights-format" in words) == (name == "sglang")
    assert lab.host.format_started == [("sglang", "gguf"), ("vlm", ""), ("sglang", "gguf")]


def test_evi_03_the_ledger_binds_inputs_evidence_and_outputs_by_sha256(lab: Lab) -> None:
    result = lab.session().run()
    assert result.exit_code == 0
    ledger = json.loads((lab.root / "runs/vast-remote/t1/ledger.json").read_text(encoding="utf-8"))
    entries = {(e["kind"], e["name"]): e for e in ledger["entries"]}
    assert ("input", "known_hosts") in entries
    assert ("input", "configs/evaluation/r3-e2e-generation-plan.example.json") in entries
    assert ("input", "scripts/r3_e2e/run_generation_e2e.py") in entries
    assert ("input", "configs/evaluation/vast-l40s-remote.local.yaml") in entries
    assert ("output", "runs/t1-e2e/result.json") in entries
    assert (
        entries[("output", "runs/t1-e2e/result.json")]["sha256"]
        == hashlib.sha256(b'{"dummy":true}').hexdigest()
    )
    assert ("evidence", "vlm-ready-record") in entries and (
        "evidence",
        "sglang-models_sha256",
    ) in entries
    report = lab.report(result)
    ledger_file = lab.root / "runs/vast-remote/t1/ledger.json"
    assert report["ledger_sha256"] == hashlib.sha256(ledger_file.read_bytes()).hexdigest()


def test_the_local_e2e_runs_the_rendered_profile_with_the_plan_and_no_user_site(lab: Lab) -> None:
    result = lab.session().run()
    assert result.exit_code == 0
    argv = lab.host.e2e_argvs[0]
    assert argv[0] == sys.executable and "-B" in argv and "--confirm-live" in argv
    assert argv[argv.index("--config") + 1] == "configs/evaluation/vast-l40s-remote.local.yaml"
    assert argv[argv.index("--plan") + 1].endswith("r3-e2e-generation-plan.example.json")
    env = lab.host.popen_envs[-1]
    assert env["PYTHONNOUSERSITE"] == "1" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    rendered = (lab.root / "configs/evaluation/vast-l40s-remote.local.yaml").read_text(
        encoding="utf-8"
    )
    for service in lab.session().profile.services.values():
        assert f"http://127.0.0.1:{service.local_port}/v1" in rendered


# ---------------------------------------------------------------------------------------
# Refusals before anything is pushed
# ---------------------------------------------------------------------------------------


def _assert_nothing_pushed(lab: Lab) -> None:
    assert lab.host.pushed == {} and lab.host.holds == [] and lab.host.e2e_argvs == []
    assert _key_files(lab) == []
    assert not [e for e in lab.host.events if e.startswith("store-token")]


def test_net_02_two_paths_with_different_host_keys_stop_the_session_before_any_ssh_command(
    lab: Lab,
) -> None:
    lab.host.keys_by_host[PROXY_HOST] = [_host_key(b"\x07" * 32)]
    result = lab.session().run()
    assert result.exit_code == 3
    assert set(_outcomes(result).values()) == {"not_run"}
    assert "host key refused" in lab.report(result)["connect_error"]
    assert lab.host.calls == [] and lab.host.tunnels == []
    assert not (lab.root / ".tmp/vast-remote/t1/known_hosts").exists()
    _assert_nothing_pushed(lab)


@pytest.mark.parametrize("down", [HOST, PROXY_HOST])
def test_u2_one_reachable_path_cannot_pin_a_host_key_without_a_fingerprint(
    lab: Lab, down: str
) -> None:
    lab.host.scan_down.add(down)
    result = lab.session().run()
    assert result.exit_code == 3 and set(_outcomes(result).values()) == {"not_run"}
    assert "both the direct and the proxy endpoint" in lab.report(result)["connect_error"]
    assert lab.host.calls == [] and lab.host.tunnels == []
    _assert_nothing_pushed(lab)


def test_u2_a_cross_path_pin_writes_a_strict_session_known_hosts_for_both_endpoints(
    lab: Lab,
) -> None:
    session = lab.session()
    session.pin_host_key()
    lines = (lab.root / ".tmp/vast-remote/t1/known_hosts").read_text(encoding="utf-8").splitlines()
    key = lab.host.host_key
    assert lines == [
        f"[{HOST}]:{SSH_PORT} {key.key_type} {key.blob_b64}",
        f"[{PROXY_HOST}]:{PROXY_PORT} {key.key_type} {key.blob_b64}",
    ]
    assert session.pin is not None and session.pin.method == "cross-path"
    # Both paths were scanned on their own port, never anything else.
    assert sorted(lab.host.keyscan_ports) == sorted([(HOST, SSH_PORT), (PROXY_HOST, PROXY_PORT)])
    argv = session._ssh_argv(DIRECT, "true")
    assert "StrictHostKeyChecking=yes" in argv
    assert not [a for a in argv if "accept-new" in a or "/dev/null" in a]


def test_u2_a_user_fingerprint_pins_with_one_reachable_path_and_drops_a_foreign_one(
    lab: Lab,
) -> None:
    lab.host.scan_down.add(PROXY_HOST)
    result = lab.session(fingerprint=lab.host.host_key.fingerprint).run()
    assert result.exit_code == 0
    report = lab.report(result)
    assert report["host_key_pin"]["method"] == "user-fingerprint"
    assert report["host_key_pin"]["endpoints"] == ["direct"]
    assert set(lab.host.ssh_hosts) == {HOST}, "an unpinned endpoint is never connected to"
    known = (lab.root / ".tmp/vast-remote/t1/known_hosts").read_text(encoding="utf-8")
    assert PROXY_HOST not in known


def test_u2_a_user_fingerprint_that_no_path_presents_is_refused(lab: Lab) -> None:
    other = _host_key(b"\x0b" * 32)
    result = lab.session(fingerprint=other.fingerprint).run()
    assert result.exit_code == 3 and "host key refused" in lab.report(result)["connect_error"]
    assert lab.host.calls == [] and lab.host.tunnels == []


def test_u1_a_single_endpoint_session_needs_the_fingerprint(lab: Lab) -> None:
    with pytest.raises(vr.VastRemoteError, match="both the direct and the proxy endpoint"):
        lab.session(endpoints=(DIRECT,))
    result = lab.session(endpoints=(PROXY,), fingerprint=lab.host.host_key.fingerprint).run()
    assert result.exit_code == 0 and set(lab.host.ssh_hosts) == {PROXY_HOST}
    assert lab.report(result)["tunnel_endpoint"] == "proxy"


def test_net_04_a_busy_local_port_is_refused_before_keys_or_ssh(lab: Lab) -> None:
    busy = lab.host.ports["sglang"]
    result = lab.session(port_free=lambda port: port != busy).run()
    assert result.exit_code == 3 and set(_outcomes(result).values()) == {"not_run"}
    assert f"local port {busy} is already in use" in lab.report(result)["connect_error"]
    assert lab.host.calls == []
    _assert_nothing_pushed(lab)


def test_a_pre_existing_local_key_file_is_never_overwritten_or_deleted(lab: Lab) -> None:
    target = lab.root / ".secrets" / "qwen-service.api-key"
    target.write_text("an-operator-owned-value\n", encoding="utf-8")
    result = lab.session().run()
    assert result.exit_code == 3
    assert "already exists locally" in lab.report(result)["connect_error"]
    assert target.read_text(encoding="utf-8") == "an-operator-owned-value\n"
    assert lab.host.pushed == {} and lab.host.calls == []


def test_evi_01_a_host_without_the_expected_gpu_is_refused_and_not_labelled_live(lab: Lab) -> None:
    lab.host.gpu_name = "NVIDIA A100-SXM4-80GB"
    result = lab.session(live=True).run()
    assert result.exit_code == 3
    assert "not a L40S" in lab.report(result)["connect_error"]
    assert result.label == vs.LABEL_UNVERIFIED_HOST
    _assert_nothing_pushed(lab)


def test_sec_01_a_foreign_credential_on_the_host_stops_the_session_before_keys_are_pushed(
    lab: Lab,
) -> None:
    lab.host.exit_codes["foreign-credentials"] = 3
    result = lab.session().run()
    assert result.exit_code == 3
    assert "credential check" in lab.report(result)["connect_error"]
    assert lab.host.pushed == {} and lab.host.tunnels == []
    # Teardown still scrubs the host and deletes the local keys.
    assert "scrub" in lab.host.events or lab.session().remote_dirty is False
    assert _key_files(lab) == []


@pytest.mark.parametrize("failing", ["preflight", "session-start", "store-token"])
def test_a_failed_connect_step_leaves_no_tunnel_no_keys_and_no_started_service(
    lab: Lab, failing: str
) -> None:
    lab.host.exit_codes[failing] = 1
    result = lab.session().run()
    assert result.exit_code in {3, 4} and lab.host.tunnels == [] and lab.host.holds == []
    assert _key_files(lab) == []
    assert set(_outcomes(result).values()) == {"not_run"}


def test_lif_03_a_deadline_beyond_the_profile_maximum_or_missing_is_refused() -> None:
    profile = vr.parse_remote_profile(
        json.loads((ROOT / "configs/vast/l40s-remote.json").read_text(encoding="utf-8"))
    )
    for bad in (None, 0, profile.session.max_deadline_minutes + 1):
        with pytest.raises(vr.VastRemoteError):
            vr.validate_deadline_minutes(bad, profile)


# ---------------------------------------------------------------------------------------
# Identity (EVI-02, ART-03, NET-05) and dependent steps (ART-05)
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "setup, message",
    [
        (
            lambda h: h.ready_override.update(sglang={"runtime_version": "sglang-0.0.1"}),
            "runtime_version",
        ),
        (lambda h: h.ready_override.update(sglang={"model": "Other"}), "model"),
        (lambda h: h.ready_override.update(sglang={"key_sha256": "0" * 64}), "key_sha256"),
        (lambda h: h.served_model.update(sglang="some-other-model"), "does not list"),
        (lambda h: h.open_endpoints.add("sglang"), "did not enforce its key"),
    ],
)
def test_evi_02_an_identity_mismatch_fails_the_hold_and_no_prompt_is_ever_sent(
    lab: Lab, setup: Callable[[FakeHost], None], message: str
) -> None:
    setup(lab.host)
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["sglang-solo"] == "failed" and outcomes["e2e-generation"] == "not_run"
    reasons = {r.step_id: r.reason for r in result.steps}
    assert message in reasons["sglang-solo"]
    assert "required service(s) not ready: sglang" in reasons["e2e-generation"]
    assert outcomes["references-2"] == "not_run"
    assert lab.host.e2e_argvs == [], "no generation request may follow a failed identity check"
    assert result.exit_code == 3
    assert _key_files(lab) == []


def test_art_05_a_service_that_never_gets_ready_fails_and_later_steps_do_not_run(lab: Lab) -> None:
    lab.host.hold_dies.add("sglang")
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["vlm-hold"] == "passed"
    assert outcomes["sglang-solo"] == "failed" and outcomes["e2e-generation"] == "not_run"
    assert "ended before it was ready" in {r.step_id: r.reason for r in result.steps}["sglang-solo"]
    assert lab.host.e2e_argvs == []
    # Every profile format was tried once and none is recorded as the loaded one.
    assert lab.host.format_started[:2] == [("sglang", "gguf"), ("sglang", "bf16")]
    assert "sglang" not in lab.report(result)["weights_format"]


def test_a_slow_service_is_waited_for_within_its_start_timeout_and_then_fails(lab: Lab) -> None:
    lab.host.ready_after = 3
    assert lab.session().run().exit_code == 0
    fresh = Lab(lab.root.parent.parent / "second")
    try:
        fresh.raw["services"]["sglang"]["start_timeout_seconds"] = 60
        fresh.host.ready_after = 10_000
        result = fresh.session().run()
        assert _outcomes(result)["sglang-solo"] == "failed"
        assert "not ready within" in {r.step_id: r.reason for r in result.steps}["sglang-solo"]
    finally:
        fresh.host.stop_servers()


def test_a_failed_vlm_qualification_is_reported_and_does_not_hide_the_exit_code(lab: Lab) -> None:
    lab.host.exit_codes["run-plan"] = 3
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["vlm-qualify"] == "failed"
    assert result.exit_code == 3, "any non-passed step must make the run fail"


def test_lif_02_a_gpu_that_is_not_released_blocks_the_next_phase_and_fails_the_run(
    lab: Lab,
) -> None:
    lab.host.gpu_free_codes = [3]
    result = lab.session().run()
    outcomes = _outcomes(result)
    assert outcomes["sglang-solo"] == "passed" and outcomes["sglang-stop"] == "failed"
    assert outcomes["vlm-hold"] == "not_run" and outcomes["e2e-generation"] == "not_run"
    assert "did not release the GPU" in {r.step_id: r.reason for r in result.steps}["vlm-hold"]
    assert result.exit_code == 4 and any(i.startswith("gpu-not-released") for i in result.issues)
    assert "hold-start:vlm" not in lab.host.events and len(_starts(lab, "sglang")) == 1


def test_a_hold_that_ignores_its_stop_file_is_stopped_with_the_stop_command(lab: Lab) -> None:
    session = lab.session()
    original = lab.host.execute

    def stubborn(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        command = argv[-1]
        if argv[0] == "ssh" and "touch" in command and "vlm.stop" in command:
            return 0, b"", b""  # the stop file is written, but the holder keeps running
        return original(argv, stdin, timeout)

    session.rt.execute = stubborn
    result = session.run()
    assert "stop-command:vlm" in lab.host.events
    assert result.exit_code == 0


# ---------------------------------------------------------------------------------------
# Deadline, watchdog and tunnel loss
# ---------------------------------------------------------------------------------------


def test_lif_03_a_step_that_does_not_fit_before_the_deadline_is_not_run(lab: Lab) -> None:
    result = lab.session(deadline=100).run()
    outcomes = _outcomes(result)
    assert all(outcomes[s] == "passed" for s in HAPPY_STEPS if s != "e2e-generation")
    assert outcomes["e2e-generation"] == "not_run"
    reason = {r.step_id: r.reason for r in result.steps}["e2e-generation"]
    assert "does not fit before the deadline" in reason
    assert lab.host.e2e_argvs == [] and result.exit_code == 3


def test_lif_01_the_deadline_watchdog_aborts_later_steps_and_teardown_still_runs(lab: Lab) -> None:
    session = lab.session(deadline=300)

    def expire() -> None:
        lab.clock.advance_minutes(281)
        assert session.watchdog is not None
        session.watchdog.tick()

    lab.host.on_command["run-plan"] = expire
    result = session.run()
    outcomes = _outcomes(result)
    assert outcomes["vlm-qualify"] == "passed"
    later = [s for s in HAPPY_STEPS if s != "vlm-qualify"]
    assert all(outcomes[s] == "not_run" for s in later)
    report = lab.report(result)
    assert report["abort_reason"] == "the session deadline was reached"
    assert "scrub" in lab.host.events and _key_files(lab) == []
    assert lab.host.tunnels[0][1].terminated
    assert any("DESTROY THE VAST INSTANCE" in line for line in lab.logs)


def test_lif_01_an_aborted_local_e2e_is_terminated_and_reported(lab: Lab) -> None:
    session = lab.session(deadline=360)
    original = lab.host.popen

    def popen(argv: Sequence[str], log_path: Path, env: Any) -> FakeProc:
        proc = original(argv, log_path, env)
        if Path(argv[0]).name != "ssh":
            proc._finish_after = None  # never finishes by itself
            assert session.watchdog is not None
            session.watchdog.trip("test abort")
        return proc

    session.rt.popen = popen
    result = session.run()
    assert _outcomes(result)["e2e-generation"] == "failed"
    assert "aborted: test abort" in {r.step_id: r.reason for r in result.steps}["e2e-generation"]
    assert result.exit_code == 3


def test_the_local_e2e_time_limit_ends_a_run_that_never_finishes(lab: Lab) -> None:
    lab.raw["e2e"]["run_timeout_minutes"] = 1
    session = lab.session()
    original = lab.host.popen

    def popen(argv: Sequence[str], log_path: Path, env: Any) -> FakeProc:
        proc = original(argv, log_path, env)
        if Path(argv[0]).name != "ssh":
            proc._finish_after = None
        return proc

    session.rt.popen = popen
    result = session.run()
    assert (
        "exceeded its time limit" in {r.step_id: r.reason for r in result.steps}["e2e-generation"]
    )


def test_a_local_e2e_failure_exit_code_fails_the_step(lab: Lab) -> None:
    lab.host.e2e_code = 7
    result = lab.session().run()
    assert _outcomes(result)["e2e-generation"] == "failed"
    assert "exited with code 7" in {r.step_id: r.reason for r in result.steps}["e2e-generation"]


def test_net_02_a_tunnel_loss_reconnects_after_reverifying_the_host_key(lab: Lab) -> None:
    session = lab.session()
    seen: dict[str, Any] = {}

    def lose_tunnel() -> None:
        if seen:  # gpu-free also runs again after the combination
            return
        assert session.watchdog is not None
        proc = lab.host.tunnels[0][1]
        proc.exit_code = 255
        scans_before = lab.host.events.count("keyscan")
        session.watchdog.tick()
        seen["rescans"] = lab.host.events.count("keyscan") - scans_before
        seen["tunnels"] = len(lab.host.tunnels)
        seen["abort"] = session.watchdog.abort.is_set()

    lab.host.on_command["gpu-free"] = lose_tunnel
    result = session.run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    # Both endpoints are rescanned before the new ssh starts, on the endpoint that worked before.
    assert seen == {"rescans": 2, "tunnels": 2, "abort": False}
    assert lab.report(result)["reconnects"] == 1


def test_u1_a_dead_direct_endpoint_fails_over_to_the_proxy_for_the_tunnel(lab: Lab) -> None:
    lab.host.tunnel_down.add(HOST)
    result = lab.session().run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    assert lab.report(result)["tunnel_endpoint"] == "proxy"
    assert len(lab.host.tunnels) == 2
    assert f"root@{HOST}" in " ".join(lab.host.tunnels[0][0])
    assert f"root@{PROXY_HOST}" in " ".join(lab.host.tunnels[1][0])


def test_u1_a_tunnel_that_dies_on_the_direct_endpoint_comes_back_on_the_proxy(lab: Lab) -> None:
    session = lab.session()
    seen: dict[str, Any] = {}

    def lose_direct() -> None:
        if seen:
            return
        assert session.watchdog is not None
        lab.host.tunnels[0][1].exit_code = 255
        lab.host.tunnel_down.add(HOST)
        session.watchdog.tick()
        seen["abort"] = session.watchdog.abort.is_set()

    lab.host.on_command["gpu-free"] = lose_direct
    result = session.run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    assert seen == {"abort": False}
    assert lab.report(result)["tunnel_endpoint"] == "proxy"


def test_net_02_a_changed_host_key_after_a_tunnel_loss_aborts_without_retrying(lab: Lab) -> None:
    session = lab.session()

    def lose_and_swap() -> None:
        assert session.watchdog is not None
        lab.host.tunnels[0][1].exit_code = 255
        swapped = [_host_key(b"\x09" * 32)]
        lab.host.keys_by_host[HOST] = swapped
        lab.host.keys_by_host[PROXY_HOST] = swapped
        session.watchdog.tick()

    lab.host.on_command["gpu-free"] = lose_and_swap
    result = session.run()
    report = lab.report(result)
    assert "tunnel lost" in report["abort_reason"]
    assert len(lab.host.tunnels) == 1, "a host-key mismatch must never start another ssh"
    outcomes = _outcomes(result)
    assert all(outcomes[s] == "not_run" for s in ("vlm-hold", "sglang-combo", "e2e-generation"))
    assert _key_files(lab) == []


def test_net_02_one_changed_path_after_a_tunnel_loss_is_a_mismatch_even_if_the_other_agrees(
    lab: Lab,
) -> None:
    session = lab.session()

    def lose_and_swap_one() -> None:
        assert session.watchdog is not None
        lab.host.tunnels[0][1].exit_code = 255
        lab.host.keys_by_host[PROXY_HOST] = [_host_key(b"\x0a" * 32)]
        session.watchdog.tick()

    lab.host.on_command["gpu-free"] = lose_and_swap_one
    result = session.run()
    assert "tunnel lost" in lab.report(result)["abort_reason"]
    assert len(lab.host.tunnels) == 1


# ---------------------------------------------------------------------------------------
# Supervisor and watchdog units
# ---------------------------------------------------------------------------------------


def _supervisor(
    procs: list[FakeProc],
    *,
    verify: Callable[[], None] = lambda: None,
    free: Callable[[int], bool] = lambda port: True,
    connectable: Callable[[int], bool] = lambda port: True,
    attempts: int = 3,
    ready_seconds: float = 5.0,
    argvs: Sequence[Sequence[str]] = (("ssh", "-N"),),
) -> tuple[vs.TunnelSupervisor, Clock, list[float]]:
    clock = Clock()
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.sleep(seconds)

    def popen(argv: Sequence[str]) -> FakeProc:
        proc = procs.pop(0)
        proc.argv = list(argv)  # type: ignore[attr-defined]
        return proc

    supervisor = vs.TunnelSupervisor(
        argvs,
        [18080, 18081],
        ready_seconds=ready_seconds,
        max_attempts=attempts,
        backoff_seconds=2.0,
        verify_host=verify,
        popen=popen,
        sleep=sleep,
        monotonic=clock.now,
        port_free=free,
        connectable=connectable,
    )
    return supervisor, clock, sleeps


def test_net_04_the_supervisor_refuses_busy_ports_without_starting_ssh() -> None:
    procs = [FakeProc()]
    supervisor, _, _ = _supervisor(procs, free=lambda port: port != 18081)
    with pytest.raises(vr.VastRemoteError, match=r"already in use: \[18081\]"):
        supervisor.start()
    assert len(procs) == 1 and not supervisor.alive()


def test_the_supervisor_reports_an_ssh_that_exits_before_the_tunnel_listens() -> None:
    supervisor, _, _ = _supervisor([FakeProc(exit_code=255)])
    with pytest.raises(vr.VastRemoteError, match="exited with code 255"):
        supervisor.start()
    assert not supervisor.alive()


def test_the_supervisor_kills_an_ssh_whose_ports_never_listen() -> None:
    proc = FakeProc()
    supervisor, _, _ = _supervisor([proc], connectable=lambda port: False)
    with pytest.raises(vr.VastRemoteError, match="did not listen in time"):
        supervisor.start()
    assert proc.terminated and not supervisor.alive()


def test_the_supervisor_kills_a_child_that_ignores_terminate() -> None:
    proc = FakeProc(ignore_terminate=True)
    supervisor, _, sleeps = _supervisor([proc])
    supervisor.start()
    assert supervisor.alive()
    supervisor.stop()
    assert proc.terminated and proc.killed and len(sleeps) >= 1
    supervisor.stop()  # idempotent


def test_reconnect_is_bounded_backs_off_and_reverifies_the_host_every_attempt() -> None:
    verified: list[int] = []
    procs = [FakeProc(), FakeProc(exit_code=255), FakeProc(exit_code=255), FakeProc()]
    supervisor, _, sleeps = _supervisor(procs, verify=lambda: verified.append(1))
    supervisor.start()
    supervisor.reconnect()
    assert supervisor.reconnects == 1 and supervisor.alive()
    assert verified == [1, 1, 1]
    assert [s for s in sleeps if s in (2.0, 4.0, 6.0)][:3] == [2.0, 4.0, 6.0]


def test_reconnect_gives_up_after_the_configured_number_of_attempts() -> None:
    procs = [FakeProc()] + [FakeProc(exit_code=255) for _ in range(3)] + [FakeProc()]
    supervisor, _, _ = _supervisor(procs, attempts=3)
    supervisor.start()
    with pytest.raises(vr.VastRemoteError, match="could not be re-established"):
        supervisor.reconnect()
    assert len(procs) == 1, "exactly max_attempts ssh children are started"
    assert supervisor.reconnects == 0 and not supervisor.alive()


def test_reconnect_never_retries_a_host_key_mismatch() -> None:
    def refuse() -> None:
        raise vr.HostKeyMismatchError("changed")

    procs = [FakeProc(), FakeProc()]
    supervisor, _, _ = _supervisor(procs, verify=refuse)
    supervisor.start()
    with pytest.raises(vr.HostKeyMismatchError):
        supervisor.reconnect()
    assert len(procs) == 1 and not supervisor.alive()


TWO_ROUTES = (("ssh", "direct"), ("ssh", "proxy"))


def test_u1_start_moves_on_to_the_next_endpoint_when_the_first_cannot_open_the_tunnel() -> None:
    first, second = FakeProc(exit_code=255), FakeProc()
    supervisor, _, _ = _supervisor([first, second], argvs=TWO_ROUTES)
    supervisor.start()
    assert supervisor.alive() and supervisor.endpoint_index == 1
    assert second.argv == ["ssh", "proxy"]  # type: ignore[attr-defined]


def test_u1_start_fails_when_no_endpoint_can_open_the_tunnel() -> None:
    procs = [FakeProc(exit_code=255), FakeProc(exit_code=255)]
    supervisor, _, _ = _supervisor(procs, argvs=TWO_ROUTES)
    with pytest.raises(vr.VastRemoteError, match="no endpoint could open the tunnel"):
        supervisor.start()
    assert not supervisor.alive() and procs == []


def test_u1_reconnect_retries_the_working_endpoint_first_and_then_rotates() -> None:
    procs = [FakeProc(), FakeProc(exit_code=255), FakeProc()]
    supervisor, _, _ = _supervisor(procs, argvs=TWO_ROUTES)
    supervisor.start()
    assert supervisor.endpoint_index == 0
    supervisor.reconnect()
    assert supervisor.reconnects == 1 and supervisor.endpoint_index == 1
    assert procs == []


def test_u1_a_supervisor_needs_at_least_one_endpoint() -> None:
    with pytest.raises(vr.VastRemoteError, match="at least one endpoint"):
        _supervisor([], argvs=())


class _StubSupervisor:
    def __init__(self, *, alive: bool = True, error: Exception | None = None) -> None:
        self._alive = alive
        self._error = error
        self.reconnects_called = 0

    def alive(self) -> bool:
        return self._alive

    def reconnect(self) -> None:
        self.reconnects_called += 1
        if self._error:
            raise self._error
        self._alive = True


def _watchdog(
    stub: _StubSupervisor, *, deadline_at: float = 100.0, now: float = 0.0, poll: float = 30.0
) -> tuple[vs.Watchdog, list[str]]:
    reconnected: list[str] = []
    dog = vs.Watchdog(
        stub,  # type: ignore[arg-type]
        deadline_at=deadline_at,
        poll_seconds=poll,
        on_reconnected=lambda: reconnected.append("x"),
        monotonic=lambda: now,
    )
    return dog, reconnected


def test_watchdog_trips_at_the_deadline_and_keeps_the_first_reason() -> None:
    dog, _ = _watchdog(_StubSupervisor(), deadline_at=10.0, now=10.0)
    dog.tick()
    assert dog.abort.is_set() and dog.reason == "the session deadline was reached"
    dog.trip("later reason")
    assert dog.reason == "the session deadline was reached"


def test_watchdog_does_nothing_while_the_tunnel_is_up_and_time_remains() -> None:
    stub = _StubSupervisor()
    dog, reconnected = _watchdog(stub)
    dog.tick()
    assert not dog.abort.is_set() and stub.reconnects_called == 0 and reconnected == []


def test_watchdog_reconnects_a_lost_tunnel_and_reverifies_services() -> None:
    stub = _StubSupervisor(alive=False)
    dog, reconnected = _watchdog(stub)
    dog.tick()
    assert stub.reconnects_called == 1 and reconnected == ["x"] and not dog.abort.is_set()


def test_watchdog_trips_when_the_reconnect_fails_or_is_a_host_key_mismatch() -> None:
    for error in (vr.VastRemoteError("no route"), vr.HostKeyMismatchError("changed")):
        dog, reconnected = _watchdog(_StubSupervisor(alive=False, error=error))
        dog.tick()
        assert dog.abort.is_set() and dog.reason.startswith("tunnel lost:") and reconnected == []


def test_watchdog_thread_stops_on_abort_and_on_halt() -> None:
    dog, _ = _watchdog(_StubSupervisor(), deadline_at=1.0, now=5.0, poll=0.01)
    dog.start()
    dog.abort.wait(timeout=10)
    dog.join(timeout=10)
    assert dog.abort.is_set() and not dog.is_alive()
    idle, _ = _watchdog(_StubSupervisor(), poll=0.01)
    idle.start()
    idle.halt()
    assert not idle.is_alive() and not idle.abort.is_set()


# ---------------------------------------------------------------------------------------
# Evidence pull, teardown
# ---------------------------------------------------------------------------------------


def test_evi_03_pull_evidence_verifies_every_file_by_sha256_and_writes_exclusively(
    lab: Lab,
) -> None:
    lab.host.remote_files = {"runs/a/one.png": b"png-bytes", "runs/two.json": b'{"k":1}'}
    session = lab.session()
    session.pin_host_key()
    assert session.pull_evidence() == 2
    base = lab.root / "runs/vast-remote/t1/remote"
    assert (base / "a/one.png").read_bytes() == b"png-bytes"
    assert (base / "two.json").read_bytes() == b'{"k":1}'
    names = {(e["kind"], e["name"]) for e in session.ledger.entries}
    assert ("evidence", "runs/vast-remote/t1/remote/a/one.png") in names
    # PLA-04: the listing command contains no backslash (asserted by the fake host for all).
    assert any("stat" in command and "%s %n" in command for command in lab.host.raw_commands)
    with pytest.raises(FileExistsError):
        session.pull_evidence()


@pytest.mark.parametrize(
    "rows, message",
    [
        (["10 runs/../etc/passwd"], "not a plain runs/ path|unsafe"),
        (["10 /etc/passwd"], "not a plain runs/ path"),
        (["10 runs/with space.png"], "not a plain runs/ path"),
        (["abc runs/x"], "not a plain runs/ path"),
        (["999999999999 runs/x"], "unsafe or too large"),
        (["10 other/x"], "not a plain runs/ path"),
    ],
)
def test_pull_evidence_refuses_hostile_listings(lab: Lab, rows: list[str], message: str) -> None:
    lab.host.find_rows = rows
    lab.host.remote_files = {"runs/x": b"0123456789"}
    session = lab.session()
    session.pin_host_key()
    with pytest.raises(vr.VastRemoteError, match=message):
        session.pull_evidence()
    assert not (lab.root / "runs/vast-remote/t1/remote").exists()


def test_pull_evidence_enforces_its_count_and_size_limits_from_the_profile(lab: Lab) -> None:
    lab.raw["session"]["max_pull_files"] = 1
    lab.host.remote_files = {"runs/a": b"1", "runs/b": b"2"}
    session = lab.session()
    session.pin_host_key()
    with pytest.raises(vr.VastRemoteError, match=r"more files than session\.max_pull_files"):
        session.pull_evidence()
    lab.raw["session"]["max_pull_files"] = 5
    lab.raw["session"]["max_pull_file_bytes"] = 1
    lab.host.remote_files = {"runs/big": b"12"}
    again = lab.session(run_id="t2")
    again.pin_host_key()
    with pytest.raises(vr.VastRemoteError, match="unsafe or too large"):
        again.pull_evidence()


def test_a_corrupted_transfer_fails_the_hash_check_and_remote_runs_are_kept(lab: Lab) -> None:
    lab.host.remote_files = {"runs/out/a.png": b"good-bytes"}
    lab.host.cat_override = {"runs/out/a.png": b"corrupt!!!"}
    result = lab.session().run()
    assert result.exit_code == 4
    assert any("evidence-pull" in issue and "hash check" in issue for issue in result.issues)
    assert "evidence-not-pulled: remote runs/ was kept" in result.issues
    scrub = next(args for sub, args in lab.host.helper_calls if sub == "scrub" and "--path" in args)
    assert "runs" not in scrub and ".tmp" in scrub
    assert not (lab.root / "runs/vast-remote/t1/remote/out/a.png").exists()


def test_a_remote_hash_failure_is_reported_not_trusted(lab: Lab) -> None:
    lab.host.remote_files = {"runs/a": b"x"}
    lab.host.hash_override = {"runs/a": "not-a-digest"}
    result = lab.session().run()
    assert any("hashing remote evidence file" in issue for issue in result.issues)
    assert result.exit_code == 4


def test_teardown_is_idempotent_and_survives_a_failing_remote(lab: Lab) -> None:
    session = lab.session()
    result = session.run()
    assert result.exit_code == 0
    session.teardown()
    session.teardown()
    lab.host.exit_codes["*"] = 255
    session.remote_dirty = True
    session.teardown()  # every action fails and is recorded; nothing raises
    assert any(
        issue.startswith("remote-scrub") or issue.startswith("evidence-pull")
        for issue in session.issues
    )


def test_sec_05_error_output_is_redacted_of_the_session_keys(lab: Lab) -> None:
    session = lab.session()
    session.keys["vlm"] = "SECRET-VALUE-1234567890"
    lab.host.stderr_for["bash"] = "failed with SECRET-VALUE-1234567890 inside"
    lab.host.exit_codes["unpack"] = 1
    session.pin_host_key()
    code, _out, err = session.remote(["bash", "scripts/vast/unpack_bundle.sh"])
    assert code == 1 and "SECRET-VALUE-1234567890" not in err
    assert "[redacted-service-key]" in err
    session.log("note SECRET-VALUE-1234567890")
    assert "SECRET-VALUE-1234567890" not in lab.logs[-1]


# ---------------------------------------------------------------------------------------
# stage (PLA-02, ART-04)
# ---------------------------------------------------------------------------------------


def _bundle(
    lab: Lab, payload: bytes = b"bundle-bytes", name: str = "image-correction-r3.bundle"
) -> str:
    directory = lab.root / ".tmp" / "vast-transfer"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (directory / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="utf-8")
    return f".tmp/vast-transfer/{name}"


COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _stage(session: vs.VastSession, default_bundle: str, **override: Any) -> None:
    arguments: dict[str, Any] = {
        "bundle": default_bundle,
        "branch": "r3-vast-b",
        "expect_commit": COMMIT,
        "inputs_dir": None,
        "token_file": None,
    }
    arguments.update(override)
    session.stage(**arguments)


def test_stage_and_run_charge_earlier_time_to_the_same_origin(lab: Lab) -> None:
    lab.host.staged_epoch = None
    origin = str(int(RENTAL_EPOCH) - 50 * 60)
    staged = lab.session(run_id="stage1", rental_start_epoch=origin)
    _stage(staged, _bundle(lab))
    assert staged.elapsed_minutes() == 50
    assert lab.host.staged_epoch == origin

    lab.clock.advance_minutes(5)
    run = lab.session(deadline=300, rental_start_epoch=origin)
    result = run.run()
    assert result.exit_code == 0
    assert result.steps[0].started_minute >= 55
    assert lab.host.helper_calls[0] == (
        "session-start",
        ["--project-root", ".", "--verify", "--rental-start-epoch", origin],
    )
    for sub, args in lab.host.helper_calls:
        if sub == "run-plan":
            assert args[args.index("--rental-start-epoch") + 1] == origin
            assert args[args.index("--session-start-file") + 1] == vast_host.SESSION_START_FILE
    first_hold = lab.host.holds[0][1]
    seconds = int(first_hold[first_hold.index("--hold-seconds") + 1])
    assert 0 < seconds <= (300 - 55 - 20) * 60
    held_commands = [command for command in lab.host.raw_commands if "nohup" in command]
    assert held_commands
    cutoff = int(origin) + (300 - 20) * 60
    assert all(f"VAST_HOLD_CUTOFF_EPOCH={cutoff}" in command for command in held_commands)


def test_host_continuity_receipt_bounds_preparation_after_controller_restart(lab: Lab) -> None:
    lab.host.staged_elapsed = 460 * 60 - 1
    session = lab.session(deadline=480)
    observed: list[float] = []
    original = session.rt.execute

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        if "nvidia-smi" in argv[-1]:
            observed.append(timeout)
            lab.clock.sleep(timeout)
        return original(argv, stdin, timeout)

    session.rt.execute = execute
    result = session.run()
    assert observed == [1.0]
    assert "no session work time" in _connect_error(lab, result)
    assert "helper:preflight" not in lab.host.events
    assert lab.host.pushed == {} and not lab.host.holds
    assert "Operator must destroy" in lab.logs[0]


@pytest.mark.parametrize(
    ("stop_wait", "finish_minute", "last_attempt"), [(120, 478, 90), (180, 477, 30)]
)
def test_finish_bounds_all_evidence_files_and_scrubs_keys_first(
    lab: Lab, stop_wait: int, finish_minute: int, last_attempt: int
) -> None:
    lab.raw["session"]["stop_wait_seconds"] = stop_wait
    session = lab.session(deadline=480)
    session.connect()
    lab.clock.advance_minutes(460)
    for index in range(6):
        lab.host.remote_files[f"runs/test-{index}.txt"] = b"synthetic evidence"
    configured = 110.0
    observed: list[float] = []
    order: list[str] = []
    original = session.rt.execute

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        if "scrub" in argv[-1] and "--secret" in argv[-1]:
            order.append("keys")
        if "sha256sum -- runs/" in argv[-1] or "cat -- runs/" in argv[-1]:
            order.append("evidence")
            observed.append(timeout)
            lab.clock.sleep(min(timeout, configured))
            if timeout < configured:
                raise vr.VastRemoteError("synthetic evidence command timed out")
        return original(argv, stdin, timeout)

    session.rt.execute = execute
    session.teardown()
    assert observed[-1] == last_attempt and len(observed) == 10
    assert session.elapsed_minutes() == finish_minute
    assert not session.pull_ok
    assert _host_secret_names(lab) == ["README.md"]
    assert order[0] == "keys" and "evidence" in order
    assert any(issue.startswith("evidence-pull:") for issue in session.issues)
    assert len(lab.host.remote_files) == 6


def test_finish_stop_wait_configuration_refuses_zero() -> None:
    raw = json.loads((ROOT / "configs/vast/l40s-remote.json").read_bytes())
    raw["session"]["stop_wait_seconds"] = 0
    with pytest.raises(VastHostError, match="stop_wait_seconds"):
        vr.parse_remote_profile(raw)


@pytest.mark.parametrize("reserve_minutes", [1, 5, 6])
def test_strict_finish_reserve_covers_stop_and_key_scrub_at_work_cutoff(
    lab: Lab, reserve_minutes: int
) -> None:
    path = lab.root / lab.raw["host_profile"]
    host_data = json.loads(path.read_bytes())
    host_data["session"]["finish_reserve_minutes"] = reserve_minutes
    path.write_text(json.dumps(host_data), encoding="utf-8")
    session = lab.session(deadline=480)
    if reserve_minutes < 6:
        with pytest.raises(vr.VastRemoteError, match=r"finish_reserve_minutes.*360 seconds"):
            vr.validate_against_host(session.profile, session.host)
        assert not lab.host.raw_commands
        return

    vr.validate_against_host(session.profile, session.host)
    session.connect()
    service = session.profile.services["sglang"]
    session._start_hold(service, False, None)
    lab.clock.sleep(session.remaining_seconds())
    observed: list[tuple[str, float]] = []
    original = session.rt.execute

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        command = argv[-1]
        if "holder-state" in command:
            observed.append(("stop proof", timeout))
            lab.clock.sleep(timeout - 1)
        elif "scrub" in command and "--secret" in command:
            observed.append(("key scrub", timeout))
        return original(argv, stdin, timeout)

    session.rt.execute = execute
    session.teardown()

    assert observed == [("stop proof", 120), ("key scrub", 120)]
    assert "stop-file:sglang" in lab.host.events and "gpu-free" in lab.host.events
    assert not session.holder_pids and not session.issues
    assert _host_secret_names(lab) == ["README.md"] and _key_files(lab) == []


@pytest.mark.parametrize("failure", ["transport", "gpu"])
def test_unproven_stop_keeps_holder_ownership_and_scrubs_only_keys(lab: Lab, failure: str) -> None:
    session = lab.session()
    session.connect()
    service = session.profile.services["sglang"]
    session._hold_once(service, False, None)
    pid = session.holder_pids[service.name]
    owned = session.owned_pids[service.name]
    assert owned
    original = session.rt.execute
    lost_routes: list[str] = []
    recovered = False

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        nonlocal recovered
        command = argv[-1]
        if "holder-state" in command and failure == "transport" and not recovered:
            lost_routes.append(command)
            return 255, b"", b"synthetic transport loss"
        if "--secret" in command and "scrub" in command:
            recovered = True
        if "gpu-free" in command and failure == "transport" and lab.host.alive[pid]:
            return 3, b"gpu_used_mib=12000 released=false compute_apps=1", b""
        result = original(argv, stdin, timeout)
        if "touch" in command and failure == "transport":
            lab.host.alive[pid] = True
        return result

    if failure == "gpu":
        lab.host.gpu_free_codes = [3]
    session.rt.execute = execute
    session.teardown()

    assert recovered
    if failure == "transport":
        assert len(lost_routes) == len(session.usable) and lab.host.alive[pid]
        assert any("no verified process state" in issue for issue in session.issues)
    else:
        assert not lab.host.alive[pid] and "gpu-free" in lab.host.events
        assert any(issue.startswith("gpu-not-released") for issue in session.issues)
    assert session.holder_pids == {service.name: pid}
    assert session.owned_pids == {service.name: owned}
    assert session.issues_block()
    assert not session.pull_ok
    assert any("holder cleanup could not be verified" in issue for issue in session.issues)
    assert not any("find runs" in command for command in lab.host.raw_commands)
    assert all("--path" not in args for cmd, args in lab.host.helper_calls if cmd == "scrub")
    assert _host_secret_names(lab) == ["README.md"] and _key_files(lab) == []


@pytest.mark.parametrize(
    "receipt", ["true exited", "", "01 exited", "1 unknown", "1 running\n1 exited"]
)
def test_holder_state_receipt_requires_the_exact_pid_and_known_state(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, receipt: str
) -> None:
    session = lab.session()
    monkeypatch.setattr(session, "helper", lambda *args, **kwargs: (0, receipt, ""))
    with pytest.raises(vr.VastRemoteError, match="invalid process-state receipt"):
        session._holder_alive(1)


@given(receipt_pid=st.integers(min_value=2, max_value=999_999_999))
@settings(max_examples=20, suppress_health_check=(HealthCheck.function_scoped_fixture,))
def test_holder_state_cannot_prove_the_exit_of_another_pid(lab: Lab, receipt_pid: int) -> None:
    session = lab.session()
    with (
        mock.patch.object(session, "helper", return_value=(0, f"{receipt_pid} exited", "")),
        pytest.raises(vr.VastRemoteError, match="invalid process-state receipt"),
    ):
        session._holder_alive(1)


@pytest.mark.parametrize("late", ["baseline", "launch", "ready"])
def test_startup_refuses_late_positive_receipts_and_keeps_pid_for_cleanup(
    lab: Lab, late: str
) -> None:
    lab.raw["services"]["sglang"]["start_timeout_seconds"] = 1
    session = lab.session()
    session.connect()
    service = session.profile.services["sglang"]
    original = session.rt.execute
    observed: list[tuple[str, float]] = []

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        command = argv[-1]
        result = original(argv, stdin, timeout)
        step = None
        if not observed and "gpu-used" in command:
            step = "baseline"
        elif "nohup" in command:
            step = "launch"
        elif "cat .tmp/vast/ready/" in command:
            step = "ready"
        if step:
            observed.append((step, timeout))
            assert result[0] == 0
            lab.clock.sleep(timeout if step == late else 0.25)
        return result

    session.rt.execute = execute
    with pytest.raises(vr.VastRemoteError, match=r"deadline was reached|not ready within"):
        session._hold_once(service, False, None)

    expected = [("baseline", 1)]
    if late != "baseline":
        expected.append(("launch", 0.75))
    if late == "ready":
        expected.append(("ready", 0.5))
    assert observed == expected
    if late == "baseline":
        assert not lab.host.holds and not session.pre_start
    else:
        assert session.holder_pids == {service.name: lab.host.pid_of[service.name]}
    assert not session._unconfirmed_holder and not session.ready
    assert not any(entry["name"].endswith("ready-record") for entry in session.ledger.entries)
    session.teardown()
    assert not session.holder_pids


def test_lost_holder_receipt_preserves_unverified_logs_and_scrubs_keys(lab: Lab) -> None:
    session = lab.session()
    session.connect()

    def lost_receipt() -> None:
        raise vr.VastRemoteError("synthetic SSH timeout after sending hold start")

    lab.host.on_command["run-hold"] = lost_receipt
    service = session.profile.services["sglang"]
    with pytest.raises(vr.VastRemoteError, match="synthetic SSH timeout"):
        session._start_hold(service, False, None)
    with pytest.raises(vr.VastRemoteError, match="no confirmed process owner"):
        session._hold_once(service, False, None)
    session.teardown()
    assert any("holder cleanup could not be verified" in issue for issue in session.issues)
    assert not any("find runs" in command for command in lab.host.raw_commands)
    assert _host_secret_names(lab) == ["README.md"] and _key_files(lab) == []


@pytest.mark.parametrize("limiting_phase", ["startup", "work", "reverify"])
def test_session_http_proof_uses_the_earlier_startup_or_work_deadline(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, limiting_phase: str
) -> None:
    if limiting_phase == "startup":
        lab.raw["services"]["sglang"]["start_timeout_seconds"] = 2
    session = lab.session()
    session.connect()
    service = session.profile.services["sglang"]
    if limiting_phase == "reverify":
        session._hold_once(service, False, None)
    if limiting_phase != "startup":
        lab.clock.sleep(session.remaining_seconds() - 2)
    model_body = json.dumps({"data": [{"id": service.model}]}).encode()
    observed: list[float] = []
    original_client = httpx.AsyncClient

    class SplitModelList(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            lab.clock.sleep(1)
            yield model_body[:1]
            if limiting_phase == "reverify":
                session._finishing = True
            lab.clock.sleep(1)
            yield model_body[1:]

    def reply(request: httpx.Request) -> httpx.Response:
        observed.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, stream=SplitModelList())

    def client(**kwargs: Any) -> httpx.AsyncClient:
        return original_client(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(vr.httpx, "AsyncClient", client)
    with pytest.raises(vr.VastRemoteError, match="operation deadline was reached"):
        if limiting_phase == "reverify":
            session.reverify_services()
        else:
            session._hold_once(service, False, None)

    assert observed == [2.0]
    assert service.name in session.holder_pids
    assert (service.name in session.ready) == (limiting_phase == "reverify")
    session.teardown()
    assert not session.holder_pids


@pytest.mark.parametrize("staged_epoch", [None, "1899999999"])
def test_run_refuses_an_unbound_origin_before_model_work(
    lab: Lab, staged_epoch: str | None
) -> None:
    lab.host.staged_epoch = staged_epoch
    result = lab.session().run()
    assert result.exit_code == 3 and "staged rental start marker" in _connect_error(lab, result)
    assert lab.host.holds == [] and lab.host.pushed == {}
    assert "helper:preflight" not in lab.host.events
    assert "scrub" not in lab.host.events


@pytest.mark.parametrize("epoch", [None, "1899900000"])
def test_stage_refuses_missing_or_expired_origin_before_ssh(lab: Lab, epoch: str | None) -> None:
    session = lab.session(rental_start_epoch=epoch)
    with pytest.raises(vr.VastRemoteError, match=r"rental-start-epoch|no session work time"):
        _stage(session, _bundle(lab))
    assert lab.host.events == [] and lab.host.uploads == {}


def test_repeat_staging_refuses_before_transfer_after_controller_restart(lab: Lab) -> None:
    lab.host.checkout_has_origin = True
    session = lab.session(run_id="repeat-stage")
    with pytest.raises(vr.VastRemoteError, match="already has a staged rental origin"):
        _stage(session, _bundle(lab))
    assert not lab.host.uploads and not lab.host.unpack_stdin


def test_stage_upload_retry_uses_the_tighter_remaining_budget(lab: Lab) -> None:
    lab.raw["session"]["stage_timeout_seconds"] = 40
    origin = str(int(RENTAL_EPOCH) - 60)
    lab.host.staged_epoch = None
    session = lab.session(deadline=22, rental_start_epoch=origin)
    attempts: list[tuple[bytes | None, float]] = []

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        if "dd of=" in argv[-1]:
            attempts.append((stdin, timeout))
            if len(attempts) == 1:
                lab.clock.sleep(35)
                return vs.SSH_FAILURE_EXIT, b"", b"retry this upload on the other pinned endpoint"
        return lab.host.execute(argv, stdin, timeout)

    session.rt.execute = execute
    _stage(session, _bundle(lab))
    assert attempts[:2] == [(b"bundle-bytes", 40), (b"bundle-bytes", 25)]
    assert len(attempts) == 3 and attempts[2][1] == 25


@pytest.mark.parametrize(
    ("elapsed", "probe_timeout", "ssh_timeout"), [(10, 120, 180), (19, 60, 60)]
)
def test_reference_probe_timeout_respects_the_rental_cutoff(
    lab: Lab, elapsed: int, probe_timeout: int, ssh_timeout: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab.raw["reference_qualification"]["timeout_seconds"] = 120
    session = lab.session(deadline=40)
    session._start_clock()
    lab.clock.advance_minutes(elapsed)
    session.ready["sglang"] = {}
    calls: list[tuple[tuple[str, ...], float]] = []

    def helper(*args: str, timeout: float, idempotent: bool) -> tuple[int, str, str]:
        calls.append((args, timeout))
        return 0, '{"status":"ok","input_images":2}', ""

    monkeypatch.setattr(session, "helper", helper)
    assert "accepted 2 reference images" in session.run_reference(
        session.profile.services["sglang"], 2
    )
    [(args, timeout)] = calls
    assert float(args[args.index("--timeout-seconds") + 1]) == probe_timeout
    assert timeout == ssh_timeout


def test_reference_timeout_configuration_refuses_zero() -> None:
    raw = json.loads((ROOT / "configs/vast/l40s-remote.json").read_bytes())
    raw["reference_qualification"]["timeout_seconds"] = 0
    with pytest.raises(VastHostError, match="timeout_seconds"):
        vr.parse_remote_profile(raw)


def test_stage_uploads_checks_clones_and_unpacks_with_the_expected_commit(lab: Lab) -> None:
    bundle = _bundle(lab)
    inputs = lab.root / "runs" / "vast-inputs-src"
    (inputs / "sub").mkdir(parents=True)
    (inputs / "a.png").write_bytes(b"png-a")
    (inputs / "sub" / "b.png").write_bytes(b"png-b")
    session = lab.session(run_id="stage1")
    _stage(session, bundle, inputs_dir="runs/vast-inputs-src")
    parent = "/workspace"
    assert lab.host.uploads[f"{parent}/image-correction-r3.bundle"] == b"bundle-bytes"
    assert f"{parent}/image-correction-r3.bundle.sha256" in lab.host.uploads
    assert (
        lab.host.uploads[f"{session.profile.ssh.remote_project_root}/runs/vast-inputs/a.png"]
        == b"png-a"
    )
    assert (
        lab.host.uploads[f"{session.profile.ssh.remote_project_root}/runs/vast-inputs/sub/b.png"]
        == b"png-b"
    )
    events = lab.host.events
    assert events.index("sha256sum-check") < events.index("clone") < events.index("unpack")
    assert lab.host.unpack_words == [
        "bash",
        "scripts/vast/unpack_bundle.sh",
        "--expect-commit",
        COMMIT,
        "--host-profile",
        session.profile.host_profile,
        "--rental-start-epoch",
        RENTAL_EPOCH,
        "--minimum-rental-elapsed-seconds",
        "0",
        "--rental-boot-sample",
        RENTAL_BOOT_SAMPLE,
    ]
    assert lab.host.unpack_stdin == [None]
    ledger = json.loads(
        (lab.root / "runs/vast-remote/stage1/stage-ledger.json").read_text(encoding="utf-8")
    )
    names = {e["name"] for e in ledger["entries"]}
    assert {"image-correction-r3.bundle", "runs/vast-inputs/a.png", "known_hosts"} <= names


def _transfer_pair(lab: Lab) -> tuple[bytes, bytes]:
    destination = "runs/registered-transfer"
    target = make_project(lab.root, destination=destination)
    make_project(lab.host_root, destination=destination)
    return make_pair(lab.root, target)


def _receive_transfer(
    lab: Lab,
    session: vs.VastSession,
    *,
    fail: str | None = None,
    elapsed_per_command: float = 0,
) -> list[tuple[str, float]]:
    """A pinned in-process transport double calling the actual host transfer helper."""

    original = session.rt.execute
    target = transfer.load_target(lab.host_root, session.profile.host_profile)
    observed: list[tuple[str, float]] = []

    def dispatch(
        argv: Sequence[str], timeout: float, raw: bytes | None, stream: BinaryIO | None = None
    ) -> dict[str, Any]:
        vr.audit_ssh_argv(argv, session.profile, tunnel=False, allowed_services=())
        assert "known_hosts" in " ".join(argv)
        words = lab.host._words(argv[-1])
        assert words[:4] == ["python3", "-B", "-m", "image_correction.vast_transfer_stage"]
        action = words[4]
        lab.host.events.append(f"transfer:{action}")
        lab.host.raw_commands.append(argv[-1])
        observed.append((action, timeout))
        args = dict(zip(words[5::2], words[6::2], strict=True))
        assert args["--host-sha256"] == target.host_sha256
        assert args["--spec-sha256"] == target.spec_sha256
        assert args["--rental-start-epoch"] == RENTAL_EPOCH
        assert lab.host.staged_epoch == RENTAL_EPOCH
        cutoff = session.started_at + int(args["--cutoff-epoch"]) - int(RENTAL_EPOCH)

        def check_time() -> None:
            if lab.clock.now() >= cutoff:
                raise transfer.TransferStageError("synthetic host cutoff")

        receiver = transfer.TransferReceiver(lab.host_root, target, RENTAL_EPOCH, check_time)
        if action == "proof":
            result = receiver.proof() or {"status": "absent"}
            if fail == "late-proof":
                lab.clock.sleep(timeout)
            else:
                lab.clock.sleep(elapsed_per_command)
            return result
        staging_id = args["--staging-id"]
        approval = args["--manifest-sha256"]
        if action == "prepare":
            assert raw is not None and stream is None
            result = receiver.prepare(staging_id, approval, raw)
            lab.clock.sleep(elapsed_per_command)
            return result
        if action == "receive":
            assert raw is None and stream is not None
            assert Path(stream.name).is_relative_to(session.session_dir)
            assert stream.fileno() >= 0
            if fail == "stream":
                receiver.receive(
                    staging_id,
                    approval,
                    lambda size: stream.read(min(size, 4)) if stream.tell() == 0 else b"",
                )
            else:
                receiver.receive(staging_id, approval, stream.read)
            lab.clock.sleep(elapsed_per_command)
            return {"status": "received"}
        assert action == "abort"
        receiver.abort(staging_id, approval)
        return {"status": "aborted"}

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        if "image_correction.vast_transfer_stage" not in argv[-1]:
            if fail == "wrong-checkout" and "git rev-parse HEAD" in argv[-1]:
                return 0, ("0" * 40).encode(), b""
            return original(argv, stdin, timeout)
        try:
            result = dispatch(argv, timeout, stdin)
            return 0, json.dumps(result).encode(), b""
        except VastHostError:
            return 2, b"", b"synthetic receiver refused"

    def execute_stream(argv: Sequence[str], source: BinaryIO, timeout: float) -> int:
        try:
            dispatch(argv, timeout, None, source)
            return 0
        except VastHostError:
            return 2

    session.rt.execute = execute
    session.rt.execute_stream = execute_stream
    return observed


def test_stage_streams_the_approved_pair_beyond_smoke_cap_and_pulls_only_other_evidence(
    lab: Lab,
) -> None:
    manifest, archive = _transfer_pair(lab)
    lab.raw["session"]["max_pull_file_bytes"] = 512
    lab.raw["session"]["max_pull_files"] = 3
    lab.raw["session"]["evidence_dir"] = "runs/alternate-evidence"
    lab.raw["session"]["known_hosts_dir"] = ".tmp/alternate-session"
    session = lab.session(run_id="registered")
    observed = _receive_transfer(lab, session)
    inputs = lab.root / "runs" / "smoke"
    inputs.mkdir(parents=True)
    (inputs / "smoke.txt").write_bytes(b"smoke")
    assert len(archive) > session.profile.session.max_pull_file_bytes
    _stage(
        session,
        _bundle(lab),
        inputs_dir="runs/smoke",
        transfer_dir=SOURCE,
        transfer_manifest_sha256=sha(manifest),
    )
    assert lab.host.events.index("unpack") < lab.host.events.index("transfer:prepare")
    assert [action for action, _ in observed] == ["prepare", "receive", "proof"]
    destination = "runs/registered-transfer"
    pair = lab.host_root / destination
    assert (pair / TRANSFER_ARCHIVE).read_bytes() == archive
    assert (pair / TRANSFER_MANIFEST).read_bytes() == manifest
    assert (
        lab.host.uploads[f"{session.profile.ssh.remote_project_root}/runs/vast-inputs/smoke.txt"]
        == b"smoke"
    )
    assert not any("transfer.tar" in data for data in lab.host.uploads)
    ledger = json.loads((session.evidence_dir / "stage-ledger.json").read_bytes())
    by_name = {row["name"]: row for row in ledger["entries"]}
    assert by_name[f"{destination}/{TRANSFER_ARCHIVE}"]["sha256"] == sha(archive)
    assert by_name[f"{destination}/{TRANSFER_MANIFEST}"]["sha256"] == sha(manifest)
    assert by_name[f"{destination}/{TRANSFER_ARCHIVE}"]["bytes"] == len(archive)
    assert "approved-transfer-receipt" in by_name
    local_approval = json.loads(session._local_transfer_approval_path().read_bytes())
    assert session._local_transfer_approval_path().parent == lab.root / "runs/alternate-evidence"
    assert session.session_dir.parent == lab.root / ".tmp/alternate-session"
    assert local_approval["receipt"]["manifest_sha256"] == sha(manifest)
    assert local_approval["host_key_fingerprint"] == session.pin.key.fingerprint
    target = transfer.load_target(lab.host_root, session.profile.host_profile)
    place_transfer(lab.host_root, target.spec, target.destination)

    # The exact pair is omitted. A sibling and a registered placed plan are ordinary evidence.
    listed_plan = next(
        row["path"]
        for row in json.loads(manifest)["files"]
        if row["path"].startswith("runs/r3-gpu4/")
    )
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive,
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
        f"{destination}/runtime-result.json": b"runtime sibling",
        listed_plan: (lab.host_root / listed_plan).read_bytes(),
    }
    consumer = lab.session(run_id="registered-consumer")
    _receive_transfer(lab, consumer)
    consumer.connect()
    origin_interpreters = [
        lab.host._words(command)[0]
        for command in lab.host.raw_commands
        if "session-start" in command and "--verify" in command
    ]
    assert origin_interpreters == ["python3", consumer.profile.ssh.remote_python]
    assert consumer._local_transfer_approval_path() == session._local_transfer_approval_path()
    consumer.teardown()
    assert consumer.pull_ok
    assert not any(
        f"cat -- {destination}/{name}" in command
        for command in lab.host.raw_commands
        for name in (TRANSFER_ARCHIVE, TRANSFER_MANIFEST)
    )
    assert (
        consumer.evidence_dir / "remote" / "registered-transfer" / "runtime-result.json"
    ).read_bytes() == b"runtime sibling"
    assert (consumer.evidence_dir / "remote" / listed_plan.removeprefix("runs/")).is_file()


@pytest.mark.parametrize("failure", ["no-digest", "no-dir", "wrong-digest"])
def test_stage_refuses_unapproved_transfer_before_the_first_connection(
    lab: Lab, failure: str
) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="unapproved")
    with pytest.raises(VastHostError):
        _stage(
            session,
            _bundle(lab),
            transfer_dir=None if failure == "no-dir" else SOURCE,
            transfer_manifest_sha256=None
            if failure == "no-digest"
            else "0" * 64
            if failure == "wrong-digest"
            else sha(manifest),
        )
    assert "keyscan" not in lab.host.events
    assert not lab.host.uploads


def test_smoke_directory_cannot_include_the_approved_pair(lab: Lab) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="overlap")
    with pytest.raises(VastHostError, match="must be separate"):
        _stage(
            session,
            _bundle(lab),
            inputs_dir="runs",
            transfer_dir=SOURCE,
            transfer_manifest_sha256=sha(manifest),
        )
    assert not lab.host.events


def test_stage_refuses_an_alternate_place_consumer_before_any_connection(lab: Lab) -> None:
    manifest, _ = _transfer_pair(lab)
    profile_path = lab.root / lab.raw["host_profile"]
    profile = json.loads(profile_path.read_bytes())
    place = next(step for step in profile["steps"] if step["id"] == "place-transfer")
    place["command"].insert(
        place["command"].index("place-transfer"), "--spec=configs/vast/alternate-flow.json"
    )
    profile_path.write_text(json.dumps(profile), encoding="utf-8")
    session = lab.session(run_id="wrong-consumer")
    with pytest.raises(VastHostError, match="does not consume"):
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert not lab.host.events
    assert not lab.host.uploads


def _collection_host(
    lab: Lab, session: vs.VastSession, monkeypatch: pytest.MonkeyPatch, failure: str | None
) -> list[tuple[str, int, float]]:
    """Read-only fixed-argv transport double using the real host collector."""
    data = json.dumps(lab.raw).encode()
    for root in (lab.root, lab.host_root):
        (root / session.remote_profile_path).write_bytes(data)
    (lab.host_root / vast_host.SESSION_START_FILE).write_bytes(
        vast_host._RentalOrigin(int(RENTAL_EPOCH), BOOT_ID, 10_000, 0).record()
    )
    monkeypatch.setattr(vast_host, "_boot_identity", lambda: BOOT_ID)
    monkeypatch.setattr(
        vast_host,
        "_boot_seconds",
        lambda: 10.0 + lab.clock.now() - lab.clock_reference,
    )
    observed: list[tuple[str, int, float]] = []
    original = session.rt.execute

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        if failure == "wrong-checkout" and "git rev-parse HEAD" in argv[-1]:
            return 0, ("0" * 40).encode(), b""
        return original(argv, stdin, timeout)

    def receive(
        argv: Sequence[str],
        source: BinaryIO,
        output: BinaryIO,
        max_bytes: int,
        timeout: float,
        cleanup_timeout: float,
    ) -> int:
        vr.audit_ssh_argv(argv, session.profile, tunnel=False, allowed_services=())
        words = lab.host._words(argv[-1])
        assert words[:4] == ["python3", "-B", "-m", "image_correction.vast_evidence_pull"]
        action = words[4]
        observed.append((action, max_bytes, timeout))
        request = json.load(source)
        binding = request["binding"]
        assert binding["role"] == pull.ROLE
        assert binding["epoch"] == RENTAL_EPOCH
        assert binding["commit"] == COMMIT
        assert cleanup_timeout == session.profile.session.stop_wait_seconds
        args = dict(zip(words[5::2], words[6::2], strict=True))
        assert args["--cutoff-epoch"] == binding["cutoff_epoch"]
        assert args["--batch-files"] == str(session.profile.session.max_pull_files)
        cutoff = session.started_at + int(binding["cutoff_epoch"]) - int(RENTAL_EPOCH)

        def check_time() -> None:
            if lab.clock.now() >= cutoff:
                raise VastHostError("synthetic host cutoff")

        def run(words: Sequence[str]) -> tuple[int, str]:
            if (
                failure == "active-gpu"
                and f"--query-compute-apps={vast_host.NVIDIA_SMI_COMPUTE_APPS_QUERY}" in words
            ):
                return 0, "10, 128"
            return clean_runner(words)

        if failure == "changed" and action == "inventory" and len(observed) > 1:
            (lab.host_root / "runs" / "changed.json").write_bytes(b"extra")
        if failure == "changed-member" and action == "inventory" and len(observed) > 1:
            (lab.host_root / "runs" / "result.json").write_bytes(b"bad evidence")
        try:
            pull.serve(lab.host_root, action, request, output, run, check_time)
        except VastHostError:
            return 2
        if failure == "late" and action == "batch":
            lab.clock.sleep(session.profile.session.stop_wait_seconds + 1200)
        if failure == "stream" and action == "batch" and len(observed) > 2:
            output.write(b"unexpected")
        return 0

    session.rt.execute = execute
    session.rt.receive = receive
    return observed


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "changed",
        "changed-member",
        "stream",
        "late",
        "wrong-checkout",
        "active-gpu",
        "total-files",
        "total-bytes",
        "missing-approval",
    ],
)
def test_supervised_collection_returns_complete_runs_without_old_controller_lifecycle(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, failure: str | None
) -> None:
    manifest, archive = _transfer_pair(lab)
    lab.raw["session"]["max_pull_files"] = 7
    lab.raw["session"]["max_pull_file_bytes"] = 512
    lab.raw["session"]["evidence_dir"] = "runs/alternate-evidence"
    lab.raw["session"]["known_hosts_dir"] = ".tmp/alternate-session"
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    fingerprint = lab.host.host_key.fingerprint
    stage_session = lab.session(run_id="collection-stage", deadline=480, fingerprint=fingerprint)
    _receive_transfer(lab, stage_session)
    _stage(stage_session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    target = transfer.load_target(lab.host_root, stage_session.profile.host_profile)
    assert place_transfer(lab.host_root, target.spec, target.destination)["placed"] > 0
    ordinary = {
        f"runs/flow/job-{index:03}/terminal.json": f"synthetic-{index}".encode()
        for index in range(369 if failure is None else 19)
    }
    ordinary[f"{target.destination}/runtime.json"] = b"keep this runtime sibling"
    ordinary["runs/result.json"] = b"new evidence"
    for path, data in ordinary.items():
        dest = lab.host_root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    pair_names = {
        f"{target.destination}/{TRANSFER_MANIFEST}",
        f"{target.destination}/{TRANSFER_ARCHIVE}",
    }
    expected = {
        path.relative_to(lab.host_root).as_posix(): path.read_bytes()
        for path in (lab.host_root / "runs").rglob("*")
        if path.is_file() and path.relative_to(lab.host_root).as_posix() not in pair_names
    }
    lab.clock.sleep(461 * 60)
    collection = lab.session(run_id="host-return", deadline=480, fingerprint=fingerprint)
    observed = _collection_host(lab, collection, monkeypatch, failure)
    if failure == "missing-approval":
        stage_session._local_transfer_approval_path().unlink()
    before = len(lab.host.events)
    kwargs = {
        "expected_commit": COMMIT,
        "host_stopped": True,
        "max_total_files": 1 if failure == "total-files" else len(expected),
        "max_total_bytes": 1 if failure == "total-bytes" else sum(map(len, expected.values())),
    }
    if failure is None:
        assert collection.collect_evidence(**kwargs) == len(expected)
        assert len(expected) > 200
        assert observed[0][0] == observed[-1][0] == "inventory"
        assert len(observed) > 2
        assert all(cap <= 512 for action, cap, _ in observed if action == "batch")
        local = collection.evidence_dir / "remote"
        for relative, data in expected.items():
            assert (local / relative.removeprefix("runs/")).read_bytes() == data
        receipt = json.loads((collection.evidence_dir / "collection-complete.json").read_bytes())
        assert receipt["status"] == "complete"
        assert receipt["inventory_sha256"] == sha(
            (collection.evidence_dir / "inventory.json").read_bytes()
        )
        assert receipt["files"] == len(expected)
        assert receipt["bytes"] == sum(map(len, expected.values()))
        assert not (local / target.destination.removeprefix("runs/") / TRANSFER_ARCHIVE).exists()
    else:
        with pytest.raises(VastHostError):
            collection.collect_evidence(**kwargs)
        assert not (collection.evidence_dir / "collection-complete.json").exists()
        assert (collection.evidence_dir / "collection-incomplete.json").is_file()
        if failure in {
            "wrong-checkout",
            "active-gpu",
            "total-files",
            "total-bytes",
            "missing-approval",
        }:
            assert not any(action == "batch" for action, _, _ in observed)
    assert (lab.host_root / target.destination / TRANSFER_ARCHIVE).read_bytes() == archive
    assert (lab.host_root / "runs/result.json").read_bytes() == (
        b"bad evidence" if failure == "changed-member" else b"new evidence"
    )
    assert not collection.written_keys
    assert collection.supervisor is None
    assert all(
        event == "keyscan" or event == "helper:session-start" for event in lab.host.events[before:]
    )


@pytest.mark.parametrize(
    "boundary",
    [
        "small-remainder",
        "expired",
        "tightened-by-host",
        "fractional-host-age",
        "tightened-past-cutoff",
    ],
)
def test_collection_retains_shutdown_and_owned_receive_cleanup_intervals(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    lab.raw["session"]["stop_wait_seconds"] = 90
    session = lab.session(
        run_id="finish-margin", deadline=470, fingerprint=lab.host.host_key.fingerprint
    )
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    deadline_seconds = 470 * 60 - 2 * session.profile.session.stop_wait_seconds
    if boundary in {"tightened-by-host", "fractional-host-age", "tightened-past-cutoff"}:
        host_remaining = {
            "tightened-by-host": 3.0,
            "fractional-host-age": 3.25,
            "tightened-past-cutoff": -1.0,
        }[boundary]
        lab.host.staged_elapsed = deadline_seconds - host_remaining
    else:
        lab.clock.sleep(deadline_seconds - (5 if boundary == "small-remainder" else 0))
    observed = _collection_host(lab, session, monkeypatch, None)
    preliminary: list[tuple[str, float]] = []
    original = session.rt.execute

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        action = (
            "keyscan"
            if "ssh-keyscan" in argv[0]
            else "origin"
            if "session-start" in argv[-1]
            else "head"
        )
        preliminary.append((action, timeout))
        return original(argv, stdin, timeout)

    session.rt.execute = execute
    kwargs = {
        "expected_commit": COMMIT,
        "host_stopped": True,
        "max_total_files": 1,
        "max_total_bytes": 5,
    }
    if boundary in {"expired", "tightened-past-cutoff"}:
        with pytest.raises(VastHostError, match="deadline"):
            session.collect_evidence(**kwargs)
        assert not observed
        assert not (session.evidence_dir / "collection-complete.json").exists()
        if boundary == "expired":
            assert not preliminary
        else:
            assert [action for action, _ in preliminary] == ["keyscan", "keyscan", "origin"]
    else:
        assert session.collect_evidence(**kwargs) == 1
        assert len(observed) == 3
        expected_left = {
            "tightened-by-host": 3.0,
            "fractional-host-age": 3.25,
            "small-remainder": 5.0,
        }[boundary]
        assert all(0 < timeout <= expected_left for _, _, timeout in observed)
        assert [action for action, _ in preliminary] == ["keyscan", "keyscan", "origin", "head"]
        assert 0 < preliminary[-1][1] <= expected_left
        inventory = json.loads((session.evidence_dir / "inventory.json").read_bytes())
        assert inventory["binding"]["cutoff_epoch"] == str(int(RENTAL_EPOCH) + deadline_seconds)
        if boundary == "small-remainder":
            assert all(0 < timeout <= expected_left for _, timeout in preliminary)


@pytest.mark.parametrize("phase", ["keyscan", "origin", "head-success", "head-retry"])
def test_collection_preflight_cannot_continue_after_its_cutoff(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(
        run_id="preflight-cutoff", deadline=480, fingerprint=lab.host.host_key.fingerprint
    )
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    lab.clock.sleep(480 * 60 - 2 * session.profile.session.stop_wait_seconds - 20)
    observed = _collection_host(lab, session, monkeypatch, None)
    original = session.rt.execute
    commands: list[tuple[str, float]] = []

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        action = (
            "keyscan"
            if "ssh-keyscan" in argv[0]
            else "origin"
            if "session-start" in argv[-1]
            else "head"
        )
        commands.append((action, timeout))
        result = original(argv, stdin, timeout)
        if action == phase or (action == "head" and phase.startswith("head-")):
            lab.clock.sleep(timeout)
            if phase == "head-retry":
                return vs.SSH_FAILURE_EXIT, b"", b"synthetic route closed"
        return result

    session.rt.execute = execute
    with pytest.raises(VastHostError, match="deadline"):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    expected = ["keyscan"]
    if phase != "keyscan":
        expected.extend(["keyscan", "origin"])
    if phase.startswith("head-"):
        expected.append("head")
    assert [action for action, _ in commands] == expected
    assert all(0 < timeout <= 20 for _, timeout in commands)
    assert not observed
    assert not (session.evidence_dir / "collection-complete.json").exists()
    assert (lab.host_root / "runs/a.json").read_bytes() == b"first"


@pytest.mark.parametrize("missing", ["fingerprint", "epoch", "stopped", "files", "bytes"])
def test_collection_refuses_missing_authority_and_limits_before_ssh(lab: Lab, missing: str) -> None:
    fingerprint = None if missing == "fingerprint" else lab.host.host_key.fingerprint
    session = lab.session(
        run_id="invalid-collection",
        fingerprint=fingerprint,
        rental_start_epoch=None if missing == "epoch" else RENTAL_EPOCH,
    )
    with pytest.raises(VastHostError):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=missing != "stopped",
            max_total_files=0 if missing == "files" else 2,
            max_total_bytes=-1 if missing == "bytes" else 100,
        )
    assert not lab.host.events
    assert not session.evidence_dir.exists()


def test_collection_refuses_existing_output_without_overwriting_receipt(lab: Lab) -> None:
    session = lab.session(run_id="existing-collection", fingerprint=lab.host.host_key.fingerprint)
    session.evidence_dir.mkdir(parents=True)
    receipt = session.evidence_dir / "collection-complete.json"
    receipt.write_bytes(b"prior evidence")
    with pytest.raises(VastHostError, match="already exists"):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=2,
            max_total_bytes=100,
        )
    assert not lab.host.events
    assert receipt.read_bytes() == b"prior evidence"


@pytest.mark.parametrize("failure", ["disk-space", "missing-profile", "changed-profile"])
def test_collection_refuses_unavailable_storage_or_profile_before_bulk(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="prebulk", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/result.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    observed = _collection_host(lab, session, monkeypatch, None)
    if failure == "disk-space":
        monkeypatch.setattr(vs.shutil, "disk_usage", lambda _: mock.Mock(free=0))
    else:
        path = lab.root / session.remote_profile_path
        if failure == "missing-profile":
            path.unlink()
        else:
            changed = json.loads(path.read_bytes())
            changed["session"]["max_pull_files"] += 1
            path.write_bytes(json.dumps(changed).encode())
    with pytest.raises((VastHostError, OSError)):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=2,
            max_total_bytes=100,
        )
    assert not any(action == "batch" for action, _, _ in observed)
    assert not (session.evidence_dir / "collection-complete.json").exists()
    assert (session.evidence_dir / "collection-incomplete.json").is_file()
    assert (lab.host_root / "runs/result.json").read_bytes() == b"first"


@pytest.mark.parametrize("phase", ["before-receipt", "during-receipt"])
@pytest.mark.parametrize("mutation", ["missing", "changed", "replacement", "hardlink", "directory"])
def test_collection_completion_requires_the_original_persisted_inventory(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, phase: str, mutation: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="inventory-binding", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    observed = _collection_host(lab, session, monkeypatch, None)
    original_receive = session.rt.receive
    original_link = os.link
    inventory = session.evidence_dir / "inventory.json"
    alias = session.evidence_dir / "foreign-alias.json"
    mutation_count = 0
    completion_links = 0
    saved: bytes | None = None

    def change_inventory() -> None:
        nonlocal mutation_count, saved
        mutation_count += 1
        saved = inventory.read_bytes()
        if mutation == "missing":
            inventory.unlink()
        elif mutation == "changed":
            inventory.write_bytes(b"changed inventory")
        elif mutation == "replacement":
            replacement = inventory.with_name("replacement.json")
            replacement.write_bytes(saved)
            assert not os.path.samestat(inventory.lstat(), replacement.lstat())
            replacement.replace(inventory)
        elif mutation == "hardlink":
            original_link(inventory, alias)
        else:
            inventory.unlink()
            inventory.mkdir()

    def receive(*args: Any) -> int:
        code = original_receive(*args)
        if phase == "before-receipt" and len(observed) == 3:
            change_inventory()
        return code

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        nonlocal completion_links
        original_link(source, dest, **kwargs)
        if dest.name == "collection-complete.json":
            completion_links += 1
            if phase == "during-receipt":
                change_inventory()

    session.rt.receive = receive
    monkeypatch.setattr(transfer.os, "link", link)
    with pytest.raises(VastHostError):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    assert mutation_count == 1 and saved is not None
    assert completion_links == (1 if phase == "during-receipt" else 0)
    assert not (session.evidence_dir / "collection-complete.json").exists()
    incomplete = json.loads((session.evidence_dir / "collection-incomplete.json").read_bytes())
    assert incomplete["files"] == 1 and incomplete["bytes"] == 5
    assert (session.evidence_dir / "remote/a.json").read_bytes() == b"first"
    assert (lab.host_root / "runs/a.json").read_bytes() == b"first"
    if mutation == "missing":
        assert not inventory.exists()
    elif mutation == "changed":
        assert inventory.read_bytes() == b"changed inventory"
    elif mutation == "directory":
        assert inventory.is_dir()
    else:
        assert inventory.read_bytes() == saved
        if mutation == "hardlink":
            assert alias.read_bytes() == saved and os.path.samestat(
                alias.lstat(), inventory.lstat()
            )


@pytest.mark.parametrize("change_inventory", [False, True])
def test_collection_does_not_retract_a_foreign_replacement_receipt(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, change_inventory: bool
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="foreign-receipt", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    _collection_host(lab, session, monkeypatch, None)
    original_link = os.link
    receipt = session.evidence_dir / "collection-complete.json"
    inventory = session.evidence_dir / "inventory.json"
    original_inventory: bytes | None = None

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        nonlocal original_inventory
        original_link(source, dest, **kwargs)
        if dest == receipt:
            original_inventory = inventory.read_bytes()
            foreign = receipt.with_name("foreign.json")
            foreign.write_bytes(b"foreign content")
            foreign.replace(receipt)
            if change_inventory:
                inventory.write_bytes(b"invalid inventory")

    monkeypatch.setattr(transfer.os, "link", link)
    with pytest.raises(VastHostError):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    assert receipt.read_bytes() == b"foreign content"
    assert (session.evidence_dir / "collection-incomplete.json").is_file()
    assert (session.evidence_dir / "remote/a.json").read_bytes() == b"first"
    assert original_inventory is not None
    assert inventory.read_bytes() == (
        b"invalid inventory" if change_inventory else original_inventory
    )


@pytest.mark.parametrize("mutation", ["changed", "missing"])
def test_collection_rejects_missing_or_changed_owned_completion_receipt(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="owned-receipt", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    _collection_host(lab, session, monkeypatch, None)
    original_link = os.link
    receipt = session.evidence_dir / "collection-complete.json"

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        original_link(source, dest, **kwargs)
        if dest == receipt:
            if mutation == "changed":
                receipt.write_bytes(b"damaged receipt")
            else:
                receipt.unlink()

    monkeypatch.setattr(transfer.os, "link", link)
    with pytest.raises(VastHostError, match="completion receipt"):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    assert not receipt.exists()
    assert (session.evidence_dir / "collection-incomplete.json").is_file()
    assert (session.evidence_dir / "inventory.json").is_file()
    assert (session.evidence_dir / "remote/a.json").read_bytes() == b"first"


@pytest.mark.parametrize("mutation", ["link-after-read", "replacement-after-read", "substitution"])
def test_collection_rejects_inventory_identity_changes_during_final_verification(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="inventory-read-link", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    _collection_host(lab, session, monkeypatch, None)
    inventory = session.evidence_dir / "inventory.json"
    receipt = session.evidence_dir / "collection-complete.json"
    foreign = session.evidence_dir / "foreign-inventory.json"
    held = session.evidence_dir / "held-inventory.json"
    original = transfer._regular_file
    exercised = False

    @contextlib.contextmanager
    def regular_file(path: Path) -> Iterator[BinaryIO]:
        nonlocal exercised
        final_inventory = path == inventory and receipt.exists()
        substitute = final_inventory and mutation == "substitution"
        if substitute:
            inventory.rename(held)
            inventory.write_bytes(held.read_bytes())
            exercised = True
        try:
            with original(path) as source:
                yield source
        finally:
            if substitute:
                inventory.rename(foreign)
                held.rename(inventory)
        if final_inventory and mutation == "link-after-read":
            os.link(path, foreign)
            exercised = True
        elif final_inventory and mutation == "replacement-after-read":
            foreign.write_bytes(inventory.read_bytes())
            assert not os.path.samestat(inventory.lstat(), foreign.lstat())
            foreign.replace(inventory)
            exercised = True

    monkeypatch.setattr(transfer, "_regular_file", regular_file)
    with pytest.raises(VastHostError):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    assert exercised
    assert not receipt.exists()
    assert inventory.is_file()
    if mutation == "link-after-read":
        assert os.path.samestat(inventory.lstat(), foreign.lstat())
    if mutation == "substitution":
        assert foreign.read_bytes() == inventory.read_bytes()
    assert (session.evidence_dir / "collection-incomplete.json").is_file()
    assert (session.evidence_dir / "remote/a.json").read_bytes() == b"first"


@pytest.mark.parametrize("artifact", ["inventory", "receipt"])
@pytest.mark.parametrize(
    "change",
    [
        "size",
        "mtime",
        pytest.param(
            "ctime",
            marks=pytest.mark.skipif(os.name != "posix", reason="POSIX change-time witness"),
        ),
    ],
)
def test_collection_rejects_same_inode_changes_after_published_file_read(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, artifact: str, change: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="published-metadata", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    lab.host.staged_epoch = RENTAL_EPOCH
    _collection_host(lab, session, monkeypatch, None)
    inventory = session.evidence_dir / "inventory.json"
    receipt = session.evidence_dir / "collection-complete.json"
    target = inventory if artifact == "inventory" else receipt
    original = transfer._regular_file
    changed_data: bytes | None = None

    @contextlib.contextmanager
    def regular_file(path: Path) -> Iterator[BinaryIO]:
        nonlocal changed_data
        with original(path) as source:
            yield source
        if path == target and receipt.exists():
            before = path.lstat()
            old = path.read_bytes()
            changed_data = old + b"X" if change == "size" else b"X" + old[1:]
            path.write_bytes(changed_data)
            mtime = before.st_mtime_ns + 1_000_000_000 if change == "mtime" else before.st_mtime_ns
            os.utime(path, ns=(before.st_atime_ns, mtime))
            current = path.lstat()
            assert os.path.samestat(before, current)
            assert current.st_nlink == before.st_nlink == 1
            assert (before.st_size != current.st_size) == (change == "size")
            assert (before.st_mtime_ns != current.st_mtime_ns) == (change == "mtime")
            if change == "ctime":
                assert current.st_ctime_ns != before.st_ctime_ns

    monkeypatch.setattr(transfer, "_regular_file", regular_file)
    with pytest.raises(VastHostError, match="changed during verification"):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=1,
            max_total_bytes=5,
        )
    assert changed_data is not None
    assert not receipt.exists()
    incomplete = json.loads((session.evidence_dir / "collection-incomplete.json").read_bytes())
    assert incomplete["status"] == "incomplete" and incomplete["files"] == 1
    if artifact == "inventory":
        assert inventory.read_bytes() == changed_data
    else:
        assert sha(inventory.read_bytes()) == incomplete["inventory_sha256"]
    assert (session.evidence_dir / "remote/a.json").read_bytes() == b"first"
    assert (lab.host_root / "runs/a.json").read_bytes() == b"first"


@pytest.mark.parametrize("boundary", ["member-interrupt", "late-complete", "complete-interrupt"])
def test_collection_publication_never_leaves_a_late_or_interrupted_success(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    make_project(lab.root, destination="runs/registered-transfer")
    make_project(lab.host_root, destination="runs/registered-transfer")
    if os.name != "nt":
        lab.raw["ssh"]["remote_project_root"] = lab.host_root.as_posix()
    session = lab.session(run_id="publication-boundary", fingerprint=lab.host.host_key.fingerprint)
    (lab.host_root / "runs").mkdir()
    (lab.host_root / "runs/a.json").write_bytes(b"first")
    (lab.host_root / "runs/b.json").write_bytes(b"second")
    lab.host.staged_epoch = RENTAL_EPOCH
    _collection_host(lab, session, monkeypatch, None)
    original = os.link

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        original(source, dest, **kwargs)
        if boundary == "member-interrupt" and dest.name == "b.json":
            raise KeyboardInterrupt("synthetic member interruption")
        if dest.name == "collection-complete.json":
            if boundary == "late-complete":
                lab.clock.sleep(session._phase_deadline_at() - session.rt.monotonic())
            elif boundary == "complete-interrupt":
                raise KeyboardInterrupt("synthetic completion interruption")

    monkeypatch.setattr(transfer.os, "link", link)
    error = VastHostError if boundary == "late-complete" else KeyboardInterrupt
    with pytest.raises(error):
        session.collect_evidence(
            expected_commit=COMMIT,
            host_stopped=True,
            max_total_files=2,
            max_total_bytes=11,
        )
    local = session.evidence_dir / "remote"
    assert (local / "a.json").read_bytes() == b"first"
    if boundary == "member-interrupt":
        assert not (local / "b.json").exists()
    else:
        assert (local / "b.json").read_bytes() == b"second"
    assert not (session.evidence_dir / "collection-complete.json").exists()
    assert (session.evidence_dir / "collection-incomplete.json").is_file()
    assert (lab.host_root / "runs/b.json").read_bytes() == b"second"


def test_collection_cli_passes_explicit_custody_limits_only_after_confirmation(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_project(lab.root)
    (lab.root / "configs/vast/l40s-remote.json").write_text(json.dumps(lab.raw), encoding="utf-8")
    calls: list[dict[str, Any]] = []

    def record_collection(session: vs.VastSession, **kwargs: Any) -> int:
        assert session._rental_start_epoch == RENTAL_EPOCH
        calls.append(kwargs)
        return 369

    monkeypatch.setattr(vs.VastSession, "collect_evidence", record_collection)
    argv = [
        "collect-evidence",
        "--project-root",
        str(lab.root),
        "--host",
        HOST,
        "--port",
        str(SSH_PORT),
        "--user",
        "root",
        "--identity-file",
        ".secrets/vast-ssh-key",
        "--host-key-fingerprint",
        lab.host.host_key.fingerprint,
        "--rental-start-epoch",
        RENTAL_EPOCH,
        "--deadline-minutes",
        "480",
        "--expect-commit",
        COMMIT,
        "--run-id",
        "host-return",
        "--max-total-files",
        "400",
        "--max-total-bytes",
        "1000000",
    ]
    assert vs.main(argv) == 2
    assert vs.main([*argv, "--confirm-live"]) == 2
    assert calls == []
    assert vs.main([*argv, "--confirm-live", "--confirm-host-stopped"]) == 0
    assert calls == [
        {
            "expected_commit": COMMIT,
            "max_total_files": 400,
            "max_total_bytes": 1000000,
            "host_stopped": True,
        }
    ]
    assert not lab.host.events


@pytest.mark.parametrize("failure", ["wrong-checkout", "stream", "late-proof"])
def test_stage_failure_never_reports_a_completed_transfer(lab: Lab, failure: str) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="incomplete")
    observed = _receive_transfer(lab, session, fail=failure)
    with pytest.raises(VastHostError):
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert not (session.evidence_dir / "stage-ledger.json").exists()
    assert not any(row["name"] == "approved-transfer-receipt" for row in session.ledger.entries)
    if failure == "wrong-checkout":
        assert not observed
    if failure == "stream":
        assert not (lab.host_root / "runs/registered-transfer" / TRANSFER_MANIFEST).exists()
        assert "transfer:abort" in lab.host.events
    if failure == "late-proof":
        assert [action for action, _ in observed] == ["prepare", "receive", "proof"]


def test_changed_approved_pair_blocks_evidence_pull_and_preserves_runs(lab: Lab) -> None:
    manifest, archive = _transfer_pair(lab)
    session = lab.session(run_id="changed")
    _receive_transfer(lab, session)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    destination = "runs/registered-transfer"
    (lab.host_root / destination / TRANSFER_ARCHIVE).write_bytes(archive[:-1] + b"x")
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive[:-1] + b"x",
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
        "runs/runtime-result.json": b"preserve the report",
    }
    session.remote_dirty = True
    session.teardown()
    assert not session.pull_ok
    assert any(issue.startswith("evidence-pull:") for issue in session.issues)
    assert all("runs" not in args for cmd, args in lab.host.helper_calls if cmd == "scrub")
    assert "runs/runtime-result.json" in lab.host.remote_files


@pytest.mark.parametrize("limiting", ["stage", "work"])
def test_registered_transfer_commands_share_one_earlier_absolute_cutoff(
    lab: Lab, limiting: str
) -> None:
    manifest, _ = _transfer_pair(lab)
    lab.raw["session"]["stage_timeout_seconds"] = 3 if limiting == "stage" else 10
    if limiting == "work":
        lab.clock.sleep((480 - 20) * 60 - 3)
    session = lab.session(deadline=480, run_id="bounded-transfer")
    observed = _receive_transfer(lab, session, elapsed_per_command=0.75)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert observed == [("prepare", 3.0), ("receive", 2.25), ("proof", 1.5)]
    cutoff_values = [
        words[words.index("--cutoff-epoch") + 1]
        for command in lab.host.raw_commands
        if "image_correction.vast_transfer_stage" in command
        for words in [lab.host._words(command)]
    ]
    assert len(set(cutoff_values)) == 1


@pytest.mark.parametrize("outcome", ["fresh", "late-proof", "expired-before-proof", "tightened"])
def test_transfer_origin_proof_uses_bootstrap_python_and_the_original_cutoff(
    lab: Lab, outcome: str
) -> None:
    manifest, _ = _transfer_pair(lab)
    lab.raw["session"]["stage_timeout_seconds"] = 4
    session = lab.session(run_id="fresh-stage")
    observed = _receive_transfer(lab, session)
    original = session.rt.execute
    origin_calls: list[float] = []

    def execute(
        argv: Sequence[str], stdin: bytes | None, timeout: float
    ) -> tuple[int, bytes, bytes]:
        command = argv[-1]
        if "session-start" in command and "--verify" in command:
            words = lab.host._words(command)
            if words[0] != "python3":
                return 127, b"", b"the fresh host has no virtual environment"
            origin_calls.append(timeout)
            if outcome == "late-proof":
                lab.clock.sleep(timeout)
            if outcome == "tightened":
                lab.host.staged_elapsed = (session.deadline_minutes - 20) * 60 - 1
            if outcome == "fresh":
                lab.clock.sleep(2)
        result = original(argv, stdin, timeout)
        if outcome == "expired-before-proof" and "unpack_bundle.sh" in command:
            lab.clock.sleep(4)
        return result

    session.rt.execute = execute
    if outcome in {"late-proof", "expired-before-proof"}:
        with pytest.raises(VastHostError, match="operation deadline"):
            _stage(
                session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest)
            )
        assert origin_calls == ([] if outcome == "expired-before-proof" else [4.0])
        assert not observed
        assert not (session.evidence_dir / "stage-ledger.json").exists()
        return
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert origin_calls == [4.0]
    assert observed == [
        (action, 1.0 if outcome == "tightened" else 2.0)
        for action in ("prepare", "receive", "proof")
    ]


def test_registered_transfer_does_not_restart_the_snapshot_clock(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, _ = _transfer_pair(lab)
    lab.raw["session"]["stage_timeout_seconds"] = 4
    session = lab.session(run_id="snapshot-clock")
    observed = _receive_transfer(lab, session, elapsed_per_command=0.5)
    original = transfer.verified_snapshot

    @contextlib.contextmanager
    def elapsed_snapshot(*args: Any, **kwargs: Any) -> Iterator[transfer.TransferSnapshot]:
        with original(*args, **kwargs) as snapshot:
            lab.clock.sleep(1)
            yield snapshot

    monkeypatch.setattr(transfer, "verified_snapshot", elapsed_snapshot)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert observed == [("prepare", 3.0), ("receive", 2.5), ("proof", 2.0)]


def test_late_snapshot_cleanup_prevents_durable_local_acceptance(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="late-snapshot")
    observed = _receive_transfer(lab, session)
    original = transfer.verified_snapshot

    @contextlib.contextmanager
    def elapsed_cleanup(*args: Any, **kwargs: Any) -> Iterator[transfer.TransferSnapshot]:
        with original(*args, **kwargs) as snapshot:
            yield snapshot
        lab.clock.sleep(session.profile.session.stage_timeout_seconds)

    monkeypatch.setattr(transfer, "verified_snapshot", elapsed_cleanup)
    with pytest.raises(VastHostError):
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert [action for action, _ in observed] == ["prepare", "receive", "proof"]
    assert not (session.evidence_dir / "stage-ledger.json").exists()
    assert not session._local_transfer_approval_path().exists()


@pytest.mark.parametrize("approved", [False, True])
def test_unapproved_or_changed_evidence_listing_does_not_skip_the_archive(
    lab: Lab, approved: bool
) -> None:
    manifest, archive = _transfer_pair(lab)
    lab.raw["session"]["max_pull_file_bytes"] = 1024
    session = lab.session(run_id="untrusted-evidence")
    _receive_transfer(lab, session)
    if approved:
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    else:
        session.connect()
    destination = "runs/registered-transfer"
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive[:-1] if approved else archive,
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
        "runs/runtime-result.json": b"preserve the report",
    }
    with pytest.raises(
        VastHostError, match=r"too large|differs from the approved transfer receipt"
    ):
        session.pull_evidence()
    assert not (session.evidence_dir / "remote" / "runtime-result.json").exists()
    session.remote_dirty = True
    session.teardown()
    assert not session.pull_ok
    assert "runs/runtime-result.json" in lab.host.remote_files


@pytest.mark.parametrize("local_change", ["missing", "different-host", "different-manifest"])
def test_remote_receipt_alone_cannot_authorize_evidence_exclusion(
    lab: Lab, local_change: str
) -> None:
    manifest, archive = _transfer_pair(lab)
    session = lab.session(run_id="local-approval")
    _receive_transfer(lab, session)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    path = session._local_transfer_approval_path()
    if local_change == "missing":
        path.unlink()
    else:
        record = json.loads(path.read_bytes())
        if local_change == "different-host":
            record["host_key_fingerprint"] = "different key"
        else:
            record["receipt"]["manifest_sha256"] = "0" * 64
        path.write_text(json.dumps(record), encoding="utf-8")
    destination = "runs/registered-transfer"
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive,
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
        "runs/runtime-result.json": b"preserve the report",
    }
    with pytest.raises(VastHostError, match="lacks the matching local approval"):
        session.pull_evidence()
    assert not (session.evidence_dir / "remote" / "runtime-result.json").exists()


def test_existing_local_approval_is_never_replaced(lab: Lab) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="conflicting-approval", fingerprint=lab.host.host_key.fingerprint)
    expected = lab.root / session.profile.session.evidence_dir
    pinned = hashlib.sha256(lab.host.host_key.fingerprint.encode("ascii")).hexdigest()
    approval = expected / f"transfer-approval-{RENTAL_EPOCH}-{pinned}.json"
    approval.parent.mkdir(parents=True)
    approval.write_bytes(b"prior approval")
    _receive_transfer(lab, session)
    with pytest.raises(VastHostError, match="local transfer evidence"):
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert approval.read_bytes() == b"prior approval"
    assert not (session.evidence_dir / "stage-ledger.json").exists()


@pytest.mark.parametrize("boundary", ["ledger", "local-approval"])
def test_interrupted_local_evidence_link_rolls_back_both_owned_files(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    manifest, _ = _transfer_pair(lab)
    session = lab.session(run_id="interrupted-local")
    _receive_transfer(lab, session)
    original = os.link

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        original(source, dest, **kwargs)
        matches = (
            dest.name == "stage-ledger.json"
            if boundary == "ledger"
            else (dest.name.startswith("transfer-approval-"))
        )
        if dest.is_relative_to(lab.root) and matches:
            raise KeyboardInterrupt("synthetic local interruption")

    monkeypatch.setattr(transfer.os, "link", link)
    with pytest.raises(KeyboardInterrupt, match="synthetic local interruption"):
        _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    assert not (session.evidence_dir / "stage-ledger.json").exists()
    assert not session._local_transfer_approval_path().exists()


def test_local_approval_read_cannot_finish_after_evidence_cutoff(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, archive = _transfer_pair(lab)
    session = lab.session(run_id="late-local-approval")
    _receive_transfer(lab, session)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    destination = "runs/registered-transfer"
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive,
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
    }
    approval_path = session._local_transfer_approval_path()
    original = transfer._bounded_file

    def elapsed_read(path: Path, limit: int) -> bytes:
        result = original(path, limit)
        if path == approval_path:
            lab.clock.sleep(session._phase_deadline_at() - session.rt.monotonic())
        return result

    monkeypatch.setattr(transfer, "_bounded_file", elapsed_read)
    with pytest.raises(VastHostError):
        session.pull_evidence()
    assert not session.pull_ok


def test_evidence_transfer_proof_honors_the_configured_ssh_limit(lab: Lab) -> None:
    manifest, archive = _transfer_pair(lab)
    lab.raw["ssh"]["remote_command_timeout_seconds"] = 7
    session = lab.session(run_id="proof-timeout")
    observed = _receive_transfer(lab, session)
    _stage(session, _bundle(lab), transfer_dir=SOURCE, transfer_manifest_sha256=sha(manifest))
    destination = "runs/registered-transfer"
    lab.host.remote_files = {
        f"{destination}/{TRANSFER_ARCHIVE}": archive,
        f"{destination}/{TRANSFER_MANIFEST}": manifest,
    }
    assert session.pull_evidence() == 0
    assert observed[-1] == ("proof", 7.0)


@pytest.mark.parametrize(
    "section, field",
    [
        ("session", "max_pull_files"),
        ("session", "max_pull_file_bytes"),
        ("session", "stage_timeout_seconds"),
        ("ssh", "remote_command_timeout_seconds"),
    ],
)
def test_transfer_reused_profile_bounds_refuse_zero(lab: Lab, section: str, field: str) -> None:
    lab.raw[section][field] = 0
    with pytest.raises(VastHostError, match=field):
        vr.parse_remote_profile(lab.raw)


def test_sec_01_the_hf_token_travels_on_stdin_only_and_is_never_logged(lab: Lab) -> None:
    bundle = _bundle(lab)
    (lab.root / ".secrets" / "huggingface.token").write_text(HF_TOKEN + "\n", encoding="utf-8")
    session = lab.session(run_id="stage2")
    _stage(session, bundle, token_file=".secrets/huggingface.token")
    assert lab.host.unpack_stdin == [(HF_TOKEN + "\n").encode()]
    assert lab.host.unpack_words[-1] == "--hf-token-stdin"
    assert HF_TOKEN not in lab.all_text()
    assert HF_TOKEN not in json.dumps([argv for argv, _ in lab.host.calls])


def test_stage_redacts_the_token_when_the_remote_echoes_it(lab: Lab) -> None:
    bundle = _bundle(lab)
    (lab.root / ".secrets" / "huggingface.token").write_text(HF_TOKEN + "\n", encoding="utf-8")
    lab.host.exit_codes["unpack"] = 1
    lab.host.stderr_for["bash"] = f"bad token {HF_TOKEN}"
    session = lab.session(run_id="stage3")
    with pytest.raises(vr.VastRemoteError) as caught:
        _stage(session, bundle, token_file=".secrets/huggingface.token")
    assert HF_TOKEN not in str(caught.value) and "[redacted-service-key]" in str(caught.value)


@pytest.mark.parametrize(
    "override, message",
    [
        ({"branch": "-bad"}, "branch"),
        ({"branch": "a..b"}, "branch"),
        ({"branch": "a b"}, "branch"),
        ({"expect_commit": ""}, "expect-commit"),
        ({"expect_commit": "abc"}, "expect-commit"),
        ({"expect_commit": COMMIT.upper()}, "expect-commit"),
        ({"expect_commit": COMMIT + "0" * 5}, "expect-commit"),
        ({"bundle": ".tmp/vast-transfer/missing.bundle"}, "existing bundle"),
        ({"bundle": "../escape.bundle"}, "outside|relative|root|\\.\\."),
        ({"token_file": "configs/vast/l40s-host.json"}, "directly in .secrets"),
        ({"token_file": ".secrets/missing.token"}, "directly in .secrets"),
    ],
)
def test_stage_refuses_bad_arguments_before_any_ssh_command(
    lab: Lab, override: dict[str, Any], message: str
) -> None:
    bundle = _bundle(lab)
    session = lab.session(run_id="stage4")
    with pytest.raises((vr.VastRemoteError, VastHostError), match=message):
        _stage(session, bundle, **override)
    assert lab.host.calls == [] and lab.host.events == []


def test_art_04_stage_refuses_a_bundle_that_does_not_match_its_checksum_file(lab: Lab) -> None:
    bundle = _bundle(lab)
    (lab.root / bundle).write_bytes(b"tampered")
    with pytest.raises(vr.VastRemoteError, match=r"does not match its \.sha256"):
        _stage(lab.session(run_id="stage5"), bundle)
    sidecar = lab.root / (bundle + ".sha256")
    sidecar.unlink()
    with pytest.raises(vr.VastRemoteError, match=r"no \.sha256 file"):
        _stage(lab.session(run_id="stage5"), bundle)
    assert lab.host.calls == []


def test_stage_stops_when_the_remote_checksum_check_or_an_upload_fails(lab: Lab) -> None:
    bundle = _bundle(lab)
    lab.host.exit_codes["sha256sum-c"] = 1
    with pytest.raises(vr.VastRemoteError, match="checksum check failed"):
        _stage(lab.session(run_id="stage6"), bundle)
    assert "clone" not in lab.host.events and "unpack" not in lab.host.events


def test_stage_refuses_oversized_unportable_and_too_many_inputs(lab: Lab) -> None:
    bundle = _bundle(lab)
    src = lab.root / "inputs"
    src.mkdir()
    (src / "bad name.png").write_bytes(b"x")
    with pytest.raises(vr.VastRemoteError, match="plain portable name"):
        _stage(lab.session(run_id="stage7"), bundle, inputs_dir="inputs")
    (src / "bad name.png").unlink()
    (src / "ok.png").write_bytes(b"12345")
    lab.raw["session"]["max_pull_file_bytes"] = 4
    (lab.root / bundle).write_bytes(b"b")  # keep the bundle under the limit
    (lab.root / (bundle + ".sha256")).write_text(
        f"{hashlib.sha256(b'b').hexdigest()}  image-correction-r3.bundle\n", encoding="utf-8"
    )
    with pytest.raises(vr.VastRemoteError, match=r"exceeds session\.max_pull_file_bytes"):
        _stage(lab.session(run_id="stage8"), bundle, inputs_dir="inputs")
    lab.raw["session"]["max_pull_file_bytes"] = 100
    lab.raw["session"]["max_pull_files"] = 1
    (src / "second.png").write_bytes(b"y")
    with pytest.raises(vr.VastRemoteError, match=r"exceeds session\.max_pull_files"):
        _stage(lab.session(run_id="stage9"), bundle, inputs_dir="inputs")
    assert lab.host.calls == []


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks needs privileges on Windows")
def test_stage_refuses_a_linked_input(lab: Lab) -> None:
    bundle = _bundle(lab)
    src = lab.root / "inputs"
    src.mkdir()
    (lab.root / "outside.txt").write_text("x", encoding="utf-8")
    (src / "link.png").symlink_to(lab.root / "outside.txt")
    with pytest.raises(vr.VastRemoteError, match="links are not uploaded"):
        _stage(lab.session(run_id="stage10"), bundle, inputs_dir="inputs")


def test_stage_pins_the_host_key_before_uploading_and_refuses_a_wrong_one(lab: Lab) -> None:
    bundle = _bundle(lab)
    lab.host.keys_by_host[PROXY_HOST] = [_host_key(b"\x05" * 32)]
    with pytest.raises(vr.HostKeyMismatchError):
        _stage(lab.session(run_id="stage11"), bundle)
    assert lab.host.calls == []


# ---------------------------------------------------------------------------------------
# Process environment, helpers and the command line
# ---------------------------------------------------------------------------------------


def test_sec_03_ssh_children_do_not_inherit_provider_credentials_or_the_agent() -> None:
    env = {
        "PATH": "/bin",
        "HOME": "/home/u",
        "ANTHROPIC_API_KEY": "a",
        "anthropic_base_url": "b",
        "GEMINI_API_KEY": "c",
        "GOOGLE_API_KEY": "d",
        "OPENAI_API_KEY": "e",
        "VAST_API_KEY": "f",
        "HF_TOKEN": "g",
        "HUGGING_FACE_HUB_TOKEN": "h",
        "SSH_AUTH_SOCK": "/tmp/agent",
        "ssh_askpass": "x",
    }
    assert vs.child_env(env) == {"PATH": "/bin", "HOME": "/home/u"}


@settings(max_examples=120, deadline=None)
@given(
    names=st.lists(
        st.sampled_from(
            ["ANTHROPIC_X", "GEMINI_Y", "OPENAI_Z", "HF_HOME", "SSH_AUTH_SOCK", "PATH", "LANG"]
        ),
        max_size=7,
    ),
    suffix=st.text(alphabet="ABC_", max_size=3),
)
def test_property_no_foreign_name_survives_child_env(names: list[str], suffix: str) -> None:
    env = {name + suffix: "v" for name in names}
    cleaned = vs.child_env(env)
    for name in cleaned:
        assert not name.upper().startswith(vs._DROPPED_ENV_PREFIXES)
        assert name.upper() not in vs._DROPPED_ENV_NAMES


def test_local_env_forces_no_user_site_and_no_bytecode() -> None:
    env = vs.local_env({"PATH": "/bin", "PYTHONNOUSERSITE": "0"})
    assert env["PYTHONNOUSERSITE"] == "1" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["PATH"] == "/bin"


def test_default_executor_passes_stdin_scrubs_credentials_and_bounds_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-value")
    program = (
        "import os,sys;"
        "sys.stdout.write(sys.stdin.read()+'|'+os.environ.get('ANTHROPIC_API_KEY','none'))"
    )
    code, out, _ = vs.default_executor([sys.executable, "-c", program], b"abc", 30)
    assert (code, out) == (0, b"abc|none")
    code, out, _ = vs.default_executor([sys.executable, "-c", "print(1)"], None, 30)
    assert (code, out.strip()) == (0, b"1")
    with pytest.raises(vr.VastRemoteError, match="timed out"):
        vs.default_executor([sys.executable, "-c", "import time;time.sleep(30)"], None, 1)
    with pytest.raises(vr.VastRemoteError, match="could not be started"):
        vs.default_executor(["definitely-not-a-real-program-xyz"], None, 5)


def test_default_stream_executor_uses_file_stdin_and_an_owned_bounded_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "owned-dummy-value")
    payload = tmp_path / "synthetic.bin"
    payload.write_bytes(b"synthetic streams\x00\xff")
    program = (
        "import os,sys;"
        "assert sys.stdin.buffer.read()==b'synthetic streams\\x00\\xff';"
        "assert 'ANTHROPIC_API_KEY' not in os.environ"
    )
    with payload.open("rb") as source:
        assert vs.default_stream_executor([sys.executable, "-B", "-c", program], source, 30) == 0
    with (
        payload.open("rb") as source,
        pytest.raises(vr.VastRemoteError, match="timed out"),
    ):
        vs.default_stream_executor(
            [sys.executable, "-B", "-c", "import time; time.sleep(30)"], source, 0.5
        )
    with (
        payload.open("rb") as source,
        pytest.raises(vr.VastRemoteError, match="could not be started"),
    ):
        vs.default_stream_executor(["definitely-not-a-real-program-xyz"], source, 5)


def test_default_popen_logs_to_the_given_file_and_reports_a_missing_program(tmp_path: Path) -> None:
    log = tmp_path / "sub" / "child.log"
    proc = vs.default_popen([sys.executable, "-c", "print('hello')"], log, vs.local_env())
    assert proc.wait(timeout=30) == 0
    assert "hello" in log.read_text(encoding="utf-8")
    with pytest.raises(vr.VastRemoteError, match="could not be started"):
        vs.default_popen(["definitely-not-a-real-program-xyz"], log, {})


@settings(max_examples=150, deadline=None)
@given(run_id=st.text(max_size=60))
def test_property_run_ids_are_short_plain_names(run_id: str) -> None:
    try:
        accepted = vs.validate_run_id(run_id)
    except vr.VastRemoteError:
        return
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,47}", accepted)


def test_new_run_id_is_a_valid_timestamp() -> None:
    assert vs.validate_run_id(vs.new_run_id())


def _cli(args: list[str], root: Path) -> int:
    return vs.main(["--" + "x"][:0] + args)  # arguments carry their own --project-root


def test_cli_plan_prints_the_warm_pool_layout_offline(capsys: pytest.CaptureFixture[str]) -> None:
    assert vs.main(["plan", "--project-root", str(ROOT)]) == 0
    out = capsys.readouterr().out
    assert "label vast-l40s; one diffusion service at a time" in out
    assert "idle timeout 600 s" in out
    assert "service sglang [diffusion]: 127.0.0.1:" in out and "weights gguf/bf16" in out
    assert "service vlm [resident]: 127.0.0.1:18080 -> remote proxy 30021" in out
    for step in HAPPY_STEPS:
        assert f"step {step}:" in out
    assert "step references-10: reference sglang x10" in out
    assert "unsupported sam3:" in out and "unsupported sdxl-editor:" in out
    assert "recommended session 360 min; hard maximum 480 min" in out


def _run_arguments(lab: Lab, *extra: str) -> list[str]:
    return [
        "run",
        "--confirm-live",
        "--project-root",
        str(lab.root),
        "--identity-file",
        ".secrets/vast-ssh-key",
        "--deadline-minutes",
        "60",
        *extra,
    ]


@pytest.mark.parametrize(
    "extra, message",
    [
        ([], "at least one SSH endpoint"),
        (["--host", HOST, "--port", "22", "--user", "root"], "both the direct and the proxy"),
        (["--host", HOST, "--port", "22"], "given together"),
        (["--proxy-host", PROXY_HOST], "given together"),
        (
            ["--proxy-host", "bad host", "--proxy-port", "22", "--proxy-user", "root"],
            "host",
        ),
        (["--proxy-host", "ssh7.vast.ai", "--proxy-port", "0", "--proxy-user", "root"], "port"),
    ],
)
def test_u1_u2_cli_endpoints_need_both_paths_or_a_fingerprint_and_are_validated(
    capsys: pytest.CaptureFixture[str], lab: Lab, extra: list[str], message: str
) -> None:
    copy_tracked_tree(ROOT, lab.root, "configs/vast")
    assert vs.main(_run_arguments(lab, *extra)) == 2
    assert re.search(message, capsys.readouterr().err)
    assert lab.host.calls == [] and lab.host.tunnels == []


def test_u1_cli_builds_the_connection_from_both_console_forms(lab: Lab) -> None:
    parser = vs.build_parser()
    args = parser.parse_args(
        _run_arguments(
            lab,
            "--host",
            HOST,
            "--port",
            str(SSH_PORT),
            "--user",
            "root",
            "--proxy-host",
            PROXY_HOST,
            "--proxy-port",
            str(PROXY_PORT),
            "--proxy-user",
            "root",
        )
    )
    connection = vs._connection(args, lab.root)
    assert connection.endpoints == (DIRECT, PROXY) and connection.fingerprint is None
    only_proxy = parser.parse_args(
        _run_arguments(
            lab,
            "--proxy-host",
            PROXY_HOST,
            "--proxy-port",
            str(PROXY_PORT),
            "--proxy-user",
            "root",
            "--host-key-fingerprint",
            lab.host.host_key.fingerprint,
        )
    )
    single = vs._connection(only_proxy, lab.root)
    assert single.endpoints == (PROXY,) and single.fingerprint == lab.host.host_key.fingerprint


def test_cli_run_and_stage_need_confirm_live_and_a_mandatory_deadline(
    capsys: pytest.CaptureFixture[str], lab: Lab
) -> None:
    base = [
        "--project-root",
        str(lab.root),
        "--host",
        HOST,
        "--port",
        "22",
        "--user",
        "root",
        "--identity-file",
        ".secrets/vast-ssh-key",
        "--host-key-fingerprint",
        lab.host.host_key.fingerprint,
    ]
    assert vs.main(["run", *base, "--deadline-minutes", "60"]) == 2
    assert "pass --confirm-live" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exit_info:
        vs.main(["run", *base, "--confirm-live"])
    assert exit_info.value.code == 2, "LIF-03: --deadline-minutes has no default"
    assert (
        vs.main(
            [
                "stage",
                *base,
                "--bundle",
                "x",
                "--branch",
                "b",
                "--expect-commit",
                COMMIT,
            ]
        )
        == 2
    )
    assert "pass --confirm-live" in capsys.readouterr().err


def test_cli_stage_passes_explicit_transfer_approval_to_the_session(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, _ = _transfer_pair(lab)
    (lab.root / "configs/vast/l40s-remote.json").write_text(json.dumps(lab.raw), encoding="utf-8")
    approved = sha(manifest)
    calls: list[dict[str, Any]] = []

    def record_stage(session: vs.VastSession, **arguments: Any) -> None:
        assert session._rental_start_epoch == RENTAL_EPOCH
        calls.append(arguments)

    # Replace the action completely before passing the confirmation flag.
    monkeypatch.setattr(vs.VastSession, "stage", record_stage)
    args = [
        "stage",
        "--project-root",
        str(lab.root),
        "--host",
        HOST,
        "--port",
        "22",
        "--user",
        "root",
        "--identity-file",
        ".secrets/vast-ssh-key",
        "--host-key-fingerprint",
        lab.host.host_key.fingerprint,
        "--bundle",
        _bundle(lab),
        "--branch",
        "r3-vast-b",
        "--expect-commit",
        COMMIT,
        "--rental-start-epoch",
        RENTAL_EPOCH,
        "--transfer-dir",
        SOURCE,
        "--transfer-manifest-sha256",
        approved,
    ]
    assert vs.main(args) == 2
    assert not calls
    assert vs.main([*args, "--confirm-live"]) == 0
    assert len(calls) == 1
    assert calls[0]["transfer_dir"] == SOURCE
    assert calls[0]["transfer_manifest_sha256"] == approved
    assert not lab.host.events


@pytest.mark.parametrize(
    "override, message",
    [
        (["--deadline-minutes", "99999"], "deadline"),
        (["--deadline-minutes", "0"], "deadline"),
        (["--host", "-oProxyCommand=x"], "host"),
        (["--host-key-fingerprint", "SHA256:short"], "fingerprint"),
        (["--user", "Root"], "account"),
        (["--identity-file", "configs/vast/l40s-remote.json"], "directly in .secrets"),
        (["--identity-file", ".secrets/missing-key"], "existing file"),
        (["--run-id", "bad id"], "run id"),
    ],
)
def test_cli_run_validates_every_run_time_argument_before_connecting(
    capsys: pytest.CaptureFixture[str], lab: Lab, override: list[str], message: str
) -> None:
    arguments = {
        "--project-root": str(lab.root),
        "--host": HOST,
        "--port": "22",
        "--user": "root",
        "--identity-file": ".secrets/vast-ssh-key",
        "--host-key-fingerprint": lab.host.host_key.fingerprint,
        "--deadline-minutes": "60",
    }
    copy_tracked_tree(ROOT, lab.root, "configs/vast")
    arguments[override[0]] = override[1]
    # The "=" form lets a value that starts with a dash reach the validator.
    argv = ["run", "--confirm-live"] + [f"{name}={value}" for name, value in arguments.items()]
    assert vs.main(argv) == 2
    assert re.search(message, capsys.readouterr().err)


def test_project_relative_accepts_inside_paths_and_refuses_outside_ones(tmp_path: Path) -> None:
    root = (tmp_path / "proj").resolve()
    root.mkdir()
    inside = root / "a" / "b.txt"
    assert vs._project_relative(root, str(inside)) == "a/b.txt"
    assert vs._project_relative(root, "a/b.txt") == "a/b.txt"
    with pytest.raises(vr.VastRemoteError, match="outside the project root"):
        vs._project_relative(root, str(tmp_path.resolve() / "elsewhere.txt"))


def test_cli_render_profile_writes_the_tunnel_profile_inside_the_root(
    capsys: pytest.CaptureFixture[str], lab: Lab
) -> None:
    copy_tracked_tree(ROOT, lab.root, "configs/vast")
    assert vs.main(["render-profile", "--project-root", str(lab.root)]) == 0
    target = lab.root / "configs/evaluation/vast-l40s-remote.local.yaml"
    assert target.is_file() and b"\r\n" not in target.read_bytes()
    assert "wrote configs/evaluation/vast-l40s-remote.local.yaml" in capsys.readouterr().out
    # Evidence belongs to the qualified mode only: an unqualified profile refuses it.
    assert vs.main(["render-profile", "--project-root", str(lab.root), "--evidence-path", "x"]) == 2


def test_the_rendered_profile_is_accepted_by_the_runtime_settings_loader(
    project_tmp: Path,
) -> None:
    from image_correction.config import load_runtime_settings

    profile = vr.load_remote_profile(ROOT, "configs/vast/l40s-remote.json")
    base = (ROOT / profile.local_profile.base_config).read_text(encoding="utf-8")
    vision = (ROOT / profile.local_profile.vision_config).read_text(encoding="utf-8")
    text = vr.render_local_profile(profile, base, vision)
    scratch = project_tmp / "configs" / "evaluation" / "vast-local.yaml"
    scratch.parent.mkdir(parents=True)
    scratch.write_text(text, encoding="utf-8", newline="\n")
    resolved = load_runtime_settings(scratch, project_tmp)
    assert resolved.settings.vision.base_url == "http://127.0.0.1:18080/v1"


# ---------------------------------------------------------------------------------------
# Attempt 2: credential check on a cloned host (F1), interrupts (F3), reconnect race (F4)
# ---------------------------------------------------------------------------------------


def _connect_error(lab: Lab, result: vs.SessionResult) -> str:
    return str(lab.report(result)["connect_error"])


def test_fake_host_environment_does_not_clear_native_settings(lab: Lab) -> None:
    with mock.patch.object(os, "unsetenv", side_effect=AssertionError("unexpected unsetenv")):
        code, _ = lab.host._real_foreign_credentials(["--project-root", "."])
    assert code == 0


def test_f1_the_real_credential_check_accepts_a_cloned_host_with_its_tracked_placeholder(
    lab: Lab,
) -> None:
    assert lab.placeholder.is_file()
    result = lab.session().run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    assert [report["status"] for report in lab.host.credential_reports] == ["ok"]


def _tamper_text(lab: Lab) -> None:
    lab.placeholder.write_text(PLACEHOLDER_TEXT + "ANTHROPIC_API_KEY=sk-dummy\n", encoding="utf-8")


def _unlisted_note(lab: Lab) -> None:
    (lab.host_root / ".secrets" / "notes.md").write_text(PLACEHOLDER_TEXT, encoding="utf-8")


def _real_looking_key(lab: Lab) -> None:
    (lab.host_root / ".secrets" / "anthropic.api-key").write_text("sk-dummy\n", encoding="utf-8")


def _no_manifest(lab: Lab) -> None:
    (lab.host_root / "MANIFEST.json").unlink()


def _manifest_hash_of_another_file(lab: Lab) -> None:
    manifest = lab.host_root / "MANIFEST.json"
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document["files"][0]["sha256"] = hashlib.sha256(b"another file").hexdigest()
    manifest.write_text(json.dumps(document), encoding="utf-8")


def _placeholder_is_a_directory(lab: Lab) -> None:
    lab.placeholder.unlink()
    lab.placeholder.mkdir()


@pytest.mark.parametrize(
    "tamper, kind",
    [
        (_tamper_text, "secret_placeholder_modified"),
        (_unlisted_note, "secret_file"),
        (_real_looking_key, "secret_file"),
        (_no_manifest, "secret_file"),
        (_manifest_hash_of_another_file, "secret_placeholder_modified"),
        (_placeholder_is_a_directory, "secret_not_regular"),
    ],
)
def test_f1_only_the_manifest_listed_placeholder_is_tolerated_never_a_name_alone(
    lab: Lab, tamper: Callable[[Lab], None], kind: str
) -> None:
    tamper(lab)
    result = lab.session().run()
    assert result.exit_code == 3 and "credential check" in _connect_error(lab, result)
    assert [item["kind"] for item in lab.host.credential_reports[0]["findings"]] == [kind]
    assert lab.host.pushed == {} and lab.host.tunnels == []


def test_f2_the_connect_check_expects_exactly_the_profile_keys_and_refuses_any_other(
    lab: Lab,
) -> None:
    (lab.host_root / ".secrets" / "third-service.api-key").write_text("x\n", encoding="utf-8")
    result = lab.session().run()
    assert result.exit_code == 3
    findings = lab.host.credential_reports[0]["findings"]
    assert findings == [{"kind": "secret_file", "name": "third-service.api-key"}]
    assert lab.host.pushed == {}


def _report_file(lab: Lab, run_id: str = "t1") -> dict[str, Any]:
    text = (lab.root / "runs" / "vast-remote" / run_id / "report.json").read_text(encoding="utf-8")
    report: dict[str, Any] = json.loads(text)
    return report


def _destroy_lines(lab: Lab) -> int:
    return sum("DESTROY THE VAST INSTANCE" in line for line in lab.logs)


def _host_secret_names(lab: Lab) -> list[str]:
    return sorted(path.name for path in (lab.host_root / ".secrets").iterdir())


def test_f3_ctrl_c_while_the_tunnel_opens_still_cleans_up_and_a_rerun_is_not_blocked(
    lab: Lab,
) -> None:
    session = lab.session()
    original = lab.host.popen

    def interrupt(argv: Sequence[str], log_path: Path, env: Any) -> FakeProc:
        if Path(argv[0]).name == "ssh":
            raise KeyboardInterrupt
        return original(argv, log_path, env)

    session.rt.popen = interrupt
    with pytest.raises(KeyboardInterrupt):
        session.run()
    assert _key_files(lab) == [], "the local session keys must be deleted"
    assert _host_secret_names(lab) == ["README.md"], "the host keys must be scrubbed"
    assert "scrub" in lab.host.events
    assert _destroy_lines(lab) == 1
    report = _report_file(lab)
    assert report["interrupted"] is True and report["exit_code"] == 4
    assert {item["outcome"] for item in report["steps"]} == {"not_run"}
    again = lab.session(run_id="t2").run()
    assert again.exit_code == 0, (again.issues, [(r.step_id, r.reason) for r in again.steps])


def test_f3_ctrl_c_before_the_session_reached_the_host_leaves_nothing_and_prints_the_line(
    lab: Lab,
) -> None:
    def interrupt() -> None:
        raise KeyboardInterrupt

    lab.host.on_command["preflight"] = interrupt
    with pytest.raises(KeyboardInterrupt):
        lab.session().run()
    assert _key_files(lab) == [] and lab.host.pushed == {}
    assert _destroy_lines(lab) == 1


def test_f3_ctrl_c_during_a_step_stops_the_services_and_marks_the_step_interrupted(
    lab: Lab,
) -> None:
    def interrupt() -> None:
        raise KeyboardInterrupt

    lab.host.on_command["probe-references"] = interrupt
    session = lab.session()
    with pytest.raises(KeyboardInterrupt):
        session.run()
    outcomes = {item["id"]: item for item in _report_file(lab)["steps"]}
    assert outcomes["sglang-solo"]["outcome"] == "passed"
    assert outcomes["references-2"]["outcome"] == "failed"
    assert "interrupted" in outcomes["references-2"]["reason"]
    assert outcomes["references-4"]["outcome"] == "not_run"
    assert "stop-file:sglang" in lab.host.events
    assert _key_files(lab) == [] and _host_secret_names(lab) == ["README.md"]
    assert lab.host.tunnels[0][1].terminated
    assert _destroy_lines(lab) == 1


def test_f3_ctrl_c_inside_teardown_does_not_skip_the_tunnel_stop_or_the_key_deletion(
    lab: Lab,
) -> None:
    session = lab.session()
    original = session.teardown

    def interrupt() -> None:
        raise KeyboardInterrupt

    def teardown_with_ctrl_c() -> None:
        lab.host.on_command["scrub"] = interrupt
        original()

    session.teardown = teardown_with_ctrl_c  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        session.run()
    assert lab.host.tunnels[0][1].terminated
    assert _key_files(lab) == []
    assert any(issue.startswith("remote-scrub: interrupted") for issue in session.issues)
    assert _destroy_lines(lab) == 1


def test_f3_an_unexpected_exception_while_connecting_is_reported_and_cleaned_up(lab: Lab) -> None:
    def crash() -> None:
        raise RuntimeError("unexpected failure in the double")

    lab.host.on_command["session-start"] = crash
    result = lab.session().run()
    assert result.exit_code == 3
    assert "unexpected RuntimeError" in _connect_error(lab, result)
    assert _key_files(lab) == [] and _destroy_lines(lab) == 1
    assert "scrub" not in lab.host.events, "a failed read-only verification changed no remote state"


def test_f3_a_session_that_is_interrupted_twice_still_prints_the_destroy_line_once(
    lab: Lab,
) -> None:
    def interrupt() -> None:
        raise KeyboardInterrupt

    lab.host.on_command["preflight"] = interrupt
    lab.host.on_command["scrub"] = interrupt
    session = lab.session()
    with pytest.raises(KeyboardInterrupt):
        session.run()
    assert _destroy_lines(lab) == 1 and session.destroy_printed
    assert _key_files(lab) == []


def test_f3_the_destroy_line_is_printed_even_when_the_report_cannot_be_written(lab: Lab) -> None:
    session = lab.session()

    def broken_finish(connect_error: str) -> Any:
        raise OSError("the evidence directory is not writable")

    session.finish = broken_finish  # type: ignore[method-assign]
    with pytest.raises(OSError, match="not writable"):
        session.run()
    assert _destroy_lines(lab) == 1
    assert _key_files(lab) == []


STALE_KEY = ".secrets/qwen-service.api-key"


def test_f3_a_stale_key_file_is_refused_unless_the_operator_asks_to_discard_it(lab: Lab) -> None:
    stale = lab.root / STALE_KEY
    stale.write_text("left-by-an-aborted-run\n", encoding="utf-8")
    refused = lab.session().run()
    assert refused.exit_code == 3 and "--discard-stale-keys" in _connect_error(lab, refused)
    assert stale.read_text(encoding="utf-8") == "left-by-an-aborted-run\n"
    assert lab.host.pushed == {} and lab.host.calls == []
    assert lab.report(refused)["stale_keys_discarded"] == []
    again = lab.session(run_id="t2", discard_stale_keys=True)
    result = again.run()
    assert result.exit_code == 0, (result.issues, [(r.step_id, r.reason) for r in result.steps])
    assert _report_file(lab, "t2")["stale_keys_discarded"] == [STALE_KEY]
    assert _key_files(lab) == []
    assert any("discarded" in line and STALE_KEY in line for line in lab.logs)
    assert "left-by-an-aborted-run" not in lab.all_text()


def test_f3_discarding_never_follows_or_removes_anything_but_a_regular_key_file(lab: Lab) -> None:
    target = lab.root / STALE_KEY
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    result = lab.session(discard_stale_keys=True).run()
    assert result.exit_code == 3 and "is not a plain file" in _connect_error(lab, result)
    assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert lab.host.pushed == {} and lab.host.calls == []


def test_f3_the_cli_flag_reaches_the_session_and_ctrl_c_exits_with_the_interrupt_status(
    capsys: pytest.CaptureFixture[str], lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []
    profile = "configs/vast/l40s-remote.json"
    shutil.copyfile(ROOT / profile, lab.root / profile)

    class Recorder:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            seen.append(kwargs)

        def run(self) -> vs.SessionResult:
            raise KeyboardInterrupt

    monkeypatch.setattr(vs, "VastSession", Recorder)
    arguments = _run_arguments(
        lab, "--host", HOST, "--port", "22", "--user", "root", "--host-key-fingerprint"
    )
    arguments.append(lab.host.host_key.fingerprint)
    assert vs.main(arguments) == vs.EXIT_INTERRUPTED == 130
    assert seen[-1]["discard_stale_keys"] is False
    assert "cleanup ran" in capsys.readouterr().err
    assert vs.main([*arguments, "--discard-stale-keys"]) == 130
    assert seen[-1]["discard_stale_keys"] is True


def _slow_supervisor() -> tuple[
    vs.TunnelSupervisor, list[FakeProc], threading.Event, threading.Event
]:
    entered, release = threading.Event(), threading.Event()
    state = {"verifies": 0}

    def verify() -> None:
        state["verifies"] += 1
        if state["verifies"] >= 1:
            entered.set()
            assert release.wait(20), "the test never released the verify"

    procs = [FakeProc(), FakeProc(), FakeProc()]
    supervisor, _clock, _sleeps = _supervisor(procs, verify=verify)
    return supervisor, procs, entered, release


def test_f4_a_reconnect_in_flight_cannot_spawn_after_the_supervisor_is_closed() -> None:
    supervisor, procs, entered, release = _slow_supervisor()
    supervisor.start()
    assert len(procs) == 2
    supervisor._process.exit_code = 255  # the tunnel is lost
    failures: list[BaseException] = []

    def reconnect() -> None:
        try:
            supervisor.reconnect()
        except BaseException as error:  # the thread reports to the test
            failures.append(error)

    worker = threading.Thread(target=reconnect)
    worker.start()
    assert entered.wait(20)
    supervisor.stop()
    release.set()
    worker.join(20)
    assert not worker.is_alive()
    assert len(procs) == 2, "no ssh child may be started once the supervisor is closed"
    assert supervisor.closed and not supervisor.alive()
    assert failures and isinstance(failures[0], vr.VastRemoteError)


def test_f4_a_closed_supervisor_refuses_every_later_reconnect_and_start() -> None:
    supervisor, procs, _entered, release = _slow_supervisor()
    release.set()
    supervisor.start()
    supervisor.close()
    supervisor.close()
    with pytest.raises(vr.VastRemoteError, match="closed"):
        supervisor.reconnect()
    with pytest.raises(vr.VastRemoteError, match="closed"):
        supervisor.start()
    assert len(procs) == 2


def test_f4_a_halted_watchdog_never_reconnects_and_never_trips_on_a_late_failure() -> None:
    supervisor, procs, entered, release = _slow_supervisor()
    supervisor.start()
    supervisor._process.exit_code = 255
    dog = vs.Watchdog(
        supervisor,
        deadline_at=10_000.0,
        poll_seconds=30.0,
        on_reconnected=lambda: None,
        monotonic=lambda: 0.0,
    )
    ticker = threading.Thread(target=dog.tick)
    ticker.start()
    assert entered.wait(20)
    dog.request_halt()
    supervisor.close()
    release.set()
    ticker.join(20)
    assert not ticker.is_alive()
    assert len(procs) == 2 and not dog.abort.is_set()
    dog.tick()  # a tick after the halt does nothing at all
    assert len(procs) == 2 and not dog.abort.is_set()


def test_f4_teardown_closes_the_supervisor_before_it_waits_for_the_watchdog(lab: Lab) -> None:
    session = lab.session()
    order: list[str] = []

    def hook() -> None:
        if session.watchdog is None or order:
            return
        dog, supervisor = session.watchdog, session.supervisor
        assert supervisor is not None
        halt, close = dog.halt, supervisor.close

        def recorded_halt() -> None:
            order.append(f"halt(closed={supervisor.closed})")
            halt()

        def recorded_close() -> None:
            order.append("close")
            close()

        dog.halt = recorded_halt  # type: ignore[method-assign]
        supervisor.close = recorded_close  # type: ignore[method-assign]

    lab.host.on_command["gpu-free"] = hook
    result = session.run()
    assert result.exit_code == 0
    assert order[:2] == ["close", "halt(closed=True)"], order


def test_p31_an_empty_owned_pid_set_falls_back_to_the_memory_delta(lab: Lab) -> None:
    session = lab.session()
    session.connect()
    try:
        session.pre_start["sglang"] = (1000, frozenset())
        session.holder_pids["vlm"] = 1  # a resident stays, so the partial check applies
        session.sample_gpu = lambda: (20000, frozenset({7}))  # type: ignore[method-assign]
        session._wait_pids_gone("sglang", frozenset(), 1000)
        assert any("memory did not return" in issue for issue in session.issues)
        session.issues.clear()
        headroom = session.host.vram.headroom_mib
        within = 1000 + headroom
        session.sample_gpu = lambda: (within, frozenset({7}))  # type: ignore[method-assign]
        session._wait_pids_gone("sglang", frozenset(), 1000)
        assert session.issues == []
        session._wait_pids_gone("sglang", frozenset(), None)
        assert any("not recorded" in issue for issue in session.issues)
    finally:
        session.holder_pids.clear()
        session.teardown()

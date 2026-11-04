"""CPU tests of the external knowledge embedding probe producer (R-254, R-255, R-258).

The embedding service here is a labelled in-process loopback HTTP double: it proves the
client, policy selection, evidence writing and the consumer's acceptance, never live model
behaviour or retrieval quality. The credential is a test-owned dummy in a throwaway root.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.cli as cli_module
import image_correction.external_embedding_probe as probe_module
from image_correction.cli import main
from image_correction.config import load_service_settings
from image_correction.external_embedding_probe import (
    EVIDENCE_FILENAME,
    run_external_embedding_probe,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
    load_external_embedding_capability_evidence,
    verify_external_embedding_capability_evidence,
)
from image_correction.openai_embeddings import (
    EmbeddingProbeEvidence,
    EmbeddingRoleProbeEvidence,
)
from image_correction.secrets import SecretLoader
from tests.support.embedding_service_profile import ENGINE_SOURCE_PROFILE
from tests.support.tracked_configs import copy_tracked_tree

KEY = "test-owned-dummy-embedding-key-" + "k" * 16
QUERY_KIND, DOCUMENT_KIND = "query-v1", "document-v1"
KIND_HEADER = "X-Image-Correction-Input-Kind"
# Decision 560 moved the shipped example to Qwen3-VL-Embedding-2B, whose prompts are server-owned
# only; these probe tests exercise both policies, and the client-owned one exists for the text
# family alone, so the profile they write keeps the Qwen3-Embedding-0.6B binding.
TEXT_BINDING = {
    "family": "qwen3_embedding",
    "model": "Qwen/Qwen3-Embedding-0.6B",
    "backend_revision": "qwen3-embedding-service-2026-09-19",
}
SERVER_POLICY = {
    "backend_extension_policy": "input_kind_header_v1",
    "prompt_owner": "server",
    "instruction": None,
}
# The plain client-owned policy the shipped example had before decision 426 made it server-owned.
CLIENT_POLICY = {
    "backend_extension_policy": "forbid",
    "prompt_owner": "client",
    "instruction": (
        "Given an image-correction requirement, retrieve applicable authoritative reference "
        "evidence."
    ),
}
OUTPUT = "runs/probe-evidence"


@pytest.fixture(autouse=True)
def test_owned_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never inspect a host ACL or the interpreter prefix; the dummy files are test-owned."""

    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    if os.name == "nt":
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(
                lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000", "S-1-5-21-1000")
            ),
        )


class Double:
    """Labelled embedding service double; the knobs make it misbehave in one way each."""

    def __init__(
        self,
        *,
        model: str | None = None,
        dimensions: int | None = None,
        echo_role: bool = True,
        same_vectors: bool = False,
    ) -> None:
        self.model = model
        self.dimensions = dimensions
        self.echo_role = echo_role
        self.same_vectors = same_vectors
        self.requests: list[dict[str, Any]] = []

    def reply(self, payload: dict[str, Any], kind: str | None) -> dict[str, Any]:
        inputs = payload["input"] if isinstance(payload["input"], list) else [payload["input"]]
        size = self.dimensions or int(payload["dimensions"])
        lead = 2.0 if kind == DOCUMENT_KIND and not self.same_vectors else 1.0
        return {
            "object": "list",
            "model": self.model or payload["model"],
            "data": [
                {
                    "object": "embedding",
                    "index": index,
                    "embedding": [lead, float(index)] + [0.25] * (size - 2),
                }
                for index, _ in enumerate(inputs)
            ],
            "usage": {"prompt_tokens": len(inputs), "total_tokens": len(inputs)},
        }


@contextlib.contextmanager
def serving(double: Double) -> Iterator[int]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/v1/embeddings":
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers.get("content-length", "0"))))
            kind = self.headers.get(KIND_HEADER)
            double.requests.append(
                {
                    "kind": kind,
                    "inputs": payload["input"],
                    "authorized": self.headers.get("authorization") == "Bearer " + KEY,
                }
            )
            body = json.dumps(double.reply(payload, kind)).encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            if kind is not None and double.echo_role:
                self.send_header(KIND_HEADER, kind)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *args: object) -> None:
            del args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


@dataclass
class Project:
    root: Path
    port: int
    double: Double

    def profile(self, name: str = "probe.yaml", /, **embedding: Any) -> str:
        """Write the external example with a loopback endpoint; ``embedding`` overrides it.

        The default policy is the plain client-owned one (``CLIENT_POLICY``); pass
        ``**SERVER_POLICY`` for the role-header policy.
        """

        source = Path(__file__).resolve().parents[2] / "configs" / "external-knowledge.example.yaml"
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
        raw["knowledge"]["embedding"].update(
            {
                "endpoints": [{"url": f"http://127.0.0.1:{self.port}/v1"}],
                **TEXT_BINDING,
                **CLIENT_POLICY,
                **embedding,
            }
        )
        relative = f"configs/{name}"
        (self.root / relative).write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        return relative

    def run(self, config: str, *extra: str, output: str = OUTPUT, text: str = "alpha") -> int:
        arguments = ["embedding-probe", "--project-root", str(self.root), "--config", config]
        return main([*arguments, "--output-dir", output, "--probe-text", text, *extra])

    def resolved(self, config: str) -> Any:
        return load_service_settings(config, self.root, "knowledge")


@contextlib.contextmanager
def project(project_tmp: Path, name: str, double: Double | None = None) -> Iterator[Project]:
    root = project_tmp / name
    copy_tracked_tree(Path(__file__).resolve().parents[2], root)
    (root / ".secrets").mkdir(parents=True)
    key_file = root / ".secrets" / "embedding-service.api-key"
    key_file.write_bytes(KEY.encode("utf-8"))
    if os.name == "posix":
        key_file.chmod(0o600)
    (root / "runs").mkdir()
    served = double or Double()
    with serving(served) as port:
        yield Project(root, port, served)


def passed(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    out = capsys.readouterr().out
    assert KEY not in out
    payload: dict[str, Any] = json.loads(out)
    assert payload["status"] == "passed", payload
    return payload


def rebind(project_: Project, config: str, payload: dict[str, Any]) -> str:
    """What the window worker does after the probe: point the profile at path and digest."""

    raw = yaml.safe_load((project_.root / config).read_text(encoding="utf-8"))
    raw["knowledge"]["embedding"].update(
        capability_evidence_path="./" + payload["evidence_path"],
        capability_evidence_sha256=payload["sha256"],
    )
    rebound = "configs/rebound.yaml"
    (project_.root / rebound).write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return rebound


def consumer(project_: Project, config: str) -> Any:
    """Load the evidence exactly as ``knowledge-serve`` does, from the rebound profile."""

    runtime = assemble_knowledge_runtime_settings(project_.resolved(config))
    assert runtime.external_embedding is not None
    return runtime.external_embedding, load_external_embedding_capability_evidence(
        runtime.external_embedding
    )


def test_the_forbid_policy_writes_evidence_the_consumer_accepts(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "forbid") as work:
        config = work.profile()
        # The profile can be assembled before the evidence exists; the consumer refuses it.
        missing = assemble_knowledge_runtime_settings(work.resolved(config)).external_embedding
        assert missing is not None and not missing.capability_evidence_path.exists()
        with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be read"):
            load_external_embedding_capability_evidence(missing)

        assert work.run(config, "--confirm-live") == 0
        payload = passed(capsys)

        written = (work.root / payload["evidence_path"]).read_bytes()
        assert payload["evidence_path"] == f"{OUTPUT}/{EVIDENCE_FILENAME}"
        assert payload["sha256"] == hashlib.sha256(written).hexdigest()
        assert payload["backend_extension_policy"] == "forbid"
        assert [(item["kind"], item["authorized"]) for item in work.double.requests] == [
            (None, True)
        ]
        _external, evidence = consumer(work, rebind(work, config, payload))
        assert isinstance(evidence, EmbeddingProbeEvidence)
        assert evidence.observed_batch_size == 1 and evidence.dimensions == 1024


def test_the_role_policy_writes_role_evidence_the_consumer_accepts(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "roles") as work:
        config = work.profile(**SERVER_POLICY)
        assert work.run(config, "--confirm-live") == 0
        payload = passed(capsys)

        assert payload["probe_revision"] == "openai_embeddings_role_probe_v1"
        assert [item["kind"] for item in work.double.requests] == [QUERY_KIND, DOCUMENT_KIND]
        _external, evidence = consumer(work, rebind(work, config, payload))
        assert isinstance(evidence, EmbeddingRoleProbeEvidence)


def test_plain_evidence_never_qualifies_the_role_policy(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "mixed") as work:
        assert work.run(work.profile(), "--confirm-live") == 0
        payload = passed(capsys)
        server_config = work.profile("server.yaml", **SERVER_POLICY)
        with pytest.raises(KnowledgeRuntimeConfigurationError, match="extension policy"):
            consumer(work, rebind(work, server_config, payload))


@pytest.mark.parametrize(
    ("extra", "output", "text", "reason"),
    [
        pytest.param((), OUTPUT, "alpha", "embedding_probe_setup", id="no-confirm"),
        pytest.param(
            ("--confirm-live",), "configs/probe-out", "alpha", "probe_output_invalid", id="configs"
        ),
        pytest.param(
            ("--confirm-live",), "runs/../configs/x", "alpha", "probe_output_invalid", id="dotdot"
        ),
        # The runs directory itself exists, so it is refused as an existing directory.
        pytest.param(("--confirm-live",), "runs", "alpha", "probe_output_exists", id="runs-root"),
        pytest.param(("--confirm-live",), OUTPUT, "", "probe_text_invalid", id="empty"),
        pytest.param(("--confirm-live",), OUTPUT, "   ", "probe_text_invalid", id="blank"),
        pytest.param(("--confirm-live",), OUTPUT, "a\x00b", "probe_text_invalid", id="nul"),
        pytest.param(("--confirm-live",), OUTPUT, "x" * 40_000, "probe_text_invalid", id="long"),
    ],
)
def test_invalid_operator_input_is_refused_before_any_request(
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    extra: tuple[str, ...],
    output: str,
    text: str,
    reason: str,
) -> None:
    with project(project_tmp, "refused") as work:
        assert work.run(work.profile(), *extra, output=output, text=text) == 2
        assert json.loads(capsys.readouterr().out)["reason"] == reason
        assert work.double.requests == []
        assert not (work.root / OUTPUT).exists()


def test_a_missing_probe_text_or_config_is_an_argument_error(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "arguments") as work:
        base = ["embedding-probe", "--project-root", str(work.root), "--output-dir", OUTPUT]
        for arguments in (
            [*base, "--config", "configs/probe.yaml"],
            [*base, "--probe-text", "alpha"],
        ):
            with pytest.raises(SystemExit) as error:
                main(arguments)
            assert error.value.code == 2
        capsys.readouterr()
        assert work.double.requests == []


def test_an_existing_output_directory_is_refused_and_left_untouched(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "exists") as work:
        marker = work.root / OUTPUT / "marker.txt"
        marker.parent.mkdir(parents=True)
        marker.write_text("keep", encoding="utf-8")
        assert work.run(work.profile(), "--confirm-live") == 2
        assert json.loads(capsys.readouterr().out)["reason"] == "probe_output_exists"
        assert marker.read_text(encoding="utf-8") == "keep"
        assert list(marker.parent.iterdir()) == [marker] and work.double.requests == []


def test_a_managed_local_profile_is_not_probed(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "managed") as work:
        # Dev binds the external loopback service since decision 426; this profile stays managed.
        assert work.run(ENGINE_SOURCE_PROFILE, "--confirm-live") == 2
        assert json.loads(capsys.readouterr().out)["reason"] == "probe_not_external"
        assert work.double.requests == []


def test_a_missing_credential_file_stops_before_any_request(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "nokey") as work:
        (work.root / ".secrets" / "embedding-service.api-key").unlink()
        assert work.run(work.profile(), "--confirm-live") == 2
        out = capsys.readouterr().out
        assert json.loads(out)["reason"] == "probe_credential_unavailable"
        assert work.double.requests == [] and "embedding-service" not in out


@pytest.mark.parametrize(
    ("double", "profile", "detail"),
    [
        (Double(model="another-model"), {}, None),
        (Double(dimensions=8), {}, None),
        (Double(echo_role=False), SERVER_POLICY, "embedding_role_not_acknowledged"),
        (Double(same_vectors=True), SERVER_POLICY, "embedding_role_not_processed"),
    ],
)
def test_a_service_that_misbehaves_leaves_no_evidence_and_no_directory(
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    double: Double,
    profile: dict[str, Any],
    detail: str | None,
) -> None:
    with project(project_tmp, "misbehaves", double) as work:
        assert work.run(work.profile(**profile), "--confirm-live", output="runs/a/b") == 2
        out = capsys.readouterr().out
        payload = json.loads(out)
        assert payload["status"] == "failed" and KEY not in out
        assert payload["reason"] in {"probe_service_refused", "probe_evidence_invalid"}
        if detail is not None:
            assert payload["detail"] == detail
        assert not (work.root / "runs" / "a").exists()


def test_a_failed_write_removes_only_what_the_run_created(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(_runtime: Any) -> Any:
        raise KnowledgeRuntimeConfigurationError("consumer refused")

    with project(project_tmp, "unpersisted") as work:
        (work.root / "runs" / "kept").mkdir()
        monkeypatch.setattr(probe_module, "load_external_embedding_capability_evidence", refuse)
        assert work.run(work.profile(), "--confirm-live", output="runs/new/deep") == 2
        assert json.loads(capsys.readouterr().out)["reason"] == "probe_evidence_not_persisted"
        assert not (work.root / "runs" / "new").exists() and (work.root / "runs" / "kept").is_dir()


def test_the_credential_value_is_never_written_or_printed(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with project(project_tmp, "leak") as work:
        # A backend revision may legally spell the key; the guard must still refuse the file.
        config = work.profile(backend_revision=KEY)
        assert work.run(config, "--confirm-live") == 2
        out = capsys.readouterr().out
        assert json.loads(out)["reason"] == "probe_credential_leak" and KEY not in out
        assert not (work.root / OUTPUT).exists()


@pytest.mark.parametrize("policy", [{}, SERVER_POLICY])
def test_any_one_field_change_of_the_service_identity_is_refused(
    project_tmp: Path, capsys: pytest.CaptureFixture[str], policy: dict[str, Any]
) -> None:
    with project(project_tmp, "identity") as work:
        config = work.profile(**policy)
        assert work.run(config, "--confirm-live") == 0
        external, evidence = consumer(work, rebind(work, config, passed(capsys)))
        verify_external_embedding_capability_evidence(external, evidence)

        @given(
            field=st.sampled_from(
                [
                    "model",
                    "base_url",
                    "protocol_revision",
                    "endpoint_route",
                    "dimensions",
                    "encoding_format",
                    "backend_revision",
                ]
            ),
            suffix=st.text(alphabet="abc012", min_size=1, max_size=5),
        )
        def refused(field: str, suffix: str) -> None:
            if field == "backend_revision":
                changed = replace(external, backend_revision=external.backend_revision + suffix)
            else:
                value = getattr(external.config, field)
                new = value + len(suffix) if isinstance(value, int) else value + suffix
                changed = replace(external, config=external.config.model_copy(update={field: new}))
            with pytest.raises(KnowledgeRuntimeConfigurationError):
                verify_external_embedding_capability_evidence(changed, evidence)

        refused()


def test_any_valid_probe_text_yields_evidence_whose_digest_the_consumer_accepts(
    project_tmp: Path,
) -> None:
    with project(project_tmp, "texts") as work:
        config = work.profile()
        resolved = work.resolved(config)
        counter = iter(range(1_000_000))

        # Each example is one real loopback exchange, so the example count stays small.
        @settings(max_examples=12)
        @given(
            text=st.text(
                alphabet=st.characters(blacklist_categories=["Cs"], blacklist_characters="\x00"),
                min_size=1,
                max_size=64,
            ).filter(lambda value: bool(value.strip()))
        )
        def accepted(text: str) -> None:
            output = f"runs/property-{next(counter)}"
            result = run_external_embedding_probe(
                resolved, output_directory=output, probe_text=text
            )
            written = (work.root / result.evidence_path).read_bytes()
            assert result.sha256 == hashlib.sha256(written).hexdigest()
            raw = yaml.safe_load((work.root / config).read_text(encoding="utf-8"))
            raw["knowledge"]["embedding"].update(
                capability_evidence_path="./" + result.evidence_path,
                capability_evidence_sha256=result.sha256,
            )
            (work.root / "configs" / "property.yaml").write_text(
                yaml.safe_dump(raw, sort_keys=False), encoding="utf-8"
            )
            consumer(work, "configs/property.yaml")

        accepted()

"""R3-REFVERIFY-V02: the diagnosis replay script (labelled doubles; no provider call, no key).

The live path is exercised with a scripted client double: nothing here is live Claude evidence.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

import image_correction.claude_runtime as claude_runtime
import image_correction.config as config_module
from image_correction.generation_reference_verification import (
    GENERATION_REFERENCE_VERIFY_TEMPLATES,
    verification_user_text,
)
from scripts import r3_refverify_replay as replay
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    retrieved,
    verify,
)

V01 = "generation_reference_verify_v01"
V02 = "generation_reference_verify_v02"


def blob(tmp_path: Path) -> tuple[str, str]:
    with io.BytesIO() as stream:
        Image.new("RGB", (8, 6), "teal").save(stream, format="PNG")
        data = stream.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    (tmp_path / "ref.png").write_bytes(data)
    return "ref.png", digest


def argv(tmp_path: Path, *extra: str, sha: str | None = None) -> list[str]:
    name, digest = blob(tmp_path)
    requirements = (
        []
        if "--requirement" in extra
        else [
            "--requirement",
            "entity:an anime girl",
            "--requirement",
            "relation:the girl stands in front of the view of vinh ha long",
        ]
    )
    versions = [] if "--version" in extra else ["--version", V01, "--version", V02]
    rounds = [] if "--rounds" in extra else ["--rounds", "1"]
    caps = [] if "--max-calls" in extra else ["--max-calls", "0"]
    return [
        *versions,
        *rounds,
        *caps,
        "--project-root",
        str(tmp_path),
        "--reference-blob",
        name,
        "--reference-sha256",
        sha or digest,
        "--max-image-pixels",
        "4096",
        "--request-text",
        "An anime girl stand in front of the view of vinh ha long",
        *requirements,
        "--subject",
        "Ha Long Bay",
        "--keyword",
        "vinh ha long",
        *extra,
    ]


def test_the_replay_payload_is_built_by_the_production_builder() -> None:
    bundle, images, ledger = retrieved()
    verifier = ScriptedVerifier()
    verify(verifier, bundle, images, ledger)
    call = verifier.calls[0]
    payload = call["payload"]
    rebuilt = verification_user_text(
        payload["request_text"],
        payload["requirements"],
        [(i["reference_id"], i["subject"], i["keywords"]) for i in payload["images"]],
    )
    assert rebuilt == call["user_text"]


def test_a_dry_run_plans_every_version_and_makes_no_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: Any, **__: Any) -> None:
        raise AssertionError("a dry run must not load a profile or a client")

    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", forbidden)
    monkeypatch.setattr(config_module, "load_runtime_settings", forbidden)
    assert replay.main(argv(tmp_path)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry_run" and report["paid_calls"] == 0
    assert [call["template_id"] for call in report["calls"]] == [V01, V02]
    for call in report["calls"]:
        template = GENERATION_REFERENCE_VERIFY_TEMPLATES[call["template_id"]]
        assert call["system_text"] == template.system
        assert call["template_sha256"] == template.sha256
    assert report["calls"][0]["user_text"] == report["calls"][1]["user_text"]
    payload = json.loads(report["calls"][0]["user_text"])
    assert payload["images"][0]["keywords"] == ["vinh ha long"]
    assert [row["kind"] for row in payload["requirements"]] == ["entity", "relation"]


def test_one_version_and_custom_requirements_are_honoured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extra = ["--version", V02, "--requirement", "attribute:in watercolour"]
    assert replay.main(argv(tmp_path, *extra)) == 0
    report = json.loads(capsys.readouterr().out)
    assert [call["template_id"] for call in report["calls"]] == [V02]
    payload = json.loads(report["calls"][0]["user_text"])
    assert payload["requirements"] == [
        {"id": "req-1", "kind": "attribute", "text": "in watercolour"}
    ]


def test_replay_round_count_is_an_effective_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert replay.main(argv(tmp_path, "--version", V02, "--rounds", "3")) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["calls"]) == 3
    assert {call["template_id"] for call in report["calls"]} == {V02}


@pytest.mark.parametrize(
    "extra",
    [
        ["--live"],
        ["--live", "--confirm-cloud"],
        ["--live", "--confirm-cloud", "--config", "c.yaml", "--max-calls", "1"],
        ["--requirement", "no-separator"],
        ["--requirement", "entity:"],
    ],
)
def test_unconfirmed_or_malformed_runs_are_refused_before_any_call(
    tmp_path: Path,
    extra: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_: Any, **__: Any) -> None:
        raise AssertionError("no call may be made")

    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", forbidden)
    monkeypatch.setattr(config_module, "load_runtime_settings", forbidden)
    assert replay.main(argv(tmp_path, *extra)) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "refused"


def test_a_blob_with_another_digest_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert replay.main(argv(tmp_path, sha="0" * 64)) == 2
    assert "does not match" in capsys.readouterr().out


class FakeClient:
    def __init__(self, fail_at: int | None = None) -> None:
        self.prepared: list[Any] = []
        self.sent: list[Any] = []
        self.fail_at = fail_at

    def prepare(self, request: Any) -> None:
        self.prepared.append(request)

    async def complete(self, request: Any, validator: Any) -> Any:
        if self.fail_at == len(self.sent):
            raise RuntimeError("provider failed")
        self.sent.append(request)
        verdict = "drop_conflict" if request.prompt_revision == V01 else "keep"
        raw = {"verdicts": [{"reference_id": "R1", "verdict": verdict, "reason": "shows the bay"}]}
        content = json.dumps(raw)
        return SimpleNamespace(
            value=validator(raw),
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            receipt={
                "input_tokens": 11,
                "output_tokens": 7,
                "stop_reason": "end_turn",
                "response_identity_verified": True,
                "images": [{"width": 8, "height": 6, "transfer_scaled": False}],
            },
        )


def live_settings(role_allowed: bool = True, allow_cloud: bool = True) -> Any:
    claude = SimpleNamespace(
        enabled=True,
        model_id="claude-haiku-5-5",
        roles=SimpleNamespace(allows=lambda role: role_allowed and role == "verification"),
    )
    return SimpleNamespace(
        settings=SimpleNamespace(claude=claude, policy=SimpleNamespace(allow_cloud=allow_cloud))
    )


def patch_live(monkeypatch: pytest.MonkeyPatch, client: FakeClient, **settings: bool) -> None:
    monkeypatch.setattr(
        config_module, "load_runtime_settings", lambda *_: live_settings(**settings)
    )
    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", lambda _: client)


LIVE = ["--live", "--confirm-cloud", "--config", "c.yaml", "--max-calls", "2"]


def test_a_live_replay_sends_one_labelled_call_per_version_and_records_the_verdicts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeClient()
    patch_live(monkeypatch, client)
    assert replay.main(argv(tmp_path, *LIVE, "--report", ".tmp/report.json")) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["qwen_2b_evidence"] is False and report["paid_calls_attempted"] == 2
    assert [(r["template_id"], r["verdict"]) for r in report["results"]] == [
        (V01, "drop_conflict"),
        (V02, "keep"),
    ]
    assert report["results"][0]["reason"] == "shows the bay"
    assert (report["results"][0]["input_tokens"], report["results"][0]["output_tokens"]) == (11, 7)
    assert report["results"][0]["sent_images"] == [
        {"width": 8, "height": 6, "transfer_scaled": False}
    ]
    assert report["results"][0]["stop_reason"] == "end_turn"
    assert [r.system_text for r in client.sent] == [
        GENERATION_REFERENCE_VERIFY_TEMPLATES[V01].system,
        GENERATION_REFERENCE_VERIFY_TEMPLATES[V02].system,
    ]
    assert all(r.role == "verification" and len(r.images) == 1 for r in client.sent)
    assert client.sent[0].images[0].label == "REFERENCE:R1"
    assert len(client.prepared) == 2
    assert json.loads((tmp_path / ".tmp" / "report.json").read_text(encoding="utf-8")) == report


def test_a_failed_call_ends_the_replay_without_a_second_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeClient(fail_at=0)
    patch_live(monkeypatch, client)
    assert replay.main(argv(tmp_path, *LIVE)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["results"] == [
        {"template_id": V01, "time": report["results"][0]["time"], "failure": "RuntimeError"}
    ]
    assert client.sent == []


LOCAL = ["--local", "--confirm-gpu", "--config", "configs/c.yaml", "--rounds", "2"]


def local_settings(mode: str = "managed_local", pipeline: bool = True) -> Any:
    vision = SimpleNamespace(
        deployment_mode=mode, sampling_temperature=0.0, sampling_seed=None, thinking=False
    )
    verification = SimpleNamespace(vlm_stage="verification", timeout_seconds=300)
    generation = SimpleNamespace(retrieval=SimpleNamespace(reference_verification=verification))
    return SimpleNamespace(
        settings=SimpleNamespace(
            require_vision=lambda: vision, generation_pipeline=generation if pipeline else None
        )
    )


class LocalJudge:
    """A labelled double for the leased local verifier: not live Qwen evidence."""

    def __init__(self, fail_at: int | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.stopped = 0
        self.stage: str | None = None
        self.fail_at = fail_at

    def factory(self, _resolved: Any, stage: str) -> tuple[Any, Any]:
        self.stage = stage
        return self.verify, self.stop

    def stop(self) -> None:
        self.stopped += 1

    def verify(self, **call: Any) -> Any:
        if self.fail_at == len(self.calls):
            self.calls.append(call)
            raise replay.ReferenceVerifierError("qwen_timeout")
        self.calls.append(call)
        drop = call["system_text"] == GENERATION_REFERENCE_VERIFY_TEMPLATES[V01].system
        raw = {
            "verdicts": [
                {
                    "reference_id": "R1",
                    "verdict": "drop_conflict" if drop else "keep",
                    "reason": "medium differs" if drop else "shows the bay",
                }
            ]
        }
        content = json.dumps(raw)
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model="qwen-double",
            image_transfers=({"sent_width": 8},),
        )


def patch_local(monkeypatch: pytest.MonkeyPatch, judge: LocalJudge, **settings: Any) -> None:
    monkeypatch.setattr(
        config_module, "load_runtime_settings", lambda *_: local_settings(**settings)
    )
    monkeypatch.setattr(replay, "local_verifier", judge.factory)


def test_a_local_replay_calls_each_version_in_order_per_round_and_records_sampling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    judge = LocalJudge()
    patch_local(monkeypatch, judge)
    assert replay.main(argv(tmp_path, *LOCAL, "--report", ".tmp/local.json")) == 0
    report = json.loads(capsys.readouterr().out)
    assert [(r["round"], r["template_id"]) for r in report["results"]] == [
        (1, V01),
        (1, V02),
        (2, V01),
        (2, V02),
    ]
    assert [r["verdict"] for r in report["results"]] == ["drop_conflict", "keep"] * 2
    assert report["results"][1]["reason"] == "shows the bay"
    assert report["sampling"] == {"temperature": 0.0, "seed": None, "thinking": False}
    assert report["stage"] == judge.stage == "verification"
    assert judge.stopped == 1
    assert len({call["owner_run_id"] for call in judge.calls}) == 4
    assert all(call["timeout_seconds"] == 300.0 for call in judge.calls)
    assert all(call["images"][0].label == "R1" for call in judge.calls)
    assert report["results"][0]["image_transfers"] == [{"sent_width": 8}]
    assert json.loads((tmp_path / ".tmp" / "local.json").read_text(encoding="utf-8")) == report


def test_a_failed_local_call_is_recorded_and_the_pool_is_still_stopped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    judge = LocalJudge(fail_at=1)
    patch_local(monkeypatch, judge)
    assert replay.main(argv(tmp_path, *LOCAL)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["results"][1]["failure"] == "qwen_timeout"
    assert "verdict" not in report["results"][1]
    assert judge.stopped == 1


@pytest.mark.parametrize(
    "extra",
    [
        ["--local", "--config", "c.yaml"],
        ["--local", "--confirm-gpu"],
        ["--local", "--confirm-gpu", "--config", "c.yaml", "--rounds", "0"],
        ["--local", "--confirm-gpu", "--config", "c.yaml", "--live", "--confirm-cloud"],
    ],
)
def test_an_unconfirmed_or_mixed_local_run_is_refused_before_any_call(
    tmp_path: Path,
    extra: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    judge = LocalJudge()
    patch_local(monkeypatch, judge)
    assert replay.main(argv(tmp_path, *extra)) == 2
    assert judge.calls == [] and judge.stage is None


@pytest.mark.parametrize("settings", [{"mode": "external"}, {"pipeline": False}])
def test_a_profile_that_is_not_a_managed_local_generation_profile_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    settings: dict[str, Any],
) -> None:
    judge = LocalJudge()
    patch_local(monkeypatch, judge, **settings)
    assert replay.main(argv(tmp_path, *LOCAL)) == 2
    assert judge.stage is None


@pytest.mark.parametrize("settings", [{"role_allowed": False}, {"allow_cloud": False}])
def test_a_profile_without_the_role_or_cloud_policy_is_refused(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    settings: dict[str, bool],
) -> None:
    client = FakeClient()
    patch_live(monkeypatch, client, **settings)
    assert replay.main(argv(tmp_path, *LIVE)) == 2
    assert client.sent == [] and client.prepared == []

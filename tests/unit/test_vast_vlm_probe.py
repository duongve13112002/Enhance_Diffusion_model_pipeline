"""CPU tests of the decision-408 VLM probe (`vast_host probe-vlm`) and its profile values.

The probe is a call-and-parse check of a chat endpoint (the official FP8 snapshot on SGLang and
vLLM) plus one image request (the A+ check). A loopback test server stands in for the runtime and
is labelled a double: nothing here proves a real model answers, only that the probe sends what the
profile says, parses what it receives and records `image_seen` as a finding.

Fail-closed allowlist invariant: the probe reports `ok` only when every one of the configured
requests got HTTP 200 and a reply that holds a JSON object; any other outcome is `failed`, and an
unseen image never turns a passing call-and-parse check into a failure.
"""

from __future__ import annotations

import base64
import json
import threading
import zlib
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import vast_host
from image_correction.vast_host import (
    PROBE_COLOURS,
    VastHostError,
    parse_host_profile,
    parse_json_reply,
    probe_vlm,
    solid_png,
)

ROOT = Path(__file__).resolve().parents[2]
L40S = ROOT / "configs" / "vast" / "l40s-host.json"
NEW_FLAGS = {
    "vlm_fp8_served_name": "Qwen3.8-27B-FP8",
    "vlm_gguf_served_name": "qwen38-27b",
    "vlm_probe_requests": 4,
    "vlm_probe_max_tokens": 128,
    "vlm_probe_image_colour": "red",
}


def _raw() -> dict[str, Any]:
    return json.loads(L40S.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


# --- a labelled test double of a chat endpoint -------------------------------------------------


class _Chat(BaseHTTPRequestHandler):
    """Records each request body; `respond` decides the answer."""

    respond: Callable[[dict[str, Any]], tuple[int, bytes]]
    seen: list[dict[str, Any]]
    authorizations: list[str | None]

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        type(self).seen.append(body)
        type(self).authorizations.append(self.headers.get("Authorization"))
        status, payload = type(self).respond(body)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        return


def _reply(text: str) -> tuple[int, bytes]:
    return 200, json.dumps({"choices": [{"message": {"content": text}}]}).encode()


def _first_pixel(png: bytes) -> tuple[int, int, int]:
    """The first RGB pixel of a PNG made by `solid_png` (8-bit RGB, filter 0)."""

    position, data = 8, b""
    while position < len(png):
        size = int.from_bytes(png[position : position + 4], "big")
        kind = png[position + 4 : position + 8]
        if kind == b"IDAT":
            data += png[position + 8 : position + 8 + size]
        position += 12 + size
    raw = zlib.decompress(data)
    return raw[1], raw[2], raw[3]


def _image_of(body: dict[str, Any]) -> bytes | None:
    content = body["messages"][0]["content"]
    if not isinstance(content, list):
        return None
    for part in content:
        if part.get("type") == "image_url":
            url = part["image_url"]["url"]
            return base64.b64decode(url.split(",", 1)[1])
    return None


def _seeing(body: dict[str, Any]) -> tuple[int, bytes]:
    image = _image_of(body)
    if image is None:
        return _reply('```json\n{"answer": 4}\n```')
    pixel = _first_pixel(image)
    name = min(
        PROBE_COLOURS,
        key=lambda key: sum((a - b) ** 2 for a, b in zip(PROBE_COLOURS[key], pixel, strict=True)),
    )
    return _reply(json.dumps({"colour": name}))


def _blind(body: dict[str, Any]) -> tuple[int, bytes]:
    return _reply('{"colour": "blue"}' if _image_of(body) is not None else '{"answer": 4}')


def _image_refused(body: dict[str, Any]) -> tuple[int, bytes]:
    if _image_of(body) is not None:
        return 400, b'{"error": "images are not supported"}'
    return _reply('{"answer": 4}')


@pytest.fixture
def chat() -> Iterator[
    Callable[[Callable[[dict[str, Any]], tuple[int, bytes]]], tuple[str, type[_Chat]]]
]:
    servers: list[ThreadingHTTPServer] = []

    def start(respond: Callable[[dict[str, Any]], tuple[int, bytes]]) -> tuple[str, type[_Chat]]:
        handler = type(
            "Handler",
            (_Chat,),
            {"respond": staticmethod(respond), "seen": [], "authorizations": []},
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}", handler

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _probe(url: str, **extra: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "base_url": url,
        "model": "m",
        "prompt": "p",
        "requests": 3,
        "max_tokens": 16,
        "api_key": None,
        "timeout_seconds": 10.0,
    }
    arguments.update(extra)
    return probe_vlm(**arguments)


# --- helpers ----------------------------------------------------------------------------------


def test_solid_png_is_a_decodable_single_colour_image() -> None:
    png = solid_png(8, 5, (1, 2, 3))
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert int.from_bytes(png[16:20], "big") == 8 and int.from_bytes(png[20:24], "big") == 5
    assert _first_pixel(png) == (1, 2, 3)


@pytest.mark.parametrize("side", [0, -1, 2049, True])
def test_solid_png_refuses_a_side_outside_the_bound(side: object) -> None:
    with pytest.raises(VastHostError, match="synthetic image side"):
        solid_png(side, 4, (0, 0, 0))  # type: ignore[arg-type]
    with pytest.raises(VastHostError, match="synthetic image side"):
        solid_png(4, side, (0, 0, 0))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": {"b": [1, 2]}}\n```', {"a": {"b": [1, 2]}}),
        ('Sure! {"a": "x"} Hope that helps.', {"a": "x"}),
        ("[1, 2]", None),
        ("no json here", None),
        ('{"broken": ', None),
        ('{"a":' * 65 + "1" + "}" * 65, None),
        ("", None),
        (None, None),
        (7, None),
    ],
)
def test_parse_json_reply_takes_the_first_object(reply: object, expected: object) -> None:
    assert parse_json_reply(reply) == expected


_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers(-1000, 1000) | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3)
    ),
    max_leaves=8,
)


@settings(max_examples=60, deadline=None)
@given(
    value=st.dictionaries(st.text(max_size=6), _VALUES, max_size=4),
    prefix=st.text(alphabet=st.characters(blacklist_characters="{"), max_size=20),
    suffix=st.text(max_size=20),
)
def test_a_json_object_survives_any_prose_before_and_after_it(
    value: dict[str, Any], prefix: str, suffix: str
) -> None:
    assert parse_json_reply(prefix + json.dumps(value) + suffix) == value


@settings(max_examples=60, deadline=None)
@given(text=st.text(alphabet=st.characters(blacklist_characters="{"), max_size=60))
def test_a_reply_without_an_opening_brace_never_parses(text: str) -> None:
    assert parse_json_reply(text) is None


# --- the call-and-parse probe -----------------------------------------------------------------


def test_every_request_is_sent_and_parsed_with_the_configured_values(chat: Any) -> None:
    url, handler = chat(_seeing)
    result = _probe(
        url, requests=3, max_tokens=33, prompt="the-prompt", model="served", api_key="k-dummy"
    )
    assert result["status"] == "ok" and result["requests"] == 3 and result["parsed_count"] == 3
    assert result["image_probe"] is None
    assert len(handler.seen) == 3
    assert {body["model"] for body in handler.seen} == {"served"}
    assert {body["max_tokens"] for body in handler.seen} == {33}
    assert {body["messages"][0]["content"] for body in handler.seen} == {"the-prompt"}
    assert set(handler.authorizations) == {"Bearer k-dummy"}


def test_no_authorization_header_is_sent_without_a_key(chat: Any) -> None:
    url, handler = chat(_seeing)
    _probe(url, requests=1)
    assert handler.authorizations == [None]


def test_one_unparsable_reply_fails_the_whole_check(chat: Any) -> None:
    replies = iter(['{"answer": 4}', "plain prose, no object", '{"answer": 4}'])
    url, _ = chat(lambda body: _reply(next(replies)))
    result = _probe(url, requests=3)
    assert result["status"] == "failed" and result["parsed_count"] == 2
    assert [call["parsed"] for call in result["calls"]] == [True, False, True]


def test_an_http_error_is_a_failed_call_not_an_exception(chat: Any) -> None:
    url, _ = chat(lambda body: (500, b"{}"))
    result = _probe(url, requests=2)
    assert result["status"] == "failed" and result["parsed_count"] == 0
    assert {call["reason"] for call in result["calls"]} == {"http_error"}


@pytest.mark.parametrize(
    "payload",
    [b"not json", b"{}", b'{"choices": []}', b'{"choices": [{"message": {}}]}', b'{"choices": 3}'],
)
def test_a_reply_without_message_content_is_a_failed_call(chat: Any, payload: bytes) -> None:
    url, _ = chat(lambda body: (200, payload))
    result = _probe(url, requests=1)
    assert result["status"] == "failed" and result["calls"][0]["reason"] == "no_message_content"


def test_a_closed_port_is_a_transport_failure() -> None:
    result = _probe("http://127.0.0.1:9", requests=1, timeout_seconds=2.0)
    assert result["status"] == "failed" and result["calls"][0]["reason"] == "transport_error"


@pytest.mark.parametrize(
    "url",
    ["https://127.0.0.1:1", "http://example.com:1", "http://user@127.0.0.1:1", "ftp://127.0.0.1"],
)
def test_only_a_plain_loopback_http_endpoint_is_probed(url: str) -> None:
    with pytest.raises(VastHostError, match="plain loopback http URL"):
        _probe(url)


# --- the image check (A+) ---------------------------------------------------------------------


def test_a_server_that_sees_the_image_is_recorded_as_such(chat: Any) -> None:
    url, handler = chat(_seeing)
    result = _probe(url, requests=1, image_prompt="what colour", image_colour="green")
    image = result["image_probe"]
    assert (
        result["status"] == "ok"
        and image["image_seen"] is True
        and image["expected_colour"] == "green"
    )
    assert len(handler.seen) == 2 and _image_of(handler.seen[1]) is not None
    assert _first_pixel(_image_of(handler.seen[1]) or b"") == PROBE_COLOURS["green"]


def test_a_blind_server_is_a_finding_and_the_check_still_passes(chat: Any) -> None:
    url, _ = chat(_blind)
    result = _probe(url, requests=2, image_prompt="what colour", image_colour="red")
    assert result["status"] == "ok" and result["image_probe"]["image_seen"] is False


def test_a_server_that_rejects_images_is_a_finding_and_the_check_still_passes(chat: Any) -> None:
    url, _ = chat(_image_refused)
    result = _probe(url, requests=2, image_prompt="what colour", image_colour="red")
    image = result["image_probe"]
    assert (
        result["status"] == "ok"
        and image["image_seen"] is False
        and image["reason"] == "http_error"
    )


def test_a_failed_text_check_stays_failed_even_when_the_image_is_seen(chat: Any) -> None:
    def respond(body: dict[str, Any]) -> tuple[int, bytes]:
        return _seeing(body) if _image_of(body) is not None else _reply("no object")

    url, _ = chat(respond)
    result = _probe(url, requests=1, image_prompt="what colour", image_colour="red")
    assert result["status"] == "failed" and result["image_probe"]["image_seen"] is True


def test_an_unknown_probe_colour_is_refused_before_any_request(chat: Any) -> None:
    url, handler = chat(_seeing)
    with pytest.raises(VastHostError, match="known colour"):
        _probe(url, image_prompt="what colour", image_colour="purple")
    assert handler.seen == []


# --- the profile values and the CLI -----------------------------------------------------------


def _profile(tmp_path: Path, **flags: Any) -> Path:
    raw = _raw()
    raw["runtime_flags"].update(flags)
    path = tmp_path / "host.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def _cli(tmp_path: Path, profile: Path, url: str, *extra: str) -> list[str]:
    (tmp_path / "runs").mkdir(exist_ok=True)
    return [
        "probe-vlm",
        "--project-root",
        str(tmp_path),
        "--host-profile",
        str(profile),
        "--base-url",
        url,
        "--model",
        "served",
        "--output-dir",
        "runs/vast/probe",
        *extra,
    ]


def test_cli_uses_the_profile_values_and_writes_the_record_under_runs(
    tmp_path: Path, chat: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    url, handler = chat(_seeing)
    profile = _profile(
        tmp_path,
        vlm_probe_requests=2,
        vlm_probe_max_tokens=21,
        vlm_probe_prompt="override-prompt",
        vlm_probe_image_prompt="override-image-prompt",
        vlm_probe_image_colour="blue",
        probe_timeout_seconds=20,
    )
    key = tmp_path / "runs" / "key"
    (tmp_path / "runs").mkdir()
    key.write_text("k-from-file\n", encoding="utf-8")
    code = vast_host.main(_cli(tmp_path, profile, url, "--image", "--api-key-file", "runs/key"))
    assert code == 0
    record = json.loads((tmp_path / "runs/vast/probe/probe-vlm.json").read_text(encoding="utf-8"))
    assert record["requests"] == 2 and record["model"] == "served"
    assert (
        record["image_probe"]["image_seen"] is True
        and record["image_probe"]["expected_colour"] == "blue"
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert len(handler.seen) == 3
    assert {body["max_tokens"] for body in handler.seen} == {21}
    assert handler.seen[0]["messages"][0]["content"] == "override-prompt"
    assert handler.seen[2]["messages"][0]["content"][0]["text"] == "override-image-prompt"
    assert set(handler.authorizations) == {"Bearer k-from-file"}


def test_cli_without_the_image_flag_sends_no_image(tmp_path: Path, chat: Any) -> None:
    url, handler = chat(_seeing)
    assert vast_host.main(_cli(tmp_path, _profile(tmp_path), url)) == 0
    assert all(_image_of(body) is None for body in handler.seen)
    record = json.loads((tmp_path / "runs/vast/probe/probe-vlm.json").read_text(encoding="utf-8"))
    assert (
        record["image_probe"] is None
        and record["requests"] == _raw()["runtime_flags"]["vlm_probe_requests"]
    )


def test_cli_exit_code_follows_the_call_and_parse_result(tmp_path: Path, chat: Any) -> None:
    url, _ = chat(lambda body: _reply("not an object"))
    assert vast_host.main(_cli(tmp_path, _profile(tmp_path), url)) == 3
    record = json.loads((tmp_path / "runs/vast/probe/probe-vlm.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed"


def test_cli_require_image_seen_turns_a_blind_server_into_a_failure(
    tmp_path: Path, chat: Any
) -> None:
    url, _ = chat(_blind)
    profile = _profile(tmp_path)
    assert vast_host.main(_cli(tmp_path, profile, url, "--image")) == 0
    assert vast_host.main(_cli(tmp_path, profile, url, "--image", "--require-image-seen")) == 3


def test_cli_require_image_seen_without_the_image_flag_is_a_failure(
    tmp_path: Path, chat: Any
) -> None:
    url, _ = chat(_seeing)
    assert vast_host.main(_cli(tmp_path, _profile(tmp_path), url, "--require-image-seen")) == 3


@pytest.mark.parametrize(
    "name", ["../x.json", "a/b.json", "UPPER.json", "plain", "x.json.bak", ".json", ""]
)
def test_cli_refuses_a_record_name_that_is_not_a_plain_slug(
    tmp_path: Path, chat: Any, name: str
) -> None:
    url, handler = chat(_seeing)
    assert vast_host.main(_cli(tmp_path, _profile(tmp_path), url, "--record-name", name)) == 2
    assert handler.seen == []


def test_cli_refuses_an_output_directory_outside_runs(tmp_path: Path, chat: Any) -> None:
    url, handler = chat(_seeing)
    arguments = _cli(tmp_path, _profile(tmp_path), url)
    arguments[arguments.index("runs/vast/probe")] = "elsewhere"
    assert vast_host.main(arguments) == 2
    assert handler.seen == [] and not (tmp_path / "elsewhere").exists()


def test_cli_refuses_a_missing_key_file(tmp_path: Path, chat: Any) -> None:
    url, handler = chat(_seeing)
    assert (
        vast_host.main(_cli(tmp_path, _profile(tmp_path), url, "--api-key-file", "runs/absent"))
        == 2
    )
    assert handler.seen == []


# --- the profile schema (override and refusal) ------------------------------------------------


def test_the_shipped_profiles_carry_every_new_value() -> None:
    for name in ("l40s-host.json", "rtx5090-host.json"):
        flags = json.loads((ROOT / "configs/vast" / name).read_text(encoding="utf-8"))[
            "runtime_flags"
        ]
        for key, value in NEW_FLAGS.items():
            assert flags[key] == value, (name, key)
        assert flags["vlm_probe_prompt"] and flags["vlm_probe_image_prompt"]


def test_new_flag_overrides_reach_the_parsed_profile() -> None:
    raw = _raw()
    raw["runtime_flags"].update(
        vlm_fp8_served_name="alt-fp8",
        vlm_gguf_served_name="alt-gguf",
        vlm_probe_requests=7,
        vlm_probe_max_tokens=9,
        vlm_probe_prompt="alt prompt",
        vlm_probe_image_prompt="alt image prompt",
        vlm_probe_image_colour="green",
    )
    flags = parse_host_profile(raw).runtime_flags
    assert (flags.vlm_fp8_served_name, flags.vlm_gguf_served_name) == ("alt-fp8", "alt-gguf")
    assert (flags.vlm_probe_requests, flags.vlm_probe_max_tokens) == (7, 9)
    assert (flags.vlm_probe_prompt, flags.vlm_probe_image_prompt) == (
        "alt prompt",
        "alt image prompt",
    )
    assert flags.vlm_probe_image_colour == "green"


def test_the_probe_counts_have_no_source_ceiling() -> None:
    # Decision 315: the request count and the token budget are profile values, not capped here.
    raw = _raw()
    raw["runtime_flags"].update(vlm_probe_requests=65, vlm_probe_max_tokens=4097)
    flags = parse_host_profile(raw).runtime_flags
    assert (flags.vlm_probe_requests, flags.vlm_probe_max_tokens) == (65, 4097)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("vlm_fp8_served_name", "bad name"),
        ("vlm_fp8_served_name", ""),
        ("vlm_gguf_served_name", "a/b"),
        ("vlm_probe_requests", 0),
        ("vlm_probe_requests", True),
        ("vlm_probe_requests", 2.5),
        ("vlm_probe_max_tokens", 0),
        ("vlm_probe_prompt", ""),
        ("vlm_probe_image_prompt", ""),
        ("vlm_probe_image_colour", "purple"),
        ("vlm_probe_image_colour", ""),
    ],
)
def test_an_invalid_new_flag_is_refused(key: str, value: object) -> None:
    raw = _raw()
    raw["runtime_flags"][key] = value
    with pytest.raises(VastHostError, match=key):
        parse_host_profile(raw)


@pytest.mark.parametrize("key", sorted([*NEW_FLAGS, "vlm_probe_prompt", "vlm_probe_image_prompt"]))
def test_a_missing_new_flag_is_refused_not_defaulted(key: str) -> None:
    raw = _raw()
    del raw["runtime_flags"][key]
    with pytest.raises(VastHostError, match=key):
        parse_host_profile(raw)


@pytest.mark.parametrize("key", ["vlm_fp8_snapshot_manifest", "vlm_fp8_snapshot_dir"])
def test_a_missing_fp8_artifact_key_is_refused(key: str) -> None:
    raw = _raw()
    del raw["artifacts"][key]
    with pytest.raises(VastHostError, match=key):
        parse_host_profile(raw)


def test_the_fp8_manifest_is_pinned_to_the_official_repository_and_loads() -> None:
    """Decision 408(1): official `Qwen/Qwen3.8-27B-FP8`, one pinned revision, file hashes."""

    from image_correction.model_artifacts import load_artifact_manifest
    from image_correction.paths import ProjectPaths

    artifacts = parse_host_profile(_raw()).artifacts
    manifest_path = artifacts["vlm_fp8_snapshot_manifest"]
    manifest = load_artifact_manifest(ProjectPaths(ROOT), manifest_path)
    assert manifest.repository == "Qwen/Qwen3.8-27B-FP8"
    assert manifest.revision == "017b9c7af6b5689d5dd426a76e0bc077eb5ca20a"
    assert manifest.revision in manifest_path
    assert manifest.destination == artifacts["vlm_fp8_snapshot_dir"]
    assert len(manifest.files) == 77
    assert all(file.size_bytes for file in manifest.files)
    assert any(file.filename == "config.json" for file in manifest.files)

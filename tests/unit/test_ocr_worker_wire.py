"""``ocr-worker-1`` framing: exact fields, bounded size, unique keys, no NaN, shallow depth."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import struct
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import ocr_worker_wire as wire

SOURCES = Path(__file__).resolve().parents[2] / "src" / "image_correction"
LIMIT = 4096


def frame_of(raw: bytes) -> io.BytesIO:
    return io.BytesIO(struct.pack("!I", len(raw)) + raw)


def roundtrip(payload: dict[str, Any]) -> dict[str, Any]:
    buffer = io.BytesIO()
    wire.write_frame(buffer, payload, LIMIT)
    buffer.seek(0)
    return wire.read_frame(buffer, LIMIT)


def test_every_kind_round_trips_with_its_exact_fields() -> None:
    samples = {
        "init": {"config": {"a": 1}},
        "run": {"batch": 1, "items": []},
        "shutdown": {},
        "ready": {"report": {"pid": 1}},
        "result": {"batch": 1, "items": [{"x": 1}]},
        "error": {"code": "reader_failed"},
        "closed": {"release": {"allocator_bytes": 0, "reserved_bytes": 0}},
    }
    assert set(samples) == set(wire.FIELDS)
    for kind, fields in samples.items():
        payload = wire.envelope(7, kind, **fields)
        assert roundtrip(payload) == payload
        assert wire.check_envelope(payload, 7, frozenset({kind})) == kind


@pytest.mark.parametrize(
    "fields",
    [{}, {"config": {}, "extra": 1}, {"batch": 1}],
)
def test_envelope_refuses_missing_or_extra_fields(fields: dict[str, Any]) -> None:
    with pytest.raises(wire.WireError):
        wire.envelope(1, "init", **fields)


def test_check_envelope_refuses_wrong_generation_version_kind_and_extras() -> None:
    good = wire.envelope(3, "shutdown")
    assert wire.check_envelope(good, 3, frozenset({"shutdown"})) == "shutdown"
    for bad in (
        {**good, "generation": 4},
        {**good, "generation": True},
        {**good, "version": "ocr-worker-0"},
        {**good, "extra": 1},
        {key: value for key, value in good.items() if key != "version"},
    ):
        with pytest.raises(wire.WireError):
            wire.check_envelope(bad, 3, frozenset({"shutdown"}))
    with pytest.raises(wire.WireError):
        wire.check_envelope(good, 3, frozenset({"run"}))


@pytest.mark.parametrize("generation", [0, -1, True, 2**63, "1"])
def test_generation_must_be_a_positive_bounded_int(generation: Any) -> None:
    with pytest.raises(wire.WireError):
        wire.envelope(generation, "shutdown")


@pytest.mark.parametrize("limit", [0, -1, True, wire.MAX_FRAME_BYTES + 1, 1.5])
def test_frame_limit_is_bounded_by_the_protocol(limit: Any) -> None:
    with pytest.raises(ValueError):
        wire.validate_limit(limit)
    wire.validate_limit(wire.MAX_FRAME_BYTES)


def test_oversized_frames_are_refused_on_both_sides() -> None:
    payload = wire.envelope(1, "result", batch=1, items=["x" * LIMIT])
    with pytest.raises(wire.WireError):
        wire.encode_frame(payload, LIMIT)
    declared = io.BytesIO(struct.pack("!I", LIMIT + 1) + b"{}")
    with pytest.raises(wire.WireError):
        wire.read_frame(declared, LIMIT)
    with pytest.raises(wire.WireError):
        wire.read_frame(io.BytesIO(struct.pack("!I", 0)), LIMIT)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"a":1,"a":2}',
        b'{"a":NaN}',
        b'{"a":Infinity}',
        b'{"a":-Infinity}',
        b"[1]",
        b'"text"',
        b"\xff\xfe",
        b"{",
    ],
)
def test_malformed_json_is_a_protocol_error(raw: bytes) -> None:
    with pytest.raises(wire.WireError):
        wire.read_frame(frame_of(raw), LIMIT)


def test_depth_is_bounded() -> None:
    nested: Any = 1
    for _ in range(wire.MAX_DEPTH):
        nested = {"k": nested}
    wire.read_frame(frame_of(json.dumps(nested).encode()), LIMIT)
    with pytest.raises(wire.WireError):
        wire.read_frame(frame_of(json.dumps({"k": nested}).encode()), LIMIT)
    with pytest.raises(wire.WireError):
        wire.read_frame(frame_of(b"[" * 5000 + b"]" * 5000), 10_000)


def test_truncated_streams_are_errors_but_a_clean_end_is_none() -> None:
    assert wire.read_frame_or_eof(io.BytesIO(b""), LIMIT) is None
    with pytest.raises(wire.WireError):
        wire.read_frame_or_eof(io.BytesIO(b"\x00\x00"), LIMIT)
    with pytest.raises(wire.WireError):
        wire.read_frame_or_eof(io.BytesIO(struct.pack("!I", 10) + b"{}"), LIMIT)
    with pytest.raises(wire.WireError):
        wire.read_frame(io.BytesIO(b""), LIMIT)


def test_non_finite_payloads_cannot_be_written() -> None:
    with pytest.raises(wire.WireError):
        wire.encode_frame(wire.envelope(1, "result", batch=1, items=[float("nan")]), LIMIT)


class ClosedPipe(io.BytesIO):
    def write(self, data: Any) -> int:
        return 0


class RecordingPipe(io.BytesIO):
    """A stream that records every requested read size (a buffered ``read(n)`` allocates ``n``)."""

    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.requested: list[int] = []

    def read(self, size: int | None = -1) -> bytes:
        self.requested.append(-1 if size is None else size)
        return super().read(size)


def test_the_frame_width_is_the_u32_length_prefix() -> None:
    assert struct.unpack("!I", b"\xff" * 4)[0] == wire.MAX_FRAME_BYTES


@pytest.mark.parametrize("declared", [2_000_000_000, wire.MAX_FRAME_BYTES])
def test_a_huge_declared_frame_is_read_in_bounded_chunks_and_fails_cleanly(declared: int) -> None:
    pipe = RecordingPipe(struct.pack("!I", declared) + b'{"a":')
    with pytest.raises(wire.WireError, match="ended inside a frame"):
        wire.read_frame(pipe, wire.MAX_FRAME_BYTES)
    assert pipe.requested and max(pipe.requested) <= 1024 * 1024


def test_a_frame_larger_than_one_chunk_is_reassembled() -> None:
    raw = json.dumps(wire.envelope(1, "run", batch=1, items=["x" * (3 * 1024 * 1024)])).encode()
    pipe = RecordingPipe(struct.pack("!I", len(raw)) + raw)
    assert wire.read_frame(pipe, len(raw))["items"] == ["x" * (3 * 1024 * 1024)]
    assert max(pipe.requested) <= 1024 * 1024


def test_a_pipe_that_accepts_nothing_is_an_error() -> None:
    pipe: Any = ClosedPipe()
    with pytest.raises(wire.WireError):
        wire.write_frame(pipe, wire.envelope(1, "shutdown"), LIMIT)


json_values = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**53), 2**53) | st.text(max_size=20),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=5), children, max_size=3)
    ),
    max_leaves=12,
)


@given(items=st.lists(json_values, max_size=4), batch=st.integers(1, 2**31))
def test_any_bounded_result_round_trips(items: list[Any], batch: int) -> None:
    payload = wire.envelope(2, "result", batch=batch, items=items)
    try:
        encoded = wire.encode_frame(payload, LIMIT)
    except wire.WireError:
        return
    decoded = wire.read_frame(io.BytesIO(encoded), LIMIT)
    assert decoded == payload


@given(raw=st.binary(max_size=200))
def test_arbitrary_bytes_never_escape_as_other_exceptions(raw: bytes) -> None:
    with contextlib.suppress(wire.WireError):
        wire.read_frame_or_eof(io.BytesIO(raw), LIMIT)


WORKER_FILES = (
    "ocr_worker_wire.py",
    "ocr_worker_core.py",
    "ocr_worker_surya.py",
    "ocr_worker_paddle.py",
)
FORBIDDEN_ROOTS = {"image_correction", "fastapi", "pydantic", "uvicorn", "httpx", "starlette"}


@pytest.mark.parametrize("name", WORKER_FILES)
def test_worker_modules_import_nothing_from_the_front(name: str) -> None:
    """Reader venvs hold neither the package nor FastAPI/Pydantic (decision 364)."""
    tree = ast.parse((SOURCES / name).read_text("utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                pytest.fail(f"{name} uses a relative import")
            roots = {(node.module or "").split(".")[0]}
        else:
            continue
        assert not roots & FORBIDDEN_ROOTS, f"{name} imports {roots & FORBIDDEN_ROOTS}"


@pytest.mark.parametrize("name", WORKER_FILES)
def test_worker_modules_never_read_credentials_or_open_sockets(name: str) -> None:
    text = (SOURCES / name).read_text("utf-8")
    for needle in (".secrets", "import socket", "urllib", "requests", "subprocess"):
        assert needle not in text, f"{name} contains {needle}"

"""CPU protocol bounds: adversarial scanner and real parser-family boundaries."""

from __future__ import annotations

import ast
import importlib
import io
import json
import struct
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

import image_correction
from image_correction import json_depth
from image_correction.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    decode_string_token,
    loads_bounded,
    nesting_exceeds,
    require_json_depth,
    validate_json_bounded,
)
from image_correction.prompts import require_stored_json_depth
from tests.support.json_parser_inventory import inventory, tree_inventory


def reference_exceeds(text: str, limit: int) -> bool:
    depth = 0
    quoted = escaped = False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "[{":
            depth += 1
            if depth > limit:
                return True
        elif character in "]}":
            depth = max(0, depth - 1)
    return False


@settings(max_examples=150)
@given(st.text(), st.integers(0, 256))
def test_scanner_equals_reference_for_arbitrary_text(text: str, limit: int) -> None:
    assert nesting_exceeds(text, limit) == reference_exceeds(text, limit)


@settings(max_examples=80)
@given(st.text(alphabet='[]{}"\\\n\r\t0123456789u∀≛嵝', max_size=300), st.integers(0, 8))
def test_scanner_equals_reference_for_structural_text(text: str, limit: int) -> None:
    assert nesting_exceeds(text, limit) == reference_exceeds(text, limit)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
@settings(max_examples=20)
@given(st.text(alphabet='[]{}"\\∀嵝≛', max_size=60), st.integers(65, 200))
def test_escaped_strings_first_cannot_hide_deep_containers(
    encoding: str, text: str, depth: int
) -> None:
    quoted = json.dumps('\\"[' + text, ensure_ascii=False)
    raw = "[" + quoted + "," + "[" * depth + "0" + "]" * depth + "]"
    assert reference_exceeds(raw, 64)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(json_depth.json, "loads", forbidden)
        with pytest.raises(JsonDepthError):
            loads_bounded(raw.encode(encoding), max_depth=64)


@pytest.mark.parametrize("kind", ["array", "object", "alternating"])
@pytest.mark.parametrize("encoding", ["str", "utf-8", "utf-8-sig", "utf-16", "utf-32"])
@pytest.mark.parametrize("input_type", [bytes, bytearray, memoryview])
def test_exact_boundaries_types_encodings_and_quoted_brackets(
    kind: str, encoding: str, input_type: Any
) -> None:
    def payload(depth: int) -> Any:
        value = json.dumps('[]{}\\"∀≛嵝', ensure_ascii=False)
        for index in range(depth):
            value = (
                '{"x":' + value + "}"
                if kind == "object" or (kind == "alternating" and index % 2)
                else "[" + value + "]"
            )
        return value if encoding == "str" else input_type(value.encode(encoding))

    require_stored_json_depth(payload(64))
    with pytest.raises(JsonDepthError, match="nesting is too deep"):
        require_stored_json_depth(payload(65))


@settings(max_examples=25)
@given(st.integers(0, 500), st.integers(65, 250))
def test_underflow_cannot_buy_depth(closers: int, depth: int) -> None:
    with pytest.raises(JsonDepthError):
        require_stored_json_depth("]" * closers + "[]" + "[" * depth)


@pytest.mark.parametrize(
    "payload", ["", "  ", "1", '"[{}]"', "true", "null", "[]", "{}", '{"a":[{}]}']
)
def test_root_depth_and_scalars(payload: str) -> None:
    assert nesting_exceeds(payload, 3) is False
    assert nesting_exceeds(payload, 0) == reference_exceeds(payload, 0)


def test_surrogate_and_bom_match_cpython_parser_without_rewriting() -> None:
    data = b'["\xed\xa0\x80"]'
    assert loads_bounded(data, max_depth=64) == json.loads(data)
    assert loads_bounded(b"\xef\xbb\xbf[]", max_depth=64) == []
    with pytest.raises(json.JSONDecodeError):
        loads_bounded("\ufeff[]", max_depth=64)
    with pytest.raises(JsonEncodingError) as failure:
        require_json_depth(data, max_depth=64, utf8_only=True)
    assert not hasattr(failure.value, "object")
    assert not hasattr(failure.value, "doc")


class JsonModel(BaseModel):
    value: Any


@pytest.mark.parametrize("input_type", [str, bytes, bytearray, memoryview])
def test_jiter_exact_64_65_boundary(input_type: Any) -> None:
    def data(depth: int) -> Any:
        text = '{"value":' + "[" * (depth - 1) + "0" + "]" * (depth - 1) + "}"
        return text if input_type is str else input_type(text.encode())

    assert isinstance(validate_json_bounded(JsonModel, data(64), max_depth=64), JsonModel)
    with pytest.raises(JsonDepthError):
        validate_json_bounded(JsonModel, data(65), max_depth=64)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32", "utf-16-le", "utf-32-le"])
def test_jiter_non_utf8_is_refused_before_real_parser(encoding: str) -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(JsonModel, "model_validate_json", forbidden)
        with pytest.raises(JsonEncodingError):
            validate_json_bounded(JsonModel, '{"value":[]}'.encode(encoding), max_depth=64)


def forbidden(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("recursive parser reached")


@settings(max_examples=25)
@given(st.integers(65, 250), st.text(max_size=60))
def test_jiter_refused_before_the_real_model_parser(depth: int, text: str) -> None:
    payload = ("[" + json.dumps(text) + "," + "[" * depth + "0" + "]" * depth + "]").encode()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(JsonModel, "model_validate_json", forbidden)
        with pytest.raises(JsonDepthError):
            validate_json_bounded(JsonModel, payload, max_depth=64)


def test_guard_and_parser_receive_the_same_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    data = bytearray(b'{"value":1}')
    seen: list[Any] = []

    def scan(payload: Any, **kwargs: Any) -> None:
        seen.append(payload)
        data[:] = b"[" * 65

    def parse(payload: Any, **kwargs: Any) -> Any:
        assert payload is seen[-1]
        assert payload == b'{"value":1}'
        return {"value": 1}

    monkeypatch.setattr(json_depth, "require_json_depth", scan)
    monkeypatch.setattr(json_depth.json, "loads", parse)
    assert loads_bounded(data, max_depth=64) == {"value": 1}
    data[:] = b'{"value":1}'
    monkeypatch.setattr(JsonModel, "model_validate_json", parse)
    assert validate_json_bounded(JsonModel, data, max_depth=64) == {"value": 1}


@settings(max_examples=20)
@given(st.integers(65, 250), st.integers(0, 30))
def test_raw_decode_string_only_allowlist(depth: int, prefix: int) -> None:
    raw = '"' * prefix + "[" * depth + "0" + "]" * depth
    decoder = json.JSONDecoder()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(decoder, "raw_decode", forbidden)
        with pytest.raises(ValueError, match="must start with a quote"):
            decode_string_token(decoder, raw, prefix)
    assert decode_string_token(json.JSONDecoder(), 'invalid "[]{}"', 8) == ("[]{}", 14)


@pytest.mark.parametrize("family", ["prompt_segments"])
@settings(max_examples=12)
@given(st.integers(257, 400), st.text(max_size=20))
def test_custom_json_walkers_guard_before_real_token_parser(
    family: str, depth: int, text: str
) -> None:
    module = importlib.import_module("image_correction." + family)
    raw = "[" + json.dumps('\\"[' + text) + "," + "[" * depth + "0" + "]" * depth + "]"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module._JSON_DECODER, "raw_decode", forbidden)
        with pytest.raises(module.PromptSegmentationError):
            module._json_pieces(raw)


JSON_FAMILIES = (
    "correction_api",
    "correction_jobs_api",
    "editor_client",
    "sam3_client",
    "sam3_service",
    "editor_service",
    "qwen_client",
    "wp8_contracts",
    "knowledge_import",
    "editor_worker_protocol",
    "sam3_worker_protocol",
    "flux2_service_concurrency_smoke",
    "editor_smoke",
    "gemini_smoke",
    "correction_review_operator",
    "reviewed_placement",
    "reviewed_plan_lineage",
    "reviewed_authorizations",
    "knowledge_store",
    "correction_jobs",
)


def invoke_family(name: str, payload: bytes) -> Any:
    module = importlib.import_module(f"image_correction.{name}")
    if name == "correction_api":
        return module._parse_envelope(payload)
    if name == "correction_jobs_api":
        return module._parse_json(payload, JsonModel)
    if name == "editor_client":
        return module._parse_object(payload)
    if name == "sam3_client":
        return module._parse_json_object(payload)
    if name == "sam3_service":
        return module._parse_request_metadata(payload)
    if name == "editor_service":
        return module._restore_request(payload, b"", None)
    if name == "qwen_client":
        return module.parse_single_json_object(payload.decode(), 100_000)
    if name == "wp8_contracts":
        return module.load_strict_json(payload, max_bytes=100_000)
    if name == "knowledge_import":
        return module._is_valid_json(payload.decode())
    if name in {"editor_worker_protocol", "sam3_worker_protocol"}:
        return module.read_frame(io.BytesIO(struct.pack("!I", len(payload)) + payload), 100_000)
    if name == "flux2_service_concurrency_smoke":
        return module._read_report(payload)
    if name == "editor_smoke":
        return module._validate_json(payload, JsonModel)
    if name == "gemini_smoke":
        return module._validate_report(payload)
    if name == "correction_review_operator":
        return module._strict_json(payload)
    if name == "reviewed_placement":
        return module.strict_placement_json(payload, max_bytes=100_000)
    if name == "reviewed_plan_lineage":
        return module.decode_lineage(payload)
    if name == "reviewed_authorizations":
        return module.decode_reviewed_execution_authorization(payload)
    if name == "knowledge_store":
        return module._verified_record((payload.decode(), "irrelevant-etag"))
    if name == "correction_jobs":
        return module._candidate_from_row(tuple([None] * 7 + [payload.decode()]))
    raise AssertionError(name)


@pytest.mark.parametrize("family", JSON_FAMILIES)
@settings(max_examples=12)
@given(st.integers(1, 100), st.text(max_size=25))
def test_parser_family_property_refuses_before_recursive_parser(
    family: str, overage: int, text: str
) -> None:
    # Import before patching; only real recursive JSON parsers are forbidden.
    importlib.import_module(f"image_correction.{family}")
    limit = (
        128
        if family == "knowledge_import"
        else 32
        if family in {"correction_api", "correction_jobs_api", "editor_service", "sam3_service"}
        else 64
    )
    depth = limit + overage
    payload = ("[" + json.dumps(text) + "," + "[" * depth + "0" + "]" * depth + "]").encode()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(json_depth.json, "loads", forbidden)
        patch.setattr(BaseModel, "model_validate_json", forbidden)
        with pytest.raises(Exception) as failure:
            invoke_family(family, payload)
        assert not isinstance(failure.value, AssertionError), family
        assert not isinstance(failure.value, (RecursionError, AttributeError, TypeError)), family


def test_knowledge_classification_keeps_128_and_refuses_above_it() -> None:
    from image_correction.knowledge_import import KnowledgeImportError, _detect_content_type

    assert (
        _detect_content_type(b"[" * 100 + b"0" + b"]" * 100, max_image_pixels=1)
        == "application/json"
    )
    assert (
        _detect_content_type(b"[" * 128 + b"0" + b"]" * 128, max_image_pixels=1)
        == "application/json"
    )
    with pytest.raises(KnowledgeImportError):
        _detect_content_type(b"[" * 129 + b"0" + b"]" * 129, max_image_pixels=1)


@pytest.mark.parametrize(
    "encoding", ["utf-8", "utf-8-sig", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"]
)
def test_linux_frame_encoding_bypass_is_refused(
    encoding: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.linux_process_ownership import _decode_frame

    raw = ('["∀嵝",' + "[" * 1300 + "0" + "]" * 1300 + "]").encode(encoding)
    monkeypatch.setattr(json_depth.json, "loads", forbidden)
    with pytest.raises(ValueError):
        _decode_frame(raw)


def test_linux_ascii_boundary_and_leaf_import_closure() -> None:
    from image_correction.linux_process_ownership import _decode_frame

    assert _decode_frame(b'{"a":[]}') == {"a": []}
    with pytest.raises(JsonDepthError):
        _decode_frame(b'{"a":[[]]}')
    tree = ast.parse(Path(json_depth.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(item.name in {"json", "re"} for item in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module in {"__future__", "typing"}


def test_default_return_siblings_raise_typed_depth_refusals(project_tmp: Path) -> None:
    from image_correction.images_edit_qualification import (
        ServiceInfoRefusedError,
        _refused_error_body,
    )
    from image_correction.qwen21_acquisition import Qwen21AcquisitionError, _read_result
    from image_correction.vlm_gateway import _is_json_object, _RejectedRequestError

    raw = b"[" * 65 + b"0" + b"]" * 65
    path = project_tmp / "acquisition.json"
    path.write_bytes(raw)
    with pytest.raises(Qwen21AcquisitionError):
        _read_result(path)
    with pytest.raises(ServiceInfoRefusedError):
        _refused_error_body(raw)
    with pytest.raises(_RejectedRequestError, match="invalid_upstream_response"):
        _is_json_object(raw)


def test_preservation_readers_refuse_deep_json_with_their_typed_errors(project_tmp: Path) -> None:
    from image_correction.preservation_calibration import CalibrationError, load_manifest
    from image_correction.preservation_label_kit import (
        LabelKitError,
        _read_key,
        load_round_config,
    )

    path = project_tmp / "deep.json"
    path.write_bytes(b"[" * 65 + b"0" + b"]" * 65)
    with pytest.raises(CalibrationError, match="JSON depth"):
        load_manifest(path, expected_sha256="0" * 64)
    with pytest.raises(LabelKitError, match="JSON depth"):
        load_round_config(Path(__file__).resolve().parents[2], path)
    with pytest.raises(LabelKitError, match="label key is invalid"):
        _read_key(path, "route")
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(LabelKitError, match="not UTF-8 JSON"):
        load_round_config(Path(__file__).resolve().parents[2], path)


def test_closed_capability_inventory() -> None:
    source = Path(image_correction.__file__).parent
    actual = inventory(source)
    manifest = json.loads(
        (Path(__file__).parents[1] / "fixtures/r3_depth_inventory.json").read_text(encoding="utf-8")
    )
    expected = [
        {
            key: value
            for key, value in row.items()
            if key not in {"class", "reason", "upstream", "byte_cap"}
        }
        for row in manifest
    ]
    assert actual == expected
    classes = {
        "BOUNDED",
        "SCANNER-PARSER",
        "GENERATED-from-bounded-source",
        "STRING-TOKEN",
        "LIBRARY-INTERNAL",
        "YAML-separate",
        "DEFERRED-B3",
    }
    for row in manifest:
        assert row["parser"] != "UNKNOWN-PARSER-CAPABILITY"
        assert row["class"] in classes and row["reason"]
        if row["class"] == "GENERATED-from-bounded-source":
            assert row["upstream"]
        if row["class"] == "LIBRARY-INTERNAL":
            assert row["byte_cap"]
        if row["class"] == "BOUNDED" and row["parser"] != "decode_string_token":
            assert "max_depth=" in row["call"]


@pytest.mark.parametrize(
    "snippet",
    [
        "import json as j; j.loads(data)",
        "from json import loads as decode; decode(data)",
        "import json; d=json.JSONDecoder(); d.decode(data)",
        "from json import JSONDecoder as D; D.decode(decoder, data)",
        "def parse(d: json.JSONDecoder):\n    return d.decode(data)",
        "import json; json.JSONDecoder().raw_decode(data)",
        "Model.model_validate_json(data)",
        "adapter.validate_json(data)",
        "from pydantic_core import from_json as decode; decode(data)",
        "response.json()",
        "await request.json()",
        "import yaml; yaml.safe_load(data)",
        "import yaml; yaml.compose(data)",
        "from yaml import compose_all as compose_documents; compose_documents(data)",
        "@app.post('/x')\ndef endpoint(body: Model): pass",
        "@app.post('/x')\ndef endpoint(body: Annotated[Model, Body()]): pass",
    ],
)
def test_inventory_recognizes_capabilities_and_aliases(snippet: str) -> None:
    rows = tree_inventory("unknown.py", ast.parse(snippet), {"Model"})
    assert rows and all(not row["bounded"] for row in rows)


DYNAMIC_IMPORT_PREFIX = "import importlib\ndef load(flag, given):\n"


@pytest.mark.parametrize(
    ("body", "proven"),
    [
        ("    name = 'sqlite3' if flag else 'pysqlite3.dbapi2'\n", True),
        ("    name: str = 'sqlite3'\n", True),
        ("    name = 'json' if flag else 'sqlite3'\n", False),
        ("    name = given\n", False),
        ("    name = 'sqlite3'\n    name += given\n", False),
        ("    name = 'sqlite3'\n    for name in given: pass\n", False),
        ("    (name := given)\n", False),
        ("    name, other = 'sqlite3', 'x'\n", False),
        ("    global name\n    name = 'sqlite3'\n", False),
        ("", False),
        # Bindings stored as strings rather than ast.Name nodes, and nested scopes.
        ("    name = 'sqlite3'\n    match given:\n        case name: pass\n", False),
        ("    name = 'sqlite3'\n    match given:\n        case [*name]: pass\n", False),
        ("    name = 'sqlite3'\n    match given:\n        case {**name}: pass\n", False),
        ("    name = 'sqlite3'\n    from os import sep as name\n", False),
        ("    name = 'sqlite3'\n    import name\n", False),
        ("    name = 'sqlite3'\n    import name.sub\n", False),
        ("    name = 'sqlite3'\n    try: pass\n    except Exception as name: pass\n", False),
        ("    def inner():\n        name = 'sqlite3'\n", False),
        ("    class Holder:\n        name = 'sqlite3'\n", False),
        ("    name = 'sqlite3'\n    def name(): pass\n", False),
        ("    name = 'sqlite3'\n    class name: pass\n", False),
        ("    name = 'sqlite3'\n    def inner():\n        name = given\n", True),
    ],
)
def test_dynamic_import_name_is_proven_only_by_safe_constant_bindings(
    body: str, proven: bool
) -> None:
    source = DYNAMIC_IMPORT_PREFIX + body + "    return importlib.import_module(name)\n"
    rows = tree_inventory("unknown.py", ast.parse(source), set())
    unknown = [row for row in rows if row["parser"] == "UNKNOWN-PARSER-CAPABILITY"]
    assert (not unknown) is proven, rows


def test_dynamic_import_parameter_name_stays_unproven() -> None:
    source = "import importlib\ndef load(name):\n    return importlib.import_module(name)\n"
    rows = tree_inventory("unknown.py", ast.parse(source), set())
    assert [row["call"] for row in rows] == ["importlib.import_module(name)"]


def test_request_limit_leaves_room_for_measured_wrapping(project_tmp: Path) -> None:
    from datetime import UTC, datetime

    from test_correction_runtime import composed_runtime, png_bytes, request

    from image_correction.correction_runtime import planning_request

    original = request(png_bytes())
    nested: Any = 0
    for _ in range(29):
        nested = [nested]
    payload = original.model_dump(mode="json")
    payload["upstream_metadata"] = {"nested": nested}
    candidate = type(original).model_validate(payload)
    from image_correction.correction_jobs_api import CorrectionJobSubmissionEnvelope, _parse_json

    envelope = CorrectionJobSubmissionEnvelope(
        request=candidate,
        idempotency_key="r3-boundary",
        source_media_type="image/png",
        source_byte_count=len(png_bytes()),
    )
    admitted = envelope.model_dump_json().encode()
    assert not nesting_exceeds(admitted.decode(), MAX_REQUEST_JSON_DEPTH)
    assert nesting_exceeds(admitted.decode(), MAX_REQUEST_JSON_DEPTH - 1)
    assert _parse_json(admitted, CorrectionJobSubmissionEnvelope).request == candidate
    # Actual persisted request/planning serialization; this depth-32 request can
    # still be admitted by the request parser, and both durable decoders accept it.
    encoded = candidate.model_dump_json().encode()
    assert not nesting_exceeds(encoded.decode(), MAX_REQUEST_JSON_DEPTH)
    assert nesting_exceeds(encoded.decode(), MAX_REQUEST_JSON_DEPTH - 2)
    assert validate_json_bounded(type(original), encoded, max_depth=64) == candidate
    planned = planning_request(candidate).model_dump_json().encode()
    assert validate_json_bounded(type(original), planned, max_depth=64) == candidate
    runtime = composed_runtime(project_tmp)
    submitted = runtime.submit(
        candidate,
        actor_id="actor-1",
        source_bytes=png_bytes(),
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="r3-boundary",
        evaluated_at=datetime.now(UTC),
    )
    assert (
        runtime.load_request_assets(
            submitted.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        ).request
        == candidate
    )
    # No request metadata is copied into review/authorization support contexts;
    # those carry redacted prompt/ledger identities, not this arbitrary metadata.
    assert MAX_REQUEST_JSON_DEPTH + 1 <= MAX_STORED_JSON_DEPTH


def test_worker_and_authorization_wrapping_depth() -> None:
    from test_local_editor import make_request

    from image_correction.editor_client import _request_metadata
    from image_correction.editor_worker_protocol import batch_payload
    from image_correction.reviewed_authorizations import _encode_bytes

    def depth(value: Any) -> int:
        maximum = 0
        stack = [(value, 0)]
        while stack:
            item, parent = stack.pop()
            if isinstance(item, dict | list | tuple):
                current = parent + 1
                maximum = max(maximum, current)
                children = item.values() if isinstance(item, dict) else item
                stack.extend((child, current) for child in children)
        return maximum

    request = make_request()
    admitted = json.loads(_request_metadata(request))
    framed = batch_payload((request,), 1)
    added = depth(framed) - depth(admitted)
    # Real worker envelope plus encoded image leaves. The frame adds two
    # containers; byte markers can add one more at the deepest image leaf.
    assert added <= 3
    assert MAX_REQUEST_JSON_DEPTH + 3 <= MAX_STORED_JSON_DEPTH
    nested: Any = 0
    for _ in range(MAX_REQUEST_JSON_DEPTH):
        nested = [nested]
    encoded = _encode_bytes(nested)
    authorization = {"support_request": encoded}
    assert depth(authorization) - depth(nested) == 1
    assert not nesting_exceeds(json.dumps(authorization), MAX_STORED_JSON_DEPTH)


def test_size_and_identity_checks_precede_depth(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from image_correction.knowledge_production import _read_model
    from image_correction.wp8_contracts import WP8ContractError, load_strict_json

    deep = b"[" * 65 + b"0" + b"]" * 65
    path = project_tmp / "bounded.json"
    path.write_bytes(deep)
    monkeypatch.setattr(json_depth, "require_json_depth", forbidden)
    with pytest.raises(WP8ContractError, match="byte bound"):
        load_strict_json(deep, max_bytes=1)
    with pytest.raises(ValueError, match="identity does not match"):
        _read_model(
            path,
            JsonModel,
            max_bytes=1000,
            expected_sha256=hashlib.sha256(b"different").hexdigest(),
            project_root=Path(__file__).resolve().parents[2],
        )


def test_jsonl_units_are_guarded_independently() -> None:
    from test_knowledge_api import _import_limits

    from image_correction.knowledge_api import JsonlContentValidator
    from image_correction.knowledge_import import KnowledgeImportError, KnowledgeImportLimits

    whole = '"unterminated\n' + "[" * 65 + "0" + "]" * 65
    assert not nesting_exceeds(whole, 64)
    with pytest.raises(JsonDepthError):
        require_stored_json_depth(whole.splitlines()[1])
    limits: KnowledgeImportLimits = _import_limits()
    with pytest.raises(KnowledgeImportError):
        JsonlContentValidator(limits).validate(whole)


def test_http_json_response_parser_is_replaced_by_bounded_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    import image_correction.flux2_private_http as module

    deep = b"[" * 65 + b"0" + b"]" * 65
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, stream=httpx.ByteStream(deep))
    )
    real_client = httpx.Client
    monkeypatch.setattr(
        module.httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs)
    )
    monkeypatch.setattr(httpx.Response, "json", forbidden)
    monkeypatch.setattr(json_depth.json, "loads", forbidden)
    with pytest.raises(JsonDepthError):
        module._service_info("http://test-owned.invalid", 1.0)


def test_standalone_composite_depth_refusal_keeps_its_integrity_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    from types import SimpleNamespace

    from image_correction.candidate_coordinator import StoredCompositeError, verify_stored_composite

    deep = b"[" * 65 + b"0" + b"]" * 65
    store = SimpleNamespace(read_artifact=lambda _: deep)
    record = SimpleNamespace(result_artifact_id="report", result_sha256="0" * 64)
    monkeypatch.setattr(json_depth.json, "loads", forbidden)
    with pytest.raises(StoredCompositeError, match="hash mismatch"):
        verify_stored_composite(store, record, max_image_pixels=64)
    record.result_sha256 = hashlib.sha256(deep).hexdigest()
    with pytest.raises(StoredCompositeError, match="nesting is invalid"):
        verify_stored_composite(store, record, max_image_pixels=64)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_stored_review_bundle_with_audit_receipt_depth(
    provider: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 555: a stored v2 receipt nests far below the bound; a deep one is refused first."""

    from test_audit_receipt_binding import made

    from image_correction.audit_receipt import AuditReceiptError, parse_audit_receipt
    from image_correction.correction_review_operator import OperatorReviewError, _strict_json

    if provider == "gemini":
        from image_correction.secrets import LoadedSecret
        from tests.unit import gemini_edit_rig

        # This parser test uses a provider double. Supply its dummy credential in memory.
        monkeypatch.setattr(gemini_edit_rig, "write_key", lambda *_args: None)
        monkeypatch.setattr(
            gemini_edit_rig.SpyLoader,
            "load",
            lambda *_args: LoadedSecret(gemini_edit_rig.DUMMY_KEY),
        )

    stored = made(provider, tmp_path).receipt.model_dump(mode="json")
    bundle = {"audit_receipt": stored, "pad": [{"pad": [{"pad": []}]}]}
    assert nesting_exceeds(json.dumps(bundle), MAX_STORED_JSON_DEPTH) is False
    assert _strict_json(json.dumps(bundle).encode())["audit_receipt"] == stored

    deep: Any = 0
    for _ in range(MAX_STORED_JSON_DEPTH + 1):
        deep = [deep]
    refused = json.dumps({"audit_receipt": {**stored, "calls": deep}}).encode()
    with pytest.raises(OperatorReviewError, match="invalid JSON"):
        _strict_json(refused)
    # The receipt parser itself refuses a nested value as data, never as a recursion error.
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt({**stored, "calls": deep})

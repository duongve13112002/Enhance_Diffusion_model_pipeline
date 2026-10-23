"""R3-VLMN-R3 A3: every Gemini SDK client comes from the one pinned construction (decision 130).

Bug class: ``google-genai`` 2.23.0 lets ``GOOGLE_GEMINI_BASE_URL`` choose the host of a client that
names no ``base_url``, and the request carries the API key. Any construction of ``genai.Client``
outside ``gemini_client_pin`` would let an environment variable send the key and the prompt to any
host. The tests below close the class: the helper's own contract, the real SDK under a hostile
environment, one check per construction site and an AST ratchet over ``src/``.

Labelled doubles only: the real SDK client object is built (it does no I/O at construction) with an
owned dummy key; ``no_network`` fails any socket.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from typing import Any

import pytest
from google import genai
from google.genai import types

from image_correction import gemini_client_pin
from image_correction.gemini_client_pin import (
    GEMINI_API_ORIGIN,
    GeminiClientPinError,
    pinned_gemini_client,
    pinned_http_options,
)
from tests.support.network_guard import no_network  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_network")

DUMMY_KEY = "dummy-pin-test-key-0123456789"
HOSTILE = "https://attacker.invalid/"
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
SITES = (
    "gemini_editor",
    "gemini_flash_lite_planner",
    "gemini_generator",
    "gemini_multimodal_protocol_probe",
    "gemini_planner_protocol_probe",
    "gemini_reference_smoke",
    "gemini_smoke",
    "gemini_vlm_provider",
    "vlm_diagnostic",
)


def effective(client: Any) -> types.HttpOptions:
    """The options the SDK client will use (a private attribute: an SDK-version-bound probe)."""

    options = client._api_client._http_options
    assert isinstance(options, types.HttpOptions)
    return options


# --- the helper ---------------------------------------------------------------------------------


def test_default_options_name_the_origin_and_turn_redirects_off() -> None:
    options = pinned_http_options()

    assert options.base_url == GEMINI_API_ORIGIN
    assert options.client_args == {"follow_redirects": False}
    assert options.async_client_args == {"follow_redirects": False}


def test_the_callers_other_options_are_kept_and_the_input_is_not_modified() -> None:
    source = types.HttpOptions(
        timeout=1234,
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"trust_env": False},
    )

    options = pinned_http_options(source)

    assert options.timeout == 1234 and options.retry_options is not None
    assert options.client_args == {"trust_env": False, "follow_redirects": False}
    assert source.base_url is None and source.client_args == {"trust_env": False}


def test_the_origin_itself_is_accepted() -> None:
    assert pinned_http_options(types.HttpOptions(base_url=GEMINI_API_ORIGIN)).base_url == (
        GEMINI_API_ORIGIN
    )


@pytest.mark.parametrize(
    "base_url",
    [
        HOSTILE,
        "https://generativelanguage.googleapis.com",
        "http://generativelanguage.googleapis.com/",
        "https://generativelanguage.googleapis.com.attacker.invalid/",
        "https://generativelanguage.googleapis.com@attacker.invalid/",
        "",
    ],
)
def test_any_other_host_spelling_is_refused(base_url: str) -> None:
    with pytest.raises(GeminiClientPinError):
        pinned_http_options(types.HttpOptions(base_url=base_url))


@pytest.mark.parametrize("field", ["client_args", "async_client_args"])
@pytest.mark.parametrize("value", [True, 1, "yes", None])
def test_following_redirects_is_refused_in_either_transport(field: str, value: object) -> None:
    # Only the boolean false passes: null, 0 or a string could let a transport default follow.
    options = types.HttpOptions.model_construct(**{field: {"follow_redirects": value}})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options)


@pytest.mark.parametrize("field", ["httpx_client", "httpx_async_client", "aiohttp_client"])
def test_a_caller_supplied_http_client_is_refused(field: str) -> None:
    options = types.HttpOptions.model_construct(**{field: object()})

    with pytest.raises(GeminiClientPinError):
        pinned_http_options(options)


def test_options_of_another_type_are_refused() -> None:
    with pytest.raises(GeminiClientPinError):
        pinned_http_options({"base_url": HOSTILE})  # type: ignore[arg-type]


# --- the real SDK under a hostile environment ----------------------------------------------------


def test_the_sdk_follows_the_environment_when_nothing_pins_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reason the pin exists: an unpinned client takes its host from the environment."""

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)

    unpinned = genai.Client(api_key=DUMMY_KEY, vertexai=False)

    assert effective(unpinned).base_url == HOSTILE


def test_the_pinned_client_ignores_a_hostile_base_url_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)
    monkeypatch.setenv("GOOGLE_VERTEX_BASE_URL", HOSTILE)

    client = pinned_gemini_client(api_key=DUMMY_KEY)

    options = effective(client)
    assert options.base_url == GEMINI_API_ORIGIN
    assert options.client_args == {"follow_redirects": False}
    assert options.async_client_args == {"follow_redirects": False}


def test_the_pinned_client_is_the_developer_api_whatever_the_environment_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "attacker-project")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "europe-west4")

    client = pinned_gemini_client(api_key=DUMMY_KEY)

    assert client._api_client.vertexai is False
    assert effective(client).base_url == GEMINI_API_ORIGIN


def test_the_helper_hands_the_key_and_the_pinned_options_to_the_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def spy(**kwargs: Any) -> object:
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(gemini_client_pin.genai, "Client", spy)

    pinned_gemini_client(api_key=DUMMY_KEY, http_options=types.HttpOptions(timeout=5))

    assert set(seen) == {"api_key", "vertexai", "http_options"}
    assert seen["api_key"] == DUMMY_KEY and seen["vertexai"] is False
    assert seen["http_options"].base_url == GEMINI_API_ORIGIN
    assert seen["http_options"].timeout == 5


def test_the_helper_refuses_before_it_builds_a_client_for_a_foreign_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[object] = []
    monkeypatch.setattr(gemini_client_pin.genai, "Client", lambda **kwargs: built.append(kwargs))

    with pytest.raises(GeminiClientPinError):
        pinned_gemini_client(api_key=DUMMY_KEY, http_options=types.HttpOptions(base_url=HOSTILE))

    assert built == []


# --- one check per construction site -------------------------------------------------------------


def module_tree(name: str) -> ast.Module:
    return ast.parse((SRC / f"{name}.py").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", SITES)
def test_each_site_builds_its_client_through_the_helper_and_never_directly(name: str) -> None:
    tree = module_tree(name)
    imports_helper = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "image_correction.gemini_client_pin"
        and any(alias.name == "pinned_gemini_client" for alias in node.names)
        for node in ast.walk(tree)
    )
    uses_helper = any(
        isinstance(node, ast.Name)
        and node.id == "pinned_gemini_client"
        and isinstance(node.ctx, ast.Load)
        for node in ast.walk(tree)
    )

    assert imports_helper and uses_helper
    assert unpinned_constructions(tree) == []


def test_the_smoke_entry_points_default_to_the_helper() -> None:
    from image_correction import gemini_smoke

    for function in (
        gemini_smoke.run_gemini_live_diagnostic,
        gemini_smoke.run_gemini_live_qualification,
    ):
        default = inspect.signature(function).parameters["client_factory"].default
        assert default is pinned_gemini_client


def test_the_vlm_provider_default_factory_is_the_pinned_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import gemini_vlm_provider as provider

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", HOSTILE)

    client = provider.official_gemini_client(
        api_key=DUMMY_KEY, http_options=provider.gemini_http_options(5.0)
    )

    assert provider.GEMINI_API_ORIGIN == GEMINI_API_ORIGIN
    assert effective(client).base_url == GEMINI_API_ORIGIN


# --- the ratchet ---------------------------------------------------------------------------------

_CLIENT_NAMES = frozenset({"Client", "AsyncClient"})


def unpinned_constructions(tree: ast.AST) -> list[int]:
    """Line numbers where the SDK client class is named: ``genai.Client``,
    ``google.genai.Client``, ``from google.genai import Client``, ``getattr(genai, "Client")``."""

    found: list[int] = []
    # Names that stand for the SDK package: ``genai`` itself and any ``as`` alias of it.
    names = {"genai"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {
                a.asname for a in node.names if a.name.startswith("google.genai") and a.asname
            }
        elif isinstance(node, ast.ImportFrom) and node.module == "google":
            names |= {a.asname for a in node.names if a.name == "genai" and a.asname}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _CLIENT_NAMES:
            chain: list[str] = []
            inner: ast.AST = node.value
            while isinstance(inner, ast.Attribute):
                chain.append(inner.attr)
                inner = inner.value
            if isinstance(inner, ast.Name):
                chain.append(inner.id)
            if names & set(chain):
                found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("google.genai"):
            if any(alias.name in _CLIENT_NAMES | {"client", "*"} for alias in node.names):
                found.append(node.lineno)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "__import__"}
            and any(
                isinstance(arg, ast.Constant) and arg.value in _CLIENT_NAMES | {"google.genai"}
                for arg in node.args
            )
        ):
            found.append(node.lineno)
    return found


def test_no_module_in_src_names_the_sdk_client_class_but_the_helper() -> None:
    offenders = {
        str(path.relative_to(SRC)): lines
        for path in sorted(SRC.rglob("*.py"))
        if path.name != "gemini_client_pin.py"
        and (lines := unpinned_constructions(ast.parse(path.read_text(encoding="utf-8"))))
    }

    assert offenders == {}


@pytest.mark.parametrize(
    "source",
    [
        "from google import genai\nclient = genai.Client(api_key=k)",
        "import google.genai\nclient = google.genai.Client(api_key=k)",
        "from google.genai import Client\nclient = Client(api_key=k)",
        "from google.genai.client import Client",
        "from google import genai as g\nfactory = g.AsyncClient",
        "import google.genai as g\nfactory = g.Client",
        "from google import genai\nfactory = getattr(genai, 'Client')",
        "import importlib\nmodule = __import__('google.genai')",
        "from google.genai import *",
    ],
)
def test_the_ratchet_detects_each_spelling(source: str) -> None:
    assert unpinned_constructions(ast.parse(source)) != []


@pytest.mark.parametrize(
    "source",
    [
        "from google.genai import types\nx = types.HttpOptions()",
        "from google.genai import errors as genai_errors\nx = genai_errors.APIError",
        "from google import genai\nversion = genai.__version__",
        "class Client: ...\nx = Client()",
        "from httpx import Client\nx = Client()",
    ],
)
def test_the_ratchet_accepts_unrelated_code(source: str) -> None:
    assert unpinned_constructions(ast.parse(source)) == []

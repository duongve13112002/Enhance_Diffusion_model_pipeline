"""Real PyYAML safe constructor, byte and container-depth boundaries; no inference."""

from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import (
    MAX_CONFIG_BYTES,
    MAX_CONFIG_DEPTH,
    ConfigurationError,
    UniqueKeySafeLoader,
    load_profile_yaml,
    load_runtime_settings,
)
from tests.support.json_parser_inventory import tree_inventory


@pytest.mark.parametrize(
    "tag",
    [
        "!!python/object:builtins.dict {}",
        "!!python/object/new:builtins.dict []",
        "!!python/object/apply:builtins.dict []",
        "!!python/name:builtins.dict ''",
        "!unknown {}",
    ],
)
def test_config_loader_refuses_arbitrary_object_tags(tag: str, tmp_path: Path) -> None:
    path = tmp_path / "configs/unsafe.yaml"
    path.parent.mkdir()
    path.write_bytes(tag.encode())
    with pytest.raises(ConfigurationError) as caught:
        load_runtime_settings(path, tmp_path)
    assert isinstance(caught.value.__cause__, yaml.constructor.ConstructorError)


def test_config_constructor_allowlist_is_exactly_safe_loader() -> None:
    assert UniqueKeySafeLoader.yaml_constructors == yaml.SafeLoader.yaml_constructors
    assert UniqueKeySafeLoader.yaml_multi_constructors == yaml.SafeLoader.yaml_multi_constructors
    assert not UniqueKeySafeLoader.yaml_multi_constructors


@given(st.integers(min_value=1, max_value=MAX_CONFIG_DEPTH + 2))
def test_yaml_container_depth_boundary_property(depth: int) -> None:
    raw = "[" * depth + "0" + "]" * depth
    if depth > MAX_CONFIG_DEPTH:
        with pytest.raises(yaml.YAMLError, match="depth exceeded"):
            yaml.load(raw, Loader=UniqueKeySafeLoader)
    else:
        value = yaml.load(raw, Loader=UniqueKeySafeLoader)
        for _ in range(depth):
            assert isinstance(value, list) and len(value) == 1
            value = value[0]
        assert value == 0


@pytest.mark.parametrize("shape", ["sequence", "mapping"])
def test_yaml_excessive_nesting_is_refused_before_recursion_error(shape: str) -> None:
    raw = "[" * 1000 + "0" + "]" * 1000
    if shape == "mapping":
        raw = "{a: " * 1000 + "0" + "}" * 1000
    with pytest.raises(yaml.YAMLError, match="depth exceeded"):
        yaml.load(raw, Loader=UniqueKeySafeLoader)


@pytest.mark.parametrize("depth", [MAX_CONFIG_DEPTH - 1, MAX_CONFIG_DEPTH])
def test_alias_graph_depth_counts_aliased_containers(depth: int) -> None:
    # Physical YAML nesting is only two. The root mapping adds one graph level.
    raw = "a0: &a0 [0]\n" + "".join(
        f"a{index}: &a{index} [*a{index - 1}]\n" for index in range(1, depth)
    )
    if depth == MAX_CONFIG_DEPTH:
        with pytest.raises(yaml.YAMLError, match="depth exceeded"):
            yaml.load(raw, Loader=UniqueKeySafeLoader)
    else:
        assert len(yaml.load(raw, Loader=UniqueKeySafeLoader)) == depth


@pytest.mark.parametrize("raw", ["&a [*a]", "&a {a: *a}"])
def test_recursive_yaml_alias_refuses_before_construction(raw: str) -> None:
    with pytest.raises(yaml.YAMLError, match="recursive configuration alias"):
        yaml.load(raw, Loader=UniqueKeySafeLoader)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("[" * (MAX_CONFIG_DEPTH + 1) + "0" + "]" * (MAX_CONFIG_DEPTH + 1), "depth exceeded"),
        ("&a [*a]", "recursive configuration alias"),
    ],
)
def test_yaml_composer_used_for_profile_retargeting_refuses_unsafe_graphs(raw, message) -> None:
    with pytest.raises(yaml.YAMLError, match=message):
        yaml.compose(raw, Loader=UniqueKeySafeLoader)


def test_config_byte_cap_precedes_decoder_and_loader(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "configs/size.yaml"
    path.parent.mkdir()
    seen = []

    def parser(data, **kwargs):
        seen.append(len(data.encode()))
        assert kwargs["Loader"] is UniqueKeySafeLoader
        raise yaml.YAMLError("test-owned parser sentinel")

    monkeypatch.setattr(yaml, "load", parser)
    path.write_bytes(b" " * MAX_CONFIG_BYTES)
    with pytest.raises(ConfigurationError, match="could not be loaded"):
        load_runtime_settings(path, tmp_path)
    assert seen == [MAX_CONFIG_BYTES]
    path.write_bytes(b" " * MAX_CONFIG_BYTES + b"\xff")
    with pytest.raises(ConfigurationError, match="size limit"):
        load_runtime_settings(path, tmp_path)
    assert seen == [MAX_CONFIG_BYTES]


def test_yaml_passive_type_allowance_does_not_allow_other_constructors() -> None:
    import ast

    for expression in ("yaml.UnsafeLoader", "yaml.constructor.UnsafeConstructor"):
        rows = tree_inventory("unlisted.py", ast.parse(f"import yaml\n{expression}"), set())
        assert rows and not all(row["bounded"] for row in rows)
    assert (
        tree_inventory(
            "unlisted.py", ast.parse("import yaml\nyaml.constructor.ConstructorError"), set()
        )
        == []
    )


def _profile_shapes(depth: int) -> dict[str, str]:
    return {
        "flow-sequence": "[" * depth + "0" + "]" * depth,
        "flow-mapping": "{a: " * depth + "0" + "}" * depth,
        "block-mapping": "".join(f"{'  ' * level}k{level}:\n" for level in range(depth))
        + f"{'  ' * depth}v: 0\n",
    }


@pytest.mark.parametrize("shape", ["flow-sequence", "flow-mapping", "block-mapping"])
def test_a_profile_nested_deeper_than_the_bound_is_refused_through_load_profile_yaml(
    shape: str,
) -> None:
    """The profile reader shares the loader's MAX_CONFIG_DEPTH; no second limit exists."""

    with pytest.raises(yaml.YAMLError, match="depth exceeded"):
        load_profile_yaml(_profile_shapes(MAX_CONFIG_DEPTH + 1)[shape])
    assert load_profile_yaml(_profile_shapes(MAX_CONFIG_DEPTH - 1)[shape]) is not None


def test_load_profile_yaml_refuses_an_alias_graph_deeper_than_the_bound_and_a_cycle() -> None:
    raw = "a0: &a0 [0]\n" + "".join(
        f"a{index}: &a{index} [*a{index - 1}]\n" for index in range(1, MAX_CONFIG_DEPTH)
    )
    with pytest.raises(yaml.YAMLError, match="depth exceeded"):
        load_profile_yaml(raw)
    with pytest.raises(yaml.YAMLError, match="recursive configuration alias"):
        load_profile_yaml("&a [*a]")


def test_load_profile_yaml_still_loads_a_committed_profile_like_the_strict_loader() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / "configs/dev.yaml").read_text(encoding="utf-8")
    loaded = load_profile_yaml(text)
    assert loaded == yaml.load(text, Loader=UniqueKeySafeLoader)
    assert isinstance(loaded, dict) and "claude" in loaded


def test_the_inventory_records_a_returned_parse_and_refuses_a_returned_parser() -> None:
    """A parse result is data (its call stays a row); the parser itself must not escape."""

    import ast

    prefix = "import yaml\nclass L(yaml.SafeLoader):\n    pass\n"
    returned = tree_inventory(
        "reader.py", ast.parse(prefix + "def f(t):\n    return yaml.load(t, Loader=L)\n"), set()
    )
    assert [row["parser"] for row in returned] == ["class-base:yaml.SafeLoader", "yaml.load"]
    for escaping in ("return yaml.load", "return yaml.SafeLoader"):
        rows = tree_inventory("reader.py", ast.parse(prefix + f"def f():\n    {escaping}\n"), set())
        assert "UNKNOWN-PARSER-CAPABILITY" in {row["parser"] for row in rows}

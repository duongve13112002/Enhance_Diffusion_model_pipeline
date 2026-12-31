"""Independent reviewer probes; real parser, no native traceback timers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest
import yaml
from image_correction.config import UniqueKeySafeLoader, MAX_CONFIG_DEPTH

@pytest.mark.parametrize("value", [0, -1, "nan", "0", "-inf", 0.001, "inf"])
def test_timer_guard_and_plugin_agree_without_native_timer(monkeypatch, value):
    import faulthandler
    from _pytest import faulthandler as plugin
    path = Path(__file__).parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("review_guard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = SimpleNamespace(getini=lambda key: value if key == "faulthandler_timeout" else False)
    calls = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **kw: calls.append((a,kw)))
    if float(value) > 0:
        with pytest.raises(pytest.UsageError):
            module.pytest_configure(config)
    else:
        module.pytest_configure(config)
        protocol = plugin.pytest_runtest_protocol(SimpleNamespace(config=config))
        next(protocol)
        with pytest.raises(StopIteration):
            next(protocol)
    assert calls == []

@pytest.mark.parametrize("kind", ["sequence", "mapping"])
def test_alias_graph_depth_refuses_with_shallow_physical_nesting(kind):
    first = "a0: &a0 [0]\n" if kind == "sequence" else "a0: &a0 {v: 0}\n"
    tail = "".join(f"a{i}: &a{i} " + (f"[*a{i-1}]" if kind == "sequence" else f"{{v: *a{i-1}}}") + "\n" for i in range(1, MAX_CONFIG_DEPTH))
    with pytest.raises(yaml.YAMLError, match="depth exceeded"):
        yaml.load(first + tail, Loader=UniqueKeySafeLoader)

@pytest.mark.parametrize("raw", ["a: 1\na: 2", "a: &a {dtype: fp16}\nb: {<<: *a, dtype: bf16}", "a: &a [*a]"])
def test_duplicates_merge_conflicts_and_alias_cycles_refuse(raw):
    with pytest.raises(yaml.YAMLError):
        yaml.load(raw, Loader=UniqueKeySafeLoader)

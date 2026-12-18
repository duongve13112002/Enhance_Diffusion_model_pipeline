"""A malformed profile refuses before tokenizer/model code; no real inference."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts import gguf_token_counter as counter
from scripts import lmf1_experiment as lmf
from scripts import wp13_qwen_live as runner


@pytest.mark.parametrize(
    "document",
    ["max_paid_calls:\n", "max_paid_calls: ~\n", "max_paid_calls: 1\nmax_paid_calls: 2\n"],
)
def test_token_probe_keeps_missing_values_and_duplicate_keys_refused(
    tmp_path: Path, document: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import requirement_planner

    # Labelled render doubles isolate loader behavior from unrelated planner contracts.
    monkeypatch.setattr(runner, "_invocation", lambda *_args: (None, ()))
    monkeypatch.setattr(
        requirement_planner, "render_requirement_planner_prompt", lambda *_args, **_kwargs: None
    )
    profile = tmp_path / "configs/evaluation/r3-gen-8gb.example.yaml"
    profile.parent.mkdir(parents=True)
    profile.write_text(
        "requirement_planner:\n  include_source_image: false\n" + document,
        encoding="utf-8",
    )
    with pytest.raises(yaml.YAMLError):
        counter.rendered_probe(
            tmp_path,
            "fixture",
            plan=SimpleNamespace(base_profile="configs/evaluation/r3-gen-8gb.example.yaml"),
        )


def test_lmf_profile_cannot_overwrite_a_budget_with_a_duplicate_key(tmp_path: Path) -> None:
    example = (
        Path(__file__).resolve().parents[2] / "configs/evaluation/lmf1-experiment.example.yaml"
    )
    path = tmp_path / "experiment.yaml"
    path.write_text(
        example.read_text(encoding="utf-8") + "\nmax_billed_calls: 150\n", encoding="utf-8"
    )
    with pytest.raises(lmf.Lmf1Error):
        lmf.load_profile(path)


def test_token_probe_uses_the_explicit_profile_and_run_plan(tmp_path, monkeypatch):
    from image_correction import requirement_planner

    profile = tmp_path / "selected.yaml"
    profile.write_text(
        "requirement_planner:\n  include_source_image: true\n",
        encoding="utf-8",
    )
    plan = SimpleNamespace(base_profile="selected.yaml")
    work = object()

    def invocation(case, selected):
        assert selected is plan and case["prompt"] == "fixture"
        return work, ()

    def render(invocation_value, **kwargs):
        assert invocation_value is work
        assert kwargs["include_source_image"] is True
        assert "max_atomic_excerpt_units" not in kwargs
        return "rendered"

    monkeypatch.setattr(runner, "_invocation", invocation)
    monkeypatch.setattr(requirement_planner, "render_requirement_planner_prompt", render)
    assert counter.rendered_probe(tmp_path, "fixture", plan=plan) == "rendered"
    with pytest.raises(TypeError):
        counter.rendered_probe(tmp_path, "fixture")


@pytest.mark.parametrize("value", [None, "-1"])
def test_lmf_cli_requires_an_explicit_valid_call_cap(value, monkeypatch):
    monkeypatch.setattr(
        lmf,
        "load_profile",
        lambda *_: pytest.fail("invalid cap must refuse before reading a profile"),
    )
    arguments = ["plan", "--profile", "not-read.yaml", "--arm", "h_real"]
    if value is not None:
        arguments += ["--max-calls", value]
    with pytest.raises(SystemExit) as caught:
        lmf.main(arguments)
    assert caught.value.code == 2


def test_counter_artifact_is_explicit_and_contained(tmp_path):
    selected = tmp_path / "selected.gguf"
    selected.write_bytes(b"labelled tokenizer fixture, never loaded")
    assert counter.counter_artifact(tmp_path, Path("selected.gguf")) == selected
    for refused in (tmp_path.parent / "outside.gguf", Path("../escape.gguf"), Path("missing.gguf")):
        with pytest.raises(counter.TokenCounterError, match="counter_artifact_refused"):
            counter.counter_artifact(tmp_path, refused)


def test_counter_artifact_refuses_a_link(tmp_path):
    selected = tmp_path / "selected.gguf"
    selected.write_bytes(b"labelled fixture")
    linked = tmp_path / "linked.gguf"
    try:
        linked.symlink_to(selected)
    except OSError:
        pytest.skip("symbolic links unavailable on this host")
    with pytest.raises(counter.TokenCounterError):
        counter.counter_artifact(tmp_path, linked)


def _counter_arguments():
    return [
        "--gguf",
        "scripts/double.gguf",
        "--server",
        "http://127.0.0.1:9876",
        "--rows",
        "2",
        "--timeout-seconds",
        "3.25",
        "--run-plan",
        "configs/nondefault-plan.json",
        "--experiment-profile",
        "scripts/nondefault-experiment.yaml",
        "--probe",
        "synthetic probe A",
        "--probe",
        "synthetic probe B",
    ]


@pytest.mark.parametrize("missing", ["all", "--run-plan", "--experiment-profile", "--probe"])
def test_counter_cli_refuses_missing_choices_before_io(missing, monkeypatch):
    from scripts import wp13_qwen_live as runner

    def forbidden(*_args, **_kwargs):
        pytest.fail("explicit choices must be checked before profile or model work")

    monkeypatch.setattr(counter, "counter_artifact", forbidden, raising=False)
    monkeypatch.setattr(lmf, "load_profile", forbidden)
    monkeypatch.setattr(runner, "load_run_plan", forbidden)
    args = _counter_arguments()
    choices = {"--run-plan", "--experiment-profile", "--probe"}
    args = [
        item
        for index in range(0, len(args), 2)
        for item in args[index : index + 2]
        if args[index] not in (choices if missing == "all" else {missing})
    ]
    with pytest.raises(SystemExit) as caught:
        counter.main(args)
    assert caught.value.code == 2


def test_counter_cli_refuses_blank_probe_before_io(monkeypatch):
    monkeypatch.setattr(
        counter, "counter_artifact", lambda *_: pytest.fail("blank probe must refuse first")
    )
    args = _counter_arguments()
    args[args.index("--probe") + 1] = " "
    with pytest.raises(SystemExit) as caught:
        counter.main(args)
    assert caught.value.code == 2


def test_counter_cli_forwards_the_explicit_nondefault_choices(monkeypatch):
    """Labelled token counter/rendering/HTTP doubles; no model or network work."""
    from types import SimpleNamespace

    from scripts import wp13_qwen_live as runner

    seen = {}
    plan, profile, token_counter = (
        SimpleNamespace(base_profile="configs/dev.yaml"),
        object(),
        object(),
    )

    def bound(path, root):
        # Labelled double of the profile loader: the probes segment prompts, so the base profile
        # must be loaded (declared kind keys bound) before the first one is rendered.
        assert "probes" not in seen
        seen["bound"] = (path, Path(root).resolve())

    def artifact(root, path):
        seen["artifact"] = path
        seen["artifact_out"] = root / path
        return seen["artifact_out"]

    def selected_plan(path):
        seen["plan"] = path
        return plan, "labelled-plan-hash"

    def selected_profile(path):
        seen["profile"] = path
        return profile

    def inputs(_root, supplied):
        assert supplied is profile
        return SimpleNamespace(
            rows=[
                {"id": "first", "langs": ["xx"], "prompt": "synthetic row A"},
                {"id": "second", "langs": ["xx"], "prompt": "synthetic row B"},
                {"id": "third", "langs": ["xx"], "prompt": "synthetic row C"},
            ]
        )

    def rendered(_root, text, *, plan):
        seen.setdefault("probes", []).append((text, plan))
        return SimpleNamespace(system_text="labelled system", user_text=text)

    def compare(supplied, server, texts, *, timeout):
        assert supplied is token_counter
        seen.update(server=server, texts=texts, timeout=timeout)
        return {"mismatches": []}

    def load_counter(path):
        assert path == seen["artifact_out"]
        return token_counter

    from image_correction import config as runtime_config

    monkeypatch.setattr(runtime_config, "load_runtime_settings", bound)
    monkeypatch.setattr(counter, "counter_artifact", artifact)
    monkeypatch.setattr(runner, "load_run_plan", selected_plan)
    monkeypatch.setattr(lmf, "load_profile", selected_profile)
    monkeypatch.setattr(lmf, "load_inputs", inputs)
    monkeypatch.setattr(counter, "rendered_probe", rendered)
    monkeypatch.setattr(counter, "load_counter", load_counter)
    monkeypatch.setattr(counter, "compare", compare)
    assert counter.main(_counter_arguments()) == 0
    assert seen["artifact"] == Path("scripts/double.gguf")
    assert seen["plan"] == "configs/nondefault-plan.json"
    assert seen["bound"][0] == "configs/dev.yaml"
    assert seen["profile"].as_posix().endswith("/scripts/nondefault-experiment.yaml")
    assert seen["probes"] == [("synthetic probe A", plan), ("synthetic probe B", plan)]
    assert seen["server"] == "http://127.0.0.1:9876" and seen["timeout"] == 3.25
    assert seen["texts"]["row:first"] == "synthetic row A"
    assert seen["texts"]["row:second"] == "synthetic row B"
    assert "row:third" not in seen["texts"]
    assert seen["texts"]["probe:synthetic probe B"] == "synthetic probe B"

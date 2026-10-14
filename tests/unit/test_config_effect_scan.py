"""Scanner behaviour of the ignored-setting detector on small synthetic sources (R-255)."""

from __future__ import annotations

import textwrap
from collections.abc import Collection, Mapping
from typing import Annotated, Literal

import pytest

from tests.support import config_effect_scan as scan

SETTINGS = "image_correction.config.Settings"
CONTRACT = "image_correction.contracts.Contract"


def _run(
    sources: Mapping[str, str],
    watched: Collection[tuple[str, str]],
    *,
    derivations: Collection[str] = (),
    hints: Mapping[str, str] | None = None,
    tools: Collection[str] = (),
) -> tuple[dict[str, scan.Verdict], scan.ScanResult]:
    files = {
        name: (f"image_correction/{name.rpartition('.')[2]}.py", textwrap.dedent(text), False)
        for name, text in sources.items()
    }
    keys = [scan.KeyRef(owner, name) for owner, name in watched]
    result = scan.Scanner(scan.ProjectIndex(files), keys, hints, tools).scan()
    verdicts = scan.evaluate(keys, result, derivations=derivations)
    return {key.ident: verdict for key, verdict in verdicts.items()}, result


CONFIG = """
    class Settings:
        enabled: bool
        limit: int
        label: str
"""


def test_typed_runtime_read_is_effective() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.runtime": """
                from .config import Settings

                def run(settings: Settings) -> int:
                    if settings.enabled:
                        return settings.limit
                    return 0
            """,
        },
        [(SETTINGS, "enabled"), (SETTINGS, "limit"), (SETTINGS, "label")],
    )
    assert verdicts["config.Settings.enabled"].via == "runtime"
    assert verdicts["config.Settings.limit"].via == "runtime"
    assert verdicts["config.Settings.label"].status == "ignored:no-read"


def test_name_collision_with_another_class_never_counts() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.contracts": """
                class Contract:
                    enabled: bool
            """,
            "image_correction.runtime": """
                from .contracts import Contract

                def run(contract: Contract) -> bool:
                    return contract.enabled
            """,
        },
        [(SETTINGS, "enabled"), (CONTRACT, "enabled")],
    )
    assert verdicts["config.Settings.enabled"].status == "ignored:no-read"
    assert verdicts["contracts.Contract.enabled"].effective


def test_validator_read_is_not_an_effect() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": """
                from pydantic import model_validator

                class Settings:
                    limit: int

                    @model_validator(mode="after")
                    def check(self):
                        if self.limit < 0:
                            raise ValueError("limit")
                        return self
            """,
        },
        [(SETTINGS, "limit")],
    )
    assert verdicts["config.Settings.limit"].status == "ignored:validator"


def test_read_in_an_identity_function_is_evidence_only() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.runtime": """
                from .config import Settings

                def settings_digest(settings: Settings) -> str:
                    return str(settings.limit)
            """,
        },
        [(SETTINGS, "limit")],
    )
    assert verdicts["config.Settings.limit"].status == "ignored:evidence"


def test_read_in_a_listed_tool_module_is_not_an_effect() -> None:
    sources = {
        "image_correction.config": CONFIG,
        "image_correction.service_smoke": """
            from .config import Settings

            def run(settings: Settings) -> int:
                return settings.limit
        """,
    }
    watched = [(SETTINGS, "limit")]
    assert _run(sources, watched)[0]["config.Settings.limit"].via == "runtime"
    tool = _run(sources, watched, tools=["image_correction.service_smoke"])[0]
    assert tool["config.Settings.limit"].status == "ignored:tool"


def test_value_assigned_and_never_used_is_dead() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.runtime": """
                from .config import Settings

                def run(settings: Settings) -> None:
                    unused = settings.limit
            """,
        },
        [(SETTINGS, "limit")],
    )
    assert verdicts["config.Settings.limit"].status == "ignored:dead"


CONTRACT_SOURCE = """
    class Contract:
        limit: int
"""


def _hop_sources(consumer: str) -> dict[str, str]:
    return {
        "image_correction.config": CONFIG,
        "image_correction.contracts": CONTRACT_SOURCE,
        "image_correction.runtime": f"""
            from .config import Settings
            from .contracts import Contract

            def build(settings: Settings) -> Contract:
                return Contract(limit=settings.limit)

            {consumer}
        """,
    }


def test_one_hop_counts_only_when_the_destination_is_read() -> None:
    watched = [(SETTINGS, "limit"), (CONTRACT, "limit")]
    read, _ = _run(
        _hop_sources("def use(contract: Contract) -> int:\n                return contract.limit"),
        watched,
    )
    assert read["config.Settings.limit"].via == "hop"
    unread, _ = _run(_hop_sources("pass"), watched)
    assert unread["config.Settings.limit"].status == "ignored:hop-unread"


def test_bulk_copy_is_one_hop_per_shared_field() -> None:
    sources = {
        "image_correction.config": CONFIG,
        "image_correction.contracts": CONTRACT_SOURCE,
        "image_correction.runtime": """
            from .config import Settings
            from .contracts import Contract

            def build(settings: Settings) -> Contract:
                return Contract(**settings.model_dump())

            def use(contract: Contract) -> int:
                return contract.limit
        """,
    }
    verdicts, result = _run(
        sources, [(SETTINGS, "limit"), (SETTINGS, "label"), (CONTRACT, "limit")]
    )
    assert verdicts["config.Settings.limit"].via == "hop"
    # Only the field the destination also declares is copied; ``label`` has no destination.
    assert verdicts["config.Settings.label"].status == "ignored:no-read"
    assert len(result.bulk) == 1


def test_unresolved_receiver_is_reported_and_never_counted() -> None:
    verdicts, result = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.runtime": """
                def run(thing):
                    return thing.limit
            """,
        },
        [(SETTINGS, "limit")],
    )
    assert verdicts["config.Settings.limit"].status == "ignored:no-read"
    assert any(expression == "thing.limit" for _, _, expression, _ in result.unresolved)


def test_parameter_hint_types_an_object_parameter() -> None:
    sources = {
        "image_correction.config": CONFIG,
        "image_correction.runtime": """
            def run(resolved: object) -> int:
                return resolved.limit
        """,
    }
    hinted, _ = _run(sources, [(SETTINGS, "limit")], hints={"resolved": SETTINGS})
    assert hinted["config.Settings.limit"].via == "runtime"
    plain, _ = _run(sources, [(SETTINGS, "limit")])
    assert plain["config.Settings.limit"].status == "ignored:no-read"


DERIVATION_SOURCES = {
    "image_correction.config": """
        class Settings:
            limit: int

            def doubled(self) -> int:
                return self.limit * 2
    """,
    "image_correction.runtime": """
        from .config import Settings

        def run(settings: Settings) -> int:
            return settings.doubled()
    """,
}


def test_reviewed_derivation_counts_only_when_runtime_calls_it() -> None:
    derivation = "image_correction.config.Settings.doubled"
    listed, _ = _run(DERIVATION_SOURCES, [(SETTINGS, "limit")], derivations=[derivation])
    assert listed["config.Settings.limit"].via == "derivation"
    unlisted, _ = _run(DERIVATION_SOURCES, [(SETTINGS, "limit")])
    assert unlisted["config.Settings.limit"].status == "ignored:internal"
    never_called = dict(DERIVATION_SOURCES)
    never_called["image_correction.runtime"] = "def run() -> None:\n    pass\n"
    dead, _ = _run(never_called, [(SETTINGS, "limit")], derivations=[derivation])
    assert dead["config.Settings.limit"].status == "ignored:internal"


def test_base_class_call_credits_the_override() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": """
                class Base:
                    def doubled(self) -> int:
                        return 0

                class Settings(Base):
                    limit: int

                    def doubled(self) -> int:
                        return self.limit * 2
            """,
            "image_correction.runtime": """
                from .config import Base

                def run(settings: Base) -> int:
                    return settings.doubled()
            """,
        },
        [(SETTINGS, "limit")],
        derivations=["image_correction.config.Settings.doubled"],
    )
    assert verdicts["config.Settings.limit"].via == "derivation"


def _wrapper_sources(name_argument: str) -> dict[str, str]:
    return {
        "image_correction.config": CONFIG,
        "image_correction.runtime": f"""
            from .config import Settings

            def _required(api: object, name: str) -> object:
                return getattr(api, name)

            def run(settings: Settings, other: str) -> object:
                return _required(settings, {name_argument})
        """,
    }


def test_getattr_wrapper_with_a_literal_name_is_a_read() -> None:
    verdicts, _ = _run(_wrapper_sources("'limit'"), [(SETTINGS, "limit"), (SETTINGS, "label")])
    assert verdicts["config.Settings.limit"].via == "runtime"
    assert verdicts["config.Settings.label"].status == "ignored:no-read"


def test_getattr_wrapper_with_a_dynamic_name_is_not_a_read() -> None:
    verdicts, _ = _run(_wrapper_sources("other"), [(SETTINGS, "limit")])
    assert verdicts["config.Settings.limit"].status == "ignored:no-read"


def test_enumerate_over_a_typed_container_types_the_loop_variable() -> None:
    verdicts, _ = _run(
        {
            "image_correction.config": CONFIG,
            "image_correction.runtime": """
                from .config import Settings

                def run(items: tuple[Settings, ...]) -> int:
                    total = 0
                    for index, item in enumerate(items):
                        total += item.limit + index
                    return total
            """,
        },
        [(SETTINGS, "limit")],
    )
    assert verdicts["config.Settings.limit"].via == "runtime"


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (Literal["a"], True),
        (Literal["a", "b"], False),
        (str, False),
        (Annotated[Literal["a"], "x"], True),
        (Literal["a"] | None, True),
    ],
)
def test_single_value_literal_detection(annotation: object, expected: bool) -> None:
    assert scan.is_single_value_literal(annotation) is expected

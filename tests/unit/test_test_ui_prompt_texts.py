"""R-267, decision 567: the rewritten prompt text the UI keeps beside the user's label.

Fail-closed invariants: the store writes one create-only file per (run id, case id) under its own
``prompt-texts`` directory (never inside a run directory, so no evidence digest reads it); an id
that is not a plain id, a text that is too large, an existing file or a malformed or foreign file
never yields a replacement text; the R-261 export never carries the text.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.judging_report import report_digest
from image_correction.test_ui.ids import IdRefusedError
from image_correction.test_ui.labels import LabelStore
from image_correction.test_ui.prompt_texts import (
    _DIRECTORY,
    _MAX_FILE_BYTES,
    PROMPT_TEXT_SCHEMA,
    PromptTextStore,
)

RUN, CASE = "ui-run-1", "case-1"


def put(store: PromptTextStore, text: str = "rewritten", enhanced: str | None = None) -> bool:
    return store.write(
        RUN, CASE, job_id="gen-" + "a" * 24, generator_prompt=text, enhanced_prompt=enhanced
    )


def test_a_written_text_reads_back_exactly_with_its_enhanced_twin(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, "caf\u00e9 \U0001f600 \u202e", "enhanced") is True
    assert store.read(RUN, CASE) == {
        "generator_prompt": "caf\u00e9 \U0001f600 \u202e",
        "enhanced_prompt": "enhanced",
    }
    assert put(PromptTextStore(tmp_path), "plain", None) is False  # create-only
    assert store.read(RUN, CASE)["generator_prompt"] == "caf\u00e9 \U0001f600 \u202e"


@pytest.mark.parametrize("text", ["a \ud800 b", "\udfff", "pair 😀 split \ud83d"])
def test_a_text_with_a_lone_surrogate_is_stored_and_read_back_unchanged(
    tmp_path: Path, text: str
) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, text, text) is True  # a UTF-8 encoder would raise here
    assert store.read(RUN, CASE) == {"generator_prompt": text, "enhanced_prompt": text}
    path = tmp_path / _DIRECTORY / RUN / f"{CASE}.json"
    assert path.read_bytes().isascii()


def test_an_enhanced_text_of_none_is_kept_as_none(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, "plain", None)
    assert store.read(RUN, CASE) == {"generator_prompt": "plain", "enhanced_prompt": None}


def test_the_file_lives_under_prompt_texts_beside_the_label_ids_and_outside_any_run(
    tmp_path: Path,
) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store)
    path = tmp_path / _DIRECTORY / RUN / f"{CASE}.json"
    document = json.loads(path.read_text("utf-8"))
    assert document["schema"] == PROMPT_TEXT_SCHEMA
    assert (document["run_id"], document["case_id"]) == (RUN, CASE)
    assert set(document) == {
        "schema",
        "run_id",
        "case_id",
        "job_id",
        "generator_prompt",
        "enhanced_prompt",
        "requirements",
        "requirements_omitted",
        "captured_at",
    }
    assert [item.name for item in tmp_path.iterdir()] == [_DIRECTORY]


def test_an_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, "first")
    assert put(store, "second") is False
    assert store.read(RUN, CASE) == {"generator_prompt": "first", "enhanced_prompt": None}


def test_a_text_over_the_file_bound_is_not_stored(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, "x" * _MAX_FILE_BYTES) is False
    assert store.read(RUN, CASE) is None
    assert not (tmp_path / _DIRECTORY / RUN / f"{CASE}.json").exists()


def test_a_text_just_inside_the_bound_round_trips(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store, "x" * (_MAX_FILE_BYTES - 1_000))
    kept: Any = store.read(RUN, CASE)
    assert len(kept["generator_prompt"]) == _MAX_FILE_BYTES - 1_000


@pytest.mark.parametrize(
    ("run_id", "case_id"),
    [
        ("../x", CASE),
        (RUN, "../x"),
        (RUN, "a/b"),
        ("a\\b", CASE),
        ("UI", CASE),
        ("", CASE),
        (RUN, ""),
        ("ui-run-1\x00", CASE),
        ("C:", CASE),
    ],
)
def test_an_id_that_could_leave_the_directory_is_refused_and_writes_nothing(
    tmp_path: Path, run_id: str, case_id: str
) -> None:
    store = PromptTextStore(tmp_path)
    with pytest.raises(IdRefusedError):
        store.write(run_id, case_id, job_id="j", generator_prompt="x", enhanced_prompt=None)
    assert store.read(run_id, case_id) is None
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=200)
@given(st.text(max_size=40))
def test_property_a_path_is_either_refused_or_a_plain_child_of_the_directory(
    tmp_path: Path, run_id: str
) -> None:
    store = PromptTextStore(tmp_path)
    (tmp_path / _DIRECTORY).mkdir(exist_ok=True)
    try:
        path = store._path(run_id, CASE)
    except IdRefusedError:
        return
    base = (tmp_path / _DIRECTORY).resolve()
    assert path == base / run_id / f"{CASE}.json"
    assert path.parent.parent == base


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b"[]",
        b"null",
        b'{"schema": "other/1"}',
        b'{"schema": "r3-test-ui-prompt-text/1", "run_id": "ui-run-2", "case_id": "case-1",'
        b' "generator_prompt": "x", "enhanced_prompt": null}',
        b'{"schema": "r3-test-ui-prompt-text/1", "run_id": "ui-run-1", "case_id": "case-2",'
        b' "generator_prompt": "x", "enhanced_prompt": null}',
        b'{"schema": "r3-test-ui-prompt-text/1", "run_id": "ui-run-1", "case_id": "case-1",'
        b' "generator_prompt": 5, "enhanced_prompt": null}',
        b'{"schema": "r3-test-ui-prompt-text/1", "run_id": "ui-run-1", "case_id": "case-1",'
        b' "generator_prompt": "x", "enhanced_prompt": 7}',
        b'{"schema": "r3-test-ui-prompt-text/1", "run_id": "ui-run-1", "case_id": "case-1",'
        b' "enhanced_prompt": null}',
        b"\xff\xfe\x00",
    ],
)
def test_a_malformed_or_foreign_file_reads_as_no_text(tmp_path: Path, content: bytes) -> None:
    folder = tmp_path / _DIRECTORY / RUN
    folder.mkdir(parents=True)
    (folder / f"{CASE}.json").write_bytes(content)
    assert PromptTextStore(tmp_path).read(RUN, CASE) is None


def test_the_legacy_sidecar_is_readable_for_its_job_only(tmp_path: Path) -> None:
    store = PromptTextStore(tmp_path)
    assert put(store)
    path = tmp_path / _DIRECTORY / RUN / f"{CASE}.json"
    document = json.loads(path.read_bytes())
    document["schema"] = "r3-test-ui-prompt-text/1"
    for key in ("requirements", "requirements_omitted"):
        del document[key]
    path.write_text(json.dumps(document), encoding="utf-8")
    assert store.read(RUN, CASE, expected_job_id=document["job_id"]) == {
        "generator_prompt": "rewritten",
        "enhanced_prompt": None,
    }
    assert store.read(RUN, CASE, expected_job_id="another-job") is None


def test_an_oversized_sidecar_plan_leaves_the_prompt_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.generation_http_client import RemoteRequirement
    from image_correction.test_ui import prompt_texts

    store = PromptTextStore(tmp_path)
    monkeypatch.setattr(prompt_texts, "_MAX_FILE_BYTES", 512)
    assert store.write(
        RUN,
        CASE,
        job_id="job-1",
        generator_prompt="rewritten",
        enhanced_prompt=None,
        requirements=(RemoteRequirement("r1", "entity", "🦊" * 80, False),),
    )
    assert store.read(RUN, CASE, expected_job_id="job-1") == {
        "generator_prompt": "rewritten",
        "enhanced_prompt": None,
        "requirements_omitted": "sidecar_limit",
    }


def test_an_oversized_file_reads_as_no_text(tmp_path: Path) -> None:
    folder = tmp_path / _DIRECTORY / RUN
    folder.mkdir(parents=True)
    (folder / f"{CASE}.json").write_bytes(b" " * (_MAX_FILE_BYTES + 1))
    assert PromptTextStore(tmp_path).read(RUN, CASE) is None


def test_a_missing_directory_reads_as_no_text_and_creates_nothing(tmp_path: Path) -> None:
    assert PromptTextStore(tmp_path).read(RUN, CASE) is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="creating a symlink needs a privilege on Windows")
def test_a_symlinked_run_directory_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / _DIRECTORY).mkdir()
    (tmp_path / _DIRECTORY / RUN).symlink_to(outside, target_is_directory=True)
    store = PromptTextStore(tmp_path)
    with pytest.raises(IdRefusedError):
        put(store)
    assert list(outside.iterdir()) == []


def test_the_export_carries_no_text_and_does_not_move_with_it(tmp_path: Path) -> None:
    runs, labels, exports = tmp_path / "runs", tmp_path / "labels", tmp_path / "exports"
    case = runs / RUN / CASE
    case.mkdir(parents=True)
    (case / "terminal.json").write_text('{"a": 1}', encoding="utf-8")
    labels.mkdir()
    store = LabelStore(labels, runs, max_note_characters=40)
    store.add(RUN, CASE, verdict="pass", criteria={}, note="n")
    before = report_digest(runs / RUN)
    first = store.export(RUN, exports)
    assert PromptTextStore(tmp_path).write(
        RUN, CASE, job_id="j", generator_prompt="ZQX-secret-text", enhanced_prompt="ZQX-two"
    )
    after = report_digest(runs / RUN)
    second = store.export(RUN, exports)
    assert before == after
    assert b"ZQX" not in first.read_bytes() and b"ZQX" not in second.read_bytes()
    assert json.loads(first.read_text("utf-8")) == json.loads(second.read_text("utf-8"))
    # The label pairs with the text by the same ids and no other key.
    paired: Any = PromptTextStore(tmp_path).read(RUN, CASE)
    assert paired["generator_prompt"] == "ZQX-secret-text"

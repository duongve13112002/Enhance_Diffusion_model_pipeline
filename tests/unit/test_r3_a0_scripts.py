"""CPU tests of the R3-PHASE-A0 measurement scripts (tiny synthetic fixtures, no models).

The scripts live outside ``src`` and import their stdlib helper as ``common``; it is loaded
first under that name so every script binds the same module.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "r3_a0"
_MAP = Path(__file__).resolve().parents[2] / "evaluation-data" / "r3-a0" / "kb-keyword-map-v1.json"


def _load(name: str, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


common = _load("common", "common")
judge = _load("vlm_judge_reader", "r3_a0_vlm_judge_reader")
planner = _load("planner_only", "r3_a0_planner_only")
kb = _load("kb_embedding_compare", "r3_a0_kb_embedding_compare")
label = _load("label_page", "r3_a0_label_page")
score = _load("score_ocr", "r3_a0_score_ocr")
edit = _load("edit_capacity", "r3_a0_edit_capacity")
readers = _load("ocr_readers", "r3_a0_ocr_readers")
agreement = _load("agreement", "r3_a0_agreement")
review = _load("ocr_review", "r3_a0_ocr_review")
confirm = _load("text_confirm_page", "r3_a0_text_confirm_page")
boxes = _load("ocr_boxes", "r3_a0_ocr_boxes")

NOTE = """I. Ignored
1. not a case
II. Generation
1. A man eats pho
2, Vịnh Hạ Long
III. Edit
a) source a
1. Đổi áo
b) source b
1. Cậu bé đội mũ
"""
EXTRA = """IV. Extra generation
1. Golden Bridge at sunrise (tests landmark)
V. Extra edit
c) source c
1. Thêm một cậu bạn (count)
d) no source
1. Source: case II.1 output. Prompt: A man eats pho bo (repeat)
"""


def test_prompt_set_sections_sources_and_grader_notes() -> None:
    cases = common.parse_prompt_set(NOTE, EXTRA)
    assert [case.case_id for case in cases] == [
        "II.1",
        "II.2",
        "III.a.1",
        "III.b.1",
        "IV.1",
        "V.c.1",
        "V.d.1",
    ]
    by_id = {case.case_id: case for case in cases}
    assert by_id["II.2"].text == "Vịnh Hạ Long"
    assert by_id["III.b.1"].source_image == common.EDIT_SOURCES["b"]
    assert by_id["IV.1"].text == "Golden Bridge at sunrise"
    assert by_id["V.c.1"].text == "Thêm một cậu bạn"
    assert by_id["V.d.1"].text == "A man eats pho bo"
    assert by_id["V.d.1"].source_image is None
    flows = {case.case_id.split(".")[0]: set() for case in cases}
    for case in cases:
        flows[case.case_id.split(".")[0]].add(case.flow)
    assert flows == {"II": {"generation"}, "III": {"edit"}, "IV": {"generation"}, "V": {"edit"}}


@pytest.mark.parametrize(
    ("note", "extra", "message"),
    [
        ("III. Edit\n1. orphan\n", "", "outside a subsection"),
        ("II. Gen\n1. a\n1. b\n", "", "duplicate"),
        ("", "V. Extra\nd) x\n1. no prompt field\n", "Prompt:"),
        ("III. Edit\nd) x\n", "V. Extra\nz) bad\n", None),
    ],
)
def test_prompt_set_refuses_malformed_layout(note: str, extra: str, message: str | None) -> None:
    if message is None:
        assert common.parse_prompt_set(note, extra) == []  # 'z)' is not a subsection marker
        return
    with pytest.raises(common.PromptSetError, match=message):
        common.parse_prompt_set(note, extra)


def test_normalisers_and_line_found() -> None:
    assert common.normalize_lenient("Phở Bò, Đà Nẵng!") == "phobodanang"
    assert common.normalize_strict("  Phở\n  Bò ") == "Phở Bò"
    assert common.line_found("PHO BO", "xx phở bò yy", "lenient")
    assert not common.line_found("PHO BO", "xx phở bò yy", "strict")
    assert common.line_found("Phở Bò", "a Phở  Bò b", "strict")
    assert not common.line_found("...", "anything", "lenient")  # empty needle never matches
    with pytest.raises(ValueError, match="unknown text mode"):
        common.line_found("a", "a", "fuzzy")


_TEXT = st.text(alphabet=st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=20)


@given(prefix=_TEXT, needle=_TEXT, suffix=_TEXT)
def test_lenient_match_survives_any_surrounding_text(prefix: str, needle: str, suffix: str) -> None:
    normalised = common.normalize_lenient(needle)
    assert common.line_found(needle, prefix + needle + suffix, "lenient") == bool(normalised)


def test_levenshtein() -> None:
    assert common.levenshtein("kitten", "sitting") == 3
    assert common.levenshtein("", "abc") == 3


def _gt() -> dict:
    return {
        "images": [
            {
                "image_id": "one",
                "lines": [
                    {"text": "Phở Bò", "lenient": "certain", "strict": "certain"},
                    {"text": "Gia Truyền", "lenient": "certain", "strict": "uncertain"},
                    {"text": "??", "lenient": "uncertain", "strict": "uncertain"},
                ],
            },
            {
                "image_id": "two",
                "lines": [{"text": "LANDMARK", "lenient": "certain", "strict": "certain"}],
            },
            {
                "image_id": "three",
                "lines": [{"text": "x", "lenient": "uncertain", "strict": "uncertain"}],
            },
        ]
    }


def test_score_reader_counts_only_certain_lines_and_missing_output() -> None:
    outputs = {"one": "PHO BO\ngia truyen"}
    lenient = common.score_reader(_gt(), outputs, "lenient")
    assert (lenient["found"], lenient["scored_lines"]) == (2, 3)
    assert [image["image_id"] for image in lenient["images"]] == ["one", "two"]
    assert lenient["images"][1] == {
        "image_id": "two",
        "scored_lines": 1,
        "found": 0,
        "missed": ["LANDMARK"],
        "output_present": False,
    }
    strict = common.score_reader(_gt(), outputs, "strict")
    assert (strict["found"], strict["scored_lines"]) == (0, 2)
    assert common.score_reader({"images": []}, {}, "strict")["line_recall"] is None


def test_parse_gold_and_rank_metrics() -> None:
    assert common.parse_gold("none") == ()
    assert common.parse_gold("a, b|c") == (("a",), ("b", "c"))
    with pytest.raises(ValueError, match="empty gold group"):
        common.parse_gold("a,,b")
    ranked = [("x", 0.9), ("b", 0.8), ("a", 0.5), ("c", 0.4)]
    metrics = common.rank_metrics(ranked, (("a",), ("b", "c")), ["x"], [1, 2])
    assert metrics["recall_at"] == {"1": 0.0, "2": 0.5}
    assert metrics["reciprocal_rank"] == 0.5
    assert metrics["margin"] == pytest.approx(0.8 - 0.9)
    assert metrics["forbid_hits"] == ["x"]
    none_metrics = common.rank_metrics(ranked, (), ["c"], [2])
    assert "recall_at" not in none_metrics and none_metrics["forbid_hits"] == []
    assert none_metrics["top_score"] == 0.9


_NAME = st.text(alphabet="abcdefghijklmnopqrstuvwxyz_0123456789", min_size=1, max_size=8)


@given(st.lists(st.lists(_NAME, min_size=1, max_size=3), min_size=1, max_size=4))
def test_parse_gold_round_trips(groups: list[list[str]]) -> None:
    spec = ", ".join("|".join(group) for group in groups)
    assert common.parse_gold(spec) == tuple(tuple(group) for group in groups)


def test_require_inside(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    assert common.require_inside(root, root / "a" / ".." / "a") == (root / "a").resolve()
    with pytest.raises(ValueError, match="outside the project root"):
        common.require_inside(root, root / ".." / "elsewhere")


@given(st.integers(1, 5000), st.integers(1, 5000), st.integers(1, 3000))
def test_target_size_never_enlarges(width: int, height: int, limit: int) -> None:
    new_width, new_height = common.target_size(width, height, limit)
    assert 1 <= new_width <= width and 1 <= new_height <= height
    if max(width, height) <= limit:
        assert (new_width, new_height) == (width, height)
    else:
        assert max(new_width, new_height) <= limit


def test_target_size_refuses_non_positive() -> None:
    with pytest.raises(ValueError):
        common.target_size(0, 10, 10)
    assert common.target_size(3000, 1500, 1536) == (1536, 768)


def test_gpu_sample_parsing_and_unavailable_summary() -> None:
    assert common.parse_gpu_sample("6110, 71, 99") == {
        "memory_used_mib": 6110.0,
        "temperature_c": 71.0,
        "utilization_pct": 99.0,
    }
    assert common.parse_gpu_sample("[N/A], 40, 0") is None
    assert common.parse_gpu_sample("1, 2") is None
    sampler = common.GpuSampler(1.0)
    sampler._executable = None
    assert sampler.sample_once() is None
    assert sampler.summary() == {"status": "unavailable", "reason": "nvidia-smi not found"}
    with pytest.raises(ValueError):
        common.GpuSampler(0)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Pass.", "pass"),
        ("**FAIL** because", "fail"),
        ("unsure", "unsure"),
        ("Yes", "unparsed"),
        ("", "unparsed"),
        (None, "unparsed"),
        ("   ", "unparsed"),
        ("passed", "unparsed"),
    ],
)
def test_parse_answer(reply: str | None, expected: str) -> None:
    assert judge.parse_answer(reply) == expected


def test_image_data_uri_uses_decoded_format(tmp_path: Path) -> None:
    webp = tmp_path / "a.webp"
    Image.new("RGB", (4, 4)).save(webp, format="WEBP")
    misnamed = tmp_path / "b.png"
    Image.new("RGB", (4, 4)).save(misnamed, format="JPEG")
    assert judge.image_data_uri(misnamed).startswith("data:image/jpeg;base64,")
    with pytest.raises(ValueError, match="unsupported image type"):
        judge.image_data_uri(webp)


def test_reader_data_uri_converts_webp_losslessly(tmp_path: Path) -> None:
    import base64
    import io

    webp = tmp_path / "a.webp"
    pixels = Image.new("RGB", (6, 4))
    pixels.putpixel((1, 2), (200, 10, 30))
    pixels.save(webp, format="WEBP", lossless=True)
    uri, size = judge.reader_data_uri(webp, 1536)
    assert size == [6, 4] and uri.startswith("data:image/png;base64,")
    decoded = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    with Image.open(webp) as original:
        assert decoded.convert("RGB").tobytes() == original.convert("RGB").tobytes()
    jpeg = tmp_path / "b.jpg"
    Image.new("RGB", (6, 4)).save(jpeg, format="JPEG")
    assert judge.reader_data_uri(jpeg, 1536) == (judge.image_data_uri(jpeg), [6, 4])
    uri, size = judge.reader_data_uri(jpeg, 3)
    assert size == [3, 2] and uri.startswith("data:image/png;base64,")


def _rubric() -> dict:
    return {
        "judge_protocol": {
            "question_template": "Q: {requirement}?",
            "quality_template": "Quality?",
        },
        "cases": {"c1": {"prompt": "A <b>cat</b>", "requirements": ["a cat", "the cat is black"]}},
        "images": [
            {"image_id": "img-1", "case": "c1", "path": "runs/x/one.png"},
            {"image_id": "img-2", "case": "c1", "path": "runs/x/two.png"},
        ],
    }


def test_judge_questions_one_call_per_requirement_plus_quality() -> None:
    items = judge.judge_questions(_rubric())
    assert len(items) == 6
    assert [item["question_id"] for item in items[:3]] == ["r1", "r2", "quality"]
    assert items[1]["prompt"] == "Q: the cat is black?"
    assert items[2]["prompt"] == "Quality?"


def test_planner_case_selection_and_ledger(tmp_path: Path) -> None:
    cases = common.parse_prompt_set(NOTE, EXTRA)
    assert planner.select_cases(cases, None) == cases
    assert [case.case_id for case in planner.select_cases(cases, ["IV.1", "II.1"])] == [
        "IV.1",
        "II.1",
    ]
    with pytest.raises(SystemExit, match="unknown"):
        planner.select_cases(cases, ["IX.1"])
    with pytest.raises(SystemExit, match="duplicate"):
        planner.select_cases(cases, ["II.1", "II.1"])
    ledger = tmp_path / "ledger.sqlite3"
    assert planner.ledger_counts(ledger) == {}
    with sqlite3.connect(ledger) as connection:
        connection.execute("CREATE TABLE claude_call_reservations (role TEXT, state TEXT)")
        connection.executemany(
            "INSERT INTO claude_call_reservations VALUES (?, ?)",
            [("planner_primary", "completed")] * 2 + [("verifier", "reserved")],
        )
    connection.close()
    after = planner.ledger_counts(ledger)
    assert after == {"planner_primary/completed": 2, "verifier/reserved": 1}
    assert planner.calls_between({}, after) == 3
    assert planner.TASK_CLAUDE_CALL_CEILING == 15


def _kb_map(status: str = "confirmed") -> dict:
    return {
        "status": status,
        "language_groups": {"vi": ["vi"], "other": ["zh", "ja"]},
        "cases": {
            "q1": {"gold": "a, b|c", "forbid": ["d"], "lang": "vi"},
            "q2": {"gold": "none", "lang": "ja"},
        },
    }


def test_keyword_map_validation() -> None:
    folders = ["a", "b", "c", "d"]
    parsed = kb.validate_map(_kb_map(), ["q1", "q2"], folders)
    assert parsed["q1"] == {
        "gold": (("a",), ("b", "c")),
        "forbid": ("d",),
        "optional": (),
        "group": "vi",
    }
    assert parsed["q2"] == {"gold": (), "forbid": (), "optional": (), "group": "other"}
    optional = _kb_map()
    optional["cases"]["q2"]["optional"] = ["c"]
    assert kb.validate_map(optional, ["q1", "q2"], folders)["q2"]["optional"] == ("c",)
    for bad, message in ((["e"], "unknown folders"), (["a"], "optional"), (["d"], "optional")):
        broken = _kb_map()
        broken["cases"]["q1"]["optional"] = bad
        with pytest.raises(SystemExit, match=message):
            kb.validate_map(broken, ["q1", "q2"], folders)
    with pytest.raises(SystemExit, match="confirmed"):
        kb.validate_map(_kb_map("draft"), ["q1", "q2"], folders)
    with pytest.raises(SystemExit, match="exactly"):
        kb.validate_map(_kb_map(), ["q1"], folders)
    with pytest.raises(SystemExit, match="unknown folders"):
        kb.validate_map(_kb_map(), ["q1", "q2"], ["a", "b", "c"])
    clash = _kb_map()
    clash["cases"]["q1"]["forbid"] = ["a"]
    with pytest.raises(SystemExit, match="both gold and forbidden"):
        kb.validate_map(clash, ["q1", "q2"], folders)
    stray = _kb_map()
    stray["cases"]["q2"]["lang"] = "fr"
    with pytest.raises(SystemExit, match="no language group"):
        kb.validate_map(stray, ["q1", "q2"], folders)
    overlap = _kb_map()
    overlap["language_groups"]["vi"] = ["vi", "ja"]
    with pytest.raises(SystemExit, match="more than one"):
        kb.validate_map(overlap, ["q1", "q2"], folders)
    missing = _kb_map()
    del missing["language_groups"]
    with pytest.raises(SystemExit, match="language_groups"):
        kb.validate_map(missing, ["q1", "q2"], folders)


def test_score_case_drops_optional_folders() -> None:
    entry = {"gold": (("g",),), "forbid": ("f",), "optional": ("opt",), "group": "en"}
    ranked = [("opt", 0.9), ("g", 0.8), ("f", 0.5), ("x", 0.1)]
    row = kb.score_case(ranked, entry, [1])
    assert row["metrics"]["reciprocal_rank"] == 1.0
    assert row["metrics"]["recall_at"]["1"] == 1.0
    assert row["top5"][0] == ["opt", 0.9]
    plain = kb.score_case(ranked, {**entry, "optional": ()}, [1])
    assert plain["metrics"]["reciprocal_rank"] == 0.5
    assert plain["metrics"]["recall_at"]["1"] == 0.0


# The knowledge-base folders under data/requirement_experiment/database (data is untracked).
_KB_FOLDERS = (
    "Hon_trong_mai",
    "Vinh_ha_long",
    "ao_ngu_than_nam",
    "ao_ngu_than_nu",
    "ao_tu_than",
    "banh_bot_loc",
    "cau_vang",
    "hau_dong",
    "khan_dong",
    "landmark81",
    "luc_quan_da_chien_nam",
    "luc_quan_da_chien_nu",
    "luc_quan_mua_xuanhe_nam",
    "luc_quan_xuan_he_nu",
    "pho_bo",
    "quan_hieu_luc_quan",
)


def test_tracked_keyword_map_parses() -> None:
    raw = json.loads(_MAP.read_text(encoding="utf-8"))
    assert raw["status"] == "confirmed"
    parsed = kb.validate_map(raw, list(raw["cases"]), _KB_FOLDERS)
    assert len(parsed) == 70
    assert parsed["IV.17"]["optional"] == ("luc_quan_da_chien_nam", "luc_quan_da_chien_nu")
    assert len(parsed["II.11"]["gold"][1]) == 4


def test_kb_record_cosine_and_aggregate(tmp_path: Path) -> None:
    folder = tmp_path / "pho_bo"
    folder.mkdir()
    (folder / "infor.txt").write_text("﻿Phở bò\n\nMón ăn\nquốc dân\n", encoding="utf-8")
    assert kb.read_folder_record(folder) == ("Phở bò", "Món ăn quốc dân")
    (folder / "infor.txt").write_text("only a label\n", encoding="utf-8")
    with pytest.raises(ValueError, match="description"):
        kb.read_folder_record(folder)
    assert kb.cosine((1.0, 0.0), (1.0, 0.0)) == pytest.approx(1.0)
    assert kb.cosine((1.0, 0.0), (0.0, 2.0)) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        kb.cosine((0.0, 0.0), (1.0, 0.0))
    ranked = [("a", 0.9), ("b", 0.2)]
    rows = [
        {"gold": [["a"]], "metrics": common.rank_metrics(ranked, (("a",),), (), [1])},
        {"gold": [], "metrics": common.rank_metrics(ranked, (), ("a",), [1])},
    ]
    rows[0]["group"], rows[1]["group"] = "vi", "other"
    grouped = kb.aggregate_by_group(rows, [1])
    assert set(grouped["by_language_group"]) == {"vi", "other"}
    assert grouped["by_language_group"]["other"]["gold_queries"] == 0
    summary = grouped["all"]
    assert summary["recall_at"] == {"1": 1.0} and summary["mrr"] == 1.0
    assert summary["none_top_score_max"] == 0.9 and summary["forbid_hit_queries"] == 1
    assert summary["mean_margin"] == pytest.approx(0.7) and summary["negative_margin_queries"] == 0


def test_label_page_escapes_text_and_omits_certain_lines(tmp_path: Path) -> None:
    root = tmp_path
    for relative in ("runs/x/one.png", "runs/x/two.png", "data/kb/sign.png", "data/kb/plain.png"):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (4, 4)).save(root / relative)
    page_dir = root / "runs" / "labels"
    page_dir.mkdir()
    ground_truth = {
        "image_root": "data/kb",
        "images": [
            {
                "image_id": "sign",
                "path": "sign.png",
                "lines": [
                    {
                        "text": "<i>Phở</i>",
                        "lenient": "certain",
                        "strict": "uncertain",
                        "note": "n",
                    },
                    {"text": "CERTAIN-ONLY", "lenient": "certain", "strict": "certain"},
                ],
            },
            {
                "image_id": "plain",
                "path": "plain.png",
                "lines": [
                    {"text": "ALSO-CERTAIN", "lenient": "certain", "strict": "certain"},
                ],
            },
        ],
    }
    page = label.build_page(_rubric(), ground_truth, "r" * 64, "g" * 64, root, page_dir)
    assert "A &lt;b&gt;cat&lt;/b&gt;" in page and "<b>cat</b>" not in page
    assert "&lt;i&gt;Phở&lt;/i&gt;" in page
    assert "CERTAIN-ONLY" not in page and "ALSO-CERTAIN" not in page
    assert 'src="../x/one.png"' in page and 'src="../../data/kb/sign.png"' in page
    assert page.count('type="radio"') == 2 * 3 * 3 + 3
    assert 'name="a|img-1|quality"' in page and 'name="b|sign|0|text"' in page
    (root / "runs/x/two.png").unlink()
    with pytest.raises(FileNotFoundError):
        label.build_page(_rubric(), ground_truth, "r" * 64, "g" * 64, root, page_dir)


def test_score_ocr_read_outputs(tmp_path: Path) -> None:
    path = tmp_path / "reader.jsonl"
    rows = [
        {"kind": "header"},
        {"kind": "image", "image_id": "a", "text": "TEXT", "error": None, "seconds": 2.0},
        {"kind": "image", "image_id": "b", "text": "", "error": None, "seconds": 1.0},
        {"kind": "image", "image_id": "c", "text": None, "error": "boom", "seconds": None},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    outputs, facts = score.read_outputs(path)
    assert outputs == {"a": "TEXT"}
    assert (
        facts["errors"],
        facts["seconds_total"],
        facts["seconds_max"],
        facts["images_with_text"],
    ) == (1, 3.0, 2.0, 1)


@given(st.integers(1, 64), st.integers(1, 64), st.integers(0, 32), st.integers(0, 32))
def test_pad_box_centres_on_canvas(width: int, height: int, extra_w: int, extra_h: int) -> None:
    canvas = (width + extra_w, height + extra_h)
    left, top, right, bottom = edit.pad_box(width, height, canvas)
    assert left + width + right == canvas[0] and top + height + bottom == canvas[1]
    assert 0 <= right - left <= 1 and 0 <= bottom - top <= 1


@given(st.integers(1, 4000), st.integers(1, 4000), st.integers(1, 2000), st.integers(1, 2000))
def test_fit_size_shrinks_only_and_fits(width: int, height: int, cw: int, ch: int) -> None:
    fitted = edit.fit_size(width, height, (cw, ch))
    assert fitted[0] <= max(1, min(width, cw)) and fitted[1] <= max(1, min(height, ch))
    if width <= cw and height <= ch:
        assert fitted == (width, height)


def test_fit_and_pad_writes_a_copy_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        edit.pad_box(10, 5, (9, 9))
    assert edit.fit_size(1300, 1300, (1536, 1120)) == (1120, 1120)
    assert edit.fit_size(1300, 1300, (1312, 1312)) == (1300, 1300)
    source = tmp_path / "src.png"
    image = Image.new("RGB", (2, 3), (10, 20, 30))
    image.putpixel((0, 0), (200, 0, 0))
    image.save(source)
    before = source.read_bytes()
    facts = edit.fit_and_pad(source, tmp_path / "pad.png", (5, 5))
    assert source.read_bytes() == before
    assert facts["padding_ltrb"] == [1, 1, 2, 1] and facts["padded_size"] == [5, 5]
    assert facts["fitted_size"] == [2, 3] and facts["resample"] is None
    with Image.open(tmp_path / "pad.png") as padded:
        assert padded.size == (5, 5)
        assert padded.getpixel((0, 0)) == (200, 0, 0)  # corner replicated from the edge
    with pytest.raises(FileExistsError):
        edit.fit_and_pad(source, tmp_path / "pad.png", (5, 5))
    Image.new("RGB", (8, 8), (10, 20, 30)).save(tmp_path / "big.png")
    facts = edit.fit_and_pad(tmp_path / "big.png", tmp_path / "wide.png", (6, 4))
    assert facts["fitted_size"] == [4, 4] and facts["resample"] == "lanczos"
    assert facts["padding_ltrb"] == [1, 0, 1, 0]
    with Image.open(tmp_path / "wide.png") as padded:
        assert padded.size == (6, 4)


def test_ocr_reader_environment_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for name in (
        "HF_HOME",
        "HF_HUB_CACHE",
        "XDG_CACHE_HOME",
        "TORCH_HOME",
        "TEMP",
        "TMP",
        "MODEL_CACHE_DIR",
    ):
        monkeypatch.setenv(name, str(root / ".cache" / name.lower()))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    assert set(readers.check_environment(root, "surya")) >= {"MODEL_CACHE_DIR", "TEMP"}
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    with pytest.raises(SystemExit, match="HF_HUB_OFFLINE"):
        readers.check_environment(root, "paddleocr_vl")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TEMP", str(tmp_path / "outside"))
    with pytest.raises(ValueError, match="outside the project root"):
        readers.check_environment(root, "paddleocr_vl")
    monkeypatch.delenv("MODEL_CACHE_DIR")
    monkeypatch.setenv("TEMP", str(root / "t"))
    with pytest.raises(SystemExit, match="MODEL_CACHE_DIR"):
        readers.check_environment(root, "surya")


@pytest.mark.parametrize(
    "module", [judge, planner, kb, label, score, edit, readers, agreement, review, confirm]
)
def test_every_cli_value_is_required(
    module: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        module.main([])
    assert raised.value.code == 2
    assert "required" in capsys.readouterr().err


def test_cli_refuses_non_positive_sizes(tmp_path: Path) -> None:
    base = ["--project-root", str(tmp_path), "--profile", "p", "--data-root", "d", "--out", "o"]
    with pytest.raises(SystemExit) as raised:
        kb.main([*base, "--keyword-map", "m", "--backend", "qwen3", "--ks", "0"])
    assert raised.value.code == 2
    sizes = ["--canvas", "1536", "0", "--flux-timeout-seconds", "1"]
    sizes += ["--reference-long-side", "1536"]
    with pytest.raises(SystemExit) as raised:
        edit.main(
            [*base, "--case-id", "x", "--flux-route-id", "r", *sizes, "--sample-seconds", "1"]
        )
    assert raised.value.code == 2
    assert not (tmp_path / "o").exists()


def test_clopper_pearson_known_values() -> None:
    # Closed forms at the edges; the k=5, n=10 interval is the textbook (0.1871, 0.8129).
    assert agreement.clopper_pearson(0, 10, 0.05) == pytest.approx((0.0, 1 - 0.025**0.1))
    assert agreement.clopper_pearson(10, 10, 0.05) == pytest.approx((0.025**0.1, 1.0))
    assert agreement.clopper_pearson(5, 10, 0.05) == pytest.approx((0.1871, 0.8129), abs=1e-4)
    assert agreement.one_sided(10, 10, 0.05)[0] == pytest.approx(0.05**0.1)


@given(st.integers(1, 120).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))))
def test_clopper_pearson_solves_its_tail_equations(case: tuple[int, int]) -> None:
    k, n = case
    lower, upper = agreement.clopper_pearson(k, n, 0.05)
    assert 0 <= lower <= k / n <= upper <= 1
    if k:
        assert 1 - agreement.binomial_cdf(k - 1, n, lower) == pytest.approx(0.025, abs=1e-9)
    if k < n:
        assert agreement.binomial_cdf(k, n, upper) == pytest.approx(0.025, abs=1e-9)
    mirror = agreement.clopper_pearson(n - k, n, 0.05)
    assert (lower, upper) == pytest.approx((1 - mirror[1], 1 - mirror[0]), abs=1e-9)


@pytest.mark.parametrize(
    ("k", "n", "alpha"), [(1, 0, 0.05), (3, 2, 0.05), (-1, 2, 0.05), (1, 2, 1)]
)
def test_clopper_pearson_refuses_bad_input(k: int, n: int, alpha: float) -> None:
    with pytest.raises(ValueError):
        agreement.clopper_pearson(k, n, alpha)


def test_intent_follows_the_rubric_rule() -> None:
    assert agreement.intent(["pass", "pass"]) == "pass"
    assert agreement.intent(["pass", "unsure", "fail"]) == "fail"
    assert agreement.intent(["pass", "unsure"]) == "unsure"
    for bad in ([], ["pass", "yes"]):
        with pytest.raises(ValueError):
            agreement.intent(bad)


def test_judge_answers_count_failed_calls_as_unsure_and_refuse_duplicates() -> None:
    rows = [
        {"image_id": "i", "question_id": "r1", "answer": "pass", "error": None},
        {"image_id": "i", "question_id": "r2", "answer": "Pass.", "error": None},
        {"image_id": "i", "question_id": "r3", "answer": "fail", "error": "timeout"},
    ]
    assert agreement.judge_answers(rows) == {
        ("i", "r1"): "pass",
        ("i", "r2"): "unsure",
        ("i", "r3"): "unsure",
    }
    with pytest.raises(ValueError, match="duplicate"):
        agreement.judge_answers(rows + rows[:1])


_RUBRIC = {
    "cases": {"c": {"requirements": ["red shirt", "two dogs"]}},
    "images": [{"image_id": "x", "case": "c"}, {"image_id": "y", "case": "c"}],
}


def test_compare_excludes_unsure_and_lists_every_disagreement() -> None:
    judge_side = {
        ("x", "r1"): "pass",
        ("x", "r2"): "pass",
        ("x", "quality"): "fail",
        ("y", "r1"): "unsure",
        ("y", "r2"): "fail",
    }
    labels = {"a|x|0": "pass", "a|x|1": "fail", "a|x|quality": "pass", "a|y|0": "pass"}
    report = agreement.compare(_RUBRIC, judge_side, labels, 0.05, 0.85)
    requirements = report["requirements"]
    # x|0 agrees, x|1 is a false pass, y|0 and y|1 (unlabelled) are unsure.
    assert (requirements["items"], requirements["decided"], requirements["agree"]) == (4, 2, 1)
    assert (requirements["false_pass"], requirements["excluded_unsure"]) == (1, 2)
    assert requirements["verdict"] == "below" or requirements["verdict"] == "undetermined"
    assert [(d["image_id"], d["index"]) for d in report["disagreements"]["requirements"]] == [
        ("x", 1)
    ]
    assert report["disagreements"]["requirements"][0]["requirement"] == "two dogs"
    # Intent: x judge pass vs user fail; y judge fail vs user unsure (excluded).
    assert report["intent_met"]["decided"] == 1 and report["intent_met"]["agree"] == 0
    assert report["quality"]["decided"] == 1 and report["quality"]["false_reject"] == 1
    assert set(report["missing_or_unlabelled"]) == {"a|y|1", "a|y|quality"}


def test_tally_verdict_uses_one_sided_bounds() -> None:
    pairs = [{"judge": "pass", "user": "pass"}] * 60
    assert agreement._tally(pairs, 0.05, 0.85)["verdict"] == "meets"  # lower 0.951
    assert agreement._tally(pairs[:10], 0.05, 0.85)["verdict"] == "undetermined"  # 0.741
    wrong = [{"judge": "pass", "user": "fail"}] * 30 + pairs[:30]
    assert agreement._tally(wrong, 0.05, 0.85)["verdict"] == "below"
    assert agreement._tally([], 0.05, 0.85)["agreement"] is None


def test_agreement_cli_refuses_foreign_rubric_or_labels(tmp_path: Path) -> None:
    rubric = tmp_path / "rubric.json"
    rubric.write_text(json.dumps(_RUBRIC), encoding="utf-8")
    sha = common.sha256_file(rubric)
    labels = tmp_path / "labels.json"
    judge_file = tmp_path / "judge.jsonl"
    judge_file.write_text(
        json.dumps({"image_id": "x", "question_id": "r1", "answer": "pass"}) + "\n",
        encoding="utf-8",
    )
    base = ["--project-root", str(tmp_path), "--rubric", str(rubric), "--labels", str(labels)]
    base += ["--judge", str(judge_file), "--alpha", "0.05", "--target", "0.85"]
    base += ["--output", str(tmp_path / "out.json")]
    labels.write_text(json.dumps({"rubric_sha256": "0" * 64, "labels": {}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="frozen sha256"):
        agreement.main([*base, "--rubric-sha256", "0" * 64 + "1"])
    with pytest.raises(SystemExit, match="labels were not made"):
        agreement.main([*base, "--rubric-sha256", sha])
    assert not (tmp_path / "out.json").exists()
    labels.write_text(
        json.dumps({"rubric_sha256": sha, "labels": {"a|x|0": "pass"}}), encoding="utf-8"
    )
    assert agreement.main([*base, "--rubric-sha256", sha]) == 0
    written = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert written["requirements"]["agree"] == 1 and written["labels_sha256"]
    with pytest.raises(SystemExit) as raised:
        agreement.main([*base, "--rubric-sha256", sha, "--alpha", "1"])
    assert raised.value.code == 2


def _gt_line(text: str, lenient: str, strict: str) -> dict[str, str]:
    return {"text": text, "lenient": lenient, "strict": strict}


_GT = {
    "images": [
        {
            "image_id": "p",
            "lines": [
                _gt_line("Bernie", "certain", "certain"),
                _gt_line("Baby Fashion", "certain", "certain"),
                _gt_line("BERNIE KIDS", "certain", "uncertain"),
                _gt_line("Hồng Hạnh", "certain", "uncertain"),
                _gt_line("[Han-Nom calligraphy]", "uncertain", "uncertain"),
                _gt_line("PHAN TÙNG", "uncertain", "uncertain"),
                _gt_line("Sơn Cường", "uncertain", "uncertain"),
            ],
        }
    ]
}


def test_build_v2_applies_each_label_kind() -> None:
    labels = {
        "b|p|2": "wrong",
        "b|p|2|text": "BERNIE \\n Baby Fashion",
        "b|p|3": "correct",
        "b|p|4": "correct",
        "b|p|5": "illegible",
    }
    v2, changes = review.build_v2(_GT, labels, "v1sha", set())
    lines = [(line["text"], line["lenient"], line["strict"]) for line in v2["images"][0]["lines"]]
    assert lines == [
        ("Bernie", "certain", "certain"),
        ("Baby Fashion", "certain", "certain"),
        ("BERNIE", "duplicate", "certain"),  # same as Bernie without case only
        ("Hồng Hạnh", "certain", "certain"),
        ("[Han-Nom calligraphy]", "placeholder", "placeholder"),
        ("PHAN TÙNG", "low_legibility", "low_legibility"),
        ("Sơn Cường", "uncertain", "uncertain"),  # unlabelled stays uncertain
    ]
    assert changes[0]["merged_duplicates"] == ["Baby Fashion"]
    assert changes[0]["user_text"] == "BERNIE \\n Baby Fashion"
    assert changes[3]["low_legibility"] is True and "b|p|5" in v2["origin"]
    assert "v1sha" in v2["origin"] and _GT["images"][0]["lines"][2]["text"] == "BERNIE KIDS"
    assert common.score_reader(v2, {"p": "BERNIE"}, "strict")["scored_lines"] == 4
    view = review.with_low_legibility(v2)
    assert common.score_reader(view, {"p": "PHAN TUNG"}, "lenient")["scored_lines"] == 4
    assert common.score_reader(view, {"p": "PHAN TÙNG"}, "strict")["found"] == 1
    assert v2["images"][0]["lines"][5]["strict"] == "low_legibility"  # the view is a copy


def test_build_v2_keeps_the_user_text_verbatim_and_flags_low_legibility() -> None:
    labels = {"b|p|6": "wrong", "b|p|6|text": "Ự HAO \\n Sơn Cường 16"}
    v2, changes = review.build_v2(_GT, labels, "v1sha", {"b|p|6"})
    added = v2["images"][0]["lines"][6:]
    assert [line["text"] for line in added] == ["Ự HAO", "Sơn Cường 16"]
    assert all(line["strict"] == line["lenient"] == "low_legibility" for line in added)
    assert all(line["low_legibility"] for line in added)
    view_lines = review.with_low_legibility(v2)["images"][0]["lines"][6:]
    assert [line["strict"] for line in view_lines] == ["certain", "certain"]
    assert changes[0]["v2_lines"][1]["text"] == "Sơn Cường 16"
    v2, _ = review.build_v2(_GT, labels, "v1sha", set())
    assert v2["images"][0]["lines"][7]["strict"] == "certain"


def test_build_v2_dedupes_across_two_corrections_of_one_image() -> None:
    labels = {"b|p|5": "wrong", "b|p|5|text": "NEW", "b|p|6": "wrong", "b|p|6|text": "new"}
    v2, changes = review.build_v2(_GT, labels, "v1sha", set())
    texts = [(line["text"], line["lenient"]) for line in v2["images"][0]["lines"]]
    assert ("NEW", "certain") in texts and ("new", "duplicate") in texts
    labels = {"b|p|5": "wrong", "b|p|5|text": "NEW", "b|p|6": "wrong", "b|p|6|text": "NEW"}
    _, changes = review.build_v2(_GT, labels, "v1sha", set())
    assert changes[1]["v2_lines"] == [] and changes[1]["merged_duplicates"] == ["NEW"]


@pytest.mark.parametrize(
    ("labels", "low", "message"),
    [
        ({"b|p|0": "correct"}, set(), "not uncertain"),
        ({"b|p|5": "wrong"}, set(), "without the right text"),
        ({"b|p|5": "wrong", "b|p|5|text": " \\n "}, set(), "without the right text"),
        ({"b|p|5": "maybe"}, set(), "unknown label"),
        ({"b|p|9": "correct"}, set(), "does not have"),
        ({"b|q|0": "correct"}, set(), "does not have"),
        ({}, {"b|p|9"}, "does not have"),
        ({}, {"b|p|5|text"}, "does not have"),
        ({}, {"b|p|6"}, "needs a user label"),
    ],
)
def test_build_v2_refuses_labels_that_do_not_fit(
    labels: dict[str, str], low: set[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        review.build_v2(_GT, labels, "v1sha", low)


def test_missing_candidates_lists_only_text_the_ground_truth_lacks() -> None:
    v2, _ = review.build_v2(_GT, {"b|p|4": "correct"}, "v1sha", set())
    outputs = {
        "surya": {"p": "Bernie<br>BERNIE KIDS\nHồng Hạnh\n書\n漢字文\nBaby"},
        "vlm": {"p": "bernie kids", "other": "x"},
    }
    rows, misreads = review.missing_candidates(v2, outputs, 0.5)
    # "BERNIE KIDS" is in v1 only as the line itself, so it is not a candidate here; the
    # placeholder never counts as known text, so the Han-Nom reading is listed.
    assert [row["lenient_form"] for row in rows] == ["漢字文"] and misreads == []
    assert rows[0]["readers"] == {"surya": "漢字文"} and rows[0]["similarity"] < 0.5
    shrunk, _ = review.build_v2(
        _GT, {"b|p|2": "wrong", "b|p|2|text": "BERNIE \\n Baby Fashion"}, "v1sha", set()
    )
    rows, _ = review.missing_candidates(shrunk, outputs, 0.5)
    kids = [row for row in rows if row["lenient_form"] == "berniekids"]
    assert kids and kids[0]["readers"] == {"surya": "BERNIE KIDS", "vlm": "bernie kids"}
    assert kids[0]["unmatched"] == "kids"
    # A reader line made only of known lines, or of a fragment of one, is not a candidate.
    only_known = {"r": {"p": "Bernie Baby Fashion\nFashi\n<b>Bernie</b>\nNONE"}}
    assert review.missing_candidates(shrunk, only_known, 0.5) == ([], [])


def test_missing_candidates_split_misreads_by_similarity() -> None:
    outputs = {"r": {"p": "Hong Hanb\nTANKING CO"}}
    new, misreads = review.missing_candidates(_GT, outputs, 0.8)
    assert [row["unmatched"] for row in misreads] == ["honghanb"]  # 7/8 like honghanh
    assert misreads[0]["nearest_ground_truth"] == "honghanh"
    assert misreads[0]["similarity"] == pytest.approx(0.875)
    assert [row["unmatched"] for row in new] == ["tankingco"]
    new, misreads = review.missing_candidates(_GT, outputs, 0.9)
    assert len(new) == 2 and misreads == []
    new, _ = review.missing_candidates(_GT, {"r": {"unknown": "ABC"}}, 0.5)
    assert new[0]["nearest_ground_truth"] is None and new[0]["similarity"] == 0.0


def test_reader_lines_drop_markup_and_the_no_text_answer() -> None:
    assert review.reader_lines("<b>300</b><br/>A <i>b</i>\n NONE \n\nNONE!") == [
        "300",
        "A b",
        "NONE!",
    ]
    assert f"answer exactly: {review.NO_TEXT_ANSWER}" in judge.READER_PROMPT
    assert review.similarity("", "") == 1.0 and review.similarity("ab", "") == 0.0


def test_text_without_ground_truth_needs_every_reader() -> None:
    script_only = {"image_id": "s", "lines": [_gt_line("[seal]", "placeholder", "placeholder")]}
    gt = {"images": [_GT["images"][0], {"image_id": "e", "lines": []}, script_only]}
    outputs = {"a": {"p": "t", "e": "t", "f": "t", "s": "t"}, "b": {"e": "t", "f": "t", "s": "t"}}
    assert review.text_without_ground_truth(gt, outputs) == ["e", "f", "s"]
    outputs["b"]["s"] = "NONE"  # the no-text answer is not text
    assert review.text_without_ground_truth(gt, outputs) == ["e", "f"]
    assert review.text_without_ground_truth(gt, {}) == []


def test_ocr_review_cli_refuses_labels_for_another_ground_truth(tmp_path: Path) -> None:
    gt = tmp_path / "gt.json"
    gt.write_text(json.dumps(_GT), encoding="utf-8")
    labels = tmp_path / "labels.json"
    reader_file = tmp_path / "r.jsonl"
    row = {"kind": "image", "image_id": "p", "text": "Bernie\nXYZ", "error": None}
    reader_file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    argv = ["--project-root", str(tmp_path), "--ground-truth", str(gt), "--labels", str(labels)]
    argv += ["--reader", "surya", str(reader_file), "--out-dir", str(tmp_path / "o")]
    for bad in ("0", "1.5"):
        with pytest.raises(SystemExit) as raised:
            review.main([*argv, "--low-legibility", "--misread-similarity", bad])
        assert raised.value.code == 2
    argv += ["--misread-similarity", "0.5"]
    labels.write_text(json.dumps({"ground_truth_sha256": "0" * 64, "labels": {}}), "utf-8")
    with pytest.raises(SystemExit, match="not made against"):
        review.main([*argv, "--low-legibility"])
    assert not (tmp_path / "o").exists()
    sha = common.sha256_file(gt)
    labels.write_text(
        json.dumps(
            {
                "ground_truth_sha256": sha,
                "labels": {"b|p|5": "illegible", "b|p|6": "wrong", "b|p|6|text": "Sơn"},
            }
        ),
        "utf-8",
    )
    with pytest.raises(ValueError, match="needs a user label"):
        review.main([*argv, "--low-legibility", "b|p|3"])
    assert not (tmp_path / "o").exists()
    assert review.main([*argv, "--low-legibility", "b|p|6"]) == 0
    result = json.loads((tmp_path / "o" / "review.json").read_text(encoding="utf-8"))
    assert result["v1_sha256"] == sha and result["missing_candidates"][0]["lenient_form"] == "xyz"
    written = json.loads((tmp_path / "o" / "ocr-ground-truth-v2.json").read_text("utf-8"))
    assert [line["strict"] for line in written["images"][0]["lines"][5:]] == [
        "low_legibility",
        "low_legibility",
    ]
    assert b"\r\n" not in (tmp_path / "o" / "ocr-ground-truth-v2.json").read_bytes()
    view_name = "ocr-ground-truth-v2-with-low-legibility.json"
    view = json.loads((tmp_path / "o" / view_name).read_text("utf-8"))
    assert view["images"][0]["lines"][6]["strict"] == "certain"
    with pytest.raises(FileExistsError):
        review.main([*argv, "--low-legibility"])


def _candidate(form: str, **readers: str) -> dict[str, object]:
    return {"image_id": "p", "lenient_form": form, "readers": readers}


_CANDIDATES = [
    _candidate("xuong", surya="Xuong", vlm="XUONG"),
    _candidate("tanmid0", surya="TANMID0"),
    _candidate("abc", surya="abc"),
    _candidate("def", surya="def"),
    _candidate("ghi", surya="ghi"),
]


def _confirmation(**overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schema": review.CONFIRM_SCHEMA,
        "ground_truth_sha256": "g" * 64,
        "review_sha256": "r" * 64,
        "candidates": {
            "p|xuong": {"answer": "present", "text": " "},
            "p|tanmid0": {"answer": "present", "text": "TANMIDO \\n Bernie"},
            "p|abc": {"answer": "absent", "text": "ABC"},
            "p|ghi": {"answer": "unsure", "text": ""},
        },
        "missing_text": {"p": "Phở Bò\nTANMIDO\n"},
    }
    return {**document, **overrides}


def test_build_v3_applies_each_answer_kind() -> None:
    v2, _ = review.build_v2(_GT, {"b|p|5": "illegible"}, "v1sha", set())
    v3, report = review.build_v3(v2, _confirmation(), _CANDIDATES, "g" * 64, "r" * 64)
    added = [(line["text"], line["lenient"], line["strict"]) for line in v3["images"][0]["lines"]]
    assert added[len(v2["images"][0]["lines"]) :] == [
        ("Xuong", "certain", "uncertain"),  # presence confirmed, reader spelling unconfirmed
        ("TANMIDO", "certain", "certain"),  # the user's text, not the reader's
        ("Phở Bò", "certain", "certain"),  # typed missing text, a real newline splits
    ]
    assert report["added"][1]["merged_duplicates"] == ["Bernie"]
    assert report["added"][2]["merged_duplicates"] == ["TANMIDO"]  # already added above
    assert report["not_added"] == [
        {"candidate": "p|abc", "answer": "absent", "typed_text": "ABC"},
        {"candidate": "p|ghi", "answer": "unsure", "typed_text": ""},
    ]
    assert [row["candidate"] for row in report["unanswered"]] == ["p|def"]
    assert v3["images"][0]["lines"][5]["strict"] == "low_legibility"  # v2 flag kept
    assert v3["schema"] == "r3-a0-ocr-ground-truth-v3" and "g" * 64 in v3["origin"]
    view = review.with_low_legibility(v3)
    assert view["schema"] == "r3-a0-ocr-ground-truth-v3-with-low-legibility"
    assert len(v2["images"][0]["lines"]) == 7  # v2 untouched
    assert common.score_reader(v3, {"p": "xuong phở bò"}, "lenient")["found"] == 2


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"schema": "r3-a0-user-labels-v1"}, "is not r3-a0-text-confirm-v1"),
        ({"ground_truth_sha256": "x"}, "against this ground truth"),
        ({"review_sha256": "x"}, "against this review"),
        ({"candidates": {"p|zzz": {"answer": "present"}}}, "not on the page"),
        ({"candidates": {}, "missing_text": {"q": "X"}}, "not on the page"),
        ({"candidates": {"p|abc": {"answer": "maybe"}}}, "unknown answer"),
        ({"candidates": []}, "must be objects"),
        ({"candidates": {"p|abc": "present"}}, "must be an object"),
    ],
)
def test_build_v3_refuses_answers_that_do_not_fit(
    overrides: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        review.build_v3(_GT, _confirmation(**overrides), _CANDIDATES, "g" * 64, "r" * 64)


def _jsonl(path: Path, *rows: dict[str, object]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
    return path


def _boxed_line(text: str, box: list[float]) -> dict[str, object]:
    return {"text": text, "bbox": box}


# Surya-like re-run of image p at half size (100x50 input for the 200x100 image).
_RERUN_LINES = [
    _boxed_line("Xuong", [10, 10, 30, 20]),
    _boxed_line("<b>Bernie</b> KIDS", [40, 10, 60, 20]),
    _boxed_line("Hong Hanb", [10, 30, 40, 40]),
    _boxed_line("NEWTEXT", [50, 30, 90, 40]),
]


def _box_runs(tmp_path: Path) -> tuple[Path, Path]:
    header = {"kind": "header"}
    rerun = {"kind": "image", "image_id": "p", "input_size": [100, 50], "error": None}
    rerun["text"] = "\n".join(line["text"] for line in _RERUN_LINES)
    rerun["lines"] = _RERUN_LINES
    stored = {"kind": "image", "image_id": "p", "text": "Xuong\nTANMID0\nabc\ndef\nghi"}
    stored["text"] += "\nHong Hanb"
    return (
        _jsonl(tmp_path / "rerun.jsonl", header, rerun),
        _jsonl(tmp_path / "stored.jsonl", header, {**stored, "error": None, "seconds": 1}),
    )


def test_line_records_keep_surya_text_box_and_confidence() -> None:
    from types import SimpleNamespace

    line = SimpleNamespace(
        text="Phở", polygon=[[1.234, 2.0], [9.0, 2.0], [9.0, 5.555], [1.234, 5.555]]
    )
    line.bbox, line.confidence = [1.234, 2.0, 9.0, 5.555], 0.987654
    blank = SimpleNamespace(text="", polygon=[[0, 0]] * 4, bbox=[0, 0, 0, 0], confidence=None)
    assert readers.line_records([line, blank]) == [
        {
            "text": "Phở",
            "polygon": [[1.23, 2.0], [9.0, 2.0], [9.0, 5.55], [1.23, 5.55]],
            "bbox": [1.23, 2.0, 9.0, 5.55],
            "confidence": 0.9877,
        },
        {"text": "", "polygon": [[0, 0]] * 4, "bbox": [0, 0, 0, 0], "confidence": None},
    ]


def test_boxes_match_by_reader_and_exact_text(tmp_path: Path) -> None:
    rerun, _ = _box_runs(tmp_path)
    boxed = {"surya": boxes.read_boxed(rerun)}
    lines = boxed["surya"]["p"]["lines"]
    assert boxes.boxes_for_text(lines, "Bernie KIDS") == [[40, 10, 60, 20]]  # markup removed
    assert boxes.boxes_for_text(lines, "xuong") == []  # exact text, not the lenient form
    twice = [*lines, _boxed_line("Xuong", [0, 0, 5, 5])]
    assert boxes.boxes_for_text(twice, "Xuong") == [[10, 10, 30, 20], [0, 0, 5, 5]]
    assert boxes.boxes_for_ground_truth(lines, "Bernie") == [[40, 10, 60, 20]]  # contained
    assert boxes.boxes_for_ground_truth(lines, "Hồng Hạnh") == []
    assert boxes.boxes_for_ground_truth(lines, "...") == []  # empty lenient form
    located = boxes.locate(_CANDIDATES[:2], {**boxed, "absent_reader": {}})
    assert located[0]["readers"]["surya"] == {
        "text": "Xuong",
        "status": "found",
        "boxes": [[10, 10, 30, 20]],
        "input_size": [100, 50],
    }
    assert located[0]["readers"]["vlm"]["status"] == "no_boxes"
    assert located[1]["readers"]["surya"]["status"] == "not_reproduced"
    no_lines = {"surya": {"p": {**boxed["surya"]["p"], "lines": None}}}
    assert boxes.locate(_CANDIDATES[:1], no_lines)[0]["readers"]["surya"]["status"] == "no_boxes"
    _jsonl(tmp_path / "dup.jsonl", *[{"kind": "image", "image_id": "p", "input_size": [1, 1]}] * 2)
    with pytest.raises(ValueError, match="duplicate"):
        boxes.read_boxed(tmp_path / "dup.jsonl")


def test_drift_reports_lost_and_gained_lines_only(tmp_path: Path) -> None:
    rerun, stored = _box_runs(tmp_path)
    report = boxes.drift(
        _GT,
        "surya",
        score.read_outputs(stored)[0],
        boxes.read_boxed(rerun),
        0.5,
        {"p|xuong"},
    )
    assert report["images_with_changed_text"] == ["p"]
    assert [row["text"] for row in report["lost_lines"]] == ["TANMID0", "abc", "def", "ghi"]
    assert [row["text"] for row in report["gained_lines"]] == ["Bernie KIDS", "NEWTEXT"]
    gained = report["gained_candidates"]
    assert [(row["lenient_form"], row["already_listed"]) for row in gained] == [("newtext", False)]
    same = boxes.drift(_GT, "surya", {"p": "Xuong"}, {"p": {"text": "Xuong"}}, 0.5, set())
    assert same["images_with_changed_text"] == same["lost_lines"] == same["gained_lines"] == []


def test_scale_box_and_crop_window_math() -> None:
    assert boxes.scale_box([10, 10, 30, 20], [100, 50], [200, 100]) == [20, 20, 60, 40]
    assert boxes.scale_box([10, 10, 30, 20], [100, 50], [300, 100]) == [30, 20, 90, 40]
    # pad 0.5 x height 20 = 10 px each side; 40 px tall -> x3 to reach 120 px
    assert boxes.crop_window([20, 20, 60, 40], (200, 100), 0.5, 120, 6) == ((10, 10, 70, 50), 3)
    # clamped at the image edges; the cap limits the upscale
    assert boxes.crop_window([0, 95, 30, 100], (200, 100), 1, 120, 6) == ((0, 90, 35, 100), 6)
    # a crop already taller than the target is never shrunk
    assert boxes.crop_window([0, 0, 50, 90], (200, 100), 0, 40, 6) == ((0, 0, 50, 90), 1)
    # fractional box edges round outwards; a zero-height box still gets padding
    assert boxes.crop_window([1.5, 4.0, 2.5, 4.0], (10, 10), 1, 1, 6) == ((0, 3, 4, 5), 1)
    with pytest.raises(ValueError, match="malformed"):
        boxes.crop_window([5, 5, 1, 9], (10, 10), 0, 1, 1)
    with pytest.raises(ValueError, match="outside"):
        boxes.crop_window([20, 20, 30, 30], (10, 10), 0, 1, 1)
    image = Image.new("RGB", (200, 100), "white")
    image.putpixel((10, 10), (255, 0, 0))
    assert boxes.crop_image(image, (10, 10, 70, 50), 3).size == (180, 120)
    same = boxes.crop_image(image, (10, 10, 70, 50), 1)
    assert same.size == (60, 40) and same.getpixel((0, 0)) == (255, 0, 0)


def test_text_confirm_page_and_apply(tmp_path: Path) -> None:
    (tmp_path / "imgs").mkdir()
    Image.new("RGB", (40, 30), "blue").save(tmp_path / "imgs" / "q.PNG", format="PNG")
    Image.new("RGB", (200, 100), "white").save(tmp_path / "imgs" / "p.jpg", format="JPEG")
    q_bytes = (tmp_path / "imgs" / "q.PNG").read_bytes()
    p_sha = common.sha256_file(tmp_path / "imgs" / "p.jpg")
    v2, _ = review.build_v2(_GT, {}, "v1sha", set())
    v2["image_root"] = "imgs"
    other = {
        "image_id": "q",
        "path": "q.PNG",
        "sha256": hashlib.sha256(q_bytes).hexdigest(),
        "lines": [_gt_line("ONLY", "certain", "certain")],
    }
    v2["images"][0].update(path="p.jpg", sha256=p_sha)
    v2["images"].insert(0, other)  # q first: the card with candidates must still come first
    misread = {**_candidate("honghanb", surya="Hong Hanb"), "nearest_ground_truth": "honghanh"}
    misread["similarity"] = 0.875
    doc = {"missing_candidates": _CANDIDATES, "likely_misreads": [misread]}
    gt_path, review_path = tmp_path / "v2.json", tmp_path / "review.json"
    gt_path.write_text(json.dumps(v2, ensure_ascii=False), "utf-8")
    review_path.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
    gt_sha, review_sha = common.sha256_file(gt_path), common.sha256_file(review_path)
    base = ["--project-root", str(tmp_path), "--ground-truth", str(gt_path)]
    base += ["--ground-truth-sha256", gt_sha, "--review", str(review_path)]
    base += ["--review-sha256", review_sha]
    rerun, stored = _box_runs(tmp_path)
    crops = ["--crop-padding", "0.5", "--crop-min-height", "120", "--crop-max-scale", "6"]
    runs = ["--boxed-reader", "surya", str(rerun), "--stored-reader", "surya", str(stored)]
    runs += [*crops, "--misread-similarity", "0.5"]
    with pytest.raises(SystemExit, match="frozen sha256"):
        confirm.main(
            ["page", *base[:5], "0" * 64, *base[6:], *runs, "--out-dir", str(tmp_path / "x")]
        )
    for bad in (["--crop-padding", "-1"], ["--crop-max-scale", "0.5"], ["--crop-min-height", "0"]):
        with pytest.raises(SystemExit) as raised:
            confirm.main(["page", *base, *runs, *bad, "--out-dir", str(tmp_path / "x")])
        assert raised.value.code == 2
    other_reader = ["--stored-reader", "paddle", str(stored)]
    with pytest.raises(SystemExit) as raised:
        confirm.main(["page", *base, *runs, *other_reader, "--out-dir", str(tmp_path / "x")])
    assert raised.value.code == 2 and not (tmp_path / "x").exists()
    assert confirm.main(["page", *base, *runs, "--out-dir", str(tmp_path / "page")]) == 0
    raw = (tmp_path / "page" / "index.html").read_bytes()
    page = raw.decode("utf-8")
    assert b"\r\n" not in raw and "http" not in page and "<script src" not in page
    assert page.index("<h3>p</h3>") < page.index("<h3>q</h3>")
    assert page.count('data-candidate="') == 5 and 'data-candidate="p|xuong"' in page
    assert all(label in page for _, label in confirm.CHOICES)
    assert page.count("<details>") == 1 and "Hong Hanb" in page.split("Hồng Hạnh")[1]
    assert gt_sha in page and review_sha in page and review.CONFIRM_SCHEMA in page
    assert "localStorage" in page and "try {" in page and 'id="import"' in page
    assert (tmp_path / "page" / "images" / "q.png").read_bytes() == q_bytes
    # candidate #1 found by Surya: numbered box in original pixels, crop beside the buttons
    assert '<g class="cand c1"><rect class="cand" x="20.0" y="20.0" width="40.0" ' in page
    assert ">1</text></g>" in page and 'src="crops/c1-1.png"' in page
    with Image.open(tmp_path / "page" / "crops" / "c1-1.png") as crop:
        assert crop.size == (180, 120)
    assert page.count('<g class="cand') == 1  # #2-#5 are not in the re-run
    assert page.count("no position (surya re-run no longer returns this text)") == 4
    assert "no position (vlm has no boxes)" in page
    # one reader line holds two ground-truth lines: Bernie and BERNIE KIDS
    assert page.count('<rect class="v2"') == 2 and "in ground truth: BERNIE KIDS" in page
    assert page.count('<rect class="mis"') == 1 and 'src="crops/m1-1.png"' in page
    assert '<a href="images/p.jpg" target="_blank"' in page and 'viewBox="0 0 200 100"' in page
    record = json.loads((tmp_path / "page" / "boxes.json").read_text("utf-8"))
    assert record["review_sha256"] == review_sha and record["crop"]["min_height"] == 120
    assert record["candidates"][0]["readers"]["surya"]["status"] == "found"
    assert [row["lenient_form"] for row in record["drift"][0]["gained_candidates"]] == ["newtext"]
    answers = tmp_path / "answers.json"
    filled = _confirmation(ground_truth_sha256=gt_sha, review_sha256=review_sha)
    answers.write_text(json.dumps(filled, ensure_ascii=False), "utf-8")
    apply = ["apply", *base, "--confirmation", str(answers), "--out-dir", str(tmp_path / "v3")]
    assert confirm.main(apply) == 0
    v3 = json.loads((tmp_path / "v3" / "ocr-ground-truth-v3.json").read_text("utf-8"))
    assert v3["images"][1]["lines"][-1]["text"] == "Phở Bò"
    assert (tmp_path / "v3" / "text-confirm-report.json").is_file()
    with pytest.raises(FileExistsError):
        confirm.main(apply)
    (tmp_path / "imgs" / "q.PNG").write_bytes(b"changed")
    with pytest.raises(ValueError, match="do not match"):
        confirm.main(["page", *base, *runs, "--out-dir", str(tmp_path / "page2")])

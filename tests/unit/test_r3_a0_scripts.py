"""CPU tests of the R3-PHASE-A0 measurement scripts (tiny synthetic fixtures, no models).

The scripts live outside ``src`` and import their stdlib helper as ``common``; it is loaded
first under that name so every script binds the same module.
"""

from __future__ import annotations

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


@pytest.mark.parametrize("module", [judge, planner, kb, label, score, edit, readers])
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

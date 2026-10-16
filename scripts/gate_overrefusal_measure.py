"""Over-refusal measurement of the keyword gate's denial scan against a baseline gate.

Reads two corpora and prints, per corpus, the item count, how many items each gate refuses
(``denial_refusal``) and every item whose verdict differs (R3-GATE-SPACED-VI; R-239, R-261):

* the requirement-experiment prompts (``note.txt`` and ``extra_cases.txt`` of the experiment
  directory): the numbered items as written, the numbered items without the trailing ``(...)``
  grading note, and every non-empty line;
* the sentences of the Markdown files under a docs directory (a line is split after ``.``,
  ``!`` or ``?`` followed by a space; lines shorter than 3 characters are skipped).

The baseline is the gate module as it stood at an older revision. Extract it first (a Git
read, no write): ``git show <rev>:src/image_correction/generation_keyword_gate.py > <file>``
and pass ``--baseline-gate <file>``; the file is loaded as a module of its own, so both gates
run in one process. Pure CPU, no network, no model.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from collections.abc import Callable
from pathlib import Path

_NUMBERED = re.compile(r"^\s*\d+[.,]\s+(?P<text>.+?)\s*$")  # note.txt item 7 reads "7, ..."
_NOTE = re.compile(r"\s*\([^()]*\)\s*$")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_PROMPT_FILES = ("note.txt", "extra_cases.txt")

Verdict = Callable[[str], str | None]


def _load_baseline(path: Path) -> Verdict:
    spec = importlib.util.spec_from_file_location("gate_baseline", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load the baseline gate from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["gate_baseline"] = module
    spec.loader.exec_module(module)
    verdict: Verdict = module.denial_refusal
    return verdict


def _prompt_corpora(directory: Path) -> dict[str, list[str]]:
    numbered: list[str] = []
    stripped: list[str] = []
    lines: list[str] = []
    for name in _PROMPT_FILES:
        for line in (directory / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                lines.append(line.strip())
            match = _NUMBERED.match(line)
            if match:
                numbered.append(match["text"])
                stripped.append(_NOTE.sub("", match["text"]))
    return {
        "experiment numbered items": numbered,
        "experiment numbered items, grading note stripped": stripped,
        "experiment non-empty lines": lines,
    }


def _doc_sentences(directory: Path) -> list[str]:
    sentences: list[str] = []
    for path in sorted(directory.rglob("*.md")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            for sentence in _SENTENCE_SPLIT.split(line.strip()):
                if len(sentence) >= 3:
                    sentences.append(sentence)
    return sentences


def _report(name: str, items: list[str], before: Verdict, after: Verdict) -> None:
    refused_before = refused_after = 0
    changes: list[tuple[str, str | None, str | None]] = []
    for item in items:
        old, new = before(item), after(item)
        refused_before += old is not None
        refused_after += new is not None
        if old != new:
            changes.append((item, old, new))
    print(
        f"{name}: {len(items)} items, refused before {refused_before}, "
        f"after {refused_after}, verdict changes {len(changes)}"
    )
    for item, old, new in changes:
        print(f"    {old} -> {new}: {item[:160]!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--baseline-gate", type=Path, required=True)
    parser.add_argument("--prompts-dir", type=Path, required=True)
    parser.add_argument("--docs-dir", type=Path, required=True)
    options = parser.parse_args()
    from image_correction.generation_keyword_gate import denial_refusal

    before = _load_baseline(options.baseline_gate)
    for name, items in _prompt_corpora(options.prompts_dir).items():
        _report(name, items, before, denial_refusal)
    _report("docs sentences", _doc_sentences(options.docs_dir), before, denial_refusal)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

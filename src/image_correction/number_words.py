"""Cardinal number words the keyword gate may waive (R-239) and the name key marks.

The tables live here, not in ``generation_keyword_gate``, because ``knowledge_name_match``
(the ``name-key-v1`` key, shared by the generation client and the knowledge service) must
know which separate tokens are worded numerals, and the gate imports the knowledge service
modules, so the key cannot import the gate. The gate re-exports these tables unchanged.
"""

from __future__ import annotations

import unicodedata
from typing import Final


def _words(*groups: str) -> frozenset[str]:
    return frozenset(word for group in groups for word in group.split())


# Safety-bound: cardinal number words (skeleton forms) of English and the covered
# languages; the article-like "one" forms of the other languages are left out. Only these
# and Roman numerals may be waived by a trusted ledger sense (R-239).
CARDINAL_WORDS: Final = _words(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen",
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty",
    "sixty seventy eighty ninety hundred thousand million dozen",
    "uno dos tres cuatro cinco seis siete ocho nueve diez doce veinte cien",
    "eins zwei drei vier funf sechs sieben acht neun zehn zwolf zwanzig hundert",
    "deux trois quatre cinq sept huit neuf dix douze vingt",
    "tre quattro sei sette otto nove dieci dodici venti cento",
    "dois duas quatro cinco sete oito dez vinte",
    "twee drie vijf zes zeven negen tien twaalf twintig honderd",
    "satu dua tiga empat lima enam tujuh delapan sembilan sepuluh",
)
# Safety-bound: the Vietnamese cardinals with their marks (NFC). "nhì" (second) and the
# ordinal marker "thứ" are never waivable and are not listed.
VIETNAMESE_CARDINALS: Final = frozenset(
    unicodedata.normalize("NFC", word)
    for word in (
        "hai",
        "ba",
        "bốn",
        "năm",
        "sáu",
        "bảy",
        "bẩy",
        "tám",
        "chín",
        "mười",
        "mươi",
        "trăm",
        "nghìn",
        "ngàn",
    )
)

__all__ = ["CARDINAL_WORDS", "VIETNAMESE_CARDINALS"]

"""Prompt admission for automatic references (R3-A3 invariant I3, T3).

Reference-carrying instructions use exact system templates. Every editor-bound
variable text must first pass the explicit positive vocabulary shared with keyword
admission; unknown words and scripts refuse regardless of known image cue matches.
Known image nouns, numerals, number words, ordinals and image deixis then refuse as
additional guards. There is no indefinite-article exception: a photo on the right
can still name a supplied image. Only compiler templates may introduce image indices.

Named limit L4: this deliberately restricted language rejects many valid descriptions,
including unseen names, other languages, medium nouns, spatial deixis and counts.
Rejection keeps the call text-only and caps it at review. Letters, source spans and
script shapes alone do not prove safety. No vocabulary is learned from a request,
plan or model reply.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from image_correction.auto_reference_negation import positive_text_supported
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.language_tables import active_keyword_gate_tables

# Safety-bound: known denial words are safe editor descriptions, while the keyword
# polarity parser must refuse them. These never authorize an image name or deixis.
EDITOR_DENIAL_WORDS = frozenset(
    {"no", "not", "without", "never", "none", "nor", "neither", "không", "chẳng", "chưa"}
)
# Safety-bound: confusable letters folded to Latin before matching (Cyrillic, Greek,
# dotless i, d with stroke). Lowercase and uppercase forms are both listed.
_CONFUSABLES = str.maketrans(
    {
        "\u0430": "a",  # CYRILLIC SMALL LETTER A
        "\u0432": "b",  # CYRILLIC SMALL LETTER VE
        "\u0435": "e",  # CYRILLIC SMALL LETTER IE
        "\u0451": "e",  # CYRILLIC SMALL LETTER IO
        "\u043a": "k",  # CYRILLIC SMALL LETTER KA
        "\u043c": "m",  # CYRILLIC SMALL LETTER EM
        "\u043d": "h",  # CYRILLIC SMALL LETTER EN
        "\u043e": "o",  # CYRILLIC SMALL LETTER O
        "\u0440": "p",  # CYRILLIC SMALL LETTER ER
        "\u0441": "c",  # CYRILLIC SMALL LETTER ES
        "\u0442": "t",  # CYRILLIC SMALL LETTER TE
        "\u0443": "y",  # CYRILLIC SMALL LETTER U
        "\u0445": "x",  # CYRILLIC SMALL LETTER HA
        "\u0456": "i",  # CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I
        "\u0457": "i",  # CYRILLIC SMALL LETTER YI
        "\u0458": "j",  # CYRILLIC SMALL LETTER JE
        "\u0455": "s",  # CYRILLIC SMALL LETTER DZE
        "\u0501": "d",  # CYRILLIC SMALL LETTER KOMI DE
        "\u0261": "g",  # LATIN SMALL LETTER SCRIPT G
        "\u04bb": "h",  # CYRILLIC SMALL LETTER SHHA
        "\u04cf": "l",  # CYRILLIC SMALL LETTER PALOCHKA
        "\u051b": "q",  # CYRILLIC SMALL LETTER QA
        "\u051d": "w",  # CYRILLIC SMALL LETTER WE
        "\u0410": "a",  # CYRILLIC CAPITAL LETTER A
        "\u0412": "b",  # CYRILLIC CAPITAL LETTER VE
        "\u0415": "e",  # CYRILLIC CAPITAL LETTER IE
        "\u041a": "k",  # CYRILLIC CAPITAL LETTER KA
        "\u041c": "m",  # CYRILLIC CAPITAL LETTER EM
        "\u041d": "h",  # CYRILLIC CAPITAL LETTER EN
        "\u041e": "o",  # CYRILLIC CAPITAL LETTER O
        "\u0420": "p",  # CYRILLIC CAPITAL LETTER ER
        "\u0421": "c",  # CYRILLIC CAPITAL LETTER ES
        "\u0422": "t",  # CYRILLIC CAPITAL LETTER TE
        "\u0423": "y",  # CYRILLIC CAPITAL LETTER U
        "\u0425": "x",  # CYRILLIC CAPITAL LETTER HA
        "\u0406": "i",  # CYRILLIC CAPITAL LETTER BYELORUSSIAN-UKRAINIAN I
        "\u0408": "j",  # CYRILLIC CAPITAL LETTER JE
        "\u0405": "s",  # CYRILLIC CAPITAL LETTER DZE
        "\u03b1": "a",  # GREEK SMALL LETTER ALPHA
        "\u03b2": "b",  # GREEK SMALL LETTER BETA
        "\u03b5": "e",  # GREEK SMALL LETTER EPSILON
        "\u03b9": "i",  # GREEK SMALL LETTER IOTA
        "\u03ba": "k",  # GREEK SMALL LETTER KAPPA
        "\u03bd": "v",  # GREEK SMALL LETTER NU
        "\u03bf": "o",  # GREEK SMALL LETTER OMICRON
        "\u03c1": "p",  # GREEK SMALL LETTER RHO
        "\u03c4": "t",  # GREEK SMALL LETTER TAU
        "\u03c5": "u",  # GREEK SMALL LETTER UPSILON
        "\u03c7": "x",  # GREEK SMALL LETTER CHI
        "\u03b3": "y",  # GREEK SMALL LETTER GAMMA
        "\u03bc": "m",  # GREEK SMALL LETTER MU
        "\u0391": "a",  # GREEK CAPITAL LETTER ALPHA
        "\u0392": "b",  # GREEK CAPITAL LETTER BETA
        "\u0395": "e",  # GREEK CAPITAL LETTER EPSILON
        "\u0396": "z",  # GREEK CAPITAL LETTER ZETA
        "\u0397": "h",  # GREEK CAPITAL LETTER ETA
        "\u0399": "i",  # GREEK CAPITAL LETTER IOTA
        "\u039a": "k",  # GREEK CAPITAL LETTER KAPPA
        "\u039c": "m",  # GREEK CAPITAL LETTER MU
        "\u039d": "n",  # GREEK CAPITAL LETTER NU
        "\u039f": "o",  # GREEK CAPITAL LETTER OMICRON
        "\u03a1": "p",  # GREEK CAPITAL LETTER RHO
        "\u03a4": "t",  # GREEK CAPITAL LETTER TAU
        "\u03a5": "y",  # GREEK CAPITAL LETTER UPSILON
        "\u03a7": "x",  # GREEK CAPITAL LETTER CHI
        "\u0131": "i",  # LATIN SMALL LETTER DOTLESS I
        "\u0237": "j",  # LATIN SMALL LETTER DOTLESS J
        "\u0111": "d",  # LATIN SMALL LETTER D WITH STROKE
        "\u0110": "d",  # LATIN CAPITAL LETTER D WITH STROKE
        "\u0142": "l",  # LATIN SMALL LETTER L WITH STROKE
        "\u0141": "l",  # LATIN CAPITAL LETTER L WITH STROKE
        "\u00f8": "o",  # LATIN SMALL LETTER O WITH STROKE
        "\u00d8": "o",  # LATIN CAPITAL LETTER O WITH STROKE
    }
)
_SKELETON_TOKEN = re.compile(r"[a-z]+|[0-9]+|#")
# A raw word: a run of letters with their combining marks (any script).
_RAW_TOKEN = re.compile(r"(?:[^\W\d_][̀-ͯ]*)+", re.UNICODE)
_ROMAN = re.compile(r"^(x{0,3})(ix|iv|v?i{0,3})$")


def _words(*groups: str) -> frozenset[str]:
    return frozenset(word for group in groups for word in group.split())


# Safety-bound closed vocabularies (skeleton view: ASCII, no marks).
_ENGLISH_NUMBERS = _words(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen",
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty",
    "sixty seventy eighty ninety hundred thousand million dozen",
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth",
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth",
    "twentieth thirtieth fortieth fiftieth hundredth thousandth",
)
# Cardinals 2+ and ordinals; the article-like "one" forms are left out on purpose.
_OTHER_NUMBERS = _words(
    # Spanish
    "uno dos tres cuatro cinco seis siete ocho nueve diez doce veinte cien",
    "primero primera segundo segunda tercero tercera cuarto cuarta quinto quinta",
    # German
    "eins zwei drei vier funf sechs sieben acht neun zehn zwolf zwanzig hundert",
    "erste ersten erster zweite zweiten zweiter dritte dritten dritter vierte",
    # French ("cent", "premier" and "premiere" are left out: common English words)
    "deux trois quatre cinq sept huit neuf dix douze vingt",
    "deuxieme troisieme quatrieme second seconde",
    # Italian
    "tre quattro sei sette otto nove dieci dodici venti cento",
    "primo prima secondo seconda terzo terza quarto quarta",
    # Portuguese ("doze" is left out: an English word)
    "dois duas quatro cinco sete oito dez vinte",
    "primeiro primeira segundo segunda terceiro terceira",
    # Dutch
    "twee drie vijf zes zeven negen tien twaalf twintig honderd",
    "eerste tweede derde vierde",
    # Indonesian
    "satu dua tiga empat lima enam tujuh delapan sembilan sepuluh",
    "pertama kedua ketiga keempat",
)
# Vietnamese number words, matched on the raw view with their marks ("sau", the
# skeleton of "sáu", means "after"). "một" doubles as the indefinite article.
_VIETNAMESE_NUMBERS = frozenset(
    unicodedata.normalize("NFKC", word)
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
        "nhì",
    )
)
_NUMBER_WORDS = _ENGLISH_NUMBERS | _OTHER_NUMBERS
_IMAGE_NOUNS = _words(
    "image images img imgs picture pictures pic pics photo photos photograph photographs",
    "figure figures fig figs input inputs reference references ref refs attachment",
    "attachments attached upload uploads uploaded example examples snapshot snapshots",
    "screenshot screenshots exhibit exhibits thumbnail thumbnails",
    # Spanish, German, French, Italian, Portuguese, Dutch, Indonesian (skeleton forms)
    "imagen imagenes foto fotos fotografia fotografias figura figuras referencia",
    "referencias bild bilder abbildung abbildungen referenz immagine immagini",
    "riferimento imagem imagens afbeelding afbeeldingen plaatje gambar citra",
)
# Raw-view image nouns (marks kept): Vietnamese and Russian.
_RAW_IMAGE_NOUNS = frozenset(
    unicodedata.normalize("NFKC", word).casefold()
    for word in (
        "ảnh",
        "hình",
        "изображение",
        "изображения",
        "изображений",
        "картинка",
        "картинки",
        "картинку",
        "фото",
        "фотография",
        "фотографии",
        "рисунок",
        "рисунка",
    )
)
_CJK_IMAGE_CHARACTERS = frozenset("图圖像画畫照片写寫")
_CJK_ORDINAL = frozenset("第")
_WEAK_NOUNS = _words(
    "frame frames panel panels shot shots view views file files sample samples slide",
    "slides page pages version versions option options variant variants candidate",
    "candidates render renders rendering renderings source sources original originals",
    "copy copies layer layers tile tiles crop crops",
)
_DEIXIS = _words(
    "left right top bottom upper lower middle center centre other another last previous",
    "prior next former latter final both each these those this that above below",
    "provided given attached supplied uploaded same following preceding earlier later",
)
_RAW_WEAK_NOUNS = frozenset(
    unicodedata.normalize("NFKC", word) for word in ("khung", "bản", "tấm", "bức", "trang", "tệp")
)
_RAW_DEIXIS = frozenset(
    unicodedata.normalize("NFKC", word)
    for word in ("trái", "phải", "khác", "này", "kia", "cuối", "đầu", "trước", "sau")
)
_CJK_WEAK = frozenset("张張幅帧幀页頁版份")
_CJK_DEIXIS = frozenset("左右前后後另这這那上下")
_INDEX_MARKERS = _words("no nr num number")
# Safety-bound: the only non-letter characters a reference subject may contain.
_SUBJECT_PUNCTUATION = frozenset({" ", "-", "'", "\u2019"})


def skeleton_tokens(text: str) -> list[str]:
    """Return the confusable-folded ASCII tokens of ``text``."""

    return _SKELETON_TOKEN.findall(_skeleton(text))


def _skeleton(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(
        character
        for character in decomposed
        if unicodedata.category(character) not in {"Mn", "Me", "Cf"}
    )
    return kept.translate(_CONFUSABLES).casefold()


def _has_numeral(text: str) -> bool:
    for view in (text, unicodedata.normalize("NFKC", text)):
        for character in view:
            if unicodedata.numeric(character, None) is not None or character in _CJK_ORDINAL:
                return True
    return False


def _is_roman(token: str) -> bool:
    if len(token) < 2 or not set(token) <= {"i", "v", "x"}:
        return False
    return _ROMAN.fullmatch(token) is not None


def _latin_with_marks(word: str) -> bool:
    """A word with a Latin letter that carries a diacritic (Vietnamese, French, ...)."""

    for character in unicodedata.normalize("NFD", word):
        if unicodedata.combining(character):
            return True
    return any(character in "đĐ" for character in word)


def _number_like(token: str) -> bool:
    return token in _NUMBER_WORDS or _is_roman(token) or token.isdigit()


def _glued_image_noun(token: str) -> bool:
    """``imagexii``, ``image2``, ``imageno``, ``secondimage``, ``leftphoto``."""

    for noun in _IMAGE_NOUNS:
        if token.startswith(noun) and token != noun:
            rest = token[len(noun) :]
            if rest in {"s", "es"} or _number_like(rest) or rest in _INDEX_MARKERS:
                return True
        if token.endswith(noun) and token != noun:
            head = token[: -len(noun)]
            if _number_like(head) or head in _DEIXIS:
                return True
    return False


def _window() -> int:
    """Configurable (R-255): words or characters around a weak noun that count as nearby."""

    return active_keyword_gate_tables().reference_window


def _skeleton_refuses(tokens: list[str]) -> bool:
    window = _window()
    for position, token in enumerate(tokens):
        # Untyped relative words can identify an input without an image noun ("that",
        # "the other", "on the right"). Spatial prose therefore also refuses here;
        # only the exact system region-purpose templates may carry spatial structure.
        if token in _DEIXIS or token in {"it", "its", "they", "them", "theirs"}:
            return True
        if token in _NUMBER_WORDS:
            return True
        if token in _IMAGE_NOUNS:
            return True
        if _glued_image_noun(token):
            return True
        if token in _WEAK_NOUNS:
            nearby = tokens[max(0, position - window) : position + 1 + window]
            if any(item in _DEIXIS for item in nearby):
                return True
    # Joined spellings: adjacent tokens and runs of single letters.
    for size in (2, 3):
        for start in range(len(tokens) - size + 1):
            joined = "".join(tokens[start : start + size])
            if joined in _IMAGE_NOUNS or _glued_image_noun(joined):
                return True
    run: list[str] = []
    for token in [*tokens, ""]:
        if len(token) == 1 and token.isalpha():
            run.append(token)
            continue
        if len(run) >= 2:
            joined = "".join(run)
            if any(noun in joined for noun in _IMAGE_NOUNS):
                return True
        run = []
    return False


def _raw_refuses(text: str) -> bool:
    window = _window()
    folded = unicodedata.normalize("NFKC", text).casefold()
    words = _RAW_TOKEN.findall(folded)
    for position, word in enumerate(words):
        if word in _RAW_IMAGE_NOUNS or word in _VIETNAMESE_NUMBERS:
            return True
        if not _latin_with_marks(word) and _is_roman(_skeleton(word)):
            return True
        if word in _RAW_WEAK_NOUNS:
            nearby = words[max(0, position - window) : position + 1 + window]
            if any(item in _RAW_DEIXIS for item in nearby):
                return True
    # CJK has no word spaces: an image character refuses anywhere, and a classifier
    # refuses within two characters of a position or relative character.
    for position, character in enumerate(folded):
        if character in _CJK_IMAGE_CHARACTERS:
            return True
        if character in _CJK_WEAK:
            nearby_characters = folded[max(0, position - window) : position + 1 + window]
            if any(item in _CJK_DEIXIS for item in nearby_characters):
                return True
    return False


def free_text_is_safe(text: str) -> bool:
    """Return True only when ``text`` cannot name, index or point at an image."""

    if not isinstance(text, str):
        return False
    # The lexical allowlist is authoritative. Unknown words/scripts fail even when
    # none of the known image cues match; never grow it from untrusted plan text.
    if not positive_text_supported(text, additional_words=EDITOR_DENIAL_WORDS):
        return False
    if _has_numeral(text):
        return False
    if _raw_refuses(text):
        return False
    return not _skeleton_refuses(skeleton_tokens(text))


def text_names_image(text: str) -> bool:
    """True when ``text`` may name or index an image (the negation of the check)."""

    return not free_text_is_safe(text)


def any_text_names_image(texts: Iterable[str]) -> bool:
    return any(text_names_image(text) for text in texts)


def subject_is_safe(subject: str | None) -> bool:
    """A subject is letters (with marks), spaces, hyphens and apostrophes only.

    It must be non-blank, within the A1 subject bound and pass ``free_text_is_safe``, so
    it can never carry a role, an instruction, a number or an image noun.
    """

    if not isinstance(subject, str) or not subject.strip():
        return False
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return False
    for character in subject:
        category = unicodedata.category(character)
        if category[0] in {"L", "M"}:
            continue
        if character in _SUBJECT_PUNCTUATION:
            continue
        return False
    return free_text_is_safe(subject)


def transfer_text_is_safe(text: str) -> bool:
    """A curator transfer phrase may not name an image or carry sentence punctuation."""

    if not isinstance(text, str) or not text.strip() or len(text) > MAX_REFERENCE_SUBJECT:
        return False
    if any(character in text for character in ".;:!?<>\r\n\t"):
        return False
    if any(unicodedata.category(character)[0] == "C" for character in text):
        return False
    return free_text_is_safe(text)


__all__ = [
    "any_text_names_image",
    "free_text_is_safe",
    "skeleton_tokens",
    "subject_is_safe",
    "text_names_image",
    "transfer_text_is_safe",
]

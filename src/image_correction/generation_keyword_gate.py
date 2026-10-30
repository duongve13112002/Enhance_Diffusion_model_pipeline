"""Surface gate for open-vocabulary generation keywords (R3-VOCAB-WIDEN, decision 235).

Generation keywords are no longer limited to a closed content vocabulary. Their authority
is the trusted requirement ledger (``generation_keywords``); this module is the second,
deterministic gate. It never admits a word because it is known: it refuses text that
carries a listed cue and admits everything else that passes the structural checks.

Fail-closed rules for a keyword query (and, in ``generation_subject_refusal``, for the
roster subject):

1. Denial: after NFKC, case folding, confusable folding and diacritic folding, no token
   is a negation, exclusion or zero-quantity cue of the closed lists below, matched on
   whole tokens (``bright`` never matches ``right``), and no numeral has the value zero.
   Word segmentation is an allowlist: a word is a maximal run of letters, and every other
   character (apostrophes and their look-alikes, modifier letters, hyphens, dots, digits,
   invisible characters) splits it. Every list of rules 1 and 3 reads these split words;
   the joined forms (``don't``, ``n<ZWNJ>o``) are read in addition, never instead. No
   suffix, prefix or stem rule exists (decision 282g, review F-4): ``sleeveless``,
   ``stainless``, ``exceptional`` or ``absentee`` is no cue. Every word cue with a content
   sense (``drop``, ``free``, ``absent``, ``rather``, ``thiếu``, unmarked ``cho``) is
   liftable: lifted only at the offsets a ``CueWaiver`` names, which ``generation_keywords``
   derives from an affirmative ENTITY/ATTRIBUTE span of a planner-made prose ledger. Never
   lifted, because they deny what they govern or cannot be bound to one word: the core
   negators, privative and exceptive words and contractions of ``NEVER_LIFTED_REASONS``
   (``no``, ``without``, ``except``, ``trừ``), zero words and zero numerals (a count the
   ledger's COUNT typing decides), the exceptive bigrams, ``w/o``, an unprovable letter and
   CJK runs (substring match, residual R-F1-CJK).
2. Structure: no control, format, private-use, unassigned or default-ignorable
   character; the normalized text is stable under NFKC, non-empty and within the
   configured length; its letters belong to exactly one configured family of the
   ``KeywordScript`` allowlist, and a Latin letter lies in the ranges whose cues are listed
   (Latin up to Vietnamese). Only Latin and CJK runs have cue lists; the other admitted
   scripts (kana and Hangul included) rely on the planner ledger alone (residual R-F2). A
   Latin letter that does not fold to an ASCII letter ("ŋ") makes a cue unprovable and
   refuses as a denial.
3. Reference safety: no image noun, index marker, numeral, number word, ordinal, Roman
   numeral or deictic, relative or position word that could name, number or point at a
   supplied image (a superset of the ``auto_reference_safety`` denylists).
4. Number sense (R-239, decision 242b), a fail-closed allowlist: rule 3 is lifted for a
   token only when ALL hold. The token is a cardinal number word or a Roman numeral (never
   an image noun, index marker, deixis or position word, ordinal, zero word or numeral
   character). ``generation_keywords`` proves its sense from the trusted ledger (see
   ``number_waiver`` there) and names its exact offsets in a ``NumberWaiver``. The
   deterministic veto ``number_in_name_position`` agrees that it sits in name form ("Henry
   VIII", "anh Ba") or in the closed Vietnamese kinship form ("ba tôi", "ba của em"), not
   in a counting or index position. Rules 1 and 2 are never lifted. A Roman numeral spelled
   with a mark ("VIIÌ") is a numeral token that no sense can waive (``_marked_roman``).
   Decision 380: a name-form token is also a name numeral. Under ``record_match`` the
   keyword then carries the ``name-key-v1`` key like rule 5 (``NumberWaiver.named``), so the
   knowledge service must match the whole name to an approved label; the kinship form is no
   name and stays unkeyed.
   The veto is a cross-check of the ledger, not a classifier: when the ledger binds a
   count as one ENTITY with no COUNT, the forms it still admits are listed in
   ``tasks/R3_R239_HARDEN_TASK.md`` (residuals R-6, R-8, R-10, R-19); the index-head vocabulary is
   ``generation_index_heads`` (one concept table, every covered language).
5. Name digits (P3, decision 355), a fail-closed allowlist: rule 3 is lifted for an ASCII
   digit run only at the offsets a ``NameDigitWaiver`` names, which ``generation_keywords``
   derives from the trusted ledger like rule 4, and only when ``digit_in_name_position``
   agrees ("Landmark 81"). The lifted keyword carries a ``name-key-v1`` key; the knowledge
   service keeps only records whose approved label or alias has that exact key, else the
   keyword is capped. Zeros, ordinal suffixes, ranges, decimals and non-ASCII digits are
   never lifted, and no other rule is.

The cue lists are safety-bound literals, not deployment choices. Provenance: the English,
Vietnamese and Chinese cues cover the whole words of the reviewed-ledger lexicon
(``reviewed_ledger._NEGATION_MARKERS``, ``_UNSUPPORTED_DENIAL``, N054) but not its glued
``*free``/``*less`` taint, which decision 282g leaves to the ledger;
the other covered languages reuse ``auto_reference_negation`` (``FOREIGN_NEGATORS``,
``ACCENTED_NEGATORS``, ``VIETNAMESE_EXCLUSIONS``); image nouns and deixis follow
``auto_reference_safety``. Accented Vietnamese syllables are matched exactly, so the cue
``chớ`` never refuses ``chó`` (dog); unaccented and non-Vietnamese spellings are matched on
their ASCII skeleton, except that a marked Vietnamese syllable is no English ``ban``/``non``
cue (``bàn``, ``nón``; ``_ACCENT_EXEMPT_SKELETONS``), while the core negators ``no``/``not``
refuse every spelling except a closed list of seven real words (``nơ``, ``nốt``;
``_NO_FAMILY_WORDS``, decision 385), matched on the raw token after NFC and case folding and
only without a default-ignorable character inside it. A run of words is read joined, so ``n o``
and ``n-o-t`` are the cues ``no`` and ``not``, ``k h ô n g`` and ``kh ông`` are ``không`` (every
cue table counts, ``_SPACED_CUES``; no exemption frees a spelled-out run); pieces of any length
count, but once a piece is longer than a letter only whitespace, a dash (any Pd, the minus
sign), a slash, an apostrophe, a middle dot, ``.`` or ``_`` (NFKC form) may sit between pieces,
never a comma, colon or semicolon (``it's in`` is not ``sin``); a clitic tail starts a run only
for an English removal or negation cue (``you're move`` is ``remove``); a lone combining mark
between the pieces does not break the run. ``w / o`` and ``shan ' t``, the open ``w/o`` and
``n't`` cues, count spaced too.
Seven Vietnamese compounds that hold a cue word are no cue (``_COMPOUND_ENTRIES``, decisions 385
and 389): exact spellings, ASCII spaces only, one occurrence frees only its own cue word, and a
``clause_final`` entry counts only before a closer or at the true end of the whole text (a
slice is read with ``following``).
Over-refusals are recorded in ``tasks/R3_VOCAB_WIDEN_TASK.md``.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, NamedTuple, get_args

from image_correction.auto_reference_negation import (
    ACCENTED_NEGATORS,
    FOREIGN_NEGATORS,
    VIETNAMESE_EXCLUSIONS,
    strict_vietnamese_syllable,
)
from image_correction.auto_reference_safety import skeleton_tokens
from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.generation_index_heads import (
    HeadForm,
    all_forms,
    german_transliteration,
    subject_prepositions,
)
from image_correction.knowledge_auto_bundles import letter_script_families
from image_correction.knowledge_unicode import is_default_ignorable, letter_script_family
from image_correction.language_tables import KeywordGateTables, active_keyword_gate_tables
from image_correction.number_words import CARDINAL_WORDS, VIETNAMESE_CARDINALS

# Safety-bound allowlist (R3-FIX-282 F2): letter-script families the local embedding
# tokenizers cover (docs/note/N083). Lexical cue lists exist only for Latin (English,
# Vietnamese and the covered foreign negators) and CJK; every other listed script relies on
# the planner ledger alone (decision 282g, residual R-F2). Any other family is unsupported.
KeywordScript = Literal[
    "latin",
    "han",
    "cyrillic",
    "greek",
    "arabic",
    "hebrew",
    "devanagari",
    "bengali",
    "tamil",
    "thai",
    "malayalam",
    "telugu",
    "gujarati",
    "kannada",
    "georgian",
    "ethiopic",
    "khmer",
    "sinhala",
    "lao",
    "myanmar",
    "armenian",
    "gurmukhi",
]
KEYWORD_SCRIPTS: Final = frozenset(get_args(KeywordScript))
# Protocol-bound: the knowledge-table family name of each admitted script ("LAOO" is the
# table's name for Lao).
_FAMILY_SCRIPT: Final = {
    ("LAOO" if script == "lao" else script.upper()): script for script in KEYWORD_SCRIPTS
}

# Protocol-bound refusal codes. Denial codes exclude the requirement with
# ``negation_scope_unproven`` (a capped verification gap); the others make the keyword
# ``query_unsupported``.
NEGATION_CUE: Final = "negation_cue"
ZERO_QUANTITY: Final = "zero_quantity"
DENIAL_REFUSALS: Final = frozenset({NEGATION_CUE, ZERO_QUANTITY})
CONTROL_CHARACTER: Final = "control_character"
COMPATIBILITY_FORM: Final = "compatibility_form"
EMPTY_TEXT: Final = "empty_text"
TEXT_TOO_LONG: Final = "text_too_long"
SCRIPT_UNSUPPORTED: Final = "script_unsupported"
SCRIPT_MIXED: Final = "script_mixed"
IMAGE_REFERENCE: Final = "image_reference"
DEIXIS: Final = "deixis"
NUMERAL: Final = "numeral"
SUBJECT_CHARACTER: Final = "subject_character"


def _words(*groups: str) -> frozenset[str]:
    return frozenset(word for group in groups for word in group.split())


def _nfc(words: Iterable[str]) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", word) for word in words)


# Safety-bound (decision 282g, R3-FIX-282-B review F-4): the word cues no ledger may lift.
# A core negator, a privative or exceptive preposition and a negated auxiliary deny the
# words they govern, so an affirmative span holding one is a mis-typed denial that no
# word-level check tells from a content compound (ATK-NEG-05: "trừ rượu" typed ENTITY);
# their rare content homographs over-refuse (residual R-F4: "sans serif", "minus sign",
# "thuốc trừ sâu", "Dr. No"; the compounds of ``_COMPOUND_ENTRIES`` such as "không gian" are
# freed by a phrase table, decision 385). Every other word cue is an open-class word or a
# content homograph in a covered language and is lifted where a trusted planner ledger
# types it affirmatively (``CueWaiver``).
_ENGLISH_NEVER_LIFTED = _words(
    "no not nor never neither without sans minus unless instead except excepting",
    "excluding devoid cannot unable neg",
)
_CONTRACTIONS = _words(
    "isnt arent wasnt werent dont doesnt didnt wont cant couldnt shouldnt wouldnt",
    "havent hasnt hadnt mustnt neednt aint",
)
# Skeletons of ``FOREIGN_NEGATORS`` and ``_VIETNAMESE_PLAIN``. Liftable on purpose, as a
# covered language gives them an open-class sense: sin, salvo (English nouns), menos
# (less), personne (person), pas (step), non, nee (née), and the unmarked spellings mai,
# ni, ne, nem, nao, ga and every unmarked Vietnamese cue but the slang "ko" and "hok"
# (an unmarked syllable is several words: "cho" dog, "vang" gold, "bo" cow, "tru" pillar).
_FOREIGN_NEVER_LIFTED = _words(
    "nicht kein keine keinen keinem keiner keines ohne nie niemals nichts weder nirgends",
    "niemand ausser nein ausgenommen nunca ningun ninguna ninguno ningunos ningunas nada",
    "jamas tampoco nadie excepto senza nessun nessuna nessuno niente nulla neanche",
    "nemmeno neppure tranne eccetto fuorche tidak tak tanpa bukan jangan belum tiada",
    "nggak gak enggak kecuali selain jamais aucun aucune aucuns aucunes rien nul nulle",
    "sauf hormis sans excepte guere sem nenhum nenhuma nenhuns nenhumas ninguem exceto",
    "sequer niet geen zonder nooit niets nergens noch nimmer behalve uitgezonderd ko hok",
)
# Marked forms of ``_ACCENTED_CUES`` (NFC), by the same rule. Liftable: "não" (brain),
# "né" (dodge) and the Vietnamese verbs and nouns "vắng", "thiếu" ("thiếu nữ"), "cấm"
# ("Tử Cấm Thành"), "tránh", "xóa", "xoá", "bỏ", "khỏi", "miễn" ("miễn phí"), "ngoại"
# ("bà ngoại").
_ACCENTED_NEVER_LIFTED = _nfc(
    (
        "ninguém",
        "jamás",
        "ningún",
        "fuorché",
        "excepté",
        "guère",
        "không",
        "chẳng",
        "chưa",
        "đừng",
        "chớ",
        "chả",
        "trừ",
    )
)
# Protocol-bound (documentation and tests): each never-lifted list with its reason.
NEVER_LIFTED_REASONS: Final = {
    "English core negator, privative or exceptive word": _ENGLISH_NEVER_LIFTED,
    "English negated auxiliary (contraction)": _CONTRACTIONS,
    "core negator, privative or exceptive word of a covered language": _FOREIGN_NEVER_LIFTED,
    "marked core negator or exceptive of a covered language": _ACCENTED_NEVER_LIFTED,
}
# Safety-bound: the English cues that are never lifted, matched on the ASCII skeleton of
# every token, so a diacritic or confusable variant ("nö", Cyrillic o) is the same cue.
# Contractions are matched with and without the apostrophe.
_ENGLISH_NEGATION = _ENGLISH_NEVER_LIFTED | _CONTRACTIONS
# Safety-bound: the English negation, exclusion, removal, absence and privative cues with
# a content sense, as closed whole words. No prefix, suffix or stem rule exists (decision
# 282g, review F-4): "stainless", "removable", "exceptional", "absentee", "lackluster" and
# "prohibitive" are no cues.
_LIFTABLE_CUES = _words(
    "skip skips skipped skipping drop drops dropped dropping delete deletes deleted",
    "deleting deletion erase erases erased erasing remove removes removed removing",
    "removal removals omit omits omitted omitting omission omissions avoid avoids",
    "avoided avoiding avoidance exclude excludes excluded lack lacks lacked lacking",
    "prohibit prohibits prohibited prohibiting prohibition prohibitions forbid forbids",
    "forbade forbidden forbidding free less non rather missing deny denied",
    "denies ban banned bans banning negative negatives negation exclusion exclusions",
    "unwanted undesired absent absence absences excepts excepted exception exceptions",
)
# Safety-bound: the liftable English skeletons that are also marked Vietnamese syllables
# ("bàn" table, "bán" sell, "bản" copy; "nón" hat, "nôn" vomit), the only skeletons a marked
# Vietnamese syllable escapes (R3-GATE-ACCENT). An explicit allowlist, never derived from
# ``_LIFTABLE_CUES``: a later cue is reviewed before it is exempt. The never-lifted "no" and
# "not" are absent on purpose, as the core negators; only ``_NO_FAMILY_WORDS`` frees words.
_ACCENT_EXEMPT_SKELETONS: Final = frozenset({"ban", "non"})
# Safety-bound (decision 385, R3-GATE-NOFAMILY): the closed list of real Vietnamese words whose
# skeleton is the never-lifted "no" or "not" and that stop being that cue: "nô lệ" (slave),
# "nốt" (note), "nơ" (bow), "nó" (it; still deixis for references), "nở" (bloom), "nổ" (burst),
# "nợ" (debt). Matched per word on the raw token after NFC and case folding (never NFKC, so a
# fullwidth or math "n" keeps the cue) and only when no default-ignorable character sits
# inside the token ("n<ZWSP>ốt"), never a syllable shape: "nò", "nõ", "nỗ", "nôt" and every
# look-alike or stray-mark spelling keep the cue; "NÓ" and "Nơ" (case) are the word.
# Known residual: "nó hat", "nơ hat" and "nô hat" have no detector in this gate.
_NO_FAMILY_WORDS: Final = _nfc(("nô", "nốt", "nơ", "nó", "nở", "nổ", "nợ"))


class _Compound(NamedTuple):
    """One phrase of ``_COMPOUND_ENTRIES``: exact words, the word whose cue it frees, whether the
    phrase counts only at a clause end, why."""

    words: tuple[str, ...]
    cue: int
    clause_final: bool
    reason: str


# Safety-bound (decision 385, R3-GATE-COMPOUNDS): the closed table of Vietnamese compounds in
# which a cue word is part of a fixed noun and no negation. The first exemption of a
# never-lifted core negator ("không"), hence a position-bound exact-spelling table and never a
# skeleton rule: every word is the NFC case-folded spelling, the phrase counts only as
# consecutive tokens separated by ASCII spaces on the raw offsets, and only the word at
# ``cue`` loses its cue. A phrase without ``clause_final`` has a fixed word that no follow-up
# changes ("không gian", and the marked "chân dung": in a marked prompt the content word is
# spelled "dung" and the negator needs "đừng", so "chân đừng" stays refused). A ``clause_final``
# phrase ends in the cue ("chân không"): "<noun> không <verb>" is ordinary negation, so it
# counts only when the clause ends right after it (``_PHRASE_CLOSERS`` or the true end of the
# whole text, never a newline). Unmarked spellings ("khong gian") are no entries: an unmarked
# cue stays a cue, except "chan dung" (clause-final). Provenance: the user named each entry in
# decision 385 (the marked "chân dung" without a follow-up condition: decision 389); a printed
# dictionary was not consulted (offline task, assumption for the PM). Residual over-admissions:
# "thiếu nữ trang", "không gian bếp", "không khí hậu"; accepted over-refusal: "trên không trung".
_COMPOUND_ENTRIES: Final = (
    _Compound(("không", "gian"), 0, False, "space (a room, the cosmos); the cue is the first word"),
    _Compound(("không", "khí"), 0, False, "air, atmosphere; the cue is the first word"),
    _Compound(("thiếu", "nữ"), 0, False, "young woman; the cue is the first word"),
    _Compound(("chân", "không"), 1, True, "vacuum; the cue is the last word, clause-final only"),
    _Compound(
        ("trên", "không"), 1, True, "in the air; the cue is the last word, clause-final only"
    ),
    _Compound(
        ("chân", "dung"), 1, False, "portrait; marked dung is the content word, no follow-up"
    ),
    _Compound(("chan", "dung"), 1, True, "portrait written without marks, clause-final only"),
)
# Safety-bound: the characters that end a clause right after a clause-final entry.
_PHRASE_CLOSERS: Final = frozenset(",.;!?)]}")
# Safety-bound: zero-quantity words of English and the covered languages (skeleton forms),
# never lifted: a zero count is the ledger's COUNT typing (``count_zero``), not an
# affirmative span.
_ZERO_WORDS = _words(
    "zero zeros zeroes none nothing nobody nowhere nil naught nought null nul nulla cero nol"
)
# Safety-bound: two-word exclusion cues (skeleton tokens in order), never lifted: as a
# phrase each is exceptive ("rather than" makes the word "rather" alone liftable); other
# parses ("save for retirement", "set apart from") over-refuse (residual R-F4).
_CUE_BIGRAMS = frozenset(
    {
        ("other", "than"),
        ("apart", "from"),
        ("aside", "from"),
        ("save", "for"),
        ("but", "for"),
        ("all", "but"),
        ("rather", "than"),
    }
)
# Safety-bound: Vietnamese negation, exclusion and absence cues with their marks (NFC,
# case-folded), matched exactly on a Vietnamese syllable. "cấm" (forbid), "tránh"
# (avoid) and "xóa"/"xoá" (delete, both tone placements) were added in a2.
_VIETNAMESE_ACCENTED = _nfc(
    (
        "không",
        "chẳng",
        "chưa",
        "đừng",
        "chớ",
        "chả",
        "vắng",
        "thiếu",
        "cấm",
        "tránh",
        "xóa",
        "xoá",
    )
) | frozenset(VIETNAMESE_EXCLUSIONS)
# Safety-bound: the same Vietnamese cues written without marks, matched on an ASCII token
# (and on the skeleton of a token that is not a Vietnamese syllable), plus the slang
# negators "ko" and "hok". Left out on purpose because the plain spelling is a common
# correctly spelled word: "cam" (orange; "cấm" unmarked), "tranh" (painting, refused as
# an image noun instead; "tránh" unmarked), "k" (a single letter) and "hong" ("hồng").
_VIETNAMESE_PLAIN = _words(
    "khong chang chua dung cho cha vang thieu tru ngoai bo khoi mien ko hok xoa"
)
# Safety-bound: every ASCII cue of the other covered languages (de, es, fr, id, it, nl, pt).
_FOREIGN_PLAIN: Final = frozenset(FOREIGN_NEGATORS) | _VIETNAMESE_PLAIN
_ACCENTED_CUES: Final = frozenset(ACCENTED_NEGATORS) | _VIETNAMESE_ACCENTED
# Safety-bound: Chinese cues of the reviewed lexicon plus the zero numeral words, matched
# as substrings of a CJK run (CJK has no word spaces). The only substring rule of the gate:
# the cue is the whole run, which may also hold a pure negator, so no ledger lifts it
# (residual R-F1-CJK: "不锈钢" stainless steel, "非洲" Africa over-refuse).
_CJK_NEGATION = ("没有", "沒有", "不", "没", "沒", "别", "別", "无", "無", "非", "勿", "莫", "未")
# "去掉"/"拿掉" (take away) and the Cantonese "冇" (have not) were added in a2.
_CJK_NEGATION_MORE = ("免", "毋", "甭", "否", "缺", "禁", "除", "去掉", "拿掉", "冇")
_CJK_CUES: Final = (*_CJK_NEGATION, *_CJK_NEGATION_MORE)
# Safety-bound: the "w/o" abbreviation of the reviewed lexicon (slash inside the cue),
# never lifted: it only abbreviates "without".
_SLASH_CUE = re.compile(r"(?<![a-z])w/o(?:ut)?(?![a-z])")

# Reference safety. The lists below are a superset of the denylist families of
# ``auto_reference_safety`` (image nouns, weak nouns near deixis, deixis, number words
# and ordinals, Roman numerals, glued and joined spellings, Vietnamese and CJK forms),
# copied so that module stays byte-identical; a parity property test pins the superset.
# Safety-bound: nouns that can name or index a supplied image (skeleton forms).
_IMAGE_NOUNS = _words(
    "image images img imgs picture pictures pic pics photo photos photograph photographs",
    "figure figures fig figs input inputs reference references ref refs attachment",
    "attachments attached upload uploads uploaded example examples snapshot snapshots",
    "screenshot screenshots exhibit exhibits thumbnail thumbnails",
    "imagen imagenes foto fotos fotografia fotografias figura figuras referencia",
    "referencias bild bilder abbildung abbildungen referenz immagine immagini",
    "riferimento imagem imagens afbeelding afbeeldingen plaatje gambar citra",
)
# Safety-bound: image nouns also refused glued to any other letters ("secondimage",
# "imagexii"); every image noun is also refused glued to a number, an index marker, a
# plural ending or a deictic word.
_GLUED_IMAGE_NOUNS = ("image", "picture", "photo", "screenshot", "snapshot", "thumbnail", "upload")
_GLUED_INDEX_MARKERS = _words("no nr num number")
# Safety-bound: deictic, relative and pronoun words that can point at a supplied image.
_DEIXIS_WORDS = _words(
    "this that these those it its they them their theirs same aforementioned above below",
    "previous prior former latter preceding provided given supplied left right",
    "top bottom upper lower middle center centre other another last next final both each",
    "following earlier later attached uploaded",
)
# Safety-bound: nouns that point at an image only near a deictic word ("left panel").
_WEAK_NOUNS = _words(
    "frame frames panel panels shot shots view views file files sample samples slide",
    "slides page pages version versions option options variant variants candidate",
    "candidates render renders rendering renderings source sources original originals",
    "copy copies layer layers tile tiles crop crops",
)
# Configurable (R-255, ``configs/languages/keyword_gate.json`` ``gate``; read through
# ``_vocabulary()``): ``window`` is how many words around a token count as "nearby" for the
# deictic and image-noun checks. ``head_reach`` is how many words before a waived number any
# veto word (index head, image noun, weak noun, index marker) may sit. Four covers a two-word
# head plus two modifiers ("ví dụ mới tốt Hai") and a one-word head plus two modifiers
# ("Final Big Example Two"); a wider reach would over-block unrelated names. After the number
# the reach is ``head_after``. ``_head_scope`` is the only place that applies them; image and
# weak nouns also stop at a subject preposition (``Vocabulary.prepositions``).
# Safety-bound: cardinal number words (skeleton forms): ``number_words.CARDINAL_WORDS``, shared
# with the ``name-key-v1`` key. Only these and Roman numerals may be waived by a trusted
# ledger sense (R-239).
_CARDINAL_WORDS = CARDINAL_WORDS
# Safety-bound: ordinals (skeleton forms); never waivable, since the ledger has no INDEX
# kind that could tell an ordinal from an image index (R-239, pre-mortem flaw 3).
_ORDINAL_WORDS = _words(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth",
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth",
    "twentieth thirtieth fortieth fiftieth hundredth thousandth",
    "primero primera segundo segunda tercero tercera cuarto cuarta quinto quinta",
    "erste ersten erster zweite zweiten zweiter dritte dritten dritter vierte",
    "deuxieme troisieme quatrieme second seconde",
    "primo prima secondo seconda terzo terza quarto quarta",
    "primeiro primeira segundo segunda terceiro terceira",
    "eerste tweede derde vierde",
    "pertama kedua ketiga keempat",
)
_NUMBER_WORDS = _CARDINAL_WORDS | _ORDINAL_WORDS
# Safety-bound: Roman numerals up to 89 (the reference limits stay below that), matched on
# an unmarked token of two or more letters ("ii", "viii", "xl"; not "vì").
_ROMAN = re.compile(r"(?:xl|l?x{0,3})(?:ix|iv|v?i{0,3})")
# Safety-bound: Vietnamese image nouns, number words, ordinal marker, deixis and weak nouns
# with their marks (exact match on the folded token). "tranh" (painting) is unmarked.
_VIETNAMESE_IMAGE = _nfc(("ảnh", "hình", "tranh"))
# Safety-bound: Russian image nouns (exact match on the folded token), every case form of
# the ``auto_reference_safety`` raw-view lemmas, since Cyrillic keywords are admitted
# (R3-FIX-282-B explore-profile finding: "изображение" passed the gate).
_RUSSIAN_IMAGE = _nfc(
    (
        "изображение",
        "изображения",
        "изображению",
        "изображением",
        "изображении",
        "изображений",
        "изображениям",
        "изображениями",
        "изображениях",
        "картинка",
        "картинки",
        "картинке",
        "картинку",
        "картинкой",
        "картинкою",
        "картинок",
        "картинкам",
        "картинками",
        "картинках",
        "фотография",
        "фотографии",
        "фотографию",
        "фотографией",
        "фотографиею",
        "фотографий",
        "фотографиям",
        "фотографиями",
        "фотографиях",
        "фото",
        "рисунок",
        "рисунка",
        "рисунку",
        "рисунком",
        "рисунке",
        "рисунки",
        "рисунков",
        "рисункам",
        "рисунками",
        "рисунках",
    )
)
_VIETNAMESE_CARDINALS = VIETNAMESE_CARDINALS
# "nhì" (second) and the ordinal marker "thứ" are never waivable.
_VIETNAMESE_NUMBERS = _VIETNAMESE_CARDINALS | _nfc(("nhì", "thứ"))
_VIETNAMESE_DEIXIS = _nfc(
    ("này", "kia", "đó", "nó", "ấy", "trái", "phải", "khác", "cuối", "trước", "sau")
)
_VIETNAMESE_WEAK = _nfc(("khung", "bản", "tấm", "bức", "trang", "tệp"))
_VIETNAMESE_WINDOW_DEIXIS = _VIETNAMESE_DEIXIS | _nfc(("đầu",))
# Safety-bound: CJK image, ordinal and deixis characters (substring match). The position
# characters refuse anywhere in a run ("上" also over-refuses "上海").
_CJK_IMAGE = frozenset("图圖照片像画畫写寫")
_CJK_ORDINAL = frozenset("第")
_CJK_DEIXIS = frozenset("这這那它此该該左右前后後另上下")
# Safety-bound: index markers that number an image.
_INDEX_MARKERS = frozenset("#№")
# Safety-bound: Latin letters inside the admitted ranges that fold to ASCII letters but do
# not decompose under NFKD and are not confusables. Any other Latin letter whose skeleton
# is not ASCII cannot be proven cue-free and refuses as a denial.
_LATIN_FOLDS = str.maketrans(
    {
        "\N{LATIN SMALL LETTER AE}": "ae",
        "\N{LATIN SMALL LIGATURE OE}": "oe",
        "\N{LATIN SMALL LETTER ETH}": "d",
        "\N{LATIN SMALL LETTER THORN}": "th",
    }
)
# Apostrophe look-alikes folded to "'" (quotation marks, modifier letters, primes, accents).
_APOSTROPHES = frozenset(
    "'`"
    "\N{LEFT SINGLE QUOTATION MARK}"
    "\N{RIGHT SINGLE QUOTATION MARK}"
    "\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}"
    "\N{MODIFIER LETTER APOSTROPHE}"
    "\N{MODIFIER LETTER TURNED COMMA}"
    "\N{MODIFIER LETTER REVERSED COMMA}"
    "\N{MODIFIER LETTER PRIME}"
    "\N{ARMENIAN APOSTROPHE}"
    "\N{PRIME}"
    "\N{REVERSED PRIME}"
    "\N{ACUTE ACCENT}"
)
_CONTRACTION = re.compile(r"[a-z]+n't")
# Safety-bound: the Latin letters whose cues are listed (the reviewed ledger's Latin set);
# any other Latin letter is unsupported. Other admitted families are read from the
# knowledge family table. ``_CJK_RANGE`` (the unified ideographs) marks the CJK runs whose
# cue characters are listed.
_LATIN_RANGES = (
    (0x41, 0x5A),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x24F),
    (0x1E00, 0x1EFF),
)
_CJK_RANGE = (0x4E00, 0x9FFF)
# Safety-bound: visible-looking blanks that are not whitespace (braille blank, Hangul
# fillers); they would otherwise glue or split words invisibly.
_BLANK_SYMBOLS = frozenset(
    "\N{BRAILLE PATTERN BLANK}"
    "\N{HANGUL FILLER}"
    "\N{HALFWIDTH HANGUL FILLER}"
    "\N{HANGUL CHOSEONG FILLER}"
    "\N{HANGUL JUNGSEONG FILLER}"
)
# Safety-bound: the non-letter characters a roster subject may hold.
_SUBJECT_PUNCTUATION = frozenset(" -'\N{RIGHT SINGLE QUOTATION MARK}")
# Safety-bound (R-239 veto): the only characters that may follow a waived number word in
# its segment (after spaces); anything else, a word above all, is a counting position. The
# colon is not one: it introduces the enumeration of the counted things ("Dogs Two: a
# retriever and a poodle", "ba con: mèo, chó"). One list serves the name and kinship forms.
_CLAUSE_CLOSERS: Final = frozenset(',.;!?)]}"”»')
# Safety-bound (F-01): the Unicode category of close punctuation also closes a clause, so a
# name in CJK corner brackets ("「Landmark 81」") or fullwidth parentheses is waived like one in
# ASCII ones. "Pf" is not in it (U+2019 is an apostrophe: "Landmark 81's"), nor is CJK
# sentence punctuation (the ideographic full stop and comma), which is not a bracket.
_CLAUSE_CLOSER_CATEGORY: Final = "Pe"
# Safety-bound: the shortest name word a waived number word may follow ("x two" is not).
_MIN_NAME_WORD = 2
# Safety-bound (R-239 kinship form): the closed set of Vietnamese cardinals that are also a
# kinship noun. Only "ba" (father) has a non-count reading in "ba tôi"; every other cardinal
# before a pronoun ("năm con", "hai em", "mười họ") is a count and is never waivable there.
_KINSHIP_NOUNS: Final = _nfc(("ba",))
# Safety-bound (R-239 kinship form, PM triage of attempt 1): the closed Vietnamese personal
# and possessive pronouns that may follow a cardinal used as a kinship noun ("ba tôi" = my
# father), NFC and case-folded, matched exactly (no unaccented folding). "nó" is listed but
# a keyword holding it is still refused by rule 3 as deixis. Two-word forms come first.
_KINSHIP_FOLLOWERS: Final = tuple(
    tuple(unicodedata.normalize("NFC", word) for word in phrase.split())
    for phrase in (
        "chúng tôi",
        "chúng ta",
        "chúng mình",
        "tôi",
        "tao",
        "mình",
        "em",
        "anh",
        "chị",
        "con",
        "cháu",
        "nó",
        "họ",
    )
)
_KINSHIP_POSSESSIVE: Final = unicodedata.normalize("NFC", "của")
# Safety-bound: Vietnamese words whose skeleton reads as a Roman numeral ("vì", "xì", "lì");
# any other marked Roman skeleton ("viiì", "iì") is a numeral spelling and is refused, and
# these three in capitals ("XÌ") are refused too (over-blocks all-capitals Vietnamese).
_VIETNAMESE_ROMAN_WORDS: Final = frozenset({"vi", "xi", "li"})
# Safety-bound (P3): the only digits a name may hold. Other decimal digits are NFKC-stable
# but read as another number to a user of another script; they always refuse.
_ASCII_DIGITS: Final = frozenset("0123456789")
# Safety-bound (P3 veto): what may stand between a name head and its digit run ("Landmark
# 81", "Landmark81", "Landmark-81"); anything else ("No. 81", "Landmark #81") vetoes.
_NAME_DIGIT_GAPS: Final = frozenset({"", "-"})


@dataclass(frozen=True, slots=True)
class KeywordGate:
    """Configured limits of the gate (``generation_pipeline.retrieval``)."""

    max_characters: int
    scripts: frozenset[str]

    def __post_init__(self) -> None:
        if type(self.max_characters) is not int or self.max_characters < 1:
            raise ValueError("max_characters must be a positive integer")
        if not isinstance(self.scripts, frozenset) or not self.scripts:
            raise ValueError("scripts must be a non-empty frozenset")
        if not self.scripts <= KEYWORD_SCRIPTS:
            raise ValueError("scripts must name admitted keyword scripts only")


@dataclass(frozen=True, slots=True)
class NumberWaiver:
    """Number words a trusted ledger sense waived for one keyword (R-239).

    ``spans`` holds, per raw text of the keyword, the offsets (into that text) of the
    waived tokens; ``words`` holds their skeletons and is read only where no offsets
    exist: the normalized query and the roster subject (the same ENTITY text). Only a
    cardinal number word or a Roman numeral is ever waived; every other refusal stands.
    ``named`` (decision 380) says a waived token sits in name form under ``record_match``,
    so the keyword must carry a name key and be matched to an approved label.
    """

    spans: tuple[frozenset[tuple[int, int]], ...]
    words: frozenset[str]
    named: bool = False

    def __post_init__(self) -> None:
        _check_waiver(self.spans, self.words)
        if type(self.named) is not bool:
            raise TypeError("named must be a boolean")


@dataclass(frozen=True, slots=True)
class CueWaiver:
    """Liftable denial cues a trusted planner ledger accounted for in one keyword (282g).

    Same shape as ``NumberWaiver``: per raw text the offsets of the lifted cue tokens, and
    their keys for the normalized query and the roster subject. Only a liftable cue (one
    with a content sense, ``denial_cues``) is ever lifted; zero-quantity and every
    never-lifted cue still refuse.
    """

    spans: tuple[frozenset[tuple[int, int]], ...]
    words: frozenset[str]

    def __post_init__(self) -> None:
        _check_waiver(self.spans, self.words)


@dataclass(frozen=True, slots=True)
class NameDigitWaiver:
    """ASCII digit runs a trusted ledger proved part of one ENTITY name (P3, decision 355).

    Same shape as ``NumberWaiver``: per raw text the offsets of the waived runs, and their
    digit strings for the normalized query and the roster subject. Only a run that
    ``_name_digit_run`` admits is ever waived, and only its numeral refusal; the keyword
    then carries a name key that the knowledge service must match to an approved label.
    """

    spans: tuple[frozenset[tuple[int, int]], ...]
    words: frozenset[str]

    def __post_init__(self) -> None:
        _check_waiver(self.spans, self.words)


def _check_waiver(spans: object, words: object) -> None:
    if not isinstance(spans, tuple) or not all(isinstance(item, frozenset) for item in spans):
        raise TypeError("spans must be a tuple of frozensets")
    if not isinstance(words, frozenset):
        raise TypeError("words must be a frozenset")


@dataclass(frozen=True, slots=True)
class _Token:
    kind: Literal["word", "cjk"]
    start: int
    end: int
    folded: str
    skeleton: str
    # The characters as written (apostrophes unfolded), and whether a default-ignorable
    # character sat between two of them (``n<ZWSP>ốt`` in the skip view).
    raw: str = ""
    split: bool = False


def _shown(character: str) -> str:
    return unicodedata.normalize("NFKC", character)


def _is_cjk(character: str) -> bool:
    return _CJK_RANGE[0] <= ord(character) <= _CJK_RANGE[1]


def _is_apostrophe(character: str) -> bool:
    return character in _APOSTROPHES or _shown(character) in _APOSTROPHES


def _character_class(character: str, *, joined: bool) -> str:
    """Class of one raw character by the form NFKC shows: letter, cjk, apostrophe or other.

    A modifier letter that NFKC does not turn into a letter (U+02BB, U+02C8) is a word break
    unless ``joined`` keeps it inside the word, as the joined view does.
    """

    if _is_apostrophe(character):
        return "apostrophe"
    shown = _shown(character)
    if shown and all(_is_cjk(item) for item in shown):
        return "cjk"
    if not joined and shown and all(unicodedata.category(item) == "Lm" for item in shown):
        return "other"
    if any(unicodedata.category(item)[0] in {"L", "M"} for item in shown):
        return "letter"
    return "other"


# Safety-bound: Vietnamese writes the tone of "oa", "oe" and "uy" on the first vowel ("hòa",
# "tùy") or on the second one ("hoà", "tuỳ"); both spellings are one word. "qu" is a consonant,
# so "quý" is not touched. Applied to table forms only; prompt text is never rewritten, so
# French or Spanish words ("poésie", "Zoé") fold as before.
_TONES: Final = r"[̣̀́̉̃]"
_TONE_ON_FIRST: Final = re.compile(rf"(?<!q)(o(?={_TONES}[ae])|u(?={_TONES}y))({_TONES})([aey])")
_TONE_ON_SECOND: Final = re.compile(rf"(?<!q)(o(?=[ae])|u(?=y))([aey])({_TONES})")


def _casefold(text: str) -> str:
    """Case-folded NFC text that keeps the eszett as a mark."""

    folded = "ß".join(part.casefold() for part in text.split("ß"))
    return unicodedata.normalize("NFC", folded)


def _tone_spellings(folded: str) -> set[str]:
    """``folded`` and its other Vietnamese tone-placement spellings."""

    decomposed = unicodedata.normalize("NFD", folded)
    return {
        folded,
        unicodedata.normalize("NFC", _TONE_ON_FIRST.sub(r"\g<1>\g<3>\g<2>", decomposed)),
        unicodedata.normalize("NFC", _TONE_ON_SECOND.sub(r"\g<1>\g<3>\g<2>", decomposed)),
    }


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", "".join("'" if _is_apostrophe(c) else c for c in text))
    return _casefold(folded)


def _tokens(
    text: str, *, join_apostrophes: bool = False, skip_ignorables: bool = False
) -> list[_Token]:
    """Word and CJK runs with offsets into ``text``.

    By default this is the allowlist split: a word is a maximal run of letters (with their
    marks) and every other character breaks it, including apostrophes, modifier letters
    used as apostrophes, hyphens, dots, digits and invisible characters, so ``other's``
    reads as ``other`` and ``s``. The joined views are read in addition, never instead:
    ``join_apostrophes`` keeps apostrophes and modifier letters inside a word (``don't``),
    ``skip_ignorables`` drops an invisible default-ignorable character (``n<ZWNJ>o`` reads
    as ``no``). Blank-looking symbols always break words.
    """

    tokens: list[_Token] = []
    kind: str | None = None
    start = 0
    end = 0
    kept: list[str] = []
    skipped = False
    split = False

    def close() -> None:
        nonlocal kind, kept, skipped, split
        if kind is not None:
            raw = "".join(kept).rstrip("'")
            if raw.strip("'"):
                folded = _fold(raw)
                token_kind: Literal["word", "cjk"] = "cjk" if kind == "cjk" else "word"
                skeleton = _token_skeleton(raw, folded)
                tokens.append(_Token(token_kind, start, end, folded, skeleton, raw, split))
        kind, kept, skipped, split = None, [], False, False

    for position, character in enumerate(text):
        if character in _BLANK_SYMBOLS:
            close()
            continue
        if is_default_ignorable(character):
            if skip_ignorables:
                skipped = skipped or kind is not None
            else:
                close()
            continue
        current = _character_class(character, joined=join_apostrophes)
        if current == "apostrophe":
            if join_apostrophes and kind == "letter":
                kept.append("'")
                end = position + 1
                continue
            current = "other"
        if current == "other":
            close()
            continue
        if current != kind:
            close()
            kind, start = current, position
        split = split or skipped
        skipped = False
        kept.append(character)
        end = position + 1
    close()
    return tokens


def _views(text: str) -> tuple[list[_Token], ...]:
    """The allowlist split first, then every joined view; each refusal list reads them all."""

    return tuple(
        _tokens(text, join_apostrophes=join, skip_ignorables=skip)
        for join, skip in ((False, False), (True, False), (False, True), (True, True))
    )


def _skeleton(folded: str) -> str:
    return "".join(
        item for item in skeleton_tokens(folded.translate(_LATIN_FOLDS)) if item.isalpha()
    )


# Safety-bound (R3-GATE-COMPOUNDS, review R1 of R3-GATE-NOFAMILY): the one combining mark
# whose case folding is a letter. Casefold turns U+0345 into Greek iota, so "no" + U+0345 read
# as the skeleton "noi" and escaped the cue, although the mark renders like any other accent.
# A sweep of every code point found the mark in three encodings: itself (the only Mn, Mc or Me
# character that folds to a letter), the spacing U+037A (NFKC is a space plus U+0345) and the 63
# precomposed Greek letters with iota subscript (NFKD holds it). Nothing else adds a letter.
# The Latin test of the token reads the same decomposition (math, circled and fullwidth letters
# are Latin there), so the strip cannot be dodged by a compatibility form of the cue word.
_YPOGEGRAMMENI: Final = "\N{COMBINING GREEK YPOGEGRAMMENI}"


def _latin_without_ypogegrammeni(raw: str) -> str | None:
    """The compatibility decomposition of a token with a Latin letter minus U+0345, else None.

    The mark is dropped from the compatibility decomposition of the token, so every encoding of
    it (see ``_YPOGEGRAMMENI``) reads alike. "Latin" is judged on that decomposition too, never
    on the raw character, so a math, circled or fullwidth letter next to the mark counts as the
    Latin letter it renders as. Greek text returns None: the iota subscript is part of the word
    there.
    """

    if raw.isascii():
        return None
    plain = unicodedata.normalize("NFKD", raw)
    if _YPOGEGRAMMENI in plain and any(
        character.isalpha() and letter_script_family(character) == "LATIN" for character in plain
    ):
        return plain.replace(_YPOGEGRAMMENI, "")
    return None


def _token_skeleton(raw: str, folded: str) -> str:
    """The skeleton of a token; in a token with a Latin letter U+0345 is an accent, no letter."""

    plain = _latin_without_ypogegrammeni(raw)
    return _skeleton(folded if plain is None else _fold(plain))


def _unfoldable_latin(folded: str) -> bool:
    """A Latin letter whose skeleton is not an ASCII letter ("ŋ", "ħ"): cues are unprovable."""

    return any(
        character.isalpha()
        and letter_script_family(character) == "LATIN"
        and not _skeleton(character)
        for character in folded
    )


def skeleton_text(text: str) -> str:
    """``text`` folded like the gate's cue matching: NFKC, case, marks, confusables.

    Words are the ASCII skeleton tokens; a run of single letters is joined ("d-o-g" reads
    as "dog"). Used to compare a caller keyword with what the original prompt denies. U+0345
    in a token with a Latin letter is an accent, no iota, exactly as ``_token_skeleton`` reads
    it ("no<U+0345> hat" is "no hat").
    """

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    pieces: list[str] = []
    cursor = 0
    for token in _tokens(text):
        plain = _latin_without_ypogegrammeni(token.raw)
        if plain is not None:
            pieces.extend((text[cursor : token.start], plain))
            cursor = token.end
    text = "".join((*pieces, text[cursor:]))
    words: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if len(run) > 1:
            words.append("".join(run))
        else:
            words.extend(run)
        run.clear()

    for item in skeleton_tokens(_fold(text).translate(_LATIN_FOLDS)):
        if item == "#":
            continue
        if len(item) == 1 and item.isalpha():
            run.append(item)
            continue
        flush()
        words.append(item)
    flush()
    return " ".join(words)


def _accent_exempt(token: _Token) -> bool:
    """Whether ``token`` is a marked Vietnamese syllable that escapes the English skeleton cues.

    An allowlist: every condition must hold, else the token is read on its skeleton as before.
    ``strict_vietnamese_syllable`` admits only Vietnamese letters with at most one tone mark,
    on a vowel, so a look-alike letter of another script, a tone mark on a consonant and
    stacked tone marks never qualify. The Vietnamese cue tables and the unprovable-letter
    check are applied by ``_word_cue`` whatever this returns.
    """

    folded = token.folded
    return (
        not folded.isascii()
        and token.skeleton in _ACCENT_EXEMPT_SKELETONS
        and strict_vietnamese_syllable(folded)
    )


def _no_family_exempt(token: _Token) -> bool:
    """Whether ``token`` is one of the closed list of real words that read as no negation.

    An exact match of the token as written after NFC and case folding, never NFKC: a
    compatibility variant of a letter (fullwidth, math, circled ``n``) keeps the cue, as does
    a token with a default-ignorable character inside it (``n<ZWSP>ốt``). The raw form still
    holds the apostrophe of a joined view: ``nó't`` and ``n'ô`` are not on the list, ASCII
    ``no`` and ``not`` never are, and a look-alike letter or a stray mark changes the form.
    """

    if token.split:
        return False
    return _casefold(unicodedata.normalize("NFC", token.raw)) in _NO_FAMILY_WORDS


def _valid_compound(entry: object) -> bool:
    """Whether ``entry`` is a well-formed phrase: two canonical words, a cue position, a flag."""

    if not isinstance(entry, _Compound):
        return False
    words, cue = entry.words, entry.cue
    return (
        isinstance(entry.clause_final, bool)
        and isinstance(words, tuple)
        and len(words) == 2
        and all(
            isinstance(word, str) and word.isalpha() and word == _casefold(word) for word in words
        )
        and isinstance(cue, int)
        and not isinstance(cue, bool)
        and 0 <= cue < len(words)
    )


def _compound_entries() -> tuple[_Compound, ...]:
    """The usable phrases; a missing, empty or malformed table has none (nothing is exempt)."""

    table = _COMPOUND_ENTRIES
    if not isinstance(table, tuple):
        return ()
    return tuple(entry for entry in table if _valid_compound(entry))


def _compound_exemptions(
    text: str, tokens: Sequence[_Token], following: str = ""
) -> frozenset[int]:
    """Indices into ``tokens`` whose cue one occurrence of a listed phrase frees.

    The scan runs left to right and an occurrence is local: it frees the cue word of that
    occurrence only, so ``không không gian`` keeps the first ``không``. The words are the raw
    tokens after NFC and case folding (never NFKC or a skeleton, so ``chân đừng`` is no phrase
    and a token with a default-ignorable character inside matches nothing). Between two words
    the raw text holds U+0020 only, never punctuation, a hyphen, a no-break space or an invisible
    character. A ``clause_final`` phrase must end the clause: one of ``_PHRASE_CLOSERS`` right
    after its last word, or the true end of the whole text. ``text`` may be a slice of a longer
    text (a ledger segment); ``following`` is then the character after the slice in that text
    ("" at its true end), so a slice end is no clause end: a newline is no closer. Two matched
    entries never share a word in one view (a clause-final one is followed by a closer, and a
    second word that is no head cannot start another), so the scan order is moot. ``denial_cues``
    asks this for every token view, so a view that does not match keeps the cue.
    """

    entries = _compound_entries()
    if not entries:
        return frozenset()
    heads: dict[str, list[_Compound]] = {}
    for entry in entries:
        heads.setdefault(entry.words[0], []).append(entry)
    spellings = [
        _casefold(unicodedata.normalize("NFC", token.raw))
        if token.kind == "word" and not token.split
        else None
        for token in tokens
    ]
    exempt: set[int] = set()
    index = 0
    while index < len(tokens) - 1:
        for entry in heads.get(spellings[index] or "", ()):
            if _compound_at(text, tokens, spellings, index, entry, following):
                exempt.add(index + entry.cue)
                index += len(entry.words) - 1
                break
        index += 1
    return frozenset(exempt)


def _compound_at(
    text: str,
    tokens: Sequence[_Token],
    spellings: Sequence[str | None],
    index: int,
    entry: _Compound,
    following: str,
) -> bool:
    """Whether ``entry`` occurs at ``tokens[index]`` (see ``_compound_exemptions``)."""

    last = index + len(entry.words) - 1
    if last >= len(tokens):
        return False
    for offset, word in enumerate(entry.words):
        if spellings[index + offset] != word:
            return False
        if offset and not _spaces_only(
            text, tokens[index + offset - 1].end, tokens[index + offset].start
        ):
            return False
    if not entry.clause_final:
        return True
    end = tokens[last].end
    after = text[end : end + 1] if end < len(text) else following[:1]
    return not after or after in _PHRASE_CLOSERS


# Safety-bound (R3-GATE-SPACED-VI): the cue words a run of words may spell piece by piece ("n o",
# "n-o-t", "w.i.t.h.o.u.t", "k h ô n g", "đ ừ n g", "kh ông", "wi thout"). The skeleton of every
# word of every cue table that ``_word_cue`` reads (zero, English, liftable, covered foreign and
# Vietnamese, marked and plain), derived and never copied, so a cue added to a table is caught
# spelled out at once. The two open cues that are no table (the ``n't`` regex and ``w/o``) have
# their own spaced rules below. A spaced cue is never lifted (no ledger span covers it), and no
# exemption applies to it: ``_NO_FAMILY_WORDS`` and ``_COMPOUND_ENTRIES`` free a whole raw token
# only, so "n ô" and "k h ô n g gian" refuse. An invariant, fail-closed: a window of two or more
# consecutive words whose joined skeleton is a cue skeleton is a cue.
_SPACED_CUES: Final = frozenset(
    skeleton
    for skeleton in (
        _skeleton(_fold(word))
        for word in (
            _ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES | _FOREIGN_PLAIN | _ACCENTED_CUES
        )
    )
    if len(skeleton) > 1
)
# Safety-bound: the spaced spelling of ``w/o`` and ``w/out`` ("w / o hat"): a cue only when a
# slash sits between the "w" and the next piece, so a bare "w o" stays no cue.
_SPACED_SLASH_CUES: Final = frozenset({"wo", "wout"})
_SPACED_PREFIXES: Final = frozenset(
    cue[:length] for cue in _SPACED_CUES | _SPACED_SLASH_CUES for length in range(1, len(cue) + 1)
)
# Safety-bound: what may sit between two pieces of a cue once a piece is longer than a letter
# (besides whitespace, invisible and blank characters), read on the NFKC form so a fullwidth or
# compatibility form is its ASCII character: any dash (category Pd) and the minus sign, a slash
# (also the fraction and division slashes), an apostrophe or look-alike (``_is_apostrophe``), a
# middle dot, "." and "_". The comma, colon, semicolon and every other mark separate phrases
# ("it's in", "N = 2, on") and would join their words into a false cue; a run of single letters
# keeps every separator.
_PIECE_GAP: Final = frozenset(
    "-._"
    "\N{MINUS SIGN}"
    "/\N{FRACTION SLASH}\N{DIVISION SLASH}"
    "\N{MIDDLE DOT}\N{HYPHENATION POINT}\N{DOT OPERATOR}\N{KATAKANA MIDDLE DOT}"
)
_PIECE_SLASHES: Final = frozenset("/\N{FRACTION SLASH}\N{DIVISION SLASH}")
# Safety-bound: the English clitics an apostrophe splits off a word ("it's", "I'm", "they'd",
# "we'll", "we're", "we've", "don't"). Such a tail is the end of the word before it, not the first
# piece of a spelled-out cue, so a window starting there reports only an English removal or
# negation cue (``_CLITIC_START_CUES``): "it's in" is not "sin", "you're move" is "remove".
# Narrower than any apostrophe: "x'n ot" still starts at "n".
_CLITIC_TAILS: Final = frozenset({"s", "t", "d", "m", "ll", "re", "ve"})
# Safety-bound: the cues a clitic tail may start ("you're move", "he'd elete", "let's kip"): the
# skeleton of every English negation, removal, exclusion and zero word, so a foreign cue stays
# suppressed after a clitic ("it's in" is "sin"). Participles are left out: "they're moving" and
# "you're moved" are ordinary prose and the split spelling "re" + "moving" cannot be told apart.
_CLITIC_START_CUES: Final = frozenset(
    skeleton
    for skeleton in (
        _skeleton(_fold(word)) for word in _ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES
    )
    if not skeleton.endswith(("ing", "ed"))
)


def _mark_only(token: _Token) -> bool:
    """A token written only with combining marks (Mn, Mc, Me), whatever the marks fold to."""

    return bool(token.raw) and all(unicodedata.category(c)[0] == "M" for c in token.raw)


def _invisible(token: _Token) -> bool:
    """A token that is no letter of a spelled word: an empty skeleton or a lone combining mark.

    U+0345 folds to the letter iota (skeleton ``i``) yet renders like any other mark.
    """

    return not token.skeleton or _mark_only(token)


def _plain_gap(text: str, left: int, right: int) -> bool:
    """Whether ``text[left:right]`` is a plain separator between two pieces of a cue.

    The joinable gap class (``_separator``), with default-ignorable characters allowed beside
    it; at least one visible separator is required. A gap that is empty or only invisible joins
    the pieces into one word in the skip view, which applies the word rules (``b<ZWSP>àn`` is
    the marked syllable "bàn", no "ban"), so the piece scan leaves it alone.
    """

    gap = text[left:right]
    return all(
        _separator(character) or is_default_ignorable(character) for character in gap
    ) and any(_separator(character) for character in gap)


def _separator(character: str) -> bool:
    """Whether one character may join two pieces of a cue: whitespace, a dash (Pd or minus), a
    slash, an apostrophe, a middle dot, "." or "_", on the NFKC form; or a blank symbol."""

    if (
        character.isspace()
        or character in _PIECE_GAP
        or character in _BLANK_SYMBOLS
        or _is_apostrophe(character)
    ):
        return True
    shown = _shown(character)
    return bool(shown) and all(
        item.isspace() or item in _PIECE_GAP or unicodedata.category(item) == "Pd" for item in shown
    )


def _has_slash(text: str, left: int, right: int) -> bool:
    return any(item in _PIECE_SLASHES for item in _shown(text[left:right]))


def _clitic_tail(text: str, tokens: Sequence[_Token], index: int) -> bool:
    """Whether ``tokens[index]`` is a clitic split off the word before it ("it" + "'s")."""

    token = tokens[index]
    return (
        index > 0
        and token.skeleton in _CLITIC_TAILS
        and token.start > 0
        and _is_apostrophe(text[token.start - 1])
        and tokens[index - 1].end == token.start - 1
    )


def _letters_end(text: str, token: _Token) -> int:
    """End of the token's letters: the joined views keep a trailing apostrophe in the span."""

    end = token.end
    while end > token.start and _is_apostrophe(text[end - 1]):
        end -= 1
    return end


def _spaced_letter_cues(text: str, tokens: Sequence[_Token]) -> list[tuple[int, int, None]]:
    """Cues spelled in pieces, whatever the separators ("n o", "n-o", "kh ông", "wi thout").

    A piece is a word token of any length, so ``_word_cue`` never sees the joined word. Every
    window of two or more consecutive pieces is joined on the ASCII skeleton and looked up in
    ``_SPACED_CUES`` (every cue table), also inside a longer run ("a n o hat", "k h ô n g").
    A run of single letters accepts every separator; once a piece is longer than a letter every
    gap of the window must be a plain separator (``_plain_gap``), so a punctuation mark ends the
    phrase ("it's in" is no "sin"). A token with an empty skeleton or made only of combining
    marks (a foreign letter, a CJK run, a lone mark) is no piece and no break: it is foreign or
    renders almost invisibly, so it is skipped ("n <U+0300> o"). The window "w" + "o" (+ "ut")
    with a slash between "w" and the next piece is the spaced ``w/o`` cue ("w / o hat"). The cue
    is never lifted and its span runs from the first to the last piece. Each piece adds a letter
    and a window stops growing once no cue starts with its letters, so the scan is linear.
    """

    cues: list[tuple[int, int, None]] = []
    for index, first in enumerate(tokens):
        if first.kind != "word" or _invisible(first) or first.skeleton not in _SPACED_PREFIXES:
            continue
        clitic = _clitic_tail(text, tokens, index)
        joined = ""
        pieces = 0
        longer = False  # a piece longer than a letter is in the window
        plain = True  # every gap so far is a plain separator
        slash = False
        previous_end = first.start
        for position in range(index, len(tokens)):
            last = tokens[position]
            if _invisible(last):
                previous_end = _letters_end(text, last)
                continue
            if last.kind != "word":
                break
            if pieces:
                if not _plain_gap(text, previous_end, last.start):
                    plain = False
                elif joined == "w" and _has_slash(text, previous_end, last.start):
                    slash = True
            longer = longer or len(last.skeleton) > 1
            if longer and not plain:
                break
            joined += last.skeleton
            if joined not in _SPACED_PREFIXES:
                break
            pieces += 1
            previous_end = _letters_end(text, last)
            if pieces > 1 and (
                (joined in _SPACED_CUES and (not clitic or joined in _CLITIC_START_CUES))
                or (slash and joined in _SPACED_SLASH_CUES)
            ):
                cues.append((first.start, last.end, None))
    return cues


def _spaced_contraction_cues(text: str, tokens: Sequence[_Token]) -> list[tuple[int, int, None]]:
    """Spaced ``n't`` contractions ("shan ' t", "s h a n ' t"), the open regex ``_CONTRACTION``.

    A word ending in "n", an apostrophe (any look-alike, spaces allowed) and a lone "t" read
    as ``<stem>n't`` when a letter precedes the "n": a longer word ending in "n", or a lone "n"
    after another word. Whole table contractions ("do n ' t") are cues through
    ``_SPACED_CUES``; this rule adds the regex's open stems ("shan't", "mightn't").
    """

    visible = [token for token in tokens if not _invisible(token)]
    cues: list[tuple[int, int, None]] = []
    for position in range(1, len(visible)):
        left, right = visible[position - 1], visible[position]
        if (
            left.kind != "word"
            or right.kind != "word"
            or right.skeleton != "t"
            or not left.skeleton.endswith("n")
        ):
            continue
        gap = text[left.end : right.start]
        if not any(_is_apostrophe(character) for character in gap) or not all(
            _is_apostrophe(character)
            or character.isspace()
            or character in _BLANK_SYMBOLS
            or is_default_ignorable(character)
            for character in gap
        ):
            continue
        if len(left.skeleton) > 1:
            cues.append((left.start, right.end, None))
        elif position > 1 and visible[position - 2].kind == "word":
            stem = visible[position - 2]
            if len(stem.skeleton) == 1 or _plain_gap(text, stem.end, left.start):
                cues.append((stem.start, right.end, None))
    return cues


def _word_cue(token: _Token) -> tuple[str, bool] | None:
    """The denial code of one word and whether a ledger may lift it, or None (no cue).

    Every list matches whole words only. A word is liftable only when each list that names
    it calls it liftable; an unprovable letter, a zero word and a never-lifted cue are not.
    """

    folded, skeleton = token.folded, token.skeleton
    if _unfoldable_latin(folded):
        return NEGATION_CUE, False
    # The never-lifted English cues refuse in every spelling variant; only the seven words of
    # ``_NO_FAMILY_WORDS`` are no "no" or "not" ("nô lệ", "nơ"). The zero-word and contraction
    # checks stay ahead of or beside it. The liftable skeletons "ban" and "non" are read
    # exactly on a marked Vietnamese syllable ("bàn", "nón"); an unmarked or non-Vietnamese
    # spelling keeps its skeleton reading.
    if skeleton in _ZERO_WORDS:
        return ZERO_QUANTITY, False
    if (skeleton in _ENGLISH_NEGATION and not _no_family_exempt(token)) or _CONTRACTION.fullmatch(
        folded
    ):
        return NEGATION_CUE, False
    named: list[bool] = [True] if skeleton in _LIFTABLE_CUES and not _accent_exempt(token) else []
    if folded in _ACCENTED_CUES:
        named.append(folded not in _ACCENTED_NEVER_LIFTED)
    elif folded.isascii():
        if folded in _FOREIGN_PLAIN:
            named.append(folded not in _FOREIGN_NEVER_LIFTED)
    elif not strict_vietnamese_syllable(folded) and skeleton in _FOREIGN_PLAIN:
        # A marked Vietnamese syllable is matched exactly ("chó" is not "chớ"); a tone mark
        # on a consonant or a second tone mark ("siñ", "nè́") is no Vietnamese syllable.
        named.append(skeleton not in _FOREIGN_NEVER_LIFTED)
    return (NEGATION_CUE, all(named)) if named else None


def _word_denial(token: _Token) -> str | None:
    cue = _word_cue(token)
    return None if cue is None else cue[0]


def _zero_numerals(text: str) -> list[tuple[int, int]]:
    """Spans of numeral runs whose every digit is zero (also fullwidth or CJK forms)."""

    spans: list[tuple[int, int]] = []
    run_start: int | None = None
    all_zero = True
    for position, character in enumerate([*text, ""]):
        value = unicodedata.numeric(character, None) if character else None
        if value is not None:
            if run_start is None:
                run_start, all_zero = position, True
            all_zero = all_zero and value == 0
            continue
        if run_start is not None and all_zero:
            spans.append((run_start, position))
        run_start = None
    return spans


def denial_cues(text: str, following: str = "") -> tuple[tuple[int, int, str | None], ...]:
    """Every negation, exclusion or zero-quantity cue of ``text`` in every view.

    Each cue is its offsets into ``text`` and, for a liftable word only, its skeleton;
    ``None`` marks a cue that nothing may lift. A caller that reads a slice of a longer
    text passes the text right after the slice as ``following`` (one character is read), so
    a clause-final phrase is judged against the whole text, not against the slice end.
    """

    if not isinstance(text, str) or not isinstance(following, str):
        raise TypeError("text must be a string")
    cues: list[tuple[int, int, str | None]] = []
    for tokens in _views(text):
        exempt = _compound_exemptions(text, tokens, following)
        for index, token in enumerate(tokens):
            if token.kind == "cjk":
                # A CJK run has no word spaces: a cue anywhere in it reports the run.
                if any(cue in token.folded for cue in _CJK_CUES):
                    cues.append((token.start, token.end, None))
            elif index in exempt:
                continue
            elif (cue := _word_cue(token)) is not None:
                cues.append((token.start, token.end, token.skeleton if cue[1] else None))
        cues.extend(_spaced_letter_cues(text, tokens))
        cues.extend(_spaced_contraction_cues(text, tokens))
        words = [token for token in tokens if token.kind == "word"]
        for left, right in itertools.pairwise(words):
            if (left.skeleton, right.skeleton) in _CUE_BIGRAMS:
                cues.append((left.start, right.end, None))
    folded = _fold(text)
    for match in _SLASH_CUE.finditer(folded):
        # Offsets are exact only when folding kept the length; otherwise the whole text
        # is reported, so a cue is never placed inside a span that does not hold it.
        start, end = (match.start(), match.end()) if len(folded) == len(text) else (0, len(text))
        cues.append((start, end, None))
    cues.extend((start, end, None) for start, end in _zero_numerals(text))
    return tuple(sorted(set(cues), key=lambda cue: (cue[0], cue[1], cue[2] or "")))


def denial_cue_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Offsets into ``text`` of every negation, exclusion or zero-quantity cue."""

    return tuple(sorted({(start, end) for start, end, _ in denial_cues(text)}))


def cue_skeletons() -> frozenset[str]:
    """The ASCII skeleton of every Latin-script word cue and cue bigram of the gate.

    The word tables are already skeletons; a marked cue is folded by ``skeleton_text`` and a
    bigram is joined ("otherthan"). CJK runs and the "w/o" pattern are matched by their own
    rules and are left out. Callers scan these inside glued words.
    """

    words = (
        _ENGLISH_NEGATION
        | _LIFTABLE_CUES
        | _ZERO_WORDS
        | _FOREIGN_PLAIN
        | _FOREIGN_NEVER_LIFTED
        | {skeleton_text(cue).replace(" ", "") for cue in _ACCENTED_CUES}
        | {"".join(bigram) for bigram in _CUE_BIGRAMS}
    )
    return frozenset(word for word in words if word)


CueLift = Callable[[int, int, str], bool]


def _denial(text: str, lifted: CueLift | None) -> str | None:
    if _zero_numerals(text) or any(
        _word_denial(token) == ZERO_QUANTITY
        for tokens in _views(text)
        for token in tokens
        if token.kind == "word"
    ):
        return ZERO_QUANTITY
    cues = denial_cues(text)
    if lifted is None:
        return NEGATION_CUE if cues else None
    if any(key is None or not lifted(start, end, key) for start, end, key in cues):
        return NEGATION_CUE
    return None


def denial_refusal(text: str) -> str | None:
    """``negation_cue`` or ``zero_quantity`` when ``text`` carries a denial cue, else None."""

    return _denial(text, None)


def _control_refusal(text: str) -> bool:
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Co", "Cs", "Cn"} and not character.isspace():
            return True
        if is_default_ignorable(character) or character in _BLANK_SYMBOLS:
            return True
    return False


def _script_refusal(text: str, scripts: frozenset[str]) -> str | None:
    families = letter_script_families(text)
    if len(families) > 1:
        return SCRIPT_MIXED
    if len(families) != 1:
        return SCRIPT_UNSUPPORTED
    script = _FAMILY_SCRIPT.get(next(iter(families)))
    if script is None or script not in scripts:
        return SCRIPT_UNSUPPORTED
    if script != "latin":
        # The single family above holds every letter (kana, Hangul and Bopomofo are HAN).
        return None
    for character in text:
        if not character.isalpha():
            continue
        code = ord(character)
        if not any(first <= code <= last for first, last in _LATIN_RANGES):
            return SCRIPT_UNSUPPORTED
    return None


def _marked(folded: str) -> bool:
    return (
        any(unicodedata.combining(character) for character in unicodedata.normalize("NFD", folded))
        or "đ" in folded
        or "ß" in folded
    )


def _form_keys(language: str, form: HeadForm) -> tuple[set[str], set[str]]:
    """The exact marked spelling and the skeleton spellings a table word is matched by.

    A marked word of the prompt matches only an exact marked table word; an unmarked word
    matches a skeleton. Vietnamese marked words have no skeleton key ("lần" is a head,
    "Lan" a name), nor does an ambiguous one (``~``: "Große" is not "Größe"); the German
    transliteration ("groesse") is an unmarked spelling of its own and always matches.
    """

    folded = _casefold(unicodedata.normalize("NFC", form.text))
    exact: set[str] = set()
    skeletons: set[str] = set()
    marked = _marked(folded)
    if marked:
        exact |= _tone_spellings(folded) if language == "vi" else {folded}
    if not form.ambiguous and not (marked and language == "vi"):
        skeletons.add(_skeleton(folded))
    umlaut = any(character in folded for character in "äöü")
    if language == "de" and "ß" in folded and _marked(folded.replace("ß", "ss")):
        exact.add(folded.replace("ß", "ss"))  # Swiss "Grösse" is an exact marked spelling too
    # "maß~" transliterates to the English word "mass": only an umlaut makes it unambiguous.
    if language == "de" and (not form.ambiguous or (marked and (umlaut or "ß" not in folded))):
        skeletons.add(_skeleton(german_transliteration(folded)))
    return exact, skeletons


def _pair_keys(word: str) -> set[str]:
    folded = _casefold(unicodedata.normalize("NFC", word))
    return {_skeleton(folded)} | (_tone_spellings(folded) if _marked(folded) else set())


def _table_key(token: _Token) -> str:
    return token.folded if _marked(token.folded) else token.skeleton


def _index_vocabulary(
    tables: KeywordGateTables,
) -> tuple[
    frozenset[str], frozenset[str], frozenset[tuple[str, str]], frozenset[str], frozenset[str]
]:
    """Skeleton and exact heads, adjacent pairs and German or Dutch compound tails."""

    skeletons: set[str] = set()
    exact: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    tail_skeletons: set[str] = set()
    tail_exact: set[str] = set()
    # Tables without English rows (an installed override) have no English word to exclude.
    english = {
        _skeleton(form.text.casefold())
        for form in (all_forms("en") if "en" in tables.languages else ())
    }
    for language in tables.languages:
        for form in all_forms(language):
            words = form.text.split()
            if len(words) == 2:
                # A pair is specific: its unmarked spelling matches too ("vi du").
                left, right = (_pair_keys(word) for word in words)
                pairs.update((first, second) for first in left for second in right)
                continue
            found_exact, found_skeletons = _form_keys(language, form)
            exact |= found_exact
            skeletons |= found_skeletons
            if language in tables.compound_languages:
                tail_exact |= {
                    item
                    for item in found_exact
                    if len(item) >= tables.min_compound_tail or "ß" in item
                }
                tail_skeletons |= {
                    item
                    for item in found_skeletons
                    if len(item) >= tables.min_compound_tail and item not in english
                }
    return (
        frozenset(skeletons),
        frozenset(exact),
        frozenset(pairs),
        frozenset(tail_skeletons),
        frozenset(tail_exact),
    )


def _preposition_vocabulary(
    tables: KeywordGateTables,
) -> tuple[frozenset[str], frozenset[str]]:
    """Skeletons and exact marked words of the subject prepositions of every table language."""

    skeletons: set[str] = set()
    exact: set[str] = set()
    for language in tables.languages:
        for word in subject_prepositions(language):
            found_exact, found_skeletons = _form_keys(language, word)
            exact |= found_exact
            skeletons |= found_skeletons
    return frozenset(skeletons), frozenset(exact)


@dataclass(frozen=True)
class Vocabulary:
    """What the veto reads from the tables (R-255): sizes and the vocabularies of every row.

    Safety-bound (R-239 veto only): index heads are nouns that number a choice, draft, step,
    part, size or measure, derived from the concept table of ``generation_index_heads``
    (every table language, singular and plural). They are not image nouns of
    ``auto_reference_safety`` and refuse nothing by themselves; the veto reads them within
    ``_head_scope``. An open list: an unlisted or ambiguous (``~``) index noun is residual
    R-10 or R-19. Regular English "-s", "-es" and "-ies" plurals are also matched by
    ``_index_head``. German and Dutch write many heads as closed compounds ("Bildnummer",
    "Schuhgröße", "Schoenmaat"): a word that ends with such a head, after a stem of at least
    ``min_compound_stem`` letters, is a head too (tails of at least ``min_compound_tail``
    letters, never an English table word, so "Greatest" is not "test"). The compound
    languages and both minima are configurable (``configs/languages/keyword_gate.json``).

    Prepositions are the words that introduce the depicted subject of an image or weak noun
    ("photo of Henry VIII", "ảnh của Hai"). Matched on any language (like every list here), so
    a word that is also a common word of another language is flagged ``~`` in the table and
    stops nothing. Every table language is read: a language switch would not be monotone (a
    preposition both stops an index reach and makes the word before a number "not a name").
    """

    window: int
    head_reach: int
    head_after: int
    min_compound_stem: int
    index_heads: frozenset[str]
    exact_index_heads: frozenset[str]
    head_pairs: frozenset[tuple[str, str]]
    compound_tails: frozenset[str]
    exact_compound_tails: frozenset[str]
    prepositions: frozenset[str]
    exact_prepositions: frozenset[str]


_VOCABULARY: tuple[KeywordGateTables, Vocabulary] | None = None


def _vocabulary() -> Vocabulary:
    """The vocabulary of the active tables, built at first use and after a new activation."""

    global _VOCABULARY
    tables = active_keyword_gate_tables()
    if _VOCABULARY is None or _VOCABULARY[0] is not tables:
        heads, exact_heads, pairs, tails, exact_tails = _index_vocabulary(tables)
        prepositions, exact_prepositions = _preposition_vocabulary(tables)
        _VOCABULARY = (
            tables,
            Vocabulary(
                window=tables.window,
                head_reach=tables.head_reach,
                head_after=tables.head_after,
                min_compound_stem=tables.min_compound_stem,
                index_heads=heads,
                exact_index_heads=exact_heads,
                head_pairs=pairs,
                compound_tails=tails,
                exact_compound_tails=exact_tails,
                prepositions=prepositions,
                exact_prepositions=exact_prepositions,
            ),
        )
    return _VOCABULARY[1]


def _is_roman(skeleton: str, folded: str) -> bool:
    """A Roman numeral spelled without diacritics (dotless-i look-alikes still count)."""

    return len(skeleton) >= 2 and not _marked(folded) and _ROMAN.fullmatch(skeleton) is not None


def _marked_roman(skeleton: str, folded: str) -> bool:
    """A Roman numeral spelled with a mark ("viiì"): refused, never waivable.

    The marked Vietnamese words "vì", "xì" and "lì" read as Roman skeletons and stay plain
    words; any other marked Roman skeleton is a numeral spelling.
    """

    return (
        len(skeleton) >= 2
        and _marked(folded)
        and _ROMAN.fullmatch(skeleton) is not None
        and skeleton not in _VIETNAMESE_ROMAN_WORDS
    )


def _shouted_roman_word(text: str, token: _Token) -> bool:
    """ "VÌ", "XÌ", "LÌ" in capitals: a Roman numeral spelling, not the Vietnamese word."""

    if token.kind != "word" or token.skeleton not in _VIETNAMESE_ROMAN_WORDS:
        return False
    letters = [character for character in text[token.start : token.end] if character.isalpha()]
    return _marked(token.folded) and len(letters) >= 2 and all(item.isupper() for item in letters)


def _number_like(skeleton: str) -> bool:
    return skeleton in _NUMBER_WORDS or _is_roman(skeleton, skeleton)


def _glued_image_noun(skeleton: str) -> bool:
    """``secondimage``, ``imagexii``, ``figno``, ``leftphoto``, ``figs`` (glued forms)."""

    for noun in _GLUED_IMAGE_NOUNS:
        if skeleton != noun and (skeleton.startswith(noun) or skeleton.endswith(noun)):
            return True
    for noun in _IMAGE_NOUNS:
        if skeleton.startswith(noun) and skeleton != noun:
            rest = skeleton[len(noun) :]
            if rest in {"s", "es"} or _number_like(rest) or rest in _GLUED_INDEX_MARKERS:
                return True
        if skeleton.endswith(noun) and skeleton != noun:
            head = skeleton[: -len(noun)]
            if _number_like(head) or head in _DEIXIS_WORDS:
                return True
    return False


def _cjk_reference(folded: str) -> str | None:
    if any(character in _CJK_IMAGE for character in folded):
        return IMAGE_REFERENCE
    if any(character in _CJK_DEIXIS for character in folded):
        return DEIXIS
    if any(character in _CJK_ORDINAL for character in folded):
        return NUMERAL
    return None


def _word_reference(token: _Token) -> str | None:
    skeleton, folded = token.skeleton, token.folded
    if (
        skeleton in _IMAGE_NOUNS
        or folded in _VIETNAMESE_IMAGE
        or folded in _RUSSIAN_IMAGE
        or _glued_image_noun(skeleton)
    ):
        return IMAGE_REFERENCE
    if skeleton in _DEIXIS_WORDS or folded in _VIETNAMESE_DEIXIS:
        return DEIXIS
    if (
        skeleton in _NUMBER_WORDS
        or folded in _VIETNAMESE_NUMBERS
        or _is_roman(skeleton, folded)
        or _marked_roman(skeleton, folded)
    ):
        return NUMERAL
    return None


def _joined_reference(words: Sequence[_Token]) -> str | None:
    """Weak nouns near deixis, split spellings ("pho to") and single-letter runs."""

    for position, token in enumerate(words):
        if token.skeleton in _WEAK_NOUNS or token.folded in _VIETNAMESE_WEAK:
            window = _vocabulary().window
            nearby = words[max(0, position - window) : position + 1 + window]
            if any(
                item.skeleton in _DEIXIS_WORDS or item.folded in _VIETNAMESE_WINDOW_DEIXIS
                for item in nearby
            ):
                return DEIXIS
    skeletons = [token.skeleton for token in words]
    for size in (2, 3):
        for start in range(len(skeletons) - size + 1):
            joined = "".join(skeletons[start : start + size])
            if joined in _IMAGE_NOUNS or _glued_image_noun(joined):
                return IMAGE_REFERENCE
    run: list[str] = []
    for skeleton in [*skeletons, ""]:
        if len(skeleton) == 1:
            run.append(skeleton)
            continue
        joined = "".join(run)
        if len(run) >= 2 and any(noun in joined for noun in _IMAGE_NOUNS):
            return IMAGE_REFERENCE
        run = []
    return None


def _waivable_number(token: _Token) -> bool:
    """A cardinal number word or Roman numeral: the only refusal a ledger sense may waive.

    Image nouns, index markers, deixis, ordinals, zero words, digits and every other
    numeral character are never waivable (R-239, pre-mortem flaws 2 and 3).
    """

    if token.kind != "word" or _word_reference(token) != NUMERAL:
        return False
    if token.skeleton in _ORDINAL_WORDS or token.skeleton in _ZERO_WORDS:
        return False
    return (
        token.skeleton in _CARDINAL_WORDS
        or token.folded in _VIETNAMESE_CARDINALS
        or _is_roman(token.skeleton, token.folded)
    )


def _numeric(character: str) -> bool:
    return unicodedata.numeric(character, None) is not None


def digit_runs(text: str) -> tuple[tuple[int, int], ...]:
    """Offsets of every maximal run of ASCII digits in ``text``."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return tuple(
        (match.start(), match.end()) for match in re.finditer(r"[0-9]+", text, flags=re.ASCII)
    )


def _name_digit_run(text: str, start: int, end: int) -> bool:
    """A maximal ASCII digit run that may belong to a name (the only waivable digits).

    Not all zeros (zero is a quantity, never lifted); no letter, mark or other numeral glued
    after it ("81st", "2nd", an enclosing mark) or a mark or numeral before it; no numeral
    joined to it through one character on either side ("81-82", "8.1", "1,000", "3/4").
    """

    run = text[start:end]
    if not run or any(item not in _ASCII_DIGITS for item in run) or set(run) == {"0"}:
        return False
    after = text[end] if end < len(text) else ""
    before = text[start - 1] if start > 0 else ""
    if after and unicodedata.category(after)[0] in {"L", "M", "N"}:
        return False
    if before and unicodedata.category(before)[0] in {"M", "N"}:
        return False
    if after and not after.isspace() and end + 1 < len(text) and _numeric(text[end + 1]):
        return False
    return not (before and not before.isspace() and start >= 2 and _numeric(text[start - 2]))


def _reference_refusal(
    text: str,
    waived: Callable[[_Token], bool] | None = None,
    digits: Callable[[int, int, str], bool] | None = None,
) -> str | None:
    if any(character in _INDEX_MARKERS for character in text):
        return IMAGE_REFERENCE
    for tokens in _views(text):
        for token in tokens:
            found = _cjk_reference(token.folded) if token.kind == "cjk" else _word_reference(token)
            if found is None and _shouted_roman_word(text, token):
                found = NUMERAL
            if found is None:
                continue
            if waived is not None and _waivable_number(token) and waived(token):
                continue
            return found
        joined = _joined_reference([token for token in tokens if token.kind == "word"])
        if joined is not None:
            return joined
    # Any other numeral (digits in every script, circled and fullwidth forms) can index an
    # image; "dog 2" and "dog two" refuse alike. Only an ASCII digit run of a proven name
    # (``NameDigitWaiver``) is lifted.
    lifted: set[int] = set()
    if digits is not None:
        for start, end in digit_runs(text):
            if _name_digit_run(text, start, end) and digits(start, end, text[start:end]):
                lifted.update(range(start, end))
    if any(_numeric(character) and index not in lifted for index, character in enumerate(text)):
        return NUMERAL
    return None


def _span_waiver(spans: frozenset[tuple[int, int]]) -> Callable[[_Token], bool]:
    return lambda token: (token.start, token.end) in spans


def _word_waiver(words: frozenset[str]) -> Callable[[_Token], bool]:
    return lambda token: token.skeleton in words


def _digit_span_waiver(spans: frozenset[tuple[int, int]]) -> Callable[[int, int, str], bool]:
    return lambda start, end, _run: (start, end) in spans


def _digit_word_waiver(words: frozenset[str]) -> Callable[[int, int, str], bool]:
    return lambda _start, _end, run: run in words


def _cue_span_lift(spans: frozenset[tuple[int, int]]) -> CueLift:
    return lambda start, end, _key: (start, end) in spans


def _cue_word_lift(words: frozenset[str]) -> CueLift:
    return lambda _start, _end, key: key in words


def _refusal(
    raw_texts: Sequence[str],
    text: str,
    *,
    max_characters: int,
    scripts: frozenset[str],
    waiver: NumberWaiver | None = None,
    cue_waiver: CueWaiver | None = None,
    digit_waiver: NameDigitWaiver | None = None,
    raw_by_words: bool = False,
) -> str | None:
    for index, candidate in enumerate((*raw_texts, text)):
        lifted: CueLift | None = None
        if cue_waiver is not None:
            # Offsets exist only for a raw prompt span; the query and the roster subject
            # are read by skeleton (proven for every occurrence by the ledger side).
            by_words = raw_by_words or index == len(raw_texts)
            lifted = (
                _cue_word_lift(cue_waiver.words)
                if by_words
                else _cue_span_lift(cue_waiver.spans[index])
            )
        denial = _denial(candidate, lifted)
        if denial is not None:
            return denial
    if any(_control_refusal(candidate) for candidate in (*raw_texts, text)):
        return CONTROL_CHARACTER
    if not text.strip():
        return EMPTY_TEXT
    if unicodedata.normalize("NFKC", text) != text:
        return COMPATIBILITY_FORM
    if len(text) > max_characters:
        return TEXT_TOO_LONG
    script = _script_refusal(text, scripts)
    if script is not None:
        return script
    for index, candidate in enumerate(raw_texts):
        waived: Callable[[_Token], bool] | None = None
        if waiver is not None:
            waived = (
                _word_waiver(waiver.words) if raw_by_words else _span_waiver(waiver.spans[index])
            )
        digits: Callable[[int, int, str], bool] | None = None
        if digit_waiver is not None:
            digits = (
                _digit_word_waiver(digit_waiver.words)
                if raw_by_words
                else _digit_span_waiver(digit_waiver.spans[index])
            )
        reference = _reference_refusal(candidate, waived, digits)
        if reference is not None:
            return reference
    query_waived = None if waiver is None else _word_waiver(waiver.words)
    query_digits = None if digit_waiver is None else _digit_word_waiver(digit_waiver.words)
    return _reference_refusal(text, query_waived, query_digits)


def keyword_refusal(
    raw_texts: Sequence[str],
    query: str,
    gate: KeywordGate,
    *,
    waiver: NumberWaiver | None = None,
    cue_waiver: CueWaiver | None = None,
    digit_waiver: NameDigitWaiver | None = None,
) -> str | None:
    """Why a normalized keyword ``query`` (from the prompt spans ``raw_texts``) is refused.

    ``None`` admits it. A code in ``DENIAL_REFUSALS`` means the text itself carries a
    denial; any other code means the query is unsupported. ``waiver`` (built only by
    ``generation_keywords`` from a trusted ledger) lifts the numeral refusal of exactly
    the cardinal and Roman tokens it names; ``cue_waiver`` (same origin) lifts exactly
    the liftable denial cues it names; ``digit_waiver`` (same origin) lifts exactly the
    name digit runs it names. None lifts any other rule.
    """

    if not isinstance(query, str) or isinstance(raw_texts, str):
        raise TypeError("query must be a string and raw_texts a sequence of strings")
    if not all(isinstance(item, str) for item in raw_texts):
        raise TypeError("raw_texts must hold strings only")
    given_kinds: tuple[tuple[NumberWaiver | CueWaiver | NameDigitWaiver | None, type], ...] = (
        (waiver, NumberWaiver),
        (cue_waiver, CueWaiver),
        (digit_waiver, NameDigitWaiver),
    )
    for given, kind in given_kinds:
        if given is None:
            continue
        if not isinstance(given, kind):
            raise TypeError(f"waiver must be a {kind.__name__}")
        if len(given.spans) != len(raw_texts):
            raise ValueError("waiver must hold one span set per raw text")
    return _refusal(
        raw_texts,
        query,
        max_characters=gate.max_characters,
        scripts=gate.scripts,
        waiver=waiver,
        cue_waiver=cue_waiver,
        digit_waiver=digit_waiver,
    )


def surface_refusal(text: str, gate: KeywordGate) -> str | None:
    """Why ``text`` fails the surface rules alone, or ``None``: the checks of ``keyword_refusal``
    before its reference rules (denial cue, zero quantity, control character, empty,
    compatibility form, length, one admitted script). It lifts nothing and checks no numeral,
    image noun or deixis: the untrusted-ledger path (decision 531) has no ledger to prove those
    from, and relies on its own subject cleaning and the negation judge instead."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(gate, KeywordGate):
        raise TypeError("gate must be a KeywordGate")
    denial = _denial(text, None)
    if denial is not None:
        return denial
    if _control_refusal(text):
        return CONTROL_CHARACTER
    if not text.strip():
        return EMPTY_TEXT
    if unicodedata.normalize("NFKC", text) != text:
        return COMPATIBILITY_FORM
    if len(text) > gate.max_characters:
        return TEXT_TOO_LONG
    return _script_refusal(text, gate.scripts)


def number_tokens(text: str) -> tuple[tuple[int, int, str], ...]:
    """Offsets and skeleton of every waivable number token of ``text`` in every view."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    found = {
        (token.start, token.end, token.skeleton)
        for tokens in _views(text)
        for token in tokens
        if _waivable_number(token)
    }
    return tuple(sorted(found))


def _plain_word(token: _Token) -> bool:
    """A word that names nothing a reference could point at (no number, noun or deixis)."""

    return (
        token.kind == "word"
        and len(token.skeleton) >= _MIN_NAME_WORD
        and _word_reference(token) is None
        and not _glued_image_noun(token.skeleton)
        and token.skeleton not in _WEAK_NOUNS
        and token.folded not in _VIETNAMESE_WEAK
        and token.skeleton not in _GLUED_INDEX_MARKERS
        and not _index_head(token)
        and not _subject_preposition(token)
    )


def _subject_preposition(token: _Token) -> bool:
    vocabulary = _vocabulary()
    if _marked(token.folded):
        return token.folded in vocabulary.exact_prepositions
    return token.skeleton in vocabulary.prepositions


def _index_head(token: _Token) -> bool:
    """A noun that numbers a choice, draft, step, part or size ("Index", "Take", "số")."""

    vocabulary = _vocabulary()
    if _marked(token.folded):
        # A marked word matches an exact marked table word only ("dễ" is not "de").
        # A compound with a marked stem ends with a marked or a plain table word.
        return token.folded in vocabulary.exact_index_heads or _compound_head(
            token.folded, vocabulary.exact_compound_tails | vocabulary.compound_tails
        )
    skeleton = token.skeleton
    forms = {skeleton, skeleton.removesuffix("s"), skeleton.removesuffix("es")}
    if skeleton.endswith("ies"):
        forms.add(skeleton[:-3] + "y")
    return bool(forms & vocabulary.index_heads) or _compound_head(
        skeleton, vocabulary.compound_tails
    )


def _compound_head(word: str, tails: frozenset[str]) -> bool:
    """A German or Dutch closed compound that ends with a head ("Bildnummer", "Schoenmaat")."""

    stem = _vocabulary().min_compound_stem
    return any(word.endswith(tail) and len(word) - len(tail) >= stem for tail in tails)


def _head_scope(words: Sequence[_Token], position: int) -> tuple[int, int, int]:
    """The word indexes every veto list reads around the number at ``position`` (one reach).

    Returns the first and the end index of the scope and the first index of the subject
    run: the words after the nearest subject preposition that has a word between it and
    the number ("photo of Henry VIII"). Reference nouns before that run belong to a larger
    phrase and do not count; index heads and markers always count.
    """

    vocabulary = _vocabulary()
    low = max(0, position - vocabulary.head_reach)
    high = position + 1 + vocabulary.head_after
    run = low
    for index in range(position - 2, low - 1, -1):
        if _subject_preposition(words[index]):
            run = index + 1
            break
    return low, high, run


def _reference_noun(token: _Token) -> bool:
    """An image noun or weak noun: it numbers a supplied image only without a subject."""

    return (
        token.skeleton in _IMAGE_NOUNS
        or token.folded in _VIETNAMESE_IMAGE
        or token.folded in _RUSSIAN_IMAGE
        or _glued_image_noun(token.skeleton)
        or token.skeleton in _WEAK_NOUNS
        or token.folded in _VIETNAMESE_WEAK
    )


def _index_word(token: _Token) -> bool:
    """An index marker or index head: it numbers a choice, draft, step or part."""

    return token.skeleton in _GLUED_INDEX_MARKERS or _index_head(token)


def _veto_scope(words: Sequence[_Token], position: int) -> bool:
    low, high, run = _head_scope(words, position)
    if any(_reference_noun(word) for word in words[run:high]):
        return True
    if any(_index_word(word) for word in words[low:high]):
        return True
    # A two-word head ("ví dụ") counts when its word nearest the number is in scope: the last
    # word before the number, the first word after it.
    pairs = _vocabulary().head_pairs
    return any(
        (_table_key(left), _table_key(right)) in pairs
        for left, right in itertools.pairwise(words[max(0, low - 1) : high + 1])
    )


def _closes_clause(raw: str, position: int, high: int) -> bool:
    """Only spaces, then the end of the segment or a clause closer (``_CLAUSE_CLOSERS`` or a
    character of Unicode category ``_CLAUSE_CLOSER_CATEGORY``)."""

    while position < high and raw[position] == " ":
        position += 1
    return (
        position >= high
        or raw[position] in _CLAUSE_CLOSERS
        or unicodedata.category(raw[position]) == _CLAUSE_CLOSER_CATEGORY
    )


def _spaces_only(raw: str, left: int, right: int) -> bool:
    return right > left and raw[left:right] == " " * (right - left)


def _name_form(
    raw: str, words: Sequence[_Token], index: int, *, low: int, first: int, text: str
) -> bool:
    """Rules N2 and N3 (N1, the clause end, is checked by the caller)."""

    token = words[index]
    if index == 0:
        return False
    head = words[index - 1]
    if head.start + low < first or not _spaces_only(raw, head.end + low, token.start + low):
        return False
    if not _plain_word(head):
        return False
    shown = unicodedata.normalize("NFC", raw[token.start + low : token.end + low])
    letters = [character for character in shown if character.isalpha()]
    if not letters or not letters[0].isupper():
        return False
    if _is_roman(token.skeleton, token.folded) and not all(
        character.isupper() for character in letters
    ):
        return False
    return any(character.islower() for character in text)


def _kinship_form(
    raw: str,
    words: Sequence[_Token],
    index: int,
    *,
    low: int,
    high: int,
    entity: tuple[int, int],
) -> bool:
    """Rules K1-K3: a Vietnamese cardinal, then an optional "của" and one closed follower.

    Followers are matched on their exact accented form, so "ba toi" never qualifies;
    anything after the follower but a clause end vetoes, since "con" is also a
    classifier ("ba con mèo").
    """

    first, last = entity
    token = words[index]
    if token.folded not in _KINSHIP_NOUNS:
        return False
    if index > 0 and words[index - 1].start + low >= first and not _plain_word(words[index - 1]):
        return False
    position = index + 1
    if position < len(words) and words[position].folded == _KINSHIP_POSSESSIVE:
        position += 1
    for follower in _KINSHIP_FOLLOWERS:
        chosen = words[position : position + len(follower)]
        if tuple(item.folded for item in chosen) != follower:
            continue
        chain = words[index : position + len(follower)]
        if not all(
            _spaces_only(raw, left.end + low, right.start + low)
            for left, right in itertools.pairwise(chain)
        ):
            return False
        tail = chain[-1].end + low
        return tail <= last and _closes_clause(raw, tail, high)
    return False


def number_in_name_position(
    raw: str,
    start: int,
    end: int,
    *,
    entity: tuple[int, int],
    segment: tuple[int, int],
) -> bool:
    """The deterministic R-239 veto: True only when ``raw[start:end]`` is not a count
    (``number_position_form`` names which form admitted it)."""

    return number_position_form(raw, start, end, entity=entity, segment=segment) is not None


def number_position_form(
    raw: str,
    start: int,
    end: int,
    *,
    entity: tuple[int, int],
    segment: tuple[int, int],
) -> Literal["name", "kinship"] | None:
    """The form in which ``raw[start:end]`` is not a count, or None when it may be one.

    An allowlist of two shapes, read on the authoritative prompt (never on a slice). Both
    need rules 1 and 2, then exactly one of the name form (N) or the kinship form (K):

    1. Whole words: the token and the ENTITY span start and end on word boundaries.
    2. No index word (image noun, weak noun, index marker, or an index head such as
       "Index", "Take", "Chapter", "Größe", "ví dụ", "số") in ``_head_scope``: four words
       before the token and two after, one reach for every list.

    Name form ("Henry VIII", "anh Ba"):

    N1. No counting position: after the token, only spaces and then the end of its
        segment or a clause closer (``_CLAUSE_CLOSERS`` or Unicode close punctuation, so
        "「Landmark 81」" closes like "(Landmark 81)"); any following word (an unlisted classifier
        such as "pho", a plural or partitive noun, an adjective) vetoes, unless K holds.
    N2. A name head: spaces only, then a plain word of at least two letters inside the
        ENTITY span; a number, ordinal, image noun, weak noun, index marker or deixis
        word as the head vetoes.
    N3. Name spelling: the token starts with an upper-case letter (a Roman numeral is
        upper case throughout) and its segment holds a lower-case letter, so neither
        "dog two" nor an all-capitals prompt is read as a name.

    Kinship form ("ba tôi", "ba của em", "ba con" at a clause end; the user's father case):

    K1. The token is the kinship noun "ba" (father, ``_KINSHIP_NOUNS``); every other
        cardinal before a pronoun ("năm con", "hai em") is a count, and no other language
        has a kinship form.
    K2. After it: spaces only, an optional "của", then one closed Vietnamese personal or
        possessive pronoun of ``_KINSHIP_FOLLOWERS`` with its exact accents, all inside
        the ENTITY span, then only a clause end as in N1.
        Any other word, before or after the pronoun, vetoes ("ba con mèo", "ba tôi và
        mèo", "năm mới", "ba toi").
    K3. A word before the token inside the ENTITY span is a plain word (as in N2).
    """

    low, high = segment
    first, last = entity
    if not (0 <= low <= first <= start < end <= last <= high <= len(raw)):
        return None
    if any(_cuts_a_word(raw, position) for position in (first, start, end, last)):
        return None
    text = raw[low:high]
    words = [item for item in _tokens(text) if item.kind == "word"]
    found = [
        index
        for index, item in enumerate(words)
        if (item.start + low, item.end + low) == (start, end)
    ]
    if len(found) != 1:
        return None
    for view in _views(text):
        view_words = [item for item in view if item.kind == "word"]
        for position, item in enumerate(view_words):
            if (item.start + low, item.end + low) != (start, end):
                continue
            if _veto_scope(view_words, position):
                return None
    (index,) = found
    if _closes_clause(raw, end, high):
        return "name" if _name_form(raw, words, index, low=low, first=first, text=text) else None
    return (
        "kinship" if _kinship_form(raw, words, index, low=low, high=high, entity=entity) else None
    )


def _cuts_a_word(raw: str, position: int) -> bool:
    return 0 < position < len(raw) and all(
        _character_class(raw[index], joined=True) != "other" for index in (position - 1, position)
    )


def digit_in_name_position(
    raw: str,
    start: int,
    end: int,
    *,
    entity: tuple[int, int],
    segment: tuple[int, int],
) -> bool:
    """The deterministic P3 veto: True only when the digit run ``raw[start:end]`` may be a
    name part ("Landmark 81"), read on the authoritative prompt. An allowlist; ALL hold:

    D1. ``_name_digit_run`` admits the run in its segment (ASCII, not all zeros, no ordinal
        suffix, range, decimal or other numeral joined to it).
    D2. The ENTITY span starts and ends on word boundaries.
    D3. A name head: the word right before the run, inside the ENTITY span, glued to it or
        separated by spaces only or one hyphen, is a plain word (as in N2: no number,
        ordinal, image noun, weak noun, index marker, index head or deixis), in every view.
    D4. No index word or reference noun in ``_head_scope`` around the run, as rule 2.
    D5. The run closes its clause (as N1): "Landmark 81 towers" is a counting position.

    No capitalization rule: a lifted keyword is only a candidate; the knowledge service must
    still match its whole name to an approved label (``name-key-v1``), else it is capped.
    """

    low, high = segment
    first, last = entity
    if not (0 <= low <= first <= start < end <= last <= high <= len(raw)):
        return False
    text = raw[low:high]
    if not _name_digit_run(text, start - low, end - low):
        return False
    if any(_cuts_a_word(raw, position) for position in (first, last)):
        return False
    if not _closes_clause(raw, end, high):
        return False
    for view in _views(text):
        words = [item for item in view if item.kind == "word"]
        before = [index for index, item in enumerate(words) if item.end + low <= start]
        if not before:
            return False
        index = before[-1]
        head = words[index]
        gap = raw[head.end + low : start]
        if head.start + low < first or not (
            gap in _NAME_DIGIT_GAPS or _spaces_only(raw, head.end + low, start)
        ):
            return False
        if not _plain_word(head):
            return False
        run = _Token("word", start - low, end - low, raw[start:end], "")
        if _veto_scope([*words[: index + 1], run, *words[index + 1 :]], index + 1):
            return False
    return True


def generation_subject_refusal(
    subject: object,
    *,
    waived_numbers: frozenset[str] = frozenset(),
    waived_cues: frozenset[str] = frozenset(),
    waived_digits: frozenset[str] = frozenset(),
) -> str | None:
    """Why a roster subject (the ENTITY text the ledger bound) cannot name a reference.

    The subject is letters, marks, spaces, hyphens and apostrophes within the editor
    subject bound and passes every gate rule; the admitted scripts are all listed ones,
    since the configured script set already bounded the keyword query that holds it.
    ``waived_numbers`` are the skeletons the keyword's ledger sense waived inside this
    same ENTITY text (``GenerationKeyword.waived_numbers``); only their numeral refusal
    is lifted. ``waived_cues`` are the liftable cue skeletons the ledger accounted for in
    it (``GenerationKeyword.waived_cues``); only their denial refusal is lifted.
    ``waived_digits`` are the name digit runs of a name-matched keyword (P3); only then may
    the subject hold ASCII digits, and only those runs' numeral refusal is lifted.
    """

    if not all(
        isinstance(item, frozenset) for item in (waived_numbers, waived_cues, waived_digits)
    ):
        raise TypeError("waived_numbers, waived_cues and waived_digits must be frozensets")
    if not isinstance(subject, str) or not subject.strip():
        return EMPTY_TEXT
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return TEXT_TOO_LONG
    for character in subject:
        if unicodedata.category(character)[0] in {"L", "M"}:
            continue
        if character in _SUBJECT_PUNCTUATION:
            continue
        if waived_digits and character in _ASCII_DIGITS:
            continue
        return SUBJECT_CHARACTER
    normalized = unicodedata.normalize("NFC", subject)
    waiver = NumberWaiver(spans=(frozenset(),), words=waived_numbers)
    cue_waiver = CueWaiver(spans=(frozenset(),), words=waived_cues)
    digit_waiver = NameDigitWaiver(spans=(frozenset(),), words=waived_digits)
    return _refusal(
        (subject,),
        normalized,
        max_characters=MAX_REFERENCE_SUBJECT,
        scripts=KEYWORD_SCRIPTS,
        waiver=waiver if waived_numbers else None,
        cue_waiver=cue_waiver if waived_cues else None,
        digit_waiver=digit_waiver if waived_digits else None,
        raw_by_words=True,
    )


def generation_subject_is_safe(
    subject: object,
    *,
    waived_numbers: frozenset[str] = frozenset(),
    waived_cues: frozenset[str] = frozenset(),
    waived_digits: frozenset[str] = frozenset(),
) -> bool:
    return (
        generation_subject_refusal(
            subject,
            waived_numbers=waived_numbers,
            waived_cues=waived_cues,
            waived_digits=waived_digits,
        )
        is None
    )


__all__ = [
    "COMPATIBILITY_FORM",
    "CONTROL_CHARACTER",
    "DEIXIS",
    "DENIAL_REFUSALS",
    "EMPTY_TEXT",
    "IMAGE_REFERENCE",
    "KEYWORD_SCRIPTS",
    "NEGATION_CUE",
    "NUMERAL",
    "SCRIPT_MIXED",
    "SCRIPT_UNSUPPORTED",
    "SUBJECT_CHARACTER",
    "TEXT_TOO_LONG",
    "ZERO_QUANTITY",
    "CueLift",
    "CueWaiver",
    "KeywordGate",
    "KeywordScript",
    "NameDigitWaiver",
    "NumberWaiver",
    "cue_skeletons",
    "denial_cue_spans",
    "denial_cues",
    "denial_refusal",
    "digit_in_name_position",
    "digit_runs",
    "generation_subject_is_safe",
    "generation_subject_refusal",
    "keyword_refusal",
    "number_in_name_position",
    "number_position_form",
    "number_tokens",
    "skeleton_text",
    "surface_refusal",
]

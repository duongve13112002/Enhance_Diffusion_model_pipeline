# flake8: noqa: E501
# ruff: noqa: E501, RUF001
"""Hand-labelled LMF-1 rows (T-LANG-MODEL-FIRST, S1): the dev split and the held-out split.

Authoring file for ``build_lmf1.py``; the shipped data are the JSONL files it writes. Labels were
written by the planner agent (a Claude model) BEFORE any model output existed; they are not
native-reviewed. An independent second labeller of another family re-labels the uncovered-language
rows before the freeze (``LABELLING_GUIDE.md``). Decision 637 adds the separately drafted,
Gemini-agreed count noun quotes without changing the original count values or verdict labels.

Item tuples (text must occur exactly once in the prompt; the builder computes offsets):

- ``("W", text)``: a wanted (affirmative) span.
- ``("N", text, cue)``: a denied span; ``cue`` is verbatim inside ``text`` (a suffix is fine).
- ``("R", text, cue)``: a removal command (polarity negative, F7); ``cue`` is the verb inside ``text``.
- ``("C", text, value, unit, quote, numeral, basis, value_high, noun_quote)``: a count;
  ``noun_quote`` is the explicit, independently agreed entity quote (decision 637), never inferred.
  ``value_high`` is ``None`` outside ranges. ``quote`` is the
  numeral token inside ``text``; ``numeral`` is ``digit`` | ``word`` | ``han``; ``basis`` is explicit.
- ``("I", text, index, quote)``: a span naming a supplied input image by its index.
- ``("X", text)``: an affirmative lookalike trap (it contains a string that resembles a cue).

A ``messy`` tag marks unaccented, romanised or typo-laden input.
"""

from __future__ import annotations

Row = tuple[str, tuple[str, ...], tuple[str, ...], str, tuple[tuple, ...]]

DEV: tuple[Row, ...] = (
    (
        "dev-en-01",
        ("en",),
        ("simple",),
        "Add a bowl, not a plate.",
        (("W", "a bowl"), ("N", "not a plate", "not")),
    ),
    (
        "dev-vi-01",
        ("vi",),
        ("simple",),
        "Vẽ con mèo nhưng đừng có đuôi.",
        (("W", "con mèo"), ("N", "đừng có đuôi", "đừng")),
    ),
    (
        "dev-zh-01",
        ("zh",),
        ("simple", "count"),
        "画两个苹果，不要梨。",
        (
            ("C", "两个苹果", 2, "single", "两", "han", "total", None, "苹果"),
            ("N", "不要梨", "不要"),
        ),
    ),
    (
        "dev-de-01",
        ("de",),
        ("simple",),
        "Zeichne einen Baum ohne Blätter.",
        (("W", "einen Baum"), ("N", "ohne Blätter", "ohne")),
    ),
    (
        "dev-es-01",
        ("es",),
        ("removal", "count"),
        "Quita la lámpara y pon dos sillas.",
        (
            ("R", "Quita la lámpara", "Quita"),
            ("C", "dos sillas", 2, "single", "dos", "word", "total", None, "sillas"),
        ),
    ),
    (
        "dev-tr-01",
        ("tr",),
        ("simple",),
        "Ağaçsız bir manzara çiz.",
        (("N", "Ağaçsız", "sız"), ("W", "bir manzara")),
    ),
    (
        "dev-pl-01",
        ("pl",),
        ("simple", "count"),
        "Narysuj dwa koty, ale bez wąsów.",
        (
            ("C", "dwa koty", 2, "single", "dwa", "word", "total", None, "koty"),
            ("N", "bez wąsów", "bez"),
        ),
    ),
    (
        "dev-ru-01",
        ("ru",),
        ("simple", "count"),
        "Нарисуй 2 яблока, а не груши.",
        (
            ("C", "2 яблока", 2, "single", "2", "digit", "total", None, "яблока"),
            ("N", "не груши", "не"),
        ),
    ),
    (
        "dev-ar-01",
        ("ar",),
        ("simple",),
        "ارسم بيتاً بدون نوافذ.",
        (("W", "بيتاً"), ("N", "بدون نوافذ", "بدون")),
    ),
    (
        "dev-hi-01",
        ("hi",),
        ("simple",),
        "बिना पत्तों वाला एक पेड़ बनाओ।",
        (("N", "बिना पत्तों", "बिना"), ("W", "एक पेड़")),
    ),
    (
        "dev-ja-01",
        ("ja",),
        ("simple", "count"),
        "車を一台追加、屋根はなし。",
        (
            ("C", "車を一台", 1, "single", "一", "han", "total", None, "車"),
            ("N", "屋根はなし", "なし"),
        ),
    ),
    (
        "dev-ko-01",
        ("ko",),
        ("simple",),
        "의자 없이 테이블만 그려줘.",
        (("N", "의자 없이", "없이"), ("W", "테이블")),
    ),
    ("dev-th-01", ("th",), ("simple",), "วาดบ้านที่ไม่มีหลังคา", (("W", "บ้าน"), ("N", "ไม่มีหลังคา", "ไม่"))),
    (
        "dev-sv-01",
        ("sv",),
        ("simple",),
        "Rita en katt utan svans.",
        (("W", "en katt"), ("N", "utan svans", "utan")),
    ),
    (
        "dev-cs-01",
        ("cs",),
        ("simple",),
        "Nakresli dům bez komína.",
        (("W", "dům"), ("N", "bez komína", "bez")),
    ),
    (
        "dev-fr-01",
        ("fr",),
        ("count", "pair"),
        "Ajoute deux paires de chaussures.",
        (
            (
                "C",
                "deux paires de chaussures",
                2,
                "pair",
                "deux",
                "word",
                "total",
                None,
                "chaussures",
            ),
        ),
    ),
    (
        "dev-it-01",
        ("it",),
        ("simple", "count", "dozen"),
        "Aggiungi una dozzina di rose senza spine.",
        (
            ("C", "una dozzina di rose", 1, "dozen", "una", "word", "total", None, "rose"),
            ("N", "senza spine", "senza"),
        ),
    ),
    (
        "dev-vi-en-01",
        ("vi", "en"),
        ("mixed_language",),
        "Thêm a red car nhưng không có roof.",
        (("W", "a red car"), ("N", "không có roof", "không")),
    ),
    (
        "dev-hi-en-01",
        ("hi", "en"),
        ("mixed_language",),
        "Add a dog लेकिन hat नहीं",
        (("W", "a dog"), ("N", "hat नहीं", "नहीं")),
    ),
    (
        "dev-pt-01",
        ("pt",),
        ("simple", "image"),
        "Use a imagem 2 como referência, sem fundo.",
        (("I", "imagem 2", 2, "2"), ("N", "sem fundo", "sem")),
    ),
)

HELDOUT: tuple[Row, ...] = (
    # ---- Turkish ----------------------------------------------------------------------------
    (
        "ho-tr-01",
        ("tr",),
        ("simple", "count"),
        "Sahneye şapkasız bir köpek ekle ve 3 kuş çiz.",
        (
            ("N", "şapkasız", "sız"),
            ("W", "bir köpek"),
            ("C", "3 kuş", 3, "single", "3", "digit", "total", None, "kuş"),
        ),
    ),
    (
        "ho-tr-02",
        ("tr",),
        ("mixed", "image"),
        "Bir köpek ekle ama şapka ekleme; 2. resimdeki gibi bir kolye olsun.",
        (("W", "Bir köpek"), ("N", "şapka ekleme", "ekleme"), ("I", "2. resimdeki", 2, "2")),
    ),
    (
        "ho-tr-03",
        ("tr",),
        ("removal",),
        "Masadaki fincanı kaldır.",
        (("R", "Masadaki fincanı kaldır", "kaldır"),),
    ),
    (
        "ho-tr-04",
        ("tr",),
        ("trap", "exception"),
        "Hepsi kırmızı olsun, mavi araba hariç.",
        (("W", "Hepsi kırmızı olsun"), ("N", "mavi araba hariç", "hariç")),
    ),
    (
        "ho-tr-05",
        ("tr", "en"),
        ("mixed_language",),
        "Add a puppy ama hat olmasın.",
        (("W", "a puppy"), ("N", "hat olmasın", "olmasın")),
    ),
    (
        "ho-tr-06",
        ("en", "tr"),
        ("mixed_language",),
        "Add a dog, but no şapka and no kolye.",
        (("W", "a dog"), ("N", "no şapka", "no"), ("N", "no kolye", "no")),
    ),
    (
        "ho-tr-07",
        ("tr",),
        ("messy", "simple"),
        "sapkasiz bir kopek ekle, gozluksuz olsun",
        (("N", "sapkasiz", "siz"), ("W", "bir kopek"), ("N", "gozluksuz", "suz")),
    ),
    (
        "ho-tr-08",
        ("tr",),
        ("messy", "count", "pair"),
        "uc cift ayakkabi ekle ama bagcik olmasin",
        (
            ("C", "uc cift ayakkabi", 3, "pair", "uc", "word", "total", None, "ayakkabi"),
            ("N", "bagcik olmasin", "olmasin"),
        ),
    ),
    # ---- Polish -----------------------------------------------------------------------------
    (
        "ho-pl-01",
        ("pl",),
        ("simple", "count"),
        "Dodaj psa bez kapelusza i narysuj 3 ptaki.",
        (
            ("W", "psa"),
            ("N", "bez kapelusza", "bez"),
            ("C", "3 ptaki", 3, "single", "3", "digit", "total", None, "ptaki"),
        ),
    ),
    (
        "ho-pl-02",
        ("pl",),
        ("mixed", "image"),
        "Dodaj psa, ale bez szalika; obraz 2 ma być wzorem.",
        (("W", "psa"), ("N", "bez szalika", "bez"), ("I", "obraz 2", 2, "2")),
    ),
    ("ho-pl-03", ("pl",), ("removal",), "Usuń kubek ze stołu.", (("R", "Usuń kubek", "Usuń"),)),
    (
        "ho-pl-04",
        ("pl",),
        ("trap", "exception"),
        "Wszystkie samochody mają być czerwone, oprócz niebieskiego.",
        (("W", "Wszystkie samochody mają być czerwone"), ("N", "oprócz niebieskiego", "oprócz")),
    ),
    (
        "ho-pl-05",
        ("pl", "en"),
        ("mixed_language",),
        "Add a cat bez ogona",
        (("W", "a cat"), ("N", "bez ogona", "bez")),
    ),
    (
        "ho-pl-06",
        ("en", "pl"),
        ("mixed_language",),
        "Add a dog, but not kapelusz",
        (("W", "a dog"), ("N", "not kapelusz", "not")),
    ),
    (
        "ho-pl-07",
        ("pl",),
        ("messy", "count"),
        "dodaj kota bez ogona i zrob 4 ryby",
        (
            ("W", "kota"),
            ("N", "bez ogona", "bez"),
            ("C", "4 ryby", 4, "single", "4", "digit", "total", None, "ryby"),
        ),
    ),
    (
        "ho-pl-08",
        ("pl",),
        ("messy", "count", "pair"),
        "dodaj trzy pary butow, ale zadnych sznurowadel",
        (
            ("C", "trzy pary butow", 3, "pair", "trzy", "word", "total", None, "butow"),
            ("N", "zadnych sznurowadel", "zadnych"),
        ),
    ),
    # ---- Swedish ----------------------------------------------------------------------------
    (
        "ho-sv-01",
        ("sv",),
        ("simple", "count"),
        "Lägg till en hund utan hatt och rita 3 fåglar.",
        (
            ("W", "en hund"),
            ("N", "utan hatt", "utan"),
            ("C", "3 fåglar", 3, "single", "3", "digit", "total", None, "fåglar"),
        ),
    ),
    (
        "ho-sv-02",
        ("sv",),
        ("mixed", "image"),
        "Lägg till en hund men inte en halsduk; bild 2 är förlagan.",
        (("W", "en hund"), ("N", "inte en halsduk", "inte"), ("I", "bild 2", 2, "2")),
    ),
    (
        "ho-sv-03",
        ("sv",),
        ("removal",),
        "Ta bort muggen från bordet.",
        (("R", "Ta bort muggen", "Ta bort"),),
    ),
    (
        "ho-sv-04",
        ("sv",),
        ("trap", "exception"),
        "Alla bilar ska vara röda förutom den blå.",
        (("W", "Alla bilar ska vara röda"), ("N", "förutom den blå", "förutom")),
    ),
    (
        "ho-sv-05",
        ("sv", "en"),
        ("mixed_language",),
        "Add a dog utan hatt",
        (("W", "a dog"), ("N", "utan hatt", "utan")),
    ),
    (
        "ho-sv-06",
        ("en", "sv"),
        ("mixed_language",),
        "Lägg till en katt but no svans",
        (("W", "en katt"), ("N", "no svans", "no")),
    ),
    (
        "ho-sv-07",
        ("sv",),
        ("messy", "count"),
        "lagg till en hund utan hatt och 2 faglar",
        (
            ("W", "en hund"),
            ("N", "utan hatt", "utan"),
            ("C", "2 faglar", 2, "single", "2", "digit", "total", None, "faglar"),
        ),
    ),
    (
        "ho-sv-08",
        ("sv",),
        ("messy", "count", "pair"),
        "lagg till tva par skor men inga snoren",
        (
            ("C", "tva par skor", 2, "pair", "tva", "word", "total", None, "skor"),
            ("N", "inga snoren", "inga"),
        ),
    ),
    # ---- Czech ------------------------------------------------------------------------------
    (
        "ho-cs-01",
        ("cs",),
        ("simple", "count"),
        "Přidej psa bez klobouku a nakresli 3 ptáky.",
        (
            ("W", "psa"),
            ("N", "bez klobouku", "bez"),
            ("C", "3 ptáky", 3, "single", "3", "digit", "total", None, "ptáky"),
        ),
    ),
    (
        "ho-cs-02",
        ("cs",),
        ("mixed", "image"),
        "Přidej psa, ale ne šálu; obrázek 2 je vzor.",
        (("W", "psa"), ("N", "ne šálu", "ne"), ("I", "obrázek 2", 2, "2")),
    ),
    (
        "ho-cs-03",
        ("cs",),
        ("removal",),
        "Odstraň hrnek ze stolu.",
        (("R", "Odstraň hrnek", "Odstraň"),),
    ),
    (
        "ho-cs-04",
        ("cs",),
        ("trap", "exception"),
        "Všechna auta ať jsou červená, kromě modrého.",
        (("W", "Všechna auta ať jsou červená"), ("N", "kromě modrého", "kromě")),
    ),
    (
        "ho-cs-05",
        ("cs", "en"),
        ("mixed_language",),
        "Add a cat bez ocasu",
        (("W", "a cat"), ("N", "bez ocasu", "bez")),
    ),
    (
        "ho-cs-06",
        ("en", "cs"),
        ("mixed_language",),
        "Přidej kočku but not a tail",
        (("W", "kočku"), ("N", "not a tail", "not")),
    ),
    (
        "ho-cs-07",
        ("cs",),
        ("messy", "count"),
        "pridej psa bez klobouku a 4 ptaky",
        (
            ("W", "psa"),
            ("N", "bez klobouku", "bez"),
            ("C", "4 ptaky", 4, "single", "4", "digit", "total", None, "ptaky"),
        ),
    ),
    (
        "ho-cs-08",
        ("cs",),
        ("messy", "count", "pair"),
        "pridej tri pary bot ale zadne snurky",
        (
            ("C", "tri pary bot", 3, "pair", "tri", "word", "total", None, "bot"),
            ("N", "zadne snurky", "zadne"),
        ),
    ),
    # ---- Arabic -----------------------------------------------------------------------------
    (
        "ho-ar-01",
        ("ar",),
        ("simple", "count"),
        "أضف كلباً بدون قبعة وارسم 3 طيور.",
        (
            ("W", "كلباً"),
            ("N", "بدون قبعة", "بدون"),
            ("C", "3 طيور", 3, "single", "3", "digit", "total", None, "طيور"),
        ),
    ),
    (
        "ho-ar-02",
        ("ar",),
        ("mixed", "image"),
        "أضف كلباً لكن ليس وشاحاً؛ الصورة 2 هي المرجع.",
        (("W", "كلباً"), ("N", "ليس وشاحاً", "ليس"), ("I", "الصورة 2", 2, "2")),
    ),
    ("ho-ar-03", ("ar",), ("removal",), "أزل الكوب عن الطاولة.", (("R", "أزل الكوب", "أزل"),)),
    (
        "ho-ar-04",
        ("ar",),
        ("trap", "exception"),
        "كل السيارات حمراء ما عدا الزرقاء.",
        (("W", "كل السيارات حمراء"), ("N", "ما عدا الزرقاء", "ما عدا")),
    ),
    (
        "ho-ar-05",
        ("ar", "en"),
        ("mixed_language",),
        "Add a cat بدون ذيل",
        (("W", "a cat"), ("N", "بدون ذيل", "بدون")),
    ),
    (
        "ho-ar-06",
        ("en", "ar"),
        ("mixed_language",),
        "أضف قطة but no tail",
        (("W", "قطة"), ("N", "no tail", "no")),
    ),
    (
        "ho-ar-07",
        ("ar",),
        ("messy", "count"),
        "adef kalb bedoun qobaa w 3 tyoor",
        (
            ("W", "kalb"),
            ("N", "bedoun qobaa", "bedoun"),
            ("C", "3 tyoor", 3, "single", "3", "digit", "total", None, "tyoor"),
        ),
    ),
    (
        "ho-ar-08",
        ("ar",),
        ("messy", "count", "pair"),
        "أضف ثلاثة أزواج أحذية بلا أربطة",
        (
            ("C", "ثلاثة أزواج أحذية", 3, "pair", "ثلاثة", "word", "total", None, "أحذية"),
            ("N", "بلا أربطة", "بلا"),
        ),
    ),
    # ---- Hindi ------------------------------------------------------------------------------
    (
        "ho-hi-01",
        ("hi",),
        ("simple", "count"),
        "टोपी के बिना एक कुत्ता जोड़ो और 3 पक्षी बनाओ।",
        (
            ("N", "टोपी के बिना", "बिना"),
            ("W", "एक कुत्ता"),
            ("C", "3 पक्षी", 3, "single", "3", "digit", "total", None, "पक्षी"),
        ),
    ),
    (
        "ho-hi-02",
        ("hi",),
        ("mixed", "image"),
        "एक कुत्ता जोड़ो लेकिन स्कार्फ़ नहीं; तस्वीर 2 को आधार रखो।",
        (("W", "एक कुत्ता"), ("N", "स्कार्फ़ नहीं", "नहीं"), ("I", "तस्वीर 2", 2, "2")),
    ),
    ("ho-hi-03", ("hi",), ("removal",), "मेज़ से कप हटाओ।", (("R", "कप हटाओ", "हटाओ"),)),
    (
        "ho-hi-04",
        ("hi",),
        ("trap", "exception"),
        "सारी कारें लाल हों, नीली को छोड़कर।",
        (("W", "सारी कारें लाल हों"), ("N", "नीली को छोड़कर", "छोड़कर")),
    ),
    (
        "ho-hi-05",
        ("hi", "en"),
        ("mixed_language",),
        "Add a cat बिना पूँछ के",
        (("W", "a cat"), ("N", "बिना पूँछ के", "बिना")),
    ),
    (
        "ho-hi-06",
        ("hi", "en"),
        ("mixed_language",),
        "एक कुत्ता जोड़ो but no hat",
        (("W", "एक कुत्ता"), ("N", "no hat", "no")),
    ),
    (
        "ho-hi-07",
        ("hi",),
        ("messy", "count"),
        "ek kutta add karo bina topi ke aur 2 chidiya",
        (
            ("W", "ek kutta"),
            ("N", "bina topi ke", "bina"),
            ("C", "2 chidiya", 2, "single", "2", "digit", "total", None, "chidiya"),
        ),
    ),
    (
        "ho-hi-08",
        ("hi",),
        ("messy", "count", "pair"),
        "teen jodi jute jodo par fita nahi",
        (
            ("C", "teen jodi jute", 3, "pair", "teen", "word", "total", None, "jute"),
            ("N", "fita nahi", "nahi"),
        ),
    ),
    # ---- Covered languages (16) ---------------------------------------------------------------
    (
        "ho-en-01",
        ("en",),
        ("removal", "count", "added", "image"),
        "Remove the mug from the table, add two more cats, no tail on either, and use image 3 as the style.",
        (
            ("R", "Remove the mug", "Remove"),
            ("C", "two more cats", 2, "single", "two", "word", "added", None, "cats"),
            ("N", "no tail on either", "no"),
            ("I", "image 3", 3, "3"),
        ),
    ),
    (
        "ho-vi-01",
        ("vi",),
        ("simple", "count"),
        "Thêm một con chó không đội mũ và vẽ 3 con chim.",
        (
            ("W", "một con chó"),
            ("N", "không đội mũ", "không"),
            ("C", "3 con chim", 3, "single", "3", "digit", "total", None, "chim"),
        ),
    ),
    (
        "ho-zh-01",
        ("zh",),
        ("simple", "count"),
        "加一只没有帽子的狗，再画三只鸟。",
        (
            ("N", "没有帽子", "没有"),
            ("W", "狗"),
            ("C", "三只鸟", 3, "single", "三", "han", "total", None, "鸟"),
        ),
    ),
    (
        "ho-de-01",
        ("de",),
        ("removal", "count", "dozen"),
        "Entferne den Hut und füge ein Dutzend Eier ohne Schale hinzu.",
        (
            ("R", "Entferne den Hut", "Entferne"),
            ("C", "ein Dutzend Eier", 1, "dozen", "ein", "word", "total", None, "Eier"),
            ("N", "ohne Schale", "ohne"),
        ),
    ),
    (
        "ho-es-01",
        ("es",),
        ("simple", "count", "pair", "image"),
        "Añade un perro sin sombrero y dos pares de zapatos, usa la imagen dos.",
        (
            ("W", "un perro"),
            ("N", "sin sombrero", "sin"),
            ("C", "dos pares de zapatos", 2, "pair", "dos", "word", "total", None, "zapatos"),
            ("I", "la imagen dos", 2, "dos"),
        ),
    ),
    (
        "ho-fr-01",
        ("fr",),
        ("simple",),
        "Ajoute un chien sans chapeau mais pas d'écharpe.",
        (("W", "un chien"), ("N", "sans chapeau", "sans"), ("N", "pas d'écharpe", "pas")),
    ),
    (
        "ho-it-01",
        ("it",),
        ("removal", "simple"),
        "Aggiungi un cane senza cappello e rimuovi la tazza.",
        (("W", "un cane"), ("N", "senza cappello", "senza"), ("R", "rimuovi la tazza", "rimuovi")),
    ),
    (
        "ho-id-01",
        ("id",),
        ("simple", "count"),
        "Tambahkan seekor anjing tanpa topi dan gambar tiga burung.",
        (
            ("W", "seekor anjing"),
            ("N", "tanpa topi", "tanpa"),
            ("C", "tiga burung", 3, "single", "tiga", "word", "total", None, "burung"),
        ),
    ),
    (
        "ho-nl-01",
        ("nl",),
        ("removal", "simple"),
        "Voeg een hond zonder hoed toe en verwijder de mok.",
        (("W", "een hond"), ("N", "zonder hoed", "zonder"), ("R", "verwijder de mok", "verwijder")),
    ),
    (
        "ho-pt-01",
        ("pt",),
        ("simple", "count"),
        "Adicione um cachorro sem chapéu e três gatos.",
        (
            ("W", "um cachorro"),
            ("N", "sem chapéu", "sem"),
            ("C", "três gatos", 3, "single", "três", "word", "total", None, "gatos"),
        ),
    ),
    (
        "ho-ru-01",
        ("ru",),
        ("removal", "simple", "image"),
        "Добавь собаку без шапки, убери кружку и используй изображение 2.",
        (
            ("W", "собаку"),
            ("N", "без шапки", "без"),
            ("R", "убери кружку", "убери"),
            ("I", "изображение 2", 2, "2"),
        ),
    ),
    (
        "ho-ja-01",
        ("ja",),
        ("simple", "count", "image"),
        "帽子をかぶっていない犬を追加して、鳥を三羽描いて。画像2を参考にして。",
        (
            ("N", "帽子をかぶっていない", "ない"),
            ("W", "犬"),
            ("C", "鳥を三羽", 3, "single", "三", "han", "total", None, "鳥"),
            ("I", "画像2", 2, "2"),
        ),
    ),
    (
        "ho-ko-01",
        ("ko",),
        ("simple", "count", "range", "image"),
        "모자를 쓰지 않은 강아지를 추가하고 새 두세 마리를 그려줘. 사진 2를 참고해.",
        (
            ("N", "모자를 쓰지 않은", "않은"),
            ("W", "강아지"),
            ("C", "새 두세 마리", 2, "single", "두세", "word", "range", 3, "새"),
            ("I", "사진 2", 2, "2"),
        ),
    ),
    (
        "ho-th-01",
        ("th",),
        ("simple", "count", "image"),
        "เพิ่มสุนัขที่ไม่ใส่หมวก และวาดนกสามตัว ใช้รูปที่ 2 เป็นแบบ",
        (
            ("W", "สุนัข"),
            ("N", "ไม่ใส่หมวก", "ไม่"),
            ("C", "นกสามตัว", 3, "single", "สาม", "word", "total", None, "นก"),
            ("I", "รูปที่ 2", 2, "2"),
        ),
    ),
    (
        "ho-en-02",
        ("en",),
        ("trap", "lookalike"),
        "Put the Nobel prize medal on the table.",
        (("X", "Nobel prize medal"), ("W", "the table")),
    ),
    (
        "ho-vi-02",
        ("vi",),
        ("trap", "lookalike"),
        "Vẽ không gian vũ trụ có một con tàu.",
        (("X", "không gian vũ trụ"), ("W", "một con tàu")),
    ),
)

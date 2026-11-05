"""Pre-registered extension of the Qwen3-VL-Embedding evaluation (T-VL-EMBED fix round 1).

Reviews A F-1 and B B-1 found the first frozen set too thin for the claim of decision 558
("every language, and any mix of languages, many pairs and triples"): five languages and 23 of the
28 language pairs sat below ``language_min_queries`` on the confirm side, and the set had no
no-match query for the N059 gate. This module adds, for the same corpus and the same seeded concept
split:

* the **extension block**: for every monolingual cell (fr, id, ja, ko, th), every one of the 28
  language pairs and a set of triples that places each pair inside at least one triple, exactly
  ``CELL_QUERIES`` confirm-side queries per cell, each naming one corpus concept;
* the **N059 block**: ``NO_MATCH`` independent off-corpus subjects and ``NEAR_MISS`` near-miss
  subjects (right domain, wrong attribute or place), one query per subject, spread over the
  languages and mixed families. They have no gold concept: any accepted top-1 is a false accept.

Extension queries are template-composed from a per-concept subject bank, a request prefix (carrier)
and a style suffix (tag), each written in the language the query row claims for that part, so a
mixed query really mixes the languages of its family. Agent-authored; no language is
native-reviewed. The table is hashed with the rest of the freeze before any vector exists.
"""

# ruff: noqa: RUF001, E501
# The Chinese, Japanese and Thai strings keep their native punctuation verbatim; the query and
# subject banks are data tables, one entry per line, so line length is not wrapped there.
from __future__ import annotations

import itertools
import re
from collections import Counter
from collections.abc import Mapping, Sequence

from .vl_embed_queries import SPEC_TEXT, QuerySetError, fold

# Protocol-bound: the language codes of the registered set and the rows per extension cell.
LANGUAGES = ("en", "fr", "id", "ja", "ko", "th", "vi", "zh")
EXTENSION_MONOLINGUAL = ("fr", "id", "ja", "ko", "th")
CELL_QUERIES = 10
NO_MATCH = 72
NEAR_MISS = 24
# Triples chosen so that every one of the 28 pairs lies in at least one triple; four of them
# (fr+id+ja, fr+ko+th, id+th+zh, fr+id+zh) contain neither en nor vi.
TRIPLES: tuple[tuple[str, str, str], ...] = (
    ("fr", "id", "ja"),
    ("fr", "ko", "th"),
    ("id", "th", "zh"),
    ("en", "id", "ko"),
    ("fr", "id", "zh"),
    ("fr", "id", "vi"),
    ("en", "ja", "vi"),
    ("en", "th", "zh"),
    ("ja", "ko", "zh"),
    ("ko", "th", "vi"),
    ("en", "fr", "vi"),
    ("ja", "th", "zh"),
    ("en", "vi", "zh"),
)
PAIRS: tuple[tuple[str, str], ...] = tuple(itertools.combinations(LANGUAGES, 2))
_NO_PLACE = frozenset({"en", "vi"})
_OTHER = frozenset(LANGUAGES) - _NO_PLACE

SPEC_TEXT_V2 = (
    SPEC_TEXT.replace(
        "# T-VL-EMBED pre-registered evaluation spec (decision 558)",
        "# T-VL-EMBED pre-registered evaluation spec v2 (decision 558, fix round 1)",
    )
    .replace(
        "Queries: vl_embed_queries.py, 14 per concept (378), agent-authored, Vietnamese and every other\n"
        "language NOT native-reviewed; mixed-language queries carry a mix_family tag (any pair or triple).\n",
        "Queries: vl_embed_queries.py (14 per concept, 378) plus vl_embed_extension.py: 10 confirm-side\n"
        "queries for each of fr, id, ja, ko, th, each of the 28 language pairs and each of 13 triples\n"
        "(every pair lies in a triple), and 72 no-match plus 24 near-miss queries without a gold concept\n"
        "(N059). Agent-authored; Vietnamese and every other language NOT native-reviewed; mixed-language\n"
        "queries carry a mix_family tag.\n",
    )
    .replace(
        "Arms: A0 Qwen3-Embedding-0.6B text hybrid (production scorer); A1 Qwen3-VL-Embedding-2B text hybrid\n"
        "(2048 and 1024 dimensions); A2 VL text-to-image only; A3 fusion of A1 text order and A2 image order\n"
        "(weighted reciprocal-rank fusion), parameters fitted on the fit concepts only.\n",
        "Scorer: the production HybridReferenceRetriever.score_records_async over an FTS5 snapshot built\n"
        "from the corpus documents (lexical channel and fusion exactly as production, profile settings);\n"
        "A3 applies the production apply_image_channel to that result. A2 is the VL image component alone.\n"
        "Arms: A0 Qwen3-Embedding-0.6B hybrid; A1 Qwen3-VL-Embedding-2B hybrid (2048 and 1024\n"
        "dimensions); A2 VL text-to-image only; A3 A1 hybrid with the image channel, parameters fitted on\n"
        "the fit concepts only.\n",
    )
    .replace(
        "Adopt rule (fixed before any vector, never changed afterwards):\n",
        "Required confirm slices (n >= language_min_queries or the slice counts as missing): every language,\n"
        "vi_plain, all 28 pairs, the 13 registered triples, the pooled other-languages slice and the pooled\n"
        "mixed-without-en/vi slice. A missing required slice fails the adopt rule; a required slice whose\n"
        "candidate Recall@5 upper Clopper-Pearson bound is below the baseline point rate is a blocking\n"
        "regression; a slice more than the margin worse by point rate needs a written cause.\n"
        "N059 (reported, never an adopt input): raw-cosine top-1 gate chosen on the fit clusters, one-sided\n"
        "false-accept bound on the confirm clusters, bound to the arm and width it was measured with.\n"
        "Adopt rule (fixed before any vector, never changed afterwards):\n",
    )
)

for _phrase in (
    "spec v2",
    "plus vl_embed_extension.py",
    "Scorer: the production",
    "Required confirm slices",
    "N059 (reported",
):
    # str.replace is silent when the v1 wording moved: refuse to import a spec that missed it.
    if _phrase not in SPEC_TEXT_V2:
        raise ImportError(f"SPEC_TEXT_V2 lacks {_phrase!r}: the v1 spec text changed")

# Per-concept subject phrases in each language, for the 18 concepts of the confirm side of the
# committed seeded split (seed and fit-concepts are frozen with the run).
SUBJECTS: Mapping[str, Mapping[str, str]] = {
    "concept-1321bfc6ce2d84f6": {
        "en": "the Golden Bridge held by giant stone hands",
        "fr": "le Pont d'Or de Da Nang",
        "id": "Jembatan Emas di Da Nang",
        "ja": "ダナンのゴールデンブリッジ",
        "ko": "다낭의 골든 브릿지",
        "th": "สะพานทองคำที่ดานัง",
        "vi": "cây cầu Vàng ở Đà Nẵng",
        "zh": "岘港的黄金桥",
    },
    "concept-1817b1a35077e219": {
        "en": "a woman's five-panel ao dai",
        "fr": "une robe ao dai à cinq pans pour femme",
        "id": "ao dai lima panel untuk perempuan",
        "ja": "ベトナムの女性用五身衣アオザイ",
        "ko": "베트남 여성용 오턴 아오자이",
        "th": "ชุดอ่าวหง็อตทันสำหรับผู้หญิง",
        "vi": "áo ngũ thân dành cho phụ nữ",
        "zh": "越南女式五片长袍",
    },
    "concept-6975ebcb66ea937c": {
        "en": "a Hau Dong spirit-medium ritual",
        "fr": "un rituel de possession Hầu đồng",
        "id": "ritual kerasukan Hầu đồng",
        "ja": "ベトナムの憑依儀礼ハウドン",
        "ko": "베트남의 접신 의례 허우동",
        "th": "พิธีทรงเจ้าเฮิ่วดง",
        "vi": "nghi lễ hầu đồng",
        "zh": "越南上同降神仪式",
    },
    "concept-80e90d48b1b38718": {
        "en": "Ha Long Bay with its limestone islands",
        "fr": "la baie d'Along et ses îlots calcaires",
        "id": "Teluk Ha Long dengan pulau karstnya",
        "ja": "石灰岩の島が並ぶハロン湾",
        "ko": "석회암 섬이 늘어선 하롱베이",
        "th": "อ่าวฮาลองและเกาะหินปูน",
        "vi": "vịnh Hạ Long với các đảo đá vôi",
        "zh": "石灰岩岛屿林立的下龙湾",
    },
    "concept-acb2b9a5febb0f07": {
        "en": "the summer service uniform of a male Vietnamese soldier",
        "fr": "la tenue d'été d'un soldat vietnamien",
        "id": "seragam musim panas tentara pria Vietnam",
        "ja": "ベトナム陸軍男性の夏用軍服",
        "ko": "베트남 육군 남성 하계 군복",
        "th": "เครื่องแบบฤดูร้อนของทหารบกชายเวียดนาม",
        "vi": "quân phục xuân hè của bộ đội nam",
        "zh": "越南陆军男兵夏季军服",
    },
    "concept-ad76ba1042979c74": {
        "en": "a man's five-panel ao dai",
        "fr": "une tunique ao dai à cinq pans pour homme",
        "id": "ao dai lima panel untuk laki-laki",
        "ja": "男性用の五身衣アオザイ",
        "ko": "베트남 남성용 오턴 아오자이",
        "th": "ชุดอ่าวหง็อตทันสำหรับผู้ชาย",
        "vi": "áo ngũ thân của đàn ông",
        "zh": "越南男式五片长袍",
    },
    "concept-b619cafd52cca50f": {
        "en": "a female soldier's camouflage field uniform",
        "fr": "la tenue de camouflage d'une femme soldat",
        "id": "seragam loreng lapangan prajurit wanita",
        "ja": "女性兵士の迷彩野戦服",
        "ko": "여군의 위장 야전복",
        "th": "ชุดพรางสนามของทหารหญิง",
        "vi": "bộ đồ rằn ri dã chiến của nữ quân nhân",
        "zh": "女兵的迷彩作战服",
    },
    "concept-e2e-041": {
        "en": "a Basenji dog",
        "fr": "un chien Basenji",
        "id": "anjing Basenji",
        "ja": "バセンジー犬",
        "ko": "바센지 개",
        "th": "สุนัขพันธุ์บาเซนจี",
        "vi": "con chó Basenji",
        "zh": "一只巴辛吉犬",
    },
    "concept-e2e-042": {
        "en": "a hoopoe with its crest fanned",
        "fr": "une huppe fasciée",
        "id": "burung hudhud Eurasia",
        "ja": "冠羽を広げたヤツガシラ",
        "ko": "관모를 편 후투티",
        "th": "นกหัวหงอนฮูป็อ",
        "vi": "chim đầu rìu",
        "zh": "戴胜鸟",
    },
    "concept-e2e-043": {
        "en": "a crown imperial flower",
        "fr": "une couronne impériale en fleurs",
        "id": "bunga mahkota kekaisaran",
        "ja": "ヨウラクユリの花",
        "ko": "왕관패모 꽃",
        "th": "ดอกคราวน์อิมพีเรียล",
        "vi": "hoa vương miện hoàng đế",
        "zh": "皇冠贝母花",
    },
    "concept-e2e-045": {
        "en": "an antique penny-farthing bicycle",
        "fr": "un grand-bi ancien",
        "id": "sepeda penny-farthing antik",
        "ja": "アンティークのペニー・ファージング自転車",
        "ko": "앤티크 페니 파딩 자전거",
        "th": "จักรยานล้อสูงแบบเพนนีฟาร์ธิง",
        "vi": "chiếc xe đạp bánh cao cổ",
        "zh": "古董高轮自行车",
    },
    "concept-e2e-046": {
        "en": "a woman in a Korean hanbok",
        "fr": "une femme en hanbok coréen",
        "id": "perempuan berhanbok Korea",
        "ja": "韓服チマ・チョゴリを着た女性",
        "ko": "한복을 입은 여인",
        "th": "ผู้หญิงในชุดฮันบกของเกาหลี",
        "vi": "phụ nữ mặc hanbok Hàn Quốc",
        "zh": "穿韩服的女子",
    },
    "concept-e2e-048": {
        "en": "an auto rickshaw three-wheeler",
        "fr": "un tuk-tuk à trois roues",
        "id": "bajaj roda tiga",
        "ja": "三輪のオートリクシャー",
        "ko": "삼륜 오토릭샤",
        "th": "รถตุ๊กตุ๊กสามล้อ",
        "vi": "xe tuk-tuk ba bánh",
        "zh": "三轮机动车嘟嘟车",
    },
    "concept-e2e-049": {
        "en": "a hurdy-gurdy with its crank and keybox",
        "fr": "une vielle à roue",
        "id": "alat musik hurdy-gurdy",
        "ja": "ハーディ・ガーディ",
        "ko": "허디거디 악기",
        "th": "เครื่องดนตรีเฮอร์ดี้เกอร์ดี้",
        "vi": "đàn vielle quay tay",
        "zh": "手摇弦琴",
    },
    "concept-e2e-057": {
        "en": "a shoebill stork feeding",
        "fr": "un bec-en-sabot du Nil",
        "id": "burung shoebill",
        "ja": "ハシビロコウ",
        "ko": "넓적부리황새",
        "th": "นกปากรองเท้า",
        "vi": "chim đầu giày",
        "zh": "鲸头鹳",
    },
    "concept-e2e-058": {
        "en": "an antique brass armillary sphere",
        "fr": "une sphère armillaire en laiton",
        "id": "bola armiler kuningan kuno",
        "ja": "真鍮のアーミラリー天球儀",
        "ko": "놋쇠 혼천의",
        "th": "ทรงกลมอาร์มิลลารีทองเหลือง",
        "vi": "quả cầu thiên văn bằng đồng",
        "zh": "黄铜浑天仪",
    },
    "concept-eaa4fe7fe981e9a2": {
        "en": "Hue tapioca dumplings",
        "fr": "des raviolis de tapioca de Huê",
        "id": "pangsit tapioka khas Hue",
        "ja": "フエのタピオカ団子",
        "ko": "후에식 타피오카 만두",
        "th": "เกี๊ยวแป้งมันสำปะหลังแบบเว้",
        "vi": "bánh bột lọc Huế",
        "zh": "顺化木薯粉饺",
    },
    "concept-ebdaf933342d2ce5": {
        "en": "a male soldier's camouflage field uniform",
        "fr": "la tenue de camouflage d'un soldat",
        "id": "seragam loreng lapangan prajurit pria",
        "ja": "男性兵士の迷彩野戦服",
        "ko": "남군의 위장 야전복",
        "th": "ชุดพรางสนามของทหารชาย",
        "vi": "bộ đồ rằn ri dã chiến của bộ đội nam",
        "zh": "男兵的迷彩作战服",
    },
}

# Request prefixes and style suffixes, five per language.
CARRIERS: Mapping[str, tuple[str, ...]] = {
    "en": (
        "Draw",
        "I need a picture of",
        "Show me",
        "Generate an image of",
        "Make a detailed illustration of",
    ),
    "fr": (
        "Dessine",
        "Je voudrais une image de",
        "Montre-moi",
        "Génère une image de",
        "Crée une illustration détaillée de",
    ),
    "id": (
        "Gambarkan",
        "Saya butuh gambar",
        "Tunjukkan padaku",
        "Buatkan gambar",
        "Buat ilustrasi detail tentang",
    ),
    "ja": (
        "描いてください：",
        "次の画像が欲しいです：",
        "見せてください：",
        "画像を生成して：",
        "詳細なイラストを作って：",
    ),
    "ko": (
        "그려 줘:",
        "이런 이미지가 필요해:",
        "보여 줘:",
        "이미지를 생성해 줘:",
        "자세한 일러스트를 만들어 줘:",
    ),
    "th": ("วาดภาพ", "ฉันต้องการภาพของ", "แสดงภาพ", "สร้างภาพของ", "ทำภาพประกอบละเอียดของ"),
    "vi": (
        "Vẽ",
        "Tôi cần một bức ảnh về",
        "Cho tôi xem",
        "Tạo ảnh về",
        "Làm một hình minh họa chi tiết về",
    ),
    "zh": ("请画", "我需要一张图片：", "给我看看", "生成一张图片：", "做一幅详细的插图："),
}
TAGS: Mapping[str, tuple[str, ...]] = {
    "en": (
        "soft morning light",
        "documentary photo style",
        "wide angle, high detail",
        "vintage film look",
        "clean studio background",
    ),
    "fr": (
        "lumière douce du matin",
        "style photo documentaire",
        "grand angle très détaillé",
        "ambiance film ancien",
        "fond de studio épuré",
    ),
    "id": (
        "dengan cahaya pagi yang lembut",
        "gaya foto dokumenter",
        "sudut lebar dan sangat detail",
        "nuansa film jadul",
        "latar studio bersih",
    ),
    "ja": (
        "やわらかな朝の光で",
        "ドキュメンタリー写真風に",
        "広角で細部まで鮮明に",
        "古いフィルムの雰囲気で",
        "すっきりしたスタジオ背景で",
    ),
    "ko": (
        "부드러운 아침 햇살로",
        "다큐멘터리 사진 스타일로",
        "광각으로 아주 선명하게",
        "옛날 필름 느낌으로",
        "깔끔한 스튜디오 배경으로",
    ),
    "th": (
        "แสงเช้านุ่มนวล",
        "สไตล์ภาพสารคดี",
        "มุมกว้างรายละเอียดคมชัด",
        "บรรยากาศฟิล์มเก่า",
        "ฉากหลังสตูดิโอสะอาดตา",
    ),
    "vi": (
        "với ánh sáng buổi sáng dịu nhẹ",
        "theo phong cách ảnh tư liệu",
        "góc rộng, rất chi tiết",
        "màu phim cũ",
        "nền studio sạch sẽ",
    ),
    "zh": ("晨光柔和", "纪实摄影风格", "广角，细节丰富", "老胶片质感", "干净的影棚背景"),
}

# (kind, subject number, language tag, text). One query per independent off-corpus subject. The
# tag names the language mix the text is written in; ``mix:`` tags carry the sorted codes.
_TAG_CYCLE = (
    "en", "vi", "zh", "ja", "ko", "th", "id", "fr",
    "mix:en+vi", "mix:en+ko", "mix:fr+id", "mix:ja+zh",
)  # fmt: skip
_NO_MATCH_TEXTS = (
    "a night photo of the Eiffel Tower lit up over Paris",
    "ảnh đĩa sushi cá hồi trên bàn gỗ",
    "一张刚出炉的意大利腊肠披萨",
    "夕焼けに染まる万里の長城",
    "일출 무렵의 타지마할 풍경",
    "หมีขั้วโลกยืนอยู่บนแผ่นน้ำแข็ง",
    "koala yang duduk di pohon eukaliptus",
    "un champ de tournesols sous un ciel d'été",
    "grand piano trên sân khấu, dramatic stage lighting",
    "steam locomotive 증기기관차가 산길을 달리는 모습",
    "montgolfières di atas Cappadocia saat matahari terbit",
    "富士山と桜 樱花盛开的富士山风景",
    "the Egyptian pyramids with the Sphinx in the foreground",
    "ảnh chiếc thuyền gondola trên kênh đào ở Venice",
    "纽约的自由女神像在傍晚的天空下",
    "ロンドンを走る赤い二階建てバス",
    "사막에 서 있는 거대한 선인장",
    "จรวดกระสวยอวกาศขณะกำลังทะยานขึ้นฟ้า",
    "kapal perang Viking dengan layar bergaris merah",
    "une armure de samouraï exposée dans un musée",
    "flamenco dancer múa trong chiếc váy đỏ, studio shot",
    "kangaroo 한 마리가 호주 오지에서 뛰어다니는 모습",
    "croissant au beurre dan secangkir kopi pagi hari",
    "海边悬崖上的灯塔 崖の上の灯台",
    "the Sydney Opera House at dusk with the harbour lights",
    "đấu trường Colosseum ở Rome vào buổi sáng",
    "伦敦大本钟与泰晤士河的夜景",
    "サバンナを歩く雄ライオンのたてがみ",
    "목이 긴 기린이 나뭇잎을 먹는 장면",
    "ช้างกำลังอาบน้ำในแม่น้ำ",
    "panda raksasa sedang makan bambu",
    "une colonie de manchots sur la banquise",
    "northern lights trên mặt hồ đóng băng, long exposure",
    "snow-covered cabin 눈 덮인 산장의 겨울 풍경",
    "champ de citrouilles et labu di musim gugur",
    "荷兰郁金香花田 チューリップ畑の風景",
    "an old windmill on a green hill under dark clouds",
    "tàu cao tốc shinkansen chạy qua cánh đồng",
    "街角的一个红色英式电话亭",
    "海に浮かぶ石油掘削リグの夜景",
    "말을 타고 달리는 카우보이",
    "เสาโทเท็มของชนพื้นเมืองอเมริกัน",
    "tengkorak gula khas Meksiko untuk Hari Orang Mati",
    "un orchestre de mariachis jouant sur une place",
    "Brazilian carnival costume với lông vũ rực rỡ",
    "Maori warrior 전통 얼굴 문신을 한 전사",
    "cornemuseur écossais dengan kilt kotak-kotak",
    "巴伐利亚啤酒帐篷 ビアホールの賑わい",
    "the Parthenon on the Acropolis in warm evening light",
    "thành cổ Machu Picchu trong sương sớm",
    "吴哥窟日出时的倒影",
    "岩をくり抜いて造られたペトラの神殿",
    "이스터섬의 모아이 석상들",
    "บ้านสีขาวบนเกาะซานโตรินี",
    "desa pegunungan Swiss dengan gereja kecil",
    "une régate de voiliers sur la baie",
    "snow monkeys tắm suối nước nóng ở Nhật, winter",
    "chocolate cake 딸기가 올라간 초콜릿 케이크 클로즈업",
    "machine à espresso dan secangkir kopi hitam",
    "拉面碗里的溏心蛋 半熟卵のラーメン",
    "barbecue pork ribs glazed with sauce on a grill",
    "chảo cơm paella hải sản của Tây Ban Nha",
    "盘子里摆着的墨西哥玉米卷饼",
    "ハンバーガーとフライドポテトのセット",
    "무대 위에 놓인 빨간 일렉트릭 기타",
    "ไวโอลินวางอยู่บนโน้ตเพลง",
    "satu set drum di panggung konser",
    "un skateur en plein saut au-dessus d'un escalier",
    "surfer lướt trên con sóng lớn, action shot",
    "astronaut on the moon 달 표면에 서 있는 우주비행사",
    "robot aspirateur dan lantai kayu di ruang tamu",
    "山坡上的风力发电机 丘の上の風力発電機",
)
_NEAR_MISS_TEXTS = (
    "샌프란시스코의 금문교가 안개 속에 서 있는 모습",
    "เฝอไก่ชามร้อนๆ พร้อมสมุนไพรและมะนาว",
    "perempuan memakai kimono Jepang di taman sakura",
    "la baie de Nha Trang avec ses îles et ses bateaux de pêche",
    "xích lô cyclo chở khách in the old quarter of Hanoi",
    "Chinese guzheng 고쟁 연주자가 무대에서 연주하는 모습",
    "uniforme de parade de l'armée thaïlandaise dan topi komando",
    "湿地に立つシロコウノトリ 白鹳在水边觅食",
    "a short modern ao dai with a high slit worn at a fashion show",
    "ảnh đĩa bánh xèo vàng giòn với rau sống",
    "桂林漓江边的喀斯特山峰和竹筏",
    "ボーダーコリー犬が草原を走る様子",
    "물총새가 나뭇가지에 앉아 있는 사진",
    "ทุ่งดอกทิวลิปสีแดงในฤดูใบไม้ผลิ",
    "sepeda BMX untuk atraksi di taman skate",
    "un cadran solaire en pierre dans un jardin",
    "Korean hanok traditional house với mái ngói cong",
    "Barong dance of Bali 발리의 바롱 춤 의식",
    "marin en uniforme blanc de la marine dan kapal perang",
    "越南牛肉粉 ブンボーフエの丼 顺化辣牛肉米线",
    "the Bitexco Financial Tower in Ho Chi Minh City at night",
    "trạm cáp treo Bà Nà Hills nhìn từ trên cao",
    "柬埔寨阿普萨拉舞者的传统舞蹈",
    "アコーディオン奏者が街角で演奏している様子",
)

_SCRIPTS = {
    "zh": re.compile(r"[一-鿿]"),
    "ja": re.compile(r"[぀-ヿ]"),
    "ko": re.compile(r"[가-힯]"),
    "th": re.compile(r"[฀-๿]"),
}


def mix_tag(codes: Sequence[str]) -> str:
    return "mix:" + "+".join(sorted(codes))


def _row(
    number: int,
    *,
    block: str,
    kind: str,
    text: str,
    tag: str,
    concept_id: str | None,
    cluster: str | None,
) -> dict[str, object]:
    family = tag[4:] if tag.startswith("mix:") else None
    return {
        "query_id": f"vlq-{number:04d}",
        "concept_id": concept_id,
        "position": None,
        "text": text,
        "language": "mixed" if family is not None else tag,
        "mix_family": family,
        "block": block,
        "kind": kind,
        "cluster": cluster,
    }


def _compose(roles: Sequence[str], concept: str, cell: int, j: int) -> str:
    """Carrier in ``roles[0]``, subject in ``roles[1]``, style tag in ``roles[2]``."""

    carrier, subject, tag = roles
    return (
        f"{CARRIERS[carrier][(j + cell) % 5]} {SUBJECTS[concept][subject]} "
        f"{TAGS[tag][(3 * j + cell) % 5]}"
    )


def _cells() -> list[tuple[str, tuple[str, ...]]]:
    """Every extension cell as (tag, languages): monolingual, then pairs, then triples."""

    cells: list[tuple[str, tuple[str, ...]]] = [(code, (code,)) for code in EXTENSION_MONOLINGUAL]
    cells += [(mix_tag(pair), pair) for pair in PAIRS]
    cells += [(mix_tag(triple), triple) for triple in TRIPLES]
    return cells


def _role_choices(languages: Sequence[str], j: int) -> tuple[str, str, str]:
    if len(languages) == 1:
        return (languages[0],) * 3
    if len(languages) == 2:
        first, second = languages
        return (
            (first, second, first),
            (second, first, second),
            (first, second, second),
            (second, first, first),
        )[j % 4]
    permutations = list(itertools.permutations(languages))
    return permutations[j % len(permutations)]


def build_extension_rows(confirm: Sequence[str], first_number: int) -> list[dict[str, object]]:
    """The extension block: ``CELL_QUERIES`` confirm-side queries per cell, in fixed order."""

    ordered = sorted(confirm)
    if set(ordered) != set(SUBJECTS):
        raise QuerySetError("the extension is authored for the committed confirm concepts only")
    rows: list[dict[str, object]] = []
    for cell, (tag, languages) in enumerate(_cells()):
        for j in range(CELL_QUERIES):
            concept = ordered[(cell * 7 + j) % len(ordered)]
            text = _compose(_role_choices(languages, j), concept, cell, j)
            rows.append(
                _row(
                    first_number + len(rows),
                    block="extension",
                    kind="positive",
                    text=text,
                    tag=tag,
                    concept_id=concept,
                    cluster=None,
                )
            )
    return rows


def build_negative_rows(first_number: int) -> list[dict[str, object]]:
    """The N059 block: one query per independent subject, each its own cluster."""

    rows: list[dict[str, object]] = []
    for kind, texts, offset, prefix in (
        ("no_match", _NO_MATCH_TEXTS, 0, "nm"),
        ("near_miss", _NEAR_MISS_TEXTS, 4, "nr"),
    ):
        for index, text in enumerate(texts):
            rows.append(
                _row(
                    first_number + len(rows),
                    block="n059",
                    kind=kind,
                    text=text,
                    tag=_TAG_CYCLE[(index + offset) % len(_TAG_CYCLE)],
                    concept_id=None,
                    cluster=f"{prefix}-{index + 1:02d}",
                )
            )
    return rows


def row_languages(row: Mapping[str, object]) -> frozenset[str]:
    """The language codes a row mixes (``vi_plain`` counts as ``vi``)."""

    if row["language"] == "mixed":
        return frozenset(str(row["mix_family"]).split("+"))
    language = str(row["language"])
    return frozenset({"vi" if language == "vi_plain" else language})


def slice_names(row: Mapping[str, object]) -> list[str]:
    """Every report slice a positive row belongs to."""

    languages = row_languages(row)
    names = ["overall", f"lang:{row['language']}"]
    if row["language"] in {"vi", "vi_plain"}:
        names.append("vietnamese")
    if row["language"] == "mixed":
        family = str(row["mix_family"])
        names += ["mixed", f"mix_family:{family}"]
        names.append("mixed_with_vi" if "vi" in languages else "mixed_without_vi")
        if not languages & _NO_PLACE:
            names.append("mixed_without_en_vi")
    if languages & _OTHER:
        names.append("other_languages")
    return names


def required_slices() -> list[str]:
    """The confirm-side slices the adopt rule gates; each needs ``language_min_queries``."""

    names = [f"lang:{code}" for code in (*LANGUAGES, "vi_plain")]
    names += [f"mix_family:{'+'.join(pair)}" for pair in PAIRS]
    names += [f"mix_family:{'+'.join(triple)}" for triple in TRIPLES]
    names += ["other_languages", "mixed_without_en_vi", "mixed", "vietnamese", "overall"]
    return names


def validate_extension(
    rows: Sequence[Mapping[str, object]],
    *,
    confirm: Sequence[str],
    minimum: int,
) -> None:
    """Refuse a table that breaks the pre-registered coverage (run at freeze and in tests)."""

    covered_pairs = {pair for triple in TRIPLES for pair in itertools.combinations(triple, 2)}
    if covered_pairs != set(PAIRS):
        raise QuerySetError("the registered triples do not place every language pair in a triple")
    if minimum > CELL_QUERIES:
        raise QuerySetError("an extension cell holds fewer queries than language_min_queries")
    confirm_set = set(confirm)
    extension = [row for row in rows if row["block"] == "extension"]
    if any(row["concept_id"] not in confirm_set for row in extension):
        raise QuerySetError("an extension query names a concept outside the confirm side")
    cells = Counter(
        str(row["mix_family"]) if row["language"] == "mixed" else str(row["language"])
        for row in extension
    )
    for _tag, languages in _cells():
        name = "+".join(languages) if len(languages) > 1 else languages[0]
        if cells[name] != CELL_QUERIES:
            raise QuerySetError(f"cell {name} holds {cells[name]} queries, expected {CELL_QUERIES}")
    for row in extension:
        if row_languages(row) != frozenset(
            str(row["mix_family"]).split("+") if row["language"] == "mixed" else [row["language"]]
        ):
            raise QuerySetError(f"{row['query_id']} language tag disagrees with its mix")
    negatives = [row for row in rows if row["block"] == "n059"]
    counts = Counter(str(row["kind"]) for row in negatives)
    if counts["no_match"] != NO_MATCH or counts["near_miss"] != NEAR_MISS:
        raise QuerySetError(f"negative set has {dict(counts)}, expected {NO_MATCH}/{NEAR_MISS}")
    if len({row["cluster"] for row in negatives}) != len(negatives):
        raise QuerySetError("negative queries must be independent (one cluster each)")
    if any(row["concept_id"] is not None for row in negatives):
        raise QuerySetError("a negative query must not carry a gold concept")
    for row in [*extension, *negatives]:
        tag = str((row["mix_family"] and f"mix:{row['mix_family']}") or row["language"])
        text = str(row["text"])
        languages = row_languages(row)
        for code, script in _SCRIPTS.items():
            if (
                code not in languages
                and script.search(text)
                and not (code == "zh" and "ja" in languages)
            ):
                raise QuerySetError(f"{row['query_id']} uses a script outside its tag {tag}")
            if code in languages and not script.search(text) and code != "ja":
                raise QuerySetError(f"{row['query_id']} lacks the script of its tag {tag}")
    texts = [fold(str(row["text"])) for row in rows]
    if len(set(texts)) != len(texts):
        raise QuerySetError("the combined query set holds duplicate texts")
    required = set(required_slices())
    produced = {name for row in rows if row["kind"] == "positive" for name in slice_names(row)}
    if not required <= produced:
        raise QuerySetError(f"required slices without any query: {sorted(required - produced)}")


__all__ = [
    "CARRIERS",
    "CELL_QUERIES",
    "LANGUAGES",
    "NEAR_MISS",
    "NO_MATCH",
    "PAIRS",
    "SPEC_TEXT_V2",
    "SUBJECTS",
    "TAGS",
    "TRIPLES",
    "build_extension_rows",
    "build_negative_rows",
    "required_slices",
    "row_languages",
    "slice_names",
    "validate_extension",
]

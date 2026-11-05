"""Pre-registered multilingual query set for the Qwen3-VL-Embedding evaluation (decision 558).

Agent-authored; Vietnamese is not native-reviewed and the other languages are not reviewed by a
native speaker either. Each query is a natural prompt or keyword phrase a user could write for an
image tool. None repeats a concept id, asset id or file name, and none is a stored label or alias
on its own (``validate_rows`` checks the last point against the corpus). The table is hashed with
the spec before any vector exists; editing it afterwards invalidates the freeze manifest.

Per concept: 2 Vietnamese, 1 unaccented Vietnamese, 2 English, 2 other languages (rotating over
zh, ja, ko, th, id, fr) and 7 code-mixed queries. A mixed query carries a ``mix_family``, the
sorted language codes it mixes (pairs and a few triples, any combination, not only vi+en).
"""

# ruff: noqa: RUF001
# The Chinese, Japanese and Thai query strings keep their native punctuation verbatim.
from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping, Sequence

# Protocol-bound: the language tags a query row may carry.
MONO_LANGUAGES = ("vi", "vi_plain", "en", "zh", "ja", "ko", "th", "id", "fr")
PER_CONCEPT = 14
_CODES = frozenset({"vi", "en", "zh", "ja", "ko", "th", "id", "fr"})
# 2 vi, 1 vi_plain, 2 en, 2 other monolingual, 7 mixed.
PER_CONCEPT_SHAPE = {"vi": 2, "vi_plain": 1, "en": 2, "other": 2, "mixed": 7}

SPEC_TEXT = """\
# T-VL-EMBED pre-registered evaluation spec (decision 558)

Corpus: the 70 approved-active image assets of 27 concepts in the production knowledge store
(read-only copy of the listing: ids, labels, aliases, descriptions, asset ids and sha256).
Gold: an asset of the queried concept (asset level) and the concept itself (concept level).
Queries: vl_embed_queries.py, 14 per concept (378), agent-authored, Vietnamese and every other
language NOT native-reviewed; mixed-language queries carry a mix_family tag (any pair or triple).
Arms: A0 Qwen3-Embedding-0.6B text hybrid (production scorer); A1 Qwen3-VL-Embedding-2B text hybrid
(2048 and 1024 dimensions); A2 VL text-to-image only; A3 fusion of A1 text order and A2 image order
(weighted reciprocal-rank fusion), parameters fitted on the fit concepts only.
Split: seeded split by concept (fit 1/3, confirm 2/3); A0-A2 have no fitted parameter and are
reported on all queries and on confirm; A3 is reported on confirm.
Metrics: Recall@1, Recall@5, MRR (asset level; concept level secondary), overall, per language,
per mixed family, Vietnamese accented and unaccented separately, Clopper-Pearson 95% bounds, wrong
top-1 rate, per-slice counts next to every rate, embedding latency p50/p95, peak VRAM.
Adopt rule (fixed before any vector, never changed afterwards):
 (a) VL-2B becomes the default text family only if A1 >= A0 on Recall@1 and Recall@5 overall and on
     Vietnamese (accented and unaccented) on confirm, with no language more than 2 points worse in
     Recall@5 without a written cause;
 (b) the image channel becomes default-on only if A3 >= max(A0, A1) on the same measures and its
     wrong top-1 rate is not higher.
The run reports a verdict and flips no committed profile.
"""

# (language tag, text). Mixed rows use the tag "mix:<code>+<code>[+<code>]" with sorted codes.
QUERIES: Mapping[str, Sequence[tuple[str, str]]] = {
    # Cầu Vàng (Golden Bridge, Bà Nà Hills)
    "concept-1321bfc6ce2d84f6": (
        ("vi", "Tạo ảnh cây cầu Vàng ở Bà Nà lúc hoàng hôn, có nhiều du khách đi bộ"),
        ("vi", "ảnh chụp cầu bàn tay nổi tiếng ở Đà Nẵng nhìn từ xa trong sương mù"),
        ("vi_plain", "ve cau vang da nang buoi sang som, khach du lich dang chup anh"),
        ("en", "a photo of the famous golden pedestrian bridge in Da Nang, Vietnam"),
        ("en", "tourists walking on the hand bridge at Ba Na Hills above the clouds"),
        ("zh", "越南岘港巴拿山上的黄金桥，游客在桥上拍照"),
        ("fr", "le pont d'or de Da Nang tenu par deux grandes mains de pierre"),
        ("mix:en+vi", "Golden Bridge ở Bà Nà Hills nhìn từ trên cao, sunset mood"),
        ("mix:en+zh", "我想要 Golden Bridge Da Nang 的清晨照片，有薄雾"),
        ("mix:ja+vi", "ダナンのCầu Vàngを夕焼けの中で描いてください"),
        ("mix:ko+vi", "바나힐 Cầu Vàng 위에서 사진 찍는 사람들 그려줘"),
        ("mix:th+vi", "ภาพ Cầu Vàng ที่ดานังตอนเช้า มีหมอกลง"),
        ("mix:fr+vi", "dessine le Cầu Vàng à Bà Nà avec des touristes sur le pont"),
        ("mix:en+vi+zh", "Golden Bridge 黄金桥 ở Đà Nẵng, góc chụp từ phía dưới"),
    ),
    # Phở bò
    "concept-1602263ff9ab036d": (
        ("vi", "Vẽ tô phở bò Hà Nội nóng hổi với hành lá và thịt tái"),
        ("vi", "ảnh một quán phở bò vỉa hè buổi sáng, khói bốc lên từ nồi nước dùng"),
        ("vi_plain", "mot to pho bo tai chin nong hoi tren ban go"),
        ("en", "a steaming bowl of Vietnamese beef pho with herbs and lime on the side"),
        ("en", "close-up photo of beef noodle soup served in a street stall in Hanoi"),
        ("ja", "ベトナムの牛肉フォーを湯気の立つどんぶりで、ハーブを添えて"),
        ("id", "semangkuk pho sapi Vietnam dengan irisan daging tipis dan daun bawang"),
        ("mix:en+vi", "bowl of phở bò với nhiều thịt tái, soft morning light"),
        ("mix:en+ko", "소고기 쌀국수 phở bò, steam rising from the bowl"),
        ("mix:th+vi", "เฝอเนื้อ phở bò ร้อนๆ ที่ร้านริมทางในฮานอย"),
        ("mix:vi+zh", "画一碗越南 phở bò，上面放了很多青葱和牛肉片"),
        ("mix:fr+vi", "une assiette de phở bò Hà Nội avec du basilic et du citron"),
        ("mix:id+vi", "foto semangkuk phở bò tái nóng hổi di warung pinggir jalan"),
        ("mix:en+ja+vi", "beef pho フォーボー phở bò, overhead shot on a wooden table"),
    ),
    # Áo ngũ thân nữ
    "concept-1817b1a35077e219": (
        ("vi", "Phụ nữ mặc áo ngũ thân truyền thống đứng trước đình làng"),
        ("vi", "ảnh áo dài ngũ thân nữ màu nâu non với yếm lụa bên trong"),
        ("vi_plain", "ve phu nu mac ao ngu than nu, toc vuot cao, tay cam non"),
        ("en", "a woman wearing a traditional Vietnamese five-panel gown in a courtyard"),
        ("en", "women's ngu than ao dai from old Vietnam, museum style photo"),
        ("zh", "身穿越南传统五片长袍的女子站在古老庭院里"),
        ("ko", "베트남 전통 여성 오턴 아오자이를 입은 여인의 모습"),
        ("mix:en+vi", "Vietnamese woman in áo ngũ thân nữ, historical portrait"),
        ("mix:en+ja", "ベトナムの女性が ao ngu than を着ている、vintage photo風"),
        ("mix:fr+vi", "portrait d'une femme en áo ngũ thân nữ devant une maison ancienne"),
        ("mix:th+en", "ผู้หญิงสวมชุดอ่าวหง็อตทัน five-panel gown แบบเวียดนามโบราณ"),
        ("mix:vi+zh", "Vẽ một cô gái mặc 五身袄 áo ngũ thân nữ đang cầm nón quai thao"),
        ("mix:id+vi", "wanita memakai áo ngũ thân nữ tradisional dengan latar desa kuno"),
        ("mix:en+ko+vi", "five-panel ao dai 오턴 áo ngũ thân nữ, studio lighting"),
    ),
    # Áo tứ thân
    "concept-18a78f36a87bb5ba": (
        ("vi", "Cô gái miền Bắc mặc áo tứ thân hát quan họ bên bờ ao"),
        ("vi", "ảnh áo tứ thân với hai tà trước buộc lại, nón quai thao"),
        ("vi_plain", "ve co gai mac ao tu than tren con de buoi chieu"),
        ("en", "a northern Vietnamese woman in a four-panel tu than dress at a folk festival"),
        ("en", "old-fashioned four-flap ao dai worn by peasant women in the Red River delta"),
        ("ja", "ベトナム北部の女性が着る四身衣、民謡の祭りで"),
        ("th", "ผู้หญิงภาคเหนือของเวียดนามสวมชุดอ่าวตื๊อทันร้องเพลงพื้นบ้าน"),
        ("mix:en+vi", "áo tứ thân with a brown skirt, quan họ singers photo"),
        ("mix:en+zh", "四身袄 four-panel dress, 越南北部的传统服饰"),
        ("mix:ko+vi", "áo tứ thân을 입은 베트남 북부 여성 그림"),
        ("mix:fr+en", "une paysanne en robe à quatre pans, four-panel ao dai, style vintage"),
        ("mix:id+vi", "gadis memakai áo tứ thân saat festival quan họ di Bắc Ninh"),
        ("mix:ja+vi", "áo tứ thân を着た女の子が笠をかぶっている写真"),
        ("mix:en+th+vi", "áo tứ thân อ่าวตื๊อทัน four-panel dress, soft film look"),
    ),
    # Trang phục lục quân xuân hè nữ
    "concept-265a78d7b44c06c9": (
        ("vi", "Nữ quân nhân Việt Nam mặc quân phục xuân hè đứng nghiêm trong lễ duyệt binh"),
        ("vi", "ảnh bộ đội nữ trong bộ đồ lục quân mùa hè, áo cộc tay màu xanh ô liu"),
        ("vi_plain", "ve nu chien si luc quan mac quan phuc xuan he, mu coi"),
        ("en", "a Vietnamese female army soldier in the summer service uniform, full-body"),
        ("en", "women soldiers of the Vietnam People's Army in short-sleeved green uniforms"),
        ("zh", "越南陆军女军人的夏季军服，短袖，正面全身照"),
        ("fr", "une femme soldat de l'armée vietnamienne en uniforme d'été"),
        ("mix:en+vi", "nữ quân nhân in lục quân summer uniform, standing at attention"),
        ("mix:en+ko", "베트남 여군 하계 군복 summer army uniform, 전신 사진"),
        ("mix:ja+vi", "ベトナム陸軍の女性兵士、quân phục xuân hè nữ を着て敬礼"),
        ("mix:th+en", "ทหารหญิงเวียดนามในชุด summer uniform ของกองทัพบก"),
        ("mix:id+vi", "tentara wanita Vietnam berseragam xuân hè nữ saat upacara"),
        ("mix:fr+vi", "portrait d'une nữ quân nhân en tenue d'été de l'armée de terre"),
        ("mix:vi+zh+en", "Vẽ bộ đội nữ 夏季军服 summer uniform, ánh sáng tự nhiên"),
    ),
    # Phù hiệu lục quân
    "concept-3c5ceeafa0e62e8e": (
        ("vi", "Cận cảnh phù hiệu hình khiên thêu trên bắp tay áo bộ đội"),
        ("vi", "ảnh miếng vải phù hiệu của bộ đội lục quân Việt Nam gắn ở tay áo"),
        ("vi_plain", "can canh phu hieu luc quan may tren tay ao quan phuc"),
        ("en", "close-up of the shield-shaped embroidered sleeve patch of the Vietnamese army"),
        ("en", "a Vietnam People's Army shoulder insignia sewn on a green uniform sleeve"),
        ("ko", "베트남 인민군 팔에 다는 방패 모양 자수 패치 확대 사진"),
        ("id", "emblem berbentuk perisai di lengan seragam Tentara Rakyat Vietnam"),
        ("mix:en+vi", "phù hiệu lục quân patch on the left upper arm, macro shot"),
        ("mix:en+zh", "越南人民军 sleeve patch 袖章特写，shield shape"),
        ("mix:ja+vi", "phù hiệu 盾形の腕章、ベトナム軍の制服の袖に縫い付けられている"),
        ("mix:th+vi", "ตรา phù hiệu บนแขนเสื้อของทหารบกเวียดนาม ถ่ายระยะใกล้"),
        ("mix:fr+en", "écusson de manche de l'armée vietnamienne, embroidered shield badge"),
        ("mix:ko+vi", "phù hiệu 방패 문양 패치가 있는 군복 소매"),
        ("mix:vi+zh+ja", "phù hiệu lục quân 袖章 ワッペン trên tay áo"),
    ),
    # Hầu đồng
    "concept-6975ebcb66ea937c": (
        ("vi", "Vẽ cảnh lễ hầu đồng trong đền với trang phục sặc sỡ và khói hương"),
        ("vi", "ảnh thanh đồng múa khăn phủ diện trong nghi lễ lên đồng"),
        ("vi_plain", "ve nghi le hau dong, thanh dong mac ao dai do mua quat"),
        ("en", "a Vietnamese spirit medium performing a Hau Dong ritual in a temple"),
        ("en", "mother goddess worship ceremony with colorful costumes and offerings"),
        ("zh", "越南母道信仰的上同（降神）仪式，穿着华丽服饰的灵媒在寺庙里起舞"),
        ("th", "พิธีทรงเจ้าของเวียดนาม ผู้ทรงแต่งกายสีสันสดใสในศาลเจ้า"),
        ("mix:en+vi", "hầu đồng ceremony, thanh đồng dancing with a red scarf"),
        ("mix:en+ja", "ベトナムの憑依儀礼 hầu đồng, ritual dance in a temple"),
        ("mix:ko+vi", "hầu đồng 의식에서 화려한 옷을 입은 무당 그림"),
        ("mix:fr+vi", "cérémonie de lên đồng avec une médium en costume rouge"),
        ("mix:id+vi", "ritual kerasukan hầu đồng di kuil dengan musik chầu văn"),
        ("mix:vi+zh", "Vẽ nghi lễ hầu đồng 上同仪式, thanh đồng đang múa kiếm"),
        ("mix:en+th+vi", "hầu đồng พิธีทรงเจ้า spirit possession ritual, dramatic lighting"),
    ),
    # Vịnh Hạ Long
    "concept-80e90d48b1b38718": (
        ("vi", "Cảnh vịnh Hạ Long với hàng nghìn đảo đá vôi và thuyền buồm nhỏ"),
        ("vi", "ảnh toàn cảnh Hạ Long Quảng Ninh lúc bình minh, mặt nước xanh ngọc"),
        ("vi_plain", "anh vinh ha long luc hoang hon, thuyen du lich tren mat nuoc"),
        ("en", "aerial view of Ha Long Bay with limestone karsts rising from emerald water"),
        ("en", "a junk boat cruising between the islands of Halong Bay at sunrise"),
        ("zh", "越南下龙湾日出时分的全景，石灰岩岛屿和游船"),
        ("ja", "ベトナムのハロン湾、石灰岩の島々とエメラルド色の海"),
        ("mix:en+vi", "Ha Long Bay ở Quảng Ninh, drone shot lúc bình minh"),
        ("mix:en+ko", "하롱베이 vịnh Hạ Long 일출, kayaking between the karsts"),
        ("mix:th+en", "อ่าวฮาลอง Ha Long Bay เรือสำราญกลางหมู่เกาะหินปูน"),
        ("mix:fr+vi", "la baie de Hạ Long avec ses îlots calcaires au coucher du soleil"),
        ("mix:id+en", "Teluk Ha Long dengan perahu wisata, golden hour photo"),
        ("mix:ja+vi", "Vịnh Hạ Long の夕景、島々の間を進む遊覧船"),
        ("mix:vi+zh+en", "vịnh Hạ Long 下龙湾 world heritage, wide angle"),
    ),
    # Hòn Trống Mái
    "concept-92ad3d71ca6fa86d": (
        ("vi", "Vẽ hòn Trống Mái ở Hạ Long, hai tảng đá nhô lên giữa mặt nước"),
        ("vi", "ảnh hòn Gà Chọi nổi tiếng trên vịnh lúc hoàng hôn"),
        ("vi_plain", "ve hon trong mai tren vinh ha long, hai khoi da dung canh nhau"),
        ("en", "the Fighting Cock Islet rock formation in Ha Long Bay at dusk"),
        ("en", "two limestone stacks resembling a rooster and a hen rising from the sea"),
        ("ja", "ハロン湾の闘鶏島、雄鶏と雌鶏のように見える二つの岩"),
        ("th", "เกาะไก่ชนในอ่าวฮาลอง หินสองก้อนที่ดูเหมือนไก่ตัวผู้และตัวเมีย"),
        ("mix:en+vi", "hòn Trống Mái rock at sunset, calm sea, Ha Long Bay"),
        ("mix:en+zh", "斗鸡岛 Fighting Cock Islet 在 Hạ Long，剪影照片"),
        ("mix:ko+vi", "하롱베이의 hòn Trống Mái 바위 사진, 해질녘"),
        ("mix:fr+vi", "l'îlot hòn Trống Mái dans la baie, deux rochers face à face"),
        ("mix:id+en", "Pulau Trống Mái di Teluk Ha Long, rooster and hen rocks"),
        ("mix:vi+zh", "Vẽ hòn Gà Chọi 鸡公母岩 giữa vịnh, bầu trời cam"),
        ("mix:ja+en+vi", "hòn Trống Mái 闘鶏島 Fighting Cock Islet, 夕暮れ"),
    ),
    # Landmark 81
    "concept-a6e8360354010f2a": (
        ("vi", "Ảnh tòa nhà Landmark 81 ở Sài Gòn về đêm, ánh đèn lấp lánh"),
        ("vi", "Vẽ toà tháp 81 tầng cao nhất Việt Nam bên bờ sông Sài Gòn"),
        ("vi_plain", "anh toa nha landmark 81 o sai gon luc binh minh"),
        ("en", "the Landmark 81 skyscraper in Ho Chi Minh City at night, reflected in the river"),
        ("en", "tallest tower in Vietnam seen from Vinhomes Central Park, golden hour"),
        ("zh", "胡志明市的地标81大楼，夜晚灯光闪耀"),
        ("ko", "호찌민시의 랜드마크 81 초고층 빌딩 야경"),
        ("mix:en+vi", "Landmark 81 ở Sài Gòn, long exposure night shot"),
        ("mix:en+ja", "ランドマーク81 skyscraper, ベトナム最高層ビルの夜景"),
        ("mix:th+vi", "ตึก Landmark 81 ที่ไซ่ง่อน ตอนพระอาทิตย์ตก"),
        ("mix:fr+vi", "la tour Landmark 81 de Sài Gòn vue depuis le pont"),
        ("mix:id+en", "gedung Landmark 81 di Ho Chi Minh, blue hour cityscape"),
        ("mix:vi+zh", "Vẽ Landmark 81 地标81大楼 phản chiếu xuống sông"),
        ("mix:ko+en+vi", "랜드마크 81 Landmark 81 tòa nhà cao nhất, drone view"),
    ),
    # Trang phục lục quân xuân hè nam
    "concept-acb2b9a5febb0f07": (
        ("vi", "Bộ đội nam mặc quân phục xuân hè cộc tay đứng gác trước cổng doanh trại"),
        ("vi", "ảnh chiến sĩ lục quân trong bộ quân phục mùa hè, mũ kê pi"),
        ("vi_plain", "ve chien si nam mac quan phuc luc quan mua xuan he, deo cap hieu"),
        ("en", "a male Vietnamese soldier in the short-sleeved summer army uniform"),
        ("en", "Vietnam People's Army enlisted man wearing a spring-summer service dress"),
        ("ja", "ベトナム陸軍の男性兵士の夏用制服、半袖で正面から"),
        ("id", "tentara pria Vietnam memakai seragam musim panas lengan pendek"),
        ("mix:en+vi", "bộ đội nam in summer service uniform, portrait style"),
        ("mix:en+zh", "越南陆军男兵夏季军服 short-sleeve uniform 站岗"),
        ("mix:ko+vi", "quân phục xuân hè nam을 입은 베트남 군인 그림"),
        ("mix:th+en", "ทหารชายเวียดนามชุด summer uniform แขนสั้นของกองทัพบก"),
        ("mix:fr+vi", "un soldat en quân phục mùa hè de l'armée de terre vietnamienne"),
        ("mix:ja+vi", "ベトナム軍の chiến sĩ 男性、quân phục xuân hè 姿"),
        ("mix:vi+en+ko", "chiến sĩ lục quân nam summer uniform 여름 군복"),
    ),
    # Áo ngũ thân nam
    "concept-ad76ba1042979c74": (
        ("vi", "Người đàn ông mặc áo ngũ thân nam đội khăn đóng đứng bên hiên nhà cổ"),
        ("vi", "ảnh áo dài ngũ thân của đàn ông Việt xưa, vạt dài, cài nút bên phải"),
        ("vi_plain", "ve dan ong mac ao ngu than nam doi khan dong, tay chap sau lung"),
        ("en", "a man in a traditional Vietnamese five-panel robe with a turban"),
        ("en", "men's ngu than ao dai worn at a Tet ceremony, formal portrait"),
        ("zh", "身穿越南传统男式五片长袍的男子"),
        ("th", "ผู้ชายเวียดนามสวมชุดอ่าวหง็อตทันแบบโบราณ"),
        ("mix:en+vi", "áo ngũ thân nam, formal portrait with blue silk"),
        ("mix:en+ja", "ベトナムの男性用 ao ngu than、traditional robe photo"),
        ("mix:ko+vi", "áo ngũ thân nam을 입은 남자, 전통 두건과 함께"),
        ("mix:fr+vi", "un homme en áo ngũ thân nam devant l'autel des ancêtres"),
        ("mix:id+vi", "pria berpakaian áo ngũ thân nam dengan khăn đóng tradisional"),
        ("mix:vi+zh", "Vẽ ông đồ mặc áo ngũ thân nam 男式五身袍 ngồi viết thư pháp"),
        ("mix:en+th+vi", "five-panel gown áo ngũ thân nam ชุดชายเวียดนามโบราณ"),
    ),
    # Trang phục lục quân dã chiến cho nữ
    "concept-b619cafd52cca50f": (
        ("vi", "Nữ chiến sĩ mặc quân phục rằn ri dã chiến, đội mũ cối trong rừng"),
        ("vi", "ảnh bộ đội nữ trong bộ đồ dã chiến lục quân đang huấn luyện"),
        ("vi_plain", "ve nu bo doi mac quan phuc ran ri da chien trong rung"),
        ("en", "a female Vietnamese soldier in a camouflage field uniform in the jungle"),
        ("en", "women soldiers wearing the army's woodland combat dress during training"),
        ("zh", "身穿迷彩作战服的越南女兵在丛林里训练"),
        ("ko", "정글에서 위장 전투복을 입은 베트남 여군"),
        ("mix:en+vi", "nữ chiến sĩ in camouflage rằn ri, tactical photo"),
        ("mix:en+ja", "迷彩 rằn ri の野戦服を着たベトナム女性兵士, field uniform"),
        ("mix:th+vi", "ทหารหญิงเวียดนามในชุดพราง rằn ri ฝึกในป่า"),
        ("mix:fr+vi", "une femme soldat en tenue de camouflage dã chiến dans la forêt"),
        ("mix:id+en", "tentara wanita Vietnam berseragam loreng, jungle training photo"),
        ("mix:vi+zh", "Vẽ nữ quân nhân 迷彩服 quân phục dã chiến, mũ cối"),
        ("mix:ja+ko+vi", "quân phục dã chiến nữ 野戦服 야전복 trong rừng sâu"),
    ),
    # Khăn đóng
    "concept-d95d4c740cbf99a6": (
        ("vi", "Cận cảnh chiếc khăn đóng nhiều nếp xếp trên đầu người đàn ông"),
        ("vi", "ảnh khăn xếp truyền thống đội đầu của nam giới Việt trong ngày cưới"),
        ("vi_plain", "can canh chiec khan dong den tren dau ong gia mac ao dai"),
        ("en", "a Vietnamese men's folded turban worn with a traditional robe"),
        ("en", "close-up of a stiff round headwrap with many pleats, traditional male headwear"),
        ("ja", "ベトナムの男性が伝統衣装で頭にかぶる、ひだのある丸いターバン"),
        ("th", "ผ้าโพกหัวทรงกลมจีบของผู้ชายเวียดนามในชุดพื้นเมือง"),
        ("mix:en+vi", "khăn đóng turban, side view portrait of an old man"),
        ("mix:en+zh", "越南传统男子头巾 khăn xếp, close-up shot"),
        ("mix:ko+vi", "khăn đóng 베트남 전통 남성 두건 사진"),
        ("mix:fr+vi", "un homme coiffé d'un khăn đóng pour la cérémonie du mariage"),
        ("mix:id+vi", "pria memakai khăn đóng, sorban tradisional Vietnam"),
        ("mix:vi+ja", "Vẽ ông lão đội khăn xếp ターバン bên mâm cỗ Tết"),
        ("mix:en+ja+vi", "khăn đóng turban ターバン, studio portrait"),
    ),
    # Trang phục lục quân dã chiến cho nam
    "concept-ebdaf933342d2ce5": (
        ("vi", "Bộ đội nam mặc quân phục rằn ri dã chiến, đội mũ cối, tay cầm súng"),
        ("vi", "ảnh chiến sĩ lục quân trong trang phục dã chiến ngụy trang giữa rừng"),
        ("vi_plain", "ve bo doi nam mac do ran ri da chien dang hanh quan"),
        ("en", "a Vietnamese male soldier in a camouflage field uniform holding a rifle"),
        ("en", "army combat dress with woodland camo pattern worn by Vietnamese troops"),
        ("zh", "身穿迷彩野战服的越南男兵在森林中行军"),
        ("fr", "un soldat vietnamien en tenue de camouflage de campagne dans la jungle"),
        ("mix:en+vi", "bộ đội nam in camouflage rằn ri, jungle patrol"),
        ("mix:en+ko", "베트남 남자 군인 camouflage 위장복 rằn ri, 정글에서"),
        ("mix:ja+vi", "迷彩の dã chiến 服を着たベトナム兵士が行軍している"),
        ("mix:th+en", "ทหารชายเวียดนามชุดพรางลายป่า camouflage field uniform"),
        ("mix:id+vi", "tentara pria berseragam rằn ri sedang patroli di hutan"),
        ("mix:vi+zh", "Vẽ chiến sĩ mặc quân phục dã chiến 野战服 đội mũ cối"),
        ("mix:fr+en+vi", "soldat en tenue dã chiến camouflage, jungle combat uniform"),
    ),
    # Bánh bột lọc
    "concept-eaa4fe7fe981e9a2": (
        ("vi", "Đĩa bánh bột lọc Huế trong suốt, nhân tôm thịt, bày trên lá chuối"),
        ("vi", "ảnh bánh lọc gói lá và bánh lọc trần ăn kèm nước mắm ớt"),
        ("vi_plain", "ve dia banh bot loc hue nhan tom thit, an voi nuoc mam"),
        ("en", "a plate of translucent Hue tapioca dumplings with shrimp and pork filling"),
        ("en", "clear chewy tapioca dumplings served with chili fish sauce, Vietnamese snack"),
        ("ko", "새우와 돼지고기가 들어간 투명한 후에 타피오카 만두"),
        ("id", "pangsit tapioka bening khas Hue dengan isian udang dan daging babi"),
        ("mix:en+vi", "bánh bột lọc trong veo on a banana leaf, food photography"),
        ("mix:en+zh", "顺化木薯粉饺 bánh bột lọc, 配鱼露蘸料"),
        ("mix:ja+vi", "フエ名物のbánh bột lọc、透明なタピオカ団子"),
        ("mix:th+vi", "ขนมแป้งใส bánh bột lọc ไส้กุ้งและหมูจากเมืองเว้"),
        ("mix:fr+vi", "des raviolis de tapioca bánh bột lọc de Huế avec de la sauce"),
        ("mix:ko+vi", "후에 bánh bột lọc 쫄깃한 투명 만두 그림"),
        ("mix:vi+zh+en", "bánh bột lọc 木薯饺 tapioca dumplings, bày trên đĩa trắng"),
    ),
    # Basenji dog
    "concept-e2e-041": (
        ("vi", "Ảnh chú chó Basenji đứng nhìn nghiêng trên bãi cỏ"),
        ("vi", "Vẽ một con chó Basenji trán nhăn, tai dựng, đuôi cuộn tròn"),
        ("vi_plain", "anh con cho basenji ngoi tren ghe, tran nhan"),
        ("en", "a Basenji dog standing in profile on a lawn"),
        ("en", "portrait of a Basenji with a wrinkled forehead and upright ears"),
        ("ja", "バセンジーの横顔の写真、額にしわがあり耳が立っている"),
        ("th", "ภาพสุนัขพันธุ์บาเซนจิยืนมองด้านข้างบนสนามหญ้า"),
        ("mix:en+vi", "chú chó Basenji with curled tail, studio photo"),
        ("mix:en+zh", "巴辛吉犬 Basenji 的侧面照片，额头有皱纹"),
        ("mix:ko+vi", "바센지 chó Basenji 옆모습 사진"),
        ("mix:fr+en", "un chien Basenji de profil, short-haired hound photo"),
        ("mix:id+vi", "anjing Basenji berdiri menyamping, chú chó có tai dựng"),
        ("mix:ja+en", "バセンジー犬 Basenji, side profile on grass"),
        ("mix:vi+zh+ko", "Vẽ chó Basenji 巴辛吉 바센지 đang đứng nhìn sang bên"),
    ),
    # Upupa epops (hoopoe)
    "concept-e2e-042": (
        ("vi", "Ảnh chim đầu rìu Á Âu xòe mào trên cành cây"),
        ("vi", "Vẽ một con chim hoopoe có mào màu cam đang kiếm ăn trên bãi cỏ"),
        ("vi_plain", "anh chim dau riu xoe mao dung tren mat dat"),
        ("en", "a hoopoe bird with its crest fanned out standing on the ground"),
        ("en", "Eurasian hoopoe perched on a branch, close-up photo"),
        ("zh", "戴胜鸟展开头冠站在草地上的照片"),
        ("fr", "une huppe fasciée avec sa crête déployée sur une pelouse"),
        ("mix:en+vi", "Eurasian hoopoe, chim đầu rìu with orange crest"),
        ("mix:en+ja", "ヤツガシラ hoopoe bird, crest raised on the lawn"),
        ("mix:ko+vi", "후투티 chim đầu rìu 사진, 머리깃을 펼친 모습"),
        ("mix:th+en", "นกฮูปู hoopoe ที่กางหงอนสีส้มบนพื้นหญ้า"),
        ("mix:id+en", "burung hud-hud hoopoe dengan jambul terbuka, wildlife photo"),
        ("mix:fr+vi", "une huppe fasciée, chim đầu rìu, en train de chercher des insectes"),
        ("mix:zh+ja+en", "戴胜 ヤツガシラ hoopoe, 头冠展开的特写"),
    ),
    # Fritillaria imperialis
    "concept-e2e-043": (
        ("vi", "Ảnh hoa vương miện hoàng gia màu cam nở trong vườn"),
        ("vi", "Vẽ bông hoa crown imperial với chùm lá trên đỉnh và những chuông hoa rủ xuống"),
        ("vi_plain", "anh hoa vuong mien hoang gia mau cam trong vuon xuan"),
        ("en", "an orange crown imperial flower blooming in a spring garden"),
        ("en", "close-up of a Fritillaria imperialis with drooping bell-shaped blossoms"),
        ("zh", "春天花园里盛开的橙色皇冠贝母花"),
        ("ja", "春の庭に咲くオレンジ色のヨウラクユリ（クラウンインペリアル）"),
        ("mix:en+vi", "crown imperial flower hoa vương miện, macro photo"),
        ("mix:en+ko", "크라운 임페리얼 Fritillaria imperialis, orange blossoms"),
        ("mix:th+en", "ดอก crown imperial สีส้ม ในสวนฤดูใบไม้ผลิ"),
        ("mix:fr+vi", "une couronne impériale, hoa vương miện, dans un jardin"),
        ("mix:id+en", "bunga mahkota kekaisaran crown imperial, close-up shot"),
        ("mix:zh+ja", "皇冠贝母 ヨウラクユリ 的橙色花朵特写"),
        ("mix:vi+en+fr", "hoa crown imperial couronne impériale trong vườn xuân"),
    ),
    # Nyckelharpa
    "concept-e2e-044": (
        ("vi", "Ảnh nghệ sĩ Thụy Điển chơi đàn nyckelharpa có phím gỗ"),
        ("vi", "Vẽ cây đàn nyckelharpa cổ với các phím bấm và dây kéo bằng vĩ"),
        ("vi_plain", "anh cay dan nyckelharpa cua thuy dien tren nen go"),
        ("en", "a musician playing a Swedish nyckelharpa with wooden keys"),
        ("en", "side view of a traditional keyed fiddle from Sweden"),
        ("ko", "스웨덴 전통 악기 니켈하르파를 연주하는 연주자"),
        ("th", "ภาพนักดนตรีเล่นนิคเคลฮาร์ปาเครื่องสายของสวีเดน"),
        ("mix:en+vi", "nyckelharpa Thụy Điển, keyed fiddle close-up"),
        ("mix:en+zh", "瑞典键琴 nyckelharpa 演奏者的照片"),
        ("mix:ja+vi", "ニッケルハルパを弾く人、đàn nyckelharpa truyền thống"),
        ("mix:fr+en", "une nyckelharpa suédoise, vièle à clavier traditional instrument"),
        ("mix:id+vi", "alat musik nyckelharpa Swedia, cây đàn có phím gỗ"),
        ("mix:vi+zh+ko", "đàn nyckelharpa 键琴 니켈하르파 đặt trên bàn"),
        ("mix:ja+en", "ニッケルハルパ nyckelharpa, folk musician on stage"),
    ),
    # Penny-farthing
    "concept-e2e-045": (
        ("vi", "Ảnh người đàn ông đạp chiếc xe đạp bánh to cổ điển trên phố"),
        ("vi", "Vẽ chiếc xe đạp penny-farthing với bánh trước khổng lồ"),
        ("vi_plain", "anh xe dap banh to co dien, banh truoc rat lon"),
        ("en", "a man riding a penny-farthing high-wheel bicycle down a street"),
        ("en", "antique ordinary bicycle with a huge front wheel, studio shot"),
        ("fr", "un grand-bi ancien avec son énorme roue avant, photo en studio"),
        ("ja", "前輪が巨大なペニー・ファージング自転車に乗る男性"),
        ("mix:en+vi", "penny-farthing xe đạp cổ, vintage photo"),
        ("mix:en+zh", "高轮自行车 penny-farthing，复古街景照片"),
        ("mix:ko+vi", "페니파딩 xe đạp bánh cao 옛날 자전거 사진"),
        ("mix:th+en", "จักรยานล้อสูงโบราณ penny-farthing ขี่บนถนนเก่า"),
        ("mix:id+vi", "sepeda roda tinggi penny-farthing, xe đạp cổ ở bảo tàng"),
        ("mix:fr+vi", "un grand-bi, xe đạp bánh to, dans une rue du XIXe siècle"),
        ("mix:ja+zh+en", "ペニーファージング 高轮自行车 high-wheel bicycle, 白黒写真"),
    ),
    # Korean Hanbok women
    "concept-e2e-046": (
        ("vi", "Ảnh phụ nữ mặc hanbok Hàn Quốc truyền thống trong cung điện"),
        ("vi", "Vẽ cô gái mặc áo jeogori ngắn và váy chima màu hồng nhạt"),
        ("vi_plain", "anh phu nu mac hanbok han quoc dung truoc cung dien"),
        ("en", "women wearing traditional Korean hanbok walking through a palace courtyard"),
        ("en", "a girl in a short jeogori jacket and a wide chima skirt"),
        ("zh", "穿着传统韩服的女子在宫殿庭院里漫步"),
        ("id", "wanita mengenakan hanbok tradisional Korea di halaman istana"),
        ("mix:en+vi", "phụ nữ in hanbok, jeogori chima, studio portrait"),
        ("mix:en+ja", "韓服を着た女性、traditional Korean dress in palace"),
        ("mix:th+en", "ผู้หญิงสวมชุดฮันบก Korean hanbok เดินในพระราชวัง"),
        ("mix:fr+vi", "une femme en hanbok coréen, váy chima màu xanh ngọc"),
        ("mix:ko+vi", "한복 hanbok을 입은 여자, ảnh chụp ở cung Gyeongbok"),
        ("mix:vi+zh", "Vẽ cô gái mặc 韩服 hanbok váy hồng đang cầm quạt"),
        ("mix:ko+en+vi", "한복 hanbok trang phục truyền thống Hàn Quốc, soft light"),
    ),
    # Auto rickshaw three-wheeler
    "concept-e2e-048": (
        ("vi", "Ảnh chiếc xe tuk-tuk ba bánh chạy trên đường phố đông đúc"),
        ("vi", "Vẽ xe lam ba bánh màu vàng đậu bên lề đường lúc chiều muộn"),
        ("vi_plain", "anh xe tuk tuk ba banh cho khach tren pho"),
        ("en", "a yellow auto rickshaw three-wheeler driving through a busy street"),
        ("en", "tuk-tuk taxi parked at the roadside in Southeast Asia"),
        ("th", "รถตุ๊กตุ๊กสามล้อวิ่งบนถนนที่พลุกพล่านในกรุงเทพ"),
        ("ja", "混雑した通りを走るトゥクトゥク、三輪タクシー"),
        ("mix:en+vi", "xe tuk-tuk auto rickshaw, street photography"),
        ("mix:en+zh", "嘟嘟车 auto rickshaw 三轮出租车 在街上行驶"),
        ("mix:ko+vi", "툭툭 xe ba bánh 거리에서 손님을 태우는 모습"),
        ("mix:fr+en", "un tuk-tuk, taxi à trois roues, busy street at dusk"),
        ("mix:id+vi", "bajaj roda tiga, xe tuk-tuk chở khách ở Jakarta"),
        ("mix:vi+zh", "Vẽ chiếc xe tuk tuk 三轮车 màu xanh đậu trước chợ"),
        ("mix:th+ja+en", "ตุ๊กตุ๊ก トゥクトゥク tuk-tuk, night market scene"),
    ),
    # Hurdy-gurdy
    "concept-e2e-049": (
        ("vi", "Ảnh nghệ sĩ quay tay cây đàn hurdy-gurdy cổ trên sân khấu"),
        ("vi", "Vẽ cây đàn vielle quay tay có hộp phím và tay quay"),
        ("vi_plain", "anh cay dan hurdy gurdy co voi tay quay va hop phim"),
        ("en", "a musician cranking a hurdy-gurdy at a medieval fair"),
        ("en", "close-up of a hurdy-gurdy's crank and keybox"),
        ("fr", "une vielle à roue avec sa manivelle et son clavier"),
        ("ko", "중세 축제에서 하디거디를 연주하는 악사"),
        ("mix:en+vi", "hurdy-gurdy đàn quay tay, folk music photo"),
        ("mix:en+zh", "手摇琴 hurdy-gurdy 的手柄和琴键特写"),
        ("mix:ja+vi", "ハーディ・ガーディ、đàn vielle quay tay の演奏"),
        ("mix:th+en", "เครื่องดนตรี hurdy-gurdy แบบหมุนมือ medieval instrument"),
        ("mix:id+vi", "alat musik hurdy-gurdy, cây đàn quay tay thời trung cổ"),
        ("mix:fr+vi", "une vielle à roue, đàn hurdy-gurdy, sur une table en bois"),
        ("mix:ko+ja+en", "하디거디 ハーディガーディ hurdy-gurdy, vintage instrument shot"),
    ),
    # Bombycilla garrulus (Bohemian waxwing)
    "concept-e2e-050": (
        ("vi", "Ảnh chim sáp Bohemian đậu trên cành cây có quả thanh lương trà"),
        ("vi", "Vẽ con chim waxwing có mào và đầu cánh đỏ ăn quả mọng"),
        ("vi_plain", "anh chim waxwing bohemian dang an qua rowan tren canh"),
        ("en", "a Bohemian waxwing eating rowan berries on a snowy branch"),
        ("en", "close-up of a waxwing bird with a crest and red wax tips on its wings"),
        ("fr", "un jaseur boréal perché sur une branche chargée de baies"),
        ("zh", "太平鸟停在挂满红色浆果的树枝上"),
        ("mix:en+vi", "Bohemian waxwing chim sáp, winter wildlife photo"),
        ("mix:en+ja", "キレンジャク Bohemian waxwing eating berries"),
        ("mix:ko+vi", "황여새 Bohemian waxwing 사진, chim đậu trên cành"),
        ("mix:th+en", "นก waxwing Bohemian กินผลเบอร์รี่ในฤดูหนาว"),
        ("mix:id+vi", "burung waxwing Bohemian, chim có mào đậu trên cành salju"),
        ("mix:fr+vi", "un jaseur boréal, chim waxwing, mangeant des baies rouges"),
        ("mix:zh+en+vi", "太平鸟 Bohemian waxwing chim sáp đỏ, close-up"),
    ),
    # Balaeniceps rex (shoebill)
    "concept-e2e-057": (
        ("vi", "Ảnh chim cò mỏ giày đứng yên trong đầm lầy"),
        ("vi", "Vẽ con shoebill với chiếc mỏ lớn hình giày đang bắt cá"),
        ("vi_plain", "anh chim co mo giay dung giua dam lay chau phi"),
        ("en", "a shoebill stork standing motionless in a papyrus swamp"),
        ("en", "close-up of a shoebill's huge hooked bill while feeding"),
        ("ja", "ハシビロコウが湿地でじっと立っている写真"),
        ("fr", "un bec-en-sabot du Nil immobile dans les marais"),
        ("mix:en+vi", "shoebill chim cò mỏ giày, wildlife portrait"),
        ("mix:en+zh", "鲸头鹳 shoebill 的巨大喙部特写"),
        ("mix:ko+vi", "슈빌 shoebill chim mỏ to 사진, 늪지에서"),
        ("mix:th+en", "นกปากรองเท้า shoebill ยืนนิ่งในหนองน้ำ"),
        ("mix:id+vi", "burung paruh sepatu shoebill, chim mỏ giày đang bắt cá"),
        ("mix:fr+en", "un bec-en-sabot, shoebill stork, in the Nile marshes"),
        ("mix:ja+vi+en", "ハシビロコウ chim mỏ giày shoebill, close-up shot"),
    ),
    # Armillary sphere
    "concept-e2e-058": (
        ("vi", "Ảnh mô hình thiên cầu bằng đồng với nhiều vòng tròn lồng nhau"),
        ("vi", "Vẽ quả cầu armillary cổ đặt trên bàn gỗ trong thư viện"),
        ("vi_plain", "anh qua cau thien van armillary bang dong thau co"),
        ("en", "an antique brass armillary sphere on a wooden desk"),
        ("en", "close-up of the rings and axis of an armillary sphere"),
        ("zh", "放在书桌上的古代黄铜浑天仪"),
        ("ko", "서재 책상 위에 놓인 오래된 놋쇠 혼천의"),
        ("mix:en+vi", "armillary sphere mô hình thiên cầu, antique brass"),
        ("mix:en+ja", "天球儀 armillary sphere, 真鍮のアンティーク"),
        ("mix:th+vi", "ทรงกลมอาร์มิลลารี armillary sphere cổ bằng đồng"),
        ("mix:fr+en", "une sphère armillaire en laiton, antique astronomy instrument"),
        ("mix:id+vi", "bola armiler kuno, quả cầu thiên văn bằng đồng"),
        ("mix:vi+zh", "Vẽ quả cầu armillary 浑天仪 trong phòng làm việc cổ"),
        ("mix:zh+ko+en", "浑天仪 혼천의 armillary sphere, vintage photo"),
    ),
}


def fold(text: str) -> str:
    """Case- and accent-insensitive key used by the leak check."""

    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    kept = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(kept.split())


def mix_family(tag: str) -> str | None:
    """The sorted code string of a ``mix:`` tag; None for a monolingual row."""

    if not tag.startswith("mix:"):
        return None
    codes = tag[4:].split("+")
    return "+".join(sorted(codes))


def build_rows() -> list[dict[str, object]]:
    """Every query as a row, ordered by concept id then position; ids are positional."""

    rows: list[dict[str, object]] = []
    for concept_id in sorted(QUERIES):
        for position, (tag, text) in enumerate(QUERIES[concept_id], start=1):
            family = mix_family(tag)
            language = "mixed" if family is not None else tag
            rows.append(
                {
                    "query_id": f"vlq-{len(rows) + 1:04d}",
                    "concept_id": concept_id,
                    "position": position,
                    "text": text,
                    "language": language,
                    "mix_family": family,
                }
            )
    return rows


class QuerySetError(ValueError):
    """The query table breaks the pre-registered shape or the leak rules."""


def validate_rows(
    rows: Sequence[Mapping[str, object]],
    labels: Mapping[str, Iterable[str]],
    forbidden_fragments: Iterable[str],
) -> None:
    """Refuse a malformed table; ``labels`` maps a concept id to its label and aliases."""

    if set(QUERIES) != set(labels):
        raise QuerySetError("the query table and the corpus disagree on the concept set")
    forbidden = [fragment.casefold() for fragment in forbidden_fragments if fragment]
    seen: set[str] = set()
    for concept_id in QUERIES:
        shape = dict.fromkeys(PER_CONCEPT_SHAPE, 0)
        for tag, _ in QUERIES[concept_id]:
            if tag.startswith("mix:"):
                codes = tag[4:].split("+")
                if not 2 <= len(codes) <= 3 or len(set(codes)) != len(codes):
                    raise QuerySetError(f"bad mix tag {tag!r}")
                if any(code not in _CODES for code in codes):
                    raise QuerySetError(f"unknown language in {tag!r}")
                shape["mixed"] += 1
            elif tag in {"vi", "vi_plain", "en"}:
                shape[tag] += 1
            elif tag in MONO_LANGUAGES:
                shape["other"] += 1
            else:
                raise QuerySetError(f"unknown language tag {tag!r}")
        if shape != PER_CONCEPT_SHAPE:
            raise QuerySetError(f"{concept_id} has shape {shape}, expected {PER_CONCEPT_SHAPE}")
    for row in rows:
        text = str(row["text"])
        key = fold(text)
        if key in seen:
            raise QuerySetError(f"duplicate query text {text!r}")
        seen.add(key)
        if not 8 <= len(text) <= 200:
            raise QuerySetError(f"query length is outside its bound: {text!r}")
        lowered = text.casefold()
        if any(fragment in lowered for fragment in forbidden):
            raise QuerySetError(f"query names an id, hash or file name: {text!r}")
        names = {fold(name) for name in labels[str(row["concept_id"])]}
        if key in names:
            raise QuerySetError(f"query equals a stored label or alias: {text!r}")


__all__ = [
    "PER_CONCEPT",
    "QUERIES",
    "SPEC_TEXT",
    "QuerySetError",
    "build_rows",
    "fold",
    "mix_family",
    "validate_rows",
]

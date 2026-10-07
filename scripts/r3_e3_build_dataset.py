"""Deterministically author synthetic text fixtures; constants here are test-only data."""

from __future__ import annotations

import hashlib
import unicodedata
from pathlib import Path

from image_correction.embedding_comparison import canonical_bytes
from image_correction.embedding_live_smoke import _DOCUMENT_PAIRS, _QUERIES

DESTINATION = Path(__file__).resolve().parents[1] / "evaluation-data/r3-e3-v1"

# Written synthetic specifications, never authentic uniforms or official references.
OBJECTS = {
    "uniforms": [
        (
            "Police-style green summer uniform",
            "quân phục kiểu công an màu xanh mùa hè",
            "green",
            "summer",
            "plain",
        ),
        (
            "Police-style green winter uniform",
            "quân phục kiểu công an màu xanh mùa đông",
            "green",
            "winter",
            "plain",
        ),
        (
            "Police-style tan summer uniform with blue trim",
            "quân phục kiểu công an màu be mùa hè viền xanh",
            "tan",
            "summer",
            "blue",
        ),
        (
            "Police-style tan summer uniform with red trim",
            "quân phục kiểu công an màu be mùa hè viền đỏ",
            "tan",
            "summer",
            "red",
        ),
        (
            "Army-style olive summer uniform",
            "quân phục kiểu lục quân màu ô liu mùa hè",
            "olive",
            "summer",
            "plain",
        ),
        (
            "Army-style olive winter uniform",
            "quân phục kiểu lục quân màu ô liu mùa đông",
            "olive",
            "winter",
            "plain",
        ),
        (
            "Army-style brown summer uniform with gold trim",
            "quân phục kiểu lục quân màu nâu mùa hè viền vàng",
            "brown",
            "summer",
            "gold",
        ),
        (
            "Army-style brown summer uniform with silver trim",
            "quân phục kiểu lục quân màu nâu mùa hè viền bạc",
            "brown",
            "summer",
            "silver",
        ),
        (
            "Navy-style white summer uniform",
            "quân phục kiểu hải quân màu trắng mùa hè",
            "white",
            "summer",
            "plain",
        ),
        (
            "Navy-style white winter uniform",
            "quân phục kiểu hải quân màu trắng mùa đông",
            "white",
            "winter",
            "plain",
        ),
        (
            "Navy-style blue summer uniform with white trim",
            "quân phục kiểu hải quân màu xanh mùa hè viền trắng",
            "blue",
            "summer",
            "white",
        ),
        (
            "Navy-style blue summer uniform with yellow trim",
            "quân phục kiểu hải quân màu xanh mùa hè viền vàng",
            "blue",
            "summer",
            "yellow",
        ),
    ],
    "hanoi_landmarks": [
        ("Turtle Tower in Hoan Kiem Lake", "Tháp Rùa giữa Hồ Gươm", "small tower on a lake islet"),
        (
            "Temple of Literature gate",
            "cổng Văn Miếu",
            "traditional courtyard entrance with tiled roofs",
        ),
        ("One Pillar Pagoda", "Chùa Một Cột", "small wooden pagoda on a single stone pillar"),
        ("Long Bien Bridge", "cầu Long Biên", "long steel truss bridge across a river"),
        ("Hanoi Flag Tower", "Cột cờ Hà Nội", "tall brick tower with a flagpole"),
        (
            "Saint Joseph Cathedral Hanoi",
            "Nhà thờ Lớn Hà Nội",
            "stone church facade with two square bell towers",
        ),
        (
            "Hanoi Opera House",
            "Nhà hát Lớn Hà Nội",
            "pale facade with columns and an ornate theatre entrance",
        ),
        (
            "Thang Long Imperial Citadel gate",
            "cổng thành Thăng Long",
            "stone citadel entrance with a pavilion above",
        ),
        ("Ngoc Son Temple", "đền Ngọc Sơn", "lakeside temple pavilion reached by a red footbridge"),
        ("Tran Quoc Pagoda", "chùa Trấn Quốc", "tall red tiered pagoda beside a lake"),
    ],
    "foods": [
        ("Beef pho", "phở bò", "rice noodle soup with beef slices"),
        ("Chicken pho", "phở gà", "rice noodle soup with chicken pieces"),
        ("Bun cha", "bún chả", "grilled pork with rice vermicelli and dipping sauce"),
        ("Hue beef noodle soup", "bún bò Huế", "spicy beef noodle soup with lemongrass"),
        ("Banh mi", "bánh mì", "filled crusty baguette with vegetables"),
        ("Cha ca", "chả cá", "turmeric fish with dill and rice vermicelli"),
        ("Egg coffee", "cà phê trứng", "coffee topped with whipped egg cream"),
        (
            "Bun dau mam tom",
            "bún đậu mắm tôm",
            "rice vermicelli and fried tofu with fermented shrimp sauce",
        ),
        ("Broken rice plate", "cơm tấm", "broken rice with grilled pork and pickles"),
        ("Steamed rice rolls", "bánh cuốn", "thin steamed rice sheets with savoury filling"),
        ("Fresh spring rolls", "gỏi cuốn", "translucent rice paper rolls with herbs"),
        ("Sticky rice", "xôi", "steamed glutinous rice with a savoury topping"),
    ],
    "cultural_items": [
        ("Vietnamese conical hat", "nón lá", "woven palm-leaf conical hat"),
        ("Red ao dai", "áo dài đỏ", "red long tunic over white trousers"),
        ("Blue ao dai", "áo dài xanh", "blue long tunic over white trousers"),
        ("Cyclo", "xích lô", "three-wheeled pedal carriage with a front passenger seat"),
        ("Red silk lantern", "đèn lồng lụa đỏ", "red silk lantern with a tassel"),
        ("Five-fruit tray", "mâm ngũ quả", "ceremonial tray holding five kinds of fruit"),
    ],
    "generic_control": [
        ("Red bicycle helmet", "mũ bảo hiểm xe đạp đỏ", "red vented cycling helmet"),
        ("Blue city bicycle", "xe đạp thành phố màu xanh", "blue bicycle with a front basket"),
        ("Brown leather handbag", "túi xách da nâu", "brown leather handbag with two handles"),
        ("White ceramic mug", "cốc sứ trắng", "plain white ceramic mug with one handle"),
        ("Brass desk lamp", "đèn bàn bằng đồng", "brass lamp with a curved neck"),
        ("Oak dining chair", "ghế ăn bằng gỗ sồi", "oak chair with a straight back"),
        ("Yellow umbrella", "ô màu vàng", "yellow folding umbrella"),
        ("Silver wristwatch", "đồng hồ đeo tay màu bạc", "silver watch with a round dial"),
    ],
}

ABSENT = {
    "uniforms": [
        ("firefighter turnout suit", "bộ đồ bảo hộ lính cứu hỏa"),
        ("astronaut pressure suit", "bộ đồ phi hành gia"),
        ("chef uniform", "đồng phục đầu bếp"),
        ("surgeon scrubs", "đồ phẫu thuật viên"),
        ("postal courier uniform", "đồng phục bưu tá"),
        ("railway conductor uniform", "đồng phục trưởng tàu"),
        ("airline pilot uniform", "đồng phục phi công"),
        ("hotel porter uniform", "đồng phục nhân viên hành lý"),
        ("beekeeper protective suit", "đồ bảo hộ nuôi ong"),
        ("diving wetsuit", "bộ đồ lặn"),
        ("football referee uniform", "đồng phục trọng tài bóng đá"),
        ("laboratory coat", "áo khoác phòng thí nghiệm"),
        ("mountain rescue uniform", "đồng phục cứu hộ vùng núi"),
    ],
    "hanoi_landmarks": [
        ("Hanoi Museum", "Bảo tàng Hà Nội"),
        ("Lotte observation tower", "đài quan sát Lotte"),
        ("Nhat Tan Bridge", "cầu Nhật Tân"),
        ("Dong Xuan Market", "chợ Đồng Xuân"),
        ("Hanoi railway station", "ga Hà Nội"),
        ("Hanoi water tower", "tháp nước Hà Nội"),
        ("Hanoi Book Street", "phố sách Hà Nội"),
        ("Bat Trang pottery village", "làng gốm Bát Tràng"),
        ("Co Loa Citadel", "thành Cổ Loa"),
        ("Quan Thanh Temple", "đền Quán Thánh"),
        ("Hanoi ceramic mural", "con đường gốm sứ Hà Nội"),
        ("Vinh Tuy Bridge", "cầu Vĩnh Tuy"),
        ("Duong Lam village gate", "cổng làng Đường Lâm"),
    ],
    "foods": [
        ("Mi Quang", "mì Quảng"),
        ("crab noodle soup", "bún riêu cua"),
        ("duck noodle soup", "bún vịt"),
        ("banh xeo", "bánh xèo"),
        ("fried banana", "chuối chiên"),
        ("sweet bean dessert", "chè đậu"),
        ("jackfruit yoghurt", "sữa chua mít"),
        ("fish congee", "cháo cá"),
        ("seafood hotpot", "lẩu hải sản"),
        ("green papaya salad", "nộm đu đủ"),
        ("shrimp fritters", "bánh tôm"),
        ("cassava cake", "bánh sắn"),
        ("salted plum drink", "nước sấu"),
    ],
    "cultural_items": [
        ("bronze drum", "trống đồng"),
        ("bamboo flute", "sáo trúc"),
        ("monochord instrument", "đàn bầu"),
        ("water puppet", "con rối nước"),
        ("paper fan", "quạt giấy"),
        ("silk scarf", "khăn lụa"),
        ("embroidered sash", "dải thắt lưng thêu"),
        ("wooden clogs", "guốc gỗ"),
        ("betel box", "hộp trầu"),
        ("incense burner", "lư hương"),
        ("ceramic vase", "bình gốm"),
        ("lion dance head", "đầu lân"),
        ("calligraphy brush", "bút thư pháp"),
    ],
    "generic_control": [
        ("tennis racket", "vợt quần vợt"),
        ("garden shovel", "xẻng làm vườn"),
        ("electric kettle", "ấm điện"),
        ("binoculars", "ống nhòm"),
        ("stapler", "dập ghim"),
        ("screwdriver", "tua vít"),
        ("violin", "đàn vĩ cầm"),
        ("sewing machine", "máy may"),
        ("alarm clock", "đồng hồ báo thức"),
        ("rice cooker", "nồi cơm điện"),
        ("table mirror", "gương để bàn"),
        ("watering can", "bình tưới cây"),
    ],
    "out_of_domain": [
        ("elephant", "voi"),
        ("penguin", "chim cánh cụt"),
        ("dolphin", "cá heo"),
        ("tiger", "hổ"),
        ("giraffe", "hươu cao cổ"),
        ("crocodile", "cá sấu"),
        ("kangaroo", "chuột túi"),
        ("owl", "cú mèo"),
        ("cargo aircraft", "máy bay chở hàng"),
        ("submarine", "tàu ngầm"),
        ("tractor", "máy kéo"),
        ("snowmobile", "xe trượt tuyết"),
        ("fire engine", "xe cứu hỏa"),
        ("sailboat", "thuyền buồm"),
        ("spaceship", "tàu vũ trụ"),
        ("freight locomotive", "đầu máy chở hàng"),
    ],
}


def fold_vi(value: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFD", value.replace("đ", "d").replace("Đ", "D"))
        if not unicodedata.combining(c)
    )


def build() -> None:
    DESTINATION.mkdir(parents=True, exist_ok=True)
    records, queries = [], []
    holdout = dict(zip(OBJECTS, [3, 3, 3, 1, 2], strict=True))
    for category, items in OBJECTS.items():
        for i, item in enumerate(items):
            title, alias = item[:2]
            rid = f"{category}-{i + 1:02}"
            if category == "uniforms":
                color, season, trim = item[2:]
                facets = {
                    "color": color,
                    "season": season,
                    "trim": trim,
                    "branch": ["police-style", "army-style", "navy-style"][i // 4],
                    "cap": "peaked",
                    "material": "cloth",
                }
                description = (
                    f"A {color} cloth {season} uniform with {trim} trim and a peaked cap. "
                    "No emblems or text."
                )
                sibling = [f"{category}-{(i ^ 1) + 1:02}"]
            else:
                description = item[2].capitalize() + "."
                facets = {"material": "synthetic-specification", "appearance": item[2]}
                sibling = []
                pairs = {
                    "foods": [(0, 1), (2, 3)],
                    "cultural_items": [(1, 2)],
                    "hanoi_landmarks": [(0, 4), (2, 9), (1, 7)],
                }.get(category, [])
                for a, b in pairs:
                    if i in (a, b):
                        sibling.append(f"{category}-{(b if i == a else a) + 1:02}")
            split = "calibration" if i < len(items) - holdout[category] else "confirmation"
            record = {
                "kind": "record",
                "id": rid,
                "title": title,
                "alias_vi": alias,
                "category": category,
                "facets": facets,
                "description": description,
                "siblings": sibling,
                "split": split,
                "synthetic_test_data": True,
            }
            records.append(record)
            for phrasing, text in [
                ("en_keyword", title),
                ("en_attributes", f"{title}, {description}"),
                ("vi", alias),
                ("vi_folded", fold_vi(alias)),
            ]:
                queries.append(
                    {
                        "kind": "query",
                        "id": f"{rid}-{phrasing}",
                        "text": text,
                        "category": category,
                        "phrasing": phrasing,
                        "label": "positive",
                        "acceptable": [rid],
                        "near_miss": sibling,
                        "cluster": rid,
                        "split": split,
                        "synthetic_test_data": True,
                    }
                )
    for i, record in enumerate(records[:24]):
        queries.append(
            {
                "kind": "query",
                "id": f"near-{i + 1:02}",
                "text": f"{record['title']} made entirely of transparent glass",
                "category": record["category"],
                "phrasing": "en_facet_contradiction",
                "label": "near_miss",
                "acceptable": [],
                "near_miss": [record["id"]],
                "cluster": record["id"],
                "split": record["split"],
                "synthetic_test_data": True,
            }
        )
    negative_index = 0
    calibration_counts = [9, 9, 9, 9, 8, 12]
    for (category, items), count in zip(ABSENT.items(), calibration_counts, strict=True):
        for i, (english, vietnamese) in enumerate(items):
            language = "en" if negative_index % 2 == 0 else "vi"
            negative_index += 1
            queries.append(
                {
                    "kind": "query",
                    "id": f"absent-{negative_index:02}",
                    "text": english if language == "en" else vietnamese,
                    "category": category,
                    "phrasing": language,
                    "label": "no_match",
                    "acceptable": [],
                    "near_miss": [],
                    "cluster": f"absent-{negative_index:02}",
                    "split": "calibration" if i < count else "confirmation",
                    "synthetic_test_data": True,
                }
            )
    payload = b"\n".join(canonical_bytes(row) for row in [*records, *queries]) + b"\n"
    (DESTINATION / "synthetic-v1.jsonl").write_bytes(payload)
    manifest = {
        "schema_version": "r3-e3-data-v1",
        "synthetic_test_data": True,
        "origin": "N059 sections 8 and 9.2 at 2bd53bf155fd5f6c2a58fcc109804f33848432f9",
        "author_model": "gpt-6.1-sol (user-assigned; runtime identity not independently attested)",
        "generator": "scripts/r3_e3_build_dataset.py",
        "generator_revision": "r3-e3-data-v1",
        "seed": 0,
        "records": len(records),
        "queries": len(queries),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    (DESTINATION / "manifest.json").write_bytes(canonical_bytes(manifest) + b"\n")
    smoke = []
    for i, (query, pair) in enumerate(zip(_QUERIES, _DOCUMENT_PAIRS, strict=True)):
        for j, text in enumerate(pair):
            smoke.append(
                {
                    "kind": "record",
                    "id": f"smoke-{i}-{j}",
                    "title": f"Smoke document {i}/{j}",
                    "alias_vi": "",
                    "category": "smoke",
                    "facets": {},
                    "description": text,
                    "siblings": [],
                    "split": "confirmation",
                    "synthetic_test_data": True,
                }
            )
        smoke.append(
            {
                "kind": "query",
                "id": f"smoke-{i}",
                "text": query,
                "category": "smoke",
                "phrasing": "verbatim",
                "label": "positive",
                "acceptable": [f"smoke-{i}-0"],
                "near_miss": [f"smoke-{i}-1"],
                "cluster": f"smoke-{i}",
                "split": "confirmation",
                "synthetic_test_data": True,
            }
        )
    (DESTINATION / "sanity-v1.jsonl").write_bytes(
        b"\n".join(canonical_bytes(r) for r in smoke) + b"\n"
    )


if __name__ == "__main__":
    build()

# Decisions Index: full text of condensed pending rows 2026-12-22

Verbatim copies of rows of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) whose rule cell was condensed (decisions 165, 263). Not read by `decision_rows.py`; searchable with `recall.py`.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1054 | 2026-12-22 | User: "cái mask nhánh inpainiting tui nghĩ nên bỏ luôn nha tại ít ai dùng nhánh in paitng lắm ý mà thay vào đó reference/text to image reference là chính tuy nhên vẫn backup nha chứ ko xóa hẳn ý cho mấy model thuần in-paintng": reference-style editing (source image, optional mask picture as an extra image, text) becomes the main edit route; native-mask inpainting stays as a selectable backup for pure inpainting models, not deleted. | applied: pending | 1052, 1053 |
| 1053 | 2026-12-22 | Q124 "124 A nha": without a plan, every user reference goes to the editor as-is with the original instruction, once, inside the mask or grant; stop if the editor cannot take them. User: "gửi mask vùng cần sửa với mấy model hiện nay thì kết quả khá tốt"; Clarified: "ảnh gốc + mask kiểu như prompt \"In the black region in the image 2 change to kimono\"": send the source as image 1 and the mask picture as image 2, the prompt names the masked region. | applied: pending | 1052 |

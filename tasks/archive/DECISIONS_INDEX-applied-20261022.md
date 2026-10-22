# DECISIONS_INDEX rows archived 2026-10-22 (applied; verbatim)

Rows 414 (B4), 415 (S2), 426 (loopback embedding) merged; 422 and 424 were process decisions carried out.

| 414 | 2026-10-17 | B4 (user "Tui ok quyết định nha"): served `RerankerClient` and reranker `api`/`client`/idle keys removed and refused (411 in-process); budgets from pool footprints or `runs/`; `restorer` host kind ([full](archive/DECISIONS_INDEX-applied-20261017.md)). | applied: pending | Remainder: B4 merge |
| 415 | 2026-10-17 | User "đồng ý": S2 drain choices (`/v1/drain` like SIGTERM, only work-creating requests refused, per-service deadline >= longest timeout, no console handler); Batch 6 `transport_retries = 0` exempt from the deadline fit ([full](archive/DECISIONS_INDEX-applied-20261017.md)). | applied: pending | Remainder: S2 merge; (2) in `e3a8a804` |
| 422 | 2026-10-17 | User "FLUX service tui nghĩ dùng 16 GB đủ rùi ý 17 hơi thừa á": the 8 GB window's free-RAM gate for the FLUX steps is 16,000 MB (was 17,500); peak RAM is logged per FLUX step to revisit it with evidence. | applied: window runner | - |
| 424 | 2026-10-17 | User on weekly usage at 82% with 4 days left: "cứ làm tất cả nha cố gắng đừng lãng phí usage là dc á": run all planned work now (window, Haiku-60, Haiku arm, ceiling sweep, SAM 3 fix) without deferring to the reset; cut only waste (Gemini-first reviews, no reruns, fresh lean sessions). | applied: PM dispatch | - |
| 426 | 2026-10-18 | User "Option A nha": the 8 GB window keeps `allow_remote_endpoint: true` on its loopback external-embedding profiles; afterwards a code task lets a loopback embedding endpoint load without that flag, while a non-loopback endpoint still needs the flag, HTTPS and a service key. | applied: pending | follow-up code task after the window |

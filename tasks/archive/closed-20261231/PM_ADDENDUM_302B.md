> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# PM addendum to R3-EDIT-BATCHING (decision 302b, user answer 2026-10-13)

The user's words: "Tui nghĩ nên gộp vô nha tại mấy model reference (edit) hiện giờ work ok hết rồi á".

This REPLACES brief item 4. Do not make the counted removal an isolated pass.

1. **One edit.** A counted removal (R3-COUNT-REMOVE: the approved k-instance union, its own requirement) is one plan edit under 301d. It may share a batched editor request with other user edits, up to the editor's maximum.
2. **No overlap guard (user, 2026-10-13: "Này tui nghĩ ko cần nha tại mầy model editting giờ ok rùi nha"):** do not move a removal to another pass because its region overlaps another edit; batch it like any other edit (coupled edits still stay together per 301d). Verification below catches failures.
3. **Remove the refusal.** Drop `count_removal_mixed_edit` as an automatic refusal. Keep a named refusal only where the removal itself cannot be built (for example, missing instance masks).
4. **Verification.**
   - The pass verifying the removal runs the F1 typed count (T1) and the must-keep check.
   - The final whole verification against the original repeats the count.
   - T2 still ends `completed_unverified` (302c).
5. **Tests.**
   - a mixed plan batched in one pass, including overlapping regions;
   - a removal that fails while the other edits pass, so only the removal is re-edited in its pass;
   - a kept instance changed by another edit, caught by the must-keep verification.

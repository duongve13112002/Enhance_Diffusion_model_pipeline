"""Exact NFC quotation binding; no tokenization or linguistic boundary inference."""

import unicodedata


def fold_text(text: str) -> str:
    """Legacy identity-key API: canonical composition only."""
    return unicodedata.normalize("NFC", text)


def quote_occurs(prompt: str, quote: str) -> bool:
    """Whether a nonempty supplied quote occurs exactly after NFC on both operands."""
    return bool(quote) and fold_text(quote) in fold_text(prompt)


def unique_quote_span(prompt: str, quote: str) -> tuple[int, int] | None:
    """The sole NFC-frame occurrence, including overlapping occurrence checks."""
    frame, evidence = fold_text(prompt), fold_text(quote)
    if not evidence:
        return None
    start = frame.find(evidence)
    if start < 0 or frame.find(evidence, start + 1) >= 0:
        return None
    return start, start + len(evidence)


__all__ = ["fold_text", "quote_occurs", "unique_quote_span"]

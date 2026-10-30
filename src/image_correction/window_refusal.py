"""Provider-neutral refusal of an edit verification by its call window (decisions 526, 527).

A cloud verifier that books its calls in a window (the Claude primary VLM arm, the Gemini VLM
window) refuses a call the window does not admit before anything is sent: the window is spent, a
budget refused the reservation, or the job is not on the pre-registered list. Every such refusal
leaves the result unverified, never a pass and never a fallback to another verifier. This module
holds only the closed vocabulary shared by the transports and the composition that maps it; it
imports no provider SDK.
"""

from __future__ import annotations

from typing import Final

from image_correction.claude_capabilities import ARM_WINDOW_REFUSAL_CODES

# Protocol-bound: the visual-verifier error codes (``VisualVerifierError.code``) under which a
# transport reports a window refusal; the reason is one of ``ARM_WINDOW_REFUSAL_CODES``.
WINDOW_REFUSED_VERIFIER_CODES: Final = frozenset(
    {"claude_request_refused", "gemini_request_refused"}
)


class WindowRefusedError(Exception):
    """A non-Claude transport's window did not admit the call; nothing was sent.

    ``provider`` is the current provider id of the transport (it names the verifier error code)
    and ``code`` one of ``ARM_WINDOW_REFUSAL_CODES``; the message carries neither ledger text nor
    a credential.
    """

    def __init__(self, provider: str, code: str) -> None:
        if code not in ARM_WINDOW_REFUSAL_CODES or f"{provider}_request_refused" not in (
            WINDOW_REFUSED_VERIFIER_CODES
        ):
            raise ValueError("unknown window refusal")
        super().__init__("The call window did not admit the call.")
        self.provider = provider
        self.code = code

    @property
    def verifier_code(self) -> str:
        return f"{self.provider}_request_refused"


def is_window_refusal(code: object, reason: object) -> bool:
    """Whether a verifier error is a closed window refusal (exact strings only)."""

    return (
        type(code) is str
        and type(reason) is str
        and code in WINDOW_REFUSED_VERIFIER_CODES
        and reason in ARM_WINDOW_REFUSAL_CODES
    )


__all__ = [
    "WINDOW_REFUSED_VERIFIER_CODES",
    "WindowRefusedError",
    "is_window_refusal",
]

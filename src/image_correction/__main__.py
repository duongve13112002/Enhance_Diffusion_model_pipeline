"""Module execution entrypoint."""

from .generation_entry import main
from .process_origin import child_origin_refusal

# Run directly, no check; started by a project parent (wp8 live, owned diagnostics), the
# parent's package root or a refusal.
refused = child_origin_refusal(required=False)
raise SystemExit(main() if refused is None else refused)

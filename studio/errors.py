class StudioError(ValueError):
    """A diagnostic safe to show to the operator (no raw Git output)."""


class SensitiveContent(StudioError):
    """A known credential marker was encountered. Never include matched data."""

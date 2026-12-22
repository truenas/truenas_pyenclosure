from __future__ import annotations

__all__ = ("PageError",)


class PageError(ValueError):
    """An SES page that is missing, too short or different from what the other pages of the device say."""

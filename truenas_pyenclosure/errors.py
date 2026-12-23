from __future__ import annotations

__all__ = ("LightRefusedError", "NoLightError", "PageError")


class LightRefusedError(Exception):
    """The BMC does not let this system change the light of a bay.

    On an HA system the other controller can be allowed to change it.
    """


class NoLightError(ValueError):
    """A bay that has no identify light."""


class PageError(ValueError):
    """An SES page that is missing, too short or different from what the other pages of the device say."""

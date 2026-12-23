from __future__ import annotations

from collections.abc import Sequence

__all__ = (
    "BadAnswerError",
    "JBOF_ERRORS",
    "JbofError",
    "LightRefusedError",
    "LoginError",
    "NoAnswerError",
    "NoLightError",
    "NotFoundError",
    "PageError",
    "RequestRefusedError",
    "UnknownJbofError",
    "join_errors",
)


class LightRefusedError(Exception):
    """The BMC does not let this system change the light of a bay.

    On an HA system the other controller can be allowed to change it.
    """


class NoLightError(ValueError):
    """A bay that has no identify light."""


class PageError(ValueError):
    """An SES page that is missing, too short or different from what the other pages of the device say."""


class JbofError(Exception):
    """A JBOF did not do what it was asked. The classes below say why."""


class NoAnswerError(JbofError):
    """Nothing answers at the address of the JBOF."""


class LoginError(JbofError):
    """The JBOF does not accept the user name or the password."""


class RequestRefusedError(JbofError):
    """The JBOF answered that it did not do what it was asked."""


class NotFoundError(RequestRefusedError):
    """The JBOF does not have the part that the request is about."""


class BadAnswerError(JbofError):
    """The JBOF sent an answer that the library does not understand."""


class UnknownJbofError(JbofError):
    """Something answers at the address, but it is not a JBOF that the library knows."""


# The error that helps the user most is first.
JBOF_ERRORS = (LoginError, RequestRefusedError, NotFoundError, BadAnswerError, UnknownJbofError, NoAnswerError)


def join_errors(errors: Sequence[JbofError]) -> JbofError:
    """Return one error with the text of all of them, for a JBOF that was asked in more than one way."""
    kind = min((type(error) for error in errors), key=JBOF_ERRORS.index)
    return kind(", ".join(dict.fromkeys(str(error) for error in errors)))

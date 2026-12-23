from __future__ import annotations

from base64 import b64encode
from collections.abc import Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPException, HTTPSConnection
import json
import ssl
from typing import Any

from truenas_pyenclosure.errors import BadAnswerError, LoginError, NoAnswerError, NotFoundError, RequestRefusedError

__all__ = ("HTTPS_PORT", "MESSAGE_LENGTH", "RedfishClient", "TIMEOUT", "make_tls_context")

HTTPS_PORT = 443
# The number of seconds to wait for a device that does not answer
TIMEOUT = 10
# The longest text of a device that goes into an error
MESSAGE_LENGTH = 500


def make_tls_context() -> ssl.SSLContext:
    """Return the settings for a device that made its own certificate, which nothing can check."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


@dataclass(frozen=True, slots=True, kw_only=True)
class RedfishClient:
    """Sends requests to one address that speaks Redfish.

    Each request has its own connection and its own login, so there is nothing to close, and nothing becomes old when
    the password or the device changes.
    """

    address: str
    user: str
    password: str = field(repr=False)

    def request(self, method: str, path: str, body: str | None = None, timeout: float | None = None) -> bytes:
        """Send one request and return the body of the answer. `timeout` is only for a request that takes long."""
        what = f"{self.address}: {method} {path}"
        # A character that Latin-1 does not have becomes a question mark, and the device then refuses the login.
        login = b64encode(f"{self.user}:{self.password}".encode("latin-1", "replace")).decode()
        headers = {"Authorization": f"Basic {login}", "Content-Type": "application/json"}
        connection = HTTPSConnection(self.address, HTTPS_PORT, timeout=timeout or TIMEOUT, context=make_tls_context())
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            answer = response.read()
        except (OSError, HTTPException) as error:
            raise NoAnswerError(f"{what}: {error}") from error
        finally:
            connection.close()
        if response.status == HTTPStatus.UNAUTHORIZED:
            raise LoginError(f"{what}: the user name or the password is wrong")
        if not HTTPStatus.OK <= response.status < HTTPStatus.MULTIPLE_CHOICES:
            kind = NotFoundError if response.status == HTTPStatus.NOT_FOUND else RequestRefusedError
            # Redfish gives the reason as JSON. Any other text is a web page.
            reason = answer.decode(errors="replace")[:MESSAGE_LENGTH] if answer.startswith(b"{") else ""
            raise kind(f"{what}: HTTP {response.status} {reason}".rstrip())
        return answer

    def get(self, path: str) -> dict[str, Any]:
        """Return a document."""
        answer = self.request("GET", path)
        try:
            document = json.loads(answer)
        except ValueError as error:
            raise BadAnswerError(f"{self.address}: GET {path}: the answer is not JSON") from error
        if not isinstance(document, dict):
            raise BadAnswerError(f"{self.address}: GET {path}: the answer is not a document")
        return document

    def post(self, path: str, values: Mapping[str, Any], timeout: float | None = None) -> None:
        """Change values of a document, or start an action. It is sent only once."""
        self.request("POST", path, json.dumps(dict(values)), timeout)

"""One HTTP request from the guest. `agent` imports this at the first one."""

from __future__ import annotations

import errno
import socket
import ssl
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from .channel import HttpAnswer


class _UnixConnection(HTTPConnection):
    def __init__(self, host: str, path: str, timeout: float) -> None:
        super().__init__(host, timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def request(
    url: str,
    method: str,
    headers: dict[str, str],
    body: bytes | None,
    unix: str | None,
    roots: str | None,
    timeout: float,
) -> HttpAnswer:
    """Ask *url*, over the Unix socket *unix* when one is given, and return the answer whatever its status.

    ``https`` trusts the PEM certificates *roots* alone, or this guest's own without them. It follows no redirect
    and reads no proxy variable. *timeout* bounds the connect and each read.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"no http or https URL: {url!r}")
    connection: HTTPConnection
    if unix is not None:
        connection = _UnixConnection(parts.netloc, unix, timeout)
    elif parts.scheme == "https":
        context = ssl.create_default_context(cadata=roots)
        connection = HTTPSConnection(parts.netloc, timeout=timeout, context=context)
    else:
        connection = HTTPConnection(parts.netloc, timeout=timeout)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    try:
        connection.request(method, target, body=body, headers=headers)
        answer = connection.getresponse()
        return {
            "status": answer.status,
            "headers": {name.lower(): value for name, value in answer.getheaders()},
            "body": answer.read(),
        }
    except TimeoutError:
        raise
    except (OSError, HTTPException) as error:
        # A builtin: the host cannot rebuild ssl's, socket's and http's own exceptions.
        code = error.errno if isinstance(error, OSError) and error.errno else errno.EPROTO
        why = (error.strerror if isinstance(error, OSError) else None) or str(error) or type(error).__name__
        raise ConnectionError(code, why) from error
    finally:
        connection.close()

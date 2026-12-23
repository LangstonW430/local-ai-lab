"""Streaming HTTP with one hard deadline. Stdlib only.

The deadline covers the whole request. A watchdog thread shuts the socket down when it
passes, so a server that stalls (or trickles bytes) cannot hold a run open.

Connecting is done before the caller's clock starts: on Windows `localhost` can spend
seconds on ::1 before trying 127.0.0.1, which would otherwise inflate time to first token.
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from lab.core.types import ClientError, ClientTimeout

MAX_LINE = 4 * 1024 * 1024
MAX_BODY = 32 * 1024 * 1024
CONNECT_TIMEOUT_S = 10.0
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class Exchange:
    def __init__(self) -> None:
        self.expired = threading.Event()
        self.started = 0.0
        self.status = 0
        self.response: http.client.HTTPResponse | None = None

    def fail(self, what: str, cause: BaseException | None = None) -> Exception:
        # The socket's own timeout is the deadline too, and can fire just before the watchdog.
        if self.expired.is_set() or isinstance(cause, TimeoutError):
            return ClientTimeout("model call passed its deadline")
        return ClientError(what)

    def read_body(self) -> bytes:
        try:
            body = self.response.read(MAX_BODY)
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as exc:
            raise self.fail(f"connection lost: {exc!r}", exc) from None
        if self.expired.is_set():
            raise ClientTimeout("model call passed its deadline")
        return body

    def events(self) -> Iterator[str]:
        """Payloads of server-sent `data:` (and llama.cpp `error:`) lines."""
        total = 0
        while True:
            try:
                line = self.response.readline(MAX_LINE)
            except (OSError, http.client.HTTPException, ValueError, AttributeError) as exc:
                raise self.fail(f"connection lost mid-stream: {exc!r}", exc) from None
            if self.expired.is_set():
                raise ClientTimeout("model call passed its deadline")
            if not line:
                return
            total += len(line)
            if total > MAX_BODY:
                raise ClientError("response stream is implausibly large")
            text = line.decode("utf-8", errors="replace").strip()
            if text.startswith("data:"):
                yield text[5:].strip()
            elif text.startswith("error:"):
                yield json.dumps({"error": text[6:].strip()})


@contextmanager
def exchange(
    method: str,
    url: str,
    *,
    timeout_s: float,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    on_send: Callable[[], None] | None = None,
) -> Iterator[Exchange]:
    """on_send is called just before the request is written: from then on the server may act on it."""
    if timeout_s <= 0:
        raise ClientTimeout("no time left for a model call")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ClientError(f"not an http(s) URL: {url!r}")
    cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = cls(parts.hostname, parts.port, timeout=min(CONNECT_TIMEOUT_S, timeout_s))
    ex = Exchange()
    deadline = time.monotonic() + timeout_s
    timer = None
    try:
        try:
            conn.connect()
        except OSError as exc:
            raise ClientError(f"cannot connect to {parts.netloc}: {exc}") from None
        sock = conn.sock
        remaining = max(0.001, deadline - time.monotonic())
        sock.settimeout(remaining)

        def kill() -> None:
            ex.expired.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = threading.Timer(remaining, kill)
        timer.daemon = True
        timer.start()
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        ex.started = time.monotonic()
        if on_send is not None:
            on_send()
        try:
            conn.request(method, path, body=body, headers={**(headers or {}), "Connection": "close"})
            ex.response = conn.getresponse()
        except TimeoutError:
            raise ClientTimeout("model call passed its deadline") from None
        except (OSError, http.client.HTTPException) as exc:
            raise ex.fail(f"request to {parts.netloc} failed: {exc!r}") from None
        ex.status = ex.response.status
        yield ex
    finally:
        if timer is not None:
            timer.cancel()
        if ex.response is not None:
            ex.response.close()
        conn.close()


def warn_if_unencrypted(url: str) -> None:
    """Prompts and replies cross the network in the clear over http to another machine."""
    parts = urlsplit(url)
    if parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS:
        print(f"warning: {parts.hostname} is not this machine and http is not encrypted", file=sys.stderr)


def get_json(url: str, timeout_s: float = 10.0) -> tuple[int, Any]:
    """(status, parsed JSON or None). Raises ClientError if the server cannot be reached."""
    try:
        with exchange("GET", url, timeout_s=timeout_s) as ex:
            raw = ex.read_body()
            status = ex.status
    except ClientTimeout:
        raise ClientError(f"no answer from {url} within {timeout_s:.0f}s") from None
    try:
        return status, json.loads(raw)
    except (ValueError, RecursionError):
        return status, None

"""Connect quickly to a server that has addresses which do not answer.

Python tries one address after the other, each for the whole time allowed. Where
IPv6 is announced but does not work, that takes minutes. So, like web browsers,
this starts on the next address after a moment, and the first to answer is used.
"""

import contextlib
import errno
import http.client
import selectors
import socket
import time
import urllib.request
from itertools import chain, zip_longest

HEAD_START = 0.25  # seconds for an address before the next one is tried too
_STARTED = {0, errno.EINPROGRESS, errno.EWOULDBLOCK, getattr(errno, "WSAEWOULDBLOCK", 0)}


class HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_Connection, request, context=self._context)


class _Connection(http.client.HTTPSConnection):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self._create_connection = connect  # http.client calls it for the plain connection


def connect(
    address: tuple[str, int], timeout: float, source_address: None = None
) -> socket.socket:
    """Like socket.create_connection, but the time is for all addresses together."""
    waiting = _alternate(socket.getaddrinfo(*address, type=socket.SOCK_STREAM))
    now = time.monotonic()
    deadline, next_start = now + timeout, now
    problem: OSError = OSError("the server has no address")
    with selectors.DefaultSelector() as trying:
        try:
            while waiting or trying.get_map():
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError("timed out")
                if waiting and now >= next_start:
                    try:
                        trying.register(_start(waiting.pop(0)), selectors.EVENT_WRITE)
                        next_start = now + HEAD_START
                    except OSError as error:
                        problem = error
                    continue
                until = min(deadline, next_start) if waiting else deadline
                for key, _ in trying.select(until - now):
                    attempt = key.fileobj
                    trying.unregister(attempt)
                    code = attempt.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if code == 0:
                        attempt.settimeout(timeout)
                        return attempt
                    attempt.close()
                    problem = OSError(code, errno.errorcode.get(code, "connection failed"))
                    next_start = now  # no need to wait for that one
            raise problem
        finally:
            for key in list(trying.get_map().values()):
                with contextlib.suppress(OSError):
                    key.fileobj.close()


def _start(found: tuple) -> socket.socket:
    family, kind, protocol, _, address = found
    attempt = socket.socket(family, kind, protocol)
    try:
        attempt.setblocking(False)
        code = attempt.connect_ex(address)
        if code not in _STARTED:
            raise OSError(code, errno.errorcode.get(code, "connection failed"))
    except OSError:
        attempt.close()
        raise
    return attempt


def _alternate(found: list[tuple]) -> list[tuple]:
    """The same addresses, taking IPv6 and IPv4 in turn."""
    first = [one for one in found if one[0] == found[0][0]]
    others = [one for one in found if one[0] != found[0][0]]
    return [one for one in chain(*zip_longest(first, others)) if one]

"""Connecting to a server of which some addresses do not answer."""

import http.client
import selectors
import socket
import time
import urllib.request

import pytest

from hfpredictor.data import connect as module
from hfpredictor.data.connect import connect

STREAM = socket.SOCK_STREAM


@pytest.fixture
def server():
    with socket.create_server(("127.0.0.1", 0)) as listening:
        yield listening.getsockname()


@pytest.fixture
def closed():
    """An address that refuses."""
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        yield unused.getsockname()


@pytest.fixture
def silent(monkeypatch):
    """Addresses that never answer, whatever this computer's network is like."""
    opened = []

    class Silent(socket.socket):
        def connect_ex(self, address):
            opened.append(self)
            if address[0].startswith("2001:db8:"):
                return 0  # started, and the selector below never reports it
            return super().connect_ex(address)

    class Selector(selectors.SelectSelector):
        def select(self, timeout=None):
            dead = [k.fileobj for k in self.get_map().values() if k.fileobj.family != socket.AF_INET]
            keys = [self.unregister(one) for one in dead]
            try:
                if not self.get_map():
                    time.sleep(max(0, timeout))  # Windows cannot wait for nothing
                    return []
                return super().select(timeout)
            finally:
                for key in keys:
                    self.register(key.fileobj, key.events)

    monkeypatch.setattr(module.socket, "socket", Silent)
    monkeypatch.setattr(module.selectors, "DefaultSelector", Selector)
    return opened


def resolve(monkeypatch, *addresses):
    found = [
        (socket.AF_INET6 if ":" in one[0] else socket.AF_INET, STREAM, 6, "", one)
        for one in addresses
    ]
    monkeypatch.setattr(module.socket, "getaddrinfo", lambda *_, **__: found)


DEAD = [(f"2001:db8::{n}", 443, 0, 0) for n in range(1, 9)]


def test_dead_ipv6_addresses_cost_only_a_moment(monkeypatch, silent, server):
    resolve(monkeypatch, *DEAD, server)
    begun = time.monotonic()
    with connect(("example.org", 443), 15) as found:
        assert time.monotonic() - begun < 2
        assert found.getpeername() == server and found.gettimeout() == 15
        others = [one for one in silent if one is not found]
        assert others and all(one.fileno() == -1 for one in others)  # closed


def test_when_nothing_answers_the_time_is_for_all_together(monkeypatch, silent):
    resolve(monkeypatch, *DEAD)
    begun = time.monotonic()
    with pytest.raises(TimeoutError):
        connect(("example.org", 443), 0.6)
    assert 0.5 < time.monotonic() - begun < 2
    assert silent and all(one.fileno() == -1 for one in silent)


def test_after_a_refusal_the_next_is_used(monkeypatch, closed, server):
    resolve(monkeypatch, closed, server)
    with connect(("example.org", 443), 10) as found:
        assert found.getpeername() == server


def test_if_all_refuse_the_reason_is_told(monkeypatch, closed):
    resolve(monkeypatch, closed)
    with pytest.raises(OSError, match="REFUSED"):
        connect(("example.org", 443), 10)


def test_ipv6_stays_first_but_takes_turns(monkeypatch):
    six, four = socket.AF_INET6, socket.AF_INET
    assert module._alternate([(six, 1), (six, 2), (six, 3), (four, 4)]) == [
        (six, 1), (four, 4), (six, 2), (six, 3)
    ]  # fmt: skip


def test_downloads_connect_this_way(monkeypatch):
    def called(address, timeout, source=None):
        raise OSError(f"asked for {address} within {timeout}")

    monkeypatch.setattr(module, "connect", called)
    monkeypatch.setattr(urllib.request, "getproxies", dict)
    from hfpredictor.data.download import download

    with pytest.raises(OSError, match=r"asked for \('example.org', 443\) within 15"):
        download("https://example.org/")
    assert issubclass(module._Connection, http.client.HTTPSConnection)  # certificates are checked

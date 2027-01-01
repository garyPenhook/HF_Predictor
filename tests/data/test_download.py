"""Failures of a download, without the network."""

import http.client

import pytest

from hfpredictor.data import download as module


class Reply:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        pass

    def read(self, limit):
        if self.content is None:
            raise http.client.IncompleteRead(b"half")
        return self.content[:limit]


def answer(monkeypatch, content):
    asked = []

    def answered(self, request, **options):
        asked.append(request)
        return Reply(content)

    monkeypatch.setattr(module.urllib.request.OpenerDirector, "open", answered)
    return asked


def test_a_broken_connection_is_an_oserror(monkeypatch):
    answer(monkeypatch, None)
    with pytest.raises(OSError, match="IncompleteRead"):
        module.download("https://example.org/")


def test_size_limit(monkeypatch):
    answer(monkeypatch, b"12345")
    assert module.download("https://example.org/", max_bytes=5) == b"12345"
    with pytest.raises(ValueError):
        module.download("https://example.org/", max_bytes=4)


def test_the_request(monkeypatch):
    asked = answer(monkeypatch, b"1")
    module.download("https://example.org/", last_bytes=10)
    assert asked[0].headers == {"User-agent": module.USER_AGENT, "Range": "bytes=-10"}

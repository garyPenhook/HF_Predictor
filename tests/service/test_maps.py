import threading
import time

from hfpredictor.engine.runner import EngineCancelled
from hfpredictor.service.batch import LatestBatch
from hfpredictor.service.map_store import MapStore


def wait_for(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_only_the_newest_set_is_answered():
    answers, stopped = [], []

    def work(request, cancel):
        if cancel.wait(30 if request < 0 else 0.01):
            stopped.append(request)
            raise EngineCancelled("cancelled")
        return request

    batch = LatestBatch(work, answers.append, 3)
    batch.submit([-1] * 24)
    time.sleep(0.05)
    number = batch.submit(range(24))
    wait_for(lambda: len(answers) == 24)
    batch.close()
    assert sorted(a.result for a in answers) == list(range(24))
    assert {a.number for a in answers} == {number}
    assert len(stopped) == 3  # the waiting ones never started


def test_requests_start_in_order():
    started = []
    batch = LatestBatch(lambda request, cancel: started.append(request), lambda answer: None, 1)
    batch.submit([14, 15, 16, 0])
    wait_for(lambda: len(started) == 4)
    batch.close()
    assert started == [14, 15, 16, 0]


def test_close_waits_for_running_work():
    running = threading.Semaphore(0)
    ended = []

    def work(request, cancel):
        running.release()
        cancel.wait(30)
        time.sleep(0.05)
        ended.append(request)
        raise EngineCancelled("cancelled")

    batch = LatestBatch(work, lambda answer: None, 2)
    batch.submit(range(10))
    running.acquire()
    running.acquire()
    batch.close()
    assert len(ended) == 2


def test_store_returns_what_was_put(tmp_path):
    store = MapStore(tmp_path / "maps")
    assert store.get("a") is None
    store.put("a", "text\n" * 1000)
    assert store.get("a") == "text\n" * 1000
    (tmp_path / "maps" / "a.map").write_bytes(b"damaged")
    assert store.get("a") is None


def test_store_keeps_the_recently_used(tmp_path):
    store = MapStore(tmp_path, limit_bytes=250)
    for key in "abc":
        (tmp_path / f"{key}.map").write_bytes(b"x" * 100)
    import os

    for age, key in enumerate("cba"):
        os.utime(tmp_path / f"{key}.map", (1000 - age, 1000 - age))
    store.tidy()
    assert {p.name for p in tmp_path.iterdir()} == {"b.map", "c.map"}


def test_store_that_cannot_write_is_harmless(tmp_path):
    (tmp_path / "file").write_text("")
    store = MapStore(tmp_path / "file" / "maps")
    store.put("a", "text")
    store.tidy()
    assert store.get("a") is None

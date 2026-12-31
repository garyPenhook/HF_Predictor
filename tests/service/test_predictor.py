import threading
import time

from hfpredictor.engine.runner import EngineCancelled
from hfpredictor.service.predictor import LatestOnly


def slow(request, cancel):
    if cancel.wait(request):
        raise EngineCancelled("cancelled")
    return request


def wait_for(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_only_the_newest_request_is_answered():
    answers = []
    service = LatestOnly(slow, answers.append)
    for _ in range(20):
        service.submit(30)
    number = service.submit(0.01)
    wait_for(lambda: answers)
    service.close()
    assert [(a.number, a.result) for a in answers] == [(number, 0.01)]


def test_errors_are_delivered_and_work_goes_on():
    def work(request, cancel):
        return 1 / request

    answers = []
    service = LatestOnly(work, answers.append)
    service.submit(0)
    wait_for(lambda: len(answers) == 1)
    service.submit(2)
    wait_for(lambda: len(answers) == 2)
    service.close()
    assert isinstance(answers[0].error, ZeroDivisionError)
    assert answers[1].result == 0.5


def test_close_cancels_and_waits():
    ended = threading.Event()

    def work(request, cancel):
        cancel.wait(30)
        time.sleep(0.1)  # the engine takes a moment to stop
        ended.set()
        raise EngineCancelled("cancelled")

    answers = []
    service = LatestOnly(work, answers.append)
    service.submit(1)
    time.sleep(0.05)
    service.close()
    assert ended.is_set()
    assert answers == []

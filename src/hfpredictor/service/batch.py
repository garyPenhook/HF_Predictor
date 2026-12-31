"""Work on many requests at once, but only for the newest set."""

import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Generic, TypeVar

from hfpredictor.engine.runner import EngineCancelled
from hfpredictor.service.predictor import Answer

Request = TypeVar("Request")
Result = TypeVar("Result")


class LatestBatch(Generic[Request, Result]):
    """Runs a set of requests in order, several at a time.

    A new set cancels the one before. As with LatestOnly, `deliver` is called
    from background threads and the receiver must compare `Answer.number`.
    """

    def __init__(
        self,
        work: Callable[[Request, threading.Event], Result],
        deliver: Callable[[Answer[Result]], None],
        workers: int,
    ):
        self._work = work
        self._deliver = deliver
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="map")
        self._cancel = threading.Event()
        self.number = 0

    def submit(self, requests: Iterable[Request]) -> int:
        self.cancel()
        for request in requests:
            self._pool.submit(self._run, self.number, request, self._cancel)
        return self.number

    def cancel(self) -> None:
        self._cancel.set()
        self._cancel = threading.Event()
        self.number += 1

    def close(self) -> None:
        """Stop, and wait until every engine has ended."""
        self.cancel()
        self._pool.shutdown(wait=True, cancel_futures=True)

    def _run(self, number: int, request: Request, cancel: threading.Event) -> None:
        if cancel.is_set():
            return
        try:
            answer = Answer(number, result=self._work(request, cancel))
        except EngineCancelled:
            return
        except Exception as error:  # shown to the user; must not vanish in the thread
            answer = Answer(number, error=error)
        if not cancel.is_set():
            self._deliver(answer)

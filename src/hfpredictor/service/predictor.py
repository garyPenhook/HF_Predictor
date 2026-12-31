"""Work on the newest request only."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Generic, TypeVar

from hfpredictor.engine.runner import EngineCancelled

Request = TypeVar("Request")
Result = TypeVar("Result")


@dataclass(frozen=True)
class Answer(Generic[Result]):
    """Either a result or an error, with the number of the request."""

    number: int
    result: Result | None = None
    error: Exception | None = None


class LatestOnly(Generic[Request, Result]):
    """Runs one request at a time. A new request cancels the one before.

    `deliver` is called from the background thread. It may still be called for
    a request that was replaced a moment earlier, so the receiver must compare
    `Answer.number` with `number`.
    """

    def __init__(
        self,
        work: Callable[[Request, threading.Event], Result],
        deliver: Callable[[Answer[Result]], None],
    ):
        self._work = work
        self._deliver = deliver
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="prediction")
        self._cancel = threading.Event()
        self.number = 0

    def submit(self, request: Request) -> int:
        self.cancel()
        self._pool.submit(self._run, self.number, request, self._cancel)
        return self.number

    def cancel(self) -> None:
        """Stop the current request. Its answer, if any, is now out of date."""
        self._cancel.set()
        self._cancel = threading.Event()
        self.number += 1

    def close(self) -> None:
        """Stop, and wait until the engine has ended."""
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

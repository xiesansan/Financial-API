"""Bounded, process-local response cache. Never hold a lock across network I/O."""
from collections import OrderedDict
from concurrent.futures import Future
from copy import deepcopy
from threading import Lock
from time import monotonic


class RequestCache:
    def __init__(self, capacity=128):
        self.capacity = capacity
        self._lock = Lock()
        self._values = OrderedDict()
        self._pending = {}
        self.hits = 0
        self.joined = 0

    def load(self, key, ttl, request):
        with self._lock:
            started = monotonic()
            cached = self._values.get(key)
            if cached is not None and started < cached[0]:
                self._values.move_to_end(key)
                self.hits += 1
                return deepcopy(cached[1])
            future = self._pending.get(key)
            leader = future is None
            if leader:
                future = self._pending[key] = Future()
            else:
                self.joined += 1
        if not leader:
            return deepcopy(future.result())
        try:
            result = request()
            with self._lock:
                if ttl > 0:
                    self._values[key] = (started + ttl, deepcopy(result))
                    self._values.move_to_end(key)
                    while len(self._values) > self.capacity:
                        self._values.popitem(last=False)
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self._lock:
                self._pending.pop(key, None)

    def stats(self):
        with self._lock:
            return {"hits": self.hits, "joined": self.joined}

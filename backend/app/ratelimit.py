import threading
import time
from collections import OrderedDict, deque


class RateLimiter:
    """Sliding window limiter kept in memory. It works for one process only.
    Behind several workers or servers, move this to Redis or the reverse proxy.

    The number of tracked keys is bounded so one-off identifiers (for example
    random email addresses in failed login attempts) cannot grow memory without
    limit. Least-recently-used keys are evicted when the cap is reached.
    """

    def __init__(self, max_keys: int = 20_000) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be positive")
        self._hits: OrderedDict[str, tuple[deque[float], float]] = OrderedDict()
        self._lock = threading.Lock()
        self._max_keys = max_keys

    @property
    def key_count(self) -> int:
        with self._lock:
            return len(self._hits)

    def _prune_expired(self, now: float) -> None:
        for key in list(self._hits):
            hits, window = self._hits[key]
            while hits and now - hits[0] >= window:
                hits.popleft()
            if not hits:
                del self._hits[key]

    def allow(self, key: str, limit: int, window: float, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        with self._lock:
            entry = self._hits.get(key)
            if entry is None:
                hits: deque[float] = deque()
            else:
                hits, _ = entry
                self._hits.move_to_end(key)
            while hits and t - hits[0] >= window:
                hits.popleft()
            if len(hits) >= limit:
                self._hits[key] = (hits, window)
                self._hits.move_to_end(key)
                return False
            hits.append(t)
            self._hits[key] = (hits, window)
            self._hits.move_to_end(key)
            if len(self._hits) > self._max_keys:
                self._prune_expired(t)
                while len(self._hits) > self._max_keys:
                    self._hits.popitem(last=False)
            return True

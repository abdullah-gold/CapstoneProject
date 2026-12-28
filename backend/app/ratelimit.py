import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """Sliding window limiter kept in memory. It works for one process only.
    Behind several workers or servers, move this to Redis or the reverse proxy."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            while q and t - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            if len(self._hits) > 20000:
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return True

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import Request


def get_client_ip(request: Request) -> str:
    """Return the client IP, preferring proxy-verified headers over spoofable ones."""
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by client IP with bounded memory."""

    def __init__(
        self,
        max_requests: int = 20,
        window_seconds: float = 60.0,
        max_tracked_keys: int = 10_000,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests <= 0:
            raise ValueError("max_requests must be positive.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        if max_tracked_keys <= 0:
            raise ValueError("max_tracked_keys must be positive.")

        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_tracked_keys = max_tracked_keys
        self._clock = clock_fn
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        """Record a request if under quota and return (allowed, retry_after_seconds)."""
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            timestamps = self._hits.get(key)
            if timestamps is None:
                if len(self._hits) >= self.max_tracked_keys:
                    self._hits.popitem(last=False)
                timestamps = deque()
                self._hits[key] = timestamps
            else:
                self._hits.move_to_end(key)

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (now - timestamps[0])))
                return False, retry_after

            timestamps.append(now)
            return True, 0

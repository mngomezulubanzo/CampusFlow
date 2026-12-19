import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import settings

_hits: dict[str, deque] = defaultdict(deque)


def reset_rate_limits() -> None:
    _hits.clear()


def auth_rate_limit(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    key = f"{client}:{request.url.path}"
    now = time.monotonic()
    window = settings.auth_rate_window_seconds
    hits = _hits[key]
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= settings.auth_rate_limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, try again shortly")
    hits.append(now)

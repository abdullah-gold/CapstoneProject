"""Small shared HTTP primitives for ingestion sources."""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: dict[str, str]


Transport = Callable[[str, float], HttpResponse]


def default_get_transport(url: str, timeout: float) -> HttpResponse:
    request = urllib.request.Request(
        url,
        headers={"Accept": "*/*", "User-Agent": "cryptoverse-research/0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return HttpResponse(int(response.status), response.read(), headers)
    except urllib.error.HTTPError as exc:
        headers = {key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])}
        return HttpResponse(int(exc.code), exc.read(), headers)

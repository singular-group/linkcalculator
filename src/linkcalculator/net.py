"""HTTP helpers with retries."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

from . import __version__

USER_AGENT = f"linkcalculator/{__version__}"


class ProviderError(RuntimeError):
    pass


def http_get(url: str, timeout: float = 60, retries: int = 3, headers: dict | None = None) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
        time.sleep(1.5 * (attempt + 1))
    raise ProviderError(f"GET failed ({last}): {url}")


def http_get_range(url: str, start: int, length: int) -> bytes:
    data = http_get(url, headers={"Range": f"bytes={start}-{start + length - 1}"})
    if len(data) != length:
        raise ProviderError(f"Rango incompleto ({len(data)}/{length} bytes) en {url}")
    return data

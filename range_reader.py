"""Stream exact byte ranges from a validated GitHub release asset."""
from urllib.parse import urljoin, urlsplit

import requests

DOWNLOAD_HOSTS = frozenset({"github.com", "release-assets.githubusercontent.com",
                            "objects.githubusercontent.com", "github-releases.githubusercontent.com"})


class RangeUnsupported(ValueError):
    """The server ignored Range and offered the whole asset."""


class _RangeSession(requests.Session):
    def get_redirect_target(self, response):
        # Even with allow_redirects=False, requests normally consumes redirect bodies
        # to prepare Response.next. We check Location and close each response ourselves.
        return None


def _checked_url(base, location):
    try:
        url = urljoin(base, location)
        parsed = urlsplit(url)
    except ValueError:
        raise ValueError("Invalid GitHub download URL.") from None
    if (parsed.scheme != "https" or parsed.netloc not in DOWNLOAD_HOSTS
            or "\\" in location or any(ord(c) <= 32 for c in location)):
        raise ValueError("Unexpected GitHub download URL.")
    return url


def _body(response, interval, length):
    if response.status_code == 200:
        raise RangeUnsupported("Server ignored the byte range.")
    if response.status_code != 206:
        raise ValueError("Expected a partial download.")
    headers = response.headers
    if (headers.get("Content-Range") != interval
            or headers.get("Content-Length", str(length)) != str(length)
            or headers.get("Content-Encoding", "identity").lower() != "identity"):
        raise ValueError("Unexpected byte range headers.")

    remaining = length
    for chunk in response.iter_content(min(length, 256 * 1024)):
        remaining -= len(chunk)
        if remaining < 0:
            raise ValueError("Oversized byte range.")
        yield chunk
    if remaining:
        raise ValueError("Incomplete byte range.")


class RangeReader:
    def __init__(self, release):
        self._origin = self._url = _checked_url("", release.url)
        self._size = release.size
        self._session = _RangeSession()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._session.close()

    def chunks(self, offset, length):
        if (type(offset) is not int or type(length) is not int
                or offset < 0 or length <= 0 or offset + length > self._size):
            raise ValueError("Invalid release byte range.")
        span = f"{offset}-{offset + length - 1}"
        headers = {"User-Agent": "MahjongCopilot-portable", "Accept-Encoding": "identity",
                   "Range": f"bytes={span}"}
        url = self._url
        redirects = 0
        try:
            while True:
                with self._session.get(url, headers=headers, stream=True, timeout=(10, 60),
                                       allow_redirects=False) as response:
                    if response.is_redirect:
                        redirects += 1
                        if redirects > 3:
                            raise ValueError("Too many redirects.")
                        url = _checked_url(url, response.headers["Location"])
                        continue
                    # A cached signed URL can expire. Refresh it once, before reading.
                    if self._url != self._origin and response.status_code in (401, 403, 618):
                        self._url = url = self._origin
                        continue
                    yield from _body(response, f"bytes {span}/{self._size}", length)
                    self._url = url
                    return
        except requests.RequestException:
            # requests errors can include signed URLs or proxy credentials.
            raise requests.RequestException("GitHub range request failed.") from None

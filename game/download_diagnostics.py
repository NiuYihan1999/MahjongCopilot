"""Passive HTTP diagnostics for the game page."""
import re
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary


def _http_host(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme in ("http", "https") and host and re.fullmatch(r"[a-z0-9_.:-]+", host):
        return host
    return None


def _milliseconds(value):
    return f"{value:.0f}ms" if value >= 0 else "unknown"


def attach_download_diagnostics(page, logger):
    """Attach once before navigation. Only read metadata provided by page events."""
    # Match concurrent requests, even for identical URLs, without retaining them.
    statuses = WeakKeyDictionary()

    def on_response(response):
        statuses[response.request] = response.status

    def report(request, failed=False):
        status = statuses.pop(request, None)
        timing = request.timing
        # Playwright reports offsets from request start in ms, or -1 if unavailable.
        elapsed = timing.get("responseEnd", -1)
        if failed:
            event = "Network failure"
        elif status is not None and status >= 400:
            event = "HTTP error"
        elif elapsed >= 2000:
            event = "Slow download"
        else:
            return

        host = _http_host(request.url)
        if host:
            logger.warning(
                "%s host=%s status=%s first_byte=%s total=%s",
                event, host, status if status is not None else "unknown",
                _milliseconds(timing.get("responseStart", -1)), _milliseconds(elapsed),
            )

    page.on("response", on_response)
    page.on("requestfinished", report)
    page.on("requestfailed", lambda request: report(request, failed=True))

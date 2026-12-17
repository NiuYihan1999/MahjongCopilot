import logging
import unittest
from types import SimpleNamespace

from game.download_diagnostics import attach_download_diagnostics


class Request:
    def __init__(self, elapsed=-1, first_byte=-1, url="https://cdn.example/game"):
        self.url = url
        self.timing = {"responseEnd": elapsed, "responseStart": first_byte}
        self.failure = "Private network details"


class DownloadDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.events = {}
        self.logger = logging.getLogger(__name__)
        attach_download_diagnostics(SimpleNamespace(on=self.events.__setitem__), self.logger)

    def respond(self, request, status):
        self.events["response"](SimpleNamespace(request=request, status=status))

    def test_slow_threshold_and_redaction(self):
        url = "https://user:password@CDN.example:8080/private?token=secret#fragment"
        with self.assertLogs(self.logger) as logs:
            for elapsed in (1999.9, 2000):
                request = Request(elapsed, 120, url)
                self.respond(request, 200)
                self.events["requestfinished"](request)
        self.assertEqual([record.getMessage() for record in logs.records], [
            "Slow download host=cdn.example status=200 first_byte=120ms total=2000ms"
        ])

    def test_concurrent_same_url_and_slow_error_reported_once(self):
        first = Request(20)
        second = Request(2500)
        self.respond(first, 404)
        self.respond(second, 503)
        with self.assertLogs(self.logger) as logs:
            self.events["requestfinished"](second)
            self.events["requestfinished"](first)
        self.assertEqual([record.getMessage() for record in logs.records], [
            "HTTP error host=cdn.example status=503 first_byte=unknown total=2500ms",
            "HTTP error host=cdn.example status=404 first_byte=unknown total=20ms",
        ])

    def test_network_failure_before_and_after_headers(self):
        early = Request(url="http://cdn.example/private")
        late = Request(420, 80)
        self.respond(late, 200)
        with self.assertLogs(self.logger) as logs:
            self.events["requestfailed"](early)
            self.events["requestfailed"](late)
        self.assertEqual([record.getMessage() for record in logs.records], [
            "Network failure host=cdn.example status=unknown first_byte=unknown total=unknown",
            "Network failure host=cdn.example status=200 first_byte=80ms total=420ms",
        ])

    def test_ignored_events(self):
        with self.assertNoLogs(self.logger):
            for url in ("data:,private", "file:///private", "https://[bad", "https://"):
                request = Request(3000, url=url)
                self.respond(request, 500)
                self.events["requestfinished"](request)
                self.events["requestfailed"](request)
            redirect = Request()
            self.respond(redirect, 302)
            self.events["requestfinished"](redirect)

"""Exercise real requests sessions with the network transport mocked out."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests

from range_reader import RangeReader, RangeUnsupported

ORIGIN = "https://github.com/owner/repo/releases/download/v1.0.0/app.zip"
SIGNED = "https://release-assets.githubusercontent.com/file?sig=secret"
RELEASE = SimpleNamespace(url=ORIGIN, size=10)


def response(status=206, chunks=(), **headers):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers)
    result.raw = Mock(_original_response=None)
    result.raw.stream.return_value = chunks
    return result


class RangeReaderTest(unittest.TestCase):
    def setUp(self):
        self.send = self.enterContext(patch("requests.adapters.HTTPAdapter.send"))
        self.reader = self.enterContext(RangeReader(RELEASE))

    def test_redirects_preserve_range_and_reuse_signed_url(self):
        redirect = response(302, Location=SIGNED)
        self.send.side_effect = [
            redirect,
            response(206, [b"ab", b"c"], **{"Content-Range": "bytes 0-2/10",
                                            "Content-Length": "3", "Content-Encoding": "Identity"}),
            response(206, [b"z"], **{"content-range": "bytes 9-9/10"}),
        ]
        self.assertEqual(list(self.reader.chunks(0, 3)), [b"ab", b"c"])
        self.assertEqual(list(self.reader.chunks(9, 1)), [b"z"])
        redirect.raw.stream.assert_not_called()
        redirect.raw.close.assert_called_once()
        calls = self.send.call_args_list
        self.assertEqual([c.args[0].url for c in calls], [ORIGIN, SIGNED, SIGNED])
        self.assertEqual([c.args[0].headers["Range"] for c in calls],
                         ["bytes=0-2", "bytes=0-2", "bytes=9-9"])
        for call in calls:
            self.assertEqual(call.args[0].headers["Accept-Encoding"], "identity")
            self.assertTrue(call.kwargs["stream"])
            self.assertTrue(call.kwargs["verify"])
            self.assertTrue(call.kwargs["timeout"])

    def test_invalid_ranges_never_send(self):
        for args in [(-1, 1), (0, 0), (0, -1), (10, 1), (9, 2), (0, 1.0), (True, 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                list(self.reader.chunks(*args))
        self.send.assert_not_called()

    def test_check_origin_and_every_redirect(self):
        for url in ("http://github.com/a", "https://github.com.invalid/a", "//example.org/a",
                    "https://user@github.com/a", "https://github.com:444/a", "https://[bad"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    RangeReader(SimpleNamespace(url=url, size=10))
                self.send.reset_mock()
                self.send.side_effect = [response(307, Location="/next"), response(302, Location=url)]
                with self.assertRaises(ValueError):
                    list(self.reader.chunks(0, 3))
                self.assertEqual(self.send.call_count, 2)

    def test_redirect_limit(self):
        self.send.side_effect = [response(302, Location=ORIGIN) for _ in range(4)]
        with self.assertRaises(ValueError):
            list(self.reader.chunks(0, 1))
        self.assertEqual(self.send.call_count, 4)

    def test_ignored_range_closed_without_reading(self):
        full = response(200)
        self.send.return_value = full
        with self.assertRaises(RangeUnsupported):
            list(self.reader.chunks(0, 3))
        full.raw.stream.assert_not_called()
        full.raw.read.assert_not_called()
        full.raw.close.assert_called_once()
        self.send.assert_called_once()

    def test_invalid_headers_rejected_before_reading(self):
        valid = {"Content-Range": "bytes 1-3/10"}
        for reply in [response(416), response(206),
                      response(**{"Content-Range": "bytes 0-2/10"}),
                      response(**{"Content-Range": "bytes 1-3/*"}),
                      response(**{"Content-Range": "bytes 1-3/11"}),
                      response(**valid, **{"Content-Length": "4"}),
                      response(**valid, **{"Content-Encoding": "gzip"})]:
            with self.assertRaises(ValueError) as error:
                self.send.return_value = reply
                list(self.reader.chunks(1, 3))
            self.assertNotIsInstance(error.exception, RangeUnsupported)
            reply.raw.stream.assert_not_called()
            reply.raw.close.assert_called_once()

    def test_wrong_body_length(self):
        for body in ([b"ab"], [b"ab", b"cd"]):
            self.send.return_value = response(206, body, **{"Content-Range": "bytes 1-3/10"})
            chunks = self.reader.chunks(1, 3)
            self.assertEqual(next(chunks), b"ab")
            with self.assertRaises(ValueError):
                next(chunks)

    def test_refresh_expired_url_once(self):
        def part():
            return response(206, [b"a"], **{"Content-Range": "bytes 0-0/10"})

        fresh = SIGNED + "2"
        self.send.side_effect = [response(302, Location=SIGNED), part(), response(618),
                                 response(302, Location=fresh), part(), response(403),
                                 response(302, Location=SIGNED), response(403)]
        for _ in range(2):
            self.assertEqual(list(self.reader.chunks(0, 1)), [b"a"])
        with self.assertRaises(ValueError):
            list(self.reader.chunks(0, 1))
        self.assertEqual([c.args[0].url for c in self.send.call_args_list],
                         [ORIGIN, SIGNED, SIGNED, ORIGIN, fresh, fresh, ORIGIN, SIGNED])

    def test_no_retry_or_signed_url_in_stream_error(self):
        def interrupted():
            yield b"a"
            raise requests.ConnectionError(SIGNED)

        reply = response(206, interrupted(), **{"Content-Range": "bytes 1-3/10"})
        self.send.side_effect = [response(302, Location=SIGNED), reply]
        chunks = self.reader.chunks(1, 3)
        self.assertEqual(next(chunks), b"a")
        with self.assertRaises(requests.RequestException) as error:
            next(chunks)
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(self.send.call_count, 2)
        reply.raw.close.assert_called_once()

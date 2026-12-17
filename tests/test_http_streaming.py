"""Exercise the real proxy on loopback without installing a certificate."""
import asyncio
import unittest
from contextlib import closing
from http.client import HTTPConnection
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mitmproxy import addons, ctx, options
from mitmproxy.master import Master

from mitm import WSDataInterceptor


HOST = "127.0.0.1"


class HTTPStreamingTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        confdir = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(vars(ctx)))  # Master sets process-wide context.
        master = Master(options.Options(listen_host=HOST, listen_port=0, confdir=confdir))
        self.addAsyncCleanup(master.done)
        master.addons.add(*addons.default_addons(), WSDataInterceptor(stream_http=True))
        proxy = master.addons.get("proxyserver")
        self.addAsyncCleanup(proxy.servers.update, [])
        self.assertTrue(await proxy.setup_servers())
        await master.running()
        self.proxy_port = proxy.listen_addrs()[0][1]

    async def test_content_length(self):
        await self.check_stream(b"Content-Length: 11", b"hello", b" world")

    async def test_chunked(self):
        await self.check_stream(b"Transfer-Encoding: chunked",
                                b"5\r\nhello\r\n", b"6\r\n world\r\n0\r\n\r\n")

    async def check_stream(self, header, first, last):
        prefix_received = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def origin(reader, writer):
            try:
                await reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 200 OK\r\n" + header + b"\r\nConnection: close\r\n\r\n" + first)
                await writer.drain()
                # A buffering proxy cannot pass this gate before the client times out.
                await prefix_received.wait()
                writer.write(last)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        def download(port):
            with closing(HTTPConnection(HOST, self.proxy_port, timeout=5)) as client:
                client.request("GET", f"http://{HOST}:{port}/asset")
                with client.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    prefix = response.read(5)
                    self.assertEqual(prefix, b"hello")
                    loop.call_soon_threadsafe(prefix_received.set)
                    self.assertEqual(prefix + response.read(), b"hello world")

        async with await asyncio.start_server(origin, HOST, 0) as server:
            try:
                await asyncio.to_thread(download, server.sockets[0].getsockname()[1])
            finally:
                prefix_received.set()

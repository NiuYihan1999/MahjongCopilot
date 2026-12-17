"""Forward binary game events from one Playwright page to the bot thread."""
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

from common.utils import MAJSOUL_DOMAINS
from mitm import WSMessage, WsType


def _game_url(url, scheme):
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme != scheme or not host or parts.username is not None:
        return False
    if not all(host.split(".")):
        return False
    return any(host == domain or host.endswith("." + domain) for domain in MAJSOUL_DOMAINS)


def attach_game_events(page, messages):
    """Observe this page only. Never change, block or replay any network traffic."""
    def on_socket(socket):
        if not _game_url(page.url, "https") or not _game_url(socket.url, "wss"):
            return

        flow_id = uuid4().hex
        closed = False
        messages.put(WSMessage(flow_id, time(), type=WsType.START))

        def on_frame(data):
            if not closed and isinstance(data, bytes) and data and _game_url(page.url, "https"):
                messages.put(WSMessage(flow_id, time(), data))

        def on_close(_socket):
            nonlocal closed
            if closed:
                return
            closed = True
            messages.put(WSMessage(flow_id, time(), type=WsType.END))

        socket.on("framesent", on_frame)
        socket.on("framereceived", on_frame)
        socket.on("close", on_close)

    page.on("websocket", on_socket)

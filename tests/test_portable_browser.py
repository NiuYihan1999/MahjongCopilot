"""Offline checks for page-scoped Playwright events and the manager's routing."""
import importlib
import queue
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from common.log_helper import LOGGER
from common.utils import MAJSOUL_DOMAINS, MitmCertNotInstalled
from game.browser import GameBrowser
from game.browser_events import attach_game_events
from mitm import WSMessage, WsType

PAGE = "https://game.maj-soul.com/1/"
GATEWAY = "wss://gateway-1.maj-soul.com:443/gateway?token=private"
UPSTREAM = "http://127.0.0.1:8080"


class Emitter:
    def __init__(self, url):
        self.url = url
        self.events = {}

    def on(self, event, callback):
        self.events[event] = callback


class PageEventsTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("game.browser.initial_window", return_value="maximized"))
        self.messages = queue.SimpleQueue()
        self.page = Emitter(PAGE)
        attach_game_events(self.page, self.messages)

    def open_socket(self, url=GATEWAY):
        socket = Emitter(url)
        self.page.events["websocket"](socket)
        return socket

    def test_binary_frames_with_distinct_flow_ids(self):
        with self.assertNoLogs(LOGGER, level="DEBUG"):
            lobby, game = self.open_socket(), self.open_socket()
            lobby.events["framesent"](b"private")
            game.events["framereceived"]("private")
            game.events["framereceived"](b"response")
            lobby.events["close"](lobby)
            lobby.events["framesent"](b"late")
            lobby.events["close"](lobby)
            game.events["close"](game)
        a, b, sent, received, end_a, end_b = [self.messages.get_nowait() for _ in range(6)]
        self.assertTrue(self.messages.empty())
        self.assertNotEqual(a.flow_id, b.flow_id)
        for start, frame, end in [(a, sent, end_a), (b, received, end_b)]:
            self.assertEqual([start.type, frame.type, end.type], [WsType.START, WsType.MESSAGE, WsType.END])
            self.assertEqual({start.flow_id, frame.flow_id, end.flow_id}, {start.flow_id})
            self.assertNotIn("private", start.flow_id)
        self.assertEqual((sent.content, received.content), (b"private", b"response"))

    def test_exact_domain_boundaries_and_page_scope(self):
        for domain in MAJSOUL_DOMAINS:
            self.assertTrue(self.open_socket(f"wss://{domain}/").events)
            self.assertTrue(self.open_socket(f"wss://a.b.{domain.upper()}/").events)
        for url in ["wss://notmaj-soul.com/", "wss://maj-soul.com.invalid/",
                    "wss://other.test/?host=maj-soul.com", "wss://maj-soul.com@other.test/",
                    "wss://[bad", "ws://maj-soul.com/", "wss://a..maj-soul.com/"]:
            self.assertFalse(self.open_socket(url).events, url)
        socket = self.open_socket()
        self.page.url = "https://other.test/"
        self.assertFalse(self.open_socket().events)
        before = self.messages.qsize()
        socket.events["framesent"](b"unrelated")
        self.assertEqual(self.messages.qsize(), before)

    def test_idle_dispatch_and_abrupt_close_discard_pending_events(self):
        browser = GameBrowser(960, 540, portable_browser=True, download_diagnostics=False)
        page = Mock(url="about:blank")
        page.on.side_effect = self.page.on
        page.is_closed.return_value = False
        socket = Emitter(GATEWAY)
        self.page.events.clear()

        def navigate(url, **kwargs):
            page.url = url
            self.page.events["websocket"](socket)

        def pump(delay):
            self.assertLessEqual(delay, 20)
            socket.events["framesent"](b"frame")
            self.assertEqual(browser.get_message().type, WsType.START)
            self.assertEqual(browser.get_message().content, b"frame")
            socket.events["framereceived"](b"backlog")
            page.is_closed.return_value = True

        page.goto.side_effect = navigate
        page.wait_for_timeout.side_effect = pump
        context = Mock(pages=[page])
        with patch("game.browser.sync_playwright"), patch.object(browser, "_launch_context", return_value=context):
            browser._run_browser_and_action_queue(PAGE, None)
        page.wait_for_timeout.assert_called_once()
        context.close.assert_called_once()
        socket.events["close"](socket)
        self.assertIsNone(browser.get_message())
        with self.assertRaises(queue.Empty):
            browser.get_message()
        self.assertIsNone(browser.page)

    def test_edge_uses_system_or_upstream_without_bypass(self):
        launcher = Mock()
        browser = GameBrowser(960, 540, portable_browser=True, direct_assets=True)
        with patch("game.browser.sys", SimpleNamespace(platform="win32")), patch("common.utils.sub_folder"):
            for upstream in [None, UPSTREAM]:
                browser._launch_context(launcher, upstream, next(browser._launch_plan(False)))
                config = launcher.launch_persistent_context.call_args.kwargs
                self.assertEqual(config["channel"], "msedge")
                self.assertEqual(config["proxy"], {"server": upstream} if upstream else None)
                self.assertTrue(config["chromium_sandbox"])
                self.assertFalse(config.get("ignore_https_errors"))


class ManagerRoutingTest(unittest.TestCase):
    def setUp(self):
        # Gameplay and model resources are distributed separately from the source tree.
        modules = {name: Mock() for name in (
            "game.automation", "game.game_state", "liqi", "bot", "common.mj_helper", "proxinject"
        )}
        with patch.dict(sys.modules, modules):
            sys.modules.pop("bot_manager", None)
            self.module = importlib.import_module("bot_manager")
        self.controller = self.enterContext(patch("mitm.MitmController"))
        self.injector = self.module.proxinject.ProxyInjector
        self.settings = SimpleNamespace(
            portable_browser=True, upstream_proxy="", mitm_passthrough_cdn=True, stream_http=True,
            enable_proxinject=True, inject_process_name="test", mitm_port=10999, prefer_edge=True,
            browser_width=960, browser_height=540, browser_maximized=True, direct_assets=True, download_diagnostics=False,
            auto_launch_browser=True, ms_url=PAGE, enable_chrome_ext=False,
        )

    def test_portable_never_constructs_proxy_or_injector(self):
        for upstream in ["", UPSTREAM]:
            self.settings.portable_browser = True
            self.settings.upstream_proxy = upstream
            manager = self.module.BotManager(self.settings)
            manager.bot_need_update = False
            manager.mitm_proxinject_need_update = True
            self.settings.portable_browser = False
            self.settings.upstream_proxy = "http://changed.invalid"
            manager.browser.start = Mock()
            manager.browser.get_message = Mock(return_value=None)
            with patch.object(manager._stop_event, "is_set", side_effect=[False, True]):
                manager._run()
            manager.browser.start.assert_called_once_with(PAGE, upstream or None, 960, 540, False)
            manager.browser.get_message.assert_called_once()
            self.assertIsNone(manager.main_thread_exception)
            self.assertIsNone(manager.game_exception)
        self.controller.assert_not_called()
        self.injector.assert_not_called()

    def test_legacy_uses_custom_saved_port(self):
        self.settings.portable_browser = False
        self.settings.enable_proxinject = False
        self.settings.mitm_port = 18765
        manager = self.module.BotManager(self.settings)
        manager._create_mitm_and_proxinject()
        self.controller.return_value.start.assert_called_once_with(18765, "http", None)
        self.injector.return_value.start.assert_not_called()

    def test_legacy_requires_preexisting_trust(self):
        self.settings.portable_browser = False
        manager = self.module.BotManager(self.settings)
        server = self.controller.return_value
        server.has_trusted_cert.return_value = False
        manager.browser.start = Mock()
        with self.assertLogs(LOGGER, level="ERROR"):
            manager._run()
        self.assertIsInstance(manager.main_thread_exception, MitmCertNotInstalled)
        server.start.assert_not_called()
        self.injector.return_value.start.assert_not_called()
        manager.browser.start.assert_not_called()
        server.has_trusted_cert.return_value = True
        server.proxy_str = "socks5://127.0.0.1:10999"
        self.settings.portable_browser = True
        manager._create_mitm_and_proxinject()
        manager.start_browser()
        server.start.assert_called_once_with(10999, "socks5", None)
        self.injector.return_value.start.assert_called_once()
        manager.browser.start.assert_called_once_with(PAGE, server.proxy_str, 960, 540, False)

    def test_session_reset_and_message_privacy(self):
        manager = self.module.BotManager(self.settings)
        liqi = self.module.liqi
        manager.liqi_parser.parse.side_effect = [
            ValueError("private"),
            dict(type=liqi.MsgType.RES, method=liqi.LiqiMethod.oauth2Login, data="private"),
            dict(type=liqi.MsgType.REQ, method=liqi.LiqiMethod.authGame, data="private"),
        ]
        with self.assertLogs(LOGGER, level="DEBUG") as logs:
            for flow in ["unknown", "lobby", "game"]:
                manager._process_msg(WSMessage(flow, content=b"private"))
        self.assertNotIn("private", str(logs.output))
        self.assertEqual((manager.lobby_flow_id, manager.game_flow_id), ("lobby", "game"))
        manager._reset_browser_session()
        self.assertIsNone(manager.game_state)
        self.assertIsNone(manager.game_flow_id)
        self.assertIsNone(manager.lobby_flow_id)
        manager.liqi_parser.init.assert_called_once()
        manager.automation.on_end_game.assert_called_once()
        manager.automation.on_exit_lobby.assert_called_once()

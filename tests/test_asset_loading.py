"""Browser selection, routing, and streaming safeguards. No external requests."""
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from playwright.sync_api import Error as PlaywrightError

from common.settings import Settings
from common.utils import ASSET_HOSTS, Folder
from game.browser import GameBrowser
from mitm import HTTP, SOCKS5, MitmController, WSDataInterceptor


LOCAL = "http://127.0.0.1:10999"
UPSTREAM = "http://127.0.0.1:8080"


class AssetLoadingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("common.utils.sub_folder", side_effect=lambda name: self.root / name))
        self.enterContext(patch("game.browser.sys", SimpleNamespace(platform="win32")))
        self.launcher = Mock()
        self.enterContext(patch("game.browser.initial_window", return_value="maximized"))

    def test_upgrade_and_opt_out(self):
        path = self.root / "settings.json"
        path.write_text(json.dumps({"language": "EN", "model_file": "custom.pth"}))
        settings = Settings()
        self.assertTrue(settings.prefer_edge and settings.direct_assets)
        self.assertTrue(settings.stream_http and settings.download_diagnostics)
        self.assertEqual(settings.model_file, "custom.pth")
        settings.mitm_passthrough_cdn = settings.stream_http = False
        settings.prefer_edge = settings.download_diagnostics = False
        settings.save_json()
        saved = Settings()
        self.assertFalse(saved.direct_assets or saved.prefer_edge or saved.stream_http or saved.download_diagnostics)
        self.assertNotIn("direct_assets", json.loads(path.read_text()))

    def test_edge_keeps_validation_and_uses_own_profile(self):
        browser = GameBrowser(1280, 720, direct_assets=True)
        browser._launch_context(self.launcher, LOCAL, next(browser._launch_plan(False)))
        config = self.launcher.launch_persistent_context.call_args.kwargs
        self.assertEqual(config["channel"], "msedge")
        self.assertEqual(config["user_data_dir"], self.root / Folder.EDGE_DATA)
        self.assertTrue(config["no_viewport"])
        self.assertNotIn("viewport", config)
        self.assertIn("--start-maximized", config["args"])
        self.assertEqual(config["proxy"]["server"], LOCAL)
        self.assertEqual(config["proxy"]["bypass"].split(","), list(ASSET_HOSTS))
        self.assertTrue(config["chromium_sandbox"])
        self.assertFalse(config.get("ignore_https_errors"))
        self.assertFalse(any("ignore-certificate" in arg for arg in config["args"]))
        self.assertTrue(any(arg.startswith("--disk-cache-size=") for arg in config["args"]))

    def test_missing_edge_falls_back_without_changing_proxy(self):
        browser = GameBrowser(960, 540, direct_assets=True)
        page = Mock(url="about:blank")
        page.is_closed.return_value = False
        self.launcher.launch_persistent_context.side_effect = [PlaywrightError("missing"), Mock(pages=[page])]
        with patch("game.browser.sync_playwright") as driver, patch.object(browser, "_run_page") as opened:
            driver.return_value.__enter__.return_value.chromium = self.launcher
            browser._run_browser_and_action_queue("about:blank", LOCAL)
        opened.assert_called_once()
        self.assertEqual(driver.call_count, 2)
        first, second = self.launcher.launch_persistent_context.call_args_list
        self.assertNotIn("channel", second.kwargs)
        self.assertEqual(second.kwargs["user_data_dir"], self.root / Folder.BROWSER_DATA)
        self.assertEqual(first.kwargs["proxy"], second.kwargs["proxy"])
        self.assertTrue(second.kwargs["chromium_sandbox"])

    def test_extensions_keep_chromium(self):
        extension = self.root / Folder.CHROME_EXT / "example"
        extension.mkdir(parents=True)
        (extension / "manifest.json").write_text("{}")
        browser = GameBrowser(960, 540)
        browser._launch_context(self.launcher, LOCAL, next(browser._launch_plan(True)))
        config = self.launcher.launch_persistent_context.call_args.kwargs
        self.assertNotIn("channel", config)
        self.assertIn(f"--load-extension={extension.resolve()}", config["args"])

    def test_upstream_stays_in_path_and_only_asset_tls_is_passed_through(self):
        (self.root / "settings.json").write_text("{}")
        settings = Settings()
        settings.upstream_proxy = UPSTREAM
        browser = GameBrowser(1280, 720, direct_assets=settings.direct_assets)
        browser._launch_context(self.launcher, LOCAL, next(browser._launch_plan(False)))
        config = self.launcher.launch_persistent_context.call_args.kwargs
        self.assertEqual(config["proxy"], {"server": LOCAL})
        server = MitmController()
        server.mode, server.proxy_port, server.upstream_proxy = HTTP, 10999, UPSTREAM
        opts = server._proxy_options()
        self.assertEqual(opts.mode, ["upstream:" + UPSTREAM])
        self.assertFalse(opts.ssl_insecure)
        for host in ("static.maj-soul.com:443", "game.mahjongsoul.com", "mahjongsoul.game.yo-star.com:443"):
            self.assertTrue(any(re.search(p, host) for p in opts.ignore_hosts), host)
        for host in ("route-1.maj-soul.com:443", "gateway-hw.maj-soul.com",
                     "contest-gate-1.maj-soul.com", "static.maj-soul.com.other.test", "example.com"):
            self.assertFalse(any(re.search(p, host) for p in opts.ignore_hosts), host)

    def test_passthrough_off_and_existing_socks_mode(self):
        server = MitmController(passthrough_cdn=False, stream_http=False)
        server.mode, server.proxy_port, server.upstream_proxy = SOCKS5, 10999, UPSTREAM
        opts = server._proxy_options()
        self.assertEqual(opts.mode, [SOCKS5])
        self.assertFalse(opts.ignore_hosts)
        self.assertFalse(server.ws_data_addon.stream_http)

    def test_streaming_excludes_upgrades_tunnels_and_bodyless_responses(self):
        for method, status, expected in (("GET", 101, False), ("CONNECT", 200, False),
                                         ("HEAD", 200, False), ("GET", 204, False),
                                         ("GET", 304, False), ("GET", 206, True)):
            with self.subTest(method=method, status=status):
                flow = SimpleNamespace(request=SimpleNamespace(method=method),
                                       response=SimpleNamespace(status_code=status, stream=False))
                WSDataInterceptor(stream_http=False).responseheaders(flow)
                self.assertFalse(flow.response.stream)
                WSDataInterceptor().responseheaders(flow)
                self.assertEqual(flow.response.stream, expected)

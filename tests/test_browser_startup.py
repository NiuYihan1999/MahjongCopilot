"""Regression tests for a browser disappearing before its first usable page."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from playwright._impl._errors import TargetClosedError
from common.log_helper import LOGGER
from common.utils import Folder
from game.browser import GameBrowser
from game.browser_launch import failure_detail


def browser_context():
    page = Mock(url="about:blank")
    page.is_closed.return_value = False
    return Mock(pages=[page])


class BrowserStartupTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("common.utils.sub_folder", side_effect=lambda f: self.root / f))
        self.enterContext(patch("game.browser.sys", SimpleNamespace(platform="win32")))
        self.driver = self.enterContext(patch("game.browser.sync_playwright"))
        self.browser = GameBrowser(1920, 1080, portable_browser=True)
        self.enterContext(patch("game.browser.initial_window", return_value="maximized"))
        self.run_page = self.enterContext(patch.object(self.browser, "_run_page"))
        self.launch = self.driver.return_value.__enter__.return_value.chromium.launch_persistent_context

    def start(self):
        self.browser._run_browser_and_action_queue("about:blank", "http://127.0.0.1:8080")

    def test_broken_profile_preserved_and_fresh_driver_uses_separate_directory(self):
        self.browser.prefer_edge = False
        folder = self.root / "browser_data"
        folder.mkdir()
        old = folder / "Local State"
        old.write_bytes(b"preserve")
        good = browser_context()
        self.launch.side_effect = [TargetClosedError("ProcessSingleton"), good]
        with self.assertLogs(LOGGER) as log:
            self.start()
        self.assertEqual(old.read_bytes(), b"preserve")
        self.assertEqual(self.driver.call_count, 2)
        original, fallback = [c.kwargs for c in self.launch.call_args_list]
        self.assertEqual(original["user_data_dir"], folder)
        self.assertEqual(fallback["user_data_dir"], self.root / "browser_data_recovery")
        self.assertEqual(fallback["proxy"], original["proxy"])
        self.assertEqual(fallback["args"], ["--start-maximized"])
        self.assertTrue(fallback["no_viewport"])
        self.assertTrue(fallback["chromium_sandbox"])
        self.assertFalse(fallback.get("ignore_https_errors"))
        self.run_page.assert_called_once()
        self.assertIsNone(self.browser.launch_error)
        self.assertIn("profile-locked", str(log.output))
        good.close.assert_called_once()

    def test_existing_healthy_profile_is_reused(self):
        self.browser.prefer_edge = False
        self.launch.return_value = browser_context()
        self.start()
        self.launch.assert_called_once()
        self.assertEqual(self.launch.call_args.kwargs["user_data_dir"], self.root / "browser_data")

    def test_empty_extensions_setting_does_not_skip_edge(self):
        (self.root / Folder.CHROME_EXT / "empty").mkdir(parents=True)
        self.launch.return_value = browser_context()
        self.browser._run_browser_and_action_queue("about:blank", None, True)
        self.assertEqual(self.launch.call_args.kwargs["channel"], "msedge")

    def test_closed_before_first_page_retries_but_manual_close_does_not(self):
        bad = browser_context()
        bad.pages[0].evaluate.side_effect = TargetClosedError()
        self.launch.side_effect = [bad, browser_context()]
        self.run_page.side_effect = TargetClosedError()
        with self.assertLogs(LOGGER) as log:
            self.start()
        self.assertIn("new-page", str(log.output))
        bad.close.assert_called_once()
        self.run_page.assert_called_once()
        self.assertEqual(self.driver.call_count, 2)
        self.assertIsNone(self.browser.launch_error)

    def test_driver_loss_and_all_failed_attempts_reported_without_secrets(self):
        secret = "https://user:password@example.invalid/path?token=private"
        broken = MagicMock()
        broken.__enter__.side_effect = Exception("Connection closed while reading from the driver " + secret)
        normal = self.driver.return_value
        self.driver.side_effect = [broken, normal, normal]
        self.launch.side_effect = [TargetClosedError("ProcessSingleton " + secret),
                                   PermissionError("Access is denied " + secret)]
        with self.assertLogs(LOGGER) as logs:
            self.start()
        for result in (self.browser.launch_error, str(logs.output)):
            self.assertIn("driver-disconnected", result)
            self.assertIn("profile-locked", result)
            self.assertIn("permission", result)
            self.assertNotIn("password", result)
            self.assertNotIn("private", result)
        self.run_page.assert_not_called()
        self.assertEqual(self.driver.call_count, 3)
        self.assertIsNone(self.browser.active_engine)

    def test_stop_during_launch_skips_fallback(self):
        def stop(**_kwargs):
            self.browser._stop_event.set()
            raise TargetClosedError()
        self.launch.side_effect = stop
        self.start()
        self.launch.assert_called_once()
        self.assertIsNone(self.browser.launch_error)

    def test_exit_code_logged_without_command_line(self):
        error = TargetClosedError("<process did exit: exitCode=-42, signal=null> --user-data-dir=secret")
        self.assertEqual(failure_detail(error), "closed (TargetClosedError) exitCode=-42")

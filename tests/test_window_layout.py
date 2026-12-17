"""Native window startup and CSS pixel mapping, independent of a live game."""
from queue import Queue
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, call, patch

from playwright._impl._errors import TargetClosedError
from playwright.sync_api import Error as PlaywrightError

from common.log_helper import LOGGER
from game.browser import GameBrowser
from game.browser_launch import candidates
from game.window_layout import GameArea, initial_window


class WindowTest(TestCase):
    def setUp(self):
        self.page = Mock()
        self.session = self.page.context.new_cdp_session.return_value

    def states(self, initial, *result):
        def window(state):
            return {"windowId": 12, "bounds": {"windowState": state}}
        states = iter(result)
        self.changes = []

        def send(method, params=None):
            if method == "Browser.getWindowForTarget":
                return window(initial)
            self.assertEqual(params["windowId"], 12)
            if method == "Browser.setWindowBounds":
                self.changes.append(params["bounds"])
                return {}
            self.assertEqual(method, "Browser.getWindowBounds")
            return window(next(states))
        self.session.send.side_effect = send

    def test_native_viewport_for_each_browser_and_recovery(self):
        driver = Mock()
        for maximize in (True, False):
            browser = GameBrowser(1280, 720, maximized=maximize)
            with patch.object(browser, "_profile", side_effect=lambda folder: folder):
                for attempt in candidates(True, ()):
                    browser._launch_context(driver, None, attempt)
                    opts = driver.launch_persistent_context.call_args.kwargs
                    self.assertTrue(opts["no_viewport"])
                    self.assertNotIn("viewport", opts)
                    self.assertEqual(opts["ignore_default_args"], ["--enable-automation"])
                    self.assertTrue(opts["chromium_sandbox"])
                    self.assertEqual("--start-maximized" in opts["args"], maximize)
                    self.assertEqual("--window-size=1280,720" in opts["args"], not maximize)
                    self.assertNotIn("--start-fullscreen", opts["args"])

    def test_normal_to_maximized_can_be_asynchronous(self):
        self.states("normal", "normal", "maximized")
        self.assertEqual(initial_window(self.page, True, 1920, 1080), "maximized")
        self.assertEqual(self.changes, [{"windowState": "maximized"}])
        self.page.wait_for_timeout.assert_called_once()
        self.session.detach.assert_called_once()

    def test_already_maximized_is_left_alone(self):
        self.states("maximized", "maximized")
        self.assertEqual(initial_window(self.page, True, 1920, 1080), "maximized")
        self.assertEqual(self.changes, [])

    def test_restores_saved_fullscreen_before_maximizing(self):
        self.states("fullscreen", "maximized")
        initial_window(self.page, True, 1920, 1080)
        self.assertEqual(self.changes, [{"windowState": "normal"}, {"windowState": "maximized"}])

    def test_windowed_preference_fits_work_area(self):
        self.states("maximized", "normal")
        self.page.evaluate.return_value = [1536, 824]
        self.assertEqual(initial_window(self.page, False, 1920, 1080), "normal")
        self.assertEqual(self.changes, [{"windowState": "normal"}, {"width": 1536, "height": 824}])

    def test_unsupported_cdp_leaves_launch_flags_in_effect(self):
        self.session.send.side_effect = PlaywrightError("CDP unavailable")
        with self.assertLogs(LOGGER, "WARNING"):
            self.assertEqual(initial_window(self.page, True, 1280, 720), "unknown")
        self.session.detach.assert_called_once()

    def test_a_closed_browser_still_triggers_startup_recovery(self):
        self.session.send.side_effect = TargetClosedError()
        with self.assertRaises(TargetClosedError):
            initial_window(self.page, True, 1280, 720)
        self.session.detach.assert_called_once()


class VisibleAreaTest(TestCase):
    def test_wide_browser_with_bookmarks_bar(self):
        area = GameArea.from_viewport(2040, 981)
        self.assertEqual(area, GameArea(148, 0, 1744, 981))
        self.assertEqual(area.point(960, 1080, 1920), (1020, 981))
        self.assertEqual(area.clip(), dict(x=148, y=0, width=1744, height=981))

    def test_resize_tracks_content_for_mouse_and_capture(self):
        browser = GameBrowser(1920, 1080)
        browser.page = Mock()
        browser._page_title = "Visible"
        browser.page.evaluate.side_effect = [[1280, 720], [1200, 900], [2040, 981]]
        for _ in range(2):
            finished = Event()
            browser._action_mouse_move(960, 960, 2, finished)
            self.assertTrue(finished.is_set())
        self.assertEqual(browser.page.mouse.move.call_args_list, [
            call(x=640, y=640, steps=2), call(x=600, y=712.5, steps=2)])
        images = Queue()
        browser._action_screen_shot(images)
        browser.page.screenshot.assert_called_once_with(
            timeout=5000, scale="css", clip=dict(x=148, y=0, width=1744, height=981))
        self.assertIs(images.get_nowait(), browser.page.screenshot.return_value)

    def test_zero_height_releases_waiter_without_moving(self):
        browser = GameBrowser(1280, 720)
        browser.page = Mock()
        browser.page.evaluate.return_value = [1280, 0]
        finished = Event()
        with self.assertRaises(ValueError):
            browser._action_mouse_move(100, 100, 1, finished)
        self.assertTrue(finished.is_set())
        browser.page.mouse.move.assert_not_called()

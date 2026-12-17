""" Mahjong Copilot

Copyright (C) 2024 Latorc (Github page: https://github.com/latorc)

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""

import multiprocessing
import os
from pathlib import Path
import sys
import threading

import portable_install


def _portable_root():
    root = Path(sys.executable).resolve().parent
    os.chdir(root)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "0"
    os.environ.pop("PLAYWRIGHT_NODEJS_PATH", None)
    # PyInstaller windowed processes have no console streams.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    return root


def _self_test(root):
    """Offline check of the actual onedir executable, not the build environment."""
    import tkinter as tk
    import torch
    import libriichi
    from playwright.sync_api import sync_playwright
    from gui.main_gui import MainGUI
    from liqi import LiqiProto
    from updater import Updater
    from release_package import version_tuple

    version_tuple(Updater().local_version)
    assert MainGUI and libriichi.consts.ACTION_SPACE and LiqiProto().jsonProto
    assert torch.tensor([1]).numpy()[0] == 1
    window = tk.Tk()
    window.withdraw()
    tk.PhotoImage(file=str(root / "resources" / "icon.png"), master=window)
    window.destroy()
    with sync_playwright() as pw:
        chromium = Path(pw.chromium.executable_path).resolve(strict=True)
        if root / "_internal" not in chromium.parents:
            raise RuntimeError("Browser is not inside the portable package")
        browser = pw.chromium.launch(headless=True, executable_path=chromium, chromium_sandbox=True)
        try:
            page = browser.new_page()
            page.set_content("<title>Portable</title>")
            assert page.title() == "Portable"
        finally:
            browser.close()
    _test_browser_profiles(root)


def _test_browser_profiles(root):
    """Exercise the actual headed, threaded path, always on disposable profiles."""
    import time
    from tempfile import TemporaryDirectory
    from common.utils import Folder
    from game.browser import GameBrowser

    class TestBrowser(GameBrowser):
        def _profile(self, folder):
            if scenario == "recovery" and folder == Folder.BROWSER_DATA:
                raise PermissionError("test unavailable profile")
            return Path(temp_root) / folder

        def _run_page(self, url):
            # Check the page on the browser's own Playwright thread.
            if self.page.viewport_size is not None:
                raise RuntimeError("Unexpected fixed viewport")
            self.visible_size = self.page.evaluate("() => [innerWidth, innerHeight]")
            if min(self.visible_size) <= 0:
                raise RuntimeError("Empty native browser viewport")
            # No contact with a game server. The first inline page script must
            # already see the userscript shipped with the portable executable.
            self.context.set_offline(True)
            self.page.route("**/*", lambda route: route.fulfill(
                content_type="text/html", body=(
                    "<!doctype html><script>document.title = "
                    "window[Symbol.for('MahjongCopilot.replay.v1')] ? 'Portable' : 'Missing';</script>"
                )))
            super()._run_page(url)

    with TemporaryDirectory(dir=root / "temp", ignore_cleanup_errors=True) as temp_root:
        results = []
        for scenario in ("preferred", "bundled", "recovery", "windowed"):
            maximize = scenario != "windowed"
            width, height = (1920, 1080) if maximize else (960, 540)
            browser = TestBrowser(width, height, portable_browser=True, maximized=maximize,
                                  prefer_edge=(scenario == "preferred"))
            browser.start("https://game.maj-soul.com/1/", enable_chrome_ext=(scenario == "preferred"))
            try:
                deadline = time.monotonic() + 50
                while browser.is_running() and time.monotonic() < deadline:
                    if browser._page_title == "Portable":
                        break
                    if browser._page_title == "Missing":
                        raise RuntimeError(f"{scenario}: replay script not active on first load")
                    time.sleep(0.05)
                if browser._page_title != "Portable":
                    raise RuntimeError(f"{scenario}: {browser.launch_error or 'Browser did not start'}")
                if scenario == "bundled" and browser.active_engine != "Chrome Test":
                    raise RuntimeError("Failed to start the primary packaged browser")
                if scenario == "recovery" and browser.active_engine != "Chrome Test*":
                    raise RuntimeError("Did not recover from a profile error")
                expected = "maximized" if maximize else "normal"
                if sys.platform == "win32" and browser.window_state != expected:
                    raise RuntimeError(f"{scenario}: expected {expected}, got {browser.window_state}")
                w, h = browser.visible_size
                results.append(f"{scenario}={browser.active_engine}/{browser.window_state}/{w}x{h}/replay")
            finally:
                browser.stop(join_thread=True)
        (root / "self-test-browser.log").write_text(", ".join(results), encoding="utf-8")


def main():
    from gui.main_gui import MainGUI
    from common import utils
    from common.log_helper import LogHelper
    from common.settings import Settings
    from bot_manager import BotManager

    LogHelper.config_logging()
    for folder in (utils.Folder.MODEL, utils.Folder.CHROME_EXT, "libriichi3p"):
        utils.sub_folder(folder)
    setting = Settings()
    utils.prevent_sleep()
    gui = MainGUI(setting, BotManager(setting))
    gui.mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        base = _portable_root()
        if sys.argv[1:2] == ["--apply-update"]:
            raise SystemExit(portable_install.run_helper())
        temp = base / "temp"
        temp.mkdir(exist_ok=True)
        os.environ.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
                          TORCH_HOME=str(base / "temp" / "torch"))
        if sys.argv[1:] == ["--self-test"]:
            try:
                _self_test(base)
            except Exception:
                import traceback
                (base / "self-test-error.log").write_text(traceback.format_exc(), encoding="utf-8")
                raise SystemExit(1)
            raise SystemExit(0)
        threading.Thread(target=portable_install.cleanup_updates, args=(base,), daemon=True).start()
    main()

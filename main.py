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

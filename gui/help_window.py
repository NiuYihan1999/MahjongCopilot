"""Offline help and explicit updates. No external help content is loaded on startup."""
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from common.settings import Settings
from common.utils import WEBSITE
from release_package import RELEASES, REPO
from updater import Updater, UpdateStatus


class HelpWindow(tk.Toplevel):
    def __init__(self, parent, st: Settings, updater: Updater):
        super().__init__(parent)
        self.st = st
        self.updater = updater
        lan = st.lan()
        zh = st.language == "ZHS"
        self.title(f"{lan.HELP} · {lan.APP_TITLE} v{updater.local_version}")
        self.geometry(f"+{parent.winfo_x()+12}+{parent.winfo_y()+36}")
        body = ttk.Frame(self, padding=20)
        body.pack(expand=True, fill=tk.BOTH)
        ttk.Label(body, text=f"{lan.APP_TITLE}  v{updater.local_version}    ·    Portable").pack(anchor="w")
        note = (
            "首次使用可将原版的 models 文件夹和 settings.json 复制到 EXE 所在目录。"
            "在「设置 → 游戏下载」中可切换 Edge 和内置 Chromium。便携网页模式无需安装系统证书。"
            if zh else
            "Copy your models folder and settings.json beside the EXE. Choose Edge or the bundled "
            "Chromium in Settings → Game downloads. Portable web mode needs no system certificate."
        )
        ttk.Label(body, text=note, wraplength=510, justify=tk.LEFT).pack(anchor="w", pady=(10, 15))
        links = ttk.Frame(body)
        links.pack(fill=tk.X)
        for label, url in [
            ("使用说明" if zh else "Instructions", f"https://github.com/{REPO}#readme"),
            ("原版帮助" if zh else "Upstream help", WEBSITE + "/help"),
            ("版本发布页" if zh else "Releases", RELEASES),
        ]:
            ttk.Button(links, text=label, command=lambda url=url: webbrowser.open(url)).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Separator(body).pack(fill=tk.X, pady=16)
        ttk.Label(body, text=f"GitHub Releases · {REPO}").pack(anchor="w")
        self.update_str_var = tk.StringVar(self)
        ttk.Label(body, textvariable=self.update_str_var, wraplength=510).pack(anchor="w", pady=10)
        self.update_button = ttk.Button(body, width=18)
        self.update_button.pack(side=tk.LEFT)
        ttk.Button(body, text="OK", command=self.destroy, width=8).pack(side=tk.RIGHT)
        self._last_status = None
        self._refresh_ui()

    def _start_update(self):
        lan = self.st.lan()
        if messagebox.askokcancel(lan.START_UPDATE, f"v{self.updater.local_version} → "
                                  f"v{self.updater.web_version}\n\n{lan.UPDATE_PREPARED}", parent=self):
            self.updater.start_update()

    def _refresh_ui(self):
        lan = self.st.lan()
        up = self.updater
        status = up.update_status
        if status != self._last_status:
            self._last_status = status
            text, action, info = lan.CHECK_FOR_UPDATE, None, ""
            if status == UpdateStatus.NONE:
                up.check_update()
            elif status == UpdateStatus.CHECKING:
                info = lan.CHECKING_UPDATE
            elif status == UpdateStatus.NO_UPDATE:
                info = lan.NO_UPDATE_FOUND + (f"  ·  v{up.web_version}" if up.web_version else "")
                action = up.check_update
            elif status == UpdateStatus.NEW_VERSION:
                info = f"{lan.UPDATE_AVAILABLE}  v{up.web_version}  ·  {up.release.size / 1e6:.1f} MB"
                text, action = lan.DOWNLOAD_UPDATE, up.prepare_update
            elif status == UpdateStatus.UNZIPPING:
                info = lan.UNZIPPING
            elif status == UpdateStatus.PREPARED:
                info = lan.UPDATE_PREPARED
                text, action = lan.START_UPDATE, self._start_update
            elif status in (UpdateStatus.INSTALLING, UpdateStatus.RESTART):
                info = lan.START_UPDATE + "…"
            elif status == UpdateStatus.ERROR:
                info, action = str(up.update_exception), up.check_update
            self.update_str_var.set(info)
            self.update_button.configure(text=text, state=tk.NORMAL if action else tk.DISABLED,
                                         command=action or (lambda: None))
        if status == UpdateStatus.DOWNLOADING:
            self.update_str_var.set(f"{lan.DOWNLOADING}  {up.dl_progress}")
        self.after(150, self._refresh_ui)

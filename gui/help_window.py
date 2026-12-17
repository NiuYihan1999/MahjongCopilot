"""Offline help and explicit updates. No external help content is loaded on startup."""
import os
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from common.settings import Settings
from common.utils import WEBSITE
from release_package import RELEASES, REPO
from updater import Updater, UpdateStatus


def _size(n):
    if n < 1000:
        return f"{n} B"
    if n < 1_000_000:
        return f"{n / 1000:.1f} KB"
    return f"{n / 1e6:.1f} MB"


def _update_offer(up, zh):
    """The displayed transfer is the remaining network cost after the scan."""
    if up.plan is None:
        return ("下载完整包" if zh else "Download full ZIP",
                f"v{up.web_version}  ·  " + ("完整包" if zh else "Full ZIP") + f"  {_size(up.release.size)}")
    plan = up.plan
    remaining, full = _size(plan.download_size), _size(up.release.size)
    changed, reuse = len(plan.changed), len(plan.reuse)
    if zh:
        return ("下载增量更新", f"v{up.web_version}  ·  需下载 {remaining}  ·  完整包 {full}\n"
                f"更新 {changed} 个文件，复用本地 {reuse} 个文件")
    return ("Download changes", f"v{up.web_version}  ·  Download {remaining}  ·  Full ZIP {full}\n"
            f"{changed} files to update, {reuse} reused locally")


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
        ttk.Separator(body).pack(fill=tk.X, pady=12)
        self._add_replay_section(body, zh)
        ttk.Separator(body).pack(fill=tk.X, pady=12)
        ttk.Label(body, text=f"GitHub Releases · {REPO}").pack(anchor="w")
        self.update_str_var = tk.StringVar(self)
        ttk.Label(body, textvariable=self.update_str_var, wraplength=510).pack(anchor="w", pady=10)
        self.update_button = ttk.Button(body, width=18)
        self.update_button.pack(side=tk.LEFT)
        ttk.Button(body, text="OK", command=self.destroy, width=8).pack(side=tk.RIGHT)
        self._last_status = None
        self._refresh_ui()

    def _add_replay_section(self, body, zh):
        header = ttk.Frame(body)
        header.pack(fill=tk.X)
        title = "牌谱下载 / Tampermonkey" if zh else "Replay downloads / Tampermonkey"
        ttk.Label(header, text=title).pack(side=tk.LEFT)
        ttk.Button(header, text="打开牌谱目录" if zh else "Open replay folder",
                   command=self._open_replay_folder).pack(side=tk.RIGHT)
        guide = (
            "打开雀魂回放，按 S 或点右上角「牌谱」下载天凤 JSON。"
            "可固定面板，打开文件或文件夹。牌谱保存在 EXE 旁的 replays 目录，无需刷新或安装插件。"
            if zh else
            "Open a replay and press S to save Tenhou JSON "
            "in replays beside the EXE. The top-right panel can be pinned and opens the file or folder. No refresh or extension needed."
        )
        setup = (
            "可选：在设置中启用浏览器插件，重新打开游戏浏览器。安装 Tampermonkey 后在扩展详情开启「允许用户脚本」，确认导入。未弹出时可手动导入。"
            if zh else
            "Optional: enable extensions and reopen the browser. Install Tampermonkey, enable “Allow User Scripts” "
            "in its details and confirm the import. If no prompt appears, click Import replay script."
        )
        for note in (guide, setup):
            ttk.Label(body, text=note, wraplength=510, justify=tk.LEFT).pack(anchor="w", pady=4)
        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X)
        ttk.Button(buttons, text="安装 Tampermonkey" if zh else "Install Tampermonkey",
                   command=lambda: self._open_replay_setup("store")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(buttons, text="导入牌谱脚本" if zh else "Import replay script",
                   command=lambda: self._open_replay_setup("script")).pack(side=tk.LEFT)

    def _open_replay_folder(self):
        from game.replay_export import replay_folder
        try:
            os.startfile(replay_folder())
        except (OSError, ValueError) as exc:
            title = "无法打开牌谱目录" if self.st.language == "ZHS" else "Cannot open replay folder"
            messagebox.showerror(title, str(exc), parent=self)

    def _open_replay_setup(self, target):
        browser = self.master.bot_manager.browser
        if browser and browser.is_running() and browser.open_replay_setup(target):
            return
        lan = self.st.lan()
        option = f"{lan.SETTINGS} → {lan.ENABLE_CHROME_EXT}"
        hint = (
            f"请勾选「{option}」并保存，重新打开 Copilot 游戏浏览器后再试。"
            "备用配置模式不支持扩展。\n\n内置的 S 键导出无需插件。"
            if self.st.language == "ZHS" else
            f"Check {option}, save, then reopen Copilot’s game browser and try again. "
            "The recovery profile does not support extensions.\n\nPress S to export without an extension."
        )
        messagebox.showinfo("Tampermonkey", hint, parent=self)

    def _start_update(self):
        lan = self.st.lan()
        if messagebox.askokcancel(lan.START_UPDATE, f"v{self.updater.local_version} → "
                                  f"v{self.updater.web_version}\n\n{lan.UPDATE_PREPARED}", parent=self):
            self.updater.start_update()

    def _refresh_ui(self):
        lan = self.st.lan()
        zh = self.st.language == "ZHS"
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
                text, info = _update_offer(up, zh)
                action = up.prepare_update
            elif status == UpdateStatus.UNZIPPING:
                info = lan.UNZIPPING
                if up.plan is not None:
                    info = "正在复用本地文件并校验更新…" if zh else "Reusing and checking local files…"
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
        if status == UpdateStatus.SCANNING:
            self.update_str_var.set(up.dl_progress)
        elif status == UpdateStatus.DOWNLOADING:
            self.update_str_var.set(f"{lan.DOWNLOADING}  {up.dl_progress}")
        self.after(150, self._refresh_ui)

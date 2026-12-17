"""Replay help actions work without opening a display or a browser."""
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock, call, patch

from common.lan_str import LAN_OPTIONS
from gui import help_window


class ReplayHelpTest(TestCase):
    def setUp(self):
        self.window = help_window.HelpWindow.__new__(help_window.HelpWindow)
        self.window.master = Mock()
        self.browser = self.window.master.bot_manager.browser
        self.browser.is_running.return_value = True
        self.browser.open_replay_setup.return_value = True
        self.ttk = self.enterContext(patch.object(help_window, "ttk"))
        self.dialog = self.enterContext(patch.object(help_window, "messagebox"))
        self.startfile = self.enterContext(patch.object(help_window.os, "startfile", create=True))
        self.web = self.enterContext(patch.object(help_window.webbrowser, "open"))
        self.folder = Mock(return_value=Path("portable/replays"))
        self.enterContext(patch.dict(sys.modules, {"game.replay_export": Mock(replay_folder=self.folder)}))

    def section(self, lang):
        self.window.st = Mock(language=lang)
        self.window.st.lan.return_value = LAN_OPTIONS[lang]
        self.ttk.reset_mock()
        self.window._add_replay_section(Mock(), lang == "ZHS")
        return {c.kwargs["text"]: c.kwargs["command"] for c in self.ttk.Button.call_args_list}

    def test_bilingual_instructions_are_offline_and_lazy(self):
        for lang, phrases in [
            ("ZHS", ("按 S", "天凤 JSON", "右上角", "固定", "无需刷新", "允许用户脚本")),
            ("EN", ("press S", "Tenhou JSON", "No refresh", "Allow User Scripts")),
        ]:
            with self.subTest(lang=lang):
                self.section(lang)
                labels = " ".join(c.kwargs["text"] for c in self.ttk.Label.call_args_list)
                for phrase in (*phrases, "Tampermonkey", "replays", "EXE"):
                    self.assertIn(phrase, labels)
        self.folder.assert_not_called()
        self.startfile.assert_not_called()
        self.web.assert_not_called()
        self.browser.open_replay_setup.assert_not_called()

    def test_folder_button_uses_export_directory_and_reports_errors(self):
        self.section("ZHS")["打开牌谱目录"]()
        self.startfile.assert_called_once_with(self.folder.return_value)
        self.folder.side_effect = PermissionError("Access denied")
        self.section("EN")["Open replay folder"]()
        self.dialog.showerror.assert_called_once_with("Cannot open replay folder", "Access denied",
                                                      parent=self.window)
        self.startfile.assert_called_once()

    def test_setup_uses_copilot_browser_only(self):
        buttons = self.section("ZHS")
        buttons["安装 Tampermonkey"]()
        buttons["导入牌谱脚本"]()
        self.assertEqual(self.browser.open_replay_setup.call_args_list, [call("store"), call("script")])
        self.web.assert_not_called()
        self.folder.assert_not_called()
        self.dialog.showinfo.assert_not_called()

    def test_closed_browser_or_unavailable_extension_offers_localized_help(self):
        self.browser.is_running.return_value = False
        self.section("ZHS")["安装 Tampermonkey"]()
        self.browser.open_replay_setup.assert_not_called()
        hint = self.dialog.showinfo.call_args.args[1]
        for phrase in ("设置 → 启用浏览器插件", "保存", "重新打开", "备用配置", "S"):
            self.assertIn(phrase, hint)
        self.browser.is_running.return_value = True
        self.browser.open_replay_setup.return_value = False
        self.section("EN")["Import replay script"]()
        self.browser.open_replay_setup.assert_called_once_with("script")
        hint = self.dialog.showinfo.call_args.args[1]
        for phrase in ("Settings →", "save", "reopen", "recovery profile", "S"):
            self.assertIn(phrase, hint)
        self.web.assert_not_called()

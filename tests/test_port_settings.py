"""Exercise the settings dialog with real Tcl variables and no display."""
import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from common.settings import Settings

with patch.dict(sys.modules, {"bot": SimpleNamespace(MODEL_TYPE_STRINGS=["Local"])}):
    import gui.settings_window as gui


class PortSettingsTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "settings.json"
        self.messages = self.enterContext(patch.object(gui, "messagebox"))
        self.ttk = self.enterContext(patch.object(gui, "ttk"))
        self.tk = self.enterContext(patch.object(gui, "tk"))
        interp = tk.Tcl()
        for cls in (tk.BooleanVar, tk.StringVar, tk.DoubleVar):
            setattr(self.tk, cls.__name__, lambda *args, _cls=cls, **kw: _cls(interp, **kw))

    def open_dialog(self, **settings):
        self.path.write_text(json.dumps(settings), encoding="utf-8")
        return self.load_dialog()

    def load_dialog(self):
        win = Mock(st=Settings(str(self.path)), mitm_proxinject_updated=False, exit_save=False)

        def entry(parent, textvariable, state="normal", **kwargs):
            widget = Mock(state=state)
            widget.configure.side_effect = widget.configure_mock
            if textvariable is win.mitm_port_var:
                self.port_entry = widget
            return widget

        self.ttk.Entry.side_effect = entry
        self.tk.Menu.return_value.reset_mock()
        gui.SettingsWindow.create_widgets(win)
        self.toggle_mode = next(
            call.kwargs["command"] for call in self.tk.Menu.return_value.entryconfigure.call_args_list
            if "command" in call.kwargs
        )
        return win

    def test_new_settings_start_maximized(self):
        win = self.load_dialog()
        self.assertIs(win.st.browser_maximized, True)
        self.assertEqual(win.client_size_var.get(), win.st.lan().MAXIMIZED)
        self.assertIs(json.loads(self.path.read_text(encoding="utf-8"))["browser_maximized"], True)

    def test_upgrade_preserves_saved_size_when_maximized(self):
        win = self.open_dialog(browser_width=1366, browser_height=768, mitm_port=12000)
        self.assertIs(win.st.browser_maximized, True)
        self.assertEqual(win.client_size_var.get(), win.st.lan().MAXIMIZED)
        gui.SettingsWindow._on_save(win)
        self.assertTrue(win.exit_save)
        saved = Settings(str(self.path))
        self.assertIs(saved.browser_maximized, True)
        self.assertEqual((saved.browser_width, saved.browser_height), (1366, 768))
        self.assertEqual(saved.mitm_port, 12000)

    def test_start_window_choices_round_trip(self):
        for language, label, maximized in (("EN", "Start window", "Maximized"), ("ZHS", "启动窗口", "自动最大化")):
            with self.subTest(language=language):
                win = self.open_dialog(language=language, mitm_port=12000)
                self.assertIn(label, [call.kwargs["text"] for call in self.ttk.Label.call_args_list])
                choices = next(call.kwargs["values"] for call in self.ttk.Combobox.call_args_list
                               if call.kwargs["textvariable"] is win.client_size_var)
                self.assertEqual(choices, [maximized, "960 x 540", "1280 x 720", "1600 x 900",
                                           "1920 x 1080", "2560 x 1440", "3840 x 2160"])
                self.assertEqual(win.client_size_var.get(), maximized)
                win.client_size_var.set("1600 x 900")
                gui.SettingsWindow._on_save(win)
                self.assertTrue(win.exit_save)

                win = self.load_dialog()
                self.assertIs(win.st.browser_maximized, False)
                self.assertEqual(win.client_size_var.get(), "1600 x 900")
                win.client_size_var.set(maximized)
                gui.SettingsWindow._on_save(win)
                self.assertTrue(win.exit_save)

                win = self.load_dialog()
                self.assertIs(win.st.browser_maximized, True)
                self.assertEqual(win.client_size_var.get(), maximized)
                self.assertEqual((win.st.browser_width, win.st.browser_height), (1600, 900))
                self.assertEqual(win.st.mitm_port, 12000)
                self.messages.showinfo.assert_not_called()

    def test_port_stays_editable_across_mode_changes(self):
        win = self.open_dialog()
        self.assertTrue(win.download_vars["portable_browser"].get())
        self.assertEqual(win.mitm_port_var.get(), "10999")
        self.assertEqual(self.port_entry.state, "normal")
        win.mitm_port_var.set("18765")
        for portable in (False, True):
            win.download_vars["portable_browser"].set(portable)
            self.toggle_mode()
            self.assertEqual(self.port_entry.state, "normal")
            self.assertEqual(win.mitm_port_var.get(), "18765")

    def test_save_and_reload_in_both_modes(self):
        for portable in (True, False):
            for port in (1000, 18765, 65535):
                with self.subTest(portable=portable, port=port):
                    win = self.open_dialog(portable_browser=portable, mitm_port=12000,
                                           upstream_proxy="http://127.0.0.1:8080")
                    self.assertEqual(self.port_entry.state, "normal")
                    self.assertEqual(win.mitm_port_var.get(), "12000")
                    win.mitm_port_var.set(str(port))
                    gui.SettingsWindow._on_save(win)
                    self.assertTrue(win.exit_save)
                    self.assertTrue(win.mitm_proxinject_updated)
                    saved = Settings(str(self.path))
                    self.assertEqual(saved.mitm_port, port)
                    self.assertIs(saved.portable_browser, portable)
                    self.assertFalse(saved.enable_proxinject)
                    self.assertEqual(saved.upstream_proxy, "http://127.0.0.1:8080")

    def test_invalid_port_keeps_dialog_open_and_previous_settings_intact(self):
        for language in ("EN", "ZHS"):
            win = self.open_dialog(language=language, mitm_port=12000)
            before = self.path.read_bytes()
            for value in ("", "  ", "abc", "12.34", "10_999", "999", "65536", "9" * 5000):
                with self.subTest(language=language, value=value[:10]):
                    win.mitm_port_var.set(value)
                    self.messages.reset_mock()
                    gui.SettingsWindow._on_save(win)
                    self.messages.showerror.assert_called_once_with(
                        "⚠", win.st.lan().MITM_PORT_ERROR_PROMPT, parent=win)
                    win.destroy.assert_not_called()
                    self.assertFalse(win.exit_save)
                    self.assertEqual(win.st.mitm_port, 12000)
                    self.assertEqual(self.path.read_bytes(), before)

"""Only a matching local replay can be saved, without store traffic on startup."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from game import replay_export as replay
from game.browser import GameBrowser
from game.browser_launch import candidates


class ReplayFilesTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "便携 & 100%"
        self.root.mkdir()
        self.enterContext(patch.object(replay.utils, "sub_folder", return_value=self.root))
        self.page = Mock(url="https://game.maj-soul.com/1/")
        self.page.main_frame.url = self.page.url
        self.source = {"page": self.page, "frame": self.page.main_frame}
        self.payload = json.dumps(dict(ref="sample", ver="2.3", ratingc="PF4", log=[[[]] * 17]))
        self.start = self.enterContext(patch.object(replay.os, "startfile", create=True))
        self.files = replay._ReplayFiles(self.page, lambda action: action())

    async def action(self, verb, payload=""):
        return await self.files.dispatch(self.source, self.files.key, verb, payload)

    def test_only_install_local_script_and_binding_on_startup(self):
        replay.attach_replay_export(self.page, Mock())
        self.page.expose_binding.assert_called_once()
        name, handler = self.page.expose_binding.call_args.args
        script = self.page.add_init_script.call_args.kwargs["script"]
        self.assertIn(name, script)
        self.assertIn(handler.__self__.key, script)
        self.assertNotIn("COPILOT_REPLAY_HOST", script)
        self.assertNotIn(handler.__self__.key, replay.script_path().read_text(encoding="utf-8"))
        self.page.goto.assert_not_called()
        self.page.on.assert_not_called()
        self.assertFalse((self.root / "replays").exists())

    async def test_save_uses_actual_file_and_keeps_both_copies(self):
        with patch.object(replay, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "20261218-010000"
            first = await self.action("save", self.payload)
            second = await self.action("save", self.payload)
        self.assertEqual(first, {"ok": True, "name": "20261218-010000-sample.json"})
        self.assertEqual(second, {"ok": True, "name": "20261218-010000-sample-1.json"})
        for item in [first, second]:
            self.assertEqual(replay._checked_file(item["name"]).read_text(encoding="utf-8"), self.payload)
        self.assertTrue((await self.action("open"))["ok"])
        tab = self.page.context.new_page.return_value
        self.assertEqual(tab.goto.call_args.args[0], (self.root / "replays" / second["name"]).as_uri())
        tab.bring_to_front.assert_called_once()
        self.assertTrue((await self.action("folder"))["ok"])
        self.start.assert_called_once_with(self.root / "replays")
        self.page.goto.assert_not_called()

    async def test_can_open_previous_074_replay_after_restart(self):
        folder = replay.replay_folder()
        old = folder / "20261217-235959-sample.json"
        old.write_text(self.payload, encoding="utf-8")
        (folder / "unrelated.json").write_text(self.payload, encoding="utf-8")
        (folder / "20261218-090000-different.json").write_text(self.payload, encoding="utf-8")
        (folder / "20261218-100000-sample.json").write_text("{}", encoding="utf-8")
        self.assertEqual(await self.action("last"), {"ok": True, "name": old.name})
        self.assertTrue((await self.action("open"))["ok"])
        self.assertEqual(self.page.context.new_page.return_value.goto.call_args.args[0], old.as_uri())
        old.unlink()
        self.assertFalse((await self.action("open"))["ok"])
        self.page.context.new_page.assert_called_once()
        self.assertTrue((await self.action("folder"))["ok"])
        self.assertEqual(await self.action("last"), {"ok": True, "name": ""})

    async def test_not_a_general_purpose_file_or_shell_api(self):
        for verb, payload in [("open", "../a.json"), ("folder", "C:/"), ("exec", ""), ("last", "*")]:
            self.assertFalse((await self.action(verb, payload))["ok"])
        for source, key in [({"page": self.page, "frame": Mock(url=self.page.url)}, self.files.key),
                            ({"page": Mock(), "frame": self.page.main_frame}, self.files.key),
                            (self.source, "wrong")]:
            self.assertFalse((await self.files.dispatch(source, key, "save", self.payload))["ok"])
        for url in ("https://game.maj-soul.com.evil.invalid/", "http://game.maj-soul.com/",
                    "https://majsoul.union-game.com/other/", "https://game.maj-soul.com:444/"):
            self.page.url = self.page.main_frame.url = url
            self.assertFalse((await self.action("folder"))["ok"])
            self.assertFalse((await self.action("save", self.payload))["ok"])
        self.start.assert_not_called()
        self.page.context.new_page.assert_not_called()
        self.assertFalse((self.root / "replays").exists())

    def test_invalid_content_is_not_persisted(self):
        for payload in ["{", "[]", self.payload.replace("sample", "../invalid"), None,
                        self.payload.replace("PF4", "PF5"), self.payload.replace("[], ", "")]:
            with self.assertRaises(ValueError):
                replay._persist(payload)
        with patch.object(replay, "_MAX_JSON", 4), self.assertRaises(ValueError):
            replay._persist(self.payload)
        self.assertFalse((self.root / "replays").exists())

    async def test_folder_works_before_downloading_and_reports_os_error(self):
        self.start.side_effect = PermissionError("denied")
        self.assertFalse((await self.action("folder"))["ok"])
        self.assertTrue((self.root / "replays").is_dir())
        self.assertEqual(self.start.call_args.args[0], self.root / "replays")
        self.assertFalse((await self.action("open"))["ok"])
        self.page.context.new_page.assert_not_called()

    def test_symlink_is_not_followed(self):
        try:
            (self.root / "replays").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("This Windows account cannot create test symlinks")
        with self.assertRaises(ValueError):
            replay._persist(self.payload)
        self.assertFalse(list(self.root.glob("*.json")))

    async def test_replaced_file_is_revalidated_before_opening(self):
        item = await self.action("save", self.payload)
        (self.root / "replays" / item["name"]).write_text("<html>", encoding="utf-8")
        self.assertFalse((await self.action("open"))["ok"])
        self.page.context.new_page.assert_not_called()


class ExtensionSetupTest(TestCase):
    def test_persistent_profiles_only_with_opt_in(self):
        browser = GameBrowser(1920, 1080)
        chromium = Mock()
        self.enterContext(patch.object(browser, "_profile", return_value="mock"))
        for opted_in in (True, False):
            for attempt in candidates(True, (), store_extensions=opted_in):
                browser._launch_context(chromium, None, attempt)
                params = chromium.launch_persistent_context.call_args.kwargs
                self.assertEqual("--disable-extensions" in params["ignore_default_args"],
                                 opted_in and not attempt.recovery)
                self.assertTrue(params["accept_downloads"])
                self.assertTrue(params["chromium_sandbox"])
        self.assertFalse(browser.open_replay_setup("store"))

    def test_only_explicit_setup_and_official_extension_can_prompt(self):
        for engine, url, addon in (("Edge", replay.EDGE_STORE, replay.EDGE_ID),
                                   ("Chrome", replay.CHROME_STORE, replay.CHROME_ID)):
            context = Mock(service_workers=[])
            setup = replay.ReplaySetup(context, engine)
            with patch.object(replay, "monotonic", return_value=100) as now:
                setup.poll()
                context.new_page.assert_not_called()
                with self.assertRaises(ValueError):
                    setup.open("other")
                setup.open("store")
                goto = context.new_page.return_value.goto
                self.assertEqual(goto.call_args.args[0], url)
                context.service_workers = [Mock(url=f"https://{addon}/sw.js")]
                setup.poll()
                self.assertFalse(setup.ready_at)
                context.service_workers = [Mock(url=f"chrome-extension://{addon}/sw.js")]
                setup.poll()
                self.assertEqual(goto.call_count, 1)
                now.return_value += 3
                setup.poll()
                setup.poll()
                self.assertEqual(goto.call_count, 2)
                self.assertEqual(goto.call_args.args[0], replay.SCRIPT_URL)
                self.assertTrue(replay.SCRIPT_URL.endswith("/resources/" + replay.SCRIPT))

    def test_import_button_and_timeout_cancel_pending_prompt(self):
        context = Mock(service_workers=[Mock(url=f"chrome-extension://{replay.EDGE_ID}/sw.js")])
        setup = replay.ReplaySetup(context, "Edge")
        with patch.object(replay, "monotonic", return_value=100) as now:
            setup.open("store")
            setup.poll()
            now.return_value += 181
            setup.poll()
            self.assertEqual(context.new_page.call_count, 1)
            setup.open("store")
            setup.open("script")
            now.return_value += 3
            setup.poll()
            self.assertEqual(context.new_page.call_count, 3)
        self.assertEqual(context.new_page.return_value.goto.call_args.args[0], replay.SCRIPT_URL)

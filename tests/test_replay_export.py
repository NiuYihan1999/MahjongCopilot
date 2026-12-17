"""Only a matching local replay can be saved, without store traffic on startup."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from game import replay_export as replay
from game.browser import GameBrowser
from game.browser_launch import candidates


class ReplayFilesTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(replay.utils, "sub_folder", return_value=self.root))
        self.page = Mock(url="https://game.maj-soul.com/1/")
        self.source = self.root / "download"
        self.payload = json.dumps(dict(ref="sample", ver="2.3", ratingc="PF4", log=[[[]] * 17]))
        self.source.write_text(self.payload, encoding="utf-8")
        self.item = Mock(url="blob:https://game.maj-soul.com/local",
                         suggested_filename="MahjongSoul-sample.json")
        self.item.path.return_value = self.source

    def test_only_local_page_init_and_one_callback(self):
        replay.attach_replay_export(self.page)
        self.page.add_init_script.assert_called_once_with(path=replay.script_path())
        self.assertTrue(replay.script_path().is_file())
        self.assertEqual(self.page.on.call_args.args[0], "download")
        self.page.goto.assert_not_called()
        self.assertFalse((self.root / "replays").exists())
        callback = self.page.on.call_args.args[1]
        with patch.object(replay, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "20261218-010000"
            callback(self.item)
            callback(self.item)
        files = sorted((self.root / "replays").iterdir())
        self.assertEqual(len(files), 2)
        for entry in files:
            self.assertEqual(entry.read_text(encoding="utf-8"), self.payload)
        self.assertIn("已保存到 replays/", self.page.evaluate.call_args.args[1])

    def test_unrelated_downloads_are_never_accessed(self):
        for page, url, name in (
            ("https://game.maj-soul.com.evil.invalid/", self.item.url, self.item.suggested_filename),
            ("http://game.maj-soul.com/", self.item.url, self.item.suggested_filename),
            ("https://majsoul.union-game.com/other/", self.item.url, self.item.suggested_filename),
            (self.page.url, "https://game.maj-soul.com/file", self.item.suggested_filename),
            (self.page.url, "blob:https://game.maj-soul.com.invalid/file", self.item.suggested_filename),
            (self.page.url, self.item.url, "MahjongSoul-../../abc.json"),
            (self.page.url, self.item.url, "other.json"),
        ):
            with self.subTest(page=page, url=url, name=name):
                item = Mock(url=url, suggested_filename=name)
                replay._on_download(Mock(url=page), item)
                item.path.assert_not_called()
        self.assertFalse((self.root / "replays").exists())

    def test_invalid_content_is_not_persisted(self):
        for payload in ["{", "[]", self.payload.replace("sample", "different"),
                        self.payload.replace("PF4", "PF5"), self.payload.replace("[], ", "")]:
            self.source.write_text(payload, encoding="utf-8")
            with self.assertRaises(ValueError):
                replay._persist(self.source, "sample")
        with patch.object(replay, "_MAX_JSON", 4), self.assertRaises(ValueError):
            replay._persist(self.source, "sample")
        self.assertFalse((self.root / "replays").exists())

    def test_symlink_is_not_followed(self):
        try:
            (self.root / "replays").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("This Windows account cannot create test symlinks")
        with self.assertRaises(ValueError):
            replay._persist(self.source, "sample")
        self.assertFalse(list(self.root.glob("*.json")))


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

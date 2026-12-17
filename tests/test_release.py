"""No network, executable, or OS changes in release tests."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch
import zipfile

from common.settings import Settings
import portable_install as install
import release_package as pkg
from updater import Updater, UpdateStatus, download_release, fetch_latest


def make_zip(version="0.10.0", extra=()):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as arc:
        for name in install.APP_ITEMS:
            if name in install._DIRS:
                name += "/file"
            arc.writestr(name, version)
        for name in extra:
            arc.writestr(name, b"x")
    return buffer.getvalue()


def response(status, data=None, redirect=None, chunks=()):
    result = Mock(status_code=status, is_redirect=bool(redirect))
    result.headers = {"Location": redirect}
    result.__enter__ = Mock(return_value=result)
    result.__exit__ = Mock(return_value=False)
    result.json.return_value = data
    result.iter_content.return_value = chunks
    return result


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("common.utils.sub_folder", return_value=self.root))
        (self.root / "version").write_text("0.7.0")
        self.data = make_zip()
        self.url = pkg.RELEASES + "/download/v0.10.0/" + pkg.ARCHIVE
        self.asset = dict(name=pkg.ARCHIVE, state="uploaded", size=len(self.data),
                          digest="sha256:" + hashlib.sha256(self.data).hexdigest(),
                          browser_download_url=self.url)
        self.meta = dict(tag_name="v0.10.0", draft=False, prerelease=False, assets=[self.asset])
        self.archive = self.root / pkg.ARCHIVE

    def test_version_order_and_no_downgrades(self):
        self.assertGreater(pkg.version_tuple("0.10.0"), pkg.version_tuple("0.9.99"))
        for invalid in ["1", "v0.9.9", "0.7.0-rc1", "0.-1.2", "../abc", ""]:
            with self.assertRaises(ValueError):
                pkg.version_tuple(invalid)
        (self.root / "version").write_text("0.11.0")
        up = Updater()
        with patch("updater.requests.get", return_value=response(200, self.meta)), \
                patch.object(threading.Thread, "start", threading.Thread.run):
            up.check_update()
        self.assertEqual(up.update_status, UpdateStatus.NO_UPDATE)

    def test_only_official_stable_archive_is_accepted(self):
        for change in [dict(prerelease=True), dict(draft=True), dict(tag_name="v0.10.0-rc"),
                       dict(assets=[]), dict(assets=[self.asset, self.asset])]:
            with self.assertRaises(ValueError):
                pkg.parse_release(self.meta | change)
        for change in [dict(digest=None), dict(digest="sha256:abc"), dict(size=-1),
                       dict(size=pkg.MAX_BYTES + 1), dict(state="new"),
                       dict(browser_download_url="https://github.com/other/package.zip")]:
            with self.assertRaises(ValueError):
                pkg.parse_release(self.meta | {"assets": [self.asset | change]})

    def test_no_release_and_old_update_url(self):
        settings = self.root / "settings.json"
        settings.write_text(json.dumps({"update_url": "https://untrusted.invalid", "model_file": "my.pth"}))
        self.assertTrue(Settings().portable_browser)
        self.assertNotIn("update_url", json.loads(settings.read_text()))
        with patch("updater.requests.get", return_value=response(404)) as get:
            self.assertIsNone(fetch_latest())
        self.assertEqual(get.call_args.args[0], pkg.LATEST)

    def test_reject_untrusted_redirect_before_following(self):
        for url in ("https://example.com/a", "http://github.com/a", "https://github.com@example.org/a"):
            with patch("updater.requests.get", return_value=response(302, redirect=url)) as get:
                with self.assertRaises(ValueError):
                    download_release(pkg.parse_release(self.meta), self.archive, Mock())
                get.assert_called_once()
                self.assertFalse(self.archive.exists())

    def test_size_and_digest_are_checked(self):
        for chunk in [self.data[:-1], self.data + b"x", b"x" + self.data[1:]]:
            with self.assertRaises(ValueError):
                pkg.save_verified([chunk], self.archive, pkg.parse_release(self.meta), Mock())
            self.archive.unlink()

    def test_reject_windows_paths_and_user_files(self):
        link = zipfile.ZipInfo("_internal/symlink")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ["../settings.json", "_internal/../test", "_internal/C:/dir", "models/x",
                     "resources/dir./data", "resources/aux.txt", "resources/test:ads",
                     "resources/FILE", "browser_data/a", "/absolute", "settings.json",
                     r"_internal/..\data", "libriichi3p/data", link]:
            with self.subTest(name=name):
                self.archive.write_bytes(make_zip(extra=[name]))
                with self.assertRaises(ValueError):
                    pkg.extract_verified(self.archive, self.root / "payload", "0.10.0")
                self.assertFalse((self.root / "payload").exists())

    def test_package_version_must_match(self):
        self.archive.write_bytes(self.data)
        with self.assertRaises(ValueError):
            pkg.extract_verified(self.archive, self.root / "payload", "0.11.0")

    def test_source_never_replaces_python(self):
        up = Updater()
        up.update_status = UpdateStatus.NEW_VERSION
        with patch("updater.requests.get") as get:
            up.prepare_update()
            get.assert_not_called()
            self.assertEqual(up.update_status, UpdateStatus.ERROR)

    def test_end_to_end_download_requires_explicit_install(self):
        # Leave pathlib's native platform alone when emulating the frozen build.
        up = Updater()
        replies = [response(200, self.meta),
                   response(302, redirect="https://release-assets.githubusercontent.com/signed"),
                   response(200, chunks=[self.data[:10], self.data[10:]])]
        with patch("updater.requests.get", side_effect=replies) as get, \
                patch("updater.sys", platform="win32", frozen=True, executable=str(self.root / install.EXE)), \
                patch.object(threading.Thread, "start", threading.Thread.run), \
                patch.object(install, "launch_install") as launch:
            up.check_update()
            self.assertEqual(up.update_status, UpdateStatus.NEW_VERSION)
            self.assertEqual(get.call_count, 1)
            up.prepare_update()
            self.assertEqual(up.update_status, UpdateStatus.PREPARED)
            self.assertIn("100%", up.dl_progress)
            self.assertEqual(set(p.name for p in up.payload.iterdir()), set(install.APP_ITEMS))
            self.assertFalse((up.payload.parent / pkg.ARCHIVE).exists())
            payload = up.payload
            launch.assert_not_called()
            up.start_update()
            launch.assert_called_once_with(payload)
            self.assertEqual(up.update_status, UpdateStatus.RESTART)

"""Test updates from real ZIP bytes without a network, a GUI or an installed app."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED

from delta_update import LocalChange, make_plan, read_manifest, stage_update
from gui.help_window import _update_offer
import portable_install as installer
from range_reader import RangeUnsupported
from release_package import ARCHIVE, MANIFEST, RELEASES, parse_release
from scripts.build_manifest import build_manifest, verify_manifest
from updater import UpdateStatus, Updater


def sha(data):
    return hashlib.sha256(data).hexdigest()


def response(data):
    reply = Mock(status_code=200, is_redirect=False)
    reply.__enter__ = Mock(return_value=reply)
    reply.__exit__ = Mock(return_value=False)
    reply.iter_content.return_value = [data]
    return reply


class ZipReader:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def chunks(self, offset, length):
        self.calls.append((offset, length))
        data = self.content[offset:offset + length]
        for i in range(0, length, 41):
            yield data[i:i + 41]


class DeltaTest(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "portable"
        self.stage = self.root / ".updates" / "work"
        self.stage.mkdir(parents=True)
        self.target = self.stage / "payload"
        self.archive = base / ARCHIVE
        self.version = "0.7.3"
        self.files = {
            installer.EXE: b"NEW exe",
            "LICENSE": b"new license",
            "_internal/torch/runtime.dll": b"A" * 2100000,
            "_internal/browser/chrome.exe": b"large browser",
            "resources/menu.png": b"menu",
            "resources/提示.png": b"new",
            "liqi_proto/events.json": b"{}",
            "proxinject/library.dll": b"x",
            "_internal/empty": b"",
            "version": self.version.encode("ascii"),
        }
        with ZipFile(self.archive, "w") as z:
            for name, data in self.files.items():
                info = ZipInfo(name)
                info.extra = b"\x99\x99\x02\x00xx"
                info.compress_type = ZIP_STORED if name == "resources/menu.png" else ZIP_DEFLATED
                z.writestr(info, data)
        self.content = self.archive.read_bytes()
        self.raw = build_manifest(self.archive, self.version, sha(self.content))
        self.meta = dict(tag_name="v0.7.3", draft=False, prerelease=False,
                         assets=[self.asset(ARCHIVE, self.content), self.asset(MANIFEST, self.raw)])
        self.release = parse_release(self.meta)
        self.reader = ZipReader(self.content)
        for name, data in self.files.items():
            dest = self.root / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(data)
        (self.root / "version").write_bytes(b"0.7.0")
        (self.root / installer.EXE).write_bytes(b"OLD exe")  # Same length, other hash.
        (self.root / "resources/提示.png").unlink()
        (self.root / "resources/old.png").write_bytes(b"obsolete")
        for name in ["models/mine", "browser_data/Default/prefs", "settings.json"]:
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"mine")
        self.plan = make_plan(self.root, self.release, self.raw)

    def test_build_validates_every_range(self):
        self.stage_payload()
        verify_manifest(self.archive, self.version, sha(self.content), self.target, self.raw)

    def asset(self, name, data):
        return dict(name=name, state="uploaded", size=len(data), digest="sha256:" + sha(data),
                    browser_download_url=f"{RELEASES}/download/v{self.version}/{name}")

    def stage_payload(self):
        stage_update(self.root, self.target, self.plan, self.reader, Mock())

    def test_only_missing_or_changed_files_transfer_even_across_versions(self):
        self.assertEqual([f.path for f in self.plan.changed], [installer.EXE, "resources/提示.png", "version"])
        self.stage_payload()
        self.assertEqual(self.reader.calls, [(f.offset, f.compressed) for f in self.plan.changed])
        self.assertEqual(self.plan.download_size, sum(n for _, n in self.reader.calls))
        self.assertFalse(make_plan(self.target, self.release, self.raw).changed)
        self.assertEqual({p.relative_to(self.target).as_posix(): p.read_bytes()
                          for p in self.target.rglob("*") if p.is_file()}, self.files)
        self.assertEqual((self.root / installer.EXE).read_bytes(), b"OLD exe")
        with patch.object(installer, "_start") as launch:
            installer._apply(self.root, self.target)
            launch.assert_called_once_with(self.root)
        self.assertFalse((self.root / "resources/old.png").exists())
        for name in ["models/mine", "browser_data/Default/prefs", "settings.json"]:
            self.assertEqual((self.root / name).read_bytes(), b"mine")

    def test_missing_directory_and_empty_file(self):
        (self.root / "LICENSE").unlink()
        (self.root / "proxinject/library.dll").unlink()
        (self.root / "proxinject").rmdir()
        (self.root / "_internal/empty").unlink()
        self.plan = make_plan(self.root, self.release, self.raw)
        self.stage_payload()
        self.assertEqual(len(self.reader.calls), len(self.plan.changed) - 1)
        with patch.object(installer, "_start"):
            installer._apply(self.root, self.target)
        self.assertFalse(make_plan(self.root, self.release, self.raw).changed)

    def test_no_changes_download_nothing(self):
        self.stage_payload()
        same = make_plan(self.target, self.release, self.raw)
        self.assertEqual(same.download_size, 0)
        reader = Mock()
        stage_update(self.target, self.stage / "another", same, reader, Mock())
        reader.chunks.assert_not_called()

    def test_changed_local_data_between_scan_and_install_aborts(self):
        (self.root / "resources/menu.png").write_bytes(b"MENU")
        with self.assertRaises(LocalChange):
            self.stage_payload()
        self.assertEqual((self.root / "version").read_bytes(), b"0.7.0")

    def test_bad_manifest_metadata_is_never_downgraded(self):
        archive, manifest = self.meta["assets"]
        for bad in [[archive, manifest, manifest], [archive, manifest | {"size": 100_000_000}],
                    [archive, manifest | {"browser_download_url": "https://github.com/other"}],
                    [archive, manifest | {"digest": None}]]:
            with self.assertRaises(ValueError):
                parse_release(self.meta | {"assets": bad})
        for raw in (self.raw[1:], self.raw.replace(b"NEW", b"old") + b" "):
            with self.assertRaises(ValueError):
                read_manifest(raw, self.release)

    def test_unsafe_manifests_fail_before_writes(self):
        def invalid(doc):
            data = json.dumps(doc).encode()
            asset = replace(self.release.manifest, size=len(data), checksum=sha(data))
            with self.assertRaises(ValueError):
                read_manifest(data, replace(self.release, manifest=asset))
        src = json.loads(self.raw)
        for key, value in [("format", True), ("archive_sha256", "f"*64), ("version", "9.9.9"),
                           ("archive_size", 1), ("files", src["files"][:-1])]:
            invalid(src | {key: value})
        for key, value in [("offset", -1), ("offset", True), ("compressed", self.release.size),
                           ("size", 10**12), ("method", 14), ("sha256", "0"), ("offset", 0)]:
            doc = json.loads(self.raw)
            doc["files"][1][key] = value
            invalid(doc)
        for name in ["settings.json", "_internal/../bad", "resources/aux.png", "resources/e:ads",
                     "resources/MENU.png", "resources/menu.png/child", "/abs", "models/mine",
                     "resources/end.", "resources/dir/", "resources/a\x00b", "browser_data/x"]:
            doc = json.loads(self.raw)
            doc["files"][5]["path"] = name
            invalid(doc)
        self.assertFalse(self.target.exists())

    def test_refuses_parent_link(self):
        target = self.root / "_internal/torch"
        new = self.root.parent / "external"
        target.rename(new)
        try:
            target.symlink_to(new, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(ValueError):
            make_plan(self.root, self.release, self.raw)

    def test_missing_large_and_stored_members(self):
        (self.root / "_internal/torch/runtime.dll").unlink()
        (self.root / "resources/menu.png").unlink()
        self.plan = make_plan(self.root, self.release, self.raw)
        self.stage_payload()
        self.assertFalse(make_plan(self.target, self.release, self.raw).changed)

    def test_size_bound_on_inflater(self):
        first = self.plan.changed[0]
        self.plan = replace(self.plan, changed=(replace(first, size=2),))
        with self.assertRaises(ValueError):
            self.stage_payload()

    def updater(self):
        self.enterContext(patch("common.utils.sub_folder", return_value=self.root))
        self.enterContext(patch.object(threading.Thread, "start", threading.Thread.run))
        self.enterContext(patch("updater.sys", platform="win32", frozen=True, executable=str(self.root / installer.EXE)))
        metadata = response(b"")
        metadata.json.return_value = self.meta
        self.get = self.enterContext(patch("updater.requests.get", side_effect=[metadata, response(self.raw)]))
        reader = self.enterContext(patch("updater.RangeReader"))
        reader.return_value.__enter__.return_value = self.reader
        up = Updater()
        up.check_update()
        return up

    def test_only_metadata_and_manifest_before_explicit_download(self):
        up = self.updater()
        self.assertEqual(up.update_status, UpdateStatus.NEW_VERSION)
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(self.get.call_args.args[0], self.release.manifest.url)
        self.assertFalse(self.reader.calls)
        self.assertIn("更新 3 个文件", _update_offer(up, True)[1])
        self.assertIn("3 files", _update_offer(up, False)[1])
        up.prepare_update()
        self.assertEqual(up.update_status, UpdateStatus.PREPARED)
        self.assertEqual(self.get.call_count, 2)
        self.assertIn("100%", up.dl_progress)
        self.assertFalse(make_plan(up.payload, self.release, self.raw).changed)
        with patch.object(installer, "launch_install") as launch:
            payload = up.payload
            up.start_update()
            launch.assert_called_once_with(payload)

    def test_ignored_range_stops_without_full_fallback(self):
        up = self.updater()
        self.reader.chunks = Mock(side_effect=RangeUnsupported())
        up.prepare_update()
        self.assertEqual(up.update_status, UpdateStatus.ERROR)
        self.assertIn("分段", up.update_exception)
        self.assertEqual(self.get.call_count, 2)
        self.assertFalse(list((self.root / ".updates").glob("release-*")))

    def test_staged_tampering_prevents_helper_launch(self):
        up = self.updater()
        up.prepare_update()
        (up.payload / installer.EXE).write_bytes(b"BAD exe")
        with patch.object(installer, "launch_install") as launch:
            up.start_update()
            launch.assert_not_called()
        self.assertEqual(up.update_status, UpdateStatus.ERROR)

    def test_bad_bytes_abort_and_discard_stage(self):
        up = self.updater()
        start = up.plan.changed[0].offset
        self.reader.content = self.content[:start] + bytes(len(self.content) - start)
        up.prepare_update()
        self.assertEqual(up.update_status, UpdateStatus.ERROR)
        self.assertIsNone(up.payload)
        self.assertEqual((self.root / "version").read_bytes(), b"0.7.0")
        self.assertFalse(list((self.root / ".updates").glob("release-*")))

    def test_no_manifest_download_when_current(self):
        (self.root / "version").write_text("0.7.3")
        up = self.updater()
        self.assertEqual(up.update_status, UpdateStatus.NO_UPDATE)
        self.get.assert_called_once()

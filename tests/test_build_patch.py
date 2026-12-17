"""Exercise manual upgrades without running the packaged application."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from portable_install import EXE
from scripts import build_patch


BASE = {
    "version": b"0.7.2\r\n",
    EXE: b"old",
    "_internal/lib.dll": b"shared dependency",
    "resources/icon.png": b"icon",
    "liqi_proto/liqi.json": b"{}",
    "proxinject/z.dll": b"library",
    "LICENSE": b"license",
}
NEXT = BASE | {"version": b"0.10.0\n", EXE: b"new", "_internal/new/empty": b""}


def write_package(path, files, extra=()):
    with ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        for entry in extra:
            archive.writestr(entry, b"")


class BuildPatchTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.old = self.root / "old.zip"
        self.new = self.root / "new.zip"
        self.output = self.root / "manual patch.zip"
        write_package(self.old, BASE)
        write_package(self.new, NEXT)

    def run_cli(self):
        return subprocess.run(
            [sys.executable, build_patch.__file__, self.old, self.new, self.output],
            cwd=self.root, capture_output=True, check=True, text=True,
        ).stdout

    def test_only_changed_files_and_overlay_matches_release(self):
        write_package(self.new, NEXT, ["_internal/", "_internal/new/"])
        log = self.run_cli()
        self.assertIn("0.7.2 -> 0.10.0", log)
        self.assertIn("2 modified, 1 added, 5 unchanged", log)
        self.assertIn(EXE, log)
        self.assertIn(hashlib.sha256(self.output.read_bytes()).hexdigest(), log)
        install = self.root / "app"
        with ZipFile(self.old) as old, ZipFile(self.output) as overlay:
            self.assertCountEqual(overlay.namelist(), ["version", EXE, "_internal/new/empty"])
            old.extractall(install)
            overlay.extractall(install)
        self.assertEqual({f.relative_to(install).as_posix(): f.read_bytes()
                          for f in install.rglob("*") if f.is_file()}, NEXT)

    def test_removal_or_rename_skips_patch_but_not_release(self):
        for name in [None, "resources/ICON.png", "resources/icon.png/child"]:
            with self.subTest(name=name):
                files = NEXT.copy()
                data = files.pop("resources/icon.png")
                files["resources/other.png"] = b"other"
                if name:
                    files[name] = data
                write_package(self.new, files)
                self.assertIn("cannot remove", self.run_cli())
                self.assertFalse(self.output.exists())

    def test_invalid_versions_and_incomplete_packages(self):
        for version in (b"0.7.2", b"0.7.1", b"v0.10.0", b"0.10.0-beta", b" " * 65 + b"0.10.0"):
            with self.subTest(version=version):
                write_package(self.new, NEXT | {"version": version})
                with self.assertRaises(ValueError):
                    build_patch.build_patch(self.old, self.new, self.output)
                self.assertFalse(self.output.exists())
        for name in ["version", EXE, "LICENSE", "proxinject/z.dll"]:
            with self.subTest(name=name):
                write_package(self.new, {key: value for key, value in NEXT.items() if key != name})
                with self.assertRaisesRegex(ValueError, "Incomplete"):
                    build_patch.build_patch(self.old, self.new, self.output)
                self.assertFalse(self.output.exists())

    def test_invalid_paths_in_either_input(self):
        link = ZipInfo("_internal/link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        junction = ZipInfo("_internal/junction")
        junction.external_attr = stat.FILE_ATTRIBUTE_REPARSE_POINT
        bad = [
            ["../settings.json"], ["settings.json"], ["_internal/../dll"],
            ["resources/aux.txt"], ["resources/a."], ["resources/a:stream"],
            ["resources/ICON.png"], ["resources/icon.png/file"],
            ["_internal/a/file", "_internal/A/other"], ["_internal/empty/"],
            [link], [junction],
        ]
        for archive, files in [(self.old, BASE), (self.new, NEXT)]:
            for extra in bad:
                with self.subTest(archive=archive, extra=extra):
                    write_package(archive, files, extra)
                    with self.assertRaises(ValueError):
                        build_patch.build_patch(self.old, self.new, self.output)
                    self.assertFalse(self.output.exists())
            with self.assertWarns(UserWarning):
                write_package(archive, files, ["version"])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                build_patch.build_patch(self.old, self.new, self.output)
            write_package(archive, files)

    def test_corrupt_unchanged_member_is_not_trusted(self):
        self.old.write_bytes(self.old.read_bytes().replace(b"shared dependency", b"broken dependency"))
        self.assertIn("Skipping manual patch", self.run_cli())
        self.assertFalse(self.output.exists())

    def test_readback_failure_never_publishes_a_partial_patch(self):
        with redirect_stdout(StringIO()), patch.object(build_patch.shutil, "copyfileobj"):
            with self.assertRaisesRegex(ValueError, "verification failed"):
                build_patch.build_patch(self.old, self.new, self.output)
        self.assertEqual(set(self.root.iterdir()), {self.new, self.old})

    def test_prevent_overwriting_inputs(self):
        for path in [self.old, self.new]:
            with self.assertRaises(FileExistsError):
                build_patch.build_patch(self.old, self.new, path)

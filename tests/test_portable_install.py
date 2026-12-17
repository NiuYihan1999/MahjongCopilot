"""Fault injection for the portable installer. No real processes or releases."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import portable_install as install


class PortableInstallTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "便携 & 100%"
        self.stage = self.root / ".updates" / "random"
        self.payload = self.stage / "payload"
        self.payload.mkdir(parents=True)
        for folder, version in ((self.root, "old"), (self.payload, "new")):
            for name in install.APP_ITEMS:
                path = folder / name
                if name in install._DIRS:
                    path.mkdir()
                    path /= "data"
                path.write_text(version)
        (self.root / "models").mkdir()
        (self.root / "models" / "bot").write_text("custom")
        (self.root / "settings.json").write_text("{}")
        self.start = self.enterContext(patch.object(install, "_start"))

    def check_tree(self, version):
        for name in install.APP_ITEMS:
            path = self.root / name
            if name in install._DIRS:
                path /= "data"
            self.assertEqual(path.read_text(), version)
        self.assertEqual((self.root / "models" / "bot").read_text(), "custom")
        self.assertEqual((self.root / "settings.json").read_text(), "{}")

    def test_every_move_failure_restores_old_tree_and_restarts(self):
        for failed_move in range(1, 2 * len(install.APP_ITEMS) + 1):
            with self.subTest(failed_move=failed_move):
                count = 0

                def rename(src, dest):
                    nonlocal count
                    count += 1
                    if count == failed_move:
                        raise PermissionError("locked")
                    src.rename(dest)

                with patch.object(install, "_rename", rename), self.assertRaises(PermissionError):
                    install._apply(self.root, self.payload)
                self.check_tree("old")
                self.start.assert_called_once_with(self.root)
                self.start.reset_mock()
                shutil.rmtree(self.stage / "backup")
                shutil.rmtree(self.stage / "incoming")

    def test_failed_restart_rolls_back(self):
        self.start.side_effect = [OSError("cannot start"), None]
        with self.assertRaises(OSError):
            install._apply(self.root, self.payload)
        self.check_tree("old")
        self.assertEqual(self.start.call_count, 2)

    def test_failed_rollback_preserves_backup(self):
        def rename(src, dest):
            if src.name == "_internal" or src.parent.name == "backup":
                raise PermissionError()
            src.rename(dest)

        with patch.object(install, "_rename", rename), self.assertRaises(install._RollbackError):
            install._apply(self.root, self.payload)
        install.cleanup_updates(self.root)
        self.assertEqual((self.stage / "backup" / install.EXE).read_text(), "old")
        self.start.assert_not_called()

    def test_invalid_payload_never_starts(self):
        with patch.object(install, "_app_dir", return_value=self.root):
            with self.assertRaises(ValueError):
                install.launch_install(self.root / "payload")
            (self.payload / "settings.json").write_text("untrusted")
            with self.assertRaises(ValueError):
                install.launch_install(self.payload)
        self.start.assert_not_called()

    def test_reject_links_and_skip_cleanup_of_linked_stages(self):
        linked = self.stage.parent / "linked"
        try:
            linked.symlink_to(self.stage, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Cannot create symlinks: {error}")
        with patch.object(install, "_app_dir", return_value=self.root), self.assertRaises(ValueError):
            install.launch_install(linked / "payload")
        self.start.assert_not_called()
        linked.unlink()
        self.stage.rename(self.root / "elsewhere")
        linked.symlink_to(self.root / "elsewhere", target_is_directory=True)
        (linked / install._DONE).write_text("42")
        install.cleanup_updates(self.root)
        self.assertTrue((linked / "payload" / install.EXE).exists())

    def test_failed_helper_does_not_authorize_update(self):
        self.start.return_value.poll.return_value = 1
        with patch.object(install, "_app_dir", return_value=self.root), self.assertRaises(RuntimeError):
            install.launch_install(self.payload)
        self.assertFalse((self.stage / "go").exists())
        self.check_tree("old")

    def test_handshake_requires_live_parent_and_approval(self):
        def ready(*args):
            (self.stage / "request").rename(self.stage / "ready")

        self.start.side_effect = ready
        with patch.object(install, "_app_dir", return_value=self.root):
            install.launch_install(self.payload)
        self.start.assert_called_once_with(self.payload, "--apply-update", str(os.getpid()))
        self.assertEqual((self.stage / "go").read_text(), str(os.getpid()))

    def helper(self, wait):
        api = Mock(WAIT_OBJECT_0=0)
        api.WaitForSingleObject.side_effect = wait
        self.enterContext(patch.dict(sys.modules, {"_winapi": api, "msvcrt": Mock()}))
        self.enterContext(patch.object(install, "_app_dir", return_value=self.payload))
        self.enterContext(patch.object(sys, "argv", [install.EXE, "--apply-update", "42"]))
        self.enterContext(patch.object(os, "getppid", return_value=42))
        (self.stage / "request").write_text("42")
        return api

    def test_wait_timeout_leaves_root_untouched(self):
        api = self.helper(lambda *_: 258)
        self.assertEqual(install.run_helper(), 1)
        api.OpenProcess.assert_called_once_with(0x00100000, False, 42)
        api.CloseHandle.assert_called_once_with(api.OpenProcess.return_value)
        self.start.assert_not_called()
        self.check_tree("old")

    def test_wrong_pid_and_missing_approval_are_rejected(self):
        api = self.helper(lambda *_: 0)
        with patch.object(os, "getppid", return_value=41):
            self.assertEqual(install.run_helper(), 1)
            api.OpenProcess.assert_not_called()
        self.assertEqual(install.run_helper(), 1)
        self.start.assert_not_called()
        self.check_tree("old")

    def test_success_and_cleanup_retries_locked_stage(self):
        def approve(*args):
            (self.stage / "ready").rename(self.stage / "go")
            return 0

        self.helper(approve)
        self.assertEqual(install.run_helper(), 0)
        self.start.assert_called_once_with(self.root)
        self.check_tree("new")
        other = self.stage.parent / "unrelated" / "payload"
        other.mkdir(parents=True)
        with patch.object(shutil, "rmtree", side_effect=PermissionError()):
            install.cleanup_updates(self.root)
        self.assertTrue(self.stage.exists())
        install.cleanup_updates(self.root)
        self.assertFalse(self.stage.exists())
        self.assertTrue(other.exists())
        self.check_tree("new")


if __name__ == "__main__":
    unittest.main()

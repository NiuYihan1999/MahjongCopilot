"""Windows onedir updates. This module runs before GUI imports in the staged EXE."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time

EXE = "MahjongCopilot.exe"
_DIRS = ("_internal", "resources", "liqi_proto", "proxinject")
APP_ITEMS = (EXE, *_DIRS, "version", "LICENSE")
_DONE = ".mahjongcopilot-complete"


def _plain(path: Path):
    """Reject symlinks and Windows junctions, including on Python 3.11."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Unexpected link: {path}")
    return info


def _app_dir() -> Path:
    exe = Path(sys.executable)
    if sys.platform != "win32" or not getattr(sys, "frozen", False) or exe.name != EXE:
        raise RuntimeError("Updates require the portable Windows build.")
    _plain(exe)
    return exe.resolve(strict=True).parent


def _validate(root: Path, payload: Path):
    stage = payload.parent
    if payload.name != "payload" or stage.name == ".." or stage.parent != root / ".updates":
        raise ValueError("Invalid update location.")
    for path in (stage.parent, stage, payload):
        _plain(path)
    if {p.name for p in payload.iterdir()} != set(APP_ITEMS):
        raise ValueError("Unexpected update contents.")
    for name in APP_ITEMS:
        for path in (payload / name, root / name):
            try:
                _plain(path)
            except FileNotFoundError:
                # The staged tree must be complete. An older live tree may need repair.
                if path.parent == root and name not in (EXE, "version"):
                    continue
                raise
            if not (path.is_dir() if name in _DIRS else path.is_file()):
                raise ValueError(f"Wrong file type: {path}")


def _start(folder: Path, *args):
    return subprocess.Popen(
        [str(folder / EXE), *args], cwd=folder,
        env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
    )


def launch_install(payload: Path):
    """Return only once the helper has opened a handle to this GUI process."""
    _validate(_app_dir(), payload)
    stage = payload.parent
    ready = stage / "ready"
    if {p.name for p in stage.iterdir()} != {"payload"}:
        raise ValueError("Update directory already used.")
    with (stage / "request").open("x", encoding="ascii") as request:
        request.write(str(os.getpid()))
    helper = _start(payload, "--apply-update", str(os.getpid()))
    deadline = time.monotonic() + 20
    while not ready.exists():
        if helper.poll() is not None:
            raise RuntimeError("Could not start the update helper.")
        if time.monotonic() >= deadline:
            raise TimeoutError("Update helper did not respond.")
        time.sleep(0.05)
    ready.rename(stage / "go")


def _rename(src: Path, dest: Path):
    # A just-exited process or antivirus scanner may briefly keep an open handle.
    for attempt in range(11):
        try:
            src.rename(dest)
            return
        except PermissionError:
            if attempt == 10:
                raise
            time.sleep(0.2)


class _RollbackError(Exception):
    """Backups must be kept for manual recovery."""


def _apply(root: Path, payload: Path):
    """Prepare a full copy before touching the live tree. Publish the EXE last."""
    stage = payload.parent
    backup, incoming = stage / "backup", stage / "incoming"
    moves = []

    def move(source, dest):
        _rename(source, dest)
        moves.append((dest, source))

    def reject_links(folder, names):
        for name in names:
            _plain(Path(folder) / name)
        return ()

    try:
        _validate(root, payload)
        shutil.copytree(payload, incoming, ignore=reject_links)
        backup.mkdir()
        for name in APP_ITEMS:
            if (root / name).exists():
                move(root / name, backup / name)
        for name in reversed(APP_ITEMS):
            move(incoming / name, root / name)
        _start(root)
    except Exception:
        # Never restart a mixture of versions or delete an unrestored backup.
        try:
            for src, dest in reversed(moves):
                _rename(src, dest)
        except OSError as error:
            raise _RollbackError(f"恢复未完成，请保留备份 {backup}\n{error}") from error
        _start(root)
        raise


def run_helper() -> int:
    """Derive all paths from our own EXE. Only our actual parent may request an update."""
    pid = os.getppid()
    if sys.argv[1:] != ["--apply-update", str(pid)] or pid <= 0:
        return 1
    payload = _app_dir()
    stage = payload.parent
    root = stage.parent.parent
    _validate(root, payload)
    request = stage / "request"
    if {p.name for p in stage.iterdir()} != {"payload", "request"}:
        return 1
    _plain(request)
    if request.read_text(encoding="ascii") != str(pid):
        return 1

    import _winapi
    import msvcrt

    # Serialize installers across GUI instances. Closing the file releases the lock.
    with (stage.parent / "install.lock").open("ab") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        try:
            request.rename(stage / "ready")
            if _winapi.WaitForSingleObject(handle, 120_000) != _winapi.WAIT_OBJECT_0:
                return 1
        finally:
            _winapi.CloseHandle(handle)
        if not (stage / "go").exists():
            return 1
        go = stage / "go"
        try:
            _apply(root, payload)
        except Exception as error:
            import ctypes
            if not isinstance(error, _RollbackError):
                go.rename(stage / _DONE)
            ctypes.windll.user32.MessageBoxW(None, str(error), "MahjongCopilot 更新失败", 0x10)
            return 1
        go.rename(stage / _DONE)
        return 0


def cleanup_updates(root: Path):
    """Remove completed stages only. Keep the marker until all locked files are gone."""
    updates = root / ".updates"
    try:
        _plain(updates)
        stages = list(updates.iterdir())
    except (OSError, ValueError):
        return
    for stage in stages:
        try:
            _plain(stage)
            marker = stage / _DONE
            _plain(marker)
            if not marker.is_file() or not marker.read_text(encoding="ascii").isdigit():
                continue
            for name in ("backup", "incoming", "payload"):
                path = stage / name
                if path.exists():
                    _plain(path)
                    shutil.rmtree(path)
            marker.unlink()
            stage.rmdir()
        except (OSError, ValueError):
            continue

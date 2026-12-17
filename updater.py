"""Opt-in portable updates from this fork's GitHub Releases."""
from enum import Enum, auto
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from urllib.parse import urljoin, urlsplit

import requests

from common import utils
from common.log_helper import LOGGER
import portable_install
from release_package import (ARCHIVE, LATEST, extract_verified,
                             parse_release, save_verified, version_tuple)

_HEADERS = {"User-Agent": "MahjongCopilot-portable", "Accept": "application/vnd.github+json"}
_DOWNLOAD_HOSTS = {"github.com", "release-assets.githubusercontent.com",
                   "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


class UpdateStatus(Enum):
    NONE = 0
    CHECKING = auto()
    NO_UPDATE = auto()
    NEW_VERSION = auto()
    DOWNLOADING = auto()
    UNZIPPING = auto()
    PREPARED = auto()
    INSTALLING = auto()
    RESTART = auto()
    ERROR = auto()


def fetch_latest():
    with requests.get(LATEST, headers=_HEADERS, timeout=(6, 15), allow_redirects=False) as response:
        if response.status_code == 404:
            return None
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Unexpected response from GitHub.")
        return parse_release(response.json())


def download_release(release, path, progress):
    url = release.url
    for _ in range(4):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc not in _DOWNLOAD_HOSTS:
            raise ValueError("Unexpected GitHub download host.")
        with requests.get(url, stream=True, allow_redirects=False, timeout=(10, 60),
                          headers={"User-Agent": _HEADERS["User-Agent"]}) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("Unexpected download response.")
            save_verified(response.iter_content(512 * 1024), path, release, progress)
            return
    raise ValueError("Too many redirects.")


class Updater:
    def __init__(self, language="ZHS"):
        self.root = utils.sub_folder(".")
        try:
            self.local_version = (self.root / "version").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            self.local_version = "?"
        self.zh = language == "ZHS"
        self.web_version = self.dl_progress = ""
        self.update_status = UpdateStatus.NONE
        self.update_exception = None
        self.release = self.payload = None

    def _text(self, zh, en):
        return zh if self.zh else en

    def _fail(self, exc):
        # Avoid placing signed asset URLs, local paths, or proxy credentials in logs.
        LOGGER.warning("Update %s failed (%s)", self.update_status.name, type(exc).__name__)
        if isinstance(exc, requests.RequestException):
            message = self._text("无法连接 GitHub 或请求受限，请稍后重试。", "GitHub unavailable or rate limited. Try later.")
        elif isinstance(exc, OSError):
            message = self._text("请检查目录写入权限和剩余空间。", "Check folder permissions and free space.")
        elif self.update_status == UpdateStatus.INSTALLING:
            message = self._text("无法启动更新，请重新下载或手动更新。", "Cannot start update. Retry or update manually.")
        else:
            message = self._text("版本或安装包校验失败，请查看发布页。", "Release or package validation failed.")
        self.update_exception = message
        self.update_status = UpdateStatus.ERROR

    def _run(self, status, action):
        self.update_exception = None
        self.update_status = status

        def worker():
            try:
                action()
            except Exception as exc:
                self._fail(exc)
        threading.Thread(target=worker, name="Updater", daemon=True).start()

    def check_update(self):
        if self.update_status not in (UpdateStatus.NONE, UpdateStatus.NO_UPDATE, UpdateStatus.ERROR):
            return

        self.discard()

        def check():
            current = version_tuple(self.local_version)
            self.release = fetch_latest()
            self.web_version = self.release.version if self.release else ""
            newer = self.release and version_tuple(self.web_version) > current
            self.update_status = UpdateStatus.NEW_VERSION if newer else UpdateStatus.NO_UPDATE
        self._run(UpdateStatus.CHECKING, check)

    def _progress(self, count, size):
        self.dl_progress = f"{count / 1e6:.1f}/{size / 1e6:.1f} MB ({count / size:.0%})"

    def prepare_update(self):
        if self.update_status != UpdateStatus.NEW_VERSION:
            return
        if (sys.platform != "win32" or not getattr(sys, "frozen", False)
                or Path(sys.executable).name != portable_install.EXE):
            self.update_exception = self._text("请通过发布页下载 Windows 便携版。", "Download the portable Windows build from Releases.")
            self.update_status = UpdateStatus.ERROR
            return

        def prepare():
            updates = self.root / ".updates"
            updates.mkdir(exist_ok=True)
            if updates.resolve() != updates or updates.is_symlink():
                raise ValueError("Invalid update folder.")
            stage = Path(tempfile.mkdtemp(prefix="release-", dir=updates))
            try:
                archive = stage / ARCHIVE
                payload = stage / "payload"
                download_release(self.release, archive, self._progress)
                self.update_status = UpdateStatus.UNZIPPING
                extract_verified(archive, payload, self.web_version)
                archive.unlink()
                self.payload = payload
                self.update_status = UpdateStatus.PREPARED
            except Exception:
                shutil.rmtree(stage, ignore_errors=True)
                raise
        self.dl_progress = ""
        self._run(UpdateStatus.DOWNLOADING, prepare)

    def start_update(self):
        if self.update_status != UpdateStatus.PREPARED:
            return

        def apply():
            portable_install.launch_install(self.payload)
            self.payload = None  # The staged helper now owns the files.
            self.update_status = UpdateStatus.RESTART
        self._run(UpdateStatus.INSTALLING, apply)

    def discard(self):
        if self.payload and self.update_status in (UpdateStatus.ERROR, UpdateStatus.PREPARED):
            shutil.rmtree(self.payload.parent, ignore_errors=True)
            self.payload = None

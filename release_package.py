"""Verify a GitHub release and unpack just the portable program into an empty stage."""
from dataclasses import dataclass
import hashlib
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import zipfile

from portable_install import APP_ITEMS, EXE

REPO = "NiuYihan1999/MahjongCopilot"
RELEASES = f"https://github.com/{REPO}/releases"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ARCHIVE = "MahjongCopilot-windows-x64.zip"
MANIFEST = "MahjongCopilot-windows-x64.manifest.json"
MAX_MANIFEST = 16 * 1024**2
MAX_BYTES = 2 * 1024**3
MAX_UNPACKED = 4 * 1024**3


def version_tuple(value: str):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}", value):
        raise ValueError("Expected a stable x.y.z version.")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Asset:
    url: str
    size: int
    checksum: str


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    checksum: str
    manifest: Asset | None = None


def _asset(data, name, limit):
    matches = [asset for asset in data["assets"] if asset.get("name") == name]
    if len(matches) != 1:
        raise ValueError("Missing or duplicate release asset.")
    asset = matches[0]
    url = f"{RELEASES}/download/{data['tag_name']}/{name}"
    if asset["browser_download_url"] != url or asset.get("state") != "uploaded":
        raise ValueError("Unexpected release asset.")
    size = asset["size"]
    if type(size) is not int or not 0 < size <= limit:
        raise ValueError("Invalid package size.")
    digest = asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise ValueError("Missing GitHub SHA-256 digest.")
    return Asset(url, size, digest[7:].lower())


def parse_release(data: dict) -> Release:
    """Bind both downloads to one stable release of this fork."""
    tag = data["tag_name"]
    if not tag.startswith("v") or data.get("draft", True) or data.get("prerelease", True):
        raise ValueError("Not a published stable release.")
    version_tuple(tag[1:])
    archive = _asset(data, ARCHIVE, MAX_BYTES)
    manifest = None
    if any(asset.get("name") == MANIFEST for asset in data["assets"]):
        manifest = _asset(data, MANIFEST, MAX_MANIFEST)
    return Release(tag[1:], archive.url, archive.size, archive.checksum, manifest)


def save_verified(chunks, target: Path, release: Release | Asset, progress):
    downloaded = 0
    digest = hashlib.sha256()
    with target.open("xb") as dest:
        for chunk in chunks:
            downloaded += len(chunk)
            if downloaded > release.size:
                raise ValueError("Unexpected download size.")
            digest.update(chunk)
            dest.write(chunk)
            progress(downloaded, release.size)
    if downloaded != release.size or digest.hexdigest() != release.checksum:
        raise ValueError("Incomplete download or SHA-256 mismatch.")


def _safe_parts(info):
    name = info.orig_filename
    parts = name.removesuffix("/").split("/")
    # Reject both Unix symlinks and Windows reparse points and alternate streams.
    if (name != info.filename or stat.S_ISLNK(info.external_attr >> 16)
            or info.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or parts[0] not in APP_ITEMS):
        raise ValueError("Unexpected package entry.")
    for part in parts:
        if (not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                or re.search(r'[\x00-\x1f<>:"\\|?*]', part)):
            raise ValueError("Invalid Windows path in package.")
    is_file = parts[0] in {EXE, "version", "LICENSE"}
    if is_file != (len(parts) == 1 and not info.is_dir()):
        raise ValueError("Wrong package layout.")
    return parts


def extract_verified(archive: Path, target: Path, version: str):
    """The archive has already passed GitHub's size and digest checks."""
    version_tuple(version)
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        total = sum(info.file_size for info in entries)
        if len(entries) > 100000 or total > MAX_UNPACKED:
            raise ValueError("Package too large.")
        if shutil.disk_usage(target.parent).free < 2 * total:
            raise OSError("Insufficient free space for update and rollback.")
        seen = set()
        roots = set()
        files = []
        for info in entries:
            parts = _safe_parts(info)
            key = "/".join(parts).casefold()
            if key in seen:
                raise ValueError("Duplicate package path.")
            seen.add(key)
            if not info.is_dir():
                roots.add(parts[0])
                files.append((info, target.joinpath(*parts)))
        if roots != set(APP_ITEMS) or package.getinfo("version").file_size > 64:
            raise ValueError("Incomplete portable package.")
        if package.read("version").decode("ascii").strip() != version:
            raise ValueError("Package does not match the release version.")
        target.mkdir()
        for info, path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            with package.open(info) as source, path.open("xb") as dest:
                shutil.copyfileobj(source, dest, length=1024 * 1024)

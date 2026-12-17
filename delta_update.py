"""Build a complete, verified portable update using local files and ZIP ranges."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
from zipfile import ZipInfo, ZIP_DEFLATED, ZIP_STORED
import zlib

from portable_install import APP_ITEMS, _plain
from release_package import MAX_MANIFEST, MAX_UNPACKED, Release, _safe_parts, version_tuple

_BLOCK = 512 * 1024


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    sha256: str
    offset: int
    compressed: int
    method: int


@dataclass(frozen=True)
class Plan:
    release: Release
    reuse: tuple[Entry, ...]
    changed: tuple[Entry, ...]

    @property
    def download_size(self):
        return sum(e.compressed for e in self.changed if e.size)

    @property
    def count(self):
        return len(self.changed) + len(self.reuse)


class LocalChange(ValueError):
    """A previously reusable file changed while the confirmation was open."""


def read_manifest(raw: bytes, release: Release):
    """Verify the sidecar against GitHub and bind all ranges to that exact ZIP."""
    asset = release.manifest
    if (not asset or len(raw) != asset.size or len(raw) > MAX_MANIFEST
            or hashlib.sha256(raw).hexdigest() != asset.checksum):
        raise ValueError("Manifest verification failed.")
    version_tuple(release.version)
    doc = json.loads(raw.decode("utf-8"))
    if (not isinstance(doc, dict) or type(doc.get("format")) is not int or doc["format"] != 1
            or doc.get("version") != release.version or doc.get("archive_sha256") != release.checksum
            or doc.get("archive_size") != release.size or not isinstance(doc.get("files"), list)
            or len(doc["files"]) > 100_000):
        raise ValueError("Manifest does not match the release.")
    roots, files, folders = set(), set(), set()
    total = end = 0
    result = []
    for row in doc["files"]:
        try:
            entry = Entry(**row)
        except TypeError as exc:
            raise ValueError("Invalid file description.") from exc
        if (not isinstance(entry.path, str) or not 0 < len(entry.path) <= 2048
                or entry.path.endswith("/") or not isinstance(entry.sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry.sha256)
                or any(type(n) is not int or n < 0 for n in
                       (entry.size, entry.offset, entry.compressed, entry.method))
                or entry.method not in (ZIP_DEFLATED, ZIP_STORED)
                or (entry.method == ZIP_STORED and entry.compressed != entry.size)
                or (entry.method == ZIP_DEFLATED and entry.compressed < 2)):
            raise ValueError("Invalid file entry.")
        parts = _safe_parts(ZipInfo(entry.path))
        if (len(parts) > 64 or any(len(p.encode("utf-16-le")) > 510 for p in parts)
                or entry.path in files or (entry.path == "version" and entry.size > 64)):
            raise ValueError("Invalid or duplicate manifest path.")
        roots.add(parts[0])
        files.add(entry.path)
        folders.update("/".join(parts[:i]) for i in range(1, len(parts)))
        total += entry.size
        # Manifest order follows ZIP local records, with no shared compressed data.
        if (entry.offset < end or entry.offset + entry.compressed > release.size
                or total > MAX_UNPACKED):
            raise ValueError("Invalid entry bounds.")
        end = entry.offset + entry.compressed
        result.append(entry)
    if roots != set(APP_ITEMS) or len({p.casefold() for p in files | folders}) != len(files) + len(folders):
        raise ValueError("Incomplete or ambiguous Windows layout.")
    return tuple(result)


def _local(root: Path, entry: Entry):
    """Do not read through a local link, including a parent directory junction."""
    path = root
    for part in entry.path.split("/"):
        path /= part
        info = _plain(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular local file.")
    return path, info.st_size


def make_plan(root, release, raw, progress=lambda current, count: None):
    entries = read_manifest(raw, release)
    reuse, changed = [], []
    for i, entry in enumerate(entries, 1):
        match = False
        try:
            path, size = _local(root, entry)
            if size == entry.size:
                with path.open("rb") as src:
                    match = hashlib.file_digest(src, "sha256").hexdigest() == entry.sha256
        except FileNotFoundError:
            pass
        (reuse if match else changed).append(entry)
        if i % 50 == 0 or i == len(entries):
            progress(i, len(entries))
    return Plan(release, tuple(reuse), tuple(changed))


def _write_entry(entry, target, chunks, *, compressed=False):
    """Bound the decompressor's output before every write, even for large DLLs."""
    dest = target / entry.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    remaining = entry.size
    inflater = zlib.decompressobj(-zlib.MAX_WBITS) if compressed and entry.method == ZIP_DEFLATED else None
    with dest.open("xb") as out:
        for chunk in chunks:
            while chunk:
                if inflater is None:
                    data, chunk = chunk, b""
                else:
                    data = inflater.decompress(chunk, min(_BLOCK, remaining + 1))
                    if inflater.unused_data:
                        raise ValueError("Unexpected trailing compressed data.")
                    chunk = inflater.unconsumed_tail
                remaining -= len(data)
                if remaining < 0:
                    raise ValueError("File exceeds manifest size.")
                digest.update(data)
                out.write(data)
    if ((inflater and not inflater.eof) or remaining or digest.hexdigest() != entry.sha256):
        raise ValueError("File verification failed.")


def stage_update(root, target, plan, reader, progress, on_reuse=lambda: None):
    """Create a fresh payload for the existing atomic installer, never patch in place."""
    total = sum(e.size for e in plan.changed) + sum(e.size for e in plan.reuse)
    if shutil.disk_usage(target.parent).free < total * 2:
        raise OSError("Insufficient free space for update and rollback.")
    target.mkdir()
    downloaded, expected = 0, plan.download_size

    def fetch(entry):
        nonlocal downloaded
        if not entry.size:
            return
        for data in reader.chunks(entry.offset, entry.compressed):
            downloaded += len(data)
            progress(downloaded, expected)
            yield data

    for entry in plan.changed:
        _write_entry(entry, target, fetch(entry), compressed=entry.size > 0)
    if downloaded != expected:
        raise ValueError("Wrong incremental download size.")
    on_reuse()
    for entry in plan.reuse:
        try:
            source, size = _local(root, entry)
            if size != entry.size:
                raise LocalChange()
            with source.open("rb") as src:
                _write_entry(entry, target, iter(lambda: src.read(_BLOCK), b""))
        except (FileNotFoundError, ValueError) as exc:
            raise LocalChange("Please check for updates again.") from exc
    if (target / "version").read_text(encoding="ascii").strip() != plan.release.version:
        raise ValueError("Staged version mismatch.")


def verify_payload(target: Path, plan: Plan):
    """Check the exact staged tree again immediately before launching its EXE."""
    _plain(target)
    expected = {e.path: e for e in (*plan.reuse, *plan.changed)}

    def visit(folder):
        for path in folder.iterdir():
            info = _plain(path)
            if stat.S_ISDIR(info.st_mode):
                visit(path)
                continue
            entry = expected.pop(path.relative_to(target).as_posix(), None)
            if entry is None or not stat.S_ISREG(info.st_mode) or info.st_size != entry.size:
                raise ValueError("Unexpected staged file.")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry.sha256:
                    raise ValueError("Staged file changed.")

    visit(target)
    if expected:
        raise ValueError("Staged package is incomplete.")

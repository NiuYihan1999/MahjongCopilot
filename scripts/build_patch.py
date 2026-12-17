"""Make a manual overlay ZIP from two independently verified portable releases."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portable_install import APP_ITEMS
from release_package import MAX_BYTES, MAX_UNPACKED, _safe_parts, version_tuple


def _inspect(package):
    entries = package.infolist()
    if len(entries) > 100_000 or sum(info.file_size for info in entries) > MAX_UNPACKED:
        raise ValueError("Package too large.")

    roots, files, folders, explicit_dirs = set(), set(), set(), set()
    for info in entries:
        parts = _safe_parts(info)
        name = "/".join(parts)
        kind = stat.S_IFMT(info.external_attr >> 16)
        if ((kind and kind != (stat.S_IFDIR if info.is_dir() else stat.S_IFREG))
                or (not info.is_dir() and info.external_attr & stat.FILE_ATTRIBUTE_DIRECTORY)):
            raise ValueError(f"Unexpected file type: {name}")
        if any(len(part.encode("utf-16-le")) > 510 for part in parts):
            raise ValueError(f"Windows path component too long: {name}")
        if name in files or name in explicit_dirs:
            raise ValueError(f"Duplicate package path: {name}")
        if info.is_dir():
            explicit_dirs.add(name)
        else:
            roots.add(parts[0])
            files.add(name)
            folders.update("/".join(parts[:i]) for i in range(1, len(parts)))

    # Include implicit parent directories in the Windows collision check.
    if len({p.casefold() for p in files | folders}) != len(files) + len(folders):
        raise ValueError("Conflicting Windows package paths.")
    if explicit_dirs - folders:
        raise ValueError("A file-only patch cannot reproduce empty directories.")
    if roots != set(APP_ITEMS) or package.getinfo("version").file_size > 64:
        raise ValueError("Incomplete portable package.")
    version = package.read("version").decode("ascii").strip()
    version_tuple(version)
    return version, files


def _hashes(package):
    hashes = {}
    for info in package.infolist():
        if not info.is_dir():
            with package.open(info) as source:
                hashes[info.filename] = hashlib.file_digest(source, "sha256").digest()
    return hashes


def build_patch(old_zip: Path, new_zip: Path, output: Path):
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Choose an unused output path: {output}")
    if max(old_zip.stat().st_size, new_zip.stat().st_size) > MAX_BYTES:
        raise ValueError("Archive too large.")
    with ZipFile(old_zip) as old, ZipFile(new_zip) as new:
        before, previous = _inspect(old)
        after, target = _inspect(new)
        if version_tuple(after) <= version_tuple(before):
            raise ValueError(f"Not an upgrade: {before} -> {after}")
        removed = previous - target
        if removed:
            raise ValueError(f"Overlay cannot remove {len(removed)} paths, including {min(removed)}")

        original, expected = _hashes(old), _hashes(new)
        changed = {name for name in target if expected[name] != original.get(name)}
        added = len(target - previous)
        print(f"{before} -> {after}: {len(previous)} -> {len(target)} files, "
              f"{len(changed) - added} modified, {added} added, {len(target - changed)} unchanged.")
        largest = sorted((new.getinfo(name) for name in changed),
                         key=lambda entry: (-entry.file_size, entry.filename))
        print("Largest changes (uncompressed bytes):")
        for info in largest[:10]:
            print(f"  {info.file_size:>12,}  {info.filename}")

        with TemporaryDirectory(dir=output.parent) as temp:
            candidate = Path(temp) / "patch.zip"
            with ZipFile(candidate, "x") as patch:
                for name in sorted(changed):
                    # Preserve release timestamps for Windows Explorer's replace dialog.
                    member = new.getinfo(name)
                    entry = ZipInfo(name, member.date_time)
                    entry.compress_type = ZIP_DEFLATED
                    entry.file_size = member.file_size
                    with new.open(member) as source, patch.open(entry, "w") as dest:
                        shutil.copyfileobj(source, dest, length=1024 * 1024)

            # Read back the actual ZIP and simulate overwriting the original tree.
            with ZipFile(candidate) as patch:
                if patch.namelist() != sorted(changed) or original | _hashes(patch) != expected:
                    raise ValueError("Patch verification failed.")
            with candidate.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            candidate.replace(output)
    print(f"Patch {output.stat().st_size:,} bytes, full ZIP {new_zip.stat().st_size:,} bytes.")
    print(f"SHA-256 {digest}  {output.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old_zip", type=Path)
    parser.add_argument("new_zip", type=Path)
    parser.add_argument("output_zip", type=Path)
    args = parser.parse_args()
    try:
        build_patch(args.old_zip, args.new_zip, args.output_zip)
    except (ValueError, BadZipFile, RuntimeError, EOFError, zlib.error) as error:
        # An incompatible base must not block publishing the full release.
        print(f"Skipping manual patch: {error}")


if __name__ == "__main__":
    main()

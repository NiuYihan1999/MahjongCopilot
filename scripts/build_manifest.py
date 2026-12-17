"""Index compressed ZIP members so a client can request only the changed ones."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from delta_update import Entry, make_plan
from release_package import Asset, Release, _safe_parts


def build_manifest(archive: Path, version: str, digest: str) -> bytes:
    entries = []
    with ZipFile(archive) as package, archive.open("rb") as raw:
        for info in package.infolist():
            _safe_parts(info)
            if info.is_dir() or info.flag_bits & 1:
                raise ValueError("Expected individual unencrypted files.")
            # Local and central headers may have different extra fields. Use the local lengths.
            raw.seek(info.header_offset)
            header = raw.read(30)
            if len(header) != 30 or header[:4] != b"PK\x03\x04":
                raise ValueError("Bad local ZIP header.")
            name_len, extra_len = struct.unpack_from("<HH", header, 26)
            offset = info.header_offset + 30 + name_len + extra_len
            with package.open(info) as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
            entries.append(asdict(Entry(info.filename, info.file_size, sha, offset,
                                        info.compress_size, info.compress_type)))
    doc = {"format": 1, "version": version, "archive_sha256": digest,
           "archive_size": archive.stat().st_size, "files": entries}
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_manifest(archive, version, digest, verified, data):
    """Cross-check every range and local SHA against the release ZIP before publishing."""
    from delta_update import _write_entry
    from tempfile import TemporaryDirectory

    meta = Asset("", len(data), hashlib.sha256(data).hexdigest())
    release = Release(version, "", archive.stat().st_size, digest, meta)
    plan = make_plan(verified, release, data)
    if plan.changed or len(plan.reuse) != sum(1 for p in verified.rglob("*") if p.is_file()):
        raise ValueError("Manifest does not reproduce the extracted package.")
    with archive.open("rb") as raw, TemporaryDirectory(dir=verified.parent) as tmp:
        def read(length):
            while length:
                chunk = raw.read(min(length, 256 * 1024))
                if not chunk:
                    raise ValueError("Truncated ZIP.")
                length -= len(chunk)
                yield chunk
        for entry in plan.reuse:
            raw.seek(entry.offset)
            _write_entry(entry, Path(tmp), read(entry.compressed), compressed=True)
            (Path(tmp) / entry.path).unlink()
    print(f"Manifest verified: {plan.count} files, {len(data)} bytes, each ZIP range verified.")

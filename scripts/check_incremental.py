"""Check live GitHub byte ranges with the production client, on disposable copies."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from delta_update import make_plan, stage_update
from range_reader import RangeReader
from release_package import (ARCHIVE, LATEST, MANIFEST, extract_verified, parse_release,
                             version_tuple)
from updater import download_release, fetch_latest


def previous_release(version):
    response = requests.get(LATEST.removesuffix("/latest"), timeout=(10, 30))
    response.raise_for_status()
    prior = [parse_release(row) for row in response.json()
             if not row["draft"] and not row["prerelease"] and row["tag_name"] != "v" + version]
    return max((r for r in prior if version_tuple(r.version) < version_tuple(version)),
               key=lambda r: version_tuple(r.version))


def check(version, folder):
    old = previous_release(version)
    archive = folder / ARCHIVE
    root = folder / "old"
    # Only CI downloads a historical ZIP to stand in for an existing installation.
    download_release(old, archive, lambda *_: None)
    extract_verified(archive, root, old.version)
    archive.unlink()
    for _ in range(5):
        latest = fetch_latest()
        if latest and latest.version == version and latest.manifest:
            break
        time.sleep(5)
    else:
        raise ValueError("Expected published manifest was not found.")
    index = folder / MANIFEST
    download_release(latest.manifest, index, lambda *_: None)
    data = index.read_bytes()
    plan = make_plan(root, latest, data)
    target = folder / "payload"
    with RangeReader(latest) as reader:
        stage_update(root, target, plan, reader, lambda *_: None)
    if make_plan(target, latest, data).changed:
        raise ValueError("Staged files failed a second verification.")
    print(f"Live delta verified {old.version} -> {version}: manifest={len(data)}, "
          f"changed={len(plan.changed)}, reused={len(plan.reuse)}, "
          f"download={plan.download_size}, full={latest.size} bytes.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(sys.argv[1].removeprefix("v"), Path(temp))

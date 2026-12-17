"""Build and test the portable Windows ZIP using the active Python 3.11 environment."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from portable_install import APP_ITEMS, EXE
from release_package import ARCHIVE, MANIFEST, MAX_BYTES, extract_verified

# Never copy a working tree wholesale. In particular, profiles, model weights,
# proxy keys, settings, logs, and local browser extensions must stay local.
ASSETS = {
    "resources": (
        "MahjongCopilot-Replay.user.js",
        "exit.png", "gray.png", "green.png", "help.png", "help_update.png",
        "icon.ico", "icon.png", "log.png", "mainmenu.png", "mainmenu_mask.png",
        "majsoul.png", "overlay.png", "play.png", "ready.png", "red.png",
        "settings.png", "switch_mid.png", "switch_off.png", "switch_on.png", "yellow.png",
    ),
    "liqi_proto": ("liqi.json", "liqi.proto", "liqi_pb2.py"),
    "proxinject": (
        "LICENSE", "cairo-2.dll", "expat.dll", "fontconfig-1.dll", "freetype-6.dll",
        "pixman-1-0.dll", "png16-16.dll", "proxinjectee.dll", "proxinjectee32.dll",
        "proxinjector-cli.exe", "wow64-address-dumper.exe", "z.dll",
    ),
    "": ("version", "LICENSE"),
}


def check_path(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"Unexpected link in build inputs: {path}")


def copy_assets(app):
    for folder, names in ASSETS.items():
        check_path(ROOT / folder)
        (app / folder).mkdir(exist_ok=True)
        for name in names:
            source = ROOT / folder / name
            check_path(source)
            shutil.copyfile(source, app / folder / name)


def install_browser(internal):
    # Install into the staged Playwright driver, isolated from user caches and
    # from any other browsers a developer previously installed in their venv.
    browsers = internal / "playwright/driver/package/.local-browsers"
    if browsers.exists():
        shutil.rmtree(browsers)
    subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium", "--no-shell"],
        env=dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(browsers)),
        cwd=ROOT, check=True,
    )
    # Playwright stores absolute paths to the builder's Python package here.
    links = browsers / ".links"
    if links.exists():
        shutil.rmtree(links)
    if not any(browsers.glob("chromium-*/chrome-win*/chrome.exe")):
        raise FileNotFoundError("Playwright did not install Windows Chromium.")


def test_and_archive(app, stage):
    if {p.name for p in app.iterdir()} != set(APP_ITEMS):
        raise ValueError("Unexpected portable application layout.")
    for name in (
        "python311.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll",
        "torch/lib/torch_cpu.dll", "libriichi/libriichi.pyd",
        "playwright/driver/node.exe", "playwright/driver/package/cli.js",
    ):
        if not (app / "_internal" / name).is_file():
            raise FileNotFoundError(f"Missing bundled dependency: {name}")

    # Capture the manifest before launching so that diagnostic files and
    # first-run directories are never added to the release.
    files = []
    for path in sorted(app.rglob("*")):
        check_path(path)
        if path.is_file():
            files.append(path.relative_to(app))
    try:
        subprocess.run([app / EXE, "--self-test"], cwd=stage, check=True, timeout=180)
    except subprocess.SubprocessError:
        # A windowed build has no stderr. Surface its traceback before cleanup.
        diagnostic = app / "self-test-error.log"
        if diagnostic.is_file():
            print(diagnostic.read_text(encoding="utf-8"), file=sys.stderr)
        raise

    print("Headed browser checks:", (app / "self-test-browser.log").read_text(encoding="utf-8"))

    from check_replay import check_browser
    driver = app / "_internal/playwright/driver"
    subprocess.run([driver / "node.exe", "--test", ROOT / "tests/replay_converter.cjs"],
                   cwd=ROOT, timeout=45, check=True)
    chromium, = (driver / "package/.local-browsers").glob("chromium-*/chrome-win*/chrome.exe")
    check_browser(chromium, app / "resources/MahjongCopilot-Replay.user.js")

    archive = stage / ARCHIVE
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=6) as package:
        for relative in files:
            package.write(app / relative, relative.as_posix())
    if archive.stat().st_size > MAX_BYTES:
        raise ValueError("Archive exceeds the updater's download limit.")
    # Exercise the actual update parser, including entry names, version and CRC.
    version = (ROOT / "version").read_text(encoding="ascii").strip()
    extract_verified(archive, stage / "verified", version)

    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    from build_manifest import build_manifest, verify_manifest
    data = build_manifest(archive, version, digest)
    verify_manifest(archive, version, digest, stage / "verified", data)
    checksum = stage / (ARCHIVE + ".sha256")
    checksum.write_text(f"{digest}  {ARCHIVE}\n", encoding="ascii", newline="\n")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    archive.replace(dist / ARCHIVE)
    checksum.replace(dist / checksum.name)
    (dist / MANIFEST).write_bytes(data)
    print(f"Verified {dist / ARCHIVE}  SHA-256 {digest}")


def main():
    if sysconfig.get_platform() != "win-amd64" or sys.version_info[:2] != (3, 11):
        raise SystemExit("Use Windows x64 and Python 3.11 x64 to build this package.")
    check_path(ROOT / "libriichi/libriichi.pyd")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=build, prefix="portable-") as temp:
        stage = Path(temp)
        from check_windows_restart import verify_restart
        verify_restart(stage)
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
             "--workpath", stage / "work", "--distpath", stage, "MahjongCopilot.spec"],
            cwd=ROOT, check=True,
        )
        app = stage / Path(EXE).stem
        copy_assets(app)
        # Some PyInstaller versions locate VC runtimes in System32 and
        # omit them. Bundle the redistributable DLLs for app-local loading.
        for name in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
            dest = app / "_internal" / name
            if not dest.exists():
                shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / name, dest)
        install_browser(app / "_internal")
        test_and_archive(app, stage)


if __name__ == "__main__":
    main()

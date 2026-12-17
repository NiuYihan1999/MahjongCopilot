"""Exercise the production Windows helper in a disposable PyInstaller app."""
from pathlib import Path
import shutil
import subprocess
import sys
import time

from portable_install import EXE, launch_install, run_helper, cleanup_updates


def run_fixture():
    root = Path(sys.executable).parent
    if sys.argv[1:2] == ["--apply-update"]:
        raise SystemExit(run_helper())
    if sys.argv[1:] == ["--test-start"]:
        launch_install(root / ".updates" / "fixture" / "payload")
        return
    (root / "result").write_text((root / "version").read_text())


def verify_restart(stage: Path):
    job = stage / "restart"
    job.mkdir()
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--onedir", "--noupx", "--name", Path(EXE).stem,
        "--paths", str(Path(__file__).resolve().parents[1]), "--distpath", str(job),
        "--workpath", str(job / "work"), "--specpath", str(job), str(Path(__file__).resolve()),
    ], cwd=job, check=True)
    root = job / Path(EXE).stem
    for folder in ("resources", "liqi_proto", "proxinject"):
        (root / folder).mkdir()
    (root / "version").write_text("new")
    (root / "LICENSE").write_text("test")
    incoming = job / "payload"
    shutil.copytree(root, incoming)
    stage_dir = root / ".updates" / "fixture"
    stage_dir.mkdir(parents=True)
    incoming.rename(stage_dir / "payload")
    (root / "version").write_text("old")
    (root / "settings.json").write_text("keep")
    subprocess.run([root / EXE, "--test-start"], check=True, cwd=job, timeout=50)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        cleanup_updates(root)
        result = root / "result"
        if not stage_dir.exists() and result.exists() and result.read_text() == "new":
            if (root / "settings.json").read_text() != "keep":
                raise RuntimeError("Updater overwrote personal data.")
            time.sleep(0.5)
            print("Windows update, restart and cleanup verified.")
            return
        time.sleep(0.2)
    raise RuntimeError("Windows updater did not complete and restart.")


if __name__ == "__main__" and getattr(sys, "frozen", False):
    run_fixture()

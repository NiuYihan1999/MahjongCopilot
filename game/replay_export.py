"""Local JSON export for a replay opened in the Copilot game tab."""
from datetime import datetime
import json
from pathlib import Path
import re
import stat
import sys
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from common import utils
from common.log_helper import LOGGER
from portable_install import _plain

SCRIPT = "MahjongCopilot-Replay.user.js"
EDGE_ID = "iikmkjmpaadaobahmlepeloendndfphd"
CHROME_ID = "dhdgffkkebhmkfjojejmpbldmpobfkfo"
EDGE_STORE = "https://microsoftedge.microsoft.com/addons/detail/tampermonkey/" + EDGE_ID
CHROME_STORE = "https://chromewebstore.google.com/detail/tampermonkey/" + CHROME_ID
# The tag points at the same reviewed script shipped next to the EXE.
SCRIPT_URL = "https://raw.githubusercontent.com/NiuYihan1999/MahjongCopilot/v0.7.4/resources/" + SCRIPT
_GAME_HOSTS = {"game.maj-soul.com", "game.majsoul.com", "game.mahjongsoul.com",
               "mahjongsoul.game.yo-star.com", "majsoul.union-game.com"}
_MAX_JSON = 16 * 1024 * 1024
_FILENAME = re.compile(r"MahjongSoul-([a-zA-Z0-9_-]{1,100})\.json")


def script_path():
    root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return root / "resources" / SCRIPT


def replay_folder():
    target = utils.sub_folder(".") / "replays"
    target.mkdir(exist_ok=True)
    if not stat.S_ISDIR(_plain(target).st_mode):
        raise ValueError("Invalid replay folder.")
    return target


def _origin(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc not in _GAME_HOSTS:
        return None
    if parts.netloc == "majsoul.union-game.com" and not parts.path.startswith("/0/"):
        return None
    return "https://" + parts.netloc


def _persist(path, ref):
    # Only read the browser's completed, local temporary download.
    if path.stat().st_size > _MAX_JSON:
        raise ValueError("Replay too large.")
    with path.open("rb") as src:
        raw = src.read(_MAX_JSON + 1)
    if len(raw) > _MAX_JSON:
        raise ValueError("Replay too large.")
    data = json.loads(raw.decode("utf-8"))
    if (not isinstance(data, dict) or data.get("ref") != ref or data.get("ver") != "2.3"
            or data.get("ratingc") not in ("PF3", "PF4") or not isinstance(data.get("log"), list)
            or not data["log"] or not all(isinstance(r, list) and len(r) == 17 for r in data["log"])):
        raise ValueError("Invalid Tenhou JSON.")
    folder = replay_folder()
    stem = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + ref
    # Generate our own file name. Never use a path chosen by the page or overwrite a file.
    for i in range(100):
        out = folder / (stem + (f"-{i}" if i else "") + ".json")
        try:
            stream = out.open("xb")
        except FileExistsError:
            continue
        try:
            with stream:
                stream.write(raw)
            return out.name
        except OSError:
            out.unlink(missing_ok=True)
            raise
    raise FileExistsError("Too many copies of this replay.")


def _on_download(page, download):
    origin = _origin(page.url)
    match = _FILENAME.fullmatch(download.suggested_filename)
    if not origin or not match or not download.url.startswith("blob:" + origin + "/"):
        return
    try:
        name = _persist(download.path(), match[1])
        message = "已保存到 replays/" + name
        LOGGER.info("Replay JSON saved to replays")
    except Exception as exc:
        LOGGER.warning("Replay save failed (%s)", type(exc).__name__)
        message = "牌谱保存失败，请检查 replays 目录及可用空间。"
    try:
        if _origin(page.url) == origin:
            page.evaluate("(text) => window.dispatchEvent(new CustomEvent('mcp-replay-result', "
                          "{detail: text}))", message)
    except PlaywrightError:
        pass  # The tab may have closed after the file was saved.


def attach_replay_export(page):
    """Register before the very first navigation. No external script is fetched."""
    page.add_init_script(path=script_path())
    page.on("download", lambda item: _on_download(page, item))


class ReplaySetup:
    """Offer script installation once after the user installs the official extension."""

    def __init__(self, context, engine):
        self.context = context
        self.store = EDGE_STORE if engine == "Edge" else CHROME_STORE
        self.deadline = self.ready_at = 0

    def open(self, step):
        if step not in ("store", "script"):
            raise ValueError("Unknown setup page.")
        self.deadline = self.ready_at = 0
        tab = self.context.new_page()
        if step == "store":
            self.deadline = monotonic() + 180
        try:
            tab.goto(self.store if step == "store" else SCRIPT_URL, wait_until="commit", timeout=12000)
        except PlaywrightError:
            # Tampermonkey can take over the URL and abort the original navigation.
            LOGGER.info("Setup navigation interrupted or handled by the browser extension")

    def poll(self):
        # Only after a click on the install button, never on a normal startup.
        # Let the extension register its installer before visiting the script URL.
        now = monotonic()
        if not self.deadline or now >= self.deadline:
            self.deadline = 0
            return
        prefixes = tuple("chrome-extension://" + id_ + "/" for id_ in (EDGE_ID, CHROME_ID))
        if any(worker.url.startswith(prefixes) for worker in self.context.service_workers):
            if not self.ready_at:
                self.ready_at = now + 2
            elif now >= self.ready_at:
                self.open("script")

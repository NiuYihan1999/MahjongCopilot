"""Offline browser check using a sample replay, without a game account."""
from base64 import b64decode
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game import replay_export

FIXTURES = ROOT / "tests" / "fixtures"
HTML = """<!doctype html><script>
window.early = !!window[Symbol.for('MahjongCopilot.replay.v1')];
const ws = new WebSocket('wss://gateway-test.maj-soul.com/gateway');
ws.binaryType = 'arraybuffer';
window.send = (rpc, n) => {
    const name = new TextEncoder().encode('.lq.Lobby.' + rpc);
    ws.send(new Uint8Array([2, n, 1, 10, name.length, ...name, 18, 0]));
};
ws.onopen = () => send('fetchGameRecord', 57);
</script><input><button>Test</button>"""


def verify(page, folder):
    sample = b64decode((FIXTURES / "replay.res.b64").read_bytes())
    assert 128 <= len(sample) < 16384
    body = bytes([10, 0, 18, 128 | (len(sample) & 127), len(sample) >> 7]) + sample
    expected = json.loads((FIXTURES / "replay.expected.json").read_text(encoding="utf-8"))
    downloads = []
    sent = []

    def serve(ws):
        def respond(frame):
            sent.append(frame)
            ws.send(bytes([3, frame[1], 0]) + body)  # Different request. Must be ignored.
            if frame[1] == 57:
                ws.send(bytes([3, 57, 1]) + body)
        ws.on_message(respond)

    page.set_default_timeout(7000)
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=HTML))
    page.route_web_socket("**/*", serve)
    page.on("download", lambda download: downloads.append(download.suggested_filename))
    replay_export.attach_replay_export(page)
    page.goto("https://game.maj-soul.com/1/")
    assert page.evaluate("window.early"), "The first page script ran before the exporter"
    page.wait_for_function("document.querySelector('#mcp-replay-notice')?.textContent.includes('已就绪')")
    # A second copy from a userscript manager must not add another key listener.
    page.add_script_tag(path=replay_export.script_path())
    page.locator("input").focus()
    page.keyboard.press("s")
    page.locator("button").focus()
    page.keyboard.press("Shift+s")
    page.keyboard.press("s")
    page.wait_for_function("document.querySelector('#mcp-replay-notice')?.textContent.includes('已保存到 replays/')")
    assert len(sent) == 1, "Export should not request the replay again"
    page.evaluate("send('fetchGameRecord', 58)")
    page.keyboard.press("s")
    page.wait_for_function("document.querySelector('#mcp-replay-notice')?.textContent.includes('正在加载')")
    assert downloads == ["MahjongSoul-sample.json"], downloads
    output, = (folder / "replays").glob("*.json")
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["ref"] == "sample" and saved["log"] == expected
    print(f"Replay verified: first load, S, one file, {len(expected)} rounds, exact match.")


def check_browser(chromium, script):
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        folder = Path(directory)
        browser = pw.chromium.launch(executable_path=chromium, headless=True, chromium_sandbox=True)
        try:
            with (patch.object(replay_export.utils, "sub_folder", return_value=folder),
                  patch.object(replay_export, "script_path", return_value=script)):
                verify(browser.new_page(offline=True, accept_downloads=True), folder)
        finally:
            browser.close()


if __name__ == "__main__":
    check_browser(sys.argv[1], replay_export.script_path())

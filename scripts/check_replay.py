"""Offline browser check using a sample replay, without a game account."""
from base64 import b64decode
import json
import os
import queue
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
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
</script><input><button id="game">Test</button>"""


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

    actions = queue.SimpleQueue()

    def dispatch_action():
        # Exercise the same sync Playwright thread / action queue as GameBrowser.
        deadline = monotonic() + 5
        while actions.empty():
            page.wait_for_timeout(10)
            if monotonic() > deadline:
                raise TimeoutError("No replay action queued")
        actions.get_nowait()()
        page.wait_for_timeout(40)

    page.set_default_timeout(7000)
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=HTML))
    page.route_web_socket("**/*", serve)
    page.on("download", lambda download: downloads.append(download.suggested_filename))
    replay_export.attach_replay_export(page, actions.put)
    page.goto("https://game.maj-soul.com/1/")
    assert page.evaluate("window.early"), "The first page script ran before the exporter"
    page.wait_for_selector("#mcp-replay-trigger[data-state=ready]")
    page.add_script_tag(path=replay_export.script_path())
    trigger = page.locator("#mcp-replay-trigger")
    panel = page.locator("#mcp-replay-panel")
    filename = page.locator("#mcp-replay-filename")
    assert trigger.count() == 1 and trigger.is_visible() and not panel.is_visible()
    page.locator("input").focus()
    page.keyboard.press("s")
    page.locator("#game").focus()
    page.keyboard.press("Shift+s")
    trigger.click()
    assert panel.is_visible() and not page.locator("#mcp-replay-open").is_visible()
    page.locator("#mcp-replay-save").click()
    filename.wait_for()
    output, = (folder / "replays").glob("*.json")
    assert filename.text_content() == output.name
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["ref"] == "sample" and saved["log"] == expected
    pin = page.locator("#mcp-replay-pin")
    pin.click()
    page.locator("#game").click()
    assert pin.get_attribute("aria-pressed") == "true" and panel.is_visible()

    # A fresh document can find the file again. No transient Playwright download
    # is required, even for a replay saved by an earlier version of the EXE.
    page.reload()
    page.wait_for_selector("#mcp-replay-trigger[data-state=ready]")
    filename.wait_for()
    assert pin.get_attribute("aria-pressed") == "true"
    pin.click()
    assert filename.text_content() == output.name
    page.locator("#mcp-replay-open").click()
    dispatch_action()
    game, tab = page.context.pages
    assert game == page and tab.url == output.as_uri(), tab.url
    assert "sample" in tab.locator("body").inner_text()
    tab.close()
    page.bring_to_front()
    real_open = getattr(os, "startfile", None) if os.environ.get("GITHUB_ACTIONS") == "true" else None
    with patch.object(replay_export.os, "startfile", create=True, wraps=real_open) as start:
        page.locator("#mcp-replay-folder").click()
        dispatch_action()
        start.assert_called_once_with(output.parent)
    page.locator("#game").click()
    assert not panel.is_visible() and trigger.is_visible()
    page.keyboard.press("s")
    page.wait_for_function("name => document.querySelector('#mcp-replay-filename').textContent !== name",
                           arg=output.name)
    assert len(list(output.parent.glob("*.json"))) == 2 and output.is_file()
    assert len(sent) == 2, "Export should not request the replay again"
    page.evaluate("send('fetchGameRecord', 58)")
    page.keyboard.press("s")
    page.wait_for_function("document.querySelector('#mcp-replay-notice')?.textContent.includes('正在加载')")
    assert not downloads and len(list(output.parent.glob("*.json"))) == 2
    print(f"Replay verified: first load, panel and S, {len(expected)} rounds, no temporary download, "
          f"reopened JSON in new tab, folder {'opened on Windows' if real_open else 'path verified'}.")


def check_browser(chromium, script):
    with TemporaryDirectory() as directory, sync_playwright() as pw:
        folder = Path(directory)
        browser = pw.chromium.launch(executable_path=chromium, headless=True, chromium_sandbox=True)
        try:
            with (patch.object(replay_export.utils, "sub_folder", return_value=folder),
                  patch.object(replay_export, "script_path", return_value=script)):
                context = browser.new_context(offline=True, accept_downloads=True)
                verify(context.new_page(), folder)
        finally:
            browser.close()


if __name__ == "__main__":
    check_browser(sys.argv[1], replay_export.script_path())

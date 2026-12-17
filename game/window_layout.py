"""Native browser window geometry and the game's centered 16:9 play area."""
from dataclasses import dataclass

from playwright.sync_api import Error as PlaywrightError
from playwright._impl._errors import TargetClosedError

from common.log_helper import LOGGER
from game.browser_launch import failure_detail


@dataclass(frozen=True)
class GameArea:
    left: float
    top: float
    width: float
    height: float

    @classmethod
    def from_viewport(cls, width, height):
        """Both Playwright's mouse and the browser's layout use CSS pixels."""
        if width <= 0 or height <= 0:
            raise ValueError("Browser has no visible area")
        unit = min(width / 16, height / 9)
        w, h = unit * 16, unit * 9
        return cls((width - w) / 2, (height - h) / 2, w, h)

    @classmethod
    def measure(cls, page):
        # Read just before an operation. There is no emulated page.viewport_size.
        return cls.from_viewport(*page.evaluate("() => [innerWidth, innerHeight]"))

    def point(self, x, y, reference_width):
        # Both axes of the original layout are expressed in units of width / 16.
        scale = self.width / reference_width
        return self.left + x * scale, self.top + y * scale

    def clip(self):
        return {"x": round(self.left), "y": round(self.top),
                "width": round(self.width), "height": round(self.height)}


def initial_window(page, maximized, width, height):
    """Apply window placement once before navigation. Do not resize the web page."""
    session = None
    try:
        session = page.context.new_cdp_session(page)
        window = session.send("Browser.getWindowForTarget")
        win = {"windowId": window["windowId"]}
        state = window["bounds"]["windowState"]

        def set_bounds(**bounds):
            session.send("Browser.setWindowBounds", {**win, "bounds": bounds})

        if state in ("fullscreen", "minimized") or (not maximized and state != "normal"):
            set_bounds(windowState="normal")
            state = "normal"
        if maximized:
            if state != "maximized":
                set_bounds(windowState="maximized")
        else:
            # A saved maximized profile can otherwise override --window-size.
            avail_w, avail_h = page.evaluate("() => [screen.availWidth, screen.availHeight]")
            set_bounds(width=min(width, avail_w or width), height=min(height, avail_h or height))

        # Windows may process the state change asynchronously.
        for delay in (0, 50, 100, 200, 400):
            if delay:
                page.wait_for_timeout(delay)
            state = session.send("Browser.getWindowBounds", win)["bounds"]["windowState"]
            if state == ("maximized" if maximized else "normal"):
                break
        return state
    except TargetClosedError:
        raise
    except PlaywrightError as exc:
        # Startup flags still apply on browsers that do not support this CDP call.
        LOGGER.warning("Could not verify browser window state: %s", failure_detail(exc))
        return "unknown"
    finally:
        if session is not None:
            try:
                session.detach()
            except PlaywrightError:
                pass

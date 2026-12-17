""" Game Browser class for controlling maj-soul web client operations"""
import logging
import time
import threading
import queue
import sys

from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from playwright._impl._errors import TargetClosedError
from playwright.sync_api import sync_playwright, BrowserContext, Page, Error as PlaywrightError
from common import utils
from common.utils import Folder, FPSCounter, list_children
from common.log_helper import LOGGER
from game.browser_events import attach_game_events
from game.browser_launch import Launch, candidates, failure_detail
from game.download_diagnostics import attach_download_diagnostics
from game.replay_export import ReplaySetup, attach_replay_export
from game.window_layout import GameArea, initial_window

# Cache limits in bytes. Use independent profiles to avoid migrating an older
# Chromium profile or touching the user's personal Edge data.
_CACHE_ARGS = ("--disk-cache-size=2000000000", "--media-cache-size=512000000")


class GameBrowser:
    """ Wrapper for Playwright browser controlling maj-soul operations
    Browser runs in a thread, and actions are queued to be processed by the thread"""

    def __init__(self, width:int, height:int, *, prefer_edge=True, maximized=True,
                 direct_assets=False, download_diagnostics=True, portable_browser=False):
        """Use the selected dimensions as layout coordinates, never as a fixed viewport."""
        self.maximized = maximized
        self.prefer_edge = prefer_edge
        self._messages = queue.SimpleQueue() if portable_browser else None
        self.direct_assets = direct_assets and not portable_browser
        self.download_diagnostics = download_diagnostics
        self.width = width
        self.height = height
        self._action_queue = queue.Queue()       # thread safe queue for actions
        self._stop_event = threading.Event()    # set this event to stop processing actions
        self._browser_thread = None
        self.launch_error = None
        self.active_engine = None

        self.init_vars()

    def init_vars(self):
        """ initialize internal variables"""
        self.context:BrowserContext = None
        self.page:Page = None        # playwright page, only used by thread
        self.fps_counter = FPSCounter()

        # for tracking page info
        self._page_title:str = None
        self._last_update_time:float = 0
        self.zoomlevel_check:float = None
        self.window_state = None
        self.replay_setup = None

        # overlay info
        self._canvas_id = None              # for overlay
        self._last_botleft_text = None
        self._last_guide = None

    def __del__(self):
        self.stop()

    def start(self, url:str, proxy:str=None, width:int=None, height:int=None, enable_chrome_ext:bool=False):
        """ Launch the browser in a thread, and start processing action queue
        params:
            url(str): url of the page to open upon browser launch
            proxy(str): proxy server to use. e.g. http://1.2.3.4:555"
            width, height: initial window dimensions when not maximized
            enable_ext: True to enable chrome extensions
        """
        # using thread here to avoid playwright sync api not usable in async context (textual) issue
        if self.is_running():
            logging.info('Browser already running.')
            return
        if width is not None:
            self.width = width
        if height is not None:
            self.height = height
        self._clear_action_queue()
        self.launch_error = None
        self._stop_event.clear()
        self._browser_thread = threading.Thread(
            target=self._run_browser_and_action_queue,
            args=(url, proxy, enable_chrome_ext),
            name="BrowserThread",
            daemon=True)
        self._browser_thread.start()


    def _launch_plan(self, enable_chrome_ext):
        extensions = ()
        if enable_chrome_ext:
            folders = list_children(utils.sub_folder(Folder.CHROME_EXT), True, False, True)
            extensions = tuple(path for path in folders if (Path(path) / "manifest.json").is_file())
        return candidates(self.prefer_edge and sys.platform == "win32", extensions,
                          store_extensions=bool(enable_chrome_ext))

    def _profile(self, folder):
        return utils.sub_folder(folder)

    def _launch_context(self, chromium, proxy, attempt: Launch):
        """Launch one engine. Preserve the same proxy and TLS policy on every attempt."""
        proxy_config = {"server": proxy} if proxy else None
        if proxy_config and self.direct_assets:
            proxy_config["bypass"] = ",".join(utils.ASSET_HOSTS)
        args = [] if attempt.recovery else ["--noerrdialogs", *_CACHE_ARGS]
        args.append("--start-maximized" if self.maximized else f"--window-size={self.width},{self.height}")
        if attempt.extensions:
            paths = ",".join(attempt.extensions)
            args.append("--load-extension=" + paths)
        ignored = ["--enable-automation"]
        if attempt.store_extensions:
            # Opted-in, persistent profile. Permit store extensions on subsequent launches.
            ignored.append("--disable-extensions")
        channel = {"channel": "msedge"} if attempt.engine == "Edge" else {}
        return chromium.launch_persistent_context(
            user_data_dir=self._profile(attempt.folder),
            headless=False,
            no_viewport=True,
            # Leave the address bar, sandbox and Playwright control pipe intact.
            # The automation infobar otherwise takes a row from the game viewport.
            ignore_default_args=ignored,
            accept_downloads=True,
            proxy=proxy_config,
            chromium_sandbox=True,
            args=args,
            timeout=15000,
            **channel,
        )

    def open_replay_setup(self, step):
        """Open a trusted extension page on the owner thread, leaving the game tab alone."""
        setup = self.replay_setup
        if step not in ("store", "script") or not setup or not self.is_page_normal():
            return False
        self._action_queue.put(lambda: setup.open(step))
        return True

    def get_message(self):
        """Read one portable event. None signals a closed browser session."""
        return self._messages.get_nowait()

    def _close_context(self):
        try:
            self.context.close()
        except TargetClosedError:
            pass
        except Exception as exc:
            LOGGER.warning("Closing browser context: %s", failure_detail(exc))

    def _run_browser_and_action_queue(self, url:str, proxy:str, enable_chrome_ext:bool=False):
        """Use a fresh driver for each launch. Never replay an active session."""
        self.launch_error = None
        try:
            LOGGER.info("Browser native viewport, maximized=%s reference=%dx%d prefer_edge=%s extensions_enabled=%s "
                        "portable=%s proxy=%s diagnostics=%s",
                        self.maximized, self.width, self.height, self.prefer_edge, enable_chrome_ext,
                        self._messages is not None, bool(proxy), self.download_diagnostics)
            failures = []
            for attempt in self._launch_plan(enable_chrome_ext):
                if self._stop_event.is_set():
                    return
                stage = "driver"
                self.active_engine = ("Edge" if attempt.engine == "Edge" else
                                      "Chrome Test" if not attempt.recovery else "Chrome Test*")
                LOGGER.info("Browser attempt engine=%s profile=%s extensions=%d recovery=%s",
                            attempt.engine, attempt.folder, len(attempt.extensions), attempt.recovery)
                try:
                    with ExitStack() as session:
                        playwright = session.enter_context(sync_playwright())
                        stage = "launch"
                        self.context = self._launch_context(playwright.chromium, proxy, attempt)
                        session.callback(self._close_context)
                        stage = "new-page"
                        pages = self.context.pages
                        self.page = next((page for page in pages
                                          if not page.is_closed() and page.url == "about:blank"), None)
                        if self.page is None:
                            self.page = self.context.new_page()
                        # A window may appear and exit before its first page is usable.
                        self.page.evaluate("() => document.readyState")
                        self.window_state = initial_window(self.page, self.maximized, self.width, self.height)
                        if self._stop_event.is_set():
                            return
                        if self._messages is not None:
                            attach_game_events(self.page, self._messages)
                        if self.download_diagnostics:
                            attach_download_diagnostics(self.page, LOGGER)
                        try:
                            attach_replay_export(self.page, self._action_queue.put)
                        except TargetClosedError:
                            raise
                        except (OSError, ValueError, PlaywrightError) as exc:
                            LOGGER.warning("Replay export unavailable (%s)", type(exc).__name__)
                        if attempt.store_extensions:
                            self.replay_setup = ReplaySetup(self.context, attempt.engine)
                        LOGGER.info("Browser ready engine=%s profile=%s window=%s", attempt.engine,
                                    attempt.folder, self.window_state)
                        stage = "running"
                        self._run_page(url)
                        LOGGER.info("Browser window closed engine=%s", attempt.engine)
                    return
                except Exception as exc:
                    if self._stop_event.is_set():
                        return
                    if stage == "running" and isinstance(exc, TargetClosedError):
                        LOGGER.info("Browser window closed engine=%s", attempt.engine)
                        return
                    detail = f"{attempt.engine} {stage} · {failure_detail(exc)}"
                    LOGGER.warning("Browser failed profile=%s %s", attempt.folder, detail)
                    failures.append(detail)
                    if stage == "running":
                        break
                finally:
                    self.init_vars()
            if not self._stop_event.is_set():
                self.launch_error = "\n".join(failures)
                LOGGER.error("No usable browser session after %d attempt(s)", len(failures))
        except Exception as exc:
            self.launch_error = failure_detail(exc)
            LOGGER.error("Browser setup failed: %s", self.launch_error)
        finally:
            self.active_engine = None
            if self._messages is not None:
                self._messages = queue.SimpleQueue()
                self._messages.put(None)
            self._clear_action_queue()

    def _run_page(self, url):
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except TargetClosedError:
            raise
        except PlaywrightError as exc:
            LOGGER.warning("Page navigation failed (%s). Check your network and certificate.",
                           type(exc).__name__)

        self._clear_action_queue()
        while not self._stop_event.is_set() and not self.page.is_closed():
            self.fps_counter.frame()
            if time.time() - self._last_update_time > 1:
                self._page_title = self.page.title()
                # OS display scaling is not browser zoom. CSS coordinates are DPI-independent.
                self.zoomlevel_check = self.page.evaluate("() => window.visualViewport?.scale ?? 1")
                self._last_update_time = time.time()
                if self.replay_setup and self.replay_setup.deadline:
                    try:
                        self.replay_setup.poll()
                    except PlaywrightError as exc:
                        LOGGER.warning("Could not open replay script installer (%s)", type(exc).__name__)

            try:
                action = self._action_queue.get_nowait()
            except queue.Empty:
                # Playwright dispatches sync callbacks only during API calls.
                self.page.wait_for_timeout(5)
                continue
            try:
                action()
            except Exception as exc:
                LOGGER.error("Error processing action (%s)", type(exc).__name__)

    def _clear_action_queue(self):
        """ Clear the action queue"""
        while True:
            try:
                self._action_queue.get_nowait()
            except queue.Empty:
                break

    def stop(self, join_thread:bool=False):
        """ Shutdown browser thread"""
        if self.is_running():
            self._stop_event.set()
            if join_thread:
                self._browser_thread.join()

    def is_running(self):
        """ return True if browser thread is still running"""
        if self._browser_thread and self._browser_thread.is_alive():
            return True
        else:
            return False

    def is_page_normal(self):
        """ return True if page is loaded """
        if self.page:
            if self._page_title:
                return True
        else:
            return False

    def is_overlay_working(self):
        """ return True if overlay is on and working"""
        if self.page is None:
            return False
        if self._canvas_id is None:
            return False
        return True

    def mouse_move(self, x:int, y:int, steps:int=5, blocking:bool=False):
        """ Queue action: mouse move to (x,y) on viewport
        if block, wait until action is done"""
        finish_event = threading.Event()
        self._action_queue.put(lambda: self._action_mouse_move(x, y, steps, finish_event))
        if blocking:
            finish_event.wait()

    def mouse_click(self, delay:float=80, blocking:bool=False):
        """ Queue action: mouse click at (x,y) on viewport
        if block, wait until action is done"""
        finish_event = threading.Event()
        self._action_queue.put(lambda: self._action_mouse_click(delay, finish_event))
        if blocking:
            finish_event.wait()

    def mouse_down(self, blocking:bool=False):
        """ Queue action: mouse down on page"""
        finish_event = threading.Event()
        self._action_queue.put(lambda: self._action_mouse_down(finish_event))
        if blocking:
            finish_event.wait()

    def mouse_up(self,blocking:bool=False):
        """ Queue action: mouse up on page"""
        finish_event = threading.Event()
        self._action_queue.put(lambda: self._action_mouse_up(finish_event))
        if blocking:
            finish_event.wait()

    def mouse_wheel(self, dx:float, dy:float, blocking:bool=False):
        """ Queue action for mouse wheel"""
        finish_event = threading.Event()
        self._action_queue.put(lambda: self._action_mouse_wheel(dx, dy, finish_event))
        if blocking:
            finish_event.wait()

    def auto_hu(self):
        """ Queue action: Autohu action"""
        self._action_queue.put(self._action_autohu)

    def start_overlay(self):
        """ Queue action: Start showing the overlay"""
        self._last_botleft_text = None
        self._last_guide = None
        self._action_queue.put(self._action_start_overlay)

    def stop_overlay(self):
        """ Queue action: Stop showing the overlay"""
        self._action_queue.put(self._action_stop_overlay)

    def overlay_update_guidance(self, guide_str:str, option_subtitle:str, options:list):
        """ Queue action: update text area
        params:
            guide_str(str): AI guide str (recommendation action)
            option_subtitle(str): subtitle for options (display before option list)
            options(list): list of (str, float), indicating action/tile with its probability """
        if self._last_guide == (guide_str, option_subtitle, options):  # skip if same guide
            return
        self._action_queue.put(lambda: self._action_overlay_update_guide(guide_str, option_subtitle, options))

    def overlay_clear_guidance(self):
        """ Queue action: clear overlay text area"""
        if self._last_guide is None:  # skip if already cleared
            return
        self._action_queue.put(self._action_overlay_clear_guide)

    def overlay_update_botleft(self, text:str):
        """ update bot-left corner text area
        params:
            text(str): Text, can have linebreak '\n'. None to clear text
        """
        if text == self._last_botleft_text:     # skip if same text
            return
        self._action_queue.put(lambda: self._action_overlay_update_botleft(text))


    def screen_shot(self) -> bytes | None:
        """ Take broswer page screenshot and return buff if success, or None if not"""
        if not self.is_page_normal():
            return None
        res_queue = queue.Queue()
        try:
            self._action_queue.put(lambda: self._action_screen_shot(res_queue))
            res:BytesIO = res_queue.get(True,5)
        except queue.Empty:
            return None
        except Exception as e:
            LOGGER.error("Error taking screenshot: %s", e, exc_info=True)
            return None

        if res is None:
            return None
        else:
            return res

    def _action_mouse_move(self, x:int, y:int, steps:int, finish_event:threading.Event):
        """ move mouse to (x,y) with steps, and set finish_event when done"""
        try:
            px, py = GameArea.measure(self.page).point(x, y, self.width)
            self.page.mouse.move(x=px, y=py, steps=steps)
        finally:
            finish_event.set()

    def _action_mouse_click(self, delay:float, finish_event:threading.Event):
        """ mouse click on page at (x,y)"""
        # self.page.mouse.click(x=x, y=y, delay=delay)
        self.page.mouse.down()
        self.page.wait_for_timeout(delay)
        self.page.mouse.up()
        finish_event.set()

    def _action_mouse_down(self, finish_event:threading.Event):
        """ mouse down on page"""
        self.page.mouse.down()
        finish_event.set()

    def _action_mouse_up(self, finish_event:threading.Event):
        """ mouse up on page"""
        self.page.mouse.up()
        finish_event.set()

    def _action_mouse_wheel(self, dx:float, dy:float, finish_event:threading.Event):
        self.page.mouse.wheel(dx, dy)
        finish_event.set()

    def _action_autohu(self):
        """ call autohu function in page"""
        self.page.evaluate("() => view.DesktopMgr.Inst.setAutoHule(true)")

    def _action_start_overlay(self):
        """ Display overlay on page. Will ignore if already exist, or page is None"""

        if self.is_overlay_working():   # skip if overlay already working
            return
        self._canvas_id = utils.random_str(8) # random 8-byte alpha-numeric string
        js_code = f"""(() => {{
            // Create a canvas element and add it to the document body
            const canvas = document.createElement('canvas');
            canvas.id = '{self._canvas_id}';
            canvas.width = {self.width}; // Width of the canvas
            canvas.height = {self.height}; // Height of the canvas
            
            // Set styles to ensure the canvas is on top
            canvas.style.position = 'fixed'; // Use 'fixed' or 'absolute' positioning
            // Let the browser reposition the overlay immediately on every resize.
            canvas.style.left = '50%';
            canvas.style.top = '50%';
            canvas.style.transform = 'translate(-50%, -50%)';
            canvas.style.width = 'min(100vw, calc(100vh * 16 / 9))';
            canvas.style.height = 'min(100vh, 56.25vw)';
            canvas.style.zIndex = '9999999'; // High z-index to ensure it is on top
            canvas.style.pointerEvents = 'none'; // Make the canvas click-through
            document.body.appendChild(canvas);            
            }})()"""
        self.page.evaluate(js_code)

    def _action_stop_overlay(self):
        """ Remove overlay from page"""

        if self.is_overlay_working() is False:
            return
        js_code = f"""(() => {{
            const canvas = document.getElementById('{self._canvas_id}');
            if (canvas) {{
                canvas.remove();
            }}
            }})()"""
        self.page.evaluate(js_code)
        self._canvas_id = None
        self._botleft_text = None
        self._last_guide = None

    def _overlay_text_params(self):
        font_size = int(self.height/45)  # e.g., 22
        line_space = int(self.height/45/2)
        min_box_width = font_size * 15  # Minimum box width
        initial_box_height = line_space * 2 + (font_size + line_space) * 6  # based on number of lines
        box_top = int(self.height * 0.44)  # Distance from the top
        box_left = int(self.width * 0.14)  # Distance from the left
        return (font_size, line_space, min_box_width, initial_box_height, box_top, box_left)

    def _action_overlay_update_guide(self, line1: str, option_title: str, options: list[tuple[str, float]]):
        if not self.is_overlay_working():
            return

        font_size, line_space, min_box_width, initial_box_height, box_top, box_left = self._overlay_text_params()
        if options:
            options_data = [[text, f"{perc*100:4.0f}%"] for text, perc in options]
        else:
            options_data = []

        js_code = f"""
        (() => {{
            const canvas = document.getElementById('{self._canvas_id}');
            if (!canvas || !canvas.getContext) {{
                return;
            }}
            const ctx = canvas.getContext('2d');

            // Measure the first line of text to determine box width
            ctx.font = "{font_size * 2}px Arial";
            const firstLineMetrics = ctx.measureText("{line1}");
            let box_width = Math.max(firstLineMetrics.width + {font_size}*2, {min_box_width}); // set minimal width
            let box_height = {initial_box_height}; // Pre-defined box height based on number of lines
            
            // Clear the drawing area
            ctx.clearRect({box_left}, {box_top}, {self.width}-{box_left}, {initial_box_height});            
            // Draw the semi-transparent background box
            ctx.clearRect({box_left}, {box_top}, box_width, box_height);
            ctx.fillStyle = "rgba(0, 0, 0, 0.5)";
            ctx.fillRect({box_left}, {box_top}, box_width, box_height);

            // Reset font to draw the first line
            ctx.fillStyle = "#FFFFFF";
            ctx.textBaseline = "top";
            ctx.fillText("{line1}", {box_left} + {font_size}, {box_top} + {line_space} * 2);

            // Adjust y-position for the subtitle and option lines
            let yPos = {box_top} + {font_size * 2} + {line_space} * 4; // Position after the first line
            ctx.font = "{font_size}px Arial"; // Font size for options subtitle and lines
            
            // Draw options subtitle
            ctx.fillText("{option_title}", {box_left} + {font_size}*2, yPos);
            yPos += {font_size} + {line_space}; // Adjust yPos for option lines

            // Draw each option line
            const options = {options_data};
            options.forEach(option => {{
                const [text, perc] = option;
                ctx.fillText(text, {box_left} + {font_size}*2, yPos); // Draw option text
                // Calculate right-aligned percentage position and draw
                const percWidth = ctx.measureText(perc).width;
                ctx.fillText(perc, {box_left} + {font_size}*11, yPos);
                yPos += {font_size} + {line_space}; // Adjust yPos for the next line
            }});
        }})();"""
        self.page.evaluate(js_code)
        self._last_guide = (line1, option_title, options)

    def _action_overlay_clear_guide(self):
        """ delete text and the background box"""
        if self.is_overlay_working() is False:
            return
        font_size, line_space, min_box_width, initial_box_height, box_top, box_left = self._overlay_text_params()

        js_code = f"""(() => {{
            const canvas = document.getElementById('{self._canvas_id}');
            if (!canvas || !canvas.getContext) {{
                return;
            }}
            const ctx = canvas.getContext('2d');

            // Clear the drawing area
            ctx.clearRect({box_left}, {box_top}, {self.width}-{box_left}, {initial_box_height});
        }});"""
        self.page.evaluate(js_code)
        self._last_guide = None

    def _action_overlay_update_botleft(self, text:str=None):
        if self.is_overlay_working() is False:
            return

        font_size = int(self.height/48)
        box_top = 0.885
        box_left = 0
        box_width = 0.115
        box_height = 1- box_top

        # Escape JavaScript special characters and convert newlines
        js_text = text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') if text else ''

        js_code = f"""(() => {{
            // find canvas context
            const canvas = document.getElementById('{self._canvas_id}');
            if (!canvas || !canvas.getContext) {{
                return;
            }}
            const ctx = canvas.getContext('2d');  
            
            // clear box          
            const box_left = canvas.width * {box_left};
            const box_top = canvas.height * {box_top};
            const box_width = canvas.width * {box_width};
            const box_height = canvas.height * {box_height};
            ctx.clearRect(box_left, box_top, box_width, box_height);
            
            // transparent box background
            ctx.fillStyle = "rgba(0, 0, 0, 0.2)";
            ctx.fillRect(box_left, box_top, box_width, box_height);            
            
            // draw text
            const text = "{js_text}"
            if (!text) {{
                return; // Skip drawing if text is empty
            }}
            
            ctx.fillStyle = "#FFFFFF";
            ctx.textBaseline = "top"
            ctx.font = "{font_size}px Arial";
            
            // Split text into lines and draw each line
            const lines = text.split('\\n');
            const textX = {font_size} * 0.25
            let startY = canvas.height * {box_top} + {font_size}*0.5;
            const lineHeight = {font_size} * 1.2; // Adjust line height as needed
            lines.forEach((line, index) => {{
                ctx.fillText(line, canvas.width * {box_left} + textX, startY + (lineHeight * index));
            }});            
        }})()"""
        self.page.evaluate(js_code)
        self._last_botleft_text = text

    def _overlay_update_indicators(self, bars:list):
        """ Update the indicators on overlay """
        # TODO
        for x,y,height in bars:
            pass


    def _action_screen_shot(self, res_queue:queue.Queue, time_ms:int=5000):
        """ take screen shot from browser page
        Params:
            res_queue: queue for saving the image buff data"""
        if self.is_page_normal():
            try:
                ss_bytes = self.page.screenshot(timeout=time_ms, scale="css",
                                                clip=GameArea.measure(self.page).clip())
                res_queue.put(ss_bytes)
            except Exception as e:
                LOGGER.error("Error taking screenshot: %s", e, exc_info=True)
                res_queue.put(None)
        else:
            res_queue.put(None)
            LOGGER.debug("Page not loaded, no screenshot")

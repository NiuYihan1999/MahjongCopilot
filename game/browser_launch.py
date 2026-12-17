"""Browser startup policy and safe diagnostics for the portable build."""
from dataclasses import dataclass
from pathlib import Path
import re
import traceback

from playwright._impl._errors import TargetClosedError
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from common.utils import Folder


@dataclass(frozen=True)
class Launch:
    engine: str
    folder: str
    extensions: tuple[str, ...] = ()
    recovery: bool = False
    store_extensions: bool = False


def candidates(use_edge, extensions, *, store_extensions=False):
    """Respect the existing profile and only fall back if startup fails."""
    if use_edge and not extensions:
        yield Launch("Edge", Folder.EDGE_DATA, store_extensions=store_extensions)
    yield Launch("Chrome", Folder.BROWSER_DATA, extensions, store_extensions=store_extensions)
    # Keep a separate persistent profile without extensions or cache tuning.
    yield Launch("Chrome", Folder.RECOVERY_DATA, recovery=True)


def failure_detail(error):
    """Never log raw Playwright errors: they can contain URLs and launch arguments."""
    text = str(error).lower()
    reason = "unexpected"
    if any(x in text for x in ("processsingleton", "profile in use", "user data directory is already in use",
                               "profile is already in use", "singletonlock")):
        reason = "profile-locked"
    elif isinstance(error, FileNotFoundError) or "executable doesn't exist" in text or "not found at" in text:
        reason = "not-found"
    elif isinstance(error, PermissionError) or "access is denied" in text or "eacces" in text:
        reason = "permission"
    elif "connection closed while reading from the driver" in text:
        reason = "driver-disconnected"
    elif "crashed" in text:
        reason = "crash"
    elif isinstance(error, TargetClosedError) or "target page, context or browser has been closed" in text:
        reason = "closed"
    elif isinstance(error, (TimeoutError, PlaywrightTimeout)):
        reason = "timeout"
    detail = f"{reason} ({type(error).__name__})"
    code = re.search(r'process did exit: exitcode=(-?\d{1,12})\b', text)
    if code:
        detail += f" exitCode={code[1]}"
    if getattr(error, "winerror", None) is not None:
        detail += f" winerror={error.winerror}"
    if reason == "unexpected" and error.__traceback__:
        last = traceback.extract_tb(error.__traceback__)[-1]
        detail += f" at {Path(last.filename).name}:{last.lineno}"
    return detail

"""Own window of the application.

The page is shown by Edge or Chrome started in "app" mode: one window without address bar, tabs and
menus, with its own profile folder. Nothing has to be installed – Edge is part of Windows. Without
such a browser the page opens in the default browser as an ordinary tab.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from . import settings

WINDOWS_BROWSERS = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                    r"BraveSoftware\Brave-Browser\Application\brave.exe", r"Chromium\Application\chrome.exe")
MAC_BROWSERS = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                "/Applications/Chromium.app/Contents/MacOS/Chromium")
LINUX_BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                  "microsoft-edge-stable", "brave-browser")


def find_browser(platform: str = sys.platform, environ=os.environ) -> str:
    """Path of a browser that can show the page as a window of its own ("" when there is none)."""
    chosen = environ.get("MAPA_KODU_BROWSER", "")
    if chosen:
        return chosen if os.path.isfile(chosen) else shutil.which(chosen) or ""
    if platform.startswith("win"):
        for base in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
            folder = environ.get(base, "")
            for relative in WINDOWS_BROWSERS:
                path = os.path.join(folder, *relative.split("\\")) if folder else ""
                if path and os.path.isfile(path):
                    return path
        return ""
    if platform == "darwin":
        return next((path for path in MAC_BROWSERS if os.path.isfile(path)), "")
    return next((found for found in map(shutil.which, LINUX_BROWSERS) if found), "")


def command(browser: str, url: str) -> list:
    profile = os.path.join(settings.home(), "okno")
    return [browser, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--window-size=1440,900"]


def open_window(url: str):
    """Starts the window; returns its process, or None when no suitable browser is installed."""
    browser = find_browser()
    if not browser:
        return None
    try:
        return subprocess.Popen(command(browser, url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError:
        return None

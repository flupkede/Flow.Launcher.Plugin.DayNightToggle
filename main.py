# -*- coding: utf-8 -*-

import ctypes
import os
import re
import sys
import winreg
from typing import Literal

parent_folder_path = os.path.abspath(os.path.dirname(__file__))
sys.path.append(parent_folder_path)
sys.path.append(os.path.join(parent_folder_path, "lib"))
sys.path.append(os.path.join(parent_folder_path, "plugin"))


from flowlauncher import FlowLauncher

Theme = Literal["light", "dark"]

THEME_PATH = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"

THEMES_DIR = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Themes")
# Legacy file applied by earlier versions of this plugin; kept as a
# fallback because it may still be the machine's active theme.
BASE_THEME_CANDIDATES = [
    os.path.join(THEMES_DIR, "Custom.theme"),
    os.path.join(THEMES_DIR, "DayNightToggle.theme"),
    os.path.expandvars(r"%SystemRoot%\resources\Themes\aero.theme"),
]
THEMES_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes"


class ToggleWindowsTheme(FlowLauncher):
    def query(self, query):
        new_theme = opposite_theme(current_theme()).capitalize()
        return [
            {
                "Title": f"Enable {new_theme} Mode",
                "SubTitle": "Toggle Windows Theme (Light/Dark)",
                "IcoPath": "Images/app.png",
                "JsonRPCAction": {
                    "method": "toggle_windows_theme",
                    "parameters": [],
                },
            }
        ]

    def toggle_windows_theme(self):
        try:
            toggle_theme()
        except Exception:
            import traceback

            with open(
                os.path.join(parent_folder_path, "error.log"), "a", encoding="utf-8"
            ) as f:
                f.write(traceback.format_exc() + "\n")
            raise


def toggle_theme():
    new_theme = opposite_theme(current_theme())
    set_theme(new_theme)


def opposite_theme(theme: Theme) -> Theme:
    return "light" if theme == "dark" else "dark"


def current_theme() -> Theme:
    if get_reg("AppsUseLightTheme") == 0:
        return "dark"
    return "light"


def set_theme(theme: Theme):
    value = 0 if theme == "dark" else 1
    set_reg("AppsUseLightTheme", value)
    set_reg("SystemUsesLightTheme", value)
    broadcast_message("ImmersiveColorSet")
    sync_theme_file(theme)


def active_theme_file():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEMES_KEY) as key:
            path, _ = winreg.QueryValueEx(key, "CurrentTheme")
    except OSError:
        path = None
    if path and os.path.isfile(path):
        return path
    return next((p for p in BASE_THEME_CANDIDATES if os.path.isfile(p)), None)


def sync_theme_file(theme: Theme):
    # Windows Settings persists a mode switch by patching SystemMode/AppMode
    # into the active .theme file; if that file disagrees with the
    # Personalize registry values, Windows can silently revert the change.
    # Patching it here keeps the same persistent state Settings leaves
    # behind. Deliberately NOT applied via the registered handler
    # (rundll32 themecpl.dll,OpenThemeAction): invoking it is exactly what
    # opened the Settings app after every toggle. The registry write and
    # the WM_SETTINGCHANGE/WM_THEMECHANGED broadcasts above are what
    # actually apply the mode to running windows.
    path = active_theme_file()
    if path is None:
        return

    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
            content = f.read()
    except OSError:
        return

    content = patch_theme_mode(content, theme.capitalize())

    try:
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write(content)
    except OSError:
        # e.g. a built-in theme under %SystemRoot%, which needs admin to
        # write. The mode itself is already applied via the registry and
        # broadcasts; only the file sync is skipped.
        pass


def patch_theme_mode(content: str, mode: str) -> str:
    section = re.search(r"(?im)^\[VisualStyles\][^\[]*", content)
    if not section:
        return content.rstrip("\n") + f"\n\n[VisualStyles]\nSystemMode={mode}\nAppMode={mode}\n"

    block = section.group(0)
    block, n1 = re.subn(r"(?im)^SystemMode=.*$", f"SystemMode={mode}", block)
    block, n2 = re.subn(r"(?im)^AppMode=.*$", f"AppMode={mode}", block)
    if not n1:
        block = block.rstrip("\n") + f"\nSystemMode={mode}\n"
    if not n2:
        block = block.rstrip("\n") + f"\nAppMode={mode}\n"

    return content[: section.start()] + block + content[section.end():]


def get_reg(name):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEME_PATH) as key:
        value, _ = winreg.QueryValueEx(key, name)
        return value


def set_reg(name, value):
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, THEME_PATH, 0, winreg.KEY_WRITE)
    winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
    winreg.CloseKey(key)


def broadcast_message(message):
    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    WM_THEMECHANGED = 0x031A
    SMTO_ABORTIFHUNG = 0x0002

    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_SETTINGCHANGE,
        0,
        message,
        SMTO_ABORTIFHUNG,
        5000,  # Timeout in milliseconds
        None,
    )
    # WM_SETTINGCHANGE alone updates apps that poll the registry, but
    # Explorer/taskbar/other already-open windows need WM_THEMECHANGED to
    # actually repaint (this is what Windows Settings' own toggle sends).
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_THEMECHANGED,
        0,
        None,
        SMTO_ABORTIFHUNG,
        5000,
        None,
    )


if __name__ == "__main__":
    ToggleWindowsTheme()

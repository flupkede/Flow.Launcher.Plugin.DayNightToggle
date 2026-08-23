# -*- coding: utf-8 -*-

import ctypes
import os
import re
import subprocess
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
BASE_THEME_CANDIDATES = [
    os.path.join(THEMES_DIR, "Custom.theme"),
    os.path.expandvars(r"%SystemRoot%\resources\Themes\aero.theme"),
]
TOGGLE_THEME_PATH = os.path.join(THEMES_DIR, "DayNightToggle.theme")
RUNDLL32 = os.path.expandvars(r"%SystemRoot%\system32\rundll32.exe")
THEMECPL = os.path.expandvars(r"%SystemRoot%\system32\themecpl.dll")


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
    apply_theme_file(theme)


def apply_theme_file(theme: Theme):
    # The registry write + WM_SETTINGCHANGE broadcast above is what most
    # dark-mode-toggle scripts do, but on some systems (observed on Windows
    # 11) it does not reliably repaint Explorer/the taskbar/Start, and the
    # change to dark can silently get reverted back to light shortly after.
    # Windows Settings applies the mode by writing SystemMode/AppMode into
    # the active .theme file and opening it through its registered handler
    # (themecpl.dll,OpenThemeAction). Doing the same here routes the change
    # through the same code path Windows Settings itself uses, which is
    # what actually makes it stick in both directions.
    mode = theme.capitalize()
    src = next((p for p in BASE_THEME_CANDIDATES if os.path.isfile(p)), None)
    if src is None:
        return

    try:
        with open(src, "r", encoding="utf-8-sig", errors="ignore") as f:
            content = f.read()
    except OSError:
        return

    content = patch_theme_mode(content, mode)

    os.makedirs(THEMES_DIR, exist_ok=True)
    with open(TOGGLE_THEME_PATH, "w", encoding="utf-8-sig") as f:
        f.write(content)

    subprocess.run(
        [RUNDLL32, f"{THEMECPL},OpenThemeAction", TOGGLE_THEME_PATH],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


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

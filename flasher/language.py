"""Shared desktop language policy. Persist explicit choices only."""
import ctypes
import json
import os
import sys
from pathlib import Path


def resolve(saved, system):
    if saved in ("zh", "en"):
        return saved
    tag = (system or "").strip().lower().replace("_", "-")
    return "zh" if not tag or tag.split("-")[0] == "zh" else "en"


def windows_language():
    try:
        name = ctypes.create_unicode_buffer(85)
        api = ctypes.windll.kernel32
        language = api.GetUserDefaultUILanguage()
        if language and api.LCIDToLocaleName(language, name, len(name), 0):
            return name.value
    except (AttributeError, OSError):
        pass
    return ""


class DesktopLanguage:
    def __init__(self, data_dir, system):
        self.path = Path(data_dir) / ".local" / "language"
        self.system = system
        self.changed = None
        try:
            value = self.path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            value = None
        self.saved = value if value in ("zh", "en") else None

    def settings(self):
        return {"system": self.system, "saved": self.saved}

    @property
    def current(self):
        return resolve(self.saved, self.system)

    def save(self, value):
        if value not in ("zh", "en"):
            raise ValueError("Invalid language")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(value, encoding="ascii")
        self.saved = value
        if self.changed:
            self.changed(value == "en")


def catalog_path():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return root / "studio/static/messages.json"


def startup_error(data_dir, log):
    english = DesktopLanguage(data_dir, windows_language()).current == "en"
    title = "LumaFlash 错误"
    message = "LumaFlash 启动异常，日志已保存至"
    if english:
        try:
            catalog = json.loads(catalog_path().read_text(encoding="utf-8"))
            title, message = catalog[title], catalog[message]
        except (OSError, ValueError, KeyError):
            title, message = "LumaFlash Error", "LumaFlash could not start. Log saved to"
    return title, message + "\n" + os.fspath(log)

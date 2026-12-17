"""Paths and settings shared by the whole app.

Everything that must be writable (database, images, backups, browser profile) lives in
DATA_DIR. When running from source that is the project folder, so existing installs keep
working. When running as a packaged program it is a per-user folder, because the program's
own folder is read-only.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

APP_NAME = "Figure Pre-Order Indexer"
APP_VERSION = "2.0.0"
KOFI_URL = "https://ko-fi.com/valerianai"
REPO_URL = "https://github.com/Valerian-AI/amiami-preorder-index"

FROZEN = bool(getattr(sys, "frozen", False))
# Read-only resources (templates, static files). Inside a PyInstaller bundle this is _MEIPASS.
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _default_data_dir() -> Path:
    override = os.getenv("FPI_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if FROZEN:
        if sys.platform.startswith("win"):
            base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        return base / "FigurePreOrderIndexer"
    return Path(__file__).resolve().parent


DATA_DIR = _default_data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "amiami.db"  # file name kept so existing databases are picked up
IMAGES_DIR = DATA_DIR / "images"
BACKUPS_DIR = DATA_DIR / "backups"
PROFILE_DIR = DATA_DIR / ".pw-profile"
for _folder in (IMAGES_DIR, BACKUPS_DIR, PROFILE_DIR):
    _folder.mkdir(parents=True, exist_ok=True)


def _read_env_text(path: Path) -> str | None:
    """Read a .env file whatever editor saved it.

    Windows PowerShell's ">" writes UTF-16 and Notepad can add a UTF-8 BOM, so both are
    handled. Returns None (instead of crashing the app) if the file can't be decoded.
    """
    raw = path.read_bytes()
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE loader so no extra dependency is needed."""
    if not path.exists():
        return
    text = _read_env_text(path)
    if text is None:
        logging.getLogger("fpi").warning(
            "Ignoring %s: it is not valid text. Re-save it as UTF-8 (for example in Notepad).",
            path.name,
        )
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(DATA_DIR / ".env")


def env(name: str, default: str = "") -> str:
    """Read FPI_<name>, falling back to the older AMIAMI_<name> spelling."""
    return (os.getenv(f"FPI_{name}") or os.getenv(f"AMIAMI_{name}") or default).strip()


# Name pre-filled in "Ordered By" until the user picks one in Settings.
DEFAULT_ORDERED_BY = env("DEFAULT_ORDERED_BY") or "Me"

# Exchange-rate sources (Frankfurter). The first that answers wins.
_custom_fx = env("FX_API_URL").rstrip("/")
if _custom_fx.endswith("/latest"):
    _custom_fx = _custom_fx[: -len("/latest")]
FX_API_BASES = [_custom_fx] if _custom_fx else [
    "https://api.frankfurter.dev/v1",
    "https://api.frankfurter.app",
]

# "msedge", "chrome" or "chromium". Empty means: pick automatically.
BROWSER = env("BROWSER").lower()
# Optional full path to a Chromium-based browser program (advanced; mainly for Linux/macOS).
BROWSER_PATH = env("BROWSER_PATH")

HOST = env("HOST") or "127.0.0.1"
PORT = int(env("PORT") or "8000")

"""Small settings module. Optional overrides come from a local `.env` file
(ignored by git) or from real environment variables."""

import logging
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent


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
        logging.getLogger("amiami").warning(
            "Ignoring %s: it is not valid text. Re-save it as UTF-8 (for example in Notepad).", path.name
        )
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")

# Name pre-filled in the "Ordered By" field. Set AMIAMI_DEFAULT_ORDERED_BY in .env.
DEFAULT_ORDERED_BY = os.getenv("AMIAMI_DEFAULT_ORDERED_BY", "").strip() or "Me"

# Exchange-rate source (Frankfurter). Override if the host ever changes.
FX_API_URL = os.getenv("AMIAMI_FX_API_URL", "https://api.frankfurter.app/latest")

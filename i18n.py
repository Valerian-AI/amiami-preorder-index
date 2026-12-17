"""UI text. English is the base; other languages only need the keys they translate."""

from __future__ import annotations

import json
from functools import cache

from config import APP_DIR

I18N_DIR = APP_DIR / "static" / "i18n"


@cache
def load_strings(lang: str) -> dict:
    base = json.loads((I18N_DIR / "en.json").read_text(encoding="utf-8"))
    if lang == "en":
        return base
    path = I18N_DIR / f"{lang}.json"
    if not path.exists():
        return base
    return {**base, **json.loads(path.read_text(encoding="utf-8"))}

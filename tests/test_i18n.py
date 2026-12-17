"""Keeps the two languages complete and in sync with the code that uses them."""

import json
import re
from pathlib import Path

import pytest

import database

ROOT = Path(__file__).resolve().parents[1]
EN = json.loads((ROOT / "static/i18n/en.json").read_text(encoding="utf-8"))
ES = json.loads((ROOT / "static/i18n/es.json").read_text(encoding="utf-8"))
JS = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
HTML = (ROOT / "templates/index.html").read_text(encoding="utf-8")
PY_FILES = [p for p in ROOT.glob("*.py")] + list((ROOT / "vendors").glob("*.py"))
PY = "\n".join(p.read_text(encoding="utf-8") for p in PY_FILES)

PLACEHOLDER = re.compile(r"\{(\w+)\}")
# Spanish text that is legitimately the same as English.
SAME_IN_SPANISH = {"card.days_n", "th.total", "totals.total_cur", "add.url_placeholder"}
DYNAMIC_PREFIXES = ("status.", "errors.", "warnings.")
PLURAL_BASES = ("items", "reminders.in_days", "reminders.overdue", "history.changes")


def test_both_languages_have_the_same_keys():
    assert set(EN) == set(ES), (sorted(set(EN) - set(ES)), sorted(set(ES) - set(EN)))


def test_placeholders_match_between_languages():
    for key, text in EN.items():
        assert set(PLACEHOLDER.findall(text)) == set(PLACEHOLDER.findall(ES[key])), key


def test_nothing_is_left_untranslated_or_empty():
    for key, text in ES.items():
        assert text.strip(), key
        if key not in SAME_IN_SPANISH:
            assert text != EN[key], f"{key} looks untranslated"


def _quoted_keys(source: str) -> set[str]:
    """Everything in the page code that looks like a text key, dotted or a single word."""
    keys = set(re.findall(r"""['"]([a-z]+\.[A-Za-z_]+(?: [A-Za-z]+)?)['"]""", source))
    keys |= set(re.findall(r"""(?<![A-Za-z0-9_])t\(\s*['"]([^'"]+)['"]""", source))
    keys |= set(re.findall(r"""plural\([^,()]+(?:\([^()]*\))?[^,()]*,\s*['"]([^'"]+)['"]""", source))
    return keys


def test_every_key_used_by_the_page_exists():
    namespaces = {k.split(".")[0] for k in EN if "." in k}
    used = {k for k in _quoted_keys(JS + HTML) if k.split(".")[0] in namespaces}
    missing = sorted(
        k for k in used
        if k not in EN and k not in PLURAL_BASES and not any(k.startswith(p) for p in DYNAMIC_PREFIXES)
    )
    assert not missing, missing
    # t('status.' + x) style lookups are checked separately below
    plain = set(re.findall(r"""(?<![A-Za-z0-9_])t\(\s*['"]([^'"]+)['"]""", JS + HTML))
    assert not [k for k in plain if not k.endswith(".") and k not in EN and k not in PLURAL_BASES], plain - set(EN)


def test_plural_keys_exist_in_both_forms():
    for base in PLURAL_BASES:
        assert f"{base}_one" in EN and f"{base}_other" in EN, base


def test_every_status_has_a_label():
    for status in database.STATUSES:
        assert f"status.{status}" in EN and f"status.{status}" in ES


def test_every_error_code_raised_by_the_backend_has_a_message():
    codes = set(re.findall(r"""api_error\(\s*\d+\s*,\s*["'](\w+)["']""", PY))
    codes |= set(re.findall(r"""VendorError\(\s*["'](\w+)["']""", PY))
    codes |= set(re.findall(r"""SettingsError\(\s*["'](\w+)["']""", PY))
    codes |= {"forbidden_host", "forbidden_origin", "fetch_failed", "validation"}
    codes -= {"vendor_error"}
    missing = sorted(c for c in codes if f"errors.{c}" not in EN)
    assert not missing, missing


def test_every_warning_code_has_a_message():
    codes = set(re.findall(r"""warnings\.append\(\s*["'](\w+)["']""", PY))
    assert {"price_not_found", "name_not_found", "release_not_found", "payment_date_estimated"} <= codes
    assert not [c for c in codes if f"warnings.{c}" not in EN]


def test_no_dead_strings():
    used = _quoted_keys(JS + HTML)
    dead = []
    for key in EN:
        base = re.sub(r"_(one|other)$", "", key)
        if key in used or base in used or key.startswith(DYNAMIC_PREFIXES):
            continue
        dead.append(key)
    assert not dead, dead


def test_server_side_title_is_translated():
    assert "<title>{{ strings['app.title'] }}</title>" in HTML


@pytest.mark.parametrize("lang", ["en", "es"])
def test_strings_load_with_english_fallback(lang):
    from i18n import load_strings

    strings = load_strings(lang)
    assert set(strings) >= set(EN)
    assert load_strings("xx") == load_strings("en")

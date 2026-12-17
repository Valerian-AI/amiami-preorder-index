import pytest

from vendors import VendorError
from vendors import amiami as a


def test_release_from_page_never_returns_page_text():
    assert a.extract_release_from_page("Sign in Cart Menu FIGURE-205113 Price 9,900 JPY TBA") == (None, None)
    assert a.extract_release_from_page("Release Date: Dec-2026 Price 9,900 JPY") == ("Dec-2026", "2026-12-01")
    assert a.extract_release_from_page("Code TOY-1234 later Mar-2027 item") == ("Mar-2027", "2027-03-01")
    assert a.extract_release_from_page("") == (None, None)


def test_typed_release_labels():
    assert a.parse_release_date("December 2026") == ("Dec-2026", "2026-12-01")
    assert a.parse_release_date("Jan-2027") == ("Jan-2027", "2027-01-01")
    assert a.parse_release_date("TBD") == ("TBD", None)
    assert a.parse_release_date("") == (None, None)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.amiami.com/eng/detail/?gcode=FIGURE-205113",
        "https://www.amiami.com/eng/detail/?gcode=figure-205113",
        "https://www.amiami.com/eng/detail/FIGURE-205113/",
        "FIGURE-205113",
    ],
)
def test_gcode_forms(url):
    assert a.extract_gcode(url) == "FIGURE-205113"


@pytest.mark.parametrize("url", ["https://x/?gcode=../../evil", "https://x/?gcode=a/b", "https://x/?gcode=", "hello"])
def test_bad_gcodes_are_rejected(url):
    with pytest.raises(VendorError) as err:
        a.extract_gcode(url)
    assert err.value.code == "invalid_url"


def test_matches_only_amiami():
    assert a.matches("https://www.amiami.com/eng/detail/?gcode=FIGURE-1")
    assert a.matches("https://www.amiami.jp/top/detail/detail?gcode=GOODS-1")
    assert a.matches("GOODS-00123456")
    assert not a.matches("https://www.goodsmile.com/en/product/1")
    assert not a.matches("https://notamiami.com/x")


def test_price_parsing():
    assert a.parse_price("Price 12,800 JPY") == 12800
    assert a.parse_price(",,, JPY") is None
    assert a.parse_price("0 JPY") is None
    assert a.parse_price("") is None


def test_title_cleaning_and_challenge_detection():
    assert a.clean_figure_title("Cool Figure - AmiAmi [Character & Hobby Shop]", "FIGURE-1") == "Cool Figure"
    assert a.clean_figure_title("AmiAmi [Character & Hobby Shop]", "FIGURE-1") == "FIGURE-1"
    assert a.clean_figure_title("Just a moment...", "FIGURE-1") == "FIGURE-1"
    assert a.looks_like_challenge_page("<h1>Just a moment...</h1>")
    assert not a.looks_like_challenge_page("Price 9,900 JPY")

"""Rules in style.css whose look depends on another rule not leaking into them."""

import re
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "src" / "loft" / "web" / "style.css").read_text()


def rule(selector: str) -> str:
    return re.search(re.escape(selector) + r"\s*\{(.*?)\}", CSS, re.S).group(1)


def test_the_players_slider_has_no_text_box_padding_or_border():
    # Text boxes get 14px padding and a border. On the player's slider the head would then travel
    # inside that padding while the brass fill spans the whole width, so the head sat ~15px ahead.
    body = rule('input[type="range"][data-scrub]')
    assert re.search(r"padding:\s*0\s*;", body)
    assert re.search(r"border:\s*0\s*;", body)


def test_tile_rows_wrap_on_wide_screens():
    """Review: series and shelf tiles cut off at laptop widths, with no mouse way to scroll to them."""
    assert re.search(r"flex-wrap:\s*wrap", rule(".tile-row"))


def test_each_series_cover_lifts_on_its_own():
    """Hovering a series tile lifted only its middle cover; each cover should lift when it's the one under the mouse."""
    assert ".tile:hover .tile-cover" not in CSS
    lift = rule(".tile-cover:hover")
    assert "translateY(" in lift and "rotate(var(--tilt" in lift

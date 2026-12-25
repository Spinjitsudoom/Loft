"""Matching a comic by its cover: which page is the cover, fingerprints, and choosing a candidate."""
import io
import random
import zipfile

import pytest
from PIL import Image, ImageDraw, ImageFont

from loft import comics, covermatch


def _art(seed: int, size=(600, 900)) -> Image.Image:
    rnd = random.Random(seed)
    im = Image.new("RGB", size, tuple(rnd.randrange(256) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(14):
        x0, y0 = rnd.randrange(size[0]), rnd.randrange(size[1])
        x1, y1 = x0 + rnd.randrange(40, 400), y0 + rnd.randrange(40, 500)
        d.rectangle((x0, y0, x1, y1), fill=tuple(rnd.randrange(256) for _ in range(3)))
    d.text((40, 40), "COMIC", fill="white", font=ImageFont.load_default(size=110))
    return im


def _with_border(im: Image.Image, width: int, colour: str) -> Image.Image:
    out = Image.new("RGB", (im.width + 2 * width, im.height + 2 * width), colour)
    out.paste(im, (width, width))
    return out


def _jpeg(im: Image.Image, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


BIG = None


def _big() -> bytes:
    global BIG
    if BIG is None:
        BIG = _jpeg(_art(5), quality=95)
        assert len(BIG) > 20 * 1024
    return BIG


def _tiny() -> bytes:
    return _jpeg(Image.new("RGB", (20, 30), "white"))


def _cbz(tmp_path, pages: dict, name="c.cbz"):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        for n, data in pages.items():
            z.writestr(n, data)
    return p


def _cand(i, url, series="Valor", number=None, year=1955):
    return {"source": "Comic Vine", "title": f"{series} #{number or i}", "series": series,
            "series_index": number or i, "cover_year": year, "thumb_url": url}


# ---------- fingerprints ----------

def test_same_cover_resized_and_bordered_matches():
    a = covermatch.fingerprint(_jpeg(_art(1)))
    b = covermatch.fingerprint(_jpeg(_art(1).resize((300, 450)), quality=60))
    c = covermatch.fingerprint(_jpeg(_with_border(_art(1), 40, "white")))
    assert covermatch.distance(a, b) <= covermatch.MATCH
    assert covermatch.distance(a, c) <= covermatch.MATCH


def test_different_covers_differ():
    for other in (2, 3, 4):
        assert covermatch.distance(covermatch.fingerprint(_jpeg(_art(1))),
                                   covermatch.fingerprint(_jpeg(_art(other)))) >= covermatch.DIFFERS


def test_not_an_image_has_no_fingerprint():
    assert covermatch.fingerprint(b"<html>") is None
    assert covermatch.fingerprint(b"") is None


# ---------- which page is the cover ----------

def test_cover_page_prefers_named_cover_and_skips_credits(tmp_path):
    assert comics.cover_page(_cbz(tmp_path, {"zz-cover.jpg": _big(), "001.jpg": _big(), "002.jpg": _big()}, "a.cbz")) == "zz-cover.jpg"
    assert comics.cover_page(_cbz(tmp_path, {"000 Pyrate-DCP.jpg": _big(), "001.jpg": _big()}, "b.cbz")) == "001.jpg"
    assert comics.cover_page(_cbz(tmp_path, {"001.jpg": _tiny(), "002.jpg": _big()}, "c.cbz")) == "002.jpg"
    assert comics.cover_page(_cbz(tmp_path, {"x/fc.jpg": _big(), "x/01.jpg": _big()}, "d.cbz")) == "x/fc.jpg"


def test_cover_page_none_when_first_three_unusable(tmp_path):
    cbz = _cbz(tmp_path, {"a-credits.jpg": _big(), "b-scan.jpg": _big(), "c.jpg": _tiny(), "d.jpg": _big()})
    assert comics.cover_page(cbz) is None
    assert covermatch.file_cover(cbz) is None


def test_file_cover_of_a_broken_file_is_none(tmp_path):
    p = tmp_path / "broken.cbz"
    p.write_bytes(b"PK\x03\x04 not really")
    assert covermatch.file_cover(p) is None
    assert covermatch.file_cover(tmp_path / "missing.cbz") is None


def test_file_cover_reads_the_cover(tmp_path):
    cbz = _cbz(tmp_path, {"001.jpg": _big(), "002.jpg": _jpeg(_art(9))})
    assert covermatch.file_cover(cbz) == _big()


# ---------- comparing with candidates ----------

def test_compare_only_comic_candidates_up_to_six_and_remembers(cfg, monkeypatch):
    calls = []
    art = _jpeg(_art(1))
    monkeypatch.setattr(covermatch, "_fetch", lambda url: calls.append(url) or art)
    cands = [_cand(i, f"https://comicvine.gamespot.com/a/uploads/{i}.jpg") for i in range(1, 9)]
    cands.append({"source": "Hardcover", "title": "Valor", "thumb_url": "https://assets.hardcover.app/y.jpg"})
    got = covermatch.compare(cfg, art, cands)
    assert sorted(got) == list(range(6)) and all(d <= covermatch.MATCH for d in got.values())
    covermatch.compare(cfg, art, cands)
    assert len(calls) == 6                                  # fingerprints are kept


def test_compare_the_same_issue_twice_is_one_download(cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(covermatch, "_fetch", lambda url: calls.append(url) or _jpeg(_art(1)))
    one = _cand(3, "https://comicvine.gamespot.com/a/uploads/3.jpg")
    two = dict(one, source="Metron", thumb_url="https://static.metron.cloud/media/3.jpg")
    got = covermatch.compare(cfg, _jpeg(_art(1)), [one, two])
    assert list(got) == [0] and len(calls) == 1


def test_compare_bad_pictures_are_just_not_compared(cfg, monkeypatch):
    def fetch(url):
        if "404" in url:
            raise OSError("Not found")
        if "html" in url:
            return b"<html>nope</html>"
        return _jpeg(_art(1))
    monkeypatch.setattr(covermatch, "_fetch", fetch)
    cands = [_cand(1, "https://comicvine.gamespot.com/a/404.jpg"),
             _cand(2, "https://comicvine.gamespot.com/a/html.jpg"),
             _cand(3, "http://comicvine.gamespot.com/a/plain-http.jpg"),
             _cand(4, "https://evil.example.com/a.jpg"),
             _cand(5, "")]
    assert covermatch.compare(cfg, _jpeg(_art(1)), cands) == {}


def test_fetch_refuses_other_hosts_and_plain_http():
    for url in ("http://comicvine.gamespot.com/a.jpg", "https://evil.example.com/a.jpg",
                "https://comicvine.gamespot.com.evil.com/a.jpg", "file:///etc/passwd"):
        with pytest.raises(ValueError):
            covermatch._fetch(url)


def test_compare_without_a_cover_compares_nothing(cfg, monkeypatch):
    monkeypatch.setattr(covermatch, "_fetch", lambda url: pytest.fail("no download without a cover"))
    assert covermatch.compare(cfg, None, [_cand(1, "https://comicvine.gamespot.com/a/1.jpg")]) == {}


def test_compare_stops_starting_downloads_after_the_budget(cfg, monkeypatch):
    clock = iter(range(0, 100))
    monkeypatch.setattr(covermatch.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(covermatch, "_fetch", lambda url: _jpeg(_art(1)))
    cands = [_cand(i, f"https://comicvine.gamespot.com/a/{i}.jpg") for i in range(1, 7)]
    assert len(covermatch.compare(cfg, _jpeg(_art(1)), cands, budget=2)) < 6


# ---------- choosing ----------

def _pick(cfg, monkeypatch, pictures: dict, cands, sure, cover=True):
    monkeypatch.setattr(covermatch, "_fetch", lambda url: pictures[url])
    return covermatch.pick(cfg, _jpeg(_art(1)) if cover else None, cands, sure)


def test_one_cover_match_is_chosen_even_without_a_sure_name(cfg, monkeypatch):
    a, b = _cand(3, "https://comicvine.gamespot.com/a/3.jpg"), _cand(4, "https://comicvine.gamespot.com/a/4.jpg")
    chosen, why = _pick(cfg, monkeypatch, {a["thumb_url"]: _jpeg(_art(1)), b["thumb_url"]: _jpeg(_art(2))}, [a, b], [])
    assert chosen is a and why == ""


def test_a_sure_name_whose_cover_differs_is_not_chosen(cfg, monkeypatch):
    a = _cand(3, "https://comicvine.gamespot.com/a/3.jpg")
    chosen, why = _pick(cfg, monkeypatch, {a["thumb_url"]: _jpeg(_art(2))}, [a], [a])
    assert chosen is None and why == "Its cover doesn’t match Valor #3"


def test_two_close_matches_leave_it_to_the_owner(cfg, monkeypatch):
    a, b = _cand(3, "https://comicvine.gamespot.com/a/3.jpg"), _cand(4, "https://comicvine.gamespot.com/a/4.jpg")
    pics = {a["thumb_url"]: _jpeg(_art(1)), b["thumb_url"]: _jpeg(_art(1), quality=40)}
    monkeypatch.setattr(covermatch, "_fetch", lambda url: pics[url])
    dist = iter([2, 5])
    monkeypatch.setattr(covermatch, "distance", lambda x, y: next(dist))
    chosen, why = covermatch.pick(cfg, _jpeg(_art(1)), [a, b], [])
    assert chosen is None and why == "More than one cover matches"


def test_a_clearly_closer_match_wins(cfg, monkeypatch):
    a, b = _cand(3, "https://comicvine.gamespot.com/a/3.jpg"), _cand(4, "https://comicvine.gamespot.com/a/4.jpg")
    monkeypatch.setattr(covermatch, "_fetch", lambda url: _jpeg(_art(1)))
    dist = iter([9, 1])
    monkeypatch.setattr(covermatch, "distance", lambda x, y: next(dist))
    chosen, _ = covermatch.pick(cfg, _jpeg(_art(1)), [a, b], [])
    assert chosen is b


def test_without_a_cover_the_name_rule_decides(cfg, monkeypatch):
    a, b = _cand(3, "https://comicvine.gamespot.com/a/3.jpg"), _cand(4, "https://comicvine.gamespot.com/a/4.jpg")
    assert _pick(cfg, monkeypatch, {}, [a, b], [a], cover=False) == (a, "")
    assert _pick(cfg, monkeypatch, {}, [a, b], [a, b], cover=False) == (None, "")
    assert _pick(cfg, monkeypatch, {}, [a, b], [], cover=False) == (None, "")


def test_a_sure_name_with_an_uncompared_cover_still_counts(cfg, monkeypatch):
    a = _cand(3, "https://comicvine.gamespot.com/a/3.jpg")
    monkeypatch.setattr(covermatch, "_fetch", lambda url: (_ for _ in ()).throw(OSError("down")))
    assert covermatch.pick(cfg, _jpeg(_art(1)), [a], [a]) == (a, "")


# ---------- review fixes ----------

def test_a_plain_picture_has_no_fingerprint():
    noisy = Image.new("RGB", (600, 900), (128, 128, 128))
    d = ImageDraw.Draw(noisy)
    rnd = random.Random(1)
    for _ in range(400):
        x, y = rnd.randrange(600), rnd.randrange(900)
        d.point((x, y), fill=(131, 131, 131))
    assert covermatch.fingerprint(_jpeg(Image.new("RGB", (600, 900), "white"))) is None
    assert covermatch.fingerprint(_jpeg(noisy)) is None
    assert covermatch.fingerprint(_jpeg(_art(1))) is not None


def test_placeholder_pictures_are_never_fetched(cfg, monkeypatch):
    fetched = []
    monkeypatch.setattr(covermatch, "_fetch", lambda u: fetched.append(u) or _jpeg(_art(1)))
    for url in ("https://comicvine.gamespot.com/a/uploads/scale_medium/11122/111222211/6373148-blank.png",
                "https://static.metron.cloud/static/site/img/image-not-found.webp"):
        assert covermatch._print_of(cfg, url) is None
    assert fetched == []


def test_a_blank_placeholder_doesnt_block_a_sure_name(cfg, monkeypatch):
    a = _cand(3, "https://comicvine.gamespot.com/a/3.jpg")
    monkeypatch.setattr(covermatch, "_fetch", lambda url: _jpeg(Image.new("RGB", (300, 450), "white")))
    assert covermatch.pick(cfg, _jpeg(_art(1)), [a], [a]) == (a, "")


def test_cover_page_ignores_back_and_variant_covers(tmp_path):
    big = _big()
    p = _cbz(tmp_path, {"Saga 001-000.jpg": big, "Saga 001-001.jpg": big, "Saga 001-022.jpg": big,
                        "zz backcover.jpg": big}, "a.cbz")
    assert comics.cover_page(p) == "Saga 001-000.jpg"
    p = _cbz(tmp_path, {"p01.jpg": big, "p02.jpg": big, "p30 variant cover.jpg": big}, "b.cbz")
    assert comics.cover_page(p) == "p01.jpg"


def test_cover_page_named_cover_counts_only_near_the_front(tmp_path):
    big = _big()
    pages = {f"p{i:02}.jpg": big for i in range(1, 9)}
    pages["p09 cover.jpg"] = big
    assert comics.cover_page(_cbz(tmp_path, pages, "c.cbz")) == "p01.jpg"
    p = _cbz(tmp_path, {"credits.jpg": big, "p02 cover.jpg": big, "p01.jpg": big}, "d.cbz")
    assert comics.cover_page(p) == "p02 cover.jpg"


def test_a_cover_match_against_the_name_is_not_chosen(cfg, monkeypatch):
    named, other = _cand(3, "https://comicvine.gamespot.com/a/3.jpg"), _cand(4, "https://comicvine.gamespot.com/a/4.jpg")
    pics = {named["thumb_url"]: _jpeg(_art(2)), other["thumb_url"]: _jpeg(_art(1))}
    chosen, why = _pick(cfg, monkeypatch, pics, [named, other], [named])
    assert chosen is None and why == "Its cover matches Valor #4, but its name says Valor #3"


def test_a_cover_match_agreeing_with_the_name_is_chosen(cfg, monkeypatch):
    named = _cand(3, "https://comicvine.gamespot.com/a/3.jpg")
    assert _pick(cfg, monkeypatch, {named["thumb_url"]: _jpeg(_art(1))}, [named], [named]) == (named, "")


def test_text_searches_need_a_closer_cover(cfg, monkeypatch):
    a = _cand(3, "https://comicvine.gamespot.com/a/3.jpg")
    monkeypatch.setattr(covermatch, "compare", lambda *x, **k: {0: 10})
    assert covermatch.pick(cfg, b"x", [a], [])[0] is a
    assert covermatch.pick(cfg, b"x", [a], [], match=covermatch.TEXT_MATCH)[0] is None
    monkeypatch.setattr(covermatch, "compare", lambda *x, **k: {0: covermatch.TEXT_MATCH})
    assert covermatch.pick(cfg, b"x", [a], [], match=covermatch.TEXT_MATCH)[0] is a

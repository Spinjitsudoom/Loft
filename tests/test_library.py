

from loft import library


def titles(cards):
    return [c["title"] for c in cards]


def test_home_rows_are_one_per_kind(cfg, add):
    for i in range(20):
        add(f"Loose {i:02}")
    add("Ten", series="Saga", index=10)
    add("One", series="Saga", index=1)
    add("Two", series="Saga", index=2)
    add("Solo", series="Alone", index=1)  # a series of one gets no tile
    for t in ("Horror A", "Horror B", "Horror C"):
        add(t, tags=["Horror"])
    add("Rare", tags=["Rare", "Horror"])
    add("Rare 2", tags=["Rare"])
    for i in range(5):
        add(f"Plain {i}", tags=["General"])    # a catch-all tag gets no tile
    home = library.home(cfg, None)
    assert home["hero"]["title"] == "Plain 4"
    rows = {r["kind"]: r for r in home["rows"]}
    assert [r["kind"] for r in home["rows"]] == ["recent", "series", "genres"]
    assert rows["recent"]["title"] == "Recently added" and len(rows["recent"]["books"]) == 12
    series = rows["series"]
    assert series["title"] == "Your series" and series["total"] == 1
    assert [(t["title"], t["kind"], t["value"], t["count"], titles(t["covers"])) for t in series["tiles"]] == [
        ("Saga", "series", "Saga", 3, ["One", "Two", "Ten"])]
    assert [(t["title"], t["kind"], t["value"], t["count"], t["covers"]) for t in rows["genres"]["tiles"]] == [
        ("Horror", "tag", "Horror", 4, [])]   # "Rare" has only 2 books


def test_series_tiles_are_the_six_latest(cfg, add):
    for i in range(8):
        add(f"{i}a", series=f"S{i}", index=1)
        add(f"{i}b", series=f"S{i}", index=2)
    row = next(r for r in library.home(cfg, None)["rows"] if r["kind"] == "series")
    assert row["total"] == 8 and [t["title"] for t in row["tiles"]] == ["S7", "S6", "S5", "S4", "S3", "S2"]


def test_card_shape(cfg, add):
    bid = add("The Long Road", authors=["A. Marlow"], series="Road", index=2)
    card = library.home(cfg, None)["hero"]
    assert card.pop("cover_v") > 0
    assert card == {"id": bid, "title": "The Long Road", "authors": ["A. Marlow"], "series": "Road",
                    "series_index": 2.0, "has_cover": False, "color": None, "audio": False}
    assert "spine" not in card


def test_empty_library(cfg):
    assert library.home(cfg, None) == {"hero": None, "hero_kind": None, "hero_progress": None, "rows": []}


def test_list_books_filters_and_sorts(cfg, add):
    add("Banana", authors=["Zed"], tags=["Fruit"])
    add("The Apple", authors=["Amy"], tags=["Fruit"])
    add("Cherry", authors=["Amy"])
    assert titles(library.list_books(cfg, kind=None, value=None)["books"]) == ["The Apple", "Banana", "Cherry"]
    assert titles(library.list_books(cfg, kind="tag", value="Fruit")["books"]) == ["The Apple", "Banana"]
    r = library.list_books(cfg, kind="author", value="Amy", sort="added")
    assert (r["total"], titles(r["books"])) == (2, ["Cherry", "The Apple"])
    assert library.list_books(cfg, kind=None, value=None, offset=1, limit=1)["books"][0]["title"] == "Banana"


def test_get_book(cfg, add):
    one = add("One", series="Saga", index=1, tags=["X"], description="Para one.\n\nPara two.")
    add("Two", series="Saga", index=2)
    b = library.get_book(cfg, one)
    assert b["description"] == "Para one.\n\nPara two."
    assert b["tags"] == ["X"]
    assert [f["format"] for f in b["files"]] == ["pdf"] and "id" in b["files"][0] and "path" not in b["files"][0]
    assert titles(b["series_books"]) == ["Two"]
    assert library.get_book(cfg, 9999) is None


def test_search(cfg, add):
    add("Tide Line", authors=["J. Okafor"])
    add("Night Atlas", authors=["Mara Öst"], series="Atlas")
    assert titles(library.search(cfg, "tide")) == ["Tide Line"]
    assert titles(library.search(cfg, "Ökafor")) == ["Tide Line"]
    assert titles(library.search(cfg, "ost")) == ["Night Atlas"]
    assert titles(library.search(cfg, "nig atl")) == ["Night Atlas"]
    assert library.search(cfg, '"); DROP TABLE books; --') == []
    assert library.search(cfg, "   ") == []
    assert library.search(cfg, "AND OR NOT *") == []


def test_search_forgives(cfg, add):
    add("Wedding Crashers", authors=["Geronimo Stilton"], description="A mouse wedding goes wrong")
    add("Assassin's Creed: Odyssey", authors=["Gordon Doherty"])
    add("Spider-Man: Blue", authors=["Jeph Loeb"])
    add("Mouse Island", authors=["Geronimo Stilton"])
    assert titles(library.search(cfg, "weding crashers"))[0] == "Wedding Crashers"
    assert titles(library.search(cfg, "crashers geronimo mouse"))[0] == "Wedding Crashers"
    assert titles(library.search(cfg, "geronimo stilton wedding book"))[0] == "Wedding Crashers"
    assert titles(library.search(cfg, "assassins creed")) == ["Assassin's Creed: Odyssey"]
    assert titles(library.search(cfg, "spiderman")) == ["Spider-Man: Blue"]
    assert titles(library.search(cfg, "mouse"))[:2] == ["Mouse Island", "Wedding Crashers"]


def test_search_sees_changes(cfg, add):
    add("Tide Line")
    assert titles(library.search(cfg, "atlas")) == []
    add("Night Atlas")
    assert titles(library.search(cfg, "atlas")) == ["Night Atlas"]

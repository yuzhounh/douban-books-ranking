import json
from pathlib import Path

import pytest

from douban_books import pages_site
from douban_books.models import BookListing, SourceSpec
from douban_books.pages_site import _rank, author_from_metadata, build_pages_site
from douban_books.ranking import rank_books
from douban_books.storage import Database


def test_packaged_templates_match_published_ui_and_workflow() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative in ("index.html", "assets/app.js", "assets/pages-data.js", "assets/all-books-worker.js",
                     "assets/i18n.js", "assets/style.css", "assets/mobile.css", "assets/favicon.svg", ".github/workflows/pages.yml", ".gitignore"):
        assert (pages_site._TEMPLATES / relative).read_text("utf-8") == (root / relative).read_text("utf-8")


def test_build_pages_site_separates_sources_and_preserves_tag_membership(tmp_path: Path) -> None:
    books = [
        BookListing(1, "高分 <书>", 9.0, 1000, "余华 / 作家出版社 / 2012-8 / 28.00元", "https://book.douban.com/subject/1/"),
        BookListing(2, "普通书", 7.0, 20, None, "https://book.douban.com/subject/2/"),
        BookListing(3, "标签外新书", 9.8, 9999, None, "https://book.douban.com/subject/3/"),
    ]
    with Database(tmp_path / "books.sqlite3") as database:
        database.import_legacy_books(books)
        database.import_legacy_tag_definition("文学/小说", 0)
        database.import_legacy_tag_membership("文学/小说", [2, 1])
        top250_id = database.upsert_source(SourceSpec("top250", "top250"), "豆瓣读书 Top 250")
        doulist_id = database.upsert_source(SourceSpec("doulist", "123"), "豆列名称")
        series_id = database.upsert_source(SourceSpec("series", "456"), "丛书名称")
        database.import_legacy_links([books[1], books[0]], source_id=top250_id)
        database.import_legacy_links(books, source_id=doulist_id)
        database.import_legacy_links(books[:2], source_id=series_id)

        stats = build_pages_site(
            database, tmp_path / "site", min_tag_books=1, min_doulist_books=1
        )

    catalog = json.loads((tmp_path / "site" / "data" / "catalog.json").read_text("utf-8"))
    index_html = (tmp_path / "site" / "index.html").read_text("utf-8")
    assert catalog["title"] == "豆瓣读书排行榜"
    assert "<title>豆瓣读书排行榜</title>" in index_html
    assert "<h1>豆瓣读书排行榜</h1>" in index_html
    assert 'id="all-threshold-controls"' in index_html
    assert index_html.index('id="all-threshold-controls"') > index_html.index('class="books-head"')
    assert "查找榜单" not in index_html
    assert '<th class="rating-count">评价人数</th>' in index_html
    assert '<section class="workspace">' in index_html and "showing-all" not in index_html
    assert index_html.index('id="all-book-search"') < index_html.index('id="all-threshold-controls"')
    assert 'id="rating-options"' not in index_html
    assert 'href="assets/mobile.css"' in index_html
    assert (tmp_path / "site" / "assets" / "mobile.css").read_text("utf-8") == pages_site.MOBILE_CSS
    app_js = (tmp_path / "site" / "assets" / "app.js").read_text("utf-8")
    style_css = (tmp_path / "site" / "assets" / "style.css").read_text("utf-8")
    assert "Number(book.rating).toFixed(1)" in app_js
    assert 'td class="rating-count"' in app_js
    assert "pageSize=50" in app_js
    assert 'id="page-size"' in index_html
    assert '<option value="50" selected>50</option>' in index_html
    assert ".status-row{display:flex" in style_css
    assert "th.rating-count,td.rating-count{text-align:right;padding-right:48px}" in style_css
    assert ".showing-all" not in style_css
    assert stats == {
        "generated_at": stats["generated_at"],
        "sources": 4,
        "links": 9,
        "top250": 1,
        "tags": 1,
        "doulists": 1,
        "series": 1,
    }
    assert set(catalog["categories"]) == {"top250", "tag", "doulist", "series"}
    top250_source = catalog["categories"]["top250"][0]
    assert top250_source["order"] == "score"
    top250_payload = json.loads(
        (tmp_path / "site" / top250_source["files"][0]).read_text("utf-8")
    )
    assert [book["id"] for book in top250_payload["books"]] == [1, 2]
    tag_source = catalog["categories"]["tag"][0]
    assert tag_source["page_size"] == 100
    assert len(tag_source["files"]) == 1
    tag_file = tag_source["files"][0]
    tag_payload = json.loads((tmp_path / "site" / tag_file).read_text("utf-8"))
    assert [book["id"] for book in tag_payload["books"]] == [1, 2]
    assert set(tag_payload["books"][0]) == {"id", "title", "author", "rating", "rating_count", "url"}
    assert tag_payload["books"][0]["author"] == "余华"
    assert tag_payload["books"][1]["author"] is None
    all_books = json.loads((tmp_path / "site" / "data" / "all-books.json").read_text("utf-8"))
    assert [row[4] for row in all_books["books"]] == [None, "余华", None]
    assert 3 not in {book["id"] for book in tag_payload["books"]}
    assert (tmp_path / "site" / "index.html").exists()
    assert (tmp_path / "site" / "assets" / "app.js").exists()
    assert (tmp_path / "site" / "assets" / "favicon.svg").read_text("utf-8") == pages_site.FAVICON_SVG
    assert (tmp_path / "site" / "assets" / "all-books-worker.js").exists()
    assert (tmp_path / "site" / ".github" / "workflows" / "pages.yml").exists()
    readme = (tmp_path / "site" / "README.md").read_text("utf-8")
    assert readme.index("## 在线排行榜") < readme.index("## 数据快照")
    assert "https://yuzhounh.github.io/douban-books-ranking/" in readme[:1000]
    assert "### <https://yuzhounh.github.io" not in readme
    assert "src/douban_books/" in readme
    assert "git clone https://github.com/yuzhounh/douban-books-ranking.git" in readme
    assert "cd douban-books-ranking" in readme
    assert "## 相关项目" in readme and "Douban-books-2020" in readme
    assert "[MIT 许可证](LICENSE)" in readme
    assert "checkout 目录必须位于 `main` 分支" in readme
    assert (tmp_path / "site" / ".gitignore").exists()
    style = (tmp_path / "site" / "assets" / "style.css").read_text("utf-8")
    assert ".source-list{margin-top:16px;max-height:1200px" in style
    assert "搜索全部书籍" in (tmp_path / "site" / "index.html").read_text("utf-8")


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ("余华 / 作家出版社 / 2012-8 / 28.00元", "余华"),
        ("作者: [英] 乔治·奥威尔 / 出版社: 上海译文出版社 / 出版年: 2007", "[英] 乔治·奥威尔"),
        ("作者: [美]以塞亚・伯林 / [美]苏珊·桑塔格 / 出版社: 新世界出版社", "[美]以塞亚・伯林 / [美]苏珊·桑塔格"),
        ("出版社: 中华书局 / 出版年: 1980-12", ""),
        ("作者: / 出版社: 经济科学出版社 / 出版年: 1998-12", ""),
        ("2003-12 / 40.00元", ""),
        (None, ""),
    ],
)
def test_author_extraction_from_list_metadata(metadata, expected) -> None:
    assert author_from_metadata(metadata) == expected


def test_build_pages_site_splits_large_sources_into_data_pages(tmp_path: Path) -> None:
    books = [
        BookListing(
            index,
            f"书籍 {index}",
            8.0,
            index + 10,
            None,
            f"https://book.douban.com/subject/{index}/",
        )
        for index in range(1, 206)
    ]
    with Database(tmp_path / "books.sqlite3") as database:
        database.import_legacy_books(books)
        database.import_legacy_tag_definition("大标签", 0)
        database.import_legacy_tag_membership("大标签", [book.douban_id for book in books])
        build_pages_site(database, tmp_path / "site")

    catalog = json.loads((tmp_path / "site" / "data" / "catalog.json").read_text("utf-8"))
    all_books = json.loads((tmp_path / "site" / catalog["all_books"]["file"]).read_text("utf-8"))
    assert catalog["all_books"]["count"] == 205
    assert len(all_books["books"]) == 205
    paged = catalog["all_books"]["paged"]
    assert paged["count"] == 205
    assert paged["page_size"] == 100
    page_rows = [json.loads((tmp_path / "site" / paged["root"] / f"{i}.json").read_text("utf-8"))["books"]
                 for i in range(1, 4)]
    assert [len(rows) for rows in page_rows] == [100, 100, 5]
    assert [row for rows in page_rows for row in rows] == all_books["books"]
    source = catalog["categories"]["tag"][0]
    assert source["count"] == 205
    assert source["page_size"] == 100
    assert len(source["files"]) == 3
    page_sizes = []
    for page_number, filename in enumerate(source["files"], start=1):
        payload = json.loads((tmp_path / "site" / filename).read_text("utf-8"))
        assert payload["page"] == page_number
        assert payload["pages"] == 3
        page_sizes.append(len(payload["books"]))
    assert page_sizes == [100, 100, 5]


def test_build_pages_site_filters_and_sorts_source_lists(tmp_path: Path) -> None:
    books = [
        BookListing(
            index,
            f"书籍 {index}",
            8.0,
            index + 10,
            None,
            f"https://book.douban.com/subject/{index}/",
        )
        for index in range(1, 121)
    ]
    with Database(tmp_path / "filters.sqlite3") as database:
        database.import_legacy_books(books)
        database.import_legacy_tag_definition("保留标签", 0)
        database.import_legacy_tag_membership("保留标签", [book.douban_id for book in books[:100]])
        database.import_legacy_tag_definition("低数量标签", 1)
        database.import_legacy_tag_membership("低数量标签", [book.douban_id for book in books[:99]])
        for key, count in (("10", 20), ("11", 9)):
            source_id = database.upsert_source(SourceSpec("doulist", key), f"豆列 {key}")
            database.import_legacy_links(books[:count], source_id=source_id)
        for key, count in (("20", 5), ("21", 15)):
            source_id = database.upsert_source(SourceSpec("series", key), f"丛书 {key}")
            database.import_legacy_links(books[:count], source_id=source_id)

        build_pages_site(database, tmp_path / "site")

    catalog = json.loads((tmp_path / "site" / "data" / "catalog.json").read_text("utf-8"))
    assert [item["label"] for item in catalog["categories"]["tag"]] == ["保留标签"]
    assert [item["key"] for item in catalog["categories"]["doulist"]] == ["10"]
    assert [item["key"] for item in catalog["categories"]["series"]] == ["21", "20"]
    assert catalog["formula"] == "(评分 - 2.5) × ln(评价人数)"
    index = (tmp_path / "site" / "index.html").read_text("utf-8")
    assert index.index('data-kind="all"') < index.index('data-kind="tag"')
    assert index.index('data-kind="tag"') < index.index('data-kind="top250"')
    assert "从标签、豆列、丛书与 Top 250 重新发现值得读的书。" in index
    assert "数据来自豆瓣公开的标签筛选页、豆列、丛书与 Top 250 页面" in index
    assert "评分及评价人数可能随时间变化" in index
    assert "https://github.com/yuzhounh/douban-books-ranking" in index
    assert 'id="generated-at"' in index
    assert 'id="book-search"' not in index


@pytest.mark.parametrize("votes", [None, 0, -1])
def test_pages_ranking_matches_export_for_missing_or_nonpositive_votes(votes) -> None:
    rows = [
        {"douban_id": 1, "rating": 2.0, "votes": 100},
        {"douban_id": 2, "rating": 8.0, "votes": votes},
        {"douban_id": 3, "rating": None, "votes": 100},
    ]
    expected = [row["douban_id"] for row in rank_books(rows)]
    assert expected == [2, 1, 3]
    assert [row["douban_id"] for row in _rank(rows, 2.5)] == expected


def test_i18n_formula_and_mobile_rating_translation() -> None:
    root = Path(__file__).resolve().parents[1]
    i18n_js = (root / "assets" / "i18n.js").read_text("utf-8")
    assert "tFormula" in i18n_js
    assert 'replace(/评分/g, EN["评分"] || "Rating")' in i18n_js
    assert 'replace(/评价人数/g, EN["评价人数"] || "Votes")' in i18n_js

    mobile_css = (root / "assets" / "mobile.css").read_text("utf-8")
    assert "html[lang=\"en\"]" in mobile_css
    assert "content: 'Rating ';" in mobile_css
    assert "content: ' votes';" in mobile_css


def test_generation_failure_keeps_previous_site(tmp_path, monkeypatch):
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    (site / "data/catalog.json").write_text("old")
    (site / "index.html").write_text("old")
    with Database(tmp_path / "books.sqlite3") as database:
        with pytest.raises(ValueError, match="没有书目"):
            build_pages_site(database, site)
        database.import_legacy_books([BookListing(1, "Example", 8, 10, None, "https://example.org")])
        with pytest.raises(ValueError, match="重叠"):
            build_pages_site(database, tmp_path)

        def fail(*args):
            raise OSError("disk full")

        monkeypatch.setattr(pages_site, "_site_readme", fail)
        with pytest.raises(OSError, match="disk full"):
            build_pages_site(database, site)
    assert (site / "data/catalog.json").read_text() == "old"
    assert (site / "index.html").read_text() == "old"

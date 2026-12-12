from pathlib import Path

import pytest

import douban_books.pages_publish as publisher


def _prepare_site(tmp_path: Path) -> Path:
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    (site / "index.html").write_text("new site", encoding="utf-8")
    (site / "data" / "catalog.json").write_text('{"all_books":{"count":1}}', encoding="utf-8")
    (site / "data" / "all-books.json").write_text('{"count":1,"books":[[1,"title"]]}', encoding="utf-8")
    (site / "assets").mkdir()
    for name in ("app.js", "pages-data.js", "i18n.js", "all-books-worker.js", "style.css", "mobile.css"):
        (site / "assets" / name).write_text("fixture", encoding="utf-8")
    return site


@pytest.mark.parametrize("branch", ["feature", ""])
def test_publish_rejects_non_main_before_pull_or_file_changes(tmp_path, monkeypatch, branch):
    site = _prepare_site(tmp_path)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "index.html").write_text("original site", encoding="utf-8")
    calls = []

    def fake_git(_cwd, *args):
        calls.append(args)
        if args == ("remote", "get-url", "origin"):
            return publisher.DEFAULT_REPOSITORY
        if args == ("branch", "--show-current"):
            return branch
        pytest.fail(f"Unexpected Git operation before branch rejection: {args}")

    monkeypatch.setattr(publisher, "_git", fake_git)
    with pytest.raises(ValueError, match="main"):
        publisher.publish_pages(site, checkout, project_dir=tmp_path / "project")

    assert calls == [("remote", "get-url", "origin"), ("branch", "--show-current")]
    assert (checkout / "index.html").read_text("utf-8") == "original site"
    assert not (checkout / "data").exists()


@pytest.mark.parametrize("existing_checkout", [True, False])
def test_publish_uses_main_for_existing_and_new_checkouts(tmp_path, monkeypatch, existing_checkout):
    site = _prepare_site(tmp_path)
    checkout = tmp_path / "checkout"
    if existing_checkout:
        (checkout / ".git").mkdir(parents=True)
        (checkout / "sources").mkdir()
        (checkout / "sources" / "tags.txt").write_text("keep me")
    calls = []
    clone_calls = []

    def fake_git(_cwd, *args):
        calls.append(args)
        if args == ("remote", "get-url", "origin"):
            return publisher.DEFAULT_REPOSITORY
        if args == ("branch", "--show-current"):
            return "main"
        if args[:3] == ("diff", "--cached", "--name-only"):
            return "index.html\n"
        if args == ("rev-parse", "HEAD"):
            return "mock-main-commit"
        return ""

    def fake_run(command):
        clone_calls.append(command)
        assert command == [
            "git", "clone", "--branch", "main", publisher.DEFAULT_REPOSITORY, str(checkout)
        ]
        (checkout / ".git").mkdir(parents=True)
        return ""

    monkeypatch.setattr(publisher, "_git", fake_git)
    monkeypatch.setattr(publisher, "_run", fake_run)
    result = publisher.publish_pages(site, checkout, project_dir=tmp_path / "project")

    assert result.changed and result.commit == "mock-main-commit"
    assert (checkout / "index.html").read_text("utf-8") == "new site"
    assert ("push", "origin", "main") in calls
    if existing_checkout:
        assert calls.index(("branch", "--show-current")) < calls.index(("pull", "--ff-only", "origin", "main"))
        assert not clone_calls
        assert (checkout / "sources" / "tags.txt").read_text() == "keep me"
        added = next(args for args in calls if args[0] == "add")
        assert "--" in added and "index.html" in added and "sources" not in added
    else:
        assert len(clone_calls) == 1


def test_reject_overlap_and_empty_payload_before_git(tmp_path, monkeypatch):
    site = _prepare_site(tmp_path)
    monkeypatch.setattr(publisher, "_run", lambda _: pytest.fail("unexpected git operation"))
    for target in (tmp_path, site, site / "data", tmp_path / "src" / "dest"):
        with pytest.raises(ValueError, match="重叠"):
            publisher.publish_pages(site, target, project_dir=tmp_path)
    (site / "data/all-books.json").write_text('{"count":0,"books":[]}')
    with pytest.raises(ValueError, match="书目"):
        publisher.publish_pages(site, tmp_path / "checkout", project_dir=tmp_path)


@pytest.mark.parametrize("failure", ["dirty", "ignored", "staging"])
def test_publication_failure_preserves_checkout(tmp_path, monkeypatch, failure):
    site = _prepare_site(tmp_path)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "index.html").write_text("old")
    calls = []

    def fake_git(folder, *args):
        calls.append(args[0])
        if args[0] == "remote":
            return publisher.DEFAULT_REPOSITORY
        if args[0] == "branch":
            return "main"
        if args[0] == "status" and failure == "dirty":
            return " M private.txt"
        if args[0] == "ls-files" and failure == "ignored":
            return "data/douban_books.sqlite3"
        if args[0] == "add":
            raise OSError("cannot stage")
        return ""

    monkeypatch.setattr(publisher, "_git", fake_git)
    with pytest.raises(OSError if failure == "staging" else ValueError):
        publisher.publish_pages(site, checkout, project_dir=tmp_path)
    assert (checkout / "index.html").read_text() == "old"
    assert not (checkout / "data").exists()
    assert ("pull" in calls) == (failure == "staging")
    assert "push" not in calls

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
from tempfile import TemporaryDirectory
from datetime import datetime
from pathlib import Path
import shutil
import subprocess


DEFAULT_REPOSITORY = "https://github.com/yuzhounh/douban-books-ranking.git"
MANAGED_PATHS = (
    Path(".gitignore"),
    Path("assets"),
    Path("data"),
    Path(".github/workflows/pages.yml"),
    Path("index.html"),
    Path(".nojekyll"),
    Path("README.md"),
)

PROJECT_PATHS = (
    (Path("pyproject.toml"), Path("pyproject.toml")),
    (Path("src"), Path("src")),
    (Path("tests"), Path("tests")),
    (Path("data/seeds"), Path("sources")),
    (Path("data/analysis/report.md"), Path("analysis/report.md")),
    (Path("data/analysis/summary.json"), Path("analysis/summary.json")),
)


@dataclass(frozen=True)
class PublishResult:
    changed: bool
    commit: str | None
    repository: str


def _overlap(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


def _check_site(site: Path) -> None:
    required = ("index.html", "assets/app.js", "assets/i18n.js", "assets/pages-data.js",
                "assets/all-books-worker.js", "assets/style.css", "assets/mobile.css",
                "data/catalog.json", "data/all-books.json")
    if any(not (site / name).is_file() or not (site / name).stat().st_size for name in required):
        raise ValueError(f"网站目录不完整: {site}")
    catalog = json.loads((site / "data/catalog.json").read_text("utf-8"))
    payload = json.loads((site / "data/all-books.json").read_text("utf-8"))
    books = payload.get("books") if isinstance(payload, dict) else None
    summary = catalog.get("all_books") if isinstance(catalog, dict) else None
    if (not isinstance(books, list) or not books or not isinstance(summary, dict)
            or payload.get("count") != len(books) or summary.get("count") != len(books)):
        raise ValueError("书目为空或与目录不一致，已取消发布")


@contextmanager
def install_outputs(candidate: Path, destination: Path, paths: list[Path]):
    """Swap only managed paths. Restore the old entries if installation or staging fails."""
    previous = candidate / ".previous"
    moved = []
    for path in paths:
        target = destination / path
        if target.resolve() != target or (candidate / path).resolve() != candidate / path:
            raise ValueError(f"拒绝通过链接替换文件: {path}")
    try:
        for path in paths:
            target = destination / path
            old = previous / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                old.parent.mkdir(parents=True, exist_ok=True)
                target.rename(old)
            moved.append(path)
            (candidate / path).rename(target)
        yield
    except BaseException:
        for path in reversed(moved):
            target = destination / path
            if target.exists():
                target.rename(candidate / path)
            if (previous / path).exists():
                (previous / path).rename(target)
        raise


def publish_pages(
    site_dir: Path,
    checkout_dir: Path,
    *,
    repository: str = DEFAULT_REPOSITORY,
    project_dir: Path | None = None,
) -> PublishResult:
    """Commit and push generated files to the dedicated Pages repository."""
    site_dir = site_dir.resolve()
    checkout_dir = checkout_dir.resolve()
    project_dir = (project_dir or site_dir.parent.parent).resolve()
    code_root = Path(__file__).resolve().parents[2]
    if (_overlap(site_dir, checkout_dir) or project_dir.is_relative_to(checkout_dir)
            or code_root.is_relative_to(checkout_dir)
            or any(_overlap(checkout_dir, (project_dir / path).resolve()) for path, _ in PROJECT_PATHS)):
        raise ValueError("发布目录与网站或项目源文件重叠")
    if (site_dir / ".git").exists() or project_dir.is_relative_to(site_dir):
        raise ValueError("请指定独立的生成网站目录")
    _check_site(site_dir)

    if (checkout_dir / ".git").is_dir():
        origin = _git(checkout_dir, "remote", "get-url", "origin").strip().rstrip("/")
        if _normalise_remote(origin) != _normalise_remote(repository):
            raise ValueError(f"发布目录指向了错误仓库: {origin}")
        branch = _git(checkout_dir, "branch", "--show-current").strip()
        if branch != "main":
            raise ValueError(f"发布目录必须位于 main 分支，当前为 {branch or 'detached HEAD'}")
        # Ignored working databases and local seed files are absent from ordinary Git status.
        if _git(checkout_dir, "status", "--porcelain", "--untracked-files=normal").strip():
            raise ValueError("发布目录有本地修改，请先处理")
        if _git(checkout_dir, "ls-files", "--others", "--ignored", "--exclude-standard", "--", "data", "assets").strip():
            raise ValueError("发布目录的 data 或 assets 下有 Git 忽略的本地文件，保留原目录")
        _git(checkout_dir, "pull", "--ff-only", "origin", "main")
    else:
        if checkout_dir.exists() and any(checkout_dir.iterdir()):
            raise ValueError(f"发布目录非空且不是 Git 仓库: {checkout_dir}")
        checkout_dir.parent.mkdir(parents=True, exist_ok=True)
        _run(["git", "clone", "--branch", "main", repository, str(checkout_dir)])

    sources = [(site_dir / path, path) for path in MANAGED_PATHS]
    sources.extend((project_dir / source, target) for source, target in PROJECT_PATHS)
    with TemporaryDirectory(dir=checkout_dir.parent, prefix=".publish-") as temp:
        candidate = Path(temp)
        paths = []
        for source, relative in sources:
            if not source.exists() or (source.is_dir() and not any(source.iterdir())):
                continue
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(source, target)
            paths.append(relative)
        names = [path.as_posix() for path in paths]
        with install_outputs(candidate, checkout_dir, paths):
            try:
                _git(checkout_dir, "add", "-A", "--", *names)
                if not _git(checkout_dir, "diff", "--cached", "--name-only", "--", *names).strip():
                    return PublishResult(False, _git(checkout_dir, "rev-parse", "HEAD").strip(), repository)
                stamp = datetime.now().astimezone().strftime("%Y-%m-%d")
                _git(checkout_dir, "-c", "user.name=Douban Books Automation",
                     "-c", "user.email=actions@users.noreply.github.com",
                     "commit", "--only", "-m", f"Publish book rankings ({stamp}) [skip netlify]", "--", *names)
            except BaseException:
                _git(checkout_dir, "reset", "--quiet", "HEAD", "--", *names)
                raise
    _git(checkout_dir, "push", "origin", "main")
    commit = _git(checkout_dir, "rev-parse", "HEAD").strip()
    return PublishResult(True, commit, repository)


def _normalise_remote(value: str) -> str:
    return value.removesuffix(".git").lower()


def _git(cwd: Path, *args: str) -> str:
    return _run(["git", "-C", str(cwd), *args])


def _run(command: list[str]) -> str:
    completed = subprocess.run(command, check=False, capture_output=True, text=True, encoding="utf-8")
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()
        raise OSError(f"命令执行失败 ({' '.join(command[:3])}): {detail}")
    return completed.stdout

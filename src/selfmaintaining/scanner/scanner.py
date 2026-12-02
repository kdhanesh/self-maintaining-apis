"""Find the code in a repository that is affected by a set of breaking changes."""

from __future__ import annotations

import os
from pathlib import Path

from selfmaintaining.errors import RepoScanError
from selfmaintaining.models import BreakingChange, Impact, Match, RepoFiles
from selfmaintaining.scanner.patterns import comment_start, patterns_for

SOURCE_SUFFIXES = (".py", ".js", ".jsx", ".ts", ".tsx")
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "out",
}
MAX_FILE_BYTES = 1_000_000


def iter_source_files(repo: Path) -> list[Path]:
    found: list[Path] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(SOURCE_SUFFIXES):
                found.append(Path(root) / name)
    return found


def _read(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _check_repo(repo_path: Path) -> Path:
    repo = Path(repo_path).expanduser()
    if not repo.exists():
        raise RepoScanError(str(repo_path), "path does not exist")
    if not repo.is_dir():
        raise RepoScanError(str(repo_path), "path is not a directory")
    if not os.access(repo, os.R_OK | os.X_OK):
        raise RepoScanError(str(repo_path), "directory is not readable")
    return repo


def scan_repo(
    repo_path: Path | str, changes: list[BreakingChange] | tuple[BreakingChange, ...]
) -> list[Impact]:
    """Scan .py/.js/.jsx/.ts/.tsx files for lines touching any change. Sorted by path."""
    repo = _check_repo(Path(repo_path))
    compiled = [(c, patterns_for(c)) for c in changes]
    compiled = [(c, pats) for c, pats in compiled if pats]
    impacts: list[Impact] = []
    for file in iter_source_files(repo):
        text = _read(file)
        if text is None:
            continue
        hits: dict[int, str] = {}
        refs: set[str] = set()
        for lineno, line in enumerate(text.splitlines(), start=1):
            code = line[: comment_start(line, file.suffix)]
            for change, pats in compiled:
                if any(p.search(code) for p in pats):
                    hits[lineno] = line.strip()
                    refs.add(change.ref)
        if hits:
            matches = tuple(Match(n, t) for n, t in sorted(hits.items()))
            rel = file.relative_to(repo).as_posix()
            impacts.append(Impact(rel, matches[0].line, len(matches), matches, tuple(sorted(refs))))
    return sorted(impacts, key=lambda i: i.file_path)


def load_repo_files(repo_path: Path | str, rel_paths: list[str]) -> RepoFiles:
    """Snapshot the given files (relative POSIX paths) once, before any fixing."""
    repo = _check_repo(Path(repo_path))
    files: RepoFiles = {}
    for rel in sorted(set(rel_paths)):
        text = _read(repo / rel)
        if text is not None:
            files[rel] = text
    return files

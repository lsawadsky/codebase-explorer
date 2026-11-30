"""Walk a repository using the ignore rules in each visited directory."""

from pathlib import Path
from typing import Iterable, Iterator

from pathspec import GitIgnoreSpec

from codemap.store import atomic_text, read_regular_text, record_repo, scope_files, store_dir, store_writer


SKIP_DIRS = {
    ".git", ".codemap", "node_modules", ".venv", "venv", "__pycache__",
}


def _ignore_pattern(line: str) -> str:
    # Require a descendant after a trailing /**. Pathspec can otherwise match
    # the parent itself because directory candidates have a synthetic slash.
    pattern = line.rstrip()
    if pattern.endswith("/**/"):
        return pattern + "*/"
    if pattern.endswith("/**"):
        return pattern + "/*"
    return line


def _path_spec(lines: Iterable[str]) -> GitIgnoreSpec:
    return GitIgnoreSpec.from_lines(_ignore_pattern(line) for line in lines)


def read_path_spec(path: Path) -> GitIgnoreSpec | None:
    """Read gitignore syntax from a regular, non-symlink rule file."""
    text = read_regular_text(path)
    return _path_spec(text.split("\n")) if text else None


def scope_specs(repo: Path, store: Path, kind: str) -> tuple[GitIgnoreSpec, ...]:
    """Compile each scope file separately so their matches form a union."""
    return tuple(spec for path in scope_files(repo, store, kind)
                 if (spec := read_path_spec(path)) is not None)


def list_scope(repo: Path, store: Path, kind: str) -> Iterator[tuple[Path, str]]:
    """Yield each active rule with its source file, in file order."""
    for path in scope_files(repo, store, kind):
        lines = [line for line in read_regular_text(path).split("\n") if line]
        spec = _path_spec(lines)
        for line, pattern in zip(lines, spec.patterns):
            if pattern.include is not None:
                yield path, line


def add_scope(repo: Path, kind: str, patterns: list[str], *, data: Path | None = None) -> None:
    """Append new patterns while preserving the existing rules and their order."""
    if any(not pattern.strip() or "\n" in pattern or "\r" in pattern for pattern in patterns):
        raise ValueError("Each scope pattern must be a nonblank line.")
    _path_spec(patterns)
    store = store_dir(repo, data=data)
    _, path = scope_files(repo, store, kind)
    store.mkdir(parents=True, exist_ok=True)
    with store_writer(store):
        if path.is_symlink():
            raise ValueError(f"Map scope file cannot be a symlink: {path}")
        existing = read_regular_text(path, newline="")
        existing_lines = set(existing.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        additions = [pattern for pattern in dict.fromkeys(patterns) if pattern not in existing_lines]
        record_repo(repo, store)
        if additions:
            with atomic_text(path) as stream:
                stream.write(existing)
                if existing and not existing.endswith(("\n", "\r")):
                    stream.write("\n")
                stream.writelines(pattern + "\n" for pattern in additions)


def walk_files(repo: Path, *, store: Path | None = None) -> Iterator[Path]:
    """Yield relative paths to regular files in deterministic order."""
    codemap_ignore = scope_specs(repo, store if store is not None else store_dir(repo), "ignore")

    def visit(directory: Path, rules: tuple[tuple[Path, GitIgnoreSpec], ...]) -> Iterator[Path]:
        if (spec := read_path_spec(repo / directory / ".gitignore")) is not None:
            rules = (*rules, (directory, spec))

        for entry in sorted((repo / directory).iterdir()):
            if entry.is_symlink():
                continue
            is_dir = entry.is_dir()
            # In a Git worktree .git is a pointer file instead of a directory.
            if entry.name == ".git" or (is_dir and entry.name in SKIP_DIRS):
                continue

            relative = directory / entry.name
            suffix = "/" if is_dir else ""
            if any(spec.match_file(relative.as_posix() + suffix) for spec in codemap_ignore):
                continue
            ignored = False
            for base, spec in rules:
                candidate = relative.relative_to(base).as_posix()
                match = spec.check_file(candidate + suffix)
                if match.include is not None:
                    ignored = match.include
            if ignored:
                continue

            if is_dir:
                yield from visit(relative, rules)
            elif entry.is_file():
                yield relative

    yield from visit(Path("."), ())

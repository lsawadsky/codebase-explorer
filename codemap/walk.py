"""Walk a repository using the ignore rules in each visited directory."""

from pathlib import Path
from typing import Iterator

from pathspec import GitIgnoreSpec


SKIP_DIRS = {
    ".git", ".codemap", "node_modules", ".venv", "venv", "__pycache__", "build", "dist",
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


def walk_files(repo: Path) -> Iterator[Path]:
    """Yield relative paths to regular files in deterministic order."""

    def visit(directory: Path, rules: tuple[tuple[Path, GitIgnoreSpec], ...]) -> Iterator[Path]:
        ignore_file = repo / directory / ".gitignore"
        if not ignore_file.is_symlink() and ignore_file.is_file():
            with ignore_file.open(encoding="utf-8", errors="surrogateescape") as lines:
                spec = GitIgnoreSpec.from_lines(_ignore_pattern(line) for line in lines)
            rules = (*rules, (directory, spec))

        for entry in sorted((repo / directory).iterdir()):
            if entry.is_symlink():
                continue
            is_dir = entry.is_dir()
            # In a Git worktree .git is a pointer file instead of a directory.
            if entry.name == ".git" or (is_dir and entry.name in SKIP_DIRS):
                continue

            relative = directory / entry.name
            ignored = False
            for base, spec in rules:
                candidate = relative.relative_to(base).as_posix()
                match = spec.check_file(candidate + ("/" if is_dir else ""))
                if match.include is not None:
                    ignored = match.include
            if ignored:
                continue

            if is_dir:
                yield from visit(relative, rules)
            elif entry.is_file():
                yield relative

    yield from visit(Path("."), ())

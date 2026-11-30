"""Locate and write map data without modifying the mapped source tree."""

from contextlib import contextmanager
from hashlib import sha1
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


SCOPE_KINDS = ("shallow", "ignore")


def store_dir(repo: Path, *, data: Path | None = None) -> Path:
    """Resolve the map store without creating it."""
    repo = repo.resolve()
    local = repo / ".codemap"
    opted_in = not local.is_symlink() and local.is_dir()
    override = data if data is not None else os.environ.get("CODEMAP_DATA")
    if override:
        store = Path(override).expanduser().resolve()
    elif opted_in:
        return local
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or "~/.local/share").expanduser()
        digest = sha1(os.fsencode(repo)).hexdigest()[:10]
        store = (base / "codemap" / f"{repo.name}-{digest}").resolve()
    if store.is_relative_to(repo) and not (opted_in and store.is_relative_to(local)):
        raise ValueError(f"Map data inside the repository requires an existing {local} directory "
                         "and must be stored within it.")
    return store


def scope_files(repo: Path, store: Path, kind: str) -> tuple[Path, Path]:
    """Return the team and personal rule files for one kind of scope."""
    if kind not in SCOPE_KINDS:
        raise ValueError(f"Unknown scope kind: {kind}")
    return repo.resolve() / f".codemap{kind}", store / kind


def read_regular_text(path: Path, *, newline: str | None = None) -> str:
    """Read a regular file without following a symlink."""
    if not path.is_symlink() and path.is_file():
        with path.open(encoding="utf-8", errors="surrogateescape", newline=newline) as stream:
            return stream.read()
    return ""


@contextmanager
def atomic_text(destination: Path):
    """Replace a store file only after its full contents have been written."""
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", errors="surrogateescape", newline="",
                                dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            yield stream
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def record_repo(repo: Path, store: Path) -> None:
    """Label the store with the resolved path of the mapped repository."""
    path = store / "repo.txt"
    label = f"{repo.resolve()}\n"
    if read_regular_text(path) != label:
        with atomic_text(path) as stream:
            stream.write(label)


@contextmanager
def store_writer(store: Path):
    """Serialize changes to graph, tours and scope within one store."""
    lock_path = store / "graph.lock"
    if lock_path.is_symlink():
        raise ValueError(f"Map lock cannot be a symlink: {lock_path}")
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield

"""Store guided tours and compare their steps with the current graph."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from codemap.graph import load_graph, write_json
from codemap.store import record_repo, store_dir, store_writer


TOURS_PATH = Path("tours")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")


def _valid_slug(slug: object) -> bool:
    return isinstance(slug, str) and SLUG.fullmatch(slug) is not None


def _tour_path(store: Path, slug: str) -> Path:
    if not _valid_slug(slug):
        raise FileNotFoundError(f"Unknown tour: {slug}")
    return store / TOURS_PATH / f"{slug}.json"


def _load_tour(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(f"Unknown tour: {path.stem}") from error


def _step_status(step: dict, node: dict | None) -> str:
    if node is None:
        return "missing"
    return "ok" if node["hash"] == step["hash"] else "stale"


def list_tours(repo: Path, graph: dict, *, data: Path | None = None) -> list[dict]:
    """Return tour summaries in slug order."""
    paths = sorted((store_dir(repo, data=data) / TOURS_PATH).glob("*.json"), key=lambda path: path.stem)
    if not paths:
        return []
    nodes = {node["id"]: node for node in graph["nodes"]}
    summaries = []
    for path in paths:
        if not _valid_slug(path.stem) or not path.is_file():
            continue
        try:
            tour = _load_tour(path)
        except FileNotFoundError:
            continue  # Removed since the directory was listed.
        steps = tour["steps"]
        counts = Counter(_step_status(step, nodes.get(step["node"])) for step in steps)
        summaries.append({
            "slug": tour["slug"], "title": tour["title"], "summary": tour["summary"],
            "steps": len(steps), "stale": counts["stale"], "missing": counts["missing"],
        })
    return summaries


def show_tour(repo: Path, slug: str, graph: dict, *, include_description: bool = False,
              data: Path | None = None) -> dict:
    """Read a tour and add step status, with descriptions for CLI readers."""
    tour = _load_tour(_tour_path(store_dir(repo, data=data), slug))
    nodes = {node["id"]: node for node in graph["nodes"]}
    for step in tour["steps"]:
        node = nodes.get(step["node"])
        step["status"] = _step_status(step, node)
        if include_description:
            step["description"] = None if node is None else node["description"]
    return tour


def _validate(tour: object, nodes: dict) -> None:
    if not isinstance(tour, dict):
        raise ValueError("Expected a tour JSON object")

    problems = []
    if not _valid_slug(tour.get("slug")):
        problems.append("slug must match [a-z0-9][a-z0-9-]*")
    for field in ("title", "summary"):
        if not isinstance(tour.get(field), str) or not tour[field].strip():
            problems.append(f"{field} must be a non-empty string")
    steps = tour.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append("steps must be a non-empty array")
        steps = []

    for index, step in enumerate(steps, start=1):
        label = f"Step {index}"
        if not isinstance(step, dict):
            problems.append(f"{label} must be an object")
            continue
        for field in ("title", "body"):
            if not isinstance(step.get(field), str) or not step[field].strip():
                problems.append(f"{label}: {field} must be a non-empty string")
        node_id = step.get("node")
        node = None
        if not isinstance(node_id, str):
            problems.append(f"{label}: node must be a string ID")
        else:
            node = nodes.get(node_id)
            if node is None:
                problems.append(f"{label}: unknown node {node_id!r}")

        lines = step.get("lines")
        if lines is None:
            continue
        if not (isinstance(lines, list) and len(lines) == 2
                and all(type(line) is int for line in lines) and 1 <= lines[0] <= lines[1]):
            problems.append(f"{label}: lines must be [start, end] with 1 <= start <= end")
        elif node is not None:
            span = node["span"]
            if span is None or not (span[0] <= lines[0] <= lines[1] <= span[1]):
                problems.append(f"{label}: lines must be within the source span of {node_id!r}")

    if problems:
        raise ValueError("\n".join(problems))


def save_tour(repo: Path, tour: object, *, data: Path | None = None) -> None:
    """Validate against the scanned graph and atomically save a stamped tour."""
    store = store_dir(repo, data=data)
    with store_writer(store):
        graph = load_graph(repo, data=store)
        nodes = {node["id"]: node for node in graph["nodes"]}
        _validate(tour, nodes)
        path = _tour_path(store, tour["slug"])
        if path.parent.is_symlink():
            raise ValueError(f"Map tours directory cannot be a symlink: {path.parent}")
        now = datetime.now(timezone.utc).isoformat()
        try:
            created_at = _load_tour(path)["created_at"]
        except FileNotFoundError:
            created_at = now
        steps = []
        for step in tour["steps"]:
            saved = {field: step[field] for field in ("node", "title", "body", "lines") if field in step}
            saved["hash"] = nodes[step["node"]]["hash"]
            steps.append(saved)
        record_repo(repo, store)
        write_json(path, {
            "slug": tour["slug"], "title": tour["title"], "summary": tour["summary"],
            "created_at": created_at, "updated_at": now, "steps": steps,
        })


def remove_tour(repo: Path, slug: str, *, data: Path | None = None) -> None:
    """Delete a tour by slug."""
    store = store_dir(repo, data=data)
    path = _tour_path(store, slug)
    with store_writer(store):
        if path.parent.is_symlink():
            raise ValueError(f"Map tours directory cannot be a symlink: {path.parent}")
        try:
            path.unlink()
        except FileNotFoundError as error:
            raise FileNotFoundError(f"Unknown tour: {slug}") from error
        record_repo(repo, store)

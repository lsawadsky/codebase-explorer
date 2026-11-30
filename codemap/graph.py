"""Build, persist and read the repository graph."""

from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha1
import json
from pathlib import Path, PurePosixPath
import posixpath

from codemap.extract import Import, extract
from codemap.store import atomic_text, record_repo, store_dir, store_writer
from codemap.walk import scope_specs, walk_files


GRAPH_PATH = Path("graph.json")
TYPE_KINDS = {"class", "struct"}


def _source_lines(source: bytes) -> list[bytes]:
    """Split at the same line boundaries as tree-sitter, preserving the bytes."""
    lines = source.split(b"\n")
    return [line + b"\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])


def _node(node_id, kind, name, path, parent, digest, language=None, span=None, signature=None,
          *, shallow=None):
    return {
        "id": node_id, "kind": kind, "name": name, "path": path, "language": language,
        "span": list(span) if span else None, "parent": parent, "hash": digest,
        "description": None, "described_hash": None, "signature": signature, "shallow": shallow,
    }


def _edge(source, target, kind):
    return {"source": source, "target": target, "kind": kind}


def _unique_names(nodes, kinds):
    by_name = defaultdict(list)
    for node in nodes:
        if node["kind"] in kinds:
            by_name[node["name"]].append(node["id"])
    return {name: ids[0] for name, ids in by_name.items() if len(ids) == 1}


def _python_import(ref: Import, path: str, files: set[str], root_name: str):
    """Return the import edge target and, for module imports, the receiver it binds."""
    module = ref.module.lstrip(".")
    levels = len(ref.module) - len(module)
    parts = tuple(module.split(".")) if module else ()
    if levels:
        package = PurePosixPath(path).parent.parts
        ascent = levels - 1
        if ascent > len(package):
            return None, ()
        candidates = [package[:len(package) - ascent] + parts]
    else:
        candidates = [parts, ("src", *parts)]
        if parts[:1] == (root_name,) and "__init__.py" in files:
            candidates.append(parts[1:])

    def find(module_parts):
        for candidate in module_parts:
            base = PurePosixPath(*candidate)
            init_file = (base / "__init__.py").as_posix()
            if init_file in files:
                return init_file
            module_file = f"{base.as_posix()}.py"
            if candidate and module_file in files:
                return module_file
        return None

    if ref.name is None:
        return find(candidates), (ref.alias,) if ref.alias else parts
    if ref.name != "*":
        target = find([(*candidate, ref.name) for candidate in candidates])
        if target:
            return target, (ref.alias or ref.name,)
    return find(candidates), ()


def _include_target(ref: Import, path: str, files: set[str]) -> str | None:
    if not posixpath.isabs(ref.module):
        for base in (posixpath.dirname(path), ""):
            target = posixpath.normpath(posixpath.join(base, ref.module))
            if target in files:
                return target
    return None


def _method_candidates(owner, name, methods, bases):
    """Search each base branch until a class declares the name."""
    pending = [owner]
    visited = set()
    candidates = []
    while pending:
        owner = pending.pop()
        if owner in visited:
            continue
        visited.add(owner)
        if matches := methods.get((owner, name)):
            candidates.extend(matches)
        else:
            pending.extend(bases.get(owner, ()))
    return candidates


def _call_links(nodes, symbols, method_owners, bases, module_bindings):
    functions = defaultdict(list)
    local_functions = defaultdict(list)
    top_level = defaultdict(list)
    methods = defaultdict(list)
    for symbol_id, symbol in symbols.items():
        node = nodes[symbol_id]
        if node["kind"] == "function":
            path = node["path"]
            functions[symbol.name].append(symbol_id)
            local_functions[path, symbol.name].append(symbol_id)
            if node["parent"] == path:
                top_level[path, symbol.name].append(symbol_id)
        elif owner := method_owners.get(symbol_id):
            methods[owner, symbol.name].append(symbol_id)

    for symbol_id, symbol in symbols.items():
        node = nodes[symbol_id]
        path = node["path"]
        cpp_method = node["language"] == "cpp" and node["kind"] == "method"
        owner = method_owners.get(symbol_id)
        for call in symbol.calls:
            if call.receiver:
                if (node["language"] == "python" and call.receiver in {("self",), ("cls",)}
                        and owner):
                    candidates = _method_candidates(owner, call.name, methods, bases)
                elif cpp_method and call.receiver == ("this",):
                    candidates = _method_candidates(owner, call.name, methods, bases)
                else:
                    targets = module_bindings.get((path, call.receiver), ())
                    candidates = top_level.get((next(iter(targets)), call.name), ()) if len(targets) == 1 else ()
            else:
                candidates = _method_candidates(owner, call.name, methods, bases) if cpp_method else ()
                if not candidates:
                    candidates = local_functions.get((path, call.name)) or functions.get(call.name, ())
            if len(candidates) == 1 and candidates[0] != symbol_id:
                target = candidates[0]
                target_owner = method_owners.get(target)
                if target_owner and nodes[target]["language"] == "cpp" and nodes[target_owner]["name"] == call.name:
                    continue  # Constructors are not ordinary calls.
                yield symbol_id, target, "calls"


def build_graph(repo: Path, previous: dict | None = None, *, data: Path | None = None) -> dict:
    """Build a fresh graph, carrying descriptions forward by node ID."""
    repo = repo.resolve()
    store = store_dir(repo, data=data)
    shallow_specs = scope_specs(repo, store, "shallow")
    nodes = {".": _node(".", "dir", repo.name, ".", None, None)}
    children = defaultdict(list)
    imports = {}
    symbols = {}
    cpp_types = defaultdict(list)
    pending_methods = {}
    method_owners = {}

    def add(node):
        nodes[node["id"]] = node
        children[node["parent"]].append(node["id"])

    for relative in walk_files(repo, store=store):
        path = relative.as_posix()
        for directory in reversed(relative.parents):
            directory_id = directory.as_posix()
            if directory_id not in nodes:
                add(_node(directory_id, "dir", directory.name, directory_id, directory.parent.as_posix(), None))

        shallow = any(spec.match_file(path) for spec in shallow_specs)
        source = (repo / relative).read_bytes()
        result = extract(relative, source, shallow=shallow)
        line_count = source.count(b"\n") + (not source.endswith(b"\n"))
        add(_node(path, "file", relative.name, path, relative.parent.as_posix(),
                  sha1(source).hexdigest(), result.language, (1, line_count), shallow=shallow))
        imports[path] = result.imports
        if not result.symbols:
            continue

        lines = _source_lines(source)
        occurrences = Counter()
        symbol_ids = {}
        scopes = {}
        for symbol in result.symbols:
            qualified = ".".join(symbol.qualified)
            occurrences[qualified] += 1
            occurrence = occurrences[qualified]
            suffix = f"#{occurrence}" if occurrence > 1 else ""
            symbol_ids[symbol] = f"{path}::{qualified}{suffix}"
            if symbol.kind in TYPE_KINDS | {"namespace"}:
                scopes.setdefault(symbol.qualified, symbol)
            if result.language == "cpp" and symbol.kind in TYPE_KINDS:
                cpp_types[symbol.qualified].append(symbol_ids[symbol])

        for symbol in result.symbols:
            symbol_id = symbol_ids[symbol]
            scope = symbol.qualified[:-1]
            parent = symbol.parent
            if parent is None or parent.qualified != scope:
                parent = scopes.get(scope, parent)
            kind = symbol.kind
            if kind == "function" and parent and parent.kind in TYPE_KINDS:
                kind = "method"
            if kind == "method" and parent and parent.kind in TYPE_KINDS:
                method_owners[symbol_id] = symbol_ids[parent]
            if result.language == "cpp" and kind == "function" and scope and (
                parent is None or parent.qualified != scope
            ):
                pending_methods[symbol_id] = scope
            start, end = symbol.span
            digest = sha1(b"".join(lines[start - 1:end])).hexdigest()
            add(_node(symbol_id, kind, symbol.name, path, symbol_ids.get(parent, path),
                      digest, result.language, symbol.span, symbol.signature))
            symbols[symbol_id] = symbol

    for symbol_id, scope in pending_methods.items():
        if scope in cpp_types:
            nodes[symbol_id]["kind"] = "method"
            if len(cpp_types[scope]) == 1:
                method_owners[symbol_id] = cpp_types[scope][0]

    # Directories were inserted before their descendants, so compute flags bottom-up.
    for node in reversed(nodes.values()):
        if node["kind"] == "dir":
            ids = children[node["id"]]
            node["shallow"] = bool(ids) and all(nodes[child]["shallow"] for child in ids)
            child_ids = "\n".join(sorted(ids))
            node["hash"] = sha1(child_ids.encode("utf-8", errors="surrogateescape")).hexdigest()

    edges = []
    old_nodes = {node["id"]: node for node in previous["nodes"]} if previous else {}
    for node_id, node in nodes.items():
        if node_id in old_nodes:
            for field in ("description", "described_hash"):
                node[field] = old_nodes[node_id][field]
        if node["parent"] is not None:
            edges.append(_edge(node["parent"], node_id, "contains"))

    files = set(imports)
    classes = _unique_names(nodes.values(), TYPE_KINDS)
    bases = defaultdict(list)
    module_bindings = defaultdict(set)
    links = set()
    for path, references in imports.items():
        for ref in references:
            if nodes[path]["language"] == "python":
                target, receiver = _python_import(ref, path, files, repo.name)
                if target:
                    links.add((path, target, "imports"))
                if receiver:
                    module_bindings[path, receiver].add(target)
            elif target := _include_target(ref, path, files):
                links.add((path, target, "imports"))
    for symbol_id, symbol in symbols.items():
        if symbol.kind in TYPE_KINDS:
            bases[symbol_id].extend(classes[name] for name in symbol.bases if name in classes)
            links.update((symbol_id, target, "inherits") for target in bases[symbol_id])
    links.update(_call_links(nodes, symbols, method_owners, bases, module_bindings))
    edges.extend(_edge(*link) for link in sorted(links))

    return {
        "version": 1, "root_name": repo.name, "scanned_at": datetime.now(timezone.utc).isoformat(),
        "nodes": list(nodes.values()), "edges": edges,
    }


def load_graph(repo: Path, *, data: Path | None = None) -> dict:
    path = store_dir(repo, data=data) / GRAPH_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def save_graph(repo: Path, graph: dict, *, data: Path | None = None):
    """Replace the graph atomically so readers always see a complete scan."""
    store = store_dir(repo, data=data)
    store.mkdir(parents=True, exist_ok=True)
    record_repo(repo, store)
    write_json(store / GRAPH_PATH, graph)


def write_json(destination: Path, data: dict):
    """Create or replace a JSON file atomically."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with atomic_text(destination) as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


@contextmanager
def _graph_writer(repo: Path, *, data: Path | None = None):
    """Serialize graph writes and tour saves against the same graph snapshot."""
    with store_writer(store_dir(repo, data=data)):
        yield


def scan(repo: Path, *, data: Path | None = None) -> dict:
    if not repo.is_dir():
        raise ValueError(f"Repository must be a directory: {repo}")
    store = store_dir(repo, data=data)
    store.mkdir(parents=True, exist_ok=True)
    with _graph_writer(repo, data=store):
        try:
            previous = load_graph(repo, data=store)
        except FileNotFoundError:
            previous = None
        graph = build_graph(repo, previous, data=store)
        save_graph(repo, graph, data=store)
    return graph


def describe(repo: Path, node_id: str, text: str, *, data: Path | None = None):
    if describe_batch(repo, {node_id: text}, data=data):
        raise ValueError(f"Unknown node: {node_id}")


def describe_batch(repo: Path, descriptions: dict[str, str], *, data: Path | None = None) -> list[str]:
    """Update known nodes in one transaction and return unknown IDs."""
    store = store_dir(repo, data=data)
    with _graph_writer(repo, data=store):
        graph = load_graph(repo, data=store)
        nodes = {node["id"]: node for node in graph["nodes"]}
        unknown = []
        for node_id, text in descriptions.items():
            node = nodes.get(node_id)
            if node is None:
                unknown.append(node_id)
                continue
            node["description"] = text
            node["described_hash"] = node["hash"]
        if len(unknown) < len(descriptions):
            save_graph(repo, graph, data=store)
        return unknown


def status(node: dict) -> str:
    if node["description"] is None:
        return "missing"
    return "ok" if node["hash"] == node["described_hash"] else "stale"


def description_work_status(node: dict, nodes: dict[str, dict]) -> str:
    """Classify a node for the CLI description workload."""
    if node.get("shallow"):
        parent = nodes.get(node["parent"])
        if node["kind"] != "dir" or (parent and parent.get("shallow")):
            return "optional"
    return status(node)


def todo(graph: dict, *, by_file: bool = True, include_ok: bool = False) -> list[dict]:
    """Order eligible nodes bottom-up, grouping each file's nodes by default."""
    nodes = {node["id"]: node for node in graph["nodes"]}
    depths = {None: -1}

    def depth_of(node_id):
        path = []
        current = node_id
        while current not in depths:
            path.append(current)
            current = nodes[current]["parent"]
        depth = depths[current]
        for ancestor in reversed(path):
            depth += 1
            depths[ancestor] = depth
        return depth

    def order(node):
        node_id = node["id"]
        depth = depth_of(node_id)
        if by_file:
            if node["kind"] == "dir":
                return 1, -depth, node_id
            file_id = node["path"]
            return 0, -depth_of(file_id), file_id, -depth, node_id
        group = {"file": 1, "dir": 2}.get(node["kind"], 0)
        return group, -depth, node_id

    eligible = []
    for node in nodes.values():
        state = description_work_status(node, nodes)
        if state != "optional" and (include_ok or state != "ok"):
            eligible.append((node, state))
    return [{"id": node["id"], "kind": node["kind"], "status": state}
            for node, state in sorted(eligible, key=lambda item: order(item[0]))]


def find_node(graph: dict, node_id: str) -> dict:
    for node in graph["nodes"]:
        if node["id"] == node_id:
            return node
    raise ValueError(f"Unknown node: {node_id}")


def read_source(repo: Path, node: dict, limit: int | None = None, *,
                line_range: tuple[int, int] | None = None) -> dict:
    """Read the current text within a node's stored one-based line span."""
    if node["span"] is None:
        raise ValueError(f"No source for directory: {node['id']}")
    repo = repo.resolve()
    path = (repo / node["path"]).resolve()
    if not path.is_relative_to(repo):
        raise ValueError(f"Source path is outside the repository: {node['path']}")
    start, end = node["span"]
    if line_range is not None:
        first, last = line_range
        start, end = max(start, first), min(end, last)
        if start > end:
            raise ValueError(f"Lines {first}-{last} are outside the source span for {node['id']}")
    if limit is not None:
        end = min(end, start + limit - 1)
    lines = _source_lines(path.read_bytes())
    return {
        "id": node["id"], "path": node["path"], "start": start, "end": end,
        "language": node["language"], "text": b"".join(lines[start - 1:end]).decode("utf-8", errors="replace"),
    }

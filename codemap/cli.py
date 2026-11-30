"""Command line interface for scanning and annotating a codebase."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import webbrowser

from codemap.graph import describe, describe_batch, find_node, load_graph, read_source, scan, status, todo
from codemap.server import make_server


def _counts(label, values):
    counts = Counter(values)
    details = ", ".join(f"{key}={count}" for key, count in sorted(counts.items()))
    print(f"{label}: {sum(counts.values())}" + (f" ({details})" if details else ""))


def _largest_subtrees(nodes):
    """Rank directories by descendants, skipping wrappers around one dominant directory."""
    sizes = Counter(node["path"] for node in nodes if node["kind"] != "dir")
    largest_child = Counter()
    candidates = []
    # Scans insert each directory before its files and subdirectories.
    for node in reversed(nodes):
        parent = node["parent"]
        path = node["id"]
        if node["kind"] == "file":
            sizes[parent] += sizes[path]
            continue
        if node["kind"] != "dir" or parent is None:
            continue
        count = sizes[path]
        if largest_child[path] * 10 < count * 9:
            candidates.append((path, count))
        sizes[parent] += count + 1
        largest_child[parent] = max(largest_child[parent], count + 1)
    return sorted(candidates, key=lambda item: (-item[1], item[0]))[:10]


def _scan(args):
    graph = scan(args.repo)
    _counts("Nodes", (node["kind"] for node in graph["nodes"]))
    _counts("Edges", (edge["kind"] for edge in graph["edges"]))
    counts = Counter(map(status, graph["nodes"]))
    print(f"Descriptions: missing={counts['missing']}, stale={counts['stale']}")
    if largest := _largest_subtrees(graph["nodes"]):
        print("Largest subtrees (descendant nodes):")
        for path, count in largest:
            print(f"  {count}\t{path}")


def _todo(args):
    pending = todo(load_graph(args.repo), by_file=args.by_file)[:args.limit]
    if args.json:
        print(json.dumps(pending, indent=2))
    else:
        for node in pending:
            print(f"{node['id']}\t{node['kind']}\t{node['status']}")


def _line_range(value):
    first, _, last = value.partition("-")
    if first.isdecimal() and last.isdecimal():
        start, end = int(first), int(last)
        if 1 <= start <= end:
            return start, end
    raise argparse.ArgumentTypeError("expected A-B with 1 <= A <= B")


def _show(args):
    graph = load_graph(args.repo)
    node = find_node(graph, args.id)
    children = [child for child in graph["nodes"] if child["parent"] == args.id]
    edges = [edge for edge in graph["edges"] if edge["kind"] != "contains"
             and args.id in (edge["source"], edge["target"])]
    source = None
    if node["span"] is not None or args.lines is not None:
        limit = 400 if node["kind"] == "file" and args.lines is None else None
        source = read_source(args.repo, node, limit, line_range=args.lines)
        page = limit or (args.lines[1] - args.lines[0] + 1 if args.lines else None)
        if page and node["span"] and source["end"] < node["span"][1]:
            next_start = source["end"] + 1
            next_end = min(node["span"][1], source["end"] + page)
            source["note"] = (f"Showing lines {source['start']}–{source['end']} of {node['span'][1]}. "
                              f"Use --lines {next_start}-{next_end} for the next page.")

    if args.json:
        print(json.dumps({"node": node, "source": source, "children": children, "edges": edges}, indent=2))
        return
    for key, value in node.items():
        print(f"{key}\t{value if value is not None else 'null'}")
    if source is not None:
        print(f"\nSource (lines {source['start']}–{source['end']})")
        print(source["text"], end="" if source["text"].endswith("\n") else "\n")
        if "note" in source:
            print(source["note"])
    if children:
        print("\nChildren")
        for child in children:
            print(f"{child['id']}\t{child['kind']}\t{child['description'] or ''}")
    if edges:
        print("\nCross-links")
        for edge in edges:
            print(f"{edge['source']}\t{edge['kind']}\t{edge['target']}")


def _describe(args):
    if not args.batch:
        description = sys.stdin.read() if args.text == "-" else args.text
        describe(args.repo, args.id, description)
        return 0

    descriptions = {}
    for number, line in enumerate(sys.stdin, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid JSON on stdin line {number}: {error.msg}") from error
        if not isinstance(record, dict) or not all(
            isinstance(record.get(field), str) for field in ("id", "description")
        ):
            raise ValueError(f"Expected string 'id' and 'description' on stdin line {number}")
        descriptions[record["id"]] = record["description"]

    unknown = describe_batch(args.repo, descriptions)
    for node_id in unknown:
        print(f"codemap: Unknown node: {node_id}", file=sys.stderr)
    return int(bool(unknown))


def _serve(args):
    with make_server(args.repo, args.port) as server:
        host, port = server.server_address
        url = f"http://{host}:{port}/"
        print(f"Serving {url}", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codemap")
    commands = parser.add_subparsers(dest="command", required=True)

    scan_parser = commands.add_parser("scan", help="Scan a repository")
    scan_parser.add_argument("repo", nargs="?", type=Path, default=Path("."))
    scan_parser.set_defaults(run=_scan)

    todo_parser = commands.add_parser("todo", help="List nodes needing descriptions")
    todo_parser.add_argument("--limit", type=int)
    todo_parser.add_argument("--json", action="store_true")
    order = todo_parser.add_mutually_exclusive_group()
    order.add_argument("--by-file", dest="by_file", action="store_true", help="Group by file (default)")
    order.add_argument("--by-depth", dest="by_file", action="store_false", help="List all symbols before files")
    todo_parser.set_defaults(run=_todo, by_file=True)

    show_parser = commands.add_parser("show", help="Show a node and its source")
    show_parser.add_argument("id")
    show_parser.add_argument("--lines", type=_line_range, metavar="A-B", help="Show a file-relative line range")
    show_parser.add_argument("--json", action="store_true")
    show_parser.set_defaults(run=_show)

    describe_parser = commands.add_parser("describe", help="Record a node description")
    describe_parser.add_argument("id", nargs="?", metavar="ID")
    describe_parser.add_argument("text", nargs="?", metavar="TEXT")
    describe_parser.add_argument("--batch", action="store_true", help="Read descriptions as JSON lines from stdin")
    describe_parser.set_defaults(run=_describe, command="describe")

    serve_parser = commands.add_parser("serve", help="Serve the local viewer")
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument("--no-open", action="store_true")
    serve_parser.set_defaults(run=_serve)

    for command in (todo_parser, show_parser, describe_parser, serve_parser):
        command.add_argument("--repo", type=Path, default=Path("."))

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["describe"]:
        # Keep supporting --repo between ID and TEXT when both positionals are optional.
        args = describe_parser.parse_intermixed_args(argv[1:])
    else:
        args = parser.parse_args(argv)
    if args.command == "todo" and args.limit is not None and args.limit < 0:
        todo_parser.error("--limit must be nonnegative")
    if args.command == "describe":
        if args.batch and (args.id is not None or args.text is not None):
            describe_parser.error("--batch takes no positional arguments")
        if not args.batch and (args.id is None or args.text is None):
            describe_parser.error("provide ID and TEXT or use --batch")
    if args.command == "serve" and not 0 <= args.port <= 65535:
        serve_parser.error("--port must be between 0 and 65535")
    try:
        return args.run(args) or 0
    except (OSError, ValueError) as error:
        print(f"codemap: {error}", file=sys.stderr)
        return 1

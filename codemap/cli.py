"""Command line interface for scanning and annotating a codebase."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import webbrowser

from codemap.graph import describe, find_node, load_graph, read_source, scan, status, todo
from codemap.server import make_server


def _counts(label, values):
    counts = Counter(values)
    details = ", ".join(f"{key}={count}" for key, count in sorted(counts.items()))
    print(f"{label}: {sum(counts.values())}" + (f" ({details})" if details else ""))


def _scan(args):
    graph = scan(args.repo)
    _counts("Nodes", (node["kind"] for node in graph["nodes"]))
    _counts("Edges", (edge["kind"] for edge in graph["edges"]))
    counts = Counter(map(status, graph["nodes"]))
    print(f"Descriptions: missing={counts['missing']}, stale={counts['stale']}")


def _todo(args):
    pending = todo(load_graph(args.repo))[:args.limit]
    if args.json:
        print(json.dumps(pending, indent=2))
    else:
        for node in pending:
            print(f"{node['id']}\t{node['kind']}\t{node['status']}")


def _show(args):
    graph = load_graph(args.repo)
    node = find_node(graph, args.id)
    children = [child for child in graph["nodes"] if child["parent"] == args.id]
    edges = [edge for edge in graph["edges"] if edge["kind"] != "contains"
             and args.id in (edge["source"], edge["target"])]
    source = None
    if node["span"] is not None:
        source = read_source(args.repo, node, 400 if node["kind"] == "file" else None)
        if source["end"] < node["span"][1]:
            source["note"] = "Source capped at 400 lines."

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
    description = sys.stdin.read() if args.text == "-" else args.text
    describe(args.repo, args.id, description)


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
    todo_parser.set_defaults(run=_todo)

    show_parser = commands.add_parser("show", help="Show a node and its source")
    show_parser.add_argument("id")
    show_parser.add_argument("--json", action="store_true")
    show_parser.set_defaults(run=_show)

    describe_parser = commands.add_parser("describe", help="Record a node description")
    describe_parser.add_argument("id")
    describe_parser.add_argument("text")
    describe_parser.set_defaults(run=_describe)

    serve_parser = commands.add_parser("serve", help="Serve the local viewer")
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument("--no-open", action="store_true")
    serve_parser.set_defaults(run=_serve)

    for command in (todo_parser, show_parser, describe_parser, serve_parser):
        command.add_argument("--repo", type=Path, default=Path("."))

    args = parser.parse_args(argv)
    if args.command == "todo" and args.limit is not None and args.limit < 0:
        todo_parser.error("--limit must be nonnegative")
    if args.command == "serve" and not 0 <= args.port <= 65535:
        serve_parser.error("--port must be between 0 and 65535")
    try:
        args.run(args)
    except (OSError, ValueError) as error:
        print(f"codemap: {error}", file=sys.stderr)
        return 1
    return 0

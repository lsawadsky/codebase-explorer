"""Command line interface for scanning and annotating a codebase."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import webbrowser

from codemap.graph import (
    describe, describe_batch, description_work_status, find_node, load_graph, read_source, scan, todo,
)
from codemap.server import make_server
from codemap.store import SCOPE_KINDS, store_dir
from codemap.tours import list_tours, remove_tour, save_tour, show_tour
from codemap.walk import add_scope, list_scope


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
    graph = scan(args.repo, data=args.data)
    _counts("Nodes", (node["kind"] for node in graph["nodes"]))
    _counts("Edges", (edge["kind"] for edge in graph["edges"]))
    nodes = {node["id"]: node for node in graph["nodes"]}
    counts = Counter(description_work_status(node, nodes) for node in nodes.values())
    print(f"Descriptions: missing={counts['missing']}, stale={counts['stale']}, optional={counts['optional']}")
    if tours := list_tours(args.repo, graph, data=args.data):
        stale = sum(tour["stale"] for tour in tours)
        missing = sum(tour["missing"] for tour in tours)
        print(f"Tours: {len(tours)} ({stale} stale steps, {missing} missing steps)")
    if largest := _largest_subtrees(graph["nodes"]):
        print("Largest subtrees (descendant nodes):")
        for path, count in largest:
            print(f"  {count}\t{path}")


def _todo(args):
    graph = load_graph(args.repo, data=args.data)
    rows = todo(graph, by_file=args.by_file, include_ok=args.all)[:args.limit]
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for node in rows:
            print(f"{node['id']}\t{node['kind']}\t{node['status']}")


def _line_range(value):
    first, _, last = value.partition("-")
    if first.isdecimal() and last.isdecimal():
        start, end = int(first), int(last)
        if 1 <= start <= end:
            return start, end
    raise argparse.ArgumentTypeError("expected A-B with 1 <= A <= B")


def _show(args):
    graph = load_graph(args.repo, data=args.data)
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
        describe(args.repo, args.id, description, data=args.data)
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

    unknown = describe_batch(args.repo, descriptions, data=args.data)
    for node_id in unknown:
        print(f"codemap: Unknown node: {node_id}", file=sys.stderr)
    return int(bool(unknown))


def _tour_list(args):
    graph = load_graph(args.repo, data=args.data)
    tours = list_tours(args.repo, graph, data=args.data)
    if args.json:
        print(json.dumps(tours, indent=2))
    else:
        for tour in tours:
            title = " ".join(tour["title"].splitlines())
            print(f"{tour['slug']}\t{title}\t{tour['kind']}\t{tour['steps']} steps\t"
                  f"{tour['stale']} stale\t{tour['missing']} missing")


def _tour_show(args):
    graph = load_graph(args.repo, data=args.data)
    tour = show_tour(args.repo, args.slug, graph, include_description=True, data=args.data)
    if args.json:
        print(json.dumps(tour, indent=2))
        return
    print(f"{tour['title']} ({tour['slug']})")
    print(tour["summary"])
    for number, step in enumerate(tour["steps"], start=1):
        target = step["node"]
        if step.get("lines") is not None:
            start, end = step["lines"]
            target += f" (lines {start}-{end})"
        print(f"\n{number}. {step['title']} [{step['status']}]")
        print(target)
        print(step["body"])
        if step["description"] is not None:
            print(f"Description: {step['description']}")


def _coverage_pct(coverage):
    total = coverage["total"]
    return 100 * coverage["covered"] / total if total else 100


def _coverage_line(coverage):
    return f"{coverage['covered']}/{coverage['total']} ({_coverage_pct(coverage):.1f}%)"


def _tour_coverage(args):
    graph = load_graph(args.repo, data=args.data)
    tour = show_tour(args.repo, args.slug, graph, data=args.data)
    if tour["kind"] != "architecture":
        raise ValueError(f"Coverage is only available for architecture tours: {args.slug}")
    coverage = tour["coverage"]
    if args.json:
        print(json.dumps(coverage, indent=2))
    else:
        print(_coverage_line(coverage))
        for node_id in coverage["uncovered"]:
            print(node_id)


def _tour_save(args):
    try:
        tour = json.load(sys.stdin)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid tour JSON on stdin: {error}") from error
    coverage, other_architectures = save_tour(args.repo, tour, data=args.data)
    if coverage is not None:
        print(f"Coverage: {_coverage_line(coverage)}")
        if _coverage_pct(coverage) < 90:
            print("Warning: architecture tour coverage is below 90%.", file=sys.stderr)
    if other_architectures:
        slugs = ", ".join([*other_architectures, tour["slug"]])
        print(f"Warning: multiple architecture tours ({slugs}).", file=sys.stderr)


def _tour_rm(args):
    remove_tour(args.repo, args.slug, data=args.data)


def _add_tour_commands(commands):
    tour_parser = commands.add_parser("tour", help="Manage guided tours")
    subcommands = tour_parser.add_subparsers(dest="tour_command", required=True)
    tour_list = subcommands.add_parser("list", help="List tours and step counts")
    tour_show = subcommands.add_parser("show", help="Show a tour and its step statuses")
    tour_save = subcommands.add_parser("save", help="Save a tour from JSON on stdin")
    tour_coverage = subcommands.add_parser("coverage", help="Show architecture tour coverage")
    tour_rm = subcommands.add_parser("rm", help="Remove a tour")
    for command in (tour_show, tour_coverage, tour_rm):
        command.add_argument("slug", metavar="SLUG")
    for command in (tour_list, tour_show, tour_coverage):
        command.add_argument("--json", action="store_true")
    for command, run in (
        (tour_list, _tour_list), (tour_show, _tour_show), (tour_save, _tour_save),
        (tour_coverage, _tour_coverage), (tour_rm, _tour_rm),
    ):
        command.add_argument("--repo", type=Path, default=Path("."))
        command.set_defaults(run=run)


def _serve(args):
    with make_server(args.repo, args.port, data=args.data) as server:
        host, port = server.server_address
        url = f"http://{host}:{port}/"
        print(f"Serving {url}", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def _where(args):
    print(store_dir(args.repo, data=args.data))


def _scope_add(args):
    add_scope(args.repo, args.scope_command, args.patterns, data=args.data)


def _scope_list(args):
    store = store_dir(args.repo, data=args.data)
    for kind in SCOPE_KINDS:
        for path, pattern in list_scope(args.repo, store, kind):
            print(f"{kind}\t{path}\t{pattern}")


def _add_scope_commands(commands):
    scope_parser = commands.add_parser("scope", help="Manage map scope")
    subcommands = scope_parser.add_subparsers(dest="scope_command", required=True)
    list_parser = subcommands.add_parser("list", help="List scope patterns and their files")
    list_parser.add_argument("--repo", type=Path, default=Path("."))
    list_parser.set_defaults(run=_scope_list)
    for kind in SCOPE_KINDS:
        command = subcommands.add_parser(kind, help=f"Append {kind} patterns")
        command.add_argument("patterns", nargs="+", metavar="PATTERN")
        command.add_argument("--repo", type=Path, default=Path("."))
        command.set_defaults(run=_scope_add)


def main(argv: list[str] | None = None) -> int:
    global_options = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    global_options.add_argument("--data", type=Path, metavar="DIR", help="Use this map data directory")
    parser = argparse.ArgumentParser(prog="codemap", parents=[global_options], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)

    scan_parser = commands.add_parser("scan", help="Scan a repository")
    scan_parser.add_argument("repo", nargs="?", type=Path, default=Path("."))
    scan_parser.set_defaults(run=_scan)

    todo_parser = commands.add_parser("todo", help="List nodes needing descriptions")
    todo_parser.add_argument("--all", action="store_true", help="Include nodes with current descriptions")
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

    _add_tour_commands(commands)
    _add_scope_commands(commands)

    where_parser = commands.add_parser("where", help="Print the map data directory")
    where_parser.set_defaults(run=_where)

    serve_parser = commands.add_parser("serve", help="Serve the local viewer")
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument("--no-open", action="store_true")
    serve_parser.set_defaults(run=_serve)

    for command in (todo_parser, show_parser, describe_parser, serve_parser, where_parser):
        command.add_argument("--repo", type=Path, default=Path("."))

    argv = sys.argv[1:] if argv is None else argv
    # Consume global options in any position, including within nested subcommands.
    options, argv = global_options.parse_known_args(argv)
    if argv[:1] == ["describe"]:
        # Keep supporting --repo between ID and TEXT when both positionals are optional.
        args = describe_parser.parse_intermixed_args(argv[1:])
    else:
        args = parser.parse_args(argv)
    args.data = options.data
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

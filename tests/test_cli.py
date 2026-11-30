from collections import Counter
from contextlib import contextmanager
from io import StringIO
import json
import sys

import pytest

from codemap import graph
from codemap.cli import main


def test_scan_ranks_subtrees_and_skips_dominant_child_wrappers(tmp_path, capsys):
    files = {
        "wrapper/vendor/sdk.py": 7, "wrapper/notes.txt": 0,
        "balanced/a/one.py": 4, "balanced/b/two.py": 3,
    }
    files.update({f"extra{i:02}/notes.txt": 0 for i in range(9)})
    for path, symbols in files.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("".join(f"def work{i}(): pass\n" for i in range(symbols)))

    assert main(["scan", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    _, hint = output.split("Largest subtrees (descendant nodes):\n")
    assert hint.splitlines() == [
        "  11\tbalanced", "  8\twrapper/vendor", "  5\tbalanced/a", "  4\tbalanced/b",
        *(f"  1\textra{i:02}" for i in range(6)),
    ]


def test_todo_lists_only_topmost_shallow_dirs_and_leaves_files_describable(tmp_path, capsys):
    (tmp_path / ".codemapshallow").write_text("/vendor/\n/generated.py\n")
    (tmp_path / "main.py").write_text("def run(): pass\n")
    (tmp_path / "generated.py").write_text("def work(): pass\n")
    (tmp_path / "vendor" / "shared").mkdir(parents=True)
    (tmp_path / "vendor" / "sdk.py").write_text("def sdk(): pass\n")
    (tmp_path / "vendor" / "shared" / "utils.py").write_text("def utils(): pass\n")
    assert main(["scan", str(tmp_path)]) == 0
    assert "Descriptions: missing=5, stale=0, optional=4" in capsys.readouterr().out.splitlines()
    repo = ["--repo", str(tmp_path)]

    for mode in ("--by-file", "--by-depth"):
        assert main(["todo", *repo, mode, "--json"]) == 0
        assert {row["id"] for row in json.loads(capsys.readouterr().out)} == {
            ".", ".codemapshallow", "main.py", "main.py::run", "vendor",
        }

    assert main(["describe", *repo, "vendor/shared/utils.py", "Shared vendor utilities."]) == 0
    assert main(["describe", *repo, "vendor", "Third-party SDK."]) == 0
    assert main(["describe", *repo, "main.py::run", "Run the program."]) == 0
    (tmp_path / "main.py").write_text("def run(): return 1\n")
    assert main(["scan", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert main(["todo", *repo, "--json"]) == 0
    counts = Counter(row["status"] for row in json.loads(capsys.readouterr().out))
    assert counts == {"missing": 3, "stale": 1}
    assert f"Descriptions: missing={counts['missing']}, stale={counts['stale']}, optional=4" in output.splitlines()

    assert main(["todo", *repo]) == 0
    assert all(not line.startswith("vendor") for line in capsys.readouterr().out.splitlines())
    assert main(["show", *repo, "vendor/shared/utils.py", "--json"]) == 0
    node = json.loads(capsys.readouterr().out)["node"]
    assert node["shallow"] is True
    assert node["description"] == "Shared vendor utilities."


def test_todo_orders_file_groups_and_preserves_depth_mode(tmp_path, capsys):
    deep_dir = tmp_path / "z" / "sub"
    deep_dir.mkdir(parents=True)
    (deep_dir / "a.py").write_text("def helper(): pass\n")
    (deep_dir / "b.txt").write_text("Notes\n")
    (tmp_path / "root.py").write_text("class Model:\n    def run(self): pass\n")
    graph.scan(tmp_path)
    repo = ["--repo", str(tmp_path)]
    by_file = ["z/sub/a.py::helper", "z/sub/a.py", "z/sub/b.txt", "root.py::Model.run",
               "root.py::Model", "root.py", "z/sub", "z", "."]
    by_depth = ["z/sub/a.py::helper", "root.py::Model.run", "root.py::Model", "z/sub/a.py",
                "z/sub/b.txt", "root.py", "z/sub", "z", "."]

    for options, expected in [([], by_file), (["--by-file"], by_file), (["--by-depth"], by_depth)]:
        assert main(["todo", *repo, *options]) == 0
        rows = [line.split("\t") for line in capsys.readouterr().out.splitlines()]
        assert [row[0] for row in rows] == expected
        assert main(["todo", *repo, *options, "--json"]) == 0
        assert json.loads(capsys.readouterr().out) == [
            {"id": node_id, "kind": kind, "status": status} for node_id, kind, status in rows
        ]


def test_todo_all_includes_current_descriptions_in_order(tmp_path, capsys):
    (tmp_path / ".codemapshallow").write_text("/vendor/\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "sdk.py").write_text("def sdk(): pass\n")
    source = tmp_path / "main.py"
    source.write_text("def run(): pass\n")
    graph.scan(tmp_path)
    graph.describe(tmp_path, "main.py::run", "Runs the program.")
    graph.describe(tmp_path, "vendor", "Third-party SDK.")
    graph.describe(tmp_path, "vendor/sdk.py", "SDK source.")
    source.write_text("def run(): return 1\n")
    graph.scan(tmp_path)
    command = ["todo", "--repo", str(tmp_path)]

    assert main([*command, "--all"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        ".codemapshallow\tfile\tmissing", "main.py::run\tfunction\tstale", "main.py\tfile\tmissing",
        "vendor\tdir\tok", ".\tdir\tmissing",
    ]
    assert main([*command, "--all", "--by-depth", "--limit", "4", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"id": "main.py::run", "kind": "function", "status": "stale"},
        {"id": ".codemapshallow", "kind": "file", "status": "missing"},
        {"id": "main.py", "kind": "file", "status": "missing"},
        {"id": "vendor", "kind": "dir", "status": "ok"},
    ]


def test_show_pages_files_and_uses_file_relative_symbol_lines(tmp_path, capsys):
    lines = [f"# line {number}\n" for number in range(1, 403)]
    lines.extend(["def work():\n", "    return 42\n", "# after work\n"])
    (tmp_path / "long.py").write_text("".join(lines))
    graph.scan(tmp_path)
    show = ["show", "--repo", str(tmp_path)]

    assert main([*show, "long.py"]) == 0
    output = capsys.readouterr().out
    assert "Use --lines 401-405 for the next page." in output
    assert "# line 400\n" in output and "# line 401\n" not in output

    assert main([*show, "long.py", "--lines", "1-200"]) == 0
    assert "Use --lines 201-400 for the next page." in capsys.readouterr().out

    assert main([*show, "long.py", "--lines", "401-405", "--json"]) == 0
    page = json.loads(capsys.readouterr().out)["source"]
    assert (page["start"], page["end"], page["text"]) == (401, 405, "".join(lines[400:]))
    assert "note" not in page

    assert main([*show, "long.py", "--lines", "1-405", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["source"]["text"] == "".join(lines)

    assert main([*show, "long.py::work", "--lines", "404-405"]) == 0
    output = capsys.readouterr().out
    assert "Source (lines 404–404)\n    return 42\n" in output
    assert "# after work" not in output

    assert main([*show, "long.py::work", "--lines", "1-2"]) == 1
    assert "outside the source span" in capsys.readouterr().err
    assert main([*show, ".", "--lines", "1-2"]) == 1
    assert "No source for directory" in capsys.readouterr().err


@pytest.mark.parametrize("line_range", ["1", "0-2", "5-3", "one-two"])
def test_show_rejects_invalid_line_ranges(line_range):
    with pytest.raises(SystemExit) as error:
        main(["show", "file.py", "--lines", line_range])
    assert error.value.code == 2


@pytest.mark.parametrize("unknown_ids", [[], ["missing.py", "missing.py::work"]])
def test_describe_batch_applies_known_ids_in_one_locked_update(tmp_path, capsys, monkeypatch, unknown_ids):
    (tmp_path / "work.py").write_text("def work(): pass\n")
    graph.scan(tmp_path)
    updates = {"work.py::work": 'Run a "task".\n', "work.py": "Defines a task."}
    records = [{"id": "work.py", "description": "Old description."}]
    records.extend({"id": node_id, "description": "Unknown."} for node_id in unknown_ids)
    records.extend({"id": node_id, "description": text} for node_id, text in updates.items())
    monkeypatch.setattr(sys, "stdin", StringIO("\n\n".join(map(json.dumps, records))))

    events = []
    lock = graph._graph_writer
    load = graph.load_graph
    save = graph.save_graph

    @contextmanager
    def tracked_lock(repo, *, data=None):
        with lock(repo, data=data):
            events.append("lock")
            yield
        events.append("unlock")

    def tracked_load(repo, *, data=None):
        events.append("load")
        return load(repo, data=data)

    def tracked_save(repo, updated_graph, *, data=None):
        events.append("save")
        save(repo, updated_graph, data=data)

    monkeypatch.setattr(graph, "_graph_writer", tracked_lock)
    monkeypatch.setattr(graph, "load_graph", tracked_load)
    monkeypatch.setattr(graph, "save_graph", tracked_save)

    assert main(["describe", "--batch", "--repo", str(tmp_path)]) == int(bool(unknown_ids))
    assert events == ["lock", "load", "save", "unlock"]
    assert capsys.readouterr().err.splitlines() == [f"codemap: Unknown node: {node_id}" for node_id in unknown_ids]
    nodes = {node["id"]: node for node in load(tmp_path)["nodes"]}
    for node_id, description in updates.items():
        assert nodes[node_id]["description"] == description
        assert nodes[node_id]["described_hash"] == nodes[node_id]["hash"]


@pytest.mark.parametrize("invalid_record", ["{", "[]", '{"id": ".", "description": null}'])
def test_describe_batch_rejects_malformed_input_before_saving(tmp_path, capsys, monkeypatch, invalid_record):
    original = graph.scan(tmp_path)
    stdin = '{"id": ".", "description": "Root."}\n' + invalid_record
    monkeypatch.setattr(sys, "stdin", StringIO(stdin))

    assert main(["describe", "--batch", "--repo", str(tmp_path)]) == 1
    assert "stdin line 2" in capsys.readouterr().err
    assert graph.load_graph(tmp_path) == original

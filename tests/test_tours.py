from datetime import datetime
from io import StringIO
import json
import sys

import pytest

from codemap.cli import main
from codemap.graph import describe, scan
from codemap.store import store_dir
from codemap.tours import TOURS_PATH, list_tours, remove_tour, save_tour, show_tour


@pytest.fixture
def example(tmp_path):
    (tmp_path / "work.py").write_text(
        "# Work\ndef run():\n    return 1\n\ndef finish():\n    return 2\n"
    )
    tour = {
        "slug": "work-flow", "title": "Work flow", "summary": "Follow a task.",
        "steps": [
            {"node": ".", "title": "Start", "body": "Find the task."},
            {"node": "work.py::run", "title": "Run", "body": "Run the task.", "lines": [2, 3]},
            {"node": "work.py::finish", "title": "Finish", "body": "Finish the task.", "lines": None},
        ],
    }
    return scan(tmp_path), tour


def test_tour_storage_and_status(tmp_path, example):
    graph, tour = example
    assert list_tours(tmp_path, graph) == []
    tour.update(created_at="from input", updated_at="from input")
    tour["steps"][1].update(hash="from input", status="from input", description="from input")
    save_tour(tmp_path, tour)
    path = store_dir(tmp_path) / TOURS_PATH / "work-flow.json"
    saved = json.loads(path.read_text())
    assert saved["created_at"] == saved["updated_at"]
    assert datetime.fromisoformat(saved["created_at"]).utcoffset().total_seconds() == 0
    assert saved["kind"] == "guide"
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert saved["steps"] == [
        {**{key: step[key] for key in ("node", "title", "body", "lines") if key in step},
         "hash": nodes[step["node"]]["hash"]}
        for step in tour["steps"]
    ]

    tour["title"] = "Updated flow"
    save_tour(tmp_path, tour)
    updated = json.loads(path.read_text())
    assert updated["created_at"] == saved["created_at"]
    assert updated["updated_at"] > saved["updated_at"]
    assert updated["title"] == "Updated flow"

    (tmp_path / "work.py").write_text("# Work\ndef run():\n    return 3\n")
    describe(tmp_path, "work.py::run", "Current task description.")
    graph = scan(tmp_path)
    assert list_tours(tmp_path, graph) == [
        {"slug": "work-flow", "title": "Updated flow", "summary": "Follow a task.", "kind": "guide",
         "steps": 3, "stale": 1, "missing": 1}
    ]
    steps = show_tour(tmp_path, "work-flow", graph, include_description=True)["steps"]
    assert [step["status"] for step in steps] == ["ok", "stale", "missing"]
    assert [step["description"] for step in steps] == [None, "Current task description.", None]
    assert json.loads(path.read_text()) == updated
    remove_tour(tmp_path, "work-flow")
    assert list_tours(tmp_path, graph) == []
    with pytest.raises(FileNotFoundError, match="Unknown tour"):
        show_tour(tmp_path, "work-flow", graph)


def test_tour_validation_reports_all_problems_without_writing(tmp_path, example):
    _, tour = example
    with pytest.raises(ValueError, match="Expected a tour JSON object"):
        save_tour(tmp_path, [])
    with pytest.raises(ValueError, match="steps must be a non-empty array"):
        save_tour(tmp_path, {**tour, "steps": []})
    with pytest.raises(ValueError, match="slug must match"):
        save_tour(tmp_path, {**tour, "slug": "../escape"})
    assert not (store_dir(tmp_path) / TOURS_PATH).exists()

    save_tour(tmp_path, tour)
    path = store_dir(tmp_path) / TOURS_PATH / "work-flow.json"
    original = path.read_bytes()
    step = tour["steps"][1]
    invalid = {**tour, "title": " ", "summary": None, "steps": [
        {**step, "node": "unknown", "title": "", "body": [], "lines": [True, 3]},
        {**step, "lines": [1, 3]},
        {**step, "node": ".", "lines": [1, 1]},
        {**step, "node": {}},
        None,
    ]}
    with pytest.raises(ValueError) as error:
        save_tour(tmp_path, invalid)
    assert str(error.value).splitlines() == [
        "title must be a non-empty string",
        "summary must be a non-empty string",
        "Step 1: title must be a non-empty string",
        "Step 1: body must be a non-empty string",
        "Step 1: unknown node 'unknown'",
        "Step 1: lines must be [start, end] with 1 <= start <= end",
        "Step 2: lines must be within the source span of 'work.py::run'",
        "Step 3: lines must be within the source span of '.'",
        "Step 4: node must be a string ID",
        "Step 5 must be an object",
    ]
    assert path.read_bytes() == original


def test_tour_cli(tmp_path, example, capsys, monkeypatch):
    _, tour = example
    repo = ["--repo", str(tmp_path)]

    assert main(["scan", str(tmp_path)]) == 0
    assert "Tours:" not in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", StringIO("{} {}"))
    assert main(["tour", "save", *repo]) == 1
    assert "Invalid tour JSON on stdin" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps({**tour, "slug": "BAD", "steps": []})))
    assert main(["tour", "save", *repo]) == 1
    errors = capsys.readouterr().err
    assert "slug must match" in errors and "steps must be a non-empty array" in errors
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(tour)))
    assert main(["tour", "save", *repo]) == 0
    describe(tmp_path, "work.py::run", "Runs a task.")
    assert main(["tour", "show", "work-flow", *repo]) == 0
    text = capsys.readouterr().out
    assert "2. Run [ok]" in text and "work.py::run (lines 2-3)" in text
    assert "Run the task." in text and "Description: Runs a task." in text

    (tmp_path / "work.py").write_text("# Work\ndef run():\n    return 3\n")
    assert main(["scan", str(tmp_path)]) == 0
    assert "Tours: 1 (1 stale steps, 1 missing steps)" in capsys.readouterr().out.splitlines()
    assert main(["tour", "list", *repo]) == 0
    assert capsys.readouterr().out.splitlines() == ["work-flow\tWork flow\tguide\t3 steps\t1 stale\t1 missing"]
    assert main(["tour", "list", *repo, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"slug": "work-flow", "title": "Work flow", "summary": "Follow a task.", "kind": "guide",
         "steps": 3, "stale": 1, "missing": 1}
    ]
    assert main(["tour", "show", "work-flow", *repo, "--json"]) == 0
    steps = json.loads(capsys.readouterr().out)["steps"]
    assert [step["status"] for step in steps] == ["ok", "stale", "missing"]
    assert [step["description"] for step in steps] == [None, "Runs a task.", None]
    assert main(["tour", "rm", "work-flow", *repo]) == 0
    assert main(["tour", "show", "work-flow", *repo]) == 1
    assert "Unknown tour: work-flow" in capsys.readouterr().err
    assert main(["tour", "list", *repo, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_chapters_and_legacy_tours(tmp_path, example):
    graph, tour = example
    save_tour(tmp_path, tour)
    path = store_dir(tmp_path) / TOURS_PATH / "work-flow.json"
    saved = json.loads(path.read_text())
    del saved["kind"]
    path.write_text(json.dumps(saved))
    assert show_tour(tmp_path, "work-flow", graph)["kind"] == "guide"
    assert show_tour(tmp_path, "work-flow", graph)["chapters"] == []
    assert list_tours(tmp_path, graph)[0]["kind"] == "guide"
    assert json.loads(path.read_text()) == saved

    tour["kind"] = "flow"
    tour["steps"][0]["chapter"] = tour["steps"][2]["chapter"] = "Setup"
    save_tour(tmp_path, tour)
    detail = show_tour(tmp_path, "work-flow", graph)
    assert detail["kind"] == "flow"
    assert detail["chapters"] == [
        {"title": "Setup", "start": 1, "count": 1},
        {"title": "Setup", "start": 3, "count": 1},
    ]
    assert "coverage" not in detail


def test_architecture_validation(tmp_path, example):
    _, tour = example
    with pytest.raises(ValueError, match="kind must be architecture, flow, or guide"):
        save_tour(tmp_path, {**tour, "kind": []})

    tour["kind"] = "architecture"
    tour["steps"][1]["chapter"] = 2
    tour["steps"][2]["chapter"] = " "
    with pytest.raises(ValueError) as error:
        save_tour(tmp_path, tour)
    assert str(error.value).splitlines() == [
        f"Step {index}: chapter must be a non-empty string" for index in range(1, 4)
    ]
    assert not (store_dir(tmp_path) / TOURS_PATH).exists()


def test_architecture_coverage_and_warnings(tmp_path, example, capsys, monkeypatch):
    _, tour = example
    files = {
        "README.md": "# Walkthrough",
        "ignored.py": "def example(): pass",
        "assets/logo.png": "image data",
        "core/engine.py": "class Engine:\n    def start(self): pass\n",
        "core/settings.toml": "[engine]",
        "core/vendor/tool.py": "def helper(): pass",
        "docs/README.md": "# Notes",
        ".codemapshallow": "/ignored.py\n/core/vendor/\n",
    }
    for filename, source in files.items():
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    scan(tmp_path)
    repo = ["--repo", str(tmp_path)]
    tour.update(slug="architecture", kind="architecture")
    for step in tour["steps"]:
        step["chapter"] = "Overview"
    tour["steps"][0]["body"] = "See README.md for context."
    for node in ("core", "core/engine.py::Engine.start", "core/engine.py::Engine"):
        tour["steps"].append({"node": node, "title": "Engine", "body": "Start it.", "chapter": "Runtime"})

    def save(tour):
        monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(tour)))
        assert main(["tour", "save", *repo]) == 0
        return capsys.readouterr()

    output = save(tour)
    assert output.out == "Coverage: 4/9 (44.4%)\n"
    assert output.err == "Warning: architecture tour coverage is below 90%.\n"
    assert "multiple architecture tours" not in save(tour).err
    assert "multiple architecture tours (architecture, another)" in save({**tour, "slug": "another"}).err
    assert main(["tour", "coverage", "architecture", *repo]) == 0
    output = capsys.readouterr()
    uncovered = ["assets", "docs", ".codemapshallow", "README.md", "core/settings.toml"]
    assert output.out.splitlines() == ["4/9 (44.4%)", *uncovered]
    assert main(["tour", "coverage", "architecture", "--json", *repo]) == 0
    assert json.loads(capsys.readouterr().out) == {"covered": 4, "total": 9, "uncovered": uncovered}

    (tmp_path / "work.py").unlink()
    scan(tmp_path)
    assert main(["tour", "coverage", "architecture", "--json", *repo]) == 0
    assert json.loads(capsys.readouterr().out) == {"covered": 3, "total": 8, "uncovered": uncovered}
    assert main(["tour", "coverage", "unknown", *repo]) == 1
    assert "Unknown tour" in capsys.readouterr().err

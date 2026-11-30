from hashlib import sha1, sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from codemap.cli import main
from codemap.graph import load_graph
from codemap.store import store_dir


def snapshot(repo):
    return {
        path.relative_to(repo): sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        for path in repo.rglob("*")
    }


def default_store(repo):
    return (Path(os.environ["XDG_DATA_HOME"]) / "codemap"
            / f"{repo.name}-{sha1(os.fsencode(repo.resolve())).hexdigest()[:10]}")


def test_default_cli_workflow_leaves_repo_unchanged(tmp_path, capsys, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "code.py").write_text("def work(): pass\n")
    (repo / ".codemapignore").write_text("# Team scope\n/team-build/\n")
    (repo / ".codemapshallow").write_text("/team-sdk/\n")
    (repo / "empty").mkdir()
    original = snapshot(repo)
    repo_arg = ["--repo", str(repo)]
    store = default_store(repo)

    monkeypatch.chdir(repo)
    assert main(["where"]) == 0
    assert capsys.readouterr().out == f"{store}\n"
    assert not store.exists()
    assert main(["scan", str(repo)]) == 0
    assert main(["describe", "code.py::work", "Runs a task.", *repo_arg]) == 0
    tour = {
        "slug": "task", "title": "Task", "summary": "See a task run.",
        "steps": [{"node": "code.py::work", "title": "Run", "body": "Runs a task."}],
    }
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(tour)))
    assert main(["tour", "save", *repo_arg]) == 0
    assert main(["scope", "shallow", "/vendor/", "/vendor/", *repo_arg]) == 0
    assert main(["scope", "ignore", "/build/", *repo_arg]) == 0
    assert main(["scope", "shallow", "/vendor/", "/other/", *repo_arg]) == 0

    assert snapshot(repo) == original
    assert (store / "repo.txt").read_text() == f"{repo.resolve()}\n"
    assert (store / "graph.lock").is_file()
    graph = json.loads((store / "graph.json").read_text())
    assert next(node for node in graph["nodes"] if node["id"] == "code.py::work")["description"] == "Runs a task."
    assert (store / "tours" / "task.json").is_file()
    assert (store / "shallow").read_text() == "/vendor/\n/other/\n"
    assert (store / "ignore").read_text() == "/build/\n"


def test_store_precedence_and_in_repo_opt_in(tmp_path, capsys, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "code.py").write_text("pass\n")
    assert store_dir(repo) == default_store(repo)
    local = repo / ".codemap"
    local.mkdir()
    repo_arg = ["--repo", str(repo)]
    assert main(["where", *repo_arg]) == 0
    assert capsys.readouterr().out == f"{local}\n"
    assert main(["scan", str(repo)]) == 0
    assert (local / "graph.json").is_file()
    assert (local / "repo.txt").read_text() == f"{repo}\n"

    env = tmp_path / "env-store"
    override = tmp_path / "cli-store"
    monkeypatch.setenv("CODEMAP_DATA", str(env))
    assert main(["where", *repo_arg]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == str(env)
    assert main(["scan", str(repo)]) == 0
    assert (env / "graph.json").is_file()
    assert main(["--data", str(override), "scan", str(repo)]) == 0
    assert main(["describe", ".", "--data", str(override), *repo_arg, "CLI only."]) == 0
    assert main(["show", ".", *repo_arg, "--json", f"--data={override}"]) == 0
    assert '"description": "CLI only."' in capsys.readouterr().out
    assert load_graph(repo)["nodes"][0]["description"] is None
    assert main(["tour", "--data", str(override), "list", *repo_arg, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["where", *repo_arg]) == 0
    assert capsys.readouterr().out == f"{env}\n"


def test_scope_union_and_list(tmp_path, capsys):
    repo_arg = ["--repo", str(tmp_path)]
    (tmp_path / ".codemapshallow").write_text("# Team scope\n/team*.py\n!/team_full.py\n")
    (tmp_path / ".codemapignore").write_text("/team_drop.py\n")
    names = ("team_shallow", "team_full", "team_drop", "user_shallow", "user_drop")
    for name in names:
        (tmp_path / f"{name}.py").write_text("def work(): pass\n")

    assert main(["scope", "shallow", "/user_shallow.py", "!/team_shallow.py", *repo_arg]) == 0
    assert main(["scope", "ignore", "/user_drop.py", "!/team_drop.py", *repo_arg]) == 0
    assert main(["scope", "list", *repo_arg]) == 0
    store = default_store(tmp_path)
    assert capsys.readouterr().out.splitlines() == [
        f"shallow\t{tmp_path / '.codemapshallow'}\t/team*.py",
        f"shallow\t{tmp_path / '.codemapshallow'}\t!/team_full.py",
        f"shallow\t{store / 'shallow'}\t/user_shallow.py",
        f"shallow\t{store / 'shallow'}\t!/team_shallow.py",
        f"ignore\t{tmp_path / '.codemapignore'}\t/team_drop.py",
        f"ignore\t{store / 'ignore'}\t/user_drop.py",
        f"ignore\t{store / 'ignore'}\t!/team_drop.py",
    ]

    assert main(["scan", str(tmp_path)]) == 0
    nodes = {node["id"]: node for node in load_graph(tmp_path)["nodes"]}
    assert nodes["team_shallow.py"]["shallow"] and nodes["user_shallow.py"]["shallow"]
    assert "team_shallow.py::work" not in nodes and "user_shallow.py::work" not in nodes
    assert "team_full.py::work" in nodes
    assert "team_drop.py" not in nodes and "user_drop.py" not in nodes


def test_unopted_repo_rejects_store_inside_source_tree(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "code.py").write_text("pass\n")
    original = snapshot(repo)
    assert main(["scan", str(repo), "--data", str(repo / "maps")]) == 1
    monkeypatch.setenv("XDG_DATA_HOME", str(repo))
    assert main(["scan", str(repo)]) == 1
    assert snapshot(repo) == original


def test_scope_append_preserves_existing_rules_and_rejects_invalid_patterns(tmp_path):
    repo_arg = ["--repo", str(tmp_path)]
    store = default_store(tmp_path)
    store.mkdir(parents=True)
    path = store / "ignore"
    original = b"# My rules\r\n/first/\r\n!/first/keep.py"
    path.write_bytes(original)

    assert main(["scope", "ignore", "/first/", "/second/", "/second/", *repo_arg]) == 0
    assert path.read_bytes() == original + b"\n/second/\n"
    assert main(["scope", "ignore", "!", *repo_arg]) == 1
    assert path.read_bytes() == original + b"\n/second/\n"


@pytest.mark.skipif(os.name == "nt", reason="Symlink creation may require elevated permissions")
def test_tour_writes_cannot_follow_a_store_symlink_into_repo(tmp_path, monkeypatch):
    (tmp_path / "code.py").write_text("pass\n")
    (tmp_path / "a-tour.json").write_text('{"created_at": "existing"}\n')
    original = snapshot(tmp_path)
    assert main(["scan", str(tmp_path)]) == 0
    (default_store(tmp_path) / "tours").symlink_to(tmp_path, target_is_directory=True)
    tour = {
        "slug": "a-tour", "title": "Overview", "summary": "See the root.",
        "steps": [{"node": ".", "title": "Root", "body": "Start here."}],
    }
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(tour)))
    repo_arg = ["--repo", str(tmp_path)]
    assert main(["tour", "save", *repo_arg]) == 1
    assert main(["tour", "rm", "a-tour", *repo_arg]) == 1
    assert snapshot(tmp_path) == original

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
from io import StringIO
import json
from pathlib import Path
import sys

from codemap.cli import main
from codemap.graph import build_graph, describe, load_graph, scan, todo


def write(repo, path, text):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def index(graph):
    return {node["id"]: node for node in graph["nodes"]}


def links(graph, kind):
    return {(edge["source"], edge["target"]) for edge in graph["edges"] if edge["kind"] == kind}


def test_walk_and_graph_schema(tmp_path):
    write(tmp_path, ".gitignore", "*.log\npruned/\n/pruned/keep.py\n")
    write(tmp_path, "src/.gitignore", "!keep.log\n/skip.py\nlocal_dir/\n")
    for path in (
        ".git", ".codemap/old.py", "src/node_modules/hidden.py", "venv/hidden.py",
        "src/.venv/hidden.py", "src/__pycache__/hidden.py", "hidden.log", "pruned/keep.py",
        "src/skip.py", "src/local_dir/hidden.py",
        "src/keep.log", "src/sub/skip.py", "README.md",
    ):
        write(tmp_path, path, "")
    (tmp_path / "empty").mkdir()
    graph = build_graph(tmp_path)
    nodes = index(graph)
    assert set(graph) == {"version", "root_name", "scanned_at", "nodes", "edges"}
    assert graph["version"] == 1
    assert graph["root_name"] == tmp_path.name
    assert set(nodes) == {".", ".gitignore", "README.md", "src", "src/.gitignore",
                          "src/keep.log", "src/sub", "src/sub/skip.py"}
    assert set(nodes["."]) == {
        "id", "kind", "name", "path", "language", "span", "parent", "hash", "description",
        "described_hash", "signature", "shallow",
    }
    assert all(node["shallow"] is False for node in nodes.values())
    assert nodes["."]["span"] is nodes["."]["parent"] is nodes["."]["language"] is None
    assert nodes["."]["hash"] == sha1(b".gitignore\nREADME.md\nsrc").hexdigest()
    assert nodes["README.md"]["span"] == [1, 1]
    assert nodes["README.md"]["language"] is None
    assert links(graph, "contains") == {(node["parent"], node["id"]) for node in graph["nodes"] if node["parent"]}
    assert [node["id"] for node in todo(graph)][-3:] == ["src/sub", "src", "."]


def test_build_and_dist_are_scanned_unless_ignored(tmp_path):
    write(tmp_path, ".gitignore", "/build/\n")
    write(tmp_path, ".codemapignore", "/dist/\n")
    for path in ("build/generated.py", "dist/generated.py", "tests/build/test_setup.py",
                 "tests/dist/test_boot.py"):
        write(tmp_path, path, "def check(): pass\n")

    file_ids = {node["id"] for node in build_graph(tmp_path)["nodes"] if node["kind"] == "file"}
    assert file_ids == {".gitignore", ".codemapignore", "tests/build/test_setup.py", "tests/dist/test_boot.py"}


def test_gitignore_recursive_rules_allow_negating_descendants(tmp_path):
    write(tmp_path, ".gitignore", "ignored/**\n!ignored/keep.py\n"
                                "!ignored/sub/\n!ignored/sub/keep.py\n"
                                "directories/**/\n")
    for path in ("ignored/keep.py", "ignored/drop.py", "ignored/sub/keep.py",
                 "ignored/sub/drop.py", "directories/keep.py", "directories/sub/drop.py"):
        write(tmp_path, path, "")
    file_ids = {node["id"] for node in build_graph(tmp_path)["nodes"] if node["kind"] == "file"}
    assert file_ids == {".gitignore", "ignored/keep.py", "ignored/sub/keep.py", "directories/keep.py"}


def test_codemapignore_uses_root_rules_alongside_gitignore(tmp_path):
    write(tmp_path, ".codemapignore", "/generated/\n/cache/**\n!/cache/keep.py\n*.map\n!git-only.py\n")
    write(tmp_path, ".gitignore", "git-only.py\n")
    write(tmp_path, "src/.gitignore", "!trace.map\n")
    write(tmp_path, "src/.codemapignore", "/generated/\n")
    write(tmp_path, "app.py", "import generated.drop\nimport cache.keep\n")
    for path in ("generated/drop.py", "cache/drop.py", "cache/sub/drop.py", "cache/keep.py",
                 "src/generated/keep.py", "src/trace.map", "git-only.py"):
        write(tmp_path, path, "def helper(): pass\n")

    graph = build_graph(tmp_path)
    nodes = index(graph)
    assert {node["id"] for node in nodes.values() if node["kind"] == "dir"} == {
        ".", "cache", "src", "src/generated",
    }
    assert {node["id"] for node in nodes.values() if node["kind"] == "file"} == {
        ".codemapignore", ".gitignore", "app.py", "cache/keep.py", "src/.codemapignore",
        "src/.gitignore", "src/generated/keep.py",
    }
    assert links(graph, "imports") == {("app.py", "cache/keep.py")}


def test_shallow_files_keep_imports_and_omit_symbols_and_symbol_links(tmp_path):
    write(tmp_path, "app.py", "import vendor.sdk as sdk\n"
                              "class App(sdk.SDK):\n    def run(self): sdk.work()\n")
    write(tmp_path, "vendor/sdk.py", "class SDK: pass\ndef work():\n    import app\n")
    write(tmp_path, "vendor/owned.py", "def maintain(): pass\n")
    write(tmp_path, "main.cpp", '#include "vendor/native/sdk.h"\n'
                               "struct Worker : Native { void run() { native(); } };\n")
    write(tmp_path, "vendor/native/sdk.h", '#ifdef FEATURE\n#include "config.h"\n#endif\n'
                                           "class Native {};\nvoid native();\n")
    write(tmp_path, "vendor/native/config.h", "")
    write(tmp_path, "vendor/native/README.txt", "SDK notes\n")
    full = build_graph(tmp_path)
    full_nodes = index(full)
    assert links(full, "calls") == {("app.py::App.run", "vendor/sdk.py::work"),
                                    ("main.cpp::Worker.run", "vendor/native/sdk.h::native")}
    assert links(full, "inherits") == {("app.py::App", "vendor/sdk.py::SDK"),
                                       ("main.cpp::Worker", "vendor/native/sdk.h::Native")}

    write(tmp_path, ".codemapshallow", "/vendor/\n!/vendor/owned.py\n")
    shallow = build_graph(tmp_path)
    nodes = index(shallow)
    assert {node_id for node_id, node in nodes.items() if node["shallow"]} == {
        "vendor/sdk.py", "vendor/native", "vendor/native/sdk.h", "vendor/native/config.h",
        "vendor/native/README.txt",
    }
    assert nodes["vendor"]["shallow"] is False
    assert nodes["vendor/owned.py"]["shallow"] is False
    assert nodes["vendor/owned.py::maintain"]["shallow"] is None
    assert {node["id"] for node in nodes.values() if node["kind"] not in {"file", "dir"}} == {
        "app.py::App", "app.py::App.run", "main.cpp::Worker", "main.cpp::Worker.run", "vendor/owned.py::maintain",
    }
    for path in ("vendor/sdk.py", "vendor/native/sdk.h", "vendor/native/config.h", "vendor/native/README.txt"):
        for field in ("language", "span", "hash"):
            assert nodes[path][field] == full_nodes[path][field]
    assert links(shallow, "imports") == links(full, "imports") == {
        ("app.py", "vendor/sdk.py"), ("vendor/sdk.py", "app.py"), ("main.cpp", "vendor/native/sdk.h"),
        ("vendor/native/sdk.h", "vendor/native/config.h"),
    }
    assert not links(shallow, "calls") and not links(shallow, "inherits")


def test_python_symbols_and_links(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from . import base as b\n")
    write(tmp_path, "pkg/base.py", "class Root: pass\nclass RepeatedBase: pass\ndef helper(): pass\n")
    write(tmp_path, "pkg/other.py", "class RepeatedBase: pass\n")
    write(tmp_path, "pkg/sub/deep.py", "from .. import base\n")
    write(tmp_path, "src/util/__init__.py", "")
    source = (
        "import pkg, util as u\n"
        "from .base import Root as R, helper\n"
        "from external import unresolved\n"
        "\n"
        "class Worker(pkg.base.Root, RepeatedBase, metaclass=type):\n"
        "    @staticmethod\n"
        "    def run(\n"
        "        count: int\n"
        "    ) -> None:\n"
        "        def inner():\n"
        "            helper()\n"
        "        inner()\n"
        "        inner()\n"
        "        Worker.run(0)\n"
        "        repeated()\n"
        "\n"
        "def repeated(): pass\n"
        "def repeated(): pass\n"
    )
    write(tmp_path, "pkg/worker.py", source)
    graph = build_graph(tmp_path)
    nodes = index(graph)
    worker = "pkg/worker.py::Worker"
    run = f"{worker}.run"
    inner = f"{run}.inner"
    assert nodes[run]["span"] == [6, 15]
    assert nodes[run]["signature"] == "def run( count: int ) -> None"
    assert nodes[run]["hash"] == sha1("".join(source.splitlines(keepends=True)[5:15]).encode()).hexdigest()
    assert nodes[run]["kind"] == "method"
    assert nodes[inner]["kind"] == "function"
    assert nodes[inner]["parent"] == run
    assert "pkg/worker.py::repeated#2" in nodes
    ordering = [node["id"] for node in todo(graph, by_file=False)]
    assert ordering.index(inner) < ordering.index(run) < ordering.index(worker) < ordering.index("pkg/sub/deep.py")
    assert links(graph, "imports") == {
        ("pkg/__init__.py", "pkg/base.py"), ("pkg/worker.py", "pkg/base.py"),
        ("pkg/worker.py", "pkg/__init__.py"), ("pkg/worker.py", "src/util/__init__.py"),
        ("pkg/sub/deep.py", "pkg/base.py"),
    }
    assert links(graph, "inherits") == {(worker, "pkg/base.py::Root")}
    assert links(graph, "calls") == {(run, inner), (inner, "pkg/base.py::helper")}


def test_c_and_cpp_symbols_and_links(tmp_path):
    write(tmp_path, "common.h", "/* class and namespace are just comments */\nstruct RootRecord { int id; };\n")
    write(tmp_path, "src/common.h", "enum Local { Ready };\n")
    write(tmp_path, "native.hpp", "namespace external { class Device { public: void start(); }; }\n")
    write(tmp_path, "types.h", "template <class T> struct Generic { T value; };\n")
    write(tmp_path, "src/engine.c",
          '#include "common.h"\n#include <common.h>\n#include "../common.h"\n#include "root_only.h"\n'
          'static int calculate(int value) { return value + 1; }\n'
          'int run(void) { return calculate(1) + calculate(2); }\n')
    write(tmp_path, "root_only.h", "")
    write(tmp_path, "different.cc", '#include "native.hpp"\nvoid external::Device::start() {}\n')
    write(tmp_path, "engine.cpp",
          'namespace outer::inner {\n'
          '  struct Parent {};\n'
          '  enum class Signal { Start };\n'
          '  int produce() { return 0; }\n'
          '  class Engine : public Parent {\n'
          '  public:\n'
          '    int tick() { return produce(); }\n'
          '    int tick(int step) { return tick() + step; }\n'
          '    int (*callback)(int);\n'
          '    void stop();\n'
          '  };\n'
          '}\n'
          'void outer::inner::Engine::stop() {}\n')
    graph = build_graph(tmp_path)
    nodes = index(graph)
    assert nodes["common.h"]["language"] == nodes["src/common.h"]["language"] == "c"
    assert nodes["common.h::RootRecord"]["kind"] == "struct"
    assert nodes["src/common.h::Local"]["kind"] == "enum"
    assert nodes["types.h"]["language"] == nodes["native.hpp"]["language"] == "cpp"
    assert nodes["types.h::Generic"]["signature"] == "template <class T> struct Generic"
    assert nodes["different.cc::external.Device.start"]["kind"] == "method"
    assert nodes["different.cc::external.Device.start"]["parent"] == "different.cc"
    engine = "engine.cpp::outer.inner.Engine"
    assert nodes["engine.cpp::outer.inner"]["parent"] == "engine.cpp::outer"
    assert nodes[engine]["parent"] == "engine.cpp::outer.inner"
    assert nodes[f"{engine}.tick#2"]["name"] == "tick"
    assert nodes[f"{engine}.tick#2"]["kind"] == nodes[f"{engine}.stop#2"]["kind"] == "method"
    assert nodes[f"{engine}.stop#2"]["parent"] == engine
    assert f"{engine}.callback" not in nodes
    assert links(graph, "imports") == {("src/engine.c", "src/common.h"), ("src/engine.c", "common.h"),
                                       ("src/engine.c", "root_only.h"),
                                       ("different.cc", "native.hpp")}
    assert links(graph, "inherits") == {(engine, "engine.cpp::outer.inner.Parent")}
    assert links(graph, "calls") == {("src/engine.c::run", "src/engine.c::calculate"),
                                     (f"{engine}.tick", "engine.cpp::outer.inner.produce")}


def test_python_calls_respect_receivers_and_prefer_local_functions(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/helpers.py",
          "def shared(): pass\ndef unique(): pass\ndef dotted(): pass\n"
          "class Remote:\n    def hidden(self): pass\n"
          "def outer():\n    def nested(): pass\n")
    write(tmp_path, "pkg/other.py",
          "def shared(): pass\ndef ambiguous(): pass\n"
          "class Other:\n    def run(self): pass\n    def inherited(self): pass\n")
    write(tmp_path, "pkg/extra.py", "def ambiguous(): pass\n")
    write(tmp_path, "pkg/worker.py",
          "import pkg.helpers\n"
          "import pkg.other as other\n"
          "from . import helpers as tools\n"
          "from .helpers import shared as imported_function\n"
          "import external as external_module\n"
          "def shared(): pass\n"
          "def nested(): pass\n"
          "def dispatch(args):\n"
          "    args.run(args); run(); args.unique(); shared(); unique(); ambiguous()\n"
          "    pkg.helpers.dotted(); tools.shared(); other.shared(); tools.hidden(); tools.nested()\n"
          "    imported_function.unique(); external_module.unique(); Worker()\n"
          "    tools.shared()\n"
          "class Base:\n"
          "    def run(self): pass\n"
          "    def inherited(self): pass\n"
          "class Worker(Base):\n"
          "    def run(self): pass\n"
          "    def work(self): self.run(); self.inherited(); self.work()\n"
          "    @classmethod\n"
          "    def build(cls): cls.run(); cls.inherited()\n")
    worker = "pkg/worker.py::Worker"
    dispatch = "pkg/worker.py::dispatch"
    assert links(build_graph(tmp_path), "calls") == {
        (dispatch, "pkg/worker.py::shared"),
        (dispatch, "pkg/helpers.py::unique"),
        (dispatch, "pkg/helpers.py::dotted"),
        (dispatch, "pkg/helpers.py::shared"),
        (dispatch, "pkg/other.py::shared"),
        (f"{worker}.work", f"{worker}.run"),
        (f"{worker}.work", "pkg/worker.py::Base.inherited"),
        (f"{worker}.build", f"{worker}.run"),
        (f"{worker}.build", "pkg/worker.py::Base.inherited"),
    }


def test_cpp_calls_respect_same_class_and_resolved_bases(tmp_path):
    write(tmp_path, "device.hpp",
          "struct Base { void inherited() {} void select() {} };\n"
          "struct Device : Base {\n"
          "    Device() {}\n"
          "    void select() {}\n"
          "    void action() {}\n"
          "    void explicit_call() {}\n"
          "    void overloaded();\n"
          "    void overloaded(int value);\n"
          "    void run(Device* peer);\n"
          "};\n"
          "struct Other { void action() {} void inherited() {} };\n")
    write(tmp_path, "device.cpp",
          '#include "device.hpp"\n'
          "void action() {}\n"
          "void fallback() {}\n"
          "void overloaded() {}\n"
          "void Device::run(Device* peer) {\n"
          "    this->explicit_call(); action(); select(); inherited();\n"
          "    fallback(); peer->action(); peer->fallback(); this->fallback(); overloaded();\n"
          "    Device(); run(peer);\n"
          "}\n"
          "void standalone(Device* peer) { peer->action(); action(); }\n")
    run = "device.cpp::Device.run"
    assert links(build_graph(tmp_path), "calls") == {
        (run, "device.hpp::Device.action"),
        (run, "device.hpp::Device.explicit_call"),
        (run, "device.hpp::Device.select"),
        (run, "device.hpp::Base.inherited"),
        (run, "device.cpp::fallback"),
        ("device.cpp::standalone", "device.cpp::action"),
    }


def test_cli_describe_rescan_todo_and_show(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = "def parse():\n    return 1\n\ndef unchanged(): pass\n"
    write(tmp_path, "code.py", source)
    write(tmp_path, "long.txt", "line\n" * 401)
    assert main(["scan"]) == 0
    assert "Descriptions: missing=5, stale=0, optional=0" in capsys.readouterr().out
    graph = load_graph(Path("."))
    original_hash = index(graph)["code.py::parse"]["hash"]
    monkeypatch.setattr(sys, "stdin", StringIO("Parse a value.\n"))
    assert main(["describe", "code.py::parse", "--repo", str(tmp_path), "-"]) == 0
    assert main(["describe", "code.py::unchanged", "Unchanged."]) == 0
    assert main(["describe", ".", "Root description."]) == 0
    assert main(["todo", "--limit", "1"]) == 0
    assert capsys.readouterr().out == "code.py\tfile\tmissing\n"

    write(tmp_path, "code.py", source.replace("1", "2"))
    assert main(["scan", str(tmp_path)]) == 0
    assert "Descriptions: missing=2, stale=1, optional=0" in capsys.readouterr().out
    graph = load_graph(tmp_path)
    changed = index(graph)["code.py::parse"]
    assert changed["description"] == "Parse a value.\n"
    assert changed["described_hash"] == original_hash != changed["hash"]

    assert main(["todo", "--repo", str(tmp_path), "--json"]) == 0
    pending = json.loads(capsys.readouterr().out)
    assert [node["id"] for node in pending] == ["code.py::parse", "code.py", "long.txt"]
    assert pending[0]["status"] == "stale"
    assert main(["show", "code.py", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["source"]["text"] == source.replace("1", "2")
    assert shown["children"][0]["description"] == "Parse a value.\n"
    assert main(["show", "long.txt"]) == 0
    output = capsys.readouterr().out
    assert output.count("line\n") == 400
    assert "Showing lines 1–400 of 401." in output


def test_concurrent_graph_updates_keep_each_description(tmp_path):
    names = [f"worker_{index}" for index in range(12)]
    write(tmp_path, "workers.py", "".join(f"def {name}(): pass\n" for name in names))
    scan(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rescan = pool.submit(scan, tmp_path)
        updates = [pool.submit(describe, tmp_path, f"workers.py::{name}", name) for name in names]
        for update in [rescan, *updates]:
            update.result()
    nodes = index(load_graph(tmp_path))
    assert [nodes[f"workers.py::{name}"]["description"] for name in names] == names

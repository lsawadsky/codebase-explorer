from http.client import HTTPConnection, HTTPResponse
from io import BytesIO
import json
from threading import Thread
from urllib.parse import urlencode

import pytest

from codemap.cli import main
from codemap.graph import load_graph, scan
from codemap import server
from codemap.store import store_dir
from codemap.tours import TOURS_PATH, save_tour


class MemoryConnection:
    """The socket interface used by the HTTP handler and response parser."""

    def __init__(self, incoming=b""):
        self.incoming = incoming
        self.sent = bytearray()

    def makefile(self, mode, buffering=None):
        return BytesIO(self.incoming)

    def sendall(self, data):
        self.sent.extend(data)


@pytest.fixture(params=["tcp", "memory"])
def request_from_repo(request, tmp_path):
    if request.param == "tcp":
        try:
            httpd = server.make_server(tmp_path, 0)
        except PermissionError:
            pytest.skip("TCP listeners are disabled in this sandbox")
        with httpd:
            worker = Thread(target=httpd.serve_forever)
            worker.start()
            try:
                def get(path):
                    conn = HTTPConnection(*httpd.server_address, timeout=2)
                    try:
                        conn.request("GET", path)
                        with conn.getresponse() as response:
                            return response.status, response.getheader("Content-Type"), response.read()
                    finally:
                        conn.close()

                assert httpd.server_address[0] == "127.0.0.1"
                yield get
            finally:
                httpd.shutdown()
                worker.join()
    else:
        def get(path):
            connection = MemoryConnection(f"GET {path} HTTP/1.0\r\n\r\n".encode("ascii"))
            server._Handler(connection, ("127.0.0.1", 0), None, repo=tmp_path)
            with HTTPResponse(MemoryConnection(connection.sent)) as response:
                response.begin()
                return response.status, response.getheader("Content-Type"), response.read()

        yield get


def test_viewer_and_http_api(tmp_path, monkeypatch, request_from_repo):
    web_root = tmp_path / "viewer"
    monkeypatch.setattr(server, "WEB_ROOT", web_root)
    get = request_from_repo

    code, content_type, body = get("/")
    assert code == 200
    assert content_type.startswith("text/plain")
    assert b"Codemap viewer" in body
    code, content_type, body = get("/api/graph")
    assert code == 404
    assert "error" in json.loads(body)

    web_root.mkdir()
    (web_root / "index.html").write_text("<h1>Test viewer</h1>", encoding="utf-8")
    (web_root / "test.css").write_text("body { color: black; }", encoding="utf-8")
    assert get("/")[2] == b"<h1>Test viewer</h1>"
    assert get("/test.css")[2] == b"body { color: black; }"
    assert get("/not-found.css")[0] == 404

    code_file = tmp_path / "with space.py"
    code_file.write_text("def work():\n    return 1\n\ndef work():\n    return 2\n", encoding="utf-8")
    (tmp_path / ".codemapshallow").write_text("/generated*.py\n")
    (tmp_path / "generated_missing.py").write_text("pass\n")
    generated = tmp_path / "generated_stale.py"
    generated.write_text("version = 1\n")
    repo = ["--repo", str(tmp_path)]
    assert main(["scan", str(tmp_path)]) == 0
    assert main(["describe", ".", "Root.", *repo]) == 0
    assert main(["describe", "with space.py::work#2", "Second definition.", *repo]) == 0
    assert main(["describe", "generated_stale.py", "Generated version.", *repo]) == 0
    generated.write_text("version = 2\n")
    code_file.write_text(code_file.read_text().replace("return 2", "return 3"), encoding="utf-8")
    assert main(["scan", str(tmp_path)]) == 0

    code, content_type, body = get("/api/graph")
    assert code == 200
    assert content_type.startswith("application/json")
    graph = json.loads(body)
    statuses = {node["id"]: node.pop("status") for node in graph["nodes"]}
    assert statuses["."] == "ok"
    assert statuses["with space.py::work"] == "missing"
    assert statuses["with space.py::work#2"] == "stale"
    assert statuses["generated_missing.py"] == "missing"
    assert statuses["generated_stale.py"] == "stale"
    assert graph == load_graph(tmp_path)

    code, _, body = get("/api/source?" + urlencode({"id": "with space.py::work#2"}))
    assert code == 200
    assert json.loads(body) == {
        "id": "with space.py::work#2", "path": "with space.py", "start": 4, "end": 5,
        "language": "python", "text": "def work():\n    return 3\n",
    }
    for url in ("/api/source?id=.", "/api/source?id=unknown"):
        code, _, body = get(url)
        assert code == 404
        assert "error" in json.loads(body)
    assert get("/api/source")[0] == 400


def test_tours_http_api(tmp_path, request_from_repo):
    get = request_from_repo
    work = tmp_path / "work.py"
    work.write_text("def run():\n    return 1\n\ndef finish():\n    return 2\n")
    scan(tmp_path)
    code, content_type, body = get("/api/tours")
    assert code == 200
    assert content_type.startswith("application/json")
    assert json.loads(body) == []

    store = {
        "slug": "work-flow", "title": "Work flow", "summary": "Follow a task.",
        "steps": [
            {"node": ".", "title": "Start", "body": "Find the task."},
            {"node": "work.py::run", "title": "Run", "body": "Run the task.", "lines": [1, 2]},
            {"node": "work.py::finish", "title": "Finish", "body": "Finish the task."},
        ],
    }
    save_tour(tmp_path, store)
    architecture = {**store, "slug": "architecture", "kind": "architecture"}
    architecture["steps"] = [
        {**step, "chapter": chapter}
        for step, chapter in zip(store["steps"], ("Overview", "Runtime", "Runtime"))
    ]
    save_tour(tmp_path, architecture)
    work.write_text("def run():\n    return 3\n")
    scan(tmp_path)

    code, _, body = get("/api/tours")
    assert code == 200
    assert json.loads(body) == [
        {"slug": "architecture", "title": "Work flow", "summary": "Follow a task.",
         "kind": "architecture", "steps": 3, "stale": 1, "missing": 1},
        {"slug": "work-flow", "title": "Work flow", "summary": "Follow a task.", "kind": "guide",
         "steps": 3, "stale": 1, "missing": 1}
    ]
    code, _, body = get("/api/tours/work%2Dflow")
    assert code == 200
    stored = json.loads((store_dir(tmp_path) / TOURS_PATH / "work-flow.json").read_text())
    for step, status in zip(stored["steps"], ("ok", "stale", "missing")):
        step["status"] = status
    assert json.loads(body) == {**stored, "chapters": []}

    code, _, body = get("/api/tours/architecture")
    assert code == 200
    detail = json.loads(body)
    assert detail["kind"] == "architecture"
    assert detail["chapters"] == [
        {"title": "Overview", "start": 1, "count": 1},
        {"title": "Runtime", "start": 2, "count": 2},
    ]
    assert detail["coverage"] == {"covered": 2, "total": 2, "uncovered": []}
    assert [step["status"] for step in detail["steps"]] == ["ok", "stale", "missing"]

    for path in ("/api/tours/unknown", "/api/tours/%2e%2e%2fgraph", "/api/tours/"):
        code, content_type, body = get(path)
        assert code == 404
        assert content_type.startswith("application/json")
        assert "error" in json.loads(body)

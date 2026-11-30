"""Serve the viewer and its read-only API on the local interface."""

from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from codemap.graph import find_node, load_graph, read_source, status
from codemap.store import store_dir
from codemap.tours import list_tours, show_tour


WEB_ROOT = Path(__file__).with_name("web")
TOURS_ENDPOINT = "/api/tours"


class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, repo: Path, data: Path | None = None, **kwargs):
        self.repo = repo
        self.data = data
        super().__init__(*args, directory=str(WEB_ROOT), **kwargs)

    def _respond(self, code: HTTPStatus, content_type: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, body: dict | list, code: HTTPStatus = HTTPStatus.OK):
        self._respond(code, "application/json; charset=utf-8", json.dumps(body).encode("utf-8"))

    def _tours(self, path, graph):
        try:
            if path == TOURS_ENDPOINT:
                result = list_tours(self.repo, graph, data=self.data)
            else:
                slug = unquote(path.removeprefix(TOURS_ENDPOINT + "/"))
                result = show_tour(self.repo, slug, graph, data=self.data)
        except FileNotFoundError as error:
            self._json({"error": str(error)}, HTTPStatus.NOT_FOUND)
        except (OSError, ValueError) as error:
            self._json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        else:
            self._json(result)

    def _api(self, request):
        try:
            graph = load_graph(self.repo, data=self.data)
        except FileNotFoundError:
            self._json({"error": "Graph not found. Run codemap scan first."}, HTTPStatus.NOT_FOUND)
            return
        except (OSError, ValueError) as error:
            self._json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if request.path == "/api/graph":
            for node in graph["nodes"]:
                node["status"] = status(node)
            self._json(graph)
            return

        if request.path != "/api/source":
            self._tours(request.path, graph)
            return

        query = parse_qs(request.query)
        if "id" not in query:
            self._json({"error": "Missing id parameter."}, HTTPStatus.BAD_REQUEST)
            return
        try:
            node = find_node(graph, query["id"][0])
            source = read_source(self.repo, node)
        except (OSError, ValueError) as error:
            self._json({"error": str(error)}, HTTPStatus.NOT_FOUND)
        else:
            self._json(source)

    def do_GET(self):
        request = urlsplit(self.path)
        if (request.path in {"/api/graph", "/api/source", TOURS_ENDPOINT}
                or request.path.startswith(TOURS_ENDPOINT + "/")):
            self._api(request)
        elif request.path == "/" and not (WEB_ROOT / "index.html").is_file():
            self._respond(HTTPStatus.OK, "text/plain; charset=utf-8", b"Codemap viewer is unavailable.\n")
        else:
            super().do_GET()


def make_server(repo: Path, port: int = 8765, *, data: Path | None = None) -> ThreadingHTTPServer:
    handler = partial(_Handler, repo=repo.resolve(), data=store_dir(repo, data=data))
    return ThreadingHTTPServer(("127.0.0.1", port), handler)

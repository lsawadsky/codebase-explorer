# Agent notes for codebase-explorer

- Read DESIGN.md first; the "Contracts" section is binding. Do not change graph.json fields, CLI
  commands, or HTTP endpoints without being asked.
- Python package `codemap/` (Python ≥3.10, stdlib + deps in pyproject.toml only). Viewer is static
  files in `codemap/web/` (plain JS, no build step, no CDN at runtime: vendor any library file).
- Dev setup: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; tests: `.venv/bin/pytest -q`.
- Keep code small and readable; this is also a learning tool, so clear names and docstrings matter.
- Commit your finished work in small logical commits on your branch. Do not push.

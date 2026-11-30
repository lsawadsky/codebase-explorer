---
name: codemap
description: Map a codebase into an explorable, annotated graph with the `codemap` CLI by scanning its structure and writing a short description for every directory, file, class and function. Use when asked to map, annotate, document or "codemap" a repository, to refresh stale codemap descriptions after code changes, or to open the codemap viewer.
---

# Mapping a codebase with codemap

`codemap` extracts a graph of the repo: directories → files → classes/functions, plus import, call and
inheritance links. Your job is to give every node a description that helps a newcomer learn the
codebase. People read these descriptions in a graph viewer, so each one has to make sense on its own.

## Workflow

1. **Scan:** `codemap scan <repo>`. This writes `<repo>/.codemap/graph.json` and keeps existing
   descriptions. Run it again whenever the code has changed.
2. **Get the work list:** `codemap todo --repo <repo>`. It lists nodes that are `missing` or `stale`,
   deepest first: symbols, then files, then dirs. Follow that order. A parent's description should
   summarise its children, so describe the children first.
3. **For each node:** run `codemap show <id> --repo <repo>`. It shows the source, the children with their
   descriptions, and the cross-links. Then write the description:
   `codemap describe <id> --repo <repo> - <<'EOF'` … `EOF` (stdin), or pass a short text inline.
4. **Repeat** until `codemap todo` is empty. For a large repo, work in batches (`--limit 50`). After
   each batch, check `todo` again.
5. **Show it:** `codemap serve --repo <repo>` opens the viewer at http://127.0.0.1:8765.

## What a good description says

Write for someone learning the codebase. Explain purpose and role, not a line-by-line recap.

- **function / method** (1–3 sentences): what it does and returns, important side effects (I/O,
  mutation, raising), and when or why it's called. Mention a notable algorithm or invariant.
- **class / struct / enum** (2–4 sentences): what it represents, what state it holds, its
  main responsibilities and collaborators, and how it is typically used.
- **file** (2–4 sentences): what lives here and why it is its own module, its main entry points, and
  what it depends on or is used by.
- **dir** (2–5 sentences): the subsystem's role in the project, how its children divide the work, and
  where a newcomer should start reading. The root dir describes the whole project: what it is,
  its architecture, and the main flow.

Rules:
- Be specific to this code. Don't write "This function handles data processing." Write
  "Parses a `.ini` file into nested dicts; raises `ConfigError` on duplicate keys."
- Don't repeat the name or the signature. The viewer already shows them.
- Only state what you checked in the source or the child descriptions. If something is unclear,
  say so briefly ("purpose unclear; only called from tests").
- Use plain prose. Inline `code` for identifiers is fine. No headings and no bullet lists.
- Trivial nodes (getters, `__init__.py` re-exports, tiny helpers) get one short sentence.

## Efficiency

- Read a file once (`codemap show <file-id>`), then describe all of its symbols before moving on.
  The todo order already groups them that way.
- For stale nodes, read the old description in `show` and revise it. Don't rewrite from scratch
  if most of it still holds.
- Skip nothing. Generated or vendored files still get one line such as "Generated protobuf
  bindings; do not edit."

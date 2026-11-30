---
name: codemap
description: Map a codebase into an explorable, annotated graph with the `codemap` CLI by scanning its structure and writing short descriptions for the nodes in the work list. Use when asked to map, annotate, document or "codemap" a repository, to refresh stale codemap descriptions after code changes, or to open the codemap viewer.
---

# Mapping a codebase with codemap

`codemap` extracts a graph of the repo: directories → files → classes/functions, plus import, call and
inheritance links. Your job is to describe the nodes in `codemap todo` to help a newcomer learn the
codebase. People read these descriptions in a graph viewer, so each one has to make sense on its own.

## Workflow

**Hard rule.** Never create, edit, or delete files in the codebase being mapped. Use the Codemap CLI
for all map and scope changes.

### Step 0: scope

Run `codemap scan <repo>` and review the largest-subtree hint and directory names in the graph.
Check existing rules with `codemap scope list --repo <repo>`. Use
`codemap scope shallow '/vendor/' --repo <repo>` for clearly vendored, generated or third-party code,
and `codemap scope ignore '/build/' --repo <repo>` for noise such as build outputs. Use the actual
paths or gitignore patterns for the repo and quote them so the shell preserves them. Ask the user
about code with unclear ownership before classifying it. Rescan with `codemap scan <repo>` before
annotating. Scans carry existing descriptions forward and should be repeated after code changes.

### Annotation

1. **Get the work list.** Run `codemap todo --repo <repo>`. By default it groups `missing` and `stale`
   nodes by file, with children before parents. It lists directories after the file groups.
2. **Read each file once.** Run `codemap show <file-id> --repo <repo>`, then use
   `codemap show <file-id> --repo <repo> --lines 401-800` and subsequent ranges if the source is capped.
   Use the source and symbol IDs from `todo` to draft the pending symbol descriptions in order.
   If the file itself is pending, draft its description last so it can summarise its symbols.
3. **Save each file's descriptions together.** Submit one JSON line per pending symbol and include
   the file description in the same batch if needed. For example, for `parser.py`:

   ```sh
   codemap describe --batch --repo path/to/repo <<'EOF'
   {"id":"parser.py::parse","description":"Reads the input and returns a syntax tree."}
   {"id":"parser.py","description":"Defines the parser used by the command-line entry point."}
   EOF
   ```

4. **Describe the directories.** Follow the order from `todo`. Use `codemap show <dir-id> --repo <repo>`
   to read the child descriptions, then run `codemap describe <dir-id> "<text>" --repo <repo>`.
   For a shallow dir, write one description of the subtree's role using its names and known project
   context. Leave its nested dirs and files out of the annotation pass.
5. **Check your work.** Rerun `codemap todo --repo <repo>` until it is empty. Open the viewer with
   `codemap serve --repo <repo>` at http://127.0.0.1:8765.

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

## Writing guided tours

Start when `codemap todo --repo <repo>` is empty. Choose 2–4 tours that fit the codebase and give
each one a clear learning goal. An architecture overview can start at the entry points, visit the
main subsystems, and show how they connect. One or two flow tours can follow a concrete path from
start to finish, such as what happens when a test runs or how a message travels between components.
A tour for common changes can show where to start reading for each kind of change.

- Write 5–15 steps per tour. Use the most specific node that makes each point. Set `lines` to the
  inclusive, file-relative range within the node that shows the relevant code.
- Give each step a short heading and 1–6 sentences explaining why it matters and how it connects to
  the previous step. The viewer already shows the node's description, so use the body to explain
  what this step contributes to the tour.
- Read the source with `codemap show <node-id> --repo <repo>`. Use `--json` to inspect the
  `calls` and `imports` edges and verify each transition you claim in a flow tour against the
  actual code.

Save one JSON object per tour with `codemap tour save`. Adapt the IDs and ranges to the scanned
repo. The example below shows the first step of a tour.

```sh
codemap tour save --repo path/to/repo <<'EOF'
{
  "slug": "request-flow",
  "title": "Follow a request",
  "summary": "For newcomers tracing how an incoming request reaches its handler.",
  "steps": [
    {
      "node": "entry.py::receive",
      "title": "Read the request",
      "body": "Start here to see which request fields the entry point passes to the router.",
      "lines": [12, 16]
    }
  ]
}
EOF
```

Check the result with `codemap tour list --repo <repo>`. After code changes, rescan and use
`codemap tour show <slug> --repo <repo>` to inspect stale or missing steps. Recheck the source,
update their targets, line ranges and explanations as needed, then save and check the list again.

## Efficiency

- For stale nodes, revise the old description. `show` lists descriptions for immediate children.
  Look up nested symbol descriptions by ID in the store's `graph.json` if needed.
  Find the store with `codemap where --repo <repo>`.

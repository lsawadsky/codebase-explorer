# Design

## Decisions (2026-11-30)

| Topic | Decision |
|---|---|
| Viewer | Own local web viewer, served by `codemap serve` |
| Languages | Python and C/C++ first, parsed with tree-sitter; adding a language = adding a query file |
| Edges | Containment tree is the backbone; cross-links (imports, calls, inheritance) are toggleable layers |
| Descriptions | The CLI extracts structure; an agent, guided by the bundled skill, writes descriptions through the CLI |

## Components

1. **Extractor** (`codemap scan <repo>`): walks the repo (respecting `.gitignore`), parses supported files with tree-sitter, and writes `.codemap/graph.json` in the target repo.
2. **Annotation CLI**: `codemap todo` lists nodes whose description is missing or stale; `codemap show <id>` prints a node with its source; `codemap describe <id> "<text>"` stores a description.
3. **Viewer** (`codemap serve`): a static web page with a force-directed graph, search, layer toggles, and a side panel showing the selected node's description and source.
4. **Skill** (`skill/SKILL.md`): tells an agent how to map a codebase. It works bottom-up (symbols → files → dirs) so each parent's description can summarise its children's.

## Graph model

Node:
```json
{
  "id": "src/parser.py::Parser.parse",
  "kind": "dir | file | class | struct | function | method | ...",
  "name": "parse",
  "path": "src/parser.py",
  "span": [12, 40],
  "parent": "src/parser.py::Parser",
  "hash": "<hash of the node's source text>",
  "description": "…",
  "described_hash": "<hash when the description was written>"
}
```
A description is **stale** when `hash != described_hash`. Re-running `scan` keeps the existing descriptions and flags only the changed nodes.

Edge: `{ "source", "target", "kind": "contains | imports | calls | inherits" }`. `contains` edges form the tree. Cross-link edges are best-effort: they are resolved by name within the repo, and unresolved ones are dropped.

## Open for later

- Learning features: personal notes per node, guided tours, quizzes.
- More languages.
- Obsidian vault export.

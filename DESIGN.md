# Design

## Decisions (2026-11-30)

| Topic | Decision |
|---|---|
| Viewer | Own local web viewer, served by `codemap serve` |
| Languages | Python and C/C++ first, parsed with tree-sitter; adding a language = adding a query file |
| Edges | Containment tree is the backbone; cross-links (imports, calls, inheritance) are toggleable layers |
| Descriptions | The CLI extracts structure; an agent, guided by the bundled skill, writes descriptions through the CLI |

## Components

1. **Extractor** (`codemap scan <repo>`) walks the repo using `.gitignore` and the ignore scope, parses supported files with tree-sitter at the depth selected by the shallow scope, and writes `graph.json` in the map store.
2. **Annotation CLI**: `codemap todo` lists nodes whose description is missing or stale, and `codemap todo --all` includes nodes with current descriptions. `codemap show <id>` prints a node with its source. `codemap describe <id> "<text>"` stores a description.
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
  "shallow": null,
  "description": "…",
  "described_hash": "<hash when the description was written>"
}
```
A description is **stale** when `hash != described_hash`. Re-running `scan` keeps the existing descriptions and flags only the changed nodes.

Edge: `{ "source", "target", "kind": "contains | imports | calls | inherits" }`. `contains` edges form the tree. Cross-link edges are best-effort: they are resolved by name within the repo, and unresolved ones are dropped.

## Contracts (binding)

### Map store

All commands use the same store for a repository. Codemap resolves the repository's absolute path, following symlinks, and selects the store in this order.

1. `--data DIR`, which can appear before or after a subcommand, then the `CODEMAP_DATA` environment variable. Each sets the full store path.
2. A preexisting `<repo>/.codemap/` directory, which opts the repository into storing its map locally.
3. `${XDG_DATA_HOME:-~/.local/share}/codemap/<repo basename>-<hash>/`, where `<hash>` is the first ten hex characters of the SHA-1 of the resolved absolute repository path.

The store holds `graph.json`, `graph.lock`, `tours/`, optional `shallow` and `ignore` files, and a `repo.txt` that records the absolute repository path. Store writes within the mapped tree are confined to the preexisting, non-symlink `.codemap/` directory. All other repository access is read-only.

### `graph.json`
```json
{
  "version": 1,
  "root_name": "<basename of the scanned repo>",
  "scanned_at": "<ISO-8601>",
  "nodes": [ <Node> ],
  "edges": [ <Edge> ]
}
```
Node fields (all present; use null when not applicable):
- `id` (string): dir = repo-relative POSIX path, with `"."` for the root; file = repo-relative path; symbol = `"<file path>::<Qualified.Name>"` (nested names joined with `.`, e.g. `a.py::Parser.parse`, `x.cpp::ns.Widget.draw`). For C/C++ overloads or duplicate names, append `#2`, `#3`, … in source order.
- `kind`: one of `dir, file, namespace, class, struct, enum, function, method`
- `name`: short display name. `path`: repo-relative file or dir path.
- `language`: `"python" | "c" | "cpp" | null` (files and symbols).
- `span`: `[start_line, end_line]`, 1-based and inclusive; null for dirs.
- `parent`: id of the containing node; null only for the root.
- `hash`: sha1 hex. For files/symbols, it hashes the source text of the span. For dirs, it hashes the sorted child ids. The root is covered too.
- `description`, `described_hash`: strings or null. `scan` carries both over from the previous graph.json for ids that still exist.
- `signature`: one-line declaration text, e.g. `def parse(self, text: str) -> Tree`, or null.
- `shallow`: boolean for files and dirs, null for symbols. A file is shallow when matched by the shallow scope. A dir is shallow when it has at least one scanned file and all its descendant files are shallow.

Edge: `{"source": id, "target": id, "kind": "contains" | "imports" | "calls" | "inherits"}`.
- `contains`: parent → child, for every node except the root.
- `imports`: file → file. Python `import`/`from` statements resolved to a file in the repo (module or package `__init__.py`); C/C++ `#include "..."` resolved relative to the including file, then the repo root.
- `inherits`: class → class (Python bases; C++ base clauses). It is resolved by simple name only when that name is unique among class/struct nodes.
- `calls`: function/method → function/method. Bare calls match a unique non-method function by simple name, preferring the caller's file. Python `self.foo()` and `cls.foo()`, and C++ `this->foo()` and bare calls in methods, look for a unique method on the same class or its resolved bases first. Bare C++ calls can fall back to non-method functions when no member matches. Other receivers must name an imported repo module with a unique top-level function of that name. Constructors, ambiguous targets, and self-loops are omitted, with one edge per pair.

The scope is the union of the matches from the repo-root `.codemapignore` and `.codemapshallow` and the store's `ignore` and `shallow`. All four files use gitignore syntax with paths relative to the repo root. Each `!` exception applies within its own file. Ignore scope prunes matching paths independently of `.gitignore` (including nested `.gitignore` files). As with `.gitignore`, to reinclude a descendant, its parent directory must be traversable. `.git`, `.codemap/`, and common vendored dirs (`node_modules`, `.venv`, `venv`, `__pycache__`) are also skipped. Dirs that contain no scanned files are dropped, except for the root.

Shallow matching applies to each surviving file. Shallow files retain their nodes and resolved import edges in both directions. Symbol extraction and call and inheritance links use the retained symbols, so calls and inherits into shallow files are omitted. Unsupported files still become file nodes with `language: null` and no symbols.

### CLI (`codemap`)
- `codemap scan [REPO=.]` writes `graph.json` in the store and prints counts for nodes by kind, edges by kind, and descriptions as `Descriptions: missing=N, stale=N, optional=N`. The missing and stale counts match the untruncated `todo` list. The optional count includes all shallow nodes excluded by the shallow eligibility rule, regardless of their description status. It also prints up to ten non-root dirs ranked by descendant node count, breaking ties by path. A dir is omitted when one immediate child dir's subtree (including that child dir) accounts for at least 90% of its descendants.
- `codemap where [--repo .]` prints the absolute store path and leaves the filesystem unchanged.
- `codemap scope shallow|ignore PATTERN... [--repo .]` appends patterns to the corresponding store file, skipping duplicates in that file and preserving order.
- `codemap scope list [--repo .]` prints scope rules as `kind<TAB>file<TAB>pattern`, including negations and their originating files.
- `codemap todo [--repo .] [--all] [--limit N] [--json] [--by-file | --by-depth]` lists nodes needing a description (`description` is null or `hash != described_hash`). `--all` also lists nodes with current descriptions. Among shallow nodes, only the topmost shallow dirs are eligible. Their descendants and individually matched shallow files are omitted, and `describe` still accepts their IDs. The default `--by-file` groups each file's symbols before its file node and puts children before parents. It orders files by directory depth, deepest first, then lists directories deepest first. `--by-depth` lists all symbols, then all files, then all directories, each group deepest first. Both modes break depth ties by ID (by file ID when ordering file groups). `--limit` applies after sorting. Text output uses `id<TAB>kind<TAB>status`, and `--json` emits an array of objects with those three fields in the same order. Status is `missing`, `stale`, or `ok` (`ok` appears only with `--all`).
- `codemap show ID [--repo .] [--json] [--lines A-B]` prints the node's fields, its source text, its children with their descriptions, and its cross-link edges in and out. Without `--lines`, file source is capped at 400 lines and includes a note with the next range. `--lines` uses inclusive, positive, file-relative line numbers in both output formats and shows the part of the range within the node's source span, with no 400-line cap. A range that misses the span or asks for directory source is an error.
- `codemap describe ID TEXT [--repo .]`: sets `description = TEXT` and `described_hash = hash`. `TEXT` may be `-` to read from stdin.
- `codemap describe --batch [--repo .]` reads one JSON object per nonblank stdin line, each with string `id` and `description` fields. The last description for a repeated ID wins. Malformed input fails before any update. The command applies all known IDs in one locked load and save, reports unknown IDs to stderr, and exits nonzero if any ID was unknown. A batch without known IDs needs no save.
- `codemap serve [--repo .] [--port 8765] [--no-open]`: binds 127.0.0.1 and serves the viewer.

### HTTP API (served by `codemap serve`)
- `GET /` plus static files from `codemap/web/`.
- `GET /api/graph`: the graph.json content, with every node gaining `"status": "ok" | "missing" | "stale"`.
- `GET /api/source?id=<url-encoded id>`: returns `{"id", "path", "start", "end", "language", "text"}`. For dirs, it returns 404 JSON `{"error": ...}`.

### Guided tours
A tour is an ordered walk through the graph that teaches one thing, such as "architecture overview" or
"how a request flows from X to Y". An agent writes it after the descriptions exist. Tours live in
`tours/<slug>.json` in the store, where slug matches `[a-z0-9][a-z0-9-]*`:
```json
{
  "slug": "architecture",
  "title": "Architecture overview",
  "summary": "One paragraph: what you'll understand after this tour and who it's for.",
  "created_at": "<ISO-8601>", "updated_at": "<ISO-8601>",
  "steps": [
    {
      "node": "<node id>",
      "title": "Short step heading",
      "body": "1-6 sentences of plain prose (inline `code` allowed) on why this node matters here and how it connects to the previous step.",
      "lines": [12, 30],
      "hash": "<the node's hash when the step was saved>"
    }
  ]
}
```
- `lines` is optional, null or `[start, end]`: file-relative, 1-based, inclusive, and within the node's span. It marks the part of the source the step is about.
- Step status: `ok`; `stale` when the node's current hash differs from the step's `hash`; `missing` when the node id no longer exists.
- CLI:
  - `codemap tour list [--repo .] [--json]`: one line per tour with slug, title, step count, and counts of stale and missing steps.
  - `codemap tour show SLUG [--repo .] [--json]`: the tour, with each step's status and the node's current description.
  - `codemap tour save [--repo .]`: reads one tour JSON object on stdin. It validates the slug, that steps are non-empty, that every node id exists and every `lines` range is valid, then stamps each step's `hash` and `created_at`/`updated_at` (keeping `created_at` when overwriting). Invalid input exits 1 with every problem listed, and nothing is written.
  - `codemap tour rm SLUG [--repo .]`
  - `codemap scan` adds one line `Tours: N (S stale steps, M missing steps)` when tours exist.
- HTTP:
  - `GET /api/tours`: `[{"slug", "title", "summary", "steps": <count>, "stale": n, "missing": n}]`
  - `GET /api/tours/<slug>`: the tour, with every step gaining `"status"`. An unknown slug returns 404 JSON.
- Viewer: a "Tours" menu, then tour mode. Each step expands the node's ancestors, selects and centres the node, and shows "step k/n", the title, the body and a stale/missing note. The source view highlights and scrolls to `lines`. Prev/next buttons and ←/→ keys move between steps, and Esc leaves the tour. Deep link: `#tour=<slug>&step=<k>` (k is 1-based).

#### Architecture tours (chapters, coverage, trail)
An architecture tour is the one tour that walks the *whole* system top-down, so a newcomer leaves with a
picture of how everything fits together.
- Tour field `kind`: `"architecture" | "flow" | "guide"`. It is optional and defaults to `"guide"`. A repo should have at most one architecture tour; `tour save` warns when there are more.
- Step field `chapter` (optional string): consecutive steps with the same chapter form a chapter, and chapters are ordered by first appearance. Architecture tours must give every step a chapter.
- Coverage (architecture tours): the *coverable* nodes are every non-shallow dir, plus every non-shallow file that has symbols or is a top-level doc/config file directly in a dir the tour visits. A dir is covered only if a step targets it. A file is covered if a step targets it or one of its symbols.
  - `codemap tour coverage SLUG [--repo] [--json]` prints `covered/total (pct)` and lists uncovered ids, dirs first.
  - `tour save` prints the coverage line for architecture tours. Low coverage is a warning, not an error.
- `tour list` shows each tour's kind. `GET /api/tours` items gain `kind`. `GET /api/tours/<slug>` gains `chapters: [{"title", "start": <1-based step>, "count"}]` and, for architecture tours, `coverage: {"covered", "total", "uncovered": [ids]}`.
- Viewer:
  - The Tours menu lists architecture tours first, with an "Architecture" label.
  - The tour card shows the chapter title and "Chapter i of m". A contents list lets you jump to any chapter.
  - **Trail:** nodes visited so far in the current tour get a highlight ring, and their ancestors stay expanded, so the graph grows as you go. A path line connects consecutive steps' nodes.
  - On the last step, a "See the whole picture" action expands every node the tour visited, fits the view, and keeps the trail visible.

## Open for later

- Learning features: personal notes per node, quizzes.
- More languages.
- Obsidian vault export.

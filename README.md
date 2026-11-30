# codebase-explorer

A tool for learning and exploring codebases by viewing them as a graph, in the spirit of Obsidian's graph view.

## Idea

- **Shape:** the directory tree is the backbone. Directory nodes link to their children; file nodes link to the symbols they define (classes, functions, and so on).
- **Descriptions:** every node carries a short description of what it is, stores, or does. An agent writes these.
- **Agent skill:** the project ships with a skill that an agent uses to map a codebase and fill in the descriptions.

Status: working prototype. Languages: Python, C, C++.

## Usage

```sh
pip install -e .                   # from a clone of this repo
codemap scan path/to/repo          # extract the graph into the map store
codemap where --repo path/to/repo  # print the map store path
codemap todo --repo path/to/repo   # nodes still needing a description, grouped by file
codemap show ID --repo path/to/repo
codemap describe ID "text" --repo path/to/repo
codemap serve --repo path/to/repo  # open the viewer at http://127.0.0.1:8765
codemap tour list --repo path/to/repo   # guided tours written by the agent
```

**Guided tours** are ordered walks through the graph, such as an architecture overview or one request
traced end to end. The agent writes them after the descriptions, following the skill. In the viewer,
open one from the **Tours** menu and step through it with ←/→. Each step selects a node and highlights
the lines it's about. Tours are saved in the map store's `tours/` directory. A scan flags steps whose code has changed.

**Storage.** By default Codemap keeps data under `${XDG_DATA_HOME:-~/.local/share}/codemap/`, using
the repository name and the first ten characters of the SHA-1 of its absolute path. Each store has
a `repo.txt` identifying the repository. A preexisting `.codemap/` directory opts the repository
into storing its map there. Set `CODEMAP_DATA` or pass `--data DIR` before or after any subcommand
to select a store explicitly. The command-line option takes precedence. Within the mapped repo,
store writes are confined to a preexisting `.codemap/` directory.

**Scoping.** Use `shallow` for vendored or generated code whose files should stay in the graph
without their functions or classes. Use `ignore` for paths to omit entirely.

```sh
codemap scope shallow '/vendor/' --repo path/to/repo
codemap scope ignore '/build/' '*.map' --repo path/to/repo
codemap scope list --repo path/to/repo
```

Personal scope patterns live in the store. Codemap also reads any team rules in the repo-root
`.codemapshallow` and `.codemapignore`. All scope files use gitignore syntax relative to the repo root.

An agent writes the descriptions. To install the skill, copy `skill/` to
`~/.claude/skills/codemap/`, then ask your agent to "codemap this repo". Files in languages without
a parser still appear in the graph, but without symbols.

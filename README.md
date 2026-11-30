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
codemap scan path/to/repo          # extract the graph into path/to/repo/.codemap/graph.json
codemap todo --repo path/to/repo   # nodes still needing a description, grouped by file
codemap show ID --repo path/to/repo
codemap describe ID "text" --repo path/to/repo
codemap serve --repo path/to/repo  # open the viewer at http://127.0.0.1:8765
codemap tour list --repo path/to/repo   # guided tours written by the agent
```

**Guided tours** are ordered walks through the graph, such as an architecture overview or one request
traced end to end. The agent writes them after the descriptions, following the skill. In the viewer,
open one from the **Tours** menu and step through it with ←/→. Each step selects a node and highlights
the lines it's about. Tours are saved in `.codemap/tours/`, and `scan` flags steps whose code has changed.

**Scoping:** list vendored or generated code in `.codemapshallow` to keep its files without their
functions and classes, so the whole folder needs one description. List noise in `.codemapignore` to drop it.

An agent writes the descriptions. To install the skill, copy `skill/` to
`~/.claude/skills/codemap/`, then ask your agent to "codemap this repo". Files in languages without
a parser still appear in the graph, but without symbols.

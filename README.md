# codebase-explorer

A tool for learning and exploring codebases by viewing them as a graph, in the spirit of Obsidian's graph view.

## Idea

- **Shape:** the directory tree is the backbone. Directory nodes link to their children; file nodes link to the symbols they define (classes, functions, and so on).
- **Descriptions:** every node carries a short description of what it is, stores, or does. An agent writes these.
- **Agent skill:** the project ships with a skill that an agent uses to map a codebase and fill in the descriptions.

Status: early design.

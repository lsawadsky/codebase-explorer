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

**Audience:** a capable programmer who is new to this codebase *and* may not know its libraries,
frameworks, tools, protocols or domain. Never assume they know how a dependency works. The goal is that
someone could read the map from the root down and actually understand the system, without looking
things up.

**Explain, don't label.**
- The first time a description relies on an outside concept (a library, framework feature, tool,
  protocol, hardware term or domain idea), say in plain words what it is and what it does *here*.
  Examples:
  - Not "pytest fixture", but "a pytest fixture (a function pytest runs automatically to prepare
    something a test asks for by naming it as a parameter)".
  - Not "sends a CAN frame", but "sends a CAN frame (a short message on the CAN bus, the shared
    two-wire network the boards use to talk to each other)".
- Spell out acronyms on first use in each description: "ADC (analog-to-digital converter)". Each
  description is read on its own, so don't rely on another node having explained a term.
- Explain *why* as well as *what*: the problem the code solves, why it is built this way, and what
  would break without it.
- Describe the mechanism concretely. Say what goes in, what comes out, what changes, and in what
  order. Don't hide it behind words like "handles", "manages", "processes" or "orchestrates".
- Prefer plain words over jargon even for programming terms ("runs once before each test" over
  "per-test setup hook").

Length is fine: clarity beats brevity.
- **function / method** (2–5 sentences): what it does step by step at a high level, its inputs and
  return value, side effects (files, network, hardware, global state, raised errors), and who calls
  it and why.
- **class / struct / enum** (3–6 sentences): what real-world thing or concept it represents, the
  state it holds, its main operations, how it is created and used, and the outside concepts needed
  to understand it.
- **file** (3–6 sentences): why this module exists, what it contains, how it fits with its
  neighbours, and any background a newcomer needs before reading it.
- **dir** (4–8 sentences): the subsystem's job in plain terms, the background concepts it relies on
  (briefly explained), how its children divide the work, and a suggested reading order.
- **root dir** (one or two short paragraphs): what the project is and the problem it solves, the
  main technologies it uses with a one-line explanation of each, the architecture, the main flow,
  and where to start reading.

Rules:
- Be specific to this code. Don't write "This function handles data processing." Write
  "Reads a `.ini` config file into nested dictionaries (one per section) and raises `ConfigError`
  if a key appears twice, so typos in config files fail loudly instead of silently overriding."
- Don't repeat the name or the signature. The viewer already shows them.
- Only state what you checked in the source, its dependencies' usage in the source, or the child
  descriptions. If something is unclear, say so ("purpose unclear; only called from tests").
- Use plain prose. Inline `code` for identifiers is fine. No headings and no bullet lists.
- Truly trivial nodes (simple getters, `__init__.py` re-exports) may be one or two sentences, but
  still explain any concept they depend on.

## Writing guided tours

Start when `codemap todo --repo <repo>` is empty. Write the architecture tour first, then choose
additional tours with a clear learning goal. A `flow` tour follows a concrete path from start to
finish, such as a test run or a message moving between components. A `guide` can show where to
start reading for a common change. Follow the same audience rules as descriptions. Explain outside
concepts in plain words the first time the tour uses them.

- Write 5–15 steps per flow or guide. Use the most specific node that makes each point. Set `lines` to the
  inclusive, file-relative range within the node that shows the relevant code.
- Give each step a short heading and 1–6 sentences explaining why it matters and how it connects to
  the previous step. The viewer already shows the node's description, so use the body to explain
  what this step contributes to the tour.
- Read the source with `codemap show <node-id> --repo <repo>`. Use `--json` to inspect the
  `calls` and `imports` edges and verify each transition you claim against the
  actual code.

### The architecture tour

Give every mapped codebase exactly one tour with `kind: "architecture"`. It is the main way a
newcomer builds a picture of the whole system. Write it first. Give every step a `chapter` title
and keep each chapter's steps together.

1. Start with **The big picture**. Visit the root, say what the system does, and explain each of
   its main technologies in plain words.
2. Give each major subsystem a chapter. Teach them in the order a newcomer needs them, usually
   from the entry point inward along real imports and calls. Visit the subsystem's directory,
   then its key files and classes or functions. End the chapter by citing the real call or
   import that hands work to the next subsystem.
3. End with **Putting it together**. Retrace one end-to-end flow across the subsystems in a few
   steps so the reader can put the pieces in order.

Scale the tour to the codebase, roughly 15–60 steps. Visit every directory. Name minor files in
the directory step to explain where they fit, and visit files or their symbols to count them
toward coverage. Aim for full coverage. Run `codemap tour coverage <slug> --repo <repo>` and use
the uncovered IDs to bring coverage to at least 90%. Use step bodies to connect the nodes by
explaining where inputs come from and what receives the outputs. Leave each node's standalone
explanation in its description.

Save one JSON object per tour with `codemap tour save`. Adapt the IDs and ranges to the scanned
repo. The example below shows the first step of a tour.

```sh
codemap tour save --repo path/to/repo <<'EOF'
{
  "slug": "request-flow",
  "kind": "flow",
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

- To rewrite everything to a new standard, use `todo --all`.
- For stale nodes, revise the old description. `show` lists descriptions for immediate children.
  Look up nested symbol descriptions by ID in the store's `graph.json` if needed.
  Find the store with `codemap where --repo <repo>`.

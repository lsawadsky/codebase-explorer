"use strict";

/**
 * codemap web viewer
 *
 * Interactive Obsidian-like force-directed graph served by Codemap.
 * Fetches `/api/graph` (falling back to `./sample-graph.json` when served
 * standalone) and `/api/source?id=...` when a non-directory node is selected.
 */

const KIND_ORDER = [
  "dir",
  "file",
  "namespace",
  "class",
  "struct",
  "enum",
  "function",
  "method",
];

const KIND_BASE_RADIUS = {
  dir: 7.5,
  file: 5.8,
  namespace: 5.4,
  class: 5.2,
  struct: 5.0,
  enum: 4.3,
  function: 4.3,
  method: 3.8,
};

const PALETTES = {
  light: {
    canvasBg: "#f7f8fa",
    labelText: "#1c222e",
    labelHalo: "rgba(247, 248, 250, 0.92)",
    ringSelect: "#1c222e",
    ringHover: "#4c6ef5",
    ringTrail: "rgba(76, 110, 245, 0.52)",
    ringTrailHalo: "rgba(76, 110, 245, 0.13)",
    trailPath: "rgba(76, 110, 245, 0.28)",
    ringCollapsed: "rgba(30, 41, 59, 0.45)",
    ringMissing: "#dc2626",
    ringStale: "#d97706",
    dimNodeAlpha: 0.16,
    dimEdgeAlpha: 0.07,
    kinds: {
      dir: "#4c6ef5",
      file: "#0ca678",
      namespace: "#7950f2",
      class: "#e67700",
      struct: "#d9480f",
      enum: "#c2255c",
      function: "#1098ad",
      method: "#5c7cfa",
    },
    edges: {
      contains: "rgba(100, 116, 139, 0.36)",
      containsHi: "rgba(51, 65, 85, 0.85)",
      imports: "rgba(59, 130, 246, 0.65)",
      importsHi: "#2563eb",
      calls: "rgba(217, 119, 6, 0.68)",
      callsHi: "#b45309",
      inherits: "rgba(139, 92, 246, 0.72)",
      inheritsHi: "#7c3aed",
    },
  },
  dark: {
    canvasBg: "#13151a",
    labelText: "#e5e9f0",
    labelHalo: "rgba(19, 21, 26, 0.9)",
    ringSelect: "#f8fafc",
    ringHover: "#748ffc",
    ringTrail: "rgba(116, 143, 252, 0.58)",
    ringTrailHalo: "rgba(116, 143, 252, 0.16)",
    trailPath: "rgba(116, 143, 252, 0.34)",
    ringCollapsed: "rgba(203, 213, 225, 0.48)",
    ringMissing: "#f87171",
    ringStale: "#fbbf24",
    dimNodeAlpha: 0.14,
    dimEdgeAlpha: 0.06,
    kinds: {
      dir: "#748ffc",
      file: "#38d9a9",
      namespace: "#b197fc",
      class: "#ffa94d",
      struct: "#ff8787",
      enum: "#f06595",
      function: "#3bc9db",
      method: "#91a7ff",
    },
    edges: {
      contains: "rgba(148, 163, 184, 0.28)",
      containsHi: "rgba(226, 232, 240, 0.82)",
      imports: "rgba(96, 165, 250, 0.66)",
      importsHi: "#93c5fd",
      calls: "rgba(251, 191, 36, 0.68)",
      callsHi: "#fde68a",
      inherits: "rgba(167, 139, 250, 0.72)",
      inheritsHi: "#c4b5fd",
    },
  },
};

const EDGE_DASH = {
  contains: null,
  imports: [5, 4],
  calls: [2, 3],
  inherits: [9, 3],
};

const state = {
  raw: null,
  isSampleMode: false,
  nodeById: new Map(),
  childrenById: new Map(),
  crossLinksOut: new Map(),
  crossLinksIn: new Map(),
  expandedIds: new Set(),
  visibleNodeIds: new Set(),
  visibleNeighbors: new Map(),
  activeLayers: {
    imports: true,
    calls: true,
    inherits: true,
  },
  selectedId: null,
  hoveredId: null,
  sourceRequestSeq: 0,
  searchMatches: [],
  searchActiveIndex: -1,
  theme: "light",
  graph: null,
  didInitialFit: false,
  pendingInitialFocusId: null,
  tours: [],
  sampleToursBySlug: new Map(),
  isSampleTours: false,
  activeTour: null,
  tourStepIndex: 0,
  tourRequestSeq: 0,
  tourTrailIds: new Set(),
  tourTrailSteps: [],
  tourContentsOpen: false,
  highlightLines: null,
};

// ── DOM References ───────────────────────────────────────────────────────

const dom = {
  repoTitle: document.getElementById("repo-title"),
  sampleBadge: document.getElementById("sample-badge"),
  searchInput: document.getElementById("search-input"),
  searchResults: document.getElementById("search-results"),
  toggleImports: document.getElementById("toggle-imports"),
  toggleCalls: document.getElementById("toggle-calls"),
  toggleInherits: document.getElementById("toggle-inherits"),
  countImports: document.getElementById("count-imports"),
  countCalls: document.getElementById("count-calls"),
  countInherits: document.getElementById("count-inherits"),
  btnFit: document.getElementById("btn-fit"),
  btnResetDepth: document.getElementById("btn-reset-depth"),
  btnExpandAll: document.getElementById("btn-expand-all"),
  toursMenu: document.getElementById("tours-menu"),
  btnTours: document.getElementById("btn-tours"),
  toursDropdown: document.getElementById("tours-dropdown"),
  graphStage: document.getElementById("graph-stage"),
  graphCanvas: document.getElementById("graph-canvas"),
  legend: document.getElementById("legend"),
  graphStatus: document.getElementById("graph-status"),
  sidePanel: document.getElementById("side-panel"),
  tourCard: document.getElementById("tour-card"),
  tourTitle: document.getElementById("tour-title"),
  tourCounter: document.getElementById("tour-counter"),
  tourContentsToggle: document.getElementById("tour-contents-toggle"),
  tourContents: document.getElementById("tour-contents"),
  tourCoverage: document.getElementById("tour-coverage"),
  tourChapterList: document.getElementById("tour-chapter-list"),
  tourChapterRow: document.getElementById("tour-chapter-row"),
  tourChapterTitle: document.getElementById("tour-chapter-title"),
  tourChapterCounter: document.getElementById("tour-chapter-counter"),
  tourProgressBar: document.getElementById("tour-progress-bar"),
  tourStepTitle: document.getElementById("tour-step-title"),
  tourStepBody: document.getElementById("tour-step-body"),
  tourStepNote: document.getElementById("tour-step-note"),
  tourPrev: document.getElementById("tour-prev"),
  tourNext: document.getElementById("tour-next"),
  tourWholePicture: document.getElementById("tour-whole-picture"),
  tourExit: document.getElementById("tour-exit"),
  nodeDetails: document.getElementById("node-details"),
  panelClose: document.getElementById("panel-close"),
  panelKind: document.getElementById("panel-kind"),
  panelStatus: document.getElementById("panel-status"),
  panelLang: document.getElementById("panel-lang"),
  panelBreadcrumb: document.getElementById("panel-breadcrumb"),
  panelName: document.getElementById("panel-name"),
  panelLocation: document.getElementById("panel-location"),
  panelToggleExpand: document.getElementById("panel-toggle-expand"),
  panelSignature: document.getElementById("panel-signature"),
  panelDescription: document.getElementById("panel-description"),
  panelStaleNote: document.getElementById("panel-stale-note"),
  panelChildrenSection: document.getElementById("panel-children-section"),
  panelChildrenCount: document.getElementById("panel-children-count"),
  panelChildren: document.getElementById("panel-children"),
  panelLinksSection: document.getElementById("panel-links-section"),
  panelLinksOutWrap: document.getElementById("panel-links-out-wrap"),
  panelLinksOut: document.getElementById("panel-links-out"),
  panelLinksInWrap: document.getElementById("panel-links-in-wrap"),
  panelLinksIn: document.getElementById("panel-links-in"),
  panelSourceSection: document.getElementById("panel-source-section"),
  panelSourceRange: document.getElementById("panel-source-range"),
  panelSourceBox: document.getElementById("panel-source-box"),
};

// ── Helpers ──────────────────────────────────────────────────────────────

function getPalette() {
  return PALETTES[state.theme];
}

function getKindColor(kind) {
  const kinds = getPalette().kinds;
  return kinds[kind] || kinds.file;
}

function endpointId(endpoint) {
  return typeof endpoint === "object" && endpoint !== null ? endpoint.id : endpoint;
}

function computeStatus(node) {
  if (node.status === "ok" || node.status === "missing" || node.status === "stale") {
    return node.status;
  }
  if (!node.description) {
    return "missing";
  }
  if (node.hash !== node.described_hash) {
    return "stale";
  }
  return "ok";
}

function nodeRadius(node) {
  const base = KIND_BASE_RADIUS[node.kind] || 4.5;
  const rootBonus = node.parent === null ? 2.2 : 0;
  const descBonus = Math.min(6.5, Math.log2(1 + (node._descendants || 0)) * 1.35);
  return base + rootBonus + descBonus;
}

function hasChildren(nodeId) {
  const kids = state.childrenById.get(nodeId);
  return Boolean(kids && kids.length > 0);
}

function isNodeVisible(node) {
  let cur = node.parent;
  const seen = new Set();
  while (cur !== null && cur !== undefined) {
    if (seen.has(cur)) break;
    seen.add(cur);
    const parentNode = state.nodeById.get(cur);
    if (!parentNode) break;
    if (!state.expandedIds.has(cur)) {
      return false;
    }
    cur = parentNode.parent;
  }
  return true;
}

function getAncestors(node) {
  const chain = [];
  let cur = node.parent;
  const seen = new Set([node.id]);
  while (cur !== null && cur !== undefined && !seen.has(cur)) {
    seen.add(cur);
    const parentNode = state.nodeById.get(cur);
    if (!parentNode) break;
    chain.push(parentNode);
    cur = parentNode.parent;
  }
  chain.reverse();
  return chain;
}

function formatLocation(node) {
  if (node.span && Array.isArray(node.span) && node.span.length === 2) {
    return `${node.path}:${node.span[0]}-${node.span[1]}`;
  }
  return node.path || node.id;
}

function isValidLineRange(lines) {
  return (
    Array.isArray(lines) &&
    lines.length === 2 &&
    Number.isInteger(lines[0]) &&
    Number.isInteger(lines[1]) &&
    lines[0] >= 1 &&
    lines[1] >= lines[0]
  );
}

function renderInlineCode(container, text) {
  container.textContent = "";
  const parts = String(text || "").split(/(`[^`]+`)/g);
  for (const part of parts) {
    if (part.length >= 2 && part.startsWith("`") && part.endsWith("`")) {
      const code = document.createElement("code");
      code.textContent = part.slice(1, -1);
      container.appendChild(code);
    } else if (part) {
      container.appendChild(document.createTextNode(part));
    }
  }
}

function triggerRedraw() {
  if (!state.graph) return;
  // Re-assigning a lightweight visual accessor sets needsRedraw without restarting physics.
  state.graph.nodeCanvasObject(state.graph.nodeCanvasObject());
}

// ── Data Loading & Indexing ──────────────────────────────────────────────

async function fetchGraphData() {
  try {
    const res = await fetch("/api/graph", { cache: "no-store" });
    if (res.ok) {
      const data = await res.json();
      if (data && Array.isArray(data.nodes)) {
        return { data, isSample: false };
      }
    }
  } catch (_) {
    // Fall through to standalone sample-graph.json
  }

  const fallbackRes = await fetch("./sample-graph.json", { cache: "no-store" });
  if (!fallbackRes.ok) {
    throw new Error(`Failed to load sample-graph.json (${fallbackRes.status})`);
  }
  const data = await fallbackRes.json();
  return { data, isSample: true };
}

function indexGraph(data) {
  state.raw = data;
  state.nodeById.clear();
  state.childrenById.clear();
  state.crossLinksOut.clear();
  state.crossLinksIn.clear();

  for (const rawNode of data.nodes || []) {
    const node = {
      ...rawNode,
      status: computeStatus(rawNode),
      _depth: 0,
      _descendants: 0,
    };
    state.nodeById.set(node.id, node);
    state.childrenById.set(node.id, []);
    state.crossLinksOut.set(node.id, []);
    state.crossLinksIn.set(node.id, []);
  }

  for (const node of state.nodeById.values()) {
    if (node.parent !== null && state.nodeById.has(node.parent)) {
      state.childrenById.get(node.parent).push(node);
    }
  }

  // Sort children: dirs first, then files, then symbols by start line / name
  const kindRank = (k) => {
    const idx = KIND_ORDER.indexOf(k);
    return idx === -1 ? 99 : idx;
  };
  for (const kids of state.childrenById.values()) {
    kids.sort((a, b) => {
      const rDiff = kindRank(a.kind) - kindRank(b.kind);
      if (rDiff !== 0) return rDiff;
      if (a.span && b.span && a.span[0] !== b.span[0]) {
        return a.span[0] - b.span[0];
      }
      return a.name.localeCompare(b.name);
    });
  }

  // Compute depths and descendant counts
  for (const node of state.nodeById.values()) {
    node._depth = getAncestors(node).length;
  }

  const countDescendants = (id, visiting) => {
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let total = 0;
    const kids = state.childrenById.get(id) || [];
    for (const child of kids) {
      total += 1 + countDescendants(child.id, visiting);
    }
    const n = state.nodeById.get(id);
    if (n) n._descendants = total;
    return total;
  };

  for (const node of state.nodeById.values()) {
    if (node.parent === null || !state.nodeById.has(node.parent)) {
      countDescendants(node.id, new Set());
    }
  }

  // Index cross-links and count per layer
  const edgeCounts = { imports: 0, calls: 0, inherits: 0 };
  for (const edge of data.edges || []) {
    if (edge.kind === "contains") continue;
    if (Object.prototype.hasOwnProperty.call(edgeCounts, edge.kind)) {
      edgeCounts[edge.kind] += 1;
    }
    if (state.nodeById.has(edge.source) && state.nodeById.has(edge.target)) {
      state.crossLinksOut.get(edge.source).push(edge);
      state.crossLinksIn.get(edge.target).push(edge);
    }
  }

  dom.countImports.textContent = String(edgeCounts.imports);
  dom.countCalls.textContent = String(edgeCounts.calls);
  dom.countInherits.textContent = String(edgeCounts.inherits);

  const rootName = data.root_name || "codemap";
  dom.repoTitle.textContent = rootName;
  document.title = `${rootName} — codemap`;
  dom.sampleBadge.hidden = !state.isSampleMode;
}

// ── Expansion & Visible Subgraph ─────────────────────────────────────────

function resetToDepth2() {
  state.expandedIds.clear();
  for (const node of state.nodeById.values()) {
    if (node.kind === "dir" && node._depth < 2) {
      state.expandedIds.add(node.id);
    }
  }
  rebuildVisibleGraph();
}

function expandAllNodes() {
  for (const node of state.nodeById.values()) {
    if (hasChildren(node.id)) {
      state.expandedIds.add(node.id);
    }
  }
  rebuildVisibleGraph();
}

function expandAncestorsOf(nodeId) {
  const node = state.nodeById.get(nodeId);
  if (!node) return false;
  let changed = false;
  for (const anc of getAncestors(node)) {
    if (!state.expandedIds.has(anc.id)) {
      state.expandedIds.add(anc.id);
      changed = true;
    }
  }
  return changed;
}

function toggleExpandNode(nodeId) {
  if (!hasChildren(nodeId)) return false;
  if (state.expandedIds.has(nodeId)) {
    state.expandedIds.delete(nodeId);
  } else {
    state.expandedIds.add(nodeId);
  }
  rebuildVisibleGraph();
  return true;
}

function rebuildVisibleGraph() {
  const visibleNodes = [];
  const nextVisibleIds = new Set();

  for (const node of state.nodeById.values()) {
    if (isNodeVisible(node)) {
      // Seed newly revealed nodes near their nearest positioned ancestor
      if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) {
        const ancestors = getAncestors(node);
        for (let i = ancestors.length - 1; i >= 0; i -= 1) {
          const anc = ancestors[i];
          if (Number.isFinite(anc.x) && Number.isFinite(anc.y)) {
            const angle = Math.random() * Math.PI * 2;
            const dist = 16 + Math.random() * 14;
            node.x = anc.x + Math.cos(angle) * dist;
            node.y = anc.y + Math.sin(angle) * dist;
            break;
          }
        }
      }
      visibleNodes.push(node);
      nextVisibleIds.add(node.id);
    }
  }

  const visibleLinks = [];
  const neighbors = new Map();
  for (const id of nextVisibleIds) {
    neighbors.set(id, new Set());
  }

  for (const edge of state.raw.edges || []) {
    if (edge.kind !== "contains" && !state.activeLayers[edge.kind]) {
      continue;
    }
    if (!nextVisibleIds.has(edge.source) || !nextVisibleIds.has(edge.target)) {
      continue;
    }
    // Always pass fresh link objects because d3-force mutates source/target into objects
    visibleLinks.push({
      source: edge.source,
      target: edge.target,
      kind: edge.kind,
    });
    neighbors.get(edge.source).add(edge.target);
    neighbors.get(edge.target).add(edge.source);
  }

  state.visibleNodeIds = nextVisibleIds;
  state.visibleNeighbors = neighbors;
  if (state.hoveredId && !nextVisibleIds.has(state.hoveredId)) {
    state.hoveredId = null;
  }

  if (state.graph) {
    state.graph.graphData({ nodes: visibleNodes, links: visibleLinks });
  }

  updateStatusPill(visibleNodes.length, state.nodeById.size);
}

function updateStatusPill(visibleCount, totalCount) {
  dom.graphStatus.textContent =
    `${visibleCount} / ${totalCount} nodes · Click dir/file to expand`;
}

// ── Graph Rendering (force-graph) ────────────────────────────────────────

function isNeighborOfHovered(nodeId) {
  if (!state.hoveredId) return true;
  if (nodeId === state.hoveredId) return true;
  const set = state.visibleNeighbors.get(state.hoveredId);
  return Boolean(set && set.has(nodeId));
}

function isLinkIncidentToHovered(link) {
  if (!state.hoveredId) return true;
  const s = endpointId(link.source);
  const t = endpointId(link.target);
  return s === state.hoveredId || t === state.hoveredId;
}

function drawNode(node, ctx, globalScale) {
  if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return;

  const pal = getPalette();
  const r = nodeRadius(node);
  const isHovered = node.id === state.hoveredId;
  const isSelected = node.id === state.selectedId;
  const isOnTrail = state.tourTrailIds.has(node.id);
  const isHighlighted = isNeighborOfHovered(node.id);
  const isCollapsedContainer = hasChildren(node.id) && !state.expandedIds.has(node.id);

  ctx.save();
  if (!isHighlighted) {
    ctx.globalAlpha = pal.dimNodeAlpha;
  }

  // Tour trail halo and calm highlight ring
  if (isOnTrail) {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 4.6, 0, Math.PI * 2);
    ctx.fillStyle = pal.ringTrailHalo;
    ctx.fill();
    ctx.strokeStyle = pal.ringTrail;
    ctx.lineWidth = Math.max(1.1, 1.5 / Math.sqrt(globalScale));
    ctx.stroke();
  }

  // Collapsed container outer ring
  if (isCollapsedContainer) {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 2.4, 0, Math.PI * 2);
    ctx.strokeStyle = pal.ringCollapsed;
    ctx.lineWidth = Math.max(1, 1.3 / Math.sqrt(globalScale));
    ctx.stroke();
  }

  // Main node circle
  ctx.beginPath();
  ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
  ctx.fillStyle = getKindColor(node.kind);
  ctx.fill();

  // Status cue for missing or stale descriptions
  if (node.status === "missing") {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 1.1, 0, Math.PI * 2);
    ctx.setLineDash([1.5, 2]);
    ctx.globalAlpha = 0.55;
    ctx.strokeStyle = pal.ringMissing;
    ctx.lineWidth = 0.7;
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
  } else if (node.status === "stale") {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 1.1, 0, Math.PI * 2);
    ctx.strokeStyle = pal.ringStale;
    ctx.lineWidth = 1.35;
    ctx.stroke();
  }

  // Hover / selection focus ring
  if (isSelected || isHovered) {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 3.2, 0, Math.PI * 2);
    ctx.strokeStyle = isSelected ? pal.ringSelect : pal.ringHover;
    ctx.lineWidth = Math.max(1.4, 2 / Math.sqrt(globalScale));
    ctx.stroke();
  }

  // Decide whether to render label
  const showLabel =
    isHovered ||
    isSelected ||
    (state.hoveredId && isHighlighted) ||
    globalScale >= 1.5 ||
    (globalScale >= 0.85 && (node.kind === "dir" || node.kind === "file"));

  if (showLabel) {
    const fontSize = Math.max(3.2, Math.min(13, 11.5 / Math.sqrt(globalScale)));
    ctx.font = `${isSelected || isHovered ? "600 " : ""}${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";

    const label = node.name;
    const textY = node.y + r + 3.5;

    ctx.lineWidth = Math.max(2, 3.2 / Math.sqrt(globalScale));
    ctx.strokeStyle = pal.labelHalo;
    ctx.lineJoin = "round";
    ctx.strokeText(label, node.x, textY);

    ctx.fillStyle = pal.labelText;
    ctx.fillText(label, node.x, textY);
  }

  ctx.restore();
}

function drawPointerArea(node, color, ctx) {
  if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
  const r = nodeRadius(node) + 3;
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
  ctx.fill();
}

function getLinkColor(link) {
  const pal = getPalette();
  const kind = link.kind || "contains";
  const incident = isLinkIncidentToHovered(link);

  if (state.hoveredId && !incident) {
    return state.theme === "dark"
      ? `rgba(148, 163, 184, ${pal.dimEdgeAlpha})`
      : `rgba(100, 116, 139, ${pal.dimEdgeAlpha})`;
  }

  if (state.hoveredId && incident) {
    return pal.edges[`${kind}Hi`] || pal.edges.containsHi;
  }

  return pal.edges[kind] || pal.edges.contains;
}

function getLinkWidth(link) {
  const incident = state.hoveredId && isLinkIncidentToHovered(link);
  if (link.kind === "contains") {
    return incident ? 1.8 : 1.0;
  }
  return incident ? 2.1 : 1.3;
}

function drawTourTrail(ctx, globalScale) {
  if (!state.activeTour || state.tourTrailSteps.length < 2) return;

  const pal = getPalette();
  ctx.save();
  ctx.strokeStyle = pal.trailPath;
  ctx.lineWidth = Math.max(1.2, 2.4 / Math.sqrt(globalScale));
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  let prevNode = null;
  let hasSegment = false;

  for (const nodeId of state.tourTrailSteps) {
    const node = state.nodeById.get(nodeId);
    const visible = Boolean(
      node &&
      state.visibleNodeIds.has(nodeId) &&
      Number.isFinite(node.x) &&
      Number.isFinite(node.y)
    );

    if (!visible) {
      if (hasSegment) {
        ctx.stroke();
        hasSegment = false;
      }
      prevNode = null;
      continue;
    }

    if (prevNode && prevNode.id !== node.id) {
      if (!hasSegment) {
        ctx.beginPath();
        ctx.moveTo(prevNode.x, prevNode.y);
      }
      ctx.lineTo(node.x, node.y);
      hasSegment = true;
    }
    prevNode = node;
  }

  if (hasSegment) {
    ctx.stroke();
  }

  ctx.restore();
}

function initForceGraph() {
  const rect = dom.graphStage.getBoundingClientRect();
  const graph = ForceGraph()(dom.graphCanvas)
    .width(rect.width || window.innerWidth)
    .height(rect.height || window.innerHeight)
    .backgroundColor(getPalette().canvasBg)
    .nodeId("id")
    .nodeRelSize(4)
    .nodeVal((node) => {
      const r = nodeRadius(node);
      return (r / 4) * (r / 4);
    })
    .nodeLabel(() => "")
    .nodeCanvasObjectMode(() => "replace")
    .nodeCanvasObject(drawNode)
    .nodePointerAreaPaint(drawPointerArea)
    .linkColor(getLinkColor)
    .linkWidth(getLinkWidth)
    .linkLineDash((link) => EDGE_DASH[link.kind] || null)
    .linkCurvature((link) => (link.kind === "contains" ? 0 : 0.18))
    .linkDirectionalArrowLength((link) => (link.kind === "contains" ? 0 : 4.2))
    .linkDirectionalArrowRelPos(0.92)
    .linkDirectionalArrowColor(getLinkColor)
    .onRenderFramePost(drawTourTrail)
    .cooldownTicks(160)
    .onEngineStop(() => {
      // Fit once after the first layout settles; later re-layouts keep the user's view.
      if (state.pendingInitialFocusId) {
        const targetId = state.pendingInitialFocusId;
        state.pendingInitialFocusId = null;
        if (state.selectedId === targetId) {
          focusOnNode(targetId);
        }
      } else if (!state.didInitialFit && state.graph) {
        state.didInitialFit = true;
        state.graph.zoomToFit(400, 60);
      }
    })
    .onNodeHover((node) => {
      const nextId = node ? node.id : null;
      if (nextId !== state.hoveredId) {
        state.hoveredId = nextId;
        triggerRedraw();
      }
    })
    .onNodeClick((node) => {
      if (!node) return;
      if (hasChildren(node.id)) {
        toggleExpandNode(node.id);
      }
      selectNode(node.id, { focus: false, expandAncestors: false });
    })
    .onBackgroundClick(() => {
      selectNode(null);
    });

  // Tune forces for a calm, readable tree layout
  const charge = graph.d3Force("charge");
  if (charge && typeof charge.strength === "function") {
    charge.strength(-120);
  }
  const linkForce = graph.d3Force("link");
  if (linkForce && typeof linkForce.distance === "function") {
    linkForce.distance((link) => (link.kind === "contains" ? 38 : 70));
  }

  state.graph = graph;

  // Keep canvas sized to its container (including when side panel opens/closes)
  const resize = () => {
    const box = dom.graphStage.getBoundingClientRect();
    if (box.width > 0 && box.height > 0) {
      graph.width(box.width).height(box.height);
    }
  };
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(resize).observe(dom.graphStage);
  } else {
    window.addEventListener("resize", resize);
  }
}

// ── Legend ───────────────────────────────────────────────────────────────

function renderLegend() {
  dom.legend.textContent = "";

  const presentKinds = new Set();
  for (const node of state.nodeById.values()) {
    presentKinds.add(node.kind);
  }

  const grid = document.createElement("div");
  grid.className = "legend-grid";

  const kindsToShow = KIND_ORDER.filter((k) => presentKinds.size === 0 || presentKinds.has(k));
  for (const kind of kindsToShow) {
    const item = document.createElement("div");
    item.className = "legend-item";

    const dot = document.createElement("span");
    dot.className = "legend-dot";
    dot.style.background = getKindColor(kind);

    const label = document.createElement("span");
    label.textContent = kind;

    item.append(dot, label);
    grid.appendChild(item);
  }

  const divider = document.createElement("div");
  divider.className = "legend-divider";

  const markers = document.createElement("div");
  markers.className = "legend-markers";

  const markerDefs = [
    ["legend-ring-collapsed", "collapsed"],
    ["legend-ring-missing", "missing"],
    ["legend-ring-stale", "stale"],
  ];
  for (const [cls, text] of markerDefs) {
    const item = document.createElement("div");
    item.className = "legend-item";
    const ring = document.createElement("span");
    ring.className = `legend-ring ${cls}`;
    const label = document.createElement("span");
    label.textContent = text;
    item.append(ring, label);
    markers.appendChild(item);
  }

  dom.legend.append(grid, divider, markers);
}

// ── Selection & Side Panel ───────────────────────────────────────────────

function focusOnNode(nodeId) {
  if (!state.graph) return;
  const node = state.nodeById.get(nodeId);
  if (!node) return;

  const pan = () => {
    if (Number.isFinite(node.x) && Number.isFinite(node.y)) {
      state.graph.centerAt(node.x, node.y, 450);
      const currentZoom = state.graph.zoom();
      if (typeof currentZoom === "number") {
        state.graph.zoom(Math.max(currentZoom, 2.2), 450);
      }
    }
  };

  if (Number.isFinite(node.x) && Number.isFinite(node.y)) {
    pan();
  } else {
    setTimeout(pan, 160);
  }
}

function replaceHash(nextHash) {
  if (window.location.hash === nextHash) return;
  const nextUrl = window.location.pathname + window.location.search + nextHash;
  try {
    window.history.replaceState(null, "", nextUrl);
  } catch (_) {
    // Ignore restricted-origin history errors (e.g. file://)
  }
}

function parseHash() {
  const raw = window.location.hash;
  if (!raw || raw.length <= 1) return { type: "none" };
  const body = raw.slice(1);
  if (body.startsWith("tour=")) {
    const params = new URLSearchParams(body);
    const slug = params.get("tour");
    if (slug) {
      const rawStep = parseInt(params.get("step") || "1", 10);
      const step = Number.isFinite(rawStep) && rawStep >= 1 ? rawStep : 1;
      return { type: "tour", slug, step };
    }
  }
  try {
    return { type: "node", id: decodeURIComponent(body) };
  } catch (_) {
    return { type: "none" };
  }
}

function syncHash(nodeId) {
  replaceHash(nodeId ? `#${encodeURIComponent(nodeId)}` : "");
}

function syncTourHash(slug, step1Based) {
  replaceHash(`#tour=${encodeURIComponent(slug)}&step=${step1Based}`);
}

async function applyHash(isInitial = false) {
  const parsed = parseHash();
  if (parsed.type === "tour") {
    if (state.activeTour && state.activeTour.slug === parsed.slug) {
      goToTourStep(parsed.step - 1, { updateHash: false });
      return Boolean(state.selectedId);
    }
    return await startTour(parsed.slug, parsed.step - 1, { updateHash: false });
  }
  if (parsed.type === "node") {
    if (state.activeTour) {
      exitTour({ updateHash: false, keepSelection: false });
    }
    if (parsed.id && state.nodeById.has(parsed.id)) {
      selectNode(parsed.id, { focus: true, expandAncestors: true, updateHash: false });
      return true;
    }
    return false;
  }
  if (!isInitial) {
    if (state.activeTour) {
      exitTour({ updateHash: false, keepSelection: false });
    } else if (state.selectedId) {
      selectNode(null, { updateHash: false });
    }
  }
  return false;
}

function selectNode(nodeId, options = {}) {
  const {
    focus = false,
    expandAncestors = false,
    updateHash = true,
    highlightLines = null,
  } = options;

  state.highlightLines = isValidLineRange(highlightLines) ? highlightLines : null;

  if (!nodeId || !state.nodeById.has(nodeId)) {
    state.selectedId = null;
    dom.nodeDetails.hidden = true;
    dom.sidePanel.hidden = !state.activeTour;
    if (updateHash && !state.activeTour) {
      syncHash(null);
    }
    triggerRedraw();
    return;
  }

  if (expandAncestors) {
    const changed = expandAncestorsOf(nodeId);
    if (changed) {
      rebuildVisibleGraph();
    }
  }

  state.selectedId = nodeId;
  if (updateHash && !state.activeTour) {
    syncHash(nodeId);
  }
  const node = state.nodeById.get(nodeId);
  dom.nodeDetails.hidden = false;
  renderSidePanel(node);
  dom.sidePanel.hidden = false;
  triggerRedraw();

  if (focus) {
    setTimeout(() => focusOnNode(nodeId), expandAncestors ? 140 : 0);
  }
}

function renderSidePanel(node) {
  // Kind badge
  dom.panelKind.textContent = "";
  const kindDot = document.createElement("span");
  kindDot.className = "kind-badge-dot";
  kindDot.style.background = getKindColor(node.kind);
  dom.panelKind.append(kindDot, document.createTextNode(node.kind));

  // Status badge
  dom.panelStatus.className = "status-badge";
  if (node.status === "missing" || node.status === "stale") {
    dom.panelStatus.hidden = false;
    dom.panelStatus.textContent = node.status;
    dom.panelStatus.classList.add(`is-${node.status}`);
  } else {
    dom.panelStatus.hidden = true;
  }

  // Language pill
  if (node.language) {
    dom.panelLang.hidden = false;
    dom.panelLang.textContent = node.language;
  } else {
    dom.panelLang.hidden = true;
  }

  // Breadcrumb of ancestors
  dom.panelBreadcrumb.textContent = "";
  const ancestors = getAncestors(node);
  if (ancestors.length > 0) {
    dom.panelBreadcrumb.hidden = false;
    ancestors.forEach((anc, idx) => {
      if (idx > 0) {
        const sep = document.createElement("span");
        sep.className = "breadcrumb-sep";
        sep.textContent = "/";
        dom.panelBreadcrumb.appendChild(sep);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "breadcrumb-btn";
      btn.textContent = anc.name;
      btn.title = anc.id;
      btn.addEventListener("click", () => {
        selectNode(anc.id, { focus: true, expandAncestors: true });
      });
      dom.panelBreadcrumb.appendChild(btn);
    });
  } else {
    dom.panelBreadcrumb.hidden = true;
  }

  // Name & location
  dom.panelName.textContent = node.name;
  dom.panelLocation.textContent = formatLocation(node);

  // Expand / collapse button
  if (hasChildren(node.id)) {
    dom.panelToggleExpand.hidden = false;
    const expanded = state.expandedIds.has(node.id);
    dom.panelToggleExpand.textContent = expanded ? "Collapse children" : "Expand children";
    dom.panelToggleExpand.onclick = () => {
      toggleExpandNode(node.id);
      renderSidePanel(node);
    };
  } else {
    dom.panelToggleExpand.hidden = true;
    dom.panelToggleExpand.onclick = null;
  }

  // Signature
  if (node.signature) {
    dom.panelSignature.hidden = false;
    dom.panelSignature.textContent = node.signature;
  } else {
    dom.panelSignature.hidden = true;
  }

  // Description
  if (node.description) {
    dom.panelDescription.textContent = node.description;
    dom.panelDescription.classList.remove("is-missing");
  } else {
    dom.panelDescription.textContent = "Not yet described.";
    dom.panelDescription.classList.add("is-missing");
  }
  dom.panelStaleNote.hidden = node.status !== "stale";

  // Children list
  const children = state.childrenById.get(node.id) || [];
  dom.panelChildren.textContent = "";
  if (children.length > 0) {
    dom.panelChildrenSection.hidden = false;
    dom.panelChildrenCount.textContent = `(${children.length})`;
    for (const child of children) {
      dom.panelChildren.appendChild(buildNodeListItem(child, child.kind));
    }
  } else {
    dom.panelChildrenSection.hidden = true;
  }

  // Cross-links (outgoing and incoming)
  const outEdges = state.crossLinksOut.get(node.id) || [];
  const inEdges = state.crossLinksIn.get(node.id) || [];
  dom.panelLinksOut.textContent = "";
  dom.panelLinksIn.textContent = "";

  if (outEdges.length > 0 || inEdges.length > 0) {
    dom.panelLinksSection.hidden = false;

    if (outEdges.length > 0) {
      dom.panelLinksOutWrap.hidden = false;
      for (const edge of outEdges) {
        const targetNode = state.nodeById.get(edge.target);
        if (targetNode) {
          dom.panelLinksOut.appendChild(buildCrossLinkItem(targetNode, edge.kind));
        }
      }
    } else {
      dom.panelLinksOutWrap.hidden = true;
    }

    if (inEdges.length > 0) {
      dom.panelLinksInWrap.hidden = false;
      for (const edge of inEdges) {
        const sourceNode = state.nodeById.get(edge.source);
        if (sourceNode) {
          dom.panelLinksIn.appendChild(buildCrossLinkItem(sourceNode, edge.kind));
        }
      }
    } else {
      dom.panelLinksInWrap.hidden = true;
    }
  } else {
    dom.panelLinksSection.hidden = true;
  }

  // Source preview
  if (node.kind === "dir") {
    dom.panelSourceSection.hidden = true;
    dom.panelSourceBox.textContent = "";
  } else {
    dom.panelSourceSection.hidden = false;
    loadNodeSource(node);
  }
}

function buildNodeListItem(targetNode, metaText) {
  const li = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "node-list-btn";
  btn.title = targetNode.id;

  const dot = document.createElement("span");
  dot.className = "legend-dot";
  dot.style.background = getKindColor(targetNode.kind);

  const name = document.createElement("span");
  name.className = "node-list-name";
  name.textContent = targetNode.name;

  btn.append(dot, name);

  if (targetNode.status === "missing" || targetNode.status === "stale") {
    const sDot = document.createElement("span");
    sDot.className = `status-dot status-dot-${targetNode.status}`;
    sDot.title = `Description ${targetNode.status}`;
    btn.appendChild(sDot);
  }

  if (metaText) {
    const meta = document.createElement("span");
    meta.className = "node-list-meta";
    meta.textContent = metaText;
    btn.appendChild(meta);
  }

  btn.addEventListener("click", () => {
    selectNode(targetNode.id, { focus: true, expandAncestors: true });
  });

  li.appendChild(btn);
  return li;
}

function buildCrossLinkItem(targetNode, edgeKind) {
  const li = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "node-list-btn";
  btn.title = targetNode.id;

  const tag = document.createElement("span");
  tag.className = `edge-tag edge-tag-${edgeKind}`;
  tag.textContent = edgeKind;

  const dot = document.createElement("span");
  dot.className = "legend-dot";
  dot.style.background = getKindColor(targetNode.kind);

  const name = document.createElement("span");
  name.className = "node-list-name";
  name.textContent = targetNode.name;

  const meta = document.createElement("span");
  meta.className = "node-list-meta";
  meta.textContent = targetNode.path;

  btn.append(tag, dot, name, meta);
  btn.addEventListener("click", () => {
    selectNode(targetNode.id, { focus: true, expandAncestors: true });
  });

  li.appendChild(btn);
  return li;
}

async function loadNodeSource(node) {
  const reqId = ++state.sourceRequestSeq;
  dom.panelSourceRange.textContent = node.span ? `L${node.span[0]}-${node.span[1]}` : "";
  dom.panelSourceBox.textContent = "";

  const loading = document.createElement("div");
  loading.className = "source-placeholder";
  loading.textContent = "Loading source…";
  dom.panelSourceBox.appendChild(loading);

  try {
    const res = await fetch(`/api/source?id=${encodeURIComponent(node.id)}`, {
      cache: "no-store",
    });
    if (reqId !== state.sourceRequestSeq) return;

    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const payload = await res.json();
    if (reqId !== state.sourceRequestSeq) return;

    if (typeof payload.text !== "string") {
      throw new Error("Invalid source response");
    }

    const startLine = Number.isInteger(payload.start)
      ? payload.start
      : (node.span ? node.span[0] : 1);
    const endLine = Number.isInteger(payload.end)
      ? payload.end
      : (node.span ? node.span[1] : startLine);
    dom.panelSourceRange.textContent = `L${startLine}-${endLine}`;
    renderSourceLines(payload.text, startLine, state.highlightLines);
  } catch (_) {
    if (reqId !== state.sourceRequestSeq) return;
    dom.panelSourceBox.textContent = "";
    const msg = document.createElement("div");
    msg.className = "source-placeholder";
    msg.textContent = state.isSampleMode
      ? "Source preview unavailable in standalone sample mode. Run `codemap serve` to inspect live source."
      : "Could not load source for this node.";
    dom.panelSourceBox.appendChild(msg);
  }
}

function renderSourceLines(text, startLine, highlightLines = null) {
  dom.panelSourceBox.textContent = "";
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  // Drop a single trailing empty line produced by final newline
  if (lines.length > 1 && lines[lines.length - 1] === "") {
    lines.pop();
  }

  const table = document.createElement("table");
  table.className = "source-table";
  const tbody = document.createElement("tbody");

  let firstHighlighted = null;
  lines.forEach((line, idx) => {
    const lineNo = startLine + idx;
    const tr = document.createElement("tr");
    if (highlightLines && lineNo >= highlightLines[0] && lineNo <= highlightLines[1]) {
      tr.classList.add("is-highlighted");
      if (!firstHighlighted) {
        firstHighlighted = tr;
      }
    }

    const tdNo = document.createElement("td");
    tdNo.className = "source-line-no";
    tdNo.textContent = String(lineNo);

    const tdCode = document.createElement("td");
    tdCode.className = "source-line-code";
    tdCode.textContent = line;

    tr.append(tdNo, tdCode);
    tbody.appendChild(tr);
  });

  table.appendChild(tbody);
  dom.panelSourceBox.appendChild(table);

  if (firstHighlighted) {
    requestAnimationFrame(() => {
      const box = dom.panelSourceBox;
      box.scrollTop = Math.max(0, firstHighlighted.offsetTop - Math.floor(box.clientHeight / 3));
    });
  }
}

// ── Guided Tours ─────────────────────────────────────────────────────────

async function loadTours() {
  try {
    const res = await fetch("/api/tours", { cache: "no-store" });
    if (res.ok) {
      const list = await res.json();
      if (Array.isArray(list)) {
        state.isSampleTours = false;
        state.sampleToursBySlug.clear();
        state.tours = list;
        renderToursMenu();
        return;
      }
    }
  } catch (_) {
    // Fall through to standalone sample-tours.json
  }

  try {
    const fallbackRes = await fetch("./sample-tours.json", { cache: "no-store" });
    if (fallbackRes.ok) {
      const fullTours = await fallbackRes.json();
      if (Array.isArray(fullTours)) {
        state.isSampleTours = true;
        state.sampleToursBySlug.clear();
        state.tours = fullTours
          .filter((t) => t && typeof t.slug === "string")
          .map((t) => {
            state.sampleToursBySlug.set(t.slug, t);
            const steps = Array.isArray(t.steps) ? t.steps : [];
            return {
              slug: t.slug,
              title: t.title || t.slug,
              summary: t.summary || "",
              kind: t.kind || "guide",
              steps: steps.length,
              stale: steps.filter((s) => s.status === "stale").length,
              missing: steps.filter((s) => s.status === "missing").length,
            };
          });
        renderToursMenu();
        return;
      }
    }
  } catch (_) {
    // No tours available
  }

  state.tours = [];
  renderToursMenu();
}

function renderToursMenu() {
  if (state.tours.length === 0) {
    dom.toursMenu.hidden = true;
    closeToursDropdown();
    return;
  }

  dom.toursMenu.hidden = false;
  dom.btnTours.classList.toggle("is-active", Boolean(state.activeTour));
  dom.toursDropdown.textContent = "";

  const orderedTours = [...state.tours].sort(
    (a, b) => (a.kind === "architecture" ? 0 : 1) - (b.kind === "architecture" ? 0 : 1)
  );

  for (const tour of orderedTours) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tour-menu-item";
    btn.setAttribute("role", "menuitem");
    if (state.activeTour && state.activeTour.slug === tour.slug) {
      btn.classList.add("is-current");
    }

    const head = document.createElement("div");
    head.className = "tour-menu-head";

    const title = document.createElement("span");
    title.className = "tour-menu-title";
    title.textContent = tour.title || tour.slug;

    const badges = document.createElement("span");
    badges.className = "tour-menu-badges";

    if (tour.kind === "architecture") {
      const kindBadge = document.createElement("span");
      kindBadge.className = "tour-kind-badge";
      kindBadge.textContent = "Architecture";
      badges.appendChild(kindBadge);
    }

    const count = document.createElement("span");
    count.className = "tour-menu-steps";
    const stepNum = Number.isInteger(tour.steps) ? tour.steps : 0;
    count.textContent = `${stepNum} ${stepNum === 1 ? "step" : "steps"}`;
    badges.appendChild(count);

    if (tour.stale > 0) {
      const badge = document.createElement("span");
      badge.className = "status-badge is-stale";
      badge.textContent = `${tour.stale} stale`;
      badges.appendChild(badge);
    }
    if (tour.missing > 0) {
      const badge = document.createElement("span");
      badge.className = "status-badge is-missing";
      badge.textContent = `${tour.missing} missing`;
      badges.appendChild(badge);
    }

    head.append(title, badges);
    btn.appendChild(head);

    if (tour.summary) {
      const summary = document.createElement("span");
      summary.className = "tour-menu-summary";
      summary.textContent = tour.summary;
      btn.appendChild(summary);
    }

    btn.addEventListener("click", () => {
      closeToursDropdown();
      startTour(tour.slug, 0);
    });

    dom.toursDropdown.appendChild(btn);
  }
}

function openToursDropdown() {
  if (state.tours.length === 0) return;
  dom.toursDropdown.hidden = false;
  dom.btnTours.setAttribute("aria-expanded", "true");
}

function closeToursDropdown() {
  dom.toursDropdown.hidden = true;
  dom.btnTours.setAttribute("aria-expanded", "false");
}

function toggleToursDropdown() {
  if (dom.toursDropdown.hidden) {
    openToursDropdown();
  } else {
    closeToursDropdown();
  }
}

async function fetchTour(slug) {
  if (!state.isSampleTours) {
    try {
      const res = await fetch(`/api/tours/${encodeURIComponent(slug)}`, { cache: "no-store" });
      if (res.ok) {
        return await res.json();
      }
    } catch (_) {
      // Fall through to sample cache if present
    }
  }
  return state.sampleToursBySlug.get(slug) || null;
}

function getTourChapters(tour) {
  if (!tour) return [];
  if (Array.isArray(tour.chapters) && tour.chapters.length > 0) {
    return tour.chapters;
  }
  const chapters = [];
  const steps = Array.isArray(tour.steps) ? tour.steps : [];
  for (let i = 0; i < steps.length; i += 1) {
    const title = steps[i] && typeof steps[i].chapter === "string" ? steps[i].chapter.trim() : "";
    if (!title) continue;
    const prev = chapters[chapters.length - 1];
    if (prev && prev.title === title && prev.start + prev.count === i + 1) {
      prev.count += 1;
    } else {
      chapters.push({ title, start: i + 1, count: 1 });
    }
  }
  return chapters;
}

function findChapterIndexForStep(chapters, stepIndex) {
  const stepNum = stepIndex + 1;
  for (let i = 0; i < chapters.length; i += 1) {
    const ch = chapters[i];
    if (stepNum >= ch.start && stepNum < ch.start + ch.count) {
      return i;
    }
  }
  return -1;
}

function setTourContentsOpen(open) {
  state.tourContentsOpen = Boolean(open);
  dom.tourContents.hidden = !state.tourContentsOpen;
  dom.tourContentsToggle.setAttribute("aria-expanded", String(state.tourContentsOpen));
}

function renderTourContents(tour, chapters, activeChapterIndex) {
  const hasChapters = chapters.length > 0;
  dom.tourContentsToggle.hidden = !hasChapters;
  if (!hasChapters) {
    setTourContentsOpen(false);
    dom.tourCoverage.hidden = true;
    dom.tourChapterList.textContent = "";
    return;
  }

  const cov = tour.kind === "architecture" ? tour.coverage : null;
  if (cov && Number.isInteger(cov.covered) && Number.isInteger(cov.total)) {
    dom.tourCoverage.hidden = false;
    dom.tourCoverage.textContent =
      `Covers ${cov.covered} of ${cov.total} parts of the codebase`;
  } else {
    dom.tourCoverage.hidden = true;
    dom.tourCoverage.textContent = "";
  }

  dom.tourChapterList.textContent = "";
  chapters.forEach((ch, idx) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tour-chapter-item";
    if (idx === activeChapterIndex) {
      btn.classList.add("is-current");
      btn.setAttribute("aria-current", "true");
    }

    const title = document.createElement("span");
    title.className = "tour-chapter-item-title";
    title.textContent = `${idx + 1}. ${ch.title}`;

    const count = document.createElement("span");
    count.className = "tour-chapter-item-count";
    const stepCount = Number.isInteger(ch.count) ? ch.count : 0;
    count.textContent = `${stepCount} ${stepCount === 1 ? "step" : "steps"}`;

    btn.append(title, count);
    btn.addEventListener("click", () => {
      setTourContentsOpen(false);
      goToTourStep(Math.max(0, (ch.start || 1) - 1));
    });

    li.appendChild(btn);
    dom.tourChapterList.appendChild(li);
  });
}

function updateTourTrail(endIndex) {
  state.tourTrailIds.clear();
  state.tourTrailSteps = [];
  const tour = state.activeTour;
  if (!tour || !Array.isArray(tour.steps) || tour.steps.length === 0) {
    return false;
  }

  const last = Math.max(0, Math.min(tour.steps.length - 1, endIndex));
  let expandedChanged = false;
  for (let i = 0; i <= last; i += 1) {
    const nodeId = tour.steps[i] && tour.steps[i].node;
    if (!nodeId) continue;
    state.tourTrailSteps.push(nodeId);
    if (state.nodeById.has(nodeId)) {
      state.tourTrailIds.add(nodeId);
      if (expandAncestorsOf(nodeId)) {
        expandedChanged = true;
      }
    }
  }
  return expandedChanged;
}

function showWholeTourPicture() {
  const tour = state.activeTour;
  if (!tour || !Array.isArray(tour.steps) || tour.steps.length === 0) return;

  const expandedChanged = updateTourTrail(tour.steps.length - 1);
  if (expandedChanged) {
    rebuildVisibleGraph();
  } else {
    triggerRedraw();
  }

  if (state.graph) {
    if (expandedChanged) {
      setTimeout(() => {
        if (state.graph) state.graph.zoomToFit(450, 48);
      }, 220);
    } else {
      state.graph.zoomToFit(450, 48);
    }
  }
}

async function startTour(slug, initialStepIndex = 0, options = {}) {
  const { updateHash = true } = options;
  const reqId = ++state.tourRequestSeq;
  const tour = await fetchTour(slug);
  if (reqId !== state.tourRequestSeq) return false;
  if (!tour || !Array.isArray(tour.steps) || tour.steps.length === 0) {
    return false;
  }

  state.activeTour = tour;
  setTourContentsOpen(false);
  renderToursMenu();
  return goToTourStep(initialStepIndex, { updateHash });
}

function goToTourStep(index, options = {}) {
  const { updateHash = true } = options;
  const tour = state.activeTour;
  if (!tour || !Array.isArray(tour.steps) || tour.steps.length === 0) {
    return false;
  }

  const total = tour.steps.length;
  const clamped = Math.max(0, Math.min(total - 1, index));
  state.tourStepIndex = clamped;
  const step = tour.steps[clamped];

  if (updateHash || clamped !== index) {
    syncTourHash(tour.slug, clamped + 1);
  }

  dom.tourCard.hidden = false;
  dom.sidePanel.hidden = false;
  dom.tourTitle.textContent = tour.title || tour.slug;
  dom.tourCounter.textContent = `Step ${clamped + 1} of ${total}`;
  dom.tourProgressBar.style.width = `${((clamped + 1) / total) * 100}%`;

  const chapters = getTourChapters(tour);
  const activeChapterIndex = findChapterIndexForStep(chapters, clamped);
  if (chapters.length > 0 && activeChapterIndex >= 0) {
    dom.tourChapterRow.hidden = false;
    dom.tourChapterTitle.textContent = chapters[activeChapterIndex].title;
    dom.tourChapterCounter.textContent = `Chapter ${activeChapterIndex + 1} of ${chapters.length}`;
  } else {
    dom.tourChapterRow.hidden = true;
    dom.tourChapterTitle.textContent = "";
    dom.tourChapterCounter.textContent = "";
  }
  renderTourContents(tour, chapters, activeChapterIndex);

  dom.tourStepTitle.textContent = step.title || step.node || "";
  renderInlineCode(dom.tourStepBody, step.body || "");
  dom.tourPrev.disabled = clamped === 0;
  dom.tourNext.disabled = clamped === total - 1;
  dom.tourWholePicture.hidden = clamped !== total - 1;

  const trailExpanded = updateTourTrail(clamped);
  if (trailExpanded) {
    rebuildVisibleGraph();
  }

  const nodeExists = Boolean(step.node && state.nodeById.has(step.node));
  const isMissing = step.status === "missing" || !nodeExists;
  const isStale = !isMissing && step.status === "stale";

  dom.tourStepNote.className = "tour-step-note";
  if (isMissing) {
    dom.tourStepNote.hidden = false;
    dom.tourStepNote.classList.add("is-missing");
    dom.tourStepNote.textContent = "This node no longer exists.";
    selectNode(null, { updateHash: false });
    return false;
  }
  if (isStale) {
    dom.tourStepNote.hidden = false;
    dom.tourStepNote.classList.add("is-stale");
    dom.tourStepNote.textContent = "Code changed since this step was written.";
  } else {
    dom.tourStepNote.hidden = true;
  }

  const highlightLines = isValidLineRange(step.lines) ? step.lines : null;
  selectNode(step.node, {
    focus: true,
    expandAncestors: true,
    updateHash: false,
    highlightLines,
  });
  return true;
}

function exitTour(options = {}) {
  const { updateHash = true, keepSelection = true } = options;
  if (!state.activeTour) return;

  state.tourRequestSeq += 1;
  state.activeTour = null;
  state.tourStepIndex = 0;
  state.tourTrailIds.clear();
  state.tourTrailSteps = [];
  state.highlightLines = null;
  setTourContentsOpen(false);
  dom.tourCard.hidden = true;
  dom.tourWholePicture.hidden = true;
  renderToursMenu();

  for (const row of dom.panelSourceBox.querySelectorAll("tr.is-highlighted")) {
    row.classList.remove("is-highlighted");
  }

  if (!keepSelection) {
    state.selectedId = null;
    dom.nodeDetails.hidden = true;
    dom.sidePanel.hidden = true;
  } else if (!state.selectedId) {
    dom.sidePanel.hidden = true;
  }
  triggerRedraw();

  if (updateHash) {
    syncHash(state.selectedId);
  }
}

// ── Fuzzy Search ─────────────────────────────────────────────────────────

function fuzzyScore(query, text) {
  const q = query.toLowerCase();
  const t = text.toLowerCase();
  if (!q) return 0;
  if (t === q) return 1000;
  if (t.startsWith(q)) return 600 - (t.length - q.length) * 0.5;

  const subIdx = t.indexOf(q);
  if (subIdx !== -1) {
    return 350 - subIdx * 2 - (t.length - q.length) * 0.25;
  }

  // Ordered subsequence match with boundary & streak bonuses
  let qi = 0;
  let score = 0;
  let streak = 0;
  for (let ti = 0; ti < t.length && qi < q.length; ti += 1) {
    if (t[ti] === q[qi]) {
      streak += 1;
      const isBoundary =
        ti === 0 ||
        t[ti - 1] === "/" ||
        t[ti - 1] === "." ||
        t[ti - 1] === "_" ||
        t[ti - 1] === ":";
      score += 12 + streak * 6 + (isBoundary ? 10 : 0);
      qi += 1;
    } else {
      streak = 0;
    }
  }

  if (qi < q.length) return -1;
  return score - (t.length - q.length) * 0.15;
}

function searchNodes(query) {
  const trimmed = query.trim();
  if (!trimmed) return [];

  const scored = [];
  for (const node of state.nodeById.values()) {
    const nameScore = fuzzyScore(trimmed, node.name);
    const idScore = fuzzyScore(trimmed, node.id);
    const best = Math.max(nameScore * 1.2, idScore);
    if (best > 0) {
      scored.push({ node, score: best });
    }
  }

  scored.sort((a, b) => b.score - a.score || a.node.id.localeCompare(b.node.id));
  return scored.slice(0, 25).map((item) => item.node);
}

function renderSearchResults(matches) {
  state.searchMatches = matches;
  state.searchActiveIndex = matches.length > 0 ? 0 : -1;
  dom.searchResults.textContent = "";

  if (!dom.searchInput.value.trim()) {
    dom.searchResults.hidden = true;
    return;
  }

  dom.searchResults.hidden = false;

  if (matches.length === 0) {
    const empty = document.createElement("li");
    empty.className = "search-empty";
    empty.textContent = "No matching nodes";
    dom.searchResults.appendChild(empty);
    return;
  }

  matches.forEach((node, idx) => {
    const li = document.createElement("li");
    li.className = "search-item";
    li.setAttribute("role", "option");
    if (idx === state.searchActiveIndex) {
      li.classList.add("is-active");
    }

    const dot = document.createElement("span");
    dot.className = "legend-dot";
    dot.style.background = getKindColor(node.kind);

    const main = document.createElement("div");
    main.className = "search-item-main";

    const name = document.createElement("span");
    name.className = "search-item-name";
    name.textContent = node.name;

    const id = document.createElement("span");
    id.className = "search-item-id";
    id.textContent = node.id;

    main.append(name, id);
    li.append(dot, main);

    li.addEventListener("mousedown", (e) => {
      e.preventDefault();
      chooseSearchResult(node);
    });

    dom.searchResults.appendChild(li);
  });
}

function updateSearchActiveRow() {
  const items = dom.searchResults.querySelectorAll(".search-item");
  items.forEach((el, idx) => {
    const active = idx === state.searchActiveIndex;
    el.classList.toggle("is-active", active);
    if (active) {
      el.scrollIntoView({ block: "nearest" });
    }
  });
}

function closeSearchResults() {
  dom.searchResults.hidden = true;
  state.searchMatches = [];
  state.searchActiveIndex = -1;
}

function chooseSearchResult(node) {
  closeSearchResults();
  dom.searchInput.value = "";
  dom.searchInput.blur();
  selectNode(node.id, { focus: true, expandAncestors: true });
}

// ── Theme & Event Wiring ─────────────────────────────────────────────────

function applyTheme(isDark) {
  state.theme = isDark ? "dark" : "light";
  if (state.graph) {
    state.graph.backgroundColor(getPalette().canvasBg);
    triggerRedraw();
  }
  renderLegend();
  if (state.selectedId) {
    const node = state.nodeById.get(state.selectedId);
    if (node) renderSidePanel(node);
  }
}

function bindControls() {
  // Layer toggles
  const layerBindings = [
    ["imports", dom.toggleImports],
    ["calls", dom.toggleCalls],
    ["inherits", dom.toggleInherits],
  ];
  for (const [layer, checkbox] of layerBindings) {
    const chip = checkbox.closest(".layer-chip");
    const syncChip = () => {
      state.activeLayers[layer] = checkbox.checked;
      if (chip) chip.classList.toggle("is-off", !checkbox.checked);
      rebuildVisibleGraph();
    };
    checkbox.addEventListener("change", syncChip);
  }

  // View action buttons
  dom.btnFit.addEventListener("click", () => {
    if (state.graph) state.graph.zoomToFit(400, 48);
  });
  dom.btnResetDepth.addEventListener("click", () => {
    resetToDepth2();
    if (state.graph) setTimeout(() => state.graph.zoomToFit(400, 48), 220);
  });
  dom.btnExpandAll.addEventListener("click", () => {
    expandAllNodes();
    if (state.graph) setTimeout(() => state.graph.zoomToFit(450, 48), 260);
  });

  // Tours dropdown & navigation
  dom.btnTours.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleToursDropdown();
  });
  document.addEventListener("click", (e) => {
    if (!dom.toursDropdown.hidden && !dom.toursMenu.contains(e.target)) {
      closeToursDropdown();
    }
  });
  dom.tourContentsToggle.addEventListener("click", () => {
    setTourContentsOpen(!state.tourContentsOpen);
  });
  dom.tourPrev.addEventListener("click", () => {
    if (state.activeTour) goToTourStep(state.tourStepIndex - 1);
  });
  dom.tourNext.addEventListener("click", () => {
    if (state.activeTour) goToTourStep(state.tourStepIndex + 1);
  });
  dom.tourWholePicture.addEventListener("click", () => showWholeTourPicture());
  dom.tourExit.addEventListener("click", () => exitTour());

  // Side panel close
  dom.panelClose.addEventListener("click", () => selectNode(null));

  // Search input
  dom.searchInput.addEventListener("input", () => {
    renderSearchResults(searchNodes(dom.searchInput.value));
  });
  dom.searchInput.addEventListener("focus", () => {
    if (dom.searchInput.value.trim()) {
      renderSearchResults(searchNodes(dom.searchInput.value));
    }
  });
  dom.searchInput.addEventListener("blur", () => {
    // Allow mousedown on dropdown items to fire before closing
    setTimeout(closeSearchResults, 120);
  });
  dom.searchInput.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      if (state.searchMatches.length === 0) return;
      e.preventDefault();
      state.searchActiveIndex = (state.searchActiveIndex + 1) % state.searchMatches.length;
      updateSearchActiveRow();
    } else if (e.key === "ArrowUp") {
      if (state.searchMatches.length === 0) return;
      e.preventDefault();
      state.searchActiveIndex =
        (state.searchActiveIndex - 1 + state.searchMatches.length) % state.searchMatches.length;
      updateSearchActiveRow();
    } else if (e.key === "Enter") {
      if (state.searchMatches.length === 0) return;
      e.preventDefault();
      const idx = state.searchActiveIndex >= 0 ? state.searchActiveIndex : 0;
      chooseSearchResult(state.searchMatches[idx]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      dom.searchInput.value = "";
      closeSearchResults();
      dom.searchInput.blur();
    }
  });

  // Global keyboard shortcuts: `/` focuses search, `←`/`→` navigate tour, `Esc` closes/exits
  document.addEventListener("keydown", (e) => {
    const target = e.target;
    const isTyping =
      target instanceof HTMLElement &&
      (target.tagName === "INPUT" ||
        target.tagName === "TEXTAREA" ||
        target.isContentEditable);

    if (e.key === "/" && !isTyping && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      dom.searchInput.focus();
      dom.searchInput.select();
    } else if (
      e.key === "ArrowLeft" &&
      !isTyping &&
      !e.ctrlKey &&
      !e.metaKey &&
      !e.altKey &&
      state.activeTour
    ) {
      e.preventDefault();
      goToTourStep(state.tourStepIndex - 1);
    } else if (
      e.key === "ArrowRight" &&
      !isTyping &&
      !e.ctrlKey &&
      !e.metaKey &&
      !e.altKey &&
      state.activeTour
    ) {
      e.preventDefault();
      goToTourStep(state.tourStepIndex + 1);
    } else if (e.key === "Escape" && !isTyping) {
      if (!dom.searchResults.hidden) {
        closeSearchResults();
      } else if (!dom.toursDropdown.hidden) {
        closeToursDropdown();
      } else if (state.activeTour) {
        exitTour();
      } else if (state.selectedId) {
        selectNode(null);
      }
    }
  });

  // Deep-link hash navigation
  window.addEventListener("hashchange", () => {
    if (state.raw) {
      applyHash(false);
    }
  });

  // Live light/dark theme tracking
  const colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
  state.theme = colorScheme.matches ? "dark" : "light";
  colorScheme.addEventListener("change", (e) => applyTheme(e.matches));
}

// ── Bootstrap ────────────────────────────────────────────────────────────

async function init() {
  bindControls();
  initForceGraph();

  try {
    const [{ data, isSample }] = await Promise.all([fetchGraphData(), loadTours()]);
    state.isSampleMode = isSample;
    indexGraph(data);
    renderLegend();
    resetToDepth2();
    if (await applyHash(true)) {
      state.didInitialFit = true;
      state.pendingInitialFocusId = state.selectedId;
    } else {
      setTimeout(() => {
        if (state.graph) state.graph.zoomToFit(450, 60);
      }, 350);
    }
  } catch (err) {
    dom.graphStatus.textContent = `Error loading graph: ${err.message}`;
  }
}

init();

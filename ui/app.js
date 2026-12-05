const KIND_COLORS = {
  Project: "#8a8f98",
  File: "#4f8cff",
  Symbol: "#9b6bff",
  Note: "#ffb84d",
  Memory: "#ff6b6b",
  Topic: "#3ddc97",
};

const WORLD = { w: 800, h: 600 };
const canvas = document.getElementById("graph");
const ctx = canvas.getContext("2d");
const tooltip = document.getElementById("tooltip");
const legend = document.getElementById("legend");

const state = {
  nodes: [],
  edges: [],
  byId: new Map(),
  selected: null,
  highlighted: new Set(),
  hovered: null,
  hiddenKinds: new Set(),
  cluster: true,
  anchors: new Map(),
  dragging: null,
  panning: false,
  moved: false,
  pointer: { x: 0, y: 0 },
  last: { x: 0, y: 0 },
};

const view = { scale: 1, ox: 0, oy: 0 };
let alpha = 1;

async function api(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function addNode(map, key, kind, label) {
  const id = `${kind}:${key}`;
  if (!map.has(id)) {
    map.set(id, {
      id,
      key,
      kind,
      label: String(label ?? key).slice(0, 120),
      x: WORLD.w / 2 + (Math.random() - 0.5) * 300,
      y: WORLD.h / 2 + (Math.random() - 0.5) * 300,
      vx: 0,
      vy: 0,
      degree: 0,
    });
  }
  return map.get(id);
}

async function loadGraph() {
  const data = await api("/api/graph");
  const map = new Map();
  for (const edge of data.edges) {
    addNode(map, edge.source, edge.source_kind, edge.source_label);
    addNode(map, edge.target, edge.target_kind, edge.target_label);
    state.edges.push({
      source: `${edge.source_kind}:${edge.source}`,
      target: `${edge.target_kind}:${edge.target}`,
      rel: edge.rel,
    });
  }
  for (const edge of state.edges) {
    const source = map.get(edge.source);
    const target = map.get(edge.target);
    if (source) source.degree += 1;
    if (target) target.degree += 1;
  }
  state.nodes = [...map.values()];
  state.byId = map;
  state.anchors = kindAnchors();
  renderLegend();
  resize();
  requestAnimationFrame(loop);
}

function kindAnchors() {
  const anchors = new Map([["Project", { x: WORLD.w / 2, y: WORLD.h / 2 }]]);
  const kinds = [...new Set(state.nodes.map((node) => node.kind))].filter(
    (kind) => kind !== "Project"
  );
  const radius = 235;
  kinds.forEach((kind, index) => {
    const angle = (index / kinds.length) * Math.PI * 2 - Math.PI / 2;
    anchors.set(kind, {
      x: WORLD.w / 2 + Math.cos(angle) * radius,
      y: WORLD.h / 2 + Math.sin(angle) * radius,
    });
  });
  return anchors;
}

function renderLegend() {
  const kinds = [...new Set(state.nodes.map((node) => node.kind))].sort();
  legend.innerHTML = kinds
    .map(
      (kind) =>
        `<button class="legend-item${state.hiddenKinds.has(kind) ? " off" : ""}" data-kind="${escapeHtml(kind)}">` +
        `<i class="dot" style="background:${KIND_COLORS[kind] || "#888"}"></i>${escapeHtml(kind)}</button>`
    )
    .join("");
  legend.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => {
      const kind = button.dataset.kind;
      if (state.hiddenKinds.has(kind)) state.hiddenKinds.delete(kind);
      else state.hiddenKinds.add(kind);
      renderLegend();
    });
  });
}

function resize() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(canvas.clientWidth * dpr);
  canvas.height = Math.floor(canvas.clientHeight * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  fitView();
}

function fitView() {
  view.scale = Math.min(canvas.clientWidth / WORLD.w, canvas.clientHeight / WORLD.h) * 0.95;
  view.ox = (canvas.clientWidth - WORLD.w * view.scale) / 2;
  view.oy = (canvas.clientHeight - WORLD.h * view.scale) / 2;
}

const screenX = (x) => view.ox + x * view.scale;
const screenY = (y) => view.oy + y * view.scale;
const toWorld = (x, y) => ({ x: (x - view.ox) / view.scale, y: (y - view.oy) / view.scale });

function isVisible(node) {
  return !state.hiddenKinds.has(node.kind);
}

function simulate() {
  alpha = Math.max(0.04, alpha * 0.995);
  const nodes = state.nodes.filter(isVisible);
  const repulsion = 900 * alpha;

  for (let i = 0; i < nodes.length; i += 1) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j += 1) {
      const b = nodes[j];
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const d2 = dx * dx + dy * dy + 0.01;
      if (d2 > 160000) continue;
      const force = repulsion / d2;
      a.vx += dx * force;
      a.vy += dy * force;
      b.vx -= dx * force;
      b.vy -= dy * force;
    }
  }

  for (const edge of state.edges) {
    const a = state.byId.get(edge.source);
    const b = state.byId.get(edge.target);
    if (!a || !b || !isVisible(a) || !isVisible(b)) continue;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const distance = Math.sqrt(dx * dx + dy * dy) || 1;
    const force = (distance - 115) * 0.018 * alpha;
    a.vx += (dx / distance) * force;
    a.vy += (dy / distance) * force;
    b.vx -= (dx / distance) * force;
    b.vy -= (dy / distance) * force;
  }

  for (const node of nodes) {
    if (state.cluster) {
      const anchor = state.anchors.get(node.kind);
      if (anchor) {
        node.vx += (anchor.x - node.x) * 0.004;
        node.vy += (anchor.y - node.y) * 0.004;
      }
    }
    node.vx += (WORLD.w / 2 - node.x) * 0.0015;
    node.vy += (WORLD.h / 2 - node.y) * 0.0015;
    node.vx *= 0.85;
    node.vy *= 0.85;
    node.vx = Math.max(-8, Math.min(8, node.vx));
    node.vy = Math.max(-8, Math.min(8, node.vy));
    if (node === state.dragging) continue;
    node.x = Math.max(20, Math.min(WORLD.w - 20, node.x + node.vx));
    node.y = Math.max(20, Math.min(WORLD.h - 20, node.y + node.vy));
  }
}

function radius(node) {
  return 4 + Math.sqrt(node.degree) * 1.9;
}

function hexToRgb(hex) {
  const value = hex.replace("#", "");
  return {
    r: parseInt(value.slice(0, 2), 16),
    g: parseInt(value.slice(2, 4), 16),
    b: parseInt(value.slice(4, 6), 16),
  };
}

function mix(hex, target, amount) {
  const source = hexToRgb(hex);
  const to = hexToRgb(target);
  const channel = (a, b) => Math.round(a + (b - a) * amount);
  return `rgb(${channel(source.r, to.r)}, ${channel(source.g, to.g)}, ${channel(source.b, to.b)})`;
}

function roundRect(context, x, y, width, height, radius) {
  context.beginPath();
  context.moveTo(x + radius, y);
  context.arcTo(x + width, y, x + width, y + height, radius);
  context.arcTo(x + width, y + height, x, y + height, radius);
  context.arcTo(x, y + height, x, y, radius);
  context.arcTo(x, y, x + width, y, radius);
  context.closePath();
}

function draw() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const background = ctx.createRadialGradient(
    width / 2,
    height / 2,
    60,
    width / 2,
    height / 2,
    Math.max(width, height)
  );
  background.addColorStop(0, "#111b28");
  background.addColorStop(1, "#080c12");
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height);

  const hasSelection = Boolean(state.selected);
  const now = performance.now();

  for (const edge of state.edges) {
    const a = state.byId.get(edge.source);
    const b = state.byId.get(edge.target);
    if (!a || !b || !isVisible(a) || !isVisible(b)) continue;
    const active =
      state.selected === a.id ||
      state.selected === b.id ||
      state.hovered === a.id ||
      state.hovered === b.id ||
      (state.highlighted.has(a.id) && state.highlighted.has(b.id));
    const dim = hasSelection && !active ? 0.12 : 1;
    ctx.strokeStyle = active ? `rgba(79, 140, 255, ${0.6 * dim})` : `rgba(120, 140, 170, ${0.16 * dim})`;
    ctx.lineWidth = active ? 1.6 : 1;
    const x1 = screenX(a.x);
    const y1 = screenY(a.y);
    const x2 = screenX(b.x);
    const y2 = screenY(b.y);
    const dx = x2 - x1;
    const dy = y2 - y1;
    const length = Math.sqrt(dx * dx + dy * dy) || 1;
    const bend = Math.min(18, length * 0.12);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.quadraticCurveTo(
      (x1 + x2) / 2 - (dy / length) * bend,
      (y1 + y2) / 2 + (dx / length) * bend,
      x2,
      y2
    );
    ctx.stroke();
  }

  for (const node of state.nodes) {
    if (!isVisible(node)) continue;
    const x = screenX(node.x);
    const y = screenY(node.y);
    const r = radius(node);
    const selected = state.selected === node.id;
    const highlighted = state.highlighted.has(node.id);
    const hovered = state.hovered === node.id;
    const dimmed = hasSelection && !selected && !highlighted && !hovered;

    if (selected) {
      const pulse = r + 5 + Math.sin(now / 300) * 2;
      ctx.beginPath();
      ctx.arc(x, y, pulse, 0, Math.PI * 2);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    } else if (highlighted) {
      ctx.beginPath();
      ctx.arc(x, y, r + 4, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.45)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    const color = KIND_COLORS[node.kind] || "#888";
    const gradient = ctx.createRadialGradient(x - r * 0.35, y - r * 0.35, r * 0.2, x, y, r);
    gradient.addColorStop(0, mix(color, "#ffffff", 0.45));
    gradient.addColorStop(1, color);
    ctx.globalAlpha = dimmed ? 0.2 : 1;
    ctx.shadowColor = color;
    ctx.shadowBlur = selected || hovered ? 18 : 8;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = gradient;
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.globalAlpha = 1;

    if (!dimmed && (selected || highlighted || hovered || node.degree >= 5)) {
      const label = node.label.length > 26 ? `${node.label.slice(0, 25)}...` : node.label;
      ctx.font = "11px ui-sans-serif, system-ui, sans-serif";
      if (selected || hovered) {
        const textWidth = ctx.measureText(label).width;
        ctx.fillStyle = "rgba(8, 12, 18, 0.85)";
        roundRect(ctx, x + r + 3, y - 9, textWidth + 10, 18, 5);
        ctx.fill();
      }
      ctx.fillStyle = selected ? "#ffffff" : "rgba(220, 230, 240, 0.9)";
      ctx.fillText(label, x + r + 8, y + 4);
    }
  }
}

function loop() {
  simulate();
  draw();
  requestAnimationFrame(loop);
}

function pick(px, py) {
  const world = toWorld(px, py);
  let best = null;
  let bestDistance = Infinity;
  for (const node of state.nodes) {
    if (!isVisible(node)) continue;
    const dx = node.x - world.x;
    const dy = node.y - world.y;
    const distance = Math.sqrt(dx * dx + dy * dy);
    if (distance < radius(node) / view.scale + 6 && distance < bestDistance) {
      best = node;
      bestDistance = distance;
    }
  }
  return best;
}

function pointerPos(event) {
  const rect = canvas.getBoundingClientRect();
  return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}

canvas.addEventListener("mousedown", (event) => {
  const pos = pointerPos(event);
  const node = pick(pos.x, pos.y);
  state.moved = false;
  state.dragging = node || null;
  state.panning = !node;
  state.last = pos;
  canvas.style.cursor = node ? "grabbing" : "grabbing";
});

canvas.addEventListener("mousemove", (event) => {
  const pos = pointerPos(event);
  const dx = pos.x - state.last.x;
  const dy = pos.y - state.last.y;
  if (Math.abs(dx) + Math.abs(dy) > 2) state.moved = true;

  if (state.dragging) {
    const world = toWorld(pos.x, pos.y);
    state.dragging.x = Math.max(20, Math.min(WORLD.w - 20, world.x));
    state.dragging.y = Math.max(20, Math.min(WORLD.h - 20, world.y));
    state.dragging.vx = 0;
    state.dragging.vy = 0;
    hideTooltip();
  } else if (state.panning && state.moved) {
    view.ox += dx;
    view.oy += dy;
    hideTooltip();
  } else {
    const node = pick(pos.x, pos.y);
    state.hovered = node ? node.id : null;
    canvas.style.cursor = node ? "grab" : "default";
    showTooltip(node, pos);
  }
  state.last = pos;
});

window.addEventListener("mouseup", () => {
  if (state.dragging && !state.moved) selectNode(state.dragging.id);
  else if (state.panning && !state.moved) clearSelection();
  state.dragging = null;
  state.panning = false;
  canvas.style.cursor = "default";
});

canvas.addEventListener("wheel", (event) => {
  event.preventDefault();
  const pos = pointerPos(event);
  const before = toWorld(pos.x, pos.y);
  const factor = Math.exp(-event.deltaY * 0.0015);
  view.scale = Math.max(0.2, Math.min(5, view.scale * factor));
  view.ox = pos.x - before.x * view.scale;
  view.oy = pos.y - before.y * view.scale;
}, { passive: false });

canvas.addEventListener("dblclick", (event) => {
  const pos = pointerPos(event);
  const node = pick(pos.x, pos.y);
  if (!node) return;
  view.scale = 2.2;
  view.ox = canvas.clientWidth / 2 - node.x * view.scale;
  view.oy = canvas.clientHeight / 2 - node.y * view.scale;
  selectNode(node.id);
});

function showTooltip(node, pos) {
  if (!node) {
    hideTooltip();
    return;
  }
  tooltip.innerHTML =
    `<b>${escapeHtml(node.label)}</b>` +
    `<span>${escapeHtml(node.kind)} &middot; ${node.degree} connections</span>`;
  tooltip.style.left = `${pos.x + 14}px`;
  tooltip.style.top = `${pos.y + 14}px`;
  tooltip.classList.add("show");
}

function hideTooltip() {
  tooltip.classList.remove("show");
}

async function selectNode(id) {
  const node = state.byId.get(id);
  if (!node) return;
  state.selected = id;
  document.getElementById("selection").innerHTML =
    `<h2>${escapeHtml(node.label)}</h2>` +
    `<div class="meta">${escapeHtml(node.kind)} &middot; ${escapeHtml(node.key)}</div>`;

  const rows = await api(`/api/context?key=${encodeURIComponent(node.key)}&limit=40`);
  state.highlighted = new Set(rows.map((row) => `${row.kind}:${row.key}`));
  renderContext(rows);
}

function clearSelection() {
  state.selected = null;
  state.highlighted = new Set();
  document.getElementById("selection").innerHTML =
    `<h2>No node selected</h2><div class="meta">Click a node in the graph or search above.</div>`;
  document.getElementById("context").innerHTML = "";
}

function renderContext(rows) {
  const list = document.getElementById("context");
  if (!rows.length) {
    list.innerHTML = `<li><span class="ctx-label">No connected context found.</span></li>`;
    return;
  }
  list.innerHTML = rows
    .map((row) => {
      const via = (row.via || []).join(" &rsaquo; ");
      return (
        `<li data-id="${escapeHtml(`${row.kind}:${row.key}`)}">` +
        `<span class="dist">${row.distance}</span>` +
        `<span class="ctx-label">${escapeHtml(row.label)}` +
        `<span class="kind">${escapeHtml(row.kind)}</span>` +
        (via ? `<span class="via">${via}</span>` : "") +
        `</span></li>`
      );
    })
    .join("");
  list.querySelectorAll("li[data-id]").forEach((item) => {
    item.addEventListener("click", () => selectNode(item.dataset.id));
  });
}

const search = document.getElementById("search");
const results = document.getElementById("results");
let searchTimer;

search.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(runSearch, 180);
});

async function runSearch() {
  const q = search.value.trim();
  results.innerHTML = "";
  if (!q) return;
  try {
    const [rows, memories] = await Promise.all([
      api(`/api/search?q=${encodeURIComponent(q)}`),
      api(`/api/memories?q=${encodeURIComponent(q)}&limit=5`),
    ]);
    for (const row of rows) {
      const item = document.createElement("li");
      item.innerHTML =
        `<span class="dot" style="background:${KIND_COLORS[row.kind] || "#888"}"></span>` +
        `<span class="result-label">${escapeHtml(row.label)}</span>`;
      item.addEventListener("click", () => {
        results.innerHTML = "";
        search.value = row.label;
        selectNode(`${row.kind}:${row.key}`);
      });
      results.appendChild(item);
    }
    if (memories.length) {
      const header = document.createElement("li");
      header.className = "results-header";
      header.textContent = "Memories \u00b7 semantic";
      results.appendChild(header);
      for (const memory of memories) {
        const item = document.createElement("li");
        item.innerHTML =
          `<span class="dot" style="background:${KIND_COLORS.Memory}"></span>` +
          `<span class="result-label">${escapeHtml(memory.text)}</span>` +
          `<span class="score">${memory.score.toFixed(2)}</span>`;
        item.addEventListener("click", () => {
          results.innerHTML = "";
          search.value = memory.text;
          selectNode(`Memory:${memory.id}`);
        });
        results.appendChild(item);
      }
    }
  } catch (error) {
    const item = document.createElement("li");
    item.textContent = "Search failed. Is the server running?";
    results.appendChild(item);
  }
}

async function loadStats() {
  const rows = await api("/api/stats");
  document.getElementById("stats").innerHTML = rows
    .map((row) => `<span class="stat">${escapeHtml(row.label)} <b>${row.n}</b></span>`)
    .join("");
}

document.getElementById("fit").addEventListener("click", fitView);
document.getElementById("reheat").addEventListener("click", () => {
  alpha = 1;
});
document.getElementById("cluster").addEventListener("click", (event) => {
  state.cluster = !state.cluster;
  event.currentTarget.classList.toggle("active", state.cluster);
  alpha = 1;
});

window.addEventListener("keydown", (event) => {
  if (event.key === "/") {
    event.preventDefault();
    search.focus();
  } else if (event.key === "Escape") {
    clearSelection();
  }
});

window.addEventListener("resize", resize);

loadGraph();
loadStats();

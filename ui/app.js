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

const state = {
  nodes: [],
  edges: [],
  byId: new Map(),
  selected: null,
  highlighted: new Set(),
  hovered: null,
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
  renderLegend();
  resize();
  requestAnimationFrame(loop);
}

function renderLegend() {
  const kinds = [...new Set(state.nodes.map((node) => node.kind))].sort();
  document.getElementById("legend").innerHTML = kinds
    .map(
      (kind) =>
        `<span><i class="dot" style="background:${KIND_COLORS[kind] || "#888"}"></i>${escapeHtml(kind)}</span>`
    )
    .join("");
}

function resize() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(canvas.clientWidth * dpr);
  canvas.height = Math.floor(canvas.clientHeight * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  view.scale = Math.min(canvas.clientWidth / WORLD.w, canvas.clientHeight / WORLD.h) * 0.95;
  view.ox = (canvas.clientWidth - WORLD.w * view.scale) / 2;
  view.oy = (canvas.clientHeight - WORLD.h * view.scale) / 2;
}

function simulate() {
  alpha = Math.max(0.05, alpha * 0.995);
  const nodes = state.nodes;
  const repulsion = 520 * alpha;

  for (let i = 0; i < nodes.length; i += 1) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j += 1) {
      const b = nodes[j];
      let dx = a.x - b.x;
      let dy = a.y - b.y;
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
    if (!a || !b) continue;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const distance = Math.sqrt(dx * dx + dy * dy) || 1;
    const force = (distance - 90) * 0.02 * alpha;
    a.vx += (dx / distance) * force;
    a.vy += (dy / distance) * force;
    b.vx -= (dx / distance) * force;
    b.vy -= (dy / distance) * force;
  }

  for (const node of nodes) {
    node.vx += (WORLD.w / 2 - node.x) * 0.002;
    node.vy += (WORLD.h / 2 - node.y) * 0.002;
    node.vx *= 0.85;
    node.vy *= 0.85;
    node.vx = Math.max(-8, Math.min(8, node.vx));
    node.vy = Math.max(-8, Math.min(8, node.vy));
    node.x = Math.max(20, Math.min(WORLD.w - 20, node.x + node.vx));
    node.y = Math.max(20, Math.min(WORLD.h - 20, node.y + node.vy));
  }
}

const screenX = (x) => view.ox + x * view.scale;
const screenY = (y) => view.oy + y * view.scale;

function radius(node) {
  return 4 + Math.sqrt(node.degree) * 1.9;
}

function draw() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  ctx.clearRect(0, 0, width, height);

  for (const edge of state.edges) {
    const a = state.byId.get(edge.source);
    const b = state.byId.get(edge.target);
    if (!a || !b) continue;
    const active =
      state.selected === a.id ||
      state.selected === b.id ||
      (state.highlighted.has(a.id) && state.highlighted.has(b.id));
    ctx.strokeStyle = active ? "rgba(79, 140, 255, 0.55)" : "rgba(120, 140, 170, 0.16)";
    ctx.lineWidth = active ? 1.6 : 1;
    ctx.beginPath();
    ctx.moveTo(screenX(a.x), screenY(a.y));
    ctx.lineTo(screenX(b.x), screenY(b.y));
    ctx.stroke();
  }

  for (const node of state.nodes) {
    const x = screenX(node.x);
    const y = screenY(node.y);
    const r = radius(node);
    const selected = state.selected === node.id;
    const highlighted = state.highlighted.has(node.id);

    if (selected || highlighted) {
      ctx.beginPath();
      ctx.arc(x, y, r + 4, 0, Math.PI * 2);
      ctx.strokeStyle = selected ? "#ffffff" : "rgba(255, 255, 255, 0.45)";
      ctx.lineWidth = selected ? 2 : 1;
      ctx.stroke();
    }

    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = KIND_COLORS[node.kind] || "#888";
    ctx.globalAlpha = highlighted || selected ? 1 : 0.85;
    ctx.fill();
    ctx.globalAlpha = 1;

    if (selected || highlighted || state.hovered === node.id || node.degree >= 5) {
      const label = node.label.length > 26 ? `${node.label.slice(0, 25)}...` : node.label;
      ctx.font = "11px ui-sans-serif, system-ui, sans-serif";
      ctx.fillStyle = selected ? "#ffffff" : "rgba(220, 230, 240, 0.85)";
      ctx.fillText(label, x + r + 5, y + 4);
    }
  }
}

function loop() {
  simulate();
  draw();
  requestAnimationFrame(loop);
}

function pick(px, py) {
  const wx = (px - view.ox) / view.scale;
  const wy = (py - view.oy) / view.scale;
  let best = null;
  let bestDistance = Infinity;
  for (const node of state.nodes) {
    const dx = node.x - wx;
    const dy = node.y - wy;
    const distance = Math.sqrt(dx * dx + dy * dy);
    if (distance < radius(node) / view.scale + 6 && distance < bestDistance) {
      best = node;
      bestDistance = distance;
    }
  }
  return best;
}

canvas.addEventListener("click", (event) => {
  const rect = canvas.getBoundingClientRect();
  const node = pick(event.clientX - rect.left, event.clientY - rect.top);
  if (node) selectNode(node.id);
});

canvas.addEventListener("mousemove", (event) => {
  const rect = canvas.getBoundingClientRect();
  const node = pick(event.clientX - rect.left, event.clientY - rect.top);
  state.hovered = node ? node.id : null;
  canvas.style.cursor = node ? "pointer" : "default";
});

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
  const rows = await api(`/api/search?q=${encodeURIComponent(q)}`);
  for (const row of rows) {
    const item = document.createElement("li");
    item.innerHTML =
      `<span class="dot" style="background:${KIND_COLORS[row.kind] || "#888"}"></span>` +
      `<span>${escapeHtml(row.label)}</span>`;
    item.addEventListener("click", () => {
      results.innerHTML = "";
      search.value = row.label;
      selectNode(`${row.kind}:${row.key}`);
    });
    results.appendChild(item);
  }
}

async function loadStats() {
  const rows = await api("/api/stats");
  document.getElementById("stats").innerHTML = rows
    .map((row) => `<span class="stat">${escapeHtml(row.label)} <b>${row.n}</b></span>`)
    .join("");
}

window.addEventListener("resize", resize);

loadGraph();
loadStats();

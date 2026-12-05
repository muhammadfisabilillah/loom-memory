const WORLD = { w: 800, h: 600 };

function kindAnchors(nodes) {
  const anchors = new Map([["Project", { x: WORLD.w / 2, y: WORLD.h / 2 }]]);
  const kinds = [...new Set(nodes.map((node) => node.kind))].filter((k) => k !== "Project");
  const radius = 230;
  kinds.forEach((kind, index) => {
    const angle = (index / kinds.length) * Math.PI * 2 - Math.PI / 2;
    anchors.set(kind, {
      x: WORLD.w / 2 + Math.cos(angle) * radius,
      y: WORLD.h / 2 + Math.sin(angle) * radius,
    });
  });
  return anchors;
}

const res = await fetch("http://127.0.0.1:8000/api/graph");
const graph = await res.json();
const anchors = kindAnchors(graph.nodes);
const nodes = graph.nodes.map((node) => {
  const anchor = anchors.get(node.kind) || { x: 400, y: 300 };
  const angle = Math.random() * Math.PI * 2;
  const spread = 20 + Math.random() * 55;
  return {
    ...node,
    x: anchor.x + Math.cos(angle) * spread,
    y: anchor.y + Math.sin(angle) * spread,
    vx: 0,
    vy: 0,
    degree: 0,
  };
});
const byId = new Map(nodes.map((n) => [n.id, n]));
for (const e of graph.edges) {
  if (byId.get(e.source)) byId.get(e.source).degree += 1;
  if (byId.get(e.target)) byId.get(e.target).degree += 1;
}

let alpha = 1;
for (let frame = 0; frame < 900; frame += 1) {
  alpha = Math.max(0.12, alpha * 0.997);
  const charge = 900 * alpha;
  for (let i = 0; i < nodes.length; i += 1) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j += 1) {
      const b = nodes[j];
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const d2 = dx * dx + dy * dy + 0.01;
      if (d2 > 200000) continue;
      const d = Math.sqrt(d2);
      const force = Math.min(charge / d2, 0.35);
      a.vx += (dx / d) * force;
      a.vy += (dy / d) * force;
      b.vx -= (dx / d) * force;
      b.vy -= (dy / d) * force;
    }
  }
  for (const e of graph.edges) {
    const a = byId.get(e.source);
    const b = byId.get(e.target);
    if (!a || !b) continue;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const distance = Math.sqrt(dx * dx + dy * dy) || 1;
    const force = (distance - 70) * 0.0075 * alpha;
    a.vx += (dx / distance) * force;
    a.vy += (dy / distance) * force;
    b.vx -= (dx / distance) * force;
    b.vy -= (dy / distance) * force;
  }
  const margin = 46;
  for (const node of nodes) {
    const anchor = anchors.get(node.kind);
    if (anchor) {
      node.vx += (anchor.x - node.x) * 0.0035;
      node.vy += (anchor.y - node.y) * 0.0035;
    }
    node.vx += (WORLD.w / 2 - node.x) * 0.0009;
    node.vy += (WORLD.h / 2 - node.y) * 0.0009;
    if (node.x < margin) node.vx += (margin - node.x) * 0.06;
    if (node.x > WORLD.w - margin) node.vx -= (node.x - (WORLD.w - margin)) * 0.06;
    if (node.y < margin) node.vy += (margin - node.y) * 0.06;
    if (node.y > WORLD.h - margin) node.vy -= (node.y - (WORLD.h - margin)) * 0.06;
    node.vx *= 0.72;
    node.vy *= 0.72;
    node.vx = Math.max(-6, Math.min(6, node.vx));
    node.vy = Math.max(-6, Math.min(6, node.vy));
    node.x += node.vx;
    node.y += node.vy;
  }
}

const xs = nodes.map((n) => n.x);
const ys = nodes.map((n) => n.y);
const inside = nodes.filter((n) => n.x > 0 && n.x < WORLD.w && n.y > 0 && n.y < WORLD.h).length;
console.log("nodes", nodes.length, "inside world", inside);
console.log("x", Math.min(...xs).toFixed(1), Math.max(...xs).toFixed(1));
console.log("y", Math.min(...ys).toFixed(1), Math.max(...ys).toFixed(1));

import { useEffect, useRef } from "react";
import { KIND_COLORS } from "./colors";

const WORLD = { w: 800, h: 600 };

function kindAnchors(nodes) {
  const anchors = new Map([["Project", { x: WORLD.w / 2, y: WORLD.h / 2 }]]);
  const kinds = [...new Set(nodes.map((node) => node.kind))].filter(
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

function hexToRgb(hex) {
  let value = hex.replace("#", "");
  if (value.length === 3) {
    value = value
      .split("")
      .map((character) => character + character)
      .join("");
  }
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

function truncate(text, length) {
  const value = String(text ?? "");
  return value.length > length ? `${value.slice(0, length - 1)}...` : value;
}

export default function GraphCanvas({
  graph,
  selected,
  highlighted,
  hiddenKinds,
  cluster,
  fitToken,
  reheatToken,
  onSelect,
}) {
  const canvasRef = useRef(null);
  const stateRef = useRef({
    nodes: [],
    edges: [],
    byId: new Map(),
    anchors: new Map(),
    hovered: null,
    dragging: null,
    panning: false,
    moved: false,
    last: { x: 0, y: 0 },
    selected: null,
    highlighted: new Set(),
    hiddenKinds: new Set(),
    cluster: true,
  });
  const viewRef = useRef({ scale: 1, ox: 0, oy: 0 });
  const alphaRef = useRef(1);
  const fitRef = useRef(false);
  const reheatRef = useRef(false);
  const onSelectRef = useRef(onSelect);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const state = stateRef.current;
    const previous = new Map(state.nodes.map((node) => [node.id, node]));
    const nodes = graph.nodes.map((node) => {
      const old = previous.get(node.id);
      return {
        ...node,
        x: old ? old.x : WORLD.w / 2 + (Math.random() - 0.5) * 300,
        y: old ? old.y : WORLD.h / 2 + (Math.random() - 0.5) * 300,
        vx: 0,
        vy: 0,
        degree: 0,
      };
    });
    const byId = new Map(nodes.map((node) => [node.id, node]));
    for (const edge of graph.edges) {
      const source = byId.get(edge.source);
      const target = byId.get(edge.target);
      if (source) source.degree += 1;
      if (target) target.degree += 1;
    }
    state.nodes = nodes;
    state.edges = graph.edges;
    state.byId = byId;
    state.anchors = kindAnchors(nodes);
    fitRef.current = true;
  }, [graph]);

  useEffect(() => {
    stateRef.current.selected = selected ? selected.id : null;
  }, [selected]);

  useEffect(() => {
    stateRef.current.highlighted = highlighted;
  }, [highlighted]);

  useEffect(() => {
    stateRef.current.hiddenKinds = hiddenKinds;
  }, [hiddenKinds]);

  useEffect(() => {
    stateRef.current.cluster = cluster;
  }, [cluster]);

  useEffect(() => {
    fitRef.current = true;
  }, [fitToken]);

  useEffect(() => {
    reheatRef.current = true;
  }, [reheatToken]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas.getContext("2d");
    const state = stateRef.current;
    const view = viewRef.current;

    const fitView = () => {
      view.scale =
        Math.min(canvas.clientWidth / WORLD.w, canvas.clientHeight / WORLD.h) * 0.95;
      view.ox = (canvas.clientWidth - WORLD.w * view.scale) / 2;
      view.oy = (canvas.clientHeight - WORLD.h * view.scale) / 2;
    };

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.floor(canvas.clientWidth * dpr);
      canvas.height = Math.floor(canvas.clientHeight * dpr);
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      fitView();
    };

    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    resize();

    const isVisible = (node) => !state.hiddenKinds.has(node.kind);
    const screenX = (x) => view.ox + x * view.scale;
    const screenY = (y) => view.oy + y * view.scale;
    const toWorld = (x, y) => ({
      x: (x - view.ox) / view.scale,
      y: (y - view.oy) / view.scale,
    });
    const radius = (node) => 4 + Math.sqrt(node.degree) * 1.9;

    const pointerPos = (event) => {
      const rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };

    const pick = (px, py) => {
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
    };

    const simulate = () => {
      alphaRef.current = Math.max(0.04, alphaRef.current * 0.995);
      const alpha = alphaRef.current;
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
    };

    const draw = () => {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      const background = context.createRadialGradient(
        width / 2,
        height / 2,
        60,
        width / 2,
        height / 2,
        Math.max(width, height)
      );
      background.addColorStop(0, "#111b28");
      background.addColorStop(1, "#080c12");
      context.fillStyle = background;
      context.fillRect(0, 0, width, height);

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
        context.strokeStyle = active
          ? `rgba(79, 140, 255, ${0.6 * dim})`
          : `rgba(120, 140, 170, ${0.16 * dim})`;
        context.lineWidth = active ? 1.6 : 1;
        const x1 = screenX(a.x);
        const y1 = screenY(a.y);
        const x2 = screenX(b.x);
        const y2 = screenY(b.y);
        const dx = x2 - x1;
        const dy = y2 - y1;
        const length = Math.sqrt(dx * dx + dy * dy) || 1;
        const bend = Math.min(18, length * 0.12);
        context.beginPath();
        context.moveTo(x1, y1);
        context.quadraticCurveTo(
          (x1 + x2) / 2 - (dy / length) * bend,
          (y1 + y2) / 2 + (dx / length) * bend,
          x2,
          y2
        );
        context.stroke();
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
          context.beginPath();
          context.arc(x, y, pulse, 0, Math.PI * 2);
          context.strokeStyle = "#ffffff";
          context.lineWidth = 2;
          context.stroke();
        } else if (highlighted) {
          context.beginPath();
          context.arc(x, y, r + 4, 0, Math.PI * 2);
          context.strokeStyle = "rgba(255, 255, 255, 0.45)";
          context.lineWidth = 1;
          context.stroke();
        }

        const color = KIND_COLORS[node.kind] || "#888";
        const gradient = context.createRadialGradient(
          x - r * 0.35,
          y - r * 0.35,
          r * 0.2,
          x,
          y,
          r
        );
        gradient.addColorStop(0, mix(color, "#ffffff", 0.45));
        gradient.addColorStop(1, color);
        context.globalAlpha = dimmed ? 0.2 : 1;
        context.shadowColor = color;
        context.shadowBlur = selected || hovered ? 18 : 8;
        context.beginPath();
        context.arc(x, y, r, 0, Math.PI * 2);
        context.fillStyle = gradient;
        context.fill();
        context.shadowBlur = 0;
        context.globalAlpha = 1;

        if (!dimmed && (selected || highlighted || hovered || node.degree >= 5)) {
          const label = truncate(node.label, 26);
          context.font = "11px ui-sans-serif, system-ui, sans-serif";
          if (selected || hovered) {
            const textWidth = context.measureText(label).width;
            context.fillStyle = "rgba(8, 12, 18, 0.85)";
            roundRect(context, x + r + 3, y - 9, textWidth + 10, 18, 5);
            context.fill();
          }
          context.fillStyle = selected ? "#ffffff" : "rgba(220, 230, 240, 0.9)";
          context.fillText(label, x + r + 8, y + 4);
        }
      }

      const hoveredNode = state.hovered ? state.byId.get(state.hovered) : null;
      if (hoveredNode) {
        const label = truncate(hoveredNode.label, 42);
        const sub = `${hoveredNode.kind} \u00b7 ${hoveredNode.degree} connections`;
        context.font = "11px ui-sans-serif, system-ui, sans-serif";
        const boxWidth =
          Math.max(context.measureText(label).width, context.measureText(sub).width) + 16;
        const boxHeight = 38;
        let boxX = screenX(hoveredNode.x) + radius(hoveredNode) + 8;
        let boxY = screenY(hoveredNode.y) - 10;
        boxX = Math.max(8, Math.min(width - boxWidth - 8, boxX));
        boxY = Math.max(8, Math.min(height - boxHeight - 8, boxY));
        context.fillStyle = "rgba(8, 12, 18, 0.92)";
        roundRect(context, boxX, boxY, boxWidth, boxHeight, 6);
        context.fill();
        context.strokeStyle = "rgba(120, 140, 170, 0.35)";
        context.stroke();
        context.fillStyle = "#e6edf3";
        context.fillText(label, boxX + 8, boxY + 15);
        context.fillStyle = "#8b98a5";
        context.fillText(sub, boxX + 8, boxY + 29);
      }
    };

    let frame;
    const loop = () => {
      if (fitRef.current) {
        fitView();
        fitRef.current = false;
      }
      if (reheatRef.current) {
        alphaRef.current = 1;
        reheatRef.current = false;
      }
      simulate();
      draw();
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);

    const onMouseDown = (event) => {
      const pos = pointerPos(event);
      const node = pick(pos.x, pos.y);
      state.moved = false;
      state.dragging = node || null;
      state.panning = !node;
      state.last = pos;
      canvas.style.cursor = "grabbing";
    };

    const onMouseMove = (event) => {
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
      } else if (state.panning && state.moved) {
        view.ox += dx;
        view.oy += dy;
      } else {
        const node = pick(pos.x, pos.y);
        state.hovered = node ? node.id : null;
        canvas.style.cursor = node ? "grab" : "default";
      }
      state.last = pos;
    };

    const onMouseUp = () => {
      if (state.dragging && !state.moved) onSelectRef.current(state.dragging.id);
      state.dragging = null;
      state.panning = false;
      canvas.style.cursor = "default";
    };

    const onWheel = (event) => {
      event.preventDefault();
      const pos = pointerPos(event);
      const before = toWorld(pos.x, pos.y);
      const factor = Math.exp(-event.deltaY * 0.0015);
      view.scale = Math.max(0.2, Math.min(5, view.scale * factor));
      view.ox = pos.x - before.x * view.scale;
      view.oy = pos.y - before.y * view.scale;
    };

    const onDoubleClick = (event) => {
      const pos = pointerPos(event);
      const node = pick(pos.x, pos.y);
      if (!node) return;
      view.scale = 2.2;
      view.ox = canvas.clientWidth / 2 - node.x * view.scale;
      view.oy = canvas.clientHeight / 2 - node.y * view.scale;
      onSelectRef.current(node.id);
    };

    canvas.addEventListener("mousedown", onMouseDown);
    canvas.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
    canvas.addEventListener("wheel", onWheel, { passive: false });
    canvas.addEventListener("dblclick", onDoubleClick);

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      canvas.removeEventListener("mousedown", onMouseDown);
      canvas.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      canvas.removeEventListener("wheel", onWheel);
      canvas.removeEventListener("dblclick", onDoubleClick);
    };
  }, []);

  return <canvas ref={canvasRef} className="graph-canvas" />;
}

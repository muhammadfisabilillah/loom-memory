import { useEffect, useMemo, useRef, useState } from "react";
import GraphCanvas from "./GraphCanvas";
import { KIND_COLORS } from "./colors";
import {
  createProject,
  getContext,
  getGraph,
  getHealth,
  getProjectId,
  getProjects,
  getReport,
  getReview,
  getStats,
  getStatus,
  getToken,
  isShareMode,
  login as apiLogin,
  logout as apiLogout,
  remember,
  reviewMemory,
  searchMemories,
  searchNodes,
  setProjectId,
} from "./api";

const EMPTY_GRAPH = { nodes: [], edges: [] };

const KIND_INFO = {
  Project: { icon: "\u25c8", name: "Project", blurb: "The whole workspace" },
  File: { icon: "\u25a4", name: "File", blurb: "A source file in the project" },
  Symbol: { icon: "\u0192", name: "Symbol", blurb: "A function or class inside a file" },
  Note: { icon: "\u270e", name: "Note", blurb: "A markdown note or document" },
  Memory: { icon: "\u25cf", name: "Memory", blurb: "Something an agent remembered" },
  Topic: { icon: "#", name: "Topic", blurb: "A shared topic or keyword" },
};

const PLAIN_REL_WORDS = {
  IMPORTS: "shared code imports",
  DEFINES: "a function or class definition",
  MENTIONS: "a note that mentions it",
  LINKS_TO: "a link between notes",
  ABOUT: "a memory about it",
  CONTAINS: "project membership",
  FROM: "project ownership",
  VECTOR: "similar meaning",
};

function truncate(text, length = 90) {
  const value = String(text ?? "").replace(/\s+/g, " ");
  return value.length > length ? `${value.slice(0, length - 1)}...` : value;
}

function explain(row) {
  const distance =
    row.distance <= 1 ? "directly connected" : `connected in ${row.distance} hops`;
  const rels = [...new Set(row.via || [])]
    .map((rel) => PLAIN_REL_WORDS[rel] || "another link")
    .filter((rel) => rel !== "similar meaning");
  if (row.via?.includes("VECTOR")) return "similar meaning to the search";
  return rels.length ? `${distance} via ${rels.join(" and ")}` : distance;
}

const KIND_PLURAL = {
  File: { label: "code files", reason: "other files related to this code" },
  Symbol: { label: "functions/classes", reason: "code pieces such as functions or classes" },
  Note: { label: "notes", reason: "project documents that mention this part" },
  Memory: { label: "memories", reason: "things saved about related parts" },
  Topic: { label: "topics", reason: "related themes" },
  Project: { label: "projects", reason: "projects that contain this part" },
};

function summarizeContext(context) {
  const groups = new Map();
  for (const row of context) {
    if (!groups.has(row.kind)) groups.set(row.kind, []);
    groups.get(row.kind).push(row);
  }
  return [...groups.entries()]
    .map(([kind, rows]) => ({
      kind,
      ...(KIND_PLURAL[kind] || { label: kind.toLowerCase(), reason: "a connected part" }),
      count: rows.length,
    }))
    .sort((a, b) => b.count - a.count);
}

const LABEL_MODES = ["auto", "all", "none"];

export default function App() {
  const [graph, setGraph] = useState(EMPTY_GRAPH);
  const [stats, setStats] = useState([]);
  const [freshness, setFreshness] = useState(null);
  const [report, setReport] = useState(null);
  const [reviewItems, setReviewItems] = useState([]);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [loginUser, setLoginUser] = useState("");
  const [loginPass, setLoginPass] = useState("");
  const [loginError, setLoginError] = useState("");
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectIdState] = useState(getProjectId());
  const [selected, setSelected] = useState(null);
  const [context, setContext] = useState([]);
  const [hiddenKinds, setHiddenKinds] = useState(new Set());
  const [cluster, setCluster] = useState(true);
  const [simple, setSimple] = useState(false);
  const [labelMode, setLabelMode] = useState("auto");
  const [fitToken, setFitToken] = useState(0);
  const [reheatToken, setReheatToken] = useState(0);
  const [status, setStatus] = useState("loading graph...");

  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [memoryHits, setMemoryHits] = useState([]);
  const [searching, setSearching] = useState(false);
  const searchRef = useRef(null);

  const [memoryText, setMemoryText] = useState("");
  const [memoryAbout, setMemoryAbout] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);

  const kinds = useMemo(
    () => [...new Set(graph.nodes.map((node) => node.kind))].sort(),
    [graph]
  );

  const effectiveHidden = useMemo(() => {
    const hidden = new Set(hiddenKinds);
    if (simple) {
      hidden.add("Symbol");
      hidden.add("Topic");
    }
    return hidden;
  }, [hiddenKinds, simple]);

  const highlighted = useMemo(
    () => new Set(context.map((row) => `${row.kind}:${row.key}`)),
    [context]
  );

  async function loadAll() {
    try {
      const [graphData, statsData, statusData, reportData, reviewData] = await Promise.all([
        getGraph(),
        getStats().catch(() => []),
        getStatus().catch(() => null),
        getReport().catch(() => null),
        getReview().catch(() => []),
      ]);
      setGraph(graphData);
      setStats(statsData);
      setFreshness(statusData);
      setReport(reportData);
      setReviewItems(reviewData || []);
      setStatus("");
    } catch (error) {
      setStatus(`Could not load the graph: ${error.message}`);
    }
  }

  async function loadProjects() {
    try {
      const rows = await getProjects();
      setProjects(rows);
      if (!getProjectId() && rows.length) {
        setProjectId(rows[0].id);
        setProjectIdState(rows[0].id);
      }
    } catch {
      setProjects([]);
    }
  }

  useEffect(() => {
    (async () => {
      try {
        const health = await getHealth();
        if (health.auth_required && !getToken() && !isShareMode()) {
          setNeedsLogin(true);
          return;
        }
      } catch {
        /* offline/server error: fall through to loadAll's error state */
      }
      loadAll();
      if (!isShareMode()) loadProjects();
    })();
  }, []);

  async function submitLogin(event) {
    event.preventDefault();
    setLoginError("");
    try {
      await apiLogin(loginUser, loginPass);
      setNeedsLogin(false);
      loadAll();
      loadProjects();
    } catch (error) {
      setLoginError("Login failed — check username and password.");
    }
  }

  function switchProject(nextId) {
    setProjectId(nextId);
    setProjectIdState(nextId);
    loadAll();
  }

  async function submitNewProject(event) {
    event.preventDefault();
    const name = window.prompt("New project name:");
    if (!name) return;
    const created = await createProject(name);
    setProjectId(created.id);
    setProjectIdState(created.id);
    await loadProjects();
    loadAll();
  }

  useEffect(() => {
    if (!query.trim()) {
      setResults([]);
      setMemoryHits([]);
      return undefined;
    }
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        const [rows, memories] = await Promise.all([
          searchNodes(query.trim()),
          searchMemories(query.trim()),
        ]);
        setResults(rows);
        setMemoryHits(memories);
      } catch {
        setResults([]);
        setMemoryHits([]);
      } finally {
        setSearching(false);
      }
    }, 180);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === "/") {
        event.preventDefault();
        searchRef.current?.focus();
      } else if (event.key === "Escape") {
        clearSelection();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  async function selectNode(id) {
    const node = graph.nodes.find((item) => item.id === id);
    if (!node) return;
    setSelected(node);
    try {
      const rows = await getContext(node.key);
      setContext(rows);
    } catch {
      setContext([]);
    }
  }

  function clearSelection() {
    setSelected(null);
    setContext([]);
  }

  function toggleKind(kind) {
    setHiddenKinds((current) => {
      const next = new Set(current);
      if (next.has(kind)) next.delete(kind);
      else next.add(kind);
      return next;
    });
  }

  function cycleLabels() {
    setLabelMode((current) => {
      const index = LABEL_MODES.indexOf(current);
      return LABEL_MODES[(index + 1) % LABEL_MODES.length];
    });
  }

  async function saveMemory(event) {
    event.preventDefault();
    if (!memoryText.trim()) return;
    setSaving(true);
    setNotice("");
    try {
      const about = memoryAbout
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
      await remember(memoryText.trim(), about);
      setMemoryText("");
      setMemoryAbout("");
      await loadAll();
      setNotice("Memory saved.");
    } catch (error) {
      setNotice(`Could not save memory: ${error.message}`);
    } finally {
      setSaving(false);
    }
  }

  const selectedInfo = selected ? KIND_INFO[selected.kind] : null;
  const summary = useMemo(() => summarizeContext(context), [context]);

  return (
    <div className="app">
      {needsLogin && (
        <div className="login-overlay">
          <form className="login-card" onSubmit={submitLogin}>
            <h2>Loom</h2>
            <p>Hosted mode — sign in to continue.</p>
            <input
              value={loginUser}
              onChange={(e) => setLoginUser(e.target.value)}
              placeholder="username"
              autoComplete="username"
              required
            />
            <input
              type="password"
              value={loginPass}
              onChange={(e) => setLoginPass(e.target.value)}
              placeholder="password"
              autoComplete="current-password"
              required
            />
            {loginError && <p className="login-error">{loginError}</p>}
            <button type="submit">Sign in</button>
          </form>
        </div>
      )}
      <header className="topbar">
        <div className="brand">
          <span className="logo">&#9672;</span>
          <div className="brand-text">
            <h1>Loom</h1>
            <p>connected context for coding agents</p>
          </div>
        </div>
        <div className="topbar-right">
          {isShareMode() && <span className="stat freshness stale">shared · read-only</span>}
          {!isShareMode() && projects.length > 0 && (
            <select
              className="project-select"
              value={projectId}
              onChange={(e) => switchProject(e.target.value)}
              title="Loom project"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          )}
          {!isShareMode() && getToken() && (
            <button
              type="button"
              className="project-select"
              onClick={() => { apiLogout(); window.location.reload(); }}
              title="Sign out"
            >
              Sign out
            </button>
          )}
          {!isShareMode() && getToken() && (
            <button type="button" className="project-select" onClick={submitNewProject} title="Create project">
              + Project
            </button>
          )}
          <div className="stats">
            {freshness && (
              <span
                className={`stat freshness${freshness.pending_total ? " stale" : ""}`}
                title={
                  freshness.pending_total
                    ? `${freshness.pending_total} file(s) changed since the last ingest — run \`loom ingest .\` or \`loom watch\``
                    : "Graph is up to date with the files on disk"
                }
              >
                {freshness.pending_total
                  ? `${freshness.pending_total} pending change${freshness.pending_total > 1 ? "s" : ""}`
                  : freshness.last_ingest_at
                    ? `updated ${new Date(freshness.last_ingest_at).toLocaleTimeString()}`
                    : "never ingested"}
              </span>
            )}
            {stats.map((row) => (
              <span className="stat" key={row.label}>
                <i
                  className="dot"
                  style={{ background: KIND_COLORS[row.label] || "#888" }}
                />
                {row.label} <b>{row.n}</b>
              </span>
            ))}
          </div>
          {report && (
            <details className="help report">
              <summary title="Graph health report">!</summary>
              <div className="help-body">
                <h4>Graph report</h4>
                <p>
                  <b>{report.cycle_count}</b> circular import(s), <b>{report.orphan_count}</b> orphan file(s)
                </p>
                {report.cycles.slice(0, 5).map((cycle) => (
                  <p key={cycle.join(">")} className="report-cycle">{cycle.join(" → ")}</p>
                ))}
                {report.orphans.slice(0, 10).map((path) => (
                  <p key={path} className="report-cycle">{path}</p>
                ))}
              </div>
            </details>
          )}
          {reviewItems.length > 0 && (
            <details className="help report">
              <summary title="Pending auto-captured memories awaiting review">{reviewItems.length}</summary>
              <div className="help-body">
                <h4>Review queue ({reviewItems.length} pending)</h4>
                <p>Auto-captured memories are hidden from agents until accepted.</p>
                {reviewItems.slice(0, 10).map((item) => (
                  <p key={item.id} className="report-cycle">
                    {item.text}
                    <span className="review-actions">
                      <button type="button" onClick={async () => { await reviewMemory(item.id, "accept"); loadAll(); }}>Accept</button>
                      <button type="button" onClick={async () => { await reviewMemory(item.id, "reject"); loadAll(); }}>Reject</button>
                    </span>
                  </p>
                ))}
              </div>
            </details>
          )}
          <details className="help">
            <summary title="What am I looking at?">?</summary>
            <div className="help-body">
              <h4>What am I looking at?</h4>
              <p>
                Loom maps how the pieces of a project relate: files, the functions
                inside them, notes, and things an agent remembered.
              </p>
              <ul>
                {Object.entries(KIND_INFO).map(([kind, info]) => (
                  <li key={kind}>
                    <i className="dot" style={{ background: KIND_COLORS[kind] || "#888" }} />
                    <b>{info.name}</b> &ndash; {info.blurb}
                  </li>
                ))}
              </ul>
              <p>
                Click a node to see what is connected to it and why. Keyboard:
                <code>/</code> to search, <code>Esc</code> to clear.
              </p>
            </div>
          </details>
        </div>
      </header>

      <main className="layout">
        <section className="canvas-wrap">
          <GraphCanvas
            graph={graph}
            selected={selected}
            highlighted={highlighted}
            hiddenKinds={effectiveHidden}
            cluster={cluster}
            labelMode={labelMode}
            fitToken={fitToken}
            reheatToken={reheatToken}
            onSelect={selectNode}
          />
          {status && <div className="status">{status}</div>}
          <div className="legend">
            {kinds.map((kind) => (
              <button
                key={kind}
                className={`legend-item${effectiveHidden.has(kind) ? " off" : ""}`}
                title={KIND_INFO[kind]?.blurb || kind}
                onClick={() => toggleKind(kind)}
              >
                <i className="dot" style={{ background: KIND_COLORS[kind] || "#888" }} />
                {kind}
              </button>
            ))}
          </div>
          <div className="controls">
            <button onClick={() => setFitToken((value) => value + 1)}>Fit</button>
            <button className={cluster ? "active" : ""} onClick={() => setCluster((value) => !value)}>
              Cluster
            </button>
            <button onClick={() => setReheatToken((value) => value + 1)}>Reheat</button>
            <button onClick={cycleLabels} title="Cycle label visibility">
              Labels: {labelMode}
            </button>
          </div>
          <div className="hint">
            drag to move &middot; scroll to zoom &middot; double-click to focus &middot; / to search
          </div>
        </section>

        <aside className="panel">
          <section className="panel-section">
            <div className="section-head">
              <span className="section-icon">&#9906;</span>
              <h3>Search</h3>
            </div>
            <div className="search">
              <input
                ref={searchRef}
                type="search"
                placeholder="Search a file, symbol, note..."
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                autoComplete="off"
              />
              {query.trim() && (
                <ul className="results">
                  {searching && <li className="muted">searching...</li>}
                  {results.map((row) => (
                    <li
                      key={`${row.kind}:${row.key}`}
                      onClick={() => {
                        setQuery(row.label);
                        selectNode(`${row.kind}:${row.key}`);
                      }}
                    >
                      <span className="dot" style={{ background: KIND_COLORS[row.kind] || "#888" }} />
                      <span className="result-label">{row.label}</span>
                      <span className="kind">{row.kind}</span>
                    </li>
                  ))}
                  {memoryHits.length > 0 && (
                    <li className="results-header">Memories &middot; similar meaning</li>
                  )}
                  {memoryHits.map((memory) => (
                    <li key={memory.id} onClick={() => selectNode(`Memory:${memory.id}`)}>
                      <span className="dot" style={{ background: KIND_COLORS.Memory }} />
                      <span className="result-label">{memory.text}</span>
                      <span className="score">{memory.score.toFixed(2)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="panel-section">
            <div className="section-head">
              <span className="section-icon">&#9673;</span>
              <h3>Selected</h3>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={simple}
                  onChange={(event) => setSimple(event.target.checked)}
                />
                Simple view
              </label>
            </div>
            <div className="selection">
              {selected ? (
                <>
                  <h2>{selected.label}</h2>
                  <div className="meta">
                    {selectedInfo?.name || selected.kind} &middot;{" "}
                    {selectedInfo?.blurb || "part of the project"}
                  </div>
                </>
              ) : (
                <>
                  <h2>Nothing selected</h2>
                  <div className="meta">Click a node in the graph, or search above.</div>
                </>
              )}
            </div>
            {selected && (
              <div className="plain-summary">
                <div className="plain-title">In plain language</div>
                {summary.length ? (
                  <>
                    <p>
                      Loom links parts through <b>relationships</b>, not just matching words.
                      Starting from <b>{selected.label}</b> it found{" "}
                      <b>{context.length} parts</b>:
                    </p>
                    <ul>
                      {summary.map((group) => (
                        <li key={group.kind}>
                          <i
                            className="dot"
                            style={{ background: KIND_COLORS[group.kind] || "#888" }}
                          />
                          <span>
                            <b>
                              {group.count} {group.label}
                            </b>{" "}
                            &ndash; {group.reason}
                          </span>
                        </li>
                      ))}
                    </ul>
                    <p className="plain-hint">
                      Click a result below to jump to that part.
                    </p>
                  </>
                ) : (
                  <p>
                    No other part is connected to <b>{selected.label}</b> yet. Try another
                    file, or save a memory with &ldquo;Remember something&rdquo; first.
                  </p>
                )}
              </div>
            )}
            <ul className="context">
              {context.map((row, index) => (
                <li
                  key={`${row.kind}:${row.key}:${index}`}
                  onClick={() => selectNode(`${row.kind}:${row.key}`)}
                >
                  <span className="dist">{row.distance}</span>
                  <span className="ctx-label">
                    <span className="ctx-title">
                      {KIND_INFO[row.kind]?.icon} {truncate(row.label)}
                    </span>
                    <span className="kind">{row.kind}</span>
                    <span className="via">{explain(row)}</span>
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section className="panel-section">
            <details className="remember">
              <summary>
                <span className="section-icon">&#43;</span>
                <h3>Remember something</h3>
              </summary>
              <form onSubmit={saveMemory}>
                <textarea
                  placeholder="Something an agent learned, e.g. 'The API lives in app/main.py'"
                  value={memoryText}
                  onChange={(event) => setMemoryText(event.target.value)}
                  rows={3}
                />
                <input
                  placeholder="Attach to (comma separated paths or topics)"
                  value={memoryAbout}
                  onChange={(event) => setMemoryAbout(event.target.value)}
                />
                <button type="submit" disabled={saving || !memoryText.trim()}>
                  {saving ? "Saving..." : "Save memory"}
                </button>
                {notice && <div className="notice">{notice}</div>}
              </form>
            </details>
          </section>
        </aside>
      </main>
    </div>
  );
}

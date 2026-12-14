const shareToken = new URLSearchParams(window.location.search).get("share");

export const isShareMode = () => Boolean(shareToken);
export const getToken = () => localStorage.getItem("loom_token");
export const getProjectId = () => localStorage.getItem("loom_project") || "";
export const setProjectId = (id) => {
  if (id) localStorage.setItem("loom_project", id);
  else localStorage.removeItem("loom_project");
};

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token && !shareToken) headers.Authorization = `Bearer ${token}`;
  const project = getProjectId();
  if (project && !shareToken) headers["X-Loom-Project"] = project;
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export const getHealth = () => request("/api/health");
export const getGraph = () =>
  shareToken ? request(`/api/share/${shareToken}/graph`) : request("/api/graph");
export const getStats = () => request("/api/stats");
export const getStatus = () => request("/api/status");
export const getReport = () => request("/api/report");
export const getReview = () => request("/api/review");

export const getContext = (key, limit) =>
  shareToken
    ? request(`/api/share/${shareToken}/context?key=${encodeURIComponent(key)}&limit=${limit}`)
    : request(`/api/context?key=${encodeURIComponent(key)}&limit=${limit}`);

export const searchNodes = (query) => request(`/api/search?q=${encodeURIComponent(query)}`);

export const searchMemories = (query) =>
  request(`/api/memories?q=${encodeURIComponent(query)}&limit=5`);

export const remember = (text, about = []) =>
  request("/api/remember", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, about, project: "loom" }),
  });

export async function login(username, password) {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) throw new Error(await response.text());
  const data = await response.json();
  localStorage.setItem("loom_token", data.token);
  return data;
}

export function logout() {
  localStorage.removeItem("loom_token");
}

export const getProjects = () => request("/api/projects");
export const createProject = (name) =>
  request("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
export const reviewMemory = (id, action) =>
  request(`/api/review/${encodeURIComponent(id)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });

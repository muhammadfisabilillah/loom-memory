async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export const getGraph = () => request("/api/graph");
export const getStats = () => request("/api/stats");
export const getStatus = () => request("/api/status");
export const getReport = () => request("/api/report");
export const getReview = () => request("/api/review");
export const reviewMemory = (id, action) =>
  request(`/api/review/${encodeURIComponent(id)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });

export const getContext = (key, limit = 40) =>
  request(`/api/context?key=${encodeURIComponent(key)}&limit=${limit}`);

export const searchNodes = (query) =>
  request(`/api/search?q=${encodeURIComponent(query)}`);

export const searchMemories = (query) =>
  request(`/api/memories?q=${encodeURIComponent(query)}&limit=5`);

export const remember = (text, about = []) =>
  request("/api/remember", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, about, project: "loom" }),
  });

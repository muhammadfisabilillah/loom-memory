import * as vscode from "vscode";
import { execFile } from "child_process";
import { promisify } from "util";

const execFileAsync = promisify(execFile);

function loomCommand(): { command: string; argsPrefix: string[] } {
  const configured = vscode.workspace.getConfiguration("loom").get<string>("path") || "loom";
  return { command: configured, argsPrefix: [] };
}

async function runLoomJson(args: string[], cwd: string): Promise<any> {
  const { command } = loomCommand();
  try {
    const { stdout } = await execFileAsync(command, args, { cwd, maxBuffer: 10 * 1024 * 1024 });
    return JSON.parse(stdout);
  } catch {
    // Fall back to `python -m loom` when the console script is not on PATH.
    const { stdout } = await execFileAsync("python", ["-m", "loom", ...args], {
      cwd,
      maxBuffer: 10 * 1024 * 1024,
    });
    return JSON.parse(stdout);
  }
}

function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function showListPanel(title: string, bodyHtml: string): void {
  const panel = vscode.window.createWebviewPanel("loomPanel", title, vscode.ViewColumn.Beside, {});
  panel.webview.html = `<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body { font-family: var(--vscode-font-family); padding: 12px; }
li { margin: 6px 0; }
.meta { opacity: .65; font-size: .85em; }
</style></head><body>${bodyHtml}</body></html>`;
}

function terminalFor(folder: vscode.WorkspaceFolder): vscode.Terminal {
  const existing = vscode.window.terminals.find((t) => t.name === "Loom");
  if (existing) {
    existing.show();
    return existing;
  }
  const terminal = vscode.window.createTerminal({ name: "Loom", cwd: folder.uri });
  terminal.show();
  return terminal;
}

async function showContext(uri?: vscode.Uri): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  const target = uri ?? editor?.document.uri;
  const folder = vscode.workspace.getWorkspaceFolder(target ?? editor?.document.uri ?? vscode.Uri.file(""));
  if (!target || !folder) {
    void vscode.window.showWarningMessage("Loom: open a file inside a workspace folder first.");
    return;
  }
  const relative = vscode.workspace.asRelativePath(target, false).replace(/\\/g, "/");
  let rows: Array<Record<string, any>> = [];
  try {
    rows = await runLoomJson(
      ["context", relative, "--query", "", "--json"],
      folder.uri.fsPath,
    );
  } catch (err) {
    void vscode.window.showErrorMessage(
      `Loom: could not run 'loom context'. Install it with: pip install loom-context-graph (${String(err)})`,
    );
    return;
  }

  const panel = vscode.window.createWebviewPanel(
    "loomContext",
    `Loom context — ${relative}`,
    vscode.ViewColumn.Beside,
    {},
  );
  const escape = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const items = rows
    .map((row) => {
      const via = Array.isArray(row.via) ? row.via.join(" › ") : "";
      const label = escape(String(row.label ?? row.key ?? ""));
      return `<li><b>[${escape(String(row.kind))}]</b> ${label} <span class="meta">score ${row.score ?? "?"} · via ${escape(via)}</span></li>`;
    })
    .join("\n");
  panel.webview.html = `<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body { font-family: var(--vscode-font-family); padding: 12px; }
li { margin: 6px 0; }
.meta { opacity: .65; font-size: .85em; }
</style></head><body>
<h2>${escape(relative)}</h2>
${rows.length ? `<ul>${items}</ul>` : "<p>No Loom context found — run <code>loom setup</code> in this folder.</p>"}
</body></html>`;
}

async function askCodebase(): Promise<void> {
  const folder = vscode.workspace.workspaceFolders?.[0];
  if (!folder) {
    void vscode.window.showWarningMessage("Loom: open a workspace folder first.");
    return;
  }
  const question = await vscode.window.showInputBox({
    prompt: "Ask the codebase (Loom answers with cited graph paths)",
    placeHolder: "e.g. What is connected to src/main.py?",
  });
  if (!question?.trim()) {
    return;
  }
  let result: any;
  try {
    result = await runLoomJson(["ask", question.trim(), "--json"], folder.uri.fsPath);
  } catch (err) {
    void vscode.window.showErrorMessage(
      `Loom: could not run 'loom ask'. Install it with: pip install loom-context-graph (${String(err)})`,
    );
    return;
  }
  const evidence: Array<Record<string, any>> = result.evidence ?? [];
  const items = evidence
    .map((row) => {
      const citations = Array.isArray(row.citations) ? row.citations.join(" · ") : "";
      return `<li><b>[${escapeHtml(String(row.kind))}]</b> ${escapeHtml(String(row.label ?? row.key ?? ""))} <span class="meta">cited: ${escapeHtml(citations)}</span></li>`;
    })
    .join("\n");
  const grounded = result.grounded
    ? `<p>Answer grounded in the graph via: ${escapeHtml((result.anchors ?? []).join(", "))}</p>`
    : `<p>No graph anchor in the question — semantic matches only.</p>`;
  showListPanel(
    `Loom ask — ${question.trim().slice(0, 40)}`,
    `<h2>${escapeHtml(question.trim())}</h2>${grounded}${evidence.length ? `<ul>${items}</ul>` : "<p>No evidence found — run Loom: Set Up Project first.</p>"}`,
  );
}

async function showAudit(): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  const target = editor?.document.uri;
  const folder = vscode.workspace.getWorkspaceFolder(target ?? vscode.Uri.file(""));
  if (!target || !folder) {
    void vscode.window.showWarningMessage("Loom: open a file inside a workspace folder first.");
    return;
  }
  const relative = vscode.workspace.asRelativePath(target, false).replace(/\\/g, "/");
  let events: Array<Record<string, any>> = [];
  try {
    events = await runLoomJson(["audit", relative, "--json"], folder.uri.fsPath);
  } catch (err) {
    void vscode.window.showErrorMessage(
      `Loom: could not run 'loom audit'. Install it with: pip install loom-context-graph (${String(err)})`,
    );
    return;
  }
  const items = events
    .map((row) => `<li><b>${escapeHtml(String(row.event))}</b> <span class="meta">${escapeHtml(String(row.at ?? ""))}</span> ${escapeHtml(String(row.text ?? ""))}</li>`)
    .join("\n");
  showListPanel(
    `Loom audit — ${relative}`,
    `<h2>Decision timeline — ${escapeHtml(relative)}</h2>${events.length ? `<ul>${items}</ul>` : "<p>No decisions recorded for this file yet.</p>"}`,
  );
}

export function activate(context: vscode.ExtensionContext): void {
  const folderOf = () => vscode.workspace.workspaceFolders?.[0];

  context.subscriptions.push(
    vscode.commands.registerCommand("loom.showContext", (uri?: vscode.Uri) => void showContext(uri)),
    vscode.commands.registerCommand("loom.ask", () => void askCodebase()),
    vscode.commands.registerCommand("loom.audit", () => void showAudit()),
    vscode.commands.registerCommand("loom.setup", () => {
      const folder = folderOf();
      if (!folder) {
        void vscode.window.showWarningMessage("Loom: open a workspace folder first.");
        return;
      }
      terminalFor(folder).sendText(`${loomCommand().command} setup`);
      void vscode.window.showInformationMessage(
        "Loom: setting up this project (store + ingest) in the Loom terminal.",
      );
    }),
    vscode.commands.registerCommand("loom.captureCommits", () => {
      const folder = folderOf();
      if (!folder) {
        void vscode.window.showWarningMessage("Loom: open a workspace folder first.");
        return;
      }
      const terminal = terminalFor(folder);
      terminal.sendText(`${loomCommand().command} capture --commits 10 --root .`);
      void vscode.window.showInformationMessage(
        "Loom: capturing pending memories from recent commits — review them afterwards.",
      );
    }),
    vscode.commands.registerCommand("loom.reviewPending", () => {
      const folder = folderOf();
      if (!folder) {
        void vscode.window.showWarningMessage("Loom: open a workspace folder first.");
        return;
      }
      terminalFor(folder).sendText(`${loomCommand().command} review`);
    }),
  );
}

export function deactivate(): void {}

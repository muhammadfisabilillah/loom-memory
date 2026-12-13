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

export function activate(context: vscode.ExtensionContext): void {
  const folderOf = () => vscode.workspace.workspaceFolders?.[0];

  context.subscriptions.push(
    vscode.commands.registerCommand("loom.showContext", (uri?: vscode.Uri) => void showContext(uri)),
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

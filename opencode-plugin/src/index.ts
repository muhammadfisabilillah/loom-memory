import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"
import { promisify } from "node:util"

const execFileAsync = promisify(execFile)

interface LoomOptions {
  /** Executable for Loom. Default: `uvx --from loom-context-graph loom` (no pip install needed). */
  loomCommand?: string
  /** Argv prefix when loomCommand is custom, e.g. ["-m", "loom"] with loomCommand "python". */
  loomArgsPrefix?: string[]
  /** Inject a one-line graph summary into the system context once per session. Default: true. */
  autoContext?: boolean
  /** On session idle, feed the transcript tail to `loom capture -` (pending review). Default: false. */
  captureOnIdle?: boolean
}

function loomArgv(options: LoomOptions): string[] {
  if (options.loomCommand) {
    return [options.loomCommand, ...(options.loomArgsPrefix ?? [])]
  }
  return ["uvx", "--from", "loom-context-graph", "loom"]
}

async function runLoom(options: LoomOptions, args: string[], cwd: string, input?: string): Promise<string> {
  const [command, ...prefix] = loomArgv(options)
  const { stdout } = await execFileAsync(command, [...prefix, ...args], {
    cwd,
    timeout: 120_000,
    maxBuffer: 10 * 1024 * 1024,
    ...(input !== undefined ? { input } : {}),
  })
  return stdout
}

function formatAskEvidence(result: any): string {
  const lines: string[] = []
  lines.push(
    result.grounded
      ? `Grounded in graph via: ${(result.anchors ?? []).join(", ")}`
      : "Not graph-anchored — semantic matches only.",
  )
  for (const item of result.evidence ?? []) {
    lines.push(`- [${item.kind}] ${String(item.label ?? item.key)}`)
    for (const citation of item.citations ?? []) {
      lines.push(`  cited: ${citation}`)
    }
  }
  return lines.join("\n")
}

// Best-effort text extraction from session messages of unknown exact shape:
// collect every string value under a property named "text", capped in size.
function transcriptText(messages: unknown): string {
  const parts: string[] = []
  const visit = (node: unknown): void => {
    if (typeof node === "string") return
    if (Array.isArray(node)) {
      for (const item of node) visit(item)
      return
    }
    if (node && typeof node === "object") {
      for (const [key, value] of Object.entries(node as Record<string, unknown>)) {
        if (key === "text" && typeof value === "string") parts.push(value)
        else visit(value)
      }
    }
  }
  visit(messages)
  return parts.join("\n").slice(0, 200_000)
}

export default Plugin.define({
  id: "loom",
  async setup(ctx) {
    const options = (ctx.options ?? {}) as LoomOptions
    const directory = ctx.location.directory

    // Register the Loom MCP server (same tools as `loom install-mcp`).
    // Best-effort: a shape mismatch on some OpenCode version must not
    // take the rest of the plugin down with it.
    try {
      const argv = [...loomArgv(options), "mcp"]
      await ctx.mcp.transform((editor) => {
        if (!editor.get("loom")) {
          editor.set("loom", { type: "local", command: argv })
        }
      })
    } catch {
      // Users can still register Loom manually with `loom install-mcp`.
    }

    await ctx.command.transform((editor) => {
      editor.add({
        name: "loom-ask",
        description: "Ask the codebase via Loom — answer from cited graph evidence",
        execute: async ({ sessionID, prompt, delivery }) => {
          const question = prompt.text.trim()
          let evidence = "(Loom could not be run — is `uvx`/`loom` available?)"
          try {
            const out = await runLoom(options, ["ask", question || "Summarize this project", "--json"], directory)
            evidence = formatAskEvidence(JSON.parse(out))
          } catch {
            // fall through with the unavailable note
          }
          await ctx.session.prompt({
            ...prompt,
            sessionID,
            text:
              `Use only this Loom evidence to answer, citing the graph paths. ` +
              `If the evidence is insufficient, say so plainly.\n\n${evidence}`,
            delivery,
          })
        },
      })
      editor.add({
        name: "loom-setup",
        description: "Set up Loom for this project (store + ingest) and report the result",
        execute: async ({ sessionID, prompt, delivery }) => {
          let output = "(Loom setup could not be run — is `uvx`/`loom` available?)"
          try {
            output = await runLoom(options, ["setup"], directory)
          } catch {
            // fall through with the unavailable note
          }
          await ctx.session.prompt({
            ...prompt,
            sessionID,
            text: `Loom setup output:\n\n${output}\n\nSummarize what was set up and any fix it suggests.`,
            delivery,
          })
        },
      })
    })

    if (options.autoContext !== false) {
      const injected = new Set<string>()
      await ctx.session.hook("context", async (event: any) => {
        const sessionID = String(event.sessionID ?? "__default__")
        if (injected.has(sessionID)) return
        injected.add(sessionID)
        try {
          const out = await runLoom(options, ["status", "--json"], directory)
          const status = JSON.parse(out)
          const counts = status.counts ?? {}
          if (!counts.File) return
          event.system.push({
            type: "text",
            text:
              `Loom graph for this project: ${counts.File ?? 0} files, ${counts.Symbol ?? 0} symbols, ` +
              `${counts.Memory ?? 0} memories; last ingest ${status.last_ingest_at ?? "never"}; ` +
              `${status.pending_total ?? 0} pending file change(s). Prefer the loom ask/context MCP tools ` +
              `for grounded codebase answers and cite graph paths.`,
          })
        } catch {
          // No store yet (or loom unavailable): stay silent, never break the session.
        }
      })
    }

    const controller = new AbortController()
    if (options.captureOnIdle) {
      const capturing = new Set<string>()
      const capturedLengths = new Map<string, number>()
      void (async () => {
        try {
          for await (const event of ctx.event.subscribe({
            types: ["session.idle"],
            signal: controller.signal,
          }) as AsyncIterable<any>) {
            const sessionID = String(event?.properties?.sessionID ?? event?.sessionID ?? "")
            if (!sessionID || capturing.has(sessionID)) continue
            capturing.add(sessionID)
            try {
              const messages = await ctx.session.context({ sessionID })
              const text = transcriptText(messages)
              if (text.length > (capturedLengths.get(sessionID) ?? 0)) {
                capturedLengths.set(sessionID, text.length)
                await runLoom(options, ["capture", "-"], directory, text)
              }
            } catch {
              // Capture is best-effort background work; ignore failures.
            } finally {
              capturing.delete(sessionID)
            }
          }
        } catch {
          // Event stream ended (server shutdown) — nothing to do.
        }
      })()
    }

    return () => controller.abort()
  },
})

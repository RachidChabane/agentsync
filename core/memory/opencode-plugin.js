// Memory recall for OpenCode: adds what the other harnesses remember about the project to the system prompt.
// Plain JS, no build, no dependency. Symlinked into ~/.config/opencode/plugins/ by
// `agentsync apply`. The text comes from `agentsync memory --for opencode` (core/memory),
// so every harness is told the same thing.
//
// One default export serves both plugin APIs: `setup` (OpenCode 2) registers a session
// `context` hook; `server` (OpenCode 1.18.29 and later) returns the system-prompt
// transform. Any failure leaves the prompt untouched.
import { execFile } from "node:child_process"
import { realpathSync } from "node:fs"
import { delimiter, dirname, resolve } from "node:path"
import { fileURLToPath } from "node:url"

const HARNESS = "opencode"
const RECALL_TIMEOUT_MS = 10_000
// The digest is re-read at most this often, so a long session keeps a stable prompt
// while a note another harness writes still reaches the next session.
const REFRESH_MS = 5 * 60_000

// The directory holding the `core` package this file ships in (a checkout or an
// installed copy), so the engine is importable wherever it lives.
const engineRoot = resolve(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..")
const env = { ...process.env,
  PYTHONPATH: [engineRoot, process.env.PYTHONPATH].filter(Boolean).join(delimiter) }

const recall = (directory) =>
  new Promise((done) => {
    execFile("python3", ["-m", "core.agentsync", "memory", "--for", HARNESS, "--cwd", directory],
      { timeout: RECALL_TIMEOUT_MS, env },
      (error, stdout) => done(error ? "" : String(stdout).trim()))
  })

const recallCached = (directory) => {
  let text = "", readAt = 0
  return async () => {
    if (Date.now() - readAt > REFRESH_MS) {
      text = await recall(directory)
      readAt = Date.now()
    }
    return text
  }
}

export default {
  id: "agentsync-memory",
  async setup(ctx) {
    const notes = recallCached(ctx.location.directory)
    await ctx.session.hook("context", async (event) => {
      const text = await notes()
      if (text) event.system.push({ type: "text", text })
    })
  },
  async server({ directory }) {
    const notes = recallCached(directory)
    return {
      "experimental.chat.system.transform": async (_input, output) => {
        const text = await notes()
        if (text) output.system.push(text)
      },
    }
  },
}

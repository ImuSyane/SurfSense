import { readFileSync } from "node:fs"
import { join } from "node:path"

/**
 * Returns the live loopback API URL when a headless service already owns this
 * data directory, or null when Electron should boot its own sidecars.
 */
export async function probeExistingApi(dataDir: string): Promise<string | null> {
  let candidate: string
  try {
    candidate = readFileSync(join(dataDir, "api-url"), "utf8").trim()
  } catch {
    return null
  }
  if (!candidate.startsWith("http://127.0.0.1:") && !candidate.startsWith("http://localhost:")) {
    return null
  }
  try {
    const response = await fetch(`${candidate}/health`, {
      signal: AbortSignal.timeout(1500),
    })
    if (!response.ok) return null
    const body = (await response.json()) as { status?: string }
    return body?.status === "ok" ? candidate : null
  } catch {
    return null
  }
}

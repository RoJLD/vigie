// The one figure of what waits for the owner. The Console counts it and lists it (its GET /api/waiting); Vigie asks for
// the count, passes it on with the Console's address, and never holds an entry nor counts again: a second count, made
// at another hour from other projects, would contradict the list its link opens.
import { join } from "node:path";
import { load } from "./readings.ts";

export const CONSOLE = "http://127.0.0.1:8930/";
const BANDS = ["now", "week", "later"] as const;

export interface Waiting {
  /** read: the Console gave a figure. unread: it is there and has none yet, or its answer is not one. off: no answer. */
  state: "read" | "unread" | "off";
  url: string;
  at?: string | null;
  total?: number;
  bands?: Record<(typeof BANDS)[number], number>;
  /** False when the Console itself doubts its figure (its last read failed, entries are missing). */
  sure?: boolean;
}

// Where the Console is: VIGIE_CONSOLE, else "console" in data/vigie.json, else its usual address on this machine.
export function consoleAddress(root: string, env: NodeJS.ProcessEnv = process.env): string {
  const local = load(join(root, "data", "vigie.json")) ?? {};
  const said = (env.VIGIE_CONSOLE ?? "").trim() || (typeof local.console === "string" ? local.console.trim() : "");
  if (!said || !URL.canParse(said)) return CONSOLE;
  const url = new URL(said);
  // (its root: the link opens it, and the API is under it)
  return /^https?:$/.test(url.protocol) ? `${url.origin}/` : CONSOLE;
}

const isCount = (v: unknown): v is number => Number.isInteger(v) && (v as number) >= 0;

export async function waiting(url: string, ask: typeof fetch = fetch, timeoutMs = 3000): Promise<Waiting> {
  let doc: unknown;
  try {
    const res = await ask(new URL("api/waiting", url), { redirect: "error", signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) return { state: "unread", url };
    doc = await res.json();
  } catch (e) {
    return { state: e instanceof SyntaxError ? "unread" : "off", url };
  }
  const w = (doc && typeof doc === "object" ? doc : {}) as Record<string, unknown>;
  if (w.v !== 1 || !isCount(w.total)) return { state: "unread", url };
  const by = (w.by_band && typeof w.by_band === "object" ? w.by_band : {}) as Record<string, unknown>;
  const [now, week, later] = BANDS.map((b) => (isCount(by[b]) ? by[b] : 0)) as [number, number, number];
  return { state: "read", url, at: typeof w.at === "string" ? w.at : null, total: w.total, bands: { now, week, later }, sure: w.unknown === false };
}

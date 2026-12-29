// The merges the owner asks for from the page. This app merges nothing and has no right to: it writes what was picked in a
// folder of this machine, and another tool answers there with a preview, then with what it did. Off unless
// "merge_requests" in data/vigie.json names that folder (docs/MERGES.md: the files, and who writes which).
//
// A page of another site must not be able to ask for one. So each call has to come from this very page: the address is
// this machine's own, the origin is the address, and the call carries the token this process drew when it started.
import { randomBytes, timingSafeEqual } from "node:crypto";
import { existsSync, linkSync, mkdirSync, readdirSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";

type Json = Record<string, unknown>;
export interface Asked { repo: string; number: number; head: string; explicit: boolean }
export interface Answer { status: 200 | 400 | 403 | 404 | 409; body: Json }

export const MOST = 10; // pull requests in one request: the most the other tool takes
const SOON = 10e3; // an answer starts within this long when the other tool is there
const UNANSWERED = 30 * 60e3; // a request without a preview for this long no longer holds the next one back
const ID = /^[0-9]{14}-[0-9a-f]{8}$/;
const REPO = /^[\w.-]+\/[\w.-]+$/;
const HEAD = /^[0-9a-f]{40}$/;
const commit = (v: unknown): string => (typeof v === "string" && HEAD.test(v) ? v : "");
const HERE = /^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i;

// This machine's setting: the folder, or true for the usual one. Anything else: no merge can be asked.
export function mergeFolder(root: string): string | null {
  const said = file(join(root, "data", "vigie.json"))?.merge_requests;
  if (said === true) return join(homedir(), ".brain", "merge-requests");
  if (typeof said !== "string" || !said.trim()) return null;
  const at = said.trim().replace(/^~(?=[\\/])/, homedir());
  return isAbsolute(at) ? at : null;
}

function file(path: string): Json | null {
  try {
    const value: unknown = JSON.parse(readFileSync(path, "utf8"));
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Json) : null;
  } catch {
    return null;
  }
}

const list = (v: unknown): Json[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Json[]) : []);
const text = (v: unknown): string => (typeof v === "string" ? v : "");
const no = (status: Answer["status"], error: string): Answer => ({ status, body: { error } });

export interface MergeOptions {
  folder: string | null;
  // The pull requests of the last reading, "owner/name#7" to its head: nothing else can be asked for.
  heads: () => Map<string, string>;
  now?: () => number;
}

export class Merges {
  readonly token = randomBytes(24).toString("hex");
  private readonly folder: string | null;
  private readonly heads: () => Map<string, string>;
  private readonly now: () => number;

  constructor({ folder, heads, now = Date.now }: MergeOptions) {
    this.folder = folder;
    this.heads = heads;
    this.now = now;
  }

  // `host`, `origin`: the call's own headers. A name that another site points at this machine is not this machine's.
  mine(host: string | undefined, origin: string | undefined): boolean {
    return Boolean(host && HERE.test(host)) && (origin === undefined || origin.replace(/^https?:\/\//, "") === host);
  }

  allowed(host: string | undefined, origin: string | undefined, token: string | undefined): boolean {
    const given = Buffer.from(token ?? ""), drawn = Buffer.from(this.token);
    return this.folder !== null && origin !== undefined && this.mine(host, origin) && given.length === drawn.length && timingSafeEqual(given, drawn);
  }

  // Where the last request is, for the page. The token goes to this machine's page only.
  state(here: boolean): Json {
    if (!this.folder || !here) return { on: false };
    return { on: true, token: this.token, most: MOST, current: this.current() };
  }

  private path(id: string, what: string): string {
    return join(this.folder ?? "", `${id}.${what}.json`);
  }

  // Whole or not at all, and never over another: a file is written once.
  private write(id: string, what: string, value: Json): boolean {
    const to = this.path(id, what), part = `${to}.${randomBytes(4).toString("hex")}.part`;
    writeFileSync(part, JSON.stringify(value, null, 1) + "\n", { flag: "wx" });
    try {
      linkSync(part, to);
      return true;
    } catch {
      return false;
    } finally {
      unlinkSync(part);
    }
  }

  private last(): string | null {
    if (!this.folder || !existsSync(this.folder)) return null;
    const ids = readdirSync(this.folder).filter((n) => n.endsWith(".request.json")).map((n) => n.slice(0, -".request.json".length)).filter((n) => ID.test(n));
    return ids.sort().at(-1) ?? null;
  }

  current(): Json | null {
    const id = this.last();
    if (!id) return null;
    const request = file(this.path(id, "request")), preview = file(this.path(id, "preview")), result = file(this.path(id, "result"));
    const confirmed = existsSync(this.path(id, "confirm")), stopped = existsSync(this.path(id, "stop"));
    const over = preview ? !(this.now() < Date.parse(text(preview.expires_at))) : false;
    const lines = (from: Json | null) => list(from?.prs).map((p) => ({
      repo: text(p.repo), number: Number(p.number), order: Number(p.order) || 0, verdict: text(p.verdict), state: text(p.state), why_code: text(p.why_code), why: text(p.why),
      main_judged: commit(p.main_judged), main_merged_into: commit(p.main_merged_into),
    }));
    const state = result ? (text(result.state) || "running") : stopped && !confirmed ? "cancelled" : confirmed ? "confirmed" : !preview ? "asked" : over ? "expired" : "preview";
    // Nobody at work: nothing has answered for a while, and the other tool's lock is not there either.
    const since = Date.parse(text((state === "confirmed" ? file(this.path(id, "confirm")) : request)?.at));
    const waits = state === "asked" || state === "confirmed", working = existsSync(join(this.folder ?? "", ".lock"));
    return {
      id, working: waits && working, alone: waits && !working && this.now() - since > SOON, state, stopping: stopped && confirmed, at: text(request?.at), expires_at: text(preview?.expires_at), digest: text(preview?.digest),
      enabled: (preview?.limits as Json | undefined)?.enabled !== false, why: text(result?.why),
      asked: list(request?.repos).flatMap((r) => list(r.prs).map((p) => ({ repo: text(r.repo), number: Number(p.number) }))), prs: lines(result ?? preview),
    };
  }

  // One request at a time: the last one is over, was dropped, or was never answered.
  private busy(): boolean {
    const c = this.current();
    if (!c) return false;
    if (c.state === "asked") return this.now() - Date.parse(String(c.at)) < UNANSWERED;
    return c.state === "preview" || c.state === "confirmed" || c.state === "running";
  }

  ask(body: unknown): Answer {
    if (!this.folder) return no(404, "off");
    const prs = list((body as Json | null)?.prs), known = this.heads(), asked = new Map<string, Asked>();
    for (const p of prs) {
      const repo = text(p.repo), head = text(p.head), number = p.number;
      if (!REPO.test(repo) || !HEAD.test(head) || typeof number !== "number" || !Number.isSafeInteger(number) || number < 1) return no(400, "shape");
      // The commit the page showed is still the one of the last reading: what is asked for is what was seen.
      if (known.get(`${repo}#${number}`) !== head) return no(409, "changed");
      asked.set(`${repo}#${number}`, { repo, number, head, explicit: p.explicit === true });
    }
    if (!asked.size) return no(400, "empty");
    if (asked.size > MOST) return no(400, "too_many");
    if (this.busy()) return no(409, "busy");
    const by = new Map<string, Omit<Asked, "repo">[]>();
    for (const { repo, ...pr } of asked.values()) by.set(repo, [...(by.get(repo) ?? []), pr]);
    const at = new Date(this.now()).toISOString().replace(/\.\d+Z$/, "Z"), id = `${at.replace(/\D/g, "")}-${randomBytes(4).toString("hex")}`;
    mkdirSync(this.folder, { recursive: true });
    this.write(id, "request", { v: 1, id, at, ask: "preview", repos: [...by].map(([repo, list]) => ({ repo, prs: list })) });
    return { status: 200, body: { id } };
  }

  // `digest`: the one of the preview on the screen. Another preview than the one that was read is never confirmed.
  confirm(id: string, digest: unknown): Answer {
    const c = this.open(id);
    if (!c) return no(404, "unknown");
    if (c.state !== "preview") return no(409, c.state === "expired" ? "expired" : "late");
    const preview = file(this.path(id, "preview"));
    if (!preview || !text(preview.digest) || preview.digest !== digest) return no(409, "changed");
    const at = new Date(this.now()).toISOString().replace(/\.\d+Z$/, "Z");
    return this.write(id, "confirm", { v: 1, id, digest: preview.digest, nonce: preview.nonce, at }) ? { status: 200, body: { id } } : no(409, "late");
  }

  // Before the confirmation: dropped. After: the other tool stops once the pull request under way is over.
  stop(id: string): Answer {
    if (!this.open(id)) return no(404, "unknown");
    this.write(id, "stop", { v: 1, id });
    return { status: 200, body: { id } };
  }

  private open(id: string): Json | null {
    const c = ID.test(id) ? this.current() : null;
    return c && c.id === id ? c : null;
  }
}

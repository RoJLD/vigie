// vigie's routes, on any host (the Node server here, a Workers entry later): its API under /api/. The hub's health
// check reads GET /api/health (the manifest's server.health).
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Hono } from "hono";
import { health } from "./health.ts";
import { mergeFolder, Merges } from "./merges.ts";
import { bottlenecksFile, headsOf, readingsDir, readings, unitsSetting, type UnitsSetting } from "./readings.ts";
import { refreshSetting, type Refresh } from "./refresh.ts";
import { consoleAddress, waiting } from "./waiting.ts";

export interface AppOptions {
  // The Console's address, which counts and lists what waits for the owner. Without it: where consoleAddress says.
  console?: string;
  // The folder the collectors write their readings in. Without it: where readingsDir says for this app's folder.
  readings?: string;
  // The state of the units computed elsewhere, read in place of the inventory when recent. Without it: where
  // unitsSetting says for this app's folder; null: none.
  units?: UnitsSetting | null;
  // The ranking of the bottlenecks another tool writes. Without it: where bottlenecksFile says; null: none.
  bottlenecks?: string | null;
  // Reads the departures board again when it is old. Without it: what refreshSetting says for this app's folder.
  refresh?: Refresh;
  // The folder where merges are asked for. Without it: what mergeFolder says for this app's folder; null: none.
  merges?: string | null;
}

// This app's folder: this file is src/app.ts when run from the sources, and dist/server.js once bundled; both are one
// folder below it.
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");

export function createApp(options: AppOptions = {}): Hono {
  const dir = options.readings ?? readingsDir(ROOT);
  const units = options.units === undefined ? unitsSetting(ROOT) : options.units;
  const ranking = options.bottlenecks === undefined ? bottlenecksFile(ROOT) : options.bottlenecks;
  const refresh = options.refresh ?? refreshSetting(ROOT, dir);
  const consoleAt = options.console ?? consoleAddress(ROOT);
  const merges = new Merges({ folder: options.merges === undefined ? mergeFolder(ROOT) : options.merges, heads: () => headsOf(dir) });
  const app = new Hono();
  app.get("/api/health", (c) => c.json(health()));
  // How many things wait for the owner, asked of the Console, and where its list is. Apart from the readings, so that a
  // Console that is off holds nothing up.
  app.get("/api/waiting", async (c) => {
    c.header("Cache-Control", "no-store");
    return c.json(await waiting(consoleAt));
  });
  // Everything the page draws, in one read. It names the owner's repositories and where they are least protected:
  // never kept by the page or a proxy.
  app.get("/api/readings", (c) => {
    c.header("Cache-Control", "no-store");
    return c.json(readings(dir, units, Date.now(), ranking));
  });
  // The page asks while the board is in front; what is started, and whether, is this machine's setting (refresh.ts).
  app.post("/api/departures/refresh", (c) => {
    c.header("Cache-Control", "no-store");
    return c.json({ state: refresh() });
  });
  // The merges asked for from this machine's page (merges.ts): written for another tool, never done here.
  app.get("/api/merges", (c) => {
    c.header("Cache-Control", "no-store");
    return c.json(merges.state(merges.mine(c.req.header("host"), c.req.header("origin"))));
  });
  app.use("/api/merges/*", async (c, next) => {
    c.header("Cache-Control", "no-store");
    if (c.req.method === "GET") return next();
    if (!merges.allowed(c.req.header("host"), c.req.header("origin"), c.req.header("x-vigie-token"))) return c.json({ error: "refused" }, 403);
    return next();
  });
  const sent = (request: { json: () => Promise<unknown> }) => request.json().catch(() => null);
  app.post("/api/merges", async (c) => {
    const { status, body } = merges.ask(await sent(c.req));
    return c.json(body, status);
  });
  app.post("/api/merges/:id/confirm", async (c) => {
    const { status, body } = merges.confirm(c.req.param("id"), ((await sent(c.req)) as { digest?: unknown } | null)?.digest);
    return c.json(body, status);
  });
  app.post("/api/merges/:id/stop", (c) => {
    const { status, body } = merges.stop(c.req.param("id"));
    return c.json(body, status);
  });
  return app;
}

// The departures board read again while someone looks at it. Off unless this machine asks for it: "refresh_minutes" in
// data/vigie.json. The page asks each minute it is in front; this starts the collector only when its reading is older
// than that, never twice at once, never more often than that when it fails, and never more often than the points its last
// pass cost allow (floor_minutes, written by the collector). The page chooses nothing: neither the command nor its
// arguments come from the request.
import { spawn } from "node:child_process";
import { existsSync, openSync, closeSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

export type RefreshState = "off" | "fresh" | "running" | "started";
export type Refresh = () => RefreshState;

// Minutes, when the reading does not say: 20 repositories cost 140 points (measured), and 10 minutes keep the board under
// a fifth of the 5,000 points an hour that everything on the account shares.
const FLOOR = 10;

function floorOf(file: string): number {
  try {
    const said = Number((JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>).floor_minutes);
    return Number.isFinite(said) && said >= 5 ? said : FLOOR;
  } catch {
    return FLOOR;
  }
}

export interface RefreshOptions {
  file: string;
  minutes: number;
  // Starts the collector and calls back once it has ended, however it ended.
  start: (ended: () => void) => void;
  now?: () => number;
}

export function refresher({ file, minutes, start, now = Date.now }: RefreshOptions): Refresh {
  let running = false;
  let tried = -Infinity;
  return () => {
    if (running) return "running";
    const written = existsSync(file) ? statSync(file).mtimeMs : -Infinity;
    if (now() - Math.max(written, tried) < Math.max(floorOf(file), minutes) * 60e3) return "fresh";
    running = true;
    tried = now();
    const ended = () => {
      running = false;
    };
    try {
      start(ended);
    } catch {
      ended(); // it could not even be started: asked again once the period is over
    }
    return "started";
  };
}

// This machine's setting: refresh_minutes, and python when it is not on the PATH under that name.
export function refreshSetting(root: string, dir: string): Refresh {
  let set: Record<string, unknown>;
  try {
    set = JSON.parse(readFileSync(join(root, "data", "vigie.json"), "utf8")) as Record<string, unknown>;
  } catch {
    return () => "off"; // no setting, or one that cannot be read: nothing is started
  }
  const minutes = Number(set.refresh_minutes);
  if (!Number.isFinite(minutes) || minutes <= 0) return () => "off";
  const python = typeof set.python === "string" && set.python.trim() ? set.python.trim() : "python";
  return refresher({
    file: join(dir, "departures.json"),
    minutes,
    start: (ended) => {
      // What it printed, or why it failed, is kept: data/departures.log, the last run only.
      const log = openSync(join(root, "data", "departures.log"), "w");
      const child = spawn(python, [join(root, "collect", "departures.py"), "--out", dir], { cwd: root, stdio: ["ignore", log, log], windowsHide: true, timeout: 10 * 60e3 });
      closeSync(log);
      child.once("error", ended);
      child.once("exit", ended);
    },
  });
}

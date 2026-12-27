// The departures board read again while someone looks at it. Off unless this machine asks for it: "refresh_minutes" in
// data/vigie.json. The page asks each minute it is in front; this starts the collector only when its reading is older
// than that, never twice at once, and never more often than that when it fails. The page chooses nothing: neither the
// command nor its arguments come from the request.
import { spawn } from "node:child_process";
import { existsSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

export type RefreshState = "off" | "fresh" | "running" | "started";
export type Refresh = () => RefreshState;

const FLOOR = 5; // minutes: below this the calls it makes would be felt by everything else that uses the account

export interface RefreshOptions {
  file: string;
  minutes: number;
  // Starts the collector and calls back once it has ended, however it ended.
  start: (ended: () => void) => void;
  now?: () => number;
}

export function refresher({ file, minutes, start, now = Date.now }: RefreshOptions): Refresh {
  const every = Math.max(FLOOR, minutes) * 60e3;
  let running = false;
  let tried = -Infinity;
  return () => {
    if (running) return "running";
    const written = existsSync(file) ? statSync(file).mtimeMs : -Infinity;
    if (now() - Math.max(written, tried) < every) return "fresh";
    running = true;
    tried = now();
    start(() => {
      running = false;
    });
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
      const child = spawn(python, [join(root, "collect", "departures.py"), "--out", dir], { cwd: root, stdio: "ignore", windowsHide: true, timeout: 10 * 60e3 });
      child.once("error", ended);
      child.once("exit", ended);
    },
  });
}

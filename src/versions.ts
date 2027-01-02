// The versions, project by project: the one being prepared, what it holds, what holds it back, the last tag, and the
// version wanted and running on each machine. It joins readings the collectors already left (the release train, the
// publications, the pull requests, the CI's map, the units) and reads nothing itself. What no reading says is null,
// or named in `unread`: never an empty list that would read as « nothing ».
export type Json = Record<string, unknown>;
export type Rows = Json[];

export const rows = (value: unknown): Rows => (Array.isArray(value) ? (value.filter((x) => x && typeof x === "object") as Rows) : []);
export const pick = (from: Json, keys: string[]): Json => Object.fromEntries(keys.map((k) => [k, from[k] ?? null]));

// A unit's place among its repository's versions: the newest version the publications reading holds for the repository
// the unit names (`source`, a hub's reading gives it), and the version whose commit is the one that runs. Only plain
// version tags count (v1.2.0): a product's own family (kit-v1.2.0) is not the version of every unit of its repository.
// `running`: a tag, null when the commit that runs is no version, absent when the reading does not say which commit runs.
const PLAIN_VERSION = /^v?\d+\.\d+\.\d+$/;
const MIN_COMMIT = 7;
export function unitVersion(u: Json, byRepo: Map<string, Json[]>): Json | null {
  const versions = typeof u.source === "string" ? byRepo.get(u.source.toLowerCase()) : undefined;
  if (!versions || !versions.length) return null;
  const run = u.running && typeof u.running === "object" ? (u.running as Json) : {};
  const revision = typeof run.revision === "string" && run.revision ? run.revision : null;
  // A units reading may cut the commit short (a hub's writes ten characters), the publications reading writes it whole:
  // the same commit when one begins with the other. Under MIN_COMMIT characters nothing is said, two commits could match.
  const known = revision && /^[0-9a-f]+$/i.test(revision) && revision.length >= MIN_COMMIT ? revision.toLowerCase() : null;
  const at = known ? versions.find((v) => { const c = String(v.commit).toLowerCase(); return c.length >= MIN_COMMIT && (c.startsWith(known) || known.startsWith(c)); }) : undefined;
  return { newest: versions[0]?.tag ?? null, ...(known ? { running: at ? at.tag : null } : {}) };
}

export function versionsByRepo(p: Json | null): Map<string, Json[]> {
  const out = new Map<string, Json[]>();
  for (const r of rows(p?.repos)) {
    const plain = rows(r.versions).filter((v) => PLAIN_VERSION.test(String(v.tag)) && typeof v.commit === "string")
      .sort((a, b) => (Date.parse(String(b.date)) || 0) - (Date.parse(String(a.date)) || 0));
    if (typeof r.repo === "string" && plain.length) out.set(r.repo.toLowerCase(), plain);
  }
  return out;
}

// "v1.10.0" against "v1.9.2": above zero when the first is the newer.
function compare(a: string, b: string): number {
  const [x, y] = [a, b].map((v) => (v.match(/\d+/g) ?? []).slice(0, 3).map(Number));
  for (let i = 0; i < 3; i++) if ((x![i] ?? 0) !== (y![i] ?? 0)) return (x![i] ?? 0) - (y![i] ?? 0);
  return 0;
}

// The version a pull request's title announces first (« Release v1.2.0 », « 1.2.0: … », « chore: version 1.2.0 »), when
// it is newer than the last tag. A title that only mentions a version further on prepares none, nor one that opens on a
// number and goes on about it (« v1.2.0 read again »): without the word, the number stands alone or before a mark.
const ANNOUNCED = /^(?:[a-z]+(?:\([^)]*\))?:\s*)?(?:(?:release|version)\s+(v?\d+\.\d+\.\d+)(?![\w.])|(v?\d+\.\d+\.\d+)(?=\s*(?:$|[:,(–—]|-\s)))/i;
export function announced(title: unknown, tag: string): string | null {
  const found = ANNOUNCED.exec(String(title ?? "").trim());
  const said = found?.[1] ?? found?.[2];
  return said && (!tag || compare(said, tag) > 0) ? said : null;
}

// A version as the repository writes its tags: « 1.2.0 » after v1.1.0 is v1.2.0.
const asTag = (version: string, tag: string): string => (/^v\d/.test(tag) && /^\d/.test(version) ? `v${version}` : version);

const text = (v: unknown): string => (typeof v === "string" ? v : "");
const key = (v: unknown): string => text(v).toLowerCase();

interface From {
  train: Json | null;
  publications: Json | null;
  tower: Json | null;
  coverage: Json | null;
  inventory: Json | null;
}

// What holds the next version back, each with its kind: a gesture someone owes, a tag not set, its pull request, the CI
// of the default branch.
function holding(w: Json, merged: string | null, pull: Json | null, covered: Json | undefined): Rows {
  const out: Rows = [];
  const owed = w.awaiting && typeof w.awaiting === "object" ? (w.awaiting as Json) : null;
  if (owed) out.push({ kind: "gesture", who: text(owed.who), why: text(owed.reason), tag: text(owed.tag) });
  else if (w.prepared) out.push({ kind: "tag", tag: text(w.prepared), why: "" });
  else if (merged) out.push({ kind: "tag", tag: merged, why: "" });
  if (pull) out.push({ kind: pull.cat === "free" || pull.cat === "ordered" ? "merge" : "pull", number: pull.number, url: text(pull.url), why: text(pull.why) });
  const red = rows(covered?.workflows).filter((f) => f.state === "red" && f.branch === w.default).map((f) => text(f.name));
  if (red.length) out.push({ kind: "ci", why: red.join(", ") });
  return out;
}

export function versions({ train, publications, tower, coverage, inventory }: From): Json | null {
  if (!train) return null;
  const published = versionsByRepo(publications);
  const covered = new Map(rows(coverage?.repos).map((r) => [key(r.repo), r]));
  const units = new Map<string, Rows>();
  for (const u of rows(inventory?.units)) {
    if (!text(u.source)) continue;
    const run = u.running && typeof u.running === "object" ? (u.running as Json) : {};
    const wanted = u.wanted && typeof u.wanted === "object" ? pick(u.wanted as Json, ["kind", "ref"]) : null;
    const list = units.get(key(u.source)) ?? [];
    list.push({ ...pick(u, ["name", "on"]), wanted, state: run.state ?? "unknown", why: text(run.why), version: unitVersion(u, published) });
    units.set(key(u.source), list);
  }
  const projects = rows(train.wagons).map((w) => {
    const repo = key(w.repo), tag = text(w.tag);
    const said = rows(tower?.rows).filter((p) => key(p.repo) === repo && Number(p.number) > 0)
      .map((p) => ({ pull: p, version: announced(p.title, tag) })).filter((p) => p.version);
    const next = said.sort((a, b) => compare(a.version!, b.version!))[0]; // the first to leave
    // merged and not tagged: the pull requests since the tag may hold the version's own
    const left = rows(w.waiting).map((p) => announced(p.title, tag)).filter((v) => v !== null).sort(compare)[0];
    const merged = left ? asTag(left, tag) : null;
    const owed = w.awaiting && typeof w.awaiting === "object" ? text((w.awaiting as Json).tag) : "";
    const out = rows(rows(publications?.repos).find((r) => key(r.repo) === repo)?.versions).find((v) => v.tag === tag);
    return {
      ...pick(w, ["repo", "url", "state", "tag", "tag_age", "signature", "ahead", "since", "held_prs"]),
      next: owed || text(w.prepared) || merged || (next?.version ? asTag(next.version, tag) : null),
      waiting: Array.isArray(w.waiting) ? rows(w.waiting).map((p) => pick(p, ["number", "title"])) : null,
      waiting_cut: Boolean(w.waiting_cut),
      holding: holding(w, merged, next?.pull ?? null, covered.get(repo)),
      // whether the last tag has a published release: null when it was not read
      released: !out || out.release_unread || out.release === undefined ? null : Boolean(out.release && !(out.release as Json).draft && (out.release as Json).published_at),
      units: units.get(repo) ?? [],
      pins: rows(train.pins).filter((p) => key(p.of) === repo).map((p) => pick(p, ["repo", "pinned", "behind", "state"])),
    };
  });
  // units that name no repository tie no machine to a project: as good as not read
  const missing = Object.entries({ tower, coverage, publications, inventory: units.size ? inventory : null }).filter(([, v]) => !v).map(([k]) => k);
  return { at: train.at ?? null, projects, untagged: Array.isArray(train.untagged) ? train.untagged.length : Number(train.untagged ?? 0), unread: missing,
    sources_unread: rows(train.sources).filter((s) => s.error).map((s) => text(s.name)) };
}

// Asking for merges, on the page of this machine: what is picked, the preview another tool answers, the confirmation, then
// what it did. Nothing merges here: the server writes the request (src/merges.ts, docs/MERGES.md). Every text that comes
// from a reading or from an answer goes through esc().
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const $ = (id) => document.getElementById(id);

const WHY = {
  not_open: "elle n’est plus ouverte", head_moved: "un nouveau commit est arrivé depuis ton choix", draft: "c’est un brouillon", conflict: "elle est en conflit avec la branche principale",
  unknown_mergeable: "GitHub n’a pas encore dit si elle peut fusionner : redemande", author: "son auteur n’est pas dans la liste de confiance", base: "elle ne vise pas la branche principale",
  no_full_ci: "les tests complets n’ont pas tourné sur ce commit", full_ci_running: "ses tests complets tournent encore", full_ci_red: "ses tests complets ont échoué",
  full_ci_stale: "ses tests complets datent d’avant un changement qui la touche", not_read: "elle n’est pas encore relue", read_refused: "sa relecture demande une correction",
  read_not_comment: "sa relecture ne mène pas à un commentaire de cette PR", read_other_head: "le commentaire de relecture parle d’un autre commit", read_unsigned: "le commentaire de relecture ne dit pas qui l’a écrit",
  read_own_thread: "elle a été relue par le fil qui l’a écrite", read_author_unknown: "son texte ne dit pas quel fil l’a écrite", too_many_files: "elle change plus de 100 fichiers : à fusionner à la main",
  interrupted: "la passe de fusion s’est interrompue avant de la traiter", bad_request: "la demande n’a pas pu être lue",
  version_not_explicit: "une PR de version doit être choisie elle-même", dependabot_not_explicit: "une PR Dependabot doit être choisie elle-même",
  public_repo: "les dépôts publics ne sont pas encore pris en charge", public_check: "le contrôle public ne passe pas", not_listed: "ce dépôt n’accepte pas la fusion sur demande",
  over_limit: "trop de PR dans une demande", unread: "GitHub n’a pas répondu", not_enabled: "la fusion sur demande n’est pas activée", merge_failed: "GitHub a refusé la fusion", stopped: "arrêtée avant son tour",
  prototype: "elle porte l’étiquette « prototype » : elle n’est jamais fusionnée", labels_unread: "ses étiquettes n’ont pas pu être lues, c’est peut-être un prototype",
  carries_prototype: "elle contient des commits d’une PR prototype encore ouverte", prototypes_unread: "les prototypes ouverts n’ont pas pu être lus, elle en contient peut-être un",
  main_moved: "la version principale a bougé à chaque vérification : redemande", main_unread: "la version principale n’a pas pu être lue juste avant la fusion : redemande",
};
const REFUSED = {
  changed: "Une PR a changé depuis ton choix. Regarde-la, puis redemande.", busy: "Une demande est déjà en cours.", too_many: "Trop de PR dans une demande.", expired: "L’aperçu a expiré. Redemande-le.",
  late: "Cette demande est déjà passée à la suite.", empty: "Aucune PR choisie.",
};
const STATE = { waiting: ["◌", "queued", "attend son tour"], checking: ["◐", "running", "vérification en cours"], merged: ["✓", "green", "fusionnée"], held: ["–", "none", "retenue"], failed: ["✕", "red", "échec"] };
const OPEN = ["asked", "preview", "confirmed", "running"];

/** Why one is held or failed, in words; a code this page does not know is shown as it is. */
export const reason = (p) => (Object.hasOwn(WHY, p.why_code) ? WHY[p.why_code] : p.why_code ? `raison que cette page ne connaît pas (code ${esc(p.why_code)})` : "sans raison donnée");

// A merged one that carries a code: it is merged whatever the code says, and somebody has to look at what follows.
const landed = (p) => {
  const [judged, into] = [p.main_judged, p.main_merged_into].map((c) => String(c || "").slice(0, 8));
  if (p.why_code === "main_at_merge_unread" || (p.why_code === "main_moved_at_merge" && !into)) return "mais la version principale où elle est arrivée n’a pas pu être relue : à contrôler";
  if (p.why_code === "main_moved_at_merge") return `mais sur une version principale plus récente que celle vérifiée${judged ? ` (vérifiée sur ${esc(judged)}, fusionnée sur ${esc(into)})` : ""} : à contrôler`;
  return `avec une remarque que cette page ne connaît pas (code ${esc(p.why_code)}) : à contrôler`;
};
export const toCheck = (p) => p.state === "merged" && Boolean(p.why_code);

/** What became of one: its sign, the sign's colour, and the words. */
export function outcome(p) {
  const [sign, tone, words] = STATE[p.state] || STATE.waiting;
  if (toCheck(p)) return ["▲", "queued", `${words}, ${landed(p)}`];
  return [sign, tone, p.why_code ? `${words}, ${reason(p)}` : words];
}

/** What may be picked. Only a pull request said not to be a prototype: one the reading says nothing of is not offered. */
export const mergeable = (p) => typeof p.head === "string" && p.head.length === 40 && p.state !== "draft" && p.prototype === false;

/**
 * short(repo): its short name. find(repo, number): the pull request of the last reading, or undefined. onChange(): what is
 * picked has changed. onMerged(repo, number): one has just been merged.
 */
export function mergeDesk({ short, find, onChange, onMerged }) {
  const picked = new Map(); // "owner/name#7" to {repo, number, head, explicit}
  const left = new Set(); // the merged ones already shown leaving
  let on = false, token = "", most = 10, current = null, closed = "", told = "", sending = false, drawn = "";
  const key = (repo, number) => `${repo}#${number}`;
  const name = (p) => `${esc(short(p.repo))} #${Number(p.number)}`;
  // While an answer is awaited: is someone there to give it?
  const there = () => (current.alone ? '<p class="t-queued">Pas de réponse : la fenêtre de la passe de fusion ne semble pas ouverte. Ouvre-la, la demande attend.</p>' : current.working ? "<p>La passe de fusion vérifie les PR.</p>" : "<p>En attente de la passe de fusion.</p>");
  const title = (p) => { const x = find(p.repo, p.number); return x ? `<small>${esc(x.title)}</small>` : ""; };
  const button = (act, text, more = "") => `<button class="chip${act === "ask" || act === "confirm" ? " go" : ""}" data-do="${act}"${more}>${text}</button>`;

  async function look() {
    try {
      const r = await fetch("/api/merges", { cache: "no-store" });
      const d = r.ok ? await r.json() : null;
      if (!d) return;
      const first = !on && d.on === true;
      on = d.on === true; token = d.token || ""; most = d.most || 10; current = d.current || null;
      const news = current ? current.prs.filter((p) => p.state === "merged" && !left.has(current.id + key(p.repo, p.number))) : [];
      for (const p of news) {
        left.add(current.id + key(p.repo, p.number));
        picked.delete(key(p.repo, p.number));
        if (!first) onMerged(p.repo, p.number);
      }
      if (first && current && !OPEN.includes(current.state)) closed = current.id; // an old one, over before the page came
      draw();
      if (first || news.length) onChange();
    } catch { /* the server is away: the page keeps what it shows */ }
  }
  async function call(path, body) {
    let ok = false;
    sending = true;
    draw();
    try {
      const r = await fetch("/api/merges" + path, { method: "POST", headers: { "Content-Type": "application/json", "X-Vigie-Token": token }, body: JSON.stringify(body) });
      const said = await r.json().catch(() => ({}));
      ok = r.ok;
      told = ok ? "" : REFUSED[said.error] || "La demande n’est pas partie. Recharge la page et réessaie.";
    } catch { told = "Vigie ne répond pas : rien n’est parti."; }
    sending = false;
    await look();
    draw();
    return ok;
  }

  // ---- the four moments: the basket, the preview, what is under way, what was done
  function basket() {
    if (!picked.size) return "";
    const list = [...picked.values()], over = list.length > most;
    return `<p><b>${list.length} PR choisie${list.length > 1 ? "s" : ""}</b>${over ? `, ${most} au plus par demande` : ""}</p>` +
      `<p>${list.map((p) => `<span class="tchip">${name(p)} <button class="drop" data-drop="${esc(key(p.repo, p.number))}" aria-label="Retirer ${name(p)}">✕</button></span>`).join("")}</p>` +
      `<p>${button("ask", "Demander un aperçu", over || sending ? " disabled" : "")} ${button("clear", "Tout retirer")}</p>` +
      '<p class="meta">L’aperçu ne fusionne rien : il dit ce qui partirait et ce qui retient le reste.</p>';
  }
  function preview() {
    const go = current.prs.filter((p) => p.verdict === "would_merge").sort((a, b) => a.order - b.order), held = current.prs.filter((p) => p.verdict !== "would_merge");
    const m = Math.ceil((Date.parse(current.expires_at) - Date.now()) / 60000), many = go.length > 1;
    const end = !go.length ? `<p>${button("stop", "Fermer")}</p>`
      : !current.enabled ? `<p>La fusion sur demande n’est pas activée sur cette machine : rien ne partira.</p><p>${button("stop", "Fermer")}</p>`
        : `<p class="meta">Chaque PR est revérifiée juste avant sa fusion. Aperçu valable encore ${m > 1 ? `${m} minutes` : "moins d’une minute"}.</p><p>${button("confirm", `Fusionner ${many ? `ces ${go.length} PR` : name(go[0])}`)} ${button("stop", "Annuler")}</p>`;
    return (go.length ? `<p><b>${many ? `Ces ${go.length} PR partiraient, dans cet ordre` : "Cette PR partirait"} :</b></p><ol>${go.map((p) => `<li>${name(p)} ${title(p)}</li>`).join("")}</ol>` : "<p><b>Aucune PR ne peut partir.</b></p>") +
      (held.length ? `<p><b>${held.length > 1 ? "Retenues" : "Retenue"} :</b></p><ul>${held.map((p) => `<li>${name(p)} : ${reason(p)}</li>`).join("")}</ul>` : "") + end;
  }
  function progress() {
    const over = !OPEN.includes(current.state), n = current.prs.length, done = current.prs.filter((p) => p.state === "merged").length;
    const odd = current.prs.filter(toCheck).length, aside = odd ? `, dont ${odd} à contrôler` : "";
    const waits = current.state === "confirmed", off = over && current.prs.some((p) => p.why_code === "not_enabled");
    const head = off ? "La fusion sur demande n’est pas activée : rien n’a été fusionné." : waits ? "Confirmée."
      : !over ? `Fusion en cours : ${done} sur ${n}${aside}.` : done ? `${done} PR fusionnée${done > 1 ? "s" : ""} sur ${n}${aside}.` : n ? "Rien n’a été fusionné." : "La demande n’a pas pu être lue : rien n’a été fusionné.";
    const lines = current.prs.map((p) => { const [sign, tone, words] = outcome(p); return `<li><span class="t-${tone}">${sign}</span> ${name(p)} : ${words}</li>`; });
    return `<p><b>${head}</b></p>${waits ? there() : `<ul>${lines.join("")}</ul>`}<p>${over ? button("hide", "Fermer") : current.stopping ? "Arrêt demandé, après la PR en cours." : button("stop", "Arrêter après la PR en cours")}</p>`;
  }
  function draw() {
    const shown = on && current && current.id !== closed && current.state !== "cancelled";
    const body = !on ? "" : !shown ? basket()
      : current.state === "asked" ? `<p><b>Aperçu demandé pour ${current.asked.length} PR.</b></p>${there()}<p>${button("stop", "Annuler")}</p>`
        : current.state === "preview" ? preview()
          : current.state === "expired" ? `<p><b>L’aperçu a expiré :</b> rien n’a été fusionné.</p><p>${button("hide", "Fermer")}</p>` : progress();
    const inner = on && told ? `<p class="t-red">${told}</p>${body}` : body;
    if (inner === drawn) return; // the focus stays where it is
    drawn = inner;
    $("depmerge").hidden = !inner;
    $("depmerge").innerHTML = inner ? "<h3>Fusionner</h3>" + inner : "";
  }

  $("depmerge").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || sending) return;
    const act = b.dataset.do;
    if (b.dataset.drop) { picked.delete(b.dataset.drop); draw(); onChange(); }
    else if (act === "clear") { picked.clear(); told = ""; draw(); onChange(); }
    else if (act === "hide") { closed = current.id; told = ""; draw(); }
    else if (act === "ask") call("", { prs: [...picked.values()] }).then((ok) => { if (ok) { picked.clear(); draw(); onChange(); } });
    else if (act === "confirm") call(`/${current.id}/confirm`, { digest: current.digest });
    else if (act === "stop") call(`/${current.id}/stop`, {});
  });

  setInterval(() => { if (on && !document.hidden && current && OPEN.includes(current.state)) look(); }, 3000);
  look();

  const can = (p) => on && mergeable(p);
  return {
    on: () => on,
    can,
    has: (repo, number) => picked.has(key(repo, number)),
    /** One pull request picked itself, or put back. */
    toggle(repo, p) {
      const k = key(repo, p.number);
      if (picked.has(k)) picked.delete(k); else if (can(p)) picked.set(k, { repo, number: p.number, head: p.head, explicit: true });
      told = "";
      draw(); onChange();
    },
    /** A zone: only what is ready, and not as picked one by one, so that a version's pull request stays out. */
    zone(repos) {
      const all = repos.flatMap((r) => (r.prs || []).filter((p) => p.zone === "ready" && can(p)).map((p) => [r.repo, p]));
      for (const [repo, p] of all) if (!picked.has(key(repo, p.number))) picked.set(key(repo, p.number), { repo, number: p.number, head: p.head, explicit: false });
      told = all.length ? "" : "Aucune PR n’est prête ici : il manque des tests complets ou une relecture.";
      draw(); onChange();
    },
    /** A new reading: what changed since it was picked is put back, so that nothing goes that was not seen. */
    follow() {
      for (const [k, p] of picked) { const x = find(p.repo, p.number); if (!x || x.head !== p.head) picked.delete(k); }
      draw();
      look();
    },
  };
}

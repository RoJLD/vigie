// The Tendances view: small charts, one figure each, one value a day (docs/collect/TRENDS.md). A day without a value
// is a hole in the line. Each chart says its figures in words too, and a folded table gives every value.

const esc = (/** @type {unknown} */ s) => String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const DAY = 86400e3, W = 300, H = 84, PAD = 6;

/** @param {number | null | undefined} v @param {string} unit @returns {string} */
export function said(v, unit) {
  if (v == null) return "non relevé";
  const num = (/** @type {number} */ x) => String(Math.round(x * 10) / 10).replace(".", ",");
  if (unit === "min") return v < 90 ? `${num(Math.round(v))} min` : v < 2880 ? `${num(v / 60)} h` : `${num(v / 1440)} j`;
  return num(v) + (unit ? " " + unit : "");
}

// The last value against the one a week before (the nearest day read at least seven days earlier), in words.
/** @param {any} s @returns {{text: string, tone: string}} */
export function change(s) {
  const read = (s.points || []).filter((/** @type {any} */ p) => p[1] != null);
  const last = read[read.length - 1];
  if (!last) return { text: "", tone: "--muted" };
  const before = read.filter((/** @type {any} */ p) => Date.parse(last[0]) - Date.parse(p[0]) >= 7 * DAY).pop();
  if (!before) return { text: "moins d'une semaine de relevés", tone: "--muted" };
  const gap = last[1] - before[1], days = Math.round((Date.parse(last[0]) - Date.parse(before[0])) / DAY);
  if (!gap) return { text: `comme il y a ${days} jours`, tone: "--muted" };
  const good = gap > 0 === (s.better === "up");
  return { text: `${gap > 0 ? "▲" : "▼"} ${said(Math.abs(gap), s.unit)} de ${gap > 0 ? "plus" : "moins"} qu'il y a ${days} jours, ${good ? "mieux" : "moins bien"}`, tone: good ? "--c-free" : "--c-hold" };
}

// Where each point falls, the scale from zero; `lines` are the runs of days that follow each other without a hole.
/** @param {any[]} points @returns {{dots: {x: number, y: number, day: string, value: number}[], lines: string[], max: number}} */
export function shape(points) {
  const first = Date.parse(points[0]?.[0]), span = Math.max(DAY, Date.parse(points[points.length - 1]?.[0]) - first);
  const max = Math.max(1, ...points.map((p) => p[1] ?? 0));
  /** @type {any[]} */ const dots = []; const runs = /** @type {any[][]} */ ([[]]);
  let before = NaN;
  for (const [day, value] of points) {
    const at = Date.parse(day);
    if (value == null || at - before > DAY) runs.push([]);
    before = value == null ? NaN : at;
    if (value == null) continue;
    const dot = { x: Math.round((PAD + (W - 2 * PAD) * (at - first) / span) * 10) / 10, y: Math.round((H - PAD - (H - 2 * PAD) * value / max) * 10) / 10, day, value };
    dots.push(dot);
    runs[runs.length - 1]?.push(dot);
  }
  return { dots, max, lines: runs.filter((r) => r.length).map((r) => r.map((d) => `${d.x},${d.y}`).join(" ")) };
}

const date = (/** @type {string} */ d) => new Date(d + "T12:00:00Z").toLocaleDateString("fr-FR", { day: "numeric", month: "short" });

/** @param {any} s @param {number} i @returns {string} */
function figure(s, i) {
  const { dots, lines, max } = shape(s.points), last = dots[dots.length - 1], moved = change(s);
  if (!last) return "";
  const label = `${s.title} : ${said(last.value, s.unit)} le ${date(last.day)}. ${moved.text}`;
  return `<figure class="trend"><figcaption>${esc(s.title)}</figcaption><div class="trendnow"><span class="num">${esc(said(last.value, s.unit))}</span> <span class="meta" style="color:var(${moved.tone})">${esc(moved.text)}</span></div>` +
    `<svg viewBox="0 0 ${W} ${H}" data-trend="${i}" role="img" tabindex="0" aria-label="${esc(label)}"><line class="base" x1="0" x2="${W}" y1="${H - PAD}" y2="${H - PAD}"/>` +
    lines.map((l) => (l.includes(" ") ? `<polyline points="${l}"/>` : `<circle r="2.5" cx="${l.split(",")[0]}" cy="${l.split(",")[1]}"/>`)).join("") +
    `<line class="cross" y1="0" y2="${H - PAD}" hidden/><circle class="end" r="4" cx="${last.x}" cy="${last.y}"/></svg>` +
    `<div class="meta trendfoot"><span>${esc(date(s.points[0][0]))}</span><span data-trendsaid="${i}">au plus haut : ${esc(said(max, s.unit))}</span><span>${esc(date(s.points[s.points.length - 1][0]))}</span></div>` +
    `<details><summary>Valeurs</summary><div class="scroll"><table>${s.points.slice().reverse().map((/** @type {any} */ p) => `<tr><td>${esc(date(p[0]))}</td><td class="num">${esc(said(p[1], s.unit))}</td></tr>`).join("")}</table></div></details></figure>`;
}

export function trendsBoard() {
  const el = (/** @type {string} */ id) => /** @type {HTMLElement} */ (document.getElementById(id));
  return {
    /** @param {any} t */
    draw(t) {
      const list = el("trendlist");
      el("trend-panel").hidden = !t;
      if (!t) return;
      const series = t.series || [], groups = [...new Set(series.map((/** @type {any} */ s) => s.group))];
      list.innerHTML = groups.map((g) => `<h3 class="arrhead">${esc(g)}</h3><div class="trends">${series.map((/** @type {any} */ s, /** @type {number} */ i) => (s.group === g ? figure(s, i) : "")).join("")}</div>`).join("") ||
        '<p class="meta">Aucune valeur gardée pour l\'instant : la première vient avec la prochaine collecte.</p>';
      el("trendnote").textContent = `Une valeur par jour, la dernière lue, sur ${t.days || 90} jours au plus. Un trou dans la ligne : ce jour-là n'a pas été relevé en entier.`;
      for (const svg of list.querySelectorAll("svg[data-trend]")) {
        const i = Number(svg.getAttribute("data-trend")), s = series[i], { dots, max } = shape(s.points);
        const out = /** @type {HTMLElement} */ (list.querySelector(`[data-trendsaid="${i}"]`));
        const cross = /** @type {Element} */ (svg.querySelector(".cross")), end = /** @type {Element} */ (svg.querySelector(".end"));
        let at = dots.length - 1;
        const show = (/** @type {number} */ k) => {
          at = Math.max(0, Math.min(dots.length - 1, k));
          const d = dots[at];
          if (!d) return;
          cross.removeAttribute("hidden"); cross.setAttribute("x1", String(d.x)); cross.setAttribute("x2", String(d.x));
          end.setAttribute("cx", String(d.x)); end.setAttribute("cy", String(d.y));
          out.textContent = `${date(d.day)} : ${said(d.value, s.unit)}`;
        };
        const leave = () => { show(dots.length - 1); cross.setAttribute("hidden", ""); out.textContent = `au plus haut : ${said(max, s.unit)}`; };
        svg.addEventListener("pointermove", (e) => {
          const box = svg.getBoundingClientRect(), x = (/** @type {PointerEvent} */ (e).clientX - box.left) * W / box.width;
          show(dots.reduce((best, d, k) => (Math.abs(d.x - x) < Math.abs((dots[best]?.x ?? 0) - x) ? k : best), 0));
        });
        svg.addEventListener("pointerleave", leave);
        svg.addEventListener("blur", leave);
        svg.addEventListener("keydown", (e) => {
          const step = { ArrowLeft: -1, ArrowRight: 1 }[/** @type {KeyboardEvent} */ (e).key];
          if (step) { e.preventDefault(); show(at + step); }
        });
      }
    },
  };
}

/* Chat2SQL Studio — frontend (tanpa framework, tanpa build step). Bicara ke web/server.py. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const S = {                 // state aplikasi
  meta: null,
  db: null,
  tables: [],
  mode: "direct",           // "direct" | "rewrite"
  chatState: {},
  selectedTable: null,
  relations: [],
  positions: {},            // posisi kartu diagram per database (setelah digeser)
  zoom: 1,
};

// ------------------------------------------------------------------ utilitas

async function api(path, body) {
  const opt = body instanceof FormData ? { method: "POST", body }
    : body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  let res;
  try { res = await fetch(path, opt); }
  catch { throw new Error("Server Chat2SQL tidak bisa dihubungi. Apakah web/server.py masih berjalan?"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
  return data;
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** Markdown kecil dari pesan status backend: **tebal**, *miring*, `kode`. */
function md(s) {
  return esc(s || "")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[\s(])\*([^*]+)\*/g, "$1<i>$2</i>")
    .replace(/(^|[\s(])_([^_]+)_/g, "$1<i>$2</i>");
}

function kindOf(status) {
  if (!status) return "info";
  if (status.startsWith("✅")) return "ok";
  if (status.startsWith("🤔")) return "warn";
  if (/^(🛡|⚠|🔌)/u.test(status)) return "error";
  return "info";
}

function toast(text, kind = "ok") {
  const t = document.createElement("div");
  t.className = `toast ${kind === "error" ? "error" : ""}`;
  t.innerHTML = md(text);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 4200);
}

async function busy(btn, fn) {
  btn.classList.add("loading");
  btn.disabled = true;
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); }
  finally { btn.classList.remove("loading"); btn.disabled = false; }
}

const icon = (id) => `<svg><use href="#i-${id}"/></svg>`;

// ------------------------------------------------------------------ SQL highlight

const KW = "SELECT|FROM|WHERE|AND|OR|NOT|IN|IS|NULL|AS|ON|JOIN|INNER|LEFT|RIGHT|OUTER|FULL|CROSS|GROUP|BY|ORDER|" +
  "HAVING|LIMIT|OFFSET|DISTINCT|UNION|ALL|INTERSECT|EXCEPT|WITH|CASE|WHEN|THEN|ELSE|END|ASC|DESC|LIKE|BETWEEN|EXISTS|" +
  "INSERT|UPDATE|DELETE|DROP|CREATE|TABLE|INTO|VALUES|SET|ALTER";
const FN = "COUNT|SUM|AVG|MIN|MAX|ROUND|LOWER|UPPER|LENGTH|SUBSTR|STRFTIME|DATE|COALESCE|IFNULL|CAST|ABS";
const TOKEN = new RegExp(`('(?:[^']|'')*'?)|("(?:[^"]|"")*"?)|(--[^\\n]*)|\\b(\\d+(?:\\.\\d+)?)\\b|\\b(${FN})(?=\\s*\\()|\\b(${KW})\\b`, "gi");

function highlight(sql) {
  let out = "", last = 0;
  for (const m of sql.matchAll(TOKEN)) {
    out += esc(sql.slice(last, m.index));
    const [t] = m;
    const cls = m[1] ? "str" : m[2] ? "" : m[3] ? "op" : m[4] ? "num" : m[5] ? "fn" : "kw";
    out += cls ? `<span class="tok-${cls}">${esc(t)}</span>` : esc(t);
    last = m.index + t.length;
  }
  return out + esc(sql.slice(last));
}

const editor = $("#sql");
function syncEditor() {
  const v = editor.value;
  $("#highlight").innerHTML = highlight(v) + "\n";
  $("#gutter").textContent = Array.from({ length: Math.max(1, v.split("\n").length) }, (_, i) => i + 1).join("\n");
}
function setSQL(sql) { editor.value = sql || ""; syncEditor(); }

// ------------------------------------------------------------------ grid hasil

function gridHTML(result, types = {}) {
  const { columns, data } = result;
  if (!data.length) {
    return `<div class="empty">${icon("table")}<p>Query berhasil, tetapi tidak ada baris yang cocok.</p></div>`;
  }
  const head = columns.map((c) => `<th>${esc(c)}${types[c] ? `<span class="th-type">${esc(types[c])}</span>` : ""}</th>`).join("");
  const rows = data.map((r, i) => `<tr><td class="rownum">${i + 1}</td>${r.map((v) =>
    v === null ? `<td class="null">NULL</td>`
      : typeof v === "number" ? `<td class="num">${esc(v)}</td>`
      : `<td title="${esc(v)}">${esc(v)}</td>`).join("")}</tr>`).join("");
  return `<table class="grid"><thead><tr><th class="rownum">#</th>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}

function showResult(status, result) {
  const st = $("#status");
  const kind = kindOf(status);
  if (result) {
    st.className = `status ${kind === "ok" ? "ok" : ""}`;
    st.innerHTML = md(status);
    $("#grid").innerHTML = gridHTML(result);
  } else {
    st.className = "status";
    st.textContent = "";
    $("#grid").innerHTML = status
      ? `<div class="notice ${kind === "ok" ? "info" : kind}">${md(status)}</div>`
      : `<div class="empty">${icon("table")}<p>Tulis pertanyaan di atas atau jalankan SQL untuk melihat hasilnya.</p></div>`;
  }
}

function showLoading(text) {
  $("#status").className = "status";
  $("#status").textContent = text;
  $("#grid").innerHTML = `<div class="skeleton"><div></div><div></div><div></div><div></div></div>`;
}

// ------------------------------------------------------------------ meta & schema

async function loadMeta(selectId) {
  const m = await api("/api/meta");
  S.meta = m;
  const dbSel = $("#db-select");
  dbSel.innerHTML = m.databases.map((d) => `<option value="${esc(d.id)}">${esc(d.label)}${d.upload ? " (upload)" : ""}</option>`).join("");
  $("#model").innerHTML = m.models.map((x) => `<option value="${esc(x.id)}" title="${esc(x.info)}">${esc(x.id)}</option>`).join("");
  $("#rewriter").innerHTML = m.rewriters.map((x) => `<option value="${esc(x)}">${esc(x)}</option>`).join("");
  $("#approach").innerHTML = m.approaches.map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
  $("#ollama-dot").className = `dot ${m.ollama ? "on" : "off"}`;
  $("#ollama-text").textContent = m.ollama ? "Ollama terhubung" : "Ollama tidak menyala";
  const target = selectId || S.db || m.databases[0]?.id;
  dbSel.value = target;
  await selectDB(target);
}

async function selectDB(id) {
  S.db = id;
  const opt = $("#db-select").selectedOptions[0];
  $("#crumb-db").textContent = opt ? opt.textContent : id;
  const { tables, relations, examples } = await api(`/api/schema/${encodeURIComponent(id)}`);
  S.tables = tables;
  S.relations = relations || [];
  S.selectedTable = null;
  renderTables();
  renderExamples(examples);
  resetChat();
  showResult("", null);
  setSQL("");
  $("#rewrite-row").hidden = true;
  resetTableView();
  if ($("#view-schema").classList.contains("active")) renderSchema();
}

function renderTables() {
  $("#table-count").textContent = S.tables.length;
  $("#tables").innerHTML = S.tables.map((t) => `
    <li class="t-item" data-table="${esc(t.name)}">
      <button class="t-row" data-open="${esc(t.name)}">
        <span class="chev-btn" data-toggle="${esc(t.name)}" title="Tampilkan kolom">${icon("chevron").replace("<svg>", '<svg class="chev">')}</span>
        ${icon("table").replace("<svg>", '<svg class="t-icon">')}
        <span class="t-name">${esc(t.name)}</span>
        <span class="t-rows">${t.rows.toLocaleString("id-ID")}</span>
      </button>
      <ul class="t-cols">${t.columns.map((c) => `
        <li><span class="c-name">${c.pk ? icon("key") : ""}${esc(c.name)}</span><span class="c-type">${esc(c.type || "—")}</span></li>`).join("")}
      </ul>
    </li>`).join("");
}

function renderExamples(examples) {
  const chips = examples.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("");
  $("#examples").innerHTML = chips;
  $("#examples").hidden = !examples.length;
  $("#chat-examples").innerHTML = chips;
}

// ------------------------------------------------------------------ navigasi

const VIEW_NAMES = { sql: "SQL Editor", table: "Table Editor", schema: "Diagram Skema", chat: "Percakapan" };
function showView(name) {
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  $$(".rail-btn[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  $("#crumb-view").textContent = VIEW_NAMES[name];
  $("#sidebar").classList.remove("open");
  if (name === "chat") $("#chat-input").focus();
  if (name === "schema") renderSchema();
}

// ------------------------------------------------------------------ SQL editor + AI

async function ask() {
  const q = $("#question").value.trim();
  if (!q) { $("#question").focus(); return; }
  const btn = $("#ask-btn");
  if (S.mode === "direct") {
    await busy(btn, async () => {
      showLoading(`${$("#model").value} sedang menulis SQL…`);
      const r = await api("/api/ask", { db: S.db, question: q, model: $("#model").value, gate: $("#gate").checked });
      setSQL(r.sql);
      showResult(r.status, r.result);
    });
  } else {
    await busy(btn, async () => {
      showLoading(`${$("#rewriter").value} sedang menulis ulang pertanyaan…`);
      $("#rewrite-row").hidden = false;
      $("#rewritten").value = "";
      const r = await api("/api/rewrite", { db: S.db, text: q, rewriter: $("#rewriter").value });
      $("#rewritten").value = r.question;
      if (!r.question) { setSQL(""); showResult(r.status, null); return; }
      await generateFromRewrite(true);
    });
  }
}

async function generateFromRewrite(inner = false) {
  const q = $("#rewritten").value.trim();
  if (!q) { $("#rewritten").focus(); return; }
  const work = async () => {
    showLoading(`${$("#model").value} sedang menulis SQL…`);
    const g = await api("/api/generate", { db: S.db, question: q, model: $("#model").value });
    setSQL(g.sql);
    if (!g.sql) { showResult(g.status, null); return; }
    await runSQL();
  };
  return inner ? work() : busy($("#gen-from-rw"), work);
}

async function runSQL() {
  const sql = editor.value.trim();
  if (!sql) { toast("Belum ada query untuk dijalankan.", "error"); return; }
  const r = await api("/api/run", { db: S.db, sql });
  showResult(r.status, r.result);
}

// ------------------------------------------------------------------ Table editor

function resetTableView() {
  $("#tv-name").textContent = "Pilih tabel";
  $("#tv-meta").textContent = "Klik nama tabel di panel kiri untuk melihat isinya.";
  $("#tv-cols").innerHTML = "";
  $("#tv-open-sql").disabled = true;
  $("#tv-grid").innerHTML = `<div class="empty">${icon("table")}<p>Belum ada tabel yang dipilih.</p></div>`;
}

async function openTable(name) {
  const t = S.tables.find((x) => x.name === name);
  if (!t) return;
  S.selectedTable = t;
  $$(".t-row").forEach((r) => r.classList.toggle("selected", r.dataset.open === name));
  showView("table");
  $("#tv-name").textContent = t.name;
  $("#tv-meta").textContent = `${t.rows.toLocaleString("id-ID")} baris · ${t.columns.length} kolom` +
    (t.rows > 100 ? " · menampilkan 100 baris pertama" : "");
  $("#tv-cols").innerHTML = t.columns.map((c) =>
    `<span class="col-chip">${c.pk ? icon("key") : ""}<b>${esc(c.name)}</b>${esc(c.type || "")}</span>`).join("");
  $("#tv-open-sql").disabled = false;
  $("#tv-grid").innerHTML = `<div class="skeleton"><div></div><div></div><div></div></div>`;
  try {
    const r = await api(`/api/table/${encodeURIComponent(S.db)}/${encodeURIComponent(name)}`);
    const types = Object.fromEntries(t.columns.map((c) => [c.name, c.type]));
    $("#tv-grid").innerHTML = r.result ? gridHTML(r.result, types) : `<div class="notice error">${md(r.status)}</div>`;
  } catch (e) {
    $("#tv-grid").innerHTML = `<div class="notice error">${md(e.message)}</div>`;
  }
}

// ------------------------------------------------------------------ Diagram skema

const CARD_W = 260, HEAD_H = 40, ROW_H = 28, GAP_X = 130, GAP_Y = 48, PAD = 40;

function cardHeight(t) { return HEAD_H + t.columns.length * ROW_H; }

/** Tata letak otomatis: tabel yang tidak merujuk tabel lain di kolom kiri, perujuknya di kanan. */
function autoLayout() {
  const refs = {};
  S.tables.forEach((t) => { refs[t.name] = new Set(); });
  S.relations.forEach((r) => { if (r.from_table !== r.to_table) refs[r.from_table]?.add(r.to_table); });
  const layer = {};
  const depth = (n, seen = new Set()) => {
    if (n in layer) return layer[n];
    if (seen.has(n)) return 0;                       // siklus: hentikan
    seen.add(n);
    const parents = [...(refs[n] || [])];
    return (layer[n] = parents.length ? 1 + Math.max(...parents.map((p) => depth(p, seen))) : 0);
  };
  S.tables.forEach((t) => depth(t.name));
  const cols = [];
  S.tables.forEach((t) => { (cols[layer[t.name]] ||= []).push(t); });
  const pos = {};
  cols.forEach((list, i) => {
    if (i > 0) {   // urutkan berdasarkan posisi tabel yang dirujuk supaya garis jarang bersilangan
      const key = (t) => { const ys = [...refs[t.name]].map((p) => pos[p]?.y ?? 0); return ys.length ? ys.reduce((a, b) => a + b) / ys.length : 0; };
      list.sort((a, b) => key(a) - key(b));
    }
    let y = PAD;
    list.forEach((t) => { pos[t.name] = { x: PAD + i * (CARD_W + GAP_X), y }; y += cardHeight(t) + GAP_Y; });
  });
  return pos;
}

function renderSchema() {
  const stage = $("#schema-stage");
  $$(".s-card", stage).forEach((c) => c.remove());
  const nRel = S.relations.length, nInf = S.relations.filter((r) => r.inferred).length;
  $("#schema-meta").textContent = `${S.tables.length} tabel · ${nRel} relasi` +
    (nInf ? ` (${nInf} ditebak dari nama kolom karena tidak ada FOREIGN KEY)` : "");
  if (!S.tables.length) return;
  const pos = (S.positions[S.db] ||= autoLayout());
  const fkCols = new Set(S.relations.map((r) => `${r.from_table}.${r.from_column}`));
  for (const t of S.tables) {
    const card = document.createElement("div");
    card.className = "s-card";
    card.dataset.table = t.name;
    card.style.left = `${pos[t.name].x}px`;
    card.style.top = `${pos[t.name].y}px`;
    card.innerHTML = `
      <div class="s-head" title="Klik dua kali untuk membuka isi tabel">${icon("table")}<b>${esc(t.name)}</b><span>${t.rows.toLocaleString("id-ID")} baris</span></div>
      ${t.columns.map((c) => {
        const fk = fkCols.has(`${t.name}.${c.name}`);
        return `<div class="s-col ${c.pk ? "pk" : ""} ${fk ? "fk" : ""}" data-col="${esc(c.name)}">
          <span class="s-ico">${c.pk ? icon("key") : fk ? icon("link") : ""}</span>
          <span class="s-name">${esc(c.name)}</span><span class="s-type">${esc(c.type || "")}</span></div>`;
      }).join("")}`;
    stage.append(card);
  }
  applyZoom();
  drawEdges();
}

function anchorY(table, col) {
  const t = S.tables.find((x) => x.name === table);
  const i = Math.max(0, t.columns.findIndex((c) => c.name === col));
  return S.positions[S.db][table].y + HEAD_H + i * ROW_H + ROW_H / 2;
}

function drawEdges() {
  const pos = S.positions[S.db];
  if (!pos) return;
  let w = 0, h = 0;
  S.tables.forEach((t) => { w = Math.max(w, pos[t.name].x + CARD_W); h = Math.max(h, pos[t.name].y + cardHeight(t)); });
  const svg = $("#schema-edges");
  svg.setAttribute("width", w + PAD);
  svg.setAttribute("height", h + PAD);
  $("#schema-stage").style.width = `${w + PAD}px`;
  $("#schema-stage").style.height = `${h + PAD}px`;
  $("#schema-sizer").style.width = `${(w + PAD) * S.zoom}px`;
  $("#schema-sizer").style.height = `${(h + PAD) * S.zoom}px`;
  svg.innerHTML = S.relations.map((r, i) => {
    const a = pos[r.from_table], b = pos[r.to_table];
    if (!a || !b) return "";
    const y1 = anchorY(r.from_table, r.from_column), y2 = anchorY(r.to_table, r.to_column);
    let x1, x2, d;
    if (r.from_table === r.to_table) {               // relasi ke diri sendiri
      x1 = x2 = a.x + CARD_W;
      d = `M${x1},${y1} C${x1 + 60},${y1} ${x2 + 60},${y2} ${x2},${y2}`;
    } else {
      const rightward = a.x + CARD_W / 2 < b.x + CARD_W / 2;
      x1 = rightward ? a.x + CARD_W : a.x;
      x2 = rightward ? b.x : b.x + CARD_W;
      const dx = Math.max(50, Math.abs(x2 - x1) / 2) * (rightward ? 1 : -1);
      d = `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
    }
    const cls = r.inferred ? "inferred" : "";
    return `<g data-rel="${i}" data-from="${esc(r.from_table)}" data-to="${esc(r.to_table)}">
      <title>${esc(`${r.from_table}.${r.from_column} → ${r.to_table}.${r.to_column}${r.inferred ? " (tebakan)" : ""}`)}</title>
      <path class="${cls}" d="${d}"/><circle class="${cls}" cx="${x1}" cy="${y1}" r="3"/><circle class="${cls}" cx="${x2}" cy="${y2}" r="4.5"/></g>`;
  }).join("");
}

function highlightTable(name) {
  $$(".s-card").forEach((c) => c.classList.toggle("hot", c.dataset.table === name));
  $$(".s-col.hot").forEach((c) => c.classList.remove("hot"));
  $$("#schema-edges g").forEach((g) => {
    const on = name && (g.dataset.from === name || g.dataset.to === name);
    g.querySelectorAll("path, circle").forEach((el) => { el.classList.toggle("hot", !!on); el.classList.toggle("dim", !!name && !on); });
    if (on) {
      const r = S.relations[g.dataset.rel];
      $(`.s-card[data-table="${CSS.escape(r.from_table)}"] .s-col[data-col="${CSS.escape(r.from_column)}"]`)?.classList.add("hot");
      $(`.s-card[data-table="${CSS.escape(r.to_table)}"] .s-col[data-col="${CSS.escape(r.to_column)}"]`)?.classList.add("hot");
    }
  });
}

function applyZoom() {
  $("#schema-stage").style.transform = `scale(${S.zoom})`;
  $("#zoom-label").textContent = `${Math.round(S.zoom * 100)}%`;
  drawEdges();
}

// geser kartu
let drag = null;
$("#schema-stage").addEventListener("pointerdown", (e) => {
  const head = e.target.closest(".s-head");
  if (!head || e.button !== 0) return;
  const card = head.parentElement;
  const p = S.positions[S.db][card.dataset.table];
  drag = { card, name: card.dataset.table, sx: e.clientX, sy: e.clientY, ox: p.x, oy: p.y };
  card.classList.add("dragging");
  head.setPointerCapture(e.pointerId);
});
$("#schema-stage").addEventListener("pointermove", (e) => {
  if (drag) {
    const p = S.positions[S.db][drag.name];
    p.x = Math.max(0, drag.ox + (e.clientX - drag.sx) / S.zoom);
    p.y = Math.max(0, drag.oy + (e.clientY - drag.sy) / S.zoom);
    drag.card.style.left = `${p.x}px`;
    drag.card.style.top = `${p.y}px`;
    drawEdges();
    highlightTable(drag.name);
    return;
  }
  const card = e.target.closest(".s-card");
  highlightTable(card ? card.dataset.table : null);
});
const endDrag = () => { if (drag) { drag.card.classList.remove("dragging"); drag = null; } };
$("#schema-stage").addEventListener("pointerup", endDrag);
$("#schema-stage").addEventListener("pointercancel", endDrag);
$("#schema-stage").addEventListener("pointerleave", () => { if (!drag) highlightTable(null); });
$("#schema-stage").addEventListener("dblclick", (e) => {
  const card = e.target.closest(".s-card");
  if (card) openTable(card.dataset.table);
});
$("#zoom-in").addEventListener("click", () => { S.zoom = Math.min(1.6, +(S.zoom + 0.1).toFixed(2)); applyZoom(); });
$("#zoom-out").addEventListener("click", () => { S.zoom = Math.max(0.5, +(S.zoom - 0.1).toFixed(2)); applyZoom(); });
$("#schema-reset").addEventListener("click", () => { delete S.positions[S.db]; S.zoom = 1; renderSchema(); });

// ------------------------------------------------------------------ Percakapan

function resetChat() {
  S.chatState = {};
  $$("#chat-log .msg").forEach((m) => m.remove());
  $("#chat-empty").hidden = false;
}

function addMsg(html, cls) {
  $("#chat-empty").hidden = true;
  const el = document.createElement("div");
  el.className = `msg ${cls}`;
  el.innerHTML = html;
  $("#chat-log").append(el);
  el.scrollIntoView({ behavior: "smooth", block: "end" });
  return el;
}

const BOT_HEAD = `<div class="bot-head"><span class="avatar">${icon("spark")}</span>Chat2SQL</div>`;

async function sendChat(text) {
  const msg = text.trim();
  if (!msg) return;
  $("#chat-input").value = "";
  autoGrow();
  addMsg(esc(msg), "user");
  const bot = addMsg(`${BOT_HEAD}<div class="typing"><span></span><span></span><span></span></div>`, "bot");
  const btn = $("#chat-send");
  btn.disabled = true;
  try {
    const r = await api("/api/chat", {
      db: S.db, message: msg, model: $("#model").value, approach: $("#approach").value, state: S.chatState,
    });
    S.chatState = r.state || {};
    if (r.error) {
      bot.innerHTML = `${BOT_HEAD}<div class="notice ${kindOf(r.error)}" style="margin:0">${md(r.error)}</div>`;
    } else {
      const kept = r.result ? "" : `<div class="notice info" style="margin:0">${md("_Percakapan tetap memakai query sebelumnya yang berhasil sebagai dasar._")}</div>`;
      bot.innerHTML = `${BOT_HEAD}
        ${r.understood ? `<div class="understood">Dipahami sebagai: <b>${esc(r.understood)}</b></div>` : ""}
        <div class="card">
          <div class="card-sql"><code>${highlight(r.sql)}</code></div>
          <div class="card-bar">
            <span class="status ${kindOf(r.status) === "ok" ? "ok" : ""}">${md(r.status)}</span>
            <button class="btn btn-ghost btn-sm" data-to-editor>${icon("sql")}Buka di editor</button>
          </div>
          ${r.result ? `<div class="grid-wrap">${gridHTML(r.result)}</div>` : ""}
        </div>${kept}`;
      bot.querySelector("[data-to-editor]").addEventListener("click", () => {
        setSQL(r.sql);
        showResult(r.status, r.result);
        showView("sql");
      });
    }
    bot.scrollIntoView({ behavior: "smooth", block: "end" });
  } catch (e) {
    bot.innerHTML = `${BOT_HEAD}<div class="notice error" style="margin:0">${md(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

function autoGrow() {
  const t = $("#chat-input");
  t.style.height = "auto";
  t.style.height = `${Math.min(t.scrollHeight, 160)}px`;
}

// ------------------------------------------------------------------ event

$$(".rail-btn[data-view]").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
$("#toggle-sidebar").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
$("#db-select").addEventListener("change", (e) => selectDB(e.target.value).catch((err) => toast(err.message, "error")));

$("#upload").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  try {
    const r = await api("/api/upload", fd);
    toast(`Database **${r.label}** berhasil di-upload.`);
    await loadMeta(r.id);
  } catch (err) { toast(err.message, "error"); }
});

$("#tables").addEventListener("click", (e) => {
  const tog = e.target.closest("[data-toggle]");
  if (tog) {
    e.stopPropagation();
    tog.closest(".t-item").classList.toggle("open");
    return;
  }
  const row = e.target.closest("[data-open]");
  if (row) openTable(row.dataset.open);
});

$$(".seg").forEach((b) => b.addEventListener("click", () => {
  S.mode = b.dataset.mode;
  $$(".seg").forEach((x) => x.classList.toggle("active", x === b));
  $("#rewrite-row").hidden = S.mode !== "rewrite" || !$("#rewritten").value;
}));

$("#ask-btn").addEventListener("click", ask);
$("#question").addEventListener("keydown", (e) => { if (e.key === "Enter") ask(); });
$("#gen-from-rw").addEventListener("click", () => generateFromRewrite());
$("#rewritten").addEventListener("keydown", (e) => { if (e.key === "Enter") generateFromRewrite(); });
$("#examples").addEventListener("click", (e) => {
  const c = e.target.closest("[data-q]");
  if (c) { $("#question").value = c.dataset.q; ask(); }
});

editor.addEventListener("input", syncEditor);
editor.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); busy($("#run-btn"), runSQL); }
});
$("#run-btn").addEventListener("click", () => busy($("#run-btn"), runSQL));
$("#copy-sql").addEventListener("click", async () => {
  if (!editor.value) return;
  try { await navigator.clipboard.writeText(editor.value); toast("SQL disalin."); }
  catch { toast("Gagal menyalin ke clipboard.", "error"); }
});

$("#tv-open-sql").addEventListener("click", () => {
  if (!S.selectedTable) return;
  setSQL(`SELECT *\nFROM "${S.selectedTable.name}"\nLIMIT 100`);
  showView("sql");
  busy($("#run-btn"), runSQL);
});

$("#composer").addEventListener("submit", (e) => { e.preventDefault(); sendChat($("#chat-input").value); });
$("#chat-input").addEventListener("input", autoGrow);
$("#chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat($("#chat-input").value); }
});
$("#chat-examples").addEventListener("click", (e) => {
  const c = e.target.closest("[data-q]");
  if (c) sendChat(c.dataset.q);
});
$("#chat-reset").addEventListener("click", resetChat);

$("#open-about").addEventListener("click", () => { $("#about").hidden = false; });
$("#close-about").addEventListener("click", () => { $("#about").hidden = true; });
$("#about").addEventListener("click", (e) => { if (e.target.id === "about") $("#about").hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#about").hidden = true; });

// ------------------------------------------------------------------ mulai
syncEditor();
loadMeta().catch((e) => toast(e.message, "error"));

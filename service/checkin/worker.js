// TurboDMD Family check-in service: a Cloudflare Worker (free plan) with one KV namespace.
//
// Boards (TurboDMD Colour and TurboDMD, 2.7.0 or later) POST once a day:
//     {"id":"TC-22A027","product":"turbodmd-colour","version":"2.10.0","ha":true}
// "ha" (2.10.0 or later) says whether Home Assistant feeds are switched on and linked.
// Only those four things are kept, with the day they were first and last seen. No IP address,
// no name, no Wi-Fi details are read or stored.
//
// The owner's page is the Worker's own address in a browser: it asks for a user name (anything)
// and the password set as the secret ADMIN_PASSWORD, and lists every board, its version, whether it uses
// Home Assistant and when it was last seen, with totals per version.
//
// Bindings (see README.md): KV namespace "BOARDS", secret "ADMIN_PASSWORD".

const PRODUCTS = { "turbodmd-colour": "TurboDMD Colour", "turbodmd": "TurboDMD" };
const ID = /^T[CD]-[0-9A-F]{6}$/;
const VERSION = /^\d+(\.\d+){1,3}$/;

function esc(s) { return String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

async function checkIn(request, env) {
  let d;
  try { d = JSON.parse((await request.text()).slice(0, 300)); } catch (e) { return new Response("bad", { status: 400 }); }
  if (!d || !ID.test(d.id) || !PRODUCTS[d.product] || !VERSION.test(d.version)) return new Response("bad", { status: 400 });
  const today = new Date().toISOString().slice(0, 10);
  const key = "board:" + d.id;
  const old = await env.BOARDS.get(key, "json");
  const ha = d.ha === true ? 1 : d.ha === false ? 0 : null;       // null: a board on an older version
  // one write a day for each board, plus one when something changed (the free plan allows 1,000 writes a day)
  if (!old || old.last !== today || old.version !== d.version || (old.ha ?? null) !== ha) {
    await env.BOARDS.put(key, JSON.stringify({ product: d.product, version: d.version, ha, first: (old && old.first) || today, last: today }),
      { metadata: { p: d.product, v: d.version, h: ha, f: (old && old.first) || today, l: today } });
  }
  return new Response("ok");
}

function allowed(request, env) {
  const h = request.headers.get("Authorization") || "";
  if (!env.ADMIN_PASSWORD || !h.startsWith("Basic ")) return false;
  let pw = "";
  try { pw = atob(h.slice(6)).split(":").slice(1).join(":"); } catch (e) { return false; }
  if (pw.length !== env.ADMIN_PASSWORD.length) return false;
  let diff = 0;
  for (let i = 0; i < pw.length; i++) diff |= pw.charCodeAt(i) ^ env.ADMIN_PASSWORD.charCodeAt(i);
  return diff === 0;
}

async function adminPage(env) {
  const boards = [];
  let cursor;
  do {
    const page = await env.BOARDS.list({ prefix: "board:", cursor });
    for (const k of page.keys) if (k.metadata) boards.push({ id: k.name.slice(6), ...k.metadata });
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  boards.sort((a, b) => (a.l < b.l ? 1 : a.l > b.l ? -1 : a.id < b.id ? -1 : 1));
  const totals = {};
  for (const b of boards) { const k = PRODUCTS[b.p] + " " + b.v; totals[k] = (totals[k] || 0) + 1; }
  const today = new Date().toISOString().slice(0, 10);
  const rows = boards.map(b => `<tr><td>${esc(b.id)}</td><td>${esc(PRODUCTS[b.p] || b.p)}</td><td>${esc(b.v)}</td><td>${b.h === 1 ? "On" : b.h === 0 ? "Off" : "-"}</td><td>${esc(b.l)}${b.l === today ? " (today)" : ""}</td><td>${esc(b.f)}</td></tr>`).join("");
  const sums = Object.keys(totals).sort().map(k => `<li>${esc(k)}: <b>${totals[k]}</b></li>`).join("");
  return new Response(`<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>TurboDMD boards</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:1.5rem auto;padding:0 1rem;background:#111;color:#eee}
h1{color:#ffb000}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.35rem .5rem;border-bottom:1px solid #333}</style>
<h1>TurboDMD boards</h1><p><b>${boards.length}</b> board${boards.length === 1 ? "" : "s"} have checked in.</p><ul>${sums}</ul>
<table><tr><th>Board ID</th><th>Product</th><th>Version</th><th>Home Assistant</th><th>Last seen</th><th>First seen</th></tr>${rows}</table>`,
    { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/checkin") return checkIn(request, env);
    if (request.method === "GET" && url.pathname === "/") {
      if (!allowed(request, env)) return new Response("Sign in", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="TurboDMD boards"' } });
      return adminPage(env);
    }
    return new Response("Not found", { status: 404 });
  },
};

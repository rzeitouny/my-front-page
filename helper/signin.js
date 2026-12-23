// A front page behind a sign-in. One person, any number of devices.
// Needs a D1 database bound as DB. The widgets other than News are rows in its table tiles. SETUP is the fingerprint of the one-time code used to choose the password.
const SITE = "https://rzeitouny.github.io/my-front-page/";
const SETUP = "78e5684ecf4db61cdac0f9094d91b1c2141d13e5c5b34e216705c53090d189e7";
const FILES = { "/": "model.html", "/index.html": "index.html", "/version.txt": "version.txt" };
const YEAR = 365 * 86400;
const SAFE = {
  "cache-control": "no-store", "x-content-type-options": "nosniff", "referrer-policy": "no-referrer",
  "x-frame-options": "DENY", "strict-transport-security": "max-age=31536000", "x-robots-tag": "noindex",
};
const hex = (b) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
const random = () => hex(crypto.getRandomValues(new Uint8Array(32)));
const sha = async (s) => hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)));
const now = () => Math.floor(Date.now() / 1000);
const send = (body, status = 200, more = {}) => new Response(body, { status, headers: { ...SAFE, ...more } });
const json = (o, status, more) => send(JSON.stringify(o), status, { "content-type": "application/json", ...more });
const html = (s, status) => send(s, status, { "content-type": "text/html; charset=utf-8" });
const cookie = (v, age) => ({ "set-cookie": `__Host-s=${v}; Path=/; Max-Age=${age}; HttpOnly; Secure; SameSite=Lax` });
const same = (a, b) => { let d = a.length ^ b.length; for (let i = 0; i < a.length && i < b.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };
const isKey = (s) => typeof s === "string" && /^[0-9a-f]{64}$/.test(s);
const place = (r) => [r.cf?.city, r.cf?.country].filter(Boolean).join(", ");

const tables = (db) => db.batch([
  db.prepare("CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT, salt TEXT, key TEXT)"),
  db.prepare("CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, token TEXT UNIQUE, name TEXT, place TEXT, since INTEGER, seen INTEGER)"),
  db.prepare("CREATE TABLE IF NOT EXISTS misses (ip TEXT, at INTEGER)"),
  db.prepare("CREATE TABLE IF NOT EXISTS tiles (pos INTEGER PRIMARY KEY, name TEXT, note TEXT, url TEXT, icon TEXT, color TEXT, size TEXT)"),
]);
let ready;

async function device(req, db) {
  const t = (req.headers.get("cookie") || "").match(/(?:^|;\s*)__Host-s=([0-9a-f]{64})/)?.[1];
  if (!t) return null;
  const d = await db.prepare("SELECT * FROM devices WHERE token = ? AND seen > ?").bind(await sha(t), now() - YEAR).first();
  if (d && now() - d.seen > 600) await db.prepare("UPDATE devices SET seen = ?, place = ? WHERE id = ?").bind(now(), place(req), d.id).run();
  return d;
}
async function addDevice(req, db, name) {
  const t = random();
  await db.prepare("INSERT INTO devices VALUES (?, ?, ?, ?, ?, ?)")
    .bind(random().slice(0, 16), await sha(t), String(name || "").trim().slice(0, 40) || "Unnamed device", place(req), now(), now()).run();
  return json({ ok: true }, 200, cookie(t, YEAR));
}
// 5 wrong tries from one address, or 40 from everywhere, then a 15 minute rest. Devices already signed in are not affected.
async function tooMany(db, ip) {
  await db.prepare("DELETE FROM misses WHERE at < ?").bind(now() - 900).run();
  const m = await db.prepare("SELECT COUNT(*) AS every, COALESCE(SUM(ip = ?), 0) AS mine FROM misses").bind(ip).first();
  return m.mine >= 5 || m.every >= 40;
}
const miss = (db, ip) => db.prepare("INSERT INTO misses VALUES (?, ?)").bind(ip, now()).run();

export default {
  async fetch(req, env) {
    const url = new URL(req.url), db = env.DB, path = url.pathname;
    try { await (ready ||= tables(db)); } catch (e) { ready = null; throw e; }

    if (req.method === "POST") {
      if (req.headers.get("origin") !== url.origin) return json({ error: "Not allowed." }, 403);
      const b = await req.json().catch(() => ({})) || {};
      const ip = req.headers.get("cf-connecting-ip") || "";
      if (path === "/api/signin" || path === "/api/setup") {
        if (await tooMany(db, ip)) return json({ error: "Too many tries. Wait 15 minutes, then try again." }, 429);
        const owner = await db.prepare("SELECT * FROM owner").first();
        const name = String(b.name || "").trim();
        if (path === "/api/setup") {
          if (owner) return json({ error: "The password has already been chosen. Sign in instead." }, 409);
          if (!same(await sha(String(b.code || "")), SETUP)) { await miss(db, ip); return json({ error: "This setup link is not valid." }, 403); }
          if (!name || name.length > 60 || !isKey(b.key) || !isKey(b.salt)) return json({ error: "Fill in both boxes." }, 400);
          const made = await db.prepare("INSERT OR IGNORE INTO owner VALUES (1, ?, ?, ?)").bind(name.toLowerCase(), b.salt, await sha(b.key)).run();
          if (!made.meta.changes) return json({ error: "The password has already been chosen. Sign in instead." }, 409);
          return addDevice(req, db, b.device);
        }
        const right = owner && isKey(b.key) && [same(owner.name, name.toLowerCase()), same(owner.key, await sha(b.key))].every(Boolean);
        if (!right) { await miss(db, ip); return json({ error: "Wrong username or password." }, 403); }
        return addDevice(req, db, b.device);
      }
      const me = await device(req, db);
      if (!me) return json({ error: "Sign in first." }, 401);
      if (path === "/api/remove") {
        await db.prepare("DELETE FROM devices WHERE id = ?").bind(String(b.id || "")).run();
        return json({ ok: true }, 200, b.id === me.id ? cookie("", 0) : {});
      }
      return json({ error: "Not found." }, 404);
    }
    if (req.method !== "GET") return send("", 405);

    const me = await device(req, db);
    if (!me) {
      if (path !== "/") return json({ error: "Sign in first." }, 401);
      const owner = await db.prepare("SELECT salt FROM owner").first();
      return html(door(owner?.salt || ""));
    }
    if (path === "/api/devices") {
      const { results } = await db.prepare("SELECT id, name, place, since, seen FROM devices ORDER BY seen DESC").all();
      return json(results.map((d) => ({ ...d, me: d.id === me.id })));
    }
    if (path === "/api/tiles") return json((await db.prepare("SELECT * FROM tiles ORDER BY pos").all()).results);
    if (!Object.hasOwn(FILES, path)) return send("Not found", 404);
    const r = await fetch(SITE + FILES[path] + "?" + now());
    if (!r.ok) return send("The news page is not answering. Try again in a minute.", 502);
    return send(r.body, 200, { "content-type": r.headers.get("content-type") || "text/plain" });
  },
};

const door = (salt) => `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>Beiti</title><meta name="robots" content="noindex">
<style>:root{color-scheme:light dark}*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:20px;font:17px/1.4 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;color:light-dark(#14171a,#f1f2f3);background:light-dark(#f5f5f7,#000)}
form{width:100%;max-width:380px;padding:26px 22px;border-radius:26px;background:light-dark(#fff,#1c1c1e);box-shadow:0 8px 24px #0002}h1{margin:0 0 4px;font-size:28px;line-height:1.15}p{margin:0 0 16px;color:light-dark(#596169,#a9b1b8);font-size:15px}label{display:block;margin:0 0 14px;font-size:15px;font-weight:600}
input{display:block;width:100%;margin-top:6px;padding:12px 14px;font:inherit;font-size:17px;font-weight:400;color:inherit;border:1px solid light-dark(#8a929a,#6b737a);border-radius:14px;background:light-dark(#f6f7f8,#2a2c2f)}button{width:100%;min-height:50px;border:0;border-radius:16px;font:inherit;font-weight:600;color:#fff;background:#0c5a45;cursor:pointer}button:disabled{opacity:.6}:focus-visible{outline:3px solid #2b7de0;outline-offset:2px}#say{margin:14px 0 0;color:light-dark(#a01525,#ff9aa4)}#say:empty{display:none}[hidden]{display:none!important}</style></head><body>
<form id="f"><h1>Beiti <span lang="ar" dir="rtl" style="font-size:.72em;font-weight:500;color:light-dark(#0c5a45,#7fd6b8)">بيتي</span></h1><p id="lead">Sign in to see your page.</p>
<div id="boxes"><label>Username<input name="name" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="60" required></label>
<label>Password<input name="pw" type="password" autocomplete="current-password" required></label>
<label>Name for this device<input name="device" maxlength="40" autocomplete="off" required></label><button>Sign in</button></div><p id="say" role="alert"></p></form>
<script>{const f=document.getElementById('f'),say=document.getElementById('say'),btn=f.querySelector('button'),lead=document.getElementById('lead'),SALT=${JSON.stringify(salt)},code=(location.hash.match(/^#setup=(.+)/)||[])[1]||'',setup=!SALT;
const u=navigator.userAgent;f.device.value=/iPhone/.test(u)?'iPhone':/iPad/.test(u)||(/Mac/.test(u)&&navigator.maxTouchPoints>1)?'iPad':/Windows/.test(u)?'Windows laptop':/Mac/.test(u)?'Mac':/Android/.test(u)?'Android phone':'';
if(setup){if(code){lead.textContent='Choose a username and a password of at least 12 characters. Nobody else sees them.';f.pw.minLength=12;f.pw.autocomplete='new-password';btn.textContent='Save and sign in'}else{lead.textContent='This page is not set up yet. Open the setup link first.';document.getElementById('boxes').hidden=true}}
addEventListener('hashchange',()=>location.reload());const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
f.addEventListener('submit',async e=>{e.preventDefault();say.textContent='';btn.disabled=true;try{
const salt=SALT||hex(crypto.getRandomValues(new Uint8Array(32))),k=await crypto.subtle.importKey('raw',new TextEncoder().encode(f.pw.value.normalize('NFKC')),'PBKDF2',false,['deriveBits']);
const key=hex(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:new TextEncoder().encode(salt),iterations:600000},k,256));
const r=await fetch(setup?'/api/setup':'/api/signin',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name:f.name.value,device:f.device.value,key,salt,code})}),j=await r.json();
if(r.ok){location.replace('/');return}say.textContent=j.error}catch{say.textContent='That did not work. Check your connection and try again.'}btn.disabled=false})}</script></body></html>`;

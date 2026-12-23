// A front page behind a sign-in. One person, any number of devices.
// Needs a D1 database bound as DB. The widgets other than News are rows in its table tiles. SETUP is the fingerprint of the one-time code used to choose the password.
const SITE = "https://rzeitouny.github.io/my-front-page/";
const SETUP = "78e5684ecf4db61cdac0f9094d91b1c2141d13e5c5b34e216705c53090d189e7";
const FILES = { "/": "model.html", "/index.html": "index.html", "/version.txt": "version.txt", "/ical.js": "ical.js" };
// Read-only calendar addresses: Google's secret address and iCloud's public link. Nothing else is accepted, so the page can never be made to fetch another site.
const GOOGLE = /^https:\/\/calendar\.google\.com\/calendar\/ical\/[^/?#\s]+\/private-[0-9a-f]+\/basic\.ics$/;
const ICLOUD = /^https:\/\/p\d+-(caldav|calendars)\.icloud\.com\/published\/2\/[\w-]+$/;
const HOLIDAYS = {
  Lebanon: "https://calendar.google.com/calendar/ical/en-gb.lb%23holiday%40group.v.calendar.google.com/public/basic.ics",
  UK: "https://www.gov.uk/bank-holidays/england-and-wales.ics",
};
const country = (link) => Object.keys(HOLIDAYS).find((c) => HOLIDAYS[c] === link);
const kind = (link) => country(link) ? "Public holidays" : GOOGLE.test(link) ? "Google" : ICLOUD.test(link) ? "iCloud" : null;
async function readCalendar(link) {
  let r = await fetch(link, { redirect: "manual" });
  const next = r.status >= 300 && r.status < 400 && new URL(r.headers.get("location") || "", link).href;
  if (next && kind(next)) r = await fetch(next, { redirect: "manual" });
  return r;
}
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
  db.prepare("CREATE TABLE IF NOT EXISTS born (source TEXT, day TEXT, name TEXT, PRIMARY KEY (source, day, name))"),
  db.prepare("CREATE TABLE IF NOT EXISTS pair (id INTEGER PRIMARY KEY CHECK (id = 1), hash TEXT, until INTEGER)"),
  db.prepare("CREATE TABLE IF NOT EXISTS links (name TEXT PRIMARY KEY, url TEXT)"),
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

// One whole list for each source: [["12-25", "Name"], ...]
async function saveBirthdays(db, source, list) {
  if (!Array.isArray(list) || !list.length || list.length > 500 || !list.every((x) => Array.isArray(x) && /^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(x[0]) && typeof x[1] === "string" && x[1].trim() && x[1].length <= 80)) return json({ error: "That is not a list of birthdays." }, 400);
  const add = db.prepare("INSERT OR IGNORE INTO born VALUES (?, ?, ?)");
  await db.batch([db.prepare("DELETE FROM born WHERE source = ?").bind(source), ...list.map((x) => add.bind(source, x[0], x[1].trim()))]);
  return json({ ok: true });
}
// The daily script in the owner's Google account. It makes its own key; the first key to arrive while pairing is open is the one kept.
async function fromScript(req, db) {
  const ip = req.headers.get("cf-connecting-ip") || "", key = req.headers.get("x-key");
  if (await tooMany(db, ip)) return json({ error: "Too many tries." }, 429);
  const hash = isKey(key) ? await sha(key) : "";
  if (hash) await db.prepare("UPDATE pair SET hash = ? WHERE hash IS NULL AND until > ?").bind(hash, now()).run();
  const kept = await db.prepare("SELECT hash FROM pair").first();
  if (!hash || !kept?.hash || !same(kept.hash, hash)) { await miss(db, ip); return json({ error: "Not allowed." }, 403); }
  return saveBirthdays(db, "google", (await req.json().catch(() => ({})))?.list);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url), db = env.DB, path = url.pathname;
    try { await (ready ||= tables(db)); } catch (e) { ready = null; throw e; }

    if (req.method === "POST") {
      if (path === "/api/birthdays" && req.headers.has("x-key")) return fromScript(req, db);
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
      if (path === "/api/birthdays") {
        // Opens 15 minutes in which the daily script may introduce itself. An earlier script stops working.
        if (b.pair) { await db.prepare("INSERT OR REPLACE INTO pair VALUES (1, NULL, ?)").bind(now() + 900).run(); return json({ ok: true }); }
        return saveBirthdays(db, b.source === "phone" ? "phone" : "google", b.list);
      }
      if (path === "/api/calendar") {
        if (b.remove) { await db.prepare("DELETE FROM links WHERE name = ?").bind(String(b.remove)).run(); return json({ ok: true }); }
        const link = Object.hasOwn(HOLIDAYS, b.holidays) ? HOLIDAYS[b.holidays] : String(b.url || "").trim().replace(/^webcals?:/i, "https:");
        if (!kind(link)) return json({ error: "That is not a Google secret address or an iCloud public link. Copy it again and try once more." }, 400);
        const count = await db.prepare("SELECT COUNT(*) AS n, COALESCE(SUM(url = ?), 0) AS had FROM links").bind(link).first();
        if (count.had) return json({ error: "That calendar is already on your page." }, 400);
        if (count.n >= 12) return json({ error: "You can add up to 12 calendars. Remove one first." }, 400);
        const r = await readCalendar(link).catch(() => null);
        if (!r?.ok) return json({ error: kind(link) + " did not accept that link. Copy it again and try once more." }, 400);
        await db.prepare("INSERT INTO links VALUES (?, ?)").bind("calendar-" + random().slice(0, 12), link).run();
        return json({ ok: true });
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
    if (path === "/api/birthdays") return json((await db.prepare("SELECT DISTINCT day, name FROM born ORDER BY day, name").all()).results);
    if (path === "/api/calendars") return json((await db.prepare("SELECT name, url FROM links ORDER BY rowid").all()).results.map((c) => ({ id: c.name, kind: kind(c.url), country: country(c.url) })));
    if (path === "/api/calendar") {
      const saved = await db.prepare("SELECT url FROM links WHERE name = ?").bind(url.searchParams.get("id") || "calendar").first();
      if (!saved) return send(null, 204);
      const r = await readCalendar(saved.url);
      return r.ok ? send(r.body, 200, { "content-type": "text/calendar; charset=utf-8" }) : json({ error: "The calendar did not answer." }, 502);
    }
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
<form id="f"><h1 aria-label="Beiti" style="display:flex;align-items:center;justify-content:center;gap:12px;margin-bottom:14px"><svg style="height:92px;fill:light-dark(#0c5a45,#7fd6b8)" viewBox="0 0 160 158" aria-hidden="true"><path d="M8 48.5 78.5 8.2 81.5 7.8 153 42.5 149 50 80 16.4 11 50.5Z"/><path d="M62.8 107Q59.6 105.8 58.6 103.7Q56.9 99.9 61.6 93.2Q61.7 93.1 61.9 92.6Q62.2 92.1 62.6 91.4Q63.5 89.7 64.6 90.2Q66.2 90.8 65.1 93Q64.1 94.9 67.3 96.6Q68.9 97.4 71.4 98Q74 98.7 77.4 99.2Q84.2 100.2 87.1 101.2Q89.7 102.1 90.9 104.9Q92.1 107.8 91.7 110.7Q91.3 113.7 89.9 115.8Q87.3 119.5 77.2 124.5Q67.3 129.4 54.6 130.8Q31.8 133.3 26.2 117.5Q24.4 112.4 25.9 103.8Q27.4 95.1 33.6 85.2Q34.7 83.4 36.3 84.3Q37.9 85.2 36 88.3Q29.4 99 31.1 105.8Q34.4 119.9 53 118.7Q67.5 117.8 83.8 110.1Q81.5 109.6 75.2 109.2Q71.2 108.9 68.1 108.3Q65 107.7 62.8 107ZM59.3 138.3Q59.9 137.5 61 137.8Q63 138.5 64.9 139.6Q66.8 140.7 68.4 142.1Q69.2 142.9 68.7 143.9L63.9 151.5Q63.1 152.6 62.1 151.7Q61.7 151.3 60.3 150.4Q59 149.6 56.8 148.3L53.5 153.7Q52.8 154.7 51.7 153.9Q51.2 153.5 49.3 152.4Q47.5 151.3 44.4 149.4Q43.3 148.8 44.1 147.7L48.9 140.5Q49.5 139.7 50.6 140Q53.6 141 56.2 142.9ZM86.4 80.9Q88.8 85 92.2 85.6Q97.2 86.5 96.2 90.7Q95.7 92.8 95.4 93.8Q95.1 94.9 95.1 95Q94 97.7 92.4 97.6Q85.4 97.2 81 90.9Q78.5 87.3 76.4 87.2Q74.3 87 69.8 89.6Q65.2 92.2 64.8 93.5Q62.9 99.8 60.9 102.5Q60 103.3 59.4 103.4Q58.1 103.6 58 101.5Q57.7 97.6 61.7 90.9Q63.7 87.7 65.9 85Q68.2 82.3 70.9 80.1Q76.4 75.7 79.7 75.7Q83.3 75.7 86.4 80.9ZM74.7 48.6Q75.3 47.8 76.4 48.1Q78.4 48.8 80.3 49.9Q82.2 51 83.8 52.4Q84.6 53.2 84.1 54.2L79.3 61.8Q78.5 62.9 77.5 62Q77.1 61.6 75.7 60.7Q74.4 59.9 72.2 58.6L68.9 64Q68.2 65 67.1 64.2Q66.6 63.8 64.7 62.7Q62.9 61.6 59.8 59.7Q58.7 59.1 59.5 58L64.3 50.8Q64.9 50 66 50.3Q69 51.3 71.6 53.2ZM99.8 65.6Q99.6 64.1 100.8 61.8Q101.9 59.5 102.6 58.7Q103.2 58.1 103.9 57.9Q104.6 57.7 105.2 58Q106.2 58.5 106.6 60.3Q106.8 61.3 107.3 63.9Q107.9 66.6 108.8 70.8Q109.7 75 110.5 77.8Q111.3 80.7 112 82.2Q113.5 85.2 116.9 85.6Q118.8 85.7 119.8 87.5Q120.7 89.2 120.1 92.3Q119.5 95.3 118.8 96.4Q118.1 97.6 116.8 97.6Q108.6 97.5 104.6 87.1Q99.9 96.9 92.5 97.6Q90.5 97.7 89.7 95.3Q88.9 92.5 88.7 89.7Q88.6 87.1 90.7 86Q91.1 85.8 91.5 85.7Q91.9 85.6 92.3 85.6Q99.6 85.3 102.6 80.5Q102.5 80.1 102.3 79.3Q102.2 78.5 101.9 77.3Q101.3 74.9 99.8 65.6ZM108.8 104.6Q109.4 103.8 110.5 104.1Q112.5 104.8 114.4 105.9Q116.3 107 117.9 108.4Q118.7 109.2 118.2 110.2L113.4 117.8Q112.6 118.9 111.6 118Q111.2 117.6 109.8 116.7Q108.5 115.9 106.3 114.6L103 120Q102.3 121 101.2 120.2Q100.7 119.8 98.8 118.7Q97 117.6 93.9 115.7Q92.8 115.1 93.6 114L98.4 106.8Q99 106 100.1 106.3Q103.1 107.3 105.7 109.2ZM120.3 70.6Q120.6 69.7 121.1 69.2Q122.5 67.9 124.1 69.7Q125.8 71.9 126.6 77Q127.3 82.1 126.9 84.6Q126.7 85.9 126.5 86.7Q126.3 87.6 126.1 88.1Q123.7 96.3 117 97.5Q115.5 97.8 115 96.9Q114.6 96.1 114.4 95.4Q114.3 94.8 114.2 94.2Q113.6 85.2 117 85.6Q118.5 85.7 120.3 85.6Q119.7 82.7 118.8 81.1Q117.8 79.3 118.1 78ZM125.3 106.9Q125.9 106.1 127 106.4Q129 107.1 130.8 108.2Q132.7 109.3 134.3 110.7Q135.1 111.5 134.6 112.5L129.8 120.1Q129.1 121.1 128 120.3Q127 119.5 120.8 115.8Q119.7 115.1 120.4 114.1Z"/></svg><svg style="height:36px;margin-top:16px;fill:currentColor" viewBox="0 0 118 47" aria-hidden="true"><path d="M0.9 12.6Q0.9 10 0.8 8Q0.8 6 0.7 4.5Q0.5 3.1 0.4 2.1Q0.2 1.2 0 0.5V0.4Q0.6 0.4 1.3 0.4Q1.9 0.4 2.6 0.4Q3.4 0.4 4.2 0.4Q5.3 0.4 7.2 0.2Q9.1 0 12.2 0Q15 0 17.3 0.7Q19.7 1.5 21.5 2.8Q23.2 4.2 24.2 6.2Q25.2 8.2 25.2 10.8Q25.2 13 24.6 14.7Q24 16.4 22.9 17.6Q21.8 18.9 20.3 19.8Q18.8 20.6 17 21.1Q19.6 21.5 21.8 22.5Q24 23.4 25.6 24.9Q27.2 26.3 28 28.2Q28.9 30.2 28.9 32.5Q28.9 39.1 24.5 42.4Q20.2 45.7 11.5 45.7Q10.6 45.7 9.3 45.6Q8.1 45.5 6.8 45.4Q5.5 45.3 4.2 45.3Q3 45.2 2.1 45.2H0V45.1Q0.2 44.4 0.4 43.4Q0.5 42.5 0.7 41Q0.8 39.6 0.8 37.6Q0.9 35.6 0.9 33ZM12.4 23Q10.2 23 8.8 23.2Q7.4 23.3 6.6 23.5V33Q6.6 36.6 6.7 39Q6.8 41.4 7.1 42.9Q8.2 43 9.4 43.2Q10.6 43.3 11.3 43.3Q17.2 43.3 19.9 40.7Q22.6 38.1 22.6 32.7Q22.6 30.5 22 28.8Q21.3 27 20 25.7Q18.8 24.4 16.9 23.7Q14.9 23 12.4 23ZM6.6 20.7Q7.5 20.8 8.2 20.8Q8.8 20.8 9.6 20.8Q11.8 20.8 13.5 20.2Q15.2 19.6 16.5 18.4Q17.7 17.2 18.4 15.3Q19.1 13.5 19.1 11.1Q19.1 9 18.6 7.4Q18.1 5.7 17.1 4.5Q16.1 3.4 14.7 2.8Q13.2 2.1 11.4 2.1Q10.2 2.1 9.3 2.2Q8.4 2.3 7.8 2.4Q7.1 2.6 6.6 2.8ZM50.2 45.8Q46.8 45.8 43.8 44.7Q40.7 43.6 38.5 41.5Q36.2 39.3 34.9 36.2Q33.6 33.1 33.6 29.1Q33.6 25.6 34.8 22.6Q36 19.6 38.1 17.3Q40.2 15.1 43 13.9Q45.8 12.6 49 12.6Q52.2 12.6 55 13.7Q57.8 14.8 59.8 17Q61.8 19.1 63 22.2Q64.1 25.3 64.2 29.2Q60.7 29.2 57.2 29.2Q53.6 29.1 49.8 29.1Q47.1 29.1 44.5 29.2Q41.9 29.2 39.9 29.2Q40.1 32.5 40.9 35.1Q41.7 37.8 43.2 39.6Q44.6 41.5 46.7 42.5Q48.8 43.5 51.4 43.5Q53.2 43.5 54.8 43Q56.4 42.6 57.8 41.9Q59.1 41.1 60.1 40.1Q61.1 39.1 61.8 37.9L62.2 38.1L59.9 43.7Q58.2 44.5 55.9 45.1Q53.5 45.8 50.2 45.8ZM46.1 26.7Q49.2 26.7 52.4 26.7Q55.5 26.7 58.1 26.6Q57.8 23.8 57 21.7Q56.2 19.5 55 18Q53.8 16.5 52.1 15.7Q50.5 14.9 48.5 14.9Q46.7 14.9 45.1 15.7Q43.6 16.5 42.5 18Q41.4 19.5 40.7 21.7Q40 23.8 39.9 26.6Q41.3 26.7 42.8 26.7Q44.4 26.7 46.1 26.7ZM71.1 25.4Q71.1 22.8 71 20.8Q71 18.8 70.9 17.3Q70.8 15.9 70.6 14.9Q70.4 14 70.2 13.3V13.2H77.4V13.3Q77.2 14 77.1 14.9Q76.9 15.9 76.8 17.3Q76.7 18.8 76.6 20.8Q76.6 22.8 76.6 25.4V33Q76.6 35.6 76.6 37.6Q76.7 39.6 76.8 41Q76.9 42.5 77.1 43.4Q77.2 44.4 77.4 45.1V45.2H70.2V45.1Q70.4 44.4 70.6 43.4Q70.8 42.5 70.9 41Q71 39.6 71 37.6Q71.1 35.6 71.1 33ZM70.5 3.7Q70.5 3 70.7 2.4Q71 1.8 71.4 1.4Q71.9 0.9 72.5 0.6Q73.1 0.4 73.8 0.4Q74.5 0.4 75.1 0.6Q75.8 0.9 76.2 1.4Q76.7 1.8 76.9 2.4Q77.2 3 77.2 3.7Q77.2 5.2 76.2 6.1Q75.2 7.1 73.8 7.1Q73.1 7.1 72.5 6.8Q71.9 6.6 71.4 6.1Q71 5.7 70.7 5Q70.5 4.4 70.5 3.7ZM97.7 43.3Q98.6 43.3 99.5 43Q100.5 42.7 101.3 42.1Q102.2 41.5 103 40.7Q103.8 39.9 104.5 39.1L104.8 39.2L102.8 44.3Q102.4 44.5 101.8 44.7Q101.3 45 100.5 45.2Q99.8 45.5 98.7 45.6Q97.7 45.8 96.3 45.8Q92.1 45.8 89.8 43.5Q87.4 41.3 87.4 36.5V15.6L82.2 15.8V13.1Q83.2 13.1 84.5 13.2Q85.8 13.2 87.4 13.2Q87.4 11 87.3 9.3Q87.2 7.6 87.1 6.3Q87 5 86.9 4.2Q86.7 3.3 86.6 2.7V2.6H93.8V2.7Q93.6 3.3 93.4 4.2Q93.3 5 93.2 6.3Q93.1 7.5 93 9.2Q92.9 10.9 92.9 13.2Q94.8 13.2 96.7 13.1Q98.6 13.1 100.2 13Q101.7 12.9 102.8 12.8Q103.9 12.8 104.2 12.7L103.7 15.9Q102.1 15.8 100.3 15.8Q98.8 15.7 96.9 15.7Q94.9 15.7 92.9 15.6V37.1Q92.9 39.1 93.3 40.3Q93.7 41.5 94.4 42.2Q95.1 42.8 95.9 43.1Q96.8 43.3 97.7 43.3ZM111.1 25.4Q111.1 22.8 111 20.8Q111 18.8 110.9 17.3Q110.8 15.9 110.6 14.9Q110.4 14 110.2 13.3V13.2H117.4V13.3Q117.2 14 117.1 14.9Q116.9 15.9 116.8 17.3Q116.7 18.8 116.6 20.8Q116.6 22.8 116.6 25.4V33Q116.6 35.6 116.6 37.6Q116.7 39.6 116.8 41Q116.9 42.5 117.1 43.4Q117.2 44.4 117.4 45.1V45.2H110.2V45.1Q110.4 44.4 110.6 43.4Q110.8 42.5 110.9 41Q111 39.6 111 37.6Q111.1 35.6 111.1 33ZM110.5 3.7Q110.5 3 110.7 2.4Q111 1.8 111.4 1.4Q111.9 0.9 112.5 0.6Q113.1 0.4 113.8 0.4Q114.5 0.4 115.1 0.6Q115.8 0.9 116.2 1.4Q116.7 1.8 116.9 2.4Q117.2 3 117.2 3.7Q117.2 5.2 116.2 6.1Q115.2 7.1 113.8 7.1Q113.1 7.1 112.5 6.8Q111.9 6.6 111.4 6.1Q111 5.7 110.7 5Q110.5 4.4 110.5 3.7Z"/></svg></h1><p id="lead" style="text-align:center">Sign in to see your page.</p>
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

// 수업 보드 허브 - Vercel 함수 + Upstash Redis(무료 플랜) 판.
// 파이썬 판(hub/local_hub.py)과 같은 주소·같은 규칙이에요. 허브는 '요약'만 저장해요(sanitizeSummary 참고).
// 모든 값은 7일 뒤 자동으로 사라져요(Redis 만료 시간). 쓰기 키는 해시만 저장해요.
import crypto from "node:crypto";

const WEEK_S = 7 * 24 * 3600;
const MIN_PUT_GAP_MS = 10_000;
const MAX_BODY = 32_000;
const CODE_ABC = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const STATUSES = ["run", "done", "idle"];
const R_URL = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL;
const R_TOK = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN;

const s = (v, n) => String(v ?? "").replace(/\n/g, " ").trim().slice(0, n);
const i = (v, lo = 0, hi = 10000) => { const x = parseInt(v, 10); return Number.isFinite(x) ? Math.max(lo, Math.min(hi, x)) : 0; };

// 허용한 칸만 남겨요. 이 함수가 '무엇이 허브에 저장되는지'의 전부예요.
export function sanitizeSummary(raw) {
  const rooms = [];
  const list = raw && typeof raw === "object" && Array.isArray(raw.rooms) ? raw.rooms.slice(0, 8) : [];
  for (const r of list) {
    if (!r || typeof r !== "object") continue;
    const teams = (Array.isArray(r.teams) ? r.teams.slice(0, 12) : []).filter(t => t && typeof t === "object")
      .map(t => ({ name: s(t.name, 20), staff: i(t.staff, 0, 99), running: i(t.running, 0, 99) }));
    const members = (Array.isArray(r.members) ? r.members.slice(0, 24) : []).filter(m => m && typeof m === "object").map(m => {
      const x = { status: STATUSES.includes(m.status) ? m.status : "idle", model: s(m.model, 24), last: i(m.last, 0, 1e14),
                  team: s(m.team, 20), lead: !!m.lead };
      if (m.title) x.title = s(m.title, 40);
      return x;
    });
    rooms.push({ name: s(r.name, 40), staff: i(r.staff, 0, 999), running: i(r.running, 0, 999), done: i(r.done, 0, 999),
                 idle: i(r.idle, 0, 999), doneToday: i(r.doneToday, 0, 9999), teams, members });
  }
  const out = { v: 1, rooms };
  const site = raw && typeof raw.site === "string" ? raw.site.trim() : "";
  if (site.length <= 200 && /^https:\/\/[A-Za-z0-9.-]+(:\d+)?(\/[^\s"'<>\\]*)?$/.test(site)) out.site = site;
  return out;
}

async function redis(...cmds) {
  const r = await fetch(R_URL + "/pipeline", { method: "POST", headers: { Authorization: "Bearer " + R_TOK, "Content-Type": "application/json" }, body: JSON.stringify(cmds) });
  if (!r.ok) throw new Error("저장소 오류 " + r.status);
  const out = await r.json();
  return out.map(x => { if (x.error) throw new Error("저장소 오류"); return x.result; });
}
const sha = k => crypto.createHash("sha256").update("classboard:" + k).digest("hex");
const rand = (n, abc) => [...crypto.randomBytes(n)].map(b => abc[b % abc.length]).join("");
const safeEq = (a, b) => { const x = Buffer.from(a), y = Buffer.from(b); return x.length === y.length && crypto.timingSafeEqual(x, y); };

function send(res, status, obj) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(obj));
}
async function readBody(req) {
  let txt = "";
  for await (const c of req) { txt += c; if (txt.length > MAX_BODY) return { tooBig: true }; }
  if (!txt) return {};
  try { const b = JSON.parse(txt); return b && typeof b === "object" ? b : {}; } catch { return { bad: true }; }
}
const parse = (v) => { try { return v ? JSON.parse(v) : null; } catch { return null; } };

export default async function handler(req, res) {
  try {
    if (!R_URL || !R_TOK) return send(res, 500, { error: "허브 저장소(Upstash)가 연결되지 않았어요" });
    const u = new URL(req.url, "http://x");
    const path = u.searchParams.get("__path") || u.pathname, method = req.method, t = Date.now();
    if (path === "/api/health") return send(res, 200, { ok: true });
    let body = {};
    if (method === "POST" || method === "PUT") {
      body = await readBody(req);
      if (body.tooBig) return send(res, 413, { error: "너무 커요" });
      if (body.bad) return send(res, 400, { error: "형식이 이상해요" });
    }
    const auth = req.headers.authorization || "";
    if (path.startsWith("/api/admin/")) {
      const ADMIN = process.env.ADMIN_KEY || "";
      if (!ADMIN || !safeEq(auth, "Bearer " + ADMIN)) return send(res, 401, { error: "관리자 키가 필요해요" });
      if (path === "/api/admin/class" && method === "POST") {
        let code = "";
        for (let k = 0; k < 20; k++) { code = rand(6, CODE_ABC); const [ex] = await redis(["EXISTS", "cls:" + code]); if (!ex) break; }
        const c = { code, name: s(body.name, 40), created: t, expires: t + WEEK_S * 1000 };
        await redis(["SET", "cls:" + code, JSON.stringify(c), "EX", WEEK_S], ["SADD", "clsset", code]);
        return send(res, 200, { code, expires: c.expires });
      }
      if (path === "/api/admin/classes" && method === "GET") {
        const [codes] = await redis(["SMEMBERS", "clsset"]);
        if (!codes.length) return send(res, 200, { classes: [] });
        const vals = await redis(["MGET", ...codes.map(c => "cls:" + c)], ...codes.map(c => ["SCARD", "memset:" + c]));
        const out = [], gone = [];
        codes.forEach((c, k) => { const v = parse(vals[0][k]); if (v) out.push({ ...v, members: vals[k + 1] }); else gone.push(c); });
        if (gone.length) await redis(["SREM", "clsset", ...gone], ...gone.map(c => ["DEL", "memset:" + c]));
        out.sort((a, b) => b.created - a.created);
        return send(res, 200, { classes: out });
      }
      if (path === "/api/admin/board" && method === "GET") {
        const code = (u.searchParams.get("code") || "").toUpperCase();
        const [cv, ids] = await redis(["GET", "cls:" + code], ["SMEMBERS", "memset:" + code]);
        const c = parse(cv);
        if (!c) return send(res, 404, { error: "없는 수업 코드예요" });
        let members = [];
        if (ids.length) {
          const [vals] = await redis(["MGET", ...ids.map(x => "mem:" + x)]);
          const gone = [];
          ids.forEach((x, k) => { const m = parse(vals[k]); if (m) members.push({ id: m.id, name: m.name, summary: m.summary || {}, joined: m.joined, updated: m.updated }); else gone.push(x); });
          if (gone.length) await redis(["SREM", "memset:" + code, ...gone]);
        }
        members.sort((a, b) => a.joined - b.joined);
        return send(res, 200, { class: c, now: t, members });
      }
      if (path === "/api/admin/member" && method === "DELETE") {
        const id = u.searchParams.get("id") || "";
        const [mv] = await redis(["GET", "mem:" + id]); const m = parse(mv);
        if (m) await redis(["DEL", "mem:" + id, "key:" + m.keyHash], ["SREM", "memset:" + m.code, id]);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/admin/class" && method === "DELETE") {
        const code = (u.searchParams.get("code") || "").toUpperCase();
        const [ids] = await redis(["SMEMBERS", "memset:" + code]);
        const vals = ids.length ? (await redis(["MGET", ...ids.map(x => "mem:" + x)]))[0] : [];
        const keys = vals.map(parse).filter(Boolean).map(m => "key:" + m.keyHash);
        await redis(["DEL", "cls:" + code, "memset:" + code, ...ids.map(x => "mem:" + x), ...keys], ["SREM", "clsset", code]);
        return send(res, 200, { ok: true });
      }
      return send(res, 404, { error: "없는 주소예요" });
    }
    if (path === "/api/join" && method === "POST") {
      const code = s(body.code, 12).toUpperCase().replace(/ /g, ""), name = s(body.name, 20);
      if (!name) return send(res, 400, { error: "보일 이름을 적어 주세요" });
      const [cv, n] = await redis(["GET", "cls:" + code], ["SCARD", "memset:" + code]);
      const c = parse(cv);
      if (!c || c.expires < t) return send(res, 404, { error: "수업 코드가 맞지 않거나 끝난 수업이에요" });
      if (n >= 60) return send(res, 409, { error: "이 수업은 자리가 다 찼어요" });
      const id = rand(16, "0123456789abcdef"), key = crypto.randomBytes(24).toString("base64url"), kh = sha(key);
      const m = { id, code, name, keyHash: kh, summary: {}, joined: t, updated: t };
      await redis(["SET", "mem:" + id, JSON.stringify(m), "EX", WEEK_S], ["SET", "key:" + kh, id, "EX", WEEK_S],
                  ["SADD", "memset:" + code, id], ["EXPIREAT", "memset:" + code, Math.ceil(c.expires / 1000)]);
      return send(res, 200, { member: id, key, code });
    }
    if ((path === "/api/summary" && method === "PUT") || (path === "/api/me" && method === "DELETE")) {
      if (!auth.startsWith("Bearer ")) return send(res, 401, { error: "쓰기 키가 필요해요" });
      const kh = sha(auth.slice(7).trim());
      const [id] = await redis(["GET", "key:" + kh]);
      const [mv] = id ? await redis(["GET", "mem:" + id]) : [null];
      const m = parse(mv);
      if (!m) return send(res, 401, { error: "쓰기 키가 맞지 않아요(나갔거나 7일이 지났을 수 있어요)" });
      if (method === "DELETE") {
        await redis(["DEL", "mem:" + id, "key:" + kh], ["SREM", "memset:" + m.code, id]);
        return send(res, 200, { ok: true, deleted: true });
      }
      const [okRate] = await redis(["SET", "rl:" + id, "1", "NX", "PX", MIN_PUT_GAP_MS]);
      if (okRate !== "OK") return send(res, 429, { error: "너무 자주 보냈어요" });
      m.summary = sanitizeSummary(body.summary); m.name = s(body.name, 20) || m.name; m.updated = t;
      await redis(["SET", "mem:" + id, JSON.stringify(m), "EX", WEEK_S], ["EXPIRE", "key:" + kh, WEEK_S]);
      return send(res, 200, { ok: true });
    }
    return send(res, 404, { error: "없는 주소예요" });
  } catch (e) {
    return send(res, 500, { error: "허브 오류: " + String(e.message || e).slice(0, 120) });
  }
}

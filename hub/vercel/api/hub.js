// 수업 보드 허브 - Vercel 함수 + Upstash Redis(무료 플랜) 판.
// 파이썬 판(hub/local_hub.py)과 같은 주소·같은 규칙이에요. 허브는 '요약'만 저장해요(sanitizeSummary 참고).
// 모든 값은 7일 뒤 자동으로 사라져요(Redis 만료 시간). 쓰기 키는 해시만 저장해요.
import crypto from "node:crypto";

const WEEK_S = 7 * 24 * 3600;
const MIN_PUT_GAP_MS = 10_000;
const MAX_BODY = 1_300_000;   // 그림 올리기 때문에 (요약은 따로 32KB 검사)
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
      if (typeof m.av === "string" && /^[a-f0-9]{10}$/.test(m.av)) x.av = m.av;
      return x;
    });
    rooms.push({ name: s(r.name, 40), vis: r.vis === "class" ? "class" : "teacher", staff: i(r.staff, 0, 999), running: i(r.running, 0, 999), done: i(r.done, 0, 999),
                 idle: i(r.idle, 0, 999), doneToday: i(r.doneToday, 0, 9999), teams, members });
  }
  const out = { v: 1, rooms };
  const site = raw && typeof raw.site === "string" ? raw.site.trim() : "";
  if (site.length <= 200 && /^https:\/\/[A-Za-z0-9.-]+(:\d+)?(\/[^\s"'<>\\]*)?$/.test(site)) out.site = site;
  return out;
}

// ---- 꾸민 사무실 그림 (배경·명찰). 그림만 받고, 형식·크기를 검사해요 ----
const BG_MAX = 260_000, AV_MAX = 16_000, AV_COUNT = 24, LOOK_PER_DAY = 30;
const COLOR_KEYS = ["bg", "panel", "ink", "sub", "accent", "run", "boss"];
function imageBytes(dataUrl, max) {
  const m = /^data:image\/(webp|png|jpeg);base64,([A-Za-z0-9+/=]+)$/.exec(dataUrl || "");
  if (!m) return null;
  const b = Buffer.from(m[2], "base64");
  if (!b.length || b.length > max) return null;
  const sig = m[1] === "webp" ? b.slice(0, 4).toString() === "RIFF" && b.slice(8, 12).toString() === "WEBP"
            : m[1] === "png" ? b[0] === 0x89 && b.slice(1, 4).toString() === "PNG"
            : b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff;
  return sig ? { mime: "image/" + m[1], b64: m[2], size: b.length } : null;
}
function sanitizeLook(raw) {
  if (!raw || typeof raw !== "object") return { error: "형식이 이상해요" };
  const t = raw.theme && typeof raw.theme === "object" ? raw.theme : {};
  const colors = {};
  for (const k of COLOR_KEYS) if (typeof (t.colors || {})[k] === "string" && /^#[0-9a-fA-F]{3,8}$/.test(t.colors[k])) colors[k] = t.colors[k];
  const seats = (Array.isArray(t.seats) ? t.seats.slice(0, 8) : []).filter(x => Array.isArray(x) && x.length === 2)
    .map(([a, b]) => [Math.max(0, Math.min(100, +a || 0)), Math.max(0, Math.min(100, +b || 0))]);
  const size = Array.isArray(t.size) && t.size.length === 2 ? [i(t.size[0], 1, 4000), i(t.size[1], 1, 4000)] : [1054, 1090];
  const theme = { name: s(t.name, 30), colors, seats, size, pixelated: !!t.pixelated };
  let bg = null;
  if (raw.bg) { bg = imageBytes(raw.bg, BG_MAX); if (!bg) return { error: "배경 그림은 webp·png·jpeg, 260KB 이하만 돼요" }; }
  const avatars = {};
  const ids = raw.avatars && typeof raw.avatars === "object" ? Object.keys(raw.avatars).slice(0, AV_COUNT + 1) : [];
  if (ids.length > AV_COUNT) return { error: "명찰 그림은 24개까지예요" };
  for (const id of ids) {
    if (!/^[a-f0-9]{10}$/.test(id)) return { error: "명찰 이름이 이상해요" };
    const a = imageBytes(raw.avatars[id], AV_MAX);
    if (!a) return { error: "명찰 그림은 webp·png·jpeg, 16KB 이하만 돼요" };
    avatars[id] = "data:" + a.mime + ";base64," + a.b64;
  }
  const total = (bg ? bg.size : 0) + Object.values(avatars).reduce((n, v) => n + v.length * 0.75, 0);
  if (total > 900_000) return { error: "그림이 모두 합쳐 너무 커요" };
  const hash = crypto.createHash("sha256").update(JSON.stringify([theme, bg && bg.b64, avatars])).digest("hex").slice(0, 16);
  return { theme, bg: bg ? "data:" + bg.mime + ";base64," + bg.b64 : null, avatars, hash };
}


// ---- 서로 메시지 ----
const MSG_MAX = 2000, MSG_PER_MIN = 5, MSG_PER_DAY = 100;
const classView = summ => ({ v: 1, rooms: (summ.rooms || []).filter(r => r.vis === "class"), ...(summ.site ? { site: summ.site } : {}) });
// 받는 사람 '새 소식 번호'를 올려요. 오피스는 3초마다 이 번호 하나만 보고(명령 1개), 바뀌었을 때만 목록을 읽어요.
async function bump(ids) {
  if (!ids.length) return;
  const [vals] = await redis(["MGET", ...ids.map(x => "mem:" + x)]);
  const hs = vals.map(parse).filter(Boolean).map(m => m.keyHash);
  if (hs.length) await redis(...hs.flatMap(h => [["INCR", "ver:" + h], ["EXPIRE", "ver:" + h, WEEK_S]]));
}
const PING_SEEN = new Map();   // 같은 키로 1초에 1번만 (함수 인스턴스 메모리)
async function sendMessage(code, fromId, fromName, to, text) {
  text = String(text ?? "").replace(/\r/g, "").trim();
  if (!text) return [400, { error: "보낼 말이 비어 있어요" }];
  if (text.length > MSG_MAX) return [400, { error: "메시지는 2000자까지예요" }];
  const [ids] = await redis(["SMEMBERS", "memset:" + code]);
  let targets = to === "all" ? ids.filter(x => x !== fromId) : to === "teacher" ? [] : ids.filter(x => x === to);
  if (!targets.length && to !== "teacher" && to !== "all") return [404, { error: "받을 사람이 수업에 없어요" }];
  if (to === "teacher" && fromId === "teacher") return [400, { error: "형식이 이상해요" }];
  if (fromId !== "teacher" && targets.length) {   // 받는 사람이 차단했으면 조용히 빼요
    const bl = await redis(...targets.map(x => ["SISMEMBER", "block:" + x, fromId]));
    targets = targets.filter((x, k) => !bl[k]);
  }
  const id = rand(12, "0123456789abcdef"), t = Date.now();
  const msg = { id, code, from: fromId, fromName: s(fromName, 20) || "강사", to, text, ts: t };
  const cmds = [["SET", "msg:" + id, JSON.stringify(msg), "EX", WEEK_S], ["LPUSH", "sent:" + code, id], ["LTRIM", "sent:" + code, 0, 299], ["EXPIRE", "sent:" + code, WEEK_S]];
  for (const x of targets) cmds.push(["LPUSH", "inbox:" + x, id], ["LTRIM", "inbox:" + x, 0, 99], ["EXPIRE", "inbox:" + x, WEEK_S]);
  if (fromId !== "teacher") cmds.push(["LPUSH", "msent:" + fromId, id], ["LTRIM", "msent:" + fromId, 0, 99], ["EXPIRE", "msent:" + fromId, WEEK_S]);
  await redis(...cmds);
  await bump(targets);
  return [200, { ok: true, id, delivered: targets.length }];
}
async function rateOk(id) {
  const minute = Math.floor(Date.now() / 60000), day = new Date().toISOString().slice(0, 10);
  const [a, b] = await redis(["INCR", "mrm:" + id + ":" + minute], ["INCR", "mrd:" + id + ":" + day]);
  await redis(["EXPIRE", "mrm:" + id + ":" + minute, 120], ["EXPIRE", "mrd:" + id + ":" + day, 90000]);
  return a <= MSG_PER_MIN && b <= MSG_PER_DAY;
}

// ---- 원격 지시 (대표님 동의 필요). 허브는 '배달'만 하고, 실행 여부는 대표님 오피스가 자기 컴퓨터의 동의로 다시 검사해요 ----
const CMD_TTL_MS = 10 * 60 * 1000;
function sanitizeConsent(b) {
  const a = b && typeof b.allow === "object" ? b.allow : {};
  const rooms = (Array.isArray(b && b.rooms) ? b.rooms.slice(0, 2) : []).filter(r => r && /^[a-f0-9]{12}$/.test(r.t || "")).map(r => ({ t: r.t, name: s(r.name, 20) }));
  const until = b && b.until ? i(b.until, 0, 1e14) : 0;
  return { on: !!(b && b.on) && rooms.length > 0, allow: { teacher: !!a.teacher, all: !!a.all, ids: (Array.isArray(a.ids) ? a.ids : []).filter(x => /^[a-f0-9]{16}$/.test(x)).slice(0, 60) },
           rooms, until, perHour: i(b && b.perHour, 1, 20) || 5 };
}
const consentAllows = (c, fromId) => c && c.on && (!c.until || c.until > Date.now()) && (fromId === "teacher" ? c.allow.teacher : (c.allow.all || c.allow.ids.includes(fromId)));
async function sendCommand(code, to, fromId, fromName, sig, room, text) {
  text = String(text ?? "").replace(/\r/g, "").trim();
  if (!text || text.length > 2000) return [400, { error: "지시는 1~2000자예요" }];
  const [mv, cv] = await redis(["GET", "mem:" + to], ["GET", "rconsent:" + to]);
  const m = parse(mv), c = parse(cv);
  if (!m || m.code !== code) return [404, { error: "받을 사람이 수업에 없어요" }];
  if (!consentAllows(c, fromId)) return [403, { error: "이 대표님이 원격 지시를 허용하지 않았어요" }];
  const r = c.rooms.find(x => x.t === room);
  if (!r) return [403, { error: "허용되지 않은 방이에요" }];
  const hour = Math.floor(Date.now() / 3600000);
  const [n] = await redis(["INCR", "rcount:" + to + ":" + hour]);
  await redis(["EXPIRE", "rcount:" + to + ":" + hour, 4000]);
  if (n > c.perHour) return [429, { error: "이 대표님이 정한 시간당 지시 수를 넘었어요" }];
  const id = rand(12, "0123456789abcdef"), t = Date.now();
  const cmd = { id, code, to, from: fromId, fromName: s(fromName, 20) || "강사", sig, room: r.t, roomName: r.name, text, ts: t, exp: t + CMD_TTL_MS, status: "delivered" };
  await redis(["SET", "cmd:" + id, JSON.stringify(cmd), "EX", 86400], ["LPUSH", "rcmds:" + to, id], ["LTRIM", "rcmds:" + to, 0, 49], ["EXPIRE", "rcmds:" + to, 86400],
              ["LPUSH", "rsent:" + fromId + ":" + code, id], ["LTRIM", "rsent:" + fromId + ":" + code, 0, 49], ["EXPIRE", "rsent:" + fromId + ":" + code, 86400],
              ["INCR", "ver:" + m.keyHash], ["EXPIRE", "ver:" + m.keyHash, WEEK_S]);
  return [200, { ok: true, id }];
}
async function cmdList(key) {
  const [ids] = await redis(["LRANGE", key, 0, 29]);
  if (!ids.length) return [];
  const [vals] = await redis(["MGET", ...ids.map(x => "cmd:" + x)]);
  return vals.map(parse).filter(Boolean).map(c => ({ id: c.id, to: c.to, from: c.from, fromName: c.fromName, roomName: c.roomName, text: c.text, ts: c.ts, status: c.status, reason: c.reason || "", result: c.result || "", replies: c.replies || [] }));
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
      if (path !== "/api/look" && body && !body.tooBig && !body.bad && JSON.stringify(body).length > 32_000) return send(res, 413, { error: "너무 커요" });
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
        const [cv, ids, live, tin] = await redis(["GET", "cls:" + code], ["SMEMBERS", "memset:" + code], ["GET", "live:" + code], ["LRANGE", "sent:" + code, 0, 99]);
        const c = parse(cv);
        if (!c) return send(res, 404, { error: "없는 수업 코드예요" });
        let members = [];
        if (ids.length) {
          const [vals, metas, rcs, ...sts] = await redis(["MGET", ...ids.map(x => "mem:" + x)], ["MGET", ...ids.map(x => "lookmeta:" + x)], ["MGET", ...ids.map(x => "rconsent:" + x)], ...ids.map(x => ["HVALS", "mst:" + x]));
          const gone = [];
          ids.forEach((x, k) => { const m = parse(vals[k]); if (m) { const v = sts[k] || []; members.push({ id: m.id, name: m.name, summary: m.summary || {}, joined: m.joined, updated: m.updated, look: parse(metas[k]),
            remote: (() => { const c = parse(rcs[k]); return consentAllows(c, "teacher") ? { rooms: c.rooms, until: c.until, perHour: c.perHour } : null; })(),
            msg: { read: v.filter(z => z === "read").length, started: v.filter(z => z === "started").length, declined: v.filter(z => z === "declined").length } }); } else gone.push(x); });
          if (gone.length) await redis(["SREM", "memset:" + code, ...gone]);
        }
        members.sort((a, b) => a.joined - b.joined);
        return send(res, 200, { class: c, now: t, members, live: live ? parseInt(live, 10) : 0 });
      }
      if (path === "/api/admin/message" && method === "POST") {
        const code = s(body.code, 12).toUpperCase();
        if (!(await redis(["EXISTS", "cls:" + code]))[0]) return send(res, 404, { error: "없는 수업 코드예요" });
        const [st, r] = await sendMessage(code, "teacher", body.fromName || "강사", s(body.to, 20) || "all", body.text);
        return send(res, st, r);
      }
      if (path === "/api/admin/messages" && method === "GET") {
        const code = (u.searchParams.get("code") || "").toUpperCase();
        const [ids] = await redis(["LRANGE", "sent:" + code, 0, 99]);
        const vals = ids.length ? (await redis(["MGET", ...ids.map(x => "msg:" + x)]))[0] : [];
        return send(res, 200, { messages: vals.map(parse).filter(Boolean) });
      }
      if (path === "/api/admin/message" && method === "DELETE") {
        await redis(["DEL", "msg:" + (u.searchParams.get("id") || "")]);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/admin/live" && method === "POST") {
        const code = s(body.code, 12).toUpperCase();
        if (body.on) await redis(["SET", "live:" + code, String(t), "EX", 6 * 3600]); else await redis(["DEL", "live:" + code]);
        return send(res, 200, { ok: true, live: !!body.on });
      }
      if (path === "/api/admin/chat" && method === "GET") {   // 강사 ↔ 이 대표님 1:1 (+ 강사가 모두에게 보낸 것)
        const code = (u.searchParams.get("code") || "").toUpperCase(), id = u.searchParams.get("id") || "";
        const [ids, stm] = await redis(["LRANGE", "sent:" + code, 0, 299], ["HGETALL", "mst:" + id]);
        const vals = ids.length ? (await redis(["MGET", ...ids.map(x => "msg:" + x)]))[0] : [];
        const sm = {}; for (let k = 0; k < (stm || []).length; k += 2) sm[stm[k]] = stm[k + 1];
        const msgs = vals.map(parse).filter(Boolean).filter(m => (m.from === "teacher" && (m.to === id || m.to === "all")) || (m.from === id && m.to === "teacher"))
          .map(m => ({ id: m.id, from: m.from, fromName: m.fromName, to: m.to, text: m.text, ts: m.ts, mine: m.from === "teacher", read: m.from === "teacher" && !!sm[m.id] }));
        const unread = msgs.filter(m => !m.mine).map(m => m.id);
        if (unread.length) await redis(["HSET", "tmst:" + code, ...unread.flatMap(x => [x, "read"])], ["EXPIRE", "tmst:" + code, WEEK_S]);
        return send(res, 200, { messages: msgs.reverse() });
      }
      if (path === "/api/admin/remote" && method === "POST") {
        const code = s(body.code, 12).toUpperCase();
        const [st, r] = await sendCommand(code, s(body.to, 20), "teacher", body.fromName || "강사", "teacher:" + sha(ADMIN).slice(0, 16), s(body.room, 12), body.text);
        return send(res, st, r);
      }
      if (path === "/api/admin/remote" && method === "GET") {
        const id = u.searchParams.get("id") || "";
        const [cv] = await redis(["GET", "rconsent:" + id]);
        return send(res, 200, { consent: parse(cv), commands: (await cmdList("rcmds:" + id)) });
      }
      if (path === "/api/admin/look" && method === "GET") {
        const id = u.searchParams.get("id") || "";
        const [lv] = await redis(["GET", "look:" + id]);
        const l = parse(lv);
        if (!l) return send(res, 404, { error: "꾸민 그림이 없어요" });
        return send(res, 200, l);
      }
      if (path === "/api/admin/member" && method === "DELETE") {
        const id = u.searchParams.get("id") || "";
        const [mv] = await redis(["GET", "mem:" + id]); const m = parse(mv);
        if (m) await redis(["DEL", "mem:" + id, "key:" + m.keyHash, "look:" + id, "lookmeta:" + id, "inbox:" + id, "mst:" + id, "block:" + id, "rconsent:" + id], ["SREM", "memset:" + m.code, id]);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/admin/class" && method === "DELETE") {
        const code = (u.searchParams.get("code") || "").toUpperCase();
        const [ids] = await redis(["SMEMBERS", "memset:" + code]);
        const vals = ids.length ? (await redis(["MGET", ...ids.map(x => "mem:" + x)]))[0] : [];
        const keys = vals.map(parse).filter(Boolean).map(m => "key:" + m.keyHash);
        await redis(["DEL", "cls:" + code, "memset:" + code, ...ids.map(x => "mem:" + x), ...ids.map(x => "look:" + x), ...ids.map(x => "lookmeta:" + x), ...keys], ["SREM", "clsset", code]);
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
    if (path === "/api/live" && method === "GET") {   // 오피스가 30초마다: 수업 '시작' 중인지 (명령 1개)
      const [v] = await redis(["GET", "live:" + (u.searchParams.get("code") || "").toUpperCase().slice(0, 12)]);
      return send(res, 200, { live: !!v });
    }
    if (path === "/api/ping" && method === "GET") {
      if (!auth.startsWith("Bearer ")) return send(res, 401, { error: "쓰기 키가 필요해요" });
      const kh = sha(auth.slice(7).trim());
      const last = PING_SEEN.get(kh) || 0;
      if (t - last < 900) return send(res, 429, { error: "1초에 1번까지예요" });
      PING_SEEN.set(kh, t);
      if (PING_SEEN.size > 5000) PING_SEEN.clear();
      const [v] = await redis(["GET", "ver:" + kh]);
      return send(res, 200, { v: parseInt(v || "0", 10) });
    }
    if (["/api/class/board", "/api/message", "/api/inbox", "/api/inbox/status", "/api/block", "/api/class/look",
         "/api/remote/consent", "/api/remote/command", "/api/remote/inbox", "/api/remote/status", "/api/remote/sent"].includes(path)) {
      if (!auth.startsWith("Bearer ")) return send(res, 401, { error: "쓰기 키가 필요해요" });
      const [mid] = await redis(["GET", "key:" + sha(auth.slice(7).trim())]);
      const [mv] = mid ? await redis(["GET", "mem:" + mid]) : [null];
      const me = parse(mv);
      if (!me) return send(res, 401, { error: "쓰기 키가 맞지 않아요" });
      if (path === "/api/class/board" && method === "GET") {   // 참여자용: 다른 사람은 '수업 모두에게' 방만
        const [ids] = await redis(["SMEMBERS", "memset:" + me.code]);
        const [vals, metas, rcs] = ids.length ? await redis(["MGET", ...ids.map(x => "mem:" + x)], ["MGET", ...ids.map(x => "lookmeta:" + x)], ["MGET", ...ids.map(x => "rconsent:" + x)]) : [[], [], []];
        const members = [];
        ids.forEach((x, k) => { const m = parse(vals[k]); if (!m) return; const cv = classView(m.summary || {}); const rc = parse(rcs[k]);
          members.push({ id: m.id, name: m.name, me: m.id === me.id, summary: cv, updated: m.updated, joined: m.joined, look: cv.rooms.length ? parse(metas[k]) : null,
            remote: m.id !== me.id && consentAllows(rc, me.id) ? { rooms: rc.rooms } : null }); });
        members.sort((a, b) => a.joined - b.joined);
        return send(res, 200, { code: me.code, now: t, members });
      }
      if (path === "/api/remote/consent" && method === "PUT") {
        const c = sanitizeConsent(body);
        const ttl = c.until ? Math.max(60, Math.min(WEEK_S, Math.ceil((c.until - t) / 1000))) : WEEK_S;
        await redis(["SET", "rconsent:" + me.id, JSON.stringify(c), "EX", ttl]);
        return send(res, 200, { ok: true, consent: c });
      }
      if (path === "/api/remote/consent" && method === "DELETE") {   // 철회: 대기 중 지시도 거절 처리
        const list = await cmdList("rcmds:" + me.id);
        const cmds = [["DEL", "rconsent:" + me.id]];
        for (const c of list.filter(x => x.status === "delivered")) { const [cv] = await redis(["GET", "cmd:" + c.id]); const full = parse(cv); if (full) { full.status = "rejected"; full.reason = "대표님이 원격 지시를 껐어요"; cmds.push(["SET", "cmd:" + c.id, JSON.stringify(full), "EX", 86400]); } }
        await redis(...cmds);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/remote/command" && method === "POST") {
        if (!(await rateOk(me.id))) return send(res, 429, { error: "1분에 5개, 하루 100개까지예요" });
        const [st, r] = await sendCommand(me.code, s(body.to, 20), me.id, me.name, "member:" + sha(auth.slice(7).trim()).slice(0, 16), s(body.room, 12), body.text);
        return send(res, st, r);
      }
      if (path === "/api/remote/inbox" && method === "GET") {
        const list = await cmdList("rcmds:" + me.id);
        const [ids] = await redis(["LRANGE", "rcmds:" + me.id, 0, 29]);
        const full = ids.length ? (await redis(["MGET", ...ids.map(x => "cmd:" + x)]))[0].map(parse).filter(Boolean) : [];
        return send(res, 200, { now: t, commands: full.filter(c => c.status === "delivered").map(c => ({ id: c.id, from: c.from, fromName: c.fromName, sig: c.sig, room: c.room, roomName: c.roomName, text: c.text, ts: c.ts, exp: c.exp })) });
      }
      if (path === "/api/remote/status" && method === "POST") {
        const [cv] = await redis(["GET", "cmd:" + s(body.id, 12)]);
        const c = parse(cv);
        if (!c || c.to !== me.id) return send(res, 404, { error: "없는 지시예요" });
        if (!["started", "rejected", "done"].includes(body.status)) return send(res, 400, { error: "형식이 이상해요" });
        c.status = body.status; if (body.reason !== undefined) c.reason = s(body.reason, 80);
        if (body.result) c.result = s(body.result, 1500);
        if (Array.isArray(body.replies)) {   // AI 답(대표님 오피스가 비밀값을 가린 뒤, 1500자까지). 지시 하나에 20개까지
          const have = new Set((c.replies || []).map(x => x.ts));
          const add = body.replies.slice(0, 3).map(x => ({ ts: i(x && x.ts, 0, 1e14), text: String((x && x.text) ?? "").replace(/\r/g, "").trim().slice(0, 1500) })).filter(x => x.text && !have.has(x.ts));
          c.replies = [...(c.replies || []), ...add].slice(-20);
          if (add.length) c.result = add[add.length - 1].text;
        }
        await redis(["SET", "cmd:" + c.id, JSON.stringify(c), "EX", 86400]);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/remote/sent" && method === "GET") {
        return send(res, 200, { commands: await cmdList("rsent:" + me.id + ":" + me.code) });
      }
      if (path === "/api/class/look" && method === "GET") {
        const id = u.searchParams.get("id") || "";
        const [mv2, lv] = await redis(["GET", "mem:" + id], ["GET", "look:" + id]);
        const m2 = parse(mv2), l = parse(lv);
        if (!m2 || m2.code !== me.code || !l || !classView(m2.summary || {}).rooms.length) return send(res, 404, { error: "볼 수 있는 그림이 없어요" });
        return send(res, 200, l);
      }
      if (path === "/api/message" && method === "POST") {
        if (!(await rateOk(me.id))) return send(res, 429, { error: "메시지는 1분에 5개, 하루 100개까지예요" });
        const [st, r] = await sendMessage(me.code, me.id, me.name, s(body.to, 20) || "all", body.text);
        return send(res, st, r);
      }
      if (path === "/api/inbox" && method === "GET") {
        const [ids, stm, mine, live] = await redis(["LRANGE", "inbox:" + me.id, 0, 99], ["HGETALL", "mst:" + me.id], ["LRANGE", "msent:" + me.id, 0, 99], ["GET", "live:" + me.code]);
        const all = [...ids, ...mine];
        const vals = all.length ? (await redis(["MGET", ...all.map(x => "msg:" + x)]))[0] : [];
        const sm = {}; for (let k = 0; k < (stm || []).length; k += 2) sm[stm[k]] = stm[k + 1];
        const msgs = vals.map(parse).filter(Boolean);
        const sentOne = msgs.filter(m => m.from === me.id && m.to !== "all");   // 내가 1:1로 보낸 것 → 받는 사람이 읽었는지
        const reads = sentOne.length ? await redis(...sentOne.map(m => m.to === "teacher" ? ["HGET", "tmst:" + me.code, m.id] : ["HGET", "mst:" + m.to, m.id])) : [];
        const rd = {}; sentOne.forEach((m, k) => { if (reads[k]) rd[m.id] = true; });
        return send(res, 200, { me: me.id, live: !!live, messages: msgs.map(m => ({ id: m.id, from: m.from, fromName: m.fromName, to: m.to, text: m.text, ts: m.ts, mine: m.from === me.id,
          status: m.from === me.id ? "" : (sm[m.id] || ""), read: !!rd[m.id] })) });
      }
      if (path === "/api/inbox/status" && method === "POST") {
        const st = ["read", "started", "declined"].includes(body.status) ? body.status : null;
        const ids = (Array.isArray(body.ids) ? body.ids : [body.id]).filter(x => /^[a-f0-9]{12}$/.test(x || "")).slice(0, 100);
        if (!st || !ids.length) return send(res, 400, { error: "형식이 이상해요" });
        await redis(["HSET", "mst:" + me.id, ...ids.flatMap(x => [x, st])], ["EXPIRE", "mst:" + me.id, WEEK_S]);
        return send(res, 200, { ok: true });
      }
      if (path === "/api/block" && method === "POST") {
        const who = s(body.from, 20);
        if (!/^[a-f0-9]{16}$/.test(who)) return send(res, 400, { error: "형식이 이상해요" });
        await redis([body.unblock ? "SREM" : "SADD", "block:" + me.id, who], ["EXPIRE", "block:" + me.id, WEEK_S]);
        return send(res, 200, { ok: true });
      }
      return send(res, 404, { error: "없는 주소예요" });
    }
    if ((path === "/api/summary" && method === "PUT") || (path === "/api/me" && method === "DELETE") || path === "/api/look") {
      if (!auth.startsWith("Bearer ")) return send(res, 401, { error: "쓰기 키가 필요해요" });
      const kh = sha(auth.slice(7).trim());
      const [id] = await redis(["GET", "key:" + kh]);
      const [mv] = id ? await redis(["GET", "mem:" + id]) : [null];
      const m = parse(mv);
      if (!m) return send(res, 401, { error: "쓰기 키가 맞지 않아요(나갔거나 7일이 지났을 수 있어요)" });
      if (path === "/api/look" && method === "DELETE") {
        await redis(["DEL", "look:" + id, "lookmeta:" + id]);
        return send(res, 200, { ok: true, deleted: true });
      }
      if (path === "/api/look" && method === "PUT") {
        const day = new Date().toISOString().slice(0, 10);
        const [cnt] = await redis(["INCR", "lookcnt:" + id + ":" + day]);
        if (cnt === 1) await redis(["EXPIRE", "lookcnt:" + id + ":" + day, 90000]);
        if (cnt > LOOK_PER_DAY) return send(res, 429, { error: "오늘은 그림을 너무 많이 올렸어요(하루 30번)" });
        const l = sanitizeLook(body);
        if (l.error) return send(res, 400, { error: l.error });
        const meta = { hash: l.hash, theme: l.theme, hasBg: !!l.bg, avatars: Object.keys(l.avatars), at: t };
        await redis(["SET", "look:" + id, JSON.stringify({ ...meta, bg: l.bg, avatars: l.avatars }), "EX", WEEK_S], ["SET", "lookmeta:" + id, JSON.stringify(meta), "EX", WEEK_S]);
        return send(res, 200, { ok: true, hash: l.hash });
      }
      if (path === "/api/look") return send(res, 404, { error: "없는 주소예요" });
      if (method === "DELETE") {
        await redis(["DEL", "mem:" + id, "key:" + kh, "look:" + id, "lookmeta:" + id, "inbox:" + id, "mst:" + id, "block:" + id, "rconsent:" + id], ["SREM", "memset:" + m.code, id]);
        return send(res, 200, { ok: true, deleted: true });
      }
      const [okRate] = await redis(["SET", "rl:" + id, "1", "NX", "PX", MIN_PUT_GAP_MS]);
      if (okRate !== "OK") return send(res, 429, { error: "너무 자주 보냈어요" });
      m.summary = sanitizeSummary(body.summary); m.name = s(body.name, 20) || m.name; m.updated = t;
      await redis(["SET", "mem:" + id, JSON.stringify(m), "EX", WEEK_S], ["EXPIRE", "key:" + kh, WEEK_S], ["EXPIRE", "look:" + id, WEEK_S], ["EXPIRE", "lookmeta:" + id, WEEK_S]);
      return send(res, 200, { ok: true });
    }
    return send(res, 404, { error: "없는 주소예요" });
  } catch (e) {
    return send(res, 500, { error: "허브 오류: " + String(e.message || e).slice(0, 120) });
  }
}

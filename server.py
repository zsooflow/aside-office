#!/usr/bin/env python3
"""Aside Office - Aside 작업 기록을 사무실 화면으로 보여주는 작은 서버.

Aside가 이 Mac에 저장하는 작업 기록(state.db, messages.jsonl)을 '읽기 전용'으로 열어서
/api/state 로 방(프로젝트) · 직원(작업) · 지금 하는 단계 · 대화를 JSON으로 내보냅니다.
Aside 데이터에는 절대 쓰지 않습니다. 파이썬 기본 모듈만 씁니다.

실행:  python3 server.py            (http://localhost:8787)
설정:  config.json (없으면 기본값)
"""
import json, os, re, sqlite3, time, glob, secrets, socket, subprocess
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
CFG_PATH = os.path.join(HERE, "config.json")

DEFAULT_CFG = {
    "aside_dir": "~/.aside/u/0",
    "port": 8686,
    "host": "0.0.0.0",
    "hours": 48,
    "rooms": [],            # 비우면 모든 프로젝트. 예: ["ai-강의"]
    "exclude_rooms": ["personal"],
    "max_comments": 60,
    "theme": "pixel",
    "access_key": "",       # 비우면 처음 실행 때 자동 생성 (폰에서 볼 때 필요)
    "send_link": "",        # 지시 보내기 버튼 링크 (예: 텔레그램 봇 t.me/...)
    "allow_send": True,      # 화면에서 직원에게 지시 보내기 (Aside CLI 공식 명령 사용)
    "aside_cli": "$HOME/.aside/cli/Aside CLI.app/Contents/MacOS/aside",
    "team_rules": [          # 작업 제목 → 팀 이름
        ["밈|크리스마스", "밈팀"], ["드라마", "드라마팀"], ["시트콤", "시트콤팀"],
        ["레퍼런스|쇼츠", "레퍼런스팀"], ["덱|Figma|피그마", "덱팀"], ["사무실|대시보드", "사무실팀"],
        ["텔레그램|비서|건기식", "비서"]
    ]
}

def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        cfg.update(json.load(open(CFG_PATH, encoding="utf-8")))
    if not cfg.get("access_key"):
        cfg["access_key"] = secrets.token_urlsafe(9)
        json.dump(cfg, open(CFG_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    cfg["aside_dir"] = os.path.expanduser(cfg["aside_dir"])
    return cfg

CFG = load_cfg()

def team_of(title, is_root):
    for pat, name in CFG["team_rules"]:
        if re.search(pat, title or ""):
            return name
    return "팀장" if is_root else (title or "직원")[:6]

CLEAN_RES = [
    (re.compile(r"<recalled_memories>[\s\S]*?</recalled_memories>"), ""),
    (re.compile(r"<system_message>[\s\S]*?</system_message>"), ""),
    (re.compile(r"<aside_agent_message[^>]*>|</aside_agent_message>"), ""),
    (re.compile(r"From another agent[^\n]*"), ""),
    (re.compile(r"\b(tmp|artifacts)/[^\s,)]+"), ""),
    (re.compile(r"\S+\.(jsonl|md|mp4|png|jpg)\b"), ""),
    (re.compile(r"\]\([^)]*\)"), "]"),
    (re.compile(r"[#*`>|]"), ""),
    (re.compile(r"\s+"), " "),
]

def clean(s, n=150):
    s = str(s or "")
    for rx, rep in CLEAN_RES:
        s = rx.sub(rep, s)
    s = s.strip()
    return s if len(s) <= n else s[: n - 1] + "…"

def text_of(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return ""

def tail_messages(sid, since_ms, max_bytes=1_500_000):
    paths = glob.glob(os.path.join(CFG["aside_dir"], "sessions", f"*_{sid}", "messages.jsonl"))
    if not paths:
        return []
    p = paths[0]
    size = os.path.getsize(p)
    with open(p, "rb") as f:
        f.seek(max(0, size - max_bytes))
        raw = f.read().split(b"\n")
    if size > max_bytes:
        raw = raw[1:]
    out = []
    for line in raw:
        if not line or len(line) > 400_000:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("timestamp", 0) >= since_ms and o.get("role") in ("user", "assistant"):
            out.append(o)
    return out

def now_doing(msgs, running):
    for m in reversed(msgs):
        if m.get("role") != "assistant":
            continue
        for c in reversed(m.get("content") or []):
            if c.get("type") == "toolCall" and running:
                t = (c.get("arguments") or {}).get("title")
                if t:
                    return t
        tx = text_of(m)
        if tx.strip():
            return clean(tx, 70)
    return "대기 중"

def first_quote(s):
    m = re.search(r"[\"“]([^\"”]{6,140})[\"”]", s or "")
    return m.group(1) if m else ""


def model_of(row):
    try:
        m = json.loads(row["model"] or "{}")
        mid = m.get("modelId") or ""
    except Exception:
        mid = str(row["model"] or "")
    mid = mid.split("/")[-1]
    if mid.startswith("claude-"):
        parts = mid[7:].split("-")
        name = parts[0].capitalize()
        ver = ".".join(p for p in parts[1:] if p.isdigit())
        return (name + " " + ver).strip()
    if mid.startswith("gpt-"):
        return "GPT-" + mid[4:]
    return mid

def short_title(t, n=14):
    t = (t or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"

def build_state():
    db = sqlite3.connect(f"file:{os.path.join(CFG['aside_dir'], 'state.db')}?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    now = time.time()
    since = now - CFG["hours"] * 3600
    projects = {r["id"]: (r["name"] or r["id"]) for r in db.execute("select id,name from projects where archived_at is null")}
    rows = db.execute(
        "select id,project_id,parent_id,title,status,created_at,updated_at,trigger,model from sessions "
        "where updated_at>? and archived_at is null and coalesce(incognito,0)=0 and coalesce(ephemeral,0)=0", (since,)
    ).fetchall()
    rooms = []
    for pid, pname in projects.items():
        if CFG["rooms"] and pid not in CFG["rooms"]:
            continue
        if pid in CFG["exclude_rooms"]:
            continue
        sess = [r for r in rows if r["project_id"] == pid]
        if not sess:
            continue
        roots = [r for r in sess if not r["parent_id"]]
        kids = [r for r in sess if r["parent_id"]]
        agents, comments, older = [], [], 0
        latest = {}
        for r in sorted(roots, key=lambda x: -x["updated_at"]):
            name = team_of(r["title"], True)
            if name in latest or name in [a["name"] for a in agents]:
                name = re.split(r"[ ·:,(]", (r["title"] or "직원").strip())[0][:10] or "직원"
            msgs = tail_messages(r["id"], (r["created_at"] - 5) * 1000)
            running = r["status"] == "running"
            agents.append({"id": r["id"], "name": "팀장" if name == "팀장" else name, "team": short_title(r["title"]), "teamId": r["id"], "model": model_of(r), "role": r["title"], "lead": True,
                           "status": "run" if running else ("done" if now - r["updated_at"] < 6 * 3600 else "idle"),
                           "now": now_doing(msgs, running), "updated": int(r["updated_at"] * 1000), "pct": None})
            for m in msgs[-80:]:
                tx = text_of(m)
                if m["role"] == "user" and clean(tx):
                    comments.append({"ts": m["timestamp"], "from": "대표님", "to": name, "text": clean(tx, 160)})
                elif m["role"] == "assistant" and len(tx.strip()) > 15:
                    comments.append({"ts": m["timestamp"], "from": name, "to": "대표님", "text": clean(tx, 150)})
        for k in kids:
            team = team_of(k["title"], False)
            if team in latest and latest[team]["updated"] > k["updated_at"] * 1000:
                older += 1
                continue
            if team in latest:
                older += 1
            msgs = tail_messages(k["id"], (k["created_at"] - 5) * 1000)
            running = k["status"] == "running"
            parent = next((a for a in agents if a["id"] == k["parent_id"]), None)
            pname_ = parent["name"] if parent else "팀장"
            latest[team] = {"id": k["id"], "name": short_title(k["title"], 12), "team": parent["team"] if parent else "", "teamId": k["parent_id"], "model": model_of(k), "role": k["title"], "lead": False,
                            "status": "run" if running else "done", "now": now_doing(msgs, running),
                            "updated": int(k["updated_at"] * 1000), "pct": None if running else 100}
            first = True
            for m in msgs[-60:]:
                tx = text_of(m)
                if m["role"] == "user":
                    if first:
                        q = first_quote(tx)
                        txt = f"{k['title']} 맡아줘." + (f' 대표님 말씀: "{q}"' if q else "")
                        first = False
                    else:
                        txt = clean(tx, 150)
                    if re.search(r"[가-힣]", txt):
                        comments.append({"ts": m["timestamp"], "from": pname_, "to": team, "text": txt})
                elif m["role"] == "assistant" and len(tx.strip()) > 15 and re.search(r"[가-힣]", tx):
                    comments.append({"ts": m["timestamp"], "from": team, "to": pname_, "text": clean(tx, 150)})
        agents += list(latest.values())
        agents.sort(key=lambda a: (not a["lead"], a["status"] != "run", -a["updated"]))
        for i, a in enumerate(agents):
            a["seat"] = i if i < 6 else None
        comments.sort(key=lambda c: c["ts"])
        rooms.append({"id": pid, "name": pname, "agents": agents, "comments": comments[-CFG["max_comments"]:], "older": older})
    rooms.sort(key=lambda r: -max([a["updated"] for a in r["agents"]] or [0]))
    db.close()
    return {"syncedAt": int(now * 1000), "rooms": rooms, "theme": CFG["theme"], "sendLink": CFG["send_link"], "canSend": bool(CFG.get("allow_send"))}


def send_to_session(sid, mode, text):
    """Aside CLI 공식 명령으로 지시 전달. queue=지금 단계 끝나면, steer=바로 끼어들기, resume=쉬는 작업 깨우기"""
    if mode not in ("queue", "steer", "resume"):
        return False, "mode는 queue, steer, resume 중 하나"
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", sid or ""):
        return False, "작업 id가 이상해요"
    text = (text or "").strip()[:2000]
    if not text:
        return False, "보낼 말이 비어 있어요"
    cli = os.path.expandvars(CFG["aside_cli"])
    cmd = [cli, "session", mode, sid, text]
    if mode == "resume":
        cmd[3:3] = ["--timeout", "3s"]
    if mode in ("queue", "steer"):
        cmd[3:3] = ["--host", "local"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    except Exception as e:
        return False, str(e)
    out = (p.stdout + p.stderr).strip()
    ok = p.returncode == 0 or (mode == "resume" and "timed out" in out.lower())
    return ok, out[-400:]

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, *a):
        pass

    def _authed(self):
        if self.client_address[0] in ("127.0.0.1", "::1"):
            return True
        q = parse_qs(urlparse(self.path).query)
        return q.get("key", [""])[0] == CFG["access_key"] or ("key=" + CFG["access_key"]) in (self.headers.get("Cookie") or "")

    def do_GET(self):
        u = urlparse(self.path)
        if not self._authed():
            self.send_response(403); self.end_headers(); self.wfile.write("접근 키가 필요해요".encode()); return
        if u.path == "/api/state":
            try:
                body = json.dumps(build_state(), ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(body)
            except Exception as e:
                self.send_response(500); self.end_headers(); self.wfile.write(str(e).encode())
            return
        if u.path in ("/", "/index.html") and "key=" in (u.query or ""):
            self.send_response(302)
            self.send_header("Set-Cookie", f"key={CFG['access_key']}; Path=/; Max-Age=2592000; SameSite=Lax")
            self.send_header("Location", "/"); self.end_headers(); return
        return super().do_GET()

    def do_POST(self):
        u = urlparse(self.path)
        if not self._authed():
            self.send_response(403); self.end_headers(); return
        if u.path == "/api/send" and CFG.get("allow_send"):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            except Exception:
                body = {}
            ok, msg = send_to_session(body.get("id"), body.get("mode"), body.get("text"))
            res = json.dumps({"ok": ok, "message": msg}, ensure_ascii=False).encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json; charset=utf-8"); self.end_headers(); self.wfile.write(res)
            return
        self.send_response(404); self.end_headers()

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close(); return ip
    except Exception:
        return "127.0.0.1"

if __name__ == "__main__":
    srv = ThreadingHTTPServer((CFG["host"], CFG["port"]), Handler)
    print(f"Aside 사무실: http://localhost:{CFG['port']}")
    print(f"폰(같은 와이파이): http://{lan_ip()}:{CFG['port']}/?key={CFG['access_key']}")
    srv.serve_forever()

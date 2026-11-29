#!/usr/bin/env python3
"""Aside Office (나만의 작은 Aside 작업실) - Aside 작업 기록을 사무실 화면으로 보여주는 작은 서버.

Aside가 이 Mac에 저장하는 작업 기록(state.db, messages.jsonl)을 '읽기 전용'으로 열어서
/api/state 로 방(프로젝트) · 직원(작업) · 지금 하는 단계 · 대화를 JSON으로 내보냅니다.
Aside 데이터에는 절대 쓰지 않습니다. 파이썬 기본 모듈만 씁니다.

실행:  python3 server.py            (http://localhost:8787)
설정:  config.json (없으면 기본값)
"""
import json, os, re, sqlite3, time, glob, secrets, socket, subprocess, threading, hashlib, heapq
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import aside_daemon
import classboard

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
CFG_PATH = os.path.join(HERE, "config.json")

DEFAULT_CFG = {
    "aside_dir": "~/.aside/u/0",
    "port": 8686,
    "host": "127.0.0.1",    # 폰은 Tailscale 주소로. 같은 와이파이로 직접 보려면 0.0.0.0
    "hours": 48,
    "rooms": [],            # 비우면 모든 프로젝트. 예: ["ai-강의"]
    "exclude_rooms": ["personal"],
    "max_comments": 60,
    "theme": "pixel",
    "access_key": "",       # 비우면 처음 실행 때 자동 생성 (폰에서 볼 때 필요)
    "send_link": "",        # 지시 보내기 버튼 링크 (예: 텔레그램 봇 t.me/...)
    "allow_send": True,      # 화면에서 직원에게 지시 보내기 (Aside CLI 공식 명령 사용)
    "aside_cli": "",         # 비우면 자동으로 찾아요 (맥 ~/.aside/cli/…/aside, 윈도우 %LOCALAPPDATA%\\Aside\\CLI\\current\\aside.exe)
    "daemon_url": "http://127.0.0.1:21420",   # Aside 앱 안의 daemon (새 채팅 만들 때)
    "aside_account": "",     # 비우면 aside_dir 끝 번호로 (…/u/0 → u0)
    "max_send_chars": 4000,
    "local_no_login": True,  # 이 컴퓨터에서 localhost로 열 때는 접속 코드 없이 (Tailscale·와이파이로 들어오면 코드 필요)
}

OFFICE_HOME = os.path.join(os.path.expanduser("~"), ".aside-office")
ENV_FILE = os.path.join(OFFICE_HOME, "env")
TOKEN_FILE = os.path.join(OFFICE_HOME, "token")

def read_env_file(path):
    out = {}
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"')
    return out

def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        cfg.update(json.load(open(CFG_PATH, encoding="utf-8")))
    # relay처럼 ~/.aside-office/env 와 환경변수가 config.json 보다 우선
    env = read_env_file(ENV_FILE)
    env.update({k: v for k, v in os.environ.items() if k.startswith(("OFFICE_", "ASIDE_USER_DIR", "ASIDE_CLI"))})
    if env.get("OFFICE_PORT"): cfg["port"] = int(env["OFFICE_PORT"])
    if env.get("OFFICE_HOST"): cfg["host"] = env["OFFICE_HOST"]
    if env.get("ASIDE_USER_DIR"): cfg["aside_dir"] = env["ASIDE_USER_DIR"]
    if env.get("ASIDE_CLI"): cfg["aside_cli"] = env["ASIDE_CLI"]
    if env.get("OFFICE_DAEMON_URL") or os.environ.get("ASIDE_DAEMON_URL"):
        cfg["daemon_url"] = env.get("OFFICE_DAEMON_URL") or os.environ["ASIDE_DAEMON_URL"]
    if env.get("OFFICE_LOCAL_NO_LOGIN"): cfg["local_no_login"] = env["OFFICE_LOCAL_NO_LOGIN"] not in ("0", "false", "no")
    tf = env.get("OFFICE_TOKEN_FILE", TOKEN_FILE)
    if os.path.isfile(tf):
        tok = open(tf, encoding="utf-8").read().strip()
        if tok:
            cfg["access_key"] = tok
    if not cfg.get("access_key"):
        cfg["access_key"] = secrets.token_urlsafe(9)
        json.dump(cfg, open(CFG_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    cfg["aside_dir"] = os.path.expanduser(os.path.expandvars(cfg["aside_dir"]))
    cli = os.path.expanduser(os.path.expandvars(cfg.get("aside_cli") or ""))
    cfg["aside_cli"] = cli if cli and os.path.isfile(cli) else aside_daemon.default_cli()
    if not cfg.get("aside_account"):
        tail = os.path.basename(os.path.normpath(cfg["aside_dir"]))
        cfg["aside_account"] = "u" + tail if tail.isdigit() else "u0"
    return cfg

CFG = load_cfg()

TEAMS_PATH = os.path.join(HERE, "teams.json")
TEAMS_EXAMPLE = os.path.join(HERE, "teams.example.json")
TAG_RE = re.compile(r"^\s*\[([^\]]{1,20})\]\s*(.*)$")

def load_teams():
    """팀 이름·팀장 이름·직원 모습은 사람이 teams.json에서 정해요. AI가 지어내지 않아요."""
    for p in (TEAMS_PATH, TEAMS_EXAMPLE):
        if os.path.exists(p):
            try:
                return json.load(open(p, encoding="utf-8"))
            except Exception:
                pass
    return {}

def split_tag(title):
    """'[드라마팀] 사극 1화' → ('드라마팀', '사극 1화'). 형식이 아니면 (None, 제목)."""
    m = TAG_RE.match(title or "")
    if m:
        return m.group(1).strip(), (m.group(2).strip() or m.group(1).strip())
    return None, (title or "작업").strip()

def room_cfg(T, pid):
    return (T.get("rooms") or {}).get(pid) or {}

def team_by_rules(T, pid, title):
    """사람이 teams.json rooms.<프로젝트>.rules 에 적은 단어 규칙으로만 팀을 정해요. 위에 적은 팀부터 확인. 자동 추측 없음."""
    for team, words in (room_cfg(T, pid).get("rules") or {}).items():
        for w in words or []:
            if w and w in (title or ""):
                return team
    return None

def room_team_names(T, pid):
    """이 방에서 고를 수 있는 팀: 방 rules에 적은 팀이 있으면 그것, 없으면 teams.json 팀 중 다른 방 전용 팀을 뺀 것."""
    own = list((room_cfg(T, pid).get("rules") or {}).keys())
    if own:
        return own
    others = {t for p, rc in (T.get("rooms") or {}).items() if p != pid for t in ((rc or {}).get("rules") or {})}
    return [t for t in (T.get("teams") or {}) if t not in others]

def lead_cfg(T, pid):
    base = dict(T.get("lead") or {})
    base.update(((T.get("rooms") or {}).get(pid) or {}).get("lead") or {})
    base.setdefault("name", "팀장")
    return base

def look_of(T, team, task, is_lead, pid):
    """직원 모습: emoji / image / color. teams.json의 lead, teams, members 순서로 덮어써요."""
    look = {}
    if is_lead:
        look.update(lead_cfg(T, pid))
    elif team:
        look.update((T.get("teams") or {}).get(team) or {})
    look.update((T.get("members") or {}).get(task) or {})
    pool = T.get("member_pool") or []
    if not is_lead and not look.get("image") and pool:
        # 팀 그림이 없는 직원은 member_pool 그림 중 하나를 작업 이름 기준으로 고정해서 써요(옷·모자만 다른 같은 캐릭터용).
        look["image"] = pool[int(hashlib.md5((task or "").encode()).hexdigest(), 16) % len(pool)]
    return {"emoji": look.get("emoji", ""), "image": look.get("image", ""), "color": look.get("color", "")}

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

# 비밀 값·토큰처럼 보이는 문자열은 화면에 안 보이게 가려요
MASK_RES = [
    re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b(ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)((?:password|passwd|비밀번호|token|secret|api[_ -]?key|access[_ -]?key|토큰|코드)\s*[:=：]\s*)[^\s,;'\"]{4,}"),
    re.compile(r"\b[0-9]{6,12}:[A-Za-z0-9_\-]{30,}"),          # 텔레그램 봇 토큰
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"\b(?=[A-Za-z0-9+/_\-]*[0-9])(?=[A-Za-z0-9+/_\-]*[A-Z])(?=[A-Za-z0-9+/_\-]*[a-z])[A-Za-z0-9+/_\-]{40,}={0,2}"),
]

def mask(s):
    s = str(s or "")
    for rx in MASK_RES:
        if rx.groups and rx.pattern.startswith("(?i)(("):
            s = rx.sub(lambda m: m.group(1) + "••••", s)
        else:
            s = rx.sub("••••", s)
    s = s.replace(CFG.get("access_key") or "\0", "••••")
    return s

def clean(s, n=150):
    s = mask(s)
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

# ---- 대화 파일 캐시: 파일 크기·수정 시각이 바뀐 부분만 다시 읽어요 ----
_PATH_CACHE, _LOGS, _LOGS_LOCK = {}, {}, threading.Lock()
TAIL_BYTES = 1_500_000

def msg_path(sid):
    p = _PATH_CACHE.get(sid)
    if p and os.path.exists(p):
        return p
    paths = glob.glob(os.path.join(CFG["aside_dir"], "sessions", f"*_{sid}", "messages.jsonl"))
    p = paths[0] if paths else None
    if p:
        _PATH_CACHE[sid] = p
    return p

def _parse_lines(raw):
    out = []
    for line in raw:
        if not line or len(line) > 400_000:
            continue
        head = line[:40]
        if b'"role":"user"' not in head and b'"role":"assistant"' not in head:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("role") not in ("user", "assistant"):
            continue
        texts, tools = [], []
        c = o.get("content")
        if isinstance(c, str):
            texts.append(c)
        elif isinstance(c, list):
            for x in c:
                if not isinstance(x, dict):
                    continue
                if x.get("type") == "text":
                    texts.append(x.get("text", ""))
                elif x.get("type") == "toolCall":
                    t = (x.get("arguments") or {}).get("title")
                    if t:
                        tools.append(t)
        content = [{"type": "text", "text": "\n".join(texts)}] + [{"type": "toolCall", "arguments": {"title": t}} for t in tools]
        out.append({"role": o["role"], "timestamp": o.get("timestamp", 0), "content": content})
    return out

class FileLog:
    """messages.jsonl 하나. 처음엔 끝부분만 읽고, 늘어난 부분만 이어 읽고, 필요하면 앞쪽을 더 읽어요."""
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.entries, self.start, self.end, self.mtime = [], None, 0, 0

    def _read(self, a, b, partial_first):
        with open(self.path, "rb") as f:
            f.seek(a)
            raw = f.read(b - a)
        lines = raw.split(b"\n")
        if partial_first:
            lines = lines[1:]
        return lines

    def refresh(self):
        with self.lock:
            st = os.stat(self.path)
            if self.start is None or st.st_size < self.end:          # 처음이거나 파일이 새로 쓰였으면
                self.start = max(0, st.st_size - TAIL_BYTES)
                self.end, self.entries = self.start, []
                if self.start > 0:                                   # 줄 중간에서 시작하지 않게
                    with open(self.path, "rb") as f:
                        f.seek(self.start)
                        f.readline()
                        self.start = self.end = f.tell()
            if st.st_size > self.end:
                with open(self.path, "rb") as f:
                    f.seek(self.end)
                    raw = f.read(st.st_size - self.end)
                cut = raw.rfind(b"\n")
                if cut >= 0:                                          # 다 쓴 줄까지만
                    self.entries += _parse_lines(raw[:cut].split(b"\n"))
                    self.end += cut + 1
            self.mtime = st.st_mtime
            return self

    def extend_back(self, nbytes=4_000_000):
        """앞쪽(더 오래된) 대화를 nbytes 만큼 더 읽어요. 더 없으면 False."""
        with self.lock:
            if not self.start:
                return False
            a = max(0, self.start - nbytes)
            with open(self.path, "rb") as f:
                f.seek(a)
                if a > 0:
                    f.readline()
                a2 = f.tell()
                raw = f.read(self.start - a2)
            if raw.endswith(b"\n"):
                raw = raw[:-1]
            self.entries = _parse_lines(raw.split(b"\n")) + self.entries
            self.start = a2
            return True

    def full(self):
        self.refresh()
        while self.extend_back():
            pass
        return self.entries

def get_log(sid):
    p = msg_path(sid)
    if not p:
        return None
    with _LOGS_LOCK:
        lg = _LOGS.get(p)
        if not lg:
            lg = _LOGS[p] = FileLog(p)
    return lg.refresh()

def tail_messages(sid, since_ms, max_bytes=TAIL_BYTES):
    lg = get_log(sid)
    if not lg:
        return []
    return [m for m in lg.entries if m["timestamp"] >= since_ms]

def now_doing(msgs, running):
    for m in reversed(msgs):
        if m.get("role") != "assistant":
            continue
        for c in reversed(m.get("content") or []):
            if c.get("type") == "toolCall" and running:
                t = (c.get("arguments") or {}).get("title")
                if t:
                    return mask(t)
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

# ---- 프로젝트 없이 쓰는 채팅 = 가상 방 하나 ----
CHATS_ID, CHATS_NAME = "_chats", "내 채팅(프로젝트 없음)"
CHATS_MAX_LEADS = 40       # 이 방은 채팅이 많을 수 있어 최근 40개만 팀장으로
_NOT_ROUTINE = "coalesce(trigger,'') not like '%\"type\":\"routine\"%'"   # 예약 작업(루틴)이 만든 채팅은 빼요
_CHATS_ROOT = f"project_id is null and parent_id is null and {_NOT_ROUTINE}"

def room_where(pid):
    """방에 속한 sessions 조건 (sql, 인자). 가상 방은 프로젝트 없는 채팅 + 그 하위 작업."""
    if pid == CHATS_ID:
        return f"(project_id is null and (({_CHATS_ROOT}) or parent_id in (select id from sessions where {_CHATS_ROOT})))", ()
    return "project_id=?", (pid,)

def room_of(row):
    return row["project_id"] or CHATS_ID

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
    room_list = list(projects.items())
    if room_allowed(CHATS_ID):
        has_chats = db.execute(f"select 1 from sessions where {_CHATS_ROOT} and {SESS_OK} limit 1").fetchone()
        if has_chats or not projects:      # 프로젝트 없이 채팅만 쓰는 대표님도 방이 하나는 보여요
            room_list.append((CHATS_ID, CHATS_NAME))
            projects[CHATS_ID] = CHATS_NAME
    for pid, pname in room_list:
        if not room_allowed(pid):
            continue
        if pid == CHATS_ID:
            roots0 = sorted([r for r in rows if r["project_id"] is None and not r["parent_id"] and '"type":"routine"' not in (r["trigger"] or "")],
                            key=lambda x: -x["updated_at"])[:CHATS_MAX_LEADS]
            sess = roots0 + [r for r in rows if r["project_id"] is None and r["parent_id"]]
        else:
            sess = [r for r in rows if r["project_id"] == pid]
        if not sess:      # 채팅이 아직 없는 프로젝트도 빈 방으로 보여요
            T = load_teams()
            rooms.append({"id": pid, "name": pname, "theme": room_cfg(T, pid).get("theme") or None, "teamNames": room_team_names(T, pid),
                          "agents": [], "comments": [], "older": 0, "empty": True})
            continue
        roots = [r for r in sess if not r["parent_id"]]
        kids = [r for r in sess if r["parent_id"]]
        # 팀원은 최근인데 팀장 채팅이 기간(hours) 밖이면, 그 채팅도 실제 마지막 시각 그대로 '쉬는 중' 팀장으로 보여줘요
        have = {r["id"] for r in roots}
        missing = sorted({k["parent_id"] for k in kids} - have)
        if missing:
            q = ",".join("?" * len(missing))
            w, wa = room_where(pid)
            roots += db.execute(
                f"select id,project_id,parent_id,title,status,created_at,updated_at,trigger,model from sessions "
                f"where id in ({q}) and {w} and parent_id is null and archived_at is null and coalesce(incognito,0)=0 and coalesce(ephemeral,0)=0",
                (*missing, *wa)).fetchall()
        if pid == CHATS_ID:      # 루틴이 맡긴 하위 작업 등, 이 방 팀장이 없는 하위 작업은 빼요
            have = {r["id"] for r in roots}
            kids = [k for k in kids if k["parent_id"] in have]
            if not roots:
                T = load_teams()
                rooms.append({"id": pid, "name": pname, "theme": room_cfg(T, pid).get("theme") or None, "teamNames": room_team_names(T, pid),
                              "agents": [], "comments": [], "older": 0, "empty": True})
                continue
        T = load_teams()
        known = set((T.get("teams") or {}).keys())
        lc = lead_cfg(T, pid)
        agents, comments, older = [], [], 0
        latest = {}
        roots_sorted = sorted(roots, key=lambda x: -x["updated_at"])
        for i, r in enumerate(roots_sorted):
            # 팀장 = 프로젝트 안의 채팅 하나. 이름은 teams.json의 lead.name (기본 '팀장')
            name = lc["name"] if len(roots_sorted) == 1 or i == 0 else f"{lc['name']} {i + 1}"
            msgs_all = tail_messages(r["id"], (r["created_at"] - 5) * 1000)
            msgs = [m for m in msgs_all if m.get("timestamp", 0) >= since * 1000]   # 대화 목록은 기간 안 것만
            running = r["status"] == "running"
            agents.append({"id": r["id"], "name": name, "team": short_title(r["title"], 18), "teamId": r["id"],
                           "tag": None, "model": model_of(r), "role": r["title"], "lead": True,
                           "look": look_of(T, None, r["title"], True, pid),
                           "status": "run" if running else ("done" if now - r["updated_at"] < 6 * 3600 else "idle"),
                           "now": now_doing(msgs_all, running), "updated": int(r["updated_at"] * 1000), "pct": None})
            for m in msgs[-80:]:
                tx = text_of(m)
                if m["role"] == "user" and clean(tx):
                    comments.append({"ts": m["timestamp"], "from": "대표님", "to": name, "text": clean(tx, 160), "sid": r["id"]})
                elif m["role"] == "assistant" and len(tx.strip()) > 15:
                    comments.append({"ts": m["timestamp"], "from": name, "to": "대표님", "text": clean(tx, 150), "sid": r["id"]})
        for k in sorted(kids, key=lambda x: -x["updated_at"]):
            # 팀원 = 채팅이 맡긴 하위 작업. 제목이 '[팀명] 작업명'이면 그 팀, 아니면 '팀 미지정'
            tag, task = split_tag(k["title"])
            if not tag:                # [팀명]이 없으면 사람이 적은 단어 규칙으로만 (없으면 팀 미지정)
                tag = team_by_rules(T, pid, k["title"])
            key = (k["parent_id"], tag) if tag else (k["parent_id"], "#" + k["id"])
            if key in latest:          # 같은 팀은 가장 최근 작업 한 명만 자리에 앉혀요
                older += 1
                continue
            if not tag and sum(1 for x in latest if x[0] == k["parent_id"] and x[1].startswith("#")) >= 6:
                older += 1
                continue
            msgs = tail_messages(k["id"], (k["created_at"] - 5) * 1000)
            running = k["status"] == "running"
            parent = next((a for a in agents if a["id"] == k["parent_id"]), None)
            pname_ = parent["name"] if parent else lc["name"]
            who = tag or short_title(task, 12)
            latest[key] = {"id": k["id"], "name": short_title(task, 14), "team": parent["team"] if parent else "",
                           "teamId": k["parent_id"], "tag": tag or "팀 미지정", "tagKnown": bool(tag and tag in known),
                           "model": model_of(k), "role": k["title"], "lead": False,
                           "look": look_of(T, tag, task, False, pid),
                           "status": "run" if running else "done", "now": now_doing(msgs, running),
                           "updated": int(k["updated_at"] * 1000), "pct": None if running else 100}
            first = True
            for m in msgs[-60:]:
                tx = text_of(m)
                if m["role"] == "user":
                    if first:
                        q = first_quote(tx)
                        txt = f"{task} 맡아줘." + (f' 대표님 말씀: "{q}"' if q else "")
                        first = False
                    else:
                        txt = clean(tx, 150)
                    if re.search(r"[가-힣]", txt):
                        comments.append({"ts": m["timestamp"], "from": pname_, "to": who, "text": mask(txt), "sid": k["id"]})
                elif m["role"] == "assistant" and len(tx.strip()) > 15 and re.search(r"[가-힣]", tx):
                    comments.append({"ts": m["timestamp"], "from": who, "to": pname_, "text": clean(tx, 150), "sid": k["id"]})
        agents += list(latest.values())
        agents.sort(key=lambda a: (not a["lead"], a["status"] != "run", -a["updated"]))
        for i, a in enumerate(agents):
            a["seat"] = i if i < 6 else None
        comments.sort(key=lambda c: c["ts"])
        tnames = room_team_names(T, pid)
        rooms.append({"id": pid, "name": pname, "theme": room_cfg(T, pid).get("theme") or None, "teamNames": tnames, "agents": agents, "comments": comments[-CFG["max_comments"]:], "older": older})
    rooms.sort(key=lambda r: (bool(r.get("empty")), -max([a["updated"] for a in r["agents"]] or [0])))
    db.close()
    T = load_teams()
    return {"syncedAt": int(now * 1000), "rooms": rooms, "theme": CFG["theme"], "avatarStyle": T.get("avatar_style", "initial"), "sendLink": CFG["send_link"], "canSend": bool(CFG.get("allow_send")),
            "projects": [{"id": k, "name": v} for k, v in projects.items() if room_allowed(k)], "maxChars": CFG["max_send_chars"]}


# ---- 대화 불러오기·검색 (읽기 전용) ----
SID_RE = re.compile(r"[A-Za-z0-9_-]{6,64}")
FULL_RES = [
    (re.compile(r"<recalled_memories>[\s\S]*?</recalled_memories>"), ""),
    (re.compile(r"<system_message>[\s\S]*?</system_message>"), ""),
    (re.compile(r"<system-reminder>[\s\S]*?</system-reminder>"), ""),
    (re.compile(r"<aside_agent_message[^>]*>|</aside_agent_message>"), ""),
    (re.compile(r"From another agent[^\n]*"), ""),
    (re.compile(r"<<[A-Z_]+>>"), ""),
    (re.compile(r"[ \t]+\n"), "\n"),
    (re.compile(r"\n{3,}"), "\n\n"),
]

def clean_full(s, n=3000):
    s = mask(s)
    for rx, rep in FULL_RES:
        s = rx.sub(rep, s)
    s = s.strip()
    return s if len(s) <= n else s[:n].rstrip() + " …(길어서 줄였어요)"

def open_db():
    db = sqlite3.connect(f"file:{os.path.join(CFG['aside_dir'], 'state.db')}?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db

def room_allowed(pid):
    return pid and not (CFG["rooms"] and pid not in CFG["rooms"]) and pid not in CFG["exclude_rooms"]

SESS_COLS = "id,project_id,parent_id,title,status,created_at,updated_at,model,trigger"
SESS_OK = "archived_at is null and coalesce(incognito,0)=0 and coalesce(ephemeral,0)=0"

def session_row(db, sid):
    if not SID_RE.fullmatch(sid or ""):
        return None
    r = db.execute(f"select {SESS_COLS} from sessions where id=? and {SESS_OK}", (sid,)).fetchone()
    if not r or not room_allowed(room_of(r)):
        return None
    if r["project_id"] is None:      # 프로젝트 없는 채팅은 가상 방 조건(루틴 제외)에 맞을 때만
        w, wa = room_where(CHATS_ID)
        if not db.execute(f"select 1 from sessions where id=? and {w}", (sid, *wa)).fetchone():
            return None
    return r

def readable(m, is_root):
    """사람이 읽을 말만. 도구 기록·시스템 문구는 빼요. who: boss(대표님) lead(팀장) member(팀원) agent(다른 직원 보고)"""
    raw = m["content"][0]["text"] if m["content"] else ""
    if m["role"] == "user":
        from_agent = "<aside_agent_message" in raw
        txt = clean_full(raw)
        if not txt:
            return None
        who = ("agent" if from_agent else "boss") if is_root else "lead"
    else:
        txt = clean_full(raw)
        if not txt:
            return None
        who = "lead" if is_root else "member"
    return {"ts": m["timestamp"], "who": who, "text": txt}

def session_history(sid, before=None, around=None, limit=50):
    db = open_db()
    try:
        r = session_row(db, sid)
    finally:
        db.close()
    if not r:
        return None
    lg = get_log(sid)
    if not lg:
        return {"id": sid, "items": [], "more": False, "status": r["status"]}
    is_root = not r["parent_id"]
    res = _session_history(lg, sid, is_root, before, around, limit)
    res["status"] = r["status"]          # running이면 채팅에 'AI가 일하는 중…'을 보여줘요
    return res

def _session_history(lg, sid, is_root, before, around, limit):
    limit = max(5, min(int(limit or 50), 200))

    def items_now():
        return [x for x in (readable(m, is_root) for m in lg.entries) if x]

    items = items_now()
    if around is not None:
        while lg.start and (not items or items[0]["ts"] > around):
            lg.extend_back(); items = items_now()
        idx = next((i for i, x in enumerate(items) if x["ts"] >= around), len(items) - 1)
        a = max(0, idx - limit // 2)
        while a == 0 and lg.start and idx < limit // 2 + 1:
            if not lg.extend_back():
                break
            items = items_now(); idx = next((i for i, x in enumerate(items) if x["ts"] >= around), len(items) - 1); a = max(0, idx - limit // 2)
        page = items[a:a + limit]
        return {"id": sid, "root": is_root, "items": page, "more": a > 0 or bool(lg.start), "newer": a + limit < len(items)}
    if before is not None:
        older = [x for x in items if x["ts"] < before]
        while len(older) < limit and lg.start:
            lg.extend_back(); items = items_now(); older = [x for x in items if x["ts"] < before]
        page = older[-limit:]
        return {"id": sid, "root": is_root, "items": page, "more": len(older) > limit or bool(lg.start)}
    while len(items) < limit and lg.start:
        lg.extend_back(); items = items_now()
    return {"id": sid, "root": is_root, "items": items[-limit:], "more": len(items) > limit or bool(lg.start)}

def _names(db, pid, T):
    lc = lead_cfg(T, pid)
    def name_of(r):
        if not r["parent_id"]:
            return lc["name"]
        tag, task = split_tag(r["title"])
        return tag or team_by_rules(T, pid, r["title"]) or short_title(task, 12)
    return lc["name"], name_of

def room_sessions(db, pid, before_s=None):
    w, wa = room_where(pid)
    q = f"select {SESS_COLS} from sessions where {w} and {SESS_OK}"
    args = list(wa)
    if before_s:
        q += " and created_at<?"; args.append(before_s)
    return db.execute(q + " order by updated_at desc", args).fetchall()

def room_history(pid, before, limit=50, max_sessions=400):
    """방 전체 대화를 시간 거꾸로. before(ms) 보다 오래된 것 limit개. 48시간 창 밖도 돼요."""
    if not room_allowed(pid):
        return None
    limit = max(5, min(int(limit or 50), 200))
    T = load_teams()
    db = open_db()
    try:
        lead_name, name_of = _names(db, pid, T)
        rows = room_sessions(db, pid, before / 1000)
    finally:
        db.close()
    heap, scanned, t0 = [], 0, time.time()
    _seq = iter(range(10**9))
    for r in rows:
        if len(heap) >= limit and r["updated_at"] * 1000 < heap[0][0]:
            break                      # 이 뒤 작업들은 전부 더 오래돼서 볼 필요 없어요
        if scanned >= max_sessions or time.time() - t0 > 6:
            break
        scanned += 1
        lg = get_log(r["id"])
        if not lg:
            continue
        is_root = not r["parent_id"]
        nm = name_of(r)
        def push_from(entries):
            for m in entries:
                if m["timestamp"] >= before:
                    continue
                x = readable(m, is_root)
                if not x:
                    continue
                fr = {"boss": "대표님", "lead": lead_name, "member": nm, "agent": "다른 직원"}[x["who"]]
                to = lead_name if (x["who"] in ("boss", "member", "agent")) else ("대표님" if is_root else nm)
                item = (x["ts"], next(_seq), {"ts": x["ts"], "from": fr, "to": to, "text": clean(x["text"], 300), "sid": r["id"]})
                if len(heap) < limit:
                    heapq.heappush(heap, item)
                elif item[0] > heap[0][0]:
                    heapq.heapreplace(heap, item)
        push_from(lg.entries)
        # 이 파일 앞부분이 아직 안 읽혔고, 그 안에 더 필요한 대화가 있을 수 있으면 조금 더 읽어요
        while lg.start and (len(heap) < limit or (lg.entries and lg.entries[0]["timestamp"] > heap[0][0])) and time.time() - t0 < 6:
            first = lg.entries[0]["timestamp"] if lg.entries else None
            n_before = len(lg.entries)
            if not lg.extend_back():
                break
            push_from(lg.entries[: len(lg.entries) - n_before])
    items = [x[2] for x in sorted(heap, key=lambda x: (x[0], x[1]))]
    return {"room": pid, "items": items, "more": len(items) >= limit}

def search_room(pid, q, limit=40, max_sessions=1500):
    if not room_allowed(pid):
        return None
    q = (q or "").strip()
    if len(q) < 1:
        return {"q": q, "hits": []}
    ql = q.lower()
    T = load_teams()
    db = open_db()
    try:
        lead_name, name_of = _names(db, pid, T)
        rows = room_sessions(db, pid)
    finally:
        db.close()
    hits, t0, scanned, partial = [], time.time(), 0, False
    for r in rows:
        if scanned >= max_sessions or time.time() - t0 > 8:
            partial = True
            break
        scanned += 1
        lg = get_log(r["id"])
        if not lg:
            continue
        entries = lg.full() if os.path.getsize(lg.path) < 60_000_000 else lg.entries
        is_root = not r["parent_id"]
        nm = name_of(r)
        for m in entries:
            raw = m["content"][0]["text"] if m["content"] else ""
            if ql not in raw.lower():
                continue
            x = readable(m, is_root)
            if not x or ql not in x["text"].lower():
                continue
            i = x["text"].lower().find(ql)
            snip = x["text"][max(0, i - 50): i + len(q) + 80].replace("\n", " ")
            fr = {"boss": "대표님", "lead": lead_name, "member": nm, "agent": "다른 직원"}[x["who"]]
            hits.append({"sid": r["id"], "ts": x["ts"], "from": fr, "who": x["who"], "task": short_title(r["title"], 24),
                         "snippet": ("…" if i > 50 else "") + snip + "…"})
    hits.sort(key=lambda h: -h["ts"])
    return {"q": q, "hits": hits[:limit], "total": len(hits), "partial": partial, "scanned": scanned}

def json_reply(h, obj, status=200):
    body = json.dumps(obj, ensure_ascii=False).encode()
    h.send_response(status)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.end_headers(); h.wfile.write(body)


_STATE = {"t": 0, "v": None}
_STATE_LOCK = threading.Lock()

def cached_state(ttl=2.0):
    """여러 화면(맥·폰)이 동시에 봐도 2초 안에는 한 번만 계산해요. 내용이 같으면 ETag로 304."""
    with _STATE_LOCK:
        if _STATE["v"] and time.time() - _STATE["t"] < ttl:
            return _STATE["v"]
        st = build_state()
        core = json.dumps({k: v for k, v in st.items() if k != "syncedAt"}, ensure_ascii=False, sort_keys=True)
        st["_etag"] = '"' + hashlib.md5(core.encode()).hexdigest()[:16] + '"'
        _STATE.update(t=time.time(), v=st)
        return st

# ---- 수업 보드 공유: 요약만 만들어요 ----
def done_today(pid):
    t0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    db = open_db()
    try:
        w, wa = room_where(pid)
        return db.execute(f"select count(*) from sessions where {w} and updated_at>=? and status!='running' and {SESS_OK}",
                          (*wa, t0)).fetchone()[0]
    finally:
        db.close()

def cb_summary(rooms, show_titles, show_look=False):
    st = cached_state()
    names = {p["id"]: p["name"] for p in st.get("projects", [])}
    rooms = [r for r in rooms if room_allowed(r["id"] if isinstance(r, dict) else r)]
    return classboard.build_summary(st, rooms, show_titles, done_today, names, mask, show_look)

classboard.PUSHER.get_summary = cb_summary

# ---- 원격 지시 실행 (동의 검사는 classboard.check_command가 먼저 해요) ----
def _remote_exec(pid, text):
    if os.environ.get("OFFICE_REMOTE_DRYRUN") == "1":
        return True, "시험 모드: 실제로 보내지 않았어요", None
    if not room_allowed(pid):
        return False, "고를 수 없는 방이에요", None
    try:
        sid = daemon_client().create_session(None if pid == CHATS_ID else pid)        # 모델·권한은 Aside 기본값 그대로 (바꾸지 않아요)
    except aside_daemon.DaemonError as e:
        if pid == CHATS_ID:          # 프로젝트 없는 새 채팅은 예비 방법(aside exec)으로도 같은 곳에 생겨요
            st, res = fallback_exec(text[: CFG["max_send_chars"]], str(e), chats=True)
            return bool(res.get("ok")), res.get("message", ""), None
        return False, str(e), None
    ok, msg = send_to_session(sid, "resume", text[: CFG["max_send_chars"]])
    if not ok:
        try:
            daemon_client().delete_session(sid)
        except Exception:
            pass
        return False, msg, None
    _STATE["t"] = 0
    return True, "새 채팅으로 시작했어요", sid

def _remote_state(sid):
    db = open_db()
    try:
        r = session_row(db, sid)
    finally:
        db.close()
    if not r:
        return None, ""
    if r["status"] == "running":
        return True, ""
    last = ""
    for m in reversed(tail_messages(sid, 0)):
        if m["role"] == "assistant":
            last = clean_full(m["content"][0]["text"] if m["content"] else "", 300)
            if last:
                break
    return False, last

def _remote_replies(sid, since_ts=0):
    """원격 지시 작업의 (일하는 중?, since_ts 뒤 AI 답 [(ts, 글)]). 글은 사람이 읽을 말만, 비밀값은 가리고 1500자까지."""
    db = open_db()
    try:
        r = session_row(db, sid)
    finally:
        db.close()
    if not r:
        return None, []
    out = []
    for m in tail_messages(sid, 0):
        if m["role"] != "assistant" or (m.get("timestamp") or 0) <= since_ts:
            continue
        t = clean_full(m["content"][0]["text"] if m["content"] else "", 1500)
        if t:
            out.append((int(m.get("timestamp") or 0), t))
    return r["status"] == "running", out

def _remote_stop(sid):
    if not SID_RE.fullmatch(sid or ""):
        return False, "작업 id가 이상해요"
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        p = subprocess.run([CFG["aside_cli"], "session", "stop", "--account", CFG["aside_account"], sid], capture_output=True, text=True, timeout=30, **kw)
    except Exception as e:
        return False, str(e)
    return p.returncode == 0, korean_cli_error(p.stdout + p.stderr) if p.returncode else ""

def _room_ok(pid):
    if not room_allowed(pid):
        return None
    if pid == CHATS_ID:
        return CHATS_NAME
    db = open_db()
    try:
        r = db.execute("select name from projects where id=? and archived_at is null", (pid,)).fetchone()
    finally:
        db.close()
    return (r[0] or pid) if r else None

classboard.REMOTE_EXEC, classboard.REMOTE_STATE, classboard.REMOTE_STOP, classboard.ROOM_OK = _remote_exec, _remote_state, _remote_stop, _room_ok
classboard.REMOTE_REPLIES = _remote_replies

def send_to_session(sid, mode, text):
    """Aside CLI 공식 명령으로 지시 전달. queue=지금 단계 끝나면, steer=바로 끼어들기, resume=쉬는 작업 깨우기"""
    if mode not in ("queue", "steer", "resume"):
        return False, "mode는 queue, steer, resume 중 하나"
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", sid or ""):
        return False, "작업 id가 이상해요"
    text = (text or "").strip()[: CFG["max_send_chars"]]
    if not text:
        return False, "보낼 말이 비어 있어요"
    cli = CFG["aside_cli"]
    if not os.path.isfile(cli):
        return False, "Aside CLI를 찾지 못했어요. Aside 앱 설정에서 CLI를 설치해 주세요."
    cmd = [cli, "session", mode, sid, text]
    if mode == "resume":
        cmd[3:3] = ["--timeout", "3s"]
    if mode in ("queue", "steer"):
        cmd[3:3] = ["--host", "local"]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40, **kw)
    except Exception as e:
        return False, f"Aside CLI를 실행하지 못했어요: {e}"
    out = (p.stdout + p.stderr).strip()
    low = out.lower()
    # resume은 --timeout 3s로 '기다리기만 멈추고' 작업은 계속 돌아가요. 이 경우는 성공이에요.
    ok = p.returncode == 0 or (mode == "resume" and any(k in low for k in ("timed out", "stopped waiting", "keeps running")))
    return ok, (out[-400:] if ok else korean_cli_error(out))

def korean_cli_error(out):
    o = (out or "").lower()
    if "keychain" in o or "sign daemon auth" in o or "local authentication" in o:
        return "Aside 로그인 확인(맥 열쇠고리)이 안 됐어요. 서버를 '터미널'이나 자동 실행으로 다시 켜 주세요."
    if "not found" in o or "no session" in o:
        return "그 채팅을 Aside에서 찾지 못했어요. 지워졌거나 보관됐을 수 있어요."
    if "connect" in o or "econnrefused" in o or "daemon" in o:
        return "Aside 앱(daemon)에 연결하지 못했어요. Aside 앱을 켜 주세요."
    if "running" in o and "already" in o:
        return "그 채팅이 이미 일하는 중이에요. '지금 단계 끝나면'이나 '바로 끼어들기'로 보내 주세요."
    return "보내지 못했어요: " + mask(out[-300:] or "원인을 알 수 없어요")

_DAEMON = None
def daemon_client():
    global _DAEMON
    if _DAEMON is None:
        _DAEMON = aside_daemon.DaemonClient(CFG["aside_cli"], CFG["daemon_url"], CFG["aside_account"])
    return _DAEMON

class BadInput(Exception):
    pass

def compose_send(body, is_local):
    """앱 안 작성 창에서 보내기. 반환: (http 상태, 결과 dict)"""
    if not CFG.get("allow_send"):
        return 403, {"ok": False, "message": "이 사무실은 보내기를 꺼 두었어요(config.json allow_send)."}
    if not isinstance(body, dict):
        raise BadInput("요청 형식이 이상해요")
    room, target, team = body.get("room"), body.get("target"), (body.get("team") or "").strip()
    mode, text = body.get("mode") or "auto", (body.get("text") or "").strip()
    if not text:
        raise BadInput("보낼 말이 비어 있어요")
    if len(text) > CFG["max_send_chars"]:
        raise BadInput(f"너무 길어요. {CFG['max_send_chars']}자 안으로 줄여 주세요(지금 {len(text)}자).")
    if mode not in ("auto", "queue", "steer", "resume"):
        raise BadInput("보내는 방식이 이상해요")
    if not isinstance(room, str) or not room_allowed(room):
        raise BadInput("방(프로젝트)을 골라 주세요")
    T = load_teams()
    teams = set(room_team_names(T, room)) | set((room_cfg(T, room).get("rules") or {}).keys())
    if team and team not in teams:
        raise BadInput("팀 목록(teams.json)에 없는 팀이에요")
    db = open_db()
    try:
        if room != CHATS_ID and not db.execute("select 1 from projects where id=? and archived_at is null", (room,)).fetchone():
            raise BadInput("그 방(프로젝트)이 Aside에 없어요")
        row = None
        if target != "new":
            row = session_row(db, target)
            if not row or room_of(row) != room:
                raise BadInput("보낼 채팅을 이 방에서 찾지 못했어요")
    finally:
        db.close()
    if team and not text.startswith(f"[{team}]"):
        text = f"[{team}] {text}"
    if target == "new":
        how = "새 채팅을 만들어 첫 지시를 보내요"
    else:
        if mode == "auto":
            mode = "queue" if row["status"] == "running" else "resume"
        how = {"queue": "지금 하는 단계가 끝나면 이어서", "steer": "하던 걸 멈추고 바로", "resume": "쉬는 채팅을 깨워서"}[mode]
    summary = {"room": room, "target": target, "title": (row["title"] if row else "새 채팅"), "how": how, "text": text[:300]}
    if not is_local and not body.get("confirm"):
        return 409, {"ok": False, "needConfirm": True, "summary": summary,
                     "message": "밖(폰·다른 기기)에서 보내는 거라 한 번 더 확인해 주세요."}
    if target != "new":
        ok, msg = send_to_session(row["id"], mode, text)
        if ok:
            _STATE["t"] = 0
        return (200 if ok else 502), {"ok": ok, "mode": mode, "sessionId": row["id"],
                                      "message": f"보냈어요. ({how})" if ok else msg}
    # 새 채팅: Aside daemon 공식 API로 프로젝트 안에 만들고 → CLI resume으로 첫 지시
    dc = daemon_client()
    try:
        sid = dc.create_session(None if room == CHATS_ID else room)     # 가상 방이면 프로젝트 없이
    except aside_daemon.DaemonError as e:
        return fallback_exec(text, str(e), chats=(room == CHATS_ID))
    ok, msg = send_to_session(sid, "resume", text)
    if not ok:
        try:
            dc.delete_session(sid)      # 빈 채팅이 남지 않게
        except Exception:
            pass
        return 502, {"ok": False, "message": "새 채팅은 만들었는데 첫 지시를 못 보내서 지웠어요. " + msg}
    _STATE["t"] = 0
    return 200, {"ok": True, "mode": "new", "sessionId": sid, "message": "새 채팅(새 팀장)을 만들고 지시를 보냈어요."}

def fallback_exec(text, why, chats=False):
    """daemon에 못 붙으면 CLI exec로 새 채팅만 시작해요. 이때는 프로젝트를 지정할 수 없어 '프로젝트 없음'에 생겨요."""
    cli = CFG["aside_cli"]
    if not os.path.isfile(cli):
        return 502, {"ok": False, "message": why}
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {"start_new_session": True}
    try:
        p = subprocess.Popen([cli, "exec", "--host", "local", "--account", CFG["aside_account"], text],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **kw)
    except Exception as e:
        return 502, {"ok": False, "message": f"{why} (예비 방법도 실패: {e})"}
    try:
        err = p.communicate(timeout=4)[1].decode("utf-8", "replace")
        if p.returncode:
            return 502, {"ok": False, "message": f"{why} (예비 방법도 실패: {korean_cli_error(err)})"}
    except subprocess.TimeoutExpired:
        pass                       # 4초 넘게 돌고 있으면 시작된 것
    _STATE["t"] = 0
    if chats:
        return 200, {"ok": True, "mode": "exec", "fallback": True,
                     "message": "새 채팅을 시작했어요(프로젝트 없음). 몇 초 뒤 '" + CHATS_NAME + "' 방에 보여요."}
    return 200, {"ok": True, "mode": "exec", "fallback": True,
                 "message": "Aside 앱(daemon)에 직접 붙지 못해서, 예비 방법으로 새 채팅을 시작했어요. "
                            "이 채팅은 '프로젝트 없음'에 생겨요(이 방에는 안 보여요). 원인: " + why}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, *a):
        pass

    def _is_local(self):
        # Tailscale Serve 같은 프록시는 127.0.0.1에서 들어오므로, 전달 헤더가 있으면 '밖에서 온 것'으로 봐요.
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        h = self.headers
        if h.get("X-Forwarded-For") or h.get("Tailscale-User-Login") or h.get("Forwarded"):
            return False
        host = (h.get("Host") or "").split(":")[0]
        return host in ("localhost", "127.0.0.1", "[::1]", "")

    def _cookie_key(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "office_key":
                return v
        return ""

    def _authed(self):
        if CFG.get("local_no_login", True) and self._is_local():
            return True
        key = CFG["access_key"]
        q = parse_qs(urlparse(self.path).query)
        if secrets.compare_digest(q.get("key", [""])[0], key):
            return True
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer ") and secrets.compare_digest(auth[7:].strip(), key):
            return True
        return secrets.compare_digest(self._cookie_key(), key)

    def _set_key_cookie(self):
        secure = "; Secure" if (self.headers.get("X-Forwarded-Proto") == "https" or self.headers.get("Tailscale-User-Login")) else ""
        self.send_header("Set-Cookie", f"office_key={CFG['access_key']}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{secure}")

    PUBLIC = ("/login.html", "/manifest.json", "/icons/", "/fonts/")

    def _send_login(self):
        try:
            body = open(os.path.join(WEB, "login.html"), "rb").read()
        except Exception:
            body = "접속 코드가 필요해요".encode()
        self.send_response(401); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/health":
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(b'{"ok":true}'); return
        if not self._authed():
            if u.path.startswith(self.PUBLIC):
                return super().do_GET()
            if u.path.startswith("/api/"):
                self.send_response(401); self.end_headers(); self.wfile.write("접속 코드가 필요해요".encode()); return
            return self._send_login()
        if u.path == "/api/state":
            try:
                st = cached_state()
                tag = st["_etag"]
                if self.headers.get("If-None-Match") == tag:
                    self.send_response(304); self.send_header("ETag", tag); self.end_headers(); return
                body = json.dumps({k: v for k, v in st.items() if k != "_etag"}, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store"); self.send_header("ETag", tag)
                self.end_headers(); self.wfile.write(body)
            except Exception as e:
                self.send_response(500); self.end_headers(); self.wfile.write(str(e).encode())
            return
        if u.path == "/api/classboard/remote":
            return json_reply(self, classboard.remote_public())
        if u.path == "/api/classboard/rsent":
            st, res = classboard.sent_commands()
            return json_reply(self, res, st)
        if u.path in ("/api/classboard/inbox", "/api/classboard/peers", "/api/classboard/peerlook"):
            if u.path == "/api/classboard/inbox":
                if (parse_qs(u.query).get("open") or [""])[0] == "1":
                    classboard.PINGER.chat_open()     # 채팅 창이 열린 동안: 수업 '시작'이면 3초, 아니면 10초마다 새 메시지 확인
                return json_reply(self, classboard.read_inbox())
            if u.path == "/api/classboard/peers":
                st, res = classboard.peers()
                return json_reply(self, res, st)
            st, res = classboard.peer_look((parse_qs(u.query).get("id") or [""])[0])
            return json_reply(self, res, st)
        if u.path == "/api/classboard":
            d = classboard.load()
            q = parse_qs(u.query)
            rooms = q["rooms"][0].split(",") if q.get("rooms") else classboard.room_specs(d)
            show = (q.get("titles") or [str(bool(d.get("showTitles"))).lower()])[0] == "true"
            try:
                preview = classboard.with_site(cb_summary([r for r in rooms if r], show, d.get("showLook", True) is not False), (q.get("site") or [d.get("site") or ""])[0])
            except Exception as e:
                preview = {"error": str(e)}
            return json_reply(self, {"status": classboard.public(d), "preview": preview, "local": self._is_local()})
        if u.path in ("/api/history", "/api/room_history", "/api/search"):
            q = parse_qs(u.query)
            g = lambda k, d=None: (q.get(k) or [d])[0]
            num = lambda k: int(g(k)) if (g(k) or "").lstrip("-").isdigit() else None
            try:
                if u.path == "/api/history":
                    res = session_history(g("id"), before=num("before"), around=num("around"), limit=num("limit") or 50)
                elif u.path == "/api/room_history":
                    res = room_history(g("room"), before=num("before") or int(time.time() * 1000), limit=num("limit") or 50)
                else:
                    res = search_room(g("room"), g("q", ""))
            except Exception as e:
                return json_reply(self, {"error": str(e)}, 500)
            return json_reply(self, res) if res is not None else json_reply(self, {"error": "볼 수 없는 작업이에요"}, 404)
        if u.path == "/themes/list.json":
            items = []
            for d in sorted(os.listdir(os.path.join(WEB, "themes"))):
                tp = os.path.join(WEB, "themes", d, "theme.json")
                if os.path.isfile(tp):
                    try:
                        items.append({"id": d, "name": json.load(open(tp, encoding="utf-8")).get("name", d)})
                    except Exception:
                        pass
            body = json.dumps(items, ensure_ascii=False).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body); return
        if u.path in ("/", "/index.html") and "key=" in (u.query or ""):
            self.send_response(302)
            self._set_key_cookie()
            self.send_header("Location", "/"); self.end_headers(); return
        return super().do_GET()

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/login":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                code = (json.loads(self.rfile.read(min(n, 2000)) or b"{}").get("code") or "").strip()
            except Exception:
                code = ""
            if code and secrets.compare_digest(code, CFG["access_key"]):
                self.send_response(200); self._set_key_cookie()
                self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b'{"ok":true}')
            else:
                time.sleep(1)
                self.send_response(401); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write('{"ok":false,"message":"코드가 맞지 않아요"}'.encode())
            return
        if not self._authed():
            self.send_response(401); self.end_headers(); return
        if u.path == "/api/classboard":
            if not self._is_local():
                return json_reply(self, {"ok": False, "message": "수업 보드 설정은 이 컴퓨터에서만 바꿀 수 있어요"}, 403)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_400_000:
                return json_reply(self, {"ok": False, "message": "너무 커요"}, 413)
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return json_reply(self, {"ok": False, "message": "요청 형식이 이상해요"}, 400)
            act = b.get("action")
            rooms = [r for r in (b.get("rooms") or []) if isinstance(r, str) and room_allowed(r)]
            if act == "join":
                st, res = classboard.join(b.get("hub"), b.get("code"), b.get("name"), rooms, b.get("showTitles"), b.get("site") or "", b.get("showLook", True) is not False)
            elif act == "update":
                ch = {k: b[k] for k in ("showTitles", "enabled", "name", "site", "showLook", "receiveMsgs") if k in b}
                for k in ("roomVis", "roomTitles", "roomLook", "roomName"):
                    if isinstance(b.get(k), dict):
                        ch[k] = {p: v for p, v in b[k].items() if room_allowed(p)}
                if "rooms" in b:
                    ch["rooms"] = rooms
                st, res = classboard.update(ch)
            elif act == "leave":
                st, res = classboard.leave()
            elif act == "remote":
                st, res = classboard.set_remote(b)
            elif act == "remoteStop":
                st, res = classboard.remote_stop(b.get("sid"))
            elif act == "remoteSeen":
                st, res = classboard.remote_seen([x for x in (b.get("ids") or []) if isinstance(x, str)][:50])
            elif act == "rcmd":
                st, res = classboard.send_command(b.get("to"), b.get("room"), b.get("text"))
            elif act == "message":
                st, res = classboard.send_message(b.get("to"), b.get("text"))
            elif act == "msgstatus":
                st, res = classboard.msg_status(b.get("ids") or b.get("id"), b.get("status") if b.get("status") in ("read", "started", "declined") else "read")
            elif act == "block":
                st, res = classboard.block(b.get("from"))
            elif act == "look":
                st, res = classboard.upload_look(b)
            else:
                st, res = 400, {"ok": False, "message": "알 수 없는 동작이에요"}
            return json_reply(self, res, st)
        if u.path == "/api/compose":
            n = int(self.headers.get("Content-Length") or 0)
            if n > 64_000:
                return json_reply(self, {"ok": False, "message": "너무 길어요"}, 400)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                status, res = compose_send(body, self._is_local())
            except (BadInput, ValueError) as e:
                return json_reply(self, {"ok": False, "message": str(e) if isinstance(e, BadInput) else "요청 형식이 이상해요"}, 400)
            except Exception as e:
                return json_reply(self, {"ok": False, "message": "보내는 중 문제가 생겼어요: " + mask(str(e))[:200]}, 500)
            return json_reply(self, res, status)
        if u.path == "/api/send" and CFG.get("allow_send"):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 64000)) or b"{}")
            except Exception:
                body = {}
            if not SID_RE.fullmatch(str(body.get("id") or "")) or body.get("mode") not in ("queue", "steer", "resume") \
                    or not str(body.get("text") or "").strip() or len(str(body.get("text"))) > CFG["max_send_chars"]:
                return json_reply(self, {"ok": False, "message": "작업·방식·내용을 확인해 주세요"}, 400)
            if not self._is_local() and not body.get("confirm"):
                return json_reply(self, {"ok": False, "needConfirm": True, "message": "밖에서 보내는 거라 한 번 더 확인해 주세요."}, 409)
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
    if os.environ.get("OFFICE_CLASSBOARD", "1") != "0":
        classboard.PUSHER.start()
        classboard.PINGER.start()
    print(f"Aside Office (나만의 작은 Aside 작업실): http://localhost:{CFG['port']}")
    if CFG["host"] in ("0.0.0.0", "::"):
        print(f"폰(같은 와이파이): http://{lan_ip()}:{CFG['port']}  (처음 열 때 접속 코드 입력)")
    print("폰(Tailscale): tailscale serve --bg --https=8443 http://127.0.0.1:%d  →  https://<맥이름>.<tailnet>.ts.net:8443" % CFG["port"])
    srv.serve_forever()

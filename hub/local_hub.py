#!/usr/bin/env python3
"""수업 보드 허브 - 파이썬 판 (기본 모듈만, SQLite).

Cloudflare Workers 판(worker.js)과 같은 주소·같은 규칙이에요. 시험(CI)이나 내 컴퓨터에서 허브를 직접 띄울 때 써요.
  실행:  CLASSBOARD_ADMIN_KEY=<관리자키> python3 hub/local_hub.py --port 8790 --db ~/.aside-office/hub.db

허브는 '요약'만 받아요. 아래 sanitize_summary가 허용한 칸(방 이름, 팀 이름, 인원, 상태, 모델, 마지막 시각,
오늘 끝낸 수, 켰을 때만 작업 제목)만 남기고 나머지는 버린 뒤 저장해요. 대화 내용·파일 경로·토큰 칸은 저장할 곳이 없어요.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
WEEK_MS = 7 * 24 * 3600 * 1000
MIN_PUT_GAP_MS = 10_000          # 한 사람이 10초에 한 번까지만 (무료 한도 보호)
MAX_BODY = 32_000
CODE_ABC = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 헷갈리는 0 O 1 I 뺌
STATUSES = ("run", "done", "idle")


def now_ms() -> int:
    return int(time.time() * 1000)


def _s(v, n):
    return str(v if v is not None else "").replace("\n", " ").strip()[:n]


def _i(v, lo=0, hi=10_000):
    try:
        return max(lo, min(hi, int(v)))
    except Exception:
        return 0


def sanitize_summary(raw) -> dict:
    """허용한 칸만 남겨요. 이 함수가 '무엇이 허브에 저장되는지'의 전부예요."""
    rooms = []
    for r in (raw or {}).get("rooms", [])[:8] if isinstance(raw, dict) else []:
        if not isinstance(r, dict):
            continue
        teams = [{"name": _s(t.get("name"), 20), "staff": _i(t.get("staff"), 0, 99), "running": _i(t.get("running"), 0, 99)}
                 for t in (r.get("teams") or [])[:12] if isinstance(t, dict)]
        members = []
        for m in (r.get("members") or [])[:24]:
            if not isinstance(m, dict):
                continue
            x = {"status": m.get("status") if m.get("status") in STATUSES else "idle",
                 "model": _s(m.get("model"), 24), "last": _i(m.get("last"), 0, 10**14),
                 "team": _s(m.get("team"), 20), "lead": bool(m.get("lead"))}
            if m.get("title"):
                x["title"] = _s(m.get("title"), 40)
            members.append(x)
        rooms.append({"name": _s(r.get("name"), 40), "vis": "class" if r.get("vis") == "class" else "teacher", "staff": _i(r.get("staff"), 0, 999),
                      "running": _i(r.get("running"), 0, 999), "done": _i(r.get("done"), 0, 999),
                      "idle": _i(r.get("idle"), 0, 999), "doneToday": _i(r.get("doneToday"), 0, 9999),
                      "teams": teams, "members": members})
    out = {"v": 1, "rooms": rooms}
    site = raw.get("site") if isinstance(raw, dict) else None
    if isinstance(site, str) and valid_site(site.strip()):
        out["site"] = site.strip()
    return out


SITE_RE = __import__("re").compile(r"^https://[A-Za-z0-9.-]+(:\d+)?(/[^\s\"'<>\\]*)?$")


def valid_site(url: str) -> bool:
    """대표님 사이트 주소: https만, 200자까지, 공백·따옴표·꺾쇠 없음."""
    return isinstance(url, str) and len(url) <= 200 and bool(SITE_RE.match(url))


def key_hash(k: str) -> str:
    return hashlib.sha256(("classboard:" + k).encode()).hexdigest()


class Hub:
    def __init__(self, db_path: str, admin_key: str):
        self.admin_key = admin_key
        self.lock = threading.Lock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.executescript(open(os.path.join(HERE, "schema.sql"), encoding="utf-8").read())

    def cleanup(self):
        t = now_ms()
        self.db.execute("delete from members where updated < ?", (t - WEEK_MS,))
        self.db.execute("delete from members where code in (select code from classes where expires < ?)", (t,))
        self.db.execute("delete from classes where expires < ?", (t,))
        self.db.commit()

    def is_admin(self, auth: str) -> bool:
        return bool(self.admin_key) and hmac.compare_digest(auth or "", "Bearer " + self.admin_key)

    def member_by_key(self, auth: str):
        if not (auth or "").startswith("Bearer "):
            return None
        return self.db.execute("select id, code, name from members where key_hash=?", (key_hash(auth[7:].strip()),)).fetchone()

    # 반환: (상태 코드, dict)
    def handle(self, method: str, path: str, query: dict, auth: str, body: dict):
        with self.lock:
            self.cleanup()
            t = now_ms()
            if path == "/api/health":
                return 200, {"ok": True}
            if path.startswith("/api/admin/"):
                if not self.is_admin(auth):
                    return 401, {"error": "관리자 키가 필요해요"}
                if path == "/api/admin/class" and method == "POST":
                    for _ in range(20):
                        code = "".join(secrets.choice(CODE_ABC) for _ in range(6))
                        if not self.db.execute("select 1 from classes where code=?", (code,)).fetchone():
                            break
                    self.db.execute("insert into classes(code,name,created,expires) values(?,?,?,?)",
                                    (code, _s(body.get("name"), 40), t, t + WEEK_MS))
                    self.db.commit()
                    return 200, {"code": code, "expires": t + WEEK_MS}
                if path == "/api/admin/classes" and method == "GET":
                    rows = self.db.execute("select c.code,c.name,c.created,c.expires,(select count(*) from members m where m.code=c.code)"
                                           " from classes c order by created desc").fetchall()
                    return 200, {"classes": [{"code": r[0], "name": r[1], "created": r[2], "expires": r[3], "members": r[4]} for r in rows]}
                if path == "/api/admin/board" and method == "GET":
                    code = (query.get("code") or [""])[0].upper()
                    c = self.db.execute("select code,name,expires from classes where code=?", (code,)).fetchone()
                    if not c:
                        return 404, {"error": "없는 수업 코드예요"}
                    rows = self.db.execute("select id,name,summary,joined,updated from members where code=? order by joined", (code,)).fetchall()
                    return 200, {"class": {"code": c[0], "name": c[1], "expires": c[2]}, "now": t,
                                 "members": [{"id": r[0], "name": r[1], "summary": json.loads(r[2] or "{}"), "joined": r[3], "updated": r[4]} for r in rows]}
                if path == "/api/admin/member" and method == "DELETE":
                    self.db.execute("delete from members where id=?", ((query.get("id") or [""])[0],))
                    self.db.commit()
                    return 200, {"ok": True}
                if path == "/api/admin/class" and method == "DELETE":
                    code = (query.get("code") or [""])[0].upper()
                    self.db.execute("delete from members where code=?", (code,))
                    self.db.execute("delete from classes where code=?", (code,))
                    self.db.commit()
                    return 200, {"ok": True}
                return 404, {"error": "없는 주소예요"}
            if path == "/api/join" and method == "POST":
                code = _s(body.get("code"), 12).upper().replace(" ", "")
                name = _s(body.get("name"), 20)
                if not name:
                    return 400, {"error": "보일 이름을 적어 주세요"}
                if not self.db.execute("select 1 from classes where code=? and expires>=?", (code, t)).fetchone():
                    return 404, {"error": "수업 코드가 맞지 않거나 끝난 수업이에요"}
                if self.db.execute("select count(*) from members where code=?", (code,)).fetchone()[0] >= 60:
                    return 409, {"error": "이 수업은 자리가 다 찼어요"}
                mid, key = secrets.token_hex(8), secrets.token_urlsafe(24)
                self.db.execute("insert into members(id,code,name,key_hash,summary,joined,updated) values(?,?,?,?,?,?,?)",
                                (mid, code, name, key_hash(key), "{}", t, t))
                self.db.commit()
                return 200, {"member": mid, "key": key, "code": code}
            if path == "/api/summary" and method == "PUT":
                m = self.member_by_key(auth)
                if not m:
                    return 401, {"error": "쓰기 키가 맞지 않아요(나갔거나 7일이 지났을 수 있어요)"}
                last = self.db.execute("select updated, summary from members where id=?", (m[0],)).fetchone()
                if last and last[1] != "{}" and t - last[0] < MIN_PUT_GAP_MS:
                    return 429, {"error": "너무 자주 보냈어요"}
                clean = sanitize_summary(body.get("summary"))
                name = _s(body.get("name"), 20) or m[2]
                self.db.execute("update members set summary=?, name=?, updated=? where id=?",
                                (json.dumps(clean, ensure_ascii=False), name, t, m[0]))
                self.db.commit()
                return 200, {"ok": True}
            if path == "/api/me" and method == "DELETE":
                m = self.member_by_key(auth)
                if not m:
                    return 401, {"error": "쓰기 키가 맞지 않아요"}
                self.db.execute("delete from members where id=?", (m[0],))
                self.db.commit()
                return 200, {"ok": True, "deleted": True}
            return 404, {"error": "없는 주소예요"}


def make_handler(hub: Hub):
    board = os.path.join(HERE, "board.html")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, obj=None, html=None):
            body = html if html is not None else json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8" if html is not None else "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _go(self, method):
            u = urlparse(self.path)
            if method == "GET" and u.path in ("/", "/board", "/index.html"):
                return self._send(200, html=open(board, "rb").read())
            if method == "GET" and u.path in ("/office", "/office.html"):
                return self._send(200, html=open(os.path.join(HERE, "office.html"), "rb").read())
            if method == "GET" and u.path == "/office.png":
                img = os.path.join(HERE, "..", "web", "themes", "pixel", "office.png")
                self.send_response(200); self.send_header("Content-Type", "image/png"); self.end_headers()
                self.wfile.write(open(img, "rb").read()); return
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "너무 커요"})
            body = {}
            if n:
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except Exception:
                    return self._send(400, {"error": "형식이 이상해요"})
            st, res = hub.handle(method, u.path, parse_qs(u.query), self.headers.get("Authorization") or "", body if isinstance(body, dict) else {})
            self._send(st, res)

        def do_GET(self): self._go("GET")
        def do_POST(self): self._go("POST")
        def do_PUT(self): self._go("PUT")
        def do_DELETE(self): self._go("DELETE")
    return H


def serve(port=8790, db=":memory:", admin_key="", host="127.0.0.1"):
    hub = Hub(db, admin_key)
    srv = ThreadingHTTPServer((host, port), make_handler(hub))
    return srv, hub


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.expanduser("~/.aside-office/hub.db"))
    a = ap.parse_args()
    key = os.environ.get("CLASSBOARD_ADMIN_KEY", "")
    if not key:
        raise SystemExit("CLASSBOARD_ADMIN_KEY 환경변수에 관리자 키를 넣어 주세요")
    os.makedirs(os.path.dirname(os.path.abspath(a.db)), exist_ok=True)
    srv, _ = serve(a.port, a.db, key, a.host)
    print(f"수업 보드 허브: http://{a.host}:{a.port}/")
    srv.serve_forever()

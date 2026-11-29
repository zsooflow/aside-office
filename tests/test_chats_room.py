"""프로젝트 없이 쓰는 채팅 = 가상 방 '_chats' 시험 (가짜 Aside 데이터, 인터넷·실제 Aside 없이). 사용: python tests/test_chats_room.py"""
import json, os, sqlite3, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = tempfile.mkdtemp()
A = os.path.join(tmp, "aside")
os.makedirs(os.path.join(A, "sessions"))
db = sqlite3.connect(os.path.join(A, "state.db"))
db.executescript((ROOT / "tests" / "aside_schema.sql").read_text())
now = int(time.time())
USER, ROUTINE = '{"type":"user","source":"tasks-page"}', '{"type":"routine","title":"매일 점검"}'
rows = [("C1", None, None, "상세페이지 문구", USER), ("K1", None, "C1", "[디자인팀] 배너 만들기", None),
        ("R1", None, None, "루틴 점검", ROUTINE), ("RK1", None, "R1", "루틴 하위", None)]
for sid, pid, par, title, trig in rows:
    db.execute("insert into sessions(id,project_id,parent_id,title,status,cwd,created_at,updated_at,trigger) values(?,?,?,?,?,?,?,?,?)",
               (sid + "XXXXXX", pid, par and par + "XXXXXX", title, "idle", "/tmp", now - 60, now - 30, trig))
    d = os.path.join(A, "sessions", f"2026-01-01_{sid}XXXXXX"); os.makedirs(d)
    with open(os.path.join(d, "messages.jsonl"), "w") as f:
        for role, txt in (("user", "문구 3줄 써 줘 " + sid), ("assistant", "네, 이렇게 써 봤어요. 오늘 저녁 5분이면 충분해요 " + sid)):
            f.write(json.dumps({"role": role, "timestamp": (now - 50) * 1000, "content": [{"type": "text", "text": txt}]}, ensure_ascii=False, separators=(",", ":")) + "\n")
db.commit(); db.close()

os.environ.update({"ASIDE_USER_DIR": A, "OFFICE_CLASSBOARD": "0", "OFFICE_CLASSBOARD_STORE": os.path.join(tmp, "cb", "c.json"),
                   "OFFICE_TOKEN_FILE": os.path.join(tmp, "none")})
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
server.CFG["rooms"], server.CFG["exclude_rooms"] = [], ["personal"]

checks = []
def ok(name, cond):
    checks.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name)

st = server.build_state()
room = next((r for r in st["rooms"] if r["id"] == "_chats"), None)
ok("프로젝트 없어도 가상 방 하나", room and room["name"] == "내 채팅(프로젝트 없음)")
ids = {a["id"] for a in (room or {}).get("agents", [])}
ok("팀장(채팅)·팀원(하위 작업) 보임", "C1XXXXXX" in ids and "K1XXXXXX" in ids)
ok("루틴 채팅·루틴 하위 작업은 빠짐", "R1XXXXXX" not in ids and "RK1XXXXXX" not in ids)
ok("방 목록(projects)에도 가상 방", any(p["id"] == "_chats" for p in st["projects"]))
h = server.session_history("C1XXXXXX")
ok("대화 불러오기", h and len(h["items"]) == 2 and h["status"] == "idle")
ok("루틴 채팅 대화는 못 봄", server.session_history("R1XXXXXX") is None)
rh = server.room_history("_chats", int(time.time() * 1000))
ok("방 전체 대화", rh and len(rh["items"]) >= 4 and all("R1" not in x.get("text", "") for x in rh["items"]))
sr = server.search_room("_chats", "저녁")
ok("검색", sr and sr.get("hits") and all("R1" not in json.dumps(x, ensure_ascii=False) for x in sr["hits"]))
ok("오늘 끝낸 수(루틴 빼고)", server.done_today("_chats") == 2)
server._STATE["t"] = 0
summ = server.cb_summary([{"id": "_chats", "vis": "teacher", "titles": False, "look": True}], False)
ok("수업 보드 요약에 가상 방", summ["rooms"] and summ["rooms"][0]["staff"] == 2 and summ["rooms"][0]["name"] == "내 채팅(프로젝트 없음)")
ok("원격 지시 허용 방으로 고를 수 있음", server._room_ok("_chats") == "내 채팅(프로젝트 없음)")

# 보내기: 가상 방에 새 채팅 → 프로젝트 없이(projectId None), 기존 채팅 → 그 채팅으로
made, sent = [], []
class FakeDC:
    def create_session(self, pid):
        made.append(pid); return "NEWCHAT01"
server.daemon_client = lambda: FakeDC()
server.send_to_session = lambda sid, mode, text: (sent.append((sid, mode)) or (True, ""))
code, res = server.compose_send({"room": "_chats", "target": "new", "text": "안녕"}, True)
ok("새 채팅은 프로젝트 없이 만들기", code == 200 and made == [None] and res["sessionId"] == "NEWCHAT01")
code, res = server.compose_send({"room": "_chats", "target": "C1XXXXXX", "text": "이어서"}, True)
ok("기존 채팅으로 이어 보내기", code == 200 and sent[-1] == ("C1XXXXXX", "resume"))
try:
    server.compose_send({"room": "_chats", "target": "R1XXXXXX", "text": "x"}, True); bad = False
except server.BadInput:
    bad = True
ok("루틴 채팅으로는 못 보냄", bad)
class FailDC:
    def create_session(self, pid):
        raise server.aside_daemon.DaemonError("daemon 없음")
server.daemon_client = lambda: FailDC()
fb = []
server.fallback_exec = lambda text, why, chats=False: (fb.append(chats) or (200, {"ok": True, "message": "예비"}))
code, res = server.compose_send({"room": "_chats", "target": "new", "text": "안녕"}, True)
ok("daemon 안 되면 exec 예비(프로젝트 없음)", code == 200 and fb == [True])

server.CFG["exclude_rooms"] = ["personal", "_chats"]
server._STATE["t"] = 0
st2 = server.build_state()
ok("숨김(exclude_rooms) 규칙 따름", not any(r["id"] == "_chats" for r in st2["rooms"]) and server.session_history("C1XXXXXX") is None)

bad = [n for n, c in checks if not c]
print(f"\n{len(checks) - len(bad)}/{len(checks)} 통과")
sys.exit(1 if bad else 0)

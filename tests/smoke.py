"""설치된 Aside Office가 제대로 도는지 확인 (맥·윈도우 공통). 사용: python tests/smoke.py [port]"""
import json, sys, time, urllib.request, urllib.error
from pathlib import Path
port = int(sys.argv[1]) if len(sys.argv) > 1 else 8686
B = f"http://127.0.0.1:{port}"
code = (Path.home() / ".aside-office" / "token").read_text(encoding="utf-8").strip()
def req(path, headers=None, data=None):
    r = urllib.request.Request(B + path, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=10) as res:
            return res.status, res.read(), res.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers
for i in range(40):
    try:
        if req("/api/health")[0] == 200: break
    except Exception: pass
    time.sleep(1)
else:
    sys.exit("서버가 안 떠요")
REMOTE = {"X-Forwarded-For": "100.64.0.9", "Host": "pc.example.ts.net"}
checks = []
def ok(name, cond): checks.append((name, cond)); print(("PASS " if cond else "FAIL ") + name)
s, b, _ = req("/api/state"); st = json.loads(b) if s == 200 else {}
ok("이 컴퓨터에서 /api/state 200", s == 200)
room = (st.get("rooms") or [{}])[0]
ok("예시 방·직원이 보임", room.get("name") == "달빛랩 예시" and len(room.get("agents", [])) >= 3)
ok("[팀명] 규칙으로 팀 묶임", any(a.get("tag") == "영상팀" for a in room.get("agents", [])))
ok("밖(Tailscale)에서 코드 없이 /api/state 막힘 401", req("/api/state", REMOTE)[0] == 401)
s, b, _ = req("/", REMOTE); ok("밖에서 첫 화면은 접속 코드 화면", s == 401 and "접속 코드".encode() in b)
ok("홈 화면 manifest 200", req("/manifest.json", REMOTE)[0] == 200)
ok("아이콘 200", req("/icons/icon-192.png", REMOTE)[0] == 200)
ok("틀린 코드 거절", req("/api/login", {**REMOTE, "Content-Type": "application/json"}, json.dumps({"code": "wrong"}).encode())[0] == 401)
s, _, h = req("/api/login", {**REMOTE, "Content-Type": "application/json", "X-Forwarded-Proto": "https"}, json.dumps({"code": code}).encode())
ck = (h.get("Set-Cookie") or "").split(";")[0]
ok("맞는 코드 로그인 + 쿠키", s == 200 and ck.startswith("office_key="))
ok("쿠키로 /api/state 200", req("/api/state", {**REMOTE, "Cookie": ck})[0] == 200)
ok("테마 목록 200", req("/themes/list.json")[0] == 200)
ag = (room.get("agents") or [{}])[0].get("id", "")
s, b, _ = req(f"/api/history?id={ag}&limit=10"); ok("대화 불러오기 200", s == 200 and "items" in json.loads(b or b"{}"))
s, b, _ = req(f"/api/search?room={room.get('id','')}&q=%EC%98%81%EC%83%81"); ok("방 대화 검색 200", s == 200 and "hits" in json.loads(b or b"{}"))
ok("밖에서 코드 없이 대화 불러오기 막힘 401", req(f"/api/history?id={ag}", REMOTE)[0] == 401)
ok("밖에서 코드 없이 검색 막힘 401", req("/api/search?room=x&q=a", REMOTE)[0] == 401)
# 지시 보내기 API: 실제 전송은 안 해요 (401·400·409에서 멈추는 경우만 시험)
J = {"Content-Type": "application/json"}
post = lambda body, h=None: req("/api/compose", {**J, **(h or {})}, json.dumps(body).encode())[0]
ok("보내기: 밖에서 코드 없이 401", post({"room": room.get("id"), "target": "new", "text": "x"}, REMOTE) == 401)
ok("보내기: 빈 내용 400", post({"room": room.get("id"), "target": "new", "text": ""}) == 400)
ok("보내기: 없는 방 400", post({"room": "no-such-room", "target": "new", "text": "x"}) == 400)
ok("보내기: 잘못된 방식 400", post({"room": room.get("id"), "target": "new", "text": "x", "mode": "boom"}) == 400)
ok("보내기: 없는 채팅 400", post({"room": room.get("id"), "target": "NOPE000000", "text": "x"}) == 400)
ok("보내기: 너무 긴 글 400", post({"room": room.get("id"), "target": "new", "text": "가" * 5000}) == 400)
ok("보내기: JSON 아님 400", req("/api/compose", J, b"not json")[0] == 400)
ok("보내기: 밖에서는 확인 단계 409 (보내지 않음)", post({"room": room.get("id"), "target": "new", "text": "x"}, {**REMOTE, "Cookie": ck}) == 409)
ok("보내기(직원): 밖에서 코드 없이 401", req("/api/send", {**J, **REMOTE}, b'{"id":"abcdef","mode":"queue","text":"x"}')[0] == 401)
ok("보내기(직원): 잘못된 입력 400", req("/api/send", J, b'{"id":"!","mode":"queue","text":"x"}')[0] == 400)
bad = [n for n, c in checks if not c]
print(f"\n{len(checks) - len(bad)}/{len(checks)} 통과")
sys.exit(1 if bad else 0)

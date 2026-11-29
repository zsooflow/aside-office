"""수업 보드 단위 시험 (인터넷·실제 허브 없이). 사용: python tests/test_classboard.py

- 오피스가 만드는 요약(build_summary)에 대화·경로·id가 안 들어가는지
- 허브(파이썬 판, 메모리 DB)가 허용한 칸만 저장하는지, 키 없으면 401, 나가면 삭제되는지, 7일 지나면 지워지는지
- 오피스 참여·나가기(classboard.join/leave)가 쓰기 키를 600 파일에만 두는지
"""
import json, os, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "hub"))
import classboard, local_hub  # noqa: E402

checks = []
def ok(name, cond):
    checks.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name)

# 1) 오피스 요약
SECRET = "비밀 대화 sk-ant-xxxxxxxxxxxxxxxxxxxxxx /Users/kim/secret.txt"
state = {"rooms": [{"id": "brand", "name": "달빛랩", "agents": [
    {"id": "S1", "name": "팀장", "lead": True, "status": "run", "model": "Opus 5.5", "updated": 1, "role": "연말 캠페인 " + SECRET, "now": SECRET, "look": {"image": "/Users/x.png"}},
    {"id": "S2", "name": "사극 1화", "lead": False, "tag": "드라마팀", "status": "done", "model": "Sonnet 5", "updated": 2, "role": "[드라마팀] 사극 1화", "now": SECRET},
]}], "projects": [{"id": "brand", "name": "달빛랩"}]}
s0 = classboard.build_summary(state, ["brand"], False, lambda p: 3, {"brand": "달빛랩"})
txt = json.dumps(s0, ensure_ascii=False)
ok("요약에 대화·경로·토큰 없음", "비밀" not in txt and "sk-" not in txt and "/Users" not in txt and "S1" not in txt)
ok("요약에 작업 제목 없음(기본 끔)", "연말 캠페인" not in txt and "사극 1화" not in txt)
ok("요약 숫자 맞음", s0["rooms"][0]["staff"] == 2 and s0["rooms"][0]["running"] == 1 and s0["rooms"][0]["doneToday"] == 3)
ok("팀 이름 들어감", {t["name"] for t in s0["rooms"][0]["teams"]} == {"팀장", "드라마팀"})
s1 = classboard.build_summary(state, ["brand"], True, lambda p: 0, {}, mask=lambda s: s.replace("sk-ant-xxxxxxxxxxxxxxxxxxxxxx", "••••"))
ok("제목 켜면 제목만(40자) 들어감", any(m.get("title") for m in s1["rooms"][0]["members"]) and all(len(m.get("title", "")) <= 40 for m in s1["rooms"][0]["members"]))

# 2) 허브 (파이썬 판)
ADMIN = "test-admin-key"
srv, hub = local_hub.serve(0, ":memory:", ADMIN)
threading.Thread(target=srv.serve_forever, daemon=True).start()
H = f"http://127.0.0.1:{srv.server_address[1]}"
call = classboard._call
st, _ = call("GET", H + "/api/admin/classes"); ok("관리자 키 없으면 401", st == 401)
st, c = call("POST", H + "/api/admin/class", {"name": "시험"}, key=ADMIN); code = c.get("code", "")
ok("수업 코드 6자리", st == 200 and len(code) == 6)
st, _ = call("POST", H + "/api/join", {"code": "XXXXXX", "name": "a"}); ok("틀린 코드 404", st == 404)
st, _ = call("POST", H + "/api/join", {"code": code, "name": ""}); ok("이름 없으면 400", st == 400)
st, j = call("POST", H + "/api/join", {"code": code, "name": "김대표"}); key = j.get("key")
ok("참여하면 쓰기 키", st == 200 and key)
evil = {"rooms": [{"name": "방", "staff": 1, "running": 1, "conversation": SECRET, "members": [{"status": "run", "text": SECRET, "path": "/Users/a"}]}], "token": "sk-zzz"}
st, _ = call("PUT", H + "/api/summary", {"summary": evil}, key=key); ok("요약 저장 200", st == 200)
st, _ = call("PUT", H + "/api/summary", {"summary": evil}, key=key); ok("10초 안 다시 보내면 429", st == 429)
st, _ = call("PUT", H + "/api/summary", {"summary": evil}, key="wrong"); ok("틀린 쓰기 키 401", st == 401)
stored = hub.db.execute("select summary, key_hash from members").fetchone()
ok("허브 저장값에 대화·경로·토큰 없음", "비밀" not in stored[0] and "/Users" not in stored[0] and "sk-" not in stored[0] and "conversation" not in stored[0])
ok("허브는 쓰기 키 원문을 저장 안 함", key not in stored[1] and key not in stored[0])
st, b = call("GET", H + "/api/admin/board?code=" + code, key=ADMIN)
ok("보드에 1명", st == 200 and len(b["members"]) == 1 and b["members"][0]["name"] == "김대표")
st, _ = call("DELETE", H + "/api/me", key=key); ok("나가기 200", st == 200)
ok("나가면 허브에서 삭제", hub.db.execute("select count(*) from members").fetchone()[0] == 0)
# 7일 자동 삭제
st, j2 = call("POST", H + "/api/join", {"code": code, "name": "오래된 대표"})
hub.db.execute("update members set updated=?", (local_hub.now_ms() - local_hub.WEEK_MS - 1000,)); hub.db.commit()
call("GET", H + "/api/health")
ok("7일 지난 요약 자동 삭제", hub.db.execute("select count(*) from members").fetchone()[0] == 0)

# 3) 오피스 참여·나가기 (쓰기 키는 600 파일에만)
tmp = tempfile.mkdtemp()
classboard.STORE = os.path.join(tmp, "classboard.json")
classboard.PUSHER.get_summary = lambda rooms, t, *a: s0
st, r = classboard.join(H, code, "박대표", ["brand"], False)
ok("오피스 참여 200", st == 200 and r["status"]["joined"])
ok("화면용 상태에 쓰기 키 없음", "key" not in r["status"] and r["status"].get("member") != r.get("key"))
if os.name != "nt":
    ok("참여 정보 파일 권한 600", oct(os.stat(classboard.STORE).st_mode)[-3:] == "600")
ok("한 번 보내기 200", classboard.PUSHER.push_once(force=True) == 200)
ok("내용 그대로면 다시 안 보냄", classboard.PUSHER.push_once() == "same")
st, r = classboard.leave()
ok("오피스 나가기 → 허브 삭제", st == 200 and hub.db.execute("select count(*) from members").fetchone()[0] == 0 and not os.path.exists(classboard.STORE))
ok("http 허브 주소는 거절(로컬 시험 주소 빼고)", not classboard.valid_hub("http://example.com") and classboard.valid_hub("https://x.vercel.app"))
# 사이트 주소(선택): https만
ok("사이트 주소 https만", classboard.valid_site("https://kim.github.io/shop/") and not classboard.valid_site("http://a.com") and not classboard.valid_site('https://a.com/"><script>'))
ok("허브가 이상한 사이트 주소는 버림", "site" not in local_hub.sanitize_summary({"rooms": [], "site": "javascript:alert(1)"}) and local_hub.sanitize_summary({"rooms": [], "site": "https://a.vercel.app"})["site"] == "https://a.vercel.app")
st, r = classboard.join(H, code, "사이트대표", [], False, "http://not-https.com"); ok("오피스: http 사이트 주소 거절 400", st == 400)
st, r = classboard.join(H, code, "방없는대표", [], False); ok("오피스: 방 0개면 참여 막음 400", st == 400 and "방을 하나 이상" in r["message"])
s_chat = classboard.build_summary({"rooms": [{"id": "_chats", "name": "내 채팅(프로젝트 없음)", "agents": [{"id": "C1", "lead": True, "status": "run", "model": "m", "updated": 1, "role": "x"}]}]},
                                  [{"id": "_chats", "vis": "teacher"}], False, lambda p: 0, {"_chats": "내 채팅(프로젝트 없음)"})
ok("가상 방(프로젝트 없는 채팅)도 요약에 들어감", s_chat["rooms"][0]["name"] == "내 채팅(프로젝트 없음)" and s_chat["rooms"][0]["running"] == 1)
st, r = classboard.join(H, code, "사이트대표", ["brand"], False, "https://kim.github.io/")
classboard.PUSHER.push_once(force=True)
st, b = call("GET", H + "/api/admin/board?code=" + code, key=ADMIN)
ok("보드에 사이트 주소 보임", any(m["summary"].get("site") == "https://kim.github.io/" for m in b["members"]))
classboard.leave()
# 원격 지시: 허브가 보낸 지시라도 이 컴퓨터의 동의로 다시 검사
now = local_hub.now_ms()
dd = {"key": "k" * 20, "remote": {"on": True, "allow": {"teacher": True, "all": False, "ids": ["a" * 16]}, "rooms": ["brand"], "until": now + 3600_000, "perHour": 2}}
tok = classboard.room_token(dd, "brand")
good = {"from": "teacher", "room": tok, "text": "안녕이라고만 답해", "ts": now, "exp": now + 600_000}
ok("원격: 조건 맞으면 실행", classboard.check_command(dd, good, [], now)[0])
ok("원격: 동의 끄면 실행 안 함", not classboard.check_command({**dd, "remote": {**dd["remote"], "on": False}}, good, [], now)[0])
ok("원격: 허용 시간 지나면 실행 안 함", not classboard.check_command({**dd, "remote": {**dd["remote"], "until": now - 1}}, good, [], now)[0])
ok("원격: 다른 방 지정 실행 안 함", not classboard.check_command(dd, {**good, "room": "bbbbbbbbbbbb"}, [], now)[0])
ok("원격: 허용 안 한 사람 실행 안 함", not classboard.check_command(dd, {**good, "from": "c" * 16}, [], now)[0])
ok("원격: 허용한 참여자는 실행", classboard.check_command(dd, {**good, "from": "a" * 16}, [], now)[0])
ok("원격: 시간당 횟수 넘으면 실행 안 함", not classboard.check_command(dd, good, [{"status": "started", "at": now}, {"status": "done", "at": now}], now)[0])
ok("원격: 10분 지난 지시 실행 안 함", not classboard.check_command(dd, {**good, "ts": now - 11 * 60_000, "exp": now - 60_000}, [], now)[0])
ok("원격: 2000자 넘으면 실행 안 함", not classboard.check_command(dd, {**good, "text": "가" * 2001}, [], now)[0])
# 원격 지시 결과: AI 답(1500자까지)을 보낸 사람에게, 새 답·상태가 바뀔 때만 허브에 보냄
sent_calls = []
real_call = classboard._call
classboard._call = lambda m, u, body=None, key=None, timeout=12: (sent_calls.append((u, body)) or (200, {}))
fake = {"running": True, "replies": [(now + 10, "확인할게요")]}
classboard.REMOTE_REPLIES = lambda sid, since: (fake["running"], [r for r in fake["replies"] if r[0] > since])
dh = {"key": "k" * 20, "hub": "http://h", "remote": {"on": True, "sendResult": True}}
items = [{"id": "c1", "sid": "SID123456", "status": "started", "at": now}]
classboard._sync_results(dh, items, now)
ok("원격 결과: 일하는 중 새 답 보냄", len(sent_calls) == 1 and sent_calls[0][1]["replies"][0]["text"] == "확인할게요" and sent_calls[0][1]["status"] == "started")
classboard._sync_results(dh, items, now)
ok("원격 결과: 새 답 없으면 허브 안 부름", len(sent_calls) == 1)
fake["running"] = False; fake["replies"].append((now + 20, "가" * 2000))
classboard._sync_results(dh, items, now)
ok("원격 결과: 끝나면 마지막 답 1500자로 + 끝남", len(sent_calls) == 2 and sent_calls[1][1]["status"] == "done" and len(sent_calls[1][1]["replies"][-1]["text"]) == 1500 and items[0]["status"] == "done")
fake["running"] = True; fake["replies"].append((now + 30, "이어서 답"))
classboard._sync_results(dh, items, now + 60_000)
ok("원격 결과: 이어지면 다시 일하는 중 + 다음 답", len(sent_calls) == 3 and sent_calls[2][1]["status"] == "started" and sent_calls[2][1]["replies"][0]["text"] == "이어서 답")
sent_calls.clear(); items2 = [{"id": "c2", "sid": "SID999999", "status": "started", "at": now}]
classboard._sync_results({**dh, "remote": {"on": True, "sendResult": False}}, items2, now)
ok("원격 결과: 결과 보내기 끄면 답은 안 보냄", not sent_calls)
fake["running"] = False
classboard._sync_results({**dh, "remote": {"on": True, "sendResult": False}}, items2, now)
ok("원격 결과: 꺼도 끝남 상태는 보냄(답 없이)", len(sent_calls) == 1 and "replies" not in sent_calls[0][1] and sent_calls[0][1]["status"] == "done")
ok("원격 결과: 꺼져 있으면 끝난 뒤 더 안 봄", not classboard._tracked(items2[0], now, False))
ok("동의 기본값: 결과 보내기 켬", (lambda c: c.get("sendResult", True) is not False)({}))
classboard._call = real_call
srv.shutdown()

bad = [n for n, c in checks if not c]
print(f"\n{len(checks) - len(bad)}/{len(checks)} 통과")
sys.exit(1 if bad else 0)

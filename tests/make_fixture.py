"""가짜 Aside 기록 만들기 (개인정보 없음). 진짜 Aside 데스크톱 앱의 state.db 스키마(tests/aside_schema.sql)를 그대로 씀.
주의: 빈 시험용 컴퓨터(CI) 전용. state.db가 이미 있으면 멈춤.
사용: python tests/make_fixture.py   → ~/.aside/u/0/state.db, ~/.aside/u/0/sessions/<날짜>_<id>/messages.jsonl
"""
import json, os, sqlite3, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
U = Path.home() / ".aside" / "u" / "0"
(U / "sessions").mkdir(parents=True, exist_ok=True)
db = U / "state.db"
if db.exists():
    # 진짜 Aside 기록을 지우지 않도록: 이미 있으면 무조건 멈춘다 (CI의 새 컴퓨터에서만 쓰는 스크립트).
    raise SystemExit("이 컴퓨터에 이미 Aside 기록(state.db)이 있어요. 진짜 기록을 지키려고 아무것도 하지 않고 멈춥니다. 이 스크립트는 GitHub Actions 같은 빈 시험용 컴퓨터에서만 쓰세요.")
c = sqlite3.connect(db)
c.executescript((HERE / "aside_schema.sql").read_text(encoding="utf-8"))
now = int(time.time())
c.execute("insert into projects(id,name,workspace_path) values(?,?,?)", ("demo-brand", "달빛랩 예시", str(U)))
model = json.dumps({"provider": "claude-code", "modelId": "claude-opus-5-5"})
rows = [
    ("leadAAAA01", None, "크리스마스 영상 기획", "running"),
    ("kidBBBB001", "leadAAAA01", "[영상팀] 밈 영상 1편", "running"),
    ("kidCCCC001", "leadAAAA01", "블로그 글 초안", "idle"),
]
for sid, parent, title, status in rows:
    c.execute("insert into sessions(id,project_id,parent_id,title,status,model,cwd,created_at,updated_at) values(?,?,?,?,?,?,?,?,?)",
              (sid, "demo-brand", parent, title, status, model, str(U), now - 600, now - 30))
    d = U / "sessions" / f"2026-11-29_{sid}"
    d.mkdir(exist_ok=True)
    ms = int(time.time() * 1000)
    with open(d / "messages.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"role": "user", "content": [{"type": "text", "text": f"{title} 해 줘"}], "timestamp": ms - 5000}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"role": "assistant", "content": [{"type": "text", "text": f"{title} 작업을 시작했어요. 장면부터 정리할게요."}], "timestamp": ms - 1000}, ensure_ascii=False) + "\n")
c.commit()
print("fixture ok:", db)

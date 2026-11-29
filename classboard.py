"""수업 보드 공유 (대표님 오피스 → 지수님 수업 보드 허브).

- 30초마다 '요약만' 허브로 보내요: 방 이름, 팀 이름, 직원 수, 직원별 상태(일하는 중/끝남/쉬는 중)·모델·마지막 시각,
  오늘 끝낸 작업 수. 작업 제목은 '제목도 보이기'를 켰을 때만.
- 대화 내용·파일 경로·토큰·작업 id는 보내지 않아요. 보내기 전에 build_summary가 이 칸들만 골라 담아요(허브도 한 번 더 걸러요).
- 내용이 그대로면 2분에 한 번만 보내요(무료 한도 보호).
- 참여 정보(쓰기 키 포함)는 이 컴퓨터의 ~/.aside-office/classboard.json 에만 저장해요(다른 사람은 못 읽게 600).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

STORE = os.environ.get("OFFICE_CLASSBOARD_STORE") or os.path.join(os.path.expanduser("~"), ".aside-office", "classboard.json")
PUSH_EVERY = 30
HEARTBEAT = 120
DEFAULT_HUB = "https://aside-classboard.vercel.app"
_lock = threading.Lock()


def load() -> dict:
    try:
        with open(STORE, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save(d: dict):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STORE)
    try:
        os.chmod(STORE, 0o600)
    except Exception:
        pass


def public(d: dict | None = None) -> dict:
    """화면에 보여줄 상태 (쓰기 키는 빼고)."""
    d = d if d is not None else load()
    return {k: d.get(k) for k in ("enabled", "hub", "code", "name", "rooms", "showTitles", "site", "lastSent", "lastError", "joinedAt", "lookSig", "lookAt", "lookError", "member")} | {
        "roomVis": {x["id"]: x["vis"] for x in room_specs(d)}, "roomTitles": {x["id"]: x["titles"] for x in room_specs(d)},
        "roomLook": {x["id"]: x["look"] for x in room_specs(d)}, "roomName": d.get("roomName") or {}, "receiveMsgs": d.get("receiveMsgs", True) is not False,
        "showLook": d.get("showLook", True) is not False,
        "joined": bool(d.get("key")), "defaultHub": DEFAULT_HUB}


def valid_hub(url: str) -> bool:
    url = (url or "").strip().rstrip("/")
    return url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")


import re as _re
_SITE_RE = _re.compile(r"^https://[A-Za-z0-9.-]+(:\d+)?(/[^\s\"'<>\\]*)?$")


def valid_site(url: str) -> bool:
    """내 사이트 주소(선택): https만, 200자까지."""
    return isinstance(url, str) and len(url) <= 200 and bool(_SITE_RE.match(url))


def with_site(summ: dict, site) -> dict:
    if site and valid_site(site):
        summ = dict(summ, site=site)
    return summ


def _call(method, url, body=None, key=None, timeout=12):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": f"허브에 닿지 못했어요: {e}"}


def av_id(path) -> str:
    """명찰 그림 이름표: 그림 경로를 해시한 10글자 (경로 자체는 안 보내요)."""
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:10]


def build_summary(state: dict, rooms: list, show_titles: bool, done_today, project_names: dict, mask=lambda s: s, show_look: bool = False) -> dict:
    """state(/api/state 내용)에서 허용한 칸만 골라 담아요."""
    out = []
    by_id = {r["id"]: r for r in state.get("rooms", [])}
    for spec in (rooms or [])[:8]:
        if not isinstance(spec, dict):
            spec = {"id": spec, "vis": "teacher", "titles": show_titles, "look": show_look}
        pid, vis = spec.get("id"), ("class" if spec.get("vis") == "class" else "teacher")
        room_titles, room_look = bool(spec.get("titles")), bool(spec.get("look"))
        r = by_id.get(pid)
        agents = (r or {}).get("agents", [])
        teams = {}
        members = []
        for a in agents[:24]:
            team = "" if a.get("lead") else (a.get("tag") or "팀 미지정")
            t = teams.setdefault(team or "팀장", {"name": team or "팀장", "staff": 0, "running": 0})
            t["staff"] += 1
            st = {"run": "run", "done": "done"}.get(a.get("status"), "idle")
            if st == "run":
                t["running"] += 1
            m = {"status": st, "model": str(a.get("model") or "")[:24], "last": int(a.get("updated") or 0),
                 "team": team[:20], "lead": bool(a.get("lead"))}
            img = ((a.get("look") or {}).get("image") or "")
            if room_look and img:
                m["av"] = av_id(img)
            if room_titles and a.get("role"):
                m["title"] = mask(str(a["role"]))[:40]
            members.append(m)
        cnt = lambda s: sum(1 for a in agents if a.get("status") == s)
        out.append({"name": (str(spec.get("name") or "").strip()[:20] or (r or {}).get("name") or project_names.get(pid) or pid)[:40], "vis": vis, "staff": len(agents),
                    "running": cnt("run"), "done": cnt("done"), "idle": cnt("idle"),
                    "doneToday": int(done_today(pid) or 0), "teams": list(teams.values())[:12], "members": members})
    return {"v": 1, "rooms": out}


VIS = ("off", "teacher", "class")


def room_specs(d: dict) -> list:
    """방별 공개 범위: off(안 보임) / teacher(강사만) / class(수업 모두에게). 제목·꾸미기도 방별로."""
    rv = d.get("roomVis")
    if not isinstance(rv, dict):
        rv = {pid: "teacher" for pid in (d.get("rooms") or [])}
    gt, gl = bool(d.get("showTitles")), d.get("showLook", True) is not False
    rt, rl, rn = d.get("roomTitles") or {}, d.get("roomLook") or {}, d.get("roomName") or {}
    return [{"id": pid, "vis": v, "titles": bool(rt.get(pid, gt)), "look": bool(rl.get(pid, gl)), "name": rn.get(pid, "")}
            for pid, v in list(rv.items())[:8] if v in ("teacher", "class")]


def join(hub: str, code: str, name: str, rooms: list, show_titles: bool, site: str = "", show_look: bool = True):
    hub = (hub or DEFAULT_HUB).strip().rstrip("/")
    site = (site or "").strip()
    if site and not valid_site(site):
        return 400, {"ok": False, "message": "내 사이트 주소는 https:// 로 시작하는 주소만 넣을 수 있어요"}
    if not valid_hub(hub):
        return 400, {"ok": False, "message": "허브 주소는 https:// 로 시작해야 해요"}
    if not (code or "").strip():
        return 400, {"ok": False, "message": "수업 코드를 적어 주세요"}
    if not (name or "").strip():
        return 400, {"ok": False, "message": "보일 이름을 적어 주세요"}
    if not [r for r in (rooms or []) if isinstance(r, str) and r]:
        return 400, {"ok": False, "message": "보여줄 방을 하나 이상 골라 주세요"}
    with _lock:
        old = load()
        if old.get("key"):
            _call("DELETE", old["hub"] + "/api/me", key=old["key"])
        st, res = _call("POST", hub + "/api/join", {"code": code.strip(), "name": name.strip()[:20]})
        if st != 200 or not res.get("key"):
            return (st or 502), {"ok": False, "message": res.get("error") or "참여하지 못했어요"}
        d = {"enabled": True, "hub": hub, "code": res.get("code"), "name": name.strip()[:20], "rooms": list(rooms or [])[:8],
             "showTitles": bool(show_titles), "site": site, "showLook": bool(show_look), "receiveMsgs": True,
             "roomVis": {p: "teacher" for p in list(rooms or [])[:8]}, "member": res.get("member"), "key": res["key"], "joinedAt": int(time.time() * 1000),
             "lastSent": None, "lastError": None, "lastHash": None}
        save(d)
    PUSHER.kick()
    return 200, {"ok": True, "message": "수업 보드에 참여했어요. 30초 안에 지수님 보드에 보여요.", "status": public(d)}


def update(changes: dict):
    with _lock:
        d = load()
        if not d.get("key"):
            return 400, {"ok": False, "message": "아직 참여하지 않았어요"}
        if "rooms" in changes:
            d["rooms"] = [str(x) for x in (changes.get("rooms") or [])][:8]
            if isinstance(d.get("roomVis"), dict) and "roomVis" not in changes:   # 옛 방식(방 목록)으로 바꾸면 공개 범위도 맞춰요
                old = d["roomVis"]
                d["roomVis"] = {p: (old.get(p) if old.get(p) in ("teacher", "class") else "teacher") for p in d["rooms"]}
        if "showTitles" in changes:
            d["showTitles"] = bool(changes["showTitles"])
        if "site" in changes:
            site = (changes.get("site") or "").strip()
            if site and not valid_site(site):
                return 400, {"ok": False, "message": "내 사이트 주소는 https:// 로 시작하는 주소만 넣을 수 있어요"}
            d["site"] = site
        if isinstance(changes.get("roomName"), dict):
            d["roomName"] = {str(p)[:64]: str(v).strip()[:20] for p, v in list(changes["roomName"].items())[:20] if str(v).strip()}
        for k in ("roomVis", "roomTitles", "roomLook"):
            if isinstance(changes.get(k), dict):
                v = {str(p)[:64]: x for p, x in list(changes[k].items())[:20]}
                if k == "roomVis":
                    v = {p: x for p, x in v.items() if x in VIS}
                    d["rooms"] = [p for p, x in v.items() if x != "off"][:8]
                else:
                    v = {p: bool(x) for p, x in v.items()}
                d[k] = v
        if "receiveMsgs" in changes:
            d["receiveMsgs"] = bool(changes["receiveMsgs"])
        if "showLook" in changes:
            d["showLook"] = bool(changes["showLook"])
            if not d["showLook"]:
                st, _ = _call("DELETE", d["hub"] + "/api/look", key=d["key"])
                d.update(lookSig=None, lookAt=None, lookError=None if st in (200, 404) else "허브의 꾸민 그림을 못 지웠어요(7일 뒤 자동 삭제)")
        if "enabled" in changes:
            d["enabled"] = bool(changes["enabled"])
        if (changes.get("name") or "").strip():
            d["name"] = changes["name"].strip()[:20]
        d["lastHash"] = None
        save(d)
    PUSHER.kick()
    return 200, {"ok": True, "message": "저장했어요" if d.get("enabled") else "공유를 껐어요. 다시 켜기 전까지 보내지 않아요.", "status": public(d)}


def leave():
    with _lock:
        d = load()
        msg = "나갔어요."
        if d.get("key"):
            st, res = _call("DELETE", d["hub"] + "/api/me", key=d["key"])
            msg = "나갔어요. 허브에 있던 내 요약도 지웠어요." if st == 200 else \
                  "이 컴퓨터에서는 나갔어요. 허브는 이미 지워졌거나 닿지 않았어요(7일 뒤 자동 삭제)."
        try:
            if d.get("key"):
                _call("DELETE", d["hub"] + "/api/remote/consent", key=d["key"])
        except Exception:
            pass
        for f in (STORE, _side("classboard_inbox.json"), _side("classboard_remote.json")):
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
    return 200, {"ok": True, "message": msg, "status": public({})}


LOOK_PER_DAY = 20
IMG_SIG = {"webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP", "png": lambda b: b[:4] == b"\x89PNG",
           "jpeg": lambda b: b[:3] == b"\xff\xd8\xff"}


def check_image(data_url, max_bytes):
    import base64, re
    m = re.fullmatch(r"data:image/(webp|png|jpeg);base64,([A-Za-z0-9+/=]+)", data_url or "")
    if not m:
        return False
    try:
        b = base64.b64decode(m.group(2), validate=True)
    except Exception:
        return False
    return 0 < len(b) <= max_bytes and IMG_SIG[m.group(1)](b)


def upload_look(payload: dict):
    """화면(브라우저)이 만든 '꾸민 사무실' 그림을 검사해서 허브로. 그림이 같으면(sig) 다시 안 올려요."""
    with _lock:
        d = load()
    if not d.get("key"):
        return 400, {"ok": False, "message": "아직 참여하지 않았어요"}
    if d.get("showLook", True) is False or not d.get("enabled"):
        return 200, {"ok": True, "skipped": "off"}
    sig = str(payload.get("sig") or "")[:64]
    now = int(time.time() * 1000)
    if sig and sig == d.get("lookSig") and d.get("lookAt") and now - d["lookAt"] < 3 * 24 * 3600 * 1000:
        return 200, {"ok": True, "skipped": "same"}
    bg = payload.get("bg")
    if bg and not check_image(bg, 260_000):
        return 400, {"ok": False, "message": "배경 그림 형식·크기가 맞지 않아요(webp·png·jpeg, 260KB 이하)"}
    avs = payload.get("avatars") or {}
    if not isinstance(avs, dict) or len(avs) > 24 or any(not (isinstance(k, str) and len(k) == 10 and all(c in "0123456789abcdef" for c in k)) or not check_image(v, 16_000) for k, v in avs.items()):
        return 400, {"ok": False, "message": "명찰 그림 형식·크기가 맞지 않아요(24개, 각 16KB 이하)"}
    day = time.strftime("%Y-%m-%d")
    cnt = d.get("lookCount", 0) if d.get("lookDay") == day else 0
    if cnt >= LOOK_PER_DAY:
        return 429, {"ok": False, "message": "오늘은 꾸민 그림을 충분히 올렸어요(하루 20번)"}
    theme = payload.get("theme") if isinstance(payload.get("theme"), dict) else {}
    body = {"theme": {k: theme.get(k) for k in ("name", "colors", "seats", "size", "pixelated")}, "bg": bg, "avatars": avs}
    st, res = _call("PUT", d["hub"] + "/api/look", body, key=d["key"], timeout=30)
    with _lock:
        d2 = load()
        if d2.get("key") != d.get("key"):
            return 409, {"ok": False}
        d2.update(lookDay=day, lookCount=cnt + 1)
        if st == 200:
            d2.update(lookSig=sig, lookAt=now, lookError=None)
        else:
            d2["lookError"] = res.get("error") or f"허브 오류 {st}"
        save(d2)
    return (200 if st == 200 else (st or 502)), {"ok": st == 200, "message": "꾸민 사무실을 올렸어요" if st == 200 else d2["lookError"]}


def _side(name):
    return os.path.join(os.path.dirname(STORE), name)   # STORE를 바꾸면(시험 등) 같은 폴더를 써요
# (STORE를 바꾸면 INBOX·REMOTE_LOG도 같은 폴더를 써요)


def _me():
    d = load()
    return d if d.get("key") else None


def peers():
    d = _me()
    if not d:
        return 400, {"error": "아직 참여하지 않았어요"}
    st, res = _call("GET", d["hub"] + "/api/class/board", key=d["key"])
    return (st or 502), res


def peer_look(mid):
    d = _me()
    if not d:
        return 400, {"error": "아직 참여하지 않았어요"}
    st, res = _call("GET", d["hub"] + "/api/class/look?id=" + urllib.request.quote(str(mid)[:20]), key=d["key"], timeout=20)
    return (st or 502), res


def send_message(to, text):
    d = _me()
    if not d:
        return 400, {"ok": False, "message": "아직 참여하지 않았어요"}
    text = str(text or "").strip()
    if not text or len(text) > 2000:
        return 400, {"ok": False, "message": "메시지는 1~2000자예요"}
    st, res = _call("POST", d["hub"] + "/api/message", {"to": str(to or "all")[:20], "text": text}, key=d["key"])
    if st == 200:
        try:
            poll_inbox()
        except Exception:
            pass
    return (st or 502), {"ok": st == 200, "message": ("보냈어요" + (f" ({res.get('delivered')}명)" if res.get("delivered") is not None else "")) if st == 200 else (res.get("error") or "보내지 못했어요")}


def msg_status(mid, status):
    d = _me()
    if not d:
        return 400, {"ok": False}
    ids = [str(x)[:12] for x in (mid if isinstance(mid, list) else [mid])][:100]
    st, res = _call("POST", d["hub"] + "/api/inbox/status", {"ids": ids, "status": status}, key=d["key"])
    if st == 200:
        inbox = read_inbox()
        for m in inbox.get("messages", []):
            if m.get("id") in ids:
                m["status"] = status
        _write_inbox(inbox)
    return (st or 502), {"ok": st == 200, "message": res.get("error") or ""}


def block(from_id):
    d = _me()
    if not d:
        return 400, {"ok": False}
    st, res = _call("POST", d["hub"] + "/api/block", {"from": str(from_id)[:20]}, key=d["key"])
    if st == 200:
        inbox = read_inbox()
        inbox["messages"] = [m for m in inbox.get("messages", []) if m.get("from") != from_id]
        _write_inbox(inbox)
    return (st or 502), {"ok": st == 200, "message": "이 사람 메시지는 이제 안 받아요" if st == 200 else (res.get("error") or "")}


def read_inbox() -> dict:
    try:
        with open(_side("classboard_inbox.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"messages": []}


def _write_inbox(v):
    f0 = _side("classboard_inbox.json")
    os.makedirs(os.path.dirname(f0), exist_ok=True)
    fd = os.open(f0 + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    os.replace(f0 + ".tmp", f0)


def poll_inbox():
    d = load()
    if not (d.get("key") and d.get("enabled") and d.get("receiveMsgs", True) is not False):
        return None
    st, res = _call("GET", d["hub"] + "/api/inbox", key=d["key"])
    if st == 200:
        _write_inbox({"messages": res.get("messages", []), "at": int(time.time() * 1000), "me": res.get("me") or d.get("member"), "live": res.get("live")})
    return st


# ---- 원격 지시 (내 AI를 남이 움직이게 허락) : 동의는 이 컴퓨터에만, 실행 직전에 여기서 다시 검사 ----

REMOTE_EXEC = None        # server.py: (pid, text) -> (ok, message, session_id)
REMOTE_STATE = None       # server.py: (session_id) -> (running, last_answer)
REMOTE_STOP = None        # server.py: (session_id) -> (ok, message)
REMOTE_REPLIES = None     # server.py: (session_id, since_ts) -> (running, [(ts, 답)])
ROOM_OK = None            # server.py: (pid) -> 방 이름 or None
DURATIONS = {"1h": 3600, "class": 6 * 3600, "manual": 0}


def room_token(d, pid):
    return hashlib.sha256((str(d.get("key")) + ":room:" + pid).encode()).hexdigest()[:12]


def _rlog():
    try:
        with open(_side("classboard_remote.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"items": []}


def _rlog_save(v):
    f0 = _side("classboard_remote.json")
    fd = os.open(f0 + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    os.replace(f0 + ".tmp", f0)


def remote_public(d=None):
    d = d if d is not None else load()
    r = dict(d.get("remote") or {})
    now = int(time.time() * 1000)
    r["active"] = bool(r.get("on") and (not r.get("until") or r["until"] > now))
    return {"remote": r, "log": _rlog().get("items", [])[-40:][::-1]}


def set_remote(cfg: dict):
    """원격 지시 동의 켜기·바꾸기·끄기 (이 컴퓨터에서만 불려요)."""
    with _lock:
        d = load()
        if not d.get("key"):
            return 400, {"ok": False, "message": "먼저 수업 보드에 참여해 주세요"}
        if not cfg.get("on"):
            d["remote"] = {**(d.get("remote") or {}), "on": False, "until": None}
            save(d)
            _call("DELETE", d["hub"] + "/api/remote/consent", key=d["key"])
            return 200, {"ok": True, "message": "원격 지시를 껐어요. 대기 중인 지시는 실행되지 않아요.", **remote_public(d)}
        rooms = [str(p) for p in (cfg.get("rooms") or []) if isinstance(p, str)]
        if not 1 <= len(rooms) <= 2:
            return 400, {"ok": False, "message": "허용할 방은 1~2개만 골라 주세요"}
        names = {}
        for p in rooms:
            nm = ROOM_OK(p) if ROOM_OK else p
            if not nm:
                return 400, {"ok": False, "message": "고를 수 없는 방이에요"}
            names[p] = ((d.get("roomName") or {}).get(p) or nm)[:20]
        allow = cfg.get("allow") or {}
        allow = {"teacher": bool(allow.get("teacher")), "all": bool(allow.get("all")),
                 "ids": [x for x in (allow.get("ids") or []) if isinstance(x, str) and len(x) == 16][:60]}
        if not (allow["teacher"] or allow["all"] or allow["ids"]):
            return 400, {"ok": False, "message": "허용할 사람을 골라 주세요"}
        dur = cfg.get("duration") if cfg.get("duration") in DURATIONS else "class"
        now = int(time.time() * 1000)
        until = now + DURATIONS[dur] * 1000 if DURATIONS[dur] else None
        per = max(1, min(20, int(cfg.get("perHour") or 5)))
        d["remote"] = {"on": True, "allow": allow, "rooms": rooms, "duration": dur, "until": until, "perHour": per,
                       "sendResult": cfg.get("sendResult", True) is not False, "since": now}   # 기본 켬: AI 답을 보낸 사람 채팅에
        save(d)
    consent = {"on": True, "allow": allow, "rooms": [{"t": room_token(d, p), "name": names[p]} for p in rooms], "until": until or 0, "perHour": per}
    st, res = _call("PUT", d["hub"] + "/api/remote/consent", consent, key=d["key"])
    if st != 200:
        return (st or 502), {"ok": False, "message": "허브에 동의를 올리지 못했어요: " + (res.get("error") or str(st)), **remote_public()}
    return 200, {"ok": True, "message": "원격 지시를 켰어요", **remote_public()}


def _hourly_count(items, now):
    return sum(1 for x in items if x.get("status") in ("started", "done") and now - x.get("at", 0) < 3600_000)


def check_command(d, c, items, now):
    """실행해도 되는지 이 컴퓨터의 동의로 다시 검사. 반환: (ok, 사유, pid)"""
    r = d.get("remote") or {}
    if not r.get("on"):
        return False, "대표님이 원격 지시를 꺼 뒀어요", None
    if r.get("until") and r["until"] <= now:
        return False, "허용 시간이 끝났어요", None
    a = r.get("allow") or {}
    frm = c.get("from")
    if not ((frm == "teacher" and a.get("teacher")) or (frm != "teacher" and (a.get("all") or frm in (a.get("ids") or [])))):
        return False, "허용하지 않은 사람이에요", None
    pid = next((p for p in r.get("rooms") or [] if room_token(d, p) == c.get("room")), None)
    if not pid:
        return False, "허용하지 않은 방이에요", None
    text = str(c.get("text") or "")
    if not text.strip() or len(text) > 2000:
        return False, "지시가 비었거나 2000자를 넘어요", None
    if now - int(c.get("ts") or 0) > 10 * 60 * 1000 or now > int(c.get("exp") or 0):
        return False, "10분이 지나 만료된 지시예요", None
    if _hourly_count(items, now) >= int(r.get("perHour") or 5):
        return False, "시간당 지시 수를 넘었어요", None
    return True, "", pid


_REMOTE_LOCK = threading.Lock()


def poll_remote():
    """두 곳(3초 확인, 30초 루프)에서 불러도 한 번에 하나만 돌아요 → 같은 지시를 두 번 실행하지 않아요."""
    if not _REMOTE_LOCK.acquire(blocking=False):
        return None
    try:
        return _poll_remote()
    finally:
        _REMOTE_LOCK.release()


def _poll_remote():
    d = load()
    if not d.get("key"):
        return None
    r = d.get("remote") or {}
    now = int(time.time() * 1000)
    if r.get("on") and r.get("until") and r["until"] <= now:      # 시간이 끝나면 저절로 꺼요
        set_remote({"on": False})
        d = load()
    log = _rlog()
    items = log.setdefault("items", [])
    # 실행한 작업이 끝났는지 확인 → 끝남(+AI 답은 '결과 보내기'를 켰을 때만)
    _sync_results(d, items, now)
    st, res = _call("GET", d["hub"] + "/api/remote/inbox", key=d["key"])
    seen = {x["id"] for x in items}
    for c in (res.get("commands") or []) if st == 200 else []:
        if c.get("id") in seen:
            continue
        ok, why, pid = check_command(d, c, items, now)
        entry = {"id": c["id"], "fromName": str(c.get("fromName") or "")[:20], "from": c.get("from"), "text": str(c.get("text") or "")[:2000],
                 "room": pid, "roomName": c.get("roomName"), "ts": c.get("ts"), "at": now, "status": "rejected", "reason": why, "sid": None, "seen": False}
        if ok and REMOTE_EXEC:
            prefix = f"[원격 지시 · {entry['fromName']}] "
            good, msg, sid = REMOTE_EXEC(pid, prefix + entry["text"])
            entry.update(status="started" if good else "rejected", reason="" if good else ("실행 실패: " + str(msg))[:80], sid=sid, note=msg if good else "")
        items.append(entry)
        _call("POST", d["hub"] + "/api/remote/status", {"id": c["id"], "status": entry["status"], "reason": entry["reason"]}, key=d["key"])
    log["items"] = items[-200:]
    _rlog_save(log)
    return st


REPLY_FOLLOW_MS = 30 * 60 * 1000   # 끝난 뒤에도 30분 동안은 이어진 답을 보내요
REPLY_MAX = 1500                   # 답 하나 최대 글자 (서버가 비밀값을 가린 뒤)
REPLIES_PER_CMD = 20               # 지시 하나에 보내는 답 수 한도


def _tracked(x, now, share):
    if not x.get("sid") or x.get("status") not in ("started", "done"):
        return False
    if x["status"] == "started":
        return True
    return share and now - int(x.get("doneAt") or x.get("at") or 0) < REPLY_FOLLOW_MS and int(x.get("nReplies") or 0) < REPLIES_PER_CMD


def _sync_results(d, items, now):
    """원격 지시로 시작한 작업의 상태·새 AI 답을 보낸 사람에게. 이 컴퓨터(로컬 DB)만 읽고, 바뀐 게 있을 때만 허브에 보내요."""
    share = (d.get("remote") or {}).get("sendResult", True) is not False
    changed = False
    for x in items:
        if not _tracked(x, now, share):
            continue
        if REMOTE_REPLIES:
            running, replies = REMOTE_REPLIES(x["sid"], int(x.get("replyTs") or 0))
        elif REMOTE_STATE:
            running, last = REMOTE_STATE(x["sid"])
            replies = [(now, last)] if last and running is False and x["status"] == "started" else []
        else:
            return changed
        if running is None:
            continue
        body = {"id": x["id"], "status": x["status"]}
        old_status = x["status"]
        if running is False and x["status"] == "started":
            x["status"], x["doneAt"] = "done", now
        elif running and x["status"] == "done":        # 작업이 이어지면 다시 '일하는 중'
            x["status"] = "started"
        body["status"] = x["status"]
        new = []
        if share and replies:
            room = REPLIES_PER_CMD - int(x.get("nReplies") or 0)
            new = [(t, str(m)[:REPLY_MAX]) for t, m in replies[-3:]][:max(0, room)]
            x["replyTs"] = max(t for t, _ in replies)
        if new:
            x["nReplies"] = int(x.get("nReplies") or 0) + len(new)
            body["replies"] = [{"ts": t, "text": m} for t, m in new]
            body["result"] = new[-1][1][:300]               # 예전 허브용
        if new or x["status"] != old_status:
            _call("POST", d["hub"] + "/api/remote/status", body, key=d["key"])
            changed = True
    return changed


def remote_busy(d=None, now=None):
    """3초마다 로컬로 확인할 원격 작업이 있는지"""
    d = d if d is not None else load()
    now = now or int(time.time() * 1000)
    share = (d.get("remote") or {}).get("sendResult", True) is not False
    return any(_tracked(x, now, share) for x in _rlog().get("items", []))


def sync_results():
    """Pinger가 3초마다 불러요(허브 호출은 새 답·상태가 있을 때만)."""
    if not _REMOTE_LOCK.acquire(blocking=False):
        return False
    try:
        d = load()
        if not d.get("key"):
            return False
        log = _rlog()
        items = log.get("items") or []
        if _sync_results(d, items, int(time.time() * 1000)):
            _rlog_save(log)
            return True
        return False
    finally:
        _REMOTE_LOCK.release()


def remote_stop(sid):
    if not REMOTE_STOP:
        return 500, {"ok": False, "message": "멈추기를 할 수 없어요"}
    if not any(x.get("sid") == sid for x in _rlog().get("items", [])):
        return 400, {"ok": False, "message": "원격 지시로 시작한 작업만 여기서 멈출 수 있어요"}
    ok, msg = REMOTE_STOP(sid)
    return (200 if ok else 502), {"ok": ok, "message": "멈췄어요" if ok else msg}


def remote_seen(ids):
    log = _rlog()
    for x in log.get("items", []):
        if x.get("id") in ids:
            x["seen"] = True
    _rlog_save(log)
    return 200, {"ok": True}


def send_command(to, room, text):
    d = _me()
    if not d:
        return 400, {"ok": False, "message": "아직 참여하지 않았어요"}
    st, res = _call("POST", d["hub"] + "/api/remote/command", {"to": str(to)[:20], "room": str(room)[:12], "text": str(text or "")[:2001]}, key=d["key"])
    return (st or 502), {"ok": st == 200, "message": "지시를 보냈어요. 대표님 컴퓨터가 30초 안에 받아서 동의 범위를 다시 확인한 뒤 실행해요." if st == 200 else (res.get("error") or "보내지 못했어요")}


def sent_commands():
    d = _me()
    if not d:
        return 400, {"commands": []}
    st, res = _call("GET", d["hub"] + "/api/remote/sent", key=d["key"])
    return (st or 502), res


class Pusher:
    def __init__(self):
        self.ev = threading.Event()
        self.get_summary = None      # server.py가 넣어줘요: (rooms, showTitles) -> summary

    def kick(self):
        self.ev.set()

    def push_once(self, force=False):
        d = load()
        if not (d.get("key") and d.get("enabled") and self.get_summary):
            return None
        summ = with_site(self.get_summary(room_specs(d), bool(d.get("showTitles")), d.get("showLook", True) is not False), d.get("site"))
        h = hashlib.sha256(json.dumps([summ, d.get("name")], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        now = int(time.time() * 1000)
        if not force and h == d.get("lastHash") and d.get("lastSent") and now - d["lastSent"] < HEARTBEAT * 1000:
            return "same"
        st, res = _call("PUT", d["hub"] + "/api/summary", {"summary": summ, "name": d.get("name")}, key=d["key"])
        with _lock:
            d2 = load()
            if d2.get("key") != d.get("key"):
                return None
            if st == 200:
                d2.update(lastSent=now, lastError=None, lastHash=h)
            elif st == 429:
                pass
            elif st == 401:
                d2.update(enabled=False, lastError="허브가 쓰기 키를 모른대요(나갔거나 7일이 지났어요). 다시 참여해 주세요.")
            else:
                d2.update(lastError=res.get("error") or f"허브 오류 {st}")
            save(d2)
        return st

    def run(self):
        while True:
            try:
                poll_inbox()
            except Exception:
                pass
            try:
                poll_remote()
            except Exception:
                pass
            try:
                self.push_once()
            except Exception as e:
                try:
                    with _lock:
                        d = load()
                        if d.get("key"):
                            d["lastError"] = f"요약 만들기 실패: {e}"[:200]
                            save(d)
                except Exception:
                    pass
            self.ev.wait(PUSH_EVERY)
            self.ev.clear()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="classboard").start()


class Pinger:
    """허브의 '새 소식 번호' 하나만 봐요(Redis 명령 1개). 번호가 바뀌었을 때만 메시지함·원격 지시를 읽어요.
    강사가 보드에서 '시작'을 누른 동안(최대 6시간)만 3초, '끝'이면 30초(30분 동안 새 것이 없으면 2분).
    '시작/끝'은 30초마다 허브의 live 표시 하나로 확인해요."""
    FAST, NORMAL, SLOW, IDLE_AFTER, LIVE_EVERY = 3, 30, 120, 30 * 60, 30

    CHAT = 10       # 채팅 창이 열려 있으면(수업 '끝' 상태라도) 10초마다
    def __init__(self):
        self.last_v, self.last_new, self.key, self.live, self.live_at = None, time.time(), None, False, 0
        self.chat_until, self.sync_at = 0, 0

    def chat_open(self):
        """웹 화면의 채팅 창이 열려 있다고 알려줘요(15초 유지)."""
        self.chat_until = time.time() + 15

    def cap(self):
        if self.live:
            return self.FAST
        if time.time() < self.chat_until:
            return self.CHAT
        return None

    def sync_tick(self):
        """원격 지시 작업이 돌고 있으면 3초마다 로컬에서만 확인 → 새 AI 답이 있을 때만 허브에 보내요."""
        if time.time() - self.sync_at < self.FAST:
            return
        self.sync_at = time.time()
        try:
            if remote_busy():
                sync_results()
        except Exception:
            pass

    def tick(self):
        d = load()
        r = d.get("remote") or {}
        active = d.get("key") and d.get("enabled") and (d.get("receiveMsgs", True) is not False or r.get("on"))
        if not active:
            return self.SLOW
        if d["key"] != self.key:
            self.key, self.last_v, self.last_new, self.live_at = d["key"], None, time.time(), 0
        if time.time() - self.live_at >= self.LIVE_EVERY:
            self.live_at = time.time()
            st0, r0 = _call("GET", d["hub"] + "/api/live?code=" + urllib.request.quote(str(d.get("code") or "")), timeout=8)
            if st0 == 200:
                self.live = bool(r0.get("live"))
        st, res = _call("GET", d["hub"] + "/api/ping", key=d["key"], timeout=8)
        if st == 200:
            v = res.get("v", 0)
            if v != self.last_v:
                self.last_v, self.last_new = v, time.time()
                try:
                    poll_inbox()
                except Exception:
                    pass
                try:
                    poll_remote()
                except Exception:
                    pass
        if self.live:
            return self.FAST
        return self.NORMAL if time.time() - self.last_new < self.IDLE_AFTER else self.SLOW

    def run(self):
        while True:
            try:
                wait = self.tick()
            except Exception:
                wait = self.NORMAL
            # 느린 동안에도 '시작'은 30초 안에, 채팅 창이 열리면 10초 안에 알아채요
            start = time.time()
            while True:
                c = self.cap()
                left = min(wait, c if c else wait) - (time.time() - start)
                if left <= 0:
                    break
                time.sleep(min(1, left))
                self.sync_tick()
                if not self.live and time.time() - self.live_at >= self.LIVE_EVERY:
                    break

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="classboard-ping").start()


PUSHER = Pusher()
PINGER = Pinger()

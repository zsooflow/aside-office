"""로컬 Aside daemon에 공식 방식으로 접속해요 (파이썬 기본 모듈만).

방식은 aside-relay(MIT, https://github.com/mym0404/aside-relay, aside-remote에서 파생
https://github.com/esc5221/aside-remote)의 daemon.py를 따라 했어요:
  1) 이 컴퓨터 안(127.0.0.1)에 잠깐 작은 중계 서버를 열고
  2) 설치된(서명된) Aside CLI를 그 중계 서버로 접속시켜 daemon 로그인 절차(challenge → session)를 하게 하고
  3) daemon이 돌려준 짧은 접속 토큰만 받아서, 그 토큰으로 daemon의 공식 API(tRPC)를 불러요.
Aside 데이터베이스에 직접 쓰지 않아요. 토큰은 메모리에만 두고 파일에 저장하지 않아요.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHALLENGE = "/auth/daemon/challenge"
SESSION = "/auth/daemon/session"


class DaemonError(Exception):
    """화면에 그대로 보여줄 한국어 메시지를 담아요."""


def default_cli() -> str:
    cands = []
    if sys.platform.startswith("win"):
        cands.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Aside", "CLI", "current", "aside.exe"))
    else:
        cands.append(os.path.expanduser("~/.aside/cli/Aside CLI.app/Contents/MacOS/aside"))
        cands.append(os.path.expanduser("~/.local/bin/aside"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return shutil.which("aside") or cands[0]


def _http(method, url, body=None, headers=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**({"Content-Type": "application/json"} if data else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class DaemonClient:
    def __init__(self, cli: str, url: str = "http://127.0.0.1:21420", account: str = "u0"):
        self.cli, self.url, self.account = cli, url.rstrip("/"), account
        self.account_id = int((account or "u0").lstrip("u") or "0")
        self._token, self._expires = "", 0.0
        self._lock = threading.Lock()

    # ---- 1) 상태 ----
    def health(self) -> bool:
        try:
            s, b = _http("GET", self.url + "/health", timeout=4)
            return s == 200 and json.loads(b or b"{}").get("ready") is not False
        except Exception:
            return False

    # ---- 2) 로그인 (CLI가 서명, 우리는 토큰만 받음) ----
    def _authorize(self):
        with self._lock:
            if self._token and time.monotonic() < self._expires:
                return
            if not os.path.isfile(self.cli):
                raise DaemonError("Aside CLI를 찾지 못했어요. Aside 앱 설정에서 CLI를 설치했는지 확인해 주세요.")
            if not self.health():
                raise DaemonError("Aside 앱(daemon)이 꺼져 있어요. Aside 앱을 켠 뒤 다시 보내 주세요.")
            got, state, daemon = threading.Event(), {"cid": None}, self

            class Relay(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def _reply(self, status, body):
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)

                def do_GET(self):
                    if self.path.split("?")[0] != CHALLENGE:
                        return self._reply(404, b"{}")
                    s, b = _http("GET", daemon.url + CHALLENGE + "?clientKind=cli", timeout=10)
                    if s == 200:
                        state["cid"] = json.loads(b).get("challengeId")
                    self._reply(s, b)

                def do_POST(self):
                    n = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(min(n, 100_000))
                    if self.path.split("?")[0] != SESSION:
                        return self._reply(404, b"{}")
                    try:
                        value = json.loads(raw or b"{}")
                    except Exception:
                        value = {}
                    if not state["cid"] or value.get("challengeId") != state["cid"]:
                        return self._reply(401, b"{}")
                    s, b = _http("POST", daemon.url + SESSION, value, timeout=10)
                    if s == 200:
                        cred = json.loads(b)
                        daemon._token = cred["access_token"]
                        daemon._expires = time.monotonic() + float(cred.get("expiresInSeconds", 300)) - 10
                        got.set()
                    self._reply(s, b)

            srv = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            proc = None
            try:
                env = {**os.environ, "DAEMON_BASE_URL": f"http://127.0.0.1:{srv.server_address[1]}"}
                args = [self.cli, "--host", "local", "session", "list"] + (["--account", self.account] if self.account else [])
                kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}   # 윈도우: 검은 창 안 뜨게
                proc = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
                if not got.wait(20):
                    raise DaemonError("Aside 로그인 확인이 끝나지 않았어요. Aside 앱에 로그인돼 있는지 확인해 주세요."
                                      " (맥: 이 서버를 '터미널'이나 자동 실행으로 켜야 열쇠고리 확인이 돼요)")
            except OSError as e:
                raise DaemonError(f"Aside CLI를 실행하지 못했어요: {e}")
            finally:
                if proc and proc.poll() is None:
                    try:
                        proc.terminate(); proc.wait(5)
                    except Exception:
                        pass
                srv.shutdown(); srv.server_close()

    # ---- 3) 공식 API 부르기 ----
    def call(self, procedure: str, value: dict, mutation: bool = False):
        self._authorize()
        for attempt in range(2):
            tok = self._token
            hdr = {"Authorization": "AsideDaemonSessionToken " + tok}
            if mutation:
                s, b = _http("POST", f"{self.url}/trpc/{procedure}", value, hdr, timeout=45)
            else:
                q = urllib.parse.urlencode({"input": json.dumps(value)})
                s, b = _http("GET", f"{self.url}/trpc/{procedure}?{q}", None, hdr, timeout=45)
            if s == 401 and not attempt:
                with self._lock:
                    if self._token == tok:
                        self._token = ""
                self._authorize()
                continue
            if s >= 400:
                try:
                    msg = json.loads(b).get("error", {}).get("message", "")
                except Exception:
                    msg = (b or b"")[:200].decode("utf-8", "ignore")
                raise DaemonError(f"Aside가 요청을 거절했어요({procedure}, {s}): {msg}")
            return json.loads(b)["result"]["data"]
        raise DaemonError("Aside 로그인이 계속 거절돼요.")

    # ---- 새 채팅 (프로젝트 안) ----
    def default_model(self) -> dict:
        cur = self.call("settings.get", {"accountId": self.account_id, "key": "defaultModel"})
        if not isinstance(cur, dict) or not cur.get("modelId"):
            raise DaemonError("Aside 기본 모델 설정을 읽지 못했어요.")
        return {k: cur[k] for k in ("provider", "modelId", "thinkingLevel", "fastMode") if k in cur}

    def default_permission(self) -> str:
        cur = self.call("settings.get", {"accountId": self.account_id, "key": "defaultPermissionMode"})
        if cur not in ("guard", "full-access", "read-only"):
            raise DaemonError("Aside 기본 권한 설정을 읽지 못했어요.")
        return cur

    def current_browser_binding(self):
        """지금 Aside 브라우저 창 연결 정보. 못 찾으면 None (브라우저 없이도 채팅은 만들어져요)."""
        try:
            rs = self.call("cli.replStart", {"accountId": self.account_id}, mutation=True)
        except DaemonError:
            return None
        rid = rs.get("id") if isinstance(rs, dict) else None
        if not rid:
            return None
        try:
            v = self.call("cli.replRun", {"accountId": self.account_id, "id": rid,
                                          "code": "console.log(JSON.stringify(aside.sessions.current().id));"}, mutation=True)
            text = next((c.get("text") for c in (v or {}).get("content", []) if isinstance(c, dict) and c.get("text")), None)
            sid = json.loads(text) if text else None
            cur = self.call("sessions.get", {"accountId": self.account_id, "sessionId": sid}) if sid else None
            b = (cur or {}).get("browserBinding")
            return b if isinstance(b, dict) else None
        except Exception:
            return None
        finally:
            try:
                self.call("cli.replClose", {"accountId": self.account_id, "id": rid}, mutation=True)
            except Exception:
                pass

    def create_session(self, project_id: str) -> str:
        """프로젝트 안에 빈 새 채팅을 만들어요. 모델·권한은 Aside 기본값 그대로."""
        value = {
            "accountId": self.account_id,
            "projectId": project_id,
            "model": self.default_model(),
            "permissionMode": self.default_permission(),
            "runtimeConfig": {"memoryExtractionDisabled": False, "proactiveMode": False,
                              "finalConfirm": False, "workingDirs": []},
            "incognito": False,
        }
        b = self.current_browser_binding()
        if b:
            value["browserBinding"] = b
        created = self.call("sessions.create", value, mutation=True)
        sid = created.get("id") if isinstance(created, dict) else None
        if not sid:
            raise DaemonError("Aside가 새 채팅 번호를 돌려주지 않았어요.")
        return sid

    def delete_session(self, sid: str):
        self.call("sessions.delete", {"accountId": self.account_id, "sessionId": sid}, mutation=True)

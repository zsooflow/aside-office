#!/usr/bin/env python3
"""Aside Office 설치 도우미 (aside-relay의 scripts/setup.py와 같은 흐름)

  python3 scripts/setup.py                  처음 설치: 접속 코드·설정 만들기 + 점검
  python3 scripts/setup.py --install-service  Mac 켤 때 자동 실행 (launchd, com.aside-office)
  python3 scripts/setup.py --uninstall-service 자동 실행 끄기
  python3 scripts/setup.py --copy-code      접속 코드를 클립보드로 복사 (화면에 안 찍음)
  python3 scripts/setup.py --tailscale      폰 주소 만드는 명령 안내 (relay와 안 겹치게 8443)

쓰는 파일 (저장소 밖, relay의 ~/.aside-relay 와 같은 방식):
  ~/.aside-office/token   접속 코드 (0600)
  ~/.aside-office/env     KEY=VALUE 설정 (0600)
  ~/Library/LaunchAgents/com.aside-office.plist  (--install-service 때만)
Aside 기록은 읽기만 해요. Python 표준 라이브러리만 써서 pip 설치가 없어요.
"""
from __future__ import annotations
import argparse, os, platform, secrets, shutil, socket, subprocess, sys
from pathlib import Path

HOME = Path.home()
REPO = Path(__file__).resolve().parent.parent
OFFICE = HOME / ".aside-office"
TOKEN = OFFICE / "token"
ENV = OFFICE / "env"
PLIST = HOME / "Library/LaunchAgents/com.aside-office.plist"
LABEL = "com.aside-office"
PORT = 8686
WIN = platform.system() == "Windows"
OK, WARN, BAD = ("v", "!", "x") if WIN else ("\033[32m✓\033[0m", "\033[33m!\033[0m", "\033[31m✗\033[0m")

def say(m, t): print(f"  {m} {t}")

def find_aside_dir() -> Path | None:
    base = HOME / ".aside" / "u"
    if not base.is_dir():
        return None
    cands = sorted([p for p in base.iterdir() if (p / "state.db").is_file()], key=lambda p: p.name)
    return cands[0] if cands else None

def find_cli() -> str:
    if WIN:
        c = Path(os.environ.get("LOCALAPPDATA", "")) / "Aside/CLI/current/aside.exe"
    else:
        c = HOME / ".aside/cli/Aside CLI.app/Contents/MacOS/aside"
    return str(c) if c.exists() else (shutil.which("aside") or "")

def port_free(p: int) -> bool:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p)); return True
    except OSError:
        return False
    finally:
        s.close()

def read_env() -> dict:
    d = {}
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1); d[k.strip()] = v.strip()
    return d

def write_private(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    if not WIN:
        os.chmod(p, 0o600)

def setup():
    print("\n[1/4] 준비물 점검")
    ok = True
    if sys.version_info < (3, 9):
        say(BAD, f"Python 3.9 이상 필요 (지금 {sys.version.split()[0]})"); ok = False
    else:
        say(OK, f"Python {sys.version.split()[0]}")
    ad = find_aside_dir()
    if ad: say(OK, f"Aside 기록 폴더: {ad}")
    else: say(BAD, "Aside 기록 폴더(~/.aside/u/숫자/state.db)를 못 찾았어요. Aside 앱을 먼저 설치·로그인해 주세요."); ok = False
    cli = find_cli()
    say(OK if cli else WARN, f"Aside CLI: {cli or '없음 (보기만 돼요. 지시 보내기는 Aside 설정 > Developers > CLI Install 후)'}")

    print("\n[2/4] 설정 파일 (~/.aside-office/env)")
    env = read_env()
    port = int(env.get("OFFICE_PORT") or PORT)
    if not env.get("OFFICE_PORT") and not port_free(port):
        say(WARN, f"{port}번을 이미 쓰는 중이에요. 이미 Aside Office가 켜져 있으면 괜찮아요.")
    env.setdefault("OFFICE_PORT", str(port))
    env.setdefault("OFFICE_HOST", "127.0.0.1")
    if ad: env.setdefault("ASIDE_USER_DIR", str(ad))
    if cli: env.setdefault("ASIDE_CLI", cli)
    env.setdefault("OFFICE_LOCAL_NO_LOGIN", "1")
    write_private(ENV, "# Aside Office 설정 (relay의 ~/.aside-relay/env 와 같은 방식)\n" + "".join(f"{k}={v}\n" for k, v in env.items()))
    say(OK, f"{ENV}  (포트 {env['OFFICE_PORT']}, relay 8799와 안 겹쳐요)")

    print("\n[3/4] 접속 코드 (~/.aside-office/token)")
    if TOKEN.exists() and TOKEN.read_text().strip():
        say(OK, "이미 있어요 (그대로 써요)")
    else:
        write_private(TOKEN, secrets.token_urlsafe(24) + "\n")
        say(OK, "새로 만들었어요. 화면에 찍지 않아요. --copy-code 로 복사하세요.")

    print("\n[4/4] 다음 단계")
    if WIN:
        print("  자동 실행: powershell -ExecutionPolicy Bypass -File windows\\install-autostart.ps1")
    else:
        print("  자동 실행: python3 scripts/setup.py --install-service")
    print(f"  이 컴퓨터에서 열기: http://localhost:{env['OFFICE_PORT']}")
    print(f"  폰 주소 만들기:   tailscale serve --bg --https=8443 http://127.0.0.1:{env['OFFICE_PORT']}")
    return ok

def pick_python():
    """launchd가 혼자 띄울 수 있는 파이썬을 고른다.
    Aside/에디터 안에 묶인 파이썬(~/.aside/runtime 등)은 밖에서 실행하면 깨질 수 있어 피한다."""
    import shutil
    bad = (str(HOME / ".aside"), "/Applications/Aside", ".app/Contents")
    cands = [sys.executable, "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
             shutil.which("python3") or "", "/usr/bin/python3"]
    for c in cands:
        if not c or any(b in c for b in bad) or not Path(c).exists():
            continue
        r = subprocess.run([c, "-c", "import encodings, sqlite3, json; print('ok')"],
                           capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(HOME)})
        if r.stdout.strip() == "ok":
            return c
    return "/usr/bin/python3"

def install_service():
    if WIN:
        print("Windows는 windows\\install-autostart.ps1 을 쓰세요."); return
    if not TOKEN.exists():
        setup()
    py = pick_python()
    tpl = (REPO / "deploy/com.aside-office.plist.template").read_text(encoding="utf-8")
    xml = tpl.replace("__PYTHON__", py).replace("__REPO__", str(REPO)).replace("__HOME__", str(HOME))
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_text(xml, encoding="utf-8")
    say(OK, f"{PLIST} 저장")
    uid = os.getuid()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
    r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(PLIST)], capture_output=True, text=True)
    if r.returncode == 0:
        say(OK, "자동 실행 등록 완료. Mac을 켤 때마다 저절로 켜져요.")
    else:
        say(WARN, "등록이 막혔어요. 터미널 앱에서 이 한 줄을 실행해 주세요:")
        print(f"    launchctl bootstrap gui/$(id -u) {PLIST}")
    print("  다시 켜기:  launchctl kickstart -k gui/$(id -u)/com.aside-office")

def uninstall_service():
    if WIN:
        print("Windows는 windows\\install-autostart.ps1 -Remove 를 쓰세요."); return
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    PLIST.unlink(missing_ok=True)
    say(OK, "자동 실행을 껐어요.")

def copy_code():
    if not TOKEN.exists():
        print("접속 코드가 없어요. 먼저 python3 scripts/setup.py"); sys.exit(1)
    code = TOKEN.read_text().strip()
    cmd = ["clip"] if WIN else ["pbcopy"]
    try:
        subprocess.run(cmd, input=code, text=True, check=True)
        say(OK, "접속 코드를 클립보드에 복사했어요. 폰에 붙여 넣고, 카톡·메모에는 저장하지 마세요.")
    except Exception:
        say(WARN, f"복사가 안 됐어요. 이 파일을 열어 직접 복사하세요: {TOKEN}")

def tailscale_help():
    port = read_env().get("OFFICE_PORT", str(PORT))
    print(f"""
  폰에서 보는 주소 (relay와 똑같이 Tailscale, 내 기기에서만 열려요)
  1) relay 깔 때 이미 Tailscale 로그인·Serve Enable 했으면 바로:
       tailscale serve --bg --https=8443 http://127.0.0.1:{port}
  2) 주소 확인:  tailscale serve status
       → https://<맥이름>.<tailnet>.ts.net:8443  (relay는 :8443 없는 주소 그대로)
  3) 끄기:      tailscale serve --https=8443 off
  funnel(인터넷 공개)은 쓰지 마세요.""")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Aside Office 설치 도우미")
    ap.add_argument("--install-service", action="store_true")
    ap.add_argument("--uninstall-service", action="store_true")
    ap.add_argument("--copy-code", action="store_true")
    ap.add_argument("--tailscale", action="store_true")
    a = ap.parse_args()
    if a.install_service: install_service()
    elif a.uninstall_service: uninstall_service()
    elif a.copy_code: copy_code()
    elif a.tailscale: tailscale_help()
    else: sys.exit(0 if setup() else 1)

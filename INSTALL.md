# Aside Office 설치 안내 (AI가 이 문서만 보고 끝까지 설치할 수 있게 쓴 순서)

대표님은 Aside(또는 Claude·Codex)에게 이 한 줄만 보내면 돼요.

```
github.com/zsooflow/aside-office 를 내 컴퓨터에 설치해줘
```

이미 예전 버전(처음 공개 버전 포함)을 쓰고 있으면 이 한 줄이면 돼요.

```
github.com/zsooflow/aside-office 를 최신 버전으로 업데이트해줘
```

---

## AI에게: 예전 버전에서 업데이트할 때 (먼저 읽기)

예전 버전은 `python3 server.py`로 직접 켜서 쓰던 방식이라 자동 실행·접속 코드 파일이 없을 수 있어요. 아래 순서로 바꾸고, 그다음 아래 "설치" 2~5단계를 그대로 진행합니다.

1. **예전 폴더 찾기**: `server.py`와 `web/index.html`이 있고 README 첫 줄에 Aside Office(또는 Aside 사무실·AI 작업실)가 있는 폴더. Mac은 `~` 아래, Windows는 `C:\` 와 `%USERPROFILE%` 아래에서 찾습니다. 못 찾으면 새로 설치(1단계)합니다.
2. **켜져 있는 예전 서버 끄기**: 그 폴더 `config.json`의 `port`(없으면 8686)를 쓰는 프로세스를 끕니다. Mac `lsof -ti tcp:<port> -sTCP:LISTEN | xargs kill`, Windows `Get-NetTCPConnection -LocalPort <port> -State Listen | % { Stop-Process -Id $_.OwningProcess }`. 다른 포트(aside-relay 8799 등)는 건드리지 않습니다.
3. **내 설정 지키기**: `config.json`, `teams.json`, `web/themes/` 안에 직접 넣은 테마, `web/avatars/` 안에 직접 넣은 그림을 `<폴더>-backup-날짜`로 복사해 둡니다.
4. **최신으로 바꾸기**: 폴더에 `.git`이 있으면 `git -C <폴더> pull`. 충돌하면 내 설정 파일은 백업본을 우선합니다. `.git`이 없으면(ZIP으로 받은 경우) 새 ZIP을 받아 폴더 내용을 바꾸고, 3번 백업의 설정 파일·테마·그림만 다시 넣습니다.
5. `config.json`에 `"port"`가 8686이 아니고 그 포트를 다른 프로그램이 쓰지 않으면 그대로 둬도 됩니다. 예전 `access_key`는 더 이상 안 씁니다(새 접속 코드는 2단계에서 만듭니다).
6. 이제 아래 **2단계**부터 끝까지 진행합니다(자동 실행 등록까지). 마지막에 `http://localhost:8686`에서 방이 보이고, 왼쪽에 '지시 보내기'와 '수업 보드 공유'가 있으면 끝입니다.

---

## AI에게: 이 순서대로 끝까지 진행하세요

**지키기**
- Aside 기록(`~/.aside/u/숫자`)은 **읽기만** 합니다. 지우거나 고치지 않습니다.
- 접속 코드(`~/.aside-office/token`)는 화면·채팅에 **절대 출력하지 않습니다**. 클립보드 복사 명령만 안내합니다.
- `tailscale funnel`(인터넷 공개)은 쓰지 않습니다.
- 이미 있는 Tailscale 설정(예: aside-relay의 443번)은 건드리지 않습니다. Aside Office는 **8443번**만 씁니다.
- 내 셸 안에서 서버를 직접 켜 두지 않습니다(작업이 끝나면 같이 꺼짐). 반드시 3단계 자동 실행으로 켭니다.

### 0단계. 컴퓨터 종류 확인
- Mac이면 `uname` 결과가 `Darwin`. Windows면 PowerShell에서 `$env:OS` 가 `Windows_NT`.
- 아래에서 해당하는 줄만 실행합니다.

### 1단계. 받기
- Mac: `git clone https://github.com/zsooflow/aside-office.git ~/aside-office`
- Windows: `git clone https://github.com/zsooflow/aside-office.git C:\aside-office`
  - git이 없으면 https://github.com/zsooflow/aside-office/archive/refs/heads/main.zip 을 받아 같은 위치에 풉니다(폴더 안에 `server.py`가 바로 보여야 함). Windows는 풀고 나서 `Get-ChildItem -Recurse C:\aside-office | Unblock-File`.
- 이미 폴더가 있으면 `git -C <폴더> pull` 로 최신으로만 바꿉니다.

### 2단계. 설정·접속 코드 만들기
- Mac: `cd ~/aside-office && python3 scripts/setup.py`
- Windows: `cd C:\aside-office; powershell -ExecutionPolicy Bypass -File windows\setup.ps1`
- 성공 기준: `[1/4]`의 Aside 기록 폴더에 ✓, 마지막에 `[4/4] 다음 단계`가 나옴. `~/.aside-office/env`, `~/.aside-office/token` 이 생김.
- Aside 기록 폴더를 못 찾으면: 사용자에게 Aside 앱 설치·로그인을 부탁하고 멈춥니다.

### 3단계. 켤 때마다 자동 실행 등록 (그리고 지금 켜기)
- Mac: `python3 scripts/setup.py --install-service`
  - "등록이 막혔어요"가 나오면(작업 환경 권한 제한) 사용자에게 **터미널 앱**에서 아래 한 줄을 실행해 달라고 부탁합니다.
    `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.aside-office.plist`
- Windows:
  ```powershell
  powershell -ExecutionPolicy Bypass -File windows\install-autostart.ps1
  explorer.exe "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\aside-office.lnk"
  ```
- 성공 기준: http://127.0.0.1:8686/api/health 가 `{"ok":true}`.

### 4단계. 폰 주소 (Tailscale이 있을 때만)
- `tailscale status` 가 되면(이미 로그인됨) 아래를 실행합니다. 안 되면 이 단계는 건너뛰고 "이 컴퓨터에서만 볼 수 있어요"라고 알립니다.
  - 먼저 지금 설정을 기록: `tailscale serve status`
  - `tailscale serve --bg --https=8443 http://127.0.0.1:8686`
  - "Serve is not enabled" 가 나오면 그 안내 주소를 사용자에게 주고 **Enable**을 눌러 달라고 한 뒤 같은 명령을 다시 실행합니다.
  - 다시 `tailscale serve status` 로 확인: 기존 줄(예: 443 → 8799)이 그대로 있고 `:8443 → 127.0.0.1:8686` 이 추가됐는지.
- 폰 주소: `https://<컴퓨터이름>.<tailnet>.ts.net:8443`

### 5단계. 접속 코드 안내
- Mac: `python3 scripts/setup.py --copy-code` / Windows: `powershell -ExecutionPolicy Bypass -File windows\copy-code.ps1`
- 클립보드에 복사됐다고만 알리고, 코드는 카톡·메모에 저장하지 말라고 안내합니다.

### 6단계. 열리는지 확인하고 보고
- 이 컴퓨터: http://localhost:8686 → 방(프로젝트)과 직원 카드가 보이면 성공 (이 컴퓨터에서는 코드 없이 열림).
- `http://127.0.0.1:8686/api/state` 가 200인지 확인합니다.
- 보고할 것: 설치 폴더, 이 컴퓨터 주소, 폰 주소(있으면), 사용자가 직접 해야 하는 것(터미널 한 줄, Enable, 폰에서 코드 붙여넣기·홈 화면 추가).

---

## 폰에서 (사람이)
1. 폰에서 Tailscale 켜기 (컴퓨터와 같은 계정).
2. `https://<컴퓨터이름>.<tailnet>.ts.net:8443` 열기 → 접속 코드 붙여넣기 → **들어가기**.
3. 홈 화면에 추가: 아이폰 사파리 **공유 → 홈 화면에 추가**, 안드로이드 크롬 **⋮ → 홈 화면에 추가**.

## 끄기·지우기
- 폰 주소 끄기: `tailscale serve --https=8443 off`
- 자동 실행 끄기: Mac `python3 scripts/setup.py --uninstall-service` / Windows `powershell -ExecutionPolicy Bypass -File windows\install-autostart.ps1 -Remove`
- 접속 코드 바꾸기: `~/.aside-office/token` 지우고 2단계 다시 → 자동 실행 다시 켜기.

## 자주 막히는 곳
| 증상 | 해결 |
|---|---|
| 폰에서 사이트에 연결할 수 없음 | 폰 Tailscale이 켜져 있고 컴퓨터와 같은 계정인지 확인 |
| 폰에서 502 | 컴퓨터의 Aside Office가 꺼짐 → 3단계 다시 |
| 접속 코드 화면만 계속 나옴 | 5단계로 코드 다시 복사해 붙여넣기 |
| 방이 하나도 안 보임 | 최근 48시간 안에 Aside 작업이 없음, 또는 `~/.aside-office/env` 의 `ASIDE_USER_DIR` 확인 |
| 8686을 이미 쓰는 중 | `~/.aside-office/env` 의 `OFFICE_PORT` 를 다른 숫자로 → 4단계 명령의 8686도 같이 바꿈 |

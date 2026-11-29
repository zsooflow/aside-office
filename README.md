# Aside Office (나만의 작은 Aside 작업실)

> **설치는 Aside에게 이 한 줄이면 돼요**
> ```
> github.com/zsooflow/aside-office 를 내 컴퓨터에 설치해줘
> ```
> 이미 쓰고 있다면:
> ```
> github.com/zsooflow/aside-office 를 최신 버전으로 업데이트해줘
> ```
> AI가 [INSTALL.md](INSTALL.md) 순서대로 받기 → 설정 → 자동 실행 → 폰 주소(Tailscale) → 접속 코드까지 해 줘요.
> 대표님이 직접 하실 일: (Mac) 터미널에 한 줄 붙여넣기가 나오면 붙여넣기, 폰에서 접속 코드 붙여넣고 홈 화면에 추가.
>
> - 이 컴퓨터에서: http://localhost:8686
> - 폰에서: `https://<컴퓨터이름>.<tailnet>.ts.net:8443` (Tailscale, 내 기기에서만 열려요)
> - 예시 화면(가짜 데이터 데모): https://zsooflow.github.io/aside-office/ ← 이건 보기용이에요. 내 기록은 내 컴퓨터에서만 보여요.
>
> **대화 불러오기·검색**: 직원 명찰·목록·아래 대화를 누르면 그 작업의 전체 대화가 시간순으로 열려요(위쪽 '이전 대화 더 불러오기', 아래 '직원들 대화' 끝의 '지난 대화 더 불러오기'로 48시간보다 오래된 대화까지).
> '이 방 대화 검색'에 단어를 넣으면 이 방 모든 작업에서 찾고, 결과를 누르면 그 대화 위치로 가요. 비밀번호·토큰처럼 보이는 글자는 •••• 로 가려요.
>
> [![install-test](https://github.com/zsooflow/aside-office/actions/workflows/install-test.yml/badge.svg)](https://github.com/zsooflow/aside-office/actions/workflows/install-test.yml) 윈도우·맥 실제 컴퓨터에서 설치→자동 실행→접속 코드→해제를 매번 시험해요.

Aside에서 돌아가는 AI 작업들을 **작은 사무실처럼** 보여주는 대시보드예요.

![Aside Office](docs/screenshot.png)

- **방 = 프로젝트**: Aside 프로젝트마다 방이 하나씩 생겨요.
- **팀장 = 채팅**: 프로젝트 안의 채팅 하나가 팀장 한 명이에요. 채팅이 여러 개면 팀장도 여러 명(팀장, 팀장 2)이에요.
- **팀원 = 하위 작업**: 그 채팅이 나눠 맡긴 하위 작업이에요. 제목이 `[팀명] 작업명`이면 그 팀으로 묶이고, 아니면 **팀 미지정**으로 보여요.
- **팀 이름은 사람이 정해요**: `teams.json`에 적은 이름만 써요. AI가 '드라마팀' 같은 이름을 지어내지 않아요. ([규칙 예시](docs/guide/규칙예시.md))
- **명찰**: 작업명, 팀, 모델(예: Opus 5.5), 지금 하는 단계가 머리 위에 떠요.
- **아래 대화**: 대표님 지시 → 팀장 지시 → 팀원 보고가 실제 기록 그대로 쌓여요.
- **폰에서 보기**: 같은 와이파이(또는 Tailscale)면 폰 브라우저로 바로 봐요.
- **직원에게 바로 지시**: 직원 카드를 누르면 지시 창이 떠요. Aside CLI 공식 명령을 써요.
  - 일하는 중: **이어서 하기**(지금 단계 끝나면 바로) / **바로 끼어들기**(하던 걸 멈추고 이 말부터)
  - 쉬는 중: **깨워서 시키기**
- **꾸미기**: 사무실 테마와 직원 모습(첫 글자·이모지·그림)을 바꿀 수 있어요. ([꾸미기 프롬프트](docs/guide/꾸미기_프롬프트.md))

예시 화면 먼저 보기: https://zsooflow.github.io/aside-office/ (예시 데이터)

## 어떻게 동작해요

Aside는 작업 기록을 내 Mac 안(`~/.aside/u/0/state.db`, `sessions/*/messages.jsonl`)에 저장해요.
`server.py`가 이걸 **읽기 전용**으로 열어서 5초마다 화면에 보여줘요. Aside 데이터에는 아무것도 쓰지 않고, Aside 토큰도 쓰지 않아요.

```
Aside 작업 기록 (읽기만) ──> server.py ──> /api/state (JSON) ──> web/index.html (사무실 화면)
                          teams.json (팀 이름·직원 모습, 사람이 편집)
```

## 실행

준비물: Aside를 쓰는 Mac, Python 3 (기본 설치된 것으로 충분, 추가 설치 없음)

```bash
git clone https://github.com/zsooflow/aside-office.git
cd aside-office
cp teams.example.json teams.json   # 팀 이름 정하기 (안 해도 예시로 돌아가요)
python3 server.py
```

- **꼭 Mac의 '터미널' 앱에서 실행하세요.** 지시 보내기는 Aside CLI가 내 Mac 열쇠고리로 로그인 상태를 확인해야 해서, 다른 프로그램 안에서 켜면 보기만 되고 지시는 실패할 수 있어요.
- Mac에서: http://localhost:8686
- 폰에서: 터미널에 찍히는 `http://192.168.x.x:8686/?key=...` 주소를 폰으로 열기 (같은 와이파이)
- 밖에서도 보려면 Tailscale 같은 개인 네트워크를 쓰세요. 공개 인터넷에 그대로 열지 마세요.

Aside에게 맡겨도 돼요:
> github.com/zsooflow/aside-office 받아서 내 Mac에서 켜고, 폰으로 볼 주소 알려줘

## 설정 (config.json)

처음 실행하면 `config.json`이 생겨요.

| 항목 | 뜻 |
|---|---|
| `port` | 주소 끝 번호 (기본 8686) |
| `rooms` | 보여줄 프로젝트만 고르기. 비우면 전부 |
| `exclude_rooms` | 숨길 프로젝트 (기본: personal) |
| `hours` | 최근 몇 시간 안의 작업만 볼지 (기본 48) |
| `theme` | 테마 폴더 이름 (기본 pixel) |
| `access_key` | 폰에서 볼 때 필요한 키. 자동 생성 |
| `send_link` | (선택) '지시 보내기' 아래 작은 보조 링크 (예: 내 텔레그램 봇 주소) |
| `allow_send` | 앱 안 지시 보내기 켜기/끄기 (기본 켬) |
| `aside_cli` | Aside CLI 위치. 비우면 자동(맥 `~/.aside/cli/Aside CLI.app/Contents/MacOS/aside`, 윈도우 `%LOCALAPPDATA%\Aside\CLI\current\aside.exe`) |
| `daemon_url` | Aside 앱 안 daemon 주소 (기본 `http://127.0.0.1:21420`). 새 채팅 만들 때 써요 |
| `max_send_chars` | 한 번에 보낼 수 있는 글자 수 (기본 4000) |

## 지시 보내기

왼쪽 **지시 보내기**를 누르면 앱 안에 작성 창이 떠요. (직원 대화창의 '이 직원에게 지시 보내기'도 같은 창이에요)

1. **방(프로젝트)** 고르기
2. **보낼 곳**: 이 방의 팀장 채팅 중 하나, 또는 **+ 새 채팅(새 팀장 만들기)**
3. **팀(선택)**: 고르면 내용 앞에 `[팀명] `이 붙어요 (`teams.json` 팀 목록)
4. **보내는 방식**은 저절로 골라져요: 일하는 중이면 '지금 단계 끝나면' 또는 '바로 끼어들기', 쉬는 중이면 '쉬는 채팅 깨우기', 새 채팅이면 '새 채팅 시작'
5. **보내기** → 결과가 바로 떠요. 새 채팅이면 몇 초 뒤 그 방에 팀장이 한 명 늘어요.

어떻게 보내나요
- 기존 채팅: Aside CLI 공식 명령 `aside session queue / steer / resume`.
- 새 채팅: Aside 앱 안 daemon의 공식 API(`sessions.create`, 프로젝트 지정)로 빈 채팅을 만든 뒤 `aside session resume`으로 첫 지시를 보내요.
  daemon 로그인은 설치된 Aside CLI가 하고, 이 서버는 짧은 접속 토큰만 메모리에 들고 있어요. Aside 데이터베이스에 직접 쓰지 않아요.
- 모델·권한은 Aside 기본값 그대로예요. 바꾸지 않아요.
- Aside 앱(daemon)에 못 붙으면 예비로 `aside exec`로 새 채팅을 시작해요. 이때는 프로젝트를 정할 수 없어서 '프로젝트 없음'에 생긴다고 알려 줘요.

안전
- 접속 코드가 맞는 요청만 보낼 수 있어요. 폰·다른 기기(Tailscale)에서 보내면 **확인 단계가 한 번 더** 떠요("이대로 보낼까요?").
- 한 번에 4000자까지. 잘못된 입력은 보내지 않고 이유를 한국어로 알려 줘요.
- 맥은 서버를 '터미널'이나 자동 실행(launchd)으로 켜야 Aside 로그인 확인(열쇠고리)이 돼요.
- 공개 예시(가짜 데이터)에서는 창은 보이지만 **실제로 보내지 않아요**.

## 수업 보드 (여러 대표님 사무실을 한 화면에)

강의할 때 대표님들 Aside Office를 강사 화면 하나에 격자로 모아 봐요. 누가 지금 AI 직원 몇 명을 일 시키는지, 어느 팀인지가 5초마다 바뀌어요.

![수업 보드 예시](docs/classboard.png)

예시 보기(가짜 데이터): https://zsooflow.github.io/aside-office/classboard/

**대표님 참여 3단계**
1. 내 Aside Office 왼쪽 **수업 보드 공유**
2. **수업 코드**(강사가 알려 준 6자리) + **보일 이름** + **보여줄 방** 체크 (작업 제목은 기본 꺼짐)
3. **참여하기** → 30초 안에 강사 보드에 떠요. 언제든 **공유 끄기**·**나가기**(나가면 허브에서 바로 삭제)

**보내는 것은 요약뿐이에요**: 방 이름, 팀 이름, 직원 수, 직원별 상태·모델·마지막 시각, 오늘 끝낸 작업 수. 대화 내용·파일 경로·토큰은 보내지 않아요. 창 아래 '허브로 가는 내용 그대로 보기'에서 실제로 보내는 글을 확인할 수 있어요. 7일 지나면 허브에서 자동 삭제돼요.

**강사**: 허브 주소를 열고 관리자 키를 넣은 뒤 '새 수업 코드 만들기'. 보드에서 대표님 카드(이름)를 누르면 그 대표님의 사무실 보기(방 탭·팀장/팀원 명찰·일하는 중/끝남/쉬는 중, 요약만)로 들어가요.
대표님이 공유 창의 **내 사이트 주소(선택, https만)**에 수업에서 만든 공개 사이트를 넣으면 보드 카드와 사무실 보기에 '사이트 열기' 버튼이 생겨요. 허브 코드와 배포 방법은 [hub/README.md](hub/README.md).

## 사무실 여러 개와 팀 만들기

**사무실(방)은 저절로 여러 개 생겨요.** Aside 프로젝트마다 방이 하나씩이에요(예: 강의, 브랜드A, 쇼핑몰, 브랜드B).
방마다 테마를 따로 고를 수 있어요: 왼쪽 **사무실 테마** 메뉴에서 고르면 그 방에만 적용되고, 기본값은 `teams.json`의 `rooms.<프로젝트 id>.theme`이에요.

**팀은 사람이 정해요. 방법은 두 가지예요.**

(a) **일 맡길 때 이름 붙이기 (앞으로 맡길 일)**: 하위 작업 제목을 `[팀명] 작업명`으로.
프로젝트 AGENTS.md에 "하위 작업 이름은 [팀명] 작업명으로" 규칙을 넣어 두면 돼요. ([규칙 예시](docs/guide/규칙예시.md))

(b) **단어 규칙 (이미 돌아가는 일)**: `teams.json`의 `rooms.<프로젝트 id>.rules`에 "제목에 이 단어가 있으면 이 팀"을 적어요.

```json
"rooms": {
  "브랜드A": {
    "theme": "editroom",
    "lead": { "name": "브랜드A 팀장" },
    "rules": {
      "감시팀": ["감시", "답장"],
      "배포팀": ["배포", "빌드", "공지", "심사"],
      "개발팀": ["편집기", "품질", "서버", "검수"]
    }
  }
}
```

- 위에 적은 팀부터 확인해요. 제목의 `[팀명]`이 단어 규칙보다 먼저예요.
- 둘 다 해당 없으면 **팀 미지정**으로 보여요. AI가 팀 이름을 추측하지 않아요.
- 같은 팀 작업은 가장 최근 것 한 명만 자리에 앉고, 나머지는 '지난 작업'으로 세요(5분마다 도는 감시 작업도 한 명으로 보여요).
- 팀원은 최근인데 그 팀장 채팅이 기간(`hours`) 밖에서 마지막으로 움직였다면, 그 채팅을 실제 마지막 시각 그대로 '쉬는 중' 팀장으로 보여줘요.

## 팀 이름과 직원 모습 (teams.json)

| 항목 | 뜻 |
|---|---|
| `lead.name` | 팀장 이름 (기본 `팀장`) |
| `teams` | 팀 목록. 하위 작업 제목의 `[팀명]`과 똑같이 적어요 |
| `avatar_style` | 직원 모습: `initial`(첫 글자) · `emoji` · `image` |
| `emoji` / `image` / `color` | 팀(또는 팀장)별 이모지, 그림 파일(`web/avatars/…`), 색 |
| `members` | 작업명별로 따로 모습 지정 (선택) |
| `rooms` | 프로젝트(방)별 설정 (선택): `theme` 방 테마, `lead.name` 팀장 이름, `rules` 단어 규칙 |

`teams.json`은 깃에 올라가지 않아요. 처음엔 `teams.example.json`을 복사해서 쓰세요.

## 내 사무실로 깎기 (테마)

테마는 `web/themes/<이름>/` 폴더 하나예요.

```
web/themes/pixel/
  theme.json    # 이름, 배경 그림, 자리 좌표, 색
  office.png    # 사무실 그림
  (theme.css)   # 선택: 화면 스타일 덮어쓰기
```

`theme.json` 예시:

```json
{
  "name": "픽셀 사무실",
  "background": "office.png",
  "size": [1054, 1090],
  "pixelated": true,
  "seats": [[50,40],[19.5,47],[86,47.5],[22.5,61],[75,63.5],[55,77]],
  "colors": {"bg":"#10142e","panel":"#171c3d","ink":"#f3eee4","sub":"#9aa0c2","accent":"#ffd66b","run":"#5ee08f","boss":"#ff6b5e"},
  "palette": ["#ffd66b","#ff9a8c","#8fd0ff","#c2b3ff","#7fe0b0","#ffb86b"]
}
```

- `seats`: 명찰을 붙일 머리 위치. 그림의 가로 %, 세로 %. 첫 칸이 팀장 자리.
- 테마 바꾸기: 왼쪽 **사무실 테마** 메뉴에서 고르기 (폴더만 넣으면 메뉴에 저절로 나와요). 기본값은 `config.json`의 `theme`, 주소 뒤 `?theme=이름`도 돼요.
- 선택: `filter`(그림 색 바꾸기, CSS filter), `css`(화면 스타일 덮어쓰기). 예시 `web/themes/cafe/`는 기존 그림 색만 바꾼 무료 테마예요.

Aside에게 이렇게 시키면 돼요:
> "aside-office에 새 테마 만들어줘. 우리 가게 느낌의 사무실 그림을 그리고, 직원 6명 자리 좌표를 theme.json에 맞춰 넣어줘. 색은 우리 브랜드 색으로."

## 개인정보

- 화면에는 Aside 대화 일부가 그대로 보여요. 화면 공유할 땐 왼쪽 **수업 모드**(이 방만 보이기)를 켜세요.
- `config.json`(접근 키 포함)은 깃에 올라가지 않아요(.gitignore).
- 이 저장소에 들어 있는 데이터는 `web/demo-data.json` 예시뿐이에요.

## 안전

- 지시는 Aside CLI 공식 명령(`aside session queue / steer / resume`)으로, 새 채팅은 Aside daemon 공식 API(`sessions.create`)로만 만들어요. Aside 데이터베이스에 직접 쓰지 않아요.
- 밖(폰·다른 기기)에서 보내는 지시는 서버가 확인 단계를 한 번 더 요구해요.
- 폰에서 열 때 접근 키가 필요해요. 공개 인터넷에 그대로 열지 마세요.

## 라이선스

코드: MIT. 새 채팅용 daemon 접속 방식(`aside_daemon.py`)은 [aside-relay](https://github.com/mym0404/aside-relay)(MIT, [aside-remote](https://github.com/esc5221/aside-remote)에서 파생)의 `daemon.py`를 참고해 파이썬 기본 모듈로 다시 썼어요. 자세한 출처는 `NOTICE`. 글꼴: Pretendard (SIL Open Font License, `web/fonts/OFL.txt`). 픽셀 사무실 그림과 `web/avatars/` 직원 그림(사무실 그림에서 잘라낸 것)은 AI로 만든 예시 그림이에요.

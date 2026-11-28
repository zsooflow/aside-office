# Aside 사무실 (aside-office)

Aside에서 돌아가는 AI 작업들을 **사무실처럼** 보여주는 대시보드예요.

![Aside 사무실](docs/screenshot.png)

- **방 = 프로젝트**: Aside 프로젝트마다 방이 하나씩 생겨요.
- **팀 = 채팅**: 프로젝트 안의 채팅 하나가 팀 하나예요. 채팅이 팀장이고, 그 채팅이 나눠 맡긴 하위 작업이 팀원이에요. 채팅이 여러 개면 팀이 여러 개예요.
- **명찰**: 이름(맡긴 작업명), 팀장/팀원, 모델(예: Opus 5.5)이 붙어요.
- **직원 = 작업**: 대표님이 대화하는 작업이 팀장, 팀장이 나눠 준 하위 작업이 팀원이에요.
- **머리 위 명찰**: 누가 무슨 역할이고, **지금 이 순간 무슨 단계를 하고 있는지**가 떠요. (예: "Higgsfield 생성 확인")
- **아래 대화**: 대표님 지시 → 팀장 지시 → 팀원 보고가 실제 기록 그대로 쌓여요.
- **폰에서 보기**: 같은 와이파이(또는 Tailscale)면 폰 브라우저로 바로 봐요. 텔레그램 중계보다 빠르고, 에이전트가 일하는 중이어도 언제든 상황을 볼 수 있어요.
- **직원에게 바로 지시**: 직원 카드를 누르면 지시 창이 떠요. Aside CLI 공식 명령을 써요.
  - 일하는 중: **이어서 하기**(지금 단계 끝나면 바로) / **바로 끼어들기**(하던 걸 멈추고 이 말부터)
  - 쉬는 중: **깨워서 시키기**

예시 화면 먼저 보기: https://zsooflow.github.io/aside-office/ (예시 데이터)

## 어떻게 동작해요

Aside는 작업 기록을 내 Mac 안(`~/.aside/u/0/state.db`, `sessions/*/messages.jsonl`)에 저장해요.
`server.py`가 이걸 **읽기 전용**으로 열어서 5초마다 화면에 보여줘요. Aside 데이터에는 아무것도 쓰지 않고, Aside 토큰도 쓰지 않아요.

```
Aside 작업 기록 (읽기만) ──> server.py ──> /api/state (JSON) ──> web/index.html (사무실 화면)
```

## 실행

준비물: Aside를 쓰는 Mac, Python 3 (기본 설치된 것으로 충분, 추가 설치 없음)

```bash
git clone https://github.com/zsooflow/aside-office.git
cd aside-office
python3 server.py
```

- **꼭 Mac의 '터미널' 앱에서 실행하세요.** 지시 보내기는 Aside CLI가 내 Mac 열쇠고리로 로그인 상태를 확인해야 해서, 다른 프로그램 안에서 켜면 보기만 되고 지시는 실패할 수 있어요.
- Mac에서: http://localhost:8686
- 폰에서: 터미널에 찍히는 `http://192.168.x.x:8686/?key=...` 주소를 폰으로 열기 (같은 와이파이)
- 밖에서도 보려면 Tailscale 같은 개인 네트워크를 쓰세요. 공개 인터넷에 그대로 열지 마세요.

Aside에게 맡겨도 돼요:
> "github.com/zsooflow/aside-office 받아서 내 Mac에서 켜고, 폰으로 볼 주소 알려줘"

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
| `send_link` | 왼쪽 아래 링크 버튼 (예: 내 텔레그램 봇 주소) |
| `allow_send` | 직원 카드에서 지시 보내기 켜기/끄기 (기본 켬) |
| `aside_cli` | Aside CLI 위치 (기본: ~/.aside/cli/Aside CLI.app/Contents/MacOS/aside) |
| `team_rules` | 작업 제목에 들어간 단어로 팀 이름 정하기 (예: "드라마" → 드라마팀) |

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
- 테마 바꾸기: `config.json`의 `theme`을 바꾸거나 주소 뒤에 `?theme=이름`

Aside에게 이렇게 시키면 돼요:
> "aside-office에 새 테마 만들어줘. 우리 가게 느낌의 사무실 그림을 그리고, 직원 6명 자리 좌표를 theme.json에 맞춰 넣어줘. 색은 우리 브랜드 색으로."

## 개인정보

- 화면에는 Aside 대화 일부가 그대로 보여요. 화면 공유할 땐 왼쪽 **수업 모드**(이 방만 보이기)를 켜세요.
- `config.json`(접근 키 포함)은 깃에 올라가지 않아요(.gitignore).
- 이 저장소에 들어 있는 데이터는 `web/demo-data.json` 예시뿐이에요.

## 안전

- 지시는 Aside CLI 공식 명령(`aside session queue / steer / resume`)으로만 보내요. Aside 데이터베이스에 직접 쓰지 않아요.
- 폰에서 열 때 접근 키가 필요해요. 공개 인터넷에 그대로 열지 마세요.

## 라이선스

코드: MIT. 글꼴: Pretendard (SIL Open Font License, `web/fonts/OFL.txt`). 픽셀 사무실 그림은 AI로 만든 예시 그림이에요.

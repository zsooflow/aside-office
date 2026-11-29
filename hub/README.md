# 수업 보드 허브

대표님들 Aside Office가 30초마다 보내는 **요약**을 모아, 강사가 한 화면(수업 보드)에서 보게 해 주는 작은 서버예요.

- 받는 것: 방(프로젝트) 이름, 팀 이름, 직원 수, 직원별 상태(일하는 중/끝남/쉬는 중)·모델·마지막 시각, 오늘 끝낸 작업 수, (대표님이 켰을 때만) 작업 제목 40자
- 받지 않는 것: 대화 내용, 파일 경로, 토큰, 작업 id. 허브가 허용한 칸만 남기고 나머지는 버려요(`sanitizeSummary`).
- 7일 지나면 자동으로 지워져요. 대표님이 '나가기'를 누르면 바로 지워져요. 쓰기 키는 해시만 저장해요.

## 판 두 가지 (주소·규칙 같음)

| 판 | 폴더 | 쓰임 |
|---|---|---|
| Vercel 함수 + Upstash Redis(무료 플랜) | `hub/vercel/` | 온라인 허브 (지금 쓰는 것) |
| 파이썬 (기본 모듈 + SQLite) | `hub/local_hub.py` | 시험(CI), 내 컴퓨터에서 직접 띄울 때 |

## Vercel에 배포 (무료 범위)

1. Vercel 개인 팀에서 `hub/vercel` 폴더로 프로젝트를 만들어요: `cd hub/vercel && npx vercel link` → `npx vercel deploy --prod`
2. 프로젝트 Storage → Create Database → Upstash for Redis → **Free** 플랜 → 프로젝트에 연결 (환경변수 접두어 `KV`)
3. 관리자 키를 비밀 환경변수로: `npx vercel env add ADMIN_KEY production --sensitive` (키는 내 컴퓨터 `~/.aside-office/classboard_admin_key` 에만 두고 어디에도 붙여넣지 마세요)
4. 다시 배포: `npx vercel deploy --prod`

무료 한도: Upstash Free는 한 달 50만 명령. 대표님 한 명이 '내용이 바뀔 때만 30초마다, 그대로면 2분에 한 번' 보내서 수업 한 번(20명·4시간)에 대략 수만 명령이에요.

## 주소

| 주소 | 누가 | 뜻 |
|---|---|---|
| `GET /` | 강사 | 수업 보드 화면 (관리자 키 입력) |
| `POST /api/admin/class` | 관리자 | 새 수업 코드(6자리, 7일) |
| `GET /api/admin/classes`, `GET /api/admin/board?code=` | 관리자 | 수업 목록, 보드 내용 |
| `POST /api/join` `{code,name}` | 대표님 오피스 | 참여 → 쓰기 키 |
| `PUT /api/summary` | 대표님 오피스(쓰기 키) | 요약 보내기 (10초에 한 번까지) |
| `DELETE /api/me` | 대표님 오피스(쓰기 키) | 나가기 = 삭제 |

-- 수업 보드 허브 (Cloudflare D1 / SQLite 공통)
create table if not exists classes (
  code    text primary key,          -- 수업 코드 (예: K7M2QX)
  name    text not null default '',
  created integer not null,          -- ms
  expires integer not null           -- ms, 지나면 자동 삭제
);
create table if not exists members (
  id       text primary key,
  code     text not null,
  name     text not null,
  key_hash text not null,            -- 쓰기 키는 해시만 저장
  summary  text not null default '{}',  -- 요약만 (허브가 허용한 칸만 남겨서 저장)
  joined   integer not null,
  updated  integer not null
);
create index if not exists members_code on members(code);

-- TASK #343 1단계: 폰 알림(KB스타뱅킹 출금) 받은 기록. 테스트 프로젝트에서 먼저 실행한다.
-- 계좌번호·잔액·알림 원문은 저장하지 않는다. 되돌리기: notify_inbox_rollback.sql
begin;

create table if not exists public.notify_inbox (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null,                 -- 알림을 보낸 폰 주인 (Edge Function 이 넣음)
  year        int  not null,
  month       int  not null,
  day         int  not null,
  hhmm        text not null,                 -- 알림 시각 'HH:MM'
  amount      int  not null,
  description text,                          -- 받는이/가맹점
  kind        text,                          -- 거래구분 (예: 스마트폰출금)
  status      text not null default 'pending'
              check (status in ('pending', 'done', 'skipped', 'self')),
  tx_id       uuid,                          -- 가계부에 넣은 행 (done 일 때)
  dedupe_key  text not null unique,          -- 같은 알림 두 번 방지
  created_at  timestamptz not null default now()
);

create index if not exists notify_inbox_status_idx on public.notify_inbox (status);

alter table public.notify_inbox enable row level security;
create policy family_all on public.notify_inbox for all to authenticated
  using ((select private.is_family())) with check ((select private.is_family()));

revoke truncate on table public.notify_inbox from anon, authenticated;

commit;

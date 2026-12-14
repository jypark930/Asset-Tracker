-- notify_inbox.sql 되돌리기. 가계부(transactions)에 이미 넣은 행은 지우지 않는다.
begin;
drop table if exists public.notify_inbox;
commit;

// TASK #343 1단계: 폰(MacroDroid)이 보낸 KB스타뱅킹 출금 알림을 받아 notify_inbox 에 적고,
// 구분을 골랐으면 가계부(transactions)에도 넣는다. 문구 규칙: TASK342 (입금 알림은 건너뜀).
// 비밀값은 Supabase 대시보드 Edge Function Secrets 에만 둔다:
//   NOTIFY_KEY (폰 전용 키), NOTIFY_USER_ID (폰 주인 user_id), NOTIFY_SELF_NAMES (본인 이름들, 쉼표로)
import { createClient } from "jsr:@supabase/supabase-js@2";

const CATEGORIES = ["외식비", "식비", "생필품비", "간식비", "준영점심", "아가 식비", "아가 생필품비", "아가 용품/의류비", "아가 병원/의료비", "아가 활동/교육비", "의료비", "문화비", "경조비"];

const BODY_RE = /^(\S+)님\s+(\d{1,2})\/(\d{1,2})\s+(\d{1,2}):(\d{2})\s+([\d*\-]+)\s+(.+?)\s+(\S*(입금|출금))\s+([\d,]+)\s+잔액([\d,]+)$/;
const TITLE_RE = /^(입금|출금)\s+([\d,]+)원$/;

function reply(text: string, status = 200) {
  return new Response(text, { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });
}

function sameKey(a: string, b: string) {
  if (!a || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return reply("POST 만 받습니다", 405);
  if (!sameKey(req.headers.get("x-notify-key") ?? "", Deno.env.get("NOTIFY_KEY") ?? "")) return reply("키가 맞지 않습니다", 401);

  let input: { title?: string; body?: string; category?: string; action?: string };
  // 폰 매크로는 알림 글의 줄바꿈을 그대로 넣어 보낸다 → 띄어쓰기로 바꾼 뒤 읽는다.
  try { input = JSON.parse((await req.text()).replace(/[\u0000-\u001f]+/g, " ")); } catch { return reply("형식 오류", 400); }

  const title = (input.title ?? "").trim();
  const body = (input.body ?? "").replace(/\s+/g, " ").trim();
  const t = TITLE_RE.exec(title);
  const m = BODY_RE.exec(body);
  if (!t || !m) return reply("알 수 없는 알림, 기록 안 함");
  const [, , mm, dd, hh, mi, , whoRaw, kind, dir, amtRaw] = m;
  const amount = parseInt(amtRaw.replace(/,/g, ""), 10);
  if (t[1] !== dir || parseInt(t[2].replace(/,/g, ""), 10) !== amount) return reply("제목과 본문이 달라 기록 안 함");
  if (dir === "입금") return reply("입금 알림, 기록 안 함");

  // 연도는 알림에 없음 → 받은 날(한국 시각)의 연도. 12월 알림이 1월에 오면 전년도.
  const now = new Date(Date.now() + 9 * 3600 * 1000);
  const month = parseInt(mm, 10), day = parseInt(dd, 10);
  const year = now.getUTCFullYear() - (month === 12 && now.getUTCMonth() === 0 ? 1 : 0);
  if (month < 1 || month > 12 || day < 1 || day > new Date(Date.UTC(year, month, 0)).getUTCDate()) return reply("날짜 오류, 기록 안 함");

  const who = whoRaw.trim();
  const hhmm = `${hh.padStart(2, "0")}:${mi}`;
  const selfNames = (Deno.env.get("NOTIFY_SELF_NAMES") ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  const isSelf = selfNames.some((n) => who.includes(n));
  // 폰 선택창에서 고른 글을 그대로 받는다: "건너뛰기" = 건너뜀, "나중에…"·빈칸 = 앱에서 고르기
  const catRaw = (input.category ?? "").trim();
  const skip = input.action === "skip" || catRaw === "건너뛰기";
  const category = skip || catRaw.startsWith("나중에") ? "" : catRaw;
  if (category && !CATEGORIES.includes(category)) return reply("없는 구분입니다", 400);

  const status = isSelf ? "self" : skip ? "skipped" : "pending";
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const userId = Deno.env.get("NOTIFY_USER_ID")!;

  const { data: row, error } = await db.from("notify_inbox").insert({
    user_id: userId, year, month, day, hhmm, amount, description: who, kind, status,
    dedupe_key: `${year}-${month}-${day} ${hhmm}|${amount}|${who}`,
  }).select("id").single();
  if (error) {
    if (error.code === "23505") return reply("이미 받은 알림");
    return reply("저장 실패", 500);
  }
  if (status === "self") return reply("내 계좌 이동, 기재 안 함");
  if (status === "skipped") return reply("건너뜀");
  if (!category) return reply(`${who} ${amount.toLocaleString()}원 → 앱 가계부에서 구분을 골라 주세요`);

  const { data: tx, error: txErr } = await db.from("transactions").insert({
    user_id: userId, year, month, day, amount, description: who, category,
  }).select("id").single();
  if (txErr) return reply("가계부 저장 실패, 앱에서 다시 골라 주세요", 500);
  await db.from("notify_inbox").update({ status: "done", tx_id: tx.id }).eq("id", row.id);
  return reply(`${month}/${day} ${category} ${amount.toLocaleString()}원 기재함`);
});

// TASK #343 1단계: 폰(MacroDroid)이 보낸 KB스타뱅킹 출금 알림을 받아 notify_inbox 에 적고,
// 구분을 골랐으면 가계부(transactions)에도 넣는다. 문구 규칙: TASK342 (입금 알림은 건너뜀).
// 비밀값은 Supabase 대시보드 Edge Function Secrets 에만 둔다:
//   NOTIFY_KEY (폰 전용 키), NOTIFY_USER_ID (폰 주인 user_id), NOTIFY_SELF_NAMES (본인 이름들, 쉼표로)
import { createClient } from "jsr:@supabase/supabase-js@2";

const CATEGORIES = ["외식비", "식비", "생필품비", "간식비", "준영점심", "아가 식비", "아가 생필품비", "아가 용품/의류비", "아가 병원/의료비", "아가 활동/교육비", "의료비", "문화비", "경조비"];

const BODY_RE = /^(\S+)님\s+(\d{1,2})\/(\d{1,2})\s+(\d{1,2}):(\d{2})\s+([\d*\-]+)\s+(.+?)\s+(\S*(입금|출금))\s+([\d,]+)\s+잔액([\d,]+)$/;
const TITLE_RE = /^(입금|출금)\s+([\d,]+)원$/;
// 케이뱅크 알림: "출금 4원 홍길동 | MY입출금통장(1234) 잔액 0원"
const KBANK_RE = /(입금|출금)\s+([\d,]+)원\s+(.+?)\s*\|\s*.+?\(\d{4}\)\s*잔액\s*[\d,]+원/;

// 고정비 규칙: 받는이·거래구분이 맞으면 선택창에서 뭘 골랐든 가계부 대신 재무현황 고정비(fixed_costs) 칸에 적는다.
const FIXED_RULES = [
  { who: /^LGU\+/, kind: "지로출금", field: "junyoung_phone", label: "준영 휴대폰" },
];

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
  const now = new Date(Date.now() + 9 * 3600 * 1000);
  let mm: string, dd: string, hh: string, mi: string, whoRaw: string, kind: string, dir: string, amount: number;
  if (t && m) {
    [, , mm, dd, hh, mi, , whoRaw, kind, dir] = m;
    amount = parseInt(m[10].replace(/,/g, ""), 10);
    if (t[1] !== dir || parseInt(t[2].replace(/,/g, ""), 10) !== amount) return reply("제목과 본문이 달라 기록 안 함");
  } else {
    // 케이뱅크: 날짜·시간이 알림에 없음 → 받은 때(한국 시각)로 적는다. 제목·내용이 어떻게 나뉘어 와도 읽는다.
    const k = KBANK_RE.exec(`${title} ${body}`);
    if (!k) return reply("알 수 없는 알림, 기록 안 함");
    dir = k[1]; amount = parseInt(k[2].replace(/,/g, ""), 10); whoRaw = k[3]; kind = `케이뱅크${dir}`;
    mm = String(now.getUTCMonth() + 1); dd = String(now.getUTCDate());
    hh = String(now.getUTCHours()); mi = String(now.getUTCMinutes()).padStart(2, "0");
  }
  if (dir === "입금") return reply("입금 알림, 기록 안 함");

  // 연도는 알림에 없음 → 받은 날(한국 시각)의 연도. 12월 알림이 1월에 오면 전년도.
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
  const fixed = isSelf ? undefined : FIXED_RULES.find((r) => r.who.test(who) && r.kind === kind);
  if (!fixed && category && !CATEGORIES.includes(category)) return reply("없는 구분입니다", 400);

  const status = isSelf ? "self" : fixed ? "pending" : skip ? "skipped" : "pending";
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
  if (fixed) {
    // 그달 행이 있으면 그 칸만 고치고, 없으면 전월 값을 예상치로 옮겨 새 행을 만든다(화면의 '예상'과 같은 값).
    const stamp = { updated_by: "폰 알림", updated_at: new Date().toISOString() };
    const { data: cur, error: curErr } = await db.from("fixed_costs").select("id, confirmed_fields, updated_by").eq("year", year).eq("month", month).limit(1);
    let fcErr = curErr;
    if (!fcErr && cur!.length) {
      const cf: string[] = Array.isArray(cur![0].confirmed_fields) ? cur![0].confirmed_fields : [];
      const patch: Record<string, unknown> = { [fixed.field]: amount, ...stamp };
      // 예전 '시스템' 행은 모든 칸이 확정으로 읽히므로 그대로 둔다.
      if (cf.length || cur![0].updated_by !== "시스템") { patch.confirmed_fields = [...new Set([...cf, fixed.field])]; } else { delete patch.updated_by; }
      fcErr = (await db.from("fixed_costs").update(patch).eq("id", cur![0].id)).error;
    } else if (!fcErr) {
      const py = month === 1 ? year - 1 : year, pm = month === 1 ? 12 : month - 1;
      const { data: prev, error: prevErr } = await db.from("fixed_costs").select("*").eq("year", py).eq("month", pm).limit(1);
      fcErr = prevErr;
      if (!fcErr) {
        const base: Record<string, unknown> = { user_id: userId, ...(prev![0] ?? {}) };
        for (const k of ["id", "created_at", "updated_at", "updated_by", "confirmed_fields"]) delete base[k];
        fcErr = (await db.from("fixed_costs").insert({ ...base, year, month, [fixed.field]: amount, confirmed_fields: [fixed.field], ...stamp })).error;
      }
    }
    if (fcErr) return reply("재무현황 저장 실패, 앱에서 직접 넣어 주세요", 500);
    await db.from("notify_inbox").update({ status: "done" }).eq("id", row.id);
    return reply(`${month}/${day} ${fixed.label} ${amount.toLocaleString()}원 → 재무현황 고정비에 기재함`);
  }
  if (status === "skipped") return reply("건너뜀");
  if (!category) return reply(`${who} ${amount.toLocaleString()}원 → 앱 가계부에서 구분을 골라 주세요`);

  const { data: tx, error: txErr } = await db.from("transactions").insert({
    user_id: userId, year, month, day, amount, description: who, category,
  }).select("id").single();
  if (txErr) return reply("가계부 저장 실패, 앱에서 다시 골라 주세요", 500);
  await db.from("notify_inbox").update({ status: "done", tx_id: tx.id }).eq("id", row.id);
  return reply(`${month}/${day} ${category} ${amount.toLocaleString()}원 기재함`);
});

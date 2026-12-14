"""
utils/db.py
Supabase DB CRUD 유틸리티 - 엑셀 구조 기반
"""
import streamlit as st
from datetime import datetime, timezone
from utils.auth import get_supabase_client, get_current_user, get_current_user_email
from utils.ui import now_kst
from utils.fin import merge_month

PAGE = 1000  # Supabase 가 한 번에 돌려주는 최대 행 수 (B9)


def _fetch_all(make_query) -> list:
    """1000행씩 나눠 끝까지 읽는다 (B9: 예전엔 1000행에서 잘렸다). id 순서로 받아 쪽이 겹치거나 빠지지 않게 한다."""
    rows, start = [], 0
    while True:
        part = make_query().order("id").range(start, start + PAGE - 1).execute().data or []
        rows += part
        if len(part) < PAGE:
            return rows
        start += PAGE

CATEGORIES = ["외식비", "식비", "생필품비", "간식비", "준영점심", "아가 식비", "아가 생필품비", "아가 용품/의류비", "아가 병원/의료비", "아가 활동/교육비", "의료비", "문화비", "경조비"]

FIXED_COST_LABELS = {
    "loan_payment":       "대출 상환액",
    "rent":               "빌라 월세",
    "maintenance_fee":    "빌라 관리비",
    "car_tax":            "차량세",
    "car_wash":           "세차비",
    "car_insurance":      "차량 보험",
    "driver_insurance":   "운전자 보험",
    "health_insurance":   "실손 보험",
    "cancer_insurance":   "암 보험",
    "fetal_insurance":    "태아/어린이 보험",
    "baby_health_insurance": "애기 실손보험",
    "junyoung_phone":     "준영 통신비",
    "jiyun_phone":        "지윤 통신비",
    "internet":           "인터넷 비용",
    "junyoung_transport": "준영 교통비",
    "jiyun_transport":    "지윤 교통비",
    "fuel":               "차량 유류비",
    "hipass":             "하이패스",
    "junyoung_club":      "준영 모임통장",
    "jiyun_club":         "지윤 모임통장",
    "junyoung_parents":   "준영 부모님 용돈",
    "jiyun_parents":      "지윤 부모님 용돈",
    "coupang":            "쿠팡 와우",
    "youtube":            "유튜브",
    "naver":              "네이버 멤버십",
    "antigravity":        "AI서비스",
    "junyoung_savings1":  "준영 청년희망적금",
    "junyoung_savings2":  "준영 주택청약적금",
    "jiyun_savings1":     "지윤 청년희망적금",
    "jiyun_savings2":     "지윤 주택청약적금",
    "junyoung_allowance": "준영 용돈",
    "jiyun_allowance":    "지윤 용돈",
}

FIXED_COST_GROUPS = {
    "🏠 주거비":    ["loan_payment", "rent", "maintenance_fee"],
    "🛡️ 보험":      ["car_insurance", "driver_insurance", "health_insurance", "cancer_insurance", "fetal_insurance", "baby_health_insurance"],
    "🚗 차량유지비": ["car_tax", "car_wash"],
    "📱 통신비":    ["junyoung_phone", "jiyun_phone", "internet"],
    "🚌 교통비":    ["junyoung_transport", "jiyun_transport", "fuel", "hipass"],
    "💬 기타":      ["junyoung_club", "jiyun_club", "junyoung_parents", "jiyun_parents"],
    "📺 구독":      ["coupang", "youtube", "naver", "antigravity"],
    "🏦 예적금":    ["junyoung_savings1", "junyoung_savings2", "jiyun_savings1", "jiyun_savings2"],
    "💸 용돈":      ["junyoung_allowance", "jiyun_allowance"],
}
INVESTMENT_ACCOUNTS = {
    "비현금성 자산": ["주택청약", "IRP", "중개형ISA", "KB"],
    "현금성 자산": ["TOSS", "총 예수금", "CMA", "업비트", "청년도약"]
}

def noncash_deposit_bucket(stock_name):
    """'총 예수금' 안의 행이 비현금성 계좌(ISA·KB)의 예수금이면 묶음 이름, 아니면 None."""
    n = str(stock_name or "").lower()
    if "isa" in n:
        return "ISA 예수금"
    if "kb" in n:
        return "KB 예수금"
    return None


def isa_deposits_by_investment(invests: list, stocks: list) -> dict:
    """총 예수금 계좌 id → (비현금성 예수금(ISA·KB) 원금, 평가액)."""
    dep_ids = {i["id"] for i in invests if i.get("account_type") == "총 예수금"}
    out = {}
    for s in stocks:
        if s.get("investment_id") in dep_ids and noncash_deposit_bucket(s.get("stock_name")):
            p, a = out.get(s["investment_id"], (0, 0))
            out[s["investment_id"]] = (p + (s.get("principal") or 0), a + (s.get("valuation") or 0))
    return out


def cash_totals(invests: list, stocks: list) -> tuple:
    """현금성 자산 (원금, 평가액). 총 예수금 안의 ISA·KB 예수금은 비현금성이라 뺀다."""
    isa = isa_deposits_by_investment(invests, stocks)
    p = a = 0
    for i in invests:
        if i.get("account_type") in INVESTMENT_ACCOUNTS["현금성 자산"]:
            ip, ia = isa.get(i["id"], (0, 0))
            p += (i.get("principal") or 0) - ip
            a += (i.get("amount") or 0) - ia
    return p, a


def _all_stocks_for(invests: list) -> list:
    ids = [i["id"] for i in invests if i.get("account_type") == "총 예수금"]
    out = []
    for k in range(0, len(ids), 100):  # URL 길이 제한 때문에 나눠서 조회
        out += get_all_investment_stocks(ids[k:k + 100])
    return out


def _uid():
    user = get_current_user()
    if not user:
        st.error("로그인이 필요합니다.")
        st.stop()
    return user.id


# ─── Transactions (변동지출) ───────────────────────────────

def get_transactions(year: int, month: int) -> list:
    client = get_supabase_client()
    rows = _fetch_all(lambda: client.table("transactions").select("*")
                      .eq("year", year).eq("month", month).neq("category", "기타 수입"))
    return sorted(rows, key=lambda r: r.get("day") or 0)

def get_other_incomes(year: int, month: int) -> list:
    client = get_supabase_client()
    rows = _fetch_all(lambda: client.table("transactions").select("*")
                      .eq("year", year).eq("month", month).eq("category", "기타 수입"))
    return sorted(rows, key=lambda r: r.get("created_at") or "")


def insert_transaction(year: int, month: int, day: int, amount: int,
                       description: str, category: str) -> bool:
    try:
        get_supabase_client().table("transactions").insert({
            "user_id": _uid(), "year": year, "month": month, "day": day,
            "amount": amount, "description": description, "category": category,
        }).execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


def update_transaction(tx_id: str, data: dict) -> bool:
    try:
        get_supabase_client().table("transactions").update(data).eq("id", tx_id).execute()
        return True
    except Exception as e:
        st.error(f"수정 실패: {e}")
        return False


def delete_transaction(tx_id: str) -> bool:
    try:
        get_supabase_client().table("transactions").delete().eq("id", tx_id).execute()
        return True
    except Exception as e:
        st.error(f"삭제 실패: {e}")
        return False


# ─── 폰 알림 받은 것 (TASK #343) ─────────────────────────

def get_notify_pending() -> list:
    """폰이 보냈지만 아직 구분을 안 고른 출금 알림"""
    client = get_supabase_client()
    rows = _fetch_all(lambda: client.table("notify_inbox").select("*").eq("status", "pending"))
    return sorted(rows, key=lambda r: (r["year"], r["month"], r["day"], r["hhmm"]))


def file_notify(row: dict, category: str) -> bool:
    """알림 1건을 가계부에 넣고 처리 끝으로 표시"""
    try:
        client = get_supabase_client()
        tx = client.table("transactions").insert({
            "user_id": _uid(), "year": row["year"], "month": row["month"], "day": row["day"],
            "amount": row["amount"], "description": row.get("description") or "", "category": category,
        }).execute().data
        client.table("notify_inbox").update({"status": "done", "tx_id": tx[0]["id"]}).eq("id", row["id"]).execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


def skip_notify(notify_id: str) -> bool:
    try:
        get_supabase_client().table("notify_inbox").update({"status": "skipped"}).eq("id", notify_id).execute()
        return True
    except Exception as e:
        st.error(f"건너뛰기 실패: {e}")
        return False


# ─── Monthly Income (월별 수입) ───────────────────────────

def get_monthly_income(year: int, month: int) -> dict:
    client = get_supabase_client()
    res = (client.table("monthly_income").select("*")
           .eq("year", year).eq("month", month).execute())
    return res.data[0] if res.data else {}


def upsert_monthly_income(year: int, month: int, data: dict, confirmed_fields: list = None) -> bool:
    try:
        existing = get_monthly_income(year, month)
        owner_id = existing.get("user_id", _uid()) if existing else _uid()
        data.update({
            "user_id":    owner_id,
            "year":       year,
            "month":      month,
            "updated_by": get_current_user_email(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        if confirmed_fields is not None:
            data["confirmed_fields"] = confirmed_fields
        get_supabase_client().table("monthly_income").upsert(
            data, on_conflict="user_id,year,month").execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


# ─── Fixed Costs (고정비) ─────────────────────────────────

def get_fixed_costs(year: int, month: int) -> dict:
    client = get_supabase_client()
    res = (client.table("fixed_costs").select("*")
           .eq("year", year).eq("month", month).execute())
    return res.data[0] if res.data else {}


def upsert_fixed_costs(year: int, month: int, data: dict, confirmed_fields: list = None) -> bool:
    try:
        existing = get_fixed_costs(year, month)
        owner_id = existing.get("user_id", _uid()) if existing else _uid()
        data.update({
            "user_id":    owner_id,
            "year":       year,
            "month":      month,
            "updated_by": get_current_user_email(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        if confirmed_fields is not None:
            data["confirmed_fields"] = confirmed_fields
        get_supabase_client().table("fixed_costs").upsert(
            data, on_conflict="user_id,year,month").execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


# ─── Utility Costs (공과금) ───────────────────────────────

def get_utility_costs(year: int, month: int) -> dict:
    client = get_supabase_client()
    res = (client.table("utility_costs").select("*")
           .eq("year", year).eq("month", month).execute())
    return res.data[0] if res.data else {}


def upsert_utility_costs(year: int, month: int, data: dict, confirmed_fields: list = None) -> bool:
    try:
        existing = get_utility_costs(year, month)
        owner_id = existing.get("user_id", _uid()) if existing else _uid()
        data.update({
            "user_id":    owner_id,
            "year":       year,
            "month":      month,
            "updated_by": get_current_user_email(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        if confirmed_fields is not None:
            data["confirmed_fields"] = confirmed_fields
        get_supabase_client().table("utility_costs").upsert(
            data, on_conflict="user_id,year,month").execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


# ─── Investments (투자 자산) ──────────────────────────────

def get_investments(year: int, month: int) -> list:
    client = get_supabase_client()
    res = (client.table("investments").select("*")
           .eq("year", year).eq("month", month)
           .order("owner").execute())
    return res.data or []


def upsert_investment(year: int, month: int, owner: str, account_type: str, principal: int, amount: int) -> bool:
    """B5: 같은 달·사람·계좌 행이 이미 있으면 누가 로그인했든 그 행을 고친다.
    예전엔 로그인한 사람 id 로 upsert 해서, 다른 가족이 저장하면 행이 하나 더 생겨 합계가 2배가 될 수 있었다."""
    try:
        client = get_supabase_client()
        found = (client.table("investments").select("id")
                 .eq("year", year).eq("month", month)
                 .eq("owner", owner).eq("account_type", account_type).execute().data or [])
        if found:
            client.table("investments").update({"principal": principal, "amount": amount})                 .eq("id", found[0]["id"]).execute()
        else:
            client.table("investments").insert({
                "user_id": _uid(), "year": year, "month": month,
                "owner": owner, "account_type": account_type,
                "principal": principal, "amount": amount,
            }).execute()
        return True
    except Exception as e:
        st.error(f"저장 실패: {e}")
        return False


# ─── Dashboard Summary ────────────────────────────────────

UTILITY_FIELDS = ["electricity", "water", "gas", "resident_tax"]


def _utility_total(utility: dict) -> int:
    """공과금 합계. 주민세 포함 (B6: 예전 대시보드는 주민세를 빼서 재무현황과 금액이 달랐다)"""
    return sum((utility.get(f) or 0) for f in UTILITY_FIELDS)


def _prev_ym(year: int, month: int) -> tuple:
    return (year, month - 1) if month > 1 else (year - 1, 12)


def get_monthly_summary(year: int, month: int) -> dict:
    py, pm = _prev_ym(year, month)
    income_raw  = get_monthly_income(year, month)
    fixed_raw   = get_fixed_costs(year, month)
    utility_raw = get_utility_costs(year, month)
    # B7: 재무현황과 똑같이, 이번 달에 없는 항목은 전월 값(예상치)으로 채워 계산한다.
    income  = merge_month(income_raw, get_monthly_income(py, pm))[0]
    fixed   = merge_month(fixed_raw, get_fixed_costs(py, pm))[0]
    utility = merge_month(utility_raw, get_utility_costs(py, pm))[0]
    txns     = get_transactions(year, month)
    invests  = get_investments(year, month)
    other_incomes = get_other_incomes(year, month)

    total_income = ((income.get("junyoung_salary") or 0) + (income.get("junyoung_bonus") or 0) +
                    (income.get("jiyun_salary") or 0)    + (income.get("jiyun_incentive") or 0) +
                    sum((item.get("amount") or 0) for item in other_incomes))

    total_variable = sum((t.get("amount") or 0) for t in txns)
    
    category_totals = {}
    for t in txns:
        cat = t.get("category", "기타")
        category_totals[cat] = category_totals.get(cat, 0) + (t.get("amount") or 0)

    total_fixed = sum((fixed.get(f) or 0) for f in FIXED_COST_LABELS)
    total_utility = _utility_total(utility)
    total_expense = total_fixed + total_utility + total_variable
    total_investment = sum((inv.get("amount") or 0) for inv in invests)
    total_principal = sum((inv.get("principal") or 0) for inv in invests)

    return {
        "total_income":    total_income,
        "total_variable":  total_variable,
        "total_fixed":     total_fixed,
        "total_utility":   total_utility,
        "total_expense":   total_expense,
        "net":             total_income - total_expense,
        "category_totals": category_totals,
        "total_investment": total_investment,
        "total_principal": total_principal,
        "investments":     invests,
        "income_detail":   income_raw,   # 확정 여부 확인용 원본
        "fixed_detail":    fixed_raw,
        "utility_detail":  utility_raw,
    }

# ─── Investment Stocks (주식 종목) ────────────────────────
def get_investment_stocks(investment_id: str) -> list:
    try:
        res = get_supabase_client().table("investment_stocks").select("*").eq("investment_id", investment_id).order("valuation", desc=True).execute()
        return res.data or []
    except Exception as e:
        print(f"Error fetching stocks: {e}")
        return []

def get_all_investment_stocks(investment_ids: list) -> list:
    if not investment_ids:
        return []
    try:
        c = get_supabase_client()
        rows = _fetch_all(lambda: c.table("investment_stocks").select("*").in_("investment_id", investment_ids))
        return sorted(rows, key=lambda r: -(r.get("valuation") or 0))
    except Exception as e:
        print(f"Error fetching all stocks: {e}")
        return []

def replace_investment_stocks(investment_id: str, stocks: list) -> bool:
    """종목 목록 교체. 새 행을 먼저 넣고 성공하면 옛 행을 지운다 (넣기 실패 때 기존 행 보존)."""
    client = get_supabase_client()
    try:
        old_ids = [r["id"] for r in (client.table("investment_stocks").select("id")
                   .eq("investment_id", investment_id).execute().data or []) if r.get("id")]
        if stocks:
            rows = [{**s, "investment_id": investment_id} for s in stocks]
            for r in rows:
                r.pop("id", None)
            client.table("investment_stocks").insert(rows).execute()
        if old_ids:
            client.table("investment_stocks").delete().in_("id", old_ids).execute()
        return True
    except Exception as e:
        st.error(f"종목 저장 실패: {e}")
        return False

STOCK_NUMBER_FIELDS = ("quantity", "average_price", "current_price", "principal", "valuation")


def copy_previous_month_investments(year: int, month: int) -> bool:
    """전월의 계좌·종목 '목록'만 가져온다. 금액은 모두 0 (입력 안 한 값이 전월 값으로 보이지 않게)."""
    client = get_supabase_client()
    try:
        curr_invs = get_investments(year, month)
        curr_keys = set((i["owner"], i["account_type"]) for i in curr_invs)
            
        prev_month = month - 1 if month > 1 else 12
        prev_year = year if month > 1 else year - 1
        
        prev_invs = get_investments(prev_year, prev_month)
        if not prev_invs:
            return False
            
        user_id = _uid()
        copied_any = False
        
        for p_inv in prev_invs:
            key = (p_inv["owner"], p_inv["account_type"])
            if key not in curr_keys:
                res = client.table("investments").insert({
                    "user_id": user_id, "year": year, "month": month,
                    "owner": p_inv["owner"], "account_type": p_inv["account_type"],
                    "principal": 0, "amount": 0,
                }).execute()
                
                if res.data:
                    copied_any = True
                    new_inv_id = res.data[0]["id"]
                    p_inv_id = p_inv["id"]
                    p_stocks = get_investment_stocks(p_inv_id)
                    
                    if p_stocks:
                        new_stocks = []
                        for s in p_stocks:
                            new_s = {k: v for k, v in s.items() if k not in ("id", "investment_id", "created_at")}
                            new_s.pop("updated_at", None)
                            new_s.update({f: 0 for f in STOCK_NUMBER_FIELDS})
                            new_s["investment_id"] = new_inv_id
                            new_stocks.append(new_s)
                        client.table("investment_stocks").insert(new_stocks).execute()
                        
        return copied_any
    except Exception as e:
        print(f"Error copying previous month investments: {e}")
        return False

# ─── Monthly Goals (월별 자산 목표) ──────────────────────
def get_monthly_goals(year: int) -> list:
    try:
        res = get_supabase_client().table("monthly_goals").select("*").eq("year", year).order("month").execute()
        return res.data or []
    except Exception as e:
        print(f"Error fetching monthly goals: {e}")
        return []

def get_monthly_goal(year: int, month: int) -> dict:
    try:
        res = get_supabase_client().table("monthly_goals").select("*").eq("year", year).eq("month", month).execute()
        return res.data[0] if res.data else {}
    except Exception as e:
        print(f"Error fetching monthly goal: {e}")
        return {}

def upsert_monthly_goal(year: int, month: int, target_amount: int, cash_target_amount: int | None = None) -> bool:
    try:
        row = {"user_id": _uid(), "year": year, "month": month, "target_amount": target_amount}
        # 값을 받지 않았으면 보내지 않는다. 보내면 기존 cash_target_amount 를 0 으로 덮어쓴다 (B16).
        if cash_target_amount is not None:
            row["cash_target_amount"] = cash_target_amount
        get_supabase_client().table("monthly_goals").upsert(
            row, on_conflict="user_id,year,month").execute()
        return True
    except Exception as e:
        st.error(f"목표 저장 실패: {e}")
        return False
def get_yearly_cash_assets(year: int) -> dict:
    client = get_supabase_client()
    
    # 1. 월별 목표 데이터 조회 (실패해도 계속 진행)
    goals = {}
    try:
        goals_res = client.table("monthly_goals").select("*").eq("year", year).execute()
        goals = {g["month"]: g.get("target_amount", 0) for g in (goals_res.data or [])}
    except Exception as e:
        print(f"Error fetching monthly_goals (ignored): {e}")

    # 2. 현금성 자산 데이터 조회
    cash_accounts = INVESTMENT_ACCOUNTS.get("현금성 자산", [])
    
    yearly_data = {}
    for m in range(1, 13):
        yearly_data[m] = {"target": goals.get(m, 0), "principal": 0, "evaluation": 0}
        
    try:
        invs = _fetch_all(lambda: client.table("investments").select("*").eq("year", year))
        stocks = _all_stocks_for(invs)
        for m in yearly_data:
            month_invs = [i for i in invs if i.get("month") == m]
            p, a = cash_totals(month_invs, stocks)
            yearly_data[m]["principal"] += p
            yearly_data[m]["evaluation"] += a
    except Exception as e:
        print(f"Error fetching investments in yearly_cash: {e}")

    return yearly_data


def get_all_cash_assets(start_year: int = 2026, start_month: int = 5) -> list:
    client = get_supabase_client()
    
    # 1. 모든 목표 데이터 조회
    goals_dict = {}
    try:
        for g in _fetch_all(lambda: client.table("monthly_goals").select("*")):
            y, m = g["year"], g["month"]
            if y > start_year or (y == start_year and m >= start_month):
                goals_dict[(y, m)] = g.get("target_amount") or 0
    except Exception as e:
        print(f"Error fetching all monthly_goals: {e}")

    # 2. 모든 현금성 자산 조회
    cash_accounts = INVESTMENT_ACCOUNTS.get("현금성 자산", [])
    inv_dict = {}
    try:
        invs = [i for i in _fetch_all(lambda: client.table("investments").select("*"))
                if i.get("year") > start_year or (i.get("year") == start_year and i.get("month") >= start_month)]
        stocks = _all_stocks_for(invs)
        by_month = {}
        for inv in invs:
            by_month.setdefault((inv["year"], inv["month"]), []).append(inv)
        for key, month_invs in by_month.items():
            if any(i.get("account_type") in cash_accounts for i in month_invs):
                p, a = cash_totals(month_invs, stocks)
                inv_dict[key] = {"principal": p, "evaluation": a}
    except Exception as e:
        print(f"Error fetching all investments: {e}")

    # 3. 데이터 결합 (마감된 마지막 달까지만 원금/평가액 표시, 가로축은 전체 목표 기간)
    latest_closed = None
    try:
        closed_dates = []
        for inc in _fetch_all(lambda: client.table("monthly_income").select("id, year, month, confirmed_fields")):
            cf = inc.get("confirmed_fields") or []
            if "investments_closed" in cf:
                closed_dates.append((inc["year"], inc["month"]))
        if closed_dates:
            latest_closed = max(closed_dates)
    except Exception as e:
        print(f"Error fetching closed dates: {e}")

    # 끝 달: 이번 달, 목표가 있는 마지막 달, 투자 기록이 있는 마지막 달 중 가장 늦은 달 (B2: 예전엔 2026-09 고정)
    _n = now_kst()
    end_year, end_month = max([(_n.year, _n.month)] + list(goals_dict.keys()) + list(inv_dict.keys()))

    results = []
    y, m = start_year, start_month
    while True:
        key = (y, m)
        # 마감된 달까지만 원금/평가액 반영, 미래는 None
        if latest_closed is None or (y > latest_closed[0] or (y == latest_closed[0] and m > latest_closed[1])):
            prin = None
            ev = None
        else:
            prin = inv_dict.get(key, {}).get("principal", 0)
            ev = inv_dict.get(key, {}).get("evaluation", 0)

        results.append({
            "year": y,
            "month": m,
            "label": f"{str(y)[2:]}년 {m}월",
            "target": goals_dict.get(key, 0),
            "principal": prin,
            "evaluation": ev,
            "raw_principal": inv_dict.get(key, {}).get("principal", 0),
            "raw_evaluation": inv_dict.get(key, {}).get("evaluation", 0)
        })
        if y == end_year and m == end_month:
            break
        m += 1
        if m > 12:
            m = 1
            y += 1
            
    return results


TREND_CATEGORIES = ["총 수입", "총 지출", "고정비 총액", "변동비 총액", "공과금 총액", "잔여금(수입-지출)"] + CATEGORIES + ["전기요금", "수도요금", "가스요금", "주민세"]

def get_all_household_trends(start_year: int = 2026, start_month: int = 5) -> list:
    client = get_supabase_client()
    
    # 1. 모든 월 데이터 한번에 조회
    txns_all = _fetch_all(lambda: client.table("transactions").select("*"))
    inc_all = _fetch_all(lambda: client.table("monthly_income").select("*"))
    fixed_all = _fetch_all(lambda: client.table("fixed_costs").select("*"))
    util_all = _fetch_all(lambda: client.table("utility_costs").select("*"))

    txns_by_m = {}
    for t in txns_all:
        key = (t["year"], t["month"])
        txns_by_m.setdefault(key, []).append(t)
        
    inc_by_m = { (r["year"], r["month"]): r for r in inc_all }
    fixed_by_m = { (r["year"], r["month"]): r for r in fixed_all }
    util_by_m = { (r["year"], r["month"]): r for r in util_all }
    
    now = now_kst()
    # 끝 달: 이번 달까지 (B2: 예전엔 2026-09 고정이라 10월부터 추이가 안 나왔다)
    end_year, end_month = now.year, now.month
    results = []
    y, m = start_year, start_month
    while True:
        key = (y, m)
        if y > now.year or (y == now.year and m > now.month):
            is_future = True
        else:
            is_future = False
            
        pkey = _prev_ym(y, m)
        # B7: 대시보드·재무현황과 같은 값 (이번 달에 없는 항목은 전월 값)
        income = merge_month(inc_by_m.get(key, {}), inc_by_m.get(pkey, {}))[0]
        txns = txns_by_m.get(key, [])
        fixed = merge_month(fixed_by_m.get(key, {}), fixed_by_m.get(pkey, {}))[0]
        utility = merge_month(util_by_m.get(key, {}), util_by_m.get(pkey, {}))[0]
        
        other_inc_sum = sum(t.get("amount", 0) for t in txns if t.get("category") == "기타 수입")
        total_income = ((income.get("junyoung_salary") or 0) + (income.get("junyoung_bonus") or 0) +
                        (income.get("jiyun_salary") or 0)    + (income.get("jiyun_incentive") or 0) +
                        other_inc_sum)
                        
        total_variable = sum(t.get("amount", 0) for t in txns if t.get("category") != "기타 수입")
        total_fixed = sum((fixed.get(f) or 0) for f in FIXED_COST_LABELS)
        total_utility = _utility_total(utility)
        total_expense = total_fixed + total_utility + total_variable
        net = total_income - total_expense
        
        vals = {}
        if is_future:
            vals["총 수입"] = None
            vals["총 지출"] = None
            vals["고정비 총액"] = None
            vals["변동비 총액"] = None
            vals["공과금 총액"] = None
            vals["잔여금(수입-지출)"] = None
            for cat in CATEGORIES:
                vals[cat] = None
            vals["전기요금"] = None
            vals["수도요금"] = None
            vals["가스요금"] = None
            vals["주민세"] = None
            for flabel in FIXED_COST_LABELS.values():
                vals[flabel] = None
        else:
            vals["총 수입"] = total_income
            vals["총 지출"] = total_expense
            vals["고정비 총액"] = total_fixed
            vals["변동비 총액"] = total_variable
            vals["공과금 총액"] = total_utility
            vals["잔여금(수입-지출)"] = net
            
            cat_totals = {c: 0 for c in CATEGORIES}
            for t in txns:
                if t.get("category") in cat_totals:
                    cat_totals[t["category"]] += (t.get("amount") or 0)
            for cat, amt in cat_totals.items():
                vals[cat] = amt
                
            vals["전기요금"] = utility.get("electricity") or 0
            vals["수도요금"] = utility.get("water") or 0
            vals["가스요금"] = utility.get("gas") or 0
            vals["주민세"] = utility.get("resident_tax") or 0
            
            for fkey, flabel in FIXED_COST_LABELS.items():
                vals[flabel] = fixed.get(fkey) or 0
                
        results.append({
            "year": y,
            "month": m,
            "label": f"{str(y)[2:]}년 {m}월",
            "values": vals
        })
        if y == end_year and m == end_month:
            break
        m += 1
        if m > 12:
            m = 1
            y += 1
            
    return results


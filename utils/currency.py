import urllib.request
import json
import streamlit as st


@st.cache_data(ttl=3600)
def _fetch_usd_krw_rate() -> float:
    url = "https://open.er-api.com/v6/latest/USD"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    res = urllib.request.urlopen(req, timeout=5)
    return float(json.loads(res.read())['rates']['KRW'])


def get_usd_krw_rate() -> float | None:
    """오늘 달러 환율. 못 받으면 None (B10: 예전엔 1,350원으로 고정해 금액이 틀려 보였다).
    실패는 캐시하지 않아 다음 화면에서 다시 시도한다."""
    try:
        return _fetch_usd_krw_rate()
    except Exception as e:
        print(f"Error fetching exchange rate: {e}")
        return None
